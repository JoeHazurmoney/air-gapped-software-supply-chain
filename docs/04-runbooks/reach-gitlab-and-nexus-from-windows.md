# Reach the GitLabs and Nexus from Windows

This runbook is for anyone who works in the lab from a Windows PC. It shows how to open the vetting [GitLab](../06-reference/glossary.md#gitlab), the DMZ GitLab and [Nexus](../06-reference/glossary.md#nexus-repository) in a browser. You go through an SSH tunnel by way of the PXE VM.

**Scope:** Lab only.

The job exists because the lab's private Hyper-V switch has no address for Windows. A production site would reach these services over its own network.

## When to use it

Use it when you need to look at a merge request, a pipeline, or a Nexus repository in a browser. The same tunnel also carries `git` from Git Bash.

## Why you cannot just open the address

The three services sit on the private switch `bootc-lab`. Only VMs can use that switch. Typing `https://10.77.0.130` into your normal browser times out.

One VM is on both networks: the [PXE](../06-reference/glossary.md#pxe) VM, `bootc-lab-pxe`. It has an uplink address that Windows can reach, and the lab address 10.77.0.10. Its uplink address can change when the PC restarts. So step 1 looks it up with a script.

```mermaid
flowchart LR
  B["Browser<br/>own Chrome profile"] -->|"proxy 127.0.0.1:1080"| T["SSH tunnel<br/>on Windows"]
  T -->|"uplink address"| P["bootc-lab-pxe<br/>10.77.0.10"]
  P --> VG["vet-git01<br/>https://10.77.0.130"]
  P --> DG["dmz-git01<br/>https://10.77.0.121"]
  P --> VS["vet-store01 Nexus<br/>https://10.77.0.131"]
```

The tunnel is a proxy on your PC at `127.0.0.1` port `1080`. The `-D` flag makes it. The PXE VM then makes each connection for the browser.

You need two PowerShell windows. Window 1 holds the tunnel open. Window 2 runs everything else.

| Service | Address | Sign in as | Password file on the PXE VM |
|---|---|---|---|
| Vetting GitLab, `vet-git01` | `https://10.77.0.130` | `root` | `gitlab-root-password` |
| DMZ GitLab, `dmz-git01` | `https://10.77.0.121` | `root` | `dmz-git01-gitlab-root-password` |
| Nexus, `vet-store01` | `https://10.77.0.131` | `admin` | `nexus-admin-password` |

The password files are in `~/bootc/lab/.lab-secrets/` on the PXE VM. This page never shows a password. The vetting GitLab's files have no prefix, because it predates the prefix. The DMZ GitLab's start with `dmz-git01-`.

## Before you start

- In Hyper-V Manager, `bootc-lab-pxe` and the VM you want must be `Running`. Start them with [the start-up runbook](start-up-and-shut-down-the-lab.md) if not.
- GitLab takes about 3 to 5 minutes to come up after its VM boots. Nexus takes a few minutes too.
- For the DMZ GitLab, `acquire01` must also run if you want pipelines to run. Without its runner, acquire jobs sit at `pending`.
- Keep [the `architecture-bootc-airgap` checkout](find-the-provisioning-vm-and-run-ansible.md#the-architecture-bootc-airgap-checkout) beside this repo. The SSH key and the lookup script live in it.
- SSH to the PXE VM needs four things: the host key alias, the lab known-hosts file, the lab key and batch mode. The commands below have all four. Never try without the key. The attempt hangs, and sshd then blocks Windows for about ten minutes.

## Step 1: open the tunnel (window 1)

```powershell
$k = "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\.lab-secrets"
$pxe = powershell -ExecutionPolicy Bypass -File "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\hyperv\Get-BootcLabPxeIp.ps1"
ssh.exe -N -D 127.0.0.1:1080 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o StrictHostKeyChecking=yes -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile="$k\known_hosts_windows" -i "$k\id_ed25519" labadmin@$pxe
```

This is the tunnel line that `Start-Lab.ps1` prints when it finishes. [The catalog adding guide](../../catalog/ADDING.md) shows the same tunnel. So does [the catalog changing guide](../../catalog/CHANGING.md).

**What you should see:** nothing. The cursor sits there with no prompt and no output. That means the tunnel is up. The `-N` flag means "hold the tunnel and open no shell".

**Do not close this window.** A silent terminal is not a hang. Closing it, or pressing Ctrl+C in it, ends the tunnel. If a tunnel from an earlier session is still open, reuse it. The same tunnel reaches all three services.

What each piece does:
- `$k` is the folder with the lab's SSH key and its list of known hosts.
- `$pxe` is the PXE VM's current uplink address, from the lookup script.
- `HostKeyAlias=bootc-lab-pxe` lets SSH recognise the PXE VM even when its address changes.
- `BatchMode=yes` makes SSH fail at once instead of asking a question. The other `-o` options set a connect timeout, keep-alive pings and strict host-key checking.

## Step 2: copy the password (window 2)

Open a second PowerShell window. This example is for the vetting GitLab.

```powershell
$k = "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\.lab-secrets"
$pxe = powershell -ExecutionPolicy Bypass -File "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\hyperv\Get-BootcLabPxeIp.ps1"
ssh.exe -o HostKeyAlias=bootc-lab-pxe -o BatchMode=yes -o UserKnownHostsFile="$k\known_hosts_windows" -i "$k\id_ed25519" labadmin@$pxe 'cat ~/bootc/lab/.lab-secrets/gitlab-root-password' | Set-Clipboard
```

The command prints nothing and leaves the password on your clipboard. The lab's own notes show this copy without the `HostKeyAlias` and `BatchMode` options. They are added here to match step 1, and that exact line is not recorded as run. For the other two services, change the file name in the quotes to the one in the table.

## Step 3: open the browser through the tunnel (window 2)

```powershell
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --user-data-dir="$env:TEMP\gitlab-lab" --proxy-server="socks5://127.0.0.1:1080" https://10.77.0.130
```

This opens a separate Chrome window with its own profile. Only that window uses the tunnel. Your normal Chrome is untouched. Use the new window for all three services, in new tabs. Typing a lab address into your normal Chrome will not work.

For the DMZ GitLab or Nexus, change the address at the end to the one in the table.

**Firefox instead.** Open Settings, then Network Settings, then Manual proxy configuration. Set SOCKS Host `127.0.0.1`, Port `1080`, and SOCKS v5. Tick Proxy DNS when using SOCKS v5. This changes all of Firefox, so switch it back to No proxy afterwards.

## Step 4: get past the certificate warning

Chrome shows "Your connection is not private". That is expected. The certificate is signed by the lab's own CA, which Windows does not know. All three services use the same CA.

Click Advanced, then Proceed to the address (unsafe).

**Optional check first.** Click Not secure in the address bar, then Certificate details. The issuer should be `bootc lab CA`. Its SHA-256 fingerprint should be:

`0D:F7:DA:4F:8E:02:A4:04:AA:B3:A0:47:44:83:6B:3A:CE:7C:97:C0:F2:DB:BF:E5:92:82:3E:AE:17:65:6E:5E`

## Step 5: sign in

Use the user name from the table. Paste the password with Ctrl+V.

- **Do not change the root password in GitLab.** The Ansible playbooks read it from the file on the PXE VM. If the two differ, the playbooks break.
- **Do not change the Nexus `admin` password, or a service account's password, in the Nexus UI.** The playbooks read them from files on the PXE VM, and they break if the two differ. Rotate the intake password with `intake_credential.yml -e intake_rotate=true`, never by hand. That also updates Caddy and the DMZ's `INTAKE_TOKEN`.
- The vetting GitLab also has a Developer account, `vet-dev`. The DMZ GitLab has `dmz-dev`. The checks use them to prove that Developers cannot merge to `main`.

## What to look at

**Vetting GitLab.** Open the group `supply-chain` at `https://10.77.0.130/supply-chain`. It holds the projects `catalog`, `manifests`, `bundles`, `release`, `intake` and `vetting`.

**DMZ GitLab.** The group `supply-chain` holds `catalog`, `acquire` and `renovate`. In `acquire`, Build then Pipelines shows each run. The schedule `acquire (nightly)` runs at 02:00 UTC. The runner `acquire01-acquire` is the only one allowed for acquire jobs. In the Admin area, Runners, both it and `dmz-git01-podman` should be online.

**Nexus.** Browse lists the repositories on `vet-store01`. Settings, the gear icon, shows each repository's settings, the `sc-*` roles and the users. Anonymous Access is off. A "Baseline Telemetry: not acknowledged" warning may show. It blocks nothing.

Use `https://10.77.0.131` on port 443 for Nexus. Do not use port 8443. That is `caddy-intake`, the DMZ's upload-only gateway, and it answers 403 to anything but an upload. The Nexus container publishes no port. [Caddy](../06-reference/glossary.md#caddy) in front of it forwards the web UI. It refuses only DMZ addresses, and your traffic arrives from the PXE VM, so it is allowed.

For `git` from Git Bash, see "Before you start" in [the catalog changing guide](../../catalog/CHANGING.md). The same tunnel serves it.

## Check it worked

The sign-in page loads in the tunnel's Chrome window, after you accept the certificate warning. You can sign in with the file's password. On 2026-11-21 the vetting GitLab's sign-in page loaded through the tunnel this way. On 2026-11-22 the Nexus UI answered.

## When you are done

Close the Chrome window. Then press Ctrl+C in window 1, or just close it.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| Step 1 says `Connection timed out` or `No route to host` | The PXE VM is off, or its uplink address changed after a PC restart. | Start `bootc-lab-pxe`. The lookup script finds the new address, so run step 1 again. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` or `Host key verification failed` | The saved host key does not match. | Do not just delete the line. Record it with `Start-Lab.ps1 -RecordPxeHostKey`. |
| Step 1 says `bind ... Address already in use` | A tunnel from earlier is still open. | Use that one, or close the old window. |
| The browser says `ERR_PROXY_CONNECTION_FAILED` | The tunnel in window 1 is not running. | Redo step 1 and leave the window open. |
| The browser spins, then `ERR_TIMED_OUT` or `ERR_CONNECTION_REFUSED` | The VM is off or rebooting, or the service is still starting. Its bootc auto-update can reboot it. | Wait about 5 minutes and reload. Check that the VM is `Running` in Hyper-V Manager. |
| A 502 page from GitLab or from Caddy | The service is still starting, or a Nexus container stopped. | Wait a few minutes. If it persists, check `systemctl status nexus` on `vet-store01`. |
| 403 Forbidden on every Nexus page | You are on port 8443, or the request came from a DMZ address. | Use `https://10.77.0.131` through the tunnel. |
| Sign-in fails | The clipboard held the wrong password, or the file is for the other GitLab. | Redo step 2. The DMZ file has the `dmz-git01-` prefix. |
| An acquire job stays `pending` | `acquire01` is off or its runner is offline. Or the run was on a branch that is not protected. | Start `acquire01` and check Admin, Runners. Run only from `main`. |

> **Not yet proven.** The check `systemctl status nexus` comes from the lab's own notes as the next step for a 502. No source records a run. The notes also floated a one-command script, `Open-LabGitLab.ps1`. It was not built, so no step uses it.
