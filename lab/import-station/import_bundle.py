"""The import station's checks (story P1-F7-S2, #159).

`find_bundle` finds the one bundle on the transfer media. `verify` checks every file of it, with no
write to the store, and returns a `Plan` that the load step follows. A failure raises `BundleError`
with one of the short codes the wrapper prints as `REFUSED <code>`.

What `verify` does, in order:
1. Read `BUNDLE-MANIFEST` and check its paths (BAD_MANIFEST).
2. Walk the tree: only listed regular files (EXTRA_FILE, NOT_A_FILE). This is before any hash is read,
   so a named pipe or a link can't stall or fool the hash check.
3. Read any extra checksum lists, `BUNDLE-MANIFEST.sha384` and `.sha512` (BAD_MANIFEST). Each must be
   named in `BUNDLE-MANIFEST`, have lines of `<lower hex of its length>  <path>`, and name the same paths
   as `BUNDLE-MANIFEST` less the extra lists. Any other `BUNDLE-MANIFEST.*` file is refused. This is
   still before any hash is read.
4. `sha256sum --check --strict --quiet BUNDLE-MANIFEST` in the bundle folder (HASH_MISMATCH). Then
   `sha384sum` or `sha512sum` runs the same check on each extra list (HASH_MISMATCH). `BUNDLE-MANIFEST`
   names the extra lists, so a changed list fails the first check.
5. Read `bundle-manifest.json` and `resolved.yaml`. Check the manifest rules (BAD_MANIFEST) and that
   every file `bundle-manifest.json` lists is in `BUNDLE-MANIFEST` with the same hash (LOCK_FILE_MISSING).
6. Check the images: each lock row has an archive whose own digest matches (IMAGE_MISSING). Check the
   tags and work out each catalog's `stable` tag.
7. Check the name was not imported before (NAME_REUSED), or was imported with the same hash.
8. Check the store answers and has room, and the scratch folder has room (STORE_DOWN, NO_SPACE).

`load` then puts the bundle's files and images into the store, following the Plan and writing a journal
first (LOAD_FAILED, READBACK_MISMATCH). `snapshot` records what the store holds, for the rollback check.

`main` runs the steps in order and prints one JSON record. After the load it asks the host wrapper to
run the closure check (`CLOSURE <bundle>` on its own line, then a wait for `/state/closure.reply`;
NOT_CLOSED). A good answer lets `commit` move the tags, write the alias file in place and record the
import (COMMIT_FAILED). Any failure after the first write runs `rollback`, which undoes what the
journal lists and compares a new snapshot with the one taken before (ROLLBACK_INCOMPLETE).

Nothing here reads the lock's `ocp.archives` hashes. They name the DMZ's tars, and the bundle holds the
re-mirrored `mirror_000001.tar`, which `bundle-manifest.json` lists with its own hash.

Python 3.12, standard library plus PyYAML.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field

import yaml

import archive

SPACE_MARGIN = 0.10
LABEL_MAX = 200
MEDIA_ID = "m2"
# Nexus search is indexed a little after a write. A lookup right after a write tries LAG_TRIES times,
# LAG_DELAY seconds apart: about 10 seconds in all.
LAG_TRIES = 6
LAG_DELAY = 2.0
CLOSURE_WAIT = 1800     # seconds the import waits for the closure check's answer
CLOSURE_POLL = 2.0
NAME_RE = re.compile(r"target-a-[0-9]{4}\.[0-9]{2}-[0-9]+")
SUMS_NAME = "BUNDLE-MANIFEST"
SUMS_LINE = re.compile(r"([0-9a-f]{64})  (.+)", re.DOTALL)
# The extra lists a bundle may carry beside BUNDLE-MANIFEST: suffix -> the tool that checks it. The hex
# length of each digest is below. The station has no digests module, so these are written out here.
EXTRA_SUMS = {"sha384": "sha384sum", "sha512": "sha512sum"}
EXTRA_LINES = {"sha384": re.compile(r"([0-9a-f]{96})  (.+)", re.DOTALL),
               "sha512": re.compile(r"([0-9a-f]{128})  (.+)", re.DOTALL)}
CATALOG_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
TAG_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
DIGEST_RE = re.compile(r"sha256:([0-9a-f]{64})")
MAX_DOC_BYTES = 64 * 1024 * 1024
MAX_PATH = 1024
MAX_PART = 255


class BundleError(Exception):
    """A refusal. `code` is one of the codes in the plan. `path` is the first bad file or name, and
    `message` says why. Both are cleaned of control characters and cut to LABEL_MAX characters,
    because the text came from the media and goes to a log."""

    def __init__(self, code, path="", message=""):
        self.code = code
        self.path = clean(path)
        self.message = clean(message)
        text = code
        if self.path:
            text += " " + self.path
        if self.message:
            text += " (" + self.message + ")"
        super().__init__(text)


def clean(text, limit=LABEL_MAX):
    """`text` with every character that is not printable replaced by `?`, cut to `limit` characters."""
    text = str(text)[:limit]
    return "".join(c if c.isprintable() else "?" for c in text)


@dataclass
class Image:
    catalog: str
    ref: str
    version: object
    platform: str
    digest: str
    form: str       # "oci" or "docker-v2"
    archive: str    # the absolute path of the archive on the media
    tag: str        # the docker tag this image gets (R3)


@dataclass
class Plan:
    path: str                  # the bundle folder
    name: str                  # its name, which is also the manifest's bundle.name
    manifest: dict             # bundle-manifest.json
    lock: dict                 # resolved.yaml
    manifest_sha256: str       # sha256 of BUNDLE-MANIFEST: the bundle's identity in the record
    files: dict                # bundle path -> raw-hosted path (no images)
    sums: dict                 # bundle path -> sha256, from BUNDLE-MANIFEST. BUNDLE-MANIFEST itself is not in it.
    size: int                  # bytes of every file, BUNDLE-MANIFEST and the images included
    images: list = field(default_factory=list)
    stable: dict = field(default_factory=dict)   # catalog -> the tag that `<catalog>:stable` follows
    counts: dict = field(default_factory=dict)
    already_imported: bool = False


# --- finding the bundle ------------------------------------------------------------------------------

def find_bundle(root):
    """The path of the only bundle folder under `root`.

    NO_BUNDLE when there is none, when `MEDIA-ID` is missing or does not say `m2`, or when any entry
    ends in `.partial` (a write that did not finish). MANY_BUNDLES when two folders match.
    """
    try:
        names = sorted(os.listdir(root))
    except OSError as err:
        raise BundleError("NO_BUNDLE", root, type(err).__name__)
    id_path = os.path.join(root, "MEDIA-ID")
    try:
        if not os.path.isfile(id_path) or os.path.islink(id_path):
            raise OSError("not a file")
        with open(id_path, "rb") as fh:
            media_id = fh.read(64)
    except OSError:
        raise BundleError("NO_BUNDLE", "MEDIA-ID", "missing")
    if media_id.strip() != MEDIA_ID.encode("ascii"):
        raise BundleError("NO_BUNDLE", "MEDIA-ID", "this is not the m2 media")
    for name in names:
        if name.endswith(".partial"):
            raise BundleError("NO_BUNDLE", name, "an unfinished write")
    found = [n for n in names if NAME_RE.fullmatch(n) and os.path.isdir(os.path.join(root, n))
             and not os.path.islink(os.path.join(root, n))]
    if not found:
        raise BundleError("NO_BUNDLE", root, "no bundle folder")
    if len(found) > 1:
        raise BundleError("MANY_BUNDLES", ", ".join(found))
    return os.path.join(root, found[0])


# --- helpers -------------------------------------------------------------------------------------------

def natural_key(version):
    """A sort key: digit runs compare as numbers, other runs as text, so v1.10.0 is above v1.9.0."""
    parts = re.split(r"([0-9]+)", str(version))
    return [int(p) if i % 2 else p for i, p in enumerate(parts)]


def _bad_path(path):
    """True when `path` is not a safe bundle path: relative, no `..` or empty part, no control character."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH or path.startswith("/") or "\\" in path:
        return True
    for part in path.split("/"):
        if part in ("", ".", "..") or len(part) > MAX_PART or any(ord(c) < 32 or ord(c) == 127 for c in part):
            return True
    return False


