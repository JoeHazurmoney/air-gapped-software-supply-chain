# Rebuild the supply-chain lab

This is the start page. It is for an engineer who wants to build the lab from a bare Windows PC. Read this page first. Then follow the twelve stage pages in order.

## What this guide is

The build steps live in [lab/README.md](../../lab/README.md). This guide puts them in order and explains them. It does not replace that file.

Each stage page covers a block of those steps. It says where each step runs, why it is there, and what the README leaves unsaid. It also lists what you should see and the traps other builders could hit.

The guide never copies the README's commands, because two copies would drift apart. Each step is a link to its heading, so the README stays the one place to fix.

## What you need

[Stage 1](01-bare-pc.md) gives the detail and a check for each item. In short:

- A Windows 11 Pro PC with Hyper-V, and an account in the Hyper-V Administrators group.
- 34 GiB of RAM for the eight VMs at run size, plus room for Windows itself. This is measured: Hyper-V gave the eight VMs exactly 34 GiB on 2026-12-04, and none use dynamic memory.
- Disk for the virtual disks and the 64 GB transfer media. Their top sizes add up to 1,084 GiB, about 1.1 TB. That counts the 64 GiB media, which is a virtual disk of its own on tgta-import01. Without the media it is 1,020 GiB. On 2026-12-04 the eleven disk files, media included, held about 366 GiB, or 358 GiB without it. The biggest were vet-store01 at about 106 GiB and the PXE VM at 84 GiB. Next were vet-git01 at 59 GiB and tgta-import01 at 56 GiB, or 49 GiB without the media. They grow with every drop.
- Git Bash, Windows PowerShell 5.1 and Python.
- Internet access for the DMZ host and the PXE VM.
- This repo and `architecture-bootc-airgap`, cloned side by side under `C:\Users\<user>\...`. The lab scripts reach the second one by `../`.
- A Red Hat account and its pull secret, which stage 7 needs for OpenShift content.

[Stage 1](01-bare-pc.md) gives both clone addresses. Ask whoever shared this guide for read access to both repos.

## The order

The stages follow the order of `lab/README.md`. The diagram groups them by zone, and the arrows show the build order.

```mermaid
flowchart LR
    subgraph WIN["Windows and the PXE VM"]
        S1["1 The bare PC"]
        S2["2 Provisioning VM"]
    end
    subgraph DMZ["DMZ"]
        S3["3 Acquire host"]
        S5["5 DMZ GitLab and runner"]
    end
    subgraph VET["Vetting enclave"]
        S4["4 Vetting hosts and GitLab"]
        S6["6 Nexus, intake, first drop"]
        S7["7 OpenShift and vetting job"]
    end
    subgraph TGT["Target A"]
        S8["8 Target A hosts and media"]
        S11["11 Pilots and Gate 1"]
    end
    subgraph ALL["All zones"]
        S9["9 Firewall and end to end"]
        S10["10 Promote, bundle, import"]
        S12["12 Record, compare, teardown"]
    end
    S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8 --> S9 --> S10 --> S11 --> S12
```

