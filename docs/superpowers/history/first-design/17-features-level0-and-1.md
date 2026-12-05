> **Moved.** The current page is [Small wins](../../../01-overview/03-small-wins.md).

# 17 — Feature Definitions and Acceptance Criteria: Level 0 and Level 1

> **Status (December 2026):** Changed while building, with vetting once replacing the target re-scan and second approval. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#17-level-0-and-level-1-features).

Derived from [16 — Implementation Roadmap](16-implementation-roadmap.md), sections 16.4 (Level 0) and 16.5 (Level 1). Each feature is sized to be delivered by one workstream, and each acceptance criterion is written to be **demonstrable**: someone other than the implementer can check it.

## 17.1 How to read this

| Field | Meaning |
|-------|---------|
| **ID** | `F0.x` = Level 0, `F1.x` = Level 1. Acceptance criteria are `F1.x-ACn` for traceability into GitLab issues. |
| **Workstream** | Owner from [16.12](16-implementation-roadmap.md#1612-suggested-workstreams): Platform, Pipelines, Transfer & CM, High side, Security liaison |
| **Depends on** | Features that must be done (or far enough along) first |
| **Size** | Relative: **S** = a few days to 2 weeks, **M** = 2–6 weeks, **L** = more than 6 weeks, for a small team. Calibrate after the first features. |
| **Benefit** | Why it matters, in one line. Useful for status briefings. |
| **Acceptance criteria** | Given/When/Then for behavior; checklists for preparation work |
| **Demo / evidence** | What gets shown or filed to close the feature |

**Suggested GitLab mapping:** one Epic per level, one Epic or Issue per feature, acceptance criteria as task-list items in the issue, labels `level::0`, `level::1`, and `workstream::<name>`.

## 17.2 Definition of Done (applies to every feature)

A feature is done only when all of these are also true:

- [ ] All acceptance criteria demonstrated to someone outside the implementing workstream
- [ ] Code, config, and scripts committed to GitLab and merged through an MR with at least one reviewer
- [ ] Runbook section written or updated for anything an operator does by hand
- [ ] Any new component, data flow, port, or account noted for the SSP owner (Security liaison workstream)
- [ ] No secrets in repos, CI variables are masked/protected, and service accounts are least-privilege
- [ ] Open issues or deviations recorded as follow-up issues, not left in someone's head

## 17.3 Feature map

### Level 0 — Prepare

| ID | Feature | Workstream | Size | Depends on |
|----|---------|-----------|------|------------|
| F0.1 | Long-lead procurement | Platform | M (calendar time L) | — |
| F0.2 | CONOPS agreed by all parties | Security liaison | M | F0.5 |
| F0.3 | RMF updates and significant-change determinations | Security liaison | M | F0.2 |
| F0.4 | High-side toolchain bootstrap | High side | M | F0.3 (partial) |
| F0.5 | Pilot environment and scope selection | Security liaison | S | — |
| F0.6 | DTA bundle format acceptance | Transfer & CM | S | F0.2 draft |
| F0.7 | Sizing spikes (Satellite export, oc-mirror) | Platform | S | — |
| F0.8 | Separate-channel trust anchor procedure | Transfer & CM | S | F0.2 draft |
| F0.9 | Level 1 decision record | Security liaison | S | F0.1, F0.5, F0.6, F0.7 |

### Level 1 — Controlled Path

| ID | Feature | Workstream | Size | Depends on |
|----|---------|-----------|------|------------|
| F1.1 | Low-side platform foundation | Platform | M | F0.1, F0.9 |
| F1.2 | Controlled egress | Platform | S | F1.1 |
| F1.3 | Intake via merge request | Pipelines | M | F1.1 |
| F1.4 | Shared vetting job templates | Pipelines | M | F1.1 |
| F1.5 | Evidence folder per item | Pipelines | S | F1.4 |
| F1.6 | Report-only policy and severity report | Pipelines | M | F1.4, F1.5 |
| F1.7 | Container image pipeline | Pipelines | M | F1.2, F1.3, F1.4, F1.5 |
| F1.8 | OpenShift content pipeline | Pipelines | L | F1.7 |
| F1.9 | RHEL content pipeline | Pipelines | M | F1.2, F1.3, F1.4, F1.5 |
| F1.10 | SecurityOfficer-1 approval and promotion | Pipelines | M | F1.6, F1.7–F1.9 |
| F1.11 | Transfer manifest signing key and trust anchor delivery | Transfer & CM | S | F0.8 |
| F1.12 | Transfer bundle build | Transfer & CM | M | F1.10, F1.11 |
| F1.13 | Media creation and chain of custody | Transfer & CM | S | F1.12, F0.6 |
| F1.14 | Weekly scanner DB feed | Transfer & CM | S | F0.4, F1.11 |
| F1.15 | High-side receipt verification | High side | M | F0.4, F1.11, F1.12 |
| F1.16 | High-side load into pilot environment | High side | M | F1.15 |
| F1.17 | High-side re-scan and SecurityOfficer-2 approval | High side | M | F1.14, F1.16, F1.6 |
| F1.18 | First end-to-end cycle and Level 1 exit | All | M | All above |

### Level 1 dependency view

```mermaid
flowchart LR
    subgraph L0["Level 0"]
        F01["F0.1 Procurement"]
        F04["F0.4 Toolchain bootstrap"]
        F06["F0.6 DTA format"]
        F08["F0.8 Trust anchor procedure"]
        F09["F0.9 Decision record"]
    end

    subgraph LOW["Level 1 - low side"]
        F11["F1.1 Platform"]
        F12["F1.2 Egress"]
        F13["F1.3 Intake MR"]
        F14["F1.4 Vetting templates"]
        F15["F1.5 Evidence folder"]
        F16["F1.6 Report-only policy"]
        F17["F1.7 Containers"]
        F18["F1.8 OpenShift"]
        F19["F1.9 RHEL"]
        F110["F1.10 SecurityOfficer-1 + promotion"]
    end

    subgraph XFER["Level 1 - transfer"]
        F111["F1.11 Signing key"]
        F112["F1.12 Bundle build"]
        F113["F1.13 Media + custody"]
        F114["F1.14 Weekly DB feed"]
    end

    subgraph HIGH["Level 1 - high side"]
        F115["F1.15 Receipt verify"]
        F116["F1.16 Load to pilot"]
        F117["F1.17 Re-scan + SecurityOfficer-2"]
    end

    F118["F1.18 First end-to-end cycle"]

    F01 --> F11
    F09 --> F11
    F11 --> F12 & F13 & F14
    F14 --> F15 --> F16
    F12 & F13 & F15 --> F17 --> F18
    F12 & F13 & F15 --> F19
    F16 & F17 & F18 & F19 --> F110
    F08 --> F111
    F110 & F111 --> F112 --> F113
    F06 --> F113
    F04 --> F114
    F04 --> F115
    F111 --> F115
    F112 --> F115 --> F116 --> F117
    F114 --> F117
    F113 & F117 --> F118
```

**Critical path:** F0.1 → F1.1 → F1.7 → F1.8 → F1.10 → F1.12 → F1.15 → F1.16 → F1.17 → F1.18. OpenShift (F1.8) is the largest engineering item. Start it as soon as F1.7 proves the image pattern.

**Parallel tracks:** the transfer track (F1.11, F1.13, F1.14) and the high-side receipt work (F1.15) can be built against **mock bundles** while the low-side pipelines are still in progress.

---

## 17.4 Level 0 features

### F0.1 — Long-lead procurement

**Workstream:** Platform · **Size:** M (calendar time L) · **Depends on:** —
**Benefit:** Keeps purchasing lead times from becoming the schedule.

**Description.** Identify, justify, and order the items with long lead times. Where an item won't arrive before Level 1 needs it, define the stopgap.

**Scope.** Nexus Repository Pro (low side, and the pilot environment on the high side); high-side Satellite (for the pilot); Apricorn FIPS 140 drives for monthly + weekly runs; integration lab hardware (needed in Level 2, ordered now); any OCP capacity for vetting runners.

**Acceptance criteria**
- [ ] **F0.1-AC1** A bill of materials lists every item, with quantity, the level that needs it, and the date it's needed.
- [ ] **F0.1-AC2** Every item is ordered, or has a documented decision not to buy plus the alternative.
- [ ] **F0.1-AC3** Every item with an expected arrival later than its need date has a named stopgap recorded in F0.9. Examples: Nexus Community Edition for the pilot if it fits the limits; a Satellite syncable export served over HTTP instead of a high-side Satellite.
- [ ] **F0.1-AC4** Drive inventory covers at least 3 months of monthly + weekly runs, given that drives entering the high side don't come back.

**Demo / evidence:** BOM with order status; stopgap list.

---

### F0.2 — CONOPS agreed by all parties

**Workstream:** Security liaison · **Size:** M · **Depends on:** F0.5
**Benefit:** Everyone who touches the media or approves content agrees on the process *before* the first bundle exists.

**Description.** A short concept-of-operations document (target: under 15 pages) describing the Level 1 process: intake, vetting, SecurityOfficer-1 approval, bundle build, media creation, custody, receipt, re-scan, SecurityOfficer-2 approval, and load into the pilot. Docs 02, 06, and 16.5 supply most of the content.

**Acceptance criteria**
- [ ] **F0.2-AC1** The CONOPS defines each role (Admin, Second admin, SecurityOfficer-1, CM builder, CM verifier, Security custodian, DTA, SA/installer, SecurityOfficer-2), what each one does, and **what each one must never do** (e.g., CM builder can't also be CM verifier for the same bundle).
- [ ] **F0.2-AC2** It includes the transfer form fields: bundle ID, drive serial, root digest (SHA-384), CM builder, CM verifier, date/time, custody handoffs.
- [ ] **F0.2-AC3** It states what happens on every failure: receipt verification fails, malware found, SecurityOfficer rejects, media lost or damaged.
- [ ] **F0.2-AC4** It states the emergency path for Level 1: same steps, out-of-cycle media, SecurityOfficer approval always required.
- [ ] **F0.2-AC5** It's signed off by SecurityOfficer-1, SecurityOfficer-2, the DTA (or security office), and the CM lead.

**Demo / evidence:** Signed CONOPS in the docs repo.

---

### F0.3 — RMF updates and significant-change determinations

**Workstream:** Security liaison · **Size:** M · **Depends on:** F0.2
**Benefit:** New tools and data flows are authorized before they're used, so Level 1 can't be halted for being unauthorized.

**Acceptance criteria**
- [ ] **F0.3-AC1** A component list for each boundary (AuthorizingBody-1, AuthorizingBody-2) names every new component Level 1 introduces: Nexus, GitLab projects/runners, Grype, Trivy, Syft, ClamAV, ORAS, cosign, the report script, the receipt script.
- [ ] **F0.3-AC2** Each AuthorizingBody (or their delegate) has issued a significant-change determination for Level 1, in writing.
- [ ] **F0.3-AC3** SSP updates needed for Level 1 are drafted (data flows, system components, ports/protocols, interconnections) and submitted per each AuthorizingBody's process.
- [ ] **F0.3-AC4** The high-side software approval request for the toolchain (input to F0.4) has been submitted.

**Demo / evidence:** Determinations on file; SSP change tickets.

---

### F0.4 — High-side toolchain bootstrap

**Workstream:** High side · **Size:** M · **Depends on:** F0.3 (approval request submitted)
**Benefit:** Breaks the chicken-and-egg problem. The tools that will vet content on the high side have to cross the existing way first.

**Description.** Bring Grype, Trivy, Syft, ClamAV (if not already present), cosign, ORAS, skopeo, oc-mirror, and the receipt-script runtime to the high side using **today's** approved transfer process. Install them where the pilot's receipt and re-scan will run.

**Acceptance criteria**
- [ ] **F0.4-AC1** Every tool's version and SHA-256 is recorded on the low side before transfer and verified on the high side after.
- [ ] **F0.4-AC2** Every tool is approved for use on the high side per AuthorizingBody-2's software approval process.
- [ ] **F0.4-AC3** On the high-side host, `grype version`, `trivy --version`, `syft version`, `cosign version`, `oras version`, `skopeo --version`, and `oc-mirror version` run without network access.
- [ ] **F0.4-AC4** Grype and Trivy each complete an **offline** scan of a test image using a manually loaded DB. This proves the offline DB import works before F1.14 depends on it.
- [ ] **F0.4-AC5** The toolchain versions are recorded as a baseline, and the process for updating them is noted (after Level 1, toolchain updates travel through the new path like any other content).

**Demo / evidence:** Offline scan output on the high side; version/hash list.

---

### F0.5 — Pilot environment and scope selection

**Workstream:** Security liaison · **Size:** S · **Depends on:** —
**Benefit:** Narrows Level 1 to something finishable.

**Acceptance criteria**
- [ ] **F0.5-AC1** One high-side environment is named as the pilot, with a stated reason (e.g., the most OCP-heavy, a cooperative site, or a near-term CS release).
- [ ] **F0.5-AC2** The pilot content list is written down: which RHEL majors, which OCP version and operators, and which container images. It's the seed for the first intake MRs.
- [ ] **F0.5-AC3** For the pilot's in-scope content, the current (legacy) path is documented, so you can prove later that it was replaced.
- [ ] **F0.5-AC4** The pilot site's SAs and SecurityOfficer-2 have agreed to participate.
- [ ] **F0.5-AC5** The target date is tied to a real monthly transfer.

**Demo / evidence:** Pilot scope page in the docs repo.

---

### F0.6 — DTA bundle format acceptance

**Workstream:** Transfer & CM · **Size:** S · **Depends on:** F0.2 draft
**Benefit:** Settles the file-type question (doc 14, R5) before any tooling is built around a format the DTA might reject.

**Description.** Build a **mock bundle** by hand that has the Level 1 layout: `TRANSFER-MANIFEST.json`, `.sig`, `README.txt`, a small OCI layout or `oci.tar`, a small Satellite export, an oc-mirror archive, and `evidence/` folders. Walk it through the DTA/security office.

**Acceptance criteria**
- [ ] **F0.6-AC1** The DTA has seen the mock bundle on an Apricorn drive and gone through it with you.
- [ ] **F0.6-AC2** The DTA has stated in writing which forms are acceptable: OCI layout directory vs single tar; nested archives; extension-less files; JSON/Markdown/HTML reports.
- [ ] **F0.6-AC3** Any file-type or structure constraints are recorded in F0.9 and reflected in the F1.12 bundle specification.
- [ ] **F0.6-AC4** The DTA's scanning tools can process the mock bundle, or an agreed alternative is documented (e.g., low-side pre-scan + signed manifest accepted).

**Demo / evidence:** DTA written acceptance; constraints list.

---

### F0.7 — Sizing spikes

**Workstream:** Platform · **Size:** S · **Depends on:** —
**Benefit:** Real numbers for media capacity, transfer time, and storage, instead of guesses.

**Acceptance criteria**
- [ ] **F0.7-AC1** A full Satellite export of one content view version for each RHEL major in pilot scope is measured: size, and time to export.
- [ ] **F0.7-AC2** An incremental export after a simulated month is measured.
- [ ] **F0.7-AC3** oc-mirror mirror-to-disk with the pilot's curated ImageSetConfiguration is measured: archive size, image count, time.
- [ ] **F0.7-AC4** Grype and Trivy scan time is measured for 10 representative images. Used to size runners.
- [ ] **F0.7-AC5** The results produce: storage sizing for Nexus and Satellite, drive count per monthly run, and estimated pipeline duration per monthly cycle.

**Demo / evidence:** Sizing worksheet.

---

### F0.8 — Separate-channel trust anchor procedure

**Workstream:** Transfer & CM · **Size:** S · **Depends on:** F0.2 draft
**Benefit:** The high side can trust the manifest signature, because the key that verifies it didn't arrive on the media it verifies.

**Acceptance criteria**
- [ ] **F0.8-AC1** A written procedure names the key custodian on each side, the media used for the key delivery (separate from content media), and who carries it. The carrier must not be the CM builder of content bundles.
- [ ] **F0.8-AC2** The procedure requires a **two-person fingerprint check** on the high side against a fingerprint record that travels separately from the key itself (e.g., on the signed key-ceremony form held by Security).
- [ ] **F0.8-AC3** The procedure covers rotation and compromise: how a new key is delivered, and how an old key is removed from the high-side trust store.
- [ ] **F0.8-AC4** Signed off by SecurityOfficer-1 and SecurityOfficer-2.

**Demo / evidence:** Signed procedure.

---

### F0.9 — Level 1 decision record

**Workstream:** Security liaison · **Size:** S · **Depends on:** F0.1, F0.5, F0.6, F0.7
**Benefit:** Engineering starts with the open choices closed.

**Acceptance criteria**

Each decision below is recorded with the choice, the reason, and who decided:

- [ ] **F0.9-AC1** Nexus edition for the pilot: Pro, or Community Edition as a stopgap, with the F0.7 sizing showing the pilot fits CE limits
- [ ] **F0.9-AC2** High-side RHEL content: Satellite import, or the syncable-export-over-HTTP stopgap
- [ ] **F0.9-AC3** Manifest signing tool: cosign `sign-blob` or GPG (recommendation: cosign, which carries forward to L4)
- [ ] **F0.9-AC4** Bundle format, per F0.6 (OCI layout directory vs `oci.tar`)
- [ ] **F0.9-AC5** Where evidence folders are stored on each side (recommendation: Nexus raw repos `evidence-quarantine` and `evidence-trusted`)
- [ ] **F0.9-AC6** Runner placement: which OCP namespaces/clusters host ingest (Z1) vs vetting (Z2) runners
- [ ] **F0.9-AC7** Whether the pilot uses hub-and-spoke later (doc 14, Q1), or an explicit "deferred to Level 3"

**Demo / evidence:** Decision log in the docs repo (one short ADR per decision is fine).

### Level 0 exit

Level 0 is complete when F0.1–F0.9 meet their acceptance criteria. At minimum:
- [ ] Licenses ordered, or stopgaps chosen
- [ ] CONOPS signed
- [ ] Toolchain on the high side and proven offline
- [ ] Pilot chosen
- [ ] DTA has accepted the bundle format

---

## 17.5 Level 1 features

### F1.1 — Low-side platform foundation

**Workstream:** Platform · **Size:** M · **Depends on:** F0.1, F0.9
**Benefit:** A place for content to land that separates "not yet vetted" from "approved."

**Description.** Stand up Nexus with separate quarantine and trusted repos, the GitLab projects, and runners in the right zones.

**Scope**
- Nexus repos: `docker-quarantine`, `docker-trusted`, `raw-evidence-quarantine`, `raw-evidence-trusted`, and (for later) `raw-quarantine`, `raw-trusted`.
- Separate blob stores for quarantine and trusted.
- Roles: `pipeline-ingest` (write quarantine only), `pipeline-promote` (read quarantine, write trusted), `consumer` (read trusted only), `SecurityOfficer-read` (read all, write none).
- Satellite: lifecycle environments `Library` → `Trusted` for pilot content views.
- GitLab projects: `intake`, `vetting-templates`, `policy-report`, `transfer`, `runbooks`.
- GitLab runners: an `ingest` runner (Z1, the only one with egress), and `vetting` runners (Z2, no egress).

**Acceptance criteria**
- [ ] **F1.1-AC1** *Given* the `consumer` role, *when* it tries to pull any image from `docker-quarantine`, *then* access is denied.
- [ ] **F1.1-AC2** *Given* the `pipeline-ingest` role, *when* it tries to push to `docker-trusted`, *then* access is denied.
- [ ] **F1.1-AC3** No group repository includes a quarantine repo.
- [ ] **F1.1-AC4** Quarantine and trusted repos use different blob stores.
- [ ] **F1.1-AC5** Satellite has a `Trusted` lifecycle environment, and only the promotion service account can promote content view versions into it.
- [ ] **F1.1-AC6** GitLab projects exist with protected default branches. `policy-report` requires an SecurityOfficer-group approval on MRs.
- [ ] **F1.1-AC7** The `vetting` runners can't reach the internet: a test job running `curl https://example.com` fails.
- [ ] **F1.1-AC8** Nexus and GitLab audit logs are enabled and retained.

**Demo / evidence:** Live negative tests (AC1, AC2, AC7); role/permission export.

---

### F1.2 — Controlled egress

**Workstream:** Platform · **Size:** S · **Depends on:** F1.1
**Benefit:** Content can only come from approved sources, by one path.

**Description.** An egress proxy with a domain allowlist. The ingest runner and Satellite are its only clients.

**Acceptance criteria**
- [ ] **F1.2-AC1** The allowlist is a file in GitLab, and changes to it need an SecurityOfficer-group MR approval.
- [ ] **F1.2-AC2** The initial allowlist covers only the pilot sources: Red Hat CDN, `registry.redhat.io`, `quay.io`, `registry.access.redhat.com`, plus the specific registries named in F0.5 (e.g., `registry1.dso.mil`).
- [ ] **F1.2-AC3** *Given* the ingest runner, *when* a job requests a non-allowlisted domain, *then* the proxy denies it and logs the attempt.
- [ ] **F1.2-AC4** *Given* any low-side host other than the ingest runner and Satellite, *when* it tries to reach an allowlisted domain directly, *then* it's blocked. The proxy isn't a general internet path.
- [ ] **F1.2-AC5** Proxy logs (allowed and denied) are retained and reviewable by the SecurityOfficer.

**Demo / evidence:** Allowed vs denied request demo; proxy log sample.

---

### F1.3 — Intake via merge request

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.1
**Benefit:** Every item that enters is requested, reviewed by a second person, and pinned to an exact version. That gives you a record of who asked for what.

**Description.** Admins add entries to YAML files in the `intake` project. A schema check runs on every MR. Merge requires a second admin's approval. Merging to the default branch triggers ingest for the new or changed entries only.

**Intake entry (Level 1 fields)**

```yaml
- id: <unique id>
  class: container-image | ocp-imageset | rhel-cv
  source: <registry/repo or CDN repo set>
  digest: sha256:...          # container-image: required
  version: ...                # rhel-cv / ocp-imageset: required
  imageset_config: path.yaml  # ocp-imageset only
  requested_by: <user>
  justification: <one line>
  baselines: [<pilot baseline>]
```

**Acceptance criteria**
- [ ] **F1.3-AC1** *Given* a container-image entry with a tag but no digest, *when* the MR pipeline runs, *then* validation fails with a message naming the entry.
- [ ] **F1.3-AC2** *Given* an entry whose `source` host isn't on the F1.2 allowlist, *when* the MR pipeline runs, *then* validation fails.
- [ ] **F1.3-AC3** *Given* an entry missing a required field, *when* the MR pipeline runs, *then* validation fails and names the field.
- [ ] **F1.3-AC4** *Given* a valid MR, *when* its author tries to merge without a second admin's approval, *then* GitLab blocks the merge. Self-approval isn't allowed.
- [ ] **F1.3-AC5** *Given* a merged MR that adds 3 entries, *when* the ingest pipeline runs, *then* only those 3 entries are fetched.
- [ ] **F1.3-AC6** Each ingested item's `intake.json` evidence (F1.5) records the MR URL, author, approver, and merge time.
- [ ] **F1.3-AC7** An MR template guides admins to the required fields and the justification line.

**Demo / evidence:** Rejected MR examples for AC1–AC4; a successful run for AC5.

---

### F1.4 — Shared vetting job templates

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.1
**Benefit:** Every content pipeline scans the same way, and the version of every tool and database is recorded.

**Description.** Reusable GitLab CI templates (`include:`) in the `vetting-templates` project. They run on `vetting` runners only.

| Template | Input | Output |
|----------|-------|--------|
| `.sbom-syft` | image ref by digest, or a directory | `sbom.cdx.json` (CycloneDX JSON) |
| `.scan-grype` | SBOM or image | `grype.json` |
| `.scan-trivy` | image or directory | `trivy.json` |
| `.av-clamav` | unpacked image rootfs or directory | `clamav.txt` |
| `.rpm-sigcheck` | directory of RPMs | `rpm-sigcheck.txt` |
| `.tool-versions` | — | `tools.json` (tool versions + DB versions/build times) |

**Acceptance criteria**
- [ ] **F1.4-AC1** Each template runs on a known test image and produces its output file.
- [ ] **F1.4-AC2** `tools.json` records the Syft, Grype, Trivy, and ClamAV versions, the **Grype DB build time**, the **Trivy DB version/updated-at**, and the **ClamAV signature version**.
- [ ] **F1.4-AC3** Scanners run **offline** on vetting runners (no egress). DBs come from an internal mirror refreshed by a scheduled job on the ingest runner.
- [ ] **F1.4-AC4** *Given* the EICAR test file inside a test image, *when* `.av-clamav` runs, *then* it reports the detection and the job is marked failed.
- [ ] **F1.4-AC5** *Given* a directory containing one unsigned RPM, *when* `.rpm-sigcheck` runs with the Red Hat GPG keys, *then* it reports that RPM and fails.
- [ ] **F1.4-AC6** Template versions are tagged. Content pipelines pin a template tag, so changing a template doesn't silently change past runs.
- [ ] **F1.4-AC7** Syft, Grype, and Trivy results identify the image by **digest**, not tag.

**Demo / evidence:** Test-image run with all outputs; EICAR and unsigned-RPM negative tests.

---

### F1.5 — Evidence folder per item

**Workstream:** Pipelines · **Size:** S · **Depends on:** F1.4
**Benefit:** Every item's evidence lives in one predictable place keyed by its hash. It travels with the item, and later converts to signed attestations mechanically.

**Layout**

```text
evidence/
├── items/
│   └── sha256-<hex>/              # one per container image (incl. OCP images)
│       ├── intake.json
│       ├── tools.json
│       ├── sbom.cdx.json
│       ├── grype.json
│       ├── trivy.json
│       ├── clamav.txt
│       └── summary.md             # F1.6
└── sets/
    └── <set-id>/                  # one per content set: rhel-cv or ocp-imageset
        ├── intake.json
        ├── inventory.json         # every package/image in the set with its digest
        ├── tools.json
        ├── rpm-sigcheck.txt       # rhel-cv
        ├── clamav.txt
        ├── members.txt            # ocp-imageset: list of items/sha256-* folders
        └── summary.md
```

`<set-id>` format: `rhel9-base-v2026.11`, `ocp-4.20.x-pilot-2026.11`.

**Acceptance criteria**
- [ ] **F1.5-AC1** Folder names are derived from the content digest (`sha256-<hex>`) or the set ID. Never from tags or filenames.
- [ ] **F1.5-AC2** *Given* an image that already has an evidence folder, *when* it's re-scanned, *then* the new results are stored with a timestamped suffix and the originals are kept.
- [ ] **F1.5-AC3** Evidence is written to `raw-evidence-quarantine` and copied to `raw-evidence-trusted` on promotion (F1.10).
- [ ] **F1.5-AC4** `inventory.json` for a set lists every member with its digest (RPM SHA-256 from repodata; image digest for OCP).
- [ ] **F1.5-AC5** A JSON Schema for `intake.json`, `tools.json`, and `inventory.json` is committed, and the pipeline validates against it.
- [ ] **F1.5-AC6** Given only a digest, an SecurityOfficer can find that item's complete evidence in Nexus in under a minute.

**Demo / evidence:** Browse to an item's evidence by digest; schema validation run.

---

### F1.6 — Report-only policy and severity report

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.4, F1.5
**Benefit:** SecurityOfficers get the same report every time, built from the same rules. You collect calibration data for the enforced policy in Level 4.

**Rules (report-only in Level 1: they flag, they never block)**

| Rule | Result |
|------|--------|
| Any Critical | **FLAG** |
| High with a fix available | **FLAG** |
| Any CVE on CISA KEV (Grype KEV field) | **FLAG** |
| High without a fix | DOCUMENT |
| Medium / Low / Negligible / Unknown | DOCUMENT |
| Malware detected, or RPM signature failure | **FAIL**. The F1.4 job already failed; the report shows it. |

Severity is the **higher** of Grype's and Trivy's for the same CVE and component.

**Acceptance criteria**
- [ ] **F1.6-AC1** *Given* Grype and Trivy JSON for an item, *when* the report script runs, *then* `summary.md` lists counts by severity and by fix state, and lists every FLAG finding with its CVE, component, installed version, fixed version, severity, KEV status, and which scanner(s) found it.
- [ ] **F1.6-AC2** *Given* Grype reports a CVE as High and Trivy reports it as Critical, *when* the report runs, *then* the finding is reported once, as Critical.
- [ ] **F1.6-AC3** *Given* a finding found by only one scanner, *when* the report runs, *then* it's included and marked with which scanner found it.
- [ ] **F1.6-AC4** A **transfer-level report** (`transfer-summary.md`, plus an HTML rendering) aggregates every item and set in a candidate transfer: totals, all FLAG items, all FAIL items, and the tool/DB versions used.
- [ ] **F1.6-AC5** The rules live in a config file in the `policy-report` project. Changes need an SecurityOfficer-group approval (F1.1-AC6). The report states the config version it used.
- [ ] **F1.6-AC6** The same script runs on the high side with AuthorizingBody-2's own config file (F1.17).
- [ ] **F1.6-AC7** A known-answer test passes: a fixture with a predetermined set of findings produces the expected FLAG/DOCUMENT counts.
- [ ] **F1.6-AC8** Report-only is explicit: nothing in Level 1 blocks promotion based on FLAG results. The SecurityOfficer decides.

**Demo / evidence:** Report for a real image; known-answer test; SecurityOfficer walkthrough of a transfer report.

---

### F1.7 — Container image pipeline

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.2, F1.3, F1.4, F1.5
**Benefit:** Container images reach quarantine by exact digest, scanned, with evidence. It's also the pattern the OpenShift pipeline reuses.

**Acceptance criteria**
- [ ] **F1.7-AC1** *Given* a merged intake entry of class `container-image`, *when* ingest runs, *then* `skopeo copy --all` copies the image by digest into `docker-quarantine`, multi-arch indexes included.
- [ ] **F1.7-AC2** *Given* the copied image, *then* its digest in quarantine equals the digest in the intake entry. If they differ, the job fails.
- [ ] **F1.7-AC3** For each image (and each platform image in a multi-arch index that's in scope, e.g., `linux/amd64`), the F1.4 templates run, and an evidence folder per F1.5 is produced.
- [ ] **F1.7-AC4** The pipeline re-runs idempotently. Re-running the same intake entry doesn't duplicate images or overwrite evidence (F1.5-AC2).
- [ ] **F1.7-AC5** *Given* an image whose upstream digest no longer exists, *when* ingest runs, *then* the job fails clearly and nothing is written to quarantine.
- [ ] **F1.7-AC6** At least 10 pilot images processed end to end into quarantine with complete evidence.

**Demo / evidence:** Pipeline run for pilot images; evidence folders in Nexus.

---

### F1.8 — OpenShift content pipeline

**Workstream:** Pipelines · **Size:** L · **Depends on:** F1.7
**Benefit:** The OCP release and curated operators arrive by the Red Hat-supported route, scanned image by image.

**Acceptance criteria**
- [ ] **F1.8-AC1** The pilot's `ImageSetConfiguration` lives in the `intake` project and goes through the same MR + second-admin approval as other intake (F1.3).
- [ ] **F1.8-AC2** *Given* a merged ImageSetConfiguration change, *when* ingest runs, *then* oc-mirror v2 mirror-to-disk produces an archive on the ingest runner, and disk-to-mirror pushes it into `docker-quarantine` under an `ocp/` path.
- [ ] **F1.8-AC3** Every image in the archive gets an `items/sha256-*` evidence folder (reusing F1.7), and the archive gets a `sets/ocp-*` folder with `inventory.json` and `members.txt`.
- [ ] **F1.8-AC4** The resources oc-mirror generates (`ImageDigestMirrorSet`, `ImageTagMirrorSet`, `CatalogSource`/`ClusterCatalog`, release signature ConfigMaps) are stored in the set's evidence folder and carried in the bundle.
- [ ] **F1.8-AC5** The archive that was loaded into quarantine is the archive that gets transferred. A check confirms that every image digest in the archive has an evidence folder.
- [ ] **F1.8-AC6** Operator selection is curated. The archive size is within ±25% of the F0.7 spike estimate, or the difference is explained.
- [ ] **F1.8-AC7** A pilot-sized test cluster (or the integration lab, if available) installs or updates from **trusted** content only, with no internet access, using the generated mirror resources. This proves the mirrored set is usable before it goes high.

**Demo / evidence:** oc-mirror run; per-image evidence count matches image count; disconnected install/update in the lab.

---

### F1.9 — RHEL content pipeline

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.2, F1.3, F1.4, F1.5
**Benefit:** Full RHEL repos in dated, frozen baselines, with signature checks on every package.

**Acceptance criteria**
- [ ] **F1.9-AC1** For each RHEL major in pilot scope, a content view version is published monthly from Satellite's `Library`. The CV/version is requested by an intake entry of class `rhel-cv`.
- [ ] **F1.9-AC2** *Given* a published CV version, *when* vetting runs, *then* the export is produced in the format chosen in F0.9 (importable, or syncable for the stopgap), and `inventory.json` lists every RPM with its SHA-256.
- [ ] **F1.9-AC3** `.rpm-sigcheck` verifies **every** RPM in the export against the Red Hat GPG keys pinned in the vetting image. Any failure fails the set.
- [ ] **F1.9-AC4** ClamAV scans the export.
- [ ] **F1.9-AC5** No Grype/Trivy scan is run against the repo itself. The set's `summary.md` states: "Vulnerability assessment of RHEL content is performed on reference builds (Level 2)." The gap is visible, not silent.
- [ ] **F1.9-AC6** An **errata delta** (RHSAs/RHBAs/RHEAs new since the previous CV version) is generated and included in `summary.md`. SecurityOfficers get a "what this month adds" view at Level 1 even without reference builds.
- [ ] **F1.9-AC7** Export size and duration are recorded and compared to F0.7.

**Demo / evidence:** CV export with inventory; signature check report; errata delta.

---

### F1.10 — SecurityOfficer-1 approval and promotion

**Workstream:** Pipelines · **Size:** M · **Depends on:** F1.6, F1.7–F1.9
**Benefit:** Nothing reaches trusted without an SecurityOfficer-1 decision, and that decision is recorded with the evidence.

**Description.** Level 1 approves at the **transfer-candidate** level. The pipeline opens a "transfer candidate" MR in the `transfer` project containing the list of items and sets plus the transfer report (F1.6-AC4). SecurityOfficer-1 reviews the report and approves (or not) the MR. On merge, the promotion job runs.

**Acceptance criteria**
- [ ] **F1.10-AC1** *Given* a set of vetted items, *when* the candidate is created, *then* an MR is opened containing `candidate.yaml` (every item digest and set ID) and the transfer report.
- [ ] **F1.10-AC2** The candidate MR can't be merged without approval from a member of the SecurityOfficer-1 group. The approval is visible in the MR and the GitLab audit log.
- [ ] **F1.10-AC3** *Given* an item whose F1.4 jobs FAILED (malware, RPM signature), *when* the candidate is created, *then* that item is excluded automatically and listed as excluded in the report.
- [ ] **F1.10-AC4** SecurityOfficer-1 can remove individual items from the candidate before approving (by MR edit or comment-driven removal). Removed items aren't promoted.
- [ ] **F1.10-AC5** *Given* a merged candidate MR, *when* the promotion job runs, *then* each image is copied **by digest** from `docker-quarantine` to `docker-trusted`, each RHEL CV version is promoted to `Trusted`, and each evidence folder is copied to `raw-evidence-trusted`.
- [ ] **F1.10-AC6** An `approval.json` is written to each promoted item's evidence folder: candidate MR URL, approver identity, approval time, report version.
- [ ] **F1.10-AC7** Promotion uses only the `pipeline-promote` service account. No human has write access to trusted repos in normal operation.
- [ ] **F1.10-AC8** Items rejected by SecurityOfficer-1 are deleted from quarantine after a configurable hold (default 30 days). Their evidence folders move to an `evidence-rejected` area and are kept for 1 year.

**Demo / evidence:** Candidate MR with SecurityOfficer approval; promoted digests in trusted; `approval.json`.

---

### F1.11 — Transfer manifest signing key and trust anchor delivery

**Workstream:** Transfer & CM · **Size:** S · **Depends on:** F0.8
**Benefit:** The high side can verify that a bundle came from the low-side CM process, unchanged.

**Acceptance criteria**
- [ ] **F1.11-AC1** One signing key pair (ECDSA P-384, tool per F0.9) is generated, with the generation recorded: who, when, witnesses, fingerprint.
- [ ] **F1.11-AC2** The private key is usable only from the media build station by CM. It's stored encrypted, with the passphrase held by CM, and not in GitLab CI variables.
- [ ] **F1.11-AC3** The public key and its fingerprint are delivered to the high side per the F0.8 procedure, and installed in the receipt station's trust store after the two-person fingerprint check.
- [ ] **F1.11-AC4** A test blob signed on the low side verifies on the high side with the installed key. A blob signed with any other key fails.
- [ ] **F1.11-AC5** A rotation date (default 1 year) is recorded.

**Demo / evidence:** Key ceremony record; high-side verification of the test blob.

---

### F1.12 — Transfer bundle build

**Workstream:** Transfer & CM · **Size:** M · **Depends on:** F1.10, F1.11
**Benefit:** A self-verifying bundle built only from approved content, the same way every time.

**Bundle layout** (adjusted by F0.6 constraints)

```text
XFER-<YYYY>-<MM>-M<nn>/
├── TRANSFER-MANIFEST.json
├── TRANSFER-MANIFEST.json.sig
├── README.txt
├── oci/  (or oci.tar)        # container images, as OCI layout
├── ocp/                      # oc-mirror archive + generated resources
├── satellite/                # CV exports
└── evidence/                 # items/ and sets/ for everything in the bundle, + transfer report
```

**`TRANSFER-MANIFEST.json`** contains the bundle ID, creation time, the source candidate MR URL, CM builder identity, and a list of every file (relative path, size, SHA-384).

**Acceptance criteria**
- [ ] **F1.12-AC1** The bundle is built by a script on the media build station from the **merged candidate** (F1.10) only. It pulls from trusted repos only, never from quarantine.
- [ ] **F1.12-AC2** *Given* a candidate that lists a digest not present in trusted, *when* the build runs, *then* it fails and names the digest.
- [ ] **F1.12-AC3** Every file in the bundle appears in `TRANSFER-MANIFEST.json` with its SHA-384, and nothing in the manifest is missing from the bundle.
- [ ] **F1.12-AC4** The manifest is signed with the F1.11 key, producing `TRANSFER-MANIFEST.json.sig`.
- [ ] **F1.12-AC5** The script prints the **root digest** (SHA-384 of `TRANSFER-MANIFEST.json`) for the transfer form.
- [ ] **F1.12-AC6** `README.txt` gives a plain-language summary for the DTA: bundle ID, contents by type, sizes, the root digest, and how to verify.
- [ ] **F1.12-AC7** Building the same candidate twice produces identical file hashes for the content and evidence (only manifest timestamps may differ). Reproducible builds help troubleshooting.
- [ ] **F1.12-AC8** The bundle format conforms to the DTA constraints recorded in F0.6.

**Demo / evidence:** Built bundle; manifest; root digest; reproducibility check.

---

### F1.13 — Media creation and chain of custody

**Workstream:** Transfer & CM · **Size:** S · **Depends on:** F1.12, F0.6
**Benefit:** The physical handling is two-person and logged at every handoff, and the transfer form carries a check that doesn't depend on any key.

**Acceptance criteria**
- [ ] **F1.13-AC1** The CM builder writes the bundle to an Apricorn drive in read/write mode.
- [ ] **F1.13-AC2** A **different** CM member (the verifier) re-hashes the drive contents against the manifest, verifies the signature, and recomputes the root digest, using a separate verification script.
- [ ] **F1.13-AC3** The verifier records on the transfer form: drive serial, bundle ID, root digest, both CM names, date/time.
- [ ] **F1.13-AC4** CM sets the drive read-only (CM PIN) only after verification passes.
- [ ] **F1.13-AC5** Every handoff (CM → Security → DTA) is logged with names, date/time, and drive serial.
- [ ] **F1.13-AC6** *Given* a verification failure, *then* the drive isn't set read-only or released. It's wiped and rebuilt, and the failure is logged.
- [ ] **F1.13-AC7** The process is in the runbook, and a CM member who didn't write it has performed it once successfully.

**Demo / evidence:** Completed transfer form + custody log for a real or dry-run bundle.

---

### F1.14 — Weekly scanner DB feed

**Workstream:** Transfer & CM · **Size:** S · **Depends on:** F0.4, F1.11
**Benefit:** High-side re-scans use databases at most about a week old, on the same media run you already do for AV and Tenable.

**Acceptance criteria**
- [ ] **F1.14-AC1** A scheduled low-side job (on the ingest runner) downloads the current Grype DB archive and the Trivy DB (and Trivy Java DB if Java content is in scope), and records their versions and build times.
- [ ] **F1.14-AC2** The feed is packaged with its own `TRANSFER-MANIFEST.json` + signature (same F1.11 key), and added to the existing weekly AV/Tenable media run.
- [ ] **F1.14-AC3** On the high side, receipt verification (F1.15) is applied to the feed bundle as well.
- [ ] **F1.14-AC4** After import, `grype db status` and Trivy's DB metadata on the high side show the build times recorded on the low side.
- [ ] **F1.14-AC5** *Given* a feed older than 14 days, *when* a high-side re-scan runs, *then* the report warns prominently that the DB is stale.

**Demo / evidence:** Two consecutive weekly feeds imported; DB status output.

---

### F1.15 — High-side receipt verification

**Workstream:** High side · **Size:** M · **Depends on:** F0.4, F1.11, F1.12
**Benefit:** Tampering or corruption is caught before anything touches the pilot environment.

**Description.** A receipt script, run on a standalone high-side machine, verifies the bundle using only the pre-installed trust store and the transfer form.

**Acceptance criteria**
- [ ] **F1.15-AC1** *Given* an unmodified bundle and the correct root digest from the form, *when* the receipt script runs, *then* it reports PASS and writes `receipt.json` (bundle ID, root digest, verifier, time, result).
- [ ] **F1.15-AC2** *Given* a bundle with **one byte changed in any file**, *then* the script reports FAIL and names the file.
- [ ] **F1.15-AC3** *Given* a bundle with an **extra file** not in the manifest, *then* FAIL, naming the file.
- [ ] **F1.15-AC4** *Given* a bundle with a **missing file**, *then* FAIL, naming the file.
- [ ] **F1.15-AC5** *Given* a manifest signed with a key **not** in the trust store, *then* FAIL.
- [ ] **F1.15-AC6** *Given* a modified manifest (with any signature), *then* FAIL.
- [ ] **F1.15-AC7** *Given* a root digest on the form that doesn't match, *then* FAIL, even if the signature is valid.
- [ ] **F1.15-AC8** On any FAIL, nothing is loaded. The runbook says to quarantine the media and notify Security and SecurityOfficer-2.
- [ ] **F1.15-AC9** The receipt script is itself version-controlled, and its hash is recorded in each `receipt.json`.

**Demo / evidence:** **Tamper test suite** (AC2–AC7) run against a mock bundle in front of SecurityOfficer-2. This is a Level 1 exit criterion.

---

### F1.16 — High-side load into pilot environment

**Workstream:** High side · **Size:** M · **Depends on:** F1.15
**Benefit:** Verified content becomes usable in the pilot, and only from its own local repositories.

**Description.** At Level 1, the pilot environment plays the role of the high-side quarantine and trusted zones (no hub yet; doc 07 option B for one environment). Use separate quarantine and trusted repos in the pilot's Nexus.

**Acceptance criteria**
- [ ] **F1.16-AC1** Container images load from the bundle into the pilot's `docker-quarantine` (via `oras copy` or `skopeo` from the OCI layout), and their digests match the manifest/evidence.
- [ ] **F1.16-AC2** The OCP archive loads via oc-mirror disk-to-mirror into the pilot's `docker-quarantine` under `ocp/`.
- [ ] **F1.16-AC3** RHEL content loads by the method chosen in F0.9: Satellite import into a quarantine lifecycle environment, or a syncable export into a quarantine HTTP path.
- [ ] **F1.16-AC4** Low-side evidence folders load into the pilot's `raw-evidence-quarantine`, unchanged.
- [ ] **F1.16-AC5** Pilot consumers (OCP cluster, RHEL hosts) point **only** at the pilot's **trusted** repos. Pulls from quarantine are denied (same role tests as F1.1-AC1).
- [ ] **F1.16-AC6** Loading is scripted and in the runbook; an SA who didn't write it has done it once.

**Demo / evidence:** Loaded content with matching digests; consumer access test.

---

### F1.17 — High-side re-scan and SecurityOfficer-2 approval

**Workstream:** High side · **Size:** M · **Depends on:** F1.14, F1.16, F1.6
**Benefit:** AuthorizingBody-2 gets its own scanning evidence from its own databases, and its own approval decision.

**Acceptance criteria**
- [ ] **F1.17-AC1** For every item and set loaded in F1.16, the high side re-runs: Grype + Trivy (latest imported weekly DB), ClamAV (high-side signatures), and `rpm -K` for RHEL sets.
- [ ] **F1.17-AC2** High-side results are written **next to** the low-side evidence in each folder, under a `high/` subfolder. Low-side files are never modified.
- [ ] **F1.17-AC3** The F1.6 report script runs with **AuthorizingBody-2's config file** and produces a high-side transfer report, which also shows the **delta** from the low-side report (new findings from fresher DBs, resolved findings).
- [ ] **F1.17-AC4** SecurityOfficer-2 records an approval decision for the transfer (in high-side GitLab if available, otherwise a signed form). Items can be removed before approval.
- [ ] **F1.17-AC5** On approval, content is promoted from the pilot's quarantine to trusted by digest (same pattern as F1.10), and an `approval-high.json` is written to each evidence folder.
- [ ] **F1.17-AC6** Items SecurityOfficer-2 rejects are not promoted, and they're recorded in the high-side report.

**Demo / evidence:** High-side report with delta; SecurityOfficer-2 approval record; promoted content in pilot trusted.

---

### F1.18 — First end-to-end cycle and Level 1 exit

**Workstream:** All · **Size:** M · **Depends on:** all above
**Benefit:** Proves the path works on a real monthly transfer. That's the win to show leadership.

**Acceptance criteria (= Level 1 exit criteria from [16.5](16-implementation-roadmap.md#165-level-1--controlled-path-increment-1))**
- [ ] **F1.18-AC1** One full monthly cycle completed, from intake MR to approved content in pilot trusted, for RHEL + OCP + container images.
- [ ] **F1.18-AC2** **100%** of in-scope Linux/OCP/container content that the pilot received that month came through this path. The legacy path (F0.5-AC3) wasn't used for in-scope content, or every use is documented as an exception with a reason.
- [ ] **F1.18-AC3** Both AuthorizingBodys have scan evidence for every item: the low-side folder plus the `high/` subfolder.
- [ ] **F1.18-AC4** The F1.15 tamper test suite has been run and passed, witnessed by SecurityOfficer-2.
- [ ] **F1.18-AC5** Runbooks exist for every manual step, and at least one step was performed by someone other than its author.
- [ ] **F1.18-AC6** The pilot consumed content from trusted: at least one OCP update (or install) and one RHEL patch run completed from the new content.
- [ ] **F1.18-AC7** Metrics captured for the cycle (from [16.11](16-implementation-roadmap.md#1611-measuring-progress)): % content via the controlled path, % items with SBOM + two scanner results, cycle time intake → high-side trusted, items flagged, SecurityOfficer review time on each side.
- [ ] **F1.18-AC8** A short retrospective is held. Issues are logged as Level 2 backlog items.

**Demo / evidence:** Walkthrough for SecurityOfficer-1, SecurityOfficer-2, and leadership: one item traced from intake MR to the pilot by digest, showing its evidence at every step.

## 17.6 Traceability to the roadmap

| Roadmap item (16.5) | Feature(s) |
|---------------------|-----------|
| Egress allowlist | F1.2 |
| Intake MR with digest pinning + two-person approval | F1.3 |
| RHEL via existing Satellite, monthly CV version + export | F1.9 |
| OCP via oc-mirror v2, curated ImageSetConfiguration | F1.8 |
| Containers via skopeo by digest into quarantine | F1.7 |
| Promotion quarantine → trusted | F1.10 |
| One Nexus instance, separate repos and roles | F1.1 |
| Syft, Grype, Trivy, ClamAV, `rpm -K` | F1.4 |
| Report-only policy script | F1.6 |
| Evidence folder per digest | F1.5 |
| Bundle + SHA-384 manifest + one signing key + root digest on form | F1.11, F1.12, F1.13 |
| Weekly Grype/Trivy DB in existing media run | F1.14 |
| Receipt verification | F1.15 |
| Load into pilot (incl. syncable-export stopgap) | F1.16 |
| High-side re-scan + SecurityOfficer-2 approval | F1.17 |
| Level 1 exit criteria | F1.18 |

## 17.7 Explicitly out of scope for Levels 0–1

So nobody adds them mid-increment: Helm charts, Windows, network, VMware, FOSS binaries, the generic file lane, CS release manifest/pipeline, reference builds, air-gap rehearsal, DefectDojo, Dependency-Track, per-item signatures/attestations, enforced policy, GitLab protected-environment gates, OCP image signature enforcement, the hub, and more than one high-side environment. All of these are Level 2+ in [16](16-implementation-roadmap.md).
