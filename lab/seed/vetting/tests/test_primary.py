"""Tests for bin/primary.py (story P1-F4-S3): reading a signed primary.xml, whatever its compression.

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The behaviour tests always run. The copy test compares the package loop with the one in
lab/seed/dmz-acquire/bin/acquire_rpm.py and skips when that file is not in the checkout.
"""
import ast
import bz2
import gzip
import io
import lzma
import os
import shutil
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import primary  # noqa: E402

ACQUIRE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "dmz-acquire", "bin", "acquire_rpm.py")
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<metadata xmlns="http://linux.duke.edu/metadata/common" '
        'xmlns:rpm="http://linux.duke.edu/metadata/rpm" packages="3">\n')
SHA_A, SHA_B, SHA_C = "a" * 64, "b" * 64, "c" * 64
NO_ZSTD_MODULES = {"compression": None, "compression.zstd": None, "zstandard": None}


def package(name, ver, rel, arch, sha, size=100, epoch=0, ck="sha256", kind="rpm"):
    return ('<package type="%s"><name>%s</name><arch>%s</arch><version epoch="%d" ver="%s" rel="%s"/>'
            '<checksum type="%s" pkgid="YES">%s</checksum><size package="%d" installed="9" archive="9"/>'
            '<location href="Packages/%s-%s-%s.%s.rpm"/><format><rpm:license>MIT</rpm:license></format>'
            '</package>\n' % (kind, name, arch, epoch, ver, rel, ck, sha, size, name, ver, rel, arch))


PRIMARY = (HEAD + package("jq", "1.7.1", "13.el10_3", "x86_64", SHA_A, 4096)
           + package("gdbm", "1.23", "12.el10_0", "x86_64", SHA_B.upper(), 200, epoch=1)
           + package("hwdata", "0.379", "10.10.el10", "noarch", SHA_C)
           + package("ignored", "1", "1", "src", SHA_C, kind="srpm") + "</metadata>\n").encode()
JQ = ("jq", 0, "1.7.1", "13.el10_3", "x86_64")
GDBM = ("gdbm", 1, "1.23", "12.el10_0", "x86_64")
HWDATA = ("hwdata", 0, "0.379", "10.10.el10", "noarch")


class FakePopen:
    """A stand-in for subprocess.Popen: its stdout is `out`; it remembers whether it was killed."""

    def __init__(self, out, rc=0):
        self.stdout = out if hasattr(out, "read") else io.BytesIO(out)
        self.rc = rc
        self.killed = False

    def poll(self):
        return -9 if self.killed else None

    def kill(self):
        self.killed = True

    def wait(self):
        return -9 if self.killed else self.rc


