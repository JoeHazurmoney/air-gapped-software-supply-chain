---
type: Plan
description: "PC-F1-S1 plan: a live read-only probe, the shared secret scan, the snapshot helper and read-only playbook, two live runs with the scan, the transfer and commit, then the record."
story: PC-F1-S1
issue: 186
status: draft
created: 2026-11-30
---
# PC-F1-S1 plan: GitLab snapshot (both instances)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks marked **controller** are live-lab, PXE VM or vault work. The controller does them in the main session, never a subagent. Tasks marked **implementer** go to a Sonnet subagent. An implementer may run `W/run-tests.sh` against the PXE VM, following `C:/Users/joe/AppData/Local/Temp/claude/c--Users-joe-Documents-claude-code-architecture-software-supply-chain/3fe1693a-eada-4e76-bbf3-420194264701/scratchpad/live-rules.md`, but never touches a lab host (Ruling 31).

**Goal:** One read-only playbook copies all nine projects on vet-git01 and dmz-git01 into `snapshots/<date>/gitlab/`. Each project gets a plain tree, a git bundle, readable settings and examples of its activity. A shared secret scan clears the copy before it leaves the PXE VM. Then the snapshot is committed and recorded.

**Architecture:**
- `gitlab_snapshot.yml` runs on localhost in the lab tools container. It never targets a lab host.
- `files/gitlab_snapshot.py reads <work> <host> <stage>` plans each batch of GETs. `tasks/gitlab_snap_fetch.yml` runs them.
- Plain answers are saved to a temp folder. Answers that can carry a value stay in memory and reach the helper on stdin.
- The helper renders allow-listed YAML, trees, bundles, cut logs and records into `out/`, then checks them.
- `lab/tools/secret_scan/scan.sh` runs gitleaks and a known-values check over `out/`. S2 reuses it.

**Tech Stack:**
- Python 3 (standard library and PyYAML) in the lab tools container. Helper tests run with `unittest` in the acquire-tools image, on Python 3.12. The live helper runs on 3.14 in the tools container. Both have `tarfile.data_filter` and PyYAML, and Task 7's live runs are the check (Ruling 38).
- Ansible through `lab/run-tools.sh`, and git in the tools container.
- gitleaks v8.30.1 in its own container, pinned by digest.
- GitLab CE 19.6.1 REST API on both hosts.

**Spec:** `docs/superpowers/specs/2026-11-30-pc-f1-s1-gitlab-snapshot-design.md`. Read it first. It is the authority where this plan is silent. Its appendix lists the fields each kind of answer keeps.

**Base:** branch `186-pc-f1-s1-gitlab-snapshot`, worktree `C:/Users/joe/Documents/claude-code/asc-186-pc-f1-s1-gitlab-snapshot`, from main `70cface`. The lab copy on the PXE VM is `~/pc-f1-s1-lab`.

**Story folder** (git-excluded): `.superpowers/sdd/2026-11-30-pc-f1-s1-gitlab-snapshot/`, called `W` below. It holds `progress.md` (the ledger), `probe/` and `run-tests.sh` (Task 2 made it).

## Global Constraints

- **Read-only.** Nothing writes to a GitLab or a lab host. The playbook sends only GET requests and `git clone`. It writes only under `snap_work` on the PXE VM.
- **No secret value anywhere:** not in `out/`, the console, `W`, fixtures, tests, commits or screenshots.
  - Every task that sends `gitlab_api_token`, or holds a sensitive answer, has `no_log: true`.
  - The token never goes in a URL, a git argument or a git config file. GitLab reads send a `PRIVATE-TOKEN` header. Clones get their header from git's `GIT_CONFIG_COUNT` environment variables. It is `Authorization: Basic base64(oauth2:<token>)`, because git over HTTP ignores `PRIVATE-TOKEN` (Ruling 40).
  - Sensitive answers are never kept on disk, and never appear in `out/` or `tmp/`. They go from a registered variable to the helper's stdin. Ansible may hold a task's arguments in a temp file inside the `--rm` container for a moment, and the scan still covers `out/` (Ruling 36).
  - Tests build fake secrets at run time. No literal token, password or key goes in the repo. Build a PEM armor line by joining parts, so no source file holds one whole.
- **Secrets on the PXE VM** live only in `~/bootc/lab/.lab-secrets/`, which is `/bootc/lab/.lab-secrets` in the tools container. Read them into memory only. Never print, copy or `cat` one.
- **If the scan finds something,** read only its file name and rule. Never print the matching line. Fix the cause in code with a test, or add a reviewed allow-list entry with a comment.
- **Live windows.** Live reads are fine except from 01:40 to 02:35 UTC. The quiet windows on vet-git01 (:47 to :58 and :17 to :30 UTC) ban changes and check runs, not reads. Still, start each snapshot run at :00 or :31 past the hour, so it ends before lab jobs commit. S1's live runs never overlap S2's proof run (S2 Task 10). S1 runs first, because S2's proof makes pipelines that look like drift (Ruling 41).
- **Never trigger a pipeline,** a schedule or approve-promotion. Never run the acquire checks or `intake_drop_checks.yml` across 02:00 UTC.
- **Tests run on the PXE VM**, because Windows Python has no PyYAML. Use `bash W/run-tests.sh <target>`. Set `PATTERN=test_<name>.py` to run one file. An implementer may run it, under `live-rules.md` (see the header). The `helpers` target copies the whole tree except `lab/vendor`, so tests may read repo-root files such as `.gitignore`, `.gitattributes`, `catalog/` and `lab/seed/` (Ruling 30).
- **Windows shell.** Write scripts with the Write tool. For a remote command beyond plain words, write a script, convert it to LF in Git Bash, `scp` it, check its sha256, then run it. SSH with `C:/Windows/System32/OpenSSH/ssh.exe`, the lab key `id_ed25519`, `HostKeyAlias=bootc-lab-pxe`, `UserKnownHostsFile=known_hosts_windows` and `BatchMode=yes`. The `hw.sh` helper in `live-rules.md` sets all of these in an `SSH` array. A login without the key makes sshd block this PC for about 10 minutes.
- **Commits.** Conventional Commits ending `(#186)`, made with `git commit -F <file>`. End with a blank line and `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` for a Sonnet implementer, or `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` for the controller.
- **Writing.** About an 8th-grade reading level. Every sentence 30 words or fewer. Never mention government or military; say "users" or "customers". Use they/them for Joe. Comments say why, not what.

## Plan's calls

The controller made the first three. Claude made the rest while designing. Rulings 23 to 41 came from the pre-flight scan of 2026-11-30 (`W/preflight.md`) and the controller's rulings on it (the "Pre-flight" section of `W/progress.md`).

