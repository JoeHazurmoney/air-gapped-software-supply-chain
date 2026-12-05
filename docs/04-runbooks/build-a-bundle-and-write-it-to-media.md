# Build a bundle and write it to media

**Scope:** Carries to production

**In the lab:** The steps use vet-git01, the `release` project, the target `target-a` and the transfer disk `m2`. The lab's media is a virtual disk (VHDX). A Windows script moves it between VMs. Production uses real removable media and a custody record. That part is not proven. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for a release operator. You turn one merged [lock](../06-reference/glossary.md#lock) into a sealed [bundle](../06-reference/glossary.md#bundle) with a build job. Then you copy that bundle onto the [transfer media](../06-reference/glossary.md#transfer-media) and send the media across. The bundle is the only thing that crosses to a target.

The design is on [page 08](../03-as-built/08-bundle-build.md) and in the [release project's README](../../lab/seed/release/README.md).

```mermaid
flowchart LR
  OP["Operator<br/>Maintainer on release"] -->|"1. plays build-bundle:target-a<br/>on manifests main"| BB["build-bundle<br/>vet-git01-bundle runner"]
  AS[("approved store<br/>read only")] --> BB
  BB -->|"rename .partial to the real name"| SB["sealed bundle<br/>/var/lib/sc-bundles"]
  BB --> BR["builds branch<br/>one record per bundle"]
  OP -->|"2. attaches m2 to vet-git01"| MV1["Move-TransferMedia.ps1"]
  OP -->|"3. plays write-media<br/>BUNDLE=name"| WM["write-media<br/>vet-git01-media runner"]
  SB -->|"read only"| WM
  WM -->|"copy, then sha256sum -c"| MD[("media m2")]
  WM --> TR["transfers branch<br/>one record per write"]
  OP -->|"4. moves m2 to the target"| MV2["Move-TransferMedia.ps1<br/>custody line"]
  MD --> MV2
```

## When to use it

Use it when a target's lock has merged and you want to send that content across. The lock is the one in the [previous runbook](review-the-manifest-bot-mr-and-lock-a-target.md). One bundle carries one trip. The build takes the lock as it is. It never picks content.

## Before you start

- A lock must be merged on `manifests` `main`. The build refuses a commit that is not on `main` with `NOT_MERGED`.
- You need the Maintainer role on `supply-chain/release`. The build button starts a pipeline as you. A target's owners are only Reporter on `release`, so they cannot click it.
- The sources do not say which role may play `write-media`. The job is manual and runs on the protected `main` branch. The record names who played it.
- The build can start only from :00 to :14 past the hour (UTC). It cannot start from 01:10 to 01:14 or from 02:00 to 02:14. A run outside those minutes stops at once with `BUSY_WINDOW` and changes nothing. Unit tests cover this refusal. No live refusal was run.
- The media job has no such check. Keeping it out of the lab's quiet windows is a rule for people. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- Know your disk. The folder `/var/lib/sc-bundles` on vet-git01 holds each bundle, about 7.6 GB for target A. Nothing prunes it.
- To write, the media must be a drive that is empty. If `m2` holds anything, the lab's rule is to do the next steps only with the owner's say-so.

## Step 1: start the build

1. Open the pipeline of the latest commit on `manifests` `main`.
2. Click the manual job `build-bundle:target-a`. There is one such job for each target.

It passes `BUNDLE_TARGET` and `LOCK_COMMIT` to the `release` project. The job runs on a locked runner, `vet-git01-bundle`. It checks the lock, fetches every file from the approved store by hash, builds the repositories, and proves two things. The first is that `dnf` can read each repository. The second is that every package installs from the bundle alone, against each boot image. A failed proof fails the build.

A manual job that already ran cannot be played again. To build again, start a new `manifests` `main` pipeline through the API, or merge a new lock.

## Step 2: check the build

The bundle is written to `<name>.partial` and renamed at the end, so no one sees a half-built bundle. The name is `<target>-<yyyy.mm>-<n>`, in UTC.

1. Open the `builds` branch of `release`. A file `builds/<name>.json` means the bundle is sealed.
2. For an OpenShift entry, open `bundle-manifest.json` in the sealed bundle and read the entry's `ocp` object. The job prints no `OCP OK` line. Look for `catalog_digest`, `rebuilt_catalog_digest`, `image_count` and `namespace`.

In the lab, build 2 took about 70 seconds and sealed `target-a-2026.11-2`, with 126 files. The job allows up to 90 minutes.

A failed build leaves its `.partial` folder and pushes no record. The job never deletes one. A person reads the folder, then deletes it. The README requires asking only before pruning a sealed bundle. Asking Joe before any delete is this lab's habit, not a README rule.

## Step 3: attach the media

The write needs `m2` on vet-git01. Run this on the Windows host from the repo root. Check where the media is first:

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -Status -PxeLabDir '~/<the lab copy>'
```

If it is elsewhere, move it:

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe -PxeLabDir '~/<the lab copy>'
```

`-Wipe` deletes the disk and makes a new empty one. It is the only way into vetting, so nothing from a target can come back. `-PxeLabDir` names a current lab copy on the PXE VM. The script's default folder is not kept up to date.

> **Not yet proven.** In production the media is real removable media, not a virtual disk. The sources give no steps for writing a blank drive, labelling it, or keeping a custody record by hand. The lab's custody log is a file beside the disk, written by the script. A production site must supply its own equivalent.

## Step 4: write the bundle

1. Open the pipeline of the build, or the latest scheduled pipeline, on `release` `main`.
2. Play `write-media`. Give it the variable `BUNDLE`, for example `target-a-2026.11-3`.

The seed merge request that adds `write-media` must have merged first. A build made before that merge has no such job.

Play a fresh manual job. Do not retry one. On 2026-12-04, job 1484 ran with an empty `BUNDLE` and failed `BAD_NAME`. Its retry kept the empty value and failed the same way.

The "Run pipeline" button on `release` also starts `propose-locks`. The web button should give a person this job, but it has not been tried. The lab's run used the schedule. An API call to start a pipeline on `main` is refused.

Nothing is written until every check before the copy has passed. It then copies into `<bundle>.partial/` and runs `sha256sum --check --strict` on the media. It compares the media's manifest hash with the build record. Last, it renames the folder and syncs. In the lab, the copy and check took about 18 seconds for 279 files and 7,642,839,796 bytes. The whole job took 55 seconds.

The job never erases the media. A killed run can leave `<bundle>.partial`. A different name is refused with `MEDIA_NOT_EMPTY`.

Start `write-media` by :36 or by :05 past the hour. The CI file gives this advice, so that a slow run still ends before a quiet window. The job takes about a minute for target A. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).

