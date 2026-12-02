# A secure software supply chain: what's built so far

## What this is

This repository holds an architecture for a secure software supply chain. It brings third-party software into isolated systems through one controlled path. Software comes in from the internet once, and it is vetted once. Each isolated target then receives only the software it runs. Every delivered file can be traced back to a reviewed, version-controlled baseline.

The design is in [cross-enclave-architecture.md](../../cross-enclave-architecture.md). This repository also holds a working proof of concept of it, built step by step in a home lab. These pages describe what that proof of concept has built and proven so far.

## Three phases

The design is built in three phases. Each phase is usable on its own, and a gate proves it before the next one starts.

- **Phase 1, Foundation.** The catalog, the DMZ acquire, the vetting enclave and its store, image SBOMs, and a hash list on every crossing. It ends at Gate 1: a pilot system patched from a bundle.
- **Phase 2, Trust.** Signing keys held in a hardware module, vetting attestations, and target imports that fail closed. It ends at Gate 2: only signed bundles import.
- **Phase 3, Automate.** Automated policy gates, change-only bundles, drift reports, signed recall lists and internal builds.

Phase 1 alone replaces hand transfers with a repeatable, hash-checked path. The proof of concept is in Phase 1. These pages cover its first half, the promote stage and the bundle build, plus target A's local store.

## The whole path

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
  P -.->|"crossing 2: one-way media"| I
  classDef planned stroke-dasharray: 5 5
  class I planned
```

*Solid boxes are built, at least in part. Dashed boxes are not built yet. The lab's one exception to "no internet" is under [Trust boundaries](#trust-boundaries).*

## How a file earns trust

Every file passes through gates, and a later gate never trusts an earlier one.

1. **The DMZ** checks the vendor's evidence before anything leaves.
2. **The intake** checks the DMZ's seal. It proves the drop arrived exactly as the DMZ sealed it.
3. **Vetting** checks each file again, inside the enclave, against the reviewed catalog.
4. **Promotion** takes only files that vetting passed. Where policy asks, a person approves first. The job reads each copy back and checks its hash. It is built ([07](07-promote.md)).
5. **The bundle build** takes only what is in the approved store, and only what the merged lock names. It checks each hash again, and proves that a target can install every package with nothing else. For OpenShift, it mirrors the archive again from the approved registry and checks it against the lock. It is built ([08](08-bundle-build.md)). Writing the bundle to media is built too, and proven live on m2 (also [08](08-bundle-build.md)).

The reference for every check is a pin in the reviewed catalog, set by a person. The DMZ's own records are never the reference. [trust-gates-and-evidence.md](../trust-gates-and-evidence.md) explains each gate.

## What the whole will provide

When all three phases are built, the design gives users:

- one path in, where each piece of software is fetched once and vetted once;
- nothing on a target that wasn't vetted and approved by a person;
- each target receiving only the software it runs;
- every installed file traceable to an approved baseline;
- a DMZ that is never trusted, so a compromise there can't vouch for bad content;
- signed bundles and imports that fail closed (Phase 2), then automated policy and change-only bundles (Phase 3).

These describe the full design. The rest of this page says what's built.

## What's built so far

This set describes the first half of the proof of concept. It covers the catalog, the DMZ acquire, the first crossing, the intake, quarantine and the vetting re-check with its malware scan. It also covers the promote stage into the approved store, and target A's local store. The store is loaded from a bundle by the import station, which is built and proven live. The first pilot, a package-mode host, patches from that store. The second, a bootc host, pulls the approved runner image by digest from the store's registry. That host then moves to the vendor image in the registry, upgrades and rolls back ([09](09-pilots-and-gate-1.md)). The OpenShift operator images are then served from the same registry, with cluster files that name only it ([09](09-pilots-and-gate-1.md)). It is for an engineer who will review the design or rebuild it. Each stage has its own page, with its code paths and the checks that prove it.

## The risks this removes

Pulling software by hand carries risks. These are a few examples of what could go wrong.

- A manual pull could miss a package, a version or a dependency.
- Malicious content could come in by accident, or be slipped in on purpose.
- An antivirus scan alone would catch little of that.
- A signature check alone can pass changed bytes. Page 02 records a flipped byte in an RPM's signature tag that still passed `rpm -K`. So a sha256 check against the repo's metadata is added ([02](02-dmz-acquire.md)).

The design answers in two ways. Pulls are standardized and automated, driven by a reviewed catalog, so nobody picks versions by hand. And every file is checked before it is trusted.

Five checks are built:
- **Vendor signatures and digests**, checked in the DMZ before a file is kept.
- **The hash list on the crossing**, where the enclave re-hashes each file against the drop's `SHA256SUMS`.
- **All-or-nothing drops**, so a drop loads whole or is rejected whole.
- **The re-check against the reviewed catalog**, inside the enclave, which trusts nothing the DMZ says.
- **A ClamAV malware scan** of every file, package and image layer, using a database that came through the chain. It is built. Its live proof has not run yet.

SBOMs are next. They are not built.

## The built half, stage by stage

```mermaid
flowchart LR
  CAT["Catalog and manifest<br/>01"] --> ACQ["DMZ acquire<br/>02"]
  ACQ --> X1["Crossing 1<br/>03"]
  X1 --> IN["Intake<br/>03"]
  IN --> Q["Quarantine<br/>03"]
  Q --> RC["Vetting re-check<br/>04"]
  RC --> PR["Promote to approved<br/>07"]
  PR --> BB["Build a full bundle<br/>08"]
  BB -.-> NEXT["Media write and import<br/>built, see 06 and 08"]
  style NEXT stroke-dasharray: 5 5
  NEXT -.-> TS["Target A's store<br/>holds two bundles<br/>06"]
