"""Helpers for the OpenShift tests (P1-F8-S5, #176): the spike's real oc-mirror output, the one rule that
turns its prefix into the real one, and the fakes and the base test case for the `ocp-load` run.

The fixtures in `fixtures/ocp/` come from a spike. Their image refs use `spike-f8s5/` where the real run
uses `ocp/`. The files stay as the spike wrote them. Tests read them through `unspike`, so the prefix is
rewritten in one place only.
"""
import base64
import datetime
import hashlib
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fakes  # noqa: E402
import ocp_check  # noqa: E402
import ocp_load  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "ocp")
SPIKE_PREFIX = "spike-f8s5/"
REAL_PREFIX = "ocp/"


def fixture_path(name):
    return os.path.join(FIXTURES, *name.split("/"))


def facts():
    """FACTS.yaml, as a dict."""
    with open(fixture_path("FACTS.yaml"), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def unspike(text):
    """The text with the spike's prefix turned into the real one."""
    return text.replace(SPIKE_PREFIX, REAL_PREFIX)


def fixture_text(name):
    with open(fixture_path(name), encoding="utf-8", newline="") as fh:
        return unspike(fh.read())


def cluster_dir(testcase):
    """A temp copy of the fixture's cluster-resources, each file passed through `unspike`.

    The folder is removed when the test ends.
    """
    folder = tempfile.mkdtemp(prefix="ocp-cluster-")
    testcase.addCleanup(shutil.rmtree, folder, True)
    source = fixture_path("cluster-resources")
    for name in sorted(os.listdir(source)):
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="") as fh:
            fh.write(fixture_text("cluster-resources/" + name))
    return folder


# ---- the `ocp-load` run (Task 7) ---------------------------------------------------------------------------------

CATALOG_REPO = "ocp/redhat/redhat-operator-index"
# A path that matches `ocp_load.CATALOG_JSON_GLOB`, in the shape of FACTS `catalog_json_glob`.
CATALOG_JSON_AT = ("operator-catalogs/redhat-operator-index/abc123/filtered-catalogs/def456/"
                   "catalog-config/ghi789/catalog.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeMirror:
    """A stand-in for `subprocess.run` that acts like oc-mirror.

    A dry run writes the fixture `mapping.txt` to `MAPPING_PATH` under `<src>/working-dir`. A real run writes
    `cluster-resources/` and a `catalog.json` at a path that matches `CATALOG_JSON_GLOB`. Every text goes
    through `unspike`. `calls` lists `(kind, argv, kwargs)`, with kind `dry` or `real`.

    Knobs: `dry_log` and `real_log` are what it prints. `fail` maps a kind to `(exit code, output)`. `hook(kind,
    src)` runs first, so a test can move a tag as a real run would. `edit(kind, src)` runs after the files are
    written, so a test can change one. `extra_mapping` is added to the dry run's mapping. `events` is a list
    shared with the store, so a test can see the order of both.
    """

    def __init__(self, events=None):
        self.calls = []
        self.dry_log = ""
        self.real_log = ""
        self.fail = {}
        self.hook = None
        self.edit = None
        self.extra_mapping = ""
        self.events = events if events is not None else []

    def __call__(self, argv, **kwargs):
        kind = "dry" if "--dry-run" in argv else "real"
        src = argv[argv.index("--from") + 1][len("file://"):]
        self.calls.append((kind, list(argv), kwargs))
        self.events.append(("mirror", kind))
        if self.hook:
            self.hook(kind, src)
        if kind in self.fail:
            code, text = self.fail[kind]
            return subprocess.CompletedProcess(argv, code, text, None)
        working = os.path.join(src, "working-dir")
        if kind == "dry":
            self._write(os.path.join(working, *ocp_load.MAPPING_PATH.split("/")),
                        fixture_text("mapping.txt") + self.extra_mapping)
        else:
            for name in sorted(os.listdir(fixture_path("cluster-resources"))):
                self._write(os.path.join(working, "cluster-resources", name),
                            fixture_text("cluster-resources/" + name))
            self._write(os.path.join(working, *CATALOG_JSON_AT.split("/")), fixture_text("catalog.json"))
        if self.edit:
            self.edit(kind, src)
        return subprocess.CompletedProcess(argv, 0, self.dry_log if kind == "dry" else self.real_log, None)

    @staticmethod
    def _write(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)


class OcpStore(fakes.FakeStore):
    """A `FakeStore` that notes each raw read, download, inspect and put in `events`, and whose auth file holds
    the base64 of `user:password`, as the real one does."""

    def __init__(self, events, user, password, **kw):
        super().__init__(**kw)
        self.events = events
        self.user, self.password = user, password

    def read_raw(self, path):
        self.events.append(("read_raw", path))
        return super().read_raw(path)

    def get_raw(self, path, dest):
        self.events.append(("get_raw", path))
        return super().get_raw(path, dest)

    def inspect_raw(self, repo, digest=None, ref=None):
        self.events.append(("inspect", repo))
        return super().inspect_raw(repo, digest=digest, ref=ref)

    def put_raw(self, path, fileobj, expect_sha256):
        self.events.append(("put_raw", path))
        return super().put_raw(path, fileobj, expect_sha256)

    def authfile(self):
        folder = tempfile.mkdtemp(prefix="fake-auth-")
        self.authfolders.append(folder)
        path = os.path.join(folder, "auth.json")
        auth = base64.b64encode(("%s:%s" % (self.user, self.password)).encode()).decode()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"auths": {self.registry: {"auth": auth}}}, fh)
        return path


