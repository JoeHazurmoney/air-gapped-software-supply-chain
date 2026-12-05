---
type: Plan
description: "Feature P1-F0: DMZ, vetting and target hosts in Hyper-V, enclave separation with a single DMZ-to-intake flow, and one-way transfer media to targets."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-28
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-25T10:00:00-07:00}
---
# P1-F0 Lab enclaves and transfer media

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F0`.

- **Goal:** the three kinds of zone from the design exist as separate hosts: a DMZ, a vetting enclave and target A.
  - The DMZ is logically isolated. Its **only** path into the vetting enclave is a push to the quarantine intake (plan P.9).
  - Targets are reached only by one-way media.
- **Design reference:** `cross-enclave-architecture.md`, "Architecture overview" and data plane stages 2 and 7. Principle 6.
- **Depends on:** the bootc-airgap provisioning VM, with roles pinned in `lab/fetch-roles.sh`.

## Stories

### P1-F0-S0 acquire01, the DMZ acquire host
- **Status:** done (2026-11-21). **Issue:** none, because it was built before issue tracking. PR [#1](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/1).
- **Story:** As the supply chain team, I want a DMZ host provisioned from code with a container runtime and internet egress, so that vendor tools can run there and the host can be rebuilt at will.
- **Acceptance criteria:**
  1. A blank VM with a registered MAC PXE-installs `bootc/server:stable` with no keyboard input.
  2. Hostname `acquire01`; admin SSH key installed.
  3. podman works rootless.
  4. The default route goes through the uplink NIC, and a vendor registry answers.
  5. `lab/playbooks/acquire.yml` passes, and a second run changes nothing.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Nothing on screen; the check output is the record.)*
- **Record:** [[architecture-software-supply-chain/implementation-notes#Step 1 acquire01, the DMZ acquire host (2026-11-21)]]

### P1-F0-S1 Vetting enclave hosts
- **Status:** done (2026-11-21): PR [#11](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/11), merged, proven in the lab. **Issue:** [#10](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/10).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S1 Vetting enclave hosts (2026-11-21)]]
- **Added:** the check also connects to `1.1.1.1:443` directly, so it proves there's no route, not just no DNS. vet-store01's data disk is formatted and mounted at `/var/lib/blobstore` on Day-1.
- **Story:** As the supply chain team, I want the vetting enclave's hosts (vet-git01 for GitLab, vet-store01 for Nexus) provisioned from code with no internet path, so that vetting runs somewhere the internet can't reach.
- **Acceptance criteria:**
  1. Both hosts are added to `bootc_pxe_hosts` and the inventory: vet-git01 at 10.77.0.130 (6 GB RAM), vet-store01 at 10.77.0.131 (4 GB RAM, with a data disk for the blob store). The MAC scheme is unchanged.
  2. `New-SupplyChainVm.ps1` creates them with the lab NIC only, so no uplink exists.
  3. A check playbook passes: hostname, booted image, rootless podman, **no default route**, and `https://quay.io/v2/` is unreachable.
  4. Re-running the check changes nothing.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Nothing on screen; the check output is the record.)*

