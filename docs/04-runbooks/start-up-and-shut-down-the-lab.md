# Start up and shut down the lab

This runbook is for the lab admin. It shows how to power the lab's [Hyper-V](../06-reference/glossary.md#hyper-v) VMs off and back on, in the right order, with two scripts. It also gives the by-hand fallback.

**Scope:** Lab only.

The job exists because the lab is eight VMs on one Windows PC. A production site has its own power plan. See [lab versus production](../03-as-built/11-lab-vs-production.md).

## When to use it

Use it when you shut the PC down, reboot it, or need the lab off for a while. The VMs do not start on their own. After Windows starts they stay off until you run `Start-Lab.ps1`.

Their automatic stop action is `ShutDown`. So shutting Windows down without the script still gives each VM a clean shutdown. Both scripts check these two settings on every run, and put them back if they changed.

## The one rule

The [PXE](../06-reference/glossary.md#pxe) VM, `bootc-lab-pxe`, is the last to go off and the first to come on. Every lab host gets its 10.77.0.x address by DHCP from it. It also holds the lab registry and runs [Ansible](../06-reference/glossary.md#ansible).

Target A starts last and stops first, because nothing else depends on it.

```mermaid
flowchart LR
  subgraph ON["Start-Lab.ps1: order on"]
    direction LR
    A1["1 bootc-lab-pxe<br/>10.77.0.10"] --> A2["2 vet-store01<br/>.131"] --> A3["3 vet-git01<br/>.130"] --> A4["4 dmz-git01<br/>.121"] --> A5["5 acquire01<br/>.120"] --> A6["6 tgta-import01<br/>.140"] --> A7["7 tgta-pilot01<br/>.141"] --> A8["8 tgta-pilot02<br/>.142"] --> H["lab_health.yml<br/>on the PXE VM"]
  end
```

Stop-Lab runs the same list in reverse, from `tgta-pilot02` to `bootc-lab-pxe`.

| Order on | VM | Address | Stop wait limit |
|---|---|---|---|
| 1 | `bootc-lab-pxe` | 10.77.0.10 | 5 minutes |
| 2 | `vet-store01` | 10.77.0.131 | 10 minutes |
| 3 | `vet-git01` | 10.77.0.130 | 10 minutes |
| 4 | `dmz-git01` | 10.77.0.121 | 10 minutes |
| 5 | `acquire01` | 10.77.0.120 | 5 minutes |
| 6 | `tgta-import01` | 10.77.0.140 | 10 minutes |
| 7 | `tgta-pilot01` | 10.77.0.141 | 5 minutes |
| 8 | `tgta-pilot02` | 10.77.0.142 | 5 minutes |

`wd2l-logsrv` and `wd2l-recv` belong to another project. The scripts never touch them.

## Before you start

- Work on the Windows PC, in Windows PowerShell, from the repo root. The Hyper-V commands work without "Run as administrator" on this PC.
- Keep [the `architecture-bootc-airgap` checkout](find-the-provisioning-vm-and-run-ansible.md#the-architecture-bootc-airgap-checkout) beside this repo. The scripts read the lab's SSH key from it.
- Before a shutdown, check that no CI job is running on either GitLab. Stop-Lab checks too, and refuses if one runs.
- The lab has quiet windows each day, when no changes or check runs should happen. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).

## Shut down

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Stop-Lab.ps1
```

Windows PowerShell scripts need `-ExecutionPolicy Bypass` on this PC.

**What you see.** One line per VM, such as "stopping acquire01 (up to 300 s)...". Then a table. Each VM should show `shut down`, then `Off`. On 2026-11-23 it took 5 to 15 seconds per VM, measured on five VMs. Then shut Windows down as usual.

- **It refuses** if a CI job is running on either GitLab, and it names the job. Wait for the job, or add `-Force`.
- **If a VM does not stop in time,** the script stops there. It leaves that VM and the rest running, and says which one hung. Find out why before you add `-Force`, because `-Force` turns that VM off.
- **`-WhatIf`** shows the plan and changes nothing.

## Power on

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Start-Lab.ps1
```

**What you see, in order:**
1. `starting bootc-lab-pxe...`, then a wait for SSH, `dnsmasq` and the registry. This takes about a minute.
2. Each other VM starts, and the script prints `answers on 10.77.0.x`.
3. The health check, `lab_health.yml`. It prints `FAILED - RETRYING ... Sign-in page answers` for about 3 minutes while GitLab starts. That is normal. It ends with a table. Every host should be `ok`, with `No host FAILED`.
4. The PXE VM's current address, with the SSH and browser-tunnel commands ready to paste.

**The first time only,** record the PXE VM's SSH key under its name. Then a changed address no longer matters.

```powershell
powershell -ExecutionPolicy Bypass -File lab\hyperv\Start-Lab.ps1 -RecordPxeHostKey
```

The script adds the key only if it matches the fingerprint written in the script (`SHA256:qaPbO73Z...`). The lab did this on 2026-11-22, so the script now says `present`.

**"updating" in the health table** means that host is applying a bootc update. It will reboot by itself. It is not a failure. Run the health check again a few minutes later.

**The health check on its own,** on the PXE VM:

```bash
cd ~/supply-chain && lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml
```

To reach the PXE VM, see [find the provisioning VM and run Ansible on it](find-the-provisioning-vm-and-run-ansible.md).

## By hand (the fallback)

Use this only if the scripts cannot run.

**Shut down,** in this order:

```powershell
Stop-VM -Name tgta-pilot02
Stop-VM -Name tgta-pilot01
Stop-VM -Name tgta-import01
Stop-VM -Name acquire01
Stop-VM -Name dmz-git01
Stop-VM -Name vet-git01
Stop-VM -Name vet-store01
Stop-VM -Name bootc-lab-pxe
```

Never use `-TurnOff` or `-Save`. `-TurnOff` pulls the plug, which can damage the GitLab and Nexus databases. `-Save` resumes later with a stale clock.

**Power on.** Start `bootc-lab-pxe` first. Wait about a minute, until `Get-BootcLabPxeIp.ps1` prints an address. Then start the other VMs in the order of the table. Then run the health check.

> **Not yet proven.** The lab's own notes gave the by-hand list for five VMs, before target A existed. The eight-VM order above comes from the scripts' own order. Nobody has run the by-hand list as written here.

## Check it worked

After a start-up, the health table shows every host as `ok` and says `No host FAILED`. After a shutdown, every VM shows `Off`.

Both scripts also check each VM's two power settings. They put the start action back to `Nothing` and the stop action back to `ShutDown` if either changed.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| Start-Lab: `bootc-lab-pxe is not ready: dnsmasq active did not succeed` | The PXE VM's DHCP started before its lab network card on a cold boot. A fix in the bootc-airgap project covers it once applied. | On the PXE VM, run `sudo systemctl restart dnsmasq`. Then run Start-Lab again. |
| Start-Lab: `<vm> does not exist`, then "Create each missing VM first" | A lab VM has not been built yet. The script starts nothing, so a half-built lab never starts. | Create each missing VM first. Step 16 of `lab/README.md` shows how. Then run Start-Lab again. |
| Start-Lab: a VM is `Saved` or `Paused` | Someone saved it. A saved VM resumes with a stale clock, which breaks TLS. | The script stops and explains. The usual fix is `Remove-VMSavedState -VMName <vm>`. Then run Start-Lab again. |
| Start-Lab: `<vm> did not answer on 10.77.0.x` | It started before DHCP was ready, or it is still booting. | `Restart-VM -Name <vm>`, then run Start-Lab again. |
| Start-Lab: host key mismatch | The PXE VM shows a different SSH key. | Stop. Do not delete or replace the key. Find out why the key changed first. |
| Health: a host `FAILED` with a service named | That service did not come back. | Wait 5 minutes and run the health check again. If it persists, look at that service. |
| Health: a host `updating` | A bootc update is being applied. | Normal. Run the health check again in a few minutes. |
| Stop-Lab refuses: `job running` | A pipeline is running. | Wait for it, or check the GitLab Pipelines page. |
| GitLab shows a 502 page in the browser | GitLab is still starting. | Wait 3 to 5 minutes. |
| Certificate errors such as "not yet valid" or "expired" | A VM's clock is off. | The health check flags clocks more than 30 seconds off. Restart that VM cleanly. |

> **Not yet proven.** The fixes `sudo systemctl restart dnsmasq` and `Restart-VM` come from the lab's own notes as the usual fixes. The notes do not record a run of each one. `Start-Lab.ps1` itself prints the `Remove-VMSavedState` advice.

If a script refuses and you do not know why, do not add `-Force` to get past it. Read the message, and fix the cause first.
