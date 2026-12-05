---
type: Index
description: Every design spec and plan written while building the supply-chain proof of concept, copied from the repo's git history and Claude's plan-mode folder.
tags: [architecture-software-supply-chain, plan, implementation-plan]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-26
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-26T08:05:00-07:00}
---
# Implementation plans

Every story's design spec and implementation plan, in one place. The originals live in the repo's `docs/superpowers/`, and they can change or vanish when branches merge or worktrees are removed. Each copy's frontmatter says where it came from (`source`) and where it was found (`found`).

The phased plan and feature notes are the live plan: [[architecture-software-supply-chain/plan/phased-plan]].

**Every story adds its own here** (Joe, 2026-11-26). It's an acceptance criterion on each open story; see "How work is tracked" in the phased plan. Use the repo's script ([#89](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/89)), from the story's checkout:

```
python docs/superpowers/sync_to_vault.py [--dry-run] [files...]
```

- **When:** once the design and plan are committed, and again after the PR merges, so the vault keeps the final version. Fetch first: "on main" is judged against your copy of `origin/main`.
- **What it does:** copies each file to `design-specs/` or `story-plans/` with source frontmatter. It adds the story's row below, or fills in a missing link and refreshes the Found cell. With no files, it syncs every spec and plan in the checkout.
- **What it won't do:** copy a file with uncommitted changes, or rewrite a copy that's already current. It keeps any row label you edit by hand.

## Story designs and plans
Written with superpowers' brainstorming and writing-plans skills, one pair per story or issue. Pairs not yet on `main` were copied from their story branch. "Found" is where each was on 2026-11-26.

| Story | Design | Plan | Found |
|---|---|---|---|
| P1-F0-S6 Lab power-down and bring-up | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-22-p1-f0-s6-lab-power-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-22-p1-f0-s6-lab-power\|plan]] | on main |
| P1-F3-S1 Write-only intake | none | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-22-p1-f3-s1-intake\|plan]] | on main |
| #33 Nexus telemetry proxy | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-23-nexus-telemetry-proxy-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-23-nexus-telemetry-proxy\|plan]] | on main |
| P1-F2-S5 The drop, pushed to the intake | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-23-p1-f2-s5-drop-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-23-p1-f2-s5-drop\|plan]] | on main |
| P1-F3-S2 The intake job | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-23-p1-f3-s2-intake-drop-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-23-p1-f3-s2-intake-drop\|plan]] | on main |
| P1-F1-S7 AC5: the real bump with OpenShift (#16) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-16-s7-ocp-bump-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-16-s7-ocp-bump\|plan]] | on main |
| #46 RPM closures against a fixed baseline | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-46-rpm-closure-baseline-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-46-rpm-closure-baseline\|plan]] | on main |
| #50 Scope the acquire secrets | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-50-scope-secrets-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-50-scope-secrets\|plan]] | on main |
| P1-F1-S5 The catalog travels inward (#56) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-p1-f1-s5-catalog-inward-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-p1-f1-s5-catalog-inward\|plan]] | on main |
| P1-F2-S6 oc-mirror | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-p1-f2-s6-oc-mirror-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-p1-f2-s6-oc-mirror\|plan]] | on main |
| P1-F2-S8 Acquire only what changed | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-p1-f2-s8-changed-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-p1-f2-s8-changed\|plan]] | on main |
| P1-F4-S1 Part B: the vetting job re-checks (#55) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-p1-f4-s1-recheck-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-p1-f4-s1-recheck\|plan]] | on main |
| P1-F4-S1 Part A: drops carry the vendor evidence (#57) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-24-p1-f4-s1-recheck-design\|shared with Part B]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-24-57-drop-evidence\|plan]] | on main |
| PC-F1-S0 As-built docs, first half (#71) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-25-as-built-design-first-half-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-25-pc-f1-s0-as-built-docs\|plan]] | on main |
| P1-F0-S2 Target A hosts (#88) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-26-p1-f0-s2-target-a-hosts-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-26-p1-f0-s2-target-a-hosts\|plan]] | on main |
| P1-F2-S9 Whole-repo RPM snapshots (#82) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-26-p1-f2-s9-repo-snapshots-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-26-p1-f2-s9-repo-snapshots\|plan]] | on main |
| P1-F4-S2 Malware scan (#85) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-26-p1-f4-s2-malware-scan-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-26-p1-f4-s2-malware-scan\|plan]] | on main |
| P1-F4-S3 Catalog match (#86) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-26-p1-f4-s3-catalog-match-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-26-p1-f4-s3-catalog-match\|plan]] | on main |
| P1-F4-S4 Vetting record per file (#87) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-26-p1-f4-s4-vetting-record-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-26-p1-f4-s4-vetting-record\|plan]] | on main |
| P1-F1-S9: add a new product, step by step | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f1-s9-add-a-product-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f1-s9-add-a-product\|plan]] | on main |
| P1-F0-S3 Package-Mode Pilot Host | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f0-s3-package-mode-pilot-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f0-s3-package-mode-pilot\|plan]] | on main |
| P1-F0-S4 Enclave Separation | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f0-s4-enclave-separation-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f0-s4-enclave-separation\|plan]] | on main |
| P1-F0-S5 Transfer Media | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f0-s5-transfer-media-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f0-s5-transfer-media\|plan]] | on main |
| P1-F1-S8 Manifest Bot | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f1-s8-manifest-bot-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f1-s8-manifest-bot\|plan]] | on main |
| P1-F2-S7 End To End Acquire | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f2-s7-e2e-acquire-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f2-s7-e2e-acquire\|plan]] | on main |
| P1-F4-S5 SBOM, Scans and Reviewer Page | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f4-s5-sbom-scans-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f4-s5-sbom-scans\|plan]] | on main |
| P1-F4-S6 Vetting On Catalog Merge | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f4-s6-vetting-on-catalog-merge-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f4-s6-vetting-on-catalog-merge\|plan]] | on main |
| P1-F4-S7 Promotion Decision by Policy | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f4-s7-promotion-policy-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f4-s7-promotion-policy\|plan]] | on main |
| P1-F5-S1 Move to the Approved Store | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f5-s1-approved-store-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f5-s1-approved-store\|plan]] | on main |
| P1-F5-S2 OpenShift Content into the Approved Registry | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f5-s2-ocp-approved-registry-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f5-s2-ocp-approved-registry\|plan]] | on main |
| P1-F6-S2 Full Bundle | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f6-s2-full-bundle-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f6-s2-full-bundle\|plan]] | on main |
| P1-F6-S3 Write the Bundle to Media 2 | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f6-s3-write-to-media-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f6-s3-write-to-media\|plan]] | on main |
| P1-F6-S4 Per-Target OpenShift Archive | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f6-s4-ocp-archive-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f6-s4-ocp-archive\|plan]] | on main |
| P1-F7-S1 Target Local Store | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f7-s1-target-store-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f7-s1-target-store\|plan]] | on main |
| P1-F7-S2 Import Station | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f7-s2-import-station-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f7-s2-import-station\|plan]] | on main |
| P1-F8-S1 dnf Pilot Patched from the Bundle | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f8-s1-dnf-pilot-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f8-s1-dnf-pilot\|plan]] | on main |
| P1-F8-S2 Container Image from the Target Registry | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f8-s2-container-pull-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f8-s2-container-pull\|plan]] | on main |
| P1-F8-S3 bootc Pilot Upgraded from the Target Registry | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f8-s3-bootc-upgrade-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f8-s3-bootc-upgrade\|plan]] | on main |
| P1-F8-S4 Gate 1 Walk-through | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f8-s4-gate-1-walk-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f8-s4-gate-1-walk\|plan]] | on main |
| P1-F8-S5 OpenShift Content Served from the Target Registry | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-p1-f8-s5-openshift-serve-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-27-p1-f8-s5-openshift-serve\|plan]] | on main |
| Phase 1 design batch #103: overview | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-27-phase1-batch-overview\|design]] | none | on main |
| P1-F8-S2 plan: image pulled by digest from target A's registry | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-p1-f8-s2-podman-pilot-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-p1-f8-s2-podman-pilot\|plan]] | on main |
| P1-F8-S3 plan: bootc pilot upgraded from target A's registry (revision 2) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-p1-f8-s3-bootc-upgrade-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-p1-f8-s3-bootc-upgrade\|plan]] | on main |
| P1-F8-S5 plan: OpenShift content served from target A's registry (revision 2) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-p1-f8-s5-openshift-serve-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-p1-f8-s5-openshift-serve\|plan]] | on main |
| P1-F8-S4 plan: Gate 1 walk-through (revision 2) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-p1-f8-s4-gate-1-walk-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-p1-f8-s4-gate-1-walk\|plan]] | on main |
| PC-F1-S4 show-and-tell deck: narrative and slide outline | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-pc-f1-s4-show-and-tell-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-pc-f1-s4-show-and-tell\|plan]] | on main |
| PC-F1-S3 plan: Rebuild guide and design docs | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-12-04-pc-f1-s3-rebuild-guide-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-12-04-pc-f1-s3-rebuild-guide\|plan]] | on main |
| PC-F1-S1 plan: GitLab snapshot (both instances) | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-pc-f1-s1-gitlab-snapshot-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-pc-f1-s1-gitlab-snapshot\|plan]] | on main |
| PC-F1-S2 plan: The rest of the lab, as built | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-pc-f1-s2-lab-as-built-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-11-30-pc-f1-s2-lab-as-built\|plan]] | on main |
| P1-F1-S10 Renovate on the DMZ | [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-12-04-p1-f1-s10-renovate-design\|design]] | [[architecture-software-supply-chain/plan/implementation-plans/story-plans/2026-12-04-p1-f1-s10-renovate\|plan]] | on main |

## Session plans
Written in Claude Code's plan mode. They came from `~/.claude/plans/`, which holds plans for every project. Only these four belong to this one.

| Plan | Date |
|---|---|
| [[architecture-software-supply-chain/plan/implementation-plans/session-plans/2026-11-21 Phased plan, features and stories\|Phased plan, features and stories]] | 2026-11-21 |
| [[architecture-software-supply-chain/plan/implementation-plans/session-plans/2026-11-24 Kanban board for the stories\|Kanban board for the stories]] | 2026-11-24 |
| [[architecture-software-supply-chain/plan/implementation-plans/session-plans/2026-11-24 Design P1-F2-S8 acquire only what changed\|Design P1-F2-S8: acquire only what changed]] | 2026-11-24 |
| [[architecture-software-supply-chain/plan/implementation-plans/session-plans/2026-11-25 Address PR 76 review comments\|Address PR #76 review comments]] | 2026-11-25 |

## Not copied
- **Subagent run files** in each worktree's `.superpowers/sdd/`: briefs, reports and progress logs. Git ignores them. They record how a plan ran, not the plan itself.
