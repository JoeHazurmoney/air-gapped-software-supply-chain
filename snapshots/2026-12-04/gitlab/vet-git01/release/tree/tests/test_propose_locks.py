"""Tests for bin/propose_locks.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The four GitLab projects are real bare git repos in a temp folder. `FakeGit` is the real `Git`
with one change: a clone URL such as https://gitlab.test/supply-chain/manifests.git is mapped to
its bare repo. GitLab's REST API, Nexus and the registry are fakes that answer from memory.
The approved index is the in-memory one of test_resolve, patched in where the run would read
the clones. No network.
"""
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import gitops  # noqa: E402
import lockfile  # noqa: E402
import nexus as nx  # noqa: E402
import propose_locks  # noqa: E402
import registry as rg  # noqa: E402
import test_resolve as tr  # noqa: E402
from gitlab_api import GitLabError  # noqa: E402

TOKEN = "glpat-s3cr3t-t0ken-value"
NEXUS_PASSWORD = "nexus-pw-xyz"
SERVER = "https://gitlab.test"
PROJECTS = {"manifests": "supply-chain/manifests", "catalog": "supply-chain/catalog",
            "promotions": "supply-chain/promotions", "bundles": "supply-chain/bundles"}
CA_NAME = "lab-ca.pem"
BOT = "manifest-bot/target-a"

MANIFEST_A = """# Target A. This comment must survive the bot's edits.
system: target-a
entries:
  - catalog: gitlab-runner-rpm
    pinned: 19.6.1   # the runner
  - catalog: ansible-community-general
    pinned: 14.0.1
"""
# Nothing in the catalog's AppStream entry is approved, so this target cannot resolve.
MANIFEST_BROKEN = """system: broken
entries:
  - catalog: almalinux-10-appstream
    channel: {arch: x86_64}
"""
MANIFEST_B = """system: target-b
entries:
  - catalog: gitlab-runner-rpm
    pinned: 19.6.1
"""


def git(repo, *args, check=True):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout.strip()


class FakeGit(gitops.Git):
    """The real Git, with clone URLs mapped to local bare repos, and a log of pushes."""

    def __init__(self, world, token, cafile, workdir):
        super().__init__(token, cafile, workdir)
        self.world = world

    def clone(self, url, dest, branch):
        super().clone(self.world.remotes[url], dest, branch)

    def push_force_with_lease(self, repo, branch, expect):
        self.world.pushes.append((branch, expect))
        if self.world.before_push:
            self.world.before_push(branch)
        return super().push_force_with_lease(repo, branch, expect)


class FakeNexus:
    def __init__(self, world):
        self.world = world

    def _check(self):
        if self.world.nexus_down:
            raise nx.NexusError("GET /service/rest/v1/search/assets: Nexus answered 503", status=503)

    def find_sha256(self, repo, sha):
        self._check()
        if sha in self.world.missing:
            return []
        out = []
        for item in self.world.items:
            if item.kind == "file" and item.sha256 == sha:
                out.append({"path": item.approved["path"]})
            if item.gpg_key and item.gpg_key["sha256"] == sha:
                out.append({"path": item.gpg_key["path"]})
        return out

    def size(self, repo, path):
        self._check()
        return next(i.size for i in self.world.items if i.kind == "file" and i.approved["path"] == path)

    def head(self, repo, path):
        self._check()
        return True


class FakeRegistry:
    def inspect_raw(self, repo, digest):
        raise rg.NotFound("no image in this fake")

    def close(self):
        pass


class FakeGitLab:
    """The REST API of one project, in memory. `world.mrs` is the shared state."""

    def __init__(self, world):
        self.world = world

    def find_open_mr(self, source_branch):
        for mr in self.world.mrs.values():
            if mr["state"] == "opened" and mr["source_branch"] == source_branch:
                return dict(mr)
        return None

    def create_mr(self, source_branch, title, description):
        if self.world.create_error:
            raise self.world.create_error
        iid = len(self.world.mrs) + 1
        self.world.mrs[iid] = {"iid": iid, "web_url": "%s/mr/%d" % (SERVER, iid), "state": "opened",
                               "source_branch": source_branch, "title": title, "description": description}
        self.world.created.append(iid)
        return {"iid": iid, "web_url": self.world.mrs[iid]["web_url"]}

    def update_mr(self, iid, title, description):
        self.world.mrs[iid].update(title=title, description=description)
        self.world.updated.append(iid)

    def note(self, iid, body):
        self.world.notes.append((iid, body))

    def close(self, iid):
        self.world.mrs[iid]["state"] = "closed"
        self.world.closed.append(iid)
        if self.world.after_close:
            self.world.after_close()

    def delete_branch(self, branch):
        if self.world.delete_error:
            raise self.world.delete_error
        self.world.deleted.append(branch)
        subprocess.run(["git", "-C", self.world.paths["manifests"], "update-ref", "-d", "refs/heads/" + branch],
                       check=True)


