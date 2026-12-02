"""Tests for bin/store_check.py and the copied read-only clients (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The HTTP layer is a fake: `connect` hands the Nexus client an object that answers from a
function, so no socket opens. `skopeo` is a fake `run`. Nothing touches a network.
"""
import contextlib
import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import nexus as nx  # noqa: E402
import registry as rg  # noqa: E402
import store_check  # noqa: E402

PASSWORD = "s3cr3t-bundle-pw"
SEARCH = "/service/rest/v1/search/assets?"
SHA = "a1" * 32
SHA2 = "b2" * 32
GPG = "c3" * 32
MANIFEST = b'{"schemaVersion": 2, "layers": []}'
DIGEST = "sha256:" + hashlib.sha256(MANIFEST).hexdigest()
FILE_PATH = "sha256/%s/runner.rpm" % SHA
META_PATH = "sha256/%s/repomd.xml" % SHA2
GPG_PATH = "sha256/%s/key.gpg" % GPG
SET_JSON = "ocp/ab12cd34ef56/set.json"


class _Resp:
    def __init__(self, status, body, headers):
        self.status, self._body, self._headers, self.length = status, body, headers, None

    def read(self, n=None):
        data, self._body = (self._body, b"") if n is None else (self._body[:n], self._body[n:])
        return data

    def getheader(self, name):
        return self._headers.get(name)


class _Conn:
    def __init__(self, fake):
        self.fake, self.method, self.target, self.headers = fake, None, None, {}

    def putrequest(self, method, target, skip_accept_encoding=False):
        self.method, self.target = method, target

    def putheader(self, name, value):
        self.headers[name] = value

    def endheaders(self):
        self.fake.requests.append((self.method, self.target, dict(self.headers)))

    def getresponse(self):
        status, body, headers = self.fake.answer(self.method, self.target)
        if self.method == "HEAD":
            headers = dict(headers, **{"Content-Length": str(len(body))})
            body = b""
        return _Resp(status, body, headers)

    def close(self):
        pass


class FakeNexus:
    """Answers from `answer(method, target) -> (status, body, headers)`. Records each request."""

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def connect(self, host, port):
        return _Conn(self)

    def client(self, password=PASSWORD):
        return nx.Nexus("https://10.77.0.131", "bundle", password, None, connect=self.connect)


def asset(path, sha, id_="1"):
    return {"id": id_, "path": path, "checksum": {"sha256": sha}}


def page(items, token=None):
    return 200, json.dumps({"items": items, "continuationToken": token}).encode(), {}


def store_answer(files, sizes, extra=None):
    """A fake Nexus. `files` maps sha -> [paths]; `sizes` maps path -> bytes; `extra` is a set of HEAD-able paths."""
    def answer(method, target):
        if target.startswith(SEARCH):
            q = urllib.parse.parse_qs(target[len(SEARCH):])
            return page([asset("/" + p, q["sha256"][0], str(i)) for i, p in enumerate(files.get(q["sha256"][0], []))])
        path = target[len("/repository/approved-raw/"):]
        if method == "HEAD" and path in sizes:
            return 200, b"x" * sizes[path], {}
        if method == "HEAD" and path in (extra or ()):
            return 200, b"", {}
        return 404, b"", {}
    return answer


def fake_run(out=MANIFEST, rc=0, err=b""):
    calls, envs = [], []

    def run(argv, capture_output=False, timeout=None, env=None):
        calls.append(argv)
        envs.append(env)
        return subprocess.CompletedProcess(argv, rc, out, err)
    run.calls = calls
    run.envs = envs
    return run


def make_lock():
    return {"schema_version": 1, "system": "target-a", "entries": [
        {"catalog": "runner-rpm", "ecosystem": "rpm", "mode": "pinned", "pinned": "19.6.1",
         "files": [{"name": "runner.rpm", "version": "19.6.1", "sha256": SHA, "size": 11,
                    "store": {"repo": "approved-raw", "path": FILE_PATH}}],
         "metadata": [{"type": "repomd", "name": "repomd.xml", "sha256": SHA2, "size": 5,
                       "store": {"repo": "approved-raw", "path": META_PATH}}],
         "gpg_key": {"sha256": GPG, "store": {"repo": "approved-raw", "path": GPG_PATH}}},
        {"catalog": "runner-image", "ecosystem": "oci", "mode": "pinned", "pinned": "v19.6.1",
         "images": [{"ref": "runner-image", "version": "v19.6.1", "platform": "linux/amd64",
                     "digest": DIGEST, "size": 30,
                     "store": {"repo": "approved-docker", "name": "runner-image", "tag": DIGEST[7:23]}}]},
        {"catalog": "ocp-set", "ecosystem": "ocp", "mode": "pinned", "pinned": "1",
         "ocp": {"set_json": {"repo": "approved-raw", "path": SET_JSON},
                 "archives": [{"sha256": "d4" * 32, "size": 9, "drop": "d", "record": "r"}]}},
    ]}


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.files = {SHA: [FILE_PATH], SHA2: [META_PATH], GPG: [GPG_PATH]}
        self.sizes = {FILE_PATH: 11, META_PATH: 5, GPG_PATH: 3}
        self.run = fake_run()
        self.lock = make_lock()

    def check(self, lock=None, run=None):
        fake = FakeNexus(store_answer(self.files, self.sizes, {SET_JSON}))
        reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=run or self.run)
        self.addCleanup(reg.close)
        self.fake = fake
        return store_check.verify(lock or self.lock, fake.client(), reg)

    def texts(self, found):
        return [str(f) for f in found]


