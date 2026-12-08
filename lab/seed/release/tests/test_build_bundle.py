"""Tests for bin/build_bundle.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

A whole build runs here, with fakes for the four outside things: git, Nexus, the registry and the memory and
disk counters. The repositories are real: `createrepo_c`, `modifyrepo_c`, `dnf` and `sha256sum` of the
release-tools image run on the tiny RPMs in `fixtures/bundle/`. Only the checks that need a real bootc image
(the closure proof and its layer reading) and the S8 lock check are faked, because their own tests cover them.
Some tests patch `check_lock.check` to learn what it was given.
"""
import base64
import contextlib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import approved_index  # noqa: E402
import bundle_manifest  # noqa: E402
import build_bundle as bb  # noqa: E402
import check_lock  # noqa: E402
import gitops  # noqa: E402
import lockfile  # noqa: E402
import nexus as nx  # noqa: E402
import ocp_archive  # noqa: E402
import test_ocp_archive as toa  # noqa: E402
from test_repos_proofs import advisories_xml  # noqa: E402

FX = os.path.join(HERE, "fixtures")
GITLAB = "https://vet-git01.lab.example"
RELEASE = "platform/release"
PROJECTS = {"manifests": "platform/manifests", "catalog": "platform/catalog",
            "promotions": "platform/promotions", "bundles": "platform/bundles"}
COMMIT = "a" * 40
PROMOTIONS_HEAD = "9" * 40
BUILDS_TIP = "b" * 40
PASSWORD = "nx-p4ssw0rd-SECRET"
BOT_TOKEN = "glpat-bot-SECRET"
JOB_TOKEN = "glcbt-job-SECRET"
NOW = datetime(2026, 12, 5, 12, 5, tzinfo=timezone.utc)
NAME = "target-a-2026.12-1"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
PIN = "ab" * 32  # oc-mirror-client's sha256 in the fake catalog
RAW = "approved-raw"

