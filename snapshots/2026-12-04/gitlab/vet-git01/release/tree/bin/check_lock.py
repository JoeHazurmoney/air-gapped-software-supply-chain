"""Check a manifest's lock file (story P1-F1-S8).

The MR pipeline of `manifests` runs this, and so does the bundle build, so a hand-edited or
stale lock can never merge. It reads only folders and files. It makes no network call and
reads no token, because anyone who can push a branch can change an MR pipeline.

Four checks, in this order:
1. The lock exists, it parses, and its `manifest_sha256` and `system` match the manifest. A
   missing lock passes only while main has none for that target (the first lock). Only `mr`
   mode allows that. The build always needs a lock.
2. Each manifest entry has one lock entry, and each pin equals the lock's `pinned`.
3. Each file, metadata file, image and OpenShift archive in the lock is in the approved index.
   It has the same sha256 and the same place in the store. Its size equals the index entry's
   `size_bytes` (the vetting record has no size). Its vetting record names this catalog
   entry in `catalog_match.entry`; a null `catalog_match` is not approved (Ruling C).
4. (`mr` mode only.) Each entry equals a fresh resolution, or equals main's entry and is held.
   If the resolver reports an error for an entry, the lock is not fresh and the entry fails.

An entry that already has a finding from check 2 or 3 is not checked again in check 4, so one
mistake gives one finding.

The lock has no `product_id` field. An image's store name is the product id, so the store
check covers it. A file's store path holds the hash and the file name.

Python 3.12, standard library plus PyYAML.

    check_lock.py --catalog DIR --index DIR --records DIR --main-lock-dir DIR --mode mr MANIFEST...

`--catalog` is the catalog's entries folder. `--index` is a clone of `promotions`. `--records`
is a clone of `bundles` on its `vetting` branch. `--main-lock-dir` is the folder that holds
main's lock files (`<target>.resolved.yaml`). It is required in `mr` mode, because leaving it
out would let a missing lock pass. Each manifest's lock is `lockfiles/<target>.resolved.yaml`
beside the manifest. The target is the manifest's file name without its extension.
It prints one line per finding and exits 1 if there is any.
"""
import argparse
import dataclasses
import json
import os
import re
import subprocess
import sys

import yaml

import approved_index
import lockfile
import resolve
from approved_index import IndexProblem, Records
from lockfile import LockError

# The spec's closed list of codes. Nothing else is reported.
CODES = ("NO_LOCK", "LOCK_STALE", "PIN_MISMATCH", "NOT_APPROVED", "NOT_RESOLVED",
         "NO_APPROVED_CONTENT", "CHANNEL_MISMATCH", "UNKNOWN_CHANNEL_KEY", "UNSUPPORTED_ENTRY",
         "STORE_MISMATCH", "AMBIGUOUS", "BAD_INDEX")
MODES = ("mr", "build")
_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclasses.dataclass(frozen=True)
class Finding:
    """One problem. `entry` is the catalog id, or None when the whole lock is the problem."""
    code: str
    entry: object
    message: str

    def __str__(self):
        where = " [%s]" % self.entry if self.entry else ""
        return "%s%s: %s" % (self.code, where, " ".join(str(self.message).split()))


def _show(value):
    return json.dumps(value, sort_keys=True)


# ---- Check 3: one lock entry against the index ----

