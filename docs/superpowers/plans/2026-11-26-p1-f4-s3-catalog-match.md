# P1-F4-S3 Catalog Match Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every item the vetting job checks gets one `catalog-match` check against vet-git01's merged `catalog`. An item the catalog doesn't name is `rejected`, and the rest of the drop proceeds.

**Architecture:**
- A small module, `match.py`, makes the `catalog-match` check and its identity fact. Each ecosystem checker (`checks.py`, `check_oci.py`, `check_rpm.py`, `check_ocp.py`) adds that check from facts it already holds. So nothing is fetched twice.
- `check_group` makes sure every item ends with exactly one `catalog-match`. `vet_drop` copies its fact into a new item field, `catalog_match`.
- `drop_map` gains a coverage guard. `vet_drops` gains a wait while a catalog import that could affect a drop is in review.

**Tech Stack:** Python 3.12 in `vet-tools` (standard library plus PyYAML), `unittest`, GitLab CE CI on vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-26-p1-f4-s3-catalog-match-design.md` (approved by Joe, 2026-11-26). Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Base.** Written against `main` at `a47a663`, whose `lab/seed/vetting/` equals #57's (`818bd7d`). Start only after PR #61 (#57, on #56) has merged: Task 8 reads #56's `imports/` records and `.dmz-import`. Merge `main` into `86-p1-f4-s3-catalog-match`, then re-check each task's **Interfaces** against the merged code. If something named here no longer exists, stop and report. Don't write around it.
- **Siblings.** S2 (#85), S4 (#87) and S9 (#82) may merge before this. Default order: S2, then S3, then S4. If S2 has merged, its per-item check goes **before** `catalog-match`. If S9 has merged, the header read (Task 4) goes between `rpmkeys -Kv` and S9's per-package delete. Re-read both after the merge.
- **The rule this plan protects:** `catalog-match` is always the **last** check of an item, and every item has exactly one. S1's codes keep deciding the verdict code where S1 already fails an item.
- **Identity comes from the bytes,** never from the DMZ record: the signed RPM header, the stored digest, the file's hash.
- **Job image:** `vet-tools`, AlmaLinux 10, Python 3.12, standard library plus PyYAML. No new tool and no image rebuild. No pip. Host scripts use the distro's `python3`.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python (it has no PyYAML). Use `.superpowers/sdd/2026-11-26-86-catalog-match/run-tests.sh` (Task 1). `python docs/as-built/check_pages.py` may run on Windows.
- **Faults versus verdicts,** as S1: a failed match is a verdict; a tool that won't run is a `ToolError` (no verdict, the next run tries again).
- **Verdict file** stays `schema: 1`; `catalog_match` is added, not changed.
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Joe merges, or OKs `-e gitlab_seed_merge=true`. Never run a DMZ change or a check run between **01:40 and 02:20 UTC**. Avoid **:47 to :58** (vetting) for vetting changes, and **:17 to :30** (intake).
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/86-catalog-match-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`). Don't contact the lab before Task 11.
- **Disk and RAM** (P.17): S3 adds no downloads. Parse `primary.xml` as a stream (`iterparse`).
- **Commits:** Conventional Commits ending in `(#86)`, a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file with a unique name, under the scratchpad, and use `git commit -F`. `git push`: retry up to 3 times if SSH port 22 times out.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **The match fact rides on the `Check`.** `verdict.Check` gains `match: dict | None = None`, left out of `to_json`. `vet_drop` reads it from the `catalog-match` check. No checker returns a new type.
2. **A missing match is not silent.** If a checker returns no `catalog-match`, `match.ensure` adds `not-checkable METHOD_NOT_SUPPORTED`. Two of them is a bug (`ERROR BUG`).
3. **The coverage guard is `BAD_MAP`,** reusing S1's code, with the unindexed paths.
4. **`VET_CATALOG_WAIT_HOURS`** is a `.gitlab-ci.yml` variable, default `"168"`. No playbook change.
5. **The OpenShift follow-up** (walk to related images) is filed as a GitHub issue in Task 10, labels `phase-1`, `feature:P1-F4`.
6. **The live negative test reuses real quarantine bytes:** a real pinned raw file, and a real AlmaLinux package from another entry. No content is brought in from outside.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A real NEVRA the format rule gets wrong:** an epoch of 0 (left out), an epoch above 0 (`gdbm-1:1.23-12.el10_0.x86_64`), a release with `alma` in it, a `noarch` package. Each must equal the catalog's own spelling. Task 4.
2. **A stray item in a group must not change its neighbours.** A drop with one extra RPM, signed by the pinned key, leaves the other packages, the `key` check and the repo metadata exactly as without it. Task 4, and the drop level in Task 1.
3. **Supporting files of real entries** must match: `syft`'s `.sigstore.json`, `oc-mirror-client`'s `sha256sum.txt.gpg`, `grype-db`'s `latest.json`. A false reject here breaks live AC6. Task 2.
4. **The wait must not hold the daily feed drops** when the pending change doesn't touch their products. Task 8.
5. **A hostile DMZ name or record can't buy a pass or an endless wait.** A drop named to sort after a pending catalog drop still has the 168-hour cap. A record's `nevra` that differs from the header is rejected. Tasks 4 and 8.

---

## File Structure

