> **Moved.** The current page is [Phases and gates](../../../07-roadmap/01-phases-and-gates.md).

# 16 — Implementation Roadmap: Maturity Model

> **Status (December 2026):** Changed while building, with six levels now three phases and two gates. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#16-implementation-roadmap).

Docs 01–15 describe the **end state**. This doc describes how to get there in small, deliverable steps. Each level gives you a working capability you can use and show off, even if you stopped there.

## 16.1 Guiding rules for sequencing

1. **End to end before deep.** A thin path that reaches a high-side environment is worth more than a perfect low-side pipeline that stops at the media.
2. **Breadth of control before depth of vetting.** Getting *all* content onto the controlled path, even with basic checks, beats having perfect checks on a subset while the rest comes in through side doors.
3. **Do the cheap-now, expensive-later things early.** Pinning by digest, the intake MR, the transfer manifest, and the evidence folder layout cost almost nothing on day one and are painful to retrofit.
4. **Run the policy in report-only mode before enforcing it.** You need real data to calibrate the rules before they block anything.
5. **Use the real calendar as the forcing function.** Each increment targets a real monthly transfer or quarterly CS release.
6. **Keep the legacy path as a fallback until a content type has been delivered successfully through the new path.** Retire it per content type, not all at once.

## 16.2 The levels at a glance

```mermaid
flowchart LR
    L0["Level 0<br/>PREPARE<br/>procure, authorize,<br/>agree on CONOPS"]
    L1["Level 1 - Crawl<br/>CONTROLLED PATH<br/>Linux + containers + OCP<br/>end to end, one pilot env"]
    L2["Level 2 - Crawl+<br/>REPEATABLE<br/>CS release cut from pipeline,<br/>rehearsal, generic file lane"]
    L3["Level 3 - Walk<br/>COMPREHENSIVE<br/>Windows, network, VMware, FOSS,<br/>all baselines, hub and spoke"]
    L4["Level 4 - Run<br/>ASSURED<br/>policy as code, signed attestations,<br/>deploy-time enforcement, monitoring"]
    L5["Level 5 - Optimized<br/>HSM + PKI, multi-engine AV, network ZTP, metrics"]
    L0 --> L1 --> L2 --> L3 --> L4 --> L5
```

| Your framing | Levels |
|--------------|--------|
| Pass 1: two increments, Linux + containers + OCP end to end, repeatable release | **L1 + L2** (L0 runs ahead of and alongside L1) |
| Pass 2: Windows, other vendor software | **L3** |
| Pass 3: policy as code, attestation, signing | **L4** |
| Future | **L5** |

## 16.3 Maturity matrix

Each row is a capability area; each cell is what "done" looks like at that level. Use this as the scorecard for status briefings.

