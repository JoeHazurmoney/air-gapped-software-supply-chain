# 08. The bundle build

Stage six, first half: the `build-bundle` job in the `release` project on vet-git01. It turns one merged [lock](../06-reference/glossary.md#lock) file into one folder, a full [bundle](../06-reference/glossary.md#bundle) for one target. It reads only the approved store. It sits between promotion (page [07](07-promote.md)) and target A's store (page [06](06-target-a-store.md)). Writing the bundle to media has its own section below. Signing and the import are not covered.

## What it's for

A bundle is the only thing that crosses to a target. So it must hold everything the target needs, and nothing else. It must prove that by itself, with no lookup back into the vetting enclave.

Missing dependencies in an air-gapped target have cost Joe real time in production. So the build does not stop at "the files are here". It also proves that a target can install every package with nothing else.

Three questions drive the design:
- **Is it exactly what the lock says?** The job takes the merged lock as it is. It never picks content. It hashes every byte it fetches and compares it with the lock.
- **Can one check cover the whole transfer?** Every file in the bundle is in one hash list, `BUNDLE-MANIFEST`. One `sha256sum -c` checks the lot.
- **Is a half-built bundle ever mistaken for a whole one?** No. The work happens in a folder that ends in `.partial`. Only a finished, checked bundle gets its real name.

The build never writes to Nexus, never signs and never deletes an older bundle.

## How it works

```mermaid
flowchart LR
  MB["manifests main pipeline<br/>manual bridge<br/>build-bundle:target-a<br/>Maintainers only"]
  subgraph REL["release project, vet-git01-bundle runner<br/>memory cap 1,536 MiB"]
    G["guards<br/>start window, memory"]
    L["lock check<br/>check_lock, build mode<br/>then the disk guard"]
    F["fetch and check<br/>files, images, keys, records"]
    R["repos and OpenShift"]
    P["proofs<br/>dnf reads each repo<br/>closure on each baseline"]
    M["manifests<br/>BUNDLE-MANIFEST<br/>sha256sum -c"]
  end
  AS[("approved-raw<br/>approved-docker")]
  ST["staging folder<br/>target-a-2026.11-N.partial"]
  SB["sealed bundle<br/>target-a-2026.11-N<br/>/var/lib/sc-bundles"]
  BR["builds branch<br/>one record per bundle"]
  MB -->|"BUNDLE_TARGET, LOCK_COMMIT"| G
  G --> L --> F --> R --> P --> M
  AS -->|"read only"| F
  F --> ST
  R --> ST
  P --> ST
  M --> ST
  ST -->|"rename, last step"| SB
  SB --> BR
```

*Solid arrows are built and proven. The write from the sealed bundle to the media is the section "Writing the bundle to media (P1-F6-S3)" below.*

**How a build starts.** A person with Maintainer rights plays the manual job `build-bundle:target-a` in the `manifests` main pipeline. It triggers the `release` project with `BUNDLE_TARGET` and `LOCK_COMMIT`. The lock must be on `manifests` main, or the job stops with `NOT_MERGED`.

**The steps, in order.**
1. **Guards.** The start time must be inside the allowed minutes (see below), or the job stops with `BUSY_WINDOW`. The host must have enough free memory (`NO_MEMORY`). Nothing is cloned before these pass.
2. **The lock.** The job clones `manifests`, `catalog`, `promotions` and `bundles`. It reads the lock at `LOCK_COMMIT` and runs `check_lock` in `build` mode against the approved index. Any finding fails the build before a byte is fetched. The disk guard then asks for the lock's total size plus 10 GiB (`NO_DISK`).
3. **Fetch and check.** Each file comes from `approved-raw` by its store path. Its hash and size must equal the lock's (`LOCK_STORE_MISMATCH`). Each image is copied by digest from `approved-docker` into one archive, and the archive's manifest digest must equal the lock's.
4. **Vetting records.** Every lock row that has a record gets that record, as approved, in `vetting/`. The job checks that the record's hash matches the item and that its verdict was allowed to promote.
5. **Repositories.** For each RPM entry, `createrepo_c` builds the metadata. The vendor's `updateinfo` is filtered to name only packages the bundle holds. The vendor key goes to `raw/gpg-keys/`.
6. **OpenShift.** Each `ocp` entry goes to the OpenShift archive builder (P1-F6-S4). It mirrors the entry again from the approved registry (see "OpenShift archive" below).
7. **Proofs.** `dnf` reads each repository, and every package closes against each bootc baseline. A failed proof fails the build.
8. **Seal.** The job writes `bundle-manifest.json`, `BUNDLE.md`, `BUNDLE.html` and `BUNDLE-MANIFEST`. It runs `sha256sum -c`, renames `.partial` to the real name, and pushes the build record.

**The bundle layout.** Folders are named by the lock entry's `catalog` id. The lock has no `product_id`.

```text
target-a-2026.11-2/
  BUNDLE-MANIFEST            sha256sum format, one line for every other file
  bundle-manifest.json       what the bundle is, with each file's bundle_path and hash
  BUNDLE.md, BUNDLE.html     the same, for a reader; the HTML opens offline
  resolved.yaml              the merged lock, byte for byte
  repos/<catalog>/Packages/  the RPMs
  repos/<catalog>/repodata/  createrepo_c, plus the filtered updateinfo
  repos/baseos/vendor/       the vendor's own metadata files (baseos and appstream)
  images/<catalog>/          one OCI archive per platform image
  raw/<catalog>/             raw files
  raw/gpg-keys/<catalog>.asc the vendor key for each RPM entry
  ocp/<catalog>/             the OpenShift archive (P1-F6-S4)
  vetting/<sha256>.json      one vetting record per file or image
  proofs/                    dnf-read-<catalog>.txt and closure-<image>-<digest16>.txt
```

`entries[].files[].bundle_path` in `bundle-manifest.json` is the authority for where any file is. The import station maps every lock item to its path from there.

**Sealing and names.** A bundle is named `<target>-<yyyy.mm>-<n>`, in UTC. `n` starts at 1 each month. The next `n` is the highest `n` plus one, taken from two places. They are the build records on the `builds` branch of `release` and the folder names on disk. A failed build leaves `<name>.partial` and pushes no record. So `.partial` folders count, or the next build would take the same name. The build never deletes anything. A person reads the `.partial` folder, then deletes it.

**The runner.** `build-bundle` runs on its own locked runner, `vet-git01-bundle`, with the tag `bundle`. It has the only read-write mount of the staging folder, `/var/lib/sc-bundles`, shown in the job as `/bundles`. The job container is capped at 1,536 MiB of memory, with no swap. The `release` runner is unchanged: no volumes and its 512 MB cap. The image is the pinned `release-tools` image, with the pull policy `never`.

**Where the settings come from.** Endpoints, user, CA and project paths come from `bot.json` on `release` main. The bundle root and the free-memory floor are in its `bundle` block. Only secrets come from the environment. A pipeline variable outranks a project variable. Otherwise a person who can start a pipeline could aim a secret at another host.

**Start times.** A build may start only from :00 to :14 UTC, and not from 01:10 to 01:14 or 02:00 to 02:14. A build that starts at :16 could run into vetting's hourly job at :47. The code also refuses a start from 01:40 to 02:20, and for 30 minutes before that. That is the code's start rule. The human quiet window is longer, 01:40 to 02:35. It also covers the Nexus cleanup at 02:25 and the compaction at 02:30. A start from 02:15 to 02:59 is refused anyway, because only :00 to :14 is allowed. The lab's quiet windows are in page [05](05-lab-and-operations.md).

**The ostree layout.** The baseline's rpm database is read from the bootc image's layers. A bootc image uses the ostree layout, which matters here for one reason. Every file under `usr/` is a tar hard link to an object under `sysroot/ostree/repo/objects/`, earlier in the same layer. The path `usr/lib/sysimage/rpm` is a link to an object that is itself a symlink. The database file is a link to a plain object. So the job reads each such layer twice. The first pass notes the objects the links need. The second pass keeps them in a temp folder beside the root, and makes the links from them. Only the rpm folder and the folder it points to are written into the root. Nothing from `sysroot/` is. The archive is not trusted. A name with `..`, an absolute name, or a link that points outside the root is refused.

**The extra list (P2-F9-S1, [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)).** The build reads `extra_digests` from its own catalog clone. The repo's `digests.yaml` default is `[]`, so the extra list is off. The lab's DMZ catalog sets `[sha384]` ([02](02-dmz-acquire.md)). When it names `sha384`, `seal` writes `BUNDLE-MANIFEST.sha384` first. That list names every file except the `BUNDLE-MANIFEST*` files. `BUNDLE-MANIFEST` then lists it too. So the SHA-256 list still covers every byte, and the bundle's identity is still its SHA-256. `seal` checks each list with its own tool, such as `sha384sum -c --strict --quiet`. After the copy, the build also checks each fetched file against `subject.digests` in its vetting record. A mismatch stops the build. A file whose record has no extra digests is counted in an `INFO` line.

## OpenShift archive (P1-F6-S4)

This section covers the `ocp/<catalog>/` folder of a bundle. The code is `lab/seed/release/bin/ocp_archive.py`, which the bundle job calls once for each `ocp` entry in the lock.

**What it's for.** The DMZ builds one OpenShift archive for each catalog entry, not for each target. A second target with fewer operators must not get the rest. So the vetting enclave builds each target's archive again, from the approved registry. Every image in it has passed vetting and promotion, and nothing comes from Red Hat directly.

```mermaid
flowchart LR
  L["merged lock<br/>ocp block"]
  AR[("approved registry<br/>10.77.0.131:5003<br/>ocp/set12/...")]
  subgraph JOB["build-bundle job, no route out"]
    S["load the set<br/>ISC kept to the lock"]
    M["oc-mirror, mirror to disk<br/>dry run, then real run"]
    C["checks<br/>log hosts, images, packages"]
  end
  B["bundle folder<br/>ocp/catalog/<br/>tar, isc.yaml, images.txt"]
  T["target, later<br/>disk-to-mirror<br/>P1-F8-S5, not built"]
  L --> S
  AR -->|"pull by digest only"| M
  S --> M --> C --> B
  B -.->|"on media"| T
  classDef planned stroke-dasharray: 5 5
  class T planned
```

*Solid arrows are built and proven live. The dashed arrow and the target box are not built.*

**The steps, in order.**
1. **Load the set.** The lock names a `set.json` in `approved-raw`. The job reads it and ties it to the lock. Its archive hashes must equal the lock's. The lock's index digest must name exactly one image in it. The approved catalog digest comes from that image.
2. **Narrow the config.** The job builds the ImageSetConfiguration (ISC) from the reviewed catalog entry. It keeps only the packages and extra images the lock lists. It pins the catalog to the approved digest. A package or image that the lock names and the entry lacks fails with `BAD_LOCK`.
3. **Point oc-mirror at the approved registry.** The job writes its own `registries.conf`, which sends `registry.redhat.io` and `registry.access.redhat.com` to the approved registry, `digest-only`. The registry's name for the set comes from `set.json`, so the job never types it. The lab CA goes where oc-mirror looks for it.
4. **Check the tool.** The image's release file must match the version the catalog entry pins. The tarball hash must match the `oc-mirror-client` entry. The binary only reports a build date, so that is logged and never compared.
5. **Mirror.** A dry run goes first. Then the real run writes into the same scratch folder. oc-mirror gets a short list of environment variables, with no secrets and no proxy settings. A run has 1,800 seconds.
6. **Check the log and the archive.** After each run the job reads the log for hosts (see below). It then checks the archive against the lock and the vetted set.
7. **Place the files.** The tar moves into `ocp/<catalog>/`, with `isc.yaml` and `images.txt` beside it. The scratch folder, about 4 GB of cache and extracted files, is deleted.

**What the archive check proves.** Each row has its own error code.

| Check | Fails with |
|---|---|
| Every image in the mapping has all its blobs in the archive. | `ARCHIVE_INCOMPLETE` |
| Each locked operator version is in the archive's filtered catalog. | `PACKAGE_MISSING` |
| The filtered catalog holds only the locked packages. | `EXTRA_PACKAGE` |
| The mapping holds exactly the catalog, the locked bundles' images and the locked extra images. | `EXTRA_IMAGE` or `IMAGE_MISSING` |
| Every image is in `set.json`, and every vetted image is in the archive, except the rebuilt catalog. | `EXTRA_IMAGE` or `IMAGE_MISSING` |
| Each top-level image is in the approved registry, and its manifest hashes to its digest. | `NOT_APPROVED` |
| No log in the archive holds the registry password or its token. | `SECRET_IN_ARCHIVE` |
| The oc-mirror release or tarball is not the pinned one. | `VERSION_MISMATCH` |
| A host outside the allowed set is in oc-mirror's log. | `FOREIGN_SOURCE` |

The bundle job turns any of these into `OCP_BUILDER_FAILED`, with the code in the message.

**Why the log check allows some hosts.** The log names the image's registry, not the host the bytes came from. So the real log never names `10.77.0.131`, the approved registry. A rule wanting only that host would fail every real run. Joe accepted a two-part rule on 2026-11-29.
- **The enclave.** vet-git01 has no route out. The job's `registries.conf` sends Red Hat's two registries to the approved registry. The spike's control run, without that file, failed at once at `registry.redhat.io`.
- **The log.** The job fails with `FOREIGN_SOURCE` if the log names any other host. Allowed are the two Red Hat names, but only as image names (`docker://` or a bare name). An `https://` URL to a Red Hat host is a direct contact, so it fails. A good run in the spike never printed one. Also allowed are oc-mirror's own cache on `127.0.0.1` or `localhost` with any port, and the approved registry. Tests use the real log lines from the spike.

The log check does not prove where each byte came from. The missing route does. The log check catches a change that would send a run elsewhere.

**The rebuilt catalog.** oc-mirror does not keep the catalog image it was given. It rebuilds a filtered catalog while it mirrors. The pinned catalog is still in the archive, but after disk-to-mirror the target sees the rebuilt one. So the job records two digests, and a reader must not mix them up.
- **`catalog_digest`** is the approved catalog the ISC pins. In the live build it is `sha256:e977f335…`. Promotion pushed it as a filtered copy of the catalog entry's own pin, `sha256:3fe5bd1a…`. `set.json` ties the two together.
- **`rebuilt_catalog_digest`** is the catalog oc-mirror made. The job reads it from the archive's `filtered-catalogs/<x>/digest` file. In the live build it is `sha256:b7984cff…`. This is the one a target's catalog answers with.

Both are in `bundle-manifest.json` for the entry. `images.txt` names the pinned catalog, so that line will not answer on the target. P1-F8-S5 must use the rebuilt digest there, as P1-F5-S2's Ruling M does for the approved registry. The archive also holds five catalog revisions that `set.json` does not list. The vetted-set check exempts them. The two package rows check their content instead.

**What a reader finds in the bundle.**

| File | What it is |
|---|---|
| `ocp/<catalog>/mirror_000001.tar` | The re-mirrored archive. It is about 5.1 GB. |
| `ocp/<catalog>/isc.yaml` | The narrowed ISC. P1-F8-S5 reuses it for disk-to-mirror. |
| `ocp/<catalog>/images.txt` | One `<original ref>@sha256:<hex>` per line, sorted. |
| `bundle-manifest.json`, the entry's `ocp` object | `namespace`, `catalog_digest`, `rebuilt_catalog_digest`, `image_count` and the vetting records of the set's archives. |

The lock's `ocp.archives` hashes are the DMZ's tars. They are not in the bundle, because the bundle holds the re-mirrored tar, listed with its own hash.

**The spike came first.** The story rested on one oc-mirror behavior: that mirror-to-disk works with the approved registry as its only source. So a spike ran before any code, on vet-git01 on 2026-11-29, from 16:30 to 16:33 UTC. The result was GO, and Joe accepted it the same day.
- A dry run took 7 to 8 seconds, and the real run took 11 to 15 seconds.
- The container peaked at 1,060 MiB of memory, over the 1,024 MB cap the bundle runner had planned. So Joe approved a 1,536 MiB cap on 2026-11-29.
- The scratch folder peaked at 9.5 GiB, and the host's `/var` grew 8.05 GiB. The tar is 5.1 GB.
- The spike's control run, without `registries.conf`, failed at `registry.redhat.io`. That shows the file is what sends oc-mirror to the approved registry.

The fallback was not built. It would have copied a per-target archive from the DMZ and vetted it. A second target would need its own DMZ archive, a Phase 3 change.

**Proven live.** Build 2 sealed `target-a-2026.11-2` as job 864, with the OpenShift step. A read of the sealed bundle checked the results on 2026-11-30.

| Claim | What it showed |
|---|---|
| The step builds the archive in the enclave. | The entry `ocp-operators` has `catalog_digest` `sha256:e977f335…`, `rebuilt_catalog_digest` `sha256:b7984cff…`, `image_count` 4 and namespace `ocp/5a6192d2c311-r1`. |
| The tar is whole. | `mirror_000001.tar` is 5,101,842,432 bytes. It is in `BUNDLE-MANIFEST`, so the sealed bundle's `sha256sum -c` covered it. |
| The rebuilt digest is read from the real layout. | The archive member `filtered-catalogs/<x>/digest` holds the bare hex of `b7984cff…`, and it matched the job's pattern. |
| `images.txt` is what the lock needs. | It lists 4 images: the catalog, the operator and its bundle, and `ubi-minimal`. |
| The ISC is narrowed. | `isc.yaml` lists `file-integrity-operator` 1.5.0 on the stable channel, plus `ubi-minimal`. |
| The log held no foreign host. | The build passed, so the log check found nothing outside the allowed set. |
| The disk was enough. | `/var` had 74,282 MB free at the start and 66,888 MB at the low point. |
| The memory cap was workable. | The sampler's peak was 1,538 MiB for the whole job. No job was killed, and the journal had no out-of-memory line. See [Limits and open items](#limits-and-open-items). |

Two things were not shown live. A narrowed lock, which leaves one operator out, is proven by unit tests only. Target A lists the whole entry. And no target has run disk-to-mirror on this archive (P1-F8-S5).

## Key decisions

Joe approved the spec on 2026-11-27, and every recommended call was built. On 2026-11-29 Joe approved the 1,536 MiB memory cap and the start-window rule.

- **The bundle sits in a folder on vet-git01 (call 1).** The other options were a new Nexus repository, or GitLab job artifacts. A folder is simplest, and the media job copies it with plain tools.
- **The OpenShift archive was built first (call 2).** A bundle without `ocp/` would leave a hand step for the import, so the live build waited for S4's builder.
- **Each target's archive is mirrored again from the approved registry (S4).** The DMZ's archive is per catalog entry. Mirroring again keeps a target's operators to its own lock and keeps Red Hat out of the path.
- **The log check allows a set of hosts (S4).** oc-mirror's log never names the approved registry. So the job allows the two Red Hat names, its own cache and the approved registry. It fails on any other host.
- **Two catalog digests are recorded (S4).** oc-mirror rebuilds the catalog. Both the pinned digest and the rebuilt digest are in the manifest. So the target can use the one that answers.
- **The spike's GO was accepted, and the fallback was not built (S4).** The enclave run worked, so no per-target DMZ archive was needed.
- **The media job is played by hand, and it never erases the media (P1-F6-S3).** Copying to the only road into a target is a decision. The one exception is its own same-name `.partial` folder, which a killed run can leave. The token is scoped to one GitLab environment, so no other job gets it.
- **A manual job starts the build (call 3).** The release is a decision, and each build costs about 7.6 GB. One click on the merged lock's pipeline is an easy path.
- **A runner of its own.** A volume and a memory cap belong to a runner. Giving the `release` runner the mount would let every release job write bundles. So `vet-git01-bundle` has the one mount and its own cap.
- **Folders use the catalog id.** The lock has no `product_id`. Specs for later stories carried one, so they got a note at pre-flight.
- **`.partial`, then rename.** A half bundle must never look whole. The build never removes one, because a delete needs a person.
- **The name counts `.partial` folders.** A failed build pushes no record, so records alone would hand out the same name twice.
- **The build hashes bytes itself.** Nexus's stored checksum is not proof of what was downloaded.
- **The lock is copied as it is.** A reader can compare `resolved.yaml` with `manifests` by hash.
- **A baseline is an image with the label `containers.bootc` = `1`.** The lock does not mark one. A bundle with RPMs and no baseline fails with `CLOSURE_FAILED`, so the proof can never pass with nothing checked.
- **The closure names packages, not exact builds.** A target installs the newest build of each package, and naming both builds of one package would conflict.
- **Each repository sets `module_hotfixes=1` in the proofs.** The proofs ask what is in the repository, not which stream a target picks. EL10 ships no modules, so this changes nothing live.
- **Vendor metadata is kept in `vendor/`,** so every file the lock names is in the bundle.
- **Each vendor key is listed in `bundle-manifest.json`.** The import checks every bundle file by that list, so a hidden file would be a gap.
- **The window rule looks 30 minutes ahead.** A build that starts at :16 could still be running at :47.
- **No secret reaches a step that does not use it.** The test runs under `env -u`, and the job drops `MANIFEST_BOT_TOKEN`.
- **The OpenShift archive stays in S4.** This job calls its builder and mirrors nothing itself.

## What was proven

Built means merged to `main`. Proven means a check ran on the lab and was recorded. The story issue is [#154](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/154), and the design is [the full bundle design](../superpowers/specs/2026-11-27-p1-f6-s2-full-bundle-design.md). Both live builds ran on 2026-11-30 UTC, on vet-git01. Unit tests ran in the job image before each build: 692 for build 1, 708 for build 2, all OK. Build 2 used the OpenShift archive builder (P1-F6-S4) from the stacked branch.

**Build 1 failed, and the fix.** Job 851 (pipeline 1116, 00:03:58 to 00:04:35) built the four repositories. Then it stopped with `CLOSURE_FAILED` on the baseline `sha256:32d6ada8`. The hard link `usr/lib/sysimage/rpm` pointed at an object under `sysroot/ostree/repo/objects/` that was not extracted. The unit-test fixtures never had the ostree layout, so the tests passed. The root cause was found on a real AlmaLinux bootc 10.2 image. The fix reads the layers as the ostree layout needs (see "How it works"). It was checked on the real image: 467 packages, release 10.2, in about 7 seconds. A second round fixed a later layer's whiteout, which could remove the first round's link.

**Build 2 passed.** Job 864 (pipeline 1122) sealed `target-a-2026.11-2` in about 70 seconds, from 01:02:43 to 01:03:54. Build 1 had left `target-a-2026.11-1.partial`, so the name counted it.

| Claim | Proof | What it showed |
|---|---|---|
| The build seals a whole bundle | Job 864, pipeline 1122 | Sealed `target-a-2026.11-2` with 126 files and 7,641,512,999 bytes. The `.partial` folder was gone after the rename. |
| Every file matches the hash list | `sha256sum -c --quiet BUNDLE-MANIFEST` in the sealed bundle, 01:30 UTC | Exit 0 in about 6 seconds. No `.partial` or `.tmp` file was left. |
| The tree matches the layout | A read of the sealed folder | Four `repos/` folders, two images, `raw/` with the collection and the keys, `ocp/ocp-operators`, `vetting/`, `proofs/`. Baseos and appstream carry `vendor/`. |
| dnf reads each repository | Four `dnf-read` proofs | All four passed in build 2. Build 1's log counted baseos 32 packages with 3 advisories. It counted appstream 79 with 2, epel 2 with 0, and gitlab-runner-rpm 2 with 0. |
| Every package closes inside the bundle | Two `closure` proofs, one per bootc baseline | Both passed. Baselines `1dcb742a` and `32d6ada8` each had 462 packages, release 10.3. Every URL was a `file://` path inside the bundle. |
| A target reads the bundle with no network | The pinned release-tools image (AlmaLinux 10.3, dnf 4.20.0), `--network none`, the bundle mounted read-only | 75 lines were available. `dnf repoquery --advisories=ALSA-2026:100744` named nginx, nginx-core and nginx-filesystem 1.26.3-16.el10_3.3.alma.1. |
| A name that counts `.partial` is used | Build 2's name | Build 2 was named `-2` while `-1.partial` existed. No third build was needed. |
| The tools are the pinned ones | The tools block of `bundle-manifest.json` | createrepo_c 1.1.2, dnf 4.20.0, oc_mirror 4.22.22 and skopeo 1.24.1. |

**Memory.** A sampler read the job container's cgroup every 15 seconds. The peak was 1,538 MiB, at the 1,536 MiB cap. The first sample after the start was 1,077 MiB, and later samples ran from 1,410 to 1,535 MiB. The host's available memory stayed between 2,817 and 2,877 MiB. The kernel journal had no out-of-memory lines. Most of the peak is page cache, which the kernel can reclaim (see "Limits and open items").

**Disk.** `/var` had 74,282 MB available at the start and 66,888 MB at the low point. After build 1's folder was deleted, 74,365 MB was free with only build 2 left.

**The deployment checks.** The staging folder is `root:root` with mode 750. A job container mounted it read-write. A second container mounted it read-only and could read it but not write. The kernel journal showed no SELinux denials. The shared `z` label lets the media job read it.

**Found live.**
1. **The ostree layout.** See build 1 above.
2. **A bridge that already ran can't be played again.** Playing bridge 850 a second time gave HTTP 400. The fix was a new `manifests` main pipeline, 1121, started through the API. It runs only the validate and lock checks and the manual bridge. Its bridge 863 started pipeline 1122.
3. **The first sampler never ran.** The copy of the sampler script failed in the tools container, which mounts only the repo. Build 1 had no memory data. The build script now stages the sampler in the repo and stops if the copy fails.
4. **A slip in a quiet window.** A helper script made read-only API calls to vet-git01 at about 23:50 UTC, inside a quiet window. It changed nothing. The windows ban changes and check runs, not reads ([05](05-lab-and-operations.md)).

**Not shown live.**
- **A rebuilt bundle with changed content.** Only target A's first lock has been built.
- **A real read on a target.** The target-style read ran on vet-git01 with `--network none`. P1-F8-S1 does the real read on a pilot.
- **A busy-window refusal.** Unit tests cover `BUSY_WINDOW`, `NO_MEMORY` and `NO_DISK`. No live refusal was run.

### Extra digests (P2-F9-S1)

Build job 1834 (release pipeline 1650, 2026-12-08, 08:01 to 08:03 UTC) sealed `target-a-2026.12-2`. Its manifest lists 131 content files. The size is 10,306,463,392 bytes.

- **Both lists are there.** The bundle holds `BUNDLE-MANIFEST` and `BUNDLE-MANIFEST.sha384`. Line 1 of `BUNDLE-MANIFEST` names the extra list. The raw file's line in the extra list equals the acquisition record's SHA-384.
- **A hand check passed on vet-git01.** `sha384sum -c --strict --quiet BUNDLE-MANIFEST.sha384` and the SHA-256 check both came back clean. The bundle's identity is the SHA-256 of `BUNDLE-MANIFEST`, `033a864d…`.
- **The media write passed.** Write-media job 1835 copied 294 files to `m2`, and the log ended `MEDIA OK`. `m2` still held the earlier bundle, so the write used `-Wipe`, after a backup copy of the disk. `m2` now holds `target-a-2026.12-2`, which target A serves.
- **The lock did not change.** Release pipeline 1646 found nothing to change (`propose-locks` job 1823). The lock still points at older vetting records.
- **A seed update broke `propose-locks`, then it was fixed.** The catalog seed update put the repo's GitLab EE 19.6.1 back over the lab's 19.6.2. Release `propose-locks` then failed `NOT_RESOLVED` (pipeline 1595, job 1784). Commit `f86dc8e`, DMZ !53 and vet import !51 fixed it. Job 1796 resolved again. The hazard is [#255](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/255).

## Writing the bundle to media (P1-F6-S3)

The `write-media` job copies one sealed bundle onto the transfer media, `m2`, checks the copy there, and records the write. The code is `lab/seed/release/bin/write_media.py`. The design is [the write-to-media design](../superpowers/specs/2026-11-27-p1-f6-s3-write-to-media-design.md). The story issue is #162.

**What it's for.** The media is the only road into a target. So a bundle must reach it whole, and a person must be able to see that it did. The job copies a bundle it has proven is sealed. It never trusts the copy until it has hashed the media itself, and it never erases anything on the media.

```mermaid
flowchart LR
  P["person plays write-media<br/>on a main pipeline<br/>BUNDLE=target-a-2026.11-N"]
  subgraph MJ["release project, vet-git01-media runner<br/>memory cap 512 MiB"]
    C1["checks before any write<br/>name, build record, staging,<br/>media id, empty, space"]
    CP["copy into N.partial<br/>8 MiB blocks, then flush"]
    CK["sha256sum --check on the media<br/>manifest hash equals the record"]
    RN["rename to N, then sync"]
  end
  BR["builds branch<br/>sealed, manifest hash"]
  SB[("staging folder<br/>/var/lib/sc-bundles<br/>read only here")]
  MD[("media m2<br/>/media/transfer<br/>SC-M2, xfs")]
  TR["transfers branch<br/>one record per write<br/>media-bot token"]
  MV["Move-TransferMedia.ps1<br/>by a person, to tgta-import01"]
  P --> C1 --> CP --> CK --> RN
  BR -->|"read"| C1
  SB -->|"read only"| CP
  CP --> MD
  CK --> MD
  RN --> MD
  RN -->|"after a good write"| TR
  MD -.->|"by hand, after the record"| MV
```

*Solid arrows are built and proven live. The dashed arrow is a person's step, and the move itself is proven (P1-F0-S5).*

**The three operator steps.** The steps are in the [seed README](../../lab/seed/release/README.md). In short:
- **Attach.** `m2` must be on vet-git01. If it is not, move it there with `-Wipe`. That deletes the disk and makes a new empty one. It is the only way into vetting. Do it only with Joe's say-so if `m2` holds anything.
- **Play.** Play `write-media` from the build's own pipeline, or the latest scheduled one, after the seed merge request has merged. A build made before that merge has no `write-media` job.
- **Read the record.** When `transfers/<bundle>/` shows the record, the bundle is recorded. Only then may a person prune it from staging.

**Starting a pipeline.** The release project's workflow rules allow only a merge request, a trigger, the schedule and the web button. An API call to start a pipeline on `main` is refused. A person uses the web "Run pipeline" button or plays the `propose-locks` schedule. Either gives a `main` pipeline with a manual `write-media` job. "Run pipeline" also starts `propose-locks`. The live run used the schedule. The web button has not been tried for `write-media` yet.

**The checks, in order.** A refusal before the copy changes nothing.
1. **The name.** It has one shape, `target-a-<yyyy>.<mm>-<n>`. Anything else is `BAD_NAME`.
2. **The build record.** The `builds` branch must say the bundle is sealed and give its manifest hash. Any doubt is `NOT_SEALED`.
3. **The staging folder.** Its `BUNDLE-MANIFEST` must match that hash. A manifest that differs from the record is `NOT_SEALED`. It must hold exactly the listed files, with no links or special files. A bad manifest is `BAD_MANIFEST`. A folder that differs is `STAGING_DIFFERS`.
4. **The media.** It must be a mounted xfs drive that says `m2`, and hold nothing else. It must have room for the bundle plus 1 GiB. Otherwise it is `NO_MEDIA`, `MEDIA_NOT_EMPTY` or `NO_SPACE`.
5. **The copy.** The job copies into `<bundle>.partial` and flushes each file out of the page cache. Then it runs `sha256sum --check --strict` on the media. It compares the media's manifest hash with the record. A failed copy is `WRITE_FAILED`. A failed check is `MEDIA_CHECK`. If the bundle has extra lists, such as `BUNDLE-MANIFEST.sha384`, the job runs each list's own tool too. A failure there is also `MEDIA_CHECK`. The log line and the record's `media_check` field name only `sha256sum`.
6. **The record.** The job renames the folder and syncs. Then it pushes one file to the `transfers` branch. If the push fails, the code is `PUSH_FAILED`. A refused push is tried up to three times first.

`BAD_INPUT` covers a bad setting, such as a `CI_SERVER_URL` that differs from `bot.json`. The job takes the GitLab address, the CA file and the staging path from `bot.json`. A pipeline variable can't aim the token elsewhere.

**The record.** It is `transfers/<bundle>/<UTC time>.json` on the protected `transfers` branch, pushed by the `media-bot` token. It holds the bundle, its manifest hash, the file count, the byte size and the media id. It also holds the check result, who played the job, and the pipeline and job. If the push fails after a good write, the bundle is on the media and checked, but not recorded. The same holds if the final sync fails after the rename. The job exits 1 and says so. Nobody should move the media then. A person tells Joe.

**A killed run.** A cancel, a timeout or an out-of-memory kill can leave `<bundle>.partial` on the media. Playing the job again for the same name removes it first. Nothing else on the media is erased. A different name is refused with `MEDIA_NOT_EMPTY`.

**Where it runs.** The runner `vet-git01-media` is locked and protected, with the tag `media-write`. It has exactly two mounts: staging as `/bundles:ro,z`, and the media as `/media/transfer:rw`. Only this runner mounts the media. `MEDIA_BOT_TOKEN` is protected, masked and scoped to the environment `media/*`. Only `write-media` names `environment: media/write`, so only it gets the token. The build job and the bot never see it.

**After the move.** The move is by hand: `powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To tgta-import01 -PxeLabDir '~/<the lab copy>'`. The flag is needed because the script's default folder on the PXE VM is not kept up to date. After the move, tgta-import01 sees the disk (label `SC-M2`) but does not mount it. The target's import job mounts it read-only, by label.

**What ran live (2026-11-30 UTC, vet-git01).** The code was at commit `6e91240`.

| Claim | Proof | What it showed |
|---|---|---|
| A name that is not a bundle is refused | Job 902 with `BUNDLE=target-b-2026.12-1`, 04:37 | The unit tests passed. Then `ERROR BAD_NAME`. Nothing was touched. |
| A missing media is refused | Job 904, pipeline 1146, 04:39, with the media mount stopped | The build record check passed. Then `ERROR NO_MEDIA`: `/media/transfer` showed `tmpfs`, not xfs. The mount was started again at 04:39. |
| A sealed bundle is written and checked | Job 912, pipeline 1149, played 05:00:47 | Green at 05:01:48, in 55 seconds. It wrote `target-a-2026.11-3`: 279 files, 7,642,839,796 bytes, 67,303,890,944 bytes free before. |
| The copy is checked on the media | Copy plus `sha256sum -c`, 05:01:26 to 05:01:44 | About 18 seconds. The check passed. |
| The write is recorded | `transfers/target-a-2026.11-3/20261130T050144Z.json` | The manifest hash equals the build record's, `9f4dea1a...`. Media `m2`, job 912. |
| The media holds only the bundle | A read after the job | `MEDIA-ID` and `target-a-2026.11-3`. No `.partial` folder. |
| The unit tests run first | Job 912's log | 812 tests OK, 45 skipped, in about 34 seconds. |
| The move still works | Move to tgta-import01, 05:03:28 to 05:03:46, no `-Wipe` | Custody line 2: from vet-git01, to tgta-import01, `wiped: false`, the same manifest hash. `-Verify` said "Custody log OK: 2 line(s), chain intact". |
| The target does not mount it | A read on tgta-import01 | The disk was `sdc`, label `SC-M2`, not mounted. The mount unit there is read-only, by label. |

**Memory.** A sampler read `free -m` on vet-git01 every 15 seconds for 25 minutes from 04:59:55. The lowest available memory was 2,622 MiB, at 05:00:57, during the unit tests. During the copy it was 2,680 MiB. The copy never pressed memory.

**Setup.** The deploy play `media_job.yml` ran from 04:31:06 to 04:31:25. The runner is id 7. Its shapes check passed at the second try. The seed merge request !7 merged at 04:35. The new lab secret `vet-git01-release-media-bot-token` was made on the PXE VM at 04:31. Joe backs it up with their own script.

**Found live.**
1. **A leaked interpreter.** The first shapes check failed. A play ran with the control node's Python, left over from the play before it. The fix pins `/usr/bin/python3` in that play. The check then passed.
2. **The move script's default folder was stale.** `Move-TransferMedia.ps1` refused before it changed anything. The fix is the flag `-PxeLabDir`, pointed at a current lab copy.
3. **A pipeline can't start on `main` by API.** See "Starting a pipeline" above.
4. **A dry run of the bundle deploy can't work.** Check mode skips the release-project lookup, and the assert after it fails. The live run read the bundle runner's files instead. They predate the deploy, and its volumes are unchanged.

**Not shown live.**
- **Most refusals.** Only `BAD_NAME` and `NO_MEDIA` ran live. The others are proven by unit tests.
- **A killed run.** The removal of a stale `.partial` folder is proven by unit tests only.
- **A failed push.** `PUSH_FAILED` and the "on the media, not recorded" message are proven by unit tests only.
- **A busy-window refusal.** The job has no such check (see the next section).

## Busy windows for the media write

The media write follows the lab's quiet windows, which page [05](05-lab-and-operations.md) lists. The write changes the media, so it must not start in one. The job does not check that, so it is a rule for people. The code check is issue [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156), after Phase 1.

**What each window protects.**
- **:47 to :58** protects the hourly vetting job and vet-git01's small memory. A write beside it could starve it.
- **:17 to :30** protects the hourly intake job and the hand-run proof evidence. Hand-run evidence must not mix with intake's own writes.
- **01:40 to 02:35** protects the nightly jobs: the Nexus cleanup at 02:25 and the compaction at 02:30.

**The move's own rules.** The move has its own, in the header of `Move-TransferMedia.ps1` and in section 18 of the lab README. Don't move the media from :47 to :58 or from :17 to :30. Don't move it while a CI job runs. Don't start a move across 02:00 UTC.

**What is only the lab.** The vetting window exists because the lab's hosts are small, and so does the intake window, mostly. A larger host and automated proofs would not need them. The nightly window is different. Two jobs that change the same store need a real guard in production too. A written rule is not one. Page 05's issue [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158) is the Phase 2 work to replace these windows with enforced controls.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Build host | vet-git01, a 7 GB host shared with GitLab. The job is capped at 1,536 MiB. | A build host of its own, sized for the largest bundle. |
| Start rule | The job refuses a start outside :00 to :14 UTC. The lab's quiet windows are kept by people and docs. | The build and the other jobs use guards that the system enforces ([#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158)). |
| Media write rule | The job does not check the start time. People keep the quiet windows ([#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156)). | The guards are enforced by the system ([#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158)). |
| Staging folder | `/var/lib/sc-bundles` on vet-git01's disk, mode 750. Nothing prunes it. | A store sized for many bundles, with a written prune step that a person approves. |
| Signing | None. `BUNDLE-MANIFEST` is a plain hash list. | The build asks the HSM to sign it (Phase 2). |
| Content | Full bundles only. | Change-only bundles in Phase 3. |
| Time and size | About 70 seconds and 7.6 GB for target A. | Sized by the largest target. |
| Build records | One file per bundle on the `builds` branch of `release`. | The same. |

## Limits and open items

- **The memory peak sits at the cap.** The sampler saw 1,538 MiB against the 1,536 MiB cap. Most of it is page cache from reading and writing about 7.6 GB, which the kernel reclaims. No job was killed. But the sampler can't say how much is the job's own memory. A bigger bundle may need a higher cap. The next live build should sample the `anon` line of `memory.stat` as well as the total. The cap goes up only if `anon` gets close to it.
- **The closure proof text names the `.partial` path.** The proof files were written before the rename, so they cite `/bundles/target-a-2026.11-2.partial/...` paths. The bundle holds the same files under the real name. Nothing breaks, though a reader may find it odd.
- **The job prints no OK line for each OpenShift step.** The OpenShift check lives in `bundle-manifest.json`, and the job log has no `OCP OK` line. A reader must open the manifest.
- **No oc-mirror log is kept when the step passes.** The log is read for hosts and then dropped, and the scratch folder is deleted. A failure puts the code and a short tail in the job log. The scratch folder stays inside the `.partial` folder for a person to read.
- **The target-side use of the archive is not proven.** Disk-to-mirror, and the catalog digest the target answers with, wait for P1-F8-S5.
- **A narrowed lock is proven by unit tests only.** Target A's lock lists the whole catalog entry, so nothing was left out live.
- **The disk guard counts the tar, not the scratch.** About 9.5 GiB of scratch is used while oc-mirror runs. The 10 GiB margin covers it. With about 74 GB free in the lab it was never close.
- **The closure proof covers bootc baselines only.** Closure upstream solves against the bootc images, which ship `tar`. A package-mode pilot (P1-F0-S3) needs its own closure. Bundle -3 lacked `tar` for the runner, and catalog change #111 fixed it. The runner then installed on the pilot from bundle -4 (P1-F8-S1, 2026-11-30). A pilot baseline in the check is the lasting fix.
- **A bridge that already ran can't be played again.** To build again, start a new `manifests` main pipeline through the API, or merge a new lock.
- **A failed build leaves a `.partial` folder.** The job never deletes one. A person reads it, then deletes it. Build 1's folder, 7.2 GB, was deleted by hand on 2026-11-30 with Joe's yes.
- **A build can't start in some minutes.** Only :00 to :14 UTC works, except 01:10 to 01:14 and 02:00 to 02:14. The media job has no such check. It follows a rule for people instead (see "Busy windows for the media write"). The code check is [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156), after Phase 1.
- **No module data.** The new index copies the vendor's errata but not `modules.yaml`. AlmaLinux 10 has no modules, and the lab has no RHEL 8 or 9 host or room for one. RHEL 8 and 9 hosts need it. The [design](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) and [#240](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/240) cover it.
- **Nothing prunes old bundles.** Each is about 7.6 GB. A person prunes by a written step.
- **No signature.** A hash list proves the bundle is whole. It does not prove who built it. Phase 2 adds the signature.
- **A retry keeps the old job variables.** On 2026-12-04, write-media job 1484 ran with an empty `BUNDLE` and failed `BAD_NAME`. Its retry, job 1485, failed the same way. Playing a different unplayed write-media job (1469) with `BUNDLE` set worked. So play a fresh manual job, not a retry.
- **An owner can't add a new product to a locked manifest.** The bot adopts owner edits only on its own branch, and a plain owner merge request fails `check-lock` with `LOCK_STALE`. For GitLab EE in target A (manifests !19, 2026-12-04) the lock was built by hand. It used the bot's own resolver code, and `check-lock` still checked it. [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223) asks for a supported owner path.
- **The build's per-record SHA-384 cross-check ran on zero records live ([#257](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/257)).** The lock still points at older records with no digests. The log said `121 of 121 fetched files have no extra digests in their vetting record`. Unit tests cover the check. A live proof needs a lock that points at newer records.
- **A listed `BUNDLE-MANIFEST.md5` passes the media write as a plain file.** The import station refuses it.

## Where the code is

| What | Path at `main` |
|---|---|
| The job and its steps | `lab/seed/release/bin/build_bundle.py`, `lab/seed/release/bin/build_errors.py` |
| Names and start times | `lab/seed/release/bin/naming.py` |
| Fetch and check | `lab/seed/release/bin/fetch.py`, `lab/seed/release/bin/oci.py`, `lab/seed/release/bin/registry.py`, `lab/seed/release/bin/nexus.py` |
| The lock and the approved index | `lab/seed/release/bin/lockfile.py`, `lab/seed/release/bin/check_lock.py`, `lab/seed/release/bin/approved_index.py` |
| Repositories and advisories | `lab/seed/release/bin/repos.py`, `lab/seed/release/bin/updateinfo.py` |
| Proofs | `lab/seed/release/bin/proofs.py` |
| Reading the baseline's rpm database | `lab/seed/release/bin/layers.py` |
| The OpenShift archive | `lab/seed/release/bin/ocp_archive.py`, `lab/seed/release/bin/ocp_copied.py` |
| The manifests | `lab/seed/release/bin/bundle_manifest.py`, `lab/seed/release/schema/bundle-manifest.schema.json`, `lab/seed/release/templates/bundle.md.tmpl` |
| The pipeline jobs, including `write-media` | `lab/seed/release/.gitlab-ci.yml` |
| The media write | `lab/seed/release/bin/write_media.py`, `lab/seed/release/bin/gitops.py`, `lab/seed/release/tests/test_write_media.py` |
| Setup | `lab/playbooks/media_job.yml`, `lab/playbooks/media_job_checks.yml`, `lab/playbooks/bundle_job.yml`, `lab/playbooks/release_job.yml`, `lab/inventory/group_vars/gitlab_servers.yml` |
| Tests | `lab/seed/release/tests/test_build_bundle.py`, `lab/seed/release/tests/test_layers.py`, `lab/seed/release/tests/test_repos_proofs.py`, `lab/seed/release/tests/test_naming.py`, `lab/seed/release/tests/test_bundle_manifest.py`, `lab/seed/release/tests/test_fetch.py`, `lab/seed/release/tests/test_ocp_archive.py`, `lab/seed/release/tests/test_ocp_copied.py` |
| Guide | `lab/seed/release/README.md` |

See also: [README.md](README.md) (overview), [07-promote.md](07-promote.md), [06-target-a-store.md](06-target-a-store.md), [05-lab-and-operations.md](05-lab-and-operations.md).
