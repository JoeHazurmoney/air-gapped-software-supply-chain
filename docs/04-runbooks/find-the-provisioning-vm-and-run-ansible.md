# Find the provisioning VM and run Ansible on it

This runbook is for the lab admin. It shows how to find the provisioning VM and sign in to it. It then copies this repo's lab files onto it and runs [Ansible](../06-reference/glossary.md#ansible) there. Nearly every lab change starts this way.

**Scope:** Lab only.

The job exists because the lab's hosts sit on a private Hyper-V switch. Ansible cannot drive Hyper-V, and Windows has no address on that switch. One VM bridges both, so you run Ansible there. A production site would have its own control host.

## When to use it

Use it before any playbook run: a health check, a host registration, a seed, or a story's checks. The provisioning VM is the [PXE](../06-reference/glossary.md#pxe) VM, `bootc-lab-pxe`. It serves DHCP, the lab registry and Kickstart files. It also holds the lab secrets and runs Ansible.

```mermaid
flowchart LR
  W["Windows PC<br/>Git Bash, PowerShell"] -->|"1 look up uplink address"| G["Get-BootcLabPxeIp.ps1"]
  W -->|"2 SSH: alias, known hosts,<br/>lab key, batch mode"| P["bootc-lab-pxe<br/>~/supply-chain, ~/bootc"]
  W -->|"3 tar over SSH<br/>replaces lab/ and catalog/"| P
  P -->|"4 lab/run-tools.sh"| C["tools container<br/>(podman)"]
  C -->|"Ansible over SSH<br/>10.77.0.x"| H["lab hosts"]
```

## The architecture-bootc-airgap checkout

`architecture-bootc-airgap` is a sibling repository. This lab reuses its provisioning: the PXE VM, the lab registry, the lab CA and the pinned roles. Its `lab/README.md` steps 1 to 3 build the PXE VM. See the as-built page [lab and operations](../03-as-built/05-lab-and-operations.md).

Clone it into the same parent folder as this repo, so both sit side by side. The runbooks reach it by the relative path `../architecture-bootc-airgap`. It is called `architecture-bootc-airgap`. It holds the lab's SSH key and the `Get-BootcLabPxeIp.ps1` lookup script. On the PXE VM, its copy sits in `~/bootc`.

## Before you start

