"""Read the approved store's index and each item's vetting record (story P1-F1-S8).

The bot must know what is approved, and which catalog entry each approved item belongs to.
The promotion job (P1-F5-S1) writes one JSON file per approved hash into the
`supply-chain/promotions` project. This module follows two S1 files:
`catalog/schema/promotion-entry.schema.json` (the entry's shape) and
`lab/seed/vetting/bin/promo_index.py` (`entry_path` for where entries sit). It reads only
`approved/sha256/<xx>/<hex>.json`. It never opens anything under `refused/`.
An entry whose file name is not its own `sha256` is a bad index.

The index does not say which catalog entry an item matches. The item's vetting record does, in
`catalog_match`. `Records` reads that record from a clone of the `bundles` project, from the
commit and path the entry names. An item whose `catalog_match` is null, or has none, has
`catalog_entry = None`. Such an item is never approved for a catalog entry, so `for_catalog`
and `by_name` never return it.

An item's `name` is what a lock file calls it:
- file: the basename of `approved.path`.
- image: `<approved.ref>:<approved.tag>`, which is `<product_id>:<tag16>`. The tag is the first
  16 hex of the platform manifest's digest, so two platforms of one image have different names.
- ocp-archive (P1-F5-S2's set form): `approved.namespace`, such as `ocp/0123456789ab`. Every
  archive of one set carries the same `approved` block, so they share one name. The basename
  of `set_json` would be `set.json` for every set, so it can't name a set.

An image's entry has only the platform manifest's `sha256`. There is no index digest.
A `product_id` of `None` is allowed for a file and means "no product".

Python 3.12, standard library only.
"""
import copy
import dataclasses
import json
import os
import re
import subprocess
from functools import cmp_to_key

_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEX2 = re.compile(r"[0-9a-f]{2}")
_ENTRY_FILE = re.compile(r"([0-9a-f]{64})\.json")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_KINDS = ("file", "image", "ocp-archive")
# Every field the S1 schema requires. The rest (platform, gpg_key) depend on the kind.
_REQUIRED = ("schema_version", "sha256", "kind", "product_id", "size_bytes", "approved", "record",
             "vetting", "decision", "approval", "promoted_at", "pipeline", "seen")


class IndexProblem(Exception):
    """An index or record the bot can't trust. `code` is the short name it reports.

    BAD_INDEX: a missing field, a missing record, or text that is not JSON.
    AMBIGUOUS: the index can't tell which item is meant.
    """

    def __init__(self, code, message):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


_GIT_INHERITED = ("PATH", "SYSTEMROOT", "TEMP", "TMP")  # what git needs to start; nothing else


