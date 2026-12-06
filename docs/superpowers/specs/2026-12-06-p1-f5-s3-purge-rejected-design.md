# P1-F5-S3: delete rejected and refused items from quarantine

Issue [#239](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/239). Decided by Joe on 2026-12-06.

## The problem

A file or image that vetting rejects stays in quarantine for good. So does an item an approver refuses. The vetting job can only read quarantine, and no other job removes these copies.

In the lab that is small. In production it is storage growth with no limit. One rejected OpenShift archive is about 5 GB.

## The rule

The promotion job's hourly `auto` run gets a last step, the **purge**. It deletes a quarantine copy when all of these hold:

1. **Every record of those bytes is dead.** A record is dead when its verdict is `rejected`, its decision is `blocked`, or a refusal covers it. A hash with any other record is kept. That covers a record that could still promote, and one that waits for a person.
   - **A record with no decision is not dead.** Nobody ruled on it, so its bytes stay. The lab holds about 1,100 such records from before the policy step existed. Most of them passed. The first dry run listed them for removal, and the rule was narrowed that day. A re-vet (`VET_AGAIN`) gives them a decision.
2. **The newest dead decision is old enough.** The age runs from the record's `vetted_at`, or from the refusal's `refused_at` when there is one. The copy goes once the newest of these is older than the window.
3. **No unvetted drop lists the copy.** This is the check promotion already makes before it deletes (`qrefs.needed_by`).
4. **The bytes are not in the approved store.** An approved hash has an index entry. Promotion owns that case.

The window is `PROMOTE_REJECTED_DAYS`, a whole number of days. The default is 30. It sits in the project's `.gitlab-ci.yml`, as `INTAKE_REJECTED_DAYS` does for the intake job.

```mermaid
flowchart TD
  R["A hash with records<br/>on the vetting branch"] --> A{"In the approved<br/>index?"}
  A -->|yes| SKIP1["Leave it<br/>promotion owns it"]
  A -->|no| D{"Every record rejected,<br/>blocked or refused?"}
  D -->|no| SKIP2["Leave it<br/>it may still move,<br/>or nobody ruled on it"]
  D -->|yes| W{"Newest decision<br/>older than the window?"}
  W -->|no| SKIP3["Leave it<br/>still in the review window"]
  W -->|yes| Q{"A copy left<br/>in quarantine?"}
  Q -->|no| SKIP4["Nothing to do"]
  Q -->|yes| N{"Needed by an<br/>unvetted drop?"}
  N -->|yes| KEEP["KEEP"]
  N -->|no| REC["Write and push<br/>the removal record"]
  REC --> DEL["Delete the copy<br/>PURGED"]
```

## The removal record

The record is written and pushed **before** the delete. A failed push then leaves the bytes, never a delete with no record. The intake job orders its own removal the same way.

It goes in the promotions index, beside the refusals:

`removed/sha256/<first two hex>/<hash>.json`

```json
{
  "schema_version": 1,
  "sha256": "<hash>",
  "kind": "file",
  "removed_at": "2026-12-06T18:00:00Z",
  "window_days": 30,
  "newest_decision_at": "2026-11-01T10:00:00Z",
  "records": [
    {"drop": "drop-20261101-5-raw", "record_path": "records/sha256/…", "record_sha256": "<hash>",
     "why": "rejected", "code": "HASH_MISMATCH"}
  ],
  "pipeline": {}
}
```

`why` is `rejected`, `blocked` or `refused`. `window_days` is the window the run used, so an early purge shows in the record. `pipeline` is the run block the other index entries carry.

A second run that finds the record and a copy still there deletes the copy and writes nothing new. That is the crash case: the push worked and the delete did not.

## What it does not touch

- **Waiting items.** An item that waits for a person is live. The waiting list is how a person finds it.
- **Each drop's own small files** (`drops/<drop>/index.json` and `evidence/`). Vetting and re-vetting read them. They are a few kilobytes per drop.
- **Records.** Every vetting record, refusal and issue stays. Only bytes go.
- **Drops rejected at intake.** The intake job already deletes those after `INTAKE_REJECTED_DAYS`.

## Re-vetting after a purge

`VET_AGAIN` on a drop whose rejected file was purged can't read that file. The fix is a re-send of the drop from the DMZ, which loads the bytes again. The runbook says so.

## Lines and codes

| Line | Meaning |
|---|---|
| `PURGED <hex12> <kind> removed from quarantine after <n> days (<why>)` | The record is pushed and the copy is deleted. |
| `KEEP <hex12> needed by <drop>` | An unvetted drop lists the copy. This is promotion's own line. |
| `PLAN <hex12> would remove <kind> …` | A dry run (`VET_DRY_RUN=true`). Nothing is written. |
| `BAD_CONFIG - PROMOTE_REJECTED_DAYS …` | The value is not a whole number from 0 to 3650. The run stops before any move. |

A purge fault is an item fault. It is logged as `FAULT`, the job ends red, and the other items go on.

## Who can do it

Only the promotion job. It already holds the one account that can delete from quarantine. The vetting job's account stays read-only.

A person who can run the pipeline can set `PROMOTE_REJECTED_DAYS` lower for one run. That is the same trust the intake job gives `INTAKE_REJECTED_DAYS`. The removal record names the window used and the pipeline that ran.

## Proof

- Unit tests for the rule, the window edge, each keep case, the crash case, images and a dry run.
- A live check in the lab: a rejected file older than a short test window is removed and its record is pushed. A newer one stays. A second run does nothing.

## In production

Nothing changes in shape. Set the window to suit the incident process. Disk space returns when Nexus runs its own cleanup and compact tasks, as it does after a promotion.