class World(unittest.TestCase):
    """Four remotes, the fakes, and `run()`. Each test changes what it needs."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="propose-locks-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.remotes, self.paths = {}, {}
        self.pushes, self.before_push = [], None
        self.mrs, self.created, self.updated, self.closed, self.notes = {}, [], [], [], []
        self.deleted = []
        self.after_close, self.delete_error = None, None
        self.create_error, self.nexus_down, self.missing = None, False, set()
        self.client_args = {}
        self.out = ""
        # bot.json, as the seed renders it on release main, and the CA file it names.
        self.ca = os.path.join(self.tmp, CA_NAME)
        with open(self.ca, "w", encoding="utf-8") as fh:
            fh.write("-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n")
        self.config = {"schema_version": 1, "gitlab_url": SERVER, "api_url": SERVER + "/api/v4",
                       "nexus_url": "https://nexus.test", "nexus_user": "bundle", "registry_host": "nexus.test:5003",
                       "ca_file": CA_NAME, "projects": dict(PROJECTS),
                       "bundle": {"root": "/bundles", "min_free_mb": 1836}}
        self.config_path = os.path.join(self.tmp, "bot.json")
        self.good = json.loads(json.dumps(self.config))
        self.write_config()
        # What is approved: the runner's 19.6.1 packages and the ansible file.
        self.items = (tr.rpm_items(tr.RUNNER, tr.packages(tr.RUNNER))
                      + [tr.file_item(tr.ANSIBLE, tr.ANSIBLE_FILE, sha=tr.ANSIBLE_SHA)])
        self.make_remote("manifests", "main", {"target-a.yaml": MANIFEST_A})
        catalog_files = {}
        for n in os.listdir(os.path.join(HERE, "fixtures", "catalog")):
            with open(os.path.join(HERE, "fixtures", "catalog", n), encoding="utf-8") as fh:
                catalog_files["catalog/entries/" + n] = fh.read()
        self.make_remote("catalog", "main", catalog_files)
        self.make_remote("promotions", "main", {"README.md": "index\n"})
        self.make_remote("bundles", "vetting", {"README.md": "records\n"})

    def write_config(self):
        with open(self.config_path, "w", encoding="utf-8") as fh:
            json.dump(self.config, fh)

    # ---- Remotes ----

    def make_remote(self, key, branch, files):
        seed = os.path.join(self.tmp, key + "-seed")
        subprocess.run(["git", "init", "-q", "-b", branch, seed], check=True)
        for name, text in files.items():
            path = os.path.join(seed, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "seed")
        bare = os.path.join(self.tmp, key + ".git")
        subprocess.run(["git", "clone", "-q", "--bare", seed, bare], check=True)
        self.paths[key] = bare
        self.remotes["%s/%s.git" % (SERVER, PROJECTS[key])] = bare

    def work_clone(self, key, name):
        dest = os.path.join(self.tmp, name)
        shutil.rmtree(dest, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", self.paths[key], dest], check=True)
        return dest

    def push_main(self, key, files, message="change", branch="main"):
        work = self.work_clone(key, "pm-" + key)
        for name, text in files.items():
            path = os.path.join(work, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", message)
        git(work, "push", "-q", "origin", "HEAD:refs/heads/" + branch)

    def remote_sha(self, branch, key="manifests"):
        out = subprocess.run(["git", "-C", self.paths[key], "rev-parse", "--verify", "-q", "refs/heads/" + branch],
                             capture_output=True, text=True)
        return out.stdout.strip() or None

    def remote_file(self, branch, path):
        # Not git(): its strip() would eat the file's final newline, and the lock hashes the exact text.
        cmd = ["git", "-C", self.paths["manifests"], "show", "%s:%s" % (branch, path)]
        return subprocess.run(cmd, check=True, capture_output=True).stdout.decode("utf-8")

    def remote_lock(self, branch=BOT, target="target-a"):
        return lockfile.load(self.remote_file(branch, "lockfiles/%s.resolved.yaml" % target))

    def merge_branch(self, branch=BOT):
        """What a person does with the MR: squash it into main."""
        work = self.work_clone("manifests", "merger")
        git(work, "fetch", "-q", "origin", branch)
        git(work, "merge", "-q", "--squash", "FETCH_HEAD")
        git(work, "commit", "-q", "-m", "merged " + branch)
        git(work, "push", "-q", "origin", "HEAD:refs/heads/main")
        for mr in self.mrs.values():
            if mr["source_branch"] == branch and mr["state"] == "opened":
                mr["state"] = "merged"

    def owner_edit(self, fn, branch=BOT, path="target-a.yaml"):
        """The owner commits a change to the bot's branch and pushes it."""
        work = self.work_clone("manifests", "owner")
        git(work, "checkout", "-q", "-B", branch, "origin/" + branch)
        full = os.path.join(work, path)
        with open(full, encoding="utf-8", newline="") as fh:
            text = fh.read()
        with open(full, "w", encoding="utf-8", newline="") as fh:
            fh.write(fn(text))
        git(work, "commit", "-q", "-a", "-m", "owner edit")
        git(work, "push", "-q", "origin", "HEAD:refs/heads/" + branch)

    def add_manifest(self, name, text):
        self.push_main("manifests", {name + ".yaml": text}, "add " + name)

    # ---- The runner's 19.7.0 ----

    def approve_runner_19_7(self):
        """The catalog carries 19.7.0 of the runner, and all of it is approved."""
        entry = tr.runner_with_19_7()
        self.push_main("catalog", {"catalog/entries/gitlab-runner-rpm.yaml": yaml.safe_dump(entry, sort_keys=False)},
                       "carry 19.7.0")
        self.items = self.items + tr.rpm_items(
            tr.RUNNER, ["gitlab-runner-19.7.0-1.x86_64", "gitlab-runner-helper-images-19.7.0-1.noarch"])

    # ---- Running the bot ----

    @property
    def index(self):
        return tr.index_of(*self.items)

    def env(self, **extra):
        # What the job gives the bot: the two secrets, and GitLab's own variables for the job.
        env = {"MANIFEST_BOT_TOKEN": TOKEN, "NEXUS_PASSWORD": NEXUS_PASSWORD,
               "CI_SERVER_URL": SERVER, "CI_API_V4_URL": SERVER + "/api/v4"}
        env.update(extra)
        return env

    def factories(self):
        def make_git(token, cafile, workdir):
            self.client_args["git"] = (token, cafile)
            return FakeGit(self, token, cafile, workdir)

        def make_gitlab(api_url, project, token, cafile):
            self.client_args["gitlab"] = (api_url, project, token, cafile)
            return FakeGitLab(self)

        def make_nexus(url, user, password, cafile):
            self.client_args["nexus"] = (url, user, password, cafile)
            return FakeNexus(self)

        def make_registry(host, user, password, cafile):
            self.client_args["registry"] = (host, user, password, cafile)
            return FakeRegistry()
        return make_git, make_gitlab, make_nexus, make_registry

    def run_bot(self, **extra):
        out = io.StringIO()
        clock = lambda: datetime.datetime(2026, 11, 29, 6, 10, tzinfo=datetime.timezone.utc)  # noqa: E731
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(propose_locks.approved_index, "load", lambda root, commit, records: self.index):
            rc = propose_locks.run(self.env(**extra), *self.factories(), clock, config_path=self.config_path)
        self.out = out.getvalue()
        return rc

    def only_mr(self):
        self.assertEqual(len(self.mrs), 1, self.mrs)
        return next(iter(self.mrs.values()))


