"""Pure checks for the intake job (story P1-F3-S2).

The job reads a sealed drop from Nexus's intake-raw and loads it into quarantine only
if the whole drop passes. Each check here raises Reject with a code; none of them does
I/O except full_check, which hashes local files. Python 3.12, standard library only.

Codes: BAD_SUMS_LINE, DUPLICATE_LISTED, EMPTY_SUMS, BAD_PATH (parse_sums);
DUPLICATE_ASSET, MISSING_FILE, HASH_MISMATCH, UNLISTED_FILE, ARRIVED_AFTER_SEAL,
WRONG_SOURCE, UNLOGGED_UPLOAD (quick_check); MISSING_FILE, HASH_MISMATCH, UNLISTED_FILE, DIGEST_MISMATCH (full_check);
BAD_LAYOUT, NO_DROP_PATH, DROP_PATH_MISSING, IMAGE_INCOMPLETE, UNCOVERED_FILE,
DOUBLY_COVERED_FILE (check_coverage); EVIDENCE_TOO_LARGE, EVIDENCE_MISMATCH (check_evidence); IMAGE_INCOMPLETE (check_images, which reads
each image's own index.json and manifests); ARCHIVES_MISSING, ARCHIVE_MISSING, ARCHIVE_UNLISTED,
ARCHIVE_MISMATCH (check_archives, for ocp records).
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import digests as _digests

SUMS = "SHA256SUMS"
BLOCK = 1024 * 1024


class Reject(Exception):
    """A verdict on a drop, not a fault. `paths` names the offending files."""

    def __init__(self, code, message, paths=(), detail=None):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message
        self.paths = list(paths)
        self.detail = detail


@dataclass(frozen=True)
class Asset:
    path: str       # full path in the repository, no leading "/"
    sha256: str
    size: int
    created: datetime  # aware UTC
    id: str


_TIME = re.compile(r"^(.*?T[0-9:]+)(?:\.([0-9]+))?(Z|[+-][0-9:]+)?$")


def parse_time(s):
    """ISO time with Z, an offset or fractional seconds (any digits) -> aware UTC."""
    m = _TIME.match(s.strip())
    if not m:
        raise ValueError("bad time: %r" % s)
    base, frac, zone = m.groups()
    text = base + ("." + frac[:6].ljust(6, "0") if frac else "")
    if zone is None or zone == "Z":
        zone = "+00:00"
    dt = datetime.fromisoformat(text + zone)
    return dt.astimezone(timezone.utc)


_LINE = re.compile(r"^([0-9a-f]{64})  (.*)$")


def _bad_path(p):
    if p == "" or p == SUMS or p.startswith("/") or "\\" in p:
        return True
    return any(seg in ("", ".", "..") for seg in p.split("/"))


def parse_sums(text):
    """sha256sum text -> [(path, sha256)] in file order."""
    out = []
    seen = set()
    dups = []
    for line in text.splitlines():
        if line == "":
            continue
        m = _LINE.match(line)
        if not m:
            raise Reject("BAD_SUMS_LINE", "a line in SHA256SUMS is not 'hash  path'")
        sha, path = m.group(1), m.group(2)
        if _bad_path(path):
            raise Reject("BAD_PATH", "a listed path is not allowed", [path])
        if path in seen:
            if path not in dups:
                dups.append(path)
        seen.add(path)
        out.append((path, sha))
    if not out:
        raise Reject("EMPTY_SUMS", "SHA256SUMS lists no files")
    if dups:
        raise Reject("DUPLICATE_LISTED", "a path is listed more than once", sorted(dups))
    parents = set()
    for path in seen:
        parts = path.split("/")
        parents.update("/".join(parts[:i]) for i in range(1, len(parts)))
    clash = sorted(seen & parents)
    if clash:  # a file and a folder cannot share a name on disk
        raise Reject("BAD_PATH", "a listed path is also a folder of another listed path", clash)
    return out


def _requests(summary):
    return summary.get("requests") or []


def _ok(r):
    s = r.get("status")
    return isinstance(s, int) and 200 <= s < 300


def accepted_sources(summary):
    """IP -> count of accepted (2xx) PUTs."""
    out = {}
    for r in _requests(summary):
        if r.get("method") == "PUT" and _ok(r):
            out[r.get("ip")] = out.get(r.get("ip"), 0) + 1
    return out


def refused_count(summary):
    """How many requests got a non-2xx answer. Only counted, never trusted."""
    return sum(1 for r in _requests(summary) if not _ok(r))


def sums_logged(summary):
    return any(r.get("method") == "PUT" and _ok(r) and r.get("path") == SUMS
               for r in _requests(summary))


def quick_check(drop, assets, listed, summary, sources):
    """Compare Nexus's own asset list and checksums with SHA256SUMS. No download."""
    prefix = drop + "/"
    have = {}
    sums_asset = None
    seen = set()
    dup = set()
    for a in assets:
        if not a.path.startswith(prefix):
            continue
        rel = a.path[len(prefix):]
        if rel in seen:
            dup.add(rel)
        seen.add(rel)
        if rel == SUMS:
            sums_asset = a
        else:
            have[rel] = a
    if dup:
        raise Reject("DUPLICATE_ASSET", "a path has more than one asset", sorted(dup))
    if sums_asset is None:
        raise Reject("MISSING_FILE", "SHA256SUMS is not in the drop", [SUMS])
    want = dict(listed)
    missing = sorted(set(want) - set(have))
    if missing:
        raise Reject("MISSING_FILE", "listed files are not in the drop", missing)
    bad = sorted(p for p in want if have[p].sha256 != want[p])
    if bad:
        raise Reject("HASH_MISMATCH", "files do not match their listed hash", bad,
                     {p: {"listed": want[p], "actual": have[p].sha256} for p in bad})
    unlisted = sorted(set(have) - set(want))
    if unlisted:
        raise Reject("UNLISTED_FILE", "files in the drop are not listed", unlisted)
    late = sorted(p for p, a in have.items() if a.created > sums_asset.created)
    if late:
        raise Reject("ARRIVED_AFTER_SEAL", "files arrived after SHA256SUMS", late)
    wrong = sorted(ip for ip in accepted_sources(summary) if ip not in sources)
    if wrong:
        raise Reject("WRONG_SOURCE", "uploads were accepted from an unexpected source", wrong)
    # The source rule only sees uploads the log shows, so every file needs its own accepted PUT.
    # A refused retry (409) beside the 201 is fine.
    put_ok = {r.get("path") for r in _requests(summary) if r.get("method") == "PUT" and _ok(r)}
    unlogged = sorted(p for p in set(have) | {SUMS} if p not in put_ok)
    if unlogged:
        raise Reject("UNLOGGED_UPLOAD", "files have no accepted upload in the gateway log", unlogged)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(BLOCK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def full_check(root, listed, want=None):
    """Hash every file under root and compare with SHA256SUMS.

    `want` is {drop_path: digests} from records that carry extra digests (sha384, sha512). Each file is
    read once, for SHA-256 and the extras together. A want path that SHA256SUMS does not list, or an
    extra digest that differs, is DIGEST_MISMATCH. The SHA-256 check comes first, so a drop without
    `want` behaves as before.
    """
    want = want or {}
    on_disk = set()
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if rel != SUMS:
                on_disk.add(rel)
    sums = dict(listed)
    missing = sorted(set(sums) - on_disk)
    if missing:
        raise Reject("MISSING_FILE", "listed files are not on disk", missing)
    actual, extra = {}, {}
    for p in sums:
        got = _digests.hash_file(os.path.join(root, *p.split("/")), list(want.get(p, {})))
        actual[p] = got.pop("sha256")
        extra[p] = got
    bad = sorted(p for p in sums if actual[p] != sums[p])
    if bad:
        raise Reject("HASH_MISMATCH", "files do not match their listed hash", bad,
                     {p: {"listed": sums[p], "actual": actual[p]} for p in bad})
    unlisted = sorted(on_disk - set(sums))
    if unlisted:
        raise Reject("UNLISTED_FILE", "files on disk are not listed", unlisted)
    unlisted_want = sorted(set(want) - set(sums))
    if unlisted_want:
        raise Reject("DIGEST_MISMATCH", "records carry digests for files the drop does not list", unlisted_want)
    off = sorted(p for p in want if any(extra[p][n] != v for n, v in want[p].items()))
    if off:
        raise Reject("DIGEST_MISMATCH", "files do not match the extra digests in their records", off,
                     {p: {n: {"listed": v, "actual": extra[p][n]} for n, v in want[p].items() if extra[p][n] != v}
                      for p in off})


def check_coverage(paths, records):
    """Each content file has exactly one record whose drop_path is that file or a folder above it.

    An image record also needs oci-layout, index.json and a blob for each digest it names.
    The layout is closed: every path is under content/, records/ or evidence/. The caller passes every
    records/ file it found, parsed; a records/ path with no entry in `records` is rejected.
    """
    bad_layout = sorted(p for p in paths if not p.startswith(("content/", "records/", "evidence/")))
    if bad_layout:
        raise Reject("BAD_LAYOUT", "files are outside content/, records/ and evidence/", bad_layout)
    exists = set()
    for p in paths:
        parts = p.split("/")
        exists.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    no_path = sorted(p for p in paths if p.startswith("records/") and p not in records)
    missing, incomplete = [], []
    owners = {}
    for rp in sorted(records):
        rec = records[rp]
        dpath = rec.get("drop_path") if isinstance(rec, dict) else None
        if not dpath or not isinstance(dpath, str):
            if rp not in no_path:
                no_path.append(rp)
            continue
        if dpath not in exists:
            missing.append(rp)
        owners[dpath] = owners.get(dpath, 0) + 1
        if rec.get("ecosystem") == "oci":
            need = [dpath + "/oci-layout", dpath + "/index.json"]
            bad = False
            for item in rec.get("content") or []:
                digest = item.get("digest") if isinstance(item, dict) else None
                if not isinstance(digest, str) or not digest:
                    bad = True
                    continue
                need.append("%s/blobs/sha256/%s" % (dpath, digest.split(":", 1)[-1]))
            if bad or any(n not in paths for n in need):
                incomplete.append(rp)
    uncovered, doubly = [], []
    for p in sorted(paths):
        if not p.startswith(("content/", "evidence/")):
            continue
        parts = p.split("/")
        n = sum(owners.get("/".join(parts[:i]), 0) for i in range(1, len(parts) + 1))
        if n == 0:
            uncovered.append(p)
        elif n > 1:
            doubly.append(p)
    if no_path:
        raise Reject("NO_DROP_PATH", "records have no drop_path", no_path)
    if missing:
        raise Reject("DROP_PATH_MISSING", "records point at paths that are not in the drop", missing)
    if incomplete:
        raise Reject("IMAGE_INCOMPLETE", "images are missing layout files or blobs", incomplete)
    if uncovered:
        raise Reject("UNCOVERED_FILE", "content and evidence files have no record", uncovered)
    if doubly:
        raise Reject("DOUBLY_COVERED_FILE", "content and evidence files have more than one record", doubly)


# Evidence is KiB-sized (keys, signatures, index manifests). A bigger file is not evidence, and the
# job reads it into memory when vetting re-checks it.
MAX_EVIDENCE_BYTES = 1 << 20

_EVIDENCE_FILES = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
                   "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc",
                   "gpg-metadata-key": "gpg-metadata-key.asc"}


