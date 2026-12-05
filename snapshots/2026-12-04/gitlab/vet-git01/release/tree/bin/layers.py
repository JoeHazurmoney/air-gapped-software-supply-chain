"""Read the rpm database out of an OCI image archive (story P1-F6-S2).

The bundle build needs a baseline image's rpm database to work out which packages a closure may skip.
`extract_prefix` unpacks only that folder (`usr/lib/sysimage/rpm`, the one catalog/sizing/run.sh copies
for #46) from the image's layers into `root`. The archive is read through `oci.py`, the one reader of
archives. Nothing is written outside `prefix`, except the folders that prefix links point to (below).

Layers apply in order. A whiteout (`.wh.<name>`) removes a lower layer's file or folder, and an opaque
whiteout (`.wh..wh..opq`) empties a folder of what lower layers put there. Both count when the folder
or file they name is the prefix or inside it. One that names a parent of the prefix removes the prefix and
nothing else. Later rounds (below) read every layer again, and they must not undo what an earlier round
wrote. Layer member names often start with `./`; that is dropped.

A bootc image uses the ostree layout. Each file under `usr/` is a tar hard link to an object under
`sysroot/ostree/repo/objects/`, earlier in the same layer, and an object may itself be a symlink. In the
rpm database's case `usr/lib/sysimage/rpm` is a link to an object that is a symlink to `../../share/rpm`,
and the database file is a link to a plain object. The objects are outside `prefix`, so a layer is read
twice when it has such a link. The first pass writes what it can and notes the objects that hard links
need. The second pass keeps those objects, a file as a temp copy beside `root` and a symlink as its
target, and makes each link from them. Objects are never written into `root`. When `prefix` ends up a
symlink, every layer is applied again for the folder it points to, until the prefix is a real folder, so
`rpm --root` finds the database. At most 4 links are followed. The link itself stays in `root`, and so
does the folder it points to; both are written, and nothing else is.

The archive is not trusted. A member with an absolute name or a `..` in it is refused, and so is a link
that, by where it really sits, points outside `root`. That holds for a symlink made from a hard link too.
Hard links are copied. Refusal is a ValueError, as for a bad archive in oci.py. A layer may be gzip, zstd
or a plain tar, told apart by its first bytes. A zstd layer is decompressed to a temp file beside `root`
with `run(["zstd", "-dc", "-o", out, in])`, so a large layer is never held in memory. `run` is
`subprocess.run`-shaped. The layer's hash is not checked here: `fetch.fetch_image` has already checked the
archive against the lock.

`baseline_package_count` and `baseline_releasever` are copied from the functions of the same names in
catalog/sizing/measure.py at commit 3ce3ca2 (story #46). The release job cannot import the catalog
folder. The one change is that `run` is passed in and a failure is a ValueError. A later fix to either
should be made in both files. Python 3.12, standard library only.
"""
import os
import shutil
import tarfile
import tempfile

import oci

_WH = ".wh."
_OPAQUE = ".wh..wh..opq"
_GZIP = b"\x1f\x8b"
_ZSTD = b"\x28\xb5\x2f\xfd"
_MAX_PREFIX_LINKS = 4


def _clean(name):
    """The member's path as a list of parts, without `./`. ValueError for an absolute name or a `..`."""
    if name.startswith("/"):
        raise ValueError("a layer member has an absolute name: %s" % name)
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise ValueError("a layer member name has `..` in it: %s" % name)
    return parts


def _inside(path, folder):
    return path == folder or path.startswith(folder + os.sep)


def _real_inside_root(root_real, path):
    """`path` resolved through any links. ValueError when it lands outside the root."""
    real = os.path.realpath(path)
    if not _inside(real, root_real):
        raise ValueError("a layer member would reach outside the root: %s" % os.path.relpath(path, root_real))
    return real


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


