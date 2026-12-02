# P1-F0-S3 Package-Mode Pilot Host Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tgta-pilot01 (10.77.0.141) installs AlmaLinux 10.3 in package mode by PXE, from a fixed repo on the PXE VM. It runs with no enabled repo, nginx at the old advisory build, and passes the lab checks. The install repo is deleted after, and a closure report shows what the catalog lacks for this host.

**Architecture:**
- bootc_pxe's per-host `ks_url` points the pilot's GRUB entry at a Kickstart this repo renders. No bootc-airgap change.
- A throwaway container on the PXE VM builds the install repo from 10.3 BaseOS and AppStream, checks every signature, and dry-runs the closure.
- `lab_host_mode` (image or package) lets the shared checks branch. Package hosts get their own check file.
- A one-off script feeds the pilot's rpmdb to #46's closure checker as a baseline.

**Tech Stack:** Ansible in the bootc-airgap tools container (`lab/run-tools.sh`); bash on the PXE VM; podman with the acquire-tools image (AlmaLinux 10.3, Python 3.12, dnf); Kickstart and `ksvalidator -v RHEL10`; Python 3.12 `unittest` in the job image; Windows PowerShell 5.1 with Pester 3.4.0.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f0-s3-package-mode-pilot-design.md`. Read it first. It is the authority where this plan is silent.

## Global Constraints

- **Base:** written against `main` at `9e830d6`. Merge the newest `main` first (Task 1).
- **Host:** tgta-pilot01, 10.77.0.141, MAC `02:00:77:00:00:8d` (YAML) and `02007700008D` (preset). 2 GB run, 4 GB install, 40 GB OS disk, no data disk, no uplink, 2 vCPUs.
- **Power order:** start pxe, vet-store01, vet-git01, dmz-git01, acquire01, tgta-import01, **tgta-pilot01**, tgta-pilot02; stop is the reverse. Stop timeout 300 s. `$LabVms` has 8 rows; `lab_health.yml` lists 7 hosts.
- **Old advisory build:** `nginx-2:1.26.3-16.el10_3.1.alma.3.x86_64`, `nginx-core-2:1.26.3-16.el10_3.1.alma.3.x86_64`, `nginx-filesystem-2:1.26.3-16.el10_3.1.alma.3.noarch`. Compare with `rpm -q --qf '%{NAME}-%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}\n'`.
- **Repo URLs:** `https://repo.almalinux.org/almalinux/10.3/{BaseOS,AppStream}/x86_64/os/`, with `https://vault.almalinux.org/10.3/...` as the second `baseurl` (lesson I1.1).
- **Web paths:** repo `/var/www/bootc/supply-chain/pilot01-install/`, Kickstart `/var/www/bootc/supply-chain/tgta-pilot01.ks`, both served under `http://10.77.0.10/bootc/supply-chain/`.
- **No change to bootc-airgap and no pin move.**
- **Python tests run in the job image on the PXE VM,** never on Windows Python. Pester runs on Windows from the PowerShell tool: `powershell -ExecutionPolicy Bypass -Command "Invoke-Pester lab/hyperv/tests"`.
- **Quiet times:** nothing live from 01:40 to 02:20 UTC. Start the install outside :17 to :30 and :47 to :58.
- **Secrets:** the Kickstart holds the admin password hash. Never print it, screenshot it or commit a rendered copy.
- **Commits:** Conventional Commits ending in `(#TBD)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write each message with the Write tool and use `git commit -F`.
- **Writing:** plain words, about an 8th-grade level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **The package list lives in `lab/files/pilot01-packages.txt`.** The build script and the Kickstart template both read it, so they can't drift.
2. **The build keeps no cache.** Each `build` starts from empty, so a rebuild is the same as the first.
3. **`remove` is safe to run twice.** A missing folder is not an error; the 404 checks still run.
4. **The closure report never fails the run.** It prints the gaps; they are findings, not test failures.

## Review Focus

Most likely first.

1. **A check that skips everything for package mode passes on an empty host.** Expected: `package_host_checks.yml` runs eight asserts, and the summary counts them. Task 3, checked live in Task 6.
2. **The repo resolves from the internet, not from itself.** Expected: the dry-run names `--repo pilot` only, inside a container with `--network none`. Task 2.
3. **A vendor repo comes back enabled.** Expected: check 4 reads `dnf repolist --enabled`, not the files. Task 3.
4. **The Kickstart picks the wrong disk.** Expected: `ignoredisk` uses the slot-0 by-path, from the same anchor as `pxe_servers.yml`. Task 2.
5. **The repo or Kickstart left on the web root.** Expected: AC7's two 404s. Task 6.

## File Structure

| File | Change | Task |
|---|---|---|
| `.superpowers/sdd/2026-11-27-p1-f0-s3-package-pilot/run-tests.sh` | Create: the test runner | 1 |
| `lab/tests/test_lab_hosts.py` | pilot01 in the target A tests; mode tests | 1 |
| `lab/inventory/hosts.yml` | pilot01 in `target_a`; new `package_mode` group | 1 |
| `lab/inventory/group_vars/pxe_servers.yml` | pilot01 entry with `ks_url` | 1 |
| `lab/inventory/group_vars/all.yml` | `lab_host_mode: image` | 1 |
| `lab/inventory/group_vars/package_mode.yml` | Create: mode, old NEVRAs, allowed repos | 1 |
| `lab/hyperv/New-SupplyChainVm.ps1` | pilot01 preset | 1 |
| `lab/hyperv/LabCommon.ps1` and tests | pilot01 row, "seven" to "eight" | 1 |
| `lab/files/pilot01-packages.txt` | Create: the package list | 2 |
| `lab/tools/pilot-install-repo.sh` | Create: `build` and `remove` | 2 |
| `lab/playbooks/package_pilot_media.yml`, `lab/playbooks/templates/tgta-pilot01.ks.j2` | Create: render and validate | 2 |
| `lab/playbooks/tasks/host_checks.yml`, `tasks/package_host_checks.yml`, `lab_health.yml` | Mode branch | 3 |
| `lab/tools/pilot-closure.sh` | Create: the closure report | 4 |
| `lab/README.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md` | The pilot | 5, 7 |

---

### Task 1: Gate, test runner and host data

**Files:**
- Create: `.superpowers/sdd/2026-11-27-p1-f0-s3-package-pilot/run-tests.sh`, `lab/inventory/group_vars/package_mode.yml`
- Modify: `lab/tests/test_lab_hosts.py`, `lab/inventory/hosts.yml`, `lab/inventory/group_vars/pxe_servers.yml`, `lab/inventory/group_vars/all.yml`, `lab/hyperv/New-SupplyChainVm.ps1`, `lab/hyperv/LabCommon.ps1`, `lab/hyperv/tests/LabCommon.Tests.ps1`, `Start-Lab.Tests.ps1`, `Stop-Lab.Tests.ps1`

**Interfaces:**
- Consumes: `load_pxe_hosts`, `load_inventory`, `parse_presets`, `parse_lab_vms`, `norm_mac` (S2); the `os_disk_slot0` anchor `*os_disk` (#91); `bootc_pxe_hosts[].ks_url` (bootc_pxe at `eb78bdd`).
- Produces: group `package_mode`; vars `lab_host_mode`, `pilot_advisory_old` (list of three strings), `pilot_allowed_repos` (list, default `[]`).

- [ ] **Step 1: Gate.** `git fetch && git merge origin/main`. Confirm S2 (#92) and #91 are in `main`. Re-check each Interface above in the merged code: the five helpers exist with those names; `pxe_servers.yml` has the `os_disk` anchor; `git -C ../architecture-bootc-airgap show eb78bdd:ansible/roles/bootc_pxe/templates/` still uses `ks_url` for `inst.ks`; `lab_rpm_host.yml` still runs `ksvalidator`. If S4's firewall story merged first, read it: pilot01 must join its target A rules. **Stop and report** if anything differs.
- [ ] **Step 2: Runner.** Copy `C:/Users/user/Documents/claude-code/asc-86-p1-f4-s3-catalog-match/.superpowers/sdd/2026-11-26-p1-f4-s3-catalog-match/run-tests.sh`. Set `WT` to this worktree, the remote dir to `~/tbd-s3-pilot-test`, tar `lab/inventory lab/hyperv lab/tests lab/files lab/playbooks`, one target `lab` running `python3 -m unittest discover -s lab/tests`.
- [ ] **Step 3: Failing tests** in `test_lab_hosts.py`:
  - Update `test_target_a_hosts_are_in_their_range`: the set is `{"tgta-import01", "tgta-pilot01", "tgta-pilot02"}`.
  - Update `test_target_a_presets_match_p17`: add tgta-pilot01 `MemoryGB 2, DiskGB 40, DataDiskGB 0`.
  - Update `test_lab_vms_order`: the last three are import01, pilot01, pilot02.
  - New `test_package_mode_hosts_use_their_own_kickstart`: every `package_mode` host has a `ks_url` ending `/bootc/supply-chain/<name>.ks`; no other host has a `ks_url`.
  - New `test_package_mode_vars`: `group_vars/package_mode.yml` sets `lab_host_mode: package`, three `pilot_advisory_old` entries all at `1.26.3-16.el10_3.1.alma.3`, and `pilot_allowed_repos == []`; `all.yml` sets `lab_host_mode: image`.
- [ ] **Step 4: Run, see them fail.** `bash .superpowers/sdd/2026-11-27-p1-f0-s3-package-pilot/run-tests.sh lab`. Expected: the five tests above fail; the rest pass.
- [ ] **Step 5: Add the data.** As the spec's host table says. `hosts.yml`: pilot01 under `target_a`; `package_mode` under `supply_chain` with pilot01; replace the "joins in S3" comment. Pester: update the order and count tests to eight VMs.
- [ ] **Step 6: Run, see them pass.** The runner, then Pester. Expected: all pass.
- [ ] **Step 7: Commit** `feat(lab): add tgta-pilot01 as a package-mode host (#TBD)`.

### Task 2: The install repo and the Kickstart

**Files:**
- Create: `lab/files/pilot01-packages.txt`, `lab/tools/pilot-install-repo.sh`, `lab/playbooks/package_pilot_media.yml`, `lab/playbooks/templates/tgta-pilot01.ks.j2`
- Modify: `lab/tests/test_lab_hosts.py`

**Interfaces:**
- `pilot-install-repo.sh build [--image <ref>]`: exit 0 only if every RPM passes `rpmkeys --checksig` and the dry-run resolves. Prints `signatures: <n> ok`, `dry-run: ok`, `size: <MB>`. Default image: the `acquire-tools` ref in `group_vars/all.yml`.
- `pilot-install-repo.sh remove`: deletes both paths; exit 0 only if both URLs return 404.
- `package_pilot_media.yml` (hosts `pxe_servers`, `become: true`): renders the template, then `ksvalidator -v RHEL10`. Var `__http_root` as in `lab_rpm_host.yml`.

- [ ] **Step 1: Failing tests** in `test_lab_hosts.py`:
  - `test_package_list_pins_old_nginx`: `pilot01-packages.txt` has `nginx-1.26.3-16.el10_3.1.alma.3`, `@core`, `firewalld` and `gnupg2`, and no other nginx line.
  - `test_kickstart_template_is_package_mode`: the template has no `ostreecontainer`; has `url --url=http://{{ lab_pxe_ip }}/bootc/supply-chain/pilot01-install/`, `%packages --exclude-weakdeps`, `firewall --enabled --service=ssh`, `com_redhat_kdump --disable`, and `ignoredisk --only-use=` with the slot-0 path; its `%post` sets `enabled=0` and disables `dnf-makecache.timer`.
  - `test_kickstart_reads_the_package_list`: the template includes `pilot01-packages.txt` (a `lookup('file', ...)`), not its own list.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** The script follows the spec's steps 1 to 5. Run steps 1 to 4 in one container with network; run the dry-run in a second container with `--network none` and the output folder mounted read-only. Stage in `~/pilot01-install.build/`, then `sudo rsync --delete` to the web path and `sudo restorecon -R`. The repo file in the container names both `baseurl`s per repo. `-g` takes the comps file named in BaseOS's `repomd.xml`.
- [ ] **Step 4: Run, see them pass.** Also `bash -n lab/tools/pilot-install-repo.sh` and `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/package_pilot_media.yml`.
- [ ] **Step 5: Commit** `feat(lab): build a fixed install repo and Kickstart for the package pilot (#TBD)`.

### Task 3: Checks that know the host's mode

**Files:**
- Create: `lab/playbooks/tasks/package_host_checks.yml`
- Modify: `lab/playbooks/tasks/host_checks.yml`, `lab/playbooks/isolated.yml`, `lab/playbooks/lab_health.yml`, `lab/tests/test_lab_hosts.py`

**Interfaces:**
- `package_host_checks.yml`: included from `isolated.yml` when `lab_host_mode == 'package'`. Reads `pilot_advisory_old`, `pilot_allowed_repos`. Ends with a `debug` line `package checks: 8 of 8 passed`.
- `host_checks.yml`: the `bootc status` and podman tasks gain `when: lab_host_mode | default('image') == 'image'`.

- [ ] **Step 1: Failing tests:**
  - `test_host_checks_branch_on_mode`: every task in `host_checks.yml` that runs `bootc` or `podman` has a `when` naming `lab_host_mode`.
  - `test_package_checks_cover_the_spec`: `package_host_checks.yml` has eight `assert` tasks, and names `/run/ostree-booted`, `almalinux-release`, `repolist`, `dnf-makecache.timer`, `pilot_advisory_old`, `pilot_allowed_repos`, `firewalld` and `gnupg2`.
  - `test_lab_health_skips_bootc_for_package_hosts`: its two bootc tasks have the same `when`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** the eight checks of the spec's section 5. Check 4 parses `dnf repolist --enabled -q`; an empty list passes when `pilot_allowed_repos` is empty. Check 5 greps `enabled=0` in `/etc/yum.repos.d/almalinux-*.repo`.
- [ ] **Step 4: Run, see them pass.** Plus `--syntax-check` on both playbooks.
- [ ] **Step 5: Commit** `feat(lab): branch the host checks on image or package mode (#TBD)`.

### Task 4: The closure report

**Files:** Create `lab/tools/pilot-closure.sh`.

**Interfaces:**
- `pilot-closure.sh [--out <dir>]` on the PXE VM. Default out `~/s3-pilot-closure/`. Writes `rpm-qa.txt`, `baseline-ref.txt`, `closure.txt`. Exit 0 even with findings; non-zero only if a step can't run.
- Uses `SIZING_BASELINE_ROOTS`, `SIZING_BASELINE_IMAGES` and `--rpm-only` (`catalog/sizing/measure.py`, #46), and `check_closure.py --catalog --measured --candidates`.

- [ ] **Step 1: Gate.** Read `catalog/sizing/measure.py`, `run.sh` and `check_closure.py` on the merged `main`. Confirm the env var names, `--rpm-only`, and how `baseline_releasever` reads the root. Stop and report if they differ.
- [ ] **Step 2: Implement.** Fetch with Ansible ad hoc (`archive` then `fetch`) as labadmin. Unpack to `<out>/root/usr/lib/sysimage/rpm`. Copy `catalog/` to `<out>/catalog` and set its `candidates.yaml` `baseline.images` to the one pilot ref, so CLOSURE_STALE stays quiet. Run both tools in the acquire-tools container, with the scratch copy mounted.
- [ ] **Step 3: Check.** `bash -n`; `shellcheck` if the tools container has it.
- [ ] **Step 4: Commit** `feat(lab): report the catalog's closure gaps for the package pilot (#TBD)`.

### Task 5: Docs before the live run

- [ ] **Step 1:** `lab/README.md`: a "Package-mode pilot" section with the seven live-proof steps from the spec, and the warning that the repo is deleted after the install.
- [ ] **Step 2:** `docs/as-built/05-lab-and-operations.md`: pilot01 in the diagram and host table; the mode switch under "Isolation". Run `python docs/as-built/check_pages.py`.
- [ ] **Step 3: Commit** `docs: describe the package-mode pilot (#TBD)`. Push the branch.

### Task 6: LIVE, GATED. Build, install, check, remove

**Gates:** Joe's go-ahead for the batch. Tasks 1 to 5 pass. Quiet times as above. Windows steps in the PowerShell tool.

- [ ] **Step 1: Lab copy.** `lab/fetch-roles.sh`; copy the lab to `~/tbd-s3-lab` on the PXE VM (README step 2).
- [ ] **Step 2: RAM gate.** Free RAM on Windows at least 8 GB. Below that, stop and report.
- [ ] **Step 3: Build.** `lab/tools/pilot-install-repo.sh build`. Expected: the three lines. Record the size.
- [ ] **Step 4: Render.** `package_pilot_media.yml`, then `pxe_hosts.yml`. Hash the role's `hosts/` files before and after, as S2 did. Expected: only new files for `02:00:77:00:00:8d` and tgta-pilot01, and one new `dhcp-host` line. Read the new GRUB file: `inst.ks` is the `ks_url`.
- [ ] **Step 5: Install.** `New-SupplyChainVm.ps1 -Name tgta-pilot01`. Then `isolated.yml --limit tgta-pilot01` (waits for SSH). Then `-ApplyRunMemory`. If Anaconda stops on a missing package, add it to the list, rebuild, and record it as an issue.
- [ ] **Step 6: Checks.** `isolated.yml` on all `isolated` hosts, twice. Expected: second run `changed=0`, and `package checks: 8 of 8 passed` for pilot01. Then `lab_health.yml`: seven hosts, pilot01 shows `package mode`.
- [ ] **Step 7: Remove.** `pilot-install-repo.sh remove`. Expected: two 404s. Then `isolated.yml --limit tgta-pilot01` again: still green.
- [ ] **Step 8: Closure.** `lab/tools/pilot-closure.sh`. Save `closure.txt`.
- [ ] **Step 9: Screenshots.** With `lab/tools/screenshots/`: an SSH session on pilot01 showing `dnf repolist` and `rpm -q nginx`; the `isolated.yml` recap. No Kickstart on screen.
- [ ] **Step 10: Power.** `Start-Lab.ps1 -WhatIf`, `Stop-Lab.ps1 -WhatIf`: eight VMs in order.

### Task 7: Record the story

- [ ] **Step 1: As-built.** "What was proven": the install, the checks, the 404s, the closure result. `python docs/as-built/check_pages.py`.
- [ ] **Step 2: `cross-enclave-architecture.md`:** the lab section names a package-mode pilot in target A.
- [ ] **Step 3: Vault:** `implementation-notes.md` gains a P1-F0-S3 section: decision F0S3.1 (the spike answer), the build size, any missing package hit, the closure findings, and story seeds (the third baseline if Call 1 is (a)). Screenshots page under P1-F0-S3. The feature file's S3 status.
- [ ] **Step 4: Commit** `docs: record the package-mode pilot (#TBD)`.

### Task 8: Finish

- [ ] **Step 1:** `python docs/superpowers/sync_to_vault.py`. Check the Implementation plans table has the S3 row.
- [ ] **Step 2: PR** titled `feat(lab): package-mode pilot host tgta-pilot01 (P1-F0-S3)`. Body: `Closes #TBD`, the plan's calls, the repo size, the closure findings, and the screenshots. It ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Write it to a file and use `gh pr create --body-file`. Joe merges.

## Self-review

- **Spec coverage:** spike record (Tasks 7, AC1); repo build and dry-run (2, 6; AC2); host (1, 6; AC3); no enabled repos (3, 6; AC4); old build (3, 6; AC5); mode switch on all hosts (3, 6; AC6); removal (2, 6; AC7); consistency (1; AC8); closure (4, 6; AC9); screenshots and vault (6, 7, 8; AC10).
- **Names:** `lab_host_mode`, `package_mode`, `pilot_advisory_old`, `pilot_allowed_repos`, `pilot-install-repo.sh`, `package_pilot_media.yml` and `package_host_checks.yml` match the spec.
- **Proportion:** a small host story with one new path (the Kickstart). No code bodies.
