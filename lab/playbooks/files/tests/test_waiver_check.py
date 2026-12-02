"""Tests for waiver_check.py. Run in the job images on the PXE VM: run-tests.sh helpers.

These tests need no ClamAV. The real cases run in the vet-tools image (vetting_checks.yml, tag waiver).
"""
import contextlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "seed", "vetting", "bin"))

import waiver_check as w  # noqa: E402
import scan_db  # noqa: E402
from clamscan import NoMemory  # noqa: E402
from nexus import NexusError  # noqa: E402

FAKE = b"not the test file: a stand-in for the second member\n"


def row(case, result, code, detail="", waived=None):
    return {"case": case, "result": result, "code": code, "detail": detail, "waived": waived}


def good_rows():
    member = w.ITEM_DIR % w.SNORT + "/s9-marker.tar.gz"
    return [
        row("reject", "failed", "MALWARE_FOUND", "ClamAV found %s in x" % w.EXCEPTION_NAME),
        row("waive", "passed", None, "except waived", waived=[
            {"signature": w.EXCEPTION_NAME, "file": member + " (member marker.txt)", "reason": w.REASON},
            {"signature": w.EXCEPTION_NAME, "file": member, "reason": w.REASON}]),
        row("allmatch", "failed", "MALWARE_FOUND", "ClamAV found Win.Test.EICAR_HDB-1 in x"),
        row("scope", "failed", "MALWARE_FOUND", "ClamAV found %s in y" % w.EXCEPTION_NAME),
    ]


class FilesTests(unittest.TestCase):
    def test_ndb_line_matches_the_marker(self):
        self.assertEqual(w.SIGNATURE, "S9-Test-Signature")
        self.assertEqual(w.MARKER, b"S9-WAIVER-TEST-MARKER-c41e")
        self.assertEqual(w.EXCEPTION_NAME, "S9-Test-Signature.UNOFFICIAL")
        self.assertEqual(w.ndb_line(), "S9-Test-Signature:0:*:" + w.MARKER.hex())
        self.assertEqual(bytes.fromhex(w.ndb_line().split(":")[3]), w.MARKER)

    def test_build_files_layout(self):
        with tempfile.TemporaryDirectory() as work:
            files = w.build_files(work, FAKE)
            self.assertEqual(sorted(files), ["combo", "marker"])
            self.assertEqual(os.path.basename(files["marker"]), "s9-marker.tar.gz")
            self.assertEqual(os.path.basename(files["combo"]), "s9-combo.zip")
            with zipfile.ZipFile(files["combo"]) as z:
                infos = z.infolist()
                self.assertEqual(len(infos), 2)
                self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in infos))
                self.assertEqual(z.read(infos[0]), w.MARKER)  # the marker is first
                self.assertEqual(z.read(infos[1]), FAKE)
            with tarfile.open(files["marker"], "r:gz") as t:
                members = t.getmembers()
                self.assertEqual(len(members), 1)
                self.assertEqual(t.extractfile(members[0]).read(), w.MARKER)

    def test_source_never_holds_the_eicar_string(self):
        # The pieces below are each too short to be the test file or a signature.
        with open(w.__file__, encoding="utf-8") as f:
            source = f.read()
        for piece in ("X5O!P%@AP", "STANDARD-ANTIVIRUS", "ANTIVIRUS-TEST-FILE", "ELIF-TSET", "SURIVITNA", "RACIE$"):
            self.assertNotIn(piece, source)

    def test_local_nexus_reads_from_its_root(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            os.makedirs(os.path.join(root, "sha256", "ab"))
            with open(os.path.join(root, "sha256", "ab", "f.bin"), "wb") as f:
                f.write(b"12345")
            nx = w.LocalNexus(root)
            self.assertEqual(nx.size("quarantine-raw", "sha256/ab/f.bin"), 5)
            dest = os.path.join(out, "copy")
            nx.download("quarantine-raw", "sha256/ab/f.bin", dest)
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), b"12345")


HEADER = "ClamAV-VDB:27 Nov 2026 01-00 +0000:%d:%d:90:0123abcd:dsig:builder:1796000000"


