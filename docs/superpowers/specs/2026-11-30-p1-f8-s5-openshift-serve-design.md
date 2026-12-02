---
type: Spec
description: "P1-F8-S5 design, revision 2: ocp-load loads target A's OpenShift archive into the target registry with oc-mirror disk-to-mirror, and proves the cluster files name only that registry."
story: P1-F8-S5
issue: 176
status: draft
created: 2026-11-30
---
# P1-F8-S5: OpenShift content served from target A's registry (revision 2)

Issue [#176](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/176). Feature P1-F8, "Pilots patched (Gate 1)". This revises the spec of 2026-11-27 (`docs/superpowers/specs/2026-11-27-p1-f8-s5-openshift-serve-design.md`). That spec was written before the import station existed. This one fits what was built and proven.

Builds on, all merged: P1-F6-S4 (the OpenShift archive), P1-F7-S1 (target A's store), P1-F7-S2 (the import station) and P1-F5-S2 (disk-to-mirror into the approved registry).

## Goal

The story: "As the OpenShift platform owner, I want target A's operator content in the target registry with ready-to-apply cluster settings, so that a cluster here could install its operators with no internet."

A cluster can't use a plain image list. It needs the operator catalog, the bundle and related images, and settings that send its pulls to the local registry. oc-mirror's disk-to-mirror step makes all of that from the archive. This story runs it on target A and checks what it wrote.

The story's six acceptance criteria:
1. `oc-mirror --v2` disk-to-mirror loads target A's archive into the target registry.
2. The generated `IDMS`, `ITMS` and `CatalogSource` reference only the target registry.
3. The operator's bundle and related images resolve by digest from the target registry (`skopeo inspect`).
4. There is no cluster in the lab. A CRC or SNO cluster is a stretch item.
5. Screenshots, or check output, go to the vault under P1-F8-S5.
6. The spec and plan are copied to the vault.

## Decisions already made

The owner approved these on 2026-11-30, and they bind this design.
- **A separate command.** `ocp-load <bundle>` runs on tgta-import01 after `import-bundle`. It shares the import's lock and loads only imported bundles. A failed OpenShift load then never rolls back the RPMs and images the pilots use.
- **oc-mirror 4.22.22 is built into `import-tools`.** The block is copied from `release-tools`. This is the same bootstrap exception that brings the station's other tools.
- **The archive is read from `raw-hosted`,** and checked against `BUNDLE-MANIFEST`. It is not read from the media.
- **One shared prefix,** `10.77.0.140:5000/ocp/...`, so the IDMS is the same for every bundle.
- **Cluster files are kept as oc-mirror writes them.** They are published last, to `ocp-cluster/<bundle>/`. The record holds the catalog digest, read from `rebuilt_catalog_digest` in the bundle's manifest.
- **A known risk.** The next `import-bundle` reads every `docker-hosted` repository, including `ocp/...`.
- **A spike comes first,** with GO and NO-GO checks.

## What is already true (2026-11-30)

- Bundles `target-a-2026.11-3` and `target-a-2026.11-4` are imported. Bundle -4 was imported on 2026-11-30 at 13:44 UTC. The spike and the first load use -4, the newest. Its archive sits in `raw-hosted` at `ocp/target-a-2026.11-4/ocp-operators/`. It holds `mirror_000001.tar` (5,101,842,432 bytes), `isc.yaml` (509 bytes) and `images.txt` (522 bytes). The bundle's `bundle-manifest.json` lists only the tar. The other two files are named in `BUNDLE-MANIFEST` alone, and the build writes them that way.
- `images.txt` lists four images: `ubi10/ubi-minimal`, the file-integrity operator, its bundle, and the pinned catalog `redhat/redhat-operator-index`.
- The bundle's `bundle-manifest.json` has `rebuilt_catalog_digest` in the `ocp` object of the OpenShift entry. **That digest changes with every build,** even when nothing else does. Bundle -3 and build 2 had different values.
- `docker-hosted` holds only the bootc and runner images today, with `stable` tags.
- tgta-import01 has about 4.65 GB of memory. With Nexus idle, about 2.26 GB is free. The lowest seen during an import was 2.06 GB. About 96 GB of disk is free.
- `import-tools` has python3, PyYAML and skopeo. **It has no oc-mirror.** `acquire-tools`, `vet-tools` and `release-tools` each carry 4.22.22 from the same pinned tarball.

### Evidence that Nexus accepts what oc-mirror pushes

P1-F5-S2 ran oc-mirror 4.22.22 disk-to-mirror into Nexus CE 3.98.3 (`approved-docker` on vet-store01), with no internet. As-built page 07 records it.
- It pushed four top-level images, the catalog's OCI index with four child manifests, and the `sha256-<hex>.sig` signature tags. That was 14 components in one namespace.
- Paths four segments deep worked.
- Strict content-type checking was on. It is on target A's `docker-hosted` too.
- The lab CA reached oc-mirror as `SSL_CERT_FILE`.

Two settings differ on target A, and oc-mirror has not been proven with them.
- `docker-hosted` is `ALLOW` (tags may move), not `ALLOW_ONCE`.
- `force_basic_auth` is off and the `DockerToken` realm is on, so pushes use a bearer token. skopeo already pushes this way in the import. oc-mirror uses the same container library, so it should work.

## Design

```mermaid
flowchart TB
  subgraph IMP["tgta-import01 (10.77.0.140), no route out"]
    LOCK["/var/lib/sc-import/.import.lock<br/>shared with import-bundle"]
    MARK["/var/lib/sc-import/imported/&lt;bundle&gt;.json<br/>written by import-bundle"]
    RAW[("raw-hosted<br/>ocp/&lt;bundle&gt;/ocp-operators/<br/>tar, isc.yaml, images.txt<br/>bundles/&lt;bundle&gt;/BUNDLE-MANIFEST<br/>and bundle-manifest.json")]
    subgraph C["import-tools container, now with oc-mirror 4.22.22<br/>--network host, --memory cap, --secret import password"]
      F["1 fetch and hash<br/>against BUNDLE-MANIFEST"]
      D["2 dry run<br/>mapping.txt equals the plan"]
      M["3 disk-to-mirror<br/>--authfile in a 0700 folder"]
      K["4 check cluster files<br/>only 10.77.0.140:5000"]
      S["5 skopeo inspect --raw<br/>each image by digest"]
      P["6 publish cluster files,<br/>then the record, then the marker"]
    end
    WORK["/var/tmp/sc-import-scratch/ocp-load/&lt;bundle&gt;<br/>about 10 GiB, deleted after"]
    REG[("docker-hosted :5000<br/>ocp/redhat/redhat-operator-index<br/>ocp/compliance/...<br/>ocp/ubi10/ubi-minimal")]
    OUT[("raw-hosted<br/>ocp-cluster/&lt;bundle&gt;/ocp-operators/<br/>idms, itms, cs, cc, load-record.json")]
    LOADED["/var/lib/sc-import/ocp-loaded/&lt;bundle&gt;.json"]
    J["journald, tag sc-ocp-load"]
    IMPNEXT["next import-bundle<br/>snapshot reads every repo, ocp/ too<br/>guard in store.tags"]
  end
  OP["operator:<br/>sudo systemd-run --wait --pty<br/>/var/usrlocal/sbin/ocp-load &lt;bundle&gt;"]
  PIL["tgta-pilot02<br/>skopeo inspect --no-creds"]
  OP --> LOCK --> MARK --> F
  RAW --> F --> WORK
  WORK --> D --> M
  M -->|"push"| REG
  M --> K --> S
  REG -->|"read back"| S
  S --> P --> OUT
  P --> LOADED
  P --> J
  PIL -->|"anonymous read, by digest"| REG
  REG -.->|"read later"| IMPNEXT
```

### 1. Where and how disk-to-mirror runs

**A separate command after the import.** The command is `ocp-load <bundle>` on tgta-import01.

**It runs the way the import runs.** Use `sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load <bundle>`. A dropped ssh session then can't kill it halfway (the import's issue #169). The command lives in `/var/usrlocal/sbin` because bootc's `/usr` is read-only.

**It waits its turn.** The wrapper takes the import's own lock, `/var/lib/sc-import/.import.lock`, with `flock -n`. A held lock gives `OCP_BUSY`. The wrapper is the lock's only owner. `ocp_load.py` takes none, because a second lock inside the container would wait on its own parent. The import's rollback compares a snapshot of every `docker-hosted` repository before and after. A push during an import would make that compare fail.

**It loads only an imported bundle.** The bundle's marker, `/var/lib/sc-import/imported/<bundle>.json`, must exist. Otherwise the result is `OCP_NOT_IMPORTED`. A bundle that failed or rolled back never reaches the registry.

**The image.** oc-mirror 4.22.22 goes into `import-tools` (`lab/import-station/Containerfile`). The block is copied from `release-tools`, with the same version, tarball SHA-256 and `/usr/local/share/oc-mirror/release` file. The image grows by about 300 MB, as `release-tools` did.

**The tool check.** The release file's `release` value must equal `tools.oc_mirror` in the bundle's `bundle-manifest.json`. A mismatch is `OCP_VERSION_MISMATCH`. The tarball hash is pinned at build time. A unit test fails if the Containerfile's version or SHA-256 differs from `catalog/entries/oc-mirror-client.yaml`.

**Where it reads the archive.** From `raw-hosted`, after the import. Not from the media.
- The media is mounted only while `import-bundle` runs, and it is read-only. Disk-to-mirror writes its `working-dir/` into the `--from` folder, so it can't run on the media in place.
- The import read the store's copy back and hashed it. `ocp-load` hashes it again as it downloads, against `bundles/<bundle>/BUNDLE-MANIFEST`. A bundle may hold several `mirror_*.tar` files. Each is fetched and hashed, and the space check uses their total size. A mismatch is `OCP_HASH_MISMATCH`, and nothing is pushed.
- A copy in the store also lets a load run again later, or for an older bundle.

**The work folder** is `/var/tmp/sc-import-scratch/ocp-load/<bundle>/`. It needs about 10 GiB: the 5.1 GB tar, the extracted `working-dir`, and about 1.8 GiB of cache. That matches what P1-F5-S2 measured. Before the download, free space must be at least 2.2 times the tar's size, or the result is `OCP_NO_SPACE`. The size comes from `bundle-manifest.json`. The folder is deleted at the end, pass or fail.

**Credentials.** The import account's password is the podman secret `tgta-import-password`. The container gets it with `--secret`, as the import does.
- The code builds `auth.json` (mode 0600) in a private 0700 folder, as `store.py` does for skopeo. oc-mirror gets only the path, through `--authfile`.
- oc-mirror's environment holds only `PATH`, `LANG`, `LC_ALL`, `HOME` (inside the work folder) and `SSL_CERT_FILE` (the lab CA). Every `REGISTRY_*` name and every proxy name is dropped, as in `ocp_promote.child_env`. oc-mirror's built-in cache registry reads `REGISTRY_*` names as its own settings.
- A failed run's log tail is redacted before it goes anywhere. The password and the token never reach a log line, the journal or the record.
- TLS is always verified. `--dest-tls-verify=false` is never used.

**The command.**

```
oc-mirror --v2 -c <work>/isc.yaml --from file://<work>/src \
  --cache-dir <work>/cache --authfile <private>/auth.json \
  [--dry-run] docker://10.77.0.140:5000/ocp
```

- `isc.yaml` is the bundle's own file, byte for byte. It is never edited. Each `mirror_*.tar` goes in `src/`. `isc.yaml` and `images.txt` stay in the work folder.
- `isc.yaml` and `images.txt` are not in the bundle's `bundle-manifest.json` entry, which lists only the tars. They sit beside the tars on the media. Their hashes come from `BUNDLE-MANIFEST` alone. The code fetches and hashes these two small files first, so a bad one stops the run before the 5 GB tar is fetched.
- The catalog is fixed at `ocp-operators`, because Phase 1 has one. There is no catalog option, so the loaded marker is keyed by bundle alone. A second catalog would need a new key.
- `--parallel-images` and `--parallel-layers` stay at their defaults, unless the spike shows a memory problem.
- The container runs with `--network host`, because caddy-nexus admits only the host's own address. Its memory cap is set from the spike. The start value is 1,024 MiB.

### 2. The registry layout in docker-hosted

**One shared prefix, `ocp/`, with the vendor's path kept.** oc-mirror drops the registry host and keeps the repository path. So `registry.redhat.io/compliance/openshift-file-integrity-operator-bundle@sha256:…` becomes `10.77.0.140:5000/ocp/compliance/openshift-file-integrity-operator-bundle@sha256:…`. P1-F5-S2 saw the same rule.

**Why shared, not one prefix per bundle.**
- The IDMS maps each vendor repository to its mirror. With a shared prefix, the IDMS is the same for every bundle.
- On a real cluster, a changed IDMS restarts every node in turn. A per-bundle prefix would restart the nodes on every bundle.
- Images are pulled by digest, so two bundles never clash on an operator or a related image. The catalog is the only thing that changes between bundles.
- Disk is not the reason. Nexus keeps one copy of a layer per repository, so P1-F5-S2's second namespace cost almost nothing.

**No clash with the import's tags.** The import names its repositories after catalog ids, such as `almalinux-bootc-10.3`, and moves their `stable` tags. A catalog id has no slash, so it can never be `ocp/<x>`. The import also refuses the bare id `ocp` (section 7).

**Nexus CE points to plan around.**
- Each tag, and each manifest pushed by digest, is its own component. The `.sig` tags appear as components too.
- A deleted manifest may still answer by digest until a cleanup task runs. Target A's `docker-hosted` has no such task. So "it answers" proves a push, but "it doesn't answer" doesn't prove a delete.
- Search results lag a write by a few seconds. The import already retries six times, 2 seconds apart.
- `ALLOW` means a tag can move with no warning. So no check may trust a tag. Every check works by digest.

### 3. Proving the cluster files name only the target registry (AC2)

oc-mirror writes its files to `<work>/src/working-dir/cluster-resources/`. `ocp-load` reads each with PyYAML.

| File | Kind | Field that must start with `10.77.0.140:5000/ocp/` |
|---|---|---|
| `idms-oc-mirror.yaml` | ImageDigestMirrorSet, one or more documents in the file | every `spec.imageDigestMirrors[].mirrors[]` |
| `itms-oc-mirror.yaml`, if written | ImageTagMirrorSet | every `spec.imageTagMirrors[].mirrors[]` |
| `cs-*.yaml` | CatalogSource | `spec.image` |
| `cc-*.yaml`, if written | ClusterCatalog | `spec.source.image.ref` |

The rules. Each failure is `OCP_FOREIGN_MIRROR`.
- **Every mirror field** in the table starts with `10.77.0.140:5000/ocp/`.
- **Every `source` field** is a prefix of a vendor repository from `images.txt`, and it ends at a path-segment boundary. oc-mirror writes `registry.redhat.io/compliance`, which covers `compliance/openshift-file-integrity-operator-bundle`. `registry.redhat.io/compl` fails, because it cuts a segment in half. A full repository is a prefix too. The host must match. Vendor names belong only here, because that is how a cluster knows what to redirect.
- **A wider net.** Every string in every document that looks like an image reference is checked too, except the values of `apiVersion` and `kind`. "Looks like" means a host, a slash and a path, with an optional tag or digest. The host is a dotted name with an optional port, a single label with a port (`localhost:5000`), or a bracketed IPv6 address. The last two are pullable too. The implicit docker.io form (`evil/x:tag`) is left out, because it would flag ordinary `a/b` text. Mapping keys are scanned as well as values. A value the scan can't read (`!!binary`, `!!set`, `!!omap`) fails. A match must be a mirror under `10.77.0.140:5000/ocp/`, an allowed `source`, or the catalog's own reference, and its path may have no empty, `.` or `..` segment. This catches a field the table doesn't name. The files must also hold at least one ImageDigestMirrorSet and one CatalogSource or ClusterCatalog.
- **No unknown file or kind.** An unknown file name, a `signatures/` folder, `updateService.yaml`, or an unknown `kind` fails. A new kind gets a review before it is trusted.

**The catalog digest.** `images.txt` names the pinned catalog. oc-mirror never pushes that one. It pushes the filtered catalog it rebuilt. So:
- The check reads `rebuilt_catalog_digest` from `bundles/<bundle>/bundle-manifest.json` in `raw-hosted`. The pinned digest is `catalog_digest` beside it.
- The catalog has no IDMS entry, because oc-mirror writes none for it. So it is inspected directly at `ocp/<catalog path>`, where the path comes from the `images.txt` line that holds the pinned digest. The IDMS is not used for it.
- `ocp/redhat/redhat-operator-index@<rebuilt digest>` must answer, with a raw manifest that hashes to that digest. The same repository by the rebuilt tag must hash to it too. Otherwise the result is `OCP_CATALOG_MISMATCH`.
- The CatalogSource's `spec.image` and the ClusterCatalog's ref must lead to that same digest. A ref by digest must name it. A ref by tag must be `sha256-<rebuilt hex>`, and that tag must hash to the rebuilt digest.
- The record holds the pinned digest and the rebuilt digest, each named for what it is.
- The catalog line of `images.txt` is replaced by the rebuilt one for the image check in section 4. It is never checked as written.

**What the spike found.** oc-mirror's docs don't say which tag the rebuilt catalog gets. The spike showed it. The tag is content-derived: `sha256-<rebuilt hex>`. The CatalogSource and the ClusterCatalog both name that tag, and neither names a digest. The dry run's `mapping.txt` also lists the catalog's source under a 32-hex tag, which means nothing and is not checked. Only the path and the destination tag are.

**The tag does not move.** A new build gives a new rebuilt digest, so it gets a new tag. An old bundle's CatalogSource keeps naming its own catalog. Nothing needs putting back for the catalog's sake. The files are kept as oc-mirror wrote them. The record names the pinned and the rebuilt digest.

### 4. Proving the bundle and related images resolve by digest (AC3)

**The list comes from the catalog, not only from `images.txt`.** A cluster asks for what the catalog says. So the check reads the rebuilt catalog's `catalog.json` inside `working-dir`. For each package named in `isc.yaml`, it takes every `olm.bundle` entry with its `image` and each `relatedImages[].image`. It adds the ISC's `additionalImages` and the rebuilt catalog.

**Each image is mapped and read.**
1. Map its source repository to the mirror, through the IDMS that was just checked. The catalog is the one exception. It is not in the IDMS, and section 3 inspects it directly.
2. Run `skopeo inspect --raw --no-creds docker://<mirror>@sha256:<hex>`.
3. The SHA-256 of the bytes must equal the digest. Otherwise the result is `OCP_IMAGE_MISSING`.
4. The set must equal `images.txt`, with the catalog line swapped for the rebuilt digest. Otherwise the result is `OCP_PLAN_MISMATCH`.
5. The rebuilt catalog's `catalog.json` may match in several files under `working-dir`. The check joins their entries before it builds the set.

**Proof from a client.** `ocp-load` runs the check as itself. The checks playbook then runs it again from tgta-pilot02, with `--no-creds`. That shows a target client, with no login, can resolve every image. The screenshot shows plain `skopeo inspect` for the bundle image, because its `Digest` line is easy to read.

### 5. Failure, rollback and later bundles

**Publish last.** The cluster files go to `raw-hosted` only after steps 1 to 5 pass. They go to `ocp-cluster/<bundle>/ocp-operators/`. Then `load-record.json` goes beside them. Last comes the marker `/var/lib/sc-import/ocp-loaded/<bundle>.json`. Nothing points at the pushed content until then.

**Why a separate top folder, `ocp-cluster/`.** `ocp/<bundle>/` belongs to the import. Its hand clean-up (README step 7) expects to find only the import's own files there. Keeping the two apart keeps both clean-ups simple.

**A foreign host in the log fails the run.** The code judges oc-mirror's log with the build's own rule, `ocp_archive.foreign_hosts`. Red Hat's names are allowed only as image names, never as `https://` URLs. The log names an image's registry, not where its bytes came from, and the enclave has no route out. oc-mirror's own cache and the target registry are allowed. A dry-run hit refuses before any push (`OCP_FOREIGN_HOST`). A real-run hit is a failure, and the tags are put back. `ocp_check.py` keeps a copy of the rule, with a test that compares it to the original.

**A crash can leave a work folder.** The next run clears `<scratch>/ocp-load/<bundle>` before it downloads, because the store client refuses to write over an existing file. The wrapper's lock means no other run uses the folder.

**No delete by digest.** A failed load deletes no image.
- The images are content-addressed and shared with earlier bundles. A delete by digest could break an older bundle's IDMS. The import follows the same rule.
- Nothing points at a half-loaded set, because nothing was published.
- A re-run pushes only what is missing. oc-mirror skips blobs that are already there.

**Two things are put back.** Before the push, the code reads every tag in the `ocp/...` repositories with its digest, and writes that list to a journal file. After a failure it reads them again.
- A tag that moved is set back to its old digest with `skopeo copy`. "Restore a moved tag" is not yet proven live (#163), so the spike must try it once.
- A tag that is new, and is not itself a digest, is deleted by its component id. A component whose version is a digest is never deleted.
- If a put-back fails, the result is `OCP_ROLLBACK_INCOMPLETE`.

**A re-run.** `ocp-load` on a bundle with a marker says `already-loaded` and changes nothing. `raw-hosted` is `ALLOW_ONCE`. After a failure between publishing and the marker, an existing cluster file is compared byte for byte and kept, as P1-F5-S2 does. An existing `load-record.json` is kept.

**Later bundles.** For a bundle after the first load, the operator, bundle and `ubi-minimal` digests are likely the same, so the push is almost free. Its rebuilt catalog is new and gets pushed under its own tag. No tag moves. The first bundle's published files stay in `ocp-cluster/target-a-2026.11-4/`. The newest bundle with a `load-record.json` is the current one. A `current` alias for cluster files is out of scope.

**The import's rollback is untouched.** `import-bundle` never writes under `ocp/` in `docker-hosted`. The shared lock means it never sees a load in flight. A failed import of -4 leaves no marker, so `ocp-load` refuses -4.

### 6. The record and the codes

One JSON line on stdout, which the wrapper sends to the journal with `logger -t sc-ocp-load`. The fields and their types are below. The published `load-record.json` is the same record plus `image_refs`. The journal line does not carry `image_refs`. The checks read that list from the published file.

| Field | Type | Meaning |
|---|---|---|
| `event` | string | `ocp-load`. |
| `bundle`, `catalog` | string | The bundle's name, and `ocp-operators`. |
| `result` | string | `loaded`, `already-loaded`, `refused` or `failed`. |
| `code`, `message` | string or null | The code from the table below, and a short cleaned reason. |
| `images` | integer | How many images the load checked. It equals `ocp.image_count` in the bundle's manifest. It is a count, not a list. |
| `catalog_pinned`, `catalog_rebuilt` | string | Digests, each named for what it is. |
| `cluster_files` | list of strings | The published file names. |
| `started`, `finished` | string | UTC times. |
| `host` | string | The import station's name. |
| `image_refs` | list of strings | Published record only. Each mirror reference by digest, such as `<registry>/ocp/<path>@sha256:<hex>`. |

| Code | Result | When |
|---|---|---|
| `OCP_BUSY` | refused | Another import or load holds the lock. |
| `STORE_DOWN` | refused | The store fails or an unexpected fault happens before the real run. This is the import's own code, reused so one fault has one name. The message names the exception type only. |
| `OCP_NOT_IMPORTED` | refused | The bundle has no import marker. |
| `OCP_NO_SPACE` | refused | The work folder has less than 2.2 times the tar. |
| `OCP_VERSION_MISMATCH` | refused | The image's oc-mirror isn't the release the bundle was built with. |
| `OCP_HASH_MISMATCH` | refused | A downloaded file differs from `BUNDLE-MANIFEST`, or is not in the store. |
| `OCP_PLAN_MISMATCH` | refused or failed | The dry run's `mapping.txt`, or the checked set, differs from `images.txt`. |
| `OCP_MIRROR_FAILED` | failed | oc-mirror exited non-zero or timed out (1,800 s). |
| `OCP_FOREIGN_HOST` | refused or failed | oc-mirror's log names a host that section 5 does not allow. Refused on the dry run, failed on the real run. |
| `OCP_FOREIGN_MIRROR` | failed | A cluster file breaks a rule in section 3. |
| `OCP_CATALOG_MISMATCH` | failed | The rebuilt catalog doesn't answer, or the CatalogSource leads elsewhere. |
| `OCP_IMAGE_MISSING` | failed | An image doesn't answer by its digest. |
| `OCP_PUBLISH_FAILED` | failed | A cluster file or the record could not be stored, or an existing file differs. |
| `OCP_ROLLBACK_INCOMPLETE` | failed | A moved or new tag could not be put back. The record's `cause` field holds the code of the fault that made the load fail. |

### 7. The import-side guard for `ocp/...`

The next `import-bundle` takes a snapshot of every `docker-hosted` repository, `ocp/...` included. `Store.tags()` raises an error for a component with no manifest asset. That error would stop the whole import with `STORE_DOWN`.

- **The guard.** For a repository named `ocp/...`, `tags()` skips a component with no manifest asset. The import never writes there, so such a component can't be its own. For every other repository the error stays.
- **The reserved id.** `_catalog()` in `import_bundle.py` refuses the bare id `ocp` with `BAD_MANIFEST`. A repository named `ocp` would sit beside `ocp/...`. The id `ocp-operators` stays fine.
- **Proof.** A test runs a full import with `ocp/...` repositories already in the store. Their tags and digests must be the same afterwards.
- **When the guard is needed.** The spike's check 6 says whether Nexus ever makes such a component. The guard goes in either way. It is a few lines, and a failure there would stop every later import.

## What changed from the 2026-11-27 spec

| Point | 2026-11-27 spec | Now |
|---|---|---|
| Paths | `lab/images/import-tools/`, `lab/import-station/bin/`, `/usr/local/sbin/ocp-load` | `lab/import-station/Containerfile`, code beside `import_bundle.py`, `/var/usrlocal/sbin/ocp-load` (bootc's `/usr` is read-only) |
| Code layout | One `ocp_load.py` | Two files: `ocp_check.py` (pure checks) and `ocp_load.py` (the run) |
| Running at the same time as an import | Not covered | Shares the import's lock |
| Which bundles | Any | Only one with an import marker |
| Cluster files | `ocp/<bundle>/<catalog>/cluster-resources/` | `ocp-cluster/<bundle>/<catalog>/`, outside the import's folder |
| Catalog digest | `catalog_digest` (later amended) | `rebuilt_catalog_digest`, which changes every build, read from `bundle-manifest.json` |
| Related images | `images.txt` only | Read from the catalog's bundle entries, then compared with `images.txt` |
| Tool check | Against the catalog entry | Release file against `tools.oc_mirror` in the bundle's manifest. A test ties the Containerfile's pin to the catalog entry. |
| Rollback | Not covered | No delete by digest; moved tags put back; new tags deleted |
| Import snapshot | Not covered | A guard in `Store.tags()` for `ocp/...`, a reserved id `ocp`, and a test |
| Nexus risk | A test push to `ocp/test/x` | Largely settled by P1-F5-S2. The spike covers the two settings that differ. |
| Pilot check | Claimed an existing `/v2/_catalog` allowance | The built P1-F8-S2 has no such check, so nothing to change |
| Pilot proof | One `podman pull` of the operator image | `skopeo inspect --raw --no-creds` of every image from tgta-pilot02 |
| Bad-archive test | `--source` replaced the whole archive | `--source` replaces only the files it holds. The test changes `isc.yaml`, so no 5 GB copy is needed. |
| Quiet window | 01:40 to 02:20 UTC | The current lab timing rules (Timing, below) |
| Open calls | Two calls for the owner | Both settled on 2026-11-30 (Decisions already made) |

## The spike (before any code)

**Question.** Does oc-mirror 4.22.22 disk-to-mirror, run on tgta-import01 with no route out, load bundle -4's archive into target A's Nexus? Does it leave content that the import station and a client can live with?

**Where and when.** On tgta-import01, by hand, with the owner's go. Never during an import. Check first that `sudo podman ps` lists only the `nexus` and `caddy-nexus` quadlets, which always run, and that the lock is free. Any other container means stop. Follow the timing rules below.

**The tool.** A throwaway container of `release-tools`, from the lab registry. It already has oc-mirror 4.22.22, skopeo and python3, so no image is built for the spike. The reference is read from `lab/inventory/group_vars/all.yml`, never typed.

**Steps.**
1. Record `free -m` and `df -h /var`.
2. Download the three files from `raw-hosted` into the layout the code will use: the tar in `src/`, the other two beside it. Check each SHA-256 against `BUNDLE-MANIFEST`. Also read `bundle-manifest.json`. Record where `rebuilt_catalog_digest`, `catalog_digest` and `tools.oc_mirror` sit, and the tool's value.
3. Inside the container, write `auth.json` (0600) from the podman secret. Run with `--network host`, `--memory 1536m`, and an environment of only `PATH`, `HOME` and `SSL_CERT_FILE`.
4. **Dry run** to `docker://10.77.0.140:5000/spike-f8s5`. Keep `mapping.txt` and its path. Record the catalog's target tag, and whether other images get tags.
5. **Real run.** Sample the cgroup's `memory.peak` and `anon`, and `MemAvailable`, every second. Record the time. Keep the log, and list every host it names.
6. List `cluster-resources/`. Keep the files (they hold no secrets). Note whether the CatalogSource names a tag or a digest. Find the rebuilt catalog's `catalog.json` inside `working-dir` and record its path.
7. From tgta-pilot02, run `skopeo inspect --raw --no-creds` on all four images by digest. For the catalog, use the rebuilt digest from `bundle-manifest.json`. Compare each SHA-256.
8. Search `docker-hosted` for the new components. Check each has a string `version` and an asset with `/manifests/` in its path.
9. Run disk-to-mirror once more. It should exit 0 and add nothing.
10. Move a tag and put it back. Copy one pushed image to a test tag, then copy another image over that tag, then copy the first image's digest back with `skopeo copy`. The tag must end at its first digest.
11. Clean up, with the owner's yes. Delete each `spike-f8s5/...` component by id, then delete the work folder.

**GO if all of these hold.**
1. Both runs exit 0, and the log names no host but `10.77.0.140:5000` and oc-mirror's own `localhost` cache.
2. The rebuilt catalog answers at the `rebuilt_catalog_digest` of bundle -4's manifest.
3. The bundle, the operator and `ubi-minimal` answer by their `images.txt` digests, with no login.
4. Every mirror field in the cluster files starts with `10.77.0.140:5000/spike-f8s5/`.
5. `MemAvailable` stays above 800 MB, and Nexus is not restarted or killed.
6. Every new component has the shape the import's snapshot expects. If not, the guard in section 7 is needed, and it goes in.
7. The second run adds nothing.
8. A moved tag is put back to its old digest.

**NO-GO, and what follows.**
- **The pushed catalog isn't the recorded `rebuilt_catalog_digest`.** P1-F6-S4's recorded digest doesn't match what a target sees. Stop. The catalog check must then tie the catalog by its `catalog.json` content instead. That needs a change on the vetting side first.
- **Nexus refuses a push.** Record the media type and the status. Try `force_basic_auth: true` on a test repository. If that fixes it, it is a Nexus setting call for the owner.
- **Memory runs out, or Nexus is killed.** Try `--parallel-images 1 --parallel-layers 2`. If that is still short, raising tgta-import01 to 6 GB is a call for the owner.
- **A moved tag does not come back.** The rollback in section 5 can't rely on `skopeo copy`. Stop and report.
- **The log names an outside host.** Stop. That is a real finding. Never add a route out.

The spike's files go into the repo as test fixtures (the mapping, the cluster files, a cut of `catalog.json`, `isc.yaml` and `images.txt`). The spike used `spike-f8s5/` in place of `ocp/`, so the fixture loader rewrites that prefix.

## The checks

`lab/playbooks/ocp_load_checks.yml` proves the result. Each check prints PASS or FAIL, and the play fails once at the end. The story's six criteria are AC1 to AC6. AC7 and AC8 are this design's own, added for the refusal and the next import.

| AC | Check | Fails when |
|---|---|---|
| 1 | The newest `sc-ocp-load` journal line says `loaded` or `already-loaded` for the newest imported bundle. Its `images` count equals `ocp.image_count` in the bundle's manifest, and it names both catalog digests. | Another result, or a missing field. |
| 2 | The published cluster files pass the rules in section 3, run again from the PXE VM. | Any rule fails. |
| 3 | From tgta-pilot02, `skopeo inspect --raw --no-creds` of every image in `load-record.json`, by digest, with a matching SHA-256. | Any image is missing, or a hash differs. |
| 4 | Recorded on the as-built page as a limit. | — |
| 5 | The playbook's output, the Nexus browse view, the IDMS and CatalogSource text, and the journal line go to the vault. | A secret in a capture. |
| 6 | The vault sync. | — |
| 7 | A copy of `isc.yaml` with one changed byte is refused with `OCP_HASH_MISMATCH`, and `docker-hosted` is unchanged. It runs before the first load. | The run is not refused, or the store changed. |
| 8 | After the load, `import_station_checks.yml --tags rollback` still passes. It takes a snapshot over the `ocp/...` repos, loads a test bundle and rolls it back. Bundle -4 was imported before the first load, so its import is not the proof. The next bundle's import repeats it when it arrives. | The snapshot fails or the compare differs. |

## Timing

Lab rules for every live step in this story:
- No changes on vet-git01 or vet-store01 during :47 to :58 or :17 to :30 UTC, or from 01:40 to 02:35 UTC. This story's live steps touch tgta hosts and the PXE VM only. The rule still holds for any read that could add load there.
- Never run `ocp-load` or the spike during an import on tgta-import01.
- Keep tgta-import01's available memory above 800 MB. Stop a run that drops below it.

Run time, from P1-F5-S2's measures: about 2 minutes to download and hash the archive, under 1 minute to extract, and a few minutes to push.

## Cost in the lab

- **Disk:** about 10 GiB of work space during a load, deleted after. About 1.9 GiB of new registry blobs for the first load, and little for later ones.
- **Memory:** the spike sets the cap. P1-F5-S2's run needed only 19 to 60 MiB of program memory, and the rest was page cache.
- **Image:** `import-tools` grows by about 300 MB.

## What it doesn't do

- It builds no cluster and applies no cluster file. A CRC or SNO cluster is a stretch item.
- It doesn't read the archive from the media, and it doesn't run inside `import-bundle`.
- It deletes no image by digest.
- It adds no route out and no registry mirror to make oc-mirror work.
- It doesn't check image signatures. That is Phase 2.
- It makes no `current` alias for cluster files.
- It never loads the OpenShift release payload. The ISC leaves it out.
- It changes no Nexus setting, such as `force_basic_auth`, unless the spike's NO-GO branch says so and the owner agrees.

## Testing

- Unit tests are `unittest`, in `lab/import-station/tests/`. They run in the `import-tools` image on the PXE VM, with no network, as the station's README says.
- `test_ocp_check.py` covers the pure checks: the image list, the mapping, the cluster files and the image set. Cases include a `quay.io` mirror, a foreign string in an unnamed field, an unknown file, a wrong catalog digest and a tag-form CatalogSource.
- `test_ocp_store.py` covers the store client's streamed download and `skopeo inspect` call.
- `test_ocp_load.py` covers the run: the order of steps, a refusal that pushes nothing, a failure that publishes nothing, the tag put-back, one record line, and no secret in any output.
- `test_ocp_import_guard.py` covers section 7. `test_ocp_image.py` ties the Containerfile's pin to the catalog entry. `test_ocp_wrapper.sh` runs the wrapper with stubs. `test_ocp_play.py` reads the checks playbook's YAML.
- The live run is the proof. Its output goes to the vault as the story's screenshots.

## Docs

- `docs/as-built/09-pilots-and-gate-1.md` gets a P1-F8-S5 section: what was built, the live results and the limits (no cluster).
- A runbook, `docs/runbooks/load-openshift-content.md`: how an operator runs `ocp-load`, reads the result, and finds the cluster files.
- `lab/README.md` gets a step for the load and its checks. `lab/import-station/README.md` gets the new files and codes. `cross-enclave-architecture.md` gets an as-built line under the OpenShift handling.
- The spec and plan are copied to the vault with `python docs/superpowers/sync_to_vault.py`.

## Calls made in this revision

- A shared `ocp/` prefix, so the IDMS never changes between bundles and cluster nodes don't restart for each bundle.
- Load from `raw-hosted`, not the media, because disk-to-mirror writes into its source folder.
- Share the import's lock, and load only imported bundles.
- Cluster files go to `ocp-cluster/<bundle>/`, outside the import's own folder.
- Check related images from the catalog's own bundle entries, then compare them with `images.txt`.
- Never delete an image by digest on failure. Put back only the tags that moved, and delete only new non-digest tags.
- Spike in a throwaway `spike-f8s5/` prefix, so the real first load starts from an empty `ocp/`.
- Add `OCP_PUBLISH_FAILED`, because the design study had no code for a failed publish.
- Let `--source` replace single files, so the bad-archive test needs no 5 GB copy.
- Prove the next import with the existing rollback check, until a bundle arrives after the first load.
- Fix the catalog at `ocp-operators` and drop the `--catalog` option, because Phase 1 has one catalog and a dead option invites a wrong marker.
- Reuse the import's `STORE_DOWN` for a store fault, and add `OCP_FOREIGN_HOST` for the log rule.
- Check the rebuilt catalog by its own path and its content-derived tag, not through the IDMS.
