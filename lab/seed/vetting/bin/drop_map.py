"""Read a drop's map from quarantine-raw (story P1-F4-S1).

The intake leaves `drops/<drop>/` in quarantine-raw: `SHA256SUMS`, the `records/` files and
an `index.json`. This module turns them into one item per thing to vet. The records are
only a map of where things are. They never say whether something is good.

A map that changed since the intake wrote it is `MAP_CHANGED`: the drop gets a verdict.
A NexusError is a fault and passes through, so no verdict is written.
Python 3.12, standard library only.
"""
import hashlib
import json
import re
from dataclasses import dataclass, field

from nexus import NexusError, TooLarge

QRAW = "quarantine-raw"
ARAW = "approved-raw"  # the vetting identity may read it, never write it


def download_either(nexus, qpath, local, missing):
    """Download a file of a drop: quarantine-raw first, then approved-raw if quarantine says 404.

    Promotion moves a file and deletes the quarantine copy, and the approved copy has the same path.
    Only a 404 falls back. Any other Nexus fault raises. A 404 in both places raises `missing`
    (the caller's "no usable database" error). The caller still checks the SHA-256.
    """
    try:
        nexus.download(QRAW, qpath, local)
    except NexusError as err:
        if err.status != 404:
            raise
        try:
            nexus.download(ARAW, qpath, local)
        except NexusError as err2:
            if err2.status != 404:
                raise
            raise missing("%s is in neither %s nor %s; its database is not used"
                          % (qpath.rsplit("/", 1)[-1], QRAW, ARAW))


DROP = re.compile(r"^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp|catalog))?$")
SUMS = "SHA256SUMS"
_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
_QPATH = re.compile(r"^sha256/([0-9a-f]{64})/")
_IMAGE_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_IMAGE_PLATFORM = re.compile(r"[a-z0-9]+/[a-z0-9]+(/[a-z0-9]+)?")
MAX_UNCOVERED_SHOWN = 20  # paths named in the BAD_MAP detail; the paths are the DMZ's


class MapError(Exception):
    def __init__(self, code, message, paths=()):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message
        self.paths = list(paths)


@dataclass
class Item:
    path: str
    kind: str  # "file", "image" or "ocp"
    sha256: str | None = None
    qpath: str | None = None
    files: list = field(default_factory=list)  # ocp: (path, sha256, qpath) per archive
    images: list = field(default_factory=list)  # image: [{platform, digest, tag}]
    record: dict | None = None
    record_path: str | None = None
    product_id: str | None = None
    skipped: bool = False  # a re-vet found this file already promoted (#143): context only, never vetted
    prior_verdict: str | None = None  # a skipped file's verdict in the drop's earlier verdict, if the bytes match
    digests: dict | None = None  # extra digests (sha384, sha512) from the record, when its drop_path is this file


@dataclass
class DropMap:
    drop: str
    listed: dict
    records: dict
    index: dict
    items: list


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def get_capped(nexus, path):
    """The file's bytes. One over the size cap is BAD_MAP: a verdict, since the file is the DMZ's."""
    try:
        return nexus.get(QRAW, path)
    except TooLarge:
        raise MapError("BAD_MAP", "a file in the drop is over the size limit", [path])


def _pid(rec):
    """The record's product_id when it is a non-empty string, else None (it is only a label)."""
    pid = rec.get("product_id") if rec else None
    return pid if isinstance(pid, str) and pid else None


def _json(data, what):
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise MapError("BAD_MAP", "%s is not readable JSON" % what, [what])


def _under(path, folder):
    return path == folder or path.startswith(folder + "/")


def _record_for(records, path):
    """The record whose drop_path is `path` or a folder above it (the deepest wins)."""
    best = (None, None)
    for rpath, rec in records.items():
        dp = rec.get("drop_path")
        if rec.get("ecosystem") != "evidence" and isinstance(dp, str) and _under(path, dp):
            if best[1] is None or len(dp) > len(best[1]["drop_path"]):
                best = (rpath, rec)
    return best


def _build_items(listed, records, index):
    files, images = index.get("files", {}), index.get("images", {})
    items = []
    taken = set()
    for rpath, rec in sorted(records.items()):
        folder = rec.get("drop_path")
        if rec.get("ecosystem") != "ocp" or not isinstance(folder, str):
            continue
        members = sorted((p, listed[p], q) for p, q in files.items() if _under(p, folder))
        taken.update(m[0] for m in members)
        items.append(Item(folder, "ocp", files=members, record=rec, record_path=rpath,
                          product_id=_pid(rec)))
    for path, q in files.items():
        if path not in taken:
            rpath, rec = _record_for(records, path)
            # The record's extra digests belong to the file only when its drop_path is the file itself.
            extra = rec.get("digests") if rec and rec.get("drop_path") == path else None
            items.append(Item(path, "file", sha256=listed[path], qpath=q, record=rec, record_path=rpath,
                              product_id=_pid(rec), digests=extra))
    for path, imgs in images.items():
        rpath, rec = _record_for(records, path)
        items.append(Item(path, "image", images=imgs, record=rec, record_path=rpath,
                          product_id=_pid(rec)))
    return sorted(items, key=lambda i: i.path)


