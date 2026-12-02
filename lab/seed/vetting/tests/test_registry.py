"""Tests for bin/registry.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import nexus  # noqa: E402
import registry  # noqa: E402

DIGEST = "sha256:" + "a" * 64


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


class RegistryTests(unittest.TestCase):
    def make(self, run, password="s3cret-pw"):
        reg = registry.Registry("10.77.0.10:5000", "vet", password, None, run=run)
        self.addCleanup(reg.close)
        return reg

    def test_auth_file_mode_0600(self):
        reg = self.make(fake_run())
        self.assertEqual(stat.S_IMODE(os.stat(reg.auth).st_mode), 0o600)

    def test_inspect_raw_returns_bytes_and_reads_by_digest(self):
        run = fake_run(out=b"{}")
        reg = self.make(run)
        self.assertEqual(reg.inspect_raw("prod", DIGEST), b"{}")
        argv = run.calls[0]
        self.assertEqual(argv[:3], ["skopeo", "inspect", "--raw"])
        self.assertIn("docker://10.77.0.10:5000/prod@" + DIGEST, argv)
        self.assertIn(reg.auth, argv)

    def test_password_redacted_in_error(self):
        reg = self.make(fake_run(rc=1, err=b"unauthorized: bad password s3cret-pw"))
        with self.assertRaises(nexus.NexusError) as cm:
            reg.inspect_raw("prod", DIGEST)
        self.assertNotIn("s3cret-pw", str(cm.exception))
        self.assertIn("***", str(cm.exception))

    def test_nonzero_exit_is_nexus_error(self):
        reg = self.make(fake_run(rc=2, err=b"boom"))
        with self.assertRaises(nexus.NexusError):
            reg.inspect_raw("prod", DIGEST)

    def test_skopeo_that_cannot_run_is_nexus_error(self):
        reg = self.make(fake_run(exc=FileNotFoundError()))
        with self.assertRaises(nexus.NexusError):
            reg.inspect_raw("prod", DIGEST)

    def test_close_removes_the_auth_dir(self):
        reg = registry.Registry("h", "u", "p", None, run=fake_run())
        reg.close()
        self.assertFalse(os.path.exists(reg.dir))

    def test_public_surface_is_inspect_raw_copy_dir_copy_oci_and_close(self):
        public = {n for n in vars(registry.Registry) if not n.startswith("_")}
        self.assertEqual(public, {"inspect_raw", "copy_dir", "copy_oci", "close"})

    def test_copy_dir_argv(self):
        run = fake_run()
        reg = self.make(run)
        self.assertIsNone(reg.copy_dir("gitlab-runner-image", DIGEST, "/scan/d000001", "/scan/policy.json"))
        self.assertEqual(run.calls[0], [
            "skopeo", "copy", "--policy", "/scan/policy.json", "--src-authfile", reg.auth,
            "docker://10.77.0.10:5000/gitlab-runner-image@" + DIGEST, "dir:/scan/d000001"])

    def test_copy_dir_passes_the_cert_dir_when_there_is_a_ca(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ca = os.path.join(tmp.name, "ca.crt")
        with open(ca, "w") as f:
            f.write("ca")
        run = fake_run()
        reg = registry.Registry("h:5000", "vet", "pw", ca, run=run)
        self.addCleanup(reg.close)
        reg.copy_dir("prod", DIGEST, "/d", "/p")
        argv = run.calls[0]
        self.assertEqual(argv[argv.index("--src-cert-dir") + 1], reg.certs)
        self.assertLess(argv.index("--src-authfile"), argv.index("--src-cert-dir"))
        self.assertEqual(argv[-2:], ["docker://h:5000/prod@" + DIGEST, "dir:/d"])

    def test_copy_dir_failure_is_nexus_error_without_password(self):
        reg = self.make(fake_run(rc=1, err=b"unauthorized: bad password s3cret-pw"))
        with self.assertRaises(nexus.NexusError) as cm:
            reg.copy_dir("prod", DIGEST, "/d", "/p")
        self.assertNotIn("s3cret-pw", str(cm.exception))
        self.assertIn("***", str(cm.exception))

    def test_copy_dir_that_cannot_run_or_hangs_is_nexus_error(self):
        for exc in (FileNotFoundError(), subprocess.TimeoutExpired("skopeo", 1)):
            reg = self.make(fake_run(exc=exc))
            with self.assertRaises(nexus.NexusError):
                reg.copy_dir("prod", DIGEST, "/d", "/p")

    def test_copy_dir_gets_a_longer_timeout_than_a_manifest_read(self):
        run = fake_run()
        self.make(run).copy_dir("prod", DIGEST, "/d", "/p")
        self.assertEqual(run.timeouts, [registry.COPY_TIMEOUT])
        self.assertGreater(registry.COPY_TIMEOUT, registry.TIMEOUT)

    def test_skopeo_gets_a_timeout_and_a_hang_is_nexus_error(self):
        run = fake_run()
        self.make(run).inspect_raw("prod", DIGEST)
        self.assertEqual(run.timeouts, [registry.TIMEOUT])
        reg = self.make(fake_run(exc=subprocess.TimeoutExpired("skopeo", 1)))
        with self.assertRaises(nexus.NexusError):
            reg.inspect_raw("prod", DIGEST)

    def test_auth_token_redacted_too(self):
        import base64
        token = base64.b64encode(b"vet:s3cret-pw").decode()
        reg = self.make(fake_run(rc=1, err=("denied, auth %s" % token).encode()))
        with self.assertRaises(nexus.NexusError) as cm:
            reg.inspect_raw("prod", DIGEST)
        self.assertNotIn(token, str(cm.exception))

    def test_failed_cafile_copy_leaves_no_temp_dir(self):
        made = []
        real = registry.tempfile.mkdtemp
        registry.tempfile.mkdtemp = lambda **kw: made.append(real(**kw)) or made[-1]
        try:
            with self.assertRaises(OSError):
                registry.Registry("h", "u", "p", "/no/such/ca.crt", run=fake_run())
        finally:
            registry.tempfile.mkdtemp = real
        self.assertFalse(os.path.exists(made[0]))

    def test_copy_oci_uses_digest_and_name(self):
        run = fake_run()
        reg = self.make(run)
        self.assertIsNone(reg.copy_oci("gitlab-runner-image", DIGEST, "/work/oci/" + "a" * 64, "/scan/policy.json"))
        self.assertEqual(run.calls[0], [
            "skopeo", "copy", "--policy", "/scan/policy.json", "--src-authfile", reg.auth,
            "docker://10.77.0.10:5000/gitlab-runner-image@" + DIGEST, "oci:/work/oci/%s:vet-%s" % ("a" * 64, "a" * 12)])
        self.assertEqual(run.timeouts, [registry.COPY_TIMEOUT])

    def test_copy_oci_takes_an_explicit_name_and_the_cert_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ca = os.path.join(tmp.name, "ca.crt")
        with open(ca, "w") as f:
            f.write("ca")
        run = fake_run()
        reg = registry.Registry("h:5000", "vet", "pw", ca, run=run)
        self.addCleanup(reg.close)
        reg.copy_oci("prod", DIGEST, "/d", "/p", name="vet-custom")
        argv = run.calls[0]
        self.assertEqual(argv[argv.index("--src-cert-dir") + 1], reg.certs)
        self.assertEqual(argv[-2:], ["docker://h:5000/prod@" + DIGEST, "oci:/d:vet-custom"])

    def test_copy_oci_refuses_a_digest_or_name_that_could_change_the_argument(self):
        reg = self.make(fake_run())
        for digest in ("sha256:abc", "sha256:" + "A" * 64, DIGEST + ":x", DIGEST + chr(10), "latest"):
            with self.assertRaises(ValueError):
                reg.copy_oci("prod", digest, "/d", "/p")
        for name in ("", "a:b", "a/b", "-x", "a b", "ok" + chr(10)):
            with self.assertRaises(ValueError):
                reg.copy_oci("prod", DIGEST, "/d", "/p", name=name)
        with self.assertRaises(ValueError):
            reg.copy_oci("prod", DIGEST, "/d:x", "/p")  # a colon in the folder would end it early

    def test_copy_oci_failure_is_nexus_error_without_password(self):
        reg = self.make(fake_run(rc=1, err=b"unauthorized: bad password s3cret-pw"))
        with self.assertRaises(nexus.NexusError) as cm:
            reg.copy_oci("prod", DIGEST, "/d", "/p")
        self.assertNotIn("s3cret-pw", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
