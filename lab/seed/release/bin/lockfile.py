"""Read and write the lock file, lockfiles/<target>.resolved.yaml (story P1-F1-S8).

check-lock compares the bot's lock with the committed one, so the same content must always give
the same bytes. dump() fixes the key order and the list order, and writes block-style YAML.
Keys the format does not know, such as the inside of an entry's `ocp:` block, sort by name after
the known ones.
"""
import copy
import hashlib

import yaml

SCHEMA_VERSION = 1

# What the spec's example shows, in its order, without `index_digest` (an image entry carries
# `platform` and the platform manifest's `digest` instead).
KEY_ORDER = {
    "header": ("schema_version", "system", "manifest_sha256", "catalog_commit",
               "approved_index_commit", "entries"),
    "entry": ("catalog", "ecosystem", "mode", "channel", "pinned", "state", "waiting", "gpg_key",
              "files", "metadata", "images", "ocp"),
    "file": ("name", "version", "sha256", "size", "store", "drop", "record"),
    "image": ("ref", "version", "platform", "digest", "size", "store", "drop", "record"),
    "metadata": ("type", "name", "sha256", "size", "store", "drop", "record"),
    "store": ("repo", "path", "name", "tag"),
    "gpg_key": ("sha256", "store"),
    "channel": ("arch", "errata"),
}

# Which kind of dict each key holds, and how a list's items are sorted.
_CHILD_KIND = {
    ("header", "entries"): "entry",
    ("entry", "files"): "file",
    ("entry", "images"): "image",
    ("entry", "metadata"): "metadata",
    ("entry", "gpg_key"): "gpg_key",
    ("entry", "channel"): "channel",
    ("file", "store"): "store",
    ("image", "store"): "store",
    ("metadata", "store"): "store",
    ("gpg_key", "store"): "store",
}
_LIST_SORT = {
    # The sha256 breaks ties, so the bytes don't depend on input order.
    "files": lambda f: (str(f.get("name", "")), str(f.get("sha256", ""))),
    "images": lambda i: (str(i.get("ref", "")), str(i.get("platform", ""))),
    "metadata": lambda m: (str(m.get("type", "")), str(m.get("name", "")),
                         str(m.get("sha256", ""))),
}
# The manifest decides the order of entries, so dump() keeps it.


class LockError(Exception):
    """A lock that can't be used. `code` is the short name check-lock and the bot report."""

    def __init__(self, code, message):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


class _Dumper(yaml.SafeDumper):
    """Indent list items under their key, as the spec's example does, so diffs read well."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def _canon(value, kind=None):
    """Return a copy with known keys in spec order, unknown keys sorted, and lists sorted."""
    if isinstance(value, dict):
        order = KEY_ORDER.get(kind, ())
        known = [k for k in order if k in value]
        rest = sorted((k for k in value if k not in order), key=str)
        return {k: _canon(value[k], _CHILD_KIND.get((kind, k))) for k in known + rest}
    if isinstance(value, list):
        return [_canon(v, kind) for v in value]
    return copy.deepcopy(value)


def _canon_lock(lock):
    out = _canon(lock, "header")
    for entry in out.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        for key, keyfn in _LIST_SORT.items():
            if isinstance(entry.get(key), list):
                entry[key] = sorted(entry[key], key=keyfn)
    return out


def load(text):
    """Parse a lock file. Raises LockError: NO_LOCK when empty, LOCK_STALE for anything else wrong.

    The spec's list of codes is closed, so a malformed lock is LOCK_STALE too. The message says
    what is wrong.
    """
    if text is None or not str(text).strip():
        raise LockError("NO_LOCK", "the lock file is empty")
    try:
        lock = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise LockError("LOCK_STALE", "the lock file is not valid YAML: %s" % exc)
    if lock is None:
        raise LockError("NO_LOCK", "the lock file is empty")
    if not isinstance(lock, dict):
        raise LockError("LOCK_STALE", "the lock file must be a mapping")
    # Check the version first. A newer or older schema should read as stale, not as a bad shape.
    version = lock.get("schema_version")
    # type() is exact on purpose: True and 1.0 compare equal to 1 but are not the right type.
    if type(version) is not int or version != SCHEMA_VERSION:
        raise LockError("LOCK_STALE", "schema_version is %r, this bot writes %d"
                        % (version, SCHEMA_VERSION))
    for key in KEY_ORDER["header"]:
        if key not in lock:
            raise LockError("LOCK_STALE", "missing key %r" % key)
    entries = lock["entries"]
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise LockError("LOCK_STALE", "entries must be a list of mappings")
    seen = set()
    for entry in entries:
        cid = entry.get("catalog")
        if not isinstance(cid, str) or not cid:
            raise LockError("LOCK_STALE", "an entry's catalog id must be a non-empty string, got %r" % (cid,))
        if entry["catalog"] in seen:
            raise LockError("LOCK_STALE", "catalog id %r appears twice in entries" % (entry["catalog"],))
        seen.add(entry["catalog"])
    return lock


def dump(lock):
    """Return the lock as YAML text: fixed key order, sorted lists, LF, one trailing newline."""
    text = yaml.dump(_canon_lock(lock), Dumper=_Dumper, sort_keys=False, default_flow_style=False,
                     allow_unicode=True, width=1 << 30)
    return text if text.endswith("\n") else text + "\n"


def entries_equal(a, b, ignore=("waiting",)):
    """True when two entries match. `waiting` is ignored by default: only it may differ on a held entry."""
    def strip(entry):
        return _canon_lock({"entries": [{k: v for k, v in entry.items() if k not in ignore}]})
    return strip(a) == strip(b)


def changed_entries(old, new):
    """Return the catalog IDs whose entry is new, changed or gone. Header fields don't count."""
    old_by_id = {e["catalog"]: e for e in (old or {}).get("entries") or []}
    new_entries = new.get("entries") or []
    new_ids = {e["catalog"] for e in new_entries}
    changed = [e["catalog"] for e in new_entries
               if e["catalog"] not in old_by_id or not entries_equal(old_by_id[e["catalog"]], e)]
    return changed + sorted(i for i in old_by_id if i not in new_ids)


def manifest_sha256(text):
    """SHA-256 of the manifest's bytes, as hex."""
    return hashlib.sha256(text).hexdigest()
