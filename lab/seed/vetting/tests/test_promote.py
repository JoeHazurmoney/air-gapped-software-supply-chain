"""Tests for bin/promote.py and bin/promote_move.py, the promotion job (story P1-F5-S1, #142).

Nexus, skopeo and git are fakes held by one `World`. No network and no real skopeo.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import contextlib
import copy
import datetime
import hashlib
import http.server
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import jsonschema
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import approved  # noqa: E402
import image_move  # noqa: E402
import nexus as nx  # noqa: E402
import ocp_promote  # noqa: E402
import promo_git  # noqa: E402
import promo_index  # noqa: E402
import promote  # noqa: E402
import promote_move as pm  # noqa: E402
import records  # noqa: E402
import test_drop_map as tdm  # noqa: E402
from gitrepo import GitBranch, GitError  # noqa: E402
from test_nexus import Server  # noqa: E402

QHOST, AHOST = "10.77.0.131:5002", "10.77.0.131:5003"
PW, TOKEN_P, TOKEN_B, TOKEN_J = "s3cret-pw", "glpat-PROMOTIONS-1", "glpat-BUNDLES-2", "job-token-3"
POLICY = "e" * 40
RAW_A, RAW_B = "drop-20261127-1-raw", "drop-20261127-2-raw"
NOW = datetime.datetime(2026, 11, 28, 12, 0, 0, tzinfo=datetime.timezone.utc)
with open(os.path.join(HERE, "fixtures", "vetting-record.schema.json"), encoding="utf-8") as _f:
    RECORD_SCHEMA = _f.read()
with open(os.path.join(HERE, "fixtures", "promotion-entry.schema.json"), encoding="utf-8") as _f:
    ENTRY_SCHEMA = _f.read()
with open(os.path.join(HERE, "fixtures", "ocp-set.schema.json"), encoding="utf-8") as _f:
    SET_SCHEMA = _f.read()
ENTRY_VALID = jsonschema.Draft202012Validator(json.loads(ENTRY_SCHEMA))
RECORD_VALID = jsonschema.Draft202012Validator(json.loads(RECORD_SCHEMA))


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Crash(BaseException):
    """Stands in for the job being killed. The job must not catch it."""


def make_record(drop, hx, drop_path, product_id="tool", kind="file", verdict="passed", decision="auto",
                platform=None, item_path=None, **extra):
    subject = {"kind": kind, "sha256": hx, "drop_path": drop_path, "item_path": item_path or drop_path}
    if platform:
        subject["platform"] = platform
    if kind == "ocp-archive":
        subject["set"] = [{"path": drop_path, "sha256": hx}]
    check = {"passed": ("passed", None), "rejected": ("failed", "MALWARE_FOUND"),
             "not-checkable": ("not-checkable", "NOT_CHECKABLE")}[verdict]
    rec = {"schema_version": 1, "subject": subject, "drop": drop, "record_path": None, "product_id": product_id,
           "catalog_commit": "a" * 40,
           "checks": [{"name": "hash", "result": check[0], "code": check[1], "detail": "d"}],
           "verdict": verdict, "code": check[1], "notes": [], "tools": [{"name": "clamscan", "version": "1.0"}],
           "tools_image": "reg/vet-tools@sha256:" + "b" * 64, "vetted_at": "2026-11-27T10:00:00Z",
           "pipeline": {"project": "supply-chain/vetting", "id": 70, "url": "https://git.lab/p/70", "job_id": 800,
                        "source": "web", "started_by": {"login": "bot", "id": 2}}}
    if decision:
        code = "ALL_PASSED" if decision == "auto" else "NEEDS_APPROVAL"
        rec["decision"] = {"result": decision, "reasons": [{"code": code, "detail": "why", "findings": []}],
                           "policy_commit": POLICY, "exceptions_sha256": None, "decided_at": "2026-11-27T10:05:00Z"}
    rec.update(extra)
    return rec


def manifest(n):
    """A single-platform image manifest, different for each n."""
    def d(tag):
        return "sha256:" + hashlib.sha256(("%s%d" % (tag, n)).encode()).hexdigest()
    doc = {"schemaVersion": 2, "mediaType": image_move.DOCKER_MANIFEST,
           "config": {"mediaType": "application/vnd.docker.container.image.v1+json", "size": 10 + n, "digest": d("c")},
           "layers": [{"mediaType": "application/vnd.docker.image.rootfs.diff.tar.gzip", "size": 100 + n, "digest": d("l")}]}
    return json.dumps(doc, sort_keys=True).encode()


class FakeWriter:
    """approved.Writer over dicts of path to bytes. Faults are set on the World."""

    def __init__(self, w):
        self.w = w

    def _store(self, repo):
        return self.w.repos[repo]

    def get(self, repo, path):
        try:
            return self._store(repo)[path]
        except KeyError:
            raise nx.NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path))

    def head(self, repo, path):
        return path in self._store(repo)

    def download(self, repo, path, dest):
        with open(dest, "wb") as f:
            f.write(self.get(repo, path))

    def size(self, repo, path):
        return len(self.get(repo, path))

    def sha256_of(self, repo, path):
        data = self._store(repo).get(path)
        return None if data is None else sha(data)

    def put(self, repo, path, src):
        w = self.w
        w.events.append(("PUT", repo, path))
        with open(src, "rb") as f:
            data = f.read()
        if (repo, path) in w.put_errors:
            raise nx.NexusError("PUT %s: Nexus answered 500 %s" % (path, w.error_text))
        store = self._store(repo)
        if (repo, path) in w.put_races:  # someone else's bytes won the path between our check and our PUT
            store[path] = w.put_races[(repo, path)]
            raise approved.Conflict("PUT %s: Nexus answered 409" % path)
        if path in store and repo.startswith("approved"):
            raise approved.Conflict("PUT %s: Nexus answered 409" % path)
        store[path] = w.put_corrupt.get((repo, path), data)
        if (repo, path) in w.put_resets:  # stored, but the answer was lost
            raise nx.NexusError("PUT %s: the request failed (ConnectionResetError)" % path)

    def _asset(self, repo, path, data):
        return {"id": "%s|%s" % (repo, path), "repository": repo, "path": path, "checksum": {"sha256": sha(data)}}

    def find_asset(self, repo, path):
        if self.w.search_lag or path not in self._store(repo):
            return None
        return self._asset(repo, path, self._store(repo)[path])

    def find_by_sha256(self, repo, hex64):
        if self.w.search_lag:
            return []
        return [self._asset(repo, p, d) for p, d in sorted(self._store(repo).items()) if sha(d) == hex64]

    def delete_asset(self, asset, expect_repo, expect_sha256):
        if asset["repository"] != expect_repo or asset["checksum"]["sha256"] != expect_sha256:
            raise nx.NexusError("refusing to delete asset %s" % asset["id"])
        self.w.events.append(("DELETE", expect_repo, asset["path"]))
        self._store(expect_repo).pop(asset["path"], None)


class FakeBranch(GitBranch):
    """A clone of a branch held in the World. The real read methods run on the files in the workdir."""

    def __init__(self, w, kind, workdir):
        super().__init__(workdir, "https://git.lab/%s.git" % kind, "u", "t", None, kind)
        self.w, self.kind = w, kind

    def clone(self, timeout=None):
        self.w.clones.append(self.kind)
        self.clone_files()

    def refresh(self, timeout=None):
        self.w.refreshes.append(self.kind)
        self.clone_files()

    def clone_files(self):
        for rel, text in self.w.remote[self.kind].items():
            path = Path(self.workdir) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")

    def head(self):
        return self.w.head_of(self.kind)


class FakeIndex(promo_git.IndexBranch):
    def __init__(self, w, workdir):
        super().__init__(workdir, "https://git.lab/promotions.git", "u", "t", None)
        self.w = w

    def clone(self, timeout=None):
        self.w.clones.append("index")
        for rel, text in self.w.remote["index"].items():
            path = Path(self.workdir) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")

    def head(self):
        return self.w.head_of("index")

    def commit_push(self, message):
        w = self.w
        if w.fail_push:
            raise GitError("git push failed (exit 1): remote said no")
        changed = False
        for sub in ("approved", "refused", "removed"):
            for f in sorted((Path(self.workdir) / sub).rglob("*.json")):
                rel, text = f.relative_to(self.workdir).as_posix(), f.read_text(encoding="utf-8")
                if w.remote["index"].get(rel) != text:
                    w.remote["index"][rel] = text
                    changed = True
        if not changed:
            raise GitError("git commit failed (exit 1): nothing to commit")
        w.events.append(("PUSH", message))


class TestServices(promote.Services):
    def __init__(self, w):
        self.w = w
        self.touched = []

    def config(self):
        if self.w.config_error:
            raise OSError("no promotion.json")
        return copy.deepcopy(self.w.config_doc)

    def job_user(self, api, token, cafile):
        self.w.job_calls.append((api, token, cafile))  # not in `touched`, so "nothing was read" tests still hold
        if self.w.job_error:
            raise OSError("GitLab did not answer")
        return copy.deepcopy(self.w.job_doc)

    def git(self, kind, workdir, env, cafile):
        self.touched.append(kind)
        b = FakeIndex(self.w, workdir) if kind == "index" else FakeBranch(self.w, kind, workdir)
        b.clone()
        return b

    def writer(self, env, cafile):
        self.touched.append("writer")
        return FakeWriter(self.w)

    def images(self, env, cafile, workdir):
        self.touched.append("images")
        return pm.Images(workdir, QHOST, AHOST, "promote", PW, None, run=self.w.skopeo, connect=self.w.blobs.connect)

    def now(self):
        return NOW

    def tool_runner(self):
        return self.w.oc_mirror

    def oc_release_file(self):
        return self.w.release_file

    def hook(self, step):
        self.w.events.append(("HOOK", step))
        if step in self.w.on_hook:
            self.w.on_hook[step]()
        if self.w.crash_at == step:
            raise Crash(step)


class World:
    def __init__(self, test):
        self.repos = {r: {} for r in ("quarantine-raw", "approved-raw", "quarantine-docker", "approved-docker")}
        self.remote = {"catalog": {"catalog/schema/vetting-record.schema.json": RECORD_SCHEMA,
                                   "catalog/schema/promotion-entry.schema.json": ENTRY_SCHEMA,
                                   "catalog/schema/ocp-set.schema.json": SET_SCHEMA},
                       "drops": {}, "vetting": {}, "index": {}}
        self.events, self.clones, self.refreshes, self.skopeo_calls = [], [], [], []
        self.crash_at = self.error_text = None
        self.on_hook = {}
        self.fail_push = self.search_lag = False
        self.put_errors, self.put_resets, self.put_races, self.put_corrupt = set(), set(), {}, {}
        self.skopeo_fail = set()
        self.skopeo_envs = []  # the env each skopeo call got (None: it inherited the job's)
        self.release_file = None  # the oc-mirror release file; the S1 tests never reach for it

        def no_oc_mirror(*args, **kwargs):
            raise AssertionError("oc-mirror ran in a test that did not set up a fake")
        self.oc_mirror = no_oc_mirror
        self.error_text = ""
        # promotion.json from vetting's main, and GitLab's answer to GET /job: who started the job
        self.config_doc = {"schema_version": 1, "api": "https://git.lab/api/v4", "approvers": ["approver", "other"]}
        self.config_error = self.job_error = False
        self.job_doc = {"id": 901, "user": {"id": 5, "username": "approver", "name": "An Approver"}}
        self.job_calls = []
        self.ghosts = {}
        self.blob_status = 200
        self.blobs = Server(lambda method, path, body: (self.blob_status, b""))
        self.blobs.__enter__()
        test.addCleanup(self.blobs.__exit__, None, None, None)
        self.tmp = tempfile.mkdtemp(prefix="promote-test-")
        test.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = os.path.join(self.tmp, "out")
        os.mkdir(self.out)
        self.services = TestServices(self)
        self.items = {}

    # ---- the fake registry
    def lookup(self, ref):
        data = self._lookup(ref)
        return self.ghosts.get(ref) if data is None else data  # a deleted manifest the registry still serves

    def _lookup(self, ref):
        host, _, rest = ref.partition("/")
        store = self.repos[{QHOST: "quarantine-docker", AHOST: "approved-docker"}[host]]
        if "@" in rest:
            name, _, digest = rest.partition("@")
            for p, data in store.items():
                if p.startswith("v2/%s/manifests/" % name) and sha(data) == digest.removeprefix("sha256:"):
                    return data
            return None
        name, _, tag = rest.partition(":")
        return store.get("v2/%s/manifests/%s" % (name, tag))

    def skopeo(self, argv, capture_output=False, timeout=None, env=None):
        import subprocess
        self.skopeo_calls.append(list(argv))
        self.skopeo_envs.append(env)
        verb = argv[1]
        if verb in self.skopeo_fail:
            return subprocess.CompletedProcess(argv, 1, b"", b"dial tcp: connection refused")
        if verb == "list-tags":
            name = argv[-1].removeprefix("docker://").partition("/")[2]
            tags = sorted(p.rsplit("/manifests/", 1)[1] for p in self.repos["approved-docker"]
                          if p.startswith("v2/%s/manifests/" % name) and "/" not in p.rsplit("/manifests/", 1)[1])
            if not tags:
                return subprocess.CompletedProcess(argv, 1, b"", b"name unknown: repository name not known to registry")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"Repository": name, "Tags": tags}).encode(), b"")
        if verb == "inspect":
            raw = self.lookup(argv[-1].removeprefix("docker://"))
            if raw is None:
                return subprocess.CompletedProcess(argv, 1, b"", b"manifest unknown: manifest unknown")
            return subprocess.CompletedProcess(argv, 0, raw, b"")
        src, dest = (a.removeprefix("docker://") for a in argv[-2:])
        raw = self.lookup(src)
        host, _, rest = dest.partition("/")
        name, _, tag = rest.partition(":")
        path = "v2/%s/manifests/%s" % (name, tag)
        store = self.repos["approved-docker"]
        if raw is None:
            return subprocess.CompletedProcess(argv, 1, b"", b"manifest unknown")
        if path in store:
            return subprocess.CompletedProcess(argv, 1, b"", b"denied: tag exists, overwrite refused")
        store[path] = raw
        self.events.append(("COPY", src, dest))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    # ---- git
    def head_of(self, kind):
        return hashlib.sha1(json.dumps(self.remote[kind], sort_keys=True).encode()).hexdigest()

    def set_ledger(self, drop, rec):
        self.remote["drops"]["drops/%s.json" % drop] = json.dumps(rec)

    def vetted(self, drop):
        self.remote["vetting"]["vetting/%s.json" % drop] = json.dumps({"drop": drop})

    def add_record(self, rec):
        rel = records.path_for(rec["drop"], rec["subject"])
        self.remote["vetting"][rel] = pm.canonical(rec).decode()
        return rel

    def put_record_json(self, rel, rec):
        self.remote["vetting"][rel] = pm.canonical(rec).decode()

    # ---- drops
    def add_drop(self, drop, content=None, acq=None, images=None, evidence=None):
        nexus, sums = tdm.build_drop(drop, content or {}, acq or {}, images, evidence)
        self.repos["quarantine-raw"].update(nexus.files)
        self.set_ledger(drop, {"status": "loaded", "sums_sha256": sums})
        return sums

    def add_file(self, drop, name="tool-1.0.tar.gz", data=b"tarball", vetted=True, **rec_kw):
        """A raw drop with one file and its record. Returns the file's hash."""
        hx, path = sha(data), "content/raw/tool/" + name
        self.add_drop(drop, {path: data}, {"raw/tool": {"ecosystem": "raw", "product_id": "tool",
                                                         "drop_path": "content/raw/tool"}})
        rec = make_record(drop, hx, path, **rec_kw)
        if vetted:
            self.add_record(rec)
            self.vetted(drop)
        self.items[(drop, hx)] = rec
        return hx

    def add_rpm(self, drop, data=b"rpm-bytes", key=b"-----KEY-----", name="tool-1.0.rpm", **rec_kw):
        hx, path = sha(data), "content/rpm/tool/" + name
        acq = {"rpm/tool": {"ecosystem": "rpm", "product_id": "tool", "drop_path": "content/rpm/tool"},
               "rpm/tool--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                     "product_id": "tool", "drop_path": "evidence/rpm/tool/gpg-key.asc"}}
        self.add_drop(drop, {path: data}, acq, evidence={"evidence/rpm/tool/gpg-key.asc": key})
        self.add_record(make_record(drop, hx, path, **rec_kw))
        self.vetted(drop)
        return hx, sha(key)

    def add_image(self, drop, pid="app", platforms=("linux/amd64",), decisions=None, **rec_kw):
        """An OCI drop. Returns [(hex, raw manifest, platform)]. `decisions` is one decision per platform."""
        folder = "content/oci/%s--0123456789abcdef" % pid
        out, plats = [], []
        for n, platform in enumerate(platforms, 1):
            raw = manifest(n + len(self.items))
            hx = sha(raw)
            self.repos["quarantine-docker"]["v2/%s/manifests/%s" % (pid, hx[:16])] = raw
            plats.append({"platform": platform, "digest": "sha256:" + hx, "tag": hx[:16]})
            out.append((hx, raw, platform))
            self.items[(drop, hx)] = None
        self.add_drop(drop, {}, {"oci/%s--0123456789abcdef" % pid: {"ecosystem": "oci", "product_id": pid, "drop_path": folder}},
                      images={folder: plats})
        pid = rec_kw.pop("product_id", pid)
        for i, (hx, raw, platform) in enumerate(out):
            kw = dict(rec_kw)
            if decisions:
                kw["decision"] = decisions[i]
            self.add_record(make_record(drop, hx, folder, product_id=pid, kind="image", platform=platform, **kw))
        self.vetted(drop)
        return out

    def load_only(self, drop, listing):
        """A drop that is loaded and not vetted yet, whose index.json lists these quarantine paths."""
        self.repos["quarantine-raw"]["drops/%s/index.json" % drop] = json.dumps({"drop": drop, "files": listing}).encode()
        self.set_ledger(drop, {"status": "loaded", "sums_sha256": "0" * 64})

    # ---- running
    def env(self, **extra):
        env = {"CI_PIPELINE_ID": "77", "CI_PIPELINE_URL": "https://git.lab/p/77", "CI_JOB_ID": "901",
               "CI_PROJECT_PATH": "supply-chain/vetting", "GITLAB_USER_LOGIN": "approver", "GITLAB_USER_ID": "5",
               "PROMOTIONS_URL": "https://git.lab/promotions.git", "PROMOTIONS_TOKEN": TOKEN_P,
               "BUNDLES_URL": "https://git.lab/bundles.git", "BUNDLES_TOKEN": TOKEN_B,
               "CATALOG_URL": "https://git.lab/catalog.git", "CI_JOB_TOKEN": TOKEN_J,
               "NEXUS_URL": "https://10.77.0.131", "NEXUS_DOCKER": QHOST, "NEXUS_DOCKER_APPROVED": AHOST,
               "PROMOTION_USER": "promote", "PROMOTION_PASSWORD": PW,
               "PROMOTE_OUT": self.out}
        env.update(extra)
        return env

    def run(self, mode, **extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = promote.run([mode], self.env(**extra), self.services)
        self.output = buf.getvalue()
        return rc, self.output

    def job(self, mode="auto"):
        """A Job set up as `run` does, for tests that call move_item directly."""
        env = self.env()
        job = promote.Job(mode, env, self.services, promote.Reporter(env), tempfile.mkdtemp(dir=self.tmp))
        job.setup()
        return job, job.context()

    # ---- looking
    def writes(self):
        return [e for e in self.events if e[0] in ("PUT", "DELETE", "PUSH", "COPY")]

    def entry(self, hx):
        text = self.remote["index"].get(promo_index.entry_path(hx))
        return json.loads(text) if text else None

    def approved_files(self):
        return sorted(self.repos["approved-raw"])

    def report(self):
        with open(os.path.join(self.out, "promote-report.json"), encoding="utf-8") as f:
            return json.load(f)

    def waiting(self):
        with open(os.path.join(self.out, "waiting.json"), encoding="utf-8") as f:
            return json.load(f)


def qpath(hx, name="tool-1.0.tar.gz"):
    return "sha256/%s/%s" % (hx, name)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def assertCodes(self, *codes):
        got = [line.split(" ", 1)[0] for line in self.w.output.splitlines()]
        for code in codes:
            self.assertIn(code, got, self.w.output)

    def assertNoCode(self, *codes):
        got = [line.split(" ", 1)[0] for line in self.w.output.splitlines()]
        for code in codes:
            self.assertNotIn(code, got, self.w.output)


class DecisionTests(unittest.TestCase):
    def test_decision_of(self):
        for result in ("auto", "approval", "blocked"):
            self.assertEqual(promote.decision_of({"decision": {"result": result}}), result)
        for rec in ({}, {"decision": None}, {"decision": {}}, {"decision": {"result": "maybe"}}, {"decision": "auto"}):
            self.assertIsNone(promote.decision_of(rec))

    def test_promotable_matrix(self):
        def rec(verdict, decision):
            return {"verdict": verdict, "decision": {"result": decision} if decision else None}
        table = {  # (verdict, decision): (auto mode, approve mode)
            ("passed", "auto"): (True, True), ("passed", "approval"): (False, True), ("passed", "blocked"): (False, False),
            ("not-checkable", "approval"): (False, True), ("not-checkable", "auto"): (False, False),
            ("not-checkable", "blocked"): (False, False), ("rejected", "auto"): (False, False),
            ("rejected", "approval"): (False, False), ("rejected", "blocked"): (False, False),
            ("passed", None): (False, False), ("rejected", None): (False, False)}
        for (verdict, decision), (auto, approve) in table.items():
            self.assertEqual(promote.promotable(rec(verdict, decision), "auto"), auto, (verdict, decision))
            self.assertEqual(promote.promotable(rec(verdict, decision), "approve"), approve, (verdict, decision))
        self.assertFalse(promote.promotable(rec("passed", "auto"), "refuse"))


class AutoFileTests(Base):
    def test_auto_moves_passed_file(self):
        w = self.w
        data = b"tarball"
        hx = w.add_file(RAW_A, data=data)
        rec = w.items[(RAW_A, hx)]
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        loc = promo_index.record_location(rec)
        # The order: copy, read back, record, index, then delete.
        self.assertEqual(w.events, [
            ("PUT", "approved-raw", qpath(hx)), ("HOOK", "copied"), ("HOOK", "read_back"),
            ("PUT", "approved-raw", loc), ("HOOK", "recorded"),
            ("PUSH", "promote %s file from %s (#142)" % (hx[:12], RAW_A)), ("HOOK", "indexed"),
            ("DELETE", "quarantine-raw", qpath(hx)), ("HOOK", "deleted")])
        self.assertEqual(w.repos["approved-raw"][qpath(hx)], data)
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertIn("drops/%s/SHA256SUMS" % RAW_A, w.repos["quarantine-raw"])  # the drop's map stays
        # The record, the entry and the approved path agree with the vetting record.
        stored = json.loads(w.repos["approved-raw"][loc])
        self.assertEqual({k: v for k, v in stored.items() if k != "approval"}, rec)
        self.assertEqual(stored["approval"]["approved_by"], {"policy": POLICY})
        self.assertEqual(stored["approval"]["environment"], "promote/auto")
        self.assertEqual(stored["approval"]["approved_at"], "2026-11-28T12:00:00Z")
        self.assertEqual(stored["approval"]["pipeline"], {"project": "supply-chain/vetting", "id": 77,
                                                         "url": "https://git.lab/p/77", "job_id": 901})
        self.assertEqual(list(RECORD_VALID.iter_errors(stored)), [])
        entry = w.entry(hx)
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertEqual(entry["approved"], {"repository": "approved-raw", "path": qpath(hx)})
        self.assertEqual(entry["record"], {"path": loc, "sha256": sha(w.repos["approved-raw"][loc])})
        self.assertEqual(entry["vetting"], {"drop": RAW_A, "record_path": records.path_for(RAW_A, rec["subject"]),
                                            "commit": w.head_of("vetting")})
        self.assertEqual((entry["sha256"], entry["kind"], entry["size_bytes"], entry["seen"]), (hx, "file", len(data), []))
        self.assertEqual(entry["approval"], stored["approval"])
        self.assertEqual(entry["promoted_at"], "2026-11-28T12:00:00Z")
        # The files the job leaves for the CI job.
        report = w.report()
        self.assertEqual((report["mode"], report["promoted"], report["faults"]), ("auto", True, 0))
        with open(os.path.join(w.out, "promote.env"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "PROMOTED_COMMIT=%s\n" % w.head_of("index"))
        self.assertEqual(w.waiting(), [])
        with open(os.path.join(w.out, "follow-up.yml"), encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        self.assertEqual(doc["propose-manifests-auto"]["variables"]["PROMOTED_COMMIT"], w.head_of("index"))

    def test_second_run_has_nothing_to_do(self):
        w = self.w
        w.add_file(RAW_A)
        self.assertEqual(w.run("auto")[0], 0)
        before = len(w.events)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.events[before:], [])
        self.assertFalse(w.report()["promoted"])

    def test_failed_never_moves(self):
        w = self.w
        for n, decision in enumerate(("auto", "approval", "blocked", None)):
            w.add_file("drop-20261127-%d-raw" % (10 + n), name="f%d.bin" % n, data=b"bad%d" % n,
                       verdict="rejected", decision=decision)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.waiting(), [])
        # Even if someone lists a rejected record as waiting, approving it is refused.
        listed = [{"record_path": rel, "record_sha256": sha(text.encode()), "sha256": rel.split("/")[3]}
                  for rel, text in w.remote["vetting"].items() if rel.startswith("records/")]
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump(listed, f)
        rc, out = w.run("approve")
        self.assertEqual(rc, 1, out)
        self.assertCodes("NOT_PROMOTABLE")
        self.assertEqual(w.writes(), [])

    def test_blocked_never_moves(self):
        w = self.w
        hx = w.add_file(RAW_A, decision="blocked")  # a passed verdict, blocked by policy
        hy = w.add_file(RAW_B, name="other.bin", data=b"other", decision=None)
        for mode in ("auto",):
            rc, out = w.run(mode)
            self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.waiting(), [])
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertIn(qpath(hy, "other.bin"), w.repos["quarantine-raw"])

    def test_not_checkable_needs_approval(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="not-checkable", decision="approval")
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertCodes("WAITING")
        item, = w.waiting()
        self.assertEqual((item["sha256"], item["kind"], item["product_id"], item["drop"]), (hx, "file", "tool", RAW_A))
        self.assertEqual(item["reasons"], [{"code": "NEEDS_APPROVAL", "detail": "why"}])
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        entry = w.entry(hx)
        self.assertEqual(entry["approval"]["approved_by"], {"login": "approver", "id": 5})
        self.assertEqual(entry["approval"]["environment"], "promote/approved")
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.run("auto")[0], 0)  # nothing waits any more
        self.assertEqual(w.waiting(), [])

    def test_passed_with_approval_decision_waits_for_a_person(self):
        w = self.w
        hx = w.add_file(RAW_A, decision="approval")
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.writes(), [])
        self.assertEqual([i["sha256"] for i in w.waiting()], [hx])
        self.assertEqual(w.run("approve")[0], 0)
        self.assertIn(qpath(hx), w.approved_files())
        self.assertEqual(w.entry(hx)["approval"]["approved_by"], {"login": "approver", "id": 5})

    def test_rpm_brings_its_gpg_key(self):
        w = self.w
        hx, key_hex = w.add_rpm(RAW_A)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.repos["approved-raw"][qpath(hx, "tool-1.0.rpm")], b"rpm-bytes")
        self.assertEqual(w.repos["approved-raw"]["sha256/%s/gpg-key.asc" % key_hex], b"-----KEY-----")
        entry = w.entry(hx)
        self.assertEqual(entry["gpg_key"], {"path": "sha256/%s/gpg-key.asc" % key_hex, "sha256": key_hex})
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertEqual(entry["approved"]["path"], qpath(hx, "tool-1.0.rpm"))
        # The evidence stays in quarantine. The RPM copy there is gone.
        self.assertIn("drops/%s/evidence/rpm/tool/gpg-key.asc" % RAW_A, w.repos["quarantine-raw"])
        self.assertNotIn(qpath(hx, "tool-1.0.rpm"), w.repos["quarantine-raw"])
        puts = [e[2] for e in w.events if e[0] == "PUT"]
        self.assertEqual(puts.index(qpath(hx, "tool-1.0.rpm")) + 1, puts.index("sha256/%s/gpg-key.asc" % key_hex))

    def test_gpg_key_with_other_bytes_is_hash_mismatch_and_writes_nothing(self):
        w = self.w
        hx, key_hex = w.add_rpm(RAW_A)
        w.repos["quarantine-raw"]["drops/%s/evidence/rpm/tool/gpg-key.asc" % RAW_A] = b"-----OTHER KEY-----"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("HASH_MISMATCH")
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.approved_files(), [])

    def test_rpm_without_key_evidence_is_not_promotable(self):
        w = self.w
        hx, _ = w.add_rpm(RAW_A)
        del w.repos["quarantine-raw"]["drops/%s/evidence/rpm/tool/gpg-key.asc" % RAW_A]
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertEqual(w.writes(), [])

    def test_wrong_hash_in_quarantine_is_hash_mismatch(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.repos["quarantine-raw"][qpath(hx)] = b"not the tarball"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.approved_files(), [])
        self.assertEqual(w.repos["quarantine-raw"][qpath(hx)], b"not the tarball")
        self.assertEqual(w.remote["index"], {})

    def test_quarantine_gone_and_not_approved_is_not_promotable(self):
        w = self.w
        hx = w.add_file(RAW_A)
        del w.repos["quarantine-raw"][qpath(hx)]
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("NOT_PROMOTABLE")
        self.assertEqual(w.writes(), [])

    def test_the_drops_map_changed_is_not_promotable(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.repos["quarantine-raw"]["drops/%s/SHA256SUMS" % RAW_A] = b"changed\n"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("NOT_PROMOTABLE")
        self.assertEqual(w.writes(), [])

    def test_approved_differs_stops_and_deletes_nothing(self):
        w = self.w
        hx1 = w.add_file(RAW_A, data=b"one", name="one.bin")
        hx2 = w.add_file(RAW_B, data=b"two", name="two.bin")
        first, second = sorted((hx1, hx2))
        names = {hx1: "one.bin", hx2: "two.bin"}
        w.repos["approved-raw"][qpath(first, names[first])] = b"someone else's bytes"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % first[:12], out)
        self.assertEqual(w.writes(), [])  # no delete, no push, and the next item is not tried
        self.assertIn(qpath(first, names[first]), w.repos["quarantine-raw"])
        self.assertIn(qpath(second, names[second]), w.repos["quarantine-raw"])
        self.assertEqual(w.remote["index"], {})

    def test_stored_record_that_is_not_a_record_stops_the_run(self):
        w = self.w
        hx = w.add_file(RAW_A)
        rec = w.items[(RAW_A, hx)]
        for junk in (b'{"not": "a record"}', b"not json", pm.canonical(rec)):  # the last has no approval
            w.repos["approved-raw"][promo_index.record_location(rec)] = junk
            rc, out = w.run("auto")
            self.assertEqual(rc, 1, out)
            self.assertCodes("APPROVED_DIFFERS")
            self.assertNotIn("DELETE", [e[0] for e in w.events])
            self.assertEqual(w.remote["index"], {})

    def store_changed(self, w, rec, **changes):
        """Put a stored approved record for `rec` in approved-raw, with these fields changed."""
        other = dict(rec, approval=promote.approval_block(w.env(), "auto", POLICY, NOW), **changes)
        w.repos["approved-raw"][promo_index.record_location(rec)] = pm.canonical(other)

    def test_stored_record_with_another_decision_or_checks_stops_that_item_and_the_rest_go_on(self):
        # Ruling Z: another decision (or other checks) in the stored record is an item fault, not a run fault.
        for what in ("decision", "checks"):
            with self.subTest(what):
                w = World(self)
                self.w = w
                h1 = w.add_file(RAW_A, data=b"one", name="one.bin")
                h2 = w.add_file(RAW_B, data=b"two", name="two.bin")
                bad, good = sorted((h1, h2))
                names = {h1: "one.bin", h2: "two.bin"}
                rec = w.items[(RAW_A if bad == h1 else RAW_B, bad)]
                if what == "decision":
                    self.store_changed(w, rec, decision=dict(rec["decision"], result="approval"))
                else:
                    self.store_changed(w, rec, checks=[dict(rec["checks"][0], detail="other detail")])
                rc, out = w.run("auto")
                self.assertEqual(rc, 1, out)
                self.assertIn("NOT_PROMOTABLE %s" % bad[:12], out)
                self.assertNoCode("APPROVED_DIFFERS")
                self.assertIn("PROMOTED %s" % good[:12], out)  # the other item went on
                self.assertIsNone(w.entry(bad))
                self.assertIn(qpath(bad, names[bad]), w.repos["quarantine-raw"])  # nothing of the bad item was deleted
                self.assertNotIn(qpath(good, names[good]), w.repos["quarantine-raw"])

    def revet(self, w, rel):
        """What a re-vet of the same bytes changes: pipeline, times, tool versions, notes and the policy commit."""
        rec = json.loads(w.remote["vetting"][rel])
        rec["pipeline"] = dict(rec["pipeline"], id=71, job_id=811, url="https://git.lab/p/71")
        rec["vetted_at"] = "2026-11-28T09:00:00Z"
        rec["tools"] = [{"name": "clamscan", "version": "1.1"}]
        rec["notes"] = ["vetted again"]
        rec["decision"] = dict(rec["decision"], decided_at="2026-11-28T09:05:00Z", policy_commit="f" * 40)
        w.put_record_json(rel, rec)

    def test_a_re_vet_after_a_crash_adopts_the_stored_record(self):
        # I1: store, re-vet with a new pipeline id, rerun. The first approval stays, and the run goes on.
        w = self.w
        hx = w.add_file(RAW_A)
        rec = w.items[(RAW_A, hx)]
        rel = records.path_for(RAW_A, rec["subject"])
        w.crash_at = "recorded"
        with self.assertRaises(Crash):
            w.run("auto")
        w.crash_at = None
        loc = promo_index.record_location(rec)
        before = w.repos["approved-raw"][loc]
        self.revet(w, rel)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("APPROVED_DIFFERS", "NOT_PROMOTABLE", "FAULT")
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)  # the crashed run had copied it
        self.assertEqual(w.repos["approved-raw"][loc], before)  # the stored record is not rewritten
        self.assertEqual(json.loads(before)["approval"]["pipeline"]["id"], 77)
        entry = w.entry(hx)
        self.assertEqual(entry["record"], {"path": loc, "sha256": sha(before)})
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])

    def test_a_re_vet_of_a_kept_item_does_not_stop_the_next_runs(self):
        # I1: KEEP leaves the quarantine copy. A re-vet then rewrites the record. Every later run must still finish,
        # and the item next to it must still promote.
        w = self.w
        hx = w.add_file(RAW_A)
        other = w.add_file(RAW_B, data=b"zzz-other", name="other.bin")
        w.load_only("drop-20261127-3-raw", {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by drop-20261127-3-raw" % hx[:12], out)
        self.revet(w, records.path_for(RAW_A, w.items[(RAW_A, hx)]["subject"]))
        for _ in range(2):
            rc, out = w.run("auto")
            self.assertEqual(rc, 0, out)
            self.assertNoCode("APPROVED_DIFFERS", "NOT_PROMOTABLE", "FAULT")
            self.assertIn("KEEP %s" % hx[:12], out)
        self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 2)
        self.assertIsNotNone(w.entry(other))

    def test_index_entry_for_another_copy_stops_the_run(self):
        w = self.w
        hx = w.add_file(RAW_A)
        self.assertEqual(w.run("auto")[0], 0)
        entry = w.entry(hx)
        entry["approved"]["path"] = qpath(hx, "renamed.bin")
        w.remote["index"][promo_index.entry_path(hx)] = json.dumps(entry)
        # A second drop with the same bytes: its copy is at the first name, the entry says another.
        w.add_file(RAW_B)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("APPROVED_DIFFERS")

    def test_already_approved_adds_seen_and_deletes_copy(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.add_file(RAW_B, vetted=False)  # the same file, loaded but not vetted yet
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by %s" % (hx[:12], RAW_B), out)
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.entry(hx)["seen"], [])
        # Drop B is vetted now. Its record arrives; the approved copy is already there.
        recB = make_record(RAW_B, hx, "content/raw/tool/tool-1.0.tar.gz")
        w.add_record(recB)
        w.vetted(RAW_B)
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertNotIn(("PUT", "approved-raw", qpath(hx)), w.events)  # the file is not written twice
        seen, = w.entry(hx)["seen"]
        self.assertEqual((seen["drop"], seen["record_path"]), (RAW_B, records.path_for(RAW_B, recB["subject"])))
        self.assertEqual(seen["record_sha256"], sha(w.remote["vetting"][seen["record_path"]].encode()))
        self.assertEqual(seen["at"], "2026-11-28T12:00:00Z")
        self.assertEqual(list(ENTRY_VALID.iter_errors(w.entry(hx))), [])
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])  # now nobody needs it
        self.assertIn(promo_index.record_location(recB), w.repos["approved-raw"])
        self.assertEqual(w.run("auto")[0], 0)  # and now both are finished

    def test_later_promotion_with_no_quarantine_copy_is_already_approved(self):
        # Must-do 6: a drop vetted but not promoted yet is not counted, so the first promotion deletes the
        # copy. The second drop's promotion then has no quarantine bytes and must not need them.
        w = self.w
        hx = w.add_file(RAW_A)
        w.add_file(RAW_B)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sum(1 for line in out.splitlines() if line.startswith("PROMOTED")), 1, out)
        self.assertEqual(sum(1 for line in out.splitlines() if line.startswith("ALREADY_APPROVED")), 1, out)
        self.assertEqual([e for e in w.events if e[0] == "PUT" and e[2] == qpath(hx)], [("PUT", "approved-raw", qpath(hx))])
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])
        entry = w.entry(hx)
        self.assertEqual(len(entry["seen"]), 1)
        self.assertEqual(entry["seen"][0]["drop"], RAW_B)
        self.assertEqual(w.run("auto")[0], 0)

    def test_same_bytes_under_another_name_are_already_approved(self):
        # Ruling O: a hash names one set of bytes. Drop B's renamed copy adopts A's approved copy.
        w = self.w
        data = b"same bytes"
        hx = w.add_file(RAW_A, data=data, name="tool-1.0.tar.gz")
        w.add_file(RAW_B, data=data, name="renamed.tar.gz")
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertEqual([p for p in w.approved_files() if p.startswith("sha256/")], [qpath(hx)])  # no second copy
        self.assertEqual([e[2] for e in w.events if e[0] == "PUT" and e[2].startswith("sha256/")], [qpath(hx)])
        entry = w.entry(hx)
        self.assertEqual(entry["approved"], {"repository": "approved-raw", "path": qpath(hx)})  # unchanged
        seen, = entry["seen"]
        self.assertEqual(seen["drop"], RAW_B)
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        recB = w.items[(RAW_B, hx)]
        self.assertIn(promo_index.record_location(recB), w.repos["approved-raw"])  # B's own record
        self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 2)
        self.assertNotIn(qpath(hx, "renamed.tar.gz"), w.repos["quarantine-raw"])
        self.assertNotIn(qpath(hx, "tool-1.0.tar.gz"), w.repos["quarantine-raw"])
        before = len(w.events)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.events[before:], [])  # quiet

    def test_renamed_duplicate_whose_approved_copy_is_gone_or_differs_stops_the_run(self):
        for damage in ("gone", "differs"):
            with self.subTest(damage=damage):
                w = World(self)
                data = b"same bytes"
                hx = w.add_file(RAW_A, data=data, name="tool-1.0.tar.gz")
                self.assertEqual(w.run("auto")[0], 0)
                w.add_file(RAW_B, data=data, name="renamed.tar.gz")
                if damage == "gone":
                    del w.repos["approved-raw"][qpath(hx)]
                else:
                    w.repos["approved-raw"][qpath(hx)] = b"someone else's bytes"
                del w.events[:]
                rc, out = w.run("auto")
                self.assertEqual(rc, 1, out)
                self.assertIn("APPROVED_DIFFERS %s" % hx[:12], out)
                self.assertEqual(w.writes(), [])
                self.assertIn(qpath(hx, "renamed.tar.gz"), w.repos["quarantine-raw"])

    def test_renamed_rpm_with_the_same_key_is_adopted_and_another_key_is_an_item_fault(self):
        w = self.w
        hx, key1 = w.add_rpm(RAW_A, key=b"-----KEY ONE-----")
        _, key_same = w.add_rpm(RAW_B, key=b"-----KEY ONE-----", name="renamed.rpm")
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertEqual([p for p in w.approved_files() if p.startswith("sha256/")],
                         sorted([qpath(hx, "tool-1.0.rpm"), "sha256/%s/gpg-key.asc" % key1]))
        self.assertEqual(w.entry(hx)["gpg_key"]["sha256"], key1)
        self.assertNotIn(qpath(hx, "renamed.rpm"), w.repos["quarantine-raw"])
        # A third drop carries the same RPM bytes with another key. The first approval did not cover that key.
        w2 = World(self)
        hx, key1 = w2.add_rpm(RAW_A, key=b"-----KEY ONE-----")
        self.assertEqual(w2.run("auto")[0], 0)
        _, key2 = w2.add_rpm(RAW_B, key=b"-----KEY TWO-----", name="renamed.rpm")
        del w2.events[:]
        rc, out = w2.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOT_PROMOTABLE %s" % hx[:12], out)
        self.assertEqual(w2.writes(), [])  # no record, no entry change, no delete
        self.assertIn(qpath(hx, "renamed.rpm"), w2.repos["quarantine-raw"])
        self.assertNotIn("sha256/%s/gpg-key.asc" % key2, w2.repos["approved-raw"])
        self.assertEqual(w2.entry(hx)["seen"], [])

    def test_the_key_hash_is_checked_even_when_the_loader_passes(self):
        # Must-do 9, on its own: the loader is faked to hand over other bytes, so only the check in _load_key can catch it.
        from unittest import mock
        w = self.w
        hx, key_hex = w.add_rpm(RAW_A)
        with mock.patch.object(pm.evidence, "load", lambda writer, dm, found: {"gpg-key": b"-----OTHER KEY-----"}):
            rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.approved_files(), [])

    def test_the_fresh_read_fetches_into_its_own_clones(self):
        w = self.w
        w.add_file(RAW_A, data=b"one", name="one.bin")
        w.add_file(RAW_B, data=b"two", name="two.bin")
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([e for e in w.events if e[0] == "DELETE"]), 2)
        self.assertEqual((w.clones.count("drops"), w.clones.count("vetting")), (2, 2))  # the run's and the fresh pair
        self.assertEqual((w.refreshes.count("drops"), w.refreshes.count("vetting")), (1, 1))  # the second delete

    def test_keep_logs_and_keeps(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.load_only(RAW_B, {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by %s" % (hx[:12], RAW_B), out)
        self.assertNotIn("DELETE", [e[0] for e in w.events])
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.entry(hx)["approved"]["path"], qpath(hx))  # it is promoted all the same
        self.assertIn("PROMOTED %s" % hx[:12], out)

    def test_a_drop_loaded_during_the_run_is_seen_before_the_delete(self):
        # Must-do 5: the ledger is read again just before each delete.
        w = self.w
        hx = w.add_file(RAW_A)
        w.on_hook["indexed"] = lambda: w.load_only(RAW_B, {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by %s" % (hx[:12], RAW_B), out)
        self.assertNotIn("DELETE", [e[0] for e in w.events])

    def test_a_drop_vetted_during_the_run_does_not_block_the_delete(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.load_only(RAW_B, {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        w.on_hook["indexed"] = lambda: w.vetted(RAW_B)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])

    def test_a_loaded_drop_without_an_index_is_a_fault_and_nothing_is_deleted(self):
        # Must-do 4: a 404 on another drop's index.json is a fault, never "nobody needs it".
        w = self.w
        hx = w.add_file(RAW_A)
        w.set_ledger(RAW_B, {"status": "loaded", "sums_sha256": "0" * 64})  # loaded, and no index.json in quarantine
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertNotIn("DELETE", [e[0] for e in w.events])
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.run("auto")[0], 1)  # the next run tries again, and has the same answer
        w.repos["quarantine-raw"]["drops/%s/index.json" % RAW_B] = json.dumps({"drop": RAW_B, "files": {}}).encode()
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])

    def test_an_index_that_is_not_an_object_is_a_fault(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.set_ledger(RAW_B, {"status": "loaded", "sums_sha256": "0" * 64})
        w.repos["quarantine-raw"]["drops/%s/index.json" % RAW_B] = b"[1, 2]"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertNotIn("DELETE", [e[0] for e in w.events])

    def test_search_lag_never_decides(self):
        # Must-do 2: decisions are by GET and HEAD. A search that lags keeps the copy until the next run.
        w = self.w
        hx = w.add_file(RAW_A)
        w.search_lag = True
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertEqual(w.repos["approved-raw"][qpath(hx)], b"tarball")
        self.assertIsNotNone(w.entry(hx))
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])  # kept: not deleted on a search that shows nothing
        self.assertNotIn("DELETE", [e[0] for e in w.events])
        w.search_lag = False
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(len([e for e in w.events if e[0] == "PUT" and e[2] == qpath(hx)]), 1)

    # ---- PUT errors (must-do 1)
    def test_put_reset_after_the_file_is_stored_still_promotes(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.put_resets.add(("approved-raw", qpath(hx)))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        self.assertEqual(w.repos["approved-raw"][qpath(hx)], b"tarball")
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])

    def test_put_error_with_nothing_stored_is_a_fault_and_nothing_goes_on(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.put_errors.add(("approved-raw", qpath(hx)))
        w.error_text = PW  # the message must not carry this out
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertEqual([e for e in w.events if e[0] in ("DELETE", "PUSH")], [])
        self.assertEqual(w.approved_files(), [])
        self.assertNotIn(PW, out)

    def test_put_lost_to_other_bytes_is_approved_differs(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.put_races[("approved-raw", qpath(hx))] = b"another writer's bytes"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % hx[:12], out)  # the line names its item
        self.assertEqual([e for e in w.events if e[0] in ("DELETE", "PUSH")], [])

    def test_readback_that_differs_is_readback_mismatch(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.put_corrupt[("approved-raw", qpath(hx))] = b"corrupted on the way"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("READBACK_MISMATCH %s" % hx[:12], out)
        self.assertEqual([e for e in w.events if e[0] in ("DELETE", "PUSH")], [])
        self.assertEqual([e for e in w.events if e[0] == "PUT"], [("PUT", "approved-raw", qpath(hx))])

    def test_index_push_failure_stops_the_run_and_keeps_quarantine(self):
        w = self.w
        hx1 = w.add_file(RAW_A, data=b"one", name="one.bin")
        w.add_file(RAW_B, data=b"two", name="two.bin")
        w.fail_push = True
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertNotIn("DELETE", [e[0] for e in w.events])
        self.assertEqual(len([e for e in w.events if e[0] == "PUT" and e[1] == "approved-raw" and "records/" not in e[2]]), 1)
        self.assertFalse(w.report()["promoted"])
        w.fail_push = False
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(w.repos["approved-raw"].keys() & {qpath(hx1, "one.bin")}), [qpath(hx1, "one.bin")])

    def test_a_record_at_the_wrong_path_is_record_invalid_and_the_rest_go_on(self):
        w = self.w
        w.add_file(RAW_A, data=b"one", name="one.bin")
        hy = w.add_file(RAW_B, data=b"two", name="two.bin")
        bad = make_record("drop-20261127-9-raw", "d" * 64, "content/raw/x/x.bin")
        w.put_record_json("records/sha256/dd/%s/drop-20261127-9-raw/0000000000000000.json" % ("d" * 64), bad)
        w.remote["vetting"]["records/sha256/ee/%s/drop-20261127-9-raw/1111111111111111.json" % ("e" * 64)] = "{nope"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertEqual(out.count("RECORD_INVALID"), 2)
        self.assertIn("PROMOTED", out)
        self.assertNotIn(qpath(hy, "two.bin"), w.repos["quarantine-raw"])

    def test_rerun_after_crash_at_each_step(self):
        steps = {"file": ("copied", "read_back", "recorded", "indexed", "deleted"),
                 "rpm": ("copied", "read_back", "key_copied", "recorded", "indexed", "deleted"),
                 "image": ("copied", "read_back", "recorded", "indexed", "deleted")}
        for kind, names in steps.items():
            for step in names:
                with self.subTest(kind=kind, step=step):
                    w = World(self)
                    if kind == "file":
                        hx = w.add_file(RAW_A)
                        approved_paths, quarantine = [qpath(hx)], ("quarantine-raw", qpath(hx))
                    elif kind == "rpm":
                        hx, key_hex = w.add_rpm(RAW_A)
                        approved_paths = [qpath(hx, "tool-1.0.rpm"), "sha256/%s/gpg-key.asc" % key_hex]
                        quarantine = ("quarantine-raw", qpath(hx, "tool-1.0.rpm"))
                    else:
                        (hx, raw, _), = w.add_image(RAW_A.replace("raw", "oci"))
                        approved_paths = []
                        quarantine = ("quarantine-docker", "v2/app/manifests/%s" % hx[:16])
                    w.crash_at = step
                    with self.assertRaises(Crash):
                        w.run("auto")
                    w.crash_at = None
                    rc, out = w.run("auto")
                    self.assertEqual(rc, 0, out)
                    if kind == "image":
                        self.assertEqual(list(w.repos["approved-docker"]), ["v2/app/manifests/%s" % hx[:16]])
                        self.assertEqual(w.repos["approved-docker"]["v2/app/manifests/%s" % hx[:16]], raw)
                    self.assertEqual([p for p in w.approved_files() if p.startswith("sha256/")], sorted(approved_paths))
                    self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 1)
                    self.assertEqual(list(w.remote["index"]), [promo_index.entry_path(hx)])
                    self.assertNotIn(quarantine[1], w.repos[quarantine[0]])
                    entry = w.entry(hx)
                    self.assertEqual(entry["seen"], [])
                    self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
                    stored_rec = json.loads(next(t for r, t in w.remote["vetting"].items() if r.startswith("records/")))
                    loc = promo_index.record_location(stored_rec)
                    self.assertEqual(entry["record"]["path"], loc)
                    # And a third run has nothing left to do.
                    before = len(w.events)
                    self.assertEqual(w.run("auto")[0], 0)
                    self.assertEqual(w.writes()[len([e for e in w.events[:before] if e[0] in ("PUT", "DELETE", "PUSH", "COPY")]):], [])


