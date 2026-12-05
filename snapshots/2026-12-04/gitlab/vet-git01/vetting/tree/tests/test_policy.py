"""Tests for the promotion policy (story P1-F4-S7).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

GateTests pins wd2l's gate as it is used here (Taylor, 2026-11-28): a Critical or High needs approval
only when a fix exists. The file itself is wd2l's and is checked by test_wd2l_copy.py.
The other classes cover bin/policy.py: the rules, the exceptions file and the record block.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin", "wd2l"))
import analyse  # noqa: E402
import policy  # noqa: E402
import vuln_gate  # noqa: E402
from policy import Policy, decide, load_policy  # noqa: E402

TODAY = "2026-11-28"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
NOW = datetime(2026, 11, 28, 1, 2, 3, tzinfo=timezone.utc)
DB_OS = frozenset({("almalinux", "10"), ("ubuntu", "24")})
SCHEMA = os.path.join(HERE, "fixtures", "vetting-record.schema.json")


def finding(severity="LOW", fixable=False, secret=False, fid="CVE-2026-0001", package="openssl"):
    """A finding in wd2l's shape."""
    return {"scanner": "grype", "id": fid, "package": package, "version": "1.0",
            "severity": severity, "fixed_in": "1.1" if fixable else "", "fixable": fixable,
            "secret": secret, "kind": "os"}


class GateTests(unittest.TestCase):
    def test_critical_without_fix_is_not_gated(self):
        # A Critical nobody can fix yet promotes by itself. A person can't act on it.
        gated, excepted = vuln_gate.gate([finding("CRITICAL", fixable=False)], [])
        self.assertEqual((gated, excepted), ([], []))

    def test_critical_with_fix_is_gated(self):
        f = finding("CRITICAL", fixable=True)
        gated, excepted = vuln_gate.gate([f], [])
        self.assertEqual((gated, excepted), ([f], []))

    def test_high_with_fix_is_gated(self):
        f = finding("HIGH", fixable=True)
        gated, excepted = vuln_gate.gate([f], [])
        self.assertEqual((gated, excepted), ([f], []))

    def test_high_without_fix_is_not_gated(self):
        # A High with no fix passes, as a Critical with no fix does.
        gated, excepted = vuln_gate.gate([finding("HIGH", fixable=False)], [])
        self.assertEqual((gated, excepted), ([], []))

    def test_medium_with_fix_is_not_gated(self):
        gated, excepted = vuln_gate.gate([finding("MEDIUM", fixable=True)], [])
        self.assertEqual((gated, excepted), ([], []))

    def test_secret_is_gated(self):
        f = finding("SECRET", secret=True)
        gated, excepted = vuln_gate.gate([f], [])
        self.assertEqual((gated, excepted), ([f], []))

    def test_exception_moves_finding_to_excepted(self):
        crit = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")
        other = finding("CRITICAL", fixable=True, fid="CVE-2026-9999", package="git-lfs")
        exc = {"id": "CVE-2026-1234", "package": "git-lfs", "reason": "not reachable",
               "expires": "2026-12-20", "approved_by": "taylor"}
        gated, excepted = vuln_gate.gate([crit, other], [exc])
        self.assertEqual(gated, [other])
        self.assertEqual(excepted, [crit])


def exception(fid="CVE-2026-1234", package="git-lfs", expires="2026-12-20", approved_by="taylor"):
    return {"id": fid, "package": package, "reason": "not reachable", "expires": expires,
            "approved_by": approved_by}


def item(kind="image", verdict="passed", code=None):
    """A verdict item, with the fields policy reads."""
    return {"path": "p/x", "kind": kind, "sha256": "a" * 64, "verdict": verdict, "code": code}


def covered(distro="almalinux", version="10"):
    return [{"distro": distro, "version": version, "covered": True}]


NO_DISTRO = [{"distro": "", "version": "", "covered": False}]


