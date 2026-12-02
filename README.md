# Secure Supply Chain Architecture (Low-to-High, Air-Gapped)

> **About this repo:** This is a public snapshot of a private working repo, taken on 2026-12-01. Links to its issues and pull requests point to that private repo, so they won't open for you.

**Status:** Draft v0.1 — initial architecture for discussion. A proof of concept is being built step by step in [lab/](lab/README.md), and these docs are corrected as it goes.
**Compliance framework:** RMF (NIST SP 800-53 Rev 5 / CNSSI 1253)
**Boundaries:** AuthorizingBody-1 (lowersensitivity, internet-connected ingest + trusted connected environment) → AuthorizingBody-2 (highersensitivity, 12 air-gapped environments, 5 baselines)

## What this is

A design for bringing patches, FOSS, container images, Helm charts, manifests, and COTS products in from the internet, vetting them, getting SecurityOfficer approval, and promoting them to a trusted internal repository. The vetting evidence travels with every artifact. From there, content is used in the connected environment or carried one-way on FIPS 140 removable media to the highersensitivity side. The highersensitivity side re-verifies and re-scans the content under its own AuthorizingBody, then deploys it into 12 air-gapped environments as quarterly Cybersecurity Patch (CS) releases.

## Current design: start here

**[Cross-Enclave Software Supply Chain Architecture](cross-enclave-architecture.md)** is the design the proof of concept builds toward: DMZ acquire, then a vetting enclave, then signed bundles to each target, delivered in three phases. It's kept up to date as the lab proves each part. Docs 01-17 below are the earlier, broader design. They will be reconciled with it once the proof of concept is done.

What's built so far: [docs/as-built/](docs/as-built/README.md)

## Reading order (earlier design)

| # | Doc | What it covers |
|---|-----|----------------|
| 01 | [Context, scope, assumptions](01-context-scope-assumptions.md) | Goals, constraints, what's in and out, assumptions I made for you |
| 02 | [Architecture overview](02-architecture-overview.md) | Zones, components, end-to-end flow, artifact lifecycle |
| 03 | [Content pipelines](03-content-pipelines.md) | How each content type (RHEL, OCP, containers, Windows, Cisco, Juniper, Palo Alto, VMware, FOSS, Zeek) is acquired, vetted, stored |
| 04 | [Vetting and evidence](04-vetting-and-evidence.md) | Every check, every tool, the evidence model, OCI/ORAS evidence bundles explained |
| 05 | [Approval policy and findings management](05-approval-policy-and-findings.md) | Your severity policy as code, SecurityOfficer gates, DefectDojo, VEX, emergency path |
| 06 | [Transfer to the high side](06-transfer-to-high-side.md) | Media build, chain of custody, transfer manifest, trust anchors, weekly scanner DB runs |
| 07 | [High-side operations](07-high-side-operations.md) | Receipt, re-verification, re-scan, SecurityOfficer-2 gate, hub-and-spoke to 12 environments, deploy-time enforcement |
| 08 | [CS release engineering](08-cs-release-engineering.md) | Monthly content vs quarterly CS release, baselines, release manifest, bare-metal rebuild rehearsal |
| 09 | [Signing and key management](09-signing-and-key-management.md) | Keys per boundary and role, phased path from software keys to HSM-backed PKI, CNSA |
| 10 | [Continuous monitoring](10-continuous-monitoring.md) | Dependency-Track, scheduled re-scans, recall/revocation |
| 11 | [RMF control mapping](11-rmf-control-mapping.md) | Which controls each part satisfies and what evidence it produces |
| 12 | [Options: good / better / best](12-options-good-better-best.md) | Purchase and design options with a recommendation for each |
| 13 | [Network automation (adjacent)](13-network-automation.md) | Config-as-code and zero-touch provisioning for Cisco/Juniper/Palo Alto |
| 14 | [Risks and open questions](14-risks-and-open-questions.md) | Things that will bite you, and decisions still needed |
| 15 | [Glossary](15-glossary.md) | Terms for SecurityOfficers, AuthorizingBodys, and new team members |
| 16 | [Implementation roadmap (maturity model)](16-implementation-roadmap.md) | How to get from today to this end state in small increments: Levels 0–5, exit criteria, metrics |
| 17 | [Features: Level 0 and Level 1](17-features-level0-and-1.md) | Feature definitions, dependencies, and testable acceptance criteria for Levels 0 and 1 |

