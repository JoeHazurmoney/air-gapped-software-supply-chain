# P1-F5-S1 Move to the Approved Store Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `promote` stage in the `supply-chain/vetting` pipeline moves each vetted file and image from quarantine to `approved-*`. `auto` items move at once; `approval` items wait for one click by an approver. Every move is checked by hash, and the record and an index go beside it.

**Architecture:**
- `promote-auto` runs after `vet-drops` on a new locked runner (`promote-job`), with the environment `promote/auto`. Only `promote/*` jobs get the promotion credentials.
- It writes `waiting.json` and a generated child pipeline, `follow-up.yml`. The child holds the manual `approve-promotion` and `refuse-promotion` jobs only when items wait, and the triggers to `supply-chain/manifests` (P1-F1-S8).
- One item's move: read and validate the record, copy, read back, store the record, commit the index, delete the quarantine copy. Each step checks first, so a re-run is safe.

**Tech Stack:** Python 3.12 in the AlmaLinux 10.3 `vet-tools` image (standard library, PyYAML, python3-jsonschema), `skopeo`, `git`, `unittest`; GitLab CE CI on vet-git01; Nexus CE 3.98.3 on vet-store01; Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f5-s1-approved-store-design.md`. Read it first. It is the authority where this plan is silent. Joe's answers to its six Calls come first; where Joe picked another option, the spec says what changes.

**Base:** `main` after P1-F4-S3 (`86-p1-f4-s3-catalog-match`), P1-F4-S4 (`87-p1-f4-s4-vetting-record`) and P1-F4-S7 (G3) have merged. P1-F1-S8 (G5) need not have merged; the trigger then lands on a project that ignores it, and Task 9 waits for S8 before AC14.

## Global Constraints

- **Vetting build order (batch overview):** P1-F4-S6, then P1-F4-S5, P1-F4-S7, P1-F5-S1 and P1-F5-S2. They share the vetting CI, `vet_drop` and the `vet-tools` image. This story goes after P1-F4-S7 merges. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools to `vet-tools`.
- **Task 1 comes first and can stop the story.** If an Interface it checks differs, stop and report. Don't write around it.
- **Job image:** `vet-tools` (AlmaLinux 10.3, Python 3.12, PyYAML, python3-jsonschema, skopeo). No new image for S1. No pip anywhere. Host scripts use the distro's `python3`.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python. Use `.superpowers/sdd/2026-11-27-p1-f5-s1-approved-store/run-tests.sh` (Task 1). `python docs/as-built/check_pages.py` may run on Windows.
- **The vetting job never gets a write path.** `vet_drops.py` and its modules must not import `approved.py`, `image_move.py` or `promote.py`. A test checks this (Task 7).
- **Nothing is deleted from quarantine until the approved copy, its record and its index entry are all in place and checked.**
- **`failed` items never move.** `not-checkable` moves only with an approval (spec Call 3).
- **Codes** (each printed as `CODE <hex12> <detail>` and kept in `promote-report.json`):
  - outcomes (exit 0): `PROMOTED`, `ALREADY_APPROVED`, `KEEP`, `SKIP ocp`, `STALE`, `WAITING`, `REFUSED`, `PLAN` (a dry run says what it would do and writes nothing);
  - item faults (that item stops, the rest go on, exit 1 at the end): `RECORD_INVALID`, `HASH_MISMATCH`, `READBACK_MISMATCH`, `NOT_PROMOTABLE`, `FAULT` (an item fault: a transient Nexus, git, skopeo or disk fault on that item, retried by the next run);
  - run faults (stop at once, exit 1): `APPROVED_DIFFERS`, `NOT_AN_APPROVER`, `BAD_CONFIG`.
- **Values pinned by this plan:** `promotion_runner_memory_mb: 768`; job `timeout: 1h`; docker cleanup cron `0 25 2 * * ?`; `HEX12 = 12` (log prefix only).
- **Live work is gated** (Task 9). Joe gives the go-ahead. Never run a check or change between 01:40 and 02:20 UTC. Avoid :47 to :58 (vetting) and :17 to :30 (intake).
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Claude may merge GitLab MRs.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/p1-f5-s1-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`).
- **Commits:** Conventional Commits ending in `(#TBD)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **`approved.Writer` subclasses the read-only `nexus.Nexus`.** The read-only module stays as it is, and the vetting job never imports the subclass.
2. **The image move is its own module, `image_move.py`.** It writes a two-host `auth.json` in the job's temp dir, so no password is on a command line.
3. **"Not yet vetted" means** a drop on the `drops` ledger branch with status `loaded` and no `vetting/<drop>.json` on the `vetting` branch. The keep check reads that drop's `drops/<drop>/index.json` from quarantine.
4. **The promote stage clones the catalog `main`** only for the two schemas. It doesn't re-check the catalog; vetting did that.
5. **`PROMOTION_APPROVERS` is a space-separated list of GitLab logins.** The lab sets `root`. Task 1 checks which person accounts vet-git01 has.
6. **The approve job takes an optional `PROMOTION_SKIP`** (space-separated 12-hex prefixes) when run by hand. Those items are left waiting, so one bad item needn't block the rest.
7. **The as-built page is a new `docs/as-built/06-promote.md`.** Stage 5 is its own stage in the architecture.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A crash between steps.** A re-run must finish the move and never delete the only copy. Task 6, `test_rerun_after_crash_at_each_step`.
2. **Different bytes already at the approved path.** Stop, exit 1, delete nothing. Task 6, `test_approved_differs_stops_and_deletes_nothing`.
3. **A shared quarantine copy.** It's kept while an unvetted drop lists it. Task 5, `test_kept_when_an_unvetted_drop_lists_it`.
4. **The approver's list goes stale.** A changed record is skipped. Task 6, `test_changed_record_is_stale`.
5. **Credentials leak into logs.** Passwords and tokens never appear in output or in `promote-report.json`. Task 3, `test_password_never_in_argv_or_output`; Task 6, `test_report_has_no_secrets`.
6. **The vetting job sees promotion variables.** Only promote jobs carry an environment. Task 7, `test_only_promote_jobs_have_an_environment`.

---

## File Structure

- Create: `lab/seed/vetting/bin/approved.py` (Nexus writes, for the promotion user only)
- Create: `lab/seed/vetting/bin/image_move.py` (skopeo copy between the two docker repos, and the read back)
- Create: `lab/seed/vetting/bin/promo_index.py` (index entries and refusals)
- Create: `lab/seed/vetting/bin/qrefs.py` (is a quarantine copy still needed by an unvetted drop)
- Create: `lab/seed/vetting/bin/followup.py` (renders `follow-up.yml`)
- Create: `lab/seed/vetting/bin/promote.py` (the job: `auto`, `approve`, `refuse`)
- Create: tests `lab/seed/vetting/tests/test_approved.py`, `test_image_move.py`, `test_promo_index.py`, `test_qrefs.py`, `test_followup.py`, `test_promote.py`
- Create: `catalog/schema/promotion-entry.schema.json`, `catalog/tools/tests/test_promotion_entry_schema.py`, fixture copy `lab/seed/vetting/tests/fixtures/promotion-entry.schema.json`
- Modify (spec Call 4 (a) only): `catalog/schema/vetting-record.schema.json` and its fixture copy, `approved_by` gains the policy form
- Modify: `lab/seed/vetting/.gitlab-ci.yml`, `lab/seed/vetting/tests/test_ci.py`, `lab/seed/vetting/README.md`
- Modify: `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/group_vars/nexus_servers.yml`, `lab/playbooks/nexus.yml`
- Create: `lab/playbooks/promotion_job.yml`, `lab/playbooks/promotion_checks.yml`
- Modify: `lab/tools/screenshots/pages.json`, `lab/README.md` (new section 16)
- Create: `docs/as-built/06-promote.md`. Modify: `cross-enclave-architecture.md` (stage 5), `docs/drops-downstream.md` (question 7's "moved by tag")
- Create (git-excluded): `.superpowers/sdd/2026-11-27-p1-f5-s1-approved-store/run-tests.sh`

---

### Task 1: The gate, and the test runner

**Files:** none committed. Create `.superpowers/sdd/2026-11-27-p1-f5-s1-approved-store/run-tests.sh`.

- [ ] **Step 1: Merge `main`** into the story branch. Confirm P1-F4-S3, P1-F4-S4 and P1-F4-S7 are on `main` (`git log --oneline main` names each issue). If S7 isn't merged, stop and report.
- [ ] **Step 2: Re-check every Interface** the spec names. Stop and report any difference:
  - `lab/seed/vetting/bin/records.py` has `load_validator`, `subjects`, `path_for`, `RecordInvalid`, and the layout `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json`.
  - `catalog/schema/vetting-record.schema.json` has `approval` with `approved_by`, `approved_at`, `pipeline`, `environment`. Note which form Joe chose for Call 4.
  - S7's `decision` block: its field names and values. Write them into `promote.decision_of` (Task 6). If S7 differs from the spec's assumption only in names, adapt; if it differs in meaning, stop.
  - `lab/inventory/group_vars/nexus_servers.yml`: `approved-raw` and `approved-docker` are ALLOW_ONCE; role `sc-promotion` and user `promotion` exist; ports 5002 and 5003.
  - `lab/seed/intake/bin/intake_drop.py`: files at `sha256/<sha>/<basename>`; images at `<product_id>:<16 hex>`; `drops/<drop>/index.json` with `files` and `images`.
  - `lab/seed/vetting/.gitlab-ci.yml`: `vet-drops` has `resource_group: vetting`, tag `vet-job`, and no `environment`.
  - Nexus 3.98.3's docker cleanup task type id. Read it from `GET /service/rest/v1/tasks/types` as admin on the PXE VM (read-only). Write it in `nexus_servers.yml` in Task 8.
- [ ] **Step 3: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-87-p1-f4-s4-vetting-record/.superpowers/sdd/2026-11-26-p1-f4-s4-vetting-record/run-tests.sh`. Change `WT` to this story's worktree and the remote folder to `~/p1-f5-s1-test`. Re-read the image tags from `lab/inventory/group_vars/all.yml`.
- [ ] **Step 4: Run** `bash <runner> all`. Everything passes before any change.

