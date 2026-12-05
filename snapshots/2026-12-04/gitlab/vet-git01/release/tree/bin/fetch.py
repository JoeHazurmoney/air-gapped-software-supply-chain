"""Fetch what a lock names from the approved store and check every byte (story P1-F6-S2).

The lock says what a bundle holds. This module reads those things back from Nexus and the registry,
and refuses anything that is not what the lock says:
- `fetch_file`: a file streams to disk with its SHA-256 computed on the way. A wrong hash or size is
  LOCK_STORE_MISMATCH, and the file is removed. The `.partial` folder around it stays for a person to read.
- `fetch_image`: skopeo copies the image by digest. The copy's own manifest is hashed again and must
  equal the lock's digest.
- `fetch_record`: the vetting record of an item. Its stored bytes must hash to the approved index's
  value, it must be about this item, and it must say the item may move (the F5-S1 rule below).
- `fetch_key`: the vendor's GPG key for an entry, from `approved-raw` only.

The job never writes to Nexus. Messages name paths and digests, never a password: the clients keep the
secret to themselves. Python 3.12, standard library only.

`decision_of` and `_promotable` are copied from `decision_of` and `promotable(record, "approve")` in
lab/seed/vetting/bin/promote.py at commit f87743f (story P1-F5-S1). The release job cannot import the
vetting folder. A later fix to the rule should be made in both files.
"""
import hashlib
import json
import os
import re

import nexus as nx
import oci
from build_errors import BuildError
from registry import DIGEST_RE

STORE_RAW = "approved-raw"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
DOCKER_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _mismatch(msg):
    return BuildError("LOCK_STORE_MISMATCH", msg)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _download_checked(nexus, repo, path, dest, sha256, size=None):
    """Stream repo/path to `dest`, hashing as it goes. A wrong hash or size removes `dest` and fails."""
    hasher = hashlib.sha256()
    nexus.download(repo, path, dest, hasher=hasher)
    got = hasher.hexdigest()
    if got != sha256:
        _remove(dest)
        raise _mismatch("%s/%s has sha256 %s, the lock says %s" % (repo, path, got, sha256))
    have = os.path.getsize(dest)
    if size is not None and have != size:
        _remove(dest)
        raise _mismatch("%s/%s has size %d, the lock says %s" % (repo, path, have, size))


def fetch_file(nexus, item, dest):
    """Fetch a lock row's file to `dest` and check its sha256 and size."""
    store = item["store"]
    _download_checked(nexus, store["repo"], store["path"], dest, item["sha256"], item["size"])