class _EntryCheck:
    """Check the rows of one lock entry against the approved index."""

    def __init__(self, entry, index):
        self.entry, self.cid, self.index, self.found = entry, entry["catalog"], index, []

    def add(self, code, message):
        self.found.append(Finding(code, self.cid, message))

    def rows(self, owner, key):
        """A list of mappings from `owner[key]`. A wrong shape is one finding and no rows."""
        value = owner.get(key)
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            self.add("LOCK_STALE", "%s must be a list of mappings" % key)
            return []
        return value

    def item(self, label, row, sha, kind):
        """The index item for a row, after the checks every row shares. None if there is none."""
        if not isinstance(sha, str) or not _HEX64.fullmatch(sha):
            self.add("NOT_APPROVED", "%s has no valid sha256" % label)
            return None
        item = self.index.by_sha256(sha)
        if item is None:
            self.add("NOT_APPROVED", "%s (sha256 %s) is not in the approved index" % (label, sha))
            return None
        if item.kind != kind:
            self.add("NOT_APPROVED", "%s is of kind %s in the approved index, not %s" % (label, item.kind, kind))
            return None
        if item.catalog_entry is None:
            self.add("NOT_APPROVED", "%s: its vetting record has no catalog match, so it is not "
                     "approved for any catalog entry" % label)
        elif item.catalog_entry != self.cid:
            self.add("NOT_APPROVED", "%s: its vetting record matched catalog entry %s, not %s"
                     % (label, item.catalog_entry, self.cid))
        size = row.get("size")
        if type(size) is not int or size != item.size:
            self.add("NOT_APPROVED", "%s has size %r, but the approved index says %d bytes"
                     % (label, size, item.size))
        if row.get("drop") != item.vetting.get("drop"):
            self.add("NOT_APPROVED", "%s names drop %r, but the approved index says %r"
                     % (label, row.get("drop"), item.vetting.get("drop")))
        if row.get("record") != item.record.get("path"):
            self.add("NOT_APPROVED", "%s names record %r, but the approved index says %r"
                     % (label, row.get("record"), item.record.get("path")))
        return item

    def store(self, label, row, want):
        if row.get("store") != want:
            self.add("NOT_APPROVED", "%s is stored at %s, but the approved index says %s"
                     % (label, _show(row.get("store")), _show(want)))

    def run(self):
        entry = self.entry
        count = 0
        file_rows = self.rows(entry, "files")
        file_items = []
        for row in file_rows:
            count += 1
            label = "file %s" % row.get("name")
            item = self.item(label, row, row.get("sha256"), "file")
            if item:
                file_items.append(item)
                self.store(label, row, {"repo": item.approved.get("repository"), "path": item.approved.get("path")})
        for row in self.rows(entry, "metadata"):
            count += 1
            label = "metadata file %s" % row.get("name")
            item = self.item(label, row, row.get("sha256"), "file")
            if item:
                self.store(label, row, {"repo": item.approved.get("repository"), "path": item.approved.get("path")})
        for row in self.rows(entry, "images"):
            count += 1
            label = "image %s (%s)" % (row.get("ref"), row.get("platform"))
            digest = row.get("digest")
            sha = digest[len("sha256:"):] if isinstance(digest, str) and digest.startswith("sha256:") else None
            item = self.item(label, row, sha, "image")
            if item:
                if row.get("platform") != item.platform:
                    self.add("NOT_APPROVED", "%s has platform %r, but the approved index says %r"
                             % (label, row.get("platform"), item.platform))
                self.store(label, row, {"repo": item.approved.get("repository"),
                                        "name": item.approved.get("ref"), "tag": item.approved.get("tag")})
        count += self.ocp()
        if len(file_items) == len(file_rows):
            self.gpg_key(file_items)
        if count == 0 and not self.found:
            self.add("LOCK_STALE", "the entry locks no file, image or archive")
        return self.found

    def ocp(self):
        """Check the ocp block. Returns how many archives it locks."""
        entry = self.entry
        block = entry.get("ocp")
        if entry.get("ecosystem") != "ocp" and block is None:
            return 0
        archives = self.rows(block, "archives") if isinstance(block, dict) else []
        if not archives:
            self.add("LOCK_STALE", "an ocp entry needs an ocp block with archives")
            return 0
        items = []
        for row in archives:
            item = self.item("ocp archive %s" % str(row.get("sha256"))[:12], row, row.get("sha256"), "ocp-archive")
            if item:
                items.append(item)
        if len({_show(i.approved) for i in items}) > 1:
            self.add("NOT_APPROVED", "the ocp archives come from more than one approved set")
        elif items:
            want = {"repo": resolve.STORE_RAW, "path": items[0].approved.get("set_json")}
            if block.get("set_json") != want:
                self.add("NOT_APPROVED", "set_json is %s, but the approved index says %s"
                         % (_show(block.get("set_json")), _show(want)))
        return len(archives)

    def gpg_key(self, file_items):
        """The vendor key must be the one the approved packages carry."""
        carried = {(i.gpg_key.get("sha256"), i.gpg_key.get("path")) for i in file_items
                   if isinstance(i.gpg_key, dict)}
        key = self.entry.get("gpg_key")
        if len(carried) > 1:
            self.add("AMBIGUOUS", "the approved packages of this entry carry %d different keys" % len(carried))
        elif key is None:
            if carried:
                self.add("NOT_APPROVED", "the entry has no gpg_key, but its approved packages carry one")
        else:
            store = key.get("store") if isinstance(key, dict) else None
            store = store if isinstance(store, dict) else {}
            if ((key.get("sha256") if isinstance(key, dict) else None, store.get("path")) not in carried
                    or store.get("repo") != resolve.STORE_RAW):
                self.add("NOT_APPROVED", "gpg_key %s is not the key the approved packages carry" % _show(key))


