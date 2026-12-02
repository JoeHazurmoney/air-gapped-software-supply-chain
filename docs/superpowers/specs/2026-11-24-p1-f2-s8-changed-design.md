# P1-F2-S8: acquire only what changed (design)

- **Story:** P1-F2-S8, issue [#47](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/47).
- **Branch:** `p1-f2-s8-changed`, based on `p1-f2-s6-oc-mirror` (S6, issue #45), which is stacked on #44, #42 and #40. **Worktree:** `Documents\claude-code\asc-p1-f2-s8-changed`.
- **Feature note (vault):** `plan/features/P1-F2 DMZ acquire pipeline.md`, section P1-F2-S8.
- **Related docs:** `docs/drops-and-all-or-nothing.md` (the decision for option C) and `docs/drops-downstream.md` (what C and S8 mean after the intake).
- **Status:** draft for Joe's review, 2026-11-24.

## Why

Today every acquire run downloads, checks and sends every catalog entry again. The lab carries about 7 GiB a run, which is workable. Production carries several terabytes, which isn't.

Every catalog entry is already an exact pin. So "did it change?" becomes "has this pin been sent?" The DMZ keeps a ledger of the pins it has sent and skips them.

The ledger has to live in the DMZ. Nothing flows back out of the vetting enclave, so the vetting side can't say what arrived.

## Goals

1. **One drop per kind of content** (option C): `drop-<yyyymmdd>-<iid>-<eco>`. Each is sealed by its own acquire job, with no wait on the others.
2. **A ledger of sent pins** in the DMZ. A pin is marked as sent only after its drop is sealed.
3. **Each acquire job skips pins already sent,** before downloading them, and says so.
4. **A kind with nothing new sends nothing.** The job passes with a clear line.
5. **Feeds are never skipped, and they cross on their own.** ClamAV and the Grype database move into a fifth kind, `feed`, with its own job and drop. They are acquired every run, so a bad raw file can't hold them back.
6. **Resend by hand:** named entries, or everything, ignoring the ledger. The ledger records the resend.
7. **A merge to the DMZ catalog's `main` starts a run.** The nightly schedule stays as a safety net.
8. **S6's stopgap is removed:** the nightly run stops skipping OpenShift.
9. **The intake job (P1-F3-S2) accepts the new drop names.** Nothing else about how it loads drops changes.

## Non-goals

- **Keeping oc-mirror's history between runs.** That's what incremental archives would need. A changed `ocp` entry is mirrored in full (AC8). Keeping history is a later question.
- **Telling the DMZ what the vetting side received.** Nothing flows back out. Lost or rejected drops are fixed with a resend by hand (see Risks).
- **Back-filling the ledger from older drops.** The first run under S8 sends everything once.
- **Repo snapshots** (whole repositories pinned by `repomd.xml`). That's S9, which builds on this ledger.
- **`catalog.bundle`.** It waits for P1-F1-S5. Which drop carries it is an open question in `docs/drops-downstream.md`.
- **Changes past quarantine.** Vetting, promotion and bundles are planned stories. `docs/drops-downstream.md` lists what they need to know.

## Anti-goals

These would make S8 a failure even if runs got smaller.

- **The ledger becomes a way to let content in.** It may only make the DMZ send *less*. Vetting checks every file whatever the ledger says.
- **A new secret on acquire01 or dmz-git01.** S1 AC4 allows two job secrets: the pull secret and the intake credential. The ledger uses the job token.
- **A pin is marked as sent when its drop never sealed.** That would hold content back with nothing to show why.
- **A feed goes stale** because the ledger skipped it.
- **Rule 2 weakens.** The intake job still loads each drop whole or not at all.
- **The check schedule stops checking.** If the S2 to S4 check runs started skipping pins, they would prove nothing.

## Constraints

- **Fresh containers, nothing shared (S1).** Each job runs in a new container on acquire01, so the ledger must be read from GitLab at the start of each job.
- **Two job secrets only (S1 AC4).** The ledger uses `CI_JOB_TOKEN`.
  - GitLab 18.4 and later (Free tier included) can let a job token push to its own project. The project setting is `ci_push_repository_for_job_token_allowed`, off by default.
  - A push made with a job token starts no pipeline.
  - The token acts with the rights of the user who started the pipeline.
- **The runner takes jobs from protected branches only (S1).** Acquire jobs run only from protected `main`.
- **DMZ changes go by MR** (`gitlab_seed.yml -e '{"gitlab_seed_update":[...]}'`). Joe merges them. The handoff's exception lets Claude merge S2 and S6 MRs only, so S8's MRs are Joe's to merge.
- **The intake gateway is unchanged.** Its rule checks path segments, not drop names. `drop-20261125-91-oci` passes.
- **The job image:** Python 3.12, the standard library and `jsonschema`. Windows Python has no pyyaml, so the unit tests run in the job image on the PXE VM (the `run-tests.sh` pattern in `.superpowers/sdd/`).
- **The intake job runs hourly at :23,** and the nightly acquire runs at 02:00 UTC. Don't run checks across 02:00 UTC (README).

## Approaches

### Drop shape

| | How | Trade-off |
|---|---|---|
| A. One drop per run | Today's rule 1: seal only if every kind passed. | No intake change. One vendor outage stops every kind, feeds included. |
| **C. One drop per kind (chosen)** | Each kind seals its own drop. | A Red Hat outage stops only OpenShift. One pattern change in the intake job. |
| D. OpenShift on its own | A for oci, rpm and raw; C for ocp. | About C's work, with more special cases. |

**Joe chose C** (2026-11-24). The "cons" listed for C are differences, not drawbacks, and Joe likes each kind being acquired, sealed and dropped on its own. The full write-up is `docs/drops-and-all-or-nothing.md`.

### Where the ledger lives

| | How | Trade-off |
|---|---|---|
| **A `sent` branch in `acquire` (chosen)** | One JSON file per sealed drop, pushed with the job token. | Readable, reviewable git history, the same shape as the vetting side's `drops` branch. No new secret. |
| Package registry | One generic package per sealed drop. | No git, but harder to read and audit, and a new pattern for the project. |
| Ruled out: earlier seal jobs' artifacts | Read the part lists of earlier pipelines. | They expire after 60 days, so content would be resent every 60 days. |

**Joe chose the `sent` branch** (2026-11-24).

## Decided with Joe

- **Option C:** one drop per kind of content.
- **Feeds are their own kind** (Joe, 2026-11-24, from the builder check). A failed file still fails its whole kind. Feeds get their own job and drop, so a bad raw file can't hold back the AV and scanner feeds. It also matches production's separate weekly feed run (doc 06).
- **The ledger:** a protected `sent` branch in `supply-chain/acquire`.
- From the story's draft ACs (2026-11-24):
  - feeds are acquired every run;
  - there's a resend by hand;
  - a merge to the catalog starts a run, with the schedule as a safety net (daily in the lab, weekly in production);
  - a changed `ocp` entry is mirrored in full;
  - S6's `ACQUIRE_OCP=false` comes off the nightly schedule.

## The design

### The pipeline

```
preflight:  fresh-container   unit-tests
acquire:    acquire-oci   acquire-rpm   acquire-raw   acquire-feed   acquire-ocp
            (each one: read ledger, acquire, part, push, seal, write ledger)
```

- **The `seal` stage and the `seal-drop` job go away.** Each acquire job seals its own drop.
- **Each acquire job, in order:**
  1. Clones the DMZ catalog (as today) and the `sent` branch of `acquire`, both with the job token.
  2. Runs its acquire script with the ledger, so sent pins are skipped before any download.
  3. If its part is empty: prints `NOTHING NEW <eco>` and stops with success. No upload, no seal, no ledger file.
  4. `drop.py part`, then `drop.py push`, as today.
  5. `drop.py seal` with its one part list. That checks this drop's budget and uploads `SHA256SUMS` last.
  6. Writes `sent/<drop>.json` and pushes it to the `sent` branch.
- **Each acquire job has `resource_group: acquire-<eco>`.** Two pipelines' jobs of the same kind never run at once. So a merge-triggered run and the nightly run can't both send the same pin.
- **With `DROP_PUSH=false`** (the check schedule): the job ignores the ledger, acquires everything, uploads nothing, seals nothing and writes no ledger file. The S2 to S4 checks keep proving the acquire code.

### The drop per kind

- **Name:** `drop-<yyyymmdd>-<CI_PIPELINE_IID>-<eco>`, with eco one of `oci`, `rpm`, `raw`, `feed` or `ocp`. `drop.py`'s `drop_id()` takes the eco.
- **The layout inside is unchanged:** `content/<eco>/…`, `records/<eco>/…` and `SHA256SUMS`.
- **`drop.py seal`** takes one part list. It no longer requires all four kinds or one shared drop (`drop.py:336-344`). It still checks that the list's drop is this pipeline's drop for this eco. Every S5 check on paths, coverage and budget stays, per drop.
- **The budget is checked per drop**, against `budget_gib` (or the lower `DROP_BUDGET_GIB`).

### The ledger

- **Where:** the branch `sent` in `supply-chain/acquire` on dmz-git01. It's an orphan branch holding only `sent/`, protected so only Maintainers can push. The project setting `ci_push_repository_for_job_token_allowed` is on. The seed or admin playbook sets both, and a check asserts them.
- **One file per sealed drop:** `sent/<drop>.json`, sorted keys, LF.
  ```json
  {
    "drop": "drop-20261125-91-rpm",
    "eco": "rpm",
    "pipeline_iid": 91,
    "catalog_commit": "<40 hex>",
    "sealed_at": "2026-11-25T02:14:07Z",
    "resend": false,
    "pins": [{"id": "almalinux-10-baseos", "key": "rpm:<nevra>:<sha256>"}]
  }
  ```
- **Writing:** a new `bin/ledger.py`, modelled on `lab/seed/intake/bin/ledger.py`.
  - The token goes to git only through `GIT_CONFIG_*`, scoped to the remote URL. It never goes in argv or the URL, and it's redacted from every error.
  - A non-fast-forward push fetches, rebases and retries, up to a few times. One file per drop means there are never content conflicts.
  - Commit author: `acquire-bot`.
- **Reading:** a shallow clone of `sent` at the job's start. Every `sent/*.json` is read into one set of keys, each mapped to the drop that sent it.
  - A file that isn't valid JSON, or doesn't match the shape above, **fails the job.** A broken ledger must not lead to a silent resend of terabytes, or a silent skip.
  - An empty or missing `sent/` folder means nothing has been sent.
- **A ledger push that fails after the seal fails the job.**
  - The drop has crossed but isn't recorded, so the next run sends those pins again. That's a duplicate, never a loss.
  - The intake job loads a duplicate cleanly. Raw files are keyed by hash in quarantine, and images can be re-pushed (see `docs/drops-downstream.md`).
  - **The duplicate isn't free for `ocp`.** oc-mirror's tar has new bytes each run, so a resent `ocp` entry adds about 4.9 GiB to quarantine. That's acceptable for a rare fault.
  - The README says all this.
- **Retrying a job in the same pipeline still fails** on its first upload (409), as in S5. After a seal, a retry can never write the ledger. The fix is a new pipeline.
- **Who the token acts as.** A job token has the rights of whoever started the pipeline:
  - the schedule's owner, for the nightly run;
  - the person who clicked "Run pipeline", for a run by hand;
  - the person who merged in the catalog, for a triggered run.
  
  Each must be a Maintainer of `acquire`, so they can run on protected `main` and push to `sent`. The setup playbook makes the schedules' owner one, and a check asserts it.
- **Why a tampered ledger is safe:** an extra key can only make the DMZ hold a pin back. A missing key only makes it send the pin again. Neither lets content in, because vetting re-checks every file against the reviewed catalog. A resend by hand undoes either.

### Pin keys (my calls)

One function, `pin_keys(entry)` in `ledger.py`, gives the keys for each catalog entry. The skip and the ledger write both use it, so they always agree.

| Eco | Key | Skipped when |
|---|---|---|
| `oci` | `oci:<repository>@<index digest>:<sorted platforms>`, one per image | That image's key was sent. A platform change makes a new key, so it's resent. |
| `rpm` | `rpm:<nevra>:<sha256>`, one per pinned build | That build was sent. An entry with some new builds fetches only those. Its repo metadata (`repomd.xml`, `primary`, `updateinfo`, signature) travels with any new build. It's skipped only when every build in the entry was sent. |
| `raw` (URL entries) | `raw:<url>:<sha256>`, one per entry | Sent. The checksums file and signature travel with the file. |
| `feed` (raw entries with `source.feed`) | none | Never. Feeds are acquired every run, in their own `feed` drop (Goal 5). |
| `ocp` | `ocp:<sha256 of the entry's pin set>` | Sent. The pin set is the entry's whole `source` and `verification` blocks, as canonical JSON (sorted keys, no spaces). `source` holds the oc-mirror version, the index digest, every package's channel and version, and every additional-image digest. Hashing whole blocks means a field added later can't be missed. A change mirrors the whole entry. |

- **Only pins that were sealed are written.** The keys written are those of the entries and builds whose files are in the part. A pin that failed its checks is never written.
- **Every sealed drop gets a ledger file**, even when `pins` is empty, as in every `feed` drop. That makes `sent/` the full list of sealed drops. Feed files are listed under a separate `feeds` field, for the record only; they're never used to skip.
- **Records stay one per file (S5).** A partly-sent RPM entry writes records only for the builds it carries now, plus its repo metadata.
- **The `rpm` advisory pair** (S3 AC4: the fixed builds plus an older build) are ordinary pinned builds, each with its own key. The advisory check counts a build as carried if it's in this drop **or** in the ledger. The pair may then cross on different runs, which C allows.
- **`catalog.bundle`** isn't in S8 (non-goal).

### Skipping, and what the job prints

- **The acquire scripts gain `--sent <file>`** (the merged key set, written by `ledger.py read`) **and `--resend <ids|all>`.**
  - A pin in the set is skipped before any download: `SKIP <id> <key> sent in <drop>`.
  - Without `--sent`, a script behaves as today. That keeps the existing tests and the check schedule working.
- **A kind with nothing new:** `NOTHING NEW <eco>`, and the job passes (Goal 4).
- **The feed job always has something,** so a `feed` drop goes every run. That's the feeds' own cadence: daily in the lab, weekly in production. The `raw` job now holds only URL entries, so it prints `NOTHING NEW raw` when none changed.

### Resend

- **A pipeline variable, `RESEND`,** empty by default. Set it to `all`, or to a comma list of catalog entry IDs. Those entries' pins are acquired whatever the ledger says.
- **The ledger file for that drop records `"resend": true`.**
- **A resent entry sends all its pins**, sent or not. For an RPM entry, that's every pinned build.
- **An ID that isn't in the catalog fails every acquire job,** before any download. Each job checks against the whole catalog clone, so a typo can't look like a quiet success.
- **When to use it:** the vetting side reports a drop was rejected, lost or swept as a stray. Nothing tells the DMZ that by itself.
- `RESEND` joins `acquire_job_config_vars` in `lab/inventory/group_vars/acquire.yml`.

### Triggers

- **The DMZ catalog's pipeline** gains a `trigger-acquire` job with `trigger: {project: supply-chain/acquire, branch: main}`.
  - It runs only on `main` after a push, which in practice means a merge (`CI_PIPELINE_SOURCE == "push"`), and only after `validate-catalog` passes.
  - A trigger job needs no runner.
- **The acquire pipeline's `workflow:rules`** add `CI_PIPELINE_SOURCE == "pipeline"`. They still require protected `main`.
- **The triggered pipeline runs as the user who merged in the catalog.** That user needs the right to run pipelines on `acquire`'s protected `main` and to push to `sent`. In the lab that's Joe (or root). Say so in `CHANGING.md`.
- **The nightly schedule** (`acquire (nightly)`, 02:00 UTC) stays as the safety net. **It loses `ACQUIRE_OCP: "false"`** (AC10). The `ACQUIRE_OCP` variable stays, so a run by hand can still leave OpenShift out.

### The intake job (vet-git01 `intake`)

- **`intake_drop.py:25`'s pattern becomes `^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp))?$`.** Older numeric drops still match, so the ledger's history stays readable.
- **Nothing else changes.** Each drop is loaded whole or not at all, as before.
- **The tests and checks get per-kind names:** `test_plan.py`, `test_run.py`, `test_verify.py`, `intake_drop_checks.yml`, and `tasks/acquire_drop_run.yml:99`, which works out the drop name.
- **This MR must be live before the first per-kind drop is uploaded.** Otherwise the hourly job treats the new drops as strays.

### First run

- **The first run under S8 starts with an empty ledger, so it sends everything once:** about 7 GiB, plus about 4.9 GiB of OpenShift. The second run is the proof that skipping works.

## Checks (the story's proof)

A new `lab/playbooks/acquire_changed_checks.yml`, run with `lab/run-tools.sh`.

1. **The ledger is set up.** `sent` is protected, the job-token push setting is on, and `acquire_job_secrets` still lists only the two secrets.
2. **Two runs.**
   - Run 1 (empty ledger) seals five drops, one per kind, and writes five ledger files.
   - Run 2 skips every non-feed pin (`SKIP` lines). It prints `NOTHING NEW` for `oci`, `rpm`, `raw` and `ocp`, and seals only a `feed` drop.
3. **A catalog change by MR.** Move one pin, for example a raw file's version. Merging it starts the acquire pipeline (source `pipeline`). Only that pin travels, plus the feeds.
4. **A resend.** `RESEND=<id>` sends that entry again, and its ledger file says `"resend": true`.
5. **One kind fails, the others cross.**
   - `ACQUIRE_ONLY_RPM=<a product that doesn't exist>` fails `acquire-rpm`.
   - The other kinds seal and load. `acquire-rpm` writes no ledger file and no `SHA256SUMS`.
6. **The intake loads every per-kind drop** into quarantine (P1-F3-S2's checks, with the new names).
7. **No regression:**
   - the S1 to S6 check playbooks, on their schedules, which skip nothing because of `DROP_PUSH=false`;
   - P1-F3-S1's and S2's checks.
8. **Screenshots** (one to three, no secrets) in the vault's Screenshots note under P1-F2-S8:
   - a run that skips everything but the feeds;
   - a resend;
   - the `sent` branch.

**Unit tests** in the job image:
- `tests/test_ledger.py` (new):
  - `pin_keys` for each eco, including the platform and pin-set changes;
  - feeds give no key;
  - reading a good ledger, an empty one and a broken one;
  - the token never appears in errors;
  - the retry after a non-fast-forward push, against a local bare repo.
- `tests/test_drop.py`:
  - a per-kind drop ID;
  - a seal with one part;
  - a part list for the wrong eco or drop is refused.
- The acquire scripts' tests:
  - `--sent` skips the right pins and prints `SKIP`;
  - `--resend` overrides it;
  - an all-skipped run leaves an empty part.
- The intake's tests: the pattern takes per-kind and old names, and refuses others such as `drop-20261125-91-foo`.

## Order of the work

1. **Rebase onto main if S6 has merged.** Otherwise stay on S6's branch.
2. **Spike first, on dmz-git01 (CE 19.6.1):** prove that a job token can push to a protected branch.
   - Use a throwaway project with the setting on and a protected branch that only Maintainers can push to. Run one job from a schedule owned by a Maintainer, and one by hand.
   - **If it can't push, stop and bring it back to Joe before building anything.** The fallbacks are an unprotected `sent` branch or a third secret, and S1 AC4 rules out the secret.
   - Also measure free space on vet-store01's data disk. The first S8 run sends about 12 GiB.
3. **Unit-tested code:** `ledger.py`, `drop.py` per kind, `--sent` and `--resend` in the four acquire scripts, and the raw script split into URL entries and feeds.
4. **The intake MR on vet-git01** (the pattern and its tests). Joe merges it **before** any acquire change goes live.
5. **The DMZ changes:**
   - the `sent` branch, its protection and the job-token setting (seed or admin playbook);
   - the acquire MR (the CI, `resource_group`, `RESEND` and the new workflow rule);
   - the catalog MR (`trigger-acquire`);
   - the schedule change (no `ACQUIRE_OCP`).
   
   Joe merges each MR. The acquire MR goes first; the catalog MR, which triggers it, goes second.
6. **The live checks, in a window clear of 02:00 UTC.** Then the screenshots, the implementation notes, and `cross-enclave-architecture.md` (drops per kind, around lines 206 and 224).

## Risks

- **A drop is lost or rejected after it sealed.** The ledger says "sent", so the DMZ won't send it again by itself.
  - The fix is `RESEND`.
  - Someone has to notice: the vetting side's `drops` ledger shows `rejected` or a swept stray.
  - Production needs a regular check that every catalog pin is in quarantine or approved. That's a later story; P1-F2-S7 can be the first place it's tried.
- **The merger lacks rights on `acquire`.** The triggered pipeline then fails to run or can't push `sent`. The checks run as the lab's real merger, and `CHANGING.md` names the rights needed.
- **The job-token push setting is turned off.** The ledger push fails after the seal, the job fails loudly, and the next run resends. Check 1 asserts the setting.
- **The `sent` branch grows.** About four files a day in the lab. In production with S9, one file can list thousands of packages. That's still small for git; measure it in S9.
- **The first S8 run is a full send** (about 12 GiB with OpenShift). Run it when vet-store01 has room (measure first, as S5 did).
- **The intake MR goes live after the acquire MR.** New drops would be swept as strays after 24 hours. The order of the work prevents it, and a stray is only deleted, never loaded.

## Calls made in writing this up (not discussed with Joe)

- The seal moves inside each acquire job, with one `resource_group` per kind. The separate `seal-drop` job goes away.
- The pin keys in the table above, including resending an image when its platforms change, and RPM metadata travelling with any new build.
- A ledger file is written only for a sealed drop, but for every sealed drop, even one with no pins. A kind with nothing new writes none.
- The `ocp` key hashes the entry's whole `source` and `verification` blocks.
- The RPM advisory check counts builds in the ledger as carried.
- `RESEND` sends every pin of a named entry, and an unknown ID fails every job.
- A broken ledger fails the job rather than being ignored.
- `DROP_PUSH=false` ignores the ledger. Its check runs share each kind's `resource_group`, so they wait behind a real run. That's accepted: checks already avoid 02:00 UTC.
- A spike proves the job-token push to a protected branch before anything is built.
- The first run sends everything. No back-fill.
- `ACQUIRE_OCP` stays as a variable for runs by hand; only the schedule stops setting it.
- The intake pattern keeps accepting old numeric names.
- The merger needs rights on `acquire`. That's GitLab's rule for triggered pipelines, written down rather than worked around.

## Left to the builder

- How the `feed` job reuses `acquire_raw.py` (for example a `--feeds` / `--no-feeds` switch). Feed content goes under `content/feed/` and `records/feed/`. Each record's `ecosystem` stays `raw`, as the catalog says, so check that `drop.py` and the intake's `verify.py` don't tie a record's `ecosystem` to its folder.
- How `--sent` passes the ledger into the scripts (one merged key file, as above, or the folder itself).
- How each script works out which of an entry's files belong to a skipped pin, as long as the layout and the record-coverage rules hold.
- The exact output and error codes. Follow S2 to S5's style (`OK …`, `SKIP …`, `ERROR <CODE> …`).
- How `acquire_changed_checks.yml` makes the catalog MR and finds the triggered pipeline, following `tasks/acquire_drop_run.yml`.
- The README, `CHANGING.md` and CI comment wording.