def check_evidence(listed, records, root):
    """Each evidence record names one file, in its own folder, under the name its role has.

    The DMZ is untrusted, so this repeats the ties the acquire job's drop check makes. Vetting
    finds evidence by role and path; a file filed under the wrong role, folder or product would
    make it check the wrong bytes. Only oci and rpm carry evidence. The record's digest must be
    the hash SHA256SUMS lists for the file, and its size must be the file's size under `root`
    (the checked copy). An oci evidence folder is `<product_id>--<16 hex>`. It must belong to an
    oci image record of that product in the same drop, so orphan evidence is refused. rpm has no
    such tie, because the DMZ can write a key record in a run where a package failed. A record of
    any other ecosystem may not point into evidence/ at all, or it would own an evidence file with
    no tie. An evidence file over 1 MiB is refused first, as EVIDENCE_TOO_LARGE. Run it after
    check_coverage, which has proved each drop_path exists.
    """
    sums = dict(listed)
    large = []
    for path, _sha in listed:
        if path.startswith("evidence/"):
            try:
                if os.path.getsize(os.path.join(root, *path.split("/"))) > MAX_EVIDENCE_BYTES:
                    large.append(path)
            except OSError:
                pass   # a file that is not there is the records' problem, found below
    if large:
        raise Reject("EVIDENCE_TOO_LARGE", "evidence files are over %d bytes" % MAX_EVIDENCE_BYTES, sorted(large))
    bad = []
    # (product_id, drop_path) of each oci image record, for the orphan check below
    # Only str pairs: a list or dict value is not hashable, and other checks give those records their own code
    images = {(r["product_id"], r["drop_path"]) for r in records.values()
              if isinstance(r, dict) and r.get("ecosystem") == "oci"
              and isinstance(r.get("product_id"), str) and isinstance(r.get("drop_path"), str)}
    for rp in sorted(records):
        rec = records[rp]
        if not isinstance(rec, dict):
            continue
        if rec.get("ecosystem") != "evidence":
            dp = rec.get("drop_path")
            if isinstance(dp, str) and (dp == "evidence" or dp.startswith("evidence/")):
                bad.append(rp)
            continue
        dpath, role, eco, pid = (rec.get("drop_path"), rec.get("evidence_role"),
                                 rec.get("evidence_for"), rec.get("product_id"))
        want = _EVIDENCE_FILES.get(role) if isinstance(role, str) else None
        parts = dpath.split("/") if isinstance(dpath, str) else []
        ok = (want is not None and eco in ("oci", "rpm") and isinstance(pid, str) and pid != ""
              and len(parts) == 4 and parts[0] == "evidence" and parts[1] == eco and parts[3] == want
              and (parts[2] == pid if eco == "rpm" else
                   (re.fullmatch(re.escape(pid) + "--[0-9a-f]{16}", parts[2]) is not None
                    and (pid, "content/oci/" + parts[2]) in images))
              and dpath in sums and rec.get("digest") == "sha256:" + sums[dpath])
        if ok:
            size = rec.get("size_bytes")
            ok = (isinstance(size, int) and not isinstance(size, bool)
                  and size == os.path.getsize(os.path.join(root, *dpath.split("/"))))
        if not ok:
            bad.append(rp)
    if bad:
        raise Reject("EVIDENCE_MISMATCH", "evidence records do not match their files", bad)


