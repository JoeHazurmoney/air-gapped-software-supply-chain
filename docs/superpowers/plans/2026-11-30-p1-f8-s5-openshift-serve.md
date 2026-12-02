---
type: Plan
description: "P1-F8-S5 plan, revision 2: a live spike, oc-mirror in import-tools, the ocp-load command with its checks, the import-side guard for ocp/ repos, the live load and the docs."
story: P1-F8-S5
issue: 176
status: draft
created: 2026-11-30
---
# P1-F8-S5 plan: OpenShift content served from target A's registry (revision 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks marked **controller** are live-lab work. The controller does them in the main session, never a subagent.

**Goal:** `ocp-load <bundle>` on tgta-import01 loads an imported bundle's OpenShift archive into target A's registry with `oc-mirror --v2` disk-to-mirror. It proves the cluster files name only that registry, and that every image resolves by digest.

**Architecture:**
- oc-mirror 4.22.22 joins the `import-tools` image.
- `ocp_check.py` holds the pure checks, with no network. `ocp_load.py` runs the steps in a container.
- A host wrapper, `ocp-load`, takes the import's lock and starts the container, as `import-bundle` does.
- A guard in the import's store client stops the next `import-bundle` from tripping on `ocp/...` repositories.
- A checks playbook proves the result, and tgta-pilot02 resolves every image with no login.

**Tech Stack:** Python 3.12 (standard library and PyYAML) in `import-tools`; oc-mirror 4.22.22 and skopeo; bash and Jinja for the wrapper; Ansible through `lab/run-tools.sh`; `unittest`.

**Spec:** `docs/superpowers/specs/2026-11-30-p1-f8-s5-openshift-serve-design.md`. Read it first. It is the authority where this plan is silent.

**Branch:** `176-p1-f8-s5-openshift-serve`, worktree `C:/Users/user/Documents/claude-code/asc-176-p1-f8-s5-openshift-serve`, based on main. This plan replaces `docs/superpowers/plans/2026-11-27-p1-f8-s5-openshift-serve.md`.

## Global Constraints

- **Lab timing.**
  - No changes on vet-git01 or vet-store01 during :47 to :58 or :17 to :30 UTC, or from 01:40 to 02:35 UTC. Check the clock before every live step.
  - Never run `ocp-load` or the spike during an import on tgta-import01. Check first: `sudo podman ps` lists only the `nexus` and `caddy-nexus` quadlets, which always run, and any other container means stop. Then check that `flock -n /var/lib/sc-import/.import.lock true` succeeds.
  - Keep tgta-import01's available memory above 800 MB. Sample `MemAvailable` every second during a load. Stop the run if it drops below.
- **One owner of the lock.** The wrapper (Task 8) takes `.import.lock` and holds it for the whole container run. `ocp_load.py` never takes it. A second `flock` inside the container would wait on its own parent.
- **Live work needs the owner's go.** That covers the spike, each deploy and each load. Deleting anything outside the scratchpad, such as the spike's test components, needs the owner's yes too.
- **No secret is ever printed, logged or committed.** The push password is a podman secret. The code puts it in a mode-0600 `auth.json` inside a private mode-0700 folder, and passes only the path. Redact every log tail.
- **Never type a digest into code or a playbook.** Digests come from `bundle-manifest.json`, `images.txt`, the catalog or the inventory. Tests build digests with `hashlib`, or read them from fixtures. The one pasted digest is the `import_tools` pin in `all.yml`, copied from the build's output.
- **No route out of target A.** Never add a proxy, route or registry mirror to make oc-mirror work. TLS is always verified. `--dest-tls-verify=false` is never used.
- **Cluster files publish last.** They go out only after every check passes. A failed load deletes no image by digest.
- **Python.** The station's code runs only inside the `import-tools` container (Python 3.12). It uses the standard library and PyYAML. Tests are `unittest`, in `lab/import-station/tests/`.
- **Tests run on the PXE VM,** in the `import-tools` image, with no network. Windows Python has no PyYAML. Task 2 builds the runner. Use `bash .superpowers/sdd/2026-11-30-p1-f8-s5-openshift-serve/run-tests.sh import`, and set `PATTERN=test_<name>.py` to run one file.
- **Windows shell.** Write a script with the Write tool, convert it to LF, `scp` it with `C:/Windows/System32/OpenSSH/ssh.exe`, check its sha256 on the host, then run it. Pass long commit text with `git commit -F`.
- **Comments say why, not what.** Sentences are 30 words or fewer, in plain words. Never mention government or military. Name no people. Say "the owner".
- **Commits.** Conventional Commits ending `(#176)`, made with `git commit -F <file>`. They end with a blank line and `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` for a Sonnet implementer.

## Review Focus

The inputs and conditions that the spec implies, and the task that pins each one.
1. **A foreign host in a cluster-file field the table doesn't name.** Task 5, `test_foreign_string_in_unnamed_field_fails`.
2. **A bundle that was never imported, or a lock held by an import.** Task 7, `test_refused_without_import_marker`. Task 8, `test_busy_lock_is_refused`.
3. **A failed run that leaves a moved or new tag behind.** Task 6, `test_put_back_*`. Task 7, `test_mirror_failure_puts_tags_back`.
4. **The password or token in any output.** Task 6, `test_redact_*`. Task 7, `test_no_secret_in_output`.
5. **The next import tripping on an `ocp/...` repository.** Task 3, every test. The live proof is Task 11, step 8.
6. **A re-run after a failure between publishing and the marker.** Task 7, `test_rerun_keeps_published_files`.
7. **A CatalogSource that names the wrong catalog tag, or a tag whose bytes are not the rebuilt catalog.** The tag is content-derived, so a right tag never moves. Task 5, `test_catalogsource_tag_must_be_the_rebuilt_tag`. Task 7, `test_catalog_tag_that_answers_with_other_bytes_fails`.
8. **A log that names a host outside the registry.** Task 6, `test_run_mirror_foreign_host_is_foreign_host`. Task 7, `test_foreign_host_in_the_dry_log_refuses`, `test_foreign_host_in_the_real_log_puts_tags_back` and `test_foreign_host_in_a_rerun_log_fails`.
9. **A work folder left by a crash.** Task 7, `test_a_stale_work_folder_is_cleared`.

## File structure

- `lab/import-station/Containerfile`: oc-mirror 4.22.22, and the two new files in `COPY` (Task 5 adds one, Task 6 the other). `lab/inventory/group_vars/all.yml`: the `inputs` list, and the new `import_tools` pin.
- `lab/import-station/ocp_check.py` (new): the pure checks, the log rule `foreign_hosts`, and a small CLI.
- `lab/import-station/ocp_load.py` (new): the run, in the container.
- `lab/import-station/store.py`: `get_raw`, `read_raw`, `authfile`, `inspect_raw`, and the `ocp/` guard in `tags`. `lab/import-station/import_bundle.py`: the reserved id `ocp`.
- `lab/import-station/tests/`: `test_ocp_image.py`, `test_ocp_import_guard.py`, `test_ocp_store.py`, `test_ocp_check.py`, `test_ocp_load.py`, `test_ocp_wrapper.sh`, `test_ocp_vars.py`, `test_ocp_play.py`, `ocphelp.py`, and `fixtures/ocp/`. `fakes.py` grows the fake store's new methods.
- `lab/playbooks/templates/ocp-load.sh.j2` (new), `lab/playbooks/import_station.yml`, `lab/inventory/group_vars/target_stores.yml`, `lab/playbooks/ocp_load_checks.yml` (new).
- Docs: `docs/as-built/09-pilots-and-gate-1.md`, `docs/runbooks/load-openshift-content.md` (new), `lab/README.md`, `lab/import-station/README.md`, `cross-enclave-architecture.md`.

---

## Task 1: The spike (controller, live)

**Files:** create `lab/import-station/tests/fixtures/ocp/` (below). The spike's script and logs stay in the scratchpad.

**Gate.** The owner has said go. The clock is clear of every window above. No import is running. The newest imported bundle is the spike's bundle (it ran on `target-a-2026.11-4`, imported 2026-11-30 at 13:44 UTC). `sudo podman ps` lists only the `nexus` and `caddy-nexus` quadlets, which always run, and any other container means stop.

