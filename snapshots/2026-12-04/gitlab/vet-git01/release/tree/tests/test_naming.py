"""Tests for bin/naming.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Pure functions, so there is nothing to fake.
"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
from naming import bundle_name, in_busy_window  # noqa: E402

UTC = timezone.utc
DEC = datetime(2026, 12, 5, 3, 0, tzinfo=UTC)


class BundleNameTest(unittest.TestCase):
    def test_first_of_month_is_1(self):
        self.assertEqual(bundle_name("target-a", DEC, [], []), "target-a-2026.12-1")

    def test_counts_past_records(self):
        recs = ["target-a-2026.12-1.json", "target-a-2026.12-2.json"]
        self.assertEqual(bundle_name("target-a", DEC, recs, []), "target-a-2026.12-3")

    def test_gap_never_reused(self):
        recs = ["target-a-2026.12-1.json", "target-a-2026.12-3.json"]
        self.assertEqual(bundle_name("target-a", DEC, recs, []), "target-a-2026.12-4")

    def test_month_rolls_over(self):
        recs = ["target-a-2026.12-5.json"]
        jan = datetime(2027, 1, 2, 3, 0, tzinfo=UTC)
        self.assertEqual(bundle_name("target-a", jan, recs, []), "target-a-2027.01-1")

    def test_month_is_zero_padded(self):
        mar = datetime(2026, 3, 2, 3, 0, tzinfo=UTC)
        self.assertEqual(bundle_name("target-a", mar, [], []), "target-a-2026.03-1")

    def test_old_month_records_do_not_count(self):
        recs = ["target-a-2026.11-9.json"]
        self.assertEqual(bundle_name("target-a", DEC, recs, []), "target-a-2026.12-1")

    def test_utc_not_local(self):
        # 23:30 on 31 Dec at UTC-5 is already 1 Jan in UTC.
        local = datetime(2026, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
        recs = ["target-a-2026.12-4.json"]
        self.assertEqual(bundle_name("target-a", local, recs, []), "target-a-2027.01-1")

    def test_naive_time_is_refused(self):
        with self.assertRaises(ValueError):
            bundle_name("target-a", datetime(2026, 12, 5, 3, 0), [], [])
        with self.assertRaises(ValueError):
            in_busy_window(datetime(2026, 12, 5, 3, 0))

    def test_folder_on_disk_counts(self):
        self.assertEqual(bundle_name("target-a", DEC, [], ["target-a-2026.12-2"]), "target-a-2026.12-3")

    def test_partial_folder_counts(self):
        self.assertEqual(bundle_name("target-a", DEC, [], ["target-a-2026.12-2.partial"]), "target-a-2026.12-3")

    def test_highest_across_both_lists(self):
        name = bundle_name("target-a", DEC, ["target-a-2026.12-2.json"], ["target-a-2026.12-6.partial"])
        self.assertEqual(name, "target-a-2026.12-7")

    def test_other_target_prefix_ignored(self):
        recs = ["target-ab-2026.12-7.json"]
        folders = ["target-ab-2026.12-8", "target-ab-2026.12-9.partial"]
        self.assertEqual(bundle_name("target-a", DEC, recs, folders), "target-a-2026.12-1")

    def test_junk_names_ignored(self):
        junk = ["target-a-2026.12-x.json", "target-a-2026.12-.json", "target-a-2026.12-5.txt",
                "target-a-2026.12-5.json.bak", "target-a-2026.12-5.partial.json", "README.md"]
        self.assertEqual(bundle_name("target-a", DEC, junk, junk), "target-a-2026.12-1")

    def test_target_with_regex_characters(self):
        recs = ["tXrget.a-2026.12-3.json"]
        self.assertEqual(bundle_name("t.rget.a", DEC, recs, []), "t.rget.a-2026.12-1")


class BusyWindowTest(unittest.TestCase):
    def check(self, hh, mm, expected):
        now = datetime(2026, 12, 5, hh, mm, tzinfo=UTC)
        self.assertIs(in_busy_window(now), expected, "%02d:%02d" % (hh, mm))

    def test_busy_windows(self):
        cases = [
            (0, 14, False), (0, 15, True), (0, 44, True), (0, 45, True), (0, 59, True),
            (1, 0, False), (1, 9, False), (1, 10, True), (1, 40, True),
            (2, 20, True), (2, 21, True), (3, 0, False), (3, 14, False), (3, 15, True),
        ]
        for hh, mm, expected in cases:
            self.check(hh, mm, expected)

    def test_the_only_allowed_starts(self):
        # Allowed: :00 to :14, except 01:10 to 01:14 and 02:00 to 02:14.
        for hh in range(24):
            for mm in range(60):
                allowed = mm <= 14 and not (hh == 1 and mm >= 10) and not (hh == 2)
                now = datetime(2026, 12, 5, hh, mm, tzinfo=UTC)
                self.assertIs(in_busy_window(now), not allowed, "%02d:%02d" % (hh, mm))

    def test_seconds_do_not_matter_inside_the_minute(self):
        self.assertFalse(in_busy_window(datetime(2026, 12, 5, 3, 14, 59, tzinfo=UTC)))
        self.assertTrue(in_busy_window(datetime(2026, 12, 5, 3, 15, 0, tzinfo=UTC)))

    def test_other_zone_is_converted_to_utc(self):
        # 22:20 at UTC-5 is 03:20 UTC, which is busy. 22:10 at UTC-5 is 03:10 UTC, which is not.
        est = timezone(timedelta(hours=-5))
        self.assertTrue(in_busy_window(datetime(2026, 12, 5, 22, 20, tzinfo=est)))
        self.assertFalse(in_busy_window(datetime(2026, 12, 5, 22, 10, tzinfo=est)))


if __name__ == "__main__":
    unittest.main()
