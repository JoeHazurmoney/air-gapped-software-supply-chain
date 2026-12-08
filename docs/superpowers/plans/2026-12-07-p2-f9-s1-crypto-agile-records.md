# P2-F9-S1 plan: crypto-agile records and checks

Spec: [the design](../specs/2026-12-07-p2-f9-s1-crypto-agile-records-design.md). Issue [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251). Branch `251-crypto-agile-records`.

**How to work.** Each task is test first: write the failing tests, see them fail, write the code, see them pass. Then commit. Tasks R1 to R10 change only this repo. Tasks L1 to L9 touch the lab and come last.

**Where tests run.** Windows Python has no PyYAML, so unit tests run in the job images on the PXE VM. The story's `run-tests.sh` copies the tree there and runs each suite in its own image. That reads the PXE VM's registry and starts containers with `--network none`. It changes no lab host. The lab must be started for it (`lab\hyperv\Start-Lab.ps1`).

**Sizes.** S is under an hour of work. M is one to three hours. L is longer.

## Task R0: the story ledger (S)

Make `.superpowers/sdd/2026-12-07-p2-f9-s1-crypto-agile-records/` in the main checkout (it's untracked there). Add:

- `progress.md`: one line per task, with its state and the commit.
- `run-tests.sh`: copy P1-F5-S3's script and change these lines.
  - `WT=/c/Users/<user>/Documents/claude-code/asc-251-crypto-agile-records` and `TD=p2-f9-s1-test-$$-$RANDOM`.
  - Add `lab/import-station` to the `tar` list.
  - Add two targets. `release` runs `lab/seed/release` tests in `release-tools:inputs-48b8d4cabfa0`. `import` runs `lab/import-station` tests in `import-tools:inputs-497338cc6d96`. Take both tags from the comments in `lab/inventory/group_vars/all.yml`.
  - The usage line lists `acquire|catalog|intake|helpers|vetting|release|import|all`.

**Check:** `bash .../run-tests.sh all` passes on the branch as it stands. Record the counts in `progress.md` as the baseline.

## Task R1: the shared helper (S)

**Files:** new `catalog/tools/digests.py`; copies in `lab/seed/{dmz-acquire,intake,vetting,release}/bin/digests.py`; tests `catalog/tools/tests/test_digests.py` and `catalog/tools/tests/test_digest_copies.py`.

The module uses only the standard library. `parse_policy` imports `yaml` inside the function, so intake and vetting can load the module without it.

- `class DigestError(Exception)` with `.code` and `.detail`.
- `KNOWN = {"sha384": 96, "sha512": 128}`.
- `validate(digests)`: a non-empty dict, known names, lower-case hex of the right length. Else `DIGEST_UNSUPPORTED`.
- `hash_file(path, algs)`: one read in 1 MiB blocks. Returns `{"sha256": hex, <alg>: hex, ...}`.
- `check(path, sha256, digests)`: calls `validate`, then `hash_file`, then compares. A difference raises `DIGEST_MISMATCH` naming the algorithm.
- `parse_policy(path)`: a missing file gives `[]`. Else it reads `extra_digests`. Not a list, an unknown name, `sha256`, or a repeat raises `DIGEST_UNSUPPORTED`.

**Tests (`test_digests.py`):**

1. `hash_file` on a file holding `abc`, with `["sha384", "sha512"]`, gives the FIPS 180 test values:
   - sha256 `ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`
   - sha384 `cb00753f45a35e8bb5a03d699ac65007272c32ab0eded1631a8b605a43ff5bed8086072ba1e7cc2358baeca134c825a7`
   - sha512 `ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f`
2. `hash_file` opens the file once (patch `open` and count).
3. `check` passes with the right sha256 and sha384.
4. `check` with the last sha384 hex digit changed raises `DIGEST_MISMATCH`, and the detail names `sha384`.
5. `check` with a wrong sha256 raises `DIGEST_MISMATCH` naming `sha256`.
6. `validate` raises `DIGEST_UNSUPPORTED` for: `{}`, `{"sha3_384": ...}`, `{"md5": ...}`, upper-case hex, 95 hex, a non-string value.
7. `parse_policy`: a missing path gives `[]`; `extra_digests: []` gives `[]`; `[sha384]` gives `["sha384"]`; `[md5]`, `[sha256]`, `[sha384, sha384]` and `extra_digests: sha384` each raise `DIGEST_UNSUPPORTED`.

**Tests (`test_digest_copies.py`):** each of the four copies equals `catalog/tools/digests.py` byte for byte. Skip with a reason when `lab/` isn't beside `catalog/`.

**Run:** `bash .../run-tests.sh catalog`. **Check:** 7 new test cases fail first, then pass.

## Task R2: schemas and the setting (M)

**Files:** `catalog/schema/acquisition-record.schema.json`, `catalog/schema/catalog-entry.schema.json`, `catalog/schema/vetting-record.schema.json`, new `catalog/digests.yaml`, `catalog/tools/validate_catalog.py`.

- A new `$defs/fingerprint`: `"pattern": "^([0-9A-F]{40}|[0-9A-F]{64})$"`. Use it for `gpg_fingerprint`, `metadata_gpg_fingerprint` and `verification.key_fingerprint`.
- `key_id` stays `^[0-9a-f]{8,16}$`.
- A new `$defs/digests` in the acquisition-record and vetting-record schemas: an object, `minProperties: 1`, `additionalProperties: false`, with `sha384` as `^[0-9a-f]{96}$` and `sha512` as `^[0-9a-f]{128}$`.
- The acquisition record gains an optional `digests`. The `oci`, `ocp` and `catalog` allOf blocks add `"not": {"required": ["digests"]}`.
- The vetting record's file subject gains an optional `digests`.
- `catalog/digests.yaml` holds `extra_digests: []` and a two-line comment.
- `validate_catalog.py` calls `digests.parse_policy` on it, and fails the run on `DIGEST_UNSUPPORTED`.

**Tests:**

- `test_record_schema.py`: an rpm, raw and evidence record with `digests.sha384` is valid. So is one with both sha384 and sha512. Invalid: `digests: {}`, `{"sha1": ...}`, upper-case, 95 hex, and `digests` on an oci, ocp and catalog record. A 64-hex `key_fingerprint` is valid; 63 and 41 hex are not. Every fixture record already in the tests still validates.
- `test_vetting_record_schema.py`: a file subject with `digests` is valid; a bad one is not.
- `test_validate_catalog.py`: the shipped `digests.yaml` passes; a copy with `[md5]` fails; a catalog entry with a 64-hex `gpg_fingerprint` passes.

**Run:** `bash .../run-tests.sh catalog`. **Also run** `python catalog/tools/validate_catalog.py` the way the catalog CI does (read `lab/seed/dmz-catalog/.gitlab-ci.yml` for the flags), inside `acquire-tools`.

## Task R3: v6 key IDs in acquire (M)

**Files:** `lab/seed/dmz-acquire/bin/acquire_rpm.py`, `lab/seed/dmz-acquire/bin/acquire_raw.py`; tests in `test_acquire_rpm.py` and `test_acquire_raw.py`.

- `FPR_RE = re.compile(r"^([0-9A-F]{40}|[0-9A-F]{64})$")` in both files.
- New `key_ids(fpr)` in `acquire_rpm.py` returns `(long16, short8)`, lower case. For 40 hex: `fpr[-16:]`, `fpr[-8:]`. For 64 hex: `fpr[:16]`, `fpr[8:16]`.
- `parse_key_listing`, `check_metadata_signature` and `check_kv_output` use `key_ids` instead of `[-16:]` and `[-8:]`.

**Tests:**

1. `key_ids` of a 40-hex and a 64-hex fingerprint give the values above.
2. `parse_key_listing` on a colon listing with one 64-hex `fpr` gives its first 16 hex.
3. `check_kv_output` passes on `key ID <fpr[8:16]>: OK` for a v6 pin. It fails on the old tail form.
4. A catalog entry with a 64-hex pin passes the acquire entry check (`FPR_RE`).
5. Every existing v4 test still passes.

**Note:** the probe (L2) shows how the real `rpmkeys` prints a v6 signature. If it differs from test 3, fix the helper and the test then.

**Run:** `bash .../run-tests.sh acquire`.

## Task R4: v6 key IDs in the helpers (S)

**Files:** `lab/playbooks/files/trace_chain.py` (`key_ids` near line 1029, the pin regex near line 1103), `pilot_repos.py`, `make_vet_evidence_test_drop.py`; tests in `lab/playbooks/files/tests/test_trace_vet.py`, `test_pilot_repos.py`, `test_make_vet_evidence_test_drop.py`.

Use the same rule as R3. `trace_chain.key_ids` keeps its two return values.

**Tests:** a 64-hex pin gives the v6 key IDs; the pin regex takes 64 hex; existing v4 tests pass.

**Run:** `bash .../run-tests.sh helpers`.

## Task R5: acquire writes the digests (M)

**Files:** `acquire_raw.py`, `acquire_rpm.py`, `lab/seed/dmz-acquire/.gitlab-ci.yml`; tests in `test_acquire_raw.py`, `test_acquire_rpm.py`, `test_ci.py`.

- Both scripts take `--digest-policy PATH`. They call `parse_policy` before any download. `DIGEST_UNSUPPORTED` stops the job at once.
- They log one line: `DIGESTS sha384` or `DIGESTS none`.
- In each main loop, before schema validation, for each record with a local file and an ecosystem of rpm, raw or evidence: `h = hash_file(local, policy)`. If `"sha256:" + h["sha256"] != rec["digest"]`, raise `DIGEST_MISMATCH`. Else, when the policy isn't empty, set `rec["digests"]` to the extras.
- The CI file adds `--digest-policy /tmp/catalog/catalog/digests.yaml` to both scripts.

**Tests:**

1. Raw, policy `[sha384]`: the record's `digests.sha384` equals `hashlib.sha384` of the file. The record validates.
2. Raw, policy `[]`: the record has no `digests` key. Its JSON is byte for byte what it was before (compare with the existing expected record).
3. Rpm, policy `[sha384]`: the package, metadata and evidence-key records each carry `digests.sha384`.
4. A file changed between its check and the record: `DIGEST_MISMATCH`, and no record is written.
5. `--digest-policy` naming a missing file: no `digests`, and the log says `DIGESTS none`.
6. A policy of `[md5]`: the job stops with `DIGEST_UNSUPPORTED` before any download (assert the fake fetch was never called).
7. `test_ci.py`: both scripts get the flag with the catalog clone's path.

**Run:** `bash .../run-tests.sh acquire`.

## Task R6: intake checks every digest (M)

**Files:** `lab/seed/intake/bin/verify.py`, `lab/seed/intake/bin/intake_drop.py`; tests in `test_verify.py` and `test_run.py`.

- `intake_drop.py` parses the records before `full_check` (today it's after, near line 284). It builds `want = {drop_path: digests}` from records that carry `digests`. A bad `digests` value refuses the drop with `DIGEST_UNSUPPORTED`.
- `verify.full_check(root, listed, want=None)` hashes each file once, with SHA-256 and the names in `want[path]`. It compares SHA-256 with `SHA256SUMS`, as now, then each extra. A difference is `DIGEST_MISMATCH`.
- A `want` path that isn't in `SHA256SUMS` is `DIGEST_MISMATCH` too. A record can't vouch for a file the drop doesn't list.

**Tests:**

1. A drop whose record carries the right sha384 passes.
2. The same drop with one sha384 hex digit changed is refused with `DIGEST_MISMATCH`.
3. `digests: {"sha3_384": ...}` is refused with `DIGEST_UNSUPPORTED`.
4. A drop with no `digests` anywhere behaves exactly as before.
5. Each file is opened once by `full_check` (count with a patched `open`).
6. `test_run.py`: a refused drop puts nothing in quarantine, and its intake record has the code.

**Run:** `bash .../run-tests.sh intake`.

## Task R7: vetting checks and keeps the digests (M)

**Files:** `lab/seed/vetting/bin/drop_map.py`, `checks.py`, `records.py`, and the `fetch` callers (`analyse.py`, `check_ocp.py`, `check_rpm.py`, `checks.py`, `stage.py`); tests in `test_drop_map.py`, `test_checks.py`, `test_records.py`.

- `drop_map.Item` gains `digests`. It's the record's `digests` when the record's `drop_path` equals the item's path, else `None`.
- `checks.fetch(ctx, item_path, qpath, sha256, digests=None)` checks the extras after the download. A mismatch is `MAP_CHANGED`, with the algorithm in the message.
- Callers that hold an item pass `item.digests`. Callers without one pass nothing.
- `records.subjects` adds `digests` to a file subject when the item has them.

**Tests:**

1. An item whose record carries sha384 gets `item.digests`. An item whose record is a parent folder's gets `None`.
2. `fetch` passes with the right sha384. It raises `MAP_CHANGED` naming `sha384` with a wrong one.
3. `fetch` from approved-raw (a skipped item) checks the extras too.
4. A vetting record's subject carries `digests`, and the record validates against the vetting-record schema.
5. Items with no `digests` give the same records as before.

**Run:** `bash .../run-tests.sh vetting`.

## Task R8: the release build and the media (M)

**Files:** `lab/seed/release/bin/bundle_manifest.py`, `build_bundle.py`, `write_media.py`, and its `digests.py` copy; tests in `test_bundle_manifest.py`, `test_build_bundle.py`, `test_write_media.py`.

- `bundle_manifest.write_sums(root, alg="sha256")`. For `sha256` it writes `BUNDLE-MANIFEST`, skipping only itself. For another algorithm it writes `BUNDLE-MANIFEST.<alg>`, skipping itself and `BUNDLE-MANIFEST`.
- `build_bundle` reads `catalog/digests.yaml` from its catalog clone with `parse_policy`.
- After `copy_records`, it checks each fetched file against its vetting record's `subject.digests` with `digests.check`. A mismatch stops the build with the file's name.
- `seal` writes each extra list first, then `BUNDLE-MANIFEST`. It runs `sha384sum -c --strict --quiet BUNDLE-MANIFEST.sha384` (and `sha512sum` likewise) after `sha256sum -c`. A failure stops the build.
- `write_media.py` allows `BUNDLE-MANIFEST.<alg>` in staging when `BUNDLE-MANIFEST` lists it. It runs the matching `<alg>sum --check --strict --quiet` on the media.

**Tests:**

1. `write_sums(root, "sha384")` lists every file but the two lists, sorted, in `sha384sum` format. Real `sha384sum -c` accepts it.
2. `BUNDLE-MANIFEST` then lists `BUNDLE-MANIFEST.sha384`.
3. A build with policy `[sha384]` seals with both lists. `manifest_sha256` is still the SHA-256 of `BUNDLE-MANIFEST`.
4. A build with policy `[]` has no `.sha384` file, and its `BUNDLE-MANIFEST` is unchanged from today's tests.
5. A fetched file whose bytes don't match its vetting record's sha384 stops the build.
6. `write_media` passes a bundle with the list, and fails one whose `.sha384` list was edited.

**Run:** `bash .../run-tests.sh release`.

## Task R9: the import station (M)

**Files:** `lab/import-station/import_bundle.py`, `make_test_bundle.py`; tests in `lab/import-station/tests/test_verify.py`.

- `EXTRA_SUMS = {"sha384": "sha384sum", "sha512": "sha512sum"}`.
- `verify()` finds top-level files named `BUNDLE-MANIFEST.*`. For each:
  - The suffix isn't in `EXTRA_SUMS`: `BAD_MANIFEST`.
  - `BUNDLE-MANIFEST` doesn't list it: `BAD_MANIFEST` (today's walk calls it `EXTRA_FILE`; keep whichever comes first, and test it).
  - Each line must be `<lower hex of the right length>  <path>`. Else `BAD_MANIFEST`.
  - Its paths must equal `BUNDLE-MANIFEST`'s, less the extra lists. Else `BAD_MANIFEST`.
  - Run `<tool> --check --strict --quiet <list>` in the bundle folder. A failure is `HASH_MISMATCH`.
- `make_test_bundle.py` takes `--extra sha384`, so the live negative test can build its bundle.

**Tests:**

1. A test bundle with a good `.sha384` list loads.
2. A bundle with one file changed and `BUNDLE-MANIFEST` rewritten to match fails `HASH_MISMATCH` on the `.sha384` list.
3. `BUNDLE-MANIFEST.md5` is refused `BAD_MANIFEST`.
4. A `.sha384` list with a path `BUNDLE-MANIFEST` doesn't have, or missing one it has, is refused `BAD_MANIFEST`.
5. A bundle with no extra list behaves as today.
6. `test_copies.py` still passes (no change to `layers.py` or `oci.py`).

**Run:** `bash .../run-tests.sh import`.

## Task R10: the repo docs (S)

- `docs/06-reference/codes.md`: `DIGEST_MISMATCH` and `DIGEST_UNSUPPORTED`, and the new `BAD_MANIFEST` and `HASH_MISMATCH` cases.
- `catalog/README.md` and `catalog/CHANGING.md`: what `digests.yaml` does, and that it changes by catalog MR.
- The seed READMEs for dmz-acquire, intake, vetting and release: one paragraph each.
- Design pages, as the spec's "Pages to update" lists. Write them as designed now; L9 marks them built.

**Checks:** `python docs/check_docs.py --inbound` and `python docs/03-as-built/check_pages.py`.

## Checks before the lab tasks

`bash .../run-tests.sh all` passes. `python docs/check_docs.py --inbound`, `python docs/03-as-built/check_pages.py` and `python docs/05-rebuild/check_guide.py` pass. Push the branch.

## Lab tasks

**Rules for all of them.**

- Work from the lab copy `~/251-crypto-lab` on the PXE VM (README step 2). Run Ansible with `lab/run-tools.sh`. Follow the handoff's SSH rules.
- Quiet windows: no changes or check runs on vet-git01 or vet-store01 at :47-:58, :17-:30, or 01:40-02:35 UTC.
- Never run `intake_drop_checks.yml` or the acquire checks across 02:00 UTC. Check the clock before each run.
- Claude may merge lab GitLab MRs with `-e gitlab_seed_merge=true`.

### Task L1: the lab copy (S)

Copy the worktree to `~/251-crypto-lab` on the PXE VM, as README step 2 says. Check `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml` passes before any change.

### Task L2: the PQC probe (M)

Read-only for the lab. It runs on the PXE VM in containers, with `--network none`.

1. On the PXE VM, in `~/251-crypto-lab/probe/`, pull the public `registry.access.redhat.com/ubi10/ubi` image by digest. Copy out `/etc/pki/rpm-gpg/` and `/etc/yum.repos.d/ubi.repo`.
2. From the BaseOS URL in `ubi.repo`, download one RPM built after October 2025 (for example `bash`). Record its URL and SHA-256.
3. In `acquire-tools:inputs-6a3a00ab0cde` and then `vet-tools:inputs-a342a2097b5a`, mount the folder read-only and record:
   - `rpm --version`, `gpg --version`, `command -v sq`.
   - `gpg --show-keys --with-colons` on each key file. Does a v6 key show? Is there a warning?
   - In a fresh rpmdb (`--dbpath`): `rpmkeys --import` RSA only, then `rpmkeys -Kv <rpm>`. Repeat with the PQC key only, and with both.
4. Write the outputs to `probe/results.txt` and copy them into the implementation notes. They hold no secrets.
5. **Decide.** "Can" means `rpmkeys` verifies the PQC signature and a tool in the image prints its primary fingerprint.
   - **Can't:** `gh issue create` titled `P2-F9: the job images can't check Red Hat's PQC (v6) signatures`. Put in the versions, the commands and the outputs, and what would fix it. Link it from #251. That's the PQC acceptance for this story.
   - **Can:** write the pin plan in the implementation notes and ask Joe the spec's decision 1 before any pin.
6. If R3's test 3 guessed the `rpmkeys` key ID form wrong, fix R3 now.

### Task L3: the catalog change (M)

1. Open the dmz catalog MR with the schema changes and `digests.yaml` (empty): `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01 -e '{"gitlab_seed_update":["catalog"]}' -e gitlab_seed_update_title="catalog: v6 fingerprints and extra digests (P2-F9-S1, #251)"`. Its pipeline runs `validate_catalog.py`. Merge it with `-e gitlab_seed_merge=true` once it passes.
2. Let the catalog cross as `catalog/CHANGING.md` says. Merge the vet import MR.
3. **Check:** both catalogs' main holds the new schemas.

### Task L4: the seed MRs (M)

1. Run the acquire suite standalone first: `bash .../run-tests.sh acquire`.
2. Open and merge the seed MRs, checkers first: intake, vetting, release, then acquire. Use `gitlab_seed_update` with one project each, and a title naming #251.
3. **Check:** each MR's pipeline passed. With the setting still empty, run `acquire_raw_checks.yml` once and confirm the records carry no `digests`. That proves "off" changes nothing.

### Task L5: the import station (M)

1. Rebuild the image: `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=import_tools`.
2. Pin the new digest and tag in `lab/inventory/group_vars/all.yml`, in its own commit, with the reason in the comment.
3. Redeploy with `import_station.yml`. Run `import_station_checks.yml` and confirm it passes as before.

### Task L6: turn the setting on (S)

1. A dmz catalog MR sets `extra_digests: [sha384]`. Merge it once `validate_catalog.py` passes.
2. Let it cross and merge the vet import MR.
3. **Check:** the next acquire log shows `DIGESTS sha384`.

### Task L7: the positive run (L)

1. Run one acquire pipeline that takes a raw file and an RPM entry (`acquire_raw_checks.yml` and `acquire_rpm_checks.yml`, or `e2e_acquire.yml`).
2. Let intake load the drop. Confirm the records in quarantine carry `digests.sha384`.
3. Let vetting run. Confirm the vetting records' subjects carry `digests.sha384`.
4. Promote, lock and build a bundle (`release_job.yml`, `bundle_job.yml`). Confirm it holds `BUNDLE-MANIFEST.sha384` and `BUNDLE-MANIFEST` lists it.
5. Write the media (`media_job.yml`) and import it at target A. Confirm the station's log names the `sha384sum` check and the load passes.
6. **Old records:** add `lab/playbooks/files/check_old_records.py`, with unit tests. It lists `records/` in quarantine with the read-only vetting credential and validates each acquisition record against the new schema. It prints the count and any failure. Run it outside the quiet windows. Every record must pass.

### Task L8: the negative runs (M)

1. **Intake refuses a wrong SHA-384.** Add a `digest-mismatch` drop to `files/make_test_drop.py`: a good raw file whose record's sha384 has its last digit changed. Add it to `intake_drop_checks.yml` as check 17, with a tag `digests` so it runs alone. Run `--tags digests`. The drop must be refused `DIGEST_MISMATCH`, and no hash of it may reach quarantine.
2. **The station refuses a tampered bundle.** Add a `digests` tag to `import_station_checks.yml`. It builds a test bundle with `make_test_bundle.py --extra sha384`, changes one byte of a file, and rewrites `BUNDLE-MANIFEST` to match. The station must refuse it `HASH_MISMATCH` on `BUNDLE-MANIFEST.sha384`, and load nothing.
3. Keep both outputs as text for the as-built pages.

### Task L9: screenshots and the pages (M)

1. Take one to three screenshots with `lab/tools/screenshots/`: the acquire log line `DIGESTS sha384`, the intake refusal, and the station's refusal. Put them in the vault's Screenshots note. Check each has no token, password or key.
2. As-built: `02-dmz-acquire.md`, `03-crossing-1-and-intake.md`, `04-vetting-recheck.md`, `08-bundle-build.md`, `06-target-a-store.md`. Each gets the change and its proof row.
3. Design: mark `06-transfer-and-import.md` line 229 built, and `08-signing-and-keys.md` with the probe's result.
4. Plan: add P2-F9 to `docs/superpowers/plan/features/Phase 2 Trust.md`, with S1 and the follow-ups as named items. Move the Kanban card.
5. The implementation notes: what was built, the probe's outputs, the follow-ups.
6. Run `python docs/check_docs.py --inbound` and `python docs/03-as-built/check_pages.py` before each commit. Run `python docs/superpowers/sync_to_vault.py` after the commit and again after the merge.

## The PR

Title `feat: crypto-agile records and checks (P2-F9-S1)`. The body says `Closes #251`, lists the follow-ups as issues to open, and links the probe's result.
