# 02. Architecture

The zones of the production design, what each holds and why they are kept apart. It is for designers and reviewers who need to see where trust starts and ends. Page [03](03-content-pipelines.md) follows content through the zones. Page [04](04-vetting-and-evidence.md) covers the checks.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [All eight features](../07-roadmap/02-phase-1-one-shot.md#2-the-eight-features-at-a-glance) build this page. The HSM and the signing steps wait for Phase 2.

## Names used in this set

The first design named its zones Z1 to Z4 and H1 to H4. This set uses the later design's names.

| This set | First design | What changed |
|---|---|---|
| **DMZ** | Z1 Ingest. The later design also calls it "acquire". | Same job. It is the only zone with internet egress. |
| **Intake and [quarantine](../06-reference/glossary.md#quarantine)** | Z2 Quarantine and vetting | Now inside the vetting enclave. A network push replaces media as crossing 1. |
| **[Approved store](../06-reference/glossary.md#approved-store)** | Z3 Trusted | Same job. Only promotion writes to it. |
| **Bundle builder and media write** | Z4 Transfer prep | Same job. Configuration management owns the media step. |
| **Target** | H4 Target environments | One per system. There is no hub. |
| (none) | H1 Media receipt, H2 Hub quarantine, H3 Hub trusted | Dropped. The import station replaces them. |

The first design named two approvers, one for each side. The later design has one vetting enclave and one approval step, and this set calls that person the approver.

## The whole design in one picture

Three kinds of zone are joined by one-way crossings. The DMZ fetches, the vetting enclave decides and signs, and each target only verifies and serves.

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
    AS["<b>Approved store</b><br/>Moved in by hash, then the quarantine copy goes<br/>No overwrites, files by hash<br/>Promotion key signs, after a person approves"]
    HSM["<b>HSM</b><br/>Promotion key<br/>Bundle key<br/>Never exported"]
    BB["<b>Bundle builder</b><br/>Manifest to lockfile<br/>Packs only what changed<br/>Bundle key signs"]
  end
  TA["<b>Target system A</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  TB["<b>Target system B</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  TN["<b>Target system N</b><br/>Checks signatures and hashes<br/>Loads local Nexus and WSUS<br/>Fails closed on any error"]
  VS --> ACQ
  DG -->|"Jobs"| ACQ
  FW{{"<b>Firewall</b><br/>Allows one flow: acquire host to quarantine intake, HTTPS<br/>Opened from the DMZ only, nothing back<br/>Denies and logs everything else"}}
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

There are two crossings.

- **Into the vetting enclave:** a logically isolated network path through a firewall. The firewall lets the DMZ open one kind of connection only: a push into the quarantine intake.
- **Into each target:** one-way media.

## The zones

### DMZ

| Part | What it does |
|---|---|
| Purpose | The only place with internet egress. It fetches exactly what the [catalog](../06-reference/glossary.md#catalog) lists, and nothing else. |
| Key parts | An egress proxy with a per-vendor domain allowlist. The DMZ GitLab, which holds the catalog and the acquire pipeline. Acquire runners that run each job in a fresh container. An ingest workstation for manual vendor-portal downloads. oc-mirror for OpenShift content. |
| Who has access | Ingest admins. |

The DMZ GitLab is as untrusted as the rest of the DMZ. Its catalog is only a request list. It holds no manifests and no credential for the vetting enclave.

### Vetting enclave

| Part | Purpose | Key parts | Who has access |
|---|---|---|---|
| **Intake and quarantine** | Holds unvetted content. Nothing here is consumable by any system. | A write-only intake gateway. An intake job the DMZ cannot reach. Nexus quarantine repositories. | The DMZ may only add files. Only vetting reads. |
| **Vetting** | Runs every check and writes the evidence. | Disposable workers with Syft, Grype, Trivy, cdxgen, ClamAV, a second antivirus engine, cosign, osslsigncode and OpenSCAP. A policy engine. DefectDojo. | Pipeline service accounts. Reviewers read only. |
| **Approved store** | Holds approved content plus its evidence. It is the source for bundles. | Nexus approved repositories, with no overwrites. Dependency-Track. The integration lab, with reference builds. | Consumers read only. Promotion writes, after the gate. |
| **Bundle builder and media write** | Builds one bundle per target from the approved store only, and writes it to media. | A build job, the HSM with the promotion and bundle keys, a media build station with no general use, and a media inventory log. | Configuration management only. |

The vetting enclave also holds the second GitLab, with the manifests, lock files, policy repository and bundle records. See [the control plane](#the-control-plane-in-brief).

### Target

| Part | What it does |
|---|---|
| Purpose | Verifies the bundle and serves content to the target's hosts. |
| Key parts | An import station. A local content store, which is a small Nexus Pro plus WSUS, fed only by the import station. The target's hosts and clusters. |
| Who has access | Nothing inside the target writes to the store. Hosts read it. |

Each target verifies the hashes and, from Phase 2, the signatures. It does not vet again, and the import station fails closed. Page [06](06-transfer-and-import.md) has the detail.

## Why acquiring and vetting are separate zones

One zone could fetch from the internet and also decide what is trusted. But the jobs have opposite needs. Acquiring must reach the internet, and the decision must not be reachable from it.

**What the separation gains**

| Gain | What it means |
|---|---|
| The internet-facing zone can never vouch for anything. | What makes a target trust a file is the promotion and bundle keys. They, the approved store and the decision to promote all sit where the internet cannot reach. A fully compromised DMZ can only add untrusted bytes to quarantine, where they are judged from scratch. If vetting and signing sat in the DMZ, one compromise would reach every target. |
| Each system's intent stays off the exposed side. | The DMZ knows only the catalog, which is everything the program might use. The manifests and lock files say which system runs which version. They stay in the vetting enclave. For a sensitive system that inventory is a map of where to attack. |
| Hostile content is analysed where it cannot call home. | Scanners, SBOM tools and unpackers parse untrusted bytes, and parsers have bugs. In the vetting enclave an exploited tool has no internet path: no command channel, no way to exfiltrate and no second-stage download. |
| Two independent checks. | Vendor signatures are checked in the DMZ and again in the vetting enclave. The hosts, zones and credentials differ. One compromise does not defeat both. |

**What it costs, and how the design answers**

- **The intake is reachable from a zone assumed to be compromised.** It is the one place an attacker in the DMZ can touch the vetting enclave. So it is as small as possible. See [Crossing 1](#crossing-1-the-network-push).
- **The vetting enclave both parses hostile content and holds the signing path.** The HSM stops keys from being copied. It does not stop them from being used. So analysis runs in disposable workers with no network and no route to the signing service. Only the promotion job can ask the HSM to sign, and only after a person approves. A compromised scanner can falsify a report. It cannot sign one.
- **Two sets of infrastructure.** The DMZ has its own GitLab and runner host. They are untrusted, hold no signing keys and never form a path into the vetting enclave.

**Alternatives that were rejected**

| Option | Why not |
|---|---|
| Acquire, vet and sign in one internet-connected zone. | The keys and the decisions are reachable from the internet. |
| Vet in the DMZ and send only approved content inward. | The verdict comes from the untrusted zone, so it cannot be trusted. A scan in the DMZ is fine as a pre-filter, to avoid carrying junk. It is never the decision. |
| Vet in each target. | It breaks "vet once". The cost becomes products times targets, and verdicts can differ. |

## Crossing 1: the network push

A network push removes media handling from the highest-volume crossing. It keeps the property that matters. Nothing in the vetting enclave ever talks back to the DMZ. The DMZ can only add untrusted content to quarantine, where it is judged from scratch.

The firewall between the DMZ and the vetting enclave allows exactly one flow:

- from the acquire host to the intake endpoint, on HTTPS, opened by the DMZ;
- no other DMZ traffic reaches the vetting enclave;
- the vetting enclave never opens a connection to the DMZ.

The DMZ's intake account is **write-only**. It can add new files, but cannot read, list, overwrite or delete anything. Every intake connection is logged, and denied attempts raise an alert.

The intake endpoint is one minimal service. It accepts and stores bytes, and never unpacks, parses or verifies them. So little code is in the DMZ's reach. Where possible it runs on its own host, apart from the quarantine and approved stores.

If the intake is a repository in a manager such as Nexus, the DMZ reaches an **upload-only gateway** in front. It never reaches the manager.

- The gateway forwards only an upload (`PUT`) to the intake repository, after checking the DMZ's credential. It refuses and logs everything else.
- The manager's own rules still apply behind it: add only, and no overwrites.
- Why: a repository manager serves its whole UI and API on any port it listens on. Exposed directly, all that code is in the DMZ's reach, guarded only by permission checks. The gateway cuts the reach to one method on one path. The manager's rules are a second, independent layer. A mistake in either one alone does not open the crossing.

Checking and loading happen in a separate job that the DMZ cannot reach. Page [03](03-content-pipelines.md#the-drop-and-the-intake) describes it. The crossing needs the approving authority's acceptance, in place of media. Start that paperwork early, because its lead time is long. The toolchain approval and the DMZ connection need the same early start.

## The vetting enclave: parts and flow

A merged intake list starts five steps: intake, quarantine, vetting, promotion to the approved store and the bundle build. A person decides only where policy says so.

```mermaid
flowchart TB
  subgraph DMZ["DMZ"]
    EGR["Egress proxy<br/>domain allowlist"]
    RUN1["Acquire runners<br/>skopeo, helm, curl, oc-mirror, reposync"]
    WS["Ingest workstation<br/>manual vendor downloads"]
  end

  subgraph GL["GitLab in the vetting enclave"]
    CAT["catalog<br/>reviewed copy"]
    POLREPO["policy repo<br/>owned by security"]
    MAN["manifests and lock files<br/>per target"]
    IAC["IaC repos<br/>Ansible roles, scripts, configs"]
  end

  subgraph Q["Quarantine and vetting"]
    NXQ[("Nexus quarantine<br/>docker, helm, raw, pypi")]
    VET["Vetting workers<br/>verify, scan, SBOM, AV"]
    POL["Policy engine"]
    DD["DefectDojo"]
  end

  APPR{{"Approver<br/>GitLab protected environment approval"}}

  subgraph AP["Approved store"]
    NXT[("Nexus approved<br/>content and evidence")]
    DTK["Dependency-Track"]
    LAB["Integration lab<br/>reference builds<br/>Tenable, SCC, OpenSCAP, Grype, Trivy"]
  end

  subgraph BB["Bundle builder and media"]
    HSM["HSM<br/>promotion key, bundle key"]
    MB["Bundle build<br/>and media write"]
  end

  RUN1 --> EGR
  WS -- "upload and vendor hash" --> NXQ
  RUN1 -- "drop through the firewall" --> NXQ
  NXQ --> VET
  POLREPO --> POL
  CAT --> VET
  VET --> DD
  VET --> POL
  POL -- "auto" --> NXT
  POL -- "approval needed" --> APPR
  APPR -- "approve" --> NXT
  DD <--> APPR
  NXT --> DTK
  NXT --> LAB
  MAN --> MB
  IAC --> MB
  NXT --> MB
  LAB -- "bundle evidence" --> MB
  HSM --> MB
```

Quarantine and the approved store are kept apart. The vetting enclave has one Nexus Pro instance (Joe, 2026-12-06). Quarantine and approved use separate blob stores, repositories and roles. Promotion is a pipeline job whose credentials read quarantine and write approved. Each target has its own Nexus. Page [11](11-options.md) compares this with two instances.

**One writer per store.** Every job that changes a store takes that store's lock first. That covers intake, promotion, the bundle build, the media write and the store's own upkeep. A second writer waits, or stops with a named error. A lock held by a dead job frees itself after a time limit, and the event is logged. So nobody keeps a timetable to protect a store. The lab has no such lock. People keep [quiet windows](../06-reference/glossary.md#quiet-window) instead ([#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158)).

## One item, end to end

```mermaid
sequenceDiagram
    autonumber
    actor Admin
    participant GL as DMZ GitLab
    participant ING as Acquire runner
    participant Q as Quarantine
    participant VET as Vetting and policy
    actor APP as Approver
    participant AS as Approved store
    participant BB as Bundle builder
    participant MED as Media
    participant IMP as Import station
    participant TS as Target store
    participant H as Target hosts

    Admin->>GL: MR adds the product to the catalog (exact digest or version, vendor hash, source)
    GL->>GL: second reviewer approves the MR (two people)
    GL->>ING: merge starts the acquire run
    ING->>ING: fetch exactly what is listed, check vendor signature and hash
    ING->>Q: seal the drop and push it through the firewall
    Q->>Q: intake job checks the hash list, loads whole or not at all
    Q->>VET: re-check vendor signature and hash, catalog match, malware, SBOM, vulnerabilities
    VET->>VET: evaluate policy
    alt policy says approval needed
        VET->>APP: findings and an approval request
        APP->>VET: approve, with a time-boxed risk acceptance, or reject
    end
    VET->>AS: promote by hash, sign the vetting attestation with the promotion key
    Note over AS: Dependency-Track watches the SBOMs for new CVEs
    BB->>AS: build a bundle for one target from the merged lock file
    BB->>MED: write the bundle, sign the manifest, set read-only, log serial and manifest hash
    MED->>IMP: carry the media to the target
    IMP->>IMP: verify the signature and every hash, check the bundle number
    IMP->>TS: load, prove every package installs, then commit tags and alias
    TS->>H: hosts patch natively from the store
```

A catalog change crosses as a drop of its own. A job in the vetting enclave opens a merge request on the enclave's own catalog. A person merges it. The enclave keeps its own reviewed copy and rejects anything that copy does not name.

## Artifact lifecycle

Every item carries a state, so anyone can tell where it is and why. The first design recorded each state as an annotation plus a signed attestation. The later design records it in the item's vetting record, as a decision and an approval block. Phase 2 adds the signature.

```mermaid
stateDiagram-v2
    [*] --> Requested: catalog change merged
    Requested --> Fetched: acquire job
    Fetched --> Quarantined: drop loaded
    Quarantined --> Rejected: hard fail or approver rejects
    Quarantined --> InReview: policy says approval needed
    Quarantined --> Approved: policy says auto
    InReview --> Approved: approver approves
    InReview --> Rejected: approver rejects
    Approved --> InBundle: lock merged, bundle built
    InBundle --> Imported: import station loads it
    Imported --> Deployed: hosts install
    Approved --> Recalled: new KEV or critical, or vendor pull
    InBundle --> Recalled
    Imported --> Recalled
    Deployed --> Recalled
    Recalled --> [*]
    Rejected --> [*]: record kept
```

A rejected item never promotes. Its record is kept for good. A drop rejected at intake keeps its bytes for a review window, and the job then deletes them. The window is a setting, 7 days in the lab. An item that vetting rejects or blocks also keeps its bytes for a review window. So does one an approver refuses. The promotion job then deletes the quarantine copy and records the removal. That window is a setting too, 30 days by default. Page [09](09-monitoring.md) covers recall.

## The control plane in brief

Three kinds of record in GitLab decide what moves. Git holds the decisions and exact hashes, never files.

1. **The catalog.** One entry for each product the program may use. Page [03](03-content-pipelines.md#the-catalog) lists its fields.
2. **System manifests.** One per target system. A manifest lists which catalog entries the system runs. Each is either pinned to an exact version or follows a channel, which is a rule that yields new content over time.
3. **Lock files.** Generated. A bot resolves each channel to an exact list of files and hashes. It proposes that list as the system's lock file, and a person merges it. A bundle is built from the merged lock only, and the lock is tagged with the bundle version.

The manifest records what people decided, and the lock file exactly what that meant on a given day. "What changed for target A between December and January" becomes a Git diff of two lock files. Changes follow merge requests with required approvers. The catalog owner approves catalog changes. The target owner approves manifest changes. The change board's approval is recorded on the merge request. Page [07](07-release-engineering.md) covers locks and baselines.

## Component inventory

| Component | Role | Production edition | Notes |
|---|---|---|---|
| GitLab Ultimate | Merge requests, pipelines, approval gates, policy enforcement, release repositories, audit | Both sides | Protected environments and deployment approvals form the approver's gate. Pipeline execution policies force the scan jobs. |
| Nexus Repository Pro | OCI registry (images, evidence), Helm, raw, PyPI | Both sides, to buy | Staging tag and move support Docker, Helm, Raw, Yum and PyPI. It supports OCI 1.1 referrers. |
| oc-mirror v2 | Mirrors the OpenShift release, operators and extra images to disk | Included with OpenShift | The image set configuration lives in GitLab. |
| Syft | SBOMs for images, file systems and archives | Open source | CycloneDX JSON is the main format. |
| cdxgen | SBOMs for source trees. An OS inventory of Windows reference builds, through osquery. | Open source | |
| Grype | Vulnerability scan of images, SBOMs and file systems | Open source | Reports KEV and EPSS. |
| Trivy | Vulnerability, misconfiguration, secret and licence scans | Open source | A second opinion to Grype. It also scans IaC and Helm. |
| ClamAV | Malware engine one | Open source | |
| Microsoft Defender, or OPSWAT MetaDefender | Malware engine two and more | Already held, or to buy | See page [11](11-options.md). |
| cosign | Signs and verifies images, files and attestations | Open source | Key-based, with no public transparency log. |
| ORAS | Pushes, pulls and copies OCI artifacts with their referrers | Open source | Moves evidence with content. |
| osslsigncode or sigcheck | Authenticode check of Windows binaries | Open source or free | |
| OpenSCAP and SCC | STIG and compliance scans of reference builds | Open source and program-owned | |
| Tenable | Credentialed scans of reference builds before deployment, and of deployed hosts | Program-owned | |
| DefectDojo | Aggregates and de-duplicates findings. Records risk acceptance with an expiry. | Open source, with a Pro option | See page [05](05-approval-and-findings.md). |
| Dependency-Track | Continuous SBOM monitoring | Open source | Uses Trivy as its analyzer. |
| OPA and Conftest, or a small policy script | Policy evaluation | Open source | The policy lives in the repository that security owns. |
| Vault or OpenBao (Transit) | Interim software key management, later backed by the HSM | Open source or Enterprise | See page [08](08-signing-and-keys.md). |
| Thales HSM | Holds the promotion key and the bundle key. Never exports them. | To buy | Phase 2. |
| Renovate | Proposes catalog updates in the DMZ. It never merges. | Open source | A person reviews each merge request. |

The first design listed Satellite for RHEL repositories. The later design replaces it with `reposync` and static repositories, so a target's [dnf](../06-reference/glossary.md#dnf) hosts keep the vendor's errata. Page [03](03-content-pipelines.md#rhel-repositories) gives the reason. Satellite's PXE and kickstart role belongs to provisioning, which this design leaves out of scope.

## What the lab built

**Built.** The zones, in a smaller form. A DMZ fetches, the intake holds drops in quarantine, vetting checks them and promotion fills the approved store. The [lab and its operation](../03-as-built/05-lab-and-operations.md) shows the hosts. The firewall allows the single flow, as the [firewall policy](../06-reference/firewall-policy.md) lists.

**Changed while building.**

- The vetting enclave is two hosts. One runs GitLab, and one runs Nexus with its own data disk. The lab has no HSM, no DefectDojo, no Dependency-Track and no OPA. See [lab versus production](../03-as-built/11-lab-vs-production.md).
- Firewalld on each host stands in for the firewall appliance, on one flat switch. A second table refuses published container ports.
- The lab uses Nexus Community Edition 3.98.3 and GitLab Community Edition. Community Edition has no required approvers and no protected environments. "Only Maintainers merge" stands in, so the gate is weaker. See [promote](../03-as-built/07-promote.md).
- Quarantine and the approved store are separate repositories in one Nexus instance, as designed.
- Lifecycle states live in each file's vetting record, as a decision and an approval block. They are not signed. See [vetting](../03-as-built/04-vetting-recheck.md).
- The intake is Caddy in front of Nexus. The DMZ host reaches more than the catalog's sources, so the egress allowlist is not built. See [the DMZ](../03-as-built/02-dmz-acquire.md) and [crossing 1](../03-as-built/03-crossing-1-and-intake.md).
- The control plane is built as designed, with CE stand-ins for approvers. A bot proposes each lock as a merge request. See [the control plane](../03-as-built/01-control-plane.md).

**Planned for Phase 2 or 3.** The HSM keys and signed vetting attestations. Imports that fail closed on signatures. Two-person approval. Automated policy gates in Phase 3.

**Not built, and in no phase.** Integration-lab reference builds scanned with Tenable and SCC. A second malware engine. Satellite, Quay and a media kiosk. Page [11](11-options.md) names the options.
