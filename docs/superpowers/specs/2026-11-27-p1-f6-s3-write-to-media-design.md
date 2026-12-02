# P1-F6-S3: write the bundle to media 2 (design)

- **Story:** P1-F6-S3, write the bundle to media #2. Vault: [P1-F6 Bundle build](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F6%20Bundle%20build.md), section P1-F6-S3.
- **Issue:** #162 *Changed at pre-flight (2026-11-30): the issue number, (A46).*
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F6-S2 (G5, the sealed bundle), P1-F0-S5 (G1, media m2 and `Move-TransferMedia.ps1`), P1-F4-S4 (`origin/87-p1-f4-s4-vetting-record`, the ledger branch pattern on `release`), and the runner pattern of `lab/playbooks/vetting_job.yml`.

## Goal and why

Copy one sealed bundle from vetting to target A's media, prove the copy on the media itself, and record what left. The story's words: "what leaves the vetting enclave is exactly what was built."

Why it matters:
- The media is the only way into target A. A copy that is checked only at the source can still be wrong on the drive.
- The record in `release` is the vetting side's half of the chain of custody. G1's custody log is the other half. Both name the same manifest hash.
- The operator's path must be short. If writing a drive is hard, people will copy files by hand and skip the check.

## In and out

**In:**
- A manual GitLab job, `write-media`, in the `release` pipeline. The operator presses play and names the bundle.
- Its own locked runner on vet-git01. It is the only runner that sees the media.
- The copy, the check on the media (`sha256sum -c BUNDLE-MANIFEST`), and the record on a new `transfers` branch of `release`.
- The one-page operator steps: attach, play, move.

**Out (later or other stories):**
- Attaching, mounting, unmounting and moving the media, and the custody log (G1, P1-F0-S5).
- Building and sealing the bundle (G5, P1-F6-S2).
- Checking the bundle on target A and loading it (P1-F7-S2).
- Signing the bundle (Phase 2, P2-F6).

**Anti-goals:**
- No job but `write-media` ever has the media mounted. Content jobs read hostile files and must never write the drive.
- The job never erases the media. Only G1's `-Wipe` does that. The job removes only its own half-written folder. *Changed at pre-flight (2026-11-30): "its own" means a folder named exactly `<bundle>.partial`, whether this run made it or a killed run left it. The job removes that one folder before it writes, and never any other name (Ruling F6S3-partial), (B13).*
- No second bundle on one trip. The media holds one bundle, so the target can't load the wrong one.
- No copy of anything the manifest doesn't list.

## Design

```mermaid
flowchart LR
  subgraph VG["vet-git01 (vetting enclave)"]
    B["bundle build (G5, P1-F6-S2)<br/>seals /var/lib/sc-bundles/target-a-yyyy.mm-n/"]
    R["runner vet-git01-media<br/>locked to release, tag media-write<br/>volumes: staging ro, /media/transfer rw"]
    J["job write-media (manual)<br/>copy, fsync, drop cache,<br/>sha256sum -c on the media"]
    M[("m2 VHDX<br/>/media/transfer<br/>MEDIA-ID = m2")]
  end
  L["release repo<br/>branch transfers<br/>transfers/&lt;bundle&gt;/&lt;stamp&gt;.json"]
  O(["operator"])
  T["tgta-import01<br/>(P1-F7-S2 checks again)"]
  B --> J
  O -->|"1. play, BUNDLE=..."| J
  R --- J
  J -->|"2. write"| M
  J -->|"3. record, media-bot"| L
  O -->|"4. Move-TransferMedia.ps1 -Media m2 -To tgta-import01 (G1)"| M
  M -.->|"one way"| T
```

```mermaid
sequenceDiagram
  participant Op as operator
  participant GL as GitLab (release)
  participant Job as write-media job
  participant Med as /media/transfer
  Op->>GL: play write-media, BUNDLE=target-a-2026.12-1
  GL->>Job: start on vet-git01-media
  Job->>Job: name, build record, staging hash
  Job->>Med: MEDIA-ID is m2, nothing else there, room
  Job->>Med: copy files into <bundle>.partial/, fsync, drop cache
  Job->>Med: sha256sum -c --strict BUNDLE-MANIFEST
  Job->>Med: rename to <bundle>/, fsync
  Job->>GL: push transfers/<bundle>/<stamp>.json
  Job-->>Op: log ends with the Move-TransferMedia command
```

