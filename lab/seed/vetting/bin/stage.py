"""Turn each item of a quarantined drop into staged files for ClamAV (story P1-F4-S2).

Every unit of content becomes a file named `<root>/s<6 digits>`. No name from the drop is ever
used as a path, so a hostile archive member cannot write anywhere. The DMZ's names live only in
the label that goes with each file; Task 6 cleans them before they are shown.
Where ClamAV is blind, the staged file is unpacked first. An RPM also yields its payload from
`rpm2cpio`, because EL10 RPMs hold zstd payloads that ClamAV cannot open. The payload is read as a
cpio stream, and each regular member becomes its own staged file. ClamAV's scan-size budget is per
file, so one file holding a 550 MB payload of packed images ran out of budget. A file that starts
with zstd's magic is replaced by the output of `zstd -dc`. Everything else is left to ClamAV.
A raw `.tar`, `.tar.gz` or `.tgz` file is read as a stream, and each regular member becomes its own
staged file, before the whole file is staged. ClamAV does not reliably look inside such an archive,
and its scan-size budget is per file. A member is never unpacked further here.
Unpacked output is read from a pipe and cut at `max_unpack`, so a zstd bomb cannot fill the disk.
A cut sets `over_cap`; a tool that fails, or a payload that is not a clean cpio stream, leaves the
raw file, marked `unpack_failed`.
Before every fetch or copy the free space must cover the size plus `SCAN_TEMP_RESERVE`, or the
job stops with `OSError("NO_SPACE ...")`, a fault.
`unpack_rpm_tree` (story P1-F4-S5) writes an RPM's payload as a real folder tree for syft. It reads the
payload through the same cpio reader, and writes only files and folders at cleaned relative paths.
Python 3.12, standard library only.
"""
import errno
import gzip
import json
import os
import re
import shutil
import subprocess
import tarfile
import unicodedata
import zlib
from dataclasses import dataclass

import check_ocp
import checks
from drop_map import QRAW
from tools import ToolError

MAX_UNPACK_BYTES = 4 * 1024 ** 3  # one unpacked file is cut here; ClamAV can't scan more of one file anyway
SCAN_TEMP_RESERVE = 5 * 1024 ** 3  # free space kept for ClamAV's own temporary files
BLOCK = 1 << 20

RPM_LEAD = b"\xed\xab\xee\xdb"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
CPIO_MAGICS = (b"070701", b"070702")  # newc, and newc with a checksum field
CPIO_HEADER = 110  # the magic, then 13 fields of 8 hex digits
CPIO_FIELDS = re.compile(rb"[0-9A-Fa-f]{104}")
CPIO_TRAILER = b"TRAILER!!!\0"
CPIO_NAME_MAX = 4096  # a path is never longer
CPIO_LINK_MAX = 4096  # a symlink's data is its target path
TREE_NAME_READ_MAX = 64 << 10  # unpack_rpm_tree reads a name this long to skip it; a longer one is not cpio we trust
PATH_LIMIT = 4095  # Linux's PATH_MAX is 4096 with the NUL; a path of this many bytes or more is refused
FILE_NAME_MAX = 255  # bytes in one path part; the disk would refuse more
RAW_TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz")  # a raw file with one of these is read member by member
RAW_TAR_RECORD_MAX = 64 << 10  # a pax or GNU long-name record is held whole in memory; real ones are a few KB.
# tarfile also keeps every record of a chain until the chain ends (about 250 records, at Python's recursion
# limit), so this bound times 250 is the most memory a hostile header chain can hold: about 16 MB.
RAW_TAR_SLACK = 2 << 20  # decompressed bytes allowed beyond max_unpack, for headers and records
RAW_TAR_PER_MEMBER = 2048  # and this many more for each member, for its header and padding
GZIP_MAGIC = b"\x1f\x8b"
MEMBER_NAME_MAX = 200  # the same cut as scan.clean_label, for a name in a label
CPIO_SLACK = 1 << 20  # zero bytes allowed after the trailer
S_IFMT, S_IFREG, S_IFDIR, S_IFLNK = 0o170000, 0o100000, 0o040000, 0o120000
POLICY = {"default": [{"type": "insecureAcceptAnything"}]}
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DIR_NOISE = ("manifest.json", "version")  # what `skopeo copy dir:` writes besides the blobs


