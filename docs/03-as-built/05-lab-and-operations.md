# 05. The lab and its operation

This page covers the lab itself: eight VMs on one Windows PC and how they are built. It also covers how the lab powers down and comes back, and how secrets are kept.

## What it's for

A lab built by hand and never written down carries risks. Nobody could rebuild a host the same way twice. A host meant to be cut off could keep a route to the internet without anyone noticing. A power cycle could lose data or leave services half started.

This page removes those risks for the proof of concept. Every host comes from code. A check proves the isolated hosts have no direct route to the internet. One script stops the lab safely, one starts it, and one health check says whether it came back. The stage pages say what each stage does. This page says what they run on.

## How it works

```mermaid
flowchart TB
  subgraph PC["One Windows PC, Hyper-V"]
    INET["Default Switch<br/>NAT, internet"]
    subgraph LAB["bootc-lab: private switch, flat"]
      PXE["bootc-lab-pxe 10.77.0.10<br/>PXE, registry, Ansible"]
      ACQ["acquire01 10.77.0.120<br/>DMZ"]
      DG["dmz-git01 10.77.0.121<br/>DMZ GitLab"]
      VG["vet-git01 10.77.0.130<br/>enclave GitLab"]
      VS["vet-store01 10.77.0.131<br/>Nexus, data disk"]
      subgraph TA["Target A: no uplink, no default route"]
        TI["tgta-import01 10.77.0.140<br/>import station, data disk"]
        TP1["tgta-pilot01 10.77.0.141<br/>package-mode pilot"]
        TP["tgta-pilot02 10.77.0.142<br/>bootc pilot"]
      end
    end
  end
  PXE -->|"uplink NIC"| INET
  ACQ -->|"uplink NIC"| INET
  PXE -->|"lab NIC: DHCP, PXE, Ansible over SSH"| ACQ
  PXE --> DG
  PXE --> VG
  PXE --> VS
  PXE --> TI
  PXE --> TP1
  PXE --> TP
  PS["Start-Lab.ps1, Stop-Lab.ps1<br/>run on Windows"] -.->|"Hyper-V"| PC
  VG ==>|"m2 disk: deliver, no wipe"| TI
  TI ==>|"m2 disk: return, wiped"| VG

  classDef target fill:#d9ead3,stroke:#38761d,color:#000
  class TI,TP1,TP target
```

The green boxes are target A: two hosts from P1-F0-S2, and tgta-pilot01 from P1-F0-S3, built and checked live on 2026-11-27. They have no arrow to the internet. Firewalld on each host refuses every enclave but its own (see Limits). The thick arrows are not network traffic. They show where the transfer media, the disk `m2`, can move (P1-F0-S5). It is attached to one VM at a time, so nothing crosses the switch. The design for target A's content is in [the story's design](../superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md).

The summary `lab_health.yml` printed on the healthy lab with target A built, recorded for P1-F0-S2 on 2026-11-26:

```text
HOST           STATE     PROBLEMS
acquire01      ok        -
vet-git01      ok        -
dmz-git01      ok        -
vet-store01    ok        -
tgta-import01  ok        -
tgta-pilot02   ok        -
No host FAILED
```

**The hosts.** Sizes come from the host table in `lab/README.md`. The inventory is `lab/inventory/hosts.yml`. There are eight VMs: the PXE VM and seven hosts. `lab_health.yml` checks the seven hosts and leaves out the PXE VM.

| Host | Role | RAM | Disks | Internet path |
|---|---|---|---|---|
| bootc-lab-pxe | PXE, registry, Ansible control node | 4 GB | not listed | Yes, through the Default Switch |
| acquire01 | DMZ: runs the acquire jobs ([02](02-dmz-acquire.md)) | 2 GB | 200 GB | Yes, an uplink NIC |
| dmz-git01 | DMZ GitLab | 6 GB | 100 GB | None |
| vet-git01 | Enclave GitLab ([01](01-control-plane.md), [03](03-crossing-1-and-intake.md), [04](04-vetting-recheck.md)) | 7 GB | 100 GB | None |
| vet-store01 | Enclave Nexus: quarantine and the intake | 6 GB | 60 GB, plus 200 GB data | Proxy only, to two Sonatype hosts ([03](03-crossing-1-and-intake.md)) |
| tgta-import01 | Target A import station. It holds target A's Nexus ([06](06-target-a-store.md)) | 5 GB | 60 GB, plus 100 GB data | Proxy only, to two Sonatype hosts ([06](06-target-a-store.md)) |
| tgta-pilot01 | Target A package-mode pilot: a plain AlmaLinux 10.3 install, not a bootc image. It was patched with dnf from a bundle, and the runner installed from one (P1-F8-S1, 2026-11-30). Built 2026-11-27. | 2 GB (4 GB to install) | 40 GB | None |
| tgta-pilot02 | Target A bootc pilot. It will upgrade from target A's registry (P1-F8) | 2 GB (4 GB to install) | 40 GB | None |

**How a host is built.** The lab has one private switch, `bootc-lab`. The PXE VM serves DHCP, a registry and Kickstart files. `New-SupplyChainVm.ps1` creates a blank Hyper-V VM from a per-host preset. The VM PXE-boots and installs the `bootc/server:stable` image from the lab registry, with no keyboard input. The bootc-airgap project supplies the PXE role. This repo pins it by commit in `lab/fetch-roles.sh`.