class Endless:
    """XML that never ends."""

    def __init__(self):
        self.sent = 0

    def read(self, size):
        self.sent += size
        return HEAD.encode()[:size] if self.sent == size else b" " * size

    def close(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def write(self, data, name="file"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def assert_invalid(self, data, code=None, name=None, **kw):
        with self.assertRaises(primary.Invalid) as cm:
            primary.parse_primary(self.write(data), name, **kw)
        if code:
            self.assertEqual(cm.exception.code, code)
        return cm.exception


class ParseTests(Base):
    def check(self, index):
        self.assertEqual(set(index), {JQ, GDBM, HWDATA})  # the srpm element is not an rpm
        self.assertEqual(index[JQ], {"href": "Packages/jq-1.7.1-13.el10_3.x86_64.rpm", "checksum_type": "sha256",
                                     "sha256": SHA_A, "size": 4096})
        self.assertEqual(index[GDBM]["sha256"], SHA_B)  # lower-cased
        self.assertEqual(index[GDBM]["size"], 200)

    def test_parse_gzip_primary(self):
        path = self.write(gzip.compress(PRIMARY), "%s-primary.xml.gz" % SHA_A)
        self.check(primary.parse_primary(path, os.path.basename(path)))

    def test_parse_xz_and_bz2(self):
        self.check(primary.parse_primary(self.write(lzma.compress(PRIMARY), "x"), "p-primary.xml.xz"))
        self.check(primary.parse_primary(self.write(bz2.compress(PRIMARY), "b"), "p-primary.xml.bz2"))

    def test_plain_xml(self):
        self.check(primary.parse_primary(self.write(PRIMARY)))

    def test_codec_is_sniffed_when_the_name_has_no_extension(self):
        # The vet job's local file is named by its sha256, with no extension.
        for data in (gzip.compress(PRIMARY), lzma.compress(PRIMARY), bz2.compress(PRIMARY)):
            self.check(primary.parse_primary(self.write(data, SHA_A)))
            self.check(primary.parse_primary(self.write(data, SHA_A), SHA_A + "-primary.xml"))

    def test_checksum_type_is_reported(self):
        data = HEAD.encode() + package("jq", "1", "1", "noarch", "d" * 128, ck="sha512").encode() + b"</metadata>"
        index = primary.parse_primary(self.write(data))
        self.assertEqual(index[("jq", 0, "1", "1", "noarch")]["checksum_type"], "sha512")

    def test_empty_metadata_is_an_empty_index(self):
        self.assertEqual(primary.parse_primary(self.write(HEAD.encode() + b"</metadata>")), {})

    def test_many_packages_are_read_as_a_stream(self):
        body = "".join(package("p%d" % n, "1", "1", "noarch", SHA_A) for n in range(3000))
        index = primary.parse_primary(self.write(gzip.compress((HEAD + body + "</metadata>").encode())), "p.gz")
        self.assertEqual(len(index), 3000)


class ZstdTests(Base):
    def test_zstd_without_a_module_is_unsupported(self):
        path = self.write(b"\x28\xb5\x2f\xfd not really", "p-primary.xml.zst")
        def no_program(argv, **kw):
            raise FileNotFoundError("zstd")
        with mock.patch.dict(sys.modules, NO_ZSTD_MODULES):
            with self.assertRaises(primary.Unsupported):
                primary.parse_primary(path, "p-primary.xml.zst", popen=no_program)

    def test_zstd_is_sniffed_without_an_extension(self):
        path = self.write(b"\x28\xb5\x2f\xfd not really", SHA_A)
        fake = FakePopen(PRIMARY)
        with mock.patch.dict(sys.modules, NO_ZSTD_MODULES):
            index = primary.parse_primary(path, popen=lambda argv, **kw: fake)
        self.assertEqual(len(index), 3)

    def test_zstd_program_is_used_when_no_module_is_there(self):
        path = self.write(b"zstd bytes", "p-primary.xml.zst")
        fake, argv_seen = FakePopen(PRIMARY), []

        def popen(argv, **kw):
            argv_seen.append(argv)
            return fake
        with mock.patch.dict(sys.modules, NO_ZSTD_MODULES):
            index = primary.parse_primary(path, "p-primary.xml.zst", popen=popen)
        self.assertEqual(set(index), {JQ, GDBM, HWDATA})
        self.assertEqual(argv_seen[0][:2], ["zstd", "-dc"])
        self.assertEqual(argv_seen[0][-1], path)

    def test_zstandard_module_is_tried_before_the_program(self):
        class Decompressor:
            def stream_reader(self, raw):
                return io.BytesIO(PRIMARY)
        fake = mock.Mock(ZstdDecompressor=Decompressor)
        modules = dict(NO_ZSTD_MODULES, zstandard=fake)

        def popen(argv, **kw):
            raise AssertionError("the zstd program must not run when python3-zstandard is there")
        with mock.patch.dict(sys.modules, modules):
            index = primary.parse_primary(self.write(b"zstd bytes", "p.zst"), "p.zst", popen=popen)
        self.assertEqual(len(index), 3)

    def test_compression_zstd_is_tried_first(self):
        module = mock.Mock()
        module.open.side_effect = lambda path, mode: io.BytesIO(PRIMARY)
        modules = {"compression": mock.Mock(zstd=module), "compression.zstd": module, "zstandard": None}

        def popen(argv, **kw):
            raise AssertionError("the zstd program must not run when compression.zstd is there")
        with mock.patch.dict(sys.modules, modules):
            index = primary.parse_primary(self.write(b"zstd bytes", "p.zst"), "p.zst", popen=popen)
        self.assertEqual(len(index), 3)

    def test_zstd_program_failing_is_invalid(self):
        with mock.patch.dict(sys.modules, NO_ZSTD_MODULES):
            self.assert_invalid(b"zstd bytes", name="p.zst", popen=lambda argv, **kw: FakePopen(PRIMARY, rc=1))

    @unittest.skipUnless(shutil.which("zstd"), "the zstd program is not installed here")
    def test_real_zstd_file(self):
        packed = subprocess.run(["zstd", "-q", "-c"], input=PRIMARY, stdout=subprocess.PIPE, check=True).stdout
        index = primary.parse_primary(self.write(packed, SHA_A), SHA_A + "-primary.xml.zst")
        self.assertEqual(set(index), {JQ, GDBM, HWDATA})

    @unittest.skipUnless(shutil.which("zstd"), "the zstd program is not installed here")
    def test_real_zstd_file_that_is_damaged_is_invalid(self):
        packed = subprocess.run(["zstd", "-q", "-c"], input=PRIMARY, stdout=subprocess.PIPE, check=True).stdout
        self.assert_invalid(packed[: len(packed) // 2], name="p.zst")


class HostileTests(Base):
    """Bytes the DMZ chose: a verdict (Invalid) or a bounded read, never an unbounded one."""

    def test_gzip_bomb_stops_at_the_cap(self):
        bomb = gzip.compress(HEAD.encode() + b" " * (8 << 20), 9)
        self.assertLess(len(bomb), 100_000)
        with mock.patch.object(primary, "MAX_PRIMARY_BYTES", 1 << 20):
            self.assert_invalid(bomb, "METADATA_TOO_BIG", name="p.gz")

    def test_xz_and_bz2_bombs_stop_at_the_cap(self):
        for pack, name in ((lzma.compress, "p.xz"), (bz2.compress, "p.bz2")):
            with mock.patch.object(primary, "MAX_PRIMARY_BYTES", 1 << 20):
                self.assert_invalid(pack(HEAD.encode() + b" " * (8 << 20)), "METADATA_TOO_BIG", name=name)

    def test_xz_that_asks_for_too_much_memory_is_refused(self):
        filters = [{"id": lzma.FILTER_LZMA2, "dict_size": 8 << 20}]
        packed = lzma.compress(PRIMARY, format=lzma.FORMAT_XZ, filters=filters)
        with mock.patch.object(primary, "MAX_XZ_MEMORY", 1 << 20):
            self.assert_invalid(packed, name="p.xz")
        self.assertEqual(len(primary.parse_primary(self.write(packed), "p.xz")), 3)  # fine under the real limit

    def test_zstd_pipe_is_cut_at_the_cap_and_the_program_killed(self):
        fake = FakePopen(Endless())
        with mock.patch.dict(sys.modules, NO_ZSTD_MODULES), mock.patch.object(primary, "MAX_PRIMARY_BYTES", 1 << 20):
            self.assert_invalid(b"zstd", "METADATA_TOO_BIG", name="p.zst", popen=lambda argv, **kw: fake)
        self.assertTrue(fake.killed)
        self.assertLess(fake.stdout.sent, 4 << 20)

    def test_entity_expansion_is_refused_before_the_parser_sees_it(self):
        bomb = (b'<?xml version="1.0"?>\n<!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">'
                b'<!ENTITY c "&b;&b;&b;&b;&b;">]>\n<metadata xmlns="http://linux.duke.edu/metadata/common">&c;'
                b'</metadata>')
        err = self.assert_invalid(bomb)
        self.assertIn("DOCTYPE or ENTITY", str(err))
        err = self.assert_invalid(gzip.compress(bomb), name="p.gz")
        self.assertIn("DOCTYPE or ENTITY", str(err))

    def test_a_doctype_split_across_two_reads_is_still_refused(self):
        # Whitespace is legal before the root, so the parser accepts the first read, which ends in "<!DO".
        pad = b'<?xml version="1.0"?>'
        data = pad + b" " * (16384 - len(pad) - 4) + b"<!DOCTYPE a [<!ENTITY x 'y'>]>" + HEAD.encode() + b"</metadata>"
        self.assertEqual(data[16380:16384], b"<!DO")
        err = self.assert_invalid(data)
        self.assertIn("DOCTYPE or ENTITY", str(err))

    def test_bad_xml_is_invalid(self):
        for data in (b"", b"not xml", HEAD.encode() + b"<package", PRIMARY[:200], b"<a><b></a></b>"):
            self.assert_invalid(data, "METADATA_INVALID")

    def test_a_truncated_or_corrupt_archive_is_invalid(self):
        for packed, name in ((gzip.compress(PRIMARY)[:60], "p.gz"), (lzma.compress(PRIMARY)[:60], "p.xz"),
                             (bz2.compress(PRIMARY)[:60], "p.bz2"), (b"not gzip at all", "p.gz"),
                             (b"not xz at all", "p.xz"), (b"not bz2 at all", "p.bz2")):
            self.assert_invalid(packed, "METADATA_INVALID", name=name)

    def test_incomplete_package_and_bad_numbers_are_invalid(self):
        gap = HEAD + '<package type="rpm"><name>x</name><arch>noarch</arch></package></metadata>'
        self.assert_invalid(gap.encode(), "METADATA_INVALID")
        bad_epoch = HEAD + package("x", "1", "1", "noarch", SHA_A).replace('epoch="0"', 'epoch="one"') + "</metadata>"
        self.assert_invalid(bad_epoch.encode(), "METADATA_INVALID")
        bad_size = HEAD + package("x", "1", "1", "noarch", SHA_A).replace('package="100"', 'package="big"')
        self.assert_invalid((bad_size + "</metadata>").encode(), "METADATA_INVALID")

    def test_a_missing_file_is_invalid_not_an_exception(self):
        with self.assertRaises(primary.Invalid):
            primary.parse_primary(os.path.join(self.dir, "nothing"), "p.gz")

    def test_a_long_error_text_stays_short(self):
        data = HEAD + '<package type="rpm"><name>%s</name></package></metadata>' % ("n" * 100000)
        self.assertLess(len(str(self.assert_invalid(data.encode()))), 400)


def peak_of(func):
    """-> (result, peak bytes allocated by Python while `func` ran)."""
    tracemalloc.start()
    try:
        result = func()
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


class MemoryTests(Base):
    """The size cap bounds the bytes read; these bound the memory the parse itself holds."""

    def test_a_flat_hostile_file_is_refused_at_the_package_limit(self):
        data = gzip.compress(HEAD.encode() + b"<x/>" * 3000 + b"</metadata>")
        with mock.patch.object(primary, "MAX_ROOT_CHILDREN", 1000):
            err = self.assert_invalid(data, "METADATA_TOO_BIG", name="p.gz")
        self.assertIn("more than 1000 packages", str(err))

    def test_a_nested_hostile_file_is_refused_at_the_depth_limit(self):
        for depth in (primary.MAX_DEPTH + 1, 50, 5000):
            data = HEAD.encode() + b"<a>" * depth + b"</a>" * depth + b"</metadata>"
            err = self.assert_invalid(data, "METADATA_TOO_BIG")
            self.assertIn("levels deep", str(err))

    def test_a_package_with_too_many_elements_is_refused(self):
        data = HEAD.encode() + b'<package type="rpm">' + b"<x/>" * 500 + b"</package></metadata>"
        with mock.patch.object(primary, "MAX_CHILD_ELEMENTS", 100):
            err = self.assert_invalid(data, "METADATA_TOO_BIG")
        self.assertIn("more than 100 elements", str(err))

    def test_the_real_package_shape_is_within_the_depth_limit(self):
        # metadata > package > format > rpm:requires > rpm:entry is the deepest element in a real file.
        deep = package("jq", "1", "1", "noarch", SHA_A).replace(
            "<format>", '<format><rpm:requires><rpm:entry name="libc.so.6"/></rpm:requires>')
        self.assertEqual(len(primary.parse_primary(self.write((HEAD + deep + "</metadata>").encode()))), 1)

    def test_a_hostile_flat_file_at_real_limits_stays_small(self):
        data = self.write(gzip.compress(HEAD.encode() + b"<x/>" * 3_000_000 + b"</metadata>"), "flat.gz")
        def attempt():
            with self.assertRaises(primary.Invalid):
                primary.parse_primary(data, "flat.gz")
        _, peak = peak_of(attempt)
        self.assertLess(peak, 30 << 20)

    def test_a_big_but_legal_flat_file_keeps_memory_modest(self):
        # 5,000 packages with 40 dependency entries each: about 14 MB of XML. Memory is the index plus one package.
        entries = "<rpm:requires>%s</rpm:requires>" % ('<rpm:entry name="libfoo.so.1()(64bit)" flags="GE"/>' * 40)
        body = "".join(package("p%d" % n, "1", "1", "noarch", SHA_A).replace("<format>", "<format>" + entries)
                       for n in range(5000))
        raw = (HEAD + body + "</metadata>").encode()
        self.assertGreater(len(raw), 10 << 20)
        path = self.write(gzip.compress(raw), "big.gz")
        index, peak = peak_of(lambda: primary.parse_primary(path, "big.gz"))
        self.assertEqual(len(index), 5000)
        self.assertLess(peak, 30 << 20)

    def test_non_package_children_of_the_root_are_not_kept(self):
        data = self.write(gzip.compress(HEAD.encode() + b'<x a="1" b="2"/>' * 190_000 + b"</metadata>"), "x.gz")
        index, peak = peak_of(lambda: primary.parse_primary(data, "x.gz"))
        self.assertEqual(index, {})
        self.assertLess(peak, 20 << 20)


class CopyTests(unittest.TestCase):
    """The package loop is acquire_rpm.py's, apart from the error class."""

    @staticmethod
    def loop(tree):
        func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "parse_primary")
        return next(n for n in ast.walk(func) if isinstance(n, ast.For))

    def test_copy_matches_acquire(self):
        if not os.path.exists(ACQUIRE):
            self.skipTest("lab/seed/dmz-acquire is not in this checkout (the vetting project is seeded alone)")
        with open(ACQUIRE, encoding="utf-8") as f:
            theirs = self.loop(ast.parse(f.read()))
        with open(os.path.join(os.path.dirname(HERE), "bin", "primary.py"), encoding="utf-8") as f:
            ours = self.loop(ast.parse(f.read()))
        for node in ast.walk(theirs):
            if isinstance(node, ast.Name) and node.id == "AcquireError":
                node.id = "Invalid"
        self.assertEqual(ast.dump(ours), ast.dump(theirs))


if __name__ == "__main__":
    unittest.main()