### Task 2: The index schema

**Files:** `catalog/schema/promotion-entry.schema.json`, `catalog/tools/tests/test_promotion_entry_schema.py`, `lab/seed/vetting/tests/fixtures/promotion-entry.schema.json`. With Call 4 (a): `catalog/schema/vetting-record.schema.json` and its fixture.

**Interfaces:** the entry fields in the spec's Interfaces table, including `size_bytes`, `platform` (images; no `index_digest`, Ruling H) and `gpg_key` (RPMs), which P1-F1-S8 reads. `kind` is `file`, `image` or `ocp-archive`. `approved` is `{repository: "approved-raw", path}` or `{repository: "approved-docker", ref, tag}`. `seen` items are `{drop, record_path, record_sha256, at}`. `additionalProperties: false` everywhere.

- [ ] **Step 1: Failing tests:**
  - `test_file_entry_is_valid`: a full file entry validates.
  - `test_image_entry_needs_ref_and_tag`: an image entry without `ref`, `tag` or `platform` fails.
  - `test_rpm_entry_carries_gpg_key`: an RPM entry without `gpg_key` fails.
  - `test_unknown_field_is_refused`: an extra field fails.
  - `test_sha256_is_64_hex`: an upper-case or short hash fails.
  - With Call 4 (a), `test_policy_approval_is_valid`: `approved_by: {"policy": "<40 hex>"}` validates, and `{"policy": "x"}` fails.
