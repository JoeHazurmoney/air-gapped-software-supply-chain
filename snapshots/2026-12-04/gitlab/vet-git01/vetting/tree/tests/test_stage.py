"""Tests for bin/stage.py (story P1-F4-S2).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The fakes stand in for Nexus, the registry and `rpm2cpio`. The zstd tests run the real `zstd`,
which the job image has; they are skipped where it is missing.
"""
import errno
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import checks  # noqa: E402
import stage  # noqa: E402
from drop_map import Item  # noqa: E402
from nexus import NexusError  # noqa: E402
from tools import ToolError  # noqa: E402

RPM_LEAD = b"\xed\xab\xee\xdb"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
REG, DIR, LNK, CHR, FIFO, SOCK = 0o100644, 0o040755, 0o120777, 0o020666, 0o010644, 0o140755
STAGED = re.compile(r"^s[0-9]{6}$")
FREE = 1 << 50
MARKER = b"S2-VETTING-TEST-MARKER-7f3a"  # the harmless test signature in fixtures/clamav/test.ndb
DB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "clamav")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeNexus:
    def __init__(self, files):
        self.files = files  # qpath -> bytes
        self.downloads = []

    def download(self, repo, path, dest):
        self.downloads.append(path)
        with open(dest, "wb") as f:
            f.write(self.files[path])

    def size(self, repo, path):
        return len(self.files[path])


class FakeProc:
    def __init__(self, out, rc):
        self.stdout, self.returncode, self.killed = io.BytesIO(out), rc, False

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True


def fake_popen(out=b"", rc=0):
    calls = []

    def popen(argv, **kw):
        calls.append(argv)
        popen.last = FakeProc(out, rc)
        return popen.last
    popen.calls = calls
    popen.last = None
    return popen


def newc(entries, magic=b"070701", trailer=True, tail=b""):
    """cpio bytes. An entry is (name, mode, data) or (name, mode, data, nlink)."""
    out = b""
    for e in entries:
        name, mode, data = e[:3]
        nlink = e[3] if len(e) > 3 else 1
        raw = name.encode()  # the size field counts bytes, which is more than the letters for non-ASCII
        out += header(magic, mode, len(data), nlink, len(raw) + 1) + raw + b"\0"
        out += b"\0" * (-(110 + len(raw) + 1) % 4) + data + b"\0" * (-len(data) % 4)
    if trailer:
        out += newc([("TRAILER!!!", 0, b"")], magic, trailer=False)
    return out + tail


def header(magic, mode, size, nlink, namesize):
    fields = [1, mode, 0, 0, nlink, 0, size, 0, 0, 0, 0, namesize, 0]
    return magic + b"".join(b"%08X" % f for f in fields)


class FakeRegistry:
    """`blobs`: digest -> {filename: bytes} that copy_dir writes. `manifests`: digest -> raw bytes."""

    def __init__(self, blobs=None, manifests=None):
        self.blobs, self.manifests, self.copies = blobs or {}, manifests or {}, []

    def inspect_raw(self, repo, digest):
        return self.manifests[digest]

    def copy_dir(self, repo, digest, dest, policy):
        self.copies.append((repo, digest, dest, policy))
        os.makedirs(dest)
        with open(os.path.join(dest, "manifest.json"), "w") as f:
            f.write("{}")
        with open(os.path.join(dest, "version"), "w") as f:
            f.write("Directory Transport Version: 1.1\n")
        for name, data in self.blobs[digest].items():
            with open(os.path.join(dest, name), "wb") as f:
                f.write(data)


def file_item(path, data, product_id="syft"):
    return Item(path, "file", sha256=sha(data), qpath="sha256/%s/%s" % (sha(data), os.path.basename(path)),
                product_id=product_id)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.work = os.path.join(self.tmp, "work")
        self.root = os.path.join(self.tmp, "root")
        os.mkdir(self.work)
        os.mkdir(self.root)
        free = mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=FREE))
        free.start()
        self.addCleanup(free.stop)

    def stager(self, nexus=None, registry=None, popen=None, **kw):
        ctx = checks.Ctx(nexus or FakeNexus({}), None, registry, self.work, None)
        return stage.Stager(ctx, self.root, popen=popen or fake_popen(), **kw)

    def read(self, staged):
        with open(staged.path, "rb") as f:
            return f.read()

    def listed(self, path):
        return sorted(os.listdir(path))


class FileTests(Base):
    def test_plain_file_is_staged_once(self):
        data = b"plain bytes"
        item = file_item("content/raw/syft/syft.tgz", data)
        nexus = FakeNexus({item.qpath: data})
        s = self.stager(nexus)
        out = list(s.stage(item))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].label, "content/raw/syft/syft.tgz")
        self.assertEqual(out[0].item_path, "content/raw/syft/syft.tgz")
        self.assertFalse(out[0].unpack_failed or out[0].over_cap)
        self.assertEqual(self.read(out[0]), data)
        self.assertEqual(os.path.dirname(out[0].path), self.root)
        self.assertRegex(os.path.basename(out[0].path), STAGED)
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])
        self.assertEqual(self.listed(self.work), [])  # the fetched copy moved, none left behind
        self.assertEqual(nexus.downloads, [item.qpath])

    def test_staged_names_never_repeat(self):
        a, b = file_item("a/x", b"one"), file_item("b/y", b"two")
        s = self.stager(FakeNexus({a.qpath: b"one", b.qpath: b"two"}))
        names = [st.path for it in (a, b) for st in s.stage(it)]
        self.assertEqual(len(set(names)), 2)

    def test_rpm_yields_file_and_payload(self):
        data = RPM_LEAD + b"an rpm"
        item = file_item("content/rpm/alma/pkg-1.rpm", data)
        popen = fake_popen(out=newc([("./a", REG, b"payload bytes")]))
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item))
        # the member comes first, then the RPM itself, which is moved only once rpm2cpio is done
        self.assertEqual([o.label for o in out],
                         ["content/rpm/alma/pkg-1.rpm (payload member ./a)", "content/rpm/alma/pkg-1.rpm"])
        self.assertEqual([self.read(o) for o in out], [b"payload bytes", data])
        self.assertEqual(popen.calls[0][0], "rpm2cpio")
        self.assertFalse(any(o.unpack_failed or o.over_cap for o in out))

    def test_rpm_file_still_exists_if_the_caller_deletes_each_file_as_it_goes(self):
        data = RPM_LEAD + b"an rpm"
        item = file_item("p.rpm", data)
        out = []
        popen = fake_popen(out=newc([("a", REG, b"cpio")]))
        for st in self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item):
            out.append(self.read(st))
            os.remove(st.path)
        self.assertEqual(out, [b"cpio", data])

    def test_broken_rpm_marks_unpack_failed(self):
        data = RPM_LEAD + b"junk"
        item = file_item("p.rpm", data)
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=fake_popen(out=b"partial", rc=1)).stage(item))
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].unpack_failed)
        self.assertEqual(out[0].label, "p.rpm")
        self.assertEqual(self.read(out[0]), data)  # the raw file is what gets scanned
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])

    def test_a_tool_that_cannot_start_marks_unpack_failed(self):
        data = RPM_LEAD + b"junk"
        item = file_item("p.rpm", data)

        def popen(argv, **kw):
            raise FileNotFoundError("rpm2cpio")
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item))
        self.assertEqual([(o.unpack_failed, self.read(o)) for o in out], [(True, data)])

    @unittest.skipUnless(shutil.which("zstd"), "zstd is not installed here")
    def test_zstd_is_replaced_by_its_contents(self):
        import subprocess
        plain = b"hello zstd " * 50
        packed = subprocess.run(["zstd", "-c", "-q"], input=plain, capture_output=True, check=True).stdout
        self.assertEqual(packed[:4], ZSTD_MAGIC)
        item = file_item("content/raw/grype-db/db.tar.zst", packed)
        out = list(self.stager(FakeNexus({item.qpath: packed}), popen=subprocess.Popen).stage(item))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].label, "content/raw/grype-db/db.tar.zst (unpacked)")
        self.assertEqual(self.read(out[0]), plain)
        self.assertFalse(out[0].over_cap or out[0].unpack_failed)
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])
        self.assertEqual(self.listed(self.work), [])

    @unittest.skipUnless(shutil.which("zstd"), "zstd is not installed here")
    def test_zstd_over_the_cap_is_a_limit(self):
        import subprocess
        packed = subprocess.run(["zstd", "-c", "-q"], input=b"\0" * 4096, capture_output=True, check=True).stdout
        item = file_item("big.zst", packed)
        out = list(self.stager(FakeNexus({item.qpath: packed}), popen=subprocess.Popen,
                               max_unpack=1024).stage(item))
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].over_cap)
        self.assertFalse(out[0].unpack_failed)
        self.assertEqual(os.path.getsize(out[0].path), 1024)
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])

    def test_output_exactly_at_the_cap_is_not_a_limit(self):
        data = ZSTD_MAGIC + b"x"
        item = file_item("a.zst", data)
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=fake_popen(out=b"z" * 1024),
                               max_unpack=1024).stage(item))
        self.assertEqual((out[0].over_cap, os.path.getsize(out[0].path)), (False, 1024))

    def test_a_cut_stream_kills_the_tool(self):
        data = ZSTD_MAGIC + b"x"
        item = file_item("a.zst", data)
        procs = []

        def popen(argv, **kw):
            procs.append(FakeProc(b"z" * 5000, -9))  # a killed tool exits non-zero; that is not a failure
            return procs[-1]
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen, max_unpack=1024).stage(item))
        self.assertTrue(procs[0].killed)
        self.assertEqual((out[0].over_cap, out[0].unpack_failed), (True, False))

    def test_broken_zstd_marks_unpack_failed_and_keeps_the_raw_file(self):
        data = ZSTD_MAGIC + b"junk"
        item = file_item("a.zst", data)
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=fake_popen(out=b"part", rc=1)).stage(item))
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].unpack_failed)
        self.assertEqual(self.read(out[0]), data)
        self.assertEqual(out[0].label, "a.zst")

    def test_the_tool_is_run_as_a_list_with_the_file_last(self):
        data = ZSTD_MAGIC + b"x"
        item = file_item("a.zst", data)
        popen = fake_popen(out=b"ok")
        list(self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item))
        argv = popen.calls[0]
        self.assertEqual(argv[:2], ["zstd", "-dc"])
        self.assertEqual(len(argv), 3)


