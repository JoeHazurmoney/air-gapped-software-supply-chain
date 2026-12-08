"""Check each item in a drop against its catalog entry (story P1-F4-S1).

The record's `product_id` only picks the entry. The check then binds the file to that entry:
a raw file must hash to the entry's own pin, so a wrong label is `rejected`, never `passed`.
Catalog feed entries (clamav-db, grype-db) are ecosystem `raw`, so a record's ecosystem must
equal its entry's. An item with no offline check is `not-checkable`, which is never promotable.
An item the catalog does not name, or names for another ecosystem, is `rejected` (story P1-F4-S3).
Every item's list ends with one `catalog-match` check (match.py).
Python 3.12, standard library only.
"""
import json
import os
import posixpath
from dataclasses import dataclass
from urllib.parse import urlparse

import check_oci
import check_ocp
import check_raw
import check_rpm
import digests as digest_lib
import match
import drop_map
from drop_map import QRAW, MapError
from nexus import NexusError
from verdict import Check, NOT_CHECKABLE


# A supporting file's role (the record's `metadata_type`) to the entry's source URLs that name it.
SUPPORTING_URLS = {"checksums": ("checksums_url",),
                   "checksums-signature": ("checksums_bundle_url", "checksums_signed_url"),
                   "listing": ("listing_url",)}


MAX_LISTING_BYTES = 1024 * 1024  # a vendor listing is a few hundred bytes


@dataclass
class Ctx:
    nexus: object
    tools: object
    registry: object  # the quarantine-registry reader (registry.Registry); None in tests that need none
    workdir: str
    dm: object  # the DropMap
    scan: object = None  # the run's scan.Scanning (story P1-F4-S2); None in tests that need none
    analyse: object = None  # the run's analyse.Analysing (story P1-F4-S5); None runs no SBOM or scan pass


def _skipped(ctx, qpath):
    """True when the file at this stored path is one a re-vet skipped because it is promoted (#143).

    A drop can hold thousands of files, so the skipped paths are found once per drop map and kept on it.
    The run marks skipped items before any check fetches a file, so the set is complete when it is made.
    """
    dm = getattr(ctx, "dm", None)
    if dm is None:
        return False
    found = getattr(dm, "_skipped_qpaths", None)
    if found is None:
        found = {i.qpath for i in dm.items if getattr(i, "skipped", False)}
        dm._skipped_qpaths = found
    return qpath in found


def _hash(local, item_path, digests):
    """(sha256, {alg: hex}) of a downloaded file, in one pass. Bad `digests` is MAP_CHANGED, and the file goes."""
    if digests is None:
        return check_raw.sha256_of(local), {}
    try:
        digest_lib.validate(digests)
    except digest_lib.DigestError:
        os.remove(local)
        raise MapError("MAP_CHANGED", "the record's extra digests are not usable", [item_path])
    got = digest_lib.hash_file(local, list(digests))
    return got.pop("sha256"), got


def _check_extras(local, item_path, digests, got):
    """Compare the extra digests with the ones just computed. A difference is MAP_CHANGED naming the algorithm."""
    for name, want in digests.items():
        if got[name] != want:
            os.remove(local)
            raise MapError("MAP_CHANGED", "the stored file's %s digest differs from its record" % name, [item_path])


