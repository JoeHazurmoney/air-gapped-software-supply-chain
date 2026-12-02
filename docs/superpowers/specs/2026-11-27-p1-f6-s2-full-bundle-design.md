# P1-F6-S2: build a full bundle (design)

- **Story:** P1-F6-S2, "Build a full bundle". Vault: [P1-F6 Bundle build](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F6%20Bundle%20build.md). Pattern: [P1-F1-S6 wd2l reuse](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/spikes/P1-F1-S6%20wd2l%20reuse.md). Decisions P.16, P.17 and P.18.
- **Issue:** #154
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F1-S8 (G5: the merged lock file, the `release` project, `check_lock.py`). P1-F5-S1 and S2 (G4: the approved store). P1-F4-S4 (`87-p1-f4-s4-vetting-record`: one record per file). #46 (the closure baseline in `catalog/sizing/`). P1-F6-S4 (G6: the OpenShift archive).

## Goal and why

**Story:** "As the transfer operator, I want one self-describing bundle per target, so that one hash-list check covers the whole transfer."

A bundle is the only thing that crosses to a target. So it must hold everything the target needs, and nothing else. It must prove that by itself, with no lookup back into the vetting enclave. Missing dependencies in an air-gapped target bit Joe in production. So the build also proves the target can install every package in the bundle with nothing else.

## In and out

**In:**
- A `build-bundle` job in the `release` project. It reads one merged lock file, checks it against the approved store, and builds the bundle in a folder on vet-git01.
- The bundle layout from AC2: `repos/`, `images/`, `raw/`, `ocp/`, `resolved.yaml`, `vetting/` and `BUNDLE-MANIFEST`.
- A machine-readable `bundle-manifest.json`, schema-checked and shown as Markdown and HTML, modelled on wd2l's release manifest.
- Two proofs in the build: `dnf` reads each repo, and every package's dependencies close within the bundle.
- A one-click start from the merged lock's pipeline.

**Out (anti-goals):**
- **No resolving.** The build never picks content. It takes the merged lock as is (P1-F1-S8 AC7).
- **No content from quarantine, the DMZ or the internet.** Only `approved-raw` and `approved-docker`.
- **No signing.** That is Phase 2 (P2-F1).
- **No media write.** That is P1-F6-S3 (G6).
- **No new OpenShift mirroring logic.** `ocp/` holds S4's archive (G6).
- **No deletes.** The build never removes an older bundle. A person prunes, by a written step.

## The design

### The flow

```mermaid
flowchart LR
  MR[bot MR merged\nmanifests main] --> MP[manifests main pipeline]
  MP -->|manual: build-bundle\nmaintainers only| BJ[release: build-bundle\nBUNDLE_TARGET, LOCK_COMMIT]
  BJ --> G{guards:\nwindow, memory, disk}
  G --> CK[check_lock --mode build\nlock vs approved index]
  CK --> FE[fetch every file and image\ncheck bytes vs lock]
  FE --> RP[repos: createrepo_c,\nupdateinfo filtered, modifyrepo_c]
  FE --> IM[images: one archive each]
  FE --> RW[raw/]
  FE --> OC[ocp/: S4 builder, G6]
  RP --> PR[proofs: dnf reads,\nclosure on bootc rpmdb]
  IM --> PR
  PR --> BM[bundle-manifest.json + .md + .html\nBUNDLE-MANIFEST]
  OC --> BM
  RW --> BM
  BM --> OUT[(vet-git01\n/var/lib/sc-bundles/target-a-2026.12-1/)]
  BM --> REC[build record\nrelease: builds branch]
  OUT --> S3[P1-F6-S3 media, G6]
```

### What a bundle holds

```text
target-a-2026.12-1/
  BUNDLE-MANIFEST            sha256sum format: every other file in the bundle
  bundle-manifest.json       what this bundle is (schema: bundle-manifest.schema.json)
  BUNDLE.md, BUNDLE.html     the same, for a reader
  resolved.yaml              the merged lock, byte for byte
  repos/<product_id>/Packages/*.rpm
  repos/<product_id>/repodata/   createrepo_c, plus updateinfo (and modules) by modifyrepo_c
  images/<product_id>/<digest16>.oci-archive.tar
  raw/<product_id>/<file>
  raw/gpg-keys/<product_id>.asc   the vendor key for each RPM entry, from the lock's gpg_key
  ocp/<product_id>/...       S4's archive (Call 2)
  vetting/<sha256>.json      one record per file or image, as approved
  proofs/dnf-read-<product_id>.txt, proofs/closure-<image>-<digest16>.txt
```

