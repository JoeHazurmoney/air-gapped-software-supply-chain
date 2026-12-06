# 05. Approval and findings

This page sets the rules for promotion, review, findings and urgent fixes. Read it if you write policy, review findings or approve promotions. It follows [04 vetting and evidence](04-vetting-and-evidence.md) and comes before [06 transfer and import](06-transfer-and-import.md).

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F5](../07-roadmap/02-phase-1-one-shot.md#os-f5-approve-and-promote) builds this page. [OS-F4](../07-roadmap/02-phase-1-one-shot.md#os-f4-check-it-again-inside) builds the scan exceptions and the stale-data rule. No story builds the emergency path.

## The idea in short

Vetting finds facts. Policy turns them into one decision for each item. A person looks only where the policy says a person must.

If every item needed a click, people would stop reading and find a way around the path. If none did, a Critical finding could slip through. So the policy has three outcomes:

- **Block.** The item is rejected and never promotes. Its record stays. Its bytes leave quarantine after a review window, 30 days by default.
- **Approval.** A person reviews the item before it promotes.
- **Auto.** The item promotes with no click. Its record names the policy, not a person, so the record is honest that nobody approved it.

Each boundary has its own policy file. The boundary's approving authority can tighten or loosen it, and changes need the approver's review.

## The policy

Some rules were added to the original list to close gaps. They are marked **added**. Three review rows are marked **built in the lab**, and [vetting and the decision](../03-as-built/04-vetting-recheck.md) covers them. The YAML example is the first design's shorter list and omits them.

### Hard fail: blocks promotion

Only the security officer can grant an exception. An approver cannot.

| Rule | Why |
|---|---|
| Computed hash differs from the vendor's published hash | Tampered or damaged |
| Vendor signature is invalid, or missing where the vendor always signs | Not authentic |
| Malware found by any engine, until a false positive is confirmed and written down | Unsafe content |
| **Added.** Own-build provenance is missing or does not match the artifact | Cannot prove what was built |
| **Added.** A mutable reference in the intake, such as a tag instead of a digest | Cannot prove what was vetted |
| **Added.** A Helm chart names an image that is not in the intake | Bypasses vetting |

A confirmed false positive is waived by a scan exception, never by a click. The exception names the exact signature, gives a written reason of at least 20 characters and goes through review. It covers one catalog entry only. Vetting then scans the file again and lists every hit. Any unlisted hit rejects the file. A scan limit, an encrypted result or a test-file name can never be waived.

### Review: an approver signs off

| Rule | Note |
|---|---|
| Any **Critical** or **High** finding **with a fix available** | A finding with no fix gives the owner nothing to apply, so it is documented instead. |
| **Added.** Any CVE on the Known Exploited Vulnerabilities (KEV) list, at any severity | Known exploitation beats the severity score. [Grype](../06-reference/glossary.md#grype) reports KEV status. |
| **Added.** Unverifiable provenance: the vendor publishes neither hash nor signature | Nothing to verify against |
| **Added.** A secret found in content meant for deployment | |
| **Added.** Every release or transfer gets one sign-off on its summary | Items may pass alone, but a person owns the whole. |
| **Built in the lab.** A failed or missing scan, an unsupported operating system, an item the checks could not decide, or a bad exceptions file | An unknown is never read as clean. |
| **Built in the lab.** Scanner data older than 14 days | Stale data cannot be trusted to find new CVEs. |
| **Built in the lab.** An OpenShift archive | Nobody scans the archive as a whole, so a person looks. |

### Document and proceed: no sign-off

- A High finding with no fix available.
- Medium, Low, Negligible and Unknown findings.

### Decision flow

```mermaid
flowchart TD
  A["Normalized findings<br/>Grype and Trivy deduplicated,<br/>advisories, malware, integrity"] --> B{"Any hard-fail rule?"}
  B -- yes --> R["BLOCKED<br/>keep evidence, never promote"]
  B -- no --> C{"Critical or High with a fix?<br/>KEV? Unverifiable provenance?<br/>Secret? Scan failed?"}
  C -- no --> AU["AUTO<br/>record names the policy"]
  C -- yes --> D{"Covered by an unexpired<br/>waiver or VEX<br/>for this digest?"}
  D -- yes --> AU
  D -- no --> I{{"APPROVAL<br/>approver reviews<br/>in the gate"}}
  I -- "accept, time-boxed" --> P["Promote<br/>record names who clicked"]
  I -- "reject" --> R
  I -- "not affected" --> V["Write a VEX statement"] --> P
  AU --> M["Move to the approved store"]
  P --> M
  M --> S["Sign the promotion attestation<br/>(Phase 2)"]
  classDef planned stroke-dasharray: 5 5
  class S planned
```

*Dashed boxes are planned, not built.*

### Terms the policy needs

Decide these once and write them down.

| Term | Definition |
|---|---|
| Severity | The highest severity that Grype or Trivy reports for the same CVE and component. Distribution severity for distribution packages. |
| Fix available | The scanner reports a fixed-in version. On RHEL this usually means the fix is already in the repo. A finding on a reference build is then a real gap. |
| Waiver scope | One CVE, one component and one artifact digest. A new digest is judged again. |
| Waiver expiry | At most 90 days. If the program cuts baseline releases (see [07](07-release-engineering.md)), the next release also ends it. A waiver that expires reopens the finding. |
| "Not affected" | Recorded as an OpenVEX statement with a justification code, such as `vulnerable_code_not_in_execute_path`. It has no expiry, but a new component version brings a new review. |

### Policy as code

The policy lives in a security-owned repository. The evaluator reads the normalized findings and this file, then writes the decision with the policy version. So you can always answer "under which rules was this approved?"

```yaml
# policy/<boundary>/policy.yaml  (security-owned repo; changes need approver review)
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
  - vuln.severity in ["critical", "high"] and vuln.fix_state == "fixed"
  - vuln.kev == true
  - provenance.unverifiable
  - secrets.found
document_only:
  - vuln.severity == "high" and vuln.fix_state != "fixed"
  - vuln.severity in ["medium", "low", "negligible", "unknown"]
risk_acceptance:
  default_expiry_days: 90
  expire_at_next_release: true
honor_vex_from: [vetting-boundary]   # the target boundary's file may list its own authority, or both
```

The evaluator may be OPA with Conftest or a small script. Either way the file is data, and the decision is a record.

## GitLab as the gate

GitLab gives the gate its controls. The design uses GitLab Ultimate. Protected environments need a paid tier, and the lab's Community Edition has none.

| Feature | Use |
|---|---|
| Merge request approval rules | Intake merge requests need a second administrator. Policy merge requests need an approver. |
| Protected environments with deployment approvals | The promotion job for a flagged item pauses until a member of the approver group approves. GitLab records who and when. |
| Pipeline execution policies | Security policy injects the vetting jobs. Editing `.gitlab-ci.yml` cannot remove them, which separates administrators from security. |
| Compliance frameworks | Label intake and release projects so the rules above are enforced. |
| Audit events | Who approved what, and when. Export them as control evidence. |
| Code owners | The right group owns policy files and release manifests. |

**Flow for a flagged item.**

1. The vetting pipeline sets the decision to approval.
2. Findings go to the findings system.
3. The promotion job waits on the protected environment.
4. The approver reviews the findings and records any waiver.
5. The approver approves the GitLab deployment and cites the waiver IDs.
6. The promotion job signs the approval attestation, with waiver IDs and expiry, and promotes.

The approval must be a manual, identity-bound click. The job asks GitLab who started it and never trusts a job variable for that. Whoever starts a manual job can set variables on it, so a variable could name someone else.

**Who may run a job.** Only named operators may start an intake run or set its variables. GitLab refuses anyone else. A job's settings change only through a reviewed file in the repository. So nobody can change the checks at run time.

**The waiting list.** One page lists every item that waits for an approver. Each row shows the item's age, the rule that sent it and a link to its reviewer page. An item that waits past a set time is marked overdue, so risky items are not left to sit.

## The findings system

[DefectDojo](../06-reference/glossary.md#defectdojo) is an open-source vulnerability management platform. It scans nothing. It collects scanner results for triage in one place.

Why it fits:

- It imports more than 200 scanner formats, including Grype, Trivy and OpenSCAP.
- It deduplicates. The same CVE from Grype and Trivy becomes one finding.
- It tracks risk acceptance with an expiry. Expired acceptances reopen on their own.
- Each baseline is a Product, each release or transfer is an Engagement and each pipeline run is a Test. That gives history, such as "this CVE has been open in B2 since 2026-Q3".
- It tracks fix deadlines by severity, which helps show remediation timelines.
- It has reports and an API, so it can build the review package and feed plans of action.
- It runs offline. Put one on each side. The target-side instance needs nothing external.

| Tool | The question it answers |
|---|---|
| Grype and Trivy | What is vulnerable in this artifact right now? |
| DefectDojo | What did we find, what did we decide, who decided and when does it expire? |
| [Dependency-Track](../06-reference/glossary.md#dependency-track) | Something we approved just became vulnerable. Which artifacts and baselines? See [09 monitoring](09-monitoring.md). |
| GitLab | Was the gate passed, and by whom? |

GitLab Ultimate's built-in vulnerability report could do part of this. It works best with GitLab's own scanner formats, Grype and Tenable results need conversion, and its risk-acceptance flow is thinner. The first design recommended DefectDojo for findings and GitLab for the gate. A small trade study will decide between DefectDojo and the lab's reviewer page (Joe, 2026-12-06). DefectDojo Pro adds dashboards and support if needed. See [11 options](11-options.md).

## The emergency path

An urgent fix takes the same stages, only faster. Nothing but the waiting is skipped.

| Normal | Emergency |
|---|---|
| Batched into the monthly intake | A single-item intake merge request, labeled `emergency`, approved by a second administrator |
| Shared runners | A priority runner pool |
| Approver reviews only if flagged | The approver always reviews, because it is out of cycle |
| Monthly transfer | An out-of-cycle bundle, with the same custody process and two-person handling |
| Full rehearsal and reference builds, if the program runs them | A targeted test: a reference build of the affected role only. The full rehearsal runs in the next cycle. |
| Part of the quarterly release, if the program cuts one | An emergency increment, folded into the next quarterly release |

These can never be skipped:

- Integrity, authenticity, the malware scan and the vulnerability scan.
- Policy evaluation and the approver's approval.
- Signed evidence.
- Two-person media handling and receipt checks at the target.

## What the lab built

The lab built the policy and the gate in a smaller form.

| Part | Status |
|---|---|
| Three outcomes per item: `auto`, `approval`, `blocked` | Built. The vetting job writes the decision and every reason into the item's record. |
| Critical or High with a fix needs approval | Built, and it changed the first rule. The first design asked for approval on every Critical. The lab asks only when a fix exists. |
| Secret, failed or missing scan, uncovered operating system, scanner data over 14 days old, OpenShift archive | Built as reasons for approval. |
| A reviewed exceptions file that waives one finding for at most 90 days | Built. Only the security officer can merge it. This stands in for risk acceptance. |
| Scan exception for a known false positive | Built, with the rules above. |
| A person approves in a GitLab job | Built. The job asks GitLab who clicked and checks the approver list. The record names the person. |
| A bot opens one issue for each rejected item | Built. |
| Rejected, blocked and refused items leave quarantine after a window | Built. The promotion job deletes each copy after 30 days. It pushes a removal record first. |
| Reviewer page and records kept in git | Built. This stands in for DefectDojo. |
| KEV list, unverifiable provenance, release sign-off, helm image check | Not built. The first three are Phase 2 work ([section 6](../07-roadmap/02-phase-1-one-shot.md#6-not-in-phase-1)). No plan covers the helm image check. |
| DefectDojo and OPA | Not built. Git and the vetting job replace them. |
| Protected environments and required approvers | Changed. GitLab Community Edition has neither. "Only Maintainers can run the job" plus an approver list stands in. The gate is weaker, and [the lab versus production page](../03-as-built/11-lab-vs-production.md) says how. |
| Two people, and signing the approval | Planned for Phase 2 in the lab. The one-shot backlog requires the second approval in Phase 1 ([OS-F5](../07-roadmap/02-phase-1-one-shot.md#os-f5-approve-and-promote), story OS-F5-S8). |
| Named intake operators, and a waiting list for approvers | Not built. The lab had one approver. The one-shot backlog adds both (OS-F3-S6, OS-F5-S7). |
| Automated policy gates | Planned for Phase 3. |
| The emergency path | Not built. The design says an urgent fix takes the same path, only faster. |

Read more:

- [Promotion](../03-as-built/07-promote.md) covers the gate, the approver check and the index.
- [Vetting and the decision](../03-as-built/04-vetting-recheck.md) covers the rules and the reviewer page.
- [Lab versus production](../03-as-built/11-lab-vs-production.md) lists every stand-in.