def git_env():
    """The environment for a read-only git call: a short allowlist, never a copy of ours.

    A person who can start a release pipeline can set any variable. `GIT_DIR` or
    `GIT_CONFIG_COUNT` would then point git at other data (Ruling AK). So no `GIT_*` name is
    inherited, and no system or global config is read.
    """
    env = {key: os.environ[key] for key in _GIT_INHERITED if key in os.environ}
    env.update({"LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull})
    return env


class Records:
    """The vetting records, read from a clone of `bundles` branch `vetting`.

    One `git cat-file --batch` process answers every read, so a big index doesn't start
    hundreds of git processes. Results are cached by (commit, path). Call `close()` when done,
    or use it in a `with` block.
    """

    def __init__(self, root):
        self.root = root
        self._proc = None
        self._cache = {}

    def _start(self):
        if self._proc is None:
            try:
                self._proc = subprocess.Popen(
                    ["git", "-C", self.root, "cat-file", "--batch"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env=git_env())
            except OSError:
                raise IndexProblem("BAD_INDEX", "git is not available to read the vetting records")
        return self._proc

    def _blob(self, spec):
        proc = self._start()
        try:
            proc.stdin.write(spec.encode() + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().decode().split()
            if len(header) == 3 and header[1] == "blob":
                size = int(header[2])
                data = proc.stdout.read(size)
                proc.stdout.read(1)  # the newline git adds after the content
                return data
        except (OSError, ValueError):
            pass
        return None

    def read(self, record_path, commit):
        """The record at `record_path` in `commit`, as a dict. Any failure is BAD_INDEX.

        The caller gets a copy, so changing it can't change what the next read sees.
        """
        if (not isinstance(record_path, str) or not record_path or "\n" in record_path
                or not isinstance(commit, str) or not _COMMIT.fullmatch(commit)):
            raise IndexProblem("BAD_INDEX", "a vetting record is named with a bad path or commit")
        key = (commit, record_path)
        if key not in self._cache:
            data = self._blob("%s:%s" % (commit, record_path))
            if data is None:
                raise IndexProblem("BAD_INDEX", "no vetting record at %s in commit %s" % (record_path, commit))
            try:
                doc = json.loads(data)
            except ValueError:
                raise IndexProblem("BAD_INDEX", "the vetting record at %s is not JSON" % record_path)
            if not isinstance(doc, dict):
                raise IndexProblem("BAD_INDEX", "the vetting record at %s is not a JSON object" % record_path)
            self._cache[key] = doc
        return copy.deepcopy(self._cache[key])

    def close(self):
        proc, self._proc = self._proc, None
        if proc is not None:
            proc.stdin.close()
            proc.stdout.close()
            proc.wait()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@dataclasses.dataclass(frozen=True)
class Item:
    """One approved item: the S1 entry, plus its catalog join and derived name."""
    sha256: str
    kind: str
    product_id: object
    approved: dict
    record: dict
    vetting: dict
    decision: dict
    approval: dict
    promoted_at: str
    pipeline: dict
    seen: list
    size: int
    name: str
    platform: object = None
    gpg_key: object = None
    catalog_entry: object = None
    catalog_value: object = None


def _bad(where, message):
    return IndexProblem("BAD_INDEX", "%s: %s" % (where, message))


def _name(entry, where):
    kind, approved = entry["kind"], entry["approved"]
    if not isinstance(approved, dict):
        raise _bad(where, "approved is not an object")

    def text(key):
        value = approved.get(key)
        if not isinstance(value, str) or not value:
            raise _bad(where, "a %s entry needs approved.%s" % (kind, key))
        return value

    if kind == "file":
        return text("path").rsplit("/", 1)[-1]
    if kind == "image":
        return "%s:%s" % (text("ref"), text("tag"))
    return text("namespace")


def _item(entry, where, records):
    """Check one entry's fields and join it with its record."""
    if not isinstance(entry, dict):
        raise _bad(where, "the entry is not a JSON object")
    for field in _REQUIRED:
        if field not in entry:
            raise _bad(where, "missing %s" % field)
    sha, kind = entry["sha256"], entry["kind"]
    if not isinstance(sha, str) or not _HEX64.fullmatch(sha):
        raise _bad(where, "sha256 is not 64 hex digits")
    if kind not in _KINDS:
        raise _bad(where, "kind is not one of %s" % ", ".join(_KINDS))
    size = entry["size_bytes"]
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise _bad(where, "size_bytes is not a whole number")
    if kind == "image" and not isinstance(entry.get("platform"), str):
        raise _bad(where, "an image entry needs a platform")
    pid = entry["product_id"]
    if pid is not None and not isinstance(pid, str):
        raise _bad(where, "product_id is not a string or null")
    for field in ("approved", "record", "vetting", "decision", "approval", "pipeline"):
        if not isinstance(entry[field], dict):
            raise _bad(where, "%s is not an object" % field)
    if not isinstance(entry["seen"], list):
        raise _bad(where, "seen is not a list")
    name = _name(entry, where)
    gpg_key = entry.get("gpg_key")
    if kind == "file" and entry["approved"]["path"].endswith(".rpm") and not isinstance(gpg_key, dict):
        raise _bad(where, "an RPM entry needs gpg_key")

    vetting = entry["vetting"]
    doc = records.read(vetting.get("record_path"), vetting.get("commit"))
    match = doc.get("catalog_match")
    if match is not None and not (isinstance(match, dict) and isinstance(match.get("entry"), str)
                                  and isinstance(match.get("value"), str)):
        raise _bad(where, "the record's catalog_match is not an entry and a value")
    return Item(
        sha256=sha, kind=kind, product_id=pid, approved=entry["approved"], record=entry["record"],
        vetting=vetting, decision=entry["decision"], approval=entry["approval"],
        promoted_at=entry["promoted_at"], pipeline=entry["pipeline"], seen=entry["seen"],
        size=size, name=name, platform=entry.get("platform"), gpg_key=gpg_key,
        catalog_entry=match["entry"] if match else None,
        catalog_value=match["value"] if match else None)


class Index:
    """The approved items at one promotions commit."""

    def __init__(self, commit, items, records):
        self.commit = commit
        self._records = records
        self._items = sorted(items, key=lambda item: item.sha256)
        self._by_sha = {item.sha256: item for item in self._items}

    def __len__(self):
        return len(self._items)

    def by_sha256(self, hex64):
        return self._by_sha.get(hex64)

    def for_product(self, pid):
        """Items of one product. An item with no product never matches."""
        if pid is None:
            return []
        return [item for item in self._items if item.product_id == pid]

    def for_catalog(self, entry_id):
        """Items whose record matched this catalog entry. This is the join."""
        if entry_id is None:
            return []
        return [item for item in self._items if item.catalog_entry == entry_id]

    def by_name(self, catalog_entry, name):
        return [item for item in self.for_catalog(catalog_entry) if item.name == name]

    def record(self, item):
        """The item's full vetting record."""
        return self._records.read(item.vetting["record_path"], item.vetting["commit"])


def load(root, commit, records):
    """Read every approved entry under `root` (a clone of `promotions`) and join its record.

    `commit` is the promotions commit `root` is at. It goes into the lock as
    `approved_index_commit`, so the lock says which index it used.
    """
    if not os.path.isdir(root):
        raise IndexProblem("BAD_INDEX", "the promotions clone is not a folder")
    base = os.path.join(root, "approved", "sha256")
    items, seen = [], {}
    if os.path.isdir(base):
        for shard in sorted(os.listdir(base)):
            folder = os.path.join(base, shard)
            if not _HEX2.fullmatch(shard) or not os.path.isdir(folder):
                continue
            for fname in sorted(os.listdir(folder)):
                named = _ENTRY_FILE.fullmatch(fname)
                if not named:
                    continue
                where = "approved/sha256/%s/%s" % (shard, fname)
                try:
                    with open(os.path.join(folder, fname), "rb") as fh:
                        entry = json.loads(fh.read())
                except ValueError:
                    raise _bad(where, "not JSON")
                item = _item(entry, where, records)
                if item.sha256 != named.group(1):
                    raise _bad(where, "the file name and the entry's sha256 differ")
                first = seen.get(item.sha256)
                if first is not None:
                    if first.product_id != item.product_id:
                        raise IndexProblem(
                            "AMBIGUOUS", "hash %s is approved for two products" % item.sha256)
                    raise _bad(where, "a second entry for hash %s" % item.sha256)
                seen[item.sha256] = item
                items.append(item)
    return Index(commit, items, records)


def pick(items, version_of, cmp):
    """The one approved candidate: the newest by `cmp(version_a, version_b)`.

    `version_of(item)` gives an item's version. Items with the same `approved` block are parts
    of one set (the archives of one OpenShift set), so they count as one candidate. If the
    newest version belongs to two candidates, the bot can't choose, so that is AMBIGUOUS.
    """
    candidates = {}
    for item in sorted(items, key=lambda i: i.sha256):
        candidates.setdefault(json.dumps(item.approved, sort_keys=True), item)
    if not candidates:
        raise ValueError("no candidates to pick from")
    ranked = sorted(((version_of(item), item) for item in candidates.values()),
                    key=cmp_to_key(lambda a, b: cmp(b[0], a[0])))
    if len(ranked) > 1 and cmp(ranked[0][0], ranked[1][0]) == 0:
        first, second = ranked[0][1], ranked[1][1]
        raise IndexProblem(
            "AMBIGUOUS", "%s and %s are both %s, version %s" % (
                first.sha256, second.sha256, first.name, ranked[0][0]))
    return ranked[0][1]
