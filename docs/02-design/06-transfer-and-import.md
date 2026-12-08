# 06. Transfer and import

This page covers the last crossing and what happens inside a target after it. It covers what travels, media handling, target checks, how trust anchors arrive and deploy-time enforcement. Read it if you design media handling, run an import station or approve the crossing. It follows [05 approval and findings](05-approval-and-findings.md). For the full picture of zones see [02 architecture](02-architecture.md).

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F6](../07-roadmap/02-phase-1-one-shot.md#os-f6-pack-a-bundle-per-target) builds the bundle and the media steps. [OS-F7](../07-roadmap/02-phase-1-one-shot.md#os-f7-import-and-serve) builds the import, and [OS-F8](../07-roadmap/02-phase-1-one-shot.md#os-f8-patch-and-prove-it) the deploy-time settings. Signatures and trust anchors wait for Phase 2.

## What crosses, and when

One signed unit crosses each gap: the [bundle](../06-reference/glossary.md#bundle). A bundle is built for one [target](../06-reference/glossary.md#target) from the approved store only. The builder knows the last bundle that target imported, so a routine bundle carries only changes. A first load or rebuild uses a full bundle from the same lock.

| Run | Cadence | Contents |
|---|---|---|
| Content bundle | Monthly, plus emergency | New approved content since the last import, with its SBOMs and vetting records. It also holds the lock and a manifest of every file's hash. |
| Feed run | Weekly | Scanner databases and signatures. These enter the vetting enclave through crossing 1, not on target media. |
| Baseline release | Quarterly, if the program cuts releases | A release manifest, git bundles and install notes. It pins content that already crossed by digest. See [07 release engineering](07-release-engineering.md). |
| Trust anchor delivery | Once, then on key rotation | Public keys and fingerprints, through a separate channel. See below. |

Bundle names follow `<system>-<yyyy.mm>-<n>`.

### Feeds

Scanner data crosses as its own drop, through crossing 1. Vetting runs the scanners, so the databases live in the vetting enclave. See [03 content pipelines](03-content-pipelines.md).

| Feed | Source | How the vetting enclave uses it |
|---|---|---|
| Grype database | The Grype database listing and archive | Imported, or served as an internal listing from the store. It already holds NVD, GitHub advisories, distribution data, KEV and EPSS. |
| Trivy databases | OCI artifacts for the Trivy database and the Java database, copied with ORAS | Trivy points at the internal store. It includes Red Hat VEX and advisory data. |
| Trivy checks bundle | An OCI artifact | Needed for offline misconfiguration scans. |
| Malware signatures, second-engine definitions and other scanner content | The program's existing feed process | The same feed run. |
| Advisory snapshot | Vendor advisories for network, VMware and Windows content, such as Cisco PSIRT JSON, PAN CSAF, Juniper JSA, VMSA and MSRC CVRF | A signed feed artifact. Vendor advisory APIs are not reachable from an enclave, so the snapshot is carried in. |

Feeds are signed and hashed like any other content. They skip the SBOM and vulnerability stages, but integrity, authenticity and malware checks still apply.

You do not need separate NVD or Red Hat VEX downloads, because the Grype and Trivy databases hold that data. This holds as long as [Dependency-Track](../06-reference/glossary.md#dependency-track) uses Trivy as its analyzer and not its own NVD mirror. See [09 monitoring](09-monitoring.md). A target that runs its own scanners, for example for drift reports, needs the same feeds in its bundle. The design does not yet fix that carry.

## The bundle

```text
target-a-2026.11-2/
  BUNDLE-MANIFEST            one hash line for every other file
  bundle-manifest.json       what the bundle is, each file's path and hash
  BUNDLE.md, BUNDLE.html     the same for a reader; the HTML opens offline
  resolved.yaml              the merged lock, byte for byte
  repos/<catalog>/           RPM trees: vendor-signed packages, index rebuilt, errata kept
  images/<catalog>/          one OCI archive per platform image
  raw/<catalog>/             raw files, with vendor keys in raw/gpg-keys/
  ocp/<catalog>/             the OpenShift archive
  vetting/<sha256>.json      one vetting record per file or image
  proofs/                    repository reads and closure proofs
```

- **Hash.** Every file is identified by its SHA-256 hash. One check of `BUNDLE-MANIFEST` covers the whole folder.
- **Root digest.** The SHA-256 of `BUNDLE-MANIFEST` is the bundle's single identity. It goes on the transfer request form and into the custody log, giving the target an independent check that needs no key.
- **Signature.** In production the builder signs the manifest with the bundle key (Phase 2). See [08 signing and keys](08-signing-and-keys.md).
- **Ready for post-quantum.** A setting in the catalog adds a second hash list, `BUNDLE-MANIFEST.sha384`, beside `BUNDLE-MANIFEST`. The import checks every list present. From Phase 2, the manifest carries two signatures: ECDSA P-384 and ML-DSA-87. A verify policy says which must pass. See [15 post-quantum readiness](15-pqc-readiness-example.md) and [08](08-signing-and-keys.md#algorithms).
- **The extra list.** It lists every file except the `BUNDLE-MANIFEST` files. `BUNDLE-MANIFEST` lists it, so the SHA-256 list still covers every byte and the bundle's identity does not change. Why a second list: a file changed and `BUNDLE-MANIFEST` rewritten to match passes the SHA-256 check, but the SHA-384 list still catches it unless it was rewritten too.
- **Half-built bundles.** The builder works in a folder that ends in `.partial` and renames it only after the check passes. A `.partial` folder on media means an unfinished write, and the import refuses it.

Some programs need a different shape. The design uses no Satellite, so the bundle carries no Satellite export. If the program wants OCI layouts, it can carry them with their referrers. Decide the shape with the transfer agent before building tools. The checks do not change.

## Media build and custody

```mermaid
sequenceDiagram
  autonumber
  participant MB as Media build station
  actor CM1 as Media custodian (builder)
  actor CM2 as Media custodian (verifier)
  actor SEC as Security
  actor DTA as Transfer agent (target side)
  participant RX as Import station (target)

  CM1->>MB: build the bundle from the approved store only
  MB->>MB: write the manifest, sign it with the bundle key
  CM1->>MB: write to the media (read-write)
  CM2->>MB: verify independently: re-hash the media against the manifest, check the signature
  CM2->>CM2: record media serial and root digest on the transfer form
  CM1->>CM1: set the media read-only
  CM1->>SEC: hand off media and form, custody log entry
  SEC->>DTA: custody transfer, log entry
  DTA->>RX: unlock, scan the media
  RX->>RX: verify the signature with the pre-installed key
  RX->>RX: recompute the root digest, compare to the form
  RX->>RX: hash every file against the manifest
  RX-->>DTA: pass: load into the store. fail: quarantine the media and report
```

| Control | How it works |
|---|---|
| Who writes | Configuration management writes media for an official build. A target owner may write it for a development or incremental test build. |
| Two people at creation | A builder writes. A verifier recomputes the hashes on their own. |
| Read-only after verification | Hardware-encrypted drives have a read-only mode, set with the custodian's passcode. |
| Custody | The media serial and root digest go on the form. Every handoff gets a log entry, from custodian to security to transfer agent. |
| Tamper evidence | A signature, and the root digest on paper. An attacker would have to defeat both. |
| One way | Media that enters a target does not come back. Budget your drive stock for that. |
| A lost result | A write can succeed while its result fails to reach GitLab. The writer then re-runs only the push. It records the same result and never writes the media again. |

Settle these questions with the transfer agent and the security office before you build tooling.

1. **File types.** Some procedures limit file types and inspect archives. Image and OpenShift archives are tarballs. Decide whether to approve the folder structure as it is, or to ship a single archive and describe the structure on the form.
2. **Nested archives.** Confirm the scanning tools can open tarballs inside tarballs. If not, check that pre-scanning in the vetting enclave plus the signed manifest is acceptable.
3. **Size per drive.** A first load of full RHEL 8, 9 and 10 repos, OpenShift and images is large. Expect several hundred gigabytes to low terabytes. Monthly changes are much smaller. Confirm capacities, and whether one transfer may span drives.

## Import at the target

The import station is a standalone host in the target. It is not joined to production and has no network path to the systems it serves. Each target has its own import station and store. The station is the only writer to the store, so there is no second way in.

The import is all or nothing. A failed check loads nothing, and the station fails closed. The media is quarantined and security is told.

1. **Scan the media.** Use the transfer agent's standard procedure.
2. **Verify the signature** against the key installed in advance (Phase 2).
3. **Compare the root digest** with the transfer form.
4. **Hash every file** against the manifest, and against every extra list in the bundle. An extra, missing, changed or linked file fails the import. So does an extra list with an unknown algorithm, a bad line, or a different set of files. A bundle with no extra list is checked as before.
5. **Check the bundle number.** It must follow the last imported one, so bundles cannot be skipped or replayed (Phase 2).
6. **Load** into the store with a journal of every write.
7. **Prove closure.** A clean container asks the package manager to resolve every package in the bundle, reading from the target's store. A missing dependency fails the import.
8. **Commit.** Tag each image, point the stable alias at the new content and check each repository through it.
9. **Record** the import in the target's SIEM. A program that wants signed receipts adds a receipt attestation, signed with a receipt key (see [08](08-signing-and-keys.md)).

```mermaid
flowchart LR
  B["Bundle on media<br/>read-only"] --> V["Verify<br/>no writes"]
  V -->|"a check fails"| X["Refused<br/>store unchanged"]
  V --> L["Load<br/>journal, then writes"]
  L --> C{"Closure<br/>every package installs"}
  C -->|"not closed"| R["Rollback<br/>by recorded ids"]
  L -->|"a fault"| R
  C -->|"closed"| M["Commit<br/>tags and alias"]
  M -->|"a fault"| R
  M --> I["Imported<br/>hosts can read it"]
```

Why closure matters: in an air-gapped target a missing dependency is found too late, at install time. The closure gate means a host never sees a bundle that will not install. It proves dependencies and serving, not each package's signature, which the host checks at install.

A rollback deletes only what the journal lists, by id and never by digest. If a rollback cannot finish, the record says so, and a person cleans up.

## Trust anchors travel on their own channel

The public keys that verify the vetting enclave's signatures cannot arrive on the media they verify. Anyone who could alter the media could swap the keys.

| Item | Channel | Who |
|---|---|---|
| Promotion and bundle public keys | A separate one-time medium, handled by someone other than the content custodian, then installed by the target's key custodian | Approver, key custodian, target approver |
| Fingerprints of those keys | A signed key-ceremony record kept with security | Both approvers |
| Vendor public keys, such as Red Hat's GPG key or the container vendor's cosign key | The same separate channel, with fingerprints checked against vendor documents by two people | Key custodians |
| An internal root CA certificate, later | The same separate channel. This is rare, because a root rotates over years. | Key ceremony |

After that, routine signatures verify on any media, because the anchors are in place. A signing key can rotate on the media if it chains to the trusted root. That is one reason to move to the PKI model in [08](08-signing-and-keys.md).

## Inside the target

Vetting happens once. Targets check hashes and dependencies and do not scan again. Producing the evidence once ties vetting cost to the number of products, not products times targets. Each target gets the identical, already-judged files.

### If the target's authority needs its own review

Some programs have a target-side authority that must produce its own evidence. For them the first design offered a hub enclave, which re-vets once and cuts spoke media for each environment. The lab did not build it, and the design no longer assumes it.

```mermaid
flowchart LR
  MED[["Vetting-side media"]] --> RX["Receipt"]
  subgraph HUB["Hub enclave under the target authority"]
    RX --> HQ[("Quarantine")]
    HQ --> HV["Re-vetting<br/>verify upstream evidence,<br/>re-scan with local databases, malware"]
    HV --> HP["Target policy"]
    HP --> G2{{"Target approver"}}
    G2 --> HT[("Trusted store")]
    HT --> SM["Spoke media build<br/>per environment or baseline"]
  end
  SM ==> E1["Environment 1"]
  SM ==> E2["Environment 2"]
  SM ==> EN["... Environment N"]
```

Producing the evidence once at the hub and reusing it is reciprocity inside one authority. For 12 environments it cuts re-vetting about twelve times. A spoke verifies the hub's signature and root digest. It checks each item's approval attestation, loads its local store and deploys. Spokes do not re-scan unless their procedures say so.

| | Hub and spokes | Direct to each target |
|---|---|---|
| Re-vetting effort | Once per transfer | Once per target per transfer |
| Media sets | One per month | Up to one per target or baseline per month |
| Tooling | Full stack at the hub, light stack per spoke | Full stack everywhere |
| Approver workload | One review per transfer | One review per target, on identical content |
| Needs | A hub enclave under the target authority | Nothing extra |

If no hub is possible, each target runs receipt, quarantine, re-vet, approval and trusted store itself. The design is the same, deployed once per target.

Re-vetting at the hub follows these steps. Each step writes evidence signed with the target authority's keys.

| Step | What | Evidence |
|---|---|---|
| 1 | Receipt verification, as above | Receipt attestation |
| 2 | Verify the upstream evidence. Every item needs a valid promotion attestation and a policy decision, checked against pinned keys. | Upstream-verification attestation |
| 3 | Check vendor signatures and hashes again. This is cheap and independent. | Integrity and authenticity attestation |
| 4 | Malware scan with target-side signatures | Malware attestation |
| 5 | Re-scan with target-side databases from the latest feed run, and re-run advisory checks from the advisory snapshot | Vulnerability attestation, with database versions |
| 6 | Target policy evaluation | Policy decision attestation |
| 7 | Approver review where flagged, plus release sign-off | Approval attestation |
| 8 | Promote to the trusted store | Promotion attestation |

The upstream evidence stays attached and visible. The target authority can accept the upstream waivers and VEX through its policy file (`honor_vex_from`). It can also require its own.

### Deploy-time enforcement

Vetting only matters if unvetted content cannot run.

| Platform | Enforcement |
|---|---|
| OpenShift | An image policy that verifies signatures, so only images with a valid promotion signature run. Mirror settings point only at the local registry. |
| RHEL | `gpgcheck=1` against Red Hat and internal keys only. Repositories point only at the local store. |
| RHEL image mode (bootc) | The host follows a tag in the target registry only. `bootc upgrade` pulls the new image from there. `bootc rollback` returns to the old image, which stays on disk, so it needs no new crossing. |
| Windows | Ansible deploys only from the local trusted repository. AppLocker or WDAC can enforce publisher rules for internal tools. |
| Network devices | The device checks the image signature. Ansible deploys only images from the trusted repository, with a hash check before upload. |
| ESXi | Acceptance level at least VMwareAccepted or PartnerSupported. No community VIBs. |

**Image-mode hosts belong to a sister project.** The [bootc-airgap](../06-reference/glossary.md#bootc-airgap) project, [`architecture-bootc-airgap`](https://github.com/JoeHazurmoney/architecture-bootc-airgap), owns how those hosts are built, installed and run day to day. This design owns only how an approved image reaches the target registry. [Upgrade an image-mode host](../04-runbooks/upgrade-an-image-mode-host.md) has the steps the lab proved. That project still needs its own runbook for a host that follows a target store ([its issue 10](https://github.com/JoeHazurmoney/architecture-bootc-airgap/issues/10)).

### The target's GitLab

Releases, infrastructure code and configuration arrive as git bundles and are imported into the target's GitLab. Commits and tags are signed, with GPG or SSH signing, and verified on import. Data that exists only in the target, such as sensitive variables and inventories, lives only in target repositories. It merges with release content there. See [07](07-release-engineering.md#target-side-overlays).

## What the lab built

| Part | Status |
|---|---|
| One bundle per target, built from the approved store only, with a manifest and a hash list | Built. See [the bundle build](../03-as-built/08-bundle-build.md). |
| Import checks every file before it loads anything. Load, closure gate, commit and rollback | Built and proven on a real bundle. See [target A's store](../03-as-built/06-target-a-store.md). |
| Two pilots patch from the store, and the store also serves OpenShift images | Built. See [pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md). |
| Media | Changed. Crossing 2 is a 64 GB virtual disk moved by `Move-TransferMedia.ps1`. A chained custody log names each bundle by its manifest hash. See [the lab and its operation](../03-as-built/05-lab-and-operations.md). |
| Custody log is signed, and people hand off in pairs | Not built. The log is chained, not signed, and a person can rewrite all of it. The log was once cut to one line and the cause is unknown ([#157](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/157)). |
| Bundle layout | Changed. It is a folder of RPM trees, image archives and an OpenShift archive. It has no OCI layout and no Satellite export. |
| Scanner databases | Changed. They cross as a drop through crossing 1, not on media. The lab's feed drop runs nightly. Production runs weekly. |
| Hash algorithm | Changed. The lab uses SHA-256 throughout. The first design used SHA-384 for the manifest. P2-F9-S1 added a SHA-384 list beside it, behind a catalog setting. The default is off, and the lab turns it on ([#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251), built; see [target A's store](../03-as-built/06-target-a-store.md)). The import station checks the list when it is there. It does not yet require one. |
| Hub and spokes, and re-vetting at the target | Not built. The design vets once. Each target has its own import station and store. |
| Signature check, bundle number check and trust-anchor delivery | Planned for Phase 2, with an ML-DSA-87 signature beside the ECDSA one. The import checks hashes and dependencies only. |
| Signed receipt attestation | Design only. The current key set has no receipt key, and no phase names it. |
| Imports that fail closed on a missing signature | Planned for Phase 2, and it ends at Gate 2. |
| Image signature checks on hosts | Planned for Phase 2. The lab has no OpenShift cluster, so no image policy applies. |
| Change-only bundles | Planned for Phase 3. The lab builds full bundles. |
| Log to a SIEM | Not built. The import writes to the host's journal. |
| Known gaps | A failed alias check rolls back only the alias ([#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163)). The rollback can report `ROLLBACK_INCOMPLETE` while the store's index catches up ([#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180)). |

A bundle for target A is about 7.6 GB and builds in about 70 seconds. See [lab versus production](../03-as-built/11-lab-vs-production.md) for the rest.
