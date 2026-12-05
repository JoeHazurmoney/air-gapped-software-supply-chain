# Stage 10: Promotion, the media write and the import

## What this stage builds

This stage moves vetted content across the second crossing. People approve it, and a build packs one bundle for target A. The bundle goes onto the transfer media. The import station loads it into target A's store.

- **Hosts and services:** vet-git01 runs the promote job, the release project, the bundle build and the media write. vet-store01 holds quarantine and approved. tgta-import01 holds the import station and target A's Nexus.
- **Wins served:** [win 5, Approve and promote](../01-overview/03-small-wins.md#win-5-approve-and-promote), [win 6, Pack a bundle per target](../01-overview/03-small-wins.md#win-6-pack-a-bundle-per-target) and [win 7, Import and serve](../01-overview/03-small-wins.md#win-7-import-and-serve).
- **Time:** the notes record short runs. A promote job took 4 to 13 seconds. One bundle build took about 70 seconds. The media write took 55 seconds and the media move 18 seconds.
  The import took about 11 minutes, almost all of it the load. Setup, approvals and waiting for merges take much longer and are not measured.

## Before you start

- **The stage before:** [stage 9](09-firewall-and-end-to-end.md). The end-to-end run must have passed. Its import MR must have been read and merged so that vetting ran on the drop.
- **Shells:** the plays run on the PXE VM, in `~/supply-chain`, through `lab/run-tools.sh`. The media moves run in Windows PowerShell from the repo root. Clicks happen in the vetting GitLab's web page.
- **Named approvers:** [step 22](../../lab/README.md#22-promotion-p1-f5-s1-vm) reads the approver list from the inventory. Someone on that list must be able to click the approve job. In this lab the list is `root`.
- **A fresh lab copy:** do [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) and [step 3](../../lab/README.md#3-register-the-hosts-on-the-pxe-server-vm) again before the media write. Then the PXE VM has the playbooks of the branch you are building.

## Steps

1. [Step 22](../../lab/README.md#22-promotion-p1-f5-s1-vm) makes the promote job and its runner. It runs on the PXE VM.
   - **Why:** content leaves quarantine only through one job that moves it by hash. It moves content only after a named person decides on the risky items.
   - **Order matters.** Run `nexus.yml` for vet-store01, then `promotion_job.yml`, then `gitlab_seed.yml` with `gitlab_seed_update` set to `["catalog","vetting"]`. It opens two MRs, and you merge both. The vetting MR may already be open from [stage 6](06-store-and-first-drop.md) or [stage 7](07-openshift-and-vetting.md). In that case the run adds a commit to it. Then run `promotion_checks.yml --tags setup`, and last `--tags separation`.
   - **What the README assumes:** the vetting job's image digest is already pinned, and the `vet-dev` account exists. `gitlab_checks.yml --limit vet-git01` makes that account, and stage 4 ran it. Run it again if the account is missing. The `separation` tag reads the vetting seed file, so run it after that MR merges.
   - **Who approves:** `promotion_approvers` in `lab/inventory/group_vars/gitlab_servers.yml` is `[root]`. So you click the approve job as root. Open the vetting GitLab through the SOCKS tunnel from [step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm) and sign in as root. The password is in the lab secrets folder on the PXE VM, in a file named for vet-git01.
   - **The OpenShift sets** are the [P1-F5-S2 block](../../lab/README.md#openshift-sets-p1-f5-s2-147) under the same README heading. You need it. Target A's manifest lists `ocp-operators`, and the first lock needs every unit approved, so the OpenShift set must be promoted.
     - Stage 7 item 3 already built and pinned `vet-tools`, and the `promotion_job.yml` run above pulls its digest. If you rebuilt `vet-tools` since then, pin the new digest in `lab/inventory/group_vars/all.yml`, then restart both runners.
     - Then run `promotion_checks.yml --tags ocp`. The approve click for the set needs a person on the approver list.
2. Release setup, between [step 22](../../lab/README.md#22-promotion-p1-f5-s1-vm) and [step 23](../../lab/README.md#23-write-a-bundle-to-the-media-p1-f6-s3-162), is a gap in the README's numbering. It runs on the PXE VM.
   - **Why it is here:** a bundle can't be written to the media until one has been built. The README says the bundle runner must be in place, and it gives no numbered step for it.
   - **The order**, from the headers of `release_job.yml` and `bundle_job.yml`, with every play on the PXE VM through `lab/run-tools.sh`:
     1. `release_tools` was already built and pinned in [stage 4](04-vetting-gitlab.md), because `gitlab.yml` needs it. If the pin is in `lab/inventory/group_vars/all.yml`, skip this. Otherwise run `built_images.yml -e built_image=release_tools` and pin the digest it prints.
     2. Run `gitlab.yml --limit vet-git01`. It makes the release project and its image variable.
     3. Run `release_job.yml -e release_schedule_active=false`. The schedule stays off until the job's code is on `main`.
     4. Run `bundle_job.yml`.
     5. Run `gitlab_seed.yml --limit vet-git01` with `gitlab_seed_update` set to `["release","manifests"]`. It opens two seed MRs. Merge both. The release MR may already be open from the seed run in [stage 7](07-openshift-and-vetting.md). If so, this run adds a commit to it.
     6. Run `release_job.yml -e release_schedule_active=true`. This turns the schedule on.
   - **Get a lock merged:** a bundle is built from a lock that has merged. Run `propose-locks`, by its schedule or the "Run pipeline" button. Read the bot's MR on `manifests`, then merge it. The [release README](../../lab/seed/release/README.md#for-a-targets-owner) says what the MR holds.
   - **Then build:** a person clicks `build-bundle:target-a` on the latest `manifests` pipeline. See [building a full bundle](../../lab/seed/release/README.md#building-a-full-bundle).
   - **Where the bundle name comes from:** the build makes a folder named for the bundle. The folder is in `/var/lib/sc-bundles` on vet-git01, such as `target-a-2026.11-3`. Read the name from a listing of that folder. Item 3 needs it for `BUNDLE`.
   - **The first lock needs every unit approved.** If one unit is still waiting, the bot fails with `NO_APPROVED_CONTENT` and opens no MR. See [the first lock](../../lab/seed/release/README.md#the-first-lock-needs-every-unit-approved) for the three ways out.
   - **Start a build only from :00 to :14 UTC.** Also avoid 01:10 to 01:14 and 02:00 to 02:14. The code refuses other times with `BUSY_WINDOW` and changes nothing.
3. [Step 23](../../lab/README.md#23-write-a-bundle-to-the-media-p1-f6-s3-162) copies the bundle onto the media and records it. It runs on Windows and the PXE VM.
   - **Why:** this is crossing 2. The media is a virtual disk that moves one way. The record on the `transfers` branch says the bundle was written and checked.
   - **Deploy first:** `media_job.yml`, then `media_job_checks.yml`, then `gitlab_seed.yml` for `release` with `gitlab_seed_merge=true`. The checks only read. The other two change things, so keep them out of the quiet windows.
   - **No change is a good result** for that `gitlab_seed.yml` run. If you already merged the release seed in item 2, it has nothing to do. It is not a failure.
   - **Attach the media only if it is not on vet-git01 yet.** Run `-Status` first. [Step 18](../../lab/README.md#18-transfer-media-crossing-2-p1-f0-s5-windows) may have left `m2` there already. `-Wipe` deletes the disk, so use it only on empty media.
   - **Record the PXE VM's host key first.** The move script refuses a host whose key it has not saved. If you did not do the host-key step in [stage 8](08-target-a-and-media.md) item 4, do it now. Do not turn the host-key check off.
   - **Your lab copy:** the script's default for `-PxeLabDir` is `~/supply-chain`, the folder that stage 2 made. Add `-PxeLabDir '~/<your lab copy>'` to each `Move-TransferMedia.ps1` call only if your copy is somewhere else. This is the same rule as in [stage 8](08-target-a-and-media.md).
   - **Play `write-media`** from the `release` project on vet-git01, with `BUNDLE` set to the bundle's name. A pipeline started by the API is refused. Use the web button or the `propose-locks` schedule.
   - **Move the media on** only when `transfers/<bundle>/` shows a record. If the log says "Do not move the media", stop. The bundle is on the media but not recorded.
4. [Step 24](../../lab/README.md#24-the-import-station-on-target-a-p1-f7-s2-vm) installs the import station and loads the bundle. It runs on the PXE VM and on tgta-import01.
   - **Why:** one checked, all-or-nothing load puts the bundle into a store that only the import account can write. Nothing that skipped the chain gets in.
   - **Needs first:** `nexus.yml` from [step 19](../../lab/README.md#19-target-as-local-store-p1-f7-s1-vm) and `transfer_media_hosts.yml` from the media step before it, on a fresh lab copy.
   - **Deploy twice:** run `import_station.yml`, then run it again. The second run must report `changed=0`.
   - **Then run the checks** in the order `setup`, `negative`, `rollback`, `record`. They write test data to the store and delete it afterwards.
   - **The real import:** the README gives `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. That form does not work as written from the PXE VM. The PXE VM may not resolve the name, as the README says for tgta-pilot01. Sudo on that host asks for a password, so `ssh` needs `-t`. The notes warn that an interrupted run is not rolled back, so run it under `systemd-run`. Run this on the PXE VM, as `labadmin`, with the lab key:

     ```bash
     ssh -t -i ~/bootc/lab/.lab-secrets/id_ecdsa -o UserKnownHostsFile=~/bootc/lab/.lab-secrets/known_hosts labadmin@10.77.0.140 sudo systemd-run --wait --pty /var/usrlocal/sbin/import-bundle
     ```

   - **The sudo password** is the lab admin password. It sits in the lab secrets folder on the PXE VM, in a file named labadmin-password. Never print it into a log. If `ssh` asks about a new host key, check that the address is 10.77.0.140 before you accept. `tmux` on the host is another way to survive a dropped connection. This command was assembled from the README and the inventory, and was not run on a fresh build.
   - **Quiet windows:** never run the checks from 01:40 to 02:35 UTC. The README still reads 02:20, which is wrong ([#201](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/201)). The [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) page gives the longer rule for everything else.

## What you should see

- **After [step 22](../../lab/README.md#22-promotion-p1-f5-s1-vm):** `promotion_checks.yml` passes with `--tags setup` and with `--tags separation`. Both playbooks report `changed=0` on a second run.
- **After the release setup:** a bundle named like `target-a-2026.11-3` sits in the staging folder on vet-git01. It has a record on the `builds` branch.
- **After [step 23](../../lab/README.md#23-write-a-bundle-to-the-media-p1-f6-s3-162):** `media_job_checks.yml` passes. A record appears under `transfers/<bundle>/`. `Move-TransferMedia.ps1 -Verify` prints "Custody log OK" and the chain is intact. tgta-import01 sees the disk, label `SC-M2`, and doesn't mount it.
- **After [step 24](../../lab/README.md#24-the-import-station-on-target-a-p1-f7-s2-vm):** the second `import_station.yml` run reports `changed=0`. The `negative` check refuses one changed byte with `HASH_MISMATCH` and leaves the store as it was. The real import ends with `imported`, and a second run says `already-imported`.

## Compare with the lab as built

Compare promotion, the bundle and the import with the lab as built. Capture your build first. Run [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) for the GitLab files. Run [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) for the rest of the lab, in the order [stage 12](12-record-and-compare.md#steps) item 1 gives. Below, "your GitLab folder" and "your capture folder" are the two folders that item names. Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). The GitLab snapshot holds each project as files, so compare shapes. Ids and times will differ (see the [expected differences](12-record-and-compare.md#expected-differences)).

**Running the checks.** Run each check on the PXE VM, from the lab copy in `~/supply-chain`. Use the command from the proof file's first lines. `promotion_checks.yml` and `media_job_checks.yml` touch vet-git01 and vet-store01. Keep them out of the quiet windows: :17 to :30, :47 to :58 and 01:40 to 02:35 UTC. `import_station_checks.yml` reads tgta-import01 only. Avoid 01:40 to 02:35 UTC and any running import. [`run_proof.py`](../../lab/tools/as_built/README.md#3-proof-pxe-vm) waits for all of this by itself.

- **Promotion.** `snapshots/2026-12-04/gitlab/vet-git01/promotions/` holds the promotions project, the index of approved content by SHA-256. Check that yours has `tree/approved/` and `tree/refused/`. File names are hashes, so compare the shape and not the names. `snapshots/2026-12-04/lab/proof/05-promotion.txt` is the output of `promotion_checks.yml`. Its first lines name the command that was run. Run the same one, then compare the recap: it should say `failed=0` for every host.
- **The bundle and the media write.** `snapshots/2026-12-04/gitlab/vet-git01/release/` holds the release project, which builds the bundle and writes the media. `snapshots/2026-12-04/gitlab/vet-git01/bundles/` holds the bundle records. Check that yours has the same branches and the same job names.
- **The media job.** `snapshots/2026-12-04/lab/proof/04-media_job.txt` is the output of the read-only `media_job_checks.yml`. Its first lines name the command that was run. Run the same one, then compare the recap: it should say `failed=0` for every host.
- **The import.** `snapshots/2026-12-04/lab/proof/10-import_station.txt` is the output of `import_station_checks.yml`, and `snapshots/2026-12-04/lab/nexus/tgta-import01/repositories.json` shows the repositories it loads. Check that yours has the same repositories.
- **Not in the snapshot.** The custody log and the import's journal line live on the media and on tgta-import01. The snapshot does not hold them, so read them on your lab.

## If it goes wrong

- **`NOT_AN_APPROVER` on the approve job:** the person who clicked is not on the approver list. This is the gate working. Change the list through a merge request that a Maintainer merges.
- **`APPROVER_MISMATCH`:** a job variable tried to name another user. The job reads who clicked from GitLab and ignores variables.
- **The vetting seed MR is not merged yet:** the `separation` checks read its file and will fail. Merge it, then run them again.
- **`BUSY_WINDOW` on the build:** you started outside :00 to :14, or inside 01:10 to 01:14 or 02:00 to 02:14. Wait and play it again. See the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
- **`NO_APPROVED_CONTENT`:** one unit has no approval. Pick one of the three ways out in the release README.
- **A killed build left a `.partial` folder:** read it, then delete it by hand. Play the job again with the same name, and the write job removes its own `.partial` folder first.
- **`PARTIAL`, `MANY_BUNDLES` or `BUSY` from the media move.** The media holds a half-written bundle, more than one bundle, or something is using the mount. Your own shell inside `/media/transfer` counts. Fix it and move again.
- **The move says "Do not move the media":** the bundle is on the media but has no record. Don't move it. Ask the lab's owner.
- **A write or a move during a quiet window:** don't. The media move also must not run while a CI job runs, or across 02:00 UTC. The [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) and the media-write notes in [page 08](../03-as-built/08-bundle-build.md#busy-windows-for-the-media-write) say why.
- **`COMMIT_FAILED` from the import:** the alias check failed and the old alias went back. The tags and raw files stay, so a second run says `already-imported`. Clean up by hand first. If the log says `ALIAS NOT RESTORED`, fix the alias file with `cat`, never `mv`.
- **`LOAD_FAILED` after an interrupted import:** an ssh drop or Ctrl-C skipped the rollback. The station's README has the clean-up steps. Run the next import under `systemd-run` or `tmux`.
- **`NOT_CLOSED` for a layer compressed with zstd:** the closure container has no `zstd`. The release build does, so rebuild the bundle there.
- **`run-tools.sh` won't run in a lab copy:** a `git archive` made on Windows drops the exec bit. Run it with `bash lab/run-tools.sh`, or `chmod +x` the scripts. See [page 06](../03-as-built/06-target-a-store.md) for the store's other limits.
