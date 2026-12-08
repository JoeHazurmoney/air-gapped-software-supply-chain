"""Tests for bin/records.py (story P1-F4-S4, #87).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

Verdicts are plain dicts in the shape vet_drops.vet_drop writes. Each item also carries the
`subjects` list that `records.subjects(item)` gives, which is what vet_drops adds before `build`.
"""
import copy
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import check_ocp  # noqa: E402
import checks  # noqa: E402
import jsonschema  # noqa: E402
import policy  # noqa: E402
import records  # noqa: E402
from analyse import Analysis  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from drop_map import Item  # noqa: E402
from test_check_ocp import FakeNexus, entry as ocp_entry, good_members, sha, tar_bytes  # noqa: E402

SCHEMA = os.path.join(HERE, "fixtures", "vetting-record.schema.json")
H1, H2, H3, H4 = "1" * 64, "2" * 64, "3" * 64, "4" * 64
DROP = "drop-20261125-91-raw"
COMMIT = "c" * 40
PIPELINE = {"project": "vetting/vetting", "id": 7, "url": "https://git.example/p/7", "job_id": 9,
            "source": "schedule", "started_by": {"login": "root", "id": 1}}
ENV = {"CI_PROJECT_PATH": "vetting/vetting", "CI_PIPELINE_ID": "7", "CI_PIPELINE_URL": "https://git.example/p/7",
       "CI_JOB_ID": "9", "CI_PIPELINE_SOURCE": "schedule", "GITLAB_USER_LOGIN": "root", "GITLAB_USER_ID": "1"}
CHECKS = [{"name": "malware-scan", "result": "passed", "code": None, "detail": "scanned"},
          {"name": "sha256", "result": "passed", "code": None, "detail": "ok"}]
SCAN_DB = {"feed_drop": "drop-20261120-5-feed",
           "files": [{"name": "daily.cvd", "sha256": H2, "version": "28000", "build_time": "2026-11-24T01:00:00Z",
                      "signatures": 100, "flevel": 90, "extra": "dropped"}],
           "age_days": -1, "notes": ["n"], "extra": "dropped"}
validate = records.load_validator(SCHEMA)


def item_dict(item, **extra):
    """An item as vet_drops writes it, plus the subjects."""
    out = {"path": item.path, "kind": item.kind, "sha256": item.sha256, "product_id": item.product_id,
           "record_path": item.record_path, "checks": copy.deepcopy(CHECKS), "verdict": "passed",
           "code": None, "notes": [], "subjects": records.subjects(item)}
    out.update(extra)
    return out


def verdict(*items, **extra):
    out = {"schema": 1, "drop": DROP, "vetted_at": "2026-11-26T01:02:03Z", "pipeline_url": "https://x/p/7",
           "catalog_commit": COMMIT, "tools": [{"name": "python3", "version": "3.12.1"}],
           "tools_image": "registry/vet-tools@sha256:" + "a" * 64, "drop_check": {"result": "passed"},
           "items": [item_dict(i) if isinstance(i, Item) else i for i in items],
           "summary": {"passed": len(items), "rejected": 0, "not-checkable": 0}}
    out.update(extra)
    return out


def file_item(path="content/raw/p/a.bin", sha=H1, **kw):
    return Item(path, "file", sha256=sha, qpath="sha256/%s/x" % sha, **kw)


def ocp_item():
    files = [("content/ocp/s/mirror_%02d.tar" % n, h, "sha256/%s/m" % h) for n, h in enumerate((H3, H1, H2))]
    return Item("content/ocp/s", "ocp", files=files)


def build_valid(v):
    out = records.build(v, PIPELINE)
    for _, rec in out:
        validate(rec)
    return out