@dataclass
class Staged:
    path: str  # the staged file: <root>/s<6 digits>
    item_path: str  # the drop item it belongs to
    label: str  # what to call it in the log and the verdict; may hold raw DMZ names
    unpack_failed: bool = False  # an unpack tool failed, so this is the raw file
    over_cap: bool = False  # the unpacked output was cut at max_unpack


class _Unreadable(Exception):
    """An archive that cannot be read as an oc-mirror tar. The item goes to `unreadable`."""


class _Counted:
    """Wrap a stream of decompressed tar bytes and stop it past `limit` bytes.

    tarfile reads a pax or GNU long-name record whole, sized by its own header, so a few KB of gzip
    could make it hold gigabytes. The count is of decompressed bytes, so a bomb is stopped by what it
    unpacks to. A decode error becomes `_Unreadable`, so the caller sees it like any other bad archive.
    """

    def __init__(self, raw, limit):
        self.raw = raw
        self.limit = limit
        self.n = 0

    def read(self, size=-1):
        try:
            data = self.raw.read(size)
        except (gzip.BadGzipFile, EOFError, zlib.error) as err:
            raise _Unreadable("the compressed stream is damaged: %s" % err)
        self.n += len(data)
        if self.n > self.limit:
            raise _Unreadable("more than %d bytes unpack from the archive" % self.limit)
        return data


class _BoundedTarInfo(tarfile.TarInfo):
    """A TarInfo that refuses what could make tarfile hold an unbounded amount in memory.

    tarfile allocates a pax or GNU long-name record whole from its header's size before it reads a
    byte of it, so a record bigger than RAW_TAR_RECORD_MAX is refused. A sparse member is refused
    too. tarfile reads its map, of any length, before it yields the member, so the later `issparse()`
    check would come too late. Oc-mirror and syft tars hold no sparse members.
    """

    def _proc_member(self, tarfile_):
        if self.type in RECORD_TYPES and self.size > RAW_TAR_RECORD_MAX:
            raise _Unreadable("a header record claims %d bytes" % self.size)
        return super()._proc_member(tarfile_)

    def _refuse_sparse(self, *args):
        raise _Unreadable("a member is sparse")

    # The GNU `S` chain, and the three pax `GNU.sparse` map formats.
    _proc_sparse = _proc_gnusparse_00 = _proc_gnusparse_01 = _proc_gnusparse_10 = _refuse_sparse


RECORD_TYPES = (tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE,
                tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK)

# The bounds hang on private tarfile methods. If a Python release renames one, the override above
# would never run and the bound would be gone without a sign. Fail at import instead, so a test run shows it.
for _hook in ("_proc_member", "_proc_sparse", "_proc_gnusparse_00", "_proc_gnusparse_01", "_proc_gnusparse_10"):
    if not callable(getattr(tarfile.TarInfo, _hook, None)):
        raise RuntimeError("tarfile.TarInfo.%s is gone: stage.py's raw tar bounds need a new hook" % _hook)