Run the compare in each stage only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds. Capturing a partly built lab is [#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211).

Two stages touch two zones. Stage 6 starts its first drop from the DMZ acquire host and ends in the enclave. Stage 7 runs its OpenShift job in the DMZ and its vetting job in the enclave. The diagram files both under the enclave.

| Stage | Page | Steps | Time |
|---|---|---|---|
| 1. The PC, Hyper-V, the tools, the accounts and the two repos | [01-bare-pc.md](01-bare-pc.md) | none: this is what the README assumes | not measured |
| 2. The provisioning VM and the lab copy | [02-provisioning-vm.md](02-provisioning-vm.md) | 1 to 3 | not measured |
| 3. The DMZ acquire host | [03-acquire-host.md](03-acquire-host.md) | 4 and 5 | about 80 seconds for a PXE install; the rest not measured |
| 4. The vetting hosts, their GitLab and target A's manifest | [04-vetting-gitlab.md](04-vetting-gitlab.md) | 6 to 8 | GitLab's first boot takes 5 to 10 minutes; the rest not measured |
| 5. The DMZ GitLab and the acquire runner | [05-dmz-gitlab.md](05-dmz-gitlab.md) | 9 and 10 | not measured as a whole; GitLab's first boot takes 5 to 10 minutes |
| 6. Nexus, the intake, the telemetry exception and the first drop | [06-store-and-first-drop.md](06-store-and-first-drop.md) | 11, the telemetry section, 12, "Running the checks together" and 13 | hours: a few for the first drop checks, 90 minutes to 2 hours for the intake checks |
| 7. OpenShift content and the vetting job | [07-openshift-and-vetting.md](07-openshift-and-vetting.md) | 14 and 15 | about 6 minutes for the OpenShift checks; 23 minutes to vet a 1,125-file drop |
| 8. Target A's hosts, the package pilot, the media and the store | [08-target-a-and-media.md](08-target-a-and-media.md) | 16 to 19 | about 80 seconds for a network install; the rest not measured |
| 9. The enclave firewall and one run end to end | [09-firewall-and-end-to-end.md](09-firewall-and-end-to-end.md) | 20 and 21 | about 6 hours for a whole run |
| 10. Promotion, the media write and the import | [10-promote-bundle-import.md](10-promote-bundle-import.md) | 22 to 24 | about 11 minutes for the import; setup and approvals not measured |
| 11. The three pilots, OpenShift serving and the Gate 1 walk | [11-pilots-and-gate-1.md](11-pilots-and-gate-1.md) | 25 to 29 | about 14 minutes measured; the dnf and container pilots not measured |
| 12. Record your build and compare; power down; teardown | [12-record-and-compare.md](12-record-and-compare.md) | [30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) and [31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm), [Power down and bring up](../../lab/README.md#power-down-and-bring-up-windows), and [Teardown](../../lab/README.md#teardown) | about 15 minutes for a capture, and under 30 minutes for a GitLab snapshot. Up to 4 hours for the proof. 5 to 15 seconds for each VM to shut down. 2 to 3 minutes for the health check to go green after a start. The rest not measured. |

## How long

The times in the table add up to about 11 to 12 hours. That leaves out stage 12. Its capture adds about 15 minutes, its GitLab snapshot under 30 minutes, and the optional proof up to 4 hours. Stage 6 is about 4 to 5 hours. That is a few hours of first drop checks plus 90 minutes to 2 hours of intake checks. Stage 9 is about 6 hours. The other stages add about 1 hour. Many stages have no time, or only part of one, so the real total is longer.

Plan for days, not hours. Three things stretch the build:

- **Quiet windows.** Changes and check runs must stay out of set minutes of each hour and out of the early morning. Hourly jobs run in those minutes, and nightly jobs and Nexus upkeep run in the early morning. See the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows). A long step that starts late may have to wait.
- **The first download.** A first run with an empty ledger sends about 12 GiB across the lab. Later runs send only what changed.
- **People.** Merge requests and approvals wait for a person to act. That time is not measured at all.

## How to check your build

Stage 12 shows how to capture your build and diff it. The table lists what to compare at each stage.

| Component | Snapshot path | How to compare |
|---|---|---|
| The PXE VM and its registry (stage 2) | `snapshots/2026-12-04/lab/hosts/bootc-lab-pxe/`, `snapshots/2026-12-04/lab/versions/rpm-bootc-lab-pxe.txt` | `diff -r` with your capture |
| The acquire host (stage 3) | `snapshots/2026-12-04/lab/hosts/acquire01/`, `snapshots/2026-12-04/lab/versions/bootc.json` | `diff -r`; compare the image `ref` and `version` |
| The vetting GitLab and target A's manifest (stage 4) | `snapshots/2026-12-04/gitlab/vet-git01/`, `snapshots/2026-12-04/lab/hosts/vet-git01/` | Compare projects, branches and runner tags by eye; `diff` the manifest |
| The DMZ GitLab and the acquire runner (stage 5) | `snapshots/2026-12-04/gitlab/dmz-git01/`, `snapshots/2026-12-04/lab/hosts/dmz-git01/` | Compare projects, branches and runner tags by eye; `diff -r` the host files |
| Nexus and the intake (stage 6) | `snapshots/2026-12-04/lab/nexus/vet-store01/`, `snapshots/2026-12-04/gitlab/vet-git01/intake/` | `diff -r -x tasks.json` the Nexus answers; compare the branches in `snapshots/2026-12-04/gitlab/vet-git01/bundles/refs.yaml`, including `drops` |
| OpenShift content and the vetting job (stage 7) | `snapshots/2026-12-04/gitlab/vet-git01/vetting/`, `snapshots/2026-12-04/gitlab/dmz-git01/acquire/records/` | Compare the schedule, the runner and the record kinds |
| Target A and the media (stage 8) | `snapshots/2026-12-04/lab/hosts/tgta-import01/`, `snapshots/2026-12-04/lab/nexus/tgta-import01/` | `diff -r` with your capture |
| The firewall and one run (stage 9) | `snapshots/2026-12-04/lab/hosts/vet-git01/nft-sc_enclave.txt` (and the six other lab hosts; not the PXE VM), `snapshots/2026-12-04/lab/proof/02-enclave.txt` | `diff` each rule table; compare the recap (`failed=0`) |
| Promotion, the bundle and the import (stage 10) | `snapshots/2026-12-04/gitlab/vet-git01/promotions/`, `snapshots/2026-12-04/gitlab/vet-git01/release/`, `snapshots/2026-12-04/lab/proof/10-import_station.txt` | Compare branches and job names; compare the recap (`failed=0`) |
| The pilots (stage 11) | `snapshots/2026-12-04/lab/proof/12-pilot_dnf.txt`, `snapshots/2026-12-04/lab/proof/13-pilot_bootc.txt`, `snapshots/2026-12-04/lab/proof/14-ocp_load.txt`, `snapshots/2026-12-04/lab/versions/compare.txt` | Compare the recap (`failed=0`) and the `CURRENT` line |
| The whole lab (stage 12) | `snapshots/2026-12-04/lab/` | Capture, then the `diff` in stage 12; read each line against the expected differences |

The diff is never empty. Expect lines for image digests, package lists and Nexus task ids, and read the rest of the list too. See [Expected differences](12-record-and-compare.md#expected-differences).

## Real hardware

This lab runs on one PC. A real site differs in many ways. [Page 11](../03-as-built/11-lab-vs-production.md) lists what changes on real hardware and why.

## How this guide is checked

[check_guide.py](check_guide.py) checks the pages for broken links and anchors and for step coverage. It also finds files named in code that do not exist, and it checks the writing rules.
A cold read, kept in the proof folder, records what a first-time reader found unclear and what was fixed.
