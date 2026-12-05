# Stage 3: The DMZ acquire host

## What this stage builds

One VM, `acquire01` at 10.77.0.120, in the DMZ. It is a bootc server image with podman. It has two NICs: one on the lab switch and an uplink to the internet. Its job runner arrives in stage 5.

It starts win 2, [Fetch it automatically](../01-overview/03-small-wins.md#win-2-fetch-it-automatically). That win needs a DMZ host with internet access and a runner. This stage makes the host. Stage 5 adds the runner.

Time: the as-built notes record about 80 seconds for each PXE install, measured on the target A hosts. A comment in `acquire.yml` says 10 to 20 minutes for this host. The two figures differ, and the guide has no measure for acquire01 itself. Expect 80 seconds at best and 20 minutes at worst. The playbook allows up to 30 minutes for SSH. The rest of the stage is not measured.

## Before you start

- Stage 2 is done: the PXE VM is running, and `pxe_hosts.yml` has registered the hosts.
- **Windows PowerShell** for [step 4](../../lab/README.md#4-create-acquire01-windows), from this repo's root.
- **The PXE VM** for [step 5](../../lab/README.md#5-day-1-and-checks-for-acquire01-vm), in `~/supply-chain`.
- No account is needed. The PC needs internet through the Default Switch, because the last check calls `quay.io`.

## Steps

1. [Step 4](../../lab/README.md#4-create-acquire01-windows) runs on Windows. It creates acquire01 from its preset in `lab/hyperv/New-SupplyChainVm.ps1` and starts it. It PXE-installs with no keyboard input.
   - Why the uplink starts unplugged: the installer's `ip=dhcp` brings up every NIC. With the uplink off, the installer sees only the lab network. You connect it after the install.
   - The VM is created with 4 GB, because a network install needs about 3 GB. Its run size is 2 GB.
   - Wait until the install has finished and the VM has rebooted into the installed system. Allow up to 20 minutes. `vmconnect localhost acquire01` shows a login prompt when it has.
   - Then `-ApplyRunMemory` shuts the VM down cleanly, sets 2 GB and starts it again. Applying it mid-install would stop the VM in the middle of the install.
   - Last, `-ConnectUplink` plugs the uplink into the Default Switch. It is a separate call: the script refuses both flags together.
   - Your VM files land under `C:\Users\<user>\HyperV\supply-chain\acquire01`.

2. [Step 5](../../lab/README.md#5-day-1-and-checks-for-acquire01-vm) runs on the PXE VM. It waits for SSH, then runs `acquire.yml`.
   - Why Day-1 comes first: the installer saw the uplink unplugged, so it gave the uplink a profile with autoconnect off. Plugging it in later does nothing. The playbook swaps that profile for one found by MAC, with DHCP and autoconnect on.
   - The playbook then runs the host checks. They are the hostname, the booted image, podman, the default route and a call to `https://quay.io/v2/`.
   - Run it after [step 4](../../lab/README.md#4-create-acquire01-windows) has connected the uplink. If you run it before, add `--skip-tags uplink`, and run it again without the flag later.
   - sudo asks for a password, because the lab admin has one on the console. The inventory fills it in from the lab secrets, so you type nothing.

## What you should see

The check playbook is `lab/playbooks/acquire.yml`. It ends with `failed=0` for acquire01. A second run reports `changed=0`, because the playbook is safe to repeat.

If you used `--skip-tags uplink`, the uplink and `quay.io` checks are skipped. Run it again without the flag once the uplink is connected.

## Compare with the lab as built

Compare acquire01 with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

- **The host's config files.** Compare `snapshots/2026-12-04/lab/hosts/acquire01/` with your `hosts/acquire01/`. It holds the firewall zones, the `sc-enclave-nft.service` unit, the runner's container unit and its `config.toml`. Use `diff -r`.
- **The firewall table.** `snapshots/2026-12-04/lab/hosts/acquire01/nft-sc_enclave.txt` is the `sc_enclave` rule table. Your file should list the same rules.
- **The booted image.** `snapshots/2026-12-04/lab/versions/bootc.json` gives the image reference and version each bootc host booted. Compare the `ref` and `version` for `acquire01`. The digest is yours alone.
- **The VM.** The `acquire01` entry in `snapshots/2026-12-04/lab/hyperv/vms.json` should show 2 GB of memory and a 200 GB dynamic disk. It should also show a lab adapter and an uplink adapter. Your own `hyperv/` files come from the optional export in [stage 12](12-record-and-compare.md#steps), under "Your own Hyper-V files".

## If it goes wrong

- **The VM stays at 4 GB.** You skipped `-ApplyRunMemory`. The host table expects 2 GB, and you will run short of RAM later. Run it once the install is done.
- **`-ApplyRunMemory` and `-ConnectUplink` in one call.** The script throws and does neither. Run them one at a time.
- **The script says the VM already exists.** It never reuses one. A retry needs the old VM and its disk removed by hand in Hyper-V, and only that VM. There is no reset script yet.
- **The `quay.io` check fails.** The uplink is not connected, or the PC has no internet. Connect it with `-ConnectUplink`, or use `--skip-tags uplink` for now.
- **The playbook waits a long time for SSH.** It waits up to 30 minutes, and the install usually takes minutes. Watch with `vmconnect localhost acquire01`. A stuck install shows at the shim, GRUB or Anaconda screen.
- **Quiet windows.** No hourly or nightly job exists yet, so nothing blocks you now. The nightly acquire job arrives in stage 5. From then on, read [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) before any change or check run.
- **A secret is made later, not here.** Nothing in this stage makes one, but the next stages do. Back up the lab secrets folder on the PXE VM yourself. The repo holds none.
