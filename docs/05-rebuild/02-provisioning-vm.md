# Stage 2: The provisioning VM and the lab copy

## What this stage builds

One VM, `bootc-lab-pxe`, at 10.77.0.10. It is the provisioning server. It serves PXE and DHCP, holds the lab registry, builds images, and is the machine you run Ansible from.

It also puts a copy of this repo's `lab/` and `catalog/` on that VM. It registers the seven supply-chain hosts for PXE installs.

It serves no win by itself. Every later host installs from it, so all eight wins in [starting from zero](../01-overview/03-small-wins.md#the-eight-wins) depend on it.

Time: not measured.

## Before you start

- Stage 1 is done. Hyper-V, the tools and both repos are in place, and bootc-airgap is at or after the pin.
- **Windows PowerShell** for the VM scripts, and **Git Bash** for the copy.
- **The PXE VM** for the Ansible runs. You reach it with `ssh` and the lab key.
- No account is needed. The lab SSH key is made in bootc-airgap's first step, and it lives in that repo's git-ignored secrets folder.

## Steps

1. [Step 1](../../lab/README.md#1-provisioning-vm-windows-then-the-vm) runs on Windows, then on the PXE VM. It runs bootc-airgap's own steps 1-3, from architecture-bootc-airgap. It makes two changes: build only the `server` image, and size the PXE VM at 4 GB.
   - Why: every supply-chain host installs the `bootc/server` image from the lab registry. The other bootc-airgap images are not needed.
   - Run every command in this item from the root of the architecture-bootc-airgap checkout. Its README writes its paths from there. The other items in this stage run from this repo's root.
   - Run bootc-airgap's three steps in its order:
     1. In Windows PowerShell, prepare the media: `py lab/prepare_pxe_vm.py`. It makes the lab SSH key, downloads the AlmaLinux cloud image and builds the PXE VM's disk and seed ISO.
     2. Still in Windows PowerShell, make the network first: `powershell -File lab/hyperv/New-BootcLabNetwork.ps1`. Then make the PXE VM: `powershell -File lab/hyperv/New-BootcLabPxeServer.ps1 -MemoryGB 4`. The second script prints the VM's SSH command and uplink IP.
     3. In Git Bash, copy the repo to the PXE VM with bootc-airgap's `tar` and `ssh` command. Its `IP` is the uplink address that the second script printed. You can also get it again with `architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1`. Then, on the VM, run bootc-airgap's `architecture-bootc-airgap/lab/playbooks/lab_site.yml` with the `-e` override that [step 1](../../lab/README.md#1-provisioning-vm-windows-then-the-vm) gives. That override builds only the `server` image.
   - **Capture the VM's host key fingerprint on its first boot.** Right after the second script starts the VM, open its console with `vmconnect localhost bootc-lab-pxe`. Cloud-init should print the host key fingerprints there, once, on the first boot only. They sit between lines that say `BEGIN SSH HOST KEY FINGERPRINTS` and `END`. Copy the fingerprint line that ends in `(ED25519)` into your build notes. A fingerprint is public, so it is safe to keep. Stage 8 needs it. This was not checked on this lab's image. If nothing prints, note that, and stage 8 gives the fallback.
   - The `-MemoryGB 4` is the one thing bootc-airgap's README lacks. Its script builds the PXE VM with 8 GB by default. This lab sizes it at 4 GB, because the PXE VM peaked at 1.5 GB under a full acquire run.

2. [Step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) runs in Git Bash on Windows, from this repo's root.
   - Why: the VM has no `git`. So `lab/fetch-roles.sh` fetches the pinned bootc-airgap roles on Windows, and `tar` sends them with `lab/` and `catalog/` to the VM.
   - The script stops if the commit it checks out is not the pinned one. A wrong pin cannot slip through.
   - `lab/fetch-roles.sh` reads from GitHub over HTTPS. The Git Bash you run it in needs a sign-in that can read the bootc-airgap repo. [Stage 1](01-bare-pc.md) says how. Without it the script stops at its first `git fetch`.
   - The PXE VM's address on the Default Switch can change after a Windows restart. The `architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1` call in the step looks it up again each time. So this step needs no address from you.
   - The first `ssh` asks you to trust the VM's host key. Check that the address is the PXE VM's before you accept. If you captured the fingerprint in item 1, the `ED25519` fingerprint in the prompt must match it.
   - Repeat this step after every change to this repo's `lab/` or `catalog/`. The VM copy does not follow your checkout.

3. [Step 3](../../lab/README.md#3-register-the-hosts-on-the-pxe-server-vm) runs on the PXE VM, in `~/supply-chain`.
   - Why: it writes a GRUB entry, a Kickstart and a DHCP reservation for each host. Each one then installs with no keyboard input in later stages.
   - It reads the host list from this repo's `lab/inventory/group_vars/pxe_servers.yml`, which wins over bootc-airgap's list.
   - It registers hosts that do not exist yet. That is intended: the VMs are created in later stages.

## What you should see

- **[Step 1](../../lab/README.md#1-provisioning-vm-windows-then-the-vm):** bootc-airgap's `architecture-bootc-airgap/lab/playbooks/lab_site.yml` finishes with no failed task. Run it again and it changes nothing, as its README says. The lab registry on port 5000 then holds the `bootc/server` image.
- **[Step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows):** `lab/fetch-roles.sh` prints `bootc-airgap roles at <commit> in <folder>`. The `ssh` command ends with no error, and `~/supply-chain` on the VM then holds fresh `lab` and `catalog` folders.
- **[Step 3](../../lab/README.md#3-register-the-hosts-on-the-pxe-server-vm):** this step has no separate check playbook. `pxe_hosts.yml` ends by printing the registered host names: acquire01, dmz-git01, vet-git01, vet-store01, tgta-import01, tgta-pilot01 and tgta-pilot02. It finishes with `failed=0`.

The first full check run comes in stage 3, with `acquire.yml`.

## Compare with the lab as built

Compare the PXE VM and its settings with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

- **The PXE VM's config files.** Compare `snapshots/2026-12-04/lab/hosts/bootc-lab-pxe/`. Its `INDEX.tsv` lists each file looked for, and `files/` holds `dnsmasq.conf`, the PXE settings, `squid.conf` and the registry unit. Run `diff -r` on your `hosts/bootc-lab-pxe/` folder against it.
- **Its packages.** Compare `snapshots/2026-12-04/lab/versions/rpm-bootc-lab-pxe.txt` with your `versions/rpm-bootc-lab-pxe.txt`. Use `diff`. A newer package most likely means your image is newer, not that something is wrong. The list moves with the image date.
- **The registry check.** `snapshots/2026-12-04/lab/versions/registry.json` shows that every pinned image answered in the registry. Each of yours should say `"status": 200`.
- **The VM and the switches.** `snapshots/2026-12-04/lab/hyperv/vms.json` holds the PXE VM's memory, disk size, CPU count and boot order. `snapshots/2026-12-04/lab/hyperv/switches.json` lists the switches. Check that `bootc-lab` is `Private` and `Default Switch` is there. Your own `hyperv/` files come from the optional export in [stage 12](12-record-and-compare.md#steps), under "Your own Hyper-V files".

## If it goes wrong

- **A 404 on the boot ISO in [step 1](../../lab/README.md#1-provisioning-vm-windows-then-the-vm).** Your bootc-airgap checkout is older than the pin. Older ones read the floating `almalinux/10/` path, which now holds 10.3. Update the checkout and run it again.
- **The PXE VM is 8 GB, not 4 GB.** You ran the script without `-MemoryGB 4`. Shut the VM down, run `Set-VMMemory -VMName bootc-lab-pxe -StartupBytes 4GB`, and start it again.
- **`run-tools.sh` says the pinned roles are missing, or the bootc-airgap lab is not found.** The first means you skipped `lab/fetch-roles.sh`, or did not copy again after it. The second means bootc-airgap's lab was not brought up. Run the missing one.
- **Old files reach the lab.** The copy in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) replaces `lab/` and `catalog/` on the VM on purpose. Extracting over an old copy once left files from another branch, and `gitlab_seed.yml` then opened two wrong merge requests. Never copy over the top.
- **Line endings.** A copy that carries CRLF into the seeds breaks them. The repo's `.gitattributes` forces LF, so keep it and clone with Git ([#72](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/72)).
- **Re-running bootc-airgap's `architecture-bootc-airgap/lab/playbooks/lab_site.yml` later.** `bootc_pxe` removes entries for hosts that are not on its list. After you run it again, run `pxe_hosts.yml` again too.
- **No way into the VM.** It has no console password. Keep the lab SSH key from bootc-airgap's first step.
- **Quiet windows.** They do not apply yet, because no job exists until later stages. Once jobs run, read [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) before you re-run anything.
