# P1-F5-S2 OpenShift Content into the Approved Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** S1's promote job gains an `ocp-archive` handler. An approver clicks `approve-promotion`, and the job pushes a vetted oc-mirror archive set into `approved-docker` with `oc-mirror --v2` disk-to-mirror, with no internet. It checks every digest against the acquisition record, then removes the archives from quarantine.

**Architecture:**
- `ocp_promote.py` moves one archive set as a unit. It checks the records, the acquisition record and the rebuilt ISC. Then it downloads, runs d2m into `ocp/<set12>`, and checks each digest.
- Last, it writes `set.json`, the records and the index, then deletes the archives.
- `vet-tools` gains oc-mirror 4.22.22, pinned to the catalog's `oc-mirror-client` hash.
- A measurement comes first. Its numbers decide whether the move fits the promotion runner's 768 MB cap.

**Tech Stack:** Python 3.12 in `vet-tools` (AlmaLinux 10.3, PyYAML, python3-jsonschema), oc-mirror 4.22.22 (rhel9 build), `skopeo`, `unittest`; GitLab CE CI on vet-git01; Nexus CE 3.98.3; Ansible through `lab/run-tools.sh`.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f5-s2-ocp-approved-registry-design.md`. Read it first. It is the authority where this plan is silent. Where the spec carries a "Changed by pre-flight" note, the note wins.

## Pre-flight amendments (2026-11-29)

A conflict scan compared this plan with what P1-F5-S1 built. Its findings are in `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/preflight.md` (C1 to C21, D1 to D7, P3-1 to P3-13). Joe's rulings are in the ledger, `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/progress.md`, section "Pre-flight". Each task below already carries the rulings that touch it. The list:

- **Ruling A:** this branch is stacked on P1-F5-S1's branch (PR #145, head 2fc9208). Expect a rebase when #145 merges (C19).
- **Ruling B:** every "Ruling" column in `preflight.md` is adopted as written, except where C to F below say otherwise.
- **Ruling C (D2):** ocp promotion is approve-only. `policy.OCP_NEEDS_APPROVAL` stays `True`. An `auto` ocp record is refused as `NOT_PROMOTABLE`. There is no auto path (Tasks 4 and 6).
- **Ruling D (P3-7):** the live approve click needs Joe, because an ocp approval is a case that vetting could not fully check. Task 6 waits for Joe's OK, or Joe clicks. The click runs with `PROMOTION_SKIP` naming the three items that already wait on Joe: two almalinux bootc images and grype-db `latest.json`.
- **Ruling E (P3-3):** the set move runs in the `approve-promotion` job, which has the promotion identity (P.14). Its cap is `promotion_runner_memory_mb` 768. Task 1 measures oc-mirror's disk-to-mirror peak. If peak plus 300 MB is over 768, Task 1 reports the number and stops. The controller then rules on a raise, and on keeping the job from overlapping vetting.
- **Ruling F (C16, P3-10):** no test push goes to `approved-docker` (ALLOW_ONCE, no GC). Task 1 proves the three-segment path with a tiny throwaway image in `quarantine-docker`, through the same Caddy route. It also reads `approved-docker` `/v2/<three-segment>/tags/list` and the promotion role's docker privileges. The first real `approved-docker` push is Task 6.
- **Ruling G:** every `#TBD` is `#147`.
- **Ruling H:** the test runner is copied from S8's `run-tests.sh` (Task 1, Step 2).
- **Other findings** are placed in the task that acts on them:
  - Task 1: the stack (C19), the vetted drop (P3-2), credentials (P3-5), the runner (Ruling H), the trial image (P3-13), the three-segment path (P3-10, Ruling F), the memory rule (P3-3, Ruling E), disk (P3-11), the time windows (P3-4), the retry rule (P3-12, C16).
  - Task 2: the schema branch and identical fixture (D4), the entry shape (D6), the `vet-tools` commit (C12, P3-13), the MR chain (P3-9).
  - Task 3: `set12` bytes (C3), the copy and its test (C10, C11), the catalog source (P3-1).
  - Task 4: the skip sites (D1), approve-only (D2), the waiting list (D3), the raw read-back (D5), the helpers (D7), reuse of `group_records` (C2), set order (C1), repeat-safe steps (C4, P3-12), fault codes (C5), optional validators (C6), the `Images` auth file (C7), the child environment (C8), the acquisition record (C9), the ISC compare (P3-1).
  - Task 5: both timeouts (C13), the curl exit codes (C14), the tool pin test (C15), the runner restart (P3-6), the cap (P3-3).
  - Task 6: the approver click (D2, Ruling D), `PROMOTION_SKIP` (P3-7), one proof run (P3-8), the MR chain (P3-9, D4), the vetted drop (P3-2), the windows (P3-4), the runner restart (P3-6), the known limit (C16), the screenshot crop (C17).
  - Task 7: `docs/as-built/07-promote.md` (C18), the three stale docs (C21), the known limit (C16).
  - Every task: the stack (C19) and the commit trailer (C20).

The table of where each finding landed is in `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/plan-amend-report.md`.

## Global Constraints

