# P1-F1-S5 The Catalog Travels Inward Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each new DMZ catalog tree crosses in its own `-catalog` drop as a `git bundle`. In the enclave, a job turns it into an MR on vet-git01's `catalog`, which a person reviews and merges.

**Architecture:**
- **DMZ:** a sixth acquire job, `acquire-catalog`, uses S8's `.acquire` template.
  - Its script, `bin/acquire_catalog.py`, bundles the full-depth clone at the run's commit. It writes one record (ecosystem `catalog`).
  - Its pin is the `catalog/` tree, so `ledger.py` skips a tree already sent.
- **Intake:** it only learns the `-catalog` suffix.
- **Enclave:** a second job, `catalog-import`, runs in the `intake` pipeline after `intake-drop`, on the same locked runner.
  - `bin/catalog_import.py` takes the newest loaded, unimported `-catalog` drop and fetches its bundle from quarantine.
  - It checks the hash, the bundle and the ancestry, then replaces `catalog/` on a `dmz/<commit12>` branch with git plumbing.
  - It pushes, opens the MR and records `imports/<drop>.json` on the `drops` branch of `bundles`.

**Tech Stack:**
- `acquire-tools`: AlmaLinux 10.3, Python 3.12, PyYAML, jsonschema, git-core.
- `intake-tools`: Python 3.12 standard library, git-core, skopeo.
- GitLab CE 19.6.1 on dmz-git01 and vet-git01. Ansible from the PXE VM (`lab/run-tools.sh`).

**Spec:** `docs/superpowers/specs/2026-11-24-p1-f1-s5-catalog-inward-design.md`, approved by Joe 2026-11-24. Read all of it, including "Settled after the builder check". #50's design (`asc-50-scope-secrets/docs/superpowers/specs/2026-11-24-50-scope-secrets-design.md`) sets the `environment` shape.

## Global Constraints

- **Drop ID:** `drop-<yyyymmdd>-<CI_PIPELINE_IID>-catalog`. Both drop patterns become `^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp|catalog))?$`: `DROP_RE` in `dmz-acquire/bin/ledger.py` and `DROP` in `intake/bin/intake_drop.py`.
- **The drop's files:** `content/catalog/dmz-catalog-<commit12>.bundle` and `records/catalog/dmz-catalog.json`. Nothing else.
- **The bundle:** `git bundle create <file> refs/heads/main`, full history. Its only head is `<commit> refs/heads/main`.
- **Pin key:** `catalog:<git rev-parse <commit>:catalog>` (40 hex). Pin id `dmz-catalog`. `RESEND=dmz-catalog` drops only `catalog:` keys; `all` drops everything.
- **Reserved ID:** no catalog entry may use the id `dmz-catalog`.
- **The record** (acquisition-record schema), with exact values:
  - `product_id: dmz-catalog`, `ecosystem: catalog`;
  - `source_url: https://<CI_SERVER_HOST>/<CATALOG_PROJECT>.git`, which never carries a credential;
  - `digest: sha256:<bundle hex>`, `size_bytes`, `drop_path`, `catalog_commit`;
  - `verification: {method: git-bundle, result: verified, tool: {name: git, version}}`;
  - `tool: {name: git, version}` and `job`.
- **Import record:** `imports/<drop>.json` on the `drops` branch of `supply-chain/bundles`. Statuses are `mr-opened`, `no-change`, `refused` and `superseded`.
- **The import commit:** branch `dmz/<commit12>` from vet `main`. Its subject is `catalog: import DMZ catalog <commit12> (<drop>)`. Its trailers are `DMZ-Commit: <40 hex>`, `Drop: <drop>` and `Bundle-SHA256: <64 hex>`.
- **Refusal codes:** `REFUSED_BAD_DROP`, `REFUSED_BAD_RECORD`, `REFUSED_HASH`, `REFUSED_BAD_BUNDLE`, `REFUSED_BUNDLE_HEAD`, `REFUSED_NO_CATALOG`, `REFUSED_NOT_DESCENDANT`.
- **Import's token:** project access token `catalog-import-bot` on vet-git01's `supply-chain/catalog`.
  - Developer (30), scopes `[api, write_repository]`, 364 days.
  - Kept on the control node in `{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-catalog-bot-token`.
  - The intake project's CI variables: `CATALOG_URL` and `CATALOG_PROJECT` (protected, not masked), and `CATALOG_TOKEN` (protected, masked).
- **#50:** `acquire-catalog` has `environment: {name: drop/catalog, action: prepare}`. That gives it `INTAKE_TOKEN` and not `RH_PULL_SECRET_B64`.
- **Output lines:**
  - acquire: `OK …`, `SKIP dmz-catalog catalog:<tree> sent in <drop>`, `NOTHING NEW catalog` (from `drop.py empty`), `ERROR <CODE> …`;
  - import: `OK <drop> mr-opened !<iid> <url>`, `OK <drop> no-change`, `OK <drop> refused <CODE>`, `OK <drop> superseded by <drop>`, `NOTHING TO IMPORT`, `PLAN import <drop>`, `ERROR <CODE> …`, and `SUMMARY …` last.
  - Any `ERROR` exits 1.
- **Secrets:** a token reaches git only through `GIT_CONFIG_*` variables scoped to the remote URL, never argv or a URL. It is redacted from every error, as in both `ledger.py` files.
- **Job code:** acquire uses the standard library plus PyYAML and jsonschema; intake uses the standard library only. Tests use `unittest` and real local git repos.
- **Tests run in the job images** on the PXE VM, through `.superpowers/sdd/2026-11-24-p1-f1-s5-catalog-inward/run-tests.sh` (Task 1). Never on Windows Python.
- **PXE VM folders:** `~/p1-f1-s5-catalog-inward-test` for tests and `~/p1-f1-s5-catalog-inward-lab` for the lab copy.
- **Gates:** every task that changes dmz-git01 or vet-git01 is marked **Live**.
  - Tasks 12 and 13 wait for S8's live proof, then #51's and #50's deploy, then Joe's go-ahead.
  - Never run a DMZ change, or an acquire or intake check run, across 02:00 UTC.
  - GitLab changes go by MR, and Joe merges every one.
