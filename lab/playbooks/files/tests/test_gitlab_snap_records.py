"""Tests for the acquire records extract in gitlab_snapshot.py (PC-F1-S1, #186). Run: run-tests.sh helpers."""
import hashlib
import os
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "seed", "dmz-acquire", "bin"))

import gitlab_snapshot as g  # noqa: E402
import drop  # noqa: E402  (sha256sums() writes the SHA256SUMS format)


def make_zip(path, members):
    """members: name -> bytes. A name ending in `/` is a folder entry. Names are written as given."""
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            info = zipfile.ZipInfo("placeholder")
            info.filename = name
            if name.endswith("/"):
                info.external_attr = (0o40755 << 16) | 0x10
            else:
                info.external_attr = 0o100644 << 16
            z.writestr(info, data)


def sums_text(files):
    return drop.sha256sums([{"path": p, "sha256": hashlib.sha256(d).hexdigest()} for p, d in files.items()])


class RecordsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.zip = os.path.join(self.tmp, "a.zip")
        self.dest = os.path.join(self.tmp, "out")

    def read(self, name):
        with open(os.path.join(self.dest, *name.split("/")), "rb") as f:
            return f.read()

    def test_records_keeps_only_record_files(self):
        members = {
            "records/": b"",
            "records/a.json": b'{"a": 1}\r\n',
            "records/sub/b.txt": bytes(range(256)),
            "part-catalog.json": b'{"part": true}',
            "pins-catalog.json": b'{"pins": true}',
            "SHA256SUMS": b"",
            "other.bin": b"no",
            "content/feed/x.cvd": b"no",
            "sub/part-y.json": b"no",
            "records.json": b"no",
            "xrecords/c.json": b"no",
        }
        make_zip(self.zip, members)
        names = g.extract_records(self.zip, self.dest)
        self.assertEqual(names, sorted(["records/a.json", "records/sub/b.txt", "part-catalog.json",
                                        "pins-catalog.json", "SHA256SUMS"]))
        for name in names:
            self.assertEqual(self.read(name), members[name])
        found = sorted(os.path.relpath(os.path.join(r, f), self.dest).replace(os.sep, "/")
                       for r, _d, fs in os.walk(self.dest) for f in fs)
        self.assertEqual(found, names)

    def test_records_empty_folder_entry_gives_nothing(self):
        make_zip(self.zip, {"records/": b"", "content/": b""})
        self.assertEqual(g.extract_records(self.zip, self.dest), [])
        self.assertEqual(os.listdir(self.dest), [])

    def test_records_refuse_zip_slip(self):
        for name in ("../evil.txt", "records/../../evil.txt", "/abs/evil.txt", "records\\evil.txt",
                     "C:/evil.txt"):
            with self.subTest(name=name):
                make_zip(self.zip, {"records/ok.json": b"{}", name: b"x"})
                with self.assertRaises(g.Fault):
                    g.extract_records(self.zip, self.dest)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.dest, "records", "ok.json")))

    def test_records_refuse_symlink(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("records/ok.json", b"{}")
            link = zipfile.ZipInfo("records/link")
            link.external_attr = 0o120777 << 16
            z.writestr(link, "/etc/passwd")
        with self.assertRaises(g.Fault):
            g.extract_records(self.zip, self.dest)

    def test_records_size_cap(self):
        make_zip(self.zip, {"records/a.json": b"a" * 300, "records/b.json": b"b" * 300})
        with self.assertRaises(g.Fault):
            g.extract_records(self.zip, self.dest, max_bytes=500)
        # Exactly the cap is allowed. Files that are skipped do not count.
        make_zip(self.zip, {"records/a.json": b"a" * 300, "records/b.json": b"b" * 200, "big.bin": b"z" * 9000})
        self.assertEqual(len(g.extract_records(self.zip, os.path.join(self.tmp, "ok"), max_bytes=500)), 2)

    def test_records_not_a_zip_is_fault(self):
        with open(self.zip, "wb") as f:
            f.write(b"not a zip")
        with self.assertRaises(g.Fault):
            g.extract_records(self.zip, self.dest)

    def put(self, files, sums=None):
        os.makedirs(self.dest, exist_ok=True)
        for name, data in files.items():
            path = os.path.join(self.dest, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        if sums is not None:
            with open(os.path.join(self.dest, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as f:
                f.write(sums)

    def test_verify_sums_ok(self):
        files = {"records/a.json": b"one", "part-catalog.json": b"two"}
        self.put(files, sums_text(files))
        self.assertEqual(g.verify_sums(self.dest), 2)

    def test_verify_sums_mismatch_is_fault(self):
        files = {"records/a.json": b"one", "part-catalog.json": b"two"}
        self.put(files, sums_text(files))
        self.put({"records/a.json": b"changed"})
        with self.assertRaises(g.Fault) as ctx:
            g.verify_sums(self.dest)
        self.assertIn("records/a.json", str(ctx.exception))

    def test_verify_sums_skips_absent_files(self):
        # The artifact's sums also list drop files that are not in the artifact (Ruling 25).
        files = {"records/a.json": b"one", "content/feed/clamav-db/bytecode.cvd": b"big",
                 "content/oci/x.tar": b"bigger"}
        sums = sums_text(files)
        self.put({"records/a.json": b"one"}, sums)
        self.assertEqual(g.verify_sums(self.dest), 1)

    def test_verify_sums_missing_file_ok(self):
        self.put({"records/a.json": b"one"})
        self.assertEqual(g.verify_sums(self.dest), 0)
        self.assertEqual(g.verify_sums(os.path.join(self.tmp, "no-such-folder")), 0)

    def test_verify_sums_malformed_line_is_fault(self):
        for bad in ("abc  records/a.json\n", "%s records/a.json\n" % ("a" * 64),
                    "%s  ../x\n" % ("a" * 64)):
            with self.subTest(bad=bad):
                self.put({"records/a.json": b"one"}, bad)
                with self.assertRaises(g.Fault):
                    g.verify_sums(self.dest)

    def test_extract_then_verify(self):
        files = {"records/a.json": b"one", "part-catalog.json": b"two"}
        make_zip(self.zip, dict(files, SHA256SUMS=sums_text(dict(files, **{"content/x.cvd": b"x"})).encode()))
        g.extract_records(self.zip, self.dest)
        self.assertEqual(g.verify_sums(self.dest), 2)


if __name__ == "__main__":
    unittest.main()