class DbFilesTests(unittest.TestCase):
    def test_lists_the_cvd_files_with_their_headers(self):
        with tempfile.TemporaryDirectory() as d:
            for name, version in (("main.cvd", 62), ("daily.cvd", 28000)):
                with open(os.path.join(d, name), "wb") as f:
                    f.write((HEADER % (version, 1234)).encode("ascii").ljust(512, b" ") + b"body")
            with open(os.path.join(d, "s9-test.ndb"), "w") as f:  # not a .cvd: never listed
                f.write(w.ndb_line() + "\n")
            files = w.db_files(d)
        self.assertEqual([f["name"] for f in files], ["daily.cvd", "main.cvd"])
        daily = files[0]
        self.assertEqual((daily["version"], daily["signatures"], daily["flevel"]), ("28000", 1234, 90))
        self.assertRegex(daily["sha256"], "^[0-9a-f]{64}$")
        # What the job's item_check reads to say which daily database it used.
        db = scan_db.ScanDb("drop-20260101-1-feed", "/x", files)
        self.assertEqual(next(f for f in db.files if f.get("name") == "daily.cvd")["version"], "28000")

    def test_no_cvd_gives_an_empty_list(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(w.db_files(d), [])


class FaultTests(unittest.TestCase):
    def run_main(self, argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = w.main(argv)
        return rc, err.getvalue()

    def test_no_memory_is_one_error_line(self):
        with tempfile.TemporaryDirectory() as db, tempfile.TemporaryDirectory() as work:
            with mock.patch.object(w, "run_cases", side_effect=NoMemory("need 1500 MB,\n100 MB available")):
                rc, err = self.run_main(["cases", "--db", db, "--work", work])
        self.assertEqual(rc, 1)
        self.assertEqual(err, "ERROR NoMemory: need 1500 MB, 100 MB available\n")

    def test_nexus_error_in_main_is_one_error_line(self):
        with mock.patch.object(w, "fetch_db", side_effect=NexusError("GET failed")):
            rc, err = self.run_main(["fetch-db", "--verdict", "v", "--ledger", "l", "--entry", "e",
                                     "--feed-drop", "drop-20260101-1-feed", "--out", "o"])
        self.assertEqual((rc, err), (1, "ERROR NexusError: GET failed\n"))

    def test_fetch_db_turns_no_scan_db_into_an_error_line(self):
        verdict = {"drop_check": {"result": "passed"}, "items": [
            {"path": "content/raw/clamav-db/daily.cvd", "kind": "file", "sha256": "ab" * 32,
             "product_id": "clamav-db", "verdict": "passed"}]}
        entry = {"source": {"files": ["daily.cvd"]}}
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for name, data in (("verdict", verdict), ("ledger", {"sums_sha256": "cd" * 32}), ("entry", entry)):
                paths[name] = os.path.join(d, name + ".json")
                with open(paths[name], "w") as f:
                    json.dump(data, f)
            argv = ["fetch-db", "--verdict", paths["verdict"], "--ledger", paths["ledger"], "--entry", paths["entry"],
                    "--feed-drop", "drop-20260101-1-feed", "--out", os.path.join(d, "out")]
            env = {"NEXUS_URL": "https://nexus.invalid", "VETTING_JOB_USER": "u", "VETTING_JOB_PASSWORD": "p"}
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(scan_db, "stage", side_effect=scan_db.NoScanDb("no database file matches")):
                rc, err = self.run_main(argv)
        self.assertEqual((rc, err), (1, "ERROR NoScanDb: no database file matches\n"))


class MainTests(unittest.TestCase):
    def run_main(self, rows):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as db, tempfile.TemporaryDirectory() as work:
            with mock.patch.object(w, "run_cases", return_value=rows), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = w.main(["cases", "--db", db, "--work", work])
        return rc, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_all_four_as_expected_exits_0(self):
        rc, lines = self.run_main(good_rows())
        self.assertEqual(rc, 0)
        self.assertEqual([l["case"] for l in lines], ["reject", "waive", "allmatch", "scope"])

    def test_case_mismatch_exits_1(self):
        rows = good_rows()
        rows[0] = row("reject", "passed", None, "nothing found")
        rc, lines = self.run_main(rows)
        self.assertEqual(rc, 1)
        self.assertEqual(len(lines), 4)  # every case is still printed

    def test_waive_must_name_the_member_and_the_whole_file(self):
        rows = good_rows()
        rows[1]["waived"] = rows[1]["waived"][:1]  # the member only
        self.assertEqual(self.run_main(rows)[0], 1)
        rows = good_rows()
        rows[1]["waived"] = [rows[1]["waived"][1]] * 2  # the whole file twice
        self.assertEqual(self.run_main(rows)[0], 1)

    def test_allmatch_must_name_an_eicar_signature_and_not_the_waived_one(self):
        rows = good_rows()
        rows[2]["detail"] = "ClamAV found %s in x" % w.EXCEPTION_NAME
        self.assertEqual(self.run_main(rows)[0], 1)
        rows = good_rows()
        rows[2] = row("allmatch", "error", "LAYOUT", "LAYOUT: clamscan named Win.Test.EICAR_HDB-1 first")
        self.assertEqual(self.run_main(rows)[0], 1)

    def test_a_missing_or_unknown_case_exits_1(self):
        self.assertEqual(self.run_main(good_rows()[:3])[0], 1)
        rows = good_rows() + [row("extra", "passed", None)]
        self.assertEqual(self.run_main(rows)[0], 1)

    def test_a_bad_mode_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            w.main(["nothing"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
