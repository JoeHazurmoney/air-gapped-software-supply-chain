# P1-F7-S2 Import Station Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `sudo /var/usrlocal/sbin/import-bundle` on tgta-import01 checks every file of the bundle on m2, then loads it into target A's store all or nothing. It proves the repos install, switches the alias and logs one `sc-import` record.

**Architecture:**
- A Bash wrapper on the host mounts the media read-only, runs `import_bundle.py` in a pinned `import-tools` container, logs its result line to journald and unmounts.
- `import_bundle.py` runs Verify, Load (journaled), Closure, Commit, or Rollback, with a store snapshot compared on every failure.
- `closure_check.py` runs in a pinned AlmaLinux 10.3 base container. It reads the bundle's repos in Nexus over TLS with GPG on. Its solver options follow the bundle build's `proofs.py`.

**Tech Stack:** Python 3.12 (standard library and PyYAML) in a new AlmaLinux 10.3 `import-tools` image with skopeo and coreutils; `dnf` and its `download` plugin in the closure container; Podman; Nexus CE REST API; Bash; Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f7-s2-import-station-design.md`. Read it first. It is the authority where this plan is silent. Where this plan names a real value that the spec has wrong (see the list below), build the plan's value. Task 7 fixes the spec's text.

## Pre-flight changes (2026-11-30)

The pre-flight scan is `.superpowers/sdd/2026-11-27-p1-f7-s2-import-station/preflight.md`. It checked this plan and the spec against the F6-S2 and F6-S4 code (about to merge). Every row is handled below. G1 to G9 matched and need no change.

- **H1** The mount unit is `run-media-transfer.mount`, read from `transfer_media_unit`. Tasks 1 (step 3) and 6.
- **H2** `alias.caddy` is a read-only single-file bind in caddy. `.prev` lives in `/state`; the alias is written in place; the wrapper runs `restorecon`. Tasks 1 (step 4), 5 and 6.
- **H3** Folders and tags use the lock entry's `catalog` id. There is no product id. Every task.
- **H4** A Docker v2 `.dir.tar` import path, its tests and its digest rule. File Structure, Tasks 3 and 4.
- **H5** The image build fits `lab/playbooks/tasks/built_image.yml`: flat inputs, the Containerfile in the context, no globs. File Structure and Task 2.
- **M1** The closure container gets its files, the lab CA and network to Nexus. Task 5 (step 3) and Task 6.
- **M2** Closure's solver options follow proofs.py. Task 5. See Rulings R1 and R2.
- **M3** One `check()` signature. File Structure and Task 5.
- **M4** Raw files are deleted by asset id; a docker staging tag by component id. Global Constraints, Tasks 4 and 5.
- **M5** A live rollback check against real Nexus. Tasks 6 (`rollback` tag) and 8.
- **M6** Free space comes from `df` on the host, passed in by the wrapper. Tasks 3, 4 and 6. See Ruling R5.
- **M7** A duplicate (catalog, ref) is refused; a digest-shaped ref gets a safe tag; `stable` uses natural version order. Tasks 3 and 5. See Rulings R3 and R4.
- **M8** More manifest checks. Task 3.
- **M9** A `.partial` folder is refused with `NO_BUNDLE`; `MEDIA-ID` must say `m2`. Task 3.
- **M10** The closure base is pinned by its amd64 manifest digest. Task 2.
- **M11** The media is bound with `:ro` and no relabel. Task 6.
- **L1** The real variable names. Task 6.
- **L2** The lab CA is installed on tgta-import01. Task 6.
- **L3** The commit trailer is `Claude Sonnet 5.5`. Global Constraints.
- **L4** Stage 8 of the data plane exists in `cross-enclave-architecture.md` at the repo root, not in `docs/`. Task 7.
- **L5** The test runner is written fresh from the F6-S4 runner's shape. Task 2.
- **Also** the issue number is known: `#TBD` is now `#159`. The `--source` test media and `.partial` rules follow the rulings in `progress.md`.

**Rulings made in this pass** (the controller's four rulings in `progress.md` stand: closure uses proofs.py's dnf options in the plain AlmaLinux 10.3 container; `.partial` is `NO_BUNDLE`; a duplicate (catalog, ref) is `BAD_MANIFEST`; `stable` follows natural version order):

- **R1** Closure reads the bundle's paths in Nexus (`<store_url>/repository/raw-hosted/repos/<bundle>/<catalog>/`), as spec section 5 says. It keeps `gpgcheck=1`, with the bundle's `raw/gpg-keys/<catalog>.asc` as the key. Only the solver options follow `proofs.py`: `reposdir=/dev/null`, `module_hotfixes=1` and `download --resolve --url`. Why: the spec is the authority, and closure through Nexus also proves the store serves what it holds. This replaces my first R1 (media, no network). Controller ruling F7S2-R1R2. Cost if wrong: closure needs the network and the CA, and a Nexus fault now shows up as `NOT_CLOSED`. `resolve()` downloads nothing, so the real signature check on packages happens at install on the pilot (P1-F8-S1).
- **R2** A repo with no key is refused, so closure fails closed. The key is only the bundle's `raw/gpg-keys/<catalog>.asc`; the spec's fallback to the base image's AlmaLinux key is dropped. Why: the lock data makes a keyless RPM repo impossible for a real bundle. `approved_index.py` refuses an approved RPM with no `gpg_key` ("an RPM entry needs gpg_key"), `resolve.py` copies the key into every RPM entry, and `build_bundle.py` fetches it to `raw/gpg-keys/<catalog>.asc`. So a missing key means a broken or altered bundle. Verify refuses it with `BAD_MANIFEST`. Cost if wrong: a future bundle with a keyless repo is refused until the rule is changed.
- **R3** A `ref` that is a digest becomes the tag `sha256-<first 16 hex>`. Any other `ref` must be a valid docker tag or it is `BAD_MANIFEST`. Cost if wrong: a rename of a few tags.
- **R4** If two rows share the highest `version`, `stable` follows the last of them in lock order. Cost if wrong: re-tag.
- **R5** Free space for the blob store is `df` of `nexus_data_dir` on the host, passed in as `SC_BLOBSTORE_FREE`. Why: the container can't see the blob store, and the blobstores API is unverified. Cost if wrong: the check passes on a full disk; Task 8 measures the real figure.
- **R6** If Task 2's probe shows the plain base image has no `dnf download`, the closure container is the `import-tools` image (with `dnf-plugins-core` added) run with another command. Cost if wrong: the baseline has a few extra packages, so closure could pass where a bare pilot lacks a dependency. F8-S1 proves it on the real pilot.

