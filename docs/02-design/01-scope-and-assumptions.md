# 01. Scope and assumptions

Read this page first if you design, review or fund a deployment. It says what the production design is for, covers and assumes. Later pages build on its goals and principles.

The design brings third-party software into isolated systems through one controlled path. Software comes in from the internet once and is [vetted](../06-reference/glossary.md#evidence) once. Each isolated [target](../06-reference/glossary.md#target) then receives only the software it runs. Every delivered file traces back to an approved, version-controlled baseline.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** This page is context for [all eight features](../07-roadmap/02-phase-1-one-shot.md#2-the-eight-features-at-a-glance). [OS-F8](../07-roadmap/02-phase-1-one-shot.md#os-f8-patch-and-prove-it) builds principle 7.

## The gap it closes

Today there is no artifact repository. Software crosses on USB media, and each transfer is reviewed on its own. Nothing ties what was approved, to what was delivered, to what is installed on each system.

## The zones in one picture

The design has three kinds of zone, joined by one-way [crossings](../06-reference/glossary.md#crossing). Page [02](02-architecture.md) draws them in full.

```mermaid
flowchart LR
  V["Vendors<br/>on the internet"]
  D["DMZ<br/>fetches, holds no keys"]
  E["Vetting enclave<br/>vets once, decides, signs"]
  T["Targets<br/>verify and serve"]
  V --> D
  D -->|"crossing 1<br/>network push, write-only"| E
  E -->|"crossing 2<br/>one-way media, one bundle per target"| T
```

## Goals

1. Bring content in from the internet through one controlled path, with no side doors.
2. Vet every item: integrity, authenticity, malware, vulnerabilities, composition (an [SBOM](../06-reference/glossary.md#acronyms)), and configuration where it applies.
3. Use the vendor's hashes and signatures whenever the vendor provides them.
4. Gate promotion on a written, repeatable policy. Ask a person to sign off only where the policy says it is needed.
5. Keep an approved store that holds only approved content plus its evidence.
6. Move content one way to each target on FIPS 140 media, with the evidence travelling alongside.
7. Let each target verify what it receives, and see the evidence that supports it.
8. Build bundles per target that are complete enough to rebuild an environment from bare metal.
9. Keep watching approved content after approval, for new CVEs and recalls.

The first design had two goals that the later design changed.

- **Goal 7 was a second round of vetting.** The first design had the higher-sensitivity side re-verify, re-scan and approve again, with its own evidence. The later design vets once. The target checks hashes and, from Phase 2, signatures. See principle 2.
- **Goal 8 was a quarterly release per baseline.** The later design builds one bundle per target whenever its lock file merges. Page [07](07-release-engineering.md) has the detail.

## What is in scope, and what is not

**In scope.** The design covers these kinds of content:

- RHEL 8, 9 and 10, with the full repositories.
- Windows 11 and several Windows Server versions.
- VMware vSphere 6.7 and 7.
- OpenShift Container Platform and its operators.
- Container images, Helm charts and Kubernetes manifests.
- Free and open-source binaries, and free and open-source software built from source, for example Zeek.
- Ansible collections and Python packages that the tooling needs.
- Any other commercial or open-source software that a target runs.

Internal builds join the same path later.

**Carried from the first design.** Network gear (Cisco, Juniper and Palo Alto). The later design and the lab did not cover it. Page [12](12-network-automation.md) holds that design. Page [03](03-content-pipelines.md#network-devices) keeps its content rules.

**Out of scope.**

- How hosts inside a target apply patches. Ansible, WSUS approvals and maintenance windows stay as they are.
- The choice of cross-domain hardware.
- Replacing Tenable or SCC. They stay the authoritative scanners for deployed hosts. This design adds scanning before deployment, beside them.
- The full design of the bare-metal provisioning stack. The design says where bundles feed it. Page [12](12-network-automation.md) sketches the network piece.

## What the design assumes about the program

The later design keeps the facts the first design took from the program, except where the status column says otherwise.

| Item | Value | Status |
|---|---|---|
| Internet side | Egress is tightly allowlisted. | Holds. This is the DMZ. |
| Vetting side | One system boundary. Quarantine and the approved store are logically separated inside it. | Holds. |
| Targets | The first design sized production at 12 air-gapped environments and 5 distinct baselines, under one approving authority. | Holds as a sizing. The design allows any number of targets. |
| Transfer | One way. FIPS 140 hardware-encrypted drives (Apricorn). The configuration management team (CM) writes the media and sets it read-only. A code known only to CM guards that step. Security holds custody. System administrators and installers know the read-unlock code. | Holds. |
| Platform | GitLab Ultimate. Nexus Pro, a planned purchase. OpenShift or Kubernetes to run tooling. | Holds. The first design also listed Satellite. The later design drops it for RHEL. See page [03](03-content-pipelines.md#rhel-repositories). |
| Keys | Software keys first, and a hardware module on the medium-term roadmap. | Changed. The later design holds two keys in a hardware module, in Phase 2. See page [08](08-signing-and-keys.md). |
| Required tools | Tenable and SCC. Iron Bank images are preferred when available, and not required. | Holds. |
| Preferred tools | Syft, Grype and Trivy. cdxgen where Syft does not fit. | Holds. |
| Cadence | Monthly content transfers. Weekly transfers of scanner databases, antivirus signatures and Tenable plugins. An emergency path outside the cycle. | Changed. See the note below the table. |
| Intake | Admins only, by GitLab merge request to a declarative list. | Holds. The list is the catalog. |
| Retention | Artifacts for 1 year. Rejected artifacts are deleted and their scan record kept. | Holds. Page [02](02-architecture.md#artifact-lifecycle) has the detail. |
| Licensing | The program can buy what it needs. Stepping-stone approaches are welcome. | Holds. |

On cadence: a drop crosses when something changes, and a bundle is built when a target's lock file merges. The weekly feed run and the monthly content transfer are already separate [drops](../06-reference/glossary.md#drop). An emergency fix for a critical CVE takes the same path, as a smaller and faster bundle. There is no side door.

## Assumptions to confirm

Each row says what the design assumes and what changes if it is wrong.

| # | Assumption | If it is wrong | Status |
|---|---|---|---|
| A1 | A hub enclave on the high side receives media and re-vets before it serves each environment. | Re-vetting would happen once per environment, and the low side would cut one media set for each. The design still works, and costs more. | Dropped. The later design has no hub. It vets once. |
| A2 | The environments cannot reach each other over a network. Movement between them is by media. | If a WAN joins them, a hub could serve them over the network. | Holds. |
| A3 | Windows patching uses per-KB downloads from the Microsoft Update Catalog, as the vetted unit. Ansible deploys them and DISM slipstreams them into install images. | WSUS export and import stays an option. | Changed. The later design uses an upstream WSUS. Each update file is still vetted alone. See page [03](03-content-pipelines.md#windows). |
| A4 | VMware content is downloaded by hand from the Broadcom support portal. vLCM online depots are not used. | The Broadcom download token matters only for automated depot access. Manual downloads do not need it. | Holds. |
| A5 | Vendor portals that need an interactive login with MFA are used by a person on an ingest workstation. These are Cisco, Juniper, Palo Alto, Broadcom and Microsoft VLSC. | Some vendors offer download APIs. Automation can be added vendor by vendor. | Holds. |
| A6 | Each target has its own local content services, because bare-metal provisioning needs a local registry and repositories. | This drives licensing for every target. | Changed. Each target gets a small Nexus plus WSUS, fed only by the import station. |
| A7 | Target configuration data (addresses, host names, per-environment variables) is written on the target side. Releases carry templates, roles and code, and never target values. | If some of that data may be released from the low side, more can be built before the crossing. | Holds. |
| A8 | Reviewers accept machine-made evidence reports (HTML or PDF, rendered from the signed evidence) as the review package. | If a tool needs its own native format, add an export step from DefectDojo to the plan-of-action format. | Holds. |
| A9 | Published algorithm rules apply to signatures used on targets. | It changes the key algorithm choice. | Holds. Page [08](08-signing-and-keys.md) covers it. Some customers now require CNSA 2.0, so Phase 2 adds ML-DSA-87 beside ECDSA. See page [15](15-pqc-readiness-example.md). |
| A10 | Ansible collections and Python packages that tooling and roles need also come through the pipeline. | Not on the program's content list, but almost certainly needed. Nexus Pro PyPI repositories fit, and Nexus Firewall is worth a look. | Holds. |

## Design principles

The first six rows are the principles of the later design. The rest come from the first design and still hold. Each one says why it survives review.

| # | Principle | Why |
|---|---|---|
| 1 | **Separate intent from content.** Git records what each system should have. An artifact store holds the files. | Git gives review, approval and full history at no extra cost. Binaries do not belong in Git. A baseline becomes a commit that anyone can diff. |
| 2 | **Vet once, verify everywhere.** Expensive analysis happens one time, in the vetting enclave. Targets only check signatures and hashes. | Vetting cost grows with the number of products, not with products times targets. Every target gets the same, already-judged file. |
| 3 | **Identify every file by its SHA-256 hash, never by tag or file name.** | Names and version strings can be reused or spoofed. A hash proves "same file" across an air gap without trusting the media or the person who carries it. |
| 4 | **One signed unit crosses each gap: the bundle.** | One signature check covers the whole transfer. A tampered, partial or swapped transfer fails closed. |
| 5 | **Each target gets only what its manifest lists.** | The attack surface and the transfers are smaller, and the inventory matches reality. |
| 6 | **The internet-facing edge is untrusted, and its workers are disposable.** The DMZ holds no signing keys. Its hosts are long-lived and image-managed. Each acquire job runs in a fresh container that is discarded afterwards. | The DMZ is the most exposed part. With no keys, a fresh container per job and a write-only path inward, compromising a run gains an attacker nothing lasting. |
| 7 | **Targets consume natively.** Hosts patch with dnf, bootc, WSUS, their container registry and vLCM, as they do now. | There are no custom agents, and vendor-supported patch paths stay intact. The design changes how content arrives, not how hosts install it. |
| 8 | **Everything as code.** Pipelines, policies, manifests and key references live in GitLab. | Runs are reproducible and reviewable. Audit evidence is the repository history, not a binder built after the fact. |
| 9 | **Use the native tool for each content type, and keep one evidence model across all of them.** | Native tools keep vendor metadata such as errata and release signatures. One evidence model means one review habit. |
| 10 | **Verify upstream first, then add your own.** Vendor signature, then vendor hash, then our scans, then our signature. | Each layer adds proof and none replaces another. |
| 11 | **Scan what you deploy.** For repository content such as RHEL, scan reference builds made from it, not the repository. | A repository holds every historical version, so scanning it is noise. |
| 12 | **Trust anchors arrive by a different path than the content.** | Content that carries its own trust anchor proves nothing. |
| 13 | **The pipeline enforces and people decide.** People make the risk decisions. The pipeline makes sure no step was skipped. | Judgement stays human, and the checklist cannot be forgotten. |
| 14 | **Use stepping stones.** Every component has a "start here" version that upgrades without a redesign, such as software keys to a hardware module, or open source to commercial. | A program can start small and still keep the end state. |

The first design had each boundary sign its own evidence with its own keys, so none could forge another's approval. The later design has one vetting boundary and two keys, one for promotion and one for the bundle. Principle 2 and page [08](08-signing-and-keys.md) cover it.

## What the lab built

The lab is a proof of concept on one Windows PC. It built the goals that matter most, in a smaller setting.

**Built.** Content comes in by one controlled path. Every item is vetted. Only approved content moves, one way, to a target. The [whole-path picture](../03-as-built/README.md#the-whole-path-in-short) shows it.

**Changed while building.**

- The setting is one DMZ, one vetting enclave and one target. The first design had a hub and 12 environments.
- There is no hub. Target A has its own import station and store, described in [target A's store](../03-as-built/06-target-a-store.md).
- Crossing 2 is a 64 GB virtual disk moved by a script, with a chained custody log. The design uses hardware-encrypted drives and two people.

**Planned for Phase 2 or 3.** Signing, imports that fail closed, automated policy and change-only bundles. See the [three phases](../07-roadmap/01-phases-and-gates.md).

**Not built, and in no phase.** Windows, network devices and VMware content, and more than one target. The lab has one target with a package-mode pilot and an image-mode pilot. [Lab versus production](../03-as-built/11-lab-vs-production.md) lists every stand-in, and [pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md) shows the pilots.
