# P1-F4-S5 SBOM, Scans and Reviewer Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The vetting job writes SPDX and CycloneDX SBOMs, a grype scan and (for images) a Trivy secret scan for every non-rejected image platform and RPM. It renders one offline page per drop and adds the results to each S4 record. Findings never change a verdict.

**Architecture:**
- A new pass in `vet_drop`, after S2's scan and S3's match, before S4's records: `ctx.analyse.analyse_drop(...)`.
- `vuln_db.py` picks and imports the grype DB from the newest usable feed drop, once per run.
- `sbom.py` runs syft, grype and Trivy in a fresh network namespace, with timeouts and a memory check.
- `analyse.py` stages each subject, runs the tools, works out coverage, and returns one `Analysis` per subject.
- `reports.py` renders the page (vendored `sbom_report.py`). The page and `secrets.json` go on the `vetting` branch under `reports/<drop>/`. The gzipped SBOMs and scans go to the job artifacts, kept 30 days.

**Tech Stack:** Python 3.12 in the AlmaLinux 10.3 `vet-tools` image (stdlib, PyYAML, python3-jsonschema, stdlib `sqlite3`), syft, grype and Trivy release binaries, `skopeo`, `rpm`, `util-linux` `unshare`, `unittest`, GitLab CE CI on vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f4-s5-sbom-scans-design.md`. Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Vetting build order (batch overview):** P1-F4-S6, then P1-F4-S5, P1-F4-S7, P1-F5-S1 and P1-F5-S2. They share the vetting CI, `vet_drop` and the `vet-tools` image. This story goes after P1-F4-S6 merges. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools to `vet-tools`.
- **Task 1 is the gate and can stop the story.** It merges `main`, checks the stories this builds on, re-checks every Interface, and measures. If its go rule fails, no code is written.
- **Job image:** AlmaLinux 10.3, Python 3.12. Packages from dnf only (EPEL allowed). No pip. The three scanners are release binaries pinned by sha256, as cosign is.
- **Unit tests run in the job images on the PXE VM,** never Windows Python. Use the Task 1 runner. `python docs/as-built/check_pages.py` may run on Windows.
- **No real secret and no network in tests.** The Trivy test token is generated at run time. Tool tests use fakes, except the `*_real.py` tests, which run the real binaries offline.
- **Findings never change a verdict.** No code in this story touches `combine()`.
- **The job never writes to Nexus,** and grype never updates its DB.
- **Values pinned by this plan:** `ANALYSE_TIMEOUT = 1800` s per tool run; `VULN_DB_MIN_VULNS = 100_000`; `VULN_DB_MIN_OS = 10`; `GATED_MAX = 500`; `SECRETS_MAX = 100`; `LABEL_MAX = 200` (S2's). `VET_ANALYSE_MIN_MB = 1500`; `GOMEMLIMIT = 1000MiB`. Joe chose (2026-11-28) to judge memory on the working set (anon), not `memory.peak`. File cache filled `memory.peak` to the 1,800 MB cap, and the kernel drops it there. The highest anon was the bootc page at 1,258 MB, plus 200 gives 1,500. GOMEMLIMIT 1,000 MiB held gitlab-ee syft at 1,001 MB anon with no time cost.
- **Codes.** Analysis status `ok`, `skipped`, `failed`. Failed codes: `SBOM_FAILED`, `VULN_SCAN_FAILED`, `SECRET_SCAN_FAILED`, `STAGE_FAILED`. Skipped codes: `NOT_ANALYSED` (raw, feed, ocp), `REJECTED`. Faults: `NO_VULN_DB`, and S2's `NO_MEMORY`.
- **Order of deploy matters.** The schema change reaches vet-git01's catalog (by import) before the vetting MR merges.
- **Live work is gated** (Tasks 1 and 10). Joe gives the go-ahead. Never between 01:40 and 02:20 UTC. Avoid :47 to :58 and :17 to :30.
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Claude may merge GitLab MRs. Only Joe merges GitHub PRs.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/<n>-sbom-scans-lab`.
- **Commits:** Conventional Commits ending in `(#TBD)` (the issue number once made), then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **Four new modules:** `vuln_db.py`, `sbom.py`, `analyse.py`, `reports.py`, plus the vendored `bin/wd2l/`.
2. **`NoVulnDb` is a `ToolError` subclass,** so `run()` already treats it as a fault.
3. **The analysis runs in a dry run too,** like S2's scan. A dry run writes nothing.
4. **RPM `--distro` uses the major version only** (`almalinux:10`), since the DB keys on it.
5. **The page is rendered from the uncompressed workdir files,** then only the gzipped copies are stored.

