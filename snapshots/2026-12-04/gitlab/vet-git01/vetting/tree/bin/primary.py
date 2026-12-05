"""Read a repository's primary.xml into an index of its packages (story P1-F4-S3).

`parse_primary` and `open_metadata` are copied from lab/seed/dmz-acquire/bin/acquire_rpm.py
(commit f1ab045, story P1-F2-S3), which this job cannot import. The package loop in
`parse_primary` is the same code, apart from the error class: `Invalid` stands in for
`AcquireError`. The rest differs, because this file is read inside the enclave, and the DMZ chose
its bytes:
- the codec comes from the item's base name (`name`), or from the file's magic bytes. The local
  file is named by its sha256 and has no extension;
- `.zst` tries `compression.zstd`, then `zstandard`, then `zstd -dc` through a pipe, as
  `stage.py` does. `Unsupported` is raised only when none of the three can run;
- every stream is read through `_Guard`: at most MAX_PRIMARY_BYTES of XML, and no DOCTYPE or
  ENTITY declaration (real primary.xml has neither), so a zip bomb or an entity bomb stops early;
- an xz file that asks for more than MAX_XZ_MEMORY to unpack is refused;
- any failure to read the file is `Invalid`, whatever the decoder or the parser raised;
- the element stream is bounded (`_bounded_iterparse`): a depth limit, a limit on the number of
  children of the root and on the elements inside one of them. Each child of the root is dropped
  from the tree as soon as it ends, so memory follows the largest package, not the file size.
  The loop in `parse_primary` still says `ET.iterparse`: here `ET` is the small class below;
- each package also carries `checksum_type`.
The file has already passed S1's `repodata` check, so it is the one the signed repomd.xml lists.
Python 3.12, standard library only.
"""
import bz2
import contextlib
import gzip
import lzma
import os
import subprocess
import xml.etree.ElementTree as _ET

NS_COMMON = "{http://linux.duke.edu/metadata/common}"
MAX_PRIMARY_BYTES = 128 << 20   # decompressed XML beyond this is refused; real primary.xml files are tens of MB
MAX_XZ_MEMORY = 256 << 20       # an xz stream that needs more memory than this to unpack is refused
# Real repositories: BaseOS has about 1,100 packages, AppStream about 5,000, EPEL 20,000 to 30,000. A package
# has tens of elements, a few thousand for a kernel. The deepest is metadata > package > format >
# rpm:requires > rpm:entry, which is 5 levels. The limits below are far above all of that.
MAX_DEPTH = 6
MAX_ROOT_CHILDREN = 200_000     # packages in the index
MAX_CHILD_ELEMENTS = 100_000    # elements inside one package
BLOCK = 1 << 16
_EXT = {".gz": "gz", ".xz": "xz", ".bz2": "bz2", ".zst": "zst"}
_MAGIC = ((b"\x1f\x8b", "gz"), (b"\xfd7zXZ\x00", "xz"), (b"BZh", "bz2"), (b"\x28\xb5\x2f\xfd", "zst"))
_BAD_XML = (b"<!DOCTYPE", b"<!ENTITY")


class Unsupported(Exception):
    """A zstd file, and no way to read zstd here (the caller reports DECOMPRESS_UNSUPPORTED)."""


class Invalid(Exception):
    """The file cannot be read as a primary.xml, or it is over a size cap (the caller says why)."""

    def __init__(self, code, message):
        super().__init__(message[:300])  # a package name in it came from the DMZ
        self.code = code


class _Guard:
    """The decompressed bytes, read in blocks, with a size cap and no DOCTYPE or ENTITY.

    The scan for those two words is ASCII only, so it misses a UTF-16 file. Expat's own limit on
    entity expansion is the backstop for that, and the size cap bounds whatever is left.
    """
    def __init__(self, raw, limit):
        self._raw = raw
        self._left = limit
        self._tail = b""

    def read(self, size=-1):
        if size is None or size < 0 or size > BLOCK:
            size = BLOCK
        data = self._raw.read(size)
        self._left -= len(data)
        if self._left < 0:
            raise Invalid("METADATA_TOO_BIG", "primary.xml is over the size cap once decompressed")
        seen = self._tail + data
        if any(bad in seen for bad in _BAD_XML):
            raise Invalid("METADATA_INVALID", "primary.xml has a DOCTYPE or ENTITY declaration")
        self._tail = seen[-(len(_BAD_XML[0]) - 1):]
        return data


class _XzReader:
    """An xz file read through a decompressor with a memory limit (lzma.open has none)."""

    def __init__(self, raw):
        self._raw = raw
        self._d = lzma.LZMADecompressor(memlimit=MAX_XZ_MEMORY)

    def read(self, size):
        while not self._d.eof:
            if self._d.needs_input:
                chunk = self._raw.read(BLOCK)
                if not chunk:
                    raise EOFError("the xz stream ends early")
                out = self._d.decompress(chunk, size)
            else:
                out = self._d.decompress(b"", size)
            if out:
                return out
        return b""


