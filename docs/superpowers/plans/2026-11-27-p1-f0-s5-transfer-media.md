# P1-F0-S5 Transfer Media Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `Move-TransferMedia.ps1 -Media m2 -To tgta-import01` moves the m2 VHDX from vet-git01 to tgta-import01 by SCSI hot-add. It allows only vetting to target A, needs `-Wipe` to come back, and appends a hash-chained custody line naming the bundle manifest's SHA-256.

**Architecture:**
- A PowerShell module file (`TransferMedia.ps1`) holds the tables and the pure functions: rule check, holder sweep, custody log. `Move-TransferMedia.ps1` does the Hyper-V steps.
- Guest steps (release, arrive, format) run as tags of one playbook on the PXE VM, called with `Invoke-PxeSsh`. Each prints one `MEDIA_RESULT {json}` line.
- Mount units on the two media hosts: read-write on vet-git01, read-only on tgta-import01, started by the import job.

**Tech Stack:** Windows PowerShell 5.1 with the Hyper-V module; Pester 3.4.0 (ships with Windows; don't install another); Ansible in the bootc-airgap tools container (`lab/run-tools.sh`); systemd mount units; XFS; Python 3.12 `unittest` with PyYAML in the acquire-tools job image.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f0-s5-transfer-media-design.md`. Read it first, including both diagrams. It is the authority where this plan is silent.

## Global Constraints

- **Base:** written against `main` at `9e830d6`. Merge the newest `main` first (Task 1). This story does not need S3, S4 or G6's stories to merge first. G6's P1-F6-S3 builds on it.
- **Media:** `m2`, file `$LabRoot\media\m2.vhdx`, dynamic, 64 GB maximum, XFS label `SC-M2`, `MEDIA-ID` = `m2`. SCSI controller 0, location 2. Guest path `/dev/disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:2`.
- **Hosts:** vet-git01 (vetting, writer), tgta-import01 (target_a, reader).
- **Mount:** `/media/transfer`, `nodev,nosuid,noexec,context=system_u:object_r:container_file_t:s0`, plus `rw` on vet-git01 and `ro` on tgta-import01.
- **Custody log:** `$LabRoot\media\custody.jsonl`, fields as in the spec section 4.
- **Guest calls:** `cd ~/supply-chain && lab/run-tools.sh ansible-playbook lab/playbooks/transfer_media_guest.yml --tags <step> -l <host>`, through `Invoke-PxeSsh`. Never SSH from Windows to a guest.
- **Pester** from the PowerShell tool: `powershell -ExecutionPolicy Bypass -Command "Invoke-Pester lab/hyperv/tests"`. Hyper-V cmdlets and `Invoke-PxeSsh` are mocked; no test touches a real VM.
- **Python tests run in the job image on the PXE VM,** never Windows Python.
- **Quiet times:** no live step from 01:40 to 02:20 UTC. No move to or from vet-git01 from :47 to :58, or while `lab-running-jobs.sh` lists a job.
- **Deleting:** the live `-Wipe` deletes `m2.vhdx`, which the story requires. Joe's go-ahead for the live task covers it. Nothing else is deleted.
- **Commits:** Conventional Commits ending in `(#TBD)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Messages through files and `git commit -F`.
- **Writing:** plain words, about an 8th-grade level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **`-Status` reads Hyper-V and the log only.** It never calls the PXE VM, so it works when the lab is half up.
2. **A failed move writes no custody line, but writes `custody-errors.log`** beside it, with the step that failed. The custody log stays a record of real moves only.
3. **The custody log uses UTF-8 with no BOM and LF endings,** so `sha256sum` on Linux gives the same chain hash as PowerShell.
4. **`Test-CustodyLog` is a function in `TransferMedia.ps1`,** with a thin `-Verify` switch on `Move-TransferMedia.ps1` for the operator.

## Review Focus

Most likely first.

1. **The format step on the wrong disk.** Expected: three guards in the guest (slot-2 path, 64 GiB exactly, writer role), and the Windows side refusing if slot 2 holds any other file. Task 3 and Task 4 tests.
2. **Detach before release.** A hot-remove of a mounted XFS can hang the guest. Expected: `Remove-VMHardDiskDrive` is never called unless `release` returned `ok`. Task 4, `It 'never detaches when release fails'`.
3. **A move that ends with the media on two VMs or none.** Expected: the holder sweep before and after, and a clear message when it ends on none. Task 2 and Task 4.
4. **The hash chain is computed on different bytes than are written.** Expected: one function builds the line, and the same bytes are hashed and appended. Task 2.
5. **The read-only mount is writable through a bind.** Expected: `touch` fails on tgta-import01 in the live task. Task 6.

## File Structure

| File | Change | Task |
|---|---|---|
| `.superpowers/sdd/2026-11-27-p1-f0-s5-media/run-tests.sh` | Create: the Python test runner | 1 |
| `lab/hyperv/TransferMedia.ps1` | Create: tables and pure functions | 2 |
| `lab/hyperv/tests/TransferMedia.Tests.ps1` | Create | 2 |
| `lab/inventory/hosts.yml` | Group `transfer_media` | 3 |
| `lab/inventory/group_vars/transfer_media.yml` | Create: role map, mount, label, slot path | 3 |
| `lab/playbooks/transfer_media_hosts.yml`, `templates/media-transfer.mount.j2` | Create: one-time setup | 3 |
| `lab/playbooks/transfer_media_guest.yml` | Create: tags `release`, `arrive`, `format` | 3 |
| `lab/tests/test_transfer_media.py` | Create | 3 |
| `lab/hyperv/Move-TransferMedia.ps1` | Create | 4 |
| `lab/hyperv/tests/Move-TransferMedia.Tests.ps1` | Create | 4 |
| `lab/README.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md` | The media procedure | 5, 7 |

---

### Task 1: Gate and test runner

- [ ] **Step 1: Merge.** `git fetch && git merge origin/main`.
- [ ] **Step 2: Re-check the Interfaces** in the merged code: `Invoke-PxeSsh`, `Get-PxeUplinkIp` and `Get-BootcAirgapRoot` in `LabCommon.ps1` with the signatures the spec relies on; `Start-Lab.ps1` still runs playbooks with `cd ~/supply-chain && lab/run-tools.sh`; vet-git01 and tgta-import01 in `hosts.yml`; tgta-import01's data disk at slot 1 and no host using slot 2. If G6's P1-F6-S3 merged first, read its `media_mount` and `MEDIA-ID` use and confirm they match. **Stop and report** if anything differs.
- [ ] **Step 3: Runner.** Copy `C:/Users/user/Documents/claude-code/asc-86-p1-f4-s3-catalog-match/.superpowers/sdd/2026-11-26-p1-f4-s3-catalog-match/run-tests.sh`. Remote dir `~/tbd-s5-media-test`; tar `lab/inventory lab/hyperv lab/playbooks lab/tests`; target `lab` runs `python3 -m unittest discover -s lab/tests`.

### Task 2: Tables, rules and the custody log

**Files:** Create `lab/hyperv/TransferMedia.ps1`, `lab/hyperv/tests/TransferMedia.Tests.ps1`.

**Interfaces** (dot-sourced; no side effects on load):
- `$TransferMedia = @{ m2 = @{ Label = 'SC-M2'; Target = 'target_a'; MaxGB = 64 } }`
- `$MediaHosts = @{ 'vet-git01' = 'vetting'; 'tgta-import01' = 'target_a' }`
- `$MediaSlot = @{ ControllerType = 'SCSI'; ControllerNumber = 0; ControllerLocation = 2 }`
- `Get-TransferMediaPath -Media <string> [-LabRoot <string>] -> string`
- `Get-MediaHolders -Path <string> -> string[]`: VM names whose drives use that path (wraps `Get-VM | Get-VMHardDiskDrive`).
- `Test-TransferMove -Media <string> -From <string or $null> -To <string> -Wipe <bool> -> [pscustomobject]@{ Allowed = bool; Action = 'create'|'deliver'|'return'; Reason = string }`
- `New-CustodyEntry -Seq <int> -Media -From -To -Operator -Wiped <bool> -Bundle -ManifestSha256 -PrevSha256 -Time <datetime> -> string` (one JSON line, keys in the spec's order)
- `Add-CustodyEntry -LogPath <string> -Line <string>`: appends UTF-8, no BOM, LF.
- `Test-CustodyLog -LogPath <string> -> [pscustomobject]@{ Ok = bool; Lines = int; BadLine = int or $null }`

- [ ] **Step 1: Failing tests** (`Describe 'TransferMedia'`):
  - `It 'allows vetting to target A'`: `Test-TransferMove -Media m2 -From vet-git01 -To tgta-import01 -Wipe $false` gives `Allowed`, `deliver`.
  - `It 'refuses -Wipe toward a target'`.
  - `It 'refuses target to vetting without -Wipe'`, with a reason that names `-Wipe`.
  - `It 'allows target to vetting with -Wipe'`: `return`.
  - `It 'allows a first move to vetting only with -Wipe'`: `-From $null`, `create`.
  - `It 'refuses vetting to vetting, target to target, and any host outside the table'` (e.g. `acquire01`, `vet-store01`, `tgta-pilot02`).
  - `It 'refuses a target that is not the media''s own'`: a test table with a `target_b` host.
  - `It 'refuses an unknown media name'`.
  - `It 'builds a line whose prev is the hash of the previous line''s bytes'`.
  - `It 'Test-CustodyLog passes a good log and names the edited line'`: three lines, then edit line 2. Line 3's `prev_sha256` no longer matches, so expect `Ok = $false` and `BadLine = 3`.
  - `It 'writes no BOM and LF endings'`: read the bytes back.
  - `It 'Get-MediaHolders returns every VM holding the path'`: mock `Get-VM` and `Get-VMHardDiskDrive` with two holders.
- [ ] **Step 2: Run, see them fail.** Pester from the PowerShell tool.
- [ ] **Step 3: Implement.** Hashes with `[Security.Cryptography.SHA256]` on the exact UTF-8 bytes of the line without its LF. `ConvertTo-Json -Compress` with an ordered dictionary for key order.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit** `feat(lab): transfer media rules and a hash-chained custody log (#TBD)`.

### Task 3: Guest side

**Files:** Modify `lab/inventory/hosts.yml`. Create `lab/inventory/group_vars/transfer_media.yml`, `lab/playbooks/transfer_media_hosts.yml`, `lab/playbooks/templates/media-transfer.mount.j2`, `lab/playbooks/transfer_media_guest.yml`, `lab/tests/test_transfer_media.py`.

**Interfaces:**
- Group `transfer_media`: vet-git01, tgta-import01.
- Vars: `transfer_media_roles: {vet-git01: writer, tgta-import01: reader}`; `transfer_media_role: "{{ transfer_media_roles[inventory_hostname] }}"`; `transfer_media_mount: /media/transfer`; `transfer_media_where: /run/media/transfer`; `transfer_media_unit: run-media-transfer.mount`; `transfer_media_label: SC-M2`; `transfer_media_id: m2`; `transfer_media_size_gib: 64`; `transfer_media_device: /dev/disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:2`.
- `transfer_media_guest.yml`: `hosts: transfer_media`, `gather_facts: false`, `become: true`. Each tag ends with `debug: msg="MEDIA_RESULT {{ __result | to_json }}"`, where `__result` has `ok`, `step`, `host`, and for `release` also `bundle` and `manifest_sha256`; on refusal `error` with one of `PARTIAL`, `MANY_BUNDLES`, `BUSY`, `NOT_WRITER`, `WRONG_DEVICE`, `WRONG_SIZE`, `NO_DEVICE`, `WRONG_LABEL`.
- Refusals use `block`/`rescue`, so the result line is still printed, then the play fails.

- [ ] **Step 1: Failing tests** in `test_transfer_media.py`:
  - `test_media_hosts_match_the_ps_table`: the `$MediaHosts` lines in `TransferMedia.ps1` name the same hosts as group `transfer_media`, with enclaves that match their inventory groups (`vetting`, `target_a`).
  - `test_slot_two_is_free`: no inventory `data_disk.device` ends in `0:0:0:2`.
  - `test_mount_unit_options`: the template has `nodev,nosuid,noexec`, the `context=` option, `rw` for writer and `ro` for reader, `What=/dev/disk/by-label/{{ transfer_media_label }}`, and an `[Install]` section only for the writer.
  - `test_format_is_writer_only`: the `format` block asserts `transfer_media_role == 'writer'`, the device path var, and the size before `wipefs`.
  - `test_release_checks_partial_before_unmount`: in the `release` tag, the `.partial` find task comes before the unit stop, and the device delete comes after it.
- [ ] **Step 2: Run, see them fail.** `bash .superpowers/sdd/2026-11-27-p1-f0-s5-media/run-tests.sh lab`.
- [ ] **Step 3: Implement.** `release` reads the size with `blockdev --getsize64`, resolves the by-path link with `readlink -f`, and finds bundles with `find /media/transfer -mindepth 1 -maxdepth 1 -type d`. `arrive` waits with `wait_for: path=<device> timeout=30`, then `blkid -o value -s LABEL`. The unit's name comes from `systemd-escape -p --suffix=mount /run/media/transfer` (the real path, because `/media` is a link to `run/media`), which is `run-media-transfer.mount`.
- [ ] **Step 4: Run, see them pass.** Then `--syntax-check` both playbooks.
- [ ] **Step 5: Commit** `feat(lab): guest steps and mount units for the transfer media (#TBD)`.

### Task 4: `Move-TransferMedia.ps1`

**Files:** Create `lab/hyperv/Move-TransferMedia.ps1`, `lab/hyperv/tests/Move-TransferMedia.Tests.ps1`.

**Interfaces:**
- `param([Parameter(Mandatory)][string]$Media, [string]$To, [switch]$Wipe, [switch]$Status, [switch]$Verify, [string]$LabRoot = (Join-Path $env:USERPROFILE 'HyperV\supply-chain'), [string]$PxeLabDir = '~/supply-chain')`, with `[CmdletBinding(SupportsShouldProcess)]` for `-WhatIf`.
- `Invoke-MediaGuestStep -Step <release|arrive|format> -VmName <string> -> pscustomobject` (the parsed `MEDIA_RESULT`). Throws if the line is missing or `ok` is false, quoting `error`.
- The move order: rule check; holder sweep (exactly the source, or none); slot 2 on the destination is empty; `release` on the source if it is running; `Remove-VMHardDiskDrive`; holder sweep (none); on `create` or `return`, `Remove-Item` the VHDX and `New-VHD -Dynamic -SizeBytes 64GB`; `Add-VMHardDiskDrive` at slot 2; `arrive` on the destination; `format` on `create` and `return`; custody line.

- [ ] **Step 1: Failing tests** (Hyper-V cmdlets, `Invoke-PxeSsh` and file writes mocked):
  - `It 'moves vetting to target A in order'`: `Assert-MockCalled` shows release, remove, add, arrive, in that order, and one custody line.
  - `It 'never detaches when release fails'`: release returns `error = PARTIAL`; `Remove-VMHardDiskDrive` is called 0 times; no custody line; the error names `.partial`.
  - `It 'refuses when another VM holds the VHDX'`: two holders; nothing is called after the sweep.
  - `It 'refuses when slot 2 on the destination is taken'`.
  - `It 'recreates the VHDX on -Wipe'`: `Remove-Item` and `New-VHD` with `-Dynamic` and 64 GB are called, then `format`.
  - `It 'writes nothing on -WhatIf'`: no Hyper-V change, no file write.
  - `It 'skips release when the source VM is off'`.
  - `It 'says where the media is when attach fails'`: `Add-VMHardDiskDrive` throws; the error says "attached to no VM".
  - `It '-Status reads only Hyper-V and the log'`: `Invoke-PxeSsh` is called 0 times.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Dot-source `LabCommon.ps1` and `TransferMedia.ps1`. The PXE IP comes from `Get-PxeUplinkIp`. The help block gives the four operator commands from the spec's live proof.
- [ ] **Step 4: Run, see them pass.** Run every Pester file, so the existing lab tests still pass.
- [ ] **Step 5: Commit** `feat(lab): Move-TransferMedia.ps1 moves media one way with a custody log (#TBD)`.

### Task 5: Docs before the live run

- [ ] **Step 1:** `lab/README.md`: a "Transfer media (crossing 2)" section. The four commands (create, deliver, return with `-Wipe`, status), what each refusal means, and where the custody log is. Short, for an operator.
- [ ] **Step 2:** `docs/as-built/05-lab-and-operations.md`: m2 in the diagram as a disk that moves, and the procedure. `python docs/as-built/check_pages.py`.
- [ ] **Step 3: Commit** `docs: describe the transfer media procedure (#TBD)`. Push the branch.

### Task 6: LIVE, GATED. Create, move, refuse, wipe

**Gates:** Joe's go-ahead (it covers the `-Wipe` deletion of `m2.vhdx`). Tasks 2 to 5 pass. Quiet times. Lab copy at `~/supply-chain` refreshed from this branch on the PXE VM (README step 2). Windows steps in the PowerShell tool with `-ExecutionPolicy Bypass`.

- [ ] **Step 1: Setup.** `transfer_media_hosts.yml`; then again for `changed=0`.
- [ ] **Step 2: Disk gate.** `(Get-PSDrive C).Free / 1GB` is at least 80. Record it.
- [ ] **Step 3: Create.** `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`. Check `Get-VHD` (dynamic, 64 GB), `blkid` (XFS, `SC-M2`), `findmnt /media/transfer` (rw), `cat /media/transfer/MEDIA-ID`.
- [ ] **Step 4: Stand-in bundle.** Ad-hoc Ansible on vet-git01: make `/media/transfer/target-a-test-1/` with two small files and a `BUNDLE-MANIFEST` from `sha256sum`. Record its SHA-256.
- [ ] **Step 5: Partial refusal.** Make `target-a-test-1.partial/`, try the move: refused with `PARTIAL`, m2 still on vet-git01. Remove the folder.
- [ ] **Step 6: Deliver.** `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. The custody line's hash equals Step 4's. On tgta-import01: `systemctl start run-media-transfer.mount`; `sha256sum -c BUNDLE-MANIFEST` passes; `touch /media/transfer/x` fails; `systemctl stop run-media-transfer.mount`.
- [ ] **Step 7: Sweep.** `Get-VM | Get-VMHardDiskDrive | ? Path -like '*m2.vhdx'`: exactly tgta-import01, location 2.
- [ ] **Step 8: Return.** `-To vet-git01` without `-Wipe`: refused. With `-Wipe`: back on vet-git01, `MEDIA-ID` only, and the file is about 132 MB again (the metadata of a fresh XFS on 64 GB; measured live, 2026-11-28).
- [ ] **Step 9: Log.** `Move-TransferMedia.ps1 -Media m2 -Verify` passes; `-Status` shows vet-git01.
- [ ] **Step 10: Restart (AC7).** With Joe's OK for a lab cycle: `Stop-Lab.ps1`, `Start-Lab.ps1`, then `findmnt /media/transfer` on vet-git01. If no cycle is allowed, reboot vet-git01 alone and record that.
- [ ] **Step 11: Screenshots** (`lab/tools/screenshots/`): tgta-import01's Hyper-V settings with m2 at SCSI location 2; the PowerShell window with the deliver, the refusal and the custody lines. No secrets.

### Task 7: Record the story

- [ ] **Step 1: As-built** "What was proven": each AC with the step that proved it. `check_pages.py`.
- [ ] **Step 2: `cross-enclave-architecture.md`:** crossing 2's lab row names m2, the move rules and the custody log.
- [ ] **Step 3: Vault:** implementation notes (decisions, the custody lines from the live run, issues); the Screenshots page under P1-F0-S5; the feature file's status.
- [ ] **Step 4: Commit** `docs: record the transfer media procedure (#TBD)`.

### Task 8: Finish

- [ ] **Step 1:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 2: PR** titled `feat(lab): one-way transfer media with a custody log (P1-F0-S5)`. Body: `Closes #TBD`, the plan's calls, the live custody lines, ending `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. `gh pr create --body-file`. Joe merges.

## Self-review

- **Spec coverage:** move (Tasks 4, 6; AC1); one VM (2, 4, 6; AC2); direction and wipe (2, 4, 6; AC3); custody and chain (2, 6; AC4); media format and ro mount (3, 6; AC5); partial and wrong-disk guards (3, 4, 6; AC6); restart (3, 6; AC7); record (5, 7, 8; AC8).
- **Names:** `m2`, `SC-M2`, `MEDIA-ID`, `/media/transfer`, `run-media-transfer.mount`, `transfer_media`, `MEDIA_RESULT`, `Test-TransferMove`, `Test-CustodyLog` match the spec and G6's P1-F6-S3 design.
- **Proportion:** one script, one playbook, two Pester files. No code bodies.