- Create: `lab/seed/vetting/bin/match.py`: the `catalog-match` check, its constructors, `ensure`, and `nevra_string`.
- Create: `lab/seed/vetting/bin/primary.py`: `decompressed` and `parse_primary`, copied from `acquire_rpm.py`.
- Modify: `lab/seed/vetting/bin/verdict.py` (`Check.match`), `checks.py`, `check_oci.py`, `check_rpm.py`, `check_ocp.py`, `drop_map.py`, `vet_drops.py`, `tools.py` (`parse_rpm_query`), `gitrepo.py` (`read_text`), `.gitlab-ci.yml`, `README.md`.
- Tests: `lab/seed/vetting/tests/test_match.py` (new), `test_primary.py` (new), `test_wait.py` (new), and the existing `test_checks.py`, `test_check_oci.py`, `test_check_rpm.py`, `test_check_ocp.py`, `test_drop_map.py`, `test_run.py`, `test_tools.py`, `test_gitrepo.py`.
- Modify: `lab/playbooks/vetting_checks.yml` (tags `match`, `extra`), `lab/playbooks/files/make_vet_test_drop.py` and its test.
- Docs: `cross-enclave-architecture.md` (data plane stage 4), `docs/as-built/04-vetting-recheck.md`, `docs/drops-downstream.md` (question 3), `docs/trust-gates-and-evidence.md`.

---

### Task 1: The test runner, the `catalog-match` check and the item field

**Files:**
- Create: `.superpowers/sdd/2026-11-26-86-catalog-match/run-tests.sh`, `lab/seed/vetting/bin/match.py`, `lab/seed/vetting/tests/test_match.py`
- Modify: `lab/seed/vetting/bin/verdict.py`, `checks.py` (`_check_item`, `check_group`), `vet_drops.py` (`vet_drop`)
- Test: `test_checks.py`, `test_run.py`

**Interfaces:**
- Produces, in `verdict.py`: `Check.match: dict | None = None` (last field; `to_json` unchanged).
- Produces, in `match.py`:
  - `CHECK = "catalog-match"`; `BY = ("nevra", "digest", "sha256", "file-name", "metadata", "listing", "ocp")`.
  - `passed(entry_id: str, by: str, value: str, detail: str) -> Check`: result `passed`, `match={"entry", "by", "value"}`. `by` not in `BY` raises `ValueError`.
  - `failed(code: str, detail: str) -> Check`; `not_checkable(code: str, detail: str) -> Check`. Both `match=None`.
  - `from_check(check: Check, entry_id: str, by: str, value: str) -> Check`: a passed check gives `passed(...)`; a failed one gives `failed("NOT_IN_CATALOG", "<name>: " + detail)`; a not-checkable one keeps its code.
  - `ensure(checks: list[Check]) -> list[Check]`: moves the one `catalog-match` to the end; adds `not_checkable("METHOD_NOT_SUPPORTED", …)` when there is none; raises `AssertionError` when there are two.
- Produces, in `checks.py`: no entry gives `[match.failed("NOT_IN_CATALOG", …)]`; the wrong ecosystem gives `[match.failed("WRONG_ECOSYSTEM", …)]`. `check_group` runs `match.ensure` on every item's list.
- Produces, in `vet_drops.vet_drop`: each item gains `"catalog_match"`: the last check's `match`, or `None`.

