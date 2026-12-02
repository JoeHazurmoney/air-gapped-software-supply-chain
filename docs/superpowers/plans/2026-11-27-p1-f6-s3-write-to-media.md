# P1-F6-S3 Write the Bundle to Media 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A manual `write-media` job copies one sealed bundle to media m2, proves it there with `sha256sum -c BUNDLE-MANIFEST`, and records the write on the `transfers` branch of `release`. The operator then moves the media with G1's script.

**Architecture:**
- A new locked runner, `vet-git01-media`, is the only one that mounts the media. It mounts the bundle staging folder read-only (`:ro,z`) and `/media/transfer` read-write (no `z`: the media mount carries a fixed label, so it can't be relabelled).
- `bin/write_media.py` in the `release` seed checks, copies, drops the page cache, runs `sha256sum -c` on the media, renames `.partial` to final, and pushes a JSON record with the `media-bot` token. It runs git only through `gitops.Git`.
- `media_job.yml` makes the runner, the branch, the token and the scoped CI variable. It is modelled on `bundle_job.yml` (the nearest merged runner play), with a different name, tag, memory and volumes.

**Tech Stack:** Python 3.12 (standard library) in G5's `release_tools` image, coreutils `sha256sum`, git, `unittest`, GitLab CE 19.6.1 CI on vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f6-s3-write-to-media-design.md`. Read it first. It is the authority where this plan is silent. Lines marked "Changed at pre-flight" there are binding.

**Pre-flight:** this plan was amended on 2026-11-30 against the merged code (main at 11bce63, with F6-S2 and F6-S4 merged as #160). The review is `.superpowers/sdd/2026-11-27-p1-f6-s3-write-to-media/preflight.md`. Row ids in the italic lines, such as A19, point to it. The ledger beside it, `progress.md`, holds Joe's rulings.

## Global Constraints

- **Task 1 is a gate.** P1-F6-S2 (G5), P1-F6-S4 (G6, the OpenShift archive) and P1-F0-S5 (G1) must be merged. G5 and G6 are one squash commit on main (#160). If an assumed interface differs, stop and report. Don't write around it.
- **Job image:** G5's `release_tools` (AlmaLinux 10, Python 3.12). Standard library only in `write_media.py`, plus the seed's own modules (`gitops`, `propose_locks`). No pip.
- **Unit tests run in the job image on the PXE VM,** never in Windows Python. Use the runner from Task 2.
- **Where the job aims things is not in the environment (A19).** A pipeline variable outranks a project variable, so a person who can start a pipeline could aim the token elsewhere. The job takes the GitLab address, CA file, and staging path from `bot.json` (`propose_locks.load_config`: `gitlab_url`, `ca_file`, `bundle.root`). The project path is `CI_PROJECT_PATH`, checked with `propose_locks._PROJECT_PATH`. The media path is a code constant, `MEDIA_MOUNT = "/media/transfer"`, with a test that it equals `transfer_media_mount`. The job refuses if `CI_SERVER_URL` differs from `bot.json`'s address. It reads only `BUNDLE`, `MEDIA_BOT_TOKEN` and `CI_JOB_TOKEN`. It also reads `CI_SERVER_URL`, `CI_PROJECT_PATH`, `CI_PIPELINE_URL`, `CI_JOB_ID` and `GITLAB_USER_LOGIN`. There is no `RELEASE_URL`, `BUNDLE_STAGING` or `MEDIA_MOUNT` variable.
- **One place runs git: `gitops.Git`.** No second token or retry block. The Git object takes the token and the CA file.
- **Runner volumes (A28).** Three shapes, checked by `media_job_checks.yml` and `test_ci.py`: the media runner has exactly its two mounts; the bundle runner has exactly its one (`/var/lib/sc-bundles:/bundles:rw,z`); every other `config.toml` has `volumes = []`. Only the media runner mounts `/media/transfer`. Only the bundle runner may mount `/bundles` read-write.
- **The job never erases the media.** It removes only `/media/transfer/<bundle>.partial/`, its own folder of that exact name. That covers its own failed write and a stale folder of the same name left by a killed run (Ruling F6S3-partial). It never removes another name.
- **Pinned values (checked against the spec, no change):** `COPY_BLOCK = 8 * 1024**2`; `SPACE_MARGIN = 1024**3`; `media_runner_memory_mb: 512`; `PUSH_TRIES = 3`; name pattern `^target-a-[0-9]{4}\.[0-9]{2}-[0-9]+$`.
- **Codes:** `BAD_NAME`, `NOT_SEALED`, `BAD_MANIFEST`, `STAGING_DIFFERS`, `NO_MEDIA`, `MEDIA_NOT_EMPTY`, `NO_SPACE`, `WRITE_FAILED`, `MEDIA_CHECK`, `PUSH_FAILED`, and `BAD_INPUT` (R2). `WriteError` has its own closed list. Don't import `BuildError`: its list can't take new codes.
- **Secrets.** `MEDIA_BOT_TOKEN` is protected, masked, and scoped to the environment `media/*` (Ruling F6S3-token). Only the job that names `environment: media/write` gets it. Lab secrets live only in the PXE VM's `~/bootc/lab/.lab-secrets/` (`/bootc/lab/.lab-secrets` in the tools container). No task prints a secret value. Every Ansible task that touches a token has `no_log`. Printing a file's name is fine.
- **Quiet-window rule for all live work (Task 6).** No changes, plays, merges or check runs on vet-git01 or vet-store01 from :47 to :58 or from :17 to :30 UTC. Nothing live from 01:40 to 02:35 UTC. Reads are fine at any minute. The write job is a play, so it follows the same rule (R9).
- **Live work is gated.** Joe's Phase 1 goal is the go-ahead for Task 6 (Ruling F6S3-live).
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Claude may merge GitLab MRs with `-e gitlab_seed_merge=true`, and may squash-merge the GitHub PR during the Phase 1 goal, then tells Joe (A47).
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/162-write-to-media-lab` (`lab/README.md` step 2).
- **Commits:** Conventional Commits ending in `(#162)`, then a blank line and a `Co-Authored-By` line naming the committer's real model (A46): implementers sign Sonnet 5.5, controller commits sign Opus. Write each message to a file; use `git commit -F`.
- **The move script** is `lab/hyperv/Move-TransferMedia.ps1`. Run it from the PowerShell tool as `powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 ...`. Auto mode blocks that from Bash.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Say "users" or "customers".

*Changed at pre-flight (2026-11-30): the gate lists G6. Settings come from bot.json. One place runs git. Three runner shapes. A same-name `.partial` may go. The token is scoped. The quiet-window rule is added. Commits end `(#162)` and name the real model. Claude merges the PR. The move script path is fixed, (A19, A20, A21, A28, A46, A47, A50, B13, F6S3-partial, F6S3-token, F6S3-live).*

## Plan's calls (tell Joe at the end)

1. **One module, `write_media.py`,** with a `Media` class (checks and copy) and a `Ledger` class (the push). The push is kept apart so the copy tests need no git. `Ledger` wraps a `gitops.Git`.
2. **The fault hook is a constructor argument** (`after_copy=None`), used only by the tests to change a byte after the copy.
3. **The build record is read from G5's `builds` branch with the job token** (`gitops.Git(CI_JOB_TOKEN, ca, work, user="gitlab-ci-token")`). A job may always read its own project. This is settled; the old "or `MEDIA_BOT_TOKEN`" fallback applies only if the live run shows the job token is refused. Then use `MEDIA_BOT_TOKEN`, which is a Developer and can read.

*Changed at pre-flight (2026-11-30): call 3 is settled, (A8, B2).*

## Rulings (made at pre-flight)

Joe's rulings are in `progress.md`: F6S3-partial, F6S3-token, F6S3-busy, F6S3-m2, F6S3-live, F6S3-bundle. The spec and the pre-flight did not answer the points below. Each is a ruling of this plan, with its cost if wrong.

- **R1. A stale `.partial` and the space check.** `Media.check` lets a real directory named exactly `<bundle>.partial` pass the empty-media check. `Media.write` removes it as its first step, after every refusal check has passed. So a refused run touches nothing. The space check does not count the bytes it will free. *Cost if wrong:* a false `NO_SPACE` on a nearly full media. With a 64 GiB media and a bundle of about 10 GB, that can't happen in the lab. A symlink or file of that name, and any other `.partial` name, give `MEDIA_NOT_EMPTY`.
- **R2. An eleventh code, `BAD_INPUT`.** It covers a bad `bot.json`, a differing `CI_SERVER_URL`, a bad `CI_PROJECT_PATH` and a missing token. `build_bundle.py` has the same code. Exit is 1, as the spec says. *Cost if wrong:* none; a reader sees one more code.
- **R3. A failed clone of `builds` gives `NOT_SEALED`.** An absent branch, an absent record, bad JSON, the wrong `state`, the wrong `bundle`, and a git fault all give `NOT_SEALED`. The message says which. We can't prove "sealed" in any of them. *Cost if wrong:* a TLS or token fault shows as `NOT_SEALED`. The message text still names it.
- **R4. Mount parse.** In `/proc/self/mountinfo`, the last entry for the mount path wins, its octal escapes (`\040`) are undone, and its fstype must be `xfs`. *Cost if wrong:* `NO_MEDIA` on a good drive. The live probe in Task 6 Step 2 would show it before the real write.
- **R5. A failed push after a good write is not auto-fixed.** The job prints: "The bundle is on the media and checked. The record was not pushed. Do not move the media. Tell Joe." A rerun gives `MEDIA_NOT_EMPTY`. *Cost if wrong:* a rare hand step in the lab (write the record by hand, or wipe and redo). A fix that re-records an identical bundle is a later story if it happens.
- **R6. The job's `environment` uses `action: prepare`,** as the acquire jobs do. It unlocks the scoped variable and makes no deployment. *Cost if wrong:* an extra row on the Environments page.
- **R7. The unit-test line also drops `MEDIA_BOT_TOKEN`.** The tests need no secret. The program's line drops the three older secrets only. *Cost if wrong:* none.
- **R8. The live `NO_MEDIA` proof stops the mount unit, not the disk.** Ruling F6S3-m2 says m2 stays as it is, so we don't detach it. Stopping `run-media-transfer.mount` makes `/media/transfer` a plain folder on `/run` (tmpfs), which is the exact case the check must catch. Then we start the unit again. *Cost if wrong:* if the unit won't restart, a guest restart (`Start-Lab.ps1`) fixes it. No custody line is written and nothing is wiped.
- **R9. Start the write by :36, or by :05.** The job is expected to run 5 to 10 minutes. So a start by :36 ends before :47, and a start by :05 ends before :17. *Cost if wrong:* the job overlaps vetting's hour or intake's, and may starve vet-git01's memory. The job has a 512 MB cap.
- **R10. After the seed MR merges, one "Run pipeline" on `main` makes the job appear.** A push to `main` starts no pipeline (the workflow allows only `pipeline`, `schedule` and `web`). The build pipeline of `target-a-2026.11-3` was made before the MR, so it has no `write-media` job. "Run pipeline" also starts `propose-locks`. *Cost if wrong:* one extra bot run. It pushes nothing when nothing has changed. The other option is to wait for the next 06:10 UTC schedule.
- **R11. The write probe removes only its own file.** C13's throwaway write test creates `.probe` and removes it in the same command. Then `ls -A` must show only `MEDIA-ID`. A left-over file would give `MEDIA_NOT_EMPTY`. *Cost if wrong:* delete the one file by hand; no wipe.
- **R12. Text that echoes `BUNDLE` is cut and quoted.** `BAD_NAME` and `NOT_SEALED` print the value with `repr()`, cut to 60 characters. A hostile value then can't forge a log line. *Cost if wrong:* none.
- **R13. If `MEDIA_BOT_TOKEN` also exists at scope `*`, `media_job.yml` fails.** It does not delete it. A copy at `*` would reach every main job. *Cost if wrong:* the operator removes the stray variable by hand.

## Review Focus

1. **The media is not mounted.** `/media/transfer` exists but is a plain folder. Must be `NO_MEDIA`, never a write. In the job container the path is a bind mount, so `os.path.ismount` is always true. The test reads mountinfo and needs fstype `xfs` (A33). Task 3, `test_plain_folder_is_no_media`.
2. **A changed manifest that passes its own check.** The media's manifest hash differs from the build record. Must be `MEDIA_CHECK`. Task 3, `test_manifest_swapped_is_media_check`.
3. **Hostile manifest paths** (`../x`, `/etc/x`, a duplicate, a newline). Must be `BAD_MANIFEST` before any write. Task 3, `test_manifest_paths_are_checked`.
4. **A failure halfway.** The `.partial` folder is gone and no record is pushed. Task 3, `test_failure_removes_partial`; Task 4, `test_no_push_after_failure`.
5. **A killed run.** A stale same-name `.partial` is removed, and only that. Task 3, the R1 tests.
6. **Other runners gain no volumes, and the token stays with one job.** Task 5's `test_ci` tests, `media_job_checks.yml`, and the `environment` scope on `MEDIA_BOT_TOKEN`.
7. **Where the token can go.** The URL, CA and staging path come from `bot.json`, never from variables. Task 4, `test_main_reads_no_endpoint_from_env`, and `test_token_never_printed`.

*Changed at pre-flight (2026-11-30): focus 1 uses mountinfo, 5 to 7 added, (A18, A19, A33, C4, C7, F6S3-partial, F6S3-token).*

---

## File Structure

- `lab/seed/release/bin/write_media.py` (new): `WriteError`, `valid_name`, `read_manifest`, `read_build_record`, `Media`, `record`, `Ledger`, `Deps`, `main`.
- `lab/seed/release/tests/test_write_media.py` (new).
- `lab/seed/release/.gitlab-ci.yml` (G5's): the `write-media` job.
- `lab/seed/release/tests/test_ci.py` (G5's): the new job's tests, the amended mount test.
- `lab/seed/release/README.md` (G5's): the operator's three steps, the busy windows, and the variables table.
- `lab/playbooks/media_job.yml`, `lab/playbooks/media_job_checks.yml` (new).
- `lab/inventory/group_vars/gitlab_servers.yml`: the `media_*` values.
- `.superpowers/sdd/2026-11-27-p1-f6-s3-write-to-media/run-tests.sh` (git-excluded).
- Not changed: `lab/playbooks/templates/gitlab-runner-config.toml.j2`. It has taken `__runner.volumes` since F6-S2 (A26).
- Docs: `lab/README.md` (a new section 23), `docs/as-built/08-bundle-build.md`, `docs/as-built/05-lab-and-operations.md` (one pointer), `cross-enclave-architecture.md` (data plane stage 7).

*Changed at pre-flight (2026-11-30): template is not edited, `test_ci.py` and the bundle page are listed, (A26, A48, B4, B8, C10, C14).*

---

### Task 1: The gate. Merge main, confirm what this builds on, re-check every interface

**Files:** none changed. Results go in the story's ledger, `.superpowers/sdd/2026-11-27-p1-f6-s3-write-to-media/progress.md`.

- [ ] **Step 1:** `git fetch && git merge origin/main`. The worktree starts from 11bce63, so expect nothing to merge. Confirm the stories are merged: `git log --oneline origin/main | grep -E "P1-F6-S2|P1-F6-S4|#160"` and `git log --oneline origin/main | grep P1-F0-S5` (A50). The old PR numbers #154 and #155 are inside #160.
- [ ] **Step 2: G5's interfaces.** Read the merged code and confirm each (the pre-flight found all of these true; Task 1 re-checks them):
  - `bundle_staging_dir: /var/lib/sc-bundles` and `bundle_mount_dir: /bundles` in `lab/inventory/group_vars/gitlab_servers.yml`; the folder is `root:root` mode 0750;
  - `builds/<bundle>.json` on branch `builds`, with `bundle`, `state: sealed`, `manifest_sha256` (the SHA-256 of the `BUNDLE-MANIFEST` text), `target`, `lock_commit`, `total_bytes`, `created`, and maybe `pipeline_url`;
  - `BUNDLE-MANIFEST` is `<hex>  <path>`, sorted, LF, every file but itself (`bundle_manifest.write_sums`);
  - the image key `release_tools`, `gitlab_release_tools_image` (pinned by digest), and the tag in the `all.yml` comment (`inputs-48b8d4cabfa0` at pre-flight);
  - `stages: [test, propose, bundle]` in the seed `.gitlab-ci.yml` (A15).
- [ ] **Step 3: G1's interfaces.** Confirm `transfer_media_mount: /media/transfer`, the real path `/run/media/transfer`, and the unit `run-media-transfer.mount` (`transfer_media_unit`). Confirm the options `rw,nodev,nosuid,noexec,context=system_u:object_r:container_file_t:s0`. `/media/transfer/MEDIA-ID` holds `m2` and a newline. `lab/hyperv/Move-TransferMedia.ps1 -Media m2 -Status` reads only. Don't change anything on the media here.
- [ ] **Step 4: The repo's interfaces.** Confirm `tasks/gitlab_bot_token.yml` still takes `__bt: {project_id, name, scopes, access_level, file}` and gives `__bot_token_value`. Confirm the runner template's no-cache branch ends with `volumes = {{ __runner.volumes | default([]) | to_json }}` and that `test_runner_template_volumes_optional` pins it. This is the expected state, not a difference.
- [ ] **Step 5:** If anything differs, stop and report the difference and its effect on Tasks 3 to 6. If the manifest is JSON, stop: that is the batch conflict in the spec's Risks.

*Changed at pre-flight (2026-11-30): gate grep, the template is already changed, unit name and move script path, merge of F6-S4, (A27, A31, A50, C1, B11).*

### Task 2: The test runner

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f6-s3-write-to-media/run-tests.sh` (git-excluded, not committed)

- [ ] **Step 1:** Copy `C:/Users/user/Documents/claude-code/asc-155-p1-f6-s4-ocp-archive/.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/run-tests.sh`. It already has a `release` target (`run "$REL" /t/lab/seed/release tests`) and tars `bundle_job.yml`, `release_job.yml`, `vetting_job.yml` and `lab/images/release-tools`. Do not copy the older `asc-57` runner: it lacks those files and `test_ci` would fail. If the asc-155 folder is gone, rebuild it from the plan of F6-S2 and say so.
- [ ] **Step 2:** Set `WT` to this worktree and the remote folder to `~/162-write-to-media-test-$$-$RANDOM`. Add `lab/playbooks/media_job.yml lab/playbooks/media_job_checks.yml` to the `tar` line. Set `REL` to the tag in the `all.yml` comment for `release_tools`. Set `PXE_IP` if Start-Lab printed a new address.
- [ ] **Step 3:** `bash <runner> all`. Expected: PASS with G5's and G6's tests. If not, stop and report.

*Changed at pre-flight (2026-11-30): copy the asc-155 runner, add the two media playbooks to its tar line, (A45, C2).*

### Task 3: `write_media.py`: checks, copy and the media check

**Files:**
- Create: `lab/seed/release/bin/write_media.py`, `lab/seed/release/tests/test_write_media.py`

**Interfaces:**
- Constants: `COPY_BLOCK`, `SPACE_MARGIN`, `MEDIA_MOUNT = "/media/transfer"`, `MEDIA_USER = "media-bot"`, `NAME = re.compile(r"target-a-[0-9]{4}\.[0-9]{2}-[0-9]+")` (matched in full), and the closed `CODES` tuple from Global Constraints.
- `class WriteError(Exception)`: `.code` (in `CODES`; any other value raises `ValueError`) and `.msg`. `str()` is `<code>: <msg>`. A parallel class, not `BuildError`.
- `valid_name(bundle) -> str`: the name, or `WriteError("BAD_NAME")`. The message uses `repr()` cut to 60 characters (R12).
- `read_manifest(path: str) -> list[tuple[str, str]]`: `(hex, relpath)` in file order. Raises `WriteError("BAD_MANIFEST")` for a bad line, `..`, a leading `/`, a backslash, a control character, an empty path or a duplicate. The build already refuses `\` and new lines, so this is defence in depth (A11).
- `read_build_record(git, url, bundle, work) -> dict`: clones branch `builds` of `url` with the Git object `git`, reads `builds/<bundle>.json` with `git.show`, and returns it. `git` is `gitops.Git(CI_JOB_TOKEN, ca_file, work, user="gitlab-ci-token")`. Every one of these gives `NOT_SEALED` (R3): the clone fails, the file is absent (`NoSuchPath`), the JSON is bad, `state` is not `sealed`, `bundle` differs from the name, or `manifest_sha256` is not 64 lower-case hex.
- `class Media(staging: str, mount: str, media_id: str = "m2", after_copy=None, run=subprocess.run, mountinfo: str = "/proc/self/mountinfo", say=lambda line: None)`:
  - `check(bundle: str, sealed_sha256: str) -> list[tuple[str, str]]`: the spec's section 2 checks, in its order, after `read_build_record` has passed. It returns the manifest. The staging hash must equal `sealed_sha256`, or `NOT_SEALED`.
  - Mount test (A33): read `mountinfo`, find the last entry whose mount point is `mount` (R4), and require fstype `xfs`. Otherwise `NO_MEDIA`. Then read `MEDIA-ID`, strip it, and compare with `media_id` (G1 writes `m2` and a newline). Otherwise `NO_MEDIA`. Do not use `os.path.ismount`: in the job container the path is a bind mount, so it is always true.
  - Empty test: only `MEDIA-ID` may be on the media, plus a real directory named exactly `<bundle>.partial` (R1). Anything else gives `MEDIA_NOT_EMPTY`.
  - Size (A9): `size_bytes` is the sum of `st_size` of every manifest-listed file plus `BUNDLE-MANIFEST`. `files` is the manifest lines plus one. The space check uses the same sum plus `SPACE_MARGIN`.
  - `write(bundle: str, manifest, sealed_sha256: str) -> dict`: first remove a stale `<bundle>.partial` (R1; it says `INFO removed ...` through `say`). Then copy into `<bundle>.partial/`, `fsync` and `os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)` per file, `os.sync()`, then `run(["sha256sum", "--check", "--strict", "--quiet", "BUNDLE-MANIFEST"], cwd=partial)`. Then the manifest hash check, the rename and a directory `fsync`. Returns `{"size_bytes", "files", "manifest_sha256"}`.
  - On any exception inside `write`, it removes `<bundle>.partial/` and raises `WriteError` (`MEDIA_CHECK` or `WRITE_FAILED`). The test seam for a copy fault is `mock.patch("write_media.os.fsync", side_effect=...)`.

- [ ] **Step 1: Failing tests** (temporary folders; a fake mountinfo file; a fake Git object):
  - `test_bad_name_is_refused`: `target-b-2026.12-1` and `target-a-2026.12` give `BAD_NAME`, and a name with a new line gives `BAD_NAME` with no raw new line in `.msg`.
  - `test_record_not_sealed_states`: the clone fails; the record is absent; the JSON is bad; `state` is `building`; `bundle` is another name; the hash is not hex. Each gives `NOT_SEALED`.
  - `test_manifest_hash_differs_from_record`: the staging manifest hash differs from `sealed_sha256`. `NOT_SEALED`.
  - `test_manifest_paths_are_checked`: each hostile path gives `BAD_MANIFEST`, and the media folder is unchanged.
  - `test_staging_extra_file_and_symlink`: an unlisted file, then a symlink. `STAGING_DIFFERS`.
  - `test_listed_file_missing`: a listed file is not in staging. `STAGING_DIFFERS`.
  - `test_plain_folder_is_no_media`: mountinfo shows `tmpfs` for the mount path, or no entry at all. `NO_MEDIA`. Nothing is written.
  - `test_xfs_mount_passes`: two entries for the path, the last one `xfs`, passes; the last one `tmpfs` gives `NO_MEDIA`.
  - `test_wrong_media_id`: `MEDIA-ID` reads `m1`. `NO_MEDIA`. `m2` plus a newline passes.
  - `test_media_not_empty`: an old bundle folder gives `MEDIA_NOT_EMPTY`. So do a `.partial` of another name, a file named `<bundle>.partial`, and a symlink named `<bundle>.partial`.
  - `test_stale_same_name_partial_is_removed` (F6S3-partial): a real `<bundle>.partial` with files is there. `check` passes. `write` removes it and writes the bundle. `MEDIA-ID` is untouched, and `say` got the `INFO removed` line.
  - `test_refused_run_leaves_stale_partial`: the stale folder is present and `NO_SPACE` fires. The folder is still there.
  - `test_no_space`: `shutil.disk_usage` patched below size plus 1 GiB. `NO_SPACE`.
  - `test_good_write`: three files in two folders. The final folder exists, `.partial` doesn't, and `sha256sum -c` was run with `cwd` set to the `.partial` folder. `size_bytes` equals the sum of the sizes plus the manifest's size. `files` is four. `manifest_sha256` is right.
  - `test_changed_byte_fails`: `after_copy` flips one byte. `MEDIA_CHECK`, and no `.partial` or final folder is left.
  - `test_manifest_swapped_is_media_check`: `after_copy` rewrites the file and the manifest line together. `sha256sum` passes, but the hash differs from the record. `MEDIA_CHECK`.
  - `test_failure_removes_partial`: `os.fsync` raises `OSError` on the second file. `WRITE_FAILED`, no `.partial`.
- [ ] **Step 2:** `bash <runner> release`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Copy in `COPY_BLOCK` reads.
- [ ] **Step 4:** `bash <runner> release`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): write a sealed bundle to the media and check it there (#162)`.

*Changed at pre-flight (2026-11-30): `read_build_record` is added. The mount test uses mountinfo. Size and files are defined. A same-name `.partial` is removed. There are more tests. The target is `release`. The error class is its own, (A8, A9, A33, A44, B1, B2, B12, B13, C3, C4, F6S3-partial).*

### Task 4: The record, the CLI and the CI job

**Files:**
- Modify: `lab/seed/release/bin/write_media.py`, `lab/seed/release/tests/test_write_media.py`, `lab/seed/release/.gitlab-ci.yml`, `lab/seed/release/tests/test_ci.py`

**Interfaces:**
- `record(bundle: str, result: dict, env: dict, now: datetime, gitlab_url: str) -> tuple[str, dict]`: the path `transfers/<bundle>/<YYYYMMDDTHHMMSSZ>.json` and the body in the spec's section 4. Check the shape of the three predefined values, as the build does (A42). `operator` must match `[A-Za-z0-9_][A-Za-z0-9_.-]*`. `pipeline` must start with `gitlab_url + "/"` and hold no whitespace. `job` must be digits. Any value that fails is written as `null`.
- `class Ledger(git, url: str, branch: str = "transfers")`: `push(path: str, body: dict) -> None`. `git` is a `gitops.Git(MEDIA_BOT_TOKEN, ca_file, work, user=MEDIA_USER)`. Each try makes a fresh clone of `branch`, reads its tip with `git.head`, writes the file, commits it as `media-bot <media-bot@noreply.vet-git01>` with `git.commit`, and calls `git.push_force_with_lease(repo, branch, tip)`. On `PushRefused` it tries again, up to `PUSH_TRIES`, then `WriteError("PUSH_FAILED")`. Any other `GitError` is `PUSH_FAILED` at once. The file name is unique, so a fresh clone can't conflict.
- `class Deps`: a dataclass as in `build_bundle.Deps`: `git` (a factory `git(token, cafile, workdir, user)`), `media` (a factory for `Media`), `clock()`. Tests pass fakes. The real `main` fills it with `gitops.Git`, `Media` and `datetime.now`.
- `main(argv=None, env=None, deps=None) -> int`: reads `BUNDLE`, `MEDIA_BOT_TOKEN`, `CI_JOB_TOKEN` and the `CI_*` names in Global Constraints. It loads `bot.json` with `propose_locks.load_config(propose_locks.CONFIG_FILE)`. A bad config, a `CI_SERVER_URL` that differs from `bot.json`, a bad `CI_PROJECT_PATH` or a missing token is `BAD_INPUT`, and nothing is touched. Staging is `cfg["bundle"]["root"]` and the media path is `MEDIA_MOUNT`. It prints one line per step, then `MEDIA OK <bundle> <manifest_sha256>`, then `NEXT: Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. Exit 0, or 1 with `ERROR <code>: <msg>`. Every line goes through `propose_locks._Say([MEDIA_BOT_TOKEN, CI_JOB_TOKEN])`, which blanks both tokens (A43). On `PUSH_FAILED` after a good write it also prints the R5 text.
- CI job (A15, A16, A17, A18). It is on stage `bundle`, because `stages` and `test_stages` pin three stages. It is manual and `allow_failure: true`, so it never blocks a pipeline.

```yaml
write-media:
  stage: bundle
  tags: [media-write]
  image: $RELEASE_TOOLS_IMAGE
  resource_group: write-media
  timeout: 30m
  environment:
    name: media/write
    action: prepare
  rules:
    - if: >-
        $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_COMMIT_REF_PROTECTED == "true"
        && ($CI_PIPELINE_SOURCE == "pipeline" || $CI_PIPELINE_SOURCE == "schedule"
            || $CI_PIPELINE_SOURCE == "web")
      when: manual
      allow_failure: true
  variables:
    BUNDLE: ""
  script:
    - env -u MANIFEST_BOT_TOKEN -u NEXUS_PASSWORD -u RELEASE_BOT_TOKEN -u MEDIA_BOT_TOKEN python3 -m unittest discover -s tests
    - env -u MANIFEST_BOT_TOKEN -u NEXUS_PASSWORD -u RELEASE_BOT_TOKEN python3 bin/write_media.py
```

  The file's header comment must say why: `write-media` is the only job with `environment: media/write`, so only it gets `MEDIA_BOT_TOKEN`. The job sets no variable the code reads except `BUNDLE`. Add a comment block like the ones above `build-bundle`.

- [ ] **Step 1: Failing tests.** In `test_write_media.py`:
  - `test_record_fields`: every field in the spec, the stamp in UTC, `operator` from `GITLAB_USER_LOGIN`.
  - `test_record_shape_checks`: a login with a space, a `pipeline` outside `gitlab_url`, a `pipeline` with whitespace, and a job id `12x` each give `null` for that field. Good values pass.
  - `test_push_retries_then_fails`: a fake Git raises `PushRefused` every time. Three clones, then `PUSH_FAILED`. A fake that refuses once then accepts passes on try two.
  - `test_push_shape`: the commit author is `media-bot <media-bot@noreply.vet-git01>`, the branch is `transfers`, the lease is the tip read, and the file path is right.
  - `test_no_push_after_failure`: `Media.write` raises. `Ledger.push` is never called; exit 1.
  - `test_main_prints_next_command`: a good run ends with the `NEXT:` line.
  - `test_token_never_printed`: the fake Git raises a `GitError` whose text holds both tokens. The output holds `***` and neither token, on success and on failure (C7).
  - `test_main_refuses_a_changed_server_url`: `CI_SERVER_URL` differs. `BAD_INPUT`, and no Git object was made.
  - `test_main_reads_no_endpoint_from_env`: `RELEASE_URL`, `BUNDLE_STAGING` and `MEDIA_MOUNT` are set to odd values. The fakes see `bot.json`'s root and `/media/transfer` only.
  - `test_bad_input_cases`: a missing token and a bad `bot.json` give `BAD_INPUT`.
  - `test_failed_push_after_good_write_says_so`: `PUSH_FAILED` prints the R5 text.

  In `test_ci.py` (they run in the lab copy):
  - `test_write_media_manual_on_main_only`: `stage` is `bundle`, tag `media-write`, `image`, `resource_group` `write-media`, `timeout` `30m`, one rule, `when: manual` and `allow_failure: true`, the default-branch and protected words, the three sources, and no `merge_request_event`.
  - `test_write_media_drops_the_other_secrets`: the test line drops the four names; the program line drops exactly the three older ones, and runs `python3 bin/write_media.py`.
  - `test_write_media_sets_only_BUNDLE`: its `variables` is `{"BUNDLE": ""}` and the file sets no other variable.
  - `test_write_media_is_scoped_to_its_environment`: `environment.name` is `media/write`, and no other job has an `environment`.
  - `test_media_mount_constant_matches_inventory`: `write_media.MEDIA_MOUNT` equals `transfer_media_mount` in `group_vars/transfer_media.yml`.
  - `test_stages` stays as it is.
- [ ] **Step 2:** `bash <runner> release`. Expected: FAIL.
- [ ] **Step 3: Implement.** The token reaches git only through `gitops.Git`. Never put it in a URL or a command line.
- [ ] **Step 4:** `bash <runner> release`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): add the write-media job and its transfers record (#162)`.

*Changed at pre-flight (2026-11-30): job on stage `bundle` with the build-bundle shape, `env -u` lines, `environment` scope, `gitops.Git` replaces the new Ledger, `deps` for tests, `test_ci.py` added, redaction test fixed, record shape checks, no env endpoints, (A15, A16, A17, A18, A19, A20, A21, A42, A43, B4, B6, B7, B14, C6, C7, C8, F6S3-token).*

### Task 5: The runner, the branch and the token

**Files:**
- Modify: `lab/inventory/group_vars/gitlab_servers.yml`, `lab/seed/release/tests/test_ci.py`
- Create: `lab/playbooks/media_job.yml`, `lab/playbooks/media_job_checks.yml`

**Interfaces:**
- `gitlab_servers.yml`: `media_runner_name: "{{ inventory_hostname }}-media"`, `media_runner_container: gitlab-runner-media`, `media_runner_dir: /var/lib/gitlab-runner-media`, `media_runner_tags: [media-write]`, `media_runner_memory_mb: 512`, `media_transfers_branch: transfers`, `media_bot: media-bot`, `media_env_scope: "media/*"`, `media_bot_token_file: "{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-release-media-bot-token"`.
- `media_job.yml` (vet-git01): modelled on `bundle_job.yml` (A5). `__runner` has `name`, `container`, `zone`, `registered_to`, `url`, `image`, `config_dir`, `rootless: false`, `cache: false`, `memory_mb` and `volumes`: `["{{ bundle_staging_dir }}:/bundles:ro,z", "{{ transfer_media_mount }}:{{ transfer_media_mount }}:rw"]`. There is no `z` on the media volume. It asserts the image is pinned by digest, that `bundle_mount_dir == '/bundles'`, and that the staging folder exists (`bundle_job.yml` makes it; if it is missing, say to run that play first). The media runner is rootful, like the bundle runner, and its job containers run as root, so the root-owned `0750` staging folder reads fine (A4). The play then creates:
  - the runner (project runner on `release`, locked, `ref_protected`, tag `media-write`, `run_untagged: false`);
  - the `transfers` branch from `main` if it is missing (as `release_job.yml` does for `builds`), protected exactly like `builds`: push 30 (Developers), merge 0 (no one), no force push (A22, A23);
  - the `media-bot` token through `tasks/gitlab_bot_token.yml` (`__bt`: `project_id`, `name: media-bot`, `scopes: [write_repository]`, `access_level: 30`, `file: media_bot_token_file`);
  - the CI variable `MEDIA_BOT_TOKEN`: protected, masked, `env_var`, `environment_scope: media/*` (A18). If a `MEDIA_BOT_TOKEN` exists at scope `*`, the play fails and says so (R13).
- `media_job_checks.yml` checks six things.
  - The runner is online, locked, tagged and `ref_protected`.
  - `transfers` is protected with push 30, merge 0 and no force push.
  - The token is accepted (`personal_access_tokens/self`, status only).
  - The variable is protected, masked and scoped to `media/*`, with no copy at another scope.
  - The three runner shapes (A28). The media runner's `config.toml` has exactly its two volumes. The bundle runner's has exactly `["/var/lib/sc-bundles:/bundles:rw,z"]`. Every other `config.toml` under `/var/lib/gitlab-runner*` and `/etc/gitlab-runner` has `volumes = []`.
  - Only the media runner's file mentions `/media/transfer`. These tasks read config files that hold runner tokens, so they use `no_log` and show only the volume lines.

- [ ] **Step 1: Failing tests** in `test_ci.py` (C9). They fail now because `media_job.yml` does not exist:
  - `test_media_runner_variables`: the values above, and `media_runner_memory_mb == 512`.
  - `test_media_job_playbook`: runner name, container, `memory_mb`, `cache` false and `rootless` false. It checks the two volumes exactly. It checks the runner settings (`tag_list`, `run_untagged` false, `ref_protected`, `locked`). It checks the `transfers` protection (`[30]`, `[0]`, no force push), the token task's `__bt`, and the variable's `environment_scope` and flags.
  - Amend `test_only_bundle_runner_mounts_bundles_rw` on purpose (B8, A28): the runners with `volumes` are now `bundle_job.yml` and `media_job.yml`. The media one has exactly its two mounts. `:/bundles` may appear only in those two files, and in `media_job.yml` only with `:ro`. `/media/transfer` appears only in `media_job.yml` (and the inventory). Keep the bundle runner's one mount as it is.
  Run `bash <runner> release`. Expected: FAIL.
- [ ] **Step 2: Implement** the variables and both playbooks. Do not edit the runner template (A26).
- [ ] **Step 3: Check.** `bash <runner> release`. Expected: PASS. Then `lab/run-tools.sh ansible-playbook lab/playbooks/media_job.yml --syntax-check` and the same for `media_job_checks.yml` on the lab copy. Syntax checks touch no host.
- [ ] **Step 4: Commit** `feat(lab): a media runner, the transfers branch and the media-bot token (#162)`.

*Changed at pre-flight (2026-11-30): the template edit is dropped. The play follows `bundle_job.yml` with its real keys. The staging mount is `:ro,z`. `transfers` copies `builds`. The token is scoped to `media/*`. There are three runner shapes. The failing check is real. `test_ci.py` is amended. The `--check` on `vetting_job.yml` is gone, (A3, A4, A5, A18, A22, A23, A26, A28, A32, B8, B9, B10, B11, C9, C10, C11, F6S3-token).*

### Task 6: LIVE, GATED. Deploy, prove and take the screenshots

**Gates:**
- Joe's Phase 1 goal is the go-ahead (Ruling F6S3-live).
- **Quiet windows (every change below).** No changes, plays, merges or check runs on vet-git01 or vet-store01 from :47 to :58 or from :17 to :30 UTC, and nothing live from 01:40 to 02:35 UTC. A change is a playbook run, a seed MR merge, "Run pipeline", a play of `write-media`, a start or stop of the mount unit, or the move. Reads are fine at any minute. Examples are `-Status`, `cat`, `ls`, `findmnt` and API reads.
- The gaps are :00 to :16 and :31 to :46. Look at the clock before each change. Start a change only if it will end before the gap closes. Start the write by :36 or by :05 (R9).
- The move has its own rules too: not from :47 to :58, not while `lab-running-jobs.sh` lists a job, and not across 02:00 UTC.
- A sealed bundle: `target-a-2026.11-3` (Ruling F6S3-bundle). It is the newest, and the one built from merged code.
- m2 is on vet-git01 and empty (Ruling F6S3-m2). Use it as it is. **No wipe.** Do not run `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`. (If m2 were ever elsewhere, that command is the only way to bring it back, and it deletes the disk. Don't do that here without Joe.)

- [ ] **Step 1: Reads, any time.**
  - `-Status` says m2 is on vet-git01. On vet-git01: `findmnt -n -o FSTYPE,OPTIONS /run/media/transfer` shows `xfs` and `rw`; `cat /media/transfer/MEDIA-ID` says `m2`; `ls -A /media/transfer` shows only `MEDIA-ID`.
  - `ls -A /var/lib/sc-bundles` lists `target-a-2026.11-3` and no `target-a-2026.11-3.partial`. The build record `builds/target-a-2026.11-3.json` on `release` has `state: sealed`.
  - If m2 is elsewhere or holds anything, stop and ask Joe. Log the start time in `progress.md`.
- [ ] **Step 2: Deploy and probe (in a gap).** Refresh the lab copy. Run `lab/run-tools.sh ansible-playbook lab/playbooks/media_job.yml`, then `media_job_checks.yml`. Expected: PASS, with the three runner shapes right. Also run `lab/run-tools.sh ansible-playbook lab/playbooks/bundle_job.yml --check --diff`. Expected: no change, which shows the bundle runner is as it was.
  Then the write probe (C13, R11): in one command on vet-git01, `sudo podman run --rm --network none --pull=never -v /media/transfer:/media/transfer:rw <gitlab_release_tools_image> sh -c 'touch /media/transfer/.probe && rm /media/transfer/.probe'`. Expected: exit 0, and `ls -A /media/transfer` shows only `MEDIA-ID`. If SELinux refuses, stop: Step 7 would fail late. Read `journalctl` for the denial and report.
- [ ] **Step 3: Secret reminder (controller).** `media_job.yml` made a new lab secret: the file `vet-git01-release-media-bot-token` in the PXE VM's `~/bootc/lab/.lab-secrets/`. Tell Joe once, in this task's report and again in the final "Needed From You": back up the lab secrets with your own script. Name the file. Never print or paste its content, and never run `cat` on it.
- [ ] **Step 4: Seed MR (in a gap).** For `release`: `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["release"]}' -e gitlab_seed_update_title="release: write-media (P1-F6-S3)"`. Its pipeline runs the unit tests. Merge with `-e gitlab_seed_merge=true`.
- [ ] **Step 5: Make the job appear (in a gap; R10).** A push to `main` starts no pipeline. In `supply-chain/release`, use "Run pipeline" on `main` once. It also starts `propose-locks`, which pushes nothing when the lock hasn't changed. Wait until `lab-running-jobs.sh` lists nothing. The manual `write-media` job is now in that pipeline.
- [ ] **Step 6: Refusals.**
  - Play `write-media` with `BUNDLE=target-b-2026.12-1` (in a gap). Expected: `ERROR BAD_NAME`. Nothing is touched.
  - `NO_MEDIA` (R8; in a gap): on vet-git01 `sudo systemctl stop run-media-transfer.mount`. Play `write-media` with `BUNDLE=target-a-2026.11-3`. Expected: `ERROR NO_MEDIA`, and `ls -A /media/transfer` on vet-git01 is empty. Then `sudo systemctl start run-media-transfer.mount`, and repeat Step 1's reads: `xfs`, `MEDIA-ID` says `m2`. If the unit won't stop (`BUSY`), skip this and report that AC4's live part is unproven.
- [ ] **Step 7: The write (start by :36 or :05).** Play `write-media` with `BUNDLE=target-a-2026.11-3`. Sample `free -m` on vet-git01 every 15 seconds from a second SSH session (a read). Record the copy and check times. Expected: green, the log shows the `sha256sum` check and `MEDIA OK`, and a record `transfers/target-a-2026.11-3/<stamp>.json` is on the `transfers` branch. Its `manifest_sha256` equals the build record's. `ls -A /media/transfer` shows `MEDIA-ID` and `target-a-2026.11-3` and no `.partial`.
- [ ] **Step 8: The move (in a gap, with no job running).** From the repo root, in the PowerShell tool: `powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. No `-Wipe`. Expected: the new custody line holds the record's manifest hash. Then run `-Verify`. The custody log has a known cut (issue #157). If `-Verify` fails for that reason, note it with #157 and don't repair it here.
- [ ] **Step 9: Screenshots,** one to three (spec, Live proof). No tokens visible. Save under the vault's `screenshots/P1-F6-S3/` and add them to the Screenshots note. Record the times and the lowest free memory in `progress.md`.

*Changed at pre-flight (2026-11-30): the quiet-window rule is added. The G1 commands are real. m2 is used as it is, with no wipe. The bundle is `target-a-2026.11-3`. A write probe is added. The secret reminder is its own step. A step shows how the job appears. `NO_MEDIA` is proven by stopping the mount. `-Verify` and #157 are noted, (A28, A37, A38, A40, A41, B10, C12, C13, F6S3-m2, F6S3-bundle, F6S3-live, F6S3-busy).*

### Task 7: Docs

**Files:** `lab/seed/release/README.md`, `lab/README.md`, `docs/as-built/08-bundle-build.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md`.

- [ ] **Step 1: The seed README.** Write the operator's three steps, what the job checks, the record, and the measured times. Include:
  - **Attach (A37).** If m2 isn't on vet-git01, the command is `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`. `-Wipe` deletes the disk and makes a new empty one. It is the only way into vetting. Do it only with Joe's say-so if m2 holds anything.
  - **Play (A41).** Play `write-media` from the build's own pipeline, or the latest scheduled one, after the seed MR has merged. A build made before the MR has no `write-media` job. "Run pipeline" also starts `propose-locks`.
  - **Busy windows (A40).** The rule and a pointer to the as-built page (Step 2). The job doesn't check them.
  - **After the green job (B16).** When `transfers/<bundle>/` shows the record, the bundle is recorded. Only then does the "Pruning" step above apply.
  - **Killed run.** A cancel, a timeout or an out-of-memory kill can leave `<bundle>.partial` on the media. Playing the job again for the same name removes it first. Nothing else on the media is erased.
  - **Variables table (B9).** Amend the sentence "Nothing else is a variable" and add a row: `MEDIA_BOT_TOKEN`, the `media-bot` token, scoped to `media/*`, given only to `write-media`.
- [ ] **Step 2: The as-built page.** Extend `docs/as-built/08-bundle-build.md` (it exists now; A48). Add a section "Writing the bundle to media (P1-F6-S3)" with a Mermaid picture of the write and the record, the checks, the codes and the live results. Fix the lines that say media is "not built" or "not part of this page", and the open item about the media job having no start check. Then add a **Busy windows for the media write** section (Ruling F6S3-busy). It must say:
  - what each window protects, as page [05](05-lab-and-operations.md) lists them. :47 to :58 protects the hourly vetting job and vet-git01's small memory. :17 to :30 protects the hourly intake job and the hand-run proof evidence. 01:40 to 02:35 protects the nightly jobs, the Nexus cleanup at 02:25 and the compaction at 02:30;
  - the move's own rules from `Move-TransferMedia.ps1`: not :47 to :58, not while a CI job runs, not across 02:00 UTC;
  - that the media job does **not** check any window in code. It is a rule for people. The code check is issue [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156), after Phase 1;
  - which windows exist only because of the lab's small hosts: the vetting window, and the intake window, mostly. The nightly window does not: two jobs that change the same store need a real guard in production too. Page 05's issue #158 is the Phase 2 work.
  Add one line to page 05's "Who enforces them": the media write is also a rule for people, with a link to the new section.
- [ ] **Step 3: The lab README and the architecture note.** Add `lab/README.md` section 23, "Write a bundle to the media: P1-F6-S3". It has the deploy steps, the three operator steps and the real move command with its path. Add the write to stage 7 of `cross-enclave-architecture.md`, which already names m2.
- [ ] **Step 4:** `python docs/as-built/check_pages.py`. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `docs: writing a bundle to the transfer media (#162)`.

*Changed at pre-flight (2026-11-30): the existing bundle page is extended. The three operator facts are added. The busy windows are explained. The variables table and the prune link are fixed. The lab README section number is set, (A37, A40, A41, A48, B9, B15, B16, C14, F6S3-busy).*

### Task 8: Finish

- [ ] **Step 1:** Add a P1-F6-S3 section to the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): the times, the calls, the rulings R1 to R13, and what P1-F7-S2 can rely on.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`. Expected: the spec and plan rows in Implementation plans.
- [ ] **Step 3: PR.** Body in a scratchpad file. `gh pr create --base main --title "feat(release): write the bundle to media 2 and record it (P1-F6-S3)" --body-file <file>`. The body lists what changed, the MR, the proof and the calls. It has `Closes #162` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** During the Phase 1 goal, Claude squash-merges the PR once the checks pass, then tells Joe (A47). Then run the vault sync again, and delete the local branch.
- [ ] **Step 5: Final message.** End with "Needed From You". Repeat the secret-backup reminder for the file `vet-git01-release-media-bot-token`. Name the open issues #156 (busy-window check in code) and #157 (custody log cut). Name R5: a failed push after a good write is a hand step.

*Changed at pre-flight (2026-11-30): the PR is merged by Claude and Joe is told, `(#162)`, the reminder and open issues in the last message, (A47, C15, F6S3-token, F6S3-busy).*

## Self-review

- **Spec coverage:** AC1 Tasks 3 and 6. AC2 Task 3. AC3 Tasks 4 and 6. AC4 Tasks 3 and 6. AC5 Task 3. AC6 Tasks 5 and 6. AC7 Task 6. AC8 Tasks 6 and 8.
- **Names** match the spec: `write-media`, `vet-git01-media`, `media-write`, `transfers`, `media-bot`, `MEDIA_BOT_TOKEN`, `/media/transfer`, `MEDIA-ID`, `<bundle>.partial`.
- **Pre-flight rows:** every row in A to D and F is handled above. The report `plan-amend-report.md` lists each one.
- **Small story, small plan:** one module, one playbook pair, no template edit.
