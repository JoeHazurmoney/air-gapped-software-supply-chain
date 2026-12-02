# Drops carry the vendor evidence (P1-F4-S1 Part A, issue #57) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each acquire job puts the vendor evidence it already fetched into its drop, and the intake loads it to quarantine, so the vetting job can re-check signatures and pins inside the enclave.

**Architecture:** Evidence files live under `evidence/<eco>/<name>/` in the drop. Each one has its own acquisition record (`ecosystem: "evidence"`), written to `records/<eco>/`. So the one-to-one rule is the same rule: every file under `content/` or `evidence/` has exactly one record. The intake accepts `evidence/` in its layout check and puts each file in `quarantine-raw` at `drops/<drop>/evidence/...`, beside the drop's records.

**Tech Stack:** Python 3 (`unittest`, PyYAML, jsonschema in the job images), cosign v3.1.4 (the version `lab/images/acquire-tools/Containerfile` pins) and skopeo in `acquire-tools`, Ansible check playbooks.

**Spec:** `docs/superpowers/specs/2026-11-24-p1-f4-s1-recheck-design.md`, section "The gap: drops don't carry the vendor's evidence" (Part A). Part B (the vetting job) is another plan and reads what this one writes.

## Evidence contract (what Part B reads)

No Part B plan existed when this was written, so this section is the contract. If Part B's plan disagrees, change both before building.

