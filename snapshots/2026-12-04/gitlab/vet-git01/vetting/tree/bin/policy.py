"""The promotion decision for each vetted item (story P1-F4-S7).

Each item gets one result: `auto` (it may promote with no click), `approval` (a person must approve)
or `blocked` (it never promotes). The result comes with every reason, finding by finding, so the
person who clicks can see why. Only a rejected item is `blocked`, and then with one reason.

The rules, in this order (docs/superpowers/specs/2026-11-27-p1-f4-s7-promotion-policy-design.md):
REJECTED, NOT_CHECKABLE, ANALYSIS_FAILED or NOT_ANALYSED, then wd2l's gate over the full findings
(CRITICAL, HIGH_FIXABLE, SECRET), OS_NOT_COVERED, EXCEPTIONS_PROBLEM and VULN_DB_OLD. No reason means
`auto`. The gate is wd2l's `vuln_gate.gate`, unchanged: a Critical or High needs approval only when a
fix exists. The findings go through `vuln_gate.merge` first, so a package grype reports twice counts once.

Nothing here reads a network, a clock or an environment variable on its own. The job gives it the
policy, the config and (to `record`) the time. Python 3.12, standard library only.
"""
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone

import analyse
from scan import clean_label

# vuln_gate sits in bin/wd2l. Appended, so no other module name is ever shadowed.
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wd2l"))
import vuln_gate  # noqa: E402

# Taylor's calls (spec "Calls for Taylor"). Each is a default in `cfg`, so another pick is a one-line change.
RAW_FEED_OUTCOME = "auto"          # call 2: a passed raw or feed file has no SBOM; "auto" or "approval"
OCP_NEEDS_APPROVAL = True          # call 3: OpenShift archives are not analysed, so a person looks
THIRD_PARTY_RPM_COVERED = True     # call 4: an RPM with no distro counts as covered when the DB has el10
THIRD_PARTY_RPM_EL_MAJOR = "10"    # the major version that rule looks for, with cfg["el_distro"]
VULN_DB_MAX_AGE_DAYS = 14          # call 5: two missed weekly feeds

AUTO, APPROVAL, BLOCKED = "auto", "approval", "blocked"
EXCEPTIONS_FILE = "vuln-exceptions.json"


@dataclass
class Policy:
    """The exceptions file as loaded. `exceptions` are the valid lines, `problems` say what was wrong,
    `sha256` is the file's hash (None when there was no file) and `commit` is the vetting project's."""
    exceptions: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    sha256: str | None = None
    commit: str = ""


