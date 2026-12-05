> **Moved.** The current page is [Transfer and import](../../../02-design/06-transfer-and-import.md).

# 07 — High-Side Operations

> **Status (December 2026):** Changed while building, with no hub, and one import station and store per target. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#07-operations-inside-the-targets).

## 7.1 Option A (recommended): hub and spoke

One AuthorizingBody-2 hub enclave does the re-vetting **once**. The 12 environments receive spoke media cut from the hub and verify the hub's signatures.

```mermaid
flowchart LR
    MED[["Low-side media"]] --> RX["H1 Receipt"]
    subgraph HUB["AuthorizingBody-2 Hub enclave"]
        RX --> HQ[("H2 Quarantine<br/>Nexus + Satellite")]
        HQ --> HV["Re-vetting<br/>verify AuthorizingBody-1 evidence,<br/>re-scan with high-side DBs, AV"]
        HV --> HP["AuthorizingBody-2 policy"]
        HP --> G2{{"SecurityOfficer-2"}}
        G2 --> HT[("H3 Trusted<br/>Nexus + Satellite + DT + DefectDojo")]
        HT --> SM["Spoke media build<br/>per environment / baseline"]
    end
    SM ==> E1["Env 1 - B1"]
    SM ==> E2["Env 2 - B1"]
    SM ==> E3["Env 3 - B2"]
    SM ==> EN["... Env 12 - B5"]
```

**Why:** All 12 environments are under one AuthorizingBody. Producing AuthorizingBody-2 evidence once and reusing it across environments is reciprocity *within* AuthorizingBody-2. It cuts the re-vetting effort by roughly 12×, and the low side cuts **one** media set per month instead of up to 12.

**What a spoke does on receipt:** verify the hub's transfer signature and root digest, verify AuthorizingBody-2 approval attestations on each item, load into local Nexus/Satellite, and deploy. Spokes don't re-scan by default. AuthorizingBody-2 can require a lightweight AV scan at spoke receipt if their procedures demand it.

## 7.2 Option B: direct to each environment

If no hub enclave is possible, each environment runs H1–H3 itself: receipt, quarantine, re-vet, SecurityOfficer-2 gate, trusted. The architecture is identical; it's just deployed 12 times.

| | Option A — hub | Option B — direct |
|---|---|---|
| Re-vetting effort | 1× per transfer | 12× per transfer |
| Low-side media sets | 1 per month | Up to 12 per month (or 5, per baseline) |
| High-side tooling footprint | Full stack at hub; light stack per spoke | Full stack × 12 |
| SecurityOfficer-2 workload | One review per transfer | 12 reviews (identical content) |
| Requirement | A hub enclave under AuthorizingBody-2 | None |

## 7.3 Re-vetting at the hub (H2)

| Step | What | Evidence produced (AuthorizingBody-2 keys) |
|------|------|-------------------------------|
| 1 | Receipt verification (see [06](06-transfer-to-high-side.md#64-media-receipt-h1)) | Receipt attestation |
| 2 | **Verify AuthorizingBody-1 evidence**: every item has a valid AuthorizingBody-1 promotion attestation and a policy decision; signatures check against pinned AuthorizingBody-1 keys | Upstream-verification attestation |
| 3 | Re-verify vendor signatures + hashes (cheap; independent of AuthorizingBody-1) | Integrity/authenticity attestation |
| 4 | Malware scan with **high-side** signatures | Malware attestation |
| 5 | Re-scan with **high-side** Grype/Trivy DBs (from the latest weekly feed run); re-run advisory assessments from the transferred advisory snapshot | Vuln attestation (records DB versions) |
| 6 | AuthorizingBody-2 policy evaluation | Policy decision attestation |
| 7 | SecurityOfficer-2 review where flagged; release sign-off | Approval attestation |
| 8 | Promote to H3 trusted | Promotion attestation (AuthorizingBody-2) |

AuthorizingBody-1's evidence stays attached and visible. AuthorizingBody-2 can **choose** to accept AuthorizingBody-1 risk acceptances and VEX via its policy file (`honor_vex_from`), or require its own.

**Advisory data for network/VMware/Windows on the high side:** vendor advisory APIs aren't reachable from the high side. Each monthly transfer includes an **advisory snapshot** (Cisco PSIRT JSON, PAN CSAF, Juniper JSA, VMSA, MSRC CVRF for the relevant products) as a signed feed artifact. The high side re-evaluates against it.

## 7.4 Deploy-time enforcement in mission environments

Vetting is only worth something if unvetted content can't run.

| Platform | Enforcement |
|----------|------------|
| OpenShift | `ClusterImagePolicy` / `ImagePolicy` (sigstore verification): only images with a valid **AuthorizingBody-2 promotion signature** run. Mirror config (`ImageDigestMirrorSet`) points only at the local trusted registry. |
| RHEL | `gpgcheck=1` against Red Hat + internal keys only; repos point only at the local Satellite |
| Windows | Ansible deploys only from the local trusted repo. AppLocker/WDAC can enforce publisher rules for internal tooling. |
| Network devices | Device-side image signature verification (Cisco, Juniper, PAN). Ansible deploys only images from the trusted repo with a hash check before upload. |
| ESXi | Acceptance level ≥ VMwareAccepted / PartnerSupported; no community VIBs |

## 7.5 High-side GitLab

Releases, IaC, and configs arrive as **git bundles** and are imported into the high-side GitLab. Commits and tags are signed (GPG or SSH signing) and verified on import. High-side-only data (highersensitivity variables, environment inventories) lives only in high-side repos and is merged with release content there. See [08](08-cs-release-engineering.md#85-highersensitivity-overlays).