class VerifyTests(StoreCase):
    def test_file_found_with_hash_passes(self):
        self.assertEqual(self.check(), [])
        self.assertTrue(self.run.calls)  # the image was read too

    def test_path_differs_fails(self):
        self.files[SHA] = ["sha256/%s/other-name.rpm" % SHA]
        found = self.check()
        self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "runner-rpm")])
        self.assertIn("other-name.rpm", found[0].message)

    def test_hash_missing_fails(self):
        self.files[SHA] = []
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertIn("no asset has sha256", found[0].message)

    def test_size_differs_fails(self):
        self.sizes[FILE_PATH] = 12
        found = self.check()
        self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "runner-rpm")])
        self.assertIn("12 bytes", found[0].message)

    def test_metadata_and_gpg_key_are_checked(self):
        self.sizes[META_PATH] = 6
        self.files[GPG] = []
        found = self.check()
        self.assertEqual(len(found), 2)
        self.assertTrue(any("metadata file repomd.xml" in f.message for f in found))
        self.assertTrue(any("gpg key" in f.message for f in found))

    def test_wrong_repository_fails_without_asking_nexus(self):
        self.lock["entries"][0]["files"][0]["store"]["repo"] = "quarantine-raw"
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertFalse(any(SHA in t for _, t, _ in self.fake.requests))

    def test_image_digest_differs_fails(self):
        found = self.check(run=fake_run(out=b'{"schemaVersion": 2, "layers": [1]}'))
        self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "runner-image")])
        self.assertIn(DIGEST, found[0].message)

    def test_image_is_read_by_digest_from_the_named_store_entry(self):
        self.check()
        argv = self.run.calls[0]
        self.assertEqual(argv[:3], ["skopeo", "inspect", "--raw"])
        self.assertIn("docker://10.77.0.10:5000/runner-image@" + DIGEST, argv)

    def test_image_tag_must_follow_the_layout(self):
        self.lock["entries"][1]["images"][0]["store"]["tag"] = "0" * 16
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertIn("tag", found[0].message)

    def test_image_in_the_wrong_repository_fails_without_skopeo(self):
        self.lock["entries"][1]["images"][0]["store"]["repo"] = "quarantine-docker"
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertEqual(self.run.calls, [])

    def test_ocp_set_json_must_be_stored(self):
        self.assertEqual(self.check(), [])
        self.assertIn(("HEAD", "/repository/approved-raw/" + SET_JSON), [(m, t) for m, t, _ in self.fake.requests])
        self.lock["entries"][2]["ocp"]["set_json"]["path"] = "ocp/gone/set.json"
        found = self.check()
        self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "ocp-set")])

    def test_ocp_archive_with_a_store_is_checked_like_a_file(self):
        row = self.lock["entries"][2]["ocp"]["archives"][0]
        row["store"] = {"repo": "approved-raw", "path": "sha256/%s/a.tar" % row["sha256"]}
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertIn("ocp archive", found[0].message)

    def test_a_nexus_fault_raises_and_is_not_a_finding(self):
        fake = FakeNexus(lambda m, t: (503, b"", {}))
        reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=self.run)
        self.addCleanup(reg.close)
        with self.assertRaises(nx.NexusError):
            store_check.verify(self.lock, fake.client(), reg)

    def test_a_skopeo_fault_raises_and_is_not_a_finding(self):
        for err in (b"received unexpected HTTP status: 503 Service Unavailable", b"unauthorized: denied"):
            with self.assertRaises(nx.NexusError) as cm:
                self.check(run=fake_run(rc=1, err=err))
            self.assertNotIsInstance(cm.exception, rg.NotFound)

    def test_a_skopeo_timeout_raises(self):
        def run(argv, capture_output=False, timeout=None, env=None):
            raise subprocess.TimeoutExpired(argv, timeout)
        with self.assertRaises(nx.NexusError) as cm:
            self.check(run=run)
        self.assertNotIsInstance(cm.exception, rg.NotFound)

    def test_a_missing_image_is_a_finding(self):
        for err in (b"Error: reading manifest sha256:x in 10.77.0.10:5000/runner-image: manifest unknown",
                    b"name unknown: repository name not known to registry",
                    # The live text (job 716) has no "name unknown" code.
                    b'time="2026-11-29T14:04:41Z" level=fatal msg="Error listing repository tags: '
                    b'fetching tags list: repository name not known to registry"'):
            found = self.check(run=fake_run(rc=1, err=err))
            self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "runner-image")])
            self.assertIn("not in approved-docker", found[0].message)

    def test_a_file_row_with_no_size_is_a_finding(self):
        for bad in (None, "11", True, -1):
            lock = make_lock()
            row = lock["entries"][0]["files"][0]
            if bad is None:
                del row["size"]
            else:
                row["size"] = bad
            found = self.check(lock)
            self.assertEqual([(f.code, f.entry) for f in found], [("STORE_MISMATCH", "runner-rpm")], bad)
            self.assertIn("no usable size", found[0].message)

    def test_a_metadata_row_with_no_size_is_a_finding(self):
        del self.lock["entries"][0]["metadata"][0]["size"]
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])
        self.assertIn("metadata file repomd.xml", found[0].message)

    def test_a_malformed_row_is_a_finding(self):
        del self.lock["entries"][0]["files"][0]["store"]
        found = self.check()
        self.assertEqual([f.code for f in found], ["STORE_MISMATCH"])

    def test_one_hash_is_asked_about_once(self):
        self.lock["entries"][0]["files"].append(copy.deepcopy(self.lock["entries"][0]["files"][0]))
        self.check()
        searches = [t for _, t, _ in self.fake.requests if t.startswith(SEARCH) and SHA in t]
        self.assertEqual(len(searches), 1)

    def test_password_never_in_messages(self):
        self.files[SHA] = ["wrong/path"]
        self.sizes[META_PATH] = 6
        found = self.check(run=fake_run(out=b"{}"))
        self.assertGreaterEqual(len(found), 3)
        out, err = io.StringIO(), io.StringIO()
        errors = []
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for status in (401, 500):
                fake = FakeNexus(lambda m, t, s=status: (s, b"", {}))
                reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None,
                                  run=fake_run(rc=1, err=("denied for %s" % PASSWORD).encode()))
                self.addCleanup(reg.close)
                try:
                    store_check.verify(make_lock(), fake.client(), reg)
                except nx.NexusError as exc:
                    errors.append(str(exc))
                try:
                    reg.inspect_raw("runner-image", DIGEST)
                except nx.NexusError as exc:
                    errors.append(str(exc))
        self.assertEqual(len(errors), 4)
        for text in self.texts(found) + errors + [out.getvalue(), err.getvalue()]:
            self.assertNotIn(PASSWORD, text)
        for _, target, headers in self.fake.requests:
            self.assertNotIn(PASSWORD, target)


