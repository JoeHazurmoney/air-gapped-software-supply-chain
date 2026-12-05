# Stage 1: The PC, Hyper-V, the tools, the accounts and the two repos

## What this stage builds

No host yet. This stage readies the PC so the later stages can run. It is what `lab/README.md` assumes before its first step.

It serves no win by itself. All eight wins in [starting from zero](../01-overview/03-small-wins.md#the-eight-wins) rest on it.

Time: not measured. Most of it is your own set-up, and it depends on what the PC already has.

## Before you start

There is no stage before this one. You start from a bare Windows PC.

You use two shells here:
- **Windows PowerShell 5.1** for the Hyper-V checks. It needs no administrator prompt if your account is in the Hyper-V Administrators group.
- **Git Bash** for the Git, `tar` and `ssh` checks.

## Steps

`lab/README.md` begins with all of this in place. It never says so, so each item below is checked against a file it calls. This stage has no step links, because it is what the steps assume.

1. **Windows 11 Pro with Hyper-V, and your account in Hyper-V Administrators.**
   - Why: every VM script starts with `#Requires -Modules Hyper-V`. The network script in bootc-airgap, `architecture-bootc-airgap/lab/hyperv/New-BootcLabNetwork.ps1`, says it needs no admin rights beyond that group.
   - Hyper-V must also have made its "Default Switch". The PXE VM and acquire01 use it for their internet uplink.
   - A new group membership takes effect after you sign out and in again.

   ```powershell
   # Windows PowerShell: both should answer without an access error
   Get-VM
   Get-VMSwitch -Name 'Default Switch'
   ```

2. **Git for Windows, for Git Bash, `tar` and `ssh`.**
   - Why: the README's copy step pipes `tar` into `ssh` from Git Bash. `lab/fetch-roles.sh` is a bash script that calls `git`, and the VM has no `git` of its own.
   - Clone with Git, not a zip. The repo's `.gitattributes` keeps every file on LF line endings, so none of the copies to the VM carry CRLF.

   ```bash
   git --version
   tar --version
   ssh -V
   ```

3. **Windows PowerShell 5.1 and Python.**
   - Why: the README runs its Windows scripts as `powershell -ExecutionPolicy Bypass -File ...`, which is Windows PowerShell. bootc-airgap's first step runs `py lab/prepare_pxe_vm.py`, from `architecture-bootc-airgap/lab/prepare_pxe_vm.py`, so the Python launcher `py` must work.
   - That script also needs Docker or Podman on the `PATH`. It builds the PXE VM's disk in a tools container, and it stops with a message if neither is there. Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) or [Podman](https://podman.io/docs/installation) first.
   - It also calls `ssh-keygen` to make the lab SSH key. Windows' OpenSSH client and Git for Windows both provide it. It must be on the `PATH` of the PowerShell window you run the script in.

   ```powershell
   $PSVersionTable.PSVersion
   py --version
   docker --version   # or: podman --version. The script accepts either.
   ssh-keygen -?      # prints a usage message. "not recognized" means it is missing from the PATH.
   ```

4. **Both repos, cloned side by side.**
   - Why: the lab scripts reach the second repo as `../architecture-bootc-airgap`. The README's copy step does it, and `lab/hyperv/LabCommon.ps1` looks for the same folder next to this repo.
   - Keep both under your own folder, for example `C:\Users\<user>\Documents\`, so the paths in the README hold.
   - Both repos are private, so a clone needs a GitHub sign-in that can read them. `lab/fetch-roles.sh` needs the same. It fetches the pinned bootc-airgap roles over HTTPS from the GitHub address written in the script. It uses the Git in the shell you run it from.
   - Git for Windows ships Git Credential Manager. It asks you to sign in the first time and then keeps the login. A personal access token with read access to that repo works too. Never write a token into a repo file.
   - Use a bootc-airgap checkout at or after the commit pinned in `lab/fetch-roles.sh`. An older one fetches the boot ISO from a floating path that now returns 404.

   ```text
   C:\Users\<user>\Documents\architecture-software-supply-chain
   C:\Users\<user>\Documents\architecture-bootc-airgap
   ```

   ```bash
   # from the root of this repo, in Git Bash: prints ok when bootc-airgap is new enough
   git -C ../architecture-bootc-airgap fetch origin
   PIN=$(grep '^BOOTC_AIRGAP_REF=' lab/fetch-roles.sh | cut -d= -f2)
   git -C ../architecture-bootc-airgap merge-base --is-ancestor "$PIN" HEAD && echo ok
   ```

5. **RAM and disk.**
   - RAM: 34 GB for the eight VMs at run size. That is the sum of the host table in `lab/README.md`. It is all reserved, because the VMs use fixed memory. Add room for Windows itself.
   - A VM being installed needs up to 2 GB more until you shrink it. `New-SupplyChainVm.ps1` creates each new VM with the larger of 4 GB and its table size.
   - CPU: the scripts give 2 virtual CPUs to each supply-chain host and 4 to the PXE VM.
   - Disk: the virtual disks are dynamic. Their top sizes add up to about 1.1 TB, with the 64 GB transfer media. Real use starts far lower. The eleven disk files, with the 64 GiB media, held about 366 GiB on 2026-12-04 (see [the start page](README.md#what-you-need)).
   - Where: the VM files go under `C:\Users\<user>\HyperV\`, in two folders. The PXE VM and its network go in `HyperV\bootc-lab`. The seven supply-chain VMs go in `HyperV\supply-chain`. The drive that holds your user folder needs the space.

6. **Internet access.**
   - Why: the PXE VM downloads a cloud image, the boot ISO and base images. Stage 4 copies upstream images into the lab registry. `lab/fetch-roles.sh` fetches the pinned roles from GitHub.
   - acquire01 gets its own uplink in stage 3, and the DMZ stages need it to reach vendors.
   - This guide has not been tried behind a web proxy.

7. **The Red Hat pull secret.**
   - Why: stage 7 fetches OpenShift content with oc-mirror, which reads Red Hat's registries. `lab/playbooks/acquire_pull_secret.yml` reads the auth file `rh-registry-auth.json` from the lab secrets folder on the PXE VM. Its header calls it a Red Hat registry service account's auth file.
   - What it is: a small JSON file that holds a user name and token for `registry.redhat.io`. It has the same shape as a container `auth.json`. It is a login, so treat it like a password.
   - Where it comes from: your Red Hat account. Sign in to the [Red Hat registry service accounts page](https://access.redhat.com/terms-based-registry/), create a service account, and download its auth file. Your Red Hat subscription must cover the OpenShift content. Ask your Red Hat contact if you are unsure.
   - Where it goes: on the PXE VM, at the path below. [Stage 7](07-openshift-and-vetting.md) gives the copy command, because the VM does not exist yet.
   - You do not need it until stage 7, but get it now so the build does not stop there. Never commit it to a repo.

   ```bash
   # on the PXE VM, mode 600. Never paste the contents anywhere.
   ~/bootc/lab/.lab-secrets/rh-registry-auth.json
   ```
   - You need a Red Hat account for this. The OpenShift stages can't run without one, and no path that skips OpenShift has been run.

8. **Access to both repos.**
   - You must be able to clone this repo and `architecture-bootc-airgap`. Both are private today.
   - Clone these two, side by side in one folder:
     - `https://github.com/JoeHazurmoney/architecture-software-supply-chain.git`
     - `https://github.com/JoeHazurmoney/architecture-bootc-airgap.git`
   - Ask whoever shared this guide with you for read access to both.
   - The public snapshot repo is not a source for this guide. It is a scrubbed copy, and it is cut again only after the docs are finished.
   - The fetch script has its own fixed GitHub address, as item 4 says. The account you sign in with must be able to read that repo, wherever you cloned from.

## What you should see

There is no check playbook yet, because no host exists. Each command above prints a version, a list or `ok` with no error.

If `Get-VM` prints an access error, your account is not yet in Hyper-V Administrators. If the last Git command prints nothing, bootc-airgap is older than the pin.

## Compare with the lab as built

This stage builds no host, so no snapshot file matches it. Your check is the size of your PC against the measured numbers in [What you need](README.md#what-you-need). From stage 2 on, each stage lists the snapshot files to compare.

## If it goes wrong

- **A Hyper-V cmdlet says access denied.** Add your account to Hyper-V Administrators, then sign out and in. The scripts do not need an elevated prompt.
- **`architecture-bootc-airgap/lab/prepare_pxe_vm.py` stops with "Need docker or podman".** Install one and put it on the `PATH`. This is the one tool the README never names.
- **A 404 on the boot ISO later, in stage 2.** Your bootc-airgap checkout is older than the pin. Update it and run the check above again.
- **Hyper-V will not start a VM.** The PC is out of RAM. Close other programs, or shrink what runs, before you start more lab VMs.
- **Lost the lab SSH key.** The PXE VM has no console password, because cloud-init locks it. The key that bootc-airgap makes in its first step is the only way in, so keep it.
