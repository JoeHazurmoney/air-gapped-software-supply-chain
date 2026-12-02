# P1-F4-S6: vetting starts when the catalog merges (design)

- **Story:** P1-F4-S6, "Vetting starts when the catalog merges". Vault: [P1-F4 Vet](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F4%20Vet.md), section P1-F4-S6. From decision P.18 in [the phased plan](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/phased-plan.md).
- **Issue:** https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/122
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F1-S5 catalog inward (merged; `catalog-import`, `imports/<drop>.json`, `.dmz-import`); P1-F4-S3 catalog match and wait (branch `86-p1-f4-s3-catalog-match`); P1-F4-S4 vetting record (branch `87-p1-f4-s4-vetting-record`). Both are treated as merged.

## Goal and why

Joe's words (P.18): after a catalog merge, the flow runs on its own until a person decides.

The story: "As the vetting team, I want vetting to start on its own when a catalog import merges, so that content waiting on that change is judged at once and nobody has to start the next step."

Why now: the 19.6.1 bump (2026-11-26) showed the gap. Its content was vetted before the import merged. Then a person had to start the next pipeline by hand. S3 fixed the first half: a drop now waits while its catalog change is in review. But after the merge, the drop still sits until the next :47 run, up to an hour later. With weekly runs in production (P.16), a person would also have to remember to come back. This story closes that gap with one trigger job.

## In and out

**In:**
- A `trigger-vetting` job in the vet catalog's CI (`lab/seed/catalog/.gitlab-ci.yml`). It fires on a push to `main` only, after `validate-catalog` passes.
- The vetting project (`lab/seed/vetting/.gitlab-ci.yml`) accepts pipelines whose source is `pipeline`, on protected `main` only.
- The catalog pipeline waits for the vetting pipeline and shows its result (`strategy: depend`).
- Unit tests for both CI files, in the vetting project's `tests/test_ci.py`.
- A live proof with a real catalog change that crosses from the DMZ.

**Out (anti-goals):**
- **No change to `vet_drops.py`.** S3 already releases held drops once `.dmz-import` on `main` names the import's DMZ commit. The trigger only makes that run start sooner.
- **The hourly schedule stays.** It is the safety net (AC3). This story doesn't change its cron or its variables.
- **No variables are passed to vetting.** A trigger never sets `VET_AGAIN`, `VET_DRY_RUN` or `VET_FROM`. A run started by a merge behaves exactly like an hourly run.
- **Nothing after vetting is started here.** Promotion (P1-F4-S7, G3) and the manifest bot (P1-F1-S8, G5) may chain from vetting later. This story leaves a clean place for that, but builds none of it.
- **No new token or secret.** The trigger runs as the person who merged.

## Design

### What runs, and when

```mermaid
flowchart LR
  subgraph DMZ["DMZ (dmz-git01, acquire01)"]
    dc["catalog MR merged"] --> acq["acquire run<br/>(trigger-acquire)"]
    acq --> drops["content drop + -catalog drop<br/>sealed in intake-raw"]
  end
  drops -->|caddy-intake| intake
  subgraph VET["Vetting enclave (vet-git01, vet-store01)"]
    intake["intake pipeline :17<br/>intake-drop, then catalog-import"] --> mr["import MR dmz/&lt;commit12&gt;<br/>imports/&lt;drop&gt;.json = mr-opened"]
    intake --> q["quarantine-raw<br/>drop loaded"]
    q --> hourly["vet-drops :47 (schedule)<br/>WAIT drop ... in review"]
    mr -->|"a person merges"| main["catalog main push pipeline"]
    main --> vc["validate-catalog"]
    vc --> tv["trigger-vetting (new)<br/>strategy: depend"]
    tv -->|"source = pipeline"| vp["vetting pipeline on main<br/>vet-drops, resource_group vetting"]
    vp --> verdict["vetting/&lt;drop&gt;.json + records<br/>catalog_commit = merge commit"]
    vp -.->|"status"| tv
  end
```

### The two CI changes

