# P1-F2-S9 Whole-Repo RPM Snapshot Entries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A catalog `rpm` entry can say "every package in this repo". Each run takes the snapshot the mirror serves, checks it against the pinned key, records it, and sends only what the ledger hasn't sent. Any `rpm` entry may also pin a separate metadata key (#58).

**Architecture:**
- `source_rpm` gains `whole_repo: true` as the other choice to `packages`. `verification` gains an optional `metadata_gpg_fingerprint` and `metadata_gpg_key_url` pair.
- `acquire_rpm.py` keeps one path. For a whole-repo entry, the package list is `primary.xml`, and the metadata signature must verify against a pinned key. Packages are fetched by `location href`, with retries, then checked exactly as today.
- The ledger gives a whole-repo entry its own key space, `rpm-repo:<id>:<nevra>`. A new evidence role carries the metadata key. The closure check, manifest validator, sizing tool and vetting re-check learn the new shape.

**Tech Stack:** Python 3.12 in the AlmaLinux 10 job images (standard library, PyYAML, jsonschema), `unittest`, GitLab CE CI on dmz-git01 and vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-26-p1-f2-s9-repo-snapshots-design.md` (approved by Joe, 2026-11-26). Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Base.** This plan was written against the #57 stack at `2666a3a` (draft PR #61, branch `57-drop-evidence`, on #56 and #50). Before Task 1, merge `main` into `82-p1-f2-s9-repo-snapshots`, but only after PR #61 has merged. Then re-check each task's **Interfaces** against the merged code. If something the plan names no longer exists, stop and report. Don't write around it.
- **Job images:** AlmaLinux 10, Python 3.12, standard library plus PyYAML and `jsonschema`. No pip. Host scripts use the distro's `python3`. No new host script.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python (no PyYAML there). Use `.superpowers/sdd/2026-11-26-p1-f2-s9-repo-snapshots/run-tests.sh` (Task 1). `python docs/as-built/check_pages.py` may run on Windows.
- **Pinned-subset entries behave exactly as today** (spec, anti-goals), unless a metadata key is now pinned for them. They keep `dnf download`, their `rpm:<repo url>:<nevra>` keys and their records. The existing tests must pass unchanged.
- **A whole-repo entry never trusts unsigned or unpinned metadata.** `other-key` and `unsigned` fail it. Every package still gets its own `rpmkeys -K` against the package key only.
- **All or nothing.** A package that fails its hash or signature check fails the run (exit 1). The job then pushes, seals and records nothing. Every drop is a whole snapshot.
- **Retry policy (the plan's call):** a package download gets 3 tries, waiting 5 s and then 20 s. Only download errors are retried, never a check failure (see Task 7).
- **No new secret and no state between jobs.** The proof uses the existing job, its token and the ledger.
- **Schema order** (spec, Constraints): the catalog MR with the new schemas merges **before** the acquire MR that emits `pinned-metadata-key` or `gpg-metadata-key`. The full MR order is in Task 12.
- **DMZ and vetting changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Joe merges each, or OKs `gitlab_seed_merge=true`. Never run a DMZ change or a check run between **01:40 and 02:20 UTC**.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/82-repo-snapshots-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`).
- **Commits:** Conventional Commits ending in `(#82)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **Fetch by `location href`** for whole-repo entries only, 4 downloads at a time, each streamed to disk. Subset entries keep `dnf download`, so their records don't change. Whole-repo package records name `acquire_rpm.py` as their `tool`.
2. **`check_closure.py` skips a whole-repo entry with a warning** (`CLOSURE_WHOLE_REPO`). It also doesn't count as carrying packages for other entries, because the catalog names none.
3. **The entry is `almalinux-10-baseos-snapshot`,** in its own file. In the repo it stays comment-only (the whole entry, commented out). The live task turns it on for the proof only. `almalinux-10-full-reposync.yaml` stays comment-only, rewritten to point at the new shape. The sizing candidate of that name becomes `almalinux-10-baseos-snapshot`.
4. **New codes:** `METADATA_SIGNATURE_REQUIRED`, `METADATA_KEY_MISMATCH`, `NEVRA_UNSUPPORTED` (acquire), `PINNED_WHOLE_REPO` (manifest), `CLOSURE_WHOLE_REPO` (closure). Vetting reuses `NO_EVIDENCE` and `KEY_MISMATCH`.
5. **A pinned metadata key must verify,** on any entry. If it's pinned but the signature is by another key or missing, the entry fails with `METADATA_SIGNATURE_REQUIRED`.
6. **The new evidence role is `gpg-metadata-key`,** file `gpg-metadata-key.asc`.
7. **A whole-repo entry carries its key evidence every run,** because its metadata travels every run. A subset entry keeps #57's rule: keys only with a new package.
8. **Checks before any download:** every package's checksum is sha256, its href is safe, its file name is at most 120 characters and unique, and its NEVRA fits the record schema. So a bad repo fails in seconds, not after 4 GB.
9. **One `SKIP` line per skipped package,** in S8's format. The log already has one `OK` line per file.
10. **`acquire-rpm` gets `timeout: 3h`,** the same as the vetting job.
11. **`gpg_key_url` becomes required for every `rpm` entry.** The acquire script already needs it, and all six active entries have it.
12. **`measure.py --only <id>`** measures one candidate, so the proof's measure doesn't re-measure every entry.
13. **After a bad package, the run keeps checking the rest,** then exits 1. One run then names every bad package.
14. **A new read-only check playbook,** `acquire_snapshot_checks.yml`, checks the proof's pipelines from their artifacts. It starts no pipeline.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A `primary.xml` package that the record schema or gateway path rule refuses** (an `i686` arch, a file name over 120 characters, two packages with one file name). The entry should fail with a code before any download. Task 7 tests all three.
2. **A partial download** (a short body with no error, or `IncompleteRead`). It should be retried like a network error. A right-sized file with the wrong hash should fail without a retry. Task 7.
3. **The snapshot moves between runs.** Run 2 sees new builds and some removed. It should send only the new NEVRAs, plus the metadata and key. Removed builds just aren't there. Tasks 7 and 8.
4. **A pinned metadata key that doesn't verify** (the repo is signed by the package key, or not signed). This should fail the entry, never fall back to `other-key`. Task 6.
5. **`RESEND` naming the whole-repo entry.** It should clear only `rpm-repo:<id>:` keys, never the subset entry's `rpm:<same url>:` keys. Task 4.

---

## File Structure

- `catalog/schema/catalog-entry.schema.json`: `whole_repo`, the metadata key pair, the exactly-one rule.
- `catalog/schema/acquisition-record.schema.json`: `pinned-metadata-key`, `gpg-metadata-key`.
- `catalog/tools/validate_catalog.py`: `is_whole_repo()`, and the metadata pair counted as `MISSING_PIN`.
- `catalog/tools/check_closure.py`, `validate_manifest.py`: whole-repo handling.
- `catalog/sizing/measure.py`, `candidates.yaml`, `measured.json`, `catalog/SIZING.md`: sizing from `primary.xml`, and `--only`.
- `catalog/entries/almalinux-10-baseos-snapshot.yaml` (new, comment-only), `almalinux-10-full-reposync.yaml`, and later `gitlab-runner-rpm.yaml`.
- `lab/seed/dmz-acquire/bin/ledger.py`: the `rpm-repo:` key space.
- `lab/seed/dmz-acquire/bin/evidence.py`, `drop.py`; `lab/seed/intake/bin/verify.py`; `lab/seed/vetting/bin/evidence.py`: the fifth evidence role.
- `lab/seed/dmz-acquire/bin/acquire_rpm.py`: the metadata key, whole-repo entries, the retrying fetch.
- `lab/seed/dmz-acquire/.gitlab-ci.yml`: the rpm job's timeout and comment.
- `lab/seed/vetting/bin/check_rpm.py`: the metadata key, and deleting each package after its check.
- `lab/playbooks/acquire_rpm_checks.yml`, new `lab/playbooks/acquire_snapshot_checks.yml`.
- Docs: `catalog/README.md`, `catalog/CHANGING.md`, `lab/README.md`, `lab/seed/dmz-acquire/bin/README.md`, `docs/drops-downstream.md`, `docs/as-built/02-dmz-acquire.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`.
- Tests beside each, under the same `tests/` folders.

---

### Task 1: Test runner, and the two schemas

**Files:**
- Create: `.superpowers/sdd/2026-11-26-p1-f2-s9-repo-snapshots/run-tests.sh` (git-excluded, not committed)
- Modify: `catalog/schema/catalog-entry.schema.json`, `catalog/schema/acquisition-record.schema.json`, `catalog/tools/validate_catalog.py`
- Test: `catalog/tools/tests/test_validate_catalog.py`, `catalog/tools/tests/test_record_schema.py`

**Interfaces:**
- Produces, in `catalog-entry.schema.json`:
  - `source_rpm`: `required: ["repo_url"]`; `oneOf: [{"required": ["packages"]}, {"required": ["whole_repo"]}]`; `whole_repo: {"const": true}`; `dependentSchemas: {"whole_repo": {"not": {"required": ["advisories"]}}}`.
  - `verification`: `metadata_gpg_fingerprint` (pattern `^[0-9A-F]{40}$`) and `metadata_gpg_key_url` (`https_url`), with `dependentRequired` each way.
  - The `rpm` branch requires `gpg_fingerprint` and `gpg_key_url`.
  - A top-level `allOf` item: when `ecosystem` is not `rpm`, `verification` has neither metadata field.
- Produces, in `acquisition-record.schema.json`: `repo_metadata.signature` enum gains `pinned-metadata-key`; `evidence_role` enum gains `gpg-metadata-key`. Update both descriptions. `schema_version` stays 1.
- Produces, in `validate_catalog.py`: `is_whole_repo(entry: dict) -> bool` (`ecosystem == "rpm"` and `source.whole_repo is True`). Tasks 2 and 3 import it. A `dependentRequired` error under `verification` is `MISSING_PIN`, like `required`.

- [ ] **Step 0: Merge `main`** (only after PR #61 merged): `git fetch && git merge origin/main`. Confirm `lab/seed/dmz-acquire/bin/evidence.py` exists. Re-check this plan's Interfaces as Global Constraints says.
- [ ] **Step 1: Write the test runner.** It's a copy of `C:/Users/user/Documents/claude-code/asc-50-scope-secrets/.superpowers/sdd/2026-11-24-50-scope-secrets/run-tests.sh` with a new path, folder and `vetting` target. Re-read the three image tags from `lab/inventory/group_vars/all.yml` (`bootstrap_built_images`, the `inputs-…` in each pin's comment) after the merge. On `2666a3a` they are:

```bash
#!/bin/bash
# Run 82-repo-snapshots' unit tests in the job images on the PXE VM (Windows Python has no PyYAML).
# Usage (Git Bash, from anywhere):  bash <this file> [acquire|catalog|intake|vetting|all]
# Set VERBOSE=1 for unittest -v. Set PXE_IP if the PXE VM's uplink address changed
# (Start-Lab.ps1 prints it; it changes when the PC restarts).
# Copies the worktree's lab/seed, lab/inventory and catalog/ to ~/82-repo-snapshots-test on the PXE VM,
# then runs unittest in acquire-tools (acquire, catalog), intake-tools (intake) or vet-tools (vetting).
set -euo pipefail
WT=/c/Users/user/Documents/claude-code/asc-82-p1-f2-s9-repo-snapshots
SEC=/c/Users/user/Documents/claude-code/architecture-bootc-airgap/lab/.lab-secrets
PXE_IP=${PXE_IP:-172.20.209.115}
SSH=(C:/Windows/System32/OpenSSH/ssh.exe -i "$SEC/id_ed25519" -o HostKeyAlias=bootc-lab-pxe
     -o "UserKnownHostsFile=$SEC/known_hosts_windows" -o BatchMode=yes -o ConnectTimeout=15
     "labadmin@$PXE_IP")
