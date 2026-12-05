> **Moved.** The current page is [Design](../../../02-design/README.md).

# Cross-Enclave Software Supply Chain Architecture

Nov 17, 2026 · @Joe Azurmoni

What's built so far: [docs/as-built/](../../../03-as-built/README.md)

How to rebuild it: [docs/rebuild/](../../../05-rebuild/README.md)

> **This is the living design.** It was converted on 2026-11-21 from the Word original, which is kept, with its two diagram images, in [archive/](../archive/). The diagrams are redrawn as Mermaid. As the proof of concept in [lab/](../../../../lab/) is built, this document is updated to match what was proven. Docs 01-17 will be reconciled with it later; [page 12](../phase-1-pages/12-design-docs-reconciled.md) says where each one stands.
>
> **Changes from the Word original:**
> - 2026-11-21: the DMZ-to-vetting crossing is now an isolated network path, not USB media or a data diode. The DMZ pushes drops into a write-only quarantine intake over one firewall-allowed flow, and nothing flows back. This changes Figure 1, data plane stages 2 and 3, Phase 3 in Figure 2 (no data diode), and the risks table. Targets are still reached only by one-way media.
> - 2026-11-21: the DMZ host is not rebuilt every run. It is long-lived; the runner that pulls is a fresh container for each run. This changes principle 6, Figure 1 and data plane stage 1 (which now says "runner" rather than "GitLab runner"; the lab uses GitHub Actions in the DMZ).
> - 2026-11-21: Figure 1 shows a firewall between the DMZ and the vetting enclave. It allows only the push to the quarantine intake. In the proof of concept, host network rules stand in for it (see [lab/](../../../../lab/)).
> - 2026-11-22: a new section, "Why acquiring and vetting are separate zones", records what the split gains, what it costs, and the alternatives that were rejected.
> - 2026-11-22: two weak spots are closed. The intake is a minimal, write-only service that accepts bytes and nothing else. Analysis is separated from signing inside the vetting enclave: scanners run in disposable workers with no network, and only a promotion job, after a person approves, can ask the HSM to sign. This changes Figure 1, data plane stages 2 to 5, the trust model and the risks table.
> - 2026-11-22: a new risk, "Vendor phone-home in air-gapped enclaves" (Nexus Repository's required telemetry), is in the risks table.
> - 2026-11-22: the DMZ has its own GitLab instance and runner, as a real implementation needs. It replaces the GitHub Actions runner the lab had planned. This changes principle 6, Figure 1, data plane stage 1 and the catalog paragraph under Figure 1.
> - 2026-11-24: the drop is built (P1-F2-S5). Each acquire job uploads its own part. A final seal job uploads `SHA256SUMS` last, as the "drop complete" marker. The intake's name rule now accepts `+`, `~` and `^`, and acquisition records gain a `drop_path`. This changes data plane stages 1 and 2 and the risks table.
> - 2026-11-24: OpenShift content is mirrored (P1-F2-S6). A fourth acquire job, `acquire-ocp`, runs oc-mirror to disk, and every drop now has four parts. The nightly run skips it for now. This changes data plane stages 1 and 2.
> - 2026-11-24: the intake job is built (P1-F3-S2). Any file the hash list doesn't name rejects the whole drop. The job also checks who sent each drop, using the intake gateway's own log, and it cleans the intake up, which the DMZ can't do. This changes data plane stages 2 and 3 and the risks table.
> - 2026-11-24: the DMZ acquires only what changed (P1-F2-S8). Each kind of content makes its own drop, sealed by its own acquire job, and the vendor feeds are a fifth kind. A ledger of sent pins keeps the DMZ from sending the same content twice, and a catalog merge starts a run. This replaces the single seal job and changes data plane stages 1 and 2.
> - 2026-11-25: the catalog travels inward as a reviewed merge request (P1-F1-S5). The DMZ sends each new catalog tree as a git bundle in its own `-catalog` drop. A job in the vetting enclave turns the newest one into a merge request on the enclave's own catalog, and a person merges it. This changes the catalog paragraph under Figure 1 and data plane stage 2.
> - 2026-11-27: the malware scan is built in vetting (P1-F4-S2). Phase 1 runs `clamscan` in the vetting job's own container, not in a disposable worker with no network. The container has a memory cap. This is a Phase 1 exception, and it changes data plane stage 4 and the "Vetting parses hostile content" row of the risks table.
> - 2026-11-27: the vetting job writes a record for each file (P1-F4-S4). Records are unsigned plain JSON, found by hash on the `vetting` branch, with an empty `approval` that promotion fills. This changes data plane stage 4.
> - 2026-11-27: target A's local store is built (P1-F7-S1). Nexus CE runs on the import station with two repositories and one writer, and it is empty until the first import. Its images arrive by the bootstrap exception, and its telemetry uses the lab proxy. This changes the "Local store per enclave" paragraph, the bootstrap note under the control plane, and the "Vendor phone-home" row of the risks table.
> - 2026-11-27: a reviewed scan exception can let one known false positive pass (P1-F1-S9). It is named, reasoned, reviewed, limited to one catalog entry and re-checked with `--allmatch`. Vetting also reads a raw tar member by member. This changes data plane stage 4.
> - 2026-11-28: vetting starts when the catalog merges (P1-F4-S6). The merge to the enclave's catalog starts the vetting job at once, and the hourly schedule stays as the backstop. A record's source can now be `pipeline`. This changes data plane stage 4.
> - 2026-11-28: one end-to-end run proves a catalog change reaches a verified drop (P1-F2-S7). It adds no stage. It shows data plane stages 1 and 2 joining up: every pin is sent or skipped, each sent pin has one record, and the intake loaded the drop. It also shows the intake importing only the newest of two waiting catalog drops.
> - 2026-11-28: vetting builds SBOMs, vulnerability scans and a reviewer page (P1-F4-S5). Each image platform and RPM that was not rejected gets an SPDX and a CycloneDX SBOM and a grype scan, and each image gets a Trivy secret scan. The tools run offline, in a fresh network namespace. A finding never changes a verdict. Git keeps the page and each `secrets.json`, and the full reports are job artifacts kept 30 days. This changes data plane stage 4.
> - 2026-11-29: vetting decides by policy whether each item promotes by itself (P1-F4-S7). A Critical or High finding needs a person only when a fix exists, and so do a secret, a failed scan and the other listed reasons. A reviewed `vuln-exceptions.json`, which only the security owner can merge, can waive a finding. A bot opens an issue for each rejected item. This changes data plane stage 4.
> - 2026-11-30: the full bundle build is built (P1-F6-S2). A job on vet-git01 turns one merged lock file into one folder for one target. It reads only the approved store, and it proves that every package installs from the bundle alone. This changes data plane stage 6.
> - 2026-11-30: each target's OpenShift archive is built in the vetting enclave (P1-F6-S4). The bundle job runs oc-mirror from the approved registry, and a spike proved that works. The "oc-mirror from the approved registry" risk is settled, and the DMZ fallback was not built. This changes data plane stage 6 and the risks table.
> - 2026-11-30: the import station is built (P1-F7-S2). It is unit-tested and ran live on 2026-11-30: run 2 imported `target-a-2026.11-3` at 06:13 UTC. `import-bundle` on tgta-import01 checks every file of a bundle on the media and loads it into the target's Nexus. It proves the repos install from the bundle alone, then moves the tags and the stable alias. A fault before the alias check rolls back. It checks hashes and dependencies. It checks no signature or bundle number yet, which is Phase 2. This changes data plane stage 8 and the "Local store per enclave" paragraph.
> - 2026-11-30: a bootc pilot upgrades and rolls back from target A's registry (P1-F8-S3). tgta-pilot02 moved from the lab's image to the vendor AlmaLinux bootc image in the registry. It followed its `:stable` tag, upgraded with `bootc upgrade` and rolled back with `bootc rollback`, with no pull on the rollback. No image signature is checked yet, which is Phase 2. This changes data plane stage 8.
> - 2026-11-30: a bootc pilot pulls the approved image by digest from target A's registry (P1-F8-S2). tgta-pilot02 read the digest from the bundle's `resolved.yaml`, pulled the runner image by it, and ran it. A pull of an image the bundle does not carry was refused with "manifest unknown". No image signature is checked yet, which is Phase 2. This changes data plane stage 8.
> - 2026-11-30: a package-mode pilot patches from target A's store (P1-F8-S1). tgta-pilot01 checked each vendor key against the catalog's pin, then upgraded nginx by advisory `ALSA-2026:100744` with plain `dnf`, from the bundle's own `updateinfo`. "Errata survive" is proven. "Modules" is not testable on EL10, which ships no module streams. The runner then installed from bundle -4, which carries `tar`, with every dependency from target A's repos. This changes data plane stage 8 and the "RHEL as static repos" risk.
> - 2026-11-30: target A serves its OpenShift content from its own registry (P1-F8-S5). `ocp-load` on tgta-import01 runs oc-mirror disk-to-mirror, with no internet, from the archive the import stored. It pushes four images under `ocp/`, checks that every cluster file names only the target's registry, and reads each image back by digest. A pilot then read all four with no login. The lab has no cluster, so nothing applies the files. No image signature is checked yet, which is Phase 2. This changes data plane stage 8 and the OpenShift row of "Platform-specific handling".
> - 2026-12-04: Renovate proposes catalog updates on the DMZ side (P1-F1-S10). It watches 13 products and opens one merge request for each newer release. A finishing job measures the release and writes the entry's facts, and a person merges. It adds no stage. It changes how stage 1 learns of a new version, which a person did by hand. [catalog/RENOVATE.md](../../../../catalog/RENOVATE.md) lists what it can't find and its limits.
> - 2026-12-04: a major release now gets its own Renovate merge request (#221). `separateMajorMinor` is true, so GitLab 20.0 would come on `renovate/major-<entry id>`, apart from 19.x patches. A waiting request moves up to each newer release in place, and the finishing job measures it again in the same run. A person's commit on the branch stops those updates. It adds no stage. [catalog/RENOVATE.md](../../../../catalog/RENOVATE.md) explains it, and the runbook [work Renovate's merge requests](../../../04-runbooks/work-renovate-merge-requests.md) gives the steps.
> - 2026-11-30: the Gate 1 walk follows one installed file and one booted image back to the vendor (P1-F8-S4). It has 16 links and ran live with `TRACE OK 16/16`. Every PASS is a hash match on an unsigned chain, so Phase 2 signing is still needed. A new section, "Phase 1 as built", lists what the lab built and where it differs from the design. This closes the errata half of the "RHEL as static repos" risk, and the "oc-mirror from the approved registry" risk is settled.
> - 2026-12-04: both lab GitLabs are snapshotted into the repo (PC-F1-S1). A read-only playbook wrote every project's files, full history and settings, plus the newest merge requests, pipelines and job logs, into `snapshots/2026-12-04/gitlab/`. Four layers keep secrets out, and a scan said `SCAN CLEAN` on two runs before the commit. The files are about 17 MB. The people list matched the 14 entries the owner approved in advance. This adds no data plane stage. It records the lab as built.
> - 2026-12-04: the rest of the lab is snapshotted too (PC-F1-S2). A read-only playbook wrote the config files of all eight hosts, both Nexus setups, the versions and Hyper-V's view of each VM into `snapshots/2026-12-04/lab/`. A proof run of 20 safe checks passed 20 of 20 and left the lab unchanged, which the empty diff between two captures shows. A scan said `SCAN CLEAN`. One image, the registry on bootc-lab-pxe, is not in the repo's pins. This adds no data plane stage. It records the lab as built.
> - 2026-12-04: a guide to rebuilding the lab from a bare PC is written (PC-F1-S3). It is a start page and twelve stage pages in [docs/rebuild/](../../../05-rebuild/README.md). They put the steps of [lab/README.md](../../../../lab/README.md) in order, say why each is there, and list the traps. Each stage ends with files from the two snapshots to compare your build with. A checker proves every path, link and step in it exists. This adds no data plane stage.

## Purpose and scope

This architecture gives the program one controlled path for third-party software. Vendor patches, container images and other COTS and FOSS come in from the internet once and are vetted once. Each isolated target system then receives only the software it runs. Every delivered file can be traced back to an approved, version-controlled baseline.

**In scope:** Windows 11, multiple Windows Server versions, RHEL 8, 9 and 10, VMware vSphere 6.7 and 7, OpenShift Container Platform, and any other COTS or FOSS a target system runs. Internal builds join the same path later.

**Out of scope:** how hosts inside a target apply patches (Ansible, WSUS approvals and maintenance windows stay as they are), and the choice of cross-domain hardware.

**The gap it closes:** today there is no artifact repository. Software crosses on USB media, each transfer is reviewed on its own, and nothing ties what was approved, to what was delivered, to what is installed on each system.

## Design principles

Eight principles drive every later choice. Each one is listed with the reason it holds up under review.

| # | Principle | Rationale |
|---|---|---|
| 1 | **Separate intent from content.** Git records what each system should have. An artifact store holds the files. | Git gives review, approval and full history at no extra cost. Binaries don't belong in Git. A CM baseline becomes a commit that anyone can diff. |
| 2 | **Vet once, verify everywhere.** Expensive analysis happens one time, in the vetting enclave. Targets only check signatures and hashes. | Vetting cost grows with the number of products, not products × enclaves. Every enclave gets the identical, already-judged file. |
| 3 | **Identify every file by its SHA-256 hash.** | Names and version strings can be reused or spoofed. A hash proves "same file" across an air gap without trusting the media or the person carrying it. |
| 4 | **One signed unit crosses each gap: the bundle.** | One signature check covers the whole transfer. A tampered, partial or swapped transfer fails closed. |
| 5 | **Each enclave gets only what its manifest lists.** | Smaller attack surface, smaller transfers, and the inventory matches reality. |
| 6 | **The internet-facing edge is untrusted, and its workers are disposable.** The DMZ holds no signing keys. Its hosts are long-lived and image-managed. Each acquire job runs in a fresh container, discarded afterwards. | It is the most exposed part. With no signing keys, a fresh container for every job, and a write-only path into quarantine, compromising a run gains an attacker nothing lasting. The host itself is kept small and patched by image, and rebuilt from code when needed. |
| 7 | **Targets consume natively.** Hosts patch with dnf, WSUS, their container registry and vLCM, as they do now. | No custom agents, and vendor-supported patch paths stay intact. The architecture changes how content arrives, not how hosts install it. |
| 8 | **Everything as code.** Pipelines, policies, manifests and key references live in GitLab. | Runs are reproducible and reviewable. Audit evidence is the repo history, not a binder assembled after the fact. |

There is no side door. An emergency fix for a critical CVE takes the same path as a smaller, faster bundle. A bypass would undo every guarantee above.

## Architecture overview

Three kinds of zone, joined by one-way crossings. The DMZ fetches, the vetting enclave decides and signs, and each target only verifies and serves.

- **Into the vetting enclave:** a logically isolated network path through a **firewall**. The firewall lets the DMZ open one kind of connection only: a push into the quarantine intake.
- **Into each target:** one-way media.

*In the proof of concept* (story P1-F0-S1): the vetting enclave is two hosts, vet-git01 (GitLab) and vet-store01 (Nexus, with its own data disk). Both are PXE-installed from the same `bootc/server` image as the DMZ host. They have no uplink NIC, and the lab DHCP gives no router or DNS, so a check playbook proves on every run that they have no default route and can't reach a public address. The lab switch is flat, but since P1-F0-S4 (proven 2026-11-28) firewalld zones on each host keep the DMZ out of the vetting enclave except for one flow: acquire01 to vet-store01 on 8443. See [the firewall policy](../../../06-reference/firewall-policy.md).

*In the proof of concept* (story P1-F0-S2): target A is two hosts, tgta-import01 (the import station) and tgta-pilot02 (the bootc pilot). At install, both are built from the same `bootc/server` image and checked by the same playbook as the vetting hosts. They have no uplink NIC and no route out. The lab switch is flat, but the zone firewall (P1-F0-S4, proven 2026-11-28) accepts only 10.77.0.140 to 10.77.0.149 and the provisioning server, 10.77.0.10. *In the proof of concept* (story P1-F0-S3): target A also has a package-mode pilot, tgta-pilot01 (10.77.0.141), a plain AlmaLinux 10.3 install, not a bootc image, which is how the program's RHEL fleet patches today. It installs by Kickstart from a fixed repo on the provisioning server, with nginx at the old build of the advisory pair. It ends with no enabled repo, so the only way to patch it is a bundle through the chain. The install repo is a path around the chain, so it is deleted after the install. A closure report against the pilot's own package list shows what the catalog still lacks for a package host: `oniguruma` and `tar`.

<!-- Diagram: end-to-end flow · 3 zones, 2 one-way crossings. Redrawn as Mermaid from archive/cross-enclave-fig1-end-to-end-flow.png. Changed 2026-11-21: crossing 1 is an isolated network push into quarantine. -->
```mermaid
---
title: Content is vetted once, then reaches each target only as a signed bundle
---
flowchart TB
  VS["<b>Vendor sources</b><br/>Red Hat, Microsoft, Broadcom, registries"]
  subgraph DMZ["DMZ: untrusted, logically isolated"]
    DG["<b>DMZ GitLab</b><br/>Catalog: a request list<br/>Acquire pipeline definitions<br/>As untrusted as the rest of the DMZ"]
    ACQ["<b>Acquire runner host</b><br/>Fresh container every job, on a long-lived host<br/>Pulls only what the catalog lists<br/>Checks vendor signatures and hashes<br/>Holds no signing keys"]
  end
  subgraph VET["Vetting enclave: trusted, vets once"]
    Q["<b>Quarantine</b><br/>Minimal intake: accepts bytes only, write-only<br/>A separate job checks the hash list<br/>Only vetting can read it"]
    V["<b>Vet</b><br/>Disposable workers, no network, no route to the HSM<br/>Re-checks vendor signatures<br/>Malware, SBOM, vuln, license<br/>Writes a vetting record"]
    AS["<b>Approved store</b><br/>Moved in by hash, then the quarantine copy goes<br/>No overwrites#59; files by hash<br/>Promotion key signs, after a person approves"]
    HSM["<b>HSM</b><br/>Promotion key<br/>Bundle key<br/>Never exported"]
    BB["<b>Bundle builder</b><br/>Manifest to lockfile<br/>Packs only what changed<br/>Bundle key signs"]
  end
  TA["<b>Target system A</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  TB["<b>Target system B</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  TN["<b>Target system N</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  VS --> ACQ
  DG -->|"Jobs"| ACQ
  FW{{"<b>Firewall</b><br/>Allows one flow: acquire host to quarantine intake, HTTPS<br/>Opened from the DMZ only#59; nothing back<br/>Denies and logs everything else"}}
  ACQ ==>|"Push drop"| FW ==>|"Write-only"| Q
  style FW fill:#fdecea,stroke:#c5221f,stroke-width:2px
  Q --> V --> AS --> BB
  HSM --> BB
  BB -->|"One-way crossing per target"| TA
  BB -->|"One-way crossing per target"| TB
  BB -->|"One-way crossing per target"| TN
  style DMZ fill:none,stroke:#f0b429,stroke-width:2px,stroke-dasharray:6 4
  style BB fill:#e3eefb,stroke:#1a73e8,stroke-width:2px
```

*Figure 1. End-to-end flow · 3 zones, 2 one-way crossings.*

Manifests and lockfiles live in a GitLab instance inside the vetting enclave. The catalog is maintained in a second GitLab instance, in the DMZ, because the acquire pipeline needs it. That instance is as untrusted as the rest of the DMZ: its catalog is only a request list. Its changes travel inward in a drop of their own, as a git bundle with the full history. A job in the vetting enclave turns the newest one into a merge request on the enclave's catalog, and a person reads the diff and merges it. The enclave keeps its own reviewed copy of the catalog and rejects anything not in that copy. A tampered catalog upstream therefore can't get unapproved software promoted. Nothing flows back out to the DMZ.

## Why acquiring and vetting are separate zones

Fetching from the internet and deciding what is trusted could be done in one place. They are kept apart because the two jobs have opposite needs: acquiring has to reach the internet, and deciding what is trusted must not be reachable from it.

**What the separation gains:**

| Gain | What it means |
|---|---|
| **The internet-facing zone can never vouch for anything.** | What makes a target trust a file is the promotion and bundle keys. They, the approved store and the decision to promote are all in a zone the internet can't reach. A fully compromised DMZ can only add untrusted bytes to quarantine, where they are judged from scratch. If vetting and signing sat in the DMZ instead, a remote attacker could reach the signer, and since every target trusts that signature, one compromise would reach every enclave. |
| **Each system's intent stays off the exposed side.** | The DMZ knows only the catalog: everything the program might use. The manifests and lockfiles, which say exactly which system runs which version, stay in the vetting enclave. For mission systems that inventory is a map of where to attack, and the DMZ never holds it. |
| **Hostile content is analysed where it can't call home.** | Scanners, SBOM tools and unpackers parse untrusted bytes, and parsers have bugs. In the vetting enclave, a tool exploited by content has no internet path: no command channel, no exfiltration and no second-stage download. |
| **Two independent checks.** | Vendor signatures are checked in the DMZ and again in the vetting enclave, on different hosts, in different zones, with different credentials. One compromise doesn't defeat both. |

**What it costs, and how the design answers:**
- **The intake is reachable from a zone assumed to be compromised.** It is the one place an attacker in the DMZ can touch the vetting enclave, so it is kept as small as possible: a write-only service that accepts bytes and does nothing else. When the store behind it is a full repository manager, an upload-only gateway sits in front of it, so the DMZ never reaches the manager's UI or API. Checking and loading happen in a separate job the DMZ can't reach (data plane stages 2 and 3).
- **The vetting enclave both parses hostile content and holds the signing path.** The HSM stops the keys from being copied, not from being used. So analysis runs in disposable workers with no network and no route to the signing service, and only the promotion job, after a person approves, can ask the HSM to sign. A compromised scanner can falsify a report, but it can't sign one (stages 4 and 5, trust model).
- **Two sets of infrastructure.** The DMZ has its own GitLab instance and runner host. They are treated as untrusted, hold no signing keys, and are never a path into the vetting enclave.

**Alternatives considered:**

| Option | Why not |
|---|---|
| Acquire, vet and sign in one internet-connected zone | The keys and the decisions are reachable from the internet. |
| Vet in the DMZ and send only approved content inward | The verdict is reached in the untrusted zone, so it can't be trusted. Scanning in the DMZ is allowed only as a pre-filter, to avoid carrying junk, never as the decision. |
| Vet in each target enclave | It breaks "vet once": the cost becomes products × enclaves, and verdicts can differ. |

## Control plane: catalog, manifests and lockfiles

Three kinds of record in GitLab decide what moves. Files never live in Git. Git holds the decisions and the exact hashes.

*In the proof of concept* (story P1-F1-S3): GitLab **CE** 19.6.1 runs on vet-git01 as a podman Quadlet, with HTTPS from the lab CA. The group `supply-chain` has the projects `catalog`, `manifests` and `bundles`. On each, `main` takes no direct pushes, even from an admin; changes arrive only by merge request, and only Maintainers can merge. A group runner on the same host runs jobs through podman, and only in images already on that host (`pull_policy = never`).

*In the proof of concept* (story P1-F2-S0): the DMZ has its own GitLab CE, dmz-git01, built by the same code as vet-git01 but with its own secrets and no internet uplink. Its group `supply-chain` has `catalog`, the catalog's working home (merges only when the tests, the validator and a dependency-closure check pass), and `acquire`, for the acquire pipeline. It holds no manifests and no credential for the vetting enclave. Until firewall zones arrive, the lab switch is flat, so it is kept out of the enclave by credentials, not yet by the network.

The chain can't deliver GitLab before GitLab exists, so its images are a recorded **bootstrap exception**: copied once into the lab registry, pinned by digest, and kept outside the catalog. The catalog carries GitLab **EE**, which real deployments use. Two known gaps against this document:
- CE has no *required approvers*; "Maintainers only" stands in for them.
- Backups stay on the GitLab host for now.

*In the proof of concept* (story P1-F7-S1): the Nexus and Caddy images for both stores are a bootstrap exception too. They come from the same `bootstrap_images` entries, pinned by digest, and the lab registry on the PXE VM holds them. Target A's store pulled them from there once, over the management path. The zones always accept the provisioning server (P1-F0-S4), so that path stays open by design. "Once the chain exists" means a later bundle carries the Nexus image, and the target pulls it from its own registry. That is logged, not built.

**1. Software catalog** (one repo). One entry per product the program may use, owned by the supply chain team.

| Field | Example | Why it's there |
|---|---|---|
| Product ID | `rhel-9-baseos` | Stable key that manifests reference |
| Ecosystem | rpm, msu, oci, vmware-depot, raw | Picks the acquire, carry and serve tooling |
| Source | Red Hat CDN repo ID, Microsoft Update, `registry.redhat.io` | Where the DMZ pulls from, and nowhere else |
| Verification | Vendor GPG key fingerprint, Authenticode publisher, image signing key, published SHA-256 | How authenticity is proven at intake |
| License | Commercial or SPDX ID | FOSS license tracking |
| Support end | 2025-10-02 | Flags end-of-support software automatically |
| Owner | Team name | Who answers for the entry |

*In the proof of concept* (story P1-F1-S2): entries are YAML files in `catalog/entries/`, checked by a JSON Schema and CI. RPM entries list **exact builds** by default. Each subset is a pinned "channel resolution" made once with `dnf download --resolve`. A dependency goes in the entry for the repo it comes from. An entry may instead say `whole_repo: true` (story P1-F2-S9): every package the repo lists, as one snapshot per run, with `repomd.xml` verified against a pinned key. `almalinux-10-baseos-snapshot` is that shape, kept as a commented-out entry so its cost stays visible. A full reposync of every version (26 GiB for AlmaLinux 10, 24 GiB for EPEL 10) stays commented out too. Images are pinned by digest, and the vendor's cosign key is pinned where one is published (AlmaLinux bootc).

*In the proof of concept* (story P1-F1-S10): Renovate runs in the DMZ only, from the project `supply-chain/renovate` on dmz-git01, on acquire01's second runner. Each day it looks for newer releases of 13 catalog products and opens one merge request each. A major release gets a second request of its own. A request that waits moves up to each newer release, so there is never a pile of them. It never merges, and the vetting enclave never sees it. It has no release-age wait, and it can't find the AlmaLinux AppStream pair, oc-mirror, the OpenShift sets or the Snort rules. [catalog/RENOVATE.md](../../../../catalog/RENOVATE.md) holds the coverage table and every limit. The reviewer's steps are in [docs/runbooks/work-renovate-merge-requests.md](../../../04-runbooks/work-renovate-merge-requests.md).

**2. System manifests** (one per target system). This is the system's intent: which catalog entries it runs, chosen one of two ways.

- **Pinned:** an exact version, such as a specific Splunk or Ansible collection release.
- **Channel:** a rule that yields new content over time, such as "RHEL 9 BaseOS and AppStream, x86_64, security and bugfix errata" or "Windows Server 2022 cumulative updates."

```yaml
system: target-a
entries:
  - catalog: rhel-9-baseos
    channel: { arch: x86_64, errata: [security, bugfix] }
  - catalog: win-server-2022
    channel: { classifications: [security, critical], products: [server-2022] }
  - catalog: ocp-release
    channel: { stream: stable-4.x, min: 4.x.y, max: 4.x.z }
    operators: [openshift-gitops-operator, kubevirt-hyperconverged]
  - catalog: splunk-enterprise
    pinned: 9.x.y
```

*In the proof of concept* (story P1-F1-S4): target A's manifest lives in the GitLab `manifests` project, in this shape. Each pipeline validates it against the **reviewed** catalog (main of the GitLab `catalog` project), using that catalog's own validator. An MR merges only if its pipeline passes. A manifest fails when:
- it names a product ID the catalog doesn't have;
- it lists an entry without the entries that entry `requires` (a catalog field added here, for dependencies held in other entries);
- it pins a version the catalog entry doesn't carry.

Because the catalog's RPM entries are already explicit package lists, a **channel** means "whatever the catalog entry carries now". A **pinned** version must be one of the versions the entry carries, so a catalog update that drops it stops the manifest until someone changes it. A whole-repo entry has no version to pin, so a manifest lists it with a channel, never `pinned`.

**3. Lockfiles** (generated). When a bundle is built, each channel is resolved to an exact list of files and hashes. That list is committed back as the system's lockfile, then tagged with the bundle version.

*In the proof of concept* (story P1-F1-S8): a bot proposes each target's lockfile. The project `supply-chain/release` on vet-git01 holds the bot, `bin/propose_locks.py`. It reads the reviewed catalog, the approved index and the vetting records, and resolves each manifest against them. When a lock should change, it pushes a branch `manifest-bot/<target>` to `manifests` and opens one merge request. The branch holds the manifest and the lock, `lockfiles/<target>.resolved.yaml`, together. A person reviews and merges it. The bot never merges and can't write `main`.

```mermaid
flowchart LR
  PRO["promotion<br/>(approved index)"] -->|"trigger"| BR["manifests main:<br/>propose-locks bridge"]
  BR --> BOT["release: propose-locks<br/>runner vet-git01-release"]
  SCH["daily schedule"] -.-> BOT
  CFG["bot.json on release main:<br/>endpoints, projects"] --> BOT
  BOT -->|"reads"| IDX[("catalog, approved index,<br/>vetting records")]
  BOT -->|"checks bytes"| NX[("Nexus approved stores")]
  BOT -->|"branch + MR"| MR["manifests MR<br/>manifest-bot/target"]
  MR --> CL["check-lock<br/>(MR and main)"]
  MR -->|"owner merges"| MAIN["manifests main<br/>lockfiles/target.resolved.yaml"]
```

- **`check-lock`** runs in the `manifests` pipeline on every merge request and on `main`. It uses the release project's own checker, `bin/check_lock.py`, with the job token and no secrets. A hand-edited, stale or unapproved lock fails. On `main` it fails `NO_LOCK` until a target's first lock merges. A merge request may add that first lock.
- **The bot's endpoints** are in `bot.json` on `release` `main`, rendered by the seed and landed by merge request. Pipeline variables outrank project variables in GitLab, so variables can't tell the bot where to send its secrets. A `CI_SERVER_URL` that differs from the file stops the run.
- **`manifest-bot` is a regular lab user,** not a project bot, so its merge request pipelines can clone the four other projects with the job token. It is Developer on `manifests` only. It is Reporter on `catalog`, `promotions`, `bundles` and `release`. `main` on `manifests` stays protected, so its push there is refused.
- **A first lock needs every unit approved.** A channel never takes half an update, because half an update can break dependency closure. Once a lock exists, a waiting unit holds the entry at its old version.

*Live since 2026-11-29:* target A's first lock (MR !15), check-lock green on main, and the daily schedule. *Not yet live:* no real bump has run through the bot (#151). The owner's side is in `lab/seed/release/README.md`.

Why three layers: the manifest says what people decided, and the lockfile says exactly what that meant on a given day. "What changed for target A between December and January" becomes a Git diff of two lockfiles, not an investigation.

Changes follow merge requests with required approvers. Catalog changes need the supply chain owner. Manifest changes need the system owner. Change board approval is recorded on the merge request itself.

## Data plane: how files move

Content passes through eight stages. Each stage hands the next one files plus a record of what it did.

1. **Acquire (DMZ).** A GitLab instance in the DMZ holds the catalog and the acquire pipeline. Its runner, on a separate long-lived DMZ host, runs each acquire job in a fresh container that is discarded afterwards. The job reads the catalog and pulls from each vendor with that vendor's own tool: reposync, an upstream WSUS, oc-mirror, the Broadcom depot, or HTTPS for everything else. It checks each vendor signature or published hash and writes an acquisition record: source URL, time, vendor hash and check result.
   - *Rationale:* vendor tools preserve vendor metadata, such as errata, update classifications and release signatures, that a generic download would lose.
   - *In the proof of concept* (story P1-F2-S1): the runner runs on acquire01 as a **rootless** podman Quadlet, under its own user with no sudo.
     - It is a project runner on dmz-git01's `acquire` project. It takes jobs only from protected branches, so a branch that drops the pipeline's rules can't use it.
     - Every job runs in a new rootless container from one digest-pinned image, `acquire-tools`. A job can't name any other image, as its image or as a service.
     - There is no cache and no shared volume. The job's containers and volumes are removed when it ends. Two consecutive jobs ran in different containers, and the second found nothing the first had written.
     - acquire01 holds only the runner's own token, which can't act as a user. The admin token stays on the control node.
     - A check finds no signing keys on acquire01 or dmz-git01. The private keys there are host keys, TLS keys and GitLab's own token keys. By design, nothing in the chain trusts a signature or token made in the DMZ.
     - The pipeline runs only from protected `main`: on its schedule, by hand, or when a merge to the DMZ catalog's `main` starts it (P1-F2-S8).
   - *In the proof of concept* (story P1-F2-S2): **container images by digest.** The `acquire-oci` job clones the DMZ catalog's `main` with its job token. Then, for every image of every `oci` entry:
     - **Signature first:** where the vendor signs, cosign checks the signature before anything is downloaded. The key must match the sha256 pinned in the catalog, and the signature must cover the pinned digest in the pinned repository. Where there is no vendor signature, the record says `unsigned-digest-pinned`.
     - **Then the content:** the pinned index must hash to the pin. Only the platforms the catalog lists are copied, each by its own digest, and every manifest and blob is hashed again after the copy. Any mismatch fails the job, and unit tests that run in every pipeline prove each case.
     - **One acquisition record per image**, checked against the catalog's `acquisition-record.schema.json`: the catalog commit, source, digest, platforms, how it was verified and with which tool versions. Each record also gets a `drop_path`, which says where the content went in the drop (stage 2).
   - *In the proof of concept* (story P1-F2-S3): **the RPM subset.** The `acquire-rpm` job takes each `rpm` entry's pinned builds with `dnf download`, from that entry's own repository only. For each repository:
     - **The pinned key first:** it is fetched from the catalog's URL, its fingerprint must equal the pin, and it is the only key the checks trust.
     - **Then the vendor's metadata:** `repomd.xml`'s signature is checked with that key where the vendor signs it with that key (AlmaLinux). The primary metadata must match `repomd.xml`.
     - **Each package must pass three checks:** `rpm -K` with the pinned key; its whole-file sha256 against the vendor's metadata (`rpm -K` does not cover the RPM's own signature header, so this is what makes the record's digest true); and its header NEVRA against the pin.
     - **A separate metadata key (#58):** some vendors sign `repomd.xml` with a different key from the package key. An entry may pin that second key. It must then verify `repomd.xml`, in its own keyring, and never a package. A missing or different signature fails the entry. The key travels as its own evidence file, so the enclave can check again.
     - **The vendor's `repomd.xml` and `updateinfo` are carried as they are**, for errata filtering at bundle time. The record says how far they can be trusted: where the vendor doesn't sign the metadata with the pinned key (EPEL, GitLab), it says `https-only` rather than claiming more.
     - **Each advisory an entry lists** must be in the vendor's `updateinfo`, with its fixed builds and an older build of each pinned, so the pilot can be patched from a bundle.
   - *In the proof of concept* (story P1-F2-S4): **raw files and vendor feeds.** Two jobs handle everything that isn't a repository or a registry. `acquire-raw` takes the files at versioned URLs. Since S8, `acquire-feed` takes the two vendor feeds, and the two jobs share one script:
     - **A file at a versioned URL** must match the catalog's sha256 and, where the vendor publishes a checksums file, its line there.
       - That checksums file's signature is checked first, with the identity or key pinned in the catalog: a Sigstore bundle checked with cosign keyless (syft, grype), or Red Hat's inline-signed `sha256sum.txt.gpg` (oc-mirror), whose content the plain file must equal.
       - The checksums file and its signature are carried, so the vetting enclave can check them again offline.
     - **The ClamAV database** comes from ClamAV's own tool (cvdupdate), and each `.cvd` must pass `sigtool`'s check of Cisco Talos's signature.
     - **The grype database** comes from Anchore's listing, which is unsigned, so its records say `https-only`.
   - *In the proof of concept* (story P1-F2-S6): **OpenShift operators.** The `acquire-ocp` job runs oc-mirror (v2, mirror to disk) for each `ocp` entry. The entry pins the operator index by digest.
     - **The Red Hat credential** is a protected, masked CI/CD variable. The job writes it into a throwaway home that goes away with the container. A check finds the credential in neither the job log nor the job's files.
     - **A dry run first.** It lists every image oc-mirror will copy. Then the real mirror runs. The job reads every manifest digest from the archive and fails if any image on the list is missing.
     - **oc-mirror's version is checked from a file in the image.** The binary reports `4.22.0-<build>`, not the release, so the job compares the catalog with the release the image installed.
     - **One record** lists each image's source and digest. Only oc-mirror's archive (`mirror_*.tar`) goes into the drop. It is about 4.9 GiB for the first entry, because the archive stores the operator index three times. The vendor doesn't sign the index, so the record says `unsigned-digest-pinned`.
     - **The nightly run no longer skips this job** (P1-F2-S8). The ledger skips an OpenShift entry that was already sent, before oc-mirror runs. The archive's bytes change on every run, so quarantine can't share it between drops. A resent entry adds 4.9 GiB there, so an unchanged entry must not go twice. `ACQUIRE_OCP=false` still skips the job on a run by hand.
   - *In the proof of concept* (story P1-F2-S9): **whole-repo snapshots.** An `rpm` entry with `whole_repo: true` takes every package in the repo's `primary.xml`:
     - **Signed metadata is required.** `repomd.xml` must verify against a pinned key. An unsigned repo, or one signed by a key the catalog doesn't pin, fails the entry before any download.
     - **Checks before the download.** Every checksum must be sha256, every file name safe and unique, and every NEVRA must fit the record schema. A bad repo fails in seconds.
     - **Fetch and check.** The job fetches each package itself, four at a time, and retries a failed download three times. Each package then gets the same checks as a subset package. One bad package fails the run, and nothing is sent: a drop is always a whole snapshot.
     - **Only new builds cross.** The ledger keys each package as `rpm-repo:<entry>:<nevra>`. The metadata and the key files go in every run.
     - *Status:* proven live on 2026-11-28 with AlmaLinux 10.3 BaseOS: 1,121 packages, 4.1 GiB, a 4-minute acquire and a 23-minute vetting run. A second run sent only the metadata. The entry is now off in the nightly run.
2. **Push into the vetting enclave (one way).** The DMZ sits on its own logically isolated network segment. The acquire job pushes each drop over HTTPS to the quarantine intake in the vetting enclave. The drop holds the content, the acquisition records and a hash list. The catalog's changes cross in a drop of their own (see the kinds below).

   The firewall between the DMZ and the vetting enclave allows exactly one flow:
   - from the acquire host, to the intake endpoint, on HTTPS, opened by the DMZ;
   - no other DMZ traffic reaches the vetting enclave;
   - the vetting enclave never opens a connection to the DMZ.

   *In the proof of concept* (story P1-F0-S4, proven 2026-11-28): the firewall is firewalld on each host, with one zone per enclave. A job container on acquire01 reaches vet-store01 on port 8443 only, and vet-git01 on no port. A second nftables table, `sc_enclave`, refuses and logs podman's published ports, which firewalld would otherwise accept. The rules are in [the firewall policy](../../../06-reference/firewall-policy.md).

   The DMZ's intake account is **write-only**: it can add new files to the intake, but can't read, list, overwrite or delete anything. Every intake connection is logged.

   The intake endpoint is a **single, minimal service**. It accepts bytes and stores them; it doesn't unpack, parse or verify anything, so as little code as possible is within the DMZ's reach. Where possible it runs on its own host, apart from the quarantine and approved stores.

   When the intake is a repository in a repository manager (such as Nexus), the DMZ doesn't reach the manager. It reaches an **upload-only gateway** in front of it.
   - The gateway forwards only an upload (`PUT`) to the intake repository. It checks the DMZ's credential before forwarding, and refuses and logs everything else.
   - The manager's own rules still apply behind it: add only, and no overwrites.
   - *Rationale:* a repository manager serves its whole UI and API on any port it listens on. Exposed directly, all of that code would be within the DMZ's reach, guarded only by the manager's permission checks. The gateway shrinks what the DMZ reaches to one method on one path, and the manager's rules behind it are a second, independent layer, so a mistake in either one alone doesn't open the crossing.
   - *In the proof of concept* (P1-F3-S1): Caddy (`caddy-intake`) in front of Nexus CE on vet-store01. Nexus publishes no port: it sits on a private container network that only the two Caddy containers join. The vetting enclave reaches it through a second Caddy (`caddy-nexus`), which refuses DMZ addresses. The gateway is its own container, so it can move to its own host unchanged.
   - *In the proof of concept* (P1-F2-S5): the gateway's name rule is wider. `+`, `~` and `^` are allowed after the first character; `%`, `?`, `\` and a leading dot are still refused. Vendor RPM names need them, such as `libstdc++`, `0.9~rc2` and `1.11^2019`.
   - **A drop is a folder named `drop-<yyyymmdd>-<pipeline number>-<kind>/`, one for each kind of content.** It holds `content/<kind>/`, `records/<kind>/` and `SHA256SUMS`.
     - **The kinds are six:** container images (`oci`), RPMs (`rpm`), raw files (`raw`), vendor feeds (`feed`), OpenShift content (`ocp`) and the DMZ catalog itself (`catalog`). Feeds are a kind of their own, so a bad raw file can't hold back the scanner and antivirus databases.
     - **Each kind seals its own drop.** A failed kind leaves its drop unsealed and the other kinds still cross. This is option C in [drops-and-all-or-nothing.md](../phase-1-pages/drops-and-all-or-nothing.md). The intake still loads each drop whole or not at all.
     - **Each acquire job uploads its drop and then seals it.** It uploads `SHA256SUMS` last, and only after its own files passed. So `SHA256SUMS` means "this drop is complete". There is no separate seal job.
     - **Only what changed is sent.** Every catalog entry is an exact pin, so "did it change?" means "has this pin been sent?". The DMZ keeps a ledger of sent pins.
       - The ledger is the protected `sent` branch of the `acquire` project. It holds one JSON file for each sealed drop. A job pushes it with its own CI job token, so there is no new secret.
       - A job reads the ledger first and skips pins already sent, before any download. It prints a `SKIP` line for each one. A kind with nothing new prints `NOTHING NEW <kind>` and sends no drop.
       - A job writes the ledger only after its drop is sealed. If the write fails, the next run sends those pins again. That is a duplicate, never a loss.
       - The ledger can only make the DMZ send less. The vetting enclave checks every file whatever the ledger says, so a changed ledger can't let content in.
       - Feeds have no pin, so they are never skipped. A `feed` drop crosses every run.
       - `RESEND` sends entries again, ignoring the ledger. Set it to a comma-separated list of entry IDs, or to `all`. Use it when the vetting side reports a drop was rejected or lost. Nothing else tells the DMZ.
       - A merge to the DMZ catalog's `main` starts an acquire run (the catalog job `trigger-acquire`). A change to one entry sends only that entry. The nightly run stays as a safety net.
     - The intake refuses a re-upload. A failed kind can leave an incomplete drop with no `SHA256SUMS`. The intake job never loads it, and deletes it 24 hours after its newest file (P1-F3-S2). The next run uses a new drop ID.
     - The size budget (25 GiB) is checked for each drop. The catalog drop skips it, because the bundle is a few hundred KiB.
     - **The catalog drop** (P1-F1-S5, Joe's call, 2026-11-24). `acquire-catalog` sends the DMZ catalog as one git bundle, in `drop-<yyyymmdd>-<n>-catalog`. This answers the open question of which drop carries it.
       - **Its pin is the tree of `catalog/`, not the commit.** A commit that changes only files outside `catalog/`, such as the repo's CI file or its root README, sends nothing. Docs inside `catalog/` change the tree, so they do cross. The ledger skips only the newest catalog drop's tree, so a revert to an earlier tree crosses again.
       - **The bundle holds full history.** The enclave needs it to check that each new commit descends from the last one it imported.
       - **In the enclave, a job opens a merge request.** `catalog-import` runs after `intake-drop` in the `intake` project. It puts the bundle's `catalog/` on a branch `dmz/<commit12>` and opens an MR on the enclave's catalog. Its token is Developer, so it can't merge. A person reads the diff and merges. Any enclave-only edit shows in that diff.
       - **The baseline is a file.** `.dmz-import` at the catalog repo's root holds the last imported DMZ commit. A squash merge keeps a file, but drops commit trailers, so the check reads the file. A missing file means a first import, and a malformed one is refused.
       - **An older catalog can't undo a newer one.** The new commit must descend from the baseline, or the import is refused and a person decides. An older import MR closes only if its commit is in the new one's history.
       - **The enclave's catalog CI never runs the DMZ's tools on an import branch.** It runs `main`'s reviewed tools against the branch's entries. Otherwise a tampered DMZ catalog could run code before a person reviews it.
       - **Catalog drops aren't vetted** (P1-F4). The merge request is their review.
     - **Records are the trail from a file back to its vendor.** The lab keeps their CI artifacts 60 days. In production, keep them at least 1 year, and copy them somewhere longer-lived than CI artifacts, for example the bundles project.
   - *Rationale:* a network push removes media handling from the highest-volume crossing and keeps the property that matters. Nothing on the vetting side ever talks back to the DMZ, and the DMZ can only add untrusted content to quarantine, where it is judged from scratch.
3. **Quarantine.** An intake job inside the vetting enclave, which the DMZ can't reach, checks each pushed drop against its hash list. Any problem rejects the **whole** drop:
   - a file whose hash doesn't match, a listed file that is missing, or a file the list doesn't name;
   - a file that arrived after `SHA256SUMS`, which is the closed list of the drop;
   - records that don't cover the content, so there is no trail back to the vendor;
   - an upload from an address that isn't the acquire host, taken from the intake gateway's own log, not from the drop.

   A drop that passes is loaded into quarantine repositories, keyed by SHA-256, and only vetting can read them. Each drop gets a record in a ledger, whether it was loaded or rejected. The job loads from its own checked copy, and writes each drop's index last, so a half-finished load is never mistaken for a loaded drop. A fault such as a network error is not a verdict: the job fails, writes no record, and tries again on its next run.
   - *The intake is cleaned up by the vetting side,* because the DMZ can only add files:
     - a loaded drop is deleted at once, because quarantine holds every byte;
     - a rejected drop is kept 7 days, so a person can look at it, and its record keeps the reasons for good;
     - an unsealed drop is deleted 24 hours after its newest file. A healthy drop seals within minutes, and a short window limits how much a broken DMZ can pile up.

     The record is always written before anything is deleted.
   - *In the proof of concept* (P1-F3-S2): a GitLab pipeline (`supply-chain/intake`) runs hourly on its own locked runner. The ledger is the protected `drops` branch of the `bundles` project. A small logger on vet-store01 turns the gateway's access log into one summary per drop, which the job reads. Deleted space in the store comes back when the daily compaction runs, after the store's own 30-minute blob cleanup has marked it.
   - *For production:* keep rejected drops longer under the incident process, and move them to evidence storage rather than deleting them.
   - *Rationale:* untested content can never be pulled by mistake, and a partial, tampered or swapped push never gets past the intake.
4. **Vet.** The vetting pipeline:
   - re-checks vendor signatures (the DMZ's verdict is not trusted);
   - runs malware scanning;
   - generates SBOMs (Syft) and runs a vulnerability scan (Grype) for images and archives;
   - checks FOSS licenses;
   - confirms each file matches a catalog entry.

   Results are written into a vetting attestation for each file: hash, checks run, results, tool versions and approver.

   Analysis runs in **disposable workers**: a fresh container for each job, with no network and no route to the signing service, discarded afterwards. A scanner exploited by the content it parses can falsify that one report, but it can't promote or sign anything.

   *In the proof of concept* (spike P1-F1-S6): the SBOM, vulnerability scan and reviewer report run in Phase 1, as evidence for the person who approves promotion, not as a gate. On vet-store01, with no network:
   - syft made SPDX and CycloneDX SBOMs of the catalog's gitlab-runner image;
   - grype scanned it against a vulnerability database that came in through the chain with a vendor checksum;
   - a report script reused from the wiredata-to-log project rendered one offline HTML page.

   The whole run took about ten seconds and needed no keys. Licence checks, SBOMs for raw content, a second scanner and signed attestations stay in Phase 2. SBOMs for RPMs and images came earlier, in P1-F4-S5 below. Blocking policy stays in Phase 3.

   *In the proof of concept* (P1-F4-S1): one scheduled job (`supply-chain/vetting`, hourly at minute 47) re-checks each drop that the intake loaded. It fetches the files from quarantine and checks them against the **reviewed catalog** on vet-git01. It never takes a DMZ record's word that something is good. Each file gets `passed`, `rejected` or `not-checkable`, with a code, and a drop's verdicts are written to the `vetting` branch of `bundles`. The job's container reaches only the enclave once the zone firewall (P1-F0-S4) is in place. Until then, the lab's flat switch lets enclave hosts reach DMZ hosts, so it is not yet "no network". It can't write to Nexus, so nothing moves out of quarantine. SBOMs, scans and licences are not part of this story. How each check works, and what `not-checkable` means, is in [docs/trust-gates-and-evidence.md](../phase-1-pages/trust-gates-and-evidence.md).

   *In the proof of concept* (P1-F4-S6): the job also starts when the enclave's catalog merges. The catalog's `trigger-vetting` job starts a vetting pipeline on `main`, so a drop that waited for the change is vetted in seconds, not up to an hour later. The hourly schedule stays as the backstop.

   *In the proof of concept* (P1-F4-S2): the same job then scans every item with ClamAV, the malware step above. It scans each file, each RPM's payload, each image layer and each OpenShift archive member. It unpacks RPM payloads and zstd files first, because ClamAV can't open them. The database is the newest `-feed` drop whose three ClamAV files passed vetting, so it came through the chain and was never fetched from the internet. With no vetted database, a drop waits and gets no verdict. A detection is `rejected` with `MALWARE_FOUND`. A limit hit, an encrypted archive, a failed unpack or a crash is `not-checkable`, never `passed`. ClamAV 1.4.6 can't scan a single file over 2 GiB minus 1 byte, so such a file is `not-checkable` too. The job's container has a memory cap, and the job checks for free memory before each batch. **This is an exception to the disposable-worker rule above.** `clamscan` parses hostile content in the job's own container, which can reach Nexus, as the job's other tools already do. The cap and the throw-away container limit the damage. A scan worker with no network waits for P1-F0-S4 or Phase 2. The scan is built, and its live proof has not run yet. How it works is in [docs/as-built/04-vetting-recheck.md](../../../03-as-built/04-vetting-recheck.md).

   *In the proof of concept* (P1-F4-S3): every item then gets a `catalog-match` check, the last in its list, that asks whether the merged catalog names it. Identity comes from the file's own bytes: an RPM's signed header, an image's stored digest, a raw file's hash. A DMZ record only picks which entry to compare with. An item the catalog doesn't name is `rejected` with `NOT_IN_CATALOG` (or `WRONG_ECOSYSTEM`), item by item, and the rest of the drop keeps its own verdicts. A rejected item stays in quarantine, and **promotion (P1-F5) may move only `passed` items**. A drop that arrives while a catalog import is still in review waits, for up to 7 days, so a catalog change doesn't falsely reject the new product's files. If what the import changes isn't known yet, every newer drop waits. OpenShift is matched at the operator level only. Images that no pin reaches are counted, not rejected, and [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) tracks the stricter walk. The match is built, and its live proof has not run yet.

   *In the proof of concept* (P1-F4-S4): the job then writes a vetting record for each file, image platform and OpenShift archive. Each record copies the item's checks, verdict, tool versions, catalog commit, malware database and pipeline, and names who started the run. It goes on the `vetting` branch at `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json`, in the same commit as the verdict file. `<xx>` is the first two digits of the hash. The folder named for the whole hash is the index, so a file is found by listing one folder. The job checks each record against a schema from the reviewed catalog before it writes. Records are unsigned in Phase 1, and `approval` stays empty until promotion fills it. For the hourly schedule, "who started it" is the schedule's owner, which is not an approval. The record is built, and its live proof has not run yet.

   *In the proof of concept* (P1-F1-S9): a vendor's file can trip a signature that a person has looked at and knows is harmless, such as a rules file that quotes an attack string. The product's catalog entry may then list a `scan_exception`. The exception follows one rule. It is **named**: the exact signature, with no wildcard. It is **reasoned**: at least 20 characters on what matched and why it is harmless. It is **reviewed**: it goes through the DMZ merge request and the import merge request. It is **limited to one entry**: vetting reads it only from the entry that the item's own passed `catalog-match` found, never from the DMZ's label. It is **re-checked**: the job scans that file again with `clamscan --allmatch`, which names every hit, and any unlisted hit rejects. A re-scan that does not repeat the listed hit is `NOT_SCANNED`. A limit, an encrypted result or an EICAR name can never be waived. A waived pass is written in the verdict and the record as `waived`. The same story makes the job read a raw `.tar`, `.tar.gz` or `.tgz` member by member, with caps, so a hit inside it is seen. The first design had no allowlist. This one is loud, and its gap is that an exception covers its signature in any file of the product. How it works is in [docs/as-built/04-vetting-recheck.md](../../../03-as-built/04-vetting-recheck.md).

   *In the proof of concept* (P1-F4-S5): after the malware scan and the catalog match, the job looks inside each image platform and each RPM that was not rejected. `syft` writes SPDX and CycloneDX SBOMs, `grype` scans them for known vulnerabilities, and Trivy scans each image for secrets. These are evidence for the person who approves promotion, not a gate: **a finding never changes a verdict**. A tool that fails on one file marks that file `failed`, which is never read as clean. The vulnerability database is the newest `-feed` drop whose grype-db item passed everything that can be checked offline, so it came through the chain. Anchore signs nothing, so the job also checks the vendor's own listing and counts the rows, and the page shows the database's age. With no usable database, a drop that has images or RPMs waits and gets no verdict. Each tool runs in a fresh network namespace made by `unshare`, plus the tool's own offline switches. This is a cheaper step toward the no-network worker above, and it is not the worker itself. Memory is judged on the working set, with a 1,500 MB gate and `GOMEMLIMIT` at 1,000 MiB.

   The reports go to two places, chosen by size. Git, on the `vetting` branch, keeps one reviewer page for each drop (`reports/<drop>/index.html`) and each image's `secrets.json`, which holds no secret text. The full SBOMs and scans, gzipped, are the job's artifacts for 30 days. Each record's `analysis` and `reports` say what was found and where each file is. A reviewer downloads the page and opens it in a browser, because GitLab shows HTML in a repository as text. The promotion decision (P1-F4-S7) reads the records. The Phase 2 items stay as above: licence checks, a second scanner and signed attestations.

   *In the proof of concept* (P1-F4-S7): the job then gives each item one promotion decision, from written rules, and writes it into the verdict and the record. `auto` means the item may promote with no click. `approval` means a person must look first, and the record lists every reason, finding by finding. `blocked` is a rejected item, which never promotes. The rule is the gate from the wd2l project: **a Critical or High finding needs approval only when a fix exists.** Other reasons also need approval: a secret, a failed or missing scan, and an operating system the database doesn't cover. So do a vulnerability database over 14 days old, an OpenShift archive, an item the checks couldn't decide and a problem in the exceptions file. A reviewed `vuln-exceptions.json` can waive one finding for at most 90 days, and each waiver is listed in the decision. GitLab CE has no code owners, so the control is who can merge: the security owner alone. In the lab, `root` stands in for that owner. The same story adds a bot that opens one issue in the vetting project for each rejected item. The decision is built and proven live, and promotion (P1-F5-S1) reads it, as stage 5 below says. How it works is in [docs/as-built/04-vetting-recheck.md](../../../03-as-built/04-vetting-recheck.md).

5. **Promote and sign.** Passing content is moved, not copied, from quarantine into the approved store. The move goes by hash: the job writes the bytes to a path built from the SHA-256, reads them back and compares, and only then deletes the quarantine copy. The vetting attestation is signed with the HSM-held promotion key. Promotion is a separate job, under a separate identity from analysis. It runs only after a person approves the vetting results (two people from Phase 2), and it is the only job that can ask the HSM to sign an attestation. The approved store never allows overwrites.
   - *Rationale:* moving means a promoted file ends in one place. Only a move in progress, or a logged `KEEP`, leaves it in two. Overwrite protection means a hash, once approved, always names the same bytes.

   *In the proof of concept* (P1-F5-S1): promotion is a `promote` stage of the vetting pipeline, right after `vet-drops`. It runs on its own locked runner, under its own Nexus user, and it reads the decision that P1-F4-S7 wrote. Nexus CE has no move, so the job copies by hash, reads the copy back, writes the approved record and the index entry, and deletes the quarantine copy last. A crash leaves the item in both places, never in neither. The same bytes under a second name count as already approved. A second upload of a path gets HTTP 409 on Nexus 3.98.3.
   - **Who approves.** An `auto` item promotes at once, and its record names the policy, not a person. An `approval` item waits for one click on a manual job. GitLab CE has no protected environments, so the stand-in is two checks. Only a Maintainer can run the job on protected `main`. The job also refuses anyone whose login is not in the approver list, `promotion.json` on the vetting project's `main`. The record names who clicked. Two people, and signing with the HSM key, stay Phase 2.
   - **The index.** A separate project, `supply-chain/promotions`, holds one entry per approved hash. Only Maintainers can push its `main`, and `promotion-bot` is the one the job uses. The vetting identity has no right there, so a fooled vetting job can't edit it. Bundles and the manifests bot read it. After a promotion, the job triggers the manifests project with the index commit.
   - **OpenShift content** (P1-F5-S2). A target can't use a `mirror_*.tar` archive in a raw repository, so an OpenShift set moves as a whole into the approved registry. It is approve-only: policy gives every archive the decision `approval`, so there is no `auto` path. The approve job downloads each archive and checks its hash. It then runs oc-mirror's disk-to-mirror step, with no internet, into `approved-docker` under `ocp/<set12>`. `<set12>` is the first 12 hex of the SHA-256 of the archive hashes, sorted and joined with newlines. oc-mirror does not mirror the pinned catalog index. It pushes a filtered copy, so the job exempts the pinned index and its child manifests, and checks every other recorded image by digest. Only after every digest answers does it write `ocp/<set12>/set.json` to `approved-raw`, store the records, write one index entry per archive and delete the quarantine copies. `approved-docker` allows each tag once and has no cleanup, so a part-pushed set is left as an orphan and a retry uses `ocp/<set12>-r<n>`.
   - **What `set.json` holds.** The set's name, drop, product, oc-mirror release and namespace, and each archive's name, hash and size. It names the image set config the job used and oc-mirror's cluster resource files, which are stored beside it and name the vetting registry, so they are for reference. It lists each recorded image with its recorded digest and its place in `approved-docker`, and the images oc-mirror pushed that the DMZ did not list. The schema is `catalog/schema/ocp-set.schema.json`. Bundles read this file to find a set's images.
   - How it works, and what was proven live, is in [docs/as-built/07-promote.md](../../../03-as-built/07-promote.md).
6. **Build bundles.** For each target, the builder:
   - resolves the manifest into a lockfile;
   - works out what changed since the last bundle that target imported;
   - pulls those files from the approved store;
   - packages them with the lockfile, SBOMs, vetting attestations, a bundle manifest listing every file's hash, and a signature over that manifest.

   Bundle names follow `<system>-<yyyy.mm>-<n>`.

   *In the proof of concept* (P1-F6-S2): a `build-bundle` job in the `release` project builds a full bundle for one target from a merged lock file. A Maintainer starts it with one click on the lock's pipeline. It reads only the approved store, hashes every byte against the lock, and never resolves or picks content. It has no signing yet, and it writes nothing to media.
   - **The layout.** Folders are named by the lock entry's `catalog` id. The top level holds `repos/<catalog>/` (with `vendor/` for the vendor's metadata), `images/`, `raw/` (with the vendor keys in `raw/gpg-keys/`), `ocp/`, `vetting/` (one record per file or image) and `proofs/`. It also holds `resolved.yaml` (the lock, byte for byte), `bundle-manifest.json` (each file's path and hash), `BUNDLE.md` and `BUNDLE.html`. `BUNDLE-MANIFEST` is a `sha256sum` list of every other file, so one check covers the folder.
   - **The proofs.** `dnf` reads each repository the way a target will. Then every package must install from the bundle alone, starting from each bootc baseline's rpm database. A missing dependency fails the build.
   - **Sealing.** The work happens in `<name>.partial/`, and the folder is renamed only after `sha256sum -c` passes. The name counts `.partial` folders, so a failed build never frees its number. The build never deletes a bundle.
   - **Where it runs.** On its own locked runner, with the staging folder on vet-git01 and a memory cap. It starts only in set minutes of the hour, because vetting shares the host.
   - **The OpenShift archive** (P1-F6-S4). Each `ocp` entry is mirrored again inside the enclave. oc-mirror (v2, mirror to disk) runs in the build job with `registries.conf` sending Red Hat's two registries to the approved registry, by digest only. Its image set config is the reviewed entry's, kept to what the lock names, so a target gets only its operators. The job checks the archive against the lock and the vetted set, and every image must be in the approved registry. The vetting enclave has no route out, so nothing can come from Red Hat. The job also fails if oc-mirror's log names any host outside a short allowed list. The log shows image names, not the host the bytes came from, so it can't be held to the approved registry's name alone.
   - **Two catalog digests.** oc-mirror rebuilds the filtered catalog. So the bundle records the approved catalog the config pins (`catalog_digest`) and the rebuilt one that a target will see (`rebuilt_catalog_digest`). Disk-to-mirror on the target must use the second.
   - **The bundle holds re-mirrored tars.** The lock's archive hashes are the DMZ's tars. They are not in the bundle, so an import must not look for them there.
   - How it works, and what was proven live, is in [docs/as-built/08-bundle-build.md](../../../03-as-built/08-bundle-build.md).
7. **Cross into each target (one way).** Each target gets its own media.
   *In the proof of concept* (P1-F0-S5): target A's media is `m2`, a 64 GB virtual disk (VHDX) with XFS, label `SC-M2`. It is attached to one VM at a time. It goes from vet-git01 to tgta-import01 and nowhere else, and tgta-import01 mounts it read-only. It comes back only by being wiped: the script deletes the file and makes a new one, so nothing from the target reaches vetting. `Move-TransferMedia.ps1` is the only tool that moves it. Each move adds a line to a custody log on the Windows host, the courier. The line names the bundle by the SHA-256 of its manifest and holds the hash of the line before it, so an edited line shows. The live run is in [05](../../../03-as-built/05-lab-and-operations.md).
   *In the proof of concept* (P1-F6-S3): a `write-media` job in the `release` project writes one sealed bundle to `m2`. A person plays it by hand, on its own locked runner, which is the only one that can reach the media. The job checks that the build record says the bundle is sealed and that staging matches the record's manifest hash. It checks that the media is empty and has room. It copies into `<name>.partial`, runs `sha256sum --check` on the media, and compares the media's manifest hash with the record. Then it renames the folder and records the write on a `transfers` branch with its own token, scoped to that one job. It never erases the media, except its own same-name `.partial` folder after a killed run. A person then moves the media to tgta-import01. The write follows the lab's quiet windows as a rule for people, and the code does not check them. It is in [docs/as-built/08-bundle-build.md](../../../03-as-built/08-bundle-build.md).
8. **Import and serve (target).** An import station in each enclave:
   - checks the bundle signature against a key installed there in advance;
   - checks every file hash;
   - confirms the bundle number follows the last one imported, so bundles can't be skipped or replayed;
   - only then loads content into the local services (next sections);
   - fails closed: if any check fails, nothing loads;
   - logs every import to the enclave's SIEM.

   *In the proof of concept* (P1-F7-S2): `import-bundle` on tgta-import01 is built, unit-tested and proven live. Run 2 on 2026-11-30 imported `target-a-2026.11-3` at 06:13 UTC. Five paths are not yet proven live ([#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163)). It does the hash check, the all-or-nothing load and the logging above. It does not do the signature check or the bundle-number check, which wait for Phase 2. Its record goes to the host's journal, not a SIEM.
   - **The operator's steps.** Move `m2` to tgta-import01, run `sudo /var/usrlocal/sbin/import-bundle`, and read the exit status and the result line. The command finds the one bundle on the media, so the operator types no name. It lives in `/var/usrlocal/sbin` because the bootc image's `/usr` is read-only, and sudo's `secure_path` leaves that folder out, so the operator uses the full path. `imported` followed by a `COMMIT_FAILED` line means the alias check failed, and the station's README says what to do. It exits 0 for `imported` and `already-imported`, 1 for any other failure including `COMMIT_FAILED`, and 2 for a missing root or a usage error.
   - **Refusals before any write.** The media is mounted read-only, and nothing is written to the store until every check passes. `NO_BUNDLE` covers no bundle folder, a `MEDIA-ID` that doesn't say `m2`, and any `.partial` folder, which is an unfinished write. `MANY_BUNDLES` covers two bundle folders. A changed byte is `HASH_MISMATCH`. A file that the hash list doesn't name, or a link or pipe, is refused. A duplicate `(catalog, ref)` in the lock is `BAD_MANIFEST`, because the import tags `<catalog>:<ref>` and two platforms would collide. Phase 1 builds `linux/amd64` only. A bundle name that was imported from other content is `NAME_REUSED`, and the same bundle again is `already-imported`.
   - **The closure gate.** After the load and before the alias moves, a plain AlmaLinux 10.3 container asks dnf to resolve every package in the bundle's repos. It reads them from the target's Nexus, at the bundle's own path, with GPG on and the bundle's own key. The solve uses each bootc image in the bundle as its baseline, as the release build does, because the bootc pilot is built from those images. A package-mode host is not a baseline, so its own install is the proof of closure for it. A bundle with no bootc image is `NOT_CLOSED`. A missing dependency is `NOT_CLOSED`, and the load is rolled back. Pilots never see a bundle that won't install. The check proves dependencies and serving. It does not check each package's signature, which happens at install on the pilot.
   - **Commit and rollback.** Each image gets its tag, and each catalog's highest version gets `stable`. Then the stable alias is written in place, and the wrapper checks each repo through it. A rollback deletes only what the run's journal lists, by id and never by digest, and then compares a snapshot with the one taken before. If a rollback can't finish, the record says `ROLLBACK_INCOMPLETE`.
   - **A known gap.** If the alias check fails after the commit, only the alias is put back. The tags, the raw files and the `imported` marker stay, so a hand clean-up comes before a re-import. A full rollback is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163), and more platforms are issue [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164).
   - How it works is in [docs/as-built/06-target-a-store.md](../../../03-as-built/06-target-a-store.md), and the code and every result code are in [lab/import-station/README.md](../../../../lab/import-station/README.md).

   ```mermaid
   flowchart LR
     B["Bundle on m2<br/>read-only"] --> V["Verify<br/>no writes"]
     V -->|"a check fails"| X["Refused<br/>store unchanged"]
     V --> L["Load<br/>journal, then writes"]
     L --> C{"Closure<br/>every package installs"}
     C -->|"NOT_CLOSED"| R["Rollback<br/>by recorded ids"]
     L -->|"a fault"| R
     C -->|"closed"| M["Commit<br/>tags and alias"]
     M -->|"a fault"| R
     M --> I["Imported<br/>pilots can read it"]
   ```

   *In the proof of concept* (P1-F8-S1): tgta-pilot01 is a package-mode pilot, and it patches from the imported bundle. A play first checks each vendor key against the catalog's pinned fingerprint, and imports none unless all pass. It then writes a repo file for the four repos at the stable alias, with `gpgcheck=1`. The owner runs `dnf upgrade --advisory`, and `rpm -K` passes on each new package. This is proven live on bundle `target-a-2026.11-3`. The runner install, which is the closure proof, is also proven: on 2026-11-30 it installed `gitlab-runner-19.6.1-1` from bundle `target-a-2026.11-4`, with all 68 packages from target A's repos. The runner needs `tar`, and bundle -3 had none. Catalog change #111 added it. The upstream closure checks solve against bootc images, which ship `tar`, so only the pilot's own install proves closure for a package host. The page is [docs/as-built/09-pilots-and-gate-1.md](../../../03-as-built/09-pilots-and-gate-1.md), and the owner's steps are in [docs/runbooks/patch-a-dnf-host.md](../../../04-runbooks/patch-a-dnf-host.md).

**Why bundles carry only changes:** the builder knows each target's last imported lockfile, so a monthly bundle carries only new files. A first-time load or rebuild uses a full bundle built from the same lockfile.

## Trust model: keys, signatures and verification

The whole design rests on two of the program's own keys, both held in the Thales HSM and never exported. Each one makes a different claim.

| Key | Where it lives | What its signature claims | Used by |
|---|---|---|---|
| Promotion key | HSM, vetting enclave | "This file passed vetting." | Promotion pipeline only |
| Bundle key | HSM, vetting enclave | "This bundle was built for target X from vetted files." | Bundle builder only |
| Vendor keys | Fingerprints pinned in the catalog | "The vendor published this." | Checked in the DMZ and again in vetting |

**Why two keys, not one:** if the bundle builder is compromised, it still can't mark a file as vetted. It can only package files that already carry the promotion signature, and the import station checks both.

**The HSM protects the keys from being copied, not from being used.** Only two jobs can ask it to sign: the promotion job and the bundle builder. Each signs only after its approval step, neither runs the analysis tools, and every signing request is logged. A compromised analysis worker has no route to either.

**Signing tool:** cosign signs container images and files with keys held on a PKCS#11 token, which the Thales HSM provides. Note that PKCS#11 support needs a cosign build with the `pkcs11key` tag ([Sigstore](https://docs.sigstore.dev/cosign/signing/pkcs11/)). Key generation and rotation use two-person control.

**Trust anchors in each target:** the two public keys are installed on each import station by configuration management. This works now, without an enterprise PKI trusted across enclaves. When that PKI exists, reissue the keys as code-signing certificates under it. The checks themselves don't change.

**Recall without CRLs:** distributing revocation lists across air gaps is unreliable. Instead, each bundle carries a signed recall list of file hashes that have been withdrawn, for example a patch a vendor pulled. The import station blocks or removes those files from local services.

**What is checked where:**

| Check | DMZ | Vetting | Target import |
|---|---|---|---|
| Vendor signature or hash | Yes | Yes, again | Covered by promotion signature |
| Promotion signature | — | Applies it | Yes |
| Bundle signature | — | Applies it | Yes |
| Every file hash | Records | Yes | Yes |
| Bundle sequence | — | — | Yes |

## Platform-specific handling

The bundle model is the same for every platform. Only the tool at each end changes.

| Platform | Acquire with (DMZ) | Carried as | Served in target by | Rationale and notes |
|---|---|---|---|---|
| RHEL 8, 9, 10 | `reposync --download-metadata` from the Red Hat CDN | Repo trees with Red Hat's metadata intact | Static repo content: a raw repository in the local store, or plain HTTPS | Keeps errata and module data, so `dnf updateinfo` and security reporting work. Avoid Nexus yum-hosted repos for RHEL: Nexus rebuilds the metadata and does not support Yum v4 features ([Sonatype](https://help.sonatype.com/repomanager3/nexus-repository-administration/formats/yum-repositories)). |
| Windows 11 and Server | An upstream WSUS syncing only the products and classifications in the catalog | WSUS metadata export plus the update files the lockfile lists | A disconnected WSUS per enclave; approvals set by script from the lockfile | WSUS is the documented offline path. It is deprecated but still supported, and Microsoft kept driver sync in April 2025 after pushback over disconnected use ([Microsoft](https://techcommunity.microsoft.com/blog/windows-itpro-blog/-/4401042)). Metadata is small, so each enclave gets all of it but only the update files it needs. |
| OpenShift | `oc-mirror` (v2), mirror to disk, covering every target's needs combined | Mirrored images into the approved registry, then a per-target oc-mirror archive | `oc-mirror` disk to mirror into the target's local registry | Each target's oc-mirror config comes from its manifest, so it gets only its release and operators. oc-mirror also generates the cluster's mirror and catalog settings. |
| vSphere 6.7 and 7 | Broadcom offline bundles or depot | Raw files | vLCM / Update Manager offline import, or an HTTP depot from the local store | Both are past general support: 6.7 in October 2022 and 7.0 on October 2, 2025 ([Broadcom](https://knowledge.broadcom.com/external/article/415405/end-of-general-support-for-vsphere.html)). The catalog flags them, and content only flows if an extended support contract supplies it. |
| Other images | `skopeo copy` by digest, plus vendor signatures where published (cosign), for the platforms the catalog lists | Container image archives | The target's local registry | Copying by digest (the image's hash) stops a tag from silently changing. The index the catalog pins is checked, and is what a vendor signature covers. Copying only the listed platforms keeps a drop to about a third of a copy of every platform. |
| Other COTS and FOSS (Splunk apps, Ansible collections, ISOs, firmware) | HTTPS or the vendor portal, checked against the vendor hash or signature | The native format where one exists, otherwise raw | Hosted repositories in the local store, by format | One path for the long tail, instead of one-off USB transfers. |

**Local store per enclave:** a small Nexus Pro instance (container registry, raw and other hosted formats) plus WSUS, fed only by the import station. Nothing inside the target writes to it.

*In the proof of concept* (story P1-F7-S1): target A's store is Nexus **CE** 3.98.3 on tgta-import01, with two hosted repositories, `docker-hosted` and `raw-hosted`. There is no yum-hosted repository, because Nexus would rebuild the yum metadata and the vendor's errata and the bundle's hashes would be lost. Static RPM trees go in `raw-hosted`. Only the account `import` can write. Pilots read with no login, limited to a read-only role. Caddy answers only target A's hosts and the management host, and any other client gets 403, until firewall zones exist. Writes are checked live: `import` can add, and anonymous users and a read-only account can't. The import station (P1-F7-S2) loads it, and since 2026-11-30 it holds bundles `target-a-2026.11-3` and `-4`. tgta-pilot01 patches from the alias, which points at -4 (P1-F8-S1). WSUS is not built.

*In the proof of concept* (P1-F8-S2): Since 2026-11-30, the "Other images" row works end to end on one host. The bootc pilot tgta-pilot02 pulled `gitlab-runner-image` from the target's registry by the digest in the bundle's `resolved.yaml`. It ran the image with no network and printed version 19.6.1. A pull of `busybox`, which the bundle does not carry, failed with "manifest unknown". Every name is fully qualified, so no registry list is needed. No image signature is checked and podman's config is unchanged. Both wait for Phase 2. The page is [docs/as-built/09-pilots-and-gate-1.md](../../../03-as-built/09-pilots-and-gate-1.md), and the service owner's steps are in [docs/runbooks/pull-an-approved-image.md](../../../04-runbooks/pull-an-approved-image.md).

*In the proof of concept* (P1-F8-S3): Since 2026-11-30, an image-mode host patches from the target's registry too. The bootc pilot tgta-pilot02 moved from the lab's own image to the vendor AlmaLinux bootc image in the registry. It then followed the registry's `:stable` tag, upgraded with `bootc upgrade` and rolled back with `bootc rollback`. The rollback pulled nothing, because the old image was on disk. An image-mode host that changes image lineage must first keep its trust anchor and its update policy in its own `/etc`. bootc merges `/etc` when the image changes, and the vendor image has neither the lab CA nor a masked update timer. A prep step writes them first. The vendor image has no firewalld, and the pilot is exempt from the zone firewall, but the enclave's nftables unit still loads. The vendor's update timer stays masked, so the pilot does not upgrade or reboot on its own. A new minor release, such as 10.4, is a new repository, so each host needs one `bootc switch` then. No image signature is checked and no other registry is blocked. Both wait for Phase 2. The page is [docs/as-built/09-pilots-and-gate-1.md](../../../03-as-built/09-pilots-and-gate-1.md), and the owner's steps are in [docs/runbooks/upgrade-an-image-mode-host.md](../../../04-runbooks/upgrade-an-image-mode-host.md).

*In the proof of concept* (P1-F8-S5): Since 2026-11-30, the OpenShift row works on target A. Disk-to-mirror runs on tgta-import01 with no internet. `ocp-load` reads the bundle's archive from the store, loads it into the target's registry under `ocp/`, and checks that every cluster file names only that registry. It then reads each image back by digest. On bundle `target-a-2026.11-4` the load took 39 seconds and served four images, and a pilot read each by digest with no login. oc-mirror pushes a rebuilt catalog, so the check uses the rebuilt digest and not the pinned one. A failed load puts moved tags back and deletes no image by digest. There is no cluster in the lab, so nothing applies the files. No image signature is checked yet, which is Phase 2. The page is [docs/as-built/09-pilots-and-gate-1.md](../../../03-as-built/09-pilots-and-gate-1.md), and the operator's steps are in [docs/runbooks/load-openshift-content.md](../../../04-runbooks/load-openshift-content.md).

## Configuration management and version control

Each target system's software baseline is a tagged lockfile, and each bundle number maps one-to-one to that tag. That single link is what makes COTS and FOSS controllable the same way as the program's own code.

**Configuration items under control:** catalog entries, system manifests, lockfiles, bundles, pipeline code and the public trust anchors.

**Traceability chain.** Any installed file can be walked back to its source:

1. File on a host (hash)
2. Bundle that delivered it (import record in the target's SIEM)
3. Lockfile tag for that bundle (Git)
4. Manifest commit and the merge request that approved it (Git)
5. Vetting attestation, signed (approved store)
6. Acquisition record: vendor source, time and vendor signature check (approved store)

**Status accounting: three answers per system.**

| Question | Answered by |
|---|---|
| What is approved? | The manifest and lockfile in Git |
| What was delivered? | The last bundle the import station accepted |
| What is installed? | Host facts and vulnerability scan results |

Any difference among the three is drift, and it gets reported. Comparing what was delivered with what is installed catches software that arrived outside the pipeline.

**Rollback:** the approved store keeps prior baselines. Each target keeps its current and previous bundle locally, so it can roll back without a new crossing.

**SBOM search:** every bundle carries SBOMs. Collected per system, they answer "do we run package X, version Y, anywhere?" in minutes, without new scans or a round of emails.

## Alignment to frameworks

The design maps directly onto the NIST SP 800-53 Rev. 5 controls that RMF assessors already test. The case to the ISSOs can be made in their own control language.

| Control or practice | What the design provides |
|---|---|
| CM-2 Baseline Configuration | A tagged lockfile per system is its software baseline |
| CM-3 Configuration Change Control | Manifest changes go through merge requests with required approvers |
| CM-8 System Component Inventory | SBOMs per bundle, reconciled against what is installed |
| CM-14 Signed Components | Promotion and bundle signatures are checked before anything installs |
| SI-7 Software, Firmware and Information Integrity, and SI-7(15) Code Authentication | Hash and signature checks at vetting and at every import |
| SR-3 Supply Chain Controls and Processes | One defined path, with no side door |
| SR-4 Provenance | Acquisition record, vetting attestation and bundle chain for every file |
| SR-11 Component Authenticity | Vendor signatures checked twice, and the catalog pins the vendor keys |
| NIST SP 800-218 (SSDF) PS.2, PS.3 | Release integrity can be verified, and baselines are archived and protected |
| NIST SP 800-218 (SSDF) PW.4 | Third-party software is acquired from vetted sources only |
| SBOM (SPDX or CycloneDX) | Syft generates both formats |

The program's own container builds join the same approved store later, using the same signing and checks. One supply chain story then covers both acquired and built software.

## Phased roadmap

Build it in three phases. Phase 1 alone already replaces ad hoc USB transfers with a repeatable, hash-checked path. Each later phase adds guarantees without reworking what came before.

<!-- Diagram: roadmap · 3 phases, 2 gates. Redrawn as Mermaid from archive/cross-enclave-fig2-roadmap.png. Changed 2026-11-21: "data diode" removed from Phase 3 (crossing 1 is a network push). -->
```mermaid
---
title: Each phase is usable on its own; a gate proves it before the next starts
---
flowchart LR
  P1["<b>Phase 1: Foundation</b><br/>Catalog and manifests in GitLab<br/>DMZ acquire, vendor sig checks<br/>Vetting enclave and store<br/>Image SBOMs and vuln report<br/>Hash list on every crossing<br/>One pilot target"]
  G1{"<b>Gate 1</b><br/>Pilot patched<br/>from a bundle"}
  P2["<b>Phase 2: Trust</b><br/>HSM promotion and bundle keys<br/>RPM and raw SBOMs, licence checks<br/>Vetting attestations<br/>Import stations fail closed<br/>Lockfile baselines per system<br/>All targets onboarded"]
  G2{"<b>Gate 2</b><br/>Only signed<br/>bundles import"}
  P3["<b>Phase 3: Automate</b><br/>Automated policy gates<br/>Change-only bundles<br/>Three-way drift reporting<br/>Signed recall lists<br/>Internal builds"]
  P1 --> G1 --> P2 --> G2 --> P3
  style G1 fill:#e3eefb,stroke:#1a73e8
  style G2 fill:#e3eefb,stroke:#1a73e8
```

*Figure 2. Roadmap · 3 phases, 2 gates.*

Phase 1 deliberately starts with hash lists rather than signatures. That proves the pipeline and the bundle format first, then Phase 2 adds keys to a working system instead of to a design.

## Phase 1 as built

The proof of concept in [lab/](../../../../lab/) built Phase 1 on one Windows PC. Each stage has a page in [docs/as-built/](../../../03-as-built/README.md):

| Page | What it covers |
|---|---|
| [01](../../../03-as-built/01-control-plane.md), [02](../../../03-as-built/02-dmz-acquire.md) | The catalog and manifests, and the DMZ acquire |
| [03](../../../03-as-built/03-crossing-1-and-intake.md), [04](../../../03-as-built/04-vetting-recheck.md) | Crossing 1 and the intake, and the vetting re-check |
| [05](../../../03-as-built/05-lab-and-operations.md), [06](../../../03-as-built/06-target-a-store.md) | The lab and its operation, and target A's store |
| [07](../../../03-as-built/07-promote.md), [08](../../../03-as-built/08-bundle-build.md) | Promotion, and the bundle build with its media write |
| [09](../../../03-as-built/09-pilots-and-gate-1.md) | The three pilots, the OpenShift load and the Gate 1 walk |
| [10](../../../01-overview/03-small-wins.md), [11](../../../03-as-built/11-lab-vs-production.md) | Starting from zero in eight small wins, and where the lab stands in for production |
| [12](../phase-1-pages/12-design-docs-reconciled.md) | Design docs 01-17, reconciled with the build |

**Gate 1 walk.** The walk follows one installed file, `/usr/sbin/nginx`, and one booted image back to the vendor in 16 links. It ran live on 2026-11-30 and printed `TRACE OK 16/16`. The steps are in the runbook [Walk the Gate 1 chain by hand](../../../04-runbooks/gate-1-trace.md). Gate 1 itself is for Joe to declare.

**Snapshots.** [snapshots/](../../../../snapshots/README.md) holds readable copies of the lab as built. The first is both lab GitLabs, taken on 2026-12-04 (PC-F1-S1). A scan cleared it of secrets before it was committed. The rest of the lab, taken the same day, is in [snapshots/2026-12-04/lab](../../../../snapshots/2026-12-04/lab/README.md) (PC-F1-S2): host configs, Nexus setup, versions, Hyper-V and a proof run that passed 20 of 20. Its `compare.txt` shows one `UNPINNED` image, the registry on bootc-lab-pxe.

**Where the lab differs from the design:**
- **Stand-in hosts.** AlmaLinux stands in for RHEL, and one Windows PC runs every VM. Host rules stand in for the zone firewall.
- **Unsigned records.** Every record is plain JSON, and every PASS is a hash match. Nothing is signed until Phase 2, so the walk shows that records agree, not who wrote them.
- **One target.** Only target A exists, with one package-mode pilot and one image-mode pilot.
- **No cluster.** The lab has no OpenShift cluster. The files are checked as text and as pulls, and nothing applies them.
- **The pilot repo names `current`.** The pilot's repo file points at a moving alias, not at a bundle. The walk matches an install to its bundle by time.

**Known limits, each with an open issue:**
- [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109): the DMZ host holds the lab registry's push login, which is a way around the zone firewall.
- [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95): an OpenShift `passed` is weaker than an image or RPM `passed`. Vetting counts archive images that no pin reaches, but does not reject them.
- [#157](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/157): the transfer media's custody log was cut to one line on 2026-11-28, and the cause is unknown.
- [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180): the import's rollback can report `ROLLBACK_INCOMPLETE` while Nexus's index catches up, so it is only half proven.

## Risks and items to validate

None of these change the architecture. Each is something to prove in the pilot, or a known cost to plan for.

| Item | Why it matters | Mitigation or validation |
|---|---|---|
| oc-mirror from the approved registry | The design re-mirrors each target's subset from the approved registry, not from Red Hat | Prove in the pilot that oc-mirror v2 can use the approved registry as its source. Fallback: the DMZ builds one oc-mirror archive per target, and each is vetted. *In the proof of concept* (P1-F6-S4): **settled, the first way works.** A spike on 2026-11-29 ran mirror to disk in the enclave with the approved registry as the only source. The run took 15 seconds and about 1.1 GiB of memory. It needed only a `registries.conf` that mirrors Red Hat's two registries, and Joe accepted the result the same day. The fallback was not built. The live bundle build then made target A's archive: 5.1 GB, four images, from the approved registry. P1-F8-S5 then loaded that archive into target A's registry with no internet, and a pilot read every image by digest (2026-11-30). oc-mirror's log never names the approved registry, so the job instead fails on any host outside a short allowed list. oc-mirror also rebuilds the catalog, so the bundle records both digests. |
| Network path into the vetting enclave | It is a connection from an internet-facing zone into the enclave that decides what is trusted | One firewall-allowed flow, opened by the DMZ only, to a single intake endpoint. The DMZ's credential is write-only to the intake. The intake is a minimal service that only accepts bytes; checking happens in a separate job the DMZ can't reach. Every drop is hash-checked at intake and re-vetted from scratch; the DMZ's verdicts are never trusted. Connections are logged, and denied attempts are alerted on. Needs ISSO acceptance in place of media. |
| RHEL as static repos | Errata and module data must survive the trip | Prove `dnf updateinfo` and module streams work on a target host reading from the raw repository. *In the proof of concept* (P1-F8-S1): **errata survive, and modules are not testable on EL10.** On 2026-11-30 tgta-pilot01 read `updateinfo` from the bundle, listed `ALSA-2026:100744` for three nginx packages, and upgraded them by that advisory. No `repomd.xml` in the bundle lists module data, because AlmaLinux 10 ships no module streams, and `dnf module list` printed only a deprecation warning. Modules need an EL8 or EL9 host, and the lab has none. The Gate 1 walk then traced the patched file back to the vendor's key (P1-F8-S4). So errata are **proven for `dnf updateinfo` and `dnf upgrade --advisory`**, and module streams are not applicable on EL10. Module streams are still unproven on RHEL 8 and 9. |
| WSUS is deprecated | No new features; Microsoft has not given a removal date | WSUS sits only at the acquire and serve ends, so swapping it later leaves the pipeline untouched |
| Vetting parses hostile content | Scanner and unpacker bugs are the likeliest way in for content-borne attacks, and the enclave holds the signing path | Analysis in disposable workers with no network and no route to the signing service; promotion and signing are separate jobs behind a person's approval; keys never leave the HSM. *In the proof of concept,* `clamscan` runs in the vetting job's own container, with a memory cap. A worker with no network waits for the zone firewall or Phase 2 (P1-F4-S2). The SBOM and scan tools (P1-F4-S5) also run in that container, each in its own network namespace with no way out. |
| Single vetting enclave | It is the chokepoint for every patch | Rebuild it from code, back up the approved store and HSM keys, and write the recovery procedure |
| First-load size | Full RHEL 8, 9 and 10 repos plus Windows content is a large first transfer | Size the media for the first full bundle; monthly bundles carry only changes |
| vSphere 6.7 and 7 | No vendor fixes without an extended support contract | Record it as an accepted risk until the upgrade |
| Cold start after a power loss | Enclave hosts depend on each other. Addresses and installs come from the provisioning server, and pipelines need GitLab and the store. A service that works only when started warm can fail quietly after a site-wide power cut | Write down the power-on order: the provisioning server first on and last off. Check the result with a read-only health check. Prove recovery with a real cold boot, not a service restart. *In the proof of concept* (P1-F0-S6): the lab's DHCP failed on the first cold boot of the provisioning VM. It started before its network interface existed, so it now waits for it (`bind-dynamic`). A full shutdown, a host restart and a start-up then kept all data and passed every check. |
| Vendor phone-home in air-gapped enclaves | Some products must report to their vendor to keep working. Nexus Repository 3.97.0 and later send "required base telemetry" every day. After a grace period of failed reports (Pro 45 days; Community Edition 30 days from 3.98) the instance goes **read-only**. That would hit the vetting enclave's store and every target's import-station Nexus | Joe's team has discussed air-gapped operation with Sonatype, and it was clear. **Get it confirmed in writing for every enclave instance**: Sonatype's air-gapped offering (SAGE) or an exemption under the support entitlement. Treat "works fully offline, with no phone-home or licence check" as a selection criterion for every product placed in an enclave. Expect the enforcement to be older than the docs say: the read-only code (a 10-day Community Edition grace) is already in 3.94 to 3.96, whose notes mention only a notification. *In the proof of concept:* Community Edition has no exemption and pinning an older release doesn't avoid it, so the lab lets Nexus's telemetry out to Sonatype, and nothing else (issue #33). That is a home-lab-only exception, run through a telemetry-only proxy and recorded with its back-out steps; production must not copy it. Target A's Nexus (P1-F7-S1) uses the same proxy, behind its own switch, `target_store_telemetry`, and the same back-out applies. |
| Incomplete drops pile up on the intake | A failed run leaves parts with no `SHA256SUMS`, and the DMZ can't remove them because its account is write-only | The intake job removes an unsealed drop 24 hours after its newest file, and records it first (P1-F3-S2, proven in the lab) |
| Authorization paperwork | Not a technical blocker, but long lead time | Start early: ISSO acceptance of checks at import in place of re-scanning, toolchain approval, and the DMZ connection |

## Sources

- [Sonatype: Yum repositories](https://help.sonatype.com/repomanager3/nexus-repository-administration/formats/yum-repositories): Nexus regenerates hosted Yum metadata and does not support Yum v4 features
- [Microsoft Windows IT Pro Blog, April 2025](https://techcommunity.microsoft.com/blog/windows-itpro-blog/-/4401042): WSUS is deprecated but supported; driver sync kept after disconnected-use feedback
- [Broadcom KB 415405](https://knowledge.broadcom.com/external/article/415405/end-of-general-support-for-vsphere.html): vSphere 7.0 general support ended October 2, 2025
- [Sigstore: cosign with PKCS#11 tokens](https://docs.sigstore.dev/cosign/signing/pkcs11/): HSM-backed signing of images and files; needs a build with `pkcs11key`
- Control identifiers are from NIST SP 800-53 Rev. 5 and SP 800-218, cited from working knowledge, not from pages opened for this doc.
