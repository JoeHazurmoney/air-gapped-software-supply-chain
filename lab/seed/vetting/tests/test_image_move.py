"""Tests for bin/image_move.py (story P1-F5-S1). No real skopeo and no network.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import image_move  # noqa: E402
import nexus  # noqa: E402
from test_nexus import Server  # noqa: E402

HOST = "10.77.0.131:5003"
QHOST = "10.77.0.131:5002"
PW = "s3cret-pw"
CONFIG = "sha256:" + "c" * 64
LAYER1 = "sha256:" + "1" * 64
LAYER2 = "sha256:" + "2" * 64


def manifest(media=image_move.DOCKER_MANIFEST, layers=(LAYER1, LAYER2), **extra):
    doc = {"schemaVersion": 2, "mediaType": media,
           "config": {"mediaType": "application/vnd.docker.container.image.v1+json", "size": 1, "digest": CONFIG},
           "layers": [{"mediaType": "application/vnd.docker.image.rootfs.diff.tar.gzip", "size": 1, "digest": d}
                      for d in layers]}
    doc.update(extra)
    return json.dumps(doc, sort_keys=True).encode()


def digest_of(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def fake_run(rc=0, out=b"", err=b"", exc=None):
    calls = []

    def run(argv, capture_output=False, timeout=None):
        calls.append(argv)
        run.timeouts.append(timeout)
        if exc:
            raise exc
        return subprocess.CompletedProcess(argv, rc, out, err)
    run.calls = calls
    run.timeouts = []
    return run


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = self._tmp.name
        self.auth = image_move.write_authfile(self.work, [QHOST, HOST], "promote", PW)
        self.certs = os.path.join(self.work, "certs")

    def token(self):
        with open(self.auth, encoding="utf-8") as f:
            return json.load(f)["auths"][HOST]["auth"]


class AuthfileTests(Base):
    def test_authfile_is_0600_and_in_the_workdir(self):
        self.assertEqual(os.path.dirname(self.auth), self.work)
        self.assertEqual(stat.S_IMODE(os.stat(self.auth).st_mode), 0o600)

    def test_authfile_has_every_host_and_no_plain_password(self):
        with open(self.auth, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(sorted(json.loads(text)["auths"]), sorted([QHOST, HOST]))
        self.assertNotIn(PW, text)

    def test_second_write_in_the_same_workdir_fails(self):
        with self.assertRaises(FileExistsError):
            image_move.write_authfile(self.work, [HOST], "promote", PW)


class CopyTests(Base):
    SRC = QHOST + "/prod@sha256:" + "a" * 64
    DEST = HOST + "/prod:0123456789abcdef"

    def test_copy_preserves_digests_and_has_no_password(self):
        run = fake_run()
        image_move.copy(self.SRC, self.DEST, self.auth, self.certs, run=run, policy="/p/policy.json")
        argv = run.calls[0]
        self.assertEqual(argv[:2], ["skopeo", "copy"])
        self.assertIn("--preserve-digests", argv)
        self.assertNotIn("--all", argv)
        self.assertNotIn("--multi-arch", argv)
        self.assertEqual(argv[-2:], ["docker://" + self.SRC, "docker://" + self.DEST])
        self.assertEqual(argv[argv.index("--authfile") + 1], self.auth)
        self.assertEqual(argv[argv.index("--src-cert-dir") + 1], self.certs)
        self.assertEqual(argv[argv.index("--dest-cert-dir") + 1], self.certs)
        self.assertEqual(argv[argv.index("--policy") + 1], "/p/policy.json")
        self.assertFalse([a for a in argv if PW in a])
        self.assertEqual(run.timeouts, [image_move.COPY_TIMEOUT])

    def test_failure_is_nexus_error_and_password_is_redacted(self):
        run = fake_run(rc=1, err=("denied: " + PW).encode())
        with self.assertRaises(nexus.NexusError) as cm:
            image_move.copy(self.SRC, self.DEST, self.auth, self.certs, run=run)
        self.assertNotIn(PW, str(cm.exception))
        self.assertIn("***", str(cm.exception))

    def test_token_is_redacted_too(self):
        token = self.token()
        run = fake_run(rc=1, err=("bad auth " + token).encode())
        with self.assertRaises(nexus.NexusError) as cm:
            image_move.copy(self.SRC, self.DEST, self.auth, self.certs, run=run)
        self.assertNotIn(token, str(cm.exception))

    def test_timeout_and_missing_skopeo_are_nexus_errors(self):
        for exc in (subprocess.TimeoutExpired(["skopeo"], 1), FileNotFoundError("skopeo")):
            with self.assertRaises(nexus.NexusError):
                image_move.copy(self.SRC, self.DEST, self.auth, self.certs, run=fake_run(exc=exc))


class VerifyTests(Base):
    NAME = "prod"

    def check(self, raw, digest=None, blobs=None, run=None):
        """Run verify against a fake skopeo and a fake registry. Returns (result, server)."""
        digest = digest or digest_of(raw)
        known = {CONFIG, LAYER1, LAYER2} if blobs is None else set(blobs)

        def answer(method, path, body):
            return (200 if path.rsplit("/", 1)[-1] in known else 404), b""
        with Server(answer) as srv:
            result = image_move.verify("%s/%s@%s" % (HOST, self.NAME, digest), digest, self.auth, self.certs,
                                       run=run or fake_run(out=raw), connect=srv.connect)
        return result, srv

    def test_verify_returns_every_blob_and_heads_each(self):
        result, srv = self.check(manifest())
        self.assertEqual(result, [CONFIG, LAYER1, LAYER2])
        self.assertEqual([r["method"] for r in srv.requests], ["HEAD"] * 3)
        self.assertEqual([r["path"] for r in srv.requests],
                         ["/v2/%s/blobs/%s" % (self.NAME, d) for d in (CONFIG, LAYER1, LAYER2)])

    def test_head_carries_the_same_credentials_and_no_password_in_the_path(self):
        _result, srv = self.check(manifest())
        token = self.token()
        self.assertTrue(all(r["auth"] == "Basic " + token for r in srv.requests))
        self.assertFalse([r for r in srv.requests if PW in r["path"]])

    def test_verify_reads_the_manifest_by_digest_with_skopeo(self):
        raw = manifest()
        run = fake_run(out=raw)
        self.check(raw, run=run)
        argv = run.calls[0]
        self.assertEqual(argv[:3], ["skopeo", "inspect", "--raw"])
        self.assertEqual(argv[-1], "docker://%s/%s@%s" % (HOST, self.NAME, digest_of(raw)))
        self.assertEqual(argv[argv.index("--cert-dir") + 1], self.certs)
        self.assertFalse([a for a in argv if PW in a])

    def test_verify_rejects_other_digest(self):
        raw = manifest()
        other = "sha256:" + "f" * 64
        with self.assertRaises(image_move.VerifyError) as cm:
            self.check(raw, digest=other)
        self.assertEqual(cm.exception.code, "HASH_MISMATCH")

    def test_hash_mismatch_makes_no_blob_request(self):
        with Server() as srv:
            with self.assertRaises(image_move.VerifyError):
                image_move.verify("%s/p@%s" % (HOST, "sha256:" + "f" * 64), "sha256:" + "f" * 64, self.auth,
                                  self.certs, run=fake_run(out=manifest()), connect=srv.connect)
        self.assertEqual(srv.requests, [])

    def test_verify_heads_every_blob_and_one_404_raises(self):
        for missing in (CONFIG, LAYER1, LAYER2):
            with self.subTest(missing=missing):
                with self.assertRaises(image_move.VerifyError) as cm:
                    self.check(manifest(), blobs={CONFIG, LAYER1, LAYER2} - {missing})
                self.assertEqual(cm.exception.code, "READBACK_MISMATCH")
                self.assertIn(missing, str(cm.exception))

    def test_a_repeated_layer_is_checked_once(self):
        result, srv = self.check(manifest(layers=(LAYER1, LAYER1)))
        self.assertEqual(result, [CONFIG, LAYER1])
        self.assertEqual(len(srv.requests), 2)

    def test_oci_manifest_is_accepted_with_or_without_media_type(self):
        for raw in (manifest(media=image_move.OCI_MANIFEST),
                    json.dumps({"schemaVersion": 2, "config": {"digest": CONFIG},
                                "layers": [{"digest": LAYER1}]}).encode()):
            result, _srv = self.check(raw)
            self.assertEqual(result[0], CONFIG)

    def test_manifest_list_and_oci_index_raise(self):
        lst = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.list.v2+json",
                          "manifests": [{"digest": LAYER1}]}).encode()
        idx = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                          "manifests": [{"digest": LAYER1}]}).encode()
        idx_no_type = json.dumps({"schemaVersion": 2, "manifests": [{"digest": LAYER1}]}).encode()
        for raw in (lst, idx, idx_no_type):
            with self.assertRaises(image_move.VerifyError) as cm:
                self.check(raw)
            self.assertEqual(cm.exception.code, "READBACK_MISMATCH")

    def test_bad_manifests_raise(self):
        bad = [b"not json", b"[]",
               json.dumps({"schemaVersion": 1, "fsLayers": []}).encode(),
               json.dumps({"schemaVersion": 2, "config": {"digest": "sha256:xyz"}, "layers": []}).encode(),
               json.dumps({"schemaVersion": 2, "config": {"digest": CONFIG}, "layers": [{"size": 1}]}).encode()]
        for raw in bad:
            with self.subTest(raw=raw[:30]):
                with self.assertRaises(image_move.VerifyError) as cm:
                    self.check(raw)
                self.assertEqual(cm.exception.code, "READBACK_MISMATCH")

    def test_head_with_odd_status_is_a_fault(self):
        with Server(lambda m, p, b: (500, b"")) as srv:
            raw = manifest()
            with self.assertRaises(nexus.NexusError):
                image_move.verify("%s/p@%s" % (HOST, digest_of(raw)), digest_of(raw), self.auth, self.certs,
                                  run=fake_run(out=raw), connect=srv.connect)

    def test_ref_for_another_digest_is_a_value_error(self):
        with self.assertRaises(ValueError):
            image_move.verify(HOST + "/p@sha256:" + "a" * 64, "sha256:" + "b" * 64, self.auth, self.certs,
                              run=fake_run())
        with self.assertRaises(ValueError):
            image_move.verify(HOST + "/p:tag", "sha256:" + "b" * 64, self.auth, self.certs, run=fake_run())

    def test_missing_manifest_is_a_fault_for_verify(self):
        digest = "sha256:" + "a" * 64
        with self.assertRaises(nexus.NexusError):
            image_move.verify("%s/p@%s" % (HOST, digest), digest, self.auth, self.certs,
                              run=fake_run(rc=1, err=b"manifest unknown"))

    def test_skopeo_error_text_is_redacted(self):
        digest = "sha256:" + "a" * 64
        with self.assertRaises(nexus.NexusError) as cm:
            image_move.verify("%s/p@%s" % (HOST, digest), digest, self.auth, self.certs,
                              run=fake_run(rc=1, err=("unauthorized " + PW).encode()))
        self.assertNotIn(PW, str(cm.exception))


class PresentTests(Base):
    def call(self, run, blobs=(CONFIG, LAYER1, LAYER2), raw=None):
        raw = raw if raw is not None else manifest()
        known = set(blobs)
        with Server(lambda m, p, b: (200 if p.rsplit("/", 1)[-1] in known else 404, b"")) as srv:
            return image_move.present("%s/p@%s" % (HOST, digest_of(raw)), digest_of(raw), self.auth, self.certs,
                                      run=run, connect=srv.connect)

    def test_present_true_when_found_and_verified(self):
        self.assertIs(self.call(fake_run(out=manifest())), True)

    def test_present_false_on_clean_not_found(self):
        for err in (b"reading manifest sha256:aa in 10.77.0.131:5003/p: manifest unknown",
                    b"fetching: StatusCode: 404, <html>Not Found</html>",
                    b"name unknown: repository name not known to registry"):
            with self.subTest(err=err):
                self.assertIs(self.call(fake_run(rc=1, err=err)), False)

    def test_present_raises_on_other_errors(self):
        for run in (fake_run(rc=1, err=b"unauthorized: bad credentials"),
                    fake_run(rc=1, err=b"StatusCode: 503"),
                    fake_run(exc=subprocess.TimeoutExpired(["skopeo"], 1))):
            with self.assertRaises(nexus.NexusError):
                self.call(run)

    def test_present_raises_when_it_is_there_but_wrong(self):
        raw = manifest()
        with self.assertRaises(image_move.VerifyError) as cm:
            self.call(fake_run(out=raw + b" "), raw=raw)  # the stored bytes differ from the digest
        self.assertEqual(cm.exception.code, "HASH_MISMATCH")
        with self.assertRaises(image_move.VerifyError) as cm:
            self.call(fake_run(out=raw), blobs=(CONFIG, LAYER1))
        self.assertEqual(cm.exception.code, "READBACK_MISMATCH")


class ListTagsTests(Base):
    # skopeo's real answer for a repository that doesn't exist yet, from approve job 716
    # (2026-11-29). It has the registry's NAME_UNKNOWN message but not the code.
    LIVE_NAME_UNKNOWN = (b'time="2026-11-29T14:04:41Z" level=fatal msg="Error listing repository tags: '
                         b'fetching tags list: repository name not known to registry"')

    def call(self, run):
        return image_move.list_tags(HOST + "/ocp/abc/p", self.auth, self.certs, run)

    def test_tags_are_returned(self):
        self.assertEqual(self.call(fake_run(out=b'{"Repository": "p", "Tags": ["a", "b"]}')), ["a", "b"])

    def test_a_missing_repository_has_no_tags(self):
        for err in (self.LIVE_NAME_UNKNOWN, b"name unknown: repository name not known to registry",
                    b"fetching tags list: StatusCode: 404"):
            with self.subTest(err=err):
                self.assertEqual(self.call(fake_run(rc=1, err=err)), [])

    def test_other_errors_raise(self):
        for run in (fake_run(rc=1, err=b"unauthorized: authentication required"),
                    fake_run(rc=1, err=b"StatusCode: 503"),
                    fake_run(exc=subprocess.TimeoutExpired(["skopeo"], 1))):
            with self.assertRaises(nexus.NexusError):
                self.call(run)


if __name__ == "__main__":
    unittest.main()
