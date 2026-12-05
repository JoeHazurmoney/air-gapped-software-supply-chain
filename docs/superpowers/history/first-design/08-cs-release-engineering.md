> **Moved.** The current page is [Release engineering](../../../02-design/07-release-engineering.md).

# 08 — CS Release Engineering

> **Status (December 2026):** Changed while building, with no quarterly release and one bundle per target. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#08-release-engineering-for-target-systems).

## 8.1 Two cadences, two different things

| | Monthly content transfer | Quarterly CS release |
|---|---|---|
| Question it answers | "What approved content is available on the high side?" | "What exactly does environment X run, and how do we build it from bare metal?" |
| Contents | Content + evidence | Release manifest (pins content by digest) + Ansible roles + STIG role updates + scripts + install instructions + provisioning assets + network templates |
| Lands in | Hub trusted (H3) | Each environment |
| Deploys anything? | No | Yes |

Decoupling these means the bulk data flows steadily, and the CS release is a small, reviewable decision: "pin these digests." That's far easier to review than "here's a drive full of stuff."

## 8.2 Release structure

```mermaid
flowchart TB
    subgraph COMMON["Common layer - shared by all baselines"]
        C1["RHEL 8/9/10 CV versions"]
        C2["OCP release + operators"]
        C3["Common containers + charts"]
        C4["Common Ansible roles<br/>STIG hardening"]
        C5["Network images<br/>Cisco, Juniper, PAN"]
        C6["Windows KBs + serviced WIMs"]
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
    B1 --> R1["CS-B1-2027Q1-r1"]
    B2 --> R2["CS-B2-2027Q1-r1"]
    B3 --> R3["CS-B3-2027Q1-r1"]
    B4 --> R4["CS-B4-2027Q1-r1"]
    B5 --> R5["CS-B5-2027Q1-r1"]
    R1 --> ENVS1["Envs on B1"]
    R2 --> ENVS2["Envs on B2"]
```

As the environments converge on OpenShift, the common layer grows and the overlays shrink. That's the payoff of standardizing.

## 8.3 Release manifest

```yaml
# releases/B2/CS-B2-2027Q1-r1.yaml
release: CS-B2-2027Q1-r1
baseline: B2
supersedes: CS-B2-2026Q4-r2
common: common/2027Q1-r1.yaml          # pinned common layer
content:
  satellite:
    - content_view: RHEL9-base
      version: "2026.12"                # CV version already transferred
    - content_view: RHEL8-legacy
      version: "2026.12"
  images:
    - ref: nexus/ocp/release@sha256:9a7c...
    - ref: nexus/apps/zeek@sha256:41be...
  files:
    - ref: nexus/files/cisco/cat9k-iosxe@sha256:ab12...
    - ref: nexus/files/windows/kb5068xxx-x64@sha256:77d0...
  charts:
    - ref: nexus/charts/ingress-nginx@sha256:1c2d...
git:
  - repo: iac/ansible-stig-rhel9
    tag: v4.3.0                          # signed tag
  - repo: iac/provisioning
    tag: v2.11.0
  - repo: net/templates
    tag: v1.8.0
docs:
  - repo: docs/install-guide-b2
    tag: CS-B2-2027Q1-r1
```

**Release pipeline (low side)**

1. Resolve every reference. **Fail if anything isn't in trusted**, i.e., not approved.
2. Check that every digest has a valid AuthorizingBody-1 promotion attestation.
3. Create git bundles at the signed tags.
4. Run IaC checks (ansible-lint, KICS/Checkov, Trivy config) on the referenced repos.
5. Build the **release index** (OCI artifact listing every digest) and sign it with the release key.
6. Run the reference build and air-gap rehearsal (8.4).
7. Render the release evidence report.
8. SecurityOfficer-1 release sign-off (protected environment).
9. Hand to CM for media.

## 8.4 Air-gap rehearsal

The fix for "we got to the highersensitivity side and a dependency was missing."

```mermaid
flowchart LR
    REL["Release candidate"] --> MEDIA["Build transfer bundle<br/>exactly as for real media"]
    MEDIA --> SIM["Air-gap simulator in lab<br/>isolated network, no route out"]
    SIM --> HYD["Hydrate local Nexus + Satellite<br/>from the bundle ONLY"]
    HYD --> BM["Bare-metal rebuild of a<br/>representative baseline<br/>ESXi, OCP, RHEL, Windows, network"]
    BM --> SCN["Scan built systems<br/>Tenable, SCC, OpenSCAP,<br/>Grype, Trivy, cdxgen OBOM"]
    BM --> LOG["Missing-content detector<br/>failed pulls / 404s / dnf errors"]
    SCN --> EV["Release evidence"]
    LOG --> EV
```

- The simulator's mirrors are wiped and re-hydrated from the bundle **every time**. Nothing is left over from earlier runs.
- **Missing-content detector:** collect Nexus 404s, Satellite/dnf "nothing provides" errors, and image-pull failures during the rebuild. Any hit fails the rehearsal. That's the dependency you'd otherwise discover on the highersensitivity side.
- The scans of the built systems are your **pre-deploy vulnerability picture**: "this is what B2 looks like after CS-B2-2027Q1-r1 is applied," before it ever goes high.
- **Lab size:** you don't need 5 full environments. Rotate: rehearse the baselines with the most change each quarter, and always rehearse the common layer. Size the lab for one representative environment plus a network pod.
- **Limitation:** the lab only has lowersensitivity configuration data. highersensitivity overlays (8.5) aren't exercised on the low side.

## 8.5 highersensitivity overlays

The high side merges lowersensitivity release content with highersensitivity environment data:

```text
High-side GitLab
├── imported/                      # git bundles from low side (read-only mirrors)
│   ├── iac/ansible-stig-rhel9 @ v4.3.0
│   └── iac/provisioning @ v2.11.0
└── env/                           # high-side-only
    ├── env-03/inventory/          # hosts, IPs, VLANs
    ├── env-03/vars/               # highersensitivity variables
    └── env-03/release.yaml        # "env-03 runs CS-B2-2027Q1-r1"
```

The Ansible roles and templates are generic (low side). Inventories and variables are environment-specific (high side). Keep this separation strict, so nothing highersensitivity ever needs to exist on the low side.

## 8.6 Versioning

`CS-<baseline>-<YYYY>Q<n>-r<rev>[-E<n>]`

- `r<rev>`: re-cut of the same quarterly release (fixes before or after deployment)
- `-E<n>`: emergency increment

Each environment's GitLab `release.yaml` records which release it runs, which also gives you a high-side CM-8 inventory: "which environments run which digests."

## 8.7 Bare-metal provisioning tie-in

The release carries what the provisioning stack needs. Design of that stack is out of scope here, but these are the touchpoints:

| Layer | Provisioning approach | Release carries |
|-------|----------------------|-----------------|
| Network | ZTP / PnP / bootstrap (see [13](13-network-automation.md)) | Images, templates, Ansible |
| ESXi | PXE + scripted install (kickstart) | ESXi ISO/bundles, ks templates |
| OpenShift | Agent-based installer, disconnected, pointing at local Nexus | Release images, installer, `ImageDigestMirrorSet`, `ClusterImagePolicy` |
| RHEL | Satellite provisioning (PXE + kickstart) or existing PXE | CV versions, kickstart templates |
| Windows | WDS/PXE + autounattend with DISM-serviced WIMs (MDT is retired) | Serviced WIMs, KBs, unattend templates |