1. Ruling: snapshot all nine projects, seven on vet-git01 and two on dmz-git01 — the vault note listed five, but the other four hold half the design — a few MB more in the repo.
2. Ruling: S1 builds the shared secret scan in `lab/tools/secret_scan/`, and S2 reuses it — one scan, built and tested once, with one meaning of "clean" — S2 waits on S1's merge before its own scan task.
3. Ruling: admin-scope settings (members, runners, tokens) are read with the existing admin API tokens, by GET only — no new credential to make or revoke — a too-narrow scope shows in the probe.
4. Ruling: bundles come from `git clone --bare` with the auth header in `GIT_CONFIG_*` variables; trees from `git archive` — the token never lands in a URL, argument, config or bundle — none known; the probe tests it.
5. Ruling: answers that can carry a value stay in memory and reach the helper on stdin — a temp file is a copy someone can tar by mistake — a little more playbook code.
6. Ruling: every exported field is on an allow-list, and raw JSON never reaches `out/` — a field GitLab adds later is dropped, not leaked — a useful new field is missing until someone adds it.
7. Ruling: activity is the newest 30 merged MRs and the newest 10 pipelines per project — enough to follow the lab, and the bundles hold every commit — an older MR means reading the live GitLab.
8. Ruling: one log per job name, cut to its first and last 1,500 lines and redacted — that shows each step, and the scan backs up the redaction — a detail mid-log is lost.
9. Ruling: records come from the newest nightly, which must have succeeded under 26 hours ago; never trigger a run — a run is a change that starts intake and vetting — a failed nightly blocks the snapshot.
10. Ruling: output is sorted YAML with a static header and no volatile fields, plus `SHA256SUMS` — readable, diffable and stable — none known.
11. Ruling: the layout is `snapshots/<date>/gitlab/<host>/<project>/` with `tree/`, a bundle, `refs.yaml`, `settings.yaml`, `merge-requests/`, `pipelines.yaml`, `job-logs/` and, for acquire, `records/` — one folder per project reads like the GitLab UI — none known.
12. Ruling: the controller moves the snapshot with tar, `scp` and a sha256 check, after a clean scan — the hash proves the scanned bytes are the committed bytes — none known.
13. Ruling: the story commits run 2 only, and `compare` explains each difference from run 1 — it proves re-runs work without filling history with copies — two runs cost about 30 minutes of reads.
14. Ruling: the as-built record is a new section on page 05, "Snapshots of the lab as built" — the snapshot covers the lab, not one stage, and S2 extends it — none known.
15. Ruling: `snapshots/** -text` and `*.bundle binary` in `.gitattributes` — git must store exact bytes, so the records' own checksums hold on Windows — a CRLF file in a tree shows as CRLF in diffs. A `.gitattributes` inside a tree can override the root rule; all files are LF, so this is accepted (Ruling 28).
16. Ruling: `known_values.py` reads one-line, PEM and JSON files, and refuses other shapes and values under 12 characters — a refusal is safer than a silent miss — a new shape is a small code change.
17. Ruling: gitleaks v8.30.1, pinned by the probe's digest — Joe's vault scanner ports that version's rules, so both agree — a newer rule set might catch more.
18. Ruling: a project list that differs from the nine expected stops the run — a silent extra or missing project would make the snapshot lie — a new project is a one-line change.
19. Ruling: each list read asks for 100 items on one page, and a full page stops the run, except `jobs.json` (Ruling 23) — the probe found every other list far under 100 — a list that grows past 100 stops the run until someone looks.
20. Ruling: a symlink, a submodule, a Windows-invalid name or a path over 200 characters from the repo root stops the run (Ruling 24) — a broken Windows checkout is worse than a stop — a rename in a lab repo.
21. Ruling: the `people` list is reviewed before transfer, and an address outside the 14 pre-approved ones stops the run for Joe (Ruling 29) — history keeps emails, and the repo may go public — a pause for Joe.
22. Ruling: leave out application settings, webhooks, deploy keys, issues, wikis, registries, audit events and most artifacts — they hold secrets, aren't used, or are too big — none known.
23. Ruling: `jobs.json` is a stated limit like the MR and pipeline lists. `snap_jobs_limit` (100) takes the newest 100 jobs, and a full page is not a Fault — the probe found a full page on three lists, so a Fault would stop every run — a job name whose runs are all older than the newest 100 has no log, and the README says so.
24. Ruling: the path limit is 200 characters, measured from the repo root, and Task 7 re-measures on the default branch — the probe's paths were tree-relative, and the 51-character prefix puts `vet-git01/release` at 198; shortening names would hide the real layout — the README tells Windows readers to set `git config core.longpaths true`, and a reader on an old Git may fail a checkout.
25. Ruling: `verify_sums` checks only the entries whose file is in the extract, and a mismatch is a Fault; a missing `SHA256SUMS` is fine. The line format comes from `sha256sums()` in `lab/seed/dmz-acquire/bin/drop.py` — the artifact's sums also list drop files that are not in the artifact, and a job with nothing new makes none — a record file with no listed sum is not checked.
26. Ruling: `project list`, `runner list` and `schedule list` are planning-only kinds in `KINDS`, never rendered, and the spec's appendix names them — the reads table needs ids and names from them, and `KINDS` must match the appendix — none known.
27. Ruling: `gitlab_snap_fetch.yml` makes the folders for its saves before it fetches, and `pick_batch` makes its own — `uri` with `dest` fails on a missing folder, and `gate1_fetch.yml` already does this — one more task per fetch.
28. Ruling: nested `.gitattributes` and `.gitignore` files inside a tree are kept as they are, and Task 7 checks with `git ls-files` instead of `check-attr` — a file deeper in the tree beats the root rule, and all files are LF — the check is by CRLF count and file count.
29. Ruling: the probe's 14 `people` entries are pre-approved (the list is in Task 7 Step 4). Run 2's list is the one reviewed, and its output is kept in `W/progress.md`, since `tmp/` is removed — Joe already sees these names in GitLab, and run 2 is the committed run — a pause if a new address shows.
30. Ruling: the `helpers` test target copies the whole tree except `lab/vendor` to the PXE VM, so tests that read `.gitignore`, `.gitattributes`, `catalog/` or `lab/seed/` really run — a test that always skips asserts nothing — a larger copy for each run. Task 2 built it this way.
31. Ruling: implementers may run `W/run-tests.sh` against the PXE VM under `live-rules.md`, and never touch a lab host — Tasks 3 to 6 need the PXE VM's tools container and PyYAML, and that file carries the ssh and secret rules — a slip costs a blocked ssh login or a leaked value.
32. Ruling: `known_values.py` prints paths relative to the folder it scans, and `scan.sh` adds the target's path from the lab copy root. A bundle finding reads `<bundle>:object <sha>: known-value <name>`. `SCAN_SECRETS` is a host path, and `scan.sh` passes its `/work/...` form to the container — the tests and the interface disagreed, and the container sees only `/work` — none known.
33. Ruling: the CLI is `check <work> --repo <root>` — the check reads repo files, and the spec said only `check <work>` — none known.
34. Ruling: `snap_left_out` (default `{deploy_keys: 0, webhooks: 0}`, the probe's counts) goes into `meta.json` as `left_out`, and the README reads it — the "Left out" section needs counts, and nothing wrote them — a lab with deploy keys needs the var set.
35. Ruling: the bundle and tar steps use absolute paths under `snap_work` — `git -C <bare>` would put a relative name inside the bare clone — none known.
36. Ruling: the secrets rule reads "never kept on disk, and never in `out/` or `tmp/`", not "never touch disk" — Ansible writes a task's arguments to a temp file inside the `--rm` container for a moment — the scan still covers `out/`.
37. Ruling: `test_clean_strips_timestamp_prefix` is required — the probe found the prefix on every trace line — none known.
38. Ruling: unit tests run on Python 3.12 (acquire-tools) while the live helper runs on 3.14 (tools container) — both have `data_filter` and PyYAML — Task 7's live runs are the check, and the controller may run the `helpers` target once in the tools container.
39. Ruling: S1 owns `lab/README.md` step 30, and S2 adds step 31 after it — both stories edit the same docs, and a merge clash is likely — the controller tells S2's controller.
40. Ruling: the clone header is `Authorization: Basic base64(oauth2:<token>)` in `GIT_CONFIG_*` variables, and the scan treats its base64 form as a secret shape — the probe found that git over HTTP ignores a `PRIVATE-TOKEN` header — none known.
41. Ruling: S1's live runs (Task 7) never overlap S2's proof run (S2 Task 10), and S1 runs first — S2's proof makes pipelines that look like drift — S2 waits for S1's runs.

## Review Focus

The inputs and conditions the spec implies, and the test that pins each one.

1. **A value through a sensitive kind.** Task 4, `test_pick_never_keeps_values` feeds a fake value into every sensitive kind.
2. **A sensitive path planned as plain.** Task 5, `test_sensitive_paths_marked`.
3. **A sensitive answer written to disk.** Task 6, `test_sensitive_reads_have_no_dest` and `test_sensitive_tasks_are_no_log`.
4. **A token in a URL, argument or log.** Task 6, `test_no_token_in_url` and `test_clone_uses_header_not_url`.
5. **A write hidden in the playbook.** Task 6, `test_play_is_read_only` and `test_fetch_is_read_only`.
6. **A secret in a job log.** Task 4, `test_redact_each_shape` and `test_redact_counts`.
7. **A zip member that leaves the folder.** Task 4, `test_records_refuse_zip_slip` and `test_records_refuse_symlink`.
8. **A partial list taken as whole.** Task 5, `test_full_page_is_fault`. The one stated limit that is allowed to fill, `jobs.json`, is pinned by `test_limited_lists_are_not_fault`.
9. **A moved branch mid-run.** Task 5, `test_branch_moved_is_fault`.
10. **A stale or failed nightly.** Task 5, `test_nightly_failed_is_fault` and `test_nightly_stale_is_fault`.
11. **A scan that prints a value.** Task 3, `test_finding_prints_no_value` and `test_scan.sh`'s value check.
12. **A secret only in old history.** Task 3, `test_bundle_objects_scanned` and `test_scan.sh`'s bundle case.
13. **Run-to-run noise.** Task 5, `test_render_is_stable` and `test_compare_ignores_run_fields`.

## File Structure

- `lab/tools/secret_scan/scan.sh` (new): the entry point S1 and S2 share.
- `lab/tools/secret_scan/known_values.py` (new): the known-values check.
- `lab/tools/secret_scan/gitleaks.toml` (new), `finding.tmpl` (new), `README.md` (new).
- `lab/tools/secret_scan/tests/test_known_values.py` (new), `tests/test_scan.sh` (new).
- `lab/playbooks/files/gitlab_snapshot.py` (new): the helper.
- `lab/playbooks/files/tests/snapfix.py` (new): builds a work folder from fixtures in a temp folder.
- `lab/playbooks/files/tests/fixtures/gitlab_snap/` (new): one real, trimmed answer of each plain kind, from the probe.
- `lab/playbooks/files/tests/test_gitlab_snap_pick.py`, `test_gitlab_snap_logs.py`, `test_gitlab_snap_records.py`, `test_gitlab_snap_plan.py`, `test_gitlab_snap_render.py`, `test_gitlab_snap_play.py` (all new).
- `lab/playbooks/gitlab_snapshot.yml`, `lab/playbooks/tasks/gitlab_snap_host.yml`, `lab/playbooks/tasks/gitlab_snap_fetch.yml` (new).
- `.gitignore`, `.gitattributes` (modified).
- `snapshots/README.md` and `snapshots/<date>/gitlab/` (new, Tasks 7 and 8).
- Record: `docs/as-built/05-lab-and-operations.md`, `docs/as-built/README.md`, `lab/README.md`, `cross-enclave-architecture.md`.

### The work folder (shared by Tasks 4 to 6)

Every path is relative to `snap_work`. `tmp/` is removed in `always:` unless `snap_keep_raw=true`.

| Path | What | Written by |
|---|---|---|
| `meta.json` | `{snap_date, started_at, hosts: {<host>: {api, url, group, expected: [...]}}, limits: {...}, left_out: {deploy_keys, webhooks}}` | the play, first |
| `tmp/raw/<host>/<save>` | each plain answer, byte for byte; `<save>.status` holds the HTTP status | `gitlab_snap_fetch.yml` |
| `tmp/picked/<host>/<save>` | each sensitive answer, allow-listed, as JSON; `<save>.status` beside it | `pick-batch` |
| `tmp/git/<host>/<p>.git/` | the bare clone | the play |
| `tmp/git/<host>/<p>.bundle`, `<p>.tar` | the bundle, and `git archive` of the default branch | the play |
| `tmp/git/<host>/<p>.refs.txt` | `git for-each-ref --format='%(refname)%09%(objectname)' refs/heads refs/tags` | the play |
| `tmp/git/<host>/<p>.head.txt` | `git symbolic-ref HEAD` | the play |
| `tmp/git/<host>/<p>.people.txt` | `git log --all --format='%an%x09%ae%x09%cn%x09%ce'` | the play |
| `out/snapshots/<date>/gitlab/` | the snapshot, as in the spec's layout | `render` |

### The reads (shared by Tasks 4 to 6)

`N` is the project id and `<name>` its path name, from `projects.json`. The group is `supply-chain`. All paths are under `<api>` = `https://<ansible_host>/api/v4`. "S" marks a sensitive read. "M" marks `missing_ok` (a 403 or 404 is saved as a status, not a failure).

| Stage | Save | Path | Kind |
|---|---|---|---|
| base | `version.json` | `version` | version |
| base | `projects.json` | `projects?per_page=100&simple=true&order_by=id&sort=asc` | project list |
| base | `runners.json` | `runners/all?per_page=100` | runner list |
| base | `users.json` | `users?per_page=100&order_by=id&sort=asc` | user |
| base | `tokens.json` S | `personal_access_tokens?per_page=100` | token |
| base | `instance-variables.json` S | `admin/ci/variables?per_page=100` | variable |
| base | `group.json` S | `groups/supply-chain?with_projects=false` | group |
| base | `group-members.json` | `groups/supply-chain/members?per_page=100` | member |
| base | `group-variables.json` S | `groups/supply-chain/variables?per_page=100` | variable |
| base | `group-access-tokens.json` S | `groups/supply-chain/access_tokens?per_page=100` | token |
| projects | `p/<name>/project.json` S | `projects/N` | project |
| projects | `p/<name>/protected-branches.json` | `projects/N/protected_branches?per_page=100` | protected branch |
| projects | `p/<name>/protected-tags.json` | `projects/N/protected_tags?per_page=100` | protected tag |
| projects | `p/<name>/approvals.json` M | `projects/N/approvals` | approvals |
| projects | `p/<name>/approval-rules.json` M | `projects/N/approval_rules?per_page=100` | approvals |
| projects | `p/<name>/variables.json` S | `projects/N/variables?per_page=100` | variable |
| projects | `p/<name>/schedules.json` | `projects/N/pipeline_schedules?per_page=100` | schedule list |
| projects | `p/<name>/members.json` | `projects/N/members?per_page=100` | member |
| projects | `p/<name>/access-tokens.json` S | `projects/N/access_tokens?per_page=100` | token |
| projects | `p/<name>/job-token-scope.json` | `projects/N/job_token_scope` | job token scope |
| projects | `p/<name>/job-token-allowlist.json` | `projects/N/job_token_scope/allowlist?per_page=100` | allowlist |
| projects | `p/<name>/job-token-groups-allowlist.json` M | `projects/N/job_token_scope/groups_allowlist?per_page=100` | allowlist |
| projects | `p/<name>/environments.json` | `projects/N/environments?per_page=100` | environment |
| detail | `p/<name>/branch-head.json` | `projects/N/repository/branches/<default, URL-encoded>` | branch head |
| detail | `p/<name>/schedule-<id>.json` S | `projects/N/pipeline_schedules/<id>` | schedule |
| detail | `runner-<id>.json` S | `runners/<id>` | runner |
| detail | `p/<name>/mrs.json` | `projects/N/merge_requests?state=merged&order_by=merged_at&sort=desc&per_page=<snap_mr_limit>` | MR |
| detail | `p/<name>/pipelines.json` | `projects/N/pipelines?order_by=id&sort=desc&per_page=<snap_pipeline_limit>` | pipeline |
| detail | `p/<name>/jobs.json` | `projects/N/jobs?scope%5B%5D=success&scope%5B%5D=failed&per_page=<snap_jobs_limit>` | job |
| activity | `p/<name>/mr-<iid>-notes.json` | `projects/N/merge_requests/<iid>/notes?order_by=created_at&sort=asc&per_page=100` | note |
| activity | `p/<name>/mr-<iid>-approvals.json` M | `projects/N/merge_requests/<iid>/approvals` | MR approvals |
| activity | `p/<name>/pipeline-<id>-jobs.json` | `projects/N/pipelines/<id>/jobs?per_page=100` | job |
| activity | `p/<name>/pipeline-<id>-bridges.json` | `projects/N/pipelines/<id>/bridges?per_page=100` | job |
| activity | `p/<name>/log-<job id>.txt` | `projects/N/jobs/<job id>/trace` | log (text) |
| records | `p/acquire/nightly-pipeline.json` | `projects/N/pipelines/<last_pipeline.id of the "acquire (nightly)" schedule>` | pipeline |
| records | `p/acquire/nightly-jobs.json` | `projects/N/pipelines/<that id>/jobs?per_page=100` | job |
| artifacts | `p/acquire/artifacts-<job id>.zip` M | `projects/N/jobs/<job id>/artifacts`, for each job named `acquire-*` | zip (binary) |

- The `mrs.json`, `pipelines.json` and `jobs.json` limits are a choice, not a page. `jobs.json` takes the newest `snap_jobs_limit` (100) and a full answer is not a `Fault` (Ruling 23). Every other list asks for 100, and 100 items back is a `Fault`.
- `project list`, `runner list` and `schedule list` are planning-only kinds (Ruling 26).
- `records` and `artifacts` plan nothing on a host with no `acquire` project.
- Task 1 confirms `order_by=merged_at` works on 19.6.1. If not, use `order_by=updated_at` and sort by `merged_at` in the helper.

### Which repo files built each project (the README's BUILT_BY map)

Every host also names `lab/playbooks/gitlab.yml`, `lab/inventory/group_vars/gitlab_servers.yml` and `lab/inventory/host_vars/<host>.yml`.

| Host / project | Files |
|---|---|
| vet-git01/catalog | `catalog/`, `lab/seed/catalog/`, `lab/playbooks/gitlab_seed.yml` |
| vet-git01/manifests | `lab/seed/manifests/`, `lab/playbooks/gitlab_seed.yml` |
| vet-git01/bundles | `lab/playbooks/intake_job.yml`, `lab/playbooks/vetting_job.yml`, `lab/playbooks/release_job.yml` |
| vet-git01/intake | `lab/seed/intake/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/intake_job.yml` |
| vet-git01/vetting | `lab/seed/vetting/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/vetting_job.yml` |
| vet-git01/promotions | `lab/playbooks/promotion_job.yml` |
| vet-git01/release | `lab/seed/release/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/release_job.yml`, `lab/playbooks/bundle_job.yml`, `lab/playbooks/media_job.yml` |
| dmz-git01/catalog | `catalog/`, `lab/seed/dmz-catalog/`, `lab/playbooks/gitlab_seed.yml` |
| dmz-git01/acquire | `lab/seed/dmz-acquire/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/acquire_runner.yml`, `lab/playbooks/acquire_pull_secret.yml`, `lab/playbooks/intake_credential.yml` |

### Task 1: Probe the facts (controller, LIVE, read-only)

**Status: done (2026-11-30).** A Sonnet subagent ran Steps 1 to 7 under `live-rules.md`. The facts are in `W/probe/facts.md`, and the summary is the "Task 1 probe" section of `W/progress.md`. Step 8 below is still to do. Changes as built:
- `lab/vendor/` is git-ignored, so `lab/fetch-roles.sh` ran in the worktree before the lab copy was made.
- The probe scripts live in `~/pc-f1-s1-lab/probe/`, because the tools container mounts only `~/pc-f1-s1-lab`, as `/work`.
- The API probe is a Python script (urllib, GET only, in the tools container), not an Ansible play.
- Git over HTTP ignores a `PRIVATE-TOKEN` header, so the clone probe used `Authorization: Basic base64(oauth2:<token>)` in `GIT_CONFIG_*` (Ruling 40).
- The one stop: the `jobs` read is a full page of 100 on three lists (Ruling 23). Nothing else stopped.

**Window:** not 01:40 to 02:35 UTC. Reads only, so the quiet windows don't block it. Allow 45 minutes.

**Files:**
- Create: `W/probe/` (git-excluded): `facts.md`, `samples/`, and the probe scripts.
- On the PXE VM: `~/pc-f1-s1-probe/` for the throwaway play and scripts.

- [x] **Step 1: Secret file shapes.** Write `W/probe/secret_shapes.py`. It lists each file in `/bootc/lab/.lab-secrets`, and prints only its name, size, class and trimmed length. Classes: `public` (`*.pub`, `*.crt`, `known_hosts*`), `pem`, `json`, `one-line`, `other`. It never prints content. Run it with `lab/run-tools.sh python3 -I <path>` from `~/pc-f1-s1-lab`. Save the output to `W/probe/facts.md`.
  - **Stop and report** if any private file is `other`, or trims to under 12 characters. Task 3 then needs a new shape or a by-hand rule.
- [x] **Step 2: The gitleaks image.** On the PXE VM: `podman pull ghcr.io/gitleaks/gitleaks:v8.30.1`, then `podman image inspect --format '{{.Digest}}' ghcr.io/gitleaks/gitleaks:v8.30.1`. Then `podman run --rm --network none --entrypoint sh ghcr.io/gitleaks/gitleaks:v8.30.1@<digest> -c 'gitleaks version; git --version; id -u'`. Record the digest and all three outputs.
  - **Stop and report** if git is missing from the image. Task 3 then scans bundles by cloning them in the tools container first.
- [x] **Step 3: The two images.** Record `python3 --version`, PyYAML's version, `hasattr(tarfile, "data_filter")`, `git --version` and `ansible --version` in the tools container (`lab/run-tools.sh ...`). Record `python3 --version`, PyYAML's version and whether `git` exists in `10.77.0.10:5000/bootstrap/acquire-tools:inputs-6a3a00ab0cde`.
- [x] **Step 4: API counts.** Write a throwaway play in `~/pc-f1-s1-probe/` (every task that sends the token is `no_log: true`). For each host, record to `facts.md`:
  - the project paths and ids, and whether they are exactly the nine expected;
  - the `X-Total` header (or the item count) of every list read in the reads table, except the sensitive ones;
  - for sensitive lists, the item count only, computed in a `no_log` task;
  - the status of `approvals`, `approval_rules`, `job_token_scope/groups_allowlist` and one `merge_requests/<iid>/approvals`;
  - whether `order_by=merged_at` sorts merged MRs newest first;
  - the key names (never values) of one project object, the group object, one runner detail and one schedule detail, and which key names contain `token` or `secret`;
  - the deploy key and webhook counts per project, for the README's left-out list;
  - acquire's schedules: description, id, active, and the nightly's `last_pipeline` id and status; that pipeline's `finished_at`, and its jobs' names and artifact sizes;
  - the largest trace size per project, and whether trace lines start with a timestamp prefix (from the first 3 lines of one trace, after the grep in Step 6);
  - the names and emails from `projects/N/repository/contributors` per project.
  - **Stop and report** if any list returns 100 items, or if the nightly's last pipeline is not `success`.
- [x] **Step 5: The header clone.** Write `~/pc-f1-s1-probe/clone_probe.sh`, run in the tools container. It reads each host's token file into a variable, builds the header in the `GIT_CONFIG_*` environment, and bare-clones all nine projects into `~/pc-f1-s1-probe/clones/`. It never echoes the token, and runs with `set +x`. Then record:
  - `git -C <clone> config --list | grep -ci -e extraheader -e authorization -e glpat` per clone (expected `0`);
  - `du -sh` per clone and in total;
  - any tree entry of mode `120000` (symlink) or `160000` (submodule), from `git ls-tree -r` on every branch;
  - the longest tree path, and any name Windows can't hold (`<>:"|?*`, a trailing dot or space, or a reserved name such as `CON`);
  - each default branch, from `git symbolic-ref HEAD`;
  - the `git log --all` names and emails, deduplicated.
  - Then remove `~/pc-f1-s1-probe/clones/`. It holds only this probe's own clones.
  - **Stop and report** if a clone's config holds a header, or if there is a symlink, submodule or bad name.
- [x] **Step 6: Samples.** Save one real answer of each plain kind to `W/probe/samples/<kind>.json`, using the save names from the reads table. Save one trace as `samples/log.txt`, and the nightly's smallest `acquire-*` artifacts zip as `samples/artifacts.zip`. Then run `grep -rlaiE 'glpat-|glrt-|gldt-|private-token|authorization|password|PRIVATE KEY' W/probe/samples/`. Expected: nothing. If a file matches, delete that sample and take a different one.
- [x] **Step 7: Ledger.** Write the main facts to `W/progress.md`: the gitleaks digest, the nine projects, the largest counts, the CE statuses, the nightly's id and age, the sizes, the people list, and any stop.
- [ ] **Step 8: Addendum (controller, LIVE read-only, before Task 4 starts).** The pre-flight scan found two facts the probe missed. Add them to `W/probe/facts.md`:
  - the member names and sizes (never content) of the artifacts zip of each of the six `acquire-*` jobs in the nightly. Task 4's record tests then match real artifacts (Ruling 25);
  - the dotfiles (`.gitattributes`, `.gitignore`) inside each project's default-branch tree, from `git ls-tree -r --name-only` on one throwaway clone per project, made as in Step 5 and then removed (Ruling 28).

### Task 2: The test runner and the lab copy (controller, PXE VM only)

**Status: done (2026-11-30).** The runner is `W/run-tests.sh`. The baseline was 579 helper tests passing, with `scanpy`, `scan` and `syntax` skipping until their files exist. The lab copy `~/pc-f1-s1-lab` exists; it needed `lab/fetch-roles.sh` first. As built, the `helpers` target tars the whole tree except `lab/vendor`, since older tests read `lab/seed`, `catalog` and the docs (Ruling 30). Details: `W/probe/facts.md` (Step 3, the two images) and the "Task 1 probe" section of `W/progress.md`.

**Window:** any time. This touches only the PXE VM.

**Files:**
- Create: `W/run-tests.sh` (git-excluded).

**Interfaces:**
- `bash W/run-tests.sh [helpers|scanpy|scan|syntax|all]`. `PATTERN` picks one test file. `VERBOSE=1` adds `-v`.

- [x] **Step 1: The runner.** Copy `C:/Users/joe/Documents/claude-code/asc-147-p1-f5-s2-ocp-approved/.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/run-tests.sh`. Change:
  - `WT` to this worktree, and `TD=186-snap-test-$$-$RANDOM`.
  - `helpers`: tar `lab/playbooks lab/inventory` to `~/$TD`. (As built: the whole tree except `lab/vendor`; Ruling 30.) Run `python3 -m unittest discover -s tests -p "${PATTERN:-test*.py}"` in the acquire-tools image, at `/t/lab/playbooks/files`, with `--network none`.
  - A shared `sync` step for the other targets. It tars `lab/playbooks lab/inventory lab/tools` over `~/pc-f1-s1-lab/lab/` on the PXE VM, after `rm -rf` of those three folders there.
  - `scanpy`: `cd ~/pc-f1-s1-lab && lab/run-tools.sh python3 -m unittest discover -s lab/tools/secret_scan/tests -p "${PATTERN:-test*.py}"`.
  - `scan`: `cd ~/pc-f1-s1-lab && bash lab/tools/secret_scan/tests/test_scan.sh`.
  - `syntax`: `cd ~/pc-f1-s1-lab && lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/gitlab_snapshot.yml`.
  - Each target skips with a message while its files are missing.
- [x] **Step 2: The lab copy.** Copy this worktree to `~/pc-f1-s1-lab` with README step 2, which replaces `lab/` and `catalog/`.
- [x] **Step 3: Run it.** `bash W/run-tests.sh all`. Expected: the existing helper tests PASS, and the other three targets say they skipped.

### Task 3: The shared secret scan (implementer)

**Files:**
- Create: `lab/tools/secret_scan/scan.sh`, `known_values.py`, `gitleaks.toml`, `finding.tmpl`, `README.md`.
- Create: `lab/tools/secret_scan/tests/test_known_values.py`, `lab/tools/secret_scan/tests/test_scan.sh`.

**Interfaces:**
- `scan.sh <dir>`. Exit 0 prints `SCAN CLEAN`. Exit 1 prints one line per finding, then `SCAN FOUND <n>`. Exit 2 prints `SCAN ERROR <why>`.
  - Finding lines, with every path from the lab copy root: `<path>:<line>: gitleaks <rule id>`, `<bundle path>@<commit 12>:<file>:<line>: gitleaks <rule id>`, `<path>:<line>: known-value <secret file name>`, or, for an object in a bundle, `<bundle path>:object <sha>: known-value <secret file name>`.
  - `known_values.py` alone prints paths relative to the folder it scans, such as `x/a.txt:3`. `scan.sh` adds the target's path from the root (Ruling 32).
  - `GITLEAKS_IMAGE` at the top: `ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:b109bc5f8f76a38196a3e413704fc5b9e3c32360bce4e4b603bd6f45b3721dbb`. The probe measured it; it is in `W/progress.md`. The image holds git 2.49.1 and runs as uid 0.
  - `SCAN_SECRETS` overrides the secrets folder, for tests. It is a host path, and it must also be inside the lab copy. `scan.sh` passes its `/work/...` form to `known_values.py`. Default `/bootc/lab/.lab-secrets`.
- `known_values.py --from <folder> <scan dir>`, where `--from` names the secrets folder. Same exit codes. Standard library only. It may run `git` as a subprocess, for bundles only.

- [ ] **Step 1: Failing tests** in `test_known_values.py`. Each test builds a fake secrets folder and a fake snapshot folder in a temp folder, with values from `secrets.token_urlsafe`.
  - `test_clean_exit_0`.
  - `test_finds_token_value`: a `gitlab-api-token` file, and a snapshot line holding `glpat-` plus the value, on line 3. Expected: exit 1 and `x/a.txt:3: known-value gitlab-api-token`.
  - `test_finding_prints_no_value`: in every finding test, stdout and stderr hold no value, and no base64 form of one.
  - `test_finds_base64_forms`: the base64 of the value, and the base64 of `oauth2:` plus the `glpat-` form.
  - `test_finds_url_encoded_form`: a password with `+` and `/`, written URL-encoded.
  - `test_finds_pem_body_line`: a fake PEM, armor built by joining parts, with random 64-character base64 body lines.
  - `test_json_secret_keys_only`: a fake registry auth JSON. A snapshot naming its registry host finds nothing. The `auth` value finds it. The password half of the decoded `auth` finds it.
  - `test_public_files_skipped`: content from `x.pub`, `x.crt` and `known_hosts_windows` finds nothing.
  - `test_short_value_exit_2`: a 10-character value. Expected: exit 2, naming the file, not the value.
  - `test_unknown_shape_exit_2`: a three-line file that is neither PEM nor JSON.
  - `test_binary_file_scanned`: the value inside a zip's stored bytes.
  - `test_bundle_objects_scanned`: a repo with the value in its first commit, deleted in its second. Bundle it. Expected: exit 1, `x.bundle:object <sha>: known-value <name>`. The tools container has no git identity, so every `git commit` in the test sets `-c user.name=t -c user.email=t@t.invalid`.
  - `test_reads_only`: the two folders' file lists and sha256s are the same after a scan.
- [ ] **Step 2:** `bash W/run-tests.sh scanpy`. Expected: FAIL.
- [ ] **Step 3: Implement `known_values.py`.** The values come from the spec's "Values per file" and "Extra forms". Search bytes with `bytes.find`, line by line, so a finding has a line number. For a bundle, `git clone --bare --quiet` it into a `tempfile.TemporaryDirectory`, then read `git cat-file --batch-all-objects --batch`.
- [ ] **Step 4:** `bash W/run-tests.sh scanpy`. Expected: PASS.
- [ ] **Step 5: `scan.sh`, `gitleaks.toml` and `finding.tmpl`.**
  - `set -u`. The lab copy root is three folders above `scan.sh`. Resolve the target with `realpath -e`. Exit 2 if it isn't a folder inside the root.
  - gitleaks `dir`: `podman run --rm --network none -v <target>:/scan:ro,z -v <scan.sh folder>:/cfg:ro,z -v <mktemp folder>:/out:z <image> dir /scan --config /cfg/gitleaks.toml --redact --no-banner --report-format template --report-template /cfg/finding.tmpl --report-path /out/dir.txt --exit-code 1`. Rewrite `/scan/` to the target's path from the root.
  - Each `*.bundle`: the same mounts, with `--entrypoint sh` and `-c 'git clone --bare --quiet "/scan/$1" /tmp/b && gitleaks git /tmp/b ...same flags, report /out/<n>.txt'`.
  - Known values: run `"$root/lab/run-tools.sh" python3 -I /work/lab/tools/secret_scan/known_values.py`. Pass `--from` with the `/work/...` form of `SCAN_SECRETS` if set, else `/bootc/lab/.lab-secrets`. Pass the target as `/work/<target from root>`. Prefix each output line's path with the target's path from the root.
  - A gitleaks exit other than 0 or 1 is exit 2, printing only gitleaks' last 5 stderr lines (it ran with `--redact`). Any part at 2 gives 2. Else any finding gives 1.
  - Remove the temp folder in a `trap ... EXIT`.
  - `finding.tmpl` prints `{{ .File }}:{{ .StartLine }}: {{ .RuleID }}`, plus the first 12 characters of `.Commit` when set. Nothing else.
  - `gitleaks.toml`: `[extend] useDefault = true`. One allow-list regex for a whole 64-character lowercase hex value, since sha256 values fill the records. No path entries yet; Task 7 adds any reviewed pair, with a comment.
- [ ] **Step 6: `test_scan.sh`.** It makes `T=$(mktemp -d "$root/.scan-test.XXXXXX")` and removes it in a trap. Cases, each checking the exit code and output:
  - a clean folder: exit 0, `SCAN CLEAN`;
  - a file with a GitLab-token-shaped string built at run time (`glpat-` plus 20 random letters and digits): exit 1, a `gitleaks` line, and the string absent from the output;
  - a fake secrets folder at `$T/secrets`, and its value in `$T/snap`, with `SCAN_SECRETS` set: exit 1, a `known-value` line, and the value absent;
  - a bundle whose first commit holds the token-shaped string: exit 1, a line with `@`;
  - a folder from `mktemp -d` in `/tmp`: exit 2.
  - It prints `TEST_SCAN OK` at the end.
- [ ] **Step 7:** `bash W/run-tests.sh scan`. Expected: `TEST_SCAN OK`.
- [ ] **Step 8: `README.md`.** What the scan checks, the run command, the exit codes, how to read a finding without printing it, and how to add a reviewed allow-list entry. Say that S2 (#187) uses it too.
- [ ] **Step 9: Commit** `feat(lab): shared secret scan for lab snapshots (#186)`.

### Task 4: Helper picks, logs and records (implementer)

**Files:**
- Create: `lab/playbooks/files/gitlab_snapshot.py`, `lab/playbooks/files/tests/test_gitlab_snap_pick.py`, `test_gitlab_snap_logs.py`, `test_gitlab_snap_records.py`.

**Interfaces:**
- `class Fault(Exception)`. `main()` turns it into exit 2 with `FAULT <message>`. A message never holds a value from an answer.
- `KINDS`: a dict from kind name to its fields and sort key, exactly as the spec's appendix. That includes three planning-only kinds, `project list`, `runner list` and `schedule list`, which keep ids and names and are never rendered (Ruling 26). `pick(kind, obj)` returns only those fields. A list answer gives a sorted list.
- `SAVE_KINDS`: an ordered list of `(regex, kind, sensitive)` over the save names in the reads table. `kind_for(save)` raises `Fault` for an unknown save.
- `pick_batch(work, host, items)`: for each `{save, status, json}`, it writes `tmp/picked/<host>/<save>` (the picked JSON) and `<save>.status`. It makes the folders it writes into. CLI `pick-batch <work> <host>` reads the bare list `[{save, status, json}]` from stdin and prints only the save names it wrote.
- `clean_trace(data: bytes) -> str`, `redact(text) -> (text, count)`, `cut(text, head, tail) -> (text, total, kept)`.
- `extract_records(zip_path, dest_dir, max_bytes=20_000_000) -> list` and `verify_sums(dest_dir) -> int`.
  - `verify_sums` checks each `SHA256SUMS` line whose file is in `dest_dir` and returns how many it checked. A mismatch is a `Fault`. A missing `SHA256SUMS`, or a line for a file that is not in the extract, is skipped (Ruling 25).
  - The line format is `<sha256>  <path>`, two spaces, one per line, as `sha256sums()` writes it in `lab/seed/dmz-acquire/bin/drop.py`.

- [ ] **Step 1: Failing tests, picks** (`test_gitlab_snap_pick.py`):
  - `test_pick_keeps_only_listed_fields`, for each kind, with a fixture from `fixtures/gitlab_snap/` for each plain kind.
  - `test_pick_never_keeps_values`: for each sensitive kind, build an object with every listed field, plus `value`, `token`, `runners_token` and a nested `variables[].value`, each holding a fresh `secrets.token_urlsafe(24)`. Dump `pick()`'s result as JSON. No planted value appears.
  - `test_missing_field_is_absent_not_error`.
  - `test_lists_sorted_by_kind_key`.
  - `test_unknown_save_is_fault`.
  - `test_pick_batch_writes_picked_and_status`, and writes nothing under `tmp/raw/`.
  - `test_pick_batch_makes_folders`: a save such as `p/x/project.json` works in an empty work folder.
  - `test_planning_kinds_keep_ids_and_names`: the three planning-only kinds.
  - `test_schedule_keeps_last_pipeline_id_in_picked`.
- [ ] **Step 2: Failing tests, logs** (`test_gitlab_snap_logs.py`):
  - `test_clean_strips_ansi_sections_and_cr`: a trace with colour codes, GitLab `section_start` and `section_end` markers, and carriage-return progress lines.
  - `test_clean_strips_timestamp_prefix`, required (Ruling 37). Each trace line starts with `<ISO timestamp> <hex> <flag> ` plus ANSI codes. Use the shape in `W/probe/samples/log.txt`.
  - `test_redact_each_shape`, built at run time. None of these survives:
    - each GitLab token prefix (`glpat`, `glrt`, `glcbt`, `gldt`, `glptt`, `glft`, `glimt`, `glagent`, `gloas`, `glsoat`) plus 20 characters, and `GR1348941` plus 20 characters;
    - URL user info, and `PRIVATE-TOKEN`, `JOB-TOKEN`, `Authorization` and `Proxy-Authorization` header values;
    - a PEM private key block;
    - a key-equals-value pair whose key is password, passwd, secret or token.
  - `test_redact_keeps_ordinary_text`: sha256 values, image digests, URLs without user info, and `[MASKED]` stay as they are.
  - `test_redact_counts`: the count equals the number planted.
  - `test_cut_keeps_head_and_tail_with_marker`, and `test_cut_short_log_unchanged`.
- [ ] **Step 3: Failing tests, records** (`test_gitlab_snap_records.py`), with zips built in the test:
  - `test_records_keeps_only_record_files`: members under `records/`, plus `part-*.json`, `pins-*.json` and `SHA256SUMS`, byte for byte. Others are skipped.
  - `test_records_refuse_zip_slip`: a member named with `..`, a leading `/`, or a backslash.
  - `test_records_refuse_symlink`: a member whose mode marks a link.
  - `test_records_size_cap`.
  - `test_verify_sums_ok` and `test_verify_sums_mismatch_is_fault`.
  - `test_verify_sums_skips_absent_files`: a line for a file that is not in the extract is skipped.
  - `test_verify_sums_missing_file_ok`: no `SHA256SUMS` at all is fine.
  - Build the sums in the `drop.py` format. The sample zip in `W/probe/samples/artifacts.zip` holds no `SHA256SUMS`, so it can't give the format.
- [ ] **Step 4:** `PATTERN='test_gitlab_snap_*.py' bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 5: Implement.** Copy fixtures from `W/probe/samples/` into `fixtures/gitlab_snap/`, trimmed to 3 items per list. Grep them as in Task 1 Step 6 before saving. Build regexes for key shapes by joining parts, so the source holds no whole secret-like string.
- [ ] **Step 6:** `bash W/run-tests.sh helpers`. Expected: PASS, with the older tests too.
- [ ] **Step 7: Commit** `feat(lab): snapshot helper picks, log redaction and records (#186)`.

### Task 5: Helper planner, render, check, people and compare (implementer)

**Files:**
- Modify: `lab/playbooks/files/gitlab_snapshot.py`.
- Create: `lab/playbooks/files/tests/snapfix.py`, `test_gitlab_snap_plan.py`, `test_gitlab_snap_render.py`.

**Interfaces:**
- `STAGES = ("base", "projects", "detail", "activity", "records", "artifacts")`.
- `reads(work, host, stage) -> list` of `{save, path, sensitive, missing_ok, kind}`, exactly as the reads table. It reads saved answers from both `tmp/raw/` and `tmp/picked/`. A full `jobs.json` is not a Fault (Ruling 23).
- `plan_git(work, host) -> list` of `{project, url, default_branch}`. `url` is `<meta url>/supply-chain/<name>.git`, never with user info.
- `render(work, date)`, `check(work, repo_root) -> int`, `people(work)`, `compare(out_a, out_b) -> int`.
- CLI: `reads`, `pick-batch`, `plan-git`, `render <work> --date <date>`, `check <work> --repo <root>`, `people`, `compare` (Ruling 33).
- `snapfix.make_work(tmp, **edits)` builds a full work folder for both hosts from the fixtures. It includes a tiny git bundle, tar, refs, head and people file, made with Python only. It also writes the picked JSON for the sensitive saves itself, built by hand from each kind's fields, because the probe kept no sensitive sample.

- [ ] **Step 1: Failing tests, planner** (`test_gitlab_snap_plan.py`):
  - `test_base_reads_match_table`, and the same for each later stage, from a `snapfix` work folder.
  - `test_sensitive_paths_marked`: a read is sensitive if and only if its path matches `variables`, `access_tokens`, `personal_access_tokens`, `^groups/[^/?]+(\?|$)`, `^projects/\d+$`, `^runners/\d+$` or `pipeline_schedules/\d+$`.
  - `test_projects_must_match_expected`: one extra and one missing project, each a `Fault` naming the project.
  - `test_full_page_is_fault`: 100 items in `runners.json`.
  - `test_limited_lists_are_not_fault`: 30 MRs, 10 pipelines and a full 100-item `jobs.json`.
  - `test_one_log_per_job_name`: the newest success, else the newest failure.
  - `test_records_only_for_acquire`.
  - `test_nightly_failed_is_fault` and `test_nightly_stale_is_fault`. The age uses `meta.json`'s `started_at` and `snap_records_max_age_h`, never the clock.
  - `test_nightly_schedule_missing_is_fault`.
  - `test_plan_git_url_has_no_userinfo`.
  - `test_save_paths_stay_in_folder`: no save holds `..` or starts with `/`.
- [ ] **Step 2: Failing tests, render and the rest** (`test_gitlab_snap_render.py`):
  - `test_layout`: every file in the spec's layout exists for all nine projects.
  - `test_tree_matches_tar`: the same paths and sha256s.
  - `test_branch_moved_is_fault`: `refs.txt`'s default branch differs from `branch-head.json`.
  - `test_bad_paths_are_fault`: a symlink in the tar, a name with `:`, a name `CON`, and a path over 200 characters from the repo root, counting the `snapshots/<date>/gitlab/<host>/<project>/tree/` prefix (Ruling 24).
  - `test_yaml_sorted_and_headed`: each YAML parses, starts with the static header comment, and has sorted keys. Multi-line strings use block style.
  - `test_volatile_fields_dropped`: `contacted_at`, `ip_address`, `online`, `status` on runners, `last_activity_at`, and `next_run_at`.
  - `test_no_raw_json_in_out`: no `.json` file outside `tree/` and `records/`.
  - `test_render_is_stable`: two renders of the same work folder give the same bytes, except `snapshot.yaml` and `SHA256SUMS`.
  - `test_readme_built_by`: the README holds the BUILT_BY map above. Every path in it exists under a given repo root. It fails, never skips, when the root's files are missing (Ruling 30).
  - `test_sha256sums_cover_all_files`.
  - `test_check_ok_and_fail`: exit 0 on a good render. Exit 1 on a file over 50 MB (made sparse), a total over 40 MB, or a missing project.
  - `test_people_lists_names_and_emails`, from `people.txt` and the members and users YAML.
  - `test_compare_same`, `test_compare_ignores_run_fields` (`started_at`, `finished_at`, `age_hours`, `SHA256SUMS`, bundle bytes when `refs.yaml` matches), and `test_compare_lists_each_difference`.
- [ ] **Step 3:** `PATTERN='test_gitlab_snap_*.py' bash W/run-tests.sh helpers`. Expected: the new tests FAIL.
- [ ] **Step 4: Implement.**
  - YAML: `yaml.safe_dump(data, sort_keys=True, default_flow_style=False, allow_unicode=True, width=100)`, with a representer that uses block style for strings with a newline.
  - The header line: `# <what this file is>. Made by lab/playbooks/gitlab_snapshot.yml (PC-F1-S1, #186). Do not edit.`
  - Log names: the job name with anything outside `A-Za-z0-9._-` turned into `-`. Add `-<job id>` on a clash.
  - `README.md` sections: What this is; How it was made (the run command); What each file is; What was left out, and why; Which repo files built each project; The limits used.
  - "The limits used" lists `snap_mr_limit`, `snap_pipeline_limit` and `snap_jobs_limit`. It says a job name with no run in the newest 100 jobs has no log. It gives the log cut and the 200-character path limit, and tells Windows readers to run `git config core.longpaths true`.
  - The path check counts from the repo root, so `snapshots/<date>/gitlab/<host>/<project>/tree/` counts toward the 200.
  - "Left out" is the spec's "Out" list, with the deploy key and webhook counts from `meta.json`'s `left_out` (Ruling 34). "Which repo files" is the BUILT_BY map.
  - `SHA256SUMS` comes last, sorted by path, in `sha256sum` format, with paths relative to the `gitlab/` folder, and skips itself.
- [ ] **Step 5:** `bash W/run-tests.sh helpers`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(lab): snapshot helper plans, renders and checks (#186)`.

### Task 6: The playbook and task files (implementer)

**Files:**
- Create: `lab/playbooks/gitlab_snapshot.yml`, `lab/playbooks/tasks/gitlab_snap_host.yml`, `lab/playbooks/tasks/gitlab_snap_fetch.yml`, `lab/playbooks/files/tests/test_gitlab_snap_play.py`.
- Modify: `.gitignore` (add `.gitlab-snap/`, with a comment like the `.gate1/` one), `.gitattributes` (add the lines below).

**Interfaces:**
- Vars and defaults as the spec's Interfaces, including `snap_jobs_limit` 100 and `snap_left_out` `{deploy_keys: 0, webhooks: 0}`. `snap_expected`: `{vet-git01: [bundles, catalog, intake, manifests, promotions, release, vetting], dmz-git01: [acquire, catalog]}`.
- Each host's `api` is `{{ hostvars[h].gitlab_external_url }}/api/v4`, and the token is `hostvars[h].gitlab_api_token`. Both come from the inventory. Neither is written to `meta.json`. It holds only `api`, `url` and `group` per host, the `limits`, and `left_out` from `snap_left_out`.
- `module_defaults` for `ansible.builtin.uri`: `ca_path: "{{ lab_secrets_dir }}/lab-ca.crt"`, `validate_certs: true`, `timeout: 120`, and the `PRIVATE-TOKEN` header from the current host's token.
- `.gitattributes`, after the binary list:
  ```text
  # Snapshots keep exact bytes, so their checksums hold on every checkout (PC-F1-S1).
  snapshots/** -text
  *.bundle binary
  ```

The play, in order:

1. Assert the UTC time is not 01:40 to 02:35. This is the first task.
2. Assert `snap_date` matches `^\d{4}-\d{2}-\d{2}$`. Make `snap_work`, and `tmp/raw`, `tmp/picked` and `tmp/git` with mode `0700`. Write `meta.json`, with `limits` and `left_out`.
3. A `block:` holds the rest. Its `always:` removes `{{ snap_work }}/tmp` unless `snap_keep_raw`.
4. `include_tasks: tasks/gitlab_snap_host.yml`, looped over `snap_hosts` with `loop_var: __host`.
5. `render`, then `check <work> --repo /work`, then `people`. Print each one's output. Fail after printing if `check` is not 0.

`tasks/gitlab_snap_host.yml`, for one host:

1. For each stage in `STAGES`: run `reads`, then include `gitlab_snap_fetch.yml`. Write the six pairs out; don't loop an include inside an include.
2. After `projects`: run `plan-git`. For each project:
   - `git clone --bare --quiet <url> tmp/git/<host>/<p>.git`, with `no_log: true` and this environment: `GIT_CONFIG_COUNT: "1"`, `GIT_CONFIG_KEY_0: "http.{{ url }}/.extraHeader"`, `GIT_CONFIG_VALUE_0` built from the Basic scheme and `('oauth2:' ~ token) | b64encode`, `GIT_SSL_CAINFO` the lab CA, `GIT_TERMINAL_PROMPT: "0"`.
   - `<bare>` is `{{ snap_work }}/tmp/git/<host>/<p>.git`. Every output path is absolute, because `git -C <bare>` would put a relative name inside the bare clone (Ruling 35).
   - `git -C <bare> -c pack.threads=1 bundle create {{ snap_work }}/tmp/git/<host>/<p>.bundle --branches --tags`, then `git -C <bare> bundle verify {{ snap_work }}/tmp/git/<host>/<p>.bundle`.
   - `git -C <bare> archive --format=tar -o {{ snap_work }}/tmp/git/<host>/<p>.tar <default_branch>`.
   - `for-each-ref`, `symbolic-ref HEAD` and `log --all` into the files in the work folder table, with `copy: content=`.

`tasks/gitlab_snap_fetch.yml`, inputs `__reads`, `__host`, `__work`:

1. Make the folders: a `file` task with `state: directory` and mode `0700` for each unique, non-empty `dirname` of the saves in `__reads`, under `{{ __work }}/tmp/raw/{{ __host }}/`. Sensitive saves go to `tmp/picked/`, which `pick-batch` makes itself (Ruling 27).
2. Plain reads: `uri` GET to `{{ api }}/{{ item.path }}` with `dest: "{{ __work }}/tmp/raw/{{ __host }}/{{ item.save }}"`. `status_code` is `[200]`, plus `[403, 404]` when `missing_ok`. `no_log: true`, register.
3. "Gather the answers": a `no_log` `set_fact` keeping `{save, status}` only.
4. `copy` each status to `<save>.status`.
5. Sensitive reads: `uri` GET with `return_content: true` and no `dest`. `no_log: true`, register.
6. A `no_log` `set_fact` building `[{save, status, json}]`.
7. `command` `python3 -I <helper> pick-batch <work> <host>`, with `stdin` the JSON, `no_log: true`.

Every task has `check_mode: false` and `changed_when: false`. Each `assert` has a `fail_msg` naming what failed. The header comment gives the run commands and vars, as `gate1_trace.yml` does.

- [ ] **Step 1: Failing tests** in `test_gitlab_snap_play.py`, loading the YAML with `yaml.safe_load` as `test_gate1_play.py` does:
  - `test_only_localhost`: one play, `hosts: localhost`, `connection: local`, and no `delegate_to` anywhere.
  - `test_play_is_read_only`: every task's module is in the allow-list.
    - `uri` with no `method`, or `GET`, and no `body`, `body_format` or `src`.
    - `command` with `argv` only. The first words are `python3 -I <the helper>` or `git`. git's subcommand is one of `clone` (with `--bare`), `bundle`, `archive`, `for-each-ref`, `symbolic-ref`, `log` or `rev-parse`.
    - `copy` and `file`, only with `dest` or `path` under `snap_work`. `file state=directory` makes the save folders. `file state=absent` only on `{{ snap_work }}/tmp`, in `always:`.
    - `set_fact`, `assert`, `debug`, `fail`, `stat`, and `include_tasks` of the two task files.
  - `test_fetch_is_read_only` and `test_host_is_read_only`: the same rules for both task files.
  - `test_token_tasks_are_no_log`: every task that names `gitlab_api_token`, `PRIVATE-TOKEN` or `GIT_CONFIG_VALUE_0`, or is a `uri` task, has `no_log: true`.
  - `test_sensitive_tasks_are_no_log`: every task that uses the sensitive register, its gather, or `pick-batch` has `no_log: true`.
  - `test_sensitive_reads_have_no_dest`.
  - `test_fetch_makes_folders_first`: the folder task comes before every `uri` task in the fetch file.
  - `test_bundle_and_tar_paths_are_absolute`: the `bundle create`, `bundle verify` and `archive -o` paths start with `{{ snap_work }}`.
  - `test_no_token_in_url`: no `url` value holds `token`, `oauth2` or `@`.
  - `test_clone_uses_header_not_url`: the clone's `argv` has no `@`. Its environment has `GIT_CONFIG_COUNT`, `GIT_TERMINAL_PROMPT` set to `"0"` and `GIT_SSL_CAINFO`.
  - `test_window_check_first`.
  - `test_tmp_removed_in_always`.
  - `test_six_stages_in_order`, matching `STAGES`.
  - `test_gitattributes_and_gitignore`: the three new lines are present. Read the files from the repo root at `../../..`. Never skip: the runner copies the whole tree except `lab/vendor` (Ruling 30), so a missing file is a failure.
- [ ] **Step 2:** `PATTERN=test_gitlab_snap_play.py bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3: Implement** the playbook, the two task files, and the two dot files.
- [ ] **Step 4:** `bash W/run-tests.sh all`. Expected: the helper tests PASS, `scanpy` and `scan` PASS, and `syntax` prints `playbook: lab/playbooks/gitlab_snapshot.yml`.
- [ ] **Step 5: Commit** `feat(lab): read-only playbook that snapshots both GitLabs (#186)`.

### Task 7: Run the snapshot, scan it and commit it (controller, LIVE)

**Window:** start each run at :00 or :31 past the hour (UTC). Never in 01:40 to 02:35 UTC. Both runs on the same UTC date, after that day's nightly finished. Allow 30 minutes per run. S2's proof run (S2 Task 10) must not overlap these runs, and S1 goes first (Ruling 41).

**Gate:** Tasks 2 to 6 are done, and `bash W/run-tests.sh all` passes. The goal of 2026-11-27 covers these read-only runs. Never trigger a pipeline.

- [ ] **Step 1: Refresh** `~/pc-f1-s1-lab` with README step 2.
- [ ] **Step 2: Run 1.** `cd ~/pc-f1-s1-lab && lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml`. Expected: `CHECK OK`, the people list, and no `FAULT`. Note the stamp folder as `S1`. A `FAULT` about a moved branch means run it again at the next start time.
- [ ] **Step 3: Scan run 1.** `lab/tools/secret_scan/scan.sh .gitlab-snap/S1/out`. Expected: `SCAN CLEAN`, exit 0.
  - On exit 1, read only the file and rule. Never print the line. Fix the cause with a test (a field to drop, or a log shape to redact), or add a reviewed `gitleaks.toml` entry with a comment. Commit the fix, refresh the copy, and start again at Step 2.
  - On exit 2, fix the cause, then start again.
- [ ] **Step 4: People, run 1.** Run 2's list is the one that counts (Step 5). Read run 1's list now only to catch a new address early. The probe's 14 entries are pre-approved (Ruling 29), by name and email domain:
  - `Administrator` at `gitlab_admin_*@example.com`, one for each instance;
  - `Claude Code (lab, for Joe)` at `noreply@anthropic.com`;
  - `Vetting developer (checks)` at `vet-dev@vet.lab.invalid`;
  - `live run (Claude)` at `live-run@lab.invalid`;
  - the bots `acquire-bot`, `catalog-import-bot` (two emails: `@vet-git01` and `@noreply.10.77.0.130`), `intake-bot`, `manifest-bot`, `media-bot`, `promotion-bot`, `release-bot` and `vetting-bot`, at `@vet-git01`, `@dmz-git01` or `@noreply.vet-git01`.
  - The exact list is under "people" in `W/probe/facts.md`. **Stop and ask Joe** about any address not on it.
- [ ] **Step 5: Run 2, scan and compare.** Run again at the next start time. Note it as `S2`. Scan `.gitlab-snap/S2/out`. Expected: `SCAN CLEAN`. Then `lab/run-tools.sh python3 -I lab/playbooks/files/gitlab_snapshot.py compare .gitlab-snap/S1/out .gitlab-snap/S2/out`. Explain each `DIFF` in `W/progress.md`. Each must be new lab activity, such as a promotions commit or a new pipeline.
  - **Review run 2's people list** against the 14 pre-approved entries in Step 4. Copy the list into `W/progress.md` now, because `tmp/` is removed and `people` can't be run again later. **Stop and ask Joe** about any new address.
- [ ] **Step 6: Transfer** (Git Bash on Windows). `SNAP` is the scratchpad's `s1-transfer` folder, which must not exist yet.
  - PXE VM: `cd ~/pc-f1-s1-lab/.gitlab-snap/S2 && tar cf gitlab-snap.tar -C out snapshots && sha256sum gitlab-snap.tar`.
  - Windows: `mkdir -p $SNAP/x`, `scp` the tar to `$SNAP/`, then `sha256sum $SNAP/gitlab-snap.tar`. The hashes must match.
  - `tar xf $SNAP/gitlab-snap.tar -C $SNAP/x`. Then `mkdir -p snapshots/<date>` in the worktree and `cp -r $SNAP/x/snapshots/<date>/gitlab snapshots/<date>/`.
- [ ] **Step 7: Check on Windows.**
  - `cd snapshots/<date>/gitlab && sha256sum -c --quiet SHA256SUMS`. Expected: no output, exit 0.
  - Each bundle: `git bundle verify <bundle>`. Expected: "is okay".
  - `du -sh snapshots/<date>/gitlab`. Expected: under 40 MB. `find snapshots -size +50M`. Expected: nothing.
  - Re-measure the longest path from the repo root: `find snapshots/<date>/gitlab -type f | awk '{ print length($0) }' | sort -n | tail -1`. Expected: 200 or less (Ruling 24). If it is over, stop and tell Joe.
  - The line-ending check is in Step 8, after `git add`, because `git ls-files --eol` lists only added files. A nested `.gitattributes` in a tree can override the root rule, so `check-attr` is not the test (Ruling 28).
- [ ] **Step 8: Commit.** Run `git config core.longpaths true` in the worktree, since the longest path plus this worktree's own path can pass 260 characters. Then `git add snapshots/<date>/gitlab`. Before committing, check:
  - `git ls-files --eol snapshots/<date>/gitlab | grep -c 'w/crlf'`. Expected: `0`.
  - `git ls-files snapshots/<date>/gitlab | wc -l` equals `find snapshots/<date>/gitlab -type f | wc -l`. A nested `.gitignore` in a tree would hide files from `git add`, and the counts would differ.
  - Then commit `feat(lab): GitLab snapshot of both instances, <date> (#186)`.
- [ ] **Step 9: Ledger.** Record the run times, `S1`, `S2`, the scan results, the run 2 people review, the compare result, the size, the longest path and any fix.

### Task 8: Record and finish (implementer for Steps 1 to 4; controller for Steps 5 to 10, Step 5 LIVE)

**Files:**
- Create: `snapshots/README.md`.
- Modify: `docs/as-built/05-lab-and-operations.md`, `docs/as-built/README.md`, `lab/README.md`, `cross-enclave-architecture.md`.

- [ ] **Step 1: The index.** `snapshots/README.md`: what a snapshot is, the date folders, and two lines. `<date>/gitlab/`: both GitLabs, by `lab/playbooks/gitlab_snapshot.yml` (PC-F1-S1, #186). `<date>/lab/`: the rest of the lab (PC-F1-S2), "added by #187". Say that the scan in `lab/tools/secret_scan/` cleared each one before commit, and that a new date folder comes at the end of Phases 2 and 3.
- [ ] **Step 2: Page 05.** Add `## Snapshots of the lab as built` right after `## Quiet windows`. About 15 lines: what the snapshot holds, why it reads only, the four secret layers, and how to run it again. Add a row to "What was proven" (both runs, `SCAN CLEAN`, the compare) and to "Where the code is" (the playbook, the helper, the scan). Name the S2 part as "added by #187". In `docs/as-built/README.md`, add one line pointing to the new section. Run `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 3: `lab/README.md`.** Add `### 30. The GitLab snapshot: PC-F1-S1 (VM)` before `## Power down and bring up`. Copy the shape of step 29: what it does, its status with the run date, the timing rules (the window, start at :00 or :31), the run command, the scan command, and the transfer steps. S1 owns step 30, and S2 adds its own as step 31, after this one (Ruling 39).
- [ ] **Step 4: `cross-enclave-architecture.md`.** Add a change-log line after the P1-F8-S4 line, in the same format: "2026-11-30: both lab GitLabs are snapshotted into the repo (PC-F1-S1) ..." with the date of run 2. In "Phase 1 as built", add one line pointing to `snapshots/`. Commit `docs: record the GitLab snapshot (#186)`.
- [ ] **Step 5: Screenshots** (controller, LIVE read), with `lab/tools/screenshots/`:
  - dmz-git01: the acquire nightly pipeline that gave the records, showing its job graph;
  - vet-git01: the manifests project's protected branches settings page;
  - a text capture of run 2's summary and `SCAN CLEAN`.

  Never open a CI/CD variables page. Check each image for tokens and passwords. Save them under the vault's `screenshots/PC-F1-S1/`, and add them to [Screenshots](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/Screenshots.md).
- [ ] **Step 6: Notes.** Add a PC-F1-S1 section to the vault's [implementation-notes](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): the run times, the probe's facts, the scan results, the people review, any fix, and the calls.
- [ ] **Step 7: Sync.** `python docs/superpowers/sync_to_vault.py` from this worktree.
- [ ] **Step 8: Final review.** Dispatch an Opus whole-branch review, since it is the last check before the snapshot reaches GitHub. Act on its findings, and rerun `bash W/run-tests.sh all`.
- [ ] **Step 9: PR.** Push the branch. Write the body to a file, then run `gh pr create --base main --title "feat(lab): GitLab snapshot of both instances (#186)" --body-file <file>`. The body has `Closes #186`, the scan result, the size, and the note that S2 (#187) reuses the scan. It ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 10: Merge** under the goal's rule, squash, then sync to the vault again. Move the story's Kanban card, and update the handoff note. Tell S2's controller that the scan is on main, and that S1 owns step 30 of `lab/README.md`, so S2 takes step 31 (Ruling 39).

## Self-review

- **Spec coverage:**
  - AC1: Task 5 (`test_layout`, `test_tree_matches_tar`, `test_branch_moved_is_fault`), Task 6 (bundle verify), and Task 7 Step 7.
  - AC2: Task 4 (`test_pick_never_keeps_values`) and Task 5 (`test_sensitive_paths_marked`).
  - AC3: Task 4 (logs, records) and Task 5 (planner, nightly gates).
  - AC4: Task 3, Task 6 (`test_token_tasks_are_no_log`) and Task 7 Steps 3 and 5.
  - AC5: Task 5 (`test_readme_built_by`) and Task 8 Step 1.
  - AC6: Task 6 (`test_play_is_read_only`) and Task 7 Step 5.
  - AC7: Task 5 (`test_check_ok_and_fail`) and Task 7 Step 7.
  - AC8: Task 8 Steps 2 to 4.
  - AC9: Task 8 Step 5.
  - AC10: Task 8 Steps 7 and 10.
- **Live tasks:** 1 (probe, and its Step 8), 7 (runs), and Task 8 Step 5 (screenshots). All are reads. Task 2 touches only the PXE VM.
- **Order:** the probe comes first, because its facts set the gitleaks digest, the secret shapes, the CE statuses, the trace shape and the fixtures. The scan is built before any snapshot exists, so nothing unscanned is ever moved.
- **Names used the same way everywhere:** `gitlab_snapshot.yml`, `gitlab_snap_host.yml`, `gitlab_snap_fetch.yml`, `gitlab_snapshot.py`, `Fault`, `KINDS`, `SAVE_KINDS`, `STAGES`, `reads`, `pick-batch`, `plan-git`, `render`, `check`, `people`, `compare`; `snap_date`, `snap_hosts`, `snap_work`, `snap_expected`, `snap_keep_raw`, `snap_jobs_limit`, `snap_left_out`; `scan.sh`, `known_values.py`, `SCAN_SECRETS`, `GITLEAKS_IMAGE`.
- **Shared with S2:** the snapshot root `snapshots/<date>/`, `snapshots/README.md` with S2's line, and `scan.sh` with its exit codes and output.
- **No placeholders:** every task names its files, tests and expected results. The only blanks are values the probe or the live run gives: the gitleaks digest, the date, and the stamp folders.
