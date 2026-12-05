---
type: Plan
description: "Feature P1-F7: target A's local Nexus store, written only by the import station, and an all-or-nothing, hash-checked bundle import."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-22
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T06:46:00-07:00}
---
# P1-F7 Target import and serve

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F7`.

- **Goal:** target A checks each bundle before loading it, and serves content locally so that hosts consume it natively.
- **Design reference:** `cross-enclave-architecture.md`, data plane stage 8, "Local store per enclave", and principle 7.
- **Depends on:** P1-F0-S2 (tgta-import01) and P1-F6 (a bundle on media #2).
- **Phase 2 adds:** signature checks, a sequence check, fail-closed tests and SIEM forwarding.

## Stories

### P1-F7-S1 Target local store
- **Status:** done. Proven live 2026-11-27; [PR #114](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/114) merged 2026-11-28. Nexus CE 3.98.3 and Caddy run on tgta-import01, with `docker-hosted` and `raw-hosted`. Only `import` can write, and pilots read with no login. `target_store_checks.yml` passed 40 of 40. About 2,262 MB of memory stays free with Nexus idle (floor 800 MB). **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F7-S1 Target A's local store (2026-11-27)]]. **Issue:** [#107](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/107).
- **Story:** As the target A system owner, I want a local store that only the import station can write to, so that nothing inside the target can add content outside the pipeline.
- **Acceptance criteria:**
  1. Nexus CE runs on tgta-import01 at a pinned digest, using an image delivered in a bundle once the chain exists. The bootstrap is recorded, as in P1-F1-S3. **Decided 2026-11-21 (Joe):** the bootstrap is an entry in `bootstrap_images` (`lab/inventory/group_vars/all.yml`), the same list as GitLab's.
  2. Repositories:
     - `docker-hosted` for the registry;
     - `raw-hosted` for static RPM repo trees and raw files. Not yum-hosted: the docx says Nexus rebuilds yum metadata.
  3. Only the `import` role can write. Pilots read anonymously or with a read role.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F7-S2 Import station
- **Status:** done (PR [#173](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/173), merged 2026-11-30). **Issue:** [#159](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/159).
- **Story:** As the target A system owner, I want every bundle verified in full before anything loads, so that a bad transfer changes nothing.
- **Acceptance criteria:**
  1. `import-bundle` (a script or Ansible run on tgta-import01) runs `sha256sum -c BUNDLE-MANIFEST` against the media, and checks that every file in `resolved.yaml` is present.
  2. **All or nothing:** on any failure, nothing is loaded and the store is unchanged.
  3. On success it loads:
     - repos into raw-hosted, at `/repos/<bundle>/<repo>/` plus a stable alias path;
     - images into the registry, by digest;
     - raw files;
     - the OpenShift archive, which waits for P1-F8-S5.
  4. An import record is written to the journal with a fixed tag (the SIEM stand-in): bundle name, manifest hash, result and counts.
  5. **Negative test:** a bundle with one file altered is refused, and the store is unchanged.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Pattern ([[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]):** model `import-bundle` on wd2l's offline verifier, `packaging/release/verify_release.py` at `3afda90` (checksums, manifest, git bundle, image tar). Phase 2 adds its signature check (P2-F6).
