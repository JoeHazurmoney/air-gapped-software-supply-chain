# P1-F4-S4: a vetting record per file (design)

- **Issue:** [#87](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/87). **Branch:** `87-p1-f4-s4-vetting-record`, from main `a47a663`. Worktree `Documents\claude-code\asc-87-p1-f4-s4-vetting-record`.
- **Status:** approved by Joe, 2026-11-26, as written.
- **Feature note:** P1-F4 Vet (vault), story S4. Downstream: P1-F5-S1 (promotion) and P1-F4-S5 (SBOM page "stored with the vetting record").
- **Code base:** the vetting job as it stands on #57's branch (`818bd7d`, PR #61), plus S9's planned change to `check_rpm.py`. S2 and S3 are designed in parallel and assumed to merge first (see "Sibling stories").

Decisions not settled by Joe are marked *(Claude's call: why)*. Joe asked for a best guess on every open question.

## Calls for Joe to check first

1. **Who "the approver" is in Phase 1.** The record names the GitLab user who started the vetting pipeline, with how it started. For the hourly schedule, that is the schedule's owner, probably `root`. The real approval, a person running the manual promotion job, is added by P1-F5-S1 into an `approval` block this story defines but never fills. See "The approver".
2. **AC2 is split with P1-F5-S1.** This story writes the record and indexes it in `bundles` by SHA-256. Storing it next to the file in the approved store happens at promotion, which P1-F5-S1 builds. The plan's last task adds that to P1-F5-S1's acceptance criteria.
3. **The record is derived from the per-drop verdict, in the same run and the same commit.** The verdict file stays as it is, plus two fields per item. S2 and S3 add checks to the item, and the record picks them up with no extra work.
4. **Where records live:** `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` on the `vetting` branch of `bundles`. Looking up a file by its hash is listing one folder. See "Layout".
5. **The schema comes from the reviewed catalog** (`catalog/schema/vetting-record.schema.json`), read from the same clone as the entries. So the catalog change must reach vet-git01's `catalog` before the new vetting code runs. A run without it stops with `ERROR CATALOG`.
6. **No backfill.** Drops vetted before this story deploys get no per-file records. They are test-era drops, and none can pass for images or RPMs. `VET_AGAIN=<drop>` makes records for any drop that matters.

## Why

An auditor needs to show, for any file a target received, what was checked, what the result was, and who let it through. Today the vetting job writes one verdict file per drop. That answers "what happened to this drop", not "what happened to this file". A file is found by its hash, not by the drop it came in. The bundle builder (P1-F6) and the import station work file by file too.

So each file gets its own record, keyed by its SHA-256. It is self-contained: it doesn't need the drop file to be read. Promotion later stores it beside the file, and Phase 2 signs it.

## Goals

1. Every item the vetting job judges gets one JSON record per stored file: SHA-256, product ID, the checks run and their results, tool versions, pipeline ID, and who started the pipeline (AC1).
2. Records are indexed in the `bundles` project by SHA-256 (AC2, the vetting half).
3. A JSON Schema for the record sits in `catalog/schema/`, and the job validates every record against it before writing.
4. Records are unsigned (AC3), and the schema leaves room for P2-F3 to sign them without changing them.
5. The schema includes the `approval` block P1-F5-S1 fills at promotion, so the approver has a defined place.

## Non-goals

- Storing records in the approved store (P1-F5-S1). Nothing in this story writes to Nexus.
- Filling in `approval` (P1-F5-S1).
- Signing records (P2-F3).
- The malware scan (S2), the catalog-match rule (S3) and the SBOM page (S5). Their results flow into the record through the item's checks.
- A schema for the per-drop verdict file. It keeps `schema: 1` and gains two optional fields.
- Records for drops vetted before this story deploys.

## Anti-goals

- A record that says more than the checks did. The record copies the item's checks and verdict. It never adds a result of its own.
- A record path built from DMZ text. Paths use only hashes and the drop name, which the job already checks.
- New write rights for the vetting job (P.14). It writes the same branch it writes today, and nothing else.
- A record that a DMZ label can break. A bad `product_id` in a DMZ record must not make the job fault every hour.

## Constraints

- **P.14:** the vetting job reads quarantine and writes vetting records, nothing else. It keeps `sc-vetting` (read only) in Nexus and `vetting-bot` (Developer) on `bundles`.
- **Job image:** `vet-tools`, AlmaLinux 10.3, Python 3.12, standard library plus PyYAML. It has no `jsonschema` today. This story adds `python3-jsonschema` from the distro, as `acquire-tools` has it.
- **The catalog import (P1-F1-S5)** replaces vet-git01's `catalog/` with the DMZ catalog's. So the new schema must go into dmz-git01's catalog first, then travel inward. A seed MR straight into vet-git01 would be undone by the next import.
- **Log lines are parsed.** `vetting_checks.yml` matches `OK <drop> vetted … not-checkable$` and `SUMMARY <n> drops vetted, <m> failed$` exactly. Those lines must not change.
- **Lab timing:** no DMZ change or check run between 01:40 and 02:20 UTC. Avoid :47 to :58 for vetting changes. A dmz catalog merge starts an acquire run.
- **Disk and RAM:** the PXE VM has 4 GB, and image builds are the tight spot (P.17). `python3-jsonschema` and its few dependencies are small; measure the image size before and after.

## Approaches

| # | Approach | For | Against |
|---|---|---|---|
| 1 | **Derive per-file records from the per-drop verdict, in the same run and commit (chosen)** | One source of truth. S2 and S3 only add checks. Selection ("has this drop a verdict?") doesn't change. One commit holds the drop file and its records, so they never disagree. | More files per commit. The `vetting` branch grows faster (see Risks). |
| 2 | Replace the per-drop file with per-file records only | One kind of file | Selection would have to read every record. A failed drop check has no file to hang on. It breaks S1's checks and its as-built proof. |
| 3 | Build records at promotion (P1-F5-S1), from the verdict file | The real approver is known then | Nothing usable ships now. The promotion job would be writing analysis claims, which blurs P.14's split between analysis and promotion. |

## Design

### What a "file" is

The job judges items: a file, an image, or an OpenShift archive set. Each record is about one thing stored in quarantine, keyed by the SHA-256 of its bytes.

| Item kind | Records | Key (`subject.sha256`) |
|---|---|---|
| `file` (raw file, RPM, repo metadata, checksum file, feed) | One | The file's SHA-256, from `SHA256SUMS` |
| `image` | One per stored platform manifest | The manifest digest's hex, from `index.json` |
| `ocp` | One per archive file | That archive file's SHA-256 |

An OpenShift archive set is checked as a whole, so each archive's record carries the whole item's checks and lists its sibling files in `subject.set`. *(Claude's call: "one record per file" read literally, and promotion of OpenShift content, P1-F5-S2, still sees the set.)*

The map check (`drop_map.read_drop`) gets stricter, with `BAD_MAP` for each of these:

- an image entry in `index.json` that lists no digest;
- a digest that isn't `sha256:<64 hex>`;
- a `platform` that is missing or doesn't match the acquisition record's pattern, `^[a-z0-9]+/[a-z0-9]+(/[a-z0-9]+)?$`;
- one digest listed twice in the same image entry;
- an `ocp` record whose folder holds no archive file.

The intake writes `index.json`, so any of these means a bug or tampering. *(Claude's call: every record then has a real hash and a valid platform. A bad map fails the drop once, with a verdict, instead of faulting the job every hour.)*

Evidence files (keys, signatures, index manifests) aren't items, so they get no record. They support an item's checks, which the item's record shows.

A drop whose map check fails gets its verdict file, as today, and no per-file records. None of its files can be promoted. *(Claude's call: there is no per-file judgement to record.)*

### The record

One JSON object, written with sorted keys and two-space indents, as the verdict file is. Fields:

- `schema_version`: `1`.
- `subject`: what the record is about.
  - `kind`: `file`, `image` or `ocp-archive`.
  - `sha256`: the 64-hex key.
  - `drop_path`: the file's path in the drop. For an image, the image's path.
  - `item_path`: the item's path. It differs from `drop_path` only for an archive, where it is the archive set's folder.
  - `platform`: images only, from `index.json`.
  - `set`: archives only, every archive file in the item, as `{path, sha256}`.
- `drop`: the drop name.
- `record_path`: the DMZ acquisition record's path in the drop, or `null`.
- `product_id`: the product the DMZ record names, or `null`. It is kept only when it fits the catalog's id pattern. *(Claude's call: no catalog id can break that pattern, so nothing is lost. A long or odd DMZ label then can't fail schema checks and fault the job every hour.)*
  - **Reconciled with S3 (#86), 2026-11-26:** once S3 has landed, `product_id` comes from the item's `catalog_match` (the product the reviewed catalog matched), not from the DMZ record's label. The DMZ's word is never trusted, and S3 already resolves the product. Before S3 lands, the DMZ label rule above applies. Whichever of S3 and S4 merges second wires this up. *(Claude's call, from S3's design.)*
- `catalog_commit`: the 40-hex commit of the catalog the item was checked against.
- `checks`: the item's checks, exactly as in the verdict file: `name`, `result`, `code`, `detail`.
- `verdict` and `code`: the item's, as in the verdict file.
- `notes`: the item's notes.
- `tools`: every tool version the run recorded. `tools_image`: the job image with its digest.
- `vetted_at`: UTC, ending in `Z`.
- `pipeline`: the vetting run.
  - `project` (`CI_PROJECT_PATH`), `id` (`CI_PIPELINE_ID`), `url` (`CI_PIPELINE_URL`), `job_id` (`CI_JOB_ID`).
  - `source` (`CI_PIPELINE_SOURCE`): `schedule` or `web`.
  - `started_by`: `login` (`GITLAB_USER_LOGIN`) and `id` (`GITLAB_USER_ID`).
- `approval`: absent. Only P1-F5-S1 writes it (below).

The record copies the drop's whole `tools` list, not just the tools its checks used. *(Claude's call: the list is short, and mapping checks to tools would be new code that could be wrong.)*

`started_by` keeps the login and numeric id, not the display name. *(Claude's call: enough to name the account, with less personal data in a long-lived record.)*

### The approver

AC1 asks for "the person who ran or approved the pipeline". Today the only source is GitLab's own pipeline variables:

- A pipeline started with **Run pipeline** (for example `VET_AGAIN`) has `source: web`. `started_by` is the person who clicked.
- A scheduled pipeline has `source: schedule`. `started_by` is the schedule's owner. `vetting_job.yml` makes the schedule with the admin token, so the owner is probably `root`. The live task checks this.

GitLab sets these values, not the job's input, and no DMZ text reaches them. *(Claude's call: record exactly what GitLab says, labelled by `source`. Taking ownership of the schedule as a named person would make every record name them, which reads as approval that never happened.)*

The approval that matters is promotion's: a person runs the manual promotion job in a protected environment (P1-F5-S1 AC5). The schema defines an optional `approval` block for it now:

- `approved_by`: `login` and `id`;
- `approved_at`;
- `pipeline`: `project`, `id`, `url`, `job_id`;
- `environment`: the protected environment's name.

The vetting job never writes `approval`, and a unit test proves it. *(Claude's call: the approver then has one defined place, and P1-F5-S1 doesn't need a schema change.)*

### Layout and index

Records go on the `vetting` branch of `supply-chain/bundles`, next to `vetting/<drop>.json`:

```
vetting/<drop>.json                                  the drop's verdict file (as today)
records/sha256/<xx>/<hex>/<drop>/<path-hash>.json    one record per stored file
```

- `<hex>` is the subject's SHA-256. Listing `records/sha256/<xx>/<hex>/` shows every time that file was vetted, in any drop. That is the index (AC2). *(Claude's call: the path is the index, so there is no separate index file to keep in step.)*
- `<xx>` is the first two hex digits of `<hex>`. It must match: the job's path allow-list refuses a record whose `<xx>` is not the start of `<hex>`. To find a file by its hash, take its first two digits and list `records/sha256/ab/abcdef.../`. *(Joe, 2026-11-27: a two-level split, so no folder holds many thousands of entries. The schema holds no path, so it did not change.)*
- `<drop>` keeps a resent file's records apart from the first drop's.
- `<path-hash>` is the first 16 hex of the SHA-256 of `drop_path`. Two files in one drop can have the same bytes (two checksum files, or one RPM in two folders). Each gets its own record. *(Claude's call: a name made only from hashes, the same for every record, rather than a suffix only on clashes.)*
- **A re-vet replaces the drop's records.** Before it writes a drop's records, the job lists the drop's records from git's index (`records/sha256/*/*/<drop>/*`) and stages their deletion, whether or not the files are checked out. The new verdict file, the new records and the deletions go in one commit. Git keeps the old versions. *(Claude's call: then the folder for a hash never shows a record that a later vetting of the same drop replaced. For example, a re-run that now fails the map check leaves no `passed` record behind.)* This deletes only files the job wrote, on the branch it already writes, so it is no new right under P.14.
- **A failed local write puts the clone back.** `GitBranch.restore()` runs `git reset --hard` and `git clean -fd` in the clone, in place of today's single-file `discard`. The reset also clears the staged deletions. *(Claude's call: on a re-vet the files are already tracked, so unlinking one would commit a deletion next time.)*

The verdict file gains two fields per item. Both are optional, so its `schema` stays `1`:

- `subjects`: the item's stored files, as `{kind, sha256, drop_path}`, plus `platform` for images.
- `records`: the paths of the item's records.

### The schema

`catalog/schema/vetting-record.schema.json`, Draft 2020-12, beside the other three. *(Claude's call: the catalog folder holds every record contract, and the DMZ already validates its records from there.)* Its rules:

- `additionalProperties: false` at every level. So a `signature` field can't be added quietly; P2-F3 signs by a detached envelope (below).
- `sha256` is `^[0-9a-f]{64}$`; `catalog_commit` is `^[0-9a-f]{40}$`; `vetted_at` and `approved_at` end in `Z`.
- `kind` is one of three. `platform` is required for `image` and refused otherwise; its pattern is the acquisition record's. `set` is required for `ocp-archive` and refused otherwise, with at least one file.
- `checks` has at least one item. A check's `result` is `passed`, `failed` or `not-checkable`. A `passed` check has a `null` code, and the others have a code like `^[A-Z][A-Z0-9_]*$`.
- `verdict` is `passed`, `rejected` or `not-checkable`, with the same code rule.
- `tools` has at least one item. `tools_image` ends in `@sha256:<64 hex>`.
- `pipeline.id`, `pipeline.job_id` and `started_by.id` are integers of 1 or more. `pipeline.url` starts with `https://`.
- `product_id` is `null` or matches the catalog id pattern.

### Where records are validated

- **The vetting job,** before it writes anything. It loads the schema once per run from the catalog clone (`catalog/schema/vetting-record.schema.json`), next to the entries. A missing or unreadable schema is `ERROR CATALOG` and stops the run. A dry run builds and validates the records too.
- **A record that fails the schema** is the job's own bug, because every DMZ value that reaches a record is checked or dropped first. It is `ERROR BUG <drop> RecordInvalid`. Nothing is written for that drop, not even its verdict file, so it is tried again next run, and the run goes on. *(Claude's call: the same rule as every other `ERROR BUG` today. A verdict file with no records would look finished to promotion and S5.)*
- **The catalog's tests** (`catalog/tools/tests/`), which also run in GitHub CI: good and bad examples of each kind.
- **The vetting project's unit tests** need the schema too, but in GitLab the catalog isn't beside them. They use a test copy, `lab/seed/vetting/tests/fixtures/vetting-record.schema.json`. A catalog test fails if that copy differs from `catalog/schema/`. *(Claude's call: the MR pipeline that gates the deploy still checks real records against the real schema. The drift test runs in GitHub CI and in the catalog suite.)*
- **P1-F5-S1,** when it reads a record to promote a file (handed over below).

*(Claude's call: the job reads the one schema in the reviewed catalog, as the DMZ does. A copy the job itself used would deploy more simply but could drift; the test copy is checked for drift.)*

### What one run does now

Steps 1 to 4 are S1's, unchanged, plus S2's and S3's checks.

5. The job reads the run's pipeline facts from GitLab's variables. They join the list of variables that must be set, so a missing one is `ERROR BAD_CONFIG` before anything is checked.
6. For each vetted drop, it builds one record per subject of every item and validates each.
7. It deletes the drop's old records, writes the verdict file and every new record, then commits and pushes them together. A failed local write restores the clone, so nothing half-done reaches the next commit.
8. The log keeps the `OK` line exactly. A new line follows it: `RECORDS <drop> <n>`. The dry run prints `PLAN <drop> - records <n>` for each drop. `SUMMARY` lines don't change.

The commit message becomes `vetting: <drop> <counts>, <n> records`.

### Sibling stories (the interface assumed)

Default order: S2, then S3, then S4. S4 needs nothing new from them if they keep to this:

- **A sibling's result is a `Check`** in the item's list, with the same four fields. S2's malware scan and S3's catalog match each add one or more. `combine()` still decides the verdict.
- **Versions go in the drop's `tools` list** as `{name, version}`. S2's ClamAV database version is one such entry, for example `{"name": "clamav-db", "version": "daily-27845"}`.
- **Anything else** a sibling wants in the record, such as a database build date, needs a field in the record schema and in `records.build`. If S2 or S3 has added such a field to the verdict item by the time S4 is built, the builder carries it into the record and the schema. The plan's first task checks this.
- **S3 may turn `NOT_IN_CATALOG` into `rejected`.** The record doesn't care; it copies the verdict.
- **S5** stores its per-drop SBOM page "with the vetting record". S5 adds an optional `reports` field (`{kind, path, sha256}`) to the record schema. S4 leaves it out.
- **S9** changes `check_rpm.py` only. Its records keep the same shape.

### What P1-F5-S1 takes over

The plan's last task writes these into P1-F5-S1's story note, so they are part of its acceptance criteria:

1. For each file it promotes, read its record from `records/sha256/<xx>/<hex>/<drop>/` on the `vetting` branch, at the commit it shows the approver. Check the record against the catalog's schema. Promote only a `passed` record whose `subject.sha256` is the file's hash.
2. Add `approval` from the promotion job's own GitLab variables, and validate again.
3. Store the record beside the file in the approved store. For a raw file or an RPM, that is `<file's approved path>.vetting.json` in `approved-raw`. For an image or an archive, which has no folder of its own, it is `approved-raw` at `vetting/sha256/<hex>.json`. P1-F5-S1 makes the final call.
4. Index the approved copy in `bundles`: hash to approved path and record path.

### Signing later (P2-F3)

Phase 1 records are unsigned plain JSON. P2-F3 signs the approved copy with the HSM-held promotion key, as a detached envelope beside it (for example `<record>.sig`, or an in-toto statement whose subject is the file's hash). The record's bytes then never change. *(Claude's call: the schema refuses unknown fields, and a detached signature keeps the JSON a reader already trusts.)*

## Acceptance criteria (for this story)

1. **Unit:** every item kind gives the right records: one for a file, one per platform for an image, one per archive for an OpenShift set. Every record validates against the schema.
2. **Unit:** the records copy the item's checks, verdict and code exactly, and carry the run's tools, catalog commit and pipeline facts.
3. **Unit:** the vetting job never writes `approval`. A record with an unknown field, such as `signature`, fails the schema.
4. **Unit:** two files with the same bytes in one drop get two records. A `product_id` that doesn't fit the id pattern is recorded as `null`, and the job doesn't fault.
5. **Unit:** a drop whose map check fails writes its verdict file and no records. A failed write leaves no record behind. The `OK` and `SUMMARY` lines are unchanged.
6. **Unit:** a re-vet that now fails the map check removes that drop's old records in the same commit. Records of the same hash from other drops stay.
7. **Unit:** each new `BAD_MAP` case in the map check (no digest, bad digest, bad platform, a digest twice, an empty archive folder) fails the drop.
8. **Live:** a real drop is vetted by the deployed job. Each item's records are on the `vetting` branch, listed under the file's hash, and they name the pipeline, its source and `started_by`.
9. **Live:** `VET_AGAIN` on that drop, run by hand, writes records with `source: web` and the person's login.
10. **Live:** the negative test from S1 (a raw file with the wrong hash) gives a record with verdict `rejected` and code `HASH_MISMATCH`.
11. **Screenshots:** one to three, with no secrets visible: a record in the GitLab file view, and the `records/sha256/<xx>/<hex>/` folder as the index.

## Settled after the builder check (Claude's calls)

A builder read this design cold. These are its points and how each was settled. All are written into the sections above.

1. **A re-vet leaves stale records.** Fixed: a re-vet deletes the drop's old records in the same commit, and a failed write restores the whole clone ("Layout and index").
2. **Where unit tests find the schema.** A test copy in the vetting project, with a drift test in the catalog suite ("Where records are validated").
3. **A missing or odd `platform`, or a digest listed twice.** Both are `BAD_MAP` in the map check, so they can't wedge the job ("What a file is").
4. **Does `RecordInvalid` write the verdict file?** No. It is an `ERROR BUG` like any other, and the drop is tried again ("Where records are validated").
5. **An image with no digest, or an archive folder with no files.** Both are `BAD_MAP`, so every item has at least one record ("What a file is").

## Risks

- **The `vetting` branch grows.** Every hourly run clones it with `--depth 1`, and every record is checked out. An rpm drop of 136 files adds about 0.4 MB. A whole-repo snapshot (S9) adds about 3 MB once. With weekly production runs (P.16) this is small. If it grows, the job can clone with a sparse checkout of `vetting/` only. The live task measures the clone time and size before and after.
- **Deploy order.** The schema travels inward through the catalog import, which needs a catalog drop and an import MR Joe merges. If the vetting MR merges first, every run stops with `ERROR CATALOG` until it does. The plan merges the vetting MR only after the schema is on vet-git01's `catalog` main.
- **`root` as `started_by`.** An auditor may read it as "an administrator approved this". The `source: schedule` label and the empty `approval` block say otherwise. The as-built page says so plainly.
- **Siblings change the item shape.** If S2 or S3 adds new fields, the record schema needs them. The plan's first task re-reads the merged code.
- **The image rebuild.** Adding `python3-jsonschema` moves `vet-tools`' digest. S2 and S5 also change that image. Whichever is built last takes the others' changes; the plan rebuilds from the merged Containerfile.

## Left to the builder

- Module layout inside `lab/seed/vetting/bin/` (a new `records.py` is expected).
- Test fixtures, and the exact wording of the new `detail` and error texts.
- How the job keeps one `jsonschema` validator for the run.
- The exact `python3-jsonschema` package set the distro pulls in.