## Global Constraints

- **Task 1 is a gate.** P1-F7-S1, P1-F6-S3, P1-F6-S4 (G6), P1-F6-S2 (G5) and P1-F0-S5 (G1) must be merged.
- **No Python on the host.** The wrapper is Bash. All logic is in the container. The wrapper parses no JSON.
- **Unit tests run in containers on the PXE VM,** never in Windows Python (see the runner in Task 2).
- **Nothing is written to the store before Verify passes.** A unit test asserts the fake store saw no write on every refusal.
- **Rollback deletes by the ids the journal recorded,** never by digest. A raw file is deleted by asset id (`DELETE /service/rest/v1/assets/<id>`). A docker staging tag is deleted by component id.
- **Pinned values:** `--memory 700m` for both containers; `SPACE_MARGIN = 0.10`; `LABEL_MAX = 200`; name pattern `^target-a-[0-9]{4}\.[0-9]{2}-[0-9]+$`; journal tag `sc-import`; media id `m2`.
- **Codes:** `NO_BUNDLE`, `MANY_BUNDLES`, `HASH_MISMATCH`, `BAD_MANIFEST`, `EXTRA_FILE`, `NOT_A_FILE`, `LOCK_FILE_MISSING`, `IMAGE_MISSING`, `NAME_REUSED`, `STORE_DOWN`, `NO_SPACE`, `LOAD_FAILED`, `READBACK_MISMATCH`, `NOT_CLOSED`, `COMMIT_FAILED`, `ROLLBACK_INCOMPLETE`.
- **Names:** folders and docker repos use the lock entry's `catalog` id. The lock has no product id.
- **Live work is gated** (Task 8). Joe gives the go-ahead. Never between 01:40 and 02:20 UTC.
- **Ansible** runs from a fresh lab copy on the PXE VM, `~/159-import-station-lab`.
- **Commits:** Conventional Commits ending in `(#159)`, a blank line, then `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer.

*Changed at pre-flight (2026-11-30): H3 (names), M4 (delete ids), L3 (trailer), the issue number, and the closure wording in the architecture above (M2, R1).*

## Plan's calls (tell Joe at the end)

1. **The code is baked into the `import-tools` image,** so the import's version is the image digest. A code change is a new image and a new pin.
2. **The code lives in `lab/import-station/`,** like `lab/intake-logger/`. It is not a GitLab seed: target A has no GitLab. The files are flat, because the image build copies its inputs flat.
3. **`Store` is one class over Nexus's REST API and skopeo,** with a `FakeStore` in the tests that can fail on the Nth call.
4. **The AlmaLinux base for closure** is added to `bootstrap_images` as `almalinux`, pinned by its amd64 manifest digest, so the target can pull it from the PXE registry. The images' `FROM` line keeps the index digest.
5. **Closure reads the bundle's repos in Nexus with GPG on,** so it also proves the store serves what it holds. Only the solver options follow proofs.py (R1, R2).

*Changed at pre-flight (2026-11-30): call 4 was pinned to the `FROM` digest, which is the index digest (M10). Calls 2 and 5 are new (H5, R1, R2). Call 5 was revised after the controller's ruling F7S2-R1R2.*

## Review Focus

1. **A write before Verify ends.** Every refusal test asserts `FakeStore.writes == []`. Task 3.
2. **A rollback that deletes an older bundle's image.** Two bundles share a digest; rolling back the second leaves the first's tag. Task 5, `test_rollback_keeps_shared_digest`.
3. **The file changes between check and load.** Hash while streaming catches it. Task 4, `test_change_after_verify_is_caught`.
4. **Alias written, restart fails.** The wrapper restores the old alias in place, so caddy's bind never points at a replaced file. Task 6, `test_wrapper_restores_alias`.
5. **Hostile names on the media** (a newline, `../`, 10,000 characters) never become store paths or log text. Task 3, `test_hostile_names`.
6. **A Docker v2 image loads with the right digest.** The `.dir.tar` is checked by the hash of its `manifest.json` and loaded from `dir:`. Tasks 3 and 4, `test_dir_tar_*`.

*Changed at pre-flight (2026-11-30): focus 4 names the in-place restore (H2); focus 6 is new (H4).*

---

## File Structure

All code files sit directly in `lab/import-station/`, not in a `bin/` folder. The image build copies its inputs flat (H5).

- `lab/import-station/Containerfile` (new): the `import-tools` image.
- `lab/import-station/import_bundle.py` (new): `BundleError`, `find_bundle`, `verify`, `Plan`, `load`, `commit`, `rollback`, `main`.
- `lab/import-station/store.py` (new): `Store`, `snapshot`.
- `lab/import-station/archive.py` (new): `form_of`, `archive_digest`, `unpack_dir`. It reads an image archive. Its digest rules are copied from `oci.manifest_digest` and `oci.dir_manifest_digest` in `lab/seed/release/bin/oci.py`, as merged. The import job can't import that folder, so a later fix to the rule goes in both files.
- `lab/import-station/closure_check.py` (new): `check(repo_dirs, bundle_root, cachedir, run=subprocess.run) -> list[str]`, and a `main` the closure container runs.
- `lab/import-station/make_test_bundle.py` (new): the test media builder. It is baked into the image too, because the live checks run it.
- `lab/import-station/tests/` (new): `test_verify.py`, `test_load.py`, `test_rollback.py`, `test_closure.py`, `test_main.py`, `test_archive.py`, `test_make_test_bundle.py`, `test_wrapper.sh`, `fakes.py`, and `fixtures/` (see Task 5).
- `lab/inventory/group_vars/all.yml` (`bootstrap_built_images.import_tools`, `bootstrap_images.almalinux`).
- `lab/playbooks/templates/import-bundle.sh.j2` (new); `lab/playbooks/import_station.yml`, `lab/playbooks/import_station_checks.yml` (new); `lab/inventory/group_vars/target_stores.yml` (the `import_*` values).
- Docs: `lab/import-station/README.md`, `lab/README.md`, `docs/as-built/06-target-a-store.md`, `cross-enclave-architecture.md` at the repo root (data plane stage 8), and the spec's text (Task 7).

*Changed at pre-flight (2026-11-30): the Containerfile moved from `lab/images/import-tools/` and the code left `bin/` (H5). `archive.py` is new (H4). The `check()` signature is one signature now (M3). The doc paths are real (L4).*

---

### Task 1: The gate. Merge main, confirm what this builds on, re-check every interface

- [ ] **Step 1:** `git fetch && git merge origin/main`. Confirm P1-F7-S1, P1-F6-S3, P1-F6-S4, P1-F6-S2 and P1-F0-S5 are merged.
- [ ] **Step 2: G5's format.** Read the merged bundle build (`build_bundle.py`, `bundle_manifest.py`, `fetch.py`, `proofs.py`, `schema/bundle-manifest.schema.json`). Confirm:
  - the layout: `repos/<catalog>/` (with `vendor/` for RPM metadata), `images/<catalog>/`, `raw/<catalog>/`, `raw/gpg-keys/<catalog>.asc`, `ocp/<catalog>/`, `vetting/`, `proofs/`, `resolved.yaml`, `bundle-manifest.json`, `BUNDLE.html`;
  - `BUNDLE-MANIFEST` is in `sha256sum` format;
  - `bundle-manifest.json` gives each file's `bundle_path`, `sha256` and `size` in `entries[].files[]`, plus `source.lock_sha256` and `bundle.name`. It has no image digests and no product id;
  - `resolved.yaml` gives each image's `ref`, `version`, `platform` and `digest`, under the entry's `catalog`;
  - the archive names: `<digest16>.oci-archive.tar`, and `<digest16>.dir.tar` for a Docker v2 image. A `.dir.tar` is checked by the sha256 of its `manifest.json`.
- [ ] **Step 3: G1's media.** Confirm the label `SC-M2`, XFS, and that `run-media-transfer.mount` (`transfer_media_unit` in `lab/inventory/group_vars/transfer_media.yml`) on tgta-import01 is read-only and not enabled. The real path is `/run/media/transfer`; consumers use `/media/transfer`. `MEDIA-ID` is at the media root.
- [ ] **Step 4: S1's store.** Confirm `import` and its password file (`tgta-nexus-import-password`), the registry on port 5000, and the role's `delete` privilege. Read `lab/playbooks/templates/caddy-nexus.container.j2`: `alias.caddy` is a single-file `:ro,Z` bind. On tgta-import01 record `ls -Zi /etc/caddy-nexus/alias.caddy` (owner, mode, label, inode). Read `docs/as-built/06-target-a-store.md` and `lab/seed/vetting/bin/approved.py` for the asset search and delete calls.
- [ ] **Step 5: Measure, read-only.** On tgta-import01 with Nexus idle: `free -m`, `df -h /var/lib/blobstore /var/lib/containers /var/tmp`, `podman --version`. Confirm podman supports `--mount type=image`.
- [ ] **Step 6:** If anything differs, stop and report.

*Changed at pre-flight (2026-11-30): step 2 names catalog ids, the `.dir.tar` digest rule and the manifest fields the importer will read (H3, H4, M8). Step 3 uses the real unit name (H1). Step 4 records the alias file's inode and label, and names the real password file (H2, L1). Step 5 adds the scratch disk and the podman check (H4, M1).*

### Task 2: The image and the test runner

**Files:**
- Create: `lab/import-station/Containerfile`, `lab/import-station/import_bundle.py`, `store.py`, `archive.py`, `closure_check.py` and `make_test_bundle.py` (each an empty stub for now), `.superpowers/sdd/2026-11-27-p1-f7-s2-import-station/run-tests.sh` (not committed)
- Modify: `lab/inventory/group_vars/all.yml`

**Interfaces:**
- Containerfile: `FROM` the same AlmaLinux 10.3 digest as `lab/images/release-tools/Containerfile`; `dnf install python3 python3-pyyaml skopeo coreutils`; `COPY import_bundle.py store.py archive.py closure_check.py make_test_bundle.py /opt/import/bin/` (each file by name, no glob); version checks at build time (`skopeo --version`, `python3 -c 'import yaml'`). The Containerfile sits in the build context, as `built_image.yml` needs.
- `all.yml`: `bootstrap_built_images.import_tools: {repo: import-tools, context: lab/import-station, inputs: [Containerfile, import_bundle.py, store.py, archive.py, closure_check.py, make_test_bundle.py], digest: ...}`. The inputs are flat names, because `built_image.yml` copies each one to `/var/tmp/import-tools-build/<name>` and `copy` makes no subfolders. `bootstrap_images.almalinux: {repo: almalinux, tag: "10.3-20261116", src: quay.io/almalinuxorg/almalinux:10.3-20261116@sha256:498b0b31dab82c3be22ac50efb8bf865adce85576495da20de8cedc48b29eec6, digest: <the amd64 manifest digest>}`. The `src` is the index digest. The `digest` is the amd64 manifest inside it, which is what the single-arch copy puts in the lab registry.

- [ ] **Step 1:** Write the Containerfile and the five empty Python files.
- [ ] **Step 2: The closure base.** Add `bootstrap_images.almalinux` with `digest:` left out. Run `bootstrap_images.yml` on the PXE VM. Read the tag's digest in the registry, and pin that as `digest`. Run it again. Expected: nothing is copied. Run `grep -rn bootstrap_images lab` and confirm no other play breaks on the new entry.
- [ ] **Step 3: Probe the base.** On the PXE VM: `podman run --rm --network none <base ref by digest> sh -c 'python3 --version && rpm --version && dnf download --help >/dev/null'`. If all three work, the closure container is the plain base. If `dnf download` is missing, apply R6: add `dnf-plugins-core` to the Containerfile's install line and its version check, and set `import_closure_image` to the import-tools image in Task 6. Write which case it was in the commit body.
- [ ] **Step 4: Build.** On the PXE VM (`built_images.yml -e built_image=import_tools`), pin the digest in its own step.
- [ ] **Step 5: Runner.** Write `.superpowers/sdd/2026-11-27-p1-f7-s2-import-station/run-tests.sh` (git-excluded) in the shape of the F6-S4 runner. That runner is at `asc-155-p1-f6-s4-ocp-archive/.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/run-tests.sh`, and that worktree goes away after the merge. So copy the shape, not the path:
  - set `WT` to this worktree and `PXE_IP` from `Start-Lab.ps1`; ssh with the key and known-hosts file under `architecture-bootc-airgap/lab/.lab-secrets`;
  - each run tars `lab/import-station` (without `__pycache__`), `lab/playbooks` and `lab/inventory` over ssh to `~/159-import-station-test-<pid>-<n>` on the PXE VM, and removes that folder on exit;
  - `run() { ssh ... "podman run --rm --network none -v ~/$TD:/t:Z -w $2 $1 python3 -m unittest discover -s $3"; }`;
  - an `import` target runs `tests` in the import-tools image at `10.77.0.10:5000/bootstrap/import-tools:inputs-<hash>`, in `all`;
  - a `closure` target runs `tests/test_closure.py` in the closure base image with `SC_REAL_DNF=1`, in `all`.
- [ ] **Step 6:** `bash <runner> all`. Expected: PASS (no tests yet).
- [ ] **Step 7: Commit** `build(lab): the import-tools image for target A (#159)`.

*Changed at pre-flight (2026-11-30): the Containerfile and inputs fit `built_image.yml`: flat names, Containerfile in the context, no globs (H5). The closure base uses the amd64 digest (M10). Step 3 is new: the plain base may lack `dnf download` (M1, R6). The runner is written fresh because the old path is gone (L5).*

### Task 3: Find and verify

**Files:** `lab/import-station/import_bundle.py`, `archive.py`, `lab/import-station/tests/test_verify.py`, `test_archive.py`, `fakes.py`, `lab/import-station/make_test_bundle.py`

**Interfaces:**
- `make_test_bundle.py <dir> [--fixtures <dir>] [--alter <relpath>]`: a test media in G5's layout. `<dir>/MEDIA-ID` says `m2`. `<dir>/target-a-2000.01-1/` holds:
  - one repo `repos/<catalog>/` copied from the fixtures (`repo-closed`, real `repodata/`; see Task 5), its key at `raw/gpg-keys/<catalog>.asc` (the fixture key), and one raw file under `raw/<catalog>/`;
  - one OCI archive of a one-layer image at `images/<catalog>/<digest16>.oci-archive.tar`, and one Docker v2 image at `images/<catalog>/<digest16>.dir.tar`;
  - `resolved.yaml` (each image with `ref`, `version`, `platform`, `digest`), `bundle-manifest.json` (with `bundle.name` and `source.lock_sha256` correct), `vetting/`, `BUNDLE-MANIFEST`.
  - The name `target-a-2000.01-1` is one no real bundle uses. `--fixtures` defaults to `tests/fixtures` beside the file. `--open-repo` uses `repo-open` instead, so closure fails (used by Task 6's `rollback` check).
- `archive.py`: `form_of(path) -> "oci" | "docker-v2"` (by the file name suffix, and `ValueError` for any other); `archive_digest(path) -> str` (`oci`: the one manifest blob's digest, hashed here; `docker-v2`: `sha256:` plus the hash of `manifest.json` in the tar); `unpack_dir(path, dest)` (extracts a `.dir.tar` to `dest`; regular files and folders only; no absolute path, no `..`, no link).
- `find_bundle(root: str) -> str`: the path of the only bundle folder. Raises `NO_BUNDLE` if there is none, if `MEDIA-ID` is missing or isn't `m2`, or if any `*.partial` entry is there. Raises `MANY_BUNDLES` for two.
- `verify(path: str, store, state_dir: str, scratch_dir: str, run=subprocess.run) -> Plan`: the spec's section 3 checks in order. `Plan` holds the manifest, the lock, the file-to-store map and the size. It also holds the image list (catalog, ref, version, platform, digest, form, archive path, tag) and the `stable` map (catalog to tag).
- Image rules in `verify`:
  - an image folder is the row's `catalog`; the archive is `images/<catalog>/<first 16 hex of the digest>.<suffix>`, listed in the manifest. The archive's own digest (`archive_digest`) must equal the lock's `digest`. Otherwise `IMAGE_MISSING`;
  - the docker repo is the `catalog` and must match `^[a-z0-9][a-z0-9._-]*$`. The tag follows R3. A bad catalog id or tag is `BAD_MANIFEST`;
  - two rows with the same (catalog, ref) are `BAD_MANIFEST`;
  - `stable` for each catalog is the tag of the row with the highest `version`, by natural order: digit runs compare as numbers, other runs as text. A tie follows R4. A catalog whose rows all lack a `version` gets no `stable`.
- Manifest rules in `verify` (M8):
  - `bundle.name` equals the folder name;
  - `source.lock_sha256` equals the sha256 of `resolved.yaml`;
  - every `bundle_path` is relative, with no `..`, no empty part and no control character;
  - no code reads the lock's `ocp.archives` hashes: they name DMZ tars, and the bundle holds the re-mirrored `mirror_000001.tar`, which `bundle-manifest.json` lists with its own hash;
  - names with `+`, `~` or `^` are valid. Store URLs quote them (Task 4);
  - every `repos/<catalog>/` folder has `raw/gpg-keys/<catalog>.asc` in the manifest. If not, `BAD_MANIFEST` (R2).
- Space rules (M6, R5): the blob store needs the bundle's size plus `SPACE_MARGIN`, from `store.free_bytes()`. The scratch folder needs the largest `.dir.tar` plus `SPACE_MARGIN`, from `shutil.disk_usage(scratch_dir).free`. Either short is `NO_SPACE`.

- [ ] **Step 1: Failing tests:**
  - `test_good_bundle_verifies`: `make_test_bundle` output gives a `Plan` with the right counts and a `stable` tag for each catalog that has a version.
  - `test_altered_byte_is_hash_mismatch`: `--alter raw/<catalog>/x.txt`. `HASH_MISMATCH`; `FakeStore.writes == []`.
  - `test_extra_file_refused`, `test_symlink_refused`, `test_two_bundles_refused`.
  - `test_partial_folder_refused`: a `<bundle>.partial` beside a complete bundle gives `NO_BUNDLE`. `test_wrong_media_id`: `MEDIA-ID` says `m3`. `NO_BUNDLE`.
  - `test_lock_file_missing`: `bundle-manifest.json` names a file the manifest lacks. `LOCK_FILE_MISSING`.
  - `test_oci_digest_mismatch` and `test_dir_tar_digest_mismatch`: `IMAGE_MISSING`. `test_dir_tar_digest_rule` (in `test_archive.py`): the digest is the hash of `manifest.json`, and `unpack_dir` refuses `../x`, an absolute name and a symlink.
  - `test_duplicate_ref_refused`, `test_digest_ref_gets_safe_tag`, `test_bad_tag_refused`, `test_stable_follows_natural_order` (`v1.10.0` beats `v1.9.0`), `test_stable_tie_takes_last`.
  - `test_lock_sha_mismatch`, `test_bundle_name_mismatch`, `test_unsafe_bundle_path`, `test_repo_without_key_refused`: each `BAD_MANIFEST`.
  - `test_name_reused`, `test_already_imported`.
  - `test_no_space` (blob store) and `test_scratch_no_space`: `NO_SPACE`. `test_store_down`.
  - `test_hostile_names`: a newline, `../` and a 10,000-character name, in a file path and in a catalog id. `BAD_MANIFEST`; the error text is cleaned and cut to 200 characters.
  - Each refusal test asserts no store write.
- [ ] **Step 2:** `bash <runner> import`. Expected: FAIL.
- [ ] **Step 3:** Implement. `sha256sum` runs with `cwd` set to the bundle folder.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): check every file of a bundle before any load (#159)`.

*Changed at pre-flight (2026-11-30): catalog ids replace product ids (H3). The `.dir.tar` path, its digest rule and its tests are new (H4). The extra manifest checks are M8. The `.partial` and `MEDIA-ID` rules are M9. The duplicate-ref, tag and `stable` rules are M7, with R3 and R4. The space sources are M6 and R5. The test media is a whole media root, so `MEDIA-ID` can be tested.*

### Task 4: The store and the load

**Files:** `lab/import-station/store.py`, `import_bundle.py`, `lab/import-station/tests/test_load.py`, `fakes.py`

**Interfaces:**
- `class Store(url, registry, user, password_file, ca_dir, scratch_dir, blobstore_free)`: `url` is `import_store_url`, `registry` is `import_registry` (an address, never loopback). `blobstore_free` is the integer from `SC_BLOBSTORE_FREE`; a missing or bad value is `NO_SPACE`.
  - `put_raw(path, fileobj, expect_sha256) -> str`: PUTs to `/repository/raw-hosted/<path>`, with the path URL-quoted (`urllib.parse.quote(path, safe="/")`, so `+` and `^` are escaped). It hashes while streaming and raises `LOAD_FAILED` on a mismatch or on HTTP 409. It then finds the asset id with `/service/rest/v1/search/assets` and returns it. Nexus PUT gives no id.
  - `list_raw(prefix) -> dict[path, (asset_id, sha256)]`: paths come back without the leading slash that Nexus stores.
  - `copy_image(archive, form, repo, tag) -> str` (digest): `oci`: `skopeo copy --preserve-digests oci-archive:<archive> docker://<registry>/<repo>:<tag>`. `docker-v2`: `archive.unpack_dir` into a new folder under `scratch_dir`, then the same copy from `dir:<folder>`, and the folder is removed in a `finally`. Skopeo gets `--dest-cert-dir <ca_dir>` and `--dest-authfile <a 0600 file in scratch_dir, removed after>`. The password never goes on a command line.
  - `image_digest(repo, ref) -> str`, `tag_image(repo, digest, tag)` (a same-registry skopeo copy), `delete_asset(id)`, `delete_component(id)`, `tags(repo) -> dict[tag, (component_id, digest)]`, `free_bytes() -> int`.
- `snapshot(store, alias_path) -> dict`: every component in both repos, plus the alias file's bytes.
- `load(plan, store, journal_path) -> dict`: appends each intended write to the journal first, then makes it. Raw first, then images under `import-<bundle>-<n>`. Then the read-back (`READBACK_MISMATCH`): every raw asset's sha256. Closure (Task 5) proves each repo is served.
- The path map (spec section 4, with catalog ids): `repos/<catalog>/**` to `/repos/<bundle>/<catalog>/**`; `raw/**` to `/raw/<bundle>/**`; `ocp/<catalog>/**` to `/ocp/<bundle>/<catalog>/**` (plain raw files, including `mirror_000001.tar`); every other file (`resolved.yaml`, `bundle-manifest.json`, `BUNDLE.*`, `BUNDLE-MANIFEST`, `vetting/**`, `proofs/**`) to `/bundles/<bundle>/<path>`. Images are staged as `<catalog>:import-<bundle>-<n>`.

- [ ] **Step 1: Failing tests:**
  - `test_load_maps_paths`: the store paths match the map above, including `ocp/` and `proofs/`.
  - `test_plus_tilde_caret_names`: a file named `a+b~c^d.rpm` is quoted on PUT and found again by its decoded name.
  - `test_journal_written_before_each_write`.
  - `test_change_after_verify_is_caught`: the test file changes between `verify` and `load`. `LOAD_FAILED`.
  - `test_readback_mismatch`: the fake reports another SHA-256 for one asset. `READBACK_MISMATCH`.
  - `test_images_staged_not_final`: after `load`, no final tag has moved.
  - `test_docker_v2_loaded_from_dir`: the fake skopeo sees `dir:` and the scratch folder is gone after, also after an error.
  - `test_password_never_in_argv`: no command line holds the password.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The password is read from the file, never from the command line or the environment of a child process.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): load a verified bundle into target A's store, journaled (#159)`.

*Changed at pre-flight (2026-11-30): ids are asset ids and the leading slash is stripped (M4). The `dir:` copy and its scratch folder are new (H4). `free_bytes` has a source (M6). URL quoting is new (M8). The `repomd.xml` fetch added in the first pass is gone: closure through Nexus now proves serving (R1). The CA is a folder, as skopeo wants (L2). The path map uses catalog ids and covers every file in the real bundle (H3).*

### Task 5: Closure, commit and rollback

**Files:** `lab/import-station/closure_check.py`, `import_bundle.py`, `lab/import-station/tests/test_closure.py`, `test_rollback.py`, `test_main.py`, `tests/fixtures/`

**Interfaces:**
- `closure_check.check(bundle_dir: str, bundle: str, store_url: str, ca_path: str, cachedir: str, run=subprocess.run) -> list[str]`: the problems found. An empty list means closed. It uses the standard library only, because it runs in the base container. Its solver options follow `proofs.closure` in `lab/seed/release/bin/proofs.py`, including `--installroot` and `--releasever` for each bootc baseline in the bundle. *Changed at the live gate (2026-11-30, ruling F7S2-closure-baseline): this line first said "no `--installroot`". It also used the container's own rpm database as the baseline.* It lists `<bundle_dir>/repos/*/` that hold `repodata/repomd.xml`, then:
  1. Package names come from `rpm -qp --qf '%{NAME}\n'` over each repo's `Packages/*.rpm` on the media. No names, or a name that starts with `-`, is a problem.
  2. A repo with no `<bundle_dir>/raw/gpg-keys/<catalog>.asc` is a problem (R2).
  3. `dnf --setopt=reposdir=/dev/null --setopt=cachedir=<cachedir>`, and for each repo `--repofrompath=r<i>,<store_url>/repository/raw-hosted/repos/<bundle>/<catalog>/`, `--setopt=r<i>.module_hotfixes=1`, `--setopt=r<i>.sslcacert=<ca_path>`, `--setopt=r<i>.gpgcheck=1` and `--setopt=r<i>.gpgkey=file://<key>`. Then `download --resolve --url <names>`.
  4. A nonzero exit is a problem, with the last 600 characters of dnf's output (it names the missing capability). Any URL dnf prints that, once unquoted, does not start with `<store_url>/repository/raw-hosted/repos/<bundle>/` is a problem.
  - `resolve()` downloads nothing, so closure proves the dependencies and the serving, not the package signatures. The real signature check happens at install on the pilot (P1-F8-S1).
  - `main(argv)`: `closure_check.py <bundle_dir> <bundle> <store_url> <ca_path> <cachedir>` calls `check` and prints one JSON line `{"ok": bool, "problems": [...]}`.
- `commit(plan, store, alias_path, prev_path) -> dict`: records old tag digests and moves the tags. Each image gets `<catalog>:<tag>`, and `<catalog>:stable` comes from `plan`'s `stable` map. It deletes the staging tags by component id and writes `alias.caddy` with `write_in_place`. It writes `/state/imported/<bundle>.json`. It also writes `/state/alias-check.txt` (`<catalog> <sha256 of that repo's repomd.xml>`, for the wrapper). Returns `{"alias_changed": True, ...}`.
- `write_in_place(path, text, prev_path)`: reads the old bytes, writes them to `prev_path` (in `/state`, never beside the alias), then opens `path` as `r+b`, truncates, writes, flushes and fsyncs. It never renames, replaces or deletes the file, so the inode stays. caddy-nexus binds that one file, and a new inode would leave it reading the old one.
- `rollback(journal, store, alias_path, prev_path, before) -> bool`: deletes listed raw assets by asset id and staging tags by component id, restores tags, restores the alias from `prev_path` with `write_in_place`, and compares a new snapshot with `before`.
- `main(argv=None) -> int`: prints progress lines, then one final JSON line (the record). Exit 0 for `imported` and `already-imported`, 1 otherwise.
- The closure request: `import_bundle.main` prints `CLOSURE <bundle>` on its own line and waits for `/state/closure.reply` (a JSON line from `closure_check.main`), with a 30-minute limit. A bad reply, a timeout or `"ok": false` is `NOT_CLOSED`; the first problem is cleaned and cut to 200 characters. It deletes the reply file after reading it.
- Fixtures: `tests/fixtures/repo-closed/` (`pkg-a` requires `pkg-b`, both there) and `tests/fixtures/repo-open/` (`pkg-c` requires `missing-dep`, which nothing provides), and `tests/fixtures/test-key.asc`, a key for the GPG-on option. If dnf won't accept a dummy file, make a throwaway key with `gpg` in the same throwaway container and commit it. Copy the RPMs from `lab/seed/release/tests/fixtures/bundle/` (made by its `make_fixtures.sh`). Add real `repodata/` with `createrepo_c` in a throwaway `release-tools` container on the PXE VM, once. Commit the output. No `rpmbuild` or `createrepo_c` goes in the import image or the base.

- [ ] **Step 1: Failing tests:**
  - `test_closure.py`: with a fake `run`, `test_dnf_options` (`reposdir=/dev/null`, `module_hotfixes=1`, `sslcacert`, `gpgcheck=1` and `gpgkey` on every repo, store URLs not `file://`, `download --resolve --url`), `test_url_outside_store_refused`, `test_missing_key_is_a_problem`, `test_option_like_name_refused`, `test_no_packages_refused`. In the `closure` target (real dnf, `SC_REAL_DNF=1`, `--network none`): the test serves the fixtures from a `python3 -m http.server` on `127.0.0.1`, laid out as `/repository/raw-hosted/repos/<bundle>/<catalog>/`. Then `test_closed_repo_passes` and `test_missing_dependency_is_named` (the output names `missing-dep`).
  - `test_not_closed_rolls_back`: a fake closure reply gives a problem. `NOT_CLOSED`; the snapshot equals `before`.
  - `test_closure_request_protocol`: `main` prints `CLOSURE <bundle>` and reads the reply file.
  - `test_load_fails_on_third_write_rolls_back`, `test_commit_fails_on_tag_rolls_back`.
  - `test_stable_moves_only_after_ok` and `test_tags_use_catalog_and_ref` (`gitlab-runner-image:v19.6.1`, `almalinux-bootc-10.3:stable`).
  - `test_alias_written_in_place`: after `write_in_place` the inode is the same, the file holds the new text and `prev_path` holds the old. `test_alias_restored_in_place`: after rollback the bytes are the old ones and the inode is unchanged.
  - `test_rollback_keeps_shared_digest`: bundle 1 holds digest D under `v1`; bundle 2 stages D again and fails. `v1` still points at D.
  - `test_rollback_deletes_by_id`: the fake sees `delete_asset` with asset ids for raw files and `delete_component` with component ids for staging tags, and nothing else.
  - `test_rollback_incomplete_is_loud`: the fake refuses one delete. `ROLLBACK_INCOMPLETE` in the record.
  - `test_record_fields`: the spec's section 9 fields, counts included.
  - `test_password_never_printed`.
- [ ] **Step 2:** Run `import` and `closure`. Expected: FAIL.
- [ ] **Step 3:** Implement. The closure runs as a second container, started by the wrapper when the import asks. *(Plan call: the import container has no podman socket.)* The wrapper starts it with `--network host --memory 700m`, so it can reach Nexus at the host's address. Only the bundle's repos are configured (`reposdir=/dev/null`), so it reaches nothing else. It gets the bundle read-only at `/media` (for the package names and the keys), the lab CA at `/ca` (`-v {{ import_ca_dir }}:/ca:ro,Z`) and a scratch folder for dnf's cache. The code is mounted from the pinned image (`--mount type=image,source=<import-tools ref>,destination=/opt/import,ro`). It runs `python3 /opt/import/bin/closure_check.py /media/<bundle> <bundle> {{ import_store_url }} /ca/lab-ca.crt /scratch/dnf-cache`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): prove the repos install, then commit or roll back (#159)`.

*Changed at pre-flight (2026-11-30): closure is `dnf download --resolve --url` with proofs.py's solver options, in the plain base (M1, M2, R6). After the controller's ruling F7S2-R1R2 (revision 1), it reads the repos in Nexus over TLS with GPG on. So it needs the network and the lab CA (R1, R2). One signature for `check()` (M3). The closure program finds the repos, so the wrapper parses no JSON. The fixtures are copied from F6-S2's, not built by `rpmbuild` in a test, because the closure image has no `rpmbuild`. `write_in_place` and `.prev` in `/state` are H2. Deletes use ids (M4). `stable` and tags use catalog ids and natural order (H3, M7).*

### Task 6: The wrapper and the playbooks

**Files:** `lab/playbooks/templates/import-bundle.sh.j2`, `lab/playbooks/import_station.yml`, `lab/playbooks/import_station_checks.yml`, `lab/inventory/group_vars/target_stores.yml`

**Interfaces:**
- `target_stores.yml`: `import_tools_image`, `import_base_image`, `import_closure_image` (the base image, or the import-tools image if Task 2 chose R6), `import_store_url: "{{ nexus_url }}"`, `import_registry: "{{ ansible_host }}:{{ nexus_docker_ports['docker-hosted'].caddy }}"`, `import_state_dir: /var/lib/sc-import`, `import_scratch_dir: /var/tmp/sc-import-scratch`, `import_ca_dir: /etc/sc-import/ca`, `import_log_tag: sc-import`, `import_password_secret: tgta-import-password`. secret-scan:allow The password file on the PXE VM is the `import` user's `password_file` in `nexus_users` (`tgta-nexus-import-password`). The addresses are the host's address, never loopback, because caddy-nexus only lets the lab's allowed sources through.
- `import-bundle.sh.j2`: `set -euo pipefail`; refuses if not root. It reads every name from variables, never as a literal:
  - starts `{{ transfer_media_unit }}` (`run-media-transfer.mount`), and checks `findmnt --noheadings --output OPTIONS {{ transfer_media_where }}` shows `ro`. A `trap` always stops it. `--source <dir>` skips the mount and binds that folder instead (`:ro,z`);
  - runs the import container: `podman run --rm --network host --memory 700m`, with these options. The media is `-v {{ transfer_media_mount }}:/media:ro`, with no `:z` or `:Z`: the mount's own `context=` already labels it, and a read-only drive can't be relabelled. The state, scratch and CA folders are `-v {{ import_state_dir }}:/state:Z`, `-v {{ import_scratch_dir }}:/scratch:Z` and `-v {{ import_ca_dir }}:/ca:ro,Z`. The alias is `-v /etc/caddy-nexus/alias.caddy:/alias/alias.caddy:z`, a shared label, so caddy can still read it. Add `--secret {{ import_password_secret }}`, and `--env SC_BLOBSTORE_FREE=<bytes>` from `df -B1 --output=avail {{ nexus_data_dir }}`;
  - reads the container's output line by line. A line `CLOSURE <bundle>` is checked against the name pattern. Then the wrapper runs the closure container (Task 5, step 3). It writes the output to `/state/closure.reply.tmp` and renames that to `/state/closure.reply`;
  - logs the last line with `logger -t sc-import --`;
  - if the result says `alias_changed`: runs `restorecon -v /etc/caddy-nexus/alias.caddy`, restarts `caddy-nexus`, waits for it, then fetches `https://<host>/repository/raw-hosted/repos/current/<catalog>/repodata/repomd.xml` with `--cacert {{ import_ca_dir }}/lab-ca.crt` for the `<catalog> <sha256>` pair in `/state/alias-check.txt`, and compares the hash. If that fails, it copies `/state/alias.caddy.prev` back over `alias.caddy` with `cat ... >` (in place, same inode), runs `restorecon` again, restarts `caddy-nexus` and logs `COMMIT_FAILED`.
- `import_station.yml` (tgta-import01): pulls the images by digest and makes the state dir and the scratch dir (both 0700). It copies `{{ lab_secrets_dir }}/lab-ca.crt` from the PXE VM to `{{ import_ca_dir }}/lab-ca.crt` (0644). It makes the podman secret from the `import` password file on the PXE VM, and installs the wrapper (0755).
- `import_station_checks.yml`: tags `setup` (images, CA, secret, wrapper, dirs) and `negative`. `negative` copies `tests/fixtures` to `/var/tmp/sc-import-fixtures`, makes a test media in `/var/tmp/sc-import-test` with `make_test_bundle.py` and alters one byte. It runs `import-bundle --source`, expects `REFUSED HASH_MISMATCH` and an equal snapshot, then deletes both folders. `rollback` uses the same media with `--open-repo` and no altered byte. It expects a `failed` record with code `NOT_CLOSED` and no `ROLLBACK_INCOMPLETE`. Then it checks through the Nexus API that no `/repos/target-a-2000.01-1/` raw asset and no `import-target-a-2000.01-1-*` docker tag is left, and deletes the folders. `record` checks that the newest `sc-import` line parses and has every field.

- [ ] **Step 1: Failing tests** in `tests/test_wrapper.sh`, run with Bash in the image, with `podman`, `systemctl`, `findmnt`, `df`, `restorecon`, `logger` and `curl` replaced by stubs on `PATH`:
  - `test_wrapper_restores_alias`: a failing `curl` leaves `alias.caddy` equal to `.prev`, with the same inode.
  - `test_wrapper_uses_real_unit`: the stub log shows `start run-media-transfer.mount` and `stop run-media-transfer.mount`, also after a failure.
  - `test_media_bind_has_no_relabel`: the `podman` argv holds `/media/transfer:/media:ro` and no `:z` or `:Z` on that argument.
  - `test_wrapper_runs_restorecon_before_restart`.
  - `test_closure_has_network_and_ca`: the closure `podman` argv holds `--network host` and `-v <import_ca_dir>:/ca:ro,Z`, and the bundle at `/media` with `:ro`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the template (rendered for the test with fixed values) and both playbooks. `--syntax-check` both.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): the import-bundle command on target A's import station (#159)`.

*Changed at pre-flight (2026-11-30): the real unit and path names (H1). The closure container has network and the CA (M1, L2, R1, revision 1). The alias bind, `.prev` in `/state`, in-place restore and `restorecon` (H2). The media bind flags (M11). The closure run and its request (M1). Free space from `df` (M6, R5). The real variable names and password file (L1). The CA install and mount (L2). The `rollback` check (M5). Fixtures reach the container by a copied folder, because the checks run `make_test_bundle.py` in the image.*

### Task 7: Docs

- [ ] **Step 1:** Write `lab/import-station/README.md` (the operator's three steps and every code), `lab/README.md`, `docs/as-built/06-target-a-store.md` (the alias is now written by the import; the single-file note stays), and `cross-enclave-architecture.md` at the repo root (data plane stage 8, "Import and serve (target)": the closure gate, and the `.partial`, `MEDIA-ID` and duplicate-ref refusals).
- [ ] **Step 2: Fix the spec's text** to match what was built. Change `media-transfer.mount` to `run-media-transfer.mount`; `<product_id>` and `<product>` to `<catalog>`; "`alias.caddy` read-write" to "written in place, with `.prev` in `/state`"; section 5 to say the solver options follow proofs.py and closure stays on the store with GPG on. Say the key is only `raw/gpg-keys/<catalog>.asc`, with no base-image fallback. Say a repo with no key is `BAD_MANIFEST`, and the package signature check happens at install on the pilot; section 4's image row, to say `dir:` needs scratch space; and the Assumes list, to say a `.partial` folder is refused. Add a line to the spec's Status about the pre-flight.
- [ ] **Step 3:** `python docs/as-built/check_pages.py`. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 4: Commit** `docs: the import station (#159)`.

*Changed at pre-flight (2026-11-30): the architecture page is at the repo root, and its stage 8 exists, so the edit has a place (L4). Step 2 is new: the spec still carries the pre-flight's wrong names (H1, H2, H3, M2).*

### Task 8: LIVE, GATED. Deploy, import and prove

**Gates:** Joe's go-ahead and answers to Calls 1 and 2. P1-F6-S3 has written a real bundle to m2. Not 01:40 to 02:20 UTC.

- [x] **Step 1:** Refresh the lab copy. `import_station.yml`, then `import_station_checks.yml --tags setup`. PASS.
- [x] **Step 2: Negative test:** `import_station_checks.yml --tags negative`. PASS.
- [x] **Step 3: Rollback test:** `import_station_checks.yml --tags rollback`. PASS. This is the live check that a rollback works on real Nexus, with real asset and component deletes. Record what disk the rollback leaves held until Nexus's weekly compaction.
- [x] **Step 4:** Move m2 to tgta-import01 (G1). `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. Record each phase's time, the lowest `MemAvailable` (sample every 5 s) and the closure container's peak memory. If closure is killed at 700 MB, stop and ask: the headroom measured at pre-flight was about 2.2 GB. Expected: `IMPORTED`, closure passed. Check `ls -Zi /etc/caddy-nexus/alias.caddy` against Task 1's record: the inode is the same.
- [x] **Step 5:** From tgta-pilot02: `curl` a `repomd.xml` through `repos/current/<catalog>/`, and `skopeo inspect docker://10.77.0.140:5000/<catalog>:<tag>`, for an OCI image and for a Docker v2 image if the bundle holds one. Then `import_station_checks.yml --tags record`. PASS.
- [x] **Step 6:** `sudo /var/usrlocal/sbin/import-bundle` again. Expected: `already-imported`.
- [x] **Step 7: Screenshots,** one to three (spec, Live proof). No passwords. Vault `screenshots/P1-F7-S2/`.

*Changed at pre-flight (2026-11-30): the rollback check is new (M5). Step 4 adds the closure memory and the alias inode check (M1, H2). Step 5 covers a Docker v2 image (H4). Catalog ids replace product ids (H3).*

*Done live (2026-11-30): run 1 failed with `NOT_CLOSED`, because closure solved against the plain container's rpm database and missed `oniguruma`. The fix, in `b2777c6` and `a3ace3d`, solves against each bootc baseline in the bundle (Ruling F7S2-closure-baseline). Run 2 passed all seven steps: `imported`, closure passed, the alias inode kept, and 0 AVC. The Docker v2 case in Step 5 is not proven live, because the bundle holds no such image. Page 06 of the as-built pages has the table.*

### Task 9: Finish

- [ ] **Step 1:** A P1-F7-S2 section in the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): times, memory, the closure result, and what G7 relies on.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3: PR:** `gh pr create --base main --title "feat(import): verify and load a bundle on target A, all or nothing" --body-file <file>`. The body has `Closes #159` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** After Joe merges, sync again.

## Self-review

- **Spec coverage:** AC1 Task 3; AC2 Tasks 3, 4 and 5; AC3 Tasks 4, 5 and 8; AC4 Tasks 5, 6 and 8; AC5 Tasks 3, 6 and 8; AC6 Tasks 5, 6 and 8; AC7 Tasks 3 and 8; AC8 Tasks 8 and 9.
- **Names** match the spec: `import-bundle`, `import_bundle.py`, `closure_check.py`, `sc-import`, `/var/lib/sc-import`, `alias.caddy`, `import-<bundle>-<n>`, `/repos/current/`. They differ from the spec on purpose where the Pre-flight changes list says so.
- **Pre-flight rows:** H1 to H5, M1 to M11 and L1 to L5 each appear in the list at the top and in a "Changed at pre-flight" note.
- **Size:** the largest plan in this group, because the all-or-nothing rule needs real rollback tests.
