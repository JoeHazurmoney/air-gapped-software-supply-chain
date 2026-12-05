"""Tests for plan() and Config in bin/intake_drop.py (story P1-F3-S2)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import intake_drop as idr  # noqa: E402
from verify import Asset  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 11, 23, 12, 0, 0, tzinfo=UTC)
H = timedelta(hours=1)
CFG = idr.Config()


def A(path, age):
    return Asset(path=path, sha256="0" * 64, size=1, created=NOW - age, id=path)


def summary(sealed=True):
    reqs = [{"ts": "t", "ip": "10.0.0.1", "method": "PUT", "path": "SHA256SUMS", "status": 201}]
    return {"name": "x", "requests": reqs if sealed else [], "updated": "t"}


def rec(status, age):
    return {"name": "n", "status": status,
            "handled_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ")}


def kinds(acts):
    return [(a.kind, a.name) for a in acts]


class PlanTests(unittest.TestCase):
    def plan(self, assets, records=None, summaries=None, cfg=CFG):
        return idr.plan(assets, records or {}, summaries or {}, NOW, cfg)

    def test_check(self):
        d = "drop-20260101-1"
        a = [A(d + "/SHA256SUMS", 30 * H), A(d + "/f", 30 * H)]
        acts = self.plan(a, summaries={d: summary()})
        self.assertEqual(kinds(acts), [("check", d)])
        self.assertEqual(len(acts[0].assets), 2)

    def test_wait_log(self):
        d = "drop-20260101-1"
        a = [A(d + "/SHA256SUMS", 2 * H), A(d + "/f", 30 * H)]
        self.assertEqual(kinds(self.plan(a, summaries={d: summary(False)})), [("wait-log", d)])
        self.assertEqual(kinds(self.plan(a)), [("wait-log", d)])  # no summary at all

    def test_reject_no_log_clock_is_the_seal(self):
        d = "drop-20260101-1"
        a = [A(d + "/SHA256SUMS", 24 * H), A(d + "/f", 1 * H)]
        self.assertEqual(kinds(self.plan(a)), [("wait-log", d)])
        a = [A(d + "/SHA256SUMS", 24 * H + timedelta(seconds=1)), A(d + "/f", 1 * H)]
        self.assertEqual(kinds(self.plan(a)), [("reject-no-log", d)])

    def test_expire_and_keep_unsealed(self):
        d = "drop-20260101-1"
        self.assertEqual(kinds(self.plan([A(d + "/f", 25 * H)])), [("expire", d)])
        self.assertEqual(kinds(self.plan([A(d + "/f", 25 * H), A(d + "/g", 1 * H)])),
                         [("keep", d)])

    def test_stray(self):
        self.assertEqual(kinds(self.plan([A("junk/x", 25 * H)])), [("stray", "junk")])
        self.assertEqual(kinds(self.plan([A("junk/x", 1 * H)])), [("keep", "junk")])

    def test_redelete_loaded(self):
        d = "drop-20260101-1"
        acts = self.plan([A(d + "/f", 5 * H)], records={d: rec("loaded", 2 * H)})
        self.assertEqual(kinds(acts), [("redelete", d)])

    def test_late_after_load(self):
        d = "drop-20260101-1"
        r = {d: rec("loaded", 50 * H)}
        old_late = A(d + "/new", 30 * H)    # after handled_at (50h ago), older than 24h
        young_late = A(d + "/newer", 1 * H)
        own = A(d + "/f", 60 * H)
        acts = self.plan([own, old_late, young_late], records=r)
        self.assertEqual(kinds(acts), [("redelete", d), ("late", d)])
        self.assertEqual([x.path for x in acts[0].assets], [own.path])
        self.assertEqual([x.path for x in acts[1].assets], [old_late.path])
        self.assertEqual(kinds(self.plan([young_late], records=r)), [("keep", d)])

    def test_expired_unsealed_everything_is_late(self):
        d = "drop-20260101-1"
        r = {d: rec("expired-unsealed", 50 * H)}
        acts = self.plan([A(d + "/f", 60 * H), A(d + "/g", 1 * H)], records=r)
        self.assertEqual(kinds(acts), [("late", d)])
        self.assertEqual([x.path for x in acts[0].assets], [d + "/f"])
        self.assertEqual(kinds(self.plan([A(d + "/g", 1 * H)], records=r)), [("keep", d)])

    def test_remove_rejected(self):
        d = "drop-20260101-1"
        a = [A(d + "/f", 9 * 24 * H)]
        self.assertEqual(kinds(self.plan(a, records={d: rec("rejected", 8 * 24 * H)})),
                         [("remove-rejected", d)])
        self.assertEqual(kinds(self.plan(a, records={d: rec("rejected", 2 * 24 * H)})),
                         [("keep", d)])

    def test_plan_time_edges(self):
        d = "drop-20260101-1"
        s = timedelta(seconds=1)
        self.assertEqual(kinds(self.plan([A(d + "/f", 24 * H)])), [("keep", d)])
        self.assertEqual(kinds(self.plan([A(d + "/f", 24 * H + s)])), [("expire", d)])
        a = [A(d + "/f", 30 * 24 * H)]
        week = timedelta(days=7)
        self.assertEqual(kinds(self.plan(a, records={d: rec("rejected", week)})), [("keep", d)])
        self.assertEqual(kinds(self.plan(a, records={d: rec("rejected", week + s)})),
                         [("remove-rejected", d)])

    def test_plan_test_drops(self):
        sealed = ["drop-20260101-78", "drop-20260101-79", "drop-20260101-86"]
        open_ = ["drop-20260101-80", "drop-20260101-81", "drop-20260101-87", "drop-20260101-88"]
        a, sums = [], {}
        for d in sealed:
            a += [A(d + "/SHA256SUMS", 48 * H), A(d + "/content/x", 48 * H)]
            sums[d] = summary()
        for d in open_:
            a += [A(d + "/content/x", 48 * H)]
        acts = self.plan(a, summaries=sums)
        self.assertEqual(sorted(x.kind for x in acts), ["check"] * 3 + ["expire"] * 4)

    def test_plan_checks_folder_is_stray(self):
        a = [A("checks/20260101T000000Z/new.bin", 25 * H)]
        self.assertEqual(kinds(self.plan(a)), [("stray", "checks")])

    def test_order_drops_then_strays(self):
        a = [A("zzz/x", 25 * H), A("drop-20260101-2/f", 1 * H), A("aaa/x", 25 * H),
             A("drop-20260101-1/f", 1 * H)]
        self.assertEqual([n for _, n in kinds(self.plan(a))],
                         ["drop-20260101-1", "drop-20260101-2", "aaa", "zzz"])

    def test_record_without_files_gives_nothing(self):
        self.assertEqual(self.plan([], records={"drop-20260101-1": rec("loaded", H)}), [])

    def test_drop_name_pattern(self):
        # One drop per kind of content (P1-F2-S8): the kind is an optional suffix.
        for ok in ("drop-20261125-91", "drop-20261125-91-oci", "drop-20261125-91-rpm",
                   "drop-20261125-91-raw", "drop-20261125-91-feed", "drop-20261125-91-ocp",
                   "drop-20261125-90-catalog"):
            self.assertIsNotNone(idr.DROP.fullmatch(ok), ok)
        for bad in ("drop-20261125-91-foo", "drop-20261125-91-", "drop-20261125-91-oci-x",
                    "drop-20261125-90-catalogx"):
            self.assertIsNone(idr.DROP.fullmatch(bad), bad)


class ConfigTests(unittest.TestCase):
    def test_config_from_env(self):
        c = idr.Config.from_env({"INTAKE_SOURCES": "10.0.0.1"})
        self.assertEqual((c.unsealed_hours, c.rejected_days, c.sources, c.dry_run),
                         (24, 7, frozenset({"10.0.0.1"}), False))
        c = idr.Config.from_env({"INTAKE_SOURCES": "10.0.0.1, 10.0.0.2  10.0.0.3",
                                 "INTAKE_UNSEALED_HOURS": "0.5", "INTAKE_REJECTED_DAYS": "2",
                                 "INTAKE_DRY_RUN": "true"})
        self.assertEqual(c.sources, frozenset({"10.0.0.1", "10.0.0.2", "10.0.0.3"}))
        self.assertEqual((c.unsealed_hours, c.rejected_days, c.dry_run), (0.5, 2, True))
        for ok in ("false", ""):
            self.assertFalse(idr.Config.from_env({"INTAKE_SOURCES": "1.1.1.1", "INTAKE_DRY_RUN": ok}).dry_run)
        for bad in ("x", "-1", "nan", "inf"):
            with self.assertRaises(idr.ConfigError) as cm:
                idr.Config.from_env({"INTAKE_SOURCES": "1.1.1.1", "INTAKE_UNSEALED_HOURS": bad})
            self.assertEqual(cm.exception.code, "BAD_CONFIG")
            self.assertIsInstance(cm.exception, ValueError)
        with self.assertRaises(idr.ConfigError):
            idr.Config.from_env({"INTAKE_SOURCES": "1.1.1.1", "INTAKE_REJECTED_DAYS": "-1"})

    def test_dry_run_is_strict(self):
        for bad in ("TRUE", "True", "1", "yes", "ture", " true"):
            with self.assertRaises(idr.ConfigError, msg=bad) as cm:
                idr.Config.from_env({"INTAKE_SOURCES": "1.1.1.1", "INTAKE_DRY_RUN": bad})
            self.assertEqual(cm.exception.code, "BAD_CONFIG")

    def test_no_sources_is_a_config_error(self):
        for env in ({}, {"INTAKE_SOURCES": ""}, {"INTAKE_SOURCES": " , "}):
            with self.assertRaises(idr.ConfigError) as cm:
                idr.Config.from_env(env)
            self.assertEqual(cm.exception.code, "BAD_CONFIG")


if __name__ == "__main__":
    unittest.main()
