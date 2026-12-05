"""Tests for the run in bin/vet_drops.py, with fakes for Nexus, the registry, the tools and git (P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import atexit
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from unittest import mock

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import checks  # noqa: E402
import check_ocp  # noqa: E402
import policy  # noqa: E402
import records  # noqa: E402
import reports  # noqa: E402
import scan  # noqa: E402
import scan_db  # noqa: E402
import vet_drops as vd  # noqa: E402
from analyse import Analysis  # noqa: E402
from clamscan import NoMemory  # noqa: E402
from gitrepo import GitError  # noqa: E402
from nexus import NexusError  # noqa: E402
from scan_db import NoScanDb, ScanDb  # noqa: E402
from test_check_ocp import entry as ocp_entry, good_members, tar_bytes  # noqa: E402
from test_drop_map import FakeNexus as MapNexus, build_drop  # noqa: E402
from test_reports import FakeRun  # noqa: E402
from tools import ToolError  # noqa: E402
from verdict import Check  # noqa: E402
from vuln_db import NoVulnDb, VulnDbPicker  # noqa: E402

NOW = datetime(2026, 11, 25, 3, 0, 0, tzinfo=timezone.utc)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
# The run's project folder, with the empty exceptions file the vetting project is seeded with.
PROJECT_DIR = tempfile.mkdtemp(prefix="vet-test-project-")
atexit.register(shutil.rmtree, PROJECT_DIR, True)
with open(os.path.join(PROJECT_DIR, "vuln-exceptions.json"), "w", encoding="utf-8") as _f:
    _f.write('{"_how": "x", "exceptions": []}\n')
ENV = {"CI_PIPELINE_URL": "https://vet-git01/p/1", "VET_TOOLS_IMAGE": "registry/vet-tools@sha256:" + "ab" * 32,
       "CI_COMMIT_SHA": COMMIT, "CI_PROJECT_DIR": PROJECT_DIR, "VET_EL_DISTRO": "almalinux"}
PIPELINE = {"project": "vetting/vetting", "id": 7, "url": "https://vet-git01/p/1", "job_id": 9,
            "source": "schedule", "started_by": {"login": "root", "id": 1}}
PIPELINE_ENV = {"CI_PIPELINE_ID": "7", "CI_PIPELINE_URL": "https://vet-git01/p/1", "CI_PIPELINE_SOURCE": "schedule",
                "CI_JOB_ID": "9", "CI_PROJECT_PATH": "vetting/vetting", "GITLAB_USER_LOGIN": "root",
                "GITLAB_USER_ID": "1", "VET_TOOLS_IMAGE": ENV["VET_TOOLS_IMAGE"]}
SCHEMA = os.path.join(HERE, "fixtures", "vetting-record.schema.json")
VALIDATE = records.load_validator(SCHEMA)  # the real validator, on the copy of the catalog's schema
SYFT = b"the syft archive"
FORGED = "\nOK drop-20261125-99-raw vetted 1 passed, 0 rejected, 0 not-checkable"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeNexus(MapNexus):
    """quarantine-raw for reading. It has no write method at all: the job must never need one."""

    def __init__(self, files=None):
        super().__init__(files)
        self.fail_download = set()  # stored paths whose download faults
        self.downloads = []
        self.approved = {}  # approved-raw: path -> bytes (it is read-only here, like the real identity's)
        self.approved_fault = False  # makes a read of approved-raw fault
        self.heads = []  # the repository of every HEAD, in order

    def head(self, repo, path):
        self.heads.append(repo)
        if repo == "approved-raw":
            if self.approved_fault:
                raise NexusError("HEAD /repository/%s/%s: Nexus answered 500" % (repo, path), 500)
            return path in self.approved
        return super().head(repo, path)

    def download(self, repo, path, dest):
        if repo == "approved-raw":
            if path not in self.approved:
                raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
            with open(dest, "wb") as f:
                f.write(self.approved[path])
            return
        if path in self.fail_download:
            raise NexusError("GET /repository/%s/%s: Nexus answered 500%s" % (repo, path, FORGED))
        if path not in self.files:
            raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
        self.downloads.append(path)
        with open(dest, "wb") as f:
            f.write(self.files[path])

    def size(self, repo, path):
        return len(self.files[path])


class FakeTools:
    def __init__(self, fail=False):
        self.fail = fail

    def versions(self):
        if self.fail:
            raise ToolError("git: its version output is not understood")
        return [{"name": "git", "version": "2.47.0"}]

    def run(self, argv, stdin=None, timeout=0):
        raise AssertionError("no tool should run: %s" % argv)


class FakeRegistry:
    def __init__(self, manifests=None):
        self.manifests = manifests or {}
        self.closed = False

    def inspect_raw(self, repo, digest):
        return self.manifests[digest]

    def close(self):
        self.closed = True


FAKE_DB = ScanDb("drop-20261120-5-feed", "/db", [
    {"name": "daily.cvd", "sha256": "ab" * 32, "version": "28191", "build_time": "2026-11-21T03:00:00Z",
     "signatures": 10, "flevel": 210}])


class FakeScanning:
    """Stands in for scan.Scanning. It scans nothing: it answers from what a test sets."""

    def __init__(self):
        self.raises = {}  # drop -> the fault scan_drop raises for it
        self.found = set()  # item paths the fake finds malware in
        self.waived = {}  # item path -> the `waived` list of a passed check
        self.calls, self.noted = [], []

    def scan_drop(self, drop, dm, ctx, results):
        self.calls.append(drop)
        if drop in self.raises:
            raise self.raises[drop]
        out = {}
        for item in dm.items:
            if getattr(item, "skipped", False):
                continue  # a skipped file (#143) is context only: it is not scanned
            if item.path in self.found:
                out[item.path] = Check("malware-scan", "failed", "MALWARE_FOUND", "ClamAV found Fake.Marker in x")
            elif item.path in self.waived:
                out[item.path] = Check("malware-scan", "passed", None,
                                       "ClamAV 1.4.6, daily 28191: 1 files, 5 bytes, nothing found except waived: "
                                       + ", ".join(w["signature"] for w in self.waived[item.path]),
                                       waived=self.waived[item.path])
            else:
                out[item.path] = Check("malware-scan", "passed", None, "ClamAV 1.4.6, daily 28191: nothing found")
        return out, FAKE_DB

    def note_verdict(self, drop, verdict):
        self.noted.append((drop, verdict))


VULN_DB = {"feed_drop": "drop-20261120-5-feed", "sha256": "cd" * 32, "built": "2026-11-20T01:00:00Z",
           "age_days": 5, "schema": "v6.1.10", "code": None}
JOB_FINDING = "CVE-9999-FINDING-ONLY-IN-MEMORY"


def wd2l_finding(fid, package, version, severity, fixable, secret=False):
    """A finding in the shape of Analysis.findings (wd2l's)."""
    return {"scanner": "grype", "id": fid, "package": package, "version": version, "severity": severity,
            "fixed_in": "9" if fixable else "", "fixable": fixable, "secret": secret, "kind": "os"}


class FakeAnalysing:
    """Stands in for analyse.Analysing. It runs no tool, but its files are real, under `root`, as the real one leaves them.

    `analyse_all` analyses every item that is not rejected (a test of a raw file that passes); otherwise only
    images and `.rpm` files, as the real one does. `plan` maps a subject's sha256 to Analysis fields to
    override (a failed analysis, say). `raises` and `report_raises` make a fault in the pass or in
    write_reports; the second leaves a partial file in the artifacts first. `write_reports` is the real
    reports.write_reports with a fake page process (`page`).
    """

    def __init__(self, root):
        self.root, self.mode, self.min_mb = root, "unshare", 1500
        self.analyse_all = False
        self.vulndb = types.SimpleNamespace(feed_drop=VULN_DB["feed_drop"], os=frozenset({("almalinux", "10")}))
        self.plan, self.raises, self.report_raises = {}, {}, {}
        self.page = FakeRun()
        self.calls, self.noted, self.discarded, self.report_calls = [], [], [], []
        self.files_at_discard = {}

    def drop_dir(self, drop):
        return os.path.join(self.root, "analyse", drop)

    def branch_root(self, drop):
        return os.path.join(self.drop_dir(drop), "branch")

    def note_verdict(self, drop, verdict):
        self.noted.append((drop, verdict))

    def discard(self, drop):
        self.discarded.append(drop)
        self.files_at_discard[drop] = os.path.isdir(self.drop_dir(drop))
        shutil.rmtree(self.drop_dir(drop), ignore_errors=True)

    def _file(self, path, text="{}"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def make(self, drop, sha, kind):
        base = os.path.join(self.drop_dir(drop), sha)
        files = {"spdx": self._file(os.path.join(base, "spdx.json")), "cdx": self._file(os.path.join(base, "cdx.json")),
                 "grype": self._file(os.path.join(base, "grype.json")),
                 "os_rows": self._file(os.path.join(self.drop_dir(drop), "os-rows.json"), '[["almalinux", "10"]]')}
        a = Analysis("ok", kind=kind, label="%s x" % kind, vuln_db=dict(VULN_DB),
                     coverage=[{"distro": "almalinux", "version": "10", "covered": True}],
                     counts={"CRITICAL": 1, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "NEGLIGIBLE": 0, "UNKNOWN": 0},
                     gated=[{"id": "CVE-2026-1", "package": "bash", "version": "5.1", "severity": "CRITICAL",
                             "fix": "fixed"}],
                     files=files, findings=[wd2l_finding("CVE-2026-1", "bash", "5.1", "CRITICAL", True),
                                            wd2l_finding(JOB_FINDING, "zlib", "1.2", "LOW", False)])
        if kind == "image":
            files["secrets"] = self._file(os.path.join(base, "secrets.json"), '{"Results": []}')
            a.secrets = [{"rule_id": "aws-access-key-id", "category": "AWS", "target": "etc/x", "line": 3}]
            a.secrets_total = 1
        for key, value in self.plan.get(sha, {}).items():
            if key == "_drop_files":  # the files a failed step never made
                for name in value:
                    files.pop(name, None)
            else:
                setattr(a, key, value)
        return a

    def analyse_drop(self, drop, dm, ctx, items, vetted_at=None):
        self.calls.append(drop)
        if drop in self.raises:
            raise self.raises[drop]
        out = {}
        for it in items:
            for s in it["subjects"]:
                sha = s["sha256"]
                if it["verdict"] == "rejected":
                    out.setdefault(sha, Analysis("skipped", "REJECTED", "the item was rejected"))
                elif it["kind"] == "image" or it["path"].endswith(".rpm") or self.analyse_all:
                    out[sha] = self.make(drop, sha, "image" if it["kind"] == "image" else "rpm")
                else:
                    out.setdefault(sha, Analysis("skipped", "NOT_ANALYSED", "only images and RPMs are analysed"))
        return out

    def write_reports(self, drop, analyses, artifacts_root, say=print):
        self.report_calls.append(drop)
        if drop in self.report_raises:
            part = os.path.join(artifacts_root, "reports", drop)
            os.makedirs(part)
            with open(os.path.join(part, "partial.gz"), "wb") as f:
                f.write(b"half")
            raise self.report_raises[drop]
        return reports.write_reports(drop, analyses, self.branch_root(drop), artifacts_root, self.min_mb,
                                     run=self.page, room=lambda: 10 ** 6, oom=lambda: (0, 0), say=say)


class FakeBranch:
    """The `vetting` branch: files are kept in a dict, and each push is recorded."""

    def __init__(self, push_fails_at=None):
        self.files, self.pushes, self.push_fails_at = {}, [], push_fails_at
        self.pushed_files = []  # the files present at each push
        self.committed = {}  # the files as of the last push: what restore() goes back to
        self.calls = []  # ("clear", drop), ("write", rel), ("restore",), ("push", message), in order
        self.restore_error = None  # a GitError that restore() raises
        self.clear_kw = []  # the keyword arguments of each clear_records call

    def head(self):
        return COMMIT

    def read_text(self, rel):
        """The file's text, or None when the branch has none (as GitBranch.read_text)."""
        return json.dumps(self.files[rel]) if rel in self.files else None

    def write_json(self, rel, obj):
        self.calls.append(("write", rel))
        self.files[rel] = json.loads(json.dumps(obj, sort_keys=True))

    def clear_records(self, drop, **kw):
        keep = kw.get("keep", ())
        self.calls.append(("clear", drop))
        self.clear_kw.append(kw)  # to tell `clear_records(drop)` from `clear_records(drop, keep=...)`
        gone = [k for k in self.files if k.startswith("records/sha256/") and k.split("/")[4] == drop
                and k not in keep]
        for k in gone:
            del self.files[k]
        return len(gone)

    def clear_reports(self, drop):
        self.calls.append(("clear_reports", drop))
        gone = [k for k in self.files if k.startswith("reports/%s/" % drop)]
        for k in gone:
            del self.files[k]
        return len(gone)

    def put_report(self, rel, src):
        self.calls.append(("put", rel))
        with open(src, "rb") as f:  # the staged file must exist, as the real copy needs it
            self.files[rel] = f.read().decode("utf-8")

    def restore(self):
        self.calls.append(("restore",))
        if self.restore_error:
            raise self.restore_error
        self.files = json.loads(json.dumps(self.committed))

    def commit_push(self, message):
        self.calls.append(("push", message))
        if self.push_fails_at == len(self.pushes):
            raise GitError("git push failed (exit 1): remote said no")
        self.pushes.append(message)
        self.pushed_files.append(sorted(self.files))
        self.committed = json.loads(json.dumps(self.files))


ENTRIES = {
    "syft": {"id": "syft", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": sha(SYFT)}},
    "gl": {"id": "gl", "ecosystem": "oci", "verification": {"method": "digest"}},
    "alma": {"id": "alma", "ecosystem": "rpm",
             "verification": {"method": "gpg", "gpg_fingerprint": "AB" * 20}},
    "ocp-mirror": {"id": "ocp-mirror", "ecosystem": "ocp", "verification": {"method": "digest"}},
}
MANIFEST = b'{"schemaVersion": 2}'
MANIFEST_DIGEST = "sha256:" + sha(MANIFEST)


def raw_drop(name="drop-20261125-91-raw", data=SYFT):
    return build_drop(name, {"content/raw/syft/syft.tgz": data},
                      {"raw/syft": {"ecosystem": "raw", "product_id": "syft",
                                    "drop_path": "content/raw/syft/syft.tgz"}})


def oci_drop(name="drop-20261125-92-oci"):
    return build_drop(name, {}, {"oci/gl": {"ecosystem": "oci", "product_id": "gl", "drop_path": "images/gl"}},
                      images={"images/gl": [{"platform": "linux/amd64", "digest": MANIFEST_DIGEST, "tag": "1"}]})


def rpm_drop(name="drop-20261125-93-rpm"):
    return build_drop(name, {"content/rpm/alma/pkg-1.rpm": b"an rpm"},
                      {"rpm/alma": {"ecosystem": "rpm", "product_id": "alma", "nevra": "pkg-1",
                                    "drop_path": "content/rpm/alma"}})


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.nexus = FakeNexus()
        self.sums = {}
        self.tools = FakeTools()
        self.registry = FakeRegistry({MANIFEST_DIGEST: MANIFEST})
        self.branch = FakeBranch()
        self.scanning = FakeScanning()
        self.entries = dict(ENTRIES)
        self.made = 0
        self.analysing = None  # a FakeAnalysing, for the tests of the SBOM and scan pass
        self.art = os.path.join(self.tmp, "artifacts")

    def use_analysis(self):
        """Give the run the SBOM and scan pass. A drop with an image or an RPM is a fault without it."""
        self.root = os.path.join(self.tmp, "job")
        os.makedirs(self.root, exist_ok=True)
        self.analysing = FakeAnalysing(self.root)

    def add(self, drop_nexus_sums, name):
        nexus, ssha = drop_nexus_sums
        self.nexus.files.update(nexus.files)
        self.sums[name] = ssha

    def ctx_factory(self):
        self.made += 1
        work = os.path.join(self.tmp, "work-%d" % self.made)
        os.mkdir(work)
        return checks.Ctx(self.nexus, self.tools, self.registry, work, None, self.scanning, self.analysing)

    def ledger(self):
        return {n: {"status": "loaded", "sums_sha256": s} for n, s in self.sums.items()}

    def vet(self, name):
        return vd.vet_drop(name, self.ledger()[name], self.entries, self.ctx_factory, ENV, NOW, COMMIT)

    def verdict_files(self):
        """The verdict files on the branch. Each drop's records are in `branch.files` too."""
        return sorted(k for k in self.branch.files if k.startswith("vetting/"))

    def run_names(self, names, dry=False, validate=VALIDATE, cfg=None, env=None, prior=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vd.run(names, self.ledger(), self.entries, COMMIT, self.branch, self.ctx_factory, env or ENV, NOW,
                        cfg or vd.Config(dry_run=dry), validate=validate, pipeline=PIPELINE,
                        analyse=self.analysing, artifacts_root=self.art if self.analysing else None, tmp=self.tmp, prior=prior)
        return rc, out.getvalue().splitlines()


class VerdictFileTests(Base):
    def test_raw_drop_verdict_file_fields(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        v = self.vet("drop-20261125-91-raw")
        self.assertEqual(set(v), {"schema", "drop", "vetted_at", "pipeline_url", "catalog_commit", "tools",
                                  "tools_image", "drop_check", "scan_db", "items", "summary"})
        self.assertEqual((v["schema"], v["drop"]), (1, "drop-20261125-91-raw"))
        self.assertEqual(v["vetted_at"], "2026-11-25T03:00:00Z")
        self.assertEqual(v["pipeline_url"], ENV["CI_PIPELINE_URL"])
        self.assertEqual(v["catalog_commit"], COMMIT)
        self.assertEqual(v["tools"], [{"name": "git", "version": "2.47.0"}])
        self.assertEqual(v["tools_image"], ENV["VET_TOOLS_IMAGE"])
        self.assertEqual(v["drop_check"], {"result": "passed"})
        self.assertEqual(v["summary"], {"passed": 1, "rejected": 0, "not-checkable": 0})
        (item,) = v["items"]
        self.assertEqual(set(item), {"path", "kind", "sha256", "product_id", "record_path", "checks",
                                     "verdict", "code", "catalog_match", "notes", "subjects", "records"})
        self.assertEqual((item["path"], item["kind"], item["sha256"], item["product_id"]),
                         ("content/raw/syft/syft.tgz", "file", sha(SYFT), "syft"))
        self.assertEqual(item["record_path"], "records/raw/syft.json")
        self.assertEqual((item["verdict"], item["code"], item["notes"]), ("passed", None, []))
        self.assertEqual([c["name"] for c in item["checks"]], ["malware-scan", "sha256", "catalog-match"])
        self.assertEqual(os.listdir(os.path.join(self.tmp, "work-1")) if os.path.isdir(
            os.path.join(self.tmp, "work-1")) else [], [])

    def test_items_carry_catalog_match(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        (item,) = self.vet("drop-20261125-91-raw")["items"]
        self.assertEqual(item["catalog_match"], {"entry": "syft", "by": "sha256", "value": sha(SYFT)})
        self.assertEqual(item["checks"][-1]["name"], "catalog-match")
        self.assertNotIn("match", item["checks"][-1])

    def test_one_stray_item_leaves_the_rest(self):
        alone = "drop-20261125-91-raw"
        self.add(raw_drop(alone), alone)
        base = self.vet(alone)
        name = "drop-20261125-96-raw"
        self.add(build_drop(name, {"content/raw/syft/syft.tgz": SYFT, "content/raw/x/f": b"stray"},
                            {"raw/syft": {"ecosystem": "raw", "product_id": "syft",
                                          "drop_path": "content/raw/syft/syft.tgz"},
                             "raw/x": {"ecosystem": "raw", "product_id": "not-a-product",
                                       "drop_path": "content/raw/x/f"}}), name)
        v = self.vet(name)
        stray = next(i for i in v["items"] if i["product_id"] == "not-a-product")
        good = next(i for i in v["items"] if i["product_id"] == "syft")
        self.assertEqual((stray["verdict"], stray["code"]), ("rejected", "NOT_IN_CATALOG"))
        self.assertIsNone(stray["catalog_match"])
        # The record paths hold the drop's name, so they differ between the two drops. The rest must not.
        self.assertEqual(dict(good, records=None), dict(base["items"][0], records=None))
        self.assertEqual(len(good["records"]), 1)
        self.assertEqual(v["summary"], {"passed": 1, "rejected": 1, "not-checkable": 0})

    def vet_with(self, name, entries, tools=None):
        self.tools = tools or self.tools
        return vd.vet_drop(name, self.ledger()[name], entries, self.ctx_factory, ENV, NOW, COMMIT)

    def test_catalog_match_is_null_when_another_check_rejects_the_item(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.scanning.found = {"content/raw/syft/syft.tgz"}
        (item,) = self.vet("drop-20261125-91-raw")["items"]
        self.assertEqual((item["verdict"], item["code"]), ("rejected", "MALWARE_FOUND"))
        self.assertEqual(item["checks"][-1]["name"], "catalog-match")
        self.assertEqual(item["checks"][-1]["result"], "passed")  # the check itself is unchanged
        self.assertIsNone(item["catalog_match"])

    def test_catalog_match_is_null_for_a_repomd_with_a_bad_signature(self):
        import test_check_rpm as rpmt

        class RpmTools(rpmt.FakeTools):
            def versions(self):
                return [{"name": "git", "version": "2.47.0"}]

        name = "drop-20261125-97-rpm"
        content = {rpmt.REPOMD: b"<repomd/>", rpmt.ASC: b"sig"}
        records = {"rpm/repomd": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd",
                                  "drop_path": rpmt.REPOMD},
                   "rpm/asc": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd-signature",
                               "drop_path": rpmt.ASC},
                   "rpm/p--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                      "product_id": "p", "drop_path": "evidence/rpm/p/gpg-key.asc"}}
        self.add(build_drop(name, content, records, evidence={"evidence/rpm/p/gpg-key.asc": b"KEY"}), name)
        tools = RpmTools(colons=rpmt.REPO_COLONS, verify=rpmt.fixture("gpg", "verify-badsig.txt"))
        v = self.vet_with(name, {"p": rpmt.REPO_ENTRY}, tools)
        self.assertEqual(len(v["items"]), 2)
        for item in v["items"]:
            self.assertEqual((item["verdict"], item["code"]), ("rejected", "SIGNATURE_INVALID"), item["path"])
            last = item["checks"][-1]
            self.assertEqual((last["name"], last["result"]), ("catalog-match", "passed"))
            self.assertIsNone(item["catalog_match"], item["path"])

    def test_catalog_match_is_kept_for_a_not_checkable_item(self):
        name = "drop-20261125-98-raw"
        entry = {"id": "sup", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": sha(b"x")},
                 "source": {"checksums_url": "https://h/sup_checksums.txt"}}
        self.add(build_drop(name, {"content/raw/sup/sup_checksums.txt": b"sums"},
                            {"raw/sup": {"ecosystem": "raw", "product_id": "sup", "metadata_type": "checksums",
                                         "drop_path": "content/raw/sup/sup_checksums.txt"}}), name)
        (item,) = self.vet_with(name, {"sup": entry})["items"]
        self.assertEqual((item["verdict"], item["code"]), ("not-checkable", "SUPPORTING_FILE"))
        self.assertEqual(item["catalog_match"], {"entry": "sup", "by": "file-name", "value": "sup_checksums.txt"})

    def test_tonight_shape(self):
        for name, drop in (("drop-20261125-91-raw", raw_drop()), ("drop-20261125-92-oci", oci_drop()),
                           ("drop-20261125-93-rpm", rpm_drop())):
            self.add(drop, name)
        raw, oci, rpm = (self.vet(n) for n in sorted(self.sums))
        self.assertEqual(raw["summary"], {"passed": 1, "rejected": 0, "not-checkable": 0})
        for v in (oci, rpm):
            self.assertEqual(v["summary"], {"passed": 0, "rejected": 0, "not-checkable": 1})
            (item,) = v["items"]
            self.assertEqual((item["verdict"], item["code"]), ("not-checkable", "NO_EVIDENCE"))

    def test_rejected_file_stays(self):
        self.add(raw_drop(data=b"swapped bytes"), "drop-20261125-91-raw")
        for attr in ("put", "delete", "upload", "assets"):
            self.assertFalse(hasattr(self.nexus, attr))
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 0)
        v = self.branch.files["vetting/drop-20261125-91-raw.json"]
        self.assertEqual(v["items"][0]["verdict"], "rejected")
        self.assertEqual(v["items"][0]["code"], "HASH_MISMATCH")
        self.assertIn("OK drop-20261125-91-raw vetted 0 passed, 1 rejected, 0 not-checkable", lines)

    def test_map_changed_writes_failed_drop_check(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.sums["drop-20261125-91-raw"] = "0" * 64
        v = self.vet("drop-20261125-91-raw")
        self.assertEqual(v["drop_check"]["result"], "failed")
        self.assertEqual(v["drop_check"]["code"], "MAP_CHANGED")
        self.assertEqual(v["drop_check"]["paths"], ["SHA256SUMS"])
        self.assertTrue(v["drop_check"]["message"])
        self.assertEqual(v["items"], [])
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 0)
        self.assertIn("vetting/drop-20261125-91-raw.json", self.branch.files)

    def test_ocp_item_verdict_file_carries_both_notes(self):
        name = "drop-20261125-94-ocp"
        self.add(build_drop(name, {"content/ocp/mirror/a.tar": b"archive"},
                            {"ocp/mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror",
                                            "drop_path": "content/ocp/mirror"}}), name)
        ok = Check("archive", "passed", None, "fine")
        with mock.patch.object(checks, "check_group",
                               side_effect=lambda pid, items, entries, ctx: {i.path: [ok] for i in items}):
            v = self.vet(name)
        (item,) = v["items"]
        self.assertEqual(item["kind"], "ocp")
        self.assertEqual(item["notes"], list(check_ocp.NOTES))
        self.assertEqual(len(item["notes"]), 2)
        self.assertEqual(item["verdict"], "passed")


class FaultTests(Base):
    def test_nexus_fault_mid_drop_no_verdict_next_drop_runs_exit_1(self):
        self.add(raw_drop("drop-20261125-91-raw", b"x"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        self.nexus.fail_download = {"sha256/%s/syft.tgz" % sha(b"x")}
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-92-raw.json"])
        self.assertTrue(any(l.startswith("ERROR NEXUS drop-20261125-91-raw ") for l in lines))
        self.assertTrue(any(l.startswith("OK drop-20261125-92-raw vetted 1 passed") for l in lines))
        self.assertTrue(lines[-1].startswith("SUMMARY"))

    def test_tool_fault_no_verdict(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.tools = FakeTools(fail=True)
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 1)
        self.assertEqual(self.branch.files, {})
        self.assertTrue(any(l.startswith("ERROR TOOL drop-20261125-91-raw ") for l in lines))

    def test_no_sums_is_a_clear_fault(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        del self.nexus.files["drops/drop-20261125-91-raw/SHA256SUMS"]
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 1)
        self.assertEqual(self.branch.files, {})
        self.assertTrue(any(l.startswith("ERROR NO_SUMS drop-20261125-91-raw ") for l in lines))

    def test_a_bug_in_one_drop_is_logged_without_its_text_and_the_next_drop_runs(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        real = checks.check_group
        calls = []

        def boom(pid, items, entries, ctx):
            calls.append(items[0].path)
            if len(calls) == 1:
                raise TypeError("unhashable type from the DMZ" + FORGED)
            return real(pid, items, entries, ctx)

        with mock.patch.object(checks, "check_group", side_effect=boom):
            rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG drop-20261125-91-raw TypeError", lines)
        self.assertFalse(any("unhashable" in l or "DMZ" in l for l in lines), "no exception text")
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-92-raw.json"])  # no verdict for 91
        self.assertTrue(any(l.startswith("OK drop-20261125-92-raw vetted 1 passed") for l in lines))
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "work-1")), "the workdir is removed")
        # The drop is still unvetted, so the next run picks it again.
        vetted = {k[len("vetting/"):-len(".json")] for k in self.verdict_files()}
        self.assertEqual(vd.select(self.ledger(), vetted, vd.Config()), ["drop-20261125-91-raw"])

    def test_a_bug_is_also_caught_in_a_dry_run(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        with mock.patch.object(checks, "check_group", side_effect=KeyError("secret")):
            rc, lines = self.run_names(["drop-20261125-91-raw"], dry=True)
        self.assertEqual(rc, 1)
        self.assertEqual(lines[0], "ERROR BUG drop-20261125-91-raw KeyError")
        self.assertFalse(any("secret" in l for l in lines))

    def test_unhashable_product_id_in_a_record_is_rejected_not_a_crash(self):
        name = "drop-20261125-95-raw"
        self.add(build_drop(name, {"content/raw/x/f": b"a"},
                            {"raw/x": {"ecosystem": "raw", "product_id": ["x"], "drop_path": "content/raw/x/f"}}), name)
        rc, lines = self.run_names([name])
        self.assertEqual(rc, 0)
        (item,) = self.branch.files["vetting/%s.json" % name]["items"]
        self.assertEqual((item["product_id"], item["verdict"], item["code"]), (None, "rejected", "NOT_IN_CATALOG"))

    def test_unhashable_metadata_type_in_a_record_is_rejected_not_a_crash(self):
        # The role is a label from the DMZ. As a list it is no role, and must not reach a dict lookup.
        for bad in (["checksums"], {"a": 1}):
            with self.subTest(bad=bad):
                name = "drop-20261125-96-raw"
                self.add(build_drop(name, {"content/raw/syft/f": b"a"},
                                    {"raw/syft": {"ecosystem": "raw", "product_id": "syft", "metadata_type": bad,
                                                  "drop_path": "content/raw/syft/f"}}), name)
                rc, lines = self.run_names([name])
                self.assertEqual((rc, lines[-1]), (0, "SUMMARY 1 drops vetted, 0 failed"))
                (item,) = self.branch.files["vetting/%s.json" % name]["items"]
                self.assertEqual((item["verdict"], item["code"]), ("rejected", "NOT_IN_CATALOG"))

    def test_disk_fault_is_no_space(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        with mock.patch.object(checks, "check_group", side_effect=OSError("NO_SPACE need 9 bytes, 1 free")):
            rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SPACE drop-20261125-91-raw need 9 bytes, 1 free", lines)

    def test_local_write_failure_is_a_per_drop_fault(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        real = self.branch.write_json

        def write(rel, obj):
            if "91" in rel:
                self.branch.files[rel] = "partial"  # a half-written file, as a full disk leaves it
                raise OSError(28, "No space left on device")
            real(rel, obj)

        self.branch.write_json = write
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-92-raw.json"])
        self.assertEqual(len(self.branch.pushes), 1)
        self.assertEqual([[k for k in f if k.startswith("vetting/")] for f in self.branch.pushed_files],
                         [["vetting/drop-20261125-92-raw.json"]])
        self.assertFalse([k for f in self.branch.pushed_files for k in f if k.startswith("records/")
                          and "-91-" in k], "no record of the failed drop was pushed")
        # The failed drop has no verdict file, so the next run still selects it.
        vetted = {k[len("vetting/"):-len(".json")] for k in self.verdict_files()}
        self.assertEqual(vd.select(self.ledger(), vetted, vd.Config()), ["drop-20261125-91-raw"])
        self.assertTrue(any(l.startswith("ERROR NO_SPACE drop-20261125-91-raw ") for l in lines))
        self.assertFalse(any(l.startswith("ERROR LEDGER") for l in lines))
        self.assertTrue(any(l.startswith("OK drop-20261125-92-raw ") for l in lines))

    def test_push_failure_stops_run(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        self.branch = FakeBranch(push_fails_at=0)
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertEqual(self.branch.pushes, [])
        self.assertTrue(any(l.startswith("ERROR LEDGER drop-20261125-91-raw ") for l in lines))
        self.assertEqual(self.made, 1)  # the second drop was never started
        self.assertTrue(lines[-1].startswith("SUMMARY stopped"))

    def test_injected_newline_in_record_cannot_forge_ok_line(self):
        self.use_analysis()
        self.add(raw_drop("drop-20261125-91-raw", b"x"), "drop-20261125-91-raw")
        self.nexus.fail_download = {"sha256/%s/syft.tgz" % sha(b"x")}
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 1)
        self.assertFalse(any(l.startswith("OK ") for l in lines))
        # A newline in an image path (index.json keys are not listed in SHA256SUMS) is cleaned in PLAN lines.
        evil = "images/gl" + FORGED
        name = "drop-20261125-92-oci"
        self.add(build_drop(name, {}, {"oci/gl": {"ecosystem": "oci", "product_id": "gl", "drop_path": evil}},
                            images={evil: [{"platform": "linux/amd64", "digest": MANIFEST_DIGEST}]}), name)
        rc, lines = self.run_names([name], dry=True)
        self.assertFalse(any(l.startswith("OK ") for l in lines))
        self.assertTrue(any(l.startswith("PLAN %s images/gl OK drop-20261125-99-raw" % name) for l in lines))


class ScanTests(Base):
    """The scan pass in the run: its check goes first, its database is recorded, its faults are faults."""

    def test_scan_check_is_first_and_scan_db_recorded(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(oci_drop(), "drop-20261125-92-oci")
        for name in sorted(self.sums):
            v = self.vet(name)
            self.assertTrue(v["items"])
            for item in v["items"]:
                self.assertEqual(item["checks"][0]["name"], "malware-scan")
            self.assertEqual(v["scan_db"]["feed_drop"], FAKE_DB.feed_drop)
            self.assertEqual(v["scan_db"]["age_days"], 4)  # vetted 2026-11-25, daily built 2026-11-21
            self.assertEqual(self.scanning.noted[-1][0], name)
        self.assertEqual(self.scanning.calls, sorted(self.sums))

    def test_waived_check_reaches_the_verdict_and_a_valid_record(self):
        name, path = "drop-20261125-91-raw", "content/raw/syft/syft.tgz"
        waived = [{"signature": "S9-Test-Signature.UNOFFICIAL", "file": path,
                   "reason": "A rule text in the product's own rules, reviewed by Taylor."}]
        self.add(raw_drop(), name)
        self.scanning.waived = {path: waived}
        v = self.vet(name)
        (item,) = v["items"]
        scan_check = item["checks"][0]
        self.assertEqual((scan_check["name"], scan_check["result"], scan_check["code"]), ("malware-scan", "passed", None))
        self.assertEqual(scan_check["waived"], waived)
        self.assertEqual((item["verdict"], item["code"]), ("passed", None))
        recs = records.build(v, PIPELINE)
        self.assertTrue(recs)
        for _, rec in recs:
            VALIDATE(rec)
            self.assertEqual(rec["checks"][0]["waived"], waived)
        json.dumps(v)  # the verdict stays plain JSON

    def test_check_without_waived_has_four_keys(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        (item,) = self.vet("drop-20261125-91-raw")["items"]
        for c in item["checks"]:
            self.assertEqual(set(c), {"name", "result", "code", "detail"})

    def test_the_verdict_is_told_to_the_picker_even_in_a_dry_run(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        rc, lines = self.run_names(["drop-20261125-91-raw"], dry=True)
        self.assertEqual(rc, 0)
        self.assertEqual(self.scanning.calls, ["drop-20261125-91-raw"])  # a dry run scans too
        (drop, verdict), = self.scanning.noted
        self.assertEqual((drop, verdict["scan_db"]["feed_drop"]), ("drop-20261125-91-raw", FAKE_DB.feed_drop))
        self.assertEqual(self.branch.files, {})

    def test_detection_rejects_a_not_in_catalog_item(self):
        name = "drop-20261125-95-raw"
        self.add(build_drop(name, {"content/raw/x/f": b"a"},
                            {"raw/x": {"ecosystem": "raw", "product_id": "nobody", "drop_path": "content/raw/x/f"}}), name)
        self.scanning.found = {"content/raw/x/f"}
        (item,) = self.vet(name)["items"]
        self.assertEqual((item["verdict"], item["code"]), ("rejected", "MALWARE_FOUND"))
        self.assertEqual([c["code"] for c in item["checks"]], ["MALWARE_FOUND", "NOT_IN_CATALOG"])

    def test_detection_code_wins_over_hash_mismatch(self):
        self.add(raw_drop(data=b"swapped bytes"), "drop-20261125-91-raw")
        self.scanning.found = {"content/raw/syft/syft.tgz"}
        (item,) = self.vet("drop-20261125-91-raw")["items"]
        self.assertEqual((item["verdict"], item["code"]), ("rejected", "MALWARE_FOUND"))
        self.assertEqual([c["code"] for c in item["checks"]][:-1], ["MALWARE_FOUND", "HASH_MISMATCH"])

    def test_no_scan_db_is_a_fault_and_the_next_drop_runs(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        self.scanning.raises["drop-20261125-91-raw"] = NoScanDb("no vetted ClamAV database yet; the drop waits")
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SCAN_DB drop-20261125-91-raw no vetted ClamAV database yet; the drop waits", lines)
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-92-raw.json"])
        self.assertTrue(any(l.startswith("OK drop-20261125-92-raw vetted 1 passed") for l in lines))
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "work-1")), "the workdir is removed")

    def test_no_memory_is_a_fault(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        self.scanning.raises["drop-20261125-91-raw"] = NoMemory("only 900 MB free; clamscan needs 1200")
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_MEMORY drop-20261125-91-raw only 900 MB free; clamscan needs 1200", lines)
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-92-raw.json"])
        self.assertFalse(any(l.startswith("ERROR TOOL") for l in lines))

    def test_a_scan_fault_text_cannot_forge_an_ok_line(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.scanning.raises["drop-20261125-91-raw"] = NoScanDb("gone" + FORGED)
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertEqual(rc, 1)
        self.assertFalse(any(l.startswith("OK ") for l in lines))

    def test_failed_drop_check_has_no_scan_db(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.sums["drop-20261125-91-raw"] = "0" * 64
        v = self.vet("drop-20261125-91-raw")
        self.assertEqual(v["drop_check"]["result"], "failed")
        self.assertNotIn("scan_db", v)
        self.assertEqual((v["items"], self.scanning.calls, self.scanning.noted), ([], [], []))

    def test_no_scanner_configured_is_a_tool_fault(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.scanning = None
        with self.assertRaises(ToolError) as cm:
            self.vet("drop-20261125-91-raw")
        self.assertEqual(str(cm.exception), "no scanner is configured")

    def test_scandb_line_per_drop(self):
        self.use_analysis()
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(oci_drop(), "drop-20261125-92-oci")
        rc, lines = self.run_names(sorted(self.sums), dry=True)
        self.assertEqual(rc, 0)
        self.assertEqual([l for l in lines if l.startswith("SCANDB")],
                         ["SCANDB drop-20261125-91-raw drop-20261120-5-feed daily 28191, 4 days",
                          "SCANDB drop-20261125-92-oci drop-20261120-5-feed daily 28191, 4 days"])
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertIn("SCANDB drop-20261125-91-raw drop-20261120-5-feed daily 28191, 4 days", lines)

    def test_no_scandb_line_for_a_failed_drop_check(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.sums["drop-20261125-91-raw"] = "0" * 64
        rc, lines = self.run_names(["drop-20261125-91-raw"])
        self.assertFalse(any(l.startswith("SCANDB") for l in lines))

    def test_memory_line_comes_once_before_the_first_drop(self):
        self.add(raw_drop("drop-20261125-91-raw"), "drop-20261125-91-raw")
        self.add(raw_drop("drop-20261125-92-raw"), "drop-20261125-92-raw")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            vd.run(sorted(self.sums), self.ledger(), ENTRIES, COMMIT, self.branch, self.ctx_factory, ENV, NOW,
                   vd.Config(), memory_line=lambda: "INFO memory cap 1400 MB, available 1300 MB",
                   validate=VALIDATE, pipeline=PIPELINE)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "INFO memory cap 1400 MB, available 1300 MB")
        self.assertEqual(sum(l.startswith("INFO memory cap") for l in lines), 1)
        self.assertTrue(lines[1].startswith("SCANDB"))

    def test_no_memory_line_when_there_is_nothing_to_vet(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            vd.run([], {}, ENTRIES, COMMIT, self.branch, self.ctx_factory, ENV, NOW, vd.Config(),
                   memory_line=lambda: "INFO memory cap none MB, available 1 MB",
                   validate=VALIDATE, pipeline=PIPELINE)
        self.assertEqual(out.getvalue().splitlines(), ["SUMMARY 0 drops vetted, 0 failed"])


class MemoryLineTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.meminfo = os.path.join(d.name, "meminfo")
        with open(self.meminfo, "w") as f:
            f.write("MemTotal: 4000000 kB\nMemAvailable: 3145728 kB\n")  # 3072 MB

    def put(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def test_no_cgroup_cap(self):
        self.assertEqual(vd.memory_line(self.meminfo, self.dir), "INFO memory cap none MB, available 3072 MB")

    def test_max_means_none(self):
        self.put("memory.max", "max\n")
        self.assertEqual(vd.memory_line(self.meminfo, self.dir), "INFO memory cap none MB, available 3072 MB")

    def test_a_cap_is_shown_in_mb_and_room_counts_the_cache(self):
        self.put("memory.max", str(1400 * 1048576) + "\n")
        self.put("memory.current", str(1000 * 1048576) + "\n")
        self.put("memory.stat", "anon 1\nfile %d\n" % (900 * 1048576))
        self.assertEqual(vd.memory_line(self.meminfo, self.dir), "INFO memory cap 1400 MB, available 1300 MB")


class FaultLineTests(unittest.TestCase):
    def test_the_two_scan_faults_have_their_own_codes(self):
        self.assertEqual(vd._fault_line("d", NoScanDb("none yet")), "ERROR NO_SCAN_DB d none yet")
        self.assertEqual(vd._fault_line("d", NoMemory("too small")), "ERROR NO_MEMORY d too small")
        self.assertEqual(vd._fault_line("d", ToolError("x")), "ERROR TOOL d x")


class DryRunTests(Base):
    def test_dry_run_writes_nothing_prints_plan(self):
        self.use_analysis()
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(oci_drop(), "drop-20261125-92-oci")
        rc, lines = self.run_names(sorted(self.sums), dry=True)
        self.assertEqual(rc, 0)
        self.assertEqual((self.branch.files, self.branch.pushes), ({}, []))
        self.assertIn("PLAN drop-20261125-91-raw content/raw/syft/syft.tgz passed -", lines)
        self.assertIn("PLAN drop-20261125-92-oci images/gl not-checkable NO_EVIDENCE", lines)
        self.assertFalse(any(l.startswith("OK ") for l in lines))
        self.assertTrue(lines[-1].startswith("SUMMARY dry run"))


class MissingConfigTests(Base):
    """No analysis config (VET_ANALYSE_MIN_MB, VET_EL_DISTRO) and a drop named raw, feed or OpenShift.

    The DMZ picks a drop's name, so the name can not tell the run that the drop has no image or RPM.
    """

    RAW, ODD, ODD_RPM = "drop-20261125-91-raw", "drop-20261125-95-raw", "drop-20261125-96-raw"

    def test_image_in_raw_named_drop_without_config_is_bad_config(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(oci_drop(self.ODD), self.ODD)
        self.assertIsNone(self.analysing)
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1, lines)
        (bad,) = [l for l in lines if l.startswith("ERROR BAD_CONFIG")]
        self.assertTrue(bad.startswith("ERROR BAD_CONFIG %s " % self.ODD), bad)
        self.assertIn("VET_ANALYSE_MIN_MB", bad)
        self.assertIn("an image or an RPM", bad)
        self.assertEqual(self.verdict_files(), ["vetting/%s.json" % self.RAW])  # no verdict for the odd drop
        self.assertFalse([k for k in self.branch.files if self.ODD in k])
        self.assertIn("OK %s vetted 1 passed, 0 rejected, 0 not-checkable" % self.RAW, lines)  # the other drop carries on
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")

    def test_rpm_in_raw_named_drop_without_config_is_bad_config(self):
        self.add(rpm_drop(self.ODD_RPM), self.ODD_RPM)
        rc, lines = self.run_names([self.ODD_RPM])
        self.assertEqual(rc, 1, lines)
        self.assertTrue(any(l.startswith("ERROR BAD_CONFIG %s " % self.ODD_RPM) for l in lines), lines)
        self.assertEqual(self.verdict_files(), [])

    def test_it_is_a_fault_in_a_dry_run_too(self):
        self.add(oci_drop(self.ODD), self.ODD)
        rc, lines = self.run_names([self.ODD], dry=True)
        self.assertEqual(rc, 1, lines)
        self.assertTrue(any(l.startswith("ERROR BAD_CONFIG %s " % self.ODD) for l in lines), lines)

    def test_a_raw_file_alone_needs_no_config(self):
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_names([self.RAW])
        self.assertEqual(rc, 0, lines)
        self.assertFalse([l for l in lines if "BAD_CONFIG" in l])

    def test_the_log_line_names_no_path(self):
        self.add(oci_drop(self.ODD), self.ODD)
        _, lines = self.run_names([self.ODD])
        self.assertNotIn(self.tmp, "\n".join(lines))


class RecordRunTests(Base):
    """The run writes a vetting record per file with each verdict, in one commit (P1-F4-S4)."""

    RAW = "drop-20261125-91-raw"
    RAW2 = "drop-20261125-92-raw"

    @staticmethod
    def raw_record_path(drop):
        return records.path_for(drop, {"sha256": sha(SYFT), "drop_path": "content/raw/syft/syft.tgz"})

    def seed(self, drop, hexd="a" * 64):
        """An old record of `drop` already on the branch, as an earlier vetting left it."""
        path = "records/sha256/%s/%s/%s/%s.json" % (hexd[:2], hexd, drop, "1" * 16)
        self.branch.files[path] = {"old": True}
        self.branch.committed = json.loads(json.dumps(self.branch.files))
        return path

    def test_raw_drop_writes_verdict_and_one_record_per_file_in_one_commit(self):
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_names([self.RAW])
        self.assertEqual(rc, 0)
        verdict_path, rec_path = "vetting/%s.json" % self.RAW, self.raw_record_path(self.RAW)
        self.assertEqual(self.branch.calls, [
            ("clear", self.RAW), ("write", verdict_path), ("write", rec_path),
            ("push", "vetting: %s 1 passed, 0 rejected, 0 not-checkable, 1 records" % self.RAW)])
        self.assertEqual(self.branch.pushed_files, [sorted([verdict_path, rec_path])])
        rec = self.branch.files[rec_path]
        self.assertEqual((rec["drop"], rec["verdict"], rec["catalog_commit"]), (self.RAW, "passed", COMMIT))
        self.assertEqual(rec["subject"], {"kind": "file", "sha256": sha(SYFT), "drop_path": "content/raw/syft/syft.tgz",
                                          "item_path": "content/raw/syft/syft.tgz"})
        self.assertEqual(rec["pipeline"], PIPELINE)
        self.assertEqual(rec["product_id"], "syft")
        VALIDATE(rec)

    def test_verdict_items_list_subjects_and_record_paths(self):
        for name, drop in ((self.RAW, raw_drop(self.RAW)), ("drop-20261125-92-oci", oci_drop())):
            self.add(drop, name)
        raw = self.vet(self.RAW)
        (item,) = raw["items"]
        self.assertEqual(item["subjects"], [{"kind": "file", "sha256": sha(SYFT),
                                             "drop_path": "content/raw/syft/syft.tgz"}])
        self.assertEqual(item["records"], [self.raw_record_path(self.RAW)])
        oci = self.vet("drop-20261125-92-oci")
        (item,) = oci["items"]
        (subject,) = item["subjects"]
        self.assertEqual(subject, {"kind": "image", "sha256": sha(MANIFEST), "drop_path": "images/gl",
                                   "platform": "linux/amd64"})
        self.assertEqual(item["records"], [records.path_for("drop-20261125-92-oci", subject)])
        self.assertEqual(raw["schema"], 1)
        json.dumps(raw)  # it must go to a file as it is

    def test_every_fixture_drop_builds_valid_records(self):
        self.use_analysis()
        ocp = "drop-20261125-94-ocp"
        data = tar_bytes(good_members())
        self.entries["ocp-mirror"] = dict(ocp_entry(), id="ocp-mirror")
        self.add(build_drop(ocp, {"content/ocp/ocp-mirror/mirror_00.tar": data},
                            {"ocp/ocp-mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror",
                                                "drop_path": "content/ocp/ocp-mirror"}}), ocp)
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(oci_drop(), "drop-20261125-92-oci")
        self.add(rpm_drop(), "drop-20261125-93-rpm")
        names = sorted(self.sums)
        rc, lines = self.run_names(names)
        self.assertEqual(rc, 0, lines)
        self.assertFalse(any(l.startswith("ERROR") for l in lines), lines)
        for name in names:
            (line,) = [l for l in lines if l.startswith("RECORDS %s " % name)]
            self.assertGreaterEqual(int(line.split()[2]), 1, line)
            verdict = self.branch.files["vetting/%s.json" % name]
            for item in verdict["items"]:
                for path in item["records"]:
                    VALIDATE(self.branch.files[path])
                    self.assertEqual(self.branch.files[path]["drop"], name)
        rec_paths = [k for k in self.branch.files if k.startswith("records/")]
        self.assertEqual(len(rec_paths), len(set(rec_paths)))
        archive = self.branch.files["vetting/%s.json" % ocp]["items"][0]["records"]
        self.assertEqual(self.branch.files[archive[0]]["subject"]["kind"], "ocp-archive")

    def test_ok_and_summary_lines_unchanged_and_records_line_follows(self):
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_names([self.RAW])
        ok = re.compile(r"^OK %s vetted [0-9]+ passed, [0-9]+ rejected, [0-9]+ not-checkable$" % self.RAW)
        at = next(n for n, l in enumerate(lines) if ok.match(l))
        self.assertEqual(lines[at], "OK %s vetted 1 passed, 0 rejected, 0 not-checkable" % self.RAW)
        self.assertEqual(lines[at + 1], "RECORDS %s 1" % self.RAW)
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed")

    def test_map_changed_writes_verdict_and_no_records(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.sums[self.RAW] = "0" * 64
        rc, lines = self.run_names([self.RAW])
        self.assertEqual(rc, 0)
        self.assertEqual(self.branch.calls, [
            ("clear", self.RAW), ("write", "vetting/%s.json" % self.RAW),
            ("push", "vetting: %s 0 passed, 0 rejected, 0 not-checkable, 0 records" % self.RAW)])
        self.assertIn("RECORDS %s 0" % self.RAW, lines)

    def test_revet_that_fails_map_removes_old_records(self):
        self.add(raw_drop(self.RAW), self.RAW)
        mine = self.seed(self.RAW)
        theirs = self.seed(self.RAW2, "b" * 64)
        self.sums[self.RAW] = "0" * 64  # the map no longer matches what the intake recorded
        rc, lines = self.run_names([self.RAW], cfg=vd.Config(again=self.RAW))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.branch.calls[0], ("clear", self.RAW))
        self.assertEqual(self.branch.calls[-1][0], "push")
        self.assertFalse([c for c in self.branch.calls if c[0] == "write" and c[1].startswith("records/")])
        self.assertNotIn(mine, self.branch.files)
        self.assertIn(theirs, self.branch.files)  # another drop's record is not touched
        self.assertNotIn(mine, self.branch.pushed_files[0])
        self.assertIn("vetting/%s.json" % self.RAW, self.branch.files)

    def test_record_invalid_is_bug_and_writes_nothing(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)

        def validate(rec):
            if rec["drop"] == self.RAW:
                raise records.RecordInvalid("$.subject", "required")

        rc, lines = self.run_names([self.RAW, self.RAW2], validate=validate)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG %s RecordInvalid at $.subject (required)" % self.RAW, lines)
        self.assertFalse([c for c in self.branch.calls if c[0] in ("write", "clear") and self.RAW in str(c)])
        self.assertTrue(any(l.startswith("OK %s vetted" % self.RAW2) for l in lines))
        self.assertEqual(self.verdict_files(), ["vetting/%s.json" % self.RAW2])
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")

    def test_failed_record_write_restores_and_is_per_drop_fault(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)
        old = self.seed(self.RAW)  # the re-vet cleared it; the restore must bring it back
        real = self.branch.write_json

        def write(rel, obj):
            if rel.startswith("records/") and self.RAW in rel:
                real(rel, obj)  # half the files of the drop are down when the disk fills
                raise OSError(28, "No space left on device")
            real(rel, obj)

        self.branch.write_json = write
        rc, lines = self.run_names([self.RAW, self.RAW2])
        self.assertEqual(rc, 1)
        self.assertEqual(self.branch.calls.count(("restore",)), 1)
        self.assertTrue(any(l.startswith("ERROR NO_SPACE %s " % self.RAW) for l in lines))
        self.assertFalse(any(l.startswith("ERROR LEDGER") for l in lines))
        self.assertEqual(self.verdict_files(), ["vetting/%s.json" % self.RAW2])
        self.assertIn(old, self.branch.files)
        self.assertFalse([k for k in self.branch.files if self.RAW + "/" in k and k != old])
        self.assertEqual(len(self.branch.pushes), 1)
        self.assertTrue(any(l.startswith("OK %s vetted" % self.RAW2) for l in lines))
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")

    def test_a_branch_that_refuses_a_name_is_a_bug_with_the_same_clean_up(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)
        real = self.branch.clear_records

        def clear(drop):
            if drop == self.RAW:
                raise ValueError("not a drop name: %r" % drop)
            return real(drop)

        self.branch.clear_records = clear
        rc, lines = self.run_names([self.RAW, self.RAW2])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG %s ValueError" % self.RAW, lines)
        self.assertEqual(self.branch.calls.count(("restore",)), 1)
        self.assertEqual(self.verdict_files(), ["vetting/%s.json" % self.RAW2])

    def test_a_git_fault_in_clear_records_is_an_ledger_error_and_stops_the_run(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)

        def clear(drop):
            raise GitError("git ls-files failed (exit 128): fatal: index file corrupt")

        self.branch.clear_records = clear
        rc, lines = self.run_names([self.RAW, self.RAW2])  # no traceback: run() returns
        self.assertEqual(rc, 1)
        self.assertIn("ERROR LEDGER %s git ls-files failed (exit 128): fatal: index file corrupt" % self.RAW,
                      lines)
        self.assertEqual(lines[-1], "SUMMARY stopped after 0 of 2 drops")
        self.assertEqual(self.made, 1)  # the second drop was never started
        self.assertEqual(self.branch.pushes, [])
        self.assertEqual(self.branch.files, {})  # nothing was written

    def test_a_failed_restore_stops_the_run(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)
        self.branch.restore_error = GitError("git checkout failed (exit 1): index locked")

        def write(rel, obj):
            raise OSError(28, "No space left on device")

        self.branch.write_json = write
        rc, lines = self.run_names([self.RAW, self.RAW2])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR LEDGER %s git checkout failed (exit 1): index locked" % self.RAW, lines)
        self.assertEqual(lines[-1], "SUMMARY stopped after 0 of 2 drops")
        self.assertEqual(self.made, 1)  # the second drop was never started
        self.assertEqual(self.branch.pushes, [])

    def test_two_records_for_one_path_is_a_bug_and_writes_nothing(self):
        self.add(raw_drop(self.RAW), self.RAW)
        twice = "records/sha256/aa/%s/%s/%s.json" % ("a" * 64, self.RAW, "b" * 16)
        with mock.patch.object(records, "build", return_value=[(twice, {}), (twice, {})]):
            rc, lines = self.run_names([self.RAW])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG %s DuplicateRecordPath" % self.RAW, lines)
        self.assertEqual(self.branch.calls, [])

    def test_a_failed_push_stops_the_run_so_its_commit_is_never_carried(self):
        for name in (self.RAW, self.RAW2):
            self.add(raw_drop(name), name)
        self.branch = FakeBranch(push_fails_at=0)
        rc, lines = self.run_names([self.RAW, self.RAW2])
        self.assertEqual(rc, 1)
        self.assertEqual(sum(c[0] == "push" for c in self.branch.calls), 1)  # one try, no second
        self.assertTrue(lines[-1].startswith("SUMMARY stopped"))

    def test_dry_run_builds_and_validates_but_writes_nothing(self):
        self.use_analysis()
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(oci_drop(), "drop-20261125-92-oci")
        rc, lines = self.run_names(sorted(self.sums), dry=True)
        self.assertEqual(rc, 0)
        self.assertEqual((self.branch.calls, self.branch.files), ([], {}))
        plan = lines.index("PLAN %s content/raw/syft/syft.tgz passed -" % self.RAW)
        self.assertEqual(lines[plan + 1:plan + 3], ["PLAN %s - analyse 0" % self.RAW, "PLAN %s - records 1" % self.RAW])
        self.assertIn("PLAN drop-20261125-92-oci - records 1", lines)
        self.assertFalse(any(l.startswith("RECORDS") for l in lines))

    def test_dry_run_checks_the_records_too(self):
        self.add(raw_drop(self.RAW), self.RAW)

        def validate(rec):
            raise records.RecordInvalid("$", "type")

        rc, lines = self.run_names([self.RAW], dry=True, validate=validate)
        self.assertEqual(rc, 1)
        self.assertEqual(lines[0], "ERROR BUG %s RecordInvalid at $ (type)" % self.RAW)

    def test_other_bugs_print_the_type_only(self):
        self.add(raw_drop(self.RAW), self.RAW)

        def validate(rec):
            raise KeyError("SECRETVALUE")

        rc, lines = self.run_names([self.RAW], dry=True, validate=validate)
        self.assertEqual(rc, 1)
        self.assertEqual(lines[0], "ERROR BUG %s KeyError" % self.RAW)
        self.assertFalse(any("SECRETVALUE" in l for l in lines))

    def test_a_real_schema_failure_names_the_field_and_no_value(self):
        self.add(raw_drop(self.RAW), self.RAW)

        def validate(rec):
            VALIDATE(dict(rec, verdict="SECRETVALUE"))

        rc, lines = self.run_names([self.RAW], dry=True, validate=validate)
        self.assertEqual(rc, 1)
        self.assertRegex(lines[0], r"^ERROR BUG %s RecordInvalid at \$\.[a-z_]+ \([a-z]+\)$" % self.RAW)
        self.assertFalse(any("SECRETVALUE" in l for l in lines))


class AnalysisRunTests(Base):
    """The SBOM and scan pass in the run: records, reports, log lines and clean-up (P1-F4-S5)."""

    RAW, OCI, RPM = "drop-20261125-91-raw", "drop-20261125-92-oci", "drop-20261125-93-rpm"
    IMG, PKG = sha(MANIFEST), sha(b"an rpm")

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "job")
        os.makedirs(self.root)
        self.analysing = FakeAnalysing(self.root)

    def add_all(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(oci_drop(self.OCI), self.OCI)
        self.add(rpm_drop(self.RPM), self.RPM)

    def record_of(self, drop, n=0):
        item = self.branch.files["vetting/%s.json" % drop]["items"][n]
        return self.branch.files[item["records"][0]]

    def art_file(self, rel):
        return os.path.join(self.art, *rel.split("/"))

    def everything(self, lines):
        """All the text the job published: the branch's files, the commit messages and the log."""
        return "\n".join([json.dumps(self.branch.files, sort_keys=True), "\n".join(self.branch.pushes),
                          "\n".join(lines)])

    def without_analysis(self, drop):
        kept, self.analysing = self.analysing, None
        try:
            return self.vet(drop)
        finally:
            self.analysing = kept

    # ---- what the record says ----

    def test_critical_finding_keeps_passed(self):
        self.analysing.analyse_all = True
        self.add(raw_drop(self.RAW), self.RAW)
        plain = self.without_analysis(self.RAW)
        rc, lines = self.run_names([self.RAW])
        self.assertEqual(rc, 0, lines)
        verdict = self.branch.files["vetting/%s.json" % self.RAW]
        (item,) = verdict["items"]
        self.assertEqual((item["verdict"], item["code"]), ("passed", None))
        self.assertEqual(verdict["summary"], {"passed": 1, "rejected": 0, "not-checkable": 0})
        self.assertEqual(item["analysis"][sha(SYFT)]["counts"]["CRITICAL"], 1)
        # Nothing but the analysis and the decision differs from the verdict of a run without the pass.
        self.assertEqual({k: v for k, v in item.items() if k not in ("analysis", "decision")}, plain["items"][0])
        self.assertEqual(verdict["summary"], plain["summary"])
        rec = self.record_of(self.RAW)
        self.assertEqual((rec["verdict"], rec["analysis"]["gated"][0]["severity"]), ("passed", "CRITICAL"))

    def test_record_has_analysis_and_reports(self):
        self.add(oci_drop(self.OCI), self.OCI)
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        rec = self.record_of(self.OCI)
        VALIDATE(rec)
        self.assertEqual(rec["analysis"]["status"], "ok")
        self.assertEqual(rec["analysis"]["vuln_db"], VULN_DB)
        self.assertEqual(rec["analysis"]["secrets_total"], 1)
        self.assertEqual([(r["kind"], r["location"]) for r in rec["reports"]],
                         [("sbom-spdx", "artifacts"), ("sbom-cyclonedx", "artifacts"), ("vuln-scan", "artifacts"),
                          ("secret-scan", "branch"), ("page", "branch")])
        for r in rec["reports"]:
            if r["location"] == "branch":
                data = self.branch.files[r["path"]].encode()
            else:
                with open(self.art_file(r["path"]), "rb") as f:
                    data = f.read()
            self.assertEqual(r["sha256"], sha(data), r["path"])
        page = "reports/%s/index.html" % self.OCI
        secrets = "reports/%s/%s/secrets.json" % (self.OCI, self.IMG)
        self.assertEqual(self.branch.calls, [
            ("clear", self.OCI), ("clear_reports", self.OCI), ("write", "vetting/%s.json" % self.OCI),
            ("write", self.verdict_item_record(self.OCI)), ("put", secrets), ("put", page),
            ("push", "vetting: %s 0 passed, 0 rejected, 1 not-checkable, 1 records" % self.OCI)])
        self.assertEqual(sorted(k for k in self.branch.files if k.startswith("reports/")), sorted([page, secrets]))
        # The gzipped files stay out of git: they are in the job's artifacts only.
        self.assertTrue(os.path.isfile(self.art_file("reports/%s/%s/spdx.json.gz" % (self.OCI, self.IMG))))
        self.assertFalse(any(k.endswith(".gz") for k in self.branch.files))

    def verdict_item_record(self, drop, n=0):
        return self.branch.files["vetting/%s.json" % drop]["items"][n]["records"][0]

    def test_record_validates_with_new_schema(self):
        self.add_all()
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        found = {}
        for name in sorted(self.sums):
            for item in self.branch.files["vetting/%s.json" % name]["items"]:
                for path in item["records"]:
                    rec = self.branch.files[path]
                    VALIDATE(rec)
                    found[name] = rec["analysis"]
        self.assertEqual({k: v["status"] for k, v in found.items()}, {self.RAW: "skipped", self.OCI: "ok", self.RPM: "ok"})
        self.assertEqual(found[self.RAW]["code"], "NOT_ANALYSED")
        self.assertNotIn("secrets", found[self.RPM])  # Trivy runs on images only
        self.assertIn("secrets", found[self.OCI])

    def test_job_never_writes_approval(self):
        # S7 writes `decision`. Only the promotion job (P1-F5-S1) ever writes `approval`.
        self.add_all()
        self.run_names(sorted(self.sums))
        self.assertTrue(self.branch.files)

        def keys(node):  # the value "approval" is a decision result; the key `approval` is a person's click
            if isinstance(node, dict):
                for k, v in node.items():
                    yield k
                    yield from keys(v)
            elif isinstance(node, list):
                for v in node:
                    yield from keys(v)

        for path, doc in self.branch.files.items():
            self.assertNotIn("approval", set(keys(doc)), path)

    def test_item_analysis_is_a_summary_keyed_by_subject(self):
        self.add(oci_drop(self.OCI), self.OCI)
        v = self.vet(self.OCI)
        (item,) = v["items"]
        self.assertEqual(list(item["analysis"]), [self.IMG])
        self.assertEqual(set(item["analysis"][self.IMG]), {"status", "code", "vuln_db", "coverage", "counts",
                                                           "truncated", "secrets_total", "secrets_truncated"})
        json.dumps(v)

    def test_gated_secrets_and_findings_stay_out_of_the_verdict(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.run_names([self.OCI])
        verdict = dict(self.branch.files["vetting/%s.json" % self.OCI])
        # The decision lists the gated findings by `id package version`, as the spec asks (AC5). So only the
        # decision may hold `CVE-2026-1`, `gated` and `findings`. Everything else on the verdict must stay as
        # small as it was: no full list, no secrets, no raw findings.
        outside = dict(verdict)
        outside["items"] = [{k: v for k, v in i.items() if k != "decision"} for i in verdict["items"]]
        outside_text = json.dumps(outside)
        for banned in ("gated", "CVE-2026-1", "findings"):
            self.assertNotIn(banned, outside_text)
        # No text from a secret or a non-gated finding may get in anywhere, the decision included.
        verdict_text = json.dumps(verdict)
        for banned in ("secrets\"", "aws-access-key-id", JOB_FINDING):
            self.assertNotIn(banned, verdict_text)
        self.assertIn("CVE-2026-1 bash 5.1", json.dumps([i["decision"] for i in verdict["items"]]))
        rec = self.record_of(self.OCI)
        self.assertEqual(rec["analysis"]["gated"][0]["id"], "CVE-2026-1")
        self.assertEqual(rec["analysis"]["secrets"][0]["rule_id"], "aws-access-key-id")
        self.assertNotIn(JOB_FINDING, json.dumps(rec))

    def test_the_pass_learns_the_verdict_for_the_next_drop(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.run_names([self.OCI])
        self.assertEqual([d for d, _ in self.analysing.noted], [self.OCI])

    def test_a_map_change_has_no_analysis_and_no_reports(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.sums[self.OCI] = "0" * 64
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.analysing.calls, [])
        self.assertEqual(self.branch.calls, [("clear", self.OCI), ("clear_reports", self.OCI),
                                             ("write", "vetting/%s.json" % self.OCI),
                                             ("push", "vetting: %s 0 passed, 0 rejected, 0 not-checkable, 0 records" % self.OCI)])
        self.assertFalse([l for l in lines if l.startswith("ANALYSIS") or l.startswith("VULNDB")])

    # ---- a re-vet ----

    def test_revet_clears_reports(self):
        self.add(oci_drop(self.OCI), self.OCI)
        old_page = "reports/%s/index.html" % self.OCI
        old_secrets = "reports/%s/%s/secrets.json" % (self.OCI, "a" * 64)
        other = "reports/drop-20261125-99-oci/index.html"
        self.branch.files.update({old_page: "old page", old_secrets: "old", other: "keep"})
        self.branch.committed = json.loads(json.dumps(self.branch.files))
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        first_write = next(n for n, c in enumerate(self.branch.calls) if c[0] == "write")
        self.assertEqual(self.branch.calls[:2], [("clear", self.OCI), ("clear_reports", self.OCI)])
        self.assertEqual(first_write, 2)
        self.assertNotIn(old_secrets, self.branch.files)  # the old image's scan is gone
        self.assertEqual(self.branch.files[old_page], "<html>page</html>")  # and the page is the new one
        self.assertEqual(self.branch.files[other], "keep")

    def test_revet_that_now_fails_its_map_removes_the_old_reports(self):
        self.add(oci_drop(self.OCI), self.OCI)
        old = "reports/%s/index.html" % self.OCI
        self.branch.files[old] = "old page"
        self.branch.committed = json.loads(json.dumps(self.branch.files))
        self.sums[self.OCI] = "0" * 64
        rc, _ = self.run_names([self.OCI])
        self.assertEqual(rc, 0)
        self.assertNotIn(old, self.branch.files)

    # ---- the log ----

    def test_log_lines_ok_summary_records_unchanged(self):
        self.add_all()
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        for name, counts in ((self.RAW, "1 passed, 0 rejected, 0 not-checkable"),
                             (self.OCI, "0 passed, 0 rejected, 1 not-checkable")):
            at = lines.index("OK %s vetted %s" % (name, counts))
            self.assertEqual(lines[at + 1], "RECORDS %s 1" % name)
        self.assertEqual(lines[-1], "SUMMARY 3 drops vetted, 0 failed")

    def test_vulndb_and_analysis_lines(self):
        self.add_all()
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(lines[0], vd._mode_line("unshare"))
        self.assertIn("unshare", lines[0])
        self.assertEqual([l for l in lines if l.startswith("VULNDB")],
                         ["VULNDB drop-20261120-5-feed built 2026-11-20 age 5d"])  # once, for two drops that used it
        self.assertEqual([l for l in lines if l.startswith("ANALYSIS")],
                         ["ANALYSIS %s ok=0 failed=0 skipped=1" % self.RAW, "ANALYSIS %s ok=1 failed=0 skipped=0" % self.OCI,
                          "ANALYSIS %s ok=1 failed=0 skipped=0" % self.RPM])
        at = lines.index("ANALYSIS %s ok=1 failed=0 skipped=0" % self.OCI)
        self.assertEqual(lines[at - 1], "VULNDB drop-20261120-5-feed built 2026-11-20 age 5d")
        self.assertTrue(lines[at - 2].startswith("SCANDB %s " % self.OCI))

    def test_the_mode_line_says_which_mode(self):
        self.analysing.mode = "switches"
        self.add(raw_drop(self.RAW), self.RAW)
        _, lines = self.run_names([self.RAW])
        self.assertEqual(lines[0], vd._mode_line("switches"))
        self.assertIn("no network namespace", lines[0])

    def test_dry_run_plans_analyse(self):
        self.add_all()
        rc, lines = self.run_names(sorted(self.sums), dry=True)
        self.assertEqual(rc, 0, lines)
        self.assertEqual((self.branch.files, self.branch.calls, self.branch.pushes), ({}, [], []))
        self.assertIn("PLAN %s - analyse 1" % self.OCI, lines)
        self.assertIn("PLAN %s - analyse 0" % self.RAW, lines)
        self.assertIn("PLAN %s - records 1" % self.OCI, lines)
        self.assertEqual(self.analysing.report_calls, [])  # no gz, no page in a dry run
        self.assertFalse(os.path.exists(self.art))
        self.assertEqual(sorted(self.analysing.discarded), sorted(self.sums))  # the job's files go anyway

    # ---- failures ----

    def test_a_failed_analysis_is_not_clean_and_does_not_change_the_verdict(self):
        self.add(oci_drop(self.OCI), self.OCI)
        plain = self.without_analysis(self.OCI)
        self.analysing.plan[self.IMG] = {"status": "failed", "code": "VULN_SCAN_FAILED", "detail": "grype exited 2",
                                         "counts": {}, "coverage": [], "gated": [], "_drop_files": ("grype",)}
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)  # the drop still gets a verdict
        self.assertIn("ANALYSIS %s ok=0 failed=1 skipped=0" % self.OCI, lines)
        self.assertIn("WARN ANALYSIS_FAILED %s %s VULN_SCAN_FAILED: grype exited 2" % (self.OCI, self.IMG[:12]), lines)
        verdict = self.branch.files["vetting/%s.json" % self.OCI]
        (item,) = verdict["items"]
        self.assertEqual({k: v for k, v in item.items() if k not in ("analysis", "decision")},
                         plain["items"][0])  # the verdict is untouched
        self.assertEqual(verdict["summary"], plain["summary"])
        self.assertEqual(item["analysis"][self.IMG]["status"], "failed")
        rec = self.record_of(self.OCI)
        VALIDATE(rec)
        self.assertEqual((rec["analysis"]["status"], rec["analysis"]["code"]), ("failed", "VULN_SCAN_FAILED"))
        self.assertNotIn("counts", rec["analysis"])  # nothing that reads as "no findings"
        self.assertEqual(rec["verdict"], plain["items"][0]["verdict"])
        self.assertFalse([r for r in rec["reports"] if r["kind"] == "vuln-scan"])  # no scan file was made

    def test_a_skipped_page_leaves_no_page_entry_and_the_log_says_so(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.page = FakeRun(code=1, stderr=("boom at %s/x/y.py line 3" % self.root).encode())
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        warn = [l for l in lines if l.startswith("WARN PAGE_FAILED")]
        self.assertEqual(warn, ["WARN PAGE_FAILED %s no page: sbom_report.py exited 1: boom at <path> line 3" % self.OCI])
        rec = self.record_of(self.OCI)
        VALIDATE(rec)
        self.assertNotIn("page", [r["kind"] for r in rec["reports"]])
        self.assertIn("sbom-spdx", [r["kind"] for r in rec["reports"]])
        self.assertNotIn("reports/%s/index.html" % self.OCI, self.branch.files)
        self.assertIn("OK %s vetted 0 passed, 0 rejected, 1 not-checkable" % self.OCI, lines)

    def test_no_sbom_for_any_subject_still_says_there_is_no_page(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.plan[self.IMG] = {"status": "failed", "code": "SBOM_FAILED", "detail": "syft exited 1",
                                         "counts": {}, "coverage": [], "gated": [], "_drop_files": ("spdx", "cdx", "grype")}
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        self.assertIn("WARN PAGE_FAILED %s no page: no subject has an SBOM" % self.OCI, lines)
        rec = self.record_of(self.OCI)
        VALIDATE(rec)
        self.assertEqual([r["kind"] for r in rec["reports"]], ["secret-scan"])
        self.assertEqual(rec["analysis"]["status"], "failed")

    # ---- no job path, anywhere ----

    def test_no_job_path_reaches_the_record_the_verdict_the_branch_or_the_log(self):
        self.add_all()
        self.analysing.analyse_all = True
        self.analysing.plan[self.IMG] = {"status": "failed", "code": "SBOM_FAILED", "counts": {}, "coverage": [],
                                         "gated": [], "detail": "syft: open %s/analyse/x/stage/oci: no such file" % self.root}
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        text = self.everything(lines)
        self.assertIn("WARN ANALYSIS_FAILED", text)
        for banned in (self.root, "/job/", "os-rows", "os_rows", JOB_FINDING, "analyse/", "stage/oci"):
            self.assertNotIn(banned, text)
        self.assertIn("<path>", text)  # the log shows that a path was cut, not what it was

    def test_a_fault_line_names_no_folder_of_the_job(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.raises[self.OCI] = OSError("NO_SPACE need 5 bytes in %s/analyse, 0 free" % self.root)
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SPACE %s need 5 bytes in <job>/analyse, 0 free" % self.OCI, lines)
        self.assertNotIn(self.root, "\n".join(lines))

    def test_a_fault_line_names_no_scratch_folder_of_the_run(self):
        # The run's own folders (a drop's work-N and the scan folder) sit under tmp, beside the analysis root.
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.raises[self.OCI] = OSError("NO_SPACE need 5 bytes in %s/work-1, and %s/scan is full" %
                                                  (self.tmp, self.tmp))
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SPACE %s need 5 bytes in <job>/work-1, and <job>/scan is full" % self.OCI, lines)
        self.assertNotIn(self.tmp, "\n".join(lines))

    def test_a_failed_analysis_line_names_no_scratch_folder_either(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.plan[self.IMG] = {"status": "failed", "code": "SBOM_FAILED", "counts": {}, "coverage": [],
                                         "gated": [], "detail": "syft: cannot read %s/work-1/oci and /work" % self.tmp}
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        self.assertIn("WARN ANALYSIS_FAILED %s %s SBOM_FAILED: syft: cannot read <path> and <path>" %
                      (self.OCI, self.IMG[:12]), lines)

    def test_a_page_failure_names_no_path_of_the_job(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.page = FakeRun(code=2, stderr=("File \"%s/analyse/x.py\", line 1" % self.root).encode())
        _, lines = self.run_names([self.OCI])
        self.assertNotIn(self.root, "\n".join(lines))

    # ---- clean-up on every way out ----

    def test_a_good_drop_keeps_its_artifacts_and_discards_the_job_files(self):
        self.add(oci_drop(self.OCI), self.OCI)
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.analysing.discarded, [self.OCI])
        self.assertTrue(self.analysing.files_at_discard[self.OCI])  # the files were there until the end
        self.assertFalse(os.path.exists(self.analysing.drop_dir(self.OCI)))
        self.assertTrue(os.path.isfile(self.art_file("reports/%s/%s/grype.json.gz" % (self.OCI, self.IMG))))

    def assert_nothing_left(self, drop):
        self.assertIn(drop, self.analysing.discarded)
        self.assertFalse(os.path.exists(self.analysing.drop_dir(drop)), "the job's files are still there")
        self.assertFalse(os.path.exists(os.path.join(self.art, "reports", drop)), "partial artifacts are still there")

    def test_a_fault_in_write_reports_leaves_nothing_behind(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.report_raises[self.OCI] = NoMemory("need 1500 MB, 100 MB available")
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_MEMORY %s need 1500 MB, 100 MB available" % self.OCI, lines)
        self.assert_nothing_left(self.OCI)
        self.assertEqual((self.branch.calls, self.branch.files), ([], {}))  # the clone was never touched

    def test_a_fault_in_the_pass_discards_the_files(self):
        self.add(oci_drop(self.OCI), self.OCI)
        os.makedirs(os.path.join(self.analysing.drop_dir(self.OCI), "half"))  # what a pass leaves when it stops midway
        self.analysing.raises[self.OCI] = NoVulnDb("no vetted grype database yet; the drop waits")
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_VULN_DB %s no vetted grype database yet; the drop waits" % self.OCI, lines)
        self.assert_nothing_left(self.OCI)
        self.assertEqual(self.branch.files, {})

    def test_an_invalid_record_discards_the_files_and_the_artifacts(self):
        self.add(oci_drop(self.OCI), self.OCI)

        def bad(rec):
            raise records.RecordInvalid("$.analysis", "type")

        rc, lines = self.run_names([self.OCI], validate=bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG %s RecordInvalid at $.analysis (type)" % self.OCI, lines)
        self.assert_nothing_left(self.OCI)
        self.assertEqual((self.branch.calls, self.branch.files), ([], {}))

    def test_a_failed_push_removes_the_artifacts(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.branch = FakeBranch(push_fails_at=0)
        rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("ERROR LEDGER") for l in lines))
        self.assert_nothing_left(self.OCI)

    def test_a_failed_local_write_restores_the_clone_and_removes_the_artifacts(self):
        self.add(oci_drop(self.OCI), self.OCI)
        with mock.patch.object(self.branch, "put_report", side_effect=OSError(28, "No space left on device")):
            rc, lines = self.run_names([self.OCI])
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("ERROR NO_SPACE %s" % self.OCI) for l in lines), lines)
        self.assertIn(("restore",), self.branch.calls)
        self.assert_nothing_left(self.OCI)

    def test_only_a_pushed_drops_artifacts_stay(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.add(rpm_drop(self.RPM), self.RPM)
        self.analysing.report_raises[self.RPM] = NoMemory("low")
        rc, lines = self.run_names([self.OCI, self.RPM])
        self.assertEqual(rc, 1)
        self.assertTrue(os.path.isdir(os.path.join(self.art, "reports", self.OCI)))
        self.assert_nothing_left(self.RPM)
        self.assertEqual(self.analysing.discarded, [self.OCI, self.RPM])

    # ---- the real Analysing: when there is no database ----

    def test_no_vuln_db_is_fault_only_for_image_or_rpm_drops(self):
        from analyse import Analysing
        real = Analysing(self.nexus, self.registry, self.tools, VulnDbPicker({}, self.entries),
                         os.path.join(self.tmp, "real"), 1500, "almalinux", "unshare")
        self.analysing = real
        self.add_all()
        rc, lines = self.run_names(sorted(self.sums))
        self.assertEqual(rc, 1)
        self.assertTrue(lines[-1].startswith("SUMMARY 1 drops vetted, 2 failed"), lines)
        self.assertEqual(sorted(k for k in self.branch.files if k.startswith("vetting/")), ["vetting/%s.json" % self.RAW])
        self.assertTrue(any(l.startswith("OK %s vetted" % self.RAW) for l in lines))
        for name in (self.OCI, self.RPM):
            self.assertIn("ERROR NO_VULN_DB %s no vetted grype database yet; the drop waits" % name, lines)
        self.assertEqual(self.record_of(self.RAW)["analysis"], {"status": "skipped", "code": "NOT_ANALYSED"})


class DecisionRunTests(Base):
    """The promotion decision in the run: the verdict items, the records, the log and the policy file (P1-F4-S7)."""

    RAW, RAW2, OCI, RPM = ("drop-20261125-91-raw", "drop-20261125-95-raw", "drop-20261125-92-oci",
                           "drop-20261125-93-rpm")
    FILE = sha(SYFT)
    NO_CFG = {"db_os": frozenset(), "el_distro": ""}
    ALMA_CFG = {"db_os": frozenset({("almalinux", "10")}), "el_distro": "almalinux"}

    def setUp(self):
        super().setUp()
        self.use_analysis()
        self.proj = os.path.join(self.tmp, "project")
        os.makedirs(self.proj)
        self.env = dict(ENV, CI_PROJECT_DIR=self.proj)
        self.exceptions(b'{"exceptions": []}')

    def exceptions(self, text):
        """Put `text` (str or bytes) in the project's vuln-exceptions.json. -> its bytes."""
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        with open(os.path.join(self.proj, "vuln-exceptions.json"), "wb") as f:
            f.write(data)
        return data

    def good_file(self):
        return self.exceptions(json.dumps({"_how": "x", "exceptions": [
            {"id": "CVE-2026-1", "package": "bash", "reason": "not reachable", "expires": "2026-12-20",
             "approved_by": "taylor"}]}))

    def run_all(self, names, **kw):
        kw.setdefault("env", self.env)
        return self.run_names(names, **kw)

    def add_all(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(oci_drop(self.OCI), self.OCI)
        self.add(rpm_drop(self.RPM), self.RPM)

    def verdict_items(self, drop):
        return self.branch.files["vetting/%s.json" % drop]["items"]

    def record_for(self, item, n=0):
        return self.branch.files[item["records"][n]]

    def assertDecisionFits(self, block):
        with open(SCHEMA, encoding="utf-8") as f:
            schema = json.load(f)
        jsonschema.validate(block, dict(schema["properties"]["decision"], **{"$defs": schema["$defs"]}))

    def spy_on_decide(self):
        """Patch policy.decide to record each cfg it gets. -> (the patch, the list of cfgs)."""
        seen, real = [], policy.decide

        def spy(item, analysis, pol, cfg):
            seen.append(cfg)
            return real(item, analysis, pol, cfg)

        return mock.patch.object(policy, "decide", spy), seen

    # ---- what the files say (AC1, AC5) ----

    def test_every_item_has_a_decision(self):
        self.add_all()
        rc, lines = self.run_all(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        results = {}
        for name in sorted(self.sums):
            for item in self.verdict_items(name):
                block = item["decision"]
                self.assertDecisionFits(block)
                rec = self.record_for(item)
                VALIDATE(rec)
                self.assertEqual(rec["decision"], block)  # one subject: the item's block is the record's
                results[name] = block["result"]
                if item["verdict"] != "passed":
                    self.assertNotEqual(block["result"], "auto", item["path"])
        self.assertEqual(results, {self.RAW: "auto", self.OCI: "approval", self.RPM: "approval"})

    def test_record_decision_validates(self):
        self.add_all()
        self.run_all(sorted(self.sums))
        for name in sorted(self.sums):
            for item in self.verdict_items(name):
                for path in item["records"]:
                    VALIDATE(self.branch.files[path])
                    self.assertIn("decision", self.branch.files[path])

    def test_a_rejected_item_is_blocked_with_one_reason(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.scanning.found = {"content/raw/syft/syft.tgz"}
        rc, lines = self.run_all([self.RAW])
        self.assertEqual(rc, 0, lines)
        (item,) = self.verdict_items(self.RAW)
        self.assertEqual(item["verdict"], "rejected")
        self.assertEqual((item["decision"]["result"], [r["code"] for r in item["decision"]["reasons"]]),
                         ("blocked", ["REJECTED"]))
        self.assertEqual(self.record_for(item)["decision"]["result"], "blocked")

    def test_a_not_checkable_item_is_never_auto(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.analysing.plan[sha(MANIFEST)] = {"findings": []}  # a clean scan: only the check is open
        rc, lines = self.run_all([self.OCI])
        (item,) = self.verdict_items(self.OCI)
        self.assertEqual(item["verdict"], "not-checkable")
        self.assertEqual(item["decision"]["result"], "approval")
        self.assertEqual([r["code"] for r in item["decision"]["reasons"]], ["NOT_CHECKABLE"])

    def test_a_clean_passed_file_with_a_full_analysis_is_auto(self):
        self.analysing.analyse_all = True
        self.analysing.plan[self.FILE] = {"findings": []}
        self.add(raw_drop(self.RAW), self.RAW)
        self.run_all([self.RAW])
        (item,) = self.verdict_items(self.RAW)
        self.assertEqual(item["decision"]["result"], "auto")
        self.assertEqual(item["decision"]["reasons"], [])

    def test_a_critical_finding_needs_approval_and_lists_the_finding(self):
        self.analysing.analyse_all = True
        self.add(raw_drop(self.RAW), self.RAW)
        self.run_all([self.RAW])
        (item,) = self.verdict_items(self.RAW)
        self.assertEqual(item["decision"]["result"], "approval")
        (reason,) = item["decision"]["reasons"]
        self.assertEqual((reason["code"], reason["findings"]), ("CRITICAL", ["CVE-2026-1 bash 5.1"]))
        self.assertNotIn(JOB_FINDING, json.dumps(item))  # a Low finding is not a reason

    def test_a_raw_drop_with_no_analysis_pass_is_auto(self):
        self.analysing = None
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_all([self.RAW])
        self.assertEqual(rc, 0, lines)
        (item,) = self.verdict_items(self.RAW)
        self.assertEqual((item["decision"]["result"], item["decision"]["reasons"]), ("auto", []))
        self.assertEqual(self.record_for(item)["decision"], item["decision"])

    def test_the_block_names_the_commit_the_file_and_the_time(self):
        self.add(raw_drop(self.RAW), self.RAW)
        data = self.exceptions(b'{"exceptions": []}')
        self.run_all([self.RAW])
        d = self.verdict_items(self.RAW)[0]["decision"]
        self.assertEqual((d["policy_commit"], d["exceptions_sha256"], d["decided_at"]),
                         (COMMIT, sha(data), "2026-11-25T03:00:00Z"))

    def test_the_commit_in_the_block_is_the_pipelines_not_the_catalogs(self):
        self.add(raw_drop(self.RAW), self.RAW)
        mine = "9" * 40
        self.run_all([self.RAW], env=dict(self.env, CI_COMMIT_SHA=mine))
        self.assertEqual(self.verdict_items(self.RAW)[0]["decision"]["policy_commit"], mine)

    def test_an_exception_waives_a_finding_and_is_listed(self):
        self.analysing.analyse_all = True
        data = self.good_file()
        self.add(raw_drop(self.RAW), self.RAW)
        self.run_all([self.RAW])
        d = self.verdict_items(self.RAW)[0]["decision"]
        self.assertEqual((d["result"], d["reasons"]), ("auto", []))
        self.assertEqual(d["waived"], [{"id": "CVE-2026-1", "package": "bash", "approved_by": "taylor",
                                        "expires": "2026-12-20"}])
        self.assertEqual(d["exceptions_sha256"], sha(data))

    def test_the_verdict_item_gains_only_the_decision(self):
        self.add(oci_drop(self.OCI), self.OCI)
        self.run_all([self.OCI])
        (item,) = self.verdict_items(self.OCI)
        self.assertEqual(set(item), {"path", "kind", "sha256", "product_id", "record_path", "checks", "verdict", "code",
                                     "catalog_match", "subjects", "records", "notes", "analysis", "decision"})

    # ---- the combining ----

    @staticmethod
    def two_platforms():
        a, b = "a" * 64, "b" * 64
        item = {"path": "images/p", "kind": "image", "verdict": "passed", "code": None,
                "subjects": [{"kind": "image", "sha256": a, "drop_path": "images/p", "platform": "linux/amd64"},
                             {"kind": "image", "sha256": b, "drop_path": "images/p", "platform": "linux/arm64"}]}
        return {"items": [item]}, a, b

    @staticmethod
    def ok_analysis(findings=()):
        return Analysis("ok", kind="image", vuln_db=dict(VULN_DB), findings=list(findings),
                        coverage=[{"distro": "almalinux", "version": "10", "covered": True}])

    def test_each_subject_gets_its_own_decision_and_the_item_the_worst(self):
        v, a, b = self.two_platforms()
        crit = wd2l_finding("CVE-2026-1", "bash", "5.1", "CRITICAL", True)
        analyses = {a: self.ok_analysis(), b: self.ok_analysis([crit])}
        got = vd.decide_items(v, analyses, policy.Policy([], [], None, COMMIT), self.ALMA_CFG, NOW)
        self.assertEqual({k: g["result"] for k, g in got.items()},
                         {("images/p", a): "auto", ("images/p", b): "approval"})
        item = v["items"][0]
        self.assertEqual(item["decision"]["result"], "approval")
        self.assertEqual([r["code"] for r in item["decision"]["reasons"]], ["CRITICAL"])
        self.assertDecisionFits(item["decision"])
        for block in got.values():
            self.assertDecisionFits(block)

    def test_two_subjects_with_one_reason_show_it_once_on_the_item(self):
        v, a, b = self.two_platforms()
        crit = wd2l_finding("CVE-2026-1", "bash", "5.1", "CRITICAL", True)
        vd.decide_items(v, {a: self.ok_analysis([crit]), b: self.ok_analysis([crit])},
                        policy.Policy([], [], None, COMMIT), self.NO_CFG, NOW)
        self.assertEqual(len(v["items"][0]["decision"]["reasons"]), 1)

    def test_a_subject_with_no_analysis_is_decided_by_what_its_item_is(self):
        raw = {"path": "content/raw/x/a.tgz", "kind": "file", "verdict": "passed", "code": None,
               "subjects": [{"kind": "file", "sha256": "c" * 64, "drop_path": "content/raw/x/a.tgz"}]}
        image = {"path": "images/p", "kind": "image", "verdict": "passed", "code": None,
                 "subjects": [{"kind": "image", "sha256": "d" * 64, "drop_path": "images/p", "platform": "linux/amd64"}]}
        rpm = {"path": "content/rpm/x/p-1.rpm", "kind": "file", "verdict": "passed", "code": None,
               "subjects": [{"kind": "file", "sha256": "e" * 64, "drop_path": "content/rpm/x/p-1.rpm"}]}
        v = {"items": [raw, image, rpm]}
        vd.decide_items(v, {}, policy.Policy([], [], None, COMMIT), self.NO_CFG, NOW)
        self.assertEqual([i["decision"]["result"] for i in v["items"]], ["auto", "approval", "approval"])
        self.assertEqual([r["code"] for r in image["decision"]["reasons"]], ["ANALYSIS_FAILED"])
        self.assertEqual([r["code"] for r in rpm["decision"]["reasons"]], ["ANALYSIS_FAILED"])
        self.assertEqual(raw["decision"]["reasons"], [])

    def test_an_item_with_no_subjects_still_gets_a_decision(self):
        v = {"items": [{"path": "content/ocp/s", "kind": "ocp", "verdict": "passed", "code": None, "subjects": []}]}
        got = vd.decide_items(v, {}, policy.Policy([], [], None, COMMIT), self.NO_CFG, NOW)
        self.assertEqual(got, {})
        self.assertEqual(v["items"][0]["decision"]["result"], "approval")  # an ocp item needs a person (call 3)
        self.assertDecisionFits(v["items"][0]["decision"])

    # ---- the log (AC9) ----

    def test_decision_line_after_records(self):
        self.add_all()
        rc, lines = self.run_all(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        for name, counts in ((self.RAW, "auto=1 approval=0 blocked=0"), (self.OCI, "auto=0 approval=1 blocked=0"),
                             (self.RPM, "auto=0 approval=1 blocked=0")):
            at = next(n for n, l in enumerate(lines) if l.startswith("RECORDS %s " % name))
            self.assertEqual(lines[at + 1], "DECISION %s %s" % (name, counts))

    def test_decision_counts_blocked_items(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.scanning.found = {"content/raw/syft/syft.tgz"}
        _, lines = self.run_all([self.RAW])
        self.assertIn("DECISION %s auto=0 approval=0 blocked=1" % self.RAW, lines)

    def test_the_line_counts_items_not_subjects(self):
        v, a, b = self.two_platforms()
        crit = wd2l_finding("CVE-2026-1", "bash", "5.1", "CRITICAL", True)
        vd.decide_items(v, {a: self.ok_analysis(), b: self.ok_analysis([crit])}, policy.Policy([], [], None, COMMIT),
                        self.ALMA_CFG, NOW)
        self.assertEqual(vd._decision_line("drop-20261125-1-oci", v),
                         "DECISION drop-20261125-1-oci auto=0 approval=1 blocked=0")

    def test_ok_summary_records_lines_unchanged(self):
        self.add_all()
        rc, lines = self.run_all(sorted(self.sums))
        for name, counts in ((self.RAW, "1 passed, 0 rejected, 0 not-checkable"),
                             (self.OCI, "0 passed, 0 rejected, 1 not-checkable")):
            at = lines.index("OK %s vetted %s" % (name, counts))
            self.assertEqual(lines[at + 1], "RECORDS %s 1" % name)
        self.assertEqual(lines[-1], "SUMMARY 3 drops vetted, 0 failed")
        self.assertEqual(len([l for l in lines if l.startswith("OK ")]), 3)

    def test_no_decision_line_in_a_dry_run_and_nothing_is_written(self):
        self.add_all()
        rc, lines = self.run_all(sorted(self.sums), dry=True)
        self.assertEqual(rc, 0, lines)
        self.assertFalse([l for l in lines if l.startswith("DECISION")])
        self.assertEqual((self.branch.files, self.branch.calls), ({}, []))

    def test_a_bug_in_the_decision_writes_no_verdict_and_the_next_drop_runs(self):
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(raw_drop(self.RAW2, SYFT), self.RAW2)
        real, calls = policy.decide, []

        def flaky(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise KeyError("secret-looking text")
            return real(*a, **k)

        with mock.patch.object(policy, "decide", flaky):
            rc, lines = self.run_all([self.RAW, self.RAW2])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BUG %s KeyError" % self.RAW, lines)
        self.assertNotIn("vetting/%s.json" % self.RAW, self.branch.files)
        self.assertIn("vetting/%s.json" % self.RAW2, self.branch.files)
        self.assertNotIn("secret-looking", "\n".join(lines))

    # ---- the policy file ----

    def test_policy_loaded_once_per_run(self):
        self.add_all()
        self.add(raw_drop(self.RAW2), self.RAW2)
        with mock.patch.object(policy, "load_policy", wraps=policy.load_policy) as load:
            rc, lines = self.run_all(sorted(self.sums))
        self.assertEqual(rc, 0, lines)
        load.assert_called_once_with(os.path.join(self.proj, "vuln-exceptions.json"), "2026-11-25", COMMIT)

    def test_nothing_to_vet_loads_nothing(self):
        with mock.patch.object(policy, "load_policy", side_effect=AssertionError("must not load")):
            rc, lines = self.run_all([])
        self.assertEqual((rc, lines), (0, ["SUMMARY 0 drops vetted, 0 failed"]))

    def test_the_policy_date_is_the_runs_utc_date(self):
        self.add(raw_drop(self.RAW), self.RAW)
        late = datetime(2026, 11, 25, 23, 30, 0, tzinfo=timezone.utc)
        with mock.patch.object(policy, "load_policy", wraps=policy.load_policy) as load, \
                contextlib.redirect_stdout(io.StringIO()):
            vd.run([self.RAW], self.ledger(), self.entries, COMMIT, self.branch, self.ctx_factory, self.env, late,
                   vd.Config(), validate=VALIDATE, pipeline=PIPELINE)
        self.assertEqual(load.call_args.args[1], "2026-11-25")

    def test_a_problem_in_the_file_is_one_warn_each_in_full_and_never_a_fault(self):
        long_id = "CVE-2026-" + "9" * 300
        data = self.exceptions(json.dumps({"exceptions": [
            {"id": "CVE-1", "package": "bash"},  # missing fields
            {"id": long_id, "package": "bash", "reason": "r", "expires": "2020-01-01", "approved_by": "t"}]}))
        expected = policy.load_policy(os.path.join(self.proj, "vuln-exceptions.json"), "2026-11-25", COMMIT).problems
        self.assertEqual(len(expected), 2)
        self.analysing.analyse_all = True
        self.add(raw_drop(self.RAW), self.RAW)
        self.add(raw_drop(self.RAW2), self.RAW2)
        rc, lines = self.run_all([self.RAW, self.RAW2])
        self.assertEqual(rc, 0, lines)
        warns = [l for l in lines if l.startswith("WARN EXCEPTIONS")]
        self.assertEqual(warns, ["WARN EXCEPTIONS %s" % p for p in expected])  # once per problem, whole text
        self.assertTrue(any(len(w) > 300 for w in warns), warns)
        for drop in (self.RAW, self.RAW2):
            d = self.verdict_items(drop)[0]["decision"]
            self.assertEqual(d["result"], "approval")
            self.assertIn("EXCEPTIONS_PROBLEM", [r["code"] for r in d["reasons"]])
            self.assertEqual(d["exceptions_sha256"], sha(data))

    def test_a_file_that_is_not_json_warns_and_every_analysed_item_needs_approval(self):
        self.exceptions(b"{not json")
        self.analysing.analyse_all = True
        self.analysing.plan[self.FILE] = {"findings": []}
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_all([self.RAW])
        self.assertEqual(rc, 0, lines)
        self.assertEqual([l for l in lines if l.startswith("WARN EXCEPTIONS")],
                         ["WARN EXCEPTIONS vuln-exceptions.json is not valid JSON text"])
        (item,) = self.verdict_items(self.RAW)
        self.assertEqual([r["code"] for r in item["decision"]["reasons"]], ["EXCEPTIONS_PROBLEM"])

    def test_a_missing_file_warns_and_the_run_carries_on(self):
        os.remove(os.path.join(self.proj, "vuln-exceptions.json"))
        self.add(raw_drop(self.RAW), self.RAW)
        rc, lines = self.run_all([self.RAW])
        self.assertEqual(rc, 0, lines)
        self.assertEqual([l for l in lines if l.startswith("WARN EXCEPTIONS")],
                         ["WARN EXCEPTIONS vuln-exceptions.json could not be read (FileNotFoundError)"])
        d = self.verdict_items(self.RAW)[0]["decision"]
        self.assertIsNone(d["exceptions_sha256"])
        self.assertEqual(d["result"], "auto")  # a raw file has no analysis, so the problem does not reach it
        self.assertDecisionFits(d)

    def test_a_bug_in_loading_the_policy_is_a_warning_not_a_fault(self):
        self.analysing.analyse_all = True
        self.add(raw_drop(self.RAW), self.RAW)
        with mock.patch.object(policy, "load_policy", side_effect=RuntimeError("secret-looking text")):
            rc, lines = self.run_all([self.RAW])
        self.assertEqual(rc, 0, lines)
        self.assertEqual([l for l in lines if l.startswith("WARN EXCEPTIONS")],
                         ["WARN EXCEPTIONS vuln-exceptions.json could not be checked (RuntimeError)"])
        self.assertNotIn("secret-looking", "\n".join(lines))
        d = self.verdict_items(self.RAW)[0]["decision"]
        self.assertEqual(d["result"], "approval")
        self.assertIn("EXCEPTIONS_PROBLEM", [r["code"] for r in d["reasons"]])
        self.assertEqual((d["policy_commit"], d["exceptions_sha256"]), (COMMIT, None))

    def test_the_seeded_file_gives_no_warning(self):
        shutil.copy(os.path.join(os.path.dirname(HERE), "vuln-exceptions.json"), self.proj)
        self.add_all()
        rc, lines = self.run_all(sorted(self.sums))
        # Not "no WARN at all": a line near the 90-day limit or past its expiry warns on the real date, and the
        # scheduled job runs the unit tests first, so no test may tie the live file to a date.
        self.assertFalse([l for l in lines if l.startswith("WARN EXCEPTIONS")
                          and ("could not be read" in l or "JSON" in l or "must be a list" in l
                               or "not an object" in l or "not text" in l)], lines)

    # ---- the config reaching the decision ----

    def test_the_db_os_and_el_distro_reach_decide(self):
        self.add(oci_drop(self.OCI), self.OCI)
        patch, seen = self.spy_on_decide()
        with patch:
            rc, lines = self.run_all([self.OCI])
        self.assertEqual(rc, 0, lines)
        (cfg,) = seen
        self.assertEqual(cfg["db_os"], frozenset({("almalinux", "10")}))
        self.assertEqual(cfg["el_distro"], "almalinux")

    def test_with_no_analysis_pass_the_db_os_is_empty(self):
        self.analysing = None
        self.add(raw_drop(self.RAW), self.RAW)
        patch, seen = self.spy_on_decide()
        with patch:
            self.run_all([self.RAW])
        self.assertEqual([c["db_os"] for c in seen], [frozenset()])

    def test_a_drop_that_analysed_nothing_does_not_borrow_the_pass_database(self):
        # The pass keeps the database of its latest drop. A raw drop has no analysis that names one.
        self.add(raw_drop(self.RAW), self.RAW)
        patch, seen = self.spy_on_decide()
        with patch:
            self.run_all([self.RAW])
        self.assertEqual([c["db_os"] for c in seen], [frozenset()])


class RevetPromotedTests(Base):
    """A `VET_AGAIN` run skips an item that is already promoted (#143); the hourly run does not."""

    DROP = "drop-20261125-95-raw"
    OTHER = b"the other file"
    SYFT_PATH = "content/raw/syft/syft.tgz"
    OTHER_PATH = "content/raw/other/other.bin"

    def setUp(self):
        super().setUp()
        self.entries["other"] = {"id": "other", "ecosystem": "raw",
                                 "verification": {"method": "sha256", "sha256": sha(self.OTHER)}}
        self.add(build_drop(self.DROP, {self.SYFT_PATH: SYFT, self.OTHER_PATH: self.OTHER},
                            {"raw/syft": {"ecosystem": "raw", "product_id": "syft", "drop_path": self.SYFT_PATH},
                             "raw/other": {"ecosystem": "raw", "product_id": "other", "drop_path": self.OTHER_PATH}}),
                 self.DROP)

    @staticmethod
    def qpath(data, name):
        return "sha256/%s/%s" % (sha(data), name)

    def promote(self, data, name):
        """What promotion leaves: the file in approved-raw at the same path, and none in quarantine."""
        q = self.qpath(data, name)
        self.nexus.approved[q] = self.nexus.files.pop(q)

    def record_path(self, data, drop_path):
        return records.path_for(self.DROP, {"sha256": sha(data), "drop_path": drop_path})

    def seed_approved_record(self):
        """The syft record, as promotion left it: with the approval."""
        path = self.record_path(SYFT, self.SYFT_PATH)
        self.branch.files[path] = {"approval": "kept"}
        self.branch.committed = json.loads(json.dumps(self.branch.files))
        return path

    def revet(self):
        return self.run_names([self.DROP], cfg=vd.Config(again=self.DROP))

    def test_a_promoted_file_is_skipped_and_the_rest_is_vetted(self):
        self.promote(SYFT, "syft.tgz")
        kept = self.seed_approved_record()
        rc, lines = self.revet()
        self.assertEqual(rc, 0, lines)
        self.assertIn("PROMOTED %s already approved; not re-vetted" % sha(SYFT)[:12], lines)
        self.assertEqual(self.branch.files[kept], {"approval": "kept"})  # the old record is left as it was
        self.assertNotIn(("write", kept), self.branch.calls)
        fresh = self.record_path(self.OTHER, self.OTHER_PATH)
        self.assertEqual(self.branch.files[fresh]["verdict"], "passed")
        VALIDATE(self.branch.files[fresh])
        self.assertIn(kept, self.branch.pushed_files[0])  # and it stays in the commit
        verdict = self.branch.files["vetting/%s.json" % self.DROP]
        self.assertEqual([i["path"] for i in verdict["items"]], [self.OTHER_PATH])
        self.assertEqual(verdict["skipped"], [{"path": self.SYFT_PATH, "kind": "file", "sha256": sha(SYFT),
                                               "product_id": "syft", "records": [kept]}])
        self.assertEqual(self.branch.clear_kw, [{"keep": [kept]}])
        self.assertNotIn(self.qpath(SYFT, "syft.tgz"), self.nexus.downloads)
        self.assertIn("OK %s vetted 1 passed, 0 rejected, 0 not-checkable" % self.DROP, lines)
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed")

    def test_a_skipped_file_carries_its_old_verdict_and_checks_forward(self):
        # A later drop reads them from `skipped` to pick this drop's database, as it would from `items`.
        self.promote(SYFT, "syft.tgz")
        old_checks = [{"name": "sha256", "result": "passed", "code": None, "detail": "d"}]
        match = {"entry": "syft", "by": "sha256", "value": sha(SYFT)}
        prior = {self.DROP: {"drop_check": {"result": "passed"}, "items": [
            {"path": self.SYFT_PATH, "sha256": sha(SYFT), "verdict": "passed", "checks": old_checks,
             "catalog_match": match},
            {"path": self.OTHER_PATH, "sha256": "0" * 64, "verdict": "passed", "checks": [], "catalog_match": None}]}}
        rc, lines = self.run_names([self.DROP], cfg=vd.Config(again=self.DROP), prior=prior)
        self.assertEqual(rc, 0, lines)
        entry = self.branch.files["vetting/%s.json" % self.DROP]["skipped"][0]
        self.assertEqual((entry["verdict"], entry["checks"], entry["catalog_match"]), ("passed", old_checks, match))

    def test_a_skipped_file_keeps_its_old_verdict_for_the_database_pick(self):
        # scan_db.files_from_results reads it, so a file the drop's earlier verdict rejected is not counted.
        self.promote(SYFT, "syft.tgz")
        made, factory = [], self.ctx_factory
        self.ctx_factory = lambda: made.append(factory()) or made[-1]
        prior = {self.DROP: {"drop_check": {"result": "passed"}, "items": [
            {"path": self.SYFT_PATH, "sha256": sha(SYFT), "verdict": "rejected", "checks": [], "catalog_match": None}]}}
        rc, lines = self.run_names([self.DROP], cfg=vd.Config(again=self.DROP), prior=prior)
        self.assertEqual(rc, 0, lines)
        skipped = [i for i in made[-1].dm.items if i.skipped]
        self.assertEqual([(i.path, i.prior_verdict) for i in skipped], [(self.SYFT_PATH, "rejected")])

    def test_a_skipped_file_carries_nothing_forward_when_its_bytes_changed(self):
        self.promote(SYFT, "syft.tgz")
        prior = {self.DROP: {"drop_check": {"result": "passed"}, "items": [
            {"path": self.SYFT_PATH, "sha256": "1" * 64, "verdict": "passed", "checks": [], "catalog_match": None}]}}
        rc, lines = self.run_names([self.DROP], cfg=vd.Config(again=self.DROP), prior=prior)
        self.assertEqual(rc, 0, lines)
        entry = self.branch.files["vetting/%s.json" % self.DROP]["skipped"][0]
        self.assertNotIn("verdict", entry)

    def test_a_drop_with_every_item_promoted_still_counts_as_vetted(self):
        self.promote(SYFT, "syft.tgz")
        self.promote(self.OTHER, "other.bin")
        kept = [self.record_path(SYFT, self.SYFT_PATH), self.record_path(self.OTHER, self.OTHER_PATH)]
        for path in kept:
            self.branch.files[path] = {"approval": "kept"}
        self.branch.committed = json.loads(json.dumps(self.branch.files))
        rc, lines = self.revet()
        self.assertEqual(rc, 0, lines)
        self.assertEqual(len([l for l in lines if l.startswith("PROMOTED")]), 2)
        self.assertEqual({p: self.branch.files[p] for p in kept}, {p: {"approval": "kept"} for p in kept})
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed")

    def test_a_404_for_a_file_that_is_not_promoted_is_still_a_nexus_error(self):
        del self.nexus.files[self.qpath(SYFT, "syft.tgz")]  # gone from quarantine, and not in approved-raw
        rc, lines = self.revet()
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("ERROR NEXUS %s " % self.DROP) and l.endswith("Nexus answered 404")
                            for l in lines), lines)
        self.assertFalse(any(l.startswith("PROMOTED") for l in lines))
        self.assertEqual(lines[-1], "SUMMARY 0 drops vetted, 1 failed")
        self.assertEqual((self.branch.files, self.branch.calls), ({}, []))

    def test_the_hourly_run_does_not_skip_a_404_even_if_the_file_is_approved(self):
        self.promote(SYFT, "syft.tgz")
        rc, lines = self.run_names([self.DROP])
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("ERROR NEXUS %s " % self.DROP) and l.endswith("Nexus answered 404")
                            for l in lines), lines)
        self.assertFalse(any(l.startswith("PROMOTED") for l in lines))
        self.assertEqual(lines[-1], "SUMMARY 0 drops vetted, 1 failed")
        self.assertNotIn("approved-raw", self.nexus.heads)  # the hourly run never looks there
        self.assertEqual((self.branch.files, self.branch.calls), ({}, []))

    def test_a_file_still_in_quarantine_is_vetted_even_if_approved_holds_it_too(self):
        self.nexus.approved[self.qpath(SYFT, "syft.tgz")] = SYFT  # copied, and the quarantine copy not yet deleted
        rc, lines = self.revet()
        self.assertEqual(rc, 0, lines)
        self.assertFalse(any(l.startswith("PROMOTED") for l in lines))
        verdict = self.branch.files["vetting/%s.json" % self.DROP]
        self.assertEqual(sorted(i["path"] for i in verdict["items"]), sorted([self.SYFT_PATH, self.OTHER_PATH]))
        self.assertNotIn("skipped", verdict)
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed")

    def test_a_fault_reading_approved_raw_is_a_fault_not_a_skip(self):
        self.promote(SYFT, "syft.tgz")
        self.nexus.approved_fault = True
        rc, lines = self.revet()
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("ERROR NEXUS %s " % self.DROP) for l in lines), lines)
        self.assertFalse(any(l.startswith("PROMOTED") for l in lines))
        self.assertEqual((self.branch.files, self.branch.calls), ({}, []))

    def test_an_image_is_not_looked_up_in_approved_raw(self):
        self.add(oci_drop(), "drop-20261125-92-oci")
        v = vd.vet_drop("drop-20261125-92-oci", self.ledger()["drop-20261125-92-oci"], self.entries,
                        self.ctx_factory, ENV, NOW, COMMIT, skip_promoted=True)
        self.assertEqual([i["kind"] for i in v["items"]], ["image"])
        self.assertNotIn("skipped", v)
        self.assertNotIn("approved-raw", self.nexus.heads)


class RevetNothingPromotedTests(Base):
    """A re-vet where nothing is promoted clears the old records with no `keep` list (#143)."""

    def test_clear_records_is_not_given_keep_when_nothing_was_skipped(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        rc, lines = self.run_names(["drop-20261125-91-raw"], cfg=vd.Config(again="drop-20261125-91-raw"))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.branch.clear_kw, [{}])


class RevetSkippedRecordTests(Base):
    """`skipped[].records` lists only the records the branch has: a file promoted from another drop has none here."""

    def test_a_skipped_file_with_no_record_on_the_branch_lists_none(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        q = "sha256/%s/syft.tgz" % sha(SYFT)
        self.nexus.approved[q] = self.nexus.files.pop(q)  # promoted, but this drop never wrote a record for it
        rc, lines = self.run_names(["drop-20261125-91-raw"], cfg=vd.Config(again="drop-20261125-91-raw"))
        self.assertEqual(rc, 0, lines)
        verdict = self.branch.files["vetting/drop-20261125-91-raw.json"]
        self.assertEqual([s["records"] for s in verdict["skipped"]], [[]])
        self.assertEqual(self.branch.clear_kw, [{}])


CVD_NAMES = ("bytecode.cvd", "daily.cvd", "main.cvd")
CLAMAV = {"id": "clamav-db", "ecosystem": "raw", "verification": {"method": "vendor-signature"},
          "source": {"feed": "clamav-cvd", "files": ["main.cvd", "daily.cvd", "bytecode.cvd"]}}


def cvd_bytes(name):
    head = "ClamAV-VDB:25 Nov 2026 08-31 +0000:28191:2071234:210:0123abcd:dsig:builder:1795595460"
    return head.encode().ljust(512, b" ") + name.encode()


class RevetContextTests(Base):
    """A skipped file stays in the drop's map as context for the rest of the drop (#143, ruling AJ)."""

    FEED = "drop-20261125-96-feed"

    def setUp(self):
        super().setUp()
        self.entries["clamav-db"] = CLAMAV

    def feed_drop(self):
        content = {"content/feed/clamav-db/" + n: cvd_bytes(n) for n in CVD_NAMES}
        recs = {"feed/" + n: {"ecosystem": "raw", "product_id": "clamav-db", "drop_path": "content/feed/clamav-db/" + n}
                for n in CVD_NAMES}
        self.add(build_drop(self.FEED, content, recs), self.FEED)
        return content

    def promote_all(self, content):
        for path, data in content.items():
            q = "sha256/%s/%s" % (sha(data), path.rsplit("/", 1)[1])
            self.nexus.approved[q] = self.nexus.files.pop(q)

    def real_scanning(self):
        """The real Scanning and DbPicker, with no clamscan and nothing to stage: only the database pick is real."""
        stager = types.SimpleNamespace(not_scanned=[], unreadable=[], stage=lambda item: iter(()))
        self.scanning = scan.Scanning(self.nexus, self.tools, self.ledger(), scan_db.DbPicker({}, self.entries),
                                      os.path.join(self.tmp, "scan"), 1200, clamscan_factory=lambda *a, **k: object(),
                                      stager_factory=lambda ctx, root: stager)

    def test_a_feed_drop_with_promoted_databases_is_scanned_with_its_own_database(self):
        content = self.feed_drop()
        self.promote_all(content)
        self.real_scanning()
        v = vd.vet_drop(self.FEED, self.ledger()[self.FEED], self.entries, self.ctx_factory, ENV, NOW, COMMIT,
                        skip_promoted=True)
        self.assertEqual(v["drop_check"], {"result": "passed"})
        self.assertEqual(v["scan_db"]["feed_drop"], self.FEED)  # not another drop's database, and not NoScanDb
        self.assertEqual(sorted(f["name"] for f in v["scan_db"]["files"]), sorted(CVD_NAMES))
        self.assertEqual(v["items"], [])
        self.assertEqual(len(v["skipped"]), 3)
        # A later drop can still use this drop's database: the verdict names the three files.
        self.assertEqual(scan_db.files_from_verdict(v, CLAMAV),
                         {n: sha(cvd_bytes(n)) for n in CVD_NAMES})

    def test_a_skipped_listing_is_still_read_for_the_archive_next_to_it(self):
        self.entries["gl"] = {"id": "gl", "ecosystem": "raw", "verification": {"method": "listing"},
                              "source": {"feed": "gl-feed"}}
        archive = b"the archive"
        listing = json.dumps({"checksum": sha(archive)}).encode()
        name = "drop-20261125-97-feed"
        self.add(build_drop(name, {"content/feed/gl/latest.json": listing, "content/feed/gl/gl.tar.gz": archive},
                            {"feed/listing": {"ecosystem": "raw", "product_id": "gl", "metadata_type": "listing",
                                              "drop_path": "content/feed/gl/latest.json"},
                             "feed/archive": {"ecosystem": "raw", "product_id": "gl",
                                              "drop_path": "content/feed/gl/gl.tar.gz"}}), name)
        q = "sha256/%s/latest.json" % sha(listing)
        self.nexus.approved[q] = self.nexus.files.pop(q)
        v = vd.vet_drop(name, self.ledger()[name], self.entries, self.ctx_factory, ENV, NOW, COMMIT,
                        skip_promoted=True)
        self.assertEqual([i["path"] for i in v["items"]], ["content/feed/gl/gl.tar.gz"])
        codes = [c["code"] for c in v["items"][0]["checks"]]
        self.assertNotIn("NO_LISTING", codes)
        self.assertEqual(v["items"][0]["catalog_match"]["by"], "listing")

    def test_a_skipped_context_file_with_the_wrong_hash_is_a_fault_not_a_pass(self):
        archive = b"the archive"
        listing = json.dumps({"checksum": sha(archive)}).encode()
        self.entries["gl"] = {"id": "gl", "ecosystem": "raw", "verification": {"method": "listing"},
                              "source": {"feed": "gl-feed"}}
        name = "drop-20261125-97-feed"
        self.add(build_drop(name, {"content/feed/gl/latest.json": listing, "content/feed/gl/gl.tar.gz": archive},
                            {"feed/listing": {"ecosystem": "raw", "product_id": "gl", "metadata_type": "listing",
                                              "drop_path": "content/feed/gl/latest.json"},
                             "feed/archive": {"ecosystem": "raw", "product_id": "gl",
                                              "drop_path": "content/feed/gl/gl.tar.gz"}}), name)
        q = "sha256/%s/latest.json" % sha(listing)
        del self.nexus.files[q]
        self.nexus.approved[q] = b'{"checksum": "not what the listing said"}'
        rc, lines = self.run_names([name], cfg=vd.Config(again=name))
        self.assertEqual(rc, 1, lines)
        self.assertTrue(any(l.startswith("ERROR NEXUS %s " % name) for l in lines), lines)
        self.assertEqual(lines[-1], "SUMMARY 0 drops vetted, 1 failed")
        self.assertEqual(self.branch.files, {})


class WaitRunTests(Base):
    def run_with(self, names, wait, dry=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vd.run(names, self.ledger(), ENTRIES, COMMIT, self.branch, self.ctx_factory, ENV, NOW,
                        vd.Config(dry_run=dry), wait=wait, validate=VALIDATE, pipeline=PIPELINE,
                        analyse=self.analysing, artifacts_root=self.art if self.analysing else None, tmp=self.tmp)
        return rc, out.getvalue().splitlines()

    def test_waiting_drop_writes_nothing_and_exits_0(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        asked = []
        rc, lines = self.run_with(["drop-20261125-91-raw"], lambda d: asked.append(d) or "drop-20261125-5-catalog")
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["WAIT drop-20261125-91-raw catalog drop-20261125-5-catalog in review",
                                 "SUMMARY 0 drops vetted, 0 failed, 1 waiting"])
        self.assertEqual((self.branch.files, self.branch.pushes, self.scanning.calls), ({}, [], []))
        self.assertEqual(asked, ["drop-20261125-91-raw"])

    def test_one_waits_and_the_other_is_vetted(self):
        self.use_analysis()
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(rpm_drop(), "drop-20261125-93-rpm")
        rc, lines = self.run_with(sorted(self.sums), lambda d: "cat" if d.endswith("-raw") else None)
        self.assertEqual(rc, 0)
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-93-rpm.json"])
        self.assertEqual(lines[1], "WAIT drop-20261125-91-raw catalog cat in review")  # after the INFO line
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed, 1 waiting")

    def test_summary_unchanged_with_no_wait(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        for wait in (None, lambda d: None):
            self.branch = FakeBranch()
            rc, lines = self.run_with(["drop-20261125-91-raw"], wait)
            self.assertEqual(rc, 0)
            self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 0 failed")
            self.assertFalse(any(l.startswith("WAIT") for l in lines))

    def test_dry_run_prints_wait_and_counts_it(self):
        self.use_analysis()
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(rpm_drop(), "drop-20261125-93-rpm")
        rc, lines = self.run_with(sorted(self.sums), lambda d: "cat" if d.endswith("-raw") else None, dry=True)
        self.assertEqual(rc, 0)
        self.assertIn("WAIT drop-20261125-91-raw catalog cat in review", lines)
        self.assertFalse(any(l.startswith("PLAN drop-20261125-91") for l in lines))
        self.assertEqual(lines[-1], "SUMMARY dry run, 1 drops planned, 0 failed, 1 waiting, nothing written")
        self.assertEqual((self.branch.files, self.branch.pushes), ({}, []))

    def test_dry_run_summary_unchanged_with_no_wait(self):
        self.add(raw_drop(), "drop-20261125-91-raw")
        rc, lines = self.run_with(["drop-20261125-91-raw"], lambda d: None, dry=True)
        self.assertEqual(lines[-1], "SUMMARY dry run, 1 drops planned, 0 failed, nothing written")

    def test_a_drop_with_no_sums_logs_no_sums_not_a_nexus_error_even_with_a_pending_import(self):
        name = "drop-20261125-91-raw"
        self.add(raw_drop(), name)
        del self.nexus.files["drops/%s/SHA256SUMS" % name]
        wait = vd.make_wait(self.nexus, self.ledger(), {}, {"drop": "drop-20261125-5-catalog", "branch": None},
                            None, NOW, vd.Config())
        rc, lines = self.run_with([name], wait)
        self.assertEqual(rc, 1)
        self.assertTrue(lines[0].startswith("ERROR NO_SUMS %s " % name), lines)

    def test_a_fault_in_the_wait_read_is_that_drops_fault(self):
        self.use_analysis()
        self.add(raw_drop(), "drop-20261125-91-raw")
        self.add(rpm_drop(), "drop-20261125-93-rpm")

        def wait(drop):
            if drop.endswith("-raw"):
                raise NexusError("GET x: Nexus answered 500")

        rc, lines = self.run_with(sorted(self.sums), wait)
        self.assertEqual(rc, 1)
        self.assertEqual(lines[1], "ERROR NEXUS drop-20261125-91-raw GET x: Nexus answered 500")  # after the INFO line
        self.assertEqual(self.verdict_files(), ["vetting/drop-20261125-93-rpm.json"])
        self.assertEqual(lines[-1], "SUMMARY 1 drops vetted, 1 failed")


class MainTests(unittest.TestCase):
    FULL = {k: "x" for k in ("NEXUS_URL", "NEXUS_DOCKER", "VETTING_JOB_USER", "VETTING_JOB_PASSWORD",
                             "BUNDLES_URL", "BUNDLES_TOKEN", "CATALOG_URL", "CI_JOB_TOKEN")}
    FULL["VET_SCAN_MIN_MB"] = "1200"
    FULL.update(PIPELINE_ENV)
    FULL["CI_COMMIT_SHA"] = COMMIT
    # The issue bot's settings (story P1-F4-S7). Main does not require them, but a run without them ends in 1.
    FULL.update({"VET_ISSUE_TOKEN": "x", "CI_API_V4_URL": "https://vet-git01/api/v4", "CI_PROJECT_ID": "42"})

    @staticmethod
    def catalog_clone(workdir, schema=True):
        """What a clone of the catalog's main branch holds: one entry, and the record schema."""
        os.makedirs(os.path.join(workdir, "catalog", "entries"))
        with open(os.path.join(workdir, "catalog", "entries", "a.yaml"), "w") as f:
            f.write("id: a\necosystem: raw\n")
        if schema:
            os.makedirs(os.path.join(workdir, "catalog", "schema"))
            shutil.copy(SCHEMA, os.path.join(workdir, records.SCHEMA_FILE))

    def call(self, env):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vd.main([], env)
        return rc, out.getvalue().splitlines()

    def test_main_missing_variables_bad_config(self):
        env = dict(self.FULL)
        del env["BUNDLES_TOKEN"]
        del env["CATALOG_URL"]
        rc, lines = self.call(env)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR BAD_CONFIG missing variables: BUNDLES_TOKEN, CATALOG_URL"])

    def test_missing_commit_sha_is_bad_config(self):
        env = dict(self.FULL)
        del env["CI_COMMIT_SHA"]
        with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
            rc, lines = self.call(env)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR BAD_CONFIG missing variables: CI_COMMIT_SHA"])
        env["CI_COMMIT_SHA"] = ""  # set but empty counts as missing
        with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
            rc, lines = self.call(env)
        self.assertEqual(lines, ["ERROR BAD_CONFIG missing variables: CI_COMMIT_SHA"])

    def test_a_commit_sha_that_is_not_40_lowercase_hex_digits_is_bad_config(self):
        for bad in ("abc123", "0" * 39, "0" * 41, "A" * 40, "g" * 40, ("0" * 40) + "\n", "main"):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, CI_COMMIT_SHA=bad))
            self.assertEqual(rc, 1, repr(bad))
            self.assertEqual(len(lines), 1, lines)
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG CI_COMMIT_SHA "), lines[0])
            self.assertNotIn(bad.strip() or "x", lines[0].split("CI_COMMIT_SHA", 1)[1])  # the value is not echoed

    def test_missing_scan_min_mb_is_bad_config(self):
        env = dict(self.FULL)
        del env["VET_SCAN_MIN_MB"]
        with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
            rc, lines = self.call(env)
        self.assertEqual(rc, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_SCAN_MIN_MB"), lines[0])

    def test_scan_min_mb_must_be_digits(self):
        for bad in ("", "lots", "12.5", "-1", "1 200"):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, VET_SCAN_MIN_MB=bad))
            self.assertEqual(rc, 1, bad)
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_SCAN_MIN_MB"), bad)

    def test_mem_wait_must_be_digits(self):
        for bad in ("ten", "-1", "1.5", "1 0", "3601", "86400"):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, VET_MEM_WAIT_S=bad))
            self.assertEqual(rc, 1, bad)
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_MEM_WAIT_S"), lines)

    def test_mem_wait_defaults_to_600(self):
        for env in (dict(self.FULL), dict(self.FULL, VET_MEM_WAIT_S=""), dict(self.FULL, VET_MEM_WAIT_S="90"),
                    dict(self.FULL, VET_MEM_WAIT_S="0"), dict(self.FULL, VET_MEM_WAIT_S="3600")):
            built = []

            class Scan:
                def __init__(self, *args, **kw):
                    built.append(kw)

            class Git:
                def __init__(self, workdir, url, user, token, cafile, branch):
                    self.workdir, self.branch = workdir, branch

                def clone(self):
                    if self.branch == "main":
                        MainTests.catalog_clone(self.workdir)

                def head(self):
                    return COMMIT

                def read_json_dir(self, sub):
                    return {}

            class Reg(FakeRegistry):
                def __init__(self, *a, **k):
                    super().__init__()

            with mock.patch.object(vd, "Tools", FakeTools),                     mock.patch.object(vd, "GitBranch", Git),                     mock.patch.object(vd, "Registry", Reg),                     mock.patch.object(vd, "Scanning", Scan):
                rc, _ = self.call(env)
            self.assertEqual(rc, 0)
            (kw,) = built
            self.assertEqual(kw["mem_wait_s"], int(env.get("VET_MEM_WAIT_S") or 600))

    def test_main_builds_one_scanning_for_the_run(self):
        built = []
        verdicts = {"drop-20261120-5-feed": {"schema": 1}}

        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch

            def clone(self):
                if self.branch == "main":
                    MainTests.catalog_clone(self.workdir)

            def head(self):
                return COMMIT

            def read_json_dir(self, sub):
                return verdicts if sub == "vetting" else {}

        class Scan:
            def __init__(self, *args, **kw):
                built.append((args, kw))

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()

        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", Git), \
                mock.patch.object(vd, "Registry", Reg), mock.patch.object(vd, "Scanning", Scan):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 0)
        (args, kw), = built
        nexus, tools, ledger, picker, root, min_mb = args
        self.assertEqual((ledger, min_mb), ({}, 1200))
        self.assertEqual(picker.verdicts, verdicts)
        self.assertEqual(os.path.basename(root), "scan")
        self.assertEqual(set(kw), {"entries", "mem_wait_s"})
        self.assertEqual(kw["entries"], {"a": {"id": "a", "ecosystem": "raw"}})  # the catalog's entries

    def test_main_waits_for_a_drop_that_needs_the_catalog_in_review(self):
        cat_drop = "drop-20261125-5-catalog"
        raw = "drop-20261125-91-raw"
        nexus, sums = build_drop(raw, {"content/raw/new/f": b"x"},
                                 {"raw/new": {"ecosystem": "raw", "product_id": "new",
                                              "drop_path": "content/raw/new/f"}})
        loaded_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ledger = {cat_drop: {"status": "loaded"},
                  raw: {"status": "loaded", "sums_sha256": sums, "handled_at": loaded_now}}
        made = []

        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch
                made.append(branch)

            def clone(self, timeout=None):
                if self.branch == "main":
                    MainTests.catalog_clone(self.workdir)

            def head(self):
                return COMMIT

            def read_text(self, rel):
                return None  # no .dmz-import: the first import

            def read_json_dir(self, sub):
                return ledger if sub == "drops" else {}

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()

        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", Git), \
                mock.patch.object(vd, "Registry", Reg), mock.patch.object(vd, "Nexus", lambda *a: nexus), \
                mock.patch.object(vd, "Scanning", lambda *a, **k: FakeScanning()):
            rc, lines = self.call(dict(self.FULL, VET_DRY_RUN="true"))
        self.assertEqual(rc, 0)
        lines = [l for l in lines if not l.startswith("INFO memory")]
        self.assertEqual(lines, ["WAIT %s catalog %s in review" % (raw, cat_drop),
                                 "SUMMARY dry run, 0 drops planned, 0 failed, 1 waiting, nothing written"])
        self.assertEqual(made.count("main"), 1)  # no record yet: no branch to clone

    OCI = "drop-20261125-92-oci"
    ANALYSE = {"VET_ANALYSE_MIN_MB": "1500", "VET_EL_DISTRO": "almalinux"}

    def run_main(self, env, ledger, project_dir=None):
        """main() with fakes for everything but the config. Returns (rc, lines, what main built and passed to run)."""
        seen = {}

        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch

            def clone(self, timeout=None):
                if self.branch == "main":
                    MainTests.catalog_clone(self.workdir)

            def head(self):
                return COMMIT

            def read_json_dir(self, sub):
                return ledger if sub == "drops" else {}

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()

        def fake_run(*args, **kw):
            seen["args"], seen["kw"] = args, kw
            seen["root_exists"] = kw["analyse"] is not None and os.path.isdir(kw["analyse"].root)
            return 0

        built = []

        class Analysing:
            def __init__(self, *args):
                built.append(args)
                self.root = args[4]

        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", Git), \
                mock.patch.object(vd, "Registry", Reg), mock.patch.object(vd, "Nexus", lambda *a: object()), \
                mock.patch.object(vd, "Scanning", lambda *a, **k: FakeScanning()), \
                mock.patch.object(vd, "Analysing", Analysing), mock.patch.object(vd, "run", fake_run), \
                mock.patch.object(vd, "_pending_inputs", lambda *a: (None, None)), \
                mock.patch.object(vd, "make_wait", lambda *a: None):
            rc, lines = self.call(env)
        return rc, lines, seen, built

    def loaded(self, *names):
        return {n: {"status": "loaded", "sums_sha256": "0" * 64} for n in names}

    def test_bad_analyse_min_mb_is_bad_config(self):
        for bad in ("lots", "12.5", "-1", "1 500", "1500\n"):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, VET_ANALYSE_MIN_MB=bad, VET_EL_DISTRO="almalinux"))
            self.assertEqual(rc, 1, repr(bad))
            self.assertEqual(len(lines), 1, lines)
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_ANALYSE_MIN_MB"), lines[0])

    def test_bad_el_distro_is_bad_config(self):
        for bad in ("AlmaLinux", "alma linux", "alma2", "alma;rm", "x\n"):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, VET_ANALYSE_MIN_MB="1500", VET_EL_DISTRO=bad))
            self.assertEqual(rc, 1, repr(bad))
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_EL_DISTRO"), lines[0])

    def test_both_are_required_when_a_drop_may_hold_images_or_rpms(self):
        for env in (dict(self.FULL), dict(self.FULL, VET_ANALYSE_MIN_MB="1500"), dict(self.FULL, VET_EL_DISTRO="almalinux"),
                    dict(self.FULL, VET_ANALYSE_MIN_MB="", VET_EL_DISTRO="almalinux")):
            rc, lines, seen, built = self.run_main(env, self.loaded(self.OCI))
            self.assertEqual(rc, 1, env)
            self.assertEqual(lines, ["ERROR BAD_CONFIG VET_ANALYSE_MIN_MB and VET_EL_DISTRO must be set when a drop may "
                                     "hold images or RPMs"])
            self.assertEqual((seen, built), ({}, []))  # nothing ran

    def test_neither_is_needed_for_raw_feed_and_ocp_drops_or_no_drops(self):
        for names in ((), ("drop-20261125-91-raw",), ("drop-20261125-91-raw", "drop-20261125-5-feed", "drop-20261125-7-ocp")):
            rc, lines, seen, built = self.run_main(dict(self.FULL), self.loaded(*names))
            self.assertEqual(rc, 0, (names, lines))
            self.assertEqual((seen["kw"]["analyse"], seen["kw"]["artifacts_root"], built), (None, None, []))

    def test_analysing_is_built_from_the_config(self):
        rc, lines, seen, built = self.run_main(dict(self.FULL, CI_PROJECT_DIR="/builds/vetting", **self.ANALYSE),
                                               self.loaded(self.OCI))
        self.assertEqual(rc, 0, lines)
        (args,) = built
        nexus, registry, tools, picker, root, min_mb, distro, mode, ledger = args
        self.assertEqual((min_mb, distro, mode), (1500, "almalinux", "unshare"))
        self.assertIsInstance(picker, VulnDbPicker)
        self.assertEqual(os.path.basename(root), "analysis")
        self.assertEqual(ledger, self.loaded(self.OCI))
        self.assertTrue(seen["root_exists"])  # the job's folder was made before the run
        self.assertEqual(seen["kw"]["artifacts_root"], os.path.join("/builds/vetting", "artifacts"))
        self.assertIs(seen["kw"]["analyse"].root, root)

    def test_artifacts_go_under_the_working_folder_without_ci_project_dir(self):
        rc, lines, seen, _ = self.run_main(dict(self.FULL, **self.ANALYSE), self.loaded(self.OCI))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(seen["kw"]["artifacts_root"], os.path.join(os.getcwd(), "artifacts"))

    def test_analysing_is_built_when_set_even_if_not_required(self):
        rc, lines, seen, built = self.run_main(dict(self.FULL, **self.ANALYSE), self.loaded("drop-20261125-91-raw"))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(len(built), 1)

    def test_main_bad_wait_hours_is_bad_config(self):
        rc, lines = self.call(dict(self.FULL, VET_CATALOG_WAIT_HOURS="a week"))
        self.assertEqual(rc, 1)
        self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_CATALOG_WAIT_HOURS"), lines)

    def test_main_bad_vet_from_bad_config(self):
        rc, lines = self.call(dict(self.FULL, VET_FROM="soon"))
        self.assertEqual(rc, 1)
        self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG "))

    def test_main_tool_versions_fail_stops(self):
        class Broken:
            def versions(self):
                raise ToolError("sigtool: its version output is not understood")

        with mock.patch.object(vd, "Tools", Broken), \
                mock.patch.object(vd, "GitBranch", side_effect=AssertionError("must not clone")):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR TOOL sigtool: its version output is not understood"])

    def test_missing_issue_token_skips_only_the_bot_and_fails_the_run(self):
        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch

            def clone(self):
                if self.branch == "main":
                    MainTests.catalog_clone(self.workdir)

            def head(self):
                return COMMIT

            def read_json_dir(self, sub):
                return {}

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()

        env = {k: v for k, v in self.FULL.items() if k != "VET_ISSUE_TOKEN"}
        with (mock.patch.object(vd, "Tools", FakeTools),
              mock.patch.object(vd, "GitBranch", Git),
              mock.patch.object(vd, "Registry", Reg)):
            rc, lines = self.call(env)
        self.assertEqual(rc, 1)
        self.assertEqual([l.split(" ", 3)[:3] for l in lines], [["ERROR", "BAD_CONFIG", "VET_ISSUE_TOKEN"],
                                                               ["SUMMARY", "0", "drops"]])

    def test_main_closes_registry_and_removes_temp_dir(self):
        made = {}

        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch
                made.setdefault("dirs", []).append(workdir)

            def clone(self):
                if self.branch == "main":
                    MainTests.catalog_clone(self.workdir)

            def head(self):
                return COMMIT

            def read_json_dir(self, sub):
                return {}

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()
                made["registry"] = self

        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", Git), \
                mock.patch.object(vd, "Registry", Reg):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["SUMMARY 0 drops vetted, 0 failed"])
        self.assertTrue(made["registry"].closed)
        self.assertFalse(os.path.exists(os.path.dirname(made["dirs"][0])))

    def test_main_catalog_error_stops(self):
        class Git:
            def __init__(self, *a, **k):
                pass

            def clone(self):
                raise GitError("git clone failed")

        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", Git):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR CATALOG git clone failed"])

    def catalog_only_git(self, made, schema=True, write_schema=None):
        """A fake `GitBranch` whose catalog clone holds one entry and, unless `schema` is False, a schema."""
        test = self

        class Git:
            def __init__(self, workdir, url, user, token, cafile, branch):
                self.workdir, self.branch = workdir, branch
                made.append(branch)

            def clone(self, timeout=None):
                if self.branch == "main":
                    test.catalog_clone(self.workdir, schema=schema)
                    if write_schema is not None:
                        with open(os.path.join(self.workdir, records.SCHEMA_FILE), "w") as f:
                            f.write(write_schema)

            def head(self):
                return COMMIT

            def read_json_dir(self, sub):
                return {}

        return Git

    def test_main_missing_pipeline_variable_is_bad_config(self):
        env = dict(self.FULL)
        del env["GITLAB_USER_ID"]
        with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
            rc, lines = self.call(env)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR BAD_CONFIG missing variables: GITLAB_USER_ID"])

    def test_main_bad_pipeline_id_is_bad_config(self):
        for name, bad in (("CI_PIPELINE_ID", "abc"), ("CI_JOB_ID", "0"), ("GITLAB_USER_ID", "1.5"),
                          ("CI_PIPELINE_SOURCE", "push"), ("CI_PIPELINE_URL", "http://vet-git01/p/1")):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, **{name: bad}))
            self.assertEqual(rc, 1, name)
            self.assertEqual(len(lines), 1, lines)  # one line, before any work
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG %s " % name), lines[0])

    def test_main_tools_image_without_a_digest_is_bad_config(self):
        for bad in ("registry/vet-tools:latest", "registry/vet-tools@sha256:" + "ab" * 31,
                    "registry/vet-tools@sha256:" + "AB" * 32, "@sha256:" + "ab" * 32,
                    "registry/vet-tools@sha256:" + "ab" * 32 + "\n", "registry/vet-tools@sha256:" + "ab" * 33):
            with mock.patch.object(vd, "Tools", side_effect=AssertionError("must not start")):
                rc, lines = self.call(dict(self.FULL, VET_TOOLS_IMAGE=bad))
            self.assertEqual(rc, 1, repr(bad))
            self.assertEqual(len(lines), 1, lines)  # one line, before any work
            self.assertTrue(lines[0].startswith("ERROR BAD_CONFIG VET_TOOLS_IMAGE "), lines[0])

    def test_main_missing_schema_is_catalog_error(self):
        made = []
        git = self.catalog_only_git(made, schema=False)
        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", git), \
                mock.patch.object(vd, "Nexus", side_effect=AssertionError("must not vet")), \
                mock.patch.object(vd, "Registry", side_effect=AssertionError("must not vet")):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("ERROR CATALOG "), lines[0])
        self.assertEqual(made, ["main"])  # the other branches were never cloned

    def test_main_broken_schema_is_catalog_error(self):
        for text in ("{not json", '{"type": 5}'):
            made = []
            git = self.catalog_only_git(made, write_schema=text)
            with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", git), \
                    mock.patch.object(vd, "Registry", side_effect=AssertionError("must not vet")):
                rc, lines = self.call(self.FULL)
            self.assertEqual(rc, 1, text)
            self.assertEqual(len(lines), 1, lines)
            self.assertTrue(lines[0].startswith("ERROR CATALOG "), lines[0])

    def test_main_gives_run_the_validator_and_the_pipeline_block(self):
        made, seen = [], {}

        def fake_run(*args, **kw):
            seen.update(kw)
            return 0

        class Reg(FakeRegistry):
            def __init__(self, *a, **k):
                super().__init__()

        git = self.catalog_only_git(made)
        with mock.patch.object(vd, "Tools", FakeTools), mock.patch.object(vd, "GitBranch", git), \
                mock.patch.object(vd, "Registry", Reg), mock.patch.object(vd, "run", fake_run):
            rc, lines = self.call(self.FULL)
        self.assertEqual(rc, 0)
        self.assertEqual(seen["pipeline"], PIPELINE)
        with self.assertRaises(records.RecordInvalid):
            seen["validate"]({})  # the schema from the catalog clone, not a stub


if __name__ == "__main__":
    unittest.main()