_ARCHIVE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _named_archives(rec):
    """{name: (sha256, size)} from an ocp record's archives, or None if the list is absent or malformed."""
    archives = rec.get("archives")
    if not isinstance(archives, list):
        return None
    named = {}
    for a in archives:
        if not (isinstance(a, dict) and isinstance(a.get("name"), str) and _ARCHIVE_NAME.fullmatch(a["name"])
                and isinstance(a.get("sha256"), str) and _HEX64.fullmatch(a["sha256"])
                and isinstance(a.get("size_bytes"), int) and not isinstance(a["size_bytes"], bool)
                and a["size_bytes"] >= 0 and a["name"] not in named):
            return None
        named[a["name"]] = (a["sha256"], a["size_bytes"])
    return named or None


def check_archives(listed, records, root):
    """Each ocp record names its tar files; the files under its drop_path must be exactly those.

    Run after full_check, which already proved each file matches its SHA256SUMS hash, so the
    hash compared here is the listed one: no second pass over GiBs. Size comes from the file.
    Run it after check_coverage, which has made sure each ocp record has a drop_path in the drop.
    """
    sums = dict(listed)
    missing, unlisted, mismatch, no_list = [], [], [], []
    for rp in sorted(records):
        rec = records[rp]
        if not (isinstance(rec, dict) and rec.get("ecosystem") == "ocp"
                and isinstance(rec.get("drop_path"), str) and rec["drop_path"]):
            continue
        named = _named_archives(rec)
        if named is None:
            no_list.append(rp)
            continue
        prefix = rec["drop_path"] + "/"
        have = {p[len(prefix):]: p for p in sums if p.startswith(prefix)}
        missing += [prefix + n for n in sorted(set(named) - set(have))]
        unlisted += [prefix + n for n in sorted(set(have) - set(named))]
        for n in sorted(set(named) & set(have)):
            sha, size = named[n]
            if sums[have[n]] != sha or os.path.getsize(os.path.join(root, *have[n].split("/"))) != size:
                mismatch.append(have[n])
    if no_list:
        raise Reject("ARCHIVES_MISSING", "ocp records have no usable archives list", no_list)
    if missing:
        raise Reject("ARCHIVE_MISSING", "files named by an ocp record are not in the drop", missing)
    if unlisted:
        raise Reject("ARCHIVE_UNLISTED", "files under an ocp record's folder are not named by it", unlisted)
    if mismatch:
        raise Reject("ARCHIVE_MISMATCH", "files differ from the sha256 or size in their ocp record", mismatch)