class SubjectsTest(unittest.TestCase):
    def test_file(self):
        self.assertEqual(records.subjects(file_item()),
                         [{"kind": "file", "sha256": H1, "drop_path": "content/raw/p/a.bin"}])

    def test_image_one_per_platform_sorted_by_digest(self):
        item = Item("content/oci/p", "image", images=[
            {"platform": "linux/arm64", "digest": "sha256:" + H2, "tag": "1"},
            {"platform": "linux/amd64", "digest": "sha256:" + H1, "tag": "1"}])
        self.assertEqual(records.subjects(item), [
            {"kind": "image", "sha256": H1, "drop_path": "content/oci/p", "platform": "linux/amd64"},
            {"kind": "image", "sha256": H2, "drop_path": "content/oci/p", "platform": "linux/arm64"}])

    def test_ocp_one_per_member_sorted_by_path(self):
        got = records.subjects(ocp_item())
        self.assertEqual([s["drop_path"] for s in got], ["content/ocp/s/mirror_00.tar", "content/ocp/s/mirror_01.tar",
                                                         "content/ocp/s/mirror_02.tar"])
        self.assertEqual({s["kind"] for s in got}, {"ocp-archive"})


class SubjectDigestsTest(unittest.TestCase):
    D = {"sha384": "ab" * 48, "sha512": "cd" * 64}

    def test_file_subject_carries_the_items_digests(self):
        [s] = records.subjects(file_item(digests=self.D))
        self.assertEqual(s["digests"], self.D)

    def test_no_digests_means_no_key(self):
        self.assertEqual(records.subjects(file_item(digests=None)),
                         [{"kind": "file", "sha256": H1, "drop_path": "content/raw/p/a.bin"}])

    def test_record_carries_digests_and_validates(self):
        [(_, rec)] = build_valid(verdict(file_item(digests=self.D)))
        self.assertEqual(rec["subject"]["digests"], self.D)

    def test_records_without_digests_are_unchanged(self):
        [(_, rec)] = build_valid(verdict(file_item()))
        self.assertNotIn("digests", rec["subject"])

    def test_schema_refuses_digests_on_image_and_ocp_subjects(self):
        image = Item("content/oci/p", "image", images=[
            {"platform": "linux/amd64", "digest": "sha256:" + H1, "tag": "1"}])
        for item in (image, ocp_item()):
            [(_, rec), *_] = build_valid(verdict(item))
            rec["subject"]["digests"] = dict(self.D)
            with self.assertRaises(records.RecordInvalid):
                validate(rec)


