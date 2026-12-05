"""Tests for known_values.py. Every secret here is made up at run time."""
import base64
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import quote

SCRIPT = Path(__file__).resolve().parent.parent / "known_values.py"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false"]


def b64(text):
    return base64.b64encode(text.encode()).decode()


class KnownValuesCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.secrets = Path(tmp.name) / "secrets"
        self.snap = Path(tmp.name) / "snap"
        self.secrets.mkdir()
        self.snap.mkdir()

    def put(self, folder, name, text):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def scan(self):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--from", str(self.secrets), str(self.snap)],
            capture_output=True, text=True)

    def assert_no_values(self, result, *values):
        """Neither stream may hold a value, its base64, or the base64 of an auth header."""
        shown = result.stdout + result.stderr
        for value in values:
            for form in (value, b64(value), b64("oauth2:" + value), b64("oauth2:glpat-" + value)):
                self.assertNotIn(form, shown)

    def lines(self, result):
        return result.stdout.splitlines()


class TestKnownValues(KnownValuesCase):
    def test_clean_exit_0(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "gitlab-api-token", token + "\n")
        self.put(self.snap, "x/a.txt", "nothing\nto see\nhere\n")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_finds_token_value(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "gitlab-api-token", token + "\n")
        self.put(self.snap, "x/a.txt", "one\ntwo\nkey: glpat-%s\nfour\n" % token)
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.lines(result), ["x/a.txt:3: known-value gitlab-api-token"])
        self.assert_no_values(result, token)

    def test_finds_base64_forms(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "gitlab-api-token", token + "\n")
        self.put(self.snap, "plain.txt", "x\nAuthorization: Basic %s\n" % b64(token))
        self.put(self.snap, "header.txt", "Authorization: Basic %s\n" % b64("oauth2:glpat-" + token))
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.lines(result), [
            "header.txt:1: known-value gitlab-api-token",
            "plain.txt:2: known-value gitlab-api-token"])
        self.assert_no_values(result, token)

    def test_finds_url_encoded_form(self):
        password = "a+%s/b=" % secrets.token_urlsafe(12)
        self.put(self.secrets, "registry-password", password + "\n")
        encoded = quote(password, safe="")
        self.assertNotEqual(encoded, password)
        self.put(self.snap, "x/url.txt", "https://u:%s@host/\n" % encoded)
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.lines(result), ["x/url.txt:1: known-value registry-password"])
        self.assert_no_values(result, password, encoded)

    def test_finds_pem_body_line(self):
        body = [base64.b64encode(os.urandom(48)).decode() for _ in range(3)]
        begin = "-----" + "BEGIN " + "FAKE TEST KEY" + "-----"
        end = "-----" + "END " + "FAKE TEST KEY" + "-----"
        self.put(self.secrets, "id_test", "\n".join([begin] + body + [end]) + "\n")
        # Armor lines alone are public text, so they are no finding.
        self.put(self.snap, "armor.txt", begin + "\n" + end + "\n")
        self.put(self.snap, "x/key.txt", "a\nb\nc\nd\n%s\n" % body[1])
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.lines(result), ["x/key.txt:5: known-value id_test"])
        self.assert_no_values(result, *body)

    def test_json_secret_keys_only(self):
        password = secrets.token_urlsafe(18)
        auth = b64("pull-user:" + password)
        doc = {"auths": {"registry.example.test": {"auth": auth, "email": "a@b.test"}}}
        self.put(self.secrets, "registry-auth.json", json.dumps(doc))

        self.put(self.snap, "host.txt", "pulling from registry.example.test\n")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stdout)

        self.put(self.snap, "auth.txt", "auth: %s\n" % auth)
        result = self.scan()
        self.assertEqual(self.lines(result), ["auth.txt:1: known-value registry-auth.json"])
        self.assert_no_values(result, auth, password)

        (self.snap / "auth.txt").unlink()
        self.put(self.snap, "pw.txt", "\n\npassword=%s\n" % password)
        result = self.scan()
        self.assertEqual(self.lines(result), ["pw.txt:3: known-value registry-auth.json"])
        self.assert_no_values(result, auth, password)

    def test_public_files_skipped(self):
        self.put(self.secrets, "labadmin-password", secrets.token_urlsafe(18) + "\n")
        public = {}
        for name in ("x.pub", "x.crt", "known_hosts_windows"):
            public[name] = "public-" + secrets.token_urlsafe(18)
            self.put(self.secrets, name, public[name] + "\n")
        self.put(self.snap, "x/pub.txt", "\n".join(public.values()) + "\n")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_short_value_exit_2(self):
        short = secrets.token_hex(5)
        self.assertEqual(len(short), 10)
        self.put(self.secrets, "short-password", short + "\n")
        self.put(self.snap, "x/a.txt", "text\n")
        result = self.scan()
        self.assertEqual(result.returncode, 2)
        self.assertIn("short-password", result.stderr)
        self.assert_no_values(result, short)

    def test_unknown_shape_exit_2(self):
        words = [secrets.token_urlsafe(9) for _ in range(3)]
        self.put(self.secrets, "odd-file", "\n".join(words) + "\n")
        self.put(self.snap, "x/a.txt", "text\n")
        result = self.scan()
        self.assertEqual(result.returncode, 2)
        self.assertIn("odd-file", result.stderr)
        self.assert_no_values(result, *words)

    def test_no_private_files_exit_2(self):
        self.put(self.secrets, "x.pub", "public\n")
        self.put(self.snap, "x/a.txt", "text\n")
        self.assertEqual(self.scan().returncode, 2)

    def test_binary_file_scanned(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "nexus-admin-password", token + "\n")
        with zipfile.ZipFile(self.snap / "x.zip", "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("inner.txt", "padding " + token + " padding")
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.lines(result)), 1)
        self.assertRegex(result.stdout, r"^x\.zip:\d+: known-value nexus-admin-password$")
        self.assert_no_values(result, token)

    def git(self, repo, *args):
        subprocess.run(["git", *GIT_ID, "-C", str(repo), *args], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_bundle_objects_scanned(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "gitlab-api-token", token + "\n")
        repo = self.snap.parent / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        self.put(repo, "note.txt", "token is %s\n" % token)
        self.git(repo, "add", "note.txt")
        self.git(repo, "commit", "-q", "-m", "first")
        self.git(repo, "rm", "-q", "note.txt")
        self.git(repo, "commit", "-q", "-m", "second")
        self.git(repo, "bundle", "create", str(self.snap / "x.bundle"), "--all")
        result = self.scan()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(len(self.lines(result)), 1)
        self.assertRegex(result.stdout, r"^x\.bundle:object [0-9a-f]{40,64}: known-value gitlab-api-token$")
        self.assert_no_values(result, token)

    def test_reads_only(self):
        token = secrets.token_urlsafe(18)
        self.put(self.secrets, "gitlab-api-token", token + "\n")
        self.put(self.snap, "x/a.txt", "glpat-%s\n" % token)
        self.put(self.snap, "x/b.txt", "clean\n")

        def state():
            seen = {}
            for folder in (self.secrets, self.snap):
                for path in sorted(folder.rglob("*")):
                    digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "dir"
                    seen[str(path)] = digest
            return seen

        before = state()
        self.assertEqual(self.scan().returncode, 1)
        self.assertEqual(state(), before)


if __name__ == "__main__":
    unittest.main()
