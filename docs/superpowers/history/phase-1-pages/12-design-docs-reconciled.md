> **Moved.** The current page is [Lab versus production](../../../03-as-built/11-lab-vs-production.md).

# Design docs 01-17, reconciled

The repository holds 17 design docs from the first design, in the repository root. This page says, for each one, what the proof of concept (PoC) built, what it changed and what waits for later.

The current design is [cross-enclave-architecture.md](../first-design/cross-enclave-architecture.md). It replaced parts of docs 01-17 before and during the build. The docs themselves keep their original text. Each one has a short status note at the top that links to its section here.

## What the four statuses mean

- **Built in Phase 1:** the PoC built what the doc describes, maybe in a smaller form.
- **Changed while building:** the PoC built it differently. The change is recorded in [cross-enclave-architecture.md](../first-design/cross-enclave-architecture.md), in its change log or in the section named in the bullet.
- **Planned for Phase 2 or 3:** not built yet, and in the [phased plan](../first-design/cross-enclave-architecture.md#phased-roadmap). Phase 2 adds signing and imports that fail closed. Phase 3 adds automated policy and change-only bundles. The [overview](../../../03-as-built/README.md#three-phases) has more.
- **Not planned:** outside what the PoC will build.

A doc can mix statuses. The table gives its main one, and its section lists the rest. Each section ends with what is left for later.

## The 17 docs by main status

```mermaid
flowchart LR
  subgraph B["Built in Phase 1"]
    D15["15 Glossary"]
  end
  subgraph C["Changed while building"]
    D01["01 Context, scope and assumptions"]
    D02["02 Architecture overview"]
    D03["03 Content pipelines"]
    D04["04 Vetting and evidence"]
    D05["05 Approval policy and findings"]
    D06["06 Transfer to the targets"]
    D07["07 Operations inside the targets"]
    D08["08 Release engineering for target systems"]
    D12["12 Options: good, better, best"]
    D14["14 Risks and open questions"]
    D16["16 Implementation roadmap"]
    D17["17 Level 0 and Level 1 features"]
  end
  subgraph P["Planned for Phase 2 or 3"]
    D09["09 Signing and key management"]
    D10["10 Continuous monitoring"]
  end
  subgraph N["Not planned"]
    D11["11 Security control mapping"]
    D13["13 Network automation"]
  end
  classDef built fill:#e6f4ea,stroke:#1e8e3e
  classDef changed fill:#e3eefb,stroke:#1a73e8
  classDef planned fill:#fef7e0,stroke:#b06000
  classDef notplanned fill:#f1f3f4,stroke:#5f6368,stroke-dasharray: 5 5
  class D15 built
  class D01,D02,D03,D04,D05,D06,D07,D08,D12,D14,D16,D17 changed
  class D09,D10 planned
  class D11,D13 notplanned
```

*Most docs are "changed", because the later design reshaped the first one before the lab was built.*

| Doc | Plain name | Main status | Section |
|---|---|---|---|
| 01 | Context, scope and assumptions | Changed while building | [01](#01-context-scope-and-assumptions) |
| 02 | Architecture overview | Changed while building | [02](#02-architecture-overview) |
| 03 | Content pipelines | Changed while building | [03](#03-content-pipelines) |
| 04 | Vetting and evidence | Changed while building | [04](#04-vetting-and-evidence) |
| 05 | Approval policy and findings | Changed while building | [05](#05-approval-policy-and-findings) |
| 06 | Transfer to the targets | Changed while building | [06](#06-transfer-to-the-targets) |
| 07 | Operations inside the targets | Changed while building | [07](#07-operations-inside-the-targets) |
| 08 | Release engineering for target systems | Changed while building | [08](#08-release-engineering-for-target-systems) |
| 09 | Signing and key management | Planned for Phase 2 or 3 | [09](#09-signing-and-key-management) |
| 10 | Continuous monitoring | Planned for Phase 2 or 3 | [10](#10-continuous-monitoring) |
| 11 | Security control mapping | Not planned | [11](#11-security-control-mapping) |
| 12 | Options: good, better, best | Changed while building | [12](#12-options-good-better-best) |
| 13 | Network automation | Not planned | [13](#13-network-automation) |
| 14 | Risks and open questions | Changed while building | [14](#14-risks-and-open-questions) |
| 15 | Glossary | Built in Phase 1 | [15](#15-glossary) |
| 16 | Implementation roadmap | Changed while building | [16](#16-implementation-roadmap) |
| 17 | Level 0 and Level 1 features | Changed while building | [17](#17-level-0-and-level-1-features) |

## The sections

### 01 Context, scope and assumptions

Original: [the first design doc](../first-design/01-context-scope-assumptions.md). Main status: changed while building.

- **Built:** the goals that matter most. Content comes in by one controlled path, every item is vetted, and only approved content moves one way to each target. The [overview](../../../03-as-built/README.md#the-whole-path) shows the path.
- **Changed:** the setting. The first design had an internet-facing side, an isolated side with a hub, and 12 environments. The later design has a DMZ, one vetting enclave and a set of targets, as its [design principles](../first-design/cross-enclave-architecture.md#design-principles) say.
- **Changed:** the hub and a content service for each environment were assumptions. The PoC has no hub. Each target gets its own import station and store ([target A's store](../../../03-as-built/06-target-a-store.md)).
- **Later:** Windows, network devices and VMware content, and 12 targets. The PoC has one target, with a package-mode pilot and an image-mode pilot ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).

### 02 Architecture overview

Original: [the first design doc](../first-design/02-architecture-overview.md). Main status: changed while building.

- **Built:** the zones, in a smaller form. A DMZ fetches, an intake holds drops in quarantine, vetting checks them, and promotion fills the approved store ([the lab](../../../03-as-built/05-lab-and-operations.md)).
- **Changed:** the first crossing is a network push into a write-only intake, not media. One firewall-allowed flow carries it. The [change log](../first-design/cross-enclave-architecture.md) records this on 2026-11-21.
- **Changed:** the lifecycle states live in each file's vetting record, as a decision and an approval block. They are not signed attestations ([vetting](../../../03-as-built/04-vetting-recheck.md)).
- **Changed:** the component list. The PoC uses Nexus Community Edition and GitLab Community Edition. It uses no Satellite, DefectDojo or Dependency-Track ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).

### 03 Content pipelines

Original: [the first design doc](../first-design/03-content-pipelines.md). Main status: changed while building.

- **Built:** the intake list is the catalog. Each reviewed entry pins an exact version or digest, with the vendor's check. A floating source fails validation. The one exception is a raw URL that has a written reason ([control plane](../../../03-as-built/01-control-plane.md)).
- **Built:** images by digest with signature checks, RPMs by key fingerprint, OpenShift content by oc-mirror, raw files and scanner feeds ([DMZ acquire](../../../03-as-built/02-dmz-acquire.md)).
- **Changed:** RHEL content. The PoC pulls a pinned RPM subset, with no Satellite. A target serves RPM trees as raw files, so the vendor's errata survive ([platform handling](../first-design/cross-enclave-architecture.md#platform-specific-handling)).
- **Changed:** each kind of content makes its own sealed drop, and only changes cross. The [change log](../first-design/cross-enclave-architecture.md) records this on 2026-11-24. OpenShift is re-mirrored inside the vetting enclave, from the approved registry (2026-11-30).
- **Later:** own-built software joins in Phase 3, as internal builds. Windows and VMware are in scope in the later design, but not built ([purpose and scope](../first-design/cross-enclave-architecture.md#purpose-and-scope)). Network firmware, Helm charts and Kubernetes manifests are not built either. No phase names any of them ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)).

### 04 Vetting and evidence

Original: [the first design doc](../first-design/04-vetting-and-evidence.md). Main status: changed while building.

- **Built:** the vetting stages. A hash check against the pin, the vendor signature, a malware scan, SBOMs, a vulnerability scan, a secret scan for images and a policy decision. See [vetting](../../../03-as-built/04-vetting-recheck.md).
- **Built:** each scan records the tool and the database build time. A database more than 14 days old makes every analysed item need approval ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).
- **Changed:** evidence is one unsigned JSON record per file, on the `vetting` branch in git. The design had signed attestations stored as OCI referrers, and the PoC uses no ORAS. The [change log](../first-design/cross-enclave-architecture.md) records this on 2026-11-27.
- **Changed:** one malware engine, ClamAV, runs in the vetting job's own container. A second engine and YARA are not built. Trivy runs only the secret scan (change log, 2026-11-27 and 2026-11-28).
- **Later:** signed records are Phase 2 ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). Reference builds scanned with host scanners are not built, and no phase names them (same roadmap; the idea is in [the first design doc](../first-design/04-vetting-and-evidence.md#42-checks-and-tools)).

### 05 Approval policy and findings

Original: [the first design doc](../first-design/05-approval-policy-and-findings.md). Main status: changed while building.

- **Built:** the policy decides per item. An item promotes by itself, waits for a person, or is blocked. A Critical or High finding with a fix needs a person, and so do a secret and a failed scan ([change log](../first-design/cross-enclave-architecture.md), 2026-11-29).
- **Built:** a person approves in a GitLab job, and promotion checks who clicked. A reviewed exceptions file can waive one finding. A bot opens an issue for each rejected item ([promote](../../../03-as-built/07-promote.md)).
- **Changed:** no DefectDojo and no OPA. Git keeps a reviewer page and the records, and the policy runs as code in the vetting job ([vetting](../../../03-as-built/04-vetting-recheck.md)). GitLab CE has no protected environments, so the gate is weaker ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).
- **Later:** automated policy gates are Phase 3. The emergency path is not built. The design says an urgent fix takes the same path, only faster ([design principles](../first-design/cross-enclave-architecture.md#design-principles)).

### 06 Transfer to the targets

Original: [the first design doc](../first-design/06-transfer-to-high-side.md). Main status: changed while building.

- **Built:** one bundle per target, made only from the approved store. It has a manifest and a hash list. The import station checks every file before it loads anything ([bundle build](../../../03-as-built/08-bundle-build.md), [target A's store](../../../03-as-built/06-target-a-store.md)).
- **Changed:** crossing 2 is a 64 GB virtual disk moved by a script, with a chained custody log. The design used hardware-encrypted drives and two people. The log was cut to one line once, and the cause is unknown ([#157](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/157)).
- **Changed:** the layout. A bundle is a folder of RPM trees, image archives and an OpenShift archive. It has no OCI layout and no Satellite export ([data plane](../first-design/cross-enclave-architecture.md#data-plane-how-files-move)).
- **Changed:** scanner databases cross as a drop through the first crossing, not on media ([DMZ acquire](../../../03-as-built/02-dmz-acquire.md)).
- **Later:** the signed manifest, the bundle number check and trust-anchor delivery are Phase 2. The [change log](../first-design/cross-enclave-architecture.md) says so for the import on 2026-11-30.

### 07 Operations inside the targets

Original: [the first design doc](../first-design/07-high-side-operations.md). Main status: changed while building.

- **Built:** each target has its own import station and store. The import is all-or-nothing. It proves the repos install from the bundle alone, then moves the tags, and it rolls back on a fault ([target A's store](../../../03-as-built/06-target-a-store.md)).
- **Built:** two pilots patch from that store, one with `dnf` and one with `bootc`. The store also serves OpenShift images. The package key is checked against the pin, and images are pulled by digest ([pilots and Gate 1](../../../03-as-built/09-pilots-and-gate-1.md)).
- **Changed:** no hub, and no second round of vetting. The later design vets once and lets each target check hashes and dependencies ([design principles](../first-design/cross-enclave-architecture.md#design-principles)). A target re-scan and a second approval are not built.
- **Later:** image signature checks and import that fails closed are Phase 2. The lab has no OpenShift cluster, so no image policy applies there ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).

### 08 Release engineering for target systems

Original: [the first design doc](../first-design/08-cs-release-engineering.md). Main status: changed while building.

- **Built:** a baseline for a target is one lock file. A merged lock builds one numbered bundle, and the build proves every package installs from that bundle alone ([control plane](../../../03-as-built/01-control-plane.md), [bundle build](../../../03-as-built/08-bundle-build.md)).
- **Changed:** no quarterly release, shared layer or baseline overlays. A bundle is built per target whenever its lock merges, and the bundle manifest takes the place of the release manifest ([configuration management](../first-design/cross-enclave-architecture.md#configuration-management-and-version-control)).
- **Not planned:** Ansible roles, hardening roles, install guides and provisioning assets in a release. Hosts patch the way they do today, which the design puts [out of scope](../first-design/cross-enclave-architecture.md#purpose-and-scope).
- **Later:** lockfile baselines for every system and a signed bundle are Phase 2. A full rebuild rehearsal is not built. The [Gate 1 walk](../../../03-as-built/09-pilots-and-gate-1.md) covers part of the same question.

### 09 Signing and key management

Original: [the first design doc](../first-design/09-signing-and-key-management.md). Main status: planned for Phase 2 or 3.

- **Built:** vendor keys are pinned in the catalog. They are checked in the DMZ and again in vetting ([control plane](../../../03-as-built/01-control-plane.md), [DMZ acquire](../../../03-as-built/02-dmz-acquire.md)).
- **Not built:** signing of anything else in Phase 1. Records, bundles and verdicts are plain JSON or a hash list ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).
- **Changed:** the key set. The later design uses two keys in a hardware module, one for promotion and one for the bundle. The first design had keys per role and per side, held in a software vault ([trust model](../first-design/cross-enclave-architecture.md#trust-model-keys-signatures-and-verification)).
- **Later:** signing is Phase 2. Hash lists come first, so keys are added to a working system ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). Timestamps and new signature algorithms are not planned.

### 10 Continuous monitoring

Original: [the first design doc](../first-design/10-continuous-monitoring.md). Main status: planned for Phase 2 or 3.

- **Built:** the parts that feed monitoring. Each scan records its database age. The vetting job also runs hourly as a backstop, and a person can re-vet a drop by hand ([vetting](../../../03-as-built/04-vetting-recheck.md)).
- **Built:** SBOMs and full scan reports stay as job artifacts for 30 days. The records and the secret scans stay in git ([vetting](../../../03-as-built/04-vetting-recheck.md)).
- **Changed:** no Dependency-Track and no scheduled re-scan of stored SBOMs. A recall is a signed list of withdrawn hashes in each bundle, not a recall attestation ([trust model](../first-design/cross-enclave-architecture.md#trust-model-keys-signatures-and-verification)).
- **Later:** drift reports and signed recall lists are Phase 3 ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). The lab keeps CI artifacts for 30 or 60 days, and the customer's audit period would replace that ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).

### 11 Security control mapping

Original: [the first design doc](../first-design/11-rmf-control-mapping.md). Main status: not planned.

- **Not built:** a control assessment, and none is planned ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). The doc itself says it is not a finished assessment ([the first design doc](../first-design/11-rmf-control-mapping.md)).
- **Changed:** the later design keeps a short table of framework alignment in place of the full one ([alignment to frameworks](../first-design/cross-enclave-architecture.md#alignment-to-frameworks)).
- **Related:** the raw evidence such a mapping would cite exists in the lab. It is the merge request history, the vetting records, the custody log and the Gate 1 walk ([pilots and Gate 1](../../../03-as-built/09-pilots-and-gate-1.md)).
- **Later:** a full mapping depends on the customer's own controls, so no phase includes it. The doc says to confirm each control against the customer's own baseline ([the first design doc](../first-design/11-rmf-control-mapping.md)).

### 12 Options: good, better, best

Original: [the first design doc](../first-design/12-options-good-better-best.md). Main status: changed while building.

- **Built:** the cheaper choices. Nexus holds images and files, and one registry serves OpenShift content. ClamAV is the only malware engine ([lab versus production](../../../03-as-built/11-lab-vs-production.md)).
- **Changed:** RPM content uses none of the three options. A pinned RPM tree is kept as raw files, because Nexus would rebuild the yum metadata and lose the vendor's errata ([platform handling](../first-design/cross-enclave-architecture.md#platform-specific-handling)).
- **Changed:** the PoC uses Nexus Community Edition 3.98.3, not Pro. Its telemetry proxy is a home-lab-only exception ([#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33)). A reviewer page and issues stand in for DefectDojo.
- **Later:** a hardware module is Phase 2 ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). The keys are reissued under an enterprise PKI when the customer has one ([trust model](../first-design/cross-enclave-architecture.md#trust-model-keys-signatures-and-verification)). Satellite, Quay, a multi-engine scanner and a media kiosk are not built, and no phase names them.

### 13 Network automation

Original: [the first design doc](../first-design/13-network-automation.md). Main status: not planned.

- **Not built:** none of it. The lab has one flat switch and host firewalls, and no step automates network devices ([firewall policy](../../../06-reference/firewall-policy.md)).
- **Changed:** nothing. The doc was always adjacent scope, and the platform table in the later design has no row for network gear ([platform handling](../first-design/cross-enclave-architecture.md#platform-specific-handling)).
- **Later:** no phase names it ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)). A program that needs it can start from [the doc's pattern](../first-design/13-network-automation.md#132-proposed-pattern). Vetted device images would reach it by the same path as other raw files ([platform handling](../first-design/cross-enclave-architecture.md#platform-specific-handling)).

### 14 Risks and open questions

Original: [the first design doc](../first-design/14-risks-and-open-questions.md). Main status: changed while building.

- **Built:** some spikes ran. Mirroring OpenShift from the approved registry is settled ([risks](../first-design/cross-enclave-architecture.md#risks-and-items-to-validate)). The first-load size was measured ([lab versus production](../../../03-as-built/11-lab-vs-production.md)), and scanner database age is now recorded ([vetting](../../../03-as-built/04-vetting-recheck.md)).
- **Changed:** the risk list moved into the current design. It is updated as the lab proves each item, and it gained rows for vendor phone-home, incomplete drops and a cold start ([risks](../first-design/cross-enclave-architecture.md#risks-and-items-to-validate)).
- **Changed:** the hub and Satellite questions are closed. The design vets once and uses no Satellite ([design principles](../first-design/cross-enclave-architecture.md#design-principles)).
- **Later:** Sonatype's written confirmation for air-gapped use is still an open risk, in the "Vendor phone-home" row ([risks](../first-design/cross-enclave-architecture.md#risks-and-items-to-validate)). [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33) recorded the lab's exception. Other known limits are [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109), [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) and [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180).

### 15 Glossary

Original: [the first design doc](../first-design/15-glossary.md). Main status: built in Phase 1.

- **Built:** the terms the PoC uses keep their meaning. They include digest, SBOM, CycloneDX, SPDX, cosign, oc-mirror and trust anchor ([DMZ acquire](../../../03-as-built/02-dmz-acquire.md), [vetting](../../../03-as-built/04-vetting-recheck.md)).
- **Changed:** terms for parts the PoC did not build still describe the first design. They include attestation, content view, Inter-Satellite Sync, referrer and Pulp ([platform handling](../first-design/cross-enclave-architecture.md#platform-specific-handling)).
- **Changed:** a few terms name the first audience's roles and rules ([the glossary](../first-design/15-glossary.md)). The as-built pages use plain words for them instead.

### 16 Implementation roadmap

Original: [the first design doc](../first-design/16-implementation-roadmap.md). Main status: changed while building.

- **Built:** its sequencing rules held. The PoC built a thin end-to-end path first, pinned by digest from the start, and used one pilot target. Phase 1 ends at Gate 1, a pilot patched from a bundle ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)).
- **Changed:** six levels became three phases with two gates. Signed attestations and the hardware module moved to Phase 2, and enforced policy to Phase 3 ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)).
- **Changed:** the repeatable quarterly release level and the air-gap rehearsal were not built. No as-built page or phase mentions them, so this comes from their absence ([the first design doc](../first-design/16-implementation-roadmap.md)).
- **For a new team:** [page 10](../../../01-overview/03-small-wins.md) replaces the shape of this doc. It gives eight small wins in order, and each one is useful alone.

### 17 Level 0 and Level 1 features

Original: [the first design doc](../first-design/17-features-level0-and-1.md). Main status: changed while building.

- **Built:** most Level 1 features, under the PoC's own story numbers. They cover the reviewed catalog, the image, OpenShift and RPM pipelines, vetting with a policy and promotion. They also cover bundles, media, the scanner feed, import and the end-to-end walk ([pilots and Gate 1](../../../03-as-built/09-pilots-and-gate-1.md)).
- **Changed:** the target re-scan and second approval are replaced by vetting once ([design principles](../first-design/cross-enclave-architecture.md#design-principles)). The egress allowlist is not built: the DMZ host can reach more than the catalog's sources ([DMZ acquire](../../../03-as-built/02-dmz-acquire.md)). A host firewall on each lab host keeps the zones apart ([the lab](../../../03-as-built/05-lab-and-operations.md)).
- **Not planned:** the Level 0 paperwork. Buying, agreeing an operating concept, updating control paperwork and accepting a bundle format are the customer's own work ([Level 0 in the first design](../first-design/16-implementation-roadmap.md#164-level-0--prepare)).
- **Later:** the signing key and trust-anchor delivery are Phase 2 ([phased roadmap](../first-design/cross-enclave-architecture.md#phased-roadmap)).
- **For a new team:** [page 10](../../../01-overview/03-small-wins.md) replaces the shape of this doc. Its eight wins use the PoC's features, not the Level 0 and Level 1 list.
