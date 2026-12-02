# P1-F6-S2 Full Bundle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `build-bundle` job turns one merged lock file into `target-a-<yyyy.mm>-<n>/` on vet-git01. The bundle holds repos, images, raw files, the OpenShift archive, the lock, the vetting records and `BUNDLE-MANIFEST`. It proves that dnf reads each repo and that every package's dependencies close within the bundle.

**Architecture:**
- The job runs in the `release` project (from P1-F1-S8), on its own locked runner `vet-git01-bundle` (tag `bundle`), with `/var/lib/sc-bundles` mounted. It is started by a manual trigger job on `manifests` `main`.
- Pure modules (`naming`, `updateinfo`, `oci`, `layers`, `bundle_manifest`) are unit-tested on fixtures. `fetch`, `repos` and `proofs` wrap tools behind a `run` function that tests fake. `build_bundle.py` wires them in order.
- Where the job reads its settings: endpoints, user, CA and project paths come from `bot.json` on `release` main, as for the S8 bot. Bundle settings live in its `bundle` block. Only secrets come from the environment.

**Tech Stack:** Python 3.12 in `release-tools` (AlmaLinux 10.3, plus `createrepo_c`, `dnf-plugins-core`, `zstd`, `python3-jsonschema` from dnf), `skopeo`, `unittest`, GitLab CE 19.6.1 CI, Nexus CE 3.98.3 (read only), Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f6-s2-full-bundle-design.md`. Read it first. It is the authority where this plan is silent. Where the plan and the spec differ, the plan wins: the differences are the rulings made at pre-flight (2026-11-29), and the spec carries a note on each.

## Global Constraints

- **P1-F1-S8 must be merged first.** This plan uses its `release` project, runner, image, `lockfile.py` and `check_lock.py`.
- **Image:** `release-tools`, packages from dnf only. No pip. Unit tests run in it on the PXE VM, never in Windows Python. `rpm-build` is never in the job image; fixtures are built in a throwaway container (Task 2).
- **The job never writes to Nexus,** and reads only `approved-raw` and `approved-docker` as the `bundle` user.
- **The build never deletes a bundle.** It writes `<name>.partial/` and renames at the end. On failure it leaves the `.partial` folder for a person to read, then delete.
- **Folder names:** every folder under `repos/`, `images/`, `raw/`, `ocp/` and every `proofs/` name uses the lock entry's `catalog` id. The lock has no `product_id`. `bundle-manifest.json` records `catalog` and, for images, `store.name`. `entries[].files[].bundle_path` is the authority for where a file is.
- **Settings:** the job reads endpoints, user, CA and project paths from `bot.json` (`load_config`), and `bundle.root` (`/bundles` in the job) and `bundle.min_free_mb` from its `bundle` block. Secrets only come from the environment: `NEXUS_PASSWORD`, `RELEASE_BOT_TOKEN`, and GitLab's `CI_JOB_TOKEN`.
- **Values pinned by this plan:** `DISK_MARGIN = 10 * 1024**3`; `BUNDLE_MIN_FREE_MB` (the `bundle.min_free_mb` value) = Task 1's measured peak + 300; the job's memory cap is the bundle runner's `bundle_runner_memory_mb`, 1,024 MB (Task 1 may raise it; the release runner keeps 512 MB and `volumes = []`); job timeout 90 m; busy windows `:45–:59` and `01:40–02:20` UTC.
- **Busy-window rule:** the build refuses to start inside a window, and within 30 minutes before one. A start from `:15` to `:59` UTC is refused, and so are `01:10` to `01:14` and `02:00` to `02:14`. The only allowed starts are `:00` to `:14`, except those two spans. A 15 to 30 minute build then ends before the next window.
- **Codes:** `BUSY_WINDOW`, `NO_MEMORY`, `NO_DISK`, `NOT_MERGED`, `LOCK_STORE_MISMATCH`, `RECORD_MISMATCH`, `CLOSURE_FAILED`, `REPO_UNREADABLE`, `OCP_BUILDER_FAILED`. They live in `bin/build_errors.py` as `BuildError(code, msg)`. There is no `MODULES_UNSUPPORTED`: modules are copied unchanged.
- **Live work is gated** (Task 11). Joe gives the go-ahead. No change between 01:40 and 02:20 UTC, nor :47 to :58 or :17 to :30.
- **GitLab changes go by seed MR.** Claude may merge GitLab MRs with `-e gitlab_seed_merge=true`.
- **Commits:** Conventional Commits ending `(#154)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`. Where a task edits an S8 test on purpose, the commit message gives a one-line reason.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **Layers are read in Python** (`tarfile`, with `zstd -dc` for zstd layers). The job runs in a container with no podman, so #46's `podman cp` can't be used.
2. **`release-bot`** is a project access token on `release` (Developer, `write_repository`), made with `tasks/gitlab_bot_token.yml`, with a protected `builds` branch it may push. It is the same pattern as the vetting bot on `bundles`. Its Ansible variables are `release_record_bot` and `release_record_bot_token_file`, because `release_bot` already means `manifest-bot`.
3. **`BUNDLE.html` is plain HTML with inline CSS,** with no scripts, so it opens offline on any target. It is written straight from the JSON with `html.escape`, with no Markdown step.
4. **Package names for the closure proof come from `Packages/`,** read with `rpm -qp --qf '%{NAME}\n'`. The lock isn't trusted for that.
5. **A separate runner, `vet-git01-bundle`** (tag `bundle`), has its own memory cap and the one read-write mount. The `release` runner keeps `volumes = []` and 512 MB. This keeps the spec's "mounted into `build-bundle` only" promise. It is one more runner to run. Joe may redirect this before Task 10.
6. **The 30-minute busy-window rule** (above). It means fewer start times. Joe may redirect.
7. **A baseline image is one whose config has label `containers.bootc` = `1`.** A bundle with RPMs and no baseline fails `CLOSURE_FAILED`. Task 11 confirms the label on the real images.
8. **AC4 wording.** dnf4's `updateinfo list` may show nothing in a bare container, because it filters by installed packages. If so, each kept advisory is proved with `dnf repoquery --repo=b --advisories=<id>`, and AC4's wording changes. Tell Joe.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A bundle holds a file that isn't in the lock,** or misses one. Task 9, `test_tree_equals_lock` and `test_absent_catalog_entry_not_in_bundle`.
2. **A byte mismatch still publishes.** Task 4, `test_wrong_bytes_fail_and_leave_partial`.
3. **The closure proof passes with an `http` URL.** Task 8, `test_non_file_url_fails_closure`.
4. **A whiteout in a later layer is ignored,** so a removed rpmdb file comes back. Task 7, `test_whiteout_removes_file`.
5. **`updateinfo` keeps an advisory with no package present.** Task 5, `test_advisory_with_no_package_is_dropped`.
6. **`BUNDLE-MANIFEST` lists itself or misses a file.** Task 6, `test_manifest_covers_every_file_but_itself`.
7. **The closure proof passes with nothing checked** (no baseline image). Task 9, `test_no_baseline_with_rpms_fails_closure`.

---

## File Structure

- Create in `lab/seed/release/`:
  - `bin/build_errors.py` (`BuildError`, made in Task 4), `bin/oci.py` (the one OCI archive reader, made in Task 4 and reused by Task 7).
  - `bin/naming.py`, `bin/fetch.py`, `bin/updateinfo.py`, `bin/repos.py`, `bin/layers.py`, `bin/proofs.py`, `bin/bundle_manifest.py`, `bin/build_bundle.py`.
  - `schema/bundle-manifest.schema.json`, `templates/bundle.md.tmpl` (the Markdown only; the HTML is written in code).
  - `tests/test_<module>.py` for each, and `tests/fixtures/bundle/`: three tiny unsigned RPMs, a fixture `almalinux-release` RPM, a `modules.yaml`, a catalog entry `catalog-grype.yaml`, and a vendor-shaped `updateinfo.xml` (all made or cut in Task 2 and Task 5). The OCI archive for Task 7 is made in the test's `setUp`, not committed.
- Create in `lab/playbooks/`: `bundle_job.yml` (the `vet-git01-bundle` runner, its folder and mount).
- Modify:
  - `lab/images/release-tools/Containerfile`, `lab/inventory/group_vars/all.yml`.
  - `lab/seed/release/bin/nexus.py` (a hashing sink), `bin/registry.py` (`copy_archive`), `bin/gitops.py` (`show_bytes`), `bin/propose_locks.py` (`CONFIG_KEYS`, the `bundle` block).
  - `lab/seed/release/.gitlab-ci.yml`, `lab/seed/release/README.md`, `lab/seed/manifests/.gitlab-ci.yml`.
  - `lab/playbooks/release_job.yml`, `lab/playbooks/templates/gitlab-runner-config.toml.j2`.
  - `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/host_vars/vet-git01.yml`.
  - Tests changed on purpose: `lab/seed/release/tests/test_ci.py` (Tasks 2 and 10), `tests/test_propose_locks.py` (Task 10), `tests/test_gitops.py` (Task 9).
  - The test runner copy `.superpowers/sdd/2026-11-27-p1-f6-s2-full-bundle/run-tests.sh` (git-excluded).
- Docs in Task 12: `docs/as-built/08-bundle-build.md`, `docs/as-built/README.md`.

---

### Task 1: The gate. Merge main, check Interfaces, measure

- [ ] **Step 1: Merge.** `git fetch && git merge origin/main`. Expected: clean.
- [ ] **Step 2: Dependencies merged.** P1-F1-S8 (G5), P1-F5-S1 and S2 (G4). Record whether P1-F6-S4 (G6) has merged. Joe chose to build S4 first, so if it hasn't merged, Tasks 2 to 10 may go on, but Task 11 waits.
- [ ] **Step 3: S8's Interfaces.** Each RPM lock entry's `gpg_key` (`sha256`, `store.repo`, `store.path`), `lockfile.load`, `check_lock.check(..., mode="build")`, `nexus.Nexus.download`, `registry.Registry`, the runner name `vet-git01-release` and `release_job.yml`'s variables. If S8 changed any of them, stop and report.
- [ ] **Step 4: S4's builder.** If merged, confirm `ocp_archive.build(lock_entry, catalog_entry, approved, work, tools) -> dict` (G6's spec). If its signature differs, adapt the call in Task 9 only, and say so.
- [ ] **Step 5: Packages.** In a throwaway `vet-tools` container on the PXE VM: `dnf info createrepo_c dnf-plugins-core zstd python3-jsonschema`. Expected: all four in the AlmaLinux 10.3 repos. If `python3-jsonschema` isn't, use the spec's fallback.
- [ ] **Step 6: Image media types.** For each image in target A's merged lock, `skopeo inspect --raw` its approved ref. Record the `mediaType`. Any Docker v2 manifest uses the `.dir.tar` form (spec, Risks).
- [ ] **Step 7: Measure.** On vet-git01: `df -h /var/lib` and `free -m` at rest and at :53. Sum the lock's sizes. Go only if free disk is at least the sum plus 10 GB. Report the numbers. The peak at :53 comes from the sampler log `/tmp/sc-gate-f6s2.log` on vet-git01. It must be in the ledger before Task 10, which sets `bundle.min_free_mb` and the bundle runner's cap from it.
- [ ] **Step 8: Report** "gate passed", or stop.

