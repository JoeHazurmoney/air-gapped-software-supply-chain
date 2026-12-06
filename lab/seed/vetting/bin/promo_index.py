"""Index entries for the approved store (story P1-F5-S1, #142).

The promotion job keeps one JSON file for each approved hash in the `supply-chain/promotions`
project. This module only builds those files and their paths. It reads nothing, writes nothing
and calls no service, so the job decides when and where to commit them. The job validates every
entry against `catalog/schema/promotion-entry.schema.json` before it commits.

The record's own path on the vetting branch comes from `records.path_for`, so the path hash is
the one story S4 made. This module never hashes a path itself.
Python 3.12 and python3-jsonschema (through `records`). Standard library otherwise.
"""
import copy
import json
import re

import records

_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEX16 = re.compile(r"[0-9a-f]{16}")
# The same pattern as the `drop` definition in the promotion entry schema.
_DROP = re.compile(r"drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp))?")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
# Single-platform image manifests. A manifest list or OCI index is not one.
_IMAGE_TYPES = ("application/vnd.docker.distribution.manifest.v2+json", "application/vnd.oci.image.manifest.v1+json")


def _need(pattern, value, what):
    # The value is not echoed: it can come from a drop, which the DMZ wrote.
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("%s is not in the expected form" % what)
    return value


def entry_path(hex64):
    """Where an item's index entry goes: approved/sha256/<first two hex>/<hex>.json."""
    _need(_HEX64, hex64, "the sha256")
    return "approved/sha256/%s/%s.json" % (hex64[:2], hex64)


def refusal_path(hex64, drop, path_hash):
    """Where a refusal goes: refused/sha256/<xx>/<hex>/<drop>.<path-hash>.json.

    `path_hash` is the 16 hex digits in the record's own path (S4's `path_for`). A refusal is
    per drop and per item, like the approved record, so two refusals never share a file.
    """
    _need(_HEX64, hex64, "the sha256")
    _need(_DROP, drop, "the drop name")
    _need(_HEX16, path_hash, "the path hash")
    return "refused/sha256/%s/%s/%s.%s.json" % (hex64[:2], hex64, drop, path_hash)


def removal_path(hex64):
    """Where the record of a purge goes: removed/sha256/<first two hex>/<hex>.json (story P1-F5-S3, #239).

    One file for each hash, written before the quarantine copy is deleted. It says who removed the
    bytes and when, so a copy that is gone can be traced.
    """
    _need(_HEX64, hex64, "the sha256")
    return "removed/sha256/%s/%s.json" % (hex64[:2], hex64)


def _record_path(record):
    """The record's path on the vetting branch (S4)."""
    return records.path_for(record["drop"], record["subject"])


def record_location(record):
    """Where the approved copy of the record goes in approved-raw.

    That is records/sha256/<hex>/<drop>.<path-hash>.json. The path hash is the last part of
    S4's record path, so it is the same for the same item in the same drop.
    """
    sha, drop = record["subject"]["sha256"], record["drop"]
    path_hash = _record_path(record).rsplit("/", 1)[1][:-len(".json")]
    return "records/sha256/%s/%s.%s.json" % (sha, drop, path_hash)


def image_size(raw_manifest):
    """Bytes one image platform needs: the manifest, its config and its layers, each blob once.

    The sizes come from the manifest's own descriptors. It is the acquisition record's kind of total
    ("bytes stored"), but for one platform, and a blob listed twice in the manifest counts once. A manifest list, an OCI index, or a bad or missing size is a ValueError.
    """
    if not isinstance(raw_manifest, (bytes, bytearray)):  # a str's len() counts characters, not bytes
        raise ValueError("the manifest is not bytes")
    try:
        doc = json.loads(raw_manifest)
    except ValueError:
        raise ValueError("the manifest is not JSON")
    if not isinstance(doc, dict):
        raise ValueError("the manifest is not a JSON object")
    if "manifests" in doc or doc.get("mediaType", _IMAGE_TYPES[1]) not in _IMAGE_TYPES:
        raise ValueError("the manifest is not a single-platform image")
    config, layers = doc.get("config"), doc.get("layers")
    if not isinstance(config, dict) or not isinstance(layers, list):
        raise ValueError("the manifest has no config and layers")
    sizes = {}
    for blob in [config, *layers]:
        digest = blob.get("digest") if isinstance(blob, dict) else None
        size = blob.get("size") if isinstance(blob, dict) else None
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise ValueError("a blob in the manifest has a bad digest")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise ValueError("a blob in the manifest has a bad size")
        if sizes.setdefault(digest, size) != size:
            raise ValueError("the manifest gives one blob two sizes")
    return len(raw_manifest) + sum(sizes.values())


