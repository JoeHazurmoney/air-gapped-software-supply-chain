# P1-F1-S8 Manifest Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After promotion, a job resolves every target manifest against the approved store into `lockfiles/<target>.resolved.yaml`. `manifest-bot` then opens or updates one MR per affected target on `manifests`, and moves pins to the newest fully approved version. A `check-lock` job gates the merge.

**Architecture:**
- A new GitLab project `supply-chain/release` (seed `lab/seed/release/`) holds the code and the `propose-locks` job. It runs on a locked project runner on vet-git01, in a new `release-tools` image.
- Pure modules (`vercmp`, `lockfile`, `approved_index`, `resolve`, `manifest_edit`, `check_lock`, `mr_text`) do the work and are unit-tested. `gitops.py` wraps git. `propose_locks.py` wires them to git, GitLab and Nexus.
- The `manifests` pipeline gains `check-lock` (no secrets), a manual `relock` trigger, and a `propose-locks` bridge that passes G4's trigger on to `release`.

**Tech Stack:** Python 3.12 in AlmaLinux 10.3 (`release-tools`: python3, python3-pyyaml, git-core, skopeo), `unittest`, GitLab CE 19.6.1 CI on vet-git01, Nexus CE 3.98.3 REST (read only), Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f1-s8-manifest-bot-design.md`. Read it first. It is the authority where this plan is silent. Where the spec carries a "Changed by pre-flight" note, the note wins.

## Pre-flight amendments (2026-11-29)

A conflict scan compared this plan with what P1-F5-S1 built. Its findings are in `.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/preflight.md` (C1 to C13, D1 to D14, P3-1 to P3-14). Joe's rulings are in the ledger, `.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/progress.md`, section "Pre-flight". Each task below already carries the rulings that touch it. The list:

- **Ruling A:** this branch is stacked on P1-F5-S1's branch (PR #145). Expect a rebase when #145 merges.
- **Ruling B:** every "Recommended ruling" in `preflight.md` is adopted as written, except where C to F and H below say otherwise.
- **Ruling C (D1, D6, D12):** an image entry joins to the catalog through its vetting record. The record is read at `entry.vetting.record_path` and `entry.vetting.commit` on `bundles` `vetting`. Its `catalog_match.entry` must equal the catalog id. A null `catalog_match` refuses the item. There is no `index_digest`, no S1 schema change and no backfill. The same records feed the MR text (Tasks 5, 6, 8, 10, 11).
- **Ruling D (P3-3, P3-4, P3-5):** Tasks 1 to 12 run now, offline and syntax-checked. Task 13 (live) waits for P1-F5-S2 (ocp content in the approved store) and for Joe's decision on the three items that still wait for a person.
- **Ruling E (P3-7, C3):** `manifest-bot` is a regular lab user. It is Developer on `manifests` and Reporter on `catalog`, `promotions`, `bundles` and `release`. Its token file follows the `gitlab_secret_prefix` pattern. Target owners in the lab get the same Reporter reads (Tasks 1, 12, 13).
- **Ruling F (P3-1, P3-2):** Task 1's gate is "S1 is in this branch's ancestry", plus offline checks against code, plus one live read of Nexus users and roles and the job-token spike.
- **Ruling G:** every `#TBD` is `#146`.
- **Ruling H (C10):** the test runner is copied from S1's `run-tests.sh` (Task 2).
- **Other findings** are placed in the task that acts on them: size check from `size_bytes` (D2, Task 8); frequent runs (D3, Task 12); the 40-hex bridge rule (D4, Task 12); `PROMOTED_FROM` checks (D5, Tasks 10 and 11); the store copy (D7, Task 9); refused entries (D8, Task 5); ocp entries behind a fixture (D9, Tasks 5 and 6); `name` and `product_id` None (D10, D11, Tasks 5 and 6); sha256-first matching (D13, Task 6); newest-or-`AMBIGUOUS` (D14, Tasks 5 and 6); `gitops.py` (C1, Task 11); stream rule (C6), optional `Unit.sha256` (C7) and the copy list (C8), Task 6; the `release` seed marker (C4), `LAB_CA` (C5, P3-13), allowlist fix (P3-6), pre-pull order (P3-8), digest-pin commit (P3-9), Task 12; `gitlab.yml` and `gitlab_servers.yml` (C2), Task 12; docs gate (C11), Task 14; time windows, schedule and seed update (P3-12, P3-14), Task 13.

The table of where each finding landed is in `.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/plan-amend-report.md`.

## Global Constraints