### Task 2: The image and the test runner

**Files:**
- Modify: `lab/images/release-tools/Containerfile`, `lab/inventory/group_vars/all.yml`, `lab/seed/release/tests/test_ci.py`.
- Modify: the S8 runner, copied to `.superpowers/sdd/2026-11-27-p1-f6-s2-full-bundle/run-tests.sh` (git-excluded).
- Create: `lab/seed/release/tests/fixtures/bundle/make_fixtures.sh`, and its output in `lab/seed/release/tests/fixtures/bundle/`.

- [ ] **Step 1: Image.** Add `createrepo_c dnf-plugins-core zstd python3-jsonschema` to the `dnf install` line. Do **not** add `rpm-build`. Update the header: replace "There is no jsonschema" with "`python3-jsonschema` is here for `bundle_manifest.py` only. `resolve.py` and `check_lock.py` never import it. test_ci.py keeps it so." End the build commands with `createrepo_c --version && modifyrepo_c --version && dnf download --help >/dev/null && python3 -c "import jsonschema"`.
- [ ] **Step 2: Amend S8's test on purpose.** In `test_ci.py`, change `test_release_image_has_no_jsonschema` (keep its name, so history reads):
  - The Containerfile commands may install `python3-jsonschema`.
  - A `bin/*.py` file may import `jsonschema` only if it is `bundle_manifest.py`. `resolve.py` and `check_lock.py` must not.
  - `rpm-build` must not appear in the commands.
  - Update its comment. The commit message gives a one-line reason: "the bundle manifest is schema-checked, so the image gains jsonschema".
- [ ] **Step 3: Build on the PXE VM.** `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=release_tools`. Pin the digest `# inputs-<hash> (P1-F6-S2: createrepo_c)`. Set `REL` in the runner.
- [ ] **Step 4: Fixtures.** `make_fixtures.sh` builds the RPMs in a throwaway container from the same base image as `release-tools` (`dnf -y install rpm-build` there; nothing is added to the job image). Run it once and commit the output. It writes:
  - `pkg-a-1.0-1.noarch.rpm` (requires `pkg-b`), `pkg-b-1.0-1.noarch.rpm`, `pkg-c-1.0-1.noarch.rpm` (requires `missing-dep`).
  - `almalinux-release-10.3-1.noarch.rpm` (name `almalinux-release`, version `10.3`; closure tests put it in a root with `rpm --root R -i --justdb --nodeps`, so `baseline_releasever` works).
  - `modules.yaml` (a tiny modulemd document for the modules test).
  - `catalog-grype.yaml` (a catalog entry for `grype`, same shape as the entries in `tests/fixtures/catalog/`). It sits beside the other fixtures, not in `tests/fixtures/catalog/`, so existing counts don't change. Task 9's test adds it to a temp copy of the catalog.
  - Each RPM is under 10 KB.