- **Deploy order:** the DMZ catalog's schema change first, then intake's MR, then acquire's (intake first, so no `-catalog` drop arrives before the intake knows the name).
- **Commits:** Conventional Commits with `Refs #56`. Write the message to a uniquely named file in the scratchpad and pass it with `git commit -F`. End it with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Plan-time calls (not in the spec; tell Joe at the end)

- **Clone depth is a template variable.** The clone line becomes `${CATALOG_DEPTH:+--depth $CATALOG_DEPTH}`. The global value is `"1"`, and `acquire-catalog` sets `""`. The other five jobs don't change.
- **The budget check stays on for `catalog`.** The spec says the budget skips it. A bundle of a few hundred KiB passes anyway, and a runaway bundle should still fail.
- **The import finds the drop's files** from the stored `quarantine-raw/drops/<drop>/SHA256SUMS`, not a fixed record name. That way a drop with an odd layout is a verdict, not a fault that repeats every hour.
- **No DMZ file is checked out.** The import fetches the bundle into the vet clone (with fsck), then runs `git read-tree --prefix=catalog/ <commit>:catalog`. It pushes only the new commit, so DMZ history never reaches vet-git01.
- **DMZ text in the MR description** (commit subjects and authors) goes in an indented code block. Each line is cleaned of control characters and capped at 200 characters, and the list stops at 200 commits. GitLab then runs no quick action and sends no mention from it.
- **`catalog-import` runs with `when: always`** in the same `resource_group: intake`. A fault in an unrelated drop then doesn't hold the import back, and the two jobs never push `drops` at once. It honours `INTAKE_DRY_RUN`.
- **What a run closes:** older open import MRs close only when a new MR opens. Older pending drops become `superseded` only after `mr-opened` or `no-change`, never after `refused`.
- **The MR is opened with `squash: false`.** Any merge method is safe, because the ancestry baseline is the `.dmz-import` file and not the `DMZ-Commit:` trailer. A squash drops the trailer and keeps the file. CHANGING.md says so.
- **The token needs scope `api`** as well as `write_repository`, to open and close MRs. Its Developer role still can't merge to `main`.
- **Deploy:** intake's MR merges before acquire's, so the intake already accepts `-catalog` names when the first one arrives.

## Review Focus

1. **DMZ commit text that looks like a command** (`/close`, `/label ~x`, `@all`, backticks, a fence). The MR must run no quick action and mention nobody (Task 8, `test_description_neutralises_dmz_text`).
2. **A credential in the drop.** The record's `source_url` is built from host and project, never from the clone's remote. The bundle has one head and no remote config (Task 5, `test_record_has_no_credential`, `test_bundle_has_one_head`).
3. **A fault after the MR opened but before the record was pushed.** The next run must reuse the branch and the open MR, not open a second one (Task 8, `test_rerun_after_fault_reuses_open_mr`).
4. **A report-only intake run** (`INTAKE_DRY_RUN=true`, which `intake_drop_checks.yml` uses). `catalog-import` must push, open and write nothing (Task 8, `test_dry_run_writes_nothing`).
5. **A bundle that lies:** a shallow bundle, a second head, or a head that isn't the record's commit. Each is a refusal with a record, not a fault that repeats (Task 8, `test_bad_bundles_are_refused`).

---

### Task 1: The test runner and the image check (inline, Claude)

No code is committed. Results go in "Builder check results" at the end of this plan.

- [ ] **Step 1:** Make `.superpowers/sdd/2026-11-24-p1-f1-s5-catalog-inward/run-tests.sh`. Copy S8's (`asc-p1-f2-s8-changed/.superpowers/sdd/2026-11-24-p1-f2-s8-changed/run-tests.sh`), with these changes:
  - `WT=/c/Users/user/Documents/claude-code/asc-56-catalog-inward`, and the remote folder is `~/p1-f1-s5-catalog-inward-test`;
  - the tar also copies `lab/playbooks/files`;
  - a `helpers` target runs `lab/playbooks/files/tests` in the intake image;
  - `all` runs acquire, catalog, intake and helpers.

  Take the image tags from the comments in `lab/inventory/group_vars/all.yml`. Get the PXE VM's IP from `Start-Lab.ps1` output, not an old value.
- [ ] **Step 2:** Run `bash run-tests.sh all`. Expected: all pass. Record the counts as the baseline.
- [ ] **Step 3: The image check.** In each image on the PXE VM, run `git --version`, then a round trip in `/tmp`:
  - make a repo with two commits and `git bundle create b.bundle refs/heads/main`;
  - in a new empty repo, run `git bundle verify`, `git bundle list-heads`, a fetch with `-c fetch.fsckObjects=true`, and `git read-tree --prefix=catalog/`;
  - run `git log --format='%(trailers:key=DMZ-Commit,valueonly)'`.

  Expected: git 2.4x in both, and every command works. **Fallback:** if a command is missing, add git to that image's Containerfile and rebuild it with `built_images.yml`. That's a new task before Task 5, and it needs Joe's OK.

### Task 2: Live builder checks (inline, Claude) — **Live, vet-git01; one read-only clone from dmz-git01**

It changes nothing on dmz-git01, so S8's freeze doesn't hold it. **Ask Joe first.** If Joe wants it held, run it first thing in Task 12. Tasks 3 to 11 don't wait for it.

- [ ] **Step 1: Full-depth clone.** On the PXE VM, clone dmz-git01's `supply-chain/catalog` in full with the admin token, sent as a header. Record the commit count and the bundle size. Check the bundle in `intake-tools` as in Task 1 Step 3.
  - The job token reads the repo with the same rights at any depth.
  - **Fallback**, if the live job's full clone fails in Task 13: `git -C /tmp/catalog fetch --unshallow` in `acquire-catalog`'s `before_script`.
