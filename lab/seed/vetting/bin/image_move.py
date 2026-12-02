"""Copy one image manifest into approved-docker and check the copy (story P1-F5-S1).

For the promotion job only. The vetting job must never import this module, because it
writes to Nexus. `registry.py` stays read-only.

The intake stores each image platform manifest on its own in quarantine-docker, as
`<product_id>:<16 hex>`. There is no multi-arch index. So each `copy` moves one
single-platform image, by digest. `--preserve-digests` keeps the digest unchanged.
The approved repository refuses overwrites, so a second copy of the same tag fails.

`verify` reads the manifest back and checks that it hashes to the expected digest. It then
sends a HEAD request for the config blob and every layer blob. A missing or changed image
raises VerifyError, which carries a `code`:
  HASH_MISMATCH      the raw manifest does not hash to the expected digest.
  READBACK_MISMATCH  the manifest is not a single-platform image, or a blob is missing.
A skopeo that cannot run, or a Nexus that answers badly, raises NexusError. That is a
fault, not a verdict, and the next run tries again.

Refs are written without `docker://`, for example `10.77.0.131:5003/prod:0123456789abcdef`.
The password lives only in the 0600 auth file and is blanked out of every error text.
Python 3.12, standard library only.
"""
import base64
import hashlib
import http.client
import json
import os
import ssl
import subprocess

from nexus import NexusError
from registry import COPY_TIMEOUT, DIGEST_RE, TIMEOUT

AUTHFILE = "auth.json"
CA_NAME = "ca.crt"  # the name skopeo and this module both read inside the cert dir
HEAD_TIMEOUT = 120  # seconds, for one blob HEAD
DOCKER_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
IMAGE_TYPES = (DOCKER_MANIFEST, OCI_MANIFEST)
# What skopeo says when the image is simply not there. Anything else is a fault.
# `list-tags` prints the registry's NAME_UNKNOWN message without the code, so the message is
# listed too (approve job 716, 2026-11-29).
NOT_FOUND = ("manifest unknown", "name unknown", "repository name not known to registry", "statuscode: 404")


class VerifyError(Exception):
    """The image in approved-docker is not the one that was promised. `code` says how."""

    def __init__(self, code, message):
        super().__init__("%s %s" % (code, message))
        self.code = code


def write_authfile(workdir, hosts, user, password):
    """Write `<workdir>/auth.json` with mode 0600 and return its path.

    The file holds one entry per host, so one file serves quarantine and approved. It is
    created exclusively, so a second call in the same workdir fails instead of widening a file.
    """
    token = base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
    path = os.path.join(workdir, AUTHFILE)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"auths": {host: {"auth": token} for host in hosts}}, f)
    return path


def _auths(authfile):
    with open(authfile, encoding="utf-8") as f:
        return json.load(f)["auths"]


def _redact(text, authfile):
    """Blank out the password, the token and `user:password` wherever the text holds them."""
    try:
        tokens = {entry["auth"] for entry in _auths(authfile).values()}
    except (OSError, ValueError, KeyError, TypeError):
        tokens = set()
    secrets = set(tokens)
    for token in tokens:
        try:
            pair = base64.b64decode(token).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        secrets.add(pair)
        secrets.add(pair.split(":", 1)[-1])
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            text = text.replace(secret, "***")
    return text


def _skopeo(argv, authfile, run, timeout, env=None):
    """Run skopeo. Returns (exit code, stdout, redacted stderr); the caller reads the code.

    `env` is the child's whole environment. Without it the child inherits the job's.
    """
    try:
        p = run(argv, capture_output=True, timeout=timeout, **({"env": env} if env is not None else {}))
    except subprocess.TimeoutExpired:
        raise NexusError("skopeo %s: no answer after %s seconds" % (argv[1], timeout))
    except OSError as err:
        raise NexusError("skopeo %s could not run (%s)" % (argv[1], type(err).__name__))
    stderr = _redact((p.stderr or b"").decode("utf-8", "replace"), authfile).strip()[:500]
    return p.returncode, p.stdout, stderr


def _fail(argv, code, stderr):
    return NexusError("skopeo %s failed (exit %d): %s" % (argv[1], code, stderr))


def copy(src_ref, dest_ref, authfile, certdir, run=subprocess.run, policy=None):
    """Copy the image at `src_ref` to `dest_ref`, keeping its digest.

    `policy` is a trust policy file; skopeo needs one to run where there is no system policy.
    A skopeo failure, including a refused overwrite, is a NexusError.
    """
    pol = ["--policy", policy] if policy else []
    certs = ["--src-cert-dir", certdir, "--dest-cert-dir", certdir] if certdir else []
    argv = ["skopeo", "copy", *pol, "--preserve-digests", "--authfile", authfile, *certs,
            "docker://" + src_ref, "docker://" + dest_ref]
    code, _out, stderr = _skopeo(argv, authfile, run, COPY_TIMEOUT)
    if code != 0:
        raise _fail(argv, code, stderr)


def inspect_raw(ref, authfile, certdir, run, env=None):
    """(manifest bytes, or None when the registry says the image is not there)."""
    certs = ["--cert-dir", certdir] if certdir else []
    argv = ["skopeo", "inspect", "--raw", "--authfile", authfile, *certs, "docker://" + ref]
    code, out, stderr = _skopeo(argv, authfile, run, TIMEOUT, env)
    if code == 0:
        return out
    if any(marker in stderr.lower() for marker in NOT_FOUND):
        return None
    raise _fail(argv, code, stderr)