class BuildTest(unittest.TestCase):
    def test_file_item_gives_one_record(self):
        [(path, rec)] = build_valid(verdict(file_item()))
        self.assertRegex(path, r"^records/sha256/%s/%s/%s/[0-9a-f]{16}\.json$" % (H1[:2], H1, DROP))
        self.assertEqual(rec["subject"], {"kind": "file", "sha256": H1, "drop_path": "content/raw/p/a.bin",
                                          "item_path": "content/raw/p/a.bin"})

    def test_image_item_gives_one_record_per_platform(self):
        item = Item("content/oci/p", "image", images=[
            {"platform": "linux/amd64", "digest": "sha256:" + H1, "tag": "1"},
            {"platform": "linux/arm64", "digest": "sha256:" + H2, "tag": "1"}])
        out = build_valid(verdict(item))
        self.assertEqual([(r["subject"]["sha256"], r["subject"]["platform"]) for _, r in out],
                         [(H1, "linux/amd64"), (H2, "linux/arm64")])
        self.assertEqual({r["subject"]["kind"] for _, r in out}, {"image"})
        self.assertEqual(len({p for p, _ in out}), 2)

    def test_ocp_item_gives_one_record_per_archive_each_with_the_set(self):
        out = build_valid(verdict(ocp_item()))
        self.assertEqual(len(out), 3)
        every = [{"path": "content/ocp/s/mirror_0%d.tar" % n, "sha256": h} for n, h in enumerate((H3, H1, H2))]
        for _, rec in out:
            self.assertEqual(rec["subject"]["kind"], "ocp-archive")
            self.assertEqual(len(rec["subject"]["set"]), 3)
            self.assertEqual(rec["subject"]["set"], every)
            self.assertEqual(rec["subject"]["item_path"], "content/ocp/s")
            self.assertEqual(rec["checks"], CHECKS)

    def test_same_bytes_two_paths_two_records(self):
        out = build_valid(verdict(file_item("content/raw/p/a.bin"), file_item("content/raw/p/b.bin")))
        paths = [p for p, _ in out]
        self.assertEqual(len(set(paths)), 2)
        self.assertEqual({os.path.dirname(p) for p in paths}, {"records/sha256/%s/%s/%s" % (H1[:2], H1, DROP)})

    def test_record_copies_checks_verdict_code_notes_exactly(self):
        checks_ = [{"name": "sha256", "result": "failed", "code": "HASH_MISMATCH", "detail": "d"},
                   {"name": "key", "result": "not-checkable", "code": "NO_PIN", "detail": "e"}]
        item = item_dict(file_item(), checks=checks_, verdict="rejected", code="HASH_MISMATCH", notes=["a", "b"])
        [(_, rec)] = build_valid(verdict(item))
        self.assertEqual((rec["checks"], rec["verdict"], rec["code"], rec["notes"]),
                         (checks_, "rejected", "HASH_MISMATCH", ["a", "b"]))

    def test_not_checkable_item_with_a_code_validates(self):
        c = [{"name": "method", "result": "not-checkable", "code": "METHOD_NOT_SUPPORTED", "detail": "d"}]
        item = item_dict(file_item(), checks=c, verdict="not-checkable", code="METHOD_NOT_SUPPORTED")
        build_valid(verdict(item))

    def test_record_carries_tools_commit_time_and_pipeline(self):
        v = verdict(file_item())
        [(_, rec)] = build_valid(v)
        self.assertEqual(rec["schema_version"], 1)
        self.assertEqual(rec["drop"], DROP)
        self.assertEqual(rec["tools"], v["tools"])
        self.assertEqual(rec["tools_image"], v["tools_image"])
        self.assertEqual(rec["catalog_commit"], COMMIT)
        self.assertEqual(rec["vetted_at"], "2026-11-26T01:02:03Z")
        self.assertEqual(rec["pipeline"], PIPELINE)
        self.assertIsNot(rec["pipeline"], PIPELINE)

    def test_build_never_sets_approval(self):
        for _, rec in build_valid(verdict(file_item(), ocp_item())):
            self.assertNotIn("approval", rec)

    def test_failed_drop_check_gives_no_records(self):
        v = verdict(drop_check={"result": "failed", "code": "BAD_MAP", "message": "m", "paths": []})
        v["items"] = []
        self.assertEqual(records.build(v, PIPELINE), [])

    def test_path_uses_only_hashes_and_the_drop(self):
        path = records.path_for(DROP, {"sha256": H1, "drop_path": "../../x\n"})
        self.assertRegex(path, r"^records/sha256/[0-9a-f]{2}/[0-9a-f]{64}/drop-[0-9]{8}-[0-9]+(-[a-z]+)?/"
                               r"[0-9a-f]{16}\.json$")
        self.assertNotIn("x", path.split("/")[-1])

    def test_path_split_folder_is_the_first_two_digits_of_the_hash(self):
        for sha in (H1, H2, H3):
            parts = records.path_for(DROP, {"sha256": sha, "drop_path": "p"}).split("/")
            self.assertEqual(parts[:2], ["records", "sha256"])
            self.assertEqual(parts[2], sha[:2])
            self.assertEqual(parts[3], sha)
            self.assertEqual(parts[4], DROP)
            self.assertEqual(len(parts), 6)

    def test_path_survives_a_lone_surrogate(self):
        self.assertTrue(records.path_for(DROP, {"sha256": H1, "drop_path": "a\udcffb"}).endswith(".json"))


