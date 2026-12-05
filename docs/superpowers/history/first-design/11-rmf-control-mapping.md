> **Moved.** The current page is [An example control mapping](../../../02-design/10-control-mapping-example.md).

# 11 — RMF Control Mapping

> **Status (December 2026):** Not planned, with a short framework alignment table in place of the full mapping. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#11-security-control-mapping).

NIST SP 800-53 Rev 5 control IDs. **Confirm against your CNSSI 1253 baseline and overlays** for each boundary. This table shows where the architecture provides implementation and evidence; it isn't a completed control assessment.

| Control | Title (short) | How the architecture addresses it | Evidence produced |
|---------|---------------|-----------------------------------|-------------------|
| **AC-3** | Access enforcement | Zone RBAC in Nexus/Satellite/GitLab; quarantine not consumable | RBAC configs, access reviews |
| **AC-4** | Information flow enforcement | Egress allowlist (Z1 only); one-way media; quarantine → trusted only via pipeline | Proxy config, transfer logs |
| **AC-5** | Separation of duties | Admins request, second admin approves, security owns policy and mandatory jobs, SecurityOfficer approves, CM builds media | MR approvals, GitLab policy config |
| **AC-6** | Least privilege | Scoped service accounts; promotion credentials only in the promotion job | Vault policies, job configs |
| **AU-2/3/6/12** | Event logging, content, review, generation | GitLab audit events, Nexus audit, Vault audit (every signing op) | Log exports |
| **AU-9** | Protection of audit info | Evidence signed; evidence repos protected from cleanup | Signatures, repo policies |
| **AU-10** | Non-repudiation | Signed approvals bound to SecurityOfficer identity + digest | Approval attestations |
| **AU-11** | Audit record retention | Retention table in [10](10-continuous-monitoring.md#105-retention) | Cleanup policies |
| **CA-7** | Continuous monitoring | Dependency-Track, scheduled re-scans, recall | DT/DefectDojo reports |
| **CM-2** | Baseline configuration | CS releases pin baselines by digest; Satellite CV versions | Release manifests |
| **CM-3** | Configuration change control | Intake MRs, release MRs, approvals | MR history |
| **CM-5** | Access restrictions for change | Only the pipeline writes to trusted | Nexus/Satellite permissions |
| **CM-6** | Configuration settings | STIG Ansible roles; SCC/OpenSCAP results on reference builds | SCC/OpenSCAP results |
| **CM-7(5)** | Authorized software — allow-by-exception | Only trusted, signed content deployable; OCP ClusterImagePolicy | Admission policy, trusted inventory |
| **CM-8** | System component inventory | SBOMs per artifact and release; env → release mapping | SBOMs, `release.yaml` |
| **CM-14** | Signed components | Vendor signature verification + internal signatures enforced at deploy | Verification attestations |
| **IA-5** | Authenticator management | Signing key lifecycle ([09](09-signing-and-key-management.md)) | Key ceremony records |
| **MP-2/3/4/5/6/7** | Media access, marking, storage, transport, sanitization, use | Apricorn FIPS media, CM/Security/DTA custody, read-only mode, one-way | Custody logs, transfer forms |
| **PM-30** | Supply chain risk management strategy | This doc set + policy files | |
| **RA-3(1)** | Supply chain risk assessment | Per-item policy decision; per-release report | Policy decisions, release reports |
| **RA-5** | Vulnerability monitoring and scanning | Grype + Trivy + Tenable + vendor advisories, pre- and post-deploy | Scan attestations |
| **RA-5(2)** | Update vulnerabilities to be scanned | Weekly scanner DB feed runs | Feed run records; DB versions in every scan |
| **SA-10** | Developer configuration management | Own builds from trusted source; signed tags | Provenance |
| **SA-11** | Developer testing and evaluation | Own builds scanned; reference builds; rehearsal | Scan + rehearsal results |
| **SC-12/13** | Crypto key management; crypto protection | Vault/HSM, CNSA algorithms | Key configs |
| **SC-28** | Protection of information at rest | FIPS 140 encrypted media | Media inventory |
| **SI-2** | Flaw remediation | Monthly/quarterly patch flow; SLA tracking in DefectDojo | DefectDojo SLA reports |
| **SI-3** | Malicious code protection | Two+ AV engines at ingest and receipt | Malware attestations |
| **SI-7** | Software, firmware, information integrity | Hash + signature checks at every hop; transfer manifest | Integrity attestations |
| **SI-7(6)** | Cryptographic protection | Signed manifests and attestations | Signatures |
| **SI-7(15)** | Code authentication | Vendor + internal signature verification before install | Verification attestations |
| **SR-3** | Supply chain controls and processes | The pipeline as a whole | |
| **SR-4** | Provenance | Intake record, vendor evidence, SLSA provenance, custody chain | Attestations |
| **SR-5** | Acquisition strategies, tools, methods | Allowlisted sources; Iron Bank preference | Allowlist |
| **SR-6** | Supplier assessments and reviews | Vendor advisory tracking; vendor evidence | Advisory assessments |
| **SR-10** | Inspection of systems or components | Vetting stages 1–7 | All scan attestations |
| **SR-11** | Component authenticity | Vendor signature + hash verification | Verification attestations |
| **SR-12** | Component disposal | Rejected-item deletion; media one-way handling | Deletion logs |

**Reciprocity note:** AuthorizingBody-2 can cite AuthorizingBody-1's evidence (it's verifiable and signed) under reciprocity for supporting controls, while satisfying RA-5, SI-3, and SI-7 with its own high-side evidence.
