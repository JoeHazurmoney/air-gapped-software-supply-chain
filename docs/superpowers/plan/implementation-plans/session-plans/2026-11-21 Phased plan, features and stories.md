---
type: Plan
description: "Cross-Enclave supply chain: phased plan, features and stories (home-lab PoC): Claude plan-mode plan."
tags: [architecture-software-supply-chain, plan, implementation-plan]
projects: [architecture-software-supply-chain]
status: archived
source: "~/.claude/plans/both-prs-are-merged-gentle-puddle-of-28d45b14-115c-4ea5-8573-345c6e9c4d91.md"
source_date: 2026-11-21
found: "~/.claude/plans (plan mode)"
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-26T07:43:48-07:00}
---
# Cross-Enclave supply chain: phased plan, features and stories (home-lab PoC)

## Context
Step 1 (acquire01, the DMZ host) is merged. bootc-airgap PR #6 is merged as `611fee8`. The next work is the **vetting enclave**, using the Cross-Enclave docx as the guide rail.

Before building more, you asked for:
- a phased plan covering the whole docx, split into features and stories;
- diagrams, so you can check the architecture matches your goal;
- the features and stories kept in Obsidian;
- a GitHub issue for each story when we start it, linked back to its Obsidian story;
- `implementation-notes.md` kept accurate, so we can later reverse-engineer a "straight shot" backlog.

The docx becomes Markdown in the repo and is the living design. The .docx moves to `archive/`. Docs 01-17 are reconciled at the end.

**Your decisions so far:**
- The DMZ catalog and acquire CI run on GitHub Actions (this private repo), with an ephemeral self-hosted runner on acquire01.
- GitLab CE lives only in the vetting enclave.
- Ecosystems:
  - OCI images.
  - RPM, as a *representative subset*: BaseOS, AppStream, CRB (CodeReady) and EPEL, plus the GitLab EE RPM and the gitlab-runner RPM.
  - The GitLab EE container image and the gitlab-runner container image.
  - Raw files.
  - **OpenShift via oc-mirror v2**, using real Red Hat content with your pull secret. We prove the mirror only, with no cluster in the lab.
- Gate 1 proves **both** a dnf (package-mode) pilot and a bootc pilot.
- **Space is constrained.** Prove the architecture with *representative* content manifests. Big items stay in the manifests but are **commented out**, with their measured size noted beside them.

This is what you review now. Once approved, it is written into Obsidian, where we iterate.

---

## 1. Lab architecture (target end of Phase 1)

```mermaid
flowchart TB
  internet["Vendor sources: AlmaLinux mirrors, EPEL, packages.gitlab.com, registry.redhat.io, quay.io, docker.io, HTTPS"]
  gh["GitHub (private repo): catalog/ + acquire workflow"]
  subgraph WIN["Windows PC (Hyper-V)"]
    subgraph DMZ["DMZ: untrusted, holds no keys (10.77.0.120-129)"]
      acq["acquire01 .120 (exists)<br/>ephemeral GitHub Actions runner (container)<br/>skopeo, dnf download, curl, oc-mirror"]
    end
    subgraph VET["Vetting enclave: no internet (10.77.0.130-139)"]
      git["vet-git01 .130<br/>GitLab CE + GitLab runner<br/>catalog copy, manifests, vetting/bundle jobs<br/>import station for media"]
      store["vet-store01 .131<br/>Nexus CE: quarantine + approved repos"]
    end
    subgraph TGT["Target A: no internet (10.77.0.140-149)"]
      imp["tgta-import01 .140<br/>import station + local Nexus CE (registry, raw/RPM)"]
      p1["tgta-pilot01 .141<br/>package-mode AlmaLinux: dnf"]
      p2["tgta-pilot02 .142<br/>bootc host: bootc upgrade"]
    end
    pxe["bootc-lab-pxe .10<br/>PXE, lab registry, Ansible (management only)"]
    m1[("transfer VHDX #1<br/>'USB' DMZ to vetting")]
    m2[("transfer VHDX #2<br/>'USB' vetting to target A")]
  end
  internet --> acq
  gh <--> acq
  acq -->|write drop + hash list| m1 -->|detach/attach, one way| git
  git <--> store
  git -->|write bundle + hash list| m2 -->|detach/attach, one way| imp
  imp --> p1
  imp --> p2
  pxe -. provision and manage .-> acq & git & store & imp & p1 & p2
```

**Lab stand-ins:**

