# P1-F0-S3: the package-mode pilot host (design)

- **Story:** P1-F0-S3 Package-mode pilot host, [P1-F0 in the vault](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F0%20Lab%20enclaves%20and%20transfer%20media.md)
- **Issue:** [#105](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/105)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F0-S2 target A hosts (done, PR #92, `44fd3e1`); #91 (the install disk by SCSI slot, `os_disk_slot0`); P1-F1-S2 (the nginx advisory pair); #46 (the closure checker). bootc-airgap at pin `eb78bdd` (`lab/fetch-roles.sh`), with no change and no pin move.

## Goal and why

The program's RHEL fleet patches with dnf today. Image-mode pilots prove the new way, but Gate 1 must also prove the way most hosts patch now. This story builds that host: tgta-pilot01, a plain AlmaLinux package install in target A.

It has no network path to any repo. Its vendor repo files stay on disk but are switched off. One package sits at the *old* build of the advisory pair, so P1-F8-S1 (G7) can patch it from target A's store.

Joe was bitten by missing dependencies in production. So this story also measures the gap early. It reads the pilot's real package list and runs the closure checker against it. That shows, before P1-F8-S1 starts, what the catalog lacks for a package-mode host.

## In, out and anti-goals

**In:**
- The spike decision (AC1), recorded.
- A small, fixed install repo on the PXE VM, built once, used once, then removed.
- A package-mode Kickstart for tgta-pilot01, served through bootc_pxe's per-host `ks_url`.
- The host itself: preset, PXE entry, inventory, power order, health check.
- Checks that branch on the host's mode, so `isolated.yml` passes for it.
- A one-off closure report against the pilot's real package list.

**Out (later stories):**
- Pointing dnf at target A's store, trusting keys, and patching: P1-F8-S1 (G7).
- Firewall zones: P1-F0-S4. This story installs `firewalld` so S4 can use it.
- STIG hardening of a package host: bootc-airgap's rpm01 already shows it.

**Anti-goals:**
- **No internet path to the pilot, even during the install.** A proxy or a pass-through mirror would be one. The install repo is a fixed copy on the PXE VM.
- **The install repo must not become a side door.** It is deleted once the pilot is up. Later packages reach the pilot only through the chain.
- **No change to bootc-airgap.** Its role already supports a per-host Kickstart.

## The design

### Spike answer (AC1): a Kickstart package install

bootc_pxe at `eb78bdd` takes a per-host `ks_url`. For such a host it renders no Kickstart. Its GRUB entry points `inst.ks` at the URL given, with the same installer kernel and stage2. bootc-airgap already uses this for `bootc-lab-rpm01` (`lab/playbooks/lab_rpm_host.yml`, `lab/files/rpm-stig.ks.j2`).

So the answer is a Kickstart package install. The cloud image path is not needed. It would also need a second disk image format and cloud-init data, which the PXE path avoids.

### The picture

```mermaid
flowchart LR
  subgraph NET["Internet (PXE VM uplink, build time only)"]
    ALMA["repo.almalinux.org<br/>10.3 BaseOS + AppStream"]
  end
  subgraph PXE["bootc-lab-pxe 10.77.0.10"]
    B["pilot-install-repo.sh build<br/>throwaway container"]
    R["/var/www/bootc/supply-chain/<br/>pilot01-install/ (fixed repo)"]
    KS["/var/www/bootc/supply-chain/<br/>tgta-pilot01.ks"]
    G["bootc_pxe GRUB entry<br/>inst.ks = ks_url"]
  end
  subgraph TA["Target A, no uplink"]
    P1["tgta-pilot01 .141<br/>AlmaLinux 10.3, package mode<br/>vendor repos disabled<br/>nginx at the OLD build"]
  end
  ALMA -->|"dnf download, signatures checked"| B --> R
  G -->|"PXE boot"| P1
  KS --> P1
  R -->|"install only, then deleted"| P1
```

```mermaid
sequenceDiagram
  participant T as Joe or Claude (PXE VM)
  participant R as Install repo
  participant P as tgta-pilot01
  T->>R: build: resolve, check signatures, createrepo, dry-run closure
  T->>P: New-SupplyChainVm.ps1 -Name tgta-pilot01 (installs at 4 GB)
  P->>R: Kickstart install from the repo
  T->>P: -ApplyRunMemory (2 GB), isolated.yml, package checks
  T->>R: remove (repo and Kickstart gone, 404)
  T->>P: fetch the rpmdb, run the closure report
```

### 1. Base release: AlmaLinux 10.3

The pilot installs 10.3 packages, though the installer is the 10.2 boot ISO. The closure checker's baselines are the 10.3 bootc images. The advisory pair is in 10.3 AppStream. A 10.3 pilot keeps all three in step. *(Claude's call.)*