def _safe_path(path, what="a path"):
    if _bad_path(path):
        raise BundleError("BAD_MANIFEST", path if isinstance(path, str) else repr(path), "unsafe %s" % what)
    return path


def _read_sums(bundle):
    """BUNDLE-MANIFEST as `{path: sha256}`. Every line must be `<64 hex>  <safe path>`, with no repeat."""
    path = os.path.join(bundle, SUMS_NAME)
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            raise OSError("not a file")
        if os.path.getsize(path) > MAX_DOC_BYTES:
            raise BundleError("BAD_MANIFEST", SUMS_NAME, "too big")
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        raise BundleError("BAD_MANIFEST", SUMS_NAME, "missing")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BundleError("BAD_MANIFEST", SUMS_NAME, "not UTF-8")
    sums = {}
    for line in text.split("\n")[:-1] if text.endswith("\n") else text.split("\n"):
        match = SUMS_LINE.fullmatch(line)
        if not match:
            raise BundleError("BAD_MANIFEST", line, "a line of %s is not '<sha256>  <path>'" % SUMS_NAME)
        rel = _safe_path(match.group(2), "path in %s" % SUMS_NAME)
        if rel == SUMS_NAME or rel in sums:
            raise BundleError("BAD_MANIFEST", rel, "listed twice or lists itself")
        sums[rel] = match.group(1)
    return sums, raw


def _walk_tree(bundle, sums):
    """Check the tree holds only listed regular files. Return the total size of what is there."""
    size = 0
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            entries = sorted(os.scandir(os.path.join(bundle, rel_dir) if rel_dir else bundle),
                             key=lambda e: e.name)
        except OSError as err:
            raise BundleError("NOT_A_FILE", rel_dir, type(err).__name__)
        for entry in entries:
            rel = rel_dir + "/" + entry.name if rel_dir else entry.name
            try:
                if entry.is_symlink():
                    raise BundleError("NOT_A_FILE", rel, "a link")
                if entry.is_dir(follow_symlinks=False):
                    stack.append(rel)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    raise BundleError("NOT_A_FILE", rel, "not a regular file")
                if rel != SUMS_NAME and rel not in sums:
                    raise BundleError("EXTRA_FILE", rel, "not in %s" % SUMS_NAME)
                size += entry.stat(follow_symlinks=False).st_size
            except OSError as err:
                raise BundleError("NOT_A_FILE", rel, type(err).__name__)
    return size


def _read_extra_lists(bundle, sums):
    """Check every `BUNDLE-MANIFEST.*` file at the bundle root. Return `[(file name, tool)]`, sorted.

    A suffix that is not in EXTRA_SUMS is BAD_MANIFEST. Each list must have lines of
    `<lower hex of the right length>  <safe path>`, no repeat, and name exactly the paths of
    `BUNDLE-MANIFEST` less the extra lists. It reads text only, so it runs before any hash check.
    `_walk_tree` has run, so each list is a listed regular file; a list `BUNDLE-MANIFEST` does not name is
    an EXTRA_FILE there, never seen here.
    """
    prefix = SUMS_NAME + "."
    try:
        names = sorted(n for n in os.listdir(bundle) if n.startswith(prefix))
    except OSError as err:
        raise BundleError("NOT_A_FILE", "", type(err).__name__)
    names = [n for n in names if os.path.isfile(os.path.join(bundle, n))]
    for name in names:
        if name[len(prefix):] not in EXTRA_SUMS:
            raise BundleError("BAD_MANIFEST", name, "not a checksum list this station knows")
    expect = {p for p in sums if "/" not in p and p.startswith(prefix)}
    named = set(names)
    if named != expect:  # not reached after _walk_tree; kept so the rule does not depend on it
        raise BundleError("BAD_MANIFEST", sorted(named ^ expect)[0], "not in %s" % SUMS_NAME)
    wanted = {p for p in sums if p not in expect}
    found = []
    for name in names:
        alg = name[len(prefix):]
        path = os.path.join(bundle, name)
        try:
            if os.path.getsize(path) > MAX_DOC_BYTES:
                raise BundleError("BAD_MANIFEST", name, "too big")
            with open(path, "rb") as fh:
                text = fh.read().decode("utf-8")
        except OSError:
            raise BundleError("BAD_MANIFEST", name, "cannot be read")
        except UnicodeDecodeError:
            raise BundleError("BAD_MANIFEST", name, "not UTF-8")
        listed = set()
        for line in text.split("\n")[:-1] if text.endswith("\n") else text.split("\n"):
            match = EXTRA_LINES[alg].fullmatch(line)
            if not match:
                raise BundleError("BAD_MANIFEST", line, "a line of %s is not '<%s>  <path>'" % (name, alg))
            rel = _safe_path(match.group(2), "path in %s" % name)
            if rel in listed:
                raise BundleError("BAD_MANIFEST", rel, "listed twice in %s" % name)
            listed.add(rel)
        if listed != wanted:
            diff = sorted(listed ^ wanted)[0]
            raise BundleError("BAD_MANIFEST", diff, "%s does not name the same files as %s" % (name, SUMS_NAME))
        found.append((name, EXTRA_SUMS[alg]))
    return found


