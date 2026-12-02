# P1-F1-S9 Add a New Product Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new person can add a product to the chain by following one short page, `catalog/ADDING.md`. Snort 3 community rules come through acquire, drop and vet, and pass. A reviewed, named scan exception lets a known false positive through for one product only.

**Architecture:**
- The catalog gains `latest_url_reason`, `md5_list_url` and `scan_exceptions`, with checker rules. A new helper, `catalog/tools/pin_raw.py`, writes a raw entry's SHA-256 and size.
- In vetting, `stage.py` unpacks raw tar files member by member. `scan.py` reads the exceptions of the entry that S3's `catalog-match` proved. A waived hit passes only if a second `--allmatch` scan finds nothing unlisted.
- The `waived` list goes into the verdict and S4's vetting record. A lab-only check (W1) proves the waiver path with a harmless test signature.

**Tech Stack:** Python 3.12 in the AlmaLinux 10.3 `vet-tools` image (standard library and PyYAML). Python 3.15 in `catalog-tools` (PyYAML, jsonschema). ClamAV 1.4.6, `unittest`, GitLab CE CI on dmz-git01 and vet-git01, Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f1-s9-add-a-product-design.md` (approved by Joe, 2026-11-27, with W1). Read it first. It is the authority where this plan is silent.

**Base:** written against `main` at `003afd7`, with S3 (#86, branch `86-p1-f4-s3-catalog-match` at `27f4578`) and S4 (#87, branch `87-p1-f4-s4-vetting-record` at `6eaa616`) read but not merged. **S3 and S4 must merge into `main` before any code is written.** Task 1 merges them in and re-checks every Interfaces block. If something the plan names no longer exists, stop and report. Don't write around it.

## Global Constraints

- **The build can't start until S3 and S4 are on `main`.** Task 1 is gated on that.
- **Job images:** packages from dnf only in `vet-tools`. No pip there. No new dependency anywhere: `pin_raw.py` uses what `catalog-tools` already has.
- **Unit tests run in the job images on the PXE VM,** never on Windows Python (no PyYAML there). Use the runner from Task 1. `python docs/as-built/check_pages.py` may run on Windows.
- **The repo never holds the EICAR string.** Build it at run time with `eicar_bytes()` from `lab/playbooks/files/make_vet_test_drop.py`.
- **The test signature and test exception never reach the reviewed catalog or the scheduled job.** They live only in the W1 check's own folders. The job gains no new option or environment variable.
- **Values pinned by this plan:**
  - `scan_exceptions`: at most 10 items. `signature` pattern `^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$`. `reason` at least 20 characters.
  - `latest_url_reason`: at least 10 characters.
  - `pin_raw.MAX_BYTES = 2 * 1024**3`, the same cap as `acquire_raw.py`.
  - `stage.RAW_TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz")`.
  - W1 test signature `S9-Test-Signature`, marker `S9-WAIVER-TEST-MARKER-c41e`.
