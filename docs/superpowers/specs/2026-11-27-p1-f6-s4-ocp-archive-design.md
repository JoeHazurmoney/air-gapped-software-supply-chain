# P1-F6-S4: per-target OpenShift archive from the approved registry (design)

- **Story:** P1-F6-S4, per-target OpenShift archive from the approved registry. Vault: [P1-F6 Bundle build](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F6%20Bundle%20build.md), section P1-F6-S4.
- **Issue:** #155
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- *Changed at pre-flight (2026-11-29): the enclave spike (Task 2) ran 2026-11-29 and the result is GO, accepted the same day. The fallback in section 5 is not built. This story is built on branch `155-p1-f6-s4-ocp-archive`, stacked on `154-p1-f6-s2-full-bundle`, and its PR is based there. Its live proof runs in one session with P1-F6-S2's.*
- **Builds on:** P1-F2-S6 (oc-mirror v2 in the DMZ; `docs/superpowers/specs/2026-11-24-p1-f2-s6-oc-mirror-design.md`, code `lab/seed/dmz-acquire/bin/acquire_ocp.py`), P1-F5-S2 (G4, OpenShift content in `approved-docker`), P1-F1-S8 (G5, the merged lock file), and P1-F6-S2 (G5, the bundle build that calls this step).

## Goal and why

Build target A's OpenShift archive inside the vetting enclave, from the approved registry, holding only the operators target A's manifest lists. The story's words: "targets get only their operators and nothing bypasses vetting."

Why it matters:
- The DMZ archive is built per catalog entry, not per target. A second target with fewer operators must not get the rest.
- Re-mirroring from the approved registry means every image in the archive passed vetting and promotion. Nothing comes from Red Hat directly.
- It settles the design doc's open risk: "oc-mirror from the approved registry". The vetting enclave has no internet, so the proof is real.

## In and out

**In:**
- `bin/ocp_archive.py` in the `release` seed, called by G5's bundle build before it seals the bundle.
- An ImageSetConfiguration (ISC) per OpenShift product in target A's merged lock file.
- A `registries.conf` that sends `registry.redhat.io` and `registry.access.redhat.com` to the approved registry.
- oc-mirror v2 mirror-to-disk (dry run, then the real run), then a check that the archive holds exactly the expected images.
- A spike first (Task 2), to prove the enclave mode works here before code is written.
- If the spike fails: the docx's fallback, recorded and used (AC4).

**Out:**
- Disk-to-mirror into target A's registry, and the IDMS, ITMS and CatalogSource (P1-F8-S5, G7).
- The OpenShift release payload (commented out in the catalog for disk).
- Signing the archive (Phase 2).

**Anti-goals:**
- No pull from any registry but `approved-docker`. The job fails if oc-mirror reaches anything else.
- No operator, bundle or image that target A's lock doesn't name. A test proves an unlisted one is left out.
- No tag-only references. Every image is pulled by digest.

## Design

> *Changed at pre-flight (2026-11-29): the bundle folder is named by the lock entry's `catalog` id, `ocp/<catalog>/`, not a product id. The lock has no `product_id` (P1-F6-S2 Ruling D3). Every `<product>` below now reads `<catalog>`.*

```mermaid
flowchart LR
  subgraph DMZ["DMZ (built: P1-F2-S6)"]
    A["acquire-ocp<br/>mirror-to-disk from Red Hat"]
  end
  subgraph VET["Vetting enclave (no internet)"]
    Q["quarantine, vet"]
    AP[("approved-docker<br/>10.77.0.131:5003/ocp/&lt;set12&gt;/...<br/>(G4, P1-F5-S2)")]
    L["lockfiles/target-a.resolved.yaml<br/>(G5, P1-F1-S8)"]
    C["reviewed catalog entry<br/>catalog/entries/ocp-operators.yaml"]
    S["ocp_archive.py<br/>ISC + registries.conf<br/>oc-mirror --v2 m2d"]
    B["bundle work folder<br/>ocp/&lt;catalog&gt;/mirror_000001.tar<br/>isc.yaml, images.txt"]
  end
  T["target A<br/>disk-to-mirror (P1-F8-S5)"]
  A -->|"drop"| Q -->|"d2m"| AP
  L --> S
  C --> S
  AP -->|"pull by digest only"| S --> B -->|"in the bundle, on media"| T
```

### 1. The ISC, from the lock