def _check_list(bundle, run, tool, name):
    """Run `<tool> --check --strict --quiet <name>` in the bundle folder. HASH_MISMATCH on any failure."""
    try:
        done = run([tool, "--check", "--strict", "--quiet", name], cwd=bundle,
                   capture_output=True, encoding="utf-8", errors="replace")
    except OSError as err:
        raise BundleError("HASH_MISMATCH", name, "%s did not run (%s)" % (tool, type(err).__name__))
    if done.returncode == 0:
        return
    first = ""
    for line in (done.stdout or "").splitlines():
        if line.endswith(": FAILED") or ": FAILED" in line:
            first = line.rsplit(": FAILED", 1)[0]
            break
    if not first:
        first = ((done.stderr or "").splitlines() or [""])[0]
    raise BundleError("HASH_MISMATCH", first, "%s failed" % tool)


def _check_hashes(bundle, run, extra=()):
    """The SHA-256 list first, then each extra list `[(name, tool)]`."""
    _check_list(bundle, run, "sha256sum", SUMS_NAME)
    for name, tool in extra:
        _check_list(bundle, run, tool, name)


def _load_doc(bundle, name, loader):
    path = os.path.join(bundle, name)
    try:
        if os.path.getsize(path) > MAX_DOC_BYTES:
            raise BundleError("BAD_MANIFEST", name, "too big")
        with open(path, "rb") as fh:
            raw = fh.read()
        doc = loader(raw.decode("utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        raise BundleError("BAD_MANIFEST", name, "cannot be read as a document")
    if not isinstance(doc, dict):
        raise BundleError("BAD_MANIFEST", name, "is not a mapping")
    return doc, raw


def _catalog(value, where):
    if value == "ocp":
        # Reserved (spec P1-F8-S5, section 2): a repo named `ocp` would sit beside `ocp/...`, where
        # oc-mirror puts the operator images.
        raise BundleError("BAD_MANIFEST", value, "the catalog id ocp is reserved (%s)" % where)
    if not isinstance(value, str) or not CATALOG_RE.fullmatch(value):
        raise BundleError("BAD_MANIFEST", value if isinstance(value, str) else repr(value),
                          "not a catalog id (%s)" % where)
    return value


def _store_place(bundle_name, rel):
    """Where a file goes in raw-hosted (spec section 4). Everything not under repos, raw or ocp is
    kept under `bundles/<bundle>/`, so the store says what it was loaded from."""
    top, _, rest = rel.partition("/")
    if top in ("repos", "raw", "ocp") and rest:
        return "%s/%s/%s" % (top, bundle_name, rest)
    return "bundles/%s/%s" % (bundle_name, rel)


def _tag_for(ref, catalog):
    """The docker tag for a lock row's `ref` (R3)."""
    if isinstance(ref, str):
        match = DIGEST_RE.fullmatch(ref)
        if match:
            return "sha256-" + match.group(1)[:16]
        if TAG_RE.fullmatch(ref):
            return ref
    raise BundleError("BAD_MANIFEST", ref if isinstance(ref, str) else repr(ref),
                      "not a docker tag (catalog %s)" % catalog)


# --- verify --------------------------------------------------------------------------------------------

def verify(path, store, state_dir, scratch_dir, run=subprocess.run):
    """Check the bundle at `path` and return its Plan. Nothing is written to the store."""
    name = os.path.basename(os.path.normpath(path))
    if not NAME_RE.fullmatch(name):
        raise BundleError("BAD_MANIFEST", name, "not a bundle folder name")
    sums, sums_raw = _read_sums(path)
    on_disk = _walk_tree(path, sums)
    extra = _read_extra_lists(path, sums)
    _check_hashes(path, run, extra)
    manifest_sha256 = hashlib.sha256(sums_raw).hexdigest()

    for needed in ("resolved.yaml", "bundle-manifest.json"):
        if needed not in sums:
            raise BundleError("BAD_MANIFEST", needed, "is not in %s" % SUMS_NAME)
    manifest, _ = _load_doc(path, "bundle-manifest.json", json.loads)
    lock, lock_raw = _load_doc(path, "resolved.yaml", yaml.safe_load)

    bundle = manifest.get("bundle")
    if not isinstance(bundle, dict) or bundle.get("name") != name:
        raise BundleError("BAD_MANIFEST", name, "bundle.name is not the folder name")
    source = manifest.get("source")
    if not isinstance(source, dict) or source.get("lock_sha256") != hashlib.sha256(lock_raw).hexdigest():
        raise BundleError("BAD_MANIFEST", "resolved.yaml", "source.lock_sha256 is not the hash of resolved.yaml")

    entries = manifest.get("entries")
    if not isinstance(entries, list):
        raise BundleError("BAD_MANIFEST", "bundle-manifest.json", "entries is not a list")
    listed = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("files"), list):
            raise BundleError("BAD_MANIFEST", "bundle-manifest.json", "an entry has no files list")
        _catalog(entry.get("catalog"), "bundle-manifest.json")
        for row in entry["files"]:
            if not isinstance(row, dict):
                raise BundleError("BAD_MANIFEST", "bundle-manifest.json", "a file row is not a mapping")
            listed.append((_safe_path(row.get("bundle_path"), "bundle_path"), row.get("sha256")))
    for rel, digest in listed:
        if sums.get(rel) != digest:
            raise BundleError("LOCK_FILE_MISSING", rel, "not in %s with that hash" % SUMS_NAME)

    lock_entries = lock.get("entries")
    if not isinstance(lock_entries, list):
        raise BundleError("BAD_MANIFEST", "resolved.yaml", "entries is not a list")
    rows = []
    for entry in lock_entries:
        if not isinstance(entry, dict):
            raise BundleError("BAD_MANIFEST", "resolved.yaml", "an entry is not a mapping")
        catalog = _catalog(entry.get("catalog"), "resolved.yaml")
        images = entry.get("images") or []
        if not isinstance(images, list):
            raise BundleError("BAD_MANIFEST", catalog, "images is not a list")
        for row in images:
            if not isinstance(row, dict):
                raise BundleError("BAD_MANIFEST", catalog, "an image row is not a mapping")
            rows.append((catalog, row))

    repos = sorted({p.split("/")[1] for p in sums if p.startswith("repos/") and p.count("/") >= 2})
    for repo in repos:
        if "raw/gpg-keys/%s.asc" % repo not in sums:
            raise BundleError("BAD_MANIFEST", repo, "a repo with no raw/gpg-keys/%s.asc" % repo)

    images, seen, used = [], set(), set()
    for catalog, row in rows:
        ref, digest = row.get("ref"), row.get("digest")
        tag = _tag_for(ref, catalog)
        if (catalog, ref) in seen:
            raise BundleError("BAD_MANIFEST", ref, "two images with this ref in catalog %s" % catalog)
        seen.add((catalog, ref))
        if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            raise BundleError("BAD_MANIFEST", ref, "the image digest is not a sha256 digest")
        found = None
        for suffix in (archive.OCI_SUFFIX, archive.DIR_SUFFIX):
            rel = "images/%s/%s%s" % (catalog, digest[7:23], suffix)
            if rel not in sums:
                continue
            try:
                if archive.archive_digest(os.path.join(path, *rel.split("/"))) == digest:
                    found = rel
                    break
            except ValueError:
                continue
        if found is None:
            raise BundleError("IMAGE_MISSING", "images/%s/%s" % (catalog, digest[7:23]),
                              "no archive in the bundle matches the lock's digest")
        used.add(found)
        full = os.path.join(path, *found.split("/"))
        images.append(Image(catalog, ref, row.get("version"), str(row.get("platform")), digest,
                            archive.form_of(full), full, tag))
    for rel in sorted(sums):
        if rel.startswith("images/") and rel not in used:
            raise BundleError("BAD_MANIFEST", rel, "an image archive the lock does not name")

    stable = {}
    best = {}
    for image in images:
        if image.version is None:
            continue
        key = natural_key(image.version)
        if image.catalog not in best or key >= best[image.catalog]:  # a tie takes the last row (R4)
            best[image.catalog] = key
            stable[image.catalog] = image.tag

    files = {rel: _store_place(name, rel) for rel in sums if rel not in used}
    files[SUMS_NAME] = _store_place(name, SUMS_NAME)
    counts = {
        "files": len(files) + len(images),
        "repos": len(repos),
        "rpms": sum(1 for p in sums if p.startswith("repos/") and p.endswith(".rpm")),
        "images": len(images),
        "raw": sum(1 for p in sums if p.startswith("raw/") and not p.startswith("raw/gpg-keys/")),
        "ocp": len({p.split("/")[1] for p in sums if p.startswith("ocp/") and p.count("/") >= 2}),
    }
    plan = Plan(path=path, name=name, manifest=manifest, lock=lock, manifest_sha256=manifest_sha256,
                files=files, sums=sums, size=on_disk, images=images, stable=stable, counts=counts)

    record = os.path.join(state_dir, "imported", name + ".json")
    if os.path.lexists(record):
        try:
            with open(record, encoding="utf-8") as fh:
                said = json.load(fh).get("manifest_sha256")
        except (OSError, ValueError, AttributeError):
            said = None
        if said != manifest_sha256:
            raise BundleError("NAME_REUSED", name, "imported before, and not from this bundle")
        plan.already_imported = True
        return plan

    try:
        store.ping()
        free = store.free_bytes()
    except BundleError:  # the store's own refusal, such as NO_SPACE for a bad SC_BLOBSTORE_FREE
        raise
    except Exception as err:
        raise BundleError("STORE_DOWN", "", type(err).__name__)
    need = math.ceil(plan.size * (1 + SPACE_MARGIN))
    if free < need:
        raise BundleError("NO_SPACE", "", "the store has %d bytes free and needs %d" % (free, need))
    largest = max((os.path.getsize(i.archive) for i in images if i.form == "docker-v2"), default=0)
    if largest:
        scratch_need = math.ceil(largest * (1 + SPACE_MARGIN))
        scratch_free = shutil.disk_usage(scratch_dir).free
        if scratch_free < scratch_need:
            raise BundleError("NO_SPACE", scratch_dir,
                              "the scratch folder has %d bytes free and needs %d" % (scratch_free, scratch_need))
    return plan


# --- load ----------------------------------------------------------------------------------------------

def poll(lookup, sleep=time.sleep, tries=LAG_TRIES, delay=LAG_DELAY):
    """Call `lookup()` until it gives a true value, at most `tries` times with `delay` seconds between.
    Returns the last answer. For a search that right after a write may not show it yet."""
    found = lookup()
    for _ in range(tries - 1):
        if found:
            break
        sleep(delay)
        found = lookup()
    return found


class _Journal:
    """The run's journal: one JSON object per line, written and synced before the write it names.

    A rollback reads it to learn what this run added. An `intent` line is written first. A `done` line
    follows with the id the store gave (`asset_id` for a raw file, `component_id` for a staging tag).
    A raw intent also holds `sha256`, the hash the bundle says that file has, so a rollback can tell this
    run's file from one that was already there. A `refused` line can follow an intent instead: the store refused the write (a 409 or another 4xx), so
    nothing was written and whatever sits at that path is not ours. The rollback must not delete it.
    An intent with no `done` and no `refused` means the write may or may not have happened, so the
    rollback looks the item up by its path or tag, which belong to this bundle alone.
    """

    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def add(self, **record):
        line = json.dumps(record, sort_keys=True) + "\n"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)