# What the build adds that the lock does not name. Everything else in the bundle must be in the lock.
DERIVED = tuple(re.compile(p) for p in (
    r"repos/[^/]+/repodata/.+", r"proofs/[^/]+", r"resolved\.yaml",
    r"bundle-manifest\.json", r"BUNDLE\.md", r"BUNDLE\.html", r"BUNDLE-MANIFEST",
    r"ocp/[^/]+/(isc\.yaml|images\.txt|mirror_[0-9]+\.tar)"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _add(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def make_image(labels):
    """An OCI archive with these config labels. Returns (archive bytes, manifest bytes, manifest digest)."""
    config = json.dumps({"config": {"Labels": labels}}, sort_keys=True).encode()
    manifest = json.dumps({"schemaVersion": 2, "mediaType": OCI_MANIFEST,
                           "config": {"mediaType": OCI_CONFIG, "digest": "sha256:" + sha(config), "size": len(config)},
                           "layers": []}, sort_keys=True).encode()
    index = json.dumps({"schemaVersion": 2, "manifests": [
        {"mediaType": OCI_MANIFEST, "digest": "sha256:" + sha(manifest), "size": len(manifest)}]}).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        _add(tar, "oci-layout", b'{"imageLayoutVersion": "1.0.0"}')
        _add(tar, "blobs/sha256/" + sha(config), config)
        _add(tar, "blobs/sha256/" + sha(manifest), manifest)
        _add(tar, "index.json", index)
    return buf.getvalue(), manifest, "sha256:" + sha(manifest)


def fixture(*parts):
    with open(os.path.join(FX, *parts), "rb") as fh:
        return fh.read()


class FakeIndex:
    """What approved_index.load returns: only by_sha256 is used."""

    def __init__(self, world):
        self.world = world

    def by_sha256(self, hex64):
        record = self.world.index.get(hex64)
        return None if record is None else SimpleNamespace(record={"path": "x", "sha256": record})


class FakeGit:
    """One Git client. Every call is logged in the world, with the user and token it was made for."""

    def __init__(self, world, token, cafile, workdir, user):
        self.w, self.token, self.user = world, token, user
        world.made.append((token, user))

    def clone(self, url, dest, branch):
        w = self.w
        w.clones.append((self.user, self.token, url, branch, dest))
        project = url[len(GITLAB) + 1:-len(".git")]
        if w.clone_error and project == w.clone_error[0]:
            raise gitops.GitError(w.clone_error[1])
        if project == RELEASE and branch == "builds" and w.builds_absent:
            raise gitops.GitError("git clone failed (exit 128): fatal: Remote branch builds not found in upstream origin")
        os.makedirs(dest)
        if project == PROJECTS["catalog"]:
            entries = os.path.join(dest, "catalog", "entries")
            os.makedirs(entries)
            for name in os.listdir(os.path.join(FX, "catalog")):
                shutil.copy(os.path.join(FX, "catalog", name), entries)
            shutil.copy(os.path.join(FX, "bundle", "catalog-grype.yaml"), os.path.join(entries, "grype.yaml"))
            with open(os.path.join(entries, "oc-mirror-client.yaml"), "w") as fh:
                fh.write("id: oc-mirror-client\necosystem: raw\nverification:\n  method: sha256\n  sha256: %s\n" % PIN)
        if project == PROJECTS["catalog"] and w.policy is not None:
            with open(os.path.join(dest, "catalog", "digests.yaml"), "w") as fh:
                fh.write("extra_digests: %s\n" % json.dumps(w.policy))
        if project == RELEASE and branch == "builds":
            os.makedirs(os.path.join(dest, "builds"))
            for name in w.builds_records:
                with open(os.path.join(dest, "builds", name), "w") as fh:
                    fh.write("{}\n")

    def head(self, repo, rev="HEAD"):
        return BUILDS_TIP if os.path.basename(repo).startswith("builds") else PROMOTIONS_HEAD

    def is_ancestor(self, repo, older, newer):
        self.w.ancestor_calls.append((older, newer))
        if self.w.ancestor_error:
            raise gitops.GitError("fatal: Not a valid commit name")
        return self.w.merged

    def show_bytes(self, repo, rev, path):
        self.w.shows.append((rev, path))
        if path not in self.w.git_files:
            raise gitops.NoSuchPath("no %s at %s" % (path, rev))
        return self.w.git_files[path]

    def checkout_from(self, repo, base, branch):
        self.w.checkouts.append((base, branch))

    def commit(self, repo, message, author, trailers):
        if self.w.commit_error:
            raise RuntimeError(self.w.commit_error)
        folder = os.path.join(repo, "builds")
        self.w.commits.append((message, author, trailers))
        for name in os.listdir(folder):
            if name not in self.w.builds_records:
                with open(os.path.join(folder, name), "rb") as fh:
                    self.w.committed[name] = fh.read()
        return "c" * 40

    def push_force_with_lease(self, repo, branch, expect):
        self.w.pushes.append((branch, expect, self.user, self.token))


class FakeNexus:
    def __init__(self, world):
        self.w = world

    def _find(self, repo, path):
        self.w.nexus_calls.append((repo, path))
        if self.w.nexus_error:
            raise nx.NexusError(self.w.nexus_error)
        if (repo, path) not in self.w.blobs:
            raise nx.NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), status=404)
        return self.w.blobs[(repo, path)]

    def download(self, repo, path, dest, hasher=None):
        data = self._find(repo, path)
        with open(dest, "wb") as fh:  # like the real one, it makes no folder
            fh.write(data)
        if hasher is not None:
            hasher.update(data)

    def get(self, repo, path):
        return self._find(repo, path)


class FakeRegistry:
    def __init__(self, world):
        self.w = world

    def inspect_raw(self, repo, digest):
        return self.w.images[digest][1]

    def copy_archive(self, repo, digest, dest, form, policy, tmpdir):
        self.w.copies.append({"repo": repo, "digest": digest, "form": form, "policy": policy, "tmpdir": tmpdir,
                              "dest": dest})
        with open(dest, "wb") as fh:
            fh.write(self.w.images[digest][0])

    def close(self):
        self.w.registry_closed = True


class World:
    """The lock, the store and the git remotes of one build. `kinds` chooses which entries the lock has."""

    def __init__(self, tmp, kinds=("rpm", "bootc", "runner", "raw")):
        self.root = os.path.join(tmp, "bundles")
        os.makedirs(self.root)
        self.blobs, self.index, self.images = {}, {}, {}
        self.git_files = {}
        self.made, self.clones, self.shows, self.ancestor_calls = [], [], [], []
        self.checkouts, self.commits, self.pushes, self.copies, self.nexus_calls = [], [], [], [], []
        self.committed = {}
        self.builds_records, self.builds_absent, self.merged = [], False, True
        self.ancestor_error = self.clone_error = self.commit_error = self.nexus_error = None
        self.registry_closed = False
        self.policy = None   # extra_digests for catalog/digests.yaml; None writes no file
        self.ocp_calls = {}
        self.entries = []
        self.sizes = 0
        for kind in kinds:
            getattr(self, "_add_" + kind)()
        lock = {"schema_version": 1, "system": "target-a", "manifest_sha256": "b" * 64, "catalog_commit": "c" * 40,
                "approved_index_commit": "d" * 40, "entries": self.entries}
        self.lock = lock
        self.lock_text = lockfile.dump(lock)
        self.git_files["target-a.yaml"] = fixture("target-a.yaml")
        self.git_files["lockfiles/target-a.resolved.yaml"] = self.lock_text.encode()

    # ---- Store content ----

    def vet(self, subject_sha):
        """Put the vetting record of `subject_sha` in the store and its hash in the index. Returns its path."""
        record = json.dumps({"subject": {"sha256": subject_sha}, "verdict": "passed",
                             "decision": {"result": "auto"}}).encode()
        path = "records/%s.json" % subject_sha
        self.blobs[(RAW, path)] = record
        self.index[subject_sha] = sha(record)
        return path

    def stored(self, name, data, with_version=True):
        """A lock row for a file in the store. Its record is stored too."""
        digest = sha(data)
        path = "files/%s/%s" % (digest[:2], name)
        self.blobs[(RAW, path)] = data
        self.sizes += len(data)
        row = {"name": name, "version": "1.0", "sha256": digest, "size": len(data),
               "store": {"repo": RAW, "path": path}, "drop": False, "record": self.vet(digest)}
        if not with_version:
            del row["version"]
        return row

    def image(self, labels):
        archive, manifest, digest = make_image(labels)
        self.images[digest] = (archive, manifest)
        self.sizes += len(archive)
        return {"ref": "quay.io/x/img:1", "version": "1", "platform": "linux/amd64", "digest": digest,
                "size": len(archive), "store": {"repo": "approved-images", "name": "x/img", "tag": "1"},
                "drop": False, "record": self.vet(digest[7:])}

    # ---- Entries ----

    def _add_rpm(self):
        files = [self.stored(n, fixture("bundle", n)) for n in ("pkg-a-1.0-1.noarch.rpm", "pkg-b-1.0-1.noarch.rpm")]
        meta = self.stored("updateinfo.xml", advisories_xml(), with_version=False)
        meta["type"] = "updateinfo"
        key = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfake\n"
        self.blobs[(RAW, "keys/alma.asc")] = key
        self.entries.append({"catalog": "almalinux-10-appstream", "ecosystem": "rpm", "mode": "channel",
                             "channel": {"arch": "x86_64"}, "state": "current", "files": files, "metadata": [meta],
                             "gpg_key": {"sha256": sha(key), "store": {"repo": RAW, "path": "keys/alma.asc"}}})

    def _add_bootc(self):
        self.entries.append({"catalog": "almalinux-bootc-10.3", "ecosystem": "oci", "mode": "pinned",
                             "pinned": "10.3", "state": "current",
                             "images": [self.image({"containers.bootc": "1", "name": "bootc"})]})

    def _add_runner(self):
        self.entries.append({"catalog": "gitlab-runner-image", "ecosystem": "oci", "mode": "pinned", "pinned": "19.6.1",
                             "state": "current", "images": [self.image({"name": "runner"})]})

    def _add_raw(self):
        self.entries.append({"catalog": "ansible-community-general", "ecosystem": "raw", "mode": "pinned",
                             "pinned": "14.0.1", "state": "held",
                             "files": [self.stored("community-general-14.0.1.tar.gz", b"collection bytes")]})

    def _add_ocp(self):
        data = b"mirror archive bytes"
        digest = sha(data)
        self.sizes += len(data)
        self.ocp_archive = data
        self.entries.append({"catalog": "ocp-operators", "ecosystem": "ocp", "mode": "channel", "state": "current",
                             "ocp": {"packages": ["x"], "additional_images": [],
                                     "set_json": {"repo": RAW, "path": "ocp/set.json"},
                                     "archives": [{"sha256": digest, "size": len(data), "drop": False,
                                                   "record": self.vet(digest)}],
                                     "index_digest": "sha256:" + "5" * 64}})

    # ---- The fakes handed to the build ----

    def ocp_load_set(self, nexus, entry, registry_host, pin):
        self.ocp_calls["load"] = (nexus, entry, registry_host, pin)
        return {"namespace": "ocp/0123456789ab"}

    def ocp_builder(self, entry, catalog_entry, approved, partial, tools):
        self.ocp_calls["build"] = (entry, catalog_entry, approved, partial, tools)
        folder = os.path.join(partial, "ocp", entry["catalog"])
        os.makedirs(folder)
        row = entry["ocp"]["archives"][0]
        for name, data in (("mirror_000001.tar", self.ocp_archive), ("isc.yaml", b"isc\n"), ("images.txt", b"a\nb\n")):
            with open(os.path.join(folder, name), "wb") as fh:
                fh.write(data)
        return {"archives": [{"bundle_path": "ocp/%s/mirror_000001.tar" % entry["catalog"], "sha256": row["sha256"],
                              "size": row["size"]}],
                "namespace": approved["namespace"], "catalog_digest": "sha256:" + "1" * 64,
                "rebuilt_catalog_digest": "sha256:" + "2" * 64, "image_count": 3,
                "records": ["vetting/%s.json" % row["sha256"]], "tools": {"oc_mirror": "4.20.0"}}

    def deps(self, **over):
        values = dict(
            git=lambda token, cafile, workdir, user=None: FakeGit(self, token, cafile, workdir, user),
            nexus=lambda url, user, password, cafile: FakeNexus(self),
            registry=lambda host, user, password, cafile: FakeRegistry(self),
            run=subprocess.run, free_mb=lambda: 4000, free_disk=lambda path: 10 ** 13,
            ocp_builder=self.ocp_builder, ocp_load_set=self.ocp_load_set)
        values.update(over)
        return bb.Deps(**values)

    def total(self):
        return self.sizes


class Case(unittest.TestCase):
    kinds = ("rpm", "bootc", "runner", "raw")
    world_class = World

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="build-bundle-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = self.world_class(self.tmp, self.kinds)
        self.cfg = {"gitlab_url": GITLAB, "api_url": GITLAB + "/api/v4", "nexus_url": "https://nexus.lab.example",
                    "nexus_user": "bundle-bot", "registry_host": "registry.lab.example:5000", "ca_file": "/dev/null",
                    "projects": dict(PROJECTS), "bundle": {"root": self.w.root, "min_free_mb": 1836}}
        self.env = {"BUNDLE_TARGET": "target-a", "LOCK_COMMIT": COMMIT, "NEXUS_PASSWORD": PASSWORD,
                    "RELEASE_BOT_TOKEN": BOT_TOKEN, "CI_JOB_TOKEN": JOB_TOKEN, "CI_SERVER_URL": GITLAB,
                    "CI_PROJECT_PATH": RELEASE, "CI_PIPELINE_URL": GITLAB + "/platform/release/-/pipelines/7"}
        self.findings = []
        self.check = self.patch(bb.check_lock, "check", side_effect=lambda *a: list(self.findings))
        self.index = FakeIndex(self.w)
        self.load = self.patch(bb.approved_index, "load", side_effect=lambda *a: self.index)
        self.extract = self.patch(bb.layers, "extract_prefix", return_value=1)
        self.patch(bb.layers, "baseline_package_count", return_value=5)
        self.patch(bb.layers, "baseline_releasever", return_value="10")
        self.closure = self.patch(bb.proofs, "closure", return_value={"urls": [], "text": "closed\n"})

    def patch(self, target, name, **kw):
        p = mock.patch.object(target, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def go(self, deps=None, now=NOW):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bb.run(self.cfg, self.env, deps or self.w.deps(), lambda: now)
        return code, out.getvalue()

    def folders(self):
        return sorted(os.listdir(self.w.root))

    def bundle(self):
        return os.path.join(self.w.root, NAME)

    def read(self, *parts):
        with open(os.path.join(self.bundle(), *parts), "rb") as fh:
            return fh.read()

    def manifest(self):
        return json.loads(self.read("bundle-manifest.json"))

    def tree(self):
        out = set()
        for folder, _dirs, names in os.walk(self.bundle()):
            for name in names:
                out.add(os.path.relpath(os.path.join(folder, name), self.bundle()).replace(os.sep, "/"))
        return out

    def built(self):
        code, out = self.go()
        self.assertEqual(code, 0, out)
        return out


class TreeTests(Case):
    kinds = ("rpm", "bootc", "runner", "raw", "ocp")

    def expected(self):
        """Every path the lock names, as the build lays it out."""
        out = set()
        for entry in self.w.lock["entries"]:
            cid = entry["catalog"]
            if entry.get("gpg_key"):
                out.add("raw/gpg-keys/%s.asc" % cid)
            folder = "repos/%s/Packages" % cid if entry["ecosystem"] == "rpm" else "raw/%s" % cid
            for row in entry.get("files", []):
                out.add("%s/%s" % (folder, row["name"]))
                out.add("vetting/%s.json" % row["sha256"])
            for row in entry.get("metadata", []):
                out.add("repos/%s/vendor/%s" % (cid, row["name"]))
                out.add("vetting/%s.json" % row["sha256"])
            for row in entry.get("images", []):
                out.add("images/%s/%s.oci-archive.tar" % (cid, row["digest"][7:23]))
                out.add("vetting/%s.json" % row["digest"][7:])
            for row in (entry.get("ocp") or {}).get("archives", []):
                out.add("vetting/%s.json" % row["sha256"])
        return out

    def test_tree_equals_lock(self):
        self.built()
        extra = {p for p in self.tree() if not any(d.fullmatch(p) for d in DERIVED)}
        self.assertEqual(extra, self.expected())

    def test_manifest_lists_real_files_with_their_hashes(self):
        self.built()
        rows = [f for e in self.manifest()["entries"] for f in e["files"]]
        self.assertEqual(len(rows), 8)  # the seven with records, and the GPG key
        for row in rows:
            data = self.read(*row["bundle_path"].split("/"))
            self.assertEqual((sha(data), len(data)), (row["sha256"], row["size"]), row["bundle_path"])
            if row["bundle_path"].startswith(("ocp/", "raw/gpg-keys/")):
                self.assertNotIn("record", row)
            else:
                self.assertIn(row["record"], self.tree())

    def test_gpg_key_is_in_the_bundle_and_the_manifest(self):
        self.built()
        entry = next(e for e in self.w.lock["entries"] if e["catalog"] == "almalinux-10-appstream")
        key = self.w.blobs[(RAW, entry["gpg_key"]["store"]["path"])]
        self.assertEqual(self.read("raw", "gpg-keys", "almalinux-10-appstream.asc"), key)
        rows = [f for e in self.manifest()["entries"] for f in e["files"] if f["bundle_path"].startswith("raw/gpg-keys/")]
        self.assertEqual(rows, [{"bundle_path": "raw/gpg-keys/almalinux-10-appstream.asc",
                                 "sha256": entry["gpg_key"]["sha256"], "size": len(key)}])

    def test_folders_are_named_by_catalog_id(self):
        self.built()
        top = {}
        for path in self.tree():
            parts = path.split("/")
            if parts[0] in ("repos", "raw", "images", "ocp") and parts[1] != "gpg-keys":
                top.setdefault(parts[0], set()).add(parts[1])
        self.assertEqual(top, {"repos": {"almalinux-10-appstream"},
                               "raw": {"ansible-community-general"},
                               "images": {"almalinux-bootc-10.3", "gitlab-runner-image"},
                               "ocp": {"ocp-operators"}})

    def test_every_row_with_a_record_is_copied(self):
        self.built()
        shas = set()
        for entry in self.w.lock["entries"]:
            for row in entry.get("files", []) + entry.get("metadata", []):
                shas.add(row["sha256"])
            for row in entry.get("images", []):
                shas.add(row["digest"][7:])
            for row in (entry.get("ocp") or {}).get("archives", []):
                shas.add(row["sha256"])
        self.assertEqual(len(shas), 7)  # two RPMs, the updateinfo, two images, the raw file and the OpenShift archive
        copied = {p for p in self.tree() if p.startswith("vetting/")}
        self.assertEqual(copied, {"vetting/%s.json" % s for s in shas})
        for s in shas:
            self.assertEqual(self.read("vetting", s + ".json"), self.w.blobs[(RAW, "records/%s.json" % s)])

    def test_ocp_entry_uses_load_set_and_builder(self):
        self.built()
        nexus, entry, host, pin = self.w.ocp_calls["load"]
        self.assertIsInstance(nexus, FakeNexus)
        self.assertEqual((entry["catalog"], host, pin), ("ocp-operators", "registry.lab.example:5000", PIN))
        lock_entry, catalog_entry, approved, partial, tools = self.w.ocp_calls["build"]
        self.assertEqual(lock_entry["catalog"], "ocp-operators")
        self.assertEqual(catalog_entry["id"], "ocp-operators")
        self.assertEqual(approved, {"namespace": "ocp/0123456789ab"})
        self.assertTrue(partial.endswith(NAME + ".partial"))
        self.assertEqual(set(tools), {"createrepo_c", "dnf", "skopeo"})
        doc = self.manifest()
        entry = next(e for e in doc["entries"] if e["catalog"] == "ocp-operators")
        self.assertEqual(entry["ocp"]["namespace"], "ocp/0123456789ab")
        self.assertEqual(entry["ocp"]["image_count"], 3)
        self.assertEqual(entry["ocp"]["set_json"], {"repo": RAW, "path": "ocp/set.json"})
        self.assertEqual([f["bundle_path"] for f in entry["files"]], ["ocp/ocp-operators/mirror_000001.tar"])
        self.assertNotIn("record", entry["files"][0])
        self.assertEqual(doc["tools"]["oc_mirror"], "4.20.0")

    def test_ocp_builder_missing_fails_ocp_builder_failed(self):
        code, out = self.go(self.w.deps(ocp_builder=None, ocp_load_set=None))
        self.assertEqual(code, 1)
        self.assertIn("OCP_BUILDER_FAILED", out)
        self.assertIn("P1-F6-S4 not installed", out)
        self.assertEqual(self.folders(), [NAME + ".partial"])

    def test_ocp_error_becomes_ocp_builder_failed(self):
        class Foreign(Exception):
            code = "FOREIGN_SOURCE"

        def boom(*args):
            raise Foreign("an image from elsewhere, seen with password %s" % PASSWORD)
        code, out = self.go(self.w.deps(ocp_builder=boom, ocp_load_set=self.w.ocp_load_set))
        self.assertEqual(code, 1)
        self.assertIn("ERROR OCP_BUILDER_FAILED: FOREIGN_SOURCE", out)
        self.assertNotIn(PASSWORD, out)
        self.assertEqual(self.folders(), [NAME + ".partial"])

    def test_ocp_answer_with_a_missing_key_fails(self):
        def short(*args):
            return {"archives": []}
        code, out = self.go(self.w.deps(ocp_builder=short, ocp_load_set=self.w.ocp_load_set))
        self.assertEqual(code, 1)
        self.assertIn("OCP_BUILDER_FAILED", out)

    def test_any_builder_fault_is_ocp_builder_failed(self):
        # A KeyError (no pin in the catalog entry) or an OSError (a CA or conf write) has no `code` of its own.
        for err in (KeyError("verification"), OSError("cannot write ca.crt for password %s" % PASSWORD)):
            def boom(*args, err=err):
                raise err
            with self.subTest(err=type(err).__name__):
                code, out = self.go(self.w.deps(ocp_builder=boom, ocp_load_set=self.w.ocp_load_set))
                self.assertEqual(code, 1)
                self.assertIn("ERROR OCP_BUILDER_FAILED: %s" % type(err).__name__, out)
                self.assertNotIn("ERROR FAILED", out)
                self.assertNotIn(PASSWORD, out)
                for name in self.folders():
                    shutil.rmtree(os.path.join(self.w.root, name))


class BuildTests(Case):
    def test_success_renames_and_pushes_record(self):
        out = self.built()
        self.assertEqual(self.folders(), [NAME])
        self.assertEqual(self.w.registry_closed, True)
        self.assertEqual(len(self.w.pushes), 1)
        branch, expect, user, token = self.w.pushes[0]
        self.assertEqual((branch, expect, user, token), ("builds", BUILDS_TIP, "release-bot", BOT_TOKEN))
        message, author, trailers = self.w.commits[0]
        self.assertEqual(author, "release-bot <release-bot@noreply.vet-git01>")
        record = json.loads(self.w.committed[NAME + ".json"])
        doc = self.manifest()
        self.assertEqual(record, {
            "bundle": NAME, "target": "target-a", "state": "sealed",
            "manifest_sha256": sha(self.read("BUNDLE-MANIFEST")), "lock_commit": COMMIT,
            "total_bytes": doc["totals"]["bytes"], "created": "2026-12-05T12:05:00Z",
            "pipeline_url": GITLAB + "/platform/release/-/pipelines/7"})
        self.assertEqual(doc["bundle"]["name"], NAME)
        self.assertEqual(doc["source"]["lock_commit"], COMMIT)
        self.assertNotIn(".tmp", self.tree())
        self.assertFalse([p for p in self.tree() if p.startswith(".tmp")])
        self.assertIn("OK sealed", out)

    def test_pipeline_url_from_another_server_is_left_out(self):
        self.env["CI_PIPELINE_URL"] = "https://evil.example/x"
        self.built()
        self.assertNotIn("pipeline_url", self.manifest()["bundle"])
        self.assertNotIn("pipeline_url", json.loads(self.w.committed[NAME + ".json"]))

    def test_the_sums_file_checks_out(self):
        self.built()
        done = subprocess.run(["sha256sum", "-c", "--quiet", "BUNDLE-MANIFEST"], cwd=self.bundle(),
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_resolved_yaml_is_lock_bytes(self):
        crlf = self.w.lock_text.replace("\n", "\r\n").encode()
        self.assertIn(b"\r\n", crlf)
        self.w.git_files["lockfiles/target-a.resolved.yaml"] = crlf
        self.built()
        self.assertEqual(self.read("resolved.yaml"), crlf)
        # The manifest hashes the committed bytes, not a re-dump of the parsed lock.
        self.assertEqual(self.manifest()["source"]["lock_sha256"], sha(crlf))

    def test_absent_catalog_entry_not_in_bundle(self):
        self.built()
        self.assertFalse([p for p in self.tree() if "grype" in p])
        self.assertNotIn("grype", [e["catalog"] for e in self.manifest()["entries"]])

    def test_repositories_are_real_and_proved(self):
        self.built()
        doc = self.manifest()
        names = [p["name"] for p in doc["proofs"]]
        self.assertIn("dnf-read-almalinux-10-appstream", names)
        self.assertIn("repos/almalinux-10-appstream/repodata/repomd.xml", self.tree())
        self.assertIn(b"pkg-a", self.read("proofs", "dnf-read-almalinux-10-appstream.txt"))
        self.assertEqual(set(doc["tools"]), {"createrepo_c", "dnf", "skopeo"})
        for version in doc["tools"].values():
            self.assertRegex(version, r"^[0-9]+(\.[0-9]+)+$")

    def test_bootc_label_picks_baselines(self):
        self.built()
        bootc = next(e for e in self.w.lock["entries"] if e["catalog"] == "almalinux-bootc-10.3")["images"][0]
        short = bootc["digest"][7:23]
        self.assertEqual(self.closure.call_count, 1)  # the runner image has no containers.bootc label
        self.assertEqual([c.args[0] for c in self.extract.call_args_list],
                         [os.path.join(self.bundle() + ".partial", "images", "almalinux-bootc-10.3",
                                       short + ".oci-archive.tar")])
        name = "closure-almalinux-bootc-10.3-" + short
        self.assertEqual([p["name"] for p in self.manifest()["proofs"] if p["name"].startswith("closure")], [name])
        self.assertIn("closed", self.read("proofs", name + ".txt").decode())

    def test_closure_gets_the_bundle_repos_and_root(self):
        self.built()
        args = self.closure.call_args.args
        self.assertEqual(args[1], "10")
        self.assertEqual([os.path.basename(r) for r in args[2]], ["almalinux-10-appstream"])
        self.assertTrue(args[3].endswith(NAME + ".partial"))

    def test_skopeo_tmpdir_is_inside_partial(self):
        self.built()
        partial = self.bundle() + ".partial"
        self.assertEqual(len(self.w.copies), 2)
        for copy in self.w.copies:
            self.assertEqual(copy["tmpdir"], os.path.join(partial, ".tmp"))
            self.assertEqual(copy["policy"], os.path.join(partial, ".tmp", "policy.json"))
            self.assertEqual(copy["form"], "oci")

    def test_name_never_reuses_a_name_on_disk(self):
        os.makedirs(os.path.join(self.w.root, "target-a-2026.12-1.partial"))
        os.makedirs(os.path.join(self.w.root, "target-ab-2026.12-9"))
        self.built()
        self.assertIn("target-a-2026.12-2", self.folders())
        self.assertIn("target-a-2026.12-1.partial", self.folders())  # a person removes it, the build does not
        self.assertEqual(list(self.w.committed), ["target-a-2026.12-2.json"])

    def test_name_counts_records_on_the_builds_branch(self):
        self.w.builds_records = ["target-a-2026.12-3.json", "target-a-2026.11-8.json"]
        self.built()
        self.assertIn("target-a-2026.12-4", self.folders())

    def test_absent_builds_branch_is_started_from_main(self):
        self.w.builds_absent = True
        self.built()
        self.assertEqual(self.w.checkouts, [("main", "builds"), ("main", "builds")])  # the read, then the write
        self.assertEqual(self.w.pushes[0][:2], ("builds", None))
        self.assertIn(NAME + ".json", self.w.committed)

    def test_check_lock_gets_manifest_bytes_index_and_records(self):
        self.built()
        manifest, lock_text, catalog, index, main_lock, mode = self.check.call_args.args
        self.assertEqual(manifest, self.w.git_files["target-a.yaml"])
        self.assertEqual(lock_text, self.w.lock_text)
        self.assertIn("almalinux-10-appstream", catalog)
        self.assertIs(index, self.index)
        self.assertIsNone(main_lock)
        self.assertEqual(mode, "build")
        root, commit, records = self.load.call_args.args
        self.assertTrue(root.endswith("promotions"))
        self.assertEqual(commit, PROMOTIONS_HEAD)
        self.assertIsInstance(records, approved_index.Records)
        self.assertTrue(records.root.endswith("bundles"))
        self.assertEqual({rev for rev, _ in self.w.shows}, {COMMIT})
        self.assertEqual(self.w.ancestor_calls, [(COMMIT, "origin/main")])
        first = self.w.clones[:4]
        self.assertEqual([(c[2], c[3]) for c in first], [
            (GITLAB + "/platform/manifests.git", "main"), (GITLAB + "/platform/catalog.git", "main"),
            (GITLAB + "/platform/promotions.git", "main"), (GITLAB + "/platform/bundles.git", "vetting")])
        for user, token, *_rest in first:
            self.assertEqual((user, token), ("gitlab-ci-token", JOB_TOKEN))
        for user, token, url, branch, _dest in self.w.clones[4:]:
            self.assertEqual((user, token, url), ("release-bot", BOT_TOKEN, GITLAB + "/platform/release.git"))

    def test_work_folder_is_removed(self):
        self.built()
        dest = self.w.clones[0][4]
        self.assertFalse(os.path.exists(os.path.dirname(dest)))


class RefusalTests(Case):
    def nothing_touched(self):
        self.assertEqual(self.w.made, [])
        self.assertEqual(self.w.clones, [])
        self.assertEqual(self.folders(), [])
        self.assertEqual(self.w.nexus_calls, [])

    def test_bad_target_or_commit_refused(self):
        for key, value in (("BUNDLE_TARGET", "../x"), ("BUNDLE_TARGET", "target-a/.."), ("BUNDLE_TARGET", "Target-A"),
                           ("BUNDLE_TARGET", "a--b"), ("BUNDLE_TARGET", ""), ("BUNDLE_TARGET", "a\n"),
                           ("LOCK_COMMIT", "a" * 39), ("LOCK_COMMIT", "A" * 40), ("LOCK_COMMIT", "a" * 40 + "\n"),
                           ("LOCK_COMMIT", "main"), ("LOCK_COMMIT", ""),
                           ("CI_SERVER_URL", "https://other.example"), ("CI_PROJECT_PATH", "../x"),
                           ("CI_PROJECT_PATH", "x"), ("NEXUS_PASSWORD", ""), ("RELEASE_BOT_TOKEN", ""),
                           ("CI_JOB_TOKEN", "")):
            with self.subTest(key=key, value=value):
                env, self.env = self.env, dict(self.env, **{key: value})
                code, out = self.go()
                self.env = env
                self.assertEqual(code, 2, out)
                self.assertIn("BAD_INPUT", out)
                self.nothing_touched()

    def test_missing_variable_refused(self):
        del self.env["LOCK_COMMIT"]
        self.assertEqual(self.go()[0], 2)
        self.nothing_touched()

    def test_bad_bundle_block_refused(self):
        for bad in (None, {}, {"root": "/x"}, {"root": "", "min_free_mb": 1}, {"root": "/x", "min_free_mb": "5"},
                    {"root": "/x", "min_free_mb": True}):
            with self.subTest(bad=bad):
                cfg = dict(self.cfg)
                if bad is None:
                    del cfg["bundle"]
                else:
                    cfg["bundle"] = bad
                self.cfg = cfg
                self.assertEqual(self.go()[0], 2)
                self.nothing_touched()

    def test_busy_window_fails_before_anything(self):
        for minute in (50, 59, 20, 15):  # inside a window, and inside the 30 minutes before one
            with self.subTest(minute=minute):
                code, out = self.go(now=datetime(2026, 12, 5, 12, minute, tzinfo=timezone.utc))
                self.assertEqual(code, 1)
                self.assertIn("ERROR BUSY_WINDOW", out)
                self.nothing_touched()
        code, out = self.go(now=datetime(2026, 12, 5, 1, 50, tzinfo=timezone.utc))
        self.assertIn("BUSY_WINDOW", out)
        self.nothing_touched()

    def test_low_memory_fails_before_anything(self):
        code, out = self.go(self.w.deps(free_mb=lambda: 1835))
        self.assertEqual(code, 1)
        self.assertIn("ERROR NO_MEMORY", out)
        self.nothing_touched()
        code, out = self.go(self.w.deps(free_mb=lambda: 1836))
        self.assertEqual(code, 0, out)

    def test_low_disk_fails_before_any_fetch(self):
        asked = []

        def disk(path):
            asked.append(path)
            return self.w.total() + bb.DISK_MARGIN - 1
        code, out = self.go(self.w.deps(free_disk=disk))
        self.assertEqual(code, 1)
        self.assertIn("ERROR NO_DISK", out)
        self.assertEqual(asked, [self.w.root])
        self.assertEqual(self.folders(), [])
        self.assertEqual(self.w.nexus_calls, [])
        self.assertEqual(self.w.copies, [])
        self.assertEqual(self.w.pushes, [])
        code, out = self.go(self.w.deps(free_disk=lambda path: self.w.total() + bb.DISK_MARGIN))
        self.assertEqual(code, 0, out)

    def test_lock_not_on_main_fails(self):
        self.w.merged = False
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR NOT_MERGED", out)
        self.assertEqual(self.w.nexus_calls, [])
        self.assertEqual(self.folders(), [])
        self.w.ancestor_error = True  # git does not know the commit at all
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("NOT_MERGED", out)

    def test_missing_manifest_is_not_merged(self):
        del self.w.git_files["target-a.yaml"]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("NOT_MERGED", out)
        self.assertEqual(self.folders(), [])

    def test_missing_lock_goes_to_the_check(self):
        del self.w.git_files["lockfiles/target-a.resolved.yaml"]
        self.findings = [check_lock.Finding("NO_LOCK", None, "there is no lock file")]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("NO_LOCK", out)
        self.assertIsNone(self.check.call_args.args[1])
        self.assertEqual(self.w.nexus_calls, [])

    def test_lock_that_is_not_utf8_is_stale(self):
        self.w.git_files["lockfiles/target-a.resolved.yaml"] = b"\xff\xfe"
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("LOCK_STALE", out)
        self.check.assert_not_called()
        self.assertEqual(self.folders(), [])

    def test_check_lock_finding_fails_before_fetch(self):
        self.findings = [check_lock.Finding("NOT_RESOLVED", "almalinux-10-appstream", "the entry is stale"),
                         check_lock.Finding("PIN_MISMATCH", "ansible-community-general", "the pin differs")]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR NOT_RESOLVED [almalinux-10-appstream]: the entry is stale", out)
        self.assertIn("ERROR PIN_MISMATCH [ansible-community-general]", out)
        self.assertEqual(self.w.nexus_calls, [])
        self.assertEqual(self.w.copies, [])
        self.assertEqual(self.folders(), [])
        self.assertEqual(self.w.pushes, [])

    def test_many_findings_are_cut_off(self):
        self.findings = [check_lock.Finding("NOT_RESOLVED", "e%d" % n, "bad") for n in range(25)]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertEqual(out.count("ERROR NOT_RESOLVED"), bb.MAX_LINES)
        self.assertIn("and 5 more", out)

    def test_bad_index_is_reported(self):
        self.load.side_effect = bb.IndexProblem("BAD_INDEX", "no vetting record at x")
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR BAD_INDEX: no vetting record at x", out)
        self.assertEqual(self.w.nexus_calls, [])


class FailureTests(Case):
    def test_failure_leaves_partial_only(self):
        del self.w.blobs[(RAW, self.w.lock["entries"][0]["files"][1]["store"]["path"])]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR LOCK_STORE_MISMATCH", out)
        self.assertEqual(self.folders(), [NAME + ".partial"])
        self.assertIn("left for a person to read", out)
        self.assertEqual(self.w.pushes, [])
        self.assertTrue(self.w.registry_closed)

    def test_wrong_hash_in_the_store_fails(self):
        row = self.w.lock["entries"][0]["files"][0]
        self.w.blobs[(RAW, row["store"]["path"])] = b"not the rpm"
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("LOCK_STORE_MISMATCH", out)
        self.assertEqual(self.folders(), [NAME + ".partial"])

    def test_record_that_differs_from_the_index_fails(self):
        row = self.w.lock["entries"][0]["files"][0]
        self.w.index[row["sha256"]] = "0" * 64
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("RECORD_MISMATCH", out)
        self.assertEqual(self.folders(), [NAME + ".partial"])

    def test_row_missing_from_the_index_fails(self):
        row = self.w.lock["entries"][0]["files"][0]
        del self.w.index[row["sha256"]]
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("RECORD_MISMATCH", out)

    def test_unsafe_file_name_in_the_lock_fails(self):
        self.w.lock["entries"][0]["files"][0]["name"] = "../../evil.rpm"
        self.w.git_files["lockfiles/target-a.resolved.yaml"] = lockfile.dump(self.w.lock).encode()
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("LOCK_STORE_MISMATCH", out)
        self.assertFalse(os.path.exists(os.path.join(self.w.root, "evil.rpm")))

    def test_closure_error_from_layers_fails(self):
        self.extract.side_effect = ValueError("a layer is unreadable")
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("CLOSURE_FAILED", out)
        self.assertIn("a layer is unreadable", out)

    def test_a_folder_name_clash_does_not_blame_the_other_folder(self):
        real = os.makedirs

        def clash(path, *args, **kw):
            if str(path).endswith(".partial/.tmp") or str(path).endswith(".partial" + os.sep + ".tmp"):
                real(path, *args, **kw)   # the folder is there already: it is another build's
                raise FileExistsError(path)
            return real(path, *args, **kw)
        with mock.patch.object(bb.os, "makedirs", side_effect=clash):
            code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR FAILED FileExistsError", out)
        self.assertNotIn("is left for a person to read", out)

    def test_push_refused_leaves_the_sealed_bundle(self):
        def refuse(self_, repo, branch, expect):
            raise gitops.PushRefused("the push of builds was refused")
        with mock.patch.object(FakeGit, "push_force_with_lease", refuse):
            code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR GIT", out)
        self.assertIn("sealed under", out)
        self.assertEqual(self.folders(), [NAME])


class NoBaselineTests(Case):
    kinds = ("rpm", "runner", "raw")

    def test_no_baseline_with_rpms_fails_closure(self):
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR CLOSURE_FAILED: no bootc baseline image in the bundle", out)
        self.closure.assert_not_called()
        self.assertEqual(self.folders(), [NAME + ".partial"])


class NoRpmTests(Case):
    kinds = ("runner", "raw")

    def test_bundle_without_rpms_needs_no_baseline(self):
        self.built()
        self.closure.assert_not_called()
        self.assertEqual(self.manifest()["proofs"], [])
        self.assertFalse([p for p in self.tree() if p.startswith("repos/")])


class DigestBuildTests(Case):
    """Extra digests (P2-F9-S1 R8). A raw-only lock keeps these tests free of skopeo and dnf."""
    kinds = ("raw",)

    def setUp(self):
        super().setUp()
        self.row = self.w.lock["entries"][0]["files"][0]
        self.data = self.w.blobs[(RAW, self.row["store"]["path"])]

    def deps(self):
        """The real `run`, except that a tool missing from this host answers `--version` (the job image has them)."""
        def run(argv, **kw):
            if shutil.which(argv[0]) is None and argv[-1] == "--version":
                return subprocess.CompletedProcess(argv, 0, stdout=b"%s 1.2.3\n" % argv[0].encode(), stderr=b"")
            return subprocess.run(argv, **kw)
        return self.w.deps(run=run)

    def build(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bb.run(self.cfg, self.env, self.deps(), lambda: NOW)
        return code, out.getvalue()

    def record_digests(self, **digests):
        """Give the file's vetting record `subject.digests`, and re-index the record."""
        record = {"subject": {"sha256": self.row["sha256"], "digests": digests}, "verdict": "passed",
                  "decision": {"result": "auto"}}
        data = json.dumps(record).encode()
        self.w.blobs[(RAW, self.row["record"])] = data
        self.w.index[self.row["sha256"]] = sha(data)

    def good384(self):
        return hashlib.sha384(self.data).hexdigest()

    def test_policy_sha384_seals_both_lists(self):
        self.w.policy = ["sha384"]
        self.record_digests(sha384=self.good384())
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertIn("BUNDLE-MANIFEST.sha384", self.tree())
        text = self.read("BUNDLE-MANIFEST.sha384").decode()
        self.assertIn("%s  raw/ansible-community-general/community-general-14.0.1.tar.gz" % self.good384(), text)
        self.assertNotIn("BUNDLE-MANIFEST", text)
        self.assertIn("  BUNDLE-MANIFEST.sha384\n", self.read("BUNDLE-MANIFEST").decode())
        record = json.loads(self.w.committed[NAME + ".json"])
        self.assertEqual(record["manifest_sha256"], sha(self.read("BUNDLE-MANIFEST")))
        if shutil.which("sha384sum"):
            done = subprocess.run(["sha384sum", "-c", "--strict", "--quiet", "BUNDLE-MANIFEST.sha384"],
                                  cwd=self.bundle(), capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)
        else:
            self.skipTest("sha384sum is not installed here: the real-tool check was not run")

    def test_policy_empty_writes_no_extra_list(self):
        self.w.policy = []
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertFalse([p for p in self.tree() if p.startswith("BUNDLE-MANIFEST.")])
        self.assertNotIn("BUNDLE-MANIFEST.", self.read("BUNDLE-MANIFEST").decode())

    def test_no_policy_file_is_the_same_as_an_empty_one(self):
        self.w.policy = None
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertFalse([p for p in self.tree() if p.startswith("BUNDLE-MANIFEST.")])

    def test_a_record_without_digests_builds_as_before_under_a_policy(self):
        self.w.policy = ["sha384"]
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertIn("BUNDLE-MANIFEST.sha384", self.tree())

    def test_a_policy_logs_how_many_files_have_no_extra_digests(self):
        self.w.policy = ["sha384"]
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertIn("INFO 1 of 1 fetched files have no extra digests in their vetting record", out)

    def test_an_empty_policy_logs_no_such_line(self):
        self.w.policy = []
        code, out = self.build()
        self.assertNotIn("no extra digests", out)

    def test_two_extra_lists_name_the_same_files_and_no_list(self):
        self.w.policy = ["sha512", "sha384"]
        self.record_digests(sha384=self.good384(), sha512=hashlib.sha512(self.data).hexdigest())
        code, out = self.build()
        self.assertEqual(code, 0, out)
        paths = {}
        for alg in ("sha384", "sha512"):
            rows = self.read("BUNDLE-MANIFEST." + alg).decode().splitlines()
            paths[alg] = [r.split("  ", 1)[1] for r in rows]
            self.assertFalse([p for p in paths[alg] if p.startswith("BUNDLE-MANIFEST")])
        self.assertEqual(paths["sha384"], paths["sha512"])
        top = self.read("BUNDLE-MANIFEST").decode()
        self.assertIn("  BUNDLE-MANIFEST.sha384\n", top)
        self.assertIn("  BUNDLE-MANIFEST.sha512\n", top)
        for alg in ("sha384", "sha512"):
            if not shutil.which(alg + "sum"):
                self.skipTest("%ssum is not installed here" % alg)
            done = subprocess.run([alg + "sum", "-c", "--strict", "--quiet", "BUNDLE-MANIFEST." + alg],
                                  cwd=self.bundle(), capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_file_that_differs_from_its_records_sha384_stops_the_build(self):
        self.w.policy = ["sha384"]
        self.record_digests(sha384="0" * 96)
        code, out = self.build()
        self.assertEqual(code, 1)
        self.assertIn("RECORD_MISMATCH", out)
        self.assertIn("DIGEST_MISMATCH", out)
        self.assertIn("community-general-14.0.1.tar.gz", out)
        self.assertEqual(self.folders(), [NAME + ".partial"])

    def test_a_bad_policy_file_stops_the_build_before_any_fetch(self):
        self.w.policy = ["md5"]
        code, out = self.build()
        self.assertEqual(code, 1)
        self.assertIn("digests.yaml", out)
        self.assertIn("DIGEST_UNSUPPORTED", out)
        self.assertEqual(self.folders(), [])


class SecretTests(Case):
    def failed(self):
        code, out = self.go()
        self.assertEqual(code, 1, out)
        for secret in (PASSWORD, BOT_TOKEN, JOB_TOKEN):
            self.assertNotIn(secret, out)
        self.assertIn("***", out)
        return out

    def test_store_fault_is_blanked(self):
        self.w.nexus_error = "GET failed for bundle-bot:%s at the gateway" % PASSWORD
        self.failed()

    def test_git_fault_is_blanked(self):
        self.w.clone_error = ("platform/catalog", "git clone failed: %s@vet-git01 %s" % (JOB_TOKEN, BOT_TOKEN))
        self.assertIn("ERROR GIT", self.failed())

    def test_unexpected_fault_is_blanked(self):
        self.w.commit_error = "boom with %s" % BOT_TOKEN
        self.assertIn("ERROR FAILED RuntimeError: boom with ***", self.failed())

    def test_the_encoded_store_token_is_blanked(self):
        token = base64.b64encode(("bundle-bot:%s" % PASSWORD).encode()).decode()
        self.w.nexus_error = "the gateway echoed Authorization: Basic %s" % token
        out = self.failed()
        self.assertNotIn(token, out)

    def test_success_output_has_no_secret(self):
        out = self.built()
        for secret in (PASSWORD, BOT_TOKEN, JOB_TOKEN):
            self.assertNotIn(secret, out)

    def test_nexus_error_is_store_mismatch(self):
        self.w.nexus_error = "GET failed for bundle-bot:%s" % PASSWORD
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("ERROR LOCK_STORE_MISMATCH: GET failed for bundle-bot:***", out)


class OcpWorld(World):
    """A world whose ocp entry has the lock's real shape and a set.json to match, for S4's own code to run on."""

    def _add_ocp(self):
        rh = "registry.redhat.io/"
        images = [{"source": toa.CATALOG, "digest": toa.INDEX, "pushed_digest": "sha256:" + toa.A_CAT},
                  {"source": toa.CATALOG, "digest": "sha256:" + toa.A_CAT}]
        for hexd, repo in ((toa.A_UBI, toa.UBI_REPO), (toa.A_BUNDLE, toa.BUNDLE_REPO), (toa.A_OPER, toa.OPER_REPO)):
            images.append({"source": rh + repo, "digest": "sha256:" + hexd})
        for repo, hexd in [(toa.UBI_REPO, k) for k in toa.UBI_KIDS] + [(toa.OPER_REPO, toa.OPER_KID),
                                                                       (toa.BUNDLE_REPO, toa.BUNDLE_SIG)]:
            images.append({"source": rh + repo, "digest": "sha256:" + hexd})
        self.blobs[(RAW, toa.SET_PATH)] = json.dumps(toa.set_doc(images=images, extra=[])).encode()
        block = toa.small_lock()["ocp"]
        rows = []
        for digest, size in ((toa.ARCH1, 5), (toa.ARCH2, 6)):
            self.sizes += size
            rows.append({"sha256": digest, "size": size, "drop": False, "record": self.vet(digest)})
        block["archives"] = rows
        self.entries.append({"catalog": "ocp-operators", "ecosystem": "ocp", "mode": "channel", "state": "current",
                             "ocp": block})


class OcpBuildTests(Case):
    """A whole bundle build with S4's real `load_set` and `build`. Only the registry and oc-mirror are fake."""
    kinds = ("raw", "ocp")
    world_class = OcpWorld

    def setUp(self):
        super().setUp()
        self.tools = toa.FakeTools(self.tmp)
        with open(self.tools.release_file, "w") as fh:
            fh.write("release=%s\ntarball_sha256=%s\n" % (toa.RELEASE, PIN))
        home = os.path.join(self.tmp, "ocp-home")
        self.builder = functools.partial(
            ocp_archive.build, conf_path=os.path.join(home, "registries.conf"), ca_path=os.path.join(home, "ca.crt"),
            env={"PATH": "/usr/bin", "HOME": home, "NEXUS_PASSWORD": PASSWORD})
        self.catalog_entry = toa.small_entry()
        real = bb.resolve.load_catalog

        def load(path):
            found = real(path)
            found["ocp-operators"] = self.catalog_entry
            return found
        self.patch(bb.resolve, "load_catalog", side_effect=load)

    def deps(self):
        return self.w.deps(ocp_builder=self.builder, ocp_load_set=ocp_archive.load_set,
                           ocp_tools=lambda registry, run: self.tools)

    def test_the_disk_guard_counts_the_openshift_archives(self):
        archives = sum(r["size"] for e in self.w.lock["entries"] for r in (e.get("ocp") or {}).get("archives", []))
        self.assertGreater(archives, 0)
        short = self.w.total() - archives + bb.DISK_MARGIN   # enough for everything but the archives
        code, out = self.go(self.w.deps(free_disk=lambda path: short, ocp_builder=self.builder,
                                        ocp_load_set=ocp_archive.load_set, ocp_tools=lambda r, run: self.tools))
        self.assertEqual(code, 1)
        self.assertIn("ERROR NO_DISK", out)
        self.assertEqual(self.folders(), [])

    def test_the_real_builder_fills_the_ocp_block(self):
        code, out = self.go(self.deps())
        self.assertEqual(code, 0, out)
        doc = self.manifest()
        bundle_manifest.validate(doc)
        entry = next(e for e in doc["entries"] if e["catalog"] == "ocp-operators")
        self.assertEqual(entry["ocp"], {
            "namespace": toa.NS, "catalog_digest": "sha256:" + toa.A_CAT, "rebuilt_catalog_digest": toa.REBUILT,
            "image_count": 4, "set_json": {"repo": RAW, "path": toa.SET_PATH},
            "records": ["vetting/%s.json" % toa.ARCH1, "vetting/%s.json" % toa.ARCH2]})
        self.assertEqual([f["bundle_path"] for f in entry["files"]], ["ocp/ocp-operators/mirror_000001.tar"])
        tar = self.read("ocp", "ocp-operators", "mirror_000001.tar")
        self.assertEqual((entry["files"][0]["sha256"], entry["files"][0]["size"]), (sha(tar), len(tar)))
        self.assertEqual(doc["tools"]["oc_mirror"], toa.RELEASE)
        self.assertTrue({"createrepo_c", "dnf", "skopeo"} <= set(doc["tools"]))
        for rec in (toa.ARCH1, toa.ARCH2):
            self.assertIn("vetting/%s.json" % rec, self.tree())

    def test_the_tree_holds_the_three_files_and_no_scratch(self):
        self.built_with(self.deps())
        tree = self.tree()
        for name in ("mirror_000001.tar", "isc.yaml", "images.txt"):
            self.assertIn("ocp/ocp-operators/" + name, tree)
        self.assertFalse([p for p in tree if p.startswith(".tmp") or "/.tmp/" in p or "working-dir" in p])

    def test_oc_mirror_ran_in_the_partial_folders_tmp(self):
        self.built_with(self.deps())
        scratch = os.path.join(self.w.root, NAME + ".partial", ".tmp", "ocp-ocp-operators")
        first, second = self.tools.calls
        self.assertEqual((first["dry_run"], second["dry_run"]), (True, False))
        self.assertEqual(first["target"], os.path.join(scratch, "out"))
        self.assertTrue(first["cache"].startswith(scratch))

    def test_the_builder_got_the_registry_and_the_run_it_was_built_from(self):
        seen = []
        deps = self.deps()
        make = deps.ocp_tools
        deps.ocp_tools = lambda registry, run: seen.append((registry, run)) or make(registry, run)
        self.built_with(deps)
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0][0], FakeRegistry)
        self.assertIs(seen[0][1], subprocess.run)

    def test_an_archive_that_fails_its_checks_is_ocp_builder_failed(self):
        self.tools.archive_over = {"catalogs": {}}
        code, out = self.go(self.deps())
        self.assertEqual(code, 1)
        self.assertIn("ERROR OCP_BUILDER_FAILED: PACKAGE_MISSING", out)
        self.assertNotIn(PASSWORD, out)
        self.assertEqual(self.folders(), [NAME + ".partial"])
        left = os.path.join(self.w.root, NAME + ".partial", ".tmp", "ocp-ocp-operators", "out", "mirror_000001.tar")
        self.assertTrue(os.path.exists(left))        # left for a person to read, with the partial folder
        self.assertFalse(os.path.exists(os.path.join(self.w.root, NAME + ".partial", "ocp")))

    def test_a_bad_catalog_entry_is_bad_lock_and_oc_mirror_never_runs(self):
        self.catalog_entry["source"]["operators"]["catalog"] = "not-a-reference"
        code, out = self.go(self.deps())
        self.assertEqual(code, 1)
        self.assertIn("ERROR OCP_BUILDER_FAILED: BAD_LOCK", out)
        self.assertEqual(self.tools.calls, [])

    def test_a_set_that_does_not_match_the_lock_is_bad_lock(self):
        doc = json.loads(self.w.blobs[(RAW, toa.SET_PATH)])
        doc["archives"] = doc["archives"][:1]
        self.w.blobs[(RAW, toa.SET_PATH)] = json.dumps(doc).encode()
        code, out = self.go(self.deps())
        self.assertEqual(code, 1)
        self.assertIn("ERROR OCP_BUILDER_FAILED: BAD_LOCK", out)
        self.assertEqual(self.tools.calls, [])

    def test_a_missing_set_json_is_ocp_builder_failed(self):
        del self.w.blobs[(RAW, toa.SET_PATH)]
        code, out = self.go(self.deps())
        self.assertEqual(code, 1)
        self.assertIn("OCP_BUILDER_FAILED", out)

    def built_with(self, deps):
        code, out = self.go(deps)
        self.assertEqual(code, 0, out)
        return out

    def test_the_real_defaults_are_s4s(self):
        self.assertEqual(bb._ocp_hooks(), (ocp_archive.build, ocp_archive.load_set))
        self.assertIs(bb._ocp_tools(), ocp_archive.Tools)


@unittest.skipUnless(os.path.exists("/proc/meminfo"), "Linux only")
class HostTests(unittest.TestCase):
    def test_free_mb_reads_meminfo(self):
        self.assertGreater(bb._free_mb(), 0)

    def test_ocp_hooks_are_a_pair(self):
        builder, loader = bb._ocp_hooks()
        self.assertEqual(builder is None, loader is None)


if __name__ == "__main__":
    unittest.main()