def fetch(ctx, item_path, qpath, sha256, digests=None):
    """Download a quarantine file to the workdir; return its local path.

    `digests` (the item's extra digests) is checked too when it is not None, in the same pass as the
    SHA-256. Any value but None must be a good digest map: `{}`, a string or an unknown name is MAP_CHANGED.

    A file a re-vet skipped because it is promoted (#143) is read as context by the checks of other items
    (a repomd.xml, a vendor listing). Its quarantine copy is gone, so it comes from approved-raw at the same
    path, as the database pickers do (`drop_map.download_either`). That copy must hash to SHA256SUMS' value:
    if not, it is a fault, since the drop did not change but the approved copy is not what it should be.
    """
    local = os.path.join(ctx.workdir, sha256)
    if _skipped(ctx, qpath):
        drop_map.download_either(ctx.nexus, qpath, local,
                                 lambda message: NexusError(message, 404))
        got_sha, got = _hash(local, item_path, digests)
        if got_sha != sha256:
            os.remove(local)
            raise NexusError("the approved-raw copy of %s is not the file SHA256SUMS lists" % item_path)
        # SHA-256 passing proves this is the listed file, so a later extra mismatch means the record
        # disagrees with the drop: MAP_CHANGED, not the NexusError fault of a wrong approved copy.
        if digests is not None:
            _check_extras(local, item_path, digests, got)
        return local
    ctx.nexus.download(QRAW, qpath, local)
    got_sha, got = _hash(local, item_path, digests)
    if got_sha != sha256:
        os.remove(local)
        raise MapError("MAP_CHANGED", "the stored file's hash differs from SHA256SUMS", [item_path])
    if digests is not None:
        _check_extras(local, item_path, digests, got)
    return local


def _nc(name, code, detail):
    return [Check(name, NOT_CHECKABLE, code, detail)]


def _url_names(entry, role):
    """Base names of the entry's source URLs for a supporting-file role."""
    source = entry.get("source") or {}
    urls = [source.get(key) for key in SUPPORTING_URLS.get(role, ())]
    return [posixpath.basename(urlparse(u).path) for u in urls if isinstance(u, str) and u]


def _supporting_match(item, entry):
    """The file's name must be one the entry's source URLs give for its role."""
    name = posixpath.basename(item.path)
    role = item.record["metadata_type"]
    if not isinstance(role, str):  # a label from the DMZ: a list is no role, and cannot be a dict key
        return match.failed("NOT_IN_CATALOG", "the record's file role is not text")
    if name in _url_names(entry, role):
        return match.passed(item.product_id, "file-name", name, "%s is the entry's %s file" % (name, role))
    return match.failed("NOT_IN_CATALOG", "%s is not a %s file the entry names" % (name, role))


def _listing_checksum(raw):
    """The sha256 (lower case, hex) a vendor listing states, or None when it states none."""
    try:
        checksum = json.loads(raw.decode("utf-8")).get("checksum")
    except (ValueError, UnicodeDecodeError, AttributeError, TypeError, RecursionError):
        return None  # RecursionError: a listing nested too deep for json
    if not isinstance(checksum, str):
        return None
    checksum = checksum.strip().lower()
    return checksum[len("sha256:"):] if checksum.startswith("sha256:") else checksum


def _feed_match(item, entry, ctx, fetched):
    """The item's sha256 must equal the checksum in the drop's one listing file for this product."""
    dm = ctx.dm
    paths = [p for p, rec in (dm.records if dm else {}).items()
             if rec.get("product_id") == item.product_id and rec.get("metadata_type") == "listing"]
    files = [i for i in (dm.items if dm else []) if i.record_path in paths and i.kind == "file"]
    if len(paths) != 1 or len(files) != 1:
        return match.not_checkable("NO_LISTING", "the drop has %d listing files for %s, not one"
                                   % (len(paths), item.product_id))
    listing = files[0]
    # The archive is not re-hashed here: S2's stage fetch binds its bytes (checks.fetch faults with
    # MAP_CHANGED when the stored file differs from SHA256SUMS), so item.sha256 is its real hash.
    local = fetch(ctx, listing.path, listing.qpath, listing.sha256, listing.digests)
    fetched.append(local)
    with open(local, "rb") as f:
        raw = f.read(MAX_LISTING_BYTES + 1)  # the listing is DMZ bytes: read no more than the cap
    stated = _listing_checksum(raw) if len(raw) <= MAX_LISTING_BYTES else None
    if stated is None:
        return match.failed("NOT_IN_CATALOG", "the listing is not readable")
    if stated == item.sha256:
        return match.passed(item.product_id, "listing", item.sha256, "sha256 equals the checksum in the vendor listing")
    return match.failed("NOT_IN_CATALOG", "the listing says %s, the file is %s" % (stated, item.sha256))


