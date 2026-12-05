# Starting from zero: eight small wins

This page is for a team that has nothing built yet. It shows the design as eight small wins. Each win is useful on its own, and each one builds on the one before.

The design is large, and it can look too big to start. It isn't. The proof of concept in this repository already did each of these eight steps in a home lab. So you start with working code and docs.

## Why start small

A design this size is easy to admire and hard to begin. If the first slice has to deliver everything, nothing gets started.

A small first slice works better. It shows a real benefit within days. That gets work going, and the early benefit builds momentum for the next step.

The eight wins below follow the order of the whole path, from the source list to a patched host. A team need not build them in this order. Each win leaves the team in a better place than before, even if the work stops there.

## Today's process, and what could go wrong

Many teams pull software by hand. A person downloads an item, checks it as well as they can, and carries it across. That works while the list is short. Here is what could go wrong as it grows.

- **Problem A: something is missed.** A person pulls software by hand. An item, a version or a dependency could be missed or forgotten. A missing dependency might only show up on the far side, when a target can't install what it needs.
- **Problem B: something bad comes in.** Malicious content could come in by accident. Someone could also slip it in on purpose, because a manual pull might never compare what arrives with what was approved.
- **Problem C: the check is thin.** If the only vetting is an antivirus scan, it would catch little of problems A and B. A scan can't tell that a wanted file is missing, and it might not spot a file that was swapped.

