"""Tests for bin/ledger.py, the git-backed drop records (story P1-F3-S2).

The remote is a local bare repository, so nothing here touches a network.
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import ledger as lg  # noqa: E402

TOKEN = "glpat-SECRET-TOKEN-123"
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def make_remote(root, hook=None):
    """A bare repo whose `drops` branch holds one commit with drops/drop-20260101-1.json."""
    bare = Path(root) / "remote.git"
    git(root, "init", "--bare", "-b", "drops", str(bare))
    git(root, "-C", str(bare), "config", "receive.advertisePushOptions", "true")  # the ledger pushes -o ci.skip
    seed = Path(root) / "seed"
    git(root, "init", "-b", "drops", str(seed))
    (seed / "drops").mkdir()
    (seed / "drops" / "drop-20260101-1.json").write_text(
        json.dumps({"name": "drop-20260101-1", "status": "loaded"}))
    (seed / "strays").mkdir()
    (seed / "strays" / "junk-20260101T000000Z.json").write_text("{}")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "seed")
    git(seed, "push", bare.as_uri(), "drops")
    if hook:
        h = bare / "hooks" / "pre-receive"
        h.write_text(hook, newline="\n")
        h.chmod(0o755)
    return bare.as_uri()


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = self._t.name

    def ledger(self, url, name="work"):
        return lg.Ledger(os.path.join(self.root, name), url, TOKEN, None)

    def test_clone_and_records(self):
        led = self.ledger(make_remote(self.root))
        led.clone()
        recs = led.records()
        self.assertEqual(list(recs), ["drop-20260101-1"])
        self.assertEqual(recs["drop-20260101-1"]["status"], "loaded")

    def test_write_names(self):
        led = self.ledger(make_remote(self.root))
        led.clone()
        p = led.write({"name": "drop-20260102-2", "status": "rejected",
                       "b": 1, "a": 2})
        self.assertTrue(p.replace("\\", "/").endswith("drops/drop-20260102-2.json"))
        text = Path(p).read_text()
        self.assertEqual(text, json.dumps(json.loads(text), sort_keys=True, indent=2) + "\n")
        self.assertLess(text.index('"a"'), text.index('"b"'))
        s = led.write({"name": "junk", "status": "stray",
                       "handled_at": "2026-03-04T05:06:07Z"}, stray=True)
        self.assertTrue(s.replace("\\", "/").endswith("strays/junk-20260304T050607Z.json"))
        self.assertIn("drop-20260102-2", led.records())
        self.assertNotIn("junk", led.records())
        with self.assertRaises(ValueError):
            led.write({"name": "../evil"})

    def test_commit_push_round_trip(self):
        url = make_remote(self.root)
        led = self.ledger(url)
        led.clone()
        led.write({"name": "drop-20260102-2", "status": "loaded"})
        led.commit_push("drop-20260102-2 loaded")
        other = self.ledger(url, "other")
        other.clone()
        self.assertIn("drop-20260102-2", other.records())
        out = subprocess.run(["git", "log", "-1", "--format=%an <%ae>"], cwd=other.workdir,
                             stdout=subprocess.PIPE, text=True, env=ENV).stdout.strip()
        self.assertEqual(out, "intake-bot <intake-bot@vet-git01>")

    def test_push_failure_hides_token(self):
        basic = base64.b64encode(("intake-bot:" + TOKEN).encode()).decode()
        hook = "#!/bin/sh\necho 'denied %s and %s' >&2\nexit 1\n" % (TOKEN, basic)
        led = self.ledger(make_remote(self.root, hook))
        led.clone()
        led.write({"name": "drop-20260102-2", "status": "loaded"})
        with self.assertRaises(lg.LedgerError) as cm:
            led.commit_push("x")
        msg = str(cm.exception)
        self.assertIn("denied", msg)  # the hook ran, so the test means something
        self.assertNotIn(TOKEN, msg)
        self.assertNotIn(basic, msg)

    def test_stray_names_the_gateway_accepts(self):
        led = self.ledger(make_remote(self.root))
        led.clone()
        for name in ("-x", "_y", "a..b", "n" * 120):
            self.assertTrue(led.write({"name": name, "status": "stray"}, stray=True))
        for name in ("n" * 121, ".x", "a/b", "", "a b", "../evil"):
            with self.assertRaises(ValueError, msg=repr(name)):
                led.write({"name": name})

    def test_imports_round_trip(self):
        url = make_remote(self.root)
        led = self.ledger(url)
        led.clone()
        led.write_import({"name": "drop-20261125-90-catalog", "status": "mr-opened"})
        led.commit_push("import")
        fresh = self.ledger(url, "fresh")
        fresh.clone()
        self.assertEqual(fresh.imports()["drop-20261125-90-catalog"]["status"], "mr-opened")
        self.assertNotIn("drop-20261125-90-catalog", fresh.records())
        self.assertEqual(list(fresh.records()), ["drop-20260101-1"])

    def test_write_import_refuses_unsafe_names(self):
        led = self.ledger(make_remote(self.root))
        led.clone()
        for name in ("../evil", "a/b", ""):
            with self.assertRaises(ValueError, msg=repr(name)):
                led.write_import({"name": name})

    def test_status_returns_the_exit_code(self):
        led = self.ledger(make_remote(self.root))
        led.clone()
        self.assertEqual(led._status("rev-parse", "--verify", "-q", "HEAD", cwd=led.workdir), 0)
        self.assertNotEqual(led._status("rev-parse", "--verify", "-q", "nope", cwd=led.workdir), 0)

    def test_header_scoped_to_the_remote(self):
        led = lg.Ledger(os.path.join(self.root, "w"), "https://git.lab/b.git", TOKEN, "/ca.crt")
        env = led._env()
        self.assertEqual(env["GIT_CONFIG_COUNT"], "2")
        keys = {env["GIT_CONFIG_KEY_%d" % i]: env["GIT_CONFIG_VALUE_%d" % i] for i in range(2)}
        self.assertEqual(set(keys), {"http.https://git.lab/b.git.extraHeader",
                                     "http.https://git.lab/b.git.sslCAInfo"})
        self.assertNotIn("http.extraHeader", keys)

    def test_token_never_in_argv_and_pushes_ci_skip(self):
        calls = []
        real = subprocess.run

        def spy(argv, **kw):
            calls.append(list(argv))
            return real(argv, **kw)
        led = self.ledger(make_remote(self.root))
        with mock.patch.object(lg.subprocess, "run", spy):
            led.clone()
            led.write({"name": "drop-20260102-2", "status": "loaded"})
            led.commit_push("x")
        basic = base64.b64encode(("intake-bot:" + TOKEN).encode()).decode()
        for argv in calls:
            self.assertNotIn(TOKEN, " ".join(argv))
            self.assertNotIn(basic, " ".join(argv))
        push = next(a for a in calls if "push" in a)
        self.assertEqual(push[push.index("-o") + 1], "ci.skip")

    def test_clone_failure_is_ledger_error(self):
        led = self.ledger(Path(self.root, "nope.git").as_uri())
        with self.assertRaises(lg.LedgerError):
            led.clone()


if __name__ == "__main__":
    unittest.main()