| Capability | L1 Controlled path | L2 Repeatable | L3 Comprehensive | L4 Assured | L5 Optimized |
|------------|-------------------|---------------|------------------|------------|--------------|
| **Ingest** | Egress allowlist; intake MR with digests/versions; 2-person MR approval | Ingest jobs templated; incremental Satellite + oc-mirror | Ingest workstation for vendor portals; vendor hash captured in MR | Mandatory jobs enforced by GitLab pipeline execution policy | Vendor download APIs where available |
| **Content coverage** | RHEL 8/9/10, OCP, container images | + Helm charts; **generic file lane for any other file** | Windows, Cisco/Juniper/PAN, VMware, FOSS binaries, Zeek builds, Python/Ansible deps | — | Firmware deep inspection (EMBA) |
| **Repos** | Nexus (one instance, quarantine + trusted repos); Satellite low | Nexus Pro staging/tags; cleanup policies | Nexus raw for files | **Separate quarantine/trusted Nexus instances** | — |
| **Vetting** | Syft SBOM; Grype + Trivy; ClamAV; RPM GPG check | + Trivy config on charts; reference builds of RHEL + OCP scanned (Grype/Trivy/OpenSCAP + Tenable/SCC) | + Authenticode; 2nd AV engine; vendor advisory checks; Windows reference build + Tenable/SCC; cdxgen | + YARA; secrets/license scans enforced | OPSWAT multi-engine |
| **Evidence** | Evidence folder per digest (unsigned files), carried in bundle | + Release evidence report (HTML) | Same model for all content types | **Signed in-toto attestations as OCI referrers (ORAS/cosign)**; L1–L3 folders migrated | Private timestamping |
| **Policy & approval** | Your severity rules as a **report-only script**; SecurityOfficer approves the transfer via MR approval on the report | Same, + DefectDojo as findings store (read-only for SecurityOfficers) | Advisory findings in the same report | **Policy as code enforced**; protected-environment approvals; DefectDojo risk acceptance with expiry; OpenVEX | Metrics-driven policy tuning |
| **Signing & keys** | **One** transfer-manifest signing key (cosign or GPG); public key delivered by separate channel | — | — | Per-role, per-boundary keys in Vault/OpenBAuthorizingBody Transit; SLSA provenance | Internal PKI → HSM; CNSA 2.0 readiness |
| **Transfer** | SHA-384 manifest + signature + root digest on the transfer form; 2-person CM; weekly Grype/Trivy DB in the existing AV/Tenable run | Bundle build fully scripted from release index; runbook | Advisory snapshot feed | Bundle carries OCI referrers | OPSWAT kiosk |
| **High side** | Receipt verification script; load into **pilot environment** (no hub yet); re-scan Grype/Trivy/ClamAV; SecurityOfficer-2 approves via report | High-side GitLab imports git bundles | **Hub and spoke** across all 12 environments | Verify AuthorizingBody-1 attestations automatically; AuthorizingBody-2 signs its own | — |
| **Release** | Manual release notes listing digests | **CS release manifest + release pipeline**; git bundles; **air-gap rehearsal (lite)**; cut twice from the runbook | All 5 baselines; common layer + overlays | Release index signed | Full bare-metal rehearsal every quarter, automated |
| **Monitoring** | — | Scheduled Grype re-scan of stored SBOMs, weekly | Advisory re-check monthly | Dependency-Track; recall procedure | Dashboards / KPIs |
| **Enforcement** | Consumers configured to pull only from trusted | — | — | OCP ClusterImagePolicy; gpgcheck to internal keys only | WDAC/AppLocker for internal tooling |

## 16.4 Level 0 — Prepare

**Goal:** Clear the long-lead items so engineering isn't blocked. It runs ahead of L1 and alongside it.

| Item | Why it's on the critical path |
|------|-------------------------------|
| **Procurement**: Nexus Pro, high-side Satellite (or decide on the L1 stopgap below), Apricorn drive inventory, lab hardware | CustomerOrg purchasing lead times usually exceed engineering time |
| **CONOPS** (a short concept-of-operations doc) agreed by SecurityOfficer-1, SecurityOfficer-2, the DTA, CM, and Security | Everyone in the chain must agree on the process before the first media goes across. Doc 06 is most of the content. |
| **RMF updates**: add the new components to both SSPs; significant-change determination with each AuthorizingBody | New tools inside two boundaries |
| **High-side toolchain bootstrap**: get Grype, Trivy, Syft, ClamAV, ORAS, cosign approved and installed on the high side through **today's** process | Chicken-and-egg: the vetting tools are themselves content that must cross. The first transfer is the toolchain. |
| **Pilot selection**: one high-side environment, one baseline (ideally the most OCP-heavy) | Narrow scope for L1 |
| **DTA walkthrough** with a mock bundle (doc 14, spike 5) | Settles the file-type question (R5) before tooling exists |
| **Sizing spikes**: Satellite export of one RHEL major, oc-mirror with curated operators | Media sizing, transfer duration |
| **Separate-channel key delivery** procedure written and agreed | Needed for the L1 manifest signature |

**Exit criteria:** licenses ordered (or a stopgap chosen), CONOPS signed, toolchain present on the high side, pilot chosen, DTA has accepted the bundle format.

## 16.5 Level 1 — Controlled Path (Increment 1)

**Goal:** Linux, containers, and OCP flow from the internet, through scanning, across media, re-scanned on the high side, into **one** pilot environment. Every item in scope comes through the path.