class NoSpaceTests(Base):
    def test_no_space_raises_before_fetch(self):
        data = b"some file"
        item = file_item("a", data)
        nexus = FakeNexus({item.qpath: data})
        with mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=stage.SCAN_TEMP_RESERVE + 8)):
            with self.assertRaises(OSError) as cm:
                list(self.stager(nexus).stage(item))
        self.assertEqual(str(cm.exception), "NO_SPACE need %d bytes, %d free"
                         % (len(data) + stage.SCAN_TEMP_RESERVE, stage.SCAN_TEMP_RESERVE + 8))
        self.assertEqual(nexus.downloads, [])

    def test_enough_space_is_free_equal_to_size_plus_reserve(self):
        data = b"some file"
        item = file_item("a", data)
        with mock.patch.object(stage.shutil, "disk_usage",
                               return_value=mock.Mock(free=len(data) + stage.SCAN_TEMP_RESERVE)):
            self.assertEqual(len(list(self.stager(FakeNexus({item.qpath: data})).stage(item))), 1)

    def test_no_space_raises_before_an_image_copy(self):
        d = "sha256:" + "1" * 64
        manifest = json.dumps({"config": {"size": 10}, "layers": [{"size": 100}, {"size": 1000}]}).encode()
        reg = FakeRegistry(manifests={d: manifest}, blobs={d: {}})
        item = Item("images/gl", "image", images=[{"platform": "linux/amd64", "digest": d}], product_id="gl")
        free = stage.SCAN_TEMP_RESERVE + 1109
        with mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=free)):
            with self.assertRaises(OSError) as cm:
                list(self.stager(registry=reg).stage(item))
        self.assertEqual(str(cm.exception), "NO_SPACE need %d bytes, %d free" % (1110 + stage.SCAN_TEMP_RESERVE, free))
        self.assertEqual(reg.copies, [])

    def test_no_space_raises_before_each_ocp_archive_fetch(self):
        tar = tar_bytes([("a", b"1")])
        item = Item("ocp/x", "ocp", files=[("ocp/x/a.tar", sha(tar), "q/a")], product_id="m")
        nexus = FakeNexus({"q/a": tar})
        with mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=0)):
            with self.assertRaises(OSError):
                list(self.stager(nexus).stage(item))
        self.assertEqual(nexus.downloads, [])


class ImageTests(Base):
    def make(self):
        shared = b"the shared layer"
        ca, cb, la = b"config a", b"config b", b"only in a"
        da, db = "sha256:" + "a" * 64, "sha256:" + "b" * 64
        reg = FakeRegistry(
            manifests={da: json.dumps({"config": {"size": 8}, "layers": [{"size": 16}]}).encode(),
                       db: json.dumps({"config": {"size": 8}, "layers": [{"size": 16}]}).encode()},
            blobs={da: {sha(ca): ca, sha(shared): shared},
                   db: {sha(cb): cb, sha(shared): shared}})
        item = Item("images/gl", "image", product_id="gl",
                    images=[{"platform": "linux/amd64", "digest": da, "tag": "1"},
                            {"platform": "linux/arm64", "digest": db, "tag": "1"}])
        return reg, item, (ca, cb, shared, la)

    def test_image_blobs_deduplicated_across_platforms(self):
        reg, item, (ca, cb, shared, _) = self.make()
        s = self.stager(registry=reg)
        out = list(s.stage(item))
        self.assertEqual(len(out), 3)
        self.assertEqual(sorted(self.read(o) for o in out), sorted([ca, cb, shared]))
        labels = {o.label for o in out}
        self.assertIn("images/gl linux/amd64 sha256:" + sha(ca), labels)
        self.assertIn("images/gl linux/arm64 sha256:" + sha(cb), labels)
        self.assertIn("images/gl linux/amd64 sha256:" + sha(shared), labels)  # the first platform to hold it
        self.assertEqual(len(reg.copies), 2)
        self.assertEqual(s.not_scanned, [])

    def test_image_copy_goes_to_a_folder_inside_root_that_is_removed_after(self):
        reg, item, _ = self.make()
        out = list(self.stager(registry=reg).stage(item))
        for _repo, _digest, dest, _policy in reg.copies:
            self.assertEqual(os.path.dirname(dest), self.root)
            self.assertFalse(os.path.exists(dest))
        self.assertEqual(reg.copies[0][:2], ("gl", "sha256:" + "a" * 64))
        names = self.listed(self.root)
        self.assertEqual(len([n for n in names if STAGED.match(n)]), len(out))
        self.assertEqual([n for n in names if not STAGED.match(n)], ["policy.json"])

    def test_policy_json_is_written_once(self):
        reg, item, _ = self.make()
        list(self.stager(registry=reg).stage(item))
        policies = {c[3] for c in reg.copies}
        self.assertEqual(policies, {os.path.join(self.root, "policy.json")})
        with open(os.path.join(self.root, "policy.json")) as f:
            self.assertEqual(json.load(f), {"default": [{"type": "insecureAcceptAnything"}]})

    def test_image_without_product_id_is_not_scanned(self):
        reg, item, _ = self.make()
        item.product_id = None
        s = self.stager(registry=reg)
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])
        self.assertEqual(reg.copies, [])

    def test_image_with_no_stored_manifest_is_not_scanned(self):
        item = Item("images/gl", "image", images=[], product_id="gl")
        s = self.stager(registry=FakeRegistry())
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])

    def test_a_digest_that_is_not_a_digest_is_not_scanned(self):
        reg = FakeRegistry()
        item = Item("images/gl", "image", product_id="gl", images=[{"platform": "p", "digest": "--evil"}])
        s = self.stager(registry=reg)
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])
        self.assertEqual(reg.copies, [])

    def test_a_zstd_layer_is_replaced_by_its_contents(self):
        layer = ZSTD_MAGIC + b"packed"
        d = "sha256:" + "c" * 64
        reg = FakeRegistry(manifests={d: b'{"layers": [{"size": 1}]}'}, blobs={d: {sha(layer): layer}})
        item = Item("images/gl", "image", product_id="gl", images=[{"platform": "linux/amd64", "digest": d}])
        out = list(self.stager(registry=reg, popen=fake_popen(out=b"unpacked layer")).stage(item))
        self.assertEqual([self.read(o) for o in out], [b"unpacked layer"])
        self.assertTrue(out[0].label.endswith("sha256:" + sha(layer) + " (unpacked)"))

    def test_a_manifest_that_is_not_json_still_copies_with_the_reserve_check_only(self):
        d = "sha256:" + "d" * 64
        reg = FakeRegistry(manifests={d: b"not json"}, blobs={d: {"e" * 64: b"blob"}})
        item = Item("images/gl", "image", product_id="gl", images=[{"platform": "p", "digest": d}])
        self.assertEqual(len(list(self.stager(registry=reg).stage(item))), 1)


