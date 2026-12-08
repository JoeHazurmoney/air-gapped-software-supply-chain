---
type: Plan
description: "Phase 3 (Automate) features for the cross-enclave proof of concept: policy gates, change-only bundles, drift reporting, recall lists, rollback, internal builds, DMZ host hygiene, intake path hardening, SLSA Build L3, and two post-quantum stories from P2-F9. Stories are written at Gate 2. Gate 3 checks all of Phase 3, SLSA Build L3 and a PQC-only drill on a rebuilt lab."
tags: [architecture-software-supply-chain, feature, phase-3]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-12-07
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T06:46:00-07:00}
---
# Phase 3: Automate

[[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `phase-3`.

- **Goal:** take people out of the routine path and add the remaining guarantees from the design. **Gate 3:** all of Phase 3 works on a rebuilt lab, and every artifact the program builds reaches SLSA Build L3 (Joe, 2026-12-06). A "PQC only" drill still imports (Joe, 2026-12-07). See [[#Gate 3 (Joe, 2026-12-06)]].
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
| **P3-F9 SLSA Build L3** | Every bundle, job image and internal image reaches SLSA Build L3, and each import station checks it. Gate 3 tests it (Joe, 2026-12-06). | A spike first: can GitLab CE keep the key and the provenance step's login away from build steps, or does it need a separate signing runner or a licensed edition; sign provenance from a step outside the build code ([#234](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/234), a Phase 2 issue); a fresh, isolated runner per build ([#235](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/235), a Phase 2 issue); the same for the job images and P3-F6's images; trusted builder IDs with a top level each on every import station; a play that runs the Gate 3 attacks and records each result |

**Two Phase 2 stories land here too** (Joe, 2026-12-07). They belong to [[architecture-software-supply-chain/plan/features/Phase 2 Trust|P2-F9 Ready for post-quantum signing]]. S4 shows how ready delivered content is for post-quantum cryptography (PQC) in the review view, with a CycloneDX CBOM. S5 gives signed recall lists (P3-F4) and SLSA Build L3 provenance (P3-F9) both signatures, ECDSA P-384 and ML-DSA-87.

## Gate 3 (Joe, 2026-12-06)

Gate 3 ends Phase 3. Joe: "it needs to be SLSA build level 3", and Gate 3 tests "the rest of phase 3 too". It has three parts, run in order. After each refused import, the target's store is unchanged.

**1. A full rebuild.** Joe: "gate 2 and 3 should do an end to end rebuild and test of everything up to that point."

- PC-F1-S1 to S3 run again, so the snapshot and the rebuild guide match the lab.
- The whole lab is rebuilt on fresh VMs from `docs/05-rebuild/`. Where a step fails, the guide is fixed and the fix logged.
- One real vendor release goes from its catalog merge request to a patched pilot, like PC-F1-S5.
- Every unit test suite passes. The Gate 1 walk and the Gate 2 test pass again. Every Phase 1 and Phase 2 feature passes its acceptance check.

**2. The Phase 3 checks.** Each Phase 3 story, written at Gate 2, must feed one of these.

| Feature | What Gate 3 checks on the rebuilt lab |
|---|---|
| The phase goal | One release goes from a catalog merge to a patched pilot. A person acts only where policy asks for a decision. |
| P3-F1 | Policy as code decides each vetting result. A planted item that breaks a rule, such as a banned licence, is blocked with no person involved. |
| P3-F2 | A monthly bundle holds only what changed since the target's last imported lockfile, and imports cleanly. A first load still gets a full bundle. |
| P3-F3 | The drift report compares approved, delivered and installed for each host, and flags a difference planted on a pilot. |
| P3-F4 | A recall list in a bundle blocks a withdrawn file on the target. An unsigned or wrongly signed list is refused. |
| P3-F5 | A target rolls back to its previous bundle with no new crossing. "Do we run X anywhere?" is answered from the SBOM index in minutes. |
| P3-F6 | An internal image, such as `bootc/server`, goes through vetting, promotion and a bundle, like vendor content. |
| P3-F7 | acquire01 passes its drift check, and its one-command rebuild works. |
| P3-F8 | A denied DMZ connection raises an alert. The intake refuses a push that breaks its size or rate limit. |
| P3-F9 | The SLSA Build L3 test below. |
| P2-F9-S4 and S5 | The review view shows the PQC readiness of delivered content. **A "PQC only" drill** sets the verify policy to "PQC only", and an import still works. A recall list and L3 provenance with no ML-DSA-87 signature are refused under that policy (Joe, 2026-12-07). |

**3. The SLSA Build L3 test.** It covers each bundle, job image and internal image. Each attack is tried in the lab and must fail.

1. A build step asks the signing service to sign. It is refused and logged.
2. A build step writes its own provenance, or changes a field such as the lock commit. The import station refuses the bundle.
3. A build fetches a file the merged lock doesn't name. The build fails, or the import station refuses the bundle.
4. Two bundle builds run at once, and one tries to change the other's files or a shared cache. It can't, and the second bundle matches a clean rebuild.
5. A build leaves a file in its workspace. The next build starts without it.
6. A bundle with valid provenance from the Gate 2 builder goes to a target that expects L3. The import station refuses it.

Then one bundle, one job image and one internal image each ship L3 provenance and import cleanly. The Gate 1 walk checks every signature. The sources are `docs/07-roadmap/01-phases-and-gates.md`, `docs/07-roadmap/03-phase-2-and-3.md` and `docs/02-design/13-slsa-build-levels.md`.