def _nospace(err):
    """A full disk is a fault of this host: the run logs it as NO_SPACE and writes no verdict."""
    if err.errno == errno.ENOSPC:
        return OSError("NO_SPACE the disk is full while staging files")
    return err


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Stager:
    def __init__(self, ctx, root, max_unpack=MAX_UNPACK_BYTES, popen=subprocess.Popen):
        self.ctx = ctx
        self.root = root
        self.max_unpack = max_unpack
        self._popen = popen
        self._n = 0
        self._policy = None
        self.not_scanned = []  # items with nothing to scan, so no scan result
        self.unreadable = []  # items whose archive could not be read

    # ---- names and space ----

    def _name(self, prefix="s"):
        self._n += 1
        return os.path.join(self.root, "%s%06d" % (prefix, self._n))

    def _need_space(self, size):
        free = shutil.disk_usage(self.root).free
        need = size + SCAN_TEMP_RESERVE
        if free < need:
            raise OSError("NO_SPACE need %d bytes, %d free" % (need, free))

    def _mark(self, which, item):
        if not any(i is item for i in which):
            which.append(item)

    def _write_policy(self):
        """skopeo needs a trust policy to run; this one accepts anything, since skopeo checks each digest."""
        if self._policy is None:
            path = os.path.join(self.root, "policy.json")
            with open(path, "w") as f:
                json.dump(POLICY, f)
            self._policy = path
        return self._policy

    # ---- unpacking ----

    def _unpack(self, argv):
        """Run a tool and keep its output in a new staged file. -> (path, over_cap), or None if it failed."""
        out = self._name()
        try:
            p = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return None
        over = False
        try:
            try:
                with open(out, "wb") as f:
                    left = self.max_unpack
                    while left > 0:
                        block = p.stdout.read(min(BLOCK, left))
                        if not block:
                            break
                        f.write(block)
                        left -= len(block)
                    if left == 0 and p.stdout.read(1):
                        over = True  # more output than the cap: cut here, do not read on
                        p.kill()
                rc = p.wait()
            finally:
                p.stdout.close()
        except OSError as err:
            p.kill()
            p.wait()
            _remove(out)
            raise _nospace(err)
        except BaseException:
            p.kill()
            p.wait()
            _remove(out)
            raise
        if not over and rc != 0:
            _remove(out)
            return None
        return out, over

    def _unit(self, local, label, item, inplace=False, expand_rpm=True):
        """Stage one file we own. It is consumed: moved to its staged name, or replaced by unpacked output.

        `expand_rpm` is off for a file found inside an RPM payload, so a nest of RPMs cannot recurse.
        """
        item_path = item.path
        with open(local, "rb") as f:
            head = f.read(4)

        def keep():
            return local if inplace else self._move(local)

        if head == RPM_LEAD and expand_rpm:
            # The members come first, while rpm2cpio still reads the RPM. The RPM itself is moved
            # only after that, so a caller that deletes each file as it goes cannot take it away.
            failed = yield from self._payload(["rpm2cpio", local], label, item)
            yield Staged(keep(), item_path, label, unpack_failed=failed)
        elif head == ZSTD_MAGIC:
            unpacked = self._unpack(["zstd", "-dc", local])
            if unpacked is None:
                yield Staged(keep(), item_path, label, unpack_failed=True)
            else:
                _remove(local)
                yield Staged(unpacked[0], item_path, label + " (unpacked)", over_cap=unpacked[1])
        else:
            yield Staged(keep(), item_path, label)

    # ---- an RPM's payload: a cpio stream, one staged file per member ----

    def _payload(self, argv, label, item):
        """Run rpm2cpio and yield a Staged for each regular member of its cpio output.

        -> True if the payload could not be read as a whole: the tool failed or the stream is not a
        clean newc archive. The caller marks the RPM `unpack_failed`. A member that is a device, pipe
        or socket marks the item `unreadable` instead: the payload was unpacked, one member is odd.
        """
        try:
            p = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return True
        try:
            try:
                cut = yield from self._cpio_members(p.stdout, label, item)
            finally:
                p.stdout.close()
        except _Unreadable:
            p.kill()
            p.wait()
            return True
        except OSError as err:
            p.kill()
            p.wait()
            raise _nospace(err)
        except BaseException:
            p.kill()
            p.wait()
            raise
        if cut:
            p.kill()  # more data than the cap: stop the tool, do not read on
        rc = p.wait()
        return not cut and rc != 0

    @staticmethod
    def _exact(stream, n):
        """Read exactly n bytes of a short field. The payload ending first is unreadable."""
        parts, left = [], n
        while left:
            block = stream.read(left)
            if not block:
                raise _Unreadable("the payload ends inside a member")
            parts.append(block)
            left -= len(block)
        return b"".join(parts)

    def _padding(self, stream, size):
        """cpio pads each name and each member's data with zero bytes to a multiple of 4."""
        pad = -size % 4
        if pad and self._exact(stream, pad).strip(b"\0"):
            raise _Unreadable("padding that is not zero")

    def _cpio_entries(self, stream, name_max=CPIO_NAME_MAX):
        """Parse newc cpio from `stream`, yielding (fields, raw_name) for each member before its data.

        `fields` are the 13 header numbers: inode, mode, uid, gid, nlink, mtime, size, dev major and
        minor, rdev major and minor, name size and check. The caller must read exactly `size` data
        bytes and the padding that follows (`_padding`) before it asks for the next entry. The
        generator ends after the trailer and after checking that only zero bytes follow it. Both the
        per-file scan (`_cpio_members`) and `unpack_rpm_tree` read the payload through this.
        """
        count = 0
        while True:
            head = self._exact(stream, CPIO_HEADER)
            if head[:6] not in CPIO_MAGICS or not CPIO_FIELDS.fullmatch(head[6:]):
                raise _Unreadable("not a newc cpio header")
            fields = [int(head[6 + i:14 + i], 16) for i in range(0, 104, 8)]
            size, namesize = fields[6], fields[11]
            if not 1 <= namesize <= name_max:
                raise _Unreadable("a member name has a bad length")
            raw_name = self._exact(stream, namesize)
            if raw_name[-1] != 0:
                raise _Unreadable("a member name does not end in NUL")
            self._padding(stream, CPIO_HEADER + namesize)
            if raw_name == CPIO_TRAILER:
                if size:
                    raise _Unreadable("the trailer holds data")
                break
            count += 1
            if count > check_ocp.MAX_MEMBERS:
                raise _Unreadable("more than %d members" % check_ocp.MAX_MEMBERS)
            yield fields, raw_name
        slack = 0
        while True:  # after the trailer only zero bytes may follow, so nothing hides there
            block = stream.read(BLOCK)
            if not block:
                return
            slack += len(block)
            if slack > CPIO_SLACK or block.strip(b"\0"):
                raise _Unreadable("data after the trailer")

    def _cpio_members(self, stream, label, item):
        """Parse newc cpio from `stream`, yielding each member that holds data. -> True if the data was cut."""
        total = 0
        for fields, raw_name in self._cpio_entries(stream):
            mode, size = fields[1], fields[6]
            kind = mode & S_IFMT
            if kind == S_IFDIR and size:
                raise _Unreadable("a directory holds data")
            if kind == S_IFLNK:
                if size > CPIO_LINK_MAX:
                    raise _Unreadable("a symlink holds more than a path")
                self._exact(stream, size)  # the link target: nothing to scan
                self._padding(stream, size)
                continue
            if kind not in (S_IFREG, S_IFDIR):
                # A device, pipe, socket or a type nobody knows. The item cannot pass. If it holds
                # data, that is scanned like a file's, so nothing is hidden there.
                self._mark(self.unreadable, item)
            if kind == S_IFDIR or size == 0:
                continue  # a hard link's earlier names have no data: the data comes with the last one
            name = raw_name[:-1].decode("utf-8", "replace")
            if len(name) > MEMBER_NAME_MAX:  # a label is kept for every staged file, so a long name is cut
                name = name[:MEMBER_NAME_MAX - 1] + "…"
            member = "%s (payload member %s)" % (label, name)
            take = min(size, self.max_unpack - total)
            out = self._name()
            try:
                with open(out, "wb") as w:
                    left = take
                    while left:
                        block = stream.read(min(BLOCK, left))
                        if not block:
                            raise _Unreadable("the payload ends inside a member")
                        w.write(block)
                        left -= len(block)
                if take == size:
                    self._padding(stream, size)
            except OSError as err:
                _remove(out)
                raise _nospace(err)
            except BaseException:
                _remove(out)
                raise
            total += take
            if take < size:  # over the cap for the whole payload: this member is cut, and the scan ends loud
                yield Staged(out, item.path, member, over_cap=True)
                return True
            yield from self._unit(out, member, item, inplace=True, expand_rpm=False)
        return False

    def _move(self, local):
        dest = self._name()
        shutil.move(local, dest)
        return dest

    # ---- items ----

    def stage(self, item):
        """Yield a Staged for each file to scan. Files come one at a time, so the caller can batch and delete.

        An item that ends with no staged file and no other flag goes to `not_scanned`: nothing was
        scanned, so it must never read as clean.
        """
        count = 0
        for staged in self._stage(item):
            count += 1
            yield staged
        if count == 0 and not any(i is item for i in self.unreadable + self.not_scanned):
            self._mark(self.not_scanned, item)

    def _stage(self, item):
        if item.kind == "file":
            yield from self._stage_file(item)
        elif item.kind == "image":
            yield from self._stage_image(item)
        elif item.kind == "ocp":
            yield from self._stage_ocp(item)
        else:
            self._mark(self.not_scanned, item)

    def _stage_file(self, item):
        self._need_space(self.ctx.nexus.size(QRAW, item.qpath))
        local = checks.fetch(self.ctx, item.path, item.qpath, item.sha256, item.digests)
        try:
            if item.path.lower().endswith(RAW_TAR_SUFFIXES):
                # The members come first, while the file is still here. Then the whole file, as for any file.
                yield from self._raw_tar_members(item, local)
            yield from self._unit(local, item.path, item)
        finally:
            _remove(local)  # only there if the caller gave up part way

    def _raw_tar_members(self, item, local):
        """Stream each regular member of a raw tar, plain or compressed, to a staged file.

        Member names are labels only. A tar that cannot be read, or one with a sparse member, a
        non-regular member that holds data, too many members, or a header record over
        RAW_TAR_RECORD_MAX, marks the item `unreadable`. The members read so far are still scanned.
        Member data over `max_unpack` in total cuts the member that crosses the line, marks it
        `over_cap`, and stops reading.
        The gzip layer is done here, so every decompressed byte is counted. The total may not pass
        `max_unpack` plus a small allowance for headers. Past that, the structure is bloated rather
        than the data too big, and the item is `unreadable`: no staged member carries the flag.
        """
        try:
            with open(local, "rb") as raw:
                gz = raw.read(2) == GZIP_MAGIC
                raw.seek(0)
                stream = _Counted(gzip.GzipFile(fileobj=raw, mode="rb") if gz else raw,
                                  self.max_unpack + RAW_TAR_SLACK)
                yield from self._raw_tar_stream(item, stream)
        except (_Unreadable, tarfile.TarError, EOFError, zlib.error, ValueError, OverflowError, KeyError,
                TypeError, AttributeError, IndexError, RecursionError):
            # A corrupt or cut stream, or a fuzzed header. The archive is at fault, not the host.
            self._mark(self.unreadable, item)

    def _raw_tar_stream(self, item, stream):
        """Read the members of the counted tar stream. The caller maps its errors to `unreadable`."""
        total = 0
        with tarfile.open(fileobj=stream, mode="r|", tarinfo=_BoundedTarInfo) as tf:
            count = 0
            for m in tf:
                tf.members = []  # tarfile keeps every TarInfo it has seen; that grows without bound
                count += 1
                stream.limit = self.max_unpack + RAW_TAR_SLACK + RAW_TAR_PER_MEMBER * count
                if count > check_ocp.MAX_MEMBERS:
                    raise _Unreadable("more than %d members" % check_ocp.MAX_MEMBERS)
                if m.issparse():
                    raise _Unreadable("a member is sparse")
                if not m.isfile() and m.type in tarfile.SUPPORTED_TYPES:
                    if m.size > 0:  # a directory, link or device that claims data would hide it
                        raise _Unreadable("a non-regular member holds data")
                    continue
                # A regular file, or a type tarfile does not know: its data is read like a file's.
                # The header's size is only a claim. The space check is for that claim cut to what is
                # left under max_unpack, so a lying header asks for at most the cap, not terabytes.
                take = min(m.size, self.max_unpack - total)
                self._need_space(take)
                name = m.name
                if len(name) > MEMBER_NAME_MAX:
                    name = name[:MEMBER_NAME_MAX - 1] + "…"
                label = "%s (member %s)" % (item.path, name)
                out = self._name()
                try:
                    src = tf.extractfile(m)
                    with open(out, "wb") as w:
                        left = take
                        while left:
                            block = src.read(min(BLOCK, left))
                            if not block:
                                raise _Unreadable("the archive ends inside a member")
                            w.write(block)
                            left -= len(block)
                except OSError as err:
                    _remove(out)
                    raise _nospace(err)
                except BaseException:
                    _remove(out)
                    raise
                total += take
                if take < m.size:  # over the cap: this member is cut, the scan ends loud, nothing more is read
                    yield Staged(out, item.path, label, over_cap=True)
                    return
                yield from self._unit(out, label, item, inplace=True, expand_rpm=False)

    @staticmethod
    def _image_size(raw):
        """The bytes an image manifest says its config and layers hold. 0 if it is not readable."""
        try:
            m = json.loads(raw.decode("utf-8"))
            parts = [m.get("config")] + list(m.get("layers") or [])
            return sum(p["size"] for p in parts if isinstance(p, dict) and isinstance(p.get("size"), int))
        except (ValueError, AttributeError, TypeError, RecursionError):
            return 0

    def _stage_image(self, item):
        reg = self.ctx.registry
        if reg is None or not item.product_id or not item.images:
            self._mark(self.not_scanned, item)
            return
        seen = set()  # blob file names; a layer shared between platforms is scanned once
        for img in item.images:
            digest = img.get("digest") if isinstance(img, dict) else None
            if not isinstance(digest, str) or not DIGEST_RE.match(digest):
                self._mark(self.not_scanned, item)
                continue
            platform = str(img.get("platform") or "unknown")
            self._need_space(self._image_size(reg.inspect_raw(item.product_id, digest)))
            policy = self._write_policy()
            dest = self._name("d")
            try:
                reg.copy_dir(item.product_id, digest, dest, policy)
                for name in sorted(os.listdir(dest)):
                    path = os.path.join(dest, name)
                    if name in DIR_NOISE or name in seen:
                        continue
                    if os.path.islink(path) or not os.path.isfile(path):
                        self._mark(self.unreadable, item)  # a copy should hold only regular blob files
                        continue
                    seen.add(name)
                    hexd = name[len("sha256:"):] if name.startswith("sha256:") else name
                    yield from self._unit(path, "%s %s sha256:%s" % (item.path, platform, hexd), item)
            finally:
                shutil.rmtree(dest, ignore_errors=True)

    def _stage_ocp(self, item):
        for path, sha256, qpath in item.files:
            self._need_space(self.ctx.nexus.size(QRAW, qpath))
            # No digests: an ocp item carries none, since a folder's value can't vouch for each member.
            local = checks.fetch(self.ctx, item.path, qpath, sha256)
            try:
                yield from self._members(item, os.path.basename(path), local)
            finally:
                _remove(local)

    def _members(self, item, archive, local):
        """Stream each regular member of one archive to a staged file. Member names are labels only.

        A member of an unknown type is staged too. A directory, link or device with data is
        unreadable: the item is marked, and the rest of the archive is not read.
        """
        total = os.path.getsize(local)
        try:
            with tarfile.open(local, "r:") as tf:
                count = 0
                for m in tf:
                    tf.members = []  # tarfile keeps every TarInfo it has seen; that grows without bound
                    count += 1
                    if count > check_ocp.MAX_MEMBERS:
                        raise _Unreadable("more than %d members" % check_ocp.MAX_MEMBERS)
                    if m.issparse() or m.size > total:
                        raise _Unreadable("a member is sparse or larger than the archive")
                    if not m.isfile() and m.type in tarfile.SUPPORTED_TYPES:
                        # A directory, link or device. One that claims data would hide it from the scan.
                        if m.size > 0:
                            raise _Unreadable("a non-regular member holds data")
                        continue
                    # A regular file, or a member of a type tarfile does not know. tarfile reads the
                    # data of an unknown type like a file's, so a hostile archive can't hide bytes there.
                    out = self._name()
                    try:
                        with open(out, "wb") as w:
                            shutil.copyfileobj(tf.extractfile(m), w, BLOCK)
                    except OSError as err:
                        _remove(out)
                        raise _nospace(err)
                    except BaseException:
                        _remove(out)
                        raise
                    yield from self._unit(out, "%s %s: %s" % (item.path, archive, m.name), item, inplace=True)
        except (_Unreadable, tarfile.TarError, EOFError, ValueError, OverflowError, KeyError, TypeError,
                AttributeError, IndexError):
            # tarfile raises more than TarError on fuzzed headers. The archive is at fault, not the host.
            self._mark(self.unreadable, item)

    # ---- an RPM's payload as a real tree, for syft (story P1-F4-S5) ----

    def _skip_data(self, stream, size):
        """Read and drop `size` data bytes and their padding."""
        left = size
        while left:
            block = stream.read(min(BLOCK, left))
            if not block:
                raise _Unreadable("the payload ends inside a member")
            left -= len(block)
        self._padding(stream, size)

    @staticmethod
    def _tree_dir(root, parts, counts):
        """Make the folders `parts` under `root`, one at a time. -> the folder's path.

        A part that exists as anything but a real folder (a file written earlier, or a link) is
        refused, so a name can never be written through it. We never make links, but the check is cheap.
        """
        path = root
        for part in parts:
            path = os.path.join(path, part)
            try:
                os.mkdir(path, 0o755)
                counts["dirs"] += 1
            except FileExistsError:
                mode = os.lstat(path).st_mode
                if (mode & S_IFMT) != S_IFDIR:
                    raise _BadPath()
            except OSError as err:
                if err.errno == errno.ENAMETOOLONG:
                    raise _TooLong()  # root plus the name passes the system's path limit
                raise
        return path

    def _tree_members(self, stream, root, counts):
        """Write each regular file and folder of the cpio `stream` under `root`. -> True if cut at the cap.

        Only files and folders are written, at cleaned relative paths. Every name, link and device
        that does not fit is read past, counted in `counts`, and never written.
        """
        total = 0
        pending = {}  # (dev major, dev minor, inode) -> hard-linked names that came before the data
        for fields, raw_name in self._cpio_entries(stream, TREE_NAME_READ_MAX):
            ino, mode, nlink, size = fields[0], fields[1], fields[4], fields[6]
            kind = mode & S_IFMT
            if kind == S_IFDIR and size:
                raise _Unreadable("a directory holds data")
            if kind == S_IFLNK:
                if size > CPIO_LINK_MAX:
                    raise _Unreadable("a symlink holds more than a path")
                counts["skipped_symlink"] += 1
                total += size
                if total > self.max_unpack:
                    return True
                self._skip_data(stream, size)
                continue
            if kind not in (S_IFREG, S_IFDIR):
                counts["skipped_special"] += 1
                total += size
                if total > self.max_unpack:
                    return True
                self._skip_data(stream, size)
                continue
            try:
                parts = _clean_parts(raw_name[:-1])
                if len(os.fsencode(root)) + 1 + len(raw_name) - 1 >= PATH_LIMIT:
                    raise _TooLong()  # the whole path would pass PATH_MAX, so no mkdir or open could take it
                if not parts:
                    if kind == S_IFREG:
                        raise _BadPath()
                    continue  # the payload's own root folder
                if kind == S_IFDIR:
                    self._tree_dir(root, parts, counts)
                    continue
                parent = self._tree_dir(root, parts[:-1], counts)
                path = os.path.join(parent, parts[-1])
                key = (fields[7], fields[8], ino)
                if size == 0:
                    if nlink > 1:
                        pending.setdefault(key, []).append(path)  # its data comes with the last name
                    else:
                        self._tree_file(path, mode, stream, 0, counts)
                    continue
                if size > self.max_unpack - total:
                    return True  # this file would cross the cap: it is not written half, and the read ends
                self._need_space(size)
                self._tree_file(path, mode, stream, size, counts)
                total += size
                for other in pending.pop(key, []):
                    try:
                        os.link(path, other)
                        counts["files"] += 1
                    except OSError:
                        counts["skipped_path"] += 1
            except (_BadPath, _TooLong) as err:
                counts["skipped_long" if isinstance(err, _TooLong) else "skipped_path"] += 1
                total += size  # a skipped member counts toward the cap too, so a bomb of them ends
                if total > self.max_unpack:
                    return True
                self._skip_data(stream, size)
        counts["skipped_link"] += sum(len(v) for v in pending.values())  # a name whose data never came
        return False

    def _tree_file(self, path, mode, stream, size, counts):
        """Write one file of `size` bytes from the stream. A name the disk refuses is read past and counted."""
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError as err:
            if err.errno == errno.ENAMETOOLONG:
                raise _TooLong()
            if err.errno in (errno.EISDIR, errno.ENOTDIR, errno.EEXIST, errno.ELOOP):
                raise _BadPath()  # a folder or a link is already there
            raise _nospace(err)
        try:
            with os.fdopen(fd, "wb") as w:
                left = size
                while left:
                    block = stream.read(min(BLOCK, left))
                    if not block:
                        raise _Unreadable("the payload ends inside a member")
                    w.write(block)
                    left -= len(block)
            os.chmod(path, 0o755 if mode & 0o111 else 0o644)
            self._padding(stream, size)
        except OSError as err:
            _remove(path)
            raise _nospace(err)
        except BaseException:
            _remove(path)
            raise
        counts["files"] += 1
        counts["bytes"] += size


