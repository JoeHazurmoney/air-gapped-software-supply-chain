"""Tests for bin/gitops.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The "remote" is a real bare repo in a temp folder, so nothing touches a network. The token
tests record every git call, and check that the secret is in none of the arguments.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import gitops  # noqa: E402

TOKEN = "glpat-s3cr3t-t0ken-value"
AUTHOR = "manifest-bot <manifest-bot@noreply.vet-git01>"


def raw(repo, *args, check=True):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout.strip()


class RemoteCase(unittest.TestCase):
    """A bare remote with `main` holding one file, and a Git that clones it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gitops-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        seed = os.path.join(self.tmp, "seed")
        subprocess.run(["git", "init", "-q", "-b", "main", seed], check=True)
        with open(os.path.join(seed, "a.yaml"), "w") as fh:
            fh.write("one\n")
        raw(seed, "add", "-A")
        raw(seed, "commit", "-q", "-m", "first")
        self.remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "clone", "-q", "--bare", seed, self.remote], check=True)
        self.git = gitops.Git(TOKEN, None, os.path.join(self.tmp, "work"))
        self.repo = os.path.join(self.tmp, "work", "manifests")
        self.git.clone(self.remote, self.repo, "main")

    def other_clone(self, name="other"):
        """A second clone, standing for an owner or another bot run."""
        dest = os.path.join(self.tmp, name)
        subprocess.run(["git", "clone", "-q", self.remote, dest], check=True)
        return dest

    def remote_sha(self, branch):
        return raw(self.remote, "rev-parse", "refs/heads/" + branch)

    def read_a(self):
        with open(os.path.join(self.repo, "a.yaml")) as fh:
            return fh.read()