# ---- The four checks ----

def _read_manifest(manifest_text):
    """-> (manifest dict, None), or (None, a message)."""
    try:
        manifest = yaml.safe_load(manifest_text)
    except yaml.YAMLError as exc:
        return None, "the manifest is not valid YAML: %s" % exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
        return None, "the manifest must be a mapping with an `entries` list"
    return manifest, None


def _missing(mode, main_lock):
    if mode == "mr" and main_lock is None:
        return []  # The first lock: main has none either.
    why = "main already has a lock for this target" if main_lock is not None else "the build needs a lock"
    return [Finding("NO_LOCK", None, "there is no lock file for this manifest, and %s" % why)]


def _differs(a, b, ignore):
    keys = [k for k in sorted(set(a) | set(b), key=str) if k not in ignore and a.get(k) != b.get(k)]
    return ", ".join(str(k) for k in keys) or "the order of its rows"


def _freshness(manifest, lock, lock_by_id, main_lock, catalog, index, skip):
    """Check 4. `skip` holds the ids that already have a finding."""
    out = []
    if not all(isinstance(e, dict) for e in manifest["entries"]):
        return out
    meta = {"manifest_sha256": lock["manifest_sha256"], "catalog_commit": lock["catalog_commit"]}
    result = resolve.resolve(manifest, catalog, index, main_lock, meta)
    fresh = {e["catalog"]: e for e in result.lock["entries"]}
    main_by_id = {e["catalog"]: e for e in (main_lock or {}).get("entries") or []}
    for entry in lock["entries"]:
        cid = entry["catalog"]
        if cid in skip:
            continue
        if cid in result.errors:
            out.append(Finding(result.errors[cid], cid, "the lock is not fresh, the resolver says: %s" % result.messages[cid]))
            continue
        want = fresh.get(cid)
        if want is None:
            out.append(Finding("NOT_RESOLVED", cid, "the resolver gave no entry for it"))
        elif entry.get("state") == "held":
            main_entry = main_by_id.get(cid)
            # A held entry is main's entry. Only `state` and `waiting` may differ.
            if main_entry is None or not lockfile.entries_equal(entry, main_entry, ignore=("waiting", "state")):
                out.append(Finding("NOT_RESOLVED", cid, "a held entry must equal main's lock entry, but it differs in: %s"
                                   % (_differs(entry, main_entry or {}, ("waiting", "state")))))
            elif want.get("state") != "held":
                out.append(Finding("NOT_RESOLVED", cid, "everything this entry waits for is approved now, so the "
                                   "lock is stale. Run the bot again"))
        elif entry.get("state") != "current":
            out.append(Finding("LOCK_STALE", cid, "state is %r, it must be current or held" % (entry.get("state"),)))
        elif want.get("state") != "current":
            out.append(Finding("NOT_RESOLVED", cid, "some of its content is not approved yet, so the entry must be "
                               "held at main's entry, not current"))
        elif not lockfile.entries_equal(entry, want, ignore=()):
            out.append(Finding("NOT_RESOLVED", cid, "the entry is stale: it differs from a fresh resolution in: %s"
                               % _differs(entry, want, ())))
    return out


