# The whole path

This page tells the story of one file, from a vendor on the internet to a patched host. It is for anyone who needs the full picture before reading a stage page. Each stage below links to what the lab built, what the design says and how to run it.

The design brings third-party software into isolated systems through one controlled path. Software comes in from the internet once, and it is vetted once. Each isolated target then receives only the software it runs. Every delivered file can be traced back to a reviewed, version-controlled baseline.

## The path in one picture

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

A file starts at a vendor and crosses two boundaries before a target can use it. The [DMZ](../06-reference/glossary.md#dmz) faces the internet and holds no signing keys. The vetting [enclave](../06-reference/glossary.md#enclave) has no route to the internet. Each target is isolated too.

## The stages, one at a time

| Stage | What happens | What the lab built | The design | The owner's steps |
|---|---|---|---|---|
| Catalog and manifest | People write down every product and version, with its dependencies. Reviewers merge the list. | [01 The control plane](../03-as-built/01-control-plane.md) | [03 Content pipelines](../02-design/03-content-pipelines.md) | [Add a product to the catalog](../04-runbooks/add-a-product-to-the-catalog.md) |
| Acquire, in the DMZ | A pipeline fetches each pin. It checks the vendor's signature or digest, and seals the files into a [drop](../06-reference/glossary.md#drop). | [02 DMZ acquire](../03-as-built/02-dmz-acquire.md) | [03 Content pipelines](../02-design/03-content-pipelines.md) | [Run and check a DMZ acquisition](../04-runbooks/run-and-check-a-dmz-acquisition.md), and [Move a product to a new version](../04-runbooks/move-a-product-to-a-new-version.md) |
| Crossing 1 and intake | The DMZ pushes the drop one way into a write-only intake. The enclave checks the seal, and the drop loads whole or not at all. | [03 Crossing 1 and the intake](../03-as-built/03-crossing-1-and-intake.md) | [02 Architecture](../02-design/02-architecture.md) | [Review an import and handle a reject](../04-runbooks/review-an-import-and-handle-a-reject.md) |
| Vet and re-check | Each file is judged again against the reviewed catalog. It is scanned for malware and vulnerabilities, and gets a verdict. | [04 The vetting re-check](../03-as-built/04-vetting-recheck.md) | [04 Vetting and evidence](../02-design/04-vetting-and-evidence.md) | [Read a vetting verdict](../04-runbooks/read-a-vetting-verdict.md) |
| Approve and promote | A person approves where policy asks. Passed items move into the [approved store](../06-reference/glossary.md#approved-store). | [07 Promotion](../03-as-built/07-promote.md) | [05 Approval and findings](../02-design/05-approval-and-findings.md) | [Approve and promote content](../04-runbooks/approve-and-promote-content.md) |
| Build a bundle | The build takes only what the merged [lock](../06-reference/glossary.md#lock) names. It checks closure against the target's bootc baseline. A package-mode host is proved only by its own install, as [page 09](../03-as-built/09-pilots-and-gate-1.md) shows. | [08 The bundle build](../03-as-built/08-bundle-build.md) | [07 Release engineering](../02-design/07-release-engineering.md) | [Build a bundle and write it to media](../04-runbooks/build-a-bundle-and-write-it-to-media.md) |
| Carry it across | The [bundle](../06-reference/glossary.md#bundle) goes on media, one way, to the target. | [08 The bundle build](../03-as-built/08-bundle-build.md) | [06 Transfer and import](../02-design/06-transfer-and-import.md) | [Build a bundle and write it to media](../04-runbooks/build-a-bundle-and-write-it-to-media.md) |
| Import at the target | The import station checks the bundle and loads the target's store, all or nothing. | [06 Target A's local store](../03-as-built/06-target-a-store.md) | [06 Transfer and import](../02-design/06-transfer-and-import.md) | [Import a bundle at a target](../04-runbooks/import-a-bundle-at-a-target.md) |
| Hosts pull | Hosts patch with `dnf` or `bootc`, and pull images by digest. They read only from the target's store. | [09 Pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md) | [06 Transfer and import](../02-design/06-transfer-and-import.md) | [Patch a dnf host](../04-runbooks/patch-a-dnf-host.md) |

The lab under every stage is [05 The lab and its operation](../03-as-built/05-lab-and-operations.md). To follow one release through all of them, read [Follow one release end to end](../04-runbooks/follow-one-release-end-to-end.md).

## What the whole will provide

When all three phases are built, the design gives users:

- one path in, where each piece of software is fetched once and vetted once;
- nothing on a target that wasn't vetted and approved by a person;
- each target receiving only the software it runs;
- every installed file traceable to an approved baseline;
- a DMZ that is never trusted, so a compromise there can't vouch for bad content;
- signed bundles and imports that fail closed (Phase 2), then automated policy and change-only bundles (Phase 3).

Phase 1 is built and Gate 1 is declared. [What Phase 1 proved](04-what-phase-1-proved.md) says what that covers. The signing items are not built.

## How a file earns trust

Every file passes through gates, and a later gate never trusts an earlier one.

```mermaid
flowchart LR
  V["Vendor<br/>(GitHub, Docker Hub,<br/>Red Hat, ...)"] --> A
  subgraph DMZ
    A["1. Acquire<br/>check vendor evidence<br/>against DMZ catalog pins"]
  end
  subgraph Enclave["Vetting enclave"]
    I["2. Intake<br/>check the DMZ's seal<br/>(SHA256SUMS, records, sender)"]
    Q["Quarantine"]
    T["3. Vetting<br/>check against the<br/>reviewed catalog's pins"]
    P["4. Promotion<br/>'passed' files only"]
  end
  A -->|"sealed drop"| I -->|"whole drop, or nothing"| Q --> T -->|"per file"| P
```

1. **The DMZ** checks the vendor's evidence before anything leaves. A failure stops the file there.
2. **The intake** checks the DMZ's seal. It proves the drop arrived exactly as the DMZ sealed it. A failure rejects the whole drop.
3. **Vetting** checks each file again, inside the enclave, against the reviewed catalog. A failure rejects that one file.
4. **Promotion** takes only files that vetting passed. Where policy asks, a person approves first. The job reads each copy back and checks its hash.
5. **The bundle build** takes only what is in the approved store, and only what the merged lock names. It checks each hash again, and checks closure against the target's bootc baseline. For a package-mode host, only that host's own install proves closure ([page 09](../03-as-built/09-pilots-and-gate-1.md)).

The reference for every check is a [pin](../06-reference/glossary.md#pin) in the reviewed [catalog](../06-reference/glossary.md#catalog), set by a person. The DMZ's own records are never the reference. They say where to look, and they never prove that a file is good.

The seal has a limit. It proves a drop arrived as the DMZ sealed it. It can't prove the vendor made the content, because a compromised DMZ could seal anything. That is why gate 3 exists.

Gate 3 gives each file one [verdict](../06-reference/glossary.md#verdict).

| Verdict | Meaning | May it be promoted? |
|---|---|---|
| `passed` | Every check ran and passed | Yes |
| `rejected` | A check ran and failed | Never |
| `not-checkable` | A needed pin or piece of evidence is missing, and a code says which | Never on its own |

A file can be properly signed and still not be one the team asked for. So vetting also matches each file to the catalog. An item the merged catalog doesn't name is rejected. Page [04](../03-as-built/04-vetting-recheck.md) has the detail, and the [codes page](../06-reference/codes.md) lists each code.

## The risks this removes

Pulling software by hand carries risks. These are a few examples of what could go wrong.

- A manual pull could miss a package, a version or a dependency.
- Malicious content could come in by accident, or be slipped in on purpose.
- An antivirus scan alone would catch little of that.
- A signature check alone can pass changed bytes. In a 2026-11-22 test, a flipped byte in an RPM's signature tag still passed `rpm -K`. So the DMZ also checks a sha256 against the repo's metadata ([02](../03-as-built/02-dmz-acquire.md)).

The design answers in two ways. Pulls are standard and automatic, driven by a reviewed catalog, so nobody picks versions by hand. And every file is checked before it is trusted.

Each stage removes a different risk. The table says how, and the page holds the proof.

| Stage | Risk it removes | How | Proven by |
|---|---|---|---|
| Catalog and manifest | A missed package, version or dependency | Every product is pinned in a reviewed file. Validators fail a floating source or a missing dependency. | [01](../03-as-built/01-control-plane.md) |
| DMZ acquire | A wrong file taken by hand, or a swapped one | Each file is checked against the vendor's signature or digest, in a fresh container. | [02](../03-as-built/02-dmz-acquire.md) |
| Crossing 1 and intake | Something slipped in on the crossing, or a half-sent drop | The DMZ can only add bytes to one folder. The enclave checks each drop against its hash list. | [03](../03-as-built/03-crossing-1-and-intake.md) |
| Vetting re-check | A compromised DMZ vouching for bad content, or malware in a vendor's file | Each file is judged again against the reviewed catalog and scanned with ClamAV. | [04](../03-as-built/04-vetting-recheck.md) |
| Promote to approved | A scanner that is fooled putting a file into approved, or approved content changing | A separate job moves each item by hash. A person approves where policy asks. | [07](../03-as-built/07-promote.md) |
| Build a full bundle | A missing dependency on an air-gapped target, or a half-built or changed bundle | Only what the merged lock names, with every hash checked. Closure is solved against the bootc baseline. | [08](../03-as-built/08-bundle-build.md) |
| Target A's store | Anyone inside a target adding content that skipped the chain | One account, `import`, can write. | [06](../03-as-built/06-target-a-store.md) |
| The dnf pilot | A key trusted because the store served it, or a host that still reaches a vendor repo | Each key is checked against the catalog's pin. Only target A's repos are enabled. | [09](../03-as-built/09-pilots-and-gate-1.md) |
| The container pilot | A host pulling an image the bundle doesn't carry, or one that changed under a tag | The pull is by the digest in the bundle. A pull of an image the bundle lacks fails. | [09](../03-as-built/09-pilots-and-gate-1.md) |
| The bootc upgrade | An image-mode host that loses its trust anchor or update policy, or can't undo a bad upgrade | A prep step writes host-local files first. The host upgrades and rolls back with `bootc`. | [09](../03-as-built/09-pilots-and-gate-1.md) |
| OpenShift content | A cluster that would pull operator images from outside, or files that name another registry | `ocp-load` mirrors from target A's registry, checks every image by digest and publishes the files last. | [09](../03-as-built/09-pilots-and-gate-1.md) |
| The lab | A host that should be isolated, but isn't | Every host comes from code. A check shows the isolated hosts have no direct route out. | [05](../03-as-built/05-lab-and-operations.md) |

Five checks are built into this path:

- **Vendor signatures and digests**, checked in the DMZ before a file is kept.
- **The hash list on the crossing**, where the enclave re-hashes each file against the drop's `SHA256SUMS`.
- **All-or-nothing drops**, so a drop loads whole or is rejected whole.
- **The re-check against the reviewed catalog**, inside the enclave, which trusts nothing the DMZ says.
- **A ClamAV malware scan** of every item, using a database that came through the chain ([04](../03-as-built/04-vetting-recheck.md)).

## Trust boundaries

- **The DMZ** has internet access. It holds no signing keys and no system manifests. It can add bytes to one folder in the intake, and it can't read, list or delete there.
- **The DMZ can't reach the rest of Nexus.** `caddy-nexus` refuses DMZ addresses, and Nexus publishes no port.
- **The vetting enclave** has no route to the internet. The one exception is vet-store01's telemetry proxy to two Sonatype hosts ([page 03](../03-as-built/03-crossing-1-and-intake.md)). In the lab, each host's firewall refuses the DMZ except the two named flows ([page 05](../03-as-built/05-lab-and-operations.md)).
- **The DMZ's records point, they don't prove.** The re-check treats them as hints for where to look. It calls only enclave hosts ([page 04](../03-as-built/04-vetting-recheck.md)).
- **Target A** has no route to the internet, apart from its Nexus telemetry to the same two Sonatype hosts. Its store accepts writes only from the `import` account, and only target A's hosts and the PXE VM can reach it ([page 06](../03-as-built/06-target-a-store.md)).
- **Keys and secrets** are not in this repo. Each GitLab has its own secrets, so a stolen DMZ secret can't open the enclave's GitLab.
- **The firewall rules between the zones were proven live on 2026-11-28.** Two named flows are allowed, and the rest are refused and logged. The PXE VM and the registry's push login are a named way around it, tracked in [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).

## Where to go next

- [What Phase 1 proved](04-what-phase-1-proved.md) says what Gate 1 showed and what it did not.
- [A drop's path through Nexus](05-a-drop-through-nexus.md) shows each Nexus repository side by side, from intake to approved.
- [The as-built section](../03-as-built/README.md) has one page per stage.
- [The roadmap](../07-roadmap/README.md) lists what comes next.
