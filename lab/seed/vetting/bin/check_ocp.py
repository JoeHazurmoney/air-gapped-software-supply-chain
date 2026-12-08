"""Checks for `ocp` catalog entries: the oc-mirror archives of one drop (story P1-F4-S1).

Each archive is read member by member with `tarfile` and never unpacked, so a hostile name
cannot write anywhere. The checks run against the REVIEWED catalog entry, not the DMZ's record:
`blobs` (every blob hashes to its name), `manifests` (every revision has its blob),
`additional_images` (each digest the entry pins is a revision) and `packages` (each pinned
operator version is a bundle in oc-mirror's filtered catalog, and that bundle's image is a
revision). `catalog-match` (story P1-F4-S3) adds one rule: the archive's filtered catalogs are only
for packages the entry pins. A bad archive is a `failed` Check (a verdict). Too little disk is an OSError
(`NO_SPACE`), a fault: no verdict is written and the next run tries again.
Python 3.12, standard library only.
"""
import hashlib
import json
import os
import re
import shutil
import tarfile
import time
from dataclasses import dataclass, field

import checks
import match
from drop_map import QRAW
from verdict import Check, FAILED, NOT_CHECKABLE, PASSED

# Copied from lab/seed/dmz-acquire/bin/acquire_ocp.py, which this job cannot import: the member
# patterns, the size cap, `catalog_objects` and the package rule. Blobs are new here.
REVISION_RE = re.compile(r"^docker/registry/v2/repositories/(?P<repo>.+)/_manifests/revisions/sha256/(?P<hex>[0-9a-f]{64})/link$")
CATALOG_RE = re.compile(r"^working-dir/operator-catalogs/[^/]+/[0-9a-f]{64}/filtered-catalogs/[^/]+/"
                        r"catalog-config/(?P<pkg>[^/]+)/catalog\.json$")
BLOB_RE = re.compile(r"^docker/registry/v2/blobs/sha256/[0-9a-f]{2}/(?P<hex>[0-9a-f]{64})/data$")
DIGEST_RE = re.compile(r"@sha256:(?P<hex>[0-9a-f]{64})$")
MAX_CATALOG_BYTES = 16 << 20
MAX_CATALOGS_TOTAL = 256 << 20  # all catalog files held in memory together
MAX_MEMBERS = 1_000_000  # members in one archive
SCAN_SECONDS = 2 * 60 * 60  # wall-clock limit for the whole scan; a real 4.9 GiB drop takes minutes
BLOCK = 1 << 20
SPACE_FACTOR = 1.1  # free space needed, as a multiple of the archives' size
# An archive may hold filtered catalogs only for the operator packages the entry pins. Live AC6 may show
# that oc-mirror adds more (dependencies). Then set this False: extra packages are named, and pass.
EXTRA_PACKAGES_REJECT = True
MAX_NAMES_SHOWN = 10  # package names listed in one detail; the rest are counted

# These go on the item as `notes`, not as checks, so a good archive can still pass.
NOTES = (
    "The index digest can't be compared: oc-mirror rebuilds a filtered catalog.",
    "Bundle digests come from that filtered catalog, made in the DMZ; the catalog pins only the index.",
)


class ArchiveError(Exception):
    """An archive that cannot be read as an oc-mirror tar."""


@dataclass
class Scan:
    bad_blobs: list = field(default_factory=list)  # hex names of blobs whose bytes hash to something else
    blobs: set = field(default_factory=set)  # hex
    revisions: set = field(default_factory=set)  # (repo, hex)
    catalogs: dict = field(default_factory=dict)  # package -> [catalog.json bytes]


def _hash_member(tf, member, deadline):
    h, f = hashlib.sha256(), tf.extractfile(member)
    for block in iter(lambda: f.read(BLOCK), b""):
        h.update(block)
        if time.monotonic() > deadline:
            raise ArchiveError("the scan ran past its %d second limit" % SCAN_SECONDS)
    return h.hexdigest()