*Changed at pre-flight (2026-11-29): the lock has no `product_id` field. Every `<product_id>` in this layout, in the steps and in the Interfaces is the lock entry's `catalog` id, and `<image>` in `proofs/closure-…` is the baseline image's `catalog` id. `bundle-manifest.json` records `catalog` and, for images, `store.name`. `entries[].files[].bundle_path` is the authority for where a file is.*

The name is `<target>-<yyyy.mm>-<n>`, in UTC. `n` starts at 1 each month. It is one more than the highest `n` in the build records for that target and month. Build records live on the `builds` branch of `release`, one file per bundle, so a deleted folder never frees its name.

*Changed at pre-flight (2026-11-29): a failed build leaves `<name>.partial/` and pushes no record, so the next build would pick the same `n`. So `n` is one more than the highest `n` in the build records **and** in the folder names on disk, `.partial` included. A name parses in full, so `target-ab` never counts for `target-a`.*

### The steps

1. **Guards.** The job refuses to start from :45 to :59, and from 01:40 to 02:20 UTC (`BUSY_WINDOW`). Vetting shares vet-git01's memory then. It also needs `BUNDLE_MIN_FREE_MB` of free memory (`NO_MEMORY`). And it needs the lock's total size plus 10 GiB free on `/var/lib/sc-bundles` (`NO_DISK`).

*Changed at pre-flight (2026-11-29): the window rule also refuses a start within the 30 minutes before a window, because a 15 to 30 minute build started at `:16` would run into `:45`. So a start is allowed only from `:00` to `:14` (not `01:10` to `01:14`, nor `02:00` to `02:14`). Also, `BUNDLE_MIN_FREE_MB`, the bundle root and the endpoints are not job variables. Endpoints, user, CA and project paths come from `bot.json` on `release` main, and the bundle settings (`root`, `min_free_mb`) from its `bundle` block. Only secrets come from the environment.*
2. **The lock.** It reads `lockfiles/<target>.resolved.yaml` at `LOCK_COMMIT`. That commit must be on `manifests` `main` (`NOT_MERGED`). It runs S8's `check_lock --mode build` against the approved index. Any finding fails the build.
3. **Fetch and check.** Each file comes from `approved-raw` by its `store.path`. The job hashes the bytes as they stream, and checks sha256 and size against the lock (`LOCK_STORE_MISMATCH`). Each image is copied with `skopeo copy --preserve-digests` by digest from `approved-docker`. The job then checks that the archive's manifest digest equals the lock's.
4. **Repos.** For each RPM entry, the files go into `repos/<product_id>/Packages/`. Then `createrepo_c` runs. The vendor `updateinfo` from the lock is filtered (below) and added with `modifyrepo_c --mdtype=updateinfo`. A `modules` file, if the lock has one, is added unchanged with `--mdtype=modules`. EL10 has no modules, so today none is. The entry's vendor key is fetched from the lock's `gpg_key.store` (`repo` is `approved-raw`, then `path`), checked by `gpg_key.sha256`, and written to `raw/gpg-keys/<product_id>.asc`. The import and the dnf pilot read it there.
5. **Vetting records.** For each file and image, its approved record comes from `approved-raw` at the lock's `record` path (`records/sha256/<hex>/<drop>.<path-hash>.json`, G4), to `vetting/<sha256>.json`. The job checks that the record's `subject.sha256` matches. Its `verdict` must be `passed`, or `not-checkable` with an `approval` block, the same rule P1-F5-S1 promotes by.

*Changed at pre-flight (2026-11-29): the records are not only for files and images. Metadata rows and `ocp.archives` rows carry a `record` too, so every lock row with a `record` is copied. The `not-checkable` case needs the record's `decision.result` to be `approval`, as in F5-S1's `promotable`. The job also checks the stored record's sha256 against the approved index's `record.sha256`.*
6. **OpenShift.** It calls S4's builder for each `ocp` lock entry, into `ocp/<product_id>/` (Call 2).
7. **Proofs.** Described below. A failed proof fails the build.
8. **Manifests.** It writes `bundle-manifest.json`, validates it, and renders `BUNDLE.md` and `BUNDLE.html`. Then it writes `BUNDLE-MANIFEST` over every file, sorted by path, and runs `sha256sum -c BUNDLE-MANIFEST` in the folder.
9. **Publish.** The build runs in `<name>.partial/`. Only at the end is it renamed to `<name>/`, so a half-built bundle is never mistaken for a whole one. Then it pushes the build record.

