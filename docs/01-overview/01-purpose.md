# Purpose

This page says what problem the project solves and why it exists. It also says what the proof of concept is, and what it is not. It is for anyone who is new to the project and wants the reason before the detail.

## The problem

Some networks have no link to the internet. They are cut off on purpose, to keep them safe. But they still need software and patches. The software has to be carried in from outside.

Many teams do this by hand. A person downloads an item, checks it as well as they can, and carries it across. Each team does its own pulling. That works while the list is short. As it grows, three things go wrong.

- **Something is missed.** An item, a version or a dependency is forgotten. A missing dependency often shows up only on the far side. The target can't install what it needs, and the owner finds out too late. In production, that has cost real time.
- **Something bad comes in.** Malicious content could arrive by accident. Someone could also slip it in on purpose, because a hand pull may never compare what arrives with what was approved.
- **The check is thin.** If the only vetting is an antivirus scan, it catches little of the first two problems. A scan can't tell that a wanted file is missing, and it may not spot a file that was swapped.

## The goal

The project designs one controlled path in. Software is fetched once and vetted once. Each isolated target then gets only the software it runs. Every delivered file can be traced back to a reviewed, version-controlled baseline.

```mermaid
flowchart LR
  subgraph TODAY["Today: each team pulls by hand"]
    T1["Team 1 pulls"] --> N1["Network 1"]
    T2["Team 2 pulls"] --> N2["Network 2"]
    T3["Team 3 pulls"] --> N3["Network 3"]
  end
  subgraph PATH["The design: one path"]
    F["Fetch once"] --> VT["Vet once"] --> AP["Approve once"]
    AP --> B1["Bundle for target 1"]
    AP --> B2["Bundle for target 2"]
    AP --> B3["Bundle for target 3"]
  end
```

*Three networks are drawn to show the idea. The lab has one target.*

Four ideas shape the design.

- **One path in, with no side doors.** Every file takes the same route.
- **A later gate never trusts an earlier one.** Each gate checks again against a list that a person reviewed. The DMZ's own records never count as proof.
- **People decide, and the pipeline enforces.** The pipeline makes sure no step is skipped. People make the risk calls.
- **Missing dependencies are found early.** The bundle build checks closure against the target's baseline before the bundle crosses. A package-mode host needs its own install to prove it ([page 09](../03-as-built/09-pilots-and-gate-1.md)).

[The whole path](02-the-whole-path.md) tells the story step by step. The [design](../02-design/README.md) describes the production design in full.

## What the proof of concept is

The proof of concept is a working copy of the design, built step by step in a home lab. The lab is eight virtual machines on one Windows PC. It runs the whole path. A real vendor release went from a merge request to a target in it on 2026-12-04, as [page 09](../03-as-built/09-pilots-and-gate-1.md) records.

The lab exists to prove the path before anyone builds it for real. It also gives a team working code, checks and runbooks to start from. [Starting from zero: eight small wins](03-small-wins.md) shows how a team could begin.

The lab was built in phases. Each phase works on its own, and a [gate](../06-reference/glossary.md#gate) proves it before the next one starts. Phase 1 is done. Joe declared Gate 1 on 2026-12-04. [What Phase 1 proved](04-what-phase-1-proved.md) says what that means.

## What it is not

The proof of concept is not a production system. Keep these limits in mind.

- **It runs on one PC.** A real site uses separate hardware and a real firewall. [Page 11](../03-as-built/11-lab-vs-production.md) lists each lab stand-in and what to change.
- **It has one target.** The lab has one target, target A. Production has several, with different baselines.
- **It uses representative content, not full volume.** Disk is limited. The catalog keeps the big items out, and notes their sizes.
- **It is unsigned.** Signing keys, signed bundles and imports that fail closed are Phase 2. They are not built.
- **It does not replace the host scanners a site already runs.** The design adds checks before deployment. It sits beside those scanners.

The [roadmap](../07-roadmap/README.md) lists what is still unproven and what comes next.

## Where to go next

- [The whole path](02-the-whole-path.md) follows one file from the vendor to a patched host.
- [Starting from zero: eight small wins](03-small-wins.md) is for a team with nothing built.
- [What Phase 1 proved](04-what-phase-1-proved.md) is the honest status.
