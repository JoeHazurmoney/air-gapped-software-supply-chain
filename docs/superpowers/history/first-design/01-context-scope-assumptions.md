> **Moved.** The current page is [Scope and assumptions](../../../02-design/01-scope-and-assumptions.md).

# 01 — Context, Scope, and Assumptions

> **Status (December 2026):** Changed while building, with one DMZ and one vetting enclave in place of 12 environments. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#01-context-scope-and-assumptions).

## Goals

1. Bring content in from the internet through **one controlled path**, with no side doors.
2. Vet every item: integrity, authenticity, malware, vulnerabilities, composition (SBOM), and configuration where it applies.
3. Use the vendor's hashes and signatures whenever the vendor provides them.
4. Gate promotion on a **written, repeatable policy**, with SecurityOfficer sign-off only where the policy says it's needed.
5. Keep a **trusted repository** holding only approved content plus its evidence.
6. Move content **one way** to the highersensitivity side on FIPS 140 media, with the evidence travelling alongside.
7. Let the highersensitivity side's AuthorizingBody **produce their own evidence** (re-verify, re-scan, SecurityOfficer-2 approval) while still being able to see and verify the low side's.
8. Assemble **quarterly CS releases** per baseline that are complete enough to rebuild an environment from bare metal.
9. **Keep watching** approved content after approval: new CVEs, recalls.

## Non-goals (for this draft)

- Building anything. This is architecture only.
- Replacing Tenable or SCC. They stay as the authoritative scanners for deployed hosts. This design adds *pre-deployment* scanning alongside them.
- Full design of the bare-metal provisioning stack. It's referenced where releases feed it. [13](13-network-automation.md) sketches the network piece.

## Environment facts (from you)

| Item | Value |
|------|-------|
| Org | CustomerOrg |
| Low side | lowersensitivity. Internet egress tightly allowlisted. Staging and trusted-connected share one system/boundary (AuthorizingBody-1), logically separated. |
| High side | highersensitivity. 12 air-gapped environments, 5 distinct baselines, one AuthorizingBody (AuthorizingBody-2). |
| Transfer | One-way low→high. FIPS 140 Apricorn encrypted drives. CM creates the media and sets it read-only with a PIN known only to CM. Security holds custody. SAs/installers know the read-unlock PIN. |
| Platform | GitLab Ultimate. Nexus Pro (planned purchase). Satellite present on the trusted-connected side (to be confirmed). OCP/Kubernetes available to run tooling. |
| Keys | Software keys now. HSM on the medium-term roadmap. |
| Content | RHEL 8/9/10 (full repos), OpenShift, VMware vSphere 7, Windows 10/11/Server, Cisco (IOS-XE, NX-OS, ASA, FTD), Juniper, Palo Alto, container images, Helm charts, manifests, FOSS binaries, FOSS built from source (e.g., Zeek) |
| Required tools | Tenable, SCC. Iron Bank images preferred when available, not required. |
| Preferred tools | Syft, Grype, Trivy; cdxgen where Syft doesn't fit |
| Cadence | Monthly content transfers. Weekly scanner DB + AV + Tenable plugin transfers. Quarterly CS release per environment. Emergency out-of-cycle path exists. |
| Intake | Admins only, via GitLab MR to a declarative intake list |
| Retention | Artifacts 1 year. Rejected artifacts deleted; their scan record kept. |
| Licensing | Can buy what's needed. Stepping-stone approaches are welcome. |

## Assumptions I made (please correct)

| # | Assumption | Impact if wrong |
|---|-----------|-----------------|
| A1 | There is (or can be) a **high-side hub enclave** under AuthorizingBody-2 that receives low-side media and serves as the high-side vetting point. The 12 environments receive media cut from the hub. | If every environment must ingest directly from low-side media, then re-vetting happens 12 times and the low side cuts up to 12 media sets. The design still works; it just costs more. See [07](07-high-side-operations.md#72-option-b-direct-to-each-environment). |
| A2 | The 12 environments cannot reach each other or the hub over a network. High→high movement is also by media, but within one AuthorizingBody and one classification it's simpler. | If a highersensitivity WAN connects them, the hub could serve spokes over the network (Satellite Capsules, Nexus replication). |
| A3 | Windows patching uses **per-KB downloads from the Microsoft Update Catalog** as the vetted unit. They're deployed with Ansible and slipstreamed into install images with DISM. WSUS export/import stays an option. | See [03](03-content-pipelines.md#36-windows). |
| A4 | VMware content is downloaded **manually** from the Broadcom support portal (offline bundles, ISOs, VIBs). vLCM online depots aren't used. | The Broadcom "download token" only matters for automated depot access (vLCM/UMDS pulling over the internet). Manual portal downloads don't need it. |
| A5 | Vendor portals that require interactive login with MFA (Cisco, Juniper, Palo Alto, Broadcom, Microsoft VLSC) are downloaded **by a person on an ingest workstation**, not by automation. | Cisco and others offer download APIs for some contract types. Automation can be added per vendor later. |
| A6 | Each high-side environment has its own local content services (Nexus + Satellite or equivalent), because provisioning from bare metal needs local PXE/kickstart/registry. | Drives high-side licensing (12× Satellite?). See [12](12-options-good-better-best.md#rpm-content). |
| A7 | highersensitivity configuration data (IPs, hostnames, environment-specific variables) is authored **on the high side**. Low-side releases carry templates, roles, and code, never highersensitivity values. | If some highersensitivity-environment data is lowersensitivity-releasable, more can be pre-built low. |
| A8 | The SecurityOfficers and AuthorizingBodys will accept **machine-generated evidence reports** (HTML/PDF rendered from the signed evidence) as the review package. | If they need eMASS-native artifacts, add an export step (DefectDojo → POA&M format). |
| A9 | NSS crypto rules (CNSSP 15 / CNSA) apply to signatures used on the highersensitivity side. | Affects key algorithm choice. See [09](09-signing-and-key-management.md#93-algorithms). |
| A10 | Ansible collections and Python packages needed by tooling and roles also have to come through this pipeline. | Not listed in your content types but almost certainly needed. Nexus Pro PyPI repos + (optionally) Nexus Firewall fit here. |

## Design principles

1. **Native tool per content type, one evidence model across all of them.**
2. **Identify everything by digest, never by tag or filename.** Tags and filenames lie; hashes don't.
3. **Verify upstream first, then add your own.** Vendor signature → vendor hash → our scans → our signature.
4. **Scan what you deploy.** For repo content (RHEL), scanning the repo is noise because it holds every historical version. Scan the reference builds made from it.
5. **Each boundary signs its own evidence with its own keys.** No boundary can forge another's approval.
6. **Trust anchors arrive by a different path than the content.**
7. **The pipeline enforces; people decide.** Humans make the risk decisions; the pipeline makes sure no step was skipped.
8. **Stepping stones.** Every component has a "start here" version that upgrades without redesign (keys → HSM, OSS → commercial).
