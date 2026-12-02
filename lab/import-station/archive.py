"""Read an image archive from a transfer bundle (story P1-F7-S2, #159).

Two forms are on the media, told apart by the file name:
- `<digest16>.oci-archive.tar`: a tar in the OCI image layout. `index.json` names one manifest, and each
  blob is under `blobs/sha256/<hex>`.
- `<digest16>.dir.tar`: a tar of a skopeo `dir:` copy, which is how a Docker v2 image is kept.
  It has `manifest.json`, `version` and the blobs, and no `index.json`.

The digest rules are copied from `oci.manifest_digest` and `oci.dir_manifest_digest` in
`lab/seed/release/bin/oci.py`. The import job can't import that folder, so a later fix to a rule
goes in both files.

A bad archive raises ValueError. Nothing is extracted except by `unpack_dir`. Python 3.12, standard
library only.
"""
import contextlib
import hashlib
import json
import os
import re
import tarfile

OCI_SUFFIX = ".oci-archive.tar"
DIR_SUFFIX = ".dir.tar"

_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
# The JSON files in an archive are small. A larger one is not an image's index or manifest.
MAX_JSON_BYTES = 16 * 1024 * 1024


def form_of(path):
    """`oci` or `docker-v2`, from the file name's end. ValueError for any other name."""
    name = os.path.basename(path)
    if name.endswith(OCI_SUFFIX):
        return "oci"
    if name.endswith(DIR_SUFFIX):
        return "docker-v2"
    raise ValueError("not an image archive name: %s" % name)


@contextlib.contextmanager
def _open(path):
    try:
        tar = tarfile.open(path, "r:")
    except (tarfile.TarError, OSError) as err:
        raise ValueError("not a readable archive (%s)" % type(err).__name__)
    try:
        yield tar
    finally:
        tar.close()


def _read_member(tar, name):
    """The bytes of the regular file `name` (a leading `./` is allowed)."""
    for candidate in (name, "./" + name):
        try:
            info = tar.getmember(candidate)
        except KeyError:
            continue
        if not info.isfile():
            continue
        if info.size > MAX_JSON_BYTES:
            raise ValueError("%s in the archive is over %d bytes" % (name, MAX_JSON_BYTES))
        try:
            return tar.extractfile(info).read()
        except (tarfile.TarError, OSError) as err:
            raise ValueError("cannot read %s in the archive (%s)" % (name, type(err).__name__))
    raise ValueError("the archive has no %s" % name)


def _oci_digest(tar):
    try:
        index = json.loads(_read_member(tar, "index.json").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("index.json is not JSON")
    manifests = index.get("manifests") if isinstance(index, dict) else None
    if not isinstance(manifests, list) or len(manifests) != 1 or not isinstance(manifests[0], dict):
        raise ValueError("index.json must name exactly one manifest")
    digest = manifests[0].get("digest")
    match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    if not match:
        raise ValueError("the manifest digest is not a sha256 digest")
    blob = _read_member(tar, "blobs/sha256/" + match.group(1))
    if "sha256:" + hashlib.sha256(blob).hexdigest() != digest:
        raise ValueError("the manifest does not hash to its name")
    return digest


def archive_digest(path):
    """The image's digest, worked out here and not taken from the archive's word.

    `oci`: the one manifest blob's digest, after hashing the blob.
    `docker-v2`: `sha256:` plus the hash of `manifest.json`, which is what a registry calls the digest.
    """
    form = form_of(path)
    with _open(path) as tar:
        if form == "oci":
            return _oci_digest(tar)
        return "sha256:" + hashlib.sha256(_read_member(tar, "manifest.json")).hexdigest()


def _safe_member_name(name):
    """The member's path parts, or ValueError. No absolute name, no `..`, no empty part, no control character."""
    if not name or name.startswith("/") or "\\" in name:
        raise ValueError("an unsafe name in the archive")
    parts = name.split("/")
    if parts[0] == ".":
        parts = parts[1:]
    if parts and parts[-1] == "":  # a folder name may end in a slash
        parts = parts[:-1]
    for part in parts:
        if part in ("", ".", "..") or any(ord(c) < 32 or ord(c) == 127 for c in part):
            raise ValueError("an unsafe name in the archive")
    return parts


def unpack_dir(path, dest):
    """Extract a `.dir.tar` to `dest`. Only regular files and folders are allowed.

    Every member is checked before the first byte is written, so a bad archive leaves `dest` as it was.
    A name that is absolute, has a `..` part, or has a control character is refused. So is a link, a
    device or anything else that is not a regular file or a folder. ValueError for all of them.
    """
    if form_of(path) != "docker-v2":
        raise ValueError("unpack_dir takes a %s file" % DIR_SUFFIX)
    with _open(path) as tar:
        try:
            members = tar.getmembers()
        except (tarfile.TarError, OSError) as err:
            raise ValueError("cannot read the archive (%s)" % type(err).__name__)
        plan = []
        for info in members:
            if not (info.isfile() or info.isdir()):
                raise ValueError("the archive holds something that is not a file or a folder")
            parts = _safe_member_name(info.name)
            if parts:
                plan.append((info, os.path.join(dest, *parts)))
        os.makedirs(dest, exist_ok=True)
        for info, target in plan:
            if info.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = tar.extractfile(info)
            try:
                with open(target, "wb") as out:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        out.write(chunk)
            finally:
                src.close()