**Vet catalog, new job** (after `validate-catalog`, copied from the DMZ's `trigger-acquire`):

```yaml
trigger-vetting:
  needs: [validate-catalog]
  rules:
    - if: '$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE == "push"'
  trigger:
    project: supply-chain/vetting
    branch: main
    strategy: depend
    forward:
      yaml_variables: false
      pipeline_variables: false
```

- **Why the rule holds AC1:** an import MR's pipeline runs on its `dmz/*` branch, so `$CI_COMMIT_BRANCH` isn't the default branch. The vet catalog has no workflow rules, so it makes no merge request pipelines. A scheduled or manual run on `main` has another source, so it doesn't fire either.
- **Why `needs: [validate-catalog]`:** a catalog that fails its own checks must not start vetting. Vetting would judge drops against a broken catalog.
- **Why `strategy: depend`:** the catalog pipeline then takes the vetting pipeline's status. A fault in vetting turns the merge's pipeline red, where the change was made (AC4).
- **Why no variables are forwarded:** the catalog CI has none today. But a forwarded variable with a `VET_*` name would change what vetting does. Also, this GitLab refuses API pipelines that carry variables (HTTP 400, seen in S3's live work). If a forwarded variable counts the same way, the trigger would fail. Forwarding nothing avoids both.
- **This file sits outside `catalog/`,** so an import can't change it. That is already true for `validate-catalog`.

**Vetting, the rules:** the workflow's second rule and `vet-drops`'s rule each gain `$CI_PIPELINE_SOURCE == "pipeline"`:

```yaml
    - if: >-
        $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_COMMIT_REF_PROTECTED == "true"
        && ($CI_PIPELINE_SOURCE == "schedule" || $CI_PIPELINE_SOURCE == "web"
            || $CI_PIPELINE_SOURCE == "pipeline")
```

- The protected-main check stays. The locked `vet-git01-vetting` runner still takes protected refs only, tagged `vet-job`.
- `unit-tests` stays merge-request only. In a triggered pipeline, `vet-drops` runs the tests itself first, as on a schedule.
- The header comment changes to say who may start a run: the schedule, a person, or a catalog merge.

### Why the held drops are vetted in that run (AC2)

S3 decides "in review" from two things the job reads at start. One is the newest loaded `-catalog` drop's `imports/<drop>.json` (`status: mr-opened`, `dmz_commit`). The other is `.dmz-import` on catalog `main`. The import MR writes `.dmz-import` in the same commit as the new `catalog/`. So once it merges, the two match, and nothing is pending.

The triggered pipeline starts after `validate-catalog` passes on the merge commit. `vet_drops.py` clones `main` at start and records `catalog_commit = cat.head()`. So every held drop is vetted against the merge commit, unless another merge landed in between. Then it is vetted against the newer one, which is still right.

### No overlap (AC3)

`vet-drops` already has `resource_group: vetting`. A triggered run that starts while the hourly run is busy waits for it, and the other way round. The waiting job then finds nothing new and exits 0 with `SUMMARY 0 drops vetted`. No change is needed. A unit test already holds the resource group in place.

### Waiting for memory (Joe, 2026-11-27)

A catalog merge can now start vetting while a bundle build or the release bot runs on vet-git01. Together they can need about 3.3 GB, with about 3.05 GB free. Today the scan's memory check gives up at once with `NO_MEMORY`. The drop is then left for the next hourly run.

So the check waits first. Before each clamscan run, `ClamScan` reads the room it has. If it is under `VET_SCAN_MIN_MB`, it prints `WAIT memory need <n> MB, <m> MB available` once for each drop that waits. Then it checks every 30 seconds. One job waits at most `VET_MEM_WAIT_S` in total, 600 seconds by default. If the room is still short, it raises `NO_MEMORY` as today, and the next run tries again.

The live proof watches for `WAIT memory` and `NO_MEMORY` lines. If a drop still fails `NO_MEMORY` after the wait, vet-git01 gets more RAM: 7 GB to 8 GB, after checking that the Windows host has the room (Joe: "increase it if needed").

### Who the trigger runs as

A downstream pipeline runs as the person who merged. To run on vetting's protected `main`, that person needs the right to merge to it. In the lab, the merger is root, so this just works. In production, it means a catalog reviewer can also start vetting runs. They can't change vetting's code by that alone. See Call 2.

## Interfaces

**Offers (to later stories):**
- `trigger-vetting` in `supply-chain/catalog` on vet-git01. Any push to `main` that passes `validate-catalog` starts one vetting pipeline on `supply-chain/vetting` `main`, with `CI_PIPELINE_SOURCE=pipeline` and no variables.
- Vetting's workflow and `vet-drops` accept `pipeline` as a source. A later story may add its own trigger into vetting the same way, for example after an intake load. **G3 (P1-F4-S7) and G5 (P1-F1-S8)** may chain after `vet-drops` with their own trigger job in vetting's CI.
- The catalog merge's pipeline status equals the vetting run's status. A red catalog `main` pipeline after a merge now can mean "vetting faulted".
- **For G4 (P1-F5-S1):** its promote jobs in the vetting pipeline need `pipeline` in their rules too, as `vet-drops` has. Settled in the batch overview: G4's `follow-up` child has no `strategy: depend`, and its manual jobs are `allow_failure: true`. So the vetting pipeline, and this catalog pipeline, end after `promote-auto`. They never wait for a person's click.

**Assumes:**
- **P1-F1-S5 (merged):** `catalog-import` writes `imports/<drop>.json` on bundles' `drops` branch with `status`, `branch` and `dmz_commit`. The import MR's commit writes `.dmz-import` at the root of the vet catalog.
- **P1-F4-S3 (before this batch, branch `86-…`, approved):** `pending_import(ledger, imports, baseline)` and the `WAIT <drop> catalog <catalog drop> in review` log line, and `, <n> waiting` in `SUMMARY`.
- **P1-F4-S4 (branch `87-…`):** verdicts stay at `vetting/<drop>.json` with `catalog_commit`, and records at `records/sha256/<xx>/<hex>/<drop>/…` carry `catalog_commit`.
- **P1-F2-S7 (G2, this batch):** its end-to-end run leaves an import MR open for a person. If it runs before this story's live task, its MR is this story's proof (Call 3).
- **P1-F0-S4 (G1):** enclave separation keeps vet-git01's catalog and vetting on the same GitLab, so a multi-project trigger still works. If G1 moves them apart, this design needs a webhook instead.

## Acceptance criteria

1. **Unit:** `trigger-vetting` exists, `needs` `validate-catalog`, has exactly one rule (default branch and source `push`), and triggers `supply-chain/vetting` `main` with `strategy: depend` and both forwards off.
2. **Unit:** vetting's workflow and `vet-drops` rules accept sources `schedule`, `web` and `pipeline` on protected `main` only, and no `merge_request` source.
3. **Unit:** `vet-drops` keeps `resource_group: vetting`, tag `vet-job`, `timeout: 3h`, and its two script lines.
4. **Live (AC1):** merging the vet catalog seed MR, or an import MR, creates a downstream vetting pipeline with source `pipeline`. The import MR's own `dmz/*` branch pipeline has no `trigger-vetting` job.
5. **Live (AC2, AC5):** a content drop logged `WAIT <drop> catalog <catalog drop> in review` at :47 is vetted in the triggered run. Its verdict's `catalog_commit`, and each of its records', equals the import merge commit.
6. **Live (AC5):** the triggered `vet-drops` job starts within 10 minutes of the merge, when no other vetting run is busy.
7. **Live (AC3):** the hourly `vet-drops` schedule is still active, with cron `vetting_schedule_cron`, after the deploy.
8. **Live (AC4):** the merge's catalog pipeline page shows the downstream vetting pipeline and its status.
9. **Screenshots (AC6)** and **design and plan in the vault (AC7)**, as below.
10. **Memory wait (Joe, 2026-11-27).** Unit tests show a scan short of memory waits, prints `WAIT memory` once for each drop that waits, goes on when room returns, and raises `NO_MEMORY` after `VET_MEM_WAIT_S` in total. Live: no drop fails `NO_MEMORY` in the proof; if one does, vet-git01 goes to 8 GB and the run is repeated.

## Live proof

Run outside :47 to :58 and 01:40 to 02:20 UTC. Merges to either `main` start or change vetting, so they follow the same rule.

1. **Deploy, vetting first.** Seed MR for `vetting` on vet-git01. It must merge before the catalog's. Otherwise the first catalog merge fails with `downstream_pipeline_creation_failed`, as the DMZ did.
2. **Deploy the catalog CI.** Seed MR for `catalog` on vet-git01. Check its diff lists only `.gitlab-ci.yml`. The seed also carries `catalog/`, and that must only change by import (Risks). Merging it is the first live test of AC1, AC4 and AC6: a vetting pipeline starts and passes, with nothing held.
3. **Make a held drop.** Use the next real catalog change (Call 3). Recommended: a `notes` change to `ansible-community-general` by DMZ MR, then the DMZ drop-checks schedule with `RESEND=ansible-community-general`. That makes a 2.7 MB raw drop after the `-catalog` drop. Play the intake (or wait for :17).
4. **See it wait.** The next :47 run logs `WAIT drop-<date>-<iid>-raw catalog drop-<date>-<iid0>-catalog in review`.
5. **Merge the import MR** (`catalog: import DMZ catalog <commit12> (<drop>)`). Joe merges, or OKs Claude merging it.
6. **See it run.** Within minutes the catalog `main` pipeline shows `validate-catalog`, then `trigger-vetting` linked to a vetting pipeline. The `vet-drops` log has `OK drop-<date>-<iid>-raw vetted …`.
7. **Check the commit.** Read `vetting/<drop>.json` and one record from bundles' `vetting` branch. Both name the merge commit.

**Screenshots** (`lab/tools/screenshots/`, vault `screenshots/P1-F4-S6/`, no secrets):
1. The catalog `main` pipeline with its downstream vetting pipeline (AC4).
2. The two `vet-drops` logs side by side: `WAIT …` at :47, then `OK … vetted` after the merge.

## Cost in the lab

- **Disk:** none new. The proof drop is 2.7 MB in quarantine.
- **Memory:** none new for vetting itself. A triggered run uses the same capped runner as the hourly run (1,800 MB), and the resource group means at most one at a time. The new memory wait (above) covers an overlap with a bundle build. If that isn't enough, vet-git01 grows from 7 GB to 8 GB.
- **Time:** one extra vetting run per catalog merge. A run with nothing to do takes about 2 minutes on vet-git01.
- **People:** fewer steps. Nobody starts vetting after a merge.

## Risks

- **The vet catalog seed carries `catalog/` too.** `gitlab_seed.yml` sends every file that differs from `main`, from both `catalog/` and `lab/seed/catalog/`. If the repo's `catalog/` differs from vet's (a pending import), the seed MR would bypass the import. The plan checks the MR's diff first, and stops if it lists any `catalog/` file.
- **Every merge to vet catalog `main` starts vetting,** including CI-only seed merges. That is harmless: a run with nothing new writes nothing. But it is a vetting step, so the time windows apply to every merge.
- **The merger needs merge rights on vetting `main`.** If a real reviewer lacks them, the trigger fails with `downstream_pipeline_creation_failed`, and the catalog pipeline is red. The import itself has merged and is fine. The hourly run still vets the drop. See Call 2.
- **A long vetting run keeps the catalog pipeline "running"** for up to 3 hours. Nothing waits on that pipeline, so it only looks odd.
- **A vetting fault turns the catalog `main` pipeline red** though the catalog is fine. The job name `trigger-vetting` says where to look.

## Calls for Joe

1. **Should rejected items turn the catalog pipeline red?**
   - (a) No. Only a fault (exit 1) is red. Rejected items are verdicts, and the run is green. *Recommended:* a reject is the chain working, not breaking. Red for rejects would teach people to ignore red. P1-F4-S7 (G3) decides what a reject leads to.
   - (b) Yes. `vet_drops.py` exits non-zero when any item in the run is rejected.
   - If (b): `vet_drops.py` and its tests change, and the hourly pipeline turns red on every reject too. An "allowed to fail" exit code wouldn't help: it shows only in the vetting pipeline, not through `strategy: depend`.
2. **Who may merge catalog imports, given the trigger runs as them?**
   - (a) The merger must be allowed to merge to vetting `main`. In the lab that is root. *Recommended* for Phase 1: no new secret, and the audit trail names a real person.
   - (b) A bot's trigger token, kept as a protected variable in the catalog project, called from a job. Then any catalog merger can start vetting.
   - If (b): a new token and secret, a `trigger` source rule in vetting, and a job with a token on the shared podman runner. The vetting CI's header explains why the shared runner must not see protected secrets on `main`. So (b) needs its own runner too. A follow-up issue records the production choice either way.
3. **Which change drives the live proof?**
   - (a) A `notes` change to `ansible-community-general`, plus `RESEND` for that entry. About 3 MB and 2 hours. *Recommended:* this story then closes on its own, whatever order G2's stories build in.
   - (b) Wait for P1-F2-S7's end-to-end run, which leaves the ocp pin move's import MR open. No extra change, but this story waits for S7 and its 5 GiB drop.
   - If (b): Task 5 of the plan skips the DMZ change and uses S7's MR. The `WAIT` line then names the `-ocp` drop.

## Found live (2026-11-28)

A run started by the trigger has source `pipeline`, but the vetting record only allowed `schedule` and `web`. `records.run_info` would stop every triggered run with `ERROR BAD_CONFIG` before it looked at any drop. So the record's source list grows by one value, in `records.py` and in `catalog/schema/vetting-record.schema.json`. The record must name who started the run, so the run is not made to look like `web`.

This changes the "No change to `vet_drops.py`" line above: `records.py` changed, and `vet_drops.py` did not. The schema lives in the catalog, so it crosses from the DMZ before the trigger goes live (alone, in its own catalog change). The deploy order is now: schema crosses, vetting seed MR, catalog seed MR.

## Claude's calls

- **The trigger copies `trigger-acquire`'s shape** (rule, `needs`, project and branch). One pattern is easier to read and review.
- **`strategy: depend`** is the only way to show the vetting result on the catalog pipeline (AC4) without a new token.
- **No change to `vet_drops.py`.** The pipeline's source already says who started a run, so a new log line adds nothing.
- **Vetting deploys first,** because the DMZ's `downstream_pipeline_creation_failed` taught that order.
- **The CI tests live in the vetting project's `tests/test_ci.py`.** The catalog seed has no tests folder. The catalog test skips when `../catalog/.gitlab-ci.yml` isn't beside it, as dmz-acquire's `CatalogCiTest` does.
- **No new playbook.** The proof uses `gitlab_seed.yml`, the drop-checks schedule and the API reads the plan names. A new playbook would be code used once.