**How a host is configured.** Ansible runs from the PXE VM through `lab/run-tools.sh`. Two inventories are layered. The bootc-airgap one comes first, then this repo's, and the later one wins. This repo owns the PXE host list.

**Isolation.** An isolated host gets no uplink NIC at all. The PXE DHCP gives no router and no DNS. `lab/playbooks/isolated.yml` checks, from the PXE VM, that each isolated host has one NIC and no default route. It also checks that `quay.io` and `1.1.1.1:443` are unreachable. The second probe proves there is no route, not only no DNS. This covers the hosts in the `isolated` group. These are the vetting hosts, dmz-git01 and target A (tgta-import01, tgta-pilot01 and tgta-pilot02, range 10.77.0.140 to .149). acquire01 is not in that group, because it has an uplink. The one exception is vet-store01's telemetry proxy ([03](03-crossing-1-and-intake.md)).

**Host mode.** `lab_host_mode` is `image` for every host, and `package` for the `package_mode` group, which holds tgta-pilot01. Image hosts get the bootc and rootless podman checks. A package host gets eight other checks instead, in `lab/playbooks/tasks/package_host_checks.yml`. It did not boot an image. It is AlmaLinux 10.3, and `rpm` works. Dnf lists no enabled repo, and the vendor repo files are kept but off. Nginx is at the three old builds, and the dnf cache timer is off. Gnupg2 and firewalld are there. `lab_health.yml` skips the bootc reads for it. The pilot installs by Kickstart from a fixed repo on the PXE VM. The command `lab/tools/pilot-install-repo.sh remove` deletes that repo once the host is up. That repo is a path around the chain, so it exists only for the install.

**Power.** Two PowerShell scripts run on Windows, because Ansible can't drive Hyper-V.
- **`Stop-Lab.ps1`** refuses if a CI job is running on either GitLab. It shuts the VMs down gracefully, target A first and the PXE VM last, and never saves state.
- **`Start-Lab.ps1`** starts the PXE VM first and waits for it. It starts the other seven one at a time, with target A last. It refuses a Saved or Paused VM, then runs `lab/playbooks/lab_health.yml` on the PXE VM.
- **`lab_health.yml`** is read-only. It checks, per host, that it answers and that its clock is within 30 seconds of the PXE VM's. It also checks that services and runners are up. A host applying a bootc update shows `updating`, not `FAILED`.

