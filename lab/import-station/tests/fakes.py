"""Test helpers for the import station (P1-F7-S2, #159): fakes for the store, Nexus and skopeo, and a way
to edit a test bundle."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import archive  # noqa: E402
import import_bundle as ib  # noqa: E402
import make_test_bundle as mtb  # noqa: E402
import store as store_mod  # noqa: E402


class FakeStore:
    """A store that holds things in memory and records every write.

    `writes` lists each write made. A refusal test asserts it is empty. `free` is what `free_bytes`
    reports. `down` makes `ping` fail. `fail_on` makes the Nth call to `write` (counting from 1) raise,
    so later tasks can fail the load, the closure or the commit at a chosen step. `on_write` is called
    with what a write is about to record, before it is made.

    The methods after `write` have the same names and results as `store.Store`.

    The raw-file reads (P1-F8-S5, #176): `files` maps a store path to its bytes, for `get_raw` and
    `read_raw`, and `raw_calls` lists `("get_raw" or "read_raw", path)` in order. `inspect_raw` answers
    from `raw_hashes` first, a `(repo, digest_or_tag)` key to the `sha256:<hex>` it returns as it is.
    No bytes a test can write hash to the fixture digests, so a test uses this to say "this reference
    answers with the right hash" or "with the wrong one". Next it hashes `raw_manifests` bytes. A key in
    neither raises `StoreError`. `inspects` lists each `inspect_raw` call.
    """

    def __init__(self, free=10 ** 12, down=False, fail_on=None):
        self.free = free
        self.down = down
        self.fail_on = fail_on
        self.writes = []
        self.calls = 0
        self.on_write = None
        self.raw = {}           # store path -> (asset id, sha256)
        self.docker = {}        # repo -> {tag: (component id, digest)}
        self.corrupt = {}       # store path -> the sha256 `list_raw` reports instead of the real one
        self.served = {}        # (repo, ref) -> the digest `image_digest` reports instead of the real one
        self.copies = []        # (archive, form, repo, tag) for each `copy_image`
        self.puts = []          # (path, bytes) for each `put_raw`
        self.tag_lag = 0        # after a `copy_image`, `tags` answers empty this many times (search index lag)
        self._lag = 0
        self.files = {}         # store path -> bytes, for `get_raw` and `read_raw`
        self.raw_calls = []     # ("get_raw" or "read_raw", path)
        self.raw_manifests = {}  # (repo, digest or tag) -> the bytes `inspect_raw` hashes
        self.raw_hashes = {}    # (repo, digest or tag) -> the "sha256:<hex>" `inspect_raw` returns
        self.inspects = []      # (repo, digest, ref) for each `inspect_raw`
        self.registry = "10.77.0.140:5000"
        self.authfolders = []   # the folders `authfile` made. The caller removes them, as with the real store.

    def ping(self):
        if self.down:
            raise OSError("the store does not answer")

    def free_bytes(self):
        return self.free

    def write(self, *what):
        if self.on_write:
            self.on_write(what)
        self.calls += 1
        if self.fail_on == self.calls:
            raise OSError("write %d failed" % self.calls)
        self.writes.append(what)

    def put_raw(self, path, fileobj, expect_sha256):
        self.write("raw", path)
        data = fileobj.read()
        sha = hashlib.sha256(data).hexdigest()
        asset_id = "asset-%d" % (len(self.raw) + 1)
        self.raw[path] = (asset_id, sha)
        self.puts.append((path, data))
        if sha != expect_sha256:
            err = ib.BundleError("LOAD_FAILED", path, "the file is not the one that was verified")
            err.asset_id = asset_id
            raise err
        return asset_id

    def list_raw(self, prefix):
        return {p: (i, self.corrupt.get(p, s)) for p, (i, s) in self.raw.items() if p.startswith(prefix)}

    def copy_image(self, archive_path, form, repo, tag):
        self.write("image", repo, tag)
        self.copies.append((archive_path, form, repo, tag))
        digest = archive.archive_digest(archive_path)
        self.docker.setdefault(repo, {})[tag] = ("component-%d" % len(self.copies), digest)
        self._lag = self.tag_lag
        return digest

    def tags(self, repo):
        if self._lag > 0:
            self._lag -= 1
            return {}
        return dict(self.docker.get(repo, {}))

    def docker_repos(self):
        return sorted(repo for repo, tags in self.docker.items() if tags)  # a repo with no tag is not listed

    def image_digest(self, repo, ref):
        return self.served.get((repo, ref)) or self.docker[repo][ref][1]

    def tag_image(self, repo, digest, tag):
        self.write("tag", repo, tag)
        self.docker.setdefault(repo, {})[tag] = ("component-t%d" % self.calls, digest)

    def delete_asset(self, asset_id):
        self.write("delete_asset", asset_id)
        self.raw = {p: v for p, v in self.raw.items() if v[0] != asset_id}

    def delete_component(self, component_id):
        self.write("delete_component", component_id)
        for tags in self.docker.values():
            for tag in [t for t, v in tags.items() if v[0] == component_id]:
                del tags[tag]

    def get_raw(self, path, dest):
        self.raw_calls.append(("get_raw", path))
        if path not in self.files:
            raise store_mod.StoreError("GET /repository/raw-hosted/%s: the store answered 404" % path, status=404)
        try:
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as err:
            raise store_mod.StoreError("GET %s: cannot create the file (%s)" % (path, type(err).__name__), sent=False)
        with os.fdopen(fd, "wb") as fh:
            fh.write(self.files[path])
        return hashlib.sha256(self.files[path]).hexdigest()

    def read_raw(self, path):
        self.raw_calls.append(("read_raw", path))
        if path not in self.files:
            raise store_mod.StoreError("GET /repository/raw-hosted/%s: the store answered 404" % path, status=404)
        return self.files[path]

    def authfile(self):
        folder = tempfile.mkdtemp(prefix="fake-auth-")
        self.authfolders.append(folder)
        path = os.path.join(folder, "auth.json")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"auths": {self.registry: {"auth": "ZmFrZTpmYWtl"}}}, fh)
        return path

    def inspect_raw(self, repo, digest=None, ref=None):
        if (digest is None) == (ref is None):
            raise ValueError("give exactly one of digest and ref")
        self.inspects.append((repo, digest, ref))
        key = (repo, digest if digest is not None else ref)
        if key in self.raw_hashes:
            return self.raw_hashes[key]
        if key in self.raw_manifests:
            return "sha256:" + hashlib.sha256(self.raw_manifests[key]).hexdigest()
        raise store_mod.StoreError("skopeo inspect failed with 1: manifest unknown")


class _Response:
    def __init__(self, status, body=b"", headers=None, fail_after=None):
        self.status = status
        self._body = body
        self._pos = 0
        self.headers = headers or {}
        self._fail_after = fail_after  # (bytes to give first, exception to raise after them)

    def read(self, size=None):
        if self._fail_after and self._pos >= self._fail_after[0]:
            raise self._fail_after[1]
        if self._fail_after:
            size = min(size if size is not None and size >= 0 else len(self._body), self._fail_after[0] - self._pos)
        end = len(self._body) if size is None or size < 0 else self._pos + size
        block = self._body[self._pos:end]
        self._pos += len(block)
        return block

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeNexus:
    """A stand-in for `urllib.request.urlopen` that answers like Nexus: raw search and assets, the docker
    component search, and the registry's manifests. Use it as `Store(..., urlopen=FakeNexus())`.
    No socket is opened.

    Raw paths are kept with a leading slash, as Nexus does. `requests` lists `(method, url, headers)`.
    `page_size` makes searches page, so the continuation token is used.
    """

    def __init__(self, page_size=2):
        self.page_size = page_size
        self.assets = {}        # "/path" -> (id, bytes)
        self.components = []    # dicts as the docker search returns them
        self.manifests = {}     # (repo, ref) -> bytes
        self.requests = []
        self.deleted = []
        self.writable = True
        self.hang_up = False
        self.send_extra = None  # bytes added to the end of a PUT's body before it is stored
        self.search_lag = 0     # the next N raw searches by name answer empty (search index lag)
        self.put_status = None  # an HTTP status to answer every PUT with, with nothing stored
        self.get_cut = None     # a raw GET sends only this many bytes but declares the full Content-Length
        self.get_fail = None    # (bytes, exception): a raw GET raises the exception after sending that many bytes
        self.get_headers = None  # headers a raw GET sends in place of the Content-Length it works out

    def _fail(self, url, code):
        raise urllib.error.HTTPError(url, code, "fake", {}, io.BytesIO(b""))

    def _page(self, items, query):
        start = int(query.get("continuationToken", ["0"])[0])
        out = {"items": items[start:start + self.page_size]}
        if start + self.page_size < len(items):
            out["continuationToken"] = str(start + self.page_size)
        return _Response(200, json.dumps(out).encode())

    def __call__(self, req, context=None, timeout=None):
        url, method = req.full_url, req.get_method()
        self.requests.append((method, url, dict(req.header_items())))
        if self.hang_up:
            raise urllib.error.URLError("connection refused")
        parts = urllib.parse.urlsplit(url)
        path, query = parts.path, urllib.parse.parse_qs(parts.query)
        if path == "/service/rest/v1/status/writable":
            return _Response(200 if self.writable else 503)
        if path.startswith("/repository/raw-hosted/") and method == "GET":
            name = "/" + urllib.parse.unquote(path[len("/repository/raw-hosted/"):])
            if name not in self.assets:
                self._fail(url, 404)
            body = self.assets[name][1]
            headers = {"Content-Length": str(len(body))} if self.get_headers is None else dict(self.get_headers)
            return _Response(200, body[:self.get_cut] if self.get_cut is not None else body, headers, self.get_fail)
        if path.startswith("/repository/raw-hosted/") and method == "PUT":
            if self.put_status:
                self._fail(url, self.put_status)
            name = "/" + urllib.parse.unquote(path[len("/repository/raw-hosted/"):])
            body = b""
            while True:
                block = req.data.read(8192)
                if not block:
                    break
                body += block
            if name in self.assets:
                self._fail(url, 409)
            self.assets[name] = ("id-%d" % (len(self.assets) + 1), body + (self.send_extra or b""))
            return _Response(201)
        if path == "/service/rest/v1/search/assets":
            want = query.get("name", [None])[0]
            items = []
            lagging = want is not None and not want.endswith("*") and self.search_lag > 0
            if lagging:
                self.search_lag -= 1
            for name, (asset_id, body) in ([] if lagging else sorted(self.assets.items())):
                if want is not None:
                    if want.endswith("*"):
                        if not name.startswith(want[:-1]):
                            continue
                    elif name != want:
                        continue
                items.append({"id": asset_id, "path": name, "repository": "raw-hosted",
                              "checksum": {"sha256": hashlib.sha256(body).hexdigest()}})
            return self._page(items, query)
        if path.startswith("/service/rest/v1/assets/") and method == "DELETE":
            asset_id = urllib.parse.unquote(path.rsplit("/", 1)[1])
            self.deleted.append(("asset", asset_id))
            for name, (i, _) in list(self.assets.items()):
                if i == asset_id:
                    del self.assets[name]
                    return _Response(204)
            self._fail(url, 404)
        if path == "/service/rest/v1/search":
            want = query.get("name", [None])[0]
            items = [c for c in self.components if want is None or c["name"] == want]
            return self._page(items, query)
        if path.startswith("/service/rest/v1/components/") and method == "DELETE":
            self.deleted.append(("component", urllib.parse.unquote(path.rsplit("/", 1)[1])))
            return _Response(204)
        if path.startswith("/v2/") and "/manifests/" in path:
            repo, _, ref = path[len("/v2/"):].partition("/manifests/")
            if (repo, ref) in self.manifests:
                return _Response(200, self.manifests[(repo, ref)])
        self._fail(url, 404)


class FakeSkopeo:
    """A stand-in for `subprocess.run` that acts like `skopeo copy`. It records each argv, and what it
    saw: the auth file's mode and text, the private folder's mode, and for a `dir:` source the folder's
    file names. It writes the digest skopeo would. With `fail` it exits with 1."""

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []         # (argv, kwargs)
        self.seen = []          # dicts: auth_mode, auth_text, folder_mode, and for dir: listing, folder

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        assert argv[1] == "copy", argv

        def opt(name):
            return argv[argv.index(name) + 1]

        auth = opt("--dest-authfile")
        with open(auth, encoding="utf-8") as fh:
            seen = {"auth_mode": os.stat(auth).st_mode & 0o777, "auth_text": fh.read(),
                    "folder_mode": os.stat(os.path.dirname(auth)).st_mode & 0o777}
        source = argv[-2]
        if source.startswith("dir:"):
            folder = source[4:]
            seen["listing"] = sorted(os.listdir(folder))
            seen["folder"] = folder
            with open(os.path.join(folder, "manifest.json"), "rb") as fh:
                digest = "sha256:" + hashlib.sha256(fh.read()).hexdigest()
        elif source.startswith("oci-archive:"):
            digest = archive.archive_digest(source[len("oci-archive:"):])
        else:
            digest = "sha256:" + "cd" * 32
        self.seen.append(seen)
        if self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "boom\n")
        with open(opt("--digestfile"), "w", encoding="utf-8") as fh:
            fh.write(digest)
        return subprocess.CompletedProcess(argv, 0, "", "")


def media_root(testcase, **kwargs):
    """Make a test media. Return `(media_root, bundle_folder)`."""
    root = tempfile.mkdtemp(prefix="import-test-")
    testcase.addCleanup(shutil.rmtree, root, ignore_errors=True)
    dest = os.path.join(root, "media")
    return dest, mtb.build(dest, **kwargs)


def temp_dir(testcase):
    path = tempfile.mkdtemp(prefix="import-test-")
    testcase.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


def rehash(manifest, bundle):
    """Make every file row in a parsed bundle-manifest.json match the file now on disk."""
    for entry in manifest["entries"]:
        for row in entry["files"]:
            with open(os.path.join(bundle, *row["bundle_path"].split("/")), "rb") as fh:
                data = fh.read()
            row["sha256"], row["size"] = mtb._sha(data), len(data)


def mutate(bundle, lock=None, manifest=None, fix_lock_sha=True, resign=True):
    """Edit `resolved.yaml` and `bundle-manifest.json` in place, then fix the sums.

    `lock` and `manifest` are functions that change the parsed document. With `fix_lock_sha` the
    manifest's `source.lock_sha256` follows the new lock. With `resign` `BUNDLE-MANIFEST` is rewritten,
    so the edited bundle still passes the hash check.
    """
    lock_path = os.path.join(bundle, "resolved.yaml")
    manifest_path = os.path.join(bundle, "bundle-manifest.json")
    if lock:
        with open(lock_path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
        lock(doc)
        with open(lock_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(yaml.safe_dump(doc, sort_keys=False))
    with open(manifest_path, encoding="utf-8") as fh:
        mdoc = json.load(fh)
    if manifest:
        manifest(mdoc)
    if fix_lock_sha:
        with open(lock_path, "rb") as fh:
            mdoc["source"]["lock_sha256"] = mtb._sha(fh.read())
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(mdoc, fh, indent=2, sort_keys=True)
        fh.write("\n")
    if resign:
        mtb.sign(bundle)