def check(manifest_text, lock_text, catalog, index, main_lock, mode):
    """Return the findings for one manifest. An empty list means the lock passes.

    `manifest_text` is the manifest's bytes. `lock_text` is the lock's text, or None if the file
    is missing. `catalog` is {id: entry}. `index` is an `approved_index.Index`. `main_lock` is
    main's parsed lock for this target, or None. `mode` is `mr` (all four checks) or `build`
    (checks 1 to 3).
    """
    if mode not in MODES:
        raise ValueError("mode must be one of %s" % ", ".join(MODES))
    if isinstance(manifest_text, str):
        manifest_text = manifest_text.encode("utf-8")
    manifest, problem = _read_manifest(manifest_text)
    if problem:
        return [Finding("NOT_RESOLVED", None, problem)]

    # Check 1.
    try:
        lock = lockfile.load(lock_text)
    except LockError as exc:
        if exc.code == "NO_LOCK":
            return _missing(mode, main_lock)
        return [Finding(exc.code, None, exc.message)]
    findings = []
    seen_hash = lockfile.manifest_sha256(manifest_text)
    if lock["manifest_sha256"] != seen_hash:
        findings.append(Finding("LOCK_STALE", None, "the lock was made for another manifest: it says %s, the manifest "
                                "is %s" % (lock["manifest_sha256"], seen_hash)))
    if lock["system"] != manifest.get("system"):
        findings.append(Finding("LOCK_STALE", None, "the lock is for system %r, the manifest is for %r"
                                % (lock["system"], manifest.get("system"))))

    # Check 2.
    lock_by_id = {e["catalog"]: e for e in lock["entries"]}
    bad, wanted = set(), set()
    for number, me in enumerate(manifest["entries"], 1):
        cid = me.get("catalog") if isinstance(me, dict) else None
        if not isinstance(cid, str) or not cid:
            findings.append(Finding("NOT_RESOLVED", None, "manifest entry %d has no catalog id" % number))
            continue
        if cid in wanted:
            findings.append(Finding("NOT_RESOLVED", cid, "the manifest lists this entry more than once"))
            bad.add(cid)
            continue
        wanted.add(cid)
        entry = lock_by_id.get(cid)
        if entry is None:
            findings.append(Finding("LOCK_STALE", cid, "the lock has no entry for this manifest entry"))
            bad.add(cid)
        elif "pinned" in me:
            if entry.get("mode") != "pinned" or entry.get("pinned") != me["pinned"]:
                findings.append(Finding("PIN_MISMATCH", cid, "the manifest pins %r, the lock has %s" % (
                    me["pinned"], "pin %r" % (entry.get("pinned"),) if entry.get("mode") == "pinned"
                    else "a %s entry, not a pin" % entry.get("mode"))))
                bad.add(cid)
        elif entry.get("mode") != "channel" or entry.get("channel") != me.get("channel"):
            findings.append(Finding("LOCK_STALE", cid, "the lock's channel is %s, the manifest's is %s" % (
                _show(entry.get("channel")), _show(me.get("channel")))))
            bad.add(cid)
    for cid in lock_by_id:
        if cid not in wanted:
            findings.append(Finding("LOCK_STALE", cid, "the lock has an entry the manifest does not list"))
            bad.add(cid)

    # Check 3.
    for entry in lock["entries"]:
        found = _EntryCheck(entry, index).run()
        if found:
            bad.add(entry["catalog"])
        findings += found

    # Check 4.
    if mode == "mr":
        findings += _freshness(manifest, lock, lock_by_id, main_lock, catalog, index, bad)
    return findings


# ---- Command line ----

def _read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _commit(folder):
    """The commit a clone is at. It only goes into a header, so a folder that is no clone gives ''."""
    try:
        done = subprocess.run(["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True,
                              env=approved_index.git_env())
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _parser():
    parser = argparse.ArgumentParser(description="Check manifests' lock files against the catalog, the "
                                     "approved index and the vetting records.")
    parser.add_argument("--catalog", required=True, help="the catalog's entries folder")
    parser.add_argument("--index", required=True, help="a clone of the promotions project")
    parser.add_argument("--records", required=True, help="a clone of the bundles project, vetting branch")
    parser.add_argument("--main-lock-dir", help="the folder with main's <target>.resolved.yaml files (needed for mr)")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("manifests", nargs="+", metavar="MANIFEST")
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    if args.mode == "mr" and not args.main_lock_dir:
        parser.error("--main-lock-dir is needed in mr mode: without it a missing lock would pass")
    try:
        catalog = resolve.load_catalog(args.catalog)
    except (OSError, yaml.YAMLError) as exc:
        print("check_lock: cannot read the catalog: %s" % exc, file=sys.stderr)
        return 2
    count = 0
    try:
        with Records(args.records) as records:
            index = approved_index.load(args.index, _commit(args.index), records)
            for path in args.manifests:
                target = os.path.splitext(os.path.basename(path))[0]
                try:
                    with open(path, "rb") as fh:
                        manifest_text = fh.read()
                except OSError as exc:
                    print("check_lock: cannot read %s: %s" % (path, exc), file=sys.stderr)
                    return 2
                lock_text = _read_text(os.path.join(os.path.dirname(path), "lockfiles", target + ".resolved.yaml"))
                main_lock = None
                findings = []
                if args.main_lock_dir:
                    main_text = _read_text(os.path.join(args.main_lock_dir, target + ".resolved.yaml"))
                    if main_text is not None:
                        try:
                            main_lock = lockfile.load(main_text)
                        except LockError as exc:
                            findings.append(Finding("LOCK_STALE", None, "main's lock cannot be read: %s" % exc.message))
                if not findings:
                    findings = check(manifest_text, lock_text, catalog, index, main_lock, args.mode)
                for found in findings:
                    print("%s: %s" % (path, found))
                count += len(findings)
    except IndexProblem as exc:
        print("%s: %s" % (args.index, Finding(exc.code, None, exc.message)))
        return 1
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
