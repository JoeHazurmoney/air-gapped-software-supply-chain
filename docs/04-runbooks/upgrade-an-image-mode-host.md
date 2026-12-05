# Upgrade an image-mode host in target A

**Scope:** Carries to production

**In the lab:** The steps use the lab's host tgta-pilot02, the registry `10.77.0.140:5000` and the image `almalinux-bootc-10.3`. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for the owner of an image-mode (bootc) host in target A. You upgrade the whole operating system image with `bootc upgrade`. The new image comes from target A's own registry, not the internet.

In the lab, the host is tgta-pilot02. The registry is `10.77.0.140:5000`, and the image is `almalinux-bootc-10.3`. The design is on [page 09](../03-as-built/09-pilots-and-gate-1.md).

## When to use it

Use it when a new bundle has been imported, and it carries a newer build of your host's image. The import moves the registry's `:stable` tag to the newest build. Your host follows that tag. So `bootc upgrade` finds the new build on its own.

An image-mode host has no `dnf upgrade`. The whole image changes at once, and the old image stays on disk. That makes a rollback quick, and it needs no new crossing.

## Before you start

- A bundle must already be imported on tgta-import01. The import station does that (page [06](../03-as-built/06-target-a-store.md)). Wait until `import-bundle` reports `imported`, because the tags move during an import.
- An admin must have set the host up. That is `pilot_bootc.yml`, run from the PXE VM. It follows `:stable` in target A's registry, and it writes the host's own settings (see "What the host keeps in its own `/etc`"). You don't do that part.
- Check that the host follows the right tag. Run `sudo bootc status`. The booted image should be `10.77.0.140:5000/almalinux-bootc-10.3:stable`, with a digest and a version. If it names a digest after an `@`, the host is not following the tag. Tell the admin.
- The upgrade ends in a reboot. Pick a time when the host can be down for a minute or two.
- Know how to reach the host's console. It is your way back if the new image does not boot. See "If something goes wrong".
- In the lab, keep out of the quiet windows on [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).

## Command 1: check for an update

```bash
sudo bootc upgrade --check
```

This asks the registry whether the tag points at something new. It changes nothing.

**What it prints.** If there is an update, it prints `Update available for: docker://10.77.0.140:5000/almalinux-bootc-10.3:stable`. Next come a `Version:` line and a `Digest:` line. In the lab the newer build was version `10.3.20261121.0`, with a digest that starts `sha256:1dcb742a`.

**Check it.** The digest should match the one in the bundle's `resolved.yaml`. [The container runbook](pull-an-approved-image.md) shows how to read that file. If there is no `Update available for:` line, you are on the newest build. Not tried in the lab.

## Command 2: upgrade

```bash
sudo bootc upgrade
```

This pulls the new image and stages it. The running system does not change yet. In the lab the pull took about 9 seconds (22 layers, 339.7 MB) and the staging 2 seconds.

If it fails, look for an out-of-memory kill with `sudo journalctl -k -g 'Out of memory|oom-kill'`. The lab pilot has 1.6 GB of memory. Tell the admin before you try again.

## Command 3: reboot

```bash
sudo systemctl reboot
```

The new image starts on the next boot. In the lab, the reboot took about 20 seconds.

## Check it worked

```bash
sudo bootc status
```

Look at three things:
- **Booted image.** It shows the new version and digest. In the lab: version `10.3.20261121.0`, digest `sha256:1dcb742a…`.
- **Rollback image.** It shows the build you had before. In the lab: the `sha256:32d6ada8…` build.
- **The tag.** The booted image is still named `...:stable`, so the next upgrade works the same way.

Then check that your own services run. If they don't, roll back.

## Roll back

```bash
sudo bootc rollback
sudo systemctl reboot
```

This makes the old image the booted one again. It pulls nothing, because the old image is already on disk. In the lab, the journal showed no pull after a rollback.

After the reboot, run `sudo bootc status`. The booted image is the older build, and the rollback image is the newer one. Nothing is lost. To go forward again, run `sudo bootc upgrade` and reboot. That stages the newer image from the disk copy, with no new pull.

Do not stop at a rollback. Tell the admin what failed, so the cause is fixed before the next upgrade.

## If something goes wrong

The worst case is a host that does not come back.

SSH may not return if the new image fails to boot. Use the host's console. In the lab that is the Hyper-V console.

