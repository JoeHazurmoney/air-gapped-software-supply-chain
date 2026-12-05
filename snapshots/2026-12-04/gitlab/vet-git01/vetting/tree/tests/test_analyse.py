"""Tests for bin/analyse.py (story P1-F4-S5).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

syft, grype and Trivy are fakes that write the files the real ones would. Nexus, the registry, rpm and
the RPM unpack are fakes too, so no image, no RPM and no network is needed.
"""
import gc
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import weakref
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import analyse  # noqa: E402
import sbom  # noqa: E402
import vuln_db  # noqa: E402
from analyse import Analysing, coverage_of, counts_of, gated_of  # noqa: E402
from clamscan import NoMemory  # noqa: E402
from drop_map import Item  # noqa: E402
from sbom import AnalysisFailed  # noqa: E402
from tools import ToolError  # noqa: E402
from vuln_db import NoVulnDb  # noqa: E402

vuln_gate = analyse.vuln_gate

DROP = "drop-20261128-7-oci"
RPM_DROP = "drop-20261128-8-rpm"
FEED = "drop-20261121-1-feed"
ROWS = frozenset({("ubuntu", "24"), ("almalinux", "10")})
RPM_BYTES = b"not really an rpm"
RPM_SHA = hashlib.sha256(RPM_BYTES).hexdigest()
SHA_A, SHA_B = "a" * 64, "b" * 64


class Doc(dict):
    """A dict a test can hold a weak reference to, standing for the parsed grype JSON."""


def grype_doc(distro=("ubuntu", "24.04"), matches=()):
    doc = Doc(matches=list(matches), descriptor={"name": "grype"})
    if distro:
        doc["distro"] = {"name": distro[0], "version": distro[1]}
    return doc


def match(vid, severity, package="pkg", version="1.0", state="fixed"):
    return {"vulnerability": {"id": vid, "severity": severity, "fix": {"state": state, "versions": []}},
            "artifact": {"name": package, "version": version, "type": "deb"}}


def vitem(path, kind, subjects, verdict="passed", product_id="prod"):
    return {"path": path, "kind": kind, "verdict": verdict, "product_id": product_id, "subjects": subjects}


def image_item(path="content/img", shas=(SHA_A,), verdict="passed"):
    subs = [{"kind": "image", "sha256": s, "drop_path": path, "platform": "linux/amd64"} for s in shas]
    return vitem(path, "image", subs, verdict)


def rpm_item(path="content/a-1.0-1.el10.x86_64.rpm", sha=RPM_SHA, verdict="passed"):
    return vitem(path, "file", [{"kind": "file", "sha256": sha, "drop_path": path}], verdict)


def dm_for(*pairs):
    """A drop map with one Item per (path, kind[, record])."""
    items = []
    for p in pairs:
        path, kind = p[0], p[1]
        rec = p[2] if len(p) > 2 else None
        items.append(Item(path, kind, sha256=RPM_SHA if kind == "file" else None, qpath="sha256/" + RPM_SHA + "/x",
                          record=rec, product_id="prod"))
    return SimpleNamespace(items=items)


RPM_REC = {"ecosystem": "rpm", "product_id": "prod"}


def make_db(rows=ROWS):
    return vuln_db.VulnDb(FEED, "ab" * 32, "2026-11-21T06:20:06Z", "v6.1.10", "/db/vulnerability.db",
                          frozenset(rows), "/db/cache", "NO_OFFLINE_CHECK")


