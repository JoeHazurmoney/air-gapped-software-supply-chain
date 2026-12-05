# The import station (P1-F7-S2, #159)

`import-bundle` runs on tgta-import01, target A's import station. It reads one sealed bundle from the transfer media `m2` and loads it into the target's own Nexus. It is all or nothing. A bad transfer changes nothing.

The design is in [the story's spec](../../docs/superpowers/specs/2026-11-27-p1-f7-s2-import-station-design.md). The Ansible that installs it is `lab/playbooks/import_station.yml`, and `lab/playbooks/import_station_checks.yml` proves it. Step 23 of [lab/README.md](../README.md) is the run guide.

A second command, `ocp-load`, then serves the bundle's OpenShift images from the same registry. See [Loading OpenShift content](#loading-openshift-content).

**Status.** The code is built, unit-tested and proven live on tgta-import01. The live run passed on 2026-11-30. The list at the end says what it confirmed and what is not yet proven live ([#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163)).

**Proven live (2026-11-30, run 2).** One real 7.6 GB bundle was imported: 279 files, 4 repos, 115 RPMs, 3 images, 1 raw and 1 OpenShift archive.
- Verify took 13 s. Load took 10 min 26 s. Closure took 18 s, against two bootc baselines. Commit took 11 s.
- The result was `imported`, closure passed and the alias changed. The inode of `alias.caddy` stayed the same, and there was no AVC denial.
- The lowest `MemAvailable` was 2,058,132 kB, during closure.
- A second run said `already-imported`.

The first run failed with `NOT_CLOSED`, and the fix is the Closure paragraph below. The full table is on [page 06 of the as-built pages](../../docs/03-as-built/06-target-a-store.md).

## The operator's three steps

1. Move the media to the station, from the vetting host: `Move-TransferMedia.ps1 -Media m2 -To tgta-import01`. P1-F6-S3's last log line gives the exact command.
2. Run `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. You type no bundle name. The command finds the only bundle on the media. Use the full path. The bootc image's `/usr` is read-only, so the command lives in `/var/usrlocal/sbin`. Sudo's `secure_path` leaves that folder out, so the short name does not work.
3. Read the exit status and the output. The last container line is a JSON record. `"result": "imported"` means the load finished, but look for a `COMMIT_FAILED` line after it. `imported` followed by `COMMIT_FAILED` means the alias check failed, so see "When the commit fails" below. `"result": "refused"` or `"result": "failed"` comes with a `"code"` from the table below. A good new alias adds one more line, `import-bundle: caddy serves the new alias.`

The same record goes to the journal. Read it later with `journalctl -t sc-import -n 3 -o cat`. The command exits 0 for `imported` and `already-imported`. It exits 1 for any other failure, including `COMMIT_FAILED`. It exits 2 if you did not run it as root or used it wrongly.

Run it a second time with the same media and the result is `already-imported`. Nothing changes.

`import-bundle --source <dir>` imports the bundle in `<dir>` and mounts nothing. It is for the checks' test media. Never use it on real content.

## How it works

```mermaid
flowchart TB
  M[("m2, mounted read-only<br/>/media/transfer")]
  W["import-bundle<br/>(host wrapper, root)"]
  subgraph IMPC["import container (import-tools image)"]
    V["1. Verify<br/>no writes"]
    L["2. Load<br/>journal first, then each write"]
    C["3. Commit<br/>tags, alias, marker"]
    R["Rollback<br/>by the journal's ids"]
  end
  K["closure container<br/>plain AlmaLinux 10.3, dnf<br/>solves against each bootc image"]
  N[("Nexus<br/>raw-hosted, docker-hosted")]
  A["alias.caddy<br/>written in place"]
  J["journald, tag sc-import"]
  M --> W --> V --> L
  L --> N
  L -->|"prints CLOSURE line"| W
  W -->|"runs it"| K
  K -->|"reads /repos/bundle/repo/"| N
  K -->|"closure.reply"| L
  L --> C --> A
  L -.->|"any fault"| R
  C -.->|"any fault"| R
  W -->|"restart caddy, check repomd.xml"| A
  W -->|"result line"| J
```

```mermaid
stateDiagram-v2
  [*] --> Stopped: wrapper pre-check fails
  [*] --> Verify
  Verify --> Refused: a check fails
  Verify --> AlreadyImported: same name and hash
  Verify --> Load
  Load --> Rollback: LOAD_FAILED or READBACK_MISMATCH
  Load --> Closure
  Closure --> Rollback: NOT_CLOSED
  Closure --> Commit
  Commit --> Rollback: COMMIT_FAILED
  Commit --> AliasCheck: record says imported
  AliasCheck --> Imported: caddy serves the new alias
  AliasCheck --> AliasRestored: caddy fails, old alias put back
  AliasCheck --> AliasNotRestored: old alias not put back
  Rollback --> Failed: store is as before
  Rollback --> RollbackIncomplete: leftovers in the store
  Stopped --> [*]
  Refused --> [*]
  AlreadyImported --> [*]
  Imported --> [*]
  Failed --> [*]
  RollbackIncomplete --> [*]
  AliasRestored --> [*]
  AliasNotRestored --> [*]
```

`Stopped` is the wrapper's five no-code messages. `AliasCheck` is the wrapper restarting caddy and fetching each `repomd.xml`. `AliasRestored` and `AliasNotRestored` are the two wrapper-side `COMMIT_FAILED` cases (see "When the commit fails"). The operator's table for each state is in [the runbook](../../docs/04-runbooks/import-a-bundle-at-a-target.md#what-the-import-goes-through).

**Three programs.**
- The wrapper, `/var/usrlocal/sbin/import-bundle`, is Bash. It mounts the media, starts the containers, restarts caddy and writes the journal line. It reads no JSON, and the host has no Python.
- The import container runs `import_bundle.py` from the `import-tools` image. It checks, loads, asks for closure, commits and rolls back. It has no podman.
- The closure container is the plain AlmaLinux 10.3 base. The wrapper starts it when the import container prints `CLOSURE <bundle>`. It runs `closure_check.py` and leaves its answer in `/state/closure.reply`. The container's own rpm database is not used for the solve (see Closure below).

**Verify writes nothing.** It finds the bundle, reads `BUNDLE-MANIFEST`, walks the tree, then runs `sha256sum`. Walking first means a named pipe can't hang the hash check and a link is never followed. It then checks `bundle-manifest.json` and `resolved.yaml`, the images, the name and the room in the store.

**Load.** Every write goes in a journal under `/state/runs/` before it is made. Raw files go in `raw-hosted`, each hashed as it streams. Images go to a staging tag, `<catalog>:import-<bundle>-<n>`, with `skopeo copy --preserve-digests`. Then the code reads back every asset's SHA-256 from Nexus and every staging tag's manifest.

| Bundle path | Store place |
|---|---|
| `repos/<repo>/**` | `raw-hosted` `/repos/<bundle>/<repo>/**` |
| `raw/**` | `raw-hosted` `/raw/<bundle>/**` |
| `ocp/<catalog>/**` | `raw-hosted` `/ocp/<bundle>/<catalog>/**` |
| anything else (`resolved.yaml`, `vetting/**`, `BUNDLE-MANIFEST`) | `raw-hosted` `/bundles/<bundle>/...` |
| `images/<catalog>/<digest16>.oci-archive.tar` or `.dir.tar` | `docker-hosted`, `<catalog>:<tag>` |

A `.dir.tar` (a Docker v2 image) is unpacked into the scratch folder first. So verify checks that the scratch folder has room for the largest one plus 10%.

**Closure.** One `dnf download --resolve --url` per baseline names every package in the bundle's repos. The baseline is each bootc image in the bundle: an OCI archive under `images/<catalog>/` whose config label `containers.bootc` is `1`. The script unpacks its rpm database (`usr/lib/sysimage/rpm`) into a fresh folder under `/scratch`, with the release build's reader. It then runs dnf with `--installroot` on that folder and `--releasever` read from it, and removes the folder. This is how `build_bundle.py` proves closure. A bundle with no bootc image is `NOT_CLOSED`. A problem starts with `[<catalog>-<16 hex>]`, which names the image that lacks the dependency. The first live import failed because the solve used the plain base's own database, which lacks `oniguruma`, so `jq` could not resolve. Dnf reads the bundle's repos from the store, at `/repository/raw-hosted/repos/<bundle>/<repo>/`, over TLS, with GPG on and the bundle's own key, `raw/gpg-keys/<catalog>.asc`. There is no other key. A repo with no key is `BAD_MANIFEST`. Nothing is downloaded, so dnf reads the repo metadata and checks no package signature. That check happens at install, on the pilot.

**Commit.** Each image gets its final tag, its lock `ref`. Each catalog's highest version also gets `:stable`. Then `alias.caddy` is written in place with one `uri replace` per repo, and the old text is kept as `/state/alias.caddy.prev`. The wrapper then runs `restorecon`, restarts `caddy-nexus` and fetches each repo's `repomd.xml` through the alias. Each must match the bundle.

**Two harmless lines.** `restorecon` may print `alias.caddy not reset as customized by admin`. The file's type, `container_file_t`, is a customizable type, so `restorecon` leaves it alone. Caddy's `:Z` bind sets the label when caddy restarts. One readiness `curl` right after the restart may also print a connection error, because caddy is active a moment before it listens. The wrapper retries up to 30 times, 2 seconds apart, so the next try passes.

**Two containers at once.** The import container waits while the closure container runs. Both use `/ca` and `/scratch`. The import container binds them with the private label `:Z`. The closure container binds them with the shared label (`:ro,z` and `:z`). A second private label would lock the first container out of its own folders. The cost is that those two folders carry the shared label. Nothing else runs on the host.

**The closure code is mounted from an image.** The wrapper uses `--mount type=image,source=<import-tools>,destination=/opt/import,rw=false`. This podman has no `ro` option for an image mount. The whole image appears at `/opt/import`, so the script is at `/opt/import/opt/import/bin/closure_check.py`.

**The pinned image.** The import-tools image is `import-tools:inputs-497338cc6d96`. It carries oc-mirror 4.22.22 too, and it is 593 MB. Its digest is pinned in `lab/inventory/group_vars/all.yml`, in the `import_tools` entry. Rebuild it with `built_images.yml -e built_image=import_tools` whenever a Python file changes, then pin the new digest.

## Every code

A refusal or a failure always carries one of these in `"code"`. `"path"` names the first bad file, cleaned and cut to 200 characters, and `"message"` says why.

| Code | Result | What it means | What to do |
|---|---|---|---|
| `NO_BUNDLE` | refused | No bundle folder was found. Or `MEDIA-ID` is missing or doesn't say `m2`. Or a folder ends in `.partial`, which is an unfinished write. | Check that this is the right media. Ask the vetting side to finish or redo the write. |
| `MANY_BUNDLES` | refused | Two or more bundle folders are on the media. One trip carries one bundle. | Ask for media with one bundle. |
| `HASH_MISMATCH` | refused | `sha256sum` found a file that differs from `BUNDLE-MANIFEST`. `path` names it. | The media was damaged or changed. Don't import it. Ask for a new copy. |
| `BAD_MANIFEST` | refused | A manifest is missing, unreadable or unsafe. Also: a wrong `bundle.name` or lock hash, a repo with no GPG key, a bad image tag or digest, or a duplicate `(catalog, ref)`. An image archive the lock doesn't name is also refused. | Read `message`. The bundle is wrong, so ask for a rebuild. A duplicate `(catalog, ref)` also covers a second platform, which Phase 1 doesn't import (issue #164). |
| `EXTRA_FILE` | refused | The media holds a file that `BUNDLE-MANIFEST` doesn't list. | Don't import it. Something was added after the bundle was sealed. |
| `NOT_A_FILE` | refused | An entry is a link, a device, a pipe or another thing that isn't a plain file. | Don't import it. A real bundle holds only files. |
| `LOCK_FILE_MISSING` | refused | A file that `bundle-manifest.json` lists is not in `BUNDLE-MANIFEST`, or it has another hash. | The bundle was built wrong. Ask for a rebuild. |
| `IMAGE_MISSING` | refused | An image in `resolved.yaml` has no archive whose digest matches. | The bundle is incomplete. Ask for a rebuild. |
| `NAME_REUSED` | refused | This bundle name was imported before, from other content. The same name and the same hash is `already-imported`, not an error. | A name must never carry two different bundles. Ask which one is right. |
| `STORE_DOWN` | refused | Nexus doesn't answer, isn't writable, or refuses the `import` login. Also used for an unexpected fault before verify finds a bundle, or after verify returns. An unexpected fault inside verify is `BAD_MANIFEST`. | Check `nexus` and `caddy-nexus` on tgta-import01, then run it again. |
| `NO_SPACE` | refused | The blob store has less than the bundle plus 10%, or the scratch folder has less than the largest `.dir.tar` plus 10%. | Free some disk. The message gives both figures. |
| `LOAD_FAILED` | failed | An upload or an image copy failed, or a file changed after it was verified, or a staging tag already exists. | Read `message`. The run rolled back, so run it again once the cause is fixed. |
| `READBACK_MISMATCH` | failed | After the load, Nexus holds a different hash or manifest than the bundle says. | The run rolled back. Check Nexus's disk and run it again. |
| `NOT_CLOSED` | failed | A package in the bundle can't install from the bundle alone, or the closure check gave no answer in 30 minutes. `message` ends with dnf's own text, which names the missing capability. | The run rolled back. Fix the bundle on the vetting side. |
| `COMMIT_FAILED` | failed | Moving the tags or writing the alias failed. See below for what is undone. | Read `message`, and the next section. |
| `ROLLBACK_INCOMPLETE` | failed | The rollback could not put everything back. `cause` holds the code that started it. | The store may hold leftovers. Read the journal file the output names, and clean up by hand. |

The wrapper also prints messages with no code.
- Five stop it before the container runs, and nothing is imported: the usage line, `import-bundle: run it as root.`, `import-bundle: <dir> is not a folder.`, `import-bundle: another import is running.` and `import-bundle: ... is not mounted read-only`.
- After the container ends, the alias check can print `<catalog> is not served at the stable path with the bundle's repomd.xml`, or a fault about `alias-check.txt`. It can then print one of the two `COMMIT_FAILED` lines (see below).
- `import-bundle: could not stop <unit>` means the media stayed mounted.
- If the container gave no result, the journal line says `the import container gave no result (exit <n>)`.

## When the commit fails

There are two kinds of `COMMIT_FAILED`.

**Inside the import container.** A tag or the alias write fails. The container then does a full rollback. The store and the alias go back as they were, and the snapshot compare proves it.

**In the wrapper.** The new alias is written, but after the restart caddy won't start or doesn't serve the bundle's `repomd.xml`. The wrapper puts the old alias back from `/state/alias.caddy.prev`, in place, and restarts caddy. That is all it undoes. The tags, the raw files and the `imported` marker stay. So a second run says `already-imported`. A hand clean-up is needed before a re-import. A full rollback here is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).

If the old alias can't be put back, the journal line says `COMMIT_FAILED ALIAS NOT RESTORED: <why>`. The alias file may still be bad, and caddy may be down. Fix `/etc/caddy-nexus/alias.caddy` by hand. Copy `/state/alias.caddy.prev` over it with `cat`, never `mv`. A new file would leave caddy reading the old one.

## When a run is interrupted

An ssh drop, a SIGTERM or Ctrl-C ends the run with no rollback. The code catches faults, not signals. The code fix is issue [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169).

**Prevent it.** Run the command so a dropped ssh session can't kill it. Use `ssh -t`, so there is a terminal.

```bash
sudo systemd-run --wait --pty /var/usrlocal/sbin/import-bundle
```

Or run the usual command inside `tmux`.

**What an interrupt does.**
- No rollback runs. What the load had written stays in the store.
- The alias does not move until closure passes. So an interrupt in verify, load or closure leaves pilots as they were. An interrupt in the 11-second commit is the case in [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).
- The next run of the same bundle fails at LOAD with `LOAD_FAILED`. `raw-hosted` takes each file once, so the upload is refused, or the staging tag already exists. That run's own rollback leaves the old files alone, because the store refused them, so they stay until you delete them.

**Clean up by hand.** The run's journal says what it wrote. The wrapper was killed, so the run left no result line in `journalctl -t sc-import`.
1. Check that nothing still runs. `sudo podman ps` must show no import or closure container. If the media is still mounted, run `sudo systemctl stop run-media-transfer.mount`.
2. Find the journal with `sudo ls -t /var/lib/sc-import/runs/ | head -3`. The name is `<bundle>-<UTC time>.json`. Take the newest one for this bundle and read it with `sudo cat`. Each line is one JSON object.
3. Look for `"op": "tag"` or `"op": "alias"` lines. If there are any, the commit had begun. Stop and ask for help. The tags may have moved, and the old alias text is in `/var/lib/sc-import/alias.caddy.prev`. A hand clean-up of that case is not proven (issue #163).
4. Otherwise list what the load wrote. A `"op": "raw"` line with `"state": "done"` holds an `asset_id`. An `"op": "image"` line with `"state": "done"` holds a `component_id`, the staging tag `import-<bundle>-<n>`. A `"state": "refused"` line means the store refused that write, so whatever sits there is not ours. Leave it.
5. An `intent` line with no `done` or `refused` after it means the write may have landed. Find that path (`raw-hosted`) or tag (`docker-hosted`) in Nexus. Delete it only if the SHA-256 matches the intent's `sha256`, or the digest matches its `digest`. Otherwise leave it, as the rollback does.
6. Delete each item by its id, as the `import` account. Use `DELETE /service/rest/v1/assets/<asset_id>` for a raw file and `DELETE /service/rest/v1/components/<component_id>` for a staging tag. Nexus's Browse page does the same. A 404 means it is already gone. Never delete by digest, because an older bundle may share it.
7. Check the result. `raw-hosted` must hold nothing under `/repos/<bundle>/`, `/raw/<bundle>/`, `/ocp/<bundle>/` or `/bundles/<bundle>/`. `docker-hosted` must hold no `import-<bundle>-*` tag. Then run the import again. With no commit, there is no `imported` marker, so it is not `already-imported`.

## Loading OpenShift content

`ocp-load <bundle>` is a second command on the same host. It runs after `import-bundle` says `imported`. It loads the bundle's OpenShift archive into target A's registry with oc-mirror, disk to mirror, and no internet. It then checks what oc-mirror wrote and publishes the cluster files. The operator's steps are in [the runbook](../../docs/04-runbooks/load-openshift-content.md). The design is in [the story's spec](../../docs/superpowers/specs/2026-11-30-p1-f8-s5-openshift-serve-design.md). Step 28 of [lab/README.md](../README.md) is the run guide.

**Status.** Built, unit-tested and proven live on 2026-11-30, on bundle `target-a-2026.11-4`. The load took 39 seconds and served four images. [Page 09 of the as-built pages](../../docs/03-as-built/09-pilots-and-gate-1.md) holds the numbers.

```bash
sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load target-a-2026.11-4
```

The lab's own run used `systemd-run --unit=... --collect`, with output sent to a file, because Ansible has no terminal. The command above was not run as typed.

**Three programs.**
- The wrapper, `/var/usrlocal/sbin/ocp-load`, is Bash. It takes the import's lock, `/var/lib/sc-import/.import.lock`, with `flock -n`. It starts the container and puts the last output line in the journal under the tag `sc-ocp-load`. It is the lock's only owner.
- The container runs `ocp_load.py` from the `import-tools` image. It fetches and hashes the archive, runs oc-mirror, checks the result, publishes the files and rolls back.
- `ocp_check.py` holds the pure checks: the plan, the cluster files and the image set. It does no network and runs no subprocess, so the tests run fast.

**The order of steps.**
1. The bundle must have an import marker, `/var/lib/sc-import/imported/<bundle>.json`. A loaded marker, `/var/lib/sc-import/ocp-loaded/<bundle>.json`, makes the result `already-loaded`.
2. Fetch `BUNDLE-MANIFEST` and `bundle-manifest.json` from `raw-hosted`, and hash them. Check that the oc-mirror release equals `tools.oc_mirror`, and that scratch space is at least 2.2 times the archive.
3. Fetch and hash `isc.yaml` and `images.txt`, then each `mirror_*.tar`.
4. Write every `ocp/` tag and digest to `/var/lib/sc-import/ocp-runs/<bundle>-<time>.json`.
5. Run oc-mirror as a dry run. Its mapping must equal `images.txt`.
6. Run oc-mirror for real. Check the cluster files, the rebuilt catalog and every image by digest.
7. Publish the cluster files, then `load-record.json`, to `raw-hosted` at `ocp-cluster/<bundle>/ocp-operators/`. Write the loaded marker last.

**What a failure does.** A refusal comes before any push and changes nothing. A failure after the push puts the `ocp/` tags back from the snapshot. A moved tag gets its old digest. A new tag that is not a digest is deleted by its component id. No image is deleted by digest. The work folder in `/var/tmp/sc-import-scratch/ocp-load/` and the credential folder are removed when the run ends, unless the process is killed. A kill skips the cleanup and the rollback.

**The credential.** The import account's password is the podman secret `tgta-import-password`. The code writes an `auth.json` (mode 0600) in a private folder and gives oc-mirror only its path. oc-mirror's environment holds `PATH`, `LANG`, `LC_ALL`, `HOME` and the CA path. Every `REGISTRY_*` and proxy name is dropped. TLS is always checked.

**`--source <dir>` is for tests only.** It replaces same-named archive files with files from a folder. It skips the `already-loaded` check, and every file is still hashed against `BUNDLE-MANIFEST`.

### Every code of `ocp-load`

A refusal or a failure always carries one of these in `"code"`. The last line of output is the record, and the same line goes to the journal.

| Code | Result | What it means |
|---|---|---|
| `OCP_BUSY` | refused | Another import or load holds the lock. |
| `STORE_DOWN` | refused | The store fails, or an unexpected fault comes before the push. This is the import's own code. The message names the fault type only. |
| `OCP_NOT_IMPORTED` | refused | The bundle has no import marker. |
| `OCP_NO_SPACE` | refused | The scratch folder has less than 2.2 times the archive, or its free space can't be read. |
| `OCP_VERSION_MISMATCH` | refused | The oc-mirror in the image is not the release the bundle was built with. |
| `OCP_HASH_MISMATCH` | refused | A downloaded file differs from `BUNDLE-MANIFEST`, or is not in the store. |
| `OCP_PLAN_MISMATCH` | refused or failed | The dry run's mapping, or the checked image set, differs from `images.txt`. |
| `OCP_MIRROR_FAILED` | failed | oc-mirror exited non-zero, ran past 1,800 seconds, or was interrupted. |
| `OCP_FOREIGN_HOST` | refused or failed | oc-mirror's log names a host that is not allowed. Refused on the dry run, failed on the real run. |
| `OCP_FOREIGN_MIRROR` | failed | A cluster file names a registry other than `10.77.0.140:5000/ocp/`, or breaks another rule. |
| `OCP_CATALOG_MISMATCH` | failed | The rebuilt catalog doesn't answer, or the CatalogSource leads elsewhere. |
| `OCP_IMAGE_MISSING` | failed | An image doesn't answer by its digest. |
| `OCP_PUBLISH_FAILED` | failed | A cluster file, the record or the marker could not be stored, or an existing file differs. |
| `OCP_ROLLBACK_INCOMPLETE` | failed | A moved or new tag could not be put back. `cause` holds the code that started it. |

The wrapper exits 0 for `loaded` and `already-loaded`, 1 for any other result, and 2 for a usage error or when it is not run as root. If the container gives no result, the journal line says `the container gave no result (exit <n>)`.

## Limits

- **A zstd bootc layer gives `NOT_CLOSED`.** `layers.py` calls the `zstd` binary to read such a layer. The closure container is the plain AlmaLinux base, which has no `zstd`. The release build has it and passes, so a bundle can build and still fail here. The bundle imported live had no zstd layer.
- **An interrupted run is not rolled back.** See the section above and issue [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169).
- **A failed alias check is not fully rolled back.** See "When the commit fails" and issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).

## Files

| File | What it is |
|---|---|
| `import_bundle.py` | `find_bundle`, `verify`, `load`, `snapshot`, `commit`, `rollback`, `request_closure` and `main`. |
| `store.py` | The Nexus and skopeo client. The password is read from the podman secret and never sits on a command line. |
| `archive.py` | Reads an image archive, in the OCI form or the Docker v2 `dir:` form, and works out its digest. |
| `closure_check.py` | Runs in the plain base. Standard library only, because the base has no PyYAML. |
| `layers.py`, `oci.py` | Byte-for-byte copies of the release build's readers in `lab/seed/release/bin`. `closure_check.py` uses them to unpack each bootc image's rpm database. `tests/test_copies.py` fails if a copy differs from its original. Change both together. |
| `make_test_bundle.py` | Makes a small test media in the bundle's format, for the checks. `--alter` changes one byte. `--open-repo` uses a repo with a missing dependency. |
| `ocp_check.py` | The pure checks of `ocp-load`: the plan, the cluster files and the image set. It holds a copy of the build's foreign-host rule. |
| `ocp_load.py` | `ocp-load`: the oc-mirror run, the tag put-back, `publish` and `main`. |
| `Containerfile` | The `import-tools` image: AlmaLinux 10.3 with `python3`, `python3-pyyaml`, `skopeo` and oc-mirror 4.22.22. |
| `tests/` | The unit tests. They use a fake store. |

The wrappers' templates are `lab/playbooks/templates/import-bundle.sh.j2` and `lab/playbooks/templates/ocp-load.sh.j2`. The variables are in `lab/inventory/group_vars/target_stores.yml`. The checks for `ocp-load` are in `lab/playbooks/ocp_load_checks.yml`.

## Run the unit tests

They run in containers on the PXE VM, never in Windows Python, because PyYAML and `dnf` are needed. Copy the repo's `lab/` to a folder on the PXE VM first (step 2 of the lab README). Then, from that folder:

```bash
IMP=10.77.0.10:5000/bootstrap/import-tools:inputs-497338cc6d96
# the import code and the verify, load, commit and rollback tests (no network)
podman run --rm --network none -v "$PWD:/t:Z" -w /t/lab/import-station $IMP python3 -m unittest discover -s tests
# the wrapper, with podman and systemctl replaced by stubs (no network)
podman run --rm --network none -v "$PWD:/t:Z" -w /t/lab/import-station $IMP bash tests/test_wrapper.sh
# the ocp-load wrapper, with the same stubs (no network)
podman run --rm --network none -v "$PWD:/t:Z" -w /t/lab/import-station $IMP bash tests/test_ocp_wrapper.sh
# only the ocp-load tests
podman run --rm --network none -v "$PWD:/t:Z" -w /t/lab/import-station $IMP python3 -m unittest discover -s tests -p "test_ocp_*.py"
```

The closure tests run the real `dnf`, so they run in the plain base image, with `SC_REAL_DNF=1`. Use the `almalinux` digest from `bootstrap_images` in `lab/inventory/group_vars/all.yml`:

```bash
podman run --rm --network none -e SC_REAL_DNF=1 -v "$PWD:/t:Z" -w /t/lab/import-station <base image> \
    python3 -m unittest discover -s tests -p test_closure.py
```

Without `SC_REAL_DNF`, the closure tests skip the real `dnf` runs.

## What the live run confirmed

The live checks ran on 2026-11-30, and page 06 holds the results. The store was empty before run 2, so five paths did not run live. Issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163) tracks them.

**Confirmed live:**
- the Nexus raw search with `name=prefix*`;
- a docker tag's digest read from the manifest asset's checksum;
- the ping with the right password;
- real `skopeo` copies of OCI archives;
- the search lag after a write, within the 6 tries of 2 seconds;
- caddy's `uri replace` in `alias.caddy`;
- `sslcacert` in the closure container, over TLS to Nexus;
- the alias file checked by inode, not by label, because the label changes on a restart;
- that `sudo /var/usrlocal/sbin/import-bundle` runs as written. The short name does not work under sudo, because `secure_path` leaves out that folder;
- no AVC denial from the shared `:z` labels while both containers run;
- the closure container's time and memory while it unpacks two bootc images (about 900 MB each): 18 s, and a peak at the 700 MB cap.

**Not yet proven live (#163):**
- re-tagging an existing `stable` on a redeploy;
- the wrong-password 401 ping, even with anonymous read on;
- names with `+` or `^`, quoted in a PUT and in a search;
- restoring a moved tag (`skopeo copy repo@old_digest`);
- the Docker v2 `dir:` copy. No Docker v2 image was in the bundle.