The eight wins remove these one by one. The [risks this removes](02-the-whole-path.md#the-risks-this-removes) section of the overview has more on the checks behind them.

## The eight wins

```mermaid
flowchart LR
  W1["1 Write down what we run<br/>MVP"]
  W2["2 Fetch it automatically"]
  W3["3 Send it through one door"]
  W4["4 Check it again inside"]
  W5["5 Approve and promote"]
  W6["6 Pack a bundle per target"]
  W7["7 Import and serve"]
  W8["8 Patch and prove it"]
  W1 -->|"pins to fetch"| W2
  W2 -->|"checked files to send"| W3
  W3 -->|"sealed drops to judge"| W4
  W4 -->|"vetted items to approve"| W5
  W5 -->|"approved content to pack"| W6
  W6 -->|"bundles to load"| W7
  W7 -->|"store to patch from"| W8
  style W1 stroke-width:4px
```

*Win 1 is the MVP, the smallest slice that is worth having. Each label on an arrow says what the win before it unlocks.*

| Win | Plain name | Feature | Delivers | Fixes | Needs first |
|---|---|---|---|---|---|
| 1 (MVP) | Write down what we run | P1-F1 Control plane | One reviewed list of versions, with dependencies checked | A | A git server with review and CI, and an owner for the list |
| 2 | Fetch it automatically | P1-F2 [DMZ](../06-reference/glossary.md#dmz) acquire | Every pin fetched by a pipeline and checked against the vendor's signature or digest | A, B (by accident) | Win 1, and a DMZ host with internet and a runner |
| 3 | Send it through one door | P1-F3 Crossing 1 and [quarantine](../06-reference/glossary.md#quarantine), with P1-F0 | Only whole, sealed drops enter, through a write-only intake | B (on purpose) | Win 2, a store with a write-only intake, and one firewall flow |
| 4 | Check it again inside | P1-F4 Vet | Signatures, malware, vulnerabilities and secrets, not just antivirus | C, B | Win 3, and scanner images and databases that came through the chain |
| 5 | Approve and promote | P1-F5 Promote | People decide on the risky items, and the rest flows into an approved store | B | Win 4, and named approvers |
| 6 | Pack a bundle per target | P1-F6 Bundle build | Each target gets only what it runs, complete, with every dependency proven | A | Win 5, a manifest and lock per target, and transfer media |
| 7 | Import and serve | P1-F7 Target import and serve, with P1-F0 | One checked, all-or-nothing load per target, into a store only the import can write | B | Win 6, and a store inside the target |
| 8 | Patch and prove it | P1-F8 Pilots patched | Patch with dnf or bootc, and trace any file to its vendor | A, B, C, shown end to end | Win 7, and one host of each kind |

P1-F0 is the lab's enclaves and media. It has no win of its own. It folds into wins 3 and 7, where the first crossing and the target's store need it.

## Win 1: Write down what we run

Feature P1-F1, Control plane. This is the MVP.

- **What it delivers.** One reviewed list of every product and version the target runs, with its dependencies. Entries merge only through review. Validators fail a source that floats and a dependency that is missing.
- **Fixes.** Problem A. Nobody picks versions from memory, so an item can't be forgotten without a reviewer seeing the gap.
- **Needs first.** A git server with review and CI, and a named owner for the list.
- **Leaves for later.** Pulls are still by hand, but they now come from the list.
- **See it working.** The entries and validators are in `catalog/`. The target A manifest is in `lab/seed/manifests/`. The check that proves a bad manifest can't merge is `lab/playbooks/manifest_checks.yml`. The full story is page [01, Control plane](../03-as-built/01-control-plane.md).

## Win 2: Fetch it automatically

Feature P1-F2, DMZ acquire.

- **What it delivers.** A pipeline fetches every pin in the list. It checks each file against the vendor's signature or digest before keeping it, and it writes a record.
- **Fixes.** Problem A, because nobody downloads by hand or forgets an item. It also fixes problem B when the bad content comes in by accident, such as a wrong or swapped file.
- **Needs first.** Win 1, and a DMZ host with internet access and a runner.
- **Leaves for later.** The transfer is still by hand, and nothing is checked again inside.
- **See it working.** The pipeline and its tests are in `lab/seed/dmz-acquire/`. The checks are `lab/playbooks/acquire_oci_checks.yml`, `lab/playbooks/acquire_rpm_checks.yml` and `lab/playbooks/acquire_raw_checks.yml`. The full story is page [02, DMZ acquire](../03-as-built/02-dmz-acquire.md).

## Win 3: Send it through one door

Feature P1-F3, Crossing 1 and quarantine. P1-F0 folds in here, because the intake and the firewall flow need the lab's enclaves.

- **What it delivers.** Content enters the inside only as a whole, sealed drop. The DMZ can add bytes to one folder, through a write-only intake. It can't read, list or delete there.
- **Fixes.** Problem B when someone slips something in on purpose. A half-sent or changed drop is rejected whole.
- **Needs first.** Win 2, a store with a write-only intake, and one firewall flow between the zones.
- **Leaves for later.** Content sits in quarantine, and nobody has judged it yet.
- **See it working.** The intake job and its tests are in `lab/seed/intake/`. The checks are `lab/playbooks/intake_drop_checks.yml` and the firewall play `lab/playbooks/enclave_firewall.yml`. The full story is pages [03, Crossing 1 and intake](../03-as-built/03-crossing-1-and-intake.md) and [05, Lab and operations](../03-as-built/05-lab-and-operations.md).

## Win 4: Check it again inside

Feature P1-F4, Vet.

- **What it delivers.** Each file is judged again, inside the [enclave](../06-reference/glossary.md#enclave), against the reviewed [catalog](../06-reference/glossary.md#catalog). The job checks signatures and scans for malware, vulnerabilities and secrets. It trusts nothing the DMZ says.
- **Fixes.** Problem C, because antivirus alone is no longer the only vetting. It also helps with problem B, since a compromised DMZ can't vouch for bad content.
- **Needs first.** Win 3, and scanner images and databases that came through the chain.
- **Leaves for later.** There is no approval step yet, and nothing reaches a target.
- **See it working.** The job is in `lab/seed/vetting/`. The scanner image is in `lab/images/vet-tools/`. The check is `lab/playbooks/vetting_checks.yml`. The full story is page [04, Vetting re-check](../03-as-built/04-vetting-recheck.md).

## Win 5: Approve and promote

Feature P1-F5, Promote.

- **What it delivers.** People decide on the risky items. The rest flows into an approved store. A separate job moves each item by hash, and approved refuses a second upload.
- **Fixes.** Problem B. A scanner that is fooled can't put a file into approved on its own.
- **Needs first.** Win 4, and named approvers.
- **Leaves for later.** Nothing is packed for a target yet.
- **See it working.** The job setup is `lab/playbooks/promotion_job.yml`, and its check is `lab/playbooks/promotion_checks.yml`. The full story is page [07, Promote](../03-as-built/07-promote.md).

## Win 6: Pack a bundle per target

Feature P1-F6, Bundle build.

- **What it delivers.** Each target gets only what it runs, and all of it. The build takes only what the merged [lock](../06-reference/glossary.md#lock) names from the [approved store](../06-reference/glossary.md#approved-store). It proves that the target can install every package with nothing else.
- **Fixes.** Problem A, in its worst form. A missing dependency is found here, before the crossing, and not on the far side.
- **Needs first.** Win 5, a manifest and lock per target, and transfer media.
- **Leaves for later.** The target can't load the bundle yet.
- **See it working.** The build job and its tests are in `lab/seed/release/`. The setup plays are `lab/playbooks/bundle_job.yml` and `lab/playbooks/media_job.yml`. The full story is page [08, Bundle build](../03-as-built/08-bundle-build.md).

## Win 7: Import and serve

Feature P1-F7, Target import and serve. P1-F0 folds in here too, because the target's enclave and media are part of this win.

- **What it delivers.** One checked, all-or-nothing load per target. The content lands in a store that only the import account can write. Hosts read from it with no login.
- **Fixes.** Problem B. Anyone inside a target who adds content that skipped the chain is refused.
- **Needs first.** Win 6, and a store inside the target.
- **Leaves for later.** Hosts don't patch from the store yet.
- **See it working.** The import station's code is in `lab/import-station/`. The check is `lab/playbooks/target_store_checks.yml`. The full story is page [06, Target A's store](../03-as-built/06-target-a-store.md).

## Win 8: Patch and prove it

Feature P1-F8, Pilots patched.

- **What it delivers.** A package-mode host patches with `dnf`, and an image-mode host upgrades with `bootc`. Both read only from the target's store. Any installed file can be traced back to its vendor.
- **Fixes.** Problems A, B and C, shown end to end on real hosts.
- **Needs first.** Win 7, and one host of each kind.
- **Leaves for later.** Signing waits for Phase 2.
- **See it working.** The pilot plays are `lab/playbooks/pilot_dnf.yml` and `lab/playbooks/pilot_bootc.yml`. The trace is `lab/playbooks/gate1_trace.yml`. The owner's runbooks are `docs/04-runbooks/patch-a-dnf-host.md`, `docs/04-runbooks/upgrade-an-image-mode-host.md` and `docs/04-runbooks/gate-1-trace.md`. The full story is page [09, Pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md).

## The MVP: win 1

Start with win 1. It needs the least, because it needs only a git server with review and CI. It also pays off at once, since every later check uses its pins as the reference.

That is the main reason it comes first. A check can only say a file is wrong if something says what is right. The DMZ's own records can't be that, because the design never trusts the DMZ. The reviewed list can.

It is also the first stage on the path, and the lab runs it today.

Win 1 is done when two things hold:

- Entries merge only through review.
- The validators fail a floating source and a missing dependency.

Wins 1 and 2 together end forgotten downloads. The list says what to fetch, and a pipeline fetches it and checks it. That is already a big step up from pulling by hand, and the team can stop there for a while.

## After the eight wins

Phase 1 ends with the eight wins and Gate 1. The design has two more phases, and each one is useful on its own.

- **Phase 2, Trust.** Signing keys held in a hardware module, and imports that fail closed. See [phases and gates](../07-roadmap/01-phases-and-gates.md#the-three-phases) and the stories in [phases 2 and 3](../07-roadmap/03-phase-2-and-3.md).
- **Phase 3, Automate.** Automated policy gates and change-only bundles. See [phases 2 and 3](../07-roadmap/03-phase-2-and-3.md) and the [architecture](../02-design/02-architecture.md).