class Rig:
    """The fakes for one Analysing, and a record of what they were asked."""

    def __init__(self, tmp, doc=None, db=None, release=b"4.el10_0", unpack=None, reduced=None, real_grype=False):
        self.tmp = tmp
        self.syft_calls, self.grype_calls, self.trivy_calls, self.stage_calls = [], [], [], []
        self.syft_names = []
        self.copies, self.docs, self.alive_at_trivy = [], [], []
        self.syft_fail, self.syft_exc = set(), None
        self.doc_factory = doc or (lambda: grype_doc())
        self.db = db or make_db()
        self.release = release
        self.unpack_counts = unpack or {"files": 1, "dirs": 1, "bytes": 3, "cut": False, "unreadable": False}
        if reduced is None:
            with open(os.path.join(HERE, "fixtures", "trivy", "trivy-secret-masked.json")) as f:
                reduced = sbom.reduce_trivy(json.load(f))
        self.reduced = reduced
        self.pick_error = None
        rig = self

        class Syft:
            def __init__(self, work, min_mb, **kw):
                pass

            def sbom(self, source, out_dir, name=None):
                rig.syft_calls.append(source)
                rig.syft_names.append(name)
                if rig.syft_exc:
                    raise rig.syft_exc
                if any(sha in source for sha in rig.syft_fail):
                    raise AnalysisFailed("SBOM_FAILED", "syft exited 1")
                paths = {k: os.path.join(out_dir, n) for k, n in
                         (("syft", "syft.json"), ("spdx", "spdx.json"), ("cyclonedx", "cdx.json"))}
                for p in paths.values():
                    with open(p, "w") as f:
                        f.write("{}")
                return paths

        class Grype:
            def __init__(self, work, min_mb, db_cache, **kw):
                rig.db_cache = db_cache

            def scan(self, syft_json, distro=None, reduce=None):
                # By now the last subject's document must be gone: one document in memory at a time.
                gc.collect()
                rig.alive_at_scan = [ref() is not None for ref in rig.docs]
                rig.grype_calls.append(distro)
                doc = rig.doc_factory()
                rig.docs.append(weakref.ref(doc))
                path = os.path.join(os.path.dirname(syft_json), "grype.json")
                with open(path, "w") as f:
                    f.write('{"matches": []}')
                return {"path": path, "result": reduce(doc) if reduce else None}

        class Trivy:
            def __init__(self, work, min_mb, **kw):
                pass

            def scan(self, oci_dir):
                # The grype document must already be freed when Trivy starts.
                gc.collect()
                rig.alive_at_trivy.append([ref() is not None for ref in rig.docs])
                rig.trivy_calls.append(oci_dir)
                return json.loads(json.dumps(rig.reduced))

        class Registry:
            def inspect_raw(self, repo, digest):
                return json.dumps({"config": {"size": 10}, "layers": [{"size": 20}]}).encode()

            def copy_oci(self, repo, digest, dest, policy, name=None):
                rig.copies.append((repo, digest, dest, policy))
                os.makedirs(dest)

        class Nexus:
            def size(self, repo, path):
                return len(RPM_BYTES)

            def download(self, repo, path, dest):
                with open(dest, "wb") as f:
                    f.write(RPM_BYTES)

        class Tools:
            def run(self, argv, stdin=None, timeout=None):
                rig.rpm_argv = argv
                return (0, rig.release, b"") if rig.release is not None else (1, b"", b"bad")

        class Picker:
            def pick(self, drop, dm, results):
                if rig.pick_error:
                    raise rig.pick_error
                return FEED, {"path": "p", "sha256": "ab" * 32, "code": None}

            def note_verdict(self, drop, verdict):
                rig.noted = (drop, verdict)

        def stage_db(nexus, ledger, feed_drop, subject, listing, root, run=None, offline=None):
            rig.stage_calls.append((feed_drop, run, offline))
            return rig.db

        def unpack(rpm, dest):
            rig.unpacked = (rpm, dest)
            os.makedirs(dest, exist_ok=True)
            return dict(rig.unpack_counts)

        def grype_run(argv, env=None, capture_output=None, timeout=None, check=None):
            # The real Grype class runs this in place of grype: it writes the report the fake document stands for.
            for a in argv:
                if a.startswith("json="):
                    with open(a[len("json="):], "w") as f:
                        json.dump(rig.doc_factory(), f)
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        extra = {"run": grype_run, "room": lambda: 10 ** 6, "oom": lambda: (0, 0)} if real_grype else {}
        self.analysing = Analysing(Nexus(), Registry(), Tools(), Picker(), os.path.join(tmp, "root"), 1500, "almalinux",
                                   "unshare", {}, syft_cls=Syft, grype_cls=sbom.Grype if real_grype else Grype,
                                   trivy_cls=Trivy, **extra,
                                   stage_db=stage_db, unpack=unpack, free=lambda: 10 ** 12,
                                   clock=lambda: __import__("datetime").datetime(2026, 11, 28, 6, 20, 6,
                                                                                 tzinfo=__import__("datetime").timezone.utc))
        os.makedirs(os.path.join(tmp, "ctx"))
        self.ctx = SimpleNamespace(workdir=os.path.join(tmp, "ctx"), nexus=Nexus())
        # checks.fetch reads the stored file through ctx.nexus and writes it under ctx.workdir.

    def run(self, items, dm=None, drop=DROP):
        dm = dm or dm_for(*[(i["path"], "image" if i["kind"] == "image" else "file", RPM_REC) for i in items])
        return self.analysing.analyse_drop(drop, dm, self.ctx, items)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="analyse-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.rig = Rig(self.tmp)


