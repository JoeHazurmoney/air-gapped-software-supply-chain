---
type: Spec
description: "P1-F8-S3 design, revision 1. Superseded by the 2026-11-30 revision."
story: P1-F8-S3
issue: 175
status: superseded
created: 2026-11-27
---
> **Superseded on 2026-11-30.** Read [the revised design](2026-11-30-p1-f8-s3-bootc-upgrade-design.md) instead.

# P1-F8-S3: bootc pilot upgraded from the target registry (design)

- **Story:** P1-F8-S3, "bootc pilot upgraded from the target registry". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S3.
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:** P1-F7-S1 and P1-F7-S2 (G6); P1-F1-S8 lock and bot, P1-F6-S2 bundle (G5); P1-F0-S2 (done, #88); P1-F8-S2 (this group: registry trust and policy on tgta-pilot02). All but P1-F0-S2 are designed in batch #103 and not merged.

## Goal and why

The story: "As the target A system owner, I want my image-mode host to update with `bootc upgrade` from the local registry, so that image-mode hosts patch through the same chain."

This is the second half of Gate 1 (decision P.6). An image-mode host patches by pulling a whole new image. So the chain must carry an image the host can boot, and the host must take it from target A's registry only. Rollback matters too: a bad update must be undone on the host, without waiting for a new crossing.

The story is small. P1-F7 loads the images, and S2 already trusts the registry on this host. This story points the host at the registry once, upgrades it, and rolls it back.

## What's in and out

**In:**
- The spike decision (AC1): which image the bundle carries.
- Preparing tgta-pilot02's local `/etc`, so it keeps working on the vendor image.
- One `bootc switch` to target A's registry, then `bootc upgrade` and `bootc rollback`.
- A moving tag, `stable`, that the import station sets. P1-F7-S1 already says `stable` moves to the newest bundle's digest.
- The host check's expected image, made a variable.

**Out:**
- Building our own image (P3-F6).
- Signature checks on the target (Phase 2).
- Reinstalling the pilot (Call 2).
- Loading images (P1-F7-S2) and building bundles (P1-F6-S2).

**Anti-goals:**
- **Retagging by hand on the target** to make the upgrade happen. The new digest must arrive in a new bundle, through the chain.
- **A pull from anywhere but `10.77.0.140:5000`** once the switch is done.
- **Losing SSH or sudo** on the switch. Task 1 proves the local `/etc` holds them first.

## The design

### The spike decision (AC1): Option A

The bundle carries the vendor `almalinux-bootc-10.3` image at two digests. The catalog has carried this pair since P1-F1-S2:

| Build | Index | linux/amd64 manifest |
|---|---|---|
| `10.3-20261117` (older) | `sha256:c9cf2e86…` | `sha256:32d6ada827761b63a578291da6f2cf75e995701a445e7f064a3a4ee7441bfea7` |
| `10.3-20261121` (newer) | `sha256:6e00fd0f…` | `sha256:1dcb742af9ae2c25d5a05b5fc98b43d10b0c0f0d34c90dc179befdee803f559f` |

Why A: it needs no build in the lab, and 22 of 65 layers differ, so the upgrade is real. Option B, our derived `bootc/server`, is an internal build. It belongs to P3-F6, where the chain builds images itself.

Users, SSH keys, the lab CA and time sync must then come from the host's local `/etc`, because the vendor image has none of them. `/etc` persists across switches and upgrades by a three-way merge: what the host changed locally is kept.

### Two bundles, because the update must cross

An upgrade needs a tag that moves. The digest can't move, and a dated tag never changes. So:

1. **Bundle N** is built while target A's manifest **pins** `almalinux-bootc-10.3` at `10.3-20261117` (Call 1). The import station tags it `almalinux-bootc-10.3:stable`.
2. The pilot switches once to `10.77.0.140:5000/almalinux-bootc-10.3:stable`.
3. G5's bot then proposes moving the pin to `10.3-20261121`, because it is the newest approved build. The owner merges that MR. That is the "update arrives" moment, and it is short.
4. **Bundle N+1** crosses and imports. `stable` now names the newer digest.
5. `bootc upgrade` on the pilot finds it.

```mermaid
sequenceDiagram
  participant O as target A owner
  participant M as manifests (vet-git01)
  participant B as bundle build (G5)
  participant I as tgta-import01 (G6)
  participant P as tgta-pilot02
  O->>M: pin almalinux-bootc-10.3 at 10.3-20261117
  M->>B: lock N
  B->>I: bundle N, imported. stable = 32d6ada8
  P->>P: pilot_bootc.yml: local /etc ready
  P->>I: bootc switch .../almalinux-bootc-10.3:stable
  P->>P: reboot. booted 32d6ada8
  M-->>O: bot MR: pin to 10.3-20261121
  O->>M: merge
  M->>B: lock N+1
  B->>I: bundle N+1, imported. stable = 1dcb742a
  P->>I: bootc upgrade
  P->>P: reboot. booted 1dcb742a
  P->>P: bootc rollback, reboot. booted 32d6ada8
  P->>P: bootc rollback, reboot. booted 1dcb742a
```

### Preparing the host

`pilot_bootc.yml` makes sure every lab setting the host needs is a **local** `/etc` file, not one that came from the lab image. A file that came from the lab image and wasn't changed would be replaced by the vendor's file, or removed. Task 1 lists what matters with `ostree admin config-diff` and a file list of both images. The expected set:

| Need | Where it must live |
|---|---|
| The admin user, its SSH key, sudo | `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/var/home/labadmin/.ssh/`, `/etc/sudoers.d/` (from Kickstart, so local) |
| Static address 10.77.0.142 | `/etc/NetworkManager/system-connections/` (from Kickstart, so local) |
| Lab CA for HTTPS | `/etc/pki/ca-trust/source/anchors/target-a-lab-ca.crt`, a new name no image ships |
| Registry trust and policy | `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` and `policy.json` (S2, local) |
| Time from 10.77.0.10 | `/etc/chrony.conf`, written by this playbook if it came from the lab image |

If Task 1 finds a need the table misses, the playbook adds it, the same way. If a need can't be local, stop and report.

The playbook also checks that the vendor image has what Ansible and the checks need: `python3`, `podman`, `chrony` and `openssh-server`. It runs `rpm -q` in the older image with podman on the pilot. If one is missing, stop: the host would be unmanageable after the switch.

### The timer

`bootc-fetch-apply-updates.timer` upgrades and reboots on its own. It is masked during the proof, so the steps happen when the proof says. Afterwards it is unmasked, so the host patches itself from target A's registry like a real one (Call 3).

### The host check

`tasks/host_checks.yml` asserts the booted image is `lab_registry ~ '/bootc/server:stable'`. It becomes `host_expected_image | default(lab_registry ~ '/bootc/server:stable')`. `lab/inventory/host_vars/tgta-pilot02.yml` sets it to `10.77.0.140:5000/almalinux-bootc-10.3:stable` once the switch is done. S2's `pilot_policy_extra_scopes` becomes `[]`, so the lab registry is refused.

## Interfaces

### Offered to later stories

- `lab/playbooks/pilot_bootc.yml`: local `/etc` prep and the timer. `-e pilot_bootc_timer=masked|enabled`.
- `lab/playbooks/pilot_bootc_checks.yml`, tags `prep`, `switched`, `upgraded`, `rolledback`. Each asserts `bootc status --json`'s booted `imageDigest` and image name.
- `host_expected_image`, read by `tasks/host_checks.yml`. Set for tgta-pilot02 in `host_vars/tgta-pilot02.yml`.
- For P1-F8-S4: tgta-pilot02 booted from `10.77.0.140:5000/almalinux-bootc-10.3:stable` at `sha256:1dcb742a…`.

### Assumed from earlier stories

| From | Owner | What this story assumes |
|---|---|---|
| P1-F7-S2 | G6 | After each good import, each OCI entry's newest version in the imported lock is tagged `<product id>:stable`, by its platform `digest`. P1-F7-S2's spec now says so (settled in the batch overview). If its merged code doesn't do it, S3 adds it to the import code, with a test. |
| P1-F7-S1 | G6 | `docker-hosted` at `10.77.0.140:5000` (`target_registry`), anonymous pull with `tgt-read`. The lab CA is trusted, since the lab image carries it. Room for both bootc builds: 855 MiB each, 324 MiB of new layers. |
| P1-F1-S8 | G5 | A pinned OCI entry can name a tag (`10.3-20261117`). The bot proposes moving it to the newest approved build. The lock lists the platform digest as `digest`. |
| P1-F6-S2 | G5 | Each bundle carries the image versions its lock names, and no others. |
| P1-F8-S2 | G7 | `certs.d` and `policy.json` on tgta-pilot02, and `pilot_policy_extra_scopes`. |
| P1-F0-S2 | done | tgta-pilot02, installed by Kickstart from `bootc/server:stable`, 2 GB RAM, 40 GB disk. |
| P1-F0-S3 | G1 | `lab_host_mode: image` for tgta-pilot02, and `host_checks.yml`'s image tasks under `when: lab_host_mode == 'image'`. |

## Acceptance criteria

1. **Spike recorded (story AC1):** Option A is written in this spec, the as-built page, and the implementation notes, with why.
2. **Ready to switch:** `pilot_bootc_checks.yml --tags prep` passes. Every need in the table is a local `/etc` file, and the older image has `python3`, `podman`, `chrony` and `openssh-server`.
3. **Switched (story AC2, part 1):** after one `sudo bootc switch 10.77.0.140:5000/almalinux-bootc-10.3:stable` and a reboot, `--tags switched` passes: booted digest `sha256:32d6ada8…`. SSH, sudo and time still work. `isolated.yml` passes with the new expected image.
4. **Upgraded (story AC2, part 2):** after bundle N+1 imports, `sudo bootc upgrade` and a reboot, `--tags upgraded` passes: booted `sha256:1dcb742a…`, rollback slot `sha256:32d6ada8…`.
5. **Rolled back (story AC3):** `sudo bootc rollback` and a reboot give booted `sha256:32d6ada8…`, with no registry call. `--tags rolledback` passes. A second rollback returns to the newer digest.
6. **Only the target registry:** after the switch, `pilot_policy_extra_scopes` is `[]`, and a pull from `10.77.0.10:5000` is refused.
7. **Screenshots (story AC4)** and **design in Obsidian (story AC5)**, as in the live proof.

## The live proof

From `~/p1-f8-s3-lab` on the PXE VM. Each reboot takes about two minutes. Not between 01:40 and 02:20 UTC.

1. `pilot_bootc.yml -e pilot_bootc_timer=masked`, then `--tags prep`.
2. On the pilot: `sudo bootc switch 10.77.0.140:5000/almalinux-bootc-10.3:stable`, then `sudo systemctl reboot`.
3. `--tags switched`, then `isolated.yml --limit tgta-pilot02`.
4. The owner merges the bot's MR that moves the pin. Bundle N+1 is built, crossed and imported (G5, G6).
5. `sudo bootc upgrade`, then reboot. `--tags upgraded`.
6. `sudo bootc rollback`, then reboot. `--tags rolledback`. Then `bootc rollback` and reboot again.
7. `pilot_bootc.yml -e pilot_bootc_timer=enabled`.

**Shown:** `bootc status` after each reboot, with the image name and digest.

**Screenshots:** three text captures of `bootc status`: after the switch, the upgrade, and the rollback. Nothing in them is secret.

## Cost in the lab

- **Disk:** tgta-pilot02 holds two deployments; ostree shares files. About 1.7 GB new on the 40 GB disk. The store holds both builds, about 1.2 GB.
- **Memory:** `bootc upgrade` on 2 GB is the risk. Task 1 measures a `bootc upgrade --check`, and the proof watches for an OOM kill.
- **Time:** about 45 minutes of live work, plus bundle N+1's build and crossing.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| A lab setting came from the image, not Kickstart | SSH, sudo or the address is lost after the switch | Task 1's config-diff and file list. The console in Hyper-V is the way back: `bootc rollback` from it. |
| The vendor image lacks python3 | Ansible can't manage the host | The `prep` check runs `rpm -q` in the image before the switch. |
| The vendor image lacks firewalld | P1-F0-S4 adds firewalld to the lab's server image only, so the pilot loses its host firewall after the switch | Joe (2026-11-27): exempt the pilot. Task 1 records whether the vendor image has firewalld, but doesn't stop. The build sets `enclave_firewall_exempt: true` in `lab/inventory/host_vars/tgta-pilot02.yml`, so P1-F0-S4's playbook and checks skip it and name it. Target A stays walled by the firewalls on its other hosts. This is a known lab limit, written in the as-built page. |
| 2 GB is too little to pull and stage an 855 MiB image | The upgrade fails or is OOM-killed | Measure first. If short, raise the pilot to 3 GB for the proof, and record it in P.17. |
| G6's merged code lacks `stable` | No tag moves; `bootc upgrade` finds nothing | P1-F7-S2 designs it. If its code lacks it anyway, S3 adds it, with a test (Interfaces). |
| The bot's MR is merged before the pilot switched | The switch lands on the newer build, so there is no upgrade | The live proof's order. The owner merges only at step 4. |

## Calls for Joe

1. **How the newer build arrives: two bundles.**
   - A, recommended: target A's manifest pins `almalinux-bootc-10.3` at `10.3-20261117` before bundle N. The bot's MR moves it; its merge makes bundle N+1. This is how a real update would arrive, so it tests the chain.
   - B: one bundle with both builds, and `stable` set to the older by hand, then moved. That is retagging on the target, which goes around the chain.
   - Why A. **It changes target A's manifest before the first bundle.** S1, S2 and S5 then use bundle N. If B, the anti-goal falls, and G6 needs a manual tag command.
2. **Switch, don't reinstall.** AC1 says the pilot is "installed from the older one".
   - A, recommended: keep the P1-F0-S2 install, and `bootc switch` to the older build once. AC2 already names one switch.
   - B: reinstall tgta-pilot02 by Kickstart from the target registry. That needs the PXE VM to reach target A, which breaks enclave separation (P1-F0-S4).
   - Why A: it keeps the enclave closed. If B, the Kickstart needs a new source and an exception.
3. **The update timer after the proof.**
   - A, recommended: unmask it. The host then patches itself from target A's registry, with an automatic reboot, as production would.
   - B: leave it masked. Patching is then a person's job, like S1's.
   - Why A: image mode's value is hands-off patching. If B, the runbook gains `bootc upgrade` as a step.

## Claude's calls

- Option A, because it needs no build and the layers really differ.
- The CA goes in a new file name, because a file from the lab image would be removed by the switch.
- The timer is masked during the proof, so reboots happen only when the proof says.
- `host_expected_image` with the old value as its default, so no other host's check changes.
- Follow G6's `stable` tag, not a new one, so the target has one moving tag.
- Rollback is proven twice (back, then forward), so the host ends on the newer build.