- [ ] **Step 5: Run** `bash <runner> all`. Expected: PASS, including the amended test.
- [ ] **Step 6: Commit** `feat(release): add createrepo_c and test fixtures to release-tools (#154)`.

### Task 3: `naming.py`

**Files:** Create `lab/seed/release/bin/naming.py`, `lab/seed/release/tests/test_naming.py`.

**Interfaces:**
- `bundle_name(target: str, now: datetime, records: list[str], folders: list[str]) -> str`.
  - `records` are build record file names on the `builds` branch (`<name>.json`). `folders` are the names on disk under the bundles root, `<name>` and `<name>.partial` both.
  - `n` is 1 more than the highest `n` among names that match `<target>-<yyyy.mm>-<n>` exactly, for the same UTC year and month, in either list.
  - A name must parse in full. `target-ab-2026.12-7` never counts for `target-a`. Use `re.escape(target)` and a full match, with an optional `.json` or `.partial` ending.
- `in_busy_window(now: datetime) -> bool`. True when `now` (UTC) is inside a window (`:45–:59` every hour, `01:40–02:20`), or a window starts 30 minutes or less after `now`.

- [ ] **Step 1: Failing tests.**
  - `test_first_of_month_is_1`; `test_counts_past_records`; `test_gap_never_reused` (records `-1` and `-3` give `-4`); `test_month_rolls_over`; `test_utc_not_local`.
  - `test_folder_on_disk_counts` (no record, folder `-2` gives `-3`); `test_partial_folder_counts` (`-2.partial` gives `-3`); `test_other_target_prefix_ignored` (`target-ab-2026.12-7` does not count for `target-a`).
  - `test_busy_windows` (UTC): `00:14` false, `00:15` true, `00:44` true, `00:45` true, `00:59` true, `01:00` false, `01:09` false, `01:10` true, `01:40` true, `02:20` true, `02:21` true (the `:45` window is 24 minutes away), `03:00` false, `03:14` false, `03:15` true.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): name bundles and keep out of busy windows (#154)`.

### Task 4: `build_errors.py`, `oci.py` and `fetch.py`

**Files:**
- Create `lab/seed/release/bin/build_errors.py`, `lab/seed/release/bin/oci.py`, `lab/seed/release/bin/fetch.py`.
- Create `lab/seed/release/tests/test_build_errors.py`, `tests/test_oci.py`, `tests/test_fetch.py`.
- Modify `lab/seed/release/bin/nexus.py` (a hashing sink), `lab/seed/release/bin/registry.py` (`copy_archive`).

**Interfaces:**
- `build_errors.BuildError(code: str, msg: str)`: an `Exception` with `.code` and `.msg`. `CODES` is the tuple `BUSY_WINDOW, NO_MEMORY, NO_DISK, NOT_MERGED, LOCK_STORE_MISMATCH, RECORD_MISMATCH, CLOSURE_FAILED, REPO_UNREADABLE, OCP_BUILDER_FAILED`. An unknown code raises `ValueError`. Tasks 4 to 9 import it from here.
- `oci.py` (the one reader of an OCI image archive; Task 7 reuses it). Each function takes the archive path and raises `ValueError` on a bad archive.
  - `read_index(archive) -> dict`, `read_manifest(archive) -> dict` (the one manifest in `index.json`; more than one is refused), `manifest_digest(archive) -> str` (`sha256:<hex>` of that manifest blob), `read_config(archive) -> dict`, `open_blob(archive, digest)` (a context manager giving a binary file object).
- `Nexus.download(repo, path, dest, hasher=None)` in the copied `nexus.py`: the sink also calls `hasher.update(block)` for each block it writes. Note it in the file header.
- `fetch_file(nexus, item: dict, dest: str) -> None`. It streams to `dest` with a `hashlib.sha256` passed as `hasher`. A wrong sha256 or size raises `BuildError("LOCK_STORE_MISMATCH", …)` and removes `dest`.
- `image_form(raw_manifest: bytes) -> str`: `"oci"` or `"docker-v2"`. OCI means `mediaType` is the OCI manifest type, or is absent with an OCI config media type (bootc manifests omit the top-level one). Docker means `application/vnd.docker.distribution.manifest.v2+json`. Anything else raises `BuildError("LOCK_STORE_MISMATCH", …)`.
- `fetch_image(registry, item: dict, partial_root: str, catalog: str, form: str, policy: str, tmpdir: str) -> str`. The repo is `item["store"]["name"]`. It copies by digest with `--preserve-digests` to `<partial_root>/images/<catalog>/<digest16>.oci-archive.tar` (`oci-archive:`), or for `docker-v2` to a `dir:` copy then tars it as `<digest16>.dir.tar`. `digest16` is the first 16 hex characters. It re-reads the archive's manifest digest with `oci.manifest_digest` and fails `LOCK_STORE_MISMATCH` if it differs from `item["digest"]`. It returns the path relative to the bundle (`images/<catalog>/…`). `tmpdir` is where skopeo stages blobs; the caller points it inside the `.partial` folder.
- `Registry.copy_archive(repo, digest, dest, form, policy, tmpdir)` in the copied `registry.py`: `--policy` as in `copy_dir`, the digest checked with `DIGEST_RE` as `copy_oci` does (a bad digest is a `ValueError`), and `--tmpdir` passed to skopeo (`Registry` drops the `TMPDIR` variable). Update the header, which says only `inspect_raw` is used.
- `fetch_record(nexus, item: dict, dest: str, index_sha256: str) -> None`.
  - `item` is a lock row that has a `record`. It reads `approved-raw` at `item["record"]` path, and hashes the stored bytes. They must equal `index_sha256` (the approved index's `record.sha256` for that item).
  - `subject.sha256` of the record must equal `item["sha256"]`.
  - It then applies F5-S1's rule, copied from `promotable(record, "approve")` and `decision_of` in `lab/seed/vetting/bin/promote.py` with a source header: the decision must be `auto` or `approval`. `verdict` is `passed`, or `not-checkable` only with `decision.result == "approval"`.
  - Any failure raises `BuildError("RECORD_MISMATCH", …)`.
- `fetch_key(nexus, entry: dict, dest_root: str) -> str`. It fetches `entry["gpg_key"]["store"]["path"]` from `gpg_key.store.repo` (`approved-raw`; any other repo fails), checks its sha256 against `gpg_key.sha256`, and writes `raw/gpg-keys/<catalog>.asc`, where `<catalog>` is `entry["catalog"]`. It returns the relative path.

- [ ] **Step 1: Failing tests** (fake Nexus and `run`; archives made in `setUp` with `tarfile`).
  - `test_build_errors.py`: `test_codes_are_the_nine`; `test_unknown_code_refused`.
  - `test_oci.py`: `test_manifest_digest_is_blob_sha256`; `test_read_config_gives_labels`; `test_more_than_one_manifest_refused`; `test_missing_index_refused`.
  - `test_fetch.py`: `test_right_bytes_pass`; `test_wrong_bytes_fail_and_leave_partial` (make a `<name>.partial` folder; after the failure `dest` is gone **and** the `.partial` folder is still there); `test_size_differs_fails`; `test_hasher_sees_every_block` (the sink in `nexus.py`); `test_image_digest_differs_fails`; `test_media_type_oci_without_top_level`; `test_docker_v2_uses_dir_tar` (stays: F7-S2 accepts both); `test_unknown_media_type_fails`; `test_image_copy_gets_policy_and_tmpdir`; `test_bad_digest_refused`.
  - Records: `test_record_for_other_file_fails`; `test_record_not_passed_fails`; `test_not_checkable_with_approval_decision_passes`; `test_not_checkable_without_approval_decision_fails`; `test_blocked_decision_fails`; `test_stored_record_bytes_differ_from_index_fails`.
  - Keys: `test_gpg_key_written_and_checked` (file is `raw/gpg-keys/<catalog>.asc`); `test_gpg_key_other_repo_fails`.
  - `test_password_never_in_messages`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Check the key names of the approved index's `record` pointer in `approved_index.py` before writing `fetch_record`.
- [ ] **Step 4: Run.** Expected: PASS, and the full release suite still passes (`bash <runner> release`). If a test compares the copied `nexus.py` or `registry.py` with their sources, update it with a one-line reason.
- [ ] **Step 5: Commit** `feat(release): fetch lock items and check their bytes (#154)`.

### Task 5: `updateinfo.py`

**Files:** Create `lab/seed/release/bin/updateinfo.py`, `lab/seed/release/tests/test_updateinfo.py`, `tests/fixtures/bundle/updateinfo.xml` (three advisories cut from the AlmaLinux 10 AppStream file, among them ALSA-2026:100744).

**Interfaces:**
- `read(path: str, run) -> bytes` (handles `.gz`, `.xz`, plain, and `.zst`). `run` is `subprocess.run`-shaped (`run(argv, capture_output=True, check=False)` gives `returncode`, `stdout` bytes, `stderr`). Python 3.12 has no zstd module, so `.zst` goes through `run(["zstd", "-dc", path])`. A non-zero exit raises `ValueError`.
- `filter_updateinfo(xml: bytes, present: set[str], types: list[str] | None) -> tuple[bytes, list[str]]`. It returns the new XML and the kept advisory IDs. `present` holds file names. `types` `None` keeps all types.

- [ ] **Step 1: Failing tests.** `test_read_formats` (the same XML as plain, `.gz`, `.xz` and `.zst`, each reads back equal; `.zst` is made with the real `zstd` and read through a real `run`); `test_keeps_alsa_100744_with_present_package_only`; `test_advisory_with_no_package_is_dropped`; `test_type_filter` (an `enhancement` is dropped for `[security, bugfix]`); `test_none_types_keeps_all`; `test_references_and_severity_unchanged`; `test_external_entities_refused` (an XML with a DOCTYPE entity raises).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** with `xml.etree.ElementTree`. Refuse any DOCTYPE before parsing.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): filter updateinfo to the packages present (#154)`.

### Task 6: `bundle_manifest.py` and the schema

**Files:** Create `lab/seed/release/bin/bundle_manifest.py`, `lab/seed/release/schema/bundle-manifest.schema.json`, `lab/seed/release/templates/bundle.md.tmpl`, `lab/seed/release/tests/test_bundle_manifest.py`.

**Interfaces:**
- `build(bundle: dict, lock: dict, files: list[dict], proofs: list[dict], tools: dict) -> dict`.
  - `files` rows: `{catalog, bundle_path, sha256, size, record, store_name (images only)}`. `record` is the path under `vetting/`.
  - `entries[]` has one item per lock entry: `catalog` (not a product ID; the lock has none), `mode`, `version`, `state`, and `files[]`. `version` is the entry's `pinned` value, or `null` for a channel entry. Each file has `bundle_path`, `sha256`, `size`, `record`, and `store_name` for images.
- `validate(doc: dict) -> None` (raises on a schema error). This is the only module that imports `jsonschema` (Task 2 allows it here and nowhere else).
- `render_md(doc) -> str` (from `templates/bundle.md.tmpl` with `string.Template`); `render_html(doc) -> str`. The HTML is built in code straight from the JSON with `html.escape`: escaped, inline CSS, no scripts, no Markdown step.
- `write_sums(root: str) -> str`: writes `BUNDLE-MANIFEST` over every file but itself, sorted, `"<hex>  <path>\n"`, and returns its text.

- [ ] **Step 1: Failing tests.** `test_doc_validates`; `test_missing_field_fails_schema`; `test_entries_use_catalog_and_version` (`version` is the pinned value, or `None` for a channel; no `product_id` key anywhere); `test_image_files_carry_store_name`; `test_manifest_covers_every_file_but_itself`; `test_sha256sum_reads_it` (runs real `sha256sum -c` in the image); `test_html_escapes_names`; `test_html_has_no_script`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The header names wd2l's `packaging/release/manifest.py` and schema at `3afda90` as a pattern note only. That commit is not in this repo, so nothing is copied.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): the bundle manifest, its schema and views (#154)`.

### Task 7: `layers.py`: the rpmdb out of an image archive

**Files:** Create `lab/seed/release/bin/layers.py`, `lab/seed/release/tests/test_layers.py`. Needs `bin/oci.py` from Task 4.

**Interfaces:**
- `extract_prefix(archive: str, prefix: str, root: str, run) -> int`. It reads the manifest and layers through `oci.read_manifest` and `oci.open_blob` (no second reader). It goes through each layer in order and extracts members under `prefix` only. It applies `.wh.` and `.wh..wh..opq` whiteouts, and refuses absolute paths, `..` and links leaving `root`. It returns the file count. A zstd layer is decompressed to a temp file with `run(["zstd", "-dc", "-o", out, in])` and read from there, so a large layer never sits in memory. `run` is `subprocess.run`-shaped.
- `baseline_package_count(root, run) -> int` and `baseline_releasever(root, run) -> str`: copied from `catalog/sizing/measure.py` (#46), with a source header. `baseline_package_count` runs `rpm --root <root> -qa` and an empty or unreadable database raises `ValueError`. `baseline_releasever` runs `rpm --root <root> -q --qf %{VERSION} almalinux-release`. Task 8 and Task 9 call these; there is no second copy.

- [ ] **Step 1: Failing tests.** The two-layer OCI archive is made in `setUp` with `tarfile` (not committed). `test_extracts_only_prefix`; `test_whiteout_removes_file`; `test_opaque_whiteout_clears_dir`; `test_path_escape_refused`; `test_zstd_layer_read` (uses real `zstd`); `test_empty_rpmdb_is_an_error` (calls the copied `baseline_package_count` on a root with an empty database); `test_releasever_read_from_root` (a root with the fixture `almalinux-release` RPM, installed with `rpm --root R -i --justdb --nodeps`, gives `10.3`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): read the rpm database out of an image archive (#154)`.

### Task 8: `repos.py` and `proofs.py`

**Files:** Create `lab/seed/release/bin/repos.py`, `lab/seed/release/bin/proofs.py`, and their tests. Uses `BuildError` (Task 4), `updateinfo.read` (Task 5) and `layers.baseline_releasever` (Task 7).

**Interfaces:**
- `repos.build_repo(dir: str, metadata: list[dict], types: list[str] | None, run) -> dict`. It runs `createrepo_c`, then `modifyrepo_c` for the filtered `updateinfo` and an unchanged `modules`. It returns the kept advisory IDs and the package count. Modules are always copied unchanged; there is no "unsupported modules" error.
- `proofs.dnf_read(repo_dir: str, expect_count: int, advisories: list[str], run, cachedir: str) -> dict`; raises `BuildError("REPO_UNREADABLE", …)`. dnf runs with `--setopt=reposdir=/dev/null --setopt=cachedir=<cachedir>` and `--repofrompath=b,file://<repo_dir> --repo=b`. The header notes that `reposdir=/dev/null` differs from #46 on purpose.
  - AC4 check, **found out first (Step 3)**: `dnf updateinfo list --repo=b` may print nothing in a bare container, because dnf4 filters by installed packages. If so, each kept advisory is proved with `dnf repoquery --repo=b --advisories=<id>` (at least one row). Tell Joe the AC4 wording.
- `proofs.closure(root: str, releasever: str, repo_dirs: list[str], bundle_root: str, run, cachedir: str) -> dict`. `releasever` is passed in (the caller gets it from `layers.baseline_releasever`). Package names come from `Packages/` with `rpm -qp --qf '%{NAME}\n'`. dnf runs `download --resolve --url` with `--installroot <root> --releasever <releasever> --setopt=reposdir=/dev/null --setopt=cachedir=<cachedir>` and one `--repofrompath` per repo. It raises `BuildError("CLOSURE_FAILED", …)` on a non-zero exit, or any URL that isn't `file://` under `bundle_root`. It returns the URLs and dnf's text for `proofs/`.

- [ ] **Step 1: Failing tests.** Fixtures from Task 2. Tests pass `--setopt=cachedir=<tmp>` so they share no cache. They run with `--network none`; dnf reads `file://` repos fine.
  - `test_build_repo_real` (real `createrepo_c` on the fixture RPMs; `repodata/repomd.xml` lists `updateinfo`).
  - `test_modules_added_unchanged` (uses `modules.yaml`).
  - `test_dnf_read_real` (real dnf, `--repofrompath`).
  - `test_dnf_read_count_mismatch_fails`.
  - `test_dnf_read_advisory_via_repoquery` (the `repoquery --advisories` fallback finds each kept advisory).
  - `test_closure_real_passes` (`pkg-a` and `pkg-b`, in a root that holds the fixture `almalinux-release`, put in with `rpm --root R -i --justdb --nodeps`; `releasever` from `layers.baseline_releasever`).
  - `test_closure_real_missing_dep_fails` (`pkg-c`).
  - `test_non_file_url_fails_closure` (fake `run` prints an `https://` URL).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Run `test_dnf_read_real` first and record what `dnf updateinfo list --repo=b` prints for the fixture. Pick the AC4 method from that. Put what you found in the commit body.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): build the repos and prove dnf reads them and they close (#154)`.

### Task 9: `build_bundle.py`

**Files:** Create `lab/seed/release/bin/build_bundle.py`, `lab/seed/release/tests/test_build_bundle.py`. Modify `lab/seed/release/bin/gitops.py` (add `Git.show_bytes`) and `lab/seed/release/tests/test_gitops.py`.

**Interfaces:**
- `run(cfg: dict, env: dict, deps, clock) -> int`. `cfg` is the `load_config` result for `bot.json` (Task 10 adds its `bundle` block). `main()` loads it with `propose_locks.load_config` and is glue only. The settings used:
  - `cfg["nexus_url"]`, `cfg["nexus_user"]`, `cfg["registry_host"]`, `cfg["ca_file"]`, `cfg["gitlab_url"]`.
  - `cfg["projects"]["manifests"|"catalog"|"promotions"|"bundles"]`.
  - `cfg["bundle"]["root"]` (`/bundles` in the job) and `cfg["bundle"]["min_free_mb"]` (`BUNDLE_MIN_FREE_MB`).
- `env` holds `BUNDLE_TARGET` and `LOCK_COMMIT` (pipeline variables), the secrets `NEXUS_PASSWORD` and `RELEASE_BOT_TOKEN`, and GitLab's `CI_JOB_TOKEN`, `CI_SERVER_URL`, `CI_PROJECT_PATH`, `CI_PIPELINE_URL`. Nothing else is read from the environment. The endpoints and project paths are not variables.
- Input checks come first and touch nothing: `BUNDLE_TARGET` must fully match `[a-z][a-z0-9]*(-[a-z0-9]+)*`, `LOCK_COMMIT` must fully match 40 lower-case hex, and `CI_SERVER_URL` must equal `cfg["gitlab_url"]`. Otherwise `run` prints a plain message and returns 2 (bad input, not a build failure). A bad target can never reach a path under `/bundles`.
- `deps` bundles `git` (a `gitops.Git`), `nexus`, `registry`, `run`, `ocp_builder`, `free_mb`, `free_disk`, so tests fake each one.
- `Git.show_bytes(repo, rev, path) -> bytes` in `gitops.py`: `git cat-file blob <rev>:<path>`, no decoding, no redaction. `Git.show` decodes and redacts, so it can't give the lock and manifest bytes. Check what user name the askpass script sends; the job token needs `gitlab-ci-token`, so add a `user` argument to `Git` if the script fixes one.
- The order follows the spec's nine steps (the lock step is split in two, and the build record comes last):
  1. **Guards.** `naming.in_busy_window(clock())` (`BUSY_WINDOW`: inside a window, or within 30 minutes before one), then `free_mb() >= cfg["bundle"]["min_free_mb"]` (`NO_MEMORY`), then free disk >= the lock's total size + `DISK_MARGIN` (`NO_DISK`). Nothing is cloned or fetched before these pass.
  2. **Clones, with the job token.** `manifests` (the branch `main`, whole history, so `is_ancestor` works), `catalog` main, `promotions` main, `bundles` branch `vetting` (whole history, for `Records`). Paths come from `cfg["projects"]`. `LOCK_COMMIT` must be an ancestor of `manifests` main (`NOT_MERGED`).
  3. **The lock.** Read `<target>.yaml` and `lockfiles/<target>.resolved.yaml` at `LOCK_COMMIT` with `show_bytes`. Load the catalog with `resolve.load_catalog(<catalog>/catalog/entries)`, and the index with `approved_index.load(<promotions>, commit, Records(<bundles>))`, as `check_lock.main` does. Call `check_lock.check(manifest_bytes, lock_text, catalog, index, None, "build")`. `main_lock` is `None`. Any finding fails the build before any fetch.
  4. **Name and folder.** `naming.bundle_name(target, now, records, folders)`, where `records` come from the `builds` branch of the release project (an absent branch means none) and `folders` is `os.listdir(root)`. Make `<root>/<name>.partial/`. All work goes there. A `.tmp/` folder inside it holds skopeo's staging (`tmpdir`) and the closure roots. It is removed before `BUNDLE-MANIFEST` is written.
  5. **Fetch.** Files, images, metadata rows and keys through Task 4. Folders are named by `catalog`: `repos/<catalog>/Packages/`, `images/<catalog>/`, `raw/<catalog>/`, `raw/gpg-keys/<catalog>.asc`.
  6. **Records.** For **every** lock row that has a `record` (files, images, metadata rows and `ocp.archives` rows) copy its record to `vetting/<sha256>.json` with `fetch_record`. `index_sha256` comes from `index.by_sha256(row["sha256"]).record`. One file per sha256.
  7. **Repos.** `repos.build_repo` per RPM entry, into `repos/<catalog>/`.
  8. **OpenShift.** `ocp_builder(lock_entry, catalog_entry, approved, work, tools)` per `ocp` entry, into `ocp/<catalog>/`. `catalog_entry` comes from the catalog loaded above. `ocp_builder` is `ocp_archive.build` when importable. Otherwise an `ocp` entry fails `OCP_BUILDER_FAILED` with "P1-F6-S4 not installed". Task 11 waits for S4, so the real builder is present there.
  9. **Proofs.** `proofs.dnf_read` per repo, to `proofs/dnf-read-<catalog>.txt`. Then closure, below. A failed proof fails the build.
  10. **Manifests and publish.** `bundle_manifest.build`, `validate`, the renders, `write_sums`, then `sha256sum -c`. Copy the lock bytes to `resolved.yaml` as read. Rename `.partial` to `<name>`. Push `builds/<name>.json` (`bundle`, `target`, `state: sealed`, `manifest_sha256`, lock commit, total bytes, pipeline URL, created) to the `builds` branch with `RELEASE_BOT_TOKEN`.
- **The closure rule (baselines).** A baseline is a bundle image whose config (`oci.read_config`) has label `containers.bootc` = `1`. For each baseline: `layers.extract_prefix(archive, "usr/lib/sysimage/rpm/", root, run)`, `layers.baseline_package_count`, `layers.baseline_releasever`, then `proofs.closure`, written to `proofs/closure-<catalog>-<digest16>.txt`. An image without the label (for example `gitlab-runner-image`) is not a baseline. If the bundle has RPMs and no baseline, the build fails `CLOSURE_FAILED` ("no bootc baseline image in the bundle"). A bundle with no RPMs needs none.
- Skopeo's `tmpdir` points at `<partial>/.tmp` (B7): `/var/tmp` in the job container is not on `/bundles`.

- [ ] **Step 1: Failing tests** (fakes and the Task 2 fixtures). `test_gitops.py` gets `test_show_bytes_keeps_bytes_exactly` (CRLF and a non-UTF-8 byte come back unchanged).
  - `test_tree_equals_lock` (one entry of each kind). It allows only this derived set, named as a constant `DERIVED` in the test: `repos/*/repodata/`, `raw/gpg-keys/`, `vetting/`, `proofs/`, `resolved.yaml`, `bundle-manifest.json`, `BUNDLE.md`, `BUNDLE.html`, `BUNDLE-MANIFEST`, and S4's `isc.yaml` and `images.txt` under `ocp/<catalog>/`.
  - `test_folders_are_named_by_catalog_id`.
  - `test_absent_catalog_entry_not_in_bundle` (the temp catalog is `tests/fixtures/catalog/` plus `fixtures/bundle/catalog-grype.yaml`; the lock doesn't name `grype`; nothing named `grype` is in the tree).
  - `test_lock_not_on_main_fails` (`NOT_MERGED`).
  - `test_check_lock_finding_fails_before_fetch` (no Nexus call made).
  - `test_check_lock_gets_manifest_bytes_index_and_records` (the clones are `manifests` at `LOCK_COMMIT`, `catalog` main, `promotions` main and `bundles` `vetting`; `main_lock` is `None`; mode is `build`).
  - `test_busy_window_fails_before_anything` (also inside the 30 minutes before one; no clone is made).
  - `test_low_memory_and_low_disk_fail`.
  - `test_bad_target_or_commit_refused` (`../x`, `target-a/..`, a 39-hex commit, upper-case hex; returns 2, makes no folder and no clone).
  - `test_failure_leaves_partial_only`.
  - `test_name_never_reuses_a_name_on_disk` (a `-1.partial` folder with no record gives `-2`).
  - `test_bootc_label_picks_baselines`; `test_no_baseline_with_rpms_fails_closure`; `test_bundle_without_rpms_needs_no_baseline`.
  - `test_every_row_with_a_record_is_copied` (files, images, metadata and `ocp.archives` rows).
  - `test_ocp_builder_missing_fails_ocp_builder_failed`.
  - `test_skopeo_tmpdir_is_inside_partial`.
  - `test_success_renames_and_pushes_record` (the record has `state: sealed` and the sha256 of `BUNDLE-MANIFEST`).
  - `test_resolved_yaml_is_lock_bytes` (CRLF kept).
  - `test_secrets_never_in_output`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): build a full bundle from a merged lock (#154)`.

### Task 10: CI, the bundle runner, config and the trigger

**Files:**
- Modify: `lab/seed/release/.gitlab-ci.yml`, `lab/seed/manifests/.gitlab-ci.yml`, `lab/seed/release/README.md`.
- Modify: `lab/seed/release/bin/propose_locks.py` (`CONFIG_KEYS`, the `bundle` block of `load_config`).
- Modify: `lab/playbooks/release_job.yml`, `lab/playbooks/templates/gitlab-runner-config.toml.j2`.
- Create: `lab/playbooks/bundle_job.yml`.
- Modify: `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/host_vars/vet-git01.yml`.
- Modify: `lab/seed/release/tests/test_ci.py`, `lab/seed/release/tests/test_propose_locks.py`.
- Modify the test runner copy list (`run-tests.sh`): add `lab/playbooks/bundle_job.yml`, beside `release_job.yml`, `vetting_job.yml`, `promotion_job.yml`, `intake_job.yml`, `templates/` and `tasks/`.

**Interfaces:**
- **Config.**
  - `CONFIG_KEYS` gains `"bundle"`. `load_config` checks it: an object with `root` (an absolute path string) and `min_free_mb` (a whole number of at least 1), no other keys. `cfg["bundle"]` is returned. Unknown keys are still refused. `projects` already holds `manifests`.
  - The `release` seed render of `bot.json` in `host_vars/vet-git01.yml` gains `'bundle': {'root': bundle_mount_dir, 'min_free_mb': bundle_min_free_mb}`.
  - `gitlab_servers.yml` gains `bundle_mount_dir: /bundles` and `bundle_min_free_mb: <Task 1's measured peak + 300; the controller fills the number>`.
  - `test_propose_locks.py` gets `test_bundle_block_read` and `test_bundle_block_wrong_is_refused` (a relative `root`, `min_free_mb` 0, an extra key, a missing block).
- **`release` CI.** `stages: [test, propose, bundle]`.
  - `propose-locks` rule gains `&& $BUNDLE_TARGET == null`, so a build trigger never runs the bot. The workflow rule stays as it is (a build trigger arrives with source `pipeline`).
  - `build-bundle`: `stage: bundle`, `tags: [bundle]`, `image: $RELEASE_TOOLS_IMAGE`, `resource_group: build-bundle`, `timeout: 90m`. Its rule has the same main and protected guard, source `pipeline` or `web` (not `schedule`), and `$BUNDLE_TARGET != null`.
  - Script, as M4 does for `propose-locks`: the tests first, `env -u MANIFEST_BOT_TOKEN -u NEXUS_PASSWORD -u RELEASE_BOT_TOKEN python3 -m unittest discover -s tests`, then `python3 bin/build_bundle.py`, which has the secrets.
  - `propose-locks`'s test line gains `-u RELEASE_BOT_TOKEN`, because that variable is a protected project variable that the job also receives.
  - The file sets no variable the job reads (the same rule as `propose-locks`).
- **`manifests` CI.** `stages: [test, relock, propose, bundle]`. One job per target, `build-bundle:target-a`: `stage: bundle`, `trigger: {project: supply-chain/release, branch: main}`, `variables: {BUNDLE_TARGET: target-a, LOCK_COMMIT: $CI_COMMIT_SHA}`, and a rule `if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE != "pipeline"`, `when: manual`, `allow_failure: true`. Without `allow_failure: true`, a manual job set in rules blocks the pipeline (the `relock` MR !15 lesson). One block per target, added by hand; there is one target today.
- **Runner template** (`gitlab-runner-config.toml.j2`): an optional `__runner.volumes`. When defined it is used for the `volumes` line. Otherwise nothing changes (cache runners keep `["/cache"]`, the others `[]`).
- **`gitlab_servers.yml`:** `bundle_staging_dir: /var/lib/sc-bundles`; `bundle_runner_name: "{{ inventory_hostname }}-bundle"`, `bundle_runner_container: gitlab-runner-bundle`, `bundle_runner_dir: /var/lib/gitlab-runner-bundle`, `bundle_runner_tags: [bundle]`, `bundle_runner_memory_mb: 1024` (from Task 1's peak; may be higher); `release_record_bot: release-bot`, `release_record_bot_token_file: "{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-release-bot-token"`. `release_runner_memory_mb: 512` stays as it is.
- **`bundle_job.yml`** (modelled on `release_job.yml`'s runner steps): makes `{{ bundle_staging_dir }}` (mode `0750`, owned by the runner's user), registers the locked, protected-only runner with tag `bundle`, and writes its config with `volumes: ["{{ bundle_staging_dir }}:/bundles:rw,z"]` and `memory_mb: {{ bundle_runner_memory_mb }}`. The label is `z` (shared), because S3's `media-write` runner mounts the same folder read-only as `:ro,z`. A private `Z` would lock S3 out. It checks that the runner is online. This is the only runner that mounts the folder read-write.
- **`release_job.yml`:** the `release-bot` token, made with `tasks/gitlab_bot_token.yml` (`project_id` of `release`, name `{{ release_record_bot }}`, `scopes: [write_repository]`, `access_level: 30`, `file: {{ release_record_bot_token_file }}`). A protected `builds` branch (Developers push, no one merges, no force push). The project variable `RELEASE_BOT_TOKEN` (protected, masked) in `__ci_vars`.
- **`host_vars/vet-git01.yml`:** `gitlab_job_token_allowlist` gains `{project: manifests, allow: release}`, so the build job's token can clone `manifests`.

- [ ] **Step 1: Failing tests** in `test_ci.py`.
  - `test_build_bundle_only_on_main_with_target` (main, protected, sources `pipeline` and `web`, `$BUNDLE_TARGET != null`, tag `bundle`, `resource_group`, `timeout` `90m`, stage `bundle`).
  - `test_build_bundle_tests_run_without_the_secrets` (the tests step runs first under `env -u` for the three secrets, and the bot line does not).
  - `test_build_trigger_manual_on_main_only` (the rule has `$CI_PIPELINE_SOURCE != "pipeline"`, `when: manual`, `allow_failure: true`, the trigger, the two variables).
  - `test_only_bundle_runner_mounts_bundles_rw` (reads `bundle_job.yml` and the other runner playbooks in the test copy; only `bundle_job.yml` has a `/bundles` volume, and it is `:rw,z`; the release runner has none).
  - `test_runner_template_volumes_optional`; `test_bundle_runner_variables` (tags, `1024` or the measured cap, `bundle_staging_dir` is `/var/lib/sc-bundles`, the release runner still `512`).
  - `test_bundle_block_rendered_in_bot_json`.
- [ ] **Step 2: Edit S8's tests on purpose.** Each change gets a one-line reason in the commit message.
  - `test_job_env_contract`: the project variables are now `propose_locks.SECRETS` plus `RELEASE_BOT_TOKEN`. Also assert `NEXUS_URL`, `NEXUS_USER`, `REGISTRY_HOST`, `MANIFESTS_PROJECT`, `BUNDLES_PROJECT`, `BUNDLE_MIN_FREE_MB` and `BUNDLES_ROOT` are not project variables (they come from `bot.json`). Reason: "the build job's token is a second secret; its settings are in bot.json".
  - `test_release_job_playbook`: the M5 asserts apply to the `manifest-bot` token task only. The `scopes:` lists in the play are exactly `[api]` (that task) and `[write_repository]` (the `release-bot` task). `write_repository` appears only in the `release-bot` task. The line `sorted(variables) == ["MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD"]` now lists the three secrets. Reason: "the record push needs write_repository".
  - `test_the_bots_tests_run_without_the_secrets`: the dropped set is `propose_locks.SECRETS` plus `RELEASE_BOT_TOKEN`. Reason: "propose-locks also receives the new protected variable".
  - `test_propose_locks_only_on_main_with_release_tag`: the job rule is the workflow rule plus `&& $BUNDLE_TARGET == null`. Compare `workflow[1]` with the job's rule after removing that guard. Reason: "a build trigger must not run the bot".
  - `test_seed_entry_has_marker_and_title`: add `("manifests", "release")` to the allowlist pairs. Reason: "the build job clones manifests with its job token".
  - `test_every_key_the_bot_reads_is_rendered_from_the_inventory`: it must hold for the new `bundle` key. Change it only if it fails.
- [ ] **Step 3: Run.** Expected: FAIL (new tests).
- [ ] **Step 4: Write the changes.** README: how to start a build (a Maintainer of `release` clicks `build-bundle: target-a` on `manifests` main, because the downstream pipeline runs as the person who clicks, and target owners are only Reporter there; Joe can in the lab), where it lands, and the prune step: `sudo rm -rf /var/lib/sc-bundles/<name>` on vet-git01, only after S3 has recorded it. That step is written down, and asks Joe first in the lab. Also note that S3 mounts the folder `:ro,z`.
- [ ] **Step 5: Run** `bash <runner> all`. Expected: PASS. `ansible-playbook --syntax-check` for `release_job.yml` and `bundle_job.yml`.
- [ ] **Step 6: Commit** `feat(release): run build-bundle from the merged lock (#154)`, with the one-line reasons for each edited S8 test in the body.

### Task 11: LIVE, GATED. Deploy, build, prove, screenshot

Joe gives the go-ahead. Mind the windows. **Waits for P1-F6-S4 (G6)** to be merged: the lock's `ocp` entry needs its builder, and S4 also changes `release-tools` (it adds `oc-mirror`). Start a build only from `:00` to `:14` UTC, and not from `01:10` to `01:14` or `02:00` to `02:14`.

- [ ] **Step 1: Image.** After S4 has merged, merge main. Rebuild `release-tools` with both changes (`createrepo_c` and S4's `oc-mirror`), `built_images.yml -e built_image=release_tools`, and pin the new digest in `all.yml`. Run the release tests on it.
- [ ] **Step 2: Lab copy.** Fresh `~/<n>-full-bundle-lab` on the PXE VM.
- [ ] **Step 3: Deploy, in this order.**
  1. `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit vet-git01`. It sets the group variable `RELEASE_TOOLS_IMAGE` and pre-pulls the image for the podman runner.
  2. `lab/run-tools.sh ansible-playbook lab/playbooks/release_job.yml -e release_schedule_active=true`. It makes the `release-bot` token, the `builds` branch and the variables. Remind Joe once to back up `release-bot-token`.
  3. `lab/run-tools.sh ansible-playbook lab/playbooks/bundle_job.yml`. Expected: runner `vet-git01-bundle` online, tag `bundle`, with the `/bundles` mount. The runner's `allowed_images` is the new digest.
  4. Prove the SELinux label (D16): on vet-git01, `ls -Zd /var/lib/sc-bundles` and a throwaway `podman run --rm -v /var/lib/sc-bundles:/bundles:rw,z <image> sh -c 'test -w /bundles && echo writable'`. Expected: `writable`, no AVC denial in `ausearch -m avc -ts recent`. Write no probe file.
- [ ] **Step 4: Seed `release`.** `gitlab_seed.yml` MR; `unit-tests` pass; merge.
- [ ] **Step 5: Seed `manifests`.** The trigger job MR; merge.
- [ ] **Step 6: Build.** On `manifests` `main`, a Maintainer of `release` plays `build-bundle:target-a`. **Screenshot 1:** the downstream pipeline and the log tail. Record the real total size (the ledger puts the lock at about 2.5 GB without OCP; the spec says about 9 GB).
- [ ] **Step 7: Check on the host.** `cd /var/lib/sc-bundles/target-a-<yyyy.mm>-1 && sha256sum -c --quiet BUNDLE-MANIFEST && du -sh . && ls`. Record the output. Confirm no `grype`, `syft`, `oc-mirror` or ClamAV file is present. Confirm the `containers.bootc` label: `skopeo inspect` on the two bootc images shows `1`, and there is a `proofs/closure-*` file for each. `gitlab-runner-image` has no such file.
- [ ] **Step 8: Read it as a target would.** In a plain `almalinux:10.3` container with the bundle mounted read-only, run the `dnf --repofrompath` read for `almalinux-10-appstream`. Then `dnf updateinfo info ALSA-2026:100744`. If dnf4 shows nothing (it filters by installed packages), check it with `dnf repoquery --repo=b --advisories=ALSA-2026:100744`, or run `updateinfo --all` in a bootc installroot. Record the output, and tell Joe the AC4 wording that holds.
- [ ] **Step 9: The view.** Open `BUNDLE.html`. **Screenshot 2:** the summary and the closure proof.
- [ ] **Step 10: Name check.** Build again, from `:00` to `:14`. Expected: `-2`. Ask Joe, then delete `-2` by the README step.
- [ ] **Step 11: Record** numbers (size, time, peak memory, free disk after, the skopeo `.tmp` use) in the ledger `.superpowers/sdd/2026-11-27-p1-f6-s2-full-bundle/progress.md`.

### Task 12: Docs

- [ ] **Step 1:** `cross-enclave-architecture.md`: the bundle layout (folders named by the lock entry's `catalog` id) and the build. Write `docs/as-built/08-bundle-build.md` (not `06-`, which is `06-target-a-store.md`), and add it to the page list in `docs/as-built/README.md`. Run `python docs/as-built/check_pages.py`. Expected: PASS.
- [ ] **Step 2:** Add one note to the P1-F6-S4, P1-F7-S1 and P1-F7-S2 specs: "`<product_id>` in the bundle layout is the lock entry's `catalog` id. The lock has no `product_id`." Name the places: S4's `ocp/<product>/`, F7-S1's and F7-S2's `images/<product_id>/` and `raw/gpg-keys/<product_id>.asc`. Mark each note in italics as a change at pre-flight.
- [ ] **Step 3:** Implementation notes in the vault, with the measured numbers.
- [ ] **Step 4: Commit** `docs: the full bundle build (#154)`.

### Task 13: Finish

- [ ] **Step 1: Screenshots** to the vault under `P1-F6-S2`, no secrets visible.
- [ ] **Step 2: Vault sync.** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3: PR.** Title `feat(release): build a full bundle per target (P1-F6-S2)`. Body: what, the live numbers, the Plan's calls, `Closes #154`, ending with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Use `gh pr create --body-file`.
- [ ] **Step 4: Tell Joe** the Plan's calls and any Ruling. Only Joe merges the PR. Sync the vault again after the merge.

---

## Self-review

- **Spec coverage:** AC1 in Task 3; AC2 and AC3 in Task 9; AC4 in Task 4; AC5 in Task 5; AC6 and AC7 in Task 8 and Task 11 Steps 7 and 8; AC8 in Task 6 and Task 11; AC9 in Tasks 11 to 13.
- **Closure is proven twice:** in unit tests on tiny RPMs, and live on the real bundle with both bootc rpmdbs. It can't pass with nothing checked: no baseline is `CLOSURE_FAILED`.
- **Dependency risk:** Task 11 needs S4 (Joe chose S4 first). Task 1 records it.
- **S8 tests edited on purpose:** `test_release_image_has_no_jsonschema` (Task 2); `test_job_env_contract`, `test_release_job_playbook`, `test_the_bots_tests_run_without_the_secrets`, `test_propose_locks_only_on_main_with_release_tag` and `test_seed_entry_has_marker_and_title` (Task 10). Each commit gives a one-line reason.
- **No placeholders:** `#TBD` and `<n>` are filled when the issue exists. `BUNDLE_MIN_FREE_MB` comes from Task 1.
- **Size:** thirteen tasks. Most are small pure modules with fixtures.
