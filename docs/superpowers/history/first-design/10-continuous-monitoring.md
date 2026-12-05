> **Moved.** The current page is [Continuous monitoring](../../../02-design/09-monitoring.md).

# 10 — Continuous Monitoring

> **Status (December 2026):** Planned for Phase 2 or 3, with recalls as a signed list of withdrawn hashes, not Dependency-Track. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#10-continuous-monitoring).

Approval is a snapshot. A clean image today will have new CVEs next month.

## 10.1 Loop

```mermaid
flowchart LR
    SB["SBOMs of every trusted item<br/>+ every CS release"] --> DT["Dependency-Track<br/>Trivy analyzer"]
    FEED["Weekly scanner DB update"] --> DT
    FEED --> RS["Scheduled re-scan<br/>Grype + Trivy on trusted repos"]
    DT --> NEW{"New finding<br/>matches recall policy?"}
    RS --> NEW
    NEW -- "no" --> DD["DefectDojo<br/>documented"]
    NEW -- "yes" --> SecurityOfficer{{"SecurityOfficer review"}}
    SecurityOfficer -- "accept" --> DD
    SecurityOfficer -- "recall" --> RC["Recall procedure"]
    RC --> SB
```

## 10.2 Dependency-Track

- **What it does:** stores SBOMs for every project (artifact, baseline, release) and re-evaluates them continuously against vulnerability data. It answers "CVE-X dropped today; which of our approved artifacts and which baselines contain the affected component?" in seconds.
- **Model:** one DT project per trusted artifact digest, plus one per CS release (aggregate SBOM). Tag projects with baseline and environment.
- **High side:** configure DT to use **Trivy as its analyzer**, fed by the weekly Trivy DB. No separate NVD mirror needed.
- **Integrations:** DT → DefectDojo (findings), DT notifications → GitLab issues / email.
- **Weak spots:** SBOM-based matching only covers what the SBOM can see. Windows patches and network firmware aren't covered by DT. They're covered by the advisory re-assessment in 10.3.

## 10.3 Scheduled re-scans

| What | Cadence | Tool |
|------|---------|------|
| Trusted images / charts / FOSS | Weekly, after DB update | Grype + Trivy against stored SBOMs (fast) and images (thorough, monthly) |
| Network / VMware / Windows advisories | Monthly (low side via API; high side via advisory snapshot) | Advisory assessment job |
| Deployed hosts | Per existing Tenable schedule | Tenable (authoritative for deployed) |
| Reference builds | Each release | Tenable + SCC + OpenSCAP + Grype/Trivy |

## 10.4 Recall policy

Triggers for SecurityOfficer review of an **already approved** item:

- A new **KEV** listing affecting it
- A new **Critical** affecting it
- A vendor withdrawing a release or patch (e.g., Microsoft pulls a KB, Cisco defers an image)
- A compromised signing key in its chain
- A malware detection on re-scan with new signatures

**Recall procedure:**

1. Tag the item `recalled` in trusted (Nexus tag; Satellite: mark the CV version as not for promotion).
2. Sign a **recall attestation** (approve key) referencing the digest and reason.
3. Block new use: release pipelines refuse recalled digests, and OCP admission policy can be updated.
4. Identify deployed instances (CS release records → environments).
5. If it's already high side: the recall attestation goes on the next transfer (or an emergency transfer). AuthorizingBody-2 decides on high-side action.
6. Remediate by superseding (a newer version through intake) or by accepting the risk, with expiry.

## 10.5 Retention

| Item | Retention | Notes |
|------|-----------|-------|
| Approved artifacts | 1 year after last use in any active release | Your 1 year, measured from last *use*, not from intake. Otherwise you'd delete content a deployed release still references. |
| Evidence for approved artifacts | **As long as the artifact is deployed anywhere, + 1 year** | Push back: the authorization evidence must outlive the deployment. Confirm against AU-11 and your records schedule. |
| Rejected artifacts | Deleted after the decision (e.g., 30 days for appeal) | |
| Evidence for rejected artifacts | 1 year (per your answer) | Stored outside the subject's referrer tree (the subject gets deleted). Keep it in DefectDojo + an evidence archive repo. |
| Pipeline logs, approvals, audit events | Per AU-11 | GitLab audit events export |

Nexus Pro cleanup policies implement artifact retention. Evidence retention is enforced by never cleaning up the `evidence-archive` repos except via a dedicated, logged job.
