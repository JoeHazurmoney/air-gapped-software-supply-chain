# Design

These fifteen pages describe the design as it should work in production. They are for designers, reviewers and anyone who plans a deployment. Read them in order the first time. Each page stands alone after that.

## Design versus as-built

The design says what the system should do. The [as-built pages](../03-as-built/README.md) say what the home-lab proof of concept does today. The two differ on purpose. The lab is smaller, and it builds the design in phases.

Each design page ends with `## What the lab built`, a short, honest note. It says what is built and what changed while building. It also says what is planned for Phase 2 or 3, and what is not. It links to the matching as-built page. When the two disagree, the as-built page tells you what runs today.

## The pages

| Page | What it covers |
|---|---|
| [01. Scope and assumptions](01-scope-and-assumptions.md) | What the design is for, what it covers and what it assumes. |
| [02. Architecture](02-architecture.md) | The zones, what each holds and why they are kept apart. |
| [03. Content pipelines](03-content-pipelines.md) | How each kind of content reaches the approved store. |
| [04. Vetting and evidence](04-vetting-and-evidence.md) | The checks on each item and the evidence they leave. |
| [05. Approval and findings](05-approval-and-findings.md) | Who may promote, where findings live and how urgent fixes move. |
| [06. Transfer and import](06-transfer-and-import.md) | The last crossing, the media, and how a target checks a bundle. |
| [07. Release engineering](07-release-engineering.md) | How a target's baseline is defined, versioned and proven. |
| [08. Signing and keys](08-signing-and-keys.md) | The keys, what each signature claims and the path to hardware-backed keys. |
| [09. Continuous monitoring](09-monitoring.md) | Re-checks of approved content, the recall policy and retention. |
| [10. An example control mapping](10-control-mapping-example.md) | How the design's evidence lines up with one widely used control catalog. |
| [11. Options: good, better, best](11-options.md) | The tool choices behind the design and the recommended ones. |
| [12. Network automation](12-network-automation.md) | An adjacent pattern for provisioning network devices. Not built. |
| [13. SLSA build levels](13-slsa-build-levels.md) | The SLSA build levels and where Phase 1 stands. Gate 2 requires Build L1 and L2, and Gate 3 requires Build L3. |
| [14. From the internet to the approved store](14-from-the-internet-to-the-approved-store.md) | Why content crosses as one drop per kind, and its whole path from a vendor to the approved store. |
| [15. An example post-quantum readiness mapping](15-pqc-readiness-example.md) | How the design gets ready for post-quantum signing, mapped against CNSA 2.0, with a status for each item. |

## Phases

The [Phase 1 one-shot backlog](../07-roadmap/02-phase-1-one-shot.md) maps each of its stories to a design section. Each design page names the features that build it, just above its first heading.

Phase 1 (Foundation) is done. Phase 2 (Trust) adds signing keys in a hardware module, signed records and imports that fail closed. Its signatures use ML-DSA-87 beside ECDSA P-384. Phase 3 (Automate) adds automated policy gates, change-only bundles, drift reports, signed recall lists and internal builds. The status notes on each page use these names.