class ProductIdTest(unittest.TestCase):
    def one(self, **extra):
        [(_, rec)] = build_valid(verdict(item_dict(file_item(), **extra)))
        return rec

    def test_dmz_label_when_no_catalog_match_key(self):
        self.assertEqual(self.one(product_id="rhel-9-baseos")["product_id"], "rhel-9-baseos")
        self.assertNotIn("catalog_match", self.one(product_id="rhel-9-baseos"))

    def test_product_id_outside_id_pattern_is_null(self):
        for bad in ("A" * 300, "Prod One", "pröd", 7, "ab\n", None, ""):
            self.assertIsNone(self.one(product_id=bad)["product_id"], repr(bad))

    def test_catalog_match_wins_over_the_dmz_label(self):
        match = {"entry": "rhel-9-baseos", "by": "nevra", "value": "bash-0:5.1-1.el9.x86_64", "x": 1}
        rec = self.one(product_id="dmz-label", catalog_match=match)
        self.assertEqual(rec["product_id"], "rhel-9-baseos")
        self.assertEqual(rec["catalog_match"], {"entry": "rhel-9-baseos", "by": "nevra",
                                                "value": "bash-0:5.1-1.el9.x86_64"})

    def test_null_catalog_match_means_no_product_whatever_the_label(self):
        rec = self.one(product_id="dmz-label", catalog_match=None)
        self.assertIsNone(rec["product_id"])
        self.assertIsNone(rec["catalog_match"])

    def test_bad_catalog_entry_id_is_null_product_and_the_match_fails_the_schema(self):
        """The entry id comes from the reviewed catalog, so a bad one is a bug and must be loud."""
        item = item_dict(file_item(), catalog_match={"entry": "Bad Id", "by": "nevra", "value": "v"},
                         product_id="ok-label")
        [(_, rec)] = records.build(verdict(item), PIPELINE)
        self.assertIsNone(rec["product_id"])
        with self.assertRaises(records.RecordInvalid):
            validate(rec)


class ScanDbTest(unittest.TestCase):
    def test_copied_by_explicit_keys(self):
        [(_, rec)] = build_valid(verdict(file_item(), scan_db=copy.deepcopy(SCAN_DB)))
        self.assertEqual(rec["scan_db"]["age_days"], -1)
        self.assertEqual(rec["scan_db"]["feed_drop"], "drop-20261120-5-feed")
        self.assertNotIn("extra", rec["scan_db"])
        self.assertNotIn("extra", rec["scan_db"]["files"][0])
        self.assertEqual(rec["scan_db"]["files"][0]["signatures"], 100)

    def test_null_age_is_kept(self):
        db = dict(copy.deepcopy(SCAN_DB), age_days=None)
        [(_, rec)] = build_valid(verdict(file_item(), scan_db=db))
        self.assertIsNone(rec["scan_db"]["age_days"])

    def test_no_scan_db_means_no_key(self):
        [(_, rec)] = build_valid(verdict(file_item()))
        self.assertNotIn("scan_db", rec)

    def test_record_does_not_share_the_verdicts_lists(self):
        v = verdict(file_item(), scan_db=copy.deepcopy(SCAN_DB))
        [(_, rec)] = records.build(v, PIPELINE)
        rec["scan_db"]["files"].append("x")
        rec["checks"].append("x")
        self.assertEqual(len(v["scan_db"]["files"]), 1)
        self.assertEqual(len(v["items"][0]["checks"]), 2)


class RealCheckNamesTest(unittest.TestCase):
    def test_real_check_ocp_names_validate(self):
        """check_ocp emits `additional_images`, with an underscore. A record must accept it."""
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        data = tar_bytes(good_members())
        q = "drop-1/content/ocp/ocp-operators/mirror_00.tar"
        item = Item("content/ocp/ocp-operators", "ocp", files=[("content/ocp/ocp-operators/mirror_00.tar", sha(data), q)])
        ctx = checks.Ctx(FakeNexus({q: data}), None, None, work, None)
        cs = check_ocp.check_ocp(item, ocp_entry(), ctx)
        self.assertIn("additional_images", [c.name for c in cs])
        item_json = item_dict(item, checks=[c.to_json() for c in cs])
        item_json["notes"] = list(check_ocp.NOTES)
        [(_, rec)] = build_valid(verdict(item_json))
        self.assertEqual([c["name"] for c in rec["checks"]], [c.name for c in cs])


