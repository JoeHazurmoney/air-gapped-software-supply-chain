# P1-F2-S5: the drop, pushed to the intake (design)

- **Story:** P1-F2-S5, issue [#41](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/41).
- **Branch:** `p1-f2-s5-drop`. **Worktree:** `Documents\claude-code\asc-p1-f2-s5-drop`.
- **Feature note (vault):** `plan/features/P1-F2 DMZ acquire pipeline.md`, section P1-F2-S5.
- **Status:** draft for Joe's review, 2026-11-23.

## Why

The DMZ acquire pipeline (S1 to S4) fetches and checks every vendor file. Today it then throws the content away and keeps only the records. That was always a stopgap.

This story makes the content cross. Every checked file goes to the intake on vet-store01 as one **drop**. The drop carries a record for each file and a hash list for the whole set. The vetting side (P1-F3-S2) can then check the drop on arrival and trace any file back to its vendor.

## Goals

1. Every file the acquire jobs check ends up in one drop on the intake, with its record.
2. The drop is `drop-<yyyymmdd>-<n>/`: `content/`, `records/` and `SHA256SUMS`, which covers every other file.
3. `SHA256SUMS` is uploaded **last**. Its arrival means "this drop is complete".
4. A failed or partial upload fails the pipeline. Nothing the DMZ uploaded can be deleted or overwritten by the DMZ. The next run uses a new drop ID.
5. A drop over the budget fails the pipeline and is never completed.
6. File names the vendors really use (`libstdc++`, `0.9~rc2`, `1.11^2019…`) cross unchanged.

## Non-goals

- **`catalog.bundle`.** It waits for P1-F1-S5 (Joe, 2026-11-23). No stub file goes in the drop.
- **Checking the drop on arrival and loading it into quarantine.** That is P1-F3-S2.
- **Cleaning up incomplete drops on vet-store01.** Also P1-F3-S2 (see Risks).
- **Turning the schedule on.** It stays off; S5 runs by hand. Nothing removes drops from vet-store01 until P1-F3-S2, and each drop is about 7 GiB.
- **oc-mirror content.** P1-F2-S6 adds it later, using the same parts and seal.
- **Retries inside an upload.** A failed upload fails the job. The fix is a new pipeline.

## Anti-goals

These would make S5 a failure even if a drop arrives.

- **The DMZ gains any power over the intake beyond "add a new file".** No read, list, delete or overwrite. The gateway stays the only way in.
- **Widening the gateway lets a path escape `intake-raw`.** `%`, `?`, `\`, `..` and a leading dot stay refused.
- **Content passes through GitLab.** No vendor content in job artifacts or on dmz-git01. Only records and hash lists go there.
- **A drop looks complete when it isn't.** `SHA256SUMS` must never arrive before every file it lists.
- **Secrets in the drop, the records or the job log.** The intake credential stays masked.

## Constraints

- **Fresh containers, nothing shared (S1).** Each acquire job runs in its own container on acquire01. Jobs share no disk, cache or volume.
- **The intake gateway (P1-F3-S1).** `caddy-intake` on vet-store01 :8443 allows only `PUT`, with basic auth for `dmz-intake`.
  - Each path must match `intake_path_regex` in `lab/inventory/group_vars/nexus_servers.yml`.
  - The body limit is 20 GB (`intake_max_body_size`).
  - `intake-raw` is `ALLOW_ONCE`: a second `PUT` to the same path gets an error.
- **The path rule.** At most 8 segments after `/repository/intake-raw`. Each is 1 to 120 characters.
- **Credentials.** The jobs get `INTAKE_URL`, `INTAKE_USER`, `INTAKE_TOKEN` (masked) and `INTAKE_CA` (a file). They are protected variables on dmz-git01 `supply-chain/acquire`, so only protected `main` sees them.
- **DMZ changes go by MR.** The acquire project and the DMZ catalog are both changed with `gitlab_seed.yml -e '{"gitlab_seed_update":[...]}'`. Joe merges both MRs.
- **The budget.** `budget_gib: 25` in `catalog/sizing/candidates.yaml`. The DMZ catalog clone carries it at `catalog/sizing/candidates.yaml`.
- **The size of a drop.** About 6.7 GiB today (`catalog/SIZING.md`). The largest single file is the GitLab EE RPM, about 1.5 GB.
- **PR #40 is open and live on vet-store01.** Main's `nexus.yml` doesn't have its proxy flags or heap fix. Running main's `nexus.yml` would undo them. See "Order of the work".
- **Python in the job image.** The scripts run in `acquire-tools` (AlmaLinux 10.3, Python 3.12). Use the standard library only, plus `jsonschema`, which is already there.

## Approaches

The main question was how three separate jobs make one drop, when they share no disk.

| | How | Trade-off |
|---|---|---|
| **A. Parts and a seal (chosen)** | Each acquire job uploads its own part of one drop and hands a small hash list to a final `seal` job. The seal joins the lists, checks the budget and uploads `SHA256SUMS` last. | The jobs stay parallel and separate, and content never touches GitLab. The full budget is checked only after the parts are up. An over-budget drop is never sealed, so it is never picked up. |
| B. One job does everything | One job fetches all content, checks the budget, then uploads. | Simpler, and the budget is checked before any upload. But it rewrites the pipeline into one long job, holds ~7 GiB in one container, and loses the parallel jobs. |
| Ruled out: content as artifacts | The acquire jobs pass content to a final upload job as GitLab artifacts. | The drop is far over GitLab's artifact limits. It would also store vendor content in the DMZ GitLab. |

**Joe chose A** (2026-11-23).

A second question was what to do about file names the gateway refuses. 96 of 7,697 AlmaLinux 10.3 package names and 10,180 of 26,057 EPEL 10.3 names have `+`, `~` or `^` (measured 2026-11-23). Today's subset has none, but EPEL's Rust packages almost all use `+`.

| | How | Trade-off |
|---|---|---|
| **Widen the allow-list (chosen)** | The gateway also accepts `+`, `~` and `^`, still with no `%`. | Real names cross, so the drop is readable. It is a small change to the gateway, and the lab has to prove that Caddy and Nexus keep each character as is. |
| Name content by sha256 | Every content file is stored as its hash, and the records hold the real names. | The gateway doesn't change, and no name can break it. But the drop is unreadable without the records, and every tool on the vetting side must map names back. |
| Fail early on a bad name | The job stops with a clear error. | Fine today, but an EPEL full mirror would fail on about 10,000 files. |

**Joe chose to widen the allow-list** (2026-11-23).

## Decided with Joe

- **Approach A:** parts and a seal.
- **Widen the gateway's allow-list** to `+`, `~` and `^`.
- **`catalog.bundle` waits** for P1-F1-S5.
- **Records are kept 60 days** in the lab (`expire_in: 60 days`).
  - **Recommendation for production: keep them 1 year.** The records are the trail from a file back to its vendor. They must outlive any drop that might be audited or rebuilt. In production, they should also be copied somewhere longer-lived than CI artifacts, such as the `bundles` project.

## The design

### The pipeline

```
preflight:  fresh-container   unit-tests
acquire:    acquire-oci   acquire-rpm   acquire-raw     (each uploads its part)
seal:       seal-drop                                   (needs all three; uploads SHA256SUMS)
```

- **One drop ID per pipeline:** `drop-<yyyymmdd>-<CI_PIPELINE_IID>`.
  - The date is the pipeline's creation date in UTC, from `CI_PIPELINE_CREATED_AT`. All four jobs compute the same ID.
  - `CI_PIPELINE_IID` is the project's own pipeline counter. It never repeats, so a new run always gets a new ID with no state to keep.
  - The story's `<n>` asked for a count; the IID counts per project, not per day. That is my call: it is unique without any lookup.
- **Each acquire job**, after its acquire script exits 0:
  1. builds its part in a local folder laid out as the drop;
  2. checks every path against the allow-list, and its own part's size against the budget;
  3. uploads every file in its part;
  4. writes its part list (`part-<eco>.json`: each file's path, sha256 and size) as a job artifact.
- **If the acquire script fails, the job uploads nothing.** It still keeps the records as artifacts, as today.
- **`seal-drop`** runs only when all three acquire jobs passed (`needs:` on all three).
  1. It joins the three part lists.
  2. It fails on a duplicate path, a path outside the drop, or a path the allow-list refuses.
  3. **It checks that records and content match** (see "How records cover content" below).
  4. It checks the total of the part lists' sizes against the budget. It trusts those sizes: the parts come from jobs in the same pipeline, on the same runner. P1-F3-S2 measures again on arrival.
  5. It writes `SHA256SUMS` from the part lists and uploads it, and nothing else.
- **The budget** is `budget_gib` from the catalog clone. A pipeline variable `DROP_BUDGET_GIB` may set a **lower** budget, to test the failure. The effective budget is the smaller of the two.
- **`DROP_PUSH`** (default `true`) turns the uploads and the seal on or off. With `false`, the jobs acquire and check as today, and keep their records and part lists, but upload nothing. See "Schedules" below for why.
- **`ACQUIRE_ONLY_OCI`, `ACQUIRE_ONLY_RPM` and `ACQUIRE_ONLY_RAW`** (default empty) pass `--only` to that job's script. They let an operator re-acquire one product, and let check 4 make one job fail on purpose.

### Schedules

The pipeline's `workflow:rules` accept only `schedule` and `web` runs from protected main. That stays as it is. Variables for a run come from the schedule itself, set through the API by the check playbooks.

- **`acquire` (the existing schedule, still inactive):** the real run. It uploads.
- **A new schedule, `acquire checks (no upload)`, also inactive:** `DROP_PUSH=false`. The S1 to S4 check playbooks play this one instead. Without it, every S2 to S4 check run would upload a 7 GiB drop that nothing removes.
  - It also removes the race in `acquire_check_run.yml`, which cancels the pipeline after `fresh-container` while acquire jobs may already be running.
- **A new schedule, `acquire drop checks`, inactive:** used only by `acquire_drop_checks.yml`. Before each check run, the playbook sets its variables (`DROP_BUDGET_GIB`, `ACQUIRE_ONLY_*`). It clears them afterwards.
- `gitlab_seed.yml` (or the play that makes the `acquire` schedule today) creates both new schedules.

### How records cover content

- **Every content file must belong to exactly one record.** A record's `drop_path` is either one file or one folder (an image's OCI layout). A file belongs to a record when its path equals that `drop_path`, or sits under that folder.
- **Every record's `drop_path` must exist in the part lists**, as a listed file or as the folder of at least one listed file.
- **For an image, the folder must hold** `oci-layout`, `index.json` and a blob for each digest in the record's `content[]`.
- **RPM's `primary.xml` goes in the drop**, under `repodata/` with the vendor's file name. The vetting side needs it to check `repomd.xml`'s listing and to rebuild the repo. It gets a record of its own, with a new `metadata_type`, `primary`.
- **Every file under `records/` is listed in `SHA256SUMS` too.** Records aren't content, so they don't need a record of their own.

### The drop layout

```
drop-20261123-57/
  content/
    oci/<pid>--<digest16>/oci-layout
    oci/<pid>--<digest16>/index.json
    oci/<pid>--<digest16>/blobs/sha256/<64 hex>
    rpm/<pid>/packages/<name>.rpm
    rpm/<pid>/repodata/repomd.xml        (and its .asc, updateinfo, modules)
    raw/<pid>/<vendor file name>         (and its checksums file and signature)
  records/
    oci/<pid>--<digest16>.json
    rpm/<pid>--<name>.json
    raw/<pid>--<name>.json
  SHA256SUMS
```

- The deepest path is an OCI blob: 7 segments (`drop`, `content`, `oci`, `<pid>--<digest16>`, `blobs`, `sha256`, `<hex>`). The limit is 8.
- `<pid>--<digest16>` matches the record names S2 already uses. One product can have several images.
- **Every file is under its real name.** RPM metadata keeps the vendor's `repodata/` names, so the vetting side can check it against `repomd.xml`. (Today `acquire_rpm.py` keeps metadata in `meta/` and packages in `packages/` under its work folder. The drop uses `repodata/` and `packages/`.)
- **A segment longer than 120 characters fails the part** with its own error code, before any upload. Nothing is shortened. No name in today's catalog comes close.
- **Record names keep `+`, `~` and `^`.** Today `acquire_raw.py`'s `record_name()` turns `~` and `^` into `-`, so two files could share a record name. Widen it to the same set the gateway takes. A part with two records of the same name fails.
- `SHA256SUMS` uses `sha256sum` format, with paths relative to the drop folder. It lists every file except itself. `sha256sum -c SHA256SUMS`, run in the drop folder, must pass.

### The records

- **A new optional field, `drop_path`**: the file's path inside the drop, such as `content/rpm/epel-10/packages/foo.rpm`. For an image, it is the layout's folder.
- `drop_path` is how P1-F3-S2 joins a record to its file. Records stay valid without it, so S2 to S4's records and tests still pass. `schema_version` stays 1, because no field changes meaning.
- **`metadata_type` gains `primary`**, for RPM's `primary.xml` (see "How records cover content").
- The records keep everything S5 AC1 asks for. S2 to S4 already write it.

### The acquire scripts

- Each of `acquire_oci.py`, `acquire_rpm.py` and `acquire_raw.py` gains `--drop <dir>`.
  - With `--drop`, each file is moved into `<dir>/content/<eco>/…` **after** it passes its checks, and its record gets `drop_path`. The record is also written under `<dir>/records/<eco>/`.
  - A file that fails its checks is never moved. It is deleted, as today.
  - `--drop` and `--keep` can't be used together.
  - Without `--drop`, the script behaves as today.
  - This changes the control flow of all three scripts. Their existing unit tests must still pass, plus new tests for `--drop`.
- A new `bin/drop.py` does the rest, with three commands:
  - `drop.py part --dir <part> --eco <eco> --budget-gib <n>`: checks names and size, then writes the part list.
  - `drop.py push --dir <part> --list <part list>`: uploads each listed file, in list order.
  - `drop.py seal --lists <files…> --budget-gib <n>`: checks, writes and uploads `SHA256SUMS`.
- **Uploading.** Use `http.client` over TLS with `ssl.create_default_context(cafile=INTAKE_CA)`, with hostname checking left on. The intake certificate already works by IP address (the reach check's `curl --cacert` proves it). Send each file as a stream with `Content-Length`; never read a whole file into memory.
  - Only 201 counts as success. Anything else fails the job at once. A path that already exists gets 409 from Nexus (`ALLOW_ONCE`).
  - The password comes from the environment. It must never be printed, and the URL must never contain it.
  - Characters are sent exactly as they are in the name, with no percent-encoding. The gateway refuses `%`.
- **The allow-list is held in two places:** `intake_path_regex` on the gateway, and a copy in `drop.py`. A comment in each names the other. The unit tests check `drop.py`'s copy against the strings below. The comments that describe the rule, in `nexus_servers.yml` and `Caddyfile-intake.j2`, change with it.

### The gateway change

- `intake_path_regex` becomes:
  `^/repository/intake-raw(/[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}){1,8}$`
  - `+`, `~` and `^` are allowed after the first character of a segment.
  - The first character stays `[A-Za-z0-9_-]`, so a segment still can't start with a dot.
- **Why this is safe.** None of the three is a path separator, a dot or an escape. `%`, `?`, `\` and `/` inside a segment stay refused, so `..`, `%2e%2e` and `%2f` still can't get through.
- **What the lab must prove**, before the scripts depend on it:
  - a `PUT` with `+`, `~` and `^` in the name is stored by Nexus under exactly that name, not with `+` turned into a space;
  - Caddy and Nexus accept a raw `^` in the request line (it isn't strictly a legal URL character);
  - the old refusals still hold: `%2e%2e`, `%2f`, `..`, `?`, `\`, a leading dot, and a ninth segment.
- **If `^` (or another of the three) doesn't survive:** stop and bring it back to Joe before going on. The fallback discussed was to store just those files under their sha256, with the real name in the record.

### Artifacts and retention

- Records: `expire_in: 60 days` (was 30).
- Part lists (`part-*.json`) and the seal's `SHA256SUMS`: also 60 days. They are small, and PC-F1 needs the history.
- The production recommendation (1 year) is written into the CI comments and the implementation notes.

## Checks (the story's proof)

A new `lab/playbooks/acquire_drop_checks.yml`, run with `lab/run-tools.sh`.

1. **A full drop.** Run the pipeline by hand from protected main.
   - All jobs pass, and a new drop arrives in `intake-raw`.
   - Using the vetting side's admin access through `caddy-nexus`, download the drop and run `sha256sum -c SHA256SUMS`. It passes, with no missing or extra files.
   - Records and content match, by the rules in "How records cover content".
2. **`SHA256SUMS` was last.** In `caddy-intake`'s access log, its `PUT` is the drop's last one.
3. **The DMZ can't overwrite.** Retry one acquire job in the same pipeline. It fails on its first upload (409), and the stored file is unchanged.
4. **A failed part leaves no seal.** With `ACQUIRE_ONLY_RPM` set to a product that doesn't exist, `acquire-rpm` fails and uploads nothing. The other two upload their parts, and no `SHA256SUMS` appears.
5. **Over budget.** `DROP_BUDGET_GIB=1` fails the job before it uploads, and no `SHA256SUMS` appears.
6. **The gateway.** The three new characters are stored exactly. The old refusals all still return 403. Extend `intake_reach_checks.yml` for this.
7. **No regression.** The S1 to S4 check playbooks (now on the no-upload schedule) and P1-F3-S1's checks still pass. They must accept the new `seal` stage, which is skipped when `DROP_PUSH=false`.
8. **Screenshots.** One to three, with no secrets: the pipeline with its `seal-drop` job, and the drop's folder in Nexus.

**Unit tests** in `lab/seed/dmz-acquire/tests/test_drop.py`, run by the `unit-tests` job. They cover:
- the drop ID;
- the allow-list, both accepted and refused names;
- budget failures;
- hash-list joins with duplicate, missing and extra paths;
- the seal's refusal to upload when anything is wrong;
- an upload that gets a non-201, against a local test server.

## Order of the work

1. **Measure free disk on vet-store01 and acquire01.**
   - vet-store01's Nexus data disk is 200 GB. Each drop is about 7 GiB, and failed runs leave parts behind. If there isn't room for at least three drops, stop and tell Joe.
   - acquire01's disk is 200 GB. With `--drop`, a whole part stays on disk until it is uploaded, instead of being deleted entry by entry. The OCI part is the largest. Check that the runner's storage can hold the biggest part twice over.
2. Unit-tested code: `drop.py`, `--drop` in the three scripts, the schema's `drop_path`.
3. The CI changes: the `seal` stage, the uploads, retention. The DMZ catalog MR (schema) goes before the acquire MR, because the acquire jobs validate records against the catalog's schema.
4. **The gateway change, last.** It is applied with `nexus.yml`, which must not be run from a branch without #40's changes.
   - If #40 has merged by then, rebase onto main and go on.
   - If not, rebase this branch onto `p1-f3-telemetry-proxy` first. The PR stays based on main; it shows #40's commits until #40 merges.
5. The live checks, then the screenshots, implementation notes and `cross-enclave-architecture.md`.

## Risks

- **Incomplete drops pile up.** A pipeline that fails after some parts are uploaded leaves them on vet-store01 with no `SHA256SUMS`. The DMZ can't remove them. P1-F3-S2 must find and clean up drops that never got sealed; add that to its note. Until then, a person cleans them up as Nexus admin.
- **The new no-upload schedule must stay no-upload.** If `DROP_PUSH=false` were dropped from it, every S1 to S4 check run would upload a drop. The S5 checks assert its variables.
- **Retrying a job in the same pipeline always fails.** Its paths already exist. The fix is a new pipeline. Say so in the CI comments and the README.
- **The two copies of the allow-list can drift.** The unit tests and check 6 catch that.

## Calls made in writing this up (not discussed with Joe)

- The drop's `<n>` is the pipeline's IID, not a count per day.
- A second and third schedule, so the old checks upload nothing and the new checks can set variables. The workflow rules don't change.
- `DROP_PUSH` and `ACQUIRE_ONLY_*` pipeline variables.
- RPM's `primary.xml` goes in the drop with its own record (`metadata_type: primary`).
- The seal trusts the part lists' sizes for the budget.
- Names over 120 characters fail rather than being shortened.

## Left to the builder

- How the scripts lay out their work folders, as long as the drop layout above holds.
- The exact output and error codes of `drop.py`. Follow S2 to S4's style (`OK …`, `ERROR <CODE> …`).
- How `acquire_drop_checks.yml` triggers runs and finds the drop, following `tasks/acquire_check_run.yml`.
- The README and `CHANGING.md` wording.