def _is_rpm(kind, approved):
    return kind == "file" and str(approved.get("path", "")).endswith(".rpm")


def new_entry(record, approved, record_loc, commit, run, *, size_bytes, gpg_key_sha256=None, promoted_at=None):
    """One index entry for an item the job has just promoted. The record must already hold `approval`.

    - `approved`: where the copy is. `{repository: "approved-raw", path}` for a file, or
      `{repository: "approved-docker", ref, tag}` for one image platform.
    - `record_loc`: `{path, sha256}` of the stored record (see `record_location`).
    - `commit`: the commit the vetting run pushed. `run`: the promotion run's `{project, id, url, job_id}`.
    - `size_bytes`: measured by the job. A file's size, or for an image `image_size(raw manifest)`.
    - `gpg_key_sha256`: RPMs only. The SHA-256 of the vendor key copied to approved-raw. The entry's
      key path is built from it, so the hash in the path and the hash beside it can't differ.
    - `promoted_at`: UTC. It defaults to the approval's time, which the job sets just before it commits.

    A missing key on an RPM, or a key on anything else, is a ValueError: the schema would refuse it later.
    """
    subject = record["subject"]
    kind = subject["kind"]
    rpm = _is_rpm(kind, approved)
    if rpm and gpg_key_sha256 is None:
        raise ValueError("an RPM entry needs the sha256 of its gpg key")
    if not rpm and gpg_key_sha256 is not None:
        raise ValueError("only an RPM entry carries a gpg key")
    entry = {
        "schema_version": 1,
        "sha256": subject["sha256"],
        "kind": kind,
        "product_id": record["product_id"],
        "size_bytes": size_bytes,
        "approved": copy.deepcopy(approved),
        "record": {"path": record_loc["path"], "sha256": record_loc["sha256"]},
        "vetting": {"drop": record["drop"], "record_path": _record_path(record), "commit": commit},
        "decision": copy.deepcopy(record["decision"]),
        "approval": copy.deepcopy(record["approval"]),
        "promoted_at": promoted_at if promoted_at is not None else record["approval"]["approved_at"],
        "pipeline": copy.deepcopy(run),
        "seen": [],
    }
    if kind == "image":
        entry["platform"] = subject["platform"]
    if rpm:
        _need(_HEX64, gpg_key_sha256, "the gpg key's sha256")
        entry["gpg_key"] = {"path": "sha256/%s/gpg-key.asc" % gpg_key_sha256, "sha256": gpg_key_sha256}
    return entry


def add_seen(entry, record, record_sha256, at):
    """A copy of `entry` that also lists this record's drop in `seen`.

    A drop is listed once per record. The first drop is already in `vetting`, so its own record
    is never added. A second call with the same record changes nothing, so a re-run is safe.
    """
    if record["subject"]["sha256"] != entry["sha256"]:
        raise ValueError("the record is about a different hash than the entry")
    out = copy.deepcopy(entry)
    path = _record_path(record)
    drop = record["drop"]
    known = [(out["vetting"]["drop"], out["vetting"]["record_path"])]
    known += [(s["drop"], s["record_path"]) for s in out["seen"]]
    if (drop, path) not in known:
        out["seen"].append({"drop": drop, "record_path": path, "record_sha256": record_sha256, "at": at})
    return out
