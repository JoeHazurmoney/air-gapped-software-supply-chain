"""Tests for bin/scan.py (story P1-F4-S2).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

A fake ClamScan answers from a dict, and a fake Stager yields prepared files, so no real
ClamAV, Nexus or archive is needed.
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import scan  # noqa: E402
from clamscan import NoMemory, Result  # noqa: E402
from drop_map import Item  # noqa: E402
from scan import Scanning, clean_label, exceptions_for, item_check  # noqa: E402
from scan_db import NoScanDb, ScanDb  # noqa: E402
from stage import Staged  # noqa: E402
from tools import ToolError  # noqa: E402
from verdict import Check  # noqa: E402

DB = ScanDb("drop-20261126-1-feed", "/db", [
    {"name": "daily.cvd", "sha256": "ab", "version": "28191", "build_time": "2026-11-25T08:31:00Z",
     "signatures": 10, "flevel": 210}])
OK = Result("ok", None)
REASON = "Talos reviewed this hit on 2026-11-27: a rule text, not malware."
LISTED = {"Test.Sig": REASON}


def hit(name, rescan=True):
    """A `found` result. A re-scan line has allmatch set, as the real one does."""
    return Result("found", name, allmatch=rescan)


def entries_with(exceptions, key="snort"):
    return {key: {"id": key, "scan_exceptions": exceptions}}


def matched(entry="snort", result="passed"):
    """The S1 results of one item: the catalog-match check."""
    ok = result == "passed"
    return [Check("catalog-match", result, None if ok else "NOT_IN_CATALOG", "x",
                  match={"entry": entry, "by": "sha256", "value": "ab"} if ok else None)]


SNORT = entries_with([{"signature": "Test.Sig", "reason": REASON}])


def st(label="content/a.bin", path="/x/s000001", item="content/a.bin", **kw):
    return Staged(path, item, label, **kw)


class ItemCheckTests(unittest.TestCase):
    def check(self, results, flags=(), db=DB):
        return item_check(results, set(flags), "1.4.6", db)

    def test_found_beats_everything(self):
        c = self.check([(st("one"), OK), (st("two"), Result("limit", "Heuristics.Limits.Exceeded")),
                        (st("three"), Result("found", "Eicar-Test-Signature")),
                        (st("four"), Result("crashed", None)), (st("five", unpack_failed=True), OK)],
                       flags=["not_scanned", "unreadable"])
        self.assertEqual((c.name, c.result, c.code), ("malware-scan", "failed", "MALWARE_FOUND"))
        self.assertEqual(c.detail, "ClamAV found Eicar-Test-Signature in three")

    def test_found_counts_the_others(self):
        c = self.check([(st("one"), Result("found", "A.Sig")), (st("two"), Result("found", "B.Sig")),
                        (st("three"), Result("found", "C.Sig"))])
        self.assertEqual(c.detail, "ClamAV found A.Sig in one (+2 more)")

    def test_limit_is_not_checkable(self):
        c = self.check([(st("big"), Result("limit", "Heuristics.Limits.Exceeded.MaxFileSize")), (st("b"), OK)])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_LIMIT"))
        self.assertIn("big", c.detail)

    def test_over_cap_is_a_limit(self):
        c = self.check([(st("x (unpacked)", over_cap=True), OK)])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_LIMIT"))
        self.assertIn("x (unpacked)", c.detail)

    def test_unpack_failed_is_unreadable(self):
        c = self.check([(st("x.rpm", unpack_failed=True), OK)])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"))
        self.assertIn("x.rpm", c.detail)

    def test_encrypted_is_unreadable(self):
        c = self.check([(st("x.zip"), Result("encrypted", "Heuristics.Encrypted.Zip"))])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"))
        self.assertIn("x.zip", c.detail)

    def test_error_is_unreadable(self):
        c = self.check([(st("x.bin"), Result("error", "Can't open file"))])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"))

    def test_unreadable_flag_is_unreadable(self):
        c = self.check([(st("a"), OK)], flags=["unreadable"])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"))

    def test_crashed_is_scan_crashed(self):
        c = self.check([(st("x.bin"), Result("crashed", None)), (st("y"), Result("encrypted", "E")),
                        (st("z"), Result("limit", "L"))], flags=["not_scanned"])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_CRASHED"))
        self.assertIn("x.bin", c.detail)

    def test_limit_beats_unreadable(self):
        c = self.check([(st("a"), Result("encrypted", "E")), (st("b"), Result("limit", "L"))])
        self.assertEqual(c.code, "SCAN_LIMIT")

    def test_no_product_image_is_not_scanned(self):
        c = self.check([], flags=["not_scanned"])
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))

    def test_not_scanned_flag_beats_passed(self):
        c = self.check([(st("a"), OK)], flags=["not_scanned"])
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))

    def test_nothing_at_all_is_never_passed(self):
        c = self.check([])
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))

    def test_an_unknown_result_kind_is_never_a_pass(self):
        c = self.check([(st("a"), OK), (st("odd"), Result("surprise", "x"))])
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))
        self.assertIn("odd", c.detail)

    def test_clean_item_passes_with_engine_and_daily(self):
        c = self.check([(st("a"), OK), (st("b"), OK)])
        self.assertEqual((c.name, c.result, c.code), ("malware-scan", "passed", None))
        self.assertIn("ClamAV 1.4.6, daily 28191", c.detail)
        self.assertIn("2 files", c.detail)
        self.assertTrue(c.detail.endswith("nothing found"))

    def test_clean_detail_counts_the_bytes(self):
        c = item_check([(st("a", "/x/s1"), OK), (st("b", "/x/s2"), OK)], set(), "1.4.6", DB,
                       sizes={"/x/s1": 15, "/x/s2": 25})
        self.assertIn("2 files, 40 bytes", c.detail)

    def test_label_is_cleaned_and_cut_in_every_detail(self):
        label = "evil\nname\r" + "x" * 500
        for r in (Result("found", "Sig"), Result("limit", "L"), Result("encrypted", "E"),
                  Result("error", "bad\nthing"), Result("crashed", None)):
            c = self.check([(st(label), r)])
            self.assertNotIn("\n", c.detail)
            self.assertNotIn("\r", c.detail)
            self.assertLess(len(c.detail), 400)
        c = self.check([(st(label, unpack_failed=True), OK)])
        self.assertNotIn("\n", c.detail)

    def test_no_daily_file_still_describes_the_pass(self):
        db = ScanDb("f", "/db", [])
        c = self.check([(st("a"), OK)], db=db)
        self.assertEqual(c.result, "passed")


class WaiverCheckTests(unittest.TestCase):
    """item_check with exceptions and re-scans (story P1-F1-S9)."""

    def check(self, results, rescans=None, exceptions=LISTED, flags=(), sizes=None):
        return item_check(results, set(flags), "1.4.6", DB, sizes, exceptions, rescans)

    def test_listed_hit_passes_and_names_the_waiver(self):
        s = st("a.rules", "/x/s1")
        c = self.check([(s, hit("Test.Sig", False))], {"/x/s1": [hit("Test.Sig")]})
        self.assertEqual((c.name, c.result, c.code), ("malware-scan", "passed", None))
        self.assertIn("ClamAV 1.4.6, daily 28191: 1 files", c.detail)
        self.assertTrue(c.detail.endswith("nothing found except waived: Test.Sig"), c.detail)
        self.assertEqual(c.waived, [{"signature": "Test.Sig", "file": "a.rules", "reason": REASON}])

    def test_a_double_printed_match_counts_once(self):
        # clamscan --allmatch prints a raw file's match twice. It is a set of (signature, file).
        s = st("a.rules", "/x/s1")
        two = [hit("Test.Sig"), hit("Test.Sig")]
        c = self.check([(s, hit("Test.Sig", False))], {"/x/s1": two})
        self.assertEqual(c.result, "passed")
        self.assertEqual(len(c.waived), 1)
        self.assertEqual(c.detail.count("Test.Sig"), 1)
        self.assertIn("1 files", c.detail)

    def test_unlisted_hit_printed_twice_rejects_and_is_named_once(self):
        s = st("a.rules", "/x/s1")
        rescan = [hit("Test.Sig"), hit("Other.Sig"), hit("Test.Sig"), hit("Other.Sig")]
        c = self.check([(s, hit("Test.Sig", False))], {"/x/s1": rescan})
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertEqual(c.detail, "ClamAV found Other.Sig in a.rules")
        self.assertIsNone(c.waived)

    def test_duplicates_need_not_be_next_to_each_other(self):
        s = st("a.rules", "/x/s1")
        rescan = [hit("B.Sig"), hit("Test.Sig"), hit("A.Sig"), hit("B.Sig"), hit("A.Sig")]
        c = self.check([(s, hit("Test.Sig", False))], {"/x/s1": rescan})
        self.assertEqual(c.detail, "ClamAV found B.Sig in a.rules (+1 more)")

    def test_two_listed_signatures_are_sorted_without_duplicates(self):
        listed = {"Z.Sig": "z reason that is long enough", "A.Sig": "a reason that is long enough"}
        s = st("a.rules", "/x/s1")
        rescan = [hit("Z.Sig"), hit("A.Sig"), hit("Z.Sig"), hit("A.Sig")]
        c = self.check([(s, hit("Z.Sig", False))], {"/x/s1": rescan}, exceptions=listed)
        self.assertEqual([w["signature"] for w in c.waived], ["A.Sig", "Z.Sig"])
        self.assertTrue(c.detail.endswith("nothing found except waived: A.Sig, Z.Sig"), c.detail)

    def test_waived_member_and_whole_file_are_both_named(self):
        member, whole = st("t.tgz (member r.rules)", "/x/s1"), st("t.tgz", "/x/s2")
        c = self.check([(member, hit("Test.Sig", False)), (whole, hit("Test.Sig", False))],
                       {"/x/s1": [hit("Test.Sig")], "/x/s2": [hit("Test.Sig"), hit("Test.Sig")]})
        self.assertEqual(c.result, "passed")
        self.assertEqual([w["file"] for w in c.waived], ["t.tgz", "t.tgz (member r.rules)"])
        self.assertIn("2 files", c.detail)

    def test_waived_file_label_is_cleaned(self):
        s = st("evil\nname", "/x/s1")
        c = self.check([(s, hit("Test.Sig", False))], {"/x/s1": [hit("Test.Sig")]})
        self.assertEqual(c.waived[0]["file"], "evil name")
        self.assertNotIn("\n", c.detail)

    def test_unlisted_hit_still_rejects(self):
        c = self.check([(st("a", "/x/s1"), hit("Other.Sig", False))])
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertEqual(c.detail, "ClamAV found Other.Sig in a")

    def test_unlisted_match_in_the_rescan_rejects(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))],
                       {"/x/s1": [hit("Test.Sig"), hit("Other.Sig")]})
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertIn("Other.Sig", c.detail)
        self.assertNotIn("Test.Sig", c.detail)

    def test_a_listed_hit_with_no_rescan_is_not_scanned(self):
        for rescans in (None, {}, {"/x/s1": []}):
            c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], rescans)
            self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"), rescans)

    def test_a_rescan_that_does_not_repeat_the_hit_is_not_scanned(self):
        # The re-scan is the proof of what is in the file. If it disagrees with the first scan,
        # neither can be trusted, so the item is not checkable and never a pass.
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], {"/x/s1": [Result("ok", None, allmatch=True)]})
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))
        self.assertIn("a", c.detail)
        self.assertIsNone(c.waived)

    def test_a_rescan_that_repeats_a_different_listed_signature_is_not_scanned(self):
        listed = {"Test.Sig": REASON, "Second.Sig": REASON}
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], {"/x/s1": [hit("Second.Sig")]},
                       exceptions=listed)
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))
        self.assertIsNone(c.waived)

    def test_a_rescan_that_repeats_the_hit_in_another_file_is_not_enough(self):
        listed = {"Test.Sig": REASON}
        a, b = st("a", "/x/s1"), st("b", "/x/s2")
        c = self.check([(a, hit("Test.Sig", False)), (b, OK)], {"/x/s1": [Result("ok", None, allmatch=True)],
                                                                "/x/s2": [hit("Test.Sig")]}, exceptions=listed)
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))

    def test_a_crashed_rescan_is_scan_crashed(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))],
                       {"/x/s1": [Result("crashed", None, allmatch=True)]})
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_CRASHED"))
        self.assertIn("a", c.detail)

    def test_a_limit_line_in_the_rescan_wins_over_the_waiver(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))],
                       {"/x/s1": [hit("Test.Sig"), Result("limit", "Heuristics.Limits.Exceeded", allmatch=True)]})
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_LIMIT"))
        self.assertIsNone(c.waived)

    def test_an_encrypted_or_error_line_in_the_rescan_is_unreadable(self):
        for line in (Result("encrypted", "Heuristics.Encrypted.Zip", allmatch=True),
                     Result("error", "Can't open file", allmatch=True)):
            c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], {"/x/s1": [hit("Test.Sig"), line]})
            self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"), line)

    def test_an_unknown_kind_in_the_rescan_is_never_a_pass(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))],
                       {"/x/s1": [hit("Test.Sig"), Result("surprise", "x", allmatch=True)]})
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))

    def test_limits_are_never_waived(self):
        for kind, code in (("limit", "SCAN_LIMIT"), ("encrypted", "SCAN_UNREADABLE")):
            c = self.check([(st("a", "/x/s1"), Result(kind, "Test.Sig"))])
            self.assertEqual(c.code, code)
            self.assertIsNone(c.waived)

    def test_the_item_s_flags_still_apply_to_a_waived_pass(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], {"/x/s1": [hit("Test.Sig")]},
                       flags=["unreadable"])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_UNREADABLE"))

    def test_no_exceptions_given_is_the_old_behaviour(self):
        c = item_check([(st("a", "/x/s1"), hit("Test.Sig", False))], set(), "1.4.6", DB)
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))

    def test_the_waived_pass_counts_bytes_once_per_file(self):
        c = self.check([(st("a", "/x/s1"), hit("Test.Sig", False))], {"/x/s1": [hit("Test.Sig")] * 2},
                       sizes={"/x/s1": 15})
        self.assertIn("1 files, 15 bytes", c.detail)


class ExceptionsForTests(unittest.TestCase):
    def test_reads_the_entry_the_match_names(self):
        self.assertEqual(exceptions_for("i", {"i": matched()}, SNORT), LISTED)

    def test_a_failed_or_missing_match_gives_nothing(self):
        self.assertEqual(exceptions_for("i", {"i": matched(result="failed")}, SNORT), {})
        self.assertEqual(exceptions_for("i", {}, SNORT), {})
        self.assertEqual(exceptions_for("i", {"i": []}, SNORT), {})
        self.assertEqual(exceptions_for("i", {"i": [Check("sha256", "passed", None, "x")]}, SNORT), {})

    def test_a_match_by_file_name_alone_gives_nothing(self):
        # Supporting files and .cvd files match by name. No bytes are pinned, so no exception applies.
        by_name = Check("catalog-match", "passed", None, "x", match={"entry": "snort", "by": "file-name", "value": "f"})
        self.assertEqual(exceptions_for("i", {"i": [by_name]}, SNORT), {})
        by_bytes = Check("catalog-match", "passed", None, "x", match={"entry": "snort", "by": "sha256", "value": "ab"})
        self.assertEqual(exceptions_for("i", {"i": [by_bytes]}, SNORT), LISTED)

    def test_the_match_is_found_by_name_not_position(self):
        other = Check("sha256", "passed", None, "x")
        self.assertEqual(exceptions_for("i", {"i": [matched()[0], other]}, SNORT), LISTED)
        self.assertEqual(exceptions_for("i", {"i": [other, matched()[0]]}, SNORT), LISTED)

    def test_an_unknown_entry_gives_nothing(self):
        self.assertEqual(exceptions_for("i", {"i": matched("nobody")}, SNORT), {})

    def test_no_entries_gives_nothing(self):
        self.assertEqual(exceptions_for("i", {"i": matched()}, None), {})

    def test_malformed_values_give_nothing_and_never_raise(self):
        bad = ["a string", {"signature": "Test.Sig", "reason": REASON}, 7, None, [None, "x", 3],
               [{"reason": REASON}], [{"signature": "Test.Sig"}], [{"signature": 5, "reason": REASON}],
               [{"signature": "Test.Sig", "reason": 5}], [{"signature": "*", "reason": REASON}],
               [{"signature": ["Test.Sig"], "reason": REASON}], [{"signature": "Test.Sig", "reason": "too short"}]]
        for value in bad:
            with self.subTest(value=value):
                self.assertEqual(exceptions_for("i", {"i": matched()}, entries_with(value)), {})
        for entries in ([], "x", {"snort": "x"}, {"snort": None}, {"snort": {"scan_exceptions": None}}):
            self.assertEqual(exceptions_for("i", {"i": matched()}, entries), {})
        weird = Check("catalog-match", "passed", None, "x", match={"entry": ["snort"]})
        self.assertEqual(exceptions_for("i", {"i": [weird]}, SNORT), {})
        text = Check("catalog-match", "passed", None, "x", match="x")
        self.assertEqual(exceptions_for("i", {"i": [text]}, SNORT), {})
        self.assertEqual(exceptions_for("i", {"i": "x"}, SNORT), {})

    def test_one_bad_item_does_not_drop_the_good_ones(self):
        entries = entries_with([{"reason": REASON}, {"signature": "Test.Sig", "reason": REASON}, "x"])
        self.assertEqual(exceptions_for("i", {"i": matched()}, entries), LISTED)


class CleanLabelTests(unittest.TestCase):
    def test_label_is_cleaned_and_cut(self):
        out = clean_label("a\nb\rc\x00d\x7fe\t" + "z" * 500)
        self.assertEqual(out[:10], "a b c d e ")
        self.assertLessEqual(len(out), scan.LABEL_MAX)
        self.assertTrue(out.endswith("…"))
        for ch in out:
            self.assertGreaterEqual(ord(ch), 32)
            self.assertNotEqual(ord(ch), 127)

    def test_short_label_is_unchanged(self):
        self.assertEqual(clean_label("content/a.bin"), "content/a.bin")

    def test_exactly_max_is_unchanged(self):
        self.assertEqual(clean_label("y" * 200), "y" * 200)

    def test_non_text_is_made_text(self):
        self.assertEqual(clean_label(None), "None")


class FakeClam:
    """Answers from `answers` (path -> Result); every other path is ok. Records each call."""

    def __init__(self, answers=None, on_scan=None, rescans=None, on_scan_all=None):
        self.answers, self.calls, self.on_scan = answers or {}, [], on_scan
        self.rescans, self.all_calls, self.on_scan_all = rescans or {}, [], on_scan_all

    def scan(self, paths):
        paths = list(paths)
        self.calls.append(paths)
        if self.on_scan:
            self.on_scan(paths)
        return {p: self.answers.get(p, OK) for p in paths}

    def scan_all(self, path):
        self.all_calls.append(path)
        if self.on_scan_all:
            self.on_scan_all(path)
        return list(self.rescans[path])


class FakeStager:
    """`plan`: item path -> list of Staged to yield. `not_scanned` and `unreadable` are set by the test."""

    def __init__(self, plan, not_scanned=(), unreadable=()):
        self.plan, self.not_scanned, self.unreadable = plan, list(not_scanned), list(unreadable)
        self.staged_order = []

    def stage(self, item):
        self.staged_order.append(item.path)
        for s in self.plan.get(item.path, []):
            yield s


class FakeTools:
    def __init__(self):
        self.n = 0

    def versions(self):
        self.n += 1
        return [{"name": "sigtool", "version": "1.4.6"}, {"name": "clamscan", "version": "1.4.6"}]


class FakePicker:
    def __init__(self):
        self.picks, self.noted = [], []

    def pick(self, drop, dm, results):
        self.picks.append(drop)
        return "drop-20261126-1-feed", {"daily.cvd": "ab"}

    def note_verdict(self, drop, verdict):
        self.noted.append((drop, verdict))


class FakeDm:
    def __init__(self, items):
        self.items = items


class ScanningTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.tools, self.picker = FakeTools(), FakePicker()
        self.clam = FakeClam()
        self.stager = None
        patcher = mock.patch.object(scan, "stage", side_effect=lambda *a, **k: ScanDb(a[2], "/db", DB.files))
        self.stage = patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, stager, clam=None, entries=None):
        clam = clam or self.clam
        self.factory_args = []

        def factory(*a, **k):
            self.factory_args.append((a, k))
            return clam
        return Scanning(object(), self.tools, {}, self.picker, self.root, 1200, clamscan_factory=factory,
                        stager_factory=lambda ctx, root: stager, entries=entries)

    def write(self, name, size=10):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(b"x" * size)
        return path

    def test_a_skipped_item_is_not_staged_or_scanned(self):
        # A re-vet skips a file that is promoted (#143): it stays in the map as context and is never scanned.
        gone = Item("content/gone.bin", "file")
        gone.skipped = True
        items = [Item("content/f.bin", "file"), gone]
        plan = {"content/f.bin": [Staged(self.write("s1"), "content/f.bin", "content/f.bin")]}
        stager = FakeStager(plan)
        checks, _ = self.make(stager).scan_drop("drop-1", FakeDm(items), object(), {})
        self.assertEqual(sorted(checks), ["content/f.bin"])
        self.assertEqual(stager.staged_order, ["content/f.bin"])

    def test_every_item_gets_one_check(self):
        items = [Item("content/f.bin", "file"), Item("content/i", "image", product_id="p", images=[{}]),
                 Item("content/o", "ocp")]
        plan = {"content/f.bin": [Staged(self.write("s1"), "content/f.bin", "content/f.bin")],
                "content/i": [Staged(self.write("s2"), "content/i", "i layer"),
                              Staged(self.write("s3"), "content/i", "i config")],
                "content/o": [Staged(self.write("s4"), "content/o", "o member")]}
        s = self.make(FakeStager(plan))
        checks, db = s.scan_drop("drop-1", FakeDm(items), object(), {})
        self.assertEqual(sorted(checks), ["content/f.bin", "content/i", "content/o"])
        self.assertTrue(all(c.name == "malware-scan" and c.result == "passed" for c in checks.values()))
        self.assertIn("2 files, 20 bytes", checks["content/i"].detail)
        self.assertIn("ClamAV 1.4.6, daily 28191", checks["content/f.bin"].detail)
        self.assertEqual(db.feed_drop, "drop-20261126-1-feed")

    def test_items_are_staged_in_path_order(self):
        items = [Item("content/b", "file"), Item("content/a", "file")]
        stager = FakeStager({})
        self.make(stager).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(stager.staged_order, ["content/a", "content/b"])

    def test_item_with_nothing_staged_is_not_scanned(self):
        items = [Item("content/i", "image")]
        item = items[0]
        stager = FakeStager({}, not_scanned=[item])
        checks, _ = self.make(stager).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual((checks["content/i"].result, checks["content/i"].code), ("not-checkable", "NOT_SCANNED"))

    def test_item_with_nothing_and_no_flag_is_never_passed(self):
        items = [Item("content/f", "file")]
        checks, _ = self.make(FakeStager({})).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual((checks["content/f"].result, checks["content/f"].code), ("not-checkable", "NOT_SCANNED"))
        self.assertEqual(self.clam.calls, [])

    def test_flags_reach_the_item_check(self):
        items = [Item("content/o", "ocp")]
        plan = {"content/o": [Staged(self.write("s1"), "content/o", "m")]}
        stager = FakeStager(plan, unreadable=[items[0]])
        checks, _ = self.make(stager).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(checks["content/o"].code, "SCAN_UNREADABLE")

    def test_found_in_one_item_does_not_touch_another(self):
        items = [Item("content/a", "file"), Item("content/b", "file")]
        pa, pb = self.write("s1"), self.write("s2")
        plan = {"content/a": [Staged(pa, "content/a", "content/a")],
                "content/b": [Staged(pb, "content/b", "content/b")]}
        clam = FakeClam({pb: Result("found", "Test.Sig")})
        checks, _ = self.make(FakeStager(plan), clam).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(checks["content/a"].result, "passed")
        self.assertEqual(checks["content/b"].code, "MALWARE_FOUND")

    def test_results_of_one_item_across_batches_are_joined(self):
        items = [Item("content/a", "file")]
        paths = [self.write("s%d" % n, 1) for n in range(3)]
        plan = {"content/a": [Staged(p, "content/a", "part%d" % n) for n, p in enumerate(paths)]}
        clam = FakeClam({paths[2]: Result("found", "Late.Sig")})
        with mock.patch.object(scan, "BATCH_BYTES", 1):
            checks, _ = self.make(FakeStager(plan), clam).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(len(clam.calls), 3)
        self.assertEqual(checks["content/a"].detail, "ClamAV found Late.Sig in part2")

    def test_batches_split_at_batch_bytes(self):
        items = [Item("content/a", "file"), Item("content/b", "file"), Item("content/c", "file")]
        gib = 1024 ** 3
        plan, paths = {}, []
        for name, it in zip(("s1", "s2", "s3"), items):
            p = os.path.join(self.root, name)
            with open(p, "wb") as f:
                f.truncate(gib * 3 // 2)  # sparse
            paths.append(p)
            plan[it.path] = [Staged(p, it.path, it.path)]
        gone = []

        def on_scan(batch):
            for earlier in paths[:paths.index(batch[0])]:
                gone.append(not os.path.exists(earlier))
            self.assertEqual(len(batch), 1)

        clam = FakeClam(on_scan=on_scan)
        with mock.patch.object(scan, "BATCH_BYTES", 2 * gib):
            checks, _ = self.make(FakeStager(plan), clam).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(clam.calls, [[p] for p in paths])
        self.assertEqual(gone, [True, True, True])
        self.assertFalse(any(os.path.exists(p) for p in paths))
        self.assertTrue(all(c.result == "passed" for c in checks.values()))

    def test_small_files_share_a_batch(self):
        items = [Item("content/a", "file"), Item("content/b", "file")]
        plan = {i.path: [Staged(self.write("s%d" % n), i.path, i.path)] for n, i in enumerate(items)}
        self.make(FakeStager(plan)).scan_drop("d", FakeDm(items), object(), {})
        self.assertEqual(len(self.clam.calls), 1)
        self.assertEqual(len(self.clam.calls[0]), 2)

    def test_files_are_deleted_after_the_last_batch(self):
        items = [Item("content/a", "file")]
        p = self.write("s1")
        self.make(FakeStager({"content/a": [Staged(p, "content/a", "a")]})).scan_drop("d", FakeDm(items), object(), {})
        self.assertFalse(os.path.exists(p))

    def test_a_fault_deletes_the_batch_and_propagates(self):
        items = [Item("content/a", "file")]
        p = self.write("s1")

        class Boom:
            def scan(self, paths):
                raise NoMemory("need 1200 MB, 5 MB available")
        s = self.make(FakeStager({"content/a": [Staged(p, "content/a", "a")]}), Boom())
        with self.assertRaises(NoMemory):
            s.scan_drop("d", FakeDm(items), object(), {})
        self.assertFalse(os.path.exists(p))

    def test_a_missing_result_is_a_fault(self):
        items = [Item("content/a", "file")]
        p = self.write("s1")

        class Short:
            def scan(self, paths):
                return {}
        with self.assertRaises(ToolError):
            self.make(FakeStager({"content/a": [Staged(p, "content/a", "a")]}), Short()).scan_drop(
                "d", FakeDm(items), object(), {})

    def test_no_scan_db_propagates(self):
        self.picker.pick = mock.Mock(side_effect=NoScanDb("none"))
        with self.assertRaises(NoScanDb):
            self.make(FakeStager({})).scan_drop("d", FakeDm([Item("content/a", "file")]), object(), {})

    def test_database_staged_once_per_run(self):
        s = self.make(FakeStager({}))
        _, db1 = s.scan_drop("drop-1", FakeDm([Item("content/a", "file")]), object(), {})
        _, db2 = s.scan_drop("drop-2", FakeDm([Item("content/b", "file")]), object(), {})
        self.assertEqual(self.stage.call_count, 1)
        self.assertIs(db1, db2)
        self.assertEqual(self.picker.picks, ["drop-1", "drop-2"])

    def test_the_stage_call_gets_the_run_pieces(self):
        s = self.make(FakeStager({}))
        s.db_for("drop-1", FakeDm([]), {})
        nexus, ledger, feed, files, root = self.stage.call_args[0]
        self.assertEqual((feed, files, root), ("drop-20261126-1-feed", {"daily.cvd": "ab"}, self.root))
        self.assertIs(nexus, s.nexus)
        self.assertIs(ledger, s.ledger)

    def test_note_verdict_goes_to_the_picker(self):
        s = self.make(FakeStager({}))
        s.note_verdict("drop-1", {"v": 1})
        self.assertEqual(self.picker.noted, [("drop-1", {"v": 1})])

    def test_engine_comes_from_the_tools_once(self):
        s = self.make(FakeStager({}))
        self.assertEqual(s.engine, "1.4.6")
        self.assertEqual(s.engine, "1.4.6")
        self.assertEqual(self.tools.n, 1)

    def test_clamscan_is_built_for_the_database(self):
        items = [Item("content/a", "file")]
        p = self.write("s1")
        self.make(FakeStager({"content/a": [Staged(p, "content/a", "a")]})).scan_drop("d", FakeDm(items), object(), {})
        (args, _), = self.factory_args
        self.assertEqual(args[0], self.tools)
        self.assertEqual(args[1], "/db")
        self.assertTrue(args[2].startswith(self.root))
        self.assertEqual(args[3], 1200)

    def test_the_memory_wait_is_one_budget_for_the_whole_run(self):
        # Each drop gets its own ClamScan, but one job waits at most mem_wait_s in all (P1-F4-S6).
        class Waited(FakeClam):
            waited = 200

        self.factory_args = []
        made = []

        def factory(*a, **k):
            self.factory_args.append((a, k))
            clam = Waited()
            made.append(clam)
            return clam
        s = Scanning(object(), self.tools, {}, self.picker, self.root, 1200, clamscan_factory=factory,
                     stager_factory=lambda ctx, root: FakeStager({}), mem_wait_s=500)
        s.scan_drop("d1", FakeDm([]), object(), {})
        s.scan_drop("d2", FakeDm([]), object(), {})
        self.assertEqual([k["wait_s"] for _, k in self.factory_args], [500, 300])

    def test_a_drop_that_gave_up_on_memory_still_spends_its_wait(self):
        # The fault path: the first drop waits 200 s, then NoMemory. The second gets only the rest.
        class Gives:
            waited = 200

            def scan(self, paths):
                raise NoMemory("need 1200 MB, 5 MB available")

        class Fine(FakeClam):
            waited = 0
        clams = iter([Gives(), Fine()])
        self.factory_args = []

        def factory(*a, **k):
            self.factory_args.append((a, k))
            return next(clams)
        p = self.write("s1")
        stager = FakeStager({"content/a": [Staged(p, "content/a", "a")]})
        s = Scanning(object(), self.tools, {}, self.picker, self.root, 1200, clamscan_factory=factory,
                     stager_factory=lambda ctx, root: stager, mem_wait_s=500)
        with self.assertRaises(NoMemory):
            s.scan_drop("d1", FakeDm([Item("content/a", "file")]), object(), {})
        s.scan_drop("d2", FakeDm([]), object(), {})
        self.assertEqual([k["wait_s"] for _, k in self.factory_args], [500, 300])

    # Scan exceptions (story P1-F1-S9)

    def run_one(self, entries=SNORT, match=None, first=None, rescans=None, labels=("content/a",), **clam_kw):
        """One item `content/a` with one staged file per label. -> (check, clam, paths)."""
        item = Item("content/a", "file")
        paths = [self.write("w%d" % n) for n, _ in enumerate(labels)]
        plan = {"content/a": [Staged(p, "content/a", lab) for p, lab in zip(paths, labels)]}
        clam = FakeClam({p: first or hit("Test.Sig", False) for p in paths},
                        rescans={p: (rescans or [hit("Test.Sig")]) for p in paths}, **clam_kw)
        results = {"content/a": match or matched()}
        checks, _ = self.make(FakeStager(plan), clam, entries).scan_drop("d", FakeDm([item]), object(), results)
        return checks["content/a"], clam, paths

    def test_listed_hit_passes_with_waived(self):
        c, clam, paths = self.run_one()
        self.assertEqual((c.result, c.code), ("passed", None))
        self.assertIn("nothing found except waived: Test.Sig", c.detail)
        self.assertEqual(c.waived, [{"signature": "Test.Sig", "file": "content/a", "reason": REASON}])
        self.assertEqual(clam.all_calls, paths)

    def test_unlisted_hit_still_rejects(self):
        c, clam, _ = self.run_one(first=hit("Other.Sig", False))
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertEqual(clam.all_calls, [])

    def test_unlisted_match_in_the_rescan_rejects(self):
        c, _, _ = self.run_one(rescans=[hit("Test.Sig"), hit("Other.Sig")])
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertIn("Other.Sig", c.detail)

    def test_unlisted_match_printed_twice_in_the_rescan_rejects(self):
        c, _, _ = self.run_one(rescans=[hit("Test.Sig"), hit("Test.Sig"), hit("Other.Sig"), hit("Other.Sig")])
        self.assertEqual((c.code, c.detail), ("MALWARE_FOUND", "ClamAV found Other.Sig in content/a"))

    def test_listed_match_printed_twice_in_the_rescan_passes_once(self):
        c, _, _ = self.run_one(rescans=[hit("Test.Sig"), hit("Test.Sig")])
        self.assertEqual(c.result, "passed")
        self.assertEqual(len(c.waived), 1)
        self.assertIn("1 files", c.detail)

    def test_rescan_runs_before_the_file_is_deleted(self):
        seen = []
        c, clam, paths = self.run_one(on_scan_all=lambda p: seen.append(os.path.exists(p)))
        self.assertEqual(seen, [True])
        self.assertEqual(c.result, "passed")
        self.assertFalse(os.path.exists(paths[0]))  # and it is deleted after

    def test_the_rescan_is_only_for_listed_hits(self):
        item = Item("content/a", "file")
        p1, p2, p3 = self.write("a"), self.write("b"), self.write("c")
        plan = {"content/a": [Staged(p, "content/a", "f%d" % n) for n, p in enumerate((p1, p2, p3))]}
        clam = FakeClam({p1: hit("Test.Sig", False), p2: hit("Other.Sig", False)},
                        rescans={p1: [hit("Test.Sig")]})
        checks, _ = self.make(FakeStager(plan), clam, SNORT).scan_drop(
            "d", FakeDm([item]), object(), {"content/a": matched()})
        self.assertEqual(clam.all_calls, [p1])
        self.assertEqual(checks["content/a"].code, "MALWARE_FOUND")

    def test_a_rescan_that_does_not_repeat_the_hit_is_not_scanned(self):
        c, _, _ = self.run_one(rescans=[Result("ok", None, allmatch=True)])
        self.assertEqual((c.result, c.code), ("not-checkable", "NOT_SCANNED"))
        self.assertIsNone(c.waived)

    def test_crashed_rescan_is_scan_crashed(self):
        c, _, _ = self.run_one(rescans=[Result("crashed", None, allmatch=True)])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_CRASHED"))

    def test_a_limit_line_in_the_rescan_is_scan_limit(self):
        c, _, _ = self.run_one(rescans=[hit("Test.Sig"), Result("limit", "Heuristics.Limits.Exceeded", True)])
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_LIMIT"))

    def test_limits_are_never_waived(self):
        c, clam, _ = self.run_one(first=Result("limit", "Test.Sig"))
        self.assertEqual((c.result, c.code), ("not-checkable", "SCAN_LIMIT"))
        self.assertEqual(clam.all_calls, [])

    def test_exceptions_come_from_the_catalog_match_not_the_label(self):
        item = Item("content/a", "file", product_id="snort")  # the DMZ's label says snort
        for n, results in enumerate(({"content/a": matched(result="failed")}, {"content/a": []}, {})):
            p = self.write("w%d" % n)  # each run stages its own file, as the real stager does
            plan = {"content/a": [Staged(p, "content/a", "content/a")]}
            clam = FakeClam({p: hit("Test.Sig", False)}, rescans={p: [hit("Test.Sig")]})
            c = self.make(FakeStager(plan), clam, SNORT).scan_drop(
                "d", FakeDm([item]), object(), results)[0]["content/a"]
            self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
            self.assertEqual(clam.all_calls, [])

    def test_a_match_to_another_entry_gets_that_entry_s_exceptions_only(self):
        entries = dict(SNORT, grype={"id": "grype"})
        c, clam, _ = self.run_one(entries=entries, match=matched("grype"))
        self.assertEqual(c.code, "MALWARE_FOUND")
        self.assertEqual(clam.all_calls, [])

    def test_exceptions_do_not_spread(self):
        items = [Item("content/a", "file"), Item("content/b", "file")]
        pa, pb = self.write("s1"), self.write("s2")
        plan = {"content/a": [Staged(pa, "content/a", "content/a")],
                "content/b": [Staged(pb, "content/b", "content/b")]}
        clam = FakeClam({pa: hit("Test.Sig", False), pb: hit("Test.Sig", False)},
                        rescans={pa: [hit("Test.Sig")], pb: [hit("Test.Sig")]})
        entries = dict(SNORT, grype={"id": "grype"})
        results = {"content/a": matched("snort"), "content/b": matched("grype")}
        checks, _ = self.make(FakeStager(plan), clam, entries).scan_drop("d", FakeDm(items), object(), results)
        self.assertEqual(checks["content/a"].result, "passed")
        self.assertEqual(checks["content/b"].code, "MALWARE_FOUND")
        self.assertEqual(clam.all_calls, [pa])

    def test_malformed_exceptions_waive_nothing(self):
        for value in ("Test.Sig", {"signature": "Test.Sig", "reason": REASON},
                      [{"reason": REASON}], [{"signature": "Test.Sig"}], [None, 3]):
            with self.subTest(value=value):
                c, clam, _ = self.run_one(entries=entries_with(value))
                self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
                self.assertEqual(clam.all_calls, [])

    def test_no_entries_is_s2_behaviour(self):
        c, clam, _ = self.run_one(entries=None)
        self.assertEqual((c.result, c.code), ("failed", "MALWARE_FOUND"))
        self.assertEqual(clam.all_calls, [])

    def test_waived_member_and_whole_file_are_both_named(self):
        c, clam, _ = self.run_one(labels=("t.tgz (member r.rules)", "t.tgz"))
        self.assertEqual(c.result, "passed")
        self.assertEqual([w["file"] for w in c.waived], ["t.tgz", "t.tgz (member r.rules)"])
        self.assertIn("2 files", c.detail)
        self.assertEqual(len(clam.all_calls), 2)

    def test_a_fault_in_the_rescan_propagates_and_deletes_the_batch(self):
        class Boom(FakeClam):
            def scan_all(self, path):
                raise NoMemory("low")
        item = Item("content/a", "file")
        p = self.write("w")
        plan = {"content/a": [Staged(p, "content/a", "content/a")]}
        with self.assertRaises(NoMemory):
            self.make(FakeStager(plan), Boom({p: hit("Test.Sig", False)}), SNORT).scan_drop(
                "d", FakeDm([item]), object(), {"content/a": matched()})
        self.assertFalse(os.path.exists(p))


if __name__ == "__main__":
    unittest.main()
