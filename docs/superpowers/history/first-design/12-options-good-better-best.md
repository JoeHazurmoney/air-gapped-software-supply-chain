> **Moved.** The current page is [Options: good, better, best](../../../02-design/11-options.md).

# 12 — Options: Good / Better / Best

> **Status (December 2026):** Changed while building, with RPM content kept as raw files, outside all three options. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#12-options-good-better-best).

**Good** = works now with minimal purchase. **Better** = recommended target. **Best** = where to grow. ★ marks the recommendation.

## RPM content

| | Option | Pros | Cons |
|---|---|---|---|
| Good | `dnf reposync` into Nexus Yum hosted repos with dated paths (`rhel9-baseos-2026.11`) | Uses Nexus only | Snapshots by convention, not by the tool; manual metadata handling; no errata awareness; no provisioning |
| Better | **Pulp** (standalone `pulp_rpm`) | Real versioned repos, publications, import/export for disconnected sites, free | You support it yourself; another tool to run; no Red Hat entitlement integration |
| ★ Best | **Red Hat Satellite** (low: connected; high: disconnected with Inter-Satellite Sync) | Supported by Red Hat for exactly this; content view versions = dated baselines; errata; incremental export/import; PXE/kickstart provisioning | Subscription cost on the high side (hub + possibly per environment); heavier footprint |

**What Pulp is:** an open-source content-management platform. It's actually the content engine *inside* Satellite (Satellite = Foreman + Katello + Pulp + Candlepin). Standalone, it manages RPM, container, Ansible, Python, and file repos with versioned snapshots and import/export. Choose Pulp if you want Satellite's snapshot model without Satellite's cost or footprint, and you're willing to support it yourself.

**Recommendation:** Satellite, since you already have it low side and need bare-metal provisioning. Open question: high-side licensing for a hub + 12 environments. A middle path: Satellite at the hub; spokes get either Satellite or a simple read-only HTTP repo (Nexus Yum hosted or Apache) loaded from the hub's export. That's fine for patching, but loses Satellite provisioning in the spokes.

## Nexus separation

| | Option | Notes |
|---|---|---|
| Good | One Nexus Pro instance; separate blob stores, repos, roles, content selectors; quarantine repos never in a group repo | Meets "logical separation" but one admin or one compromise spans both |
| ★ Better | **Two Nexus Pro instances** (quarantine, trusted) in separate OCP namespaces with NetworkPolicies and separate admin roles; promotion via `oras copy -r` or Nexus replication | Clean blast-radius separation; still one boundary |
| Best | Better + separate infrastructure for the ingest/quarantine side (dedicated nodes/cluster) | When Z1/Z2 should be treated as higher risk |

## Nexus add-ons (Firewall / Lifecycle)

| Product | What it does | Fit here |
|---------|-------------|----------|
| **Nexus Repository Pro** ★ | HA, staging (tag + move), cleanup policies, RBAC, support | **Buy.** Core. |
| **Sonatype Repository Firewall** | Blocks or quarantines malicious/risky components at proxy time, using Sonatype's intelligence feed | Strong for **language ecosystems** (PyPI, npm, Maven, NuGet). Weak for your core content (RPMs, Windows, firmware, vendor images). **Evaluate** if PyPI/Ansible tooling deps are significant; otherwise defer. |
| **Sonatype Lifecycle** | SBOM policy, license and vulnerability policy across apps | Overlaps Dependency-Track + DefectDojo + your policy engine. Depends on Sonatype's data service, which is awkward on the high side. **Defer.** |

## OCI registry for OpenShift

| | Option | Notes |
|---|---|---|
| ★ Good/Better | **Nexus Pro docker hosted** | One registry for everything; supports referrers |
| Best | **Red Hat Quay** for OCP content (Nexus for everything else) | Red Hat-native, Clair scanning, strong mirroring; check whether your OCP subscriptions include Quay entitlements |
| Bootstrap | `mirror-registry` (small Quay, included with OCP) | Day-0 only, to install a cluster before Nexus exists |

## Malware scanning

| | Option | Notes |
|---|---|---|
| Good | ClamAV + Microsoft Defender (Windows scan runner, or Defender for Linux) | Two engines, low cost |
| ★ Better | Good + **YARA** with curated rules (CISA advisories, internal) | Catches targeted things signature AV misses |
| Best | **OPSWAT MetaDefender Core** (multi-engine, 10+ AVs, offline update packages) + **MetaDefender Kiosk** at high-side media receipt | Widely used in CustomerOrg media workflows; also hash reputation and file-type verification; strong story for the DTA |

## Findings management

| | Option | Notes |
|---|---|---|
| Good | GitLab Ultimate vulnerability report | Already owned; needs format conversion for Grype/Tenable; thinner risk-acceptance workflow |
| ★ Better | **DefectDojo (OSS)** + GitLab gate | Multi-scanner dedupe, risk acceptance with expiry, SLA, API |
| Best | DefectDojo Pro, or **Anchore Enterprise** as a consolidated SBOM + policy + vuln platform | Anchore is Grype/Syft's commercial parent, has an air-gapped feed service and a strong CustomerOrg footprint. It would replace parts of DT + DefectDojo + the policy engine. Worth a demo. |

## SBOM continuous monitoring

| | Option |
|---|---|
| ★ Good/Better | **Dependency-Track** (OSS) with Trivy analyzer |
| Best | Anchore Enterprise (see above) |

## Key management

See [09](09-signing-and-key-management.md): Phase 1 Vault/OpenBAuthorizingBody Transit ★ → Phase 2 internal PKI → Phase 3 HSM.

## Transfer

| | Option |
|---|---|
| ★ Good (now) | FIPS 140 Apricorn media, signed manifest, root digest on form |
| Better | + OPSWAT Kiosk at receipt |
| Best | CDS (when available). Same bundle format, different transport. |

## Network automation

See [13](13-network-automation.md).

## Summary of recommended purchases / stand-ups

| Item | Type | Priority |
|------|------|----------|
| Nexus Repository Pro (2 instances low; hub + spokes high) | Purchase | Now |
| Satellite (high-side hub; spokes TBD) | Purchase | Now |
| Vault or OpenBAuthorizingBody | OSS / Enterprise | Now |
| DefectDojo, Dependency-Track | OSS | Now |
| Integration lab hardware (air-gap simulator) | Purchase | Now; drives the rehearsal |
| OPSWAT MetaDefender | Purchase | Next |
| HSMs + PKI | Purchase | Medium term (roadmap) |
| Anchore Enterprise | Evaluate | Optional |
| Nexus Firewall | Evaluate | Optional |