- [ ] **Step 1: Run the spike.** Follow the spec's "The spike", steps 1 to 11, on tgta-import01. The tool is a throwaway `release-tools` container. Read its reference from `lab/inventory/group_vars/all.yml` (`bootstrap_built_images.release_tools`) and never type it. Write the steps as a script in the scratchpad, convert it to LF, `scp` it, check its sha256, and run it. Use the `spike-f8s5/` prefix for the real run. Sample `MemAvailable` and the cgroup's `memory.peak` every second.
- [ ] **Step 2: Judge the GO checks.** Write a one-line PASS or FAIL for each of the spec's eight GO checks, with the number behind it. On any NO-GO, stop, and report to the owner with the spec's follow-up. Do not start Task 2.
- [ ] **Step 3: Clean up,** after the owner's yes: delete each `spike-f8s5/...` component by id, then the work folder. Check that `ocp/` holds nothing.
- [ ] **Step 4: Save the fixtures** into `lab/import-station/tests/fixtures/ocp/`. Check each for secrets first. The files are:
  - `mapping.txt` (the dry run's), `images.txt`, `isc.yaml`;
  - `cluster-resources/` (every file oc-mirror wrote, as written);
  - `catalog.json`, whole. The spike's catalog held one package only, so there was nothing to cut. The test that proves other packages are ignored adds an entry in code (Task 5);
  - `bundle-manifest.json`, cut to `bundle`, `tools` and the OpenShift entry with its `ocp` object and files;
  - `BUNDLE-MANIFEST`, cut to the lines of the `ocp/` files and `bundle-manifest.json`, with real hashes;
  - `FACTS.yaml`, with these keys: `mapping_path` and `catalog_json_glob` (both relative to `src/working-dir`), `catalogsource_ref` (`tag` or `digest`), `rebuilt_catalog_tag` (when a tag), `cluster_files` (the names), `tools_oc_mirror` (the manifest's value), `memory_peak_mb`, `memory_cap_mb` (peak plus 300, rounded up), `mirror_seconds`, `restore_tag_ok` (true).
- [ ] **Step 5: Commit** the fixtures, with the spike's one-paragraph result in the message body. The message is `test(import): keep the spike's oc-mirror files as fixtures (#176)`.
- [ ] **Step 6: Comment on issue #176** with the GO result and the numbers. Use `gh issue comment 176 --body-file <file>`.

**Verify:** all eight GO checks read PASS, and `ocp/` is empty again.

---

## Task 2: The test runner, and oc-mirror in the image

**Files:**
- Create: `.superpowers/sdd/2026-11-30-p1-f8-s5-openshift-serve/run-tests.sh` (git-excluded).
- Modify: `lab/import-station/Containerfile`.
- Test: `lab/import-station/tests/test_ocp_image.py`.

**Interfaces:**
- Produces: the runner, `run-tests.sh [import|wrapper|all]`. Env: `WT` (the worktree), `PXE_IP`, `IMP` (the `import-tools` image tag), `PATTERN` (a unittest file pattern), `VERBOSE`.

- [ ] **Step 1: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-174-p1-f8-s2-podman-pilot/.superpowers/sdd/2026-11-30-p1-f8-s2-podman-pilot/run-tests.sh` if it exists. Otherwise write it from this description.
  - It tars `lab/import-station`, `lab/playbooks`, `lab/inventory`, `lab/seed` and `catalog` to a fresh `~/p1-f8-s5-test-<pid>-<n>` folder on the PXE VM over ssh. It removes the folder on exit.
  - `import` runs `python3 -m unittest discover -s tests` in `/t/lab/import-station`, in `$IMP`, with `--network none`.
  - `wrapper` runs `bash tests/test_wrapper.sh` and `bash tests/test_ocp_wrapper.sh` the same way.
  - `$IMP` defaults to the local tag in the `import_tools` pin's comment in `all.yml` (`inputs-<hash>`) under `10.77.0.10:5000/bootstrap/import-tools`.
  Run `bash <runner> all`. Expected: the station's existing tests pass.
- [ ] **Step 2: Write the failing test.** `tests/test_ocp_image.py`:
  - `test_oc_mirror_pin_matches_the_catalog_entry`: the Containerfile's `OC_MIRROR_VERSION` equals the version in the `source.url` of `catalog/entries/oc-mirror-client.yaml`, and `OC_MIRROR_SHA256` equals its `verification.sha256`.
  - `test_release_file_is_written`: the Containerfile writes `/usr/local/share/oc-mirror/release` with `release=` and `tarball_sha256=` lines.
  - The copy list is not tested here. `test_copies.ImageInputsTests` already ties the `COPY` line to the `inputs` list, and a second test would only repeat it.
- [ ] **Step 3: Run it to see it fail.** `PATTERN=test_ocp_image.py bash <runner> import`. Expected: both tests FAIL.
- [ ] **Step 4: Check what the oc-mirror block needs.** The block runs `curl`, `tar` and `sha256sum`. Run `command -v curl tar sha256sum gzip` in the current pinned `import-tools` image on the PXE VM (`podman run --rm --network none --entrypoint sh <$IMP> -c '...'`). Record which are missing. Add each missing one to the `dnf install` line, and say why in the header comment. Do not guess the package names. If `curl` is missing, look at how `release-tools` gets it, because the base image may carry `curl-minimal`, which conflicts with `curl`.
- [ ] **Step 5: Edit the Containerfile.** Copy the oc-mirror block from `lab/images/release-tools/Containerfile`, which is the `ARG`s, the `RUN` that downloads, checks, unpacks and writes the release file, and its comment. Add a header line saying why `import-tools` carries oc-mirror: `ocp-load` runs disk-to-mirror on target A. Do not touch the `COPY` line here. Task 5 adds `ocp_check.py` and Task 6 adds `ocp_load.py`, each to the `COPY` line and the `inputs` list together.
- [ ] **Step 6: Run the test again.** Expected: PASS.
- [ ] **Step 7: Build it once on the PXE VM.** This is an early check, so a missing tool shows now and not in Task 10. From a fresh lab copy, run `podman build -t localhost/import-tools:s5-check lab/import-station`. Do not push it and do not pin it. Then run `podman run --rm --network none localhost/import-tools:s5-check oc-mirror --v2 version`. Expected: the build ends with no error, and a version line prints.
- [ ] **Step 8: Commit.** `feat(import): add oc-mirror 4.22.22 to import-tools (#176)`.

**Verify:** `bash <runner> all` passes, and the local build in Step 7 works. Task 10 builds and pins the real image.

---

## Task 3: The import-side guard for `ocp/...`

**Files:**
- Modify: `lab/import-station/store.py` (`Store.tags`), `lab/import-station/import_bundle.py` (`_catalog`).
- Test: `lab/import-station/tests/test_ocp_import_guard.py`.

**Interfaces:**
- Consumes: `fakes.FakeNexus` (its `components` list), `runhelp.RunCase`.
- Produces: the behavior in spec section 7. `Store.tags(repo)` skips a component with no manifest asset when `repo.startswith("ocp/")`. Other repos still raise `StoreError`. `_catalog("ocp", where)` raises `BundleError("BAD_MANIFEST", ...)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_tags_skips_a_manifestless_component_in_an_ocp_repo`: a `Store` over a `FakeNexus` with two components named `ocp/redhat/redhat-operator-index`, one with a manifest asset and one with only a blob asset. `tags` returns only the first.
  - `test_tags_still_raises_for_other_repos`: the same shape under `almalinux-bootc-10.3` raises `StoreError` with "no manifest asset".
  - `test_tags_reads_digest_and_sig_versions_in_an_ocp_repo`: components whose versions are `sha256:<hex>` and `sha256-<hex>.sig` come back as tags with their digests.
  - `test_snapshot_through_the_real_store_skips_a_manifestless_ocp_component`: build a `store.Store` over a `FakeNexus` that holds a manifestless component in an `ocp/...` repo. Run `ib.snapshot(store, <alias path>)`. It returns, and its `docker` map holds no tag for that component. This is the proof of the guard at the import's own call. The import-level tests below run on `FakeStore`, which never calls `Store.tags`, so they cannot prove it.
  - `test_import_leaves_ocp_repos_alone`: with `RunCase`, seed three `ocp/...` repos through `seed_image` (a tag, a digest version, a `.sig` tag). Run `main` on a good bundle. The record says `imported`. The three repos' tags and digests are the same afterwards.
  - `test_a_failed_import_rolls_back_with_ocp_repos_present`: the same seeds, with a closure failure. The record says `failed`, and the rollback compare passes.
  - `test_catalog_id_ocp_is_reserved`: `ib._catalog("ocp", "test")` raises `BundleError` with code `BAD_MANIFEST`. `ib._catalog("ocp-operators", "test")` returns the id.
- [ ] **Step 2: Run them.** `PATTERN=test_ocp_import_guard.py bash <runner> import`. Expected: the first, the snapshot test and the reserved-id test FAIL. `test_tags_still_raises_for_other_repos` and the digest-and-sig test already PASS, because `Store.tags` handles both today. The two `RunCase` tests PASS too, because `FakeStore` skips `Store.tags`. They stay as characterization tests.
- [ ] **Step 3: Implement the guard** in `Store.tags`: the manifest-less branch continues instead of raising when the repo name starts with `ocp/`. Add a comment saying why: the import never writes there, so the component isn't its own, and one odd component must not stop every import.
- [ ] **Step 4: Implement the reserved id** in `import_bundle._catalog`, with a comment pointing to spec section 2.
- [ ] **Step 5: Run the whole suite.** `bash <runner> all`. Expected: PASS, with the older tests unchanged.
- [ ] **Step 6: Commit.** `fix(import): the snapshot tolerates ocp/ repos, and ocp is a reserved catalog id (#176)`.

---

## Task 4: The store client: streamed download, auth file, raw inspect

**Files:**
- Modify: `lab/import-station/store.py`, `lab/import-station/tests/fakes.py`.
- Test: `lab/import-station/tests/test_ocp_store.py`.

**Interfaces:**
- Produces on `store.Store`:
  - `get_raw(self, path: str, dest: str) -> str`. It reads `<url>/repository/raw-hosted/<path>` in 1 MiB chunks into `dest`, which is created with `O_EXCL` and mode 0600. It returns the SHA-256 hex of the bytes written. On any fault it removes `dest` and raises `StoreError`. A 404 has `status=404`. `O_EXCL` stays, because a file that already exists is a stale folder. `ocp_load.main` clears that folder first (Task 7).
  - `read_raw(self, path: str) -> bytes`. A small file, read in memory, through `_call`. `ocp_load` uses it for `BUNDLE-MANIFEST`, `bundle-manifest.json`, `isc.yaml` and `images.txt`.
  - `authfile(self) -> str`. It makes a private folder under `scratch_dir` (mode 0700), writes `auth.json` there (mode 0600, the registry as its key), and returns the file's path. The caller removes `os.path.dirname(path)`.
  - `inspect_raw(self, repo: str, digest: str | None = None, ref: str | None = None) -> str`. Give exactly one of `digest` and `ref`, else `ValueError`. With `digest`, it runs `skopeo inspect --raw --no-creds --cert-dir <ca_dir> docker://<registry>/<repo>@<digest>`. With `ref` (a tag), the reference is `docker://<registry>/<repo>:<ref>`. It runs through `self._run`, with bytes captured. It returns `"sha256:" + hex` of the stdout bytes. A non-zero exit raises `StoreError` with the cleaned first 200 characters of stderr. The rebuilt catalog's tag is content-derived, so the caller can check a tag by hashing what it returns.
- Produces on `fakes.FakeStore`:
  - A `files` dict (`path -> bytes`), and `raw_manifests` (`(repo, digest_or_tag) -> bytes`).
  - `raw_hashes` (`(repo, digest_or_tag) -> "sha256:<hex>"`). When a key is here, `inspect_raw` returns it as given. No bytes a test could write hash to the fixture digests. So a test uses this to say "this reference answers with the right hash" or "with the wrong one".
  - The same four methods. `get_raw` and `read_raw` read `files`. `authfile` makes a real private file in a temp folder. `inspect_raw` returns `raw_hashes` for the key, else the hash of `raw_manifests` bytes, else raises `StoreError`. It records each call in `inspects`.
  - A `raw_calls` list of `("get_raw" or "read_raw", path)`, so a test can see the order of downloads.
- Produces on `fakes.FakeNexus`: a GET for `/repository/raw-hosted/<path>` that answers from `assets`. Its `_Response.read` accepts a size.

- [ ] **Step 1: Write the failing tests** in `test_ocp_store.py`, over `FakeNexus` and a fake `run`:
  - `test_get_raw_streams_and_hashes`: a 3 MiB asset comes back identical, the returned hash equals `hashlib.sha256(body)`, and `dest` has mode 0600.
  - `test_get_raw_404_removes_dest_and_raises`: `StoreError.status == 404`, and no file is left.
  - `test_get_raw_refuses_an_existing_dest`: an existing path raises `StoreError`, and the file is untouched.
  - `test_read_raw_returns_bytes`.
  - `test_authfile_modes_and_content`: the folder is 0700 and the file 0600. The JSON has `auths[registry]["auth"]`, which decodes to `import:<password>`. The path is under `scratch_dir`.
  - `test_inspect_raw_argv`: the argv holds `--raw`, `--no-creds` and `--cert-dir <ca_dir>`. It holds the reference `docker://<registry>/<repo>@<digest>`. It holds no `--authfile`, and no password anywhere.
  - `test_inspect_raw_by_tag_argv`: with `ref="sha256-<hex>"`, the reference is `docker://<registry>/<repo>:sha256-<hex>`, with no `@`.
  - `test_inspect_raw_needs_exactly_one_of_digest_and_ref`: both, and neither, raise `ValueError`.
  - `test_inspect_raw_returns_the_hash_of_stdout`: the fake `run` prints known bytes, and the hash matches.
  - `test_inspect_raw_failure_message_has_no_password`: stderr holds the password. The `StoreError` text does not.
  - `test_fake_store_inspect_raw_prefers_raw_hashes`: a `raw_hashes` entry wins over `raw_manifests` bytes. A key in neither raises `StoreError`.
- [ ] **Step 2: Run them.** Expected: FAIL (`AttributeError`).
- [ ] **Step 3: Implement** the four methods and the fakes. Reuse `_private_dir`, `_authfile`, `_call` and `clean`. Stream with the same `self._urlopen(req, context=self._context(), timeout=TIMEOUT)` call that `_call` uses.
- [ ] **Step 4: Run the whole suite.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat(import): store client reads raw files in a stream and inspects manifests (#176)`.

---

## Task 5: `ocp_check.py`: the pure checks

**Files:**
- Create: `lab/import-station/ocp_check.py`, `lab/import-station/tests/ocphelp.py`.
- Modify: `lab/import-station/Containerfile` (`COPY` line), `lab/inventory/group_vars/all.yml` (`inputs`): add `ocp_check.py` to both.
- Test: `lab/import-station/tests/test_ocp_check.py`.

**Interfaces:**
- Produces in `ocphelp.py`:
  - `fixture_path(name) -> str`, `facts() -> dict` (from `FACTS.yaml`).
  - `unspike(text: str) -> str`: rewrites `spike-f8s5/` to `ocp/`. It is the one place that rule lives. The fixtures keep the spike's prefix, and the file contents, the mapping and the fake mirror's output all carry it.
  - `fixture_text(name) -> str`: the file's text through `unspike`.
  - `cluster_dir(testcase) -> str`: a temp copy of `fixtures/ocp/cluster-resources/`, with every file's contents passed through `unspike`.
- Produces in `ocp_check.py` (no network, no subprocess; standard library and PyYAML):
  - `class OcpError(Exception)` with `code: str` and `message: str`, built as `OcpError(code, message)`.
  - `REGISTRY_PREFIX = "ocp"`. A vendor path `p` maps to `<registry>/ocp/p`.
  - `SOURCES`, `LOCAL_HOSTS`, `HOST_RE` and `foreign_hosts(log: bytes, allowed: str) -> set[str]`: local copies of the same names in `lab/seed/release/bin/ocp_archive.py`, with the same behavior. The image cannot import that file, because it imports `ocp_copied` and `registry`. A skip-guarded parity test keeps the copy honest (Step 1). `allowed` is the registry's `host:port`.
  - `IMAGE_RE`: `(?<![A-Za-z0-9._-])(?:(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+(?::[0-9]+)?|[A-Za-z0-9-]+:[0-9]+|\[[0-9A-Fa-f:]+\](?::[0-9]+)?)/[A-Za-z0-9._/-]+(?:[:@][A-Za-z0-9._:-]+)?`. It finds a host, a `/`, a path, and an optional `:tag` or `@digest`. The host is a dotted name with an optional port, a single label with a port, or a bracketed IPv6 address. Why: `localhost:5000/x` and `[::1]:5000/x` are pullable, and the first form missed them. The implicit docker.io form (`evil/x:tag`) stays out, because it would flag ordinary `a/b` text. It matches `config.openshift.io/v1` too, so the wide net skips `apiVersion` and `kind` by field name, not by pattern.
  - `parse_sums(text: str) -> dict[str, str]`: `BUNDLE-MANIFEST` lines (`<64 hex>  <path>`) to `{path: sha}`. A bad line raises `OcpError("OCP_HASH_MISMATCH", ...)`.
  - `bundle_facts(manifest_json: str, catalog: str, sums: dict[str, str]) -> dict`: for the entry whose `catalog` equals the argument, returns:
    - `oc_mirror` (from `tools`), `pinned` (`ocp.catalog_digest`), `rebuilt` (`ocp.rebuilt_catalog_digest`) and `image_count` (`ocp.image_count`).
    - `tars`: a list of `(bundle_path, size)` for every file in the entry matching `mirror_[0-9]+\.tar`, and `tar_size`, their sum.
    - `side`: `{"isc.yaml": path, "images.txt": path}`. The entry lists only the tars, because `ocp_archive.build` returns only archives. The two side files sit in the same folder as the tars and are named only in `BUNDLE-MANIFEST`, so each path is the tars' folder plus the name. Tars in two folders, or no tar, is `OCP_PLAN_MISMATCH`.
    - `hashes`: `{bundle_path: sha}` for every tar and both side files, taken from `sums` only. A path with no line in `sums` raises `OCP_HASH_MISMATCH`.
    - A missing key raises `OcpError("OCP_PLAN_MISMATCH", ...)`.
  - `store_path(bundle: str, bundle_path: str) -> str`: where the import put a file in `raw-hosted`, which is `ocp/<bundle>/<rest>` for `ocp/<rest>`. A path not under `ocp/` raises `OCP_PLAN_MISMATCH`.
  - `check_tool(release_text: str, wanted: str) -> dict`: parses the release file into `{"release", "tarball_sha256"}`. The release must equal `wanted`, else `OCP_VERSION_MISMATCH`. An unreadable file is the same code.
  - `read_images(text: str) -> list[tuple[str, str, str]]`: `(host, path, digest)` for each non-blank line `<host>/<path>@sha256:<64 hex>`. The host stays, because the IDMS sources name it. A bad line raises `OCP_PLAN_MISMATCH`.
  - `catalog_path(images, pinned: str) -> str`: the path of the one entry whose digest equals `pinned`. No match, or more than one, raises `OCP_PLAN_MISMATCH`.
  - `catalog_tag(rebuilt: str) -> str`: `"sha256-"` plus the hex of `rebuilt`. oc-mirror derives the rebuilt catalog's tag from its content, so the tag never moves.
  - `expected_images(images, pinned: str, rebuilt: str) -> set[tuple[str, str]]`: the `(path, digest)` set, with the one pair whose digest equals `pinned` swapped for the same path at `rebuilt`. It uses `catalog_path`.
  - `check_mapping(mapping_text: str, expected, registry: str, rebuilt: str) -> None`: each line is `docker://<source>=docker://<dest>`.
    - Every dest starts with `docker://<registry>/ocp/`, and its path equals the source's path. The source host must be one of `LOCAL_HOSTS` (oc-mirror's own cache).
    - For an image that is not the catalog, the source tag is `sha256-<hex>`. Turn it into the digest `sha256:<hex>`, and the dest tag must equal the source tag.
    - For the catalog (the `expected` pair whose digest is `rebuilt`), the source tag is a 32-hex string that means nothing. Compare the path only, and require the dest tag to equal `catalog_tag(rebuilt)`.
    - The set of `(path, digest)` pairs, with the catalog at `rebuilt`, must equal `expected`. Any difference is `OCP_PLAN_MISMATCH`, naming up to three differences.
  - `@dataclass ClusterReport`: `files: list[str]` (file names), `mirrors: dict[str, list[str]]` (IDMS source to mirrors), `tag_mirrors: dict[str, list[str]]` (ITMS source to mirrors, kept apart from the IDMS ones), and `catalog_tags: list[tuple[str, str]]` (repository path under the registry, and tag, of each CatalogSource or ClusterCatalog ref that names a tag).
  - `check_cluster_files(folder: str, registry: str, images, pinned: str, rebuilt: str) -> ClusterReport`: the spec's section 3 rules.
    - Read each file with `yaml.safe_load_all`. The IDMS file holds several documents, and every one is checked. An empty document is skipped. Report files by name, not by document.
    - Foreign mirrors, bad sources, unknown files or kinds and wide-net strings are `OCP_FOREIGN_MIRROR`. The message names the file and the field.
    - A `source` is `<host>/<prefix>`. It is valid when `<host>` is a host in `images` and `<prefix>` ends at a path-segment boundary of that entry's path. `registry.redhat.io/compliance` is valid for `compliance/openshift-file-integrity-operator-bundle`. `registry.redhat.io/compl` is not. A full repository path is a prefix too.
    - The wide net runs `IMAGE_RE` over every string in every document, except the values of `apiVersion` and `kind`. A match must be a mirror under `<registry>/ocp/`, or a valid source, or a catalog ref, and its path may have no empty, `.` or `..` segment. Mapping keys are scanned too. A value type the scan can't read (`!!binary`, `!!set`, `!!omap`) is `OCP_FOREIGN_MIRROR`. The files must hold at least one IDMS (else `OCP_PLAN_MISMATCH`) and one CatalogSource or ClusterCatalog (else `OCP_CATALOG_MISMATCH`), and a file of empty documents is not counted.
    - A catalog ref is `spec.image` of a CatalogSource and `spec.source.image.ref` of a ClusterCatalog. Its repository must be `<registry>/ocp/<catalog_path(images, pinned)>`. A ref by digest must be `rebuilt`. A ref by tag must be `catalog_tag(rebuilt)`. Any other repository, digest or tag, or a ref under another registry, is `OCP_CATALOG_MISMATCH`.
  - `isc_packages(isc_text: str) -> list[str]` and `isc_additional(isc_text: str) -> list[tuple[str, str]]`.
  - `plan_images(isc_text: str, catalog_json_texts: list[str], images, pinned: str, rebuilt: str) -> list[tuple[str, str]]`: the checked set. It is every `olm.bundle` `image` and `relatedImages[].image` of the ISC's packages, plus the ISC's additional images, plus the catalog's path at `rebuilt`. Each text is a stream of JSON objects, so read it with `json.JSONDecoder.raw_decode`. The glob can match several files, so entries from all of them are joined before the set is built. The set must equal `expected_images(...)`, else `OCP_PLAN_MISMATCH`. Returns the set sorted.
  - `mirror_path(mirrors: dict[str, list[str]], host: str, vendor_path: str, registry: str) -> str`: the repository path under the registry, such as `ocp/compliance/x`. It picks the longest IDMS source `S` where `<host>/<vendor_path>` equals `S` or starts with `S/`. It joins that source's first mirror, without the registry, to the rest of the path. No match raises `OCP_FOREIGN_MIRROR`. It is for images that are not the catalog. The catalog has no IDMS entry, so the caller builds its path as `ocp/<catalog_path>`.
  - `main(argv: list[str] | None = None) -> int`: `python3 -I ocp_check.py cluster-files <folder> <registry> <images.txt> <pinned digest> <rebuilt digest>` prints `OK <n> files` and returns 0, or `<CODE> <message>` and returns 1. The checks playbook uses it.

- [ ] **Step 1: Write `ocphelp.py`** and the failing tests. Read `FACTS.yaml` and the fixtures first. Tests, in `test_ocp_check.py`:
  - `test_unspike_leaves_no_spike_prefix_in_any_fixture_text`: `fixture_text` of the mapping, and every file under `cluster_dir`, hold no `spike-f8s5`.
  - `test_parse_sums_and_bundle_facts`: from the fixtures, the rebuilt digest, pinned digest, tool version, image count, tar path and size are the fixture's values.
  - `test_side_files_are_named_beside_the_tar_and_hashed_from_the_sums`: `side` holds `ocp/ocp-operators/isc.yaml` and `ocp/ocp-operators/images.txt`. Their hashes equal the `BUNDLE-MANIFEST` lines. A `sums` map without one of them raises `OCP_HASH_MISMATCH`.
  - `test_bundle_facts_sums_several_tars`: a manifest with `mirror_000001.tar` and `mirror_000002.tar` lists both, and `tar_size` is their sum.
  - `test_store_path_puts_the_bundle_after_ocp`: the tar's path becomes `ocp/target-a-2026.11-4/ocp-operators/mirror_000001.tar`. It also equals what `import_bundle._store_place` returns for the same path.
  - `test_check_tool_accepts_the_matching_release` and `test_check_tool_mismatch_is_version_mismatch`.
  - `test_check_tool_agrees_with_ocp_promote`: skip-guarded on `lab/seed/vetting/bin/ocp_promote.py`, as `test_copies.py` is. On a good file, a wrong release and an unreadable file, `check_tool` and `ocp_promote.installed_release` agree on the values and on failure. The code names differ, and the test says so.
  - `test_read_images_returns_host_path_digest` and `test_expected_images_swaps_only_the_catalog`: four pairs. `test_expected_images_needs_exactly_one_pinned_match`. `test_catalog_path_and_catalog_tag`.
  - `test_mapping_matches_the_fixture`: the fixture's tag-form sources and the catalog's 32-hex source tag both pass. `test_mapping_with_an_extra_image_fails`, `test_mapping_to_another_registry_fails`, `test_mapping_catalog_dest_tag_must_be_the_rebuilt_one`.
  - `test_cluster_files_pass_on_the_fixture`: no error. The report lists the fixture's three file names, and `catalog_tags` holds the CatalogSource's and the ClusterCatalog's repository and tag.
  - `test_idms_second_document_is_checked`: a foreign mirror placed in the IDMS file's second document gives `OCP_FOREIGN_MIRROR`.
  - `test_foreign_mirror_fails`: an IDMS mirror of `quay.io/x` gives `OCP_FOREIGN_MIRROR`, naming the file.
  - `test_foreign_string_in_unnamed_field_fails`: a `quay.io/x@sha256:...` string in a field the table does not name, such as an annotation, fails.
  - `test_source_prefix_ends_at_a_segment_boundary`: `registry.redhat.io/compliance` passes. `registry.redhat.io/compl`, a source under another host, and a source naming no `images.txt` path fail.
  - `test_image_re_matches_registry_references_only`: it matches `quay.io/x@sha256:<hex>`, `10.77.0.140:5000/ocp/a/b:tag` and `registry.redhat.io/compliance`. It does not match `openshift-marketplace`, `Monday, 30-Nov-26 14:35:02 UTC`, or the fixture's `oc-mirror_version` value.
  - `test_api_version_is_not_an_image`: `config.openshift.io/v1` in `apiVersion` does not trip the wide net, while the same string in an annotation does.
  - `test_unknown_cluster_file_fails`, `test_unknown_kind_fails`, `test_signatures_folder_fails`.
  - `test_catalogsource_by_digest_must_be_the_rebuilt_one`: another digest gives `OCP_CATALOG_MISMATCH`.
  - `test_catalogsource_tag_must_be_the_rebuilt_tag`: a tag other than `sha256-<rebuilt hex>` gives `OCP_CATALOG_MISMATCH`. So does a repository other than the catalog's.
  - `test_catalog_tag_is_returned_for_resolving`: a CatalogSource by tag passes, and `catalog_tags` holds its repo and tag.
  - `test_itms_does_not_feed_mirror_path`: a mirror set by an ITMS appears in `tag_mirrors` and not in `mirrors`.
  - `test_plan_images_equals_images_txt_with_the_rebuilt_catalog`: on the fixtures, four pairs, and the catalog's digest is the rebuilt one.
  - `test_plan_images_extra_related_image_fails`: a related image not in `images.txt` gives `OCP_PLAN_MISMATCH`.
  - `test_plan_images_ignores_other_packages`: the fixture's `catalog.json` holds one package only. The test adds one `olm.bundle` entry of another package, in code, and the result is unchanged.
  - `test_plan_images_joins_several_catalog_files`: the fixture's text split across two texts gives the same set.
  - `test_mirror_path_uses_the_longest_source`: with a source `registry.redhat.io/compliance` and another `registry.redhat.io/compliance/x`, a path under the second takes the second. The rest of the path is kept: `compliance/y` gives `ocp/compliance/y`.
  - `test_foreign_hosts_allows_red_hat_image_names_and_the_cache`: `docker://registry.redhat.io/x` (no port), `docker://127.0.0.1:55000/x` and the registry's own `host:port` give an empty set.
  - `test_foreign_hosts_names_https_red_hat_urls_and_other_hosts`: `https://registry.redhat.io/v2/` and `docker://quay.io/x` are returned.
  - `test_foreign_hosts_agrees_with_ocp_archive`: skip-guarded on `lab/seed/release/bin`. Load `ocp_archive` with that folder on `sys.path`, and skip if the import fails. `HOST_RE.pattern`, `LOCAL_HOSTS` and `SOURCES` are equal, and both functions return the same set for each sample log above.
  - `test_cli_ok_and_error_exit_codes`.
- [ ] **Step 2: Run them.** `PATTERN=test_ocp_check.py bash <runner> import`. Expected: FAIL (`ModuleNotFoundError: ocp_check`).
- [ ] **Step 3: Implement `ocp_check.py`** to the interfaces above. Keep each function small and free of side effects. Add the file to the `COPY` line and the `inputs` list.
- [ ] **Step 4: Run the whole suite,** including `test_ocp_image.py` and `test_copies.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `feat(import): check OpenShift plans and cluster files against the target registry (#176)`.

---

## Task 6: `ocp_load.py`, part 1: the building blocks

**Files:**
- Create: `lab/import-station/ocp_load.py` (no `main` yet).
- Modify: `lab/import-station/Containerfile` (`COPY` line), `lab/inventory/group_vars/all.yml` (`inputs`): add `ocp_load.py` to both. `test_copies.ImageInputsTests` fails the moment a Python file sits in the station and is missing from either, so the file and its two list entries land in the same commit.
- Test: `lab/import-station/tests/test_ocp_load.py`.

**Interfaces:**
- Consumes: `ocp_check.OcpError`, `ocp_check.foreign_hosts`, `store.Store` (or `fakes.FakeStore`), `import_bundle.clean`.
- Produces in `ocp_load.py`:
  - `CATALOG = "ocp-operators"`. Phase 1 has one catalog, so it is fixed here. The code takes no catalog option, and the marker is keyed by bundle alone.
  - `MIRROR_TIMEOUT = 1800`, `CHILD_ENV = ("PATH", "LANG", "LC_ALL")`. `LC_ALL` stays in, as in `ocp_archive.CHILD_ENV`, so the child's locale is the job's.
  - `child_env(base: dict, home: str, cafile: str) -> dict`: the names in `CHILD_ENV` that `base` has, plus `HOME=home` and `SSL_CERT_FILE=cafile`. Nothing else.
  - `mirror_argv(oc_mirror: str, work: str, authfile: str, registry: str, dry_run: bool) -> list[str]`: the spec's command. `-c <work>/isc.yaml`, `--from file://<work>/src`, `--cache-dir <work>/cache`, `--authfile <authfile>`, then `--dry-run` when asked, then `docker://<registry>/ocp`.
  - `redact(text: str, secrets: list[str]) -> str`: every non-empty secret becomes `***`. So does its base64 form, and the value after `Bearer ` and after `"auth": `.
  - `run_mirror(run, argv: list[str], env: dict, secrets: list[str], allowed: str, timeout: int = MIRROR_TIMEOUT) -> str`: runs with `stdin=DEVNULL`, captured text output and the timeout. Returns the combined output.
    - A non-zero exit, a timeout or an `OSError` raises `OcpError("OCP_MIRROR_FAILED", <last 20 lines, redacted, cleaned to 1000 characters>)`.
    - After a zero exit it judges the log with `ocp_check.foreign_hosts(output.encode(), allowed)`, where `allowed` is the registry's `host:port`. A non-empty set raises `OcpError("OCP_FOREIGN_HOST", ...)`, naming up to five hosts. Red Hat's names pass only as `docker://` image names, never as `https://` URLs, because the log names an image's registry and not where the bytes came from. The enclave's missing route out is what keeps the bytes local.
  - `ocp_tags(store) -> dict[str, dict[str, tuple[str, str]]]`: repository to tag to `(component id, digest)`, for repositories whose name starts with `ocp/`.
  - `put_back(store, before: dict, after: dict) -> list[str]`: for a tag in `after` whose digest differs from `before`, calls `store.tag_image(repo, old_digest, tag)`. For a tag in `after` that is not in `before` and whose name does not start with `sha256:` or `sha256-`, calls `store.delete_component(id)`. It never touches a digest-versioned component. It returns the problems as text (an exception from a call becomes one entry), and never raises.
  - `publish(store, bundle: str, catalog: str, folder: str, names: list[str], record: dict) -> list[str]`: for each name, the path is `ocp-cluster/<bundle>/<catalog>/<name>`. An existing asset with the same SHA-256 is kept. A different one raises `OcpError("OCP_PUBLISH_FAILED", ...)`. Otherwise `store.put_raw(path, fileobj, sha)`. A `BundleError` or a `StoreError` becomes `OCP_PUBLISH_FAILED`. Last, `load-record.json` (the record as JSON) goes in the same folder, unless one exists. Returns the paths it wrote or kept. The `record` is the published one, so it holds `image_refs` (see spec section 6).

- [ ] **Step 1: Write the failing tests:**
  - `test_child_env_has_only_the_named_variables`: a base with `REGISTRY_HTTP_ADDR`, `HTTPS_PROXY`, `PATH`, `LANG`, `LC_ALL` and `SECRET` gives exactly `PATH`, `LANG`, `LC_ALL`, `HOME` and `SSL_CERT_FILE`.
  - `test_child_env_agrees_with_ocp_promote`: skip-guarded on `lab/seed/vetting/bin/ocp_promote.py`. For a base with no `TMPDIR`, both functions return the same dict. The test says `ocp_promote` also passes `TMPDIR`, and this one does not.
  - `test_mirror_argv_dry_and_real`: both hold `--v2`, the pieces above in order, and the final `docker://<registry>/ocp`. Only the dry one holds `--dry-run`. Neither holds `--dest-tls-verify`.
  - `test_redact_removes_the_secret_and_its_base64`, `test_redact_removes_bearer_and_auth_values`, `test_redact_ignores_empty_secrets`.
  - `test_run_mirror_returns_output`, `test_run_mirror_nonzero_is_mirror_failed_with_a_redacted_tail`, `test_run_mirror_timeout_is_mirror_failed`.
  - `test_run_mirror_foreign_host_is_foreign_host`: a zero-exit log with `https://registry.redhat.io/v2/` or `docker://quay.io/x` raises `OCP_FOREIGN_HOST`, and the message names the host.
  - `test_run_mirror_allows_red_hat_image_names_the_cache_and_the_registry`: a log with `docker://registry.redhat.io/x`, `docker://127.0.0.1:55000/x` and `docker://<registry>/ocp/x` returns normally.
  - `test_ocp_tags_lists_only_ocp_repos`.
  - `test_put_back_restores_a_moved_tag`: a `FakeStore` with a tag whose digest changed. `tag_image` is called with the old digest.
  - `test_put_back_deletes_a_new_tag_but_never_a_digest_version`: a new `v4.22` tag is deleted by id. A new `sha256:<hex>` component and a new `sha256-<hex>.sig` tag are not touched.
  - `test_put_back_reports_a_failed_restore_and_keeps_going`.
  - `test_publish_writes_files_then_the_record`: the order of `put_raw` calls ends with `load-record.json`.
  - `test_publish_keeps_identical_existing_files` and `test_publish_differing_existing_file_fails`.
  - `test_publish_keeps_an_existing_record`.
  - `test_publish_store_fault_is_publish_failed`: a `StoreError` from `put_raw` gives `OCP_PUBLISH_FAILED`.
- [ ] **Step 2: Run them.** Expected: FAIL (`ModuleNotFoundError: ocp_load`).
- [ ] **Step 3: Implement** the functions to the interfaces. Put the reasons in comments. Say why the environment is trimmed: oc-mirror's cache registry reads `REGISTRY_*`. Say why a digest-versioned component is never deleted: its content is shared. Say why the log is judged by this rule: it is the same as `ocp_archive.foreign_hosts`. Add `ocp_load.py` to the `COPY` line and the `inputs` list.
- [ ] **Step 4: Run the suite.** `PATTERN=test_ocp_load.py bash <runner> import`, then `all`. Expected: PASS, including `test_copies.ImageInputsTests`.
- [ ] **Step 5: Commit.** `feat(import): the building blocks of ocp-load (#176)`.

---

## Task 7: `ocp_load.py`, part 2: `main`

**Files:**
- Modify: `lab/import-station/ocp_load.py`, `lab/import-station/tests/ocphelp.py`, `lab/import-station/tests/test_ocp_load.py`. The `COPY` line and `inputs` list already hold `ocp_load.py`, from Task 6.

**Interfaces:**
- Consumes: Tasks 4 to 6.
- Produces: `main(argv=None, env=None, store=None, run=subprocess.run, now=None, out=None) -> int`.
  - Arguments: `bundle` (it must match `target-a-[0-9]{4}\.[0-9]{2}-[0-9]+`, else a usage error, exit 2). Options: `--source <dir>`, `--state /state`, `--scratch /scratch`, `--ca-dir /ca`, `--store-url` (env `SC_STORE_URL`), `--registry` (env `SC_REGISTRY`), `--user import`, `--password-file` (env `SC_PASSWORD_FILE`, else `/run/secrets/tgta-import-password`), `--oc-mirror /usr/local/bin/oc-mirror`, `--release-file /usr/local/share/oc-mirror/release`. The environment also gives `SC_HOST` and, for tests, `SC_SCRATCH_FREE` (bytes; else `shutil.disk_usage(scratch).free`).
  - The catalog is `ocp_load.CATALOG`. The first draft of this plan had a `--catalog` option. It was dropped, because the wrapper never passed it and the marker is keyed by bundle alone.
  - **The lock has one owner, the wrapper (Task 8).** It holds `.import.lock` for the whole container run. `main` takes no lock and does not look at it. A second `flock` here would block on its own parent.
  - `--source <dir>` replaces any archive file that the folder holds, by file name: a tar, `isc.yaml` or `images.txt`. Everything is still hashed against the store's `BUNDLE-MANIFEST`. It is for tests, such as the bad-archive check. It also skips the `already-loaded` check, so a test can run on a loaded bundle. The runbook says so.
  - Output: progress lines, then one JSON record as the last line. The record has the spec's fields (section 6) and `message`. The published copy adds `image_refs`. Exit 0 for `loaded` and `already-loaded`, 1 otherwise.
  - Paths that FACTS gives are constants in `ocp_load.py`: `MAPPING_PATH = "dry-run/mapping.txt"` and `CATALOG_JSON_GLOB = "operator-catalogs/*/*/filtered-catalogs/*/catalog-config/*/catalog.json"`, both under `<work>/src/working-dir`. A test checks that `MAPPING_PATH` equals FACTS `mapping_path`, and that the glob matches the shape of FACTS `catalog_json_glob`.
  - Steps, in order, as the spec's diagram:
    1. **Marker check.** No import marker gives `OCP_NOT_IMPORTED`. An `ocp-loaded` marker gives `already-loaded`, unless `--source` is given. Neither writes anything.
    2. **Clear a stale work folder.** Remove `<scratch>/ocp-load/<bundle>` if it exists, then make it. A crash can leave one behind, and `get_raw` refuses to write over an existing file. The wrapper's lock means no other run uses it.
    3. **Read the manifests.** `read_raw` for `bundles/<bundle>/BUNDLE-MANIFEST` and `bundles/<bundle>/bundle-manifest.json`. Hash the second against its `BUNDLE-MANIFEST` line.
    4. **Facts, tool, space.** `bundle_facts`, then `check_tool`, then free space of at least 2.2 times `tar_size`.
    5. **Download and hash, small files first.** `isc.yaml` and `images.txt` come first, by `read_raw` at `store_path(...)`, each hashed against `facts["hashes"]`. Then each tar goes into `<work>/src/` with `get_raw`, hashed the same way. A bad small file stops the run before the 5 GB tar is fetched. A 404 on a file the manifest names is `OCP_HASH_MISMATCH`. The side files hash against `BUNDLE-MANIFEST` only, because the bundle's entry does not list them.
    6. **Journal.** `ocp_tags` before the push, written to `<state>/ocp-runs/<bundle>-<time>.json`. The folder is mode 0700 and the file 0600, because a folder needs the execute bit to be entered.
    7. **Dry run.** `run_mirror` on `mirror_argv(..., dry_run=True)`, which judges the log for foreign hosts. Then `check_mapping(<mapping>, expected_images(...), registry, rebuilt)`. Nothing is pushed yet, so a failure here is a refusal.
    8. **Real run.** From here on a failure is `failed`, and `put_back` runs. `run_mirror` judges this log too.
    9. **Cluster files.** `check_cluster_files(<work>/src/working-dir/cluster-resources, registry, images, pinned, rebuilt)`.
    10. **The rebuilt catalog.** Inspect it directly, not through the IDMS, because the IDMS has no entry for the catalog. `inspect_raw("ocp/<catalog_path>", digest=rebuilt)` must hash to `rebuilt`. `inspect_raw("ocp/<catalog_path>", ref=catalog_tag(rebuilt))` must hash to `rebuilt` too. For each `catalog_tags` entry, `inspect_raw(repo, ref=tag)` must hash to `rebuilt`. A miss is `OCP_CATALOG_MISMATCH`.
    11. **The plan.** `plan_images` over every file that `CATALOG_JSON_GLOB` matches.
    12. **Each other image.** For each pair that is not the catalog, `mirror_path(report.mirrors, host, path, registry)` and then `inspect_raw(<repo>, digest=...)`. The host comes from the matching `read_images` entry. A hash that differs, or a `StoreError`, is `OCP_IMAGE_MISSING`.
    13. **Publish.** `publish(...)` with the cluster files and the record with `image_refs`.
    14. **Marker.** An atomic write of the record to `<state>/ocp-loaded/<bundle>.json`, with `import_bundle._atomic_write`. It already makes the folder, so there is no `makedirs` here.
  - The work folder is removed at the end in every case. After a failure that follows the first push, `put_back` runs, and a non-empty problem list turns the code into `OCP_ROLLBACK_INCOMPLETE`.
  - **Which code, by cause.**
    - Before the real run: a `StoreError` from a read, or any other unexpected exception, is a refusal with the import's own `STORE_DOWN`. The message names the exception type only, as `import_bundle` does.
    - From the real run on: an unexpected exception is `OCP_MIRROR_FAILED`.
    - A `StoreError` inside a named step takes that step's code: `OCP_IMAGE_MISSING` for an image, `OCP_CATALOG_MISMATCH` for the catalog, `OCP_PUBLISH_FAILED` for a publish.
    - `OCP_PLAN_MISMATCH` means the plan differs from `images.txt` and nothing else.
  - The auth file comes from `store.authfile()` and its folder is removed in a `finally`. The secrets passed to `redact` are the password, and the `auth` value in the file.

- [ ] **Step 1: Extend `ocphelp.py`.**
  - `FakeMirror`: a fake `run`. On `--dry-run` it writes the fixture `mapping.txt` to `MAPPING_PATH` under `<src>/working-dir`. Otherwise it writes `cluster-resources/` and a `catalog.json` at a path that matches `CATALOG_JSON_GLOB`, as `FACTS` says. Every text goes through `unspike`. It records each argv in `calls`. It can be told to fail, to write a changed file, or to print a given log.
  - `OcpCase`: a base test case with a state folder, a scratch folder, and a `FakeStore` seeded from the fixtures. The fixture hashes cannot be used as they stand. The committed `bundle-manifest.json` is a cut file, so its `BUNDLE-MANIFEST` line is the hash of the full file. The 5 GB tar is not kept. So `OcpCase` builds a tiny tar, then rewrites the tar's `BUNDLE-MANIFEST` line and its manifest row (`sha256`, `size`), and the line for `bundle-manifest.json` itself. It sets `SC_SCRATCH_FREE`.
  - The seeds: `bundles/<bundle>/BUNDLE-MANIFEST`, `bundles/<bundle>/bundle-manifest.json`, and under `ocp/<bundle>/ocp-operators/` the tiny tar, `isc.yaml` and `images.txt`. Each good reference gets a `raw_hashes` entry: the catalog by digest and by tag, and each other image at its mirror path. Add an `imported` marker.
  - `run_main(**kw)`, which returns `(exit code, record, output text)`.
- [ ] **Step 2: Write the failing tests** (each uses `OcpCase`; the store's `writes` list, `raw_calls` and the fake's `calls` show what happened):
  - `test_loaded_record`: result `loaded`. `images` is the integer in the fixture manifest's `ocp.image_count`. Both catalog digests, the cluster file names from FACTS, and the marker are there. The journal record has no `image_refs`. The published `load-record.json` has them, and their count equals `images`.
  - `test_order_of_steps`: the small files are read before the tar. The dry run comes before the real run. The inspects come after the real run. The record file is written last before the marker. No `put_raw` happens before every check passed.
  - `test_refused_without_import_marker`: `OCP_NOT_IMPORTED`, the fake `run` never called, no store write.
  - `test_already_loaded_changes_nothing`, and `test_source_skips_the_already_loaded_check`.
  - `test_side_files_come_from_the_bundle_manifest_paths`: the run passes with a manifest entry that lists only the tar. `isc.yaml` and `images.txt` are read from `ocp/<bundle>/ocp-operators/`.
  - `test_side_file_hash_comes_from_the_sums_only`: a wrong line for `images.txt` in `BUNDLE-MANIFEST` gives `OCP_HASH_MISMATCH`. A missing line does too.
  - `test_hash_mismatch_runs_no_mirror`: one changed byte in `isc.yaml` via `--source` gives `OCP_HASH_MISMATCH`, `run` never called, no store write.
  - `test_a_bad_small_file_stops_before_the_tar_is_fetched`: with that same change, `raw_calls` holds no `get_raw` of the tar.
  - `test_several_tars_are_downloaded_and_hashed`: a manifest with two tars gets both fetched and checked. A bad second tar gives `OCP_HASH_MISMATCH`.
  - `test_version_mismatch_refuses`, `test_no_space_refuses` (`SC_SCRATCH_FREE` below 2.2 times the tar).
  - `test_plan_mismatch_after_the_dry_run_pushes_nothing`: a dry run mapping with an extra image. The real run is never called.
  - `test_foreign_host_in_the_dry_log_refuses`: the dry run's log names `https://registry.redhat.io/v2/`. The result is `refused` with `OCP_FOREIGN_HOST`, the real run is never called, and no store write happens.
  - `test_foreign_host_in_the_real_log_puts_tags_back`: the real run's log names `docker://quay.io/x`. The result is `failed` with `OCP_FOREIGN_HOST`, a moved tag is restored, nothing is published, and there is no marker.
  - `test_foreign_host_in_a_rerun_log_fails`: after a failed run, a second run whose log names a foreign host fails the same way. It does not skip the judging.
  - `test_red_hat_image_names_in_the_log_pass`: `docker://registry.redhat.io/x` in both logs is fine.
  - `test_mirror_failure_puts_tags_back`: the fake fails the real run after a tag moved and a new tag appeared. The result is `failed` with `OCP_MIRROR_FAILED`. The moved tag is restored. The new tag is deleted. Nothing is published and there is no marker.
  - `test_foreign_mirror_publishes_nothing`: a changed IDMS gives `OCP_FOREIGN_MIRROR`.
  - `test_the_catalog_is_inspected_directly`: the run passes although the IDMS has no entry for the catalog. The catalog is inspected at `ocp/redhat/redhat-operator-index`, by digest and by tag. `mirror_path` is not called for it.
  - `test_missing_catalog_is_catalog_mismatch`, `test_image_missing`.
  - `test_catalog_tag_that_answers_with_other_bytes_fails`: the `raw_hashes` entry for the tag holds another digest. The result is `OCP_CATALOG_MISMATCH`.
  - `test_catalogsource_with_another_tag_fails`: a CatalogSource tag other than `sha256-<rebuilt hex>` gives `OCP_CATALOG_MISMATCH`. `test_catalog_tag_resolving_to_the_rebuilt_digest_passes`.
  - `test_rerun_keeps_published_files`: after a run that failed once the marker was missing, the second run publishes nothing twice, and ends `loaded`.
  - `test_a_stale_work_folder_is_cleared`: a folder with a file in it, left at `<scratch>/ocp-load/<bundle>`, does not stop the run.
  - `test_store_fault_before_the_push_is_store_down`: a `StoreError` from `read_raw` gives `refused` with `STORE_DOWN`, and no store write.
  - `test_404_on_a_manifest_file_is_hash_mismatch`.
  - `test_unexpected_fault_after_the_push_is_mirror_failed_and_puts_back`.
  - `test_publish_failure_is_publish_failed`.
  - `test_rollback_incomplete_when_a_restore_fails`.
  - `test_no_secret_in_output`: the fake mirror fails with stderr that holds the password and its base64. The password appears in no output line, record, journal file or exception text.
  - `test_one_record_line_for_every_result`: pass and each refusal and failure give one JSON line, the last.
  - `test_journal_folder_and_file_modes`: `ocp-runs` is 0700 and the journal file 0600.
  - `test_work_folder_removed_after_pass_and_after_failure`, and `test_auth_folder_removed`.
  - `test_main_never_takes_the_lock`: the source of `ocp_load.py` holds no `flock`, `lockf` or `fcntl`.
  - `test_the_two_fixed_paths_match_the_facts`: `MAPPING_PATH` equals FACTS `mapping_path`, and `CATALOG_JSON_GLOB` matches the shape of FACTS `catalog_json_glob`.
- [ ] **Step 3: Run them.** Expected: FAIL (`AttributeError: main`).
- [ ] **Step 4: Implement `main`** to the interface. Mirror the shape of `import_bundle.main`: a `finish(result, err)` helper that prints the one JSON line. Catch `OcpError`, `BundleError` and `StoreError`, and map the rest as the cause list above says.
- [ ] **Step 5: Run the whole suite and the image test.** `bash <runner> all`. Expected: PASS.
- [ ] **Step 6: Commit.** `feat(import): ocp-load loads and checks an imported bundle's OpenShift archive (#176)`.

---

## Task 8: The wrapper and its install

**Files:**
- Create: `lab/playbooks/templates/ocp-load.sh.j2`, `lab/import-station/tests/test_ocp_wrapper.sh`, `lab/import-station/tests/test_ocp_vars.py`.
- Modify: `lab/playbooks/import_station.yml`, `lab/inventory/group_vars/target_stores.yml`.

**Interfaces:**
- Produces in `target_stores.yml`, each with a comment saying why: `ocp_load_wrapper_path: /var/usrlocal/sbin/ocp-load`, `ocp_load_log_tag: sc-ocp-load`, and `ocp_load_memory_mb` (the value of `memory_cap_mb` in `tests/fixtures/ocp/FACTS.yaml`).
- Produces: `ocp-load <bundle> [--source <dir>]`, installed at `ocp_load_wrapper_path`. The template uses only plain `{{ name }}` values, like `import-bundle.sh.j2`, so the test can fill them with `sed`.
  - Exit 2: not root, a missing or odd argument, or a bundle name that fails `^target-a-[0-9]{4}\.[0-9]{2}-[0-9]+$`.
  - It takes `$STATE_DIR/.import.lock` with `flock -n`. This is the only place the lock is taken. `ocp_load.py` takes none (Task 7). If the lock is held, it prints one JSON record with `"result": "refused"` and `"code": "OCP_BUSY"`, sends it to `logger -t sc-ocp-load`, and exits 1.
  - Otherwise it runs `podman run --rm --pull never --network host --memory <ocp_load_memory_mb>m` with `-v $STATE_DIR:/state:Z`, `-v $SCRATCH_DIR:/scratch:Z`, `-v $CA_DIR:/ca:ro,Z`, `--secret $PASSWORD_SECRET`, and `SC_STORE_URL`, `SC_REGISTRY` and `SC_HOST` through `--env`. `--source` adds `-v <realpath>:/source:ro,z` and `--source /source`. The image is `$TOOLS_IMAGE`, and the command is `python3 /opt/import/bin/ocp_load.py <bundle>`. It passes no catalog, because Phase 1 has one and `ocp_load.py` fixes it.
  - The container's last output line goes to `logger -t sc-ocp-load`. The script exits with the container's code.

- [ ] **Step 1: Write `test_ocp_wrapper.sh`** in the style of `tests/test_wrapper.sh`. Its harness (`render`, the stubs and the `setup` folder) is a copy of that file's, and a header comment says so. Sharing it would mean editing a passing test, and the two wrappers need different stubs. It fills the template with `sed`, puts stubs for `podman`, `logger` and `id` on `PATH`, and logs each call. Tests:
  - `test_not_root_exits_2`, `test_missing_bundle_exits_2`, `test_bad_bundle_name_exits_2`.
  - `test_busy_lock_is_refused`: a second process holds the lock. The output's last line has `OCP_BUSY`, `logger` got it, the exit code is 1, and `podman` was never called.
  - `test_podman_arguments`: the call has `--network host`, `--memory`, `--secret`, the three mounts and the image, and no `--source` and no catalog argument.
  - `test_source_adds_a_read_only_mount_and_the_flag`.
  - `test_last_line_goes_to_the_journal_and_the_exit_code_is_passed_on`.
  - `test_the_password_never_appears_in_a_call`.
- [ ] **Step 2: Write `test_ocp_vars.py`.** It links the typed memory value to the spike's number, which nothing did before.
  - `test_memory_cap_matches_the_spike_facts`: `ocp_load_memory_mb` in `target_stores.yml` (load it with `yaml.safe_load`) equals `memory_cap_mb` in `FACTS.yaml`.
  - `test_memory_cap_is_the_peak_plus_300_rounded_up`: `memory_cap_mb` is at least `memory_peak_mb + 300`, and it is a multiple of 100.
- [ ] **Step 3: Run them.** `bash <runner> wrapper`, and `PATTERN=test_ocp_vars.py bash <runner> import`. Expected: the wrapper tests FAIL (no template). The vars tests FAIL (no variable).
- [ ] **Step 4: Write the template,** using `import-bundle.sh.j2` as the model for the header comment, the root check and the lock. Do not mount the media. Do not touch the alias or caddy.
- [ ] **Step 5: Edit `import_station.yml`:** add a task after "The import-bundle command" that installs the template at `{{ ocp_load_wrapper_path }}` (mode 0755, `validate: bash -n %s`). Update its header comment to list the second command. Add the three variables to `target_stores.yml`.
- [ ] **Step 6: Run the wrapper tests.** Expected: PASS. Then, on the PXE VM from a fresh lab copy, run `lab/run-tools.sh ansible-playbook lab/playbooks/import_station.yml --syntax-check`. Expected: no error.
- [ ] **Step 7: Commit.** `feat(import): the ocp-load wrapper shares the import's lock (#176)`.

---

## Task 9: The checks playbook

**Files:**
- Create: `lab/playbooks/ocp_load_checks.yml`, `lab/import-station/tests/test_ocp_play.py`.

**Interfaces:**
- Produces: two plays. Run with `lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml [--tags ...]`. Each check prints PASS or FAIL, and the play fails once at the end with every failure (copy that pattern from `import_station_checks.yml`).
- **Reuse, don't re-derive.** The playbook includes `tasks/import_station_snapshot.yml` for each before-and-after listing of the store, and `tasks/pilot_bundle.yml` for the newest imported bundle (`__store`, `__bundle`). Both exist and are tested. Copies would drift.
- **A read-only task** is one whose name starts with `Read:`. Every `command`, `shell` or `uri` task that only reads is named that way. The playbook's header says so, and `test_reads_have_check_mode_false` relies on it.
- Play 1, hosts `target_stores`, `become: true`. Tags:
  - `setup`: the wrapper exists with mode 0755. The image's release file (read with `podman run --rm --pull never --network none`) equals `tools.oc_mirror` of the newest imported bundle's `bundle-manifest.json`, read from `raw-hosted`.
  - `negative` (AC7): skips with a message if the bundle has a loaded marker. It takes a snapshot of `raw-hosted` and `docker-hosted` with the shared task. It makes a test folder under `/var/tmp` that holds a copy of `isc.yaml` with one byte changed. It runs `ocp-load <bundle> --source <folder>`, with `failed_when: false`. It asserts the last line's `result` is `refused` and `code` is `OCP_HASH_MISMATCH`. It takes a second snapshot and asserts the two are equal. It removes the folder in an `always` block. The small files are hashed before the tar is fetched (Task 7), so this check does not pull the 5 GB archive.
  - `loaded` (AC1 and 2): the newest `sc-ocp-load` journal line has every record field, and `result` of `loaded` or `already-loaded`. Its `images` equals `ocp.image_count` in the bundle's `bundle-manifest.json`, read from `raw-hosted`. The published cluster files, `images.txt` and `load-record.json` are fetched from `raw-hosted`. `python3 -I <playbook_dir>/../import-station/ocp_check.py cluster-files <folder> <registry> <images.txt> <catalog_pinned> <catalog_rebuilt>` runs on the control node against them, with `become: false`, and must print `OK`. The two digests come from the record.
- Play 2, hosts `podman_pilots`, tag `pilot` (AC3). Run it with `--limit tgta-pilot02`, as `pilot_podman_checks.yml` does. It imports `tasks/pilot_bundle.yml`. It reads `load-record.json` anonymously (`uri`, no login, `validate_certs: true`). For each `image_refs` entry it runs `skopeo inspect --raw --no-creds docker://<ref>` and asserts the SHA-256 of the output equals the digest in the reference. The number of entries equals `ocp.image_count`. It also prints plain `skopeo inspect --no-creds` of the bundle image, for the screenshot.
- The store address and registry come from `hostvars[groups['target_stores'][0]]`. No digest and no image count is typed in the file.

- [ ] **Step 1: Write the failing tests** in `test_ocp_play.py`, in the style of `test_checks_play.py`:
  - `test_every_skopeo_command_has_no_creds`.
  - `test_no_digest_is_typed`: no `sha256:` followed by 64 hex characters appears in the file.
  - `test_image_count_is_not_typed`: no assert expression compares `images` or `image_refs | length` to a number.
  - `test_reads_have_check_mode_false`: every task named `Read: ...` has `check_mode: false` and, for commands, `changed_when: false`.
  - `test_negative_compares_the_stores_before_and_after`: the `negative` tag includes `tasks/import_station_snapshot.yml` twice, with two different `__snap_key` values, and an assert that compares them.
  - `test_negative_folder_is_removed_in_always`: a task with `state: absent` on the test folder sits in an `always` block.
  - `test_no_task_prints_a_password`: no `debug` task or `msg` mentions `password` or `auth`.
  - `test_localhost_tasks_do_not_become`: every task with `delegate_to: localhost`, and the `ocp_check.py` run, has `become: false`.
  - `test_the_plays_use_groups_not_host_names`: the two `hosts:` values are `target_stores` and `podman_pilots`. No `tgta-` name appears in a task.
  - `test_the_shared_task_files_are_used`: the file includes `tasks/import_station_snapshot.yml` and `tasks/pilot_bundle.yml`.
- [ ] **Step 2: Run them.** Expected: FAIL (no file).
- [ ] **Step 3: Write the playbook** to the interface, with a header comment that lists the tags, what each writes and the timing rule.
- [ ] **Step 4: Run the tests.** Expected: PASS. Then `lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --syntax-check` on the PXE VM. Expected: no error. The live run is Task 11.
- [ ] **Step 5: Commit.** `feat(lab): checks that ocp-load loaded the bundle and a pilot can resolve every image (#176)`.

---

## Task 10: Build and pin the image (controller)

**Files:** modify `lab/inventory/group_vars/all.yml` (the `import_tools` digest and its comment).

**Gate.** Tasks 2 to 9 are merged into the branch, and `bash <runner> all` passes. The build runs on the PXE VM, not on a vet host. It needs no live window.

- [ ] **Step 1: Build.** From a fresh lab copy on the PXE VM, run `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=import_tools`. It builds the image, pushes it to the lab registry, and stops at the pin assert. Read the new digest and the `inputs-<hash>` tag from its output.
- [ ] **Step 2: Pin it.** Paste the digest into the `import_tools` entry of `all.yml`. Replace its comment with `# inputs-<hash> (P1-F8-S5: oc-mirror 4.22.22 and ocp-load; before: inputs-5d1f184ecb8c ...)`, keeping the older history after it. Run the playbook again. Expected: the pin assert passes.
- [ ] **Step 3: Check the image.** On the PXE VM: `podman run --rm --network none <image> cat /usr/local/share/oc-mirror/release`. Expected: `release=` and `tarball_sha256=` lines. Then `podman run --rm --network none <image> oc-mirror --v2 version`. Expected: a version line for the release. Record the image size.
- [ ] **Step 4: Run all the tests** with `IMP` set to the new tag: `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** the pin on its own. `build(import): pin import-tools with oc-mirror and ocp-load (#176)`.

---

## Task 11: Deploy, load, check (controller, live)

**Gate.** Task 1 was GO. Task 10 is done. The owner has said go. The clock is clear of every window. No import is running on tgta-import01. `sudo podman ps` lists only the `nexus` and `caddy-nexus` quadlets, which always run, and any other container means stop. The lock is free. The newest imported bundle has no `ocp-loaded` marker. That bundle is `target-a-2026.11-4`, imported on 2026-11-30 at 13:44 UTC, unless a newer one has been imported since.

- [ ] **Step 1: Fresh lab copy** on the PXE VM (lab README, step 2). Record `free -m` and `df -h /var` on tgta-import01.
- [ ] **Step 2: Deploy.** `import_station.yml --limit tgta-import01 --check --diff`, then for real, then a second run. Expected: the new image is pulled, `ocp-load` is installed, and the second run shows `changed=0`.
- [ ] **Step 3: Setup and negative checks.** `ocp_load_checks.yml --tags setup`, then `--tags negative`. Expected: all PASS. The bad archive is refused with `OCP_HASH_MISMATCH`, and `raw-hosted` and `docker-hosted` are unchanged.
- [ ] **Step 4: The load.** Start a `MemAvailable` sampler (one line a second to a file under `/var/tmp`). Run `sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load <bundle>`. Expected: the last line has `"result": "loaded"` and an `images` count equal to `ocp.image_count` in the bundle's manifest. Watch the sampler. If `MemAvailable` falls below 800 MB, or Nexus restarts, stop and report. After it ends, run `journalctl -t sc-ocp-load -n 1 -o cat`. Record the run time, the lowest `MemAvailable` and the work folder's peak size.
- [ ] **Step 5: A second run.** Run the same command. Expected: `already-loaded`, and no change in `docker-hosted`.
- [ ] **Step 6: The proof checks.** `ocp_load_checks.yml --tags loaded`, then `--tags pilot --limit tgta-pilot02`. Expected: all PASS, with every image resolved from tgta-pilot02 by digest.
- [ ] **Step 7: Cluster files and the catalog tag.** Read the published IDMS and CatalogSource from `raw-hosted`. The spike saw a tag, `sha256-<rebuilt hex>`, which oc-mirror derives from the catalog's content. Confirm that, and note the catalog digest. Compare with `FACTS.yaml`.
- [ ] **Step 8: The next import still works** (AC8). Run `import_station_checks.yml --tags rollback`, then `--tags record`. Expected: PASS, with `ocp/...` repositories in the store. This is the live proof of Task 3's guard. Bundle -4 was imported before this load, so its import is not the proof. The import of the next bundle repeats it when that bundle's media arrives. Note that in the as-built page.
- [ ] **Step 9: Screenshots.** Capture the Nexus browse view of `docker-hosted` under `ocp/` (the screenshot tool, if it has the site), the IDMS and CatalogSource text, the plain `skopeo inspect` output for the bundle image, and the journal line. Check each for secrets. Save them under the vault's `screenshots/P1-F8-S5/` and add a section to `Screenshots.md`.
- [ ] **Step 10: Hand the numbers to Task 12:** the times, the memory figures, the image count, the disk used and the catalog form.

**If a step fails.** Do not retry in a loop. Read the record's `code`. `ocp-load` puts back moved tags by itself. Report the code and the journal line to the owner. Never delete an image by digest to clean up.

---

## Task 12: Docs

**Files:**
- Modify: `docs/as-built/09-pilots-and-gate-1.md`, `lab/README.md`, `lab/import-station/README.md`, `cross-enclave-architecture.md`.
- Create: `docs/runbooks/load-openshift-content.md`.

- [ ] **Step 1: The as-built page.** Page 09 exists on main, so edit it and do not create it. Rebase onto main first, and expect to merge text with the sibling stories.
  - Add a P1-F8-S5 section: what was built, a Mermaid picture of the flow, and the live numbers from Task 11. Add the choices (shared prefix, load from `raw-hosted`, shared lock, publish last) and the limits (no cluster, no signature checks).
  - Edit the intro, which says "two pilots so far". S5 is not a pilot, so say what it adds. Change "S3 to S5 add to this page" to name only the stories still to come.
  - Edit the status line to include S5's proof, with the bundle and date.
  - Add S5's rows to "Where the code is": `ocp_check.py`, `ocp_load.py`, the wrapper template, the checks playbook, the runbook and the lab README step.
  - Name each screenshot by its note title in words. `check_pages.py` rejects vault paths and `obsidian://` links, so do not link them.
- [ ] **Step 2: The runbook.** Write `docs/runbooks/load-openshift-content.md` for the platform owner and the operator.
  - When to run it: after `import-bundle` says `imported`.
  - The command, with `sudo systemd-run --wait --pty`.
  - How to read the last line and what each code means, with what to do next. The codes include `STORE_DOWN` (the import's own) and `OCP_FOREIGN_HOST`.
  - Where the cluster files are, and how a cluster owner would apply them.
  - How to run it again, and what to do after a failure.
  - A short note that `--source` is for tests only, and that it skips the `already-loaded` check.
- [ ] **Step 3: The lab README and the station README.** Add step 27 to `lab/README.md`, after step 26. It covers the deploy, the checks and the timing rules. In `lab/import-station/README.md`, add the new files to the Files table and the new codes to its code table. Add a short "Loading OpenShift content" section and the new test commands.
- [ ] **Step 4: The architecture page.** Add one as-built line to `cross-enclave-architecture.md` under the OpenShift handling: disk-to-mirror runs on target A with no internet. Add a dated line to the change-note block at the top of the file, in the style of the entries there. Say which parts of the document it changes.
- [ ] **Step 5: Check.** Run `python docs/as-built/check_pages.py`. Expected: exit 0. Read every new sentence for length (30 words or fewer).
- [ ] **Step 6: Commit.** `docs: OpenShift content served from target A's registry (#176)`.

---

## Task 13: Finish (controller)

- [ ] **Step 1: Whole-branch review.** Review the diff against the spec and this plan, with a fresh reviewer on the most capable model. Fix what it finds.
- [ ] **Step 2: Run the suite.** `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Vault copy.** `git fetch`, commit everything, then `python docs/superpowers/sync_to_vault.py`. Check that the index note lists the new spec and plan, and that the 2026-11-27 pair shows as superseded. Check that the vault's copy of `cross-enclave-architecture.md` holds the new change note from Task 12.
- [ ] **Step 4: Push the branch and open the PR.** `git push -u origin 176-p1-f8-s5-openshift-serve`. Then `gh pr create --base main --title "feat(import): serve OpenShift content from target A's registry" --body-file <file>`. The body has `Closes #176`, the live numbers, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 5: Merge.** Squash-merge only with the owner's OK. Then run the vault sync again, update the Kanban card, and delete the local branch.

## Self-review

- **Spec coverage.** The spike and GO list: Task 1. The image: Tasks 2 and 10. The shared lock, the marker and the codes: Tasks 7 and 8. The lock has one owner, the wrapper. The log rule for foreign hosts: Tasks 5, 6 and 7. The cluster-file rules: Task 5. The images by digest, and the catalog digest: Tasks 5 and 7. Failure and rollback: Tasks 6 and 7. The import-side guard: Task 3. AC1 to AC3 and AC7 to AC8: Tasks 9 and 11. AC4 and AC5: Tasks 11 and 12. AC6: Task 13.
- **Names.** `ocp_check.py`, `ocp_load.py`, `OcpError`, `foreign_hosts`, `parse_sums`, `bundle_facts`, `store_path`, `check_tool`, `read_images`, `catalog_path`, `catalog_tag`, `expected_images`, `check_mapping`, `check_cluster_files`, `ClusterReport`, `plan_images`, `mirror_path`, `child_env`, `mirror_argv`, `redact`, `run_mirror`, `ocp_tags`, `put_back`, `publish`, `get_raw`, `read_raw`, `authfile`, `inspect_raw`, `unspike`. Constants `CATALOG`, `MAPPING_PATH`, `CATALOG_JSON_GLOB`. Codes added by the preflight: `OCP_FOREIGN_HOST`, and the import's `STORE_DOWN`. Variables `ocp_load_wrapper_path`, `ocp_load_log_tag`, `ocp_load_memory_mb`. Journal tag `sc-ocp-load`.
- **Order.** The spike comes first, because its facts shape the fixtures. The image is built only after every file in its `COPY` line exists. Task 5 and Task 6 each add their file to the `COPY` line and the `inputs` list in the same commit, so `test_copies` never fails between tasks. The live steps come last, before the docs, so the docs hold real numbers.
