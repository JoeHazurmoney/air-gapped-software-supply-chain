# intake

This project is the intake job (P1-F3-S2). It runs in the vetting enclave on vet-git01.
It checks each sealed drop that the DMZ sent to Nexus, loads it into quarantine, and records the result.

## What the job does

Every hour it looks at `intake-raw` in Nexus. For each top-level name it decides one action.

- A sealed drop is checked against its `SHA256SUMS`. If every check passes, the files go to quarantine and the drop is `loaded`.
- A drop that fails a check is `rejected`. A failed check is a verdict, not an error.
- A drop with parts but no `SHA256SUMS` is unsealed. It waits. When it is old enough, it becomes `expired-unsealed` (see below).
- Anything else in `intake-raw` is a `stray`. It is recorded, then removed when it is old enough.

A drop's record is pushed to the ledger first. The intake copy is deleted after that.
If the push fails, the drop stays and the next run tries again.

A fault such as a Nexus 5xx, a timeout or a failed git push is not a verdict. The job fails and writes no record.

A fault while checking one drop does not block the others. The job prints the error, writes no record for that drop, goes on to the next, and exits 1 at the end. A ledger fault (a failed git push) stops the run at once, so a record that was not pushed is never followed by a delete.

## The catalog import job

A second job, `catalog-import` (P1-F1-S5), runs after `intake-drop` in the same pipeline, on the same locked runner. It shares `resource_group: intake`, so the two never write the `drops` branch at once. It runs even if `intake-drop` failed, so one bad drop doesn't hold the import back.

The DMZ sends its catalog as a drop of its own, `drop-<yyyymmdd>-<n>-catalog`. It holds one git bundle and one record. `intake-drop` loads it like any drop. `catalog-import` then turns the newest loaded one into a merge request on vet-git01's `supply-chain/catalog`. A person reviews and merges it. Nothing counts until then. These drops aren't vetted. The MR is their review.

One run:

1. It lists the `loaded` `-catalog` drops that have no `imports/<drop>.json`.
2. For the newest, it checks the drop and the bundle's sha256 against the index, runs `git bundle verify`, and fetches the bundle into a scratch clone.
3. It reads the baseline, the file `.dmz-import` at the root of vet's catalog `main`. The new commit must descend from it. A missing file means a first import. Any merge method keeps the file, even a squash, which drops commit trailers. The trailers are for readers and are never trusted.
4. It puts the bundle's `catalog/` on a branch `dmz/<commit12>` from `main`, and writes `.dmz-import` in the same commit. Nothing from the DMZ is checked out to disk. Only the index changes.
5. If nothing differs, it records `no-change`. Otherwise it pushes the branch and opens the MR. The first import may change only `.dmz-import`.
6. It closes an older bot MR only if that MR's commit is an ancestor of the new one. Otherwise the older MR stays open, and the new MR's description names it.
7. Older unimported catalog drops get a `superseded` record. After a refusal they don't, and stay pending.

### Its records

`imports/<drop>.json` on the `drops` branch of `supply-chain/bundles`, beside `drops/` and `strays/`. Fields:

- `status`: `mr-opened`, `no-change`, `refused` or `superseded`.
- `dmz_commit`, `bundle_sha256`, `last_imported` (the baseline it checked against, empty on a first import) and `first_import`.
- `branch` and `mr` (`iid` and `url`) when an MR was opened.
- `reason`: for `refused`, a `code` and a `message`. `superseded_by` names the newer drop.
- `handled_at` and `pipeline_url`.

A faulted run writes no record, so the next run tries again.

### Its codes and exit codes

A verdict is a refusal. The job records it and exits **2**. It allows exit 2, so the pipeline shows "passed with warnings". Any other fault exits **1** and the job is red. A run with nothing to do exits 0.

| Code | Why the drop was refused |
|---|---|
| `REFUSED_NOT_DESCENDANT` | The commit isn't a descendant of the baseline. |
| `REFUSED_BAD_BASELINE` | `.dmz-import` isn't exactly one 40-digit commit id and a newline. The job fails closed. |
| `REFUSED_HASH` | The bundle's sha256 isn't the record's digest, or its stored path doesn't match it. |
| `REFUSED_BAD_BUNDLE` | `git bundle verify` failed, the history isn't complete, or git can't fetch the bundle. |
| `REFUSED_BUNDLE_HEAD` | The bundle's only head isn't `refs/heads/main` at the record's commit. |
| `REFUSED_NO_CATALOG` | The commit has no `catalog/` folder. |
| `REFUSED_BAD_DROP` | The drop doesn't hold exactly one catalog record and one bundle, or `SHA256SUMS` or `index.json` can't be read, or `index.json` doesn't list the bundle. |
| `REFUSED_BAD_RECORD` | The record isn't JSON, doesn't match `SHA256SUMS`, or has wrong fields. |