> Docs 01–15 describe the **end state**. Doc 16 describes the path. Start implementation planning there.

## Proof of concept

[lab/](lab/README.md) is a working prototype of this design on one Windows PC with Hyper-V. It's built one step at a time. Hosts are RHEL 10 image-mode (bootc) VMs, PXE-installed from an internal registry with the roles from [architecture-bootc-airgap](https://github.com/JoeHazurmoney/architecture-bootc-airgap), pinned by commit. AlmaLinux 10.2 stands in for RHEL 10.2 so no subscription is needed.

| Story | What's built | Design reference |
|---|---|---|
| P1-F0-S0 (step 1) | `acquire01`: the DMZ acquire host, with podman and an uplink for egress | [Cross-enclave](cross-enclave-architecture.md) "Acquire (DMZ)"; 02 §2.2 (Z1 Ingest), 17 F1.1 |

Work follows the cross-enclave roadmap, Phase 1 (Foundation) first. Each story has a GitHub issue labelled with its phase and feature.

## Key decisions in this draft

| ID | Decision | Why | Doc |
|----|----------|-----|-----|
| D1 | Use the native tool for each content type: **Satellite** for RPMs, **oc-mirror** for OpenShift, **Nexus Pro** for OCI images, Helm, and discrete files | Forcing RPM snapshots and OCP mirroring through Nexus is fighting the tool. Nexus is excellent at what it's good at. | 03, 12 |
| D2 | **Every vetted item has an OCI identity.** Evidence attaches to it as signed OCI referrers (cosign/ORAS). Non-container files are wrapped as OCI artifacts. | One mechanism moves content *and* evidence together, across media, verifiably. | 04 |
| D3 | **Scan what you will deploy**, not just what you download. Build reference systems from each release candidate in an integration lab and scan them (Grype, Trivy, Tenable, SCC, OpenSCAP) before anything goes high. | Gives you the "know before you deploy" picture you want. It also catches missing dependencies before they reach the highersensitivity side. | 04, 08 |
| D4 | **Policy as code** for the approval gate. Your severity rules plus a few hard-fail integrity rules run in the GitLab pipeline. DefectDojo records findings and time-boxed SecurityOfficer risk acceptances. | Replaces subjective review with a repeatable, auditable rule. SecurityOfficers only spend time on what the rule flags. | 05 |
| D5 | **Separate signing keys per boundary and per role** (attest, approve, release). The high side verifies low-side signatures and adds its own. | Each AuthorizingBody gets their own evidence; neither side can forge the other's approval. | 09 |
| D6 | **Two cadences:** monthly content transfers (land in high-side trusted, not deployed) and quarterly CS releases (pin content by digest + instructions + Ansible + scripts). Scanner DBs ride weekly with AV/Tenable updates. | Decouples the bulk data movement from the release decision. | 06, 08 |
| D7 | **High-side hub-and-spoke** (assumption): one hub enclave receives media, re-scans, and gets the SecurityOfficer-2 approval once. Spoke media for the 12 environments is cut from the hub. | 12 independent re-vetting efforts under the same AuthorizingBody is wasted effort. **Needs your confirmation (open question Q1).** | 07, 14 |
| D8 | **Air-gap rehearsal**: before media goes high, hydrate an isolated low-side mirror from the *exact* media image and do a bare-metal rebuild from it. | Directly targets the "got to the highersensitivity side and a dependency was missing" pain. | 08 |

## Top risks you should look at first

1. **vSphere 7 reached End of General Support on Oct 2, 2025.** Unless you have an extended support agreement, there are no new patches to bring in. See [14](14-risks-and-open-questions.md).
2. **Windows 10 reached end of support on Oct 14, 2025.** Patches now require Extended Security Updates (ESU) licensing.
3. **Microsoft Deployment Toolkit (MDT) is retired.** If your Windows bare-metal builds use MDT, that's a migration item.
4. **The DTA's file-type rules may not like OCI layouts** (directories of extension-less, hash-named files). Check this with your Data Transfer Agent before committing to the media format.
5. **The high-side hub enclave may not exist yet.** D7 depends on it.

## Diagrams

All diagrams are Mermaid and render in GitLab. No external tooling needed.

## License

MIT. See [LICENSE](LICENSE).