class CloneAndBranchTests(RemoteCase):
    def test_clone_and_branch_from_main(self):
        self.assertEqual(open(os.path.join(self.repo, "a.yaml")).read(), "one\n")
        # Someone else pushes a bot branch with a stale file. The bot rebuilds it on main.
        other = self.other_clone()
        raw(other, "checkout", "-q", "-b", "manifest-bot/target-a")
        with open(os.path.join(other, "a.yaml"), "w") as fh:
            fh.write("stale\n")
        raw(other, "commit", "-q", "-a", "-m", "old bot work")
        raw(other, "push", "-q", "origin", "manifest-bot/target-a")
        raw(other, "push", "-q", "origin", "HEAD:refs/heads/elsewhere/x")
        self.assertEqual(self.git.fetch_branches(self.repo, "manifest-bot/"), ["manifest-bot/target-a"])
        self.git.checkout_from(self.repo, "main", "manifest-bot/target-a")
        self.assertEqual(raw(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "manifest-bot/target-a")
        self.assertEqual(raw(self.repo, "rev-parse", "HEAD"), raw(self.repo, "rev-parse", "origin/main"))
        self.assertEqual(open(os.path.join(self.repo, "a.yaml")).read(), "one\n")

    def test_fetch_branches_is_empty_when_there_are_none(self):
        self.assertEqual(self.git.fetch_branches(self.repo, "manifest-bot/"), [])

    def test_fetch_branches_forgets_a_branch_deleted_on_the_remote(self):
        raw(self.remote, "branch", "manifest-bot/gone", "main")
        self.assertEqual(self.git.fetch_branches(self.repo, "manifest-bot/"), ["manifest-bot/gone"])
        raw(self.remote, "branch", "-D", "manifest-bot/gone")
        self.assertEqual(self.git.fetch_branches(self.repo, "manifest-bot/"), [])

    def test_checkout_from_drops_files_left_by_an_earlier_target(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/one")
        with open(os.path.join(self.repo, "leftover.txt"), "w") as fh:
            fh.write("x")
        self.git.commit(self.repo, "msg", AUTHOR, {"Manifest-Bot": "one"})
        with open(os.path.join(self.repo, "untracked.txt"), "w") as fh:
            fh.write("x")
        self.git.checkout_from(self.repo, "main", "manifest-bot/two")
        self.assertEqual(sorted(n for n in os.listdir(self.repo) if n != ".git"), ["a.yaml"])

    def test_bad_branch_names_are_refused(self):
        for bad in ("-x", "a b", "a..b", "a;b", ""):
            with self.assertRaises(gitops.GitError, msg=bad):
                self.git.checkout_from(self.repo, "main", bad)


class CommitTests(RemoteCase):
    def test_commit_has_author_trailer_and_returns_the_sha(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/target-a")
        with open(os.path.join(self.repo, "a.yaml"), "w") as fh:
            fh.write("two\n")
        sha = self.git.commit(self.repo, "feat: lock\n\nBody line.", AUTHOR, {"Manifest-Bot": "target-a"})
        self.assertEqual(sha, raw(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(raw(self.repo, "log", "-1", "--format=%an <%ae>|%cn <%ce>"),
                         "manifest-bot <manifest-bot@noreply.vet-git01>|manifest-bot <manifest-bot@noreply.vet-git01>")
        message = raw(self.repo, "log", "-1", "--format=%B")
        self.assertTrue(message.startswith("feat: lock\n\nBody line."), message)
        self.assertTrue(message.endswith("Manifest-Bot: target-a"), message)

    def test_commit_with_no_change_is_still_made(self):
        # The pure-bot commit of a branch with owner edits can equal main.
        self.git.checkout_from(self.repo, "main", "manifest-bot/target-a")
        sha = self.git.commit(self.repo, "msg", AUTHOR, {"Manifest-Bot": "target-a"})
        self.assertNotEqual(sha, raw(self.repo, "rev-parse", "origin/main"))

    def test_a_trailer_with_a_newline_is_refused(self):
        self.git.checkout_from(self.repo, "main", "b")
        with self.assertRaises(gitops.GitError):
            self.git.commit(self.repo, "msg", AUTHOR, {"Manifest-Bot": "x\nEvil: 1"})

    def test_a_bad_author_is_refused(self):
        self.git.checkout_from(self.repo, "main", "b")
        with self.assertRaises(gitops.GitError):
            self.git.commit(self.repo, "msg", "no angle brackets", {})


class PushTests(RemoteCase):
    def make_commit(self, trailers=None, text="two\n"):
        self.git.checkout_from(self.repo, "main", "manifest-bot/target-a")
        with open(os.path.join(self.repo, "a.yaml"), "w") as fh:
            fh.write(text)
        return self.git.commit(self.repo, "msg", AUTHOR, trailers or {"Manifest-Bot": "target-a"})

    def test_push_creates_a_new_branch_when_none_is_expected(self):
        sha = self.make_commit()
        self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", None)
        self.assertEqual(self.remote_sha("manifest-bot/target-a"), sha)

    def test_push_replaces_a_branch_when_the_lease_matches(self):
        first = self.make_commit()
        self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", None)
        self.git.fetch_branches(self.repo, "manifest-bot/")
        second = self.make_commit(text="three\n")
        self.assertNotEqual(first, second)
        self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", first)
        self.assertEqual(self.remote_sha("manifest-bot/target-a"), second)

    def test_push_force_with_lease_refused_raises(self):
        first = self.make_commit()
        self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", None)
        # The owner pushes a commit after the bot's fetch.
        other = self.other_clone()
        raw(other, "checkout", "-q", "manifest-bot/target-a")
        with open(os.path.join(other, "a.yaml"), "w") as fh:
            fh.write("owner\n")
        raw(other, "commit", "-q", "-a", "-m", "owner edit")
        raw(other, "push", "-q", "origin", "manifest-bot/target-a")
        owner_tip = self.remote_sha("manifest-bot/target-a")
        self.make_commit(text="three\n")
        with self.assertRaises(gitops.PushRefused):
            self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", first)
        self.assertEqual(self.remote_sha("manifest-bot/target-a"), owner_tip)  # nothing was lost

    def test_push_refused_when_a_branch_appeared_and_none_was_expected(self):
        self.make_commit()
        other = self.other_clone()
        raw(other, "push", "-q", "origin", "HEAD:refs/heads/manifest-bot/target-a")
        with self.assertRaises(gitops.PushRefused):
            self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", None)

    def test_another_push_failure_is_a_git_error_not_a_refusal(self):
        self.make_commit()
        raw(self.repo, "remote", "set-url", "origin", os.path.join(self.tmp, "no-such-remote.git"))
        with self.assertRaises(gitops.GitError) as cm:
            self.git.push_force_with_lease(self.repo, "manifest-bot/target-a", None)
        self.assertNotIsInstance(cm.exception, gitops.PushRefused)


class ReadTests(RemoteCase):
    def commit_on_branch(self, text, trailers):
        with open(os.path.join(self.repo, "a.yaml"), "w") as fh:
            fh.write(text)
        return self.git.commit(self.repo, "msg", AUTHOR, trailers)

    def test_last_commit_with_trailer(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        mine = self.commit_on_branch("mine\n", {"Manifest-Bot": "t"})
        theirs = self.commit_on_branch("theirs\n", {"Manifest-Bot": "other-target"})
        owner = self.commit_on_branch("owner\n", {})
        edits = self.commit_on_branch("edits\n", {"Manifest-Bot-Edits": "t"})
        self.assertEqual(self.git.last_commit_with_trailer(self.repo, "HEAD", "Manifest-Bot", "t"), mine)
        self.assertEqual(self.git.last_commit_with_trailer(self.repo, "HEAD", "Manifest-Bot", "other-target"), theirs)
        self.assertEqual(self.git.last_commit_with_trailer(self.repo, "HEAD", "Manifest-Bot-Edits", "t"), edits)
        self.assertIsNone(self.git.last_commit_with_trailer(self.repo, "HEAD", "Manifest-Bot", "nobody"))
        self.assertIsNone(self.git.last_commit_with_trailer(self.repo, "origin/main", "Manifest-Bot", "t"))
        self.assertNotEqual(owner, mine)

    def test_a_trailer_look_alike_in_the_subject_is_not_a_match(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        with open(os.path.join(self.repo, "a.yaml"), "w") as fh:
            fh.write("x\n")
        self.git.commit(self.repo, "Manifest-Bot: t", AUTHOR, {})
        self.assertIsNone(self.git.last_commit_with_trailer(self.repo, "HEAD", "Manifest-Bot", "t"))

    def test_show_reads_a_file_at_a_revision(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        sha = self.commit_on_branch("two\n", {"Manifest-Bot": "t"})
        self.assertEqual(self.git.show(self.repo, sha, "a.yaml"), "two\n")
        self.assertEqual(self.git.show(self.repo, "origin/main", "a.yaml"), "one\n")

    def test_show_keeps_crlf(self):
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        with open(os.path.join(self.repo, "a.yaml"), "wb") as fh:
            fh.write(b"one\r\ntwo\r\n")
        sha = self.git.commit(self.repo, "msg", AUTHOR, {})
        self.assertEqual(self.git.show(self.repo, sha, "a.yaml"), "one\r\ntwo\r\n")

    def test_show_bytes_keeps_bytes_exactly(self):
        # `show` decodes and redacts. The lock and the manifest must come back as they were written.
        data = b"one\r\ntwo\r\n\xff\xfe " + TOKEN.encode() + b"\n"
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        with open(os.path.join(self.repo, "a.yaml"), "wb") as fh:
            fh.write(data)
        sha = self.git.commit(self.repo, "msg", AUTHOR, {})
        self.assertEqual(self.git.show_bytes(self.repo, sha, "a.yaml"), data)
        self.assertEqual(self.git.show_bytes(self.repo, "origin/main", "a.yaml"), b"one\n")

    def test_show_bytes_of_a_missing_path_is_no_such_path(self):
        with self.assertRaises(gitops.NoSuchPath):
            self.git.show_bytes(self.repo, "origin/main", "lockfiles/none.yaml")
        with self.assertRaises(gitops.GitError):
            self.git.show_bytes(self.repo, "origin/main", "-x")

    def test_show_of_a_missing_path_is_no_such_path(self):
        with self.assertRaises(gitops.NoSuchPath):
            self.git.show(self.repo, "origin/main", "lockfiles/none.yaml")
        with self.assertRaises(gitops.GitError):
            self.git.show(self.repo, "origin/no-such-branch", "a.yaml")

    def test_head_and_ancestor(self):
        main = self.git.head(self.repo, "origin/main")
        self.git.checkout_from(self.repo, "main", "manifest-bot/t")
        sha = self.commit_on_branch("two\n", {})
        self.assertEqual(self.git.head(self.repo, "HEAD"), sha)
        self.assertTrue(self.git.is_ancestor(self.repo, main, sha))
        self.assertFalse(self.git.is_ancestor(self.repo, sha, main))

    def test_files_at_a_revision(self):
        self.assertEqual(self.git.files(self.repo, "origin/main"), ["a.yaml"])


class TokenTests(RemoteCase):
    """The token reaches git only through the environment and a helper script."""

    def record(self):
        calls = []
        real = subprocess.run

        def spy(args, *a, **kw):
            calls.append((list(args), dict(kw.get("env") or {})))
            return real(args, *a, **kw)
        return calls, mock.patch.object(gitops.subprocess, "run", spy)

    def test_token_never_in_args_or_messages(self):
        calls, patch = self.record()
        with patch:
            repo2 = os.path.join(self.tmp, "work", "second")
            self.git.clone(self.remote, repo2, "main")
            self.git.fetch_branches(repo2, "manifest-bot/")
            self.git.checkout_from(repo2, "main", "manifest-bot/t")
            sha = self.git.commit(repo2, "msg", AUTHOR, {"Manifest-Bot": "t"})
            self.git.push_force_with_lease(repo2, "manifest-bot/t", None)
            self.git.show(repo2, sha, "a.yaml")
            self.git.last_commit_with_trailer(repo2, sha, "Manifest-Bot", "t")
        self.assertTrue(calls)
        for args, env in calls:
            self.assertFalse([a for a in args if TOKEN in str(a)], args)
            self.assertNotIn("://%s" % TOKEN, " ".join(map(str, args)))
        # No clone's config holds it, and no commit message does.
        for root, _, names in os.walk(os.path.join(self.tmp, "work")):
            for name in names:
                if name == "config" or name == "COMMIT_EDITMSG":
                    with open(os.path.join(root, name), errors="replace") as fh:
                        self.assertNotIn(TOKEN, fh.read(), os.path.join(root, name))
        self.assertNotIn(TOKEN, raw(repo2, "log", "--all", "--format=%B"))

    def test_error_text_has_the_token_blanked_out(self):
        # git echoes the path it could not find, so the secret lands in its stderr.
        with self.assertRaises(gitops.GitError) as cm:
            self.git.show(self.repo, "origin/main", TOKEN)
        self.assertNotIn(TOKEN, str(cm.exception))
        self.assertIsInstance(cm.exception, gitops.NoSuchPath)

    def test_user_name_is_the_one_given(self):
        job = gitops.Git(TOKEN, None, os.path.join(self.tmp, "job"), user="gitlab-ci-token")
        calls, patch = self.record()
        with patch:
            job.fetch_branches(self.repo, "manifest-bot/")
        _, env = calls[-1]
        out = subprocess.run([env["GIT_ASKPASS"], "Username for 'https://gitlab.test': "], env=env,
                             capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "gitlab-ci-token")
        for bad in ("", "a b", "x\ny", "-x", None):
            with self.assertRaises(gitops.GitError):
                gitops.Git(TOKEN, None, os.path.join(self.tmp, "bad"), user=bad)

    def test_token_goes_in_by_a_helper_script_and_the_environment(self):
        calls, patch = self.record()
        with patch:
            self.git.fetch_branches(self.repo, "manifest-bot/")
        _, env = calls[-1]
        script = env["GIT_ASKPASS"]
        self.assertTrue(os.path.isfile(script))
        self.assertTrue(os.stat(script).st_mode & stat.S_IXUSR)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        with open(script) as fh:
            self.assertNotIn(TOKEN, fh.read())  # the script holds no secret
        given = {}
        for prompt in ("Username for 'https://gitlab.test': ", "Password for 'https://manifest-bot@gitlab.test': "):
            out = subprocess.run([script, prompt], env=env, capture_output=True, text=True, check=True)
            given[prompt.split()[0]] = out.stdout.strip()
        self.assertEqual(given["Username"], "manifest-bot")
        self.assertEqual(given["Password"], TOKEN)

    def test_ca_file_goes_to_git_by_the_environment(self):
        ca = os.path.join(self.tmp, "ca.pem")
        with open(ca, "w") as fh:
            fh.write("CA\n")
        git = gitops.Git(TOKEN, ca, os.path.join(self.tmp, "work2"))
        calls = []
        real = subprocess.run
        with mock.patch.object(gitops.subprocess, "run", lambda a, *x, **k: (calls.append(dict(k["env"])), real(a, *x, **k))[1]):
            git.fetch_branches(self.repo, "manifest-bot/")
        self.assertEqual(calls[-1]["GIT_SSL_CAINFO"], ca)

    def test_git_gets_no_git_variable_from_the_parent(self):
        # Ruling AK: a pipeline variable such as GIT_SSL_NO_VERIFY or GIT_CONFIG_COUNT must not reach git.
        parent = {"GIT_SSL_NO_VERIFY": "true", "GIT_DIR": "/nowhere", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "x.y",
                  "GIT_CONFIG_VALUE_0": "z", "GIT_EXEC_PATH": "/nowhere", "GIT_PROXY_COMMAND": "/bin/false",
                  "GIT_CONFIG_GLOBAL": "/tmp/evil", "SSL_CERT_FILE": "/tmp/evil.pem", "HTTPS_PROXY": "http://evil.test",
                  "NEXUS_PASSWORD": "pw", "MANIFEST_BOT_TOKEN": "tok"}
        with mock.patch.dict(os.environ, parent):
            env = self.git._env()
            authored = self.git._env(("A", "a@b.c"))
        own = {"GIT_ASKPASS", "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL"}
        for key in set(parent) - own:
            self.assertNotIn(key, env)
        self.assertEqual({k for k in env if k.startswith("GIT_")}, own)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)  # beaten by nothing the parent sets
        self.assertEqual(env["LC_ALL"], "C")
        self.assertIn("PATH", env)
        self.assertNotEqual(env["HOME"], os.environ.get("HOME"))
        self.assertTrue(set(env) - own <= {"PATH", "HOME", "LC_ALL", "SYSTEMROOT", "TEMP", "TMP", gitops._ENV_TOKEN, gitops._ENV_USER})
        self.assertEqual({k for k in authored if k.startswith("GIT_")} - own,
                         {"GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"})

    def test_a_ca_file_adds_only_its_own_key(self):
        git = gitops.Git(TOKEN, "/etc/ca.pem", os.path.join(self.tmp, "work3"))
        self.assertEqual(git._env()["GIT_SSL_CAINFO"], "/etc/ca.pem")

    def test_no_hook_can_run(self):
        calls, patch = self.record()
        with patch:
            self.git.fetch_branches(self.repo, "manifest-bot/")
        args, _ = calls[-1]
        self.assertIn("core.hooksPath=" + os.devnull, args)


if __name__ == "__main__":
    unittest.main()
