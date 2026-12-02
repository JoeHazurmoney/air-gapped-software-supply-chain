"""The store client's raw reads and manifest inspect (P1-F8-S5, #176, Task 4).

`ocp-load` fetches a 5 GB archive from raw-hosted without holding it in memory, reads a few small
files, hands oc-mirror a private auth file and checks manifests with `skopeo inspect --raw`. The
password must never reach a command line or an error message.
"""
import base64
import hashlib
import http.client
import json
import os
import shutil
import stat
import subprocess
import unittest
from unittest import mock

import fakes
import store as store_mod
from test_load import PASSWORD, REGISTRY, StoreCase

REPO = "ocp/redhat/redhat-operator-index"
DIGEST = "sha256:" + "ab" * 32


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class RunSpy:
    """A stand-in for `subprocess.run` that records each call and answers with fixed bytes."""

    def __init__(self, stdout=b"", stderr=b"", code=0):
        self.stdout, self.stderr, self.code = stdout, stderr, code
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)


class GetRawTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.dest = os.path.join(self.dir, "mirror_000001.tar")

    def test_get_raw_streams_and_hashes(self):
        body = os.urandom(3 * 1024 * 1024)
        self.nexus.assets["/bundles/b1/mirror_000001.tar"] = ("id-1", body)
        got = self.store().get_raw("bundles/b1/mirror_000001.tar", self.dest)
        with open(self.dest, "rb") as fh:
            self.assertEqual(fh.read(), body)
        self.assertEqual(got, hashlib.sha256(body).hexdigest())
        self.assertEqual(mode(self.dest), 0o600)

    def test_get_raw_reads_in_chunks_of_at_most_1_mib(self):
        sizes = []
        real = self.nexus.__call__

        def spy(req, context=None, timeout=None):
            resp = real(req, context=context, timeout=timeout)
            inner = resp.read

            def read(size=None):
                sizes.append(size)
                return inner(size)
            resp.read = read
            return resp

        self.nexus.assets["/bundles/b1/big"] = ("id-1", b"x" * (3 * 1024 * 1024))
        self.store(urlopen=spy).get_raw("bundles/b1/big", self.dest)
        self.assertTrue(sizes and all(s is not None and 0 < s <= 1024 * 1024 for s in sizes), sizes)

    def test_get_raw_404_removes_dest_and_raises(self):
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().get_raw("bundles/b1/missing", self.dest)
        self.assertEqual(ctx.exception.status, 404)
        self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_a_dropped_connection_removes_dest(self):
        self.nexus.hang_up = True
        with self.assertRaises(store_mod.StoreError):
            self.store().get_raw("bundles/b1/x", self.dest)
        self.assertFalse(os.path.lexists(self.dest))

    def stored(self, size=3 * 1024 * 1024):
        self.nexus.assets["/bundles/b1/big"] = ("id-1", b"x" * size)

    def test_get_raw_a_body_shorter_than_its_content_length_fails(self):
        # What http.client does when the server closes early: read() returns b"" and does not raise.
        self.stored()
        self.nexus.get_cut = 1024 * 1024 + 5
        with self.assertRaisesRegex(store_mod.StoreError, "stopped early"):
            self.store().get_raw("bundles/b1/big", self.dest)
        self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_without_a_content_length_is_not_refused(self):
        # Chunked answers have none. The caller's hash check is the backstop there.
        self.stored(10)
        self.nexus.get_headers = {}
        self.assertEqual(self.store().get_raw("bundles/b1/big", self.dest), hashlib.sha256(b"x" * 10).hexdigest())

    def test_get_raw_an_unreadable_content_length_fails(self):
        self.stored(10)
        self.nexus.get_headers = {"Content-Length": "abc"}
        with self.assertRaises(store_mod.StoreError):
            self.store().get_raw("bundles/b1/big", self.dest)
        self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_a_read_that_breaks_mid_stream_fails(self):
        for exc in (http.client.IncompleteRead(b"x" * 10), ConnectionResetError("reset"), TimeoutError("slow")):
            with self.subTest(exc=type(exc).__name__):
                self.stored()
                self.nexus.get_fail = (1024 * 1024 + 7, exc)
                with self.assertRaisesRegex(store_mod.StoreError, "download failed"):
                    self.store().get_raw("bundles/b1/big", self.dest)
                self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_a_write_error_fails_and_removes_dest(self):
        self.stored()
        real = os.fdopen

        class Broken:
            def __init__(self, fileobj):
                self.fileobj = fileobj

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.fileobj.close()
                return False

            def write(self, block):
                raise OSError(28, "No space left on device")

        with mock.patch("store.os.fdopen", lambda fd, *a, **k: Broken(real(fd, *a, **k))):
            with self.assertRaisesRegex(store_mod.StoreError, "download failed"):
                self.store().get_raw("bundles/b1/big", self.dest)
        self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_an_interrupt_removes_dest_and_is_re_raised(self):
        self.stored()
        self.nexus.get_fail = (1024, KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.store().get_raw("bundles/b1/big", self.dest)
        self.assertFalse(os.path.lexists(self.dest))

    def test_get_raw_refuses_an_existing_dest(self):
        self.nexus.assets["/bundles/b1/x"] = ("id-1", b"new")
        with open(self.dest, "wb") as fh:
            fh.write(b"stale")
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().get_raw("bundles/b1/x", self.dest)
        self.assertFalse(ctx.exception.sent)
        with open(self.dest, "rb") as fh:
            self.assertEqual(fh.read(), b"stale")
        self.assertEqual(self.nexus.requests, [])

    def test_get_raw_error_has_no_password(self):
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().get_raw("bundles/b1/missing", self.dest)
        text = str(ctx.exception)
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn(base64.b64encode(("import:" + PASSWORD).encode()).decode(), text)

    def test_get_raw_sends_the_login_in_a_header_and_never_in_the_url(self):
        self.nexus.assets["/bundles/b1/x"] = ("id-1", b"1")
        self.store().get_raw("bundles/b1/x", self.dest)
        method, url, headers = self.nexus.requests[0]
        self.assertEqual(url, "https://10.77.0.140/repository/raw-hosted/bundles/b1/x")
        self.assertNotIn(PASSWORD, url)
        self.assertTrue(headers["Authorization"].startswith("Basic "))


class ReadRawTests(StoreCase):
    def test_read_raw_returns_bytes(self):
        self.nexus.assets["/bundles/b1/BUNDLE-MANIFEST"] = ("id-1", b"abc  file\n")
        self.assertEqual(self.store().read_raw("bundles/b1/BUNDLE-MANIFEST"), b"abc  file\n")

    def test_read_raw_404_has_status(self):
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().read_raw("bundles/b1/none")
        self.assertEqual(ctx.exception.status, 404)


class AuthfileTests(StoreCase):
    def test_authfile_modes_and_content(self):
        path = self.store().authfile()
        folder = os.path.dirname(path)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertEqual(os.path.dirname(folder), self.scratch)
        self.assertEqual(os.path.basename(path), "auth.json")
        self.assertEqual(mode(folder), 0o700)
        self.assertEqual(mode(path), 0o600)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(list(doc["auths"]), [REGISTRY])
        self.assertEqual(base64.b64decode(doc["auths"][REGISTRY]["auth"]).decode(), "import:" + PASSWORD)

    def test_authfile_leaves_no_folder_when_the_password_is_unreadable(self):
        os.unlink(self.pw)
        with self.assertRaises(store_mod.StoreError):
            self.store().authfile()
        self.assertEqual(os.listdir(self.scratch), [])


class InspectRawTests(StoreCase):
    def store_with(self, spy):
        return self.store(run=spy)

    def test_inspect_raw_argv(self):
        spy = RunSpy(stdout=b"{}")
        self.store_with(spy).inspect_raw(REPO, digest=DIGEST)
        argv, kwargs = spy.calls[0]
        self.assertEqual(argv[:3], ["skopeo", "inspect", "--raw"])
        self.assertIn("--no-creds", argv)
        self.assertEqual(argv[argv.index("--cert-dir") + 1], self.ca)
        self.assertEqual(argv[-1], "docker://%s/%s@%s" % (REGISTRY, REPO, DIGEST))
        self.assertNotIn("--authfile", argv)
        self.assertFalse([a for a in argv if PASSWORD in a])
        self.assertTrue(kwargs["capture_output"])
        self.assertNotIn("text", kwargs)  # bytes, so the hash is of the exact manifest

    def test_inspect_raw_by_tag_argv(self):
        spy = RunSpy(stdout=b"{}")
        tag = "sha256-" + "cd" * 32
        self.store_with(spy).inspect_raw(REPO, ref=tag)
        ref = spy.calls[0][0][-1]
        self.assertEqual(ref, "docker://%s/%s:%s" % (REGISTRY, REPO, tag))
        self.assertNotIn("@", ref)

    def test_inspect_raw_needs_exactly_one_of_digest_and_ref(self):
        spy = RunSpy()
        store = self.store_with(spy)
        with self.assertRaises(ValueError):
            store.inspect_raw(REPO, digest=DIGEST, ref="v4.22")
        with self.assertRaises(ValueError):
            store.inspect_raw(REPO)
        self.assertEqual(spy.calls, [])

    def test_inspect_raw_returns_the_hash_of_stdout(self):
        body = b'{"schemaVersion": 2, "mediaType": "x"}\n'
        got = self.store_with(RunSpy(stdout=body)).inspect_raw(REPO, digest=DIGEST)
        self.assertEqual(got, "sha256:" + hashlib.sha256(body).hexdigest())

    def test_inspect_raw_failure_message_has_no_password(self):
        stderr = ("FATA[0000] login with %s failed; Basic %s\n" % (
            PASSWORD, base64.b64encode(("import:" + PASSWORD).encode()).decode())).encode()
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store_with(RunSpy(stderr=stderr, code=1)).inspect_raw(REPO, digest=DIGEST)
        text = str(ctx.exception)
        self.assertIn("FATA", text)
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn(base64.b64encode(("import:" + PASSWORD).encode()).decode(), text)

    def test_inspect_raw_failure_is_cut_to_200_characters(self):
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store_with(RunSpy(stderr=b"e" * 1000, code=1)).inspect_raw(REPO, digest=DIGEST)
        self.assertLessEqual(len(str(ctx.exception)), 260)

    def test_inspect_raw_skopeo_not_found_is_a_store_error(self):
        def missing(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        with self.assertRaises(store_mod.StoreError):
            self.store_with(missing).inspect_raw(REPO, digest=DIGEST)


class FakeStoreRawTests(unittest.TestCase):
    def test_fake_store_inspect_raw_prefers_raw_hashes(self):
        fake = fakes.FakeStore()
        key = (REPO, DIGEST)
        fake.raw_manifests[key] = b"bytes"
        self.assertEqual(fake.inspect_raw(REPO, digest=DIGEST), "sha256:" + hashlib.sha256(b"bytes").hexdigest())
        fake.raw_hashes[key] = "sha256:" + "11" * 32
        self.assertEqual(fake.inspect_raw(REPO, digest=DIGEST), "sha256:" + "11" * 32)
        with self.assertRaises(store_mod.StoreError):
            fake.inspect_raw(REPO, ref="v9")
        self.assertEqual(fake.inspects, [(REPO, DIGEST, None), (REPO, DIGEST, None), (REPO, None, "v9")])

    def test_fake_store_inspect_raw_needs_exactly_one(self):
        with self.assertRaises(ValueError):
            fakes.FakeStore().inspect_raw(REPO)

    def test_fake_store_files_and_calls(self):
        fake = fakes.FakeStore()
        fake.files["b/x"] = b"data"
        self.assertEqual(fake.read_raw("b/x"), b"data")
        with self.assertRaises(store_mod.StoreError) as ctx:
            fake.read_raw("b/none")
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(fake.raw_calls, [("read_raw", "b/x"), ("read_raw", "b/none")])

    def test_fake_store_get_raw_and_authfile(self):
        fake = fakes.FakeStore()
        fake.files["b/x"] = b"data"
        folder = fakes.temp_dir(self)
        dest = os.path.join(folder, "x")
        self.assertEqual(fake.get_raw("b/x", dest), hashlib.sha256(b"data").hexdigest())
        with open(dest, "rb") as fh:
            self.assertEqual(fh.read(), b"data")
        with self.assertRaises(store_mod.StoreError) as ctx:
            fake.get_raw("b/none", os.path.join(folder, "y"))
        self.assertEqual(ctx.exception.status, 404)
        with self.assertRaises(store_mod.StoreError) as ctx:
            fake.get_raw("b/x", dest)  # dest exists now: a stale folder, as with the real client
        self.assertFalse(ctx.exception.sent)
        path = fake.authfile()
        self.addCleanup(shutil.rmtree, os.path.dirname(path), ignore_errors=True)
        self.assertEqual(mode(path), 0o600)
        self.assertEqual(mode(os.path.dirname(path)), 0o700)
        self.assertEqual([c[0] for c in fake.raw_calls], ["get_raw", "get_raw", "get_raw"])


if __name__ == "__main__":
    unittest.main()