- [ ] **Step 2: The bot's branch gets a pipeline.** On vet-git01's `catalog`, make a temporary project access token `s5-spike` (Developer, `api` and `write_repository`, expiring tomorrow). With it:
  - push `dmz/spike-<yyyymmdd>` adding `spike.txt`, with no push options;
  - open an MR with `squash: false`. Put `    /label ~spike` and `    @root` (four spaces first) in its description.

  Expected:
  - a branch pipeline runs `validate-catalog` and shows on the MR;
  - the MR gets no label, and root gets no to-do;
  - the token can't merge it (the API answers 401, 403 or 405).

  **Fallback** if no pipeline runs: after its push, `catalog_import.py` calls `POST /projects/:id/pipeline?ref=<branch>`. That becomes a step in Task 8.
- [ ] **Step 3:** Close the MR, delete the branch, revoke the token. Measure free space on vet-store01's `/var/lib/blobstore` and acquire01's `/var`.

### Task 3: The schemas: ecosystem `catalog`, method `git-bundle`, a reserved ID

**Files:**
- Modify: `catalog/schema/acquisition-record.schema.json`, `catalog/schema/catalog-entry.schema.json`
- Test: `catalog/tools/tests/test_record_schema.py`, `catalog/tools/tests/test_validate_catalog.py`

**Interfaces:**
- Produces: records with `ecosystem: catalog`, valid only in the shape in Global Constraints.

- [ ] **Step 1: Failing tests.** Add a `CAT` fixture with the Global Constraints values (`drop_path: content/catalog/dmz-catalog-0123456789ab.bundle`). Then add:
  - `test_catalog_record_valid`: `errors(CAT) == []`;
  - `test_catalog_record_is_strict`: each of these fails:
    - `product_id` other than `dmz-catalog`;
    - `drop_path` not `^content/catalog/dmz-catalog-[0-9a-f]{12}\.bundle$`;
    - a missing `size_bytes`, `tool` or `drop_path`;
    - method `sha256`;
    - result `https-only`;
    - no `verification.tool`;
  - `test_git_bundle_only_for_catalog`: an `oci` record with method `git-bundle` fails;
  - `test_reserved_entry_id` (in `test_validate_catalog.py`): an entry with id `dmz-catalog` fails validation.
- [ ] **Step 2:** `bash run-tests.sh catalog`. Expected: the new tests FAIL.
- [ ] **Step 3:** Change the schemas:
  - `ecosystem` gains `catalog`, and `verification.method` gains `git-bundle`;
  - `git-bundle` requires `tool` and `result: verified`, and only `ecosystem: catalog` may use it;
  - an `allOf` branch for `catalog` requires `size_bytes`, `tool` and `drop_path`, fixes `product_id` and `drop_path`, and requires method `git-bundle`;
  - the entry `id` gets `"not": {"const": "dmz-catalog"}`;
  - update both `description`s to name P1-F1-S5.
- [ ] **Step 4:** `bash run-tests.sh catalog`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(catalog): records for the catalog bundle, and a reserved ID (P1-F1-S5)`.

### Task 4: `ledger.py` and `drop.py` learn the `catalog` kind

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/ledger.py`, `lab/seed/dmz-acquire/bin/drop.py`
- Test: `lab/seed/dmz-acquire/tests/test_ledger.py`, `lab/seed/dmz-acquire/tests/test_drop.py`

**Interfaces:**
- Produces:
  - `ledger.CATALOG_ID = "dmz-catalog"`, `ledger.CATALOG_PREFIX = "catalog:"`;
  - `ledger.ECOS` and `drop.ECOS` end with `"catalog"`;
  - `ledger.DROP_RE` as in Global Constraints;
  - `check_record` takes `eco: catalog` and refuses a catalog-drop pin whose key doesn't match `^catalog:[0-9a-f]{40}$` (`LEDGER_INVALID`).

- [ ] **Step 1: Failing tests:**
  - `test_catalog_drop_record`: `make_record("drop-20261125-90-catalog", "catalog", …, pins=[{"id": "dmz-catalog", "key": "catalog:" + "a"*40}])` passes; a key `catalog:xyz` raises `LEDGER_INVALID`;
  - `test_read_resend_dmz_catalog`: with a ledger holding one `catalog:` key and one `oci:` key:
    - `--resend dmz-catalog` removes only the `catalog:` key and doesn't raise `RESEND_UNKNOWN`;
    - `--resend dmz-catalog,syft` removes both kinds;
    - `--resend dmz-catlog` still exits 1 with `ERROR RESEND_UNKNOWN dmz-catlog`;
  - `test_drop_id_catalog`: `drop_id(env, "catalog")` ends `-catalog`;
  - `test_part_catalog`: `scan_part` accepts `content/catalog/…` and `records/catalog/…`, and refuses `content/raw/x` with `OUTSIDE_PART`. `DROP_BUDGET_GIB=0.0000001` fails `OVER_BUDGET`.
- [ ] **Step 2:** `bash run-tests.sh acquire`. Expected: the new tests FAIL.
- [ ] **Step 3:** Make the changes. `_resend_keys` treats `CATALOG_ID` as known. `_cmd_read` also drops keys starting with `CATALOG_PREFIX` when `CATALOG_ID` is named. Update both module docstrings.
- [ ] **Step 4:** `bash run-tests.sh acquire`. Expected: PASS, with the baseline plus the new tests.
- [ ] **Step 5:** Commit: `feat(acquire): the catalog kind in the ledger and the drop (P1-F1-S5)`.

### Task 5: `bin/acquire_catalog.py`, the bundle and its record

**Files:**
- Create: `lab/seed/dmz-acquire/bin/acquire_catalog.py`
- Test: `lab/seed/dmz-acquire/tests/test_acquire_catalog.py`

**Interfaces:**
- Consumes: `ledger.load_sent`, `ledger.write_pins_out`, `ledger.CATALOG_ID`, `ledger.CATALOG_PREFIX` (Task 4).
- Produces: `main(argv=None, env=None) -> int`. It takes the template's flags and two of its own:
  - template: `--catalog`, `--catalog-commit`, `--schema`, `--records`, `--work`, `--drop`, `--sent`, `--pins-out`;
  - own: `--repo` (the clone) and `--source-url`.

  Helpers:
  - `catalog_key(repo, commit) -> str`;
  - `make_bundle(repo, commit, out_path) -> None`;
  - `git_version() -> str`;
  - `build_record(commit, bundle_path, source_url, env) -> dict`.

