"""Tests for bin/build_errors.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
from build_errors import CODES, BuildError  # noqa: E402


class BuildErrorTest(unittest.TestCase):
    def test_codes_are_the_nine(self):
        self.assertEqual(CODES, ("BUSY_WINDOW", "NO_MEMORY", "NO_DISK", "NOT_MERGED", "LOCK_STORE_MISMATCH",
                                 "RECORD_MISMATCH", "CLOSURE_FAILED", "REPO_UNREADABLE", "OCP_BUILDER_FAILED"))

    def test_unknown_code_refused(self):
        with self.assertRaises(ValueError):
            BuildError("MODULES_UNSUPPORTED", "gone")

    def test_code_and_message_are_kept(self):
        err = BuildError("NO_DISK", "only 3 GB free")
        self.assertEqual((err.code, err.msg), ("NO_DISK", "only 3 GB free"))
        self.assertIn("NO_DISK", str(err))
        self.assertIn("only 3 GB free", str(err))
        self.assertIsInstance(err, Exception)


if __name__ == "__main__":
    unittest.main()