## Review Focus

Most likely first.

1. **The grype-db item is rejected in the newest feed drop.** The older usable one is picked, never the rejected one. Task 4, `test_rejected_newer_grype_db_is_skipped`.
2. **A secret's text reaches git.** Task 6, `test_trivy_reduce_drops_match_and_code`; Task 2's real test checks the stored file and page.
3. **A hostile RPM member path** (`../etc/x`, an absolute path, a newline). It never escapes the tree. Task 5, `test_rpm_tree_never_escapes`.
4. **grype exits 0 but prints no `matches` key.** That is `VULN_SCAN_FAILED`, never "no findings". Task 6, `test_grype_without_matches_is_failed`.
5. **A finding changes a verdict.** Task 8, `test_critical_finding_keeps_passed`.
6. **A hostile package name in the page.** Task 7, `test_page_escapes_hostile_names`.

---

## File Structure

- `lab/seed/vetting/bin/wd2l/vuln_gate.py`, `bin/wd2l/sbom_report.py` (new, vendored).
- `lab/seed/vetting/bin/vuln_db.py` (new): `VulnDbPicker`, `VulnDb`, `NoVulnDb`, `stage`, `os_rows`, `sanity`.
- `lab/seed/vetting/bin/sbom.py` (new): `offline(argv)`, `Syft`, `Grype`, `TrivySecrets`, `reduce_trivy`.
- `lab/seed/vetting/bin/analyse.py` (new): `Analysis`, `Analysing`, `coverage_of`, `gated_of`.
- `lab/seed/vetting/bin/reports.py` (new): `write_reports`, `render_page`, `gz`.
- `lab/seed/vetting/bin/stage.py`: `unpack_rpm_tree`. `registry.py`: `copy_oci`.
- `lab/seed/vetting/bin/checks.py`: `Ctx` gains `analyse`. `tools.py`: syft, grype, trivy versions.
- `lab/seed/vetting/bin/records.py`: `analysis` and `reports` in `build`. `gitrepo.py`: `clear_reports`.
- `lab/seed/vetting/bin/vet_drops.py`: the pass, the vuln DB, log lines, `VET_ANALYSE_MIN_MB`, `VET_EL_DISTRO`.
- `lab/seed/vetting/tests/`: `test_wd2l_copy.py`, `test_vuln_db.py`, `test_sbom.py`, `test_analyse.py`, `test_reports.py`, `test_tool_pins.py`, `test_trivy_real.py` (new); `test_stage.py`, `test_records.py`, `test_run.py`, `test_tools.py`; `fixtures/grype/`, `fixtures/syft/`, `fixtures/trivy/`.
- `catalog/schema/vetting-record.schema.json` and `lab/seed/vetting/tests/fixtures/vetting-record.schema.json`; `catalog/entries/trivy.yaml`; `catalog/tools/tests/` examples.
- `lab/images/vet-tools/Containerfile`; `lab/inventory/group_vars/all.yml`; `lab/inventory/group_vars/gitlab_servers.yml`; `lab/playbooks/vetting_job.yml`.
- Docs: `lab/seed/vetting/README.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`, `catalog/SIZING.md`.

---

### Task 1: The gate. Merge, check, measure, and decide go or stop

**Files:** `.superpowers/sdd/2026-11-27-<n>-sbom-scans/run-tests.sh` (new, not committed with code). Measurements go in a scratchpad note, then into Global Constraints values.