def _open_verified(plan, rel):
    """The bundle file `rel`, opened for reading. It must still be a regular file, not a link."""
    full = os.path.join(plan.path, *rel.split("/"))
    try:
        if os.path.islink(full) or not os.path.isfile(full):
            raise OSError("not a regular file")
        return open(full, "rb")
    except OSError as err:
        raise BundleError("LOAD_FAILED", rel, "cannot open the file (%s)" % type(err).__name__)


def staging_tag(bundle, n):
    """The tag an image has until the commit: `import-<bundle>-<n>`."""
    return "import-%s-%d" % (bundle, n)


def load(plan, store, journal_path, sleep=time.sleep):
    """Put the verified bundle in the store. Returns what the commit and the rollback need.

    Every write is added to the journal first, then made. Raw files go first, each hashed as it
    streams and compared with the hash `verify` read (a file changed since is LOAD_FAILED). Images
    follow, each copied to a staging tag, never to its final tag. The staging tag's id is looked up with
    a short, bounded wait, because Nexus search can lag a write; `sleep` is for tests. Then every raw asset's SHA-256 is
    read back from the store, and every staging tag's manifest is hashed (READBACK_MISMATCH).

    The result is `{"journal": path, "raw": {store path: asset id}, "staged": [..], "counts": ..}`;
    each staged row has `catalog`, `repo`, `tag` (the final one), `staging`, `digest`, `component_id`.
    On an error nothing is undone here. The caller rolls back from the journal.
    """
    journal = _Journal(journal_path)
    journal.add(op="load", state="start", bundle=plan.name, manifest_sha256=plan.manifest_sha256)
    raw, staged = {}, []
    try:
        for rel in sorted(plan.files):
            place = plan.files[rel]
            expect = plan.manifest_sha256 if rel == SUMS_NAME else plan.sums[rel]
            with _open_verified(plan, rel) as fh:  # opening is no write, so it is before the intent
                journal.add(op="raw", state="intent", path=place, bundle_path=rel, sha256=expect)
                try:
                    asset_id = store.put_raw(place, fh, expect)
                except BundleError as err:
                    if getattr(err, "asset_id", None):
                        journal.add(op="raw", state="done", path=place, asset_id=err.asset_id)
                    elif getattr(err, "refused", False):
                        journal.add(op="raw", state="refused", path=place)
                    raise
            journal.add(op="raw", state="done", path=place, asset_id=asset_id)
            raw[place] = asset_id

        for n, image in enumerate(plan.images, 1):
            staging = staging_tag(plan.name, n)
            where = "%s:%s" % (image.catalog, staging)
            rel = os.path.relpath(image.archive, plan.path).replace(os.sep, "/")
            if store.tags(image.catalog).get(staging):
                raise BundleError("LOAD_FAILED", where, "the staging tag already exists")
            try:
                changed = archive.archive_digest(image.archive) != image.digest
            except ValueError:
                changed = True
            if changed:
                raise BundleError("LOAD_FAILED", rel, "the archive is not the one that was verified")
            journal.add(op="image", state="intent", repo=image.catalog, tag=staging, digest=image.digest)
            digest = store.copy_image(image.archive, image.form, image.catalog, staging)
            entry = poll(lambda: store.tags(image.catalog).get(staging), sleep)  # search lags a write
            if entry:
                journal.add(op="image", state="done", repo=image.catalog, tag=staging, component_id=entry[0])
            if digest != image.digest:
                raise BundleError("LOAD_FAILED", where, "the registry holds digest %s, not the lock's" % clean(digest, 80))
            if not entry:
                raise BundleError("LOAD_FAILED", where, "the staging tag is not listed")
            staged.append({"catalog": image.catalog, "repo": image.catalog, "tag": image.tag,
                           "staging": staging, "digest": image.digest, "component_id": entry[0]})
    except BundleError:
        raise
    except Exception as err:
        raise BundleError("LOAD_FAILED", "", "%s: %s" % (type(err).__name__, err))

    try:
        _read_back(plan, store, staged)
    except BundleError:
        raise
    except Exception as err:
        raise BundleError("READBACK_MISMATCH", "", "%s: %s" % (type(err).__name__, err))
    journal.add(op="load", state="done")
    return {"journal": journal_path, "raw": raw, "staged": staged, "counts": dict(plan.counts)}