class _Pipe:
    """The output of `zstd -dc`. Closing it kills a tool that is still running."""

    def __init__(self, proc):
        self._p = proc

    def read(self, size):
        data = self._p.stdout.read(size)
        if not data:
            rc = self._p.wait()
            if rc != 0:
                raise Invalid("METADATA_INVALID", "zstd -dc exited %s" % rc)
        return data

    def close(self):
        try:
            if self._p.poll() is None:
                self._p.kill()
            self._p.stdout.close()
        finally:
            self._p.wait()


def _codec(path, name):
    ext = os.path.splitext(name or os.path.basename(path))[1]
    if ext in _EXT:
        return _EXT[ext]
    with open(path, "rb") as f:
        head = f.read(8)
    return next((codec for magic, codec in _MAGIC if head.startswith(magic)), None)


def _zstd(stack, path, popen):
    """A zstd file's bytes: the Python modules first, then the zstd program."""
    try:
        from compression import zstd   # Python 3.14+
    except ImportError:
        zstd = None
    if zstd is not None:
        return stack.enter_context(zstd.open(path, "rb"))
    try:
        import zstandard
    except ImportError:
        zstandard = None
    if zstandard is not None:
        raw = stack.enter_context(open(path, "rb"))
        return stack.enter_context(zstandard.ZstdDecompressor().stream_reader(raw))
    try:
        proc = (popen or subprocess.Popen)(["zstd", "-dc", "--", path], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise Unsupported("%s is zstd; none of compression.zstd, python3-zstandard and the zstd program "
                          "is available" % os.path.basename(path)) from e
    return stack.enter_context(contextlib.closing(_Pipe(proc)))


@contextlib.contextmanager
def open_metadata(path, name=None, popen=None):
    """The decompressed bytes of a repodata file, as a stream. The codec comes from `name`'s
    extension (the item's base name), or from the file's first bytes when the name has none."""
    codec = _codec(path, name)
    with contextlib.ExitStack() as stack:
        if codec == "zst":
            f = _zstd(stack, path, popen)
        elif codec == "gz":
            f = stack.enter_context(gzip.open(path, "rb"))
        elif codec == "xz":
            f = _XzReader(stack.enter_context(open(path, "rb")))
        elif codec == "bz2":
            f = stack.enter_context(bz2.open(path, "rb"))
        else:
            f = stack.enter_context(open(path, "rb"))
        yield _Guard(f, MAX_PRIMARY_BYTES)


def _bounded_iterparse(source, events=("end",)):
    """ElementTree's `end` events for `source`, with limits on depth and on element counts.

    A child of the root is removed from the tree after the caller has read it, so a flat file of
    any length, or one with millions of tiny elements, does not pile up in memory.
    """
    if tuple(events) != ("end",):
        raise ValueError("only the end events are offered")
    depth = children = inside = 0
    root = None
    for event, el in _ET.iterparse(source, events=("start", "end")):
        if event == "start":
            depth += 1
            if root is None:
                root = el
            if depth > MAX_DEPTH:
                raise Invalid("METADATA_TOO_BIG", "primary.xml is nested more than %d levels deep" % MAX_DEPTH)
            if depth == 2:
                children += 1
                inside = 0
                if children > MAX_ROOT_CHILDREN:
                    raise Invalid("METADATA_TOO_BIG", "primary.xml has more than %d packages" % MAX_ROOT_CHILDREN)
            elif depth > 2:
                inside += 1
                if inside > MAX_CHILD_ELEMENTS:
                    raise Invalid("METADATA_TOO_BIG", "a package in primary.xml has more than %d elements"
                                  % MAX_CHILD_ELEMENTS)
            continue
        depth -= 1
        yield event, el
        if depth == 1:   # a child of the root has ended and been read
            el.clear()
            root.remove(el)


class ET:
    """What `parse_primary`'s loop calls `ET`, so the loop is the same text as in acquire_rpm.py."""
    iterparse = staticmethod(_bounded_iterparse)


def parse_primary(path, name=None, popen=None):
    """primary.xml(.gz/.zst/...) -> {(name, epoch, ver, rel, arch): {"href", "checksum_type", "sha256", "size"}}"""
    out = {}
    try:
        with open_metadata(path, name, popen) as f:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag != NS_COMMON + "package":
                    continue
                if el.get("type") == "rpm":
                    v, ck, loc, sz = (el.find(NS_COMMON + "version"), el.find(NS_COMMON + "checksum"),
                                      el.find(NS_COMMON + "location"), el.find(NS_COMMON + "size"))
                    if None in (v, ck, loc, sz):
                        raise Invalid("METADATA_INVALID",
                                      f"primary.xml: package {el.findtext(NS_COMMON + 'name')} is incomplete")
                    key = (el.findtext(NS_COMMON + "name"), int(v.get("epoch") or 0), v.get("ver"), v.get("rel"),
                           el.findtext(NS_COMMON + "arch"))
                    out[key] = {"href": loc.get("href"), "checksum_type": ck.get("type"),
                                "sha256": (ck.text or "").strip().lower(), "size": int(sz.get("package"))}
                el.clear()
    except (Unsupported, Invalid):
        raise
    except Exception as e:  # the DMZ chose these bytes: any decoder or parser failure is a verdict, not a crash
        raise Invalid("METADATA_INVALID", "primary.xml cannot be read: %s: %.200s" % (type(e).__name__, e)) from e
    return out