- [ ] **Step 1: Merge `main`.** `git fetch && git merge origin/main`. Confirm S3 (#86), S4 (#87), S9 add-a-product (#100) and S9 repo snapshots (#82) have merged: `git log origin/main --oneline | grep -E '#86|#87|#100|#82'`. If any is missing, stop and report.
- [ ] **Step 2: Re-check every Interface.** Confirm by `grep` that these exist with these names: `records.build`, `records.subjects`, `gitrepo` `clear_records`, `scan.Scanning.note_verdict`, `scan_db.DbPicker`, `clamscan.memory_room_mb`, `stage.Stager._cpio_members`, `checks.Ctx`, the `RECORDS` log line, the S3 check name `catalog-match` and its `by: listing`, S9's `waived`. If one differs, stop and report. Don't write around it.
- [ ] **Step 3: The wd2l hashes.** In `C:/Users/user/Documents/claude-code/architecture-wiredata-to-log`: `git show 3afda90:packaging/container/vuln_gate.py | sha256sum` and the same for `packaging/release/sbom_report.py`. Record both.
- [ ] **Step 4: Pick the tool versions.** syft and grype: the catalog's pins (`1.57.2`, `0.122.1`). Trivy: the newest release at least 14 days old. Check the vendor's security advisories for that release. Record its `Linux-64bit` archive sha256 from the release checksums file, and confirm the checksums file's Sigstore bundle name and signer identity.
- [ ] **Step 5: LIVE, READ-ONLY probes on the PXE VM.** Build a throwaway image from today's `vet-tools` plus the three binaries (not pushed). Run it as the runner does (`podman run --memory 1800m`, no `--privileged`), and record:
  - `unshare --user --map-root-user --net true` works, and inside it `python3 -c "import socket; socket.create_connection(('10.77.0.10', 5000), 3)"` fails;
  - `trivy image --input <oci-dir> --scanners secret --offline-scan ...` accepts an OCI layout;
  - a grype DB from `vet-store01:~/s6/` imports with `grype db import`, and `sqlite3` shows the vulnerability and OS table names and row counts, and the AlmaLinux distro name;
  - `memory.peak` and wall time for syft, grype and Trivy on gitlab-runner (115 MiB), almalinux-bootc (855 MiB) and gitlab-ee (1.44 GiB);
  - syft and grype time for 20 RPMs from the latest `-rpm` drop, scaled to 117 and 1,104;
  - the compressed size of each report file.
- [x] **Step 6: Go rule.** Go if every peak is under 1,500 MB and a 117-RPM drop takes under 20 minutes. If `unshare` fails, use the fallback Joe picked in spec call 2. Otherwise stop and report the numbers. Set `VET_ANALYSE_MIN_MB` to the highest peak plus 200, and `GOMEMLIMIT` to the cap minus 400 MiB.
  - **Outcome (2026-11-28): go.** By `memory.peak` the rule failed, because file cache fills the cap. Joe chose to judge on anon memory instead. Every anon value is under 1,500 MB with GOMEMLIMIT 1,000 MiB. A 117-RPM drop takes 7.2 minutes. `unshare` works. The values are in Global Constraints. Reports were too big for git (about 0.9 MB gzipped per RPM), so Joe chose the slim git copy (spec, Storage).
- [ ] **Step 7: The test runner.** Copy `C:/Users/user/Documents/claude-code/asc-87-p1-f4-s4-vetting-record/.superpowers/sdd/2026-11-26-p1-f4-s4-vetting-record/run-tests.sh`. Change `WT` to this worktree and the remote folder to `~/<n>-sbom-scans-test`. Keep the `vetting` and `catalog` targets. Set `VET` to the Task 3 image tag once built. Run `bash run-tests.sh all`: all green before any change.

### Task 2: Vendor the wd2l files, with the copy test

**Files:** `bin/wd2l/vuln_gate.py`, `bin/wd2l/sbom_report.py` (new); `tests/test_wd2l_copy.py` (new).

**Interfaces:** `test_wd2l_copy.upstream_text(path) -> str`; constants `UPSTREAM = {"vuln_gate.py": "<sha256>", "sbom_report.py": "<sha256>"}` from Task 1.

- [ ] **Step 1: Failing tests.** `test_vuln_gate_matches_upstream` and `test_sbom_report_matches_upstream` (restored text hashes to the pin); `test_header_names_repo_path_commit` (the header has all three); `test_changed_upstream_line_fails` (edit one non-local line in a temp copy; the hash differs); `test_local_change_blocks_are_closed` (every `LOCAL CHANGE` has its `END`).
- [ ] **Step 2: Run, see them fail.** `bash run-tests.sh vetting`.
- [ ] **Step 3: Implement.** Copy both files byte for byte from `3afda90`. Add the header. Add the one local change in `coverage()`: it takes `(name, doc, os_rows)` and returns covered when the doc's distro is in `os_rows`, with the old `OS_DATA` lines kept as `# UPSTREAM:`.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): vendor wd2l's vuln_gate and sbom_report with a copy test (#TBD)`.

### Task 3: Scanners in `vet-tools`, and the Trivy catalog entry

**Files:** `lab/images/vet-tools/Containerfile`; `catalog/entries/trivy.yaml` (new); `bin/tools.py`; `tests/test_tool_pins.py` (new), `tests/test_tools.py`.

**Interfaces:** Containerfile `ARG SYFT_VERSION`, `SYFT_SHA256`, `GRYPE_VERSION`, `GRYPE_SHA256`, `TRIVY_VERSION`, `TRIVY_SHA256`; `tools._VERSIONS` gains `syft`, `grype`, `trivy`.

- [ ] **Step 1: Failing tests.** `test_syft_pin_matches_catalog`, `test_grype_pin_matches_catalog`, `test_trivy_pin_matches_catalog` (Containerfile ARG equals the entry's `verification.sha256`); `test_versions_include_scanners` (`tools` records all three). The catalog suite's existing tests must accept `trivy.yaml`.
- [ ] **Step 2: Run, see them fail.** `bash run-tests.sh vetting` and `catalog`.
- [ ] **Step 3: Implement.** Add the three downloads after cosign, each checked with `sha256sum -c`. Add `util-linux` if `unshare` is missing. Write `trivy.yaml` like `grype.yaml` (sha256 pin, checksums URL, Sigstore bundle, identity, issuer, `size_bytes`, `support_end`). Build with `lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=vet_tools`. Pin the digest in `bootstrap_built_images.vet_tools`. Set `VET` in the runner.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vet-tools): add syft, grype and trivy pinned to the catalog (#TBD)`.

### Task 4: The vulnerability DB

**Files:** `bin/vuln_db.py` (new); `tests/test_vuln_db.py` (new); `tests/fixtures/grype/` (a tiny SQLite DB built by the test).

**Interfaces:**
```python
class NoVulnDb(ToolError): ...
class VulnDbPicker:
    def __init__(self, verdicts, entries): ...
    def note_verdict(self, drop, verdict): ...
    def pick(self, drop, dm, results) -> tuple[str, dict]  # (feed drop, grype-db subject)
class VulnDb:  # feed_drop, sha256, built, schema, path, os
    def record(self, vetted_at) -> dict   # adds age_days
def stage(nexus, ledger, feed_drop, subject, listing, root, run=subprocess.run) -> VulnDb
def os_rows(db_file) -> set[tuple[str, str]]   # (name, major), aliases applied
def sanity(db_file) -> None                     # raises NoVulnDb
```

- [ ] **Step 1: Failing tests.** `test_picks_newest_usable_feed_drop`; `test_rejected_newer_grype_db_is_skipped`; `test_unknown_not_checkable_code_is_skipped` (only `NO_OFFLINE_CHECK` and `SCAN_LIMIT` allowed); `test_failed_catalog_match_is_skipped`; `test_no_feed_drop_raises_no_vuln_db`; `test_sha256_mismatch_raises`; `test_listing_mismatch_raises`; `test_status_invalid_raises`; `test_sanity_low_row_count_raises`; `test_os_rows_applies_aliases`; `test_record_has_age_days`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement,** copying `scan_db.DbPicker`'s shape. `grype db import` and `grype db status -o json` run through `sbom.offline` with `GRYPE_DB_CACHE_DIR`. Table names come from Task 1.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): pick, check and import the grype database from feed drops (#TBD)`.

### Task 5: Stage images and RPMs for analysis

**Files:** `bin/stage.py`, `bin/registry.py`; `tests/test_stage.py`, `tests/test_registry.py`.

**Interfaces:** `stage.unpack_rpm_tree(rpm_path, dest, max_bytes=MAX_UNPACK_BYTES) -> dict` (counts of written and skipped members); `registry.copy_oci(ref_with_digest, dest, name) -> None`.

- [ ] **Step 1: Failing tests.** `test_rpm_tree_writes_files_and_dirs`; `test_rpm_tree_never_escapes` (`../`, absolute, newline, 5,000-byte names are skipped and counted); `test_rpm_tree_skips_symlinks_and_devices`; `test_rpm_tree_stops_at_cap`; `test_copy_oci_uses_digest_and_name` (argv is `skopeo copy docker://…@sha256:… oci:<dest>:vet-<hex12>`).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Reuse `Stager`'s cpio reader. Clean each path: split on `/`, refuse empty, `.`, `..`, NUL and control characters.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): stage image layouts and RPM payload trees for analysis (#TBD)`.

### Task 6: Run the tools offline

**Files:** `bin/sbom.py` (new); `tests/test_sbom.py` (new); `tests/test_trivy_real.py` (new); fixtures `syft/`, `grype/`, `trivy/`.

**Interfaces:**
```python
def offline(argv, mode) -> list[str]     # mode "unshare" or "switches" (spec call 2)
class Syft:   def sbom(self, source, out_dir) -> dict      # paths of syft-json, spdx, cdx
class Grype:  def scan(self, syft_json, distro=None) -> dict
class TrivySecrets: def scan(self, oci_dir) -> dict        # reduced
def reduce_trivy(doc) -> dict
class AnalysisFailed(Exception): code, detail
```

- [ ] **Step 1: Failing tests.** `test_offline_wraps_with_unshare`; `test_offline_env_switches_always_set`; `test_syft_writes_three_outputs`; `test_syft_nonzero_is_sbom_failed`; `test_grype_without_matches_is_failed`; `test_grype_rpm_gets_distro_flag`; `test_tool_timeout_is_failed_not_fault`; `test_missing_binary_is_tool_error`; `test_low_memory_is_no_memory`; `test_trivy_reduce_drops_match_and_code`. Real test `test_trivy_real_finds_generated_token`: build a one-layer OCI layout with a `ghp_` token made from `secrets.token_hex` at run time. Run the real Trivy offline. Assert the rule is found and the token text is absent from the reduced JSON.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Each run checks `clamscan.memory_room_mb` against `VET_ANALYSE_MIN_MB`, sets `GOMEMLIMIT=1000MiB` and `TMPDIR` under the workdir, and uses `ANALYSE_TIMEOUT`.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): run syft, grype and trivy offline with limits (#TBD)`.

### Task 7: The per-drop pass, coverage and the page

**Files:** `bin/analyse.py`, `bin/reports.py` (new); `tests/test_analyse.py`, `tests/test_reports.py` (new).

**Interfaces:**
```python
@dataclass
class Analysis:  # status, code, vuln_db, coverage, counts, gated, truncated, secrets, files,
                 # findings (full wd2l-shaped list, in memory only, for S7)
class Analysing:
    def __init__(self, nexus, registry, tools, picker, root, min_mb, el_distro, mode): ...
    def note_verdict(self, drop, verdict): ...
    def analyse_drop(self, drop, dm, ctx, items) -> dict[str, Analysis]   # by subject sha256
def coverage_of(grype_doc, os_rows, distro=None) -> list[dict]
def gated_of(grype_doc) -> tuple[list[dict], bool]
def write_reports(drop, analyses, branch_root, artifacts_root) -> dict[str, list[dict]]
    # sha256 -> [{kind, path, sha256, location}], location "branch" or "artifacts"
def render_page(drop, analyses, vuln_db, out_path) -> str              # sha256 of the page
```

- [ ] **Step 1: Failing tests.** `test_rejected_item_is_skipped`; `test_raw_and_ocp_are_not_analysed`; `test_same_sha256_analysed_once`; `test_ubuntu_distro_covered_when_db_lists_it`; `test_unknown_distro_not_covered`; `test_rpm_without_dist_tag_not_covered`; `test_gated_lists_high_and_critical_with_fix_state`; `test_gated_cut_at_500_sets_truncated`; `test_one_crash_marks_only_that_subject`; `test_reports_gzip_is_deterministic`; `test_page_escapes_hostile_names` (a `<script>` package name renders escaped); `test_page_shows_vuln_db_age`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** The page runs `python3 bin/wd2l/sbom_report.py --out … --view … --scan …` as a subprocess, without `-I`, with `WD2L_OS_ROWS` set to a JSON file of `[name, major]` pairs (Task 2). `write_reports` puts the gzipped SPDX, CycloneDX and grype files under `artifacts_root/reports/<drop>/`. It puts the page and `secrets.json` under `branch_root/reports/<drop>/`. Each report entry carries its `location`. Add `test_reports_split_branch_and_artifacts`: no `.gz` file lands under the branch root.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit.** `feat(vetting): analyse each image and RPM and render one page per drop (#TBD)`.

### Task 8: Wire it in: the job, the record and the schema

**Files:** `bin/vet_drops.py`, `bin/checks.py`, `bin/records.py`, `bin/gitrepo.py`; `catalog/schema/vetting-record.schema.json` and the test copy; `catalog/tools/tests/` examples; `tests/test_run.py`, `tests/test_records.py`.

**Interfaces:** `checks.Ctx` gains `analyse`; `records.build(verdict, pipeline, analyses=None, reports=None)`; each `reports[]` item is `{kind, path, sha256, location}`, with `location` in the schema as an enum of `branch` and `artifacts`; `GitBranch.clear_reports(drop)`; config keys `VET_ANALYSE_MIN_MB` (digits, required when a drop has images or RPMs) and `VET_EL_DISTRO` (`^[a-z]+$`).

- [ ] **Step 1: Failing tests.** `test_critical_finding_keeps_passed`; `test_record_has_analysis_and_reports`; `test_record_validates_with_new_schema`; `test_job_never_writes_decision`; `test_no_vuln_db_is_fault_only_for_image_or_rpm_drops`; `test_revet_clears_reports`; `test_log_lines_ok_summary_records_unchanged`; `test_vulndb_and_analysis_lines`; `test_dry_run_plans_analyse`; `test_bad_analyse_min_mb_is_bad_config`; catalog suite: `test_record_with_analysis_valid`, `test_record_with_unknown_analysis_field_invalid`, `test_fixture_copy_matches_schema`.
- [ ] **Step 2: Run, see them fail.** `bash run-tests.sh vetting` and `catalog`.
- [ ] **Step 3: Implement.** Add `analysis` (without `gated` and `secrets`) to verdict items. Commit reports, records and verdict together.
- [ ] **Step 4: Run, see them pass.** `bash run-tests.sh all`.
- [ ] **Step 5: Commit.** `feat(vetting): add SBOM and scan results to each vetting record (#TBD)`.

### Task 9: Job settings

**Files:** `lab/inventory/group_vars/gitlab_servers.yml` (`vetting_analyse_min_available_mb: 1500`, `vetting_el_distro: almalinux`); `lab/playbooks/vetting_job.yml` (CI variables `VET_ANALYSE_MIN_MB`, `VET_EL_DISTRO`, and vet-git01's `max_artifacts_size` of 2048 MB through the application settings API); `lab/seed/vetting/.gitlab-ci.yml` (the `vet-drops` job's `artifacts:` block: `paths: [artifacts/reports/]`, `expire_in: 30 days`, `when: always`).

- [ ] **Step 1:** Add the values from Task 1 and the artifacts block. Run `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/vetting_job.yml`. Add a vetting test that the CI file's `vet-drops` job keeps `artifacts/reports/` for 30 days.
- [ ] **Step 2: Commit.** `chore(lab): set the vetting job's analysis memory floor, distro and report artifacts (#TBD)`.

### Task 10: LIVE, GATED. Deploy in order and prove it

Joe gives the go-ahead. Outside :47 to :58, :17 to :30 and 01:40 to 02:20 UTC.

- [ ] **Step 1: Catalog first.** Joe merges the GitHub PR's catalog part (or the whole PR, if Joe prefers one PR). Seed it to dmz-git01: `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01 -e '{"gitlab_seed_update":["catalog"]}'`. Merge that MR.
- [ ] **Step 2: Carry it inward.** Wait for the next acquire and intake, then merge the catalog import MR on vet-git01 (P1-F1-S5). Confirm `catalog/schema/vetting-record.schema.json` on vet-git01's `main` has `analysis`.
- [ ] **Step 3: Push the image.** Confirm the pinned `vet_tools` digest is in the lab registry.
- [ ] **Step 4: Vetting seed MR.** `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'`, then `vetting_job.yml -e vetting_schedule_active=true`. The MR pipeline's unit tests must pass. Merge it.
- [ ] **Step 5: Re-vet.** Run the pipeline with `VET_AGAIN=<latest -oci drop>`, then the latest `-rpm` drop. Save both job logs. Expect `VULNDB`, `ANALYSIS`, the `unshare` mode line, and no `ERROR`.
- [ ] **Step 6: Check the results.** On the `vetting` branch: `reports/<drop>/index.html`, `secrets.json`, and records with `analysis` and `reports`. In the job's artifacts: the per-subject `.gz` files. Every listed sha256 matches its file, wherever it lives. The runner view shows Ubuntu as covered.
- [ ] **Step 7: Screenshots.** `p1-f4-s5-page-runner.png`, `p1-f4-s5-page-rpm.png`, `p1-f4-s5-record.png` in `lab/tools/screenshots/`. Check each for tokens and passwords before saving.
- [ ] **Step 8: Commit.** `docs(lab): screenshots of the SBOM page and record (#TBD)`.

### Task 11: Docs

**Files:** `lab/seed/vetting/README.md` (how to open the page, in three steps; the codes); `docs/as-built/04-vetting-recheck.md` (measured cost, the DB rule, the no-network mode); `cross-enclave-architecture.md` (the analysis pass, the reports layout); `catalog/SIZING.md` (`trivy`); the vault implementation notes.

- [ ] **Step 1:** Write them. Run `python docs/as-built/check_pages.py`.
- [ ] **Step 2: Commit.** `docs: SBOM, scans and reviewer page (#TBD)`.

### Task 12: Finish

- [ ] **Step 1:** `bash run-tests.sh all`, all green.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`, so the spec and plan are in the vault.
- [ ] **Step 3:** Push the branch. `gh pr create --title "feat(vetting): SBOM, scans and reviewer page per image and RPM (P1-F4-S5)" --body-file <file>`. The body has `Closes #TBD`, the live results, the Plan's calls, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** Tell Joe the PR link, the measured numbers, and the Plan's calls. Only Joe merges.

---

## Self-review

- **Spec coverage:** AC1 Tasks 6 and 10; AC2 Task 4; AC3 Task 8; AC4 Tasks 7 and 8; AC5 Tasks 2, 7 and 10; AC6 Task 8; AC7 Tasks 6 and 7; AC8 Task 2; AC9 Task 3; AC10 Task 5; AC11 Task 6; AC12 Task 8; AC13 Tasks 10 and 12.
- **Order risk:** the schema import (Task 10, Steps 1 and 2) must come before the vetting MR (Step 4). Merging the other way gives `RecordInvalid` on every drop.
- **Stop points:** Task 1 Steps 1, 2 and 6.
- **No placeholders left for the builder** except values Task 1 measures (hashes, Trivy version, memory, table names), each named where it is used.