- [ ] **Step 2: Run, see them fail.** `bash <runner> catalog`.
- [ ] **Step 3: Write the schema.** Keep `$defs` names like the S4 schema's (`user`, `run`, `utc`). Copy it to the fixture.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(catalog): schema for the promotion index entry (#TBD)`.

### Task 3: Nexus writes (`approved.py`)

**Files:** `lab/seed/vetting/bin/approved.py`, `lab/seed/vetting/tests/test_approved.py`.

**Interfaces:**
```python
class Conflict(NexusError): ...            # HTTP 409 on PUT
class Writer(nexus.Nexus):
    def put(self, repo: str, path: str, src: str) -> None
    def sha256_of(self, repo: str, path: str) -> str | None        # streams a GET; None on 404
    def find_asset(self, repo: str, path: str) -> dict | None       # search/assets?repository=&name=
    def find_by_sha256(self, repo: str, hex64: str) -> list[dict]   # search/assets?repository=&sha256=
    def delete_asset(self, asset: dict, expect_repo: str, expect_sha256: str) -> None # refuses if repository or checksum.sha256 differs
```

- [ ] **Step 1: Failing tests** (use the fake server from `tests/test_nexus.py`):
  - `test_put_sends_the_file`: the fake gets the bytes at `/repository/<repo>/<path>`.
  - `test_put_409_is_conflict`: a 409 raises `Conflict`.
  - `test_sha256_of_streams_and_hashes`: a 3 MB body hashes right, and a 404 gives `None`.
  - `test_find_by_sha256_follows_continuation`: two pages of results are joined.
  - `test_delete_refuses_other_checksum`: a mismatched `checksum.sha256` raises, and no DELETE is sent.
  - `test_password_never_in_argv_or_output`: errors never hold the password.
