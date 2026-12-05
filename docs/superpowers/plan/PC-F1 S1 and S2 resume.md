---
type: Reference
description: Where PC-F1-S1 (GitLab snapshot) and PC-F1-S2 (lab as built) paused on 2026-12-01, and the exact steps to resume both.
tags: [architecture-software-supply-chain, pc-f1, resume]
projects: [architecture-software-supply-chain]
status: done
updated: 2026-12-04
stale_after: 2026-12-31
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-30T18:35:00-07:00}
---
# PC-F1-S1 and S2: where they paused, and how to resume

> **Done.** Both stories resumed and merged on 2026-12-04: S1 as PR #207 and S2 as PR #208. This note is kept as the record of the pause.

Joe paused both stories on 2026-12-01 at 01:30 UTC. This note lets a new session pick them up cold. The story ledgers are still the record. Trust them and `git log` over this note if they ever disagree.

Feature: [[architecture-software-supply-chain/plan/features/PC-F1 PoC close-out|PC-F1 PoC close-out]]. Board: [[architecture-software-supply-chain/plan/Kanban|Kanban]]. Handoff: [[architecture-software-supply-chain/architecture-software-supply-chain-handoff]].

```mermaid
flowchart LR
  subgraph S1["S1 #186 GitLab snapshot"]
    A1["Tasks 1-6<br/>built, reviewed"] --> A2["Task 7 LIVE<br/>R0 passed; runs 1, 2 to do"] --> A3["Task 8<br/>record"] --> A4["Final review,<br/>PR, merge"]
  end
  subgraph S2["S2 #187 Lab as built"]
    B1["Tasks 1-9<br/>built, reviewed"] --> B2["Task 10 LIVE<br/>capture A, proof, capture B"] --> B3["Task 11<br/>merge main"] --> B4["Tasks 12-13<br/>scan, commit, record"] --> B5["Final review,<br/>PR, merge"]
  end
  A2 -- "S1 live runs first,<br/>never together" --> B2
  A4 -- "S1 merged first" --> B3
```

## Before you start
1. **Is the lab up?** The VMs don't auto-start. See [[architecture-software-supply-chain/Lab shutdown and startup]]. Both stories need the lab running.
2. **Read both ledgers** (the `progress.md` files below). Their last lines are the pause point.
3. **Controller helpers.** The old session's scratchpad may be gone. Copies are in each worktree at `.superpowers/sdd/pc-f1-controller/`:
   - `hw.sh`: source it in Git Bash for the `SSH` array. Never ssh without it. A login without the key blocks Windows for about 10 minutes.
   - `live-rules.md`: the rules every live agent follows. Put its path in any live dispatch.
   - `implementer-rules.md`: the implementer template plus project rules. It says `<session scratchpad>` where the new session's scratchpad goes.
   - `mkreview.py WT PLAN W N BASE HEAD DIFF OUT` and `mkrereview.py WT W N FIXBASE HEAD DIFF FINDINGS OUT`: build task-review and re-review prompts.
   - `pc-f1-shared-brief.md`: the shared S1/S2 design brief and interfaces.
4. **SDD scripts** are in the superpowers plugin, `skills/subagent-driven-development/scripts/`: `task-brief PLAN N` and `review-package PLAN BASE HEAD`.
5. **Windows.** Nothing live 01:40 to 02:35 UTC. vet-git01 and vet-store01 quiet windows are :17 to :30 and :47 to :58; reads are fine in them, check runs are not. Idle-check tgta-import01 before reading it. Never trigger a pipeline, schedule, merge or approve-promotion.

## PC-F1-S1 (#186): GitLab snapshot
- **Worktree:** `C:\Users\joe\Documents\claude-code\asc-186-pc-f1-s1-gitlab-snapshot`, branch `186-pc-f1-s1-gitlab-snapshot`. Head `7e81939`. Not pushed.
- **Ledger:** `.superpowers/sdd/2026-11-30-pc-f1-s1-gitlab-snapshot/progress.md`. Spec and plan: `docs/superpowers/specs/` and `docs/superpowers/plans/2026-11-30-pc-f1-s1-gitlab-snapshot.md`.
- **Lab copy:** `~/pc-f1-s1-lab` on the PXE VM. It already holds `7e81939`'s `lab/`.

### Done
- Tasks 1 to 6: the probe, the test runner, the secret scan (`lab/tools/secret_scan/`), the helper `lab/playbooks/files/gitlab_snapshot.py`, and the read-only playbook `lab/playbooks/gitlab_snapshot.yml`. Each passed task review.
- **Run 1, 23:00 UTC 2026-11-30, failed in 20 seconds.** An assert's `fail_msg` rendered empty when every read passed. ansible-core 2.22 turns that into None and rejects it. Fixed in `7e81939` and re-reviewed.
- **Smoke run R0, 23:31 to 23:37 UTC, passed.** `CHECK OK: 765 files, 15549444 bytes`, 17 MB. The people list matched the 14 approved git addresses, all `ok`. No `glpat-` in the log. Folder: `~/pc-f1-s1-lab/.gitlab-snap/20261130T233103`. It was not scanned.
- The live agent was cut off by a session restart after R0. Runs 1 and 2 never happened.