def _check_content_covered(listed, items):
    """Every content/ path in SHA256SUMS is in an item: a file, an ocp member or under an image folder."""
    covered = set()
    folders = []
    for item in items:
        if item.kind == "image":
            folders.append(item.path)
        elif item.kind == "ocp":
            covered.update(f[0] for f in item.files)
        else:
            covered.add(item.path)
    missing = sorted(p for p in listed if p.startswith("content/") and p not in covered
                     and not any(_under(p, f) for f in folders))
    if missing:
        message = "content files the index does not cover"
        if len(missing) > MAX_UNCOVERED_SHOWN:
            message += " (%d in all; the first %d are named)" % (len(missing), MAX_UNCOVERED_SHOWN)
        raise MapError("BAD_MAP", message, [p[:200] for p in missing[:MAX_UNCOVERED_SHOWN]])


def _check_items_well_formed(items):
    """An image item has digests and platforms of the right shape, none twice; an ocp item has an archive.

    The record is written per image digest (and per ocp folder), so these shapes are what keeps one
    record from overwriting another. The message names no DMZ value; the path says which item.
    """
    for item in items:  # sorted by path, so the first breach is the same every run
        problem = None
        if item.kind == "ocp" and not item.files:
            problem = "an ocp folder has no archive in the index"
        elif item.kind == "image":
            digests = [i.get("digest") for i in item.images]
            if not item.images:
                problem = "an image has no digest in the index"
            elif any(not isinstance(i.get("platform"), str) or not _IMAGE_PLATFORM.fullmatch(i["platform"])
                   for i in item.images):
                problem = "an image platform is missing or is not os/arch"
            elif any(not isinstance(d, str) or not _IMAGE_DIGEST.fullmatch(d) for d in digests):
                problem = "an image digest is not sha256:<64 hex digits>"
            elif len(set(digests)) != len(digests):
                problem = "an image lists one digest twice"
        if problem:
            raise MapError("BAD_MAP", problem, [item.path[:200]])


def read_drop(nexus, drop, sums_sha256):
    base = "drops/%s/" % drop
    raw = get_capped(nexus, base + SUMS)
    if _sha(raw) != sums_sha256:
        raise MapError("MAP_CHANGED", "SHA256SUMS is not the file the intake recorded", [SUMS])
    listed = {}
    for line in raw.decode("utf-8", "replace").splitlines():
        if line:
            m = _LINE.match(line)
            if not m:
                raise MapError("BAD_MAP", "a line in SHA256SUMS is not 'hash  path'", [SUMS])
            listed[m.group(2)] = m.group(1)
    records = {}
    for path in sorted(p for p in listed if p.startswith("records/") and p.endswith(".json")):
        data = get_capped(nexus, base + path)
        if _sha(data) != listed[path]:
            raise MapError("MAP_CHANGED", "a record's bytes differ from SHA256SUMS", [path])
        rec = _json(data, path)
        if not isinstance(rec, dict):
            raise MapError("BAD_MAP", "a record is not a JSON object", [path])
        records[path] = rec
    # head, not get: a missing index.json is a verdict, but a Nexus 404 on get is a fault.
    if not nexus.head(QRAW, base + "index.json"):
        raise MapError("BAD_MAP", "the drop has no index.json", ["index.json"])
    index = _json(get_capped(nexus, base + "index.json"), "index.json")
    if not isinstance(index, dict):
        raise MapError("BAD_MAP", "index.json is not a JSON object", ["index.json"])
    for section in ("files", "evidence", "images"):
        value = index.get(section, {})
        if not isinstance(value, dict):
            raise MapError("BAD_MAP", "index.json's %s is not an object" % section, ["index.json"])
        for path, q in value.items():
            if section == "images":
                if not isinstance(q, list) or not all(isinstance(i, dict) for i in q):
                    raise MapError("BAD_MAP", "an image entry in index.json is not a list of objects", [path])
                continue
            if not isinstance(q, str):
                raise MapError("BAD_MAP", "a stored path in index.json is not text", [path])
            if path not in listed:
                raise MapError("BAD_MAP", "index.json names a path SHA256SUMS does not list", [path])
            if section == "evidence":
                # The intake (#57) puts evidence beside the records, not under a hash: its bytes
                # are checked against SHA256SUMS when they are read (evidence.load).
                if not path.startswith("evidence/") or q != "drops/%s/%s" % (drop, path):
                    raise MapError("MAP_CHANGED", "an evidence file is not stored beside this drop's records", [path])
                continue
            m = _QPATH.match(q)
            if not m or m.group(1) != listed[path]:
                raise MapError("MAP_CHANGED", "a stored path's hash differs from SHA256SUMS", [path])
    items = _build_items(listed, records, index)
    _check_content_covered(listed, items)
    _check_items_well_formed(items)
    return DropMap(drop, listed, records, index, items)