```mermaid
flowchart LR
    MR["Intake MR<br/>digests/versions"] --> ING["Ingest<br/>Satellite sync, oc-mirror,<br/>skopeo"]
    ING --> Q[("Quarantine<br/>Nexus repo / Satellite Library")]
    Q --> SCAN["Syft, Grype, Trivy,<br/>ClamAV, rpm -K"]
    SCAN --> EVD["Evidence folder<br/>per digest"]
    SCAN --> RPT["Severity report<br/>report-only policy"]
    RPT --> I1{{"SecurityOfficer-1<br/>MR approval"}}
    I1 --> T[("Trusted<br/>Nexus repo / Satellite CV")]
    T --> BND["Bundle + SHA-384 manifest<br/>+ signature + root digest"]
    BND ==> RX["High-side receipt verify"]
    RX --> HS["Re-scan<br/>Grype, Trivy, ClamAV"]
    HS --> I2{{"SecurityOfficer-2<br/>report approval"}}
    I2 --> PE["Pilot environment"]
```

### Scope

**Low side**
- Egress allowlist for Red Hat CDN, registry.redhat.io, quay.io, and the specific container registries in scope.
- GitLab `intake` project. MR template forces digest pinning; a second admin approves.
- **RHEL:** existing Satellite. Publish a content view version per RHEL major per month and export it.
- **OCP:** oc-mirror v2 with a curated ImageSetConfiguration in GitLab.
- **Containers:** `skopeo copy --all` by digest into a Nexus `quarantine` docker repo.
- Promotion: a pipeline job copies by digest from `quarantine` to `trusted` (Nexus), or promotes the CV version to a Trusted lifecycle environment (Satellite).
- One Nexus instance is fine here, with separate repos and roles. (Pro if it's arrived; Community Edition only if the pilot fits its limits.)

**Vetting (pipeline jobs)**
- Syft → CycloneDX SBOM per image. For RHEL, `rpm -K` across the export (GPG).
- Grype + Trivy → JSON per image.
- ClamAV over unpacked images and exports.
- **Report-only policy script:** reads Grype/Trivy JSON, applies your rules (critical → flag; high with fix → flag; high without fix and below → document), and produces `summary.md` with flagged items listed. A few hundred lines of script; it becomes the input to the real policy engine in L4.

**Evidence (simple on purpose)**

```text
evidence/
└── sha256-3f1c.../
    ├── intake.json        # MR link, requester, approver, source
    ├── sbom.cdx.json
    ├── grype.json         # includes DB build time
    ├── trivy.json
    ├── clamav.txt
    └── summary.md         # report-only policy result
```

These files aren't signed individually. They're covered by the **signed transfer manifest**, so they can't be altered across the media without detection. L4 converts them to signed OCI referrers mechanically, because they're already keyed by digest.

**Transfer**
- Bundle layout from doc 06, plus `evidence/`.
- SHA-384 manifest, signed with **one** key (cosign `sign-blob` or GPG). Public key delivered to the high side once, through the separate channel.
- Root digest written on the transfer form.
- Grype and Trivy DBs added to the existing weekly AV/Tenable media run.

**High side (pilot environment only, no hub yet)**
- Receipt script: verify signature, root digest, and per-file hashes.
- Load: `skopeo`/oc-mirror disk-to-mirror into the pilot's registry. For RHEL, use a Satellite import if a high-side Satellite exists. **Stopgap if it doesn't:** use a Satellite **syncable** export (a plain yum-repo layout) served by Nexus or any web server. Upgrade to Satellite later without changing the low side.
- Re-scan: Grype + Trivy with the high-side DBs, plus ClamAV. Same report script, run with AuthorizingBody-2's thresholds.
- SecurityOfficer-2 approves the transfer based on the report.

### Not in L1 (on purpose)
Helm, Windows, network, VMware, per-item signatures, enforced policy, DefectDojo, Dependency-Track, hub-and-spoke, reference builds.

### Exit criteria
- [ ] One full monthly cycle completed: intake → pilot environment, for RHEL + OCP + container images
- [ ] 100% of in-scope Linux/OCP/container content for the pilot arrived through the path. No side doors.
- [ ] Both AuthorizingBodys have scan evidence for every item
- [ ] Receipt verification caught a deliberately tampered test bundle (prove the check works)
- [ ] Runbook written for each step

## 16.6 Level 2 — Repeatable (Increment 2)

**Goal:** Cut a **CS release** for the pilot baseline from the pipeline, repeatably. Prove it's complete before it goes high. Get **every other content type** onto the controlled path, with basic checks.

### Scope

**Release engineering**
- Release manifest per baseline in GitLab (doc 08 format). Start with the pilot baseline only.
- Release pipeline: resolve every reference to a trusted digest and **fail on anything not in trusted**. Create git bundles of Ansible roles, scripts, and install docs at tags. Generate the HTML release evidence report.
- **Reference builds** in the integration lab: one RHEL host per major (kickstarted from the candidate CV) and one OCP cluster (agent-based install from trusted). Scan them with Grype/Trivy/OpenSCAP plus Tenable and SCC. This is the start of your "know before you deploy" view.
- **Air-gap rehearsal (lite):** hydrate an isolated lab mirror from the **exact** bundle, then kickstart RHEL and install OCP from it. Catch missing content (dnf errors, image-pull failures). It doesn't need to be a full bare-metal rebuild yet.
- High-side GitLab imports the git bundles.

**Generic file lane (pulled forward from Pass 2)**
- Any file (MSU, firmware, ISO, VMware bundle, FOSS tarball) can go through: intake MR with the vendor hash → hash compare → ClamAV → Nexus raw `trusted` → into the bundle with an evidence folder.
- No vendor-specific checks yet (no Authenticode, no advisory lookups). Even so, from this point **everything** comes through one controlled path with integrity and malware checks. That's your stated goal, reached at the end of Pass 1 instead of Pass 2.

**Also**
- Helm charts, with the "referenced images must be in intake" check and Trivy config on rendered manifests.
- Incremental Satellite exports and oc-mirror diffs (smaller monthly media).
- Nexus Pro staging/tags and cleanup policies (if Pro arrived after L1).
- DefectDojo stood up as the findings store: import Grype/Trivy, give SecurityOfficers read access. Approval stays the MR/report.
- Weekly scheduled Grype re-scan of stored SBOMs against the new DB. A report of "new criticals in already-approved content."

### Exit criteria
- [ ] Pilot CS release cut **twice** from the pipeline using only the runbook, the second time by a different person
- [ ] Air-gap rehearsal ran on the final bundle with zero missing-content errors
- [ ] Pilot release deployed in the pilot environment
- [ ] All other content types (Windows, network, VMware, FOSS) flow through the generic file lane. Legacy path retired for at least one of them.
- [ ] SecurityOfficers reviewed from the generated reports, not hand-built packages

**End of Pass 1:** a controlled, scanned, repeatable path to the high side for Linux, containers, and OCP, with a release you can cut on demand. Everything else is on the same path with basic checks.

## 16.7 Level 3 — Comprehensive (Pass 2)

**Goal:** Real vetting for every content type. Expand from the pilot to all baselines and all 12 environments.

| Area | Additions |
|------|-----------|
| Windows | Update Catalog per-KB process; Authenticode verification; Defender as second engine; MSRC KB→CVE mapping; Windows reference build in the lab + Tenable/SCC; DISM-serviced WIMs; ESU handling |
| Network | Cisco openVuln API, PAN CSAF, and Juniper advisory checks against exact versions; vendor hashes required; **advisory snapshot** feed to the high side |
| VMware | VMSA advisory checks; vendor hash; acceptance-level policy (and the vSphere 7 support decision, R1) |
| FOSS | Upstream signature verification; license scan |
| Own builds | Zeek built hermetically in the trusted zone from vetted source; cdxgen source SBOM |
| Tooling deps | Python/Ansible collections via Nexus PyPI (Firewall evaluation) |
| Second AV engine | Applied to all content |
| High side | **Hub-and-spoke** (if Q1 = yes): stand up the hub; the pilot becomes the first spoke; onboard the rest in waves grouped by baseline |
| Releases | All 5 baselines; common layer + overlays; highersensitivity overlays on high-side GitLab |

**Exit criteria:** every content type has its vendor-specific checks; all 12 environments receive releases from the pipeline; **legacy path retired for all content.**

## 16.8 Level 4 — Assured (Pass 3)

**Goal:** Move from "we scan and someone reviews" to "it's provable and enforced."

| Area | Additions |
|------|-----------|
| Policy | The L1 report script becomes OPA/Conftest policy in the security-owned repo; hard fails and review-required rules **enforced**. Calibrated from the L1–L3 data. |
| Gates | GitLab protected environments for SecurityOfficer approval; pipeline execution policies make vetting jobs mandatory |
| Findings | DefectDojo risk acceptance with expiry; OpenVEX for "not affected" |
| Evidence | Signed in-toto attestations via cosign, stored as OCI referrers with ORAS. **Migrate L1–L3 evidence folders.** Release index signed. |
| Keys | Per-role, per-boundary keys (attest, approve, build, release, receipt) in Vault/OpenBAuthorizingBody Transit |
| High side | Automated verification of AuthorizingBody-1 attestations; AuthorizingBody-2 signs its own |
| Enforcement | OCP ClusterImagePolicy requiring the AuthorizingBody-2 approve signature; gpgcheck pinned to internal + Red Hat keys only |
| Monitoring | Dependency-Track (Trivy analyzer) on both sides; written recall procedure, exercised once |
| Builds | SLSA provenance for Zeek and other own builds |
| Repos | Split into separate quarantine and trusted Nexus instances |
| Release | Full bare-metal air-gap rehearsal for the most-changed baseline each quarter |

**Prerequisite:** the OCI referrers round-trip spike (doc 14, spike 1) should be done during L2 or L3, so L4 doesn't stall on it.

## 16.9 Level 5 — Optimized

- Internal PKI (offline root, per-boundary intermediates) → HSM-backed keys
- Private timestamp authority; CNSA 2.0 algorithm readiness
- OPSWAT MetaDefender Core + Kiosk
- CDS replacing media, when available (bundle format unchanged)
- Network config-as-code with ZTP (doc 13)
- Evaluate Anchore Enterprise as a consolidation option
- KPIs reviewed quarterly (16.11)

## 16.10 Why this order (and what I changed from your outline)

| Change | Reason |
|--------|--------|
| Added **Level 0** | In CustomerOrg, procurement, RMF paperwork, and getting the scanning tools approved on the high side are the critical path, not engineering. Start them on day one. |
| **Generic file lane** pulled into L2 | Your stated goal is "all data through a controlled path with some scanning." A file-agnostic lane (hash + AV + manifest) gets there at the end of Pass 1 for very little work. Vendor-specific depth stays in Pass 2. |
| **One manifest signature** in L1 instead of Pass 3 | It's an afternoon of work. It protects the media crossing, the step AuthorizingBody-2 cares most about. It also protects the unsigned L1 evidence files. Per-item attestations stay in Pass 3. |
| **Report-only policy** in L1 | Costs almost nothing. It gives the SecurityOfficers a consistent report from day one, and gives you the data to calibrate the policy before you enforce it in L4. Enforcing an uncalibrated policy will bury the SecurityOfficers in reviews. |
| **Evidence folder keyed by digest** in L1 | Makes the L4 migration to OCI referrers mechanical instead of a rework |
| **Pilot environment, not hub**, in L1 | Doesn't wait on the hub decision (Q1). The pilot becomes the first spoke later. |
| **Air-gap rehearsal (lite)** in L2 | It's what makes "repeatable release" credible. It targets your biggest pain (missing dependencies discovered on the high side). |
| Hub-and-spoke in L3, not L2 | Expansion to 12 environments is Pass 2 work; the pilot proves the pattern first |

## 16.11 Measuring progress

Track these from L1 onward; they make the case for each next level.

| Metric | What it shows |
|--------|---------------|
| % of content (by item count) arriving via the controlled path, per content type | Side doors closing |
| % of items with an SBOM + two scanner results | Vetting coverage |
| Cycle time: intake MR merged → approved in high-side trusted | Speed. Should drop as automation increases. |
| Cycle time: release cut → deployed in pilot | Release repeatability |
| Missing-content errors found in rehearsal vs on the high side | Rehearsal value. High-side count should go to zero. |
| Items flagged for SecurityOfficer review per cycle; SecurityOfficer hours per cycle | Policy calibration and workload |
| Criticals/KEVs in reference builds at release time | Pre-deploy risk picture |
| Receipt verification failures | Media process quality |

## 16.12 Suggested workstreams

Small teams can combine these, but name an owner for each.

| Workstream | Owns |
|------------|------|
| Platform | Nexus, Satellite, GitLab projects/runners, lab |
| Pipelines | Ingest, vetting, report/policy scripts, release pipeline |
| Transfer & CM | Bundle build, manifest signing, media process, custody, DTA liaison |
| High side | Receipt, high-side repos, re-scan, deployment, high-side GitLab |
| Security liaison | SecurityOfficer-1/SecurityOfficer-2 engagement, CONOPS, SSP updates, policy content |