def scan(tar_paths):
    """Read every archive's members, in turn. Raises ArchiveError for a tar that cannot be read.

    A hostile archive must not stall or exhaust the job, so a sparse member (it reads as endless
    zeros), a member larger than its archive, too many members, too much catalog text, and a
    scan past its time limit are all ArchiveError. The content is at fault, not the host.
    """
    out = Scan()
    deadline = time.monotonic() + SCAN_SECONDS
    held = 0
    for path in tar_paths:
        name = os.path.basename(path)
        total = os.path.getsize(path)
        try:
            with tarfile.open(path, "r:") as tf:
                count = 0
                for m in tf:
                    tf.members = []  # tarfile keeps every TarInfo it has seen; that grows without bound
                    count += 1
                    if count > MAX_MEMBERS:
                        raise ArchiveError("%s has more than %d members" % (name, MAX_MEMBERS))
                    if time.monotonic() > deadline:
                        raise ArchiveError("the scan ran past its %d second limit" % SCAN_SECONDS)
                    if m.issparse() or m.size > total:
                        raise ArchiveError("%s: member %s is sparse or larger than the archive" % (name, m.name))
                    mname = m.name[2:] if m.name.startswith("./") else m.name
                    bm, rm, cm = BLOB_RE.match(mname), REVISION_RE.match(mname), CATALOG_RE.match(mname)
                    if bm and m.isfile():
                        out.blobs.add(bm.group("hex"))
                        if _hash_member(tf, m, deadline) != bm.group("hex"):
                            out.bad_blobs.append(bm.group("hex"))
                    elif rm and m.isfile():
                        out.revisions.add((rm.group("repo"), rm.group("hex")))
                    elif cm and m.isfile():
                        held += m.size
                        if m.size > MAX_CATALOG_BYTES or held > MAX_CATALOGS_TOTAL:
                            raise ArchiveError("%s: catalog files are over the %d byte (each) or %d byte (total) limit"
                                               % (name, MAX_CATALOG_BYTES, MAX_CATALOGS_TOTAL))
                        out.catalogs.setdefault(cm.group("pkg"), []).append(tf.extractfile(m).read())
        except (tarfile.TarError, EOFError, ValueError, OverflowError, KeyError, TypeError, AttributeError,
                IndexError) as err:
            # tarfile raises more than TarError on fuzzed headers. The archive is at fault, not the host.
            raise ArchiveError("cannot read %s as a tar (%s)" % (name, type(err).__name__)) from err
    return out


def catalog_objects(raw):
    """The JSON objects of a file-based catalog: a stream of objects, not one document."""
    text = raw.decode("utf-8", "replace")
    dec, i, n = json.JSONDecoder(), 0, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            return
        obj, i = dec.raw_decode(text, i)
        if isinstance(obj, dict):
            yield obj


def _fail(name, code, detail):
    return Check(name, FAILED, code, detail)


def _ok(name, detail):
    return Check(name, PASSED, None, detail)


def _bundle_images(raws, name, version):
    """The image of each olm.bundle in these catalog files for this package version. ValueError: unreadable."""
    images = []
    for raw in raws:
        for obj in catalog_objects(raw):
            if obj.get("schema") != "olm.bundle":
                continue
            props = obj.get("properties") or []
            if not isinstance(props, list):
                raise ValueError("properties is not a list")
            for prop in props:
                if not isinstance(prop, dict):
                    continue
                v = prop.get("value")
                if (prop.get("type") == "olm.package" and isinstance(v, dict)
                        and v.get("packageName") == name and str(v.get("version")) == version):
                    images.append(str(obj.get("image", "")))
    return images


def _packages(entry, s, have):
    """-> (the packages Check, the hex of each bundle image it reached)."""
    reached = set()
    ops = (entry.get("source") or {}).get("operators") or {}
    for p in ops.get("packages") or []:
        name, version = str(p["name"]), str(p["version"]).lstrip("v")
        raws = s.catalogs.get(name)
        if not raws:
            return _fail("packages", "PACKAGE_MISSING", "the archive has no filtered catalog for %s" % name), reached
        try:
            images = _bundle_images(raws, name, version)
        except (ValueError, RecursionError, TypeError, AttributeError):
            return _fail("packages", "PACKAGE_MISSING", "the filtered catalog for %s is not readable" % name), reached
        if not images:
            return _fail("packages", "PACKAGE_MISSING", "%s %s is not in the filtered catalog" % (name, version)), reached
        for image in images:
            m = DIGEST_RE.search(image)
            if not m or m.group("hex") not in have:
                return _fail("packages", "PACKAGE_MISSING",
                             "the bundle image of %s %s (%s) is not in the archive" % (name, version, image)), reached
            reached.add(m.group("hex"))
    return (_ok("packages", "each pinned operator version is a bundle in the filtered catalog, and its image is stored"),
            reached)


def _pinned_packages(entry):
    """The entry's pinned operators as sorted (name, version) pairs, as _packages reads them."""
    ops = (entry.get("source") or {}).get("operators") or {}
    return sorted({(str(p["name"]), str(p["version"]).lstrip("v")) for p in ops.get("packages") or []})


def _names(names):
    """Package names for a detail: from hostile archives, so escaped, cut short and counted."""
    names = sorted(names)
    shown = ", ".join(ascii(n)[:80] for n in names[:MAX_NAMES_SHOWN])
    return shown + (" and %d more" % (len(names) - MAX_NAMES_SHOWN) if len(names) > MAX_NAMES_SHOWN else "")