class SkipTests(Base):
    def test_rejected_item_is_skipped(self):
        out = self.rig.run([image_item(verdict="rejected")])
        self.assertEqual((out[SHA_A].status, out[SHA_A].code), ("skipped", "REJECTED"))
        self.assertEqual(self.rig.syft_calls, [])

    def test_raw_and_ocp_are_not_analysed(self):
        raw = vitem("content/f.bin", "file", [{"kind": "file", "sha256": SHA_A, "drop_path": "content/f.bin"}])
        ocp = vitem("content/o", "ocp", [{"kind": "ocp-archive", "sha256": SHA_B, "drop_path": "content/o/a.tgz"}])
        feed = rpm_item("content/feed.bin", "c" * 64)
        dm = dm_for(("content/f.bin", "file", {"ecosystem": "raw"}), ("content/o", "ocp"),
                    ("content/feed.bin", "file", {"ecosystem": "raw"}))
        out = self.rig.run([raw, ocp, feed], dm)
        self.assertEqual({k: (a.status, a.code) for k, a in out.items()},
                         {SHA_A: ("skipped", "NOT_ANALYSED"), SHA_B: ("skipped", "NOT_ANALYSED"),
                          "c" * 64: ("skipped", "NOT_ANALYSED")})
        self.assertEqual(self.rig.syft_calls, [])

    def test_a_supporting_file_of_an_rpm_drop_is_not_analysed(self):
        item = rpm_item("content/repodata/repomd.xml.rpm")
        dm = dm_for(("content/repodata/repomd.xml.rpm", "file", {"ecosystem": "rpm", "metadata_type": "checksums"}))
        out = self.rig.run([item], dm)
        self.assertEqual(out[RPM_SHA].code, "NOT_ANALYSED")

    def test_nothing_to_analyse_stages_no_database(self):
        self.rig.pick_error = NoVulnDb("none")  # would raise if it were asked
        out = self.rig.run([image_item(verdict="rejected")])
        self.assertEqual(self.rig.stage_calls, [])
        self.assertEqual(out[SHA_A].code, "REJECTED")

    def test_an_analysis_beats_a_skip_for_the_same_bytes(self):
        a = image_item("content/a", (SHA_A,))
        b = image_item("content/b", (SHA_A,), verdict="rejected")
        out = self.rig.run([b, a])
        self.assertEqual(out[SHA_A].status, "ok")


class FaultTests(Base):
    def test_no_vuln_db_is_a_fault(self):
        self.rig.pick_error = NoVulnDb("no vetted grype database yet; the drop waits")
        with self.assertRaises(NoVulnDb):
            self.rig.run([image_item()])

    def test_a_tool_fault_passes_through(self):
        self.rig.syft_exc = NoMemory("need 1500 MB, 100 MB available")
        with self.assertRaises(NoMemory):
            self.rig.run([image_item()])
        self.rig.syft_exc = ToolError("syft cannot run")
        with self.assertRaises(ToolError):
            self.rig.run([image_item()])

    def test_low_disk_is_a_fault(self):
        self.rig.analysing._free = lambda: 1000
        with self.assertRaises(OSError) as cm:
            self.rig.run([image_item()])
        self.assertTrue(str(cm.exception).startswith("NO_SPACE"))
        self.assertEqual(self.rig.copies, [])

    def test_one_crash_marks_only_that_subject(self):
        self.rig.syft_fail = {SHA_A}
        out = self.rig.run([image_item(shas=(SHA_A, SHA_B))])
        self.assertEqual((out[SHA_A].status, out[SHA_A].code), ("failed", "SBOM_FAILED"))
        self.assertEqual(out[SHA_A].files.get("spdx"), None)
        self.assertEqual(out[SHA_B].status, "ok")

    def test_a_failed_scan_keeps_the_sbom_and_says_failed(self):
        class Bad:
            def __init__(self, *a, **kw):
                pass

            def scan(self, *a, **kw):
                raise AnalysisFailed("SECRET_SCAN_FAILED", "trivy exited 1")
        rig = Rig(self.tmp + "-2")
        self.addCleanup(shutil.rmtree, self.tmp + "-2", ignore_errors=True)
        rig.analysing._cls["trivy"] = Bad
        out = rig.run([image_item()])
        a = out[SHA_A]
        self.assertEqual((a.status, a.code), ("failed", "SECRET_SCAN_FAILED"))
        self.assertTrue({"spdx", "cdx", "grype"} <= set(a.files) and "secrets" not in a.files)
        self.assertEqual(a.counts["HIGH"] + a.counts["CRITICAL"], 0)  # grype ran, so its summary is kept

    def test_database_is_staged_once_per_run(self):
        self.rig.run([image_item()])
        self.rig.run([image_item(shas=(SHA_B,))], drop="drop-20261128-9-oci")
        self.assertEqual(len(self.rig.stage_calls), 1)
        # grype db import gets the same memory check as every tool, and the namespace wrapper.
        _, run, offline = self.rig.stage_calls[0]
        self.assertTrue(callable(run) and callable(offline))
        self.assertEqual(offline(["grype"])[:1], ["unshare"])


