# P1-F4-S4 Vetting Record Per File Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The vetting job writes one schema-checked JSON record per stored file, keyed by SHA-256, beside each drop's verdict file on the `vetting` branch of `bundles`.

**Architecture:**
- A new `records.py` in the vetting job turns each drop's verdict (its items, checks and tools) and the run's GitLab facts into records: one per file, per image platform manifest, or per OpenShift archive.
- The job validates each record against `catalog/schema/vetting-record.schema.json` from its catalog clone. It then writes the records and the verdict file in one commit, replacing that drop's old records.
- The map check gets stricter, so every record has a real hash. The schema defines an `approval` block that only P1-F5-S1 fills.

**Tech Stack:** Python 3.12 in the AlmaLinux 10 `vet-tools` image (standard library, PyYAML, and now `python3-jsonschema`), `unittest`, GitLab CE CI on vet-git01 and dmz-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-26-p1-f4-s4-vetting-record-design.md` (approved by Joe, 2026-11-26). Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Base.** Written against the #57 stack at `818bd7d` (draft PR #61, branch `57-drop-evidence`). Before Task 1, merge `main` into `87-p1-f4-s4-vetting-record`, but only after PR #61 has merged. If S2 (#85) or S3 (#86) merged first (the default order is S2, S3, S4), merge after them too. S9 (#82) may merge before or after; it changes only `check_rpm.py`. Then re-check each task's **Interfaces** against the merged code. If something the plan names no longer exists, stop and report. Don't write around it.
- **Sibling fields.** If S2 or S3 added a field to a verdict item beyond `path, kind, sha256, product_id, record_path, checks, verdict, code, notes`, carry it into the record and the schema in Tasks 2 and 4, and say so in the PR. Their check results need nothing new: they are `Check`s.
- **Job images:** AlmaLinux 10, Python 3.12, standard library plus PyYAML and `jsonschema`, from the distro. No pip. No new host script.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python (no PyYAML there). Use `.superpowers/sdd/2026-11-26-87-vetting-record/run-tests.sh` (Task 1). `python docs/as-built/check_pages.py` may run on Windows.
- **P.14:** the vetting job reads quarantine and writes vetting records, nothing else. It writes only the `vetting` branch of `bundles`, as today. Nothing in this story writes to Nexus.
- **Log lines `vetting_checks.yml` parses must not change:** `OK <drop> vetted <p> passed, <r> rejected, <n> not-checkable` and `SUMMARY <n> drops vetted, <m> failed`. New lines are separate: `RECORDS <drop> <n>`, and in a dry run `PLAN <drop> - records <n>`.
- **Record paths:** `records/sha256/<2 hex>/<64 hex>/<drop>/<16 hex>.json` (Joe, 2026-11-27: the 2 hex are the first two of the 64), where the 16 hex are the first 16 of `sha256(drop_path.encode("utf-8"))`. Nothing from the DMZ goes into a path except the drop name, which `DROP` already checks.
- **The schema is read from the catalog clone,** at `<clone>/catalog/schema/vetting-record.schema.json`. The unit tests use the copy at `lab/seed/vetting/tests/fixtures/vetting-record.schema.json`, which a catalog test keeps equal to `catalog/schema/`.
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Joe merges each, or OKs `gitlab_seed_merge=true`. Never run a DMZ change or a check run between **01:40 and 02:20 UTC**. Make vetting changes outside **:47 to :58**, and intake ones outside **:17 to :30**.
- **`vetting_job.yml` turns the schedule off** unless it gets `-e vetting_schedule_active=true`. Every re-run in this plan passes it.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/87-vetting-record-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`).
- **Disk and RAM:** the PXE VM has 4 GB (P.17). Watch its memory during the image build.
- **Commits:** Conventional Commits ending in `(#87)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file with the Write tool and use `git commit -F`. Retry `git push` up to 3 times with a short pause.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **The `vet-tools` image is rebuilt in Task 1,** on the PXE VM only, so the unit tests can use `jsonschema`. It reaches the lab job only in the live task, through `vetting_job.yml`.
2. **`pipeline.source` is an enum of `schedule` and `web`,** the only sources the workflow rules allow. A new source would fail the schema loudly, which is what we want.
3. **GitLab ids are read as integers.** A pipeline variable that isn't a whole number of 1 or more is `ERROR BAD_CONFIG`, before anything is checked.
4. **`records.build` is pure.** It takes the verdict dict and the run facts, and returns `(path, record)` pairs. All writing stays in `vet_drops.run`.
5. **A new read-only check, `vetting_checks.yml --tags records`,** checks one drop's records through the GitLab API. The `negative` check also asserts its record.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A re-vet of a drop whose map check now fails.** Its old `passed` records must go, in the same commit as the new verdict file. Records of the same hash from other drops stay. Task 6, `test_revet_that_fails_map_removes_old_records`.
2. **A failed local write during a re-vet,** when the drop's records are already tracked. The next commit must not delete them. Task 5 (real git), `test_restore_after_failed_write_keeps_tracked_records`.
3. **An odd `product_id` from the DMZ** (too long, uppercase, non-ASCII, a number). It must be `null` in the record, and the drop must still get its records with no fault. Task 4, `test_product_id_outside_id_pattern_is_null`.
4. **Two files with the same bytes in one drop** (two copies of a checksum file). They must get two records, not one overwritten. Task 4, `test_same_bytes_two_paths_two_records`.
5. **A check name, code or tool name no one expected** (from S2 or S3). Every fixture drop of every kind must build records that pass the schema. Task 6, `test_every_fixture_drop_builds_valid_records`.

---

## File Structure

- `catalog/schema/vetting-record.schema.json` (new): the record's contract.
- `catalog/tools/tests/test_vetting_record_schema.py` (new): good and bad records, and the drift test for the vetting project's copy.
- `catalog/README.md`: one line for the new schema.
- `lab/images/vet-tools/Containerfile`: `python3-jsonschema`.
- `lab/inventory/group_vars/all.yml`: the new `vet_tools` digest.
- `lab/seed/vetting/bin/drop_map.py`: the stricter map check.
- `lab/seed/vetting/bin/records.py` (new): subjects, paths, run facts, building and validating records.
- `lab/seed/vetting/bin/gitrepo.py`: record paths, `clear_records`, `restore`.
- `lab/seed/vetting/bin/vet_drops.py`: the wiring, variables, schema load and log lines.
- `lab/seed/vetting/tests/fixtures/vetting-record.schema.json` (new): the test copy.
- `lab/seed/vetting/tests/test_records.py` (new), and changes to `test_drop_map.py`, `test_gitrepo.py`, `test_run.py`.
- `lab/playbooks/vetting_checks.yml`: the `records` tag, and the `negative` tag's record assert.
- Docs: `lab/seed/vetting/README.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`, `docs/drops-downstream.md`.

---

### Task 1: Test runner, and `jsonschema` in `vet-tools`

**Files:**
- Create: `.superpowers/sdd/2026-11-26-87-vetting-record/run-tests.sh` (git-excluded, not committed)
- Modify: `lab/images/vet-tools/Containerfile`, `lab/inventory/group_vars/all.yml` (`bootstrap_built_images.vet_tools`)

**Interfaces:**
- Produces: a `vet-tools` image whose `python3 -c "import jsonschema"` works, pinned by digest, and a runner with targets `catalog`, `vetting` and `all`.

- [ ] **Step 0: Merge `main`** (only after PR #61, and S2 and S3 if they went first): `git fetch && git merge origin/main`. Confirm `lab/seed/vetting/bin/evidence.py` exists. Re-check the Interfaces as Global Constraints says.
- [ ] **Step 1: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-57-drop-evidence/.superpowers/sdd/2026-11-24-57-drop-evidence/run-tests.sh`. Change `WT` to `/c/Users/user/Documents/claude-code/asc-87-p1-f4-s4-vetting-record` and the remote folder to `~/87-vetting-record-test`. Keep the `acquire`, `catalog` and `intake` targets. Add `VET=` (the `vet_tools` tag in `all.yml`'s pin comment) and a `vetting` target that runs `$VET` in `/t/lab/seed/vetting` on `tests`. Re-read all tags from `all.yml` after the merge.
- [ ] **Step 2: Baseline.** Run `bash <runner> all`. Expected: every suite PASS before any change. If one fails, stop and report.
- [ ] **Step 3: Add `python3-jsonschema`** to the first `dnf -y install` line of `lab/images/vet-tools/Containerfile`. Add one line to the header comment: the job validates its vetting records against the catalog's schema (P1-F4-S4).
- [ ] **Step 4: Build it on the PXE VM** from a fresh lab copy at `~/87-vetting-record-lab`: `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=vet_tools`. Run `free -m` on the PXE VM during the build; note the peak. Expected: the build prints a digest and an `inputs-<hash>` tag. Check: `podman run --rm <tag> python3 -c "import jsonschema; print(jsonschema.__version__)"` prints a version. Note the image size before and after (`podman image inspect --format '{{.Size}}'`).
- [ ] **Step 5: Pin it.** Put the new digest in `all.yml` with the comment `# inputs-<hash> (P1-F4-S4: python3-jsonschema)`. Put the new tag in the runner's `VET=` line.
- [ ] **Step 6: Run** `bash <runner> vetting`. Expected: PASS (the same tests, new image).
- [ ] **Step 7: Commit** `build(vetting): add python3-jsonschema to vet-tools (#87)`.

### Task 2: The record schema

**Files:**
- Create: `catalog/schema/vetting-record.schema.json`, `lab/seed/vetting/tests/fixtures/vetting-record.schema.json` (an identical copy), `catalog/tools/tests/test_vetting_record_schema.py`
- Modify: `catalog/README.md` (the list of schemas)

**Interfaces:**
- Produces `vetting-record.schema.json`, Draft 2020-12, `$id` in the same form as the other three. `additionalProperties: false` on every object. Fields and rules as the spec's "The record" and "The schema":
  - Required at the top: `schema_version` (const 1), `subject`, `drop`, `record_path`, `product_id`, `catalog_commit`, `checks`, `verdict`, `code`, `notes`, `tools`, `tools_image`, `vetted_at`, `pipeline`. Optional: `approval`.
  - `$defs`: `sha256` `^[0-9a-f]{64}$`; `commit` `^[0-9a-f]{40}$`; `utc` `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$`; `code` `^[A-Z][A-Z0-9_]*$`; `user` `{login: string minLength 1, id: integer minimum 1}`; `run` `{project: string minLength 1, id: integer ≥1, url: ^https://, job_id: integer ≥1}`.
  - `subject`: `kind` enum `file`, `image`, `ocp-archive`; `sha256`; `drop_path` and `item_path` (strings, minLength 1). `platform` `^[a-z0-9]+/[a-z0-9]+(/[a-z0-9]+)?$`, required for `image` and refused otherwise. `set`, an array (minItems 1) of `{path, sha256}`, required for `ocp-archive` and refused otherwise.
  - `drop`: `^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp))?$`. `record_path`: string or null. `product_id`: null or `^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$`.
  - `checks`: minItems 1; each `{name: ^[a-z0-9][a-z0-9-]*$, result: passed|failed|not-checkable, code, detail: string}`. `passed` needs `code: null`; the others need a `code`.
  - `verdict`: `passed|rejected|not-checkable`, with `code` null only for `passed`. `notes`: array of strings.
  - `tools`: minItems 1 of `{name: ^[a-z0-9][a-z0-9.-]*$, version: string minLength 1}`. `tools_image`: `@sha256:[0-9a-f]{64}$`.
  - `pipeline`: the `run` fields plus `source` (enum `schedule`, `web`) and `started_by` (`user`).
  - `approval`: `{approved_by: user, approved_at: utc, pipeline: run, environment: string minLength 1}`, all required. Its description says only P1-F5-S1 writes it.
  - The top-level description names P1-F4-S4, says the record is unsigned in Phase 1, and says P2-F3 signs it by a detached envelope.

- [ ] **Step 1: Write the failing tests** in `test_vetting_record_schema.py`, modeled on `test_record_schema.py`. Build `FILE`, `IMAGE` and `OCP` example records as module constants. Each bad case is `copy.deepcopy` plus one change, and asserts `ValidationError`:
  - `test_file_image_ocp_examples_are_valid`.
  - `test_approval_block_is_valid` (FILE plus a full `approval`), and `test_approval_missing_environment_fails`.
  - `test_unknown_top_level_field_fails` (`signature: "x"`), and `test_unknown_subject_field_fails`.
  - `test_image_without_platform_fails`, `test_file_with_platform_fails`, `test_ocp_without_set_fails`, `test_ocp_empty_set_fails`.
  - `test_passed_check_with_code_fails`, `test_failed_check_without_code_fails`, `test_rejected_verdict_without_code_fails`.
  - `test_uppercase_sha256_fails`, `test_short_commit_fails`, `test_time_without_z_fails`.
  - `test_product_id_null_is_valid`, `test_product_id_outside_pattern_fails` (`"Product One"`).
  - `test_source_api_fails`, `test_pipeline_id_zero_fails`, `test_pipeline_id_string_fails` (`"42"`), `test_http_url_fails`.
  - `test_no_checks_fails`, `test_no_tools_fails`, `test_tools_image_without_digest_fails`.
  - `test_vetting_project_copy_matches`: the bytes of `lab/seed/vetting/tests/fixtures/vetting-record.schema.json` equal those of `catalog/schema/vetting-record.schema.json`.
- [ ] **Step 2: Run** `bash <runner> catalog`. Expected: the new tests FAIL (no schema file).
- [ ] **Step 3: Write the schema** as in Interfaces, and copy it byte for byte to the fixture path. Add its line to `catalog/README.md`.
- [ ] **Step 4: Run** `bash <runner> catalog`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(catalog): a schema for the vetting record per file (#87)`.

### Task 3: A stricter map check

**Files:**
- Modify: `lab/seed/vetting/bin/drop_map.py` (`read_drop`, `_build_items`)
- Test: `lab/seed/vetting/tests/test_drop_map.py`

**Interfaces:**
- Produces: every `image` item has at least one entry in `images`. Each entry's `digest` matches `^sha256:[0-9a-f]{64}$` and its `platform` matches `^[a-z0-9]+/[a-z0-9]+(/[a-z0-9]+)?$`, with no digest twice in one item. Every `ocp` item has at least one member in `files`. Any breach raises `MapError("BAD_MAP", <message>, [<path>])`.

- [ ] **Step 1: Write the failing tests,** using `build_drop` in `test_drop_map.py`. Each asserts `MapError` with `code == "BAD_MAP"` and the image or folder path in `paths`:
  - `test_image_entry_with_no_digest_is_bad_map` (`[]`);
  - `test_image_digest_not_sha256_is_bad_map` (`"sha512:…"` and `"sha256:ABC"`);
  - `test_image_platform_missing_or_odd_is_bad_map` (missing, `"linux"`, `"Linux/AMD64"`);
  - `test_image_digest_listed_twice_is_bad_map`;
  - `test_ocp_record_with_no_archive_is_bad_map`.
  - And `test_good_image_and_ocp_drops_still_read`: the existing fixtures give the same items as before.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the five new tests FAIL.
- [ ] **Step 3: Add the checks.** Image rules go in `read_drop`'s `images` branch. The `ocp` rule goes in `_build_items`, where `members` is known.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS. If an old test's fixture breaks a new rule, fix the fixture, not the rule, and say which in the commit.
- [ ] **Step 5: Commit** `fix(vetting): a bad image digest, platform or empty archive set fails the map check (#87)`.

### Task 4: `records.py`, building and validating records

**Files:**
- Create: `lab/seed/vetting/bin/records.py`
- Test: `lab/seed/vetting/tests/test_records.py`

**Interfaces:**
- Consumes: `drop_map.Item` (Task 3's guarantees); the verdict dict that `vet_drops.vet_drop` returns (S1's shape).
- Produces:
  - `SCHEMA_FILE = "catalog/schema/vetting-record.schema.json"` (relative to the catalog clone).
  - `class RecordInvalid(Exception)`; `class RunInfoError(ValueError)`.
  - `subjects(item: drop_map.Item) -> list[dict]`. File: `[{kind: "file", sha256, drop_path: item.path}]`. Image: one per `images` entry, `{kind: "image", sha256: <digest hex>, drop_path: item.path, platform}`, sorted by `sha256`. OCP: one per member, `{kind: "ocp-archive", sha256, drop_path: <member path>}`, sorted by `drop_path`.
  - `path_for(drop: str, subject: dict) -> str`: `records/sha256/<sha256[:2]>/<sha256>/<drop>/<sha256(drop_path)[:16]>.json`.
  - `run_info(env: Mapping[str, str]) -> dict`: the `pipeline` block, from `CI_PROJECT_PATH`, `CI_PIPELINE_ID`, `CI_PIPELINE_URL`, `CI_JOB_ID`, `CI_PIPELINE_SOURCE`, `GITLAB_USER_LOGIN` and `GITLAB_USER_ID`. It raises `RunInfoError` for a missing value or an id that isn't a whole number of 1 or more.
  - `build(verdict: dict, pipeline: dict) -> list[tuple[str, dict]]`: one `(path, record)` per subject of every item in `verdict["items"]`. It reads each item's `subjects` (Task 6 adds them). For an `ocp-archive`, `subject.set` is every archive subject of the item, as `{path, sha256}`. `item_path` is the item's `path`. `product_id` is kept only if it matches the catalog id pattern, else `None`. `checks`, `verdict`, `code` and `notes` are copied. `tools`, `tools_image`, `catalog_commit`, `vetted_at` and `drop` come from the verdict. It never sets `approval`. A verdict whose `drop_check.result` is `failed` gives `[]`.
  - `load_validator(schema_path: str) -> Callable[[dict], None]`: reads the file once, builds a `jsonschema.Draft202012Validator`, and returns a function that raises `RecordInvalid` naming the first error's JSON path, never its value.

- [ ] **Step 1: Write the failing tests** in `test_records.py`. Validate against the fixture schema with `load_validator(<tests>/fixtures/vetting-record.schema.json)`. Build items with `drop_map.Item` and verdicts as plain dicts:
  - `test_file_item_gives_one_record`: path `records/sha256/<h[:2]>/<h>/drop-20261125-91-raw/<16 hex>.json`; the record validates; `subject.kind == "file"`.
  - `test_image_item_gives_one_record_per_platform`: two platforms give two records, each with its own `sha256` and `platform`.
  - `test_ocp_item_gives_one_record_per_archive_each_with_the_set`: three archives give three records, each with a `set` of 3 and the item's checks.
  - `test_same_bytes_two_paths_two_records`: two file items with one hash give two different paths in one folder.
  - `test_record_copies_checks_verdict_code_notes_exactly`, and `test_record_carries_tools_commit_time_and_pipeline`.
  - `test_product_id_outside_id_pattern_is_null`: for `"A" * 300`, `"Prod One"`, `"pröd"` and `7`, the record has `product_id is None` and validates.
  - `test_build_never_sets_approval`: no record has the key `approval`.
  - `test_failed_drop_check_gives_no_records`.
  - `test_path_uses_only_hashes_and_the_drop`: a `drop_path` of `"../../x\n"` gives a path matching `^records/sha256/[0-9a-f]{2}/[0-9a-f]{64}/drop-[0-9]{8}-[0-9]+(-[a-z]+)?/[0-9a-f]{16}\.json$`.
  - `test_run_info_reads_gitlab_variables`: `source` `"schedule"`, `started_by == {"login": "root", "id": 1}`, ids are `int`.
  - `test_run_info_missing_or_bad_id_raises` (missing `GITLAB_USER_LOGIN`; `CI_PIPELINE_ID` of `"0"`, `"x"` and `"-3"`).
  - `test_validator_error_names_path_not_value`: a record with `drop_path: "SECRET-TEXT"` and a bad field raises `RecordInvalid` whose text lacks `SECRET-TEXT`.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: FAIL (`records` not found).
- [ ] **Step 3: Write `records.py`** with the Interfaces signatures. A docstring in the module's style names the story and the layout. Copy the id pattern from `catalog-entry.schema.json`, with a comment saying where it is from.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): build and validate a vetting record per file (#87)`.

### Task 5: `gitrepo.py`, record paths, clearing a drop and restoring the clone

**Files:**
- Modify: `lab/seed/vetting/bin/gitrepo.py`
- Test: `lab/seed/vetting/tests/test_gitrepo.py` (uses real git in a temp dir, as today)

**Interfaces:**
- Produces:
  - `write_json(rel, obj)` also accepts `^records/sha256/[0-9a-f]{2}/[0-9a-f]{64}/drop-[0-9]{8}-[0-9]+(-[a-z]+)?/[0-9a-f]{16}\.json$`, when the first folder is the first two characters of the second. Every other name is still refused.
  - `clear_records(drop: str) -> int`: lists the drop's records from git's index (`git ls-files -z -- records/sha256/*/*/<drop>/*`) and removes them with `git rm --cached --sparse`, and deletes the files if they are checked out. It never follows a symlink. Returns how many record files it removed (changed after the final review, 2026-11-27: it no longer walks the working copy). It raises `ValueError` if `drop` doesn't match `DROP`.
  - `restore() -> None`: `git reset --hard HEAD` then `git clean -fdq` in the working copy, so the staged deletions of `clear_records` go too. A git failure raises `GitError`.
  - `discard(rel)` was removed after the final review: nothing calls it.

- [ ] **Step 1: Write the failing tests:**
  - `test_write_accepts_record_paths_and_refuses_others` (`records/sha256/<xx>/<h>/<drop>/../x.json`, uppercase hex, 15 hex, a non-drop folder, the old one-level path, and a split folder that is not the hash's first two digits).
  - `test_clear_records_removes_only_that_drop`: records of hash H from drops A and B; `clear_records(A)` returns 1, and B's file stays.
  - `test_clear_records_then_commit_deletes_in_one_commit`: after a commit with A's records, `clear_records(A)`, write the verdict file, and `commit_push`. The pushed tree has no A records, and there is one new commit.
  - `test_restore_after_failed_write_keeps_tracked_records`: commit A's record, then `clear_records(A)`, make a write fail, call `restore()`, and commit something else. A's record is still in the pushed tree.
  - `test_clear_records_bad_drop_raises`.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Update the module docstring: it now writes `vetting/<drop>.json` and `records/…`.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): write, clear and restore vetting records on the branch (#87)`.

### Task 6: The run writes the records

**Files:**
- Modify: `lab/seed/vetting/bin/vet_drops.py` (`vet_drop`, `run`, `main`, docstring)
- Test: `lab/seed/vetting/tests/test_run.py` (extend `FakeBranch` with `clear_records` and `restore`, and `ENV` with the new variables)

**Interfaces:**
- Consumes: `records.subjects`, `records.path_for`, `records.build`, `records.run_info`, `records.load_validator`, `records.SCHEMA_FILE`, `records.RecordInvalid`, `records.RunInfoError` (Task 4). `GitBranch.clear_records`, `GitBranch.restore` (Task 5).
- Produces:
  - Each item in the verdict file gains `subjects` (from `records.subjects`) and `records` (the `path_for` of each subject). `schema` stays 1.
  - `run(names, ledger, entries, catalog_commit, vbranch, ctx_factory, env, now, cfg, validate, pipeline)`: two new trailing parameters. `validate` is the `load_validator` function; `pipeline` is the `run_info` dict.
  - Per drop: `vet_drop`, then `records.build`, then `validate` on each record, all inside the existing `try`. So a `RecordInvalid` is `ERROR BUG <drop> RecordInvalid`, and nothing is written. Not dry run: `vbranch.clear_records(drop)`, `write_json` for the verdict file and each record, then `commit_push("vetting: %s %s, %d records" % (drop, counts, n))`. An `OSError` in any write calls `vbranch.restore()` and is a per-drop fault, as today. After the `OK` line, print `RECORDS <drop> <n>`. Dry run: after the `PLAN` item lines, print `PLAN <drop> - records <n>`.
  - `main`: `need` gains `CI_PIPELINE_ID`, `CI_PIPELINE_URL`, `CI_PIPELINE_SOURCE`, `CI_JOB_ID`, `CI_PROJECT_PATH`, `GITLAB_USER_LOGIN`, `GITLAB_USER_ID` and `VET_TOOLS_IMAGE`. A `RunInfoError` is `ERROR BAD_CONFIG <text>`, exit 1. After the catalog clone, `load_validator(os.path.join(tmp, "catalog", records.SCHEMA_FILE))`; an `OSError`, a `ValueError` or a `jsonschema.SchemaError` is `ERROR CATALOG <text>`, exit 1.

- [ ] **Step 1: Write the failing tests** in `test_run.py`. Use the real validator on the fixture schema:
  - `test_raw_drop_writes_verdict_and_one_record_per_file_in_one_commit`: the branch got the verdict file and N record files before one `commit_push`, whose message ends `, N records`.
  - `test_verdict_items_list_subjects_and_record_paths`.
  - `test_every_fixture_drop_builds_valid_records`: `raw_drop`, `oci_drop`, `rpm_drop` and the `ocp` fixture each vet with no `ERROR` line, and every record validates.
  - `test_ok_and_summary_lines_unchanged_and_records_line_follows`: the `OK` line matches the regex `vetting_checks.yml` uses (line 435's form), the next line is `RECORDS <drop> <n>`, and `SUMMARY 1 drops vetted, 0 failed` is unchanged.
  - `test_map_changed_writes_verdict_and_no_records`.
  - `test_revet_that_fails_map_removes_old_records`: `FakeBranch` holds A's records. A `VET_AGAIN` run whose map now fails calls `clear_records(A)` before the commit, and writes no record.
  - `test_record_invalid_is_bug_and_writes_nothing`: a validator that raises gives `ERROR BUG <drop> RecordInvalid`, no `write_json` call, and exit 1. The next drop still runs.
  - `test_failed_record_write_restores_and_is_per_drop_fault`.
  - `test_dry_run_builds_and_validates_but_writes_nothing`: `PLAN <drop> - records <n>`, no write, no clear.
  - `test_main_missing_pipeline_variable_is_bad_config` (drop `GITLAB_USER_ID`), and `test_main_bad_pipeline_id_is_bad_config`.
  - `test_main_missing_schema_is_catalog_error`: a catalog clone with no schema file gives `ERROR CATALOG` and exit 1, and nothing is vetted.
  - Update each existing `run(...)` call for the two new parameters. Existing assertions must still pass.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Update the module docstring and the `vetting/<drop>.json` notes in it.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): write a vetting record per file with each verdict (#87)`.

### Task 7: The check playbook

**Files:**
- Modify: `lab/playbooks/vetting_checks.yml`

**Interfaces:**
- Produces:
  - A new tag `records`, read-only, with `-e records_drop=<drop>` (required) and `-e records_source=<schedule|web>` (optional). Through the GitLab API on vet-git01, as the `tonight` tag reads files, it reads `vetting/<drop>.json` from the `vetting` branch. For each item, it reads every path in `records`, and asserts:
    - the path's hash is `subject.sha256`;
    - `verdict` and `code` equal the item's;
    - `catalog_commit` equals the verdict file's;
    - `pipeline.id` is a number, and `pipeline.source` is `records_source` when given;
    - `started_by.login` is not empty;
    - there is no `approval` key.
  - It also asserts the number of records read equals the sum of `subjects`. It prints one line per record: `drop, kind, sha256[:12], verdict, code, started_by.login, source`.
  - The `negative` tag also asserts that the negative drop's one record has verdict `rejected` and code `HASH_MISMATCH`.
- [ ] **Step 1: Add the tag and the assert,** following the file's existing task names (`Records | …`) and its run-stamp and guard patterns. Add the `records` tag to the usage lines at the top.
- [ ] **Step 2: Check the syntax** on the PXE VM: `lab/run-tools.sh ansible-playbook lab/playbooks/vetting_checks.yml --syntax-check`. Expected: no error. Don't run it against the lab yet.
- [ ] **Step 3: Commit** `test(vetting): a check for one drop's vetting records (#87)`.

### Task 8: Docs

**Files:**
- Modify: `lab/seed/vetting/README.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md` (stage 4), `docs/drops-downstream.md` (the Vet and Promote rows)

- [ ] **Step 1: README.** Add "The vetting record" after "The verdict file". Say what a record holds and where it lives (`records/sha256/<xx>/<hex>/<drop>/<path-hash>.json`). Say how to find a file by its hash, what `started_by` means for a schedule and for a manual run, and that `approval` is filled only at promotion. Add `RECORDS` and the new `PLAN` line to "Reading a job log". Add the new variables to "Settings" as GitLab's own. Add the deploy order (schema first) to "Setup".
- [ ] **Step 2: As-built page.** Add a "The vetting record" paragraph and a row to "Lab versus production": in the lab, a scheduled record names the schedule's owner; in production, the owner is a named member of the vetting team, and promotion names the approver. Leave "What was proven" for Task 10.
- [ ] **Step 3: Architecture and downstream.** In stage 4's proof-of-concept paragraph, add one or two sentences on the records, the index and the unsigned Phase 1 state. In `drops-downstream.md`, set the Vet row's records to the new path and the Promote row to "stores the record beside the file and adds `approval`".
- [ ] **Step 4: Run** `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 5: Commit** `docs(vetting): the vetting record per file (#87)`.

### Task 9: LIVE, GATED. Deploy and prove on the lab

**Gates:** PR #61 is merged, and #57's live tasks are done. S2 and S3 are deployed if they went first. Joe has given the go-ahead. Never run a step between 01:40 and 02:20 UTC, and keep vetting steps outside :47 to :58. Run Ansible with `lab/run-tools.sh` from `~/87-vetting-record-lab`, refreshed from the branch (README step 2) before each seed. Seed with `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit <host> -e '{"gitlab_seed_update":["<project>"]}' -e gitlab_seed_update_title="<title>"`. **Joe merges each MR**, or OKs `-e gitlab_seed_merge=true`.

- [ ] **Step 1: Facts the design assumed.** Read, and write each down for the notes:
  - the `vet-drops` schedule's owner (GitLab API, `pipeline_schedules`). The design expects `root`. If it's a person, note it; nothing changes.
  - whether vet-git01's `catalog` main has `.dmz-import`, which means the catalog import (P1-F1-S5) is live;
  - that `VET_TOOLS_IMAGE` is a CI variable that `vet-drops` jobs can read;
  - the `vetting` branch's size: the clone time and `du -sh` of a `--depth 1` clone, on the PXE VM.
- [ ] **Step 2: MR 1, the schema, into the catalog.**
  - If the import is live: seed dmz-git01's `catalog`, titled "catalog: the vetting record schema (P1-F4-S4)". Its merge starts an acquire run; expected green. Its `-catalog` drop is loaded at the next :23, and the import job opens an MR on vet-git01's `catalog`. Joe merges that too.
  - If the import isn't live: seed both catalogs, dmz-git01 first.
  - Check: vet-git01's `catalog` main has `catalog/schema/vetting-record.schema.json`, byte-equal to the branch's.
- [ ] **Step 3: The image and the variables.** Run `lab/run-tools.sh ansible-playbook lab/playbooks/vetting_job.yml -e vetting_schedule_active=true`. Expected: `VET_TOOLS_IMAGE` now names the Task 1 digest, and the schedule is still active.
- [ ] **Step 4: MR 2, the vetting project** (vet-git01, `vetting`), titled "vetting: a record per file (P1-F4-S4)". Its MR pipeline's `unit-tests` must pass. Joe merges it, outside :47 to :58.
- [ ] **Step 5: A manual run.** Pick the newest `loaded` non-catalog drop that has a verdict. Run `vet-drops` on `main` by hand with `VET_AGAIN=<it>`. Expected: `OK`, then `RECORDS <drop> <n>`, then `SUMMARY 1 drops vetted, 0 failed`. Then run `vetting_checks.yml --tags records -e records_drop=<it> -e records_source=web`. Expected: pass, with Joe's (or the runner's) login as `started_by`.
- [ ] **Step 6: A scheduled run.** After the next 02:00 nightly, wait for the intake (:23) and the vetting run (:53). Run `vetting_checks.yml --tags records -e records_drop=<a new drop> -e records_source=schedule`. Expected: pass, with the schedule's owner from Step 1 as `started_by`.
- [ ] **Step 7: The negative test.** Run `vetting_checks.yml --tags negative`. Expected: pass, including its record with `rejected HASH_MISMATCH`.
- [ ] **Step 8: Measure again.** Repeat Step 1's clone time and size. If the size grew by more than 10 MB, note it, and file an issue for the sparse-clone mitigation in the spec's Risks.
- [ ] **Step 9: Screenshots,** one to three, with `lab/tools/screenshots/`, with no secrets visible: one record in the GitLab file view; the `records/sha256/<xx>/<hex>/` folder for a file vetted in two drops, if one exists; the vetting job log with its `RECORDS` line. Save them under the vault's `screenshots/P1-F4-S4/`, and add them to the Screenshots note under the story's ID.

**What Task 9 must prove live** (added after the final review, 2026-11-27). Tick each one off in the notes:

1. **Rebuild `vet-tools`** from the merged Containerfile, after the last sibling merge, and pin the new digest. Check that `import jsonschema` works in it. Note the image size before and after.
2. **Point the variable at the new image.** Re-run `vetting_job.yml -e vetting_schedule_active=true` so `VET_TOOLS_IMAGE` names the new digest. Do this BEFORE the vetting seed MR.
3. **Deploy in this order.** First the schema MR into the dmz-git01 catalog. Then the import MR on vet-git01. Then confirm the schema is on vet-git01's catalog `main`. Only then open the vetting seed MR.
4. **A scheduled run.** Run the `records` tag with `records_source=schedule` on one drop of each kind present. Confirm GitLab fills `GITLAB_USER_*` for a schedule.
5. **A real manual run.** Use "Run pipeline" with `VET_AGAIN`. The record must say `source: web`, and the login must be whoever clicked.
6. **The record folders match the verdict.** After a re-vet, list `records/sha256/<xx>/<hex>/` with the tree API. The count under each `<drop>/` must equal the verdict's `records`.
7. **The other tags.** Run `negative` (`RECORDS <drop> 1`, rejected `HASH_MISMATCH`) and `rerun` (no new commit). Run one dry run, which prints `PLAN <drop> - records <n>`.
8. **Measure the `vetting` branch.** Note its clone time and checkout size, before and after.
9. **Screenshots.** Take one to three, with no tokens: a record in GitLab's file view, and the hash-folder listing.

### Task 10: Record the proof, hand over to P1-F5-S1, and the PR

**Files:**
- Modify: `docs/as-built/04-vetting-recheck.md` ("What was proven"), `lab/seed/vetting/README.md` ("Known limits")
- Vault (by absolute path): [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md), [P1-F5 Promote](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F5%20Promote.md), [P1-F4 Vet](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F4%20Vet.md)

- [ ] **Step 1: As-built rows.** Add one row per live proof (Task 9 Steps 5 to 7), with the pipeline ids. Run `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: The P1-F5-S1 handover.** In the P1-F5 feature note, add an acceptance criterion to S1 with the spec's "What P1-F5-S1 takes over", items 1 to 4. Mark it as added by P1-F4-S4, for Joe's review. In the P1-F4 note, set S4's `Status:` and `Issue:` lines, and say AC2's "stored next to the file" half moved to P1-F5-S1. Move the Kanban card.
- [ ] **Step 3: Implementation notes.** Add a `## P1-F4-S4 Vetting record per file (<date>)` section, in the notes' usual parts (Decisions, Runbook, Issues hit, Result, Story seeds, Doc divergences). Include the facts from Task 9 Step 1, the image size and build peak from Task 1, and the branch sizes.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS. Then commit `docs: record the vetting record proof (#87)` and push.
- [ ] **Step 5: Open the PR.** Write the body to a scratchpad file and run `gh pr create --base main --title "feat(vetting): a vetting record per file" --body-file <file>`. The body covers what changed, the MR order used, the spec's calls for Joe, the plan's calls, and any sibling fields carried over. It has `Closes #87`, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

---

## Self-review

- **Spec coverage:**
  - Goal 1 (record per file): Tasks 4 and 6. Goal 2 (index): Tasks 5 and 6 (the path), proved in Task 9. Goal 3 (schema, validated): Tasks 2, 4 and 6. Goal 4 (unsigned, room to sign): Task 2 (`additionalProperties`, the description). Goal 5 (`approval`): Task 2, and Task 4's `test_build_never_sets_approval`.
  - "What a file is" and the stricter map: Tasks 3 and 4. "Layout and index", re-vet and restore: Tasks 5 and 6. "Where records are validated": Tasks 2 (catalog and drift), 4 (validator), 6 (job, dry run, `ERROR CATALOG`).
  - Unit acceptance criteria 1 to 7: Tasks 3 to 6. Live 8 to 10: Task 9 Steps 5 to 7. Screenshots (11): Task 9 Step 9.
  - "What P1-F5-S1 takes over": Task 10 Step 2. Siblings: Global Constraints (Base, Sibling fields), Task 1 Step 0's re-check.
  - Constraints: log lines (Task 6 test), deploy order (Task 9 Step 2 before Step 4), the schedule flag (Global Constraints, Task 9 Step 3), disk (Task 1 Step 4, Task 9 Steps 1 and 8).
- **Types:** `records.build(verdict, pipeline) -> list[tuple[str, dict]]`, `load_validator(path) -> Callable[[dict], None]`, `run_info(env) -> dict`, `clear_records(drop) -> int` and `restore() -> None` are used with the same names and types in Tasks 4 to 6. `run()`'s two new parameters are named once, in Task 6.
- **Proportion:** the plan gives signatures, rules, test names and exact values, not bodies. The schema's rules are listed because the spec fixes them.
