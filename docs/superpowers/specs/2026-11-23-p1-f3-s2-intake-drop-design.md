# P1-F3-S2: the intake job, verify and load into quarantine (design)

- **Story:** P1-F3-S2, issue [#43](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/43).
- **Branch:** `p1-f3-s2-intake`, based on `p1-f2-s5-drop` (PR #42, which is based on #40's branch). **Worktree:** `Documents\claude-code\asc-p1-f3-s2-intake`.
- **Feature note (vault):** `plan/features/P1-F3 Crossing 1 and quarantine.md`, section P1-F3-S2.
- **Status:** approved by Joe 2026-11-23; built 2026-11-24.

## Why

The DMZ now pushes each drop into `intake-raw` on vet-store01 (P1-F2-S5). Nothing on the vetting side looks at it yet. Drops pile up, and nothing can reach quarantine.

This story adds the vetting side's first step. A job checks each sealed drop against its own hash list. A drop that passes in full is loaded into quarantine. A drop that fails in any way is rejected as a whole and never loaded. Every drop gets a record, so there is a trail from quarantine back to the drop and its sender.

The intake is the one place the DMZ can touch the vetting enclave. So this job must assume a drop may be tampered with, partial or swapped, and treat anything unexpected as a reason to reject.

## How the hourly run works, in short (as built)

This section is the overview, written after the build (2026-11-24). The sections after it are the design as approved, with the full detail. Where they differ, the implementation notes say why.

**What it is.** A scheduled GitLab pipeline, `intake-drop`, in the `intake` project on vet-git01. It checks what the DMZ sent, loads only clean drops into quarantine, records every drop, and cleans up.

**Why it's needed.** The DMZ can upload to `intake-raw`, but it can't read or delete there. Without this job, drops would pile up and nothing would reach quarantine.

### When it runs

- **At minute 17 of every hour, UTC** (`17 * * * *`), or when someone starts it by hand on `main`.
- **Runs never overlap.** `resource_group: intake` makes each run wait for the last one, so two runs can't handle the same drop.
- **It runs on its own locked runner.** Only that runner gets the Nexus password and the ledger token. A job on the shared runner never sees them.
- **Why hourly:** drops arrive once a day at most. An hour's delay costs nothing, and more frequent runs would mostly find nothing to do.

### One run, step by step

1. **List `intake-raw`.** Sort what's there into sealed drops (they have `SHA256SUMS`), unsealed drops, and strays.
2. **Read the ledger,** the `drops` branch of `bundles`. A drop that already has a record is never loaded again.
3. **For each new sealed drop:**
   - **Wait for the sender's address.** It comes from the gateway's log, not from the drop. If the log summary isn't ready, skip the drop until the next run.
   - **Quick checks first,** from the sha256 Nexus already stores for each file. A bad drop is caught without downloading 5 GiB.
   - **Then the full check.** Download every file and check it against `SHA256SUMS`. Also look for extra files, missing files, files added after the seal, and uploads from the wrong address.
   - **Any problem rejects the whole drop.** Nothing from it is loaded.
   - **A clean drop loads from the copy just checked,** never fetched again. Files are stored by hash, so a file in many drops is stored once. The drop's `index.json` goes in last, so a half-finished load never looks loaded.
   - **Push the record, then delete the drop.** If the push fails, nothing is deleted.
4. **Clean up old items,** by the times below.
5. **Print a summary:** each drop, its status, and why.

### Three results, and one that isn't a result

- **`loaded`:** it passed everything. Its intake copy is deleted at once.
- **`rejected`:** a check failed, and each failure has its own code, such as `HASH_MISMATCH`. The drop is kept 7 days for someone to inspect, then deleted. The record keeps the evidence.
- **`expired-unsealed`:** the DMZ pipeline never finished. The drop is deleted 24 hours after its newest file arrived.
- **A fault is not a result.** If Nexus or the network fails partway, the run fails with no record, and the next run tries again. A dropped connection must never become a false reject.

### The other timers it depends on

| Timer | Where | How often | Why |
|---|---|---|---|
| `acquire (nightly)` | dmz-git01 | daily, 02:00 UTC | Builds and uploads the drop (P1-F2-S5). On since 2026-11-24 (Joe). |
| Intake logger | vet-store01 | every minute | Turns the gateway's log into one sender summary per drop. |
| `intake-drop` | vet-git01 | hourly, minute 17 | Checks, loads, records and cleans up. |
| Nexus "Cleanup unused raw blobs" | vet-store01 | every 30 minutes | Marks deleted files as free, but only once they're about an hour old. |
| "Compact blob store default" | vet-store01 | daily, 02:30 UTC | Gives the disk space back. |

So a deleted drop still uses disk until the next 02:30 compaction after it's about an hour old.

### A night, end to end

1. **02:00 UTC:** the nightly acquire pipeline starts on the DMZ.
2. **About 02:03:** its last job uploads `SHA256SUMS`, which seals the drop. The test drops took under 3 minutes.
3. **By about 02:04:** the logger has written the drop's sender summary.
4. **02:17:** `intake-drop` checks the drop, loads it, pushes the record and deletes the intake copy.
5. **02:30 the next day:** compaction frees the intake copy's space. Tonight's 02:30 run is too soon, because the blobs aren't an hour old yet.

If a seal lands just before minute 17, the logger may not have caught up. The next hour's run picks the drop up. A drop that waits more than an hour for its log gets `WARN NO_LOG_YET` in the job log.

### Settings and limits

- **Per-run settings:** `INTAKE_DRY_RUN=true` reports what would happen and changes nothing. `INTAKE_UNSEALED_HOURS` (24) and `INTAKE_REJECTED_DAYS` (7) set the cleanup times.
- **A gap left open on purpose:** anyone who can start a pipeline in `intake` can change those settings. In production, limit who can set pipeline variables.
- **Don't run `intake_drop_checks.yml` across 02:00 UTC.** A nightly drop arriving mid-run would break its "a rerun changes nothing" check (`lab/README.md`).

## Goals

1. A pipeline, `intake-drop`, on vet-git01 runs every hour and by hand. Each run handles every drop in `intake-raw` that needs action.
2. A sealed drop is checked with `sha256sum -c SHA256SUMS`. Any mismatch, missing file or unlisted file rejects the **whole** drop (Joe, 2026-11-24).
3. A drop that passes is loaded into `quarantine-raw` and `quarantine-docker`, keyed by SHA-256.
4. Every drop, loaded or not, gets a record on the protected `drops` branch of `bundles` (Joe, 2026-11-23, option A).
5. The job cleans up `intake-raw`, which the DMZ can't do:
   - a loaded drop is deleted once its record is pushed;
   - a rejected drop is kept **7 days** for review, then deleted (Joe, 2026-11-23);
   - an unsealed drop is deleted **24 hours** after its newest file arrived (Joe, 2026-11-23).
6. Nothing is ever sent back to the DMZ.

## Non-goals

- **oc-mirror content.** P1-F2-S6 adds it next. This job loads any file under `content/` into `quarantine-raw` by hash, so S6's archive loads with no change here. S6 proves it.
- **Vetting the content** (scans, signatures, policy). That is P1-F4. Quarantine is not trusted.
- **Turning on the DMZ's `acquire` schedule.** It may be possible once this cleanup exists, but that is Joe's call, after this story. *Update 2026-11-24:* Joe turned `acquire (nightly)` on after the story was proven (`group_vars/acquire.yml`).
- **Rebuilding RPM repositories** in quarantine. The job loads the repodata files by hash and records where each one belongs. P1-F4 or P1-F5 rebuilds.
- **Firewall zones** (P1-F0-S4).

## Anti-goals

These would make the story a failure even if drops load.

- **Part of a bad drop reaches quarantine** in a way that vetting could mistake for a loaded drop.
- **A file the DMZ added after the seal is loaded.** `SHA256SUMS` is the closed list.
- **The job loads bytes other than the ones it checked.** It must load from its own checked copy, never fetch again.
- **The job trusts what the DMZ says about itself.** The source IP comes from the gateway's log, not from the drop.
- **The DMZ gains anything.** No new port, credential or reply toward the DMZ.
- **Secrets in the job log, the records or the screenshots.**

## Constraints

- **The drop layout** is S5's (`docs/superpowers/specs/2026-11-23-p1-f2-s5-drop-design.md`, "The drop layout"): `content/`, `records/` and `SHA256SUMS`. Records join content through `drop_path`. `SHA256SUMS` arrives last.
- **Nexus CE 3.98.3** has no copy or move between repositories (that's Pro). Loading means download, then upload.
- **Nexus's assets API** lists from the database, with no search-index lag (`drop_verify.py`). Each asset has `checksum.sha256`, `fileSize` and `blobCreated`.
- **The `sc-intake-job` role** can read and browse `intake-raw` and write quarantine. It has no delete today.
- **vet-git01's runner** uses the docker executor on rootful podman, with `pull_policy = never` and `concurrent = 1`. Jobs use only images already on the host, pulled by Ansible by digest.
- **`bundles` main** is "push: no one, merge: Maintainers" by group default (P1-F1-S3, F1S3.7).
- **The gateway's log** is JSON. Inside `caddy-intake` it is `/var/log/caddy/access.log`. On the host it is `/var/log/caddy-intake/access.log`, owned by root, mode 0600. It has `remote_ip`, the method, the URI and the status. `Authorization` is written as `REDACTED`.
  - **Measured 2026-11-23:** 2.1 MB, 2,095 lines, never rolled. It holds every upload of the test drops 78 to 88. All drop `PUT`s came from acquire01, `10.77.0.120`: 1,849 got 201 and 3 got 409.
- **Nexus deletes softly.** Space comes back only when a "compact blob store" task runs, and none exists today. Nexus's own tasks are the cleanup service, the unused-blob cleanups and a few others.
- **vet-git01's runner is shared** by the group's projects (`catalog`, `manifests`, `bundles`).
- **Disk:** vet-git01 has 88 GB free on `/var`. vet-store01's Nexus disk has 172 GB free (measured 2026-11-23). A full drop is 5.34 GiB.
- **`nexus.yml` must run from a branch that has #40's changes.** This branch has them, through #42.
- **Python:** the job image's distro Python, the standard library only.

## Approaches

### Where the drop record goes

`bundles` main can't take a direct push.

| | How | Trade-off |
|---|---|---|
| **A. A protected `drops` branch (chosen)** | The job's bot pushes records to `drops` in `bundles`. The branch is protected: push for Developers (the bot's role), no force push, no deletion. | No human step, and the git log is the ledger. Main never sees the records. |
| B. One MR per drop | The job opens an MR, and a Maintainer merges it. | A person sees every drop, but each drop needs a click. |
| C. Push to main | The bot gets push rights on main. | Breaks "reviewed changes only" on `bundles`. |

**Joe chose A** (2026-11-23).

### How the job learns each drop's source IP

The gateway's log is on vet-store01, and the job runs on vet-git01.

| | How | Trade-off |
|---|---|---|
| **A. A timer writes one summary per drop to `intake-log` (chosen)** | A systemd timer on vet-store01 reads the log every minute. For each drop it writes `intake-log/<drop>.json` to a new raw repository. The job reads it with its Nexus login. | It uses Nexus's own logins, and adds no new endpoint. The job may wait one timer run. |
| B. `caddy-nexus` serves the log file | The vetting gateway serves the log, read-only, to the job. | Fewer parts. But Caddy needs its own copy of the job's password, and the job sees the whole log. |
| Ruled out: SSH | The job reads the log over SSH. | It gives CI a shell on the store host. |

**Joe chose A** (2026-11-23).

### Who merges GitLab MRs

Claude may merge this story's GitLab MRs, and P1-F2-S6's (Joe, 2026-11-23). The OK covers only those two stories. GitHub PRs still need Joe.

## How long things stay in `intake-raw`, and why

These times are pipeline variables with these defaults: `INTAKE_UNSEALED_HOURS: 24` and `INTAKE_REJECTED_DAYS: 7`. The checks set them lower to test the cleanup.

### A loaded drop: deleted as soon as its record is pushed

- **Why:** once loaded, every byte is in quarantine, keyed by its hash. Keeping the intake copy would double the space for nothing.
- The trail survives the delete. The record holds the drop's file list, sizes and `SHA256SUMS` hash. Quarantine holds the same `SHA256SUMS` and the records.
- The order matters. The record is pushed first, then the delete. If the push fails, the drop stays, and the next run tries again.

### An unsealed drop: deleted 24 hours after its newest file arrived (Joe)

An unsealed drop has parts but no `SHA256SUMS`. That happens when a DMZ pipeline fails partway (drops 80, 81, 87 and 88 today).

- **A healthy pipeline seals within minutes.** The three sealed drops took 2 min 41 s to 2 min 49 s from first file to last (drops 78, 79 and 86, measured 2026-11-23). Neither the acquire jobs nor the seal job set a timeout, so GitLab's 60-minute default caps each one.
- **The slow case is a person.** A failed job that uploaded nothing may be retried by hand in the same pipeline (S5's README). 24 hours gives the operator until the same time the next day, so an overnight failure can still be finished in the morning.
- **The clock starts at the newest file, not the first.** A pipeline that is still uploading is never cut off.
- **Cutting off too early is safe.** If a seal arrives after the cleanup, `SHA256SUMS` lists files that are gone. The job rejects that drop, and nothing partial is loaded. The fix is a new DMZ pipeline, which is the normal fix anyway.
- **Why not longer:** the DMZ can't delete anything, and the intake has no rate limit (S1's deferred findings). A broken or compromised DMZ could keep adding partial drops of up to about 5 GiB each. A short window bounds how much piles up. Today 8.4 GiB of unsealed parts sit there.
- Anything else in `intake-raw` without a `SHA256SUMS` beside it follows the same rule. That includes the S1 checks' `checks/` folder and any stray file at the top level.

### A rejected drop: kept 7 days, then deleted (Joe)

A reject means tampering, a swapped transfer or a bug in the acquire pipeline. Each of those needs a person to look at the bytes.

- **Why 7 days:** it covers a weekend plus five working days. That's enough for someone to notice the alert and inspect the drop, even if it was rejected on a Friday night.
- **The evidence outlives the bytes.** The record keeps why it was rejected: which files failed, their listed and actual hashes, the unlisted names, and the source IPs. After 7 days the bytes add little. The vendor is the source of truth, so the content can be acquired again.
- **The disk stays bounded.** Even one reject a day holds at most 7 × 5.34 GiB, about 37 GiB. That's under a quarter of the 172 GB free.
- **The clock starts when the job rejects the drop,** from the record's time, not when the files arrived.
- **If someone needs longer,** a Nexus admin copies the drop out, or a run sets `INTAKE_REJECTED_DAYS` higher.
- **For production:** keep rejects longer, under the incident process, and move them to evidence storage rather than deleting them. This is written into the CI comments and the implementation notes.

## The design

### Parts

| Part | Where | What it is |
|---|---|---|
| `intake` project | vet-git01, `supply-chain/intake` | The pipeline, `bin/intake_drop.py`, its unit tests. Seeded from `lab/seed/intake/` by `gitlab_seed.yml`, like the other projects. |
| `intake-tools` image | built on the PXE VM, pulled to vet-git01 by digest | AlmaLinux 10.3 with skopeo, git and Python. A new `bootstrap_built_images` entry, built like `acquire-tools`. |
| `intake` runner | vet-git01, a separate container (`gitlab-runner-intake`, rootful beside GitLab), registered as a project runner | Locked to `intake`, protected refs only, tag `intake`. No cache, no volumes, and `intake-tools` as its only allowed image, as on acquire01 (P1-F2-S1). The shared runner doesn't change. |
| `drops` branch | vet-git01, `supply-chain/bundles` | The ledger: one JSON record per drop. Protected: push Developers, no force push. |
| Bot token | a project access token on `bundles`, role Developer, scope `write_repository` | Pushes records. A masked, protected CI variable on `intake`. |
| Nexus changes | `nexus.yml`, vet-store01 | `sc-intake-job` gains `raw-intake-raw-delete`. A new raw repository `intake-log`: the logger writes it, and `sc-intake-job` reads it. |
| Intake logger | vet-store01, a systemd timer | Condenses `caddy-intake`'s log into one summary per drop (option A). |
| Check playbook | `lab/playbooks/intake_drop_checks.yml` | The story's proof (see Checks). |

### CI variables on `intake`

All are protected, so only protected main sees them.

- `NEXUS_URL` (`https://10.77.0.131`), `NEXUS_DOCKER` (`10.77.0.131:5002`) and `LAB_CA` (a file).
- `INTAKE_JOB_USER` and `INTAKE_JOB_PASSWORD` (masked): the existing `intake-job` Nexus account.
- `BUNDLES_TOKEN` (masked): the bot's token.
- `INTAKE_SOURCES`: the addresses allowed to upload drops. In the lab, acquire01, `10.77.0.120`, taken from the inventory.

A playbook sets them, in the style of `tasks/intake_credential.yml`. Re-runs change nothing.

### One run of the job

The pipeline runs on a schedule (hourly) or by hand. `resource_group: intake` makes runs wait for each other, so two runs never handle the same drop.

1. **List `intake-raw`** through the assets API. Group by the first path segment. A drop is a folder named `drop-<8 digits>-<digits>`. Anything else is "stray".
2. **Read the ledger.** Clone `bundles` at `drops`. A drop that has a record is never checked or loaded again.
3. **For each sealed drop with no record**, in name order:
   1. **Wait for its log summary.** If `intake-log/<drop>.json` doesn't yet show the `SHA256SUMS` upload, skip the drop. The next run picks it up.
   2. **The quick checks, from Nexus's own data.** These use the stored sha256 of each asset, so a bad drop is rejected without downloading 5 GiB:
      - every line of `SHA256SUMS` is well formed, with no duplicate paths;
      - every listed file exists, and its stored sha256 matches;
      - no file exists that isn't listed;
      - no file's `blobCreated` is later than `SHA256SUMS`'s;
      - every **accepted** upload (a 2xx `PUT`) for the drop came from an address in `INTAKE_SOURCES` (from the log summary). Refused requests (401, 403, 409) don't count toward this. They are only counted in the record. Otherwise any host that reaches port 8443 could get a good drop rejected just by probing its path.
   3. **The full check.** Download every file into the job's build folder, then run `sha256sum -c --strict SHA256SUMS` there. Also compare the downloaded file list with `SHA256SUMS`, because `sha256sum -c` doesn't notice extra files.
   4. **The records check:** S5's rules, as in `drop_verify.py`. Every content file belongs to exactly one record. Every `drop_path` exists. Every image folder has its layout files and a blob for each digest.
   5. **List the drop again.** If anything changed since step 1, reject the drop.
   6. **Any failure in steps 2 to 5 rejects the drop.** Nothing is loaded. The record says why.
   7. **Load**, from the checked copy only:
      - every file under `content/` that isn't inside an image folder goes to `quarantine-raw/sha256/<hash>/<file name>`. A path that already holds the same hash is skipped, so identical drops share storage;
      - every image folder is pushed to `quarantine-docker` with `skopeo copy --preserve-digests`, as repository `<pid>`. The pushed manifest's digest must equal the record's digest, or the drop fails;
      - last, the drop's own files go to `quarantine-raw/drops/<drop>/`: `SHA256SUMS`, `records/`, and a new `index.json`. The index maps each `drop_path` to its quarantine location.
   - **A verdict is not an error.** Only a failed check (a hash, a list, a record, a source) gives `rejected`. A transient fault fails the job **without** a record: a Nexus 5xx, a timeout, a network error, or a failed push to `drops`. The next run starts that drop again.
   - **A sealed drop whose log summary never shows its `SHA256SUMS` upload** is rejected `NO_GATEWAY_LOG`, once `INTAKE_UNSEALED_HOURS` have passed since the seal. Without the gateway's word, the job can't tell who sent it.
   8. **Push the record** to `drops`, with status `loaded`.
   9. **Delete the drop from `intake-raw`.**
4. **For each unsealed drop or stray item** whose newest file is older than `INTAKE_UNSEALED_HOURS`: push a record with status `expired-unsealed`, then delete it. Strays are recorded under their top-level name.
5. **For each rejected drop** whose record is older than `INTAKE_REJECTED_DAYS`: add `intake_removed_at` to its record and push that first, then delete the drop from `intake-raw`. A failed push is never followed by a delete.
6. **Print a summary:** each drop, its status, and why.

### What happens to bytes under a name that already has a record

The DMZ can upload again under any name that is free, including one the job has already handled. So the ledger must say what happens to leftover or late bytes in every state. Nothing under a recorded name is ever loaded again.

| Record status | Bytes found under that name | What the job does |
|---|---|---|
| `loaded` | the drop itself (its delete failed) | Delete it again. |
| `loaded` | new files that arrived after the load | Never load them. Delete them once they're `INTAKE_UNSEALED_HOURS` old. Note them on the record (`late_arrivals`). |
| `rejected` | the drop | Keep it until `INTAKE_REJECTED_DAYS` after the reject, then delete it. Note anything new on the record. |
| `expired-unsealed` | files, or a late `SHA256SUMS` | Never load them. Delete them once they're `INTAKE_UNSEALED_HOURS` old, and note them on the record. |
| stray name (not `drop-…`) | anything | Each sweep makes a new record, `strays/<name>-<time>.json`, then deletes. |

The gateway already limits names to `[A-Za-z0-9._+~^-]`, so a name is a safe file name on `drops`.

**Report-only mode.** With `INTAKE_DRY_RUN=true`, the job prints what it would do and writes nothing. The first run against the test drops uses it, because the first real run uses them up.

### Why the load is safe if it stops halfway

- Quarantine is keyed by hash, and `quarantine-raw` allows a re-upload, so a retry just writes the same bytes again.
- **The drop's `index.json` is written last.** Vetting finds content only through an index. A half-loaded drop has no index, so nothing points at its files.
- No record means the drop stays in `intake-raw`, and the next run starts it again.

### The record

Each record is `drops/<drop>.json` on the `drops` branch. It holds:

- the drop ID and status: `loaded`, `rejected` or `expired-unsealed`;
- the time it was handled, the pipeline URL, and the `intake-tools` digest;
- the file count, the total size, and the sha256 of `SHA256SUMS`;
- the source IPs, with the count of uploads from each;
- the count of refused requests for the drop (for example the 409s from a retried job);
- for a reject: each reason, with the paths involved and the listed and actual hashes;
- for a load: where the drop's `index.json` is;
- later, `intake_removed_at`.

The commit message names the drop and its status. The job never rewrites history on `drops`.

### The intake log (option A)

- **The logger** is a small Python script (distro Python) and a systemd timer on vet-store01, every minute. It runs as root, because the log is root's and mode 0600. The unit is hardened: read-only file system except its state folder, and no new privileges.
- **Its first run reads the whole log from the start.** So the test drops get their summaries, since the log still holds every upload (see Constraints). After that, it reads from where it last stopped, including a file rolled since then.
- **The log must outlive the drops.** Set `caddy-intake`'s roll rules explicitly: roll at 100 MiB, keep 10 files, keep 90 days. A drop writes about 0.5 MB of log, so that's hundreds of drops.
- **For each drop it saw new lines for,** it rewrites `intake-log/<drop>.json`: each request's time, source IP, method, path and status.
- **Its Nexus account** is new: `intake-logger`, with add and edit on `intake-log` only. `intake-log` allows a re-upload, because the summary grows.
- It reaches Nexus through `caddy-nexus` on the host's own address.

### Images in quarantine

- The repository name is the record's `<pid>`. The tag is `<digest16>`, the same short name the drop uses, so the name is stable and readable.
- **Check by digest, not by tag.** After the push, the job reads the manifest by digest from `quarantine-docker` and compares it with the record.

### Nexus changes in `nexus.yml`

- `sc-intake-job` gains `raw-intake-raw-delete`, plus read and browse on `intake-log`.
- The new repository `intake-log`: raw, re-upload allowed, strict content type off.
- **`quarantine-raw` turns strict content type validation off.** It was on since S1.
  - **Why:** quarantine holds untrusted vendor bytes, as the intake does. With validation on, Nexus inspects each file to detect its type, which is the parsing S1 kept away from the intake (F3S1.5).
  - It would also refuse a vendor file whose bytes don't match its extension, which would fail a good load.
  - `quarantine-docker` stays as it is: a docker push is checked by digest anyway.
- **A daily "compact blob store" task** for the `default` blob store. Without it, deletes free no space, and the disk numbers in "How long things stay" don't hold.
  - Until it runs, a loaded drop exists twice, in the intake and in quarantine, for up to a day.
  - First, a spike checks that CE 3.98.3 can create the task through the REST API. If it can't, stop and bring it back: the fallback is one UI step, recorded in the README.
- The new role `sc-intake-logger` (`raw-intake-log-add`, `raw-intake-log-edit`) and the user `intake-logger`.
- **The access matrix** in `nexus_checks.yml` play 2 gains the new rows. `dmz-intake` must still get 403 on everything except its `PUT`. That includes `intake-log`, whose contents reveal the DMZ's traffic.

## Checks (the story's proof)

A new `lab/playbooks/intake_drop_checks.yml`. **Small synthetic drops** test the failures, so no case needs a 5 GiB upload. Each is built on the control node and uploaded through `caddy-intake` as `dmz-intake`, **from a job container on acquire01**, as `intake_reach_checks.yml` does. That way the source IP is real.

1. **The test drops, report-only.** Dry run: 78, 79 and 86 would load, and 80, 81, 87 and 88 would expire. Nothing changes.
2. **A real load.** A real run loads 78, 79 and 86. They share most bytes, and quarantine holds each hash once. Each has a `loaded` record and is gone from `intake-raw`. Images are pulled by digest from `quarantine-docker` as `vetting`.
3. **Unsealed drops.** 80, 81, 87 and 88 (all older than 24 hours) get `expired-unsealed` records and are deleted.
4. **A good synthetic drop** loads, with one raw file and one tiny OCI image.
5. **One byte changed:** rejected. Not one of its hashes appears in quarantine.
6. **An extra, unlisted file:** rejected.
7. **A listed file is missing:** rejected.
8. **A file that arrived after the seal:** rejected.
9. **No `SHA256SUMS`:** never picked up, even after a run. With `INTAKE_UNSEALED_HOURS=0` it expires and is deleted.
10. **The wrong source:** a drop uploaded from the PXE VM is rejected.
11. **The 7-day cleanup:** with `INTAKE_REJECTED_DAYS=0`, the rejected drops are deleted, and their records gain `intake_removed_at`.
12. **A rerun changes nothing.** No new records, and nothing in Nexus changes.
12a. **Late bytes under a handled name** (one case from the table above, such as a file added to a loaded drop): never loaded, deleted after the window, and noted on the record.
12b. **A transient fault is not a verdict.** With Nexus unreachable partway, the job fails with no record, and the next run loads the drop.
12c. **Space comes back.** After the compact task runs, the blob store's used space falls by about the deleted drops' size.
13. **Nothing reaches the DMZ.** From acquire01, `intake-log` and the new account's paths get 403 on every port. The S1 and S5 checks still pass.
14. **Screenshots**, one to three with no secrets: the `intake-drop` pipeline, a record on `drops`, and quarantine in Nexus.

**Unit tests** for `bin/intake_drop.py` run in `intake-tools` (the `unit-tests` job). They cover:
- `SHA256SUMS` parsing (bad lines, duplicates);
- each reject reason;
- the time rules at their edges;
- the ledger skip;
- dry run writes nothing;
- the load order (the index last).

They use a fake Nexus.

## Order of the work

1. **Spike:** can CE 3.98.3 create a compact task through the REST API? Can `skopeo` push an OCI layout to `quarantine-docker` and keep its digest?
2. `nexus.yml`: the role change, `intake-log`, `intake-logger`, `quarantine-raw` non-strict, the compact task, and `caddy-intake`'s log rolling. Then `nexus_checks.yml`.
3. The intake logger, and its check.
4. The `intake-tools` image.
5. `bin/intake_drop.py` and its unit tests.
6. The `intake` project, the `intake` runner, the `drops` branch, the bot token and the CI variables.
7. The checks: dry run first, then the real run on the test drops, then the synthetic drops.
8. Screenshots, the implementation notes, and `cross-enclave-architecture.md`.

## Risks

- **The test drops are used up** by check 2 and check 3. New ones need a DMZ pipeline (about 5 GiB each). The synthetic drops cover the failures, so that should rarely be needed.
- **The log may roll** between timer runs. The logger follows rolled files, and the check proves a drop's summary is complete.
- **`skopeo` may refuse to push a layout by digest alone.** Then a tag is needed (the design already gives one).
- **A Developer in `bundles` can also push to `drops`.** CE can't limit a protected branch to one user. The lab has one Developer (`vet-dev`), and the ledger's history shows who pushed.
- **A run while S6 drops arrive** would load oc-mirror archives as raw files. That's intended, and S6 checks it.

## Calls made in writing this up (not discussed with Joe)

- **A drop with any upload from an address not in `INTAKE_SOURCES` is rejected.** A record with a strange IP would be noticed late. A reject is noticed at once.
- A drop whose records don't cover its content is rejected. Without records, there's no trail back to the vendor.
- A new project, `intake`, holds the job, rather than putting it in `bundles`, so code and ledger stay apart.
- The job runs hourly.
- The quick checks come first, from Nexus's stored sha256, so a bad drop costs no download.
- The quarantine layout: `sha256/<hash>/<name>` for files, `<pid>:<digest16>` for images, and `drops/<drop>/` for each drop's index.
- `expired-unsealed` drops and strays get records too, for the trail.
- The 7-day clock counts from the reject, not the arrival.
- **From the builder check:**
  - Only accepted uploads count for the source rule. Refused ones are only counted.
  - A sealed drop with no gateway log is rejected after 24 hours.
  - A transient fault leaves no record. Only a failed check is a reject.
  - Leftover and late bytes follow the table in "What happens to bytes under a name that already has a record".
  - `quarantine-raw` turns strict content type validation off.
  - A daily compact task, after a spike.
  - A separate runner container, locked to `intake`; the shared runner doesn't change.
  - The logger runs as root, hardened, and its first run reads the whole log. `caddy-intake`'s roll rules are set explicitly.

## Left to the builder

- The exact output and error codes. Follow S2 to S5's style (`OK …`, `ERROR <CODE> …`).
- How the logger keeps its place in the log.
- The JSON field names in the record, the log summary and `index.json`, as long as they hold what's listed above.
- The README and `CHANGING.md` wording.
