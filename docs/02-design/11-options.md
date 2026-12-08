# 11. Options: good, better, best

This page lists the tool choices behind the design and which one the design recommends. It is for a team that must buy, build or swap a part. Each table ranks the options. **Good** works now with little spending. **Better** adds capability. **Best** is where a team can grow. **Recommended** marks the option the design recommends now. It is not always Better, because later decisions changed some of the first design's picks.

The design does not need every tool below. Page [03](03-content-pipelines.md) says how each kind of content moves. This page says which product does each job.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** Context. [OS-F2](../07-roadmap/02-phase-1-one-shot.md#os-f2-fetch-it-automatically) to [OS-F6](../07-roadmap/02-phase-1-one-shot.md#os-f6-pack-a-bundle-per-target) use these choices, but no story builds this page.

## The choices at a glance

```mermaid
flowchart LR
  subgraph IN["Content"]
    RPMS["RPM content"]
    IMGS["Images, charts<br/>and files"]
    OCP["OpenShift content"]
  end
  subgraph CHK["Checks"]
    MAL["Malware scan"]
    FIND["Findings"]
    WATCH["Continuous watch"]
  end
  subgraph XF["Moving and signing"]
    KEYS["Signing keys"]
    MEDIA["Transfer media"]
  end
  RPMS --> RAW["Pinned raw file tree<br/>built"]
  IMGS --> NXS["Nexus<br/>built"]
  OCP --> REG["One Nexus registry<br/>built"]
  MAL --> CLAM["ClamAV<br/>built"]
  MAL -.-> MULTI{{"Two or more engines<br/>not built"}}
  FIND --> REV["Reviewer page and issues<br/>built"]
  FIND -.-> DD{{"DefectDojo<br/>optional"}}
  WATCH --> RESCAN["Scheduled re-scan<br/>Phase 3 adds an SBOM index"]
  WATCH -.-> DT{{"Dependency-Track<br/>optional"}}
  KEYS --> HSM{{"Hardware module<br/>Phase 2"}}
  MEDIA --> DRV["Hardware-encrypted drives<br/>lab uses a plain disk"]
  classDef built fill:#e6f4ea,stroke:#1e8e3e
  classDef planned fill:#fef7e0,stroke:#b06000,stroke-dasharray: 5 5
  class RAW,NXS,REG,CLAM,REV,RESCAN built
  class MULTI,DD,DT,HSM,DRV planned
```

*Solid green boxes are what the lab runs. Dashed yellow boxes are options or later work.*

## RPM content

| | Option | Pros | Cons |
|---|---|---|---|
| Good | `dnf reposync` into Nexus Yum hosted repositories with dated paths such as `rhel9-baseos-2026.11` | Uses Nexus only | Snapshots by habit, not by the tool. Metadata is handled by hand. No errata awareness. No provisioning. |
| Better | [Pulp](../06-reference/glossary.md#pulp), standalone `pulp_rpm` | Real versioned repositories, publications and import and export for disconnected sites. Free. | You support it yourself. It is another tool to run. It has no Red Hat entitlement link. |
| Best | [Satellite](../06-reference/glossary.md#satellite): connected on the low side, disconnected with Inter-Satellite Sync on the high side. The design does not use it. | Red Hat supports it for this job. Content view versions give dated baselines. It has errata, incremental export and import, and provisioning. | Subscription cost on the high side. A heavier footprint. |
| Design's choice, **Recommended** | A pinned RPM tree kept as raw files, moved by the same acquire, vet and bundle path as other content | The vendor's errata survive. No extra tool to run. | A pinned subset can miss a dependency that a whole snapshot has. |

Pulp is an open-source content platform and the content engine inside Satellite. Standalone, it manages RPM, container, Ansible, Python and file repositories with versioned snapshots. Pick it if you want Satellite's snapshot model without Satellite's cost, and you can support it.

The first design starred Satellite for a team that already owns it and needs bare-metal provisioning. A later decision (P.15 in the [phased plan](../superpowers/plan/phased-plan.md)) removed Satellite from the solution. It stays in the table only as a comparison.

The design uses none of these three. Nexus would rebuild the yum metadata and lose the vendor's errata.

## Nexus separation

| | Option | Notes |
|---|---|---|
| Good, **Recommended** | One Nexus Pro instance with separate blob stores, repositories, roles and content selectors. Quarantine repositories are never in a group repository. | Meets "logical separation". One admin or one compromise spans both. |
| Better | Two Nexus Pro instances, one for quarantine and one for trusted, in separate OpenShift namespaces. They have network policies and separate admin roles. Promotion uses `oras copy -r` or Nexus replication. | A clean blast-radius split with one boundary. |
| Best | Better, plus separate infrastructure for the ingest and quarantine side, such as dedicated nodes or a cluster. | For when the ingest side should count as higher risk. |

The first design starred Better. Joe chose Good on 2026-12-06: one Nexus in the vetting enclave, split by roles and repositories. Each target has its own Nexus. Page [05](05-approval-and-findings.md) says who may promote.

## Nexus add-ons

| Product | What it does | Fit here |
|---|---|---|
| Nexus Repository Pro | High availability, staging, cleanup policies, role-based access and support | Buy. It is core. **Recommended** The vendor's written confirmation for air-gapped use is still open. |
| Sonatype Repository Firewall | Blocks or quarantines risky components at proxy time, using Sonatype's intelligence feed | Strong for language ecosystems such as PyPI, npm, Maven and NuGet. Weak for core content like RPMs, Windows, firmware and vendor images. Evaluate it if language tooling dependencies are many. Otherwise defer. |
| Sonatype Lifecycle | SBOM, licence and vulnerability policy across apps | Overlaps Dependency-Track, DefectDojo and the policy engine. It needs Sonatype's data service, which is awkward on the high side. Defer. |

## OCI registry for OpenShift

| | Option | Notes |
|---|---|---|
| Good or Better, **Recommended** | Nexus Pro docker hosted | One registry for everything. It supports referrers. |
| Best | Red Hat Quay for OpenShift content, Nexus for the rest | Red Hat native, with Clair scanning and strong mirroring. Check whether your OpenShift subscriptions include Quay. |
| Bootstrap | `mirror-registry`, a small Quay that ships with OpenShift | Day 0 only, to install a cluster before Nexus exists. |

## Malware scanning

| | Option | Notes |
|---|---|---|
| Good | ClamAV plus Microsoft Defender, on a Windows scan runner or Defender for Linux | Two engines at low cost. |
| Better, **Recommended** | Good, plus [YARA](../06-reference/glossary.md#acronyms) with curated rules from published advisories and your own team | Catches targeted malware that signature scanners miss. |
| Best | OPSWAT MetaDefender Core, with more than ten engines and offline update packages. Add MetaDefender Kiosk where media arrives on the high side. | Common in media workflows. Adds hash reputation and file-type checks. |

The design asks for two or more engines at ingest. The lab runs one, [ClamAV](../06-reference/glossary.md#clamav). The star on Better is the first design's. No later decision changed it.

## Findings management

| | Option | Notes |
|---|---|---|
| Good | GitLab Ultimate vulnerability report | Often already owned. Needs format conversion for Grype and Tenable. The risk-acceptance flow is thin. |
| Better | [DefectDojo](../06-reference/glossary.md#defectdojo) (open source) with a GitLab gate | Dedupes many scanners. Risk acceptance with an expiry. Fix-time targets. An API. |
| Best | DefectDojo Pro, or Anchore Enterprise as one platform for SBOMs, policy and vulnerabilities | Anchore is the commercial parent of Grype and Syft. It has an air-gapped feed service. It would replace parts of Dependency-Track, DefectDojo and the policy engine. Worth a demo. |
| Design's choice, **Recommended** | A reviewer page and an issue for each finding, with the records in git | Needs no extra service. The vetting job writes both. | No dedupe across scanners. |

The first design starred DefectDojo. The lab uses the reviewer page and an issue per rejected item instead. The choice is open. A small trade study will compare the two (Joe, 2026-12-06).

## SBOM continuous monitoring

| | Option |
|---|---|
| Good or Better | [Dependency-Track](../06-reference/glossary.md#dependency-track) (open source) with the Trivy analyzer |
| Best | Anchore Enterprise, as above |
| Design's choice, **Recommended** | A scheduled Grype re-scan of the stored SBOMs, with no extra tool |

The first design starred Dependency-Track. The design as it stands does not depend on it. Page [09](09-monitoring.md) describes the re-scan.

## Key management

Page [08](08-signing-and-keys.md) sets the plan. The first design phased it as a secrets engine, then an internal PKI, then a hardware module. The design as it stands puts the hardware module in Phase 2. Keys are reissued under an enterprise PKI when a team has one. The module must support ML-DSA, ideally in a FIPS-validated version, because Phase 2 signs with ML-DSA-87 too. Spike P2-F0-S3 checks which modules do. See page [15](15-pqc-readiness-example.md).

## Transfer

| | Option |
|---|---|
| Good, now, **Recommended** | FIPS 140 hardware-encrypted drives, a signed manifest and the root digest on a form |
| Better | The same, plus a media kiosk at receipt |
| Best | A cross-domain solution when one is available. It uses the same bundle format with a different transport. |

## Network automation

Page [12](12-network-automation.md) covers it.

## Recommended purchases and stand-ups

| Item | Type | Priority |
|---|---|---|
| Nexus Repository Pro: one instance for each enclave. The vendor's confirmation for air-gapped use is still open. | Purchase | Now |
| A secrets engine such as [Vault](../06-reference/glossary.md#vault), or its fork OpenBao | Open source or enterprise | Now |
| DefectDojo and Dependency-Track | Open source | Now, as options |
| Integration lab hardware that simulates the air gap | Purchase | Now. It drives the rehearsal. |
| OPSWAT MetaDefender | Purchase | Next |
| Hardware modules and a PKI | Purchase | Medium term |
| Anchore Enterprise | Evaluate | Optional |
| Nexus Repository Firewall | Evaluate | Optional |

## What the lab built

**Built.** The cheaper choices. [Nexus](../06-reference/glossary.md#nexus-repository) holds images and files, and one registry serves OpenShift content. ClamAV is the only malware engine. See [lab versus production](../03-as-built/11-lab-vs-production.md).

**Changed while building.** RPM content uses none of the three options. A pinned RPM tree is kept as raw files. Nexus would rebuild the yum metadata and lose the vendor's errata. The lab runs Nexus Community Edition 3.98.3, not Pro. Its telemetry proxy is a home-lab-only exception, tracked in [issue 33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33). A reviewer page and issues stand in for DefectDojo.

**Planned for Phase 2 or 3.** A hardware module for the signing keys arrives in Phase 2. Keys are reissued under an enterprise PKI when a team has one.

**Not planned.** Satellite, Quay, a multi-engine scanner and a media kiosk are not built, and no phase names them.