class FirstRunTests(World):
    def test_first_run_opens_mr_with_lock(self):
        main_before = self.remote_sha("main")
        self.assertEqual(self.run_bot(), 0, self.out)
        mr = self.only_mr()
        self.assertEqual((mr["source_branch"], mr["state"]), (BOT, "opened"))
        self.assertTrue(mr["title"].startswith("target-a: lock update"), mr["title"])
        self.assertIn("target-a", mr["description"])
        lock = self.remote_lock()
        self.assertEqual(lock["system"], "target-a")
        self.assertEqual([e["catalog"] for e in lock["entries"]], [tr.RUNNER, tr.ANSIBLE])
        self.assertEqual(lock["entries"][0]["pinned"], "19.6.1")
        # The manifest is unchanged, comment and all, and the lock is for exactly those bytes.
        manifest = self.remote_file(BOT, "target-a.yaml")
        self.assertEqual(manifest, MANIFEST_A)
        self.assertEqual(lock["manifest_sha256"], lockfile.manifest_sha256(manifest.encode()))
        self.assertEqual(lock["approved_index_commit"], "7" * 40)
        # One commit on main, by the bot, with its trailer. main was not touched.
        self.assertEqual(git(self.paths["manifests"], "rev-parse", BOT + "~1"), main_before)
        self.assertEqual(self.remote_sha("main"), main_before)
        self.assertEqual(git(self.paths["manifests"], "log", "-1", "--format=%an <%ae>", BOT),
                         "manifest-bot <manifest-bot@noreply.vet-git01>")
        self.assertIn("Manifest-Bot: target-a", git(self.paths["manifests"], "log", "-1", "--format=%B", BOT))
        self.assertEqual(self.pushes, [(BOT, None)])
        self.assertIn("target-a", self.out)

    def test_the_lock_the_bot_pushes_passes_check_lock(self):
        # The bot must not propose what the manifests pipeline would turn red.
        import check_lock
        self.assertEqual(self.run_bot(), 0, self.out)
        manifest = self.remote_file(BOT, "target-a.yaml")
        found = check_lock.check(manifest.encode(), self.remote_file(BOT, "lockfiles/target-a.resolved.yaml"),
                                 tr.CATALOG, self.index, None, "mr")
        self.assertEqual(found, [])

    def test_a_target_that_checks_red_is_not_pushed(self):
        # check_lock finds a fault in the lock the bot built, so the bot proposes nothing.
        with mock.patch.object(propose_locks.check_lock, "check", lambda *a, **k: [
                propose_locks.check_lock.Finding("NOT_APPROVED", tr.ANSIBLE, "made-up fault")]):
            self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("NOT_APPROVED", self.out)
        self.assertIsNone(self.remote_sha(BOT))
        self.assertEqual(self.mrs, {})


