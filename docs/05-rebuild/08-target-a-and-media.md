# Stage 8: Target A's hosts, the package pilot, the media and the store

## What this stage builds

This stage builds target A, the zone that gets content only on one-way media. It adds three hosts with no uplink: `tgta-import01`, `tgta-pilot02` and `tgta-pilot01`. It also makes the transfer media, a virtual disk named `m2`, and target A's own Nexus store on `tgta-import01`.

It builds the ground for three wins from [page 10](../01-overview/03-small-wins.md):

- [Pack a bundle per target](../01-overview/03-small-wins.md#win-6-pack-a-bundle-per-target). The media is what carries a bundle across, one way.
- [Import and serve](../01-overview/03-small-wins.md#win-7-import-and-serve). The store is the place inside the target that only the import can write.
- [Patch and prove it](../01-overview/03-small-wins.md#win-8-patch-and-prove-it). The pilots are the hosts that get patched in stage 11.

Time: each network install took about 80 seconds. A second install of the package pilot took about 3 minutes to answer on SSH. The media moves, the store deploy and the checks were not timed.

## Before you start

- Finish [stage 7](07-openshift-and-vetting.md). The vetting side must be running, because the media starts life on `vet-git01`.
- Check free RAM on Windows before you create hosts. The README's check is in [step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm). Stop if less than 12 GB is free, because installs peak at 9 GB.
- Use Windows PowerShell for the VMs and the media, from the repo root. Use the PXE VM for playbooks, from the lab copy that stage 2 made. Copy it again after any edit on Windows.
- The three hosts were registered on the PXE server in stage 2. If your lab copy is older than the host list, copy it again and run `pxe_hosts.yml`.
- The package pilot is a plain AlmaLinux install. So it needs the install repo that this stage builds on the PXE VM. No account is needed.
- **For the install repo, the PXE VM needs three things.** It needs internet through its uplink, because `build` fetches packages from AlmaLinux. It needs working `sudo` for `labadmin`, because the script publishes to the web root with it. It needs the `acquire-tools` image, which the script builds from `lab/images/acquire-tools` if it is not there already.
- **Script permissions:** the README's `chmod` in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) covers only `lab/*.sh`. If a script in `lab/tools` says permission denied, run `chmod +x lab/tools/*.sh` in the lab copy. You can also start it with `bash`.

## Steps

1. In Windows PowerShell, create the first two hosts with [step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm). Make `tgta-import01` first. When it has installed and rebooted, make `tgta-pilot02`. Then run `-ApplyRunMemory` on `tgta-pilot02`.
   - Wait for each install. Do not run two at once. A host has installed and rebooted when its console shows a login prompt. Open the console with `vmconnect`. The same is true when `ssh` to its address from the PXE VM answers.
   - `-ApplyRunMemory` shuts the VM down. It cuts the VM from its 4 GB install size to its 2 GB run size and starts it again. It does nothing if the size is already right.
   - The installer needs about 3 GB. So every new VM starts at the larger of 4 GB and its table size.
   - Do not start an install in the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
2. On the PXE VM, check the two new hosts with `isolated.yml --limit tgta-import01,tgta-pilot02`. [Step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm) writes `--limit target_a`, but that group also holds `tgta-pilot01`, which item 3 builds later. The play would wait up to 30 minutes for a host that does not exist.
   - It proves that `tgta-import01` has XFS on its 100 GB data disk. It also proves that no host has a default route, and that `quay.io` and `1.1.1.1:443` are unreachable.
   - **After item 3**, run `isolated.yml` once on all of `isolated`. Then, in Windows PowerShell, run the `Get-VMNetworkAdapter` check from [step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm). It names all three hosts, so it needs `tgta-pilot01` too.
   - The `Get-VMNetworkAdapter` check shows one adapter on each host, on the `bootc-lab` switch. That is how you know no uplink NIC exists.
3. Build the package-mode pilot with [step 17](../../lab/README.md#17-package-mode-pilot-tgta-pilot01-p1-f0-s3). The section has its own numbered list, so this guide calls them items 1 to 7 of that list.
   - On Windows, check that 8 GB of RAM is free first (item 1).
   - On the PXE VM, run `lab/tools/pilot-install-repo.sh build` (item 2), then `package_pilot_media.yml` and `pxe_hosts.yml` (item 3).
   - Back on Windows, create `tgta-pilot01` and, when it answers on SSH, run `-ApplyRunMemory` (item 4).
   - Run the host check, then the all-hosts check and `lab_health.yml` (item 5). Then run `pilot-install-repo.sh remove` (item 6), and `pilot-closure.sh` (item 7).
   - **When `remove` is safe:** run it as soon as the pilot's own host check passes. That is the first command in item 5. The other two commands do not read the install repo. `lab_health.yml` fails its telemetry check until Nexus has made its first upload. That may take a day or more, so do not wait for it.
   - Do not start an install in the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
   - The install repo, about 550 MB of signed packages on the PXE VM, is a path around the chain. That is why `remove` follows at once. The Kickstart also holds the admin password hash, so never print or commit it.
4. Make the transfer media with [step 18](../../lab/README.md#18-transfer-media-crossing-2-p1-f0-s5-windows). On the PXE VM run `transfer_media_hosts.yml` once. Both `vet-git01` and `tgta-import01` must be running. Before the first move, record the PXE VM's host key once, as the first bullet says. Then, in Windows PowerShell, make `m2` with `Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe`.
   - **Record the PXE VM's host key first.** The move script runs `ssh` with `StrictHostKeyChecking=yes`. So it refuses a host whose key is not in a file named known_hosts_windows. That file sits in the lab secrets folder of the bootc-airgap checkout on Windows. The PXE VM has a different lab secrets folder of its own, so do not mix them up. `Start-Lab.ps1 -RecordPxeHostKey` does not help on your build, because it accepts only the original lab's fingerprint. Run this once in Git Bash, from this repo's root. It uses the lab key and `BatchMode=yes`, so it never asks for a password:

     ```bash
     SECRETS=../architecture-bootc-airgap/lab/.lab-secrets
     IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1 | tr -d '\r')
     echo "PXE VM: $IP"
     ssh -i $SECRETS/id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$SECRETS/known_hosts_windows -o StrictHostKeyChecking=accept-new labadmin@$IP true
     ssh-keygen -lf $SECRETS/known_hosts_windows
     ```

   - If `PXE VM:` shows no address, the VM is off. Start `bootc-lab-pxe` and run the block again.
   - The first `ssh` saves whatever host key the VM presents at that moment. `ssh-keygen -l` then prints each saved key's fingerprint, as `SHA256:` followed by a value. The key type is in brackets at the end of the line. Nothing in these commands proves the key is your VM's. The lab key does not help here, because a client key never proves who the server is.
   - **Check the fingerprint on a second channel before you trust it.** The PXE VM has no console password, so you cannot log in at its console. Use the ED25519 fingerprint that you wrote down in [stage 2](02-provisioning-vm.md) from the console on the first boot. It must match the saved line of the same key type. If it does not, remove the PXE line with the `ssh-keygen -R` command below, and stop.
   - If you did not capture a fingerprint in stage 2, you cannot check it now. Cloud-init prints host key fingerprints to the console only on first boot. So a login prompt is all that `vmconnect` shows today. A reboot does not print them again. Then you are trusting the network path between Windows and the VM on your own PC. You trust it at the moment of the first connection. State that choice in your build notes. Later moves check the key strictly.
   - If you rebuilt the PXE VM and ssh warns that the key changed, remove only the old PXE line. Then repeat the steps above. Do not delete the file, because it also holds the keys of other hosts:

     ```bash
     ssh-keygen -R bootc-lab-pxe -f $SECRETS/known_hosts_windows
     ```

   - The commands were assembled from the ssh options in `lab/hyperv/LabCommon.ps1`. They were not run on a fresh build. Cloud-init printing the fingerprints was not checked on this lab's image either.
   - The `-Wipe` flag is needed to create the first disk. It deletes any disk and makes a new empty one. Every move into vetting needs it, so the way back from a target always wipes.
   - Check with `-Status` and `-Verify`. Both only read.
   - Leave the disk on `vet-git01`. The deliver move to `tgta-import01` needs a bundle, which stage 10 writes. Use `-WhatIf` to rehearse it.
   - The script's default for `-PxeLabDir` is `~/supply-chain`, the folder that stage 2 made. Add `-PxeLabDir '~/<your lab copy>'` to each move only if your lab copy is somewhere else.
   - Keep moves out of minutes :47 to :58 and :17 to :30. Also keep them out of any time `lab-running-jobs.sh` lists a job. Do not start a move across 02:00 UTC. See the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
5. Build target A's store with [step 19](../../lab/README.md#19-target-as-local-store-p1-f7-s1-vm). First make a fresh lab copy, as in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows). Then, on the PXE VM, in the README's order: `telemetry_proxy.yml` and `telemetry_proxy_checks.yml`, then `nexus.yml --limit tgta-import01` twice, then `target_store_checks.yml`.
   - The proxy run adds `tgta-import01` to Squid's client list. Target A's Nexus needs telemetry too, or it goes read-only after 30 days. This is the same home-lab-only exception as in stage 6.
   - The README also lists a check-mode run and a vetting-store check first. They only prove the shared playbook left `vet-store01` alone. The check-mode run cannot finish on this playbook, so you can skip both.
   - The second `nexus.yml` run should report `changed=0`.
   - Three new secrets appear in the lab secrets folder, all starting `tgta-nexus-`. Back them up with the others.

## What you should see

- [Step 16](../../lab/README.md#16-target-a-hosts-windows-then-the-vm): `isolated.yml --limit tgta-import01,tgta-pilot02` ends with `failed=0`, and a second run reports `changed=0`. After item 3, run it on all of `isolated` once to see the vetting hosts and `tgta-pilot01` still pass.
- [Step 17](../../lab/README.md#17-package-mode-pilot-tgta-pilot01-p1-f0-s3): `build` prints `signatures: <n> ok`, `dry-run: ok` and `size: <n> MB`. The host checks pass eight asserts in package mode. `remove` prints two 404 lines and `removed`.
- [Step 18](../../lab/README.md#18-transfer-media-crossing-2-p1-f0-s5-windows): `-Status` names one VM, and `-Verify` finds an unbroken custody chain. A wiped, formatted disk is about 132 MB on the host, not a few MB.
- [Step 19](../../lab/README.md#19-target-as-local-store-p1-f7-s1-vm): `target_store_checks.yml` runs 40 checks and prints `PASS` or `FAIL` for each. It lists every failure at the end. Expect none.

## Compare with the lab as built

Compare target A with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

- **The hosts.** Compare `snapshots/2026-12-04/lab/hosts/tgta-import01/`, `snapshots/2026-12-04/lab/hosts/tgta-pilot01/` and `snapshots/2026-12-04/lab/hosts/tgta-pilot02/` with the same folders in your capture. Use `diff -r`. The two pilot hosts have a `missing` line for `/etc/containers/systemd` in `INDEX.tsv`, and yours should too.
- **Target A's Nexus.** Compare `snapshots/2026-12-04/lab/nexus/tgta-import01/`, especially `repositories.json` and `roles.json`, with your `nexus/tgta-import01/`. Use `diff -r -x tasks.json`, because `tasks.json` holds ids and start dates that are always new.
- **The images.** `snapshots/2026-12-04/lab/versions/compare.txt` has one line for each item. The lines for `tgta-import01` should say `MATCH`, and the one for `tgta-pilot02` should say `CURRENT`.
- **The transfer media mount.** `snapshots/2026-12-04/lab/hosts/vet-git01/files/etc/systemd/system/run-media-transfer.mount` is the mount unit on vet-git01. Compare it with yours.
- **The VMs.** The three target A entries in `snapshots/2026-12-04/lab/hyperv/vms.json` give their memory and disk sizes. tgta-import01 has three disks while the 64 GiB transfer media is attached to it. Your own `hyperv/` files come from the optional export in [stage 12](12-record-and-compare.md#steps), under "Your own Hyper-V files".

## If it goes wrong

- **Free RAM is too low.** Stop and free memory. The two installs peak at 9 GB, and the package pilot needs 8 GB free on its own.
- **The first `target_store_checks.yml` run fails two checks.** The `import` push of `smoke/hello` and the anonymous `skopeo inspect` failed once on a cold Nexus. They did not come back. Run the checks again. If they repeat, read the failure line.
- **A media move stops part way.** The message says where the disk is. Before the attach, no custody line is written, so fix the cause and run the same move again. After the attach, do not move it again. Run the failed guest step by hand. [The media section](../../lab/README.md#18-transfer-media-crossing-2-p1-f0-s5-windows) lists each case.
- **A refusal such as `PARTIAL`, `MANY_BUNDLES` or `BUSY`.** `BUSY` often means your own shell sits inside the mount. Leave the folder and move again.
- **The move says the host key is unknown or has changed.** The file known_hosts_windows has no line for `bootc-lab-pxe`, or the line holds an old key. Do the host-key step in item 4, including its `ssh-keygen -R` block if the key changed. Never switch off the check.
- **`-Verify` misses an edit to the last custody line.** Never edit the log. It is a hash chain, and only the final line is unprotected.
- **`lab_health.yml` fails its telemetry check.** It does so on purpose until Nexus has made its first upload, which may take a day or more.
- **A pilot gets 403 from the store.** The Caddy allow list covers every host in `target_a` at deploy time. A host added later needs `nexus.yml --limit tgta-import01` run again.
- **`nexus.yml --check` stops at `lab_tls_cert.yml`.** That is a known limit of the shared play, not a fault in your build.
- **Telemetry for target A.** Back it out alone with `target_store_telemetry: false`, then `telemetry_proxy.yml`, then `nexus.yml --limit tgta-import01`.
- **The pilot's GRUB entry points at a deleted Kickstart after `remove`.** To reinstall, run `build` and `package_pilot_media.yml` again first.