OCP_DROP = "drop-20261127-30-ocp"


def add_ocp_records(w, drop=OCP_DROP, pid="ocp-mirror", n=2, decision="approval", verdict="passed", **rec_kw):
    """An OpenShift drop with `n` archives and one vetting record each. Only records: the set mover has its own tests."""
    folder = "content/ocp/%s" % pid
    content = {"%s/mirror_%06d.tar" % (folder, i + 1): b"archive %s %d" % (pid.encode(), i) for i in range(n)}
    w.add_drop(drop, content, {"ocp/%s" % pid: {"ecosystem": "ocp", "product_id": pid, "drop_path": folder}})
    listed = [{"path": path, "sha256": sha(data)} for path, data in sorted(content.items())]
    out = []
    for path, data in sorted(content.items()):
        rec = make_record(drop, sha(data), path, product_id=pid, kind="ocp-archive", item_path=folder,
                          decision=decision, verdict=verdict, **rec_kw)
        rec["subject"]["set"] = listed
        w.add_record(rec)
        out.append(rec)
    w.vetted(drop)
    return out


class OcpRoutingTests(Base):
    """How promote.py hands an OpenShift set to ocp_promote (P1-F5-S2). The set mover's own tests are in test_ocp_promote."""

    def test_run_auto_does_not_move_ocp(self):
        w = self.w
        recs = add_ocp_records(w)
        with mock.patch.object(ocp_promote, "promote_set", side_effect=AssertionError("an auto run moved a set")):
            rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SKIP", out)
        self.assertEqual(w.writes(), [])
        self.assertCodes("WAITING")
        self.assertEqual(sorted(i["sha256"] for i in w.waiting()), sorted(r["subject"]["sha256"] for r in recs))

    def test_auto_ocp_record_is_not_promotable(self):
        w = self.w
        recs = add_ocp_records(w, decision="auto")
        with mock.patch.object(ocp_promote, "promote_set", side_effect=AssertionError("an auto run moved a set")):
            rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertEqual(out.count("NOT_PROMOTABLE"), len(recs), out)
        self.assertEqual(w.writes(), [])
        job, ctx = w.job()
        self.assertEqual(promote.move_item(ctx, recs[0]), "NOT_PROMOTABLE")

    def test_ocp_is_routed_to_promote_set(self):
        w = self.w
        add_ocp_records(w, n=3)
        add_ocp_records(w, drop="drop-20261127-31-ocp", pid="ocp-other", n=2)
        self.assertEqual(w.run("auto")[0], 0, w.output)
        calls = []

        def fake(ctx, recs, mode):
            calls.append((sorted(r["subject"]["drop_path"] for r in recs), mode))
            return "PROMOTED"
        with mock.patch.object(ocp_promote, "promote_set", side_effect=fake):
            rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(calls), 2)  # once per set, not once per archive
        self.assertEqual(sorted(len(c[0]) for c in calls), [2, 3])
        self.assertEqual({c[1] for c in calls}, {"approve"})

    def test_waiting_lists_every_archive(self):
        w = self.w
        recs = add_ocp_records(w, n=3)
        self.assertEqual(w.run("auto")[0], 0, w.output)
        waiting = w.waiting()
        self.assertEqual(len(waiting), 3)
        for item in waiting:
            self.assertEqual(item["kind"], "ocp-archive")
            self.assertEqual(set(item) >= {"record_path", "record_sha256", "sha256"}, True)
            self.assertEqual(item["record_sha256"], sha(w.remote["vetting"][item["record_path"]].encode()))
        self.assertEqual(sorted(i["sha256"] for i in waiting), sorted(r["subject"]["sha256"] for r in recs))

    def test_one_entry_set_stays_waiting(self):
        w = self.w
        add_ocp_records(w, n=2)
        self.assertEqual(w.run("auto")[0], 0, w.output)
        one = w.waiting()[:1]
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump(one, f)
        with mock.patch.object(ocp_promote, "promote_set", side_effect=AssertionError("a part of a set moved")):
            rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertIn("WAITING", out)
        self.assertIn("not every record", out)
        self.assertEqual(w.writes(), [])

    def test_s1_ctx_without_ocp_validators(self):
        w = self.w
        hx = w.add_file(RAW_A)
        rec = w.items[(RAW_A, hx)]
        job, big = w.job()
        ctx = pm.Ctx(mode="auto", writer=big.writer, images=big.images, index=big.index, validate_record=big.validate_record,
                     validate_entry=big.validate_entry, approval=big.approval, run_block=big.run_block,
                     vet_commit=big.vet_commit, ledger=big.ledger, fresh=big.fresh, read_index=big.read_index,
                     say=lambda *a: None, now=big.now, workdir=big.workdir)
        self.assertEqual((ctx.validate_set, ctx.catalog_dir, ctx.oc_release_file, ctx.run), (None, None, None, None))
        self.assertEqual(pm.move_record(ctx, rec), "PROMOTED")
        self.assertIn(qpath(hx), w.repos["approved-raw"])