def _read_back(plan, store, staged):
    """Ask the store what it holds and compare it with the bundle (what the store has, not what was sent)."""
    held = {}
    for top in ("bundles", "repos", "raw", "ocp"):
        for path, (_, sha) in store.list_raw("%s/%s/" % (top, plan.name)).items():
            held[path] = sha
    for rel, place in plan.files.items():
        expect = plan.manifest_sha256 if rel == SUMS_NAME else plan.sums[rel]
        if held.get(place) != expect:
            raise BundleError("READBACK_MISMATCH", place,
                              "the store holds another hash" if place in held else "the store holds no such file")
    for row in staged:
        if store.image_digest(row["repo"], row["staging"]) != row["digest"]:
            raise BundleError("READBACK_MISMATCH", "%s:%s" % (row["repo"], row["staging"]),
                              "the registry serves another manifest")


def snapshot(store, alias_path):
    """What the store holds now, for a before-and-after check.

    `raw` maps each raw path to its SHA-256, `docker` maps each image repository to its tags and
    digests, and `alias` is the bytes of the alias file (None if there is none). Ids are left out on
    purpose: a tag put back gets a new component, and that is not a difference.
    """
    raw = {path: sha for path, (_, sha) in store.list_raw("").items()}
    docker = {repo: {tag: digest for tag, (_, digest) in store.tags(repo).items()}
              for repo in store.docker_repos()}
    try:
        with open(alias_path, "rb") as fh:
            alias = fh.read()
    except FileNotFoundError:
        alias = None
    return {"raw": raw, "docker": docker, "alias": alias}


# --- commit --------------------------------------------------------------------------------------------

def _served_repos(sums):
    """The repo folders the alias can point at: those with `repos/<repo>/repodata/repomd.xml`, sorted."""
    found = set()
    for path in sums:
        parts = path.split("/")
        if len(parts) == 4 and parts[0] == "repos" and parts[2:] == ["repodata", "repomd.xml"]:
            found.add(parts[1])
    return sorted(found)