### Filtering `updateinfo`

The vendor's `updateinfo` lists advisories for packages the bundle may not carry. A target's `dnf updateinfo` must not name packages it can't get. So, for each advisory:
- keep it only if its type is in the channel's `errata` list (all types when the entry has no `errata` key);
- keep only the `pkglist` packages whose file name is in `Packages/`;
- drop the advisory if no package is left.

References, severity and dates stay as the vendor wrote them. The demo pair proves it: ALSA-2026:100744 (Critical) stays, naming `nginx-2:1.26.3-16.el10_3.3.alma.1`.

### The proofs

**dnf reads the repo (AC4).** For each repo, in the job's AlmaLinux 10.3 container:
`dnf --setopt=reposdir=/dev/null --repofrompath=b,file://<bundle>/repos/<pid> --repo=b makecache`, then `dnf repoquery --repo=b -a`. The package count must equal the files in `Packages/`. Then `dnf updateinfo list --repo=b` must list each kept advisory.

**Dependency closure.** This uses #46's method (`catalog/sizing/run.sh` and `measure.py`):
- Take the RPM database out of each bootc baseline image in the bundle. The job reads `usr/lib/sysimage/rpm/` from the image's layers, honouring whiteouts, into an empty root.
- Run `dnf download --resolve --url` with `--installroot` set to that root. Name every package in the bundle. Enable only the bundle's repos, with `--setopt=reposdir=/dev/null`. Set `--releasever` from the root (`measure.baseline_releasever`).
- It passes when dnf exits 0 and every URL printed is a `file://` path inside the bundle. Anything else is `CLOSURE_FAILED`, with dnf's own message.

The output goes to `proofs/`, so the import station and a reader see it too.

*Changed at pre-flight (2026-11-29): the lock does not mark a baseline. A baseline is a bundle image whose config has the label `containers.bootc` = `1`. An image without it (for example `gitlab-runner-image`, which has no rpmdb) is not a baseline. A bundle with RPMs and no baseline fails `CLOSURE_FAILED`, so the proof can never pass with nothing checked. The closure takes `--releasever` as a parameter, read from the root's `almalinux-release`.*

### `bundle-manifest.json`

It follows wd2l's pattern at `3afda90`. The JSON is the authority; the Markdown and HTML are generated from it. Its schema, `bundle-manifest.schema.json`, sits in `lab/seed/release/schema/`. Fields:
- `schema_version`; `bundle` (name, target, created, built by pipeline URL);
- `source` (manifests `LOCK_COMMIT`, lock sha256, catalog and index commits from the lock header);
- `entries`: per lock entry, product ID, mode, version, state, and its files with `bundle_path`, sha256, size and record path; *(Changed at pre-flight (2026-11-29): the entry's id is `catalog`, not a product ID. `version` is the entry's `pinned` value, or null for a channel entry. An image file also records `store_name`.)*
- `proofs`: each proof, its result and its file;
- `tools` (createrepo_c, dnf, skopeo versions);
- `totals` (files, bytes).

The import station can map every lock item to its bundle path from `entries[].files[].bundle_path`.

### Where the bundle is written (Call 1)

`/var/lib/sc-bundles/` on vet-git01, the name G6 assumed (`bundle_staging_dir`). The `release` runner mounts it into `build-bundle` only, read-write. Only S3's `media-write` runner also mounts it, read-only.

*Changed at pre-flight (2026-11-29): a volume and a memory cap are per runner, and the `release` runner keeps `volumes = []` and 512 MB. So `build-bundle` runs on its own locked runner, `vet-git01-bundle` (tag `bundle`), which has the one read-write mount `/var/lib/sc-bundles:/bundles:rw,z` and its own memory cap. The shared label `z` lets S3 mount it `:ro,z` as well. The `release` runner is not changed.*

That host has a 100 GB disk. Target A's bundle is about 9 GB today (see Cost).

### How a build starts (Call 3)

After the owner merges the bot's MR, `manifests`' `main` pipeline shows a manual job `build-bundle: <target>`. Only maintainers can run a manual job on a protected branch. It triggers `release` `main` with `BUNDLE_TARGET` and `LOCK_COMMIT`. A person can also click "Run pipeline" on `release` and set them by hand.

## Interfaces

