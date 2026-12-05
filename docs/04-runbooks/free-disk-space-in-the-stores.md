# Free disk space in the stores

This runbook is for the lab admin. It says how to see where the lab's disk space went, what frees itself, and what a person must clear. The lab's disks are small, and each release adds more content.

**Scope:** Carries to production. Every store fills as releases pile up, so someone must watch it and clear it. The sizes here are the lab's.

**In the lab:** The stores are on vet-store01, tgta-import01 and vet-git01. acquire01 and dmz-git01 sit in the DMZ. vet-store01 holds the [Nexus](../06-reference/glossary.md#nexus-repository) quarantine and approved stores on a 200 GB data disk. tgta-import01 holds target A's Nexus on a 100 GB data disk. vet-git01 holds the bundle staging folder. See [lab hosts](../06-reference/lab-hosts.md).

## When to use it

Use it when a job stops with `NO_SPACE`, or when a check says free space is low. Also use it before a large run, such as the first full drop or a bundle build. Look at the disks once a week while the lab is busy.

Most space comes back by itself, on a night schedule. So the first job is to find out whether you only need to wait.

## Before you start

- The nightly [quiet window](../06-reference/glossary.md#quiet-window) is 01:40 to 02:35 UTC. It covers the Nexus cleanup at 02:25 and the compaction at 02:30. Do not change the lab then. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- The hourly windows, :17 to :30 and :47 to :58, also ban changes. Reads are fine at any minute.
- A delete is a decision. Get the owner's yes before you remove a bundle, a folder or a Nexus component. The lab has done every manual delete this way.
- Know what a delete costs. A sealed bundle was the only copy of a release's media content until it was written out and recorded. See "Prune old bundles".

## Where the space goes

| Store | Host and size | What fills it |
|---|---|---|
| Quarantine and approved stores | vet-store01, 200 GB data disk, XFS, mounted at `/var/lib/blobstore`. The Nexus data is in `nexus-data` below it. | Every drop sent by the DMZ, then every approved copy. |
| Target A's store | tgta-import01, 100 GB data disk, at `/var/lib/blobstore` | Every imported bundle. A rolled-back import leaves soft-deleted blobs. |
| Bundle staging | vet-git01, `/var/lib/sc-bundles` on the 100 GB system disk | Each sealed bundle is about 7.6 GB. A failed build leaves a `.partial` folder. |
| Drops before upload | acquire01, 200 GB disk | Drops wait here before the upload to the intake. |
| DMZ GitLab | dmz-git01, 100 GB disk | The catalog's working home. The sources give no other sizes for it. |
| Job scratch | vet-git01 `/var/tmp`, tgta-import01 `/var` | Mirror work, scan work and import work. These clean up when the job ends. |
| The PXE VM | bootc-lab-pxe | The lab registry holds every image the lab built. It held about 84 GiB on 2026-12-04. |
| The transfer media | One dynamic 64 GB disk, `m2` | The bundle on its way across. |

Measured sizes, from [`catalog/SIZING.md`](../../catalog/SIZING.md) on 2026-12-04:

- One full drop of the active set is **10.02 GiB**. The drop budget is 25 GiB, so it is within budget.
- The lab keeps about four copies of that set, so the content on disk is about **40.09 GiB**, plus the VM disks.
- A first run of the intake sends about 7 GiB, plus about 4.9 GiB of OpenShift content. After that, a run sends only what changed, plus the feeds.
- One bundle is about 7.6 GB. The failed build 1 left a 7.2 GB `.partial` folder.

Some jobs also check free space on their own. The vetting stager keeps 5 GiB free, and stops with `NO_SPACE` if it cannot. The OpenShift check wants free space of 1.1 times the archives' size. The OpenShift load wants about 10 GB free in `/var` on tgta-import01. A mirror job needs about 9.8 GiB of `/tmp`.

## What frees itself, and how long it keeps things

| What | Kept for | Meaning |
|---|---|---|
| An unsealed drop in the intake | 24 hours after its newest file | It is then recorded as `expired-unsealed` and deleted. |
| A rejected drop | 7 days | Its bytes stay for inspection. `INTAKE_REJECTED_DAYS` sets this, and it is `7` in the intake CI file. |
| A loaded drop | Until its record is pushed | The record goes first, then the intake copy is deleted. |
| Vetting reports | 30 days | The gzipped SBOMs and scans are job artifacts. The page and `secrets.json` stay in git. A re-vet makes them again. |
| Acquire records and ledger files | 60 days | `pins-<kind>.json`, `part-<kind>.json` and the records are CI artifacts. |
| GitLab backup tars | 7 days | `gitlab-backup` prunes them. The secrets copies beside them are not pruned. |

Two more 14-day figures look like retention, but they are not disk rules. A scanner database older than 14 days sends every analysed item to approval. And the vetting issue bot looks back 14 days for rejected items.

In production, these times would follow the customer's audit period. Rejected drops would go to evidence storage. The lab's numbers are fixed.

### How Nexus gives space back

Deleting a file in Nexus does not free the disk at once. Space comes back through a chain of tasks. The cleanup and compaction steps were measured in the lab. The Docker garbage-collection step was designed but not measured.

```mermaid
flowchart LR
  D["A delete:<br/>intake drop, promoted copy,<br/>rolled-back import"] --> M["Nexus cleanup<br/>every 30 min<br/>marks blobs about 1 hour old"]
  M --> G["02:25 UTC<br/>Docker GC on quarantine-docker<br/>frees unused layers<br/>(designed, not measured)"]
  G --> C["02:30 UTC<br/>Compact blob store default<br/>removes marked blobs"]
  C --> F[("Disk space back")]
```

- Nexus's own "Cleanup unused raw blobs" runs every 30 minutes. It marks deleted blobs, and seems to mark only those about an hour old.
- A fresh 64 MiB blob was not reclaimed by 21 compactions in 10 minutes. Older deletes freed 26 GB in one compaction, taking the store from 31.4 GB to 5.2 GB.
- So a drop's intake copy is freed by the next day's 02:30 compaction. About one drop's worth, 5.3 GiB, of freed-but-not-compacted space sits on vet-store01 at any time.
- Designed, not measured: the "Docker - Delete unused manifests and images" task (`repository.docker.gc`) runs at 02:25 on `quarantine-docker` only. It frees the layers of an image the promote job deleted. A layer is freed on the next run, because the wait is 0 hours.
- The compact task is made by `nexus.yml`, for the store named `default`. The target A store has the same compact task, because `nexus.yml` serves both stores.
- `approved-docker` has no cleanup task. It allows each tag once and does no garbage collection.

## Step 1: measure

Read the free space on each disk. A read is safe at any minute.

On vet-store01 and on tgta-import01:

```bash
df -h /var/lib/blobstore
```

On vet-git01:

```bash
df -h /var
```

The lab took a baseline on 2026-11-29 at 05:30 UTC. On vet-store01's blobstore disk it was 200 GB, with 60 GB used and 141 GB free. Write down today's numbers and the time, so you can compare after the nightly tasks.

On 2026-12-04, vet-git01 had about 79.6 GiB free before an OpenShift run. vet-store01's blobstore had 139.6 GiB free.

## Step 2: let the nightly tasks run

If the disk is not full, wait for the next 02:30 UTC compaction, and measure again the day after. The sources say a drop's intake copy is freed by the next day's 02:30 compaction. This page's own reading is that a delete made close to 02:30 might wait one more night. The reason is that Nexus marks only blobs about an hour old. No source measured this case.

The two Nexus tasks need nothing from you. Keep your own work out of 01:40 to 02:35.

> **Not yet proven.** Whether the docker cleanup frees space is not proven. The task exists and is on, and the lab checks that. The disk comparison against the 141 GB baseline waited for the day after, and no note records the result. On 2026-11-29 the quarantine registry still answered for a promoted image's digest. The notes read that as expected until the 02:25 run. Treat the docker cleanup as a design, not a result.

> **Not yet proven.** Starting a Nexus task by hand, to free space before the night, is not in any source. The measured fact is that an immediate compaction reclaimed nothing for blobs less than about an hour old. For a disk that is nearly full right now, the sources have no tested route. The nearest is to wait for the next compaction.

## Step 3: clear what is not automatic

Three things do not clear themselves. Nothing prunes the bundle staging folder. A failed build leaves a `.partial` folder. A half-pushed OpenShift set leaves an `ORPHAN` folder in `approved-docker`.

### Prune old bundles

A bundle is about 7.6 GB. Each one stays in `/var/lib/sc-bundles`. Prune a bundle only after its record shows under `transfers/<bundle>/` on the `release` project. Do not prune one before that.

The build never deletes a bundle, so the folder fills up until a person clears it. The release project's README gives this command, to run on vet-git01:

```bash
sudo rm -rf /var/lib/sc-bundles/<name>
```

The README sets two conditions. Run it only after the release project has recorded that bundle, which `transfers/<name>/` on the `transfers` branch shows. In the lab, ask Joe first. The step is by hand on purpose. A delete done by the pipeline could remove a bundle that was not yet copied.

> **Not yet proven.** No source shows this command being run on a sealed bundle. The only manual delete on record is build 1's 7.2 GB `.partial` folder. A person deleted it on 2026-11-30 with approval, and the source does not name the command. The job never deletes a `.partial` folder, because a delete needs a person.

### An `ORPHAN` folder in `approved-docker`

A retry after a part-pushed OpenShift set goes to `ocp/<set12>-r<n>`. The old folder stays and the job logs it as `ORPHAN`. Only the blobs the retry does not share are freed, by the 02:30 compact.

> **Not yet proven.** An admin deletes the `ORPHAN` folder, and the lab has done it once. Joe approved removing the 14 components of job 732's folder `ocp/5a6192d2c311`. They were deleted through the Nexus API at 16:35 UTC. The 14 components in `-r1` were left alone. The sources do not give the call, and no test push was made, so the identical re-push case is untested.

## Check it worked

- Run the Step 1 commands again, the day after. Compare free space with your notes and the 141 GB baseline.
- In Nexus, the tasks "Compact blob store default" and, on vet-store01, "Docker GC quarantine-docker" should show a recent successful run.
- Run `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml` on the PXE VM. It checks the seven hosts, and it passed for all of them on the proof days. It does not measure disk space, so it is a health check and not a space check.

## If something goes wrong

- **A job stops with `NO_SPACE`.** The disk or the temp folder is too small. In one run, the temp folder was on a 3.3 GB tmpfs, and the stager keeps 5 GiB free. The play now uses `/var/tmp`. Check which folder the job names.
- **The OpenShift check faults for space.** It needs 1.1 times the archives' size free. A fault is not a verdict, and the next run tries again after you free space.
- **Check 12c of `intake_drop_checks.yml` finds extra blobs.** Nexus marks only blobs about an hour old. Do not run it within an hour of `acquire_drop_checks.yml` or any large upload.
- **Rolled-back blobs fill the target store.** After a rolled-back import, 710 blobs and 8,467,162,921 bytes were soft-deleted and waited for the compaction. About 96.7 GB was still free then. Wait for 02:30 UTC.
- **A promoted image still answers on the quarantine registry.** Until the 02:25 cleanup, that is expected. The promote job notes it and does not fail.
- **The disk is full and nothing above helps.** Stop and ask the owner. The sources give no safe by-hand route, and deleting Nexus files under `/var/lib/blobstore` directly is not one of them. The lab frees space only through Nexus's own tasks.
