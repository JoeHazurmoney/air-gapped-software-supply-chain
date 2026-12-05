"""Read manifests back from Nexus's quarantine Docker registry (story P1-F4-S1).

Only reads. `copy_dir` pulls an image's layers to a local folder, for the malware scan.
`copy_oci` pulls it to an OCI layout, for syft and Trivy (story P1-F4-S5).
The registry password lives in a 0600 auth file in a temp dir, and is blanked out of every
error text. A skopeo that fails is a NexusError, a fault: the job writes no
verdict for the drop and the next run tries again.
The auth-file and `_exec` parts are copied from `Skopeo` in lab/seed/intake/bin/intake_drop.py,
which this job cannot import. This copy has no push. Python 3.12, standard library only.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile

from nexus import NexusError

TIMEOUT = 600  # seconds; the same default as Tools.run
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")  # an OCI ref name; no colon or slash
COPY_TIMEOUT = 3600  # seconds; a copy moves whole layers, so it gets longer than a manifest read


class Registry:
    def __init__(self, docker_host, user, password, cafile, run=subprocess.run):
        self.host = docker_host
        self._run = run
        self._secret = password
        self.dir = tempfile.mkdtemp(prefix="skopeo-")
        self.auth = os.path.join(self.dir, "auth.json")
        token = base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
        self._token = token
        fd = os.open(self.auth, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"auths": {docker_host: {"auth": token}}}, f)
        self.certs = None
        if cafile:
            try:
                self.certs = os.path.join(self.dir, "certs")
                os.mkdir(self.certs)
                shutil.copyfile(cafile, os.path.join(self.certs, "ca.crt"))
            except BaseException:
                self.close()  # do not leave the auth file behind
                raise

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _redact(self, text):
        for secret in (self._secret, self._token):
            if secret:
                text = text.replace(secret, "***")
        return text

    def _exec(self, argv, timeout=TIMEOUT):
        try:
            p = self._run(argv, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise NexusError("skopeo %s: no answer after %s seconds" % (argv[1], timeout))
        except OSError as err:
            raise NexusError("skopeo %s could not run (%s)" % (argv[1], type(err).__name__))
        if p.returncode != 0:
            text = self._redact((p.stderr or b"").decode("utf-8", "replace"))
            raise NexusError("skopeo %s failed (exit %d): %s" % (argv[1], p.returncode, text.strip()[:500]))
        return p.stdout

    def inspect_raw(self, repo, digest):
        """The manifest bytes stored at repo@digest, exactly as the registry serves them."""
        certs = ["--cert-dir", self.certs] if self.certs else []
        return self._exec(["skopeo", "inspect", "--raw", "--authfile", self.auth, *certs,
                           "docker://%s/%s@%s" % (self.host, repo, digest)])

    def copy_dir(self, repo, digest, dest, policy):
        """Copy repo@digest to the local folder `dest`: every layer and the config blob, each checked
        against its digest by skopeo. `policy` is a trust policy file; skopeo needs one to run."""
        certs = ["--src-cert-dir", self.certs] if self.certs else []
        self._exec(["skopeo", "copy", "--policy", policy, "--src-authfile", self.auth, *certs,
                    "docker://%s/%s@%s" % (self.host, repo, digest), "dir:" + dest], timeout=COPY_TIMEOUT)

    def copy_oci(self, repo, digest, dest, policy, name=None):
        """Copy repo@digest to an OCI layout in the folder `dest`, under the name `vet-<first 12 hex of the digest>`.

        syft and Trivy read the layout by path. The digest is explicit and so is the name, so a scan
        can never pick up a different image than the one the verdict is about. `name` overrides the
        default. The digest and name are checked here, and `dest` may not hold a colon, so no
        value can end the `oci:<dest>:<name>` argument early. A bad value is a ValueError.
        """
        if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            raise ValueError("not a sha256 digest")
        name = name if name is not None else "vet-" + digest[len("sha256:"):][:12]
        if not NAME_RE.fullmatch(name):
            raise ValueError("not a usable image name")
        if ":" in dest:
            raise ValueError("the layout folder may not hold a colon")
        certs = ["--src-cert-dir", self.certs] if self.certs else []
        self._exec(["skopeo", "copy", "--policy", policy, "--src-authfile", self.auth, *certs,
                    "docker://%s/%s@%s" % (self.host, repo, digest), "oci:%s:%s" % (dest, name)],
                   timeout=COPY_TIMEOUT)