class NothingStagedTests(Base):
    """An item that stages nothing must be flagged, or Task 6 would read it as clean."""

    def test_ocp_item_with_no_archives_is_not_scanned(self):
        item = Item("ocp/mirror", "ocp", files=[], product_id="m")
        s = self.stager()
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])

    def test_ocp_archive_with_only_a_directory_and_a_link_is_not_scanned(self):
        def extra(tf):
            d = tarfile.TarInfo("dir")
            d.type = tarfile.DIRTYPE
            tf.addfile(d)
            ln = tarfile.TarInfo("link")
            ln.type, ln.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tf.addfile(ln)
        tar = tar_bytes([], extra)
        item = Item("ocp/mirror", "ocp", files=[("ocp/mirror/a.tar", sha(tar), "q/a")], product_id="m")
        s = self.stager(FakeNexus({"q/a": tar}))
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])
        self.assertEqual(s.unreadable, [])

    def test_image_copy_with_a_symlink_blob_is_unreadable(self):
        d = "sha256:" + "a" * 64

        class LinkRegistry(FakeRegistry):
            def copy_dir(self, repo, digest, dest, policy):
                super().copy_dir(repo, digest, dest, policy)
                try:
                    os.symlink("/etc/passwd", os.path.join(dest, "f" * 64))
                except (OSError, NotImplementedError, AttributeError):
                    os.mkdir(os.path.join(dest, "f" * 64))  # no symlinks here: a folder is not a regular file either
        good = b"a good blob"
        reg = LinkRegistry(manifests={d: b"{}"}, blobs={d: {sha(good): good}})
        item = Item("images/gl", "image", product_id="gl", images=[{"platform": "linux/amd64", "digest": d}])
        s = self.stager(registry=reg)
        out = list(s.stage(item))
        self.assertEqual([self.read(o) for o in out], [good])  # the regular blob is still scanned
        self.assertEqual(s.unreadable, [item])
        self.assertEqual(s.not_scanned, [])

    def test_image_copy_with_only_manifest_and_version_is_not_scanned(self):
        d = "sha256:" + "a" * 64
        reg = FakeRegistry(manifests={d: b"{}"}, blobs={d: {}})
        item = Item("images/gl", "image", product_id="gl", images=[{"platform": "linux/amd64", "digest": d}])
        s = self.stager(registry=reg)
        self.assertEqual(list(s.stage(item)), [])
        self.assertEqual(s.not_scanned, [item])

    def test_an_item_that_staged_files_is_not_flagged(self):
        data = b"plain"
        item = file_item("a", data)
        s = self.stager(FakeNexus({item.qpath: data}))
        self.assertEqual(len(list(s.stage(item))), 1)
        self.assertEqual((s.not_scanned, s.unreadable), ([], []))


