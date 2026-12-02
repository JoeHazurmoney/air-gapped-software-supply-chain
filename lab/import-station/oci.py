"""Read an OCI image archive (story P1-F6-S2).

The one reader of an OCI archive, a tar file in the OCI image layout: `index.json` at the top, and each
blob under `blobs/sha256/<hex>`. The bundle build uses it to check a copied image against the lock, and
the OpenShift step (Task 7) reuses it. `dir_manifest_digest` is the same check for skopeo's `dir:` form,
which has `manifest.json` and no `index.json`.

Every function takes the archive's path and raises ValueError for a bad archive: not a tar file, no
`index.json`, not one manifest, a blob that is missing or does not hash to its name. Nothing is
extracted to disk. Python 3.12, standard library only.
"""
import contextlib
import hashlib
import json
import re
import tarfile

_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
# The JSON files an archive holds are small. A larger one is not an image's index, manifest or config.
MAX_JSON_BYTES = 16 * 1024 * 1024


@contextlib.contextmanager
def _open(archive):
    try:
        tar = tarfile.open(archive, "r:")
    except (tarfile.TarError, OSError) as err:
        raise ValueError("%s is not a readable archive (%s)" % (archive, type(err).__name__))
    try:
        yield tar
    finally:
        tar.close()


def _member(tar, name):
    """The file `name` in the tar (a leading `./` is allowed). ValueError when it is not a regular file."""
    for candidate in (name, "./" + name):
        try:
            info = tar.getmember(candidate)
        except KeyError:
            continue
        if info.isfile():
            return info
    raise ValueError("the archive has no %s" % name)


def _read_member(tar, name):
    info = _member(tar, name)
    if info.size > MAX_JSON_BYTES:
        raise ValueError("%s in the archive is over %d bytes" % (name, MAX_JSON_BYTES))
    try:
        return tar.extractfile(info).read()
    except (tarfile.TarError, OSError) as err:
        raise ValueError("cannot read %s in the archive (%s)" % (name, type(err).__name__))


def _blob_name(digest):
    m = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    if not m:
        raise ValueError("not a sha256 digest")
    return "blobs/sha256/" + m.group(1)


def _json(data, what):
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("%s is not JSON" % what)
    if not isinstance(doc, dict):
        raise ValueError("%s is not a JSON object" % what)
    return doc


def _checked_blob(tar, digest, what):
    """The blob's bytes, after checking they hash to `digest`."""
    data = _read_member(tar, _blob_name(digest))
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("%s does not hash to its name %s" % (what, digest))
    return data


def _one_manifest_digest(tar):
    index = _json(_read_member(tar, "index.json"), "index.json")
    manifests = index.get("manifests")
    if not isinstance(manifests, list) or len(manifests) != 1 or not isinstance(manifests[0], dict):
        raise ValueError("index.json must name exactly one manifest")
    digest = manifests[0].get("digest")
    _blob_name(digest)  # the shape check
    return digest


def read_index(archive):
    with _open(archive) as tar:
        return _json(_read_member(tar, "index.json"), "index.json")


def read_manifest(archive):
    """The archive's one manifest. An index with more or fewer than one is refused."""
    with _open(archive) as tar:
        digest = _one_manifest_digest(tar)
        return _json(_checked_blob(tar, digest, "the manifest"), "the manifest")


def manifest_digest(archive):
    """`sha256:<hex>` of the one manifest's blob. The blob is hashed here; the index's word is not taken."""
    with _open(archive) as tar:
        digest = _one_manifest_digest(tar)
        _checked_blob(tar, digest, "the manifest")
        return digest


def read_config(archive):
    """The image config the manifest names (its `config.Labels` hold the bootc labels)."""
    with _open(archive) as tar:
        manifest = _json(_checked_blob(tar, _one_manifest_digest(tar), "the manifest"), "the manifest")
        config = manifest.get("config")
        digest = config.get("digest") if isinstance(config, dict) else None
        return _json(_checked_blob(tar, digest, "the config"), "the config")


@contextlib.contextmanager
def open_blob(archive, digest):
    """A binary file object for the blob `digest`. It is not hash-checked: the caller reads layers."""
    name = _blob_name(digest)
    with _open(archive) as tar:
        f = tar.extractfile(_member(tar, name))
        try:
            yield f
        finally:
            f.close()


def dir_manifest_digest(archive):
    """`sha256:<hex>` of `manifest.json`, for a tar of a skopeo `dir:` copy (a Docker v2 image)."""
    with _open(archive) as tar:
        return "sha256:" + hashlib.sha256(_read_member(tar, "manifest.json")).hexdigest()