### 2. The install repo

`lab/tools/pilot-install-repo.sh` runs on the PXE VM with two verbs, `build` and `remove`.

`build` runs one throwaway container from the pinned acquire-tools image (AlmaLinux 10.3, dnf). Inside it:
1. A repo file names the two 10.3 trees on repo.almalinux.org, with `gpgcheck=1` and the AlmaLinux 10 key from the image.
2. `dnf --installroot <empty> --releasever 10.3 --setopt=install_weak_deps=False install --downloadonly` fetches the closure of the package list (below) into a scratch folder.
3. `rpmkeys --checksig` checks every file. One bad file fails the build.
4. `dnf install createrepo_c` (in the throwaway container only), then `createrepo_c -g <BaseOS comps>`.
5. **Dry-run closure:** `dnf --installroot <second empty root> --repofrompath pilot,file:///out --repo pilot install --assumeno <list>`. It must resolve with that repo alone.

The script then prints the repo's size, copies it to `/var/www/bootc/supply-chain/pilot01-install/` and runs `restorecon -R`. A `:Z` mount would give the files a label httpd can't read, so the copy is made from scratch.

**The package list** (`lab/files/pilot01-packages.txt`, one name per line): `@core`, `kernel`, `shim-x64`, `grub2-efi-x64`, `efibootmgr`, `xfsprogs`, `dosfstools`, `chrony`, `NetworkManager`, `firewalld`, `gnupg2`, `hyperv-daemons`, `glibc-langpack-en`, and `nginx-1.26.3-16.el10_3.1.alma.3`. The last one pins the *old* build, so `nginx-core` and `nginx-filesystem` resolve to the same build.

`remove` deletes the repo folder and the Kickstart, then checks that both URLs return 404.

### 3. The Kickstart

