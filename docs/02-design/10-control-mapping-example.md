# 10. An example control mapping

This page is an example of how the design's evidence lines up with one widely used control catalog. The catalog is NIST SP 800-53 Rev 5. Many teams use it inside the Risk Management Framework ([RMF](../06-reference/glossary.md#acronyms)).

It is for security reviewers and for anyone who must show that the design meets a team's control set. A team that uses another framework can map the same evidence to its own controls. Keep the evidence column and swap the control columns.

This page is not an assessment. It says where the design provides a mechanism and what record it leaves, not that any system meets a control. A team must confirm each control against its own baseline for each system boundary.

Page [13](13-slsa-build-levels.md) maps the build side to the SLSA build levels and shows which of these controls each level supports. Page [15](15-pqc-readiness-example.md) maps the post-quantum posture against CNSA 2.0, in the same style.

The control IDs and titles were checked on 2026-12-04 against NIST's machine-readable copy of the catalog, release 5.2.0.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** Context. No story builds this page.

## How the evidence reaches the controls

```mermaid
flowchart LR
  subgraph ST["Design stages"]
    CAT["Catalog and manifests"]
    ACQ["DMZ acquire"]
    VET["Vetting and approval"]
    BND["Bundle and media"]
    IMP["Import and serve"]
  end
  subgraph EV["Evidence they leave"]
    E1["Reviewed merge requests<br/>and lock files"]
    E2["Drop records<br/>and hash lists"]
    E3["Vetting records, SBOMs<br/>and reviewer page"]
    E4["Approval blocks<br/>and issues"]
    E5["Bundle manifest<br/>and custody log"]
    E6["Import records<br/>sent to a log collector"]
    KEY["Signatures from<br/>the signing keys"]
  end
  subgraph CF["Control families"]
    CM["CM: baselines and change"]
    AC["AC: access and flow"]
    SR["SR: supply chain"]
    SI["SI and RA: integrity and flaws"]
    AU["AU: audit"]
    MP["MP: media"]
    SC["SC: keys"]
  end
  CAT --> E1
  ACQ --> E2
  VET --> E3
  VET --> E4
  BND --> E5
  IMP --> E6
  E1 --> CM
  E1 --> AC
  E2 --> SR
  E3 --> SI
  E3 --> SR
  E4 --> AC
  E4 --> AU
  E5 --> MP
  E5 --> CM
  E6 --> AU
  E6 --> SI
  KEY -.-> SC
  KEY -.-> AU
  classDef built fill:#e6f4ea,stroke:#1e8e3e
  classDef planned fill:#fef7e0,stroke:#b06000,stroke-dasharray: 5 5
  class E1,E2,E3,E4,E5 built
  class E6,KEY planned
```

*Solid green boxes are evidence the lab produces today. Dashed yellow boxes wait for Phase 2.*

## How to read the table

The Status column has exactly one of four values. The status rests on the main mechanism in the row, and a gap sentence names any shortfall.

- **Evidence exists today.** The lab already produces the evidence the row names. A lab proof backs it, such as a check playbook.
- **Phase 2.** The main mechanism arrives with signing keys, signed records or imports that fail closed.
- **Phase 3.** The main mechanism arrives with automated policy, drift reports, signed recall lists or internal builds.
- **Not planned.** No phase builds it. The design still describes it, and a team on real hardware would add it.

## The mapping