- [ ] **Step 1: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-57-drop-evidence/.superpowers/sdd/2026-11-24-57-drop-evidence/run-tests.sh`. Set `WT=/c/Users/user/Documents/claude-code/asc-86-p1-f4-s3-catalog-match` and the remote folder `~/86-catalog-match-test`. Add `VET=10.77.0.10:5000/bootstrap/vet-tools:inputs-3f28764f74d5` and a `vetting` target, `run "$VET" /t/lab/seed/vetting tests`. Keep `helpers` (`lab/playbooks/files/tests`, in `intake-tools`). Re-read every `inputs-…` tag from `lab/inventory/group_vars/all.yml` after the merge. Usage line: `bash <this file> [acquire|catalog|intake|vetting|helpers|all]`.
- [ ] **Step 2: Failing tests.**
  - `test_match.py`: `test_passed_carries_the_fact` (`c.match == {"entry": "syft", "by": "sha256", "value": PIN}`, `c.name == "catalog-match"`); `test_unknown_by_is_an_error`; `test_to_json_has_no_match_key`; `test_from_check_maps_each_result` (passed → passed with fact; failed → `("failed", "NOT_IN_CATALOG")`; not-checkable `NO_EVIDENCE` → `("not-checkable", "NO_EVIDENCE")`); `test_ensure_moves_the_match_last`; `test_ensure_adds_method_not_supported`; `test_ensure_two_matches_is_a_bug`.
  - `test_checks.py`: `test_unknown_product_is_rejected_not_in_catalog` (verdict `("rejected", "NOT_IN_CATALOG")`; this replaces the old not-checkable expectation); `test_no_record_is_rejected_not_in_catalog`; `test_wrong_ecosystem_is_rejected`; `test_commented_out_entry_is_not_in_catalog` (an entry file holding only comments); `test_every_item_ends_with_one_catalog_match` (a group of mixed items: each list's last name is `catalog-match`, and the name appears once).
  - `test_run.py`: `test_items_carry_catalog_match` (a passing raw drop: `items[0]["catalog_match"] == {"entry": "syft", "by": "sha256", "value": PIN}`); `test_one_stray_item_leaves_the_rest` (the raw drop plus one item labelled `not-a-product`: the stray is `rejected NOT_IN_CATALOG` with `catalog_match is None`; the other item's dict is equal to the same drop vetted without the stray; `summary == {"passed": 1, "rejected": 1, "not-checkable": 0}`).
- [ ] **Step 3: Run** `bash <runner> vetting`. Expected: FAIL (no `match` module).
- [ ] **Step 4: Implement** as in Interfaces. Until Tasks 2 to 6, a checker with no match gets `METHOD_NOT_SUPPORTED` from `ensure`; update only the S1 assertions that break because of the new last check (compare `checks[:-1]`), not their meaning.
- [ ] **Step 5: Run** `bash <runner> all`. Expected: PASS, except tests Tasks 2 to 6 own (none yet).
- [ ] **Step 6: Commit** `feat(vetting): a catalog-match check on every item; not-in-catalog is rejected (#86)`.

### Task 2: Raw files, supporting files and feeds

**Files:**
- Modify: `lab/seed/vetting/bin/checks.py` (`_raw`, `_check_item`'s supporting-file branch)
- Test: `lab/seed/vetting/tests/test_checks.py`

**Interfaces:**
- Consumes: `match.passed`, `match.failed`, `match.not_checkable`, `match.from_check` (Task 1).
- Produces: `SUPPORTING_URLS = {"checksums": ("checksums_url",), "checksums-signature": ("checksums_bundle_url", "checksums_signed_url"), "listing": ("listing_url",)}` in `checks.py`. The rules are the spec's table rows for raw, supporting files and feeds.
  - `sha256`: `from_check(<the sha256 check>, entry id, "sha256", pin)`.
  - Supporting file: name equals a listed URL's base name → `passed(id, "file-name", name, …)`; else `failed("NOT_IN_CATALOG", …)`. The S1 `SUPPORTING_FILE` check stays first, so a pass keeps the verdict `not-checkable SUPPORTING_FILE`.
  - `clamav-cvd`: name in `source.files` → `passed(id, "file-name", name, …)`; else `failed("NOT_IN_CATALOG", …)`. S1's `NOT_LISTED` still decides the code.
  - `listing` feed: the drop's records for the same `product_id` with `metadata_type: listing`. Exactly one, fetched through `fetch`, parsed as JSON: the item's sha256 equals its checksum → `passed(id, "listing", sha256, …)`; differs → `failed("NOT_IN_CATALOG", …)`; none or two → `not_checkable("NO_LISTING", …)`; unreadable JSON → `failed("NOT_IN_CATALOG", "the listing is not readable")`. Accept `sha256:<hex>` and bare `<hex>` checksums. Take the field names from a real `latest.json` fixture (the spec leaves them to the builder).
  - `listing` method on a non-feed raw entry: unchanged (`NO_OFFLINE_CHECK`) plus `not_checkable("NO_OFFLINE_CHECK", …)`.

- [ ] **Step 1: Failing tests.** `test_raw_sha256_match_names_the_pin`; `test_raw_wrong_hash_keeps_hash_mismatch` (code `HASH_MISMATCH`, last check `("failed", "NOT_IN_CATALOG")`); `test_syft_bundle_matches` (`syft_1.57.2_checksums.txt.sigstore.json`); `test_oc_mirror_gpg_signature_matches` (`sha256sum.txt.gpg` under `checksums_signed_url`, verdict `("not-checkable", "SUPPORTING_FILE")`); `test_supporting_file_with_another_name_is_rejected` (verdict `("rejected", "NOT_IN_CATALOG")`); `test_supporting_file_for_an_entry_without_that_url_is_rejected` (a `checksums` file under `ansible-community-general`); `test_cvd_unlisted_name_keeps_not_listed`; `test_grype_db_matches_its_listing` (verdict stays `("not-checkable", "NO_OFFLINE_CHECK")`, `catalog_match.by == "listing"`); `test_grype_db_other_hash_is_rejected`; `test_grype_db_without_listing_is_no_listing`; `test_grype_db_two_listings_is_no_listing`.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): match raw files, supporting files and feeds to their entries (#86)`.

### Task 3: Images

**Files:**
- Modify: `lab/seed/vetting/bin/check_oci.py` (`check_image`), `checks.py` (the `cosign-keyless` branch)
- Test: `lab/seed/vetting/tests/test_check_oci.py`, `test_checks.py`

**Interfaces:**
- Consumes: `match.from_check` (Task 1).
- Produces: `check_image(item, entry, ctx)` appends `from_check(<index check>, entry["id"], "digest", <the pin it matched, or "">)`. A `cosign-keyless` entry now calls `check_image` too. Its signature check is `Check("signature", NOT_CHECKABLE, "NO_OFFLINE_CHECK", "a keyless signature needs the vendor's transparency log")`, between `index` and `catalog-match`.

- [ ] **Step 1: Failing tests.** `test_pinned_image_matches_by_digest` (`match == {"entry": E, "by": "digest", "value": PIN}`); `test_unpinned_index_is_not_in_catalog` (code stays `NOT_PINNED`, last check `NOT_IN_CATALOG`); `test_extra_stored_manifest_is_not_in_catalog` (code stays `PLATFORM_MISMATCH`); `test_no_index_evidence_match_is_no_evidence`; `test_keyless_entry_unpinned_image_is_rejected` (verdict `("rejected", "NOT_PINNED")`); `test_keyless_entry_pinned_image_is_not_checkable` (verdict `("not-checkable", "NO_OFFLINE_CHECK")`, `catalog_match.by == "digest"`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): match images by their pinned digest, keyless ones too (#86)`.

### Task 4: RPM subset entries, by the signed header

**Files:**
- Modify: `lab/seed/vetting/bin/check_rpm.py` (`_packages_and_repodata`), `tools.py`, `match.py`
- Test: `lab/seed/vetting/tests/test_check_rpm.py`, `test_tools.py`, `test_match.py`

**Interfaces:**
- Consumes: `match.passed`, `failed`, `not_checkable`, `from_check` (Task 1).
- Produces:
  - `tools.RPM_QF = "%{NAME}\\n%{EPOCHNUM}\\n%{VERSION}\\n%{RELEASE}\\n%{ARCH}\\n%{SOURCERPM}\\n"`; `tools.parse_rpm_query(rc: int, stdout: bytes) -> tuple[str, int, str, str, str]` (name, epoch, version, release, arch; arch is `"src"` when `SOURCERPM` is `(none)`). Non-zero `rc` or the wrong line count raises `ToolError`.
  - `match.nevra_string(name, epoch, version, release, arch) -> str`: `name-[epoch:]version-release.arch`, with the epoch left out when 0.
  - `check_rpm.rpm_match(item, entry, nevra: str | None, primary_index) -> Check`. `nevra` is `None` when the signature didn't pass. `primary_index` is unused until Task 5 (pass `None`).
    - Subset entry: `nevra` is `None` → `not_checkable("UNTRUSTED_HEADER", …)`. Record's `nevra` differs → `failed("RECORD_MISMATCH", "the record says <r>; the signed header says <h>")`. `nevra` in `source.packages` → `passed(id, "nevra", nevra, …)`. Else `failed("NOT_IN_CATALOG", "<nevra> is signed by the pinned key but not in <id>'s packages")`.
  - The per-package step, after `rpmkeys -Kv` says `ok`: run `["rpm", "--root", root, "-qp", "--qf", tools.RPM_QF, local]` and build the NEVRA. This goes before any per-package delete (S9).
  - Metadata items: `repomd` and `repomd-signature` → `passed(id, "metadata", <role>, …)` when the base name is `repomd.xml` or `repomd.xml.asc`, else `failed("NOT_IN_CATALOG", …)`. `primary`, `updateinfo`, `modules` → `from_check(<repodata check>, id, "metadata", <base name>)`. Any other item → `failed("NOT_IN_CATALOG", "an rpm entry names packages and repository metadata only")`.

- [ ] **Step 1: Failing tests.**
  - `test_tools.py`: `test_parse_rpm_query_plain`, `test_parse_rpm_query_source_rpm_is_src`, `test_parse_rpm_query_bad_exit_is_toolerror`.
  - `test_match.py`: `test_nevra_string_spellings`: `("jq", 0, "1.7.1", "13.el10_3", "x86_64") → "jq-1.7.1-13.el10_3.x86_64"`; `("gdbm", 1, "1.23", "12.el10_0", "x86_64") → "gdbm-1:1.23-12.el10_0.x86_64"`; `("openssh", 0, "9.9p1", "33.el10_3.alma.1", "x86_64") → "openssh-9.9p1-33.el10_3.alma.1.x86_64"`; `("hwdata", 0, "0.379", "10.10.el10", "noarch") → "hwdata-0.379-10.10.el10.noarch"`.
  - `test_check_rpm.py` (`FakeTools` gains `query_by_file`, a file base name to the `--qf` output): `test_listed_package_matches_by_nevra`; `test_signed_package_not_in_packages_is_rejected` (verdict `("rejected", "NOT_IN_CATALOG")`, the detail names the header NEVRA); `test_record_nevra_differs_is_record_mismatch` (header is listed, record says another); `test_bad_signature_is_untrusted_header` (code stays `SIGNATURE_INVALID`, last check `("not-checkable", "UNTRUSTED_HEADER")`, no `rpm -qp` call); `test_query_runs_in_the_group_root` (the argv has `--root` ending `rpm-root` and `tools.RPM_QF`); `test_query_failure_is_a_fault`; `test_stray_package_leaves_the_group` (three listed packages plus one stray: the three lists equal those from the group without the stray); `test_repomd_and_signature_match_by_name`; `test_primary_match_follows_repodata`; `test_other_file_in_rpm_group_is_rejected`.
  - The real `rpm` tests (fixtures under `tests/fixtures/rpmkeys/`): `test_real_rpm_query_of_the_fixture_package`, skipped when `rpm` isn't on the path.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): match each rpm by the NEVRA in its signed header (#86)`.

### Task 5: Whole-repo RPM entries (S9's shape)

**Files:**
- Create: `lab/seed/vetting/bin/primary.py`, `lab/seed/vetting/tests/test_primary.py`
- Modify: `lab/seed/vetting/bin/check_rpm.py` (`rpm_match`, building the group's `primary_index`)
- Test: `lab/seed/vetting/tests/test_check_rpm.py`

**Interfaces:**
- Consumes: `rpm_match` (Task 4).
- Produces:
  - `primary.decompressed(path: str) -> bytes` and `primary.parse_primary(path: str) -> dict[tuple, dict]`: `(name, epoch, ver, rel, arch)` to `{"href", "sha256", "size"}`. Copied from `lab/seed/dmz-acquire/bin/acquire_rpm.py`, with a header naming that file and the commit. `parse_primary` uses `iterparse`. A zstd file with neither `compression.zstd` nor `zstandard` raises `primary.Unsupported`.
  - `check_rpm.is_whole_repo(entry) -> bool`: `source.whole_repo is True`.
  - In `_packages_and_repodata`: when the entry is whole-repo and exactly one `primary` item's repodata check passed, `primary_index = parse_primary(<its local file>)`. Otherwise `primary_index` is a code: `"NO_PRIMARY"` or `"DECOMPRESS_UNSUPPORTED"`. So the primary file is fetched and checked **before** the packages for a whole-repo group.
  - `rpm_match` for a whole-repo entry: `primary_index` is a code → `not_checkable(<code>, …)`. The header tuple not in it → `failed("NOT_IN_CATALOG", "<nevra> is not in the verified primary.xml")`. Its `sha256` differs from the item's → `failed("NOT_IN_CATALOG", "… primary.xml lists sha256 <x>, the file is <y>")`. Else `passed(id, "nevra", nevra, …)`. `RECORD_MISMATCH` and `UNTRUSTED_HEADER` apply as in Task 4.
  - An entry with neither `packages` nor `whole_repo: True` → `not_checkable("BAD_ENTRY", …)` for every package.

- [ ] **Step 1: Failing tests.**
  - `test_primary.py`: `test_parse_gzip_primary` (three packages, one with epoch 1); `test_parse_xz_and_bz2`; `test_zstd_without_a_module_is_unsupported` (patch both imports away); `test_copy_matches_acquire` (the copied function bodies equal those in `acquire_rpm.py`, apart from the documented error class; skip with a message if that file isn't present).
  - `test_check_rpm.py`: `test_whole_repo_package_in_primary_passes`; `test_whole_repo_package_not_in_primary_is_rejected`; `test_whole_repo_package_hash_differs_is_rejected`; `test_whole_repo_without_verified_primary_is_no_primary` (repomd unsigned); `test_whole_repo_zstd_unsupported`; `test_entry_with_neither_shape_is_bad_entry`; `test_subset_entry_ignores_primary` (a subset group with a primary file still uses `packages`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): match whole-repo rpm entries against their signed primary.xml (#86)`.

### Task 6: OpenShift

**Files:**
- Modify: `lab/seed/vetting/bin/check_ocp.py` (`_compare`, new `_operator_packages`)
- Test: `lab/seed/vetting/tests/test_check_ocp.py`

**Interfaces:**
- Consumes: `match.passed`, `match.failed` (Task 1).
- Produces:
  - `EXTRA_PACKAGES_REJECT = True` at module level. Live AC6 may set it to `False` (spec, "OpenShift"); then extra packages are named in the `catalog-match` detail and pass.
  - `_operator_packages(entry, s) -> Check`: the set of `s.catalogs` keys minus the entry's pinned package names. Empty → `passed(id, "ocp", "<pkg>@<version>, …" sorted, "<n> image revisions not reached from a pin")`. Not empty → `failed("NOT_IN_CATALOG", "the archive has filtered catalogs for packages the entry does not pin: …")`.
  - When `packages` or `additional_images` failed, `catalog-match` is `failed("NOT_IN_CATALOG", "…")`, and their codes still decide the verdict. Early returns (`ARCHIVE_UNREADABLE`, `NO_PIN`, `BAD_ENTRY`) get no match from here; `ensure` adds one.

- [ ] **Step 1: Failing tests.** `test_pinned_operator_only_matches` (`match.value == "file-integrity-operator@1.5.0"`); `test_extra_operator_package_is_rejected` (verdict `("rejected", "NOT_IN_CATALOG")`); `test_extra_package_allowed_when_switched_off` (patch `EXTRA_PACKAGES_REJECT=False`: verdict `passed`, the detail names the extra package); `test_missing_package_keeps_package_missing`; `test_unreadable_archive_gets_one_match_from_ensure`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): an OpenShift archive may hold only the operators the entry pins (#86)`.

### Task 7: Every listed content file is an item

**Files:**
- Modify: `lab/seed/vetting/bin/drop_map.py` (`read_drop`)
- Test: `lab/seed/vetting/tests/test_drop_map.py`

**Interfaces:**
- Produces: after the items are built, every `content/` path in `SHA256SUMS` is in exactly one item: an `index.files` path, a member of an `ocp` item, or under an `index.images` folder. Any other raises `MapError("BAD_MAP", "content files the index does not cover", <the paths, sorted>)`.

- [ ] **Step 1: Failing tests.** `test_unindexed_content_file_is_bad_map` (the paths are named); `test_image_folder_files_are_covered`; `test_ocp_members_are_covered`; `test_records_and_evidence_are_not_items` (paths under `records/` and `evidence/` never trip the guard); `test_partial_drop_is_fine` (a drop with one of an entry's three packages loads with no error: no "complete for a commit" rule).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): every listed content file must be an item (#86)`.

### Task 8: Wait while a catalog import that could affect a drop is in review

This task can be dropped if Joe picks "reject, then re-run with `VET_AGAIN`" (spec, Approaches B). Nothing else depends on it.

**Files:**
- Create: `lab/seed/vetting/tests/test_wait.py`
- Modify: `lab/seed/vetting/bin/vet_drops.py` (`Config`, `main`, `run`), `gitrepo.py` (`read_text`), `.gitlab-ci.yml` (`VET_CATALOG_WAIT_HOURS: "168"`, with a comment)
- Test: `test_gitrepo.py`, `test_plan.py`, `test_run.py`

**Interfaces:**
- Produces, in `gitrepo.py`: `GitBranch.read_text(rel: str) -> str | None` (`None` when the file is absent).
- Produces, in `vet_drops.py`:
  - `Config.wait_hours: int = 168`, from `VET_CATALOG_WAIT_HOURS` (digits only, else `ConfigError("BAD_CONFIG", …)`).
  - `drop_key(name: str) -> tuple[str, int]`: `(<yyyymmdd>, <id as int>)`.
  - `pending_import(ledger: dict, imports: dict, baseline: str | None) -> dict | None`: the newest loaded `-catalog` drop by `drop_key`. It is pending when it has no import record, or its record is `mr-opened` and its `dmz_commit` isn't `baseline`. Returns `{"drop", "branch"}` (`branch` may be `None`), or `None`.
  - `changed_entries(main_entries: dict, branch_entries: dict) -> set[str]`: ids added, removed or different.
  - `should_wait(drop, ledger_rec, dm_items_product_ids: set, entries: dict, pending: dict | None, changed: set | None, now, cfg) -> bool`. True when all hold:
    1. `pending` is not `None`, and `cfg.again` is not set;
    2. `drop_key(drop) >= drop_key(pending["drop"])`;
    3. `now - handled_at < wait_hours`; at or past it, the run prints `WARN CATALOG_WAIT_OVER <drop>` and vets;
    4. a product id has no entry in `entries`, or (`changed` is not `None` and) a product id is in `changed`.
  - The product ids come from the records, read with `drop_map.read_drop` before any check runs. That read is cheap (records and index only).
  - `main` reads `.dmz-import` with `read_text` (strip it), and `imports/` with `read_json_dir("imports")` from the `drops` clone. When an import branch is pending, it clones `catalog` at that branch into `tmp/catalog-pending` and loads its entries. A `GitError` or `CatalogError` there gives `changed = None`.
  - A waiting drop prints `WAIT <drop> catalog <catalog drop> in review` and writes nothing. `SUMMARY … vetted, <f> failed` gains `, <w> waiting` only when `w > 0`. A dry run prints the same `WAIT` line.

- [ ] **Step 1: Failing tests.**
  - `test_gitrepo.py`: `test_read_text_present_and_absent`.
  - `test_plan.py`: `test_wait_hours_default_and_bad_value`; `test_drop_key_compares_ids_as_numbers` (`drop-20261126-9-rpm` < `drop-20261126-10-rpm`).
  - `test_wait.py`:
    - `test_no_catalog_drop_never_waits`;
    - `test_unimported_catalog_drop_is_pending`;
    - `test_mr_opened_not_merged_is_pending`; `test_mr_opened_and_merged_is_not_pending` (`dmz_commit == baseline`); `test_no_change_and_refused_are_not_pending`; `test_first_import_with_no_baseline_is_pending`;
    - `test_drop_with_a_new_product_waits`; `test_drop_with_a_changed_entry_waits`;
    - `test_feed_drop_untouched_by_the_change_does_not_wait` (Review Focus 4: a `clamav-db` drop while the change edits `almalinux-10-baseos`);
    - `test_older_drop_does_not_wait`; `test_cap_stops_the_wait` (167 h waits, 168 h doesn't);
    - `test_vet_again_never_waits`;
    - `test_branch_unreadable_waits_only_for_unknown_products`;
    - `test_hostile_name_still_capped` (Review Focus 5: a drop named `drop-99991231-999999-raw` with an unknown product waits until 168 h, then is vetted and rejected).
  - `test_run.py`: `test_waiting_drop_writes_nothing_and_exits_0` (log `WAIT …`; `SUMMARY 1 drops vetted, 0 failed, 1 waiting`); `test_summary_unchanged_with_no_wait` (`SUMMARY 1 drops vetted, 0 failed`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): wait while a catalog change that could affect a drop is in review (#86)`.

### Task 9: The live checks

**Files:**
- Modify: `lab/playbooks/vetting_checks.yml` (header, new tags `match` and `extra`), `lab/playbooks/files/make_vet_test_drop.py` (a `--extra` mode), `lab/playbooks/files/tests/test_make_vet_test_drop.py`

**Interfaces:**
- Produces, in `make_vet_test_drop.py`: `--extra <out dir> <drop> <raw pid> <raw pin> <raw file> <rpm label pid> <rpm sha256> <rpm file> <rpm nevra> <gpg key file>`. It writes a loaded drop of three items, in the existing `q/` and `ledger/` layout:
  1. `content/raw/<raw pid>/<raw file>`, the real pinned file: its index path is `sha256/<pin>/<raw file>`, already in quarantine, so it isn't in `put`;
  2. `content/raw/not-in-catalog-test/extra.txt` (its own bytes, record `product_id: not-in-catalog-test`), in `put`;
  3. `content/rpm/<rpm label pid>/<rpm file>`, the real package, already in quarantine by its hash, with a record of `nevra: <rpm nevra>` and `evidence/rpm/<rpm label pid>/gpg-key.asc` (from the key file) and its record, both in `put`.
  It prints `{"put": [...], "reuse": [<the two quarantine paths it expects to exist>]}`. The existing negative mode is unchanged.
- Produces, in `vetting_checks.yml`:
  - `match` (AC1, read-only): for each drop in `-e '{"vet_drops": [...]}'`, every item has exactly one `catalog-match` check, last; `catalog_match` is set exactly when it passed; no item is `rejected` with code `NOT_IN_CATALOG`, `WRONG_ECOSYSTEM` or `RECORD_MISMATCH`. It prints each drop's counts by `catalog_match.by`.
  - `extra` (AC2): picks a real `sha256` raw entry from vet catalog `main` (as `negative` does) and checks its file is in quarantine-raw. It takes `-e extra_rpm_drop=<a loaded rpm drop with evidence>` and picks one package there whose product is **not** `almalinux-10-baseos`. It asserts that product's entry pins the same `gpg_fingerprint` as `almalinux-10-baseos`, and its NEVRA isn't in baseos's `packages`. It copies that drop's `gpg-key.asc` from quarantine-raw. It builds the drop with `--extra`, puts the missing files as Nexus admin, commits the ledger record, and runs the schedule with `VET_AGAIN=<drop>`, as `negative` does.
    - Expected log: `OK <drop> vetted 1 passed, 2 rejected, 0 not-checkable`, `SUMMARY 1 drops vetted, 0 failed`, no `ERROR`.
    - Expected verdict: the raw file `passed` with `catalog_match.by == "sha256"`; `extra.txt` `rejected NOT_IN_CATALOG`; the package `rejected NOT_IN_CATALOG`, with its NEVRA in the `catalog-match` detail.
    - All three paths still answer `HEAD 200` in quarantine-raw, with the same sha256.
  - The header documents both tags and their run lines, and the 01:40 to 02:20 UTC guard covers them.

- [ ] **Step 1: Failing helper tests:** `test_extra_mode_writes_three_items`, `test_extra_mode_reuses_quarantine_paths` (the two real files aren't in `put`), `test_extra_records_validate` (each record passes `catalog/schema/acquisition-record.schema.json`).
- [ ] **Step 2: Run** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3: Implement** the helper and both tags.
- [ ] **Step 4: Run** `bash <runner> helpers`. Expected: PASS. Make a lab copy (`~/86-catalog-match-lab`, README step 2) and run `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/vetting_checks.yml`. Expected: no errors. Nothing runs against the lab here.
- [ ] **Step 5: Commit** `test(lab): live checks for catalog match and an extra file (#86)`.

### Task 10: Docs and the follow-up issue

**Files:**
- Modify: `lab/seed/vetting/README.md`, `cross-enclave-architecture.md` (data plane stage 4, the proof-of-concept paragraph at about line 292), `docs/as-built/04-vetting-recheck.md`, `docs/drops-downstream.md` (question 3), `docs/trust-gates-and-evidence.md`

- [ ] **Step 1: Write.** Cover:
  - the `catalog-match` check and the `catalog_match` field, with one example;
  - the rules per kind (a short table), and that identity comes from the bytes;
  - `NOT_IN_CATALOG` and `WRONG_ECOSYSTEM` moved to `rejected`; the new codes (spec, "Verdicts and codes");
  - the wait: when it applies, the `WAIT` and `WARN CATALOG_WAIT_OVER` lines, `VET_CATALOG_WAIT_HOURS`, and that `VET_AGAIN` never waits;
  - "promotion (P1-F5) may move only `passed` items";
  - the OpenShift limit: images no pin reaches are counted, not rejected; link the follow-up issue.
  In as-built 04, move P1-F4-S3 out of "Later stories, not started"; leave the proof's results to Task 12. In `drops-downstream.md` question 3, say it's built, and that a partial drop is fine (Task 7's test).
- [ ] **Step 2: File the follow-up issue.** Write the body to a scratchpad file. `gh issue create --title "OpenShift: reject archive images no catalog pin reaches" --label phase-1 --label "feature:P1-F4" --milestone "Phase 1: Foundation" --body-file <file>`. The body: walk from each pinned bundle to its related images and platform manifests, then reject what's left. It ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Put the issue URL in the docs.
- [ ] **Step 3: Check.** `python docs/as-built/check_pages.py` on Windows. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 4: Commit** `docs: catalog match in vetting (#86)`. Push the branch.

### Task 11: LIVE, GATED. Deploy and prove

**Gates:** PR #61 is merged, and #57's live tasks are done on the lab. Joe has given the go-ahead, and has answered Calls 1 to 6 in the spec (Task 8 is dropped if Call 2 is "reject, then `VET_AGAIN`"). Never run a step between 01:40 and 02:20 UTC, or from :47 to :58. Run Ansible with `lab/run-tools.sh` from `~/86-catalog-match-lab`, refreshed from the branch (README step 2) before each seed. **Joe merges each MR**, or OKs `-e gitlab_seed_merge=true`.

- [ ] **Step 1: Check the assumptions (read-only).** On the PXE VM, in `vet-tools`: `rpm -qp --qf '<RPM_QF>' <a fixture rpm>` prints six lines. Read the newest `-catalog` drop's import record and `.dmz-import`, and confirm the field names `status`, `dmz_commit` and `branch`. Read one real grype `latest.json` from a loaded feed drop, and confirm Task 2's field names. If any differs, stop and report.
- [ ] **Step 2: Pause the schedule,** so no real drop is judged by the new code before its dry run: `vetting_job.yml -e vetting_schedule_active=false`. Expected: changed=1 (the schedule only).
- [ ] **Step 3: Seed MR** (vet-git01, `vetting`): `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}' -e gitlab_seed_update_title="vetting: catalog match (P1-F4-S3)"`. Its unit tests pass. Joe merges.
- [ ] **Step 4: Dry runs.** Pick the newest loaded drop of each kind (`raw`, `feed`, `rpm`, `oci`, `ocp`). Run `vet-drops` by hand on `main` with `VET_DRY_RUN=true` and `VET_AGAIN=<drop>`, one pipeline each. They write nothing. A dry run must show that the new code changes nothing but the match, so compare it with what is already on record:
  - For each `PLAN <drop> <path> <verdict> <code>` line, read the same item in the drop's existing verdict file on the `vetting` branch. The verdict and code must be the same. The only allowed difference is the added `catalog-match` check. Any other change fails the step, even when the new line looks fine.
  - A `PLAN <drop> - rejected <code>` line, such as `BAD_MAP` from the coverage guard, fails the step. No real drop may be rejected as a whole.
  - Expected also: no `PLAN … rejected NOT_IN_CATALOG`, `WRONG_ECOSYSTEM` or `RECORD_MISMATCH` line.
  - If the `ocp` drop is rejected for extra operator packages: set `EXTRA_PACKAGES_REJECT = False`, commit `fix(vetting): count extra OpenShift operator packages instead of rejecting them (#86)`, seed again, Joe merges, and dry-run again. Note it for the PR.
  - Any other false reject: leave the schedule off, and stop and report.
- [ ] **Step 5: Schedule back on:** `vetting_job.yml -e vetting_schedule_active=true`. Expected: changed=1, then 0.
- [ ] **Step 6: AC1.** Run the `vet-drops` pipeline by hand with `VET_AGAIN=<drop>` for each drop from Step 4 (one pipeline each). Then run `vetting_checks.yml --tags match -e '{"vet_drops": [...]}'`. Expected: pass. The tag asserts that every real item's `catalog-match` is `passed` and that no item is rejected. The only exception is the variable `match_allowed_not_passed` (default: an image whose match is `NO_EVIDENCE`). Also run `--tags setup`. Expected: pass.
- [ ] **Step 7: AC2.** Run `vetting_checks.yml --tags extra -e extra_rpm_drop=<a loaded rpm drop with evidence>`. Expected: pass, with `1 passed, 2 rejected, 0 not-checkable`. Save the output to `~/86-extra.log` on the PXE VM.
- [ ] **Step 8: Regression.** `vetting_checks.yml --tags negative,rerun`. Expected: pass. Note that `negative`'s item now also has a `catalog-match` check last.
- [ ] **Step 9: The wait (observed, if a catalog change happens).** Unit tests prove the wait; the live proof is the next real catalog change. If one happens while this story is open (S9's Task 12 makes one), confirm its content drop logs `WAIT` until the import MR merges, and is then vetted with no `NOT_IN_CATALOG`. This includes the window before the import record exists: there, every newer drop waits, a bump of an existing product too ("wait for all", Joe, 2026-11-27). Otherwise note it as not yet seen live.
- [ ] **Step 10: Screenshots,** one to three, with `lab/tools/screenshots/`: the extra drop's `vet-drops` job log (the `OK … 1 passed, 2 rejected` line), and the verdict file's rejected RPM item in GitLab. No secrets visible. Save them under the vault's `screenshots/P1-F4-S3/`, and add them to the Screenshots note under P1-F4-S3. If GitLab won't show the file, use the check output (`~/86-extra.log`) as the record.

**What Task 11 must prove live.** The unit tests use fakes for these. Tick each one only with evidence from the lab.

- [ ] 1. `rpm -qp --qf RPM_QF` under `--root` on real BaseOS packages prints 6 lines, including an epoch above 0, `alma` releases and a noarch package. Each NEVRA equals the catalog's spelling, so there is no `CORRUPT_RPM` or `RECORD_MISMATCH`.
- [ ] 2. Every real item's `catalog-match` is `passed`. That includes syft `.sigstore.json`, oc-mirror `sha256sum.txt.gpg`, grype `latest.json` (supporting) and the grype archive through it, and `.cvd` names.
- [ ] 3. No real drop of any kind gets `BAD_MAP` from the coverage guard. That includes the feed drop S2 stages as its database: `scan_db.stage` calls `read_drop`.
- [ ] 4. A real OCP archive has no filtered catalogs beyond the pinned packages. Otherwise flip `EXTRA_PACKAGES_REJECT`.
- [ ] 5. `CI_JOB_TOKEN` can clone a `dmz/<12>` branch of vet `catalog`.
- [ ] 6. A real `imports/*.json` and `.dmz-import` have the expected `status`, `dmz_commit` and `branch`, and a trailing newline is handled.
- [ ] 7. The AC7 `extra` drop logs `1 passed, 2 rejected, 0 not-checkable`, and the package detail names the header NEVRA.
- [ ] 8. The wait, if a catalog change happens, including the no-record window (now "wait for all").

### Task 12: Record the proof, and the PR

**Files:**
- Modify: `docs/as-built/04-vetting-recheck.md` ("What was proven"), `lab/README.md` (one line), the vault's `implementation-notes.md` (a P1-F4-S3 section: decisions, runbook, issues hit, result, story seeds, doc divergences, in the format of the other sections)

- [ ] **Step 1: Write** the results: drop names, the per-kind match counts from Step 6, the extra drop's verdict, the regression runs, and whether the wait was seen live. Run `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: record the catalog match proof (#86)` and push.
- [ ] **Step 4: Open the PR.** Write the body to a scratchpad file. `gh pr create --base main --title "feat(vetting): reject content that isn't in the merged catalog" --body-file <file>`. The body covers what changed, the plan's calls, any change from Task 11 Step 4, and the follow-up issue. It has `Closes #86` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Move the story's Kanban card when its status changes.

---

## Self-review

- **Spec coverage:**
  - Goal 1, every item one `catalog-match`: Task 1 (`ensure`, `test_every_item_ends_with_one_catalog_match`), and Tasks 2 to 6 for each kind.
  - Goal 2, the rules table: raw, supporting files and feeds in Task 2; images in Task 3; RPM subset in Task 4; whole repo in Task 5; OpenShift in Task 6; no entry and wrong ecosystem in Task 1; unsupported method in Task 1 (`ensure`).
  - Goal 3, the rest proceeds: Task 1 (`test_one_stray_item_leaves_the_rest`), Task 4 (`test_stray_package_leaves_the_group`), Task 9 (`extra`).
  - Goal 4, merged means `main`: unchanged S1 code, and Task 8's wait.
  - Goal 5, whole repo: Task 5. Before S9 it's dormant: no active entry has `whole_repo`.
  - The coverage guard: Task 7. The wait: Task 8. Codes: Tasks 1 to 5. Keeping a rejected file back: Tasks 9 and 10.
  - Acceptance criteria 1 to 5: Tasks 1 to 8. AC6 and AC7: Task 11, Steps 6 and 7. AC8: Task 11, Step 10.
- **Names**, spelled the same in every task: `catalog-match`, `catalog_match`, `match.passed`, `match.failed`, `match.not_checkable`, `match.from_check`, `match.ensure`, `match.nevra_string`, `rpm_match`, `primary_index`, `is_whole_repo`, `tools.RPM_QF`, `tools.parse_rpm_query`, `EXTRA_PACKAGES_REJECT`, `SUPPORTING_URLS`, `pending_import`, `changed_entries`, `should_wait`, `drop_key`, `VET_CATALOG_WAIT_HOURS`, `read_text`.
- **Known differences from the spec:** one, from Joe's ruling on 2026-11-27. While the import's content is unknown, every newer drop waits, not only the ones with an unknown product. The spec's "Reading the import's branch" says so. Otherwise none in behaviour. The plan adds a paused schedule and dry runs right after the merge (Task 11, Steps 2 to 5), so a false reject is found before any real drop is judged.
