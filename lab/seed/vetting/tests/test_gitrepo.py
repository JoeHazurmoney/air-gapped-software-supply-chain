"""Tests for bin/gitrepo.py, a git branch read and written as JSON files (story P1-F4-S1).

Adapted from lab/seed/intake/tests/test_ledger.py. The remote is a local bare repository,
so nothing here touches a network.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import gitrepo as gr  # noqa: E402

TOKEN = "glpat-SECRET-TOKEN-123"
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def make_remote(root, hook=None):
    """A bare repo whose `bundles` branch holds one commit with vetting/drop-20260101-1.json."""
    bare = Path(root) / "remote.git"
    git(root, "init", "--bare", "-b", "bundles", str(bare))
    git(root, "-C", str(bare), "config", "receive.advertisePushOptions", "true")
    seed = Path(root) / "seed"
    git(root, "init", "-b", "bundles", str(seed))
    (seed / "vetting").mkdir()
    (seed / "vetting" / "drop-20260101-1.json").write_text(
        json.dumps({"name": "drop-20260101-1", "verdict": "passed"}))
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "seed")
    git(seed, "push", bare.as_uri(), "bundles")
    if hook:
        h = bare / "hooks" / "pre-receive"
        h.write_text(hook, newline="\n")
        h.chmod(0o755)
    return bare.as_uri()


class GitBranchTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = self._t.name

    def repo(self, url, name="work", **kw):
        return gr.GitBranch(os.path.join(self.root, name), url, "vetting-bot", TOKEN, None,
                            "bundles", **kw)

    def test_clone_reads_json_dir(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        got = r.read_json_dir("vetting")
        self.assertEqual(list(got), ["drop-20260101-1"])
        self.assertEqual(got["drop-20260101-1"]["verdict"], "passed")

    def test_missing_dir_is_empty(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.assertEqual(r.read_json_dir("nothing-here"), {})

    def test_bad_json_raises(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        (Path(r.workdir) / "vetting" / "drop-20260101-2.json").write_text("{nope")
        with self.assertRaises(gr.GitError):
            r.read_json_dir("vetting")

    def test_write_rejects_unsafe_name(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        for rel in ("vetting/../x.json", "vetting/stray.json", "other/drop-20260101-1.json",
                    "vetting/drop-20260101-1.txt", "vetting/drop-2026-1.json",
                    "vetting/drop-20260101-1-Oci.json", "vetting/drop-20260101-1.json\n"):
            with self.assertRaises(ValueError, msg=repr(rel)):
                r.write_json(rel, {"a": 1})

    def test_write_format_and_good_names(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        p = r.write_json("vetting/drop-20260102-2.json", {"b": 1, "a": 2})
        r.write_json("vetting/drop-20260102-3-oci.json", {"a": 1})
        text = Path(p).read_bytes().decode()
        self.assertEqual(text, json.dumps({"a": 2, "b": 1}, sort_keys=True, indent=2) + "\n")
        self.assertNotIn("\r", text)
        self.assertIn("drop-20260102-3-oci", r.read_json_dir("vetting"))

    def test_failed_write_leaves_no_file(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        before = os.listdir(os.path.join(r.workdir, "vetting"))
        with mock.patch.object(gr.os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                r.write_json("vetting/drop-20260102-2.json", {"a": 1})
        self.assertEqual(os.listdir(os.path.join(r.workdir, "vetting")), before)

    def test_commit_push_lands_on_branch(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json("vetting/drop-20260102-2.json", {"verdict": "rejected"})
        r.commit_push("vet drop-20260102-2")
        other = self.repo(url, "other")
        other.clone()
        self.assertIn("drop-20260102-2", other.read_json_dir("vetting"))
        out = subprocess.run(["git", "log", "-1", "--format=%an <%ae>"], cwd=other.workdir,
                             stdout=subprocess.PIPE, text=True, env=ENV).stdout.strip()
        self.assertEqual(out, "vetting-bot <vetting-bot@vet-git01>")

    def test_refresh_reads_what_another_clone_pushed_since(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        other = self.repo(url, "other")
        other.clone()
        other.write_json("vetting/drop-20260102-2.json", {"verdict": "passed"})
        other.commit_push("vet drop-20260102-2")
        self.assertNotIn("drop-20260102-2", r.read_json_dir("vetting"))
        before = r.head()
        r.refresh()
        self.assertIn("drop-20260102-2", r.read_json_dir("vetting"))
        self.assertNotEqual(r.head(), before)
        self.assertEqual(r.head(), other.head())

    def test_refresh_failure_is_git_error_without_the_token(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        shutil.rmtree(Path(self.root) / "remote.git")
        with self.assertRaises(gr.GitError) as cm:
            r.refresh()
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_head_is_40_hex(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.assertRegex(r.head(), r"^[0-9a-f]{40}$")

    def test_token_never_in_argv_or_error(self):
        calls = []
        real = subprocess.run

        def spy(argv, **kw):
            calls.append(list(argv))
            return real(argv, **kw)
        basic = base64.b64encode(("vetting-bot:" + TOKEN).encode()).decode()
        hook = "#!/bin/sh\necho 'denied %s and %s' >&2\nexit 1\n" % (TOKEN, basic)
        r = self.repo(make_remote(self.root, hook))
        with mock.patch.object(gr.subprocess, "run", spy):
            r.clone()
            r.write_json("vetting/drop-20260102-2.json", {"verdict": "passed"})
            with self.assertRaises(gr.GitError) as cm:
                r.commit_push("x")
        for argv in calls:
            self.assertNotIn(TOKEN, " ".join(argv))
            self.assertNotIn(basic, " ".join(argv))
        push = next(a for a in calls if "push" in a)
        self.assertEqual(push[push.index("-o") + 1], "ci.skip")
        msg = str(cm.exception)
        self.assertIn("denied", msg)  # the hook ran, so the test means something
        self.assertIn("***", msg)
        self.assertNotIn(TOKEN, msg)
        self.assertNotIn(basic, msg)

    def test_header_scoped_to_the_remote(self):
        r = gr.GitBranch(os.path.join(self.root, "w"), "https://git.lab/b.git",
                         "gitlab-ci-token", TOKEN, "/ca.crt", "main")
        env = r._env()
        keys = {env["GIT_CONFIG_KEY_%d" % i]: env["GIT_CONFIG_VALUE_%d" % i]
                for i in range(int(env["GIT_CONFIG_COUNT"]))}
        self.assertEqual(set(keys), {"http.https://git.lab/b.git.extraHeader",
                                     "http.https://git.lab/b.git.sslCAInfo"})
        want = base64.b64encode(("gitlab-ci-token:" + TOKEN).encode()).decode()
        self.assertIn(want, keys["http.https://git.lab/b.git.extraHeader"])

    # Records per file (story P1-F4-S4). The path is records/sha256/<xx>/<hex>/<drop>/<path-hash>.json.
    H = "a" * 64
    A = "drop-20260101-1"
    B = "drop-20260102-2"

    def rec(self, drop, h=None, name="0123456789abcdef"):
        h = h or self.H
        return "records/sha256/%s/%s/%s/%s.json" % (h[:2], h, drop, name)

    def test_write_accepts_record_paths_and_refuses_others(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.write_json(self.rec("drop-20260102-3-oci"), {"a": 1})
        self.assertTrue((Path(r.workdir) / self.rec(self.A)).is_file())
        for rel in ("records/sha256/aa/%s/%s/../x.json" % (self.H, self.A),
                    "records/sha256/aa/%s/%s/0123456789abcdef.json" % ("A" * 64, self.A),
                    "records/sha256/AA/%s/%s/0123456789abcdef.json" % (self.H, self.A),
                    "records/sha256/aa/%s/%s/0123456789abcde.json" % (self.H, self.A),
                    "records/sha256/aa/%s/%s/0123456789ABCDEF.json" % (self.H, self.A),
                    "records/sha256/aa/%s/%s/0123456789abcdef.json" % ("a" * 15, self.A),
                    "records/sha256/aa/%s/not-a-drop/0123456789abcdef.json" % self.H,
                    "records/sha256/aa/%s/%s/0123456789abcdef.json\n" % (self.H, self.A),
                    # The old one-level layout, and a split folder of the wrong length.
                    "records/sha256/%s/%s/0123456789abcdef.json" % (self.H, self.A),
                    "records/sha256/a/%s/%s/0123456789abcdef.json" % (self.H, self.A),
                    "records/sha256/aaa/%s/%s/0123456789abcdef.json" % (self.H, self.A)):
            with self.assertRaises(ValueError, msg=repr(rel)):
                r.write_json(rel, {"a": 1})

    def test_write_refuses_a_split_folder_that_is_not_the_hash_start(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        for xx in ("bb", "00", "ab", "aa/.."):
            rel = "records/sha256/%s/%s/%s/0123456789abcdef.json" % (xx, self.H, self.A)
            with self.assertRaises(ValueError, msg=repr(rel)):
                r.write_json(rel, {"a": 1})
        self.assertFalse((Path(r.workdir) / "records").exists())

    def test_clear_records_removes_only_that_drop(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.write_json(self.rec(self.B), {"b": 1})
        r.write_json(self.rec(self.A, "b" * 64), {"c": 1})
        r.write_json(self.rec("drop-20260101-1-oci"), {"d": 1})  # a different drop with the same start
        r.commit_push("records")
        self.assertEqual(r.clear_records(self.A), 2)
        root = Path(r.workdir) / "records" / "sha256"
        self.assertTrue((root / "aa" / self.H / self.B / "0123456789abcdef.json").is_file())
        self.assertTrue((root / "aa" / self.H / "drop-20260101-1-oci" / "0123456789abcdef.json").is_file())
        self.assertFalse((root / "aa" / self.H / self.A).exists())
        self.assertFalse((root / "bb").exists())  # left empty, so removed
        self.assertEqual(r.clear_records(self.A), 0)
        self.assertEqual(r.clear_records("drop-20260103-3"), 0)

    def test_clear_records_keeps_the_records_it_is_told_to_keep(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        keep, gone = self.rec(self.A), self.rec(self.A, "b" * 64)
        r.write_json(keep, {"approval": 1})
        r.write_json(gone, {"c": 1})
        r.commit_push("records")
        self.assertEqual(r.clear_records(self.A, keep=[keep]), 1)
        self.assertEqual(self.staged(r, "--name-status"), ["D\t" + gone])
        self.assertEqual(json.loads((Path(r.workdir) / keep).read_text()), {"approval": 1})
        r.commit_push("vet again")
        files, _ = self.pushed_files(url)
        self.assertIn(keep, files)
        self.assertNotIn(gone, files)

    def test_clear_records_without_records_folder(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.assertEqual(r.clear_records(self.A), 0)

    def test_clear_records_bad_drop_raises(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        for bad in ("*", "..", "drop-20260101-1/..", "", "drop-20260101-1\n", None, "vetting"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                r.clear_records(bad)
        self.assertTrue((Path(r.workdir) / self.rec(self.A)).is_file())

    def pushed_files(self, url):
        other = self.repo(url, "check%d" % len(os.listdir(self.root)))
        other.clone()
        out = subprocess.run(["git", "ls-files"], cwd=other.workdir, stdout=subprocess.PIPE,
                             text=True, env=ENV).stdout.split()
        # The check clone is shallow, so count the commits in the bare remote.
        count = subprocess.run(["git", "--git-dir", str(Path(self.root) / "remote.git"),
                                "rev-list", "--count", "bundles"],
                               stdout=subprocess.PIPE, text=True, env=ENV).stdout.strip()
        return out, count

    def staged(self, r, *flags):
        return subprocess.run(["git", "diff", "--cached", *flags], cwd=r.workdir,
                              stdout=subprocess.PIPE, text=True, env=ENV).stdout.splitlines()

    def test_clear_records_then_commit_deletes_in_one_commit(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.write_json(self.rec(self.B), {"b": 1})
        r.commit_push("records")
        files, count = self.pushed_files(url)
        self.assertIn(self.rec(self.A), files)
        self.assertEqual(r.clear_records(self.A), 1)
        r.write_json("vetting/drop-20260101-1.json", {"verdict": "rejected"})
        r.commit_push("vet again")
        files2, count2 = self.pushed_files(url)
        self.assertNotIn(self.rec(self.A), files2)
        self.assertIn(self.rec(self.B), files2)
        self.assertEqual(int(count2), int(count) + 1)

    def test_clear_records_stages_deletions_when_the_files_are_not_checked_out(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.write_json(self.rec(self.A, "b" * 64), {"c": 1})
        r.write_json(self.rec(self.B), {"b": 1})
        r.commit_push("records")
        _, count = self.pushed_files(url)
        for h in (self.H, "b" * 64):  # drop A's records are in the index but not on disk
            shutil.rmtree(Path(r.workdir) / "records" / "sha256" / h[:2] / h / self.A)
        self.assertEqual(r.clear_records(self.A), 2)
        self.assertEqual(sorted(self.staged(r, "--name-status")),
                         sorted("D\t" + p for p in (self.rec(self.A), self.rec(self.A, "b" * 64))))
        r.write_json("vetting/drop-20260101-1.json", {"verdict": "rejected"})
        r.commit_push("vet again")
        files, count2 = self.pushed_files(url)
        self.assertEqual([f for f in files if f.startswith("records/")], [self.rec(self.B)])
        self.assertEqual(int(count2), int(count) + 1)

    def test_clear_records_in_a_sparse_checkout(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.write_json(self.rec(self.B), {"b": 1})
        r.commit_push("records")
        git(r.workdir, "sparse-checkout", "set", "vetting")  # only vetting/ is on disk
        self.assertFalse((Path(r.workdir) / "records").exists())
        self.assertEqual(r.clear_records(self.A), 1)
        self.assertEqual(self.staged(r, "--name-only"), [self.rec(self.A)])
        r.write_json("vetting/drop-20260101-1.json", {"verdict": "rejected"})
        r.commit_push("vet again")
        files, _ = self.pushed_files(url)
        self.assertNotIn(self.rec(self.A), files)
        self.assertIn(self.rec(self.B), files)

    # Report files (story P1-F4-S5): the page and each image's secrets.json.
    def src(self, text="x"):
        path = Path(self.root) / "src.bin"
        path.write_text(text)
        return str(path)

    def put_both(self, r, drop):
        r.put_report("reports/%s/index.html" % drop, self.src("<html>"))
        r.put_report("reports/%s/%s/secrets.json" % (drop, self.H), self.src("{}"))

    def test_put_report_accepts_the_two_report_paths_and_refuses_others(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.put_both(r, self.A)
        self.assertEqual((Path(r.workdir) / "reports" / self.A / "index.html").read_text(), "<html>")
        self.assertTrue((Path(r.workdir) / "reports" / self.A / self.H / "secrets.json").is_file())
        self.assertEqual([p.name for p in (Path(r.workdir) / "reports" / self.A).glob("*.tmp")], [])
        for rel in ("reports/%s/../x" % self.A, "reports/%s/other.html" % self.A,
                    "reports/%s/index.html\n" % self.A, "reports/not-a-drop/index.html",
                    "reports/%s/%s/spdx.json.gz" % (self.A, self.H), "reports/%s/%s/secrets.json" % (self.A, "A" * 64),
                    "reports/%s/%s/secrets.json" % (self.A, "a" * 63), "vetting/%s.json" % self.A,
                    "/etc/passwd", "../reports/%s/index.html" % self.A, None):
            with self.assertRaises(ValueError, msg=repr(rel)):
                r.put_report(rel, self.src())

    def test_put_report_leaves_no_partial_file_when_the_copy_fails(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        with self.assertRaises(OSError):
            r.put_report("reports/%s/index.html" % self.A, os.path.join(self.root, "missing"))
        folder = Path(r.workdir) / "reports" / self.A
        self.assertEqual(sorted(p.name for p in folder.iterdir()) if folder.exists() else [], [])

    def test_clear_reports_removes_only_that_drops_report_files(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.put_both(r, self.A)
        self.put_both(r, self.B)
        self.put_both(r, "drop-20260101-1-oci")  # another drop with the same start
        r.write_json(self.rec(self.A), {"a": 1})  # a record of the same drop is not a report
        r.commit_push("reports")
        self.assertEqual(r.clear_reports(self.A), 2)
        root = Path(r.workdir)
        self.assertFalse((root / "reports" / self.A).exists())
        self.assertTrue((root / "reports" / self.B / "index.html").is_file())
        self.assertTrue((root / "reports" / "drop-20260101-1-oci" / "index.html").is_file())
        self.assertTrue((root / self.rec(self.A)).is_file())
        self.assertEqual(r.clear_reports(self.A), 0)
        self.assertEqual(r.clear_reports("drop-20260103-3"), 0)

    def test_clear_reports_without_a_reports_folder_and_with_a_bad_drop(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        self.assertEqual(r.clear_reports(self.A), 0)
        for bad in ("*", "..", "drop-20260101-1/..", "", "drop-20260101-1\n", None, "vetting"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                r.clear_reports(bad)

    def test_clear_reports_then_commit_replaces_the_reports_in_one_commit(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        self.put_both(r, self.A)
        self.put_both(r, self.B)
        r.commit_push("reports")
        files, count = self.pushed_files(url)
        self.assertIn("reports/%s/index.html" % self.A, files)
        self.assertEqual(r.clear_reports(self.A), 2)
        r.put_report("reports/%s/index.html" % self.A, self.src("<html>new"))
        r.commit_push("vet again")
        files2, count2 = self.pushed_files(url)
        self.assertIn("reports/%s/index.html" % self.A, files2)
        self.assertNotIn("reports/%s/%s/secrets.json" % (self.A, self.H), files2)
        self.assertIn("reports/%s/%s/secrets.json" % (self.B, self.H), files2)
        self.assertEqual(int(count2), int(count) + 1)

    def test_clear_reports_in_a_sparse_checkout(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        self.put_both(r, self.A)
        r.commit_push("reports")
        git(r.workdir, "sparse-checkout", "set", "vetting")
        self.assertEqual(r.clear_reports(self.A), 2)
        self.assertEqual(sorted(self.staged(r, "--name-only")),
                         sorted(["reports/%s/index.html" % self.A, "reports/%s/%s/secrets.json" % (self.A, self.H)]))

    def test_clear_records_leaves_other_files_in_the_folder(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        note = Path(r.workdir) / "records" / "sha256" / "aa" / self.H / self.A / "note.txt"
        note.write_text("keep")
        git(r.workdir, "add", "-A")
        git(r.workdir, "commit", "-q", "-m", "note")
        self.assertEqual(r.clear_records(self.A), 1)
        self.assertEqual(note.read_text(), "keep")

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs POSIX symlinks")
    def test_clear_records_never_follows_a_symlink(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        outside = Path(self.root) / "outside"
        outside.mkdir()
        (outside / "target.json").write_text("precious")
        folder = Path(r.workdir) / "records" / "sha256" / "aa" / self.H / self.A
        folder.mkdir(parents=True)
        os.symlink(outside / "target.json", folder / "0123456789abcdef.json")  # a record that is a link
        r.write_json(self.rec(self.B), {"b": 1})
        r.write_json(self.rec(self.A, name="fedcba9876543210"), {"a": 1})
        git(r.workdir, "add", "-A")
        git(r.workdir, "commit", "-q", "-m", "records")
        self.assertEqual(r.clear_records(self.A), 2)
        self.assertEqual((outside / "target.json").read_text(), "precious")
        self.assertFalse(os.path.lexists(folder / "0123456789abcdef.json"))

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs POSIX symlinks")
    def test_clear_records_does_not_delete_through_a_linked_folder(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.commit_push("records")
        outside = Path(self.root) / "outside"
        outside.mkdir()
        (outside / "0123456789abcdef.json").write_text("precious")
        folder = Path(r.workdir) / "records" / "sha256" / "aa" / self.H / self.A
        shutil.rmtree(folder)
        os.symlink(outside, folder)  # the drop's folder is now a link to a folder outside the clone
        self.assertEqual(r.clear_records(self.A), 1)
        self.assertEqual((outside / "0123456789abcdef.json").read_text(), "precious")
        self.assertEqual(self.staged(r, "--name-only"), [self.rec(self.A)])

    def test_clear_records_surfaces_an_unlink_fault_as_a_git_error(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.commit_push("records")
        with mock.patch.object(gr.os, "unlink", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(gr.GitError) as cm:
                r.clear_records(self.A)
        self.assertIn("PermissionError", str(cm.exception))
        self.assertTrue((Path(r.workdir) / self.rec(self.A)).is_file())  # still there: the next run retries

    def test_clear_records_ignores_a_file_that_is_already_gone(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.commit_push("records")
        with mock.patch.object(gr.os, "unlink", side_effect=FileNotFoundError(2, "No such file")):
            self.assertEqual(r.clear_records(self.A), 1)

    def test_restore_after_failed_write_keeps_tracked_records(self):
        url = make_remote(self.root)
        r = self.repo(url)
        r.clone()
        r.write_json(self.rec(self.A), {"a": 1})
        r.commit_push("records")
        r.clear_records(self.A)
        with mock.patch.object(gr.os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                r.write_json(self.rec(self.B), {"b": 1})
        (Path(r.workdir) / "vetting" / "stray.txt").write_text("x")
        r.restore()
        self.assertTrue((Path(r.workdir) / self.rec(self.A)).is_file())
        self.assertFalse((Path(r.workdir) / "vetting" / "stray.txt").exists())
        r.write_json("vetting/drop-20260102-2.json", {"verdict": "passed"})
        r.commit_push("something else")
        files, _ = self.pushed_files(url)
        self.assertIn(self.rec(self.A), files)
        self.assertNotIn(self.rec(self.B), files)

    def test_restore_git_failure_is_git_error(self):
        r = self.repo(make_remote(self.root))  # never cloned: no working copy
        with self.assertRaises(gr.GitError):
            r.restore()

    def test_read_text_present_and_absent(self):
        r = self.repo(make_remote(self.root))
        r.clone()
        Path(r.workdir, ".dmz-import").write_text("a" * 40 + "\n", encoding="utf-8")
        self.assertEqual(r.read_text(".dmz-import"), "a" * 40 + "\n")
        self.assertIsNone(r.read_text("no-such-file"))
        Path(r.workdir, "bad.txt").write_bytes(b"\xff\xfe")
        with self.assertRaises(gr.GitError):
            r.read_text("bad.txt")

    def test_clone_runs_no_hook(self):
        tpl = Path(self.root, "template", "hooks")
        tpl.mkdir(parents=True)
        marker = Path(self.root, "hook-ran")
        hook = tpl / "post-checkout"
        hook.write_text("#!/bin/sh\ntouch '%s'\n" % marker, newline="\n")
        hook.chmod(0o755)
        r = self.repo(make_remote(self.root))
        with mock.patch.dict(os.environ, {"GIT_TEMPLATE_DIR": str(tpl.parent)}):
            r.clone()
        self.assertTrue(Path(r.workdir, "vetting").is_dir())
        self.assertFalse(marker.exists())

    def test_clone_timeout_is_git_error(self):
        r = self.repo(make_remote(self.root))
        boom = subprocess.TimeoutExpired("git", 5)
        with mock.patch.object(gr.subprocess, "run", side_effect=boom) as run:
            with self.assertRaises(gr.GitError) as cm:
                r.clone(timeout=5)
        self.assertIn("clone timed out", str(cm.exception))
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_clone_failure_is_git_error(self):
        r = self.repo(Path(self.root, "nope.git").as_uri())
        with self.assertRaises(gr.GitError):
            r.clone()


if __name__ == "__main__":
    unittest.main()
