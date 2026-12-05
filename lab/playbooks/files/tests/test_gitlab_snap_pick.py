"""Tests for the allow-list picks in gitlab_snapshot.py (PC-F1-S1, #186). Run: run-tests.sh helpers.

Fake secrets are built at run time. No secret-like string is written in this file.
"""
import contextlib
import io
import json
import os
import secrets
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import gitlab_snapshot as g  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "gitlab_snap")

# Each plain kind, with the fixture file that holds a real, trimmed answer of it.
PLAIN = {
    "version": "version.json",
    "project list": "projects.json",
    "runner list": "runners.json",
    "schedule list": "schedules.json",
    "user": "users.json",
    "member": "group-members.json",
    "protected branch": "protected-branches.json",
    "protected tag": "protected-tags.json",
    "job token scope": "job-token-scope.json",
    "allowlist": "job-token-allowlist.json",
    "environment": "environments.json",
    "branch head": "branch-head.json",
    "mr": "mrs.json",
    "note": "mr-notes.json",
    "mr approvals": "mr-approvals.json",
    "pipeline": "pipelines.json",
    "job": "jobs.json",
}
SENSITIVE = ["token", "variable", "group", "runner", "project", "schedule"]


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def leaf_paths(obj, prefix=""):
    """Dotted paths of every key kept in a picked answer. `[]` marks a list of objects."""
    if isinstance(obj, list):
        for item in obj:
            yield from leaf_paths(item, prefix)
    elif isinstance(obj, dict):
        for key, val in obj.items():
            path = prefix + key
            yield path
            if isinstance(val, dict):
                yield from leaf_paths(val, path + ".")
            elif isinstance(val, list) and any(isinstance(x, dict) for x in val):
                yield from leaf_paths(val, path + "[].")


def allowed_paths(kind):
    """Every listed field and each step on the way to it. `a[]` and `a` both name the list `a`."""
    out = set()
    for field in g.KINDS[kind]["fields"]:
        parts = field.split(".")
        for i in range(1, len(parts) + 1):
            step = ".".join(parts[:i])
            out.add(step)
            if step.endswith("[]"):
                out.add(step[:-2])
    return out


def build_object(fields):
    """An object that has every listed field, nested as the path says."""
    obj = {}
    for field in fields:
        node = obj
        parts = field.split(".")
        for i, part in enumerate(parts):
            is_list = part.endswith("[]")
            name = part[:-2] if is_list else part
            last = i == len(parts) - 1
            if last:
                node[name] = "x"
            elif is_list:
                items = node.setdefault(name, [{}])
                node = items[0]
            else:
                node = node.setdefault(name, {})
    return obj


def plant(obj, planted):
    """Add a fresh fake value under each name a real answer holds a secret in, at every depth."""
    if isinstance(obj, dict):
        for name in ("value", "token", "runners_token"):
            obj[name] = secrets.token_urlsafe(24)
            planted.append(obj[name])
        for val in list(obj.values()):
            if isinstance(val, (dict, list)):
                plant(val, planted)
    elif isinstance(obj, list):
        for item in obj:
            plant(item, planted)


