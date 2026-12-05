---
type: Plan
description: "Feature P1-F5: move passing content from quarantine to the no-overwrite approved store, including OpenShift content into the approved registry."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-29
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T07:25:08-07:00}
---
# P1-F5 Promote

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F5`.

- **Goal:** content that passed vetting exists in exactly one state, approved, and a hash once approved always names the same bytes.
- **Design reference:** `cross-enclave-architecture.md`, data plane stage 5.
- **Depends on:** P1-F4.
- **Phase 2 adds:** the HSM-held promotion key signs the vetting record.

## Stories

### P1-F5-S1 Move to the approved store
- **Status:** done (2026-11-29, PR [#145](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/145)). Proven live on 2026-11-29. Follow-ups [#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143) and [#144](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/144). **Issue:** [#142](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/142).
- **Story:** As the vetting team, I want passing files moved, not copied, into an approved store that refuses overwrites, so that approved content can't be swapped afterwards.
- **Acceptance criteria:**
  1. For each `passed` file, the pipeline does three things in order:
     1. uploads it to `approved-*`, at a path that includes its SHA-256;
     2. reads it back and compares the hash;
     3. **then** deletes it from quarantine.

     This is a "move" built from Nexus CE primitives. Nexus Pro's staging move is not available in CE, and the divergence is recorded.
  2. Re-uploading to an existing approved path is refused (HTTP 400, "redeploy disabled").
  3. Afterwards, the file exists only in approved.
  4. Content can be looked up by SHA-256 (path convention or search).
  5. **Promotion is apart from analysis (P.14):** it is its own job, under its own identity (the promotion role). Analysis jobs can't write to `approved-*`, and a test proves it. From Phase 2, this job is the only one that can ask the HSM to sign (P2-F1).
  6. **Promotion follows the policy decision (P1-F4-S7; Joe, 2026-11-26).** It replaces "a person approves every promotion".
     - **`auto` items** promote as soon as vetting finishes, with no person.
     - **`approval` items** wait in a manual job, in a protected environment that only approvers can run. It runs only when some item needs approval, as wd2l's `security-review` job does.
     - **After approval, the same pipeline carries on:** it promotes those items, then starts P1-F1-S8's manifest MR. Rejecting stops them, and they stay in quarantine.
     - The vetting record's `approval` block (P1-F4-S4) names the approver, or `policy` for an `auto` item.
       - Joe (2026-11-28): the S4 record schema changes to allow a `policy` approval for `auto` items, rather than recording the bot's login.
  7. **When a change's items are all promoted, P1-F1-S8 runs** and proposes the target manifest changes.
  8. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  9. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
  10. **Store and index the vetting record (added by P1-F4-S4; Joe approved it as AC10, 2026-11-28).** The vetting job writes one JSON record per stored file on the `vetting` branch of `bundles`. Promotion carries it forward:
      1. For each file it promotes, read the file's record from `records/sha256/<xx>/<hex>/<drop>/` on the `vetting` branch, at the commit it shows the approver. `<xx>` is the first two digits of the hash. Check the record against the catalog's schema, `catalog/schema/vetting-record.schema.json`. Promote only a `passed` record whose `subject.sha256` is the file's hash.
      2. Add the record's `approval` block from the promotion job's own GitLab variables, then check the record against the schema again. The vetting job never writes `approval`.
      3. Store the record beside the file in the approved store. For a raw file or an RPM, that is `<file's approved path>.vetting.json` in `approved-raw`. An image or an OpenShift archive has no folder of its own, so its record goes in `approved-raw` at `vetting/sha256/<hex>.json`. This story makes the final call on the path.
      4. Index the approved copy in `bundles`: the hash, the approved path and the record's path.

### P1-F5-S2 OpenShift content into the approved registry
- **Status:** done (2026-11-29, PR [#148](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/148), fix [#149](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/149)). The OpenShift set is live in approved-docker. **Issue:** [#147](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/147).
- **Story:** As the OpenShift platform owner, I want the vetted oc-mirror archive loaded into the approved registry, so that each target's subset can later be re-mirrored from there.
- **Acceptance criteria:**
  1. `oc-mirror --v2 --from file://… docker://vet-store01/approved-docker` (disk-to-mirror) succeeds with no internet.
  2. Every image digest now in the approved registry matches the acquisition record and the vetting record.
  3. The archive itself is removed from quarantine.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
