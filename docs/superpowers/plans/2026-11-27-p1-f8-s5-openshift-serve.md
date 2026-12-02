---
type: Plan
description: "P1-F8-S5 plan, first version (2026-11-27). Replaced by revision 2."
story: P1-F8-S5
issue: 176
status: superseded
created: 2026-11-27
---
> **Superseded** by [2026-11-30-p1-f8-s5-openshift-serve.md](2026-11-30-p1-f8-s5-openshift-serve.md) (revision 2). Kept for history.

# P1-F8-S5 OpenShift Content Served from the Target Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `ocp-load` on tgta-import01 loads target A's OpenShift archive into the target registry with oc-mirror v2 disk-to-mirror. The cluster files it writes name only the target registry, and every image resolves by digest.

**Architecture:**
- oc-mirror 4.22.22 is added to G6's `import-tools` image.
- `ocp_load.py` fetches the archive from raw-hosted, checks it against `BUNDLE-MANIFEST`, dry-runs, mirrors, checks the cluster files and each image, then publishes the cluster files.
- A host wrapper, `ocp-load`, runs it in the container like `import-bundle`.
- `target_ocp_checks.yml` checks the result from the PXE VM and pulls one image from tgta-pilot02.

**Tech Stack:** Python 3.12 (standard library and PyYAML) in `import-tools`; oc-mirror 4.22.22 and skopeo; Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f8-s5-openshift-serve-design.md`. Read it first. It is the authority where this plan is silent.

**Base:** main after P1-F6-S4, P1-F7-S1, P1-F7-S2 (G6), P1-F6-S2 (G5) and P1-F8-S2 have merged. Bundle N, with `ocp/ocp-operators/`, is imported. Branch `<n>-p1-f8-s5-openshift-serve`.

## Global Constraints

- **No route out of target A.** Never add a proxy, route or registry mirror to make oc-mirror work.
- **Cluster files publish only after every check passes.**
- **Memory comes first:** Task 1 measures a dry run. Its numbers set the container's `--memory`.
- **The `import` password stays a podman secret.** The auth file lives in the container's temp folder, mode 0600, and is never printed or logged.
- **Unit tests run in `import-tools` on the PXE VM** (Task 2's runner).
- **Live work is gated** (Tasks 1 and 6). Not between 01:40 and 02:20 UTC, and never during an `import-bundle` run.
- **No GitLab change.** Deploy is `import_station.yml` from a fresh lab copy, `~/p1-f8-s5-lab`.
- **Commits:** Conventional Commits ending in `(#TBD)`, a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **The target path keeps the source path, minus the host.** `registry.redhat.io/compliance/x@sha256:d` maps to `10.77.0.140:5000/ocp/compliance/x@sha256:d`. That is oc-mirror v2's own rule; Task 1's dry run confirms it.
2. **`mapping.txt` is the plan's authority,** not a mapping the code computes. The code only checks that it matches `images.txt`.
3. **A `--source <dir>` flag** reads a local archive folder in place of raw-hosted, for the bad-archive test only. It still needs a `BUNDLE-MANIFEST`.

## Review Focus

1. **A mirror in a cluster file that isn't the target registry.** Task 3, `test_foreign_mirror_fails`, `test_source_fields_may_name_vendor`.
2. **An unknown file in `cluster-resources/`.** Task 3, `test_unknown_cluster_file_fails`.
3. **The auth file or password in a log line.** Task 4, `test_no_secret_in_output`.
4. **A failed run that publishes.** Task 4, `test_failure_publishes_nothing`.

---

## File Structure

- `lab/images/import-tools/Containerfile`: oc-mirror 4.22.22. `lab/inventory/group_vars/all.yml`: the new `import_tools` pin.
- `lab/import-station/bin/ocp_load.py` (new). `lab/import-station/tests/test_ocp_load.py` (new), `lab/import-station/tests/fixtures/ocp/` (new: `images.txt`, `mapping.txt`, `cluster-resources/` YAML, cut from Task 1's dry run).
- `lab/playbooks/templates/ocp-load.sh.j2` (new). `lab/playbooks/import_station.yml`: install it.
- `lab/playbooks/target_ocp_checks.yml` (new).
- Docs: `lab/import-station/README.md`, `docs/as-built/07-pilots-and-gate-1.md`, `docs/runbooks/load-openshift-content.md` (new), `cross-enclave-architecture.md`.

---

### Task 1: The gate. Merge main, check every Interface, and measure

- [ ] **Step 1:** `git fetch && git merge origin/main`. Confirm the stories in **Base** have merged. If not, stop and report.
- [ ] **Step 2: Re-check each assumed Interface** (spec table):
  - `raw-hosted/ocp/<bundle>/ocp-operators/` holds `mirror_000001.tar`, `isc.yaml`, `images.txt`, and `BUNDLE-MANIFEST` lists them.
  - Where `catalog_digest` is recorded (`bundle-manifest.json` or `resolved.yaml`). If nowhere, stop and report to G6.
  - `import-tools`' Containerfile, the `import-bundle.sh.j2` pattern, the podman secret's name, the lab CA mount and the code folder `lab/import-station/bin/`.
- [ ] **Step 3: Measure (LIVE, gated).** On tgta-import01, in a throwaway container from the current `acquire-tools` image (it already has oc-mirror 4.22.22):
  - Record `free -m` with Nexus running.
  - Fetch the archive to `/var/lib/blobstore/ocp-load/measure/`, check its SHA-256 against `BUNDLE-MANIFEST`.
  - Run the dry run, sampling the container's memory each second (`podman stats --no-stream`). Record the peak. Keep `mapping.txt` and the file list.
  - `oc-mirror --v2 --help`: record whether `--parallel-images` and `--parallel-layers` exist.
  - Push one small test image to `10.77.0.140:5000/ocp/test/x` with the `import` account, then delete it. If Nexus refuses the nested path, stop and report.
  - **Go rule:** dry-run peak plus 300 MB fits in free memory. If not, stop and report (spec risk 1). Delete the measure folder.
- [ ] **Step 4:** Copy the dry run's `mapping.txt` and `images.txt` into the fixtures. Check them for secrets.

### Task 2: The test runner and the image

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f8-s5-openshift-serve/run-tests.sh` (git-excluded)
- Modify: `lab/images/import-tools/Containerfile`, `lab/inventory/group_vars/all.yml`

- [ ] **Step 1:** Copy G6's P1-F7-S2 runner (it has an `import` target in `import-tools`). Set `WT` and `~/p1-f8-s5-test`. Keep `helpers`. Run `bash <runner> all`. Expected: PASS.
- [ ] **Step 2:** Add oc-mirror to the Containerfile, copying the `acquire-tools` block (version and SHA-256 args from `catalog/entries/oc-mirror-client.yaml`, `/usr/local/share/oc-mirror/release`). Add `&& oc-mirror version --output=yaml` to the build check.
- [ ] **Step 3:** Build on the PXE VM only: `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=import_tools`. Pin the new digest in `all.yml` with the comment `# inputs-<hash> (P1-F8-S5: oc-mirror)`. Put the tag in the runner.
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): add oc-mirror 4.22.22 to import-tools (#TBD)`.

### Task 3: `ocp_load.py`: the pure checks

**Files:**
- Create: `lab/import-station/bin/ocp_load.py`, `lab/import-station/tests/test_ocp_load.py`, the fixtures

**Interfaces:**
- `class OcpLoadError(Exception)`, with `.code` (one of the spec's codes) and a message.
- `verify_files(folder: str, manifest_text: str, bundle_prefix: str) -> None`: every file under `folder` has a `BUNDLE-MANIFEST` line at `bundle_prefix/<name>` with the same SHA-256, and every such line has a file. Else `OCP_HASH_MISMATCH`.
- `read_images(text: str) -> list[tuple[str, str]]`: `(repo path without host, "sha256:<hex>")` per line. A line without `@sha256:` raises `ValueError`.
- `target_ref(path: str, digest: str, registry: str, prefix: str = "ocp") -> str`.
- `check_mapping(mapping_text: str, images: list, registry: str) -> list[str]`: each `src=dest` line's dest starts with `docker://<registry>/<prefix>/`; the set of source digests equals `images`.
- `check_cluster_resources(folder: str, registry: str, catalog_digest: str) -> list[str]`: the spec's table. Known names: `idms-oc-mirror.yaml`, `itms-oc-mirror.yaml`, `cs-*.yaml`, `cc-*.yaml`, plus any extra name Task 1 found, listed in `KNOWN_FILES`.
- `mirror_argv(isc: str, work: str, registry: str, cache: str, dry_run: bool, parallel: bool) -> list[str]`.

- [ ] **Step 1: Failing tests:**
  - `test_verify_files_matches_manifest`; `test_changed_byte_is_hash_mismatch`; `test_missing_file_is_hash_mismatch`.
  - `test_read_images_and_target_ref`: `registry.redhat.io/compliance/openshift-file-integrity-rhel9-operator@sha256:ffbe68cc…` gives `10.77.0.140:5000/ocp/compliance/openshift-file-integrity-rhel9-operator@sha256:ffbe68cc…`.
  - `test_mapping_matches_images` (the fixture); `test_mapping_with_extra_image_fails`; `test_mapping_to_other_registry_fails`.
  - `test_cluster_resources_pass` (the fixture).
  - `test_foreign_mirror_fails`: an IDMS mirror `quay.io/x`. One error naming the file and field.
  - `test_source_fields_may_name_vendor`: `source: registry.redhat.io/compliance` passes.
  - `test_unknown_cluster_file_fails`: an extra `foo.yaml`.
  - `test_catalog_digest_must_match`: a CatalogSource with another digest fails.
  - `test_mirror_argv`: has `--v2`, `-c <isc>`, `--from file://<work>`, `docker://<registry>/ocp`, `--cache-dir <cache>`; `--dry-run` only when asked; the parallel flags only when `parallel`.
- [ ] **Step 2:** `bash <runner> import`. Expected: FAIL.
- [ ] **Step 3: Implement.** No network or subprocess in these functions.
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): check OpenShift archives and cluster files for the target registry (#TBD)`.

### Task 4: `ocp_load.py main`, the wrapper and the checks playbook

**Files:**
- Modify: `lab/import-station/bin/ocp_load.py`, `lab/import-station/tests/test_ocp_load.py`, `lab/playbooks/import_station.yml`
- Create: `lab/playbooks/templates/ocp-load.sh.j2`, `lab/playbooks/target_ocp_checks.yml`

**Interfaces:**
- `main(argv: list[str], store=None, run=subprocess.run, journal=print) -> int`. Args: `<bundle>`, `--product ocp-operators` (default), `--source <dir>`, `--work /state/ocp-load`. Steps as in spec section 2, in order. Returns 0 on `loaded`, 1 otherwise. Writes exactly one record line (to stdout; the wrapper sends it to `systemd-cat -t sc-ocp-load`).
- The store calls reuse G6's `store.Store` (download, list, upload to raw).
- Record: `{"event": "ocp-load", "bundle", "product", "result": "loaded"|"refused"|"failed", "code", "images", "cluster_files", "started", "finished", "host"}`.
- `ocp-load.sh.j2`: like `import-bundle.sh.j2`, with `--memory {{ ocp_load_memory_mb }}m` and `/var/lib/blobstore/ocp-load` at `/state/ocp-load`. Deletes the work folder at the end, pass or fail.
- `target_ocp_checks.yml`: on tgta-import01, the last `sc-ocp-load` line is `loaded` for the newest bundle; the published cluster files pass `check_cluster_resources` again (run on the control node); on tgta-pilot02, `podman pull` of the operator image by digest, then `podman rmi`.

- [ ] **Step 1: Failing tests** (fake `store` and `run`):
  - `test_order_is_verify_dryrun_mirror_check_publish`: the fake records calls; the order matches spec section 2.
  - `test_failure_publishes_nothing`: the mirror run exits 1. No upload; record `failed`, `OCP_MIRROR_FAILED`.
  - `test_hash_mismatch_runs_no_mirror`: `run` is never called.
  - `test_no_secret_in_output`: the fake password string appears in no record or log line.
  - `test_one_record_line`: exactly one JSON line on stdout, for pass and for each failure.
- [ ] **Step 2:** `bash <runner> import`. Expected: FAIL.
- [ ] **Step 3: Implement** `main`, the wrapper and the playbook. Add `ocp_load_memory_mb` to `group_vars/target_stores.yml` from Task 1's peak plus 300 MB. `--syntax-check` the playbooks.
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): load OpenShift content into target A's registry with ocp-load (#TBD)`.

### Task 5: Docs (before the live run, so the runbook is what is followed)

- [ ] **Step 1:** Write `docs/runbooks/load-openshift-content.md`: run `import-bundle`, then `sudo ocp-load <bundle>`; what the last line says; where the cluster files are; what each code means.
- [ ] **Step 2: Commit** `docs: the OpenShift load runbook (#TBD)`.

### Task 6: LIVE, GATED. Deploy, load and check

**Gates:** Task 1's go rule passed; bundle N is imported; Joe has given the go-ahead. Not between 01:40 and 02:20 UTC. Refresh `~/p1-f8-s5-lab` first.

- [ ] **Step 1:** `import_station.yml --limit tgta-import01 --check --diff`, then for real. Expected: the new image pulled, `ocp-load` installed.
- [ ] **Step 2: Bad archive** (AC6): copy the archive folder to a test folder, change one byte of `isc.yaml`, run `sudo ocp-load <bundle> --source <test folder>`. Expected: `refused`, `OCP_HASH_MISMATCH`, and `/v2/_catalog` unchanged. Delete the test folder.
- [ ] **Step 3:** `free -m`, `df -h /var/lib/blobstore`. Then `sudo ocp-load <bundle>` following the runbook, sampling `free -m`. Expected: `loaded`, four images (AC1, AC3, AC4). If Nexus restarts or anything is OOM-killed, stop and report.
- [ ] **Step 4:** `target_ocp_checks.yml`. Expected: PASS (AC2, AC3). Then `pilot_image_checks.yml --tags absent`: S2's `/v2/_catalog` check still passes with `ocp/`.
- [ ] **Step 5: Screenshots,** one to three: the Nexus browse view of `docker-hosted` under `ocp/` if the screenshot tool has the target site; a text capture of the IDMS and CatalogSource; the journal line. Check for secrets. Save under the vault's `screenshots/P1-F8-S5/` and add them to the Screenshots note.

### Task 7: Record and finish

- [ ] **Step 1:** Add S5 to `docs/as-built/07-pilots-and-gate-1.md` (no cluster, as a limit, AC5). Mark in `cross-enclave-architecture.md` that disk-to-mirror runs on the target with no internet. Update `lab/import-station/README.md`. `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: Commit** `docs: OpenShift content served from target A's registry (#TBD)`.
- [ ] **Step 3:** Add a P1-F8-S5 section to the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): Task 1's memory and the load's peak, the time, the image count, the calls. Run `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 4:** Push. `gh pr create --base main --title "feat(import): serve OpenShift content from target A's registry" --body-file <file>`. The body has `Closes #TBD` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

## Self-review

- **Spec coverage:** AC1 Task 6 step 3. AC2 Tasks 3 and 6 step 4. AC3 Task 4 and Task 6 steps 3 and 4. AC4 Task 3 (`test_catalog_digest_must_match`) and Task 6 step 3. AC5 Task 7. AC6 Task 6 step 2. AC7 Tasks 6 and 7.
- **Risks:** memory (Task 1 go rule); nested paths (Task 1 step 3); leftovers (Task 4 `test_failure_publishes_nothing`); unknown files (Task 3).
- **Names:** `ocp_load.py`, `OcpLoadError`, `verify_files`, `read_images`, `target_ref`, `check_mapping`, `check_cluster_resources`, `mirror_argv`, `main`, `KNOWN_FILES`; `ocp-load`, `sc-ocp-load`, `ocp_load_memory_mb`.
- **Order:** the runbook (Task 5) is written before the live run, so the live run tests it.
