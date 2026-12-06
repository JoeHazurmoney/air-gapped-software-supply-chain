# Where the lab stands in for production

This page lists every place the lab uses a [stand-in](../06-reference/glossary.md#stand-in). For each it says what to change on real hardware. It also says why the stand-in was safe for a proof of concept.

## Why a PoC uses stand-ins

The lab runs on one Windows PC. That made it cheap to build, easy to rebuild and possible to run alone. Some parts could not be real, such as a firewall appliance, a hardware security module and a licensed edition.

A stand-in is fine when it proves the same rule as the real part. It is also fine when the gap is written down and tracked. This page says which each row is.

## The lab beside production

```mermaid
flowchart LR
  subgraph LAB["The lab"]
    direction TB
    PC["One Windows PC<br/>Hyper-V, eight VMs"]
    SW["One flat private switch"]
    HFW["firewalld on each host<br/>keeps the zones apart"]
    LCA["Lab CA, access by IP"]
    LSEC["Secrets as files<br/>on the PXE VM"]
    LMED["One VHDX<br/>moved by a script"]
    PC --> SW --> HFW
    PC --> LSEC
    PC --> LMED
  end
  subgraph PROD["Production"]
    direction TB
    NETS["Separate networks<br/>for the DMZ, the enclave and each target"]
    FWA["Firewall appliance<br/>allows one flow per crossing"]
    RH["Real hosts<br/>sized for the load"]
    PKI["The customer's PKI<br/>and DNS names"]
    VLT["A vault in each zone<br/>and a hardware security module"]
    DRV["Per-target drives<br/>and a custody process"]
    RH --> NETS --> FWA
    RH --> VLT
    RH --> DRV
  end
  LAB -. "same catalog, checks,<br/>records and playbooks" .-> PROD
```

## The stand-ins

"Same rule" means the stand-in enforces the rule production needs. "Named gap" means the lab falls short, and the last column's page or issue tracks it.

| Part | In the lab | For production | Why it was safe for a PoC | Page |
|---|---|---|---|---|
| Hardware | Hyper-V on one Windows PC. Eight VMs share it. vet-git01 has 7 GB of RAM and 100 GB of disk, so GitLab runs with memory-constrained settings. | Real hosts sized for the load, with the build and the scanners on hosts of their own. | **Named gap:** the lab caps each job's memory so it cannot starve GitLab. Sizing is a plain change of host, and no rule depends on it. | [01](01-control-plane.md), [04](04-vetting-recheck.md), [08](08-bundle-build.md) |
| Operating system | AlmaLinux 10.2 stands in for RHEL 10.2. The vet-tools job image is AlmaLinux 10.3, pinned by digest. | RHEL with a subscription, and a Red Hat UBI base for the job image. | **Same rule:** AlmaLinux is built to match RHEL. Per the lab README, a move to RHEL changes only the base image and the boot ISO. | [05](05-lab-and-operations.md), [04](04-vetting-recheck.md) |
| Pilot operating systems | One AlmaLinux 10.3 pilot for packages, and one for image mode. | A host of each kind the target has: RHEL 8, 9 and 10. RHEL 8 and 9 have module streams. | **Named gap:** module streams could not be tested. The lab has no RHEL 8 or 9 host and no room for one. The [design](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) covers production. The closure proof, a real install, is the same on every host. | [09](09-pilots-and-gate-1.md) |
| Zone separation | One flat private switch. firewalld on each host accepts its own zone and the management address, plus two named flows from acquire01. | Separate networks, and a firewall appliance that allows one flow per crossing. | **Same rule:** firewalld proves the rule set, which is who may reach whom, but not the appliance. Credentials also keep the DMZ GitLab out of the enclave. | [05](05-lab-and-operations.md), [02](02-dmz-acquire.md), [03](03-crossing-1-and-intake.md) |
| Host firewall on pilots | The bootc pilot is exempt from the zone firewall. The enclave's nft unit is still active. | Every host has the enclave's zones, or a recorded exemption. | **Named gap:** the owner chose the exemption on 2026-11-27 and it is written down. | [09](09-pilots-and-gate-1.md) |
| Crossing 2 | One 64 GB VHDX, moved by `Move-TransferMedia.ps1`. A chained custody log records each move. | Per-target drives and a custody process run by people. The log is signed once signing exists. | **Named gap:** the log is chained, not signed. It finds a change in the middle, but whoever can write the file could rewrite all of it. | [05](05-lab-and-operations.md), [08](08-bundle-build.md) |
| Nexus edition | Nexus Community Edition 3.98.3. It has no move and no signing, so the job copies, reads back, then deletes. | Nexus Pro, with WSUS for Windows. | **Same rule:** the checks and records do not depend on the edition. Copy, read-back and delete give the same result as a move. | [03](03-crossing-1-and-intake.md), [06](06-target-a-store.md), [07](07-promote.md) |
| Nexus telemetry | A Squid proxy on the PXE VM lets vet-store01 reach two Sonatype hosts. Any process on that host can use it. This is a home-lab-only exception, issue [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33). | No path from an enclave to the internet. Nexus Pro under Sonatype's air-gapped terms. | **Named gap:** the written confirmation from Sonatype is an open item. Without it, a production store could go read-only. | [03](03-crossing-1-and-intake.md), [06](06-target-a-store.md) |
| GitLab edition and approvals | GitLab CE 19.6.1 has no required approvers. "Only Maintainers merge" stands in. The promotion job checks who clicked against `promotion.json`, and `root` is the only approver. | A licensed edition with required approvers, protected environments, and named approvers from the vetting team. Two people from Phase 2. | **Named gap:** a Maintainer can still merge a change to the approver file. The record names who clicked, so the gap is visible after the fact. | [01](01-control-plane.md), [07](07-promote.md) |
| Bot permissions | Each bot is a Maintainer or Developer on its project. CE protects branches by role only, so a bot could also push to a branch that is not its own. | A branch rule that names each bot and its one branch. This is not designed yet. | **Named gap:** CE can't limit a push to one user. A branch rule in production closes the gap. | [04](04-vetting-recheck.md), [07](07-promote.md) |
| The DMZ catalog copy | GitHub's free plan can't protect `main` on a private repo. Pull requests are by convention, with CI green first. | Branch protection or a ruleset that requires the catalog check and an approval. | **Named gap:** the catalog check still runs on every change. Only the block on merging is missing. | [01](01-control-plane.md) |
| Certificates and names | A lab CA signs the certificates. The lab has no DNS, so hosts are reached by IP, such as `10.77.0.130`. | The customer's PKI and DNS names. The registry name must match the cluster's image mirror settings. | **Same rule:** every client checks the certificate against a CA it trusts. Only the CA and the names change. | [01](01-control-plane.md), [09](09-pilots-and-gate-1.md) |
| Secrets | Files in the lab secrets directory on the PXE VM, backed up by hand. The secrets key is a file on vet-store01. | A vault inside each zone. The secrets key needs a home outside the host, which is not yet designed. | **Named gap:** a vault changes where secrets live, not who uses them. The secrets key has no designed home, and the lab backs the files up by hand. | [05](05-lab-and-operations.md), [03](03-crossing-1-and-intake.md), [06](06-target-a-store.md) |
| Signing | None. Records, bundles and verdicts are plain JSON or a hash list, with no signature checked. | A hardware security module signs the records and the bundle (Phase 2). Import checks the signature and that bundle numbers follow on. | **Named gap:** Phase 1 proves the hashes match. It does not prove who wrote them. The promotion job is where signing is added. | [04](04-vetting-recheck.md), [07](07-promote.md), [08](08-bundle-build.md), [06](06-target-a-store.md) |
| RPM content | A pinned subset of RPMs, built up one build at a time. A whole-repository entry is built but off. | Whole repositories as snapshots (P1-F2-S9), proven once and then off in the nightly run. | **Named gap:** a subset can miss a dependency that a whole snapshot has. The whole-repository entry closes that gap. It was proven once on 2026-11-28 and is off in the nightly run. | [02](02-dmz-acquire.md), [09](09-pilots-and-gate-1.md) |
| Volume | The first check run sends about 12 GiB with OpenShift. Check 5 sends about as much again. | Several terabytes, so unchanged content is skipped. | **Same rule:** the skip-if-unchanged fetch is built and runs in the lab. Only the sizes differ. | [02](02-dmz-acquire.md) |
| Acquire host | acquire01 is long-lived, with 2 GB of RAM. Only its job containers are fresh. | A short-lived runner host. | **Named gap:** the host holds a login between runs. It sits in the DMZ and reaches only the intake and the DMZ GitLab. | [02](02-dmz-acquire.md) |
| Scan and analysis workers | The scan runs in the job's own container, which can reach Nexus. Each analysis tool gets a fresh network namespace, with offline switches too. | A disposable worker with no network and no route to the signing service (plan decision P.14). | **Named gap:** the analysis tools get no network, because each runs in a fresh network namespace. `clamscan` runs next to Nexus as a recorded P.14 exception, limited by the memory cap and the throw-away container. | [04](04-vetting-recheck.md) |
| Scanner databases | One feed drop every night. Over 14 days old, every analysed item needs approval. | The same age rule, with a weekly cadence. | **Same rule:** the age is recorded and the rule sends stale results to a person. Only the schedule changes. | [04](04-vetting-recheck.md) |
| Quiet windows | Lab jobs avoid set times of day. Only people and docs keep the windows. The bundle build refuses a start outside :00 to :14 UTC. | Guards the system enforces: turns for jobs that change the same store, caps and deploy freezes. Issue [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158). | **Named gap:** a clock rule only works if everyone remembers it. Production needs guards that do not. | [08](08-bundle-build.md), [05](05-lab-and-operations.md) |
| Targets | One target, target A. There is no OpenShift cluster. `ocp-load` serves the operator images, and the cluster files are published but nothing applies them. | One bundle and one import station per target. A cluster owner applies the files and trusts the registry's CA. | **Named gap:** a second target repeats the pattern with its own manifest and lock. The cluster owner does the cluster step. | [06](06-target-a-store.md), [09](09-pilots-and-gate-1.md) |
| Image-mode host image | The vendor's AlmaLinux bootc image, pulled from target A's registry. The pilot follows `:stable`. | The program's own image, built and carried through the chain (P3-F6), or the vendor image. | **Named gap:** the pilot proves the carry-and-serve path, not a custom image build. Phase 3 adds that. | [09](09-pilots-and-gate-1.md) |
| Host configuration | A prep play writes the CA, sshd hardening, chrony and a masked update timer. The owner upgrades by hand and reboots. | Configuration management owns the same files. A policy sets when the timer runs, and the owner opts in. | **Same rule:** Ansible is the configuration management, and the files are the same. The lab runs it from one place. | [09](09-pilots-and-gate-1.md) |
| The PXE VM and the registry login | The PXE VM serves Kickstarts to every lab address, and they carry the registry's push login. acquire01 holds that login too. | A pull-only login for the DMZ, and a closed PXE web root. Issue [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109). | **Named gap:** someone with root on acquire01 could push a new `bootc/server:stable`. This is a known way around the enclave firewall. | [05](05-lab-and-operations.md), [02](02-dmz-acquire.md) |
| The Gate 1 walk | The play runs from the PXE VM and reads every host, including both vetting hosts. | An auditor runs the runbook by hand, or a read-only account runs the play. | **Named gap:** the walk proves a hash match, not who wrote the file. Signed records in Phase 2 add that. | [09](09-pilots-and-gate-1.md) |
| Record retention | CI artifacts are kept 30 or 60 days. Rejected drops are deleted after 7 days. Nothing prunes the bundle staging folder. | The customer's audit period, kept somewhere longer-lived. Rejected drops go to evidence storage. A person approves a prune step. | **Named gap:** the lab keep times are fixed, and the customer audit period is not designed yet. | [02](02-dmz-acquire.md), [03](03-crossing-1-and-intake.md), [04](04-vetting-recheck.md), [08](08-bundle-build.md) |
| Bootstrap images and the drop cutoff | The bootstrap images were copied once, by hand, into the lab registry. `VET_FROM` skips test drops before 20261125. | An approved route for the bootstrap images. No cutoff in production. | **Named gap:** the copy is a recorded exception, and the cutoff only hides old test data. | [01](01-control-plane.md), [04](04-vetting-recheck.md) |

## What carries over unchanged

These parts do not depend on the stand-ins, so the lab proves the design and not just the lab.

- **The catalog.** The pins, the manifests and the lock files are the same data on any hardware.
- **The checks.** The validators and the check playbooks test rules, such as pinned sources, complete dependencies and whole drops. They do not test the lab's hosts.
- **The record formats.** Drop records, vetting verdicts, approvals, build records and custody lines keep their shape. Phase 2 adds a signature to them.
- **The playbooks' logic.** The order of the stages, the all-or-nothing import and the closure proof work the same on real hosts.

A team on real hardware changes the rows above one at a time. It then re-runs the same checks and expects the same results.