class _Extract:
    def __init__(self, prefix, root):
        self.prefix = "/".join(_clean(prefix))
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)
        self.root_real = os.path.realpath(self.root)
        self.kept = set()  # what the layer being read wrote, and its parents (opaque whiteouts spare these)
        self.needed = set()  # objects outside the prefix that this layer's hard links name
        self.sources = None  # second pass only: needed object -> ("file", temp path) or ("sym", linkname)

    def wanted(self, rel):
        """True for the prefix and what is under it."""
        return rel == self.prefix or rel.startswith(self.prefix + "/")

    def concerns(self, rel):
        """True when `rel` is the prefix, under it, or one of its parents: a whiteout there matters."""
        return self.wanted(rel) or self.prefix.startswith(rel + "/") or rel == ""

    def where(self, rel):
        """The place `rel` has in the root, resolved through links in its parents. Checked to be inside."""
        parent, _, leaf = rel.rpartition("/")
        real_parent = _real_inside_root(self.root_real, os.path.join(self.root, *parent.split("/")))
        return real_parent, os.path.join(real_parent, leaf)

    def remove(self, path):
        """Remove what is at `path`, a link itself and not what it points to. The entry must be strictly
        inside the root: its parent, resolved through links, is inside, and its own name is a real one."""
        leaf = os.path.basename(path)
        if leaf in ("", ".", ".."):
            raise ValueError("a layer member would remove %r" % (path,))
        parent = _real_inside_root(self.root_real, os.path.dirname(path))
        _remove(os.path.join(parent, leaf))

    def note_written(self, rel):
        parts = rel.split("/")
        for n in range(1, len(parts) + 1):
            self.kept.add("/".join(parts[:n]))

    def whiteout(self, rel, opaque):
        """Apply a whiteout. It only ever removes things inside the prefix. At a parent of the prefix it
        removes the prefix and nothing else: every round reads every layer, so a round for a later prefix
        must not remove what an earlier round wrote elsewhere."""
        if not self.concerns(rel):
            return
        if not self.wanted(rel):
            # A parent of the prefix, or the root. A plain whiteout spares the prefix when this layer wrote
            # it. An opaque one spares it when this layer wrote under the parent's child on the way to it.
            depth = len(rel.split("/")) if rel else 0
            spared = "/".join(self.prefix.split("/")[:depth + 1]) if opaque else self.prefix
            if spared not in self.kept:
                self.remove(self.where(self.prefix)[1])
            return
        real = self.where(rel)[1]
        if opaque:
            if os.path.isdir(real) and not os.path.islink(real):
                for child in os.listdir(real):
                    child_rel = rel + "/" + child
                    if child_rel not in self.kept:
                        self.remove(os.path.join(real, child))
        elif rel not in self.kept:
            self.remove(real)

    def extract_member(self, tar, member, rel):
        parent, dest = self.where(rel)
        os.makedirs(parent, exist_ok=True)
        if member.isdir():
            # A directory replaces a link or a file at its path. A link is never followed: chmod would.
            if os.path.islink(dest) or (os.path.lexists(dest) and not os.path.isdir(dest)):
                self.remove(dest)
            os.makedirs(dest, exist_ok=True)
            os.chmod(dest, (member.mode & 0o777) | 0o700)
        elif member.isreg():
            self.remove(dest)
            src = tar.extractfile(member)
            with open(dest, "xb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(dest, (member.mode & 0o777) | 0o600)
        elif member.issym():
            self.make_symlink(rel, parent, dest, member.linkname)
        elif member.islnk():
            source_rel = "/".join(_clean(member.linkname))
            if self.wanted(source_rel):
                _, source = self.where(source_rel)
                self.copy_link(rel, dest, member, source)
            elif self.sources is None:
                # First pass: the object is outside the prefix. The second pass makes this link.
                # It counts as written, so a whiteout after it in the layer treats both passes alike.
                self.needed.add(source_rel)
                self.note_written(rel)
                return
            else:
                kind, what = self.sources.get(source_rel, (None, None))
                if kind == "sym":
                    self.make_symlink(rel, parent, dest, what)
                else:
                    self.copy_link(rel, dest, member, what)
        else:
            return  # a device, a fifo: not part of an rpm database
        self.note_written(rel)

    def make_symlink(self, rel, parent, dest, linkname):
        """Make the link at `dest`. Resolved the way the system will, through every link on the way, not by
        counting `..`. Used for a symlink member and for a hard link to a symlink object alike."""
        target = os.path.realpath(os.path.join(parent, linkname))
        if linkname.startswith("/") or not _inside(target, self.root_real):
            raise ValueError("the link %s points outside the root: %s" % (rel, linkname))
        self.remove(dest)
        os.symlink(linkname, dest)

    def copy_link(self, rel, dest, member, source):
        """Make the hard link at `dest` a copy of `source`, a file in the root or a kept temp copy."""
        if source is None or not os.path.isfile(source) or os.path.islink(source):
            raise ValueError("the hard link %s points at %s, which is not a file that was extracted"
                             % (rel, member.linkname))
        self.remove(dest)
        shutil.copyfile(source, dest)
        os.chmod(dest, (member.mode & 0o777) | 0o600)

    def keep_source(self, tar, member, rel, tmp):
        """Second pass: remember an object a later hard link names. Anything but a file or a symlink is not
        kept, so a link to it is refused."""
        self.sources.pop(rel, None)
        if member.isreg():
            path = os.path.join(tmp, "object-%d" % len(os.listdir(tmp)))
            with open(path, "wb") as out:
                shutil.copyfileobj(tar.extractfile(member), out)
            self.sources[rel] = ("file", path)
        elif member.issym():
            self.sources[rel] = ("sym", member.linkname)

    def read_layer(self, fileobj):
        """Apply one layer. Read once, or twice when a hard link needs an object outside the prefix. The
        second pass repeats the first one's writes in the same order, so what it leaves is the same."""
        self.needed = set()
        self.sources = None
        self.read_members(fileobj, None)
        if self.needed:
            fileobj.seek(0)
            self.sources = {}
            # The temp folder sits beside the root, where the build has checked there is room.
            with tempfile.TemporaryDirectory(dir=os.path.dirname(self.root)) as tmp:
                self.read_members(fileobj, tmp)

    def read_members(self, fileobj, tmp):
        self.kept = set()
        with tarfile.open(fileobj=fileobj, mode="r|*") as tar:
            for member in tar:
                parts = _clean(member.name)
                rel = "/".join(parts)
                leaf = parts[-1] if parts else ""
                if leaf.startswith(_WH):
                    folder = "/".join(parts[:-1])
                    if leaf == _OPAQUE:
                        self.whiteout(folder, True)
                    elif not leaf.startswith(_WH + _WH):
                        name = leaf[len(_WH):]
                        if name in ("", ".", ".."):
                            raise ValueError("a whiteout in the layer has no real name: %s" % member.name)
                        self.whiteout((folder + "/" if folder else "") + name, False)
                elif self.wanted(rel):
                    self.extract_member(tar, member, rel)
                elif tmp is not None and rel in self.needed:
                    self.keep_source(tar, member, rel, tmp)

    def next_prefix(self):
        """The folder the prefix points to when the prefix is a symlink, else None. It is found the way the
        system will find it, and must be inside the root."""
        path = os.path.join(self.root, *self.prefix.split("/"))
        if not os.path.islink(path):
            return None
        real = os.path.realpath(path)
        if not _inside(real, self.root_real):
            raise ValueError("the prefix %s is a link that ends outside the root" % self.prefix)
        if real == self.root_real:
            raise ValueError("the prefix %s is a link to the root itself" % self.prefix)
        return os.path.relpath(real, self.root_real).replace(os.sep, "/")

    def final_check(self):
        """Every link now in the root still lands inside it, whatever order the layers put them in.
        Returns how many files and links the root holds."""
        count = 0
        for folder, dirs, files in os.walk(self.root):
            for name in dirs + files:
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    _real_inside_root(self.root_real, path)
                if os.path.islink(path) or name in files:
                    count += 1
        return count


def _layer_digests(manifest):
    found = manifest.get("layers")
    if not isinstance(found, list):
        raise ValueError("the manifest has no list of layers")
    digests = []
    for layer in found:
        if not isinstance(layer, dict):
            raise ValueError("a layer in the manifest is not an object")
        digests.append(layer.get("digest"))
    return digests


def extract_prefix(archive, prefix, root, run):
    """Unpack `prefix` from every layer of the image archive into `root`, in layer order.

    When `prefix` is then a symlink, every layer is applied again for the folder it points to, and so on
    until the prefix is not a link. More than 4 links is a ValueError. The links stay in `root`.

    Returns how many files and links `root` holds once every round is applied. ValueError for a bad archive,
    a bad layer or a member that would reach outside `root`.
    """
    digests = _layer_digests(oci.read_manifest(archive))
    job = _Extract(prefix, root)
    links = 0
    while True:
        for digest in digests:
            _apply_layer(job, archive, digest, run)
        # The prefix may be a symlink (bootc: usr/lib/sysimage/rpm -> ../../share/rpm). The system follows
        # it, so the folder it names must be unpacked too. The link stays in the root.
        following = job.next_prefix()
        if following is None:
            return job.final_check()
        links += 1
        if links > _MAX_PREFIX_LINKS:
            raise ValueError("the prefix %s is a chain of more than %d links" % (prefix, _MAX_PREFIX_LINKS))
        job = _Extract(following, root)


def _apply_layer(job, archive, digest, run):
    """Apply one layer of the archive with `job`. Any layer-reading failure is a ValueError."""
    with oci.open_blob(archive, digest) as blob:
        head = blob.read(4)
        blob.seek(0)
        if head.startswith(_ZSTD):
            _read_zstd(job, blob, run)
        else:
            try:
                job.read_layer(blob)
            except (tarfile.TarError, EOFError, OSError) as err:
                raise ValueError("layer %s cannot be read (%s)" % (digest, type(err).__name__))


def _read_zstd(job, blob, run):
    # The temp folder sits beside the root, where the build has checked there is room.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(job.root)) as tmp:
        packed = os.path.join(tmp, "layer.tar.zst")
        plain = os.path.join(tmp, "layer.tar")
        with open(packed, "wb") as f:
            shutil.copyfileobj(blob, f)
        done = run(["zstd", "-dc", "-o", plain, packed], capture_output=True, check=False)
        if done.returncode != 0:
            raise ValueError("zstd could not decompress a layer (exit %d)" % done.returncode)
        os.remove(packed)
        try:
            with open(plain, "rb") as f:
                job.read_layer(f)
        except (tarfile.TarError, EOFError, OSError) as err:
            raise ValueError("a zstd layer cannot be read (%s)" % type(err).__name__)


def _text(done):
    out = done.stdout
    return out.decode("utf-8", "replace") if isinstance(out, bytes) else (out or "")


def baseline_package_count(root, run):
    """How many packages the baseline root's rpm database holds. An empty or unreadable one is
    refused: dnf would then treat every dependency as missing and the closure would be too big."""
    done = run(["rpm", "--root", root, "-qa"], capture_output=True, check=False)
    if done.returncode != 0:
        raise ValueError("baseline rpm database at %s is unreadable" % root)
    count = len([ln for ln in _text(done).splitlines() if ln.strip()])
    if count == 0:
        raise ValueError("baseline rpm database at %s is empty" % root)
    return count


def baseline_releasever(root, run):
    """The baseline's own release, so dnf expands $releasever the way the image would."""
    done = run(["rpm", "--root", root, "-q", "--qf", "%{VERSION}", "almalinux-release"],
               capture_output=True, check=False)
    version = _text(done).strip()
    if done.returncode != 0 or not version:
        raise ValueError("no almalinux-release version in the baseline rpm database at %s" % root)
    return version
