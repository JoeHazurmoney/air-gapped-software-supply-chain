# P1-F4-S7 Promotion Decision by Policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every vetted item gets one decision, `auto`, `approval` or `blocked`, with every reason and the policy's commit, in the verdict file and the S4 record. A bot opens one GitLab issue per rejected item.

**Architecture:**
- `policy.py` loads `vuln-exceptions.json` once per run and decides each item from its verdict and S5's `Analysis`.
- The vendored `bin/wd2l/vuln_gate.py` stays as wd2l has it. Joe dropped the Critical change on 2026-11-28 (Task 4b).
- `vet_drop` adds the decision to each verdict item. `records.build` copies it into the record's reserved `decision` block.
- `issues.py` runs after the push and reconciles issues for rejected items over the last 14 days.

**Tech Stack:** Python 3.12 in `vet-tools` (stdlib, PyYAML, python3-jsonschema), `urllib.request` for the GitLab API, `unittest`, GitLab CE on vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f4-s7-promotion-policy-design.md`. Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Vetting build order (batch overview):** P1-F4-S6, then P1-F4-S5, P1-F4-S7, P1-F5-S1 and P1-F5-S2. They share the vetting CI, `vet_drop` and the `vet-tools` image. This story goes after P1-F4-S5 merges. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools to `vet-tools`.
- **S5 must have merged.** S7 uses S5's `Analysis`, the reserved `decision` block, and the vendored `vuln_gate.py`. Task 1 stops if not.
- **No schema change.** If the merged schema's `decision` block differs from the spec, stop and report. A schema change means another trip through the catalog import.
- **Job image:** unchanged from S5. No new packages.
- **Unit tests run in the job images on the PXE VM,** never Windows Python. Use the Task 1 runner.
- **Tests never call GitLab.** The bot takes an injected `urlopen`.
- **Values pinned by this plan:** `MAX_DAYS = 90` (wd2l's); `VULN_DB_MAX_AGE_DAYS = 14` (spec call 5); `VET_ISSUE_DAYS = 14`; `ISSUE_LABEL = "vetting-rejected"`; token role Reporter (20), scope `api`, 364 days.
- **Reason codes:** `REJECTED`, `NOT_CHECKABLE`, `ANALYSIS_FAILED`, `NOT_ANALYSED`, `CRITICAL`, `HIGH_FIXABLE`, `SECRET`, `OS_NOT_COVERED`, `EXCEPTIONS_PROBLEM`, `VULN_DB_OLD`.
- **Joe's calls change code paths.** Build the recommended options. Each has a named constant or branch, so a different pick is a small change: `RAW_FEED_OUTCOME`, `OCP_NEEDS_APPROVAL`, `THIRD_PARTY_RPM_COVERED`, `VULN_DB_MAX_AGE_DAYS`.
- **A new secret** (the issue bot token) lives only in `lab_secrets_dir` on the control node. Remind Joe to back it up.
- **Live work is gated** (Task 7). Never between 01:40 and 02:20 UTC. Avoid :47 to :58 and :17 to :30.
- **GitLab changes go by seed MR,** except the live exception MRs, which are the product's own path (spec, Claude's calls). Claude may merge GitLab MRs. Only Joe merges GitHub PRs.
- **Commits:** Conventional Commits ending in `(#TBD)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, about an 8th-grade level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **Two new modules:** `policy.py` (load and decide) and `issues.py` (the bot).
2. **`decide` is a pure function** of the item, its analysis, the policy and the config. All rules are unit tests with no files or network.
3. **The bot runs only when the run pushed something or a lookback drop has a rejected item.** An idle hour makes one API call at most.
4. **The issue bot reads verdict files from the job's existing `vetting` branch clone,** so it needs no new read access.

## Review Focus

Most likely first.

1. **A fixable Critical or High promotes by itself.** Task 4b, `test_critical_with_fix_is_gated`, `test_critical_with_fix_needs_approval`. (Before 2026-11-28: a Critical with no fix promoting. Joe now wants that.)
2. **A not-checkable item ends up `auto`.** Task 3, `test_not_checkable_never_auto`.
3. **A failed S5 analysis reads as clean.** Task 3, `test_analysis_failed_needs_approval`.
4. **A hostile item path runs a quick action in the issue.** Task 5, `test_body_fences_dmz_text`, `test_title_has_no_dmz_text`.
5. **Two runs open two issues.** Task 5, `test_existing_key_is_not_reopened`.
6. **An expired exception still waives.** Task 3, `test_expired_exception_does_not_waive`.

---

## File Structure

- `lab/seed/vetting/bin/wd2l/vuln_gate.py`: no S7 change (Task 4b removes Task 2's block).
- `lab/seed/vetting/bin/policy.py` (new): `Policy`, `Decision`, `load_policy`, `decide`.
- `lab/seed/vetting/bin/issues.py` (new): `IssueBot`, `issue_key`, `issue_body`, `rejected_items`.
- `lab/seed/vetting/bin/vet_drops.py`: load the policy, decide each item, the `DECISION` line, the bot after the push, `CI_COMMIT_SHA`, `VET_ISSUE_TOKEN`.
- `lab/seed/vetting/bin/records.py`: copy `decision` into the record.
- `lab/seed/vetting/vuln-exceptions.json` (new, empty list).
- `lab/seed/vetting/tests/`: `test_policy.py`, `test_issues.py`, `test_exceptions_file.py` (new); `test_wd2l_copy.py`, `test_run.py`, `test_records.py`.
- `lab/playbooks/vetting_job.yml`: the `vetting-issue-bot` token, `VET_ISSUE_TOKEN`, the label. `lab/inventory/group_vars/gitlab_servers.yml`: `vetting_issue_bot_token_file`.
- `lab/playbooks/gitlab_checks.yml`: vetting `main` protection and `vet-dev`'s role.
- Docs: `lab/seed/vetting/README.md`, `catalog/ADDING.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`.

---

### Task 1: The gate. Merge, check, and set up the runner

**Files:** `.superpowers/sdd/2026-11-27-<n>-promotion-policy/run-tests.sh` (new).

- [ ] **Step 1: Merge `main`.** `git fetch && git merge origin/main`. Confirm S5 has merged: `lab/seed/vetting/bin/analyse.py` and `bin/wd2l/vuln_gate.py` exist on `origin/main`. Confirm S4, S3 and S9 have merged. If any is missing, stop and report.
- [ ] **Step 2: Re-check every Interface.** Confirm: `analyse.Analysis` has `status`, `code`, `coverage`, `findings` (full, in memory) and `vuln_db` with `age_days`; `catalog/schema/vetting-record.schema.json` has `decision` with `result`, `reasons`, `waived`, `policy_commit`, `exceptions_sha256`, `decided_at`; `vuln_gate.gate`, `load_exceptions`, `grype_findings`, `trivy_findings` have wd2l's signatures; `scan.clean_label` exists; the `RECORDS` line; `vetting_job.yml`'s `vetting-bot` token tasks. If anything differs, stop and report.
- [ ] **Step 3: LIVE, READ-ONLY.** With the admin token on the PXE VM: list the vetting project's members and `main`'s protection. Record whether `vet-dev` is a member and its role. Record whether `main` allows push.
- [ ] **Step 4: The test runner.** Copy S5's runner (`.superpowers/sdd/2026-11-27-<S5 n>-sbom-scans/run-tests.sh`). Change `WT` and the remote folder to `~/<n>-promotion-policy-test`. Run `bash run-tests.sh vetting`: all green before any change.

### Task 2: The Critical rule in `vuln_gate.py`

**Files:** `bin/wd2l/vuln_gate.py`; `tests/test_policy.py` (new, the gate part); `tests/test_wd2l_copy.py`.

**Interfaces:** `vuln_gate.gate(findings, exceptions) -> (gated, excepted)`, unchanged signature.

- [ ] **Step 1: Failing tests.** `test_critical_without_fix_is_gated`; `test_critical_with_fix_is_gated`; `test_high_with_fix_is_gated`; `test_high_without_fix_is_not_gated`; `test_medium_with_fix_is_not_gated`; `test_secret_is_gated`; `test_exception_moves_finding_to_excepted`. In `test_wd2l_copy.py`: `test_vuln_gate_local_changes_listed` (the header lists the S5 and S7 changes).
- [ ] **Step 2: Run, see them fail.** `bash run-tests.sh vetting`.
- [ ] **Step 3: Implement** the marked block from the spec. Keep the upstream line as `# UPSTREAM:`. Add the change to the header's list.
- [ ] **Step 4: Run, see them pass.** `test_vuln_gate_matches_upstream` must still pass.
- [ ] **Step 5: Commit.** `feat(vetting): every Critical needs approval, fix or not (#TBD)`.

> **Task 2 is replaced by Task 4b (Joe, 2026-11-28).** Its marked change was built and reviewed, then removed when Joe changed the rule.

### Task 3: Load the policy and decide

**Files:** `bin/policy.py` (new); `tests/test_policy.py`.

**Interfaces:**
```python
@dataclass
class Policy:   # exceptions (valid list), problems (list[str]), sha256, commit
@dataclass
class Decision: # result, reasons (list of {code, detail, findings}), waived
    def record(self, policy) -> dict      # adds policy_commit, exceptions_sha256, decided_at
def load_policy(path, today, commit) -> Policy       # never raises on bad content
def decide(item, analysis, policy, cfg) -> Decision
# cfg: vuln_db_max_age_days, raw_feed_outcome ("auto"), ocp_needs_approval (True)
```

- [ ] **Step 1: Failing tests.** One per rule: `test_rejected_is_blocked_with_one_reason`; `test_not_checkable_never_auto`; `test_analysis_failed_needs_approval`; `test_ocp_needs_approval`; `test_passed_raw_file_is_auto`; `test_critical_no_fix_needs_approval`; `test_high_with_fix_needs_approval`; `test_high_no_fix_is_auto`; `test_low_only_is_auto`; `test_secret_needs_approval`; `test_os_not_covered_needs_approval`; `test_no_distro_needs_approval`; `test_old_vuln_db_needs_approval`. Exceptions: `test_matching_exception_waives_and_lists`; `test_exception_needs_id_and_package_match`; `test_expired_exception_does_not_waive`; `test_problem_marks_every_analysed_item`; `test_problem_skips_raw_files`; `test_bad_json_is_a_problem_not_a_raise`; `test_over_90_days_is_a_problem`; `test_missing_field_is_a_problem`. Record: `test_reasons_list_every_finding`; `test_record_has_policy_commit_and_sha256`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** `decide` calls `vuln_gate.gate` on `analysis.findings` with `policy.exceptions`. Details pass through `scan.clean_label`.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): decide auto or approval for each item by policy (#TBD)`.

### Task 4: Wire the decision into the job and the record

**Files:** `bin/vet_drops.py`, `bin/records.py`; `vuln-exceptions.json` (new); `tests/test_run.py`, `tests/test_records.py`, `tests/test_exceptions_file.py` (new).

**Interfaces:** `records.build(verdict, pipeline, analyses=None, reports=None, decisions=None)`; config `CI_COMMIT_SHA` (`^[0-9a-f]{40}$`, required).

- [ ] **Step 1: Failing tests.** `test_every_item_has_a_decision`; `test_record_decision_validates`; `test_decision_line_after_records`; `test_ok_summary_records_lines_unchanged`; `test_missing_commit_sha_is_bad_config`; `test_policy_loaded_once_per_run`; `test_exceptions_file_well_formed` (the seeded file: five fields, real dates, unique pairs).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Load the policy from `$CI_PROJECT_DIR/vuln-exceptions.json` with today's UTC date. Log `WARN EXCEPTIONS <problem>` for each problem.
- [ ] **Step 4: Run, see them pass.** `bash run-tests.sh vetting` and `catalog`.
- [ ] **Step 5: Commit.** `feat(vetting): record each item's promotion decision (#TBD)`.

### Task 4b: Joe's gate rule (2026-11-28)

**Source:** Joe, 2026-11-28: approval only when a Critical or High has a fix; otherwise automatic.

**Files:** `bin/wd2l/vuln_gate.py`, `bin/policy.py`; `tests/test_policy.py`, `tests/test_wd2l_copy.py`.

- [ ] **Step 1: Tests.** In the gate tests: `test_critical_without_fix_is_not_gated` replaces `test_critical_without_fix_is_gated`; keep `test_critical_with_fix_is_gated`. In the policy tests: `test_critical_no_fix_is_auto` replaces `test_critical_no_fix_needs_approval`; add `test_critical_with_fix_needs_approval` and `test_duplicate_findings_count_once` (the same id, package and version at two paths gives one `findings` string). `test_wd2l_copy.py`: the header lists only the S5 changes, and no S7 marker is left.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Remove Task 2's LOCAL CHANGE block and its header entry, so `gate()` is upstream again. In `decide`, run `vuln_gate.merge(analysis.findings)` before `gate`. The `CRITICAL` reason's detail says the findings have a fix.
- [ ] **Step 4: Run, see them pass.** `test_vuln_gate_matches_upstream` passes.
- [ ] **Step 5: Commit.** `feat(vetting): approval only for a fixable Critical or High (#137)`.

### Task 5: The issue bot

**Files:** `bin/issues.py` (new); `bin/vet_drops.py`; `tests/test_issues.py` (new).

**Interfaces:**
```python
ISSUE_LABEL = "vetting-rejected"
def issue_key(drop, item_path) -> str            # "vet-key:<drop>:<16hex>"
def issue_title(drop, code, item_path) -> str
def issue_body(drop, item, key) -> str
def rejected_items(vetting_dir, today, days) -> list[tuple[str, dict]]
class IssueBot:
    def __init__(self, api, project, token, urlopen=urllib.request.urlopen): ...
    def existing_keys(self, since) -> set[str]   # pages through the list
    def ensure(self, items) -> list[str]         # log lines
```

- [ ] **Step 1: Failing tests.** `test_key_is_stable`; `test_existing_key_is_not_reopened`; `test_new_rejected_item_opens_one_issue`; `test_title_has_no_dmz_text`; `test_body_fences_dmz_text` (an item path with backticks, `/close` and `@root` stays inside a longer fence); `test_lookback_skips_old_drops`; `test_api_error_is_error_issue_line`; `test_pages_through_existing_issues`; `test_dry_run_calls_nothing`; `test_job_exits_nonzero_after_issue_error`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Call the bot after `commit_push`. Read `VET_ISSUE_TOKEN` from the environment; if it is unset, log `ERROR BAD_CONFIG VET_ISSUE_TOKEN` and skip only the bot. Never log the token.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): open one issue per rejected item (#TBD)`.

### Task 6: GitLab settings and checks

**Files:** `lab/playbooks/vetting_job.yml`; `lab/inventory/group_vars/gitlab_servers.yml`; `lab/playbooks/gitlab_checks.yml`.

- [ ] **Step 1:** In `vetting_job.yml`, copy the `vetting-bot` token tasks for `vetting-issue-bot` on the vetting project: role Reporter, scope `api`, 364 days, kept at `{{ lab_secrets_dir }}/vet-git01-vetting-issue-bot-token`, all with `no_log`. Add `VET_ISSUE_TOKEN` (masked, protected) to the variable list. Make the `vetting-rejected` label.
- [ ] **Step 2:** In `gitlab_checks.yml`, assert the vetting project's `main` is protected with merge by Maintainers and push by no one, and `vet-dev` is at most a Developer. If Task 1 found `main` allows push, set push to no one in `vetting_job.yml` first.
- [ ] **Step 3:** `lab/run-tools.sh ansible-playbook --syntax-check` on both playbooks.
- [ ] **Step 4: Commit.** `feat(lab): issue bot token and exception merge rule for vetting (#TBD)`.

### Task 7: LIVE, GATED. Deploy and prove it

Joe gives the go-ahead. Outside :47 to :58, :17 to :30 and 01:40 to 02:20 UTC.

- [ ] **Step 1:** `lab/run-tools.sh ansible-playbook lab/playbooks/vetting_job.yml -e vetting_schedule_active=true`. Then run it again: `changed=0`. Remind Joe to back up the new token file.
- [ ] **Step 2:** Seed MR: `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'`. Its unit tests must pass. Merge it. Run `gitlab_checks.yml --limit vet-git01`: the new checks pass.
- [ ] **Step 3:** `VET_AGAIN=<latest -oci drop>`, then the latest `-rpm` drop. Save the logs. Check `DECISION` lines. Find one `auto` and one `approval` record.
- [ ] **Step 4:** `VET_AGAIN=drop-20261127-5050629-raw`. One issue opens. Run the pipeline again with no `VET_AGAIN`: no second issue.
- [ ] **Step 5:** As `vet-dev`, open an MR that adds one exception (a runner finding, 30 days, `approved_by: joe`). Show that merge is blocked. Merge it as `root`. `VET_AGAIN=<latest -oci drop>`: the finding is in `waived`. Open and merge a second MR that removes it. Confirm the file matches the seeded one.
- [ ] **Step 6: Screenshots.** `p1-f4-s7-decision.png`, `p1-f4-s7-issue.png`, `p1-f4-s7-exception-mr.png` in `lab/tools/screenshots/`. Check each for tokens.
- [ ] **Step 7: Commit.** `docs(lab): screenshots of the promotion decision and issue bot (#TBD)`.

### Task 8: Docs

**Files:** `lab/seed/vetting/README.md` (the rules table, how to add an exception, who merges); `catalog/ADDING.md` step 7 (what `approval` means for a new product); `docs/as-built/04-vetting-recheck.md` (decisions, the bot, the lab's `root` gap); `cross-enclave-architecture.md` (the policy step); the vault implementation notes.

- [ ] **Step 1:** Write them. Run `python docs/as-built/check_pages.py`.
- [ ] **Step 2: Commit.** `docs: promotion decision by policy (#TBD)`.

### Task 9: Finish

- [ ] **Step 1:** `bash run-tests.sh all`, all green.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3:** Push the branch. `gh pr create --title "feat(vetting): promotion decision by policy (P1-F4-S7)" --body-file <file>`. The body has `Closes #TBD`, the live results, the Plan's calls, the token backup reminder, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** Tell Joe the PR link and the Plan's calls. Only Joe merges.

---

## Self-review

- **Spec coverage:** AC1 Tasks 3 and 4; AC2 Tasks 3 and 4b; AC3 Task 3; AC4 Task 4b; AC5 Task 4; AC6 Tasks 6 and 7; AC7 Tasks 5 and 7; AC8 Task 7; AC9 Task 4; AC10 Tasks 7 and 9.
- **Stop points:** Task 1 Steps 1 and 2, and any schema difference.
- **Small story, small plan:** no image rebuild, no schema change, no catalog import.
