"""Tests for bin/vercmp.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Pure functions, so there is nothing to fake.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
from vercmp import evr_cmp, newest, rpmvercmp, version_key  # noqa: E402

# Pairs in the style of rpm's own list (tests/rpmvercmp.at), written from it by hand, so we match rpm and not our own guess.
# The last column is what rpmvercmp(a, b) must return.
RPM_PAIRS = [
    ("1.0", "1.0", 0),
    ("1.0", "2.0", -1),
    ("2.0.1", "2.0", 1),
    ("5.5p10", "5.5p1", 1),
    ("10xyz", "10.1xyz", -1),
    ("xyz.4", "8", -1),
    ("6.0.rc1", "6.0", 1),
    ("10b2", "10a1", 1),
    ("1.0a", "1.0aa", -1),
    ("10.0001", "10.1", 0),
    ("2_0", "2.0", 0),
    ("4.999.9", "5.0", -1),
    ("1.0~rc1", "1.0", -1),
    ("1.0~rc1", "1.0~rc2", -1),
    ("1.0~rc1~git123", "1.0~rc1", -1),
    ("1.0^", "1.0", 1),
    ("1.0^git1", "1.01", -1),
    ("1.0~rc1^git1", "1.0~rc1", 1),
    ("1.0^git1~pre", "1.0^git1", -1),
    # The pairs this project cares about.
    ("1.0a", "1.0.1", -1),
    ("1.10", "1.9", 1),
    ("el10_3.1", "el10_3.3", -1),
]


class RpmVerCmp(unittest.TestCase):
    def test_rpmvercmp_table(self):
        for a, b, want in RPM_PAIRS:
            with self.subTest(a=a, b=b):
                self.assertEqual(rpmvercmp(a, b), want)
                # Swapping the sides must flip the answer, or the order isn't a real order.
                self.assertEqual(rpmvercmp(b, a), -want)

    def test_table_has_20_or_more_pairs(self):
        self.assertGreaterEqual(len(RPM_PAIRS), 20)

    def test_named_pairs(self):
        self.assertEqual(rpmvercmp("1.0~rc1", "1.0"), -1)
        self.assertEqual(rpmvercmp("1.0^", "1.0"), 1)
        self.assertEqual(rpmvercmp("1.0a", "1.0.1"), -1)
        self.assertEqual(rpmvercmp("1.10", "1.9"), 1)
        self.assertEqual(rpmvercmp("el10_3.1", "el10_3.3"), -1)

    def test_empty_strings(self):
        self.assertEqual(rpmvercmp("", ""), 0)
        self.assertEqual(rpmvercmp("", "1"), -1)

    def test_non_ascii_digits_are_not_digits(self):
        # str.isdigit() says yes to these; rpm's C locale says no.
        self.assertEqual(rpmvercmp("1\u0663", "1"), 0)


class EvrCmp(unittest.TestCase):
    def test_evr_epoch_wins(self):
        self.assertEqual(evr_cmp(("1", "1.0", "1"), ("0", "9.9", "9")), 1)
        self.assertEqual(evr_cmp(("0", "9.9", "9"), ("1", "1.0", "1")), -1)

    def test_empty_epoch_is_zero(self):
        self.assertEqual(evr_cmp(("", "1.0", "1"), ("0", "1.0", "1")), 0)
        self.assertEqual(evr_cmp((None, "1.0", "1"), ("0", "1.0", "1")), 0)
        self.assertEqual(evr_cmp(("", "1.0", "1"), ("1", "0.1", "1")), -1)

    def test_version_then_release(self):
        self.assertEqual(evr_cmp(("0", "1.10", "1"), ("0", "1.9", "9")), 1)
        self.assertEqual(evr_cmp(("0", "1.0", "1.el10_3.1"), ("0", "1.0", "1.el10_3.3")), -1)
        self.assertEqual(evr_cmp(("0", "1.0", "1"), ("0", "1.0", "1")), 0)


class VersionKey(unittest.TestCase):
    def test_version_key(self):
        self.assertEqual(version_key("v19.6.1"), (19, 6, 1))
        self.assertIsNone(version_key("19.6.1-1"))
        self.assertEqual(version_key("14.0.1"), (14, 0, 1))

    def test_not_a_version(self):
        for text in ("", "v", "latest", "1..2", "1.", ".1", "v1.2.x", "1.0-rc1", "vv1", "1 .2", "\u0661.2"):
            with self.subTest(text=text):
                self.assertIsNone(version_key(text))

    def test_single_number(self):
        self.assertEqual(version_key("7"), (7,))

    def test_orders_as_numbers(self):
        self.assertGreater(version_key("1.10"), version_key("1.9"))


class Newest(unittest.TestCase):
    def test_newest_by_rpm(self):
        self.assertEqual(newest(["1.9", "1.10", "1.2"], rpmvercmp), "1.10")

    def test_newest_by_key(self):
        def cmp(a, b):
            ka, kb = version_key(a), version_key(b)
            return (ka > kb) - (ka < kb)
        self.assertEqual(newest(["v19.6.1", "v19.10.0", "v19.9.9"], cmp), "v19.10.0")

    def test_one_item(self):
        self.assertEqual(newest(["1.0"], rpmvercmp), "1.0")

    def test_empty_list_is_an_error(self):
        with self.assertRaises(ValueError):
            newest([], rpmvercmp)

    def test_tie_keeps_the_first(self):
        self.assertEqual(newest(["1.0", "1.00"], rpmvercmp), "1.0")


if __name__ == "__main__":
    unittest.main()
