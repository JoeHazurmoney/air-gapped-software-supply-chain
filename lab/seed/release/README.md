# release: the manifest bot (P1-F1-S8, #146)

This project holds the manifest bot. The bot proposes a lock file for each system manifest.
It never merges, and it never writes to main.

## What it does

`bin/propose_locks.py` reads three things:

- the reviewed catalog (`supply-chain/catalog`, main),
- the approved index (`supply-chain/promotions`, main),
- the vetting records (`supply-chain/bundles`, branch `vetting`).

It resolves each manifest in `supply-chain/manifests` against them. When a target's lock should
change, it pushes a branch `manifest-bot/<target>` and opens a merge request. A run that finds
nothing to change pushes nothing.

`bin/check_lock.py` is the checker. The manifests project runs it on every merge request and on
main, so a hand-edited or stale lock can't merge.

## When it runs

`propose-locks` runs only from the protected default branch, on its own locked runner
(`vet-git01-release`, tag `release`). Three things start it:

- the daily schedule, at 06:10 UTC (on in the lab since 2026-11-29),
- a person, with "Run pipeline",
- a trigger from `manifests`: the promotion bridge, or the relock button on a bot merge request.

Merge requests here run `unit-tests` only. They run on the shared podman runner, which never sees
a protected variable.

`build-bundle` is the second job. It runs on its own locked runner (`vet-git01-bundle`, tag `bundle`),
only on the protected default branch, and only when a trigger or a person gives it `BUNDLE_TARGET`.
It never runs from the schedule. A run with `BUNDLE_TARGET` never starts the bot, and a run without it
never starts the build.

## Secrets, and where the bot goes

Four protected, masked project variables hold the secrets. `lab/playbooks/release_job.yml` makes the first three.
`lab/playbooks/media_job.yml` makes the fourth:

| Variable | Use |
|---|---|
| `MANIFEST_BOT_TOKEN` | the `manifest-bot` user's token (the bot) |
| `NEXUS_PASSWORD` | the read-only `bundle` Nexus user (the bot and the build) |
| `RELEASE_BOT_TOKEN` | the `release-bot` project token, `write_repository`, which pushes the build record (the build) |
| `MEDIA_BOT_TOKEN` | the `media-bot` token, scoped to `media/*`, given only to `write-media` (the media write) |

The first three apply to all environments (scope `*`). `MEDIA_BOT_TOKEN` does not. It is scoped to
`media/*`, so only a job that names `environment: media/write` gets it.
Nothing else is a variable. Where the bot sends those secrets is in `bot.json` on this project's
`main`: the GitLab and API addresses, the Nexus address and user, the registry host, the CA file
(`lab-ca.crt`, beside it), the four project paths, and a `bundle` block for the build: its folder in
the job (`root`, `/bundles`) and the free memory it needs (`min_free_mb`). The seed renders both files from the lab's
inventory and lands them by merge request, so a change shows in git history.

Why a file and not variables: GitLab lets a pipeline variable override a project variable, even a
protected one. Anyone who can start a pipeline here could otherwise aim the secrets at their own host.
From the job's environment the bot reads only its two secrets, `MANIFEST_BOT_TARGET` and
`PROMOTION_PIPELINE_URL`. If `CI_SERVER_URL` or `CI_API_V4_URL` differs from `bot.json`, it stops
before any network call (`BAD_CONFIG`). `git` and `skopeo` get a small environment, not the job's.

## Building a full bundle

A full bundle is every file a lock names, fetched from the approved store and laid out for the
media. It is built from a lock that has merged.