class RunInfoTest(unittest.TestCase):
    def test_run_info_reads_gitlab_variables(self):
        info = records.run_info(ENV)
        self.assertEqual(info, PIPELINE)
        self.assertEqual(info["source"], "schedule")
        self.assertEqual(info["started_by"], {"login": "root", "id": 1})
        for n in (info["id"], info["job_id"], info["started_by"]["id"]):
            self.assertIs(type(n), int)

    def test_web_source_is_allowed(self):
        self.assertEqual(records.run_info(dict(ENV, CI_PIPELINE_SOURCE="web"))["source"], "web")

    def test_pipeline_source_is_allowed(self):
        # A merge to the vet catalog starts vetting with source "pipeline" (P1-F4-S6).
        self.assertEqual(records.run_info(dict(ENV, CI_PIPELINE_SOURCE="pipeline"))["source"], "pipeline")

    def test_run_info_missing_or_bad_id_raises(self):
        missing = dict(ENV)
        del missing["GITLAB_USER_LOGIN"]
        with self.assertRaises(records.RunInfoError):
            records.run_info(missing)
        for bad in ("0", "x", "-3", "", "1.5", "٣", "7\n"):
            for name in ("CI_PIPELINE_ID", "CI_JOB_ID", "GITLAB_USER_ID"):
                with self.assertRaises(records.RunInfoError, msg="%s=%r" % (name, bad)):
                    records.run_info(dict(ENV, **{name: bad}))

    def test_a_huge_id_is_a_run_info_error_not_a_bare_value_error(self):
        for name in ("CI_PIPELINE_ID", "CI_JOB_ID", "GITLAB_USER_ID"):
            for big in ("9" * 19, "9" * 5000):  # int() refuses 5000 digits with a plain ValueError
                with self.assertRaises(records.RunInfoError, msg="%s=%d digits" % (name, len(big))):
                    records.run_info(dict(ENV, **{name: big}))
        self.assertEqual(records.run_info(dict(ENV, CI_PIPELINE_ID="9" * 18))["id"], 10 ** 18 - 1)

    def test_each_variable_is_needed(self):
        for name in ENV:
            env = dict(ENV)
            del env[name]
            with self.assertRaises(records.RunInfoError, msg=name):
                records.run_info(env)

    def test_source_outside_schedule_web_and_pipeline_raises(self):
        for bad in ("push", "api", "merge_request_event", "trigger"):
            with self.assertRaises(records.RunInfoError):
                records.run_info(dict(ENV, CI_PIPELINE_SOURCE=bad))

    def test_pipeline_url_must_be_https(self):
        for bad in ("http://git.example/p/7", "git.example/p/7", "ftp://x", "HTTPS://x", " https://x"):
            with self.assertRaises(records.RunInfoError, msg=bad):
                records.run_info(dict(ENV, CI_PIPELINE_URL=bad))

    def test_run_info_is_a_value_error(self):
        self.assertTrue(issubclass(records.RunInfoError, ValueError))