- **Task 1 can stop the story, but only for a difference the pre-flight did not list.** The index shape in "Pre-flight amendments" (Ruling C) is settled: an image entry has `platform` and the platform manifest's `sha256`, no `index_digest` and no tag, and the catalog link comes from the vetting record. If G4's index, trigger or store layout differs from that, stop and report. Don't write around it. Only `approved_index.py` and the records reader should need to change for a different index shape.
- **Stacked work.** S1 is built, reviewed and live, but PR #145 is open. Task 1's gate is "S1 is in this branch's ancestry" (Ruling A, Ruling F). Re-check after #145 merges.
- **Offline first.** Tasks 1 to 12 run offline and are syntax-checked. Task 13 (live) waits for P1-F5-S2 and for Joe (Ruling D).
- **Image:** AlmaLinux 10.3 pinned by the same digest as `vet-tools` (`quay.io/almalinuxorg/almalinux:10.3-20261116@sha256:498b0b31dab82c3be22ac50efb8bf865adce85576495da20de8cedc48b29eec6`, from `lab/images/vet-tools/Containerfile`). Python 3.12, standard library plus PyYAML. Packages from dnf only. No pip. No `python3-jsonschema`: copy the few catalog functions the plan names, and don't import `validate_catalog.py` or `validate_manifest.py`, which import `jsonschema`.
- **Unit tests run in the job images on the PXE VM,** never in Windows Python. Use the runner from Task 2.
- **The bot never merges and never writes `main`.** `manifest-bot` is a regular lab user: Developer on `manifests` (so `main` stays protected for it) and Reporter on `catalog`, `promotions`, `bundles` and `release` (Ruling E). No code path calls a merge API.
- **No secrets in MR pipelines.** `check-lock` uses only `CI_JOB_TOKEN`, which carries the permissions of the user who runs the pipeline.
- **The job never writes to Nexus.** It uses the `bundle` user (role `sc-bundle`).
- **One CA setting.** Every HTTP client (Nexus, Registry, GitLab) and every git clone takes a CA file. `propose-locks` uses the protected file variable `LAB_CA`, as `vetting_job.yml` does. `check-lock` uses `CI_SERVER_TLS_CA_FILE`, which the runner provides (P3-13).
- **Values pinned by this plan:** `DESCRIPTION_MAX = 900_000` bytes; job memory cap 512 MB; schedule `10 6 * * *` UTC; branch prefix `manifest-bot/`; lock `schema_version: 1`; the bridge accepts only a `PROMOTED_COMMIT` of 40 lowercase hex digits.
- **Codes** (spec, Interfaces): `NO_LOCK`, `LOCK_STALE`, `PIN_MISMATCH`, `NOT_APPROVED`, `NOT_RESOLVED`, `NO_APPROVED_CONTENT`, `CHANNEL_MISMATCH`, `UNKNOWN_CHANNEL_KEY`, `UNSUPPORTED_ENTRY`, `STORE_MISMATCH`, `AMBIGUOUS`, `BAD_INDEX` (a malformed index entry, such as one without `size_bytes`).
- **Live work is gated** (Task 13). Joe gives the go-ahead. No change between 01:40 and 02:35 UTC (this adds Nexus GC at 02:25 and compact at 02:30), nor :47 to :58 (vetting; a run can last about 15 minutes, past :58) or :17 to :30 (intake).
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Claude may merge GitLab MRs with `-e gitlab_seed_merge=true`.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/146-manifest-bot-lab` (`lab/README.md` step 2).
- **Commits:** Conventional Commits ending `(#146)`. Then a blank line and a `Co-Authored-By:` line naming the model that wrote the commit: `Claude Sonnet 5.5 <noreply@anthropic.com>` for a subagent, `Claude Opus 5.5 <noreply@anthropic.com>` for the controller. Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **Copy, don't share, the helpers.** `nexus.py` and `registry.py` come from `lab/seed/vetting/bin/`, and `gitlab_api.py` from `lab/seed/intake/bin/`. Each GitLab project must stand alone, as vetting already copies from intake.
2. **`Nexus.find_sha256(repo, hex)`** is added to the copied `nexus.py`. It is S1's `Writer.find_by_sha256` and `_pages` from `lab/seed/vetting/bin/approved.py`, copied (the writer class itself is not, because it has write powers). The search is `GET /service/rest/v1/search/assets?repository=<repo>&sha256=<hex>`, and it returns the assets with the leading slash dropped from each path.
3. **Owner edits are found by diff,** against `git show <last bot commit>:<target>.yaml`. The last bot commit is the newest commit on the branch with the trailer `Manifest-Bot: <target>`.
4. **The release project's own MR pipelines run its unit tests** in `release-tools` on the shared `podman` runner. No secrets are needed.
5. **The catalog link comes from the vetting record** (Ruling C). `approved_index.py` reads each item's record from the `bundles` `vetting` clone. It costs one extra read per item, and a schema field in the index later if that is too slow.
6. **`manifest-bot` is a regular lab user** (Ruling E), not a project bot, because a project bot belongs to one project and its MR pipelines could not read the other four.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A channel entry moves with one unit unapproved.** It must hold at main's entry. Task 6, `test_channel_holds_when_one_unit_waits`.
2. **A hand-edited lock passes the check.** Change one sha256. `check-lock` must fail `NOT_APPROVED` or `NOT_RESOLVED`. Task 8, `test_hand_edited_hash_fails`.
3. **The bot opens a second MR for the same target.** Task 11, `test_second_run_updates_same_mr`.
4. **An owner's revert is lost on the next run.** Task 11, `test_owner_edit_is_kept`.
5. **`rpmvercmp` edge cases** (tilde, caret, epoch, letters against digits). Task 3, `test_rpmvercmp_table`.
6. **The manifest edit drops a comment or changes another entry.** Task 7, `test_pin_move_keeps_comments_and_other_entries`.
7. **An item joins the wrong catalog entry, or has no catalog match.** It must not count as approved. Task 6, `test_image_joined_by_catalog_match`, `test_null_catalog_match_not_approved`.
8. **The bridge starts the bot for a `PROMOTED_COMMIT` that is not a commit** (the literal text `$PROMOTED_COMMIT`). Task 12, `test_bridge_refuses_non_40_hex`.

---

## File Structure

- Create `lab/seed/release/` (the `supply-chain/release` project):
  - `.gitlab-ci.yml`: `unit-tests` (MRs) and `propose-locks` (main only).
  - `README.md`: what the project does and how a person re-runs it.
  - `bin/vercmp.py`, `bin/lockfile.py`, `bin/approved_index.py`, `bin/resolve.py`, `bin/manifest_edit.py`, `bin/check_lock.py`, `bin/mr_text.py`, `bin/gitops.py`, `bin/propose_locks.py`.
  - `bin/nexus.py`, `bin/registry.py`, `bin/gitlab_api.py` (copies, see Plan's call 1).
  - `tests/test_*.py`, one per module (including `test_gitops.py` and `test_ci.py`), and `tests/fixtures/` (a small catalog, an index with its records, and manifests).
- Create `lab/images/release-tools/Containerfile`.
- Create `lab/playbooks/release_job.yml`: the `manifest-bot` user and its token, the runner, the CI variables, the `promotions` allowlist entries, the schedule.
- Modify `lab/seed/manifests/.gitlab-ci.yml`: `check-lock` and `relock`.
- Modify `lab/playbooks/gitlab.yml`: pre-pull `release-tools` and set the group variable `RELEASE_TOOLS_IMAGE`.
- Modify `lab/inventory/group_vars/gitlab_servers.yml`: `gitlab_release_tools_image` and the `release_*` variables.
- Modify `lab/inventory/group_vars/all.yml` (`bootstrap_built_images.release_tools`), `lab/inventory/host_vars/vet-git01.yml` (project `release`, seeds with `marker` and `title`, job token allowlist), `lab/inventory/group_vars/nexus_servers.yml` only if Task 1 finds `bundle` lacks browse.
- Modify docs in Task 14.

---

### Task 1: The gate. Check the stack and every Interface

**Files:** none changed.

This task follows Ruling F. Offline checks read code in this worktree. One live step reads Nexus users and roles. One spike reads job-token access. Nothing is written live, and the time windows in Global Constraints hold.

- [ ] **Step 1: The stack.** `git fetch`. Confirm S1 is in this branch's ancestry: `git merge-base --is-ancestor 2fc9208 HEAD` exits 0 (2fc9208 is S1's head, ledger Ruling A). Don't merge `origin/main`: S1 isn't there until PR #145 merges. After #145 merges, re-run this step and rebase onto `origin/main`.
- [ ] **Step 2: Dependencies.** List each with its merge commit, or "in ancestry": P1-F4-S3 (#86), P1-F4-S4 (#87), P1-F4-S7 (G3), P1-F5-S1 (G4, in ancestry). P1-F5-S2 (G4, ocp content) and P1-F4-S6 (G2) are not built or live yet: write them down as "waiting". Tasks 1 to 12 go on without them. Task 13 waits for S2 (Ruling D) and, for Step 9 there, G2.
- [ ] **Step 3: The approved index, offline.** Read `catalog/schema/promotion-entry.schema.json`, `lab/seed/vetting/bin/promo_index.py` (`new_entry`, `entry_path`, `refusal_path`) and `promo_git.py`. Confirm:
  - project `supply-chain/promotions`, branch `main`, path `approved/sha256/<xx>/<hex>.json`;
  - every entry has `size_bytes`; an image entry has `platform` and the platform manifest's `sha256`, and **no `index_digest` and no tag**; an RPM entry has `gpg_key`; `product_id` is null for a file with no product;
  - the index repo also holds `refused/sha256/<xx>/<hex>/<drop>.<path-hash>.json`, which the bot must not read;
  - S1 skips `ocp-archive` (`docs/as-built/07-promote.md`), and P1-F5-S2's entry form (`approved: {repository, namespace, set_json}`) is only specced.
  Stop only if this differs from what is written here.
- [ ] **Step 4: The catalog join, offline.** Read `catalog/schema/vetting-record.schema.json` (`catalog_match: {entry, by, value}` or null) and `lab/seed/vetting/bin/check_oci.py` (`_index`, `match.from_check`). Confirm that for an image the record's `catalog_match.value` is the catalog's INDEX digest (`sha256:…`) and `entry` is the catalog id. Confirm each index entry's `vetting.record_path` and `vetting.commit` name the record on `bundles` branch `vetting`. Write the exact field names into Task 5's Interfaces if they differ.
- [ ] **Step 5: The store layout, offline and one live read.** From code (`approved.py`, `promo_index.py`): `approved-raw` paths `sha256/<hex>/<basename>`, `approved-docker` names `<product_id>:<16 hex>`, records at `approved-raw` `records/sha256/<hex>/<drop>.<path-hash>.json`. Live, read only: list the Nexus users and roles. Confirm the user `bundle` exists with role `sc-bundle`, which can search and browse both repos (`nexus_servers.yml`). Record the output. The `release` project and the `manifests` CI change are not built yet, so everything else about them is "checked in code".
- [ ] **Step 6: The trigger, offline.** Read `lab/seed/vetting/bin/followup.py` (`_propose`). Confirm it triggers `supply-chain/manifests` `main`, that `PROMOTED_COMMIT` is 40 hex or the literal text `$PROMOTED_COMMIT`, that `PROMOTED_FROM` is `$CI_PROJECT_URL/-/pipelines/<vetting pipeline id>`, that the trigger jobs are `allow_failure`, and that they fire after any run that promoted something and after every approve. If it targets `release` instead, drop the bridge from Task 12.
- [ ] **Step 7: Existing code.** Confirm these names still exist: `vetting/bin/nexus.py` (`Nexus.get`, `download`, `head`, `size`), `vetting/bin/approved.py` (`Writer.find_by_sha256`, `_pages`), `vetting/bin/registry.py` (`Registry.inspect_raw`), `intake/bin/gitlab_api.py` (`find_open_mr`, `create_mr`, `note`, `close`), and the catalog functions Task 6 copies: `catalog/tools/check_closure.py` (`parse_nevra`, `norm_epoch`, `load_catalog`), `catalog/tools/validate_manifest.py` (`carried`, `pinned_matches`, `strip_v`, `image_tags_and_digests`), `catalog/tools/validate_catalog.py` (`is_whole_repo`).
- [ ] **Step 8: The job-token spike (Ruling E).** Read only. Check that a `CI_JOB_TOKEN` from a pipeline run by a regular user who is Reporter on `catalog`, `promotions`, `bundles` and `release` can clone all four. Also read each of the four projects' job-token allowlists and confirm it includes `manifests` (`lab/playbooks/gitlab.yml` sets these from `gitlab_job_token_allowlist`). Use one throwaway, read-only pipeline run by an existing lab user. If it can't be done without writing to a project, report what is missing instead of writing. If any clone gives 403 or 404, stop and report the allowlist entry or role that is needed.
- [ ] **Step 9: Read-only measure.** On vet-git01 (through the PXE VM), record `free -m` at rest and during a vetting run (:53), because the release job can overlap vetting (P3-11). vet-git01 has 7 GB of RAM; vetting is capped at 2,000 MB; the release job adds up to 512 MB plus about 60 MB for its runner, and the runner count becomes 4. Record the file count of the approved index. If available memory during the vetting run minus the release job's 570 MB is under 700 MB, stop and report.
- [ ] **Step 10: Report** "gate passed" with the commits, the Nexus read, the spike result and the numbers, or stop.

### Task 2: The test runner

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/run-tests.sh` (git-excluded, not committed)

- [ ] **Step 1: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-142-p1-f5-s1-approved-store/.superpowers/sdd/2026-11-27-p1-f5-s1-approved-store/run-tests.sh` (Ruling H). Change `WT` to this worktree and the remote folder to `~/146-manifest-bot-test`. Add `REL=${REL:-$VET}` and a `release` target, `run "$REL" /t/lab/seed/release tests`, included in `all`. Until Task 12 builds `release-tools`, `REL` is the `vet-tools` tag, which has python3, PyYAML and git.
- [ ] **Step 2: Baseline.** `bash <runner> all`. Expected: PASS for the existing suites, and "no tests" for `release`.

### Task 3: `vercmp.py`

**Files:** Create `lab/seed/release/bin/vercmp.py`, `lab/seed/release/tests/test_vercmp.py`.

**Interfaces:**
- `rpmvercmp(a: str, b: str) -> int` (−1, 0, 1), rpm's segment rule, with `~` and `^`.
- `evr_cmp(a: tuple[str, str, str], b: tuple[str, str, str]) -> int`, with an empty epoch read as `"0"`. The header says how to build the triple from `check_closure.parse_nevra`, which returns the 5-tuple `(name, epoch or None, version, release, arch)`: the triple is items 1 to 3, with `None` read as `"0"`. Task 6 copies that `parse_nevra`, not the shorter one in `validate_manifest.py`.
- `version_key(text: str) -> tuple | None`: a leading `v` is dropped; dot-separated integers; `None` when it isn't one.
- `newest(versions: list[str], cmp) -> str`.

- [ ] **Step 1: Failing tests.**
  - `test_rpmvercmp_table`: 20 pairs from rpm's own test list, among them `1.0~rc1 < 1.0`, `1.0^ > 1.0`, `1.0a < 1.0.1`, `1.10 > 1.9`, `el10_3.1 < el10_3.3`.
  - `test_evr_epoch_wins`: `("1","1.0","1") > ("0","9.9","9")`.
  - `test_version_key`: `v19.6.1` gives `(19, 6, 1)`; `19.6.1-1` gives `None`; `14.0.1` gives `(14, 0, 1)`.
- [ ] **Step 2: Run** `bash <runner> release`. Expected: FAIL (no module).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): compare RPM and tag versions (#146)`.

### Task 4: `lockfile.py`

**Files:** Create `lab/seed/release/bin/lockfile.py`, `lab/seed/release/tests/test_lockfile.py`.

**Interfaces:**
- `SCHEMA_VERSION = 1`; `KEY_ORDER` for the header, entries, files, images and metadata (spec's order, without `index_digest`).
- `load(text: str) -> dict`; raises `LockError(code, message)` on a bad schema (code `NO_LOCK` for empty, `LOCK_STALE` for a wrong `schema_version`).
- `dump(lock: dict) -> str`: fixed key order, lists sorted (files by `name`, images by `(ref, platform)`), LF, trailing newline.
- `entries_equal(a: dict, b: dict, ignore=("waiting",)) -> bool`.
- `changed_entries(old: dict | None, new: dict) -> list[str]`: the `catalog` IDs that differ.
- `manifest_sha256(text: bytes) -> str`.

- [ ] **Step 1: Failing tests.**
  - `test_dump_is_stable`: two dicts with keys in different orders dump to the same bytes.
  - `test_round_trip`: `load(dump(x)) == x` for the spec's example.
  - `test_bad_schema_version_fails`.
  - `test_header_only_change_is_not_a_change`: new `catalog_commit`, same entries; `changed_entries` is empty.
  - `test_waiting_is_ignored_in_equal`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): lock file format (#146)`.

### Task 5: `approved_index.py`

**Files:** Create `lab/seed/release/bin/approved_index.py`, `lab/seed/release/tests/test_approved_index.py`, `tests/fixtures/index/approved/sha256/…`, `tests/fixtures/index/refused/sha256/…`, `tests/fixtures/records/…` (a small copy of the `bundles` `vetting` layout).

**Interfaces** (adjusted in Task 1 Steps 3 and 4 if G4 differs):
- `Records(root: str)`: reads the vetting records from a clone of `bundles` branch `vetting`. `read(record_path: str, commit: str) -> dict` runs `git show <commit>:<record_path>` (use one `git cat-file --batch` process for many reads). A missing commit or path raises `IndexProblem("BAD_INDEX", …)`. Results are cached.
- `@dataclass(frozen=True) Item`:
  - the S1 fields: `sha256, kind, product_id, approved, record, vetting, decision, approval, promoted_at, pipeline, seen`;
  - plus `size` (S1's `size_bytes`), `platform` (images only), `gpg_key` (RPMs only);
  - plus the join, from the item's record (`catalog_match`): `catalog_entry` (the catalog id, or `None` when `catalog_match` is null) and `catalog_value` (the matched value, such as the INDEX digest, or `None`);
  - plus a derived `name`: the basename of `approved.path` for a file, or `<product_id>:<tag16>` for an image (`approved.ref` and `approved.tag`). For an `ocp-archive` entry in P1-F5-S2's form, use the basename of `approved.set_json`. A `product_id` of `None` is allowed for a file and means "no product".
  - **No `index_digest`.** An image entry has only the platform manifest's `sha256`.
- `load(root: str, commit: str, records: Records) -> Index`. It reads only `approved/sha256/<xx>/<hex>.json`. It never reads anything under `refused/`. An entry missing `size_bytes`, or an image missing `platform`, raises `IndexProblem("BAD_INDEX", …)`. An `approved` form it doesn't know (P1-F5-S2's `set_json`) is kept as it is.
- Index methods: `by_sha256(hex) -> Item | None`, `for_product(pid) -> list[Item]` (never returns items whose `product_id` is `None`), `for_catalog(entry_id) -> list[Item]` (the join), `by_name(catalog_entry: str, name: str) -> list[Item]`, `record(item) -> dict` (the full vetting record), `commit`.
- `pick(items: list[Item], version_of, cmp) -> Item`: one approved candidate per name. Two items with the same product, the same name and the same version raise `IndexProblem("AMBIGUOUS", …)`. Otherwise the newest by `cmp` wins.
- Two items with the same sha256 and different products raise `IndexProblem("AMBIGUOUS", …)`. A missing required field raises `IndexProblem("BAD_INDEX", …)`.
- The module docstring defines `name`, says an item with `catalog_entry is None` is never approved for a catalog entry, and names the S1 files it follows (`promotion-entry.schema.json`, `promo_index.py`).

- [ ] **Step 1: Failing tests.**
  - `test_loads_file_image_and_ocp_archive_items`: the ocp item uses a fixture built from the P1-F5-S2 spec (`approved: {repository: approved-docker, namespace, set_json}`), not live data.
  - `test_image_without_platform_is_bad_index`.
  - `test_image_has_no_index_digest`: an image item has `platform` and `sha256`, and no attribute `index_digest`.
  - `test_image_joins_catalog_through_record`: `catalog_entry` and `catalog_value` come from the record at `vetting.record_path` and `vetting.commit`.
  - `test_null_catalog_match_gives_none`: `catalog_entry` is `None`.
  - `test_missing_record_is_bad_index`.
  - `test_rpm_gpg_key_is_read`.
  - `test_refused_entries_are_ignored`: a file under `refused/sha256/…` never becomes an item.
  - `test_name_rules`: a file's `name` is the basename of `approved.path`; an image's is `<product_id>:<tag16>`; an ocp item's comes from `approved.set_json`.
  - `test_product_id_none_file_is_loaded`: `for_product` skips it, `by_sha256` finds it.
  - `test_unknown_field_is_ignored_missing_field_fails`.
  - `test_same_hash_two_products_is_ambiguous`.
  - `test_pick_newest_by_version` and `test_pick_same_version_is_ambiguous`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): read the approved index and its records (#146)`.

### Task 6: `resolve.py`

**Files:** Create `lab/seed/release/bin/resolve.py`, `lab/seed/release/tests/test_resolve.py`, `tests/fixtures/catalog/*.yaml` (cut-down copies of the target A entries).

**Interfaces:**
- `units(entry: dict, manifest_entry: dict) -> list[Unit]`. `Unit` has `kind` (`rpm`, `metadata`, `image`, `raw`, `ocp`), `key` (NEVRA, `(ref, platform)`, file name or index digest), `version`, an optional `sha256` (set only where the catalog pins one, which is a raw file; **`None` for images and RPMs**, because the catalog never pins a platform digest), and `index_digest` (images and ocp only: the catalog's INDEX digest, which is compared with the record's `catalog_match.value`).
- `resolve_entry(manifest_entry, catalog, index, main_entry=None) -> EntryResult`. Fields: `entry` (the lock entry dict), `state` (`current` or `held`), `waiting` (list), `error` (code or `None`). `index` is an `approved_index.Index`, which carries the records.
- `propose_pin(manifest_entry, catalog, index, held: set[str]) -> str | None`: the new pin, or `None`.
- `newer_unapproved(manifest_entry, catalog, index) -> list[str]`.
- `resolve(manifest: dict, catalog: dict, index, main_lock: dict | None, meta: dict) -> Result`. `Result` has `lock`, `errors` (per entry), `pin_moves` (`{catalog: (old, new)}`), `held`, `newer`.
- **A unit is approved** when an index item matches it and the item's `catalog_entry` equals the catalog entry's id (Ruling C). A null `catalog_match` never matches.
  - Image: the item's `platform` is the wanted platform and its `catalog_value` equals the unit's `index_digest`. The lock gets the item's platform `sha256`, `size` and store name.
  - RPM and raw: match on `sha256` first where the catalog pins one, then fall back to `name` (D13). A raw file's catalog sha256 must match too.
  - ocp: matches an item built from P1-F5-S2's form. These units cannot run on live data until S2 ships.
  - A `product_id` of `None` means "no product": such a file matches by `sha256` and `name` only.
  - If several items match one name, use `approved_index.pick`: the newest wins, and the same version twice is `AMBIGUOUS`.
- **Stream rule (C6).** The catalog has no `stream` key. The stream is the version suffix of the catalog id (for `almalinux-bootc-10.3` it is `10.3`). A catalog tag is a unit only if it starts with that stream. A manifest `channel.stream` that is not the suffix fails `CHANNEL_MISMATCH`.
- **Copied from `catalog/tools/` (C8),** each with a header naming the source file and commit: `check_closure.parse_nevra` (the 5-tuple, not `validate_manifest.parse_nevra`), `check_closure.norm_epoch`, `check_closure.load_catalog` (returns a dict, not the tuple in `validate_manifest.py`), `validate_manifest.carried`, `pinned_matches`, `strip_v`, `image_tags_and_digests`, and `validate_catalog.is_whole_repo` (needed for `UNSUPPORTED_ENTRY`).

- [ ] **Step 1: Failing tests.**
  - `test_pinned_rpm_locks_both_runner_packages`: pin `19.6.1` gives `gitlab-runner` and `gitlab-runner-helper-images`, with sha256 and size from the index, and the entry's `gpg_key`.
  - `test_channel_rpm_filters_arch`: an `aarch64` NEVRA in the catalog is left out; `noarch` stays.
  - `test_channel_holds_when_one_unit_waits`: the newer nginx build isn't in the index. The entry equals main's, `state: held`, `waiting` names it.
  - `test_channel_first_time_partial_fails`: no main entry and one unit waiting. Error `NO_APPROVED_CONTENT`.
  - `test_nothing_approved_fails`: error `NO_APPROVED_CONTENT`.
  - `test_pin_moves_to_newest_fully_approved`: 19.6.1 and 19.7.0 carried, 19.7.0 all approved. `pin_moves` is `19.6.1 → 19.7.0`.
  - `test_pin_waits_for_partial_version`: one 19.7.0 package missing. No move. `newer` lists 19.7.0.
  - `test_pin_waits_for_held_requires`: the entry `requires` a held entry. No move.
  - `test_digest_pin_moves_to_catalog_digest` (OCP and image digest pins).
  - `test_tag_pin_keeps_tag_form`: `v19.6.1` moves to `v19.7.0`, not to a digest.
  - `test_image_joined_by_catalog_match`: an image platform item counts as approved only when its record's `catalog_match` has this catalog id and the unit's index digest.
  - `test_image_other_catalog_entry_not_matched`: the same bytes recorded under another catalog id don't count.
  - `test_null_catalog_match_not_approved`: the unit waits (it is never "approved by a person's guess").
  - `test_raw_sha_must_match_catalog`: an index item with the right name and wrong sha256 isn't approved.
  - `test_sha256_match_before_name` (D13): the same bytes under a second name still match when the catalog pins the sha256.
  - `test_product_id_none_file_matches_by_name_and_sha` (D11).
  - `test_same_name_newest_wins` and `test_same_name_same_version_is_ambiguous` (D14).
  - `test_ocp_units_against_s2_fixture` (D9): uses the P1-F5-S2 form from the fixture. Its docstring says it can't run on live data until S2 ships.
  - `test_unknown_channel_key_fails`, `test_stream_mismatch_fails` (a manifest `stream: "10.4"` on `almalinux-bootc-10.3` fails `CHANNEL_MISMATCH`; a tag `10.4-20261117` is not a unit of it), `test_whole_repo_entry_unsupported`.
  - `test_same_inputs_same_bytes`: `lockfile.dump` of two runs is equal.
  - `test_absent_catalog_entry_not_locked`: a catalog entry not in the manifest never appears in the lock.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use the copied `carried` rules to read which versions an entry carries.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): resolve a manifest against the approved index (#146)`.

### Task 7: `manifest_edit.py`

**Files:** Create `lab/seed/release/bin/manifest_edit.py`, `lab/seed/release/tests/test_manifest_edit.py`.

**Interfaces:**
- `move_pin(text: str, catalog_id: str, old: str, new: str) -> str`. It finds the entry's block by `- catalog: <id>` and rewrites only its `pinned:` value. Raises `EditError` if it finds the block zero or two times.
- `owner_edits(bot_text: str, branch_text: str) -> dict[str, dict]`: the entries whose parsed form differs.
- `apply_owner_edits(text: str, edits: dict) -> str`.
- It takes the new pin from `resolve`'s `pin_moves`. For an image the pin is the catalog's INDEX digest or tag, never a platform digest (`Unit.sha256` is `None` for images).

- [ ] **Step 1: Failing tests.** `test_pin_move_keeps_comments_and_other_entries` (on the real `lab/seed/manifests/target-a.yaml`; the parsed result differs only in that pin, and every comment line is unchanged); `test_quoted_pin_stays_quoted`; `test_missing_entry_raises`; `test_owner_edits_found`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): move a pin without losing comments (#146)`.

### Task 8: `check_lock.py`

**Files:** Create `lab/seed/release/bin/check_lock.py`, `lab/seed/release/tests/test_check_lock.py`.

**Interfaces:**
- `check(manifest_text: bytes, lock_text: str | None, catalog, index, main_lock: dict | None, mode: str) -> list[Finding]`. `index` is an `approved_index.Index`, so it carries the records. `mode` is `"mr"` (all four spec checks) or `"build"` (checks 1 to 3 only). `Finding` has `code`, `entry`, `message`.
- Check 3 reads each file and image in the lock against the index. It must have the same sha256, the same `product_id`, a record whose `catalog_match.entry` is the lock entry's catalog id (a null `catalog_match` gives `NOT_APPROVED`), and a lock `size` equal to the index entry's `size_bytes` (D2). The vetting record has no size. The bot's store check (Task 9) compares the same size with Nexus.
- CLI: `check_lock.py --catalog DIR --index DIR --records DIR [--main-lock-dir DIR] --mode mr|build MANIFEST...`. `--records` is the `bundles` `vetting` clone. It prints one line per finding and exits 1 if any.

- [ ] **Step 1: Failing tests.**
  - `test_bot_lock_passes`.
  - `test_hand_edited_hash_fails`.
  - `test_pin_without_lock_change_fails` (`PIN_MISMATCH`).
  - `test_manifest_changed_lock_not` (`LOCK_STALE`).
  - `test_held_entry_equal_to_main_passes`.
  - `test_stale_entry_not_held_fails` (`NOT_RESOLVED`).
  - `test_first_lock_missing_passes_only_when_main_has_none` (`NO_LOCK`).
  - `test_build_mode_skips_freshness`.
  - `test_size_differs_from_index_fails` (`NOT_APPROVED`, message names the size).
  - `test_null_catalog_match_fails` (`NOT_APPROVED`).
  - `test_record_for_other_catalog_entry_fails` (`NOT_APPROVED`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): check a lock in the MR pipeline (#146)`.

### Task 9: The store check

**Files:** Copy `lab/seed/vetting/bin/nexus.py` and `registry.py` into `lab/seed/release/bin/`, each with a header naming the source and commit. Create `lab/seed/release/bin/store_check.py`, `lab/seed/release/tests/test_store_check.py`.

**Interfaces:**
- `Nexus.find_sha256(repo: str, hex: str) -> list[dict]` (Plan's call 2). Copy S1's `Writer.find_by_sha256` and its paginated `_pages` (the leading-slash handling and the continuation token) from `lab/seed/vetting/bin/approved.py`. Don't import the writer, because it has write powers. The module header names `approved.py` and its commit.
- `verify(lock: dict, nexus, registry) -> list[Finding]`: each file is at its `store.path` with that sha256 and size. Each image's raw manifest, from `approved-docker`, has that digest. Code `STORE_MISMATCH`.
- Every client takes a CA file (`cafile`); `skopeo` gets it the way `registry.py` does.

- [ ] **Step 1: Failing tests** (fake HTTP and a fake `run`): `test_file_found_with_hash_passes`; `test_path_differs_fails`; `test_size_differs_fails`; `test_image_digest_differs_fails`; `test_search_follows_continuation_token`; `test_leading_slash_is_dropped`; `test_password_never_in_messages`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): check the lock against Nexus (#146)`.

### Task 10: `mr_text.py`

**Files:** Create `lab/seed/release/bin/mr_text.py`, `lab/seed/release/tests/test_mr_text.py`.

**Interfaces:**
- `describe(target, result, main_lock, links, index) -> str`. `index` is an `approved_index.Index`; it gives the vetting record for each item (`index.record(item)`), where the vetting result lives. `links` has `gitlab_url`, `bundles_project`, `promotions_project`, `catalog_project`, `promotion_pipeline` (or `None`), and `import_mrs` (`{drop: url}`).
- **The vetting record link** is the item's `vetting.record_path` at `vetting.commit` on `bundles` `vetting` (D6). The entry's `record.path` is a Nexus path and is not a GitLab link.
- **The promotion pipeline link** is the item's own `pipeline.url`. `links.promotion_pipeline` (from `PROMOTION_PIPELINE_URL`) is used only after it passes the same check as in Task 11 (D5), and never goes into markdown otherwise.
- `title(target, pin_moves) -> str`, for example `target-a: lock update (gitlab-runner-rpm 19.6.1 → 19.7.0)`.

- [ ] **Step 1: Failing tests.** `test_row_per_changed_entry` (old, new, vetting verdict read from the record, decision, approver, four links, with the record link built from `vetting.record_path` and `vetting.commit`); `test_promotion_link_is_the_items_pipeline_url`; `test_untrusted_promotion_url_is_not_used` (a URL on another host, or not `…/supply-chain/vetting/-/pipelines/<digits>`, is left out); `test_held_and_newer_sections`; `test_auto_says_policy`; `test_cut_at_limit_with_note`; `test_markdown_is_escaped` (a `|` in a name doesn't break the table).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): write the bot's MR description (#146)`.

### Task 11: `gitops.py` and `propose_locks.py`

**Files:** Copy `lab/seed/intake/bin/gitlab_api.py` into `lab/seed/release/bin/` (header as Task 9). Create `lab/seed/release/bin/gitops.py`, `lab/seed/release/bin/propose_locks.py`, `lab/seed/release/tests/test_gitops.py`, `lab/seed/release/tests/test_propose_locks.py`.

**Interfaces:**
- `gitops.Git(token: str, cafile: str | None, workdir: str)`. `gitrepo.GitBranch` in vetting is vetting-specific, so this is new. Methods:
  - `clone(url: str, dest: str, branch: str) -> None`;
  - `fetch_branches(repo: str, prefix: str) -> list[str]`;
  - `checkout_from(repo: str, base: str, branch: str) -> None` (the branch rebuilt on `main`);
  - `commit(repo: str, message: str, author: str, trailers: dict[str, str]) -> str`;
  - `push_force_with_lease(repo: str, branch: str, expect: str | None) -> None`, raising `PushRefused` when the lease fails;
  - `last_commit_with_trailer(repo: str, branch: str, key: str, value: str) -> str | None`;
  - `show(repo: str, rev: str, path: str) -> str`.
  The token goes in through a credential helper or `GIT_ASKPASS`, never in a URL, a command line or a message.
- `GitLab.update_mr(iid: int, title: str, description: str)`.
- `run(env: dict, git, gitlab, nexus, registry, clock) -> int`. Env: `MANIFESTS_PROJECT`, `CATALOG_PROJECT`, `PROMOTIONS_PROJECT`, `BUNDLES_PROJECT`, `MANIFEST_BOT_TOKEN`, `NEXUS_URL`, `NEXUS_USER`, `NEXUS_PASSWORD`, `REGISTRY_HOST`, `LAB_CA`, optional `MANIFEST_BOT_TARGET`, `PROMOTION_PIPELINE_URL`. It clones `manifests`, `catalog`, `promotions` `main` and `bundles` `vetting` (the records root), and builds the index with `approved_index.load(…, Records(…))`.
- **`PROMOTION_PIPELINE_URL` is untrusted** (D5). Anyone who can trigger can set it. Use it only if it starts with the lab GitLab URL and matches `/supply-chain/vetting/-/pipelines/<digits>`. Otherwise ignore it and log that.
- Per target: read the bot branch and owner edits; build the proposed manifest; `resolve`; `store_check.verify`; compare with main; then push and create/update, or close. Runs are frequent and most are no-ops (D3), so a run with nothing to change pushes nothing and opens nothing.
- Commit trailer `Manifest-Bot: <target>`. Author `manifest-bot <manifest-bot@noreply.vet-git01>`.
- Exit 1 if any target failed; every other target still runs.

- [ ] **Step 1: Failing tests** (a fake git with real temp repos, a fake GitLab). In `test_gitops.py`: `test_clone_and_branch_from_main`; `test_push_force_with_lease_refused_raises`; `test_last_commit_with_trailer`; `test_token_never_in_args_or_messages`. In `test_propose_locks.py`:
  - `test_first_run_opens_mr_with_lock`.
  - `test_second_run_updates_same_mr`.
  - `test_nothing_changed_closes_mr`.
  - `test_owner_edit_is_kept`.
  - `test_one_target_fails_others_run`.
  - `test_store_mismatch_pushes_nothing`.
  - `test_force_with_lease_refusal_is_reported`.
  - `test_only_named_target_with_variable`.
  - `test_token_never_logged`.
  - `test_ca_file_passed_to_clients`: `LAB_CA` reaches git, Nexus, Registry and GitLab.
  - `test_untrusted_promotion_url_is_ignored` (D5).
  - `test_no_op_run_pushes_nothing` (D3): the same inputs a second time change nothing.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): manifest-bot proposes each target's lock (#146)`.

### Task 12: The image, the seeds, the CI and the playbook

**Files:**
- Create: `lab/images/release-tools/Containerfile`, `lab/seed/release/.gitlab-ci.yml`, `lab/seed/release/README.md`, `lab/playbooks/release_job.yml`, `lab/seed/release/tests/test_ci.py`.
- Modify: `lab/seed/manifests/.gitlab-ci.yml`, `lab/playbooks/gitlab.yml`, `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/group_vars/all.yml`, `lab/inventory/host_vars/vet-git01.yml`.

**Interfaces:**
- `release-tools`: the `vet-tools` base digest (see Global Constraints); `dnf install python3 python3-pyyaml git-core skopeo`. No `python3-jsonschema`: the plan's copied catalog functions don't import it (confirm with a grep). `bootstrap_built_images.release_tools` with context `lab/images/release-tools`.
- `gitlab_servers.yml`: `gitlab_release_tools_image` (its digest comes from `bootstrap_built_images.release_tools`, as `gitlab_catalog_tools_image` does) and the `release_*` variables (runner name, tag, memory, schedule).
- `gitlab.yml`: add `{{ gitlab_release_tools_image }}` to the "Check which bootstrap images are present" list, so the pre-pull step puts it on the host (the runner has `pull_policy = ["never"]`, P3-8). Set the group variable `RELEASE_TOOLS_IMAGE` the way it sets `CATALOG_TOOLS_IMAGE`. Fix the job-token allowlist loop (P3-6): it reads `__project_ids[item.project]`, a map built only from `gitlab_projects`, and `promotions` is created by `promotion_job.yml`, not there. So `gitlab.yml` gets no `promotions` entries. Put the two `promotions` entries in `release_job.yml` instead. Keep `main_push_level: 40` on `promotions` as `promotion_job.yml` sets it.
- `vet-git01.yml`:
  - `gitlab_projects`: `{name: release, description: "Lock proposals and bundle builds (P1-F1-S8, P1-F6)", pipeline_must_pass: true}`;
  - seed `{project: release, sources: [{dir: lab/seed/release, prefix: ""}], marker: .gitlab-ci.yml, title: "Seed the release project: lock proposals (P1-F1-S8)"}`. `tasks/gitlab_seed_project.yml` requires `marker` and `title`;
  - allowlist entries `{project: catalog, allow: release}`, `{project: bundles, allow: release}`, `{project: bundles, allow: manifests}`, `{project: release, allow: manifests}`. The `catalog`, `promotions`, `bundles` and `release` projects must each allow `manifests` (Ruling E and Task 1 Step 8). The `promotions` entries `{project: promotions, allow: release}` and `{project: promotions, allow: manifests}` go in `release_job.yml`.
- `release_job.yml`, modelled on `vetting_job.yml`:
  - **The regular user `manifest-bot`** (Ruling E): Developer on `manifests`; Reporter on `catalog`, `promotions`, `bundles` and `release`; a personal access token with scopes `api` and `write_repository`, 364 days, in a file named `{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-manifest-bot-token`. The same Reporter reads go to the lab's target owners, so their MR pipelines can clone the four projects.
  - runner `vet-git01-release`, tag `release`, `ref_protected`, `concurrent = 1`, memory 512 MB;
  - protected masked variables `MANIFEST_BOT_TOKEN`, `NEXUS_PASSWORD` (from the `bundle` user's file); protected file variable `LAB_CA` (as `vetting_job.yml` sets it); plain variables `NEXUS_URL`, `NEXUS_USER=bundle`, `REGISTRY_HOST` (`approved-docker`, port 5003), `MANIFESTS_PROJECT`, `CATALOG_PROJECT`, `PROMOTIONS_PROJECT`, `BUNDLES_PROJECT`;
  - the `promotions` allowlist entries above;
  - schedule `propose-locks daily` at `10 6 * * *`, behind `release_schedule_active`. Its header says the image must be built first, as `vetting_job.yml` does.
- `release/.gitlab-ci.yml`: `workflow` runs on `merge_request_event`, and on `main` for sources `pipeline`, `schedule` and `web`. `unit-tests` (MRs, tag `podman`). `propose-locks` (main, tag `release`, `resource_group: propose-locks`, timeout 30 m, passes `LAB_CA` to the clients). Runs are frequent and most do nothing (D3), and the `resource_group` keeps them from overlapping.
- `manifests/.gitlab-ci.yml`:
  - `check-lock` (MRs and main, tag `podman`, image `$RELEASE_TOOLS_IMAGE`) clones `release`, `catalog`, `promotions` `main` and `bundles` `vetting` with `CI_JOB_TOKEN`, using `CI_SERVER_TLS_CA_FILE`, then runs `check_lock.py --records <bundles clone> --mode mr`.
  - `propose-locks` bridge (main, **only when `$CI_PIPELINE_SOURCE == "pipeline" && $PROMOTED_COMMIT =~ /^[0-9a-f]{40}$/`**, D4) has `trigger: {project: supply-chain/release, branch: main}` and passes `PROMOTION_PIPELINE_URL: $PROMOTED_FROM` (`PROMOTED_FROM` is the vetting pipeline URL; the bot checks it, Task 11).
  - A visible no-op job, `propose-locks-skipped`, runs when `$CI_PIPELINE_SOURCE == "pipeline"` and `$PROMOTED_COMMIT` is not 40 hex. It echoes why. G4's approve job that promotes nothing sends the literal text `$PROMOTED_COMMIT` (seen live in manifests pipeline 866), and without this job the trigger would fail with no jobs. No other job runs for source `pipeline`.
  - `relock` (MRs from `manifest-bot/*`, `when: manual`) has `trigger: {project: supply-chain/release, branch: main}` and passes `MANIFEST_BOT_TARGET`, cut from the branch name.

- [ ] **Step 1: Failing tests** in `test_ci.py` (parse the YAML): `test_propose_locks_only_on_main_with_release_tag`; `test_unit_tests_have_no_secrets`; `test_check_lock_uses_job_token_only`; `test_relock_only_on_bot_branches`; `test_bridge_runs_only_for_upstream_pipeline`; `test_bridge_refuses_non_40_hex` (D4, C12: the bridge rule contains the 40-hex pattern, a commit-like value matches it and `$PROMOTED_COMMIT` does not, and `propose-locks-skipped` has the opposite rule); `test_resource_group_set`; `test_release_image_has_no_jsonschema`; `test_seed_entry_has_marker_and_title`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write the files.**
- [ ] **Step 4: Build the image on the PXE VM only.** `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=release_tools`. **Pin the digest in its own commit,** `# inputs-<hash> (P1-F1-S8)` in `all.yml` (`bootstrap_built_images.release_tools.digest`), **before** `gitlab.yml` runs. Its `.digest` lookup has no default and fails while the digest is missing (P3-9). Set `REL` in the runner to the new tag.
- [ ] **Step 5: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 6: Lint** with `--syntax-check` on `release_job.yml` and `gitlab.yml`.
- [ ] **Step 7: Commit** `feat(release): the release project, runner and manifests checks (#146)`.

### Task 13: LIVE, GATED. Deploy, prove, screenshot

**Waits for:** P1-F5-S2 live (ocp content in the approved store), Joe's go-ahead, and Joe's decision on the three items that still wait for a person (the two bootc images and grype-db `latest.json`; `docs/as-built/07-promote.md`). The `almalinux-bootc-10.3` channel entry needs both images. Target A can't lock without approved ocp content (Call 2a). Ruling D: Task 13 does not start until S2 ships. Dropping the ocp entry from `target-a.yaml` would be Joe's call, not this plan's.

Mind the time windows in Global Constraints. In particular, avoid 02:20 to 02:35 UTC for Nexus-heavy live steps (Nexus GC at 02:25, compact at 02:30), and don't start while a vetting run is going (it can last past :58). Once live, promotions trigger the bot at any hour.

- [ ] **Step 0: Backlog.** Content vetted before S1 needs one promotion pass (P3-5). RPM repodata items are `not-checkable` and need a person's approval for the metadata units. Run the backlog promote and confirm those approvals first.
- [ ] **Step 1: Lab copy.** Fresh `~/146-manifest-bot-lab` on the PXE VM (README step 2).
- [ ] **Step 2: Project, allowlist and image.** `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit vet-git01`. The digest must already be pinned (Task 12 Step 4). Expected: `release` exists; the allowlist and `RELEASE_TOOLS_IMAGE` are set; `release-tools` is on the host (the pre-pull list, P3-8).
- [ ] **Step 3: Seed `release`.** `gitlab_seed.yml` for `release`; merge with `-e gitlab_seed_merge=true`. Expected: its MR pipeline's `unit-tests` pass.
- [ ] **Step 4: Runner, user, token, variables.** `lab/run-tools.sh ansible-playbook lab/playbooks/release_job.yml -e release_schedule_active=false`. Expected: the runner is online, locked and `ref_protected`; the user `manifest-bot` has Developer on `manifests` and Reporter on the other four; the `promotions` allowlist entries exist. Remind Joe once to back up the new `manifest-bot-token`.
- [ ] **Step 5: Seed `manifests` CI.** The MR with `check-lock` and `relock`. The `manifests` seed's marker already exists, so a plain seed does nothing (P3-14). Use `-e '{"gitlab_seed_update":["manifests"]}'`, with an update title naming this story (set it where `gitlab_seed_project.yml` reads it). Its pipeline passes, because `main` has no lock yet. Merge.
- [ ] **Step 6: First lock.** Run `propose-locks` from "Run pipeline". Expected: MR `manifest-bot/target-a` with the lock, green. The MR's pipeline runs as `manifest-bot`, and its `check-lock` job clones `release`, `catalog`, `promotions` and `bundles` with no 403 or 404 (this is the live check for AC7, C13). **Screenshot 1:** its description table. Show Joe, then merge.
- [ ] **Step 7: Prove the bot can't merge.** With the bot token, `git push` to `manifests` `main` is refused. Record the refusal text.
- [ ] **Step 8: Turn on the schedule.** Re-run Step 4 with `-e release_schedule_active=true`. Then measure `free -m` during an overlap of a vetting run and a release run, not at idle (P3-11), and record it.
- [ ] **Step 9: The real bump** (spec, live proof steps 4 to 6). Needs G2 live too. Wait for a real release, preferring `ansible-community-general`. Do `CHANGING.md` steps 1 to 7 only. Record the timestamps of each pipeline. **Screenshot 2:** the bot's pipeline with its upstream promotion pipeline.
- [ ] **Step 10: Owner edit.** On the bot branch, revert the pin move in the web editor. Click `relock`. Expected: the lock catches up and `check-lock` passes. **Screenshot 3:** the MR diff. Merge the bump MR.
- [ ] **Step 11: Record** the timestamps and outputs in the ledger `.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/progress.md`.

### Task 14: Docs

**Files:** `catalog/CHANGING.md`, `lab/seed/release/README.md`, `cross-enclave-architecture.md`, `docs/as-built/01-control-plane.md`, the vault implementation notes.

This task waits for Task 13's results. S2 (ocp content) and G2 (vetting starts on its own) may not be live. Write only what Task 13 proved. If either isn't live, add a "Not yet live" section naming what waits, and don't say the flow "runs on its own".

- [ ] **Step 1: `CHANGING.md`.** Steps 8 to 10 become "8 the import MR merges; then vetting, promotion and the bot run on their own. 9 review and merge the bot's MRs." Use that wording only once G2 and S2 are live. Update the flow picture and "Who does what". This file is in the catalog project, so it goes by a DMZ catalog MR, then crosses as an import MR.
- [ ] **Step 2: The rest.** The `release` project, the lock file and `check-lock` in `cross-enclave-architecture.md` and `01-control-plane.md`. Say that `manifest-bot` is a regular lab user. Run `python docs/as-built/check_pages.py`. Expected: PASS.
- [ ] **Step 3: Implementation notes** in the vault: what was built, the Rulings, the pre-flight amendments, the live timestamps.
- [ ] **Step 4: Commit** `docs: the manifest bot and lock files (#146)`.

### Task 15: Finish

- [ ] **Step 1: Screenshots** in `lab/tools/screenshots/` output, copied to the vault under `P1-F1-S8`, with no secrets visible.
- [ ] **Step 2: Vault sync.** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3: PR.** Title `feat(release): a bot proposes each target's lock file (P1-F1-S8)`. Body: what, the live proof, the Plan's calls, `Closes #146`, ending with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Use `gh pr create --body-file`.
- [ ] **Step 4: Tell Joe:** the Plan's calls, any Ruling from the ledger, and the backup reminder. Only Joe merges the PR. Run the vault sync again after the merge.

---

## Self-review

- **Spec coverage:** AC1 to AC3 in Task 6; AC4 and AC5 in Task 11; AC6 in Task 10; AC7 in Tasks 8 and 12, with the live check in Task 13 Step 6; AC8 in Task 13 Step 7; AC9 and AC10 in Task 13; AC11 in Tasks 13 to 15. Story AC7 (the bundle reads only the merged lock) is P1-F6-S2's, through `check_lock --mode build`.
- **Order risk:** the `manifests` CI change (Task 13 Step 5) must merge before the first lock. Otherwise the first lock merges unchecked. The image digest must be pinned (Task 12 Step 4) before `gitlab.yml` runs (Task 13 Step 2).
- **Dependency risk:** Task 13 needs P1-F5-S2 live (Ruling D), and Step 9 needs G2 and G4 live. Task 1 lists what is waiting.
- **No placeholders:** `<n>` is set to 146, and `#TBD` is gone (Ruling G).
- **Size:** fifteen tasks, nine of them small pure modules.