class PickTests(unittest.TestCase):
    def test_pick_keeps_only_listed_fields(self):
        for kind, name in PLAIN.items():
            with self.subTest(kind=kind):
                picked = g.pick(kind, fixture(name))
                allowed = allowed_paths(kind)
                for path in leaf_paths(picked):
                    self.assertIn(path, allowed, "%s kept %s" % (kind, path))
                if kind == "allowlist":
                    self.assertTrue(all(isinstance(x, str) for x in picked))

    def test_pick_drops_what_the_appendix_drops(self):
        users = g.pick("user", fixture("users.json"))
        self.assertTrue(users)
        for u in users:
            self.assertEqual(set(u), {"username", "name", "state", "bot", "is_admin"} & set(u))
            self.assertNotIn("email", u)
        mr = g.pick("mr", fixture("mrs.json"))[0]
        self.assertIn("author", mr)
        self.assertEqual(set(mr["author"]), {"username"})
        self.assertNotIn("reviewers", mr)
        self.assertNotIn("avatar_url", json.dumps(g.pick("member", fixture("group-members.json"))))
        head = g.pick("branch head", fixture("branch-head.json"))
        self.assertEqual(set(head), {"name", "commit"})
        self.assertEqual(set(head["commit"]), {"id"})

    def test_allowlist_is_a_sorted_list_of_paths(self):
        items = [{"path_with_namespace": "supply-chain/b"}, {"path_with_namespace": "supply-chain/a"},
                 {"full_path": "supply-chain"}]
        self.assertEqual(g.pick("allowlist", items), ["supply-chain", "supply-chain/a", "supply-chain/b"])

    def test_approvals_whole_or_ce_note(self):
        answer = {"approvals_before_merge": 0, "anything": [1, 2]}
        self.assertEqual(g.pick("approvals", answer, 200), answer)
        self.assertEqual(g.pick("approvals", None, 404),
                         {"status": 404, "note": "not available in GitLab CE"})

    def test_pick_never_keeps_values(self):
        for kind in SENSITIVE:
            for wrap in (False, True):
                with self.subTest(kind=kind, wrap=wrap):
                    obj = build_object(g.KINDS[kind]["fields"])
                    planted = []
                    plant(obj, planted)
                    self.assertTrue(planted)
                    picked = g.pick(kind, [obj] if wrap else obj)
                    text = json.dumps(picked)
                    for value in planted:
                        self.assertNotIn(value, text)
                    # The listed fields did survive, so the test is not passing on an empty result.
                    first = picked[0] if wrap else picked
                    self.assertTrue(set(first) >= {f.split(".")[0].replace("[]", "")
                                                   for f in g.KINDS[kind]["fields"]})

    def test_sensitive_kinds_match_the_reads_table(self):
        flagged = {kind for _rx, kind, sensitive in g.SAVE_KINDS if sensitive}
        self.assertEqual(flagged, set(SENSITIVE))
        for kind in SENSITIVE:
            self.assertNotIn("value", g.KINDS[kind]["fields"])

    def test_missing_field_is_absent_not_error(self):
        self.assertEqual(g.pick("mr", {"iid": 3}), {"iid": 3})
        self.assertEqual(g.pick("branch head", {"name": "main"}), {"name": "main"})
        self.assertEqual(g.pick("mr", {"iid": 3, "merged_by": None, "author": {}}),
                         {"iid": 3, "author": {}})
        self.assertEqual(g.pick("runner", {"id": 1, "projects": [{}, {"path_with_namespace": "a/b"}]}),
                         {"id": 1, "projects": [{}, {"path_with_namespace": "a/b"}]})
        # A null that GitLab sent is a value, so it stays.
        self.assertEqual(g.pick("member", {"username": "u", "expires_at": None}),
                         {"username": "u", "expires_at": None})

    def test_lists_sorted_by_kind_key(self):
        mrs = g.pick("mr", [{"iid": 2}, {"iid": 9}, {"iid": 5}])
        self.assertEqual([m["iid"] for m in mrs], [9, 5, 2])
        pipes = g.pick("pipeline", [{"id": 4}, {"id": 40}, {"id": 7}])
        self.assertEqual([p["id"] for p in pipes], [40, 7, 4])
        users = g.pick("user", [{"username": "zed"}, {"username": "amy"}])
        self.assertEqual([u["username"] for u in users], ["amy", "zed"])
        tokens = g.pick("token", [{"name": "b", "id": 1}, {"name": "a", "id": 9}, {"name": "a", "id": 3}])
        self.assertEqual([(t["name"], t["id"]) for t in tokens], [("a", 3), ("a", 9), ("b", 1)])
        variables = g.pick("variable", [{"key": "K", "environment_scope": "prod"},
                                        {"key": "K", "environment_scope": "*"},
                                        {"key": "A", "environment_scope": "z"}])
        self.assertEqual([(v["key"], v["environment_scope"]) for v in variables],
                         [("A", "z"), ("K", "*"), ("K", "prod")])
        notes = g.pick("note", [{"created_at": "2", "id": 1}, {"created_at": "1", "id": 7},
                                {"created_at": "1", "id": 2}])
        self.assertEqual([(n["created_at"], n["id"]) for n in notes], [("1", 2), ("1", 7), ("2", 1)])
        jobs = g.pick("job", [{"name": "b", "id": 1}, {"name": "a", "id": 2}, {"name": "a", "id": 1}])
        self.assertEqual([(j["name"], j["id"]) for j in jobs], [("a", 1), ("a", 2), ("b", 1)])
        # A missing key sorts last and is never compared with a value.
        envs = g.pick("environment", [{"state": "x"}, {"name": "b"}, {"name": "a"}])
        self.assertEqual([e.get("name") for e in envs], ["a", "b", None])

    def test_planning_kinds_keep_ids_and_names(self):
        project = {"id": 4, "name": "intake", "path": "intake", "path_with_namespace": "supply-chain/intake",
                   "web_url": "https://x.invalid/", "description": "dropped"}
        self.assertEqual(g.pick("project list", [project]),
                         [{"id": 4, "name": "intake", "path": "intake",
                           "path_with_namespace": "supply-chain/intake"}])
        for kind in ("runner list", "schedule list"):
            picked = g.pick(kind, [{"id": 2, "description": "d", "cron": "* * * * *", "token": "t"},
                                   {"id": 1, "description": "e"}])
            self.assertEqual(picked, [{"id": 1, "description": "e"}, {"id": 2, "description": "d"}])

    def test_schedule_keeps_last_pipeline_id_in_picked(self):
        detail = {"id": 3, "description": "acquire (nightly)", "ref": "refs/heads/main", "cron": "0 2 * * *",
                  "cron_timezone": "UTC", "active": True, "next_run_at": "2026-01-01T00:00:00Z",
                  "owner": {"username": "root", "email": "a@b.invalid"},
                  "last_pipeline": {"id": 301, "status": "success", "web_url": "u"},
                  "variables": [{"key": "K", "variable_type": "env_var", "value": secrets.token_urlsafe(24)}]}
        picked = g.pick("schedule", detail)
        self.assertEqual(picked["last_pipeline"], {"id": 301})
        self.assertEqual(picked["owner"], {"username": "root"})
        self.assertEqual(picked["variables"], [{"key": "K", "variable_type": "env_var"}])
        self.assertNotIn("next_run_at", picked)

    def test_unknown_save_is_fault(self):
        for save in ("nope.json", "p/x/secrets.json", "p/x/variables.json.bak", "../variables.json", None):
            with self.subTest(save=save):
                with self.assertRaises(g.Fault):
                    g.kind_for(save)
        with self.assertRaises(g.Fault):
            g.pick("not a kind", {})

    def test_every_save_in_the_reads_table_has_a_kind(self):
        saves = {
            "version.json": ("version", False), "projects.json": ("project list", False),
            "runners.json": ("runner list", False), "users.json": ("user", False),
            "tokens.json": ("token", True), "instance-variables.json": ("variable", True),
            "group.json": ("group", True), "group-members.json": ("member", False),
            "group-variables.json": ("variable", True), "group-access-tokens.json": ("token", True),
            "p/a/project.json": ("project", True), "p/a/protected-branches.json": ("protected branch", False),
            "p/a/protected-tags.json": ("protected tag", False), "p/a/approvals.json": ("approvals", False),
            "p/a/approval-rules.json": ("approvals", False), "p/a/variables.json": ("variable", True),
            "p/a/schedules.json": ("schedule list", False), "p/a/members.json": ("member", False),
            "p/a/access-tokens.json": ("token", True), "p/a/job-token-scope.json": ("job token scope", False),
            "p/a/job-token-allowlist.json": ("allowlist", False),
            "p/a/job-token-groups-allowlist.json": ("allowlist", False),
            "p/a/environments.json": ("environment", False), "p/a/branch-head.json": ("branch head", False),
            "p/a/schedule-12.json": ("schedule", True), "runner-7.json": ("runner", True),
            "p/a/mrs.json": ("mr", False), "p/a/pipelines.json": ("pipeline", False),
            "p/a/jobs.json": ("job", False), "p/a/mr-5-notes.json": ("note", False),
            "p/a/mr-5-approvals.json": ("mr approvals", False),
            "p/a/pipeline-9-jobs.json": ("job", False), "p/a/pipeline-9-bridges.json": ("job", False),
            "p/acquire/nightly-pipeline.json": ("pipeline", False),
            "p/acquire/nightly-jobs.json": ("job", False),
        }
        for save, (kind, sensitive) in saves.items():
            with self.subTest(save=save):
                self.assertEqual(g.kind_for(save), kind)
                self.assertEqual(g.is_sensitive(save), sensitive)
                self.assertIn(kind, g.KINDS)


class PickBatchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = self._tmp.name

    def picked(self, host, save):
        with open(os.path.join(self.work, "tmp", "picked", host, *save.split("/")), encoding="utf-8") as f:
            return f.read()

    def test_pick_batch_writes_picked_and_status(self):
        value = secrets.token_urlsafe(24)
        items = [
            {"save": "p/vetting/variables.json", "status": 200,
             "json": [{"key": "K", "variable_type": "env_var", "environment_scope": "*", "protected": True,
                       "masked": True, "value": value}]},
            {"save": "tokens.json", "status": 200, "json": [{"id": 1, "name": "t", "token": value}]},
            {"save": "p/vetting/approvals.json", "status": 404, "json": {"message": "404 Not Found"}},
            {"save": "p/vetting/job-token-groups-allowlist.json", "status": 403, "json": {"message": "no"}},
        ]
        done = g.pick_batch(self.work, "vet", items)
        self.assertEqual(done, [i["save"] for i in items])
        text = self.picked("vet", "p/vetting/variables.json")
        self.assertNotIn(value, text)
        self.assertEqual(json.loads(text)[0]["key"], "K")
        self.assertNotIn(value, self.picked("vet", "tokens.json"))
        self.assertEqual(self.picked("vet", "tokens.json.status").strip(), "200")
        self.assertEqual(json.loads(self.picked("vet", "p/vetting/approvals.json")),
                         {"status": 404, "note": "not available in GitLab CE"})
        self.assertEqual(self.picked("vet", "p/vetting/approvals.json.status").strip(), "404")
        # A refused read keeps its status and no answer.
        self.assertEqual(self.picked("vet", "p/vetting/job-token-groups-allowlist.json.status").strip(), "403")
        self.assertFalse(os.path.exists(os.path.join(
            self.work, "tmp", "picked", "vet", "p", "vetting", "job-token-groups-allowlist.json")))
        self.assertFalse(os.path.exists(os.path.join(self.work, "tmp", "raw")))
        for root, _dirs, files in os.walk(self.work):
            for name in files:
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    self.assertNotIn(value, f.read())

    def test_pick_batch_makes_folders(self):
        g.pick_batch(self.work, "dmz", [{"save": "p/x/project.json", "status": 200, "json": {"id": 1}}])
        self.assertEqual(json.loads(self.picked("dmz", "p/x/project.json")), {"id": 1})

    def test_pick_batch_refuses_bad_input(self):
        for items in ([{"save": "nope.json", "status": 200, "json": {}}],
                      [{"save": "p/../variables.json", "status": 200, "json": []}],
                      [{"save": "tokens.json", "status": "200", "json": []}],
                      [{"save": "tokens.json"}], {"save": "tokens.json"}):
            with self.subTest(items=items):
                with self.assertRaises(g.Fault):
                    g.pick_batch(self.work, "vet", items)

    def run_cli(self, argv, stdin):
        out, err = io.StringIO(), io.StringIO()
        fake = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        with mock.patch.object(sys, "stdin", fake), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = g.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_prints_only_save_names(self):
        value = secrets.token_urlsafe(24)
        body = json.dumps([{"save": "group-variables.json", "status": 200,
                            "json": [{"key": "K", "value": value}]}])
        code, out, err = self.run_cli(["pick-batch", self.work, "vet"], body)
        self.assertEqual((code, out, err), (0, "group-variables.json\n", ""))

    def test_cli_fault_is_exit_2_and_quotes_no_value(self):
        value = secrets.token_urlsafe(24)
        body = json.dumps([{"save": "tokens.json", "status": "x" + value, "json": [{"token": value}]}])
        code, out, err = self.run_cli(["pick-batch", self.work, "vet"], body)
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("FAULT "))
        self.assertNotIn(value, out + err)
        code, out, err = self.run_cli(["pick-batch", self.work, "vet"], "not json " + value)
        self.assertEqual(code, 2)
        self.assertNotIn(value, out + err)
        code, _out, err = self.run_cli(["nope"], "")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("FAULT "))


if __name__ == "__main__":
    unittest.main()
