"""Tests for the read planner in gitlab_snapshot.py (PC-F1-S1, #186). Run: run-tests.sh helpers."""
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import gitlab_snapshot as g  # noqa: E402
import snapfix  # noqa: E402

VET, DMZ = "vet-git01", "dmz-git01"
PER = "?per_page=100"


def by_id(host):
    return sorted((pid, name) for name, pid in snapfix.PROJECT_IDS[host].items())


def sched_ids(name):
    return [1, 2, 3] if name == "acquire" else [2]


def simple(items):
    return [(i["save"], i["path"]) for i in items]


class PlanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = snapfix.make_work(self._tmp.name)

    def reads(self, host, stage):
        return g.reads(self.work, host, stage)

    def put(self, host, save, obj, **kw):
        snapfix.put_answer(self.work, host, save, obj, **kw)

    # --- The table -------------------------------------------------------------------------------

    def test_base_reads_match_table(self):
        want = [
            ("version.json", "version"),
            ("projects.json", "projects?per_page=100&simple=true&order_by=id&sort=asc"),
            ("runners.json", "runners/all" + PER),
            ("users.json", "users?per_page=100&order_by=id&sort=asc"),
            ("tokens.json", "personal_access_tokens" + PER),
            ("instance-variables.json", "admin/ci/variables" + PER),
            ("group.json", "groups/supply-chain?with_projects=false"),
            ("group-members.json", "groups/supply-chain/members" + PER),
            ("group-variables.json", "groups/supply-chain/variables" + PER),
            ("group-access-tokens.json", "groups/supply-chain/access_tokens" + PER),
        ]
        for host in (VET, DMZ):
            self.assertEqual(simple(self.reads(host, "base")), want)

    def test_projects_reads_match_table(self):
        for host in (VET, DMZ):
            want = []
            for pid, name in by_id(host):
                p, api = "p/%s/" % name, "projects/%d" % pid
                want += [
                    (p + "project.json", api),
                    (p + "protected-branches.json", api + "/protected_branches" + PER),
                    (p + "protected-tags.json", api + "/protected_tags" + PER),
                    (p + "approvals.json", api + "/approvals"),
                    (p + "approval-rules.json", api + "/approval_rules" + PER),
                    (p + "variables.json", api + "/variables" + PER),
                    (p + "schedules.json", api + "/pipeline_schedules" + PER),
                    (p + "members.json", api + "/members" + PER),
                    (p + "access-tokens.json", api + "/access_tokens" + PER),
                    (p + "job-token-scope.json", api + "/job_token_scope"),
                    (p + "job-token-allowlist.json", api + "/job_token_scope/allowlist" + PER),
                    (p + "job-token-groups-allowlist.json", api + "/job_token_scope/groups_allowlist" + PER),
                    (p + "environments.json", api + "/environments" + PER),
                ]
            self.assertEqual(simple(self.reads(host, "projects")), want)

    def test_detail_reads_match_table(self):
        for host in (VET, DMZ):
            want = [("runner-%d.json" % rid, "runners/%d" % rid) for rid in (1, 2, 3)]
            for pid, name in by_id(host):
                p, api = "p/%s/" % name, "projects/%d" % pid
                want.append((p + "branch-head.json", api + "/repository/branches/main"))
                want += [(p + "schedule-%d.json" % s, api + "/pipeline_schedules/%d" % s)
                         for s in sched_ids(name)]
                want += [
                    (p + "mrs.json", api + "/merge_requests?state=merged&order_by=merged_at&sort=desc"
                     "&per_page=30"),
                    (p + "pipelines.json", api + "/pipelines?order_by=id&sort=desc&per_page=10"),
                    (p + "jobs.json", api + "/jobs?scope%5B%5D=success&scope%5B%5D=failed&per_page=100"),
                ]
            self.assertEqual(simple(self.reads(host, "detail")), want)

    def test_detail_url_encodes_the_branch(self):
        for name in ("catalog", "acquire"):
            snapfix.put_answer(self.work, DMZ, "p/%s/project.json" % name, dict(
                id=snapfix.PROJECT_IDS[DMZ][name], path_with_namespace="supply-chain/" + name, name=name,
                default_branch="release/1.0 a", visibility="private"), sensitive=True)
        got = dict(simple(self.reads(DMZ, "detail")))
        self.assertEqual(got["p/catalog/branch-head.json"],
                         "projects/1/repository/branches/release%2F1.0%20a")

    def test_activity_reads_match_table(self):
        mrs = [m["iid"] for m in snapfix.fixture("mrs.json")]
        pls = [p["id"] for p in snapfix.fixture("pipelines.json")]
        for host in (VET, DMZ):
            want = []
            for pid, name in by_id(host):
                p, api = "p/%s/" % name, "projects/%d" % pid
                for iid in mrs:
                    want += [(p + "mr-%d-notes.json" % iid, api + "/merge_requests/%d/notes?order_by="
                              "created_at&sort=asc&per_page=100" % iid),
                             (p + "mr-%d-approvals.json" % iid, api + "/merge_requests/%d/approvals" % iid)]
                for plid in pls:
                    want += [(p + "pipeline-%d-jobs.json" % plid, api + "/pipelines/%d/jobs" % plid + PER),
                             (p + "pipeline-%d-bridges.json" % plid, api + "/pipelines/%d/bridges" % plid + PER)]
                want += [(p + "log-1061.txt", api + "/jobs/1061/trace"),
                         (p + "log-1060.txt", api + "/jobs/1060/trace")]
            # The logs are one per job name, sorted by name: promote-auto (1061), then vet-drops (1060).
            self.assertEqual(simple(self.reads(host, "activity")), want)

    def test_records_and_artifacts_reads_match_table(self):
        self.assertEqual(simple(self.reads(DMZ, "records")), [
            ("p/acquire/nightly-pipeline.json", "projects/2/pipelines/301"),
            ("p/acquire/nightly-jobs.json", "projects/2/pipelines/301/jobs" + PER)])
        got = sorted(simple(self.reads(DMZ, "artifacts")))
        self.assertEqual(got, [("p/acquire/artifacts-%d.zip" % j, "projects/2/jobs/%d/artifacts" % j)
                               for j in (1233, 1234, 1235)])

    def test_flags(self):
        for host in (VET, DMZ):
            for stage in g.STAGES:
                for item in self.reads(host, stage):
                    self.assertEqual(sorted(item), ["kind", "missing_ok", "path", "save", "sensitive"])
                    ok = re.fullmatch(r"p/[^/]+/(approvals|approval-rules|job-token-groups-allowlist|"
                                      r"mr-\d+-approvals)\.json|p/[^/]+/artifacts-\d+\.zip", item["save"])
                    self.assertEqual(item["missing_ok"], bool(ok), item["save"])
        kinds = {i["save"]: i["kind"] for i in self.reads(DMZ, "activity")}
        self.assertEqual(kinds["p/acquire/log-1061.txt"], "log (text)")
        kinds = {i["save"]: i["kind"] for i in self.reads(DMZ, "artifacts")}
        self.assertEqual(set(kinds.values()), {"zip (binary)"})

    def test_sensitive_paths_marked(self):
        rx = re.compile(r"variables|access_tokens|personal_access_tokens|^groups/[^/?]+(\?|$)"
                        r"|^projects/\d+$|^runners/\d+$|pipeline_schedules/\d+$")
        seen = 0
        for host in (VET, DMZ):
            for stage in g.STAGES:
                for item in self.reads(host, stage):
                    seen += 1
                    self.assertEqual(item["sensitive"], bool(rx.search(item["path"])), item["path"])
        self.assertGreater(seen, 100)

    def test_save_paths_stay_in_folder(self):
        for host in (VET, DMZ):
            for stage in g.STAGES:
                for item in self.reads(host, stage):
                    self.assertNotIn("..", item["save"].split("/"), item["save"])
                    self.assertFalse(item["save"].startswith("/"), item["save"])
                    self.assertNotIn("\\", item["save"])

    def test_project_name_cannot_escape(self):
        meta = snapfix.load_meta(self.work)
        meta["hosts"][DMZ]["expected"] = ["catalog", "../evil"]
        snapfix.save_meta(self.work, meta)
        template = snapfix.fixture("projects.json")[0]
        self.put(DMZ, "projects.json", [dict(template, id=1, path="catalog"),
                                        dict(template, id=2, path="../evil")])
        with self.assertRaises(g.Fault):
            self.reads(DMZ, "projects")

    # --- What must stop the run ------------------------------------------------------------------

    def test_projects_must_match_expected(self):
        template = snapfix.fixture("projects.json")[0]
        have = self.reads(DMZ, "projects")
        self.assertTrue(have)
        extra = [dict(template, id=i, path=n) for n, i in snapfix.PROJECT_IDS[DMZ].items()]
        extra.append(dict(template, id=9, path="surprise"))
        self.put(DMZ, "projects.json", extra)
        with self.assertRaises(g.Fault) as cm:
            self.reads(DMZ, "projects")
        self.assertIn("surprise", str(cm.exception))
        self.put(DMZ, "projects.json", extra[:1])           # only catalog: acquire is missing
        with self.assertRaises(g.Fault) as cm:
            self.reads(DMZ, "projects")
        self.assertIn("acquire", str(cm.exception))

    def test_full_page_is_fault(self):
        self.put(VET, "runners.json", [{"id": i} for i in range(100)])
        with self.assertRaises(g.Fault) as cm:
            self.reads(VET, "base")
        self.assertIn("runners.json", str(cm.exception))
        self.put(VET, "runners.json", [{"id": i} for i in range(99)])
        self.reads(VET, "base")                             # one short of a page is fine

    def test_full_page_in_a_project_list_is_fault(self):
        self.put(VET, "p/catalog/members.json", [{"id": i} for i in range(100)])
        with self.assertRaises(g.Fault):
            self.reads(VET, "projects")

    def test_limited_lists_are_not_fault(self):
        mrs = [{"iid": i, "title": "t", "state": "merged"} for i in range(1, 31)]
        pls = [{"id": 400 + i, "status": "success"} for i in range(10)]
        jobs = [{"id": 2000 + i, "name": "job-%d" % i, "status": "success"} for i in range(100)]
        self.put(VET, "p/catalog/mrs.json", mrs)
        self.put(VET, "p/catalog/pipelines.json", pls)
        self.put(VET, "p/catalog/jobs.json", jobs)
        got = self.reads(VET, "activity")
        saves = [i["save"] for i in got if i["save"].startswith("p/catalog/")]
        self.assertEqual(len([s for s in saves if s.endswith("-notes.json")]), 30)
        self.assertEqual(len([s for s in saves if "-bridges" in s]), 10)
        self.assertEqual(len([s for s in saves if "/log-" in s]), 100)

    def test_more_than_a_limit_is_fault(self):
        self.put(VET, "p/catalog/mrs.json", [{"iid": i} for i in range(1, 32)])
        with self.assertRaises(g.Fault):
            self.reads(VET, "activity")

    def test_a_sensitive_answer_in_raw_is_fault(self):
        # A raw copy of a sensitive answer means something saved a secret to the wrong folder.
        raw = os.path.join(self.work, "tmp", "raw", VET)
        with open(os.path.join(raw, "tokens.json"), "w") as f:
            f.write("[]")
        with self.assertRaises(g.Fault):
            self.reads(VET, "base")

    def test_missing_ok_status_is_not_fault_but_others_are(self):
        self.reads(DMZ, "activity")                         # approvals saved as 404 already
        self.put(DMZ, "p/catalog/mrs.json", None, status=404)
        with self.assertRaises(g.Fault):
            self.reads(DMZ, "activity")

    def test_one_log_per_job_name(self):
        jobs = [
            {"id": 10, "name": "a", "status": "success"}, {"id": 12, "name": "a", "status": "failed"},
            {"id": 11, "name": "a", "status": "success"}, {"id": 20, "name": "b", "status": "failed"},
            {"id": 22, "name": "b", "status": "failed"}, {"id": 30, "name": "c", "status": "running"},
            {"id": 40, "name": "d e", "status": "success"},
        ]
        self.put(VET, "p/catalog/jobs.json", jobs)
        logs = [i["save"] for i in self.reads(VET, "activity") if i["save"].startswith("p/catalog/log-")]
        # The newest success for a (11, not 12 which failed), the newest failure for b, and none for c.
        self.assertEqual(logs, ["p/catalog/log-11.txt", "p/catalog/log-22.txt", "p/catalog/log-40.txt"])

    def test_records_only_for_acquire(self):
        self.assertEqual(self.reads(VET, "records"), [])
        self.assertEqual(self.reads(VET, "artifacts"), [])
        self.assertEqual(len(self.reads(DMZ, "records")), 2)

    def test_artifacts_only_for_acquire_jobs(self):
        jobs = snapfix.fixture("nightly-jobs.json")
        jobs.append(dict(jobs[0], id=1299, name="housekeeping"))
        self.put(DMZ, "p/acquire/nightly-jobs.json", jobs)
        saves = [i["save"] for i in self.reads(DMZ, "artifacts")]
        self.assertNotIn("p/acquire/artifacts-1299.zip", saves)
        self.assertEqual(len(saves), 3)

    # --- The nightly -----------------------------------------------------------------------------

    def test_nightly_failed_is_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = snapfix.make_work(tmp, nightly_status="failed")
            g.reads(work, DMZ, "records")                   # the pipeline is not known yet
            with self.assertRaises(g.Fault) as cm:
                g.reads(work, DMZ, "artifacts")
            self.assertIn("did not succeed", str(cm.exception))

    def test_nightly_stale_is_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            # The nightly ended 2026-11-30 02:04. Starting on the 2nd makes it 68 hours old.
            work = snapfix.make_work(tmp, started_at="2026-12-02T22:00:00Z")
            with self.assertRaises(g.Fault) as cm:
                g.reads(work, DMZ, "artifacts")
            self.assertIn("hours", str(cm.exception))
            meta = snapfix.load_meta(work)
            meta["limits"]["snap_records_max_age_h"] = 100
            snapfix.save_meta(work, meta)
            self.assertEqual(len(g.reads(work, DMZ, "artifacts")), 3)

    def test_nightly_age_ignores_the_clock(self):
        # The same files must give the same answer on any day, so the age uses started_at only.
        with tempfile.TemporaryDirectory() as tmp:
            work = snapfix.make_work(tmp, started_at="2026-11-30T03:00:00Z")
            self.assertEqual(len(g.reads(work, DMZ, "artifacts")), 3)

    def test_nightly_schedule_missing_is_fault(self):
        sched = [s for s in snapfix.fixture("schedules.json")]
        sched[0]["description"] = "something else"
        self.put(DMZ, "p/acquire/schedules.json", sched)
        with self.assertRaises(g.Fault) as cm:
            self.reads(DMZ, "records")
        self.assertIn("acquire (nightly)", str(cm.exception))

    def test_nightly_schedule_that_never_ran_is_fault(self):
        sid = 1
        saved = snapfix.load_answer(self.work, DMZ, "p/acquire/schedule-%d.json" % sid, sensitive=True)
        saved["last_pipeline"] = None
        self.put(DMZ, "p/acquire/schedule-%d.json" % sid, saved, sensitive=True)
        with self.assertRaises(g.Fault):
            self.reads(DMZ, "records")

    # --- The git plan, meta and stage names ------------------------------------------------------

    def test_plan_git_url_has_no_userinfo(self):
        plan = g.plan_git(self.work, DMZ)
        self.assertEqual(plan, [
            {"project": "catalog", "url": "https://10.77.0.121/supply-chain/catalog.git",
             "default_branch": "main"},
            {"project": "acquire", "url": "https://10.77.0.121/supply-chain/acquire.git",
             "default_branch": "main"}])
        for host in (VET, DMZ):
            for item in g.plan_git(self.work, host):
                self.assertNotIn("@", item["url"])
                self.assertEqual(sorted(item), ["default_branch", "project", "url"])

    def test_meta_url_with_userinfo_is_fault(self):
        meta = snapfix.load_meta(self.work)
        meta["hosts"][DMZ]["url"] = "https://oauth2:abc@10.77.0.121"
        snapfix.save_meta(self.work, meta)
        with self.assertRaises(g.Fault):
            g.plan_git(self.work, DMZ)

    def test_unknown_stage_and_host_are_fault(self):
        with self.assertRaises(g.Fault):
            self.reads(VET, "nope")
        with self.assertRaises(g.Fault):
            self.reads("other-host", "base")

    def test_missing_limits_fall_back_to_defaults(self):
        meta = snapfix.load_meta(self.work)
        del meta["limits"]
        snapfix.save_meta(self.work, meta)
        got = dict(simple(self.reads(VET, "detail")))
        self.assertIn("per_page=30", got["p/catalog/mrs.json"])

    def test_cli_reads_prints_json(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = g.main(["reads", self.work, VET, "base"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data[0]["save"], "version.json")


if __name__ == "__main__":
    unittest.main()
