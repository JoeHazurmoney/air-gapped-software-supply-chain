---
type: Plan
description: "Feature P1-F1: software catalog with validation and sizing, GitLab CE in the vetting enclave, target A's system manifest, the catalog travelling inward, a spike to reuse the wiredata-to-log supply-chain work, and a bot that proposes each target's manifest change."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-28
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T07:25:08-07:00}
---
# P1-F1 Control plane: catalog and manifests

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F1`.

- **Goal:** Git holds the decisions about what moves (the catalog and the system manifests); files never live in Git.
  - The catalog lives on the DMZ side (GitHub) and travels inward.
  - The vetting enclave keeps its own reviewed copy, plus the manifests, in GitLab.
- **Design reference:** `cross-enclave-architecture.md`, "Control plane" and principles 1, 5 and 8.
- **Depends on:** P1-F0-S1 (vet-git01), for S3-S5.

## Stories

### P1-F1-S0 Sizing spike
- **Status:** done (2026-11-21): PR [#5](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/5), merged. **Issue:** [#4](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/4).
- **Result:** the active set is 6.62 GiB per drop (4.40 measured, 2.22 estimated), about 26.5 GiB on disk at four copies. See `catalog/SIZING.md` and [[architecture-software-supply-chain/implementation-notes#P1-F1-S0 Sizing spike (2026-11-21)]].
- **Story:** As the lab owner, I want every catalog entry's size measured before anything is pulled, so that the representative set fits my disk and the big items are visible but switched off.
- **Acceptance criteria:**
  1. Sizes are measured without downloading content:
     - `skopeo inspect` layer sizes for images;
     - `dnf repoquery --qf '%{size}'` for RPMs;
     - HTTP `HEAD` for raw files;
     - `oc-mirror --dry-run` (v2) for OpenShift. **Changed:** this needs the Red Hat pull secret, so it moved to P1-F2-S6; OCP is reported as estimates here.
     - **Added:** the Galaxy API for Ansible collections, because Galaxy refuses `HEAD`; and an estimate for the ClamAV database, because its CDN refuses generic clients.
  2. A sizing table is committed (`catalog/SIZING.md`), with each entry's size and the total of the active set.
  3. The active set is under the drop budget (25 GB by default).
  4. The OCP release payload, `kubevirt-hyperconverged` and anything else over 3 GB are present but switched off, with their measured sizes beside them. **Changed:** in `candidates.yaml` they're `enabled: false` rather than commented out, so they can still be measured. The catalog (S2) carries them commented out.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Nothing on screen; the check output is the record.)*

### P1-F1-S1 Catalog schema and CI validation
- **Status:** done (2026-11-21): PR [#7](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/7), merged, CI green. AC4 is decided: PR-only by convention. **Issue:** [#6](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/6).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S1 Catalog schema and CI validation (2026-11-21)]]
- **Story:** As the supply chain owner, I want catalog entries checked automatically on every change, so that a bad entry, such as a floating URL or a missing vendor key, can't reach the acquire job.
- **Acceptance criteria:**
  1. There is a JSON Schema for catalog entries. Every entry has: product ID, ecosystem (`rpm`, `oci`, `raw`, `ocp`), source, verification (GPG fingerprint, cosign key or identity, or published SHA-256), license (SPDX or "Commercial"), support end, and owner.
  2. A GitHub Actions workflow on GitHub-hosted runners validates the catalog on each PR and fails it if:
     - the schema doesn't match;
     - a product ID is duplicated;
     - a source URL is floating (`latest`, an unversioned path, a tag without a digest);
     - a verification pin is missing.
     This applies the lesson from I1.1.
  3. Support-end dates in the past produce a warning (the vSphere-style flag).
  4. Catalog changes need a PR to main, and main is protected. **Decided 2026-11-21 (Joe):** PR-only by convention while the repo is private, with CI green before merge. Branch protection and rulesets return 403 on a private repo on the free plan. **Main gets protected when the repo goes public** (require the catalog check and a PR).
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F1-S2 Initial representative catalog
- **Status:** done (2026-11-21): PR [#9](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/9), merged, CI green. **Issue:** [#8](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/8).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S2 Initial representative catalog (2026-11-21)]]
- **Changed:** the bootc pair is 10.3 (`almalinux-bootc-10.3`), because 10.2 support ended 2026-11-16. `ocp-operators` is comment-only until the Red Hat pull secret is available. GitLab EE is el10.
- **Story:** As the supply chain owner, I want a small catalog that exercises every ecosystem the proof of concept carries, so that each path through the pipeline is proven on real vendor content.
- **Acceptance criteria:**
  1. Entries:
     - AlmaLinux 10 **BaseOS**, **AppStream** and **CRB** subsets (a few packages each, chosen to need each other);
     - an **EPEL 10** subset;
     - **one package with an AlmaLinux advisory, at both its old and new version**;
     - **GitLab EE** RPM and **gitlab-runner** RPM (packages.gitlab.com, el9 or el10, whichever is published, GPG key pinned);
     - **GitLab EE** image and **gitlab-runner** image (by digest);
     - the `almalinux-bootc` base image at two digests (for the bootc pilot);
     - two **raw** files with vendor checksums or signatures;
     - the **ClamAV** signature database;
     - `ocp-operators` (a filtered index, one small operator, pinned channel and version);
     - `ocp-release` (commented out).
  2. CI (S1) is green.
  3. Each RPM subset is written as an explicit package list (a pinned "channel resolution"). This divergence from the docx's channel resolution and full reposync is recorded.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F1-S3 GitLab CE in the vetting enclave
- **Status:** done (2026-11-21): PR [#13](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/13), merged (main `594e0e8`). **Issue:** [#12](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/12).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S3 GitLab CE in the vetting enclave (2026-11-21)]]
- **Changed:** the bootstrap exception covers four images, not one: GitLab CE, gitlab-runner, the runner's helper image and an AlmaLinux 10.3 minimal job image. An offline runner needs all of them (F1S3.1).
- **Story:** As the vetting team, I want a GitLab instance inside the vetting enclave, so that the reviewed catalog, the system manifests and the pipelines that vet and bundle live where nothing from the internet can change them.
- **Acceptance criteria:**
  1. GitLab CE runs as a podman Quadlet on vet-git01 at a pinned digest. The image is the GitLab image acquired through the chain once the chain exists; until then it is the bootstrap image, which is recorded.
  2. HTTPS uses a certificate from the lab CA.
  3. Group `supply-chain` with projects `catalog` (the reviewed copy), `manifests` and `bundles`. Main is protected, changes merge only by MR, and only maintainers merge.
  4. A GitLab runner (podman executor) on vet-git01 is registered to the group.
  5. Configuration is in Ansible in this repo. Backup and restore of the GitLab data is a documented command.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*
- **Notes:** the GitLab EE features for required approvers aren't available in CE. That gap is recorded against the docx's "merge requests with required approvers".
- **Decided 2026-11-21 (Joe): bootstrap by one-time copy.** The first GitLab image reaches vet-git01 before the pipeline exists, so it's copied once from the lab registry (10.77.0.10:5000), pinned by digest, and recorded as the bootstrap exception, an accepted chicken-and-egg case. **CE vs EE (Joe, 2026-11-21):** the lab runs CE (no EE licence at home); the catalog keeps EE, which real deployments use, and the chain acquires and vets EE. The lab's CE image therefore stays a recorded bootstrap item outside the catalog, pinned to the same 19.6.x version. The CE gap (no required approvers) is documented as a known gap; neither is a concern for the proof of concept.

### P1-F1-S4 Target A system manifest
- **Status:** done (2026-11-22): PR [#15](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/15), merged (main `3d1b50c`). **Issue:** [#14](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/14).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S4 Target A system manifest (2026-11-21)]]
- **Decided (Joe, 2026-11-21):**
  - The manifest's home is GitLab `manifests`, seeded once from `lab/seed/`.
  - The reviewed catalog is seeded once by MR (a preview of S5).
  - A built `catalog-tools` image runs the validators.
  - pinned = a version the catalog entry carries; channel = whatever it carries.
- **After S4 merges (Joe):** work instructions for changing the catalog (a new version or a new product), and one real pull done with them (a manual acquire until P1-F2 exists). Then the S6 spike.
- **Story:** As the target A system owner, I want my system's intent recorded as a manifest of catalog entries, so that target A receives only what it lists.
- **Acceptance criteria:**
  1. `manifests/target-a.yaml` uses the docx's shape: some entries **pinned** (for example gitlab-runner) and some **channel** (for example the AlmaLinux subsets, the operator).
  2. Not every catalog entry is listed: at least one is left out, to prove principle 5.
  3. A GitLab CI job validates the manifest against the reviewed catalog. An unknown product ID fails.
  4. **Accepted 2026-11-21 (Joe):** catalog entries gain an optional `requires: [<id>, …]` field. The catalog validator fails if a required id isn't in the catalog. Manifest validation fails if a manifest lists an entry but not the entries it requires; for example, `gitlab-ee-rpm` requires `almalinux-10-baseos` and `almalinux-10-appstream` (S2 decision S2.1).
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F1-S5 The catalog travels inward
- **Status:** done (2026-11-26): [PR #60](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/60) merged (`3103f18`). Live proof: three real imports merged (vet catalog !23, !25, !26), a resend was `no-change`, an older catalog was refused `REFUSED_NOT_DESCENDANT`, `intake_reach_checks.yml` passed, and the bot was refused a push and a merge to `main` (tested live, [issue comment](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56#issuecomment-7201453296)). Live fix: the import CI arm trusts the lab CA (vet catalog !24). The `nightly` read-check runs after 02:00 UTC 2026-11-27. Screenshots: [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]], P1-F1-S5. **Issue:** [#56](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56).
- **Story:** As the vetting team, I want catalog changes to arrive with each drop and be reviewed before they count, so that a tampered upstream catalog can't get unapproved software promoted.
- **Acceptance criteria:**
  1. Each drop carries a `git bundle` of the **DMZ GitLab's** catalog (P.12) at the commit the acquire job used.
  2. In the vetting enclave, a job turns it into an MR against the GitLab `catalog` project. A person reviews and merges it.
  3. Content whose product ID isn't in the **merged** vetting copy is rejected at vetting (this check is P1-F4-S3).
  4. No data flows from the vetting enclave back to GitHub.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F1-S6 Spike: reuse the wiredata-to-log supply-chain work
- **Status:** done (2026-11-22): Joe approved all the plan changes, they were applied, and issue #18 is closed. **Issue:** [#18](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/18).
- **Result:** [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse]]
- **Story:** As the supply chain owner, I want the secure supply chain already built in `architecture-wiredata-to-log` (wd2l) assessed and mapped onto this plan, so that its vetting, SBOM and reviewer-friendly HTML reports are reused here instead of rebuilt, and that work isn't lost.
- **Background:** wd2l is where this project started, as a side quest: a signed, SLSA Build L3 release of one application. Its pieces:
  - **Decisions:** ADRs 0004 (container base image), 0006 (release artifacts and signing), 0007 (SLSA Build L3), 0008 (release manifest), 0009 (SBOM content), 0010 (SBOM generator) and 0011 (vulnerability scanners).
  - **Docs:** `docs/supply-chain-security.md` and `docs/supply-chain-controls.md`, which include the NIST SP 800-53 Rev 5 mapping.
  - **Code:** `packaging/container/` (`sbom_enrich.py`, `sbom_diff.py`, `base_record.py`, `rpm_header.py`) and `packaging/release/` (`sbom_report.py` for the HTML report, `package_sbom.py`, `manifest.py`, `notes.py`), with tests.
  - **Workflows:** `image.yml`, `publish.yml`, `release.yml`.
  - **Notes:** the Obsidian notes under `architecture - wiredata-to-log/`.
- **Acceptance criteria:**
  1. **Inventory.** Each wd2l supply-chain component is listed with what it does, its inputs and outputs, the tools and network access it needs, and its tests.
  2. **Mapping.** Each component is mapped to this plan's phase, feature and story, and classed as one of: reuse as is, adapt, pattern only, or not applicable. Examples:
     - vetting (P1-F4);
     - bundle manifest (P1-F6);
     - reviewer evidence;
     - signing and provenance (Phase 2 or 3).
  3. **Phasing holds.** Anything that needs keys (cosign signing, attestations, SLSA provenance) lands in Phase 2 or 3. The spike decides, and records why, whether SBOM generation, the vulnerability scan and the **HTML SBOM report** move into Phase 1 vetting. They need no keys; P1-F4 currently defers SBOMs to Phase 2.
  4. **Proof on vendor content.** The SBOM generation and the HTML report run in the lab, offline in the vetting enclave, on at least one catalog entry this project carries (for example `gitlab-runner-image`). That shows they work on third-party content, not only on wd2l's own builds. Tools and databases the enclave needs (syft, a vulnerability DB feed) are named, as catalog entries or bootstrap items.
  5. **Plan changes, approved first.** The new and changed stories and AC are proposed to Joe, applied to `plan/features/` once approved, and recorded in the implementation notes with the source in wd2l (path and commit) for each reused piece.
  6. **Timebox:** one session. The spike moves no code into this repo except the AC4 proof, if that is the cheapest way to run it.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Nothing on screen; the check output is the record.)*

### P1-F1-S7 Work instructions for catalog changes
- **Status:** done (2026-11-26). AC5 ran live: gitlab-runner 19.6.0 to 19.6.1, and target A went red, then green. **PR:** [#93](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/93), open, "Closes #16"; Joe merges. **Issue:** [#16](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/16). The instructions and the closure check merged earlier in PR [#17](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/17).
  - **Evidence (2026-11-26):** DMZ catalog MR [!23](https://10.77.0.121/supply-chain/catalog/-/merge_requests/23), pipeline 210, merged. Acquire pipeline #212 (run 162) sealed the rpm, oci, catalog and feed drops. Intake #357 loaded them, and its `catalog-import` opened vet catalog MR [!26](https://10.77.0.130/supply-chain/catalog/-/merge_requests/26) (P1-F1-S5 working live), merged 17:14 UTC. Manifests pipeline #369, run by hand, failed with `PINNED_NOT_IN_CATALOG` for both runner pins (target A red). Manifests MR [!12](https://10.77.0.130/supply-chain/manifests/-/merge_requests/12) moved the pins to 19.6.1, pipeline 371, merged 18:22 UTC. `main` pipeline #373 is green.
  - **Screenshots:** [[architecture-software-supply-chain/screenshots/Screenshots#2026-11-26: P1-F1-S7 The gitlab-runner 19.6.1 bump, step by step (the deck's worked example)|the step-by-step set]].
  - **Still open:** vetting #364 marked the 19.6.1 items not-checkable (`NO_EVIDENCE`), because #57's drop evidence is not live yet. The vetting screenshots get retaken after #57. The OpenShift index move stays with P1-F2-S7. Notes: [[architecture-software-supply-chain/implementation-notes#P1-F1-S7 AC5 The real gitlab-runner 19.6.1 bump (2026-11-26)]].
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S7 Work instructions for catalog changes (2026-11-21)]]
- **Changed 2026-11-22 (P.12):** once dmz-git01 exists (P1-F2-S0), `CHANGING.md` step 7 becomes an MR in the DMZ GitLab, and step 8's patch comes from there. AC5's real bump uses whichever is in place at the time.
- **Decided (Joe, 2026-11-21):** write the instructions now. The real pull is the gitlab-runner bump, when its next release ships: 19.6.0, the version the catalog has, is the newest, and every other pinned entry is current too.
- **Story:** As a catalog maintainer, I want written work instructions for changing the catalog (a new version of a product, or a new product), so that anyone can take a change from GitHub through a manual acquire to the reviewed catalog and the manifests in the vetting enclave, without missing a step or a dependency.
- **Acceptance criteria:**
  1. `catalog/CHANGING.md` gives two procedures, a new version and a new product. Each runs from the GitHub change, through a manual acquire on acquire01 (until P1-F2), to an MR in the GitLab `catalog` project (until P1-F1-S5) and the manifest update.
  2. Every step says where it runs, gives the exact commands, and says what "done" looks like.
  3. Dependencies are re-resolved on every change and the "needed by" lists updated, so nothing a package needs is missing on the high side.
  4. Pinned versus channel: what happens to a manifest that pins the old version, how to fix it, and when to carry both versions.
  5. **Proven by one real version bump:** gitlab-runner moves to its next release, acquired by hand on acquire01, and target A's manifest fails until its pins move. The PR for that bump closes #16.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Nothing on screen; the check output is the record.)*
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F1-S8 A bot proposes each target's manifest change
- **Status:** done (2026-11-29, PR [#152](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/152)). Target A's lock is on manifests `main`. Follow-up [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151): a real bump and an owner's relock. Added 2026-11-26 by Joe. **Issue:** [#146](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/146).
- **Story:** As a target system owner, I want an MR proposing my manifest's update opened for me once new content is approved, so that I review one change instead of tracking the catalog myself.
- **Depends on:** P1-F5-S1 (promotion starts this story), P1-F4-S7 (the decisions it reports). It absorbs P1-F6-S1's resolve step.
- **Doc to update (P1-F1-S9):** update `catalog/ADDING.md` steps 5 and 7. When a bot opens each target's manifest MR, "Use it on a system" and the end of step 6 change.
- **Why:** in the 19.6.1 bump (2026-11-26), after the import merged, someone had to run the manifests pipeline by hand, see target A go red, and move the pins by hand (`CHANGING.md` steps 9 and 10). Joe wants the flow to end in a ready-made MR that a person only reviews.
- **Acceptance criteria:**
  1. **After promotion finishes for a catalog change,** a job resolves every target manifest against the approved store. This is the work P1-F6-S1 described. A target whose result changed is "affected".
  2. **For each affected target, `manifest-bot` opens one MR on `manifests`:**
     - it updates the target's lock file, `lockfiles/<target>.resolved.yaml`: for each entry, the product ID, version, file or digest, SHA-256 and size. That covers channel entries, so every change a target will get is in the MR (Joe, 2026-11-26);
     - for a pinned entry with a newer approved version, it moves the pin to that version. *(Claude's call: always propose the newest. The owner can take that change out before merging, and the pipeline then checks the lock still matches.)*
  3. **The MR's description says, per entry:** old and new version, the vetting result, the promotion decision and who approved it if needed. It links the drops, the vetting records and the catalog import MR.
  4. **The bot proposes and never merges.** It is a Developer on `manifests`, and `main` is protected. There is one open bot MR per target: a later change updates it rather than opening a second one.
  5. **The MR's pipeline checks** the manifest against the catalog, and the lock against the approved store. It must pass before anyone can merge.
  6. **Content that still waits for approval isn't in the MR.** Once it's approved and promoted, the bot updates the MR or opens one. That is how the flow carries on after an approval (Joe, 2026-11-26).
  7. **Nothing reaches a target before a person merges.** The bundle build (P1-F6) reads only the merged lock file.
  8. **Live test:** the next real version bump runs with no hand steps between the DMZ catalog merge and the bot's MR, except approvals the policy asks for. `CHANGING.md` steps 8 to 10 become "review and merge the bot's MRs".
     - *Moved to Phase 2 (Joe, 2026-11-30).* This proof is tracked in [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151), aimed at Phase 2. It waits for a real upstream release. The hand-run 19.6.1 runner bump (P1-F1-S7, 2026-11-26) already proved the manual path, so Phase 1 does not wait for it.
  9. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  10. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Notes:** target A's `main` still turns red when a pinned version leaves the catalog, as it did in the bump. That stays a useful signal until the bot's MR is merged.

### P1-F1-S9 Add a new product, step by step (Snort community rules)
- **Status:** done; [PR #120](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/120) merged 2026-11-28, after a live proof the same day. Snort 3 community rules were added by following `catalog/ADDING.md` and vetted `passed` (`drop-20261128-193-raw`). W1 proved the waiver path in 80 s. Follow-ups: [#119](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/119). Design: `docs/superpowers/specs/2026-11-27-p1-f1-s9-add-a-product-design.md`. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F1-S9 Add a new product, step by step (2026-11-28)]]. **Issue:** [#100](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/100).
- **Story:** As someone who needs new software on the high side, I want one short, plain work instruction for adding a product, so that the secure supply chain is the easy way and nobody goes around it.
- **Why (Joe, 2026-11-27):** if the process is hard, people go around the secure supply chain. If it is easy, they'll use it once they see how easy it is. Snort community rules are the worked example; they often trip ClamAV false positives, so the pipelines must handle that.
- **Decided (Joe, 2026-11-27):** each Snort update is a two-line bump (SHA-256 and size), helped by a script, not an automatic feed. Known false positives are named exceptions in the catalog entry, each with a reason; any other detection still rejects.
- **Depends on:** P1-F4-S2 (done), P1-F4-S3 and S4 (they change the same vetting code).
- **Acceptance criteria:** in the design spec (AC1 to AC9): `catalog/ADDING.md` with Snort as the example and a "why this is safe" table; `pin_raw.py` for the bump; unversioned raw URLs only with a reason; `scan_exceptions` per entry, re-checked with `--allmatch`, recorded in the verdict and the vetting record; Snort added live by following the page exactly, with the human steps timed; screenshots; design and plan in Obsidian.
  - *AC6 proven 2026-11-28.* The `passed` verdict for Snort needed no exception, so the exception path was proven by W1: `vetting_checks.yml --tags waiver -e waiver_feed_drop=drop-20261128-193-feed` (06:01 UTC, 80 s, 38 ok, 0 failed). Its four cases: `reject` `MALWARE_FOUND`; `waive` `passed` with two `waived` lines and the reason; `allmatch` `MALWARE_FOUND` for `Eicar-Test-Signature`; `scope` `MALWARE_FOUND` for another product. The `--allmatch` re-scan and the per-entry scope both held.

### P1-F1-S10 Renovate proposes DMZ catalog updates
- **Status:** done; [PR #215](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/215) merged 2026-12-04. Design: `docs/superpowers/specs/2026-12-04-p1-f1-s10-renovate-design.md` on branch `203-p1-f1-s10-renovate`. **Issue:** [#203](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/203).
- **Story:** As a catalog owner, I want Renovate to open the catalog update MRs on the DMZ GitLab, so that a standard tool finds new releases instead of a person checking by hand.
- **Why (Joe, 2026-12-04):** our update flow felt like we reinvented Renovate. The 19.6.1 gitlab-runner bump was done by hand from `catalog/CHANGING.md`.
- **Decided (Joe, 2026-12-04):** option C of [[architecture-software-supply-chain/plan/Renovate vs manifest bot trade study|the trade study]]. Renovate runs on the DMZ side only; the manifest bot (S8) stays alone on vet-git01. Renovate gets a catalog entry, as Joe asked. The docs must say plainly what Renovate can and can't find, and its limits.
- **Shape:** a `supply-chain/renovate` project on dmz-git01, run daily on its own runner registration on acquire01 (the only DMZ host with an uplink). Renovate edits `candidates.yaml`; a `finish-bumps` job re-measures and writes the entries. A person sets `support_end`, adds new dependencies and merges.
- **Acceptance criteria:** in the design spec (AC1 to AC7), plus the usual story ACs: screenshots, the as-built page, `cross-enclave-architecture.md`, the implementation notes, and the spec and plan copied to Obsidian.