# The local tags named in the pins' comments (lab/inventory/group_vars/all.yml,
# bootstrap_built_images). The pinned digests are the registry's and aren't pulled here.
ACQ=10.77.0.10:5000/bootstrap/acquire-tools:inputs-6a3a00ab0cde
INT=10.77.0.10:5000/bootstrap/intake-tools:inputs-12f8f77992c0
VET=10.77.0.10:5000/bootstrap/vet-tools:inputs-3f28764f74d5
what=${1:-all}
cd "$WT"
tar czf - --exclude=__pycache__ lab/seed lab/inventory catalog \
  | "${SSH[@]}" 'rm -rf ~/82-repo-snapshots-test && mkdir -p ~/82-repo-snapshots-test && tar xzf - -C ~/82-repo-snapshots-test'
run() { "${SSH[@]}" "podman run --rm -v ~/82-repo-snapshots-test:/t:Z -w $2 $1 python3 -m unittest discover -s $3 ${VERBOSE:+-v}"; }
rc=0
if [ "$what" = acquire ] || [ "$what" = all ]; then
  echo "== acquire tests (lab/seed/dmz-acquire)"; run "$ACQ" /t/lab/seed/dmz-acquire tests || rc=1
fi
if [ "$what" = catalog ] || [ "$what" = all ]; then
  echo "== catalog tests (catalog/tools/tests)"; run "$ACQ" /t catalog/tools/tests || rc=1
fi
if [ "$what" = intake ] || [ "$what" = all ]; then
  echo "== intake tests (lab/seed/intake)"; run "$INT" /t/lab/seed/intake tests || rc=1
fi
if [ "$what" = vetting ] || [ "$what" = all ]; then
  echo "== vetting tests (lab/seed/vetting)"; run "$VET" /t/lab/seed/vetting tests || rc=1