- The PXE VM must be running. See [start up and shut down the lab](start-up-and-shut-down-the-lab.md).
- [The `architecture-bootc-airgap` checkout](#the-architecture-bootc-airgap-checkout) must sit beside this repo. The key and the lookup script live in it.
- On the PXE VM, `~/bootc` holds the bootc-airgap checkout and the lab secrets. The tools image, `localhost/bootc-tools:latest`, must exist. The bootc-airgap playbook `lab_site.yml` builds it. This is first-time setup, and the first lab README step covers it.
- Keep out of the quiet windows for anything that changes the lab or runs checks. They are `:47` to `:58` and `:17` to `:30` each hour, and 01:40 to 02:35 UTC. Reads are fine. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- Windows PowerShell scripts need `-ExecutionPolicy Bypass` on this PC.
- Do not run the GitLab playbooks with `-vvv`. At that level Ansible prints the API token in each request's headers.

## Step 1: find the PXE VM's address

The VM's lab address is always `10.77.0.10`. Windows cannot reach that one. You need its uplink address, which DHCP assigns and which can change after a restart. Never copy an address from a note. Get it with the lookup script, in Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File ..\architecture-bootc-airgap\lab\hyperv\Get-BootcLabPxeIp.ps1
```

It prints the current address. `Start-Lab.ps1` prints it too, when it finishes.

## Step 2: sign in

SSH to the PXE VM needs four things. They are the host key alias `bootc-lab-pxe`, the lab known-hosts file `known_hosts_windows`, the lab key `id_ed25519` and batch mode.

A try without the key hangs. Then sshd blocks Windows for about ten minutes. So do not type a plain `ssh labadmin@<address>`.

In Windows PowerShell:

```powershell
$s = "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\.lab-secrets"
$pxe = powershell -ExecutionPolicy Bypass -File "$HOME\Documents\claude-code\architecture-bootc-airgap\lab\hyperv\Get-BootcLabPxeIp.ps1"
& "$env:SystemRoot\System32\OpenSSH\ssh.exe" -o HostKeyAlias=bootc-lab-pxe -o BatchMode=yes -o UserKnownHostsFile="$s\known_hosts_windows" -i "$s\id_ed25519" labadmin@$pxe
```

Use that `ssh.exe` from PowerShell. Git Bash's own `ssh` cannot use the Windows ssh-agent. Git Bash's `ssh` can still sign in with `-i`, as step 3 does.

The `Start-Lab.ps1` health step signs in with the same options, plus a connect timeout. See `Get-PxeSshArgs` in `lab/hyperv/LabCommon.ps1`. All four options also appear in [the catalog adding guide](../../catalog/ADDING.md), [record and compare](../05-rebuild/12-record-and-compare.md) and `lab/README.md`.

## Step 3: copy this repo's lab files to the VM

Do this whenever `lab/` or `catalog/` changed on Windows. The copy replaces both folders on the VM. Extracting over an old copy would leave files from another branch behind. On 2026-11-22 that made `gitlab_seed.yml` open two wrong DMZ merge requests.

Each worktree has its own copy on the VM, such as `~/57-drop-evidence-lab`. The main one is `~/supply-chain`.

This block runs in Git Bash, from the repo root. The paths are Git Bash paths. The `powershell` call inside it runs the lookup script.

```bash
bash lab/fetch-roles.sh          # pinned bootc-airgap roles -> lab/vendor/
KEY=../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519
IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1)
tar czf - --exclude=__pycache__ lab catalog | ssh -i $KEY labadmin@$IP 'mkdir -p ~/supply-chain && rm -rf ~/supply-chain/lab ~/supply-chain/catalog && tar xzf - -C ~/supply-chain && chmod +x ~/supply-chain/lab/*.sh'
```

The first line fetches the roles at the commit pinned in `lab/fetch-roles.sh`. `lab/run-tools.sh` refuses to run without them.

This command is step 2 of `lab/README.md`, as written. It uses only `-i` with the lab key.

> **Not yet proven.** Adding the alias, the known-hosts file and batch mode to this call, as in step 2, is advice only. `lab/README.md` does not show it for this copy. Its transfer step does use them.

Lab copies made from a Windows checkout can carry CRLF line endings into the seeds. This is tracked in issue 72.

## Step 4: run Ansible through `run-tools.sh`

On the PXE VM:

```bash
cd ~/supply-chain
lab/run-tools.sh ansible-playbook lab/playbooks/pxe_hosts.yml
```

This block runs on the PXE VM, in its shell. That is step 3 of the lab README. It registers the lab's hosts on the PXE server. `lab/run-tools.sh` runs any command you give it inside the tools container, with `--network host`. The health check works the same way:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml
```

**How the script works.** It runs `podman run` with the repo mounted at `/work` and the bootc-airgap lab at `/bootc`. [Ansible](../06-reference/glossary.md#ansible) reads two inventories. The bootc-airgap one comes first, from `/bootc/lab/inventory`. This repo's comes second, from `/work/lab/inventory`, and the later one wins. So this repo owns the PXE host list.

**After bootc-airgap's `lab_site.yml`, run `pxe_hosts.yml` again.** The PXE role removes entries for hosts that are not in this repo's list. So the later run puts them back.

## Check it worked

- Step 1 prints an address.
- Step 2 gives a shell prompt on the PXE VM, with no password question.
- After step 3, `ls ~/supply-chain/lab` on the VM lists the playbooks. It also lists `vendor`.
- After step 4, Ansible ends with a recap, and no host shows `failed`.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| `Pinned roles missing: run lab/fetch-roles.sh on Windows, then copy the repo again.` | The copy has no `lab/vendor/`. | Run step 3 from the start. It runs `fetch-roles.sh` first. |
| `bootc-airgap lab not found at <dir> (set BOOTC_LAB_DIR).` | `~/bootc` is missing, or the script looks in the wrong place. | Check that `~/bootc` exists. The script reads `BOOTC_LAB_DIR`, and its default is `~/bootc`. |
| `Tools image <image> missing: run <dir>/lab/run-tools.sh once (lab_site.yml builds it).` | The tools image is not on the VM. | Run the bootc-airgap `lab_site.yml` step first, as the lab README's first step says. |
| The SSH call hangs | It went out without the key, or without batch mode. | Wait about ten minutes for the lock to clear. Then use step 2 as written. |
| `Connection timed out` or `No route to host` | The PXE VM is off, or its uplink address changed. | Start the VM. Run step 1 again. |
| `Host key verification failed` | The saved key does not match. | Do not delete the line. Record the key with `Start-Lab.ps1 -RecordPxeHostKey`, which checks a fingerprint first. |
| Old files from another branch show up in a seed | The copy extracted over an old one. | Use step 3 as written. It removes `lab/` and `catalog/` first. |
