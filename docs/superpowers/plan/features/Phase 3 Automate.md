---
type: Plan
description: "Phase 3 (Automate) features for the cross-enclave proof of concept: policy gates, change-only bundles, drift reporting, recall lists, rollback, internal builds, DMZ host hygiene, intake path hardening. Stories are written at Gate 2."
tags: [architecture-software-supply-chain, feature, phase-3]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-26
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T06:46:00-07:00}
---
# Phase 3: Automate

[[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `phase-3`.

- **Goal:** take people out of the routine path and add the remaining guarantees from the design.
- **Design reference:** `cross-enclave-architecture.md`, "Configuration management and version control", "Recall without CRLs" and the roadmap.
- **When the stories get written:** at Gate 2.
- **Every story written for these features gets a screenshots acceptance criterion** (Joe, 2026-11-22): one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
- **Every story written for these features also gets a design-and-plan criterion** (Joe, 2026-11-26): its design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table, and copied again at merge.

| Feature | Goal | Candidate stories |
|---|---|---|
| **P3-F1 Automated policy gates** | Vetting results are judged by policy as code, not by a person reading reports | conftest/OPA rules (signature, malware, severity, license); results recorded in the vetting record. wd2l's `vuln_gate.py` rules and 90-day exceptions moved into Phase 1 as P1-F4-S7 (P.18, 2026-11-26), with every Critical needing approval. This feature turns them into policy as code and adds licence and other rules ([[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]) |
| **P3-F2 Change-only bundles** | Monthly bundles carry only what changed since the target's last imported lockfile | Diff against the last imported lockfile; a full bundle for first load or rebuild; size comparison |
| **P3-F3 Three-way drift report** | Approved, delivered and installed are compared per system | Approved from Git; delivered from import records; installed from host facts (`rpm -qa`, `bootc status`, `podman images`); drift report |
| **P3-F4 Signed recall lists** | A withdrawn file is blocked on every target without CRLs | Recall list signed by the bundle key, carried in each bundle; the import station removes or blocks the files |
| **P3-F5 Rollback and SBOM search** | A target rolls back without a new crossing, and "do we run X anywhere?" is answered in minutes | Keep the current and previous bundle locally; SBOM index per system; "what changed" between approved versions by SBOM diff (pattern: wd2l `sbom_diff.py`, [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]) |
| **P3-F6 Internal builds join** | The program's own images (for example `bootc/server`) enter the approved store with the same checks and signatures | Build in the vetting enclave; same vetting, promotion and bundles |
| **P3-F7 DMZ host hygiene** | The long-lived acquire01 stays known-good. It is not rebuilt per run (plan P.10); the runner already is fresh every run (P1-F2-S1). | `bootc upgrade` on a schedule; drift check of the host against its image (`bootc status`, no local changes outside `/etc` and `/var`); a one-command rebuild from code, tested |
| **P3-F8 Intake path hardening** | The one DMZ-to-vetting flow is watched and as narrow as it can be. This replaces "data diode", which was dropped on 2026-11-21 (plan P.9). | Alerts on any denied DMZ connection; intake credential rotation; mutual TLS or per-run credentials for the push; rate and size limits at the intake; a flow-log review in the drift report |