1. Restart the host, and open the boot menu (GRUB) on the console. It lists both images.
2. Pick the older entry. It needs no network.
3. Log in as the admin. Run `sudo bootc rollback`, so the good image is the default.
4. Tell the admin.

This path was designed and not exercised in the lab.

There is no automatic rollback on the vendor image. The lab's own health check lived in the lab's image, and the vendor image does not have it. A failed boot needs a person at the console.

The last resort is a reinstall by PXE. The admin does that from the PXE VM. It returns the host to the lab's `bootc/server` image, so the admin must then run `pilot_bootc.yml` again.

## What the host keeps in its own `/etc`

A host that changes image lineage must keep two things in its own `/etc`. One is its trust anchor, which is the CA for the registry. The other is its update policy.

**Why.** bootc merges `/etc` when the image changes. A file you added or changed is kept. A file the old image shipped, and you never touched, takes the new image's copy or vanishes. The vendor image has no lab CA, no lab sshd hardening and no lab time source. And its update timer is on. Without your own files, the next `bootc upgrade` would fail with an unknown-authority error. The host could also upgrade and reboot on its own.

**What the lab pilot has.** The admin's prep step wrote these before the switch:

| File | What it does |
|---|---|
| `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` | The registry CA, for bootc, podman and skopeo. |
| `/etc/pki/ca-trust/source/anchors/lab-ca.crt` | The CA for curl and Ansible. The admin ran `update-ca-trust` once the vendor image was running. |
| `/etc/ssh/sshd_config.d/41-pilot-local.conf` | The sshd hardening. Password login stays off. |
| `/etc/chrony.conf` | The time source. The vendor's public pool is not reachable. |
| `/etc/systemd/system/bootc-fetch-apply-updates.timer` | A mask, so the vendor's update timer can't run. |

Check them any time:

```bash
sudo ostree admin config-diff
```

Each file above must be in the list. A file that is missing there would be lost at the next image change.

**Two more things the lab pilot lost.** The vendor image has no firewalld, so the zone rules do nothing. The pilot is exempt from them (owner, 2026-11-27). The enclave's nftables unit, `sc-enclave-nft.service`, is still active, and it still loads its table. The lab image's health check is gone too.

## Opt in to unattended upgrades

The lab pilot never upgrades by itself. The admin masked the vendor's update timer, so an upgrade and reboot can't come at a bad moment. It stays masked during the proof, and after it.

To opt in, on your own host:

```bash
sudo systemctl unmask bootc-fetch-apply-updates.timer
sudo systemctl enable --now bootc-fetch-apply-updates.timer
```

The timer should then fetch and apply updates, and it should reboot the host when it applies one. It should follow only the tag your host tracks, so it should read from target A's registry. Not tried in the lab.

Before you turn it on:
- Decide when the host may reboot, and who sees a failed boot.
- Tell the admin. The pilot's `vendor` check expects the timer to be masked, and it fails once it is not.
- Know that the admin's prep step can't run on the vendor image, so it won't mask the timer again. Mask it by hand with `sudo systemctl mask bootc-fetch-apply-updates.timer`.

To turn it off, run `sudo systemctl disable --now bootc-fetch-apply-updates.timer`, then mask it with `sudo systemctl mask bootc-fetch-apply-updates.timer`.

## A new minor release needs one switch

The catalog's image name holds the minor release. Today it is `almalinux-bootc-10.3`. When AlmaLinux 10.4 arrives, it is a new repository in the registry, with its own `:stable`. Your host still follows the 10.3 tag.

So a move to 10.4 needs one `bootc switch`. The admin runs it, with a prep check first. This is on purpose. It gives each host a control point at each minor release. Updates inside 10.3 need no switch.

## What not to do

- Don't point the host at another registry, and don't use `skopeo copy` to put an image in the store.
- Don't use `bootc switch` to name a digest, and then expect `bootc upgrade` to move it. A host that follows a digest stays there.
- Don't fix a missing image on the host. The fix is in the catalog. A reviewer adds the image, it is vetted, and a new bundle carries it.

## After the upgrade

The admin can run the read-only checks from the PXE VM. They read `bootc status` and compare it with the bundle and the registry's tags.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep,vendor,upgraded
```

Those three tags still hold at the end state. The other tags check a state after one step, so they fail by design. Never run the checks untagged.
