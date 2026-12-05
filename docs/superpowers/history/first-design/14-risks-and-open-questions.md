> **Moved.** The current page is [Risks and open questions](../../../07-roadmap/04-risks-and-open-questions.md).

# 14 — Risks and Open Questions

> **Status (December 2026):** Changed while building, with the hub and Satellite questions closed. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#14-risks-and-open-questions).

## 14.1 Risks

| # | Risk | Severity | Notes / mitigation |
|---|------|----------|--------------------|
| R1 | **vSphere 7 reached End of General Support on Oct 2, 2025.** Broadcom no longer ships general patches. | High | Confirm whether you have an extended support agreement. Otherwise there's nothing new to bring in, and every new ESXi/vCenter CVE stays open. Plan vSphere 8 / VCF, or accelerate moving workloads to OpenShift (OpenShift Virtualization). Document in the POA&M meanwhile. |
| R2 | **Windows 10 reached end of support on Oct 14, 2025.** | High | Patches require ESU licensing (paid, yearly, up to 3 years) and ESU key activation on each device. Plan the Windows 11 migration. |
| R3 | **MDT is retired.** | Medium | If bare-metal Windows builds use MDT, migrate to WDS + autounattend + DISM-serviced images, MECM OSD, or a commercial tool. |
| R4 | **Windows Server 2016 extended support ends Jan 2027** (if you have it) | Medium | Check your "couple of Windows Server versions." |
| R5 | **DTA file-type rules vs OCI layouts / nested archives** | Medium | Resolve before building tooling ([06](06-transfer-to-high-side.md#63-media-build-and-chain-of-custody)) |
| R6 | **cosign 3.x bundle format and Nexus referrers**: compatibility untested | Medium | Spike: sign → discover → staging move → `oras copy -r` → OCI layout → re-import → verify, end to end on your Nexus version |
| R7 | **First hydration size**: full RHEL 8/9/10 + OCP + images is large | Medium | Measure in a spike. Curate OCP operators. Use incremental exports afterward. |
| R8 | **High-side licensing**: Satellite + Nexus Pro at the hub and possibly 12 spokes | Medium | Decide hub-and-spoke (Q1) and the spoke-tier tooling (Q4) first |
| R9 | **Manual vendor downloads** (Cisco, Juniper, PAN, Broadcom) are a human-error point | Low–Med | Vendor hash captured into the MR by the downloader, checked by the MR approver; automate per vendor where APIs exist |
| R10 | **Scanner disagreement and noise** in Red Hat/OCP images can overwhelm SecurityOfficers at first | Medium | Dedupe in DefectDojo, honor Red Hat VEX (already in the DBs), start with the policy in report-only mode for one cycle to calibrate |
| R11 | **Staffing / separation of duties**: the design assumes distinct admins, security, SecurityOfficer, and CM roles | Medium | Confirm headcount supports two-person rules |
| R12 | **CNSA 2.0** signature algorithm transition | Low (now) | Track; PKI phase makes the algorithm swap a cert change |
| R13 | **Scanner DB staleness on the high side** (up to 7 days) | Low | Accepted reality; record DB build time in every scan |

## 14.2 Open questions (need your answer)

| # | Question | Why it matters |
|---|----------|----------------|
| Q1 | Is a **high-side hub enclave** possible (one place where AuthorizingBody-2 receives, re-vets, and approves, then cuts media for the 12 environments)? | Biggest cost driver on the high side ([07](07-high-side-operations.md)) |
| Q2 | Can the 12 environments receive media from the hub (high→high), or must each come from the low side? | Same |
| Q3 | Is Satellite on the trusted-connected side **connected to the Red Hat CDN** or itself disconnected? | Affects where Satellite sync happens (Z1) |
| Q4 | High-side spokes: full Satellite each, or a lighter repo + separate PXE? | Licensing vs provisioning features |
| Q5 | Do your Windows bare-metal builds use MDT today? | R3 |
| Q6 | Does the vSphere 7 estate have extended support? Is a vSphere 8 / VCF move planned? | R1 |
| Q7 | Which Windows Server versions? | R4 |
| Q8 | Does the DTA allow OCI layout directories, or require single archives? | R5 |
| Q9 | Will the SecurityOfficers accept HTML/PDF reports rendered from signed evidence as the review package? Do they need eMASS/POA&M exports? | A8 |
| Q10 | Python/Ansible collection dependencies: how many, and from where (Galaxy, Automation Hub, PyPI)? | Nexus PyPI, Firewall decision, possibly Automation Hub |
| Q11 | Palo Alto content updates (apps/threats, AV): weekly with the feed run, or monthly? | Cadence |
| Q12 | Is there budget/space for an integration lab sized for one representative environment + network pod? | The air-gap rehearsal depends on it |
| Q13 | Records retention: does 1 year satisfy AU-11 for evidence of artifacts still deployed? | [10](10-continuous-monitoring.md#105-retention) |
| Q14 | Who's the key custodian on each side? | [09](09-signing-and-key-management.md) |

## 14.3 Suggested spikes before detailed design

1. **Evidence round-trip spike** (R6): one image + one wrapped file + attestations; Nexus quarantine → trusted → OCI layout → second Nexus → verify.
2. **Satellite ISS spike** (R7): export a RHEL 9 CV version, measure size, import to a disconnected Satellite, then measure an incremental export.
3. **oc-mirror spike** (R7): curated ImageSetConfiguration → archive → Nexus; measure size.
4. **Policy calibration** (R10): run Grype + Trivy on 20 representative images and 3 reference builds; apply the policy in report-only mode; count how much SecurityOfficer review it generates.
5. **DTA walkthrough** (R5): bring a sample bundle to the DTA/security office.