- [ ] **Step 1: Failing tests.** They use a real local repo with `catalog/entries/a.yaml` and three commits, cloned in full into the "job's" `/tmp/catalog` stand-in.
  - `test_bundle_has_one_head`: `git bundle list-heads` prints only `<commit> refs/heads/main`. A clone from the bundle into an empty folder has all three commits.
  - `test_drop_layout`: the drop holds exactly the bundle at `content/catalog/dmz-catalog-<commit12>.bundle` and `records/catalog/dmz-catalog.json`. `records/catalog/dmz-catalog.json` also holds a copy. `pins-out` is `{"eco": "catalog", "pins": [{"id": "dmz-catalog", "key": "catalog:<tree>"}], "feeds": []}`. `drop.py part --eco catalog` on the drop exits 0.
  - `test_record_valid_against_schema`: uses `../../../../catalog/schema/acquisition-record.schema.json`, relative to the tests folder. Skip it if that file is missing, as `test_ci.skip_unless_exists` does. The digest equals the bundle's sha256, and `size_bytes` its size.
  - `test_record_has_no_credential`:
    - with the clone's remote set to `https://gitlab-ci-token:SECRET@h/g/catalog.git`, neither the record nor the bundle's head lines contain `SECRET`;; secret-scan:allow
    - a `--source-url` containing `@` fails with `ERROR BAD_SOURCE_URL`.
  - `test_skip_when_tree_sent`: with `catalog:<tree>` in `--sent`, it prints `SKIP dmz-catalog catalog:<tree> sent in <drop>`, leaves the drop empty, writes empty pins and exits 0.
  - `test_ci_only_commit_keeps_the_key`: a commit that changes only `.gitlab-ci.yml` gives the same key as its parent.
  - `test_shallow_clone_fails`: a `--depth 1` clone fails with `ERROR SHALLOW_CLONE`, exit 1, and an empty drop.
  - `test_commit_mismatch_fails`: `--catalog-commit` not equal to `HEAD` and `refs/heads/main` fails with `ERROR COMMIT_MISMATCH`.
- [ ] **Step 2:** `bash run-tests.sh acquire`. Expected: FAIL (no module).
- [ ] **Step 3:** Write it. Follow `acquire_ocp.py`'s shape:
  - coded errors (`AcquireError`), `job_info`, and `record_validator`;
  - move into the drop last, and remove partial files on failure (`DROP_FAILED`).

  Run git with `GIT_TERMINAL_PROMPT=0` and capture its output. The order:
  1. the commit check;
  2. the key and the sent check;
  3. the shallow check (`git rev-parse --is-shallow-repository`);
  4. bundle, `git bundle verify` and `git bundle list-heads`;
  5. record, schema check, move, pins-out.
- [ ] **Step 4:** `bash run-tests.sh acquire`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(acquire): bundle the catalog for the enclave (P1-F1-S5)`.

### Task 6: The `acquire-catalog` job

**Files:**
- Modify: `lab/seed/dmz-acquire/.gitlab-ci.yml`, `lab/seed/dmz-acquire/bin/README.md`
- Test: `lab/seed/dmz-acquire/tests/test_ci.py`

**Interfaces:**
- Consumes: Task 5's CLI; #50's `environment` per job, if it is on the base branch.
- Produces:
  - job `acquire-catalog`, merging `*acquire`, with `resource_group: acquire-catalog`;
  - its `variables`: `{ECO: catalog, ACQUIRE_PY: acquire_catalog.py, ACQUIRE_ONLY: "", CATALOG_DEPTH: ""}`;
  - its `environment: {name: drop/catalog, action: prepare}`;
  - global `CATALOG_DEPTH: "1"`.

- [ ] **Step 1: Failing tests:**
  - `ECOS` in `test_ci.py` gains `catalog`, so every per-job test (order, artifacts, empty check, `--eco $ECO`) covers it. Rename `test_five_jobs_with_resource_groups` to `test_jobs_with_resource_groups`;
  - `test_catalog_job_full_clone`: the template's clone line contains `${CATALOG_DEPTH:+--depth $CATALOG_DEPTH}` and no bare `--depth 1`. The global value is `"1"` and the job's is `""`;
  - `test_catalog_job_environment`: `drop/catalog`, action `prepare`;
  - `test_catalog_job_extra`: `before_script` runs `git --version`. It sets `ACQUIRE_EXTRA` with `--repo /tmp/catalog` and `--source-url https://${CI_SERVER_HOST}/${CATALOG_PROJECT}.git`, and never names `CI_JOB_TOKEN`.
- [ ] **Step 2:** `bash run-tests.sh acquire`. Expected: FAIL.
- [ ] **Step 3:** Add the job and the variable, with a comment block like the other jobs.
  - Say why it clones in full (the enclave checks ancestry), and that its pin is the `catalog/` tree.
  - Name `RESEND=dmz-catalog`.
  - If #50's per-job `environment`s aren't on the base branch yet, add only this job's. Expect a conflict when rebasing onto #50, and keep both.
  - Update `bin/README.md` for six jobs, the catalog pin, and `RESEND=dmz-catalog`.