class AutoImageTests(Base):
    DROP = "drop-20261127-5-oci"

    def test_auto_moves_passed_image(self):
        w = self.w
        (hx, raw, platform), = w.add_image(self.DROP)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        tag = hx[:16]
        self.assertEqual(w.repos["approved-docker"]["v2/app/manifests/%s" % tag], raw)
        copies = [c for c in w.skopeo_calls if c[1] == "copy"]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0][-2:], ["docker://%s/app@sha256:%s" % (QHOST, hx), "docker://%s/app:%s" % (AHOST, tag)])
        self.assertIn("--preserve-digests", copies[0])
        entry = w.entry(hx)
        self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertEqual(entry["approved"], {"repository": "approved-docker", "ref": "app", "tag": tag})
        self.assertEqual((entry["kind"], entry["platform"], entry["product_id"]), ("image", platform, "app"))
        self.assertEqual(entry["size_bytes"], promo_index.image_size(raw))
        rec = make_record(self.DROP, hx, "content/oci/app--0123456789abcdef", product_id="app", kind="image", platform=platform)
        self.assertEqual(entry["record"]["path"], promo_index.record_location(rec))
        self.assertIn(entry["record"]["path"], w.repos["approved-raw"])
        self.assertEqual(entry["record"]["sha256"], sha(w.repos["approved-raw"][entry["record"]["path"]]))
        self.assertEqual(entry["approval"]["approved_by"], {"policy": POLICY})
        self.assertEqual(w.repos["quarantine-docker"], {})
        self.assertNotIn(PW, " ".join(" ".join(c) for c in w.skopeo_calls))
        # The order: the copy comes before the record, the record before the entry, the entry before the delete.
        kinds = [e[0] for e in w.events if e[0] != "HOOK"]
        self.assertEqual(kinds, ["COPY", "PUT", "PUSH", "DELETE"])

    def test_each_platform_is_copied_on_its_own(self):
        w = self.w
        got = w.add_image(self.DROP, platforms=("linux/amd64", "linux/arm64"))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([c for c in w.skopeo_calls if c[1] == "copy"]), 2)
        for hx, raw, platform in got:
            entry = w.entry(hx)
            self.assertEqual((entry["platform"], entry["approved"]["tag"]), (platform, hx[:16]))
        self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 2)
        self.assertEqual(w.repos["quarantine-docker"], {})

    def test_an_image_moves_all_or_none(self):
        w = self.w
        got = w.add_image(self.DROP, platforms=("linux/amd64", "linux/arm64"), decisions=("auto", "approval"))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(sorted(i["sha256"] for i in w.waiting()), sorted(hx for hx, _, _ in got))  # both wait
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([c for c in w.skopeo_calls if c[1] == "copy"]), 2)
        for hx, _, _ in got:
            self.assertIsNotNone(w.entry(hx))
        self.assertEqual(w.entry(got[0][0])["approval"]["approved_by"], {"login": "approver", "id": 5})

    def test_a_blocked_platform_holds_back_the_whole_image(self):
        w = self.w
        w.add_image(self.DROP, platforms=("linux/amd64", "linux/arm64"), decisions=("auto", "blocked"))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.waiting(), [])

    def test_wrong_manifest_in_quarantine_is_not_found_by_digest(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        w.repos["quarantine-docker"]["v2/app/manifests/%s" % hx[:16]] = manifest(99)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("NOT_PROMOTABLE")  # a registry cannot serve other bytes for a digest
        self.assertEqual(w.writes(), [])

    def test_manifest_bytes_that_miss_the_digest_are_hash_mismatch(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        real = w.lookup
        w.lookup = lambda ref: manifest(99) if ref.startswith(QHOST) else real(ref)  # a broken registry
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.repos["approved-docker"], {})

    def test_approved_tag_held_by_another_digest_is_approved_differs(self):
        # Must-do 3: `present` looks at the digest only, so the tag is checked too.
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        w.repos["approved-docker"]["v2/app/manifests/%s" % hx[:16]] = manifest(98)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertIn("v2/app/manifests/%s" % hx[:16], w.repos["quarantine-docker"])

    def test_image_already_approved_needs_no_quarantine_copy(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        self.assertEqual(w.run("auto")[0], 0)
        # A second drop carries the same image. The quarantine copy is gone, as it is after the first move.
        drop2 = "drop-20261127-6-oci"
        folder = "content/oci/app--0123456789abcdef"
        w.add_drop(drop2, {}, {"oci/app--0123456789abcdef": {"ecosystem": "oci", "product_id": "app", "drop_path": folder}},
                   images={folder: [{"platform": "linux/amd64", "digest": "sha256:" + hx, "tag": hx[:16]}]})
        w.add_record(make_record(drop2, hx, folder, product_id="app", kind="image", platform="linux/amd64"))
        w.vetted(drop2)
        copies_before = len([c for c in w.skopeo_calls if c[1] == "copy"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertEqual(len([c for c in w.skopeo_calls if c[1] == "copy"]), copies_before)
        self.assertEqual(w.entry(hx)["seen"][0]["drop"], drop2)

    def test_same_manifest_under_another_repo_name_is_already_approved(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        self.assertEqual(w.run("auto")[0], 0)
        drop2, folder = "drop-20261127-6-oci", "content/oci/app2--0123456789abcdef"
        w.repos["quarantine-docker"]["v2/app2/manifests/%s" % hx[:16]] = raw
        w.add_drop(drop2, {}, {"oci/app2--0123456789abcdef": {"ecosystem": "oci", "product_id": "app2", "drop_path": folder}},
                   images={folder: [{"platform": "linux/amd64", "digest": "sha256:" + hx, "tag": hx[:16]}]})
        w.add_record(make_record(drop2, hx, folder, product_id="app2", kind="image", platform="linux/amd64"))
        w.vetted(drop2)
        copies = len([c for c in w.skopeo_calls if c[1] == "copy"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertEqual(len([c for c in w.skopeo_calls if c[1] == "copy"]), copies)  # no second copy
        self.assertEqual(list(w.repos["approved-docker"]), ["v2/app/manifests/%s" % hx[:16]])
        entry = w.entry(hx)
        self.assertEqual(entry["approved"], {"repository": "approved-docker", "ref": "app", "tag": hx[:16]})
        self.assertEqual(entry["seen"][0]["drop"], drop2)
        self.assertEqual(w.repos["quarantine-docker"], {})  # B's copy is deleted
        before = len(w.events)
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.events[before:], [])
        # And an approved image that is gone stops the run.
        del w.repos["approved-docker"]["v2/app/manifests/%s" % hx[:16]]
        drop3, folder3 = "drop-20261127-7-oci", "content/oci/app3--0123456789abcdef"
        w.repos["quarantine-docker"]["v2/app3/manifests/%s" % hx[:16]] = raw
        w.add_drop(drop3, {}, {"oci/app3--0123456789abcdef": {"ecosystem": "oci", "product_id": "app3", "drop_path": folder3}},
                   images={folder3: [{"platform": "linux/amd64", "digest": "sha256:" + hx, "tag": hx[:16]}]})
        w.add_record(make_record(drop3, hx, folder3, product_id="app3", kind="image", platform="linux/amd64"))
        w.vetted(drop3)
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])

    def test_an_adopted_image_gets_the_blob_check_too(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        self.assertEqual(w.run("auto")[0], 0)
        drop2, folder = "drop-20261127-6-oci", "content/oci/app2--0123456789abcdef"
        w.repos["quarantine-docker"]["v2/app2/manifests/%s" % hx[:16]] = raw
        w.add_drop(drop2, {}, {"oci/app2--0123456789abcdef": {"ecosystem": "oci", "product_id": "app2", "drop_path": folder}},
                   images={folder: [{"platform": "linux/amd64", "digest": "sha256:" + hx, "tag": hx[:16]}]})
        w.add_record(make_record(drop2, hx, folder, product_id="app2", kind="image", platform="linux/amd64"))
        w.vetted(drop2)
        w.blob_status = 404  # the approved image's blobs are not there
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("READBACK_MISMATCH %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertIn("v2/app2/manifests/%s" % hx[:16], w.repos["quarantine-docker"])
        w.blob_status = 200
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.repos["quarantine-docker"], {})

    def test_an_invalid_platform_record_holds_back_the_whole_image(self):
        for how in ("fails the schema", "cannot be read"):
            with self.subTest(how=how):
                w = World(self)
                drop, folder = "drop-20261127-5-oci", "content/oci/app--0123456789abcdef"
                got = w.add_image(drop, platforms=("linux/amd64", "linux/arm64"))
                rel = records.path_for(drop, {"kind": "image", "sha256": got[1][0], "drop_path": folder, "platform": "linux/arm64",
                                              "item_path": folder})
                self.assertIn(rel, w.remote["vetting"])
                if how == "fails the schema":
                    rec = json.loads(w.remote["vetting"][rel])
                    del rec["catalog_commit"]
                    w.put_record_json(rel, rec)
                else:
                    w.remote["vetting"][rel] = "{nope"
                rc, out = w.run("auto")
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("RECORD_INVALID"), 1, out)
                self.assertIn("NOT_PROMOTABLE %s" % got[0][0][:12], out)  # the good platform is held back
                self.assertEqual(w.writes(), [])
                self.assertEqual(w.skopeo_calls and [c for c in w.skopeo_calls if c[1] == "copy"], [])
                self.assertEqual(w.remote["index"], {})

    def test_an_image_whose_name_is_not_a_catalog_id_is_record_invalid_before_any_registry_call(self):
        # Must-do 8.
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        for pid in (None, "Bad_Name", "a", "x" * 70, "has space", "a@b"):
            rec = make_record(self.DROP, hx, "content/oci/app--0123456789abcdef", product_id=pid, kind="image",
                              platform="linux/amd64")
            job, ctx = w.job()
            said = []
            ctx.say = lambda *a: said.append(a)
            self.assertEqual(promote.move_item(ctx, rec), "RECORD_INVALID", pid)
            self.assertEqual(said[0][0], "RECORD_INVALID")
        self.assertEqual(w.skopeo_calls, [])
        self.assertEqual(w.writes(), [])

    def test_a_run_with_an_image_that_has_no_product_id_is_a_fault(self):
        w = self.w
        w.add_image(self.DROP, product_id=None)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("RECORD_INVALID")
        self.assertEqual(w.skopeo_calls, [])

    def test_a_skopeo_failure_is_a_fault_and_nothing_is_recorded(self):
        w = self.w
        w.add_image(self.DROP)
        w.skopeo_fail.add("copy")
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertEqual([e for e in w.events if e[0] in ("PUT", "PUSH", "DELETE")], [])
        w.skopeo_fail.clear()
        self.assertEqual(w.run("auto")[0], 0)

    def test_an_empty_search_with_a_verified_approved_copy_is_a_clean_promotion(self):
        # Ruling AA (I2): the search lists nothing, so the copy is gone as far as Nexus can say. The registry may
        # still serve the digest until the 02:25 cleanup. That is no fault, and the line says why.
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        w.search_lag = True
        w.ghosts["%s/app@sha256:%s" % (QHOST, hx)] = raw
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("FAULT")
        self.assertIn("PROMOTED %s" % hx[:12], out)
        self.assertIn("until its 02:25 UTC cleanup", out)
        self.assertIsNotNone(w.entry(hx))
        self.assertEqual(w.report()["faults"], 0)

    def test_a_plain_delete_has_no_cleanup_note(self):
        w = self.w
        (hx, _, _), = w.add_image(self.DROP)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("02:25", out)
        self.assertEqual(w.repos["quarantine-docker"], {})

    def test_two_drops_with_one_image_leave_no_red_job_when_the_registry_serves_the_deleted_digest(self):
        # I2: drops A and B carry the same image, both vetted, so A's move deletes it. B's item is
        # ALREADY_APPROVED, its search is empty, and the registry still answers for the digest.
        w = self.w
        (hx, raw, platform), = w.add_image(self.DROP)
        drop_b = "drop-20261127-6-oci"
        folder = "content/oci/app--0123456789abcdef"
        w.add_drop(drop_b, {}, {"oci/app--0123456789abcdef": {"ecosystem": "oci", "product_id": "app", "drop_path": folder}},
                   images={folder: [{"platform": platform, "digest": "sha256:" + hx, "tag": hx[:16]}]})
        w.add_record(make_record(drop_b, hx, folder, product_id="app", kind="image", platform=platform))
        w.vetted(drop_b)
        w.ghosts["%s/app@sha256:%s" % (QHOST, hx)] = raw
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("FAULT")
        self.assertIn("PROMOTED %s" % hx[:12], out)
        self.assertIn("ALREADY_APPROVED %s" % hx[:12], out)
        self.assertIn("until its 02:25 UTC cleanup", out)
        self.assertEqual(w.repos["quarantine-docker"], {})

    def test_search_lag_right_after_a_copy_is_no_fault_and_the_next_run_deletes(self):
        w = self.w
        (hx, raw, _), = w.add_image(self.DROP)
        w.search_lag = True
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("v2/app/manifests/%s" % hx[:16], w.repos["quarantine-docker"])  # still there: the search saw nothing
        self.assertIsNotNone(w.entry(hx))
        w.search_lag = False
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.repos["quarantine-docker"], {})


class ApproveRefuseTests(Base):
    def waiting_world(self, n=1):
        hexes = [self.w.add_file("drop-20261127-%d-raw" % (20 + i), name="f%d.bin" % i, data=b"data%d" % i,
                                 decision="approval") for i in range(n)]
        self.assertEqual(self.w.run("auto")[0], 0, self.w.output)
        self.assertEqual(len(self.w.waiting()), n)
        return hexes

    def api_says(self, login, uid):
        self.w.job_doc = {"id": 901, "user": {"id": uid, "username": login}}

    def test_approve_refuses_non_approver(self):
        w = self.w
        self.waiting_world()
        w.services.touched.clear()
        del w.events[:]
        for mode in ("approve", "refuse"):
            self.api_says("mallory", 9)
            rc, out = w.run(mode, GITLAB_USER_LOGIN="mallory", GITLAB_USER_ID="9")
            self.assertEqual(rc, 1, out)
            self.assertTrue(out.startswith("NOT_AN_APPROVER"), out)
            self.assertEqual(w.services.touched, [])  # nothing was read: not git, not Nexus
            self.assertEqual(w.events, [])
        # A login that only contains an approver's name is not that approver.
        self.api_says("approve", 9)
        rc, out = w.run("approve", GITLAB_USER_LOGIN="approve", GITLAB_USER_ID="9")
        self.assertTrue(out.startswith("NOT_AN_APPROVER"), out)

    def approved_record(self):
        w = self.w
        return json.loads(w.repos["approved-raw"][next(p for p in w.repos["approved-raw"] if p.startswith("records/"))])

    def test_the_api_user_is_the_approver_and_the_record_names_that_user(self):
        w = self.w
        hx, = self.waiting_world()
        self.api_says("other", 9)
        w.job_calls.clear()
        # GitLab's own variables agree with the API, as they do for a real click.
        rc, out = w.run("approve", GITLAB_USER_LOGIN="other", GITLAB_USER_ID="9")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROMOTED %s" % hx[:12], out)
        # The call goes to the pinned address from promotion.json, with the job token, and nowhere else.
        self.assertEqual(w.job_calls, [("https://git.lab/api/v4", TOKEN_J, None)])
        rec = self.approved_record()
        self.assertEqual(rec["approval"]["approved_by"], {"login": "other", "id": 9})
        self.assertEqual(list(RECORD_VALID.iter_errors(rec)), [])

    def test_the_record_names_the_api_user_even_when_the_variables_are_not_set(self):
        w = self.w
        self.waiting_world()
        self.api_says("other", 9)
        env = w.env()
        del env["GITLAB_USER_LOGIN"], env["GITLAB_USER_ID"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(promote.run(["approve"], env, w.services), 0, buf.getvalue())
        self.assertEqual(self.approved_record()["approval"]["approved_by"], {"login": "other", "id": 9})

    def test_a_refusal_names_the_api_user(self):
        w = self.w
        self.waiting_world()
        self.api_says("other", 9)
        rc, out = w.run("refuse", GITLAB_USER_LOGIN="other", GITLAB_USER_ID="9")
        self.assertEqual(rc, 0, out)
        (text,) = [t for p, t in w.remote["index"].items() if "refus" in p]
        self.assertEqual(json.loads(text)["refused_by"], {"login": "other", "id": 9})

    def test_forged_job_variables_are_refused_and_nothing_moves(self):
        # A manual job's variables outrank GitLab's own (C1). vet-maint is a Maintainer and no approver.
        w = self.w
        self.waiting_world()
        w.services.touched.clear()
        del w.events[:]
        self.api_says("vet-maint", 7)
        for mode in ("approve", "refuse"):
            for forged in ({"GITLAB_USER_LOGIN": "approver", "GITLAB_USER_ID": "5"},
                           {"GITLAB_USER_LOGIN": "approver"},
                           {"GITLAB_USER_ID": "5"},
                           {"GITLAB_USER_LOGIN": "vet-maint", "GITLAB_USER_ID": "5"}):
                rc, out = w.run(mode, **forged)
                self.assertEqual(rc, 1, out)
                self.assertTrue(out.startswith("APPROVER_MISMATCH"), (mode, forged, out))
                self.assertEqual(w.services.touched, [])
                self.assertEqual(w.events, [])
        self.assertEqual(w.approved_files(), [])
        self.assertEqual(w.remote["index"], {})

    def test_the_approver_list_variable_is_not_read(self):
        w = self.w
        self.waiting_world()
        self.api_says("vet-maint", 7)
        rc, out = w.run("approve", GITLAB_USER_LOGIN="vet-maint", GITLAB_USER_ID="7", PROMOTION_APPROVERS="vet-maint")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("NOT_AN_APPROVER"), out)
        self.assertEqual(w.approved_files(), [])

    def test_a_job_api_that_fails_or_names_no_user_fails_closed(self):
        w = self.w
        self.waiting_world()
        w.services.touched.clear()
        del w.events[:]
        w.job_error = True
        for mode in ("approve", "refuse"):
            rc, out = w.run(mode)
            self.assertEqual(rc, 1, out)
            self.assertTrue(out.startswith("BAD_CONFIG"), out)
            self.assertIn("the job API did not say who started this job", out)
        w.job_error = False
        for doc in ({}, [], {"user": None}, {"user": {}}, {"user": {"username": "approver"}},
                    {"user": {"id": 5}}, {"user": {"username": "approver", "id": "5"}},
                    {"user": {"username": "approver", "id": 0}}, {"user": {"username": "approver", "id": True}},
                    {"user": {"username": "", "id": 5}}, {"user": {"username": "a b", "id": 5}}):
            w.job_doc = doc
            rc, out = w.run("approve")
            self.assertEqual(rc, 1, (doc, out))
            self.assertTrue(out.startswith("BAD_CONFIG"), (doc, out))
            self.assertNotIn(TOKEN_J, out)
        self.assertEqual(w.services.touched, [])
        self.assertEqual(w.events, [])

    def test_a_missing_or_bad_promotion_json_fails_closed(self):
        w = self.w
        self.waiting_world()
        w.services.touched.clear()
        w.job_calls.clear()
        w.config_error = True
        rc, out = w.run("approve")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("BAD_CONFIG"), out)
        w.config_error = False
        good = w.config_doc
        for bad in ({}, [], {"api": "http://git.lab/api/v4", "approvers": ["approver"]},
                    {"api": "https://git.lab/api/v4 ", "approvers": ["approver"]},
                    {"api": "https://git.lab/api/v4", "approvers": []},
                    {"api": "https://git.lab/api/v4", "approvers": "approver"},
                    {"api": "https://git.lab/api/v4", "approvers": ["approver", 5]},
                    {"api": "https://git.lab/api/v4", "approvers": ["a b"]}):
            w.config_doc = bad
            rc, out = w.run("approve")
            self.assertEqual((rc, out.startswith("BAD_CONFIG")), (1, True), (bad, out))
        self.assertEqual(w.job_calls, [])  # a bad file is caught before any call
        self.assertEqual(w.services.touched, [])
        # An address with a trailing slash is the same address.
        w.config_doc = dict(good, api="https://git.lab/api/v4/")
        self.assertEqual(w.run("approve")[0], 0)
        self.assertEqual(w.job_calls[0][0], "https://git.lab/api/v4")

    def test_auto_does_not_ask_who_started_it(self):
        w = self.w
        w.add_file(RAW_A)
        w.job_error = w.config_error = True
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.job_calls, [])

    def test_a_manual_job_variable_cannot_move_the_api_address(self):
        w = self.w
        self.waiting_world()
        w.job_calls.clear()
        w.run("approve", CI_API_V4_URL="https://evil.example/api/v4", CI_SERVER_URL="https://evil.example")
        self.assertEqual([c[0] for c in w.job_calls], ["https://git.lab/api/v4"])

    def test_the_job_api_call_is_pinned_signed_and_follows_no_redirect(self):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("JOB-TOKEN")))
                if self.path.startswith("/api/v4/job"):
                    body = json.dumps({"user": {"id": 5, "username": "approver"}}).encode()
                    self.send_response(200)
                elif self.path == "/redirect/job":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:%d/api/v4/job" % self.server.server_port)
                    body = b""
                else:
                    body = b"not json"
                    self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_port
        svc = promote.Services()
        try:
            self.assertEqual(svc.job_user(base + "/api/v4", TOKEN_J, None)["user"]["username"], "approver")
            self.assertEqual(seen, [("/api/v4/job", TOKEN_J)])
            del seen[:]
            with self.assertRaises(OSError):  # a redirect is not followed, so the token goes nowhere else
                svc.job_user(base + "/redirect", TOKEN_J, None)
            self.assertEqual(seen, [("/redirect/job", TOKEN_J)])
            with self.assertRaises(ValueError):
                svc.job_user(base + "/elsewhere", TOKEN_J, None)
        finally:
            srv.shutdown()
            srv.server_close()
        with self.assertRaises(OSError):  # nothing is listening now
            svc.job_user(base + "/api/v4", TOKEN_J, None)

    def test_changed_record_is_stale(self):
        w = self.w
        hx, = self.waiting_world()
        rel = next(iter(r for r in w.remote["vetting"] if r.startswith("records/")))
        rec = json.loads(w.remote["vetting"][rel])
        rec["notes"] = ["edited after the list was made"]
        w.put_record_json(rel, rec)
        del w.events[:]
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)  # stale is not a fault
        self.assertIn("STALE %s" % hx[:12], out)
        self.assertEqual(w.writes(), [])
        self.assertIn(qpath(hx, "f0.bin"), w.repos["quarantine-raw"])
        # A record that is gone is stale too.
        del w.remote["vetting"][rel]
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertIn("STALE", out)
        self.assertEqual(w.writes(), [])

    def test_a_stale_item_is_left_and_the_fresh_one_beside_it_promotes(self):
        # AC12: one changed record is STALE, and the rest of the click still promotes.
        w = self.w
        first, second = self.waiting_world(2)
        names = {first: "f0.bin", second: "f1.bin"}
        stale, fresh = sorted((first, second))
        rel = next(r for r in w.remote["vetting"] if r.startswith("records/sha256/%s/%s/" % (stale[:2], stale)))
        rec = json.loads(w.remote["vetting"][rel])
        rec["notes"] = ["edited after the list was made"]
        w.put_record_json(rel, rec)
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)  # a stale item is no fault: the spec lists STALE among the exit-0 outcomes
        self.assertIn("STALE %s" % stale[:12], out)
        self.assertIn("PROMOTED %s" % fresh[:12], out)
        self.assertNoCode("APPROVED_DIFFERS", "NOT_PROMOTABLE", "FAULT")
        self.assertIsNone(w.entry(stale))
        self.assertIsNotNone(w.entry(fresh))
        self.assertIn(qpath(stale, names[stale]), w.repos["quarantine-raw"])
        self.assertNotIn(qpath(fresh, names[fresh]), w.repos["quarantine-raw"])
        self.assertEqual(w.report()["faults"], 0)

    def test_one_stale_record_holds_back_the_whole_item(self):
        w = self.w
        got = w.add_image("drop-20261127-5-oci", platforms=("linux/amd64", "linux/arm64"), decision="approval")
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(len(w.waiting()), 2)
        rel = records.path_for("drop-20261127-5-oci", {"kind": "image", "sha256": got[0][0],
                                                      "drop_path": "content/oci/app--0123456789abcdef"})
        rec = json.loads(w.remote["vetting"][rel])
        rec["notes"] = ["changed"]
        w.put_record_json(rel, rec)
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("STALE"), 2)
        self.assertEqual(w.writes(), [])

    def test_approve_stops_at_once_on_a_run_fault(self):
        w = self.w
        hx0, hx1 = self.waiting_world(2)
        w.repos["approved-raw"][qpath(hx0, "f0.bin")] = b"someone else's bytes"
        del w.events[:]
        rc, out = w.run("approve")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % hx0[:12], out)
        self.assertEqual(w.writes(), [])  # the second item did not move either
        self.assertIsNone(w.entry(hx1))
        self.assertIn(qpath(hx1, "f1.bin"), w.repos["quarantine-raw"])
        self.assertNotIn("PROMOTED", out)

    def test_refuse_stops_on_a_push_fault(self):
        w = self.w
        self.waiting_world(2)
        w.fail_push = True
        rc, out = w.run("refuse")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")

    def test_groups_come_from_the_loaded_records_not_the_list(self):
        w = self.w
        w.add_image("drop-20261127-5-oci", platforms=("linux/amd64", "linux/arm64"), decision="approval")
        self.assertEqual(w.run("auto")[0], 0)
        full = w.waiting()
        self.assertEqual(len(full), 2)
        keep = ("record_path", "record_sha256", "sha256")
        # One platform missing from the list: the item stays waiting, and nothing moves.
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in full[0].items() if k in keep}], f)
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertIn("WAITING %s" % full[0]["sha256"][:12], out)
        self.assertEqual(w.writes(), [])
        # The whole item on the list, without the `drop` and `item_path` hints: both platforms move together.
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in i.items() if k in keep} for i in full], f)
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([c for c in w.skopeo_calls if c[1] == "copy"]), 2)

    def test_approve_holds_back_an_image_with_an_invalid_platform_record(self):
        w = self.w
        drop, folder = "drop-20261127-5-oci", "content/oci/app--0123456789abcdef"
        got = w.add_image(drop, platforms=("linux/amd64", "linux/arm64"), decision="approval")
        self.assertEqual(w.run("auto")[0], 0)
        full = w.waiting()
        rel = records.path_for(drop, {"kind": "image", "sha256": got[1][0], "drop_path": folder, "platform": "linux/arm64",
                                      "item_path": folder})
        rec = json.loads(w.remote["vetting"][rel])
        del rec["catalog_commit"]
        w.put_record_json(rel, rec)
        # The list names only the platform that is still valid.
        keep = ("record_path", "record_sha256", "sha256")
        good = [i for i in full if i["sha256"] == got[0][0]]
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in i.items() if k in keep} for i in good], f)
        rc, out = w.run("approve")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOT_PROMOTABLE %s" % got[0][0][:12], out)
        self.assertEqual(w.writes(), [])
        self.assertEqual([c for c in w.skopeo_calls if c[1] == "copy"], [])

    def test_promotion_skip_leaves_item_waiting(self):
        w = self.w
        hexes = self.waiting_world(2)
        skipped = hexes[0]
        rc, out = w.run("approve", PROMOTION_SKIP=skipped[:12])
        self.assertEqual(rc, 0, out)
        self.assertIn("WAITING %s" % skipped[:12], out)
        self.assertIn("PROMOTED %s" % hexes[1][:12], out)
        self.assertIsNone(w.entry(skipped))
        self.assertIsNotNone(w.entry(hexes[1]))
        self.assertIn(qpath(skipped, "f0.bin"), w.repos["quarantine-raw"])
        # The next auto run still lists it, so it stays waiting.
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual([i["sha256"] for i in w.waiting()], [skipped])
        for bad in ("xyz", "ABCDEF123456", skipped[:11]):
            rc, out = w.run("approve", PROMOTION_SKIP=bad)
            self.assertEqual(rc, 1)
            self.assertTrue(out.startswith("BAD_CONFIG"), out)

    def test_approve_without_a_waiting_list_is_bad_config(self):
        w = self.w
        w.add_file(RAW_A)
        rc, out = w.run("approve")
        self.assertEqual(rc, 1, out)
        self.assertCodes("BAD_CONFIG")

    def test_approve_does_not_follow_a_path_out_of_the_records(self):
        w = self.w
        self.waiting_world()
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump([{"record_path": "../../etc/passwd", "record_sha256": "a" * 64, "sha256": "b" * 64}], f)
        rc, out = w.run("approve")
        self.assertEqual(rc, 1, out)
        self.assertCodes("BAD_CONFIG")

    def test_refuse_writes_refusal_and_moves_nothing(self):
        w = self.w
        hx, = self.waiting_world()
        rec = w.items[("drop-20261127-20-raw", hx)]
        del w.events[:]
        rc, out = w.run("refuse")
        self.assertEqual(rc, 0, out)
        self.assertIn("REFUSED %s" % hx[:12], out)
        rel = records.path_for(rec["drop"], rec["subject"])
        path = promo_index.refusal_path(hx, rec["drop"], rel.rsplit("/", 1)[1][:-5])
        refusal = json.loads(w.remote["index"][path])
        self.assertEqual(refusal, {
            "schema_version": 1, "sha256": hx, "kind": "file", "drop": rec["drop"], "record_path": rel,
            "record_sha256": sha(w.remote["vetting"][rel].encode()), "refused_by": {"login": "approver", "id": 5},
            "refused_at": "2026-11-28T12:00:00Z", "environment": "promote/refused",
            "pipeline": {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901}})
        self.assertEqual([e[0] for e in w.events], ["PUSH"])  # no PUT, DELETE or copy
        self.assertIn(qpath(hx, "f0.bin"), w.repos["quarantine-raw"])
        self.assertEqual(w.approved_files(), [])
        # It is not listed as waiting again. Refusing twice changes nothing.
        self.assertEqual(w.run("auto")[0], 0)
        self.assertEqual(w.waiting(), [])
        del w.events[:]
        with open(os.path.join(w.out, "waiting.json"), "w", encoding="utf-8") as f:
            json.dump([{"record_path": rel, "record_sha256": sha(w.remote["vetting"][rel].encode()), "sha256": hx,
                        "drop": rec["drop"], "item_path": rec["subject"]["item_path"]}], f)
        rc, out = w.run("refuse")
        self.assertEqual(rc, 0, out)
        self.assertIn("already refused", out)
        self.assertEqual(w.events, [])
        # And approving a refused item moves nothing.
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])

    def test_dry_run_writes_nothing(self):
        w = self.w
        w.add_file(RAW_A, data=b"auto one", name="auto.bin")
        hx2 = w.add_file(RAW_B, data=b"wait one", name="wait.bin", decision="approval")
        w.add_image("drop-20261127-5-oci")
        rc, out = w.run("auto", VET_DRY_RUN="true")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [])
        self.assertEqual([c for c in w.skopeo_calls if c[1] == "copy"], [])
        self.assertEqual(out.count("PLAN"), 2)
        self.assertCodes("WAITING")
        self.assertEqual([i["sha256"] for i in w.waiting()], [hx2])  # the plan files are still written
        self.assertTrue(w.report()["dry_run"])
        self.assertFalse(w.report()["promoted"])
        self.assertEqual(w.remote["index"], {})
        # The same for approve and refuse.
        self.assertEqual(w.run("auto")[0], 0)
        del w.events[:]
        for mode in ("approve", "refuse"):
            rc, out = w.run(mode, VET_DRY_RUN="true")
            self.assertEqual(rc, 0, out)
            self.assertIn("PLAN", out)
        self.assertEqual(w.writes(), [])
        self.assertIsNone(w.entry(hx2))

    def test_approval_block_for_person_and_policy(self):
        w = self.w
        env = w.env()
        hx = "ab" + "0" * 62
        for mode, who in (("auto", {"policy": POLICY}), ("approve", {"login": "approver", "id": 5})):
            block = promote.approval_block(env, mode, POLICY if mode == "auto" else None, NOW, who if mode == "approve" else None)
            self.assertEqual(block["approved_by"], who)
            self.assertEqual(block["approved_at"], "2026-11-28T12:00:00Z")
            self.assertEqual(block["pipeline"], {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901})
            self.assertEqual(block["environment"], "promote/auto" if mode == "auto" else "promote/approved")
            rec = dict(make_record(RAW_A, hx, "content/raw/tool/x.bin"), approval=block)
            self.assertEqual(list(RECORD_VALID.iter_errors(rec)), [])
            entry = promo_index.new_entry(rec, {"repository": "approved-raw", "path": qpath(hx, "x.bin")},
                                          {"path": promo_index.record_location(rec), "sha256": "f" * 64},
                                          "d" * 40, block["pipeline"], size_bytes=3)
            self.assertEqual(list(ENTRY_VALID.iter_errors(entry)), [])
        self.assertEqual(promote.approval_block(dict(env, CI_ENVIRONMENT_NAME="promote/special"), "approve", None, NOW,
                                                {"login": "approver", "id": 5})["environment"], "promote/special")
        for bad_commit in (None, "", "abc", "E" * 40, POLICY + "0"):
            with self.assertRaises(promote.ConfigError):
                promote.approval_block(env, "auto", bad_commit, NOW)
        for name in ("CI_PIPELINE_ID", "CI_JOB_ID"):
            broken = {k: v for k, v in env.items() if k != name}
            with self.assertRaises(promote.ConfigError):
                promote.approval_block(broken, "approve", None, NOW, {"login": "approver", "id": 5})
        # An approval names the person the job API gave. The variables are not read, and there is no default.
        with self.assertRaises(promote.ConfigError):
            promote.approval_block(env, "approve", None, NOW)
        self.assertEqual(promote.approval_block(dict(env, GITLAB_USER_LOGIN="forged", GITLAB_USER_ID="1"), "approve", None, NOW,
                                                {"login": "approver", "id": 5})["approved_by"], {"login": "approver", "id": 5})

    def test_report_has_no_secrets(self):
        w = self.w
        hx = w.add_file(RAW_A)
        w.put_errors.add(("approved-raw", qpath(hx)))
        w.error_text = "%s %s %s %s" % (PW, TOKEN_P, TOKEN_B, TOKEN_J)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("***", out)
        blob = out
        for name in os.listdir(w.out):
            with open(os.path.join(w.out, name), encoding="utf-8") as f:
                blob += f.read()
        for secret in (PW, TOKEN_P, TOKEN_B, TOKEN_J):
            self.assertNotIn(secret, blob)
        # Line breaks in a detail cannot forge a second line.
        rep = promote.Reporter(w.env())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rep.say("FAULT", "-", "one\nPROMOTED %s forged\r\n" % ("a" * 12))
        self.assertEqual(len(buf.getvalue().splitlines()), 1)

    def test_bad_mode_and_missing_config(self):
        w = self.w
        for argv in ([], ["bogus"], ["auto", "extra"]):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(promote.run(argv, w.env(), w.services), 1)
            self.assertIn("BAD_CONFIG", buf.getvalue())
        rc, out = w.run("auto", NEXUS_URL="")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("BAD_CONFIG"), out)
        self.assertEqual(w.services.touched, [])