**Offers:**
- `/var/lib/sc-bundles/<target>-<yyyy.mm>-<n>/` on vet-git01, laid out as above. P1-F6-S3 copies it to media 2 and runs `sha256sum -c BUNDLE-MANIFEST` (G6).
- `BUNDLE-MANIFEST` in `sha256sum` format, two spaces, paths relative to the bundle root. It lists every file but itself.
- `bundle-manifest.json` (`schema_version: 1`). P1-F7-S2 checks each lock item is present through `entries[].files[].bundle_path` (G6).
- `images/<product_id>/<digest16>.oci-archive.tar`, one per platform image. P1-F7-S1 and S2 load them with `skopeo copy oci-archive:` (G6).
- `raw/gpg-keys/<product_id>.asc`, one per RPM entry. P1-F7-S2's closure check and P1-F8-S1's repo setup read it (G6, G7).
- Build record `builds/<name>.json` on `release` branch `builds`: `bundle`, `target`, `state: sealed`, `manifest_sha256` (of `BUNDLE-MANIFEST`), lock commit, total bytes, pipeline URL, created. P1-F6-S3 checks it (G6).
- Codes: `BUSY_WINDOW`, `NO_MEMORY`, `NO_DISK`, `NOT_MERGED`, `LOCK_STORE_MISMATCH`, `RECORD_MISMATCH`, `CLOSURE_FAILED`, `REPO_UNREADABLE`, `OCP_BUILDER_FAILED`. *(Changed at pre-flight (2026-11-29): `MODULES_UNSUPPORTED` is dropped. Nothing raises it: modules are copied unchanged. The codes live in `bin/build_errors.py` as `BuildError(code, msg)`.)*

**Assumes:**
- **G5 (P1-F1-S8).** The lock format, `lockfile.load`, `check_lock.check(..., mode="build")`, the `release` project, runner and image. Each RPM entry carries `gpg_key` (`sha256`, and `store` with `repo` and `path`) in `approved-raw`. *(Changed at the gate, 2026-11-29: S8 put the path under `store`, like every other lock item. Joe agreed.)*
- **G4 (P1-F5-S1).** Store and record paths as its spec offers, and as S8's lock carries them. The `bundle` Nexus user can read both approved repos.
- **G6 (P1-F6-S4),** as its spec offers: `ocp_archive.build(lock_entry, catalog_entry, approved, work, tools) -> dict`, returning `product`, `archives`, `images` and `catalog_digest`. It writes `ocp/<product>/mirror_00000N.tar`, `isc.yaml` and `images.txt` into the work folder. G6 puts it in `bin/` of the seed that holds this build (`release` here). Until it exists, see Call 2.
- **G6 (P1-F6-S3).** S3 mounts `/var/lib/sc-bundles` read-only on its own `media-write` runner. It reads the build record and checks `state: sealed` and `manifest_sha256`.
- **#46.** Its rpmdb baseline (both bootc builds) stands for the target's installed set. G7's pilots (P1-F8) prove it on real hosts.

## Acceptance criteria

1. **Name.** The bundle is `target-a-<yyyy.mm>-<n>`. A unit test shows `n` counts from the build records and never reuses one.
2. **Layout.** It holds every item of AC2 of the story. A test checks the tree for a fixture lock with one entry of each kind.
3. **Only the lock.** Every file in the bundle (outside `proofs/` and the manifests) is in the lock, and every lock item is in the bundle. A test asserts a catalog entry absent from the manifest (`grype`) is not in the bundle.
4. **Lock and store disagree.** A fixture where one file's bytes differ from the lock's sha256 fails the build with `LOCK_STORE_MISMATCH`, and leaves only a `.partial` folder.
5. **updateinfo.** A test keeps ALSA-2026:100744 with only the packages present, and drops an advisory whose packages are all absent.
6. **dnf reads it (AC4).** Live: each repo passes the `dnf --repofrompath` read, and the counts match.
7. **Closure.** Live: `dnf download --resolve --url` on both bootc rpmdbs, with only the bundle's repos, prints only `file://` URLs. A unit test shows a missing dependency fails `CLOSURE_FAILED`.
8. **Self-check.** Live: `sha256sum -c BUNDLE-MANIFEST` passes in the folder. `bundle-manifest.json` passes its schema.
9. **Screenshots and vault:** as the story's AC5 and AC6.

## The live proof