Faults print `ERROR NEXUS`, `ERROR GITLAB`, `ERROR GIT` or `ERROR IO`, then `SUMMARY stopped, no record written`. Setting problems print `ERROR BAD_CONFIG`.

**After any refusal, the DMZ must send the catalog again.** Its ledger already counts that tree as sent. Fix the cause, then run the DMZ `acquire` pipeline with `RESEND=dmz-catalog`. The steps are in `catalog/CHANGING.md`, step 8.

### Log lines

- `OK <drop> mr-opened !<n> <url>`, `OK <drop> no-change`, `OK <drop> refused REFUSED_<CODE>` and `OK <drop> superseded by <newer drop>`.
- `NOTHING TO IMPORT`, and `PLAN import <drop>` in report-only mode (`INTAKE_DRY_RUN`).

### Its token and variables

The job uses the project access token `catalog-import-bot` on vet's catalog: role Developer, scopes `api` and `write_repository`. It can push `dmz/*` branches and open and close its own MRs. It can't merge to `main`, so a person always does. The variables are `CATALOG_URL`, `CATALOG_PROJECT` and `CATALOG_TOKEN` (protected, and the token is masked). `intake_job.yml` sets them. GitLab's own `CI_API_V4_URL` is the API base.

On a `dmz/*` branch, the catalog's CI runs `main`'s `catalog/tools` against the branch's entries. The DMZ's own tools never run before a person has reviewed them.

## The two times

You can change both. They are pipeline variables, and the defaults are in `.gitlab-ci.yml`.

| Variable | Default | Starts counting at |
|---|---|---|
| `INTAKE_UNSEALED_HOURS` | 24 | the newest file of the drop |
| `INTAKE_REJECTED_DAYS` | 7 | the record's `handled_at` |

### Unsealed drops: 24 hours

An unsealed drop is one where a DMZ pipeline failed partway.

- A healthy pipeline seals within minutes. About 3 minutes in the lab.
- The slow case is a person. A failed job may be retried by hand, and 24 hours lets an overnight failure be finished in the morning.
- The clock starts at the newest file, so a pipeline that is still uploading is never cut off.
- Cutting off early is safe. If a seal arrives later, the job rejects that drop. Nothing partial is loaded. The fix is a new DMZ pipeline.
- Not longer: the DMZ can't delete anything, and the intake has no rate limit. A broken DMZ could keep adding partial drops of up to about 5 GiB each. A short window bounds the pile.

### Rejected drops: 7 days

A reject means tampering, a swapped transfer or a bug in the acquire pipeline. A person needs to look at the bytes.

- 7 days covers a weekend plus five working days. Someone can still inspect a drop that was rejected on a Friday night.
- The record keeps why it was rejected. The evidence outlives the bytes.
- The disk stays bounded. One reject a day holds about 37 GiB at most.
- The clock starts when the job rejects the drop, not when the files arrived.
- If someone needs longer, a Nexus admin copies the drop out, or a run sets `INTAKE_REJECTED_DAYS` higher.
- In production, keep rejects longer under the incident process. Move them to evidence storage instead of deleting them.

## Running it

The schedule `intake-drop` runs at minute 17 of every hour (UTC), on `main`. Its pipelines appear at about :23.

To run it by hand, open CI/CD, Pipelines, Run pipeline, pick `main`, and start it.
It must be `main`, because only protected branches reach the intake runner.
To change a time for one run, add the variable in that form.

## Report-only mode

Set `INTAKE_DRY_RUN` to `true` when you run the pipeline. The job reads Nexus and the ledger and prints what it would do.
It loads nothing, writes no record and deletes nothing. Use it first when you change a time.

## Reject reasons

A rejected drop's record lists one reason with a code. The codes:

- `BAD_SUMS_LINE`, `EMPTY_SUMS`, `DUPLICATE_LISTED`, `BAD_PATH`: `SHA256SUMS` is malformed. `BAD_PATH` also covers a path that is a file and a folder at once.
- `DUPLICATE_ASSET`, `MISSING_FILE`, `HASH_MISMATCH`, `UNLISTED_FILE`: the files in Nexus do not match `SHA256SUMS`.
- `ARRIVED_AFTER_SEAL`: a file arrived after `SHA256SUMS`.
- `WRONG_SOURCE`: an upload was accepted from an address not in `INTAKE_SOURCES`.
- `UNLOGGED_UPLOAD`: a file, or `SHA256SUMS`, has no accepted upload in the gateway log. Without the log, the job cannot say who sent it. A refused retry (409) beside the accepted upload is fine.
- `NO_GATEWAY_LOG`: the seal is old and the log never showed its upload.
- `CHANGED_DURING_CHECK`: the drop changed while the job read it.
- `BAD_LAYOUT`, `NO_DROP_PATH`, `DROP_PATH_MISSING`, `UNCOVERED_FILE`, `DOUBLY_COVERED_FILE`: the records do not cover the content one to one.
- `EVIDENCE_MISMATCH`, `EVIDENCE_TOO_LARGE`: a drop's `evidence/` files must each have one `evidence` record. The record names the file's role, product, digest and size, and all must match. An oci evidence folder is `<product>--<16 hex>` and must belong to an image record of that product in the drop. Only an evidence record may point into `evidence/`. An evidence file over 1 MiB is refused with `EVIDENCE_TOO_LARGE`.
- `ARCHIVES_MISSING`, `ARCHIVE_MISSING`, `ARCHIVE_UNLISTED`, `ARCHIVE_MISMATCH`: an `ocp` record must name its tar files in `archives` (name, sha256, size_bytes). The files under its `drop_path` must be exactly those. `ARCHIVES_MISSING`: the record has no usable list. `ARCHIVE_MISSING`: a named file is not in the drop. `ARCHIVE_UNLISTED`: a file is in the folder but not named. `ARCHIVE_MISMATCH`: a file's hash or size differs. The hash compared is the one from `SHA256SUMS`, which was already checked against the file. Update the acquire project first, or the intake rejects `ocp` drops that lack `archives`.
- `IMAGE_INCOMPLETE`: an image folder lacks a layout file or a blob its manifests name, or a manifest has no ref name. This is checked before anything is loaded.
- `BAD_IMAGE_RECORD`, `IMAGE_PUSH_MISMATCH`: an image record has no usable `product_id`, or the pushed manifest's digest differs from the drop's.

### Extra digests (P2-F9-S1, #251)

A record may carry `digests` (`sha384`, `sha512`) beside its SHA-256. The job reads the records before the full check and builds a map of drop path to digests. It then hashes each file once, for SHA-256 and the extras together, so a large drop is not read twice. It never reads the catalog's `digests.yaml`: it checks whatever a record carries, so turning the setting off strands nothing. `DIGEST_UNSUPPORTED` means a record's `digests` value is bad. `DIGEST_MISMATCH` means an extra digest differs from the file, or a record carries digests for a path that `SHA256SUMS` does not list. A tampered record still gets `HASH_MISMATCH` first. `digests.py` is a byte-for-byte copy of `catalog/tools/digests.py`.

## Reading the ledger

The ledger is the `drops` branch of `supply-chain/bundles`. The branch is protected with push level Developer, so any Developer or Maintainer can push to it. The intake bot is one of them. The git history shows who pushed each record.

- `drops/<drop name>.json` is the record of a handled drop.
- `strays/<name>-<time>.json` is the record of a swept stray item.

Each record is a JSON file. The fields to read first:

- `status`: `loaded`, `rejected`, `expired-unsealed` or `stray`.
- `handled_at`: when the job handled it. The 7-day clock starts here.
- `reasons`: why a drop was rejected. Each reason has a code, a message, the paths, and the listed and actual hashes.
- `sources`: the DMZ source addresses and how many uploads each made. `refused` counts the refused requests.
- `file_count`, `total_size`, `sums_sha256`: what the drop held, and the hash of its `SHA256SUMS`.
- `pipeline_url`, `tools_image`: which job run and which image wrote the record.
- `intake_removed_at`: when the intake copy was deleted. Empty means it is still in `intake-raw`.

## Tests

The job runs its unit tests first, on its own locked runner. If they fail, it stops before it touches Nexus.
Merge request pipelines run the same tests on the shared podman runner, and nothing else.
The tests do not run there on `main`. GitLab gives every protected variable, such as the Nexus password and the bot token, to any job on a protected branch. The shared runner is not locked, so only the intake runner may run jobs on `main`.

## Reading a job log

- `OK <name> <status>` is one action done. The `catalog-import` job's lines are listed above.
- `ERROR <CODE> <name> <text>` is a failure. `<CODE>` is `NEXUS`, `LEDGER` or `NO_SPACE`. A fault while checking a drop goes on to the next drop. Any other fault stops the run. Either way the job exits 1.
- `ERROR BAD_CONFIG <text>` has no name. It is a setting problem (for example, no `INTAKE_SOURCES`), and nothing is read or written.
- `WARN NO_LOG_YET <name> ...` means a drop was sealed over an hour ago and the gateway log still shows nothing for it. The logger may be down.
- `SUMMARY ...` is the last line.

## Setup

The GitLab side is made by `lab/playbooks/intake_job.yml` in the repo. In the lab, run these in order:

1. `gitlab.yml --limit vet-git01` makes this project.
2. `intake_job.yml` makes the runner, the `drops` branch, the two bot tokens (`intake-bot` and `catalog-import-bot`), the CI variables and the schedule.
3. `gitlab_seed.yml -e '{"gitlab_seed_update":["intake"]}' -e gitlab_seed_merge=true` puts these files here. For the catalog import, the vet catalog project also needs its seed update (`"catalog"`), because its CI file changed.

The CI variables (`NEXUS_URL`, `INTAKE_JOB_PASSWORD`, `BUNDLES_TOKEN` and the rest) are set by that playbook. Don't edit them in the UI.