def alias_text(plan):
    """The text of `alias.caddy`: one `uri` rewrite per repo, from the `current` path to this bundle's."""
    lines = ["# Written by import-bundle (P1-F7-S2) for bundle %s." % plan.name]
    for repo in _served_repos(plan.sums):
        if not CATALOG_RE.fullmatch(repo):
            raise BundleError("COMMIT_FAILED", repo, "a repo folder is not a catalog id, so it can't go in the alias")
        lines.append("uri replace /repository/raw-hosted/repos/current/%s/ /repository/raw-hosted/repos/%s/%s/"
                     % (repo, plan.name, repo))
    return "\n".join(lines) + "\n"


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def _overwrite(path, data):
    """Put `data` in the existing file `path`, in place: open it, cut it, write, flush and sync.
    The file is never renamed, replaced or deleted, so its inode stays. caddy binds that one file,
    and a new inode would leave caddy reading the old one. A file that is not there is an error."""
    with open(path, "r+b") as fh:
        fh.seek(0)
        fh.truncate()
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def write_in_place(path, text, prev_path):
    """Save the bytes now in `path` to `prev_path` (in /state, never beside the alias), then put `text` in
    `path` in place (see `_overwrite`)."""
    old = _read_bytes(path)
    fd = os.open(prev_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, old)
        os.fsync(fd)
    finally:
        os.close(fd)
    _overwrite(path, text.encode("utf-8") if isinstance(text, str) else text)


def restore_alias(alias_path, prev_path, want):
    """Put the old alias back, in place. `want` is the bytes from the snapshot taken before the run.
    `prev_path` is used when it holds exactly those bytes. If it holds anything else (it is from an older
    import, or it was damaged), the snapshot's bytes win."""
    try:
        prev = _read_bytes(prev_path)
    except OSError:
        prev = None
    data = prev if prev is not None and (want is None or prev == want) else want
    if data is None:
        raise OSError("there are no old alias bytes to put back")
    _overwrite(alias_path, data)