| Docx says | Lab uses | Why |
|---|---|---|
| RHEL 8/9/10 | AlmaLinux 10.2 | No subscription needed (decision 1.1) |
| Apricorn USB, later a data diode | A VHDX moved between VMs by `Move-TransferMedia.ps1`, one way by procedure. A diode simulation comes in Phase 3. | |
| Separate enclave networks | One private switch, `bootc-lab`, with firewalld enclave zones | Each host accepts only its own enclave plus the management host. PXE still works. |
| Nexus Pro | Nexus CE | CE has no staging "move", so promotion is upload-to-approved, verify the hash, then delete from quarantine |
| GitLab EE with required approvers | GitLab CE | Protected main, merge only by MR, maintainers only. The required-approver gap is recorded. |
| Thales HSM (Phase 2) | SoftHSM2 over PKCS#11 | cosign built with `pkcs11key`. A YubiKey would also work. |
| Full reposync | A representative RPM subset | See below |

RAM for the new VMs is about 18 GB (vet-git01 6, vet-store01 4, tgta-import01 4, pilots 2 each). About 23 GB is free now.

**RPM subset design** (this departs from the docx, and the departure is recorded):
- The catalog channel resolves to a pinned package list per repo, including **an older and a newer version of one package that has an AlmaLinux advisory**, so the pilot has something real to patch.
- Packages are fetched with `dnf download` and GPG-checked against the pinned vendor key.
- The vendor `updateinfo` is filtered to the subset.
- In the bundle, the repo is rebuilt with `createrepo_c`, plus `modifyrepo_c updateinfo`. The vendor package signatures stay valid (`gpgcheck=1`); `repo_gpgcheck` is not possible on rebuilt metadata.

**OpenShift with oc-mirror v2** (this also proves the docx risk item "oc-mirror from the approved registry"):
1. In the DMZ, oc-mirror runs **mirror-to-disk** from an `ImageSetConfiguration` that is generated from the catalog. The output goes into the drop.
2. In the vetting enclave, the archive is quarantined and vetted (the image digests are checked). Then **disk-to-mirror** loads it into the approved registry, Nexus docker-hosted.
3. For each target, **mirror-to-disk with the approved registry as the source** builds a per-target archive from that target's manifest. This is oc-mirror v2's enclave mode, which needs no internet. The archive goes into the bundle.
4. On the target, **disk-to-mirror** loads it into the target registry.
5. With no cluster in the lab, "consumed" means: the generated IDMS, ITMS and CatalogSource reference only the target registry, and `oc-mirror`'s own `--dry-run` from the target registry is clean.

The pull secret is a GitHub Actions secret, used only by the acquire job. It is an access credential, not a signing key, so principle 6 still holds.

### Disk sanity check (estimates, compressed; measured in story P1-F1-S0 before anything is pulled)