fi
exit $rc
```

- [ ] **Step 2: Baseline.** Run `bash <runner> all`. Expected: all four suites PASS before any change. If one fails, stop and report.
- [ ] **Step 3: Write the failing tests.** In `test_validate_catalog.py`, use the file's existing entry helpers. Each asserts the exact finding codes:
  - `test_whole_repo_entry_is_valid`: `repo_url` (minor release), `whole_repo: true`, `gpg` with fingerprint and key URL. No findings.
  - `test_whole_repo_and_packages_together_fail`, `test_neither_whole_repo_nor_packages_fails`, `test_whole_repo_false_fails`, `test_whole_repo_with_advisories_fails`: each gives `SCHEMA`.
  - `test_whole_repo_without_fingerprint_is_missing_pin` and `test_rpm_without_key_url_is_missing_pin`: `MISSING_PIN`.
  - `test_whole_repo_major_only_url_is_floating`: `.../almalinux/10/BaseOS/...` with no `major_only_reason` gives `FLOATING`.
  - `test_metadata_key_pair_is_valid`: no findings. `test_metadata_key_half_is_missing_pin`: either field alone gives `MISSING_PIN`.
  - `test_metadata_key_on_oci_fails`: `SCHEMA`.
  - `test_is_whole_repo`: true only for an `rpm` entry with `whole_repo: True`; false for `"true"`, for a subset entry and for `oci`.
  - In `test_record_schema.py`: `test_pinned_metadata_key_signature_is_valid`, `test_gpg_metadata_key_evidence_is_valid` (`drop_path` `evidence/rpm/p/gpg-metadata-key.asc`), and `test_unknown_signature_still_fails`.
- [ ] **Step 4: Run** `bash <runner> catalog`. Expected: the new tests FAIL.
- [ ] **Step 5: Change the two schemas and `validate_catalog.py`** as in Interfaces. Update the `MISSING_PIN` line of the docstring: "the pin it needs, RPM packages are exact builds or the entry is a whole repo".
- [ ] **Step 6: Run** `bash <runner> all`. Expected: PASS. `validate_catalog.py catalog/entries` still reports 0 errors.
- [ ] **Step 7: Commit** `feat(catalog): whole-repo rpm entries and a pinned metadata key in the schemas (#82)`.

### Task 2: The closure check and the manifest validator accept whole-repo entries

**Files:**
- Modify: `catalog/tools/check_closure.py` (`check`), `catalog/tools/validate_manifest.py` (`validate_manifest`, docstring)
- Test: `catalog/tools/tests/test_check_closure.py`, `catalog/tools/tests/test_validate_manifest.py`

**Interfaces:**
- Consumes: `validate_catalog.is_whole_repo` (Task 1).
- Produces: `CLOSURE_WHOLE_REPO` (warning), one per active whole-repo entry: "<id> is a whole-repo entry: its closure isn't checked, and it carries no named builds for other entries". `PINNED_WHOLE_REPO` (error): "'<id>' is a whole-repo entry; it carries no version to pin. List it with channel."

- [ ] **Step 1: Failing tests.**
  - `test_whole_repo_entry_is_warned_not_checked`: the catalog holds one whole-repo entry. `measured` holds an enabled record for its id with no `baseline` and no `packages`. `check()` returns exactly one finding, a warning `CLOSURE_WHOLE_REPO`. No `CLOSURE_STALE`, `CLOSURE_NO_PICKS` or `CLOSURE_UNMEASURED`.
  - `test_whole_repo_entry_unmeasured_is_one_warning`: with no measured record, the only finding is `CLOSURE_WHOLE_REPO`.
  - `test_whole_repo_entry_carries_nothing_for_others`: a subset entry's closure needs a package no subset entry pins. A whole-repo entry for the same repo is active. Expect `CLOSURE_MISSING`.
  - `test_whole_repo_with_channel_passes` (no findings) and `test_whole_repo_pinned_fails_with_its_own_code` (codes == `["PINNED_WHOLE_REPO"]`).
- [ ] **Step 2: Run** `bash <runner> catalog`. Expected: FAIL.
- [ ] **Step 3: Implement.** In `check()`, skip whole-repo entries in the measured loop and in the unmeasured loop, and add their warning. In `validate_manifest()`, test for `pinned` on a whole-repo entry before `pinned_matches`. Add both codes to their docstrings.
- [ ] **Step 4: Run** `bash <runner> catalog`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(catalog): the closure check and manifests handle whole-repo entries (#82)`.

### Task 3: Sizing a whole repo, and the commented-out entry

**Files:**
- Modify: `catalog/sizing/measure.py`, `catalog/sizing/candidates.yaml`, `catalog/sizing/measured.json`, `catalog/SIZING.md`, `catalog/entries/almalinux-10-full-reposync.yaml`
- Create: `catalog/entries/almalinux-10-baseos-snapshot.yaml` (comment-only)
- Test: `catalog/tools/tests/test_measure_rpm.py`, `catalog/tools/tests/test_candidates.py`, `catalog/tools/tests/test_validate_catalog.py`

**Interfaces:**
- Produces: a candidate shape `{id, enabled, whole_repo_url}` under `rpm:`. `measure_rpm(entry, baselines)` sends it to `measure_whole_repo(entry: dict, fetch=None) -> dict`.
  - `fetch(url) -> bytes` defaults to an https-only urllib GET.
  - It reads `repodata/repomd.xml`, finds `primary`, fetches it, and sums `<size package=…>` over `type="rpm"` packages. Decompress `.gz`, `.xz` and `.zst` (`compression.zstd`, else `zstandard`). Copy that small helper from `acquire_rpm.open_metadata`; the tools don't import each other.
  - It returns `{"id", "ecosystem": "rpm", "enabled", "bytes", "method": "primary.xml package sizes (every package listed)", "detail": "<n> packages in <url> (repomd revision <rev>)", "whole_repo": True, "package_count": n, "arches": sorted arches, "repomd_sha256": "sha256:…"}`.
- Produces: `measure.py --only <id>`. It measures just that `rpm` candidate and merges its record into `measured.json`, as `--rpm-only` does. An id that isn't an `rpm` candidate exits 2 with a message.
- The entry file holds the whole entry, commented out, between the lines `# BEGIN ENTRY` and `# END ENTRY`. The values: `id: almalinux-10-baseos-snapshot`, description "AlmaLinux 10.3 BaseOS, every package (one snapshot per run)", `license: LicenseRef-per-package`, `support_end: 2035-05-31`, `owner: supply-chain`. Also `source.repo_url: https://repo.almalinux.org/almalinux/10.3/BaseOS/x86_64/os/` and `whole_repo: true`. The verification is copied from `almalinux-10-baseos.yaml`. The notes say 10.3 moves to `vault.almalinux.org` when 10.4 ships. There's no `size_bytes` yet; Task 12 adds it.

- [ ] **Step 1: Failing tests.**
  - `test_whole_repo_sums_primary_sizes`: a fake `fetch` serves a `repomd.xml` and a gzipped `primary.xml` with three packages (sizes 100, 200, 300; arches `x86_64`, `noarch`). Expect `bytes == 600`, `package_count == 3`, `arches == ["noarch", "x86_64"]`, `whole_repo is True`, and `repomd_sha256` the hash of the served bytes.
  - `test_whole_repo_runs_no_dnf`: `measure.run` is patched to fail if called.
  - `test_only_measures_one_candidate`: `main` with `--only <id>` calls `measure_rpm` once, and keeps the other records in `measured.json`. `test_only_unknown_id_exits_2`.
  - In `test_candidates.py`: `test_candidates_pin_the_catalog_builds` skips candidates with `whole_repo_url`. `test_whole_repo_candidates_name_no_packages`: such a candidate has no `packages`, `repos` or `full_repos`.
  - In `test_validate_catalog.py`: `test_snapshot_example_validates_when_uncommented`. Take the lines between the markers of `almalinux-10-baseos-snapshot.yaml` and strip the leading `# `. They must parse to a YAML mapping that the schema accepts with no errors, and `is_whole_repo` must be true. The whole file must still load as `None` (comment-only).
- [ ] **Step 2: Run** `bash <runner> catalog`. Expected: FAIL.
- [ ] **Step 3: Implement** `measure_whole_repo`, the dispatch and `--only`. In `candidates.yaml`, replace `almalinux-10-full-reposync` with `{id: almalinux-10-baseos-snapshot, enabled: false, whole_repo_url: <the BaseOS URL>}`, with a comment that it's off except during a proof. Remove the old id's record from `measured.json` and its row from `SIZING.md` by hand; Task 12 measures the new one.
- [ ] **Step 4: Write the two entry files.** Create `almalinux-10-baseos-snapshot.yaml` as in Interfaces. Its header says what it is, that it's off, and how to turn it on (Task 12). Rewrite the comment in `almalinux-10-full-reposync.yaml`: the shape now exists, see the snapshot file. AppStream (12.7 GB) and CRB (13.3 GB) would each be one more entry like it. The file stays comment-only.
- [ ] **Step 5: Run** `bash <runner> catalog`. Expected: PASS. `validate_catalog.py` lists both files as commented out.
- [ ] **Step 6: Commit** `feat(sizing): size a whole repo from primary.xml; the BaseOS snapshot entry, off (#82)`.

### Task 4: The ledger's whole-repo keys

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/ledger.py` (pin keys, `check_record`, `_cmd_read`, docstring)
- Test: `lab/seed/dmz-acquire/tests/test_ledger.py`

**Interfaces:**
- Produces:
  - `REPO_PREFIX = "rpm-repo:"`.
  - `is_whole_repo(entry) -> bool`, the same rule as Task 1's. ledger.py doesn't import catalog tools.
  - `repo_key_prefix(pid: str) -> str` returns `"rpm-repo:<pid>:"`.
  - `repo_pin_key(pid: str, nevra: str) -> str` returns `"rpm-repo:<pid>:<nevra>"`.
  - `pin_keys(entry)` returns `[]` for a whole-repo entry. Its keys are known only after `primary.xml`.
  - `_resend_prefixes(resend: str, entries: list) -> tuple[str, ...]`: the `repo_key_prefix` of each whole-repo entry named in `RESEND` (all of them for `all`). `_cmd_read` leaves out every key with one of those prefixes, besides what `_resend_keys` leaves out today.
  - `check_record`: an `rpm-repo:` key needs a 64-hex `sha256`, as an `rpm:` key does.
  - A moved whole-repo pin is `{"id": pid, "key": repo_pin_key(pid, nevra), "sha256": <hex>}`. Task 8 writes these.

- [ ] **Step 1: Failing tests.**
  - `test_pin_keys_whole_repo_is_empty`.
  - `test_repo_pin_key_format`: `repo_pin_key("snap", "jq-1.7.1-13.el10.x86_64") == "rpm-repo:snap:jq-1.7.1-13.el10.x86_64"`. An epoch NEVRA keeps its `1:`.
  - `test_read_resend_whole_repo_clears_only_its_keys` (Review Focus 5). The ledger holds `rpm:<REPO>:jq…` (a subset entry on the same URL), `rpm-repo:snap:jq…` and `rpm-repo:snap2:jq…`. With `RESEND=snap`, `sent` keeps the first and third only.
  - `test_read_resend_all_clears_repo_keys_too`: `sent == {}`.
  - `test_record_repo_pin_needs_sha256`: `LEDGER_INVALID`.
  - `test_write_pins_out_repo_pin_round_trips`: through `make_record`.
- [ ] **Step 2: Run** `bash <runner> acquire`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Add the key form to the docstring's list.
- [ ] **Step 4: Run** `bash <runner> acquire`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(acquire): the ledger keys whole-repo packages by entry (#82)`.

### Task 5: A fifth evidence role, `gpg-metadata-key`, everywhere it's listed

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/evidence.py` (`ROLES`, `FILES`, docstring table), `lab/seed/dmz-acquire/bin/drop.py` (`EVIDENCE_FILES`), `lab/seed/intake/bin/verify.py` (`_EVIDENCE_FILES`), `lab/seed/vetting/bin/evidence.py` (`FILES`)
- Test: `lab/seed/dmz-acquire/tests/test_evidence.py`, `test_cross_intake.py`; `lab/seed/intake/tests/test_verify.py`; `lab/seed/vetting/tests/test_evidence.py`

**Interfaces:**
- Consumes: the record schema's `gpg-metadata-key` (Task 1).
- Produces: `"gpg-metadata-key": "gpg-metadata-key.asc"` in all four maps. `ROLES` ends with `"gpg-metadata-key"`. Task 6 writes the record; Task 9 reads it.

- [ ] **Step 1: Failing tests.**
  - `test_roles_and_files` expects the five roles and files.
  - `test_both_sides_accept_rpm_metadata_key_evidence`: an rpm drop with `gpg-key.asc` and `gpg-metadata-key.asc` under `evidence/rpm/<pid>/`. Each has its record. It passes `drop.check_coverage`, `drop.check_evidence` and `verify.check_evidence`. The existing `verify._EVIDENCE_FILES == drop.EVIDENCE_FILES` assertion still holds.
  - `test_check_evidence_ok_rpm_metadata_key` (intake).
  - `test_rpm_metadata_key_found_by_role` (vetting): `find()` returns both roles for an rpm item.
- [ ] **Step 2: Run** `bash <runner> all`. Expected: FAIL.
- [ ] **Step 3: Add the entry** to the four maps, and the row to `evidence.py`'s table: "the vendor's repository-metadata key, when the catalog pins one (#58)".
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(acquire): drops may carry the repo metadata key as evidence (#82)`.

### Task 6: `acquire_rpm.py`: a pinned metadata key, for any rpm entry (#58)

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/acquire_rpm.py` (`acquire_repo` steps 1, 2, 6 and 8a; docstring)
- Test: `lab/seed/dmz-acquire/tests/test_acquire_rpm.py` (new class `MetadataKey(Base)`, and the real-gpg class)

**Interfaces:**
- Consumes: `evidence.evidence_record`, role `gpg-metadata-key` (Task 5).
- Produces, in `acquire_repo`, when `verification.metadata_gpg_fingerprint` is set:
  - It fetches `metadata_gpg_key_url` to `<root>/pinned-metadata-key.asc` (https only, `MAX_KEY_BYTES`). `parse_key_listing(listing, meta_fpr)` must pass. Its `KEY_FINGERPRINT_MISMATCH` is raised again as `METADATA_KEY_MISMATCH`.
  - It imports that key with `gpg_import` into `<root>/gnupg-meta` only, never into the rpmdb or `gnupg`.
  - `repomd.xml.asc` is verified in `gnupg-meta` with `check_metadata_signature(status, meta_fpr)`. A `pinned-key` answer is labelled `pinned-metadata-key`. `other-key`, or no `.asc`, raises `METADATA_SIGNATURE_REQUIRED`. Bad signatures stay `METADATA_SIGNATURE_INVALID`.
  - On the `repomd` and `repomd-signature` records, `key_url` and `key_fingerprint` are the metadata key's. The package records' `checked_against` ends "signed with the pinned metadata key". `from_repomd` is `verified`.
  - Evidence: beside `gpg-key`, under the same condition, it adds `("gpg-metadata-key.json", evidence_record(parent, "gpg-metadata-key", pid, <bytes of pinned-metadata-key.asc>, meta_url, {"method": "gpg", "result": "verified", "tool": <gpg>, "key_url": meta_url, "key_fingerprint": meta_fpr}, SELF_TOOL), <that file>)`. `main` already places evidence by its `drop_path`.
- Without a metadata key, nothing changes.
- Test support: `FakeTools` gains `listings` (key file basename to listing, default `self.listing`) and `verify_by_home` (home basename to status, default `self.verify_status`).

- [ ] **Step 1: Failing tests** (constants `META_FPR`, `META_URL`, `META_KEY_FILE`):
  - `test_pinned_metadata_key_records_pinned_metadata_key`: every record's `repo_metadata.signature == "pinned-metadata-key"`. The `repomd` record has method `gpg`, result `verified`, `key_fingerprint == META_FPR` and `key_url == META_URL`. The `repomd-signature` record is there. Every record passes `assertValid`.
  - `test_metadata_key_is_only_in_its_own_home`: `tools.imports` holds `("gpg", ".../gnupg-meta")` once and one `rpmkeys` import (the package key).
  - `test_metadata_key_fingerprint_mismatch`: `METADATA_KEY_MISMATCH`.
  - `test_pinned_metadata_key_but_signed_by_another_key_fails` (Review Focus 4): an `ERRSIG` status in `gnupg-meta` gives `METADATA_SIGNATURE_REQUIRED`.
  - `test_pinned_metadata_key_but_unsigned_fails`: no `.asc` gives `METADATA_SIGNATURE_REQUIRED`.
  - `test_metadata_key_evidence_record`: the records hold `gpg-key.json` and `gpg-metadata-key.json`. The second's `drop_path` is `evidence/rpm/<pid>/gpg-metadata-key.asc`, and its digest is `sha256` of `META_KEY_FILE`.
  - `test_main_drop_carries_both_keys`: `main --drop` puts both files under `evidence/rpm/<pid>/`. The drop passes `drop.check_coverage` and `drop.check_evidence`.
  - Real gpg: `test_real_gpg_metadata_key_verifies`. Make two throwaway keys the way the existing real-gpg tests do. Sign `repomd.xml` with key B, and pin A as the package key and B as the metadata key. The answer is `pinned-metadata-key`.
  - `test_other_key_signature_is_https_only` must still pass unchanged. It's acceptance criterion 6's "without it, `other-key`".
- [ ] **Step 2: Run** `bash <runner> acquire`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Add the metadata key to the docstring's steps 1 and 2, and the new codes.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(acquire): pin a separate repo metadata key for an rpm entry (#58) (#82)`.

### Task 7: `acquire_repo` for a whole-repo entry

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/acquire_rpm.py` (`acquire_repo`, `Outcome`, `Tools.fetch_file`, new `Tools.sleep`, new `fetch_packages`, docstring)
- Test: `lab/seed/dmz-acquire/tests/test_acquire_rpm.py` (new class `WholeRepo(Base)`)

**Interfaces:**
- Consumes: `ledger.is_whole_repo`, `ledger.repo_pin_key` (Task 4); the metadata key path (Task 6).
- Produces:
  - The signature becomes `acquire_repo(tools, entry, work, catalog_commit, env=None, skip=frozenset(), sent=None)`. `sent` is the ledger's `{key: drop}`, used only for a whole-repo entry.
  - `Outcome.skipped`: a list of `(nevra_text, key, drop)`, filled for a whole-repo entry.
  - Constants: `FETCH_WORKERS = 4`, `FETCH_TRIES = 3`, `FETCH_WAITS = (5, 20)`, `MAX_FILE_NAME = 120`. `RECORD_NEVRA_RE` is a copy of the record schema's `nevra` pattern, with a comment saying so.
  - `fetch_packages(tools, repo_url, todo, index, dest_dir) -> dict` maps each failed NEVRA key to its `AcquireError`. It runs `FETCH_WORKERS` threads (`concurrent.futures.ThreadPoolExecutor`). Each package streams through `tools.fetch_file(repo_url + href, dest, size)`.
  - What's retried, `FETCH_TRIES` times, with `tools.sleep(FETCH_WAITS[i])` between: any `FETCH_FAILED` (HTTP 404 too, since a mirror mid-sync can miss a file briefly), and a file shorter than `primary.xml` says. After the last try the code is `DOWNLOAD_FAILED`. A file of the right size, or longer, is passed on to the checks and never retried.
  - `Tools.sleep(seconds)` calls `time.sleep`. `Tools.fetch_file` also maps `http.client.HTTPException` (for example `IncompleteRead`) to `FETCH_FAILED`.
- Behaviour for a whole-repo entry (`ledger.is_whole_repo(entry)`):
  - `whole_repo` together with `packages` or `advisories` is `BAD_ENTRY`. The schema forbids both; this is a second guard.
  - No `.asc` is `METADATA_SIGNATURE_REQUIRED`. So is `other-key`, when no metadata key is pinned. With one pinned, Task 6's rules apply.
  - The pins are every key in `parse_primary`'s index, as `nevra_text(k)`. An empty index is `METADATA_INVALID`.
  - Checks before any package download, each failing the whole entry: a non-sha256 checksum is `CHECKSUM_TYPE_UNSUPPORTED`. An unsafe href, a file name over 120 characters, or two packages with one file name is `METADATA_INVALID`. A NEVRA that doesn't match `RECORD_NEVRA_RE` is `NEVRA_UNSUPPORTED`.
  - A NEVRA whose `repo_pin_key(pid, t)` is in `sent` is skipped, added to `out.skipped`, and never fetched.
  - The rest go through `fetch_packages`. A failure becomes `out.fail_file("DOWNLOAD_FAILED", t, msg)`. Then each package goes through today's step-5 checks; the code is shared, not copied. The record's `tool` is `SELF_TOOL`.
  - Steps 6 (metadata) and 8a (key evidence) run every time. Evidence doesn't wait for a new package (plan's call 7).
- Test support: `FakeTools` gains `fail_times` (url to how many `FETCH_FAILED` raises come first), `short` (url to how many truncated bodies come first), `sleeps` and `sleep(s)`. A `threading.Lock` guards the counters and lists.

- [ ] **Step 1: Failing tests.** `whole_entry(**ver)` returns `{"id": "example-snap", …, "source": {"repo_url": REPO, "whole_repo": True}, "verification": …}` over `Base`'s repo (old nginx, new nginx, jq).
  - `test_every_listed_package_is_fetched_and_checked`: three package records, and their `nevra` set equals the three NEVRA texts. `tools.downloads == []` (no dnf). Each package URL is in `tools.fetched`. Each package's record has `tool == SELF_TOOL`.
  - `test_records_share_one_snapshot`: every record of the entry, package or metadata, has the same `repo_metadata`. It equals `{"revision": …, "repomd_sha256": sha(repo.repomd), "signature": "pinned-key"}`.
  - `test_unsigned_metadata_fails_the_entry` (`signed=False`) and `test_other_key_metadata_fails_the_entry` (an `ERRSIG` status): both give `METADATA_SIGNATURE_REQUIRED`, with no package URL fetched. `test_bad_metadata_signature_fails`: `BADSIG` gives `METADATA_SIGNATURE_INVALID`.
  - `test_download_error_is_retried`: `fail_times[jq_url] = 2`. jq gets its record, and `tools.sleeps == [5, 20]`.
  - `test_download_error_after_three_tries_fails_the_package`: `fail_times[jq_url] = 3`. Codes are `["DOWNLOAD_FAILED"]`, `out.file_failures == 1` and `tools.sleeps == [5, 20]`.
  - `test_short_file_is_retried` (Review Focus 2): `short[jq_url] = 1`. jq gets its record, and `sleeps == [5]`.
  - `test_wrong_hash_is_not_retried`: jq's bytes are changed, same length. Codes are `["DIGEST_MISMATCH"]` and `sleeps == []`.
  - `test_package_signed_by_another_key_fails`: `-Kv` with `NOKEY` gives `SIGNATURE_INVALID`.
  - `test_sent_packages_are_skipped`: `sent = {repo_pin_key("example-snap", jq): "drop-20261126-1-rpm"}`. jq's URL isn't fetched. `out.skipped == [(jq_text, key, "drop-20261126-1-rpm")]`. The metadata and `gpg-key` records are present.
  - `test_nothing_new_still_carries_metadata_and_key`: every NEVRA is sent. There are no package records. The `repomd`, `repomd-signature`, `primary` and `gpg-key` records are there.
  - `test_new_snapshot_sends_only_new_builds` (Review Focus 3): `sent` holds old nginx and jq. The repo now lists old nginx, jq and a new build. Only the new build is fetched. The old nginx and jq are skipped, and nothing fails for builds the repo no longer lists.
  - Review Focus 1, each before any package URL is fetched: `test_arch_the_record_schema_refuses_fails_before_download` (an `i686` package gives `NEVRA_UNSUPPORTED`), `test_two_packages_with_one_file_name_fail_before_download` (`METADATA_INVALID`) and `test_long_file_name_fails_before_download` (a 121-character name gives `METADATA_INVALID`).
  - `test_empty_primary_fails`: `METADATA_INVALID`. `test_whole_repo_with_advisories_is_a_bad_entry`: `BAD_ENTRY`.
  - `test_whole_repo_records_are_valid`: every record passes `assertValid`.
- [ ] **Step 2: Run** `bash <runner> acquire`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Keep the subset path's `dnf download` branch as it is. Add a docstring section on whole-repo entries, the retry policy and the new codes.
- [ ] **Step 4: Run** `bash <runner> acquire`. Expected: PASS, with every older test unchanged.
- [ ] **Step 5: Commit** `feat(acquire): acquire every package of a whole-repo rpm entry (#82)`.

### Task 8: `main` and the CI job for whole-repo entries

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/acquire_rpm.py` (`main`), `lab/seed/dmz-acquire/.gitlab-ci.yml` (`acquire-rpm`)
- Test: `lab/seed/dmz-acquire/tests/test_acquire_rpm.py` (class `Main`), `lab/seed/dmz-acquire/tests/test_ci.py`

**Interfaces:**
- Consumes: `acquire_repo(..., sent=)` and `Outcome.skipped` (Task 7); `ledger.repo_pin_key` (Task 4).
- Produces, in `main`, for a whole-repo entry:
  - It passes `sent=sent`.
  - It prints `SKIP <pid> <key> sent in <drop>` for each `out.skipped`, in S8's format.
  - It adds `{"id": pid, "key": ledger.repo_pin_key(pid, rec["nevra"]), "sha256": <hex>}` to `moved_pins` for each package moved into the drop.
  - An entry-level failure counts as 1 file. Subset entries keep today's code path.
- Produces, in the CI file: `acquire-rpm` gets `timeout: 3h`. Its comment adds one sentence on whole-repo entries: a snapshot each run, only new NEVRAs sent, metadata every time.

- [ ] **Step 1: Failing tests.**
  - `test_whole_repo_run_writes_pins_with_repo_keys`: with `--drop` and `--pins-out`, every pin key starts with `rpm-repo:example-snap:`. There's one pin per package record, each `sha256` equal to its record's digest. The file round-trips through `ledger.make_record`.
  - `test_whole_repo_second_run_skips_and_prints`: a `--sent` file holds two of the keys. Stdout has `SKIP example-snap rpm-repo:example-snap:<nevra> sent in drop-20261126-1-rpm` for each. Exit is 0. The drop has the repodata, the key evidence and one package.
  - `test_whole_repo_and_subset_on_one_url_keep_separate_keys`: the catalog has a subset entry (same `REPO`, jq pinned) and the whole-repo entry. `sent` holds only `rpm:<REPO>:<jq>`. The subset entry is skipped, and the whole-repo entry still fetches jq.
  - `test_bad_package_fails_the_run`: one `DIGEST_MISMATCH` exits 1. The CI template then pushes, seals and records nothing.
  - `test_whole_repo_drop_passes_the_drop_checks`: `drop.check_coverage` and `drop.check_evidence` pass on the drop.
  - `test_subset_entry_still_uses_dnf`: a subset entry beside a whole-repo entry still calls `dnf_download`, and its package records have `tool.name == "dnf"`.
  - In `test_ci.py`, `test_rpm_job_timeout`: `ci["acquire-rpm"]["timeout"] == "3h"`, and no other job's timeout changed.
- [ ] **Step 2: Run** `bash <runner> acquire`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(acquire): the rpm job sends a whole repo's new builds and records them (#82)`.

### Task 9: The vetting re-check: a pinned metadata key, and one package on disk at a time

**Files:**
- Modify: `lab/seed/vetting/bin/check_rpm.py` (`check_rpm_group`, `_packages_and_repodata`, docstring)
- Test: `lab/seed/vetting/tests/test_check_rpm.py`

**Interfaces:**
- Consumes: the vetting `evidence.FILES` with `gpg-metadata-key` (Task 5).
- Produces:
  - `check_rpm_group(items, entry, ctx)` keeps its signature. It reads `verification.metadata_gpg_fingerprint`.
  - When one is pinned, it loads the `gpg-metadata-key` evidence to `ctx.workdir/rpm-meta-key.asc`. That key's one primary fingerprint must equal the pin. It's imported into its own home, `ctx.workdir/rpm-gnupg-meta`. `_repomd_check(by, pin, home, get, ctx)` is then called with the metadata pin and that home.
  - With no metadata key evidence, the `repomd` check is `NOT_CHECKABLE` `NO_EVIDENCE` and the data files inherit it. Packages are still checked with the package key.
  - A metadata key file with the wrong primary key makes the `repomd` check `FAILED` `KEY_MISMATCH`.
  - Both new paths are removed in the `finally`.
  - Each package's fetched file is deleted right after its `rpmkeys -Kv` check (spec, "Vetting disk and time"). Repodata files are kept until the group ends, as today.
- Test support: `make_ctx` gains `meta_key=None`, which adds the evidence record and file. `FakeTools` gains `colons_by_file` (key file basename to `--show-keys` output).

- [ ] **Step 1: Failing tests.**
  - `test_pinned_metadata_key_verifies_repomd`: the entry pins `ALMA_PIN` and `metadata_gpg_fingerprint: REPO_FPR`. Both keys are in the evidence. `colons_by_file` gives each key its own listing. `verify-valid.txt` names `REPO_FPR`. Verdicts: repomd, primary and package all `("passed", None)`.
  - `test_metadata_key_verify_runs_in_its_own_home`: the `--verify` argv's `--homedir` ends in `rpm-gnupg-meta`. The only import into that home is `rpm-meta-key.asc`.
  - `test_missing_metadata_key_evidence_is_not_checkable`: repomd is `("not-checkable", "NO_EVIDENCE")` and the package is `("passed", None)`.
  - `test_metadata_key_mismatch_rejects_repomd`: repomd is `("rejected", "KEY_MISMATCH")` and the package is `("passed", None)`.
  - `test_each_package_is_deleted_after_its_check`: three packages. At each `rpmkeys -Kv` call, the work folder holds at most one package file. `assert_clean()` passes at the end.
  - Real gpg: `test_real_gpg_with_the_pinned_metadata_key_passes`. The `gpg-key` is `package-key.asc` with its own fingerprint, and the `gpg-metadata-key` is `repo-key.asc`. The entry pins both. repomd is `("passed", None)`.
  - The existing `test_repomd_other_key_not_checkable` and `test_real_gpg_with_only_the_package_key_is_not_pinned` pass unchanged.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): re-check a pinned metadata key, and free each package after its check (#82)`.

### Task 10: The check playbooks

**Files:**
- Modify: `lab/playbooks/acquire_rpm_checks.yml`
- Create: `lab/playbooks/acquire_snapshot_checks.yml`

**Interfaces:**
- Consumes: the record fields and output lines from Tasks 6 to 8.
- Produces, in `acquire_rpm_checks.yml`:
  - Its per-entry checks (AC1, AC3, AC4, AC7) cover subset entries only (entries with `source.packages`). It prints which whole-repo entries it left out.
  - AC3: an entry with `metadata_gpg_fingerprint` counts as signed, expects `pinned-metadata-key`, and the `repomd` record's `key_fingerprint` equals the metadata pin.
  - AC7: such an entry also has exactly one `gpg-metadata-key` record, with the metadata fingerprint, under `evidence/rpm/<id>/`.
  - `__must_fail_tests` adds `test_unsigned_metadata_fails_the_entry`, `test_other_key_metadata_fails_the_entry`, `test_download_error_after_three_tries_fails_the_package`, `test_wrong_hash_is_not_retried`, `test_pinned_metadata_key_but_signed_by_another_key_fails` and `test_metadata_key_fingerprint_mismatch`.
- Produces: `acquire_snapshot_checks.yml`. It's read-only and starts no pipeline. It takes `-e snapshot_entry=<id> -e snapshot_pipeline=<id> [-e snapshot_pipeline_2=<id>]`. For each pipeline, it reads the `acquire-rpm` job's log and its artifacts (`records/rpm/`, `pins-rpm.json`, `SHA256SUMS`), as `acquire_rpm_checks.yml` does. It asserts:
  - **S1:** the job succeeded, and its log has no `ERROR` line.
  - **S2:** every record of the entry has one `repo_metadata`, with signature `pinned-key` or `pinned-metadata-key`. Its pins with the prefix `rpm-repo:<entry>:` equal its package records, one to one, by `nevra` and `sha256`.
  - **S3:** `SHA256SUMS` lists every record's `drop_path`.
  - **S4** (with `snapshot_pipeline_2`): run 2 has the `repomd`, `repomd-signature` and `primary` records and the key evidence. Every key in its `SKIP` lines is one of run 1's pins. Its package records are exactly the NEVRAs that aren't.
  - **S5:** it prints the job's duration and the drop's size (the sum of `size_bytes`), for the notes.
  - Its header says what it proves and how to run it.

- [ ] **Step 1: Write both changes.**
- [ ] **Step 2: Syntax-check** both with `lab/run-tools.sh ansible-playbook --syntax-check <file>`, from `~/82-repo-snapshots-lab` (made with README step 2). Expected: no errors. No playbook runs against the lab here.
- [ ] **Step 3: Commit** `test(lab): checks for whole-repo snapshots and pinned metadata keys (#82)`.

### Task 11: Docs

**Files:**
- Modify: `catalog/README.md` ("An entry", "Acquisition records", "Rules the validator enforces", "Dependency closure check", "System manifests"), `catalog/CHANGING.md` ("Acquire commands by ecosystem / rpm", and a short section C, "A whole repository"), `lab/README.md` (the acquire section near the evidence bullet, and the ledger keys), `lab/seed/dmz-acquire/bin/README.md`, `docs/drops-downstream.md` (five roles), `docs/as-built/02-dmz-acquire.md`, `docs/as-built/04-vetting-recheck.md` (the #58 line), `cross-enclave-architecture.md` (the proof-of-concept notes near "RPM entries list exact builds", the "channel" paragraph, and the S3 acquire steps)

- [ ] **Step 1: Write.** Cover these points:
  - the two shapes, and when to use a whole repo;
  - why a whole repo needs a pinned signature on `repomd.xml`;
  - the metadata key pair, and the GitLab runner as the known case;
  - `pinned-metadata-key`, and the `gpg-metadata-key` role;
  - `rpm-repo:<id>:<nevra>` keys, and that `RESEND=<id>` clears only those;
  - the retry policy, and all or nothing;
  - that a whole-repo entry is listed with `channel`, never `pinned`;
  - the closure warning;
  - the measure's `--only` and `whole_repo_url`;
  - that the BaseOS snapshot is commented out, and how to turn it on.

  In as-built 02, change "whole repositories as snapshots (P1-F2-S9, not started)" to say it's built and proven once, and is off in the nightly. Leave the proof's numbers to Task 13. Plain words; each sentence 30 words or fewer.
- [ ] **Step 2: Check.** Run `python docs/as-built/check_pages.py` on Windows. Expected: exit 0. Run `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: whole-repo rpm entries and pinned metadata keys (#82)`. Push the branch (`git push`; retry up to 3 times if SSH times out).

### Task 12: LIVE, GATED. Deploy, prove on AlmaLinux 10.3 BaseOS, then turn it off

**Gates:** PR #61 is merged, and #57's live tasks are done on the lab. Joe has given the go-ahead. Never run a step between 01:40 and 02:20 UTC. Run Ansible with `lab/run-tools.sh` from `~/82-repo-snapshots-lab`, refreshed from the branch (README step 2) before each seed. Seed with `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit <host> -e '{"gitlab_seed_update":["<project>"]}' -e gitlab_seed_update_title="<title>"`. **Joe merges each MR**, or OKs `-e gitlab_seed_merge=true`.

- [ ] **Step 1: Measure BaseOS fresh** (spec 6.1). On the PXE VM, from the lab copy, run `catalog/sizing/run.sh --only almalinux-10-baseos-snapshot`. Check the new record: `package_count` about 1,104, `bytes` about 3.93 GB, and `arches` within `x86_64` and `noarch`. If any other arch shows, stop and report; the record schema refuses it. Copy `measured.json` and `SIZING.md` back, and commit `chore(sizing): measure the BaseOS snapshot (#82)`.
- [ ] **Step 2: Room and time.** Check that acquire01 has 20 GB or more free where its containers live, and vet-store01's Nexus has 10 GB or more free. Check that the acquire runner's `maximum_timeout`, if set, is 3 h or more. If any falls short, stop and ask Joe.
- [ ] **Step 3: MR 1, the catalog schemas** (dmz-git01, `catalog`). Title: "catalog: whole-repo entries and the metadata key (P1-F2-S9)". It carries Tasks 1 to 3 and 11's `catalog/` files: the schemas, tools, sizing and the comment-only entry. Its merge starts an acquire run with the old acquire code. Expected: green, nothing new. That run's catalog drop brings an import MR on vet-git01 (P1-F1-S5). Joe merges it too.
- [ ] **Step 4: MR 2 and MR 3** (vet-git01, `intake` then `vetting`). Each one's MR pipeline runs its unit tests. Expected: green. Joe merges.
- [ ] **Step 5: MR 4, the acquire code** (dmz-git01, `acquire`). Its `unit-tests` job must pass. Joe merges. This merge doesn't start a run.
- [ ] **Step 6: Turn the entry on, and pin GitLab's metadata key.** On the branch, uncomment the snapshot entry and add `size_bytes` from Step 1. In `gitlab-runner-rpm.yaml`, add `metadata_gpg_fingerprint: F6403F6544A38863DAA0B6E03F01618A51312F3F`. Also add `metadata_gpg_key_url`: the GitLab key URL whose file `gpg --show-keys` shows with exactly that primary fingerprint. Check that on the PXE VM first. Run `bash <runner> catalog`. Expected: PASS. Commit `feat(catalog): turn on the BaseOS snapshot for its proof; pin GitLab's metadata key (#82)`. Refresh the lab copy.
- [ ] **Step 7: Start the memory sampler** (spec 6.3). In the Windows PowerShell tool, in the background, every 10 s append the UTC time, `MemoryDemand` and `MemoryAssigned` of acquire01's VM to a CSV in the scratchpad. Find the VM's name with `Get-VM *acquire01*`. Stop the sampler when the rpm job ends. If Hyper-V can't be read, run `free -m` in a loop in the guest instead.
- [ ] **Step 8: MR 5, the entry** (dmz-git01, `catalog`). Merge it early enough that the run and vetting end well before 01:40 UTC. Its merge starts the acquire pipeline. That pipeline is **run 1**: the ledger skips every other rpm pin, so its rpm job takes only the snapshot. Note this in the PR as the one change from the spec's wording (the spec said `ACQUIRE_ONLY_RPM` for run 1; a merge-started run can't set it).
- [ ] **Step 9: Check run 1.** Run `acquire_snapshot_checks.yml -e snapshot_entry=almalinux-10-baseos-snapshot -e snapshot_pipeline=<id>`. Expected: S1 to S5 pass. Record the rpm job's run time, the drop size and acquire01's peak `MemoryDemand`. If run 1 or any of S1 to S5 fails, open MR 6 (the entry off) at once. Joe merges it before 01:40 UTC. Then debug. A failed run records nothing in the ledger, so the 02:00 nightly would download about 4 GB again and probably fail the same way.
- [ ] **Step 10: Intake and vetting** (spec 6.4). The intake (hourly at :17) loads the rpm drop into quarantine. Expected: `loaded` in its ledger. The run's catalog drop brings an import MR on vet-git01; Joe merges it, so vetting's catalog has the entry. Merge it between :17 and :47. The scheduled `vet-drops` run at :47 would otherwise find no entry for the drop and waste a long run. If the merge can't happen in that window, pause the `vet-drops` schedule until it merges. Then run the `vet-drops` pipeline by hand with `VET_AGAIN=<the rpm drop>`, and turn the schedule back on. Expected: every check of every item is `passed`. Record the vetting run time.
  - **Memory (review I1).** Vetting stages every file inside every RPM. A drop of about 1,104 packages could use more memory than the job has. Start a memory sampler on vet-git01, like Step 7's. Record the job's `INFO memory cap` line and its peak.
  - **Stop rule.** On `NoMemory`, a timeout, or a run longer than 2.5 h, pause the `vet-drops` schedule. Then stop and report to Joe. Don't retry by hand.
  - **Branch size (review M2).** S4's records add about 6 MB to the `vetting` branch. The limit before it needs a sparse checkout is 10 MB. Record the branch size afterwards.
  - Record the memory peak in the notes either way (Step 16), as input for the vetting sizing.
- [ ] **Step 11: Run 2** (spec 6.5). Run the acquire pipeline on `main` by hand with `DROP_PUSH=true`, `ACQUIRE_OCP=false` and `ACQUIRE_ONLY_RPM=almalinux-10-baseos-snapshot`. Run 2 must finish before 02:00 UTC. If the nightly runs first, its drop takes the new builds and S4 fails even though the code is right. Then pass the nightly's pipeline as run 1 in `acquire_snapshot_checks.yml`, or turn the entry off and repeat Steps 8 to 11 another day. Then run `acquire_snapshot_checks.yml` with both pipeline IDs. Expected: S4 passes. The drop carries the metadata, the key and only the builds that are new upstream. The intake loads it.
- [ ] **Step 12: Turn the entry off** (spec 6.6). On the branch, make the entry file comment-only again. Its header now records the size, package count, run times and peak memory from Steps 9 to 11. Commit `chore(catalog): comment out the BaseOS snapshot after its proof (#82)`, refresh the lab copy, and open **MR 6** (dmz-git01, `catalog`). Joe merges it before 01:40 UTC. If the nightly runs first, it sends only the snapshot's metadata and any new builds; note that.
- [ ] **Step 13: Regression and #58** (spec 6.7, acceptance criteria 6 and 7). With no whole-repo entry active, run `acquire_rpm_checks.yml` (its own check run, `DROP_PUSH=false`). Expected: every check passes for all six subset entries. AC3 shows `pinned-metadata-key` for `gitlab-runner-rpm`, and AC7 shows its `gpg-metadata-key` record.
- [ ] **Step 14: After the next 02:00 nightly,** confirm it's green. Its rpm ledger file, if any, holds no `rpm-repo:` key.
- [ ] **Step 15: Screenshots,** one to three, with `lab/tools/screenshots/`: the run-1 rpm job's summary line, the drop's folder in `quarantine-raw`, and the vetting verdict. No secrets visible. Save them under the vault's `screenshots/P1-F2-S9/`.
- [ ] **Step 16: Notes.** Add the size, package count, run times, peak memory and vetting time to [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md). Say that the peak memory feeds P1-F0-S7.

### Task 13: Record the proof, and the PR

**Files:**
- Modify: `docs/as-built/02-dmz-acquire.md` ("What was proven"), `lab/README.md` (one line of results)

- [ ] **Step 1: Write the proof's results:** the drop names, size, run times, peak memory, and that run 2 sent only the metadata and new builds. Run `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: record the BaseOS snapshot proof (#82)` and push.
- [ ] **Step 4: Open the PR.** Write the body to a scratchpad file and run `gh pr create --base main --title "feat(acquire): whole-repo rpm snapshot entries and pinned metadata keys" --body-file <file>`. The body covers what changed, the MR order used, the plan's calls, and the run-1 wording change. It has `Closes #82` and `Closes #58`, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

---

## Self-review

- **Spec coverage:**
  - Goals 1 and 3: Tasks 1 and 7. Goal 2: Tasks 1, 6 and 9. Goal 4: Task 7.
  - Goal 5: Task 7 (`test_records_share_one_snapshot`) and Task 10 (S2). Goal 6: Tasks 4, 7 and 8.
  - Goal 7: Tasks 2, 3, 5 and 9. The intake needs one map entry (Task 5) for the new evidence role, which the spec gives S9.
  - Goals 8 and 9: Task 12.
  - Spec section 5's table: Tasks 1 to 3, 5, 9 and 11.
  - The proof, spec section 6: Task 12, Steps 1 and 8 to 13.
  - Acceptance criteria 1 to 7: Tasks 1, 6, 7, 8 and 12 (Step 13). Criteria 8 to 10: Task 12.
  - All or nothing: Task 8 (`test_bad_package_fails_the_run`). Vetting disk: Task 9.
- **Names:** these are spelled the same in every task where they appear:
  - `is_whole_repo`, `repo_pin_key`, `repo_key_prefix` and `_resend_prefixes`;
  - `fetch_packages`, `Outcome.skipped`, `FETCH_TRIES`, `FETCH_WAITS` and `FETCH_WORKERS`;
  - `gpg-metadata-key`, `pinned-metadata-key` and `METADATA_SIGNATURE_REQUIRED`;
  - `almalinux-10-baseos-snapshot` and `acquire_snapshot_checks.yml`.
- **Known differences from the spec:**
  - The intake changes by one map entry, where the spec expected no change.
  - Run 1 is the merge-started pipeline, not an `ACQUIRE_ONLY_RPM` run.
  - The spec counts eight RPM entries; that includes the two comment-only full-reposync files. Six are active.
