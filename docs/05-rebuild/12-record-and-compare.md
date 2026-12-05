# Stage 12: Record your build and compare; power down; teardown

## What this stage builds

This stage closes the build. You record what you made and compare it with the lab as built. You also learn to stop, start and remove the lab safely.

- **Hosts and services:** all eight VMs, in a safe stop and start order. The read-only `lab_health.yml` check follows a start.
- **Wins served:** it adds no new win. It shows all eight as one lab you can run again. They run from [win 1, Write down what we run](../01-overview/03-small-wins.md#win-1-write-down-what-we-run) to [win 8, Patch and prove it](../01-overview/03-small-wins.md#win-8-patch-and-prove-it).
- **Time:** a capture takes about 15 minutes. A GitLab snapshot takes under 30 minutes. Its two runs on 2026-12-04 started at 03:31 and 04:00 UTC, and no exact time was kept. The optional proof run in [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) takes up to four hours. That is because it waits for the quiet windows to pass. The compare itself is not measured. In a five-host test, each VM shut down in 5 to 15 seconds. After a start, `lab_health.yml` went green about 2 to 3 minutes later, while GitLab retried its sign-in. Teardown is not measured.

## Before you start

- **The stage before:** [stage 11](11-pilots-and-gate-1.md). All eight VMs must exist, because Start-Lab refuses to run if one is missing.
- **Shells:** the power scripts run in Windows PowerShell from the repo root. `lab_health.yml` runs on the PXE VM. `Start-Lab.ps1` looks for the lab copy in `~/supply-chain` only, and it must be current.
- **Nothing running:** Stop-Lab asks both GitLabs whether a CI job is running. It refuses if one is, or if it can't check.
- **A decision about the data:** teardown deletes the VMs and their disks. It can also delete the transfer media and the custody log. It can delete the PXE VM too, and that VM holds the lab secrets, the lab CA and the registry. Decide what to keep first.

## Steps

1. Record your build, then compare it with the lab as built.
   - **Why:** a rebuild is only proven when you can show that your lab matches the one this guide describes.
   - **Order.** Run [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) first and wait for it to end. Then run [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm). Never run both at once. [Step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm)'s proof makes pipelines and test data, and [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) would record them as changes.
   - **The GitLab side.** [Step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) records both GitLabs. It writes your GitLab files on the PXE VM to `~/supply-chain/.gitlab-snap/<gitlab-stamp>/out/snapshots/<your-date>/gitlab`. `<your-date>` is the UTC day of your run, not 2026-12-04. Each stage's compare section says which GitLab files to read.
   - **If you only compare,** skip two parts of [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm): the scan and the people list. They guard a commit to GitHub, and the scan also needs podman on the PXE VM.
   - **Record the rest of the lab.** Follow [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) on the PXE VM, from a current lab copy. Its first item, capture A, runs `as_built.yml`. It writes a folder named by the UTC time under `.as-built/`.
   - **The proof is optional here.** You can skip items 3 to 5 of [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm): the proof, capture B and the A-to-B compare. Stages 9 to 11 run the same checks one at a time. If you do run the proof, it needs the vars file `.as-built/proof-vars.json`, as the [tools README](../../lab/tools/as_built/README.md#3-proof-pxe-vm) shows. Find the values like this:
     - `vet_drops` and `records_drop` are drop names from the `vetting` branch of the `bundles` project. Pick one `-rpm` and one `-oci` drop that each have a verdict file. `records_drop` is an `-rpm` drop whose verdict came from the vetting schedule.
     - `snapshot_pipeline` is the number of an `acquire` pipeline that ran the `almalinux-10-baseos-snapshot` entry for real. The number is in the pipeline's URL. The nightly leaves that entry off (see [page 02](../03-as-built/02-dmz-acquire.md)), so unless you ran it, skip the proof.
   - **Time and windows.** Each tool has its own edges, because they guard different things.
     - Capture A refuses to start from 01:25 to 02:34 UTC, so a 15-minute run can't reach the 01:40 blackout. It also stops if tgta-import01 is busy.
     - [Step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) blocks only 01:40 to 02:35 UTC. Start it at :00 or :31 so no commit lands mid-run, and run it after that day's nightly has finished.
   - **Bring your capture to your PC.** The play prints `/work/.as-built/<stamp>`, which is a path inside the tools container. On the PXE VM the same folder is `~/supply-chain/.as-built/<stamp>`. Run this in Git Bash from the repo root. It needs the host-key step from [stage 8](08-target-a-and-media.md) item 4, and it uses the lab key and `BatchMode=yes`:

     ```bash
     SECRETS=../architecture-bootc-airgap/lab/.lab-secrets
     IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1 | tr -d '\r')
     mkdir -p .as-built
     ssh -o BatchMode=yes -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$SECRETS/known_hosts_windows -i $SECRETS/id_ed25519 labadmin@$IP 'tar cf - -C ~/supply-chain/.as-built <your-stamp>' | tar xf - -C .as-built
     ```

     Git ignores `.as-built/`. Your capture folder is then `.as-built/<your-stamp>`.
   - **Bring your GitLab files too.** Use the transfer items 1 to 3 in [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm), with `~/supply-chain` as the lab copy. Extract into an empty folder such as `.gitlab-snap/<gitlab-stamp>` in the repo, which Git also ignores. Your GitLab folder is then `.gitlab-snap/<gitlab-stamp>/snapshots/<your-date>/gitlab`.
   - **Your own Hyper-V files (optional).** Stages 2, 3 and 8 check `hyperv/vms.json` and `hyperv/switches.json`. `as_built.yml` doesn't make them. Make yours in Windows PowerShell from the repo root. The raw file goes in your temp folder, not the repo:

     ```powershell
     powershell -ExecutionPolicy Bypass -File lab/hyperv/Export-LabAsBuilt.ps1 -OutFile $env:TEMP\hyperv-raw.json
     python lab/playbooks/files/as_built_norm.py hyperv $env:TEMP\hyperv-raw.json --out-root .as-built/<your-stamp>
     ```

     You can also check by hand with `Get-VM` and `Get-VMSwitch`. The script hides your profile path and PC name.
   - **Diff it.** Run this in Git Bash from the repo root:

     ```bash
     diff -r -x measured -x .raw -x hyperv -x proof -x tasks.json -x README.md .as-built/<your-stamp> snapshots/2026-12-04/lab
     ```

   - **What the flags skip.** `measured` holds values that move. `.raw` is scratch space. `hyperv` and `proof` come from the Hyper-V export and the proof run, not from `as_built.yml`. `tasks.json` holds Nexus task ids and dates that are new on every build. `README.md` is the snapshot's own page.
   - **How to read the result.** The diff is not empty, even for a good build. Read each line against the [expected differences](#expected-differences). A line that is not on that list is a real difference unless it records what you did. Look at that file. If it is a real difference, fix your build, not the snapshot.
2. [Power down and bring up](../../lab/README.md#power-down-and-bring-up-windows) stops and starts the lab. It runs in Windows PowerShell.
   - **Why:** the lab doesn't have to run all the time. The PXE VM hands every other host its address by DHCP, so it goes off last and comes on first. Target A starts last and stops first, because nothing depends on it.
   - **Stop:** run `Stop-Lab.ps1`. It re-applies each VM's policy, checks for running jobs, and shuts each VM down gracefully. It never saves state.
   - **Start:** run `Start-Lab.ps1`. It starts the PXE VM, waits for SSH, `dnsmasq` and the registry, then starts the other seven in order. It ends with `lab_health.yml`, unless you pass `-SkipHealth`.
   - **Preview first:** both scripts take `-WhatIf`. It shows the plan and changes nothing.
   - **Record the PXE VM's host key once.** If you did the host-key step in [stage 8](08-target-a-and-media.md) item 4, it is already done, so skip this. If you did not, do it now, as in that item. `Start-Lab.ps1 -RecordPxeHostKey` accepts only the original lab's key fingerprint, so it fails on a lab you built yourself. The key is checked under the name `bootc-lab-pxe`, so the PXE VM's changing uplink address doesn't matter.
   - **Run the scripts like this,** in Windows PowerShell from the repo root. PowerShell 5.1 may refuse a plain `.\Stop-Lab.ps1`, so pass the policy flag, as the lab README does:

     ```powershell
     powershell -ExecutionPolicy Bypass -File lab\hyperv\Stop-Lab.ps1
     powershell -ExecutionPolicy Bypass -File lab\hyperv\Start-Lab.ps1
     ```

   - **Avoid the quiet windows.** A stop or a start is a change. See the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
3. [Teardown](../../lab/README.md#teardown) removes the lab. It runs in Windows PowerShell.
   - **Why:** it gives you a clean start, or gives the RAM and disk back.
   - **What it removes:** the seven supply-chain VMs and their folders. It does not remove the transfer media. Remove the media folder as well for a clean start, and that deletes the custody log.
   - **The PXE VM and the switch** go with the removal script from architecture-bootc-airgap, `architecture-bootc-airgap/lab/hyperv/Remove-BootcLab.ps1`. It asks before it deletes, unless you pass `-Force`.
   - **What the PXE VM holds.** The lab secrets, the lab CA and the registry with every image you built. Its disk held about 84 GiB on 2026-12-04. After it goes, you must rebuild all the images, and the lab secrets are gone unless you backed them up.
   - **It can't be undone.** Run it only when you mean it, and ask the lab's owner first if the lab isn't yours.

## What you should see

- **After a stop:** each VM is `Off`, in the order the script prints, with the PXE VM last. The exit code is 0.
- **After a start:** the PXE VM answers first. Each later host answers on its lab address in turn. `lab_health.yml` ends green, and the script prints the PXE VM's uplink address and the SSH and browser-tunnel commands.
- **After `-WhatIf`:** the plan prints and nothing changes.
- **After teardown:** `Get-VM` lists none of the seven hosts, and their folders are gone.

## Compare with the lab as built

Compare the lab's health with the lab as built. Capture your build first (item 1 under Steps).

- **The health summary.** `snapshots/2026-12-04/lab/proof/01-lab_health.txt` is the output of `lab_health.yml` before the proof, and `snapshots/2026-12-04/lab/proof/20-lab_health_end.txt` is the same check after it. Run `lab_health.yml` on your lab and compare. Every check should pass, with one known exception. Nexus's H2 request limit on vet-store01 ([#188](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/188)) can fail the check. It did not fail on 2026-12-04, and the lab snapshot README says any other failure is real.
- **The whole proof.** `snapshots/2026-12-04/lab/proof/SUMMARY.md` lists the 20 safe checks, with times and results. All 20 passed. The lab snapshot README says what each group of checks covers.

### Expected differences

Two builds of the same lab never match byte for byte. The [lab snapshot README](../../snapshots/2026-12-04/lab/README.md) and the [GitLab snapshot README](../../snapshots/2026-12-04/gitlab/README.md) say what moves from build to build. Where the READMEs don't say it, the item is marked, with the reason for it.

**Part one: lines the diff in item 1 under Steps shows.** The diff covers `hosts/`, `nexus/` and `versions/`. Expect lines in these files and no others:

- **Image digests in config and unit files.** The `.container` units under `hosts/*/files/etc/containers/systemd/` and the runner `config.toml` files name images by digest. `pins.json` lists six images you build yourself. Four appear in these files: `acquire-tools`, `intake-tools`, `release-tools` and `vet-tools`. The other two, `catalog-tools` and `import-tools`, show only under `versions/`, which the next bullet covers. All six carry your own digests. The play stops with "Pin it" until you write them into `lab/inventory/group_vars/all.yml`. (Not in either README. Why: each build prints a new digest, as the "Pin it" stop in [stage 5](05-dmz-gitlab.md) shows.) Digests of upstream images (`gitlab-ce`, `gitlab-runner`, `gitlab-runner-helper`, `almalinux-10-minimal`, `caddy`, `nexus3`) should match, because `all.yml` pins them. (Not in either README. Why: `versions/compare.txt` shows them as `MATCH` against the pins.) The registry image in `bootc-lab-registry.container` is also upstream, but no pin in `all.yml` covers it. It matches only if your architecture-bootc-airgap checkout is at the pin. (Not in either README. Why: `compare.txt` marks it `UNPINNED`.)
- **Digests in `versions/`.** `compare.txt`, `pins.json`, `running.json` and `bootc.json` hold the same digests. `bootc.json` also holds the booted image's digest and version and its `rollback` entry. Yours are your own, and the rollback depends on upgrades you have run. (Not in either README. Why: same reason as the item above.)
- **The `ROLES` line in `compare.txt`.** It holds the commit of bootc-airgap. It matches when your checkout is at the pin, and it differs if yours is not. (Not in either README. Why: the line is in the file, and [stage 1](01-bare-pc.md) asks for the pinned commit.)
- **Package lists.** `versions/rpm-bootc-lab-pxe.txt` and `versions/rpm-tgta-pilot01.txt` list what is installed. They differ when your base image is newer or older than the lab's. (Not in either README. Why: the lists are read straight from each host, and the image date moves.)
- **OS release and unit lists.** `hosts/*/os-release` names each host's OS version, and `hosts/*/units.txt` lists its services and whether each is on. Both move when your base image is newer or older than the lab's. (Not in either README. Why: both files are read straight from each host, like the package lists.)
- **Nexus task ids and start dates.** `nexus/vet-store01/tasks.json` and `nexus/tgta-import01/tasks.json` hold an id and a `startDate` for each task. Nexus makes them when it first starts, so they are new on every build. (Not in either README. Why: the files hold UUIDs and dates from late November.) The diff command in item 1 skips them with `-x tasks.json`. Take that flag out to see them.
- **Files that record what you did.** `hosts/tgta-import01/files/etc/caddy-nexus/alias.caddy` names the bundle you imported. The lab's is `target-a-2026.11-4`, and yours is your own. `versions/rpm-tgta-pilot01.txt` holds the nginx that the dnf pilot patched. The `tgta-pilot02` lines in `versions/` name the image the pilot upgraded to. So they differ if you did not run the image pilot. (Not in either README. Why: each file records a step of your own run.)

**Part two: what you may notice elsewhere.** The diff skips these, or they are not in the lab folder.

- **Times and stamps.** The capture folder's name and `measured/run.json` hold the UTC time of your run. In the GitLab snapshot, `snapshot.yaml` holds `started_at`, and each acquire record holds the nightly's `finished_at` and `age_hours`. See [How it was made](../../snapshots/2026-12-04/lab/README.md#how-it-was-made).
- **Ids and commit hashes.** Pipeline, job, merge request, runner and user ids differ in the GitLab snapshot. So do commit ids, because your history is your own. Only the newest merge requests, pipelines and jobs are kept, so which ones appear depends on the day. See [The limits used](../../snapshots/2026-12-04/gitlab/README.md#the-limits-used).
- **Measured values.** Everything under `measured/` moves: ports, disk, memory, blob counts and VM state. Two files there are empty, `measured/acquire01/containers-mem.txt` and `measured/tgta-pilot02/containers-mem.txt`. See [Check that a re-run found no change](../../snapshots/2026-12-04/lab/README.md#check-that-a-re-run-found-no-change) and [Redaction and the scan](../../snapshots/2026-12-04/lab/README.md#redaction-and-the-scan).
- **Hyper-V.** `hyperv/vms.json` and `hyperv/switches.json` come from the Hyper-V export, which `as_built.yml` doesn't run. `switches.json` lists every virtual switch on the PC. So yours may add or lack switches that are not the lab's, such as `WSL (Hyper-V firewall)`. Check only `bootc-lab` and `Default Switch`. (Not in either README. Why: the lab's own file lists switches that are not the lab's.)
- **The uplink address.** The PXE VM gets its uplink address from DHCP, so it changes. No snapshot file holds it, and the `Start-Lab.ps1` output shows yours. (Not in either README. Why: the [lab README's power section](../../lab/README.md#power-down-and-bring-up-windows) says the script prints it.)
- **Lines that are the same in both builds.** One `UNPINNED` line in `versions/compare.txt` is for the registry container on `bootc-lab-pxe`. No pin in `all.yml` covers that image, so the compare can't judge it. Three `INDEX.tsv` lines say `missing`: `/etc/firewalld/policies` on `bootc-lab-pxe`, and `/etc/containers/systemd` on `tgta-pilot01` and `tgta-pilot02`. Each is a folder the lab does not have. Yours should show the same, so the diff does not list them. See [Lines that are not routine](../../snapshots/2026-12-04/lab/README.md#lines-that-are-not-routine).

A line outside both parts is worth a look. A skipped step or other values in a run may be the cause.

## If it goes wrong

- **Stop-Lab refuses:** a CI job is running, or it can't check. Wait for the job, or use `-Force` if you accept the risk. `-Force` also turns off a VM that timed out.
- **A VM doesn't stop in time:** Stop-Lab leaves that VM and the rest running, and exits non-zero. GitLab, Nexus and tgta-import01 get 600 seconds. The others get 300.
- **Start-Lab stops at once:** a lab VM is Saved or Paused. A saved VM resumes with a stale clock and breaks TLS against the lab CA. Turn the VM off and start it again.
- **Start-Lab refuses before it starts anything:** a lab VM is missing. It points to [step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm), which creates the target A hosts.
- **Start-Lab stops at "dnsmasq active":** Start-Lab checks and doesn't heal. Restart `dnsmasq` on the PXE VM, then run Start-Lab again.
- **`Start-VM` fails:** often there isn't enough memory. Start-Lab says so and doesn't wait for that VM.
- **`lab_health.yml` shows "updating":** a bootc host is applying an update. Run it again in a few minutes.
- **`lab_health.yml` can't find a current copy:** the lab copy on the PXE VM is old. Copy it again, as in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows).
- **Deleting by mistake:** the README's teardown loop uses `Remove-VM -Force` and `Remove-Item -Recurse`, so PowerShell gives no prompt. The media folder holds the custody log, and nothing brings it back.