| Control | Title | How the design addresses it | Evidence produced | Status |
|---|---|---|---|---|
| **AC-3** | Access Enforcement | Each zone has its own accounts and roles in the stores and in GitLab. Only vetting reads quarantine, and bundles read only the approved store. | Nexus roles and GitLab branch rules, proven by `nexus_checks.yml`, `target_store_checks.yml` and `gitlab_checks.yml` | Evidence exists today |
| **AC-4** | Information Flow Enforcement | Crossing 1 is one firewall-allowed flow into a write-only intake. Crossing 2 is one-way media, read-only in the target. Content moves from quarantine to approved only through promotion. Gap: the DMZ host can reach more than the catalog's sources, and no lab phase adds an egress limit. The one-shot backlog adds one (OS-F2-S1). | Firewall policy, intake gateway log, custody log | Evidence exists today |
| **AC-5** | Separation of Duties | One person asks for a change and another merges it. The security officer alone owns the exception rules. Promotion is its own job under its own identity, and only a named approver releases an item that needs a person. The manifest bot proposes locks and never merges. Gap: GitLab Community Edition has no required approvers, so "only Maintainers merge" stands in. | Merge request history, the approver list, the approval block in each record | Evidence exists today |
| **AC-6** | Least Privilege | Each service account holds only what its job needs. The DMZ account can only add to the intake, and the vetting job cannot write to approved. Each zone has its own secrets. Gap: Community Edition limits branches by role, so a bot could push to another branch. | Role definitions, job and token settings | Evidence exists today |
| **AU-2, AU-3, AU-6, AU-12** | Event Logging; Content of Audit Records; Audit Record Review, Analysis, and Reporting; Audit Record Generation | Gateways, stores and pipelines log each action, and the vetting record names who started the run. Phase 2 sends import records to a log collector and logs every signing request. | Job logs, intake gateway log, custody log, vetting records. Still planned: collector exports and signing-request logs in Phase 2. | Evidence exists today |
| **AU-9** | Protection of Audit Information | Approved repositories refuse overwrites, and records sit in git on protected branches with force push off. Phase 2 signs the evidence so a change shows. Evidence repositories are protected from cleanup. | Repository settings. Signatures in Phase 2. | Phase 2 |
| **AU-10** | Non-repudiation | Promotion records which named approver acted and on which digest. In Phase 2 the promotion key signs that record. | The approval block, unsigned today. Signed approvals in Phase 2. | Phase 2 |
| **AU-11** | Audit Record Retention | The retention table on page [09](09-monitoring.md#retention). The lab keeps CI artifacts 30 or 60 days and deletes rejected drops after 7 days. It purges items rejected in vetting after 30 days. | CI artifact settings and the 7-day drop cleanup today. Not planned: the page 09 periods, Nexus cleanup policies and an evidence archive, which wait for a customer's audit period. | Evidence exists today |
| **CA-7** | Continuous Monitoring | Scheduled re-scans, the recall policy and signed recall lists (page [09](09-monitoring.md)). | Scan records with database age, reviewer pages. Drift reports and recall lists in Phase 3. | Phase 3 |
| **CM-2** | Baseline Configuration | A lock file pins each target's baseline by digest, and each merged lock builds one numbered bundle. Phase 2 tags each lock to match its bundle number. | Lock files, bundle manifests, git history | Evidence exists today |
| **CM-3** | Configuration Change Control | Catalog changes and manifest locks go through merge requests, and a person merges. Required approvers need a licensed GitLab edition. | Merge request history | Evidence exists today |
| **CM-5** | Access Restrictions for Change | Only the promotion job writes to the approved store, and it refuses overwrites. Only the import account writes to a target's store. | Nexus roles and repository settings | Evidence exists today |
| **CM-6** | Configuration Settings | Hardened host settings come from configuration management. Reference builds are scanned with SCC and OpenSCAP before release. Today a prep play sets the lab CA, sshd hardening and time sync, and the STIG roles and reference-build scans are not built. | Ansible plays. SCC and OpenSCAP results in production. | Not planned |
| **CM-7(5)** | Least Functionality, Authorized Software: Allow-by-exception | Only trusted content installs or runs. Pilots enable only the target store's repositories, check keys against pins and pull images by digest. Phase 2 adds image signature checks, and an image policy for clusters. | Repository files, the "manifest unknown" refusal. Admission policy in Phase 2. | Phase 2 |
| **CM-8** | System Component Inventory | Vetting writes SBOMs, and each bundle's `resolved.yaml` lists what a target holds. Phase 3 adds a per-system SBOM index and a drift report. | SBOMs in SPDX and CycloneDX, `resolved.yaml` | Evidence exists today |
| **CM-14** | Signed Components | The DMZ and vetting both check vendor signatures. Pilots check the vendor key against its pin and use `gpgcheck=1`. Phase 2 checks the promotion and bundle signatures before anything installs. This control asks for a certificate the team approves. The design uses public keys as trust anchors until an enterprise PKI exists, then reissues them as certificates. | Verification records. Signatures in Phase 2. | Phase 2 |
| **IA-5** | Authenticator Management | Each zone keeps its own account secrets, so one stolen secret does not open another zone. Tokens have set lifetimes and are rotated, not shared. Page [11](11-options.md) lists the secrets-store choice. Signing key generation is under SC-12. | Today the per-zone tokens and passwords sit in files on the provisioning VM. The rotate flags and token lifetimes are in the [rotation runbook](../04-runbooks/rotate-tokens-and-certificates.md). A vault in each zone is the design's choice, with no story yet. | Evidence exists today |
| **MP-2, MP-3, MP-4, MP-5, MP-6, MP-7** | Media Access; Media Marking; Media Storage; Media Transport; Media Sanitization; Media Use | Each target gets one-way media. The disk attaches to one host at a time and is read-only in the target. A custody log chains each move, and a wipe before the way back makes a new disk. Production adds hardware-encrypted drives and people-run custody. | Custody log, transfer records | Evidence exists today |
| **PM-30** | Supply Chain Risk Management Strategy | This documentation set and the reviewed policy files: catalog rules, the promotion policy and the exceptions file. | These pages, and the policy files in git | Evidence exists today |
| **RA-3(1)** | Supply Chain Risk Assessment | Each item gets a policy decision (`auto`, `approval` or `blocked`) with reasons, and a person sees the reasons where one is needed. Each bundle has a build record. | The decision block in each vetting record, the reviewer page, build records | Evidence exists today |
| **RA-5** | Vulnerability Monitoring and Scanning | Grype scans each image platform and RPM in vetting, and re-scans follow on a schedule. Trivy vulnerability scans come in Phase 2. Tenable for deployed hosts is a production tool and is not built. | Grype reports, the reviewer page | Evidence exists today |
| **RA-5(2)** | Update Vulnerabilities to Be Scanned | Scanner databases arrive as feed drops. Each scan records the database build time, and a database over 14 days old sends items to a person. | Feed drop records, database versions in every scan | Evidence exists today |
| **SA-10** | Developer Configuration Management | The program's own builds come from trusted source with signed tags. They join the same path in Phase 3. | Build provenance, signed tags | Phase 3 |
| **SA-11** | Developer Testing and Evaluation | Own builds are scanned like any other content. Reference builds and a rebuild rehearsal are not built. | Scan results | Phase 3 |
| **SC-12, SC-13** | Cryptographic Key Establishment and Management; Cryptographic Protection | Two keys in a hardware module that never lets them out. The key life cycle is two-person key generation and public keys as trust anchors. Account secrets are under IA-5. Page [08](08-signing-and-keys.md) sets the algorithms: ECDSA P-384 with ML-DSA-87 beside it, so the posture is ready for post-quantum cryptography. Page [15](15-pqc-readiness-example.md) has the detail, and the [crypto inventory](../06-reference/crypto-inventory.md) lists every algorithm in use. | Key configuration. Key ceremony records in Phase 2. The crypto inventory exists today. | Phase 2 |
| **SC-28** | Protection of Information at Rest | Transfer media are FIPS 140 hardware-encrypted drives. The lab's disk is not encrypted, and no phase adds this. | Media inventory | Not planned |
| **SI-2** | Flaw Remediation | Patches flow through the same path in small bundles, and findings carry fix times. A pilot patched by advisory from a bundle. Gap: no fix-time tracking is built. | The pilot patch run, the findings record | Evidence exists today |
| **SI-3** | Malicious Code Protection | Vetting scans every file, package and image layer. The design wants two or more engines at ingest. The lab runs one, ClamAV. | Malware verdicts in vetting records | Evidence exists today |
| **SI-7** | Software, Firmware, and Information Integrity | A hash check at every hop: the seal at intake, the bundle manifest at import, and the vendor signature in the DMZ and in vetting. | `SHA256SUMS` and `BUNDLE-MANIFEST` checks, the Gate 1 walk | Evidence exists today |
| **SI-7(6)** | Cryptographic Protection | Signed manifests and attestations. | Signatures | Phase 2 |
| **SI-7(15)** | Code Authentication | Signature checks before install. Vendor signatures work today on pilots. Internal signatures come in Phase 2. | Verification records. Signatures in Phase 2. | Phase 2 |
| **SR-3** | Supply Chain Controls and Processes | The pipeline as a whole: one defined path with no side door. The Gate 1 walk follows an installed file back to the vendor in 16 links. | Gate 1 walk output | Evidence exists today |
| **SR-4** | Provenance | Each file has an acquisition record, vendor evidence, a vetting record, a bundle manifest and a custody line. Phase 3 adds build provenance for own builds. | The records, the Gate 1 walk | Evidence exists today |
| **SR-5** | Acquisition Strategies, Tools, and Methods | Every source is pinned in the reviewed catalog. | Catalog entries, validator results | Evidence exists today |
| **SR-6** | Supplier Assessments and Reviews | Vendor advisory tracking and vendor evidence. Renovate proposes new releases, but the monthly advisory assessment is not built. | Catalog entries. Advisory assessments in production. | Not planned |
| **SR-10** | Inspection of Systems or Components | The vetting stages: hash against the pin, vendor signature, malware scan, SBOMs, vulnerability scan, secret scan and a policy decision. | Vetting records and scan reports | Evidence exists today |
| **SR-11** | Component Authenticity | Vendor signature and hash checks, done twice. The catalog pins vendor key fingerprints. A signature alone can pass changed bytes, so a sha256 check is added. | Drop records and vetting records | Evidence exists today |
| **SR-12** | Component Disposal | Rejected drops are deleted, and the intake job records an unsealed drop before it removes it. A wipe makes a new disk before media goes back. | Job logs, custody log | Evidence exists today |

## Reuse of evidence between teams

A team that receives bundles can cite the vetting team's evidence for the controls it can serve. That evidence is a record and a hash list, signed from Phase 2. The target still supplies its own integrity evidence at import. The design vets once, so a target does not rescan content.

## What the lab built

**Built.** A control assessment is not built and none is planned. The raw evidence the table cites does exist. It is merge request history, vetting records, the custody log and the Gate 1 walk. See [pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md).

**Changed while building.** The status column is new and comes from the as-built pages and the phased plan. Many rows end at "Phase 2" because the lab's records are plain JSON and every pass is a hash match. See [lab versus production](../03-as-built/11-lab-vs-production.md).

**Planned for Phase 2 or 3.** Signed records, signed bundles, a log collector and fail-closed imports (Phase 2). Drift reports, signed recall lists and internal builds (Phase 3).

**Not planned.** A full mapping depends on a team's own control baseline, so no phase includes one.
