"""Tests for bin/promo_git.py, the promotions project's branch (story P1-F5-S1, #142).

The remote is a local bare repository, so nothing here touches a network.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import promo_git  # noqa: E402
import promo_index  # noqa: E402
from gitrepo import GitError  # noqa: E402

TOKEN = "glpat-SECRET-TOKEN-123"
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@x", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
HEX = "ab" + "0" * 62
DROP = "drop-20261127-3-raw"
PH = "0123456789abcdef"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def make_remote(root):
    bare = Path(root) / "remote.git"
    git(root, "init", "--bare", "-b", "main", str(bare))
    git(root, "-C", str(bare), "config", "receive.advertisePushOptions", "true")
    seed = Path(root) / "seed"
    git(root, "init", "-b", "main", str(seed))
    (seed / "README").write_text("index")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "seed")
    git(seed, "push", bare.as_uri(), "main")
    return bare.as_uri()


class IndexBranchTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = self._t.name
        self.url = make_remote(self.root)

    def branch(self, name="work"):
        b = promo_git.IndexBranch(os.path.join(self.root, name), self.url, "promotion-bot", TOKEN, None)
        b.clone()
        return b

    def test_entry_and_refusal_round_trip_through_the_remote(self):
        b = self.branch()
        entry, refusal = promo_index.entry_path(HEX), promo_index.refusal_path(HEX, DROP, PH)
        self.assertIsNone(b.read_json(entry))
        b.write_json(entry, {"sha256": HEX})
        b.write_json(refusal, {"refused": True})
        b.commit_push("promote (#142)")
        again = self.branch("again")
        self.assertEqual(again.read_json(entry), {"sha256": HEX})
        self.assertEqual(again.read_json(refusal), {"refused": True})
        self.assertEqual(again.head(), b.head())

    def test_a_removal_record_round_trips_through_the_remote(self):
        b = self.branch()
        rel = promo_index.removal_path(HEX)
        self.assertIsNone(b.read_json(rel))
        b.write_json(rel, {"sha256": HEX, "removed": True})
        b.commit_push("purge (#239)")
        self.assertEqual(self.branch("again").read_json(rel), {"sha256": HEX, "removed": True})

    def test_only_the_three_known_shapes_are_written_or_read(self):
        b = self.branch()
        for rel in ("README", "approved/sha256/ab/%s.txt" % HEX, "approved/sha256/cd/%s.json" % HEX,
                    "approved/sha256/ab/../../x.json", "refused/sha256/ab/%s/stray.json" % HEX,
                    "refused/sha256/ab/%s/../%s.%s.json" % (HEX, DROP, PH), "vetting/%s.json" % DROP,
                    "approved/sha256/ab/%s.json\n" % HEX, None,
                    "removed/sha256/cd/%s.json" % HEX, "removed/sha256/ab/%s.txt" % HEX, "removed/sha256/ab/%s/x.json" % HEX,
                    "removed/sha256/ab/../../x.json", "removed/ab/%s.json" % HEX, "removed/sha256/ab/%s.json\n" % HEX,
                    "removed/sha256/ab/%s.json" % HEX.upper()):
            with self.assertRaises(ValueError, msg=repr(rel)):
                b.write_json(rel, {})
            with self.assertRaises(ValueError, msg=repr(rel)):
                b.read_json(rel)
        self.assertFalse((Path(b.workdir) / "vetting").exists())

    def test_bad_json_in_the_index_is_a_git_error(self):
        b = self.branch()
        rel = promo_index.entry_path(HEX)
        path = Path(b.workdir) / rel
        path.parent.mkdir(parents=True)
        path.write_text("{nope")
        with self.assertRaises(GitError):
            b.read_json(rel)

    def test_file_layout_is_sorted_json_with_a_final_newline(self):
        b = self.branch()
        rel = promo_index.entry_path(HEX)
        b.write_json(rel, {"b": 1, "a": 2})
        text = (Path(b.workdir) / rel).read_text()
        self.assertEqual(text, json.dumps({"a": 2, "b": 1}, indent=2) + "\n")
        self.assertEqual(list(Path(b.workdir, rel).parent.glob("*.tmp")), [])

    def test_the_token_is_not_in_a_push_error(self):
        b = self.branch()
        b.write_json(promo_index.entry_path(HEX), {"a": 1})
        shutil.rmtree(Path(self.root) / "remote.git")  # the push has nowhere to go
        with self.assertRaises(GitError) as cm:
            b.commit_push("promote (#142)")
        self.assertNotIn(TOKEN, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