class ImageTests(Base):
    def test_image_is_copied_by_digest_then_three_tools_run(self):
        out = self.rig.run([image_item()])
        a = out[SHA_A]
        repo, digest, dest, policy = self.rig.copies[0]
        self.assertEqual((repo, digest), ("prod", "sha256:" + SHA_A))
        self.assertEqual(self.rig.syft_calls, ["oci-dir:" + dest])
        self.assertEqual(self.rig.syft_names, ["vet-" + SHA_A[:12]])  # a neutral name, never the job's folder
        self.assertEqual(self.rig.trivy_calls, [dest])
        self.assertEqual(self.rig.grype_calls, [None])  # an image has its own os-release
        self.assertEqual((a.status, a.code, a.kind), ("ok", None, "image"))
        self.assertTrue(a.label.startswith("image content/img"))
        self.assertEqual(a.vuln_db["feed_drop"], FEED)
        self.assertEqual(a.vuln_db["age_days"], 7)
        with open(policy) as f:
            self.assertIn("default", json.load(f))

    def test_staged_layout_is_removed_and_the_reports_stay(self):
        a = self.rig.run([image_item()])[SHA_A]
        base = os.path.dirname(a.files["spdx"])
        self.assertFalse(os.path.exists(os.path.join(base, "stage")))
        self.assertFalse(os.path.exists(os.path.join(base, "syft.json")))
        for key in ("spdx", "cdx", "grype", "secrets", "os_rows"):
            self.assertTrue(os.path.isfile(a.files[key]), key)

    def test_secrets_are_kept_without_text_and_findings_carry_them(self):
        a = self.rig.run([image_item()])[SHA_A]
        self.assertEqual(a.secrets_total, 2)
        self.assertEqual(a.secrets[0], {"rule_id": "github-pat", "category": "GitHub",
                                        "target": "app/config.env", "line": 2})
        self.assertNotIn("\u0007", json.dumps(a.secrets))  # control characters are gone
        self.assertEqual(sum(1 for f in a.findings if f["secret"]), 2)
        with open(a.files["secrets"]) as f:
            stored = json.load(f)
        self.assertEqual(stored["ArtifactName"], "image sha256:" + SHA_A)  # no path of this job

    def test_secrets_cut_at_100_in_the_record(self):
        many = {"SchemaVersion": 2, "ArtifactName": "x", "Results": [
            {"Target": "f", "Class": "secret", "Secrets": [
                {"RuleID": "r%d" % i, "Category": "c", "Severity": "HIGH", "Title": "t", "StartLine": i, "EndLine": i}
                for i in range(150)]}]}
        rig = Rig(self.tmp + "-3", reduced=many)
        self.addCleanup(shutil.rmtree, self.tmp + "-3", ignore_errors=True)
        a = rig.run([image_item()])[SHA_A]
        self.assertEqual((len(a.secrets), a.secrets_total), (analyse.SECRETS_MAX, 150))
        with open(a.files["secrets"]) as f:
            self.assertEqual(sum(len(r["Secrets"]) for r in json.load(f)["Results"]), 150)

    def test_secrets_truncated_carries_trivys_flag(self):
        a = self.rig.run([image_item()])[SHA_A]
        self.assertEqual((a.secrets_total, a.secrets_truncated), (2, False))
        raw = {"SchemaVersion": 2, "ArtifactName": "x", "Results": [
            {"Target": "f", "Class": "secret", "Secrets": [
                {"RuleID": "r%d" % i, "Category": "c", "Severity": "HIGH", "Title": "t", "StartLine": i, "EndLine": i}
                for i in range(sbom.SECRETS_KEEP + 50)]}]}
        rig = Rig(self.tmp + "-5", reduced=sbom.reduce_trivy(raw))
        self.addCleanup(shutil.rmtree, self.tmp + "-5", ignore_errors=True)
        a = rig.run([image_item()])[SHA_A]
        self.assertEqual((a.secrets_total, a.secrets_truncated, len(a.secrets)),
                         (sbom.SECRETS_KEEP, True, analyse.SECRETS_MAX))
        with open(a.files["secrets"]) as f:
            self.assertTrue(json.load(f)["Truncated"])  # the stored file says so too

    def test_ubuntu_distro_covered_when_db_lists_it(self):
        a = self.rig.run([image_item()])[SHA_A]
        self.assertEqual(a.coverage, [{"distro": "ubuntu", "version": "24.04", "covered": True}])

    def test_unknown_distro_not_covered(self):
        self.rig.doc_factory = lambda: grype_doc(("madeup", "1.0"))
        a = self.rig.run([image_item()])[SHA_A]
        self.assertFalse(a.coverage[0]["covered"])
        # The same distro IS covered while the database lists it: the OS table decides, not a fixed list.
        rig = Rig(self.tmp + "-4", doc=lambda: grype_doc(("madeup", "1.0")), db=make_db(ROWS | {("madeup", "1")}))
        self.addCleanup(shutil.rmtree, self.tmp + "-4", ignore_errors=True)
        self.assertTrue(rig.run([image_item()])[SHA_A].coverage[0]["covered"])

    def test_grype_doc_not_kept(self):
        # Two subjects: the first document must be gone when the second scan starts, and both at the end.
        out = self.rig.run([image_item(shas=(SHA_A, SHA_B))])
        gc.collect()
        self.assertEqual(self.rig.alive_at_scan, [False])
        self.assertEqual([ref() for ref in self.rig.docs], [None, None])
        # Inside Trivy's run (after grype, before the next subject) every document so far is already dead.
        self.assertEqual(self.rig.alive_at_trivy, [[False], [False, False]])
        for a in out.values():  # and nothing on the Analysis points at a parsed document either
            self.assertFalse(any(isinstance(v, Doc) for v in vars(a).values()))

    def test_summary_from_the_document(self):
        self.rig.doc_factory = lambda: grype_doc(matches=[
            match("CVE-1", "Critical"), match("CVE-2", "High", state="not-fixed"), match("CVE-3", "Low"),
            match("CVE-4", "Strange")])
        a = self.rig.run([image_item()])[SHA_A]
        self.assertEqual(a.counts, {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 0, "LOW": 1, "NEGLIGIBLE": 0, "UNKNOWN": 1})
        self.assertEqual([(g["id"], g["fix"]) for g in a.gated], [("CVE-1", "fixed"), ("CVE-2", "not-fixed")])
        grype_ids = {f["id"] for f in a.findings if f["scanner"] == "grype"}
        self.assertEqual(grype_ids, {"CVE-1", "CVE-2", "CVE-3", "CVE-4"})  # the full list, not just gated

    def test_findings_of_a_wrong_shape_fail_the_subject(self):
        self.rig.doc_factory = lambda: Doc(matches=[{"vulnerability": {"id": "x", "fix": 5}}], distro=[1])
        a = self.rig.run([image_item()])[SHA_A]
        self.assertEqual((a.status, a.code), ("failed", "VULN_SCAN_FAILED"))
        gc.collect()
        self.assertEqual([ref() for ref in self.rig.docs], [None])