def list_tags(repo_ref, authfile, certdir, run, env=None):
    """The tags of `host/name` (no tag, no digest), or [] when the registry says the repository is not there."""
    certs = ["--cert-dir", certdir] if certdir else []
    argv = ["skopeo", "list-tags", "--authfile", authfile, *certs, "docker://" + repo_ref]
    code, out, stderr = _skopeo(argv, authfile, run, TIMEOUT, env)
    if code == 0:
        try:
            tags = json.loads(out).get("Tags")
        except (ValueError, AttributeError):
            raise NexusError("skopeo list-tags: the answer is not a tag list")
        if tags is None:
            return []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise NexusError("skopeo list-tags: the answer is not a tag list")
        return tags
    if any(marker in stderr.lower() for marker in NOT_FOUND):
        return []
    raise _fail(argv, code, stderr)


def _split_ref(ref_by_digest, digest):
    """(host, repository name) of a `host/name@digest` ref. A ref for another digest is a ValueError."""
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ValueError("not a sha256 digest")
    name_part, sep, tail = ref_by_digest.rpartition("@")
    if not sep or tail != digest:
        raise ValueError("the ref does not end in @" + digest)
    host, slash, name = name_part.partition("/")
    if not slash or not name:
        raise ValueError("the ref has no host or no repository name")
    return host, name


def _blob_digests(manifest):
    """The config digest, then each layer digest, once each. Anything but an image manifest raises."""
    try:
        doc = json.loads(manifest)
    except ValueError:
        raise VerifyError("READBACK_MISMATCH", "the stored manifest is not JSON")
    if not isinstance(doc, dict):
        raise VerifyError("READBACK_MISMATCH", "the stored manifest is not a JSON object")
    if "manifests" in doc or doc.get("mediaType", OCI_MANIFEST) not in IMAGE_TYPES:
        # A manifest list or OCI index. The intake stores platform manifests only.
        raise VerifyError("READBACK_MISMATCH", "the stored manifest is not a single-platform image")
    config, layers = doc.get("config"), doc.get("layers")
    if doc.get("schemaVersion") != 2 or not isinstance(config, dict) or not isinstance(layers, list):
        raise VerifyError("READBACK_MISMATCH", "the stored manifest has no config and layers")
    found = []
    for item in [config, *layers]:
        d = item.get("digest") if isinstance(item, dict) else None
        if not isinstance(d, str) or not DIGEST_RE.fullmatch(d):
            raise VerifyError("READBACK_MISMATCH", "the stored manifest holds a bad blob digest")
        if d not in found:
            found.append(d)
    return found


def _connector(certdir):
    ctx = ssl.create_default_context(cafile=os.path.join(certdir, CA_NAME) if certdir else None)

    def connect(host, port):
        return http.client.HTTPSConnection(host, port, context=ctx, timeout=HEAD_TIMEOUT)
    return connect


def _head_blob(connect, host, auth, name, digest):
    """True if the registry has the blob, False on a 404. Any other answer is a NexusError."""
    target = "/v2/%s/blobs/%s" % (name, digest)
    hostname, _, port = host.partition(":")
    conn = None
    try:
        conn = connect(hostname, int(port) if port else 443)
        conn.putrequest("HEAD", target, skip_accept_encoding=True)
        conn.putheader("Authorization", "Basic " + auth)
        conn.endheaders()
        resp = conn.getresponse()
        status = resp.status
        resp.read()
    except (OSError, ValueError, http.client.HTTPException) as err:
        raise NexusError("HEAD %s: the request failed (%s)" % (target, type(err).__name__))
    finally:
        if conn is not None:
            conn.close()
    if status == 404:
        return False
    if status != 200:
        raise NexusError("HEAD %s: the registry answered %d" % (target, status))
    return True


def _verify_manifest(raw, host, name, digest, authfile, certdir, connect):
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    if actual != digest:
        raise VerifyError("HASH_MISMATCH", "expected %s, the stored manifest hashes to %s" % (digest, actual))
    blobs = _blob_digests(raw)
    try:
        auth = _auths(authfile)[host]["auth"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("the auth file has no entry for " + host)
    connect = connect or _connector(certdir)
    for blob in blobs:
        if not _head_blob(connect, host, auth, name, blob):
            raise VerifyError("READBACK_MISMATCH", "blob %s is missing from %s" % (blob, name))
    return blobs


def verify(ref_by_digest, digest, authfile, certdir, run=subprocess.run, connect=None):
    """Read the manifest back and check it. Returns the blob digests, each found by HEAD.

    The raw manifest must hash to `digest` (HASH_MISMATCH otherwise). It must be a Docker v2
    or OCI image manifest; a manifest list or OCI index is READBACK_MISMATCH. A blob that
    answers 404 is READBACK_MISMATCH too. A manifest that is not there at all raises
    NexusError, like any other fault. `connect(host, port)` is for tests.
    """
    host, name = _split_ref(ref_by_digest, digest)
    raw = inspect_raw(ref_by_digest, authfile, certdir, run)
    if raw is None:
        raise NexusError("skopeo inspect: %s is not in the registry" % ref_by_digest)
    return _verify_manifest(raw, host, name, digest, authfile, certdir, connect)


def present(ref_by_digest, digest, authfile, certdir, run=subprocess.run, connect=None):
    """True if the image is in approved-docker and verifies. False on a clean "not found".

    An image that is there but fails the check raises VerifyError. Any other fault raises
    NexusError. Both mean the caller must not call the item approved.
    """
    host, name = _split_ref(ref_by_digest, digest)
    raw = inspect_raw(ref_by_digest, authfile, certdir, run)
    if raw is None:
        return False
    _verify_manifest(raw, host, name, digest, authfile, certdir, connect)
    return True
