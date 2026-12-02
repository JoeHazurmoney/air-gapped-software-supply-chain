---
type: Spec
description: "P1-F8-S3 design, revision 2: a bootc pilot (tgta-pilot02) switches to the vendor AlmaLinux image in target A's registry, upgrades with bootc upgrade, and rolls back."
story: P1-F8-S3
issue: 175
status: draft
created: 2026-11-30
---
# P1-F8-S3: bootc pilot upgraded from target A's registry

Issue #175. Feature P1-F8, "Pilots patched (Gate 1)". This is revision 2. It replaces the 2026-11-27 design, which needed two bundles and a manifest pin. The bundle already carries two vendor digests, so one bundle is enough. The owner approved the decisions listed under "Decisions" on 2026-11-30.

This story shares tgta-pilot02 with P1-F8-S2 (#174). S2 and S1 (#168) are not merged yet. S2's live proof is done (2026-11-30). So the spike may run before #174 merges, as long as no S2 check and no import is running. The code reuses S1 and S2 files, so the code tasks rebase onto main after both merge, and the later live steps follow. See the plan's Tasks 1 and 3.

## Goal

The target A system owner updates an image-mode host with `bootc upgrade`, from the local registry only. So image-mode hosts patch through the same chain as package hosts. A bad update must be undone on the host, with no new crossing.

## Decisions

These are settled. The owner approved them on 2026-11-30, and the issue lists them.

1. **Option A, in place on tgta-pilot02.** The bundle carries the vendor `almalinux-bootc-10.3` image at two digests. The lab's own `bootc/server` build waits for P3-F6.
2. **A prep step writes the lab CA, the sshd hardening, `chrony.conf` and a masked update timer into `/etc` first.** The vendor image has none of them.
3. **`bootc switch --mutate-in-place` follows `:stable`.** It is the move a Kickstart makes with `--target-imgref`. On a booted host, `/sysroot` is read-only, so the flag alone fails. It runs in a private mount namespace with `/sysroot` remounted read-write, as bootc's own switch does. The spike proved this on 2026-11-30 (see "Spike result"). A fresh Kickstart install stays the fallback.
4. **tgta-pilot02 stays on the vendor image afterwards,** tracking the store's `:stable`. The lab registry at `10.77.0.10` sits outside target A, so going back would leave the chain.
5. **`host_checks.yml` stops expecting `bootc/server:stable` on tgta-pilot02.**
6. **The owner's 2026-11-27 firewall exemption stands.** A vendor image without firewalld is not a NO-GO. The spike found nftables present and firewalld absent. So `enclave_firewall_exempt: true` is in `host_vars/tgta-pilot02.yml`, and the enclave playbooks skip the pilot and name it. Every firewall check reads the host and types no answer. **The firewall may be lost at the `switch` step only.** That is the one step where the booted lab image has firewalld and the staged vendor image does not. The loss is allowed there because of the exemption. The `upgrade` step never allows it.
7. **Ruling: timer stays masked — an unplanned upgrade and reboot of a pilot would break later proofs.** The runbook keeps the opt-in note.

## What is already there

- The import (P1-F7-S2) loads each image into `docker-hosted` on tgta-import01. Caddy serves it on port 5000. Each image gets its lock `ref` as a tag, and the catalog's highest version also gets `stable`. A tag set by the import never moves.
- Bundles `-3` and `-4` carry `almalinux-bootc-10.3` at two linux/amd64 digests. `:stable` already points at the newer one.
- The import also puts the bundle's `resolved.yaml` in `raw-hosted`, readable with no login. S2 reads it. This story reads it the same way.
- Anonymous pulls work (P1-F7-S1). The store's certificate is signed by the lab CA and names the IP `10.77.0.140`.
- The catalog entry says the pair is there for this story.

| Build | linux/amd64 manifest |
|---|---|
| `10.3-20261117` (older) | `sha256:32d6ada8…` |
| `10.3-20261121` (newer, `:stable`) | `sha256:1dcb742a…` |

22 of 65 layers differ, so the upgrade is real. Both builds were signature-checked against the pinned key on 2026-11-21.

## What was read on the pilot (2026-11-30, read-only)

| Item | Value |
|---|---|
| bootc | 1.16.4 (`bootc-1.16.4-1.el10_2.alma.1`), ostree 2025.7 |
| Tracked ref | `10.77.0.10:5000/bootc/server:stable` |
| Booted | version `10.2-lab.1.1`, digest `sha256:8c6c8802…` |
| Rollback | version `10.2-lab.1.0`, digest `sha256:42c51a5c…` |
| Lab CA | Only in `/usr/share/pki/ca-trust-source/anchors/internal-registry-ca.crt`, part of the image. `/etc/pki/ca-trust/source/anchors/` and `/etc/containers/certs.d/` are empty. |
| Auto-update timer | `bootc-fetch-apply-updates.timer` is disabled. The derived image disables it at build time. |
| NTP | `/etc/chrony.conf` has `server 10.77.0.10 iburst`. The image wrote it. The host never changed it. |
| Hidden flag | `bootc switch --mutate-in-place --help` is accepted, so the flag exists. |
| Room | `/sysroot` has 35 GB free. 1.6 GB memory, 1.2 GB available. |

## Design

```mermaid
flowchart LR
  subgraph IMP["Target A: tgta-import01"]
    RAW[("raw-hosted<br/>bundles/&lt;bundle&gt;/resolved.yaml")]
    REG[("docker-hosted :5000<br/>almalinux-bootc-10.3<br/>:10.3-20261117 = 32d6…<br/>:10.3-20261121 = 1dcb…<br/>:stable = 1dcb…")]
  end
  subgraph CTL["Control node: PXE VM"]
    PB["pilot_bootc.yml<br/>one tag per step"]
    PC["pilot_bootc_checks.yml<br/>read-only"]
    PI["pilot_images.py bootc-pair<br/>bootc_status.py"]
  end
  subgraph P2["tgta-pilot02"]
    ETC["host-local /etc<br/>certs.d CA, CA anchor, sshd drop-in,<br/>chrony.conf, timer masked"]
    D0["bootc/server<br/>8c6c8802 (today)"]
    D1["vendor 32d6… (older)"]
    D2["vendor 1dcb… (newer)"]
  end
  RAW -->|"older and newer digest"| PI
  PI --> PB
  PB -->|"1 prep"| ETC
  D0 -->|"2 switch to @32d6…, reboot"| D1
  D1 -->|"3 post: update-ca-trust"| D1
  D1 -->|"4 retarget to :stable, no pull"| D1
  D1 -->|"5 bootc upgrade, reboot"| D2
  D2 -.->|"6 bootc rollback, reboot, no pull"| D1
  D1 -->|"7 bootc upgrade, reboot"| D2
  REG -->|"TLS, no login"| D1
  REG -->|"TLS, no login"| D2
  PC -.->|"reads status and /etc"| P2
  X["no image signature check<br/>no registry block-list<br/>Phase 2"]
  P2 -.-> X
  classDef pending stroke-dasharray: 5 5
  class X pending
```

*Numbers are the order of steps. The dotted arrow from D2 is the rollback. It uses the copy already on disk. The dotted box is Phase 2.*

### Why a plain switch is not enough

bootc keeps ostree's three-way merge of `/etc`. The new image's default `/etc` is the base. The change the host made against the old default is applied on top. The merge runs at shutdown, in `ostree-finalize-staged.service`. It compares content, mode, owner and SELinux label, not times.

So on a switch from `bootc/server` to the vendor image:
- A file the host added or changed is **kept**.
- A file the lab image shipped and the host never touched takes the **vendor's** copy, or **disappears** if the vendor has none.
- Anything the lab image put in `/usr` is **gone**. `/usr` is the image.

### What the pilot keeps and loses

| Setting | Where it lives now | After a plain switch | After the prep step |
|---|---|---|---|
| User `labadmin`, wheel, password | `/etc/passwd`, `shadow`, `group` (changed by Kickstart) | Kept | Kept |
| Admin SSH key | `/var/home/labadmin/.ssh` | Kept. `/var` is never merged. | Kept |
| SSH host keys | `/etc/ssh/ssh_host_*` (added on the host) | Kept | Kept |
| Network | `NetworkManager/system-connections/eth0.nmconnection` (added) | Kept | Kept |
| Enclave firewall | `firewalld/zones/sc-*.xml`, `policies/`, `nftables/sc-enclave.nft`, `sc-enclave-nft.service` (all added) | Kept as files. The vendor image has nftables but no firewalld, so the zones do nothing (owner exemption, 2026-11-27). `sc-enclave-nft.service` is `After=firewalld.service`, not `Requires=`, so it may still load the `sc_enclave` table. The live run records it. | Kept. Same result. |
| Pull secret for the lab registry | `/etc/ostree/auth.json` (added) | Kept. It names only `10.77.0.10:5000`. | Kept |
| **Lab CA** | Image files only: `/usr/share/pki/ca-trust-source/anchors/` and the extracted bundle in `/etc/pki/ca-trust/extracted/` | **Lost.** The vendor's bundle replaces the extracted files. `bootc upgrade` and `podman pull` from `10.77.0.140:5000` fail with an unknown-authority error. | **Kept.** `certs.d` and a local anchor. |
| **SSH hardening** | `/etc/ssh/sshd_config.d/40-bootc-hardening.conf` (image file) | **Removed.** Password login and other defaults come back. | **Kept** in a new file, `41-pilot-local.conf`. |
| **NTP server** | `/etc/chrony.conf` (image file, untouched) | **Vendor default,** with a public pool, or no chrony | **Kept,** if the vendor image has chrony. |
| **Update timer** | Disabled by the lab image | **Likely enabled.** The host could upgrade and reboot on its own. | **Masked** in `/etc/systemd/system`. |
| Health check and auto rollback | `/usr/lib/bootc-health.d`, `bootc-health-check.service` | Gone | Gone. A failed boot needs the console. |
| cloud-init, hyperv-daemons, qemu-guest-agent, jq, ipmitool | Packages the lab image adds | Gone, unless the vendor ships them | Gone. The pilot needs none of them. |
| Ansible's Python | `/usr/bin/python3` | Expected to stay, because the vendor image has dnf | The spike checks it. |

**The key risk.** A plain switch breaks the pilot's TLS trust of tgta-import01. The first `bootc switch` would work, because it runs on the lab image. The next `bootc upgrade` would fail. SSH and Ansible access survive. The prep step fixes the trust problem by writing local files before the switch.

### The prep step

| What | How | Why it survives |
|---|---|---|
| Registry trust for bootc and podman | `/etc/containers/certs.d/10.77.0.140:5000/ca.crt`, the lab CA | A local addition. bootc pulls through containers-image, which reads `certs.d`. It doesn't depend on the system bundle. |
| System trust for curl and Ansible `uri` | `/etc/pki/ca-trust/source/anchors/lab-ca.crt`, then `update-ca-trust` **after the first vendor boot** | Before the switch, the rebuilt bundle equals the image's, so the merge would replace it. After the vendor boot, the rebuilt bundle differs from the vendor's, so it is kept. The vendor image has no boot-time `update-ca-trust` unit. |
| No surprise reboots | `systemctl mask bootc-fetch-apply-updates.timer` | The mask is a link in `/etc/systemd/system`, a local addition. It wins over any enable link the vendor ships. |
| SSH hardening | Copy the image's `40-bootc-hardening.conf` to `/etc/ssh/sshd_config.d/41-pilot-local.conf` | A new name counts as a local addition. |
| NTP | Write `/etc/chrony.conf` with `server <lab NTP> iburst` and a comment line | A changed file is kept whole. The comment makes sure the file differs from the image's copy. Useful only if the vendor has chrony. |

The CA and the hardening are copied on the host, from the files the image already holds. No certificate or sshd text is stored in the repo. The NTP address comes from the inventory (`lab_pxe_ip`). Each is checked afterwards with `ostree admin config-diff`, which must list it as added or modified.

Three of these matter in production too. A host that changes image lineage must keep its trust anchor and its update policy in `/etc`.

## The spike (acceptance criterion 1)

The spike runs first, on the pilot, in an allowed window. The story's AC1 is the recorded decision. Run it through the PXE VM's Ansible, ad hoc. It writes only podman's image store, cleaned afterwards. Step 0 above is done.

**Step 1: what is inside the vendor image.**

```sh
# The digests come from the store, never typed.
STORE=10.77.0.140:5000/almalinux-bootc-10.3
STABLE=$(skopeo inspect --no-creds --format '{{.Digest}}' docker://$STORE:stable)
OLDER=$(skopeo inspect --no-creds --format '{{.Digest}}' docker://$STORE:10.3-20261117)
IMG=$STORE@$OLDER
podman pull "$IMG"
podman run --rm --network none "$IMG" sh -c '
  rpm -q python3 sudo openssh-server firewalld nftables chrony podman skopeo bootc;
  systemctl is-enabled bootc-fetch-apply-updates.timer chronyd firewalld sshd;
  ls /etc/ssh/sshd_config.d /usr/share/pki/ca-trust-source/anchors;
  grep -e ^server -e ^pool /etc/chrony.conf; bootc --version'
podman rmi "$IMG"
```

**Step 2: the retarget round trip.** It changes only the tracked ref, then puts it back. Nothing is pulled into ostree. Nothing is staged.

```sh
unshare -m sh -c "mount -o remount,rw /sysroot && bootc switch --mutate-in-place $STORE:stable"
bootc status --format=json | jq '.spec.image, .status.booted.image.imageDigest, .status.staged'
bootc upgrade --check
unshare -m sh -c "mount -o remount,rw /sysroot && bootc switch --mutate-in-place 10.77.0.10:5000/bootc/server:stable"
bootc status --format=json | jq '.spec.image, .status.booted.image.imageDigest, .status.staged'
```

**GO when all of these hold:**
- `:stable` gives `sha256:1dcb742a…`, and the `10.3-20261117` tag gives `sha256:32d6ada8…`. Both appear in the newest imported bundle's `resolved.yaml`.
- The pull works over TLS.
- The vendor image has `python3`, `sudo`, `openssh-server`, `podman` and `skopeo`.
- `bootc upgrade --check` reports an update with digest `sha256:1dcb742a…`, and no certificate error.
- After the second retarget, the spec is back to `10.77.0.10:5000/bootc/server:stable`. The booted digest is still `8c6c8802…`. Nothing is staged.

**Record, without blocking.**
- The timer state, which sets how much the mask matters.
- Whether chrony is present.
- The vendor's `sshd_config.d` files.
- **Whether `firewalld` and `nftables` are present.** This sets the firewall checks (below).
- The exact file paths for the required packages, which fill `bootc_pilot_required_files`.
- The exact text of `bootc upgrade --check`, because the checks read it.
- The shape of `bootc status --format=json`, saved as test fixtures.

**NO-GO, and what follows.**
- `python3`, `sudo` or `openssh-server` is missing. Option A in place would break access or Ansible. Go to Option B under P3-F6, or add those packages in a derived image. The owner decides.
- `--mutate-in-place` is refused, or `--check` doesn't report the newer digest. Use variant A2, the fresh Kickstart install (below). It needs a plan amendment.
- A certificate error in `--check`. Fix trust first (`certs.d`), then run the spike again.
- The second retarget fails. The host still boots `8c6c8802…`. Nothing pulls until someone runs `bootc upgrade`, because the timer is disabled. Retry the retarget, or reinstall by PXE.

**Spike result (2026-11-30, 14:02 to 14:05 UTC): GO.**
- `:stable` is `sha256:1dcb742a…` and `10.3-20261117` is `sha256:32d6ada8…`. The pull of the older digest worked over TLS.
- The vendor image has python3 3.12.16, sudo, openssh-server, podman 6.1.1, skopeo, bootc 1.17.1, chrony and nftables. It has no firewalld.
- In the vendor image, `bootc-fetch-apply-updates.timer`, chronyd and sshd are enabled. chrony uses `pool 2.almalinux.pool.ntp.org`. The CA anchors folder is empty. `sshd_config.d` holds `40-redhat-crypto-policies.conf` and `50-redhat.conf`.
- The pilot's own timer is disabled today.
- `bootc switch --mutate-in-place` alone failed with "Writing origin: Read-only file system (os error 30)". Nothing changed.
- Inside `unshare -m`, with `/sysroot` remounted read-write, the retarget worked. `bootc upgrade --check` then named version `10.3.20261121.0`, digest `sha256:1dcb742a…`, with no certificate error.
- The retarget back worked. The spec is `bootc/server:stable` again, booted `8c6c8802…`, nothing staged. The host's `/sysroot` stayed read-only.
- So the firewall case is "nftables present, firewalld absent". The pilot gets `enclave_firewall_exempt: true`.

**The firewall finding is not a NO-GO.** The owner exempted the pilot from the host firewall on 2026-11-27.
- If both packages are present, the enclave zones are kept, and the checks expect the `sc-*` zones and `sc-enclave-nft.service` after each reboot.
- If either is absent, `enclave_firewall_exempt: true` is set in `host_vars/tgta-pilot02.yml`, as it is now. `enclave_firewall.yml` and `enclave_checks.yml` already skip an exempt host and name it. The checks record "no firewalld on the pilot (owner exemption, 2026-11-27)" and pass.
- The flag takes effect for the enclave playbooks only after the switch. Until then the pilot still has its zones, and the enclave playbooks check them. That is harmless.
- The checks learn which case applies from the host itself (`rpm -q firewalld nftables`, and the files in the staged commit, read with `ostree ls`). No playbook types the answer.
- **Loss at the switch is allowed (B1).** The `switch` step passes `__fw_loss_allowed` as `enclave_firewall_exempt | bool`. When the booted lab image has firewalld and the staged vendor image does not, the step prints "firewall not carried to the vendor image (owner exemption, 2026-11-27)" and passes. The `upgrade` step passes false. A firewall that was present and then vanishes in an upgrade fails that step. A second guard keys on nftables alone, because the vendor image has no firewalld: if the running host has nftables and the staged commit lacks `/usr/sbin/nft`, the upgrade fails.
- **`sc-enclave-nft.service` (N2).** It stays in `/etc`, and the vendor image has nftables. So the table may still load without firewalld. The `vendor` check records `systemctl is-active sc-enclave-nft.service` either way, and the docs say what it shows. They do not claim "no host firewall" if the unit is active.

**Variant A2: fresh install from the older digest.** A custom Kickstart, like tgta-pilot01's `ks_url`, installs with `--source-imgref=registry:<store>/almalinux-bootc-10.3@<older>` and `--target-imgref=<store>/almalinux-bootc-10.3:stable`. `%pre` puts the CA in the installer's `certs.d`. `%post` lays down the prep files. It uses only supported flags. The cost is a new Kickstart, a 4 GB install and a wiped pilot. This plan does not build it.

## The step order

`lab/playbooks/pilot_bootc.yml` has one tag per step. Each step asserts its digests before and after its reboot. The older and newer digest come from the newest imported bundle's `resolved.yaml`, through `pilot_images.py bootc-pair`. They are never typed in a playbook.

| # | Tag | What it does | Asserts |
|---|---|---|---|
| 1 | `prep` | Writes the five local items. Masks the timer. No reboot. It repeats cleanly: a second run changes nothing (proved live). | Each item shows in `ostree admin config-diff`. There is no `skopeo` check here, because on the lab image system trust would also pass it. |
| 2 | `switch` | `bootc switch <store>/<catalog>@<older>`, then reboot. | Before the reboot: the staged digest is the older one. The staged **commit** holds python3, sudo and sshd, read with `ostree ls --repo=/sysroot/ostree/repo <staged checksum> <path>`. The staged deployment's folder may not exist before the reboot, because ostree finishes the checkout at shutdown, so no check reads it. If the booted image has firewalld and nftables and the staged commit lacks them, the loss is allowed on the exempt host and the step prints the exemption line. Also the five local files exist and the timer is masked. After: booted digest is the older one. |
| 3 | `post` | `update-ca-trust`, now that the vendor image is booted. | Before it runs: the booted image starts with `<registry>/<catalog>` (an Ansible check over the status summary, since `check` flags are exact). After: Ansible's own `uri` call to the store works with system trust. |
| 4 | `retarget` | `bootc switch --mutate-in-place <store>/<catalog>:stable`, inside `unshare -m` with `/sysroot` remounted read-write. | The spec is `:stable`. The booted digest is unchanged. Nothing is staged. `bootc upgrade --check` reports the newer digest. |
| 5 | `upgrade` | `bootc upgrade`, then reboot. | The same staged-commit asserts as step 2, but a firewall loss always fails here, including a loss of nftables alone. A positive control: the pull pattern must match the journal since the step began (`journalctl --since @<epoch>`). After: booted is the newer digest, rollback is the older one, spec is `:stable`. |
| 6 | `rollback` | `bootc rollback`, then reboot. | Before: the journal is persistent (`journalctl --list-boots` shows more than one boot). After: booted is the older digest, rollback is the newer one. The journal since the epoch recorded with `date +%s` shows no pull. |
| 7 | `upgrade` again | The same tag as step 5. It starts from the older digest. | The same as step 5, except the pull control. The newer image sits in the rollback slot, so bootc pulls nothing, and the play skips the control and prints why. That skip is proven by tests only and has not run live. The pilot ends on `:stable`, the approved state. |

The deployment slots across the steps:

| After step | Booted | Rollback slot | Tracks |
|---|---|---|---|
| Today | `bootc/server` 8c6c8802… | `bootc/server` 42c51a5c… | `10.77.0.10:5000/bootc/server:stable` |
| 2 | vendor 32d6… | `bootc/server` 8c6c8802… | the 32d6… digest |
| 4 | vendor 32d6… | `bootc/server` 8c6c8802… | `:stable` |
| 5 | vendor 1dcb… | vendor 32d6… | `:stable` |
| 6 | vendor 32d6… | vendor 1dcb… | `:stable` |
| 7 | vendor 1dcb… | vendor 32d6… | `:stable` |

After step 5, the `bootc/server` deployment is gone. bootc keeps a booted, a rollback and a staged slot only.

### Why this proves the story

- `bootc upgrade` rereads the tag the host tracks and pulls it if its digest changed.
- A switch to a digest makes `bootc upgrade` a no-op. So "switch by digest, then upgrade" proves nothing.
- Step 4 rewrites which ref the booted deployment tracks. It pulls nothing and stages nothing. It is what Kickstart's `--target-imgref` does at install. The bootc source says the flag exists for that use, in Anaconda's `%post`.
- Step 5 then pulls what the import put on `:stable`. That is the same path a production host takes after each import.
- The import moves `:stable` to the catalog's highest version. Moving it by hand, or adding a pilot-only tag, would write to the store outside the import. That breaks "nothing inside the target writes to it".

**Later, not blocking.** When AlmaLinux ships a newer 10.3 build, a later bundle carries it and moves `:stable`. The pilot then patches with a plain `bootc upgrade`, with no retarget. It is worth recording when it happens.

**A catalog note for later.** The catalog id holds the minor release (`almalinux-bootc-10.3`). So 10.4 will be a new repository with its own `:stable`. Each host then needs one `bootc switch` at each minor release. That is a reasonable control point. It should be a stated choice.

## The checks

`lab/playbooks/pilot_bootc_checks.yml` is read-only. Tags:

| Tag | When | Checks |
|---|---|---|
| `prep` | After step 1 | The five local items are present and listed by `config-diff`. The timer is masked. |
| `switched` | After step 2 | Booted digest equals the older digest. `skopeo inspect --no-creds` of `:stable` works. Before `post`, the vendor image has no system trust for the lab CA, so only `certs.d` can make this pass. |
| `vendor` | After step 3, and again at the end | System trust: `uri` to the store with `validate_certs`. Timer masked. `sshd -T` shows password login off. If `rpm -q firewalld nftables` passes: the `sc-*` firewall zones are active and `sc-enclave-nft.service` runs. If not: the check records "no firewalld on the pilot (owner exemption, 2026-11-27)" and passes. Either way it records the state of `sc-enclave-nft.service`. `sshd` and `chronyd` are active. |
| `retargeted` | After step 4 | Spec is `:stable`, booted digest is the older one, nothing staged. |
| `upgraded` | After steps 5 and 7 | Booted is the newer digest, rollback is the older one. |
| `rolledback` | After step 6 | Booted is the older digest, rollback is the newer one. |

Every status tag reads `bootc status --format=json`, never the text form, which changes between bootc releases. Digests are compared with the ones from `resolved.yaml`, and with what `skopeo inspect --no-creds` reports for the matching store tag. The `bootc status` read and `bootc_status.py check` live in one shared task file, `tasks/bootc_expect.yml`, which both playbooks import.

The status tags assert the state after a given step. At the end state the booted digest is the newer one, so only `prep`, `vendor` and `upgraded` still hold. The other tags fail there by design, so nobody runs the checks untagged after the last upgrade.

### The host check

`lab/playbooks/tasks/host_checks.yml` asserts the booted image is `lab_registry ~ '/bootc/server:stable'`. It becomes `host_expected_image | default(lab_registry ~ '/bootc/server:stable')`. Only tgta-pilot02 sets `host_expected_image`, in `host_vars/tgta-pilot02.yml`, to the store's `:stable` reference. No other host's check changes.

The check passes only once the pilot has been retargeted, because after step 2 the booted image is named by digest. Run `isolated.yml --limit tgta-pilot02` only at the end. The change reaches main in the same pull request as the live proof, so main's `isolated.yml` never expects an image the pilot doesn't run.

## Rollback (story AC3)

`sudo bootc rollback` and a reboot return the pilot to the previous deployment. The older digest is already on disk, so nothing crosses and nothing is pulled. The proof is the booted digest, the swapped slots, and a journal with no pull since the step began. That no-pull proof has three parts, so it can't pass while proving nothing. The step records the time with `date +%s` and reads the journal with `--since @<epoch>`, which does not depend on the time zone. The pull pattern comes from real bootc journal lines captured at the first upgrade, and the `upgrade` step matches that same pattern against its own pull as a positive control. And a read-only check shows the journal is persistent, so lines from before the reboot are not lost. A second `bootc upgrade` then returns to the newer digest, using the layers already on disk.

## Recovery

**If the vendor image fails to boot:**
1. Open the pilot's console in Hyper-V. GRUB lists both deployments. Pick the older entry. No network is needed.
2. Once up, run `bootc rollback`, so the good deployment is the default.
3. Last resort: reinstall tgta-pilot02 by PXE from `bootc/server:stable`. It is already in `bootc_pxe_hosts` with `state: install`. It takes about 15 minutes and loses nothing the pilot needs. After it, `isolated.yml` expects the vendor image, so run it with `-e host_expected_image=<lab registry>/bootc/server:stable`.

There is no automatic rollback on the vendor image. The lab's health check lived in the lab image's `/usr`.

**Keeping Ansible access.** The user, password, key, host keys, network and firewall are all host-local and survive. After each reboot, `ansible.builtin.reboot` waits for SSH, and the play reads `bootc status`. If SSH fails, use the console as above.

**After step 5.** The `bootc/server` deployment is gone, so the console fallback leads to the older vendor image only. The PXE reinstall is the way back to `bootc/server`.

`ostree admin pin` could keep the `bootc/server` deployment. It is not used. A pinned entry can take the rollback slot and muddy AC3.

## Timing rules

- No changes on vet-git01 or vet-store01 during :47 to :58 or :17 to :30 UTC, or 01:40 to 02:35 UTC. The rule in [the lab page](../../as-built/05-lab-and-operations.md) bans plays and check runs, without naming hosts.
- tgta-pilot02 is not a protected host. The live steps still keep out of those windows. Each pull loads tgta-import01's Nexus, and its nightly upkeep falls in the 01:40 window.
- Start each change step at :00 to :14 or :31 to :46. A switch plus a reboot takes about 10 minutes.
- Never run while an import is loading or committing on tgta-import01, because `:stable` moves then. Run after `import-bundle` reports `imported`.
- Reads of the store are fine at any time.

## Files

| File | What it does |
|---|---|
| `lab/inventory/hosts.yml` | New group `bootc_pilots` with tgta-pilot02. It stays in `podman_pilots` too. |
| `lab/inventory/group_vars/bootc_pilots.yml` | Catalog `almalinux-bootc-10.3`, platform `linux/amd64`, the store's registry address, the `:stable` reference, `bootc_pilot_local_files` (the five files to keep), the required files, the firewall files, the no-pull pattern and the pull-control switch. It does not define `target_store_url` or `pilot_raw_repo`: the pilot is always in `podman_pilots`, which defines both. |
| `lab/inventory/host_vars/tgta-pilot02.yml` | `host_expected_image`, and `enclave_firewall_exempt: true` (the spike found no firewalld). |
| `lab/playbooks/files/pilot_images.py` | New subcommand `bootc-pair`: the oldest and newest image of one catalog on one platform, by `version`. It fails on fewer than two images, a version with no digits, or a bad digest. The catalog lookup, platform filter and digest check are shared with `image-ref`. |
| `lab/playbooks/files/bootc_status.py` | Reads `bootc status --format=json`. Prints a summary, gives the staged commit's checksum, and checks expected digests. It has no staged-folder command, because that folder may not exist before the reboot. |
| `lab/playbooks/pilot_bootc.yml` | The change play, one tag per step. |
| `lab/playbooks/tasks/bootc_pair.yml` | Reads the newest bundle's `resolved.yaml` on the pilot and sets the older and newer digest. It uses the `certs.d` CA when present, because the vendor image has no system trust for the lab CA until step 3. Shared by both playbooks. |
| `lab/playbooks/tasks/bootc_expect.yml` | Reads `bootc status --format=json` on the pilot and runs `bootc_status.py check` on the control node, for each expected value that is set. Also sets the parsed summary. Shared by both playbooks. |
| `lab/playbooks/tasks/bootc_firewall_fact.yml` | Runs `rpm -q firewalld nftables` on the running host and sets `__booted_fw`. Shared by the staged checks and the `vendor` check. |
| `lab/playbooks/tasks/bootc_staged_checks.yml` | The asserts on the staged commit (`ostree ls`), shared by `switch` and `upgrade`. It takes `__fw_loss_allowed`, true only at `switch` on an exempt host. |
| `lab/playbooks/pilot_bootc_checks.yml` | The read-only checks. |
| `lab/playbooks/tasks/host_checks.yml` | The booted-image assert reads `host_expected_image`. |
| `docs/as-built/09-pilots-and-gate-1.md` | The S3 section, with the picture and the live proof table. |
| `docs/runbooks/upgrade-an-image-mode-host.md` | The owner's two commands, `bootc upgrade` then reboot, plus rollback. |
| `cross-enclave-architecture.md` | A short PoC note under "Platform-specific handling". |

Tests live in `lab/playbooks/files/tests/`, where S1 and S2 put theirs. The vault gets the spike decision, the output of each step, and this spec and its plan.

## Trust and signatures

- **TLS, never insecure.** The S2 checks already proved TLS from this pilot. No `insecure = true` entry is needed or wanted.
- **The CA for bootc.** `/etc/containers/certs.d/10.77.0.140:5000/ca.crt`. bootc, podman and skopeo all read it.
- **No `registries.conf.d` drop-in.** Every reference is fully qualified, so short names never apply.
- **Signature policy.** bootc doesn't enforce `policy.json` unless `--enforce-container-sigpolicy` is given. The default policy accepts anything. The bundle carries no signatures. Vetting checked AlmaLinux's cosign signature on 2026-11-21. On the pilot, the guard is the digest check against `resolved.yaml`, as in S2.

## What it doesn't do

- It doesn't build or carry the lab's own `bootc/server` image (P3-F6, Option B).
- It doesn't build variant A2, the fresh Kickstart install. It is the fallback if the spike says NO-GO on the retarget.
- It doesn't check image signatures on the pilot. The vendor signs the image index (`c9cf2e86…`, `6e00fd0f…`), and the store holds only the amd64 manifests. A host check would need the index and its signature in the bundle, a `sigstoreSigned` policy entry, and `--enforce-container-sigpolicy`. That is Phase 2.
- It doesn't block other registries. A `registries.conf.d` block-list is Phase 2, as in S2.
- It doesn't turn on unattended upgrades. Ruling: timer stays masked — an unplanned upgrade and reboot of a pilot would break later proofs. The runbook says how an owner opts in.
- It doesn't keep the health check or automatic rollback. They lived in the lab image.
- It doesn't retag anything on the target, or run `skopeo copy` into the store.
- It doesn't pin the `bootc/server` deployment.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| The vendor image lacks python3, sudo or openssh-server | SSH, sudo or Ansible breaks after the switch | The spike checks every package before any change. NO-GO stops the story. |
| The vendor image lacks firewalld or nftables | The pilot has no firewalld | The owner's 2026-11-27 exemption stands. The spike found firewalld absent, `enclave_firewall_exempt: true` is set, and the checks record the exemption. The loss is allowed at `switch` only. |
| A firewall present after the switch disappears in the upgrade | The pilot loses its zones unnoticed | The `upgrade` step compares the staged commit with the booted image and always fails on a loss. |
| `sc-enclave-nft.service` still loads on the vendor image | "No host firewall" would be wrong | The `vendor` check records the unit's state, and the docs say what it shows. |
| The no-pull proof passes while proving nothing | A rollback that pulled would look clean | A positive control, an epoch `--since`, and a journal persistence check. |
| A setting came from the image, not Kickstart | It is lost after the switch | The prep step, and `config-diff` asserts. The console is the way back. |
| `bootc upgrade` runs out of memory on 1.6 GB | The upgrade is killed | The step watches for an out-of-memory kill. If it fails, raise the VM's run memory for the proof, and record it. |
| The `stable` tag moves during the proof | The pilot lands on an unexpected digest | The digests come from the bundle read at the start of each play. Never run during an import. |
| The retarget flag is refused | Step 4 fails | The spike finds it first. Variant A2 is the fallback. |
| A step runs out of order | A wrong state, such as `post` before the switch | Each step asserts what it needs before it acts. |

## Testing

- Unit tests (`unittest`, in `lab/playbooks/files/tests/`) cover `bootc-pair` and `bootc_status.py`. They run in the acquire-tools image through the story's `run-tests.sh`.
- Shape tests load the playbooks and the inventory as YAML. They check tags, and `check_mode: false` and `changed_when: false` on every read in the new files. They check that the new files hold no digest. They check that `switch` allows a firewall loss and `upgrade` does not. The digest scan covers only this story's files, because `acquire_ocp_checks.yml` pins a digest on purpose.
- The inventory and host-check tests in `lab/tests/` run through a `lab` mode of the story's `run-tests.sh`, as CI does. They also check that only tgta-pilot02 sets `host_expected_image`.
- `ansible-playbook --syntax-check` runs on both new playbooks, and on `isolated.yml`, `acquire.yml`, S1's two playbooks and S2's playbook.
- The live run on tgta-pilot02 is the proof. Its output goes to the vault as the story's screenshots, under P1-F8-S3.

## Acceptance criteria

1. **Spike recorded (story AC1).** The spike passes GO. The decision is in this spec, the as-built page and the vault's implementation notes.
2. **Switched, then upgraded (story AC2).** After prep, step 2 and step 4, `bootc upgrade --check` reports the newer digest. After step 5 and a reboot, `bootc status` shows booted `1dcb742a…` and rollback `32d6ada8…`.
3. **Rolled back (story AC3).** After `bootc rollback` and a reboot, booted is `32d6ada8…`, with no pull in the journal.
4. **Output captured (story AC4).** `bootc status` after each reboot, and each play's output, are in the vault under P1-F8-S3.
5. **Design in the vault (story AC5).** The spec and plan are copied to the vault's implementation plans.
6. **End state.** The pilot is booted on `1dcb742a…`, tracks the store's `:stable`, and the timer is masked. Either the `sc-*` zones are active, or the exemption is recorded together with the state of `sc-enclave-nft.service`.
7. **Regression.** `pilot_podman_checks.yml` passes on the vendor image. `isolated.yml --limit tgta-pilot02` passes with the new expected image.

## Docs

- `docs/as-built/09-pilots-and-gate-1.md` gets a P1-F8-S3 section: the spike decision, this picture, the live results and the limits. Its S2 line that the host "already trusts the lab CA" and its "Where the code is" table are updated, and `docs/as-built/README.md` lists the new runbook.
- `docs/runbooks/pull-an-approved-image.md` says "both are in the image". After S3, prep and `post` add the CA, so that line changes.
- `docs/runbooks/upgrade-an-image-mode-host.md`: the owner's two commands, the rollback, the console fallback, and how to opt in to the timer.
- `lab/README.md` gets a step for the plays. `cross-enclave-architecture.md` gets an as-built note under "Platform-specific handling".
- The vault's implementation notes get a P1-F8-S3 section.