- **Codes.** Checker: `SCAN_EXCEPTION` (error), and `FLOATING` as today. Vetting: no new codes. A waived pass is `passed` with `code: null`.
- **The verdict stays `schema: 1`; the record stays `schema_version: 1`.** Both gain an optional `waived` list on a check. An optional field doesn't change the meaning of any existing one.
- **Live work is gated** (Tasks 10 to 12). Joe gives the go-ahead. Never run a check or change between 01:40 and 02:20 UTC. No vetting changes from :47 to :58. No intake changes from :17 to :30.
- **`vetting_job.yml` always runs with `-e vetting_schedule_active=true`.** Without it, the job turns `vet-drops` off.
- **GitLab changes go by seed MR** (`lab/playbooks/gitlab_seed.yml`). Joe merges, or OKs `-e gitlab_seed_merge=true`. A schema change in `catalog/` goes as its own DMZ catalog MR first, then crosses as an import MR.
- **Before a seed MR, run the acquire suite standalone,** laid out as dmz-git01 holds it, not only in the repo.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/100-add-a-product-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`).
- **Commits:** Conventional Commits ending in `(#100)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file and use `git commit -F`. `git push`: retry up to 3 times if SSH times out.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (not settled in the spec; tell Joe at the end)

**Joe concurred with calls 2, 3, 4, 7 and 8 (2026-11-27).** The others still go to Joe at the end.

1. **Exceptions come from the passed `catalog-match` check's `match["entry"]`,** never from the DMZ label. An item with no passed match gets no exceptions. (S3 made this possible. The spec now says so.)
2. **`pin_raw.py` reads the entry with PyYAML.** The spec said "standard library only". PyYAML is already in `catalog-tools`, so there is still no new dependency. The spec is updated.
3. **The checker refuses any signature name containing `eicar`, in any case.** The spec names only `Eicar-Test-Signature`. ClamAV has other EICAR names, such as `Win.Test.EICAR_HDB-1`.
4. **An exception matches the name exactly as `clamscan` prints it.** For the W1 test database that is `S9-Test-Signature.UNOFFICIAL`. Real names from the chain's official database carry no suffix.
5. **Only `found` results can be waived.** `limit` and `encrypted` never are, whatever the list says.
6. **The entry template lives inside `ADDING.md`,** not as a file in `catalog/entries/`. A file there would be checked as a real entry.
7. **Snort's `support_end` is `2027-11-27`,** a check date one year out. `notes` says Talos publishes no end date.
8. **After the live run, the Snort entry is copied into the repo's `catalog/entries/`,** byte for byte from dmz-git01's `main`. That keeps the seed copy in line, so a later catalog seed MR doesn't miss it.
9. **The W1 check is a second play in `vetting_checks.yml`,** with its own guards. It never touches the schedule, Nexus content or the `vetting` branch.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A waived hit hides a real hit in the same file.** The re-scan must find it and reject. Task 4, `test_real_scan_all_names_every_match`; Task 6, `test_unlisted_match_in_the_rescan_rejects`; Task 12's combo case.
2. **The DMZ labels a file with a product that has exceptions, but its bytes match no entry.** No waiver applies, and the hit rejects. Task 6, `test_exceptions_come_from_the_catalog_match_not_the_label`.
3. **A hostile raw `.tar.gz`:** a gzip bomb, 10,000 members, `../` and newline names, a corrupt stream. No path escapes, disk use is capped, and the item is `not-checkable`, never `passed`. Task 5.
4. **`pin_raw.py` fails part way** (MD5 mismatch, a redirect to http, over the cap). The entry file stays byte for byte the same. Task 3, `test_failed_step_leaves_the_entry_byte_identical`.
5. **Malformed `scan_exceptions` reach vetting** (not a list, an item with no `signature`, a bad name). They waive nothing and never crash the job. Task 6, `test_malformed_exceptions_waive_nothing`.

---

## File Structure

- `catalog/schema/catalog-entry.schema.json`: `scan_exceptions`; `source_raw` gains `latest_url_reason` and `md5_list_url`.
- `catalog/schema/vetting-record.schema.json` and its fixture copy `lab/seed/vetting/tests/fixtures/vetting-record.schema.json`: optional `waived` on a check.
- `catalog/tools/validate_catalog.py`: the unversioned-URL rule and `SCAN_EXCEPTION`.
- `catalog/tools/pin_raw.py` (new): the raw bump helper.
- `catalog/tools/tests/`: `test_validate_catalog.py`, `test_vetting_record_schema.py`, `test_pin_raw.py` (new).
- `lab/seed/vetting/bin/clamscan.py`: `--allmatch` re-scan and its parser.
- `lab/seed/vetting/bin/stage.py`: raw tar members.
- `lab/seed/vetting/bin/scan.py`: `exceptions_for`, the re-scan in `flush`, `waived` in `item_check`.
- `lab/seed/vetting/bin/verdict.py`: `Check.waived`. `lab/seed/vetting/bin/vet_drops.py`: pass `entries` to `Scanning`.
- `lab/seed/vetting/tests/`: `test_clamscan.py`, `test_stage.py`, `test_scan.py`, `test_run.py`; `fixtures/clamav-s9/test.ndb` (new).
- `lab/playbooks/files/waiver_check.py` (new) and `lab/playbooks/files/tests/test_waiver_check.py` (new); `lab/playbooks/vetting_checks.yml` (the `waiver` play).
- Docs: `catalog/ADDING.md` (new), `catalog/README.md`, `catalog/CHANGING.md`, `catalog/SIZING.md`, `lab/seed/vetting/README.md`, `lab/README.md`, `docs/as-built/01-control-plane.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`.
- After the live run: `catalog/entries/snort3-community-rules.yaml` (copied from dmz-git01).

---

### Task 1: GATED. Merge S3 and S4, write the runner, and re-check the interfaces

**Gates:** `origin/main` holds the squash commits for S3 `(#86)` and S4 `(#87)`. If either is missing, stop and report. Don't merge the feature branches.

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f1-s9-add-a-product/run-tests.sh` (git-excluded, not committed)

- [ ] **Step 1: Check and merge.** `git fetch`, then `git log --oneline origin/main | grep -E '\(#86\)|\(#87\)'`. Expected: two lines. Then `git merge origin/main`. Expected: no conflicts (this branch holds only the spec and this plan).
- [ ] **Step 2: Write the runner.** Copy `C:/Users/user/Documents/claude-code/asc-87-p1-f4-s4-vetting-record/.superpowers/sdd/2026-11-26-p1-f4-s4-vetting-record/run-tests.sh`. Set `WT` to `/c/Users/user/Documents/claude-code/asc-100-p1-f1-s9-add-a-product` and the remote folder to `~/100-add-a-product-test`. Keep the targets `acquire`, `catalog`, `intake`, `helpers` and `vetting`, and `all`. Re-read every image tag from `lab/inventory/group_vars/all.yml`.
- [ ] **Step 3: Baseline.** `bash <runner> all`. Expected: PASS. If not, stop and report.
- [ ] **Step 4: Re-check the interfaces this plan builds on.** Read the merged code and confirm each one. If any differs, stop and report.
  - `scan.Scanning(nexus, tools, ledger, picker, root, min_mb, clamscan_factory=ClamScan, stager_factory=Stager)`, with `db_for(drop, dm, results)` and `scan_drop(drop, dm, ctx, results) -> (checks, db)`, and the `flush` closure deleting each batch's files in `finally`.
  - `scan.item_check(results, flags, engine, db, sizes=None)`, where `results` is a list of `(Staged, Result)`.
  - `clamscan.Result(kind, name)`, `parse_clamscan(rc, stdout, paths)`, `ClamScan.scan(paths)`, and `FLAGS` without `--allmatch`.
  - `stage.Stager._stage_file`, `_unit(local, label, item, inplace=False, expand_rpm=True)`, `_need_space`, `MAX_MEMBERS`, `MEMBER_NAME_MAX`, `MAX_UNPACK_BYTES`, and the `unreadable` and `not_scanned` lists.
  - `verdict.Check(name, result, code, detail, match=None)`, whose `to_json` emits four keys.
  - In `vet_drops.vet_drop`, `results` comes from `checks.check_group`, holds each item's `catalog-match` check, and is passed to `scan_drop`. A passed `catalog-match` has `match["entry"]`.
  - `vet_drops.main` loads `entries = catalog.load(...)` and builds `Scanning(...)` with `DbPicker(verdicts, entries)`.
  - `records.build` copies each check with `dict(c)`, and the record schema's check items have `additionalProperties: false`.

### Task 2: Catalog schemas and checker

**Files:**
- Modify: `catalog/schema/catalog-entry.schema.json`, `catalog/schema/vetting-record.schema.json`, `lab/seed/vetting/tests/fixtures/vetting-record.schema.json`, `catalog/tools/validate_catalog.py`, `catalog/README.md`
- Test: `catalog/tools/tests/test_validate_catalog.py`, `catalog/tools/tests/test_vetting_record_schema.py`

**Interfaces:**
- Produces, in the entry schema:
  - Top level: `scan_exceptions`, an array with `maxItems: 10`. Each item is an object with `additionalProperties: false`, required `signature` (string, the pinned pattern) and `reason` (string, `minLength: 20`).
  - `source_raw`: `latest_url_reason` (string, `minLength: 10`) and `md5_list_url` (the schema's existing https URL definition). Both go in `dependentRequired` on `url`.
- Produces, in the record schema (both copies, byte-equal): a check may carry `waived`, an array with `minItems: 1`. Each item has `additionalProperties: false` and required `signature` (the same pattern), `file` (string, `minLength: 1`) and `reason` (string, `minLength: 20`). A check with `waived` must have `name: "malware-scan"` and `result: "passed"` (an `if`/`then`, as the schema already uses).
- Produces, in `validate_catalog.py`:
  - `check_floating`: a raw `url` with no version in its path is accepted when `source.latest_url_reason` is set. A floating word in the path still fails `FLOATING`.
  - `check_scan_exceptions(entry, path) -> list[Finding]`, code `SCAN_EXCEPTION`, called from `validate`. It refuses a name starting `Heuristics.Limits.` or `Heuristics.Encrypted.`, a name containing `eicar` in any case, and a duplicate name. Add the code to the module's docstring list.

- [ ] **Step 1: Failing tests** in `test_validate_catalog.py`:
  - `test_unversioned_raw_url_needs_a_reason`: Snort's URL with no reason is `FLOATING`; with `latest_url_reason` it has no findings.
  - `test_floating_word_still_fails_with_a_reason`: `.../latest/file.tar.gz` plus a reason is still `FLOATING`.
  - `test_latest_url_reason_needs_url` and `test_md5_list_url_must_be_https`: `SCHEMA`.
  - `test_scan_exception_refuses_limits_encrypted_and_eicar`: `Heuristics.Limits.Exceeded.MaxFileSize`, `Heuristics.Encrypted.Zip`, `Eicar-Test-Signature` and `Win.Test.EICAR_HDB-1` each give one `SCAN_EXCEPTION`.
  - `test_scan_exception_refuses_duplicates`, `test_scan_exception_short_reason_is_schema`, `test_eleven_scan_exceptions_is_schema`, `test_wildcard_signature_is_schema` (`Html.Trojan.*`).
  - `test_good_scan_exception_passes`: `Html.Trojan.Blackhole-65` with a 20-character reason. No findings.
- [ ] **Step 2: Failing tests** in `test_vetting_record_schema.py`:
  - `test_passed_scan_check_may_carry_waived`: a record whose `malware-scan` check is `passed` with one `waived` item is valid.
  - `test_waived_on_a_failed_check_is_invalid` and `test_waived_on_another_check_is_invalid`.
  - `test_waived_item_with_extra_key_is_invalid`.
  - The existing drift test still compares the two schema copies.
- [ ] **Step 3: Run** `bash <runner> catalog` and `bash <runner> vetting`. Expected: the new tests FAIL.
- [ ] **Step 4: Implement** as in Interfaces. Copy the record schema to the fixture byte for byte. In `catalog/README.md`, describe the three new fields in the field list, in two or three lines each.
- [ ] **Step 5: Run** `bash <runner> catalog` and `bash <runner> vetting`. Expected: PASS. Also run `validate_catalog.py` over the repo's `catalog/entries`. Expected: no new findings.
- [ ] **Step 6: Commit** `feat(catalog): scan exceptions and reasoned latest-only raw URLs (#100)`.

### Task 3: `pin_raw.py`, the raw bump helper

**Files:**
- Create: `catalog/tools/pin_raw.py`, `catalog/tools/tests/test_pin_raw.py`

**Interfaces:**
- Consumes: Task 2's `source.md5_list_url`.
- Produces:
  - CLI: `python catalog/tools/pin_raw.py <entry-id> [--entries DIR]`. `DIR` defaults to `catalog/entries`. Exit 0 on success, 1 on `PinError`, with one `ERROR <text>` line.
  - `class PinError(Exception)`. `MAX_BYTES = 2 * 1024**3`.
  - `download(url, cap=MAX_BYTES) -> tuple[str, str, int]`: SHA-256 hex, MD5 hex and size. Https only, at the start and after every redirect. Over `cap` stops and raises.
  - `fetch_text(url, cap=1024**2) -> str`: the same rules, decoded as UTF-8.
  - `md5_line(text, name) -> str | None`: the MD5 on the line whose second field equals `name`. Two such lines raise `PinError`.
  - `rewrite(text, sha256, size) -> tuple[str, dict]`: replaces the value on the one indented `sha256:` line and the one column-0 `size_bytes:` line. Every other byte stays the same. It returns the new text and `{"sha256": old, "size_bytes": old}`. Zero or several of either line raises `PinError`.
  - `pin(entry_id, entries_dir, download=download, fetch_text=fetch_text, out=sys.stdout) -> int`: loads `<entries_dir>/<entry_id>.yaml` with PyYAML. It needs `ecosystem: raw`, a `source.url` and `verification.method: sha256`. It checks the MD5 against `md5_list_url` when set, using the URL's basename. It writes the file only after every check has passed. It prints `sha256: <old> -> <new>` and `size_bytes: <old> -> <new>`.
  - It never runs git, and never pushes.

- [ ] **Step 1: Failing tests** with fake `download` and `fetch_text`:
  - `test_good_bump_changes_only_two_lines`: the diff between old and new text is exactly the two lines, and the output names old and new values.
  - `test_md5_mismatch_stops`, `test_missing_md5_line_stops`, `test_two_md5_lines_for_one_name_stops`.
  - `test_entry_without_url_stops`, `test_non_raw_entry_stops`, `test_unknown_id_stops`.
  - `test_several_sha256_lines_stops`.
  - `test_failed_step_leaves_the_entry_byte_identical`: for each failure above, the file's bytes and modification time are unchanged.
  - `test_redirect_to_http_is_refused` and `test_over_the_cap_stops`: a local opener stub that returns a 302 to `http://...`, and one that streams `MAX_BYTES + 1` bytes (use a small `cap`).
  - `test_md5_line_reads_the_vendor_format`: `"  8cc2561d... snort3-community-rules.tar.gz\n"`.
- [ ] **Step 2: Run** `bash <runner> catalog`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Use `urllib.request` with a redirect handler that refuses any non-https target, the way `acquire_raw.py` does. Hash while streaming; never hold the whole file in memory.
- [ ] **Step 4: Run** `bash <runner> catalog`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(catalog): pin_raw.py writes a raw entry's sha256 and size (#100)`.

### Task 4: `clamscan.py`: the `--allmatch` re-scan

**Files:**
- Modify: `lab/seed/vetting/bin/clamscan.py`
- Create: `lab/seed/vetting/tests/fixtures/clamav-s9/test.ndb`
- Test: `lab/seed/vetting/tests/test_clamscan.py`

**Interfaces:**
- Produces:
  - `Result` gains `allmatch: bool = False`.
  - `parse_clamscan_all(rc, stdout, path) -> list[Result]`: every line for `path`, in order, with `allmatch=True`. The same line forms and errors as `parse_clamscan`. No line for `path` is a `ToolError`.
  - `ClamScan.scan_all(path) -> list[Result]`: one run on one file with the same flags plus `--allmatch`. It checks memory first, like `scan`. A crash, a hang or an exit 2 with no result lines gives `[Result("crashed", None, allmatch=True)]`. A database load failure is a `ToolError`, as in `scan`.
- `fixtures/clamav-s9/test.ndb`: two lines, `S9.Test.Waived:0:*:<hex of "S9-WAIVED-MARKER-1b7d">` and `S9.Test.Other:0:*:<hex of "S9-OTHER-MARKER-5e02">`.

- [ ] **Step 1: Failing tests** (fake `tools.run` unless named "real"):
  - `test_parse_all_keeps_every_found_line`: three `FOUND` lines for one path give three results, in order.
  - `test_scan_all_argv_has_allmatch_and_the_pinned_flags`.
  - `test_scan_all_crash_is_crashed` and `test_scan_all_checks_memory_first`.
  - `test_scan_all_database_load_failure_is_a_tool_error`.
  - Real, with `db_dir` = `fixtures/clamav-s9`: `test_real_scan_all_names_every_match`. A file with the Waived marker at offset 0 and the Other marker at 64 KiB. `scan` names exactly one of the two; `scan_all` names both, with `.UNOFFICIAL`.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Share the argv and the run with `scan` rather than copy them.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vetting): an --allmatch re-scan for one file (#100)`.

### Task 5: `stage.py`: raw tar files, member by member

**Files:**
- Modify: `lab/seed/vetting/bin/stage.py`
- Test: `lab/seed/vetting/tests/test_stage.py`

**Interfaces:**
- Produces:
  - `RAW_TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz")`, matched against `item.path.lower()` for file items.
  - For such an item, `_stage_file` stages each regular member first, then the whole file, as today. It reads the file with `tarfile.open(local, "r|*")`, as a stream.
  - Each member's label is `"<item.path> (member <name>)"`, with the name cleaned and cut at `MEMBER_NAME_MAX`. The member goes through `_unit(..., inplace=True, expand_rpm=False)`. The stager doesn't unpack archives inside members; ClamAV reads those.
  - Rules: call `_need_space(m.size)` before each member. More than `MAX_MEMBERS` members, a sparse member, a non-regular member with data, or a `tarfile` or gzip error marks the item `unreadable`. The whole file is still staged. Total unpacked bytes over `max_unpack` cut the member, mark the item `over_cap`, and stop reading.
  - Member names are never used as paths: each member is written to `self._name()`.

- [ ] **Step 1: Failing tests:**
  - `test_raw_tar_gz_stages_members_then_the_file`: two members give three staged files, labels as above, with the whole file last.
  - `test_raw_tar_member_names_never_become_paths`: names with `../`, a newline and 10,000 characters. Every staged path is under the root, and labels are at most `MEMBER_NAME_MAX` characters of name.
  - `test_raw_gzip_bomb_is_over_cap`: a small `max_unpack` and a member that unpacks past it. The item is `over_cap`, and disk use stays under the cap.
  - `test_too_many_members_is_unreadable` and `test_corrupt_gzip_is_unreadable`: the whole file is still staged.
  - `test_zip_and_plain_files_are_staged_whole`: a `.zip` and a `.rules` file each give one staged file, as today.
  - Real: `test_real_marker_in_a_raw_tar_member_is_found`. With S2's `fixtures/clamav`, the member's staged file is `found`, and its label names the member.
- [ ] **Step 2: Run** `bash <runner> vetting`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Reuse `_members`' rules where they fit, but not its `r:` mode: raw files are compressed.
- [ ] **Step 4: Run** `bash <runner> vetting`. Expected: PASS. Existing RPM, zstd and OpenShift tests are unchanged.
- [ ] **Step 5: Commit** `feat(vetting): scan raw tar files member by member (#100)`.

### Task 6: `scan.py` and the verdict: scan exceptions

**Files:**
- Modify: `lab/seed/vetting/bin/scan.py`, `lab/seed/vetting/bin/verdict.py`, `lab/seed/vetting/bin/vet_drops.py`, `lab/seed/vetting/README.md`
- Test: `lab/seed/vetting/tests/test_scan.py`, `lab/seed/vetting/tests/test_run.py`

**Interfaces:**
- Consumes: Task 4's `ClamScan.scan_all` and `Result.allmatch`; Task 2's `waived` record shape.
- Produces:
  - `exceptions_for(item_path, results, entries) -> dict[str, str]`: signature to reason. It reads only the item's passed `catalog-match` check, `match["entry"]`, then that entry's `scan_exceptions`. A missing match, an unknown entry, a non-list value, or an item without a valid `signature` and `reason` adds nothing. It never raises.
  - `Scanning(..., entries=None)`. `None` means no exceptions, so S2's behaviour is unchanged.
  - In `flush`: for each staged file whose result is `found` with a name in its item's exceptions, call `clam.scan_all(s.path)` **before** the file is deleted. Store the list in `rescans[s.path]`.
  - `item_check(results, flags, engine, db, sizes=None, exceptions=None, rescans=None)`. In order:
    1. Any `found` not in `exceptions`, in the first scan or a re-scan: `failed`, `MALWARE_FOUND`, naming the first unlisted signature.
    2. A listed `found` with no re-scan for its path: `not-checkable`, `NOT_SCANNED`.
    3. A crashed re-scan: `not-checkable`, `SCAN_CRASHED`.
    4. Then the crash, limit and unreadable rules, as today. `limit` and `encrypted` are never waived.
    5. A pass with listed hits: detail `"... nothing found except waived: <names>"`, and `waived` as a list of `{signature, file: clean_label(label), reason}`, sorted and without duplicates.
  - Files are counted by unique staged path, so a re-scan doesn't double the count.
  - `verdict.Check` gains `waived: list | None = None`. `to_json` adds `waived` only when it is not empty.
  - `vet_drops.main` passes `entries=entries` to `Scanning`.

- [ ] **Step 1: Failing tests** in `test_scan.py` (with `FakeClam`, `FakeStager`, `FakePicker`, `FakeDm`; `FakeClam` gains `scan_all`):
  - `test_listed_hit_passes_with_waived`: detail names it; `waived` has the signature, file label and reason; `code` is `None`.
  - `test_unlisted_hit_still_rejects`.
  - `test_unlisted_match_in_the_rescan_rejects`: the first scan names a listed hit; `scan_all` adds an unlisted one. `MALWARE_FOUND`, naming the unlisted one.
  - `test_rescan_runs_before_the_file_is_deleted`: `FakeClam.scan_all` asserts the path exists.
  - `test_crashed_rescan_is_scan_crashed`.
  - `test_limits_are_never_waived`: a `limit` result whose name is listed is still `SCAN_LIMIT`.
  - `test_exceptions_come_from_the_catalog_match_not_the_label`: an item labelled `snort3-community-rules` whose `catalog-match` failed, with Snort's entry listing the hit. `MALWARE_FOUND`.
  - `test_exceptions_do_not_spread`: the same hit in a `grype-db` item, in the same drop. `MALWARE_FOUND`.
  - `test_malformed_exceptions_waive_nothing`: `scan_exceptions` as a string, a dict, and a list with an item missing `signature`. No crash; `MALWARE_FOUND`.
  - `test_no_entries_is_s2_behaviour`: `entries=None` and a hit. `MALWARE_FOUND`, and `scan_all` is never called.
  - `test_waived_member_and_whole_file_are_both_named`: a tar member and its whole file both hit. `waived` has two items, files counted once each.
- [ ] **Step 2: Failing tests** in `test_run.py`:
  - `test_waived_check_reaches_the_verdict_and_a_valid_record`: a full fake run. The verdict's `malware-scan` check has `waived`, and the record built from it validates against the fixture schema.
  - `test_check_without_waived_has_four_keys`.
- [ ] **Step 3: Run** `bash <runner> vetting`. Expected: FAIL.
- [ ] **Step 4: Implement** as in Interfaces. In the vetting README, add a short "Scan exceptions" part: where they come from, the re-scan, and what the verdict records.
- [ ] **Step 5: Run** `bash <runner> all`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(vetting): honour a product's reviewed scan exceptions (#100)`.

### Task 7: The W1 lab check

**Files:**
- Create: `lab/playbooks/files/waiver_check.py`, `lab/playbooks/files/tests/test_waiver_check.py`
- Modify: `lab/playbooks/vetting_checks.yml`

**Interfaces:**
- Consumes: Tasks 4 to 6, `scan_db.files_from_verdict` and `scan_db.stage`, and `eicar_bytes()`.
- Produces, in `waiver_check.py` (vetting modules imported inside functions, so its tests run in the `helpers` target):
  - `SIGNATURE = "S9-Test-Signature"`, `MARKER = b"S9-WAIVER-TEST-MARKER-c41e"`, `EXCEPTION_NAME = SIGNATURE + ".UNOFFICIAL"`.
  - `ndb_line() -> str`: `"S9-Test-Signature:0:*:<MARKER as hex>"`.
  - `build_files(work, eicar) -> dict[str, str]`, case name to path:
    - `marker`: `s9-marker.tar.gz`, one member holding `MARKER`.
    - `combo`: `s9-combo.zip`, stored (`ZIP_STORED`), with the marker member first and the EICAR member second.
  - `class LocalNexus(root)`: `size(repo, qpath)` and `download(repo, qpath, local)`, read from `root`. It is what the stager calls.
  - `class FixedDbScanning(scan.Scanning)`: `db_for` returns a fixed `ScanDb` on the W1 database folder. Nothing else is overridden.
  - `fetch_db(args)` (mode `fetch-db`): builds the Nexus client as `vet_drops.main` does, then `files_from_verdict(verdict, entry)` and `stage(...)`. It copies the `.cvd` files into `--out`.
  - `run_cases(db_dir, work) -> list[dict]` (mode `cases`): writes `s9-test.ndb` beside the copied database. It makes passed `catalog-match` results by hand, then runs four cases. It returns one dict per case with `case`, `result`, `code`, `detail` and `waived`:
    - `reject`: `marker` as `snort3-community-rules`, no exceptions. Expect `failed MALWARE_FOUND`.
    - `waive`: `marker` as Snort with `EXCEPTION_NAME`. Expect `passed`, with `waived` naming the member and the whole file.
    - `allmatch`: `combo` as Snort with `EXCEPTION_NAME`. A plain `ClamScan.scan` first must name the S9 signature, or the case fails `LAYOUT: clamscan named <x> first`. Expect `failed MALWARE_FOUND` on an EICAR name.
    - `scope`: `marker` as `grype-db`, in the same run as `waive`. Expect `failed MALWARE_FOUND`.
  - `main` prints one JSON line per case, and exits 1 if any case doesn't match.
- Produces, in `vetting_checks.yml`: a second play, `hosts: vet-git01`, `become: true`, `tags: [waiver]`, needing `-e waiver_feed_drop=<a passed -feed drop>`.
  - Guards: the time windows, and no vetting pipeline running.
  - It copies `lab/seed/vetting/bin`, `waiver_check.py` and `make_vet_test_drop.py` into a temp folder.
  - It reads the feed drop's verdict from the `vetting` branch and its ledger record through the API.
  - Run 1: the `vet-tools` image, `--network host`, the job's read-only Nexus user in an env file (mode 0600, `no_log`), `fetch-db` mode.
  - Run 2: `--network none --memory {{ vetting_runner_memory_mb }}m`, `cases` mode. It asserts every case line.
  - An `always:` block removes the temp folder and the env file. The play never writes to Nexus, GitLab or the schedule.
  - The header comment lists the tag and how to run it.

- [ ] **Step 1: Failing tests** in `test_waiver_check.py`:
  - `test_ndb_line_matches_the_marker`.
  - `test_build_files_layout`: the zip is stored, with the marker member first; the tar.gz has one member.
  - `test_source_never_holds_the_eicar_string`: read the helper's own source.
  - `test_case_mismatch_exits_1`: `main` with a stubbed `run_cases` that returns one wrong result.
- [ ] **Step 2: Run** `bash <runner> helpers`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 3: Try the cases on the PXE VM,** not the enclave. Use the `vet-tools` image, S2's `fixtures/clamav` in place of the chain's database, and the repo's code. Expected: all four cases print as expected, except that `allmatch` names no EICAR signature (the test database lacks one). Record the output for Task 12.
- [ ] **Step 4: Syntax-check** the playbook: `lab/run-tools.sh ansible-playbook lab/playbooks/vetting_checks.yml --syntax-check`. Expected: no errors.
- [ ] **Step 5: Commit** `test(lab): a lab-only check of the scan waiver path (#100)`.

### Task 8: `catalog/ADDING.md`, first draft

**Files:**
- Create: `catalog/ADDING.md`
- Modify: `catalog/README.md`, `catalog/CHANGING.md` (a link at the top of section B), `catalog/SIZING.md` (one line)

- [ ] **Step 1: Write the page** in the shape of spec section 4, about 150 to 250 lines. It must have:
  - The flow diagram from the spec.
  - A "the lab" box holding every lab name once: dmz-git01 and its catalog URL, vet-git01, the PXE VM, the image names. It says the lab's shared `root` sign-in is a lab gap: in production, two people approve.
  - The entry template, inline, with Snort's values (Plan's call 6). `support_end: 2027-11-27` (Plan's call 7).
  - The `pin_raw.py` command, in the image the DMZ catalog CI uses, run from the clone on the PXE VM.
  - Step 5 says the drop waits for your import MR to merge (S3's wait), so a late merge only delays it.
  - Step 7's false-positive path: how to read the hit, what counts as a false positive, the exception's fields, and `VET_AGAIN`. "If you're unsure, it isn't a false positive: stop and ask."
  - The "Why this is safe" table and the "If something goes wrong" list from the spec.
- [ ] **Step 2: Link it.** One line in `catalog/README.md`'s opening. One line at the top of `CHANGING.md` section B. In `SIZING.md`: a raw file skips the sizing run, because `pin_raw.py` measures the real file.
- [ ] **Step 3: Check.** Every command on the page names a file or flag that exists on the branch. Every sentence is 30 words or fewer.
- [ ] **Step 4: Commit** `docs(catalog): a step-by-step page for adding a product (#100)`.

### Task 9: Docs

**Files:**
- Modify: `docs/as-built/01-control-plane.md`, `docs/as-built/04-vetting-recheck.md`, `cross-enclave-architecture.md`, `lab/README.md`

- [ ] **Step 1: Write.** Control plane: the new fields, `pin_raw.py` and `ADDING.md`. Vetting: raw tar members, exceptions and the re-scan, and `waived` in the verdict and record. Architecture: the exception rule (named, reasoned, reviewed, one entry, re-checked with `--allmatch`). Lab README: the `waiver` tag. Leave the proof's results for Task 13.
- [ ] **Step 2: Check.** `python docs/as-built/check_pages.py` on Windows. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 3: Commit** `docs: scan exceptions, raw tar members and the add-a-product page (#100)`, and push.

### Task 10: LIVE, GATED. Deploy the catalog and vetting changes

**Gates:** Joe has given the go-ahead. The time windows hold. Refresh `~/100-add-a-product-lab` from the branch before each step that runs a playbook.

- [ ] **Step 1: The acquire suite, standalone.** Lay out the acquire project and the branch's `catalog/` as dmz-git01 holds them, and run its tests in `acquire-tools`. Expected: PASS.
- [ ] **Step 2: The DMZ catalog seed MR** (schema and tools only; no Snort entry): `gitlab_seed.yml --limit dmz-git01 -e '{"gitlab_seed_update":["catalog"]}' -e gitlab_seed_update_title="catalog: scan exceptions and pin_raw (P1-F1-S9)"`. Expected: its pipeline is green. After Joe merges, the acquire run is green.
- [ ] **Step 3: The import MR on vet-git01.** When the catalog drop crosses, Joe merges the import MR. Then check that both schema files on vet-git01's catalog `main` are byte-equal to the branch's.
- [ ] **Step 4: The vetting seed MR:** `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}' -e gitlab_seed_update_title="vetting: scan exceptions (P1-F1-S9)"`. Expected: green `unit-tests`, including the real `clamscan` tests. Joe merges. No `vet-tools` rebuild is needed.
- [ ] **Step 5: Re-vet the raw tar drops.** Find the newest drops holding syft, grype and oc-mirror. For each, run `vet-drops` with `VET_AGAIN=<drop>`, one at a time. Compare each item's result with its old verdict.
  - If real vendor content turns `MALWARE_FOUND`, stop and report to Joe. Don't add an exception.
  - Record every new `SCAN_LIMIT` or `SCAN_UNREADABLE`, with its label.
- [ ] **Step 6: Checks.** `vetting_checks.yml --tags tonight,match,records`. Expected: PASS.

### Task 11: LIVE. Add Snort by following `ADDING.md` exactly

**Gates:** Task 10 is done. The time windows hold.

- [ ] **Step 1: Follow the page, word for word,** from the PXE VM shell and the browser. Time each human step in minutes. Where a step doesn't work as written, note what happened and what fixed it.
- [ ] **Step 2: Expected:** the DMZ MR is green, the acquire run fetches the file, the import MR shows the new entry, and the drop's verdict is `passed`.
  - On `MALWARE_FOUND`, stop. Show Joe the hit before any exception is added.
  - On `DIGEST_MISMATCH` (Talos updated), follow the page's own fix, and note it.
- [ ] **Step 3: Fix the page** from the notes. Fix anything in `CHANGING.md` the run proved wrong.
- [ ] **Step 4: Commit** `docs(catalog): fix ADDING.md from the live Snort run (#100)`, and push.

### Task 12: LIVE. Run the W1 check, and take the screenshots

**Gates:** Task 10 is done. Not from :47 to :58.

- [ ] **Step 1: Run** `vetting_checks.yml --tags waiver -e waiver_feed_drop=<the newest passed -feed drop>`. Expected: PASS, with the four case lines. Save them for the notes.
- [ ] **Step 2: Screenshots,** one to three, with `lab/tools/screenshots/`. Suggested: the DMZ MR with `pin_raw.py`'s output, the import MR's diff, and Snort's passing verdict. No secrets visible. Save them under the vault's `screenshots/P1-F1-S9/`, and add them to the Screenshots note under the story's ID.

### Task 13: Record the proof, and open the PR

**Files:**
- Create: `catalog/entries/snort3-community-rules.yaml` (copied from dmz-git01's catalog `main`)
- Modify: `docs/as-built/01-control-plane.md` and `docs/as-built/04-vetting-recheck.md` ("What was proven")
- Vault: [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md), [P1-F1 Control plane](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F1%20Control%20plane.md), [P1-F4 Vet](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F4%20Vet.md), [Kanban](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/Kanban.md)

- [ ] **Step 1: Copy the entry** (Plan's call 8). Check it is byte-equal to dmz-git01's copy, and that `validate_catalog.py` passes over the repo's entries.
- [ ] **Step 2: Write the results:** the human steps and minutes, each page fix, the re-vet comparison, the W1 case lines, and this plan's calls. Put a P1-F1-S9 section in the implementation notes.
- [ ] **Step 3: Vault updates.**
  - In the feature note's P1-F1-S9 section: set the status, and mark acceptance 6 as proven by W1.
  - Add "update `ADDING.md` steps 5 and 7" to P1-F4-S6 and S7 in `P1-F4 Vet.md`, and to P1-F1-S8.
  - Move the Kanban card.
- [ ] **Step 4: Check.** `python docs/as-built/check_pages.py`. Expected: exit 0. `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `docs: record the add-a-product proof (#100)`, push, and run `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 6: Open the PR.** Write the body to a scratchpad file. Run `gh pr create --base main --title "feat(catalog): add a new product step by step, with scan exceptions" --body-file <file>`. The body covers what changed, the MRs, the Snort run's minutes, W1's results and the calls. It has `Closes #100`, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. After it merges, run `sync_to_vault.py` again.

---

## Self-review

- **Spec coverage:**
  - Goal 1 and 2 (the page and its safety table): Task 8, fixed in Task 11. Goal 3 (Snort passes): Task 11. Goal 4 (exceptions): Tasks 2, 4 and 6. Goal 5 (a quick update): Task 3, and the page's "Update a product".
  - Spec section 1 (the entry): Tasks 2, 8 and 13. Section 2 (`pin_raw.py`): Task 3. Section 3 (exceptions and archive names): Tasks 2, 4, 5 and 6. Section 4 (the page): Task 8. Section 5 (build order): Tasks 2 to 12, in that order.
  - Acceptance 1 and 2: Tasks 8 and 11. Acceptance 3: Task 3. Acceptance 4: Task 2. Acceptance 5: Tasks 4 to 6. Acceptance 6: Tasks 11 and 12. Acceptance 7: Tasks 8 and 9. Acceptance 8: Task 12. Acceptance 9: Task 13.
  - The anti-goals: no hidden hit (Review Focus 1); no spread (`test_exceptions_do_not_spread`, W1 `scope`); no test product in the catalog (Global Constraints, Task 7).
  - The risks: Talos updating mid-way is on the page (Task 8) and handled in Task 11. Page drift is the vault line in Task 13.
- **Names** are spelled the same everywhere: `scan_exceptions`, `latest_url_reason`, `md5_list_url`, `SCAN_EXCEPTION`, `check_scan_exceptions`; `PinError`, `download`, `fetch_text`, `md5_line`, `rewrite`, `pin`; `Result.allmatch`, `parse_clamscan_all`, `scan_all`; `RAW_TAR_SUFFIXES`; `exceptions_for`, `rescans`, `waived`; `LocalNexus`, `FixedDbScanning`, `run_cases`, `fetch_db`.
- **Known differences from the spec:** `pin_raw.py` uses PyYAML (Plan's call 2; the spec is updated). The checker refuses every EICAR name, not only one (Plan's call 3).