### 1. The job and its runner

- `write-media` is a manual job in `lab/seed/release/.gitlab-ci.yml` (G5's seed). It runs on protected `main` only, with the tag `media-write`. *Changed at pre-flight (2026-11-30): it is on stage `bundle` (the file declares no other stage), `allow_failure: true` so it never blocks a pipeline, with `resource_group: write-media`, a 30 minute timeout and the release-tools image. It names `environment: media/write` (`action: prepare`), which unlocks `MEDIA_BOT_TOKEN`. The job sets no variable but `BUNDLE`, and its secrets are scoped as in section 4, (A15, A16, A17, A18).*
- **Its runner, `vet-git01-media`,** is rootful, with its own Quadlet and `config.toml`, like `gitlab-runner-vetting`. It is a project runner on `supply-chain/release`, locked, protected refs only, no untagged jobs.
- **Volumes.** The runner template gains `__runner.volumes`, a list. When set, it replaces `volumes = []`. This runner gets two: *Changed at pre-flight (2026-11-30): the template option already exists (F6-S2 added it), so this story does not edit the template, (A26).*
  - `{{ bundle_staging_dir }}:/bundles:ro,z` (G5's staging, read-only). *Changed at pre-flight (2026-11-30): `:ro,z`. The bundle runner mounts the same folder `:rw,z`, so a private label would lock this runner out, (A3).*
  - `/media/transfer:/media/transfer:rw`. No `z` here: the media mount has a fixed label (`context=`) and can't be relabelled, (A32).
- There are three runner shapes. The media runner has exactly its two mounts. The bundle runner has exactly its one (`/var/lib/sc-bundles:/bundles:rw,z`, F6-S2). Every other runner keeps `volumes = []`. A check proves each. *Changed at pre-flight (2026-11-30): the bundle runner also mounts staging, read-write, so "every other runner is empty" would fail, (A28).*
- **Memory cap** 512 MB (`memory_mb`). The copy streams in 8 MiB blocks; nothing is held in memory.
- **Image:** G5's bundle job image (`release_tools`). The job needs only Python 3.12, coreutils (`sha256sum`) and git.

### 2. What the job checks before writing

Each refusal is an error code. Nothing is written on any of them.

| Check | Code |
|---|---|
| `BUNDLE` matches `^target-a-[0-9]{4}\.[0-9]{2}-[0-9]+$` | `BAD_NAME` |
| `/bundles/<bundle>/BUNDLE-MANIFEST` exists, and G5's build record says `sealed` with the same SHA-256 *(Changed at pre-flight (2026-11-30): the job reads the record from the `builds` branch with the job token. An absent branch, an absent record, bad JSON, a state that isn't `sealed`, a different `bundle` and a failed clone all give `NOT_SEALED`, (A8, B2).)* | `NOT_SEALED` |
| Every manifest line is `<64 hex>  <relative path>`, with no `..`, no leading `/`, no duplicates | `BAD_MANIFEST` |
| The staging folder holds exactly the listed files plus `BUNDLE-MANIFEST`; no symlinks or devices | `STAGING_DIFFERS` |
| `/media/transfer` is a mount point, and `/media/transfer/MEDIA-ID` reads `m2` *(Changed at pre-flight (2026-11-30): "mount point" is tested in `/proc/self/mountinfo`: the entry for `/media/transfer` must have fstype `xfs`. `os.path.ismount` is always true in the job container, because the path is a bind mount. Then `MEDIA-ID` is read and stripped, (A33, C4).)* | `NO_MEDIA` |
| The media holds only `MEDIA-ID` (G1 keeps its custody log on the host, per P1-F0-S5 Call 1) *(Changed at pre-flight (2026-11-30): a real folder named exactly `<bundle>.partial`, left by a killed run, is allowed. The job removes it before it writes. Any other `.partial`, a file or symlink of that name, or any bundle folder still gives `MEDIA_NOT_EMPTY`, (B13, F6S3-partial).)* | `MEDIA_NOT_EMPTY` |
| Free space ≥ bundle size + 1 GiB *(Changed at pre-flight (2026-11-30): bundle size is the sum of `st_size` for every manifest-listed file plus `BUNDLE-MANIFEST`. The build record's `total_bytes` counts only lock-listed files, so it is too low. The same sum is `size_bytes` in the record, and `files` is the manifest lines plus one, (A9).)* | `NO_SPACE` |

The mount-point check matters. Without it, an unattached drive leaves an empty folder. The job would write to vet-git01's own disk and report success.

### 3. Copy, then check on the media

- Copy each listed file into `/media/transfer/<bundle>.partial/`, in manifest order, then `BUNDLE-MANIFEST` last.
- After each file: `fsync`, then `posix_fadvise(POSIX_FADV_DONTNEED)`. That drops the file from the page cache, so the check reads the drive, not memory *(Claude's call: it needs no root, unlike `drop_caches`)*.
- Then `sync`, and run `sha256sum --check --strict --quiet BUNDLE-MANIFEST` with the working folder set to `<bundle>.partial/`. Exit 0 is required (AC1, as written).
- Then check that the SHA-256 of the media's `BUNDLE-MANIFEST` equals the build record's. A changed manifest would pass its own check.
- Then rename `<bundle>.partial` to `<bundle>` and `fsync` `/media/transfer`. The rename is the "done" mark: G1's script and the import read only a folder without `.partial`.
- **On any failure after writing starts,** the job deletes `<bundle>.partial/` and exits non-zero (`MEDIA_CHECK` or `WRITE_FAILED`). No record is pushed. *Changed at pre-flight (2026-11-30): a cancel, a timeout or an out-of-memory kill skips this cleanup. So the next run for the same name removes the stale `<bundle>.partial/` first (section 2, `MEDIA_NOT_EMPTY` row). Without that, G1's `release` step would refuse the media, and the next run would stop with `MEDIA_NOT_EMPTY`, (B13, F6S3-partial).*

### 4. The record

- A new branch `transfers` on `release`, made from `main` and protected the same way as `vetting`: Developers push, Maintainers merge, no force push. *Changed at pre-flight (2026-11-30): protected exactly like `builds` (F6-S2): Developers push (30), no one merges (0), no force push. `media_job_checks.yml` asserts it, (A22).*
- A new project access token `media-bot` (Developer, `write_repository`, 364 days), made by `tasks/gitlab_bot_token.yml`. It is kept on the control node in `{{ lab_secrets_dir }}/vet-git01-release-media-bot-token`. The CI variable `MEDIA_BOT_TOKEN` is protected and masked. *Changed at pre-flight (2026-11-30): it is also scoped to the environment `media/*`, and the job names `environment: media/write`. A plain project variable would reach `propose-locks` and `build-bundle`, whose `env -u` lines drop only the older secrets, (A18, F6S3-token).* *Changed at pre-flight (2026-11-30): the job reads no endpoint from variables. The GitLab address, the CA file and the staging path come from `bot.json` (`propose_locks.load_config`). The media path is a code constant equal to `transfer_media_mount`. The project path is `CI_PROJECT_PATH`. The job refuses if `CI_SERVER_URL` differs from `bot.json`. It reads only `BUNDLE`, `MEDIA_BOT_TOKEN`, `CI_JOB_TOKEN` and `CI_*` values. There is no `RELEASE_URL`. A pipeline variable outranks a project variable, so an endpoint in a variable could aim the token at another host, (A19, B6, B7).*
- One file per write: `transfers/<bundle>/<YYYYMMDDTHHMMSSZ>.json`. *Changed at pre-flight (2026-11-30): `operator`, `pipeline` and `job` are checked for shape before they are written (a login pattern, a URL that starts with the GitLab address and has no whitespace, digits). A value that fails is written as `null`, (A42).* Writing the same bundle twice (a lost drive) adds a second file; nothing is overwritten.

```json
{
  "schema": 1,
  "bundle": "target-a-2026.12-1",
  "manifest_sha256": "<64 hex>",
  "size_bytes": 10737418240,
  "files": 812,
  "media": "m2",
  "media_check": "sha256sum -c passed",
  "written_at": "2026-12-03T15:04:05Z",
  "operator": "<GITLAB_USER_LOGIN>",
  "pipeline": "<CI_PIPELINE_URL>",
  "job": "<CI_JOB_ID>",
  "next": "Move-TransferMedia.ps1 -Media m2 -To tgta-import01"
}
```

- The push retries 3 times on a rejected push (someone else pushed), with a fresh fetch each time. The file name is unique, so a rebase can't conflict.

### 5. The operator's steps (the easy path)

Written into `lab/seed/release/README.md` and `docs/as-built/`:
1. Attach the media to vet-git01, if it isn't there: G1's command, `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`. *Changed at pre-flight (2026-11-30): `-Wipe` deletes the disk and makes a new empty one. It is the only way into vetting. For this story's live run m2 is already on vet-git01 and empty, so there is no wipe (Ruling F6S3-m2), (A37).*
2. In `supply-chain/release`, open the build's own pipeline or the latest scheduled one, play `write-media`, and set `BUNDLE`. *Changed at pre-flight (2026-11-30): a `main` pipeline exists only for the sources `pipeline`, `schedule` and `web`, so the latest one may not hold this job. A build made before the seed MR has no `write-media` job. "Run pipeline" also starts `propose-locks`, (A41).*
3. When it's green, run the command the job log prints: `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`.

## Interfaces

**Offers (to later stories):**
- On the media: `/media/transfer/MEDIA-ID` and `/media/transfer/<bundle>/`, holding the bundle exactly as G5 sealed it, `BUNDLE-MANIFEST` included. No `.partial` folder after a good write. For P1-F7-S2 and G1's custody log.
- `release` branch `transfers`, file `transfers/<bundle>/<stamp>.json`, schema above. For PC-F1 reports and P2 audits.
- Runner template option `__runner.volumes` (a list of `host:container:mode`). For any later runner that needs a host folder. *Changed at pre-flight (2026-11-30): F6-S2 already offers it. This story only uses it, (A26).*
- Inventory: `media_runner_name` (`vet-git01-media`), `media_runner_tags` (`[media-write]`), `media_transfers_branch` (`transfers`), `media_bot_token_file`, in `group_vars/gitlab_servers.yml`. *Changed at pre-flight (2026-11-30): also `media_runner_memory_mb` (512), `media_bot` and `media_env_scope` (`media/*`), (A18, A29).* The mount path comes from G1's `transfer_media_mount` (`/media/transfer`) and the id from `transfer_media_id` (`m2`).

**Assumes (name and owner):**
- **G5 (P1-F6-S2), as its spec offers:** a sealed bundle folder at `{{ bundle_staging_dir }}/<bundle>/` on vet-git01, which is `/var/lib/sc-bundles`. A build record `builds/<bundle>.json` on the `builds` branch of `release`, with `bundle`, `state: sealed` and `manifest_sha256`. *Changed at pre-flight (2026-11-30): the job reads the record with the job token, by cloning the `builds` branch (a job may always read its own project). The record also holds `target`, `lock_commit`, `total_bytes`, `created` and maybe `pipeline_url`. `manifest_sha256` is the SHA-256 of the `BUNDLE-MANIFEST` text, (A7, A8).* The job image `release_tools`. The seed `lab/seed/release/`.
- **G5:** `BUNDLE-MANIFEST` is in `sha256sum` text format (`<hex>  <path>`). AC1 runs `sha256sum -c` on it. If G5 makes it JSON (the wd2l pattern), G5 must also ship a `sha256sum`-format file, and this story checks that one. **This is a conflict to settle** (see Risks).
- **G1 (P1-F0-S5), as its plan offers:** m2 (XFS, label `SC-M2`) is attached to vet-git01 and mounted read-write at `/media/transfer` by `media-transfer.mount` before the job runs. *Changed at pre-flight (2026-11-30): the unit is `run-media-transfer.mount`, named for the real path `/run/media/transfer`. `/media` is a link to `run/media`. The mount options are `rw,nodev,nosuid,noexec,context=system_u:object_r:container_file_t:s0`, (A30, A31, A32).* It carries a `MEDIA-ID` file holding `m2`. G1's `release` step refuses a `.partial` folder or more than one bundle. `Move-TransferMedia.ps1` unmounts before it detaches, and reads `<bundle>/BUNDLE-MANIFEST` for the custody log.
- **G1:** the writer host is vet-git01. If G1 picks another vetting host, the runner moves with it; nothing else changes.

## Acceptance criteria

1. **Live:** `write-media` copies a real bundle to `/media/transfer/<bundle>/`, and `sha256sum -c BUNDLE-MANIFEST` passes on the media. The job log shows the command and its result. (Story AC1.)
2. The SHA-256 of the media's `BUNDLE-MANIFEST` equals the build record's. A mismatch fails the job with `MEDIA_CHECK`. Unit test.
3. **Live:** a record with name, manifest hash and size (and the other fields above) is committed to `transfers` in `release`. (Story AC2.)
4. Each refusal in section 2 has a unit test, and none writes anything. **Live:** a run with the media detached fails with `NO_MEDIA`, and vet-git01's `/media/transfer` stays empty.
5. A file changed on the media after the copy fails the check. The `.partial` folder is removed and no record is pushed. Unit test with a fault hook.
6. Only `vet-git01-media` mounts the media or the staging folder. Every other runner's `config.toml` on vet-git01 still has `volumes = []`. Checked by `media_job_checks.yml`. *Changed at pre-flight (2026-11-30): three runner shapes. The media runner has exactly its two mounts, and only it mounts the media. The bundle runner has exactly its one mount (`:/bundles:rw,z`). Every other `config.toml` has `volumes = []`. Only the media runner mounts `/bundles` read-only, (A28, B8, B10).*
7. **Live:** the operator moves the media with `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. G1's custody log line shows the same manifest hash as the record. (Story AC3.)
8. Screenshots and the vault sync (Story AC4 and AC5).

## Live proof

1. Deploy: runner, branch and token (`media_job.yml`), then the seed MR for `release`. Then `media_job_checks.yml`.
2. With m2 detached, play `write-media`. Expect `ERROR NO_MEDIA`. *Changed at pre-flight (2026-11-30): m2 is already on vet-git01 and stays as it is, with no wipe (Ruling F6S3-m2). So the refusal is shown by stopping `run-media-transfer.mount` for a moment, which leaves `/media/transfer` a plain folder, then starting it again. Also play with a bad name for `BAD_NAME`. See plan Ruling R8, (F6S3-m2).*
3. m2 is attached to vet-git01 (G1). Play `write-media` with `target-a-2026.11-3`, the newest sealed bundle. *Changed at pre-flight (2026-11-30): the bundle is `target-a-2026.11-3` (Ruling F6S3-bundle). Before that, a throwaway write test in the runner's image proves a container can write the `context=` mount, (C13, F6S3-bundle).* Expect green; the log shows `sha256sum: ... OK` totals and `MEDIA OK`.
4. Show the record on the `transfers` branch.
5. Run `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. Show the custody log line with the hash.

**Screenshots** (`lab/tools/screenshots/`, vault `screenshots/P1-F6-S3/`, no tokens visible):
1. The green `write-media` job log, ending with the check result and the next command.
2. The record file on the `transfers` branch.
3. The custody log line, if it reads well.

## Cost in the lab

- **Disk:** the media VHDX grows to the bundle size on the PC's C: drive. Estimate 8 to 12 GB for target A (P1-F6-S2 measures it). The cap is 64 GB. vet-git01 gains nothing: the media is its own disk.
- **Memory:** the job is capped at 512 MB. It runs beside GitLab on vet-git01 (7 GB). Don't run it from :47 to :58, when vetting holds 1.8 GB. *Changed at pre-flight (2026-11-30): the lab's quiet-window rule is wider: no change, play, merge or check run on vet-git01 or vet-store01 from :47 to :58 or from :17 to :30, and nothing live from 01:40 to 02:35 UTC. The rule is for people and the docs. The job does not check it in code (Ruling F6S3-busy; the optional code check is issue #156). The :47 and :17 windows exist mostly because of the lab's small hosts, (A40, F6S3-busy).*
- **Time:** about 2 to 4 minutes to copy 10 GB, and 1 to 2 minutes to check. Task 1 measures it.

## Risks

| Risk | Effect | Handling |
|---|---|---|
| G5's `BUNDLE-MANIFEST` is JSON, not `sha256sum` format | AC1's command can't run on it | Task 1 checks G5's merged format. If it is JSON, stop and report; the batch controller settles it. |
| The check reads the page cache, not the drive | A bad write passes | `POSIX_FADV_DONTNEED` after `fsync`. The target checks again on its own reads (P1-F7-S2). |
| Hyper-V caches the VHDX on the PC | The guest's check can't see a host-side fault | Accepted for the lab. The target's check catches it. |
| The media is attached but not mounted | The job writes to the host disk | The mount-point and `MEDIA-ID` checks. |
| vet-git01 is short of memory | The job or GitLab is killed | 512 MB cap; avoid :47 to :58 *(Changed at pre-flight (2026-11-30): and the other quiet windows, by people and the docs only, (F6S3-busy).)*; Task 1 measures free memory first. |
| A bind mount made before the media is mounted shows an empty folder | `NO_MEDIA` while the drive is attached | Each job gets a new container, so it binds what is mounted at that moment. The docs say: attach first, then play. |

## Calls for Joe

1. **Where the write runs.**
   - A: a manual GitLab job on its own runner (this design).
   - B: an Ansible playbook the operator runs from the PXE VM.
   - C: a script on vet-git01 run over SSH.
   - **Recommend A.** The pipeline records who pressed play and when. It is one button, and it runs in the enclave with no management access.
   - If B or C: the runner and template change go away. The record is pushed with the same bot token from the PXE VM, and "operator" becomes the SSH user.
2. **Where the record lives.**
   - A: a new protected branch `transfers`, pushed by `media-bot` (this design).
   - B: the same branch as G5's build record.
   - C: an MR to `release` main per write.
   - **Recommend A.** It matches the `drops` and `vetting` ledgers, and a write needs no review. An MR adds a step to the easy path.
   - If B: the record joins G5's file layout, and G5's bot token is used. If C: Joe or a Maintainer merges each write.
3. **One bundle per trip.**
   - A: the job refuses media that holds anything (this design).
   - B: allow several bundles on one drive.
   - **Recommend A.** The import then has exactly one bundle to check, and a stale one can't be loaded by mistake.
   - If B: the media check covers only the new folder, and P1-F7-S2 must take a bundle name.

## Claude's calls

- **The mount-point check plus `MEDIA-ID`:** an empty mount folder looks like an empty drive.
- **`POSIX_FADV_DONTNEED` per file:** the check then reads the drive, and it needs no root.
- **`.partial`, then rename:** a half-written bundle can never look finished, to G1's script or to the import.
- **The job deletes only its own `.partial` folder:** a retry can start clean, and the erase stays with `-Wipe`. *Changed at pre-flight (2026-11-30): that includes a same-name folder left by a killed run (Ruling F6S3-partial), (B13).*
- **The manifest hash compared to the build record:** `sha256sum -c` alone can't catch a changed manifest.
- **512 MB memory cap:** the copy streams, and vet-git01 is tight.
- **Append-only records (`<bundle>/<stamp>.json`):** a second write of the same bundle is history, not an overwrite.
- **The log's last line is the next command:** the operator doesn't need to look it up.
