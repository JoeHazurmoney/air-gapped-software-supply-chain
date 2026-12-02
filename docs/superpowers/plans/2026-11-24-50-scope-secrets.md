# Scope the acquire secrets (#50) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `RH_PULL_SECRET_B64` reaches only `acquire-ocp`, `INTAKE_TOKEN` reaches only the drop-sending jobs, and a check proves it.

**Architecture:** Each drop-sending job names its own GitLab environment (`drop/oci`, `drop/rpm`, `drop/raw`, `drop/feed`, `drop/ocp`) with `action: prepare`, so no deployment is recorded. Each secret is one project variable with an `environment_scope`: `drop/*` for the token, `drop/ocp` for the pull secret. The scopes live once in `group_vars/acquire.yml`; the playbooks, the checks and a unit test all read them from there.

**Tech Stack:** GitLab CE 19.6 CI YAML and REST API, Ansible (via `lab/run-tools.sh`), Python `unittest` with PyYAML in the acquire-tools image.

**Spec:** `docs/superpowers/specs/2026-11-24-50-scope-secrets-design.md` (issue #50). Branch `50-scope-secrets`, stacked on `51-ocp-record-archives`, which is stacked on `p1-f2-s8-changed`.

## Global Constraints

- **GitLab CE (Free) 19.6 supports all three features. Confirmed 2026-11-24 from GitLab's 19.3 docs (Context7), the newest version it indexes. Re-read the 19.6 pages at the first live step.**
  - Project CI/CD variables take an environment scope: `https://docs.gitlab.com/19.3/ci/variables/`, "For a project", field "Environment scope". Only the group-level scope is marked "Tier: Premium, Ultimate". The project-level field has no tier mark. We use project variables only.
  - Wildcard scopes work: `https://docs.gitlab.com/19.3/ci/environments/`, "Limit the environment scope of a CI/CD variable". `review/*` matches `review/feature-1`. The default scope is `*`. That page also tells you to scope sensitive variables to the jobs that need them, to limit a supply-chain attack.
  - `environment: action: prepare` gives access to scoped variables and creates no deployment: `https://docs.gitlab.com/19.3/ci/environments/`, "Access an environment for preparation or verification purposes", and `https://docs.gitlab.com/19.3/ci/yaml/`, `environment:action`.
  - API: `https://docs.gitlab.com/19.3/api/project_level_variables/`. `POST` takes `environment_scope`. When two variables share a key, `GET` and `PUT /projects/:id/variables/:key` need `filter[environment_scope]=<scope>`. `DELETE` takes it too.
  - Caveat from the same page: do not use scoped variables in `rules:` or `include:`. Our pipeline does not.
  - If the live step finds any of this missing in the lab's GitLab, stop and report. Do not write around it.
- Each drop job names exactly one environment: `drop/oci`, `drop/rpm`, `drop/raw`, `drop/feed`, `drop/ocp`, all with `action: prepare`.
- `INTAKE_TOKEN` scope is `drop/*`. `RH_PULL_SECRET_B64` scope is `drop/ocp`. One copy of each. No copy with scope `*`.
- `unit-tests`, `fresh-container` and any future preflight job name no environment, so they get neither secret.
- Both stay protected, masked, raw, `env_var`. Values never print; every task that touches a value has `no_log`.
- #56 will add a `drop/catalog` job. `INTAKE_TOKEN`'s `drop/*` already covers it. Leave a one-line note in the CI file and the README; do not add the job.
- **The DMZ is frozen until P1-F2-S8's live proof and #51's deploy.** Tasks 1 to 4 and 6 touch no lab host. Task 5 is gated. Never run a DMZ change or a check run across 02:00 UTC.
- Unit tests run in the acquire-tools image on the PXE VM, never on Windows Python. Joe merges GitLab MRs.
- Host scripts use the distro's `python3`. Nothing here adds a host script.

## Review Focus

Most likely first.

1. **Two copies of one key.** Once a scoped copy and a leftover `*` copy exist, the playbooks' lookup by key finds two and breaks. Upserts must match on key and scope. Test: Task 3's `--syntax-check` plus the check in Task 4 that fails on any extra copy.
2. **A leftover unscoped copy.** It would quietly hand the secret to every job again. Test: Task 4's check fails when a `*` copy exists.
3. **A new job that names a `drop/*` environment** gets the token. That is by design, but a job that does not upload should not name one. Test: Task 1 asserts that only the five drop jobs name an environment and that none is unit-tests or fresh-container.
4. **The pull secret matching more than `acquire-ocp`.** Test: Task 2 matches every job's environment against each scope and expects `RH_PULL_SECRET_B64` to match only `acquire-ocp`.
5. **`ACQUIRE_OCP=false`.** The job exits early and must still report, and must not need the secret. Test: Task 1 checks the report line comes first in `acquire-ocp`'s `before_script`.

---

## File Structure

- `lab/seed/dmz-acquire/.gitlab-ci.yml`: five `environment:` blocks, a one-line secret report in five `before_script`s and in `unit-tests`.
- `lab/seed/dmz-acquire/tests/test_ci.py`: tests for the above and for the scopes.
- `lab/inventory/group_vars/acquire.yml`: new `acquire_secret_scopes`.
- `lab/playbooks/acquire_pull_secret.yml`, `intake_credential.yml`: upsert the scoped copy.
- `lab/playbooks/intake_reach_checks.yml`: the AC8 read adds the scope filter.
- `lab/playbooks/acquire_runner.yml`: a gated play that removes unscoped copies.
- `lab/playbooks/acquire_runner_checks.yml`: scope check and live report check.
- `lab/README.md`: docs.

The spec and the brief name `acquire_runner.yml` as the place that sets the scoped copies. It holds no secret values, and the two playbooks above already own them, so they set the scope. `acquire_runner.yml` only removes the old copies.

---

### Task 1: Jobs name their environment, and report which secrets they hold

**Files:**
- Create: `.superpowers/sdd/2026-11-24-50-scope-secrets/run-tests.sh` (git-excluded)
- Modify: `lab/seed/dmz-acquire/.gitlab-ci.yml`
- Test: `lab/seed/dmz-acquire/tests/test_ci.py` (class `AcquireCiTest`)

**Interfaces:**
- Consumes: the existing helpers `load`, `job_text`, `first`, `ECOS` in `test_ci.py`.
- Produces: jobs `acquire-<eco>` with `environment: {name: drop/<eco>, action: prepare}`. Each of the five `before_script`s, and `unit-tests`' script, starts with the report line below. Task 4 greps job logs for it.

The report line, exactly (POSIX sh, no `${!v}`):
`for v in RH_PULL_SECRET_B64 INTAKE_TOKEN; do if [ -n "$(printenv "$v")" ]; then echo "SECRET_SCOPE $CI_JOB_NAME $v=set"; else echo "SECRET_SCOPE $CI_JOB_NAME $v=unset"; fi; done`

- [ ] **Step 1: Create the test runner.** Copy `C:\Users\user\Documents\claude-code\asc-p1-f2-s8-changed\.superpowers\sdd\2026-11-24-p1-f2-s8-changed\run-tests.sh`. Change `WT` to `/c/Users/user/Documents/claude-code/asc-50-scope-secrets` and every `~/s8-test` to `~/50-scope-secrets-test`. Run `bash <it> acquire` and confirm the existing tests pass.
- [ ] **Step 2: Write the failing tests** in `AcquireCiTest`:
  - `test_drop_jobs_name_their_environment`: for each eco, `ci["acquire-"+eco]["environment"] == {"name": "drop/"+eco, "action": "prepare"}`.
  - `test_only_drop_jobs_name_an_environment`: the jobs with an `environment` key are exactly `acquire-oci`, `-rpm`, `-raw`, `-feed`, `-ocp`. `unit-tests` and `fresh-container` have none.
  - `test_every_job_reports_its_secrets`: for the five drop jobs, `job_text(job)[0]` equals the report line. For `unit-tests`, `job_text(job)[0]` equals it too. For `acquire-ocp`, assert it is before `exit 0` for `ACQUIRE_OCP=false`, using `first`.
  - `test_report_line_never_prints_a_value`: the line contains no `echo "$RH` and no `$INTAKE_TOKEN`, only `printenv`.
- [ ] **Step 3: Run** `bash <runner> acquire`. Expect the four new tests to FAIL.
- [ ] **Step 4: Edit `.gitlab-ci.yml`.** Add the `environment:` block to each of the five jobs (literal names, not `$ECO`, so the test and a reader see them). Add the report line as the first line of each job's `before_script` and of `unit-tests`' script. Add a header comment: why the environments exist (secret scope, no deployments), the scopes, and "#56's drop/catalog job needs `environment: {name: drop/catalog, action: prepare}`". Keep the existing `test_ocp_keeps_pull_secret_handling` passing.
- [ ] **Step 5: Run** `bash <runner> acquire`. Expect all PASS.
- [ ] **Step 6: Commit** `feat(acquire): drop jobs name an environment and report their secrets (#50)`.

### Task 2: The scopes in one place, cross-checked against the CI file

**Files:**
- Modify: `lab/inventory/group_vars/acquire.yml` (next to `acquire_job_secrets`, line ~53)
- Test: `lab/seed/dmz-acquire/tests/test_ci.py` (class `AcquireGroupVarsTest`)

**Interfaces:**
- Produces: `acquire_secret_scopes: {RH_PULL_SECRET_B64: "drop/ocp", INTAKE_TOKEN: "drop/*"}`. Tasks 3 and 4 read it. secret-scan:allow

- [ ] **Step 1: Write the failing test** `test_secret_scopes_match_the_jobs`: load `acquire.yml` and the CI file. With `fnmatch.fnmatchcase(env_name, scope)` (GitLab's wildcard is `*` only; the scopes here use nothing else):
  - `INTAKE_TOKEN` matches exactly the five drop jobs' environments.
  - `RH_PULL_SECRET_B64` matches exactly `drop/ocp`, so only `acquire-ocp`.
  - `set(acquire_secret_scopes) == set(acquire_job_secrets)`.
  - Neither scope is `*`.
- [ ] **Step 2: Run.** Expect FAIL (key missing).
- [ ] **Step 3: Add `acquire_secret_scopes`** with a comment saying why each scope is what it is and that the unscoped `*` copy must not exist.
- [ ] **Step 4: Run.** Expect PASS.
- [ ] **Step 5: Commit** `feat(lab): one place for the acquire secrets' scopes (#50)`.

### Task 3: The playbooks set the scope, and the old copies can be removed

**Files:**
- Modify: `lab/playbooks/acquire_pull_secret.yml`, `lab/playbooks/intake_credential.yml` (play 2), `lab/playbooks/intake_reach_checks.yml` (the AC8 read, ~line 60), `lab/playbooks/acquire_runner.yml`

**Interfaces:**
- Consumes: `acquire_secret_scopes` (Task 2).
- Produces: a variable per secret with `environment_scope` from `acquire_secret_scopes`; `acquire_runner.yml -e remove_unscoped_secrets=true` deletes any copy of either secret whose scope is `*`.

- [ ] **Step 1: Pull-secret and token upserts.** In both playbooks, `__want` gains `environment_scope` (the scope from `acquire_secret_scopes` for `INTAKE_TOKEN` and `RH_PULL_SECRET_B64`; `INTAKE_USER`, `INTAKE_URL` and `INTAKE_CA` stay `*`). `__cur` selects on key **and** `environment_scope`. `__differs` stays the same. The PUT URL adds `?filter[environment_scope]=<scope>` (URL-encode `/` and `*`). POST sends `environment_scope` in the body. Never touch a copy with another scope.
- [ ] **Step 2: `intake_reach_checks.yml` AC8.** Each GET gets the same `filter[environment_scope]`, using the scope from `acquire_secret_scopes` (default `*`), so it reads the scoped copy. Assert `environment_scope` equals that scope as well.
- [ ] **Step 3: The removal play in `acquire_runner.yml`.** A final play on the control node, run only when `remove_unscoped_secrets | default(false) | bool`. It lists the project's variables, and for each of the two secrets with scope `*` it sends `DELETE .../variables/<key>?filter[environment_scope]=*`. It first asserts the scoped copy of that key exists, so it can never remove the last copy. `no_log` on the list. Document the flag in the playbook's header comment.
- [ ] **Step 4: Verify the syntax.** Make a lab copy with README step 2 at `~/50-scope-secrets-lab`. On the PXE VM run `lab/run-tools.sh ansible-playbook --syntax-check` for each of the four playbooks. Expect no errors. This does not touch GitLab.
- [ ] **Step 5: Commit** `feat(lab): playbooks scope the acquire secrets to their environments (#50)`.

### Task 4: The checks

**Files:**
- Modify: `lab/playbooks/acquire_runner_checks.yml` (next to the "AC4 | RH_PULL_SECRET_B64 exists..." task, ~line 319)

**Interfaces:**
- Consumes: `acquire_secret_scopes`; the project variables list already read as `__vars.results[2].json`; the `SECRET_SCOPE <job> <var>=set|unset` lines from Task 1.

- [ ] **Step 1: Scope check.** A task "AC4 | Each secret has one copy, scoped as designed": for each name in `acquire_secret_scopes`, the project's variables with that key number exactly one and its `environment_scope` equals the designed scope. `fail_msg` names the key and the scopes found, never a value. Make the existing RH_PULL_SECRET_B64 flags task still pass (it reads the same list).
- [ ] **Step 2: Live report check.** A task that runs only when `-e scope_pipeline=<id>` is given. It fetches that pipeline's jobs, then each job's trace (`GET .../jobs/:id/trace`). It asserts these lines: `unit-tests` has both `=unset`; `acquire-oci`, `-rpm`, `-raw` and `-feed` have `INTAKE_TOKEN=set` and `RH_PULL_SECRET_B64=unset`; `acquire-ocp` has both `=set`. With no `scope_pipeline` it prints a skip message. Header comment: how to run it after the deploy.
- [ ] **Step 3: Verify the syntax** as in Task 3 step 4. Expect no errors.
- [ ] **Step 4: Commit** `feat(lab): check each acquire secret's scope and which jobs hold it (#50)`.

### Task 5: LIVE, GATED. Deploy on dmz-git01

**Waits for S8's proof, #51's deploy, and Joe's go-ahead.** Do not run across 02:00 UTC. Run Ansible with `lab/run-tools.sh` from `~/50-scope-secrets-lab`, refreshed from the branch (README step 2).

- [ ] **Step 1: Re-read the 19.6 docs pages in Global Constraints.** If any feature is missing, stop and report.
- [ ] **Step 2: Add the scoped copies.** Run `intake_credential.yml` and `acquire_pull_secret.yml`. Expect each secret to now exist twice (scope `*` and its new scope), values equal. Jobs still work: no job loses a secret.
- [ ] **Step 3: Open the MR** with `lab/playbooks/gitlab_seed.yml`, carrying the CI change. **Joe merges it.** The merge does not start a run by itself here (it is the acquire project). Wait for his word.
- [ ] **Step 4: Remove the unscoped copies.** Run `acquire_runner.yml -e remove_unscoped_secrets=true`. Expect exactly two DELETEs.
- [ ] **Step 5: Run a pipeline by hand** (Run pipeline on main, `DROP_PUSH=true`, `ACQUIRE_OCP=true`; nothing new to send is fine). Note its id. Run `acquire_runner_checks.yml -e scope_pipeline=<id>`. Expect all PASS, including the scope check and the report lines.
- [ ] **Step 6: After the next 02:00 nightly,** confirm that run is green. Confirm the Environments page lists the five `drop/*` environments with no deployments.
- [ ] **Step 7: Screenshot** (`lab/tools/screenshots/`): the project's CI/CD variables list showing the two scopes, no values. If the UI shows values, crop or skip; the check output is the record.

### Task 6: Docs and the PR

**Files:**
- Modify: `lab/README.md` (around lines 336 and 508 to 513), the header comment of `lab/inventory/group_vars/acquire.yml`

- [ ] **Step 1: README.** Say what each secret's scope is and why. Note that `acquire_pull_secret.yml` and `intake_credential.yml` set it, `acquire_runner.yml -e remove_unscoped_secrets=true` removes the old copies, and the checks fail on a `*` copy. Add the #56 note: `drop/catalog` is covered by `drop/*`. Add the deploy order from Task 5.
- [ ] **Step 2: Run** `bash <runner> all`. Expect all PASS.
- [ ] **Step 3: Commit** `docs: how the acquire secrets are scoped (#50)`, push, then write the PR body to a scratchpad file and run `gh pr create --base 51-ocp-record-archives --title "feat(acquire): scope the pull secret and intake token to their jobs" --body-file <file>`. The body says what changed and what is gated, includes `Closes #50`, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. A later session runs this task.

---

## Self-review

- **Spec coverage:** environments per job (Task 1); scopes `drop/*` and `drop/ocp`, one copy each (Tasks 2, 3); unit-tests and preflight get neither (Tasks 1, 2); the check (Task 4); the live proof and deploy order (Tasks 4, 5); the #56 note (Tasks 1, 6); the docs-based confirmation (Global Constraints).
- **Names:** `acquire_secret_scopes`, `remove_unscoped_secrets`, `scope_pipeline` and the `SECRET_SCOPE` line are spelled the same in every task.
- **Known deviation:** the scoped copies are set by the two owning playbooks, not `acquire_runner.yml`. Reason above.