class _BadPath(Exception):
    """A member name that must not be written: an escape, an odd character, or a clash with an earlier name."""


class _TooLong(Exception):
    """A member name over the limits of a path or a file name."""


def _odd_char(c):
    """A control, format (bidi overrides, zero-width), or line or paragraph separator character."""
    return unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")


def _clean_parts(name):
    """The folders and file name in a cpio member name, as a list. [] for the payload's root.

    Raises _BadPath for an absolute name, an empty, `.` or `..` part, or bytes that are not UTF-8.
    A part with a control, format (bidi override, zero-width) or line-separator character is refused too. One leading `./` is the usual form and is dropped. Raises _TooLong
    for a name over CPIO_NAME_MAX bytes or a part over FILE_NAME_MAX bytes. Control characters are
    refused so a name can never inject a line into a log or the page.
    """
    if len(name) > CPIO_NAME_MAX or any(len(p) > FILE_NAME_MAX for p in name.split(b"/")):
        raise _TooLong()
    try:
        text = name.decode("utf-8")
    except UnicodeDecodeError:
        raise _BadPath()
    if text == ".":
        return []
    if text.startswith("./"):
        text = text[2:]
    if not text:
        return []
    parts = text.split("/")
    if text.startswith("/") or any(p in ("", ".", "..") or any(_odd_char(c) for c in p)
                                   for p in parts):
        raise _BadPath()
    return parts


