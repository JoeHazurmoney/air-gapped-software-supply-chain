"""Resolve a manifest against the catalog and the approved index (story P1-F1-S8).

The bot reads a release manifest, finds which catalog content is approved, and builds a lock.
This module has no I/O except `load_catalog`. The caller gives it the manifest, the catalog,
an `approved_index.Index`, and main's lock.

The units of a manifest entry are what the catalog says it carries, after the entry's filters.
A unit is approved when an index item matches it and the item's vetting record names this
catalog entry (Ruling C). An item with no `catalog_match` never matches. The index holds no
version for a file, so when two items fit one unit the later `promoted_at` wins, and an equal
`promoted_at` is AMBIGUOUS.

Entry rules:
- A pinned entry locks the units of its pinned version. Any waiting unit holds the entry.
- A channel entry locks every unit the catalog carries. Any waiting unit holds the entry.
- A held entry is main's lock entry, with `state: held` and `waiting`. If main has none for the
  same mode, pin and channel, there is nothing to hold, so the entry fails NO_APPROVED_CONTENT.
- A lock entry whose `state` is `held` may differ from main's in `state` and `waiting` only.

`resolve` builds the lock for the manifest as given and proposes pin moves. It never edits
the manifest. The caller applies the moves, then resolves again, so the lock always matches the
manifest it sits beside.

Copied from catalog/tools/ (the bot's image has no jsonschema, so it can't import them):
- `TextDateLoader`, `load_entries`, `is_whole_repo`: validate_catalog.py at d1beb34.
- `parse_nevra` (the 5-tuple one), `norm_epoch`, `load_catalog` (returns a dict): check_closure.py
  at 8f56e4b.
- `strip_v`, `image_tags_and_digests`, `carried`, `pinned_matches`: validate_manifest.py at
  8f56e4b. `carried` there calls its own two-value `parse_nevra`. Here it reads the 5-tuple.
- `ocp_value` follows `_pinned_packages` and `_operator_packages` in
  lab/seed/vetting/bin/check_ocp.py at a7d6550.

Python 3.12, standard library plus PyYAML.
"""
import copy
import dataclasses
import os
import re
from functools import cmp_to_key
from urllib.parse import urlparse

import yaml

import approved_index
import lockfile
import vercmp
from approved_index import IndexProblem

CHANNEL_KEYS = ("arch", "errata", "stream", "platform")
DEFAULT_PLATFORMS = ["linux/amd64"]
METADATA_TYPES = ("updateinfo", "modules")
STORE_RAW = "approved-raw"
VERSION_TOKEN = re.compile(r"\d+(?:\.\d+)+")
DIGEST_RE = re.compile(r"@sha256:(?P<hex>[0-9a-f]{64})$")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_STREAM_SUFFIX = re.compile(r"-(\d+(?:\.\d+)*)$")
_META_NAME = re.compile(r"(?:^|-)(updateinfo|modules)\.(?:xml|yaml)(?:\.[a-z0-9]+)?$")


class ResolveError(Exception):
    """A manifest entry the bot can't resolve. `code` is the short name it reports."""

    def __init__(self, code, message):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


# ---- Copied from catalog/tools/ (see the module header for the source and commit) ----

class TextDateLoader(yaml.SafeLoader):
    """SafeLoader that leaves dates as text: the schema checks `support_end: 2035-05-31`
    as a string, but PyYAML would otherwise turn it into a datetime.date."""