class AnalysisRecordTest(unittest.TestCase):
    """The record's `analysis` and `reports` (story P1-F4-S5)."""

    DB = {"feed_drop": "drop-20261120-5-feed", "sha256": H2, "built": "2026-11-20T01:00:00Z", "age_days": 6,
          "schema": "v6.1.10", "code": None}
    COUNTS = {"CRITICAL": 1, "HIGH": 0, "MEDIUM": 2, "LOW": 0, "NEGLIGIBLE": 0, "UNKNOWN": 0}
    GATED = [{"id": "CVE-2026-1", "package": "bash", "version": "5.1", "severity": "CRITICAL", "fix": "fixed"}]
    SECRETS = [{"rule_id": "aws-access-key-id", "category": "AWS", "target": "etc/x", "line": 3}]
    JOB_PATH = "/tmp/vet-abc/analyse/drop-1/" + H1

    def full(self, **kw):
        a = Analysis("ok", None, "the log's text", kind="image", label="image x (linux/amd64)", vuln_db=dict(self.DB),
                     coverage=[{"distro": "almalinux", "version": "10", "covered": True}],
                     counts=dict(self.COUNTS), gated=[dict(g) for g in self.GATED], truncated=False,
                     secrets=[dict(x) for x in self.SECRETS], secrets_total=1, secrets_truncated=False,
                     files={"spdx": self.JOB_PATH + "/spdx.json", "cdx": self.JOB_PATH + "/cdx.json",
                            "grype": self.JOB_PATH + "/grype.json", "secrets": self.JOB_PATH + "/secrets.json",
                            "os_rows": self.JOB_PATH + "/os-rows.json"},
                     findings=[{"id": "CVE-2026-1"}])
        for k, v in kw.items():
            setattr(a, k, v)
        return a

    def one(self, analyses=None, reports=None):
        [(_, rec)] = records.build(verdict(file_item()), PIPELINE, analyses, reports)
        validate(rec)
        return rec

    def test_without_analyses_the_record_is_what_s4_built(self):
        self.assertEqual(records.build(verdict(file_item()), PIPELINE),
                         records.build(verdict(file_item()), PIPELINE, None, None))
        rec = self.one()
        self.assertNotIn("analysis", rec)
        self.assertNotIn("reports", rec)

    def test_full_analysis_block(self):
        rec = self.one({H1: self.full()})
        self.assertEqual(rec["analysis"], {
            "status": "ok", "code": None, "vuln_db": self.DB,
            "coverage": [{"distro": "almalinux", "version": "10", "covered": True}], "counts": self.COUNTS,
            "gated": self.GATED, "truncated": False, "secrets": self.SECRETS, "secrets_total": 1,
            "secrets_truncated": False})

    def test_no_path_of_the_job_and_no_detail_and_no_findings(self):
        rec = self.one({H1: self.full()})
        text = repr(rec)
        for banned in ("/tmp/", "vet-abc", "the log's text", "findings", "os_rows"):
            self.assertNotIn(banned, text)
        self.assertNotIn("detail", rec["analysis"])

    def test_skipped_and_failed_blocks(self):
        rec = self.one({H1: Analysis("skipped", "NOT_ANALYSED", "only images and RPMs are analysed")})
        self.assertEqual(rec["analysis"], {"status": "skipped", "code": "NOT_ANALYSED"})
        failed = Analysis("failed", "SBOM_FAILED", "syft exited 1 at /tmp/vet-abc/x", vuln_db=dict(self.DB),
                          files={"os_rows": self.JOB_PATH})
        rec = self.one({H1: failed})
        self.assertEqual(rec["analysis"], {"status": "failed", "code": "SBOM_FAILED", "vuln_db": self.DB})
        self.assertNotIn("/tmp", repr(rec))

    def test_failed_after_grype_keeps_what_finished_and_never_looks_clean(self):
        a = self.full(status="failed", code="SECRET_SCAN_FAILED")
        a.files.pop("secrets")
        a.secrets = []
        rec = self.one({H1: a})
        self.assertEqual((rec["analysis"]["status"], rec["analysis"]["code"]), ("failed", "SECRET_SCAN_FAILED"))
        self.assertNotIn("secrets", rec["analysis"])  # the scan did not finish: no empty list that reads as clean
        self.assertEqual(rec["analysis"]["counts"], self.COUNTS)

    def test_an_rpm_has_no_secrets_keys(self):
        a = self.full()
        a.files.pop("secrets")
        a.secrets, a.secrets_total = [], 0
        rec = self.one({H1: a})
        for key in ("secrets", "secrets_total", "secrets_truncated"):
            self.assertNotIn(key, rec["analysis"])

    def test_grype_that_did_not_run_has_no_counts(self):
        rec = self.one({H1: Analysis("failed", "SBOM_FAILED", vuln_db=dict(self.DB))})
        for key in ("coverage", "counts", "gated", "truncated"):
            self.assertNotIn(key, rec["analysis"])

    def test_analysis_is_per_subject_sha(self):
        v = verdict(file_item("content/raw/p/a.bin", H1), file_item("content/raw/p/b.bin", H2))
        out = records.build(v, PIPELINE, {H2: Analysis("skipped", "REJECTED")})
        got = {r["subject"]["sha256"]: r.get("analysis") for _, r in out}
        self.assertEqual(got, {H1: None, H2: {"status": "skipped", "code": "REJECTED"}})

    def test_reports_are_copied_and_a_missing_or_empty_list_leaves_the_key_out(self):
        reports = [{"kind": "sbom-spdx", "path": "reports/%s/%s/spdx.json.gz" % (DROP, H1), "sha256": H3,
                    "location": "artifacts"},
                   {"kind": "page", "path": "reports/%s/index.html" % DROP, "sha256": H4, "location": "branch"}]
        rec = self.one({H1: self.full()}, {H1: reports})
        self.assertEqual(rec["reports"], reports)
        rec["reports"][0]["path"] = "changed"
        self.assertEqual(reports[0]["path"], "reports/%s/%s/spdx.json.gz" % (DROP, H1))  # a copy
        self.assertNotIn("reports", self.one({H1: self.full()}, {H1: []}))
        self.assertNotIn("reports", self.one({H1: self.full()}, {H2: reports}))

    def test_never_a_decision_or_an_approval(self):
        rec = self.one({H1: self.full()}, {H1: [{"kind": "page", "path": "reports/x/index.html", "sha256": H4,
                                                  "location": "branch"}]})
        self.assertNotIn("decision", rec)
        self.assertNotIn("approval", rec)

    def test_summary_drops_gated_and_secrets(self):
        small = records.analysis_summary(self.full())
        self.assertNotIn("gated", small)
        self.assertNotIn("secrets", small)
        self.assertEqual(small["counts"], self.COUNTS)
        self.assertEqual(small["secrets_total"], 1)
        self.assertEqual(records.analysis_block(self.full())["gated"], self.GATED)


