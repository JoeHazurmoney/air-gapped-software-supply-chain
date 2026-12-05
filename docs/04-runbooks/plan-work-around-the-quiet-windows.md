# Plan work around the quiet windows

**Scope:** Mostly lab. The two hourly windows exist because the lab's hosts are small, but the nightly window carries to production.

This runbook is for anyone who schedules work on the lab's vetting hosts. It says when you may change things and when you may only read. It also shows how to spot a job that a window stopped. Other runbooks link here for the times, so this page lists all of them.

A [quiet window](../06-reference/glossary.md#quiet-window) is a time of day when nobody should change the lab. All times are UTC. The design is on [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).

## When to use it

Use it before you start any change, play, merge, check run or bundle build on vet-git01 or vet-store01. Use it too when you plan a long run, so it does not cross a window.

## Before you start

- Work in UTC. Check the clock on the host or on your PC, and convert it first.
- Know what you plan to do. A window bans changes and check runs. It does not ban reads.
- Know how long the job takes. A job that starts just before a window can run into it.

## The windows

| Window (UTC) | What runs then | Lab only? |
|---|---|---|
| :47 to :58, every hour | The hourly vetting job on vet-git01 | Mostly. It protects the host's small memory. |
| :17 to :30, every hour | The hourly intake job | Mostly. It keeps hand-run proof evidence apart from intake's own writes. |
| 01:40 to 02:35, every night | The nightly jobs and the Nexus upkeep | No. See "Why the nightly window is different". |
| :00 to :14, every hour | Nothing fixed | This is the only time a bundle build may start. |

A bundle build may not start from 01:10 to 01:14, and not from 02:00 to 02:14. The build's code refuses those starts. The media write has no such check.

The rest is the nightly pattern, so you can see why it is long. The DMZ's nightly acquire run starts at 02:00. The Nexus cleanup of unused images runs at 02:25. The compaction runs at 02:30.

## One hour, one night

```mermaid
gantt
  title One hour, in UTC
  dateFormat HH:mm
  axisFormat %M
  section Quiet, no changes
  Intake window :crit, 00:17, 13m
  Vetting window :crit, 00:47, 11m
  section Allowed
  A bundle build may start :done, 00:00, 15m
```

```mermaid
gantt
  title One night, in UTC
  dateFormat HH:mm
  axisFormat %H:%M
  section Quiet, no changes
  Nightly window :crit, 01:40, 55m
  section Jobs inside it
  DMZ acquire starts :milestone, 02:00, 0m
  Nexus image cleanup starts :milestone, 02:25, 0m
  Nexus compaction starts :milestone, 02:30, 0m
```

The sources give start times for the cleanup and the compaction, not how long they run.

The tables below say the same thing in words.

| Minutes of an hour | What you may do |
|---|---|
| :00 to :14 | Start a bundle build. Make other changes. |
| :15 to :16 | Make changes. Do not start a build. A build that starts now runs into the :47 window. |
| :17 to :30 | Read only. |
| :31 to :46 | Make changes. |
| :47 to :58 | Read only. |
| :59 | Make changes. |

| Time of night | What you may do |
|---|---|
| Before 01:40 | Make changes, outside the hourly windows. |
| 01:40 to 02:35 | Read only. |
| After 02:35 | Make changes, outside the hourly windows. |

## What a window bans and what it allows

A window bans changes, merges, installs, plays and check runs on the vetting hosts. It allows reads. A call that only reads is fine at any minute.

A read that starts work is not a read. If a call makes a pipeline run, or writes a record, treat it as a change.

A helper script once made read-only API calls to vet-git01 at about 23:50 UTC, inside a window. It changed nothing, and that was allowed.

## Rules for checks and uploads

These come from the lab's handoff notes and the lab README. They keep two jobs from changing the same thing at once.

- Don't run `intake_drop_checks.yml` or the acquire checks across 02:00 UTC. A nightly drop that arrives mid-run breaks the check that a rerun changes nothing. The lab README says to start them after about 02:30 UTC.
- Run `intake_drop_checks.yml` an hour or more after a large upload. Nexus's blob cleanup marks only blobs made about an hour earlier. Before that, check 12c finds extra blobs and fails.
- Don't run `intake_drop_checks.yml` within an hour of `acquire_drop_checks.yml`.
- A catalog merge starts an acquire run. Don't let that run overlap an intake check.
- Don't play `write-media` in the :17 to :30 or :47 to :58 windows, or across 02:00 UTC. The job does not check this, so you must.
- Don't start a media move across 02:00 UTC, and don't move the media while a CI job runs.
- The intake schedule's cron is minute 17, but its pipelines appear at about :23. GitLab's schedule worker runs on a 10-minute cycle. Allow for that when you wait for a drop to load.

The lab's proof run (`run_proof.py`) waits out the :17 and :47 windows by itself. One capture needed about 40 minutes for 20 steps.

## Why the nightly window is different

The two hourly windows are lab only. The lab's hosts are small. vet-git01 has 7 GB of memory, and GitLab shares it with the jobs. A larger host and automated proofs would not need them.

The nightly window is not lab only. It keeps two jobs from changing the Nexus store at once. In production, two jobs that change one store need a real lock that the system holds. A written rule is not one.

Today, people and docs keep every window. The system enforces only the bundle build's start rule. Issue [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158) is the Phase 2 work to replace the windows with enforced controls. Issue [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156) covers the media write's own check.

## Check it worked

Before you begin a change, the check is simple. Confirm the time is outside every window, and that no job is running on the host. Then look again at the end.

After a job, check that it did not run into a window. The job's log shows its start and end times. If it ended before the next window opened, it was clear.

## If something goes wrong

**A bundle build stops with `BUSY_WINDOW`.** The build started outside :00 to :14, or too near a window. It changed nothing. Wait for the next :00 and build again. The bridge is the manual job that starts the build (see [page 08](../03-as-built/08-bundle-build.md)). A bridge that already ran can't be played again, so start a new build as [the build runbook](build-a-bundle-and-write-it-to-media.md) says.

**A check fails with extra blobs.** You probably ran it within an hour of a large upload. Rerun it alone, an hour or more after the last upload. In the lab it then passed.

**A check fails that passed before.** Look at the time. A job may have run beside it, such as the nightly acquire run at 02:00. Run it again in a clear window.

**A job was slow, or the host ran short of memory.** The hourly vetting job may have run beside your work. Wait for :58 to pass, and try again.

**A change landed in a window by mistake.** Tell the lab admin. Then check the vetting job's next run and the nightly jobs, in case they were hurt. Do not fix it by changing more things inside the window.

**You are not sure which window you are in.** Treat it as read only until you are sure.