def unpack_rpm_tree(rpm_path, dest, max_bytes=MAX_UNPACK_BYTES, popen=subprocess.Popen):
    """Write the payload of the RPM at `rpm_path` as a file tree under `dest`, for syft.

    Reuses the cpio reader of `Stager`, so its checks and its member limit apply. Only regular
    files and folders are written, at cleaned relative paths, so nothing can land outside `dest`.
    Symlinks, devices, pipes, sockets and any name the cleaning refuses are skipped and counted.
    -> counts: files, dirs, bytes, skipped_path, skipped_long, skipped_symlink, skipped_special,
    skipped_link, and two flags. `cut` is true if the payload passed `max_bytes`: the tree holds
    only the files before the one that crossed the line. `unreadable` is true if rpm2cpio failed
    or its output is not clean cpio: the tree may be partial. A missing rpm2cpio is a ToolError,
    and a full disk is an OSError("NO_SPACE ..."): both are faults of this host.
    """
    counts = {"files": 0, "dirs": 0, "bytes": 0, "skipped_path": 0, "skipped_long": 0,
              "skipped_symlink": 0, "skipped_special": 0, "skipped_link": 0, "cut": False, "unreadable": False}
    os.makedirs(dest, exist_ok=True)
    root = os.path.realpath(dest)
    stager = Stager(None, root, max_unpack=max_bytes, popen=popen)
    try:
        p = popen(["rpm2cpio", rpm_path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                  stderr=subprocess.DEVNULL)
    except OSError as err:
        raise ToolError("rpm2cpio cannot run (%s)" % type(err).__name__)
    try:
        try:
            counts["cut"] = stager._tree_members(p.stdout, root, counts)
        finally:
            p.stdout.close()
    except _Unreadable:
        p.kill()
        p.wait()
        counts["unreadable"] = True
        return counts
    except OSError as err:
        p.kill()
        p.wait()
        raise _nospace(err)
    except BaseException:
        p.kill()
        p.wait()
        raise
    if counts["cut"]:
        p.kill()  # more data than the cap: stop the tool, do not read on
    rc = p.wait()
    counts["unreadable"] = not counts["cut"] and rc != 0
    return counts