def tar_bytes(members, extra=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:", format=tarfile.PAX_FORMAT) as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        if extra:
            extra(tf)
    return buf.getvalue()


class OcpTests(Base):
    def run_ocp(self, tar, popen=None):
        item = Item("ocp/mirror", "ocp", files=[("ocp/mirror/a.tar", sha(tar), "q/a")], product_id="m")
        s = self.stager(FakeNexus({"q/a": tar}), popen=popen)
        return s, list(s.stage(item)), item

    def test_ocp_member_names_never_become_paths(self):
        names = ["../../etc/x", "a\nOK fake", "y" * 10000]
        tar = tar_bytes([(n, ("data of %d" % i).encode()) for i, n in enumerate(names)])
        s, out, item = self.run_ocp(tar)
        self.assertEqual(len(out), 3)
        for o, n in zip(out, names):
            self.assertEqual(os.path.dirname(o.path), self.root)
            self.assertRegex(os.path.basename(o.path), STAGED)
            self.assertEqual(o.label, "ocp/mirror a.tar: " + n)  # raw: Task 6 cleans labels
        self.assertEqual([self.read(o) for o in out], [b"data of 0", b"data of 1", b"data of 2"])
        self.assertEqual(sorted(os.listdir(self.root)), sorted(os.path.basename(o.path) for o in out))
        self.assertEqual(self.listed(self.tmp), ["root", "work"])  # nothing escaped
        self.assertEqual(self.listed(self.work), [])
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))

    def test_only_regular_members_are_staged(self):
        def extra(tf):
            d = tarfile.TarInfo("dir")
            d.type = tarfile.DIRTYPE
            tf.addfile(d)
            ln = tarfile.TarInfo("link")
            ln.type, ln.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tf.addfile(ln)
        s, out, _ = self.run_ocp(tar_bytes([("file", b"x")], extra))
        self.assertEqual([o.label for o in out], ["ocp/mirror a.tar: file"])

    def test_a_member_of_an_unknown_type_is_staged(self):
        def extra(tf):
            q = tarfile.TarInfo("hidden")
            q.type = b"Q"
            body = b"data with " + MARKER
            q.size = len(body)
            tf.addfile(q, io.BytesIO(body))
        s, out, item = self.run_ocp(tar_bytes([("file", b"x")], extra))
        self.assertEqual([o.label for o in out], ["ocp/mirror a.tar: file", "ocp/mirror a.tar: hidden"])
        self.assertEqual(self.read(out[1]), b"data with " + MARKER)
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))

    @unittest.skipUnless(shutil.which("clamscan"), "clamscan is not installed")
    def test_real_clamscan_finds_the_marker_in_a_member_of_an_unknown_type(self):
        from clamscan import ClamScan
        from tools import Tools

        def extra(tf):
            q = tarfile.TarInfo("hidden")
            q.type = b"Q"
            body = b"data with " + MARKER
            q.size = len(body)
            tf.addfile(q, io.BytesIO(body))
        s, out, _ = self.run_ocp(tar_bytes([("file", b"x")], extra))
        clam_tmp = os.path.join(self.tmp, "clamtmp")
        os.mkdir(clam_tmp)
        got = ClamScan(Tools(), DB_DIR, clam_tmp, 1, room=lambda: 10 ** 6).scan([o.path for o in out])
        self.assertEqual([got[o.path].kind for o in out], ["ok", "found"])

    def test_a_non_regular_member_that_holds_data_marks_unreadable(self):
        for kind in (tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            with self.subTest(kind=kind):
                def extra(tf):
                    d = tarfile.TarInfo("odd")
                    d.type = kind
                    d.linkname = "x"
                    d.size = 5
                    tf.addfile(d, io.BytesIO(b"abcde"))
                s, out, item = self.run_ocp(tar_bytes([("good", b"g")], extra))
                self.assertEqual(s.unreadable, [item])
                self.assertEqual([o.label for o in out], ["ocp/mirror a.tar: good"])

    def test_a_member_that_is_zstd_is_unpacked(self):
        tar = tar_bytes([("layer", ZSTD_MAGIC + b"z")])
        s, out, _ = self.run_ocp(tar, popen=fake_popen(out=b"plain"))
        self.assertEqual([(o.label, self.read(o)) for o in out], [("ocp/mirror a.tar: layer (unpacked)", b"plain")])

    def test_every_archive_of_the_item_is_read(self):
        t1, t2 = tar_bytes([("m", b"1")]), tar_bytes([("m", b"2")])
        item = Item("ocp/mirror", "ocp", product_id="m",
                    files=[("ocp/mirror/a.tar", sha(t1), "q/a"), ("ocp/mirror/b.tar", sha(t2), "q/b")])
        out = list(self.stager(FakeNexus({"q/a": t1, "q/b": t2})).stage(item))
        self.assertEqual([o.label for o in out], ["ocp/mirror a.tar: m", "ocp/mirror b.tar: m"])

    def test_sparse_member_marks_unreadable(self):
        def extra(tf):
            ti = tarfile.TarInfo("sparse-placeholder")
            ti.size = 5
            ti.pax_headers = {"GNU.sparse.name": "s", "GNU.sparse.map": "0,5", "GNU.sparse.size": str(10 ** 15),
                              "GNU.sparse.realsize": str(10 ** 15), "GNU.sparse.numblocks": "1",
                              "GNU.sparse.major": "0", "GNU.sparse.minor": "1"}
            tf.addfile(ti, io.BytesIO(b"x" * 5))
        s, out, item = self.run_ocp(tar_bytes([("good", b"g")], extra))
        self.assertEqual(s.unreadable, [item])
        self.assertEqual([o.label for o in out], ["ocp/mirror a.tar: good"])  # members before it are still scanned
        self.assertEqual(self.listed(self.work), [])
        self.assertEqual(len(os.listdir(self.root)), 1)  # no staged file for the sparse member

    def test_a_tar_that_cannot_be_read_marks_unreadable(self):
        s, out, item = self.run_ocp(b"this is not a tar file" * 100)
        self.assertEqual((out, s.unreadable), ([], [item]))
        self.assertEqual(self.listed(self.work), [])

    def test_a_cut_short_tar_marks_unreadable(self):
        tar = tar_bytes([("big", b"y" * 5000)])[:2000]
        s, out, item = self.run_ocp(tar)
        self.assertEqual(s.unreadable, [item])

    def test_too_many_members_marks_unreadable_and_stops_the_archive(self):
        tar = tar_bytes([("m%d" % i, b"x") for i in range(5)])
        with mock.patch.object(stage.check_ocp, "MAX_MEMBERS", 3):
            s, out, item = self.run_ocp(tar)
        self.assertEqual(s.unreadable, [item])
        self.assertEqual(len(out), 3)

    def test_an_item_is_listed_once_even_if_two_archives_are_bad(self):
        bad = b"junk" * 200
        item = Item("ocp/mirror", "ocp", product_id="m",
                    files=[("ocp/mirror/a.tar", sha(bad), "q/a"), ("ocp/mirror/b.tar", sha(bad), "q/b")])
        s = self.stager(FakeNexus({"q/a": bad, "q/b": bad}))
        list(s.stage(item))
        self.assertEqual(s.unreadable, [item])

    def test_the_archive_is_deleted_when_the_item_is_done(self):
        s, out, _ = self.run_ocp(tar_bytes([("m", b"1")]))
        self.assertEqual(self.listed(self.work), [])


class RpmPayloadTests(Base):
    """Each regular member of an RPM's payload is its own staged file, so ClamAV's budget is per member."""

    def run_rpm(self, cpio, rc=0, **kw):
        data = RPM_LEAD + b"an rpm"
        item = file_item("p.rpm", data)
        s = self.stager(FakeNexus({item.qpath: data}), popen=fake_popen(out=cpio, rc=rc), **kw)
        return s, list(s.stage(item)), item

    def fresh_root(self):
        shutil.rmtree(self.root)
        os.mkdir(self.root)

    def assert_unreadable_outcome(self, out):
        """Today's outcome for a payload that cannot be read: the raw RPM alone, marked unpack_failed."""
        self.assertEqual([(o.label, o.unpack_failed, o.over_cap) for o in out], [("p.rpm", True, False)])
        self.assertEqual(self.read(out[0]), RPM_LEAD + b"an rpm")
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])

    def test_each_regular_member_is_its_own_file_and_the_rest_are_skipped(self):
        cpio = newc([("./usr", DIR, b""), ("./usr/bin/a", REG, b"aaaaa"), ("./usr/bin/l", LNK, b"a"),
                     ("./usr/lib/b", REG, b"bb"), ("./empty", REG, b"")])
        s, out, item = self.run_rpm(cpio)
        self.assertEqual([o.label for o in out], ["p.rpm (payload member ./usr/bin/a)",
                                                  "p.rpm (payload member ./usr/lib/b)", "p.rpm"])
        self.assertEqual([self.read(o) for o in out[:2]], [b"aaaaa", b"bb"])
        for o in out:
            self.assertEqual(os.path.dirname(o.path), self.root)
            self.assertRegex(os.path.basename(o.path), STAGED)
            self.assertEqual(o.item_path, "p.rpm")
            self.assertFalse(o.unpack_failed or o.over_cap)
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))
        self.assertEqual(self.listed(self.root), sorted(os.path.basename(o.path) for o in out))

    def test_a_crc_cpio_is_read_too(self):
        s, out, _ = self.run_rpm(newc([("./a", REG, b"abc")], magic=b"070702"))
        self.assertEqual([self.read(o) for o in out[:1]], [b"abc"])
        self.assertFalse(out[-1].unpack_failed)

    def test_hard_links_carry_their_data_with_the_last_link_only(self):
        cpio = newc([("./one", REG, b"", 3), ("./two", REG, b"", 3), ("./three", REG, b"shared data", 3)])
        s, out, _ = self.run_rpm(cpio)
        self.assertEqual([o.label for o in out], ["p.rpm (payload member ./three)", "p.rpm"])
        self.assertEqual(self.read(out[0]), b"shared data")
        self.assertFalse(out[-1].unpack_failed)

    def test_member_names_never_become_paths_and_short_labels_keep_them_raw(self):
        names = ["../../etc/x", "a\nOK fake", "y" * 150]
        s, out, _ = self.run_rpm(newc([(n, REG, b"d") for n in names]))
        self.assertEqual([o.label for o in out[:3]], ["p.rpm (payload member %s)" % n for n in names])
        self.assertEqual(self.listed(self.tmp), ["root", "work"])
        self.assertEqual(self.listed(self.work), [])

    def test_a_long_member_name_is_cut_in_the_label_but_not_in_the_data(self):
        long_name = "./" + "n" * 3998
        s, out, _ = self.run_rpm(newc([(long_name, REG, b"d"), ("./short", REG, b"e")]))
        self.assertEqual(out[0].label, "p.rpm (payload member %s…)" % long_name[:stage.MEMBER_NAME_MAX - 1])
        self.assertEqual(len(out[0].label), len("p.rpm (payload member )") + stage.MEMBER_NAME_MAX)
        self.assertEqual(out[1].label, "p.rpm (payload member ./short)")  # a short name is left alone
        self.assertEqual([self.read(o) for o in out[:2]], [b"d", b"e"])

    def test_a_full_disk_while_writing_a_member_is_no_space_and_leaves_no_partial_file(self):
        import errno
        real_open = open

        def full_open(path, mode="r", *a, **kw):
            f = real_open(path, mode, *a, **kw)
            if "w" in mode and os.path.dirname(path) == self.root:
                class Full:
                    def write(self, data):
                        raise OSError(errno.ENOSPC, "No space left on device")

                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        f.close()
                return Full()
            return f
        data = RPM_LEAD + b"an rpm"
        item = file_item("p.rpm", data)
        st = self.stager(FakeNexus({item.qpath: data}), popen=fake_popen(out=newc([("./a", REG, b"abc")])))
        with mock.patch("builtins.open", full_open):
            with self.assertRaises(OSError) as cm:
                list(st.stage(item))
        self.assertTrue(str(cm.exception).startswith("NO_SPACE"))
        self.assertEqual(self.listed(self.root), [])  # no partial member file

    def test_a_member_may_be_larger_than_one_block(self):
        big = os.urandom(stage.BLOCK * 2 + 3)
        s, out, _ = self.run_rpm(newc([("./big", REG, big), ("./after", REG, b"x")]))
        self.assertEqual([self.read(o) for o in out[:2]], [big, b"x"])

    def test_a_payload_that_is_not_cpio_gives_the_unreadable_outcome(self):
        self.assert_unreadable_outcome(self.run_rpm(b"070701 a cpio")[1])

    def test_each_kind_of_bad_cpio_gives_the_unreadable_outcome(self):
        good = newc([("./a", REG, b"abcd")])
        long_name = stage.CPIO_NAME_MAX + 1
        bad = {
            "empty": (b"", 0),
            "bad magic": (b"070700" + good[6:], 0),
            "non-hex field": (good[:20] + b"zz" + good[22:], 0),
            "signed field": (good[:6] + b"+" + good[7:], 0),
            "short header": (good[:50], 0),
            "no trailer": (newc([("./a", REG, b"abcd")], trailer=False), 0),
            "truncated data": (good[:good.index(b"abcd") + 2], 0),
            "truncated name": (good[:112], 0),
            "name length zero": (header(b"070701", REG, 0, 1, 0), 0),
            "oversize name": (header(b"070701", REG, 0, 1, long_name) + b"a" * long_name, 0),
            "name without NUL": (header(b"070701", REG, 0, 1, 3) + b"abc" + b"\0" * 3, 0),
            "name padding not zero": (good[:114] + b"X" + good[115:], 0),
            "data padding not zero": (newc([("./a", REG, b"abc")]).replace(b"abc\0", b"abcX", 1), 0),
            "data after the trailer": (good + b"junk", 0),
            "too much after the trailer": (good + b"\0" * (stage.CPIO_SLACK + 1), 0),
            "directory with data": (newc([("./d", DIR, b"hidden")]), 0),
            "symlink with a long target": (newc([("./l", LNK, b"t" * (stage.CPIO_LINK_MAX + 1))]), 0),
            "trailer with data": (newc([("TRAILER!!!", 0, b"data")], trailer=False), 0),
            "tool fails after a clean stream": (good, 1),
        }
        for what, (cpio, rc) in bad.items():
            with self.subTest(what):
                self.fresh_root()
                out = self.run_rpm(cpio, rc=rc)[1]
                self.assertEqual((out[-1].label, out[-1].unpack_failed), ("p.rpm", True))
                self.assertTrue(all(not o.unpack_failed for o in out[:-1]))

    def test_a_truncated_member_leaves_no_partial_file_behind(self):
        cpio = newc([("./a", REG, b"abcdefgh")])
        self.assert_unreadable_outcome(self.run_rpm(cpio[:cpio.index(b"abcdefgh") + 3])[1])

    def test_a_member_staged_before_a_bad_header_is_still_scanned(self):
        s, out, _ = self.run_rpm(newc([("./a", REG, b"good")], trailer=False, tail=b"070701 broken"))
        self.assertEqual([(o.label, o.unpack_failed) for o in out],
                         [("p.rpm (payload member ./a)", False), ("p.rpm", True)])

    def test_a_tool_that_cannot_start_gives_the_unreadable_outcome(self):
        data = RPM_LEAD + b"an rpm"
        item = file_item("p.rpm", data)

        def popen(argv, **kw):
            raise FileNotFoundError("rpm2cpio")
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item))
        self.assert_unreadable_outcome(out)

    def test_a_device_pipe_or_unknown_member_flags_the_rpm(self):
        for what, mode in (("char device", CHR), ("fifo", FIFO), ("socket", SOCK), ("unknown", 0o170000)):
            with self.subTest(what):
                self.fresh_root()
                s, out, item = self.run_rpm(newc([("./a", REG, b"x"), ("./dev", mode, b""), ("./b", REG, b"y")]))
                self.assertEqual([o.label for o in out],
                                 ["p.rpm (payload member ./a)", "p.rpm (payload member ./b)", "p.rpm"])
                # the payload was unpacked, so the RPM is not `unpack_failed`; the item is marked unreadable
                self.assertFalse(any(o.unpack_failed for o in out))
                self.assertEqual((s.unreadable, s.not_scanned), ([item], []))

    def test_data_in_a_device_member_is_scanned_not_hidden(self):
        s, out, item = self.run_rpm(newc([("./dev", CHR, b"hidden " + MARKER)]))
        self.assertEqual([o.label for o in out], ["p.rpm (payload member ./dev)", "p.rpm"])
        self.assertEqual(self.read(out[0]), b"hidden " + MARKER)
        self.assertEqual(s.unreadable, [item])
        self.assertFalse(out[-1].unpack_failed)

    def test_an_rpm_with_no_files_scans_the_rpm_itself_and_is_not_flagged(self):
        s, out, item = self.run_rpm(newc([("./usr", DIR, b""), ("./l", LNK, b"x"), ("./e", REG, b"")]))
        self.assertEqual([(o.label, o.unpack_failed) for o in out], [("p.rpm", False)])
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))  # the RPM was a staged file: Task 5's rule is met

    def test_over_the_cap_across_members_cuts_the_member_that_crosses_it(self):
        cpio = newc([("./a", REG, b"a" * 600), ("./b", REG, b"b" * 600), ("./c", REG, b"c" * 10)])
        s, out, _ = self.run_rpm(cpio, max_unpack=1000)
        self.assertEqual([(o.label, o.over_cap) for o in out],
                         [("p.rpm (payload member ./a)", False), ("p.rpm (payload member ./b)", True),
                          ("p.rpm", False)])
        self.assertEqual([os.path.getsize(o.path) for o in out[:2]], [600, 400])  # cut at the cap
        self.assertFalse(out[-1].unpack_failed)

    def test_the_cut_stops_the_tool(self):
        procs = []

        def popen(argv, **kw):
            procs.append(FakeProc(newc([("./a", REG, b"a" * 5000)]), -9))  # killed: not a failure
            return procs[-1]
        data = RPM_LEAD + b"x"
        item = file_item("p.rpm", data)
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen, max_unpack=1000).stage(item))
        self.assertTrue(procs[0].killed)
        self.assertEqual([(o.over_cap, o.unpack_failed) for o in out], [(True, False), (False, False)])

    def test_members_exactly_at_the_cap_are_not_a_limit(self):
        s, out, _ = self.run_rpm(newc([("./a", REG, b"a" * 600), ("./b", REG, b"b" * 400)]), max_unpack=1000)
        self.assertFalse(any(o.over_cap for o in out))
        self.assertEqual([os.path.getsize(o.path) for o in out[:2]], [600, 400])

    def test_a_member_after_the_cap_is_staged_empty_and_is_a_limit(self):
        s, out, _ = self.run_rpm(newc([("./a", REG, b"a" * 1000), ("./b", REG, b"b")]), max_unpack=1000)
        self.assertEqual([(o.label, o.over_cap) for o in out[:2]],
                         [("p.rpm (payload member ./a)", False), ("p.rpm (payload member ./b)", True)])

    def test_a_closed_generator_stops_the_tool(self):
        procs = []

        def popen(argv, **kw):
            procs.append(FakeProc(newc([("./a", REG, b"x"), ("./b", REG, b"y")]), 0))
            return procs[-1]
        data = RPM_LEAD + b"x"
        item = file_item("p.rpm", data)
        gen = self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item)
        next(gen)
        gen.close()
        self.assertTrue(procs[0].killed)

    def test_an_rpm_inside_a_payload_is_staged_as_a_file_not_unpacked_again(self):
        inner = RPM_LEAD + b"inner"
        s, out, _ = self.run_rpm(newc([("./inner.rpm", REG, inner)]))
        self.assertEqual([self.read(o) for o in out[:1]], [inner])
        self.assertEqual(len(out), 2)

    @unittest.skipUnless(shutil.which("clamscan"), "clamscan is not installed")
    def test_real_clamscan_finds_the_marker_in_one_member_and_the_label_names_it(self):
        from clamscan import ClamScan
        from tools import Tools
        s, out, _ = self.run_rpm(newc([("./clean", REG, b"x"), ("./bad", REG, b"data with " + MARKER)]))
        clam_tmp = os.path.join(self.tmp, "clamtmp")
        os.mkdir(clam_tmp)
        got = ClamScan(Tools(), DB_DIR, clam_tmp, 1, room=lambda: 10 ** 6).scan([o.path for o in out])
        self.assertEqual([got[o.path].kind for o in out], ["ok", "found", "ok"])
        self.assertEqual(out[1].label, "p.rpm (payload member ./bad)")

    @unittest.skipUnless(shutil.which("zstd"), "zstd is not installed here")
    def test_a_zstd_member_is_unpacked_like_a_tar_member(self):
        import subprocess
        packed = subprocess.run(["zstd", "-c", "-q"], input=b"plain " * 40, capture_output=True, check=True).stdout
        cpio_popen = fake_popen(out=newc([("./z.zst", REG, packed)]))

        def popen(argv, **kw):
            return cpio_popen(argv, **kw) if argv[0] == "rpm2cpio" else subprocess.Popen(argv, **kw)
        data = RPM_LEAD + b"x"
        item = file_item("p.rpm", data)
        out = list(self.stager(FakeNexus({item.qpath: data}), popen=popen).stage(item))
        self.assertEqual([o.label for o in out], ["p.rpm (payload member ./z.zst) (unpacked)", "p.rpm"])
        self.assertEqual(self.read(out[0]), b"plain " * 40)


