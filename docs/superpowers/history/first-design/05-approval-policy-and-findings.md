> **Moved.** The current page is [Approval and findings](../../../02-design/05-approval-and-findings.md).

# 05 — Approval Policy and Findings Management

> **Status (December 2026):** Changed while building, with git records and a reviewer page, not DefectDojo or OPA. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#05-approval-policy-and-findings).

## 5.1 The policy (your rules, made explicit)

Your rules, plus a few additions marked **[added]** that close gaps. Each boundary has its own policy file; AuthorizingBody-2 can tighten or loosen it.

### Hard fail — blocks promotion; no SecurityOfficer override (AuthorizingBody exception only)

| Rule | Why |
|------|-----|
| Computed hash ≠ vendor-published hash | Tampered or corrupted |
| Vendor signature invalid, or missing where the vendor always signs | Not authentic |
| Malware detected by any engine (until a false positive is confirmed and documented) | |
| **[added]** Own-build provenance missing or doesn't match the artifact | Can't prove what was built |
| **[added]** Mutable reference in intake (tag instead of digest) | Can't prove what was vetted |
| **[added]** Helm chart references an image not in intake | Bypasses vetting |

### SecurityOfficer review and sign-off required

| Rule | Source |
|------|--------|
| Any **Critical**, fix available or not | You |
| Any **High with a fix available** | You |
| **[added]** Any CVE on the **CISA KEV** list, any severity | Known exploited beats severity score. Grype reports KEV status. |
| **[added]** **Unverifiable provenance**: vendor publishes neither hash nor signature | Nothing to verify against |
| **[added]** Secrets found in content destined for deployment | |
| **[added]** Every **release** (monthly transfer, CS release): one sign-off on the release summary | Items can auto-pass, but someone owns the release |

### Document and proceed (no sign-off)

| Rule |
|------|
| High with **no fix available** |
| Medium, Low, Negligible, Unknown |

### Policy decision flow

```mermaid
flowchart TD
    A["Normalized findings<br/>Grype + Trivy deduped,<br/>advisories, AV, integrity"] --> B{"Any hard-fail rule?"}
    B -- yes --> R["REJECT<br/>delete artifact, keep evidence"]
    B -- no --> C{"Critical?<br/>KEV?<br/>High with fix?<br/>Unverifiable provenance?<br/>Secrets?"}
    C -- yes --> D{"Covered by an unexpired<br/>risk acceptance or VEX<br/>for this digest?"}
    D -- yes --> P["PASS - documented"]
    D -- no --> I{{"SecurityOfficer review<br/>DefectDojo + GitLab approval"}}
    I -- "accept, time-boxed" --> P
    I -- "reject" --> R
    I -- "not affected" --> V["Write OpenVEX statement"] --> P
    C -- no --> P
    P --> PR["Promote to trusted<br/>sign promotion attestation"]
```

### Definitions the policy needs (decide once, write down)

| Term | Proposed definition |
|------|---------------------|
| Severity | Highest severity reported by Grype or Trivy for the same CVE + component. Distro severity for distro packages. |
| Fix available | Scanner reports `fixed` with a fixed-in version. For RHEL, this usually means the fix is already in the repo, so the reference build should have it, and a finding on the reference build is a real gap. |
| Risk acceptance scope | One CVE + one component + one artifact digest. A new digest (new version) is re-evaluated. |
| Risk acceptance expiry | Default: until the next CS release or 90 days, whichever comes first. |
| "Not affected" | Recorded as OpenVEX with a justification code (e.g., `vulnerable_code_not_in_execute_path`). No expiry, but re-reviewed if the component version changes. |

### Policy as code

```yaml
# policy/AuthorizingBody1/policy.yaml  (security-owned repo; changes need SecurityOfficer approval)
version: 2026.11.0
hard_fail:
  - integrity.vendor_hash_mismatch
  - authenticity.signature_invalid
  - authenticity.signature_missing_where_expected
  - malware.detected
  - provenance.missing_or_mismatch
  - intake.mutable_reference
  - helm.unvetted_image_reference
review_required:
  - vuln.severity == "critical"
  - vuln.severity == "high" and vuln.fix_state == "fixed"
  - vuln.kev == true
  - provenance.unverifiable
  - secrets.found
document_only:
  - vuln.severity == "high" and vuln.fix_state != "fixed"
  - vuln.severity in ["medium","low","negligible","unknown"]
risk_acceptance:
  default_expiry_days: 90
  expire_at_next_cs_release: true
honor_vex_from: [AuthorizingBody1]          # AuthorizingBody-2's file might say [AuthorizingBody2] only, or [AuthorizingBody1, AuthorizingBody2]
```