### P1-F0-S2 Target A hosts: import station and bootc pilot
- **Status:** done (2026-11-26): built and checked live, [PR #92](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/92) merged (`44fd3e1`). The data disk is named by its SCSI slot since `da9ede1`; the installer still picks its disk by `sda`, which is issue [#91](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/91). Design approved by Joe, with two diagrams added at Joe's request: `docs/superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md` and `docs/superpowers/plans/2026-11-26-p1-f0-s2-target-a-hosts.md` on branch `88-p1-f0-s2-target-a-hosts` (worktree `asc-88-p1-f0-s2-target-a-hosts`). Its calls to check first are at the end of the design; the main one: the pilot installs at 4 GB and runs at 2 GB, because a network install needs about 3 GiB (this also applies to any acquire01 rebuild). **Issue:** [#88](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/88).
- **Story:** As a target system owner, I want an import station and an image-mode pilot host in their own enclave, so that bundles can be imported and consumed with no network path to the rest of the chain.
- **Acceptance criteria:**
  1. tgta-import01 at 10.77.0.140 (5 GB RAM, plus a data disk; raised from 4 GB by P.17 because it runs target A's Nexus) and tgta-pilot02 at 10.77.0.142 (2 GB RAM) are PXE-installed from `bootc/server:stable`, with no uplink.
  2. The check playbook passes (the same checks as S1).
  3. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  4. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Notes:** the image that tgta-pilot02 later upgrades *to* is decided in P1-F8-S3.

### P1-F0-S3 Package-mode pilot host
- **Status:** done (2026-11-27): built and checked live on the lab, `lab_health.yml` green on seven hosts; [PR #112](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/112) merged 2026-11-28. Catalog gaps: [#111](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/111). The install repo and Kickstart are removed. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S3 Package-mode pilot host (2026-11-27)]]. **Issue:** [#105](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/105).
- **Story:** As a target system owner, I want a package-mode AlmaLinux pilot host that patches with dnf, so that the lab proves the way the program's RHEL fleet patches today.
- **Acceptance criteria:**
  1. **Spike, recorded as a decision:** install by a Kickstart package install, if `bootc_pxe` can be given a non-`ostreecontainer` Kickstart; otherwise use the AlmaLinux cloud image with cloud-init, the pattern bootc-airgap uses for its provisioning VM.
  2. tgta-pilot01 at 10.77.0.141 (2 GB RAM), with no uplink.
  3. `dnf repolist` shows **no** enabled repos (the vendor mirrors are disabled), and `rpm -q` works.
  4. One package is installed at the *older* version of the advisory pair (see P1-F1-S2), so that P1-F8-S1 can patch it.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F0-S4 Enclave separation and the DMZ intake flow
- **Status:** done; [PR #121](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/121) merged 2026-11-28, after a live proof the same day. Firewalld zones and a second nftables table (`sc_enclave`, for podman's published ports) are on all 7 hosts. From acquire01, vet-store01 answers on 8443 only and vet-git01 on nothing. `enclave_checks.yml`, the off switch and a reboot passed, and one acquire drop crossed, loaded and was vetted. Left: the 2026-11-29 nightly. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S4 Enclave firewall zones (2026-11-28)]]. **Issue:** [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108).
- **From P1-F3-S1 (2026-11-22):** the intake port is **8443** (`caddy-intake`); `caddy-nexus` (443, 5002, 5003) already refuses DMZ addresses with 403, but by source IP only. Measured from a DMZ job container: .10 22, 80, 5000; .121 22, 80, 443, 2222; **.130 22, 80, 443, 2222**; .131 22, 443, 5002, 5003, 8443. Also test: vet-store01 has `net.ipv4.ip_forward = 1` and the `nexus` podman network is 10.89.0.0/24, so check that acquire01 can't route to it through 10.77.0.131. `lab/playbooks/intake_reach_checks.yml` prints the port table and can become this story's assertion.
- **Story:** As a security officer, I want the DMZ logically isolated, with exactly one allowed flow into the vetting enclave (a push to the quarantine intake), so that an attacker in the DMZ can add untrusted content to quarantine and do nothing else.
- **Acceptance criteria:**
  1. firewalld zones are applied by Ansible to every supply-chain host. Each host accepts traffic from its own enclave range and from 10.77.0.10 (management) only, with one exception:
     - vet-store01 also accepts TCP to the **intake port only** (Nexus HTTPS), from **acquire01 only** (10.77.0.120).
     - dmz-git01 (10.77.0.121) accepts HTTPS from acquire01 (the runner polling for jobs) and management only (P.12).
  2. Denied connections from the DMZ range are logged (firewalld `LogDenied` or a rich rule with a log prefix).
  3. Tests in a playbook, run from each zone:
     - from acquire01:
       - the intake port on vet-store01 answers;
       - every other port on vet-store01 is refused;
       - vet-git01 is refused on every port;
       - target hosts are refused on every port;
       - the refusals appear in the log;
     - from dmz-git01: every vetting host is refused on every port;
     - from the vetting hosts: nothing reaches acquire01 or dmz-git01. The vetting enclave never initiates a connection to the DMZ;
     - vetting cannot reach target A, and target A cannot reach vetting or the DMZ;
     - management SSH still works everywhere.
  4. The rule set is written down as **the firewall policy for the DMZ-to-vetting firewall**: allow acquire01 → vet-store01 intake port, HTTPS, opened from the DMZ; deny and log everything else; nothing from vetting to the DMZ. The lab enforces it with network configuration (host firewalld on one switch). A real implementation enforces the same policy on a firewall appliance (plan P.11).
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F0-S6 Lab power-down and bring-up
- **Status:** done (2026-11-23), merged in [PR #39](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/39). A full cycle with a real Windows restart (AC5) kept all data and passed every check. bootc-airgap PR #7 (dnsmasq on a cold boot) is merged and applied. **Issue:** [#34](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/34). Branch `p1-f0-s6-lab-power`.
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S6 Lab power-down and bring-up (2026-11-23)]]
- **Story:** As the lab owner, I want to shut the whole home lab down cleanly and bring it all back up cleanly, so that the Windows PC doesn't have to run 24/7 and nothing breaks or loses data across a power cycle.
- **Acceptance criteria:** in the issue. In short:
  - `Stop-Lab.ps1` stops the VMs in order, PXE VM last, with graceful guest shutdowns and never a saved state.
  - `Start-Lab.ps1` starts the PXE VM first, because the lab hosts get their addresses from its DHCP, and waits until it's ready.
  - A read-only `lab_health.yml` checks everything after bring-up.
  - The Hyper-V start and stop actions are set deliberately.
  - A full cycle with a Windows restart passes all checks.
  - **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
- **Decided 2026-11-22 (Joe):** no automatic start. The five lab VMs are set to `AutomaticStartAction = Nothing` (applied on 2026-11-22); the stop action stays `ShutDown`. Joe powers the lab on with the steps in [[architecture-software-supply-chain/Lab shutdown and startup]], or later with `Start-Lab.ps1`. AC4 is settled.

### P1-F0-S7 Spike: finish Phase 1 within the lab's compute
- **Status:** done (2026-11-26): applied on the lab, `lab_health.yml` green; [PR #84](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/84) merged (`a47a663`). The intake and vetting peaks move to S9's BaseOS proof. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S7 Spike: Phase 1 within the lab's compute (2026-11-26)]]. **Issue:** [#77](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/77). **Order:** after [[architecture-software-supply-chain/plan/features/PC-F1 PoC close-out#PC-F1-S0 As-built design catalog through quarantine|PC-F1-S0]] (the as-built design), and before P1-F0-S2 and S3.
- **Measured 2026-11-26, 01:08 UTC, at rest (Hyper-V memory demand):** acquire01 1.0 of 4 GB, PXE 2.7 of 8, dmz-git01 5.6 of 6, vet-git01 5.8 of 6, vet-store01 3.7 of 6. Windows itself holds about 20 GB beyond the VMs; 11.3 GB was free. A once-a-minute sample runs through the nightly, the intake and the vetting run (to about 03:06 UTC).
- **Decided 2026-11-26 (Joe):** keep target A as designed (its own Nexus, three VMs) if shrinking the over-sized VMs makes room. If it gets too tight during implementation, reassess then.
- **First sample, 2026-11-26 01:08 to 03:05 UTC (once a minute, Hyper-V, host side):** nothing moved. Peaks: acquire01 1.19 GB, PXE 3.28, dmz-git01 5.84, vet-git01 6.08, vet-store01 3.87. Host free stayed 10.8 to 11.5 GB. **It didn't measure load:** nightly 199 took 46 seconds in all, because S8 sends only what changed. Past full runs took 4 to 6.5 minutes.
- **Hyper-V's "demand" overstates use** on these fixed-memory guests: it counts much of the page cache. In-guest `free -m` at 03:07 UTC, used / available (MB): acquire01 599 / 3,052; PXE 1,464 / 6,470; dmz-git01 3,430 / 2,232; vet-git01 3,599 / 2,062; vet-store01 2,619 / 3,043. No VM has swap. Use in-guest numbers from here on.
- **Under load, 2026-11-26 03:30 to 03:36 UTC (Joe's go-ahead):** the `acquire checks (no upload)` schedule ran pipeline 200 (`DROP_PUSH=false`: it acquires everything, OpenShift included, and sends nothing). Green in 292 s; acquire-ocp took 92 s, acquire-rpm 81 s, acquire-oci 70 s. An in-guest sampler logged used memory (MemTotal − MemAvailable) and the biggest process every 3 s:

  | VM | Assigned | Base used | Peak used | Least available | Biggest process |
  |---|---|---|---|---|---|
  | acquire01 | 4 GB | 577 MB | 817 MB (03:35, oc-mirror 264 MB) | 2,835 MB | oc-mirror |
  | PXE | 8 GB | 1,454 MB | 1,464 MB | 6,470 MB | registry |
  | dmz-git01 | 6 GB | 3,422 MB | 3,473 MB | 2,189 MB | ruby (GitLab) 1,149 MB |
  | vet-git01 | 6 GB | 3,574 MB | 3,585 MB | 2,077 MB | ruby (GitLab) 1,169 MB |
  | vet-store01 | 6 GB | 2,613 MB | 2,627 MB | 3,035 MB | java (Nexus) 2,044 MB |

  The run loaded only the DMZ. The PXE VM's own peaks come from image builds, unit-test runs and the screenshot tool, and the intake and vetting peaks need a real drop; neither was in this run. Tools: `~/s7-memsample.sh`, `~/s7-measure.sh`, `~/s7-collect.sh` on the PXE VM; logs in `~/50-scope-secrets-lab/s7/logs/`.
- **Decided 2026-11-26 (Joe), plan decision P.17:** acquire01 4 → 2 GB, the PXE VM 8 → 4 GB, everything else unchanged; tgta-import01 planned at 5 GB. Staging is not needed, so AC4 doesn't apply. Free RAM goes from about 11 GB to about 17 GB, against about 9 GB for target A. Applied with `Set-VMMemory` while each VM was off; code and docs on branch `77-p1-f0-s7-compute-spike`. A 2 GB acquire01 shows 1,639 MB to Linux: 485 MB used at rest, so last night's peak would leave about 0.8 GB available.
- **Still needed for AC1 (before this run):** a sample under real load, every few seconds, in each guest. The cheapest load is a check-run pipeline (`DROP_PUSH` not true): it acquires everything, OpenShift included, and sends nothing. The intake and vetting peaks need a real drop.
- **Gap to close:** no record shows acquire01's peak during a full OpenShift mirror. Tonight's nightly sends only what changed (P1-F2-S8), so it may understate that peak.
- **Why (Joe, 2026-11-25):** the target side won't fit beside everything that runs now. Joe is open to suggestions, and accepts a few sacrifices. Options include shutting some VMs down while others run, and a simpler target A proof.
- **Measured 2026-11-25:** the PC has 61.7 GB of RAM and 12 logical CPUs. The five lab VMs hold 30 GB, all fixed memory: PXE 8, dmz-git01 6, vet-git01 6, vet-store01 6, acquire01 4. 12.7 GB was free. Target A as planned adds about 8 GB (import station 4, two pilots 2 each), plus whatever its Nexus needs. vet-store01's Nexus alone needed 6 GB.
- **Story:** As the lab owner, I want a way to run the rest of Phase 1 within this PC's RAM and CPU, so that Gate 1 can be proven without new hardware.
- **Options to weigh (Claude's suggestions, 2026-11-25):**
  - **Run the lab in stages.** Stop the DMZ (acquire01 and dmz-git01, 10 GB) while working on the target side. Crossing 2 is offline media, so the target side never needs the DMZ. The nightly pauses while the DMZ is off.
  - **A lighter target store.** Serve target A from a plain OCI registry and a static dnf repo behind Caddy, instead of a second Nexus. That may need about 2 GB instead of 6. The cost: the target no longer mirrors the vetting store's product.
  - **Fewer target VMs.** For example, run the dnf pilot as a container on the import station, and keep only the bootc pilot as its own VM. A bootc upgrade needs a real host, but a dnf patch can be shown in a container.
  - **Trim what runs now.** Tune GitLab's memory (Puma, Sidekiq, built-in monitoring) on both GitLabs. Check whether the PXE VM needs all of its 8 GB. Try Hyper-V dynamic memory on the lighter VMs.
  - **Cut target-side OpenShift.** Stop OpenShift at the approved registry, dropping P1-F6-S4 and P1-F8-S5, if the RAM or disk isn't there.
- **Candidate acceptance criteria:**
  1. Each running VM's real in-guest memory use is measured at rest and under load: the nightly, the intake run and the vetting run.
  2. The options are compared in a table: RAM saved, effort, and what each one weakens in the proof.
  3. Joe chooses, and the choice is recorded as a plan decision. The remaining Phase 1 stories are amended to match, including P1-F0-S2 and S3, P1-F7 and P1-F8.
  4. If staging is chosen, `Start-Lab.ps1` and `Stop-Lab.ps1` gain a way to start one stage's VMs, and `lab_health.yml` checks only the running ones.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.

### P1-F0-S5 Transfer media procedure (vetting to targets)
- **Status:** done (2026-11-28): built and checked live on the lab (a move, a refusal, a wipe, a read-only mount, three custody lines with the chain intact, and a vet-git01 reboot); [PR #115](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/115) merged 2026-11-28. The restart check rebooted vet-git01 alone, not the whole lab. G6 must use the unit name `run-media-transfer.mount`; the P1-F6-S3 and P1-F7-S2 specs still say `media-transfer.mount`. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F0-S5 Transfer media (2026-11-28)]]. **Issue:** [#106](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/106).
- **Story:** As the transfer operator, I want a "USB drive" that moves one way from the vetting enclave to a target, with a custody log, so that the lab models the per-target drive and its chain of custody.
- **Acceptance criteria:**
  1. `lab/hyperv/Move-TransferMedia.ps1 -Media m2 -To tgta-import01` detaches the VHDX from its current VM and attaches it to the destination (SCSI hot-add).
  2. A VHDX is attached to at most one VM at a time.
  3. The allowed move is vetting → target A. Any other move is refused, and returning the media to vetting requires an explicit `-Wipe`, which reformats it.
  4. Every move is appended to a custody log: time, media, from, to, the operator, and the SHA-256 of the bundle manifest if one is present.
  5. The media is a dynamic VHDX capped at 64 GB, labelled, formatted XFS, and mounted at `/media/transfer` by the import job.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Changed 2026-11-21 (P.9):** media no longer carries DMZ drops; that crossing is the network push.
