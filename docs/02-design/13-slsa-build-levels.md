# 13. SLSA build levels

This page explains the SLSA build levels, maps Phase 1 against them and sets out the path. Gate 2 requires Build L1 and L2. Gate 3, at the end of Phase 3, requires Build L3. [SLSA](../06-reference/glossary.md#acronyms) stands for Supply-chain Levels for Software Artifacts.

It is for security reviewers and for anyone who must say how far the build side can be trusted. It sits beside page [10](10-control-mapping-example.md), the example control mapping.

This page is not an assessment. It rates only what the lab did, and it does not round up. Where the docs do not show a thing, it counts as not met.

The SLSA text was checked on 2026-12-04 against SLSA specification version 1.2, the newest approved version. The pages used were [build track basics](https://slsa.dev/spec/v1.2/build-track-basics), [build requirements](https://slsa.dev/spec/v1.2/build-requirements), [verifying artifacts](https://slsa.dev/spec/v1.2/verifying-artifacts) and [tracks](https://slsa.dev/spec/v1.2/tracks).

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** Context. No story builds this page. Phase 2 feature P2-F8 builds the path.

## What SLSA is

SLSA is a set of levels for how far you can trust the way software was built. Each level blocks more ways to tamper with it. A consumer checks a signed record, called [provenance](../06-reference/glossary.md#provenance), before it trusts the software.

Version 1.2 has two tracks. The Build Track covers how an artifact is made. The Source Track covers how source code is changed and kept. This page covers only the Build Track, and the Source Track is out of scope for now.

### The four build levels

| Level | What it asks for | The threat it addresses |
|---|---|---|
| Build L0 | Nothing. | Nothing. This is the starting point. |
| Build L1 | Provenance shows how the package was built. | Mistakes, and a missing record of how a release was made. The spec says L1 provenance is easy to forge. |
| Build L2 | The provenance is signed by a hosted build platform. | Tampering after the build. A changed file no longer matches the signed record. |
| Build L3 | The build platform is hardened. | Tampering during the build. This covers insiders, stolen credentials and one build tampering with another. |

### What each level asks of whom

SLSA splits the work between the producer and the build platform. The producer is the team that ships the software. The build platform is the system that runs the build.

| Requirement | Who | L1 | L2 | L3 | What it means |
|---|---|---|---|---|---|
| Choose an appropriate build platform | Producer | Yes | Yes | Yes | Pick a platform that can reach the level you want. |
| Follow a consistent build process | Producer | Yes | Yes | Yes | Build the same way each time, so a consumer knows what to expect. |
| Distribute provenance | Producer | Yes | Yes | Yes | Ship the provenance with the artifact, or where consumers can find it. |
| Provenance exists | Platform | Yes | Yes | Yes | The platform makes a record that names the output by digest and says how it was made. |
| Provenance is authentic | Platform | | Yes | Yes | The platform signs the record. Only the part that makes provenance can reach the key. |
| Provenance is unforgeable | Platform | | | Yes | Build steps cannot reach the signing key. The platform makes or checks every field. All outside inputs are listed. |
| Hosted | Platform | | Yes | Yes | Every step runs on a build platform, never on a person's workstation. |
| Isolated | Platform | | | Yes | Each build starts fresh. One build cannot change another, share a poisoned cache, or reach platform secrets. |

The spec also asks every platform to follow general security good practice, which this page does not rate.

### How a consumer checks

The spec asks the consumer to set roots of trust once. These are the builder identities it trusts and the top level each may claim.

For each artifact, the consumer checks three things. The signature is valid. The digest in the record matches the artifact. The record names the expected builder, source and inputs. An input it does not expect should fail the check.

The spec does not say how to check without a network. This design checks offline at the target's import station. See [the air-gap angle](#the-air-gap-angle).

## What counts as a build here

A build here is a step that makes a new artifact that a target installs or runs. Copying a vendor's bytes unchanged is not a build.

**What the project builds today.**

- **The bundle.** The `build-bundle` job turns one merged lock into one bundle for one target, and writes new repository metadata and a re-mirrored OpenShift archive, which count as part of the bundle. See [the bundle build](../03-as-built/08-bundle-build.md).
- **The job images.** These are the container images the jobs run in, such as `release-tools` and `import-tools`. Ansible builds them with Podman on the lab's provisioning VM, in the play `lab/playbooks/built_images.yml`.

**What the project will build later.** Phase 3 feature P3-F6 adds the program's own images, such as `bootc/server`. Page [03](03-content-pipelines.md#open-source-software-built-from-source) also plans open-source software built from source.

**What is not a build here.**

- A drop copies vendor files unchanged. Vetting checks it again, so it earns no build level.
- Vetting records, promotion records and acquisition records are statements about an artifact. They are [attestations](../06-reference/glossary.md#attestation), not builds.
- Catalog entries, manifests and locks are source inputs. The Source Track would cover them, and it is out of scope.
- The lab hosts' own image comes from a separate repository, bootc-airgap. It is lab scaffolding and is not rated.

**Where the project is a consumer.** Most content comes from vendors. Here the project checks, not builds. It checks vendor signatures and hashes against pins, twice. It does not yet check any vendor's SLSA provenance, even where a vendor publishes it.

## Phase 1 against the Build Track

The status column uses three values. **Met** means the lab shows it. **Partly** means some of it is shown. **Not yet** means it is not shown.

| Requirement | Level | What Phase 1 does | Status | Evidence |
|---|---|---|---|---|
| Choose an appropriate build platform | L1 | The bundle builds in GitLab CI in the vetting enclave. The job images build in an Ansible play run by a person. | Bundle: met. Job images: partly. | [Bundle build](../03-as-built/08-bundle-build.md), `lab/playbooks/built_images.yml` |
| Follow a consistent build process | L1 | One job definition builds every bundle. It builds only from a lock merged on `manifests` main. One play builds every job image. | Met | [Bundle build](../03-as-built/08-bundle-build.md), [Gate 1 trace](../04-runbooks/gate-1-trace.md) |
| Distribute provenance | L1 | Each bundle carries `bundle-manifest.json`. It names the lock commit, catalog commit, tool versions and every file's hash. It is not SLSA provenance. Job images ship with no record. | Bundle: partly. Job images: not yet. | `lab/seed/release/schema/bundle-manifest.schema.json` |
| Provenance exists | L1 | The bundle job's own code writes the record, not the platform. It names no builder and no build type. A `builds` branch keeps one record per bundle. | Bundle: partly. Job images: not yet. | `lab/seed/release/bin/build_bundle.py`, [Gate 1 trace](../04-runbooks/gate-1-trace.md) |
| Provenance is authentic | L2 | Nothing is signed. A hash list proves a bundle is whole, but not who built it. | Not yet | [Limits of the bundle build](../03-as-built/08-bundle-build.md#limits-and-open-items) |
| Provenance is unforgeable | L3 | No signing key exists yet. The bundle job drops the one secret it does not need. | Not yet | [Bundle build](../03-as-built/08-bundle-build.md) |
| Hosted | L2 | The bundle runs on a locked GitLab runner, `vet-git01-bundle`. The job images build on the provisioning VM, started by a person. | Bundle: met. Job images: not yet. | [Bundle build](../03-as-built/08-bundle-build.md), [control plane](../03-as-built/01-control-plane.md) |
| Isolated | L3 | The bundle runner is used only for bundles. But every bundle build shares one read-write staging folder. A fresh environment per build is not shown. | Not yet | [Bundle build](../03-as-built/08-bundle-build.md) |

### The level each artifact reaches today

- **The bundle: Build L0.** Most L1 parts exist, but the job writes its own record, not in a provenance format.
- **The job images: Build L0.** A person runs the build, and no record is made. Each image is pinned by digest.
- **Content from vendors: not rated.** The project consumes it and checks vendor signatures. SLSA rates the producer's build.

The bundle is close to L1, and the gap is small. Build L1 was not a Phase 1 goal. The record lacks a builder ID and a build type. The platform, not the job's own code, should write it. Page [03](03-content-pipelines.md#open-source-software-built-from-source) aimed at L2 first. The lab has not reached it.

## The path: L1 and L2 at Gate 2, L3 at Gate 3

Joe set two goals on 2026-12-04. Gate 2 requires Build L1 and Build L2 for the bundle and the job images. Build L3 is the goal by the end of Phase 3. On 2026-12-06, Joe asked for Gate 3 to test it. The first table lists the planned work that moves a level. The second lists the gaps, now issues in Phase 2. [Gate 3](#gate-3-build-l3) sets out the L3 test.

### Planned work that helps

| Phase | Work | What it adds | Level it serves |
|---|---|---|---|
| Phase 2 | P2-F1 Lab HSM and keys | Keys in a hardware module, reached through cosign. Only named jobs may ask it to sign. | L2, and the key half of L3 |
| Phase 2 | P2-F5 Signed bundles | The bundle key signs `BUNDLE-MANIFEST` at build time. | L2 for the bundle's file list |
| Phase 2 | P2-F6 Import fails closed | The import station checks both signatures offline, before anything installs. | Consumer check for L2 |
| Phase 2 | Issues [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62) and [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109) | Tokens kept out of failed task output. A fix for the DMZ's push login to the lab registry. | Secret handling for L3 |
| Phase 2 | Issues [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156) and [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158) | Controls the system enforces, in place of quiet windows. The one-shot backlog builds the store lock in Phase 1 (OS-F5-S9). | Helps L3 isolation |
| Phase 2 | Issue [#165](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/165) | `import-bundle` is baked into the target image, not copied by hand. | Moves one job image onto a tracked path |
| Phase 3 | P3-F6 Internal builds join | The program's own images build in the vetting enclave. They get the same checks and signatures. | The build platform for L3 |
| Phase 3 | P3-F9 SLSA Build L3 | The L3 work for every build, and the Gate 3 test. See [Gate 3](#gate-3-build-l3). | L3 |
| Phase 3 | P2-F9-S5 Dual-signed provenance | L3 provenance carries two signatures: ECDSA P-384 and ML-DSA-87. A "PQC only" drill must still import. See [page 15](15-pqc-readiness-example.md). | Keeps L3 valid as customers move to post-quantum signing |

P2-F5 alone gives a signed file list, not SLSA provenance. If the bundle job itself asks the key to sign, its build steps can reach the key. That fits L2, not L3.

### Gap list: the Phase 2 issues

Each gap is now a GitHub issue. Joe assigned all seven to Phase 2, under feature P2-F8 in the [Phase 2 plan](<../superpowers/plan/features/Phase 2 Trust.md>). Four are needed for Gate 2, and the other three start later work early. Gate 3 requires two of those three, #234 and #235.

| Issue | Work | Needed for Gate 2 | Why it is needed |
|---|---|---|---|
| [#230](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/230) | Write SLSA provenance for each bundle, with a builder ID, build type and every outside input | Yes, for L1 | Moves the bundle to L1. Today's record is close, but not in the format. |
| [#231](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/231) | Decide which key signs build provenance, and sign it | Yes, for L2 | Page [04](04-vetting-and-evidence.md#evidence-types) leaves the key open. Page [08](08-signing-and-keys.md#keys-that-later-features-add) planned a build key for Phase 3. Gate 2 needs the choice sooner. |
| [#234](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/234) | Sign the bundle's provenance from a step outside the build code | No. Gate 3 needs it for L3 | L3 asks that build steps cannot reach the signing key or forge a field. |
| [#235](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/235) | Give each bundle build a fresh, isolated runner with no shared read-write folder | No. Gate 3 needs it for L3 | L3 asks that one build cannot change another. |
| [#233](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/233) | Build the job images in the enclave's GitLab CI, with signed provenance | Yes, for L1 and L2 | Moves the job images off a person-run play. L2 asks that every step runs on a build platform. |
| [#232](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/232) | Check bundle provenance offline at the import station | Yes, the consumer check for L2 | The check names the expected builder, lock commit and target. Any unknown input fails. Extends P2-F6. |
| [#236](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/236) | Check a vendor's SLSA provenance where the vendor publishes it | No | Uses the project's consumer role. |

### Gate 3: Build L3

Gate 3 ends Phase 3. It requires Build L3 for every artifact the program builds. That is each bundle, each job image and each internal image from P3-F6. The [roadmap](../07-roadmap/03-phase-2-and-3.md#the-slsa-build-l3-test) holds the full test and the work list. Gate 3 also checks the rest of Phase 3 on a rebuilt lab. This page covers only the L3 part.

Each L3 requirement maps to at least one attack the test tries. Each attack must fail.

| L3 requirement | What the lab must show | Gate 3 attack that proves it |
|---|---|---|
| Provenance is unforgeable: build steps can't reach the key | A provenance step outside the build code signs. The signing service accepts only that step. | 1. A build asks for the key |
| Provenance is unforgeable: the platform makes or checks every field | The provenance step writes the record from what the platform knows. It ignores anything the build writes about itself. | 2. A build forges its record |
| Provenance is unforgeable: all outside inputs are listed | The record lists every input by digest. Each must be in the merged lock. | 3. A build pulls a hidden input |
| Isolated: one build can't change another | Each build runs on its own fresh runner. No read-write folder or cache is shared. | 4. One build tampers with another |
| Isolated: a build can't leave a mark | The build environment is thrown away after each run. | 5. A build leaves something behind |
| Consumer check: roots of trust name a top level | Each import station lists trusted builder IDs and the top level each may claim. | 6. An L2 record claims L3 |

**The open question.** The design leans on the key module's own policy to keep the key from build steps. Whether GitLab Community Edition can also keep the provenance step's login from them is not checked. A spike runs first in P3-F9. If CE can't do it, the options are a separate signing runner or a licensed edition.

**The air gap still holds.** The Gate 3 checks run offline at the import station, as the Gate 2 checks do. They need no public log and no time service.

### The air-gap angle

The build platform is the self-hosted GitLab in the vetting enclave. No public build service is involved, and none can be.

Public SLSA tools often lean on a public log of signatures and a time service, which an air gap lacks. The plan uses cosign with neither, so trust rests on public keys, sent by a separate channel. See page [08](08-signing-and-keys.md#trust-anchors).

The consumer check runs offline at the import station. It needs the public key and the expected builder ID ahead of time. P2-F5 plans for Ansible to install the public keys on the import stations. Issue [#232](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/232) covers the builder ID. A bundle that fails is not imported.

GitLab Community Edition has fewer controls than a licensed edition. Whether it can keep a key away from build steps is not checked. The design leans on the key module's own policy for that.

## SLSA and NIST SP 800-53 Rev 5

This is an example reading, not an assessment. It says where a SLSA level supports a control, never that a level satisfies one. A team must confirm each control against its own baseline.

The control IDs and titles come from page [10](10-control-mapping-example.md). That page checked them against NIST's machine-readable copy of the catalog, release 5.2.0.

| SLSA level or requirement | Control | Title | How the level supports it |
|---|---|---|---|
| L1: consistent build process | **CM-2** | Baseline Configuration | The lock pins each input by digest. The build follows it, so the baseline is the build's input. |
| L1: consistent build process | **CM-3** | Configuration Change Control | A bundle builds only from a merged lock, so every input change went through review. |
| L1: provenance exists | **SR-4** | Provenance | The record says where each part came from and how the artifact was made. |
| L1 and L2: build from controlled source | **SA-10** | Developer Configuration Management | Provenance ties each output to a known source commit and a known build process. |
| L2: hosted | **CM-5** | Access Restrictions for Change | Only the build platform makes the output. No person's workstation can. |
| L2: provenance is authentic | **SI-7** | Software, Firmware, and Information Integrity | A signed record shows if the artifact changed after the build. |
| L2: provenance is authentic | **SI-7(6)** | Cryptographic Protection | The signature is the cryptographic check on the artifact and its record. |
| L2: provenance is authentic | **AU-10** | Non-repudiation | The signed record ties the artifact to the platform that built it. |
| L2: consumer check | **SI-7(15)** | Code Authentication | The target checks the signature before it installs the code. |
| L2: consumer check | **CM-14** | Signed Components | The target installs only components with a valid signature. |
| L2: consumer check | **SR-11** | Component Authenticity | The check shows the artifact came from the expected builder. |
| L3: provenance is unforgeable | **SC-12** | Cryptographic Key Establishment and Management | The signing key lives where build steps cannot reach it. |
| L3: provenance is unforgeable | **AC-5** | Separation of Duties | The build steps make the artifact. A separate part signs the record. |
| L3: provenance is unforgeable | **AC-6** | Least Privilege | A build step gets no access to signing secrets it does not need. |
| L3: isolated | **SR-3** | Supply Chain Controls and Processes | Isolated, fresh builds block one build from tampering with another. |

Two candidate controls were left out. SA-11, Developer Testing and Evaluation, was dropped because SLSA's Build Track says nothing about testing. SA-15 was dropped because page 10 does not list it, so its title was not checked here.

## Where provenance is made, signed and checked

```mermaid
flowchart LR
  subgraph PROV["Lab provisioning VM"]
    IMGB["Job image build<br/>Ansible and Podman<br/>pinned by digest"]
  end
  subgraph VE["Vetting enclave"]
    LOCK["Merged lock<br/>on manifests main"]
    STORE["Approved store"]
    JOB["build-bundle job<br/>locked GitLab runner"]
    REC["bundle-manifest.json<br/>written by the job<br/>unsigned"]
    CIB["Job images built<br/>in enclave CI"]
    PSTEP["Provenance step<br/>outside the build code"]
    HSM["Signing service<br/>keys in an HSM"]
    SIG["Signed provenance<br/>and signed bundle"]
  end
  subgraph TG["Target A"]
    IMP["Import station<br/>hash check, all or nothing"]
    ANCH["Public keys and builder IDs<br/>by a separate channel"]
    VER["Offline check of signatures<br/>and expected inputs"]
  end
  IMGB --> JOB
  LOCK --> JOB
  STORE --> JOB
  JOB --> REC
  REC -->|"media"| IMP
  CIB -.-> JOB
  JOB -.-> PSTEP
  PSTEP -.-> HSM
  HSM -.-> SIG
  SIG -.->|"media"| VER
  ANCH -.-> VER
  VER -.-> IMP
  classDef built fill:#e6f4ea,stroke:#1e8e3e
  classDef planned fill:#fef7e0,stroke:#b06000,stroke-dasharray: 5 5
  class IMGB,LOCK,STORE,JOB,REC,IMP built
  class CIB,PSTEP,HSM,SIG,ANCH,VER planned
```

*Solid green boxes and solid arrows are built today, at Build L0. Dashed yellow boxes and dashed arrows are planned work toward L3.*

## What the lab built

**Built.** The bundle builds on a locked GitLab runner in the vetting enclave. It builds only from a merged lock and the approved store. It writes an unsigned record of its inputs and file hashes. The import station checks every hash. See [the bundle build](../03-as-built/08-bundle-build.md) and [target A's store](../03-as-built/06-target-a-store.md).

**Changed while building.** Page [03](03-content-pipelines.md#open-source-software-built-from-source) aimed at Build L2 first. The lab reached L0, with most of L1 in place. The job images build on the provisioning VM, not in CI.

**Planned for Phase 2 or 3.** Keys in a hardware module, signed bundles and offline checks at import (Phase 2). Internal builds in the vetting enclave, and Build L3 for every build, which Gate 3 tests (Phase 3). L3 provenance is dual-signed with ECDSA P-384 and ML-DSA-87 (P2-F9-S5, Phase 3). The [roadmap](../07-roadmap/03-phase-2-and-3.md) has the features. The gap list above has the rest.

**Not planned.** A public signature log and a time service, since the air gap rules them out. The Source Track.