class DecisionRecordTest(unittest.TestCase):
    """The record's `decision` (story P1-F4-S7). `decisions` is {(item path, subject sha256): block}."""

    POLICY = policy.Policy([], [], "f" * 64, COMMIT)
    NOW = datetime(2026, 11, 28, 1, 2, 3, tzinfo=timezone.utc)

    def block(self, result=policy.AUTO, code="SECRET"):
        reasons = [] if result == policy.AUTO else [{"code": code, "detail": "why", "findings": ["x y 1"]}]
        return policy.Decision(result, reasons).record(self.POLICY, self.NOW)

    def test_record_decision_validates(self):
        item = file_item()
        decisions = {(item.path, H1): self.block(policy.APPROVAL)}
        [(_, rec)] = records.build(verdict(item), PIPELINE, decisions=decisions)
        validate(rec)
        self.assertEqual(rec["decision"], decisions[(item.path, H1)])
        self.assertEqual(rec["decision"]["policy_commit"], COMMIT)
        self.assertEqual(rec["decision"]["exceptions_sha256"], "f" * 64)

    def test_every_result_validates(self):
        item = file_item()
        for result in (policy.AUTO, policy.APPROVAL, policy.BLOCKED):
            with self.subTest(result=result):
                [(_, rec)] = records.build(verdict(item), PIPELINE, decisions={(item.path, H1): self.block(result)})
                validate(rec)

    def test_without_decisions_there_is_no_decision_key(self):
        for given in (None, {}):
            [(_, rec)] = records.build(verdict(file_item()), PIPELINE, decisions=given)
            self.assertNotIn("decision", rec)

    def test_each_subject_gets_its_own_decision(self):
        item = Item("content/oci/p", "image", images=[
            {"platform": "linux/amd64", "digest": "sha256:" + H1, "tag": "1"},
            {"platform": "linux/arm64", "digest": "sha256:" + H2, "tag": "1"}])
        decisions = {(item.path, H1): self.block(policy.AUTO), (item.path, H2): self.block(policy.APPROVAL)}
        out = records.build(verdict(item), PIPELINE, decisions=decisions)
        self.assertEqual([r["decision"]["result"] for _, r in out], ["auto", "approval"])
        for _, rec in out:
            validate(rec)

    def test_the_same_bytes_in_two_items_keep_their_own_decision(self):
        a, b = file_item("content/raw/p/a.bin"), file_item("content/raw/p/b.bin")
        decisions = {(a.path, H1): self.block(policy.BLOCKED, "REJECTED"), (b.path, H1): self.block(policy.AUTO)}
        out = records.build(verdict(a, b), PIPELINE, decisions=decisions)
        self.assertEqual({r["subject"]["item_path"]: r["decision"]["result"] for _, r in out},
                         {a.path: "blocked", b.path: "auto"})

    def test_a_subject_with_no_decision_gets_no_key(self):
        a, b = file_item("content/raw/p/a.bin", H1), file_item("content/raw/p/b.bin", H2)
        out = records.build(verdict(a, b), PIPELINE, decisions={(a.path, H1): self.block()})
        self.assertEqual(["decision" in r for _, r in out], [True, False])

    def test_the_record_does_not_share_the_decision(self):
        item = file_item()
        decisions = {(item.path, H1): self.block(policy.APPROVAL)}
        [(_, rec)] = records.build(verdict(item), PIPELINE, decisions=decisions)
        rec["decision"]["reasons"][0]["findings"].append("changed")
        self.assertEqual(decisions[(item.path, H1)]["reasons"][0]["findings"], ["x y 1"])

    def test_a_bad_decision_fails_the_schema_and_names_no_value(self):
        item = file_item()
        bad = dict(self.block(), result="maybe")
        [(_, rec)] = records.build(verdict(item), PIPELINE, decisions={(item.path, H1): bad})
        with self.assertRaises(records.RecordInvalid) as cm:
            validate(rec)
        self.assertEqual(cm.exception.where, "$.decision.result")
        self.assertNotIn("maybe", str(cm.exception))

    def test_build_still_never_sets_approval(self):
        item = file_item()
        [(_, rec)] = records.build(verdict(item), PIPELINE, decisions={(item.path, H1): self.block()})
        self.assertNotIn("approval", rec)