class OutputsAfterAFaultTests(Base):
    """The follow-up pipeline must exist after any fault, because follow-up runs even when promote-auto fails (Ruling R).

    It says what the run did: a trigger only for what was really promoted, buttons only for what really waits."""

    def files(self):
        out = {}
        for name in ("waiting.json", "follow-up.yml", "promote-report.json", "promote.env"):
            path = os.path.join(self.w.out, name)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    out[name] = f.read()
        return out

    def child(self):
        with open(os.path.join(self.w.out, "follow-up.yml"), encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        return {k: v for k, v in doc.items() if k not in ("stages", "variables")}

    def test_an_item_fault_still_writes_all_three_files(self):
        w = self.w
        good = w.add_file(RAW_A, data=b"good", name="good.bin")
        bad = w.add_file(RAW_B, data=b"bad", name="bad.bin")
        w.add_file("drop-20261127-30-raw", data=b"wait", name="wait.bin", decision="approval")
        w.repos["quarantine-raw"][qpath(bad, "bad.bin")] = b"not the bytes"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH %s" % bad[:12], out)
        files = self.files()
        self.assertEqual(sorted(files), ["follow-up.yml", "promote-report.json", "promote.env", "waiting.json"])
        self.assertEqual(files["promote.env"], "PROMOTED_COMMIT=%s\n" % w.head_of("index"))
        self.assertEqual(w.report()["faults"], 1)
        child = self.child()
        self.assertEqual(child["propose-manifests-auto"]["variables"]["PROMOTED_COMMIT"], w.head_of("index"))
        self.assertIn("approve-promotion", child)
        self.assertEqual(len(w.waiting()), 1)
        self.assertIsNotNone(w.entry(good))

    def test_a_run_fault_after_a_promotion_still_triggers_manifests_for_it(self):
        w = self.w
        hx1 = w.add_file(RAW_A, data=b"one", name="one.bin")
        hx2 = w.add_file(RAW_B, data=b"two", name="two.bin")
        first, second = sorted((hx1, hx2))
        names = {hx1: "one.bin", hx2: "two.bin"}
        w.repos["approved-raw"][qpath(second, names[second])] = b"someone else's bytes"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS %s" % second[:12], out)
        self.assertIsNotNone(w.entry(first))
        self.assertIsNone(w.entry(second))
        self.assertEqual(self.child()["propose-manifests-auto"]["variables"]["PROMOTED_COMMIT"], w.head_of("index"))
        self.assertEqual(self.files()["promote.env"], "PROMOTED_COMMIT=%s\n" % w.head_of("index"))

    def test_a_run_fault_before_any_promotion_writes_no_trigger_and_no_commit(self):
        w = self.w
        hx = w.add_file(RAW_A, data=b"one", name="one.bin")
        w.add_file("drop-20261127-30-raw", data=b"wait", name="wait.bin", decision="approval")
        w.repos["approved-raw"][qpath(hx, "one.bin")] = b"someone else's bytes"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS", out)
        files = self.files()
        self.assertNotIn("promote.env", files)  # no push happened, so there is no commit to hand on
        child = self.child()
        self.assertNotIn("propose-manifests-auto", child)
        self.assertIn("approve-promotion", child)  # the waiting item still gets its buttons
        self.assertEqual(len(w.waiting()), 1)
        self.assertEqual(w.report()["promoted"], False)

    def test_a_fault_before_any_record_is_read_writes_a_child_that_does_nothing(self):
        w = self.w
        w.add_file(RAW_A)
        rc, out = w.run("auto", PROMOTIONS_TOKEN="")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("BAD_CONFIG"), out)
        self.assertEqual(w.services.touched, [])  # nothing was read
        files = self.files()
        self.assertEqual(sorted(files), ["follow-up.yml", "promote-report.json", "waiting.json"])
        self.assertEqual(w.waiting(), [])
        self.assertEqual(sorted(self.child()), ["nothing-to-do"])
        self.assertEqual(w.report()["faults"], 1)

    def test_a_git_fault_during_setup_writes_a_child_that_does_nothing(self):
        w = self.w
        w.add_file(RAW_A)
        w.remote["catalog"].clear()  # the record schema cannot be read
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertEqual(sorted(self.child()), ["nothing-to-do"])
        self.assertEqual(w.waiting(), [])
        self.assertNotIn("promote.env", self.files())

    def test_no_commit_is_handed_on_when_nothing_was_pushed(self):
        w = self.w
        w.add_file(RAW_A)
        self.assertEqual(w.run("auto")[0], 0)
        os.unlink(os.path.join(w.out, "promote.env"))
        self.assertEqual(w.run("auto")[0], 0)  # nothing left to move
        self.assertNotIn("promote.env", self.files())
        self.assertNotIn("propose-manifests-auto", self.child())