def _raw(item, entry, ctx, fetched):
    method = (entry.get("verification") or {}).get("method")
    feed = (entry.get("source") or {}).get("feed")
    if method == "listing":
        nc = _nc("listing", "NO_OFFLINE_CHECK", "the catalog pins no hash and the vendor signs nothing")
        if feed and item.kind == "file":
            return nc + [_feed_match(item, entry, ctx, fetched)]
        return nc + [match.not_checkable("NO_OFFLINE_CHECK", "the catalog has no listing to compare with")]
    if (item.kind != "file" or method not in ("sha256", "vendor-signature")
            or (method == "vendor-signature" and feed != "clamav-cvd")):
        return _nc("method", "METHOD_NOT_SUPPORTED", "no check for %s on this item" % method)
    local = fetch(ctx, item.path, item.qpath, item.sha256, item.digests)
    fetched.append(local)
    if method == "sha256":
        sha = check_raw.check_sha256(local, entry)
        return [sha, match.from_check(sha, item.product_id, "sha256", check_raw.pin_of(entry))]
    name = os.path.basename(item.path)
    cvd = check_raw.check_cvd(local, name, entry, ctx.tools)
    if name in ((entry.get("source") or {}).get("files") or []):
        return [cvd, match.passed(item.product_id, "file-name", name, "%s is one of the entry's files" % name)]
    return [cvd, match.failed("NOT_IN_CATALOG", "%s is not one of the entry's files" % name)]


def _check_item(item, entries, ctx, fetched):
    rec = item.record
    entry = entries.get(item.product_id) if rec and item.product_id else None
    if entry is None:
        return [match.failed("NOT_IN_CATALOG", "the record names no product the catalog has")]
    if entry.get("ecosystem") != rec.get("ecosystem"):
        return [match.failed("WRONG_ECOSYSTEM", "the record says %s, the catalog entry says %s"
                             % (rec.get("ecosystem"), entry.get("ecosystem")))]
    eco = entry.get("ecosystem")
    if eco == "raw" and rec.get("metadata_type"):
        return (_nc("supporting-file", "SUPPORTING_FILE",
                    "a %s file; the product file's hash pin is the check" % rec["metadata_type"])
                + [_supporting_match(item, entry)])
    if eco == "raw":
        return _raw(item, entry, ctx, fetched)
    method = (entry.get("verification") or {}).get("method")
    if eco == "oci" and item.kind == "image" and method in ("digest", "cosign-key", "cosign-keyless"):
        return check_oci.check_image(item, entry, ctx)
    if eco == "ocp" and item.kind == "ocp" and method == "digest":
        return check_ocp.check_ocp(item, entry, ctx)
    return _nc("method", "METHOD_NOT_SUPPORTED", "no check yet for %s %s" % (eco, method))


def _is_rpm_item(item, entries):
    rec = item.record
    entry = entries.get(item.product_id) if rec and item.product_id else None
    return (entry is not None and item.kind == "file" and entry.get("ecosystem") == "rpm"
            and rec.get("ecosystem") == "rpm"
            and (entry.get("verification") or {}).get("method") == "gpg")


def check_group(product_id, items, entries, ctx):
    """Item path to its checks. Files fetched for the group are deleted when it is done.

    A skipped item (a re-vet found it promoted, #143) is in `items` as context only: the others may read it
    (a repomd.xml, a vendor listing). It gets no checks of its own and is not in the result.
    """
    fetched = []
    try:
        rpm = [i for i in items if _is_rpm_item(i, entries)]
        out = {}
        if any(not i.skipped for i in rpm):  # one product, so one entry, one key and one repo for the whole group
            out.update(check_rpm.check_rpm_group(rpm, entries[rpm[0].product_id], ctx))
        for item in items:
            if item.path not in out and not item.skipped:
                out[item.path] = _check_item(item, entries, ctx, fetched)
        for item in items:
            if item.skipped:
                out.pop(item.path, None)
        for path in out:
            out[path] = match.ensure(out[path])
        return out
    finally:
        for local in fetched:
            try:
                os.remove(local)
            except OSError:
                pass