**How to start a build.** A Maintainer of `release` opens the pipeline of the latest commit on
`manifests` main and clicks the manual job `build-bundle:target-a`. (There is one such job for each
target, added by hand to `manifests`' `.gitlab-ci.yml`.) The button starts a pipeline here as the person
who clicked, and a target's owners are only Reporter on `release`, so they can't click it. Joe can
in the lab. The job passes `BUNDLE_TARGET` and `LOCK_COMMIT`. The build refuses a commit that is not
on main.

The button is a manual job that may fail, so it never holds the `manifests` pipeline. A build can start
only from `:00` to `:14` past the hour (UTC), and not from 01:10 to 01:14 or 02:00 to 02:14. Those are the
times vetting leaves free. A run outside them stops at once with `BUSY_WINDOW` and changes nothing.

**Where it lands.** The runner mounts `/var/lib/sc-bundles` on vet-git01 as `/bundles` in the job.
The bundle is written to `<name>.partial/` and renamed to `<name>/` at the end, so S3 never sees a
half-built bundle. A failed build leaves its `.partial` folder for a person to read and then delete.
The record of each build goes to the protected `builds` branch of this project, as `builds/<name>.json`,
pushed by `release-bot`.

Only the bundle runner mounts the folder read-write. S3's `media-write` runner mounts it `:ro,z`. The
label is `z` (shared), not `Z` (private), so both can use it.

**Pruning.** The build never deletes a bundle, so the folder fills up until a person clears it.
After S3 has recorded a bundle, remove it on vet-git01:

```
sudo rm -rf /var/lib/sc-bundles/<name>
```

Do this only after S3 has recorded that bundle: `transfers/<name>/` on the `transfers` branch shows the record
(see "Writing a bundle to the media" below). In the lab, ask Joe first. This step is on
purpose by hand: a delete the pipeline did on its own could remove a bundle that was not yet copied.

### Extra digests (P2-F9-S1, #251)

The build reads `digests.yaml` from its catalog clone. After it copies the vetting records, it checks each fetched file against the `subject.digests` in its record. A mismatch stops the build with `RECORD_MISMATCH`, and the message names `DIGEST_MISMATCH` or `DIGEST_UNSUPPORTED`. For each algorithm in the setting, `seal` writes `BUNDLE-MANIFEST.<alg>` first. It lists every file except the `BUNDLE-MANIFEST` files, in `<alg>sum` format. Then `seal` writes `BUNDLE-MANIFEST`, which lists the extra lists too, so the SHA-256 list still covers every byte and the bundle's identity stays the SHA-256 of `BUNDLE-MANIFEST`. `seal` runs `<alg>sum -c --strict --quiet` as well as `sha256sum -c`, and `write_media.py` checks the extra lists on the media. `digests.py` is a byte-for-byte copy of `catalog/tools/digests.py`.

## The OpenShift archive (P1-F6-S4, #155)

For each `ocp` entry in the lock, the build runs `bin/ocp_archive.py`. It mirrors the entry again from
the approved registry with oc-mirror (v2, mirror to disk) and writes `ocp/<catalog>/` into the bundle:
`mirror_000001.tar`, `isc.yaml` and `images.txt`. The target gets only the operators its lock names.
Nothing comes from Red Hat. The how and why are in `docs/03-as-built/08-bundle-build.md` in the repo root.

**What the job needs.**

- The `release-tools` image carries oc-mirror 4.22.22. The job checks the image's release file and
  tarball hash against the catalog, not the binary's own version (it prints a build date).
- The job user must be able to write `~/.config/containers/registries.conf` and the lab CA under
  `/etc/containers/certs.d/<registry>/`. Both are written by the job, and the paths are parameters in tests.
- Disk: about 9.5 GiB of scratch while oc-mirror runs, and 5.1 GB stays in the bundle. The scratch is
  `<partial>/.tmp/ocp-<catalog>/`. It is deleted when the step passes.
- Memory: the container peaked at 1,060 MiB in the spike. The bundle runner's cap is 1,536 MiB.

**Why a host check and not "only the approved host".** oc-mirror's log names the image's registry,
not the host the bytes came from. So the job fails with `FOREIGN_SOURCE` only if the log names a host
outside this list: `registry.redhat.io`, `registry.access.redhat.com`, `127.0.0.1` or `localhost`
on any port, and the approved registry. The enclave has no route out, and the job's `registries.conf`
sends Red Hat's two registries to the approved registry. Those two facts keep the bytes local.

**Two catalog digests.** oc-mirror rebuilds the filtered catalog, so the manifest holds both.
`catalog_digest` is the approved catalog the config pins. `rebuilt_catalog_digest` is the one a target
sees after disk-to-mirror. A reader of the lock must not look for the lock's `ocp.archives` hashes in
the bundle. Those are the DMZ's tars, and the bundle holds the re-mirrored one.

**How to check a build.** The job prints no `OCP OK` line. Open `bundle-manifest.json` in the sealed
bundle and read the entry's `ocp` object: `catalog_digest`, `rebuilt_catalog_digest`, `image_count`,
`namespace`. The tar and its two files are in `BUNDLE-MANIFEST`. The job keeps no oc-mirror log when
the step passes. When it fails, the error code and a short tail are in the job log, and the scratch
folder stays in the `.partial` folder.

**Error codes** (each ends the build as `OCP_BUILDER_FAILED`, with the code in the message):
`BAD_LOCK`, `VERSION_MISMATCH`, `FOREIGN_SOURCE`, `ARCHIVE_INCOMPLETE`, `PACKAGE_MISSING`,
`EXTRA_PACKAGE`, `EXTRA_IMAGE`, `IMAGE_MISSING`, `NOT_APPROVED` and `SECRET_IN_ARCHIVE`.

`bin/ocp_copied.py` holds helpers copied from the DMZ's `acquire_ocp.py`, because the bundle job can't
import the DMZ's code. A test compares the copies with the original in the repo. It is skipped in
GitLab, where the DMZ code is not present.

## Writing a bundle to the media (P1-F6-S3, #162)

The `write-media` job copies one sealed bundle onto the transfer media, `m2`. It checks the copy on the
media, then records the write. A person plays it by hand. It runs on its own locked runner
(`vet-git01-media`, tag `media-write`), the only runner that can reach the media. The design is in
`docs/superpowers/specs/2026-11-27-p1-f6-s3-write-to-media-design.md` in the repo root. How it works and
what ran live are in `docs/03-as-built/08-bundle-build.md`.

### The three steps

1. **Attach the media.** The write needs `m2` on vet-git01. Check with `-Status`. If it is elsewhere, move it.
   Run this on Windows, from the repo root:

   ```
   powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe -PxeLabDir '~/<the lab copy>'
   ```

   `-Wipe` deletes the disk and makes a new empty one. It is the only way into vetting, so nothing from
   a target can come back. If `m2` holds anything, do this only with Joe's say-so. `-PxeLabDir` names a
   current lab copy on the PXE VM, because the script's default folder is not kept up to date.
   `-Status` and `-Verify` also need `-Media m2`.
2. **Play the job.** Open the pipeline of the build, or the latest scheduled pipeline, and play
   `write-media`. Give it the variable `BUNDLE`, for example `target-a-2026.11-3`. It needs the seed
   merge request to have merged first. A build made before that merge has no `write-media` job.
   "Run pipeline" also starts `propose-locks`. The web button should work for a person, because the job's
   rules allow the source `web`. It has not been tried. The live run used the schedule. An API call to
   start a pipeline on `main` is refused, because the workflow rules allow only a merge request, a trigger, the
   schedule and the web button.
3. **Read the record.** When the job is green, open `transfers/<bundle>/` on the `transfers` branch. A
   record there means the bundle is recorded. Only then does "Pruning" above apply. Then move the media
   to the target with `-To tgta-import01`, and the same `-PxeLabDir`.

After the move, tgta-import01 sees the disk (label `SC-M2`) but does not mount it. The target's import job
mounts it read-only, by label.

### What the job checks

Nothing is written to the media until every check before the copy has passed. A refusal changes nothing.

- **The name** has one shape, `target-a-<yyyy>.<mm>-<n>`. Anything else is `BAD_NAME`.
- **The build record** on the `builds` branch says the bundle is sealed, and gives the SHA-256 of its
  `BUNDLE-MANIFEST`. A missing record, an unsealed one, or a manifest that differs is `NOT_SEALED`.
- **The staging folder** holds exactly the files the manifest lists, and no links or special files.
  Otherwise it is `BAD_MANIFEST` or `STAGING_DIFFERS`.
- **The media** is a mounted xfs drive, says `m2` in `MEDIA-ID`, holds nothing else, and has room for
  the bundle plus 1 GiB. Otherwise it is `NO_MEDIA`, `MEDIA_NOT_EMPTY` or `NO_SPACE`.

Then it copies into `<bundle>.partial/`, forces each file out of the page cache, and runs
`sha256sum --check --strict` on the media. It compares the media's manifest hash with the record, renames
the folder and syncs. A failed copy is `WRITE_FAILED`. A failed check is `MEDIA_CHECK`. The job reads
the GitLab address, the CA file and the staging path from `bot.json`, not from the environment. It stops if
`CI_SERVER_URL` differs from `bot.json`. A bad input is `BAD_INPUT`.

The job never erases the media. It removes only `<bundle>.partial/`, its own folder of that exact name.

### The record

A good write pushes one file, `transfers/<bundle>/<UTC time>.json`, to the `transfers` branch with the
`media-bot` token. It holds the bundle, its manifest hash, the file count and byte size, the media id,
who played the job, and the pipeline and job. If the push fails three times, the job exits 1 with
`PUSH_FAILED`. The bundle is then on the media and checked, but not recorded. Don't move the media. Tell
Joe.

### A killed run

A cancel, a timeout or an out-of-memory kill can leave `<bundle>.partial` on the media. Playing the job
again for the same name removes it first. Nothing else on the media is erased. A different name is
refused with `MEDIA_NOT_EMPTY`, and a person decides what to do.

### Busy windows

Don't play `write-media` in the lab's quiet windows: :47 to :58 and :17 to :30 each hour, and 01:40 to
02:35 each night. The job does not check them. It is a rule for people. What each window protects, and
which ones exist only because the lab's hosts are small, is in the "Busy windows for the media write"
section of `docs/03-as-built/08-bundle-build.md`.

### Measured times

These are from the live run on 2026-11-30 (UTC), on vet-git01.

- The job took 55 seconds. The unit tests took about 34 of them.
- The copy and the `sha256sum -c` on the media took about 18 seconds for 279 files and 7,642,839,796 bytes.
- Free memory on vet-git01 was lowest during the unit tests, at 2,622 MiB. The copy never pressed memory.

## For a target's owner

The bot's merge request is a proposal. You read it, and you decide. Nothing changes on `manifests`
until you merge.

```mermaid
flowchart TD
  T["Promotion, the schedule,<br/>or someone clicks Run pipeline"] --> B["Bot resolves each target<br/>against the approved index"]
  B -->|"nothing to change"| N["No push, no MR"]
  B -->|"first lock, a unit waits"| F["Fails NO_APPROVED_CONTENT<br/>no MR (see below)"]
  B -->|"something to change"| M["MR manifest-bot/target<br/>manifest and lock together"]
  M --> O{"Owner reads the diff"}
  O -->|"merge"| MAIN["manifests main"]
  O -->|"edit the branch, click relock"| R["Bot keeps the edit,<br/>rebuilds the lock"]
  R --> M
  O -->|"revert the move, leave the MR open"| M
```

### What the MR holds

The branch `manifest-bot/<target>` has the manifest and its lock file, `lockfiles/<target>.resolved.yaml`,
changed together. The description lists each changed entry, what is newer in the catalog but not
approved, and what waits. The `check-lock` job on the MR must pass before you can merge.

A **held** entry means a channel has a unit that is not approved yet. The lock keeps the entry at
the version on main, so a channel never takes half an update. An MR can change nothing except
`state` and `waiting`. That is on purpose: it tells you what waits.

### The first lock needs every unit approved

A channel entry's first lock needs every one of its units approved. A target's lock never means
less than its manifest, and half a channel can break dependency closure. Target A shows why:
`gitlab-runner-rpm` needs `openssh-clients`, so a BaseOS lock without it would not install.

Once a lock exists, a waiting unit only holds the entry at its old version. Before that, there is
nothing to hold, so one waiting unit fails the target with `NO_APPROVED_CONTENT`. Other entries still
resolve, and the run's other targets still run. There are three ways out. The choice is the owner's.

1. **A person approves the waiting items,** in the `approve-promotion` job of the promotion pipeline.
   This accepts the risk on the record, for example a CVE with a fix. It is the fastest way.
2. **The catalog moves to fixed builds.** A DMZ catalog MR changes those versions. Vetting and
   promotion then run, and the bot locks on its next trigger. This is the right fix if fixed builds
   exist, but it is a DMZ step, not a step in `manifests`.
3. **The owner drops the entry from the manifest.** That fails when other entries depend on it.

### The main branch of `manifests` stays red until the first lock merges

On `main`, `check-lock` runs in build mode. It fails with `NO_LOCK` for a target with no lock. So
`main` is red from the day `check-lock` lands until that target's first lock merges. Merge requests
still merge: in MR mode, a missing lock passes when main has none either. Without that rule, the
first lock could never merge, because the MR that adds it would fail its own check.

### Edits to the bot's branch

- **Pin edits are kept.** To refuse a move, revert the pin on the branch, then click `relock`
  (a manual job in the MR pipeline; you need Developer on this project). The bot keeps your version
  of that entry and re-locks it, so the lock catches up.
- **Your edit counts only while the bot's MR is open.** If you close the MR by hand with commits that
  are not merged, the next bot push overwrites the branch, and those commits are lost. To refuse a
  move, leave the MR open with the revert on it.
- **If the revert leaves nothing to change,** the manifest and lock equal main. The bot then closes
  the MR and deletes the branch. A later run may open it again when the catalog or the approved
  content moves. The bot closes first and deletes after. Just before the delete it reads the branch
  again. If a push landed in between, it keeps the branch and says so in the log. If the delete
  fails, the log says the MR is closed but the branch stayed, and the run reports the fault.
- **Only pins are kept.** Each run starts from main's manifest. An edit on the branch to `description`,
  `owner`, or a comment is lost on the next run. Make that kind of edit on `main`, by your own MR.
- **An `AMBIGUOUS` RPM** means two index entries share one name and version but have different bytes.
  A rebuilt RPM must never win quietly. A person clears it by removing or refusing one of the two
  index entries in `promotions`. Nothing else clears it today.

### What guards the MR

The MR pipeline reads its CI file from the branch. Anyone who can push a `manifest-bot/*` branch can
edit `.gitlab-ci.yml` there and turn `check-lock` green. The same gap exists for `validate-manifests`.
So a green check stops honest mistakes, not a hostile push. The owner who reads the diff and merges
is the real guard. Read the diff, and check that `.gitlab-ci.yml` is not in it.

## Proven live

Times are UTC, on 2026-11-29.

- **The first lock MR.** At 20:12 an approve job promoted seven RPMs. The bridge started the bot,
  and it opened MR !15 with target A's first lock: 8 entries, nothing held. It merged at 21:04 as
  `03f1adec860a`. Then main's `check-lock` passed for the first time (pipeline 1100).
- **The bot can't merge.** At 20:33 a push to `manifests` main with the bot's token was refused:
  "You are not allowed to push code to protected branches."
- **The daily schedule.** It was turned on at 20:36, for 06:10 each day. A test run at 20:37 took
  20 seconds and used about 60 MB on vet-git01.
- **The `relock` button runs the bot.** At 21:03 it started the bot for target A, which found
  nothing new. The button first held MR !15's pipeline as "blocked", so it now may fail without
  holding the MR.

## Not yet live

These parts are built and tested but not proven in the lab. Don't read the sections above as
proof of them. Issue #151 tracks them.

- **A bump with no hand steps.** No real release has gone from the catalog to a merged bot MR yet.
- **The owner's edit plus `relock`.** No owner has yet reverted a pin on a bot branch and relocked.
- **A vetting run and a bot run at once.** The lowest free memory seen in a vetting run was
  2,753 MB, with no bot run beside it. The bot's 570 MB limit still leaves a wide margin.

## Tests

`python3 -m unittest discover -s tests` runs in the `release-tools` image. In the `propose-locks`
and `build-bundle` jobs it runs under `env -u`, so `MANIFEST_BOT_TOKEN`, `NEXUS_PASSWORD` and
`RELEASE_BOT_TOKEN` are not in its environment.
`tests/test_ci.py` also reads the lab's inventory and playbooks. It skips those checks when the seed is on its own,
as it is in this project.
