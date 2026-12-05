> **Moved.** The current page is [Architecture](../../../02-design/02-architecture.md).

# 02 — Architecture Overview

> **Status (December 2026):** Changed while building, with a network push into a write-only intake, not media. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#02-architecture-overview).

## 2.1 Context view

```mermaid
flowchart LR
    subgraph INET["Internet - allowlisted egress only"]
        U1["Red Hat CDN and registries"]
        U2["Microsoft Update Catalog / VLSC"]
        U3["Vendor portals<br/>Cisco, Juniper, Palo Alto, Broadcom"]
        U4["FOSS upstreams<br/>Iron Bank, public registries, GitHub"]
    end

    subgraph LOW["LOW SIDE - lowersensitivity - AuthorizingBody-1"]
        L1["Z1 Ingest"]
        L2["Z2 Quarantine and Vetting"]
        G1{{"SecurityOfficer-1 gate"}}
        L3["Z3 Trusted<br/>repos + connected consumers + integration lab"]
        L4["Z4 Transfer prep - CM"]
    end

    subgraph HIGH["HIGH SIDE - AuthorizingBody-2"]
        H1["H1 Media receipt"]
        H2["H2 Hub quarantine and re-vetting"]
        G2{{"SecurityOfficer-2 gate"}}
        H3["H3 Hub trusted"]
        H4["H4 Mission environments<br/>12 envs / 5 baselines"]
    end

    KEYS[["Trust anchors<br/>public keys + fingerprints<br/>separate channel"]]

    INET --> L1 --> L2 --> G1 --> L3 --> L4
    L4 == "FIPS 140 media<br/>one-way" ==> H1
    KEYS -. "out of band" .-> H1
    H1 --> H2 --> G2 --> H3
    H3 == "media per environment" ==> H4
```

## 2.2 Zones

### Low side (AuthorizingBody-1)

| Zone | Purpose | Key components | Who has access |
|------|---------|----------------|----------------|
| **Z1 Ingest** | The only place with internet egress. It fetches exactly what an approved intake MR lists, nothing else. | Egress proxy with allowlist (per-vendor domains), GitLab ingest runners (fetch jobs), ingest workstation for manual vendor-portal downloads, Satellite sync from Red Hat CDN, oc-mirror (mirror-to-disk) | Ingest admins |
| **Z2 Quarantine & Vetting** | Holds unvetted content. Nothing here is consumable by any system. Runs all checks and produces evidence. | Nexus Pro **quarantine** repos, Satellite **Library** lifecycle environment, vetting runners (Syft, Grype, Trivy, cdxgen, ClamAV, second AV, cosign, ORAS, osslsigncode, OpenSCAP), policy engine, DefectDojo | Pipeline service accounts; SecurityOfficers read-only; admins read-only |
| **Z3 Trusted** | Approved content plus evidence. The source for connected consumers, the integration lab, and media builds. | Nexus Pro **trusted** repos, Satellite **Trusted** lifecycle environment / published content view versions, Dependency-Track, integration lab (reference builds, air-gap rehearsal), connected consumers | Consumers read-only; promotion only by pipeline after the gate |
| **Z4 Transfer prep** | CM assembles and writes transfer media from trusted content **only**. | Media build station (dedicated, no general use), transfer manifest signer, media inventory log | CM only |

**As built in the lab ([lab/](../../../../lab/README.md)).** Z1 has one ingest host, `acquire01`: a RHEL 10 image-mode (bootc) VM, PXE-installed from the internal registry, with podman for the vendor tools. It has two networks: a management leg on the provisioning network, and an uplink for egress. The lab gives it direct NAT egress for now; the allowlisting egress proxy comes in a later step. The newer Cross-Enclave architecture document calls this stage **Acquire**.