class OcpCase(unittest.TestCase):
    """A base test case for `ocp_load.main`: a state folder, a scratch folder, and a store seeded from the fixtures.

    The fixture hashes can't be used as they stand. The committed `bundle-manifest.json` is a cut file, so its
    line in BUNDLE-MANIFEST is the hash of the full file, and the 5 GB tar is not kept. `seed` builds a tiny tar,
    then writes the tar's row in the manifest (`sha256`, `size`), the tar's line in BUNDLE-MANIFEST and the line
    for `bundle-manifest.json` itself. Call it again in a test to change the shape (two tars, a wrong count).
    """

    BUNDLE = "target-a-2026.11-4"
    USER = "import"
    PASSWORD = "pw-S3cret-Xq7"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ocp-case-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.folder("state")
        self.scratch = self.folder("scratch")
        self.ca = self.folder("ca")
        self.password_file = os.path.join(self.tmp, "password")
        with open(self.password_file, "w", encoding="utf-8") as fh:
            fh.write(self.PASSWORD + "\n")
        self.release_file = os.path.join(self.tmp, "release")
        self.write_release(facts()["tools_oc_mirror"])
        self.events = []
        self.store = OcpStore(self.events, self.USER, self.PASSWORD)
        self.mirror = FakeMirror(self.events)
        self.clock = itertools.count()
        self.sleeps = []   # what the code asked to wait; no test really sleeps
        self.seed()
        self.mark_imported()

    def folder(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        return path

    def write_release(self, version):
        with open(self.release_file, "w", encoding="utf-8") as fh:
            fh.write("release=%s\ntarball_sha256=%s\n" % (version, "ab" * 32))

    def mark_imported(self):
        path = os.path.join(self.state, "imported", self.BUNDLE + ".json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"bundle": self.BUNDLE, "result": "imported"}, fh)

    def ocp_path(self, name):
        return "ocp/%s/ocp-operators/%s" % (self.BUNDLE, name)

    def seed(self, tars=1, image_count=None, sums_edit=None, manifest_edit=None):
        """Fill the fake store with the bundle's files, and say which references answer with which hash."""
        manifest = json.loads(fixture_text("bundle-manifest.json"))
        entry = manifest["entries"][0]
        self.tar_names = ["mirror_%06d.tar" % n for n in range(1, tars + 1)]
        self.tars = {}
        for name in self.tar_names:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                body = ("a tiny stand-in for " + name).encode()
                member = tarfile.TarInfo("note-" + name)
                member.size = len(body)
                tar.addfile(member, io.BytesIO(body))
            self.tars[name] = buf.getvalue()
        entry["files"] = [{"bundle_path": "ocp/ocp-operators/" + name, "sha256": sha(self.tars[name]),
                           "size": len(self.tars[name])} for name in self.tar_names]
        if image_count is not None:
            entry["ocp"]["image_count"] = image_count
        if manifest_edit:
            manifest_edit(manifest)
        manifest_text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        sums = {}
        for line in fixture_text("BUNDLE-MANIFEST").splitlines():
            digest, path = line.split("  ", 1)
            if not path.endswith(".tar"):
                sums[path] = digest
        sums["bundle-manifest.json"] = sha(manifest_text.encode())
        for name in self.tar_names:
            sums["ocp/ocp-operators/" + name] = sha(self.tars[name])
        if sums_edit:
            sums_edit(sums)
        self.manifest = manifest
        self.pinned = entry["ocp"]["catalog_digest"]
        self.rebuilt = entry["ocp"]["rebuilt_catalog_digest"]
        self.images_text = fixture_text("images.txt")
        self.isc_text = fixture_text("isc.yaml")
        self.images = ocp_check.read_images(self.images_text)
        self.store.files = {
            "bundles/%s/BUNDLE-MANIFEST" % self.BUNDLE: "".join("%s  %s\n" % (d, p) for p, d in sums.items()).encode(),
            "bundles/%s/bundle-manifest.json" % self.BUNDLE: manifest_text.encode(),
            self.ocp_path("isc.yaml"): self.isc_text.encode(),
            self.ocp_path("images.txt"): self.images_text.encode(),
        }
        for name in self.tar_names:
            self.store.files[self.ocp_path(name)] = self.tars[name]
        # Each good reference answers with the right hash. The vendor path is kept under `ocp/`.
        tag = ocp_check.catalog_tag(self.rebuilt)
        self.store.raw_hashes = {(CATALOG_REPO, self.rebuilt): self.rebuilt, (CATALOG_REPO, tag): self.rebuilt}
        for repo, digest in self.other_images():
            self.store.raw_hashes[(repo, digest)] = digest

    def other_images(self):
        """(repo, digest) of each image that is not the catalog."""
        return [("ocp/" + path, digest) for _, path, digest in self.images if digest != self.pinned]

    def run_main(self, *extra, bundle=None, env=None, run=None):
        """`ocp_load.main` on the case's folders. Returns `(exit code, record, output text)`."""
        argv = [bundle or self.BUNDLE, "--state", self.state, "--scratch", self.scratch, "--ca-dir", self.ca,
                "--password-file", self.password_file, "--release-file", self.release_file] + list(extra)
        base = {"PATH": os.environ.get("PATH", "/usr/bin"), "SC_HOST": "imp01", "SC_SCRATCH_FREE": str(10 ** 12)}
        base.update(env or {})
        out = io.StringIO()
        start = datetime.datetime(2026, 12, 1, 3, 0, 0, tzinfo=datetime.timezone.utc)
        code = ocp_load.main(argv, env=base, store=self.store, run=run or self.mirror,
                             now=lambda: start + datetime.timedelta(seconds=next(self.clock)), out=out,
                             sleep=self.sleeps.append)
        text = out.getvalue()
        return code, json.loads(text.strip().splitlines()[-1]), text
