"""Tests for the vetting record schema (story P1-F4-S4). Run: python -m unittest discover -s catalog/tools/tests"""
import copy
import json
import os
import unittest

import jsonschema

CATALOG_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA_PATH = os.path.join(CATALOG_DIR, "schema", "vetting-record.schema.json")
# The vetting project's test copy lives under lab/, which is absent where catalog/ is copied on its own.
FIXTURE_PATH = os.path.join(os.path.dirname(CATALOG_DIR), "lab", "seed", "vetting", "tests", "fixtures",
                            "vetting-record.schema.json")
with open(SCHEMA_PATH, encoding="utf-8") as fh:
    SCHEMA = json.load(fh)
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())

H1 = "a" * 64
H2 = "b" * 64
H3 = "c" * 64
PIPELINE = {"project": "supply-chain/vetting", "id": 42,
            "url": "https://vet-git01.lab.example/supply-chain/vetting/-/pipelines/42", "job_id": 77}
USER = {"login": "root", "id": 1}
RUN = dict(PIPELINE, source="schedule", started_by=USER)
CHECKS = [
    {"name": "malware-scan", "result": "passed", "code": None, "detail": "clamscan found nothing"},
    {"name": "sha256", "result": "passed", "code": None, "detail": "matches the map"},
]
COMMON = {
    "schema_version": 1,
    "drop": "drop-20261126-3-raw",
    "record_path": "content/raw/tool.acquisition.json",
    "product_id": "some-tool",
    "catalog_commit": "0" * 40,
    "checks": CHECKS,
    "verdict": "passed",
    "code": None,
    "notes": [],
    "tools": [{"name": "python3", "version": "3.12.9"}, {"name": "clamscan", "version": "1.4.3"}],
    "tools_image": "10.77.0.10:5000/bootstrap/vet-tools@sha256:" + H3,
    "vetted_at": "2026-11-26T03:00:00Z",
    "pipeline": RUN,
}
FILE = dict(COMMON, subject={"kind": "file", "sha256": H1, "drop_path": "content/raw/tool.tar.gz",
                              "item_path": "content/raw/tool.tar.gz"})
IMAGE = dict(COMMON, drop="drop-20261126-4-oci", product_id="alpine",
             subject={"kind": "image", "sha256": H2, "drop_path": "content/oci/alpine",
                      "item_path": "content/oci/alpine", "platform": "linux/amd64"})
OCP = dict(COMMON, drop="drop-20261126-5-ocp", product_id="ocp-operators",
           subject={"kind": "ocp-archive", "sha256": H1,
                    "drop_path": "content/ocp/ocp-operators/mirror_000001.tar",
                    "item_path": "content/ocp/ocp-operators",
                    "set": [{"path": "content/ocp/ocp-operators/mirror_000001.tar", "sha256": H1},
                            {"path": "content/ocp/ocp-operators/mirror_000002.tar", "sha256": H2}]})
APPROVAL = {"approved_by": {"login": "alice", "id": 7}, "approved_at": "2026-11-27T09:00:00Z",
            "pipeline": PIPELINE, "environment": "promotion"}
SCAN_DB = {"feed_drop": "drop-20261120-1-feed",
           "files": [{"name": "daily.cvd", "sha256": H1, "version": "27845", "build_time": "2026-11-25T08:00:00Z",
                      "signatures": 2000, "flevel": 90}],
           "age_days": 1, "notes": []}
VULN_DB = {"feed_drop": "drop-20261121-1-feed", "sha256": H1, "built": "2026-11-21T06:20:06Z", "age_days": 7,
           "schema": "v6.1.10", "code": "NO_OFFLINE_CHECK"}
COUNTS = {"CRITICAL": 1, "HIGH": 2, "MEDIUM": 3, "LOW": 4, "NEGLIGIBLE": 0, "UNKNOWN": 0}
ANALYSIS = {"status": "ok", "code": None, "vuln_db": VULN_DB,
            "coverage": [{"distro": "ubuntu", "version": "24.04", "covered": True}],
            "counts": COUNTS,
            "gated": [{"id": "CVE-2026-1", "package": "git-lfs", "version": "3.4.1", "severity": "HIGH", "fix": "fixed"}],
            "truncated": False,
            "secrets": [{"rule_id": "github-pat", "category": "GitHub", "target": "etc/token", "line": 3}],
            "secrets_total": 1, "secrets_truncated": False}
REPORTS = [{"kind": "sbom-spdx", "path": "reports/drop-20261126-4-oci/%s/spdx.json.gz" % H2, "sha256": H3,
            "location": "artifacts"},
           {"kind": "page", "path": "reports/drop-20261126-4-oci/index.html", "sha256": H3, "location": "branch"}]
