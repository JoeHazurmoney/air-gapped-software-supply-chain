# P1-F0-S5: the transfer media procedure, vetting to targets (design)

- **Story:** P1-F0-S5 Transfer media procedure (vetting to targets), [P1-F0 in the vault](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F0%20Lab%20enclaves%20and%20transfer%20media.md)
- **Issue:** [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F0-S1 and S2 (vet-git01, tgta-import01, done); P1-F0-S6 (`LabCommon.ps1`, `Invoke-PxeSsh`, the Pester pattern, done); #91 (disks named by SCSI slot). Plan decision P.9 (media carries only crossing 2). Designed beside G6's P1-F6-S3 (`2026-11-27-p1-f6-s3-write-to-media-design.md`), which writes the bundle onto this media.

## Goal and why

Crossing 2 is one-way media. In a real site it is a USB drive, carried by a person, with a log of who had it. This story builds the lab's version: a VHDX "drive" called m2 that moves from the vetting enclave to target A.

The story, in its words: a drive "that moves one way from the vetting enclave to a target, with a custody log, so that the lab models the per-target drive and its chain of custody."

The rules matter more than the copy. The drive is in one place at a time. It goes only from vetting to target A. It comes back only by being wiped, so nothing from a target can flow back into vetting. And every move leaves a line in the log that names the bundle by its hash.

## In, out and anti-goals

**In:**
- `lab/hyperv/Move-TransferMedia.ps1`: one command per move, with the rules built in.
- The media itself: m2, a dynamic VHDX capped at 64 GB, XFS, labelled `SC-M2`.
- Guest steps on the two media hosts, run through the PXE VM's Ansible: release before detach, mount on vetting after attach, format on wipe.
- The custody log.
- Mount units: read-write on vet-git01, read-only on tgta-import01.

**Out:**
- Writing the bundle onto the media: P1-F6-S3 (G6).
- Reading and loading it on the target: P1-F7-S2 (G6). This story gives it the mount.
- Media for target B or other targets: later phases. The tables take a new row.

**Anti-goals:**
- **Nothing flows back.** No move from target to vetting keeps its content.
- **No network path.** The media moves by Hyper-V only. S4's firewall needs no new rule.
- **No half-written bundle leaves vetting.** A `.partial` folder on the media stops the move.
- **The operator never types guest commands.** One PowerShell line per move.

## The design

### The picture

```mermaid
flowchart LR
  subgraph WIN["Windows host (the courier)"]
    MT["Move-TransferMedia.ps1"]
    LOG[("custody.jsonl<br/>hash-chained")]
    VHD[("m2.vhdx<br/>dynamic, 64 GB max")]
  end
  subgraph VET["Vetting enclave"]
    VG["vet-git01<br/>SCSI slot 2<br/>/media/transfer rw"]
  end
  subgraph TA["Target A"]
    TI["tgta-import01<br/>SCSI slot 2<br/>/media/transfer ro (import job mounts)"]
  end
  MT -->|"1. release: sync, unmount, read manifest hash"| VG
  MT -->|"2. detach, then hot-add"| TI
  MT -->|"3. append one line"| LOG
  VG ===|"allowed"| TI
  TI -.->|"only with -Wipe: new VHDX, mkfs.xfs"| VG
```

### One move, step by step

```mermaid
sequenceDiagram
  participant O as Operator (Windows)
  participant M as Move-TransferMedia.ps1
  participant P as PXE VM (Ansible)
  participant S as Source VM
  participant D as Destination VM
  O->>M: -Media m2 -To tgta-import01
  M->>M: rule check (from, to, -Wipe); VHDX on exactly one VM
  M->>P: transfer_media_guest.yml --tags release -l source
  P->>S: no .partial; hash BUNDLE-MANIFEST; umount; delete the SCSI device
  P-->>M: MEDIA_RESULT {bundle, manifest_sha256}
  M->>S: Remove-VMHardDiskDrive (slot 2)
  M->>M: no VM holds the VHDX now
  M->>D: Add-VMHardDiskDrive (slot 2, hot-add)
  M->>M: append the custody line (the media is on its new VM)
  M->>P: --tags arrive -l destination (label seen; mount on vetting only)
  M->>P: --tags format -l vet-git01 (after a wipe only)
  M-->>O: "m2 is on tgta-import01" and the log line
```

### 1. The media

| Item | Value |
|---|---|
| File | `$LabRoot\media\m2.vhdx` (`$LabRoot` is `%USERPROFILE%\HyperV\supply-chain`, as `New-SupplyChainVm.ps1` uses) |
| Size | dynamic, 64 GB maximum. *(Live run, 2026-11-28: `Get-VHD` shows 512-byte logical sectors, not the 4 KiB first written here. The XFS inside uses 4096-byte blocks, as `blkid` shows.)* |
| Filesystem | XFS, label `SC-M2` (XFS allows 12 characters) |
| ID file | `/MEDIA-ID` holding `m2`, written at format time. G6's job checks it. |
| Slot | SCSI controller 0, location 2, on both hosts. Slot 1 is the data disk on tgta-import01. |
| Guest path | `/dev/disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:2`, by slot as #91 taught |
| Mount | `/media/transfer` for users. The unit's `Where=` is the real path, `/run/media/transfer`, because `/media` is a link to `run/media` on these guests and systemd names units from the real path. Options `nodev,nosuid,noexec`, `context=system_u:object_r:container_file_t:s0` |

The `context=` option lets a container read the drive without a relabel. A read-only drive can't be relabelled, so this is the only way on target A.

The media's roles are a table in `lab/hyperv/TransferMedia.ps1`. Adding target B's drive later is one row.

```powershell
$TransferMedia = @{ m2 = @{ Label = 'SC-M2'; Target = 'target_a' } }
$MediaHosts    = @{ 'vet-git01' = 'vetting'; 'tgta-import01' = 'target_a' }
```

### 2. The move rules

| From | To | `-Wipe` | Result |
|---|---|---|---|
| not attached (or no file yet) | vet-git01 | required | new VHDX, attach, format, mount rw |
| vet-git01 | tgta-import01 | refused | release, detach, attach. No mount (the import job mounts). |
| tgta-import01 | vet-git01 | required | release, detach, **delete and recreate the VHDX**, attach, format, mount rw |
| tgta-import01 | vet-git01 | missing | refused: "returning media to vetting needs -Wipe" |
| anything else | any | any | refused, naming the allowed moves |

The target of a move must be the media's own target (`Target` in the table). So m2 can never reach a later target B host.

Before any change, the script checks every VM: `Get-VM | Get-VMHardDiskDrive` must show the VHDX on exactly the source VM, or on none for the first move. After detach it checks that no VM holds it. Only then does it attach. Hyper-V also locks an attached VHDX, so this is a second guard.

`-Wipe` deletes the VHDX file and makes a new empty one. That is a true wipe: nothing from the target stays in the file. It also gives the disk space back to Windows. *(Call 2.)*

`-WhatIf` prints the plan and changes nothing, not even the log.

### 3. Guest steps through the PXE VM

The Windows script never logs in to a guest. It runs one playbook on the PXE VM with `Invoke-PxeSsh`, the way `Start-Lab.ps1` runs `lab_health.yml`: `cd ~/supply-chain && lab/run-tools.sh ansible-playbook lab/playbooks/transfer_media_guest.yml --tags <step> -l <host>`.

`transfer_media_guest.yml` runs on the new group `transfer_media` (vet-git01, tgta-import01). Its tags:
- **`release`:** refuse if any `*.partial` folder exists, or more than one bundle folder. Read the SHA-256 of `<bundle>/BUNDLE-MANIFEST` if there is one. `sync`, stop `run-media-transfer.mount`, and refuse if anything still holds it. Then `echo 1 > /sys/block/<dev>/device/delete`, so the kernel lets go before Hyper-V pulls the disk.
- **`arrive`:** wait up to 30 seconds for the slot-2 device. On a target, check its label is `SC-M2` and leave it unmounted. On vetting, start `run-media-transfer.mount` and check `MEDIA-ID`.
- **`format`** (vetting only, refused anywhere else): the device must be the slot-2 path, unmounted, and exactly 64 GiB. Then `wipefs -a`, `mkfs.xfs -f -L SC-M2`, mount, and write `MEDIA-ID`.

Each tag ends with one line, `MEDIA_RESULT {json}`. The Windows script parses only that line.

`transfer_media_hosts.yml` sets up the hosts once:
- `/media/transfer` on both.
- `run-media-transfer.mount` on vet-git01: read-write, `nofail`, wanted by `multi-user.target`. If the drive is attached at boot, it mounts, so G6's job finds it after a lab restart.
- `run-media-transfer.mount` on tgta-import01: read-only, with no install section. The import job starts it and stops it.

### 4. The custody log

The custody log is `$LabRoot\media\custody.jsonl`, one JSON object per move. It lives on the Windows host because that host plays the courier. *(Call 1.)*

```json
{"seq": 3, "time": "2026-12-02T15:04:05Z", "media": "m2", "from": "vet-git01", "to": "tgta-import01",
 "operator": "DESKTOP\\user", "wiped": false, "bundle": "target-a-2026.12-1",
 "manifest_sha256": "<64 hex>", "prev_sha256": "<sha256 of line 2>"}
```

- `manifest_sha256` and `bundle` are `null` when the media holds no bundle.
- `prev_sha256` chains each line to the one before. An edited or deleted line breaks the chain. `Test-CustodyLog` checks it.
- The script writes the line right after the attach succeeds, before the guest steps `arrive` and `format`. A move that fails earlier writes no line. It says which step failed and where the media is now. If `arrive` or `format` fails after the line is written, the line stays, the error goes to `custody-errors.log`, and the message says the move is recorded.

The `manifest_sha256` is the same hash G6's `transfers/<bundle>/<stamp>.json` record holds. The two halves of the chain of custody can be matched by it.

## Interfaces

**Offers:**
| What | Exact form | Used by |
|---|---|---|
| The command | `Move-TransferMedia.ps1 -Media m2 -To <vm> [-Wipe] [-WhatIf]`; also `-Status` (where m2 is, and the last log line) | G6 (P1-F6-S3, P1-F7-S2); G7 (P1-F8-S4 walk-through) |
| On vet-git01 | m2 mounted read-write at `/media/transfer`, label `SC-M2`, `/media/transfer/MEDIA-ID` = `m2`, empty except that file after a wipe. Remounts at boot if attached. | P1-F6-S3 (G6) |
| On tgta-import01 | m2 at SCSI slot 2, not mounted. `systemctl start run-media-transfer.mount` mounts it read-only at `/media/transfer`; `systemctl stop` releases it. | P1-F7-S2 (G6) |
| Group | `transfer_media` (vet-git01, tgta-import01); var `transfer_media_role: writer \| reader`; `transfer_media_mount: /media/transfer` (the path consumers and container binds use); `transfer_media_where: /run/media/transfer` (the real path); `transfer_media_unit: run-media-transfer.mount` (the name to start, stop and enable); `transfer_media_label: SC-M2` | G6 |
| Custody log | `$LabRoot\media\custody.jsonl`, schema above; `Test-CustodyLog` | G6 (match with `transfers`), G7 (Gate 1) |
| Nothing else on the media | no custody files on the drive; only `MEDIA-ID` and bundle folders | G6 (its `MEDIA_NOT_EMPTY` check) |

**Assumes:**
- G6 (P1-F6-S3): the writer is vet-git01. A bundle is written as `<bundle>.partial/`, renamed to `<bundle>/` when checked. `BUNDLE-MANIFEST` is at the bundle folder's top. One bundle per trip.
- G6 (P1-F7-S2): the import job starts and stops `run-media-transfer.mount`, and never writes the drive.
- G5 (P1-F6-S2): bundle names like `target-a-2026.12-1`. This story only reads the folder name.
- Done: `Invoke-PxeSsh`, `Get-PxeUplinkIp`, `Get-BootcAirgapRoot` in `LabCommon.ps1`; the lab copy at `~/supply-chain` on the PXE VM.
- G1 (P1-F0-S4): no network rule needed. If S4 merged first, nothing changes.

## Acceptance criteria

1. **Move (story AC1):** `Move-TransferMedia.ps1 -Media m2 -To tgta-import01` detaches m2 from vet-git01 and hot-adds it to tgta-import01 at slot 2, with both VMs running. Live.
2. **One VM at a time (story AC2):** the script refuses if any other VM holds the VHDX. After every move, exactly one VM holds it. Pester tests, and a live `Get-VMHardDiskDrive` sweep.
3. **Direction (story AC3):**
   - Every row of the rule table has a Pester test.
   - Live: tgta-import01 to vet-git01 without `-Wipe` is refused, and m2 stays put.
   - With `-Wipe`, the new VHDX is empty except `MEDIA-ID`. Its file size shows it is a fresh dynamic disk. *(Live run, 2026-11-28: prove the wipe by the new filesystem UUID and the guest listing. Do not use the file's creation time. NTFS kept the old `CreationTime` on the recreated file, because of NTFS file-name tunneling: a file recreated within 15 seconds of a delete gets the old creation time back. The write time and the UUID were new.)*
4. **Custody (story AC4):** each move appends one line with time, media, from, to, operator and the manifest hash when present. Live, the hash equals `sha256sum BUNDLE-MANIFEST` on the media. `Test-CustodyLog` passes, and fails in a Pester test with one line edited.
5. **Media (story AC5):** the VHDX is dynamic with a 64 GB maximum (`Get-VHD`), XFS with label `SC-M2` (`blkid`). On tgta-import01, `systemctl start run-media-transfer.mount` mounts it read-only at `/media/transfer`.
6. **Safety:**
   - A `.partial` folder on the media refuses the move (live, with a test folder).
   - `format` refuses on tgta-import01, and on any device not at slot 2 (Pester for the Windows side, live for the guest).
7. **Restart:** after `Stop-Lab.ps1` and `Start-Lab.ps1` with m2 on vet-git01, it is mounted again at `/media/transfer`.
8. **Screenshots (story AC6)** and **design and plan in Obsidian (story AC7)**, as the story says.

## Live proof

Before G6's bundle exists, a stand-in bundle proves the path: a folder `target-a-test-1/` with two small files and a `BUNDLE-MANIFEST` in `sha256sum` format.

1. `transfer_media_hosts.yml` on `transfer_media`.
2. `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`: the first move creates m2.
3. On vet-git01, write the stand-in bundle to `/media/transfer/target-a-test-1/` (one ad-hoc Ansible copy).
4. Try a move with a `target-a-test-1.partial/` folder present: refused. Remove the folder.
5. `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. Show the log line and the hash.
6. On tgta-import01: `systemctl start run-media-transfer.mount`, `sha256sum -c` in the bundle folder, `touch` fails (read-only), `systemctl stop`.
7. `Move-TransferMedia.ps1 -Media m2 -To vet-git01`: refused. Then with `-Wipe`: back, empty.
8. `Test-CustodyLog`, `Move-TransferMedia.ps1 -Status`, and a lab restart for AC7.

**Screenshots:**
- Hyper-V Manager's settings for tgta-import01 showing the m2 disk at SCSI location 2.
- The PowerShell window with the move, the refusal without `-Wipe`, and the custody lines.
- No secrets appear in either. The PXE VM's IP is fine to show.

## Cost in the lab

| Item | Cost |
|---|---|
| Windows disk | m2 grows with the bundle, up to 64 GB. Each `-Wipe` shrinks it to about 132 MB (138,412,032 bytes), the metadata `mkfs.xfs` writes on 64 GB. *(Live run, 2026-11-28: this replaces "a few MB".)* The test bundle is under 1 MB. |
| RAM | None |
| Time | About 1 to 2 minutes a move, mostly the two Ansible runs. A wipe adds under a minute. |

## Risks

| Risk | Effect | Answer |
|---|---|---|
| The format step hits the wrong disk | Lost data on vet-git01 | Three guards: slot-2 path, exactly 64 GiB, vetting role only. The Windows side also checks slot 2 holds m2. |
| Hot-remove while the guest still uses the disk | XFS damage, a stuck kernel | `release` unmounts, then deletes the device in the guest first. A busy mount stops the move. |
| The PXE VM is down | No move is possible | The script says so and changes nothing. The PXE VM is also needed for DHCP, so the lab is down anyway. |
| A move fails halfway (detached, not attached) | The media is nowhere | The script prints where it is. `-Status` shows it. Running the same move again picks up from "attached to none". |
| The custody log is edited by hand | A false record | The hash chain, and `Test-CustodyLog` in Gate 1 |
| Slot 2 is taken by another disk later | Attach fails | The script refuses if slot 2 holds anything else |

## Calls for Joe

1. **Where the custody log lives.**
   - Options: (a) on the Windows host, hash-chained JSONL; (b) also a copy on the media; (c) committed to a git repo after each move.
   - **Recommendation: (a).** The Windows host is the courier, and a courier's log stays with the courier. A copy on the media would be written by the target side too, which breaks "nothing flows back". (c) mixes lab state into the repo.
   - If (b): the media gets a `CUSTODY` file, and G6's `MEDIA_NOT_EMPTY` check must allow it. If (c): a repo or folder is named for it, and each move ends with a commit.
2. **What `-Wipe` does.**
   - Options: (a) delete the VHDX and make a new one, then format; (b) format in place.
   - **Recommendation: (a).** A reformat leaves old blocks in the VHDX file, so target data would sit inside vetting. A new file holds nothing and gives the space back.
   - If (b): a wipe is faster by seconds, but the file never shrinks, and old content stays readable on Windows.

## Claude's calls

- **vet-git01 holds the media in vetting:** G6's `write-media` runner runs there, and vet-store01's data disk is the Nexus store.
- **SCSI slot 2 on both hosts:** slot 1 is the data disk on tgta-import01, so one slot fits both.
- **Guest steps through the PXE VM's Ansible:** the lab already works this way. The Windows host has no keys to the guests.
- **Mount by unit, not by fstab:** a unit can be started and stopped by the import job, and `nofail` keeps a missing drive from stopping a boot.
- **Read-only, `noexec` on the target:** the import job reads files; it never runs them from the drive.
- **The script table holds the hosts and the media's target:** one place to add target B, and the Pester tests read the same table.
- **An empty media may move:** the story logs the hash "if one is present". The log line says `null`.
- **The operator is the Windows user:** the person running the move. A real site would add a second person's sign-off; noted for Phase 2.
