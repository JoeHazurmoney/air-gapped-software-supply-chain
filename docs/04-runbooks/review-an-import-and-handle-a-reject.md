# Review an import and handle a reject

This runbook is for an operator at the [intake](../06-reference/glossary.md#intake) step. Files cross into the enclave as [drops](../06-reference/glossary.md#drop). An hourly job checks each drop and writes a record. You read those records. You review the merge request (MR) that brings the catalog in. You also deal with a drop or an import that was refused.

Nothing here needs prior knowledge of the tools. Each step says what you are looking at before it says what to do.

**Scope:** Carries to production

**In the lab:** The enclave GitLab is vet-git01. The records live in the project `supply-chain/bundles`, and the catalog is `supply-chain/catalog`. The DMZ project that sends drops is `acquire` on dmz-git01. See [lab hosts](../06-reference/lab-hosts.md).

```mermaid
flowchart LR
  DMZ["DMZ acquire run<br/>sends drops"] --> N["Intake store<br/>(Nexus)"]
  N --> J["Intake job<br/>hourly, minute 17"]
  J -->|"checks pass"| Q["Quarantine<br/>status: loaded"]
  J -->|"a check fails"| X["Rejected<br/>status: rejected"]
  J --> L["Ledger record<br/>drops/NAME.json"]
  Q -->|"catalog drop"| C["Catalog import job<br/>opens an MR"]
  C --> P["You review the MR"]
  C -->|"a check fails"| R["Refused<br/>no MR"]
  X --> S["You: send it again"]
  R --> S
  S --> DMZ
```

## When to use it

Use it in three cases.

- A new import MR has opened on the enclave's catalog, and you must review it.
- A drop you expected has not loaded, and its record says `rejected`.
- A pipeline shows "passed with warnings" in the intake project. That means the catalog import was refused.

## Before you start

**What the records are.** The intake job runs every hour. It looks at each drop in the write-only intake store. A drop is a folder of files with a `SHA256SUMS` list that seals it. For each drop, the job writes one record to a ledger. The ledger is the `drops` branch of `supply-chain/bundles`. The record is a JSON file named `drops/<drop name>.json`.

**What the status means.** The first field to read is `status`.

- `loaded`: every check passed. The files are in [quarantine](../06-reference/glossary.md#quarantine). Vetting picks them up next.
- `rejected`: a check failed. The job loaded nothing. The `reasons` field says why.
- `expired-unsealed`: the drop never got its seal within 24 hours. A DMZ pipeline probably failed partway.
- `stray`: something in the store was not a drop. It is recorded and removed.

**A reject is not an error.** A failed check is a verdict, and it is written down. A real fault is different. A fault is a Nexus 5xx, a timeout or a failed git push. It turns the job red and writes no record, so the next hour's run tries again.

**How long a reject stays.** A rejected drop's files stay in the store for 7 days, so a person can look at them. The record outlives the files.

Also:

- You need to sign in to vet-git01 and open the `bundles` project.
- Running a pipeline is a change. In the lab, keep out of the quiet windows. See [Plan work around the quiet windows](plan-work-around-the-quiet-windows.md).

## 1. Find the record

1. In vet-git01, open `supply-chain/bundles` and switch to the `drops` branch.
2. Open `drops/<drop name>.json`. Drop names look like `drop-<yyyymmdd>-<n>-raw`. A catalog drop ends in `-catalog`.
3. Read `status`, `handled_at` and `reasons`. `sources` shows which DMZ addresses sent files. `pipeline_url` links to the job run that wrote the record.

A catalog import has its own record in `imports/<drop>.json` on the same branch. Its `status` is `mr-opened`, `no-change`, `refused` or `superseded`.

## 2. Review an import MR

The `catalog-import` job turns the newest loaded catalog drop into an MR on `supply-chain/catalog`. The branch is `dmz/<12 characters of the DMZ commit>`. Nothing counts until a person merges it. The job's token cannot merge.

1. Open the MR and read the description. It names the drop and the DMZ commit. It lists the DMZ commits since the last import.
2. If it says "first import, no ancestry check", read the whole diff once. If the two catalogs already match, the first import may change only `.dmz-import`. That file is the baseline that later imports are checked against.
3. Read the diff. An edit made only in the enclave shows as a removed line. That is on purpose. Keep it by putting it into the DMZ catalog first, or let it go.
4. Wait for the pipeline. The merge button stays off until it is green.
5. Merge it. Any merge method is safe. Do not edit `.dmz-import` by hand, except to recover.

If an older bot MR is still open, the new MR's description names it. Read it, then close it yourself.

For a new product, also check the points in [Add a product to the catalog](add-a-product-to-the-catalog.md), step 4. For a version move, see [Move a product to a new version](move-a-product-to-a-new-version.md).

## 3. Handle a rejected drop

A reject means a file did not match its seal. Causes include a swapped transfer, tampering or a bug in the DMZ pipeline. Read the `reasons` list. Each reason has a code and a message. The codes you will meet most often:

| Code | What it means |
|---|---|
| `HASH_MISMATCH` | A file's hash is not the one in `SHA256SUMS`. |
| `MISSING_FILE` | The seal lists a file that is not in the store. |
| `UNLISTED_FILE` | A file is in the store but not in the seal. |
| `ARRIVED_AFTER_SEAL` | A file arrived after the seal was written. |
| `WRONG_SOURCE` | An upload came from an address the job does not allow. |
| `UNLOGGED_UPLOAD` | A file has no accepted upload in the gateway log. The job cannot say who sent it. |

The [codes page](../06-reference/codes.md) lists all of them.

What to do:

1. Read `sources` and the reasons. A wrong source address or a hash mismatch needs a person to decide if it is a fault or an attack.
2. Send the content again. The DMZ ledger already counts the drop's pins as sent, so a plain re-run skips them. Run the DMZ `acquire` pipeline with `RESEND=<entry id>` for each entry in the drop. It makes a new drop under a higher number.
3. Wait for the next intake run, about :23, and open the new drop's record.

> **Not yet proven.** To inspect a rejected drop's bytes, the intake README says a Nexus admin copies them out within 7 days. No page shows the lab doing this. In production, keep rejects longer under your incident process and move them to evidence storage.

## 4. Handle a refused import

A refused import opens no MR. The job writes `refused` in `imports/<drop>.json` and exits with a warning. In the job log, find `OK <drop> refused REFUSED_<CODE>`.

| Code | What it means |
|---|---|
| `REFUSED_NOT_DESCENDANT` | The DMZ commit does not descend from the baseline. An older catalog may have crossed, or the DMZ history was rewritten. |
| `REFUSED_HASH` | The bundle's hash is not the record's digest. |
| `REFUSED_BAD_BUNDLE` | `git bundle verify` failed, or the history is not whole. |

The other `REFUSED_` codes are on the codes page. A person decides why each refusal happened.

> **Not yet proven.** The lab never ran a refused import. The check playbook, `catalog_import_checks.yml`, has not been run (see [page 03](../03-as-built/03-crossing-1-and-intake.md)). The intake README describes this recovery. After any refusal, the DMZ ledger counts that commit as sent. So the DMZ must send the catalog again. Fix the cause, then run the DMZ `acquire` pipeline with `RESEND=dmz-catalog`. For `REFUSED_NOT_DESCENDANT`, if the new catalog is right, set `.dmz-import` to its commit by MR. For the other two codes, look at the drop first.

## Check it worked

- A new drop's record says `loaded`, or the import MR is merged.
- For a catalog import, `imports/<drop>.json` says `mr-opened` and then the MR merges. The next import does not name an older open MR.
- Vetting then picks the loaded drop up. See [Read a vetting verdict](read-a-vetting-verdict.md).

## If something goes wrong

- **The job is red.** That is a fault, not a verdict. Read the `ERROR` line. It names `NEXUS`, `GITLAB`, `GIT` or `IO`. No record was written, so the next hour tries again.
- **No record for a drop you sent.** Wait until about :25. Then check the DMZ acquire run. A drop with parts but no `SHA256SUMS` waits, and after 24 hours it is recorded as `expired-unsealed`. The fix is a new DMZ pipeline.
- **A retried DMZ job fails.** Do not retry it. Start a new pipeline.
- **The same reject comes back.** Stop and ask. A repeat points at a cause in the DMZ, not at chance.