- [ ] **Step 4:** `bash run-tests.sh acquire`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(acquire): the acquire-catalog job (P1-F1-S5)`.

### Task 7: Intake pieces: the suffix, the import ledger, a GitLab client

**Files:**
- Modify: `lab/seed/intake/bin/intake_drop.py` (`DROP`), `lab/seed/intake/bin/ledger.py`
- Create: `lab/seed/intake/bin/gitlab_api.py`
- Test: `lab/seed/intake/tests/test_plan.py`, `tests/test_ledger.py`, `tests/test_gitlab_api.py` (new)

**Interfaces:**
- Produces:
  - `class GitRemote(workdir, remote_url, token, cafile, user, author_name, author_email, git="git")` in `ledger.py`. It holds today's `_env`, `_redact` and `_run`, plus `_status(*args, cwd=None) -> int` for a git command whose non-zero exit is an answer.
    - `Ledger(GitRemote)` keeps its signature and behaviour, with user `intake-bot`.
  - `Ledger.imports() -> dict[str, dict]` reads `imports/*.json`. `records()` still reads only `drops/`.
  - `Ledger.write_import(record) -> str` writes `imports/<name>.json`, with the same `_SAFE` name check and JSON format as `write`.
  - `gitlab_api.GitLabError(Exception)`, and `GitLab(api_url, project, token, cafile, connect=None)` with:
    - `me() -> int`;
    - `find_open_mr(source_branch) -> dict | None`;
    - `open_mrs(author_id) -> list[dict]`;
    - `create_mr(source_branch, title, description) -> dict`;
    - `note(iid, body)` and `close(iid)`.
  - Every fault (5xx, an unexpected status, a socket error, bad JSON) is a `GitLabError` naming the method and path, never the token.

- [ ] **Step 1: Failing tests:**
  - `test_drop_name_pattern` accepts `drop-20261125-90-catalog` and refuses `drop-20261125-90-catalogx`;
  - `test_imports_round_trip`: against the existing local bare `drops` repo, `write_import` plus `commit_push` show up in a fresh clone's `imports()`, and not in `records()`;
  - all existing `test_ledger.py` tests pass unchanged;
  - in `test_gitlab_api.py`, with a fake `connect` as in `test_nexus.py`:
    - `test_create_mr_body`: `POST /api/v4/projects/supply-chain%2Fcatalog/merge_requests` with `target_branch: main`, `remove_source_branch: true`, `squash: false`; returns `iid` and `web_url`;
    - `test_find_open_mr`: `state=opened` and the encoded `source_branch`;
    - `test_note_and_close`: `PUT …/merge_requests/<iid>` with `state_event: close`;
    - `test_errors_never_show_token`: a 500, a socket error and bad JSON each raise `GitLabError` without the token text. The token goes only in the `PRIVATE-TOKEN` header.
- [ ] **Step 2:** `bash run-tests.sh intake`. Expected: the new tests FAIL.
- [ ] **Step 3:** Make the changes. `gitlab_api.py` follows `nexus.py`'s connection and error pattern, with JSON bodies.
- [ ] **Step 4:** `bash run-tests.sh intake`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(intake): the catalog suffix, the imports ledger and a GitLab client (P1-F1-S5)`.

### Task 8: `bin/catalog_import.py`, the bundle into an MR

**Files:**
- Create: `lab/seed/intake/bin/catalog_import.py`
- Test: `lab/seed/intake/tests/test_catalog_import.py`

**Interfaces:**
- Consumes: `Nexus` (`get`, `download`), `Ledger` (`records`, `imports`, `write_import`, `commit_push`), `GitRemote`, `GitLab` (Task 7).
- Produces:
  - `class Refused(Exception)` with `.code`.
  - `pending(records, imports) -> list[str]`: the `loaded`, unimported `-catalog` drops, oldest first by (date, int(iid)).
  - `read_drop(nexus, drop, workdir) -> dict`. It reads `quarantine-raw/drops/<drop>/SHA256SUMS`, the record, and `index.json`, and downloads the bundle.
    - It needs exactly one `records/catalog/*.json` and one `content/catalog/*` (`REFUSED_BAD_DROP`).
    - The record bytes must match SHA256SUMS, and its fields the Global Constraints (`REFUSED_BAD_RECORD`).
    - The index's quarantine path must be `sha256/<hex>/<name>`, where hex is the record's digest and the downloaded file's sha256 (`REFUSED_HASH`).
    - It returns `{"record", "bundle_path", "bundle_sha256"}`.
  - `class VetCatalog(GitRemote)`, author `catalog-import-bot` <`catalog-import-bot@vet-git01`>. Its methods:
    - `clone()` (full, `main`);
    - `last_imported() -> str | None`: the first `DMZ-Commit:` trailer on `origin/main`. A value that isn't 40 hex is a fault, `BAD_TRAILER`;
    - `load_bundle(path, commit) -> None`: `bundle verify`, `list-heads`, then fetch into `refs/dmz/import` with fsck. It raises `REFUSED_BAD_BUNDLE` or `REFUSED_BUNDLE_HEAD`;
    - `descends(last, commit) -> bool`: false if `last` isn't in the fetched history;
    - `stage(commit, branch) -> bool` (changed?), and `commits(last, commit, limit=200) -> (list[(sha, author, subject)], more)`;
    - `commit(message)` and `push(branch)` (force, no push options).
  - `describe(drop, commit, last, commits, more) -> str` and `make_import_record(drop, status, now, env, **fields) -> dict`. The record's fields are:
    - `schema: 1`, `name`, `status`, `handled_at`, `pipeline_url`;
    - `dmz_commit`, `bundle_sha256`, `last_imported`, `first_import`, `branch`;
    - `mr: {iid, url} | null`, `superseded_by`, and `reason: {code, message} | null`.
  - `run(nexus, ledger, vet, gitlab, dry_run, now, env, workdir) -> int` and `main(argv=None, env=None) -> int`.
    - `main` needs `NEXUS_URL`, `INTAKE_JOB_USER`, `INTAKE_JOB_PASSWORD`, `BUNDLES_URL`, `BUNDLES_TOKEN`, `CATALOG_URL`, `CATALOG_PROJECT`, `CATALOG_TOKEN` and `CI_API_V4_URL`. It also reads `LAB_CA` and `INTAKE_DRY_RUN`.

- [ ] **Step 1: Failing tests.** Fixtures:
  - a "DMZ" repo whose `main` has commits C1, C2, C3 and a full bundle of C3;
  - a vet bare repo whose `main` has `.gitlab-ci.yml` and `catalog/`;
  - `FakeNexus` serving `drops/<drop>/SHA256SUMS`, the record, `index.json` and `sha256/<hex>/<name>`;
  - `FakeLedger` with `imports`, and `FakeGitLab` logging calls.

  The tests:
  - `test_first_import_opens_mr`: one MR from `dmz/<c3[:12]>`.
    - The branch's `catalog` tree equals C3's `catalog` tree, and `.gitlab-ci.yml` is vet's.
    - The trailers are as in Global Constraints. The description says `first import, no ancestry check`.
    - The record is `mr-opened` with `first_import: true`, and the log line is `OK <drop> mr-opened !<iid> <url>`.
  - `test_enclave_only_edit_shows_in_mr`: an extra `catalog/local.yaml` on vet `main` is gone on the branch.
  - `test_descendant_lists_commits_since`: with vet `main` carrying `DMZ-Commit: C1`, the description lists C2 and C3 only.
  - `test_not_descendant_refused`: vet `main` has C3's trailer, and a bundle of C2 is refused `REFUSED_NOT_DESCENDANT`. So is a bundle from unrelated history. No push, no MR, but a record.
  - `test_unchanged_is_no_change`: a no-change record, no push, no MR.
  - `test_bad_bundles_are_refused`, one refusal each:
    - a corrupt byte (`REFUSED_HASH`);
    - a valid bundle under the wrong hash (`REFUSED_HASH`);
    - a shallow `--depth 1` bundle (`REFUSED_BAD_BUNDLE`);
    - a second head, or a head that isn't the record's commit (`REFUSED_BUNDLE_HEAD`);
    - a commit with no `catalog/` (`REFUSED_NO_CATALOG`);
    - two `content/catalog/` files (`REFUSED_BAD_DROP`).
  - `test_older_pending_superseded`: two pending drops, so the newest is imported and the older gets `superseded` with `superseded_by`. After a `refused`, the older stays pending.
  - `test_older_open_mr_closed`: an open bot MR from `dmz/aaaaaaaaaaaa` gets a note naming the new `!<iid>` and is closed. An open MR by another author, or from another branch prefix, is left alone.
  - `test_rerun_after_fault_reuses_open_mr`: `commit_push` fails once. The second run force-pushes the same branch, finds the open MR, opens no second MR, and writes the record.
  - `test_faults_write_no_record`: a `NexusError`, a push failure, a `GitLabError` and a `BAD_TRAILER` each print `ERROR <CODE> …`, exit 1, and write no record.
  - `test_dry_run_writes_nothing`: prints `PLAN import <drop>` and exits 0, with no clone, push, GitLab call or ledger write.
  - `test_nothing_to_import`: prints `NOTHING TO IMPORT` and exits 0.
  - `test_description_neutralises_dmz_text`: subjects `/close`, `/label ~x`, `@all`, three backticks and `x /merge`, and an author with `\x1b[31m`. In the description:
    - every line from DMZ text starts with four spaces;
    - no line starts with `/` or holds a control character;
    - each line is 200 characters or fewer;
    - 250 commits list 200 and say `and 50 more`.
  - `test_main_never_prints_secrets`: as in `test_run.py`, for `CATALOG_TOKEN`, `BUNDLES_TOKEN` and `INTAKE_JOB_PASSWORD`.
- [ ] **Step 2:** `bash run-tests.sh intake`. Expected: FAIL (no module).
- [ ] **Step 3:** Write it. One run:
  1. clone the ledger and vet catalog;
  2. `pending()`, and stop if empty;
  3. take the newest: `read_drop`, `load_bundle`, `last_imported`, `descends`, `stage`;
  4. if changed: `commits`, `commit`, `push`, then `find_open_mr` or `create_mr`, then close older bot MRs from `dmz/*`;
  5. `write_import` for the newest, then each `superseded` one, and one `commit_push`.

  The rules:
  - A `Refused` before step 4 writes a `refused` record and nothing else.
  - Faults write nothing and exit 1. `_clean` every printed line as `intake_drop.py` does.
  - Add the pipeline-API call only if Task 2 Step 2 needed its fallback.
- [ ] **Step 4:** `bash run-tests.sh intake`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(intake): import the DMZ catalog as an MR (P1-F1-S5)`.

### Task 9: The `catalog-import` job and its setup

**Files:**
- Modify:
  - `lab/seed/intake/.gitlab-ci.yml`;
  - `lab/playbooks/intake_job.yml`;
  - `lab/inventory/group_vars/gitlab_servers.yml`.
- Create: `lab/playbooks/tasks/gitlab_bot_token.yml`

**Interfaces:**
- Produces:
  - job `catalog-import`, with `stage: import` (stages `[test, intake, import]`), `tags: [intake]`, `resource_group: intake` and `timeout: 30m`;
  - its rule is `intake-drop`'s with `when: always`, and its script is `python3 -m unittest discover -s tests` then `python3 bin/catalog_import.py`.
  - `tasks/gitlab_bot_token.yml`: input `__bt: {project_id, name, scopes, access_level, file}`, output `__bot_token_value`. It is the current block "The bot token: kept on the control node, made again only when refused", moved out of `intake_job.yml`.
  - group vars:
    - `catalog_import_project: catalog`;
    - `catalog_import_token_file: "{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-catalog-bot-token"`;
    - `catalog_import_url: "{{ gitlab_external_url }}/{{ gitlab_group }}/{{ catalog_import_project }}.git"`.

- [ ] **Step 1:** Write the job, with a comment saying why `when: always` and the shared `resource_group`.
- [ ] **Step 2:** In `intake_job.yml`:
  - include `gitlab_bot_token.yml` twice: `intake-bot` on `bundles` as today, and `catalog-import-bot` on `catalog` with the Global Constraints values;
  - add `CATALOG_URL`, `CATALOG_PROJECT` and `CATALOG_TOKEN` to `__ci_vars`;
  - update the header comment and the Summary.
- [ ] **Step 3: Verify:**
  - in the `acquire-tools` image, parse `lab/seed/intake/.gitlab-ci.yml` with PyYAML and assert the job's keys as above;
  - run `ansible-playbook --syntax-check lab/playbooks/intake_job.yml` through `lab/run-tools.sh` from `~/p1-f1-s5-catalog-inward-lab`;
  - `bash run-tests.sh intake`.

  Expected: no errors, all pass.
- [ ] **Step 4:** Commit: `feat(lab): the catalog-import job, its token and variables (P1-F1-S5)`.

### Task 10: The existing checks and the test-drop helper

**Files:**
- Modify:
  - `lab/playbooks/tasks/acquire_pipeline_read.yml:46` (`__drops` takes `catalog`);
  - `lab/playbooks/acquire_drop_checks.yml:115`;
  - `lab/playbooks/acquire_changed_checks.yml:78-79,532`;
  - `lab/playbooks/files/make_test_drop.py`.
- Test: `lab/playbooks/files/tests/test_make_test_drop.py`

**Interfaces:**
- Produces: `make_test_drop.py <out_dir> <drop> catalog <bundle> <commit>`. It builds `content/catalog/dmz-catalog-<commit12>.bundle`, a schema-valid record with `catalog_commit` set to `<commit>`, and `SHA256SUMS`. It prints the upload order, with SHA256SUMS last.

- [ ] **Step 1: Failing test** `test_catalog_case`: the layout and order as above. The record's digest equals the bundle's sha256, and SHA256SUMS lists both files.
- [ ] **Step 2:** `bash run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3:** Add the case. In the checks:
  - a `RESEND=all` run now also seals `catalog`;
  - S8's run 2 also expects `NOTHING NEW catalog`;
  - the failed-part check lists `catalog` among the kinds that seal.
- [ ] **Step 4:** `bash run-tests.sh helpers`, and `--syntax-check` on the three playbooks. Expected: PASS, no errors.
- [ ] **Step 5:** Commit: `test(lab): the catalog kind in the drop checks and the test-drop helper (P1-F1-S5)`.

### Task 11: `catalog_import_checks.yml`, the story's proof

**Files:**
- Create: `lab/playbooks/catalog_import_checks.yml`, reusing `tasks/acquire_drop_run.yml`, `tasks/acquire_schedule.yml` and `tasks/acquire_intake_poll.yml`. For uploading a test drop from acquire01, copy the blocks at `intake_drop_checks.yml:211-246` and `419-482`.

The playbook runs one pass at a time, chosen with `-e s5_pass=<name>`. Name each check `S5 check N | …`, end each in an `assert`, and print a summary.

| Pass | Acceptance test | What it asserts |
|---|---|---|
| `setup` | — | `catalog-import-bot` is active, Developer, with exactly `api` and `write_repository`. The three variables exist with the right protected and masked flags. |
| `first` (`-e s5_drop=<drop>`) | 1, 2 | The DMZ run's `acquire-catalog` log has `OK sealed <drop>:`. The drop is `loaded`. Its import record is `mr-opened`. |
| `first`, continued | 2 | On a PXE VM clone, the MR branch's `catalog` tree equals the bundle commit's tree. The trailers are right, and the MR's pipeline passed. |
| `nightly` | 1 | The newest scheduled nightly run's `acquire-catalog` log ends with `NOTHING NEW catalog`. |
| `resend` | 4 | Needs `-e s5_go=true`, since it plays a DMZ pipeline. It plays the drop-checks schedule with `RESEND=dmz-catalog`, waits for the intake, and finds `no-change` with no new MR. |
| `older` | 3 | It bundles the DMZ catalog at `<last import>~1`, with full history. It uploads that as `drop-<today>-9<6 digits>-catalog` with `make_test_drop.py`, then plays the intake. The import record is `refused` with `REFUSED_NOT_DESCENDANT`, and no MR opened. |

- [ ] **Step 1:** Write the playbook. In its header, list the passes in the order of Task 13. Set the intake schedule back as it was even on failure, as `intake_drop_checks.yml` does.
- [ ] **Step 2:** `--syntax-check`. Expected: no errors.
- [ ] **Step 3:** Commit: `test(lab): catalog_import_checks.yml for P1-F1-S5`.

### Task 12: Deploy (inline, Claude, Joe merging) — **Live. Waits for S8's proof, #51's and #50's deploy, and Joe's go-ahead. Not across 02:00 UTC.**

- [ ] **Step 1:** Rebase onto the latest `50-scope-secrets`. Force-pushing needs Joe's OK. Run `bash run-tests.sh all`. Copy `lab/` and `catalog/` to `~/p1-f1-s5-catalog-inward-lab` (README step 2, with that folder).
- [ ] **Step 2:** Run Task 2 now if it was held. Check free disk as in Task 2 Step 3.
- [ ] **Step 3: The DMZ catalog's schema MR, by hand.** `gitlab_seed_update` would revert any entry changed in GitLab since the seed, so don't use it here.
  - Clone dmz-git01's `catalog` (CHANGING.md "Before you start"). Copy in only the two schema files and the two test files from Task 3. Check that `git diff --stat` shows only those four.
  - Push a branch and open the MR. **Joe merges.**
  - Its `trigger-acquire` run uses the old acquire code. Expect the usual feed drop and nothing else. Wait for it to end.
- [ ] **Step 4: Intake first** (Claude's call, 2026-11-24: then no `-catalog` drop can arrive before the intake knows the name). Run `intake_job.yml` twice; the second run reports `changed=0`. Then run `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["intake"]}'`. Its MR pipeline runs `unit-tests`. **Joe merges.**
- [ ] **Step 5: Acquire's MR.** Run `gitlab_seed.yml --limit dmz-git01 -e '{"gitlab_seed_update":["acquire"]}' -e gitlab_seed_update_title="acquire: the catalog travels inward (P1-F1-S5)"`. The diff must hold only this story's files. **Joe merges.** A merge to `acquire` starts no run.
- [ ] **Step 6:** Run `catalog_import_checks.yml -e s5_pass=setup`. Expected: pass.

### Task 13: The proof (inline, Claude, Joe merging) — **Live, after Task 12. Not across 02:00 UTC.**

- [ ] **Step 1: Acceptance test 1.** Joe picks a catalog change for dmz-git01: the next real one (#16's version bump fits), or a one-line note in `catalog/CHANGING.md` "Tested so far", made in this repo too. **Joe merges.**
  - Expected: the triggered run's `acquire-catalog` seals one `-catalog` drop. The other kinds say `NOTHING NEW`, except `feed`.
  - If the full clone fails, apply Task 2's fallback by MR.
- [ ] **Step 2: Acceptance test 2.** After the next intake run (scheduled for :17, usually starts about :23, so wait until about :25), run `-e s5_pass=first -e s5_drop=<drop>`. Joe reviews the MR's diff, and the drift the first import shows, then merges it. Any merge method is safe, because the baseline is the `.dmz-import` file.
- [ ] **Step 3: Acceptance test 4.** Run `-e s5_pass=resend -e s5_go=true`. Expected: `no-change`, and no MR.
- [ ] **Step 4: Acceptance test 3.** Run `-e s5_pass=older`. Expected: `refused REFUSED_NOT_DESCENDANT`, and no MR.
- [ ] **Step 5: Acceptance tests 1 and 5.** After the next 02:00 nightly, run `-e s5_pass=nightly`. Then run `intake_reach_checks.yml`. Expected: both pass.
- [ ] **Step 6: Acceptance test 6.** Add two `P1-F1-S5` entries to `lab/tools/screenshots/pages.json`:
  - `01-vet-catalog-import-mr` (site `vet`, the MR's path);
  - `02-dmz-acquire-catalog-run` (site `dmz`, the AT1 pipeline's path).

  Run `lab/tools/screenshots/run.sh P1-F1-S5` from the lab copy. Copy the screenshots into the vault, check that no secret shows, and add captions. Commit `pages.json`: `chore(lab): P1-F1-S5 screenshots`.
- [ ] **Step 7:** Record each pipeline, drop and MR in "Live results" at the end of this plan, and commit.

### Task 14: Docs and the PR

**Files:**
- Modify:
  - `catalog/CHANGING.md`: in the manual table, mark the patch row as replaced. Step 8 becomes "review and merge the import MR". It says where the MR is and what the description says. It says any merge method is safe, because the baseline is the `.dmz-import` file. It says what each `REFUSED_*` means. The patch steps stay, as the fallback when the import is down. Add rows to "If something goes wrong".
  - `cross-enclave-architecture.md`:
    - a dated note at the top;
    - the catalog paragraph (line 93);
    - stage 2 (line 214);
    - the open line at 244, which is now answered.
  - `docs/drops-downstream.md` question 1: answered, with Joe's call and how it was built.
  - `lab/README.md`:
    - step 8: the seed is no longer the only way the catalog arrives;
    - step 12: six kinds, the catalog pin, and `RESEND=dmz-catalog`;
    - step 13: `catalog-import`.
  - `lab/seed/intake/README.md`: the import job, its log lines, `imports/<drop>.json`, faults and verdicts, and the token.
  - The vault, as S8's Task 10 did:
    - the implementation notes' P1-F1-S5 section (decisions, issues, results, story seeds, doc divergences);
    - P1-F1's feature note status;
    - the Kanban card and the log.

- [ ] **Step 1:** Write the changes. Keep every sentence to 30 words or fewer.
- [ ] **Step 2:** Commit: `docs: P1-F1-S5 as built`, then `git push`.
- [ ] **Step 3:** Write the PR body to a scratchpad file. It holds a summary, the plan-time calls, the live results, and `Closes #56`. End it with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** Open the PR with `gh pr create --base 50-scope-secrets --title "feat: the catalog travels inward (P1-F1-S5)" --body-file <file>`.

## Builder check results (filled in by Tasks 1 and 2)

TBD.

## Live results (filled in by Task 13)

Run on 2026-11-26. Ledger: `.superpowers/sdd/2026-11-24-p1-f1-s5-catalog-inward/progress.md`.

**Task 12, deploy.** Joe merged dmz catalog !20, vet intake !7, vet catalog !22 and dmz acquire !14 (13:11 to 13:12 UTC). `catalog_import_checks.yml -e s5_pass=setup` passed after two check-only fixes (`09630cb`).

| Acceptance test | Result |
|---|---|
| AT1, a catalog change crosses | DMZ catalog !21 (#16's validator) merged. Acquire pipeline #206 (run 160) sealed `drop-20261126-160-catalog`; the other kinds said `NOTHING NEW`. |
| AT2, the first import | Intake #333 opened vet catalog !23. `first` checks 3 to 6 passed after a check fix (`becab6d`) and a product fix: the `dmz/*` CI arm didn't trust the lab CA (`4418bc8`, vet catalog !24, then !23 rebased, pipeline #340). Joe merged !23. Its diff was only the two DMZ MRs of the day plus `.dmz-import`. |
| Second import, ancestry live | DMZ !22 (#74) → run 161 → vet !25, "descends from `a0dc60b`". Merged. |
| A real version bump | #16's gitlab-runner 19.6.1: DMZ !23 → run 162 → intake #357 → vet !26, "descends from `7e0f7ae`". Merged; target A went red, then green. |
| AT4, a resend | `resend`: `drop-20261126-163-catalog` (`RESEND=dmz-catalog`) imported as `no-change`; no MR. |
| AT3, an older catalog | `older`: `drop-20261126-9185246-catalog` (DMZ `7e0f7ae`, before the last import `b51b63f`) refused `REFUSED_NOT_DESCENDANT`; no MR. |
| AT5, reach | `intake_reach_checks.yml` passed (ok=22, failed=0). |
| AT1, second half | `nightly`: after the 02:00 UTC nightly of 2026-11-27. Pending. |
| AT6, screenshots | `P1-F1-S5` 01 to 03 in the vault: import MR !25, acquire run #206, the `imports` records. |

**Also proven:** the include's `__tok` replaces `module_defaults`' token (a one-off two-task proof, vet `/user` answered 200).
