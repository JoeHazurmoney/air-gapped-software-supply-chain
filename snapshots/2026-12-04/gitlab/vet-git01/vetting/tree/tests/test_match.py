"""Tests for bin/match.py, the `catalog-match` check (story P1-F4-S3).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import match  # noqa: E402
from verdict import Check  # noqa: E402

PIN = "ab" * 32


def other(name, result, code=None):
    return Check(name, result, code, "d")


class ChecksTest(unittest.TestCase):
    def test_passed_carries_the_fact(self):
        c = match.passed("syft", "sha256", PIN, "the file hashes to the pin")
        self.assertEqual((c.name, c.result, c.code), ("catalog-match", "passed", None))
        self.assertEqual(c.match, {"entry": "syft", "by": "sha256", "value": PIN})

    def test_unknown_by_is_an_error(self):
        with self.assertRaises(ValueError):
            match.passed("syft", "guess", PIN, "d")

    def test_every_by_is_accepted(self):
        for by in match.BY:
            self.assertEqual(match.passed("e", by, "v", "d").match["by"], by)

    def test_failed_and_not_checkable_carry_no_fact(self):
        self.assertIsNone(match.failed("NOT_IN_CATALOG", "d").match)
        self.assertIsNone(match.not_checkable("NO_EVIDENCE", "d").match)

    def test_to_json_has_no_match_key(self):
        c = match.passed("syft", "sha256", PIN, "d")
        self.assertEqual(set(c.to_json()), {"name", "result", "code", "detail"})


class NevraStringTest(unittest.TestCase):
    def test_nevra_string_spellings(self):
        for args, want in ((("jq", 0, "1.7.1", "13.el10_3", "x86_64"), "jq-1.7.1-13.el10_3.x86_64"),
                           (("gdbm", 1, "1.23", "12.el10_0", "x86_64"), "gdbm-1:1.23-12.el10_0.x86_64"),
                           (("openssh", 0, "9.9p1", "33.el10_3.alma.1", "x86_64"),
                            "openssh-9.9p1-33.el10_3.alma.1.x86_64"),
                           (("hwdata", 0, "0.379", "10.10.el10", "noarch"), "hwdata-0.379-10.10.el10.noarch")):
            self.assertEqual(match.nevra_string(*args), want)


class FromCheckTest(unittest.TestCase):
    def test_from_check_maps_each_result(self):
        ok = match.from_check(other("sha256", "passed"), "syft", "sha256", PIN)
        self.assertEqual((ok.name, ok.result, ok.match), ("catalog-match", "passed",
                                                          {"entry": "syft", "by": "sha256", "value": PIN}))
        bad = match.from_check(other("sha256", "failed", "HASH_MISMATCH"), "syft", "sha256", PIN)
        self.assertEqual((bad.result, bad.code, bad.match), ("failed", "NOT_IN_CATALOG", None))
        self.assertTrue(bad.detail.startswith("sha256: "))
        nc = match.from_check(other("index", "not-checkable", "NO_EVIDENCE"), "gl", "digest", "d")
        self.assertEqual((nc.result, nc.code, nc.match), ("not-checkable", "NO_EVIDENCE", None))


class EnsureTest(unittest.TestCase):
    def test_ensure_moves_the_match_last(self):
        m = match.passed("syft", "sha256", PIN, "d")
        out = match.ensure([m, other("a", "passed"), other("b", "passed")])
        self.assertEqual([c.name for c in out], ["a", "b", "catalog-match"])
        self.assertIs(out[-1], m)

    def test_ensure_keeps_a_match_already_last(self):
        out = match.ensure([other("a", "passed"), match.failed("NOT_IN_CATALOG", "d")])
        self.assertEqual([c.name for c in out], ["a", "catalog-match"])

    def test_ensure_adds_method_not_supported(self):
        out = match.ensure([other("a", "passed")])
        self.assertEqual([c.name for c in out], ["a", "catalog-match"])
        self.assertEqual((out[-1].result, out[-1].code), ("not-checkable", "METHOD_NOT_SUPPORTED"))

    def test_ensure_copies_the_code_of_the_check_that_did_not_pass(self):
        out = match.ensure([other("key", "passed"), other("repomd", "not-checkable", "NO_REPOMD")])
        self.assertEqual((out[-1].result, out[-1].code), ("not-checkable", "NO_REPOMD"))
        self.assertIn("repomd", out[-1].detail)

    def test_ensure_a_failed_rpm_check_reads_as_untrusted_header(self):
        out = match.ensure([other("package-signature", "failed", "SIGNATURE_INVALID")])
        self.assertEqual((out[-1].result, out[-1].code), ("not-checkable", "UNTRUSTED_HEADER"))

    def test_ensure_a_failed_other_check_keeps_its_code(self):
        out = match.ensure([other("sha256", "failed", "HASH_MISMATCH")])
        self.assertEqual((out[-1].result, out[-1].code), ("not-checkable", "HASH_MISMATCH"))

    def test_ensure_two_matches_is_a_bug(self):
        with self.assertRaises(AssertionError):
            match.ensure([match.failed("X", "d"), match.failed("Y", "d")])

    def test_ensure_does_not_change_its_input(self):
        given = [other("a", "passed")]
        match.ensure(given)
        self.assertEqual(len(given), 1)


if __name__ == "__main__":
    unittest.main()
