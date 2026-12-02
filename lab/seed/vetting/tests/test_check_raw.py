"""Tests for bin/check_raw.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import check_raw  # noqa: E402
from tools import ToolError  # noqa: E402

CVD_OK = b"File: main.cvd\nVersion: 27\nVerification OK.\n"
CVD_BAD = b"File: main.cvd\nVersion: 27\nVerification FAILED.\n"
ENTRY = {"source": {"feed": "clamav-cvd", "files": ["main.cvd", "daily.cvd"]},
         "verification": {"method": "vendor-signature"}}


class FakeTools:
    def __init__(self, rc, out):
        self.rc, self.out, self.calls = rc, out, []

    def run(self, argv, stdin=None):
        self.calls.append(argv)
        return self.rc, self.out, b""


class Sha256Test(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "f")
        with open(self.path, "wb") as f:
            f.write(b"hello")
        self.actual = hashlib.sha256(b"hello").hexdigest()

    def test_sha256_match_passes(self):
        c = check_raw.check_sha256(self.path, {"verification": {"sha256": self.actual}})
        self.assertEqual((c.result, c.code), ("passed", None))

    def test_sha256_mismatch_detail_names_pin_and_actual(self):
        pin = "0" * 64
        c = check_raw.check_sha256(self.path, {"verification": {"sha256": pin}})
        self.assertEqual((c.result, c.code), ("failed", "HASH_MISMATCH"))
        self.assertEqual(c.detail, "pin %s, actual %s" % (pin, self.actual))

    def test_extra_fields_are_ignored(self):
        entry = {"verification": {"sha256": self.actual, "identity": "x", "issuer": "y"}}
        self.assertEqual(check_raw.check_sha256(self.path, entry).result, "passed")


class CvdTest(unittest.TestCase):
    def test_cvd_ok(self):
        t = FakeTools(0, CVD_OK)
        c = check_raw.check_cvd("/w/x", "main.cvd", ENTRY, t)
        self.assertEqual((c.result, c.code), ("passed", None))
        self.assertIn("Version 27", c.detail)
        self.assertEqual(t.calls, [["sigtool", "--info", "/w/x"]])

    def test_cvd_bad_signature_rejected(self):
        c = check_raw.check_cvd("/w/x", "main.cvd", ENTRY, FakeTools(1, CVD_BAD))
        self.assertEqual((c.result, c.code), ("failed", "SIGNATURE_INVALID"))
        self.assertIn("Version 27", c.detail)

    def test_cvd_crash_is_a_fault_not_a_verdict(self):
        for rc in (-11, 127):
            with self.assertRaises(ToolError):
                check_raw.check_cvd("/w/x", "main.cvd", ENTRY, FakeTools(rc, b""))

    def test_cvd_corrupt_header_rejected(self):
        # sigtool's real stderr for a .cvd cut to 100 bytes (tests/fixtures/sigtool)
        with open(os.path.join(HERE, "fixtures", "sigtool", "corrupt-truncated.txt"), "rb") as f:
            err = f.read()

        class Tools(FakeTools):
            def run(self, argv, stdin=None):
                return 1, b"", err

        c = check_raw.check_cvd("/w/x", "main.cvd", ENTRY, Tools(1, b""))
        self.assertEqual((c.result, c.code), ("failed", "CORRUPT_CVD"))

    def test_cvd_name_not_in_entry_files_rejected(self):
        t = FakeTools(0, CVD_OK)
        c = check_raw.check_cvd("/w/x", "other.cvd", ENTRY, t)
        self.assertEqual((c.result, c.code), ("failed", "NOT_LISTED"))
        self.assertEqual(t.calls, [])


if __name__ == "__main__":
    unittest.main()