1. Deploy by seed MR (plan Task 11): the image change, the runner mount, the `build-bundle` job, then the `manifests` trigger.
2. On the latest merged target A lock, click `build-bundle: target-a`. **Screenshot 1:** the downstream `release` pipeline with its job log tail (proofs passed, total size).
3. On vet-git01, run `sha256sum -c BUNDLE-MANIFEST | tail -3` and `du -sh`. Record the output.
4. Open `BUNDLE.html`. **Screenshot 2:** its summary and the closure proof.
5. Run a second build in the same month. It is named `-2`. Delete it by the written step.

## Cost in the lab

- **Disk:** about 9 GB per target A bundle. About 4.3 GB is the RPMs, the 586 MB runner helper images, two bootc builds (1.24 GB), the runner image and the collection. S4's OpenShift archive adds about 4.8 GiB (its measured size). Task 1 measures it. Plus about 300 MB of rpmdb roots while the proof runs. The `release-tools` image grows by about 60 MB.
- **Memory:** the job is capped at 1,024 MB. *(Changed at pre-flight (2026-11-29): this is the `vet-git01-bundle` runner's cap, `bundle_runner_memory_mb`.)* `createrepo_c` and dnf on about 1,500 packages stay under that. Task 1 measures it.
- **Time:** about 15 to 30 minutes. The download from vet-store01 is the largest share. Task 1 measures it.
- **Nexus:** reads only. About 9 GB per build.

## Risks

- **An image can't keep its digest in an OCI archive.** A Docker v2 schema 2 manifest is converted, which changes the digest. `--preserve-digests` then fails the copy. Task 1 checks the media types of target A's images. If one is Docker v2, that image goes to `<digest16>.dir.tar` (a tar of skopeo's `dir:` copy), which keeps its digest. The import must accept both; G6 is told.
- **vet-git01's disk fills.** The disk guard refuses a build that won't fit. Old bundles wait for a person to prune them.
- **Memory with vetting.** The time guard keeps the build out of the vetting window. The memory guard catches the rest.
- **The bootc rpmdb isn't the pilot's installed set.** A package-mode pilot (P1-F0-S3) has a different base. P1-F8-S1 proves on the real host. If it fails there, the baseline grows a pilot rpmdb.
- **S4 isn't ready.** See Call 2.

## Calls for Joe

1. **Where the bundle is written.**
   - (a) `/var/lib/sc-bundles/` on vet-git01, written only through the `release` runner's mount.
   - (b) A new Nexus raw repo on vet-store01 (200 GB data disk), written by a new `sc-bundle-write` role.
   - (c) GitLab job artifacts.
   - **Recommend (a).** It's the simplest, and S3 copies it with plain tools. (b) uses Nexus disk and a new write role. (c) doubles the disk and needs a 5 GB artifact limit.
   - If (b), S3 downloads from Nexus. If the media can only attach to vet-store01, choose (b).
2. **`ocp/` before P1-F6-S4 exists.**
   - (a) Build S4 first. S2's live proof waits for it.
   - (b) Ship S2 with `ocp/DEFERRED` and `complete: false` in the JSON. The import refuses an incomplete bundle unless told.
   - **Recommend (a).** P1-F7-S2's AC1 imports the whole bundle, and a part bundle invites a hand step. S2's code and tests use a fake builder either way. If (b), the first bundle is a dry run, and S3 should refuse it.
3. **How a build starts.**
   - (a) A manual job on `manifests` `main` after the lock merges.
   - (b) Automatic on every lock merge.
   - (c) Only by "Run pipeline" on `release`.
   - **Recommend (a).** P.16 says release when the team is ready, and each build costs about 9 GB. One click on the merged MR is an easy path. If (b), the build also prunes old bundles, which is a delete Joe must approve.

## Claude's calls

- **One archive per platform image**, as the AC says. The two bootc builds share 43 of 65 layers, so one shared layout would save a few hundred MB. But it changes the import, and the media has room.
- **The lock is copied byte for byte** to `resolved.yaml`. A reader can then compare it with `manifests` by hash.
- **`modules` is copied unchanged when present,** and a test covers it. EL10 ships none, so filtering it would be dead code.
- **The build hashes bytes itself.** Nexus's stored checksum isn't proof of what was downloaded.
- **`.partial` then rename.** A half bundle must never look whole.
- **The build record is on a `builds` branch of `release`,** pushed by a `release-bot` project token. Then a deleted folder never frees its name, and S3 has one place to add to.
- **The closure proof names packages, not NEVRAs,** as #46 does. A target installs the newest build of each, and naming both builds of one package would conflict.
- **`python3-jsonschema` from AlmaLinux AppStream** validates the JSON. Task 1 confirms the package exists for 10.3. If not, a short hand-written check covers the required fields.