```

The lab under all of this is page [05](05-lab-and-operations.md). Promotion, which sits between vetting and the bundle build, is page [07](07-promote.md). The bundle build is page [08](08-bundle-build.md). Target A's local store, loaded by the import station, is page [06](06-target-a-store.md).

## What each stage fixes

| Stage | Risk it removes | How | Proven by | Page |
|---|---|---|---|---|
| Catalog and manifest | A missed package, version or dependency | Every product is pinned in a reviewed file. Validators fail a floating source or a missing dependency. A bad manifest can't merge. | `gitlab_checks.yml`, `manifest_checks.yml`, a measured size record | [01](01-control-plane.md) |
| DMZ acquire | A wrong file taken by hand, or a swapped one | Each file is checked against the vendor's signature or digest, in a fresh container, and gets a record. | `acquire_oci_checks.yml`, `acquire_rpm_checks.yml`, `acquire_raw_checks.yml` | [02](02-dmz-acquire.md) |
| Crossing 1 and intake | Something slipped in on the crossing, or a half-sent drop | The DMZ can only add bytes to one folder. The enclave checks each drop against its hash list, and it loads whole or not at all. | `nexus_checks.yml`, `intake_drop_checks.yml` | [03](03-crossing-1-and-intake.md) |
| Vetting re-check | A compromised DMZ vouching for bad content, or malware in a vendor's file | Each file is judged again against the reviewed catalog and scanned with ClamAV. A verdict is `passed`, `rejected` or `not-checkable`. | `vetting_checks.yml`, recorded in [PR #64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) | [04](04-vetting-recheck.md) |
| Promote to approved | A scanner that is fooled putting a file into approved, or approved content changing | A separate job under its own identity moves each item by hash. Approved refuses a second upload. A person approves where policy asks. | `promotion_checks.yml`, recorded on [issue #142](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/142) | [07](07-promote.md) |
| Build a full bundle | A missing dependency on an air-gapped target, or a half-built or changed bundle | The job takes only what the merged lock names, from the approved store, and checks every hash. `dnf` reads each repository, and every package must install from the bundle alone. The OpenShift archive is mirrored again from the approved registry and checked against the lock. One hash list covers the folder. | A live build on 2026-11-30, recorded on [issue #154](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/154) | [08](08-bundle-build.md) |
| Target A's store | Anyone inside a target adding content that skipped the chain | One account, `import`, can write. Pilots read with no login. Hosts outside target A get 403. | `target_store_checks.yml`, recorded on [issue #107](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/107) | [06](06-target-a-store.md) |
| The dnf pilot | A key trusted because the store served it, or a host that still reaches a vendor repo | Each key is checked against the catalog's pin before it is imported. Only target A's four repos are enabled, with `gpgcheck=1`. The host patches by advisory with plain `dnf`. | `pilot_dnf.yml`, `pilot_dnf_checks.yml`, recorded on [issue #168](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/168). The runner install is also recorded there (2026-11-30). | [09](09-pilots-and-gate-1.md) |
| The container pilot | A host pulling an image the bundle doesn't carry, or one that changed under a tag | The play reads the digest from the bundle's `resolved.yaml`, pulls by that digest, and runs the image. A pull of an image the bundle lacks must fail with "manifest unknown". | `pilot_podman_checks.yml`, recorded on [issue #174](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/174) | [09](09-pilots-and-gate-1.md) |
| The bootc upgrade | An image-mode host that loses its trust anchor or its update policy when the image changes, or that can't undo a bad upgrade | A prep step writes the CA, the sshd hardening, chrony and a masked update timer into `/etc` first. The host follows the registry's `:stable` tag, upgrades with `bootc upgrade`, and rolls back with `bootc rollback`. The owner's steps are in [the runbook](../runbooks/upgrade-an-image-mode-host.md). | `pilot_bootc.yml`, `pilot_bootc_checks.yml`, recorded on [issue #175](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/175) | [09](09-pilots-and-gate-1.md) |
| OpenShift content in target A | A cluster that would pull operator images from outside, or cluster files that name another registry | `ocp-load` runs oc-mirror disk-to-mirror on the import station. It checks every mirror field, the rebuilt catalog and every image by digest, and it publishes the files last. A failed load puts the tags back. The operator's steps are in [the runbook](../runbooks/load-openshift-content.md). | `ocp_load_checks.yml`, recorded on [issue #176](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/176) | [09](09-pilots-and-gate-1.md) |
| The lab | A host that should be isolated, but isn't | Every host comes from code. A check shows the isolated hosts have no direct route to the internet. | `isolated.yml`, `lab_health.yml` | [05](05-lab-and-operations.md) |

Each page's "What was proven" section lists the claims and the exact check behind each one. The re-check passes images and RPMs once their drops carry the vendor's evidence. Page 04 has the detail.

## Trust boundaries

- **The DMZ** has internet access. It holds no signing keys and no system manifests. It can add bytes to one folder in the intake, and it can't read, list or delete there.
- **The DMZ can't reach the rest of Nexus.** `caddy-nexus` refuses DMZ addresses, and Nexus publishes no port.
- **The vetting enclave** has no route to the internet. The one exception is vet-store01's telemetry proxy to two Sonatype hosts ([page 03](03-crossing-1-and-intake.md)). The re-check job calls only enclave hosts ([page 04](04-vetting-recheck.md)). In the lab, each host's firewall refuses the DMZ (P1-F0-S4, [page 05](05-lab-and-operations.md)).
- **The DMZ's records point, they don't prove.** The re-check treats them as hints for where to look.
- **Target A** has no route to the internet, apart from its Nexus telemetry to the same two Sonatype hosts. Its store accepts writes only from the `import` account, and only target A's hosts and the PXE VM can reach it ([page 06](06-target-a-store.md)).
- **Keys and secrets** are not in this repo. Each GitLab has its own secrets, so a stolen DMZ secret can't open the enclave's GitLab.
- **Firewall rules between the zones were proven live on 2026-11-28.** Firewalld on each lab host allows two named flows and refuses and logs the rest. A second nftables table covers podman's published ports (pages [03](03-crossing-1-and-intake.md) and [05](05-lab-and-operations.md)). Credentials and the gateway are the second layer. The PXE VM and the registry's push login are a named way around it, tracked in [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).

## In flight and next

These are open. None is described as built anywhere in this set.

- [#56](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56), the catalog travelling inward as a reviewed change (P1-F1-S5): [PR #60](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/60).
- [#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57), drop evidence for images and RPMs (P1-F4-S1 part A): [PR #61](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/61).
- [#49](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/49), the seed update for stale merge requests: [PR #54](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/54).
- [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), the admin-token rule for shared playbooks: [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70).
- [#85](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/85), the malware scan in vetting (P1-F4-S2): built, and the live proof is to come. See [page 04](04-vetting-recheck.md).
- [#16](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/16): P1-F1-S7, work instructions for catalog changes. The first full run will be the next runner bump.
- [#72](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/72): wrong line endings in lab copies.

Next, not built:
- catalog match, per-file vetting records, and SBOMs with vulnerability scans;
- Phase 2: signing keys, signed bundles and imports that fail closed.

The Gate 1 walk (P1-F8-S4) is built. It traced one file and one image back to the vendor, and it ran live on 2026-11-30 ([09](09-pilots-and-gate-1.md)). Every PASS is a hash match on an unsigned chain.

## How to read the rest

IDs like P1-F4-S2 name stories in the project's plan: phase, feature, story. Start with the page for the stage you care about. Each page has the same seven sections: what it's for, how it works, key decisions, what was proven, lab versus production, limits, and where the code is. Some pages add a section of their own, such as page 09's runner install.

- [01 The control plane](01-control-plane.md)
- [02 DMZ acquire](02-dmz-acquire.md)
- [03 Crossing 1 and the intake](03-crossing-1-and-intake.md)
- [04 The vetting re-check](04-vetting-recheck.md)
- [05 The lab and its operation](05-lab-and-operations.md)
- [06 Target A's local store](06-target-a-store.md)
- [07 Promotion to the approved store](07-promote.md). It sits between 04 and 06 in the data flow, and it is numbered 07 because it was added after 06.
- [08 The bundle build](08-bundle-build.md). It sits between 07 and 06 in the data flow.
- [09 Pilots and Gate 1](09-pilots-and-gate-1.md). The dnf pilot, the container pilot, the bootc upgrade, the OpenShift load and the Gate 1 walk are built. It comes after 06 in the data flow. The owner's runbooks for the pilots are in [docs/runbooks](../runbooks/), including [upgrade an image-mode host](../runbooks/upgrade-an-image-mode-host.md), [load OpenShift content](../runbooks/load-openshift-content.md) and [walk the Gate 1 chain](../runbooks/gate-1-trace.md).

The target design is [cross-enclave-architecture.md](../../cross-enclave-architecture.md). The guide to rebuilding the lab is [lab/README.md](../../lab/README.md).