> **Not yet proven.** The README says playing the job again for the same name removes a stale `<bundle>.partial` folder first. Only unit tests cover this. If a killed run left one, check the media before you rely on it.

## Step 5: read the record

1. Open `transfers/<bundle>/` on the `transfers` branch of `release`.
2. A file named `<UTC time>.json` there means the bundle is recorded. It holds the bundle, its manifest hash, the file count, the byte size, the media id, who played the job, and the pipeline and job.

If the push of the record failed, the job exits 1 with `PUSH_FAILED`. The bundle is on the media and checked, but not recorded. Do not move the media. Tell Joe.

> **Not yet proven.** `PUSH_FAILED`, and the "on the media, not recorded" message, are covered by unit tests only. No live run showed them.

## Step 6: send the media

Move the media to the target, then check the custody chain:

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To tgta-import01 -PxeLabDir '~/<the lab copy>'
powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -Verify -PxeLabDir '~/<the lab copy>'
```

Do not start a move from :47 to :58 or from :17 to :30. Do not start one across 02:00 UTC or while a CI job runs. The move script writes one custody line. The line holds the bundle's manifest hash and the hash of the line before it. `-Verify` walks the chain.

After the move, tgta-import01 sees the disk, with the label `SC-M2`, but does not mount it. The import job mounts it read-only, by label.

## Check it worked

- `builds/<name>.json` exists, and `transfers/<name>/` holds a record.
- The record's manifest hash equals the build record's.
- `-Verify` says "Custody log OK" with the new line, and the last line names `tgta-import01` as the destination.
- The media holds `MEDIA-ID` and one folder, the bundle. It has no `.partial` folder.

The next runbook starts here. [Import a bundle at a target](import-a-bundle-at-a-target.md) begins with the media on the import station.

Only after the record exists may you prune the bundle from staging. Remove it on vet-git01 with `sudo rm -rf /var/lib/sc-bundles/<name>`. The README says to ask first in the lab for this prune. This step is by hand on purpose. A delete the pipeline did on its own could remove a bundle that was not yet copied.

## If something goes wrong

The full list is on the [codes page](../06-reference/codes.md). These are the codes met most. The "Seen live" column comes from page 08. Only `BAD_NAME`, `NO_MEDIA` and `CLOSURE_FAILED` ran live. The advice for the others is not yet proven.

| Code | Seen live | What it means | What to do |
|---|---|---|---|
| `BUSY_WINDOW` | Unit tests only | The build started outside :00 to :14, or in a blocked minute. Nothing changed. | Start again at a good time. |
| `NOT_MERGED` | Not shown live | The lock is not on `manifests` `main`. | Merge the lock first. |
| `NO_MEMORY`, `NO_DISK` | Unit tests only | The host lacks memory or room for the lock's size plus 10 GiB. | Free space, or tell the admin. |
| `CLOSURE_FAILED` | Seen live | A package cannot install from the bundle alone. Build 1 failed this way from a code bug in reading the boot image. It also fires when the lock has RPMs and no bootc baseline. | Read the proof text. The lock may need a fix, or the build code may be at fault. Tell the release reviewer. |
| `BAD_NAME` | Seen live | `BUNDLE` is empty or has the wrong shape, `target-a-<yyyy>.<mm>-<n>`. | Play a fresh job with the right name. |
| `NOT_SEALED` | Unit tests only | No sealed build record, or the manifest hash differs. | Check the `builds` branch. Build again if needed. |
| `NO_MEDIA` | Seen live | The media is not attached. | Step 3. |
| `MEDIA_NOT_EMPTY`, `NO_SPACE` | Unit tests only | The media holds other files, or is too small. | Step 3. Do not wipe without the owner's say-so. |
| `MEDIA_CHECK`, `WRITE_FAILED` | Unit tests only | The copy failed or did not check. | Check the media and play again with the same name. |
| `PUSH_FAILED` | Unit tests only | The write is good but not recorded. | Do not move the media. Tell Joe. |

The OpenShift step has its own codes, such as `FOREIGN_SOURCE` and `NOT_APPROVED`. Each ends the build as `OCP_BUILDER_FAILED`.