- **Vetting build order (batch overview):** P1-F4-S6, then P1-F4-S5, P1-F4-S7, P1-F5-S1 and P1-F5-S2. They share the vetting CI, `vet_drop` and the `vet-tools` image. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools to `vet-tools`.
- **Stacked work.** S1 is built and live, but PR #145 is open. This branch sits on S1's head, 2fc9208 (Ruling A). Don't merge `origin/main` into it. After #145 merges, re-run Task 1 Step 1 and rebase onto `origin/main`.
- **Task 1 comes first and can stop the story.** It is a gate and a measurement. If the go rule fails, no code is written. The controller rules on a raise or another option (spec Call 4).
- **Approve-only (Ruling C).** An ocp set moves only when an approver clicks `approve-promotion`. `run_auto` never moves ocp. No code path moves an ocp record in `auto` mode.
- **Job image:** `vet-tools` only. No pip. oc-mirror comes from `mirror.openshift.com` at image build time on the PXE VM, checked against the pinned sha256, as in `lab/images/acquire-tools/Containerfile`.
- **Unit tests run in the job images on the PXE VM.** Use `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/run-tests.sh` (Task 1, Step 2).
- **The repo never holds an archive.** Unit tests build tiny tar files and a fake `oc-mirror` script.
- **Nothing is deleted from quarantine until every digest has a `MATCH` and `set.json`, the records and the index are written.** For a set, the order is: store every record, write every index entry, then delete every copy (C1).
- **Reuse, don't copy.** Use S1's `group_records`, `Images` (and its `auth.json`), `Writer`, `promo_index`, `qrefs` and the `promote_move` helpers (D7). The only planned copy is `build_isc` (Plan's call 3).
- **Codes:**
  - outcomes: `PROMOTED`, `ALREADY_APPROVED`, `KEEP`, `MATCH`, `ORPHAN`;
  - set faults (that set stops, exit 1 at the end): `SET_INCOMPLETE`, `RECORD_INVALID`, `HASH_MISMATCH`, `VERSION_MISMATCH`, `MIRROR_FAILED`, `DIGEST_MISSING`, `ISC_MISMATCH`;
  - each set fault maps onto one of S1's `ITEM_FAULTS` (`RECORD_INVALID`, `HASH_MISMATCH`, `READBACK_MISMATCH`, `NOT_PROMOTABLE`, `FAULT`), so the job exits 1. The log line carries the set code in its detail (C5). The map is in Task 4;
  - run faults: S1's.
- **Values pinned by this plan:** `SET12 = 12` hex; work dir `/tmp/promote/<set12>`; `OC_MIRROR_TIMEOUT = 5400` s; the approve and auto promote jobs' `timeout: 2h`; `promotion_runner_memory_mb` stays 768 unless the controller rules a raise after Task 1.
- **Time windows (P3-4).** For any live work:
  - make no call to vet-git01 or vet-store01 at :47 to :58 (vetting; a run can last past :58) or at :17 to :30 (intake);
  - do nothing at all from 01:40 to 02:35 UTC (Nexus GC at 02:25, blob compact at 02:30);
  - check `lab/hyperv/lab-running-jobs.sh` shows no running job before any runner restart or measurement.
- **Live work is gated** (Tasks 1 and 6). Joe gives the go-ahead.
- **GitLab changes go by seed MR.** Ansible runs from `~/147-ocp-approved-lab` on the PXE VM (`lab/README.md` step 2).
- **Commits:** Conventional Commits ending `(#147)`. Then a blank line and a `Co-Authored-By:` line naming the model that wrote the commit: `Claude Sonnet 5.5 <noreply@anthropic.com>` for a subagent, `Claude Opus 5.5 <noreply@anthropic.com>` for the controller (C20). Write each message to a file and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military; say "users" or "customers".

## Plan's calls (tell Joe at the end)

1. **The measurement pushes into `quarantine-docker` at `measure/ocp-<date>`,** with the intake user, then an admin deletes it. Unpromoted bytes belong in quarantine, and the push is the same work as the real one.
2. **No test push goes to `approved-docker`** (Ruling F, C16). The old re-push test at `test/redeploy:1` is gone. The plan assumes ALLOW_ONCE refuses an identical re-push (P3-12) and makes every push step safe to repeat. The first real push is Task 6.
3. **`ocp_isc.py` is a copy, not an import, of `acquire_ocp.build_isc`** (C10). The vetting job doesn't ship DMZ code. `test_isc_matches_acquire` keeps the two the same, and the commit message says why.
4. **`set.json` gets its own schema,** `catalog/schema/ocp-set.schema.json`. G6 then reads a checked format.
5. **The ISC comes from the vet catalog `main`,** not the record's `catalog_commit` (P3-1). The job then compares it with the configs inside the archive.
6. **Set faults map onto S1's five item fault codes** (C5), so S1's exit-code rule is untouched.

## Review Focus

1. **A digest that's missing after d2m.** Nothing is deleted, and no `set.json` is written. Task 4, `test_missing_digest_stops_before_any_write`.
2. **Half a set.** One `failed` archive stops the whole set. Task 4, `test_one_failed_archive_stops_the_set`.
3. **A set listed once on `waiting.json`.** It stays WAITING and never moves. Task 4, `test_one_entry_set_stays_waiting`.
4. **ocp moving without an approver.** `run_auto` must not touch it, and an `auto` record must be refused. Task 4, `test_run_auto_does_not_move_ocp`, `test_auto_ocp_record_is_not_promotable`.
5. **A crash between the three write steps.** Records, index and deletes run in set order. Task 4, `test_crash_before_delete_leaves_a_rebuildable_set`.
6. **The ISC drifts from the DMZ's.** Task 3, `test_isc_matches_acquire`, over every `ocp` entry in `catalog/entries/`. Task 4, `test_isc_mismatch_with_archive_stops_the_set`.
7. **A retry after a crash in d2m.** Read first, push only if needed, `-r<n>` and `ORPHAN` otherwise. Task 4, `test_retry_after_partial_push`.
8. **Credentials in oc-mirror output or its environment.** The authfile is in the work dir with mode 0600, output is redacted, and `REGISTRY_*` is stripped. Task 4, `test_no_secret_in_output`, `test_child_env_has_no_registry_vars`.

---

## File Structure

- Modify: `lab/images/vet-tools/Containerfile` (oc-mirror, copied from the `acquire-tools` block)
- Create: `lab/seed/vetting/bin/ocp_isc.py`, `lab/seed/vetting/bin/ocp_promote.py`
- Modify: `lab/seed/vetting/bin/promote.py` (remove the ocp filter and `SKIP ocp` log in `run_auto`; route an ocp group in `run_chosen` to `ocp_promote.promote_set`; list every archive of a set in `waiting.json`; load the new validators in `Job.setup`; update the docstring)
- Modify: `lab/seed/vetting/bin/promote_move.py` (replace the `ocp-archive` skip in `move_record`; make the record helpers public)
- Create: `lab/seed/vetting/tests/test_ocp_isc.py`, `test_ocp_promote.py`; modify `test_promote.py`, `test_ci.py`
- Create: `catalog/schema/ocp-set.schema.json`, `catalog/tools/tests/test_ocp_set_schema.py`, and its fixture copy `lab/seed/vetting/tests/fixtures/ocp-set.schema.json`
- Modify: `catalog/schema/promotion-entry.schema.json` (a third `approved` form for the set, and the `allOf`), `lab/seed/vetting/tests/fixtures/promotion-entry.schema.json` (identical, same commit), `catalog/tools/tests/test_promotion_entry_schema.py`
- Modify: `lab/seed/vetting/.gitlab-ci.yml` and `lab/seed/vetting/bin/followup.py` (timeout 2h), `lab/inventory/group_vars/gitlab_servers.yml` (`promotion_runner_memory_mb`, only if the controller rules a raise), `lab/inventory/group_vars/all.yml` (the new vet-tools pin)
- Modify: `lab/playbooks/promotion_checks.yml` (tag `ocp`)
- Modify: `lab/seed/vetting/tests/test_tool_pins.py` (add oc-mirror)
- Modify: `catalog/CHANGING.md` (a new oc-mirror pin needs a new vet-tools image too), `lab/tools/screenshots/pages.json`, `docs/as-built/07-promote.md`, `cross-enclave-architecture.md`, `lab/seed/vetting/README.md`, `lab/README.md` (section 22)

---

### Task 1: The gate, the measurement, and the runner

**Files:** none committed. Create the runner, and `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/measure.md`.

All live steps follow the time windows in Global Constraints: nothing at :47 to :58 or :17 to :30 on vet-git01 or vet-store01, and nothing from 01:40 to 02:35 UTC. Run `lab/hyperv/lab-running-jobs.sh` first and wait if a job runs.

- [ ] **Step 1: The stack (C19).** `git fetch`. Confirm S1 is in this branch's ancestry: `git merge-base --is-ancestor 2fc9208 HEAD` exits 0. Don't merge `origin/main`. After PR #145 merges, run this step again and rebase.
- [ ] **Step 2: Write the runner (Ruling H).** Copy `C:/Users/user/Documents/claude-code/asc-146-p1-f1-s8-manifest-bot/.superpowers/sdd/2026-11-27-p1-f1-s8-manifest-bot/run-tests.sh` into `.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/run-tests.sh`. That folder is git-excluded, so the runner is never committed. Change it:
  - `WT` is `/c/Users/user/Documents/claude-code/asc-147-p1-f5-s2-ocp-approved`;
  - the remote folder prefix is `147-ocp-approved-test` (the `TD` variable and the comments);
  - remove the `release` target, the `REL` variable, the `lab/images/release-tools` part of the `tar` line, and the `release` words in the usage comment;
  - change the issue number in the header to #147.
  
  Run `bash <runner> all`. Expected: all existing suites pass. `acquire_ocp.py` imports `ledger`, which sits beside it in `lab/seed/dmz-acquire/bin/`. The runner copies all of `lab/seed`, so the copy is there (C11). Task 3's test still adds that folder to `sys.path`.
- [ ] **Step 3: Re-check the Interfaces and stop on any difference (D1 to D7, C2 to C9).** Offline, in this worktree:
  - `promote.py` `run_auto` filters ocp out and logs `SKIP ocp` before `waiting_items` (D1);
  - `promote_move.move_record` returns "SKIP ocp" for `ocp-archive` (D1);
  - `policy.py` has `OCP_NEEDS_APPROVAL = True` (D2);
  - `run_chosen` and `read_waiting` need every record of an item on `waiting.json`, each with `record_path`, `record_sha256` and `sha256` (D3);
  - `catalog/schema/promotion-entry.schema.json`: `approved` is a `oneOf` with `additionalProperties: false`, and a top-level `allOf` forces non-image kinds to approved-raw (D4);
  - `Images.verify` and `present` reject a manifest list or OCI index, and `Images.raw` exists (D5);
  - the S8 pre-flight contract is `approved: {repository, namespace, set_json}`, `set.json` at approved-raw `ocp/<set12>/set.json`, and one entry per archive hash (D6);
  - `_store_record`, `_add_to_index`, `_delete_quarantine`, `_delete_raw`, `_put` and `_put_bytes` are private to `promote_move.py` (D7);
  - `promote.py` `group_records` groups by `(drop, subject.item_path)`, and for ocp one group is one set (C2);
  - the record's `subject.set` is a list of `{path, sha256}` (C3), and `ITEM_FAULTS` holds the five codes (C5);
  - `Images.__init__` writes `auth.json` with `O_EXCL` (C7), `acquire_ocp.py` has `clean_env` (C8), and `drop_map.read_drop` gives `DropMap.records`, including `records/ocp/<pid>.json`, through `_read_map` (C9);
  - the drop map's `records/ocp/<pid>.json` has `archives` and `content` (`[{image, digest}]`);
  - `acquire_ocp.build_isc` is as the spec says;
  - `catalog/entries/ocp-operators.yaml` pins `oc_mirror_version: 4.22.22`, and `catalog/entries/oc-mirror-client.yaml` pins sha256 `2f09eaea43efd7eec55d91e265efe19a8a17bcde3fe89eb30e35a15a899135a7`.
- [ ] **Step 4: A vetted drop exists (P3-2).** The docs show `drop-20261126-177-ocp` as vetted and passed. `drop-20261128-204-ocp` is loaded, with no vetting result in the docs. Read-only, confirm one ocp drop whose archives passed vetting and are still in `quarantine-raw` (Nexus `search/assets?repository=quarantine-raw&sha256=<hex>`). If none, stop and report. The controller vets drop 204 first. This blocks Tasks 1 and 6.
- [ ] **Step 5: Measurement credentials (P3-5).** Read the Nexus role privileges of the user that will download from `quarantine-raw` and push to `quarantine-docker`, and of the promotion role for `approved-docker`. Use a read-only user for the downloads. Never put a password in a file in the repo. Pass it through the environment or a file in the scratchpad. Write the privileges into `measure.md`. Stop and report any that are missing.
- [ ] **Step 6: Build a trial image (P3-13).** Add oc-mirror to `lab/images/vet-tools/Containerfile`, copying the `acquire-tools` block as it is: the `OC_MIRROR_VERSION` and `OC_MIRROR_SHA256` args, the `sha256sum -c`, and the `/usr/local/share/oc-mirror/release` file. The values are 4.22.22 and `2f09eaea43efd7eec55d91e265efe19a8a17bcde3fe89eb30e35a15a899135a7`, equal to the catalog pin (C15). Build it on the PXE VM with `built_images.yml -e built_image=vet_tools`. Don't pin it yet.
- [ ] **Step 7: Read the flags.** In the trial image, run `oc-mirror --v2 --help`. Confirm `--from`, `--cache-dir`, `--authfile`, `-c`, and how a destination's CA is set. Write the exact command into `measure.md`.
- [ ] **Step 8: Measure** (Joe's go-ahead, outside the time windows). On vet-git01, in a one-off `podman run` of the trial image with `--memory 3g --memory-swap 3g` (the runner sets both equal, so there is no swap):
  - download the newest vetted `ocp-operators` archive set from quarantine-raw;
  - list the archive's tar members, and note where it holds the pinned and filtered image set configs (Task 4 compares against them, P3-1);
  - run d2m to `docker://10.77.0.131:5002/measure/ocp-<date>` with the intake user's credentials;
  - record the peak memory (`memory.peak`), the peak `/tmp` use, the wall time, and the pushed repository names (from oc-mirror's output and `skopeo` listing);
  - record free disk on vet-git01 (100 GB disk) and vet-store01 (200 GB data disk), before and after. Free space has not been measured yet (P3-11).
- [ ] **Step 9: The three-segment path proof (Ruling F, P3-10).** In a quiet window:
  - push a tiny throwaway image to `10.77.0.131:5002/measure/ocp-path-test/a/b:1`, which has three or more name segments, through the same Caddy route. The 02:25 GC cleans quarantine-docker, and an admin deletes `measure/` after;
  - read `https://10.77.0.131:5003/v2/ocp/000000000000/probe/tags/list` on `approved-docker`. Want Nexus `NAME_UNKNOWN`, not a Caddy 404;
  - read the promotion role's docker privileges (Step 5);
  - do not push anything to `approved-docker` (C16).
  
  If Caddy 404s the deep path, or the promotion role cannot push to `ocp/*`, stop and report.
- [ ] **Step 10: The retry rule (P3-12, C16).** `approved-docker` is ALLOW_ONCE, so an identical re-push of a tag is assumed refused, and nothing is tested there. Write into `measure.md` that Task 4 reads first, pushes only when a namespace has no content, and uses `ocp/<set12>-r<n>` and `ORPHAN` after a part-pushed run. `approved-raw` is ALLOW_ONCE with `strict: false`. Nexus `TIMEOUT` is 120 s per socket operation, and a full disk becomes a `NO_SPACE` error.
- [ ] **Step 11: The go rule (Ruling E).** The set move runs in the `approve-promotion` job, cap 768 MB, so the rule is: **peak plus 300 MB is at most 768 MB, and vet-git01 has at least 15 GiB free.**
  - If the memory rule fails, stop and report the numbers to the controller. The controller rules on a raise of `promotion_runner_memory_mb`, and on keeping the job from overlapping vetting. Don't write code.
  - If disk fails, stop and report (spec Call 4).
  - If both pass, `promotion_runner_memory_mb` stays 768.
- [ ] **Step 12: Name mapping.** From Step 8, write down how `content[].image` maps to the pushed name under `ocp/<set12>/`. Task 4's `approved_ref()` follows it.

### Task 2: The image and the schemas

**Files:** `lab/images/vet-tools/Containerfile`, `catalog/schema/ocp-set.schema.json`, `catalog/schema/promotion-entry.schema.json`, `catalog/tools/tests/test_ocp_set_schema.py`, `catalog/tools/tests/test_promotion_entry_schema.py`, `lab/seed/vetting/tests/fixtures/ocp-set.schema.json`, `lab/seed/vetting/tests/fixtures/promotion-entry.schema.json`.

The entry form is fixed by the S8 contract (D6). Keep every S1 field as it is.
```
approved: {repository: "approved-docker", namespace: "ocp/<set12>", set_json: "ocp/<set12>/set.json"}
```
`set_json` is the path in `approved-raw`. A set has one index entry per archive hash, and every entry of a set carries the same `approved`. S8 derives each item's `name` from `approved.set_json`, so that `name` is the set's, and it is equal for every entry of the set.

- [ ] **Step 1: Failing tests:**
  - `test_set_json_is_valid`;
  - `test_set12_is_12_hex`;
  - `test_namespace_matches_set12`;
  - `test_entry_ocp_form_is_valid` (in `test_promotion_entry_schema.py`): an `ocp-archive` entry with the set form passes;
  - `test_ocp_entry_refuses_raw_form`: an `ocp-archive` entry with the approved-raw `path` form fails, and an `image` entry with the set form fails;
  - `test_existing_forms_unchanged`: every S1 entry in the existing tests still passes;
  - `test_unknown_field_is_refused`.
- [ ] **Step 2: Run, see them fail.** Then write the schemas:
  - in `promotion-entry.schema.json`, add a third `oneOf` branch under `approved` for the set form, with `additionalProperties: false`;
  - change the top-level `allOf` so that `ocp-archive` may use the set form, and other non-image kinds still use approved-raw only;
  - write `ocp-set.schema.json` for `set.json` (spec, Interfaces).
- [ ] **Step 3: Copy the schemas to the fixtures.** Ruling K says the catalog schema and the test fixtures stay identical. Make `lab/seed/vetting/tests/fixtures/promotion-entry.schema.json` and `ocp-set.schema.json` byte-for-byte copies, in the **same commit** as the schema change.
- [ ] **Step 4: Run, see them pass** (`bash <runner> catalog`, then `bash <runner> vetting`). Add a check, or reuse S1's, that the fixture copies equal the catalog schemas.
- [ ] **Step 5: Commit** (the `vet-tools` Containerfile change from Task 1 Step 6, the schemas and the fixtures, in this one commit, C12): `feat(vetting): oc-mirror in vet-tools and the OpenShift set schema (#147)`.
- [ ] **Step 6: Start the catalog MR chain now (P3-9, D4).** The schema change reaches vet `main` through this chain, in this order. Each link waits for the one before:
  1. a **DMZ catalog MR** with the schema change (catalog changes go inward as a reviewed MR);
  2. a **vet catalog import MR** that brings it to vet `main`;
  3. the **seed MR** for `vetting` (Task 6, Step 4).
  
  Open link 1 as soon as Step 5 is committed and Joe has agreed, so it runs during Tasks 3 and 4. Record each MR number in `measure.md`. Don't push or open it without the controller's go.

### Task 3: The ISC (`ocp_isc.py`)

**Interfaces:** `def build_isc(entry: dict) -> dict` (a copy of `acquire_ocp.build_isc`, with `pinned()`); `def set12(archive_hashes: list[str]) -> str`.

- `set12` takes the sorted `subject.set[].sha256` values (C3). The bytes it hashes are pinned in this one function: `"\n".join(sorted(hashes))` encoded as UTF-8, with no trailing newline. Task 4 builds the list as `[s["sha256"] for s in subject.set]`.
- The entry comes from the **vet catalog `main`** (P3-1). S1's catalog clone is `main`, depth 1, and the record's `catalog_commit` may not exist there. Don't look it up by commit.

- [ ] **Step 1: Failing tests:**
  - `test_isc_matches_acquire`: for every `ecosystem: ocp` entry in `catalog/entries/`, the vetting and DMZ builders give equal dicts. It imports `lab/seed/dmz-acquire/bin/acquire_ocp.py` by path, in the test only. It first adds `lab/seed/dmz-acquire/bin` to `sys.path` so `import ledger` works (C11);
  - `test_set12_ignores_order`;
  - `test_set12_changes_with_any_hash`;
  - `test_set12_bytes_are_pinned`: two fixed hashes give a fixed 12-hex value, so a change to the join string fails the test.
- [ ] **Step 2: Run, see them fail.** Implement. Run, see them pass.
- [ ] **Step 3: Commit:** `feat(vetting): rebuild the OpenShift image set config for promotion (#147)`. The message body says why the builder is a copy: the vetting job does not ship DMZ code, and `test_isc_matches_acquire` guards the two (C10).

### Task 4: The set move (`ocp_promote.py`)

**Interfaces:**
```python
class SetFault(Exception): code: str; item_code: str    # item_code is one of S1's ITEM_FAULTS
def promote_set(ctx, records: list, mode: str) -> str      # an outcome code; raises SetFault
def approved_ref(image: str, digest: str, namespace: str) -> str   # from Task 1, Step 12
def mirror(isc_path: str, src_dir: str, cache_dir: str, dest: str, authfile: str, run=subprocess.run) -> None
def check_digests(content: list, namespace: str, raw) -> tuple[list, list]  # (matches, extra); raw is Images.raw
def compare_isc(built: dict, archive_isc: list) -> None   # raises SetFault("ISC_MISMATCH")
```

There is no `group_sets` (C2). `promote.py` `group_records` already groups by `(drop, subject.item_path)`. For ocp, `item_path` is `content/ocp/<pid>`, so one group is one set. Branch on `subject.kind`.

**Fault map (C5).** `SetFault.item_code` maps each set code to an S1 code:

| Set code | S1 code |
|---|---|
| `SET_INCOMPLETE` | `NOT_PROMOTABLE` |
| `RECORD_INVALID` | `RECORD_INVALID` |
| `HASH_MISMATCH` | `HASH_MISMATCH` |
| `VERSION_MISMATCH` | `FAULT` |
| `MIRROR_FAILED` | `FAULT` |
| `DIGEST_MISSING` | `READBACK_MISMATCH` |
| `ISC_MISMATCH` | `NOT_PROMOTABLE` |

The log line uses the S1 code and puts the set code in the detail. Test the exit code for each.

**Where ocp enters promotion (D1, D2, D3).**
- In `promote.py` `run_auto`, remove the filter that drops `ocp-archive` records and the `SKIP ocp` log. `run_auto` must still not move ocp: an ocp record's decision is `approval` (`OCP_NEEDS_APPROVAL = True`), so it goes to `waiting.json`.
- In `promote_move.move_record`, replace the `ocp-archive` skip with a call into `ocp_promote.promote_set`. The set mover needs every record of the set. If `move_record` takes one record, route at the group level in `run_chosen`, and make `move_record` for `ocp-archive` raise `NOT_PROMOTABLE` instead of silently skipping. If the code can't be shaped this way, stop and report.
- `promote_set` refuses an `auto` mode or an `auto` decision with `NOT_PROMOTABLE`. There is no auto path (Ruling C).
- `waiting.json` lists **every archive** of a set, each with `record_path`, `record_sha256` and `sha256`. `run_chosen` and `read_waiting` need them all. A set listed once stays WAITING (D3).

**Order and repeats (C1, C4, P3-12).**
- Per set: store all records, then write all index entries, then delete all quarantine copies. Never one record at a time, because a crash would leave a set that can't be rebuilt.
- An already-approved set (a valid `set.json`, every digest answers) skips only the push. It still runs the three steps, with the `KEEP` rules from `qrefs.needed_by`. Each step is safe to repeat.
- Each step reads first, then writes only what is missing. `approved-docker` and `approved-raw` are ALLOW_ONCE, so a retry never overwrites. An existing `set.json`, `isc.yaml` or cluster-resources file is compared by exact bytes and kept (D7).
- A part-pushed namespace uses `ocp/<set12>-r<n>` for the retry, and the old one is logged `ORPHAN` (Task 1, Step 10).

**Reuse and environment (C6 to C9, D7).**
- Reuse the `Images` object and its `auth.json` in `<tmp>/images/`. A second write fails because of `O_EXCL` (C7).
- The new validators are optional `Ctx` arguments, default `None`, loaded in `Job.setup`. S1's tests build `Ctx` directly and must still pass (C6).
- Read the acquisition record through `_read_map`: `dm.records[record["record_path"]]`. No second download (C9).
- The child environment for `oc-mirror` and skopeo strips `REGISTRY_*` and the proxy variables, as `acquire_ocp.clean_env` does. Pass only what the child needs (C8).
- Reuse the `promote_move` helpers. Make `_store_record`, `_add_to_index`, `_delete_quarantine`, `_delete_raw`, `_put` and `_put_bytes` public in one small first commit, `refactor(vetting): make the promote_move helpers public (#147)`, and update every caller and test. Don't copy them (D7).

**Readback (D5).** `Images.verify` and `present` reject a manifest list or OCI index with `READBACK_MISMATCH`, and `content[]` includes indexes. Use `Images.raw`, and compare the sha256 of the bytes to the digest in the record.

**The ISC (P3-1).** Build the ISC from the vet catalog `main` (Task 3). Then compare it with the pinned and filtered configs inside the archive (Task 1, Step 8). A rebuilt filtered catalog has a different digest than the pinned index (`extra[]`). A mismatch is `ISC_MISMATCH`.

- [ ] **Step 1: Commit the helper rename** (D7), with the full vetting suite passing.
- [ ] **Step 2: Failing tests** (fake `oc-mirror` and fake `Images.raw`):
  - `test_whole_set_moves`: d2m, `MATCH` per image, `set.json`, records, index, then delete each archive, in that order (all records, then all index entries, then all deletes);
  - `test_one_failed_archive_stops_the_set`: `SET_INCOMPLETE`, and nothing is written;
  - `test_archives_must_equal_acquisition_record`: a missing or extra archive gives `SET_INCOMPLETE`;
  - `test_wrong_archive_hash`: `HASH_MISMATCH`, raised before oc-mirror runs;
  - `test_version_mismatch`: a release file that names another version, or another tarball hash, stops the set;
  - `test_mirror_failure_is_mirror_failed`: a nonzero exit or a timeout;
  - `test_missing_digest_stops_before_any_write`;
  - `test_extra_images_are_listed`;
  - `test_index_manifest_checked_by_raw_bytes`: a manifest list in `content[]` passes through `Images.raw` and a changed byte gives `DIGEST_MISSING`;
  - `test_isc_mismatch_with_archive_stops_the_set`: `ISC_MISMATCH`, nothing written;
  - `test_isc_built_from_catalog_main_not_commit`: a record whose `catalog_commit` is absent from the clone still works;
  - `test_already_approved_set`: `set.json` exists and every digest answers. No push, but the records, index entries and deletes still run, and `seen` grows;
  - `test_already_approved_set_still_deletes_quarantine_copies`;
  - `test_crash_before_delete_leaves_a_rebuildable_set`: stop after the records and index, and a second run finishes the deletes;
  - `test_retry_after_partial_push`: the part-pushed namespace is `ORPHAN` and the retry uses `-r<n>`. An identical re-push is assumed refused;
  - `test_existing_set_json_is_kept_byte_for_byte`;
  - `test_keep_applies_to_archives`;
  - `test_no_secret_in_output`;
  - `test_child_env_has_no_registry_vars`: `REGISTRY_*` and proxy variables are absent for `oc-mirror` and skopeo;
  - `test_second_auth_file_not_written`: the push reuses the `Images` auth file;
  - `test_work_dir_is_removed`: even after a fault;
  - `test_fault_codes_exit_1`: each set fault maps to its S1 code, and the job exits 1.
  - In `test_promote.py`:
    - `test_run_auto_does_not_move_ocp`: `run_auto` logs no `SKIP ocp`, moves nothing, and leaves ocp on `waiting.json`;
    - `test_auto_ocp_record_is_not_promotable`: an `auto` ocp record is refused as `NOT_PROMOTABLE`;
    - `test_ocp_is_routed_to_promote_set`: the approve flow calls `promote_set` once per set;
    - `test_waiting_lists_every_archive`: each archive of a set has its own `waiting.json` entry with `record_path`, `record_sha256` and `sha256`;
    - `test_one_entry_set_stays_waiting`: a set with one archive on the list stays WAITING and moves nothing;
    - `test_s1_ctx_without_ocp_validators`: `Ctx` built the S1 way still works.
- [ ] **Step 3: Run, see them fail.**
- [ ] **Step 4: Implement.** Use S1's `Writer`, `promo_index` and `qrefs`. Download through `nexus.Nexus.download`, checking each hash.
- [ ] **Step 5: Run, see them pass** (`bash <runner> vetting`, then `all`).
- [ ] **Step 6: Commit:** `feat(vetting): promote OpenShift archive sets by disk-to-mirror (#147)`.

### Task 5: CI, cap and checks

**Files:** `lab/seed/vetting/.gitlab-ci.yml`, `lab/seed/vetting/bin/followup.py`, `lab/seed/vetting/tests/test_ci.py`, `lab/seed/vetting/tests/test_tool_pins.py`, `lab/inventory/group_vars/gitlab_servers.yml`, `lab/playbooks/promotion_checks.yml`, `catalog/CHANGING.md`.

Read `test_ci.py`, `test_tool_pins.py`, `promotion_checks.yml` (past line 120) and `catalog/CHANGING.md` before editing. The scan didn't read them.

- [ ] **Step 1: Both timeouts (C13).** Failing test `test_promote_jobs_timeout_2h`. `promote-auto` has `timeout: 1h` in `.gitlab-ci.yml`. The approve and refuse jobs come from `followup._manual`, which sets no timeout, and the approve job is the one that moves ocp. Change both files, and test both. Run, see the test pass.
- [ ] **Step 2: The cap (Ruling E, P3-3).** The move runs in the approve job, cap 768 MB, so `promotion_runner_memory_mb` stays 768. Change it only if the controller ruled a raise after Task 1. Then set it to the peak plus 300 MB, rounded up to 100, and state in the commit which job the number is for. The runner sets `memory` and `memory_swap` equal, so there is no swap.
- [ ] **Step 3: Tool pin test (C15).** Add oc-mirror to `test_tool_pins.py`: its version and sha256 in the `vet-tools` Containerfile must equal `catalog/entries/oc-mirror-client.yaml` and `ocp-operators.yaml` (4.22.22, `2f09eaea43efd7eec55d91e265efe19a8a17bcde3fe89eb30e35a15a899135a7`). Syft, grype and trivy are pinned to the catalog the same way.
- [ ] **Step 4: The no-internet check (C14).** In `promotion_checks.yml`, the tag `ocp` runs a container of `vet-tools` on vet-git01. It runs `curl -m 10` to `https://registry.redhat.io/v2/` and to `https://quay.io/v2/`.
  - Read the exit code. A failure to connect (curl exit 6, 7 or 28) is the pass and is reported as "cannot reach". Any HTTP answer is a fail, reported as "reachable".
  - The play is `connection: local`, so a curl failure could be a DNS failure on the control host. Run the curl inside the container on vet-git01, and first show in the same container that the lab registry answers. If the container can't start, the play fails, and it is not a pass.
- [ ] **Step 5: `CHANGING.md`.** Add one step: a new oc-mirror pin needs both `acquire-tools` and `vet-tools` rebuilt.
- [ ] **Step 6: The runner restart (P3-6).** `promotion_job.yml` restarts the runner and asserts the `vet_job_image` digest. The runner has `pull_policy never`. No playbook runs in this task. Task 6 runs it, only in a quiet window and after `lab-running-jobs.sh` shows no job.
- [ ] **Step 7: Commit:** `feat(lab): cap and checks for the OpenShift promotion (#147)`.

### Task 6: LIVE, GATED: deploy and prove

Joe gives the go-ahead for the deploy. The approve click needs Joe (Ruling D): Joe clicks, or Joe says OK and the controller clicks. Follow the time windows in Global Constraints: nothing at :47 to :58 or :17 to :30 on vet-git01 or vet-store01, and nothing from 01:40 to 02:35 UTC.

- [ ] **Step 1: Pre-checks.**
  - Task 1's go rule passed, and the vetted ocp drop is still there with its archives in `quarantine-raw` (P3-2). If not, stop. Vet drop 204 first.
  - `lab/hyperv/lab-running-jobs.sh` shows no running job.
  - The time is outside every window.
- [ ] **Step 2: Build and pin `vet-tools`.** `built_images.yml -e built_image=vet_tools`, then put the digest in `lab/inventory/group_vars/all.yml`. The rebuild changes `$VET_TOOLS_IMAGE`, so the vetting jobs pick up the new image too.
- [ ] **Step 3: Run `vetting_job.yml` and `promotion_job.yml`** (P3-6), so both runners use the new image. Only in a quiet window and after the jobs check in Step 1. The runner restarts and asserts the image digest, and the promotion runner keeps its cap.
- [ ] **Step 4: The MR chain (P3-9, D4).** In this order. Each waits for the one before:
  1. the DMZ catalog MR for the schema change (opened in Task 2, Step 6) is merged;
  2. the vet catalog import MR is merged, so vet `main` has the schema;
  3. the seed MR for `vetting` is run and merged.
  
  Check the vet `main` catalog schema equals this branch's before the seed MR. Claude may merge lab GitLab MRs (`-e gitlab_seed_merge=true`).
- [ ] **Step 5: The waiting list (D3).** Get the ocp set onto `waiting.json` with every archive listed. If the drop's vetting predates this change, run the vetting pipeline from the web with `VET_AGAIN=<that drop>` once. Don't plan a re-vet after a promotion (P3-8, issue #143: re-vetting a promoted drop fails with a 404). Read `waiting.json` and write down the items on it. The three other waiting items are the two almalinux bootc images and grype-db `latest.json`.
- [ ] **Step 6: The approver click (D2, Ruling D, P3-7).** Ocp is approve-only. Without `PROMOTION_SKIP`, `approve-promotion` also promotes the three other waiting items.
  - Get Joe's OK for the ocp click.
  - Run `approve-promotion` as the approver (`root`), with `PROMOTION_SKIP` set to the first 12 hex digits of each of the three items' hashes, separated by commas or spaces (`promote.py` rejects other forms). The three are the two almalinux bootc images and grype-db `latest.json`.
  - **One proof run only** (P3-8). Don't plan a second run or a re-vet.
  - This is the first real push to `approved-docker` (Ruling F). If it finds a path fault, stop and report.
- [ ] **Step 7: The live proof.** Run the spec's "The live proof", steps 3 to 5. Record each AC's evidence in `measure.md`. Show that the three skipped items still wait. Don't push test layers to `approved-docker`. It has `ALLOW_ONCE` and no GC, so the real set stays there until an admin removes it (C16).
- [ ] **Step 8: Screenshots (C17).** Add the two `P1-F5-S2` entries to `lab/tools/screenshots/pages.json` (the scan didn't read this file) and run `lab/tools/screenshots/run.sh`. A job log can show a runner header with host details. Crop it, or use the report line only. Check that no secret is visible, then copy the images to the vault with captions.
- [ ] **Step 9: The next day,** record free disk on vet-store01 after the 02:30 compact.
- [ ] **Step 10: Commit:** `test(lab): screenshots of the OpenShift promotion (#147)`.

### Task 7: Docs and finish

- [ ] In `docs/as-built/07-promote.md` (C18), add the OpenShift move, the measured numbers, and these points. Run `python docs/as-built/check_pages.py`.
  - Promotion of ocp is approve-only (D2).
  - A set lists every archive on `waiting.json` (D3).
  - Known limit (C16): `approved-docker` is `ALLOW_ONCE` and has no GC, so `-r<n>` tags and orphaned namespaces stay until an admin deletes them. No test layers were pushed there.
  - Re-vetting a promoted drop fails with a 404 (issue #143).
- [ ] Fix the three docs that still say ocp is skipped (C21): the `promote.py` docstring, `lab/seed/vetting/README.md`, and `lab/README.md` section 22.
- [ ] In `cross-enclave-architecture.md` stage 5, add how OpenShift content reaches the approved registry and what `set.json` holds.
- [ ] Add P1-F5-S2 to the vault implementation notes.
- [ ] Commit: `docs: OpenShift content in the approved registry (#147)`.
- [ ] Run `bash <runner> all`, then `python docs/superpowers/sync_to_vault.py`.
- [ ] Push. Write the body to a file, then run `gh pr create --title "feat(vetting): OpenShift content into the approved registry (P1-F5-S2)" --body-file <file>`.
  - The body says `Closes #147` and gives the measured numbers and the Calls with Joe's answers.
  - It ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] Only Joe merges the PR. The PR is stacked on #145, so say so in the body.

---

## Self-review

- **Spec coverage:**
  - AC1: Tasks 4, 5 and 6.
  - AC2: Task 4 (`MATCH`, the count, raw-byte digests) and Task 6.
  - AC3: Tasks 4 and 6.
  - AC4 and AC5: Task 4.
  - AC6: Task 2.
  - AC7: Tasks 6 and 7.
- **Measured before built.** Memory, disk, time, the name mapping and the archive's ISC all come from Task 1. No number in the code is a guess. The retry rule is a design choice, because nothing is tested on `approved-docker`.
- **Known gaps:**
  - Cluster resources name the vetting registry; targets make their own (G6, G7).
  - Orphaned `-r<n>` namespaces need an admin, because `approved-docker` allows each tag once and has no GC.
  - S8's Target A fails `NO_APPROVED_CONTENT` until this story ships, and S8 must not treat the equal `name` of a set's entries as duplicates.
