"""Check that the approved store holds what a lock names (story P1-F1-S8).

Before the bot proposes a lock, it asks Nexus: is every file and image in this lock really
there, with the locked hash and size? The approved index says what was approved. This check
looks at the bytes' home. It reads only. It never writes to Nexus, and it takes the read-only
clients of nexus.py and registry.py, which have no write call.

What it checks, for each entry of the lock:
- Each file, metadata file and the gpg key: `approved-raw` has an asset with the locked sha256
  at the locked `store.path`. A file and a metadata file also have the locked `size`. (The gpg
  key has no size in the lock.)
- Each image: `approved-docker` serves a manifest for the locked name and digest, the bytes
  hash to that digest, and the tag is the first 16 hex of it (the store layout).
- The ocp block: the `set_json` file is in `approved-raw`. The archives in the lock carry only
  a hash, a size and a record. They have no store location, so they are not looked up here
  unless a row gives a `store`. Then it is checked like a file.

Anything wrong is a STORE_MISMATCH finding. A fault talking to Nexus or the registry is not a
finding: it raises NexusError, and the bot's run fails and tries again later. A missing image is
not such a fault: `registry.NotFound` is caught and becomes a finding. A file row with no usable
`size` is a finding too, so the check fails closed.

Python 3.12, standard library only.
"""
import hashlib
import re

from check_lock import Finding
from registry import NotFound

STORE_RAW = "approved-raw"
STORE_DOCKER = "approved-docker"
CODE = "STORE_MISMATCH"
_HEX64 = re.compile(r"[0-9a-f]{64}")


class _Check:
    """Check one lock. Caches answers, so a hash that appears twice is asked about once."""

    def __init__(self, nexus, registry):
        self.nexus = nexus
        self.registry = registry
        self.found = []
        self.entry = None
        self._hits = {}
        self._sizes = {}
        self._manifests = {}

    def add(self, message):
        self.found.append(Finding(CODE, self.entry, message))

    def hits(self, repo, sha):
        if (repo, sha) not in self._hits:
            self._hits[(repo, sha)] = [a["path"] for a in self.nexus.find_sha256(repo, sha)]
        return self._hits[(repo, sha)]

    def size(self, repo, path):
        if (repo, path) not in self._sizes:
            self._sizes[(repo, path)] = self.nexus.size(repo, path)
        return self._sizes[(repo, path)]

    def stored_file(self, label, sha, store, size=None, want_size=True):
        """The file `label` is at `store` with this sha256 and this size.

        The size is required unless `want_size` is False (the gpg key has none in the lock).
        A missing or odd size is a finding, so a thin lock row cannot skip the check.
        """
        if not isinstance(sha, str) or not _HEX64.fullmatch(sha):
            self.add("%s has no usable sha256 in the lock" % label)
            return
        if not isinstance(store, dict) or not isinstance(store.get("path"), str) or not store["path"]:
            self.add("%s has no store path in the lock" % label)
            return
        repo, path = store.get("repo"), store["path"]
        if repo != STORE_RAW:
            self.add("%s is locked in repository %r, but approved files live in %s" % (label, repo, STORE_RAW))
            return
        paths = self.hits(repo, sha)
        if path not in paths:
            if paths:
                self.add("%s is not at %s in %s. That hash is stored at %s instead"
                         % (label, path, repo, ", ".join(sorted(paths))))
            else:
                self.add("%s is not in %s: no asset has sha256 %s" % (label, repo, sha))
            return
        if want_size:
            if type(size) is not int or size < 0:
                self.add("%s has no usable size in the lock" % label)
                return
            actual = self.size(repo, path)
            if actual != size:
                self.add("%s is %d bytes in %s, but the lock says %r" % (label, actual, repo, size))

    def image(self, row):
        label = "image %s (%s)" % (row.get("ref"), row.get("platform"))
        digest, store = row.get("digest"), row.get("store")
        if not (isinstance(digest, str) and digest.startswith("sha256:")
                and _HEX64.fullmatch(digest[len("sha256:"):])):
            self.add("%s has no usable digest in the lock" % label)
            return
        if not isinstance(store, dict) or not isinstance(store.get("name"), str) or not store["name"]:
            self.add("%s has no store name in the lock" % label)
            return
        if store.get("repo") != STORE_DOCKER:
            self.add("%s is locked in repository %r, but approved images live in %s"
                     % (label, store.get("repo"), STORE_DOCKER))
            return
        hexdigest = digest[len("sha256:"):]
        if store.get("tag") != hexdigest[:16]:
            self.add("%s has tag %r, but the store layout makes it %s" % (label, store.get("tag"), hexdigest[:16]))
        key = (store["name"], digest)
        if key not in self._manifests:
            try:
                raw = self.registry.inspect_raw(store["name"], digest)
                self._manifests[key] = "sha256:" + hashlib.sha256(raw).hexdigest()
            except NotFound:
                self._manifests[key] = None
        if self._manifests[key] is None:
            self.add("%s is not in %s: the registry has no manifest %s for %s"
                     % (label, STORE_DOCKER, digest, store["name"]))
        elif self._manifests[key] != digest:
            self.add("%s: the manifest stored as %s/%s hashes to %s, but the lock says %s"
                     % (label, STORE_DOCKER, store["name"], self._manifests[key], digest))

    def ocp(self, block):
        set_json = block.get("set_json")
        if not isinstance(set_json, dict) or not isinstance(set_json.get("path"), str) or not set_json["path"]:
            self.add("the ocp block has no set_json path in the lock")
        elif set_json.get("repo") != STORE_RAW:
            self.add("set_json is locked in repository %r, but approved files live in %s"
                     % (set_json.get("repo"), STORE_RAW))
        elif not self.nexus.head(STORE_RAW, set_json["path"]):
            self.add("set_json is not at %s in %s" % (set_json["path"], STORE_RAW))
        for row in block.get("archives") or []:
            if isinstance(row, dict) and row.get("store") is not None:
                self.stored_file("ocp archive %s" % str(row.get("sha256"))[:12], row.get("sha256"),
                                 row["store"], row.get("size"))

    def entry_rows(self, entry):
        for key, kind in (("files", "file"), ("metadata", "metadata file")):
            for row in entry.get(key) or []:
                label = "%s %s" % (kind, row.get("name"))
                self.stored_file(label, row.get("sha256"), row.get("store"), row.get("size"))
        key = entry.get("gpg_key")
        if isinstance(key, dict):
            self.stored_file("gpg key", key.get("sha256"), key.get("store"), want_size=False)
        for row in entry.get("images") or []:
            self.image(row)
        if isinstance(entry.get("ocp"), dict):
            self.ocp(entry["ocp"])


def verify(lock, nexus, registry):
    """-> list of Finding (STORE_MISMATCH). Empty means the store holds everything the lock names.

    `nexus` needs `find_sha256`, `size` and `head`. `registry` needs `inspect_raw`. A fault in
    either raises NexusError; it is not turned into a finding.
    """
    check = _Check(nexus, registry)
    for entry in lock.get("entries") or []:
        check.entry = entry.get("catalog")
        check.entry_rows(entry)
    return check.found