DECISION = {"result": "approval",
            "reasons": [{"code": "HIGH_FIXABLE", "detail": "a fixable High finding", "findings": ["CVE-2026-1 git-lfs 3.4.1"]}],
            "waived": [{"id": "CVE-2026-2", "package": "git-lfs", "approved_by": "joe", "expires": "2026-12-20"}],
            "policy_commit": "1" * 40, "exceptions_sha256": H1, "decided_at": "2026-11-28T03:00:00Z"}


class VettingRecordSchemaTests(unittest.TestCase):
    def valid(self, rec):
        VALIDATOR.validate(rec)

    def invalid(self, rec):
        with self.assertRaises(jsonschema.ValidationError):
            VALIDATOR.validate(rec)

    def test_schema_is_a_valid_schema(self):
        jsonschema.Draft202012Validator.check_schema(SCHEMA)

    def test_file_image_ocp_examples_are_valid(self):
        for rec in (FILE, IMAGE, OCP):
            self.valid(rec)

    def test_approval_block_is_valid(self):
        rec = copy.deepcopy(FILE)
        rec["approval"] = copy.deepcopy(APPROVAL)
        self.valid(rec)

    def test_policy_approval_is_valid(self):
        rec = copy.deepcopy(FILE)
        rec["approval"] = dict(copy.deepcopy(APPROVAL), approved_by={"policy": "1" * 40})
        self.valid(rec)

    def test_policy_approval_needs_a_commit(self):
        for bad in ("x", "1" * 39, "A" * 40, None):
            rec = copy.deepcopy(FILE)
            rec["approval"] = dict(copy.deepcopy(APPROVAL), approved_by={"policy": bad})
            with self.subTest(policy=bad):
                self.invalid(rec)

    def test_approved_by_is_a_person_or_a_policy_not_both_or_neither(self):
        for bad in ({}, {"policy": "1" * 40, "login": "alice", "id": 7}, {"policy": "1" * 40, "extra": 1},
                    {"login": "alice"}):
            rec = copy.deepcopy(FILE)
            rec["approval"] = dict(copy.deepcopy(APPROVAL), approved_by=bad)
            with self.subTest(approved_by=bad):
                self.invalid(rec)

    def test_approval_missing_environment_fails(self):
        rec = copy.deepcopy(FILE)
        rec["approval"] = copy.deepcopy(APPROVAL)
        del rec["approval"]["environment"]
        self.invalid(rec)

    def test_unknown_top_level_field_fails(self):
        rec = copy.deepcopy(FILE)
        rec["signature"] = "x"
        self.invalid(rec)

    def test_unknown_subject_field_fails(self):
        rec = copy.deepcopy(FILE)
        rec["subject"]["size"] = 1
        self.invalid(rec)

    def test_image_without_platform_fails(self):
        rec = copy.deepcopy(IMAGE)
        del rec["subject"]["platform"]
        self.invalid(rec)

    def test_file_with_platform_fails(self):
        rec = copy.deepcopy(FILE)
        rec["subject"]["platform"] = "linux/amd64"
        self.invalid(rec)

    def test_ocp_without_set_fails(self):
        rec = copy.deepcopy(OCP)
        del rec["subject"]["set"]
        self.invalid(rec)

    def test_ocp_empty_set_fails(self):
        rec = copy.deepcopy(OCP)
        rec["subject"]["set"] = []
        self.invalid(rec)

    def test_file_with_set_fails(self):
        rec = copy.deepcopy(FILE)
        rec["subject"]["set"] = copy.deepcopy(OCP["subject"]["set"])
        self.invalid(rec)

    def test_passed_check_with_code_fails(self):
        rec = copy.deepcopy(FILE)
        rec["checks"][0]["code"] = "SOME_CODE"
        self.invalid(rec)

    def test_failed_check_without_code_fails(self):
        rec = copy.deepcopy(FILE)
        rec["checks"][1].update(result="failed", code=None)
        self.invalid(rec)

    def test_failed_check_with_code_is_valid(self):
        rec = copy.deepcopy(FILE)
        rec["checks"][1].update(result="failed", code="HASH_MISMATCH")
        rec.update(verdict="rejected", code="HASH_MISMATCH")
        self.valid(rec)

    def test_rejected_verdict_without_code_fails(self):
        rec = copy.deepcopy(FILE)
        rec.update(verdict="rejected", code=None)
        self.invalid(rec)

    def test_passed_verdict_with_code_fails(self):
        rec = copy.deepcopy(FILE)
        rec["code"] = "SOME_CODE"
        self.invalid(rec)

    def test_uppercase_sha256_fails(self):
        rec = copy.deepcopy(FILE)
        rec["subject"]["sha256"] = "A" * 64
        self.invalid(rec)

    def test_short_commit_fails(self):
        rec = copy.deepcopy(FILE)
        rec["catalog_commit"] = "0" * 39
        self.invalid(rec)

    def test_time_without_z_fails(self):
        rec = copy.deepcopy(FILE)
        rec["vetted_at"] = "2026-11-26T03:00:00"
        self.invalid(rec)

    def test_product_id_null_is_valid(self):
        rec = copy.deepcopy(FILE)
        rec["product_id"] = None
        self.valid(rec)

    def test_product_id_outside_pattern_fails(self):
        rec = copy.deepcopy(FILE)
        rec["product_id"] = "Product One"
        self.invalid(rec)

    def test_record_path_null_is_valid(self):
        rec = copy.deepcopy(FILE)
        rec["record_path"] = None
        self.valid(rec)

    def test_source_api_fails(self):
        rec = copy.deepcopy(FILE)
        rec["pipeline"]["source"] = "api"
        self.invalid(rec)

    def test_source_pipeline_is_valid(self):
        # A merge to the vet catalog starts vetting with source "pipeline" (P1-F4-S6).
        rec = copy.deepcopy(FILE)
        rec["pipeline"]["source"] = "pipeline"
        self.valid(rec)

    def test_pipeline_id_zero_fails(self):
        rec = copy.deepcopy(FILE)
        rec["pipeline"]["id"] = 0
        self.invalid(rec)

    def test_pipeline_id_string_fails(self):
        rec = copy.deepcopy(FILE)
        rec["pipeline"]["id"] = "42"
        self.invalid(rec)

    def test_http_url_fails(self):
        rec = copy.deepcopy(FILE)
        rec["pipeline"]["url"] = "http://vet-git01.lab.example/supply-chain/vetting/-/pipelines/42"
        self.invalid(rec)

    def test_no_checks_fails(self):
        rec = copy.deepcopy(FILE)
        rec["checks"] = []
        self.invalid(rec)

    def test_no_tools_fails(self):
        rec = copy.deepcopy(FILE)
        rec["tools"] = []
        self.invalid(rec)

    def test_tools_image_without_digest_fails(self):
        rec = copy.deepcopy(FILE)
        rec["tools_image"] = "10.77.0.10:5000/bootstrap/vet-tools:latest"
        self.invalid(rec)

    def test_check_name_with_underscore_is_valid(self):
        # check_ocp emits additional_images, with an underscore.
        rec = copy.deepcopy(OCP)
        rec["checks"].append({"name": "additional_images", "result": "passed", "code": None, "detail": "ok"})
        self.valid(rec)

    def test_check_name_with_uppercase_fails(self):
        rec = copy.deepcopy(FILE)
        rec["checks"][0]["name"] = "Malware"
        self.invalid(rec)

    def test_drop_names_with_a_suffix_are_valid(self):
        for drop in ("drop-20261126-3", "drop-20261126-3-oci", "drop-20261126-3-rpm", "drop-20261126-3-feed"):
            rec = copy.deepcopy(FILE)
            rec["drop"] = drop
            self.valid(rec)

    def test_catalog_drop_name_fails(self):
        rec = copy.deepcopy(FILE)
        rec["drop"] = "drop-20261126-3-catalog"
        self.invalid(rec)

    def test_scan_db_is_optional_and_valid(self):
        rec = copy.deepcopy(FILE)
        rec["scan_db"] = copy.deepcopy(SCAN_DB)
        self.valid(rec)

    def test_scan_db_age_may_be_null_or_negative(self):
        for age in (None, -1, 0):
            rec = copy.deepcopy(FILE)
            rec["scan_db"] = dict(copy.deepcopy(SCAN_DB), age_days=age)
            self.valid(rec)

    def test_scan_db_unknown_field_fails(self):
        rec = copy.deepcopy(FILE)
        rec["scan_db"] = dict(copy.deepcopy(SCAN_DB), extra=1)
        self.invalid(rec)

    def test_scan_db_file_missing_a_field_fails(self):
        rec = copy.deepcopy(FILE)
        rec["scan_db"] = copy.deepcopy(SCAN_DB)
        del rec["scan_db"]["files"][0]["flevel"]
        self.invalid(rec)

    def test_catalog_match_is_optional_and_may_be_null(self):
        self.valid(FILE)
        rec = copy.deepcopy(FILE)
        rec["catalog_match"] = None
        self.valid(rec)

    def test_catalog_match_is_valid(self):
        for by in ("nevra", "digest", "sha256", "file-name", "metadata", "listing", "ocp"):
            rec = copy.deepcopy(FILE)
            rec["catalog_match"] = {"entry": "some-tool", "by": by, "value": "tool-1.2.3"}
            self.valid(rec)

    def test_catalog_match_bad_entry_fails(self):
        rec = copy.deepcopy(FILE)
        rec["catalog_match"] = {"entry": "Some Tool", "by": "sha256", "value": H1}
        self.invalid(rec)

    def test_catalog_match_bad_by_fails(self):
        rec = copy.deepcopy(FILE)
        rec["catalog_match"] = {"entry": "some-tool", "by": "File Name", "value": H1}
        self.invalid(rec)

    def test_catalog_match_empty_value_fails(self):
        rec = copy.deepcopy(FILE)
        rec["catalog_match"] = {"entry": "some-tool", "by": "sha256", "value": ""}
        self.invalid(rec)

    def test_catalog_match_extra_field_fails(self):
        rec = copy.deepcopy(FILE)
        rec["catalog_match"] = {"entry": "some-tool", "by": "sha256", "value": H1, "extra": 1}
        self.invalid(rec)

    # --- waived scan hits (P1-F1-S9)
    WAIVED = {"signature": "Html.Trojan.Blackhole-65", "file": "rules/snort3-community.rules",
              "reason": "A known false positive in the rules file"}

    def with_waived(self, rec, index=0):
        rec = copy.deepcopy(rec)
        rec["checks"][index]["waived"] = [copy.deepcopy(self.WAIVED)]
        return rec

    def test_passed_scan_check_may_carry_waived(self):
        self.valid(self.with_waived(FILE))

    def test_waived_on_a_failed_check_is_invalid(self):
        rec = self.with_waived(FILE)
        rec["checks"][0].update(result="failed", code="MALWARE_FOUND")
        rec.update(verdict="rejected", code="MALWARE_FOUND")
        self.invalid(rec)
        del rec["checks"][0]["waived"]  # the same record, without `waived`, is fine
        self.valid(rec)

    def test_waived_on_another_check_is_invalid(self):
        self.invalid(self.with_waived(FILE, index=1))

    def test_waived_item_with_extra_key_is_invalid(self):
        rec = self.with_waived(FILE)
        rec["checks"][0]["waived"][0]["extra"] = 1
        self.invalid(rec)

    def test_waived_empty_or_short_reason_or_wild_name_is_invalid(self):
        rec = self.with_waived(FILE)
        rec["checks"][0]["waived"] = []
        self.invalid(rec)
        for key, value in (("reason", "too short"), ("signature", "Html.*"), ("file", "")):
            rec = self.with_waived(FILE)
            rec["checks"][0]["waived"][0][key] = value
            self.invalid(rec)

    # --- analysis, reports and decision (P1-F4-S5)
    def with_(self, rec, **fields):
        rec = copy.deepcopy(rec)
        rec.update(copy.deepcopy(fields))
        return rec

    def test_record_with_analysis_valid(self):
        for base in (FILE, IMAGE, OCP):
            self.valid(self.with_(base, analysis=ANALYSIS))

    def test_analysis_without_the_new_fields_is_still_valid_for_every_old_example(self):
        for rec in (FILE, IMAGE, OCP):
            self.assertNotIn("analysis", rec)
            self.valid(rec)

    def test_record_with_unknown_analysis_field_invalid(self):
        rec = self.with_(FILE, analysis=dict(ANALYSIS, extra=1))
        self.invalid(rec)

    def test_skipped_and_failed_analysis_are_valid_with_only_status_and_code(self):
        self.valid(self.with_(FILE, analysis={"status": "skipped", "code": "NOT_ANALYSED"}))
        self.valid(self.with_(FILE, analysis={"status": "skipped", "code": "REJECTED"}))
        self.valid(self.with_(IMAGE, analysis={"status": "failed", "code": "STAGE_FAILED"}))

    def test_analysis_ok_needs_a_null_code_and_the_others_need_a_code(self):
        self.invalid(self.with_(FILE, analysis=dict(ANALYSIS, code="SBOM_FAILED")))
        self.invalid(self.with_(FILE, analysis={"status": "failed", "code": None}))
        self.invalid(self.with_(FILE, analysis={"status": "skipped", "code": None}))

    def test_analysis_status_outside_the_three_is_invalid(self):
        self.invalid(self.with_(FILE, analysis={"status": "clean", "code": None}))
        self.invalid(self.with_(FILE, analysis={"code": None}))

    def test_analysis_counts_need_all_six_severities_and_no_extra(self):
        for counts in (dict(COUNTS, EXTRA=1), {k: v for k, v in COUNTS.items() if k != "LOW"}):
            self.invalid(self.with_(FILE, analysis=dict(ANALYSIS, counts=counts)))

    def test_gated_is_capped_at_500_and_only_high_or_critical(self):
        row = ANALYSIS["gated"][0]
        self.valid(self.with_(FILE, analysis=dict(ANALYSIS, gated=[row] * 500)))
        self.invalid(self.with_(FILE, analysis=dict(ANALYSIS, gated=[row] * 501)))
        self.invalid(self.with_(FILE, analysis=dict(ANALYSIS, gated=[dict(row, severity="LOW")])))

    def test_secrets_are_capped_at_100_and_carry_no_text_field(self):
        row = ANALYSIS["secrets"][0]
        self.valid(self.with_(IMAGE, analysis=dict(ANALYSIS, secrets=[row] * 100)))
        self.invalid(self.with_(IMAGE, analysis=dict(ANALYSIS, secrets=[row] * 101)))
        self.invalid(self.with_(IMAGE, analysis=dict(ANALYSIS, secrets=[dict(row, match="ghp_x")])))

    def test_vuln_db_needs_its_fields(self):
        for key in VULN_DB:
            bad = {k: v for k, v in VULN_DB.items() if k != key}
            self.invalid(self.with_(FILE, analysis=dict(ANALYSIS, vuln_db=bad)))
        self.valid(self.with_(FILE, analysis=dict(ANALYSIS, vuln_db=dict(VULN_DB, code=None, age_days=-1))))

    def test_hostile_text_in_findings_still_validates(self):
        # A name from a scanned image must never make a record invalid: that would stop the drop every hour.
        row = {"id": "", "package": "<script>x</script>" + chr(0x202e) + chr(10) + "x" * 300, "version": "", "severity": "CRITICAL", "fix": ""}
        self.valid(self.with_(FILE, analysis=dict(ANALYSIS, gated=[row])))

    def test_record_with_reports_valid(self):
        self.valid(self.with_(IMAGE, reports=REPORTS))

    def test_reports_entry_needs_its_fields_and_a_known_kind_and_location(self):
        for key in ("kind", "path", "sha256", "location"):
            bad = [{k: v for k, v in REPORTS[0].items() if k != key}]
            self.invalid(self.with_(IMAGE, reports=bad))
        self.invalid(self.with_(IMAGE, reports=[dict(REPORTS[0], kind="sbom")]))
        self.invalid(self.with_(IMAGE, reports=[dict(REPORTS[0], location="nexus")]))
        self.invalid(self.with_(IMAGE, reports=[dict(REPORTS[0], extra=1)]))
        self.invalid(self.with_(IMAGE, reports=[]))

    def test_reports_path_must_be_relative_under_reports(self):
        for path in ("/etc/passwd", "../x", "reports/../x", "other/x.gz", "reports/a b"):
            self.invalid(self.with_(IMAGE, reports=[dict(REPORTS[0], path=path)]))

    def test_decision_block_is_reserved_and_valid(self):
        self.valid(self.with_(FILE, decision=DECISION))
        self.valid(self.with_(FILE, decision=dict(DECISION, exceptions_sha256=None)))
        self.invalid(self.with_(FILE, decision=dict(DECISION, result="maybe")))
        self.invalid(self.with_(FILE, decision=dict(DECISION, extra=1)))
        self.invalid(self.with_(FILE, decision={k: v for k, v in DECISION.items() if k != "decided_at"}))

    def test_file_subject_digests(self):
        for d in ({"sha384": "a" * 96}, {"sha384": "a" * 96, "sha512": "b" * 128}):
            rec = copy.deepcopy(FILE)
            rec["subject"]["digests"] = d
            self.valid(rec)
        for d in ({}, {"sha1": "a" * 40}, {"sha384": "A" * 96}, {"sha384": "a" * 95}, {"sha512": "a" * 96}):
            rec = copy.deepcopy(FILE)
            rec["subject"]["digests"] = d
            self.invalid(rec)

    @unittest.skipUnless(os.path.exists(FIXTURE_PATH), "the vetting project is not beside catalog/")
    def test_vetting_project_copy_matches(self):
        with open(SCHEMA_PATH, "rb") as a, open(FIXTURE_PATH, "rb") as b:
            self.assertEqual(a.read(), b.read(), "run: cp catalog/schema/vetting-record.schema.json "
                             "lab/seed/vetting/tests/fixtures/")


if __name__ == "__main__":
    unittest.main()
