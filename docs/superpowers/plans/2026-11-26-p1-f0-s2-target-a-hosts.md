# P1-F0-S2 Target A Hosts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tgta-import01 (10.77.0.140) and tgta-pilot02 (10.77.0.142) PXE-install `bootc/server:stable` from presets with no uplink, pass the S1 isolation checks, and join the lab's power scripts and health check.

**Architecture:**
- The same path as P1-F0-S1: two presets in `New-SupplyChainVm.ps1`, two `bootc_pxe_hosts` entries, and a `target_a` group under `isolated`, so `isolated.yml` and `lab_health.yml` cover them unchanged.
- The VM script learns an install memory (at least 4 GB) and a `-ApplyRunMemory` switch, so a 2 GB host can still install.
- A new Python test keeps each host's MAC, IP, disks and uplink the same across the four files that name them.

**Tech Stack:** Windows PowerShell 5.1 with the Hyper-V module, Pester 3.4.0 (ships with Windows; don't install another), Python 3.12 `unittest` with PyYAML in the acquire-tools job image, Ansible in the bootc-airgap tools container (`lab/run-tools.sh`).

**Spec:** `docs/superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md` (approved by Joe, 2026-11-26). Read it first, including its two diagrams in "The picture". It is the authority where this plan is silent.

## Global Constraints

- **Base.** Written against `main` at `a47a663`. It depends on neither #57 (PR #61) nor S9 (#82). Before Task 1, merge the newest `main` into `88-p1-f0-s2-target-a-hosts`, then re-check each task's **Interfaces** against the merged code. If something the plan names no longer exists, stop and report. Don't write around it.
- **Sibling stories** (#85, #86, #87) change the vetting job only. Expect text clashes in `lab/README.md`, `cross-enclave-architecture.md` and `docs/as-built/`; keep both texts when merging.
- **Sizes (P.17 and the spec):** tgta-import01 5 GB RAM, 60 GB OS disk, 100 GB data disk; tgta-pilot02 2 GB RAM, 40 GB OS disk, no data disk. Both 2 vCPUs, fixed memory, no uplink NIC.
- **Install memory:** the larger of 4 GB and the host's `MemoryGB`.
- **MACs:** `02:00:77:00:00:8c` (.140) and `02:00:77:00:00:8e` (.142), lowercase in YAML. Presets write them as `02007700008C` and `02007700008E`.
- **Target A's range:** 10.77.0.140 to 10.77.0.149.
- **Data disk:** device `/dev/sdb`, `size_gb: 100`, label `blobstore`, mount `/var/lib/blobstore` (the same Day-1 tasks as vet-store01).
- **Power order:** start `bootc-lab-pxe`, vet-store01, vet-git01, dmz-git01, acquire01, tgta-import01, tgta-pilot02; stop is the reverse. Stop timeouts: tgta-import01 600 s, tgta-pilot02 300 s.
- **Counts:** the power scripts handle seven VMs; `lab_health.yml` lists six hosts (the PXE VM is outside `supply_chain`).
- **tgta-import01 is not in `nexus_servers`.** That is P1-F7-S1's decision, because it would widen the telemetry proxy.
- **Python tests run in the job images on the PXE VM,** never on Windows Python (no PyYAML there). Use `.superpowers/sdd/2026-11-26-88-target-a-hosts/run-tests.sh` (Task 1). Pester runs on Windows: `powershell -ExecutionPolicy Bypass -Command "Invoke-Pester lab/hyperv/tests"`, from the PowerShell tool. `python docs/as-built/check_pages.py` may run on Windows.
- **No change to bootc-airgap and no pin move.**
- **Quiet times:** no install, PXE re-render, check run or power-script run between 01:40 and 02:20 UTC. Start an install only outside :17 to :30 and :47 to :58.
- **Ansible** runs with `lab/run-tools.sh` from a fresh lab copy on the PXE VM, `~/88-target-a-lab` (`lab/README.md` step 2, with that folder in place of `~/supply-chain`).
- **Commits:** Conventional Commits ending in `(#88)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message to a file with the Write tool and use `git commit -F`. If `git push` times out on port 22, retry up to 3 times with a short pause.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (not settled in the spec; tell Joe at the end)

1. **The consistency test lives in `lab/tests/test_lab_hosts.py`,** with its parsers inside the test module. No other code needs them.
2. **`-ApplyRunMemory` starts the VM again only if it was running.** An Off VM is resized and left off.
3. **`-ApplyRunMemory` stops gracefully and never forces.** It uses `Stop-VM` without `-TurnOff`, `-Force` or `-Save`. If the guest won't stop, Stop-VM's own error ends the script.
4. **A missing lab VM:** Start-Lab refuses before starting anything and names it. Stop-Lab reports it as `absent` and carries on, since stopping is the safe direction. Today both throw a raw `Get-VM` error.
5. **New-SupplyChainVm.ps1 gets its first Pester test file,** with the Hyper-V cmdlets mocked.
6. **The GitHub CI step** runs `lab/tests` in the `catalog` job, and the workflow's paths gain `lab/inventory/**`, `lab/hyperv/**` and `lab/tests/**`.
7. **The PXE re-render is checked by hashes:** every file under the role's `hosts/` folders, before and after. The four existing hosts' files must not change.

## Review Focus

Most likely first. Each line has its test in the task named.

1. **A parser that matches nothing passes every check.** A preset line in a new format would make the consistency test pass with zero hosts. Expected: the test fails if fewer presets or `$LabVms` rows are found than PXE hosts. Task 1, `test_parsers_find_every_host`.
2. **A MAC with hex letters typed in uppercase or with dashes.** .140 is the first lab MAC with letters. Expected: YAML MACs must be lowercase with colons, and presets compare equal after normalising. Task 1, `test_pxe_macs_are_lowercase_with_colons`.
3. **`-ApplyRunMemory` on a VM that is already the right size, or Off.** Expected: no stop when it already matches; resized but not started when Off. Task 2.
4. **A lab VM that doesn't exist yet** (a partial rebuild, or `main`'s scripts before the live task). Expected: Start-Lab says which and starts nothing; Stop-Lab marks it `absent`. Task 3.
5. **A 13-character host name in the health summary.** Expected: the columns still line up. Task 3, checked live in Task 5.

## File Structure

| File | Change | Task |
|---|---|---|
| `.superpowers/sdd/2026-11-26-88-target-a-hosts/run-tests.sh` | Create: copies the lab files to `~/88-target-a-hosts-test` on the PXE VM and runs `lab/tests` in acquire-tools | 1 |
| `lab/tests/test_lab_hosts.py` | Create: the cross-file host checks | 1, 3 |
| `lab/inventory/group_vars/pxe_servers.yml` | Two `bootc_pxe_hosts` entries | 1 |
| `lab/inventory/hosts.yml` | `target_a` group under `isolated`, with tgta-import01's `data_disk` | 1 |
| `lab/hyperv/New-SupplyChainVm.ps1` | Two presets (Task 1); install memory, `-ApplyRunMemory`, start action `Nothing` (Task 2) | 1, 2 |
| `.github/workflows/catalog.yml` | Run `lab/tests`; wider paths | 1 |
| `lab/hyperv/tests/New-SupplyChainVm.Tests.ps1` | Create: mocked Pester tests | 2 |
| `lab/hyperv/LabCommon.ps1` | Two `$LabVms` rows; "five" to "seven" | 3 |
| `lab/hyperv/Start-Lab.ps1`, `lab/hyperv/Stop-Lab.ps1` | The missing-VM handling; the order in their help text | 3 |
| `lab/hyperv/tests/LabCommon.Tests.ps1`, `Start-Lab.Tests.ps1`, `Stop-Lab.Tests.ps1` | Seven VMs, the new orders, the missing-VM cases | 3 |
| `lab/playbooks/lab_health.yml` | Summary column 12 to 14 characters | 3 |
| `lab/README.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md` | Target A hosts | 4, 6 |

---

### Task 1: Host data and the consistency test

**Files:**
- Create: `.superpowers/sdd/2026-11-26-88-target-a-hosts/run-tests.sh`, `lab/tests/test_lab_hosts.py`
- Modify: `lab/inventory/group_vars/pxe_servers.yml`, `lab/inventory/hosts.yml`, `lab/hyperv/New-SupplyChainVm.ps1` (the `$Presets` table only), `.github/workflows/catalog.yml`

**Interfaces:**
- Consumes: the files above as they are on `main`.
- Produces, in `test_lab_hosts.py` (module-level helpers, paths relative to the repo root found from `__file__`):
  - `load_pxe_hosts() -> dict[str, dict]`: name to `{"mac": str, "ip": str}` from `bootc_pxe_hosts`.
  - `load_inventory() -> dict[str, dict]`: name to `{"ip": str, "groups": set[str], "data_disk": dict | None}`, walking `all.children` recursively. Only hosts with `ansible_host` count; `bootc-lab-pxe` is skipped.
  - `parse_presets() -> dict[str, dict]`: name to `{"Mac", "UplinkMac", "MemoryGB", "DiskGB", "DataDiskGB", "NoUplink"}` from the `$Presets` lines; ints as `int`, `$true`/`$false` as `bool`.
  - `parse_lab_vms() -> list[dict]`: `{"Name", "Ip", "StopTimeoutSec"}` from `$LabVms` in `LabCommon.ps1`, in file order.
  - `norm_mac(s: str) -> str`: lowercase hex with colons, from either form.
  - Group name `target_a` (Task 3 and S3 rely on it).

- [ ] **Step 1: Write `run-tests.sh`.** Model it on `C:/Users/user/Documents/claude-code/asc-57-drop-evidence/.superpowers/sdd/2026-11-24-57-drop-evidence/run-tests.sh`. `WT=/c/Users/user/Documents/claude-code/asc-88-p1-f0-s2-target-a-hosts`; remote dir `~/88-target-a-hosts-test`; tar `lab/inventory lab/hyperv lab/tests`; image `ACQ` as in the model; one target, `lab`, that runs `python3 -m unittest discover -s lab/tests` with `-w /t`.

- [ ] **Step 2: Write the failing tests** in `lab/tests/test_lab_hosts.py` (class `LabHostsTest(unittest.TestCase)`):
  - `test_parsers_find_every_host`: `len(parse_presets()) >= len(load_pxe_hosts())`; `len(parse_lab_vms()) >= 5`; `parse_presets()["acquire01"]["MemoryGB"] == 2`.
  - `test_pxe_macs_are_lowercase_with_colons`: each PXE `mac` matches `^([0-9a-f]{2}:){5}[0-9a-f]{2}$`.
  - `test_every_pxe_host_has_a_matching_preset`: `norm_mac(preset["Mac"]) == pxe["mac"]` for each PXE host.
  - `test_lab_mac_ends_in_the_ip_octet`: `int(mac.split(":")[-1], 16) == int(ip.split(".")[-1])`.
  - `test_uplink_mac_rule`: a preset with `NoUplink` false has `UplinkMac` equal to its lab MAC with byte 4 `01`; one with `NoUplink` true has `UplinkMac == ""`.
  - `test_pxe_list_and_inventory_name_the_same_hosts`: the two name sets are equal, and each IP matches.
  - `test_data_disk_matches_preset`: for each inventory host with `data_disk`, `size_gb == preset["DataDiskGB"]` and `device == "/dev/sdb"`; for hosts without one, `DataDiskGB == 0`.
  - `test_isolated_hosts_have_no_uplink`: hosts in group `isolated` have `NoUplink` true; hosts in `acquire` false.
  - `test_target_a_hosts_are_in_their_range`: each `target_a` host's last octet is in `range(140, 150)`; the group holds exactly `{"tgta-import01", "tgta-pilot02"}`.
  - `test_target_a_presets_match_p17`: tgta-import01 `MemoryGB 5, DiskGB 60, DataDiskGB 100`; tgta-pilot02 `MemoryGB 2, DiskGB 40, DataDiskGB 0`.
  - `test_target_a_data_disk`: tgta-import01's `data_disk == {"device": "/dev/sdb", "size_gb": 100, "label": "blobstore", "mount": "/var/lib/blobstore"}`.
  - `test_lab_vms_ips_match_inventory`: every `$LabVms` row other than `bootc-lab-pxe` has the inventory IP; `bootc-lab-pxe` is `10.77.0.10`.

- [ ] **Step 3: Run them.** `bash .superpowers/sdd/2026-11-26-88-target-a-hosts/run-tests.sh lab`. Expected: the four target A tests fail (no such hosts); every other test passes. If any other test fails, the existing files disagree; stop and report.

- [ ] **Step 4: Add the host data.**
  - `pxe_servers.yml`: tgta-import01 (`02:00:77:00:00:8c`, .140) and tgta-pilot02 (`02:00:77:00:00:8e`, .142), `profile: server`, `disk: sda`, `state: install`, under a comment naming target A and S2. Leave .141 to S3 in the comment.
  - `hosts.yml`: under `isolated`, a `target_a` group with both hosts, tgta-import01's `data_disk` as in Global Constraints, and a comment that the range is .140 to .149 and pilot01 joins in S3.
  - `New-SupplyChainVm.ps1` `$Presets`: `'tgta-import01' = @{ Mac = '02007700008C'; UplinkMac = ''; MemoryGB = 5; DiskGB = 60; DataDiskGB = 100; NoUplink = $true }` and `'tgta-pilot02' = @{ Mac = '02007700008E'; UplinkMac = ''; MemoryGB = 2; DiskGB = 40; DataDiskGB = 0; NoUplink = $true }`. Add both to the `.EXAMPLE` block.

- [ ] **Step 5: Run the tests.** Same command. Expected: all pass.

- [ ] **Step 6: CI.** In `catalog.yml`, add a step `python -m unittest discover -s lab/tests -v` after the acquire tests, and add `lab/inventory/**`, `lab/hyperv/**`, `lab/tests/**` to both `paths` lists.

- [ ] **Step 7: Commit** `feat(lab): add the target A hosts to the PXE list, inventory and presets (#88)`.

### Task 2: Install memory and `-ApplyRunMemory`

**Files:**
- Modify: `lab/hyperv/New-SupplyChainVm.ps1`
- Create: `lab/hyperv/tests/New-SupplyChainVm.Tests.ps1`

**Interfaces:**
- Consumes: the presets from Task 1.
- Produces: new parameters `[int]$InstallMemoryGB` (default: the larger of 4 and `$MemoryGB`, after the preset is applied) and `[switch]$ApplyRunMemory`. Task 5's runbook uses `-Name tgta-pilot02 -ApplyRunMemory`.

- [ ] **Step 1: Write the failing Pester 3.4 tests.** Run the script with `& $script -Name <host>`. `Mock` `Get-VM`, `Get-VMSwitch` (returns `SwitchType = 'Private'`), `New-Item`, `New-VHD`, `New-VM`, `Set-VM`, `Get-VMNetworkAdapter`, `Rename-VMNetworkAdapter`, `Set-VMNetworkAdapter`, `Add-VMNetworkAdapter`, `Add-VMHardDiskDrive`, `Set-VMFirmware`, `Start-VM`, `Stop-VM`, `Set-VMMemory`. Cases:
  - `'tgta-pilot02 is created with 4 GB to install'`: `Assert-MockCalled New-VM -ParameterFilter { $MemoryStartupBytes -eq 4GB }`; output names 2 GB as the run size and the `-ApplyRunMemory` command.
  - `'tgta-import01 is created with 5 GB and a 100 GB data disk'`: `New-VM` with `5GB`; `New-VHD` with `-SizeBytes 100GB`; `Add-VMHardDiskDrive` with `ControllerLocation 1`.
  - `'an isolated host gets no uplink adapter'`: `Add-VMNetworkAdapter` called 0 times for both new hosts.
  - `'a new VM gets start action Nothing'`: `Set-VM` with `$AutomaticStartAction -eq 'Nothing'`.
  - `'ApplyRunMemory resizes a running VM and starts it again'`: `Get-VM` returns `State Running, MemoryStartup 4GB`. Expect `Stop-VM` once with no `TurnOff`, `Force` or `Save`; `Set-VMMemory` with `$StartupBytes -eq 2GB`; `Start-VM` once; `New-VM` 0 times.
  - `'ApplyRunMemory leaves a VM that already matches'`: `MemoryStartup 2GB`. `Stop-VM` and `Set-VMMemory` 0 times.
  - `'ApplyRunMemory resizes an Off VM and leaves it off'`: `State Off`. `Set-VMMemory` once; `Start-VM` 0 times.
  - `'ApplyRunMemory refuses a VM that does not exist'`: `Get-VM` returns nothing; `{ & $script -Name tgta-pilot02 -ApplyRunMemory } | Should Throw`.

- [ ] **Step 2: Run them.** `powershell -ExecutionPolicy Bypass -Command "Invoke-Pester lab/hyperv/tests/New-SupplyChainVm.Tests.ps1"`. Expected: the install-memory, start-action and `ApplyRunMemory` cases fail.

- [ ] **Step 3: Implement.** After presets are applied, compute `$InstallMemoryGB` if not given. `New-VM` uses it. `Set-VM` adds `-AutomaticStartAction Nothing`. The `-ApplyRunMemory` branch sits beside `-ConnectUplink`, before any create step, and returns. The final message says the run size and, when it differs, the `-ApplyRunMemory` command to run after the install. Update `.DESCRIPTION` and `.EXAMPLE`.

- [ ] **Step 4: Run all Pester tests.** `powershell -ExecutionPolicy Bypass -Command "Invoke-Pester lab/hyperv/tests"`. Expected: all pass, the S6 files unchanged.

- [ ] **Step 5: Commit** `feat(lab): install small VMs with 4 GB, then apply their run memory (#88)`.

### Task 3: Power scripts and the health summary

**Files:**
- Modify: `lab/hyperv/LabCommon.ps1`, `lab/hyperv/Start-Lab.ps1`, `lab/hyperv/Stop-Lab.ps1`, the three S6 test files, `lab/playbooks/lab_health.yml`, `lab/tests/test_lab_hosts.py`

**Interfaces:**
- Consumes: `parse_lab_vms()`, `load_inventory()` (Task 1).
- Produces: `$LabVms` with seven rows in the start order from Global Constraints. Stop-Lab's per-VM action text `absent` for a missing VM.

- [ ] **Step 1: Write the failing tests.**
  - Python: `test_every_supply_chain_host_is_in_lab_vms` (inventory names equal `$LabVms` names minus `bootc-lab-pxe`); `test_lab_vms_order` (`bootc-lab-pxe` first; the last two are `tgta-import01`, `tgta-pilot02`; tgta-import01 `StopTimeoutSec == 600`, tgta-pilot02 `300`).
  - `LabCommon.Tests.ps1`: stop order `tgta-pilot02,tgta-import01,acquire01,dmz-git01,vet-git01,vet-store01,bootc-lab-pxe`; count 7; first `tgta-pilot02`.
  - `Start-Lab.Tests.ps1`: the started order string gains `,tgta-import01,tgta-pilot02`. New case `'refuses before starting anything when a lab VM does not exist'`: `Get-VM` throws for `tgta-pilot02`; expect return 1, `Start-VM` 0 times, and output naming `tgta-pilot02`.
  - `Stop-Lab.Tests.ps1`: new case `'marks a missing VM absent and stops the rest'`: `Get-VM` throws for `tgta-pilot02`; its row action is `absent`; the other six are stopped in order.

- [ ] **Step 2: Run them.** Pester and `run-tests.sh lab`. Expected: the new cases fail.

- [ ] **Step 3: Implement.**
  - `LabCommon.ps1`: two rows (`10.77.0.140`, 600; `10.77.0.142`, 300); "five" to "seven" in the help.
  - `Start-Lab.ps1`: in the fail-fast loop, a `Get-VM` error adds `"<name> does not exist"` to the refusal list. The message points to `lab/README.md` step 16. Update the order in the help.
  - `Stop-Lab.ps1`: in `Invoke-LabStop`, a missing VM gets action `absent` and doesn't halt. `Set-LabVmPolicy` skips a missing VM with a warning (`LabCommon.ps1`). Update the order in the help.
  - `lab_health.yml`: `'%-12s %-9s %s'` becomes `'%-14s %-9s %s'` in both places.

- [ ] **Step 4: Run them.** `Invoke-Pester lab/hyperv/tests` and `run-tests.sh lab`. Expected: all pass.

- [ ] **Step 5: Commit** `feat(lab): add the target A hosts to the power scripts and health summary (#88)`.

### Task 4: Docs before the live run

**Files:**
- Modify: `lab/README.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md`

- [ ] **Step 1: `lab/README.md`.**
  - The diagram: tgta-import01 and tgta-pilot02 on the lab switch, labelled "target A: no uplink, no default route".
  - The host table: two rows from Global Constraints. Under it, one line on install memory.
  - A new **step 16, "Target A hosts (Windows, then the VM)"**, modelled on step 6: the RAM check, the two `New-SupplyChainVm.ps1` calls one at a time, `-ApplyRunMemory` for tgta-pilot02 after its install, then `isolated.yml --limit target_a`.
  - The power section: seven VMs and the new orders. The teardown list gains both names.
  - The flat-switch paragraph: target A is reachable from every lab host until P1-F0-S4.
- [ ] **Step 2: `cross-enclave-architecture.md`.** In "Architecture overview", after the S1 note, an *In the proof of concept* (story P1-F0-S2) note. It says: target A is tgta-import01 and tgta-pilot02, from the same image; no uplink; no route; the flat switch until S4; and S4's target A rule (accept only .140 to .149 and .10).
- [ ] **Step 3: `docs/as-built/05-lab-and-operations.md`.** "Five hosts" becomes seven VMs; the Mermaid diagram gains both hosts; the host table gains two rows; "Isolation" names target A; "Limits and open items" gains the flat-switch limit for target A and P1-F7-S1's telemetry decision. Leave "What was proven" for Task 6.
- [ ] **Step 4: Check.** `python docs/as-built/check_pages.py`. Expected: no findings.
- [ ] **Step 5: Commit** `docs: describe the target A hosts (#88)`. Push the branch.

### Task 5: LIVE, GATED. Create, install and check the hosts

**Gates:** Joe's go-ahead. Tasks 1 to 4 pass. Not between 01:40 and 02:20 UTC; start each install outside :17 to :30 and :47 to :58. Run the Windows steps in the PowerShell tool with `-ExecutionPolicy Bypass`, from this worktree.

- [ ] **Step 1: Lab copy.** Run `lab/fetch-roles.sh`, then copy the lab to `~/88-target-a-lab` (README step 2). Run `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/isolated.yml lab/playbooks/lab_health.yml`. Expected: OK.
- [ ] **Step 2: The RAM and disk gate.** On Windows: `(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB` (GB) and `(Get-PSDrive C).Free / 1GB`. **Stop if free RAM is under 12 GB** or the disk under 200 GB, and report to Joe. Record both.
- [ ] **Step 3: Hashes before.** On the PXE VM: `sudo find /var/lib/tftpboot /var/www/bootc -path '*/hosts/*' -type f -exec sha256sum {} + | sort -k2 > ~/88-pxe-before.txt`, and copy `/etc/dnsmasq.d/` to `~/88-dnsmasq-before/`.
- [ ] **Step 4: Re-render.** `lab/run-tools.sh ansible-playbook lab/playbooks/pxe_hosts.yml`. Then hash again into `~/88-pxe-after.txt`. Expected: the only differences are new files for `02:00:77:00:00:8c`, `02:00:77:00:00:8e`, `tgta-import01` and `tgta-pilot02`. The dnsmasq diff adds only their two `dhcp-host` lines. Anything else: stop and report.
- [ ] **Step 5: tgta-import01.** `New-SupplyChainVm.ps1 -Name tgta-import01`. Then `lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml --limit tgta-import01` (it waits for the install). Expected: the data disk tasks change; every check passes.
- [ ] **Step 6: tgta-pilot02.** Only after Step 5 ends. `New-SupplyChainVm.ps1 -Name tgta-pilot02` (4 GB). Run `isolated.yml --limit tgta-pilot02`, which waits for the install. Then `New-SupplyChainVm.ps1 -Name tgta-pilot02 -ApplyRunMemory`. Expected: `(Get-VM tgta-pilot02).MemoryStartup` is 2 GB, and the host answers again. If the install fails at 4 GB, stop and report.
- [ ] **Step 7: The S1 checks.** `isolated.yml --limit target_a` twice. Expected: the second run `changed=0`, failed=0. Then `isolated.yml` once on the whole group. Expected: all six hosts pass, `changed=0`. Save the output.
- [ ] **Step 8: Hyper-V proof.** `Get-VMNetworkAdapter -VMName tgta-import01, tgta-pilot02 | Select VMName, Name, SwitchName, MacAddress`. Expected: one adapter each, named `lab`, on `bootc-lab`. Also `Get-VM tgta-* | Select Name, MemoryStartup, AutomaticStartAction`: 5 GB and 2 GB, both `Nothing`.
- [ ] **Step 9: Reboot.** Restart tgta-import01 from the PXE VM (`sudo systemctl reboot`), then `findmnt /var/lib/blobstore`. Expected: `/dev/sdb` with label `blobstore`, about 100 G.
- [ ] **Step 10: Memory at rest.** In each new guest, `free -m`. On Windows, free RAM again. Record them; they are P1-F7-S1's starting point.
- [ ] **Step 11: Health and power.** `lab_health.yml`. Expected: six hosts, all `ok`, the columns aligned. Then `Start-Lab.ps1 -WhatIf` and `Stop-Lab.ps1 -WhatIf`. Expected: seven VMs, in the new orders, nothing changed. Save the output.

### Task 6: Record the story, and the PR

**Files:** `docs/as-built/05-lab-and-operations.md`, `lab/README.md` (only if Task 5 changed a fact), and the vault notes below.

- [ ] **Step 1: As-built.** In "What was proven", the S2 results: both hosts installed from presets, the checks green on a second run, the data disk survives a reboot, and the measured memory. Replace the sample `lab_health.yml` table with the six-host one from Task 5. Run `python docs/as-built/check_pages.py`. Commit `docs(as-built): record the target A hosts (#88)`.
- [ ] **Step 2: Vault** (under `C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/`):
  - `implementation-notes.md`: a `## P1-F0-S2 Target A hosts (<date>)` section with decisions, the runbook as executed, issues hit, the result, story seeds and doc divergences. Add two rows to the As-built inventory table.
  - `screenshots/Screenshots.md`: under P1-F0-S2, the Task 5 check output as text (`isolated.yml` second run, the Hyper-V adapter list, `lab_health.yml`). No secrets.
  - `plan/features/P1-F0 Lab enclaves and transfer media.md`: S2's status, issue #88 and record link.
  - `plan/Kanban.md`: move the S2 card.
- [ ] **Step 3: PR.** Push, then open a PR to `main` titled `feat(lab): target A hosts, import station and bootc pilot (P1-F0-S2)`, with `Closes #88`. The body lists the plan's calls and the measured memory. Joe merges.

## Self-review

- **Spec coverage:** hosts and sizes (Tasks 1, 2, 5); data disk and its size (1, 5); install memory (2, 5); start action (2); the `target_a` group and range (1); the S1 checks and their re-run (5); power order and the missing-VM case (3); the health column (3); the consistency test and CI (1, 3); isolation now and after S4 (4); the record (4, 6); the RAM gate and quiet times (Global Constraints, 5); the PXE compare (5). Sibling and later-story notes stay in the spec; S3, S4, F7-S1 and F8-S3 read them there.
- **Names:** `target_a`, `InstallMemoryGB`, `-ApplyRunMemory`, `absent`, `parse_presets`, `parse_lab_vms`, `load_inventory`, `load_pxe_hosts` and `norm_mac` are used the same way in every task.
- **Proportion:** signatures, test names and values only; no code bodies.
