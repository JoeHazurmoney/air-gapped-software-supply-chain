# P1-F7-S2: import station (design)

- **Story:** P1-F7-S2, import station. Vault: [P1-F7 Target import and serve](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F7%20Target%20import%20and%20serve.md), section P1-F7-S2.
- **Issue:** [#159](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/159)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Pre-flight (2026-11-30):** the build checked this spec against the merged code of its neighbours before it began. It found wrong names and a few wrong rules. Those are fixed in place, and each fix has a note. Section 3 also records one order the build changed on purpose, and section 6 one limit. The text now says what was built. The live proof ran on 2026-11-30: run 2 imported `target-a-2026.11-3` at 06:13 UTC. The "Live proof" section holds the result.
- **Builds on:** P1-F7-S1 (target A's store; `docs/superpowers/specs/2026-11-27-p1-f7-s1-target-store-design.md`), P1-F6-S3 (the bundle on m2; `docs/superpowers/specs/2026-11-27-p1-f6-s3-write-to-media-design.md`), P1-F6-S2 (G5, the bundle format), P1-F0-S5 (G1, the media). Pattern: wd2l's `packaging/release/verify_release.py` at `3afda90`.

## Goal and why

Check every file of a bundle on the media before anything loads, then load it into target A's store, all or nothing. The story's words: "a bad transfer changes nothing."

Why it matters:
- The media crossed a gap by hand. Only a full check on the target proves what arrived is what was built.
- A half-loaded bundle is worse than none. Pilots could patch from a mix of old and new.
- **Dependency closure.** A missing dependency in an air-gapped target bit Joe in production. So the import also proves the served repos install, before pilots can see them.

## In and out

**In:**
- `import-bundle` on tgta-import01: a short host wrapper that mounts the media read-only, runs the import in a pinned container, logs the record and unmounts.
- `import_bundle.py` in a new `import-tools` image: find, verify, load, check closure, commit, or roll back.
- The load: repos and raw files into `raw-hosted`, images into `docker-hosted` by digest, the OpenShift archive stored as raw files.
- The stable alias switch (P1-F7-S1's Caddy include).
- The journal record with the fixed tag `sc-import`.
- The negative test with one altered file.

**Out:**
- Disk-to-mirror of the OpenShift archive (P1-F8-S5, G7).
- Patching pilots (P1-F8, G7).
- Signatures and sequence checks (Phase 2, P2-F6). SIEM forwarding (Phase 2).
- Pruning old bundles (Phase 3).

**Anti-goals:**
- Nothing is written to the store before every check passes.
- No file is loaded that `BUNDLE-MANIFEST` doesn't list, and no listed file is skipped.
- Nothing is ever deleted that this run didn't add. A rollback deletes only its own components and tags.
- The media is never mounted read-write on the target.

## Design

```mermaid
flowchart TB
  M[("m2 at /media/transfer<br/>mounted read-only")]
  subgraph IMP["tgta-import01"]
    W["/var/usrlocal/sbin/import-bundle<br/>(host wrapper)"]
    C["import-tools container<br/>import_bundle.py"]
    S[("/var/lib/sc-import<br/>runs/, imported/")]
    J["journald<br/>tag sc-import"]
    N["Nexus: raw-hosted, docker-hosted"]
    A["/etc/caddy-nexus/alias.caddy"]
    K["closure container<br/>AlmaLinux 10.3 base, dnf<br/>solves against each bootc image in the bundle"]
  end
  M --> W --> C
  C -->|"1. verify (no writes)"| M
  C -->|"2. load (tracked)"| N
  C -->|"3. asks for closure"| W
  W -->|"runs it"| K
  K -->|"reads the bundle's own paths"| N
  C -->|"4. commit: tags, alias"| A
  C --> S
  W -->|"record"| J
```

```mermaid
stateDiagram-v2
  [*] --> Verify
  Verify --> Refused: any check fails
  Verify --> AlreadyImported: same name and hash
  Verify --> Load
  Load --> Rollback: any error
  Load --> Closure
  Closure --> Rollback: a package can't install
  Closure --> Commit
  Commit --> Rollback: tag or alias fails
  Commit --> Imported
  Rollback --> Failed
  Refused --> [*]
  AlreadyImported --> [*]
  Failed --> [*]
  Imported --> [*]
```

### 1. The operator's steps

1. G1's `Move-TransferMedia.ps1 -Media m2 -To tgta-import01` (from P1-F6-S3's last log line).
2. `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. The full path is needed. Sudo's `secure_path` leaves out that folder, so the short name does not work.

*Changed at the live gate (2026-11-30): the wrapper was at `/usr/local/sbin`, but the bootc image's `/usr` is read-only, so the install failed. It now lives in `/var/usrlocal/sbin`, bootc's writable place for local additions (ruling F7S2-wrapper-path). No sudoers change was made. A follow-up will bake the command into the target image, so the short name works later.*
3. Read the exit status and the JSON record of section 9. `result` says `imported`, `already-imported`, `refused` or `failed`, and `code` says why. In this spec, `REFUSED <code>` is short for `result` `refused` with that `code`. A new alias adds one more line after it, `import-bundle: caddy serves the new alias.` Also look for a `COMMIT_FAILED` line after the record. `imported` followed by `COMMIT_FAILED` means the alias check failed, so see "When the commit fails" in the station's README. The command exits 0 for `imported` and `already-imported`. It exits 1 for any other failure, including `COMMIT_FAILED`. It exits 2 if you did not run it as root or used it wrongly.

The wrapper finds the only bundle on the media, so the operator types no name.

### 2. The host wrapper

`import-bundle` is a short Bash script at `/var/usrlocal/sbin/import-bundle`. The bootc image's `/usr` is read-only, and `/var/usrlocal` is the writable place for local additions. It runs as root and:
- takes a lock, so two imports never share the state folder, the alias file or the media;
- starts G1's read-only `run-media-transfer.mount` (label `SC-M2`, mounted at `/media/transfer`, `ro,nodev,nosuid,noexec`), then checks `findmnt` shows it read-only. The unit is named for the real path, `/run/media/transfer`, because `/media` is a link to `run/media` on these hosts;
- runs `podman run --rm --pull never --network host --memory 700m`. It binds the media read-only at `/media`, `/var/lib/sc-import` at `/state`, a scratch folder at `/scratch`, the lab CA at `/ca`, and the alias file at `/alias/alias.caddy`. The `import` password is a podman secret. The alias file is written in place, and the old copy, `alias.caddy.prev`, is kept in `/state`;
- reads the container's output line by line. When the container prints `CLOSURE <bundle>`, the wrapper runs the closure container (section 5), because the import container has no podman. The answer comes back as a file in `/state`;
- passes the last line, the result, to `logger -t sc-import --`;
- restarts `caddy-nexus` if the result says the alias changed. It waits for caddy to answer, then checks that each repo serves the bundle's `repomd.xml` (section 6);
- unmounts the media, so G1 can move it back.

**Two containers run at once,** the import and the closure check, and both use `/ca` and `/scratch`. SELinux labels are the catch. A private label (`:Z`) given to a folder by a second container takes it away from the first. So the import container binds them `:Z`, and the closure container binds the CA `:ro,z` and the scratch folder `:z`, the shared label. The closure container starts while the import container still needs both folders. The cost is that those two folders carry the shared label, which other containers on the host could read. Nothing else runs on that host.

The images are pinned by digest. The import tools image is `import-tools:inputs-5d1f184ecb8c`, with its digest in the `import_tools` entry of `lab/inventory/group_vars/all.yml`. It is built from `lab/import-station/`.

Python is not used on the host. bootc hosts can't add `python3-pyyaml`, and the rule is that project code runs in a pinned container.

### 3. Verify (no writes)

In this order. The first failure stops the run with `REFUSED <code>`.

*Changed at build (2026-11-30): `verify` reads `BUNDLE-MANIFEST` and checks its paths, then walks the tree, and only then runs `sha256sum`. The table below keeps the spec's order. Walking first is on purpose: a named pipe on the media would hang `sha256sum`, and a link would be followed. The only effect is on a bundle with two faults, such as an extra file and a changed byte. That bundle is now refused as `EXTRA_FILE`, not `HASH_MISMATCH`.*

| Check | Code |
|---|---|
| `MEDIA-ID` says `m2`; no entry ends in `.partial`; exactly one folder under `/media` matches `target-a-<yyyy.mm>-<n>` | `NO_BUNDLE`, `MANY_BUNDLES` |
| `sha256sum --check --strict --quiet BUNDLE-MANIFEST` in the bundle folder exits 0 (AC1, as written) | `HASH_MISMATCH` |
| Manifest paths are safe: relative, no `..`, no control characters, no duplicates. Also: `bundle-manifest.json` names this bundle and holds the hash of `resolved.yaml`. Every repo has its key. The lock has no duplicate `(catalog, ref)`. No image archive is unnamed by the lock | `BAD_MANIFEST` |
| The tree holds exactly the listed files plus `BUNDLE-MANIFEST`; no symlinks, devices or extra files | `EXTRA_FILE`, `NOT_A_FILE` |
| Every file in `bundle-manifest.json` `entries[].files[]` is in the manifest, at its `bundle_path`, with the same SHA-256 (AC1) | `LOCK_FILE_MISSING` |
| Every image digest in `resolved.yaml` has an archive under `images/<catalog>/` whose manifest digest matches | `IMAGE_MISSING` |
| Not imported before: same name and same hash gives `already-imported`; same name, other hash is refused | `NAME_REUSED` |
| The store answers, the `import` login works, the blob store has room for the bundle plus 10%, and the scratch folder has room for the largest `.dir.tar` image plus 10% | `STORE_DOWN`, `NO_SPACE` |

*Changed at pre-flight (2026-11-29): this spec first wrote `<product_id>` and `<product>` in the bundle layout. The lock has no product id. Every one of them is now `<catalog>`, the lock entry's `catalog` id. That covers `images/<catalog>/` and `raw/gpg-keys/<catalog>.asc` here, and `ocp/<catalog>/` in the load table below.*

**Duplicates.** The import tags each image as `<catalog>:<ref>`. Two images with the same `(catalog, ref)` would land on one tag, so a duplicate is refused as `BAD_MANIFEST`, even if the two differ by platform. Phase 1 builds `linux/amd64` only, so no real lock has one. A multi-platform entry can't be imported until the tag scheme changes. That is issue [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164).

The `sha256sum` run reads every byte once. The load reads them again. Each upload is hashed as it streams, and must match the manifest, so a change between check and load is caught.

### 4. Load (tracked)

Every write is appended to `/state/runs/<bundle>-<stamp>.json` before it is made, so a rollback knows exactly what to undo.

| Bundle path | Store place |
|---|---|
| `repos/<repo>/**` | `raw-hosted` `/repos/<bundle>/<repo>/**` |
| `raw/**` | `raw-hosted` `/raw/<bundle>/**` |
| `ocp/<catalog>/**` | `raw-hosted` `/ocp/<bundle>/<catalog>/**` (for P1-F8-S5) |
| `resolved.yaml`, `vetting/**`, `BUNDLE-MANIFEST` | `raw-hosted` `/bundles/<bundle>/...` |
| `images/<catalog>/<digest16>.oci-archive.tar`, or `<digest16>.dir.tar` for a Docker v2 image | `docker-hosted`, staged as `<repo>:import-<bundle>-<n>` with `skopeo copy --preserve-digests` from `oci-archive:`, or from `dir:` after untarring the `.dir.tar`. The untar needs scratch space, so verify checks it (section 3) |

*Changed at pre-flight (2026-11-29): `ocp/<catalog>/**` loads as raw files, and nothing here reads inside the tar. Do not look for the lock's `ocp.archives` sha256 values in the bundle. Those are the DMZ's tars, and the bundle holds the re-mirrored tars, which `bundle-manifest.json` lists with their own hashes (P1-F6-S4).*

- After the raw uploads, one listing of the bundle's paths reads back each asset's `sha256` from Nexus. Each must equal the manifest. That proves what the store holds, not just what was sent.
- After each image, `skopeo inspect --raw` by digest must hash to the digest in `resolved.yaml`.
- Keeping the bundle's own record in `/bundles/<bundle>/` means the store says what it was loaded from.

### 5. Closure (before pilots can see it)

- The wrapper starts a container from the pinned AlmaLinux 10.3 base image, the plain one, and runs `closure_check.py` in it. The script comes from the import-tools image, mounted read-only with `--mount type=image,...,rw=false`. This podman has no `ro` option for an image mount. The whole image appears at `/opt/import`, so the script is at `/opt/import/opt/import/bin/closure_check.py`. The container itself stays the plain base, so a package that only the tools image has can't hide a missing dependency. The container's own rpm database is not used for the solve (below).
- The script uses only the standard library, because the base has no PyYAML. It also imports `layers.py` and `oci.py`, which sit beside it. They are byte-for-byte copies of the release build's readers in `lab/seed/release/bin`, and a test fails if a copy differs. It prints one JSON line, `{"ok": ..., "problems": [...]}`, and the wrapper hands it to the import container as `/state/closure.reply`.
- The repos are the bundle's own paths in the store, `/repository/raw-hosted/repos/<bundle>/<repo>/`, over TLS with the lab CA. They are not the alias. Pilots can't see them yet. Reading them through Nexus also proves the store serves what it holds.
- GPG checks stay on. The key is only `raw/gpg-keys/<catalog>.asc` from the bundle (G5 carries one per RPM entry). There is **no fallback** to the base image's own AlmaLinux key. A repo with no key is `BAD_MANIFEST` at verify, before anything loads.
- Every other repo is off (`reposdir=/dev/null`). The solver options follow `proofs.closure` in `lab/seed/release/bin/proofs.py` (`--installroot`, `--releasever`, `module_hotfixes=1` and `dnf download --resolve --url`), so the target reads a bundle the way the release build did.
- One `dnf download --resolve --url` names every package in the bundle's repos. It resolves them against a baseline and downloads nothing. The baseline is each bootc image in the bundle: an OCI archive under `images/<catalog>/` whose config has the label `containers.bootc` set to `1`. The script unpacks the rpm database (`usr/lib/sysimage/rpm`) from each image's layers into a fresh folder in the scratch space, with the same reader the release build uses. It then runs dnf with `--installroot` on that folder and `--releasever` read from it, and removes the folder. Every baseline must pass. A problem names the baseline it came from, as `[<catalog>-<16 hex>]`. A bundle with no bootc image is `NOT_CLOSED`. The script also checks that every URL dnf would fetch is inside this bundle's folder in the store.
- Any resolve failure is `NOT_CLOSED`, and the problem keeps the end of dnf's message, where the missing capability is named. The run rolls back.
- **GPG on the repo does not check package signatures here.** With `--url`, dnf downloads nothing, so it reads the repo's metadata and checks the dependencies. It checks no signature on the metadata, because `repo_gpgcheck` is not set, and none on each RPM. The package signature check happens at install, on the pilot (P1-F8-S1).
- The bootc images in the bundle are the baseline, because the pilots are bootc hosts built from them. P1-F8-S1 (G7) still proves the install on the real pilot, where the signatures are checked too.

*Changed at the live gate (2026-11-30): the first build solved against the closure container's own rpm database, and wrote that the release build used no `--installroot`. Both were wrong. The release build does use one, on each bootc image's database (`close_over` in `build_bundle.py`). The real import failed with `nothing provides libonig.so.5()(64bit) needed by jq`, because only the bootc image ships oniguruma. The check now solves against each bootc image in the bundle, as the release build does (ruling F7S2-closure-baseline). Joe's Call 1 stays: closure is a gate.*

*Changed at build (2026-11-30): the first design had two resolves, `upgrade` for every update and `install` for each pinned RPM. The build runs the one resolve above, over every package the repos hold. That is a different test from the old `upgrade` check. The baseline is now the installed set of each bootc image, so a clash with it is caught here. The real gap is a clash between two new packages. Each package is solved on its own, so two that conflict with each other can still pass, and the pilot shows it at install.*

### 6. Commit

1. Read each final tag's current digest (for an undo), then point the tags at the new digests. The repo is the lock entry's `catalog`, and the tag is each image's `ref`, for example `gitlab-runner-image:v19.6.1`. Each catalog's newest version is also tagged `<catalog>:stable`, for example `almalinux-bootc-10.3:stable`. Newest means the highest version by natural order, so `v1.10.0` is above `v1.9.0`, and a tie takes the last row of the lock. The staging tags are deleted. A tag that is already on its digest is left alone.
2. Write `alias.caddy` in place: one `uri replace` per repo that has a `repodata/repomd.xml`, from `/repository/raw-hosted/repos/current/<repo>/` to `/repository/raw-hosted/repos/<bundle>/<repo>/`. The old text goes to `/state/alias.caddy.prev` first. The file is never renamed or replaced, because caddy binds that one file, and a new inode would leave caddy reading the old one.
3. Write `/state/alias-check.txt` (each repo and the SHA-256 of its `repomd.xml`), then `/state/imported/<bundle>.json`.
4. The wrapper then runs `restorecon` on the alias file, restarts `caddy-nexus`, waits for it, and fetches each repo's `repomd.xml` through the alias. Each must match the manifest.

**If that last check fails** (a bad alias often stops caddy from starting), the wrapper restores only the alias, from `.prev`, restarts caddy and logs `COMMIT_FAILED`. It does not undo the tags, the raw files or the `imported` marker. A second run then says `already-imported`, so the operator must clean up by hand. If the restore itself fails, the log line says `ALIAS NOT RESTORED` and the alias file needs a hand fix. A full rollback is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).

A `COMMIT_FAILED` from inside the import container (a tag or the alias write fails) is different. That one does a full rollback (section 7).

### 7. Rollback

- Delete the raw components and staging tags this run's journal lists, by component id, never by digest. A digest may be shared with an older bundle's tag.
- Put moved tags back on their old digests, and delete a tag the commit made. A tag someone else moved since is left alone.
- Restore the old `alias.caddy` in place, if the journal says the commit began to write it.
- Then take a snapshot (section 8) and compare it with the one taken before the run. A difference is `ROLLBACK_INCOMPLETE`, and the record says so loudly.

### 8. "Unchanged", made testable

`store_snapshot()` lists every component in both repositories (path or tag, with SHA-256 or digest), plus the bytes of `alias.caddy`. It is taken before any write. AC5 compares it before and after a refused import.

### 9. The record

One JSON line, tag `sc-import`, read with `journalctl -t sc-import`:

```json
{"event": "import", "bundle": "target-a-2026.12-1", "manifest_sha256": "<64 hex>",
 "result": "imported", "code": null, "path": "", "message": "", "counts": {"files": 812,
 "repos": 3, "rpms": 640, "images": 4, "raw": 3, "ocp": 1}, "closure": "passed",
 "alias_changed": true, "started": "...", "finished": "...", "host": "tgta-import01"}
```

`result` is one of `imported`, `refused`, `failed` or `already-imported`. `path` is the first bad file, cleaned and cut to 200 characters, and `message` says why. `closure` is `passed`, `failed` or `skipped`. `alias_changed` tells the wrapper to restart caddy. If a rollback could not finish, `code` is `ROLLBACK_INCOMPLETE` and `cause` holds the code that started it. The wrapper logs the last line of the container's output as it is.

## Interfaces

**Offers (to G7 and later):**
- Served repos: `https://10.77.0.140/repository/raw-hosted/repos/current/<repo>/` (alias) and `/repos/<bundle>/<repo>/` (fixed). `<repo>` is the bundle's folder name under `repos/` (G5).
- Images: `10.77.0.140:5000/<catalog>:<ref>`, `<catalog>:stable` and `@sha256:<digest>`, from `resolved.yaml`. `stable` moves only after a good import, so P1-F8-S3's bootc pilot can follow it.
- OpenShift: `https://10.77.0.140/repository/raw-hosted/ocp/<bundle>/<catalog>/` with `mirror_000001.tar`, `isc.yaml`, `images.txt` (P1-F6-S4). For P1-F8-S5.
- Raw files: `/raw/<bundle>/...`. The bundle's record: `/bundles/<bundle>/`.
- The journal tag `sc-import` and the record above. The state files `/var/lib/sc-import/imported/<bundle>.json`.
- `import-bundle [--source <dir>]`, at `/var/usrlocal/sbin/import-bundle`. `--source` is for the checks' test bundle only. It mounts nothing and binds the folder read-only.

**Assumes:**
- **G5 (P1-F6-S2):** the layout in S2's AC2; `BUNDLE-MANIFEST` in `sha256sum` format; `bundle-manifest.json` giving each lock item's `bundle_path` and SHA-256. `resolved.yaml` giving each image's `catalog`, `ref` and `digest`. Image archives at `images/<catalog>/<digest16>.oci-archive.tar`, or `.dir.tar` for a Docker v2 image (G5's risk note). Vendor GPG keys at `raw/gpg-keys/<catalog>.asc`, one per RPM entry. The import reads no other key.
- **G1 (P1-F0-S5), as its plan offers:** XFS label `SC-M2` (`transfer_media_label`), one bundle per trip, attached to tgta-import01 by `Move-TransferMedia.ps1`. Its reader unit `run-media-transfer.mount` is installed but not enabled; the import starts and stops it.
- **P1-F6-S3 (G6):** no `.partial` folder on a finished write; only `MEDIA-ID` (saying `m2`) beside the bundle. A `.partial` folder is an unfinished write, and the import refuses it as `NO_BUNDLE`.
- **P1-F7-S1 (G6):** the store, the `import` account and its password file, `/etc/caddy-nexus/alias.caddy`, and registry port 5000.
- **P1-F6-S4 (G6):** the `ocp/<catalog>/` files.

## Acceptance criteria

1. `import-bundle` runs `sha256sum -c BUNDLE-MANIFEST` on the media and checks every file in `bundle-manifest.json` is present, before any write. (Story AC1.)
2. Any failure leaves the store unchanged: the snapshot before and after are equal. Unit tests fail each of the load, closure and commit steps with a fake store. (Story AC2.)
3. **Live:** a real bundle loads repos at `/repos/<bundle>/<repo>/` with the `current` alias, images by digest, raw files, and the OpenShift archive. Each asset's stored SHA-256 matches the manifest. (Story AC3.)
4. **Live:** one `sc-import` journal line per run, with bundle, manifest hash, result and counts. (Story AC4.)
5. **Live negative test:** a test bundle with one byte changed is `REFUSED HASH_MISMATCH`, and the snapshot is unchanged. (Story AC5.)
6. **Live closure:** the closure check passes on the real bundle. A unit test with a repo missing a dependency gives `NOT_CLOSED` and a rollback.
7. A second run with the same media gives `already-imported` and changes nothing.
8. Screenshots and the vault sync. (Story AC6 and AC7.)

## Live proof

1. Deploy `import_station.yml` and its checks. Then the negative test (`import_station_checks.yml --tags negative`).
2. Move m2 to tgta-import01 (G1). `sudo /var/usrlocal/sbin/import-bundle`. Show the last line and `journalctl -t sc-import -n 3 -o cat`.
3. From tgta-pilot02: `curl` `repos/current/<repo>/repodata/repomd.xml`, and `skopeo inspect` one image by tag.
4. Run `import-bundle` again: `already-imported`.

**Ran live on 2026-11-30.** Run 2, at commit `a3ace3d`, imported `target-a-2026.11-3` at 06:13 UTC. Steps 1 to 4 all passed, and the numbers are on [page 06](../../as-built/06-target-a-store.md). Run 1 failed with `NOT_CLOSED` and rolled back. That led to the baseline change in section 5. The unit tests could only fake the pieces below.

Confirmed live:

- the Nexus raw search with `name=prefix*` (`list_raw`);
- a docker tag's digest read from the manifest asset's checksum;
- the ping with the right password;
- real `skopeo` copies of OCI archives;
- the search lag after a write, within the 6 tries of 2 seconds;
- caddy's `uri replace` in `alias.caddy`;
- `sslcacert` in the closure container, over TLS to Nexus;
- the alias file checked by inode, not by label, because the label changes on a restart;
- no AVC denial from the shared `:z` labels while both containers run.

Not yet proven live. The store was empty before run 2, so these did not run. Issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163) tracks them:

- the stable re-tag on a redeploy (docker-hosted allows redeploy);
- the wrong-password 401 ping, even with anonymous read on;
- the `+` and `^` in file names, quoted in a PUT and in a search;
- restoring a moved tag (`skopeo copy repo@old_digest`);
- the Docker v2 `dir:` copy. The bundle held no Docker v2 image.

**Screenshots** (vault `screenshots/P1-F7-S2/`; no passwords):
1. The terminal: the import's last lines and the journal record.
2. Nexus's `raw-hosted` browse view of `/repos/<bundle>/`.
3. The negative test's `REFUSED HASH_MISMATCH` with the unchanged snapshot.

## Cost in the lab

- **Disk:** one copy of each bundle in the store, about 8 to 12 GB each on the 100 GB data disk. The closure container's dnf cache, under 500 MB, deleted after.
- **Memory:** the import container is capped at 700 MB and the closure container at 700 MB. They run together, because the import container waits while the closure container works. Nexus holds about 3.1 GB. The live run measured it: the lowest `MemAvailable` was 2,058,132 kB, during closure.
- **Time:** about 2 to 3 minutes to check 10 GB, 5 to 10 to load it, 1 to 2 for closure.

## Risks

| Risk | Effect | Handling |
|---|---|---|
| The baseline has fewer packages than a pilot | Closure fails on a dependency a pilot already has | The solve uses each bootc image in the bundle. So the stand-in risk is gone for anything those images ship. The base container's gap caused the live failure on `jq`. G7 still checks on the real pilot. Call 1 lets Joe choose report-only. |
| Nexus fails mid-load | Partial content | Tracked rollback and the snapshot compare. |
| A rollback can't finish (Nexus down) | Stray components stay | `ROLLBACK_INCOMPLETE` in the record; the next run's snapshot names them; cleanup is by hand. |
| Memory on a 5 GB host | Nexus or the import is killed | Container caps; the live run (issue #159) measures. |
| G5's `bundle-manifest.json` or `resolved.yaml` lacks bundle paths or image fields | AC1's presence check can't be written | The build's pre-flight check stops and reports. It found no gap. |
| The Caddy restart drops a pull | One pilot retry | Once per import, seconds. |

## Calls for Joe

1. **Closure as a gate.**
   - A: the import rolls back if closure fails, so pilots never see a bundle that won't install (this design).
   - B: closure runs after the import and only reports.
   - **Recommend A.** Missing dependencies are the failure Joe saw in production. A gate stops them at the door.
   - If B: section 5 moves after the commit, and `NOT_CLOSED` becomes a warning in the record.
2. **How the import is run.**
   - A: the operator runs `import-bundle` on tgta-import01 (this design).
   - B: an Ansible play from the PXE VM.
   - **Recommend A.** A real target has no Ansible control node, and the target's operator should not need management access.
   - If B: the wrapper becomes a play, and the record is logged on tgta-import01 by the play.

## Claude's calls

- **A host wrapper plus a container:** bootc hosts can't add Python packages, and project code runs pinned.
- **Verify everything before any write:** the cheapest way to "unchanged" is never to start.
- **Hash while uploading, then read back from Nexus:** the media could change after the check, and the store is what pilots use.
- **Images staged under a tag, then retagged:** a pilot can't pull a half-loaded set.
- **Roll back by component id, never by digest:** an older bundle may share a digest.
- **A snapshot compare after every failure:** "unchanged" is shown, not assumed.
- **Closure on the bundle's own paths, before the alias moves:** pilots can't see an unproven bundle.
- **The bundle's own record kept in `/bundles/<bundle>/`:** the store can say what it holds.
- **Find the bundle, don't ask for its name:** one less thing to type.
- **`--source` only for the test bundle:** the negative test needs no second drive.