class NexusCopyTests(unittest.TestCase):
    def test_search_follows_continuation_token(self):
        def answer(method, target):
            if "continuationToken=" not in target:
                return page([asset("/a", SHA, "1")], "tok/1=")
            return page([asset("/b", SHA, "2")])
        fake = FakeNexus(answer)
        got = fake.client().find_sha256("approved-raw", SHA)
        self.assertEqual([a["path"] for a in got], ["a", "b"])
        first, second = (t for _, t, _ in fake.requests)
        self.assertEqual(first, SEARCH + "repository=approved-raw&sha256=" + SHA)
        self.assertEqual(second, first + "&continuationToken=tok%2F1%3D")

    def test_leading_slash_is_dropped(self):
        fake = FakeNexus(lambda m, t: page([asset("/pkg/a.bin", SHA, "1"), asset("pkg/b.bin", SHA, "2")]))
        got = fake.client().find_sha256("approved-raw", SHA)
        self.assertEqual([a["path"] for a in got], ["pkg/a.bin", "pkg/b.bin"])
        self.assertEqual(got[0]["id"], "1")

    def test_search_with_an_unreadable_answer_is_a_nexus_error(self):
        fake = FakeNexus(lambda m, t: (200, b"not json", {}))
        with self.assertRaises(nx.NexusError):
            fake.client().find_sha256("approved-raw", SHA)

    def test_the_client_has_no_write_calls(self):
        for name in ("put", "delete", "delete_asset", "find_by_sha256"):
            self.assertFalse(hasattr(nx.Nexus, name), name)

    def test_the_client_sends_basic_auth_but_never_in_the_target(self):
        fake = FakeNexus(lambda m, t: page([]))
        fake.client().find_sha256("approved-raw", SHA)
        _, target, headers = fake.requests[0]
        self.assertTrue(headers["Authorization"].startswith("Basic "))
        self.assertNotIn(PASSWORD, target)


