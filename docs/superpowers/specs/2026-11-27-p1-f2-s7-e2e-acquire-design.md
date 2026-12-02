# P1-F2-S7: end to end, a catalog change through to a verified drop (design)

- **Story:** P1-F2-S7, "End-to-end: a catalog change through to a verified drop". Vault: [P1-F2 DMZ acquire pipeline](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F2%20DMZ%20acquire%20pipeline.md), section P1-F2-S7.
- **Issue:** [#123](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/123)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F2-S1 to S6 and S8 (merged); P1-F1-S5 catalog inward (merged); P1-F3 intake (merged); P1-F2-S9 repo snapshots (branch `82-p1-f2-s9-repo-snapshots`, treated as merged). The story text says it runs best after S8 and S9.

## Goal and why

The story: "As the supply chain team, I want one end-to-end run that takes a catalog change all the way to a drop verified at the intake, so that we know the pieces built story by story work together, not just one at a time."

Each story so far has its own check playbook. Each one proves its own piece, often with test drops or no upload. Nothing yet proves that a real catalog change flows through every piece and joins up. That is: the merge, the triggered acquire run, change-only sending, sealing, the crossing, the intake, and the catalog import. This story adds one command that does that, and checks every join.

The first real change is Joe's (2026-11-24): move the `ocp-operators` index pin to the current `v4.22` digest, read fresh, and re-read `file-integrity-operator`'s `stable` head with it.

## In and out

**In:**
- One playbook, `lab/playbooks/e2e_acquire.yml`. It checks a known state, makes the change by DMZ MR, merges it, follows the run to the intake, and checks every join.
- A failure caught end to end: one drop is made incomplete before the intake, is rejected, and a re-send gets a new drop ID.
- The story check playbooks run in sequence, with one summary.
- Three small helpers with unit tests: `e2e_state.py`, `e2e_join.py`, `ocp_channel_head.py`.
- The first real run: the `ocp-operators` pin move, done by `catalog/CHANGING.md`'s ocp pin steps.

**Out (anti-goals):**
- **No vetting.** The run stops at the intake and the import MR. The import MR is left open for a person. P1-F4-S6 then starts vetting when it merges.
- **No new acquire or intake code.** If a join fails, that is a bug in an earlier story, fixed in its own issue.
- **No secrets in the playbook's output or files.** Tokens stay in `~/bootc/lab/.lab-secrets/`, read by `run-tools.sh`.
- **Not the heavy checks by default.** S5's `acquire_drop_checks.yml` and S8's `acquire_changed_checks.yml` each put 12 to 17 GiB into quarantine (Call 1).
- **No scheduler.** "Re-run on demand" means a person runs the one command again.

## Design

### The flow

```mermaid
flowchart TB
  start(["lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e e2e_go=true"]) --> pre
  pre["0. Preflight (read-only)<br/>clock window, nothing running,<br/>no open DMZ catalog MR, drift check,<br/>disk on vet-store01"] --> A1
  subgraph A["Phase A: the change goes through"]
    A1["commit e2e_change_files on a branch<br/>open the DMZ catalog MR"] --> A2["MR pipeline passes, then merge"]
    A2 --> A3["follow the triggered acquire run<br/>(source = pipeline)"]
    A3 --> A4["read sent/&lt;drop&gt;.json for each kind"]
    A4 --> A5["play intake-drop, poll until loaded"]
    A5 --> A6["import MR open, DMZ-Commit = merge commit"]
    A6 --> A7["e2e_join.py: every join holds"]
  end
  A7 --> B1
  subgraph B["Phase B: a failure is caught"]
    B1["RESEND=e2e_fail_entry, one small raw drop"] --> B2["as Nexus admin, delete one content file<br/>from that sealed drop in intake-raw"]
    B2 --> B3["play intake: rejected MISSING_FILE"]
    B3 --> B4["RESEND again: a new drop ID, loaded"]
  end
  B4 --> C1
  subgraph C["Phase C: every story's check, in order"]
    C1["S1, S2, S3, S4, S6 checks<br/>nexus, intake reach, intake drop, catalog import setup"] --> C2["summary.json and one table"]
  end
  C2 --> fin(["restore the intake schedule (always)<br/>leave the import MR open for a person"])
```

### Where the joins are checked

```mermaid
flowchart LR
  entries["DMZ catalog main<br/>catalog/entries at the merge commit"] -->|pin_keys| join
  sent["acquire sent branch<br/>sent/&lt;drop&gt;.json (this run and older)"] --> join
  recs["quarantine-raw<br/>drops/&lt;drop&gt;/records/*.json"] --> join
  sums["quarantine-raw<br/>drops/&lt;drop&gt;/SHA256SUMS"] --> join
  led["bundles drops branch<br/>drops/&lt;drop&gt;.json (status, sums_sha256)"] --> join
  imp["bundles drops branch<br/>imports/&lt;catalog drop&gt;.json"] --> join
  join["e2e_join.py"] --> out["join.json<br/>ok, or one line per break"]
```

### Preflight: the known state (AC1)

Every check is read-only. If any one fails, the run stops before it changes anything. Without `-e e2e_go=true`, the run is preflight only.

1. **The clock.** `e2e_state.py window` says whether the next phase, with its time budget, fits before 01:40 UTC or starts after 02:20. It runs again before each phase. A phase that won't fit stops the run, with the time it could start.
2. **Nothing running:** no running or pending pipeline in `acquire` (dmz-git01) or `intake` (vet-git01).
3. **No open MR** in the DMZ `catalog`, and none in the vet `catalog` with a `dmz/` source branch. An open import would make S3 hold drops, and a second change would muddle the join.
4. **No drift.** `e2e_state.py drift` compares the lab copy's `catalog/` (at `/work`) with DMZ `main`'s `catalog/`. It uses git blob ids from the tree API, so nothing large is downloaded. Every file must match, except `e2e_change_files`, and each of those must differ. Otherwise the run would test a catalog nobody reviewed.
5. **The change files are under `catalog/`,** and they don't change any entry's `id`. Renaming an entry breaks the ledger's history, so it is not "a small change".
6. **Disk on vet-store01.** Free space on the Nexus blob store is at least the change's measured drop size plus 5 GiB, read from `catalog/sizing/measured.json`.

### Phase A: the change goes through (AC1, AC2)

- **The MR.** Commit the change files to the branch `e2e/<stamp>` through the commits API, as S8's check 3 does. Open the MR titled `catalog: <e2e_change_title> (P1-F2-S7 e2e)`. Wait for its pipeline. Merge it with `should_remove_source_branch`. Claude may merge GitLab MRs. The merge commit is read from the MR (`merge_commit_sha`, or `squash_commit_sha` when set).
- **The run.** `trigger-acquire` starts acquire with source `pipeline`. The playbook finds the first such pipeline created after `merged_at`, and follows it to the end with `tasks/acquire_pipeline_read.yml`. Each kind prints `OK sealed <drop>` or `NOTHING NEW <eco>`.
- **The ledger.** `tasks/acquire_ledger_read.yml` reads `sent/<drop>.json` for each sealed drop. The playbook also lists the whole `sent/` folder, so older sends are known.
- **The intake.** The `intake-drop` schedule is set inactive at the start, so the hourly :17 run can't race. The playbook plays it, then polls the drops ledger with `tasks/acquire_intake_poll.yml` until each drop has a record. The schedule is restored as it was in an `always` block.
- **The import.** In the same intake pipeline, `catalog-import` writes `imports/<catalog drop>.json` with `mr-opened`. The playbook checks that the import MR's commit has `DMZ-Commit: <merge commit>`. It leaves the MR open.
- **Where things are read.** The DMZ's API, vet-git01's API, and quarantine-raw as the Nexus admin through `caddy-nexus`. Files go to `/work/.e2e/<stamp>/` in the lab copy, never into the repo.

### The joins (AC2)

`e2e_join.py` reads only the folder the playbook fills. It prints one line per break and writes `join.json`. It exits 0 only when every rule holds.

1. **Every entry is covered.** For each entry, `ledger.pin_keys(entry)` gives its pins. Each pin is either sent by this run, or found in an older `sent/` record. A whole-repo RPM entry (S9) has no static pins. It is covered when this run's or an older record lists at least one pin for its `id`. Feeds are covered when this run's feed record lists them.
2. **One record per sent pin.** Every pin in this run's `sent/` records has exactly one matching content record in its loaded drop. The match per kind:
   - `oci`: `ecosystem == "oci"`, the same digest, and `source_url` names the same repo.
   - `rpm`: the same `nevra`, and the same sha256 when the pin has one. A whole-repo pin matches by `product_id` and `nevra`.
   - `raw`: `source_url` equals the pin's URL, and `digest` equals its sha256.
   - `ocp`: one record with `product_id` equal to the entry's id, and a non-empty `archives`.
   - `catalog`: one record with `ecosystem == "catalog"`.
   - feeds: one record per file the feed record lists.
3. **No stray records.** Every content record belongs to a pin or feed this run sent. Evidence records (`ecosystem == "evidence"`) must name an `evidence_for` that is a sent record.
4. **The commit.** Every record's `catalog_commit` equals the merge commit. So does each `sent/` record's `catalog_commit`.
5. **The intake verified it.** Each drop's intake record is `loaded`. Its `sums_sha256` equals the sha256 of the drop's `SHA256SUMS` in quarantine-raw. Each record file's sha256 equals its line in `SHA256SUMS`. `loaded` means the intake checked every content file against that list, and that `SHA256SUMS` was the last upload.

Rule 1 reads the story's "every entry has exactly one record" through change-only sending (S8). An entry whose pin didn't change has no new record by design. Its proof is the older ledger record.

### Phase B: a failure is caught end to end (AC4)

1. Play the "acquire drop checks" schedule with `RESEND=<e2e_fail_entry>`, `ACQUIRE_ONLY_RAW=<e2e_fail_entry>` and `ACQUIRE_OCP=false`. The default entry is `ansible-community-general`, 2.7 MB. Expected: `OK sealed drop-<date>-<iid1>-raw`. The feeds always travel, so a feed drop seals too, and is loaded as normal.
2. The intake schedule is still inactive. As the Nexus admin, delete one content file of that drop from `intake-raw`. The sealed drop is now incomplete, as if a file was lost in transit.
3. Play the intake. Expected: `drops/drop-<date>-<iid1>-raw.json` is `rejected` with `MISSING_FILE`, and nothing of it is in quarantine-raw.
4. Play the drop-checks schedule again with the same `RESEND`. Expected: a higher pipeline number, so a new drop ID `drop-<date>-<iid2>-raw`. The intake loads it.

Why `RESEND` is needed: the DMZ ledger records the pin as sent when the drop seals. The DMZ never hears that the intake rejected it, because nothing flows back. So a plain re-run would print `SKIP`. The run records this as the written recovery step: after any intake reject, re-send its entries with `RESEND`.

The drop-checks schedule's variables are cleared at the end, as `acquire_drop_checks.yml` does.

### Phase C: every story's check, in order (AC3)

The playbook runs each check playbook with `ansible-playbook` inside the same tools container, one after another. Each one's output goes to `/work/.e2e/<stamp>/checks/<name>.log`. A failure is recorded, and the next check still runs. The default list, in order:

| Story | Playbook | Time | Upload |
|---|---|---|---|
| P1-F2-S1 | `acquire_runner_checks.yml` | minutes | none |
| P1-F2-S2 | `acquire_oci_checks.yml` | about 1 h | none (`DROP_PUSH=false`) |
| P1-F2-S3 | `acquire_rpm_checks.yml` | about 1 h | none |
| P1-F2-S4 | `acquire_raw_checks.yml` | about 1 h | none |
| P1-F2-S6 | `acquire_ocp_checks.yml` | about 6 min | none |
| P1-F3 | `nexus_checks.yml`, `intake_reach_checks.yml` | minutes | none |
| P1-F3 | `intake_drop_checks.yml` (its "already handled" path) | minutes | none |
| P1-F1-S5 | `catalog_import_checks.yml -e s5_pass=setup` | minutes | none |

S5's `acquire_drop_checks.yml` and S8's `acquire_changed_checks.yml` run only with `-e e2e_heavy=true` (Call 1). Phase A already proves what their upload checks prove, for one real change: sealed drops, `SHA256SUMS` last, one record per file, and change-only sending.

`intake_drop_checks.yml` must start at least an hour after Phase A's upload ended (handoff rule). The three hour-long checks come first, so that holds. The playbook checks it anyway.

### The summary (AC3, AC5)

`/work/.e2e/<stamp>/summary.json` holds: the stamp, the change files and title, the merge commit, the MR links, each drop and its intake status, the join result, Phase B's two drop IDs, and each check's result and minutes. The playbook prints the same as one table at the end. The implementation notes get the table and the stamp. Re-running after a later pin move is the same command with new change files.

### The first real change

The live task makes it by `catalog/CHANGING.md`'s ocp pin steps 1 to 5:

1. Read the `v4.22` digest fresh, in `acquire-tools`, with the pull secret mounted read-only.
2. Re-read the `stable` head. `ocp_channel_head.py` reads the catalog's file-based config for `file-integrity-operator`. It returns the bundle no other channel entry replaces or skips, and its version. If the head is newer than 1.5.0, the entry's `version` moves too. Pin step 4's check then confirms it.
3. Change the digest in `catalog/entries/ocp-operators.yaml`, `catalog/sizing/candidates.yaml`, and `__isc_catalog` in `lab/playbooks/acquire_ocp_checks.yml`.
4. Re-measure with `catalog/sizing/run.sh`, and commit `measured.json` and SIZING.md.
5. Copy the lab again, and run `e2e_acquire.yml` with those four `catalog/` files as `e2e_change_files`. The playbook file is lab code, not catalog, so it isn't one.

Run it soon after step 1. Red Hat rebuilt this index twice on 2026-11-24 alone.

## Interfaces

**Offers:**
- `lab/playbooks/e2e_acquire.yml`. Variables: `e2e_change_files` (list of paths under `catalog/`, required), `e2e_change_title` (string, required), `e2e_go` (default `false`: preflight only), `e2e_phases` (default `[A, B, C]`), `e2e_fail_entry` (default `ansible-community-general`), `e2e_heavy` (default `false`), `e2e_checks` (the Phase C list, overridable).
- `/work/.e2e/<stamp>/summary.json` and `join.json`, as above. `<stamp>` is `YYYYMMDDTHHMMSSZ`.
- `lab/playbooks/files/e2e_join.py check <dir>`: exit 0 when all joins hold, 1 when any breaks, 2 on bad input.
- `lab/playbooks/files/e2e_state.py window --now <iso> --minutes <n>` and `drift --local <dir> --remote <tree.json> --change <path>...`.
- `lab/playbooks/files/ocp_channel_head.py --package <name> --channel <name> <fbc path>`: prints `<bundle name> <version>`.
- An open import MR on vet `catalog` for the change. **G2's P1-F4-S6** uses it, or its own change.
- A written recovery step: after an intake reject, `RESEND` its entries.

**Assumes:**
- **P1-F2-S8 (merged):** `ledger.pin_keys(entry)` and the `sent/<drop>.json` fields `drop`, `eco`, `pipeline_iid`, `catalog_commit`, `pins[{id, key, sha256?}]` and `feeds`.
- **P1-F2-S9 (branch `82-…`):** whole-repo entries key pins as `rpm-repo:<id>:<nevra>`, and `pin_keys` returns none for them. Task 1 re-checks this.
- **P1-F1-S5 (merged):** `imports/<drop>.json` with `status`, `branch`, `mr`, `dmz_commit`, and the `DMZ-Commit:` trailer.
- **P1-F3 (merged):** the intake record fields `status`, `reasons`, `sums_sha256`, `handled_at`; the code `MISSING_FILE`; and quarantine-raw's `drops/<drop>/…` layout.
- **G1's P1-F0-S4:** after enclave separation, the PXE VM's tools container can still reach both GitLabs' APIs and `caddy-nexus` as admin. If G1 removes a route, this playbook needs a new one, or a split into a DMZ half and a vetting half.
- **G5's P1-F1-S8:** once the import merges, target A's manifest pin for `ocp-operators` no longer matches the catalog. That bot proposes the manifest change. Until it exists, `CHANGING.md` steps 9 and 10 do it by hand.

## Acceptance criteria

1. **Unit:** `e2e_state.py window` refuses a phase that overlaps 01:40 to 02:20 UTC, including one that crosses midnight. It allows one that ends at 01:40 or starts at 02:20.
2. **Unit:** `e2e_state.py drift` reports files only local, only remote, and different. It passes when only the change files differ, and each of them differs.
3. **Unit:** `e2e_join.py` passes a good fixture with one kind of each: oci, rpm, raw, ocp, catalog, feed and a whole-repo pin. It reports each break: an uncovered pin, a missing record, a second record, a stray record, a wrong `catalog_commit`, a bad `sums_sha256`, and a record not in `SHA256SUMS`.
4. **Unit:** `ocp_channel_head.py` returns the head of a channel with `replaces` and `skips`. It fails on two heads, no head, or a missing channel.
5. **Live (story AC1):** one command, from a checked known state, opens and merges the DMZ MR, follows the triggered run, and gets each drop `loaded`.
6. **Live (story AC2):** `join.json` is `ok` for the `ocp-operators` pin move.
7. **Live (story AC3):** every Phase C check passes, and the summary table lists them.
8. **Live (story AC4):** the incomplete drop is `rejected MISSING_FILE`, and the re-send is loaded under a higher drop ID.
9. **Live (story AC5):** the summary is in the implementation notes. A second preflight run after the merge passes, which shows the command can run again.
10. **Screenshots (AC6)** and **design and plan in the vault (AC7)**.

## Live proof

Gated: Joe OKs the design, the pin move, and the run. Start by 17:00 UTC, so the whole run, about 6 hours, ends before 01:40.

1. Make the pin move (above), commit it on the story branch, and copy the lab.
2. Preflight: `lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e @<vars file>`. Expected: every check passes, and nothing changes.
3. The run: the same with `-e e2e_go=true`. Expected: the summary table, all rows passed.
4. Read the vet import MR. Leave it open for Joe, and tell Joe it's waiting.
5. A second preflight with a dummy change file, to prove a re-run starts clean.

**Screenshots** (`lab/tools/screenshots/`, vault `screenshots/P1-F2-S7/`, no secrets):
1. The DMZ catalog MR, merged, with its downstream acquire pipeline.
2. The intake record of the rejected drop, `rejected` with `MISSING_FILE`, beside the re-sent drop's `loaded`.
3. The summary table, as text output, if it reads well.

## Cost in the lab

- **Disk:** about 5.3 GiB into quarantine-raw: the ocp drop (about 4.9 GiB), the feed drop (about 0.32 GiB), and the catalog drop. Phase B adds 2.7 MB twice, plus two feed drops (about 0.64 GiB). The intake keeps the rejected drop for `INTAKE_REJECTED_DAYS` (7 days from the reject) and then removes it, so it is not cleared at once. Phase C uploads nothing. On acquire01, the ocp mirror's working space, as in S6. With `e2e_heavy=true`, add 24 to 34 GiB.
- **Memory:** nothing new. acquire01 (2 GB) runs the same jobs as on any night. The tools container runs on the PXE VM.
- **Time:** about 6 hours with the default Phase C. Phase A is about 1.5 hours, mostly the ocp mirror and the intake load. Phase B is about 30 minutes. Phase C is about 3.5 hours. Phase A alone suits a re-run after a pin move.

## Risks

- **The index digest goes away.** Red Hat may stop serving old index digests. Read it on the day, and run soon after.
- **The head moves to a version with new images.** The ocp drop then grows. Pin step 3's re-measure shows the new size before anything is sent. Preflight check 6 then stops a run that won't fit.
- **The run is long and crosses busy hours.** The window check runs before each phase. The intake schedule is off during the run, so its :17 runs are skipped. The playbook restores it, even on failure. If the run is killed, run `intake_job.yml` to restore it.
- **Deleting a file by hand looks like tampering.** It is done only in Phase B, only to the drop Phase B made, and the playbook names the file in the summary.
- **A join break may be an earlier story's bug.** The run reports it and stops. It isn't fixed here.
- **The open import MR holds drops.** Under S3, newer drops with an affected item wait until it merges, or for 7 days. The run tells Joe it is waiting.
- **Target A's pin goes stale** after the import merges (Interfaces, G5).

## Calls for Joe

1. **Should Phase C run the heavy S5 and S8 checks?**
   - (a) No, by default. They run with `-e e2e_heavy=true`. *Recommended:* each adds 12 to 17 GiB to quarantine. Phase A proves their upload checks on one real change.
   - (b) Yes, every run.
   - If (b): the run takes about 3 more hours and 24 to 34 GiB. The preflight disk check grows to match, and the run must start by about 14:00 UTC.
2. **How does Phase B make the drop incomplete?**
   - (a) Delete one content file from the sealed drop in `intake-raw`, as the Nexus admin. *Recommended:* it uses the real intake on a real drop, and costs under 1 GiB. It is exactly a file lost in transit.
   - (b) Use the historic test drops in `intake_drop_checks.yml` instead. No admin delete, but no new drop, and no new drop ID.
   - If (b): AC4's "the next run uses a new drop ID" is shown only by Phase A's own drop names.
3. **Should the head of `stable` move the pinned version?**
   - (a) Yes, when the head is newer than 1.5.0. *Recommended:* the story says "re-read the head", and a stale version is the drift it guards against.
   - (b) No. Only the index digest moves; the head is recorded in the summary.
   - If (b): `ocp_channel_head.py` still runs, but the entry's `version` stays. The drop size then doesn't change.
4. **Who merges the vet import MR afterwards?** Recommended: Joe, after reading it, because it is the first real ocp change since S8. If Claude merges it with Joe's OK, P1-F4-S6's trigger then vets the ocp drop (about 4.9 GiB) at once.

## Claude's calls

- **One playbook with phase task files,** not a shell script. `run-tools.sh` and the lab secrets are already set up for Ansible.
- **Preflight is the default.** `e2e_go=true` is needed to change anything, so a typo can't start a 6-hour run.
- **The joins are Python, with unit tests.** They are the story's core proof. Jinja filters would be hard to test.
- **The join imports `ledger.pin_keys`** from `lab/seed/dmz-acquire/bin`, so it can't drift from the acquire side's own keys.
- **Drift is checked with git blob ids,** so preflight downloads nothing large.
- **The intake schedule is off for the whole run.** It makes Phases A and B deterministic.
- **Phase C keeps going after a failure.** One summary of every check is more useful than a stop at the first.
- **Files go to `/work/.e2e/`,** which is in the lab copy and never in git. They can hold Nexus URLs but no tokens.
- **The import MR is left open.** Merging it starts vetting, which is P1-F4-S6's job and a person's decision (P.18).
