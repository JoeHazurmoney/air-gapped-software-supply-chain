---
type: Plan
description: Phased plan for the cross-enclave supply-chain proof of concept: lab architecture, phases and gates, features, disk budget and how stories are tracked.
tags: [architecture-software-supply-chain, plan]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-12-06
generated: {by: claude-code/claude-opus-5-5, at: 2026-12-04T06:30:00-07:00}
---
# Phased plan: cross-enclave supply chain (home-lab proof of concept)

This plan builds a working home-lab prototype of the design in the repo's `cross-enclave-architecture.md`, which was converted from the Cross-Enclave docx. It follows the docx's three phases and two gates.
- **Features and stories:** listed under [[#Features]], one note per feature.
- **Build record:** [[architecture-software-supply-chain/implementation-notes]].
- **Current state:** [[architecture-software-supply-chain/architecture-software-supply-chain-handoff]].

**This plan will change.** The goal is still being shaped, so expect to iterate. Change the notes directly, and record why in [[#Change log]].

## Goal
Prove the architecture end to end on one Windows PC with Hyper-V:
1. Acquire in a DMZ.
2. Push over a logically isolated network path into the vetting enclave's quarantine.
3. Quarantine, vet and promote.
4. Build a bundle per target.
5. Cross one way into a target.
6. The target consumes natively.

**Representative content, not volume.** Disk is limited, so the content manifests keep the big items, commented out, with their measured sizes noted.

At the end, a "straight shot" backlog of features and stories is reverse-engineered from the implementation notes. It points at the GitHub repo as the working prototype.

## Decisions (2026-11-21)
| #    | Decision                                                                                                                                                                                                                                                                                                                        | Why                                                                                                                                                                                                               |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P.1  | `cross-enclave-architecture.md` is the living design; docs 01-17 are reconciled at the end                                                                                                                                                                                                                                      | The docx is the newer, narrower design that this proof of concept proves                                                                                                                                          |
| P.2  | **Superseded by P.12 (2026-11-22).** The DMZ catalog and acquire CI run on GitHub Actions (this private repo), with an ephemeral self-hosted runner on acquire01                                                                                                                                                                                                     | No extra VM; GitHub is internet-side, like a DMZ. GitLab runs only in the vetting enclave, which is where the docx keeps manifests and lockfiles.                                                                 |
| P.3  | Ecosystems: OCI, an RPM subset (BaseOS, AppStream, CRB, EPEL, GitLab EE, gitlab-runner), raw files, OpenShift via oc-mirror v2                                                                                                                                                                                                  | Covers every serving path except WSUS and vLCM, which can't run on this PC                                                                                                                                        |
| P.4  | RPM is a representative subset, not a full reposync                                                                                                                                                                                                                                                                             | Disk. It includes an old/new pair of one package that has an advisory, so the pilot has something real to patch.                                                                                                  |
| P.5  | OpenShift uses real Red Hat content (pull secret) and proves the mirror only, with no cluster                                                                                                                                                                                                                                   | It proves the docx risk item "oc-mirror from the approved registry" without 16+ GB of extra RAM                                                                                                                   |
| P.6  | Gate 1 proves **both** a dnf (package-mode) pilot and a bootc pilot                                                                                                                                                                                                                                                             | Covers the RHEL fleet as it patches today and image mode                                                                                                                                                          |
| P.7  | IDs: features `P1-F2`, stories `P1-F2-S3`                                                                                                                                                                                                                                                                                       | No clash with doc 17's F0.x/F1.x                                                                                                                                                                                  |
| P.8  | A GitHub issue is created when a story starts, not before                                                                                                                                                                                                                                                                       | The backlog stays in Obsidian while the plan is still changing                                                                                                                                                    |
| P.10 | **acquire01 is long-lived; only the runner is recreated every run.** The host is image-managed (bootc), holds no keys, and is upgraded or rebuilt from code when needed, not per run. Each acquire run gets a fresh runner container, discarded afterwards.                                                                     | Joe's call, 2026-11-21. Principle 6 in `cross-enclave-architecture.md` is reworded to match (PR #3).                                                                                                           |
| P.11 | **A firewall sits between the DMZ and the vetting enclave** and is shown in Figure 1. In the home lab it is done with network configuration (host firewalld rules on one switch); a real implementation has a firewall appliance there.                                                                                         | Joe's call, 2026-11-21.                                                                                                                                                                                        |
| P.9  | **Crossing 1 (DMZ to vetting) is a logically isolated network path, not USB or a data diode.** The DMZ pushes each drop over HTTPS to a quarantine intake; the firewall allows only that flow. The DMZ's account is write-only, and the vetting enclave never connects to the DMZ. Crossing 2 (to targets) stays one-way media. | Joe's call, 2026-11-21. It removes media handling from the busiest crossing and keeps "nothing flows back" and "the DMZ's verdict isn't trusted". `cross-enclave-architecture.md` is updated to match (PR #3). |
| P.12 | **The DMZ has its own GitLab** (Joe, 2026-11-22; supersedes P.2). GitLab CE on a new VM, **dmz-git01** (10.77.0.121), holds the DMZ catalog (seeded once from this repo, as vet-git01 was) and the acquire pipeline. acquire01 runs gitlab-runner, with a fresh container for every job. dmz-git01 has no uplink; only acquire01 needs the internet. | The real implementation is GitLab only. A runner can't use vet-git01's GitLab, because it would be polling into the vetting enclave. A GitLab runner token can only pick up jobs, while minting GitHub runner registrations needs Administration: write on the repo. The GitHub repo stays the prototype's source code. |
| P.13 | **The intake is minimal** (Joe, 2026-11-22). The endpoint the DMZ reaches only accepts bytes: it doesn't unpack, parse or verify. Checking and loading happen in a separate intake job the DMZ can't reach. Where possible, it runs on its own host. **Settled for the lab in P1-F3-S1 (Joe, 2026-11-22):** Nexus CE on vet-store01 behind a Caddy upload-only gateway (`caddy-intake`); the DMZ never reaches Nexus. | It is the one point where the DMZ touches the vetting enclave. `cross-enclave-architecture.md`, "Why acquiring and vetting are separate zones" ([PR #20](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/20)). |
| P.14 | **Analysis is kept apart from signing** (Joe, 2026-11-22). Vetting tools run in disposable workers with no network and no route to the signing service. Promotion is a separate job, under its own identity, behind a person's approval, and it is the only job that can ask the HSM to sign. | The vetting enclave parses hostile content, and the HSM stops the keys from being copied, not from being used. A compromised scanner can falsify a report but can't sign one. |
| P.15 | **No Red Hat Satellite in the solution** (Joe, 2026-11-26). RPM repositories, including whole-repo snapshots (P1-F2-S9), go through the same acquire, vet and bundle path as other content. This changes the earlier design docs (01-08 plan Satellite for RHEL repos and content views); they are reconciled at the end, per P.1. `cross-enclave-architecture.md` doesn't use Satellite. | Joe's call. |
| P.17 | **Phase 1 fits this PC by shrinking two VMs** (Joe, 2026-11-26; spike P1-F0-S7, #77). acquire01 goes from 4 to 2 GB and the PXE VM from 8 to 4 GB, which frees about 6 GB. Target A stays as designed, with tgta-import01 at 5 GB (it runs target A's Nexus) and two 2 GB pilots. The GitLabs and vet-store01 keep 6 GB. Running the lab in stages and a lighter target store stay as fallbacks if it gets too tight. | Measured under a full acquire run: acquire01 peaked at 0.8 GB used, the PXE VM at 1.5 GB. Joe: keep target A as designed if shrinking is enough; reassess during implementation if tight. |
| P.18 | **After a catalog merge, the flow runs on its own until a person must decide** (Joe, 2026-11-26). Vetting starts when a catalog import merges (P1-F4-S6). Each passing item gets a decision by written rules (P1-F4-S7): a Critical or High with a fix (Joe, 2026-11-28; it was every Critical), a secret, an uncovered OS or an exceptions-file problem needs an approval. Anything else promotes on its own (P1-F5-S1). Then a bot opens an MR on each affected target's manifest, with a lock file that lists every change (P1-F1-S8). A person merges it; nothing reaches a target before that. RPMs get SBOMs and scans in Phase 1 (P1-F4-S5). | Joe's call, after walking the 19.6.1 bump: steps 8-10 of `CHANGING.md` were done by hand. The rules are wd2l's `vuln_gate.py`. Joe's change (every Critical needs approval, fix or not) was dropped on 2026-11-28: a bootc image has thousands of findings with no fix. |
| P.16 | **Production cadence: acquire and vet weekly; release when the team is ready** (Joe, 2026-11-26). In production the acquire pipelines would realistically run once a week, pulling in the latest updates, and vetting follows. That keeps a vetted set of patches ready, so the team can bundle it and cut a release to a target whenever they choose. Pipelines don't need to run daily. The lab's nightly is for building and testing the PoC. | Joe's call. It also suits running the lab in stages (P1-F0-S7): the DMZ only needs to be up for its weekly run. |

## Lab architecture (end of Phase 1)

```mermaid
flowchart TB
  internet["Vendor sources: AlmaLinux mirrors, EPEL, packages.gitlab.com,<br/>registry.redhat.io, quay.io, docker.io, HTTPS"]
  gh["GitHub (private repo): prototype source code,<br/>seed copies of the catalog and manifests"]
  subgraph WIN["Windows PC (Hyper-V)"]
    subgraph DMZ["DMZ: untrusted, holds no keys (10.77.0.120-129)"]
      dg["dmz-git01 .121<br/>GitLab CE: DMZ catalog,<br/>acquire pipeline (P.12)"]
      acq["acquire01 .120 (built)<br/>gitlab-runner, fresh container per job<br/>skopeo, dnf download, curl, oc-mirror"]
    end
    subgraph VET["Vetting enclave: no internet (10.77.0.130-139)"]
      git["vet-git01 .130<br/>GitLab CE + runner<br/>catalog copy, manifests<br/>intake, vetting and bundle jobs"]
      store["vet-store01 .131<br/>Nexus CE: intake (DMZ write-only),<br/>quarantine, approved"]
    end
    subgraph TGT["Target A: no internet (10.77.0.140-149)"]
      imp["tgta-import01 .140<br/>import station + local Nexus CE"]
      p1["tgta-pilot01 .141<br/>package-mode: dnf"]
      p2["tgta-pilot02 .142<br/>image mode: bootc upgrade"]
    end
    pxe["bootc-lab-pxe .10<br/>PXE, lab registry, Ansible (management only)"]
    m2[("transfer VHDX<br/>'USB': vetting to target A")]
  end
  internet --> acq
  gh -. "seed once" .-> dg
  acq -->|"runner polls for jobs"| dg
  fw{{"<b>Firewall: DMZ to vetting</b><br/>allows only acquire01 to the intake port, HTTPS<br/>denies and logs the rest<br/>lab: host network rules (firewalld), no appliance"}}
  acq ==>|"push drop + hash list"| fw ==>|"write-only intake"| store
  style fw fill:#fdecea,stroke:#c5221f,stroke-width:2px
  git <--> store
  git -->|"bundle + hash list"| m2 -->|"detach/attach, one way"| imp
  imp --> p1
  imp --> p2
  pxe -. "provision, manage" .-> acq & dg & git & store & imp & p1 & p2
```

### Vetting enclave: as built, plus P1-F3-S1 as designed (2026-11-22)
Key: grey = built; blue = P1-F3-S1 (built and proven 2026-11-22, PR open); dashed = later stories, shown so you can see who will use what.

```mermaid
flowchart LR
  subgraph DMZ["DMZ (10.77.0.120-129)"]
    acq["acquire01 .120<br/>acquire pipeline, built (P1-F2-S1..S4)<br/>the push of a drop is P1-F2-S5"]
    dg["dmz-git01 .121<br/>GitLab CE: catalog, acquire<br/>will hold INTAKE_TOKEN<br/>(protected, masked variable)"]
  end

  fw{{"DMZ to vetting rule, P1-F0-S4 (later)<br/>allow acquire01 to the intake port only<br/><b>today: one flat lab switch, no rules</b>"}}

  subgraph VET["Vetting enclave: no internet (10.77.0.130-139)"]
    subgraph VG["vet-git01 .130 (built, 6 GB)"]
      gl["GitLab CE 19.6.1<br/>catalog (reviewed copy), manifests, bundles<br/>HTTPS 443, SSH 2222"]
      rn["gitlab-runner (Quadlet)<br/>tags: podman, vetting"]
      jobs["jobs that will use Nexus roles:<br/>intake job (P1-F3-S2), vet (P1-F4),<br/>promote (P1-F5), bundle (P1-F6)"]
    end
    subgraph VS["vet-store01 .131 (built, 6 GB, 200 GB data disk)"]
      ci["caddy-intake :8443<br/>forwards only PUT /repository/intake-raw/*<br/>no query string, dmz-intake login checked first<br/>everything else 403, logged with source IP"]
      cn["caddy-nexus :443, :5002, :5003<br/>lab-CA TLS, the full Nexus<br/>for vetting jobs and people<br/>refuses DMZ addresses (403)"]
      subgraph NX["Nexus CE: no published port (podman network nexus)"]
        ir["intake-raw<br/>dmz-intake: add only<br/>no redeploy, no content-type sniffing"]
        q["quarantine-raw, quarantine-docker<br/>read: vetting role only"]
        ap["approved-raw, approved-docker<br/>no redeploy<br/>write: promotion role; read: bundle role"]
      end
      bs[("/var/lib/blobstore<br/>Nexus blob store")]
    end
  end

  pxe["bootc-lab-pxe .10<br/>lab registry :5000 (bootstrap images by digest)<br/>Ansible: management only"]
  tgt["Target A (P1-F0-S2, later)<br/>by one-way media"]

  acq -->|"runner polls"| dg
  acq ==>|"HTTPS PUT, drop + SHA256SUMS"| fw ==> ci
  ci -->|"PUT only"| ir
  gl --- rn --- jobs
  jobs -->|"HTTPS, per-job role"| cn
  cn --> NX
  ir -.->|"hash-check, then load (P1-F3-S2)"| q
  q -.->|"vet (P1-F4), approve, move (P1-F5)"| ap
  NX --- bs
  ap -.->|"bundle (P1-F6), media"| tgt
  pxe -.->|"provision, pull images, Ansible"| VG & VS

  classDef proposed fill:#e3f0fd,stroke:#1a73e8,stroke-width:2px,color:#0b2a4a
  classDef later fill:#ffffff,stroke:#888,stroke-dasharray:5 4,color:#444
  classDef built fill:#f1f3f4,stroke:#5f6368,color:#202124
  class ci,cn,ir,q,ap proposed
  style NX fill:#f5f9ff,stroke:#1a73e8,stroke-width:2px
  class fw,jobs,tgt later
  class acq,dg,gl,rn,bs,pxe built
  style fw fill:#fdecea,stroke:#c5221f,stroke-width:2px,stroke-dasharray:5 4
```

**Nexus accounts and roles that P1-F3-S1 creates** (most of their users come in later stories):

| Account or role | Can | Can't | Used by |
|---|---|---|---|
| `dmz-intake` | add new files to `intake-raw`, through `caddy-intake` only | read, list, overwrite or delete anything; reach any other repository, the UI or the API | the acquire job's push (P1-F2-S5) |
| intake job role | read `intake-raw`; write quarantine | write approved | P1-F3-S2 |
| vetting role | read quarantine; write vetting records | write approved; sign | P1-F4 |
| promotion role | write approved; delete from quarantine (CE has no "move") | — | P1-F5 |
| bundle role | read approved | write anything | P1-F6 |
| anonymous | nothing (off) | | |

**What the DMZ can reach today versus after this story and P1-F0-S4:** today the lab switch is flat, so acquire01 could reach any port on vet-git01 and vet-store01, though nothing on vet-store01 listens yet. After P1-F3-S1 (measured from a DMZ job container): vet-store01 answers on 8443 (`caddy-intake`); `caddy-nexus` (443, 5002, 5003) returns 403 to DMZ addresses; Nexus publishes no port. vet-git01 (22, 80, 443, 2222) is still reachable. After P1-F0-S4, firewalld lets acquire01 reach the intake port and nothing else in the vetting enclave.

### Lab stand-ins
| Docx says                                                                         | Lab uses                                                                                                                                                                                              | Why or how                                                                                                                                                                                                                                                                                                                                                                                                 |
| --------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| RHEL 8/9/10                                                                       | AlmaLinux 10.2                                                                                                                                                                                        | No subscription (implementation decision 1.1)                                                                                                                                                                                                                                                                                                                                                              |
| Crossing 1: a firewall between the DMZ and the vetting enclave, allowing one flow | Network configuration, with no firewall appliance: firewalld on vet-store01 allows only acquire01 (10.77.0.120) to reach the intake port, and every vetting host drops and logs any other DMZ traffic | A real implementation has a firewall there (P.9, P.11). The lab proves the rule set, not the appliance.                                                                                                                                                                                                                                                                                                    |
| Crossing 2: one-way media to each target                                          | A VHDX moved from vetting to the target by `Move-TransferMedia.ps1`, one way by procedure                                                                                                             | Models the per-target drive                                                                                                                                                                                                                                                                                                                                                                                |
| Separate enclave networks                                                         | One private switch, `bootc-lab`, with firewalld enclave zones                                                                                                                                         | Each host accepts only its own enclave plus management, plus the one DMZ-to-intake flow. PXE keeps working.                                                                                                                                                                                                                                                                                                |
| Nexus Pro                                                                         | Nexus CE 3.98.3                                                                                                                                                                                       | CE has no staging "move", so promotion is upload to approved, verify the hash, then delete from quarantine. Nexus goes read-only without daily telemetry to Sonatype. CE has no exemption, and older releases (3.94 to 3.96) enforce it too, so the lab lets Nexus's telemetry out to Sonatype, and nothing else (issue #33). Production Pro relies on Sonatype's air-gapped terms (confirmation pending). |
| GitLab with required approvers                                                    | GitLab CE                                                                                                                                                                                             | Protected main, MR-only, maintainers merge. The required-approver gap is recorded.                                                                                                                                                                                                                                                                                                                         |
| Thales HSM                                                                        | SoftHSM2 (PKCS#11), Phase 2                                                                                                                                                                           | cosign built with `pkcs11key`. A YubiKey would also work.                                                                                                                                                                                                                                                                                                                                                  |
| Full reposync                                                                     | Representative RPM subset (P.4)                                                                                                                                                                       | Repo rebuilt with `createrepo_c` plus the vendor `updateinfo` filtered to the subset. Vendor RPM signatures stay valid (`gpgcheck=1`); `repo_gpgcheck` isn't possible.                                                                                                                                                                                                                                     |
| Short-lived GitLab runner in the DMZ                                              | gitlab-runner on the long-lived acquire01 (P.10), registered to the DMZ GitLab on dmz-git01 (P.12)                                                                                                    | A fresh container for every job; the host is not rebuilt per run. As the real implementation.                                                                                                                                                                                                                                                                                                              |

RAM for the new VMs is about 24 GB: dmz-git01 6, vet-git01 6, vet-store01 4, tgta-import01 4, the pilots 2 each. The PC had 23.7 GB free on 2026-11-22 with acquire01, the vetting hosts and the PXE VM running, so target A's hosts will be tight. Check before P1-F0-S2.

### OpenShift with oc-mirror v2
1. **DMZ:** mirror-to-disk from an `ImageSetConfiguration` generated from the catalog. The archive goes into the drop, which is pushed to the intake.
2. **Vetting:** quarantine, then vet (image digests checked), then disk-to-mirror into the approved registry (Nexus docker-hosted).
3. **Bundle:** mirror-to-disk **with the approved registry as the source** (enclave mode, no internet), giving a per-target archive from the target's manifest.
4. **Target:** disk-to-mirror into the target registry. With no cluster, the generated IDMS, ITMS and CatalogSource must point only at the target registry.

The pull secret is a protected, masked CI/CD variable in the DMZ GitLab, and only the acquire job reads it (P.12). It's an access credential, not a signing key, so principle 6 (the DMZ holds no keys) still holds.

## End-to-end flow, and what each phase adds

```mermaid
flowchart LR
  A["Acquire (DMZ)<br/>catalog-driven<br/>vendor sig/hash check<br/>acquisition records"] ==>|"crossing 1: network push<br/>to the write-only intake<br/>P1: hash list"| Q["Quarantine<br/>intake checks the hash list<br/>only vetting reads"]
  Q --> V["Vet<br/>P1: re-check vendor sigs, ClamAV, catalog match,<br/>image + RPM SBOM, Grype, secret scan, reviewer page,<br/>promotion decision by policy<br/>P2: raw SBOMs, Trivy vulns, license"]
  V --> P["Promote<br/>move to approved, no overwrite<br/>P1: auto, or wait for an approver;<br/>then a bot MR per target manifest<br/>P2: promotion key signs attestation"]
  P --> B["Build bundle<br/>P1: full bundle, hash list<br/>P2: lockfile tag, bundle key signs<br/>P3: change-only, recall list"]
  B -->|"crossing 2<br/>per target"| I["Import + serve (target)<br/>P1: hash check<br/>P2: signatures, sequence, fail closed, SIEM log"]
  I --> C["Consume natively<br/>dnf, podman, bootc upgrade, oc-mirror"]
```

## Phases and gates

```mermaid
flowchart LR
  P1["<b>Phase 1: Foundation</b><br/>catalog + manifests<br/>DMZ acquire, vendor sig checks<br/>vetting enclave + store<br/>hash list on every crossing<br/>one pilot target"] --> G1{"<b>Gate 1</b><br/>pilot patched<br/>from a bundle<br/>(dnf AND bootc)"}
  G1 --> P2["<b>Phase 2: Trust</b><br/>HSM promotion + bundle keys<br/>SBOMs + vetting attestations<br/>import fails closed<br/>lockfile baselines<br/>all targets onboarded"] --> G2{"<b>Gate 2</b><br/>only signed<br/>bundles import,<br/>SLSA Build L1 and L2,<br/>on a rebuilt lab"}
  G2 --> P3["<b>Phase 3: Automate</b><br/>policy gates, change-only bundles<br/>3-way drift, signed recall lists<br/>internal builds, intake hardening<br/>DMZ host hygiene"] --> G3{"<b>Gate 3</b><br/>all of Phase 3,<br/>SLSA Build L3,<br/>on a rebuilt lab"}
```

Gate 3 was added on 2026-12-06 (Joe: "it needs to be SLSA build level 3"). The docx had no gate after Phase 3. Gates 2 and 3 each start with a full rebuild of the lab from the docs, then retest everything so far (Joe, 2026-12-06). The test is in [[architecture-software-supply-chain/plan/features/Phase 3 Automate|Phase 3 Automate]].

## Features

### Phase 1: Foundation (stories detailed)
```mermaid
flowchart LR
  F0["P1-F0<br/>Lab enclaves<br/>+ transfer media"] --> F1["P1-F1<br/>Control plane"]
  F1 --> F2["P1-F2<br/>DMZ acquire"] --> F3["P1-F3<br/>Crossing 1<br/>+ quarantine"] --> F4["P1-F4<br/>Vet"] --> F5["P1-F5<br/>Promote"] --> F6["P1-F6<br/>Bundle build"] --> F7["P1-F7<br/>Target import<br/>+ serve"] --> F8["P1-F8<br/>Pilots patched<br/>(Gate 1)"]
  F0 --> F3
  F0 --> F7
```

| Feature | What it delivers | Stories |
|---|---|---|
| [[architecture-software-supply-chain/plan/features/P1-F0 Lab enclaves and transfer media\|P1-F0 Lab enclaves and transfer media]] | Vetting and target hosts, enclave separation with the single DMZ-to-intake flow, one-way media to targets | S0 (done), S1-S5 |
| [[architecture-software-supply-chain/plan/features/P1-F1 Control plane\|P1-F1 Control plane]] | Catalog (GitHub), sizing, GitLab CE, system manifest, catalog travels inward; spike to reuse the wiredata-to-log supply-chain work; work instructions; a bot proposes each target's manifest change | S0-S8 |
| [[architecture-software-supply-chain/plan/features/P1-F2 DMZ acquire pipeline\|P1-F2 DMZ acquire pipeline]] | DMZ GitLab (dmz-git01); a fresh container per job; OCI, RPM, raw, oc-mirror acquire; acquisition records and the drop; acquire only what changed; repo snapshots | S0-S9 |
| [[architecture-software-supply-chain/plan/features/P1-F3 Crossing 1 and quarantine\|P1-F3 Crossing 1 and quarantine]] | Write-only intake and Nexus quarantine; the DMZ pushes, the intake job hash-checks and loads | S1-S2 |
| [[architecture-software-supply-chain/plan/features/P1-F4 Vet\|P1-F4 Vet]] | Re-check vendor signatures, ClamAV, catalog match, vetting record, image and RPM SBOM + Grype + secret scan + reviewer page; vetting starts on a catalog merge; promotion decision by policy | S1-S7 |
| [[architecture-software-supply-chain/plan/features/P1-F5 Promote\|P1-F5 Promote]] | Move to the no-overwrite approved store, automatically or after an approval; OpenShift into the approved registry | S1-S2 |
| [[architecture-software-supply-chain/plan/features/P1-F6 Bundle build\|P1-F6 Bundle build]] | Full bundle from the merged lock file (S1 moved into P1-F1-S8), media #2, per-target oc-mirror archive | S2-S4 |
| [[architecture-software-supply-chain/plan/features/P1-F7 Target import and serve\|P1-F7 Target import and serve]] | Target Nexus; all-or-nothing import station | S1-S2 |
| [[architecture-software-supply-chain/plan/features/P1-F8 Pilots patched (Gate 1)\|P1-F8 Pilots patched (Gate 1)]] | dnf, container, bootc and OpenShift consumption; traceability walk | S1-S5 |

### Phase 2: Trust, and Phase 3: Automate (feature level)
- [[architecture-software-supply-chain/plan/features/Phase 2 Trust|Phase 2 Trust]]: P2-F0 (three research spikes before Phase 2 starts), P2-F1 to P2-F8, then Gate 2.
- [[architecture-software-supply-chain/plan/features/Phase 3 Automate|Phase 3 Automate]]: P3-F1 to P3-F9, then Gate 3.

Their stories are written at the gate before each phase, using what Phase 1 taught.

### Close-out (last, while the lab still runs)
- [[architecture-software-supply-chain/plan/features/PC-F1 PoC close-out|PC-F1 PoC close-out]] snapshots the as-built GitLab projects, Nexus, host configs and versions into the GitHub repo. It then writes the rebuild guide and the show-and-tell deck from that snapshot. Asked for by Joe on 2026-11-22.

## Disk budget
**Measured 2026-11-21 (P1-F1-S0, `catalog/SIZING.md`):**
- The active set is **6.62 GiB** per full drop: 4.40 GiB measured, plus 2.22 GiB estimated (OCP operators, pending the pull secret; ClamAV).
- About **26.5 GiB** on disk at four copies.
- The full AlmaLinux 10 reposync would be 26.09 GiB, and full EPEL 10 24.13 GiB.

The planning estimates below are kept for comparison.

| Content | Default | Approx. size |
|---|---|---|
| RPM subset: BaseOS, AppStream, CRB, EPEL (~60 packages, including an advisory pair) | on | ~0.3 GB |
| GitLab EE RPM and gitlab-runner RPM | on | ~2 GB |
| GitLab EE image and gitlab-runner image | on | ~1.6 GB |
| almalinux-bootc base, 2 digests (bootc pilot) | on | ~1.5-2 GB |
| Raw files and the ClamAV database | on | ~0.4 GB |
| oc-mirror: a filtered `redhat-operator-index`, one small operator on one channel at a pinned version, `additionalImages` | on | ~2-6 GB |
| oc-mirror: one OCP release payload | commented out | ~12-15 GB per release ([Red Hat 4.17 docs](https://docs.redhat.com/documentation/openshift_container_platform/4.17/html/disconnected_environments/mirroring-in-disconnected-environments) ~12 GB; [OCPSTRAT-2407](https://issues.redhat.com/browse/OCPSTRAT-2407) ~15 GB) |
| oc-mirror: `kubevirt-hyperconverged` (the docx's example) | commented out | several GB |
| Full Red Hat operator catalog | never | 350 GB+ (Red Hat: 358 GB for 4.17 release + operators) |

- **Active set:** about 8-12 GB acquired. Each byte lands about 4 times (DMZ workspace while pushing, vetting store, bundle staging plus media, target store), plus the oc-mirror cache, so about 45-60 GB on disk.
- **With VM OS disks:** add about 60 GB, for a total of about 110-130 GB.
- **One OCP release** adds about 75-100 GB.
- **Free space:** C: had about 1.1 TB free on 2026-11-21.
- **Guard rails:**
  - The acquire job fails if a drop would exceed its budget (default 25 GB).
  - The acquire workspace is deleted after each run.
  - The transfer VHDX is dynamic, capped at 64 GB.

## How work is tracked

```mermaid
flowchart LR
  O["Obsidian story<br/>(status, AC, Issue:)"] -->|"story starts"| I["GitHub issue '[P1-F2-S3] title'<br/>labels: phase-1, feature:P1-F2<br/>milestone: Phase 1: Foundation<br/>body: story + AC + note path"]
  I --> BR["branch p1-f2-s3-slug<br/>PR 'Closes #N'"]
  BR --> N["implementation-notes:<br/>section per story"]
  N -->|"status, issue, PR,<br/>AC changes"| O
```

1. **When a story starts:**
   - Create the GitHub issue: title `[P1-Fx-Sy] <story title>`, labels `phase-1` and `feature:P1-Fx`, milestone "Phase 1: Foundation".
   - The issue body holds the story, its ACs, and the vault path plus an `obsidian://` link to the feature note.
   - Write the issue URL on the story's `Issue:` line and set its status to `in progress`.
   - Move the story's card to "in-progress" on [[architecture-software-supply-chain/plan/Kanban|the board]].
2. **While building:** use branch `p1-fx-sy-<slug>`. Record everything in [[architecture-software-supply-chain/implementation-notes]] under a heading with the story ID: decisions, runbook as executed, issues hit, story seeds and doc divergences.
3. **When done:**
   - The PR says `Closes #N`.
   - Set the story's status to `done (date)`, and add the PR link.
   - If what was built differs from the ACs, fix the ACs and note why.
   - Update `cross-enclave-architecture.md` to match what was proven.
   - Add one to three screenshots of what the story built to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]], under the story's ID, with no secrets visible. Every story carries this as an acceptance criterion (Joe, 2026-11-22).
   - Copy the story's design spec and implementation plan to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. Copy them again at merge, so the vault keeps the final version. Every story carries this as an acceptance criterion (Joe, 2026-11-26).

   - Move its card to "done" on [[architecture-software-supply-chain/plan/Kanban|the board]].

Story statuses: `planned`, `in progress`, `blocked`, `done (date)`, `dropped (why)`.

**Keep [[architecture-software-supply-chain/plan/Kanban|the board]] in step with every status change.** Lanes match statuses; `planned` is "to-do". A blocked card gets a second line saying what it waits for. A new story gets a new card, and a dropped story's card is deleted. Heading links swap `:` and `#` for spaces.

## Change log
- 2026-11-21: first version, from the Cross-Enclave docx. Decisions P.1-P.8 made with Joe.
- 2026-11-21: P.9. Crossing 1 is an isolated network push into a write-only quarantine intake, not USB or a data diode. Changed P1-F0-S4 and S5, P1-F2-S5, P1-F3-S1 and S2, and P3-F8; the lab diagram, flow, stand-ins and disk budget were updated.
- 2026-11-21: P.10. acquire01 is not rebuilt every run; the runner is a fresh container per run. P1-F2-S1 now carries that. P3-F7 changed from "DMZ rebuilt every run" to "DMZ host hygiene".
- 2026-11-21: P1-F1-S0 measured the disk budget at 6.62 GiB active. OpenShift in the lab is 4.22: oc-mirror is published under the 4.22 client channel, and 5.0.1 is current stable.
- 2026-11-21: P.11. The firewall between the DMZ and the vetting enclave is in Figure 1 and the lab diagram; the lab stands in with network configuration. P1-F0-S4 states the rule set as the firewall policy.
- 2026-11-22: after re-evaluating the DMZ/vetting split with Joe: kept, and recorded in `cross-enclave-architecture.md` ([PR #20](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/20)). New decisions:
  - **P.12, a DMZ GitLab:** supersedes P.2. A new story P1-F2-S0 (dmz-git01); P1-F2-S1 is rewritten for gitlab-runner. P1-F0-S4, P1-F1-S5 and S7, and P1-F3-S1 change to match.
  - **P.13, a minimal intake:** P1-F3-S1.
  - **P.14, analysis apart from signing:** P1-F4, P1-F5-S1 and P2-F1.
- 2026-11-24: two new stories, at Joe's request:
  - **P1-F2-S8, acquire only what changed.** A ledger of sent pins in the DMZ; resend by hand; feeds are the exception. Production carries terabytes, so re-sending unchanged content every run isn't workable.
  - **P1-F2-S9, repo snapshot entries.** A whole RPM repo pinned by its `repomd.xml`, proven once on one repo, then commented out.
  - Order: S6, then S8, then S9. S7 (end-to-end) is best run after them, so it covers change-only acquiring.
- 2026-11-25: two new stories, at Joe's request:
  - **PC-F1-S0, the as-built design for the done half** (catalog through quarantine), in `docs/as-built/`. It runs now, ahead of the rest of PC-F1.
  - **P1-F0-S7, a spike on finishing Phase 1 within the lab's compute**, after PC-F1-S0 and before the target hosts. The PC has 12.7 GB free, and target A as planned needs about 8 GB plus its store.
  - PC-F1-S3 gains a "starting from zero" path of small wins. The Phase 1 MVP is defined there, not now.
- 2026-11-26: every story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]] (Joe). All 30 open stories gained this as an acceptance criterion, and step 3 of "How work is tracked" names it. The specs and plans written so far are already there.
- 2026-11-26: P.18, the automatic flow after a catalog merge (Joe). New stories P1-F4-S6 (vetting starts on a catalog merge), P1-F4-S7 (promotion decision by policy) and P1-F1-S8 (a bot proposes each target's manifest change). P1-F4-S5 now covers RPMs and a secret scan, and its findings feed S7. P1-F5-S1 promotes `auto` items with no person. P1-F6-S1 moved into P1-F1-S8. P3-F1 keeps policy as code; wd2l's rules moved to Phase 1. Joe approved the story text the same day.
- 2026-11-30: **Draft, for Joe:** Gate 1. Claude drafted this entry from the P1-F8-S4 walk ([#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183)). Gate 1 is not declared. Only Joe declares it (Call 3a).
  - **The gate test:** one installed file and one booted image are walked back to the vendor. `lab/playbooks/gate1_trace.yml` checks 16 links: L1 to L8 for nginx on tgta-pilot01, and B1 to B8 for tgta-pilot02's booted image.
  - **Result:** walk 3 printed `TRACE OK 16/16 links` on 2026-11-30, 20:23 to 20:27 UTC. The store and branch heads were the same before and after. A negative run on a file no package owns failed at L1, as it should.
  - **Trace output:** [01-trace-output.txt](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/P1-F8-S4/01-trace-output.txt).
  - **Screenshots:** [02-first-lock-mr.png](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/P1-F8-S4/02-first-lock-mr.png) (manifests MR !15, where nginx first entered the lock) and [03-nginx-vetting-record.png](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/P1-F8-S4/03-nginx-vetting-record.png) (its vetting record). Captions are in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]].
  - **A walk by hand:** Claude also walked L1 to L8 with only `docs/runbooks/gate-1-trace.md`, from 20:31 to 20:35 UTC. Every value matched the playbook's.
  - **The two risk results:** in `cross-enclave-architecture.md`, "Risks and items to validate" ([on GitHub](https://github.com/JoeHazurmoney/architecture-software-supply-chain/blob/main/cross-enclave-architecture.md#risks-and-items-to-validate)).
    - **"oc-mirror from the approved registry":** settled by P1-F6-S4. A spike ran oc-mirror in the vetting enclave with the approved registry as its only source. P1-F8-S5 (#182) then served that content from target A's registry.
    - **"RHEL as static repos":** `dnf updateinfo` works from the raw repository (P1-F8-S1, #177). That closes the errata half. Module streams are not applicable on EL10, and they are still unproven on RHEL 8 and 9.
  - **What it does not show:** every PASS is a hash match on an unsigned chain. Signing is P2-F3 and P2-F5. L3 and B3 are matched by time, not by hash. L5, L7 and L8 need the vetting enclave.
  - **Still open for Phase 1:** F1-S8's AC8, a live proof against a real upstream release, is tracked in [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151) and aimed at Phase 2 (Joe, 2026-11-30). PC-F1-S1 to S4 run before the gate (Joe, 2026-11-30).
  - **Phase 2 drafts:** the draft stories are in [[architecture-software-supply-chain/plan/features/Phase 2 Trust|Phase 2 Trust]], for Joe to review at the gate.
- 2026-12-02: two research spikes before Phase 2, at Joe's request, in a new P2-F0 in [[architecture-software-supply-chain/plan/features/Phase 2 Trust|Phase 2 Trust]]. **P2-F0-S1** asks where Nexus proxy repositories fit, since some targets need language packages. **P2-F0-S2** asks what Sonatype Firewall and Lifecycle would replace or add. S1 runs first. S2 also waits for Sonatype's answers, which Joe is getting.
- 2026-12-04: **Gate 1 is declared. Phase 1 is done.** Joe declared it (Call 3a) after every Phase 1 story merged. The record is the 2026-11-30 draft above, plus PC-F1-S1 to S4.
  - The last stories merged on 2026-12-04: PC-F1-S1 (PR #207), S2 (PR #208), S3 (PR #214) and P1-F1-S10, Renovate (PR #215).
  - **Carried into Phase 2:** F1-S8's AC8 ([#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151)) and the `phase-2` issues. The draft stories D1 to D5 in [[architecture-software-supply-chain/plan/features/Phase 2 Trust|Phase 2 Trust]] still wait for Joe's review.
  - **Before Phase 2 starts:** the public-copy scrub, [#217](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/217), and the P2-F0 spikes.
- 2026-12-04: **A 14-day release-age rule for catalog bumps** (Joe). A reviewer merges a version bump only once the release is 14 days old. A security fix may go sooner, with its advisory named. The rule is written in `catalog/RENOVATE.md` by [#218](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/218). Making the lab enforce it is a Phase 2 story, [#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219).
- 2026-12-06: **Gate 3 ends Phase 3 and requires SLSA Build L3** (Joe: "it needs to be SLSA build level 3"; [#243](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/243)). It covers each bundle, job image and internal image. The test tries six attacks on the build, and each must fail. New feature P3-F9 holds the work. Gate 3 now requires #234 and #235, which stay Phase 2 issues.
- 2026-12-06: **Gates 2 and 3 run on a rebuilt lab, and Gate 3 checks all of Phase 3** (Joe: "gate 2 and 3 should do an end to end rebuild and test of everything up to that point"; [#245](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/245)). Each gate refreshes the PC-F1 record, rebuilds the lab from the rebuild guide, runs one real release, then reruns every earlier gate test and feature check. Gate 3 adds one check per Phase 3 feature.