def ok(findings=(), kind="image", coverage=None, age_days=3):
    """An analysis that ran. By default the image's OS is covered and the DB is fresh."""
    return analyse.Analysis(
        analyse.OK, kind=kind, coverage=covered() if coverage is None else coverage,
        vuln_db={"feed_drop": "drop-1-feed", "sha256": "c" * 64, "built": "2026-11-25T00:00:00Z",
                 "age_days": age_days, "schema": "v6", "code": None},
        findings=list(findings))


def skipped(code="NOT_ANALYSED"):
    return analyse.Analysis(analyse.SKIPPED, code=code, detail="skipped")


def failed(code="STAGE_FAILED"):
    return analyse.Analysis(analyse.FAILED, code=code, detail="the tool failed")


def pol(exceptions=(), problems=(), sha256=None):
    return Policy(list(exceptions), list(problems), sha256, COMMIT)


def cfg(**over):
    c = {"db_os": DB_OS, "el_distro": "almalinux"}
    c.update(over)
    return c


def run(it, an, policy_=None, **over):
    return decide(it, an, policy_ or pol(), cfg(**over))


def codes(decision):
    return [r["code"] for r in decision.reasons]


class RuleTests(unittest.TestCase):
    def test_rejected_is_blocked_with_one_reason(self):
        # Even a rejected item with findings and a file problem gets no other reason.
        d = run(item(verdict="rejected", code="MALWARE"), ok([finding("CRITICAL", fixable=True)]),
                pol(problems=["bad"]))
        self.assertEqual(d.result, "blocked")
        self.assertEqual(codes(d), ["REJECTED"])
        self.assertIn("MALWARE", d.reasons[0]["detail"])

    def test_not_checkable_never_auto(self):
        d = run(item(kind="file", verdict="not-checkable", code="NO_OFFLINE_CHECK"), skipped())
        self.assertEqual(d.result, "approval")
        self.assertEqual(codes(d), ["NOT_CHECKABLE"])
        self.assertIn("NO_OFFLINE_CHECK", d.reasons[0]["detail"])

    def test_not_checkable_keeps_going_to_the_other_rules(self):
        d = run(item(verdict="not-checkable", code="NO_CHECK"), ok([finding("CRITICAL", fixable=True)]))
        self.assertEqual(codes(d), ["NOT_CHECKABLE", "CRITICAL"])

    def test_analysis_failed_needs_approval(self):
        d = run(item(), failed("STAGE_FAILED"))
        self.assertEqual(d.result, "approval")
        self.assertEqual(codes(d), ["ANALYSIS_FAILED"])
        self.assertIn("STAGE_FAILED", d.reasons[0]["detail"])

    def test_missing_analysis_needs_approval(self):
        d = run(item(), None)
        self.assertEqual((d.result, codes(d)), ("approval", ["ANALYSIS_FAILED"]))

    def test_ocp_needs_approval(self):
        d = run(item(kind="ocp"), skipped("NOT_ANALYSED"))
        self.assertEqual((d.result, codes(d)), ("approval", ["NOT_ANALYSED"]))

    def test_ocp_can_be_auto_when_the_call_changes(self):
        d = run(item(kind="ocp"), skipped("NOT_ANALYSED"), ocp_needs_approval=False)
        self.assertEqual((d.result, codes(d)), ("auto", []))

    def test_passed_raw_file_is_auto(self):
        d = run(item(kind="file"), skipped("NOT_ANALYSED"))
        self.assertEqual((d.result, d.reasons, d.waived), ("auto", [], []))

    def test_raw_file_needs_approval_when_the_call_changes(self):
        d = run(item(kind="file"), skipped("NOT_ANALYSED"), raw_feed_outcome="approval")
        self.assertEqual((d.result, codes(d)), ("approval", ["NOT_ANALYSED"]))

    def test_skip_with_another_code_is_analysis_failed(self):
        d = run(item(kind="file"), skipped("SOMETHING_ELSE"))
        self.assertEqual((d.result, codes(d)), ("approval", ["ANALYSIS_FAILED"]))
        self.assertIn("SOMETHING_ELSE", d.reasons[0]["detail"])

    def test_unknown_status_is_analysis_failed(self):
        an = analyse.Analysis("weird", kind="image", coverage=covered(), findings=[])
        d = run(item(), an)
        self.assertEqual((d.result, codes(d)), ("approval", ["ANALYSIS_FAILED"]))
        self.assertIn("weird", d.reasons[0]["detail"])

    def test_critical_no_fix_is_auto(self):
        d = run(item(), ok([finding("CRITICAL", fixable=False)]))
        self.assertEqual((d.result, d.reasons), ("auto", []))

    def test_critical_with_fix_needs_approval(self):
        d = run(item(), ok([finding("CRITICAL", fixable=True)]))
        self.assertEqual((d.result, codes(d)), ("approval", ["CRITICAL"]))
        self.assertIn("with a fix", d.reasons[0]["detail"])
        self.assertNotIn("or not", d.reasons[0]["detail"])

    def test_high_with_fix_needs_approval(self):
        d = run(item(), ok([finding("HIGH", fixable=True)]))
        self.assertEqual((d.result, codes(d)), ("approval", ["HIGH_FIXABLE"]))

    def test_high_no_fix_is_auto(self):
        d = run(item(), ok([finding("HIGH", fixable=False)]))
        self.assertEqual((d.result, d.reasons), ("auto", []))

    def test_low_only_is_auto(self):
        d = run(item(), ok([finding("LOW"), finding("MEDIUM", fixable=True)]))
        self.assertEqual((d.result, d.reasons), ("auto", []))

    def test_secret_needs_approval(self):
        # A secret is SECRET even if it carries a Critical severity.
        d = run(item(), ok([finding("CRITICAL", secret=True, fid="aws-key", package="app/.env")]))
        self.assertEqual((d.result, codes(d)), ("approval", ["SECRET"]))

    def test_reasons_come_in_the_tables_order(self):
        d = run(item(), ok([finding("HIGH", fixable=True, fid="CVE-2"), finding("CRITICAL", fixable=True, fid="CVE-1"),
                            finding("SECRET", secret=True, fid="rule")], age_days=30, coverage=NO_DISTRO),
                pol(problems=["bad"]))
        self.assertEqual(codes(d), ["CRITICAL", "HIGH_FIXABLE", "SECRET", "OS_NOT_COVERED",
                                    "EXCEPTIONS_PROBLEM", "VULN_DB_OLD"])

    def test_os_not_covered_needs_approval(self):
        d = run(item(), ok(coverage=[{"distro": "alpine", "version": "3", "covered": False}]))
        self.assertEqual((d.result, codes(d)), ("approval", ["OS_NOT_COVERED"]))
        self.assertIn("alpine", d.reasons[0]["detail"])

    def test_empty_coverage_is_not_covered(self):
        d = run(item(), ok(coverage=[]))
        self.assertEqual(codes(d), ["OS_NOT_COVERED"])

    def test_no_distro_needs_approval(self):
        d = run(item(), ok(coverage=NO_DISTRO))
        self.assertEqual((d.result, codes(d)), ("approval", ["OS_NOT_COVERED"]))

    def test_one_uncovered_row_among_covered_ones_needs_approval(self):
        rows = covered() + [{"distro": "alpine", "version": "3", "covered": False}]
        self.assertEqual(codes(run(item(), ok(coverage=rows))), ["OS_NOT_COVERED"])

    def test_third_party_rpm_covered_is_auto(self):
        d = run(item(kind="file"), ok(kind="rpm", coverage=NO_DISTRO))
        self.assertEqual((d.result, d.reasons), ("auto", []))

    def test_third_party_rpm_needs_approval_when_the_call_changes(self):
        d = run(item(kind="file"), ok(kind="rpm", coverage=NO_DISTRO), third_party_rpm_covered=False)
        self.assertEqual(codes(d), ["OS_NOT_COVERED"])

    def test_third_party_rpm_when_the_db_lacks_el10_is_not_covered(self):
        d = run(item(kind="file"), ok(kind="rpm", coverage=NO_DISTRO), db_os=frozenset({("ubuntu", "24")}))
        self.assertEqual((d.result, codes(d)), ("approval", ["OS_NOT_COVERED"]))

    def test_the_rpm_rule_does_not_cover_a_named_uncovered_distro(self):
        an = ok(kind="rpm", coverage=[{"distro": "almalinux", "version": "8", "covered": False}])
        self.assertEqual(codes(run(item(kind="file"), an)), ["OS_NOT_COVERED"])

    def test_rpm_rule_needs_el_distro_in_cfg(self):
        an = ok(kind="rpm", coverage=NO_DISTRO)
        d = decide(item(kind="file"), an, pol(), {"db_os": DB_OS})
        self.assertEqual((d.result, codes(d)), ("approval", ["OS_NOT_COVERED"]))

    def test_the_rpm_rule_does_not_apply_to_an_image(self):
        self.assertEqual(codes(run(item(), ok(kind="image", coverage=NO_DISTRO))), ["OS_NOT_COVERED"])

    def test_old_vuln_db_needs_approval(self):
        d = run(item(), ok(age_days=15))
        self.assertEqual((d.result, codes(d)), ("approval", ["VULN_DB_OLD"]))
        self.assertIn("15", d.reasons[0]["detail"])

    def test_vuln_db_at_the_limit_is_fine(self):
        self.assertEqual(run(item(), ok(age_days=14)).result, "auto")

    def test_vuln_db_limit_comes_from_cfg(self):
        self.assertEqual(codes(run(item(), ok(age_days=8), vuln_db_max_age_days=7)), ["VULN_DB_OLD"])

    def test_defaults_are_the_planned_calls(self):
        self.assertEqual((policy.RAW_FEED_OUTCOME, policy.OCP_NEEDS_APPROVAL, policy.THIRD_PARTY_RPM_COVERED,
                          policy.THIRD_PARTY_RPM_EL_MAJOR, policy.VULN_DB_MAX_AGE_DAYS),
                         ("auto", True, True, "10", 14))


class ExceptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, doc, raw=False):
        path = os.path.join(self.tmp, "vuln-exceptions.json")
        data = doc if raw else json.dumps(doc)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def test_matching_exception_waives_and_lists(self):
        f = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")
        d = run(item(), ok([f]), pol([exception()]))
        self.assertEqual((d.result, d.reasons), ("auto", []))
        self.assertEqual(d.waived, [{"id": "CVE-2026-1234", "package": "git-lfs",
                                     "approved_by": "taylor", "expires": "2026-12-20"}])

    def test_waived_finding_is_listed_once_even_if_found_twice(self):
        f = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")
        g = dict(f, scanner="trivy", version="2.0")
        d = run(item(), ok([f, g]), pol([exception()]))
        self.assertEqual(len(d.waived), 1)

    def test_exception_needs_id_and_package_match(self):
        same_id = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="other")
        same_pkg = finding("CRITICAL", fixable=True, fid="CVE-2026-9999", package="git-lfs")
        d = run(item(), ok([same_id, same_pkg]), pol([exception()]))
        self.assertEqual((d.result, codes(d), d.waived), ("approval", ["CRITICAL"], []))
        self.assertEqual(len(d.reasons[0]["findings"]), 2)

    def test_exception_waives_only_its_finding(self):
        waived = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")
        kept = finding("CRITICAL", fixable=True, fid="CVE-2026-5555", package="git-lfs")
        d = run(item(), ok([waived, kept]), pol([exception()]))
        self.assertEqual(d.reasons[0]["findings"], ["CVE-2026-5555 git-lfs 1.0"])
        self.assertEqual(len(d.waived), 1)

    def test_expired_exception_does_not_waive(self):
        p = load_policy(self.write({"exceptions": [exception(expires="2026-11-01")]}), TODAY, COMMIT)
        d = run(item(), ok([finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")]), p)
        self.assertEqual(d.waived, [])
        self.assertEqual(codes(d), ["CRITICAL", "EXCEPTIONS_PROBLEM"])

    def test_problem_marks_every_analysed_item(self):
        p = pol(problems=["exception for X in y expired"])
        for kind in ("image", "rpm"):
            d = run(item(), ok(kind=kind), p)
            self.assertEqual((d.result, codes(d)), ("approval", ["EXCEPTIONS_PROBLEM"]))
        self.assertIn("expired", d.reasons[0]["detail"])

    def test_problem_skips_raw_files(self):
        d = run(item(kind="file"), skipped("NOT_ANALYSED"), pol(problems=["bad"]))
        self.assertEqual((d.result, d.reasons), ("auto", []))

    def test_bad_json_is_a_problem_not_a_raise(self):
        p = load_policy(self.write("{not json", raw=True), TODAY, COMMIT)
        self.assertEqual(len(p.problems), 1)
        self.assertEqual(p.exceptions, [])
        self.assertEqual(p.sha256, hashlib.sha256(b"{not json").hexdigest())
        self.assertEqual(codes(run(item(), ok(), p)), ["EXCEPTIONS_PROBLEM"])

    def test_missing_file_is_a_problem_with_no_hash(self):
        p = load_policy(os.path.join(self.tmp, "nope.json"), TODAY, COMMIT)
        self.assertEqual((len(p.problems), p.sha256, p.exceptions), (1, None, []))

    def test_wrong_shapes_are_problems_not_raises(self):
        for doc in ([], "text", 5, None, {"exceptions": "x"}, {"exceptions": {"a": 1}},
                    {"exceptions": ["x", 3, None]},
                    {"exceptions": [exception(expires=20261220)]},
                    {"exceptions": [exception(fid=["a"])]}):
            with self.subTest(doc=doc):
                p = load_policy(self.write(doc), TODAY, COMMIT)
                self.assertTrue(p.problems)
                self.assertEqual(p.exceptions, [])

    def test_bytes_that_are_not_text_are_a_problem(self):
        p = load_policy(self.write(b"\xff\xfe\x00", raw=True), TODAY, COMMIT)
        self.assertTrue(p.problems)

    def test_over_90_days_is_a_problem(self):
        p = load_policy(self.write({"exceptions": [exception(expires="2027-03-01")]}), TODAY, COMMIT)
        self.assertEqual(p.exceptions, [])
        self.assertIn("90", p.problems[0])

    def test_missing_field_is_a_problem(self):
        e = exception()
        del e["approved_by"]
        p = load_policy(self.write({"exceptions": [e]}), TODAY, COMMIT)
        self.assertEqual(p.exceptions, [])
        self.assertIn("approved_by", p.problems[0])

    def test_good_file_loads_clean(self):
        path = self.write({"_how": "ask", "exceptions": [exception()]})
        p = load_policy(path, TODAY, COMMIT)
        self.assertEqual((p.problems, len(p.exceptions), p.commit), ([], 1, COMMIT))
        with open(path, "rb") as f:
            self.assertEqual(p.sha256, hashlib.sha256(f.read()).hexdigest())

    def test_empty_exceptions_list_is_fine(self):
        p = load_policy(self.write({"exceptions": []}), TODAY, COMMIT)
        self.assertEqual((p.problems, p.exceptions), ([], []))


class RecordTests(unittest.TestCase):
    def assertValid(self, rec):
        with open(SCHEMA, encoding="utf-8") as f:
            schema = json.load(f)
        sub = dict(schema["properties"]["decision"], **{"$defs": schema["$defs"]})
        jsonschema.validate(rec, sub)

    def test_reasons_list_every_finding(self):
        many = [finding("CRITICAL", fixable=True, fid="CVE-2026-%04d" % i, package="pkg%d" % i) for i in range(600)]
        d = run(item(), ok(many))
        self.assertEqual(len(d.reasons[0]["findings"]), 600)  # past analyse.GATED_MAX
        self.assertEqual(d.reasons[0]["findings"][0], "CVE-2026-0000 pkg0 1.0")

    def test_duplicate_findings_count_once(self):
        # grype reports a Go binary and its copy in a bootc image's ostree store as two findings with
        # the same id, package and version. A person sees one line, and the count says one.
        a = finding("CRITICAL", fixable=True, fid="CVE-2026-7", package="runc")
        b = dict(a)
        c = finding("HIGH", fixable=True, fid="CVE-2026-8", package="runc")
        d = run(item(), ok([a, b, c, dict(c)]))
        by = {r["code"]: r for r in d.reasons}
        self.assertEqual(by["CRITICAL"]["findings"], ["CVE-2026-7 runc 1.0"])
        self.assertEqual(by["HIGH_FIXABLE"]["findings"], ["CVE-2026-8 runc 1.0"])
        self.assertIn("1 Critical", by["CRITICAL"]["detail"])
        self.assertIn("1 High", by["HIGH_FIXABLE"]["detail"])

    def test_two_secrets_of_one_rule_in_one_file_stay_a_secret(self):
        # merge() joins findings on id, package and version, and a secret has no version. Still a SECRET.
        s = finding("SECRET", secret=True, fid="aws-key", package="app/.env")
        s["scanner"], s["fixable"], s["version"] = "trivy", True, ""
        d = run(item(), ok([s, dict(s)]))
        self.assertEqual((d.result, codes(d)), ("approval", ["SECRET"]))
        self.assertEqual(d.reasons[0]["findings"], ["aws-key app/.env"])

    def test_findings_are_split_by_reason(self):
        d = run(item(), ok([finding("CRITICAL", fixable=True, fid="C1"), finding("HIGH", fixable=True, fid="H1"),
                            finding("HIGH", fixable=False, fid="H2"),
                            finding("SECRET", secret=True, fid="S1", package="t")]))
        by = {r["code"]: r["findings"] for r in d.reasons}
        self.assertEqual(by, {"CRITICAL": ["C1 openssl 1.0"], "HIGH_FIXABLE": ["H1 openssl 1.0"],
                              "SECRET": ["S1 t 1.0"]})

    def test_finding_text_has_no_stray_space_or_none(self):
        s = dict(finding("SECRET", secret=True, fid="aws-key", package="app/.env"), version="")
        n = dict(finding("CRITICAL", fixable=True), id=None, package=None)
        d = run(item(), ok([s, n]))
        by = {r["code"]: r["findings"] for r in d.reasons}
        self.assertEqual(by["SECRET"], ["aws-key app/.env"])
        self.assertEqual(by["CRITICAL"], ["1.0"])

    def test_dmz_text_is_cleaned(self):
        f = finding("CRITICAL", fixable=True, fid="CVE-1\nX", package="p" * 500)
        text = run(item(), ok([f])).reasons[0]["findings"][0]
        self.assertNotIn("\n", text)
        self.assertLessEqual(len(text), 200)

    def test_record_has_policy_commit_and_sha256(self):
        sha = "d" * 64
        p = pol([exception()], sha256=sha)
        d = run(item(), ok([finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs"),
                            finding("HIGH", fixable=True)]), p)
        rec = d.record(p, now=NOW)
        self.assertEqual(rec["result"], "approval")
        self.assertEqual((rec["policy_commit"], rec["exceptions_sha256"], rec["decided_at"]),
                         (COMMIT, sha, "2026-11-28T01:02:03Z"))
        self.assertEqual(rec["waived"][0]["approved_by"], "taylor")
        self.assertEqual(set(rec), {"result", "reasons", "waived", "policy_commit",
                                    "exceptions_sha256", "decided_at"})
        self.assertValid(rec)

    def test_record_for_every_outcome_fits_the_schema(self):
        cases = [run(item(verdict="rejected", code="MALWARE"), skipped("REJECTED")),
                 run(item(), ok()), run(item(), ok([finding("CRITICAL", fixable=True)]), pol(problems=["bad"])),
                 run(item(kind="ocp"), skipped())]
        for d in cases:
            with self.subTest(result=d.result):
                self.assertValid(d.record(pol(), now=NOW))

    def test_record_with_no_file_has_null_hash(self):
        rec = run(item(), ok()).record(pol(sha256=None), now=NOW)
        self.assertIsNone(rec["exceptions_sha256"])
        self.assertValid(rec)

    def test_decided_at_defaults_to_the_clock_in_utc(self):
        rec = run(item(), ok()).record(pol())
        self.assertRegex(rec["decided_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_non_utc_clock_is_converted(self):
        local = datetime(2026, 11, 28, 3, 2, 3, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(run(item(), ok()).record(pol(), now=local)["decided_at"], "2026-11-28T01:02:03Z")


class CombineTests(unittest.TestCase):
    """policy.combine: one item's block from the decisions of its subjects (ruling F)."""

    def test_the_worst_result_wins(self):
        auto = policy.Decision(policy.AUTO)
        appr = policy.Decision(policy.APPROVAL, [{"code": "SECRET", "detail": "d", "findings": []}])
        block = policy.Decision(policy.BLOCKED, [{"code": "REJECTED", "detail": "r", "findings": []}])
        for group, want in (([auto, auto], "auto"), ([auto, appr], "approval"), ([appr, auto], "approval"),
                            ([auto, appr, block], "blocked"), ([block, appr], "blocked")):
            with self.subTest(want=want):
                self.assertEqual(policy.combine(group).result, want)

    def test_every_reason_is_kept_and_exact_duplicates_are_dropped(self):
        one = run(item(), ok([finding("CRITICAL", fixable=True, fid="C1")]))
        two = run(item(), ok([finding("CRITICAL", fixable=True, fid="C2"), finding("HIGH", fixable=True, fid="H2")]))
        same = run(item(), ok([finding("CRITICAL", fixable=True, fid="C1")]))
        got = policy.combine([one, two, same])
        self.assertEqual([(r["code"], r["findings"]) for r in got.reasons],
                         [("CRITICAL", ["C1 openssl 1.0"]), ("CRITICAL", ["C2 openssl 1.0"]),
                          ("HIGH_FIXABLE", ["H2 openssl 1.0"])])

    def test_the_same_reason_text_from_two_subjects_shows_once(self):
        # Two platforms of one image that both lack a covered OS: one OS_NOT_COVERED line is enough.
        a = run(item(), ok(coverage=NO_DISTRO))
        b = run(item(), ok(coverage=NO_DISTRO))
        self.assertEqual(codes(policy.combine([a, b])), ["OS_NOT_COVERED"])

    def test_waived_entries_are_deduped(self):
        p = pol([exception()])
        f = finding("CRITICAL", fixable=True, fid="CVE-2026-1234", package="git-lfs")
        a, b = run(item(), ok([f]), p), run(item(), ok([f]), p)
        self.assertEqual(len(a.waived), 1)
        self.assertEqual(policy.combine([a, b]).waived, a.waived)

    def test_one_decision_comes_back_the_same(self):
        d = run(item(), ok([finding("CRITICAL", fixable=True)]))
        got = policy.combine([d])
        self.assertEqual((got.result, got.reasons, got.waived), (d.result, d.reasons, d.waived))

    def test_it_does_not_change_or_share_its_input(self):
        d = run(item(), ok([finding("CRITICAL", fixable=True)]))
        before = d.record(pol(), now=NOW)
        got = policy.combine([d, d])
        got.reasons[0]["findings"].append("x")
        got.waived.append({"id": "x"})
        self.assertEqual(d.record(pol(), now=NOW), before)

    def test_the_block_fits_the_schema_and_uses_one_policy(self):
        p = pol(sha256="e" * 64)
        got = policy.combine([run(item(), ok(), p), run(item(), ok([finding("SECRET", secret=True)]), p)])
        rec = got.record(p, now=NOW)
        self.assertEqual((rec["result"], rec["policy_commit"], rec["exceptions_sha256"]), ("approval", COMMIT, "e" * 64))
        with open(SCHEMA, encoding="utf-8") as f:
            schema = json.load(f)
        jsonschema.validate(rec, dict(schema["properties"]["decision"], **{"$defs": schema["$defs"]}))

    def test_nothing_to_combine_is_a_bug(self):
        with self.assertRaises(ValueError):
            policy.combine([])


if __name__ == "__main__":
    unittest.main()
