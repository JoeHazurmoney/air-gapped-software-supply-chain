---
type: Plan
description: "Feature P1-F6: resolve target A's manifest, build a full hash-listed bundle (RPM repo, images, raw, oc-mirror archive from the approved registry), and write it to media #2."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-26
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T06:46:00-07:00}
---
# P1-F6 Bundle build

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F6`.

- **Goal:** for target A, turn its manifest into an exact list of approved files and package them into one bundle with a hash list. Target A gets only what it lists.
- **Design reference:** `cross-enclave-architecture.md`, data plane stage 6, and principles 4 and 5.
- **Depends on:**
  - P1-F5 (approved content);
  - P1-F1-S4 (the manifest);
  - P1-F0-S5 (media #2).
- **Phase 2 adds:** lockfile tags and the bundle signature. **Phase 3 adds:** change-only bundles and recall lists.

## Stories

### P1-F6-S1 Resolve the manifest
- **Status:** **closed, folded into P1-F1-S8** (Joe, 2026-11-26). P1-F1-S8 was done on 2026-11-29 ([PR #152](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/152)), so this story is closed with no work of its own (2026-11-30). The lock file is now resolved after each promotion and reviewed by MR, so a target owner approves exactly what they'll get. P1-F6 reads the merged lock file. The criteria below are kept as the record of what the resolve must do; P1-F1-S8 builds it. **Issue:** none.
- **Story:** As the target A system owner, I want my manifest resolved to an exact list of files and hashes, so that what "my baseline" means on a given day is written down.
- **Acceptance criteria:**
  1. A job resolves `manifests/target-a.yaml` against the approved store:
     - pinned entries resolve to that version;
     - channel entries resolve to the matching approved files.
  2. The output `lockfiles/target-a.resolved.yaml` (product ID, file, SHA-256, size) is committed to GitLab by MR.
  3. An entry with no approved content fails the job.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Notes:** this is the proto-lockfile. P2-F4 makes it the tagged baseline.

### P1-F6-S2 Build a full bundle
- **Status:** done (merged 2026-11-30 in [PR #160](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/160)). **Issue:** [#154](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/154).
- **Story:** As the transfer operator, I want one self-describing bundle per target, so that one hash-list check covers the whole transfer.
- **Acceptance criteria:**
  1. The bundle is named `target-a-<yyyy.mm>-<n>`.
  2. It contains:
     - `repos/<repo>/` built with `createrepo_c`, plus `modifyrepo_c` of the vendor `updateinfo`, filtered to the files present (and `modules.yaml` where relevant);
     - `images/` (OCI archives);
     - `raw/`;
     - `ocp/` (the S4 archive);
     - `resolved.yaml`, the merged lock file (P1-F1-S8);
     - `vetting/` (one record per file);
     - `BUNDLE-MANIFEST` (the SHA-256 of every file).
  3. Only the files in the merged lock file are included, and the build fails if the lock and the approved store disagree. A test asserts that a catalog entry absent from the manifest isn't in the bundle.
  4. `dnf` can read the bundle's repo metadata, checked by `dnf --repofrompath` in a container.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Pattern ([[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]):** model `BUNDLE-MANIFEST` on wd2l's release manifest: `packaging/release/manifest.py` and `release-manifest.schema.json` at `3afda90`. It is schema-validated, and rendered as Markdown and HTML for a reader.

### P1-F6-S3 Write the bundle to media #2
- **Status:** done (merged 2026-11-30 in [PR #167](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/167)). **Issue:** [#162](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/162).
- **Story:** As the transfer operator, I want the bundle written to target A's media and verified there, so that what leaves the vetting enclave is exactly what was built.
- **Acceptance criteria:**
  1. The bundle is copied to media #2, and `sha256sum -c BUNDLE-MANIFEST` passes on the media.
  2. The bundle record (name, manifest hash, size) is committed to `bundles`.
  3. The operator moves the media with `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F6-S4 Per-target OpenShift archive from the approved registry
- **Status:** done (merged 2026-11-30 in [PR #160](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/160)). **Issue:** [#155](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/155).
- **Story:** As the OpenShift platform owner, I want each target's OpenShift subset re-mirrored from the approved registry, not from Red Hat, so that targets get only their operators and nothing bypasses vetting.
- **Acceptance criteria:**
  1. An `ImageSetConfiguration` is generated from target A's manifest (its operators only).
  2. Mirror-to-disk runs **with the approved registry as the source** (oc-mirror v2 enclave workflow) and needs no internet; the vetting enclave has none.
  3. The archive contains only target A's operators and images.
  4. This settles the docx's risk "oc-mirror from the approved registry". If it can't be done, the docx's fallback (a per-target archive built in the DMZ and vetted) is recorded and used.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