- Path: `evidence/<eco>/<name>/<file>`. `<name>` is the product id for rpm. For oci it is `<product id>--<digest16>`, the same name as the image's folder under `content/oci/`, because one entry can pin several images.
- One record per file in `records/<eco>/<name>--<role>.json` (rpm: `<pid>--<role>.json`). It has `ecosystem: "evidence"`, `evidence_for` (`oci` or `rpm`), `evidence_role`, `product_id`, `drop_path`, and `digest` (the file's own `sha256:`).
- Vetting finds an item's evidence by `product_id` and `drop_path` in the records. The records are a map, never proof.
- Roles and files:

| Kind | Role | File | What vetting checks it against |
|---|---|---|---|
| oci, every image | `index-manifest` | `index-manifest.json` | its bytes hash to the pinned digest; it names the stored platform digest |
| oci `cosign-key` | `cosign-key` | `cosign.pub` | sha256 equals the catalog's `cosign_key_sha256` |
| oci `cosign-key` | `cosign-signature` | `cosign-signature.json` | `cosign download signature` output, one JSON object per line (`Base64Signature`, `Payload`). The payload names the pinned digest. Verified offline with `cosign verify-blob --key cosign.pub --signature <b64> --insecure-ignore-tlog` (Task 4's spike confirms the flags under cosign v3.1.4; P1-F4-S1 Task 2 runs the same spike in vet-tools) |
| rpm, every entry with a new package | `gpg-key` | `gpg-key.asc` | primary fingerprint equals the catalog's `gpg_fingerprint` |

- Not carried, and why: raw `sha256` files need nothing. `clamav-db` needs nothing, because a `.cvd` holds its own Talos signature. `grype-db` already sends its listing as a file with a record. `cosign-keyless` images carry only `index-manifest`: offline keyless needs a trust root and a Rekor bundle, which this story does not build. Vetting marks those `not-checkable`.
- Entries already sent (the ledger skips them) get no evidence. Only new drops carry it. To vet an old item properly, resend it (S8's `RESEND`).
- An rpm entry with no new package adds no key, so no evidence-only drop is made.

## Global Constraints

- Unit tests run in the job images on the PXE VM, never on Windows Python (no PyYAML there).
- RHEL-family host scripts use the distro's `python3` and dnf libraries. The job code here runs in `acquire-tools` and `intake-tools` containers, as today.
- Gateway path rule `intake_path_regex`: at most 8 segments, each `[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}`. `drop.check_path` already enforces it; evidence names must pass it.
- A drop is complete only with its `SHA256SUMS`. Evidence files are listed in it like any file.
- The intake rejects with a code and the file list, as `verify.Reject` does. A failed evidence fetch fails that image or entry with a coded `ERROR`; no half-evidence is ever written.
- **The DMZ acquire pipeline is frozen until P1-F2-S8's live proof.** Tasks 7 and 8 change dmz-git01 and wait for S8's proof and Joe's go-ahead. Never run them across 02:00 UTC. Joe merges every GitLab MR.
- Disk on the lab is limited. Measure before the live runs; evidence is small, but the live runs download images.
- Writing: 8th-grade level, sentences of 30 words or fewer, no mention of government or military.

## Review Focus

1. A stray file under `evidence/` with no record: the intake rejects `UNCOVERED_FILE`. Pinned in Tasks 2 and 3.
2. An evidence record whose `digest` differs from the file's listed hash, or whose `evidence_for` or folder does not match: rejected `EVIDENCE_MISMATCH`. Task 3.
3. One file named by two records: `DOUBLY_COVERED_FILE`. Tasks 2 and 3.
4. An rpm entry where every package was already sent: no key, so no evidence-only drop. Task 5.
5. Two images of one product in one run: their evidence folders must not collide. Task 4.

---

### Task 1: Test runner, and the design in the repo

**Files:**
- Create: `.superpowers/sdd/2026-11-24-57-drop-evidence/run-tests.sh` (git-excluded)
- Already committed with this plan: `docs/superpowers/specs/2026-11-24-p1-f4-s1-recheck-design.md`

**Interfaces:**
- Produces: `bash .superpowers/sdd/2026-11-24-57-drop-evidence/run-tests.sh [acquire|catalog|intake|all]`, exit 0 when all pass.

- [ ] **Step 1: Copy `C:\Users\user\Documents\claude-code\asc-p1-f2-s8-changed\.superpowers\sdd\2026-11-24-p1-f2-s8-changed\run-tests.sh`** to the path above. Change `WT` to `/c/Users/user/Documents/claude-code/asc-57-drop-evidence` and every `~/s8-test` to `~/57-drop-evidence-test`.
- [ ] **Step 2: Run `bash <that file> all`** on the branch as it is. Expected: every suite passes. This is the baseline. If the PXE VM's address changed, set `PXE_IP`.

---

### Task 2: Schema, the evidence module, and the DMZ-side drop checks

**Files:**
- Modify: `catalog/schema/acquisition-record.schema.json`
- Create: `lab/seed/dmz-acquire/bin/evidence.py`, `lab/seed/dmz-acquire/tests/test_evidence.py`
- Modify: `lab/seed/dmz-acquire/bin/drop.py` (`scan_part`, `check_coverage`, `_cmd_seal`, module docstring)
- Test: `lab/seed/dmz-acquire/tests/test_drop.py`, and any schema test under `catalog/tools/tests/` that lists the ecosystems

**Interfaces:**
- Produces, in `evidence.py`:
  - `ROLES = ("index-manifest", "cosign-key", "cosign-signature", "gpg-key")`
  - `FILES = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub", "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc"}`
  - `evidence_record(parent: dict, role: str, name: str, data: bytes, source_url: str, verification: dict, tool: dict) -> dict`. `parent` supplies `ecosystem`, `product_id`, `catalog_commit` and optional `job`. Sets `ecosystem="evidence"`, `evidence_for=parent["ecosystem"]`, `evidence_role`, `digest="sha256:"+sha256(data)`, `size_bytes=len(data)`, `acquired_at` (UTC now), `drop_path="evidence/<evidence_for>/<name>/<FILES[role]>"`.
  - `place(drop_dir: str, record: dict, data: bytes, record_name: str) -> None`. Writes `data` at `drop_path` under `drop_dir` and the record JSON at `drop_dir/records/<evidence_for>/<record_name>`. Creates folders.
- Consumes: nothing from other tasks. Tasks 4 and 5 use `evidence_record` and `place`.

- [ ] **Step 1: Failing schema tests** in `test_evidence.py`. Build one record per role and validate it with `jsonschema` against the schema, as `record_validator` does in `acquire_oci.py`. Assert: all four validate; `ecosystem: "evidence"` with no `evidence_role` fails; an unknown role fails; a `drop_path` starting `evidence/` is accepted; `content/` and `records/` still are.
- [ ] **Step 2: Failing module tests.** `test_evidence_record_fields` (digest, size, and `drop_path == "evidence/oci/a--0123456789abcdef/cosign.pub"`), `test_place_writes_file_and_record` (in a temp folder).
- [ ] **Step 3: Failing drop tests** in `test_drop.py`: `test_scan_part_allows_evidence_of_own_eco`, `test_scan_part_refuses_other_eco_evidence` (`OUTSIDE_PART`), `test_coverage_evidence_ok`, `test_coverage_uncovered_evidence_file` (`UNCOVERED_FILE`), `test_coverage_evidence_doubly_covered` (`DOUBLY_COVERED_FILE`), `test_seal_allows_evidence_paths`.
- [ ] **Step 4: Run** `run-tests.sh acquire`. Expected: the new tests FAIL.
- [ ] **Step 5: Schema.** Add `"evidence"` to the `ecosystem` enum. Allow `evidence/` in the `drop_path` pattern. Add `evidence_for` (`oci` or `rpm`) and `evidence_role` (the four roles). Add an `allOf` entry: `ecosystem == evidence` requires `evidence_for`, `evidence_role`, `size_bytes`. The `oci`, `rpm` and `raw` conditions key on their own ecosystem, so evidence records skip them.
- [ ] **Step 6: Implement `evidence.py`** as in Interfaces. Copy the small hash and time helpers from `acquire_oci.py`; the scripts do not import each other.
- [ ] **Step 7: `drop.py`.** `scan_part` and the `_cmd_seal` allow-list accept `evidence/<eco>/`. `check_coverage` treats `content/` and `evidence/` files alike: each needs exactly one owning record. Update the docstring's tree to show `evidence/<eco>/`.
- [ ] **Step 8: Run** `run-tests.sh all`. Expected: PASS.
- [ ] **Step 9: Commit** `feat(acquire): evidence records and the drop checks for evidence/ (#57)`.

---

### Task 3: The intake accepts and loads evidence

**Files:**
- Modify: `lab/seed/intake/bin/verify.py` (`check_coverage`, new `check_evidence`), `lab/seed/intake/bin/intake_drop.py` (`check_drop`, `load_drop`)
- Test: `lab/seed/intake/tests/test_verify.py`, `lab/seed/intake/tests/test_run.py`

**Interfaces:**
- Produces: `verify.check_evidence(listed: list[tuple[str, str]], records: dict[str, dict]) -> None`. Raises `Reject("EVIDENCE_MISMATCH", "evidence records do not match their files", [record paths])` when an `ecosystem == "evidence"` record has a `digest` other than `sha256:<listed hash of its drop_path>`, a `drop_path` outside `evidence/<evidence_for>/`, or a role not in the four. `listed` is the `(path, sha256)` list from `SHA256SUMS`.
- Produces: `load_drop` also puts every `evidence/` file at `drops/<drop>/<path>` in `quarantine-raw`, and `index.json` gains `"evidence": {path: "drops/<drop>/<path>"}`.
- Consumes: the record shape from Task 2.

- [ ] **Step 1: Failing tests in `test_verify.py`.** `test_layout_accepts_evidence` (a covered `evidence/oci/x/cosign.pub` passes; the same path with no record raises `UNCOVERED_FILE`; `other/x` still raises `BAD_LAYOUT`), `test_evidence_doubly_covered`, `test_check_evidence_ok`, `test_check_evidence_digest_differs`, `test_check_evidence_wrong_folder`, `test_check_evidence_unknown_role`, `test_check_evidence_ignores_other_records`, `test_image_folders_ignores_evidence_records` (an evidence record with `evidence_for: "oci"` is not an image folder).
- [ ] **Step 2: Failing test in `test_run.py`.** `test_load_drop_puts_evidence_beside_records`: a drop with one raw file and one evidence file. The fake Nexus saw `put("quarantine-raw", "drops/<drop>/evidence/oci/x/cosign.pub", ...)`, and the index lists it. The hash-keyed loop must not also put it under `sha256/...`.
- [ ] **Step 3: Run** `run-tests.sh intake`. Expected: FAIL.
- [ ] **Step 4: Implement.** In `verify.check_coverage` the layout prefixes become `("content/", "records/", "evidence/")` and the owner count covers `content/` and `evidence/` paths. Add `check_evidence`. `check_drop` calls it after `check_coverage`. In `load_drop`, skip `evidence/` in the hash-keyed loop, put each at `base + path`, and add the index key. The put of `index.json` stays last.
- [ ] **Step 5: Run** `run-tests.sh intake`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(intake): accept evidence/ and load it to quarantine-raw (#57)`.

---

### Task 4: Image evidence (acquire_oci)

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/acquire_oci.py` (`Tools`, `verify_signature`, `acquire_image`, `main`)
- Test: `lab/seed/dmz-acquire/tests/test_acquire_oci.py`

**Interfaces:**
- Consumes: `evidence.evidence_record`, `evidence.place` (Task 2).
- Produces: `Tools.download_signature(image: str) -> bytes` (runs `cosign download signature <image>`; error code `EVIDENCE_FAILED`). `acquire_image(...)` now returns `(record, evidence)`, where `evidence` is a list of `(role, data: bytes, verification: dict, tool: dict)`. Test callers unpack the pair.
- `verify_signature` also returns the key bytes it already fetched, as `_key_bytes`. `acquire_image` pops that key before it builds the record.

- [ ] **Step 1: Failing tests.** Extend the file's fake tools (read their style first).
  - `test_digest_entry_carries_index_manifest_only`: bytes equal `inspect_raw`'s and hash to the pin.
  - `test_cosign_key_entry_carries_three`: roles `index-manifest`, `cosign-key`, `cosign-signature`; key bytes hash to `cosign_key_sha256`; signature bytes are what `download_signature` returned.
  - `test_keyless_entry_carries_index_manifest_only`.
  - `test_signature_download_failure_fails_image`: `EVIDENCE_FAILED`, and no record.
  - `test_main_drop_writes_evidence_and_records`: with `--drop`, the drop has `evidence/oci/<pid>--<digest16>/...` and a record per file in `records/oci/`, and the drop passes `drop.check_coverage`.
  - `test_main_without_drop_writes_no_evidence`.
  - `test_two_images_one_product_do_not_collide`.
  - `test_failed_image_leaves_no_evidence`: a `DROP_FAILED` or `RECORD_INVALID` image removes its evidence files and records.
- [ ] **Step 2: Run** `run-tests.sh acquire`. Expected: FAIL.
- [ ] **Step 3: Spike, ten minutes, in the `acquire-tools` image only.** Confirm cosign v3.1.4 `download signature` prints the signature for the almalinux-bootc pin, and that `cosign verify-blob --key cosign.pub --signature <b64> --insecure-ignore-tlog <payload file>` passes with no network (`podman run --network none`). If the flags differ, change the contract table and the test, and say so in the PR. Nothing is written to the lab.
- [ ] **Step 4: Implement.** `acquire_image` builds the evidence list: the `raw` bytes from `inspect_raw` (already hash-checked by `check_fetched`), then, for `cosign-key`, the key and `tools.download_signature(f"{repo}@{pinned}")`. In `main`, with `--drop`, after the layout and record move, call `evidence.place` for each item with `name = f"{pid}--{digest16}"` and record name `f"{name}--{role}.json"`. Validate each evidence record against the schema first. On any failure, remove the image's files and records, as the `DROP_FAILED` path does. Evidence records carry the image's verification block; for `index-manifest` it is `digest` with `unsigned-digest-pinned`.
- [ ] **Step 5: Run** `run-tests.sh all`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(acquire): oci drops carry the index manifest, cosign key and signature (#57)`.

---

### Task 5: RPM evidence (acquire_rpm)

**Files:**
- Modify: `lab/seed/dmz-acquire/bin/acquire_rpm.py` (`acquire_repo`, `main`)
- Test: `lab/seed/dmz-acquire/tests/test_acquire_rpm.py`

**Interfaces:**
- Consumes: `evidence.evidence_record` (Task 2).
- Produces: `Outcome.records` gains one more `(name, record, local_path)` for the key. `name = "gpg-key.json"`, `local_path` is the `pinned-key.asc` already on disk, role `gpg-key`, verification `{"method": "gpg", "result": "verified", "tool": <gpg>, "key_url", "key_fingerprint"}`. It is added only when the outcome has at least one package or repodata record.
- In `main`, a record with `evidence_role` gets `drop_path = evidence/rpm/<pid>/gpg-key.asc` instead of the `content/rpm/...` path. It is moved and written like the others.

- [ ] **Step 1: Failing tests.** Extend the file's fake tools.
  - `test_key_record_added_with_new_packages`: role `gpg-key`, digest equals the key file's hash, fingerprint equals the pin.
  - `test_no_key_record_when_every_pin_skipped`: no key record (Review Focus 4).
  - `test_main_drop_puts_key_under_evidence`: `evidence/rpm/<pid>/gpg-key.asc` and `records/rpm/<pid>--gpg-key.json` exist, the drop passes `drop.check_coverage`, and the key adds no `moved_pins` entry.
  - `test_key_record_is_not_counted_as_a_package`: the `"nevra" in rec` branches ignore it.
- [ ] **Step 2: Run** `run-tests.sh acquire`. Expected: FAIL.
- [ ] **Step 3: Implement** in `acquire_repo` after the package and repodata records are collected, and in `main`'s drop-path line. Keep the record name distinct from the package record names.
- [ ] **Step 4: Run** `run-tests.sh all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(acquire): rpm drops carry the vendor's public key (#57)`.

---

### Task 6: Regression for raw and feeds, CI, and the check playbooks

**Files:**
- Test: `lab/seed/dmz-acquire/tests/test_acquire_raw.py`, `lab/seed/dmz-acquire/tests/test_ci.py`
- Modify: `lab/playbooks/acquire_oci_checks.yml`, `lab/playbooks/acquire_rpm_checks.yml`, `lab/playbooks/intake_drop_checks.yml`, `lab/playbooks/files/make_test_drop.py` (the synthetic-drop tool the intake checks use)

**Interfaces:**
- Consumes: the evidence contract above.

- [ ] **Step 1: Tests.** `test_raw_and_feed_drops_have_no_evidence` (raw acquire output has no `evidence/` path and no evidence record). `test_ci_artifacts_cover_evidence_records` (the CI file's artifact paths still include `records/`, where evidence records live, and `drop.py part` still scans `/tmp/drop`). Run `run-tests.sh all`.
- [ ] **Step 2: `acquire_oci_checks.yml`.** Add AC5. For each oci record in the job's artifacts, an evidence record exists per expected role (`index-manifest` for all; key and signature for `cosign-key` entries). Each `drop_path` is under `evidence/oci/`. The drop's `SHA256SUMS` at the intake lists those files. Copy how AC4 reads `records/oci/` artifacts. Update the header list.
- [ ] **Step 3: `acquire_rpm_checks.yml`.** The same for `gpg-key`, once per entry with new packages. Its fingerprint equals the catalog's.
- [ ] **Step 4: `intake_drop_checks.yml` and `make_test_drop.py`.** The good synthetic drop carries an evidence file and its record. Add two rejected synthetic drops: a stray `evidence/` file (`UNCOVERED_FILE`) and an evidence record with a wrong digest (`EVIDENCE_MISMATCH`). Check the good drop's evidence file is in `quarantine-raw` at `drops/<drop>/evidence/...` and in its `index.json`, and the rejected drops put nothing into quarantine. Number them after the last existing check and update the header list.
- [ ] **Step 5: Syntax-check** each playbook with `lab/run-tools.sh ansible-playbook --syntax-check <file>` from a lab copy on the PXE VM (lab/README step 2). Expected: no errors. No playbook runs here.
- [ ] **Step 6: Commit** `test(lab): checks for evidence in drops and at the intake (#57)`.

---

### Task 7 (LIVE, GATED): Deploy to the DMZ and the vetting enclave

**Waits for S8's proof, the rest of the stack (#51, #50, #56) deployed, and Joe's go-ahead. Never across 02:00 UTC.**

- [ ] **Step 1: Make a lab copy** with README step 2, in `~/57-drop-evidence-lab` on the PXE VM.
- [ ] **Step 2: Stack check.** Confirm the stack's check playbooks pass. If not, stop and tell Joe.
- [ ] **Step 3: Seed.** Run `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml` for dmz-git01's acquire project and for vet-git01's intake project. Each opens an MR. **Joe merges both.** Merge the acquire MR in a quiet window: a catalog merge on dmz-git01 starts an acquire run.
- [ ] **Step 4: Run** `acquire_oci_checks.yml`, `acquire_rpm_checks.yml` and `acquire_drop_checks.yml`. Expected: pass, including the new evidence checks, with no regression.

### Task 8 (LIVE, GATED): The live proof

**Same gate as Task 7.**

- [ ] **Step 1: Run** `intake_drop_checks.yml`. Expected: all checks pass, including the new evidence ones.
- [ ] **Step 2: One real drop of each kind.** Resend one `cosign-key` image entry (almalinux-bootc) and one rpm entry with S8's `RESEND`. Expected: each drop carries its evidence, and the intake loads it to `quarantine-raw` under `drops/<drop>/evidence/`.
- [ ] **Step 3: Hand over to P1-F4-S1.** When Part B is deployed, its acceptance test 3 must pass on these drops: images and RPMs `passed`; a drop with a swapped key or a mismatched index `rejected`. Record the drop names in the PR.
- [ ] **Step 4: Screenshots**, one to three, with `lab/tools/screenshots/`: the intake job log showing evidence loaded, and the `quarantine-raw` evidence folder. No secrets visible.

### Live results (2026-11-26)

| Step | Result |
|---|---|
| Task 7 step 2, stack check | `lab_health.yml` 7 hosts ok; `acquire_runner_checks.yml` ok=89 failed=0 |
| Task 7 step 3, seed | vet intake !8, then dmz acquire !15, merged 19:18 UTC |
| Found live, fix 1 | `unit-tests` failed on dmz-git01: `test_evidence.py` opened a repo-only schema path at import. Fix `1ee931a` (dmz acquire !16) |
| Found live, fix 2 | `acquire-rpm` and `acquire-oci` failed `RECORD_INVALID`: the plan seeded no schema. dmz catalog !24 (schema +17/-2, README +23); it crossed as vet catalog !28 |
| Task 7 step 4 | `acquire_oci_checks` ok=41, `acquire_rpm_checks` ok=59, `acquire_drop_checks` ok=119, all failed=0 |
| Task 8 step 1 | `intake_drop_checks.yml` ok=335 failed=0; evidence checks 15 and 16 ran |
| Task 8 step 2 | Acquire run 180 (`RESEND=almalinux-bootc-10.3,gitlab-runner-rpm,gitlab-runner-image`, played through the `acquire drop checks` schedule) sealed `drop-20261126-180-oci` (7 evidence files) and `-rpm` (the gpg key). Intake #453 loaded both, evidence under `drops/<drop>/evidence/` |
| Task 8 step 3, positive | Vetting #457: `180-oci` 3 passed (both bootc pins with the cosign check; the runner image); `180-rpm` 2 passed (repodata `not-checkable NO_VENDOR_SIGNATURE`) |
| Task 8 step 3, negative | New `vetting_checks.yml --tags negative-evidence` (`af5a5bb`): `drop-20261126-7232936-rpm` 4 rejected `KEY_MISMATCH` (pipeline 464); `drop-20261126-6232936-oci` 1 rejected `NOT_PINNED`, 2 passed (pipeline 466); drop check passed on both |
| Task 8 step 4 | Vault `screenshots/P1-F4-S1/` 04-06, and the deck's retakes 16b and 17b |

Lessons: run the acquire suite in dmz-git01's layout before a seed MR. A schema change under `catalog/` needs its own dmz catalog MR in the deploy task.

### Task 9: Docs and the PR

**Files:**
- Modify: `catalog/README.md` (record fields), `lab/seed/dmz-acquire/bin/README.md`, `docs/drops-downstream.md`, `lab/README.md` if it lists the drop layout, and any docstring that still says "content/ and records/" only.

- [ ] **Step 1: Update the docs** to describe `evidence/`, the four roles, the record fields, the "only new drops carry it" rule and the keyless gap. Plain words, short sentences.
- [ ] **Step 2: Run** `run-tests.sh all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: drops carry vendor evidence (#57)`, push, and write the PR body to a file in the scratchpad.
- [ ] **Step 4: `gh pr create --base 56-p1-f1-s5-catalog-inward --title "feat(acquire): drops carry the vendor evidence that vetting re-checks" --body-file <file>`.** The body says what changed, which tasks are live and gated, and `Closes #57`, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