The evaluator (OPA/Conftest, or a small script) reads normalized findings plus this file and writes the **policy decision attestation**. That attestation includes the policy version, so you can always answer "under which rules was this approved?"

## 5.2 GitLab as the gate

| GitLab Ultimate feature | Use |
|-------------------------|-----|
| **Merge request approval rules** | Intake MRs need a second admin. Policy-repo MRs need an SecurityOfficer. |
| **Protected environments + deployment approvals** | `trusted-promotion` environment: the promotion job for a flagged item pauses until a member of the SecurityOfficer group approves. The approval is recorded with identity and time. |
| **Pipeline execution policies** (security policies) | Mandatory vetting jobs are injected by security policy and **can't be removed by editing `.gitlab-ci.yml`**. This is the separation of duties between admins and security. |
| **Compliance frameworks** | Label intake/release projects; enforce the above. |
| **Audit events** | Who approved what, when. Export for AU controls. |
| **CODEOWNERS** | Policy files and release manifests owned by the right groups |

**Flow for a flagged item:** vetting pipeline → policy = review → findings pushed to DefectDojo → `promote` job waits on the protected environment → SecurityOfficer reviews in DefectDojo, records risk acceptance(s) → SecurityOfficer approves the GitLab deployment, referencing the DefectDojo acceptance IDs → promotion job signs the approval attestation (including acceptance IDs and expiry) and promotes.

## 5.3 DefectDojo

**What it is:** An open-source vulnerability management platform (an OWASP flagship project). It doesn't scan anything itself. It **collects** results from scanners and gives you one place to triage them.

**Why it fits here:**

- **Imports 200+ scanner formats**, including Grype, Trivy, Tenable/Nessus (Tenable), Anchore, OpenSCAP, gitleaks, and more. Grype, Trivy, Tenable, and SCC results end up in one view.
- **Deduplication.** The same CVE found by Grype and Trivy becomes one finding, not two.
- **Risk acceptance with expiry.** This is exactly your SecurityOfficer sign-off: who accepted, why, until when. Expired acceptances reopen automatically.
- **Products and engagements.** Model each baseline as a Product, each CS release or monthly transfer as an Engagement, and each pipeline run as a Test. You get history: "this CVE has been open in B2 since 2026-Q3."
- **SLA tracking** by severity. Useful for showing remediation timelines to the AuthorizingBody.
- **Reports and API.** Generate the SecurityOfficer review package. Export findings toward POA&M entries.
- **Runs offline.** Deploy one on each side; the high-side instance has no external dependencies.

**How it fits with the other tools**

| Tool | Question it answers |
|------|---------------------|
| Grype / Trivy | "What's vulnerable in this artifact right now?" |
| **DefectDojo** | "What did we find, what did we decide, who decided, and when does the decision expire?" |
| Dependency-Track | "Something we already approved just became vulnerable. Which artifacts and which baselines?" |
| GitLab | "Was the gate passed, and by whom?" |

**Option:** GitLab Ultimate's built-in vulnerability report could do some of this. It works best with GitLab's own scanner formats; Grype and Tenable results need conversion, and its risk-acceptance workflow is thinner. Recommendation: **DefectDojo for findings, GitLab for the gate.** DefectDojo Pro (commercial) adds better dashboards and support if needed. See [12](12-options-good-better-best.md#findings-management).

## 5.4 Emergency path

Same stages, faster. Nothing is skipped; waiting is.

| Normal | Emergency |
|--------|-----------|
| Batched into the monthly intake | Single-item intake MR labeled `emergency`, approved by a second admin |
| Shared runners | Priority runner pool |
| SecurityOfficer review only if flagged | **SecurityOfficer review always**, because it's out of cycle |
| Monthly transfer | Out-of-cycle transfer media (same CM process, same two-person handling) |
| Full air-gap rehearsal + reference builds | Targeted test: reference build of the affected role only. The full rehearsal happens in the next scheduled cycle. |
| Included in the quarterly CS release | Emergency CS release increment (e.g., `CS-B2-2027Q1-r1-E1`), folded into the next quarterly release |

**Can't be skipped, ever:** integrity, authenticity, malware, vulnerability scan, policy evaluation, SecurityOfficer approval, signed evidence, two-person media handling, receipt verification on the high side.