@dataclass
class Decision:
    """`result`, every reason as {code, detail, findings}, and each waived finding."""
    result: str
    reasons: list = field(default_factory=list)
    waived: list = field(default_factory=list)

    def record(self, policy, now=None):
        """The record's and the verdict item's `decision` block. `now` is a datetime, for tests."""
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return {"result": self.result,
                "reasons": [{"code": r["code"], "detail": r["detail"], "findings": list(r["findings"])}
                            for r in self.reasons],
                "waived": [dict(w) for w in self.waived],
                "policy_commit": policy.commit,
                "exceptions_sha256": policy.sha256,
                "decided_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


_WORST = {AUTO: 0, APPROVAL: 1, BLOCKED: 2}


def combine(decisions):
    """One `Decision` for an item from the decisions of its subjects (an image has one per platform).

    The result is the worst one: blocked, then approval, then auto. Every subject's reasons are kept,
    except an exact repeat (same code, detail and findings), and so is every waived entry once. The
    result is a new object, so the inputs are never shared. At least one decision is needed.
    """
    if not decisions:
        raise ValueError("combine needs at least one decision")
    worst = max((d.result for d in decisions), key=lambda r: _WORST[r])
    reasons, seen = [], set()
    for d in decisions:
        for r in d.reasons:
            key = (r["code"], r["detail"], tuple(r["findings"]))
            if key not in seen:
                seen.add(key)
                reasons.append({"code": r["code"], "detail": r["detail"], "findings": list(r["findings"])})
    waived, seen = [], set()
    for d in decisions:
        for w in d.waived:
            key = (w["id"], w["package"], w["approved_by"], w["expires"])
            if key not in seen:
                seen.add(key)
                waived.append(dict(w))
    return Decision(worst, reasons, waived)


def load_policy(path, today, commit):
    """The exceptions file at `path`, checked by wd2l's `load_exceptions` against `today` (YYYY-MM-DD).

    Never raises on what the file holds: a missing or unreadable file, text that is not JSON and a
    wrong shape each become a problem, and the run carries on with no exceptions. The hash is of the
    file's bytes, or None when it could not be read.
    """
    today = today if isinstance(today, str) else today.isoformat()
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as err:
        return Policy([], ["%s could not be read (%s)" % (EXCEPTIONS_FILE, type(err).__name__)], None, commit)
    sha = hashlib.sha256(raw).hexdigest()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        return Policy([], ["%s is not valid JSON text" % EXCEPTIONS_FILE], sha, commit)
    if not isinstance(doc, dict):
        return Policy([], ["%s must hold a JSON object" % EXCEPTIONS_FILE], sha, commit)
    lines = doc.get("exceptions")
    if lines is None:
        lines = []
    if not isinstance(lines, list):
        return Policy([], ["%s: exceptions must be a list" % EXCEPTIONS_FILE], sha, commit)
    problems, usable = [], []
    for n, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            problems.append("exception %d is not an object" % n)
        elif any(line.get(k) is not None and not isinstance(line[k], str) for k in vuln_gate.FIELDS):
            problems.append("exception %d has a field that is not text" % n)
        else:
            usable.append(line)
    valid, more = vuln_gate.load_exceptions({"exceptions": usable}, today)
    return Policy(valid, problems + more, sha, commit)


def _text(f):
    # Only the parts that exist: a secret has no version, and a missing id is not the text "None".
    return clean_label(" ".join(str(x) for x in (f["id"], f["package"], f["version"]) if x not in (None, "")))


def _reason(code, detail, findings=()):
    return {"code": code, "detail": clean_label(detail), "findings": [_text(f) for f in findings]}


def _distro_text(row):
    return "%s %s" % (row["distro"], row["version"]) if row.get("distro") else "no distro"


def _uncovered(analysis, cfg):
    """The coverage rows that are not covered, or one made-up row when there are none to look at."""
    rows = analysis.coverage or [{"distro": "", "version": "", "covered": False}]
    third_party_ok = (
        cfg.get("third_party_rpm_covered", THIRD_PARTY_RPM_COVERED)
        and (cfg.get("el_distro", ""), str(cfg.get("third_party_rpm_el_major", THIRD_PARTY_RPM_EL_MAJOR)))
        in cfg.get("db_os", ()))
    bad = []
    for row in rows:
        if row.get("covered"):
            continue
        # An empty coverage list means grype never reported a distro, which is not a third-party RPM.
        if analysis.kind == "rpm" and not row.get("distro") and analysis.coverage and third_party_ok:
            continue  # a third-party RPM: grype still matches the code inside it (call 4)
        bad.append(row)
    return bad


def _waived(excepted, exceptions):
    by_key = {(e["id"], e["package"]): e for e in exceptions}
    out, seen = [], set()
    for f in excepted:
        key = (f["id"], f["package"])
        if key in seen or key not in by_key:
            continue
        seen.add(key)
        e = by_key[key]
        out.append({"id": e["id"], "package": e["package"], "approved_by": e["approved_by"],
                    "expires": e["expires"]})
    return out


def decide(item, analysis, policy, cfg):
    """The `Decision` for one verdict item and its `analyse.Analysis` (None counts as a failed one).

    `cfg` is a plain dict. Keys, all optional except the last two for an RPM: `vuln_db_max_age_days`,
    `raw_feed_outcome`, `ocp_needs_approval`, `third_party_rpm_covered`, `third_party_rpm_el_major`,
    `db_os` (the run DB's OS rows, a set of (name, major) strings) and `el_distro` (e.g. "almalinux").
    """
    verdict, code = item.get("verdict"), item.get("code")
    if verdict == "rejected":
        return Decision(BLOCKED, [_reason("REJECTED", "the vetting checks rejected it: %s" % (code or "no code"))])
    reasons, waived = [], []
    if verdict != "passed":  # not-checkable, and anything this code does not know, is never auto
        reasons.append(_reason("NOT_CHECKABLE", "the checks could not decide: %s" % (code or "NO_CHECK")))

    if analysis is None:
        reasons.append(_reason("ANALYSIS_FAILED", "there is no SBOM and scan result for this item"))
    elif analysis.status == analyse.FAILED:
        reasons.append(_reason("ANALYSIS_FAILED", "the SBOM and scan pass failed: %s" % (analysis.code or "no code")))
    elif analysis.status == analyse.SKIPPED:
        if analysis.code != analyse.NOT_ANALYSED:  # a skip for any other reason is not a clean pass
            reasons.append(_reason("ANALYSIS_FAILED", "the SBOM and scan pass was skipped: %s" % (analysis.code or "no code")))
        elif item.get("kind") == "ocp":
            if cfg.get("ocp_needs_approval", OCP_NEEDS_APPROVAL):
                reasons.append(_reason("NOT_ANALYSED", "OpenShift archives are not scanned yet, so a person must look"))
        elif cfg.get("raw_feed_outcome", RAW_FEED_OUTCOME) != AUTO:
            reasons.append(_reason("NOT_ANALYSED", "raw and feed files are not scanned, and policy asks for approval"))
    elif analysis.status == analyse.OK:
        # merge() first, as wd2l does: grype lists a Go binary and its copy in a bootc image's ostree store twice.
        gated, excepted = vuln_gate.gate(vuln_gate.merge(analysis.findings), policy.exceptions)
        waived = _waived(excepted, policy.exceptions)
        secrets = [f for f in gated if f["secret"]]
        crits = [f for f in gated if not f["secret"] and f["severity"] == "CRITICAL"]
        highs = [f for f in gated if not f["secret"] and f["severity"] == "HIGH"]
        if crits:
            reasons.append(_reason("CRITICAL", "%d Critical finding(s) with a fix" % len(crits), crits))
        if highs:
            reasons.append(_reason("HIGH_FIXABLE", "%d High finding(s) with a fix" % len(highs), highs))
        if secrets:
            reasons.append(_reason("SECRET", "%d secret(s) found in the image" % len(secrets), secrets))
        bad = _uncovered(analysis, cfg)
        if bad:
            reasons.append(_reason("OS_NOT_COVERED", "the vulnerability database does not cover: %s"
                                   % ", ".join(sorted({_distro_text(r) for r in bad}))))
        if policy.problems:
            reasons.append(_reason("EXCEPTIONS_PROBLEM", "%s: %s" % (EXCEPTIONS_FILE, "; ".join(policy.problems))))
        age = (analysis.vuln_db or {}).get("age_days")
        limit = cfg.get("vuln_db_max_age_days", VULN_DB_MAX_AGE_DAYS)
        if not isinstance(age, int) or age > limit:
            reasons.append(_reason("VULN_DB_OLD", "the vulnerability database is %s days old, limit %d"
                                   % (age if isinstance(age, int) else "an unknown number of", limit)))
    else:  # an unknown status is never a clean scan
        reasons.append(_reason("ANALYSIS_FAILED", "the SBOM and scan pass has an unknown status: %s" % analysis.status))
    return Decision(APPROVAL if reasons else AUTO, reasons, waived)