_BLOB = re.compile(r"^sha256:([0-9a-f]{64})$")


def _read_json(root, rel):
    try:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def check_images(paths, records, root):
    """Each image's own index.json and manifests must be whole, so a push cannot fail later.

    Reads the checked local copy under `root`. Every manifest in index.json needs a ref name
    annotation; its config and layer blobs (and any child manifests) must be in the drop.
    """
    bad = []
    for rp, rec in sorted(records.items()):
        if not (isinstance(rec, dict) and rec.get("ecosystem") == "oci"
                and isinstance(rec.get("drop_path"), str) and rec["drop_path"]):
            continue
        base = rec["drop_path"]
        problems = set()

        def blob(digest):
            m = _BLOB.match(digest) if isinstance(digest, str) else None
            if not m:
                problems.add(base + "/index.json")
                return None
            rel = "%s/blobs/sha256/%s" % (base, m.group(1))
            if rel not in paths:
                problems.add(rel)
                return None
            return rel

        def walk(manifests, top, depth):
            if not isinstance(manifests, list) or depth > 4:
                problems.add(base + "/index.json")
                return
            for m in manifests:
                if not isinstance(m, dict):
                    problems.add(base + "/index.json")
                    continue
                ann = m.get("annotations")
                if top and not (isinstance(ann, dict) and isinstance(
                        ann.get("org.opencontainers.image.ref.name"), str)
                        and ann["org.opencontainers.image.ref.name"]):
                    problems.add(base + "/index.json")
                rel = blob(m.get("digest"))
                if rel is None:
                    continue
                doc = _read_json(root, rel)
                if not isinstance(doc, dict):
                    problems.add(rel)
                    continue
                if "manifests" in doc:
                    walk(doc["manifests"], False, depth + 1)
                    continue
                cfg = doc.get("config")
                blob(cfg.get("digest") if isinstance(cfg, dict) else None)
                layers = doc.get("layers")
                if not isinstance(layers, list):
                    problems.add(rel)
                    continue
                for layer in layers:
                    blob(layer.get("digest") if isinstance(layer, dict) else None)

        index = _read_json(root, base + "/index.json")
        if not isinstance(index, dict):
            problems.add(base + "/index.json")
        else:
            walk(index.get("manifests"), True, 0)
        bad.extend(sorted(problems))
    if bad:
        raise Reject("IMAGE_INCOMPLETE", "images are missing blobs or ref names", sorted(set(bad)))


def image_folders(records):
    """(drop_path, record) for each oci record, sorted by drop_path."""
    out = [(r.get("drop_path"), r) for r in records.values()
           if isinstance(r, dict) and r.get("ecosystem") == "oci" and r.get("drop_path")]
    return sorted(out, key=lambda t: t[0])