class RealGrypeTests(unittest.TestCase):
    """The same summary when the real Grype reads the report in its child process (#125)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="analyse-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_the_summary_comes_back_from_the_child_and_the_report_stays_on_disk(self):
        rig = Rig(self.tmp, real_grype=True, doc=lambda: grype_doc(matches=[
            match("CVE-1", "Critical"), match("CVE-2", "High", state="not-fixed"), match("CVE-3", "Low")]))
        a = rig.run([image_item()])[SHA_A]
        self.assertEqual(a.status, "ok")
        self.assertEqual(a.counts, {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 0, "LOW": 1, "NEGLIGIBLE": 0, "UNKNOWN": 0})
        self.assertEqual([(g["id"], g["fix"]) for g in a.gated], [("CVE-1", "fixed"), ("CVE-2", "not-fixed")])
        self.assertEqual(a.coverage, [{"distro": "ubuntu", "version": "24.04", "covered": True}])
        self.assertEqual({f["id"] for f in a.findings if f["scanner"] == "grype"}, {"CVE-1", "CVE-2", "CVE-3"})
        with open(a.files["grype"]) as f:
            self.assertEqual(len(json.load(f)["matches"]), 3)
        for v in vars(a).values():
            self.assertFalse(isinstance(v, dict) and "matches" in v)
        # The child also wrote the page's trimmed copy beside the full JSON.
        self.assertEqual(a.files["grype_page"], os.path.join(os.path.dirname(a.files["grype"]), "grype-page.json"))
        with open(a.files["grype_page"]) as f:
            self.assertEqual([m["vulnerability"]["id"] for m in json.load(f)["matches"]], ["CVE-1", "CVE-2", "CVE-3"])

    def test_a_wrong_shape_fails_the_subject_with_the_same_code_and_detail(self):
        rig = Rig(self.tmp, real_grype=True,
                  doc=lambda: Doc(matches=[{"vulnerability": {"id": "x", "fix": 5}}], distro=[1]))
        a = rig.run([image_item()])[SHA_A]
        self.assertEqual((a.status, a.code), ("failed", "VULN_SCAN_FAILED"))
        self.assertEqual(a.detail, "grype's JSON is not in a shape the findings reader accepts")

    def test_a_report_with_no_matches_list_fails_the_subject(self):
        rig = Rig(self.tmp, real_grype=True, doc=lambda: Doc(distro={}))
        a = rig.run([image_item()])[SHA_A]
        self.assertEqual((a.status, a.code), ("failed", "VULN_SCAN_FAILED"))
        self.assertEqual(a.detail, "grype exited 0 but its JSON has no matches list")


class PageCopyTests(unittest.TestCase):
    """`page_copy_of`: only what the page reads, and the page reads the same from it (#125)."""

    def full(self):
        m = match("CVE-1", "High", package="openssl", version="1:3.5.1-1", state="fixed")
        m["vulnerability"].update(fix={"state": "fixed", "versions": ["1:3.5.2-1"]}, description="x" * 5000,
                                  urls=["https://example.invalid"], cvss=[{"vector": "AV:N"}])
        m["artifact"].update(locations=[{"path": "/var/lib/rpm"}], purl="pkg:rpm/openssl", cpes=["cpe:x"])
        m["matchDetails"] = [{"type": "exact-direct-match", "searchedBy": {"x": "y" * 5000}}]
        m["relatedVulnerabilities"] = [{"id": "CVE-1", "description": "z" * 5000}]
        doc = grype_doc(distro=("almalinux", "10.1"), matches=[m, match("GHSA-1", "Low", state="not-fixed")])
        doc.update(source={"target": "/job/path"}, descriptor={"name": "grype", "db": {"built": "x"}})
        return doc

    def test_it_keeps_only_the_fields_the_page_reads(self):
        copy = analyse.page_copy_of(self.full())
        self.assertEqual(sorted(copy), ["distro", "matches"])
        self.assertEqual(copy["distro"], {"name": "almalinux", "version": "10.1"})
        self.assertEqual(copy["matches"][0], {
            "vulnerability": {"id": "CVE-1", "severity": "High", "fix": {"state": "fixed", "versions": ["1:3.5.2-1"]}},
            "artifact": {"name": "openssl", "version": "1:3.5.1-1", "type": "deb"}})
        self.assertLess(len(json.dumps(copy)), len(json.dumps(self.full())) / 10)

    def test_the_page_reads_the_same_findings_and_coverage_from_it(self):
        full = self.full()
        copy = json.loads(json.dumps(analyse.page_copy_of(full)))
        rows = [["almalinux", "10"]]
        self.assertEqual(vuln_gate.grype_findings(copy), vuln_gate.grype_findings(full))
        self.assertEqual(vuln_gate.coverage("grype", copy, rows), vuln_gate.coverage("grype", full, rows))
        self.assertEqual(vuln_gate.scanner_of(copy), "grype")

    def test_odd_shapes_pass_through_as_grype_wrote_them(self):
        doc = Doc(matches=[{"vulnerability": {"id": "x", "fix": 5}}, "junk"], distro=[1])
        self.assertEqual(analyse.page_copy_of(doc),
                         {"distro": [1], "matches": [{"vulnerability": {"id": "x"}, "artifact": {}}]})
        self.assertEqual(analyse.page_copy_of(Doc(matches=[])), {"distro": None, "matches": []})


class GatedTests(unittest.TestCase):
    def test_gated_lists_high_and_critical_with_fix_state(self):
        doc = grype_doc(matches=[match("CVE-9", "High", "b", "2", "wont-fix"), match("CVE-1", "Critical", "a", "1"),
                                 match("CVE-5", "Medium"), match("CVE-1", "Critical", "a", "1"),
                                 match("CVE-7", "High", state="")])
        rows, cut = gated_of(doc)
        self.assertEqual(rows, [{"id": "CVE-1", "package": "a", "version": "1", "severity": "CRITICAL", "fix": "fixed"},
                                {"id": "CVE-7", "package": "pkg", "version": "1.0", "severity": "HIGH", "fix": "unknown"},
                                {"id": "CVE-9", "package": "b", "version": "2", "severity": "HIGH", "fix": "wont-fix"}])
        self.assertFalse(cut)

    def test_gated_cut_at_500_sets_truncated(self):
        doc = grype_doc(matches=[match("CVE-%04d" % i, "High") for i in range(600)] + [match("CVE-X", "Critical")])
        rows, cut = gated_of(doc)
        self.assertEqual(len(rows), analyse.GATED_MAX)
        self.assertTrue(cut)
        self.assertEqual(rows[0]["id"], "CVE-X")  # the worst are kept

    def test_exactly_500_is_not_truncated(self):
        rows, cut = gated_of(grype_doc(matches=[match("CVE-%04d" % i, "High") for i in range(500)]))
        self.assertEqual((len(rows), cut), (500, False))

    def test_hostile_names_are_cleaned_and_cut(self):
        rows, _ = gated_of(grype_doc(matches=[match("CVE-1", "High", "bad\x07name" + "z" * 500)]))
        self.assertNotIn("\x07", rows[0]["package"])
        self.assertEqual(len(rows[0]["package"]), 200)

    def test_odd_documents_do_not_crash(self):
        for doc in ({}, {"matches": None}, {"matches": [1, "x", None, {}, {"vulnerability": 3}]}, []):
            self.assertEqual(gated_of(doc), ([], False))
            # Only the two dict matches are read. Each has no usable severity, so each is UNKNOWN. Neither
            # has an ID, package or version, so they share one key and, as on the page, are one finding.
            self.assertEqual(sum(counts_of(doc).values()), 1 if isinstance(doc, dict) and doc.get("matches") else 0)

    def test_counts_count_a_finding_once_when_grype_matches_it_at_two_locations(self):
        # A bootc image holds each file twice: at its path and as an ostree object (#138).
        def at(path, **kw):
            m = match("CVE-1", "Critical", "podman", "5.0", **kw)
            m["artifact"]["locations"] = [{"path": path}]
            return m
        doc = grype_doc(matches=[at("/usr/bin/podman"), at("/sysroot/ostree/repo/objects/ab/cdef.file"),
                                 match("CVE-2", "High")])
        self.assertEqual(counts_of(doc), {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 0, "LOW": 0, "NEGLIGIBLE": 0, "UNKNOWN": 0})

    def test_counts_count_two_versions_of_one_package_twice(self):
        doc = grype_doc(matches=[match("CVE-1", "High", "podman", "5.0"), match("CVE-1", "High", "podman", "5.1")])
        self.assertEqual(counts_of(doc)["HIGH"], 2)

    def test_counts_ignore_an_rpm_epoch_like_the_page_does(self):
        doc = grype_doc(matches=[match("CVE-1", "High", "bash", "1:5.2"), match("CVE-1", "High", "bash", "5.2")])
        self.assertEqual(counts_of(doc)["HIGH"], 1)

    def test_counts_keep_the_worse_rating_when_duplicates_disagree(self):
        doc = grype_doc(matches=[match("CVE-1", "Medium"), match("CVE-1", "Critical"), match("CVE-1", "Low")])
        self.assertEqual(counts_of(doc), {"CRITICAL": 1, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "NEGLIGIBLE": 0, "UNKNOWN": 0})

    def test_counts_agree_with_the_page_merge(self):
        doc = grype_doc(matches=[match("CVE-1", "Critical", "a", "1"), match("CVE-1", "Critical", "a", "1"),
                                 match("CVE-1", "Critical", "a", "2"), match("CVE-3", "Low", "c", "1"),
                                 match("CVE-3", "Low", "c", "1"), match("CVE-4", "Strange", "d", "1")])
        merged = vuln_gate.merge(vuln_gate.grype_findings(doc))
        want = dict.fromkeys(analyse.SEVERITIES, 0)
        for f in merged:
            want[f["severity"] if f["severity"] in want else "UNKNOWN"] += 1
        self.assertEqual(counts_of(doc), want)

    def test_coverage_of_an_rpm_uses_the_given_distro(self):
        self.assertEqual(coverage_of({"matches": []}, ROWS, "almalinux:10"),
                         [{"distro": "almalinux", "version": "10", "covered": True}])
        self.assertEqual(coverage_of({"matches": []}, ROWS, None), [{"distro": "", "version": "", "covered": False}])
        self.assertEqual(coverage_of({"distro": "x"}, ROWS, None)[0]["covered"], False)

    def test_coverage_names_are_cleaned(self):
        out = coverage_of({"distro": {"name": "ub\x07untu", "version": "24.04" + "9" * 400}}, ROWS)
        self.assertNotIn("\x07", out[0]["distro"])
        self.assertEqual(len(out[0]["version"]), 200)


class RpmTests(Base):
    def run_rpm(self, rig=None, item=None):
        rig = rig or self.rig
        item = item or rpm_item()
        return rig.run([item], dm_for((item["path"], "file", RPM_REC)), RPM_DROP)

    def test_rpm_distro_comes_from_the_dist_tag(self):
        self.rig.doc_factory = lambda: grype_doc(None)  # no distro in grype's own output
        a = self.run_rpm()[RPM_SHA]
        self.assertEqual(self.rig.grype_calls, ["almalinux:10"])
        self.assertEqual(a.coverage, [{"distro": "almalinux", "version": "10", "covered": True}])
        self.assertEqual(self.rig.rpm_argv[:3], ["rpm", "-qp", "--qf"])
        self.assertEqual(self.rig.trivy_calls, [])  # secrets are an image scan
        self.assertEqual(a.kind, "rpm")
        self.assertNotIn("secrets", a.files)

    def test_rpm_without_dist_tag_not_covered(self):
        self.rig.release = b"1.fc40"
        self.rig.doc_factory = lambda: grype_doc(None)
        a = self.run_rpm()[RPM_SHA]
        self.assertEqual(self.rig.grype_calls, [None])
        self.assertEqual(a.coverage, [{"distro": "", "version": "", "covered": False}])
        self.assertEqual(a.status, "ok")

    def test_rpm_is_unpacked_beside_the_package_and_syft_scans_the_parent(self):
        self.run_rpm()
        rpm, tree = self.rig.unpacked
        self.assertEqual(os.path.dirname(rpm), os.path.dirname(tree))
        self.assertEqual(os.path.basename(rpm), "a-1.0-1.el10.x86_64.rpm")
        self.assertEqual(self.rig.syft_calls, ["dir:" + os.path.dirname(rpm)])
        self.assertEqual(self.rig.syft_names, ["vet-" + RPM_SHA[:12]])

    def test_a_name_with_odd_characters_is_stored_as_package_rpm(self):
        self.run_rpm(item=rpm_item("content/-x y\n.rpm"))
        self.assertEqual(os.path.basename(self.rig.unpacked[0]), "package.rpm")

    def test_cut_payload_is_stage_failed(self):
        self.rig.unpack_counts["cut"] = True
        a = self.run_rpm()[RPM_SHA]
        self.assertEqual((a.status, a.code), ("failed", "STAGE_FAILED"))
        self.assertEqual(self.rig.syft_calls, [])  # a partial tree would give a wrong SBOM

    def test_unreadable_payload_is_stage_failed(self):
        self.rig.unpack_counts["unreadable"] = True
        a = self.run_rpm()[RPM_SHA]
        self.assertEqual((a.status, a.code), ("failed", "STAGE_FAILED"))
        self.assertEqual(self.rig.syft_calls, [])

    def test_unreadable_header_is_stage_failed(self):
        self.rig.release = None
        self.assertEqual(self.run_rpm()[RPM_SHA].code, "STAGE_FAILED")

    def test_same_sha256_analysed_once(self):
        one, two = rpm_item("content/a.rpm"), rpm_item("content/b.rpm")
        dm = dm_for(("content/a.rpm", "file", RPM_REC), ("content/b.rpm", "file", RPM_REC))
        out = self.rig.run([one, two], dm, RPM_DROP)
        self.assertEqual(list(out), [RPM_SHA])
        self.assertEqual(len(self.rig.syft_calls), 1)

    def test_a_missing_rpm_is_a_map_fault_not_a_failed_subject(self):
        from drop_map import MapError

        class Wrong:
            def size(self, *a):
                return 3

            def download(self, repo, path, dest):
                with open(dest, "wb") as f:
                    f.write(b"other bytes")
        self.rig.ctx.nexus = Wrong()
        self.rig.analysing.nexus = Wrong()
        with self.assertRaises(MapError):
            self.run_rpm()


class NoteVerdictTests(Base):
    def test_note_verdict_goes_to_the_picker(self):
        self.rig.analysing.note_verdict("drop-20261121-1-feed", {"x": 1})
        self.assertEqual(self.rig.noted, ("drop-20261121-1-feed", {"x": 1}))

    def test_bad_drop_name_is_refused(self):
        with self.assertRaises(ValueError):
            self.rig.analysing.analyse_drop("../x", dm_for(), None, [])

    def test_branch_root_is_in_the_drops_folder_and_goes_with_discard(self):
        root = self.rig.analysing.branch_root(DROP)
        self.assertEqual(root, os.path.join(self.rig.analysing.root, "analyse", DROP, "branch"))
        os.makedirs(root)
        self.rig.analysing.discard(DROP)
        self.assertFalse(os.path.exists(root))

    def test_write_reports_stages_branch_files_under_branch_root(self):
        base = os.path.join(self.tmp, "src")
        os.makedirs(base)
        secrets = os.path.join(base, "secrets.json")
        with open(secrets, "w") as f:
            f.write("{}")
        sha = "a" * 64
        art = os.path.join(self.tmp, "artifacts")
        out = self.rig.analysing.write_reports(DROP, {sha: analyse.Analysis("ok", kind="image", files={"secrets": secrets})}, art)
        (entry,) = out[sha]
        self.assertEqual((entry["kind"], entry["location"]), ("secret-scan", "branch"))
        staged = os.path.join(self.rig.analysing.branch_root(DROP), *entry["path"].split("/"))
        self.assertTrue(os.path.isfile(staged))
        self.assertFalse(os.path.exists(art))  # nothing for the artifacts: there was no SBOM
        self.rig.analysing.discard(DROP)
        self.assertFalse(os.path.exists(staged))

    def test_discard_removes_the_drops_files(self):
        a = self.rig.run([image_item()])[SHA_A]
        self.rig.analysing.discard(DROP)
        self.assertFalse(os.path.exists(a.files["spdx"]))
        self.rig.analysing.discard(DROP)  # twice is fine


if __name__ == "__main__":
    unittest.main()