def _atomic_write(path, text):
    """A small state file in /state: written beside itself and renamed into place. (Not for the alias.)"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def commit(plan, store, alias_path, prev_path, loaded, state_dir, sleep=time.sleep):
    """Make the loaded bundle current. `loaded` is what `load` returned. Returns `{"alias_changed": bool,
    "old_tags": {"<repo>:<tag>": old digest or None}, "tags": [the tags that moved]}`.

    In this order:
    1. Each image gets `<catalog>:<tag>` (its lock `ref`), and `<catalog>:stable` gets the image that
       `plan.stable` names. The old digest of every tag is read first and returned. Each move is journaled
       (an intent, then a done line with the tag's component id). A tag already on its digest is left alone.
    2. The staging tags are deleted, by component id.
    3. `alias.caddy` is written in place, after an intent line. The old bytes go to `prev_path`.
    4. `/state/alias-check.txt` (`<catalog> <sha256 of that repo's repomd.xml>`, for the wrapper) is
       written, and last `/state/imported/<bundle>.json`, which makes a second run say `already-imported`.

    Any fault is COMMIT_FAILED. Nothing is undone here. The caller rolls back from the journal.
    """
    journal = _Journal(loaded["journal"])
    try:
        text = alias_text(plan)
        staged = loaded["staged"]
        digest_of = {(row["catalog"], row["tag"]): row["digest"] for row in staged}
        moves = [(row["repo"], row["tag"], row["digest"]) for row in staged]
        for catalog, tag in plan.stable.items():
            want = digest_of[(catalog, tag)]
            clash = [d for r, t, d in moves if (r, t) == (catalog, "stable")]
            if clash and clash[0] != want:
                raise BundleError("COMMIT_FAILED", "%s:stable" % catalog,
                                  "a ref called stable is not the newest version")
            if not clash:
                moves.append((catalog, "stable", want))
        journal.add(op="commit", state="start")
        old_tags, moved = {}, []
        for repo, tag, digest in moves:
            now = store.tags(repo).get(tag)
            old = now[1] if now else None
            old_tags["%s:%s" % (repo, tag)] = old
            if old == digest:
                continue
            journal.add(op="tag", state="intent", repo=repo, tag=tag, digest=digest, old=old)
            store.tag_image(repo, digest, tag)
            entry = poll(lambda: _tag_at(store, repo, tag, digest), sleep)
            if not entry:
                raise BundleError("COMMIT_FAILED", "%s:%s" % (repo, tag), "the tag is not listed with the new digest")
            journal.add(op="tag", state="done", repo=repo, tag=tag, component_id=entry[0])
            moved.append("%s:%s" % (repo, tag))

        for row in staged:
            store.delete_component(row["component_id"])

        before_alias = _read_bytes(alias_path)
        journal.add(op="alias", state="intent")
        write_in_place(alias_path, text, prev_path)
        changed = before_alias != text.encode("utf-8")

        check = "".join("%s %s\n" % (repo, plan.sums["repos/%s/repodata/repomd.xml" % repo])
                        for repo in _served_repos(plan.sums))
        _atomic_write(os.path.join(state_dir, "alias-check.txt"), check)
        record = {"bundle": plan.name, "manifest_sha256": plan.manifest_sha256, "result": "imported",
                  "counts": plan.counts, "finished": _iso(datetime.datetime.now(datetime.timezone.utc))}
        _atomic_write(os.path.join(state_dir, "imported", plan.name + ".json"), json.dumps(record) + "\n")
    except BundleError:
        raise
    except Exception as err:
        raise BundleError("COMMIT_FAILED", "", "%s: %s" % (type(err).__name__, err))
    return {"alias_changed": changed, "old_tags": old_tags, "tags": moved}


def _tag_at(store, repo, tag, digest):
    """The store's row for `repo:tag` if it holds `digest`, else None."""
    entry = store.tags(repo).get(tag)
    return entry if entry and entry[1] == digest else None


# --- rollback ------------------------------------------------------------------------------------------

def _read_journal(path, problems):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []  # the snapshot comparison in `rollback` still shows whether anything was left behind
    except (OSError, UnicodeError) as err:
        problems.append("cannot read the journal (%s)" % type(err).__name__)
        return []
    docs = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
            if not isinstance(doc, dict):
                raise ValueError("not an object")
        except ValueError:
            problems.append("journal line %d cannot be read" % number)
            continue
        docs.append(doc)
    return docs


def _first_difference(before, after):
    """A short text for the first place two snapshots differ, or ''."""
    for path in sorted(set(before["raw"]) | set(after["raw"])):
        if before["raw"].get(path) != after["raw"].get(path):
            return "raw %s" % path
    for repo in sorted(set(before["docker"]) | set(after["docker"])):
        old, new = before["docker"].get(repo, {}), after["docker"].get(repo, {})
        for tag in sorted(set(old) | set(new)):
            if old.get(tag) != new.get(tag):
                return "image %s:%s" % (repo, tag)
    if before["alias"] != after["alias"]:
        return "the alias file"
    return ""


def rollback(journal, store, alias_path, prev_path, before, problems=None, sleep=time.sleep):
    """Undo what the run's journal lists, then compare a new snapshot with `before`. True when the store
    and the alias are as they were and nothing was left in place. `problems`, if given, is a list that
    receives one cleaned line for each thing that went wrong.

    What is deleted, and how:
    - A raw file with a `done` line is deleted by its asset id. One with a `refused` line is never touched:
      the store refused the write, so whatever sits there is not ours.
    - A raw file with an intent and neither is looked up by its path. It is deleted only when its sha256 is
      the one the journal says the bundle's file has. Another hash is left alone, and that is a problem.
    - A staging tag is deleted by component id: the journal's, or the one found by its tag when there is no
      done line, and then only if its digest is the lock's.
    - A tag the commit moved goes back to its old digest. A tag the commit made is deleted by component id.
      Both are checked against the digest the commit set, so a tag someone else moved is left alone.
    - The alias is put back, in place, if the journal says the commit began to write it.
    Nothing is deleted by digest. A digest may be shared with an older bundle's tag.
    """
    problems = [] if problems is None else problems

    def fail(what, err=None):
        text = what if err is None else "%s: %s: %s" % (what, type(err).__name__, err)
        problems.append(clean(text))

    raw, images, tags, touched = {}, {}, {}, False
    for doc in _read_journal(journal, problems):
        op, state = doc.get("op"), doc.get("state")
        if op == "raw":
            entry = raw.setdefault(doc.get("path"), {"sha256": None, "asset_id": None, "refused": False})
            if state == "intent":
                entry["sha256"] = doc.get("sha256")
            elif state == "done":
                entry["asset_id"] = doc.get("asset_id")
            elif state == "refused":
                entry["refused"] = True
        elif op == "image":
            entry = images.setdefault((doc.get("repo"), doc.get("tag")), {"digest": None, "component_id": None})
            if state == "intent":
                entry["digest"] = doc.get("digest")
            elif state == "done":
                entry["component_id"] = doc.get("component_id")
        elif op == "tag":
            entry = tags.setdefault((doc.get("repo"), doc.get("tag")), {"digest": None, "old": None})
            if state == "intent":
                entry["digest"], entry["old"] = doc.get("digest"), doc.get("old")
        elif op == "alias":
            touched = True

    if touched:  # the commit began to write the alias
        try:
            try:
                current = _read_bytes(alias_path)
            except OSError:
                current = None
            if before["alias"] is None or current != before["alias"]:
                restore_alias(alias_path, prev_path, before["alias"])
        except Exception as err:
            fail("cannot put the alias file back", err)

    for (repo, tag), entry in reversed(list(tags.items())):
        where = "%s:%s" % (repo, tag)
        try:
            found = poll(lambda: store.tags(repo).get(tag), sleep)
            now = found[1] if found else None
            if found and entry["digest"] is not None and now == entry["digest"]:
                if entry["old"] is None:
                    store.delete_component(found[0])
                else:
                    store.tag_image(repo, entry["old"], tag)
            elif not found:
                if entry["old"] is not None:
                    store.tag_image(repo, entry["old"], tag)
            elif now != entry["old"]:
                fail("left %s alone: it points at a digest this run did not set" % where)
        except Exception as err:
            fail("cannot put the tag %s back" % where, err)

    for (repo, tag), entry in reversed(list(images.items())):
        where = "%s:%s" % (repo, tag)
        try:
            if entry["component_id"]:
                store.delete_component(entry["component_id"])
                continue
            found = poll(lambda: store.tags(repo).get(tag), sleep)
            if not found:
                continue
            if entry["digest"] is not None and found[1] == entry["digest"]:
                store.delete_component(found[0])
            else:
                fail("left %s in place: it is not the image this run was loading" % where)
        except Exception as err:
            fail("cannot delete the staging tag %s (component %s)" % (where, entry["component_id"] or "unknown"), err)

    for path, entry in reversed(list(raw.items())):
        if entry["refused"]:
            continue
        try:
            if entry["asset_id"]:
                store.delete_asset(entry["asset_id"])
                continue
            found = poll(lambda: store.list_raw(path).get(path), sleep)
            if not found:
                continue
            if entry["sha256"] is not None and found[1] == entry["sha256"]:
                store.delete_asset(found[0])
            else:
                fail("left %s in place: it is not the file this run was loading" % path)
        except Exception as err:
            fail("cannot delete asset %s (%s)" % (entry["asset_id"] or "unknown", path), err)

    try:
        after = snapshot(store, alias_path)
    except Exception as err:
        fail("cannot take the snapshot after the rollback", err)
        return False
    difference = _first_difference(before, after)
    if difference:
        fail("the store differs from the snapshot taken before the run: %s" % difference)
    return not problems


# --- the closure request -------------------------------------------------------------------------------

def request_closure(name, state_dir, out, sleep=time.sleep, clock=time.monotonic, limit=CLOSURE_WAIT,
                    delay=CLOSURE_POLL):
    """Ask the wrapper to run the closure check, and wait for its answer. Raises NOT_CLOSED unless the
    answer says `"ok": true`.

    The request is the line `CLOSURE <bundle>` on `out`. The answer is `<state_dir>/closure.reply`, one JSON
    line from `closure_check.main`, which the wrapper renames into place when it is whole. An old reply is
    deleted first, so it can't answer this request. The reply is deleted after it is read.
    """
    reply = os.path.join(state_dir, "closure.reply")
    try:
        os.remove(reply)
    except FileNotFoundError:
        pass
    print("CLOSURE " + name, file=out, flush=True)
    deadline = clock() + limit
    while not os.path.exists(reply):
        if clock() >= deadline:
            raise BundleError("NOT_CLOSED", "", "the closure check gave no answer in %d seconds" % limit)
        sleep(delay)
    try:
        with open(reply, encoding="utf-8") as fh:
            lines = [ln for ln in fh.read().splitlines() if ln.strip()]
        doc = json.loads(lines[-1])
    except (OSError, UnicodeError, ValueError, IndexError):
        doc = None
    finally:
        try:
            os.remove(reply)
        except OSError:
            pass
    if not isinstance(doc, dict):
        raise BundleError("NOT_CLOSED", "", "the closure reply is not a JSON line")
    problems = doc.get("problems", [])
    if doc.get("ok") is True and problems == []:
        return
    if isinstance(problems, list) and problems and isinstance(problems[0], str):
        raise BundleError("NOT_CLOSED", "", problems[0])
    raise BundleError("NOT_CLOSED", "", "the closure check did not say the repos are closed")


# --- main ----------------------------------------------------------------------------------------------

def _iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_store(args, env):
    import store as store_module  # not at the top: store imports this module
    if not args.store_url or not args.registry:
        raise BundleError("STORE_DOWN", "", "no store address was given")
    try:
        return store_module.Store(url=args.store_url, registry=args.registry, user=args.user,
                                  password_file=args.password_file, ca_dir=args.ca_dir,
                                  scratch_dir=args.scratch, blobstore_free=env.get("SC_BLOBSTORE_FREE"))
    except Exception as err:
        raise BundleError("STORE_DOWN", "", "cannot set up the store client (%s)" % type(err).__name__)


def _journal_path(state_dir, name, moment):
    stem = os.path.join(state_dir, "runs", "%s-%s" % (name, moment.strftime("%Y%m%dT%H%M%S%fZ")))
    path, n = stem + ".json", 1
    while os.path.exists(path):
        n += 1
        path = "%s-%d.json" % (stem, n)
    return path


def main(argv=None, env=None, store=None, run=subprocess.run, sleep=time.sleep, clock=time.monotonic,
         now=None, out=None):
    """Run one import and print its record. The exit code is 0 for `imported` and `already-imported`.

    Options: `--source` (the media root, default /media), `--state` (/state), `--scratch` (/scratch),
    `--alias` (/alias/alias.caddy), `--ca-dir` (/ca), `--store-url` (env SC_STORE_URL), `--registry`
    (SC_REGISTRY), `--user` (import) and `--password-file` (SC_PASSWORD_FILE, else
    /run/secrets/tgta-import-password). The environment also gives SC_BLOBSTORE_FREE (bytes free in the
    blob store) and SC_HOST (for the record). `store`, `run`, `sleep`, `clock`, `now` and `out` are for tests.

    Output: progress lines, then one JSON line. The record has the fields of spec section 9, and also
    `path` and `message` (the cleaned first problem), `cause` (the code that started a rollback that did not
    finish) and `alias_changed` (the wrapper restarts caddy when it is true).
    """
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    parser = argparse.ArgumentParser(description="Check a transfer bundle and load it into target A's store.")
    parser.add_argument("--source", default="/media")
    parser.add_argument("--state", default="/state")
    parser.add_argument("--scratch", default="/scratch")
    parser.add_argument("--alias", default="/alias/alias.caddy")
    parser.add_argument("--ca-dir", default="/ca")
    parser.add_argument("--store-url", default=env.get("SC_STORE_URL"))
    parser.add_argument("--registry", default=env.get("SC_REGISTRY"))
    parser.add_argument("--user", default="import")
    parser.add_argument("--password-file", default=env.get("SC_PASSWORD_FILE", "/run/secrets/tgta-import-password"))
    args = parser.parse_args(argv)

    started = now()
    record = {"event": "import", "bundle": None, "manifest_sha256": None, "result": None, "code": None,
              "path": "", "message": "", "counts": {}, "closure": "skipped", "alias_changed": False,
              "started": _iso(started), "finished": None, "host": env.get("SC_HOST") or socket.gethostname()}

    def say(text):
        print(text, file=out, flush=True)

    def finish(result, err=None):
        record["result"] = result
        if err is not None:
            record["code"], record["path"], record["message"] = err.code, err.path, clean(err.message, 1000)
        record["finished"] = _iso(now())
        say(json.dumps(record))
        return 0 if result in ("imported", "already-imported") else 1

    try:
        bundle_path = find_bundle(args.source)
        record["bundle"] = os.path.basename(bundle_path)
        if store is None:
            store = _make_store(args, env)
        say("VERIFY " + record["bundle"])
        plan = verify(bundle_path, store, args.state, args.scratch, run=run)
        record["manifest_sha256"] = plan.manifest_sha256
        record["counts"] = dict(plan.counts)
        if plan.already_imported:
            say("ALREADY-IMPORTED " + plan.name)
            return finish("already-imported")
        before = snapshot(store, args.alias)
    except BundleError as err:
        return finish("refused", err)
    except Exception as err:
        code = "BAD_MANIFEST" if record["manifest_sha256"] is None and record["bundle"] else "STORE_DOWN"
        return finish("refused", BundleError(code, "", "unexpected %s before any write" % type(err).__name__))

    journal = _journal_path(args.state, plan.name, started)
    prev = os.path.join(args.state, "alias.caddy.prev")
    phase = "LOAD_FAILED"
    failure = None
    try:
        say("LOAD " + plan.name)
        loaded = load(plan, store, journal, sleep=sleep)
        phase = "NOT_CLOSED"
        try:
            request_closure(plan.name, args.state, out, sleep=sleep, clock=clock)
        except Exception:
            record["closure"] = "failed"
            raise
        record["closure"] = "passed"
        phase = "COMMIT_FAILED"
        say("COMMIT " + plan.name)
        result = commit(plan, store, args.alias, prev, loaded, args.state, sleep=sleep)
        record["alias_changed"] = result["alias_changed"]
    except BundleError as err:
        failure = err
    except Exception as err:
        failure = BundleError(phase, "", "%s: %s" % (type(err).__name__, err))
    if failure is None:
        return finish("imported")

    say("ROLLBACK " + plan.name)
    problems = []
    try:
        undone = rollback(journal, store, args.alias, prev, before, problems=problems, sleep=sleep)
    except Exception as err:
        problems.append(clean("the rollback itself failed: %s: %s" % (type(err).__name__, err)))
        undone = False
    record["alias_changed"] = False
    if undone:
        return finish("failed", failure)
    record["cause"] = failure.code
    say("ROLLBACK_INCOMPLETE the store may not be as it was before this run. Check the journal %s" % journal)
    return finish("failed", BundleError("ROLLBACK_INCOMPLETE", failure.path, "; ".join(problems)))


if __name__ == "__main__":
    sys.exit(main())
