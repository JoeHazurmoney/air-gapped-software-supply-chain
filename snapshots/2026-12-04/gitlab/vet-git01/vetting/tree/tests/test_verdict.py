"""Tests for bin/verdict.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
from verdict import Check, combine  # noqa: E402


def c(result, code=None):
    return Check("x", result, code, "d")


class CombineTest(unittest.TestCase):
    def test_failed_wins(self):
        checks = [c("passed"), c("not-checkable", "NO_OFFLINE_CHECK"), c("failed", "HASH_MISMATCH")]
        self.assertEqual(combine(checks), ("rejected", "HASH_MISMATCH"))

    def test_not_checkable_beats_passed(self):
        checks = [c("passed"), c("not-checkable", "SUPPORTING_FILE")]
        self.assertEqual(combine(checks), ("not-checkable", "SUPPORTING_FILE"))

    def test_all_passed(self):
        self.assertEqual(combine([c("passed"), c("passed")]), ("passed", None))

    def test_no_checks_is_not_checkable(self):
        self.assertEqual(combine([]), ("not-checkable", "NO_CHECK"))

    def test_code_is_first_of_its_kind(self):
        checks = [c("failed", "A"), c("failed", "B")]
        self.assertEqual(combine(checks), ("rejected", "A"))
        checks = [c("not-checkable", "C"), c("not-checkable", "D")]
        self.assertEqual(combine(checks), ("not-checkable", "C"))

    def test_to_json(self):
        self.assertEqual(Check("n", "failed", "X", "why").to_json(),
                         {"name": "n", "result": "failed", "code": "X", "detail": "why"})


if __name__ == "__main__":
    unittest.main()