TextDateLoader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def load_entries(entries_dir):
    """Yield (path, data or None). None means the file is only comments."""
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        path = os.path.join(entries_dir, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        yield path, yaml.load(text, Loader=TextDateLoader) if text.strip() else None


def is_whole_repo(entry):
    """True for an rpm entry that carries the whole repository (source.whole_repo: true)."""
    source = entry.get("source")
    return entry.get("ecosystem") == "rpm" and isinstance(source, dict) and source.get("whole_repo") is True


def parse_nevra(nevra):
    """name-[epoch:]version-release.arch -> (name, epoch or None, version, release, arch), or None."""
    if not isinstance(nevra, str) or "." not in nevra:
        return None
    rest, arch = nevra.rsplit(".", 1)
    parts = rest.rsplit("-", 2)
    if len(parts) != 3 or not all(parts) or not arch:
        return None
    name, version, release = parts
    epoch = None
    if ":" in version:
        epoch, version = version.split(":", 1)
    return name, epoch, version, release, arch


def norm_epoch(epoch):
    return str(int(epoch)) if epoch not in (None, "") and str(epoch).isdigit() else (epoch or "0")


def load_catalog(entries_dir):
    """Return {id: entry} of active entries."""
    active = {}
    for path, data in load_entries(entries_dir):
        if isinstance(data, dict):
            stem = os.path.splitext(os.path.basename(path))[0]
            active[data.get("id") or stem] = data
    return active


def strip_v(s):
    return s[1:] if s[:1] in ("v", "V") else s


def image_tags_and_digests(ref):
    name, _, digest = ref.partition("@")
    tag = name.rsplit(":", 1)[1] if ":" in name.rsplit("/", 1)[-1] else None
    return ([tag] if tag else []) + ([digest] if digest else [])


def carried(entry):
    """Version strings that `pinned` may name for this entry."""
    src = entry.get("source") or {}
    eco = entry.get("ecosystem")
    out = []
    if eco == "oci":
        for ref in src.get("images", []):
            out += image_tags_and_digests(ref)
    elif eco == "rpm":
        for nevra in src.get("packages", []):
            parsed = parse_nevra(nevra)
            if parsed:
                out += [parsed[2], f"{parsed[2]}-{parsed[3]}"]
    elif eco == "raw":
        out += VERSION_TOKEN.findall(urlparse(src.get("url") or "").path)
    elif eco == "ocp":
        if (src.get("release") or {}).get("version"):
            out.append(str(src["release"]["version"]))
        for pkg in (src.get("operators") or {}).get("packages", []):
            if pkg.get("version"):
                out.append(str(pkg["version"]))
        # The operator index digest: a manifest may pin the whole index by it.
        index = (src.get("operators") or {}).get("catalog")
        if isinstance(index, str) and "@" in index:
            out.append(index.rsplit("@", 1)[1])
    return list(dict.fromkeys(out))


def pinned_matches(entry, pinned):
    have = carried(entry)
    if entry.get("ecosystem") in ("raw", "ocp"):
        return strip_v(pinned) in {strip_v(h) for h in have}
    return pinned in have


def ocp_value(entry):
    """What the vetting record's `catalog_match.value` holds for this ocp entry.

    The sorted unique `name@version` pins (a leading "v" stripped from the version), joined by
    ", ". When the entry pins no packages, the sorted `sha256:<hex>` digests of
    `source.additional_images`, joined by ", ". Empty text when it pins neither.
    """
    src = entry.get("source") or {}
    packages = (src.get("operators") or {}).get("packages") or []
    pinned = sorted({(str(p["name"]), str(p["version"]).lstrip("v")) for p in packages})
    if pinned:
        return ", ".join("%s@%s" % p for p in pinned)
    refs = (DIGEST_RE.search(str(ref)) for ref in src.get("additional_images") or [])
    return ", ".join(sorted("sha256:" + m.group("hex") for m in refs if m))


# ---- Units ----

@dataclasses.dataclass(frozen=True)
class Unit:
    """One thing a manifest entry must have approved.

    `key` is the NEVRA (rpm), `(ref, platform)` (image), the file name (raw), the metadata type
    (metadata) or the operator index digest (ocp). `sha256` is set only where the catalog pins
    one, which is a raw file. It is None for images and RPMs. `index_digest` is what the
    record's `catalog_match.value` must equal. For an image it is the catalog's INDEX digest.
    For ocp it is `ocp_value(entry)`, the pins or digests the vetting check wrote. `name` is the
    file name (rpm, raw), the image ref, or the metadata type. An `optional` unit is locked when
    approved and never makes an entry wait.
    """
    kind: str
    key: object
    version: str
    sha256: object = None
    index_digest: object = None
    name: str = ""
    platform: object = None
    optional: bool = False

    @property
    def label(self):
        """How the lock and the MR name this unit when it waits."""
        if self.kind == "image":
            return "%s (%s)" % (self.name, self.platform)
        if self.kind == "ocp":
            return "ocp %s" % self.key
        return self.name


def stream_of(catalog_id):
    """The stream of a catalog id: its version suffix, `10.3` for `almalinux-bootc-10.3`."""
    found = _STREAM_SUFFIX.search(catalog_id)
    return found.group(1) if found else None


def _channel(manifest_entry, entry):
    """The manifest's channel dict, checked. Raises UNKNOWN_CHANNEL_KEY or CHANNEL_MISMATCH."""
    channel = manifest_entry.get("channel")
    if not isinstance(channel, dict):
        raise ResolveError("NOT_RESOLVED", "the manifest entry has neither `pinned` nor a `channel` mapping")
    unknown = sorted(str(k) for k in channel if k not in CHANNEL_KEYS)
    if unknown:
        raise ResolveError("UNKNOWN_CHANNEL_KEY", "unknown channel key(s): %s (known: %s)"
                           % (", ".join(unknown), ", ".join(CHANNEL_KEYS)))
    if "stream" in channel and str(channel["stream"]) != stream_of(entry["id"]):
        raise ResolveError("CHANNEL_MISMATCH", "channel stream %r is not the stream of %s (%s)"
                           % (channel["stream"], entry["id"], stream_of(entry["id"])))
    return channel


def _wanted(value):
    """A channel filter value as a list: one text or several, or None when not set."""
    if value is None:
        return None
    return [value] if isinstance(value, str) else [str(v) for v in value]


def _rpm_units(entry, pin, channel):
    arches = _wanted(channel.get("arch")) if channel else None
    out, seen = [], set()
    for nevra in (entry.get("source") or {}).get("packages") or []:
        parsed = parse_nevra(nevra)
        if not parsed:
            raise ResolveError("NOT_RESOLVED", "%r is not a name-version-release.arch package" % (nevra,))
        name, epoch, version, release, arch = parsed
        if pin is not None:
            if pin not in (version, "%s-%s" % (version, release)):
                continue
        elif arches is not None and arch not in arches and arch != "noarch":
            continue
        if nevra in seen:
            continue
        seen.add(nevra)
        full = "%s-%s" % (version, release)
        out.append(Unit("rpm", nevra, "%s:%s" % (epoch, full) if epoch is not None else full,
                        name="%s-%s-%s.%s.rpm" % (name, version, release, arch)))
    if out:
        out += [Unit("metadata", kind, "", name=kind, optional=True) for kind in METADATA_TYPES]
    return out


def _image_units(entry, pin, channel):
    src = entry.get("source") or {}
    platforms = (_wanted(channel.get("platform")) if channel else None) or src.get("platforms") or DEFAULT_PLATFORMS
    stream = stream_of(entry["id"]) if channel is not None else None
    out = []
    for ref in src.get("images") or []:
        tags_and_digests = image_tags_and_digests(ref)
        tag = next((t for t in tags_and_digests if not t.startswith("sha256:")), None)
        digest = next((t for t in tags_and_digests if t.startswith("sha256:")), None)
        if pin is not None and pin not in tags_and_digests:
            continue
        # A tag of another stream, such as 10.4-..., is not a unit of this entry. The next
        # character may not be a digit, or stream 10.3 would take 10.30.
        if stream is not None and not (tag and re.match(re.escape(stream) + r"(?!\d)", tag)):
            continue
        ref_version = tag or digest
        for platform in platforms:
            out.append(Unit("image", (ref_version, platform), ref_version, index_digest=digest,
                            name=ref_version, platform=platform))
    return out


def _raw_units(entry, pin, channel):
    src = entry.get("source") or {}
    url = src.get("url")
    if not isinstance(url, str) or not url:
        raise ResolveError("UNSUPPORTED_ENTRY", "%s is a feed with no versioned file to lock" % entry["id"])
    path = urlparse(url).path
    tokens = VERSION_TOKEN.findall(path)
    sha = (entry.get("verification") or {}).get("sha256")
    sha = sha.lower() if isinstance(sha, str) and _HEX64.fullmatch(sha.lower()) else None
    return [Unit("raw", os.path.basename(path), tokens[-1] if tokens else "", sha256=sha,
                 name=os.path.basename(path))]


def _ocp_units(entry, pin, channel):
    index = ((entry.get("source") or {}).get("operators") or {}).get("catalog")
    digest = index.rsplit("@", 1)[1] if isinstance(index, str) and "@" in index else None
    value = ocp_value(entry)
    key = digest or value
    if not key:
        raise ResolveError("UNSUPPORTED_ENTRY", "%s pins no operator index, package or image" % entry["id"])
    return [Unit("ocp", key, pin if pin is not None else key, index_digest=value or None, name=key)]


_BUILDERS = {"rpm": _rpm_units, "oci": _image_units, "raw": _raw_units, "ocp": _ocp_units}


def units(entry, manifest_entry):
    """The units a manifest entry needs from this catalog entry.

    Raises ResolveError: UNSUPPORTED_ENTRY (a whole-repo entry, a feed, an unknown kind),
    UNKNOWN_CHANNEL_KEY, CHANNEL_MISMATCH, or NOT_RESOLVED (a pin the catalog doesn't carry).
    """
    if is_whole_repo(entry):
        raise ResolveError("UNSUPPORTED_ENTRY", "%s carries a whole repository (P1-F2-S9)" % entry["id"])
    builder = _BUILDERS.get(entry.get("ecosystem"))
    if builder is None:
        raise ResolveError("UNSUPPORTED_ENTRY", "%s has ecosystem %r" % (entry["id"], entry.get("ecosystem")))
    pin = manifest_entry.get("pinned")
    channel = None
    if pin is None:
        channel = _channel(manifest_entry, entry)
    elif not isinstance(pin, str) or not pinned_matches(entry, pin):
        raise ResolveError("NOT_RESOLVED", "%s does not carry the pinned version %r" % (entry["id"], pin))
    return builder(entry, pin, channel)


# ---- Matching units to index items ----

def _text_cmp(a, b):
    return (a > b) - (a < b)


def _newest(items):
    """The one item to use among several. The later `promoted_at` wins; a tie is AMBIGUOUS.

    For raw files without a catalog sha256, metadata, images and ocp sets, the index holds no
    version, so the promotion time is the only order there is.
    """
    return approved_index.pick(items, lambda item: item.promoted_at, _text_cmp)


def _match(unit, entry, index):
    """The index items approved for one unit: [] when it waits, else the item or the set's archives."""
    cid = entry["id"]
    if unit.kind in ("rpm", "raw"):
        if unit.sha256:
            # The catalog pins the bytes. The hash finds them under any name.
            item = index.by_sha256(unit.sha256)
            found = [item] if item and item.catalog_entry == cid else []
        else:
            found = index.by_name(cid, unit.name)
        found = [i for i in found if i.kind == "file"]
        if unit.kind == "rpm":
            # An RPM's version is in its NEVRA, so a second build of it is the same version
            # twice. A rebuilt RPM must never win quietly; a person decides.
            return [approved_index.pick(found, lambda item: 0, _text_cmp)] if found else []
        return [_newest(found)] if found else []
    if unit.kind == "metadata":
        found = [i for i in index.for_catalog(cid) if i.kind == "file" and _meta_type(i.name) == unit.key]
        return [_newest(found)] if found else []
    if unit.kind == "image":
        if unit.index_digest is None:
            return []
        found = [i for i in index.for_catalog(cid) if i.kind == "image" and i.platform == unit.platform
                 and i.catalog_value == unit.index_digest]
        return [_newest(found)] if found else []
    # ocp: every archive of one set shares an `approved` block. The newest set wins.
    if unit.index_digest is None:
        return []
    found = [i for i in index.for_catalog(cid) if i.kind == "ocp-archive" and i.catalog_value == unit.index_digest]
    if not found:
        return []
    latest = {}
    for item in found:
        block = repr(sorted(item.approved.items()))
        latest[block] = max(latest.get(block, ""), item.promoted_at)
    chosen = approved_index.pick(
        found, lambda item: latest[repr(sorted(item.approved.items()))], _text_cmp)
    return sorted((i for i in found if i.approved == chosen.approved), key=lambda i: i.sha256)


def _meta_type(name):
    found = _META_NAME.search(name)
    return found.group(1) if found else None


def _split(entry, us, index):
    """-> ([(unit, items)] approved, [unit] waiting). Optional units never wait."""
    approved, waiting = [], []
    for unit in us:
        items = _match(unit, entry, index)
        if items:
            approved.append((unit, items))
        elif not unit.optional:
            waiting.append(unit)
    return approved, waiting


# ---- Building the lock entry ----

def _store(item):
    return {"repo": item.approved["repository"], "path": item.approved["path"]}


def _locked(item):
    """The fields every locked item shares: where it is, and where its approval is recorded."""
    return {"size": item.size, "drop": item.vetting.get("drop"), "record": item.record.get("path")}


def _gpg_key(items):
    keys = {(i.gpg_key["path"], i.gpg_key["sha256"]) for i in items if isinstance(i.gpg_key, dict)}
    if len(keys) > 1:
        raise IndexProblem("AMBIGUOUS", "the packages of one entry were approved with %d different keys" % len(keys))
    if not keys:
        return None
    path, sha = next(iter(keys))
    return {"sha256": sha, "store": {"repo": STORE_RAW, "path": path}}


def _ocp_block(entry, unit, items):
    src = entry.get("source") or {}
    ops = src.get("operators") or {}
    set_json = items[0].approved.get("set_json")
    if not isinstance(set_json, str) or not set_json:
        raise IndexProblem("BAD_INDEX", "an ocp-archive item has no approved.set_json")
    packages = sorted({"%s@%s" % (p["name"], str(p["version"]).lstrip("v")) for p in ops.get("packages") or []})
    refs = (DIGEST_RE.search(str(r)) for r in src.get("additional_images") or [])
    images = sorted("sha256:" + m.group("hex") for m in refs if m)
    block = {"packages": packages, "additional_images": images,
             "set_json": {"repo": STORE_RAW, "path": set_json},
             "archives": [dict({"sha256": i.sha256}, **_locked(i)) for i in items]}
    if isinstance(ops.get("catalog"), str) and "@" in ops["catalog"]:
        block["index_digest"] = ops["catalog"].rsplit("@", 1)[1]
    return block


def _build(entry, manifest_entry, approved):
    pin = manifest_entry.get("pinned")
    out = {"catalog": entry["id"], "ecosystem": entry["ecosystem"],
           "mode": "pinned" if pin is not None else "channel"}
    if pin is not None:
        out["pinned"] = pin
    else:
        out["channel"] = copy.deepcopy(manifest_entry["channel"])
    out["state"] = "current"
    files, metadata, images = [], [], []
    for unit, items in approved:
        item = items[0]
        if unit.kind in ("rpm", "raw"):
            files.append(dict({"name": unit.name, "version": unit.version, "sha256": item.sha256,
                               "store": _store(item)}, **_locked(item)))
        elif unit.kind == "metadata":
            metadata.append(dict({"type": unit.key, "name": item.name, "sha256": item.sha256,
                                  "store": _store(item)}, **_locked(item)))
        elif unit.kind == "image":
            images.append(dict({"ref": unit.name, "version": unit.version, "platform": unit.platform,
                                "digest": "sha256:" + item.sha256,
                                "store": {"repo": item.approved["repository"], "name": item.approved["ref"],
                                          "tag": item.approved["tag"]}}, **_locked(item)))
        else:
            out["ocp"] = _ocp_block(entry, unit, items)
    if entry["ecosystem"] == "rpm":
        key = _gpg_key([items[0] for unit, items in approved if unit.kind == "rpm"])
        if key:
            out["gpg_key"] = key
    for name, rows in (("files", files), ("metadata", metadata), ("images", images)):
        if rows:
            out[name] = rows
    return out


# ---- Resolving ----

@dataclasses.dataclass
class EntryResult:
    """`entry` is the lock entry (None on error). `state` is `current` or `held`."""
    entry: object
    state: object
    waiting: list
    error: object
    message: str = ""


def _can_hold(manifest_entry, main_entry):
    """True when main's lock entry still says what the manifest asks for."""
    if not isinstance(main_entry, dict):
        return False
    pin = manifest_entry.get("pinned")
    if pin is not None:
        return main_entry.get("mode") == "pinned" and main_entry.get("pinned") == pin
    return main_entry.get("mode") == "channel" and main_entry.get("channel") == manifest_entry.get("channel")


def resolve_entry(manifest_entry, catalog, index, main_entry=None):
    """Resolve one manifest entry. `catalog` is {id: entry}; `main_entry` is main's lock entry."""
    cid = manifest_entry.get("catalog")
    entry = catalog.get(cid)
    try:
        if entry is None:
            raise ResolveError("NOT_RESOLVED", "%r is not an active catalog entry" % (cid,))
        us = units(entry, manifest_entry)
        if not any(not u.optional for u in us):
            raise ResolveError("NO_APPROVED_CONTENT", "%s has no units for this manifest entry" % cid)
        approved, waiting = _split(entry, us, index)
        labels = sorted(u.label for u in waiting)
        if not waiting:
            return EntryResult(_build(entry, manifest_entry, approved), "current", [], None)
        if not _can_hold(manifest_entry, main_entry):
            raise ResolveError("NO_APPROVED_CONTENT", "%s: first lock: every unit must be approved; approve them or "
                               "change the catalog. %d not approved yet: %s" % (cid, len(labels), ", ".join(labels)))
        held = copy.deepcopy(main_entry)
        held["state"] = "held"
        held["waiting"] = labels
        return EntryResult(held, "held", labels, None)
    except (ResolveError, IndexProblem) as exc:
        return EntryResult(None, None, [], exc.code, exc.message)


def _fully_approved(entry, manifest_entry, index):
    try:
        us = units(entry, manifest_entry)
        if not any(not u.optional for u in us):
            return False
        return not _split(entry, us, index)[1]
    except (ResolveError, IndexProblem):
        return False


# ---- Newer versions and pin moves ----

def _rpm_cmp(a, b):
    """Compare two versions in the form the pin uses: `version`, or `version-release`."""
    va, _, ra = a.partition("-")
    vb, _, rb = b.partition("-")
    return vercmp.evr_cmp(("0", va, ra), ("0", vb, rb))


def _by_key(values, key_of, pin_key):
    """The values whose key is greater than `pin_key`, oldest first."""
    rows = {}
    for value in values:
        key = key_of(value)
        if key is not None and key > pin_key:
            rows[value] = key
    return sorted(rows, key=lambda v: rows[v])


def _newer_oci(src, pin):
    refs = []
    for ref in src.get("images") or []:
        parts = image_tags_and_digests(ref)
        tag = next((p for p in parts if not p.startswith("sha256:")), None)
        digest = next((p for p in parts if p.startswith("sha256:")), None)
        refs.append((tag, digest))
    if not pin.startswith("sha256:"):
        pin_key = vercmp.version_key(pin)
        tags = [t for t, _ in refs if t]
        return [] if pin_key is None else _by_key(dict.fromkeys(tags), vercmp.version_key, pin_key)
    # A digest pin moves to the catalog's current digest. The newest tag says which one is current;
    # a digest with no comparable tag is older than any that has one, and a later one beats an earlier.
    rows = [((vercmp.version_key(t) if t else None), pos, d) for pos, (t, d) in enumerate(refs) if d]
    known = [r for r in rows if r[2] == pin]
    if known:
        if known[0][0] is None:
            return []
        rows = [r for r in rows if r[0] is not None and r[0] > known[0][0]]
    else:
        rows = [r for r in rows if r[2] != pin]
    rows.sort(key=lambda r: (r[0] is not None, r[0] or (), r[1]))
    return list(dict.fromkeys(r[2] for r in rows))


def _newer_rpm(src, pin):
    both = "-" in pin
    found = []
    for nevra in src.get("packages") or []:
        parsed = parse_nevra(nevra)
        if parsed:
            found.append("%s-%s" % (parsed[2], parsed[3]) if both else parsed[2])
    return sorted((v for v in dict.fromkeys(found) if _rpm_cmp(v, pin) > 0), key=cmp_to_key(_rpm_cmp))


def _newer_raw(src, pin):
    pin_key = vercmp.version_key(pin)
    if pin_key is None:
        return []
    tokens = dict.fromkeys(VERSION_TOKEN.findall(urlparse(src.get("url") or "").path))
    prefix = "v" if pin[:1] in ("v", "V") else ""
    return [prefix + t for t in _by_key(tokens, vercmp.version_key, pin_key)]


def _newer_ocp(src, pin):
    ops = src.get("operators") or {}
    index = ops.get("catalog")
    digest = index.rsplit("@", 1)[1] if isinstance(index, str) and "@" in index else None
    if pin.startswith("sha256:"):
        return [digest] if digest and digest != pin else []
    pin_key = vercmp.version_key(pin)
    versions = [str((src.get("release") or {}).get("version") or "")]
    versions += [str(p.get("version") or "") for p in ops.get("packages") or []]
    return [] if pin_key is None else _by_key(dict.fromkeys(v for v in versions if v), vercmp.version_key, pin_key)


_NEWER = {"oci": _newer_oci, "rpm": _newer_rpm, "raw": _newer_raw, "ocp": _newer_ocp}


def _newer(entry, pin):
    """Versions the catalog carries that are newer than `pin`, oldest first, in the pin's own form."""
    if is_whole_repo(entry) or not isinstance(pin, str) or not pin:
        return []
    finder = _NEWER.get(entry.get("ecosystem"))
    return finder(entry.get("source") or {}, pin) if finder else []


def propose_pin(manifest_entry, catalog, index, held):
    """The new pin for a pinned entry, or None.

    It is the newest version the catalog carries, newer than the pin, whose units are all
    approved. It keeps the pin's form: a tag stays a tag, a digest a digest. It waits while an
    entry this one `requires` is in `held` (a set of catalog ids).
    """
    pin = manifest_entry.get("pinned")
    entry = catalog.get(manifest_entry.get("catalog"))
    if entry is None or pin is None:
        return None
    if set(entry.get("requires") or []) & set(held):
        return None
    for candidate in reversed(_newer(entry, pin)):
        if _fully_approved(entry, dict(manifest_entry, pinned=candidate), index):
            return candidate
    return None


def newer_unapproved(manifest_entry, catalog, index):
    """Versions newer than the pin that the catalog carries but the index doesn't fully approve."""
    pin = manifest_entry.get("pinned")
    entry = catalog.get(manifest_entry.get("catalog"))
    if entry is None or pin is None:
        return []
    return [v for v in _newer(entry, pin) if not _fully_approved(entry, dict(manifest_entry, pinned=v), index)]


# ---- The whole manifest ----

@dataclasses.dataclass
class Result:
    """`lock` holds the entries that resolved, in manifest order. `errors` and `messages` are
    keyed by catalog id. `pin_moves` is {id: (old, new)}. `held` lists held ids. `newer` is
    {id: [versions]} for pinned entries."""
    lock: dict
    errors: dict
    messages: dict
    pin_moves: dict
    held: list
    newer: dict


def resolve(manifest, catalog, index, main_lock, meta):
    """Resolve every entry of `manifest`.

    `meta` gives the lock header's `manifest_sha256` and `catalog_commit`. The lock is for the
    manifest as given. Pin moves are only proposed; the caller edits the manifest and resolves again.
    """
    main_by_id = {e["catalog"]: e for e in (main_lock or {}).get("entries") or []}
    entries, errors, messages, held, seen = [], {}, {}, [], set()
    manifest_entries = manifest.get("entries") or []
    for me in manifest_entries:
        cid = me.get("catalog")
        if cid in seen:
            errors[cid], messages[cid] = "NOT_RESOLVED", "%s is listed more than once" % cid
            continue
        seen.add(cid)
        res = resolve_entry(me, catalog, index, main_by_id.get(cid))
        if res.error:
            errors[cid], messages[cid] = res.error, res.message
            continue
        entries.append(res.entry)
        if res.state == "held":
            held.append(cid)
    pin_moves, newer = {}, {}
    for me in manifest_entries:
        cid = me.get("catalog")
        if "pinned" not in me or cid not in catalog:
            continue
        new = propose_pin(me, catalog, index, set(held))
        if new is not None and new != me["pinned"]:
            pin_moves[cid] = (me["pinned"], new)
        waiting = newer_unapproved(me, catalog, index)
        if waiting:
            newer[cid] = waiting
    lock = {"schema_version": lockfile.SCHEMA_VERSION, "system": manifest.get("system"),
            "manifest_sha256": meta["manifest_sha256"], "catalog_commit": meta["catalog_commit"],
            "approved_index_commit": index.commit, "entries": entries}
    return Result(lock, errors, messages, pin_moves, held, newer)