class RegistryCopyTests(unittest.TestCase):
    def test_only_unknown_manifest_or_name_is_not_found(self):
        for err, cls in ((b"manifest unknown", rg.NotFound), (b"NAME UNKNOWN: no such repo", rg.NotFound),
                         (b"i/o timeout", None), (b"manifest invalid", None)):
            reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=fake_run(rc=1, err=err))
            self.addCleanup(reg.close)
            with self.assertRaises(nx.NexusError) as cm:
                reg.inspect_raw("runner-image", DIGEST)
            self.assertEqual(isinstance(cm.exception, rg.NotFound), cls is not None, err)

    # What skopeo printed live (sister story, job 716) when the registry had no such repository.
    # It has the words "not known to registry" but not the code "name unknown".
    LIVE_NAME_UNKNOWN = (b'time="2026-11-29T14:04:41Z" level=fatal msg="Error listing repository tags: '
                         b'fetching tags list: repository name not known to registry"')

    def test_the_live_name_unknown_text_is_not_found(self):
        reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None,
                          run=fake_run(rc=1, err=self.LIVE_NAME_UNKNOWN))
        self.addCleanup(reg.close)
        with self.assertRaises(rg.NotFound):
            reg.inspect_raw("runner-image", DIGEST)

    def test_real_registry_faults_still_raise_nexus_error(self):
        for err in (b"unauthorized: authentication required", b"received unexpected HTTP status: 503 Service Unavailable",
                    b"dial tcp 10.77.0.10:5000: i/o timeout", b"Error listing repository tags: unknown error"):
            reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=fake_run(rc=1, err=err))
            self.addCleanup(reg.close)
            with self.assertRaises(nx.NexusError) as cm:
                reg.inspect_raw("runner-image", DIGEST)
            self.assertNotIsInstance(cm.exception, rg.NotFound, err)

    def test_the_ca_file_goes_to_skopeo_as_cert_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca = os.path.join(tmp, "ca.pem")
            with open(ca, "w") as f:
                f.write("CA\n")
            run = fake_run()
            reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, ca, run=run)
            self.addCleanup(reg.close)
            reg.inspect_raw("runner-image", DIGEST)
        argv = run.calls[0]
        self.assertEqual(argv[argv.index("--cert-dir") + 1], reg.certs)
        self.assertTrue(os.path.exists(os.path.join(reg.certs, "ca.crt")))

    def test_skopeo_gets_a_small_environment_not_the_parents(self):
        # Ruling AK: a pipeline variable such as SSL_CERT_FILE or HTTPS_PROXY must not reach skopeo.
        parent = {"SSL_CERT_FILE": "/tmp/evil.pem", "HTTPS_PROXY": "http://evil.test:3128", "REGISTRY_AUTH_FILE": "/tmp/x",
                  "CONTAINERS_REGISTRIES_CONF": "/tmp/x", "NEXUS_PASSWORD": PASSWORD}
        run = fake_run()
        with mock.patch.dict(os.environ, parent):
            reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=run)
            self.addCleanup(reg.close)
            reg.inspect_raw("runner-image", DIGEST)
        env = run.envs[0]
        self.assertIsInstance(env, dict)
        for key in parent:
            self.assertNotIn(key, env)
        self.assertEqual(env["LC_ALL"], "C")
        self.assertEqual(env["HOME"], reg.dir)  # its own empty folder, not the user's home
        self.assertTrue(set(env) <= {"PATH", "HOME", "LC_ALL", "SYSTEMROOT", "TEMP", "TMP"}, sorted(env))

    def test_the_password_is_blanked_out_of_a_skopeo_error(self):
        reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None,
                          run=fake_run(rc=1, err=("bad %s" % PASSWORD).encode()))
        self.addCleanup(reg.close)
        with self.assertRaises(nx.NexusError) as cm:
            reg.inspect_raw("runner-image", DIGEST)
        self.assertNotIn(PASSWORD, str(cm.exception))
        self.assertIn("***", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