- [ ] **Step 2: Run, see them fail.** `bash <runner> vetting`.
- [ ] **Step 3: Implement.** Reuse `nexus.Nexus._call`. Paths are quoted the way the intake's `nexus.py` quotes them.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(vetting): a Nexus writer for the promotion user (#TBD)`.

### Task 4: The image move (`image_move.py`)

**Files:** `lab/seed/vetting/bin/image_move.py`, `lab/seed/vetting/tests/test_image_move.py`.

**Interfaces:**
```python
def write_authfile(workdir: str, hosts: list[str], user: str, password: str) -> str
def copy(src_ref: str, dest_ref: str, authfile: str, certdir: str, run=subprocess.run) -> None
    # skopeo copy --preserve-digests --authfile <f> --src-cert-dir/--dest-cert-dir <d> docker://src docker://dest
def verify(ref_by_digest: str, digest: str, authfile: str, certdir: str, run=subprocess.run) -> list[str]
    # inspect --raw must hash to digest; returns the blob digests, each checked by HEAD
def present(ref_by_digest: str, ...) -> bool   # for "already approved"
```

- [ ] **Step 1: Failing tests** (a fake `run`):
  - `test_copy_preserves_digests`: the argv has `--preserve-digests` and no password.
  - `test_verify_rejects_other_digest`: a raw manifest that hashes to something else raises `HASH_MISMATCH`.
  - `test_verify_heads_every_blob`: config and every layer are checked; one 404 raises.
  - `test_authfile_is_0600`: the file mode is 0600, and it sits in the workdir.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Blob HEADs go through `/v2/<name>/blobs/<digest>` on port 5003 with the same creds.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(vetting): copy and check an image into approved-docker (#TBD)`.

### Task 5: Index entries and the keep check (`promo_index.py`, `qrefs.py`)

**Files:** the two modules and `test_promo_index.py`, `test_qrefs.py`.

**Interfaces:**
```python
# promo_index.py
def entry_path(hex64: str) -> str                         # approved/sha256/<xx>/<hex>.json
def refusal_path(hex64: str, drop: str, path_hash: str) -> str
def new_entry(record: dict, approved: dict, record_loc: dict, commit: str, run: dict) -> dict
def add_seen(entry: dict, record: dict, record_sha256: str, at: str) -> dict
def record_location(record: dict) -> str                  # records/sha256/<hex>/<drop>.<path-hash>.json
# qrefs.py
def needed_by(target: str, this_drop: str, ledger: dict, verdicts: set, read_index) -> str | None
    # target is a quarantine-raw path or "<pid>@sha256:<hex>"; returns the first unvetted drop that lists it
```

- [ ] **Step 1: Failing tests:**
  - `test_entry_path_two_level`: `ab12…` gives `approved/sha256/ab/ab12….json`.
  - `test_new_entry_validates`: against the Task 2 schema.
  - `test_add_seen_is_idempotent`: the same drop twice gives one `seen` item.
  - `test_record_location_uses_s4_path_hash`.
  - `test_kept_when_an_unvetted_drop_lists_it`.
  - `test_not_kept_when_that_drop_has_a_verdict`.
  - `test_this_drop_never_counts`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(vetting): index entries and the shared-copy check (#TBD)`.

### Task 6: The promote job (`promote.py`, `followup.py`)

**Files:** the two modules, `test_promote.py`, `test_followup.py`.

**Interfaces:**
```python
# promote.py
def decision_of(record: dict) -> str | None          # "auto", "approval", "blocked" or None (S7's block)
def promotable(record: dict, mode: str) -> bool      # mode "auto" or "approve"; Call 3's rule
def select_auto(records: list, index) -> list        # every unfinished auto item
def approval_block(env: dict, mode: str, policy_commit: str | None) -> dict
def move_item(ctx, record: dict) -> str              # returns an outcome code; raises on a run fault
def run(argv: list, env: dict) -> int                # argv[0] in {"auto", "approve", "refuse"}
# followup.py
def render(promoted: bool, waiting: list, parent_pipeline_id: str) -> str
```
`ctx` holds the `Writer`, the image-move settings, the index `GitBranch`, the ledger and verdict readers, and the validators. `ocp-archive` records return `SKIP ocp` (S2 fills that in).

- [ ] **Step 1: Failing tests**, with fakes for Nexus, skopeo and git:
  - `test_auto_moves_passed_file`: copy, read back, record, index, then delete, in that order.
  - `test_auto_moves_passed_image`.
  - `test_failed_never_moves`, `test_blocked_never_moves` and `test_not_checkable_needs_approval`.
  - `test_rpm_brings_its_gpg_key`: the drop's `gpg-key` evidence lands at `approved-raw` `sha256/<key hex>/gpg-key.asc`, and the entry's `gpg_key` names it. The evidence stays in quarantine.
  - `test_wrong_hash_in_quarantine_is_hash_mismatch`: nothing is written to approved.
  - `test_approved_differs_stops_and_deletes_nothing`.
  - `test_already_approved_adds_seen_and_deletes_copy`.
  - `test_rerun_after_crash_at_each_step`: a crash is injected after each of the six steps. A second run ends with one approved copy, one record, one entry, and no quarantine copy.
  - `test_keep_logs_and_keeps`.
  - `test_ocp_is_skipped`.
  - `test_approve_refuses_non_approver`: `GITLAB_USER_LOGIN` not in `PROMOTION_APPROVERS` exits 1 with `NOT_AN_APPROVER` before any read.
  - `test_changed_record_is_stale`.
  - `test_promotion_skip_leaves_item_waiting`.
  - `test_refuse_writes_refusal_and_moves_nothing`.
  - `test_dry_run_writes_nothing`: `VET_DRY_RUN=true` sends no PUT, DELETE or push.
  - `test_approval_block_for_person_and_policy`: both validate against the S4 schema.
  - `test_report_has_no_secrets`.
  - In `test_followup.py`: `test_only_auto`, `test_waiting_only`, `test_both`, `test_nothing`, and `test_child_fetches_waiting_from_parent` (`needs: [{pipeline: $PARENT_PIPELINE_ID, job: promote-auto}]`).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Read records from a clone of the `vetting` branch at the commit `vet-drops` pushed. `waiting.json` holds `{record_path, record_sha256, sha256, kind, product_id, reasons}` per item.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(vetting): promote vetted items to approved (#TBD)`.

### Task 7: The pipeline (`.gitlab-ci.yml`)

**Files:** `lab/seed/vetting/.gitlab-ci.yml`, `lab/seed/vetting/tests/test_ci.py`, `lab/seed/vetting/README.md`.

**Interfaces:**
- Stages: `vet`, `promote`, `follow-up`.
- `promote-auto`:
  - `stage: promote`, `tags: [promote-job]`, `resource_group: vetting`;
  - `environment: {name: promote/auto, action: prepare}`, `timeout: 1h`;
  - the same `rules` as `vet-drops`, and `image: $VET_TOOLS_IMAGE`;
  - artifacts: `waiting.json`, `follow-up.yml` and `promote-report.json`, kept 30 days.
- `follow-up`: `trigger: {include: [{artifact: follow-up.yml, job: promote-auto}]}`, with no `strategy: depend`, and `variables: {PARENT_PIPELINE_ID: $CI_PIPELINE_ID}`. P1-F4-S6's catalog pipeline waits on this pipeline, so it must not wait for a click.
- Child jobs (rendered by `followup.py`):
  - `approve-promotion`: `when: manual`, `allow_failure: true`, env `promote/approved`;
  - `refuse-promotion`: `when: manual`, `allow_failure: true`, env `promote/refused`;
  - `propose-manifests-auto` and `propose-manifests-approved`: `trigger: {project: supply-chain/manifests, branch: main}`, with `PROMOTED_COMMIT` and `PROMOTED_FROM`;
  - `nothing-to-do`.

- [ ] **Step 1: Failing tests** in `test_ci.py`:
  - `test_only_promote_jobs_have_an_environment`: `vet-drops` has none, and `promote-auto` has `promote/auto`.
  - `test_promote_job_tags_only_promote_job`.
  - `test_promote_job_shares_resource_group`.
  - `test_promote_rules_match_vet_rules` (so `$CI_PIPELINE_SOURCE == "pipeline"` from P1-F4-S6 is in both).
  - `test_follow_up_does_not_wait_on_the_child`: no `strategy` on `follow-up`, and the manual jobs are `allow_failure: true`.
  - `test_vet_drops_never_imports_writers`: a scan of `vet_drops.py`'s import closure finds no `approved`, `image_move` or `promote`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Add a "Promotion" section to the project README, with the approver's three steps.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit:** `feat(vetting): a promote stage after vet-drops (#TBD)`.

### Task 8: The lab (runner, identity, variables, docker cleanup, checks)

**Files:** `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/group_vars/nexus_servers.yml`, `lab/playbooks/nexus.yml`, `lab/playbooks/promotion_job.yml`, `lab/playbooks/promotion_checks.yml`, `lab/README.md`.

**Interfaces** (new variables):
- the runner:
  - `promotion_runner_name: "{{ inventory_hostname }}-promotion"`, `promotion_runner_container: gitlab-runner-promotion`;
  - `promotion_runner_dir: /var/lib/gitlab-runner-promotion`, `promotion_runner_tags: [promote-job]`, `promotion_runner_memory_mb: 768`.
- the project and bot:
  - `promotion_project: promotions`, `promotion_bot: promotion-bot`;
  - `promotion_bot_token_file: "{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-promotions-bot-token"`.
- `promotion_approvers: [root]`, `promotion_job_user: promotion`.
- `nexus_docker_cleanup_cron: "0 25 2 * * ?"`, `nexus_docker_cleanup_type: <from Task 1>`.
- CI variables on `vetting`, all with `environment_scope: "promote/*"`:
  - `PROMOTION_USER`, `PROMOTION_PASSWORD` (masked);
  - `PROMOTIONS_TOKEN` (masked);
  - `PROMOTION_APPROVERS`.
  - The password and the token are also protected.

- [ ] **Step 1:** `promotion_job.yml` mirrors `vetting_job.yml`'s shape and reuses its tasks:
  - `tasks/gitlab_runner_token.yml` for the locked project runner;
  - `tasks/gitlab_project.yml` for `supply-chain/promotions`, with `main` protected, push for Developers;
  - `tasks/gitlab_bot_token.yml` for `promotion-bot`, a Developer on `promotions` only;
  - the scoped variables, set through the API with `filter[environment_scope]`.
- [ ] **Step 2:** `nexus.yml` creates the docker cleanup task for `quarantine-docker` if it's missing.
- [ ] **Step 3:** `promotion_checks.yml`, tags `setup` and `separation`:
  - `setup`: the runner is online, locked and tagged; the variables exist with scope `promote/*`; the task exists.
  - `separation`: the `vetting` user gets 403 on a PUT to `approved-raw`, and is denied a `skopeo copy` into 5003. The `promotion` user gets 403 on a PUT to `quarantine-raw`. Each `PROMOTION_*` variable's `environment_scope` is `promote/*`, read through the variables API. GitLab never hands a scoped variable to a job with no environment.
- [ ] **Step 4:** Syntax-check both playbooks on the PXE VM: `lab/run-tools.sh ansible-playbook --syntax-check`.
- [ ] **Step 5:** Add `lab/README.md` section 16, "Promotion: P1-F5-S1", with the run order of Task 9.
- [ ] **Step 6: Commit:** `feat(lab): the promotion runner, identity and checks (#TBD)`.

### Task 9: LIVE, GATED: deploy and prove

Joe gives the go-ahead. Outside :47 to :58, :17 to :30 and 01:40 to 02:20 UTC. Run from `~/p1-f5-s1-lab` on the PXE VM.

- [ ] **Step 1: Measure first.** Record free disk on vet-store01 (`df -h /nexus-data`) and free memory on vet-git01 (`free -m`).
- [ ] **Step 2: If the vet-tools image changed** (S4's jsonschema), build and pin it: `built_images.yml -e built_image=vet_tools`.
- [ ] **Step 3: Deploy, in order:**
  1. `lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml --limit vet-store01`
  2. `lab/run-tools.sh ansible-playbook lab/playbooks/promotion_job.yml`
  3. `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'`, then merge the seed MR.
  4. If Call 4 (a): the catalog schema change reaches vet-git01 by the catalog import (`catalog/CHANGING.md`).
  5. `lab/run-tools.sh ansible-playbook lab/playbooks/promotion_checks.yml --tags setup`
- [ ] **Step 4: Dry run.** Run the vetting pipeline from the web with `VET_DRY_RUN=true` and `VET_AGAIN=<the three drops>`. See a `PLAN` line per item and no writes.
- [ ] **Step 5: The proof** (spec "The live proof", steps 2 to 7). Record each AC's evidence: the REST call and its answer, the job URL.
- [ ] **Step 6: Separation:** `promotion_checks.yml --tags separation`.
- [ ] **Step 7: Screenshots.** Add the three `P1-F5-S1` entries to `lab/tools/screenshots/pages.json`, then run `lab/tools/screenshots/run.sh` on the PXE VM. Check that no secret is visible. Copy them to the vault and caption them in `Screenshots.md`.
- [ ] **Step 8: Measure again.** Free disk after the 02:25 cleanup and 02:30 compact, the next day.
- [ ] **Step 9: Commit** the `pages.json` entries: `test(lab): screenshots of the first promotion (#TBD)`.

### Task 10: Docs

- [ ] Write `docs/as-built/06-promote.md` with the headings `check_pages.py` asks for. Run `python docs/as-built/check_pages.py`.
- [ ] Update `cross-enclave-architecture.md` stage 5: a move by hash, not "moved by tag"; the CE approval stand-in; the index project.
- [ ] Update `docs/drops-downstream.md` question 7: answered.
- [ ] Update the vault implementation notes for P1-F5-S1: what was measured, the Calls as Joe answered them, and the live evidence.
- [ ] Commit: `docs: promotion to the approved store (#TBD)`.

### Task 11: Finish

- [ ] Run `bash <runner> all` one last time; all pass.
- [ ] `python docs/superpowers/sync_to_vault.py`.
- [ ] Push the branch. Write the PR body to a file, then run `gh pr create --title "feat(vetting): move vetted items to the approved store (P1-F5-S1)" --body-file <file>`.
  - The body says `Closes #TBD`, lists the six Calls with Joe's answers and the plan's seven calls, and links the screenshots.
  - It ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] Only Joe merges the PR.

---

## Self-review

- **Spec coverage.**
  - AC1, AC2, AC4, AC6 and AC13: Task 6 and Task 9.
  - AC3 and AC5: Tasks 3 and 9.
  - AC7: Tasks 7, 8 and 9.
  - AC8 to AC12: Tasks 6 and 9.
  - AC14: Task 9, once S8 is merged.
  - AC15: Tasks 9 to 11.
- **Interfaces.** Every name another group relies on is in the spec's table, and Task 1 re-checks every name this story relies on.
- **Gaps that are known and named.**
  - OpenShift archives are skipped (S2).
  - Rejected items are never cleaned up.
  - The index could later hold a "to do" list instead of a scan of all records.
- **Order risk.** If S7 isn't merged, Task 1 stops the story. S8 not merged only delays AC14.