### Resume
1. **Owed test, before anything else.** Add a test to `lab/playbooks/files/tests/test_gitlab_snap_play.py`. Every assert's `fail_msg` and `success_msg` must have literal text outside Jinja. The existing `test_every_assert_has_a_fail_msg` only checks the raw YAML. Commit `test(lab): ... (#186)`, then refresh the lab copy.
2. **Task 7 live runs** (brief: `W/task-7-brief.md`; report so far: `W/task-7-report.md`). Pick one UTC date, between nightlies, before 01:40.
   - Run 1 at :00, run 2 at the next :31 (or :00 and :31 of the same hour). Each takes about 6 minutes.
   - Start each detached with `nohup` on the PXE VM, and poll with waits of 9 minutes or less.
   - Scan each with `bash lab/tools/secret_scan/scan.sh .gitlab-snap/<stamp>/out`. Expected `SCAN CLEAN`.
   - Compare run 1 and run 2, and explain each `DIFF` as new lab activity.
   - Copy run 2's people list into the ledger. **Stop and ask Joe about any address not on the 14.**
   - Transfer with tar, scp and sha256 to `snapshots/<date>/gitlab/`. Then the Windows checks: `SHA256SUMS`, `git bundle verify`, under 40 MB, longest path 200 or less.
   - Once both real runs pass, delete R0 (`20261130T233103`) and the failed run 1 folder (`20261130T230002`) in `~/pc-f1-s1-lab/.gitlab-snap/`. Joe approved this on 2026-12-01, for those two folders only.
3. **Task 7 Step 8 (controller):** `git config core.longpaths true`, `git add snapshots/<date>/gitlab`, check no `w/crlf` and that the file counts match, then commit.
4. **Task 8:** the record. Update `lab/README.md` step 30, as-built page 05, `cross-enclave-architecture.md`, the implementation notes, 1 to 3 screenshots, and run `python docs/superpowers/sync_to_vault.py`.
5. **Final review** on opus, over the whole branch. Weigh the deferred minors in the ledger. Then the PR (`Closes #186`), merge, sync again, and move the Kanban card.

## PC-F1-S2 (#187): the rest of the lab, as built
- **Worktree:** `C:\Users\joe\Documents\claude-code\asc-187-pc-f1-s2-lab-as-built`, branch `187-pc-f1-s2-lab-as-built`. Head `e0ec8fd`. Not pushed.
- **Ledger:** `.superpowers/sdd/2026-11-30-pc-f1-s2-lab-as-built/progress.md`. Plan: `docs/superpowers/plans/2026-11-30-pc-f1-s2-lab-as-built.md`. Vars for the proof: `W/proof-vars.json`.
- **Lab copy:** `~/pc-f1-s2-lab`. Refresh it before Task 10.

### Done
Tasks 1 to 9 are built, and each passed review:
- the probes, the test runner, the redactor, the normalizer and the version compare;
- the capture playbook `lab/playbooks/as_built.yml` and the Hyper-V export `lab/hyperv/Export-LabAsBuilt.ps1`;
- the proof runner `lab/tools/as_built/run_proof.py`, and the run docs. The Hyper-V export ran once for real, unelevated: 8 VMs, 4 switches, no user or PC name.

### Resume
1. **Wait for S1's live runs to finish.** S2's proof must never overlap them.
2. **Task 10, live** (plan's Task 10). Start between 02:35 and 20:30 UTC and allow four hours.
   - Capture A, quick secret grep, required-files check, Hyper-V export.
   - Dry-run the proof, then run it detached with `nohup setsid`. It waits for the windows and does the idle checks itself.
   - Then capture B, and `diff -r -x measured -x .raw` A against B.
   - `lab_health` (steps 1 and 20) will fail on one known check: vet-store01's Nexus request limit, #188. Joe kept #188 in Phase 2 on 2026-12-01, so record it as a known limit. Any other failure is real.
   - Watch for the Ansible behaviors only a live run proves: `failed_when` in loops, `no_log` loop registers, uri header names, `to_json` of Nexus answers.
3. **Task 11:** after S1 merges, merge main into this branch. Keep both README steps 30 and 31.
4. **Task 12:** redact and scan the capture with S1's `scan.sh`, then commit. The proof's `proof/*.txt` files go through the scan too.
5. **Task 13:** the record, as for S1. Then the final review on opus, the PR (`Closes #187`), merge, sync, and the Kanban card.
6. **Small fix for the final review:** add `.as-built/` to `.gitignore`, as S1 did for `.gitlab-snap/`.

## Decided (Joe, 2026-12-01)
- **#188** stays in Phase 2. `lab_health` is not changed to accept the Nexus warning.
- **Old run folders:** delete R0 and the failed run 1 folder once both real runs pass. No need to ask again.
- **Resume:** Joe will start the lab and ask Claude to pick up from this note. It's on their to-do list.

## Open for Joe
- **Any new commit address** found in S1's runs.
- **Gate 1:** the draft is the 2026-11-30 entry in [[architecture-software-supply-chain/plan/phased-plan|the phased plan]]'s change log. Declare it after PC-F1-S1 to S4 are done.

## After S1 and S2
PC-F1-S3 (the rebuild guide, from S1 and S2), then PC-F1-S4 (show-and-tell; the worked example is the gitlab-runner 19.6.1 bump). Then Joe declares Gate 1.
