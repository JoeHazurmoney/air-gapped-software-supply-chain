# P1-F6-S4 Per-Target OpenShift Archive Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The bundle build makes target A's OpenShift archive with oc-mirror v2, pulling only from `approved-docker`, and proves the archive holds exactly target A's operators and images.

**Architecture:**
- `bin/ocp_archive.py` in the `release` seed reads the approved set (`load_set`) and builds an ISC from the lock and the reviewed catalog entry. It writes a `registries.conf` that mirrors Red Hat's registries to the approved prefix. It runs oc-mirror (dry run, then real) into a scratch folder inside G5's `.partial/.tmp/`.
- It then reads the archive with the DMZ's reader (copied, with a drift test) and checks packages, images, approval and secrets. Only after the checks pass does it move the tar into `ocp/<catalog>/` and write `isc.yaml` and `images.txt`.
- The enclave spike (Task 2) is done: GO, accepted 2026-11-29. The fallback (Task 6) is skipped.
- This story is built on branch `155-p1-f6-s4-ocp-archive`, stacked on `154-p1-f6-s2-full-bundle`. It wires into F6-S2's `build_bundle.py` (Task 9 there).

**Tech Stack:** Python 3.12 and PyYAML in G5's `release-tools` image, oc-mirror 4.22.22 (Red Hat's tarball, pinned by SHA-256), skopeo, `unittest`, GitLab CE CI on vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f6-s4-ocp-archive-design.md`. Read it first. It is the authority where this plan is silent. Where the plan and the spec differ, the plan wins: the differences are the rulings made at pre-flight (2026-11-29), and the spec carries a note on each. The ledger is `.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/progress.md`. The spike result is in `task-2-spike-report.md` there.

## Global Constraints

- **Stacked on F6-S2 (pre-flight D6, option a).** This branch sits on `154-p1-f6-s2-full-bundle`. Task 1 no longer waits for F6-S2 to merge. It checks that F6-S2 Tasks 6 and 9 are in this branch. S4 Task 7 and F6-S2 Task 11 run as one live session.
- **The spike is done.** Task 2 is complete: GO, accepted 2026-11-29. Task 6 (the fallback) is skipped and not built.
- **Image:** G5's `release-tools` (F6-S2's pin), plus oc-mirror. Packages from dnf only, except the oc-mirror tarball, pinned as in `lab/images/vet-tools/Containerfile` (P1-F5-S2) or `lab/images/acquire-tools/Containerfile`. No pip. `jsonschema` is never imported here (F6-S2 allows it in `bundle_manifest.py` only), so `load_set` checks fields by hand.
- **Unit tests run in the job image on the PXE VM,** never in Windows Python. They run with `--network none`, so a stray real oc-mirror call fails at once.
- **Settings:** the approved host is `cfg["registry_host"]` (`10.77.0.131:5003`), from `bot.json`. Add no lab variable such as `approved_registry`. Endpoints and the CA come from `cfg`. Secrets come from the environment only.
- **Pull by digest only.** No tag reaches oc-mirror or skopeo.
- **Copied helpers** keep their names and bodies: `build_isc`, `pinned`, `parse_ref`, `read_archive`, `check_packages`, `catalog_objects`, `mirror_argv`, `clean_env`, `installed_release`, `MAPPING_NAME`, `MAPPING_RE`, and the regexes and constants they use: `REVISION_RE`, `CATALOG_RE`, `BUNDLE_IMAGE_RE`, `REF_RE`, `MAX_MAPPING_BYTES`, `MAX_CATALOG_BYTES`, `RELEASE_FILE`. `acquire_ocp.py` imports `ledger`, so the drift test loads it by path, as `load_acquire` does in `lab/seed/vetting/tests/test_ocp_isc.py`.
- **Codes:** S4 raises `OcpError` only, with these codes: `FOREIGN_SOURCE`, `ARCHIVE_INCOMPLETE`, `PACKAGE_MISSING`, `EXTRA_PACKAGE`, `EXTRA_IMAGE`, `IMAGE_MISSING`, `NOT_APPROVED`, `VERSION_MISMATCH`, `BAD_LOCK`, `SECRET_IN_ARCHIVE`.
  - The copied helpers also raise `BAD_ENTRY`, `NO_IMAGES_IN_ARCHIVE`, `UNMAPPED_REPO` and `AMBIGUOUS_REPO`. `check_archive` maps the last three to `ARCHIVE_INCOMPLETE`, and `BAD_ENTRY` to `BAD_LOCK`. No other code leaves S4.
  - `build_errors.CODES` is closed, so F6-S2's `build_bundle` turns an `OcpError`, and any `NexusError` from `load_set`, into `BuildError("OCP_BUILDER_FAILED", "<ocp code>: <msg>")`, redacted. F6-S2 Task 9 does this wrap.
- **The foreign-source rule (pre-flight D2, as Joe accepted).** The job fails with `FOREIGN_SOURCE` if oc-mirror's log names a host outside the allowed set. Allowed: `registry.redhat.io` and `registry.access.redhat.com` (as image names), `127.0.0.1` or `localhost` with any port (oc-mirror's own cache), and the approved host `cfg["registry_host"]`. Any other `host[:port]` fails. The enclave fact backs it up: vet-git01 has no route out, and the job's `registries.conf` sends Red Hat's two registries to the approved registry only. The real log never names `10.77.0.131`, so "the log names only the approved host" is not the test.
- **Memory and disk (D5, D17).** F6-S2 Task 10 owns the change: the bundle runner's cap is 1,536 MB and `bundle.min_free_mb` is 1,836. The spike peaked at 1,060 MiB. Task 7 records the job's real peak. F6-S2 Task 9's `NO_DISK` total counts `ocp.archives[].size` (about 5.1 GB). The 10 GB margin then covers oc-mirror's cache and `working-dir` (about 4.4 GB). The spike's scratch peaked at 9.5 GiB.
- **Live work is gated** (Task 7). Joe gives the go-ahead. Use F6-S2's busy-window rule: start a build only from `:00` to `:14` UTC, and not from `01:10` to `01:14` or `02:00` to `02:14`. `BUSY_WINDOW` refuses other starts. No change between `01:40` and `02:20`, nor `:17` to `:30`, nor `:47` to `:58`.
- **GitLab changes go by seed MR.** Claude may merge GitLab MRs. Only Joe merges the GitHub PR.
- **Commits:** Conventional Commits with scope `release`, ending in `(#155)`, then a blank line and `Co-Authored-By: <your own model name> <noreply@anthropic.com>`. Implementers sign with their real model. Use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer.

## Plan's calls (tell Joe at the end)

1. **One module, `ocp_archive.py`,** plus `ocp_copied.py` for the DMZ helpers. The drift test then compares one file's functions and constants, not a mix.
2. **The foreign-source check reads oc-mirror's log** for `host[:port]` names, with the allowed set in Global Constraints. A pattern test pins it with real log lines from the spike.
3. **Approval is checked with `registry.Registry.inspect_raw`** (F6-S2 Task 4's copy), not a new skopeo wrapper. `NotFound` is `NOT_APPROVED`; any other error is a fault.
4. **Pre-flight rulings Joe may still redirect:** D6 (stack on 154, one live session), D5 (cap 1,536 MB, `min_free_mb` 1,836), D3 (AC3 exempts oc-mirror's rebuilt catalog, as P1-F5-S2's Ruling M does) and D8 (filtering is per catalog entry). The spec carries a note on D3 and D8.

## Review Focus

1. **The catalog digest.** The ISC must use the approved digest from `load_set`, and the check must accept the archive's catalog only under that mapping. Task 4, `test_catalog_uses_approved_digest`.
2. **An extra image** in the archive: a revision outside the catalog repo that `set.json` does not list. `EXTRA_IMAGE`. Task 5, `test_extra_image_fails`, `test_child_not_in_set_fails`.
3. **The rebuilt catalog is not an error.** A catalog-repo revision not in `set.json` is oc-mirror's rebuilt catalog. Task 5, `test_rebuilt_catalog_revision_allowed`.
4. **A host outside the allowed set** in oc-mirror's log. `FOREIGN_SOURCE`. Task 5, `test_foreign_host_fails`, and `test_real_log_shape_passes` so a real run does not fail.
5. **Drift.** A change to `acquire_ocp.py`'s `read_archive`, or to a copied constant, must fail the drift test. Task 3, `test_copies_match_acquire`.
6. **Secrets.** oc-mirror gets an allowlisted environment, and the archive's logs hold no credential. Task 5, `test_secrets_and_proxies_not_in_child_env`, `test_secret_in_log_fails`.
7. **The bundle stays small.** oc-mirror's `working-dir/` never reaches the bundle. Task 5, `test_working_dir_not_in_bundle`.

---

## File Structure

- `lab/seed/release/bin/ocp_copied.py` (new): the copied helpers and constants.
- `lab/seed/release/bin/ocp_archive.py` (new): `OcpError`, `load_set`, `narrow_isc`, `registries_conf`, `Tools`, `foreign_hosts`, `check_archive`, `build`.
- `lab/seed/release/tests/test_ocp_copied.py`, `test_ocp_archive.py` (new); fixtures under `tests/fixtures/ocp/` (a tiny archive built by the test, as P1-F2-S6's tests do).
- F6-S2's `build_bundle.py`: one `load_set` call and one `ocp_builder` call per ocp lock entry (Task 5 Step 3). F6-S2's `test_build_bundle.py`: `DERIVED` gains `ocp/*/mirror_*.tar`.
- G5's `release-tools` Containerfile: oc-mirror 4.22.22; `lab/inventory/group_vars/all.yml`: the new image digest only.
- Docs: `lab/seed/release/README.md`, `docs/as-built/08-bundle-build.md` (F6-S2 writes it; this story adds a section), `cross-enclave-architecture.md` (the oc-mirror section, step 3).

---

### Task 1: The gate. Confirm what this builds on, re-read the live set

Short on purpose. The spike and F6-S2's gate already answered the layout, the free disk (about 80 GiB) and the copied helpers' signatures.

- [ ] **Step 1: Merge and confirm.** `git fetch && git merge origin/main`. This branch is stacked on `154-p1-f6-s2-full-bundle`, so F6-S2 need not be merged. If F6-S2's later commits are missing, merge `origin/154-p1-f6-s2-full-bundle` in. Then check, and write the result in the ledger:
  - F6-S2 **Task 6** is in: `schema/bundle-manifest.schema.json` has the optional per-entry `ocp` object (`set_json`, `namespace`, `catalog_digest`, `rebuilt_catalog_digest`, `image_count`, `records`). Files under `ocp/` may omit `record`. `tools.oc_mirror` is optional, and required when an `ocp` entry exists. If not, Tasks 3 and 4 can go on. Task 5's return dict can't be checked against the schema until it is in, so tell the controller.
  - F6-S2 **Task 9** is in: `build_bundle.py` and its `ocp_builder` hook. If not, Tasks 3 and 4, and Task 5's module and unit tests, can still go on. Only Task 5 Step 3 (the wiring) waits.
- [ ] **Step 2: Re-read `set.json` live, read-only.** With the `bundle` account and the Nexus API, read `approved-raw` `ocp/5a6192d2c311-r1/set.json`. Confirm it holds `namespace`, `images[]` (`digest`, `pushed_digest`), `extra[]` (`digest`) and `archives` (sha256 each). Confirm the lock's `ocp:` block has `set_json` (`{repo, path}`), `index_digest`, `packages` (`name@version`), `additional_images` (`sha256:` digests) and `archives`. There is no auth-file variable to look for: `Registry` writes the auth file from `NEXUS_PASSWORD`.
- [ ] **Step 3:** If anything differs, stop and report. Write the results in `.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/progress.md`.

### Task 2: LIVE, GATED, READ-ONLY. The enclave-mode spike (COMPLETE: GO, accepted 2026-11-29)

Done. Do not repeat it. The full report is `.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/task-2-spike-report.md`. Joe accepted the GO and the FOREIGN_SOURCE approach on 2026-11-29. What later tasks use:

- [x] **Result.** oc-mirror 4.22.22 v2 ran mirror-to-disk on vet-git01 with only `registries.conf` mirrors (both hosts mirrored to `10.77.0.131:5003/ocp/5a6192d2c311-r1`, `pull-from-mirror = "digest-only"`). The dry run took 7 to 8 s and the real run 11 to 15 s. The archive held all four images and their per-arch children and `.sig` data.
- [x] **Numbers.** Container peak 1,111,420,928 B (1,060 MiB) under a 1,536 MB limit. Scratch `/w` 9.5 GiB (cache 1.9 GB, output 8.0 GB, of which the tar is 5.1 GB). Host `/var` grew 8.05 GiB. Lowest host free memory about 2.9 GB.
- [x] **Log hosts.** The log names `registry.redhat.io` and `registry.access.redhat.com` (as image names) and `127.0.0.1:55000` (oc-mirror's cache). It never names `10.77.0.131`. Without `registries.conf`, the same run fails on `registry.redhat.io` (exit 4).
- [x] **Rebuilt catalog.** The real run says "Rebuilding catalog docker://registry.redhat.io/redhat/redhat-operator-index@sha256:e977f335...". The archive gains five `redhat-operator-index` revisions that `set.json` does not list, and a `filtered-catalogs/4d3f47bb.../` directory. Task 5 handles it (D3).
- [x] **The version.** The binary prints `4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9`, not `4.22.22`. Task 5 checks the release file instead (D1).

### Task 3: oc-mirror in the image, the test runner, and the copied helpers

**Files:**
- Modify: G5's `release-tools` Containerfile, `lab/inventory/group_vars/all.yml` (the new digest only)
- Create: `.superpowers/sdd/2026-11-27-p1-f6-s4-ocp-archive/run-tests.sh` (not committed), `lab/seed/release/bin/ocp_copied.py`, `lab/seed/release/tests/test_ocp_copied.py`

**Interfaces:**
- `ocp_copied.py`: the helpers and constants named in Global Constraints, unchanged, with `AcquireError` renamed `OcpError` by an alias line (`OcpError = AcquireError`), so bodies stay identical.
- `test_copies_match_acquire`: for each helper, `inspect.getsource` here equals the same function in `lab/seed/dmz-acquire/bin/acquire_ocp.py`. It also compares each constant's value (`REVISION_RE`, `CATALOG_RE`, `BUNDLE_IMAGE_RE`, `REF_RE`, `MAX_MAPPING_BYTES`, `MAX_CATALOG_BYTES`, `RELEASE_FILE`, `MAPPING_NAME`, `MAPPING_RE`). It loads `acquire_ocp.py` by path, as `load_acquire` does in `lab/seed/vetting/tests/test_ocp_isc.py` (the module imports `ledger`). `skipUnless` that file exists.

- [ ] **Step 1: Runner.** Copy F6-S2's runner: `C:/Users/user/Documents/claude-code/asc-154-p1-f6-s2-full-bundle/.superpowers/sdd/2026-11-27-p1-f6-s2-full-bundle/run-tests.sh`. It has `REL`, `--network none`, and a tar list with all of `lab/seed`, so `dmz-acquire` is there for the drift test. Do not copy asc-57's runner. Change `WT`, change the `TD` prefix, and use the remote folder `~/155-ocp-archive-test` and the local folder `2026-11-27-p1-f6-s4-ocp-archive/`. Keep the `release` and `acquire` targets. Run `all`. Expected: PASS.
- [ ] **Step 2: Image.** Add the oc-mirror block from `lab/images/vet-tools/Containerfile` (P1-F5-S2; the same base, no extra `curl` install) or from `lab/images/acquire-tools/Containerfile`. Use the same `OC_MIRROR_VERSION` and `OC_MIRROR_SHA256`, and the release file. Add an `oc-mirror` line to the header. Keep the `GitVersion` grep.
  - Build on the PXE VM with `built_images.yml -e built_image=release_tools`, on top of F6-S2's pin (`inputs-cf7a5ee6d099`). Pin the new digest with the comment `(P1-F6-S4: oc-mirror 4.22.22)`. Keep the earlier "before:" history in the pin comment. Bump `REL` in the runner.
  - Measure the image's growth (the tarball is 131 MB; the binary is bigger) and put it in the pin comment. `propose-locks` and `check-lock` pull the same image.
  - In the built image, run `oc-mirror --v2 version`. List `/etc/containers/registries.conf*` and `/etc/containers/registries.conf.d/`, and confirm no mirror or block entry for `registry.redhat.io` or `registry.access.redhat.com`. The spike ran in `vet-tools`, which has no such file. `release-tools` has skopeo, so it may. Record the result in the ledger.
- [ ] **Step 3: Failing tests:** `test_copies_match_acquire` (functions and constants); `test_build_isc_round_trip` (the `ocp-operators` entry gives the DMZ's ISC).
- [ ] **Step 4:** Run `release`. Expected: FAIL (no module).
- [ ] **Step 5:** Copy the helpers and constants. Run. Expected: PASS.
- [ ] **Step 6: Commit** `feat(release): add oc-mirror to the bundle image and copy the DMZ's archive reader (#155)`.

### Task 4: The approved set, the ISC and `registries.conf`

**Files:**
- Create: `lab/seed/release/bin/ocp_archive.py`, `lab/seed/release/tests/test_ocp_archive.py`

**Interfaces:**
- `load_set(nexus, lock_entry: dict, registry_host: str, oc_mirror_pin: str) -> approved: dict`. F6-S2 Task 9 calls it before `ocp_builder` and wraps its errors. No one else builds `approved`. It must not import `jsonschema`; it checks fields by hand.
  - It reads `approved-raw` only: any other `lock_entry["set_json"]["repo"]` raises `OcpError("BAD_LOCK")`. It fetches `set_json["path"]` with `Nexus.download(repo, path, dest)`.
  - It checks that `namespace` is `ocp/<set12>` or `ocp/<set12>-r<n>` (as `namespace_name` in `lab/seed/vetting/bin/ocp_promote.py` builds it: `set12` is 12 lower-case hex), for example `ocp/5a6192d2c311-r1`.
  - It requires the set of archive sha256 values in `set.json` (`archives`) to equal the set in the lock's `ocp.archives`. This binds the trusted-by-path `set.json` to the vetted records (D31). The lock holds no sha256 for `set.json` itself, and `approved-raw` refuses overwrites.
  - Exactly one `images[]` item has `digest` equal to the lock's `index_digest`. Its `pushed_digest` is the approved catalog digest. Zero or two matches raise `BAD_LOCK`. `set.json` has no catalog field of its own.
  - It returns `{"prefix": "<registry_host>/<namespace>", "namespace", "catalog_digest": <that pushed_digest>, "oc_mirror_pin": oc_mirror_pin, "set_digests": {...}, "set_top": {...}}`. `set_digests` is every digest in `images[].digest`, `images[].pushed_digest` and `extra[].digest`. `set_top` is the top-level image digests (`images[].digest` and `extra[].digest`). `oc_mirror_pin` is the tarball sha256 from the `oc-mirror-client` catalog entry's `verification.sha256`. Task 5 may add keys it needs from `set.json`; list them in the commit message.
- `narrow_isc(isc: dict, lock_entry: dict, approved_catalog_digest: str) -> dict`. It keeps a package only if the lock's `packages` list (`name@version` strings) names it, and an additional image only if the lock's `additional_images` (`sha256:` digests) names its digest. It swaps the catalog digest for the approved one. Read `resolve._ocp_block` in `lab/seed/release/bin/resolve.py` for the exact lock form.
  - It raises `OcpError("BAD_LOCK")` if the lock names a package or image the catalog entry lacks, or if the lock's `index_digest` differs from the entry's catalog digest.
  - Today the lock copies the entry's `packages` and `additional_images` in full, so live nothing is dropped. The filter is per catalog entry: a manifest can't pick operators inside one entry. The unit tests prove the narrowing.
- `registries_conf(prefix: str, sources=("registry.redhat.io", "registry.access.redhat.com")) -> str`: the spec's TOML, one block per source. It only returns text. Writing the file, and the CA path, are parameters of `build` (Task 5), so tests write to a temp folder.

- [ ] **Step 1: Failing tests:**
  - `test_unlisted_operator_left_out`: an entry with `file-integrity-operator` and `compliance-operator`, a lock whose `packages` are only `file-integrity-operator@1.5.0`. The ISC has one package.
  - `test_unlisted_additional_image_left_out` (matched by digest).
  - `test_catalog_uses_approved_digest`: the ISC's catalog is `registry.redhat.io/redhat/redhat-operator-index@<approved digest>`.
  - `test_lock_names_unknown_package`: `BAD_LOCK`. `test_lock_names_unknown_additional_image`: `BAD_LOCK`.
  - `test_index_digest_differs_is_bad_lock`: the lock's `index_digest` is not the entry's catalog digest. `BAD_LOCK`.
  - `test_registries_conf`: both sources, the prefix, `pull-from-mirror = "digest-only"`, and no `unqualified-search-registries` entries. It parses with `tomllib`.
  - `test_load_set_good`: the approved catalog digest is the `pushed_digest` of the item whose `digest` is `index_digest`; `prefix` is `registry_host/namespace`.
  - `test_load_set_uses_r1_namespace`: a namespace `ocp/5a6192d2c311-r1` passes. `test_load_set_bad_namespace_fails`.
  - `test_load_set_other_repo_refused`: a `set_json` repo other than `approved-raw`.
  - `test_load_set_archives_differ_fails`: `set.json`'s archive sha256 set differs from the lock's `ocp.archives`. `BAD_LOCK`.
  - `test_load_set_no_matching_image_fails` and `test_load_set_two_matching_images_fails`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The header notes that `set.json` is trusted by path and bound to the vetted records by the archive cross-check (D31).
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(release): build target A's ImageSetConfiguration from its lock (#155)`.

### Task 5: Run oc-mirror and check the archive

**Files:** `lab/seed/release/bin/ocp_archive.py`, `lab/seed/release/tests/test_ocp_archive.py`; F6-S2's `build_bundle.py` and `test_build_bundle.py` (Step 3 only).

**Order (B1):** Tasks 3 and 4, and this task's module and unit tests (Steps 1, 2 and 4), can be built before F6-S2 Task 9 exists. Step 3, the wiring, waits for F6-S2 Task 9.

**Interfaces:**
- `class Tools`: holds the `registry.Registry` (F6-S2 Task 4's copy) and runs oc-mirror. The tests use a fake.
  - `mirror(isc_path, authfile, cache, target, env, dry_run) -> bytes` (the log), with a timeout of 1,800 s (`MIRROR_TIMEOUT`, as P1-F5-S2 sets it). That is inside F6-S2's 90-minute job.
  - `inspect_raw(repo, digest)` and `auth` come from `registry.Registry`: its 0600 auth file, the CA cert-dir, an environment allowlist, redaction, and `NotFound` for a missing manifest. Pass `registry.auth` as oc-mirror's `--authfile`. There is no new skopeo wrapper.
  - `secret_values() -> list[str]`: the `bundle` password and its base64 `user:password` token, for the secret check.
- **Version check (D1).** Compare the image's release file (the copied `installed_release()`) with the catalog entry's `source.oc_mirror_version`. Compare its tarball sha256 with `approved["oc_mirror_pin"]` (`oc-mirror-client`'s `verification.sha256`). A mismatch is `VERSION_MISMATCH`. Log the binary's `GitVersion` only, never compare it. P1-F5-S2's `_check_version` is the model.
- `foreign_hosts(log: bytes, allowed: str) -> set[str]`. The allowed set is in Global Constraints (D2). `allowed` is the approved host.
- `check_archive(tar_paths, lock_entry, catalog_entry, approved, tools, secrets) -> dict`. There is no `mapping_text` argument: the copied `read_archive` reads `mapping.txt` from the tar itself. It raises `OcpError` with the spec's codes. Checks, in order:
  1. **Complete:** `missing` from `read_archive` is empty. The three archive codes map as Global Constraints says.
  2. **Packages:** `check_packages` gives `PACKAGE_MISSING` and `EXTRA_PACKAGE`.
  3. **Top level (D19):** the mapping's top-level set equals the expected set: the catalog at the approved digest, each locked bundle's `image` and `relatedImages`, and the locked additional images. Each must also be in `approved["set_top"]`. A missing one is `IMAGE_MISSING`, an extra one `EXTRA_IMAGE`. This ties the archive to the vetted set.
  4. **Children (D3):** `read_archive` lists every revision, including per-arch children, `.sig` manifests and the catalog. Each revision outside the catalog repo must be in `approved["set_digests"]`, or it is `EXTRA_IMAGE`. A revision in the catalog repo that is not in `set_digests` is oc-mirror's rebuilt catalog. It is exempt, as P1-F5-S2's Ruling M exempts it. Its content is checked by step 2.
  5. **Approved (D14):** for each top-level image, `tools.inspect_raw("<namespace>/<repo path>", digest)`. `NotFound` is `NOT_APPROVED`. Any other registry error is a fault and propagates unchanged; F6-S2 Task 9 wraps it. The returned bytes must hash to the digest (sha256 equal), as in P1-F5-S2.
  6. **Secrets (D16):** while reading the tar, fail `SECRET_IN_ARCHIVE` if a member under `working-dir/logs/` holds any value in `secrets`.
  - It returns `{"images": [<sorted source refs>], "catalog_digest": <the ISC pin>, "rebuilt_catalog_digest": <from the archive's filtered-catalogs/<x>/digest>}`. If that `digest` member is not in the tar, `rebuilt_catalog_digest` is `None`, and Task 7 reports what is there (B10).
- `build(lock_entry, catalog_entry, approved, work, tools, *, conf_path=None, ca_path=None, env=None) -> dict`. The first five arguments are the call F6-S2 Task 9 makes. `approved` is the `load_set` result. `work` is the `.partial` folder. `conf_path` and `ca_path` are keyword-only parameters (D13), so tests write to a temp folder. In the job the defaults are `$HOME/.config/containers/registries.conf` and `/etc/containers/certs.d/<prefix host>/ca.crt`, and the CA's source is the file the `Registry` uses (`cfg["ca_file"]`). `env` defaults to the job's environment.
  1. Check the version (above). Write `registries.conf` and the CA. Build the ISC (`narrow_isc`).
  2. Run oc-mirror into `<work>/.tmp/ocp-<catalog>/out`, with its cache beside it, dry run first, then real, into the same folder (D11). The `file://` target is never inside `ocp/`: oc-mirror leaves about 2.9 GB of `working-dir/` beside the tar.
  3. Check the log with `foreign_hosts`, then `check_archive`.
  4. Only after the checks pass, rename `mirror_*.tar` into `<work>/ocp/<catalog>/` (same disk), then write `isc.yaml` and `images.txt` there. `images.txt` holds the dry-run mapping's source refs, `<original ref>@sha256:<hex>`, one per line, sorted (4 today). Delete `.tmp/ocp-<catalog>` on success. On failure leave everything for a person to read. F6-S2 Task 9 removes `.tmp/`.
  5. Hash each tar once here.
  - The environment oc-mirror gets is an allowlist (D12): `PATH`, `LANG`, `LC_ALL`, `HOME` and `TMPDIR` (both scratch), and `CONTAINERS_REGISTRIES_CONF` (the job's file). `clean_env` (which drops `REGISTRY_*`) is applied to it too. `NEXUS_PASSWORD`, `RELEASE_BOT_TOKEN`, `CI_JOB_TOKEN` and proxy variables never reach oc-mirror.
  - **Return.** F6-S2 Task 6's schema and Task 9 read these fields (D7, D22): `{"catalog": <lock entry catalog id>, "archives": [{"bundle_path": "ocp/<catalog>/mirror_000001.tar", "sha256", "size"}], "images", "catalog_digest", "rebuilt_catalog_digest", "image_count", "namespace", "set_json": {repo, path}, "records": [<the `vetting/<sha256>.json` paths of the lock's ocp.archives rows>]}`. Folders are named by `catalog`, not `product`. The lock's `ocp.archives` are the DMZ tars, not these re-mirrored tars. F6-S2 Task 9 copies the record files.

- [ ] **Step 1: Failing tests** (fake `Tools`; a tiny archive written with `tarfile` in the test; the log text is built from the spike's real lines below):
  - `test_version_mismatch`: the fake **release file** says `4.22.21`. `VERSION_MISMATCH`. The test fakes the release file, not the binary. `test_tarball_sha256_mismatch_fails`.
  - `test_registry_env_removed`: `REGISTRY_HTTP_ADDR` in the env never reaches `mirror`.
  - `test_secrets_and_proxies_not_in_child_env`: `NEXUS_PASSWORD`, `RELEASE_BOT_TOKEN`, `CI_JOB_TOKEN`, `HTTPS_PROXY` and `HTTP_PROXY` set in the job env never reach `mirror`. `test_child_env_allowlist`: the child's keys are a subset of the allowlist above.
  - `test_dry_run_then_real`: two calls, in that order, into the same folder.
  - `test_real_log_shape_passes` (D2): a log built from the spike's lines passes `foreign_hosts`. The lines are `docker://registry.redhat.io/compliance/openshift-file-integrity-rhel8-operator@sha256:ffbe68cc...`, `docker://registry.access.redhat.com/ubi10/ubi-minimal@sha256:d63890a6...`, `docker://127.0.0.1:55000/ubi10/ubi-minimal:sha256-d63890a6...`, "Rebuilding catalog docker://registry.redhat.io/redhat/redhat-operator-index@sha256:e977f335...", "3 / 3 operator images mirrored successfully", "1 / 1 additional images mirrored successfully", "images to copy 4". (Full digests are in `task-2-spike-report.md`.)
  - `test_foreign_host_fails`: the log adds a pull from another host, for example `docker://quay.io/x/y@sha256:...` or `docker://10.77.0.10:5000/x/y@sha256:...`. `FOREIGN_SOURCE`. A pull from `registry.redhat.io` alone does **not** fail: it is an image name.
  - `test_missing_blob_fails`: `ARCHIVE_INCOMPLETE`.
  - `test_extra_package_fails`, `test_missing_package_fails`, `test_extra_image_fails`, `test_missing_image_fails`.
  - `test_child_not_in_set_fails`: a per-arch child outside the catalog repo that `set.json` does not list. `EXTRA_IMAGE`.
  - `test_rebuilt_catalog_revision_allowed`: five catalog-repo revisions not in `set.json` pass.
  - `test_unapproved_digest_fails`: `inspect_raw` raises `NotFound` for one image. `NOT_APPROVED`. `test_inspect_bytes_hash_must_match_digest`.
  - `test_secret_in_log_fails`: the password (and, in a second case, its base64 token) in a `working-dir/logs/` member. `SECRET_IN_ARCHIVE`.
  - `test_good_build_writes_three_files`: `ocp/<catalog>/` holds the tar, `isc.yaml` and a sorted `images.txt`; the cache and `.tmp/ocp-<catalog>` are gone. `test_working_dir_not_in_bundle`: `ocp/<catalog>/` holds nothing else, and no `working-dir` anywhere under the work folder after success.
  - `test_return_dict_fields`: the keys and `archives[]` rows above, `image_count` equal to the number of source refs, and an `-r1` namespace carried through.
  - `test_archive_codes_map`: `NO_IMAGES_IN_ARCHIVE`, `UNMAPPED_REPO` and `AMBIGUOUS_REPO` surface as `ARCHIVE_INCOMPLETE`; `BAD_ENTRY` as `BAD_LOCK`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement the module.** Then wire it into F6-S2's `build_bundle.py` (waits for F6-S2 Task 9, B1). For each `ocp` lock entry, call `load_set(nexus, lock_entry, cfg["registry_host"], <oc-mirror-client pin>)`, then `ocp_builder(lock_entry, catalog_entry, approved, work, tools)`, before the seal. Put the `OcpError` and `NexusError` wrap in place (Global Constraints), and add `ocp/*/mirror_*.tar` to the `DERIVED` set in `test_tree_equals_lock`. Confirm F6-S2 Task 9's `NO_DISK` total counts `ocp.archives[].size`; if it does not, say so in the ledger and fix it there. Confirm the return dict passes F6-S2's `bundle_manifest.validate`.
- [ ] **Step 4:** Run `all`. Expected: PASS, F6-S2's tests included.
- [ ] **Step 5: Commit** `feat(release): mirror target A's OpenShift content from the approved registry (#155)`.

### Task 6: The fallback (SKIPPED: not built)

Task 2 passed (GO, accepted 2026-11-29), so the fallback is not needed. Do not build `build_fallback`. The spec's "The fallback" section records the spike's result (Task 8).

### Task 7: LIVE, GATED. Deploy and prove (one session with F6-S2 Task 11)

**Gates:** Joe's go-ahead. Run it in the same session as F6-S2 Task 11 (D6, D18). Use F6-S2's window rule: start the build only from `:00` to `:14` UTC, and not from `01:10` to `01:14` or `02:00` to `02:14`. `BUSY_WINDOW` refuses other starts. No change between `01:40` and `02:20`, nor `:17` to `:30`, nor `:47` to `:58`. F6-S2 Task 11 reuses this story's image pin, which already has both changes, so it skips its own rebuild.

- [ ] **Step 1: Pull the image.** `release-tools` is not on vet-git01 at rest. `gitlab.yml --limit vet-git01` pre-pulls the pinned image before the build, in the order F6-S2 Task 11 Step 3 sets. Run the release checks. Expected: PASS.
- [ ] **Step 2: Seed MR** for `release`: `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["release"]}' -e gitlab_seed_update_title="release: OpenShift archive from the approved registry (P1-F6-S4)"`. Pipeline green, then merge.
- [ ] **Step 3: Build** on `main` (F6-S2 Task 11 Step 6). Record the `ocp` step's time, `free -m`, the disk peak, and the job container's cgroup `memory.peak` against the 1,536 MB cap (D5). Expected: `OCP OK ocp-operators 4 images`; `images.txt` matches the catalog entry; `foreign_hosts` finds nothing. Keep a short excerpt of oc-mirror's real log. If its shape differs from the lines in Task 5, add it to the test fixture.
- [ ] **Step 4: Rebuilt catalog (B10).** List the tar's `filtered-catalogs/` members. Record whether the `digest` file is there and its value. If it is not, read the rebuilt tag from the tar's registry tree and tell Joe. `rebuilt_catalog_digest` goes into `bundle-manifest.json` (F6-S2 Task 6).
- [ ] **Step 5: Screenshots,** one or two (spec, Live proof). No auth file content visible. Vault `screenshots/P1-F6-S4/`.

### Task 8: Docs

- [ ] **Step 1:** Record in `cross-enclave-architecture.md` (oc-mirror step 3, and the docx risk), in `lab/seed/release/README.md`, and in a new S4 section of `docs/as-built/08-bundle-build.md` (F6-S2 Task 12 writes that page first). Add to that page; do not make a second one:
  - The spike's GO (accepted 2026-11-29) and its numbers (Task 2 above), and that the fallback was not built.
  - The FOREIGN_SOURCE design: the allowed hosts, and why the log never names `10.77.0.131`.
  - The rebuilt-catalog rule: the pinned catalog never answers on the target after disk-to-mirror, so `images.txt` and the manifest carry both `catalog_digest` and `rebuilt_catalog_digest`.
- [ ] **Step 2: Spec text.** In the spec's section 1, the manifest pin is `sha256:3fe5bd1a...` (the catalog entry's and manifest's pin) and the approved catalog is `sha256:e977f335...`. Fix the text that says `2fa59008...` (D20). Mark it in italics as a change at pre-flight.
- [ ] **Step 3: Notes to other stories** (one italic "Changed at pre-flight (2026-11-29)" note each):
  - P1-F8-S5's spec: its catalog line in `images.txt` follows Ruling M. The pinned catalog never answers on the target; `rebuilt_catalog_digest` is the one that does (D15).
  - P1-F7-S2's spec: `ocp/<catalog>/**` loads as raw files. Do not look for the lock's `ocp.archives` sha256 values in the bundle: those are the DMZ tars, and the bundle holds re-mirrored tars.
- [ ] **Step 4:** `python docs/as-built/check_pages.py`. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `docs(release): the per-target OpenShift archive (#155)`.

### Task 9: Finish

- [ ] **Step 1:** A P1-F6-S4 section in the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): the spike, times, disk, memory peak, and the oc-mirror-on-target call.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3: PR:** `gh pr create --base 154-p1-f6-s2-full-bundle --title "feat(release): per-target OpenShift archive from the approved registry (P1-F6-S4)" --body-file <file>`. This branch is stacked on F6-S2, so the PR's base is that branch, not `main`. The body has `Closes #155` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** After F6-S2's PR merges, retarget this PR to `main` (`gh pr edit <n> --base main`). Only Joe merges. After he merges, sync the vault again.

## Self-review

- **Spec coverage:** AC1 Task 4; AC2 Tasks 2, 5 and 7; AC3 Tasks 5 and 7; AC4 Tasks 2 and 8 (Task 6 skipped); AC5 Tasks 3 and 5; AC6 Task 3; AC7 Tasks 7 and 9.
- **Names** match the spec: `ocp_archive.build`, `load_set`, `narrow_isc`, `registries_conf`, `check_archive`, `images.txt`. The folder is `ocp/<catalog>/`.
- **The spike came before the code** because the story turns on one oc-mirror behavior. It was read-only, and it passed.
- **Cross-story ties:** F6-S2 Task 6 (the `ocp` manifest object), Task 9 (`load_set` call, error wrap, `NO_DISK` total, `DERIVED`), Task 10 (cap 1,536 MB, `min_free_mb` 1,836) and Task 11 (one live session). Each is named where this plan needs it.
