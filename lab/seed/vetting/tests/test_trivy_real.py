"""Runs the real Trivy on a one-layer OCI layout built here (story P1-F4-S5).

Skipped unless `trivy` is on PATH, so it runs in the vet-tools image only.
    python -m unittest discover -s tests -v       # in lab/seed/vetting

The token is made at run time and only ever lives in this test's temp folder and memory, so no
real-looking secret is in a fixture file or in git. The test proves that Trivy finds it, and that
nothing the job stores holds its text. Trivy runs offline: no database, no network.
"""
import gzip
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import sbom  # noqa: E402


GZIP_MAGIC = bytes([0x1F, 0x8B])


def blob(root, data):
    """Write `data` to the layout's blob store -> (digest, size)."""
    digest = hashlib.sha256(data).hexdigest()
    folder = os.path.join(root, "blobs", "sha256")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, digest), "wb") as f:
        f.write(data)
    return "sha256:" + digest, len(data)


def make_layout(root, files):
    """An OCI image layout in `root` with one layer that holds `files` ({path: bytes}). Stdlib only."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for path, data in files.items():
            info = tarfile.TarInfo(path)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tf.addfile(info, io.BytesIO(data))
    tar = raw.getvalue()
    gz = io.BytesIO()
    with gzip.GzipFile(fileobj=gz, mode="wb", mtime=0) as g:
        g.write(tar)
    layer, layer_size = blob(root, gz.getvalue())
    config = {"architecture": "amd64", "os": "linux", "config": {},
              "rootfs": {"type": "layers", "diff_ids": ["sha256:" + hashlib.sha256(tar).hexdigest()]},
              "history": [{"created": "2026-01-01T00:00:00Z", "created_by": "test"}]}
    cfg, cfg_size = blob(root, json.dumps(config).encode())
    manifest = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": cfg, "size": cfg_size},
                "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": layer,
                            "size": layer_size}]}
    man, man_size = blob(root, json.dumps(manifest).encode())
    index = {"schemaVersion": 2, "manifests": [
        {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": man, "size": man_size,
         "annotations": {"org.opencontainers.image.ref.name": "vet-test"}}]}
    with open(os.path.join(root, "index.json"), "w") as f:
        json.dump(index, f)
    with open(os.path.join(root, "oci-layout"), "w") as f:
        json.dump({"imageLayoutVersion": "1.0.0"}, f)


def unshare_works():
    try:
        return subprocess.run(["unshare", "--user", "--map-root-user", "--net", "true"],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@unittest.skipUnless(shutil.which("trivy"), "trivy is not installed (not the vet-tools image)")
class RealTrivyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = tmp.name
        self.token = "ghp_" + secrets.token_hex(18)  # 36 letters and digits after the prefix, as GitHub's are
        self.oci = os.path.join(self.work, "oci")
        os.mkdir(self.oci)

    def scan(self, files, mode):
        make_layout(self.oci, files)
        tool = sbom.TrivySecrets(self.work, 1500, mode=mode, room=lambda: 10 ** 6, oom=lambda: (0, 0))
        return tool.scan(self.oci)

    def check_found_and_masked(self, doc):
        findings = [(r["Target"], s) for r in doc["Results"] for s in r["Secrets"]]
        self.assertEqual([s["RuleID"] for _, s in findings], ["github-pat"])
        self.assertTrue(findings[0][0].endswith("app/config.env"), findings[0][0])
        self.assertEqual(findings[0][1]["StartLine"], 2)
        # The token is in no part of what the job would store, not even its first characters.
        text = json.dumps(doc)
        self.assertNotIn(self.token, text)
        self.assertNotIn(self.token[:10], text)
        trivy_cache = os.path.join(self.work, "trivy")
        for base, _, names in os.walk(self.work):  # and not left on the disk by the tool run
            if base.startswith(self.oci):
                continue  # the image under test holds it, of course
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as f:
                    data = f.read()
                views = [data]
                if data[:2] == GZIP_MAGIC:  # gzip: look at what it holds too
                    views.append(gzip.decompress(data))
                for view in views:
                    self.assertNotIn(self.token.encode(), view, path)
                    self.assertNotIn(self.token[:10].encode(), view, path)
        self.assertFalse(os.path.exists(trivy_cache), "Trivy's cache is removed after each scan")

    def files(self):
        return {"app/config.env": ("# settings\nGITHUB_TOKEN=%s\n" % self.token).encode(),
                "app/readme.txt": b"nothing to see\n"}

    def test_trivy_real_finds_generated_token(self):
        self.check_found_and_masked(self.scan(self.files(), "switches"))

    @unittest.skipUnless(unshare_works(), "unshare --user --net does not work here")
    def test_trivy_real_finds_generated_token_in_a_fresh_network_namespace(self):
        self.check_found_and_masked(self.scan(self.files(), "unshare"))

    def test_trivy_real_clean_image_has_no_findings(self):
        doc = self.scan({"app/readme.txt": b"nothing to see\n"}, "switches")
        self.assertEqual(doc["Results"], [])

    def test_trivy_real_that_cannot_read_the_layout_is_a_failed_scan(self):
        os.mkdir(os.path.join(self.work, "empty"))
        tool = sbom.TrivySecrets(self.work, 1500, mode="switches", room=lambda: 10 ** 6, oom=lambda: (0, 0))
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            tool.scan(os.path.join(self.work, "empty"))
        self.assertEqual(cm.exception.code, "SECRET_SCAN_FAILED")


if __name__ == "__main__":
    unittest.main()
