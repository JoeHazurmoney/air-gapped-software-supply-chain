"""Read manifests back from a Nexus Docker registry for the manifest bot (story P1-F1-S8).

Copied whole from lab/seed/vetting/bin/registry.py at commit 2f5ef59 (story P1-F4-S1). The release
job cannot import the vetting folder. A later fix to the shared parts should be made in both
files. `inspect_raw` is used by the store check and the bundle build. `copy_dir` and `copy_oci` came
along and nothing calls them.

Added for P1-F6-S2: `copy_archive`, which copies one image by digest to a tar file for the bundle. It is
a new method, not a copy from the vetting file. It reads only, like the rest.

Added beyond the copy: `NotFound`, a NexusError that `_exec` raises when skopeo's answer says the
manifest or the name is unknown. It lets the store check report a missing image as a finding. Every
other skopeo failure is still a plain NexusError.

This copy now differs from the original by one more line, the `_ABSENT_RE` match. skopeo prints a
registry's NAME_UNKNOWN as "repository name not known to registry", without the code "name unknown"
(seen live in a sister story, job 716). The match now has that text too.

Only reads. The registry password lives in a 0600 auth file in a temp dir, and is blanked out
of every error text. The CA file goes to skopeo as `--cert-dir`. skopeo gets an environment built
from an allowlist (`_environment`), so a pipeline variable cannot reach it. A skopeo that fails is a
NexusError. Python 3.12, standard library only.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile

from nexus import NexusError

# What skopeo prints when the registry has no such manifest or repository. Nothing else counts.
_ABSENT_RE = re.compile(r"manifest unknown|name unknown|repository name not known to registry", re.IGNORECASE)

_INHERITED = ("PATH", "SYSTEMROOT", "TEMP", "TMP")  # the only names skopeo takes from the job's environment
TIMEOUT = 600  # seconds; the same default as Tools.run
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")  # an OCI ref name; no colon or slash
COPY_TIMEOUT = 3600  # seconds; a copy moves whole layers, so it gets longer than a manifest read


class NotFound(NexusError):
    """The registry answered that the manifest or the repository is not there."""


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

    def _environment(self):
        """What skopeo gets: PATH and a few names it needs, and nothing else from the job.

        A pipeline variable such as SSL_CERT_FILE, HTTPS_PROXY or REGISTRY_AUTH_FILE must not
        change where skopeo goes or what it trusts. HOME is this object's own empty folder.
        """
        env = {key: os.environ[key] for key in _INHERITED if key in os.environ}
        env.update({"HOME": self.dir, "LC_ALL": "C"})
        return env

    def _exec(self, argv, timeout=TIMEOUT):
        try:
            p = self._run(argv, capture_output=True, timeout=timeout, env=self._environment())
        except subprocess.TimeoutExpired:
            raise NexusError("skopeo %s: no answer after %s seconds" % (argv[1], timeout))
        except OSError as err:
            raise NexusError("skopeo %s could not run (%s)" % (argv[1], type(err).__name__))
        if p.returncode != 0:
            text = self._redact((p.stderr or b"").decode("utf-8", "replace"))
            err = NotFound if _ABSENT_RE.search(text) else NexusError
            raise err("skopeo %s failed (exit %d): %s" % (argv[1], p.returncode, text.strip()[:500]))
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

    def copy_archive(self, repo, digest, dest, form, policy, tmpdir):
        """Copy repo@digest to the tar file `dest`, keeping the manifest's digest (`--preserve-digests`).

        `form` is "oci" (an `oci-archive:` file) or "docker-v2" (a `dir:` copy, tarred: a Docker v2
        manifest cannot become an OCI archive without changing its digest). `policy` is a trust policy
        file, as in `copy_dir`. `tmpdir` is where skopeo stages blobs: this object drops the TMPDIR
        variable, and the job's own folder may be too small. The digest, the form and `dest` are
        checked here, so no value can end the `oci-archive:<dest>` argument early. A bad one is a ValueError.
        """
        if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            raise ValueError("not a sha256 digest")
        if form not in ("oci", "docker-v2"):
            raise ValueError("form must be oci or docker-v2")
        if ":" in dest:
            raise ValueError("the archive path may not hold a colon")
        certs = ["--src-cert-dir", self.certs] if self.certs else []
        argv = ["skopeo", "copy", "--preserve-digests", "--policy", policy, "--tmpdir", tmpdir,
                "--src-authfile", self.auth, *certs, "docker://%s/%s@%s" % (self.host, repo, digest)]
        if form == "oci":
            self._exec(argv + ["oci-archive:" + dest], timeout=COPY_TIMEOUT)
            return
        stage = tempfile.mkdtemp(prefix="dir-copy-", dir=tmpdir)
        try:
            folder = os.path.join(stage, "image")
            self._exec(argv + ["dir:" + folder], timeout=COPY_TIMEOUT)
            _tar_folder(folder, dest)
        finally:
            shutil.rmtree(stage, ignore_errors=True)


def _tar_folder(folder, dest):
    """Tar the files of `folder` (no leading folder name), in name order, with no owner or time."""
    def plain(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = 0
        return info

    with tarfile.open(dest, "w") as tar:
        for name in sorted(os.listdir(folder)):
            tar.add(os.path.join(folder, name), arcname=name, filter=plain)