| Content | Default | Approx. size |
|---|---|---|
| RPM subset: BaseOS, AppStream, CRB, EPEL (~60 packages, including an old/new advisory pair) | on | ~0.3 GB |
| GitLab EE RPM and gitlab-runner RPM | on | ~2 GB |
| GitLab EE image and gitlab-runner image | on | ~1.6 GB |
| almalinux-bootc base image, 2 digests (bootc pilot) | on | ~1.5-2 GB |
| Raw files and the ClamAV database | on | ~0.4 GB |
| oc-mirror: a filtered `redhat-operator-index`, one small operator on one channel at a pinned version, plus `additionalImages` | on | ~2-6 GB (measured by dry run) |
| oc-mirror: one OCP release payload | **commented out** | ~12-15 GB per release ([Red Hat 4.17 docs](https://docs.redhat.com/documentation/openshift_container_platform/4.17/html/disconnected_environments/mirroring-in-disconnected-environments): ~12 GB; [OCPSTRAT-2407](https://issues.redhat.com/browse/OCPSTRAT-2407): ~15 GB) |
| oc-mirror: `kubevirt-hyperconverged`, the docx's example operator | **commented out** | several GB (measured by dry run) |
| Full Red Hat operator catalog | never | ~350 GB+ (Red Hat: 358 GB for 4.17 release + operators) |

- **Acquired, active set:** about 8-12 GB.
- **On disk across the whole lab:** each byte lands about 5 times (media #1, vetting store, bundle staging, media #2, target store), plus the oc-mirror v2 cache. That makes **~50-70 GB**, plus ~60 GB of VM OS disks (dynamic VHDX), so **~110-130 GB in total**.
- **Uncommenting one OCP release** adds about 75-100 GB.
- C: has about 1.1 TB free, so the default set is comfortable.
- **Guard rails:**
  - The acquire job fails if a drop would exceed a configured budget (default 25 GB).
  - The acquire workspace is deleted after each run.
  - The transfer VHDXs are dynamic, capped at 64 GB.

## 2. End-to-end flow and what each phase adds

```mermaid
flowchart LR
  A["Acquire (DMZ)<br/>catalog-driven<br/>vendor sig/hash check<br/>acquisition records"] -->|"crossing 1<br/>P1: hash list"| Q["Quarantine<br/>import job only"]
  Q --> V["Vet<br/>P1: re-check vendor sigs, ClamAV, catalog match<br/>P2: Syft SBOM, Grype, license"]
  V --> P["Promote<br/>move to approved, no overwrite<br/>P2: promotion key signs attestation"]
  P --> B["Build bundle<br/>P1: full bundle, hash list<br/>P2: lockfile tag, bundle key signs<br/>P3: change-only, recall list"]
  B -->|"crossing 2<br/>per target"| I["Import + serve (target)<br/>P1: hash check<br/>P2: sigs, sequence, fail closed, SIEM log"]
  I --> C["Consume natively<br/>dnf, podman, bootc upgrade"]
```

## 3. Phases and gates (from the docx roadmap)

```mermaid
flowchart LR
  P1["Phase 1: Foundation<br/>catalog + manifests<br/>DMZ acquire, vendor sig checks<br/>vetting enclave + store<br/>hash list on every crossing<br/>one pilot target"] --> G1{{"Gate 1: pilot patched from a bundle<br/>(dnf host AND bootc host)"}}
  G1 --> P2["Phase 2: Trust<br/>HSM promotion + bundle keys<br/>SBOMs + vetting attestations<br/>import fails closed<br/>lockfile baselines<br/>all targets onboarded"] --> G2{{"Gate 2: only signed bundles import"}}
  G2 --> P3["Phase 3: Automate<br/>policy gates, change-only bundles<br/>3-way drift, signed recall lists<br/>internal builds, data diode, DMZ rebuilt every run"]
```

## 4. Phase 1 features and stories (detailed)

ID scheme: feature `P1-F2`, story `P1-F2-S3`. These don't collide with doc 17's F0.x/F1.x. The ACs below are one line each; the Obsidian notes get full user-story wording and ACs.

```mermaid
flowchart LR
  F0["P1-F0 Lab enclaves<br/>+ transfer media"] --> F1["P1-F1 Control plane"]
  F1 --> F2["P1-F2 DMZ acquire"] --> F3["P1-F3 Crossing 1<br/>+ quarantine"] --> F4["P1-F4 Vet"] --> F5["P1-F5 Promote"] --> F6["P1-F6 Bundle build"] --> F7["P1-F7 Target import<br/>+ serve"] --> F8["P1-F8 Pilots patched<br/>(Gate 1)"]
  F0 --> F3
  F0 --> F7
```

**P1-F0 Lab enclaves and transfer media**
- S1 Provision the vetting enclave hosts (vet-git01, vet-store01) with no keyboard input, using `pxe_hosts.yml` and `New-SupplyChainVm.ps1`. AC: hosts are up from `bootc/server:stable` with **no uplink**, and a check playbook passes.
- S2 Provision the target A import host and the bootc pilot (tgta-import01, tgta-pilot02). AC: same as S1.
- S3 Provision the package-mode pilot (tgta-pilot01). It starts with a spike: a Kickstart package install through `bootc_pxe`, or a cloud image. AC: dnf works and no repos are configured yet.
- S4 Enclave separation with firewalld. AC: the DMZ cannot reach the vetting or target hosts, vetting cannot reach target A, and management still works. Tests prove each of these.
- S5 Transfer media procedure (`Move-TransferMedia.ps1`). AC: a VHDX is attached to only one VM at a time; it moves source → destination only, never back; every move is logged as chain of custody.
- (Retro) acquire01 from step 1 maps here, as P1-F0-S0.

**P1-F1 Control plane: catalog and manifests**
- S0 Sizing spike, measured without pulling anything. It uses `oc-mirror --dry-run`, `skopeo inspect` layer sizes, `dnf repoquery` sizes and HTTP HEAD requests. AC: each catalog entry has a measured size, the active set is under budget, and the big items are commented out with their sizes noted.
- S1 Catalog schema plus CI validation in GitHub. AC: every entry has product ID, ecosystem, source, verification (key fingerprint or hash), license, support end and owner. A floating URL or a missing pin fails CI (the I1.1 lesson).
- S2 Initial catalog:
  - AlmaLinux 10 BaseOS, AppStream and CRB subsets
  - an EPEL 10 subset
  - GitLab EE RPM and gitlab-runner RPM
  - GitLab EE image and gitlab-runner image
  - two raw files (for example a tool release tarball with published checksums, and an Ansible collection)
  - `ocp-operators`: a filtered index plus one small operator
  - `ocp-release`, present but commented out

  AC: CI is green.
- S3 GitLab CE on vet-git01, with a runner. Projects: `catalog` (the reviewed copy), `manifests`, `bundles`. Main is protected and changes merge only by MR.
- S4 Target A system manifest, mixing pinned and channel entries, with a schema check in GitLab CI.
- S5 The catalog travels inward. AC: each drop carries a git bundle of the catalog; an MR merges it into the vetting copy; content not in the reviewed copy is rejected.

**P1-F2 DMZ acquire pipeline**
- S1 Ephemeral self-hosted GitHub Actions runner on acquire01: rootless podman, label `dmz`, one job per runner. AC: no signing keys are on the host.
- S2 OCI by digest with `skopeo`, and `cosign verify` where the vendor signs. AC: the digest is pinned and the result is recorded.
- S3 RPM subset: `dnf download` of the resolved list, a GPG check against the pinned key, and filtered updateinfo. AC: the old and new versions of the advisory package are both present.
- S4 Raw files over HTTPS. AC: verified against the vendor SHA-256 or signature.
- S6 OpenShift with oc-mirror v2, mirror-to-disk. The `ImageSetConfiguration` is generated from the catalog, and the pull secret comes from a GitHub Actions secret. AC: the archive and its image digests are recorded in the acquisition records, and a release toggle exists but is off.
- S5 Acquisition records and the drop. AC: there is a JSON record per file (source URL, time, vendor hash, check result, tool versions), and the drop has a SHA-256 hash list. The drop is written to media #1.

**P1-F3 Crossing 1 and quarantine**
- S1 Nexus CE on vet-store01. Quarantine repos (docker plus raw) are readable only by the vetting role. Approved repos have redeploy disabled.
- S2 Import job. AC: it verifies the drop hash list, rejects the whole drop on any mismatch, loads quarantine and records the drop.

**P1-F4 Vet** (GitLab pipeline)
- S1 Re-check every vendor signature and hash; the DMZ's verdict is not trusted.
- S2 ClamAV scan. The signature database is itself carried in as raw content.
- S3 Catalog match. AC: a file with no reviewed catalog entry fails.
- S4 Vetting record per file: hash, checks, results, tool versions, approver. It is unsigned in Phase 1.

**P1-F5 Promote**
- S1 Move from quarantine to approved by tag. AC: the file then exists only in approved, re-upload of the same path is refused, and files are addressable by hash.
- S2 OpenShift into the approved registry, using oc-mirror disk-to-mirror. AC: every mirrored image digest matches the acquisition record.

**P1-F6 Bundle build**
- S1 Resolve the target A manifest into a resolved list (a proto-lockfile) and commit it to GitLab.
- S2 Build a full bundle `target-a-<yyyy.mm>-<n>`. It contains RPM repos (createrepo_c plus updateinfo), OCI archives, raw files, the resolved list, the vetting records and a bundle manifest of every file's SHA-256.
- S3 Write the bundle to media #2.
- S4 Per-target OpenShift archive, built by mirror-to-disk **from the approved registry**, which is oc-mirror's enclave mode. The `ImageSetConfiguration` is generated from the target A manifest. AC: the archive contains only target A's operators and needs no internet. This answers the docx risk item; if it fails, the docx's fallback is recorded.

**P1-F7 Target import and serve**
- S1 Local Nexus CE on tgta-import01 (docker-hosted plus raw-hosted static RPM repos). AC: only the import station can write.
- S2 Import station. AC: it checks the bundle manifest hash list and every file, loads all or nothing, and writes an import record to the journal (the SIEM stand-in).

**P1-F8 Pilots patched: Gate 1**
- S1 dnf pilot. AC: repos point only at the target store; `dnf updateinfo` lists the carried advisory; `dnf upgrade` applies it, with gpgcheck on.
- S2 Container. AC: the pilot pulls gitlab-runner by digest from the target registry and runs it.
- S5 OpenShift content served. AC: disk-to-mirror into the target registry succeeds, the generated IDMS, ITMS and CatalogSource point only at the target registry, and the operator bundle images resolve by digest from there. There is no cluster; a cluster is a stretch item.
- S3 bootc pilot. AC: `bootc upgrade` (or `switch`) from the target registry to the image delivered in the bundle; it reboots into the new digest. It starts with a spike on which image is carried: the vendor almalinux-bootc base, or our derived server image.
- S4 Gate 1 walk-through. AC: one installed RPM is traced by hash → bundle → resolved list → manifest MR → vetting record → acquisition record. The design doc is updated "as built".

## 5. Phases 2 and 3 (feature level; stories refined at each gate)

**Phase 2: Trust**
- P2-F1 Lab HSM: SoftHSM2 with PKCS#11, two keys, a key ceremony with a two-person procedure, cosign built with `pkcs11key`
- P2-F2 SBOMs and vulnerability scanning: Syft (SPDX and CycloneDX), Grype with an offline DB carried in, license check
- P2-F3 Signed vetting attestations: the promotion key signs
- P2-F4 Lockfile baselines: committed and tagged, with bundle number = tag
- P2-F5 Signed bundles: the bundle key signs the manifest; trust anchors are installed on import stations by Ansible
- P2-F6 Import fails closed: both signatures, a sequence check against skips and replays, negative tests
- P2-F7 All targets onboarded: target B with a different manifest gets only what it lists. Windows/WSUS is optional.
- Gate 2: unsigned, tampered and replayed bundles are all rejected

**Phase 3: Automate**
- P3-F1 Policy gates (conftest/OPA)
- P3-F2 Change-only bundles, plus a full rebuild bundle
- P3-F3 Three-way drift report: approved, delivered, installed
- P3-F4 Signed recall lists
- P3-F5 Rollback (current plus previous bundle) and SBOM search
- P3-F6 Internal builds join the approved store
- P3-F7 DMZ rebuilt every run
- P3-F8 Data diode simulation

## 6. How the work is tracked

```mermaid
flowchart LR
  O["Obsidian story note<br/>P1-F2-S3 (status, AC, Issue:)"] -->|start story| I["GitHub issue '[P1-F2-S3] title'<br/>labels: phase-1, feature:P1-F2<br/>milestone: Phase 1: Foundation<br/>body: AC + obsidian:// link"]
  I --> BR["branch p1-f2-s3-slug → PR 'Closes #N'"]
  BR --> N["implementation-notes.md<br/>section per story: decisions, runbook,<br/>issues, story seeds, doc divergences"]
  N -->|write back| O
```

**Obsidian layout:**
- `architecture-software-supply-chain/plan/phased-plan.md` (type Plan): sections 1-3 and 5 above, the decisions, and the lab stand-ins.
- `plan/features/P1-F0 Lab enclaves and transfer media.md`, and so on: one note per Phase 1 feature. Each story is a `### P1-Fx-Sy` heading with status, the user story, ACs and an `Issue:` line.
- `plan/features/Phase 2 Trust.md` and `Phase 3 Automate.md`: feature-level only, until each gate.
- `index.md` and the handoff are updated to point at the plan.

**GitHub:**
- On approval: labels `phase-1`, `phase-2`, `phase-3`, plus one `feature:P1-Fx` label per feature, and the milestone "Phase 1: Foundation".
- An issue is created only when its story starts. That's allowed without asking under your CLAUDE.md.

**implementation-notes.md:** from now on it is organized by story ID. Step 1 is relabelled P1-F0-S0. The story seeds and the divergence tracker continue.

## 7. Execution order after approval
1. **Chore:** move the role pin in `lab/fetch-roles.sh` to `611fee8…` (the PR #6 merge), on its own branch and PR. Re-run fetch-roles and sync to the PXE VM.
2. **Docs:** convert the docx to `cross-enclave-architecture.md` (repo root). Move the .docx and its two original PNGs to `archive/` and commit them as the conversion's source of record.
   - A Python converter keeps the headings, every table and the YAML code block with its line breaks.
   - Both diagrams (the 3-zone flow and the 3-phase roadmap) are redrawn as Mermaid, faithful to the PNGs.
   - The README links the new doc.
   - Branch `docs-cross-enclave-md`, then a PR.
3. **Obsidian:** write the plan and feature notes (§6), and update the handoff, log and index. GitHub labels and milestone.
4. **Implementation:** P1-F0 → P1-F8 in the dependency order above. For each story: issue → branch → build → verify → PR → notes.

## Verification
- **Docx conversion:**
  - A script checks that every non-empty docx paragraph and table-cell text appears in the .md.
  - The table count matches.
  - The YAML block parses with `yaml.safe_load`.
  - The Mermaid diagrams are rendered with `npx @mermaid-js/mermaid-cli` to PNG and compared visually with the archived originals, box by box and arrow by arrow.
  - GitHub's Mermaid rendering is checked on the PR.
- **Pin move:** `fetch-roles.sh` verifies `rev-parse == pin`, and `pxe_hosts.yml` re-runs cleanly.
- **Obsidian:** the notes open with the Mermaid diagrams rendered, every story has ACs, IDs are unique, and the wikilinks resolve.
- **Phase 1 as a whole:** the Gate 1 walk-through in P1-F8-S4.
