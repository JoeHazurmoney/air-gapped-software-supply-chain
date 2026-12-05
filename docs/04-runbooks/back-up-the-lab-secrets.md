# Back up the lab secrets

This runbook is for the lab admin. It copies the lab's secrets folder from the PXE VM to a dated folder on the PC's D drive. It also says when to do it. The owner runs this backup by hand.

**Scope:** Lab only.

The job exists because the lab keeps every secret in one folder on one VM, on one PC. A production site would use a secrets service with its own backup.

## When to use it

Run it after any new secret is made, for example a new bot token. Run it before any work that could lose the PXE VM's disk. The history at the end of this page lists the backups so far.

## What must be backed up

All the lab's secrets live in one folder on the [PXE](../06-reference/glossary.md#pxe) VM: `~/bootc/lab/.lab-secrets/`. Inside the tools container the same folder is `/bootc/lab/.lab-secrets`. No secret is in the repo.

The folder holds:
- The passwords for both [GitLab](../06-reference/glossary.md#gitlab) servers and for [Nexus](../06-reference/glossary.md#nexus-repository).
- The GitLab tokens, in files that end in `-token`.
- The Nexus secrets key, `nexus-secrets-key`. Nexus encrypts the secrets it stores with this key. Without it, Nexus cannot read anything it stored, and a copy of its data directory is no use alone.
- The Red Hat pull secret.
- The lab CA certificate, `lab-ca.crt`.

The folder belongs to [the `architecture-bootc-airgap` checkout](find-the-provisioning-vm-and-run-ansible.md#the-architecture-bootc-airgap-checkout) on the PXE VM, not to this repo. The repo records no owner or mode for it.

The second copy of the secrets is on the Windows PC. It has the lab's SSH key and `known_hosts_windows`. That copy is what lets Windows sign in to the PXE VM. This backup does not cover it. The copy command reads only the PXE VM's folder.

Two related backups are separate. The GitLab backup, `gitlab_backup.yml`, copies `gitlab-secrets.json` beside GitLab's own tar, on the GitLab host. Without that file, CI variables and runner tokens cannot be read after a restore. That backup stays on the GitLab host.

```mermaid
flowchart LR
  subgraph PXE["bootc-lab-pxe"]
    S["~/bootc/lab/.lab-secrets/<br/>passwords, tokens, Nexus key,<br/>pull secret"]
  end
  subgraph WIN["Windows PC"]
    K["lab key and<br/>known_hosts_windows"]
    D["backup folder on D,<br/>lab-secrets-date"]
  end
  K -. "signs in" .-> PXE
  S -->|"scp -r over SSH"| D
```

## Before you start

- Keep [the `architecture-bootc-airgap` checkout](find-the-provisioning-vm-and-run-ansible.md#the-architecture-bootc-airgap-checkout) beside this repo. Its `lab\.lab-secrets` folder on Windows holds the SSH key.
- The PXE VM must be running. See [start up and shut down the lab](start-up-and-shut-down-the-lab.md).
- The parent backup folder, `backup` on the D drive, must already exist. Pick a dated destination folder inside it that does not exist yet.
- SSH to the PXE VM needs the host key alias, the lab known-hosts file, the lab key and batch mode. A try without the key hangs, and sshd then blocks Windows for about ten minutes.

## Step 1: copy the folder

Run this in Windows PowerShell.

```powershell
$s = "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\.lab-secrets"
$d = Join-Path "D:" "backup\lab-secrets-$(Get-Date -Format yyyy-MM-dd)"
$pxe = powershell -ExecutionPolicy Bypass -File "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\hyperv\Get-BootcLabPxeIp.ps1"
& "$env:SystemRoot\System32\OpenSSH\scp.exe" -r -o HostKeyAlias=bootc-lab-pxe -o BatchMode=yes -o "UserKnownHostsFile=$s\known_hosts_windows" -i "$s\id_ed25519" "labadmin@${pxe}:bootc/lab/.lab-secrets" $d
```

- **Get the address from the script.** The PXE VM's uplink address is assigned by DHCP, and it can change after a restart. The line above looks it up. Never copy an address from an old note.
- **Use a new folder each time.** If the folder already exists, `scp` puts the copy in a folder inside it. It does not update the old copy.
- **`$s` is not the folder you back up.** It is the Windows copy that holds the SSH key.

> **Not yet proven.** The `scp` copy itself was run, on 2026-11-24 and 2026-11-26, as the lab's own notes record. Only two edits are new. The line adds `BatchMode=yes`, and it looks the address up with the lookup script instead of using a literal one. No run of the edited line is recorded.

## Check it worked

List the new folder.

```powershell
Get-ChildItem $d
```

It should list about 30 files. That was the count on 2026-11-26. The count grows when a new secret is added. The list should include `nexus-secrets-key` and the `*-token` files.

Do not open the files to check them. Reading a secret into a terminal or a note puts it somewhere new.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| `Connection timed out` or `No route to host` | The PXE VM is off, or its address changed. | Start the PXE VM. The lookup script finds the current address. Run the step again. |
| `Host key verification failed` | The saved host key does not match. | Do not delete the line. Record the key with `Start-Lab.ps1 -RecordPxeHostKey`, which checks it against a fingerprint first. |
| The copy lands in a folder inside `$d` | The folder already existed. | Use a new dated folder name and run it again. |
| The SSH call hangs | It ran without the key, or without batch mode. | Wait about ten minutes for the lock to clear. Then run the line above as written. |

## What is not covered

> **Not yet proven.** The sources show only the copy to the D drive. They show no restore, and no check that a restored folder works. They do not say how long to keep each dated copy. They do not say whether any copy leaves the PC. The Nexus secrets key's permanent home outside the host is "not yet designed" in the as-built page for the intake. Until someone runs a restore, treat the backup as unproven.

## History

- 2026-11-24: first backup, to the folder `backup\lab-secrets` on the D drive.
- 2026-11-26: backed up after `vet-git01-catalog-bot-token` was added.
