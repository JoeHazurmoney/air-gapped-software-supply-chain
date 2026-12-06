"""Tests for bin/purge.py, the rule for deleting rejected and refused items from quarantine (story P1-F5-S3, #239).

Plain dicts only: the module reads nothing and calls no service.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import promo_index  # noqa: E402
import promote  # noqa: E402
import purge  # noqa: E402

HEX = "ab" + "0" * 62
OTHER = "cd" + "1" * 62
NOW = datetime(2026, 12, 6, 18, 0, 0, tzinfo=timezone.utc)
RUN = {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901}


class Rec(dict):
    rel = None
    file_sha256 = None


def rec(hx=HEX, drop="drop-20261101-5-raw", verdict="rejected", decision="blocked", vetted_at="2026-11-01T10:00:00Z",
        code="HASH_MISMATCH", name="tool.tar.gz", kind="file"):
    r = Rec({"drop": drop, "subject": {"kind": kind, "sha256": hx, "drop_path": "content/raw/tool/" + name,
                                       "item_path": "content/raw/tool/" + name},
             "verdict": verdict, "code": code, "vetted_at": vetted_at})
    if decision:
        r["decision"] = {"result": decision, "reasons": [{"code": "R1", "detail": "d", "findings": []}]}
    r.file_sha256 = "f" * 64
    return r


def cands(recs, refusals=None, approved=(), now=NOW, window=30):
    return purge.candidates(recs, refusals or {}, lambda h: h in approved, now, window)


class WindowTests(unittest.TestCase):
    def test_default_is_30_when_unset_or_empty(self):
        self.assertEqual(purge.window_days({}), 30)
        self.assertEqual(purge.window_days({"PROMOTE_REJECTED_DAYS": ""}), 30)

    def test_whole_days_from_0_to_3650(self):
        for text, days in (("0", 0), ("7", 7), ("3650", 3650), ("007", 7)):
            self.assertEqual(purge.window_days({"PROMOTE_REJECTED_DAYS": text}), days)

    def test_anything_else_is_a_value_error(self):
        for text in ("3651", "-1", "1.5", "30d", " 30", "+5", "ten", "99999", "٣٠"):
            with self.assertRaises(ValueError, msg=repr(text)):
                purge.window_days({"PROMOTE_REJECTED_DAYS": text})


class DeadReasonTests(unittest.TestCase):
    def test_each_reason(self):
        self.assertEqual(purge.dead_reason(rec(verdict="rejected", decision="blocked"), False), "rejected")
        self.assertEqual(purge.dead_reason(rec(verdict="rejected", decision="auto"), False), "rejected")
        self.assertEqual(purge.dead_reason(rec(verdict="passed", decision="blocked"), False), "blocked")
        self.assertEqual(purge.dead_reason(rec(verdict="not-checkable", decision="blocked"), False), "blocked")
        self.assertEqual(purge.dead_reason(rec(verdict="rejected", decision=None), False), "rejected")
        self.assertEqual(purge.dead_reason(rec(verdict="passed", decision="approval"), True), "refused")

    def test_a_record_nobody_ruled_on_is_not_dead(self):
        # The lab has passed records from before the policy step. A purge of those would delete good files.
        for verdict, decision in (("passed", None), ("not-checkable", None), ("not-checkable", "auto"),
                                  ("passed", "maybe"), ("odd", None)):
            self.assertIsNone(purge.dead_reason(rec(verdict=verdict, decision=decision), False), (verdict, decision))

    def test_a_record_that_could_move_is_live(self):
        for verdict, decision in (("passed", "auto"), ("passed", "approval"), ("not-checkable", "approval")):
            self.assertIsNone(purge.dead_reason(rec(verdict=verdict, decision=decision), False), (verdict, decision))

    def test_may_move_is_promotable_in_approve_mode(self):
        # The rule is copied from promote.py so purge.py imports nothing from the job. This holds the two together.
        for verdict in ("passed", "rejected", "not-checkable", "odd", None):
            for decision in ("auto", "approval", "blocked", "maybe", None):
                r = {"verdict": verdict, "decision": {"result": decision} if decision else None}
                self.assertEqual(purge.may_move(r), promote.promotable(r, "approve"), (verdict, decision))
        self.assertFalse(purge.may_move({"verdict": "passed", "decision": "auto"}))


class DecidedAtTests(unittest.TestCase):
    def test_a_rejected_record_is_dated_by_vetted_at(self):
        self.assertEqual(purge.decided_at(rec(), None), datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc))

    def test_a_refused_record_is_dated_by_the_refusal(self):
        r = rec(verdict="passed", decision="approval")
        got = purge.decided_at(r, {"refused_at": "2026-12-01T08:30:00Z"})
        self.assertEqual(got, datetime(2026, 12, 1, 8, 30, 0, tzinfo=timezone.utc))

    def test_a_missing_or_bad_time_is_none(self):
        for bad in (None, "", "yesterday", "2026-11-01", "2026-11-01T10:00:00+00:00", "2026-13-01T10:00:00Z", 5, ["x"]):
            self.assertIsNone(purge.decided_at(rec(vetted_at=bad), None), repr(bad))
            self.assertIsNone(purge.decided_at(rec(), {"refused_at": bad}), repr(bad))
        self.assertIsNone(purge.decided_at(rec(), {}))
        self.assertIsNone(purge.decided_at(rec(), "not a dict"))


class CandidateTests(unittest.TestCase):
    def test_a_dead_old_hash_is_a_candidate(self):
        (c,) = cands([rec()])
        self.assertEqual((c["sha256"], c["kind"], c["why"]), (HEX, "file", "rejected"))
        self.assertEqual(c["newest"], datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(len(c["items"]), 1)

    def test_a_live_record_in_another_drop_saves_the_hash(self):
        dead = rec()
        live = rec(drop="drop-20261102-6-raw", verdict="passed", decision="auto")
        self.assertEqual(cands([dead, live]), [])
        waits = rec(drop="drop-20261102-6-raw", verdict="passed", decision="approval")
        self.assertEqual(cands([dead, waits]), [])

    def test_another_hash_is_judged_on_its_own(self):
        live_other = rec(hx=OTHER, verdict="passed", decision="auto")
        (c,) = cands([rec(), live_other])
        self.assertEqual(c["sha256"], HEX)

    def test_the_window_edge_to_the_second(self):
        vetted = NOW - timedelta(days=30)
        at = vetted.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(len(cands([rec(vetted_at=at)])), 1)  # exactly 30 days: old enough
        just_inside = (vetted + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(cands([rec(vetted_at=just_inside)]), [])  # one second short
        self.assertEqual(len(cands([rec(vetted_at=just_inside)], window=29)), 1)

    def test_a_window_of_zero_takes_a_decision_made_now_but_not_one_to_come(self):
        now = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(len(cands([rec(vetted_at=now)], window=0)), 1)
        later = (NOW + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(cands([rec(vetted_at=later)], window=0), [])

    def test_the_newest_decision_sets_the_age(self):
        old = rec(vetted_at="2026-09-01T00:00:00Z")
        new = rec(drop="drop-20261125-7-raw", vetted_at="2026-11-25T00:00:00Z")
        self.assertEqual(cands([old, new]), [])  # the newer record is inside the window
        (c,) = cands([old, new], window=10)
        self.assertEqual(c["newest"], datetime(2026, 11, 25, tzinfo=timezone.utc))
        self.assertEqual([i["record"]["drop"] for i in c["items"]], ["drop-20261101-5-raw", "drop-20261125-7-raw"])

    def test_a_refusal_newer_than_the_record_sets_the_age(self):
        r = rec(verdict="passed", decision="approval", vetted_at="2026-09-01T00:00:00Z")
        refusals = {purge.key(r): {"refused_at": "2026-12-01T00:00:00Z"}}
        self.assertEqual(cands([r], refusals), [])  # the record is old, the refusal is five days old
        (c,) = cands([r], refusals, window=5)
        self.assertEqual((c["why"], c["newest"]), ("refused", datetime(2026, 12, 1, tzinfo=timezone.utc)))

    def test_a_refusal_for_one_record_does_not_cover_another(self):
        a = rec(verdict="passed", decision="approval", drop="drop-20261101-5-raw")
        b = rec(verdict="passed", decision="approval", drop="drop-20261102-6-raw")
        refusals = {purge.key(a): {"refused_at": "2026-11-01T00:00:00Z"}}
        self.assertEqual(cands([a, b], refusals), [])  # b still waits for a person

    def test_a_missing_or_bad_time_never_purges(self):
        for bad in (None, "", "not a time", "2026-11-01"):
            self.assertEqual(cands([rec(vetted_at=bad)]), [], repr(bad))
        self.assertEqual(cands([rec(), rec(drop="drop-20261102-6-raw", vetted_at="junk")]), [])
        r = rec(verdict="passed", decision="approval")
        self.assertEqual(cands([r], {purge.key(r): {"refused_at": "junk"}}), [])

    def test_an_approved_hash_is_left_alone(self):
        self.assertEqual(cands([rec()], approved={HEX}), [])
        self.assertEqual(len(cands([rec()], approved={OTHER})), 1)

    def test_the_approved_index_is_asked_last(self):
        asked = []
        purge.candidates([rec(), rec(hx=OTHER, vetted_at="2026-12-05T00:00:00Z")], {}, lambda h: asked.append(h) or False, NOW, 30)
        self.assertEqual(asked, [HEX])  # the young hash never reached the index

    def test_candidates_come_in_hash_order(self):
        got = cands([rec(hx=OTHER), rec(hx=HEX)])
        self.assertEqual([c["sha256"] for c in got], [HEX, OTHER])

    def test_a_record_without_a_decision_is_kept(self):
        self.assertEqual(cands([rec(verdict="passed", decision=None)]), [])
        self.assertEqual(cands([rec(verdict="not-checkable", decision=None)]), [])

    def test_a_record_without_a_decision_saves_a_hash_that_was_also_rejected(self):
        self.assertEqual(cands([rec(), rec(drop="drop-20261102-6-raw", verdict="passed", decision=None)]), [])


class RemovalEntryTests(unittest.TestCase):
    def test_the_entry_has_the_documented_shape(self):
        r = rec()
        r.rel = "records/sha256/ab/%s/drop-20261101-5-raw/0123456789abcdef.json" % HEX
        (c,) = cands([r])
        entry = purge.removal_entry(c, NOW, 30, RUN)
        self.assertEqual(entry, {
            "schema_version": 1, "sha256": HEX, "kind": "file", "removed_at": "2026-12-06T18:00:00Z", "window_days": 30,
            "newest_decision_at": "2026-11-01T10:00:00Z",
            "records": [{"drop": "drop-20261101-5-raw", "record_path": r.rel, "record_sha256": "f" * 64,
                         "why": "rejected", "code": "HASH_MISMATCH"}],
            "pipeline": RUN})

    def test_the_run_block_is_copied_not_shared(self):
        (c,) = cands([rec()])
        entry = purge.removal_entry(c, NOW, 30, RUN)
        entry["pipeline"]["id"] = 1
        self.assertEqual(RUN["id"], 77)

    def test_the_code_falls_back_to_the_first_decision_reason(self):
        r = rec(verdict="passed", decision="blocked", code=None)
        (c,) = cands([r])
        self.assertEqual(purge.removal_entry(c, NOW, 30, RUN)["records"][0]["code"], "R1")

    def test_a_record_without_a_path_gets_the_one_its_subject_gives(self):
        (c,) = cands([rec()])
        path = purge.removal_entry(c, NOW, 30, RUN)["records"][0]["record_path"]
        self.assertRegex(path, r"records/sha256/ab/%s/drop-20261101-5-raw/[0-9a-f]{16}\.json" % HEX)

    def test_every_record_of_the_hash_is_listed(self):
        (c,) = cands([rec(), rec(drop="drop-20261102-6-raw", verdict="passed", decision="blocked", code=None)])
        got = purge.removal_entry(c, NOW, 30, RUN)["records"]
        self.assertEqual(sorted(x["why"] for x in got), ["blocked", "rejected"])


class RemovalPathTests(unittest.TestCase):
    def test_path(self):
        self.assertEqual(promo_index.removal_path(HEX), "removed/sha256/ab/%s.json" % HEX)

    def test_a_bad_hash_is_a_value_error(self):
        for bad in ("", "ab", HEX.upper(), HEX + "0", None, 5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                promo_index.removal_path(bad)


if __name__ == "__main__":
    unittest.main()
