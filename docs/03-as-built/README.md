# As built: what the lab proved

This section records what the home lab built and proved, stage by stage. It is for engineers who will review the design or rebuild it. Each page names its code paths and the checks that prove each claim.

## How it relates to the design

[The design](../02-design/README.md) says what the system should do in production. These pages say what the lab does today. The two differ on purpose. The lab is smaller, and it builds the design in phases.

Where they disagree, the as-built page tells you what runs. Each design page ends with a note that links back here.

The lab's Phase 1 is done. Joe declared Gate 1 on 2026-12-04, as page [09](09-pilots-and-gate-1.md) records. Signing, signed bundles and imports that fail closed are Phase 2. They are not built.

## The pages

| Page | What it covers |
|---|---|
| [01 The control plane](01-control-plane.md) | The catalog of approved software, its size budget, the system manifest and the vetting GitLab that holds them. |
| [02 DMZ acquire](02-dmz-acquire.md) | The DMZ GitLab, the fresh-container runner, acquisition records, the drop pushed to the intake and change-only acquiring. |
| [03 Crossing 1 and the intake](03-crossing-1-and-intake.md) | The write-only intake, the hourly intake job that loads quarantine, the drops ledger and the telemetry proxy. |
| [04 The vetting re-check](04-vetting-recheck.md) | The hourly vetting job: catalog re-check, malware scan, catalog match, SBOMs, vulnerability scans, records and the promotion decision. |
| [05 The lab and its operation](05-lab-and-operations.md) | Eight VMs on one Windows PC, how they are built, powered down and brought back, and how secrets are kept. |
| [06 Target A's local store](06-target-a-store.md) | The Nexus store on tgta-import01 and the import station that loads it from a bundle. |
| [07 Promotion to the approved store](07-promote.md) | Moves by hash into the approved store, the approve and refuse jobs, the index and OpenShift sets. |
| [08 The bundle build](08-bundle-build.md) | The build job, the closure proofs, the OpenShift archive and writing a bundle to media. |
| [09 Pilots and Gate 1](09-pilots-and-gate-1.md) | The dnf, container and bootc pilots, the OpenShift load, the Gate 1 walk and the Gate 1 declaration. |
| [11 Where the lab stands in for production](11-lab-vs-production.md) | Each lab stand-in, what to change on real hardware, and why it was safe for a proof of concept. |

The numbering has a gap on purpose. Page 10 moved to [01-overview/03-small-wins.md](../01-overview/03-small-wins.md), and page 12 moved to [the history folder](../superpowers/history/phase-1-pages/).

Every stage page has the same seven sections. They run from what it's for to where the code is. The owner's steps for each job are in [the runbooks](../04-runbooks/README.md).

## The whole path in short

A file starts at a vendor and crosses two boundaries before a target can use it. A later gate never trusts an earlier one. The full story is in [the overview](../01-overview/README.md).

1. **The [DMZ](../06-reference/glossary.md#dmz)** fetches the file and checks the vendor's evidence (page [02](02-dmz-acquire.md)).
2. **Crossing 1** pushes the sealed [drop](../06-reference/glossary.md#drop) one way into a write-only intake. The enclave checks the seal, and the drop loads whole or not at all (page [03](03-crossing-1-and-intake.md)).
3. **Vetting** checks each file again against the reviewed [catalog](../06-reference/glossary.md#catalog). It scans for malware and builds SBOMs and vulnerability reports (page [04](04-vetting-recheck.md)).
4. **Promotion** moves what passed into the [approved store](../06-reference/glossary.md#approved-store). A person approves first where policy asks (page [07](07-promote.md)).
5. **The bundle build** takes only what the merged lock names. It proves a target can install every package with nothing else (page [08](08-bundle-build.md)).
6. **Crossing 2** carries the bundle on media to target A. The import station loads the store, and pilots patch from it (pages [06](06-target-a-store.md) and [09](09-pilots-and-gate-1.md)).

The reference for every check is a pin in the reviewed catalog, set by a person. The DMZ's own records are never the reference.

```mermaid
flowchart LR
  V["Vendors on the internet<br/>packages, images, files"]
  subgraph DMZ["DMZ: untrusted, holds no keys"]
    D["Catalog, acquire and seal<br/>checks the vendor's evidence"]
  end
  subgraph VET["Vetting enclave: no internet"]
    Q["Intake and quarantine<br/>checks the seal, whole drop or nothing"]
    R["Vetting<br/>checks again against the reviewed catalog"]
    P["Promote and bundle<br/>a person approves<br/>promote, bundle and media write are built"]
  end
  subgraph TGT["Each target: isolated"]
    I["Import and serve<br/>systems patch from it"]
  end
  V --> D
  D -->|"crossing 1: one-way push<br/>to a write-only intake"| Q
  Q --> R --> P
  P -->|"crossing 2: one-way media"| I
```

*Every box is built in the lab, and the lab has one target, target A. Signing is not built. It is Phase 2.*

```mermaid
flowchart LR
  CAT["Catalog and manifest<br/>01"] --> ACQ["DMZ acquire<br/>02"]
  ACQ --> X1["Crossing 1<br/>03"]
  X1 --> IN["Intake<br/>03"]
  IN --> Q["Quarantine<br/>03"]
  Q --> RC["Vetting re-check<br/>04"]
  RC --> PR["Promote to approved<br/>07"]
  PR --> BB["Build a full bundle<br/>08"]
  BB --> MW["Media write<br/>08"]
  MW --> TS["Import and Target A's store<br/>06"]
  TS --> PI["Pilots and Gate 1<br/>09"]
```

*The stages in order, numbered to the pages. The lab under all of them is page [05](05-lab-and-operations.md).*

A readable copy of both lab GitLabs is in [snapshots/](../../snapshots/README.md). Page [05](05-lab-and-operations.md#snapshots-of-the-lab-as-built) says how it was made and kept free of secrets.

## Where to go next

- To rebuild the lab from a bare PC, start with [the rebuild guide](../05-rebuild/README.md).
- The build steps are in [lab/README.md](../../lab/README.md).
- To see how the lab differs from a real site, read page [11](11-lab-vs-production.md).
- To start with nothing built, read [the small wins](../01-overview/03-small-wins.md).