`lab/playbooks/package_pilot_media.yml` runs on `pxe_servers`. It renders `lab/playbooks/templates/tgta-pilot01.ks.j2` to `/var/www/bootc/supply-chain/tgta-pilot01.ks`. It validates it with `ksvalidator -v RHEL10`, as `lab_rpm_host.yml` does. It follows rpm01's Kickstart, with these changes:
- `url --url=http://10.77.0.10/bootc/supply-chain/pilot01-install/`. One repo, no AppStream line.
- `ignoredisk --only-use=disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:0` (slot 0, as #91 fixed). Plain partitions: `reqpart --add-boot`, then `/` as xfs, grown.
- `network --bootproto=dhcp --hostname=tgta-pilot01`. No gateway comes from DHCP, so none is set.
- `timesource --ntp-server=10.77.0.10`, the admin user and its SSH keys from the `bootc_pxe_admin_*` vars.
- `%packages --exclude-weakdeps` with the same list as the repo.
- `firewall --enabled --service=ssh`, as a fresh RHEL install has. S4 replaces it with its zones.
- `%addon com_redhat_kdump --disable`. kdump would add a package and 256 MB of reserved RAM.
- `%post`: set `enabled=0` in every `/etc/yum.repos.d/*.repo`; `systemctl disable dnf-makecache.timer`. The files stay, so an `almalinux-repos` update keeps the edit (`%config(noreplace)`).

### 4. The host

| Item | Value |
|---|---|
| Name, IP, MAC | tgta-pilot01, 10.77.0.141, `02:00:77:00:00:8d` (preset `02007700008D`) |
| Memory | 2 GB run, installs at 4 GB (`-InstallMemoryGB` default, S2) |
| Disks | 40 GB OS disk, no data disk, no uplink |
| PXE entry | `pxe_servers.yml`: profile `server`, `disk: *os_disk`, state `install`, plus `ks_url: http://{{ lab_pxe_ip }}/bootc/supply-chain/tgta-pilot01.ks` |
| Inventory | `target_a` (so `isolated.yml` covers it), and a new group `package_mode` under `supply_chain` |
| Power | `$LabVms` row between tgta-import01 and tgta-pilot02, stop timeout 300 s |

### 5. Checks that know the host's mode

`group_vars/all.yml` gets `lab_host_mode: image`. `group_vars/package_mode.yml` sets `lab_host_mode: package`. It also holds `pilot_advisory_old` (the three old NEVRAs) and `pilot_allowed_repos: []`.

In `tasks/host_checks.yml`, the booted-image and podman tasks get `when: lab_host_mode == 'image'`. A new `tasks/package_host_checks.yml` runs for package hosts. It asserts:
1. `/run/ostree-booted` does not exist.
2. `almalinux-release` is 10.3.
3. `rpm -q rpm` works.
4. `dnf repolist --enabled` lists only repos in `pilot_allowed_repos` (none today).
5. At least one disabled vendor repo file exists.
6. `rpm -q nginx nginx-core nginx-filesystem` equals `pilot_advisory_old`.
7. `dnf-makecache.timer` is disabled.
8. `gnupg2` is installed, and `firewall-cmd --state` says `running`.

`lab_health.yml` skips its two bootc reads when `lab_host_mode == 'package'`, and prints `package mode` in their place.

### 6. The closure report (one-off)

`lab/tools/pilot-closure.sh` runs on the PXE VM:
1. Ansible fetches `/usr/lib/sysimage/rpm` from the pilot as a tarball, and the sorted `rpm -qa`.
2. A scratch copy of `catalog/` names one baseline, `host/tgta-pilot01:installed@sha256:<sha256 of the sorted rpm -qa>`.
3. `catalog/sizing/measure.py --rpm-only` runs in the acquire-tools container, with `SIZING_BASELINE_ROOTS` and `SIZING_BASELINE_IMAGES` pointing at the pilot's rpmdb.
4. `check_closure.py --catalog --measured --candidates` runs on the scratch copy.

The output goes to the implementation notes. Each `CLOSURE_MISSING` line is a package the catalog lacks for this host. Fixes go in a follow-up catalog issue, never by hand on the pilot. Nothing in `catalog/` changes in this story.

## Interfaces

**Offers:**
| What | Exact form | Used by |
|---|---|---|
| The host | `tgta-pilot01`, 10.77.0.141, groups `target_a` and `package_mode` | P1-F8-S1, P1-F8-S4 (G7); P1-F0-S4 (G1) |
| Host mode | `lab_host_mode: image \| package` | any check playbook |
| Old advisory build | `pilot_advisory_old: [nginx-2:1.26.3-16.el10_3.1.alma.3.x86_64, nginx-core-..., nginx-filesystem-...]` (noarch for filesystem) in `group_vars/package_mode.yml` | P1-F8-S1 (G7) |
| Allowed repos | `pilot_allowed_repos` (default `[]`). G7 sets it to target A's four repo ids. | P1-F8-S1 (G7) |
| Vendor repos | files kept in `/etc/yum.repos.d/`, all `enabled=0` | P1-F8-S1 (G7) |
| Installed | `gnupg2`; `firewalld` running in `public` (SSH only); `chrony` pointed at 10.77.0.10 | G7; S4 |
| Package checks | `lab/playbooks/tasks/package_host_checks.yml` | `isolated.yml` |
| Closure report | `lab/tools/pilot-closure.sh` and its output in the implementation notes | P1-F8-S1 (G7), a catalog follow-up |

**Assumes:**
- P1-F0-S2 (done): the `target_a` group, `isolated.yml`, the install-memory switch, `test_lab_hosts.py`.
- #91 (done): `os_disk_slot0` anchor in `pxe_servers.yml`.
- bootc-airgap `eb78bdd`: per-host `ks_url` and the web root `/var/www/bootc` served at `/bootc`.
- P1-F1-S2: the advisory pair is ALSA-2026:100744, both builds in 10.3 AppStream.
- #46: `measure.py` and `check_closure.py` with the env vars named above.
- G7 (P1-F8-S1): the pilot gets no lab CA from this story. G7's playbook adds it.

## Acceptance criteria

1. **Spike (story AC1):** the implementation notes record "Kickstart via bootc_pxe `ks_url`" as decision F0S3.1, with the reason.
2. **Repo build:** `pilot-install-repo.sh build` ends with every signature OK, the dry-run resolving from the repo alone, and the size printed.
3. **Host (story AC2):** tgta-pilot01 installs by PXE at 10.77.0.141 and runs at 2 GB with no uplink. `isolated.yml` passes for it (one NIC, no default route, quay.io and 1.1.1.1:443 unreachable).
4. **Repos (story AC3):** `package_host_checks.yml` passes checks 3, 4, 5 and 7. `dnf repolist` shows no enabled repo, and `rpm -q` works.
5. **Old build (story AC4):** check 6 passes. `rpm -q nginx` prints the `.el10_3.1.alma.3` build.
6. **Mode switch:** `isolated.yml` and `lab_health.yml` pass for all eight lab hosts, with `changed=0` on a second run.
7. **No side door:** after `remove`, both URLs under `/bootc/supply-chain/` return 404.
8. **Consistency:** `test_lab_hosts.py` passes with tgta-pilot01 in every list. The Pester tests pass.
9. **Closure report:** the report ran, and its result (gaps or none) is in the implementation notes and the PR body.
10. **Screenshots (story AC5)** and **design and plan in Obsidian (story AC6)**, as the story says.

## Live proof

1. Free RAM on Windows is at least 8 GB (4 GB install, plus 3 GB for Windows, plus 1 GB margin).
2. On the PXE VM: `lab/tools/pilot-install-repo.sh build`. Show the signature count and the dry-run line.
3. `lab/run-tools.sh ansible-playbook lab/playbooks/package_pilot_media.yml`, then `pxe_hosts.yml` to render GRUB.
4. On Windows: `New-SupplyChainVm.ps1 -Name tgta-pilot01`. Wait for SSH, then `-ApplyRunMemory`.
5. `isolated.yml --limit tgta-pilot01`, then the whole `isolated.yml` and `lab_health.yml`.
6. `pilot-install-repo.sh remove`. Show the two 404s.
7. `lab/tools/pilot-closure.sh`. Save the summary.

**Screenshots** (`lab/tools/screenshots/`, then the vault's Screenshots page under P1-F0-S3):
- The pilot's console, or an SSH session, showing `dnf repolist` (empty) and `rpm -q nginx` (old build).
- The `isolated.yml` recap for all target A hosts.
- No secrets: the Kickstart is not shown, because it holds the admin password hash.

## Cost in the lab

| Item | Cost |
|---|---|
| PXE disk | About 0.7 to 1.2 GB for the repo while it exists, freed by `remove`. The build prints the real size first. |
| Windows disk | 40 GB dynamic OS disk, about 3 GB used |
| RAM | 4 GB during the install, then 2 GB. About 9 GB stays free after S3. |
| Time | Build about 10 minutes, install about 15, checks 5 |

## Risks

| Risk | Effect | Answer |
|---|---|---|
| The 10.2 installer can't install 10.3 packages | Install fails | rpm01 proved the path with 10.2. A minor-release step is normally fine. Fallback: a 10.3 boot ISO for this host's GRUB entry only (Call 2). |
| Anaconda adds a package the repo lacks | Install stops at "missing package" | The list names Anaconda's usual adds. The console names the missing one; add it to the list and rebuild. |
| The old nginx build leaves repo.almalinux.org | The build can't fetch it | It moves to vault.almalinux.org when 10.4 ships (lesson I1.1). The repo file lists both. |
| A package host breaks a check written for bootc | Checks fail | The mode switch, and AC6 on all eight hosts |
| The pilot's base lacks packages the bootc baseline has | P1-F8-S1's install fails | The closure report finds them now (AC9) |
| The install repo stays and someone uses it | A path around the chain | `remove` and AC7. It is also written in `lab/README.md`. |

## Calls for Joe

1. **Make the pilot a permanent closure baseline?**
   - Options: (a) a one-off report now, with a follow-up story seed; (b) add the pilot's package list to `candidates.yaml` as a third baseline now.
   - **Recommendation: (a).** A baseline today is a pair of image digests. A host's package list is a new kind of baseline. That changes the checker and CI, which is more than this story's size.
   - If (b): the plan gains a catalog task, and every catalog MR checks the pilot too.
2. **Installer for a 10.3 package set.**
   - Options: (a) the 10.2 boot ISO bootc_pxe already serves; (b) add a 10.3 boot ISO for this host only.
   - **Recommendation: (a).** No bootc-airgap change, no new 1 GB ISO. The live install proves it. (b) is the fallback if it fails.
   - If (b) from the start: a bootc-airgap PR adds a per-host installer, then a pin move.
3. **Pilot base release.**
   - Options: (a) 10.3, the closure baseline's release; (b) 10.2, the release every other lab host runs.
   - **Recommendation: (a).** The advisory pair and the baseline are both 10.3. A 10.2 pilot would need a big jump to reach them.
   - If (b): the old nginx is not in 10.2, so P1-F1-S2's pair no longer fits. A new pair is needed.

## Claude's calls

- **A fixed repo, not the full DVD:** the DVD is about 10 GB and may not hold the old nginx build.
- **Delete the repo and the Kickstart after the install:** the repo is a path around the chain, and the Kickstart holds the password hash.
- **No podman on the pilot:** the story is about dnf. G7's container pilot is a different host.
- **No lab CA from this story:** trust is G7's step, with its keys.
- **firewalld on, SSH only:** that is a fresh RHEL install's default. Nothing else listens on the pilot yet, and S4 owns the zones.
- **The vendor files are switched off, not deleted:** a deleted `%config(noreplace)` file comes back on update, enabled.
- **kdump off:** it would take 256 MB of a 2 GB host.
- **The closure wrapper lives in `lab/tools/`:** catalog content is seeded to GitLab, and this is a lab measurement.
- **A `package_mode` group beside `target_a`:** later package hosts (target B) join it and get the same checks.