**Transfer media (crossing 2).** The media is one dynamic 64 GB VHDX, `m2`, in `%USERPROFILE%\HyperV\supply-chain\media\`. It holds XFS with the label `SC-M2`. At SCSI controller 0, location 2, it is attached to one VM at a time. `Move-TransferMedia.ps1` is the only tool that moves it, and `TransferMedia.ps1` holds its rules.
- **Allowed moves.** Vetting to target A needs no `-Wipe`. Target A back to vetting needs `-Wipe`, which deletes the VHDX and makes a new empty one. The first creation, in vetting, needs `-Wipe` too. Every other move is refused, with the allowed ones named in the message.
- **Order of a move.** The script checks every VM first. It confirms the media is on exactly one VM and the destination's slot 2 is free. It runs the guest step `release` on the source, and only then detaches the disk. It attaches the disk, writes the custody line, runs `arrive` on the destination, and on a wipe runs `format`. It refuses a source VM that is not Running or Off.
- **Guest steps.** They are `lab/playbooks/transfer_media_guest.yml`, run through the PXE VM's Ansible, never by SSH from Windows. Each ends with a `MEDIA_RESULT` line that the script reads. `release` refuses on a `.partial` folder or more than one bundle, hashes `BUNDLE-MANIFEST`, and unmounts the disk. Users see the mount at `/media/transfer`, with `nodev,nosuid,noexec`. It is read-write on vet-git01 and read-only on tgta-import01. The unit is `run-media-transfer.mount`, named for the real path `/run/media/transfer`, because `/media` is a link to `run/media`.
- **Custody log.** `custody.jsonl`, beside the VHDX, has one JSON line per move. Each line names the bundle by the SHA-256 of its manifest, and holds the SHA-256 of the line before it. `Move-TransferMedia.ps1 -Verify` walks the chain. A failed move writes no line. It adds a line to `custody-errors.log` and says where the media is now. If `arrive` or `format` fails after the attach, the line stays, because the media has moved.
- **Operator steps** are in section 18 of `lab/README.md`: create, deliver, return, `-Status`, `-Verify` and `-WhatIf`.

**Secrets.** No secret is in this repo. Passwords and tokens are made on first use in a directory on the PXE VM (`lab_secrets_dir` in `lab/inventory/group_vars/all.yml`). The directory is `/bootc/lab/.lab-secrets` in the tools container, as `all.yml` sets it. The README writes it as `~/bootc/lab/.lab-secrets` under the lab admin's home. It belongs to the bootc-airgap checkout there, not to this repo. The repo records no owner or mode for it, so who can read those files isn't recorded in the repo. Each GitLab has its own set of files. dmz-git01's names start with `dmz-git01-` (`gitlab_secret_prefix`). vet-git01's prefix is empty, because it predates the prefix.

## Quiet windows

The lab has times when nobody should change anything. They are in UTC. They repeat every day, and the table lists them.

| Window (UTC) | What runs | Rule | Lab only? |
|---|---|---|---|
| :47 to :58, every hour | The hourly vetting job on vet-git01 | No changes, merges, installs, plays or check runs. | Mostly. It exists for the host's small memory. |
| :17 to :30, every hour | The hourly intake job | The same. | Mostly. It keeps hand-run proof evidence apart from intake. |
| 01:40 to 02:35, every night | The nightly jobs and Nexus upkeep | The same. | No. Production needs a real guard too. |
| :00 to :14, every hour | Nothing fixed | The only time a bundle build may start. Not 01:10 to 01:14, and not 02:00 to 02:14. | Partly. The real need is below. |

**Why they exist.** The lab's hosts are small. vet-git01 has 7 GB of memory, and GitLab shares it with the jobs. A hand-run proof or a play at the wrong minute can starve a job. A bundle build also needs about 1.5 GiB for itself ([08](08-bundle-build.md)). So the lab keeps its changes out of the minutes when jobs run.

The vetting window (:47 to :58) and the intake window (:17 to :30) are mostly there because of the lab. The vetting window protects the small, shared memory on vet-git01. The intake window keeps a hand-run proof's evidence from mixing with intake's own writes. A larger host and automated proofs would not need them. The bundle build's start rule is partly the same. Its real need is to not run beside a job that changes the same thing.

**Two numbers for the night.** The nightly quiet window runs from 01:40 to 02:35. It is for people, and it covers the Nexus cleanup at 02:25 and the compaction at 02:30. The build's code refuses a start from 01:40 to 02:20, and for 30 minutes before that. That is the code's start rule. The two never clash, because the build may start only from :00 to :14. So no start is allowed from 02:15 to 02:59 anyway.

**Who enforces them.** People and docs do, and the system does not. The bundle build checks its own start time. Nothing else does. The media write is also a rule for people, and its job checks no window. See [Busy windows for the media write](08-bundle-build.md#busy-windows-for-the-media-write).

**What they ban.** Changes, merges, installs, plays and check runs. They do not ban read-only calls. A call that only reads is fine at any minute. A read that triggers work is not read-only.

**It is not only a lab issue.** The nightly window protects the store from two jobs that change it at once. Two jobs that change the same store need a real guard, such as a lock the system holds. A written rule is not one. Production needs that guard too.

Issue [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158) is the Phase 2 work to replace these windows with enforced controls.

## Key decisions

- **bootc images, PXE, and Ansible from one VM.** Hosts then change by image, not by `dnf` on the host. A rebuild is a re-install, not a repair. The PXE VM is one place to run everything from.
- **Isolation comes from having no uplink.** A NIC left disconnected could be plugged in by mistake. No NIC means nothing to plug in. The firewall between zones is a separate layer. This check proves the uplink is absent and passes without it.
- **The check probes a public IP, not only a name.** A name lookup fails with no DNS, so it would pass even if a route existed.
- **The data disk is apart from the OS.** Day-1 formats it only if it is empty and the exact expected size. It never reformats a disk that already has a filesystem. The installer picks its disk by SCSI slot too ([#91](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/91)). Every Kickstart names slot 0, so a reinstall leaves the data disk on slot 1 alone.
- **The data disk is named by its SCSI slot, not by `/dev/sdb`.** The kernel's `sdX` names can swap between boots. After tgta-import01's first reboot the 100 GB data disk was `sda`, and the check stopped before it touched any disk. The inventory now gives each data disk as `/dev/disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:1`. That is the slot where `New-SupplyChainVm.ps1` attaches it. The play `isolated.yml` resolves it each run.
- **PowerShell controls the VMs. Ansible checks the hosts.** Ansible can't drive Hyper-V. Checking from PowerShell would copy the inventory and the credentials into a second place.
- **The PXE VM goes down last and comes up first.** Every lab host takes its address by DHCP from it. Target A starts last and stops first, because nothing depends on it.
- **A small VM installs with more memory than it runs with.** A network install needs about 3 GB. So each new VM is created with the larger of 4 GB and its run size. `-ApplyRunMemory` then drops tgta-pilot02 to 2 GB.
- **Start-Lab checks and does not heal.** A self-healing script would hide a fault like a stopped `dnsmasq`.
- **VM start is `Nothing` and stop is `ShutDown`.** Both scripts re-apply this each run. The lab never starts itself, so a Windows restart can't bring VMs up in the wrong order.
- **Secrets are generated per GitLab and per account.** A stolen DMZ secret can't open the enclave's GitLab. Each Nexus account has its own role and password file, listed in `lab/inventory/group_vars/nexus_servers.yml`.
- **At `main`, secrets reach jobs by runner and variable rules.** The acquire runner is locked and takes protected refs only. CI variables that hold secrets are protected and masked. Each has an environment scope, so only the jobs that need it get it. The checks in `lab/playbooks/acquire_runner_checks.yml` fail if any rule is broken.
- **The media moves as a disk, and returns only as a new one.** A copy over the network would need a path between zones. A disk can only be in one place. The way back deletes the VHDX, so no byte from target A reaches vetting.
- **The guest lets go of the disk before Hyper-V does.** A hot-remove of a mounted XFS can hang the guest. So `release` checks and unmounts first, and the script detaches only after `release` says ok.
- **One script owns the rules.** `Test-TransferMove` is the only place that says which moves are allowed. The playbook's format step refuses anything but the slot-2 disk of the expected size on the writer host.
- **A wipe is proven by the new filesystem, not by the file's dates.** NTFS gave the recreated VHDX its old creation time. That is because a file recreated within 15 seconds of a delete gets it back. The write time and the filesystem UUID were new, and the guest listing showed the old bundle gone. So the check is the UUID and the listing.
- **The custody log is chained, not signed.** It finds a changed line in the middle. It can't find a change to the last line, because nothing after it holds that line's hash. Whoever can write the file can rewrite the whole chain. The lab accepts that.
- **The guest steps print their result as one JSON line.** The script sets `ANSIBLE_CALLBACK_RESULT_FORMAT=json`, because the default format folds long lines and the line couldn't be read back.
- **The reasons and options are in the stories' design notes:** [the power design](../superpowers/specs/2026-11-22-p1-f0-s6-lab-power-design.md), [the transfer media design](../superpowers/specs/2026-11-27-p1-f0-s5-transfer-media-design.md).

## Snapshots of the lab as built

A snapshot is a readable copy of the lab on one day. The GitLab part is in `snapshots/2026-12-04/gitlab/` (PC-F1-S1, [#186](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/186)). It holds both GitLabs and all 9 projects. Each project has its default branch as plain files and a git bundle with every branch and tag. It also has the settings, and the newest merged merge requests, pipelines and job logs. The rest of the lab is in `snapshots/2026-12-04/lab/` (PC-F1-S2, [#187](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/187)). It holds config files from all eight lab hosts and the setup of both Nexus stores. It also holds the versions, measured facts, and Hyper-V's view of each VM. It also holds the output of a proof run.

**Why it only reads.** The playbook sends `GET` requests and runs `git clone`. It never starts a pipeline and changes nothing on either GitLab. Only 01:40 to 02:35 UTC is blocked. Start at :00 or :31 so no commit lands mid-run. Reads in the hourly windows are fine.

**Four layers keep secrets out.**
1. Answers that can carry a value stay in memory with `no_log`. They never reach a file in the snapshot or the work folder.
2. The helper keeps only fields on an allow-list. A field GitLab adds later is dropped, not copied.
3. Job logs are cut, and token shapes, URL passwords, auth headers and key blocks are removed.
4. `lab/tools/secret_scan/scan.sh` runs gitleaks and a search for every lab secret value. A snapshot is committed only after `SCAN CLEAN`.

**Run it again.** On the PXE VM, from a fresh lab copy (README step 2), run `lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml`. Then scan the folder it names, read the people list, and copy the files into the repo by hand. [README step 30](../../lab/README.md) has the commands.

**What the people list is for.** Git history holds names and email addresses. The play prints each one. An address not on the approved list does not fail the play, but its last message says to ask first. The person running it stops there and asks the owner before copying anything. The run on 2026-12-04 listed the 14 approved entries and no others.

**The lab part: what it records.** The play `lab/playbooks/as_built.yml` reads each host and writes one `INDEX.tsv` per host. Each line names a file looked for, what happened to it, and how many values were redacted. A deny list and a redactor keep keys, tokens and passwords out. Tests list every module the play may use. So a later edit that adds a write is caught before a live run.

**The lab part: the proof run.** `lab/tools/as_built/run_proof.py` runs 20 safe checks and writes `proof/SUMMARY.md`. They are the lab's own check playbooks. The 4 steps that write test data also clean it up. Each step waits for the quiet windows by itself.

**What the run on 2026-12-04 found.**
- Capture A ran at 04:17 UTC and capture B at 05:01. The proof passed 20 of 20 steps in about 40 minutes. It waited out the :17 and :47 quiet windows.
- The A-to-B diff was empty. The lab did not change, and the proof left nothing behind.
- One line in `versions/compare.txt` is `UNPINNED`: the registry image on bootc-lab-pxe is not in the repo's pins. It is an open item, not a failure.
- Three folders were not there, and `INDEX.tsv` says `missing`: `/etc/firewalld/policies` on bootc-lab-pxe, and `/etc/containers/systemd` on tgta-pilot01 and tgta-pilot02.
- The `lab_health` check on Nexus's request limit ([#188](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/188)) can fail. It did not that day, and steps 1 and 20 passed.
- tgta-pilot01 has no runner, so its runner config is 98 bytes with no token. A check built for a runner config flagged it. A second check, which looks for any token that is not redacted, found none.
- The first live run showed a bug in the play's last summary. It said "none" for the files that were not saved, though three were missing. The cause was `fileglob`, which can't match a folder in the middle of a path. A `find` task now lists the `INDEX.tsv` files, and a test guards it.

**Run it again.** On the PXE VM, from a fresh lab copy (README step 2), run `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml`. [Step 31 in the lab README](../../lab/README.md) has the full commands, and `lab/tools/as_built/README.md` says how to compare two captures.

## What was proven

Proven means a check ran on the lab and the result was recorded. For the rows below, the record is the body of the cited pull request.

| Claim | Proof | What it asserts | PR |
|---|---|---|---|
| acquire01 installs by PXE and passes its checks | `lab/playbooks/acquire.yml`, run from the PXE VM | `failed=0`. The second run reported `changed=0`. After a reboot the uplink came back, and rootless `podman` worked. (PR #1, Testing) | [#1](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/1) |
| The vetting hosts have no direct route out | `lab/playbooks/isolated.yml` | Runs 2 and 3 passed on both hosts with `changed=0`. The name lookup failed, and `1.1.1.1:443` had no route. (PR #11, How it was checked.) PR #11 predates the telemetry proxy in PR #40, so this row does not cover that proxy. | [#11](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/11) |
| The data disk survives a reboot | Reboot of vet-store01, recorded in PR #11 | The disk (199.9 GB), labelled `blobstore`, was mounted at `/var/lib/blobstore` again. | [#11](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/11) |
| Target A's two hosts install from presets and pass the isolation checks | `New-SupplyChainVm.ps1` for each host, then `lab/playbooks/isolated.yml` from the PXE VM | Both PXE-installed `bootc/server:stable` with no keyboard input, about 80 seconds each. A second run on `target_a`, then one on all five isolated hosts, reported `failed=0` and `changed=0`. Each host has one NIC, on `bootc-lab`, and no default route. (Issue #88, 2026-11-26) | [#88](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/88) |
| tgta-import01's data disk survives a reboot | Reboot of tgta-import01, then `isolated.yml` | The 100 GB disk, labelled `blobstore`, was mounted at `/var/lib/blobstore` again. This held though the kernel had swapped its name (see Key decisions). (Issue #88) | [#88](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/88) |
| Target A joins the power scripts and the health check | `lab_health.yml`, and `Start-Lab.ps1` and `Stop-Lab.ps1` with `-WhatIf` | `lab_health.yml` showed all six hosts `ok`. Both scripts listed all seven VMs in the new order and exited 0. (Issue #88) | [#88](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/88) |
| The package-mode pilot installs from a fixed repo, then the repo is removed | `pilot-install-repo.sh build`, `package_pilot_media.yml`, `pxe_hosts.yml`, `New-SupplyChainVm.ps1 -Name tgta-pilot01`, then `isolated.yml` and `lab_health.yml` | The build fetched 335 signed RPMs (554 MB) and its dry run resolved with no network. The install took about 3 minutes and, once the repo had `grub2-tools-extra`, needed no keyboard input. `isolated.yml` ran twice on all six isolated hosts with `failed=0` and `changed=0`. tgta-pilot01 printed `package checks: 8 of 8 passed`. That means not an image host, AlmaLinux 10.3, and no enabled repo. It also means vendor repo files kept but off and the dnf timer off. It means the three nginx 1.26.3-16.el10_3.1.alma.3 builds are present, and gnupg2 and firewalld are on. `lab_health.yml` showed seven hosts `ok`, with tgta-pilot01 as `package mode`. After `remove`, both URLs returned 404 and the checks still passed. (Issue #105, 2026-11-27) | [#105](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/105) |
| The catalog lacks two packages a package host needs | `lab/tools/pilot-closure.sh` | With the pilot's own rpm database as the baseline, `check_closure.py` reported two `CLOSURE_MISSING` errors: `oniguruma-6.9.9-7.el10` (jq's library) and `tar-2:1.35-13.el10_2` (gitlab-runner). A minimal install has neither, and the bootc baselines do. The real catalog was not changed in that issue. Catalog change #111 later added both, and the runner installed on the pilot from bundle `target-a-2026.11-4` on 2026-11-30 (P1-F8-S1). (Issue #105) | [#105](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/105) |
| The lab stops and starts safely | A full stop and start cycle, then `lab/playbooks/lab_health.yml` | Health was green with exit 0. GitLab and Nexus data counts were the same before and after. (PR #39, Proof so far) | [#39](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/39) |
| A Windows restart is safe | The same cycle, run across a restart of the PC | The VMs stayed off. `dnsmasq` started by itself. `lab_health.yml` was green. SSH worked after the PXE VM's address changed. (PR #39, AC5) | [#39](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/39) |
| The existing checks pass after a cycle | `gitlab_checks.yml`, `nexus_checks.yml`, `acquire_runner_checks.yml`, `intake_reach_checks.yml` | All four passed after the cycle and after the restart. (PR #39) | [#39](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/39) |
| m2 is created and mounted in vetting | `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`, then `blkid`, `findmnt` and `Get-VHD` | The disk is Dynamic with a 64 GB maximum. It holds XFS with the label `SC-M2`, mounted read-write at `/run/media/transfer`. `MEDIA-ID` says `m2`. Custody line 1 has `from` null and `prev_sha256` of 64 zeros. (Issue #106, 2026-11-28) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The media moves to target A and is read-only there | `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`, then `systemctl start run-media-transfer.mount` | Custody line 2 holds the manifest hash `9398a559…37231`, which equals `sha256sum BUNDLE-MANIFEST`. The mount options start with `ro`. `sha256sum -c` passed for both files. `touch` failed with "Read-only file system". (Issue #106) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The media is on one VM at a time | A sweep with `Get-VM`, `Get-VMHardDiskDrive` | Only tgta-import01 held m2, at SCSI controller 0, location 2. (Issue #106) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| A half-written bundle stops the move | The deliver, with `target-a-test-1.partial` on the media | Refused with `PARTIAL`. m2 stayed mounted on vet-git01, and no custody line was written. (Issue #106) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The way back needs a wipe, and a wipe is a new disk | `-To vet-git01` without `-Wipe`, then with it | The first was refused and m2 stayed put. The second left only `MEDIA-ID` on a new filesystem (new UUID). The file was 138,412,032 bytes. Custody line 3 records the wiped bundle. (Issue #106) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The custody chain holds | `Move-TransferMedia.ps1 -Verify` | Three lines, chain intact. (Issue #106) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The media mounts again after vet-git01 restarts | A reboot of vet-git01 alone, then `systemctl is-active run-media-transfer.mount` | The unit was `active`, m2 was mounted read-write, and `MEDIA-ID` said `m2`. GitLab answered `/users/sign_in` with 200, and its container was healthy. (Issue #106, 2026-11-28 00:05 UTC) | [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106) |
| The zones are on, on all seven supply-chain hosts (2026-11-28) | `lab/playbooks/enclave_firewall.yml`, host by host after `bootc upgrade` and a reboot | Server image `10.2-lab.1.1` (digest `sha256:8c6c8802...cfde6`) reached six hosts, and tgta-pilot01 took the zones in package mode. Each first run changed 9 to 13 tasks, and every rerun reported `changed=0`. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| Each host kept working with its zones on (2026-11-28) | `nexus_checks.yml`, `gitlab_checks.yml`, `acquire_runner_checks.yml`, `target_store_checks.yml`, `telemetry_proxy_checks.yml` | vet-store01 `nexus_checks` ok=64, both before and after a reboot. vet-git01 and dmz-git01 `gitlab_checks` passed. acquire01 `acquire_runner_checks` ok=89. tgta-import01 `target_store_checks` passed on every tag, ok=50. `telemetry_proxy_checks` passed twice. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| The off switch works and comes back (2026-11-28) | `enclave_firewall.yml -e lab_enclave_firewall=false`, then the play again, on tgta-pilot02 | The off form changed 6 tasks. The NIC was back in `public`, and the files, the table and the unit were gone. A second off run changed nothing. The play on again changed 11 tasks, and the run after that changed none. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| The firewall survives a reboot (2026-11-28) | Reboot of vet-store01, then `enclave_checks.yml --tags acquire01,route` | `sc-enclave-nft.service` loaded the table at boot, and the checks passed. The reboot took 19 seconds. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| The lab keeps its hourly work with the zones on (2026-11-28) | The hourly `intake` and `vetting` schedules on vet-git01 | Intake pipelines 665, 669 and 671 and vetting pipelines 664, 666, 670 and 673 succeeded while the zones were on. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| The GitLab snapshot of both labs is sound and clean (2026-12-04) | `lab/playbooks/gitlab_snapshot.yml`, run twice from the PXE VM, then `lab/tools/secret_scan/scan.sh` and `gitlab_snapshot.py compare` | Run 1 started at 03:31 UTC and run 2 at 04:00 UTC. Each had `failed=0`, `CHECK OK: 763 files`, no `FAULT`, and `SCAN CLEAN`. Run 2 is about 17 MB. Its people list was the approved 14. The compare showed four `DIFF` lines, all in vet-git01's `vetting` project. Vetting pipeline 1344 ran between the runs, so each is new lab activity. The files matched their `SHA256SUMS` on Windows, and all 9 bundles verified. (Issue #186) | [#186](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/186) |
| The rest of the lab is recorded, and a proof run leaves it unchanged (2026-12-04) | `lab/playbooks/as_built.yml` (captures A and B) and `lab/tools/as_built/run_proof.py`, run from the PXE VM, then `lab/tools/secret_scan/scan.sh` | Both captures ended with `failed=0` and `compare.rc` 0. The proof passed 20 of 20 steps in about 40 minutes. The A-to-B diff was empty, so the proof left nothing behind. The scan said `SCAN CLEAN`. One `UNPINNED` image and three `missing` folders are listed in the snapshot. (Issue #187) | [#187](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/187) |

The transfer media proof ran on 2026-11-28 from 00:01 to 00:16 UTC, with real VMs. The host setup, `transfer_media_hosts.yml`, changed things on its first run and reported `changed=0` on the second. The Pester suite had 153 tests passing, and the Python lab tests had 30 passing and 1 skipped. The bundle was a stand-in, `target-a-test-1`, with two small files and a manifest. The real bundle went through in P1-F6-S3 ([08](08-bundle-build.md)).

The live run corrected three things in the earlier text, and the design note says so too. A wiped, formatted m2 is about 132 MB, not a few MB. That is because a fresh XFS on 64 GB writes that much metadata. `Get-VHD` reports 512-byte logical sectors, not the 4 KiB the design first said. The refusal for a half-written bundle said its advice twice. That last one is fixed in the script.
Target A's memory was measured on 2026-11-26. Windows had 18.4 GB free before the installs and 12.1 GB after both VMs were running. At rest, `free -m` showed 494 MB used of 4,654 MB on tgta-import01. It showed 392 MB used of 1,639 MB on tgta-pilot02, so the 2 GB run size is not tight. tgta-pilot02 installed at 4 GB, and `-ApplyRunMemory` then shut it down cleanly and restarted it at 2 GB.

The scripts have Pester tests in `lab/hyperv/tests/`. All system calls are mocked. GitHub CI doesn't run them, because Pester runs only on Windows. `catalog.yml` runs the catalog, acquire and `lab/tests` unit tests. `superpowers.yml` (from #90) runs the unit tests for the script that copies designs and plans into the vault. PR #39 records 18, 23 and 21 passing. They are not live proof.

The cycle found two faults, both fixed in PR #39. `dnsmasq` stayed down after a cold boot of the PXE VM, because its interface didn't exist yet. A hidden byte-order mark broke a script sent over SSH.

## Lab versus production

| Part | In the lab | In production (from the project's plans and docs, not code) |
|---|---|---|
| Operating system | AlmaLinux 10.2, standing in for RHEL 10.2. The README says moving to RHEL changes the base image and boot ISO only. | RHEL with a subscription. |
| Zone separation | One flat private switch, with firewalld on each host. A host accepts its own enclave and the management address, plus two named flows from acquire01. | Separate networks, with a firewall allowing one flow. |
| Secrets store | Files in a directory on the PXE VM. | A vault inside each zone. |
| Nexus | Community Edition, 3.98.3. | Nexus Pro. |
| GitLab | Community Edition, 19.6.1. | A licensed edition with required approvers. |
| Telemetry | The PXE VM runs a proxy that lets vet-store01 reach two Sonatype hosts. Any process on that host can use it. | Production relies on the vendor's air-gapped terms, which are not yet confirmed. |

The versions are pinned in `lab/inventory/group_vars/all.yml`. The telemetry exception is explained in [03](03-crossing-1-and-intake.md).

## Limits and open items

- **The firewall is on each host.** The switch is flat, so P1-F0-S4 puts firewalld zones on every supply-chain host (`lab/playbooks/enclave_firewall.yml`, policy in `docs/06-reference/firewall-policy.md`). Each host accepts its own enclave and the management address 10.77.0.10. It refuses the rest and logs it. Only two flows cross: acquire01 to vet-store01 on 8443, and acquire01 to dmz-git01 on 443. The rules and the checks passed on the live lab on 2026-11-28 (see "What was proven"). A second nftables table, `sc_enclave`, is needed too, because firewalld accepts translated container ports before its own policies.
- **A container start can move a subnet into `trusted`.** netavark does this at boot and when a CI job container starts. Both zones accept, so no port opens, and the play moves the subnet back. That is not durable between runs. The candidate fix is a `containers.conf.d` drop-in with `firewall_driver = "nftables"`.
- **The play's dry run needs firewalld running.** `--check --diff` fails on a host with firewalld off, because check mode can't start the service. Start it by hand first, as the live run did.
- **The walls trust source addresses.** On a flat switch, a root user on acquire01 could claim another host's address. The forward rule matches the sender and the port, not the container's address after translation. A real deployment separates zones by interface or VLAN and pins the destination ([policy](../06-reference/firewall-policy.md)).
- **Two paths go around it.** The PXE VM and the registry's push login are outside the zones, and acquire01 holds that login. An attacker with full control of acquire01 could push a changed host image. This is lab plumbing, tracked in [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).
- **Target A accepts only its own enclave and management.** tgta-import01, tgta-pilot01 and tgta-pilot02 sit in the 10.77.0.140 to .149 range. The other enclaves are refused, including on tgta-import01's Nexus ports 443 and 5000. tgta-pilot02 is to be exempt from the firewall. P1-F8-S3 sets the `enclave_firewall_exempt` flag for it. tgta-pilot01 is a package-mode host and takes the same zones as the bootc hosts. The first content arrives with P1-F7.
- **tgta-import01 is outside `nexus_servers` on purpose.** That group drives the telemetry proxy's client list, which is a path out. Its Nexus is in the `target_stores` group, and [page 06](06-target-a-store.md) says how its telemetry is switched.
- **The transfer media is proven, with three gaps.** The restart check rebooted vet-git01 alone, because nobody approved a full lab stop and start. The bundle was a stand-in. The guest `format` refusals (the wrong disk, and a target host) are covered by unit tests only, not run live.
- **A move that fails after the detach needs a hand.** If the attach fails, the media is on no VM, and the script refuses a repeat. A create that stops after the attach leaves a blank disk on vet-git01. `lab/README.md`, section 18, gives the Hyper-V command for each case.
- **The pilot's install repo is a path around the chain.** tgta-pilot01 (P1-F0-S3) is built and proven. Its fixed install repo and Kickstart sit on the PXE VM from `build` until `pilot-install-repo.sh remove` runs. That is a path around the chain. The pilot has no repo of its own, so later packages must come through the chain.
- **The rest of Phase 1 fits by shrinking two VMs** (P1-F0-S7, [#77](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/77)). Under a full acquire run, acquire01 peaked at 0.8 GB used and the PXE VM at 1.5 GB. So acquire01 went from 4 to 2 GB, and the PXE VM from 8 to 4 GB. That frees about 6 GB for target A. Then vet-git01 grew from 6 to 7 GB so the malware scan can handle files near 2 GiB (P1-F4-S2, [#85](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/85)). That leaves about 5 GB. The intake and vetting peaks aren't measured yet; S9's BaseOS proof measures them.
- **Scoped secrets for the DMZ jobs** are built and proven ([#50](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/50)). `RH_PULL_SECRET_B64` goes only to `acquire-ocp`, and `INTAKE_TOKEN` only to the five drop jobs. `unit-tests` and `fresh-container` get neither. [02](02-dmz-acquire.md) has the proof. To move an older deploy over, follow the order in `lab/README.md`, section 14.
- **The admin-token rule for shared playbooks** is [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), in [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70). Run the GitLab playbooks without `-vvv`, because Ansible prints the API token at that level.
- **The seed update for stale merge requests** is [#49](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/49), in [PR #54](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/54).
- **Lab copies can carry the wrong line endings.** A copy of `lab/` made from a Windows checkout can bring CRLF line endings into the seeds. It is tracked in [#72](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/72).
- **Backups.** The GitLab backup copies `gitlab-secrets.json`, and Nexus's secrets key must be backed up with the lab secrets ([03](03-crossing-1-and-intake.md)). Without them, stored secrets can't be read.

## Where the code is

| What | Path at `main` |
|---|---|
| Bring-up guide, host table, power section | `lab/README.md` |
| Host and network inventory | `lab/inventory/hosts.yml`, `lab/inventory/group_vars/`, `lab/inventory/host_vars/` |
| Creating and powering VMs | `lab/hyperv/New-SupplyChainVm.ps1`, `lab/hyperv/Stop-Lab.ps1`, `lab/hyperv/Start-Lab.ps1`, `lab/hyperv/LabCommon.ps1`, `lab/hyperv/lab-running-jobs.sh` |
| Script tests | `lab/hyperv/tests/`, and `lab/tests/test_lab_hosts.py` for host identities |
| PXE host list, Day-1 and isolation checks | `lab/playbooks/pxe_hosts.yml`, `lab/playbooks/acquire.yml`, `lab/playbooks/isolated.yml`, `lab/playbooks/tasks/host_checks.yml` |
| Health check | `lab/playbooks/lab_health.yml` |
| Package-mode pilot: install repo, Kickstart, checks, closure report | `lab/tools/pilot-install-repo.sh`, `lab/playbooks/package_pilot_media.yml`, `lab/playbooks/templates/tgta-pilot01.ks.j2`, `lab/playbooks/tasks/package_host_checks.yml`, `lab/tools/pilot-closure.sh` |
| Ansible wrapper and pinned roles | `lab/run-tools.sh`, `lab/ansible.cfg`, `lab/fetch-roles.sh` |
| Transfer media: script, rules and custody log | `lab/hyperv/Move-TransferMedia.ps1`, `lab/hyperv/TransferMedia.ps1` |
| Transfer media: guest steps, mount unit and settings | `lab/playbooks/transfer_media_guest.yml`, `lab/playbooks/transfer_media_hosts.yml`, `lab/playbooks/templates/media-transfer.mount.j2`, `lab/inventory/group_vars/transfer_media.yml` |
| Transfer media tests | `lab/hyperv/tests/TransferMedia.Tests.ps1`, `lab/hyperv/tests/Move-TransferMedia.Tests.ps1`, `lab/tests/test_transfer_media.py` |
| Power design | `docs/superpowers/specs/2026-11-22-p1-f0-s6-lab-power-design.md` |
| Transfer media design | `docs/superpowers/specs/2026-11-27-p1-f0-s5-transfer-media-design.md` |
| Target A hosts design | `docs/superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md` |
| Package-mode pilot design | `docs/superpowers/specs/2026-11-27-p1-f0-s3-package-mode-pilot-design.md` |
| GitLab snapshot: playbook, helper and secret scan | `lab/playbooks/gitlab_snapshot.yml`, `lab/playbooks/files/gitlab_snapshot.py`, `lab/tools/secret_scan/` |
| GitLab snapshot: the files, and its design | `snapshots/`, `docs/superpowers/specs/2026-11-30-pc-f1-s1-gitlab-snapshot-design.md` |
| Lab snapshot: capture playbook, helpers and proof run | `lab/playbooks/as_built.yml`, `lab/playbooks/import_idle.yml`, `lab/playbooks/files/as_built_redact.py`, `lab/playbooks/files/as_built_norm.py`, `lab/playbooks/files/as_built_versions.py`, `lab/tools/as_built/` |
| Lab snapshot: Hyper-V export | `lab/hyperv/Export-LabAsBuilt.ps1`, `lab/hyperv/tests/Export-LabAsBuilt.Tests.ps1` |
| Lab snapshot: the files, and its design | `snapshots/2026-12-04/lab/`, `docs/superpowers/specs/2026-11-30-pc-f1-s2-lab-as-built-design.md` |
| Rebuild guide: the start page and twelve stage pages | `docs/05-rebuild/README.md` |
| Rebuild guide: its checker, tests and design | `docs/05-rebuild/check_guide.py`, `docs/05-rebuild/test_check_guide.py`, `docs/superpowers/specs/2026-12-04-pc-f1-s3-rebuild-guide-design.md` |

See also: [README.md](README.md) (overview), [01-control-plane.md](01-control-plane.md), [02-dmz-acquire.md](02-dmz-acquire.md), [03-crossing-1-and-intake.md](03-crossing-1-and-intake.md), [04-vetting-recheck.md](04-vetting-recheck.md).