def _operator_packages(entry, s, unpinned):
    """The `catalog-match` check once S1's pins have matched: the archive holds no other operator.

    `unpinned` is how many image revisions no pin reaches; they are counted, not rejected.
    """
    pinned = _pinned_packages(entry)
    extra = set(s.catalogs) - {name for name, _ in pinned}
    if extra and EXTRA_PACKAGES_REJECT:
        return match.failed("NOT_IN_CATALOG", "the archive has filtered catalogs for packages the entry does not "
                            "pin: %s" % _names(extra))
    if pinned:
        value = ", ".join("%s@%s" % p for p in pinned)
    else:  # the entry pins only images: say which digests it matched
        refs = (DIGEST_RE.search(str(ref)) for ref in (entry.get("source") or {}).get("additional_images") or [])
        value = ", ".join(sorted("sha256:" + m.group("hex") for m in refs if m))
    detail = "%d image revisions not reached from a pin" % unpinned
    if extra:
        detail += "; the archive also has filtered catalogs for packages the entry does not pin: %s" % _names(extra)
    return match.passed(entry.get("id"), "ocp", value, detail)


def _compare(entry, s):
    have = {h for _, h in s.revisions}
    blobs = (_fail("blobs", "BLOB_MISMATCH", "%d blob(s) do not hash to their names, e.g. sha256:%s"
                   % (len(s.bad_blobs), s.bad_blobs[0])) if s.bad_blobs
             else _ok("blobs", "%d blob(s) hash to their names" % len(s.blobs)))
    missing = []
    reached = set()
    for ref in (entry.get("source") or {}).get("additional_images") or []:
        m = DIGEST_RE.search(str(ref))
        if not m or m.group("hex") not in have:
            missing.append(str(ref))
        else:
            reached.add(m.group("hex"))
    extra = (_fail("additional_images", "IMAGE_MISSING", "not in the archive: %s" % ", ".join(missing)) if missing
             else _ok("additional_images", "each additional image the catalog pins is in the archive"))
    packages, bundles = _packages(entry, s, have)
    # Revisions that no pin reaches are not vetted: a pass says nothing about them. Name how many.
    unpinned = len(have - reached - bundles)
    lost = sorted(have - s.blobs)
    manifests = (_fail("manifests", "MANIFEST_MISSING", "%d image revision(s) have no blob, e.g. sha256:%s"
                       % (len(lost), lost[0])) if lost
                 else _ok("manifests", "%d image revision(s), each with its blob; %d of them not reached from a "
                          "pinned additional image or bundle, so not vetted" % (len(have), unpinned)))
    if packages.result == FAILED or extra.result == FAILED:
        bad = [c.name for c in (extra, packages) if c.result == FAILED]
        found = match.failed("NOT_IN_CATALOG", "the archive does not hold what the entry pins (%s failed)"
                             % ", ".join(bad))
    else:
        found = _operator_packages(entry, s, unpinned)
    return [blobs, manifests, extra, packages, found]


def _pins_anything(entry):
    src = entry.get("source") or {}
    return bool((src.get("operators") or {}).get("packages")) or bool(src.get("additional_images"))


def _bad_entry(err):
    return Check("entry", NOT_CHECKABLE, "BAD_ENTRY",
                 "the catalog entry is not readable as an ocp entry (%s)" % type(err).__name__)


def check_ocp(item, entry, ctx):
    """The ocp item's checks. Free disk is measured first; too little raises OSError(NO_SPACE).

    An entry that pins no operator package and no additional image has nothing to compare, so the
    item is `not-checkable NO_PIN`, never a vacuous pass. An entry that is not shaped like an
    entry (a field of the wrong type) is `not-checkable BAD_ENTRY`: the catalog is at fault, not
    the drop.
    """
    try:
        pinned = _pins_anything(entry)
    except (AttributeError, TypeError) as err:
        return [_bad_entry(err)]
    if not pinned:
        return [Check("pins", NOT_CHECKABLE, "NO_PIN", "the catalog entry pins no operator package and no "
                      "additional image, so there is nothing to compare the archive with")]
    need = int(sum(ctx.nexus.size(QRAW, qpath) for _, _, qpath in item.files) * SPACE_FACTOR)
    free = shutil.disk_usage(ctx.workdir).free
    if free < need:
        raise OSError("NO_SPACE need %d bytes, %d free" % (need, free))
    fetched = []
    try:
        for _path, sha256, qpath in item.files:
            # No digests: an ocp item carries none, since a folder's value can't vouch for each member.
            fetched.append(checks.fetch(ctx, item.path, qpath, sha256))
        try:
            s = scan(fetched)
        except ArchiveError as err:
            return [_fail("archive", "ARCHIVE_UNREADABLE", str(err))]
        if not s.revisions:
            return [_fail("archive", "ARCHIVE_UNREADABLE", "the archive holds no image revisions")]
        try:
            return _compare(entry, s)
        except (AttributeError, KeyError, TypeError) as err:
            return [_bad_entry(err)]
    finally:
        for local in fetched:
            try:
                os.remove(local)
            except OSError:
                pass