class ValidatorTest(unittest.TestCase):
    def good(self):
        return build_valid(verdict(file_item()))[0][1]

    def test_validator_error_names_path_not_value(self):
        rec = self.good()
        rec["subject"]["drop_path"] = "SECRET-TEXT"
        rec["subject"]["kind"] = "SECRET-TEXT"
        with self.assertRaises(records.RecordInvalid) as cm:
            validate(rec)
        self.assertNotIn("SECRET-TEXT", str(cm.exception))
        self.assertIn("$.subject", str(cm.exception))

    def test_error_names_a_list_position(self):
        rec = self.good()
        rec["checks"][1]["name"] = "Bad Name"
        with self.assertRaises(records.RecordInvalid) as cm:
            validate(rec)
        self.assertIn("$.checks[1].name", str(cm.exception))
        self.assertNotIn("Bad Name", str(cm.exception))

    def test_schema_that_is_wrong_raises_at_load(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "s.json")
        with open(path, "w") as f:
            f.write('{"type": 12}')
        with self.assertRaises(jsonschema.SchemaError):
            records.load_validator(path)

    def test_schema_file_constant(self):
        self.assertEqual(records.SCHEMA_FILE, "catalog/schema/vetting-record.schema.json")


if __name__ == "__main__":
    unittest.main()