class LaterRunTests(World):
    def test_second_run_updates_same_mr(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        iid = self.only_mr()["iid"]
        first_tip = self.remote_sha(BOT)
        self.approve_runner_19_7()
        self.assertEqual(self.run_bot(), 0, self.out)
        mr = self.only_mr()
        self.assertEqual((mr["iid"], self.created, self.updated), (iid, [iid], [iid]))
        self.assertIn("19.7.0", mr["title"])
        self.assertNotEqual(self.remote_sha(BOT), first_tip)
        self.assertEqual(self.pushes, [(BOT, None), (BOT, first_tip)])
        manifest = self.remote_file(BOT, "target-a.yaml")
        self.assertIn("pinned: 19.7.0   # the runner", manifest)  # the comment stays
        self.assertIn("# Target A. This comment must survive", manifest)
        self.assertEqual(self.remote_lock()["entries"][0]["pinned"], "19.7.0")
        # Rebuilt on main: the old commit is gone from the branch.
        self.assertEqual(git(self.paths["manifests"], "rev-list", "--count", "main..%s" % BOT), "1")

    def test_nothing_changed_closes_mr(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        iid = self.only_mr()["iid"]
        self.merge_branch()
        self.mrs[iid]["state"] = "opened"  # the person has not clicked merge in GitLab yet
        pushes = list(self.pushes)
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.closed, [iid])
        self.assertEqual([n for n in self.notes if n[0] == iid][0][0], iid)
        self.assertEqual(self.pushes, pushes)  # nothing pushed
        self.assertEqual((self.created, self.updated), ([iid], []))

    def test_closing_the_mr_deletes_its_branch(self):
        # Ruling AL: a closed MR must not leave a branch behind, or an old owner edit could come back.
        self.assertEqual(self.run_bot(), 0, self.out)
        self.merge_branch()
        self.mrs[self.only_mr()["iid"]]["state"] = "opened"
        self.assertIsNotNone(self.remote_sha(BOT))
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.deleted, [BOT])
        self.assertIsNone(self.remote_sha(BOT))

    def merged_mr_left_open(self):
        """A merged branch whose MR is still open: the next run has nothing to change and closes it."""
        self.assertEqual(self.run_bot(), 0, self.out)
        self.merge_branch()
        iid = self.only_mr()["iid"]
        self.mrs[iid]["state"] = "opened"
        return iid

    def test_a_branch_that_moved_after_the_read_is_not_deleted(self):
        # N3: the owner pushes between the bot's read and its delete. The delete has a lease.
        iid = self.merged_mr_left_open()
        seen = []

        def owner_pushes():
            self.after_close = None
            self.owner_edit(lambda t: t.replace("14.0.1", "14.0.1  # owner note"))
            seen.append(self.remote_sha(BOT))
        self.after_close = owner_pushes
        before = self.remote_sha(BOT)
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.closed, [iid])
        self.assertEqual(self.deleted, [])
        self.assertNotEqual(seen[0], before)
        self.assertEqual(self.remote_sha(BOT), seen[0])   # their commit is still there
        self.assertIn("kept %s" % BOT, self.out)
        self.assertIn("moved", self.out)

    def test_a_branch_that_did_not_move_is_still_deleted(self):
        self.merged_mr_left_open()
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.deleted, [BOT])
        self.assertNotIn("kept", self.out)

    def test_a_failed_delete_says_the_mr_closed_and_the_branch_stayed(self):
        # N5: the close is done and the delete fails. The log must say so, then report the fault as before.
        iid = self.merged_mr_left_open()
        self.delete_error = GitLabError("DELETE /projects/x/repository/branches/b: GitLab answered 403")
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertEqual(self.closed, [iid])
        self.assertIsNotNone(self.remote_sha(BOT))
        self.assertIn("ERROR target-a MR !%d is closed but the branch %s stayed" % (iid, BOT), self.out)
        self.assertIn("FAILED GitLabError", self.out)
        self.assertIn("answered 403", self.out)

    def test_a_run_that_closes_nothing_deletes_nothing(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.deleted, [])
        self.assertIsNotNone(self.remote_sha(BOT))

    def test_no_op_run_pushes_nothing(self):
        # D3: the same inputs a second time change nothing at all.
        self.assertEqual(self.run_bot(), 0, self.out)
        tip, pushes = self.remote_sha(BOT), list(self.pushes)
        before = {k: dict(v) for k, v in self.mrs.items()}
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.remote_sha(BOT), tip)
        self.assertEqual(self.pushes, pushes)
        self.assertEqual((self.created, self.updated, self.closed, self.notes), ([1], [], [], []))
        self.assertEqual(self.mrs, before)

    def test_no_mr_is_opened_for_a_branch_that_main_already_holds(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        self.merge_branch()
        self.mrs.clear()
        self.created.clear()
        pushes = list(self.pushes)
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual((self.created, self.updated, self.closed, self.pushes), ([], [], [], pushes))

    def test_header_only_change_opens_no_mr(self):
        # A catalog merge that touches no entry of the manifest moves catalog_commit only.
        self.assertEqual(self.run_bot(), 0, self.out)
        self.merge_branch()
        self.mrs.clear()
        self.created.clear()
        pushes = list(self.pushes)
        self.push_main("catalog", {"catalog/entries/unrelated.yaml": "# a comment\n"}, "unrelated")
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual((self.created, self.pushes), ([], pushes))
        self.assertEqual(self.mrs, {})

    def test_branch_is_rebuilt_when_main_moves(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        first_tip = self.remote_sha(BOT)
        self.push_main("manifests", {"NOTES.md": "x\n"}, "someone else merged")
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotEqual(self.remote_sha(BOT), first_tip)
        self.assertEqual(git(self.paths["manifests"], "rev-parse", BOT + "~1"), self.remote_sha("main"))

    def test_a_branch_with_no_bot_commit_is_not_overwritten(self):
        # Somebody made manifest-bot/target-a by hand. The bot will not force over their work.
        work = self.work_clone("manifests", "hand")
        git(work, "checkout", "-q", "-b", BOT)
        with open(os.path.join(work, "x.txt"), "w") as fh:
            fh.write("hand\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "by hand")
        git(work, "push", "-q", "origin", BOT)
        tip = self.remote_sha(BOT)
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertEqual(self.remote_sha(BOT), tip)
        self.assertEqual((self.pushes, self.mrs), ([], {}))


class OwnerEditTests(World):
    def setUp(self):
        super().setUp()
        self.approve_runner_19_7()
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertIn("pinned: 19.7.0", self.remote_file(BOT, "target-a.yaml"))

    def revert_pin(self):
        self.owner_edit(lambda t: t.replace("pinned: 19.7.0", "pinned: 19.6.1"))

    def test_owner_edit_is_kept(self):
        iid = self.only_mr()["iid"]
        self.revert_pin()
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertIn("pinned: 19.6.1", self.remote_file(BOT, "target-a.yaml"))
        entry = self.remote_lock()["entries"][0]
        self.assertEqual(entry["pinned"], "19.6.1")  # and the lock caught up
        self.assertEqual(self.remote_lock()["manifest_sha256"],
                         lockfile.manifest_sha256(self.remote_file(BOT, "target-a.yaml").encode()))
        self.assertEqual(self.only_mr()["iid"], iid)

    def test_owner_edit_is_still_kept_on_the_run_after_that(self):
        # The bot's own commit now holds the owner's version, so the edit must not be forgotten.
        self.revert_pin()
        self.assertEqual(self.run_bot(), 0, self.out)
        tip, pushes = self.remote_sha(BOT), list(self.pushes)
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual((self.remote_sha(BOT), self.pushes), (tip, pushes))  # and a no-op
        self.push_main("manifests", {"NOTES.md": "x\n"}, "main moves")
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertIn("pinned: 19.6.1", self.remote_file(BOT, "target-a.yaml"))
        self.assertEqual(self.remote_lock()["entries"][0]["pinned"], "19.6.1")

    def test_owner_removed_entry_stays_removed(self):
        self.owner_edit(lambda t: re.sub(r"  - catalog: ansible-community-general\r?\n    pinned: 14.0.1\r?\n", "", t))
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotIn("ansible", self.remote_file(BOT, "target-a.yaml"))
        self.assertEqual([e["catalog"] for e in self.remote_lock()["entries"]], [tr.RUNNER])
        self.assertIn("pinned: 19.7.0", self.remote_file(BOT, "target-a.yaml"))  # the bot's own move stays


class ClosedMrTests(World):
    """Ruling AL (final review I2): an owner's edit counts only while its MR is open."""

    def first_lock_merged(self):
        """main holds target A's lock for runner 19.6.1, and the bot's first MR is merged."""
        self.assertEqual(self.run_bot(), 0, self.out)
        self.merge_branch()
        self.mrs.clear()
        self.created.clear()

    def runner_move_mr(self):
        """19.7.0 is approved, so the bot opens an MR that moves the pin from 19.6.1."""
        self.approve_runner_19_7()
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertIn("pinned: 19.7.0", self.remote_file(BOT, "target-a.yaml"))
        return self.only_mr()["iid"]

    def revert_pin(self):
        self.owner_edit(lambda t: t.replace("pinned: 19.7.0", "pinned: 19.6.1"))

    def owner_bumps_main_to_19_7(self):
        """The owner's own MR moves the pin on main (the lock is left for the bot's next MR)."""
        self.push_main("manifests", {"target-a.yaml": MANIFEST_A.replace("19.6.1", "19.7.0")}, "owner bumps the runner")

    def test_a_reverted_move_is_not_replayed_after_the_bot_closes_its_mr(self):
        self.first_lock_merged()
        iid = self.runner_move_mr()
        self.revert_pin()
        self.assertEqual(self.run_bot(), 0, self.out)  # the owner's revert leaves nothing to change
        self.assertEqual(self.closed, [iid])
        self.assertIsNone(self.remote_sha(BOT))
        self.owner_bumps_main_to_19_7()
        self.assertEqual(self.run_bot(), 0, self.out)
        manifest = self.remote_file(BOT, "target-a.yaml")
        self.assertIn("pinned: 19.7.0", manifest)
        self.assertNotIn("19.6.1", manifest)  # no downgrade
        self.assertEqual(self.remote_lock()["entries"][0]["pinned"], "19.7.0")
        opened = [mr for mr in self.mrs.values() if mr["state"] == "opened"]
        self.assertEqual(len(opened), 1)
        self.assertNotIn("owner's edits", opened[0]["description"])

    def test_an_edit_on_a_branch_with_no_open_mr_is_dropped(self):
        # The MR was closed by hand and its branch stayed. The old edit must not come back.
        self.first_lock_merged()
        iid = self.runner_move_mr()
        self.revert_pin()
        self.mrs[iid]["state"] = "closed"
        self.owner_bumps_main_to_19_7()
        tip = self.remote_sha(BOT)
        self.assertEqual(self.run_bot(), 0, self.out)
        manifest = self.remote_file(BOT, "target-a.yaml")
        self.assertIn("pinned: 19.7.0", manifest)
        self.assertNotIn("19.6.1", manifest)
        self.assertEqual(self.pushes[-1], (BOT, tip))  # the lease still guards the push
        self.assertEqual(git(self.paths["manifests"], "rev-list", "--count", "main..%s" % BOT), "1")
        self.assertEqual(sorted(mr["state"] for mr in self.mrs.values()), ["closed", "opened"])

    def test_a_dead_edit_does_not_wedge_the_target(self):
        # An old edit to a version the catalog never carried would fail NOT_RESOLVED on every run.
        self.first_lock_merged()
        iid = self.runner_move_mr()
        self.owner_edit(lambda t: t.replace("pinned: 19.7.0", "pinned: 19.5.0"))
        self.mrs[iid]["state"] = "closed"
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotIn("19.5.0", self.remote_file(BOT, "target-a.yaml"))

    def test_the_edit_is_still_kept_while_its_mr_is_open(self):
        self.first_lock_merged()
        self.runner_move_mr()
        self.owner_edit(lambda t: re.sub(r"  - catalog: ansible-community-general\r?\n    pinned: 14.0.1\r?\n", "", t))
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotIn("ansible", self.remote_file(BOT, "target-a.yaml"))


class FailureTests(World):
    def test_one_target_fails_others_run(self):
        self.add_manifest("broken", MANIFEST_BROKEN)  # sorts before target-a
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("NO_APPROVED_CONTENT", self.out)
        self.assertIsNone(self.remote_sha("manifest-bot/broken"))
        self.assertIsNotNone(self.remote_sha(BOT))
        self.assertEqual([mr["source_branch"] for mr in self.mrs.values()], [BOT])

    def test_store_mismatch_pushes_nothing(self):
        self.missing = {tr.ANSIBLE_SHA}
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("STORE_MISMATCH", self.out)
        self.assertEqual((self.pushes, self.mrs), ([], {}))
        self.assertIsNone(self.remote_sha(BOT))

    def test_a_nexus_fault_fails_the_target_and_pushes_nothing(self):
        self.nexus_down = True
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertEqual((self.pushes, self.mrs), ([], {}))
        self.assertIsNone(self.remote_sha(BOT))

    def test_force_with_lease_refusal_is_reported(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        iid = self.only_mr()["iid"]
        self.approve_runner_19_7()

        def owner_pushes_first(branch):
            self.before_push = None
            self.owner_edit(lambda t: t.replace("14.0.1", "14.0.1  # owner note"))
        self.before_push = owner_pushes_first
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("PUSH_REFUSED", self.out)
        owner_tip = self.remote_sha(BOT)
        self.assertIn("owner note", self.remote_file(BOT, "target-a.yaml"))  # nothing of theirs was lost
        self.assertEqual(self.updated, [])  # the MR was not touched
        # The next run picks the owner's commit up and goes on.
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotEqual(self.remote_sha(BOT), owner_tip)
        self.assertEqual(self.updated, [iid])

    def test_a_gitlab_fault_fails_the_target(self):
        self.create_error = GitLabError("POST /projects/x/merge_requests: GitLab answered 500")
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("GitLab answered 500", self.out)

    def test_a_missing_variable_is_a_config_error(self):
        env = self.env()
        del env["MANIFEST_BOT_TOKEN"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = propose_locks.run(env, *self.factories(), lambda: datetime.datetime.now(datetime.timezone.utc),
                                   config_path=self.config_path)
        self.assertEqual(rc, 1)
        self.assertIn("BAD_CONFIG", out.getvalue())
        self.assertIn("MANIFEST_BOT_TOKEN", out.getvalue())
        self.assertEqual(self.client_args, {})

    def test_the_nexus_password_is_needed_too(self):
        env = self.env()
        del env["NEXUS_PASSWORD"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = propose_locks.run(env, *self.factories(), lambda: datetime.datetime.now(datetime.timezone.utc),
                                   config_path=self.config_path)
        self.assertEqual(rc, 1)
        self.assertIn("NEXUS_PASSWORD", out.getvalue())
        self.assertEqual(self.client_args, {})


class SelectionTests(World):
    def setUp(self):
        super().setUp()
        self.add_manifest("target-b", MANIFEST_B)

    def test_every_target_runs_by_default(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(sorted(mr["source_branch"] for mr in self.mrs.values()),
                         [BOT, "manifest-bot/target-b"])

    def test_only_named_target_with_variable(self):
        self.assertEqual(self.run_bot(MANIFEST_BOT_TARGET="target-b"), 0, self.out)
        self.assertEqual([mr["source_branch"] for mr in self.mrs.values()], ["manifest-bot/target-b"])
        self.assertIsNone(self.remote_sha(BOT))

    def test_a_named_target_that_does_not_exist_fails(self):
        self.assertEqual(self.run_bot(MANIFEST_BOT_TARGET="no-such"), 1, self.out)
        self.assertIn("no-such", self.out)
        self.assertEqual(self.mrs, {})

    def test_a_bad_target_name_fails(self):
        self.assertEqual(self.run_bot(MANIFEST_BOT_TARGET="../x"), 1, self.out)
        self.assertEqual(self.mrs, {})

    def test_a_blank_variable_means_every_target(self):
        self.assertEqual(self.run_bot(MANIFEST_BOT_TARGET=""), 0, self.out)
        self.assertEqual(len(self.mrs), 2)


class BotConfigTests(World):
    """Ruling AK (final review I1): the endpoints come from bot.json on release main.

    A pipeline variable outranks a project variable, so anyone who can start a release pipeline
    could point the bot's secrets at a host of their own. The job's variables set none of it now.
    """

    HOSTILE = {"NEXUS_URL": "https://evil.test", "NEXUS_USER": "root", "REGISTRY_HOST": "evil.test:5003",
               "LAB_CA": "/tmp/evil-ca.pem", "MANIFESTS_PROJECT": "evil/manifests", "CATALOG_PROJECT": "evil/catalog",
               "PROMOTIONS_PROJECT": "evil/promotions", "BUNDLES_PROJECT": "evil/bundles",
               "GIT_SSL_NO_VERIFY": "true", "SSL_CERT_FILE": "/tmp/evil-ca.pem", "HTTPS_PROXY": "http://evil.test:3128"}

    def test_variables_cannot_change_where_a_client_goes(self):
        self.assertEqual(self.run_bot(**self.HOSTILE), 0, self.out)
        self.assertEqual(self.client_args["git"], (TOKEN, self.ca))
        self.assertEqual(self.client_args["nexus"], ("https://nexus.test", "bundle", NEXUS_PASSWORD, self.ca))
        self.assertEqual(self.client_args["registry"], ("nexus.test:5003", "bundle", NEXUS_PASSWORD, self.ca))
        self.assertEqual(self.client_args["gitlab"], (SERVER + "/api/v4", PROJECTS["manifests"], TOKEN, self.ca))
        self.assertNotIn("evil", self.out)

    def test_git_gets_no_git_variable_from_the_parent(self):
        calls = []
        real = gitops.subprocess.run

        def spy(argv, **kw):
            calls.append(kw.get("env"))
            return real(argv, **kw)
        parent = {"GIT_SSL_NO_VERIFY": "true", "GIT_DIR": "/nowhere", "GIT_CONFIG_COUNT": "1",
                  "GIT_CONFIG_KEY_0": "http.sslVerify", "GIT_CONFIG_VALUE_0": "false", "GIT_EXEC_PATH": "/nowhere",
                  "SSL_CERT_FILE": "/tmp/evil-ca.pem"}
        with mock.patch.dict(os.environ, parent), mock.patch.object(gitops.subprocess, "run", spy):
            self.assertEqual(self.run_bot(), 0, self.out)
        self.assertTrue(calls)
        for env in calls:
            for key in parent:
                self.assertNotIn(key, env)

    def test_a_different_server_url_stops_the_run_before_any_call(self):
        for name in ("CI_SERVER_URL", "CI_API_V4_URL"):
            with self.subTest(name):
                self.client_args.clear()
                self.assertEqual(self.run_bot(**{name: "https://evil.test/x"}), 1, self.out)
                self.assertIn("BAD_CONFIG", self.out)
                self.assertIn(name, self.out)
                self.assertNotIn("evil.test", self.out)
                self.assertEqual((self.client_args, self.pushes, self.mrs), ({}, [], {}))

    def test_gitlabs_own_values_with_a_trailing_slash_are_the_same(self):
        self.assertEqual(self.run_bot(CI_SERVER_URL=SERVER + "/", CI_API_V4_URL=SERVER + "/api/v4/"), 0, self.out)

    def test_a_job_with_no_gitlab_variables_still_runs(self):
        env = self.env()
        del env["CI_SERVER_URL"], env["CI_API_V4_URL"]
        out = io.StringIO()
        clock = lambda: datetime.datetime(2026, 11, 29, tzinfo=datetime.timezone.utc)  # noqa: E731
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(propose_locks.approved_index, "load", lambda root, commit, records: self.index):
            rc = propose_locks.run(env, *self.factories(), clock, config_path=self.config_path)
        self.assertEqual(rc, 0, out.getvalue())

    def test_the_target_and_the_promotion_url_still_come_from_the_job(self):
        self.add_manifest("target-b", MANIFEST_B)
        url = SERVER + "/supply-chain/vetting/-/pipelines/12"
        self.assertEqual(self.run_bot(MANIFEST_BOT_TARGET="target-b", PROMOTION_PIPELINE_URL=url), 0, self.out)
        self.assertEqual([mr["source_branch"] for mr in self.mrs.values()], ["manifest-bot/target-b"])
        self.assertIn(url, self.only_mr()["description"])

    def bad(self, change, expect):
        self.config = json.loads(json.dumps(self.good))
        change(self.config)
        self.write_config()
        self.client_args.clear()
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertIn("BAD_CONFIG", self.out)
        self.assertIn(expect, self.out)
        self.assertEqual((self.client_args, self.pushes, self.mrs), ({}, [], {}))

    def test_a_bad_config_is_a_clear_error_and_no_call_is_made(self):
        cases = {
            "a missing key": (lambda c: c.pop("nexus_url"), "nexus_url"),
            "a missing project": (lambda c: c["projects"].pop("bundles"), "bundles"),
            "an unknown key": (lambda c: c.update(nexus_ulr="https://x"), "nexus_ulr"),
            "an http address": (lambda c: c.update(gitlab_url="http://gitlab.test"), "gitlab_url"),
            "a bad api address": (lambda c: c.update(api_url="gitlab.test/api/v4"), "api_url"),
            "a bad registry host": (lambda c: c.update(registry_host="https://nexus.test:5003"), "registry_host"),
            "a bad project path": (lambda c: c["projects"].update(catalog="../x"), "catalog"),
            "a blank user": (lambda c: c.update(nexus_user=" "), "nexus_user"),
            "a wrong schema": (lambda c: c.update(schema_version=2), "schema_version"),
            "a missing CA file": (lambda c: c.update(ca_file="no-such.pem"), "ca_file"),
            "no CA at all": (lambda c: c.pop("ca_file"), "ca_file"),
            "projects that are not a mapping": (lambda c: c.update(projects=["a"]), "projects"),
        }
        for label, (change, expect) in cases.items():
            with self.subTest(label):
                self.bad(change, expect)

    def test_bundle_block_read(self):
        """P1-F6-S2: the build job's folder and its memory floor come from bot.json, not from variables."""
        cfg = propose_locks.load_config(self.config_path)
        self.assertEqual(cfg["bundle"], {"root": "/bundles", "min_free_mb": 1836})

    def test_bundle_block_wrong_is_refused(self):
        cases = {
            "a relative root": (lambda c: c["bundle"].update(root="bundles"), "bundle.root"),
            "a blank root": (lambda c: c["bundle"].update(root=" "), "bundle.root"),
            "a root that is not text": (lambda c: c["bundle"].update(root=7), "bundle.root"),
            "a root with ..": (lambda c: c["bundle"].update(root="/bundles/../etc"), "bundle.root"),
            "min_free_mb 0": (lambda c: c["bundle"].update(min_free_mb=0), "bundle.min_free_mb"),
            "min_free_mb negative": (lambda c: c["bundle"].update(min_free_mb=-5), "bundle.min_free_mb"),
            "min_free_mb as text": (lambda c: c["bundle"].update(min_free_mb="1836"), "bundle.min_free_mb"),
            "min_free_mb a fraction": (lambda c: c["bundle"].update(min_free_mb=1836.5), "bundle.min_free_mb"),
            "min_free_mb true": (lambda c: c["bundle"].update(min_free_mb=True), "bundle.min_free_mb"),
            "an extra key": (lambda c: c["bundle"].update(extra=1), "extra"),
            "a missing root": (lambda c: c["bundle"].pop("root"), "bundle.root"),
            "a missing min_free_mb": (lambda c: c["bundle"].pop("min_free_mb"), "bundle.min_free_mb"),
            "a missing block": (lambda c: c.pop("bundle"), "bundle"),
            "a block that is not an object": (lambda c: c.update(bundle=["/bundles"]), "bundle"),
        }
        for label, (change, expect) in cases.items():
            with self.subTest(label):
                self.bad(change, expect)

    def test_a_file_that_is_not_json_or_not_there_is_a_clear_error(self):
        def put(text):
            with open(self.config_path, "w", encoding="utf-8") as fh:
                fh.write(text)
        for label, write in (("not json", lambda: put("{")), ("a list", lambda: put("[]")),
                             ("missing", lambda: os.unlink(self.config_path))):
            with self.subTest(label):
                write()
                self.client_args.clear()
                self.assertEqual(self.run_bot(), 1, self.out)
                self.assertIn("BAD_CONFIG", self.out)
                self.assertIn("bot.json", self.out)
                self.assertEqual(self.client_args, {})

    def test_the_default_config_is_the_file_beside_bin(self):
        self.assertEqual(os.path.basename(propose_locks.CONFIG_FILE), "bot.json")
        self.assertEqual(os.path.dirname(propose_locks.CONFIG_FILE),
                         os.path.dirname(os.path.dirname(os.path.abspath(propose_locks.__file__))))


class SecretsAndSettingsTests(World):
    def test_token_never_logged(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        for secret in (TOKEN, NEXUS_PASSWORD):
            self.assertNotIn(secret, self.out)
            self.assertNotIn(secret, self.only_mr()["description"])
            self.assertNotIn(secret, self.only_mr()["title"])
        # Not in the commit, and not in any clone's config either.
        self.assertNotIn(TOKEN, git(self.paths["manifests"], "log", "--all", "--format=%B"))

    def test_token_never_logged_when_a_client_error_carries_it(self):
        self.create_error = GitLabError("POST failed with header PRIVATE-TOKEN: %s and password %s"
                                        % (TOKEN, NEXUS_PASSWORD))
        self.assertEqual(self.run_bot(), 1, self.out)
        self.assertNotIn(TOKEN, self.out)
        self.assertNotIn(NEXUS_PASSWORD, self.out)
        self.assertIn("***", self.out)

    def test_ca_file_passed_to_clients(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertEqual(self.client_args["git"], (TOKEN, self.ca))
        self.assertEqual(self.client_args["nexus"], ("https://nexus.test", "bundle", NEXUS_PASSWORD, self.ca))
        self.assertEqual(self.client_args["registry"], ("nexus.test:5003", "bundle", NEXUS_PASSWORD, self.ca))
        self.assertEqual(self.client_args["gitlab"],
                         (SERVER + "/api/v4", PROJECTS["manifests"], TOKEN, self.ca))

    def test_untrusted_promotion_url_is_ignored(self):
        evil = "https://evil.test/supply-chain/vetting/-/pipelines/9"
        self.assertEqual(self.run_bot(PROMOTION_PIPELINE_URL=evil), 0, self.out)
        self.assertNotIn("evil.test", self.only_mr()["description"])
        self.assertIn("PROMOTION_PIPELINE_URL", self.out)
        self.assertIn("ignored", self.out)
        self.assertNotIn(evil, self.out)  # an attacker's text is not echoed into the log either

    def test_other_untrusted_promotion_urls_are_ignored(self):
        for url in (SERVER + "/supply-chain/vetting/-/pipelines/9?x=1", SERVER + ".evil.test/supply-chain/vetting/-/pipelines/9",
                    SERVER + "/other/project/-/pipelines/9", SERVER + "/supply-chain/vetting/-/pipelines/abc"):
            self.mrs.clear()
            git(self.paths["manifests"], "update-ref", "-d", "refs/heads/" + BOT, check=False)
            self.assertEqual(self.run_bot(PROMOTION_PIPELINE_URL=url), 0, self.out)
            self.assertNotIn("pipelines/9", self.only_mr()["description"], url)
            self.assertIn("ignored", self.out, url)

    def test_a_trusted_promotion_url_is_linked(self):
        url = SERVER + "/supply-chain/vetting/-/pipelines/12"
        self.assertEqual(self.run_bot(PROMOTION_PIPELINE_URL=url), 0, self.out)
        self.assertIn(url, self.only_mr()["description"])
        self.assertNotIn("ignored", self.out)

    def test_no_promotion_url_is_fine(self):
        self.assertEqual(self.run_bot(), 0, self.out)
        self.assertNotIn("PROMOTION_PIPELINE_URL", self.out)


if __name__ == "__main__":
    unittest.main()
