# 07. Release engineering

This page says how a target's software baseline is defined, versioned and proven before it crosses. Read it if you own a target's baseline, cut releases or plan a rehearsal. It follows [06 transfer and import](06-transfer-and-import.md). The first design called the quarterly release a "CS release", short for Cybersecurity Patch release. This page says "baseline release".

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F6](../07-roadmap/02-phase-1-one-shot.md#os-f6-pack-a-bundle-per-target) builds the lock. No story builds baseline releases, the rehearsal, overlays or bare-metal provisioning.

## Two cadences, two different questions

The bulk data and the decision about what a system runs move on different clocks. That keeps the decision small enough to review.

| | Content transfer | Baseline release |
|---|---|---|
| Question | What approved content can targets reach? | What exactly does system X run, and how do we rebuild it from bare metal? |
| Cadence | Monthly, plus emergency | Quarterly, plus emergency increments |
| Contents | Content and its evidence | A manifest that pins content by digest, plus Ansible roles, hardening updates, scripts, install notes, provisioning assets and network templates |
| Lands in | Each target's store | Each target |
| Deploys anything? | No | Yes |

A release is a short decision, "pin these digests", far easier to review than a drive full of files.

## The baseline is a lock

In the current design each target system's software baseline is a tagged lock file in git. Each bundle number maps one to one to that tag. That link makes bought and open-source software controllable like the program's own code.

Under control: catalog entries, system manifests, lock files, bundles, pipeline code and the public trust anchors.

Status accounting gives three answers for each system:

| Question | Answered by |
|---|---|
| What is approved? | The manifest and the lock in git |
| What was delivered? | The last bundle the import station accepted |
| What is installed? | Host facts and scan results |

Any difference is drift and gets reported. Comparing delivered with installed catches software that arrived outside the pipeline. [02 architecture](02-architecture.md) traces an installed file back to the vendor. [09 monitoring](09-monitoring.md) covers drift reports.

Rollback comes free. The approved store keeps earlier baselines. Each target keeps its current and previous bundle, so it can roll back with no new crossing.

## Baseline releases for many baselines

A program with many similar systems can add a layer. A release has a common layer for all baselines and a small overlay for each. The first design assumed five baselines across twelve environments. Treat those numbers as an example.

```mermaid
flowchart TB
  subgraph COMMON["Common layer, shared by all baselines"]
    C1["RHEL 8, 9 and 10<br/>content versions"]
    C2["OpenShift release<br/>and operators"]
    C3["Common containers<br/>and charts"]
    C4["Common Ansible roles<br/>hardening"]
    C5["Network images"]
    C6["Windows updates<br/>and serviced images"]
    C7["ESXi bundles"]
  end
  subgraph OVERLAYS["Baseline overlays"]
    B1["B1"]
    B2["B2"]
    B3["B3"]
    B4["B4"]
    B5["B5"]
  end
  COMMON --> B1 & B2 & B3 & B4 & B5
  B1 --> R1["REL-B1-2027Q1-r1"]
  B2 --> R2["REL-B2-2027Q1-r1"]
  B3 --> R3["REL-B3-2027Q1-r1"]
  B4 --> R4["REL-B4-2027Q1-r1"]
  B5 --> R5["REL-B5-2027Q1-r1"]
  R1 --> ENVS1["Systems on B1"]
  R2 --> ENVS2["Systems on B2"]
  classDef planned stroke-dasharray: 5 5
  class COMMON,OVERLAYS,R1,R2,R3,R4,R5,ENVS1,ENVS2 planned
```

*Dashed boxes are design only. The lab did not build the release layer.*

As systems converge on OpenShift, the common layer grows and the overlays shrink. That is the payoff of standardizing.

### The release manifest

```yaml
# releases/B2/REL-B2-2027Q1-r1.yaml
release: REL-B2-2027Q1-r1
baseline: B2
supersedes: REL-B2-2026Q4-r2
common: common/2027Q1-r1.yaml          # pinned common layer
content:
  repos:
    - ref: store/repos/rhel-9-baseos@sha256:5c3e...   # a pinned RPM tree, already transferred
    - ref: store/repos/rhel-8-baseos@sha256:d04a...
  images:
    - ref: store/ocp/release@sha256:9a7c...
    - ref: store/apps/zeek@sha256:41be...
  files:
    - ref: store/files/cisco/cat9k-iosxe@sha256:ab12...
    - ref: store/files/windows/kb5068xxx-x64@sha256:77d0...
  charts:
    - ref: store/charts/ingress-nginx@sha256:1c2d...
git:
  - repo: iac/ansible-stig-rhel9
    tag: v4.3.0                          # signed tag
  - repo: iac/provisioning
    tag: v2.11.0
  - repo: net/templates
    tag: v1.8.0
docs:
  - repo: docs/install-guide-b2
    tag: REL-B2-2027Q1-r1
```

### The release pipeline

1. Resolve every reference. Fail if anything is not in the approved store.
2. Check that every digest has a valid promotion attestation.
3. Create git bundles at the signed tags.
4. Run infrastructure-code checks on the referenced repos: ansible-lint, KICS or Checkov, and Trivy config.
5. Build the release index, an OCI artifact that lists every digest. Sign it with the bundle key. See [08](08-signing-and-keys.md).
6. Run the reference build and the rehearsal below.
7. Render the release evidence report.
8. The approver signs off the release, in a protected environment.
9. Hand the release to the media custodians.

### Versioning

`REL-<baseline>-<YYYY>Q<n>-r<rev>[-E<n>]`

- `r<rev>` re-cuts the same quarterly release, to fix something before or after deployment.
- `-E<n>` is an emergency increment. See [05](05-approval-and-findings.md#the-emergency-path).

Each system's `release.yaml` in the target's GitLab records which release it runs. That also gives a component inventory for the target: which systems run which digests.

## Air-gap rehearsal

The rehearsal fixes the failure "we reached the target and a dependency was missing". It builds the real bundle and rebuilds a system from it with no route out.

```mermaid
flowchart LR
  REL["Release candidate"] --> MEDIA["Build the transfer bundle<br/>exactly as for real media"]
  MEDIA --> SIM["Air-gap simulator in the lab<br/>isolated network, no route out"]
  SIM --> HYD["Hydrate the local store<br/>from the bundle only"]
  HYD --> BM["Bare-metal rebuild of a<br/>representative baseline<br/>ESXi, OpenShift, RHEL, Windows, network"]
  BM --> SCN["Scan the built systems<br/>compliance scanners, Grype,<br/>Trivy, operations bill of materials"]
  BM --> LOG["Missing-content detector<br/>failed pulls, 404s, dnf errors"]
  SCN --> EV["Release evidence"]
  LOG --> EV
  classDef planned stroke-dasharray: 5 5
  class SIM,HYD,BM,SCN,LOG,EV planned
```

*Dashed boxes are not built. The lab's closure proof and Gate 1 walk cover part of the same question.*

- The simulator's mirrors are wiped and hydrated from the bundle every time. Nothing is left from earlier runs.
- The missing-content detector collects store 404s, package-manager "nothing provides" errors and image-pull failures during the rebuild. Any hit fails the rehearsal, catching the dependency you would otherwise find at the target.
- The scans of the built systems show what B2 looks like after the release is applied, before it goes anywhere.
- You do not need five full environments. Rehearse the baselines with the most change each quarter, and always rehearse the common layer. Size the lab for one representative environment plus a network pod.
- Limit: the lab holds only vetting-side configuration. Target-side overlays are not exercised there.

## Target-side overlays

The target merges the shared release content with data that exists only in the target.

```text
Target GitLab
├── imported/                      # git bundles from the vetting side (read-only mirrors)
│   ├── iac/ansible-stig-rhel9 @ v4.3.0
│   └── iac/provisioning @ v2.11.0
└── env/                           # target-only
    ├── env-03/inventory/          # hosts, addresses, VLANs
    ├── env-03/vars/               # sensitive variables
    └── env-03/release.yaml        # "env-03 runs REL-B2-2027Q1-r1"
```

Ansible roles and templates are generic and come from the vetting side. Inventories and variables are specific to one environment and stay in the target. Keep that split strict, so nothing sensitive ever has to exist on the vetting side.

## Bare-metal provisioning

A release carries what the provisioning stack needs. The stack's design is out of scope. These are the touchpoints.

| Layer | Provisioning approach | The release carries |
|---|---|---|
| Network | Zero-touch provisioning, PnP or bootstrap. See [12 network automation](12-network-automation.md). | Images, templates, Ansible |
| ESXi | PXE and a scripted install (kickstart) | ESXi images and bundles, kickstart templates |
| OpenShift | Agent-based installer, disconnected, pointing at the local registry | Release images, the installer, `ImageDigestMirrorSet` and image policy files |
| RHEL | PXE and kickstart, from an existing PXE service | Pinned RPM trees, kickstart templates |
| Windows | WDS or PXE with an unattended install and DISM-serviced images. MDT is retired. | Serviced images, updates, unattend templates |

## What the lab built

| Part | Status |
|---|---|
| A baseline for a target is one lock file. A merged lock builds one numbered bundle. | Built. See [the control plane](../03-as-built/01-control-plane.md) and [the bundle build](../03-as-built/08-bundle-build.md). |
| The build proves every package installs from the bundle alone | Built. It solves against each bootc baseline. A missing dependency fails the build. |
| A bundle is built per target whenever its lock merges. The bundle manifest takes the place of the release manifest. | Changed. The lab has no quarterly release, shared layer or overlays. |
| Bundle numbers `<target>-<yyyy.mm>-<n>` | Built, in place of release names. |
| Ansible roles, hardening roles, install guides and provisioning assets in a release | Not planned. Hosts patch the way they do today, which the design puts out of scope. |
| Air-gap rehearsal and the missing-content detector | Not built. No phase names them. The closure proof and the Gate 1 walk cover part of the same question. |
| Lock baselines for every system, and a signed bundle | Planned for Phase 2. |
| Change-only bundles | Planned for Phase 3. |
| Release evidence report | Not built. The bundle carries `BUNDLE.md` and `BUNDLE.html` for readers. |
| A `release.yaml` per target | Not built. The lab has one target and no release layer. |

Read more:

- [The bundle build](../03-as-built/08-bundle-build.md) covers the build job, its proofs and its media write.
- [Pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md) covers the walk that traces an installed file back to the vendor.
- [Lab versus production](../03-as-built/11-lab-vs-production.md) lists the stand-ins.
