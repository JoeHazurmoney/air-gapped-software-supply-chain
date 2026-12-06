# P1-F5-S3 plan: delete rejected and refused items from quarantine

Spec: [the design](../specs/2026-12-06-p1-f5-s3-purge-rejected-design.md). Issue [#239](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/239).

All code is in `lab/seed/vetting/`. Tests run in the `vet-tools` image on the PXE VM.

## Task 1: the rule, as pure functions

New module `bin/purge.py`. It reads nothing and calls no service.

- `dead_reason(record, refused)` gives `"refused"`, `"rejected"`, `"blocked"` or `None` for a live record.
- `decided_at(record, refusal)` gives the time the age runs from.
- `candidates(records, refusals, approved, now, window_days)` groups records by hash. It returns one candidate for each hash that passes rules 1, 2 and 4 of the spec.
- `removal_entry(candidate, now, window_days, run)` builds the removal record.
- `removal_path(hex64)` in `bin/promo_index.py`.

Tests in `tests/test_purge.py`: each reason, a live record that saves a hash, the window edge to the second, a refusal newer than the record, and a bad time.

## Task 2: the index accepts removal records

`bin/promo_git.py` lets the index hold `removed/sha256/<xx>/<hash>.json`, and nothing else new. Tests in `tests/test_promo_git.py`.

## Task 3: the purge step in the job

In `bin/promote.py`:

- `check_config` reads `PROMOTE_REJECTED_DAYS` (default 30, whole number, 0 to 3650). A bad value is `BAD_CONFIG`.
- `Job.run_purge()` runs last in `run_auto`, inside `guarded`. For each candidate: skip when no copy is left, apply the unvetted-drop check, write and push the removal record, then delete.
- It reuses `pm.delete_quarantine`, `pm.delete_raw` and `pm._delete_image`. It adds no second way to delete.
- A dry run prints `PLAN` and writes nothing.

Tests in `tests/test_promote.py`, class `PurgeTests`: a file, an RPM, an image with two platforms, an OpenShift archive, a refused item, each keep case, the crash case, a dry run, a bad setting, and "an `auto` run with nothing old changes nothing".

## Task 4: the setting and the docs in the seed

- `.gitlab-ci.yml`: `PROMOTE_REJECTED_DAYS: "30"` with its comment. `tests/test_ci.py` checks it.
- `lab/seed/vetting/README.md`: the new step and the two new lines.

## Task 5: deploy and prove in the lab

- Copy the lab to the PXE VM. Open the seed MR with `gitlab_seed.yml` and merge it.
- Add a `purge` tag to `lab/playbooks/promotion_checks.yml`. It runs the job with a short window and asserts the removal record, the missing copy and the kept copy.
- Capture the job log and the removal record as text.

## Task 6: the pages

- Design: `02-architecture.md` (lifecycle), `09-monitoring.md` (retention), `05-approval-and-findings.md` (what is built).
- As-built: `07-promote.md` (the step, the proof row), `04-vetting-recheck.md` ("Rejected files stay").
- Overview: `05-a-drop-through-nexus.md` (outcomes table).
- Reference: `codes.md` (`PURGED`), the promotion runbook (re-vet after a purge).
- Backlog: new story OS-F5-S10, its map row, the story counts, and OS-F5's acceptance.
- Vault: the story in `P1-F5 Promote`, the Kanban card, the implementation notes, and the spec and plan copies.

## Checks before the PR

`python docs/check_docs.py --inbound`, `python docs/03-as-built/check_pages.py`, `python docs/05-rebuild/check_guide.py`, and the vetting unit tests.
