"""Tests for bin/fetch.py and the sink and archive copy it uses (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Nexus is the real client over a fake connection (test_store_check.FakeNexus). skopeo is a fake `run`
that writes what skopeo would write: an OCI archive, or a `dir:` folder.
"""
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import fetch  # noqa: E402
import nexus as nx  # noqa: E402
import registry as rg  # noqa: E402
from build_errors import BuildError  # noqa: E402
from test_oci import make_archive, sha  # noqa: E402
from test_store_check import PASSWORD, FakeNexus  # noqa: E402

BODY = b"the bytes of a package"
SHA = hashlib.sha256(BODY).hexdigest()
FILE_PATH = "sha256/%s/runner.rpm" % SHA
RECORD_PATH = "records/sha256/ab/%s/drop-20261101-1.0123456789abcdef.json" % SHA
KEY = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nabc\n"
KEY_SHA = hashlib.sha256(KEY).hexdigest()
KEY_PATH = "sha256/%s/gpg-key.asc" % KEY_SHA
OCI_MEDIA = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
DOCKER_MEDIA = "application/vnd.docker.distribution.manifest.v2+json"
DOCKER_MANIFEST = json.dumps({"schemaVersion": 2, "mediaType": DOCKER_MEDIA, "layers": []}).encode()


def serve(files):
    """A Nexus answer function: `files` maps 'repo/path' to bytes."""
    def answer(method, target):
        key = target[len("/repository/"):]
        if key in files:
            return 200, files[key], {}
        return 404, b"", {}
    return answer


def make_nexus(files):
    return FakeNexus(serve(files)).client()


def file_item(body=BODY, **over):
    item = {"name": "runner.rpm", "version": "1", "sha256": hashlib.sha256(body).hexdigest(), "size": len(body),
            "store": {"repo": "approved-raw", "path": FILE_PATH}, "drop": "d", "record": RECORD_PATH}
    item.update(over)
    return item


class FetchFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.partial = os.path.join(self.tmp.name, "bundle-1.partial")
        os.mkdir(self.partial)
        self.dest = os.path.join(self.partial, "runner.rpm")
        self.nexus = make_nexus({"approved-raw/" + FILE_PATH: BODY})

    def test_right_bytes_pass(self):
        fetch.fetch_file(self.nexus, file_item(), self.dest)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), BODY)

    def test_wrong_bytes_fail_and_leave_partial(self):
        nexus = make_nexus({"approved-raw/" + FILE_PATH: b"other bytes!!!!!!!!!!!"})
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_file(nexus, file_item(size=22), self.dest)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")
        self.assertFalse(os.path.exists(self.dest))
        self.assertTrue(os.path.isdir(self.partial))

    def test_size_differs_fails(self):
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_file(self.nexus, file_item(size=len(BODY) + 1), self.dest)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")
        self.assertIn("size", cm.exception.msg)
        self.assertFalse(os.path.exists(self.dest))

    def test_hasher_sees_every_block(self):
        body = b"0123456789"
        seen = []

        class Hasher:
            def update(self, block):
                seen.append(bytes(block))

        nexus = make_nexus({"approved-raw/x": body})
        with mock.patch.object(nx, "BLOCK", 4):
            nexus.download("approved-raw", "x", self.dest, hasher=Hasher())
        self.assertEqual(b"".join(seen), body)
        self.assertEqual(len(seen), 3)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), body)

    def test_download_without_a_hasher_still_works(self):
        self.nexus.download("approved-raw", FILE_PATH, self.dest)
        self.assertEqual(os.path.getsize(self.dest), len(BODY))


def fake_skopeo(calls):
    """A `run` that writes the copy's result where skopeo would, then succeeds."""
    def run(argv, capture_output=False, timeout=None, env=None):
        calls.append(argv)
        target = argv[-1]
        if target.startswith("oci-archive:"):
            make_archive(target[len("oci-archive:"):])
        elif target.startswith("dir:"):
            folder = target[len("dir:"):]
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "manifest.json"), "wb") as f:
                f.write(DOCKER_MANIFEST)
            with open(os.path.join(folder, "version"), "wb") as f:
                f.write(b"Directory Transport Version: 1.1\n")
        return subprocess.CompletedProcess(argv, 0, b"", b"")
    return run


class ImageFormTest(unittest.TestCase):
    def test_media_type_oci(self):
        raw = json.dumps({"mediaType": OCI_MEDIA, "config": {"mediaType": OCI_CONFIG}}).encode()
        self.assertEqual(fetch.image_form(raw), "oci")

    def test_media_type_oci_without_top_level(self):
        raw = json.dumps({"schemaVersion": 2, "config": {"mediaType": OCI_CONFIG}}).encode()
        self.assertEqual(fetch.image_form(raw), "oci")

    def test_docker_v2(self):
        self.assertEqual(fetch.image_form(DOCKER_MANIFEST), "docker-v2")

    def test_unknown_media_type_fails(self):
        for raw in (json.dumps({"mediaType": "application/vnd.oci.image.index.v1+json"}).encode(),
                    json.dumps({"schemaVersion": 2, "config": {"mediaType": "text/plain"}}).encode(),
                    json.dumps({"schemaVersion": 2}).encode(),
                    b"not json", b"[]"):
            with self.assertRaises(BuildError, msg=raw) as cm:
                fetch.image_form(raw)
            self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")


class FetchImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "b-1.partial")
        self.stage = os.path.join(self.root, ".tmp")
        os.makedirs(self.stage)
        probe = os.path.join(self.tmp.name, "probe.tar")
        self.digest = sha(make_archive(probe))
        self.item = {"ref": "runner-image", "version": "v1", "platform": "linux/amd64", "digest": self.digest,
                     "size": 30, "store": {"repo": "approved-docker", "name": "runner-image", "tag": self.digest[7:23]},
                     "drop": "d", "record": "r"}
        self.calls = []

    def registry(self):
        reg = rg.Registry("10.77.0.10:5000", "bundle", PASSWORD, None, run=fake_skopeo(self.calls))
        self.addCleanup(reg.close)
        return reg

    def test_oci_archive_is_named_by_the_first_16_hex(self):
        rel = fetch.fetch_image(self.registry(), self.item, self.root, "runner-image", "oci", "/p.json", self.stage)
        self.assertEqual(rel, "images/runner-image/%s.oci-archive.tar" % self.digest[7:23])
        self.assertTrue(os.path.isfile(os.path.join(self.root, rel)))

    def test_image_copy_gets_policy_and_tmpdir(self):
        fetch.fetch_image(self.registry(), self.item, self.root, "runner-image", "oci", "/p.json", self.stage)
        argv = self.calls[0]
        self.assertEqual(argv[argv.index("--policy") + 1], "/p.json")
        self.assertEqual(argv[argv.index("--tmpdir") + 1], self.stage)
        self.assertIn("--preserve-digests", argv)
        self.assertIn("docker://10.77.0.10:5000/runner-image@" + self.digest, argv)
        self.assertEqual(argv[-1], "oci-archive:" + os.path.join(self.root, "images", "runner-image",
                                                                self.digest[7:23] + ".oci-archive.tar"))

    def test_image_digest_differs_fails(self):
        item = dict(self.item, digest="sha256:" + "9" * 64)
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_image(self.registry(), item, self.root, "runner-image", "oci", "/p.json", self.stage)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")
        self.assertEqual(os.listdir(os.path.join(self.root, "images", "runner-image")), [])
        self.assertTrue(os.path.isdir(self.root))

    def test_docker_v2_uses_dir_tar(self):
        digest = sha(DOCKER_MANIFEST)
        item = dict(self.item, digest=digest)
        rel = fetch.fetch_image(self.registry(), item, self.root, "runner-image", "docker-v2", "/p.json", self.stage)
        self.assertEqual(rel, "images/runner-image/%s.dir.tar" % digest[7:23])
        self.assertTrue(self.calls[0][-1].startswith("dir:"))
        with tarfile.open(os.path.join(self.root, rel)) as tar:
            self.assertEqual(sorted(tar.getnames()), ["manifest.json", "version"])
        self.assertEqual(os.listdir(self.stage), [])  # the staging folder is gone

    def test_docker_v2_manifest_differs_fails(self):
        item = dict(self.item, digest="sha256:" + "9" * 64)
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_image(self.registry(), item, self.root, "runner-image", "docker-v2", "/p.json", self.stage)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")

    def test_bad_digest_refused(self):
        for digest in ("sha256:../../x", "sha256:abc", "latest", None):
            with self.assertRaises(ValueError, msg=digest):
                fetch.fetch_image(self.registry(), dict(self.item, digest=digest), self.root, "runner-image",
                                  "oci", "/p.json", self.stage)
        with self.assertRaises(ValueError):
            self.registry().copy_archive("runner-image", "sha256:abc", "/x", "oci", "/p.json", self.stage)
        self.assertEqual(self.calls, [])

    def test_unknown_form_refused(self):
        with self.assertRaises(ValueError):
            self.registry().copy_archive("runner-image", self.digest, "/x", "zip", "/p.json", self.stage)


def record(sha_hex=SHA, verdict="passed", result="auto"):
    return {"subject": {"kind": "file", "sha256": sha_hex, "drop_path": "a", "item_path": "a"},
            "verdict": verdict, "decision": {"result": result, "reasons": [], "policy_commit": "x", "decided_at": "t"}}


class FetchRecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = os.path.join(self.tmp.name, "record.json")

    def run_with(self, doc, item=None, index_sha=None, raw=None):
        data = raw if raw is not None else json.dumps(doc).encode()
        nexus = make_nexus({"approved-raw/" + RECORD_PATH: data})
        fetch.fetch_record(nexus, item or file_item(), self.dest, index_sha or hashlib.sha256(data).hexdigest())
        return data

    def fails(self, doc, **kw):
        with self.assertRaises(BuildError) as cm:
            self.run_with(doc, **kw)
        self.assertEqual(cm.exception.code, "RECORD_MISMATCH")
        self.assertFalse(os.path.exists(self.dest))

    def test_a_good_record_is_written_as_stored(self):
        data = self.run_with(record())
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_record_for_other_file_fails(self):
        self.fails(record(sha_hex="e5" * 32))

    def test_record_not_passed_fails(self):
        self.fails(record(verdict="rejected"))

    def test_not_checkable_with_approval_decision_passes(self):
        self.run_with(record(verdict="not-checkable", result="approval"))
        self.assertTrue(os.path.exists(self.dest))

    def test_not_checkable_without_approval_decision_fails(self):
        self.fails(record(verdict="not-checkable", result="auto"))

    def test_blocked_decision_fails(self):
        self.fails(record(result="blocked"))

    def test_no_decision_fails(self):
        doc = record()
        del doc["decision"]
        self.fails(doc)

    def test_stored_record_bytes_differ_from_index_fails(self):
        self.fails(record(), index_sha="f6" * 32)

    def test_record_that_is_not_json_fails(self):
        raw = b"not json"
        self.fails(None, raw=raw, index_sha=hashlib.sha256(raw).hexdigest())

    def test_an_image_row_is_matched_by_its_digest(self):
        item = {"ref": "r", "digest": "sha256:" + SHA, "record": RECORD_PATH}
        self.run_with(record(), item=item)
        self.assertTrue(os.path.exists(self.dest))
        os.remove(self.dest)
        self.fails(record(sha_hex="e5" * 32), item=item)

    def test_a_row_without_a_record_fails(self):
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_record(make_nexus({}), file_item(record=None), self.dest, SHA)
        self.assertEqual(cm.exception.code, "RECORD_MISMATCH")


class FetchKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "b-1.partial")
        os.mkdir(self.root)
        self.entry = {"catalog": "runner-rpm", "gpg_key": {"sha256": KEY_SHA,
                                                           "store": {"repo": "approved-raw", "path": KEY_PATH}}}

    def test_gpg_key_written_and_checked(self):
        nexus = make_nexus({"approved-raw/" + KEY_PATH: KEY})
        rel = fetch.fetch_key(nexus, self.entry, self.root)
        self.assertEqual(rel, "raw/gpg-keys/runner-rpm.asc")
        with open(os.path.join(self.root, rel), "rb") as f:
            self.assertEqual(f.read(), KEY)

    def test_gpg_key_other_repo_fails(self):
        self.entry["gpg_key"]["store"]["repo"] = "approved-docker"
        nexus = make_nexus({"approved-docker/" + KEY_PATH: KEY})
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_key(nexus, self.entry, self.root)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")
        self.assertFalse(os.path.exists(os.path.join(self.root, "raw")))

    def test_gpg_key_wrong_bytes_fail_and_leave_no_file(self):
        nexus = make_nexus({"approved-raw/" + KEY_PATH: b"other"})
        with self.assertRaises(BuildError) as cm:
            fetch.fetch_key(nexus, self.entry, self.root)
        self.assertEqual(cm.exception.code, "LOCK_STORE_MISMATCH")
        self.assertFalse(os.path.exists(os.path.join(self.root, "raw", "gpg-keys", "runner-rpm.asc")))
        self.assertTrue(os.path.isdir(self.root))


class SecretsTest(unittest.TestCase):
    def test_password_never_in_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f")
            bad = make_nexus({"approved-raw/" + FILE_PATH: b"wrong"})
            entry = {"catalog": "c", "gpg_key": {"sha256": KEY_SHA, "store": {"repo": "approved-raw", "path": KEY_PATH}}}
            cases = [
                lambda: fetch.fetch_file(bad, file_item(), dest),
                lambda: fetch.fetch_file(bad, file_item(size=5), dest),
                lambda: fetch.fetch_file(make_nexus({}), file_item(), dest),
                lambda: fetch.fetch_record(bad, file_item(), dest, SHA),
                lambda: fetch.fetch_record(make_nexus({}), file_item(), dest, SHA),
                lambda: fetch.fetch_key(bad, entry, tmp),
            ]
            token = nx.base64.b64encode(("bundle:%s" % PASSWORD).encode()).decode()
            for case in cases:
                with self.assertRaises((BuildError, nx.NexusError)) as cm:
                    case()
                for text in (str(cm.exception), repr(cm.exception)):
                    self.assertNotIn(PASSWORD, text)
                    self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