class RawTarTests(Base):
    """A raw .tar, .tar.gz or .tgz is staged member by member, then as the whole file (story P1-F1-S9)."""

    @staticmethod
    def targz(members, extra=None, mode="w:gz"):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode=mode, format=tarfile.PAX_FORMAT) as tf:
            for name, data in members:
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            if extra:
                extra(tf)
        return buf.getvalue()

    def run_raw(self, data, path="content/raw/snort/rules.tar.gz", popen=None, **kw):
        item = file_item(path, data, product_id="snort")
        s = self.stager(FakeNexus({item.qpath: data}), popen=popen, **kw)
        return s, list(s.stage(item)), item

    def test_suffixes_are_the_plan_values(self):
        self.assertEqual(stage.RAW_TAR_SUFFIXES, (".tar", ".tar.gz", ".tgz"))

    def test_raw_tar_gz_stages_members_then_the_file(self):
        data = self.targz([("a.rules", b"alert one"), ("dir/b.rules", b"alert two")])
        s, out, item = self.run_raw(data)
        self.assertEqual([o.label for o in out], [
            "content/raw/snort/rules.tar.gz (member a.rules)",
            "content/raw/snort/rules.tar.gz (member dir/b.rules)",
            "content/raw/snort/rules.tar.gz"])
        self.assertEqual([self.read(o) for o in out], [b"alert one", b"alert two", data])
        self.assertEqual({o.item_path for o in out}, {"content/raw/snort/rules.tar.gz"})
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))
        self.assertFalse(any(o.over_cap or o.unpack_failed for o in out))
        self.assertEqual(self.listed(self.work), [])

    def test_each_suffix_is_read_as_a_tar_whatever_its_case(self):
        for path, mode in (("a.tar", "w:"), ("a.tgz", "w:gz"), ("A.TAR.GZ", "w:gz"), ("a.Tgz", "w:gz")):
            with self.subTest(path=path):
                data = self.targz([("m", b"x")], mode=mode)
                s, out, _ = self.run_raw(data, path=path)
                self.assertEqual([o.label for o in out], ["%s (member m)" % path, path])

    def test_raw_tar_member_names_never_become_paths(self):
        names = ["../../etc/x", "a\nOK fake", "y" * 10000]
        data = self.targz([(n, ("data of %d" % i).encode()) for i, n in enumerate(names)])
        s, out, item = self.run_raw(data)
        self.assertEqual(len(out), 4)
        prefix, suffix = "content/raw/snort/rules.tar.gz (member ", ")"
        for o, n in zip(out, names):
            self.assertEqual(os.path.dirname(o.path), self.root)
            self.assertRegex(os.path.basename(o.path), STAGED)
            self.assertTrue(o.label.startswith(prefix) and o.label.endswith(suffix))
            shown = o.label[len(prefix):-len(suffix)]
            self.assertLessEqual(len(shown), stage.MEMBER_NAME_MAX)
            self.assertTrue(n.startswith(shown.rstrip("…")))
        self.assertEqual(out[0].label, prefix + "../../etc/x" + suffix)  # raw: Task 6 cleans labels
        self.assertEqual([self.read(o) for o in out[:3]], [b"data of 0", b"data of 1", b"data of 2"])
        self.assertEqual(sorted(os.listdir(self.root)), sorted(os.path.basename(o.path) for o in out))
        self.assertEqual(self.listed(self.tmp), ["root", "work"])  # nothing escaped
        self.assertEqual((s.unreadable, s.not_scanned), ([], []))

    def test_raw_gzip_bomb_is_over_cap(self):
        data = self.targz([("bomb", b"\0" * (4 << 20))])
        self.assertLess(len(data), 10000)
        s, out, item = self.run_raw(data, max_unpack=1024)
        self.assertEqual(len(out), 2)  # the cut member, then the whole file
        self.assertTrue(out[0].over_cap)
        self.assertFalse(out[1].over_cap)
        self.assertEqual(os.path.getsize(out[0].path), 1024)
        self.assertEqual(self.read(out[1]), data)
        used = sum(os.path.getsize(os.path.join(self.root, n)) for n in os.listdir(self.root))
        self.assertLessEqual(used, 1024 + len(data))
        self.assertEqual(self.listed(self.work), [])

    def test_the_cap_is_for_all_members_together(self):
        data = self.targz([("a", b"1" * 600), ("b", b"2" * 600), ("c", b"3" * 10)])
        s, out, _ = self.run_raw(data, max_unpack=1000)
        self.assertEqual([os.path.getsize(o.path) for o in out[:2]], [600, 400])
        self.assertEqual([o.over_cap for o in out], [False, True, False])  # "c" is never read
        self.assertEqual(len(out), 3)

    def test_members_exactly_at_the_cap_are_not_a_limit(self):
        data = self.targz([("a", b"1" * 500), ("b", b"2" * 500)])
        s, out, _ = self.run_raw(data, max_unpack=1000)
        self.assertFalse(any(o.over_cap for o in out))
        self.assertEqual(len(out), 3)

    def test_too_many_members_is_unreadable(self):
        data = self.targz([("m%d" % i, b"x") for i in range(5)])
        with mock.patch.object(stage.check_ocp, "MAX_MEMBERS", 3):
            s, out, item = self.run_raw(data)
        self.assertEqual(s.unreadable, [item])
        self.assertEqual(len(out), 4)  # three members, then the whole file
        self.assertEqual(self.read(out[-1]), data)

    def test_corrupt_gzip_is_unreadable(self):
        good = self.targz([("m", b"x" * 5000)])
        for name, data in (("cut", good[:len(good) // 2]), ("junk", good[:20] + b"\xff" * 200),
                           ("not gzip", b"\x1f\x8b" + b"not gzip at all" * 20)):
            with self.subTest(name=name):
                s, out, item = self.run_raw(data)
                self.assertEqual(s.unreadable, [item])
                self.assertEqual(self.read(out[-1]), data)  # the whole file is still staged
                self.assertEqual(out[-1].label, "content/raw/snort/rules.tar.gz")
                self.assertEqual(self.listed(self.work), [])

    # ---- what a header can make us read ----

    @staticmethod
    def record(typeflag, claim, body=b""):
        """A header block of the given type that claims `claim` bytes of data, then `body` padded to a block."""
        ti = tarfile.TarInfo("././@Record")
        ti.type, ti.size = typeflag, claim
        pad = b"\0" * (-len(body) % 512)
        return ti.tobuf(tarfile.GNU_FORMAT, "utf-8", "surrogateescape") + body + pad

    def gz(self, raw):
        import gzip
        return gzip.compress(raw, 1)

    def peak_while_staging(self, data, **kw):
        import tracemalloc
        tracemalloc.start()
        try:
            s, out, item = self.run_raw(data, **kw)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        return s, out, item, peak

    def test_a_huge_pax_record_is_refused_before_it_is_read(self):
        claim = 64 << 20
        raw = self.record(tarfile.XHDTYPE, claim, b"\0" * claim) + self.targ_plain([("after", b"x")])
        data = self.gz(raw)
        self.assertLess(len(data), 200000)
        s, out, item, peak = self.peak_while_staging(data)
        self.assertEqual(s.unreadable, [item])
        self.assertEqual([o.label for o in out], ["content/raw/snort/rules.tar.gz"])  # the whole file only
        self.assertEqual(self.read(out[0]), data)
        self.assertLess(peak, 8 << 20)

    def test_a_huge_gnu_long_name_is_refused_before_it_is_read(self):
        for flag in (tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK, tarfile.XGLTYPE):
            with self.subTest(flag=flag):
                claim = 64 << 20
                data = self.gz(self.record(flag, claim, b"\0" * claim) + self.targ_plain([("after", b"x")]))
                s, out, item, peak = self.peak_while_staging(data)
                self.assertEqual(s.unreadable, [item])
                self.assertEqual(self.read(out[-1]), data)
                self.assertLess(peak, 8 << 20)

    @staticmethod
    def gnu_sparse_chain(blocks):
        """A GNU `S` member whose header says "more map blocks follow", for `blocks` blocks in a row."""
        def octal(n, width):
            return (("%0" + str(width - 1) + "o") % n).encode() + b"\0"
        head = bytearray(512)
        head[0:4] = b"aaaa"
        head[100:108], head[108:116], head[116:124] = octal(0o644, 8), octal(0, 8), octal(0, 8)
        head[124:136], head[136:148] = octal(0, 12), octal(0, 12)
        head[156:157] = b"S"
        head[257:265] = b"ustar  \0"
        head[386:398], head[398:410] = octal(1, 12), octal(1, 12)
        head[482] = 1  # isextended
        head[483:495] = octal(1, 12)
        head[148:156] = b" " * 8
        head[148:156] = ("%06o\0 " % sum(head)).encode()
        more = bytearray(512)
        for i in range(21):
            more[i * 24:i * 24 + 12], more[i * 24 + 12:i * 24 + 24] = octal(1, 12), octal(1, 12)
        more[504] = 1
        last = bytearray(more)
        last[504] = 0
        return bytes(head) + bytes(more) * (blocks - 1) + bytes(last) + b"\0" * 1024

    @staticmethod
    def pax_sparse_map(pairs):
        """A pax `GNU.sparse` 1.0 member: the map of `pairs` pairs sits in the data area."""
        def rec(key, value):
            text = " %s=%s\n" % (key, value)
            n = len(text) + 1
            while len(str(n)) + len(text) != n:
                n = len(str(n)) + len(text)
            return ("%d%s" % (n, text)).encode()
        pax = (rec("GNU.sparse.major", "1") + rec("GNU.sparse.minor", "0")
               + rec("GNU.sparse.realsize", "1") + rec("GNU.sparse.name", "x"))
        out = io.BytesIO()
        hdr = tarfile.TarInfo("PaxHeaders/x")
        hdr.type, hdr.size = tarfile.XHDTYPE, len(pax)
        out.write(hdr.tobuf(format=tarfile.USTAR_FORMAT) + pax + b"\0" * (-len(pax) % 512))
        sparse_map = ("%d\n" % pairs).encode() + b"1\n" * (2 * pairs)
        member = tarfile.TarInfo("x")
        member.size = len(sparse_map)
        out.write(member.tobuf(format=tarfile.USTAR_FORMAT) + sparse_map
                  + b"\0" * (-len(sparse_map) % 512) + b"\0" * 1024)
        return out.getvalue()

    def test_a_sparse_member_is_refused_before_its_map_is_read(self):
        # tarfile reads a sparse map before it yields the member, so the later `issparse()` check is too late.
        for name, raw in (("GNU S chain", self.gnu_sparse_chain(100000)),
                          ("pax 1.0 map", self.pax_sparse_map(5000000))):
            with self.subTest(name=name):
                data = self.gz(raw)
                s, out, item, peak = self.peak_while_staging(data)
                self.assertEqual(s.unreadable, [item])
                self.assertEqual([o.label for o in out], ["content/raw/snort/rules.tar.gz"])
                self.assertEqual(self.read(out[0]), data)
                self.assertLess(peak, 8 << 20)

    def test_a_pax_record_at_the_bound_is_still_read(self):
        body = b"19 path=" + b"p" * 10 + b"\n"  # "<length> key=value", and the length counts itself
        raw = self.record(tarfile.XHDTYPE, len(body), body) + self.targ_plain([("after", b"x")])
        s, out, item = self.run_raw(self.gz(raw))
        self.assertEqual(s.unreadable, [])
        self.assertEqual([o.label for o in out],
                         ["content/raw/snort/rules.tar.gz (member " + "p" * 10 + ")",
                          "content/raw/snort/rules.tar.gz"])

    def test_a_chain_of_records_stops_at_the_byte_count(self):
        each = 60 << 10  # under the record bound, so only the byte count can stop the chain
        raw = b"".join(self.record(tarfile.XHDTYPE, each, bytes(each)) for _ in range(100))
        raw += self.targ_plain([("after", b"x")])
        s, out, item, peak = self.peak_while_staging(self.gz(raw), max_unpack=1024)
        self.assertEqual(s.unreadable, [item])
        self.assertEqual(len(out), 1)
        self.assertLess(peak, 8 << 20)

    def test_a_long_chain_of_records_at_the_bound_stays_small(self):
        # tarfile recurses once per record, so the chain ends at Python's recursion limit. Each record
        # is held until then, so the bound on one record is what bounds the total.
        each = stage.RAW_TAR_RECORD_MAX
        raw = b"".join(self.record(tarfile.XHDTYPE, each, bytes(each)) for _ in range(240))
        raw += self.targ_plain([("after", b"x")])
        data = self.gz(raw)
        s, out, item, peak = self.peak_while_staging(data)  # the default cap: only the bound applies
        self.assertLess(peak, 32 << 20)
        self.assertEqual(self.read(out[-1]), data)  # the whole file is staged either way

    def test_the_record_bound_is_small_and_the_hook_it_needs_exists(self):
        self.assertLessEqual(stage.RAW_TAR_RECORD_MAX, 64 << 10)
        for hook in ("_proc_member", "_proc_sparse", "_proc_gnusparse_00", "_proc_gnusparse_01",
                     "_proc_gnusparse_10"):
            self.assertTrue(callable(getattr(tarfile.TarInfo, hook, None)), hook)

    def test_a_plain_tar_is_counted_too(self):
        claim = 64 << 20
        data = self.record(tarfile.XHDTYPE, claim, b"\0" * claim) + self.targ_plain([("after", b"x")])
        s, out, item, peak = self.peak_while_staging(data, path="a.tar")
        self.assertEqual(s.unreadable, [item])
        self.assertLess(peak, 8 << 20)

    def test_a_header_that_claims_more_than_the_cap_with_little_data_is_not_a_no_space(self):
        # The space check is for the claim cut to what is left under max_unpack, not the raw claim.
        member = tarfile.TarInfo("liar")
        member.size = 1 << 40
        raw = member.tobuf(tarfile.GNU_FORMAT, "utf-8", "surrogateescape") + b"real bytes" + b"\0" * 502
        free = mock.Mock(free=1024 + stage.SCAN_TEMP_RESERVE)
        with mock.patch.object(stage.shutil, "disk_usage", return_value=free):
            s, out, item = self.run_raw(self.gz(raw), max_unpack=1024)
        self.assertEqual(s.unreadable, [item])  # the stream ends inside the member
        self.assertEqual([o.label for o in out], ["content/raw/snort/rules.tar.gz"])
        self.assertEqual(self.listed(self.root), [os.path.basename(out[0].path)])  # no partial member left

    @staticmethod
    def targ_plain(members):
        return RawTarTests.targz(members, mode="w:")

    def test_plain_bytes_named_tgz_are_unreadable_but_staged(self):
        s, out, item = self.run_raw(b"this is not a tar file" * 100, path="a.tgz")
        self.assertEqual((len(out), s.unreadable), (1, [item]))

    def test_a_sparse_member_is_unreadable_and_earlier_members_are_still_scanned(self):
        def extra(tf):
            ti = tarfile.TarInfo("sparse-placeholder")
            ti.size = 5
            ti.pax_headers = {"GNU.sparse.name": "s", "GNU.sparse.map": "0,5", "GNU.sparse.size": str(10 ** 15),
                              "GNU.sparse.realsize": str(10 ** 15), "GNU.sparse.numblocks": "1",
                              "GNU.sparse.major": "0", "GNU.sparse.minor": "1"}
            tf.addfile(ti, io.BytesIO(b"x" * 5))
        s, out, item = self.run_raw(self.targz([("good", b"g")], extra))
        self.assertEqual(s.unreadable, [item])
        self.assertEqual(len(out), 2)  # the good member, then the whole file
        self.assertEqual(self.read(out[0]), b"g")

    def test_a_non_regular_member_that_holds_data_is_unreadable(self):
        for kind in (tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            with self.subTest(kind=kind):
                def extra(tf):
                    d = tarfile.TarInfo("odd")
                    d.type = kind
                    d.linkname = "x"
                    d.size = 5
                    tf.addfile(d, io.BytesIO(b"abcde"))
                s, out, item = self.run_raw(self.targz([("good", b"g")], extra))
                self.assertEqual(s.unreadable, [item])
                self.assertEqual(len(out), 2)

    def test_directories_and_links_without_data_are_skipped(self):
        def extra(tf):
            d = tarfile.TarInfo("dir")
            d.type = tarfile.DIRTYPE
            tf.addfile(d)
            ln = tarfile.TarInfo("link")
            ln.type, ln.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tf.addfile(ln)
        s, out, item = self.run_raw(self.targz([("file", b"x")], extra))
        self.assertEqual(len(out), 2)
        self.assertEqual(s.unreadable, [])

    def test_a_member_of_an_unknown_type_is_staged(self):
        def extra(tf):
            q = tarfile.TarInfo("hidden")
            q.type = b"Q"
            body = b"data with " + MARKER
            q.size = len(body)
            tf.addfile(q, io.BytesIO(body))
        s, out, item = self.run_raw(self.targz([("file", b"x")], extra))
        self.assertEqual(self.read(out[1]), b"data with " + MARKER)
        self.assertEqual(s.unreadable, [])

    def test_a_zstd_member_is_unpacked_and_an_rpm_member_is_not_expanded(self):
        data = self.targz([("layer", ZSTD_MAGIC + b"z"), ("p.rpm", RPM_LEAD + b"x")])
        popen = fake_popen(out=b"plain")
        s, out, _ = self.run_raw(data, path="a.tar.gz", popen=popen)
        self.assertEqual([o.label for o in out],
                         ["a.tar.gz (member layer) (unpacked)", "a.tar.gz (member p.rpm)", "a.tar.gz"])
        self.assertEqual(self.read(out[0]), b"plain")
        self.assertEqual([c[0] for c in popen.calls], ["zstd"])  # no rpm2cpio for a member

    def test_zip_and_plain_files_are_staged_whole(self):
        for path, data in (("a.zip", b"PK\x03\x04" + b"z" * 50), ("a.rules", b"alert tcp any any"),
                           ("a.tar.gz.sig", b"sig"), ("tar", b"x")):
            with self.subTest(path=path):
                s, out, item = self.run_raw(data, path=path)
                self.assertEqual([o.label for o in out], [path])
                self.assertEqual(self.read(out[0]), data)
                self.assertEqual((s.unreadable, s.not_scanned), ([], []))

    def test_a_full_disk_while_writing_a_member_is_no_space(self):
        data = self.targz([("m", b"x" * 100)])
        real_open = open

        def full(path, mode="r", *a, **kw):
            f = real_open(path, mode, *a, **kw)
            if "w" in mode and str(path).startswith(self.root):
                class Full:
                    def __enter__(self_):
                        return self_

                    def __exit__(self_, *exc):
                        f.close()

                    def write(self_, b):
                        raise OSError(28, "No space left on device")
                return Full()
            return f
        item = file_item("a.tgz", data)
        s = self.stager(FakeNexus({item.qpath: data}))
        with mock.patch("builtins.open", full):
            with self.assertRaisesRegex(OSError, "NO_SPACE"):
                list(s.stage(item))
        self.assertEqual(self.listed(self.root), [])

    @unittest.skipUnless(shutil.which("clamscan"), "clamscan is not installed")
    def test_real_marker_in_a_raw_tar_member_is_found(self):
        from clamscan import ClamScan
        from tools import Tools
        data = self.targz([("clean.rules", b"alert nothing"), ("bad.rules", b"alert with " + MARKER)])
        s, out, _ = self.run_raw(data)
        clam_tmp = os.path.join(self.tmp, "clamtmp")
        os.mkdir(clam_tmp)
        got = ClamScan(Tools(), DB_DIR, clam_tmp, 1, room=lambda: 10 ** 6).scan([o.path for o in out])
        self.assertEqual([got[o.path].kind for o in out[:2]], ["ok", "found"])
        self.assertEqual(out[1].label, "content/raw/snort/rules.tar.gz (member bad.rules)")


class SurfaceTests(Base):
    def test_defaults_are_the_plan_values(self):
        self.assertEqual(stage.MAX_UNPACK_BYTES, 4 * 1024 ** 3)
        self.assertEqual(stage.SCAN_TEMP_RESERVE, 5 * 1024 ** 3)

    def test_staged_defaults(self):
        st = stage.Staged("/r/s000001", "a", "a")
        self.assertEqual((st.unpack_failed, st.over_cap), (False, False))

    def test_hash_mismatch_is_a_map_error_not_a_staged_file(self):
        from drop_map import MapError
        item = file_item("a", b"real")
        with self.assertRaises(MapError):
            list(self.stager(FakeNexus({item.qpath: b"tampered"})).stage(item))
        self.assertEqual(self.listed(self.root), [])

    def test_a_nexus_fault_passes_through(self):
        class Down(FakeNexus):
            def download(self, repo, path, dest):
                raise NexusError("GET: Nexus answered 500")
        item = file_item("a", b"real")
        with self.assertRaises(NexusError):
            list(self.stager(Down({item.qpath: b"real"})).stage(item))


class RpmTreeTests(unittest.TestCase):
    """`unpack_rpm_tree` writes an RPM's payload as a real tree, for syft. Hostile names never leave it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = os.path.join(tmp.name, "tree")
        os.mkdir(self.dest)
        free = mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=FREE))
        free.start()
        self.addCleanup(free.stop)
        self.outside = tmp.name

    def unpack(self, cpio, rc=0, **kw):
        popen = fake_popen(out=cpio, rc=rc)
        counts = stage.unpack_rpm_tree("/in/p.rpm", self.dest, popen=popen, **kw)
        self.popen = popen
        return counts

    def tree(self):
        found = []
        for base, dirs, files in os.walk(self.dest):
            for n in dirs + files:
                found.append(os.path.relpath(os.path.join(base, n), self.dest).replace(os.sep, "/"))
        return sorted(found)

    def test_rpm_tree_writes_files_and_dirs(self):
        counts = self.unpack(newc([("./usr", DIR, b""), ("./usr/bin", DIR, b""), ("./usr/bin/a", 0o100755, b"aaaaa"),
                                   ("./etc/b.conf", REG, b"bb"), ("./empty", REG, b"")]))
        self.assertEqual(self.tree(), ["empty", "etc", "etc/b.conf", "usr", "usr/bin", "usr/bin/a"])
        with open(os.path.join(self.dest, "usr/bin/a"), "rb") as f:
            self.assertEqual(f.read(), b"aaaaa")
        self.assertEqual(self.popen.calls, [["rpm2cpio", "/in/p.rpm"]])
        self.assertEqual((counts["files"], counts["bytes"], counts["cut"], counts["unreadable"]), (3, 7, False, False))
        self.assertEqual(counts["dirs"], 3)  # usr, usr/bin and the one made for etc/b.conf
        self.assertNotEqual(os.stat(os.path.join(self.dest, "usr/bin/a")).st_mode & 0o111, 0)
        self.assertEqual(os.stat(os.path.join(self.dest, "etc/b.conf")).st_mode & 0o111, 0)

    def test_rpm_tree_never_escapes(self):
        long_name = "./" + "x" * 5000
        counts = self.unpack(newc([("../escape", REG, b"1"), ("./a/../../escape2", REG, b"2"),
                                   ("/abs/path", REG, b"3"), ("./new\nline", REG, b"4"),
                                   ("./ctl\x07bell", REG, b"5"), (long_name, REG, b"6"),
                                   ("./a//b", REG, b"7"), ("./a/./b", REG, b"8"), ("./ok", REG, b"9")]))
        self.assertEqual(self.tree(), ["ok"])
        self.assertEqual(counts["files"], 1)
        self.assertEqual(counts["skipped_path"], 7)  # ../, a/../.., absolute, newline, control, a//b, a/./b
        self.assertEqual(counts["skipped_long"], 1)
        self.assertEqual(sorted(os.listdir(self.outside)), ["tree"])  # nothing beside the tree

    def test_rpm_tree_skips_symlinks_and_devices(self):
        counts = self.unpack(newc([("./l", LNK, b"/etc/passwd"), ("./dev", CHR, b""), ("./pipe", FIFO, b""),
                                   ("./sock", SOCK, b""), ("./ok", REG, b"1")]))
        self.assertEqual(self.tree(), ["ok"])
        self.assertEqual((counts["skipped_symlink"], counts["skipped_special"]), (1, 3))

    def test_rpm_tree_does_not_follow_an_earlier_name_into_a_file(self):
        counts = self.unpack(newc([("./a", REG, b"file"), ("./a/b", REG, b"under a file"), ("./c", DIR, b""),
                                   ("./c", REG, b"file over a dir")]))
        self.assertEqual(self.tree(), ["a", "c"])
        self.assertEqual(counts["skipped_path"], 2)

    def test_rpm_tree_stops_at_cap(self):
        counts = self.unpack(newc([("./a", REG, b"aaaa"), ("./b", REG, b"bbbbbb"), ("./c", REG, b"c")]), max_bytes=8)
        self.assertEqual(self.tree(), ["a"])  # b would cross the cap, so it is not written half
        self.assertTrue(counts["cut"])
        self.assertTrue(self.popen.calls and self.popen.last.killed)

    def test_rpm_tree_joins_hard_links(self):
        cpio = newc([("./one", REG, b"", 2), ("./two", REG, b"shared", 2), ("./solo", REG, b"x")])
        counts = self.unpack(cpio)
        self.assertEqual(self.tree(), ["one", "solo", "two"])
        with open(os.path.join(self.dest, "one"), "rb") as f:
            self.assertEqual(f.read(), b"shared")
        self.assertEqual(counts["bytes"], 7)  # a link costs no second copy

    def test_rpm_tree_unreadable_payload_is_reported_not_raised(self):
        counts = self.unpack(b"this is not cpio at all, not even close, not even close, not even close, not even.......")
        self.assertTrue(counts["unreadable"])
        counts = self.unpack(newc([("./a", REG, b"1")]), rc=1)
        self.assertTrue(counts["unreadable"])  # the tool failed

    def test_rpm_tree_missing_rpm2cpio_is_a_tool_error(self):
        def popen(argv, **kw):
            raise FileNotFoundError()
        with self.assertRaises(ToolError):
            stage.unpack_rpm_tree("/in/p.rpm", self.dest, popen=popen)

    def test_rpm_tree_a_name_that_passes_the_path_limit_is_skipped_not_raised(self):
        deep = os.path.join(self.dest, "r" * 200, "s" * 200)  # a long root, as a real work folder can be
        os.makedirs(deep)
        self.dest = deep
        name = "./" + "/".join(["d" * 252] * 15 + ["e" * 253])  # 4,050 bytes: fine alone, too long under this root
        self.assertEqual(len(name), 4050)
        counts = self.unpack(newc([(name, REG, b"123"), ("./ok", REG, b"4")]))
        self.assertEqual(self.tree(), ["ok"])
        self.assertEqual((counts["skipped_long"], counts["files"], counts["unreadable"]), (1, 1, False))

    def test_rpm_tree_a_folder_the_disk_calls_too_long_is_skipped_not_raised(self):
        real_mkdir = os.mkdir

        def mkdir(path, *args, **kw):
            if path.endswith("boom"):
                raise OSError(errno.ENAMETOOLONG, "File name too long")
            return real_mkdir(path, *args, **kw)
        with mock.patch.object(stage.os, "mkdir", side_effect=mkdir):
            counts = self.unpack(newc([("./boom/f", REG, b"1"), ("./ok", REG, b"2")]))
        self.assertEqual(self.tree(), ["ok"])
        self.assertEqual(counts["skipped_long"], 1)

    def test_rpm_tree_skipped_members_count_toward_the_cap(self):
        counts = self.unpack(newc([("./l1", LNK, b"12345"), ("./l2", LNK, b"12345"), ("./ok", REG, b"1")]), max_bytes=8)
        self.assertTrue(counts["cut"])  # two links of 5 bytes pass 8
        self.assertEqual(self.tree(), [])
        self.assertTrue(self.popen.last.killed)
        counts = self.unpack(newc([("../a", REG, b"12345"), ("../b", REG, b"12345"), ("./ok", REG, b"1")]), max_bytes=8)
        self.assertTrue(counts["cut"])  # so do two bad names
        self.assertEqual(self.tree(), [])
        counts = self.unpack(newc([("./dev", CHR, b"12345"), ("./pipe", FIFO, b"12345"), ("./ok", REG, b"1")]), max_bytes=8)
        self.assertTrue(counts["cut"])  # and two special files

    def test_rpm_tree_refuses_invisible_and_separator_characters(self):
        names = ["./bidi" + chr(0x202E) + "gpj.exe", "./zero" + chr(0x200B) + "width", "./line" + chr(0x2028) + "sep",
                 "./para" + chr(0x2029) + "sep", "./tab" + chr(9) + "bed", "./del" + chr(127) + "ete"]
        counts = self.unpack(newc([(n, REG, b"1") for n in names] + [("./caf" + chr(0xE9), REG, b"2"), ("./ok", REG, b"3")]))
        self.assertEqual(counts["skipped_path"], len(names))
        self.assertEqual(counts["files"], 2)  # plain words and accented letters stay

    def test_rpm_tree_a_symlink_is_never_made_and_a_name_under_it_stays_in_the_tree(self):
        counts = self.unpack(newc([("./l", LNK, b"../outside"), ("./l/x", REG, b"data"), ("./ok", REG, b"1")]))
        self.assertEqual(counts["skipped_symlink"], 1)
        for base, dirs, files in os.walk(self.dest):
            for n in dirs + files:
                self.assertFalse(os.path.islink(os.path.join(base, n)), n)
        self.assertEqual(sorted(os.listdir(self.outside)), ["tree"])  # nothing written beside the tree
        self.assertEqual(self.tree(), ["l", "l/x", "ok"])  # a real folder, made by us, holds x

    def test_rpm_tree_full_disk_is_a_fault(self):
        with mock.patch.object(stage.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            with self.assertRaises(OSError) as cm:
                self.unpack(newc([("./a", REG, b"1")]))
        self.assertIn("NO_SPACE", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
