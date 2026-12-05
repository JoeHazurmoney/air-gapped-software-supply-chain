---
type: Plan
description: "Feature P1-F8: Gate 1. Target A's pilots consume the bundle natively (dnf, podman, bootc upgrade, oc-mirror) and one file is traced back to its source."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-12-04
generated: {by: claude-code/claude-opus-5-5, at: 2026-12-04T06:30:00-07:00}
---
# P1-F8 Pilots patched (Gate 1)

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F8`.

- **Goal:** Gate 1, "pilot patched from a bundle", proven for a dnf host **and** a bootc host, with container and OpenShift content served too.
- **Design reference:** `cross-enclave-architecture.md`, principle 7, "Platform-specific handling", "Traceability chain", and the risks "RHEL as static repos" and "oc-mirror from the approved registry".
- **Depends on:** P1-F7, P1-F0-S2 and P1-F0-S3.

## Stories

### P1-F8-S1 dnf pilot patched from the bundle
- **Status:** done (PR [#177](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/177) merged 2026-11-30). **Issue:** [#168](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/168).
- **Story:** As the target A system owner, I want my package-mode host to patch with plain dnf from the local store, so that hosts keep their vendor-supported patch path and only how content arrives changes.
- **Acceptance criteria:**
  1. tgta-pilot01's repo files point only at tgta-import01, with `gpgcheck=1` and the vendor keys installed.
  2. `dnf updateinfo list` shows the carried AlmaLinux advisory for the package installed at the old version (P1-F0-S3).
  3. `dnf upgrade --advisory <ID>` installs the new version, and `rpm -K` on it passes.
  4. One AppStream module, if it is in the subset, lists with `dnf module list`. This proves the docx risk item "errata and module data survive".
  5. A GitLab EE or gitlab-runner RPM installs from the GitLab repo in the bundle.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F8-S2 Container image consumed from the target registry
- **Status:** done (PR [#178](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/178) merged 2026-11-30). **Issue:** [#174](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/174).
- **Story:** As a target A service owner, I want to pull approved images by digest from the local registry, so that containers run only vetted images.
- **Acceptance criteria:**
  1. On a pilot, `podman pull tgta-import01/…/gitlab-runner@sha256:…` succeeds, and the digest matches the resolved list.
  2. `podman run` of it prints its version.
  3. Pulling an image that isn't in target A's manifest fails (not found).
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F8-S3 bootc pilot upgraded from the target registry
- **Status:** done (2026-11-30, PR [#179](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/179)). **Issue:** [#175](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/175).
- **Story:** As the target A system owner, I want my image-mode host to update with `bootc upgrade` from the local registry, so that image-mode hosts patch through the same chain.
- **Acceptance criteria:**
  1. **Spike, recorded as a decision:** which image the bundle carries.
     - Option A: the vendor `almalinux-bootc` base at two digests, with the pilot installed from the older one.
     - Option B: our derived `bootc/server`, which is an internal build and really belongs to P3-F6.

     Users, SSH keys and the CA come from Kickstart, or from `/etc`, which persists across upgrades.
  2. `bootc switch` (once) and then `bootc upgrade` from the target registry move the pilot to the newer digest. After a reboot, `bootc status` shows it.
  3. `bootc rollback` returns to the previous digest, which proves rollback without a new crossing.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F8-S5 OpenShift content served from the target registry
- **Status:** done (2026-11-30, PR #182). **Issue:** [#176](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/176).
- **Story:** As the OpenShift platform owner, I want target A's operator content in the target registry with ready-to-apply cluster settings, so that a cluster here could install its operators with no internet.
- **Acceptance criteria:**
  1. `oc-mirror --v2` disk-to-mirror loads target A's archive into the target registry.
  2. The generated `IDMS`, `ITMS` and `CatalogSource` reference **only** the target registry.
  3. The operator's bundle and related images resolve by digest from the target registry (`skopeo inspect`).
  4. There is no cluster in the lab; a CRC or SNO cluster is a stretch item.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F8-S4 Gate 1 walk-through
- **Status:** done (2026-11-30): [PR #185](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/185). **Issue:** [#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183). Walk 3 printed `TRACE OK 16/16` live. **Gate 1 declared by Joe on 2026-12-04.**
- **Story:** As an auditor, I want to walk one installed file back to its vendor, so that the traceability chain is shown to work and isn't only claimed.
- **Acceptance criteria:**
  1. For the patched RPM on tgta-pilot01, the chain is: hash on the host → import record (journal) → bundle and `resolved.yaml` → manifest MR → vetting record → acquisition record (vendor URL, time, GPG check). Each link is shown with a command.
  2. The walk is written up as a runbook in the repo.
  3. `cross-enclave-architecture.md` is updated "as built" for Phase 1.
  4. The docx risks "RHEL as static repos" and "oc-mirror from the approved registry" are marked proven or not.
  5. Gate 1 is declared in the plan's change log, and the Phase 2 stories are written.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
