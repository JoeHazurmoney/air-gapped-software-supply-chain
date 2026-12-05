"""Tests for bin/acquire_catalog.py (story P1-F1-S5).

    python3 -m unittest discover -s tests -v       # in the acquire project

They use real local git repos: a source with three commits, cloned in full into a stand-in
for the job's /tmp/catalog. The record is checked against
catalog/schema/acquisition-record.schema.json when that file and jsonschema are present.
"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import acquire_catalog as ac  # noqa: E402
import drop  # noqa: E402
import ledger  # noqa: E402

SCHEMA = os.path.join(HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None

SOURCE_URL = "https://dmz-git01.lab.example/supply-chain/catalog.git"
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com", GIT_TERMINAL_PROMPT="0")
JOB_ENV = {"CI_PIPELINE_ID": "900", "CI_JOB_ID": "901", "CI_JOB_URL": "https://dmz-git01.lab.example/j/901",
           "CI_RUNNER_DESCRIPTION": "acquire01", "CI_PIPELINE_IID": "12",
           "CI_PIPELINE_CREATED_AT": "2026-11-25T03:00:00Z"}


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, capture_output=True, check=True)
    return p.stdout.decode().strip()


def write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class CatalogCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(self.src)
        git(self.src, "init", "-q", "-b", "main")
        self.commits = []
        for n in (1, 2, 3):
            write(self.src, "catalog/entries/a.yaml", f"id: aa\nn: {n}\n")
            git(self.src, "add", "-A")
            git(self.src, "commit", "-q", "-m", f"c{n}")
            self.commits.append(git(self.src, "rev-parse", "HEAD"))
        self.clone = self.full_clone("clone")
        self.drop = os.path.join(self.tmp, "drop")
        self.records = os.path.join(self.tmp, "art", "records", "catalog")
        self.work = os.path.join(self.tmp, "work")
        self.pins = os.path.join(self.tmp, "pins.json")
        os.makedirs(self.drop)

    def full_clone(self, name, *extra):
        dest = os.path.join(self.tmp, name)
        git(self.tmp, "clone", "-q", *extra, "file://" + self.src, dest)
        return dest

    def run_job(self, commit=None, extra=(), repo=None, env=None):
        argv = ["--catalog", os.path.join(self.clone, "catalog", "entries"),
                "--catalog-commit", commit or self.commits[-1],
                "--repo", repo or self.clone, "--source-url", SOURCE_URL,
                "--records", self.records, "--work", self.work, "--drop", self.drop,
                "--pins-out", self.pins, *extra]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ac.main(argv, env if env is not None else dict(JOB_ENV))
        return rc, out.getvalue()

    def drop_files(self):
        found = []
        for base, _d, files in os.walk(self.drop):
            for f in files:
                found.append(os.path.relpath(os.path.join(base, f), self.drop).replace(os.sep, "/"))
        return sorted(found)

    def pins_out(self):
        with open(self.pins, encoding="utf-8") as f:
            return json.load(f)


class TestBundle(CatalogCase):
    def test_bundle_has_one_head(self):
        out = os.path.join(self.tmp, "b.bundle")
        ac.make_bundle(self.clone, self.commits[-1], out)
        heads = git(None, "bundle", "list-heads", out)
        self.assertEqual(heads, f"{self.commits[-1]} refs/heads/main")
        dest = os.path.join(self.tmp, "from-bundle")
        git(self.tmp, "clone", "-q", out, dest)
        self.assertEqual(git(dest, "rev-list", "--count", "refs/remotes/origin/main"), "3")
        self.assertEqual(git(dest, "rev-parse", "refs/remotes/origin/main"), self.commits[-1])

    def test_git_version(self):
        self.assertRegex(ac.git_version(), r"^[0-9]+\.[0-9]+")


class TestJob(CatalogCase):
    def test_drop_layout(self):
        rc, out = self.run_job()
        self.assertEqual(rc, 0, out)
        commit = self.commits[-1]
        self.assertEqual(self.drop_files(), [f"content/catalog/dmz-catalog-{commit[:12]}.bundle",
                                             "records/catalog/dmz-catalog.json"])
        with open(os.path.join(self.drop, "records", "catalog", "dmz-catalog.json"), encoding="utf-8") as f:
            drop_text = f.read()
        with open(os.path.join(self.records, "dmz-catalog.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), drop_text)   # the job's artifact folder holds a copy
        tree = git(self.src, "rev-parse", f"{commit}:catalog")
        self.assertEqual(self.pins_out(), {"eco": "catalog", "pins": [{"id": "dmz-catalog", "key": "catalog:" + tree}],
                                           "feeds": []})
        self.assertIn("OK dmz-catalog", out)
        # The part check passes on the drop.
        cand = os.path.join(self.tmp, "candidates.yaml")
        write(self.tmp, "candidates.yaml", "budget_gib: 25\n")
        lst = os.path.join(self.tmp, "part.json")
        rc = drop.main(["part", "--dir", self.drop, "--eco", "catalog", "--candidates", cand, "--out", lst],
                       dict(JOB_ENV))
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.work), "the scratch folder is removed")

    def test_record_valid_against_schema(self):
        if not os.path.exists(SCHEMA):
            self.skipTest("the catalog's schema is not next to this folder (the seeded acquire project)")
        if jsonschema is None:
            self.skipTest("jsonschema is not installed")
        rc, out = self.run_job(extra=["--schema", SCHEMA])
        self.assertEqual(rc, 0, out)
        commit = self.commits[-1]
        bundle = os.path.join(self.drop, "content", "catalog", f"dmz-catalog-{commit[:12]}.bundle")
        with open(os.path.join(self.drop, "records", "catalog", "dmz-catalog.json"), encoding="utf-8") as f:
            rec = json.load(f)
        with open(SCHEMA, encoding="utf-8") as f:
            self.assertEqual(list(jsonschema.Draft202012Validator(json.load(f)).iter_errors(rec)), [])
        with open(bundle, "rb") as f:
            data = f.read()
        self.assertEqual(rec["digest"], "sha256:" + hashlib.sha256(data).hexdigest())
        self.assertEqual(rec["size_bytes"], len(data))
        self.assertEqual(rec["catalog_commit"], commit)
        self.assertEqual(rec["source_url"], SOURCE_URL)
        self.assertEqual(rec["verification"]["method"], "git-bundle")
        self.assertEqual(rec["verification"]["tool"], rec["tool"])
        self.assertEqual(rec["job"]["pipeline_id"], 900)

    def test_record_has_no_credential(self):
        git(self.clone, "remote", "set-url", "origin", "https://gitlab-ci-token:SECRET@h/g/catalog.git")
        rc, out = self.run_job()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SECRET", out)
        for rel in self.drop_files():
            with open(os.path.join(self.drop, *rel.split("/")), "rb") as f:
                self.assertNotIn(b"SECRET", f.read(), rel)
        # A source URL that carries a credential is refused, and the drop stays empty.
        argv = ["--catalog", "x", "--catalog-commit", self.commits[-1], "--repo", self.clone,
                "--source-url", "https://u:p@h/g/catalog.git", "--records", self.records,
                "--work", self.work, "--drop", os.path.join(self.tmp, "drop2"), "--pins-out", self.pins]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ac.main(argv, dict(JOB_ENV))
        self.assertEqual(rc, 1)
        self.assertTrue(buf.getvalue().startswith("ERROR BAD_SOURCE_URL"), buf.getvalue())
        self.assertNotIn("u:p", buf.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "drop2")))

    def test_skip_when_tree_sent(self):
        commit = self.commits[-1]
        key = "catalog:" + git(self.src, "rev-parse", f"{commit}:catalog")
        sent = os.path.join(self.tmp, "sent.json")
        with open(sent, "w", encoding="utf-8") as f:
            json.dump({"sent": {key: "drop-20261120-5-catalog"}}, f)
        rc, out = self.run_job(extra=["--sent", sent])
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.strip(), f"SKIP dmz-catalog {key} sent in drop-20261120-5-catalog")
        self.assertEqual(self.drop_files(), [])
        self.assertEqual(self.pins_out(), {"eco": "catalog", "pins": [], "feeds": []})

    def test_ci_only_commit_keeps_the_key(self):
        before = ac.catalog_key(self.src, self.commits[-1])
        write(self.src, ".gitlab-ci.yml", "x: 1\n")
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "ci only")
        after = ac.catalog_key(self.src, git(self.src, "rev-parse", "HEAD"))
        self.assertEqual(before, after)
        self.assertRegex(before, r"^catalog:[0-9a-f]{40}$")
        # A catalog change gives a new key.
        write(self.src, "catalog/entries/a.yaml", "id: aa\nn: 9\n")
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "catalog change")
        self.assertNotEqual(before, ac.catalog_key(self.src, git(self.src, "rev-parse", "HEAD")))

    def test_shallow_clone_fails(self):
        shallow = self.full_clone("shallow", "--depth", "1")
        rc, out = self.run_job(repo=shallow)
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ERROR SHALLOW_CLONE"), out)
        self.assertEqual(self.drop_files(), [])
        self.assertEqual(self.pins_out(), {"eco": "catalog", "pins": [], "feeds": []})

    def test_commit_mismatch_fails(self):
        rc, out = self.run_job(commit=self.commits[0])
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ERROR COMMIT_MISMATCH"), out)
        self.assertEqual(self.drop_files(), [])

    def test_no_catalog_folder_fails(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        git(other, "init", "-q", "-b", "main")
        write(other, "README.md", "x\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "x")
        rc, out = self.run_job(commit=git(other, "rev-parse", "HEAD"), repo=other)
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ERROR NO_CATALOG"), out)

    def test_head_commit_when_main_differs(self):
        # HEAD is the commit, but a local main sits elsewhere: the bundle's head must still be the commit.
        git(self.clone, "checkout", "-q", "--detach", self.commits[1])
        rc, out = self.run_job(commit=self.commits[1])
        self.assertEqual(rc, 0, out)
        bundle = os.path.join(self.drop, "content", "catalog", f"dmz-catalog-{self.commits[1][:12]}.bundle")
        self.assertEqual(git(None, "bundle", "list-heads", bundle), f"{self.commits[1]} refs/heads/main")

    def test_drop_failure_removes_partials(self):
        os.makedirs(os.path.join(self.drop, "records"))
        write(self.drop, "records/catalog", "a file where a folder must be\n")
        rc, out = self.run_job()
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ERROR DROP_FAILED"), out)
        self.assertEqual([f for f in self.drop_files() if f.endswith(".bundle")], [])

    def test_relative_work_folder(self):
        # git -C <repo> bundle create resolves a relative path from the repo, so --work must be made absolute.
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            rc, out = self.run_job(extra=["--work", "relwork"])
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([f for f in self.drop_files() if f.endswith(".bundle")]), 1)

    def test_skip_leaves_main_alone(self):
        git(self.clone, "checkout", "-q", "--detach", self.commits[1])
        key = "catalog:" + git(self.src, "rev-parse", f"{self.commits[1]}:catalog")
        sent = os.path.join(self.tmp, "sent.json")
        with open(sent, "w", encoding="utf-8") as f:
            json.dump({"sent": {key: "drop-20261120-5-catalog"}}, f)
        before = git(self.clone, "rev-parse", "refs/heads/main")
        rc, out = self.run_job(commit=self.commits[1], extra=["--sent", sent])
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("SKIP "), out)
        self.assertEqual(git(self.clone, "rev-parse", "refs/heads/main"), before)

    def test_empty_folders_left_by_a_failed_move_still_mean_nothing_new(self):
        # drop.py empty goes by the part's file list, so empty content/catalog and records/catalog folders don't count.
        os.makedirs(os.path.join(self.drop, "content", "catalog"))
        os.makedirs(os.path.join(self.drop, "records", "catalog"))
        write(self.tmp, "candidates.yaml", "budget_gib: 25\n")
        lst = os.path.join(self.tmp, "part.json")
        rc = drop.main(["part", "--dir", self.drop, "--eco", "catalog",
                        "--candidates", os.path.join(self.tmp, "candidates.yaml"), "--out", lst], dict(JOB_ENV))
        self.assertEqual(rc, 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = drop.main(["empty", "--list", lst], dict(JOB_ENV))
        self.assertEqual((rc, out.getvalue().strip()), (0, "NOTHING NEW catalog"))


if __name__ == "__main__":
    unittest.main()