**Separation of Z2 and Z3.** These share one system and boundary (AuthorizingBody-1). The recommended separation is two Nexus Pro instances, one quarantine and one trusted, on separate OCP namespaces with NetworkPolicies, separate blob stores, and separate admin roles. Promotion is a pipeline job with credentials scoped to "read quarantine, write trusted." A single Nexus instance with repo-level RBAC is the "good" option. See [12](12-options-good-better-best.md#nexus-separation).

### High side (AuthorizingBody-2)

| Zone | Purpose | Key components |
|------|---------|----------------|
| **H1 Media receipt** | DTA intake of media. Media scan, signature and manifest verification against **pre-provisioned** trust anchors. | Standalone receipt station (or kiosk), multi-engine AV, verification tooling (cosign, oras, sha384sum), trust store |
| **H2 Hub quarantine & re-vetting** | AuthorizingBody-2's own vetting using high-side scanner DBs. | Nexus Pro (quarantine), Satellite (import), vetting runners, policy engine (AuthorizingBody-2 policy file), DefectDojo (high), GitLab (high) |
| **H3 Hub trusted** | AuthorizingBody-2-approved content plus both sides' evidence. Source for spoke media and for CS release assembly. | Nexus Pro (trusted), Satellite (trusted CV versions), Dependency-Track (high) |
| **H4 Mission environments** | 12 air-gapped environments. Each verifies the hub's signatures and loads into local services, then deploys. | Per-environment Nexus + Satellite (or equivalent), OCP, vSphere, Windows, network gear, deploy-time signature enforcement |

## 2.3 Low-side component view

```mermaid
flowchart TB
    subgraph Z1["Z1 Ingest"]
        EGR["Egress proxy<br/>domain allowlist"]
        RUN1["GitLab ingest runners<br/>skopeo, helm, curl, oc-mirror"]
        WS["Ingest workstation<br/>manual vendor downloads"]
        SATS["Satellite<br/>CDN sync"]
    end

    subgraph GL["GitLab Ultimate"]
        INTAKE["intake repo<br/>intake.yaml via MR"]
        POLREPO["policy repo<br/>owned by security"]
        REL["release repos<br/>per baseline"]
        IAC["IaC repos<br/>Ansible roles, scripts, configs"]
    end

    subgraph Z2["Z2 Quarantine and Vetting"]
        NXQ[("Nexus Pro - quarantine<br/>docker, helm, raw, pypi")]
        SATLIB[("Satellite Library")]
        VET["Vetting runners<br/>verify, scan, SBOM, AV"]
        POL["Policy engine"]
        DD["DefectDojo"]
    end

    SecurityOfficer1{{"SecurityOfficer-1<br/>GitLab protected environment approval"}}

    subgraph Z3["Z3 Trusted"]
        NXT[("Nexus Pro - trusted<br/>content + evidence referrers")]
        SATT[("Satellite<br/>Trusted CV versions")]
        DTK["Dependency-Track"]
        LAB["Integration lab<br/>reference builds + air-gap rehearsal<br/>Tenable, SCC, OpenSCAP, Grype, Trivy"]
        CONS["Connected consumers"]
    end

    subgraph Z4["Z4 Transfer prep"]
        MB["Media build station - CM"]
    end

    INTAKE -- "merged MR triggers" --> RUN1
    RUN1 --> EGR
    WS -- "upload + vendor hash in MR" --> NXQ
    RUN1 --> NXQ
    SATS --> SATLIB
    NXQ --> VET
    SATLIB --> VET
    POLREPO --> POL
    VET -- "signed attestations" --> NXQ
    VET --> DD
    VET --> POL
    POL -- "pass" --> NXT
    POL -- "review required" --> SecurityOfficer1
    SecurityOfficer1 -- "approve" --> NXT
    SecurityOfficer1 -- "approve" --> SATT
    DD <--> SecurityOfficer1
    NXT --> DTK
    NXT --> LAB
    SATT --> LAB
    NXT --> CONS
    REL --> MB
    IAC --> MB
    NXT --> MB
    SATT --> MB
    LAB -- "release evidence" --> MB
```

## 2.4 End-to-end flow for one item

```mermaid
sequenceDiagram
    autonumber
    actor Admin
    participant GL as GitLab (low)
    participant ING as Ingest runner (Z1)
    participant Q as Quarantine (Z2)
    participant VET as Vetting + Policy
    actor SecurityOfficer1 as SecurityOfficer-1
    participant T as Trusted (Z3)
    actor CM
    participant MED as FIPS media
    participant RX as Receipt (H1)
    participant HQ as Hub quarantine (H2)
    actor SecurityOfficer2 as SecurityOfficer-2
    participant HT as Hub trusted (H3)
    participant ENV as Mission env (H4)

    Admin->>GL: MR adds item to intake.yaml (digest/version + vendor hash + source URL)
    GL->>GL: second admin approves MR (two-person)
    GL->>ING: pipeline fetches exactly what's listed
    ING->>Q: push to quarantine
    Q->>VET: verify vendor hash + signature, AV, SBOM, Grype + Trivy, config scans
    VET->>Q: attach signed evidence (referrers)
    VET->>VET: evaluate policy
    alt policy = review required
        VET->>SecurityOfficer1: findings in DefectDojo + GitLab approval request
        SecurityOfficer1->>VET: approve with risk acceptance (time-boxed) or reject
    end
    VET->>T: promote by digest + sign "approved-AuthorizingBody1" attestation
    Note over T: Dependency-Track watches SBOM for new CVEs
    CM->>T: build monthly transfer from trusted only
    CM->>MED: write bundle, sign manifest, set read-only, log serial + manifest digest
    MED->>RX: DTA receipt, media scan
    RX->>RX: verify manifest sig with pre-provisioned AuthorizingBody-1 key, check digest on transfer form
    RX->>HQ: load into hub quarantine
    HQ->>HQ: verify AuthorizingBody-1 evidence, re-scan with high-side DBs, AV
    HQ->>SecurityOfficer2: policy result + flagged findings
    SecurityOfficer2->>HT: approve, sign "approved-AuthorizingBody2"
    HT->>ENV: CS release media per environment (quarterly)
    ENV->>ENV: verify AuthorizingBody-2 signatures, load, deploy (admission control enforces signatures)
```

## 2.5 Artifact lifecycle states

Every item carries a state, recorded as an annotation plus a signed attestation, so anyone can tell where it is and why.

```mermaid
stateDiagram-v2
    [*] --> Requested: intake MR merged
    Requested --> Fetched: ingest job
    Fetched --> Quarantined: pushed to Z2
    Quarantined --> Rejected: hard fail or SecurityOfficer reject
    Quarantined --> InReview: policy flags
    Quarantined --> ApprovedLow: policy pass
    InReview --> ApprovedLow: SecurityOfficer-1 approve
    InReview --> Rejected: SecurityOfficer-1 reject
    ApprovedLow --> Transferred: on media
    Transferred --> HighQuarantined: receipt verified
    HighQuarantined --> HighInReview: AuthorizingBody-2 policy flags
    HighQuarantined --> ApprovedHigh: AuthorizingBody-2 policy pass
    HighInReview --> ApprovedHigh: SecurityOfficer-2 approve
    HighInReview --> RejectedHigh: SecurityOfficer-2 reject
    ApprovedHigh --> Released: pinned in a CS release
    Released --> Deployed
    ApprovedLow --> Recalled: new KEV/critical or vendor pull
    ApprovedHigh --> Recalled
    Deployed --> Recalled
    Recalled --> [*]
    Rejected --> [*]: artifact deleted, evidence kept
    RejectedHigh --> [*]
```

## 2.6 Component inventory

| Component | Role | Side | License | Notes |
|-----------|------|------|---------|-------|
| GitLab Ultimate | Intake MRs, pipelines, approval gates, policy enforcement, release repos, audit | Both | Have | Protected environments + deployment approvals = SecurityOfficer gate. Pipeline execution policies force mandatory scan jobs. |
| Nexus Repository Pro | OCI registry (images, OCI-wrapped files, evidence referrers), Helm, raw, PyPI | Both | Buy | Staging tag + move supports Docker, Helm, Raw, Yum, PyPI. Supports OCI 1.1 referrers. |
| Red Hat Satellite | RHEL repos, content view versions as dated baselines, Inter-Satellite Sync export/import, provisioning | Both | Have (low); need (high) | See [12](12-options-good-better-best.md#rpm-content) for Pulp alternative |
| oc-mirror v2 | OCP release + operator + additional image mirroring to disk | Both | Included w/ OCP | ImageSetConfiguration lives in GitLab |
| Syft | SBOMs for images, filesystems, archives | Both | OSS | CycloneDX JSON primary |
| cdxgen | SBOMs for source trees; OS inventory (OBOM) of Windows reference builds via osquery | Both | OSS | |
| Grype | Vulnerability scan (images, SBOMs, filesystems) | Both | OSS | Reports KEV and EPSS |
| Trivy | Vulnerability, misconfiguration, secret, and license scans | Both | OSS | Second opinion to Grype; IaC/Helm scanning |
| ClamAV | Malware scan engine #1 | Both | OSS | |
| Microsoft Defender (or OPSWAT MetaDefender) | Malware scan engine #2+ | Both | Have / Buy | See [12](12-options-good-better-best.md#malware-scanning) |
| cosign | Sign/verify images, blobs, attestations | Both | OSS | Key-based, no public transparency log |
| ORAS | Push/pull/copy OCI artifacts and their referrers | Both | OSS | Moves evidence with content |
| osslsigncode / sigcheck | Authenticode verification of Windows binaries | Both | OSS / free | |
| OpenSCAP / SCC | STIG/compliance scans of reference builds | Both | OSS / CustomerOrg | |
| Tenable (Tenable) | Credentialed scans of reference builds (pre-deploy) and deployed hosts | Both | CustomerOrg | |
| DefectDojo | Findings aggregation, dedupe, SecurityOfficer risk acceptance with expiry | Both | OSS (Pro option) | See [05](05-approval-policy-and-findings.md#53-defectdojo) |
| Dependency-Track | Continuous SBOM monitoring | Both | OSS | Uses Trivy as analyzer on the high side |
| OPA / Conftest (or a small policy script) | Policy evaluation | Both | OSS | Policy lives in the security-owned repo |
| Vault or OpenBAuthorizingBody (Transit) | Interim software key management, later HSM-backed | Both | OSS / Enterprise | See [09](09-signing-and-key-management.md) |
