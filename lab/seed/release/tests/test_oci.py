"""Tests for bin/oci.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Archives are built in setUp with tarfile: an OCI layout in one tar file.
"""
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import oci  # noqa: E402

LABELS = {"org.opencontainers.image.version": "10.3", "ostree.bootable": "1"}


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def add(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def make_archive(path, manifests=1, with_index=True, bad_blob=False):
    """Write an OCI archive. Returns the first manifest's bytes."""
    config = json.dumps({"config": {"Labels": LABELS}}).encode()
    first = None
    descs = []
    with tarfile.open(path, "w") as tar:
        add(tar, "oci-layout", b'{"imageLayoutVersion": "1.0.0"}')
        add(tar, "blobs/sha256/" + sha(config)[7:], config)
        for n in range(manifests):
            manifest = json.dumps({"schemaVersion": 2, "n": n, "config": {"digest": sha(config), "size": len(config)},
                                   "layers": []}).encode()
            first = first or manifest
            descs.append({"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": sha(manifest),
                          "size": len(manifest)})
            add(tar, "blobs/sha256/" + sha(manifest)[7:], b"tampered" if bad_blob else manifest)
        if with_index:
            add(tar, "index.json", json.dumps({"schemaVersion": 2, "manifests": descs}).encode())
    return first


class OciTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archive = os.path.join(self.tmp.name, "a.oci-archive.tar")

    def test_manifest_digest_is_blob_sha256(self):
        manifest = make_archive(self.archive)
        self.assertEqual(oci.manifest_digest(self.archive), sha(manifest))
        self.assertEqual(oci.read_manifest(self.archive)["schemaVersion"], 2)

    def test_read_index_gives_the_one_manifest(self):
        make_archive(self.archive)
        self.assertEqual(len(oci.read_index(self.archive)["manifests"]), 1)

    def test_read_config_gives_labels(self):
        make_archive(self.archive)
        self.assertEqual(oci.read_config(self.archive)["config"]["Labels"], LABELS)

    def test_open_blob_gives_a_binary_file(self):
        manifest = make_archive(self.archive)
        with oci.open_blob(self.archive, sha(manifest)) as f:
            self.assertEqual(f.read(), manifest)

    def test_open_blob_refuses_a_bad_digest_and_a_missing_blob(self):
        make_archive(self.archive)
        for digest in ("../index.json", "sha256:" + "0" * 64, "sha256:zz"):
            with self.assertRaises(ValueError, msg=digest):
                with oci.open_blob(self.archive, digest):
                    pass

    def test_more_than_one_manifest_refused(self):
        make_archive(self.archive, manifests=2)
        with self.assertRaises(ValueError):
            oci.read_manifest(self.archive)
        with self.assertRaises(ValueError):
            oci.manifest_digest(self.archive)

    def test_missing_index_refused(self):
        make_archive(self.archive, with_index=False)
        for fn in (oci.read_index, oci.read_manifest, oci.manifest_digest, oci.read_config):
            with self.assertRaises(ValueError, msg=fn.__name__):
                fn(self.archive)

    def test_blob_that_does_not_hash_to_its_name_refused(self):
        make_archive(self.archive, bad_blob=True)
        with self.assertRaises(ValueError):
            oci.manifest_digest(self.archive)

    def test_not_a_tar_and_no_file_refused(self):
        with open(self.archive, "wb") as f:
            f.write(b"not a tar")
        with self.assertRaises(ValueError):
            oci.read_index(self.archive)
        with self.assertRaises(ValueError):
            oci.read_index(os.path.join(self.tmp.name, "missing.tar"))

    def test_dir_manifest_digest_hashes_manifest_json(self):
        data = b'{"schemaVersion": 2}'
        with tarfile.open(self.archive, "w") as tar:
            add(tar, "manifest.json", data)
            add(tar, "version", b"Directory Transport Version: 1.1\n")
        self.assertEqual(oci.dir_manifest_digest(self.archive), sha(data))


if __name__ == "__main__":
    unittest.main()
