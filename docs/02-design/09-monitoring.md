# 09. Continuous monitoring

This page says how the design keeps watching approved content. It is for the security officer, the approvers and anyone who acts on a new flaw in an approved item.

Approval is a snapshot. A clean image today can have new known flaws next month. So the design re-checks approved content on a schedule and has a written way to pull an item back.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F4](../07-roadmap/02-phase-1-one-shot.md#os-f4-check-it-again-inside) builds the hourly run, the 14-day data rule and the reviewer page. [OS-F5](../07-roadmap/02-phase-1-one-shot.md#os-f5-approve-and-promote) opens the issue. Recall waits for Phase 3.

## The loop

```mermaid
flowchart LR
  SB["SBOMs of every approved item<br/>and every bundle"]
  FEED["Scanner database update<br/>a feed drop, weekly in production"]
  RS["Scheduled re-scan<br/>Grype on the approved store"]
  NEW{"New finding matches<br/>the recall policy?"}
  REC["Findings record<br/>reviewer page and issue"]
  APP{{"Approver review"}}
  RCL["Recall procedure"]
  LIST["Signed recall list<br/>in the next bundle"]
  SB --> RS
  FEED --> RS
  RS --> NEW
  NEW -- "no" --> REC
  NEW -- "yes" --> APP
  APP -- "accept, with expiry" --> REC
  APP -- "recall" --> RCL
  RCL --> LIST
  LIST -. "target blocks or removes the file" .-> TGT["Each target"]
  RCL --> SB
```

*The loop has no side door. A recall travels in a bundle, through the same path as any other change.*

## How often the design re-checks

The plan is for production to acquire and vet about once a week. That keeps a vetted set of patches ready, and the team cuts a bundle when it chooses. The scanner database arrives weekly too. The lab runs both nightly to build and test.

| What | Cadence | Tool |
|---|---|---|
| Approved images, charts and open-source files | Weekly, after the database update | [Grype](../06-reference/glossary.md#grype) on stored SBOMs (fast). Images are re-scanned in full every month (thorough). Trivy joins in Phase 2. |
| Network, VMware and Windows advisories | Monthly | An advisory assessment job. It reads vendor advisories by API in the DMZ, and from a snapshot inside the enclaves. |
| Deployed hosts | On the target's existing schedule | [Tenable](../06-reference/glossary.md#tenable). It stays the authority for what is deployed. |
| Reference builds | Each release | Tenable, [SCC](../06-reference/glossary.md#acronyms), [OpenSCAP](../06-reference/glossary.md#openscap) and Grype or Trivy |

Every scan records its database build time. A database more than 14 days old sends every analysed item to a person. A stale scan is never read as clean.

SBOM matching only sees what an SBOM lists. Windows patches and network firmware are not in that view, so the monthly advisory assessment covers them.

## Dependency-Track and DefectDojo

The first design used [Dependency-Track](../06-reference/glossary.md#dependency-track) as the watcher. It holds one project for each approved digest and one for each bundle, tagged by baseline and environment. It answers "CVE-X dropped today, which approved items and baselines contain it?" in seconds. Inside an enclave it uses Trivy as its analyzer. The weekly Trivy database feeds it, so it needs no separate vulnerability mirror. It sends findings to [DefectDojo](../06-reference/glossary.md#defectdojo) and notices to issues or email.

The current design does not depend on either tool. Its baseline is the scheduled re-scan, the reviewer page and an issue for each finding. A team that wants continuous matching of stored SBOMs can add Dependency-Track as described. Page [11](11-options.md) lists the choices.

Two later features cover the same questions. Phase 3 adds a per-system SBOM index, so "do we run package X, version Y, anywhere?" takes minutes. It also adds a three-way drift report that compares what is approved, what was delivered and what is installed.

## The recall policy

An approver reviews an already approved item when any of these happens:

- A new KEV listing affects it.
- A new Critical finding affects it.
- A vendor withdraws a release or patch. Examples are a pulled Windows update or a deferred network image.
- A signing key in its chain is compromised.
- A re-scan with new signatures finds malware.

### The recall procedure

1. The approver records the decision, with the item's digest and the reason.
2. The bundle key signs the recall list. It names file hashes only, so it works without revocation lists, which are unreliable across an air gap.
3. New use is blocked. The bundle build refuses any hash on the list, and a policy in a cluster's image admission can be updated.
4. The lock files and bundle manifests show which targets hold the item.
5. If the item is already in a target, the recall list goes in the next bundle, or in an emergency bundle on the same path. The import station blocks or removes the listed files from the target's local services. The target owner decides what else to do there.
6. The team fixes it by superseding the item, with a newer version through intake. Or the approver accepts the risk, with an expiry date.

## Retention

| Item | Kept for | Why |
|---|---|---|
| Approved artifacts | 1 year after last use in any active bundle | The clock starts at last use, not at intake. Otherwise cleanup could delete content a deployed target still needs. |
| Evidence for approved artifacts | As long as the artifact is deployed anywhere, plus 1 year | Authorization evidence must outlive the deployment. Confirm the period against your audit-record rule and records schedule. |
| Drops rejected at intake | A review window, then deleted. The window is a setting, 7 days in the lab. | Someone can inspect the bytes first. The content is not worth keeping after that. |
| Items rejected or blocked in vetting, or refused by an approver | A review window, then deleted from quarantine. The window is a setting, 30 days by default. | A late mismatch may mean tampering, so someone can inspect the bytes first. Without the delete, quarantine grows with no limit. |
| Records for rejected artifacts | Kept in git, with no end date | The record is stored apart from the bytes. The drop's ledger record notes when its bytes were removed. A removal record names each hash purged after vetting. |
| Pipeline logs, approvals and audit events | Per your audit-record rule | Export them from GitLab and the stores. |

Nexus Pro cleanup policies enforce artifact retention. Nothing cleans up the evidence archive except one dedicated job, and that job logs what it does.

## What the lab built

**Built.** The inputs to monitoring exist. Each scan records its database age, and an old database sends items to a person. The vetting job also runs hourly as a backstop, and a person can re-vet a drop by hand. SBOMs and full scan reports stay as job artifacts for 30 days. The vetting records and secret scans stay in git. A reviewer page and an issue for each rejected item stand in for DefectDojo. See [the vetting re-check](../03-as-built/04-vetting-recheck.md).

**Changed while building.** The lab runs no Dependency-Track and no scheduled re-scan of stored SBOMs. The scanner database arrives as a nightly feed drop, not weekly. Its CI artifacts last 30 or 60 days, and a customer's audit period would replace that. See [lab versus production](../03-as-built/11-lab-vs-production.md).

**Planned for Phase 2 or 3.** Trivy vulnerability scans come in Phase 2. Drift reports, the SBOM index and signed recall lists come in Phase 3.

**Not planned.** No phase names the monthly advisory job, host scans with Tenable and SCC, or scans of reference builds. None is built.
