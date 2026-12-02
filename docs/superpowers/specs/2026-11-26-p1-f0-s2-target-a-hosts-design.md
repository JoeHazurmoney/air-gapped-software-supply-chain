# P1-F0-S2: target A hosts, the import station and the bootc pilot (design)

**Status:** approved by Joe, 2026-11-26, with the diagrams in "The picture" added at Joe's request. **Issue:** [#88](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/88). **Branch:** `88-p1-f0-s2-target-a-hosts`, from `main` at `a47a663`.

Joe asked for best guesses, so every open point is decided here. Each one is marked *(Claude's call: why)*. The ones to check first are at the end.

## Why

Target A is the third kind of zone in the design. It gets content only on one-way media, checks it, and serves it locally. P1-F7 (target store and import) and P1-F8 (the Gate 1 pilots) both need real target hosts to run on. Today none exist.

This story builds two of them, the same way P1-F0-S1 built the vetting hosts:
- **tgta-import01** (10.77.0.140): the import station. It later runs target A's Nexus (P1-F7-S1) and the import job (P1-F7-S2).
- **tgta-pilot02** (10.77.0.142): the image-mode (bootc) pilot. It later upgrades from target A's registry (P1-F8-S3).

tgta-pilot01 (.141, the package-mode pilot) is P1-F0-S3, not this story.

## The picture

### How content will reach target A

This story builds the two target A hosts, shown in green. Everything else on the target side comes in later stories, named in each box. The diagram shows where the hosts fit, so the later stories have somewhere to land.

```mermaid
flowchart LR
  subgraph VET["Vetting enclave"]
    direction TB
    Q["<b>vet-store01</b><br/>Quarantine<br/>(built: P1-F3)"]
    VJ["<b>vet-git01</b><br/>Vetting job re-checks each file<br/>(built: P1-F4-S1)"]
    AS["<b>vet-store01</b><br/>Approved store<br/>(later: P1-F5-S1)"]
    BB["<b>Bundle builder</b><br/>Manifest to lockfile to bundle<br/>(later: P1-F6)"]
    Q --> VJ -->|"passed files move"| AS --> BB
  end
  M2[("<b>Media 2</b><br/>A VHDX that moves<br/>one way only<br/>(later: P1-F0-S5, P1-F6-S3)")]
  subgraph TGT["Target A: no uplink, no route out"]
    direction TB
    IMP["<b>tgta-import01</b> 10.77.0.140<br/>Import station: checks every hash,<br/>then loads (later: P1-F7-S2)"]
    NX["<b>tgta-import01</b> data disk<br/>/var/lib/blobstore, 100 GB<br/>Local Nexus (later: P1-F7-S1)"]
    P2["<b>tgta-pilot02</b> 10.77.0.142<br/>bootc pilot: upgrades from<br/>the local registry (later: P1-F8-S3)"]
    P1["<b>tgta-pilot01</b> 10.77.0.141<br/>dnf pilot (later: P1-F0-S3)"]
    IMP --> NX
    NX -->|"image"| P2
    NX -->|"RPMs"| P1
  end
  BB -->|"bundle written"| M2 -->|"media attached<br/>to the import station"| IMP

  classDef built fill:#d9ead3,stroke:#38761d,color:#000
  classDef later fill:#f3f3f3,stroke:#999,stroke-dasharray:4 3,color:#000
  classDef done fill:#cfe2f3,stroke:#3d85c6,color:#000
  class IMP,NX,P2 built
  class AS,BB,M2,P1 later
  class Q,VJ done
```

Blue boxes already run in the lab. Green boxes are the hosts this story builds; their jobs arrive later. Grey dashed boxes don't exist yet.

**Why it's shaped this way:** target A never reaches back into vetting. Content arrives only as a bundle on media, and the import station checks it before anything loads. So the target hosts need no network path to the vetting enclave, and this story gives them none.

### What this story builds in the lab

```mermaid
flowchart LR
  INET["Default Switch<br/>NAT, internet"]
  subgraph LAB["bootc-lab: private switch, flat until P1-F0-S4"]
    PXE["<b>bootc-lab-pxe</b> 10.77.0.10<br/>DHCP, PXE, registry, Ansible"]
    subgraph TA["target_a group: 10.77.0.140 to .149"]
      I1["<b>tgta-import01</b> .140<br/>5 GB RAM, 60 GB OS disk<br/>100 GB data disk"]
      PL2["<b>tgta-pilot02</b> .142<br/>2 GB RAM (installs at 4 GB)<br/>40 GB OS disk"]
    end
    EXIST["<b>Existing hosts</b><br/>acquire01 .120 (DMZ, own uplink)<br/>dmz-git01 .121 (DMZ)<br/>vet-git01 .130 (vetting)<br/>vet-store01 .131 (vetting)"]
  end
  PXE -->|"uplink NIC"| INET
  PXE -->|"Step 1: PXE install of bootc/server:stable"| TA
  PXE -->|"Step 2: Ansible over SSH: data disk, then the S1 checks"| TA
  TA -.->|"Step 3: bootc update timer pulls server:stable"| PXE
  EXIST -.-|"reachable on the flat switch until P1-F0-S4"| TA

  classDef built fill:#d9ead3,stroke:#38761d,color:#000
  classDef done fill:#cfe2f3,stroke:#3d85c6,color:#000
  class I1,PL2 built
  class EXIST,PXE done
```

- **No arrow from target A to the internet.** Neither host has an uplink NIC, and the PXE DHCP gives no router or DNS. The S1 checks prove both.
- **The dotted line is the known gap.** Until P1-F0-S4 adds firewalls, any lab host can reach target A. Nothing of value sits there until P1-F7.

## What already exists

- `lab/hyperv/New-SupplyChainVm.ps1` creates a VM from a per-host preset: lab MAC, RAM, OS disk, data disk, and whether it has an uplink.
- `lab/inventory/group_vars/pxe_servers.yml` lists every host the PXE VM installs (`bootc_pxe_hosts`). `lab/playbooks/pxe_hosts.yml` applies it. The pinned `bootc_pxe` role lowercases each MAC for the GRUB file and the DHCP reservation.
- `lab/inventory/hosts.yml` has `supply_chain` > `isolated` > `dmz_internal` and `vetting`. Decision F0S1.6 already says target A joins `isolated` in this story.
- `lab/playbooks/isolated.yml` runs on the whole `isolated` group. It does the Day-1 data disk (only if `data_disk` is set), then the S1 checks: hostname, booted image, rootless podman, one NIC, no default route, and `quay.io` and `1.1.1.1:443` unreachable.
- `lab/hyperv/LabCommon.ps1` holds `$LabVms`, the start order (stop is the reverse). `Start-Lab.ps1` and `Stop-Lab.ps1` walk it, and both call `Get-VM -ErrorAction Stop` on every entry. Pester tests in `lab/hyperv/tests/` pin the order and the count of five.
- `lab/playbooks/lab_health.yml` checks every host in `supply_chain`, and the no-default-route check for every host in `isolated`. Its summary column is 12 characters wide.
- P.17 sets the sizes: tgta-import01 5 GB with a data disk, the pilots 2 GB. P1-F0-S7 measured about 17 GB of host RAM free after the shrink.
- `catalog/SIZING.md`: one full drop of the active set is **9.32 GiB**.
- The Windows disk had 889 GiB free on 2026-11-26. The lab's VHDX files use about 185 GB.

## Goals

1. Both hosts PXE-install `bootc/server:stable` with no keyboard input, from presets, with no uplink NIC.
2. tgta-import01 has a data disk, formatted and mounted on Day-1, ready for P1-F7-S1's Nexus.
3. `isolated.yml` passes on both, and a second run reports `changed=0` (the same checks as S1).
4. The new hosts join the lab's power scripts and health check, so a power cycle includes them.
5. The record: the check output, the as-built page, the living design and the implementation notes.

## Non-goals

- tgta-pilot01 and the package-mode install (P1-F0-S3).
- Firewall zones between the enclaves (P1-F0-S4).
- Nexus, the import job or anything else running on tgta-import01 (P1-F7).
- The image tgta-pilot02 upgrades to (P1-F8-S3).
- Starting the lab in stages. P.17 keeps it as a fallback only *(Claude's call: the RAM fits by P.17's numbers; a stage switch is S7's AC4, which didn't apply)*.
- Transfer media (P1-F0-S5).

## Anti-goals

These would make the story a failure even if the checks pass:
- **A target host with any path to the internet.** That includes an uplink NIC left disconnected, a proxy setting, or the telemetry proxy's client list widened to it.
- **Target A checks that differ from the vetting hosts' checks.** One check playbook, one set of rules, so they can't drift.
- **Breaking the running lab.** The PXE re-render must not change the four existing hosts' entries, and the power scripts must still work.
- **A data disk the installer can touch,** or one Day-1 would reformat.

## Constraints

- Host sizes from P.17: tgta-import01 5 GB, tgta-pilot02 2 GB. Fixed memory, as every lab VM.
- Addressing rule: the lab MAC ends in the IP's last octet in hex. So .140 is `02:00:77:00:00:8c` and .142 is `02:00:77:00:00:8e`. These are the first lab MACs with hex letters. The role lowercases them, and the inventory writes them in lowercase.
- Image: `bootc/server:stable` from the lab registry, as on every other host.
- No change to bootc-airgap and no pin move.
- Ansible runs from a fresh lab copy on the PXE VM with `lab/run-tools.sh`. Pester runs on Windows. The Python test runs in a job image on the PXE VM.
- **Quiet times** (from the builder check) *(Claude's call: read the rule broadly, because installs add memory and disk load)*. No install, PXE re-render, check run or power-script run between 01:40 and 02:20 UTC, when the nightly runs. Start an install only outside :17 to :30 (intake) and :47 to :58 (vetting), so a 20-minute install starts just after one of those ends.

### The live work, and its order

(From the builder check.) The live work is the plan's last gated task. Claude runs it only after Joe's go-ahead, from the story branch, before the PR merges. Its order matters:
1. The RAM gate, then the PXE re-render with a before-and-after compare.
2. Create and install tgta-import01, then tgta-pilot02, one at a time.
3. `isolated.yml`, the reboot, `lab_health.yml`, then the power scripts with `-WhatIf`.

The VMs must exist before any script with the new `$LabVms` runs, because Start-Lab and Stop-Lab call `Get-VM -ErrorAction Stop` on each entry. So the PR merges only after the live task. Until then, `main`'s scripts list five VMs and still work.

The vault records the plan updates (all under `C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/`):
- `implementation-notes.md`: a new P1-F0-S2 section and two As-built inventory rows;
- `plan/features/P1-F0 Lab enclaves and transfer media.md`: the story's status and issue;
- `plan/Kanban.md`: the story's card;
- `screenshots/Screenshots.md`: the check output under P1-F0-S2.

## Approaches

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Reuse S1's path.** Two presets, two `bootc_pxe_hosts` entries, a `target_a` group under `isolated`, and the same `isolated.yml`. Add both VMs to `$LabVms`. | Least new code, and the checks can't drift. The target hosts share the vetting hosts' check playbook, which S3's package-mode pilot can't fully pass (no bootc). | **Chosen.** It is what F0S1.6 planned, and the AC says "the same checks as S1". |
| B | A separate `target_a.yml` with its own copy of the checks, and a separate target VM list for the power scripts. | Lets target A diverge later (for example for pilot01). It copies about 80 lines of checks, which then drift. | Rejected. Divergence, if needed, belongs to S3, and can be a `when:` on one task. |
| C | A lighter target build: a smaller image, or the import station as a container on vet-store01. | Saves RAM. It breaks the zone model: target A must be its own hosts with no network path to vetting. P.17 already chose full hosts. | Rejected. P.17 decided it. |

## The design

### 1. Addresses and groups

- **Target A owns 10.77.0.140 to .149** *(Claude's call: the DMZ has .120 to .129 and vetting .130 to .139, so S4 can write each zone's rule as one range)*.
- `hosts.yml` gets a new group **`target_a`** under `isolated`, with tgta-import01 and tgta-pilot02. A comment says pilot01 joins in S3.
- tgta-import01 is **not** added to `nexus_servers` yet. That group drives `nexus.yml`, `lab_health.yml`'s Nexus play and the telemetry proxy's client list. P1-F7-S1 adds it when Nexus is installed.

### 2. Presets and sizes

| Host | Lab MAC | RAM | Install RAM | OS disk | Data disk | Uplink |
|---|---|---|---|---|---|---|
| tgta-import01 | `02:00:77:00:00:8c` | 5 GB | 5 GB | 60 GB | 100 GB | none |
| tgta-pilot02 | `02:00:77:00:00:8e` | 2 GB | 4 GB | 40 GB | none | none |

- **OS disks.** 60 GB for the import station matches vet-store01, which runs the same kind of Nexus. 40 GB for the pilot holds two bootc deployments and podman storage *(Claude's call: the disks are dynamic and the Kickstart grows `/`, so a cap costs nothing until used)*.
- **The data disk is 100 GB, dynamic** *(Claude's call)*. Why:
  - Target A stores one copy of each bundle it imports. Today one full active set is 9.32 GiB, and the OpenShift operators are half of it.
  - P1-F7-S2 loads each bundle's repos at `/repos/<bundle>/<repo>/`. Nexus doesn't share raw files across paths, so each bundle is stored in full.
  - 100 GB holds about eight full bundles, plus Nexus's own database and room to compact. The PoC needs two or three (the older and newer pair, then a re-run).
  - vet-store01 needs 200 GB because it holds quarantine and approved copies of every drop, and it already uses 94.5 GB. Target A holds one copy and only what its manifest lists.
  - A full reposync (52 GiB, comment-only today) would not fit beside many bundles. Turning it on for target A is a later sizing decision.
- **The data disk uses the same label and mount as vet-store01:** `blobstore` at `/var/lib/blobstore`, from the same Day-1 tasks *(Claude's call: P1-F7-S1 can then reuse `nexus.yml` with no path changes)*.
- **Install RAM** *(Claude's call)*. Red Hat lists 3 GiB as the minimum for an HTTP network install, because the installer loads its image into memory. I assume AlmaLinux 10 is the same; the live task proves it. Every lab host so far was installed with 4 GB or more.
  - The preset gains an **`InstallMemoryGB`**: the larger of 4 and `MemoryGB`. The VM is created with it.
  - A new **`-ApplyRunMemory`** switch shuts the VM down gracefully, sets `MemoryGB`, and starts it again. It does nothing if the memory already matches. It refuses a VM that doesn't exist.
  - This also fixes a latent issue: acquire01's preset is now 2 GB, so a rebuild from the preset would install below the minimum.
- **New VMs get `AutomaticStartAction Nothing`** at creation *(Claude's call: Hyper-V's default restarts a VM that was running, which breaks decision S6.1 until the next Start-Lab or Stop-Lab run)*.

### 3. The PXE host list

Two entries in `bootc_pxe_hosts`, like vet-store01's: `profile: server`, `disk: sda`, `state: install`, and the lowercase MACs. The Kickstart's `ignoredisk` keeps the installer off the data disk (`sdb`). Re-running `pxe_hosts.yml` re-renders all six hosts. The four existing hosts' files must come out unchanged; the live task checks that.

### 4. Day-1 and the checks

No new playbook. `isolated.yml` already runs on `isolated`, so it covers `target_a`. It formats and mounts tgta-import01's data disk from its `data_disk` host var, and runs the S1 checks on both hosts. Run it with `--limit target_a` for the story, then once on the whole `isolated` group to prove the vetting hosts still pass.

The live task adds one Windows-side proof: each new VM has exactly one network adapter, on `bootc-lab` (`Get-VMNetworkAdapter`).

### 5. Power and health

- **Order** *(Claude's call)*: `bootc-lab-pxe`, vet-store01, vet-git01, dmz-git01, acquire01, **tgta-import01, tgta-pilot02**. So target A starts last and stops first. It depends only on the PXE VM's DHCP. Nothing else depends on it.
- **Stop timeouts:** tgta-import01 600 s, because it will run Nexus; tgta-pilot02 300 s.
- The Pester tests change to seven VMs and the new orders. "Five" in comments and the README becomes "seven".
- **No staging switch.** If Start-VM fails for lack of memory, Start-Lab already says so and carries on.
- **`lab_health.yml`** needs no new play. The new hosts get the reachability, clock, update-state and no-default-route checks through their groups. Its summary column widens from 12 to 14 characters, because `tgta-import01` has 13.
- **Two counts, not one** (from the builder check). The power scripts handle **seven VMs**: the PXE VM and six hosts. `lab_health.yml` lists **six hosts**, the `supply_chain` group. The PXE VM stays outside it, as today, because Start-Lab checks it first on its own. Docs must keep the two counts apart.

### 6. A consistency test

A host's identity is now written in four places: the preset, the PXE list, the inventory and `$LabVms`. A mistyped MAC or IP fails only after a 20-minute install, or not at all. So the story adds **`lab/tests/test_lab_hosts.py`** *(Claude's call)*. It reads the YAML with PyYAML and the two PowerShell files with regular expressions. It checks:
- every PXE host has a preset with the same MAC, and the MAC's last byte is the IP's last octet;
- the inventory and `$LabVms` give each host the same IP as the PXE list;
- a host's `data_disk.size_gb` equals its preset's `DataDiskGB`;
- every `isolated` host's preset has no uplink, and every `acquire` host's has one;
- every `target_a` host is in 10.77.0.140 to .149;
- the two new presets have P.17's RAM.

It runs in the acquire-tools image through the story's `run-tests.sh`. It is also added to GitHub CI (`catalog.yml`), with `lab/inventory/**`, `lab/hyperv/**` and `lab/tests/**` in its paths *(Claude's call: S3 and S4 change these files next, and CI is where a typo is cheapest to catch)*.

### 7. Isolation in this story, and what waits for S4

- **Now:** target A has no uplink NIC, and the PXE DHCP gives no router and no DNS. So target A has no path to the internet, and the check proves it by route as well as by name.
- **Not yet:** the lab switch is flat. Until S4, every lab host can reach target A and target A can reach every lab host. That includes acquire01, which has the internet. The living design and the as-built page say so plainly.
- **S4 adds:** firewalld on target A that accepts only 10.77.0.140 to .149 and 10.77.0.10. Its tests then prove that vetting can't reach target A, and target A can't reach vetting or the DMZ.
- **Management stays open in S4:** the PXE VM's SSH and its registry. bootc's update timer pulls `server:stable` from that registry, as on every lab host (S6.2). P1-F8-S3 moves tgta-pilot02 to target A's own registry.

### 8. The record

- The check output is the story's record, as in S1. Nothing new appears on screen *(Claude's call: a Hyper-V Manager capture would show only VM names)*. The text goes in the vault's Screenshots note under P1-F0-S2.
- `cross-enclave-architecture.md`: an *In the proof of concept* note for target A in "Architecture overview", beside S1's.
- `docs/as-built/05-lab-and-operations.md`: the diagram, the host table, "five hosts" to seven, and a new limit (the flat switch reaches target A). Run `python docs/as-built/check_pages.py`.
- `lab/README.md`: the diagram, the host table, a new step for target A, the power section and the teardown list.
- The implementation notes, the As-built inventory table, the feature note and the Kanban card.

## Acceptance criteria

1. Both hosts PXE-install `bootc/server:stable` from presets with no keyboard input. tgta-import01 runs at 5 GB with a 100 GB data disk at `/var/lib/blobstore`. tgta-pilot02 runs at 2 GB. Neither has an uplink NIC (checked in Hyper-V and in the guest).
2. `isolated.yml --limit target_a` passes, and a second run reports `changed=0`. A run on all of `isolated` passes too.
3. tgta-import01's data disk is still mounted after a reboot.
4. `lab_health.yml` lists six hosts, all `ok`. `Start-Lab.ps1 -WhatIf` and `Stop-Lab.ps1 -WhatIf` show seven VMs in the new orders.
5. The Pester tests and `test_lab_hosts.py` pass.
6. The record is written: the check output in the Screenshots note, the docs, and the notes.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| Not enough host RAM | Start-VM fails, or Windows pages | The live task measures free RAM first and stops below **12 GB**: 9 GB at the install peak (5 plus 4) and 3 GB for Windows. Installs run one at a time. It records free RAM afterwards. |
| The 2 GB pilot can't even install | Anaconda runs out of memory | The pilot installs at 4 GB and drops to 2 GB afterwards (design 2). |
| Re-rendering the PXE list changes the existing hosts | A host re-installs on its next network boot | The live task compares the four existing GRUB host files and Kickstarts before and after. |
| Two installs at once overload the PXE VM (4 GB) | Slow or failed installs | One at a time. The import station first. |
| Target A reachable from the DMZ until S4 | A DMZ compromise could reach target A | Said plainly in the docs. Nothing of value is on target A until P1-F7. |
| tgta-pilot02 auto-updates from the PXE registry | It upgrades outside the chain before P1-F8-S3 | Accepted for now, as on every host (S6.2). Logged for P1-F8-S3. |

## Notes for sibling and later stories

- **Siblings #85, #86 and #87** change the vetting job. They share no code with this story. Text may clash in `cross-enclave-architecture.md`, `lab/README.md` and `docs/as-built/`. Whichever merges second rebases and keeps both texts. No order is needed between this story and those.
- **P1-F0-S3 (tgta-pilot01)** joins `target_a`. It can't pass `host_checks.yml`'s bootc check, because it is package mode. S3 adds a `when:` on that check, or a group var for the expected kind of host. It also takes .141, MAC `02:00:77:00:00:8d`, and goes between import01 and pilot02 in `$LabVms`.
- **P1-F0-S4** gets target A's range (.140 to .149) and the `target_a` group to apply rules to.
- **P1-F7-S1** must decide target A's Nexus telemetry. Adding tgta-import01 to `nexus_servers` puts it on the telemetry proxy's client list. That would give target A its only path out, so it needs its own decision.
- **P1-F8-S3** must change `host_checks.yml`'s booted-image check for tgta-pilot02, which will no longer run `server:stable`.
- **The data disk is named by its SCSI slot** since `da9ede1`, not by `/dev/sdb`. The installer still picks its disk by `sda`; issue #91 covers that.

## Left to the builder

- The exact regular expressions in `test_lab_hosts.py`, as long as a preset line in today's format parses.
- The wording of script messages and README text.
- Where `-ApplyRunMemory` sits in the script, as long as it runs before creating anything and returns.

## Calls for Joe to check first

1. **tgta-pilot02 installs at 4 GB, then runs at 2 GB.** This assumes AlmaLinux 10 shares RHEL's 3 GiB minimum for a network install. The same rule now applies to any acquire01 rebuild.
2. **The data disk is 100 GB, dynamic,** at `/var/lib/blobstore`, like vet-store01's. It holds about eight full bundles. A full reposync for target A would need a bigger one.
3. **Target A starts last and stops first** in the power scripts, with no staging switch. Start-Lab always starts all seven VMs.
4. **The RAM gate is 12 GB free** before creating the VMs. The installs run one at a time.
5. **Target A owns 10.77.0.140 to .149,** as the group `target_a` under `isolated`.
6. **A new cross-file consistency test** for host identities, also added to GitHub CI.
