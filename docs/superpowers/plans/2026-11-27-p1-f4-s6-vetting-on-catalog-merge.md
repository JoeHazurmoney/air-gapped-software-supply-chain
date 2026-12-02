# P1-F4-S6 Vetting On Catalog Merge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A merge to vet-git01's catalog `main` starts a vetting pipeline by itself. Drops that S3 held for that import are vetted in that run, and the catalog pipeline shows the result.

**Architecture:**
- A `trigger-vetting` bridge job in `lab/seed/catalog/.gitlab-ci.yml`, after `validate-catalog`, on `main` pushes only, with `strategy: depend` and no forwarded variables.
- Vetting's workflow and `vet-drops` rules accept `$CI_PIPELINE_SOURCE == "pipeline"` on protected `main`.
- No Python code changes. The hourly schedule and `resource_group: vetting` stay.

**Tech Stack:** GitLab CE 19.6.1 CI on vet-git01 (multi-project trigger), Python 3.12 `unittest` and PyYAML in the `vet-tools` image, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f4-s6-vetting-on-catalog-merge-design.md`. Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Vetting build order (batch overview):** P1-F4-S6, then P1-F4-S5, P1-F4-S7, P1-F5-S1 and P1-F5-S2. They share the vetting CI, `vet_drop` and the `vet-tools` image. This story goes first. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools to `vet-tools`.
- **Builds after S3 (#86) and S4 (#87) merge.** Task 1 checks this, and stops if not.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python. Use the runner from Task 1.
- **Deploy order:** the vetting seed MR merges before the catalog seed MR. Never the other way round.
- **Time windows:** no merge to vetting or vet catalog `main`, and no vetting run, from :47 to :58, nor from 01:40 to 02:20 UTC. A catalog merge now starts vetting, so it counts.
- **The vet catalog's `catalog/` changes only by import.** A seed MR for `catalog` on vet-git01 must change only `.gitlab-ci.yml`.
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Claude may merge GitLab MRs with `-e gitlab_seed_merge=true` once Joe has OK'd the live task. Only Joe merges the GitHub PR.
- **`vetting_job.yml` always needs `-e vetting_schedule_active=true`.** This plan doesn't need to run it.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/<n>-vetting-on-merge-lab` (`lab/README.md` step 2).
- **Commits:** Conventional Commits ending in `(#TBD)` (the issue number once created), a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **The catalog CI test goes in `lab/seed/vetting/tests/test_ci.py`,** as a class that skips when `../../catalog/.gitlab-ci.yml` isn't beside the vetting seed. The seeded vetting project has no catalog folder, so it skips there and runs in the repo.
2. **The first live check of AC1 is the catalog seed MR's own merge.** It starts a vetting run with nothing held. It proves the trigger before a real import depends on it.
3. **Timing (AC5's "within minutes")** is measured from the MR's `merged_at` to the `vet-drops` job's `started_at`, both read from the API.

## Review Focus

1. **An import MR's `dmz/*` pipeline must never start vetting.** Task 2, `test_trigger_vetting_only_on_main_push`.
2. **The vetting rules must not open to merge requests or other branches.** Task 2, `test_vet_job_only_protected_main_schedule_web_or_pipeline`.
3. **Nothing forwarded.** Task 2, `test_trigger_vetting_forwards_nothing`.
4. **The seed MR for `catalog` carries only `.gitlab-ci.yml`.** Task 4, Step 3.

---

## File Structure

- `lab/seed/catalog/.gitlab-ci.yml`: the `trigger-vetting` job and a header line.
- `lab/seed/vetting/.gitlab-ci.yml`: the `pipeline` source in the workflow and `vet-drops` rules; the header comment.
- `lab/seed/vetting/tests/test_ci.py`: the rule tests and a `CatalogTriggerTest` class.
- `lab/seed/vetting/bin/clamscan.py`, `scan.py`, `vet_drops.py` and their tests: the memory wait (Task 3).
- Docs: `lab/seed/vetting/README.md`, `lab/README.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`, `catalog/CHANGING.md` (step 8, "after the import merges").

---

### Task 1: The gate, and the test runner

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f4-s6-vetting-on-catalog-merge/run-tests.sh` (git-excluded, not committed)

- [ ] **Step 1: Merge `main`:** `git fetch && git merge origin/main`.
- [ ] **Step 2: Dependencies merged.** `git log origin/main --oneline` shows the S3 (#86) and S4 (#87) merges. If either is missing, stop and report.
- [ ] **Step 3: Re-check the Interfaces** against the merged code. Each must hold, or stop and report:
  - `lab/seed/vetting/.gitlab-ci.yml`: workflow rule 2 and `vet-drops`'s single rule still use `schedule` and `web` sources; `resource_group: vetting`; tag `vet-job`.
  - `lab/seed/catalog/.gitlab-ci.yml`: one job, `validate-catalog`, and no `workflow:` block.
  - `lab/seed/vetting/bin/vet_drops.py`: `pending_import(ledger, imports, baseline)` exists; the `WAIT` line reads `WAIT %s catalog %s in review`; `catalog_commit` comes from the catalog clone's head.
  - S4's verdict path `vetting/<drop>.json` and record path `records/sha256/<xx>/<hex>/<drop>/` on bundles' `vetting` branch, each with `catalog_commit`.
  - `lab/inventory/host_vars/vet-git01.yml`: the `catalog` seed has sources `catalog` and `lab/seed/catalog`.
  - `lab/seed/vetting/bin/clamscan.py`: `ClamScan.__init__(tools, db_dir, tempdir, min_mb, room=…, limits=…, oom=…)` and the `room() < min_mb` check in `_run` (Task 3 builds on them).
- [ ] **Step 4: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-86-p1-f4-s3-catalog-match/.superpowers/sdd/2026-11-26-p1-f4-s3-catalog-match/run-tests.sh`. Change `WT` to this story's worktree, and `~/86-catalog-match-test` to `~/<n>-vetting-on-merge-test`. Re-read the `vet-tools`, `acquire-tools` and `intake-tools` tags from `lab/inventory/group_vars/all.yml`.
- [ ] **Step 5: Baseline.** `bash <runner> vetting`, then `bash <runner> acquire`. Expected: PASS. If not, stop and report.

### Task 2: The CI rules and their tests

**Files:**
- Modify: `lab/seed/catalog/.gitlab-ci.yml`, `lab/seed/vetting/.gitlab-ci.yml`
- Test: `lab/seed/vetting/tests/test_ci.py`

**Interfaces:**
- Produces, in the vet catalog CI, the job exactly as the spec's "The two CI changes" shows: `trigger-vetting` with `needs: [validate-catalog]`, one rule `'$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE == "push"'`, and `trigger: {project: supply-chain/vetting, branch: main, strategy: depend, forward: {yaml_variables: false, pipeline_variables: false}}`.
- Produces, in vetting's CI: the workflow's second rule and `vet-drops`'s rule each read `$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_COMMIT_REF_PROTECTED == "true" && ($CI_PIPELINE_SOURCE == "schedule" || $CI_PIPELINE_SOURCE == "web" || $CI_PIPELINE_SOURCE == "pipeline")`.
- Consumes: the `skip_unless_exists` pattern from `lab/seed/dmz-acquire/tests/test_ci.py` (copy the helper; don't import across seeds).

- [ ] **Step 1: Failing tests** in `test_ci.py`:
  - Rename `test_vet_job_only_protected_main_schedule_or_web` to `test_vet_job_only_protected_main_schedule_web_or_pipeline`. It asserts one rule; the condition holds the default branch, protected ref, and the three sources; and no `merge_request`.
  - `test_workflow_accepts_pipeline_on_protected_main_only`: the workflow has two rules. Rule 1 is `merge_request_event` only. Rule 2 has the default branch, protected ref and the three sources.
  - `CatalogTriggerTest.test_trigger_vetting_only_on_main_push`: `needs == ["validate-catalog"]`; exactly one rule; its condition, whitespace collapsed, equals the string in Interfaces.
  - `CatalogTriggerTest.test_trigger_vetting_targets_vetting_main_and_waits`: `trigger.project == "supply-chain/vetting"`, `branch == "main"`, `strategy == "depend"`.
  - `CatalogTriggerTest.test_trigger_vetting_forwards_nothing`: `forward == {"yaml_variables": False, "pipeline_variables": False}`, and the job has no `variables` key.
  - `CatalogTriggerTest.test_catalog_has_no_workflow_or_mr_pipelines`: the catalog CI has no `workflow` key, and `validate-catalog` is still there.
  - `CatalogGuardTest.test_catalog_tests_skip_when_absent`: as dmz-acquire's `SeededProjectGuardTest`. The class with a missing path gives one skip, no errors, no failures.
  - Keep `test_vet_job_has_resource_group`, `test_vet_job_tags_only_vet_job`, `test_vet_job_runs_unit_tests_first` and `test_stages_and_variables` unchanged. They hold AC3.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the new and renamed tests FAIL; the rest pass.
- [ ] **Step 3: Implement** both CI files as in Interfaces. In the catalog CI, add the job after `validate-catalog` with a short comment: why the rule, why `depend`, why nothing is forwarded, and that vetting must accept source `pipeline` first. In vetting's header, change "on its hourly schedule or by hand" to name the catalog merge too.
- [ ] **Step 4: Run** `bash <runner> vetting`, then `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Lint on GitLab, read-only.** On the PXE VM, POST each file to vet-git01's `/projects/:id/ci/lint` with `dry_run=false`, through `run-tools.sh`. Expected: `valid: true` for both. If GitLab rejects `forward` inside `trigger`, stop and report.
- [ ] **Step 6: Commit** `feat(vetting): start vetting when the vet catalog's main changes (#TBD)`.

### Task 3: The scan waits for memory before it gives up (Joe, 2026-11-27)

**Files:**
- Modify: `lab/seed/vetting/bin/clamscan.py` (`ClamScan.__init__`, `ClamScan._run`), `lab/seed/vetting/bin/scan.py` (pass the wait through), `lab/seed/vetting/bin/vet_drops.py` (read `VET_MEM_WAIT_S`), `lab/seed/vetting/.gitlab-ci.yml` (`VET_MEM_WAIT_S: "600"` beside `VET_SCAN_MIN_MB`)
- Test: `lab/seed/vetting/tests/test_clamscan.py`, `lab/seed/vetting/tests/test_run.py`

**Interfaces:**
- `ClamScan(tools, db_dir, tempdir, min_mb, room=memory_room_mb, limits=None, oom=oom_kills, wait_s=0, sleep=time.sleep, clock=time.monotonic, say=print)`. The default `wait_s=0` keeps today's behaviour for every existing caller and test.
- In `_run`: when `room() < min_mb`, print `WAIT memory need <min_mb> MB, <room> MB available` once per job. Then re-read `room()` every 30 seconds. The wait budget is shared by every `_run` of one `ClamScan`, so one job waits at most `wait_s` in total. If the room is still short when the budget runs out, raise `NoMemory` with today's text.
- `vet_drops.main`: `VET_MEM_WAIT_S` is optional, digits only, default `600`. A bad value is `ERROR BAD_CONFIG`, like `VET_SCAN_MIN_MB`.

- [ ] **Step 1: Failing tests** in `test_clamscan.py`, with a fake `room`, `sleep` and `clock`:
  - `test_short_memory_waits_then_scans`: room is 1,000 then 1,600 with `min_mb=1500`, `wait_s=600`. One sleep of 30 s, one `WAIT memory` line, and the scan runs.
  - `test_short_memory_gives_up_after_the_budget`: room stays 1,000. `NoMemory` is raised after sleeps that add up to no more than 600 s.
  - `test_wait_budget_is_shared_across_runs`: two `_run` calls in one job, each short at first. The total of all sleeps is at most `wait_s`, and `WAIT memory` is printed once.
  - `test_no_wait_by_default`: with `wait_s` left out, a short room raises `NoMemory` at once, with no sleep.
  - In `test_run.py`: `test_mem_wait_must_be_digits` (`VET_MEM_WAIT_S=ten` gives `ERROR BAD_CONFIG`), and `test_mem_wait_defaults_to_600`.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the new tests FAIL; the rest pass.
- [ ] **Step 3: Implement** as in Interfaces. Say why in a comment: a catalog merge can now start vetting during a bundle build.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): wait up to 10 minutes for memory before NO_MEMORY (#TBD)`.

### Task 4: LIVE, GATED. Deploy in order, prove it, take screenshots

**Gates:** Joe has OK'd the design and this task. Outside :47 to :58 and 01:40 to 02:20 UTC for every merge and play. Run from a fresh lab copy.

**Files:** none in the repo, except the commit in Step 6 if a catalog change is made (Call 3).

- [ ] **Step 1: Vetting seed MR.** `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}' -e gitlab_seed_update_title="vetting: start on a catalog merge (P1-F4-S6)"`. Its MR pipeline runs `unit-tests`. Expected: green. Merge (Joe, or `-e gitlab_seed_merge=true` with the OK).
- [ ] **Step 2: Check the schedule (AC3).** Read vetting's pipeline schedules. Expected: `vet-drops` active, cron `vetting_schedule_cron`. If S3's live work left it off, stop and ask.
- [ ] **Step 3: Catalog seed MR.** Same playbook with `["catalog"]` and title `catalog: trigger vetting on merge (P1-F4-S6)`. Then read the MR's changes from the API. Expected: exactly one path, `.gitlab-ci.yml`.
  - If any `catalog/` path is listed, close the MR without merging. Replace the lab copy's `catalog/` with vet `main`'s (`/projects/:id/repository/archive.tar.gz?sha=main&path=catalog`), and run the seed again. Never merge a seed MR that changes `catalog/`.
- [ ] **Step 4: Merge it (first proof of AC1, AC4, AC6).** Note `merged_at`. Expected: the new `main` pipeline has `validate-catalog`, then `trigger-vetting`. Its downstream vetting pipeline has source `pipeline` and one job, `vet-drops`, that passes. The catalog pipeline then shows `passed`. Record the minutes from `merged_at` to `vet-drops` `started_at`.
- [ ] **Step 5: Make a held drop** (Call 3, option a; skip to Step 7 if Joe chose b):
  - In the repo, change `notes` in `catalog/entries/ansible-community-general.yaml`: add one sentence, "Its notes changed for P1-F4-S6's live proof." Commit `chore(catalog): note change for the vetting-on-merge proof (#TBD)`.
  - Carry it to the DMZ as `catalog/CHANGING.md` steps 7 and 8 say: a `catalog` seed MR on dmz-git01, merged once green. The merge triggers an acquire run, which sends a `-catalog` drop. The raw entry's pin didn't change, so it says `NOTHING NEW raw`.
  - After that run ends, play the "acquire drop checks" schedule with `RESEND=ansible-community-general` (`tasks/acquire_drop_run.yml`), then clear its variables. Expected: `OK sealed drop-<date>-<iid>-raw`.
- [ ] **Step 6: Let them cross.** Wait for the :17 intake, or play `intake-drop` (inactive, play, restore, as `intake_drop_checks.yml` does). Expected: both drops `loaded`; `imports/<catalog drop>.json` `mr-opened`; an open MR titled `catalog: import DMZ catalog <commit12> (<drop>)`.
- [ ] **Step 7: See it wait.** At the next :47 run, the `vet-drops` log has `WAIT drop-<date>-<iid>-raw catalog <catalog drop> in review`, and `SUMMARY` has `, 1 waiting` (or more).
- [ ] **Step 8: Merge the import MR** after :58, with Joe's OK. Note `merged_at` and the merge commit.
- [ ] **Step 9: See it run (AC2, AC5).** Expected within 10 minutes: the catalog `main` pipeline, `trigger-vetting`, and a vetting pipeline whose `vet-drops` log has `OK drop-<date>-<iid>-raw vetted`. Read `vetting/<drop>.json` and one record under `records/sha256/`. Expected: each `catalog_commit` equals the merge commit.
- [ ] **Step 10: The import's own pipeline (AC1, negative).** Read the `dmz/<commit12>` branch pipeline's jobs. Expected: `validate-catalog` only.
- [ ] **Step 10a: Memory (AC10).** Grep every vetting job log from this proof for `WAIT memory` and `NO_MEMORY`. Record both counts. If any drop failed `NO_MEMORY`, raise vet-git01 from 7 GB to 8 GB: check the Windows host has 1 GB more free, change `MemoryGB` in `lab/hyperv/New-SupplyChainVm.ps1` and `lab/README.md`, apply it at a planned stop, and repeat Step 9. Commit `chore(lab): give vet-git01 8 GB for vetting beside bundle builds (#TBD)`.
- [ ] **Step 11: Screenshots,** with `lab/tools/screenshots/`, no secrets visible: the catalog `main` pipeline with its downstream vetting pipeline; the `WAIT` log at :47 and the `OK … vetted` log after the merge. Save under the vault's `screenshots/P1-F4-S6/`, and add them to the Screenshots note under the story's ID.

### Task 5: Docs

**Files:**
- Modify: `lab/seed/vetting/README.md` (who starts a run), `catalog/CHANGING.md` (after step 8: "merging the import starts vetting; check its pipeline"), `lab/README.md` (one line), `docs/as-built/04-vetting-recheck.md` (the trigger, and "What was proven"), `cross-enclave-architecture.md` (the vetting trigger in the flow).
- Vault: [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md), a P1-F4-S6 section: the minutes from merge to start, the drops released, and the calls.

- [ ] **Step 1: Write** the docs above. Say why, not what the YAML says.
- [ ] **Step 2: Check.** `python docs/as-built/check_pages.py`. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: vetting starts when the catalog merges (#TBD)`.

### Task 6: Finish

- [ ] **Step 1: Vault sync.** `python docs/superpowers/sync_to_vault.py` from this checkout. Expected: the spec and plan rows in Implementation plans.
- [ ] **Step 2: Push and open the PR.** Write the body to a scratchpad file. `gh pr create --base main --title "feat(vetting): start vetting when the catalog merges" --body-file <file>`. The body says what changed, the MRs used, the minutes measured, and the calls. It has `Closes #TBD` (the real number), and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 3: Tell Joe** the Plan's calls, and ask for the GitHub merge. After merge, run the vault sync again and move the Kanban card.

---

## Self-review

- **Spec coverage:** AC1 to AC3 (unit): Task 2. AC10 (memory wait): Task 3, and Task 4 Step 10a. AC4 to AC8 (live): Task 4, Steps 2, 4, 7 to 10. AC9: Task 4 Step 11, Task 6 Step 1. The story's AC1 to AC7 map to these.
- **Names** match the spec: `trigger-vetting`, `validate-catalog`, `vet-drops`, `resource_group: vetting`, `strategy: depend`, `forward`.
- **Order:** vetting before catalog (Task 4 Steps 1 and 3), and the `catalog/` diff check before any catalog seed merge.
- **Size:** a CI-only story, so one build task. No helper code, so no helper tests.