- Input: each lock entry with `ecosystem: ocp` in `lockfiles/target-a.resolved.yaml`. The lock is the reviewed form of the manifest *(Claude's call: the target owner approved exactly this, by MR)*.
- For each, read the reviewed catalog entry from the `catalog` checkout the build already has. Build the ISC with `build_isc(entry)`, copied from `acquire_ocp.py`.
- Then narrow it to the lock: packages and `additionalImages` the lock doesn't list are dropped. Today the lock lists all of `ocp-operators`, so nothing is dropped live. The unit test proves the narrowing.
  - *Changed at pre-flight (2026-11-29): filtering is per catalog entry. The lock copies the entry's `packages` (`name@version`) and `additional_images` (digests) in full, and a manifest pins only the entry's index digest, so a manifest can't pick operators inside one entry. The filter stays and AC1 tests it. It matches packages by `name@version` and images by digest. The job fails `BAD_LOCK` if the lock names a package or image the entry lacks, or if its `index_digest` differs from the entry's catalog digest. Narrowing inside one entry would need a later manifest change.*
- **The catalog reference.** The ISC names the catalog as `registry.redhat.io/redhat/redhat-operator-index@<digest>`.
  - The digest is the one G4 recorded when it pushed the catalog to `approved-docker` *(Claude's call)*. It is read from the set's `set.json` in `approved-raw` (`ocp/<set12>/set.json`), which the lock entry's `ocp:` block names.
  - *Changed at pre-flight (2026-11-29): `set.json` has no catalog field. `ocp_archive.load_set(nexus, lock_entry, registry_host, oc_mirror_pin)` finds the `images[]` item whose `digest` is the lock's `index_digest`. Its `pushed_digest` is the approved catalog digest. `load_set` reads `approved-raw` only. It also requires `set.json`'s archive sha256 set to equal the lock's `ocp.archives` set, which binds the set to the vetted records. P1-F6-S2's build calls it before the builder.*
  - oc-mirror v2 may rebuild a filtered catalog during disk-to-mirror. If so, the approved catalog's digest differs from the manifest's pin (`sha256:3fe5bd1a...`), and the pin would fail.
  - *Changed at pre-flight (2026-11-29): the catalog entry and manifest pin `sha256:3fe5bd1a...`, and the approved catalog is `sha256:e977f335...`. The text above said `sha256:2fa59008...` for the manifest's pin. That was an older pin, and it is fixed here (D20).*
  - G4's record ties the two digests together, so the pin still means "the catalog target A approved".
- The ISC is written to `ocp/<catalog>/isc.yaml` in the bundle. P1-F8-S5 reuses it for disk-to-mirror on the target.
- *Changed at pre-flight (2026-11-29): the spike found that oc-mirror always rebuilds the catalog. The pinned `e977f335...` is in the archive, but the target may see a rebuilt one. The job returns both `catalog_digest` (the ISC pin) and `rebuilt_catalog_digest` (from the archive's `filtered-catalogs/<x>/digest`), and P1-F6-S2's manifest records both. `images.txt` holds the dry-run mapping's source refs, sorted. P1-F8-S5's catalog line follows P1-F5-S2's Ruling M.*

*Changed at pre-flight (2026-11-29): `<product_id>` in the bundle layout is the lock entry's `catalog` id. The lock has no `product_id`. In this story that means `ocp/<product>/` in the bundle, and `ocp/<product>/isc.yaml` above, use the catalog id.*

### 2. Pulling from the approved registry

Per oc-mirror's enclave docs (`docs/features/enclave_support.md`): mirror-to-disk keeps the original references and follows `registries.conf` mirrors.

```toml
# $HOME/.config/containers/registries.conf, written by the job
unqualified-search-registries = []

[[registry]]
prefix = "registry.redhat.io"
location = "registry.redhat.io"
blocked = false
[[registry.mirror]]
location = "10.77.0.131:5003/ocp/<set12>"
pull-from-mirror = "digest-only"

[[registry]]
prefix = "registry.access.redhat.com"
location = "registry.access.redhat.com"
[[registry.mirror]]
location = "10.77.0.131:5003/ocp/<set12>"
pull-from-mirror = "digest-only"
```

- The mirror is `<approved registry>/<namespace>`. G4 gives each archive set its own namespace, `ocp/<set12>` (P1-F5-S2 Call 1), so it is read from `set.json`'s `namespace`, not typed here. The host comes from the lab variable `approved_registry` (`10.77.0.131:5003`). *Changed at pre-flight (2026-11-29): there is no new lab variable. The host is `cfg["registry_host"]` from `bot.json` (P1-F6-S2 Ruling D1). A retry namespace such as `ocp/5a6192d2c311-r1` is normal. The job reads `namespace` and never types it.*
- **TLS:** the lab CA goes in `/etc/containers/certs.d/10.77.0.131:5003/ca.crt` inside the job container. *Changed at pre-flight (2026-11-29): the job points `CONTAINERS_REGISTRIES_CONF` at its own file, and the CA and conf paths are parameters so tests write to a temp folder. Plan Task 3 lists the image's `/etc/containers/registries.conf*` and confirms no mirror for the two hosts, because the spike ran in `vet-tools`, which has none.*
- **Login:** an auth file with the `bundle` account (role `sc-bundle`: read and browse on `approved-docker`). It is a protected, masked CI variable, written to a `0600` file. G5 makes the same variable for the bundle build.
- **No internet** is a fact of the enclave: vet-git01 has no route out (`isolated.yml`). The job also checks oc-mirror's log. Any host but `10.77.0.131:5003` in it fails the job with `FOREIGN_SOURCE`.
  - *Changed at pre-flight (2026-11-29): the real log never names `10.77.0.131`. It names `registry.redhat.io` and `registry.access.redhat.com` as image names, and `127.0.0.1:55000` (oc-mirror's own cache). Joe accepted this rule on 2026-11-29. The enclave fact backs it up, and the job fails `FOREIGN_SOURCE` if the log names any host outside the allowed set. Allowed: `registry.redhat.io`, `registry.access.redhat.com`, `127.0.0.1` or `localhost` with any port, and the approved host. Any other `host[:port]` fails. A test pins it with the spike's real log lines.*

### 3. Running oc-mirror

- `oc-mirror` 4.22.22, the same release and tarball SHA-256 as the DMZ (`catalog/entries/oc-mirror-client.yaml`). It goes into G5's `release_tools` image the way `lab/images/acquire-tools/Containerfile` adds it, with `/usr/local/share/oc-mirror/release`.
- The job checks the running version against that file with `installed_release()`, copied from `acquire_ocp.py`.
  - *Changed at pre-flight (2026-11-29): the binary prints `4.22.0-202611031655...`, not `4.22.22`, so it is never compared. The job checks the image's release file against the catalog entry's `source.oc_mirror_version`, and the tarball sha256 against `oc-mirror-client`'s `verification.sha256` (passed in as `approved["oc_mirror_pin"]`). It logs the binary's `GitVersion` only. A mismatch is `VERSION_MISMATCH`.*
- `REGISTRY_*` variables are removed first (`clean_env`). oc-mirror's built-in registry reads them and crashes.
  - *Changed at pre-flight (2026-11-29): `clean_env` alone is not enough: the job also holds `NEXUS_PASSWORD`, `RELEASE_BOT_TOKEN`, `CI_JOB_TOKEN` and maybe proxy variables. oc-mirror gets an allowlist: `PATH`, `LANG`, `LC_ALL`, `HOME` and `TMPDIR` (both scratch), and `CONTAINERS_REGISTRIES_CONF`. A run has a timeout of 1,800 s.*
- Run `mirror_argv(isc, authfile, cache, target, dry_run=True)`, then the same with `dry_run=False` into the same folder. The archive then carries `working-dir/dry-run/mapping.txt` (as P1-F2-S6 does).
- The cache is a scratch folder in the job, deleted at the end. The archive folder is inside G5's bundle work folder, so nothing is copied twice.
  - *Changed at pre-flight (2026-11-29): oc-mirror also leaves `working-dir/` beside the tar, about 2.9 GB of extracted catalog, logs and history, and P1-F6-S2 allows only `isc.yaml` and `images.txt` beside the tar. So oc-mirror runs into `<partial>/.tmp/ocp-<catalog>/out` with its cache beside it. After the checks pass, `mirror_*.tar` is renamed into `ocp/<catalog>/` (same disk), then `isc.yaml` and `images.txt` are written. The rest goes with `.tmp/`.*

### 4. Checking the archive

All from `read_archive(tar_paths)` and `check_packages(entry, catalogs, content)`, copied from `acquire_ocp.py`, plus one new check.

| Check | Fails with |
|---|---|
| `missing` from `read_archive` is empty (every manifest has its blobs) | `ARCHIVE_INCOMPLETE` |
| Each pinned operator version is a bundle in the archive's filtered catalog | `PACKAGE_MISSING` |
| The filtered catalog holds **only** the lock's packages | `EXTRA_PACKAGE` |
| The archive's images equal the dry run's `mapping.txt` set, and that set is the catalog, the listed bundles' related images, and the listed `additionalImages` | `EXTRA_IMAGE` or `IMAGE_MISSING` |
| *Changed at pre-flight (2026-11-29): the expected top-level set is the catalog at the approved digest, each locked bundle's `image` and `relatedImages`, and the locked additional images. Each must also be a top-level image in `set.json`, which ties the archive to the vetted set. Related images from the archive's own filtered catalog would be circular. So when the lock is not narrowed (its packages and additional images equal the catalog entry's, as every real lock is today), the vetted set is the second source: every vetted digest outside the catalog repo must be a revision in the archive, or the check fails with `IMAGE_MISSING`. A narrowed lock (unit tests only today) keeps the archive-derived set.* | `EXTRA_IMAGE` or `IMAGE_MISSING` |
| Every image digest in the archive is in `approved-docker` (one `skopeo inspect` per digest) | `NOT_APPROVED` |
| *Changed at pre-flight (2026-11-29): each revision outside the catalog repo is in `set.json` (`images[].digest`, `pushed_digest`, `extra[].digest`). A catalog-repo revision not in `set.json` is oc-mirror's rebuilt catalog and is exempt, as P1-F5-S2's Ruling M is. Its content is checked by the two package rows. Approval uses `registry.Registry.inspect_raw` (repo `<namespace>/<repo path>`), not a new skopeo wrapper. `NotFound` is `NOT_APPROVED`, any other error is a fault, and the bytes must hash to the digest.* | `EXTRA_IMAGE`, `NOT_APPROVED` |
| *Changed at pre-flight (2026-11-29): no member under `working-dir/logs/` in the tar holds the `bundle` password or its base64 token. The DMZ playbook scans its tar the same way before it moves.* | `SECRET_IN_ARCHIVE` |

- `images.txt` is written beside the archive: one `<original ref>@sha256:<hex>` per line, sorted. G7 and the reviewer page read it.
- **Drift guard.** A unit test compares the copied functions' source with `lab/seed/dmz-acquire/bin/acquire_ocp.py`. *Changed at pre-flight (2026-11-29): it also compares the constants they use (`REVISION_RE`, `CATALOG_RE`, `BUNDLE_IMAGE_RE`, `REF_RE`, `MAX_MAPPING_BYTES`, `MAX_CATALOG_BYTES`, `RELEASE_FILE`).* It runs in this repo and is skipped in GitLab, where the DMZ code isn't present. That keeps the two copies the same when one changes.

### 5. The fallback (AC4)

Used only if Task 2's spike fails, and recorded in the spec, the notes and `cross-enclave-architecture.md`.

*Changed at pre-flight (2026-11-29): the spike passed (GO, accepted 2026-11-29), so this fallback is not built. Plan Task 6 is skipped. Plan Task 8 records the spike's numbers.*
- The docx's fallback: a per-target archive built in the DMZ and vetted.
- In the lab, the DMZ's archive for `ocp-operators` already equals target A's set. So the fallback copies the vetted, approved DMZ archive into `ocp/<catalog>/`, with the same checks. P1-F5-S2 deletes the archives from quarantine and keeps no copy. So the fallback first needs G4 to keep one in `approved-raw`.
- For a second target, the DMZ would need one ISC per target. That is a Phase 3 change, logged, not built here.

## Interfaces

**Offers:**
- In the bundle: `ocp/<catalog>/mirror_000001.tar` (and any `mirror_00000N.tar`), `ocp/<catalog>/isc.yaml`, `ocp/<catalog>/images.txt`. All listed in `BUNDLE-MANIFEST` by G5. For P1-F7-S2 (load as raw) and P1-F8-S5 (disk-to-mirror).
- `ocp_archive.build(lock_entry, catalog_entry, approved, work, tools) -> dict`, returning `{"product", "archives", "images", "catalog_digest"}`. G5's build calls it once per OpenShift product.
  - *Changed at pre-flight (2026-11-29): it returns `catalog` in place of `product`, `archives[]` rows of `{bundle_path, sha256, size}`, `images`, `catalog_digest`, `rebuilt_catalog_digest`, `image_count`, `namespace`, `set_json` (`{repo, path}`) and `records` (the `vetting/` paths of the set's archive records). These fill the per-entry `ocp` object that P1-F6-S2's bundle-manifest schema gains. `approved` comes from `ocp_archive.load_set`, which P1-F6-S2's build calls first.*
- Error codes: `FOREIGN_SOURCE`, `ARCHIVE_INCOMPLETE`, `PACKAGE_MISSING`, `EXTRA_PACKAGE`, `EXTRA_IMAGE`, `IMAGE_MISSING`, `NOT_APPROVED`, `VERSION_MISMATCH`. Each fails the bundle build.
  - *Changed at pre-flight (2026-11-29): the codes also include `BAD_LOCK` and `SECRET_IN_ARCHIVE`. S4 raises `OcpError` only. The copied helpers' `NO_IMAGES_IN_ARCHIVE`, `UNMAPPED_REPO` and `AMBIGUOUS_REPO` surface as `ARCHIVE_INCOMPLETE`, and `BAD_ENTRY` as `BAD_LOCK`. P1-F6-S2's build turns an `OcpError`, and any `NexusError` from `load_set`, into `BuildError("OCP_BUILDER_FAILED", "<ocp code>: <msg>")`.*
- Lab variable `approved_registry` (`10.77.0.131:5003`) in `group_vars/all.yml`, if G4 hasn't made one. The namespace is per set, from `set.json`. *Changed at pre-flight (2026-11-29): no lab variable is added. The host is `cfg["registry_host"]`.*

**Assumes:**
- **G4 (P1-F5-S2):** OpenShift content is in `approved-docker` under `10.77.0.131:5003/ocp/<set12>/<original repo path>`, by digest. `approved-raw` `ocp/<set12>/set.json` gives the `namespace` and the approved catalog digest. G4 doesn't keep the DMZ archive, so the fallback would need that added to P1-F5-S2. *Changed at pre-flight (2026-11-29): the lock holds no sha256 for `set.json`, and `approved-raw` refuses overwrites. `load_set`'s archive cross-check binds the file to the vetted records.*
- **G5 (P1-F1-S8):** lock entries for ocp products carry `catalog` (the entry id), the pinned index digest, and the package and image lists.
- **G5 (P1-F6-S2):** the bundle build calls `ocp_archive.build` before sealing, gives it a work folder on the staging disk, and lists `ocp/` in `BUNDLE-MANIFEST`. Its image is `release_tools`, which this story extends with oc-mirror.
- **P1-F2-S6 (built):** `build_isc`, `pinned`, `parse_ref`, `read_archive`, `check_packages`, `mirror_argv`, `clean_env`, `installed_release` and `MAPPING_NAME` keep their signatures.

## Acceptance criteria

1. The ISC is generated from target A's lock and the reviewed catalog entry. A unit test with a two-operator entry and a lock listing one proves the other is left out. (Story AC1.) *Changed at pre-flight (2026-11-29): filtering is per catalog entry, as section 1 says. A manifest can't pick operators inside one entry.*
2. **Live:** mirror-to-disk runs on vet-git01 with `approved-docker` as its only source. oc-mirror's log names no other host. (Story AC2.) *Changed at pre-flight (2026-11-29): "no other host" means no host outside the allowed set in section 2: the two Red Hat image-name hosts, `127.0.0.1` or `localhost`, and the approved host.*
3. **Live:** the archive holds exactly the images in `images.txt`: the filtered catalog, `file-integrity-operator` 1.5.0's images, and `ubi10/ubi-minimal@sha256:d63890a6...`. Each is in `approved-docker`. (Story AC3.)
   - *Changed at pre-flight (2026-11-29): "each image is in `approved-docker`" exempts oc-mirror's rebuilt catalog, as P1-F5-S2's Ruling M does. The archive holds five catalog-repo revisions that `set.json` does not list. The package checks cover the rebuilt catalog's content. Every other image must be in `set.json` and approved. Joe may still redirect this.*
4. The spike's result settles the docx risk. It is written in `cross-enclave-architecture.md` and the implementation notes. If it fails, the fallback is built and used. (Story AC4.)
5. A wrong oc-mirror release, a foreign host in the log, an extra package, an extra image and an unapproved digest each fail with their code. `REGISTRY_*` variables never reach oc-mirror. Unit tests. *Changed at pre-flight (2026-11-29): a credential in the archive's logs fails `SECRET_IN_ARCHIVE`, and the job's secrets and proxy variables never reach oc-mirror. Unit tests.*
6. The drift test passes in this repo.
7. Screenshots and the vault sync. (Story AC5 and AC6.)

## Live proof

1. Task 2's spike, by hand on vet-git01 in the `release_tools` image: the registries.conf, a one-package ISC, `oc-mirror --v2 --dry-run`, then the real run. Record success or the exact error.
2. After the seed MR, a bundle build on `main`. The `ocp` step's log shows the ISC, the version check, both oc-mirror runs and `OCP OK ocp-operators 4 images`.
3. `tar -tf ocp/ocp-operators/mirror_000001.tar | head` and `images.txt` on the staging disk.

**Screenshots** (vault `screenshots/P1-F6-S4/`; no auth file visible):
1. The bundle build's `ocp` log section, with the source host and `OCP OK`.
2. `images.txt` beside the catalog entry, showing they match.

## Cost in the lab

- **Disk (vet-git01, during a build):** the archive is about 4.8 GiB (SIZING.md: 4.77 GiB, the filtered index stored three times). The cache is about 1.9 GiB of unique blobs. Peak about 7 GiB, then 4.8 GiB stays in the bundle. Task 1 measures free disk first.
  - *Changed at pre-flight (2026-11-29): the spike's scratch peaked at 9.5 GiB, and host `/var` grew 8.05 GiB. The tar is about 5.1 GB. P1-F6-S2's `NO_DISK` total counts `ocp.archives[].size`, so its 10 GB margin covers the cache and `working-dir` (about 4.4 GB). vet-git01 had about 80 GiB free.*
- **Memory:** oc-mirror peaked under 1 GB in the DMZ (acquire01 at 0.8 GB used). The build's own cap applies (G5).
  - *Changed at pre-flight (2026-11-29): the spike's container peaked at 1,060 MiB (1,111,420,928 B), over the 1,024 MB cap. P1-F6-S2 raises the bundle runner's cap to 1,536 MB and `bundle.min_free_mb` to 1,836. The live run records the job's real peak. Joe may still redirect this.*
- **Time:** the DMZ run took minutes over the internet. Over the lab switch, expect 3 to 8 minutes. Task 2 measures it. *Changed at pre-flight (2026-11-29): the spike's runs took 7 to 8 s (dry) and 11 to 15 s (real). A mirror run has a 1,800 s timeout.*

## Risks

| Risk | Effect | Handling |
|---|---|---|
| The approved catalog's digest differs from the pin | oc-mirror can't find the catalog | Use G4's recorded digest. Task 2 checks what `approved-docker` holds. |
| oc-mirror ignores `registries.conf` for catalogs | The enclave mode fails | Task 2's spike. If it fails, try oc-mirror's `--src-tls-verify` and a catalog ref written as the mirror. If that fails too, use the fallback. |
| The filtered catalog is rebuilt again on m2d | The digest in the archive changes | Accepted: `images.txt` records the new digest, and P1-F8-S5 uses it. |
| vet-git01's disk is short | The build fails partway | Task 1 measures. The cache is removed after each run. |
| The live proof can't show filtering | Exclusion is proven only by a unit test | Call for Joe 1. |

## Calls for Joe

1. **Proving the filter live.**
   - A: the unit test only, since target A lists the one OpenShift entry the catalog has (this design).
   - B: add a second small operator to the catalog, not in target A's manifest, so the live archive must leave it out.
   - **Recommend A.** B costs 1 to 3 GB in the DMZ, quarantine and approved stores, plus a catalog MR and a vetting run.
   - If B: a catalog MR and an acquire run come first, and AC3 gains "the second operator is absent".
2. **oc-mirror on target A.** Merged into P1-F8-S5's Call 1, which owns it (batch overview C60). The batch recommends baking oc-mirror into `import-tools`. That keeps target A's manifest as Joe set it. Nothing in this story changes either way.

## Claude's calls

- **The ISC comes from the lock, not the raw manifest:** the lock is what the owner approved.
- **The catalog is pinned to G4's recorded digest:** the manifest's digest may not exist in `approved-docker`.
- **The mirror namespace comes from `set.json`:** each archive set has its own namespace, so a fixed `ocp/` prefix would miss it.
- **`pull-from-mirror = "digest-only"`:** a tag can't be turned into another image on the way.
- **A spike before code:** the whole story depends on one oc-mirror behavior.
- **Each image checked in `approved-docker`:** a cache hit can't stand in for an approved image.
- **Copy the DMZ helpers, with a drift test:** the bundle job can't import the DMZ's code in GitLab.
- **The archive is built in G5's work folder:** no second copy on a tight disk.