OLD = "2026-10-01T10:00:00Z"  # 58 days before NOW: past the default window of 30


def days_before(days, extra_seconds=0):
    return (NOW - datetime.timedelta(days=days, seconds=extra_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class PurgeTests(Base):
    """The purge step (P1-F5-S3, #239): rejected, blocked and refused items leave quarantine after the window."""

    def removal(self, hx):
        text = self.w.remote["index"].get(promo_index.removal_path(hx))
        return json.loads(text) if text else None

    def removals(self):
        return sorted(p for p in self.w.remote["index"] if p.startswith("removed/"))

    def refuse_directly(self, drop, hx, at):
        """A refusal as the refuse job writes it, for the record the World holds for (drop, hx)."""
        w = self.w
        rec = w.items[(drop, hx)]
        rel = records.path_for(drop, rec["subject"])
        entry = {"schema_version": 1, "sha256": hx, "kind": rec["subject"]["kind"], "drop": drop, "record_path": rel,
                 "record_sha256": sha(w.remote["vetting"][rel].encode()), "refused_by": {"login": "approver", "id": 5},
                 "refused_at": at, "pipeline": {}, "environment": "promote/refused"}
        w.remote["index"][promo_index.refusal_path(hx, drop, rel.rsplit("/", 1)[1][:-len(".json")])] = json.dumps(entry)

    def test_a_rejected_file_past_the_window_is_purged_and_its_record_is_pushed_first(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file removed from quarantine after 58 days (rejected)" % hx[:12], out)
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertIn("drops/%s/SHA256SUMS" % RAW_A, w.repos["quarantine-raw"])  # the drop's map stays
        # The order: the removal record is pushed, then the copy goes.
        self.assertEqual(w.writes(), [("PUSH", "purge %s file (#239)" % hx[:12]), ("DELETE", "quarantine-raw", qpath(hx))])
        rec = w.items[(RAW_A, hx)]
        rel = records.path_for(RAW_A, rec["subject"])
        self.assertEqual(self.removals(), [promo_index.removal_path(hx)])
        self.assertEqual(self.removal(hx), {
            "schema_version": 1, "sha256": hx, "kind": "file", "removed_at": "2026-11-28T12:00:00Z", "window_days": 30,
            "newest_decision_at": OLD,
            "records": [{"drop": RAW_A, "record_path": rel, "record_sha256": sha(w.remote["vetting"][rel].encode()),
                         "why": "rejected", "code": "MALWARE_FOUND"}],
            "pipeline": {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901}})
        # The record stays and nothing was approved.
        self.assertIn(rel, w.remote["vetting"])
        self.assertEqual(w.approved_files(), [])
        self.assertIsNone(w.entry(hx))

    def test_a_purge_is_no_promotion(self):
        w = self.w
        w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertCodes("PURGED")
        self.assertFalse(os.path.exists(os.path.join(w.out, "promote.env")))
        report = w.report()
        self.assertEqual((report["promoted"], report["faults"]), (False, 0))
        self.assertEqual(w.waiting(), [])
        with open(os.path.join(w.out, "follow-up.yml"), encoding="utf-8") as f:
            self.assertNotIn("propose-manifests-auto", yaml.safe_load(f))

    def test_a_purge_next_to_a_promotion_hands_on_only_the_promotion(self):
        w = self.w
        good = w.add_file(RAW_A)
        w.add_file(RAW_B, name="bad.bin", data=b"bad bytes", verdict="rejected", decision="blocked", vetted_at=OLD)
        pushed = []
        w.on_hook["indexed"] = lambda: pushed.append(w.head_of("index"))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertCodes("PROMOTED", "PURGED")
        self.assertIsNotNone(w.entry(good))
        self.assertEqual(len(pushed), 1)
        self.assertNotEqual(pushed[0], w.head_of("index"))  # the purge pushed after the promotion
        with open(os.path.join(w.out, "promote.env"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "PROMOTED_COMMIT=%s\n" % pushed[0])

    def test_an_rpm_is_purged(self):
        w = self.w
        hx, _ = w.add_rpm(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        self.assertIn(qpath(hx, "tool-1.0.rpm"), w.repos["quarantine-raw"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file removed from quarantine after 58 days (rejected)" % hx[:12], out)
        self.assertNotIn(qpath(hx, "tool-1.0.rpm"), w.repos["quarantine-raw"])
        self.assertEqual(self.removal(hx)["kind"], "file")

    def test_an_image_is_purged_one_platform_at_a_time(self):
        w = self.w
        got = w.add_image("drop-20261127-5-oci", platforms=("linux/amd64", "linux/arm64"),
                          verdict="rejected", decision="blocked", vetted_at=OLD)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        for hx, raw, platform in got:
            self.assertIn("PURGED %s image removed from quarantine after 58 days (rejected)" % hx[:12], out)
            self.assertEqual(self.removal(hx)["kind"], "image")
        self.assertEqual(len(self.removals()), 2)
        self.assertEqual(w.repos["quarantine-docker"], {})
        self.assertEqual(w.repos["approved-docker"], {})
        self.assertEqual(len([e for e in w.events if e[0] == "PUSH"]), 2)

    def test_an_image_platform_with_a_live_sibling_record_is_judged_on_its_own_hash(self):
        w = self.w
        old, live = ("blocked", "approval")
        got = w.add_image("drop-20261127-5-oci", platforms=("linux/amd64", "linux/arm64"), verdict="passed",
                          decisions=[old, live], vetted_at=OLD)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        (dead, _, _), (waits, _, _) = got
        self.assertIn("PURGED %s image" % dead[:12], out)
        self.assertNotIn("PURGED %s" % waits[:12], out)
        self.assertEqual(len(w.repos["quarantine-docker"]), 1)

    def test_an_image_with_no_usable_product_id_is_skipped_quietly(self):
        w = self.w
        got = w.add_image("drop-20261127-5-oci", product_id=None, verdict="rejected", decision="blocked", vetted_at=OLD)
        before = dict(w.repos["quarantine-docker"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("PURGED", "FAULT", "KEEP", "PLAN")
        self.assertEqual(w.repos["quarantine-docker"], before)
        self.assertEqual(w.writes(), [])
        self.assertEqual(self.removals(), [])

    def test_an_openshift_archive_is_purged_like_a_file(self):
        w = self.w
        recs = add_ocp_records(w, n=2, decision="blocked", verdict="rejected", vetted_at=OLD)
        paths = [qpath(r["subject"]["sha256"], os.path.basename(r["subject"]["drop_path"])) for r in recs]
        for p in paths:
            self.assertIn(p, w.repos["quarantine-raw"])
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        for r in recs:
            self.assertIn("PURGED %s ocp-archive removed from quarantine after 58 days (rejected)" % r["subject"]["sha256"][:12], out)
            self.assertEqual(self.removal(r["subject"]["sha256"])["kind"], "ocp-archive")
        for p in paths:
            self.assertNotIn(p, w.repos["quarantine-raw"])

    def test_a_refused_item_is_dated_from_its_refusal(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="passed", decision="approval")  # vetted on 2026-11-27: young
        self.refuse_directly(RAW_A, hx, OLD)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file removed from quarantine after 58 days (refused)" % hx[:12], out)
        entry = self.removal(hx)
        self.assertEqual((entry["newest_decision_at"], entry["records"][0]["why"]), (OLD, "refused"))
        self.assertEqual(entry["records"][0]["code"], "NEEDS_APPROVAL")
        self.assertNotIn(qpath(hx), w.repos["quarantine-raw"])

    def test_a_refusal_newer_than_the_record_keeps_the_copy(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="passed", decision="approval", vetted_at=OLD)
        self.refuse_directly(RAW_A, hx, days_before(10))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.run("auto", PROMOTE_REJECTED_DAYS="10")[0], 0)
        self.assertCodes("PURGED")

    def test_a_waiting_item_is_never_purged(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="passed", decision="approval", vetted_at=OLD)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertCodes("WAITING")
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual([i["sha256"] for i in w.waiting()], [hx])

    def test_inside_the_window_it_stays(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=days_before(18))
        rc, out = w.run("auto")
        self.assertEqual((rc, out), (0, ""))
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.writes(), [])

    def test_the_default_window_is_30_days_to_the_second(self):
        w = self.w
        young = w.add_file(RAW_A, name="a.bin", data=b"young", verdict="rejected", decision="blocked",
                           vetted_at=days_before(30, -1))
        edge = w.add_file(RAW_B, name="b.bin", data=b"edge", verdict="rejected", decision="blocked",
                          vetted_at=days_before(30))
        rc, out = w.run("auto")  # PROMOTE_REJECTED_DAYS is not set
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s" % edge[:12], out)
        self.assertNotIn("PURGED %s" % young[:12], out)
        self.assertIn(qpath(young, "a.bin"), w.repos["quarantine-raw"])
        self.assertEqual(self.removal(edge)["window_days"], 30)

    def test_the_window_comes_from_the_setting(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=days_before(18))
        self.assertEqual(w.run("auto", PROMOTE_REJECTED_DAYS="19")[0], 0)
        self.assertNoCode("PURGED")
        rc, out = w.run("auto", PROMOTE_REJECTED_DAYS="18")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file removed from quarantine after 18 days" % hx[:12], out)
        self.assertEqual(self.removal(hx)["window_days"], 18)

    def test_a_window_of_zero_purges_every_dead_item_at_once(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=days_before(0))
        rc, out = w.run("auto", PROMOTE_REJECTED_DAYS="0")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file removed from quarantine after 0 days" % hx[:12], out)

    def test_a_live_record_in_another_drop_saves_the_hash(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.add_file(RAW_B, verdict="passed", decision="approval", vetted_at=OLD)  # same bytes: waits for a person
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(self.removals(), [])

    def test_every_record_of_a_dead_hash_is_named_in_the_removal_record(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.add_file(RAW_B, verdict="passed", decision="blocked", vetted_at=days_before(40))
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        entry = self.removal(hx)
        self.assertEqual([(r["drop"], r["why"]) for r in entry["records"]], [(RAW_A, "rejected"), (RAW_B, "blocked")])
        self.assertEqual(entry["newest_decision_at"], days_before(40))
        self.assertIn("after 40 days (blocked)", out)

    def test_a_copy_an_unvetted_drop_lists_is_kept_and_nothing_is_written(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.load_only("drop-20261128-9-raw", {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by drop-20261128-9-raw" % hx[:12], out)
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.remote["index"], {})  # no removal record for a copy that stays

    def test_an_image_an_unvetted_drop_lists_is_kept(self):
        w = self.w
        (hx, raw, platform), = w.add_image("drop-20261127-5-oci", verdict="rejected", decision="blocked", vetted_at=OLD)
        w.repos["quarantine-raw"]["drops/drop-20261128-9-oci/index.json"] = json.dumps(
            {"drop": "drop-20261128-9-oci", "images": {"x": [{"digest": "sha256:" + hx}]}}).encode()
        w.set_ledger("drop-20261128-9-oci", {"status": "loaded", "sums_sha256": "0" * 64})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP %s needed by drop-20261128-9-oci" % hx[:12], out)
        self.assertEqual(len(w.repos["quarantine-docker"]), 1)
        self.assertEqual(w.remote["index"], {})

    def test_an_approved_hash_is_left_to_promotion(self):
        w = self.w
        hx = w.add_file(RAW_A)
        self.assertEqual(w.run("auto")[0], 0)
        self.assertIsNotNone(w.entry(hx))
        # A re-vet now says rejected, and the copy is back in quarantine. The index entry still wins.
        w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual(w.writes(), [])
        self.assertEqual(self.removals(), [])

    def test_a_removal_record_with_the_copy_still_there_deletes_without_a_new_push(self):
        # The crash case: the push worked and the delete did not.
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.remote["index"][promo_index.removal_path(hx)] = json.dumps(
            {"sha256": hx, "newest_decision_at": OLD, "marker": "first run"})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertIn("PURGED %s file" % hx[:12], out)
        self.assertEqual(w.writes(), [("DELETE", "quarantine-raw", qpath(hx))])
        self.assertEqual(json.loads(w.remote["index"][promo_index.removal_path(hx)])["marker"], "first run")

    def test_bytes_sent_and_rejected_again_get_a_fresh_removal_record(self):
        # An older removal record names an older decision. The copy came back, so the record is rewritten.
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.remote["index"][promo_index.removal_path(hx)] = json.dumps(
            {"sha256": hx, "newest_decision_at": "2026-08-01T10:00:00Z", "marker": "older removal"})
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.writes(), [("PUSH", "purge %s file (#239)" % hx[:12]), ("DELETE", "quarantine-raw", qpath(hx))])
        self.assertEqual(self.removal(hx)["newest_decision_at"], OLD)
        self.assertNotIn("marker", self.removal(hx))

    def test_a_delete_that_fails_after_the_push_is_finished_by_the_next_run(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.search_lag = True  # Nexus's search does not list the copy yet, so the delete refuses
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAULT %s" % hx[:12], out)
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertIsNotNone(self.removal(hx))
        w.search_lag = False
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        self.assertCodes("PURGED")
        self.assertEqual(w.writes(), [("DELETE", "quarantine-raw", qpath(hx))])

    def test_a_push_failure_keeps_the_copy_and_stops_the_step(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.add_file(RAW_B, name="bad.bin", data=b"bad bytes", verdict="rejected", decision="blocked", vetted_at=OLD)
        w.fail_push = True
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("FAULT")
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])
        self.assertEqual([e for e in w.events if e[0] == "DELETE"], [])
        self.assertEqual(w.remote["index"], {})
        self.assertEqual(w.report()["faults"], 1)  # one stop, not one fault per hash

    def test_a_fault_on_one_hash_does_not_stop_the_others(self):
        w = self.w
        bad = w.add_file(RAW_A, name="a.bin", data=b"first", verdict="rejected", decision="blocked", vetted_at=OLD)
        good = w.add_file(RAW_B, name="b.bin", data=b"second", verdict="rejected", decision="blocked", vetted_at=OLD)
        w.repos["quarantine-raw"][qpath(bad, "a.bin")] = b"not the bytes the record names"
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH %s" % bad[:12], out)
        self.assertIn("PURGED %s" % good[:12], out)
        self.assertIn(qpath(bad, "a.bin"), w.repos["quarantine-raw"])
        self.assertNotIn(qpath(good, "b.bin"), w.repos["quarantine-raw"])
        self.assertEqual(w.report()["faults"], 1)

    def test_a_hash_with_no_copy_left_is_skipped_quietly(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        del w.repos["quarantine-raw"][qpath(hx)]
        rc, out = w.run("auto")
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(w.remote["index"], {})
        self.assertEqual(w.writes(), [])

    def test_a_second_run_does_nothing(self):
        w = self.w
        w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        self.assertEqual(w.run("auto")[0], 0)
        del w.events[:]
        rc, out = w.run("auto")
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(w.writes(), [])

    def test_a_dry_run_plans_and_writes_nothing(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        rc, out = w.run("auto", VET_DRY_RUN="true")
        self.assertEqual(rc, 0, out)
        self.assertIn("PLAN %s would remove file tool after 58 days (rejected)" % hx[:12], out)
        self.assertNoCode("PURGED")
        self.assertEqual(w.writes(), [])
        self.assertEqual(w.remote["index"], {})
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])

    def test_a_dry_run_still_says_keep(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        w.load_only("drop-20261128-9-raw", {"content/raw/tool/tool-1.0.tar.gz": qpath(hx)})
        rc, out = w.run("auto", VET_DRY_RUN="true")
        self.assertEqual(rc, 0, out)
        self.assertCodes("KEEP")
        self.assertNoCode("PLAN")

    def test_a_bad_setting_is_bad_config_before_any_clone_or_move(self):
        w = self.w
        w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        for bad in ("abc", "-1", "3651", "1.5", " 30", "30 days"):
            w.services.touched.clear()
            rc, out = w.run("auto", PROMOTE_REJECTED_DAYS=bad)
            self.assertEqual(rc, 1, (bad, out))
            self.assertTrue(out.startswith("BAD_CONFIG - PROMOTE_REJECTED_DAYS"), (bad, out))
            self.assertEqual(w.services.touched, [], bad)
            self.assertEqual(w.writes(), [])

    def test_the_other_modes_ignore_the_setting(self):
        env = self.w.env(PROMOTE_REJECTED_DAYS="not a number")
        for mode in ("approve", "refuse"):
            self.assertEqual(promote.check_config(mode, env), set())
        with self.assertRaises(promote.ConfigError) as cm:
            promote.check_config("auto", env)
        self.assertEqual(cm.exception.code, "BAD_CONFIG")

    def test_a_record_with_a_bad_time_never_reaches_the_purge(self):
        # The schema holds the time to UTC form, so a bad one is RECORD_INVALID and its hash is held. purge.py
        # also treats a bad time as "not old enough" (see test_purge), in case a record ever got past.
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at="soon")
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("RECORD_INVALID")
        self.assertNoCode("PURGED")
        self.assertEqual(w.writes(), [])
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])

    def test_a_record_that_fails_validation_holds_its_hash(self):
        w = self.w
        hx = w.add_file(RAW_A, verdict="rejected", decision="blocked", vetted_at=OLD)
        bad = make_record(RAW_B, hx, "content/raw/tool/tool-1.0.tar.gz", verdict="passed", decision="auto")
        bad["verdict"] = "no such verdict"  # not in the schema
        w.put_record_json(records.path_for(RAW_B, bad["subject"]), bad)
        rc, out = w.run("auto")
        self.assertEqual(rc, 1, out)
        self.assertCodes("RECORD_INVALID")
        self.assertNoCode("PURGED")
        self.assertIn(qpath(hx), w.repos["quarantine-raw"])


class ConfigTests(unittest.TestCase):
    def test_vetting_job_does_not_import_the_promotion_modules(self):
        bindir = os.path.join(os.path.dirname(HERE), "bin")
        offenders = []
        for name in sorted(os.listdir(bindir)):
            if not name.endswith(".py") or name in ("promote.py", "promote_move.py", "promo_git.py", "followup.py",
                                                    "approved.py", "image_move.py", "promote_services.py", "ocp_promote.py"):
                continue
            with open(os.path.join(bindir, name), encoding="utf-8") as f:
                text = f.read()
            for mod in ("promote", "promote_move", "approved", "image_move", "promo_git", "followup", "promote_services",
                        "ocp_promote", "purge"):
                if "import %s\n" % mod in text or "from %s import" % mod in text:
                    offenders.append((name, mod))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