def image_form(raw_manifest):
    """"oci" or "docker-v2", from the manifest's bytes. Anything else is LOCK_STORE_MISMATCH.

    bootc manifests omit the top-level `mediaType`, so an OCI config media type decides then.
    """
    try:
        doc = json.loads(raw_manifest.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        raise _mismatch("the image manifest is not JSON")
    if not isinstance(doc, dict):
        raise _mismatch("the image manifest is not a JSON object")
    media = doc.get("mediaType")
    if media is None:
        config = doc.get("config")
        if isinstance(config, dict) and config.get("mediaType") == OCI_CONFIG:
            return "oci"
    elif media == OCI_MANIFEST:
        return "oci"
    elif media == DOCKER_MANIFEST:
        return "docker-v2"
    raise _mismatch("the image manifest has an unsupported media type (%s)" % (media,))


def fetch_image(registry, item, partial_root, catalog, form, policy, tmpdir):
    """Copy a lock row's image into the bundle. Returns its path relative to the bundle.

    The name is `images/<catalog>/<first 16 hex of the digest>.oci-archive.tar`, or `.dir.tar` for a
    Docker v2 image. The copy's manifest is hashed again and must equal the lock's digest. `tmpdir` is
    where skopeo stages blobs; the caller points it inside the `.partial` folder.
    """
    digest = item["digest"]
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ValueError("not a sha256 digest")
    if form not in ("oci", "docker-v2"):
        raise ValueError("form must be oci or docker-v2")
    suffix = "oci-archive.tar" if form == "oci" else "dir.tar"
    rel = "images/%s/%s.%s" % (catalog, digest[len("sha256:"):][:16], suffix)
    dest = os.path.join(partial_root, *rel.split("/"))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    registry.copy_archive(item["store"]["name"], digest, dest, form, policy, tmpdir)
    try:
        got = oci.manifest_digest(dest) if form == "oci" else oci.dir_manifest_digest(dest)
    except ValueError as err:
        _remove(dest)
        raise _mismatch("the copy of %s is not a usable image archive (%s)" % (digest, err))
    if got != digest:
        _remove(dest)
        raise _mismatch("the copy of %s has manifest digest %s" % (digest, got))
    return rel


def decision_of(record):
    """"auto", "approval" or "blocked". None for a record with no usable decision: it never promotes."""
    d = record.get("decision") if isinstance(record, dict) else None
    result = d.get("result") if isinstance(d, dict) else None
    return result if result in ("auto", "approval", "blocked") else None


def _promotable(record):
    """promotable(record, "approve"): the decision is auto or approval, and the verdict is passed
    (or not-checkable with an approval decision)."""
    decision, verdict = decision_of(record), record.get("verdict")
    if decision not in ("auto", "approval"):
        return False
    return verdict == "passed" or (verdict == "not-checkable" and decision == "approval")


def fetch_record(nexus, item, dest, index_sha256):
    """Fetch the vetting record of a lock row to `dest`, after checking it. Any failure is RECORD_MISMATCH.

    `index_sha256` is the approved index's `record.sha256` for this item. An image row has a `digest`
    and no `sha256`: the record's subject hash is the digest's hex, as the lock builder wrote it.
    """
    path = item.get("record")
    if not isinstance(path, str) or not path:
        raise BuildError("RECORD_MISMATCH", "the lock row has no record path")
    try:
        data = nexus.get(STORE_RAW, path)
    except nx.TooLarge:
        raise BuildError("RECORD_MISMATCH", "the record %s is too large to be a vetting record" % path)
    got = hashlib.sha256(data).hexdigest()
    if got != index_sha256:
        raise BuildError("RECORD_MISMATCH", "the record %s has sha256 %s, the approved index says %s"
                         % (path, got, index_sha256))
    try:
        record = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise BuildError("RECORD_MISMATCH", "the record %s is not JSON" % path)
    if not isinstance(record, dict):
        raise BuildError("RECORD_MISMATCH", "the record %s is not a JSON object" % path)
    want = item.get("sha256")
    if want is None and isinstance(item.get("digest"), str):
        want = item["digest"][len("sha256:"):]
    subject = record.get("subject")
    have = subject.get("sha256") if isinstance(subject, dict) else None
    if not isinstance(want, str) or not _HEX64.fullmatch(want) or have != want:
        raise BuildError("RECORD_MISMATCH", "the record %s is about %s, not about %s" % (path, have, want))
    if not _promotable(record):
        raise BuildError("RECORD_MISMATCH", "the record %s does not allow this item (verdict %s, decision %s)"
                         % (path, record.get("verdict"), decision_of(record)))
    with open(dest, "wb") as f:
        f.write(data)


def fetch_key(nexus, entry, dest_root):
    """Fetch an entry's GPG key to `raw/gpg-keys/<catalog>.asc` under `dest_root`. Returns that relative path."""
    key = entry["gpg_key"]
    store = key["store"]
    if store.get("repo") != STORE_RAW:
        raise _mismatch("the gpg key of %s is locked in repository %r, but approved files live in %s"
                        % (entry["catalog"], store.get("repo"), STORE_RAW))
    rel = "raw/gpg-keys/%s.asc" % entry["catalog"]
    dest = os.path.join(dest_root, *rel.split("/"))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    _download_checked(nexus, STORE_RAW, store["path"], dest, key["sha256"])
    return rel
