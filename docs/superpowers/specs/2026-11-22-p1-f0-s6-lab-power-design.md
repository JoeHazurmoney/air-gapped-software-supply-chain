# P1-F0-S6 Lab power-down and bring-up: design

Issue [#34](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/34). Approved by Joe on 2026-11-22.

## Intent
Joe wants to switch the Windows PC off between lab sessions without losing data, and to know quickly, on one screen, that the lab came back healthy. Today this is done by hand from a vault note ("Lab shutdown and startup"). That note fixes the order: the PXE VM is the last to go off and the first to come on, because every host gets its lab address from the PXE VM's DHCP.

## Goals
- `lab/hyperv/Stop-Lab.ps1` and `lab/hyperv/Start-Lab.ps1` do the manual note's steps, in order, with waits and clear output.
- `lab/playbooks/lab_health.yml` gives a read-only, one-screen verdict after bring-up.
- A full cycle (stop, Windows restart, start, health) passes, and data survives.

## Non-goals
- Backups (`gitlab_backup.yml` exists; a Nexus backup is a separate story).
- Moving the lab off this PC.
- Triggering acquire runs that were missed while the PC was off. This is left for P1-F2-S5, which turns the schedule on (Claude's call).

## Anti-goals
These would make the work a failure even if it ran:
- A VM saved (`-Save`) or turned off without `-Force`.
- A host key accepted without being checked.
- A health check that writes anything.
- A health check that fails just because a host is applying a bootc update.

## Constraints
- **Language:** Hyper-V is Windows-only, so the two scripts are Windows PowerShell 5.1 with `#Requires -Modules Hyper-V`, run with `-ExecutionPolicy Bypass`. Hyper-V cmdlets work without elevation on this PC.
- **Network:** Windows has no address on the private `bootc-lab` switch. Everything inside the lab is reached over SSH through the PXE VM.
- **Key material:** from bootc-airgap's `lab/.lab-secrets`: `id_ed25519` and `known_hosts_windows`. The playbook runs through `lab/run-tools.sh`, like every other playbook.
- **Settings already applied (2026-11-22):** `AutomaticStartAction = Nothing`, `AutomaticStopAction = ShutDown` on the five lab VMs. `wd2l-logsrv` and `wd2l-recv` are another project's and are never touched.
- **Updates stay on (Joe, 2026-11-22):** `bootc-fetch-apply-updates.timer` stays enabled. A host can reboot shortly after it starts.

## Approaches considered
1. **PowerShell controls the VMs; Ansible on the PXE VM checks the hosts.** *Chosen.* Each tool does what only it can do. The checks reuse the inventory, the lab CA and the API tokens that the other `*_checks.yml` playbooks already use.
2. **Everything in Ansible.** Rejected: Ansible can't drive Hyper-V from the PXE VM, and the PXE VM is itself one of the VMs being stopped and started.
3. **Everything in PowerShell, with the checks as SSH one-liners.** Rejected: it would copy the inventory, the addresses and the credentials into a second place, and a PowerShell-side TLS and API check would be fragile.

## Design

### Shared pieces (`lab/hyperv/LabCommon.ps1`, dot-sourced)
- **The VM list, in order:** `bootc-lab-pxe` 10.77.0.10; `vet-store01` .131; `vet-git01` .130; `dmz-git01` .121; `acquire01` .120. Stop uses the reverse order.
- **The bootc-airgap checkout:** found next to this repo (`..\architecture-bootc-airgap`), overridable with a parameter.
- **`Set-LabVmPolicy`:** checks each lab VM's `AutomaticStartAction` (`Nothing`) and `AutomaticStopAction` (`ShutDown`), re-applies them if they differ, and prints the result. Both scripts call it first. This is AC4.
- **SSH to the PXE VM:** `ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=<known_hosts_windows> -i <id_ed25519> labadmin@<uplink IP>`. The key is now checked under the name `bootc-lab-pxe`, so a new uplink address no longer breaks the check, and a different key still fails.
- **One-time step, `-RecordPxeHostKey` on Start-Lab:**
  - It looks up the key already trusted for a known address of the PXE VM.
  - It checks that key's SHA256 fingerprint against the expected value written in the script: `SHA256:qaPbO73ZEDvbLsEzhodxD+FaxduPDTsasGdMZkeZVrI`, verified 2026-11-21 and 2026-11-22.
  - Only if they match, it adds a `bootc-lab-pxe` line.
  - It never accepts a key it is shown for the first time.
- **The uplink address:** found with bootc-airgap's `lab/hyperv/Get-BootcLabPxeIp.ps1`, polled until it appears.

### `Stop-Lab.ps1 [-Force] [-WhatIf]`
1. Run `Set-LabVmPolicy`.
2. **Refuse if a CI job is running**, unless `-Force`. This happens before anything is stopped.
   - On acquire01 (over SSH via the PXE VM): no job containers under the runner user's rootless podman (`runner-*` names).
   - On vet-git01 and dmz-git01: the GitLab API reports no running jobs.
   - If the PXE VM is already off, it skips the check and says so.
3. **Stop in order:** acquire01 → dmz-git01 → vet-git01 and vet-store01 → bootc-lab-pxe.
   - For each VM: if it is already off, say so and move on.
   - Otherwise run `Stop-VM` (a clean guest shutdown) as a background job, and wait up to its time limit: 10 minutes for GitLab and Nexus hosts, 5 minutes for the others.
   - **On timeout without `-Force`:** stop the run, leave that VM and every later VM running, report which one hung, and exit non-zero.
   - **On timeout with `-Force`:** `Stop-VM -TurnOff` that VM, say so loudly, and continue.
   - `-Save` is never used.
4. **Print a summary table:** VM, state before, action, state after, seconds taken.
5. `-WhatIf` (`SupportsShouldProcess`) prints what it would do and changes nothing.

### `Start-Lab.ps1 [-SkipHealth] [-RecordPxeHostKey] [-WhatIf]`
1. Run `Set-LabVmPolicy`.
2. **Start `bootc-lab-pxe`** if it is off. Then wait, with a timeout and visible progress, for:
   - its uplink address;
   - SSH answering, with the key checked against the `bootc-lab-pxe` alias;
   - `dnsmasq` active;
   - the lab registry answering on `https://10.77.0.10:5000/v2/`. A 401 counts as up.
3. **Start vet-store01, vet-git01, dmz-git01 and acquire01**, in that order, each only if it is off. For each, wait (from the PXE VM) until it answers on its lab address, then start the next.
   - If one doesn't answer within 5 minutes, report it and point to the fix in the vault note ("started before DHCP": `Restart-VM`). Don't guess.
4. **Unless `-SkipHealth`:**
   - check that `~/supply-chain/lab` on the PXE VM has `lab_health.yml`; if not, say "copy the lab first" (README step 2);
   - run `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml` over SSH, streaming its output, and use its exit code.
5. **Print** the PXE VM's uplink address, plus the ready-to-paste SSH command and the browser tunnel command.

### `lab/playbooks/lab_health.yml` (read-only)
- **Never changes anything:** every task is read-only (`changed_when: false`, no `become` writes, GET requests only).
- **Waits before judging:** each host gets `wait_for_connection` for up to 10 minutes. HTTPS checks retry for up to about 15 minutes, because GitLab takes 3 to 5 minutes after boot.
- **Per-host checks:**
  - reachable on its lab address;
  - the isolated hosts (`isolated` group) have no default route;
  - the clock is within **30 s** of the PXE VM's;
  - the services are active: `gitlab` and `gitlab-runner` on both GitLabs; `nexus`, `caddy-nexus` and `caddy-intake` on vet-store01; the rootless acquire runner on acquire01, as the runner user.
- **Service checks:**
  - GitLab (both) and Nexus answer over HTTPS, validated against the lab CA;
  - the three runners (`vet-git01-podman`, `dmz-git01-podman`, `acquire01-acquire`) are `online` in the GitLab API;
  - Nexus `/service/rest/v1/status/writable` returns 200, and `/status/check` is all healthy.
- **"Updating", not failed:**
  - A host with a staged bootc deployment (`bootc status --json`, `status.staged` not null), or one rebooted in the last 10 minutes by the update timer, is reported as **updating**.
  - Its failed checks are listed but don't fail the run.
  - The summary tells you to re-run in a few minutes.
- **The verdict:** one summary at the end, a table of host, state (ok / updating / FAILED) and problems. It fails if any host is FAILED.

### Proof (AC5) and docs (AC6, AC7)
- **The live run:**
  1. `Stop-Lab.ps1`, then Joe restarts Windows.
  2. `Start-Lab.ps1`, ending with `lab_health.yml` green.
  3. Then `gitlab_checks.yml`, `nexus_checks.yml`, `acquire_runner_checks.yml` and `intake_reach_checks.yml`.
- **Data survives:** counts of GitLab projects, MRs and pipelines, and of Nexus repositories, roles and users, are taken before the stop and compared after. A read-only scratch script does this; it isn't committed.
- **Before the restart:** a `-WhatIf` run and a stop/start cycle without a Windows restart.
- **Docs:**
  - `lab/README.md` gets "Power down and bring up".
  - The vault note "Lab shutdown and startup" becomes the scripted how-to, with the manual steps kept as the fallback.
  - The implementation notes, `cross-enclave-architecture.md` (only if it describes lab operations), the feature note and the handoff are updated.
- **Screenshots (AC7):** the terminal output of the three commands.

## Left to the builder
- Exact polling intervals, and the progress output format.
- How to detect "rebooted by the update timer". The journal of `bootc-fetch-apply-updates.service` against the boot time is one option.
- How the PowerShell scripts are tested. Pester 3.4 ships with Windows PowerShell 5.1; at minimum, a `-WhatIf` run and the live cycle.
