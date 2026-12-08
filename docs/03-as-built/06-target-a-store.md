# 06. Target A's local store

P1-F7-S1, the Nexus store on tgta-import01, and P1-F7-S2, the import station that loads it. The store is the first thing built inside a target. The import station is built, unit-tested and proven live: a real bundle was imported on 2026-11-30. One pilot, tgta-pilot01, now patches from the store (P1-F8-S1, page [09](09-pilots-and-gate-1.md)).

## What it's for

Pilots in target A must patch from inside their own enclave, and can't pull from the lab or the internet. So target A needs its own store of vetted content.

The risk is a second way in. If anyone inside target A could upload to the store, they could skip the chain. A file nobody vetted could reach a pilot.

So the store has one writer, the `import` account, which the import station uses. Nothing else can add, edit or delete, and pilots only read. The store is also closed to every host outside target A, except the PXE VM that manages it.

The store starts empty. Only the import station (P1-F7-S2) loads it, from a bundle. Pointing the pilots at it is P1-F8. The first is done: tgta-pilot01, a package-mode host, reads it through the alias ([09](09-pilots-and-gate-1.md)).

## How it works

```mermaid
flowchart LR
  subgraph PXE["bootc-lab-pxe (management)"]
    REG["Lab registry :5000<br/>Nexus and Caddy images<br/>(bootstrap exception)"]
    ANS["Ansible and the checks"]
    SQ["Squid :3128<br/>two Sonatype hosts only"]
  end
  subgraph TA["Target A: no uplink"]
    subgraph IMP["tgta-import01 10.77.0.140"]
      CAD["caddy-nexus :443 and :5000<br/>answers target A and the PXE VM only"]
      NX["Nexus CE 3.98.3<br/>no published port"]
      DH[("docker-hosted")]
      RH[("raw-hosted")]
      AL["alias.caddy<br/>written by the import"]
    end
    PL["tgta-pilot02<br/>reads, no login"]
    IJ["import-bundle (P1-F7-S2)<br/>account import<br/>proven live"]
  end
  OUT["Any other host,<br/>for example vet-git01"]
  REG -->|"pulled once, by digest"| NX
  ANS -->|"HTTPS"| CAD
  CAD --> NX --> DH
  NX --> RH
  AL -.-> CAD
  IJ -->|"writes: role tgt-import"| CAD
  PL -->|"reads: role tgt-read"| CAD
  OUT -.->|"403"| CAD
  NX -.->|"telemetry, CONNECT 443"| SQ
```

*Solid arrows are the paths that work. Dotted arrows are refused (403) or are the lab's one exception (telemetry). The import station and the `alias.caddy` content are P1-F7-S2, described below.*

**Two services.** Nexus CE 3.98.3 and Caddy run as digest-pinned Quadlet services on tgta-import01. They are the same images vet-store01 uses. Nexus publishes no host port, and only caddy-nexus faces the network, on 443 and 5000.

**One playbook for two stores.** `nexus.yml` used to run only on vet-store01. It now runs on a parent group, `nexus_hosts`, which holds `nexus_servers` (vet-store01) and a new `target_stores` (tgta-import01). Shared settings sit in `lab/inventory/group_vars/nexus_hosts.yml`. Two switches cover the differences:
- `nexus_intake_gateway` turns the DMZ's upload gateway on. It is true for vet-store01 and false on target A, which has no DMZ.
- `nexus_anonymous` sets whether anonymous read is on, and for which roles. It is off for vet-store01 and on for target A.

**Two repositories.**

| Name | Format | Write policy | Why |
|---|---|---|---|
| `docker-hosted` | docker, Caddy port 5000 | `ALLOW`, strict | A tag such as `stable` must move to the newest bundle's digest. |
| `raw-hosted` | raw | `ALLOW_ONCE`, not strict | Bundle paths are unique, so a file is never replaced. A repo tree mixes `.rpm`, `.xml.gz` and `.zst` files, so content-type checks are off. |

There is no yum repository, on purpose. Nexus would rebuild the yum metadata and lose the vendor's errata and the bundle's hashes. Static RPM trees go in `raw-hosted` instead.

**Two roles.** `tgt-import` has add, edit, read, browse and delete on both repositories. Only the `import` account has it. Delete is there so the import can undo a load that failed partway. `tgt-read` has read and browse. The anonymous user has only that role, and Nexus also needs its `DockerToken` realm for an anonymous image pull.

**The source filter.** Caddy gets an allow list, `nexus_allowed_sources`. It holds the PXE VM and every host in the `target_a` group. Any other client gets 403 on 443 and 5000. A host that joins `target_a` is covered with no change. It was the only guard when this page's checks passed live. The zone firewall (P1-F0-S4) now sits in front of it. tgta-import01 accepts only target A and management on 443 and 5000, so a vetting host gets no answer at all. That is written and tested offline, and its live run is still to come.

**The stable alias.** Pilots will read `/repos/current/<repo>/`, a Caddy rewrite to the newest bundle's tree. Nexus raw has no symlinks, and a copy would double the disk. P1-F7-S1 shipped an empty `/etc/caddy-nexus/alias.caddy`, imported by the Caddyfile. After each good import, the import (P1-F7-S2) rewrites it in place with one `uri replace` per repo. It keeps the old text as `alias.caddy.prev` in `/var/lib/sc-import`.

**The import station.** `import-bundle` runs on tgta-import01 and loads one sealed bundle from the transfer media. It is all or nothing, so a bad transfer changes nothing. The code is in `lab/import-station/`, and its README lists every result code. The command is at `/var/usrlocal/sbin/import-bundle`, and operators run it by that full path. The bootc image's `/usr` is read-only, and sudo's `secure_path` leaves out other folders. It ran live on 2026-11-30.

```mermaid
flowchart TB
  M[("m2, read-only")]
  W["import-bundle<br/>host wrapper"]
  subgraph IC["import container"]
    V["Verify: no writes"]
    LD["Load: journal, then each write"]
    CM["Commit: tags, alias, marker"]
    RB["Rollback by recorded ids"]
  end
  K["closure container<br/>plain AlmaLinux 10.3, dnf<br/>solves against each bootc image"]
  N[("Nexus<br/>raw-hosted, docker-hosted")]
  A["alias.caddy"]
  J["journal, tag sc-import"]
  M --> W --> V --> LD --> N
  LD -->|"asks for closure"| W
  W -->|"runs"| K
  K -->|"reads the bundle's paths"| N
  LD --> CM --> A
  LD -.->|"fault"| RB
  CM -.->|"fault"| RB
  W -->|"restart caddy, check each repo"| A
  W -->|"result line"| J
```

*Solid arrows are the normal path. Dotted arrows are faults, and a rollback follows. The wrapper restarts caddy and checks the alias after the container ends.*

The states of one import, with what each failure leaves behind, are in the [import runbook's state diagram](../04-runbooks/import-a-bundle-at-a-target.md#what-the-import-goes-through).

- **Verify writes nothing.** It finds the one bundle, reads `BUNDLE-MANIFEST`, walks the tree for extra files, links and pipes, then runs `sha256sum`. It checks the manifests, the images, the name and the room in the store. A failure ends the run with a code and leaves the store untouched.
- **Load is tracked.** Each write goes in a journal before it is made. Raw files go to `raw-hosted`, each hashed as it streams. Images go to a staging tag with `skopeo copy --preserve-digests`. The code then reads every hash back from Nexus.
- **Closure is a gate.** The wrapper runs a plain AlmaLinux 10.3 container that asks dnf to resolve every package in the bundle's repos. It reads them from Nexus, with GPG on and the bundle's own key. The solve uses each bootc image in the bundle as its baseline, as the release build does. The script unpacks the image's rpm database and points dnf at it with `--installroot` and `--releasever`. A missing dependency is `NOT_CLOSED`, the problem names the image, and the load is rolled back. This proves dependencies and serving. The metadata is read, not signature-checked, and package signatures are checked at install on the pilot.
- **Commit moves what pilots see.** Each image gets its tag, and each catalog's highest version gets `:stable`. Then the alias is written. The wrapper restarts caddy and fetches each repo's `repomd.xml` through the alias.
- **Rollback deletes by the ids the journal holds.** It never deletes by digest, because an older bundle may share one. It then compares a new snapshot with the one taken before. A difference is `ROLLBACK_INCOMPLETE`.
- **One record per run.** The wrapper writes the last output line, a JSON record, to the journal with the tag `sc-import`.

**Passwords and keys.** Each store has its own admin password and secrets key, with a `tgta-` prefix on target A. A leak from one store doesn't open the other. All three files, with the `import` password, sit in the lab secrets dir on the PXE VM.

**Telemetry.** Nexus CE goes read-only after 30 days without a telemetry upload. Target A's Nexus uses the same Squid proxy as vet-store01 (#33). The switch, `target_store_telemetry`, follows the lab-wide `lab_telemetry_proxy`, so the one back-out covers both stores.

**Memory.** Nexus runs with a 2 GB heap and 1 GB of direct memory, as on vet-store01. With Nexus idle, tgta-import01 has about 2,262 MB available of 4,654 MB. Before Nexus it had 4,207 MB.

**The extra list (P2-F9-S1, [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)).** The station checks any top-level `BUNDLE-MANIFEST.<alg>` file. Its algorithm must be known, and `BUNDLE-MANIFEST` must list it. Otherwise the code is `BAD_MANIFEST`. Its files must equal the SHA-256 list's, less the lists themselves. The station runs `sha384sum --check --strict --quiet` on the list. A failure is `HASH_MISMATCH`, as for SHA-256. A bundle with no extra list is checked as before. The station does not yet require one. It never reads `digests.yaml`. The repo default is off (`[]`), and the lab's DMZ catalog sets `[sha384]`, so the lab bundle had the list. `import_bundle.py` is an input of the import-tools image, so the image has a new tag, `inputs-16c82193d6b5`, pinned in `all.yml`.

## Key decisions

- **A parent group, not a new member of `nexus_servers`.** Other plays and the proxy's client list treat that group as vet-store01, and a parent group leaves them alone.
- **vet-store01 must not change.** The shared-variable split is proven against it first. Section "What was proven" says how.
- **Anonymous read, limited to one role.** Nothing in the store is secret inside target A. A password on every pilot is one more thing to rotate. The store has only two repositories, so a global anonymous read can't leak another one.
- **Telemetry through the lab proxy.** The alternatives were a read-only store after 30 days, or a lighter store with no Nexus. Joe chose the proxy, the same home-lab exception as vet-store01.
- **`docker-hosted` allows redeploy, `raw-hosted` does not.** Tags must move. Files must not.
- **`delete` for the import role.** The import must undo a partial load to keep its all-or-nothing rule.
- **A new checks playbook.** `nexus_checks.yml` is about the intake and is 824 lines. A branch for target A would make both harder to read.
- **Test content is deleted.** The write test uses a throwaway path and image, and a test user. The checks remove all three, and then ask the registry to prove the image is gone.
- **Target A's telemetry follows both switches.** Setting only `target_store_telemetry` to false takes target A off the proxy and leaves vet-store01 on it. Setting the lab-wide switch to false takes both off.
- **The probes that read state run in check mode too.** Two read-only commands (the firewall state and the image list) are marked `check_mode: false`. Skipped, they left a variable undefined and the firewall task failed on hosts with no firewalld.
- **A check run can't create the secrets key.** The key variable used a password lookup, which makes the file even in check mode. Now, in check mode, it reads the file or gives a placeholder.
- **The import is a host script plus two containers.** bootc hosts can't add Python packages, and project code runs in a pinned container. So the wrapper is Bash and parses no JSON.
- **Verify before any write.** The cheapest way to leave the store unchanged is never to start. Verify walks the tree before it hashes, so a pipe can't hang the hash check.
- **Closure runs on the bundle's own paths, before the alias moves.** Pilots can't see a bundle that isn't proven. Reading through Nexus also proves the store serves what it holds.
- **The closure container is the plain base, but its own packages don't count.** A package only the tools image has could hide a dependency that a bare target lacks. The code is mounted from the tools image, read-only. The baseline for the solve is each bootc image in the bundle, because the bootc pilot is built from it. tgta-pilot01 is a package-mode host, and the solve does not use it as a baseline. So only its own install proves closure for a package host (page [09](09-pilots-and-gate-1.md)). The first live import failed on `jq`, which needs `oniguruma`. Only the bootc image ships it, and the plain base's own database lacks it. The fix reads the images with copies of the release build's readers, `layers.py` and `oci.py`. A test fails if a copy drifts.
- **Two containers share two folders.** The import container binds the CA and scratch folders with `:Z`. The closure container uses the shared label (`:ro,z` and `:z`). A second private label would lock the first container out. The cost is that those two folders carry the shared label.
- **A duplicate `(catalog, ref)` is refused.** Two platforms would land on one tag. Phase 1 builds `linux/amd64` only. More platforms are issue [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164).
- **A failed alias check restores only the alias.** The wrapper's `COMMIT_FAILED` leaves the tags, raw files and `imported` marker, so a hand clean-up comes before a re-import. A full rollback is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).
- **Specs:** [the target store](../superpowers/specs/2026-11-27-p1-f7-s1-target-store-design.md) and [its plan](../superpowers/plans/2026-11-27-p1-f7-s1-target-store.md). For the import: [the import station](../superpowers/specs/2026-11-27-p1-f7-s2-import-station-design.md).

## What was proven

Built means merged to `main`. Proven means a check passed on the lab and was recorded, on the date shown. The work is on issue [#107](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/107).

| Claim | Proof | What it asserts |
|---|---|---|
| vet-store01 is unchanged (2026-11-27) | `nexus.yml --check --diff --limit vet-store01`, `nexus_checks.yml --limit vet-store01` | The dry run showed no change on its first 18 tasks. It then stopped at the shared `lab_tls_cert.yml`, a known check-mode limit. The four rendered templates equal the deployed files. `nexus_checks.yml` passed, with 64 ok and 0 failed. |
| The proxy was widened by one address (2026-11-27) | `lab/playbooks/telemetry_proxy.yml`, `lab/playbooks/telemetry_proxy_checks.yml` | Three changes, and only Squid restarted. The checks passed. `CONNECT` to `nxrm.telemetry.sonatype.com` gives 200 and `CONNECT` to `example.com` gives 403. |
| The deploy is repeatable (2026-11-27) | `lab/playbooks/nexus.yml --limit tgta-import01`, run twice | The first run had 60 ok and 30 changed. The second had 43 ok and 0 changed. |
| The store has the right shape (2026-11-27) | `lab/playbooks/target_store_checks.yml`, tag `setup` | Both services run on the pinned digests. Exactly two repositories exist, with the settings above, and no yum repository. The roles hold exactly the listed privileges. No caddy-intake unit exists, and nothing listens on 8443. |
| Only `import` can write (2026-11-27) | `lab/playbooks/target_store_checks.yml`, tag `access` | `import` sent a `PUT` for a raw file and got 201. It pushed an image, and Nexus held the same manifest digest. An anonymous `PUT` or upload was refused with 401 or 403 on both repositories. So was a test user with only `tgt-read`. |
| A pilot reads with no login (2026-11-27) | `lab/playbooks/target_store_checks.yml`, tag `reach` | From tgta-pilot02, an anonymous `GET` of the raw file gave 200 with the right content. `skopeo inspect` of the image by digest worked, and the digest matched. |
| The store is closed to outsiders (2026-11-27) | `lab/playbooks/target_store_checks.yml`, tag `reach` | From vet-git01, 443 and 5000 both gave 403. |
| Memory is enough (2026-11-27) | `lab/playbooks/target_store_checks.yml`, tag `memory` | With Nexus idle, available memory was 2,251 to 2,281 MB in the check and 2,262 MB by `free -m`. The floor is 800 MB. |

The whole checks playbook passed 40 of 40, and it deletes its test content. The first run after the first deploy failed two checks. They were the `import` push of `smoke/hello` and the anonymous inspect that depends on it. It did not recur in three more runs, and nothing was changed to fix it. The cause is unknown. A cold Nexus on its first docker use is the likely one.

P1-F7-S1 has no unit tests. It is Ansible and Nexus settings only, and the checks playbook is its test.

**The import station (P1-F7-S2): proven live.** The unit tests run in containers on the PXE VM, against a fake store. The live run on tgta-import01 (issue [#159](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/159)) passed on its second run, at commit `a3ace3d`. The first run failed, and the note after the table says why. Five paths did not run live, because the store was empty before run 2.

| Claim | Proof | What it asserts |
|---|---|---|
| A changed byte is refused (P1-F7-S2, 2026-11-30) | `import_station_checks.yml --tags negative` | All 4 checks passed. A changed byte gave `HASH_MISMATCH`, and the wrapper returned rc 1. |
| A failed import rolls back (P1-F7-S2, 2026-11-30) | `import_station_checks.yml --tags rollback` | All 6 checks passed. The import failed with `NOT_CLOSED`, the rollback finished, and `ROLLBACK_INCOMPLETE` did not appear. The cause is that the test bundle has no bootc baseline, not an open repo. See the limits below. |
| A real bundle imports (P1-F7-S2, 2026-11-30) | `sudo /var/usrlocal/sbin/import-bundle`, one real 7.6 GB bundle, `target-a-2026.11-3` | The record said `imported`, closure passed and `alias_changed` was true. It held 279 files, 4 repos, 115 RPMs, 3 images, 1 raw file and 1 OpenShift archive. Verify took 13 s. Load took 10 min 26 s. Closure took 18 s, against two bootc baselines. Commit took 11 s. Caddy served the alias at 06:13:43 UTC. |
| The alias file keeps its inode (P1-F7-S2, 2026-11-30) | `ls -Zi` on `alias.caddy`, before and after | The inode was 68923065 both times, so the in-place rewrite held. The journal showed 0 AVC denials from the shared `:z` labels. |
| Memory is enough during an import (P1-F7-S2, 2026-11-30) | `MemAvailable` sampled every 5 s | The lowest value was 2,058,132 kB, during closure. The check's floor is 800 MB. |
| Pilots read the new bundle with no login (P1-F7-S2, 2026-11-30) | `curl` and `skopeo inspect --no-creds` from tgta-pilot02 | `repomd.xml` through `repos/current/` gave 200 for all 4 repos and was byte-equal to the file under `repos/target-a-2026.11-3/`. `almalinux-bootc-10.3` was tagged `stable` and `10.3-20261121` with digest `1dcb742af9ae`, and `10.3-20261117` was `32d6ada82776`. `gitlab-runner-image` was tagged `v19.6.1` and `stable` with digest `939239e4f7e0`. All were OCI images. |
| The run is on record (P1-F7-S2, 2026-11-30) | `import_station_checks.yml --tags record` | All 2 checks passed. |
| A second run changes nothing (P1-F7-S2, 2026-11-30) | `sudo /var/usrlocal/sbin/import-bundle`, run again | It said `ALREADY-IMPORTED` and returned rc 0. The inode was still 68923065. |
| The import image is rebuilt and pinned (P2-F9-S1, 2026-12-08) | `built_images.yml -e built_image=import_tools`, then `import_station.yml` and `import_station_checks.yml` | The new tag is `inputs-16c82193d6b5`, digest `sha256:c42fb248…863d`. The redeploy was idempotent. The full checks passed, ok=2688 and failed=0. |
| A hidden changed byte is refused (P2-F9-S1, 2026-12-08) | `import_station_checks.yml --tags digests` | A test bundle had a `.sha384` list. One byte changed, and `BUNDLE-MANIFEST` was rewritten to match. The station refused it with `HASH_MISMATCH`, path `raw/test-raw/x.txt`, message `sha384sum failed`. Only the extra list could catch it. The store stayed at 870 assets and the alias file kept its hash. All 5 checks passed. |
| A real bundle with an extra list imports (P2-F9-S1, 2026-12-08) | `import-bundle` on tgta-import01, `target-a-2026.12-2`, 08:07 to 08:19 UTC | `VERIFY`, `LOAD`, `CLOSURE` and `COMMIT` ran, then the record said `imported`. It counted 294 files and the closure passed. The alias changed, and target A serves the bundle. |

**Found live: the first import failed on a missing dependency.** The run ended with `NOT_CLOSED`. The closure check solved against the plain AlmaLinux container's rpm database. That database lacks `oniguruma`, so `jq` could not resolve, and dnf said nothing provides `libonig.so.5()(64bit)`. The release build solves against each bootc image's database, which has it. The bootc pilot is built from that image. The fix made the target do the same (Ruling F7S2-closure-baseline). The first run also showed that a rollback works on the real bundle. Afterwards `raw-hosted` and `docker-hosted` listed empty, the inode was unchanged and the journal showed 0 AVC denials.

The unit tests could only fake the Nexus search, the digest read and the skopeo copies. They also faked caddy's `uri replace`, `sslcacert` and the shared `:z` labels. The real import ran through most of them. Five paths did not run live, because the store was empty before run 2. The limits below list them, and issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163) tracks them.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Store | Nexus CE 3.98.3 on one 5 GB host. | Nexus Pro, with WSUS for Windows. |
| Telemetry | Squid on the PXE VM lets two Sonatype hosts through. | No path from an enclave to the internet. Nexus Pro under Sonatype's air-gapped terms, whose written confirmation is an open item. |
| Access guard | A source filter in Caddy. Firewall zones (P1-F0-S4) are added in front of it, with the live run still to come. | Firewall zones, with the filter as a second layer. |
| Images | Pulled once from the PXE registry over the management path. The zones always accept the management address (10.77.0.10). | A later bundle carries the Nexus image, and the target pulls it from its own registry. |
| Secrets | Files in the lab secrets dir on the PXE VM, backed up by hand. | A vault inside each enclave. |
| Pilot read | Anonymous, limited to `tgt-read`. | The same, or an account per pilot if the enclave's rules need one. |
| Import | A Bash wrapper and two containers on tgta-import01, reading the VHDX `m2`. It checks hashes and dependencies. It checks no signature. | The same, plus a signature check against keys installed in advance, and a check that bundle numbers follow on. Both are Phase 2. Results go to the enclave's SIEM. |

## Limits and open items

- **The firewall on tgta-import01 was proven live on 2026-11-28.** P1-F0-S4 put the zones and the `sc_enclave` table on the host. `target_store_checks.yml` passed on every tag, ok=50. With the zones on, the checks read the zones instead of the port list. An outsider gets no HTTP answer instead of 403. The Caddy allow list is still the second guard.
- **As of 2026-11-30, the store holds two bundles, and one pilot uses it.** They are the real bundles `target-a-2026.11-3` and `target-a-2026.11-4`, both imported on 2026-11-30. The import only deletes files when it rolls back, so the -3 tree stays. The alias points at -4. On the same day tgta-pilot01 patched nginx from -3 and installed the runner from -4. The rest of P1-F8 points the other pilots at the alias.
- **A failed alias check leaves the import half done.** The wrapper puts the old alias back and logs `COMMIT_FAILED`. The tags, the raw files and the `imported` marker stay, so a second run says `already-imported`. Clean up by hand first. If the log says `ALIAS NOT RESTORED`, fix the alias file by hand. This is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).
- **One platform only.** A duplicate `(catalog, ref)` is refused. Issue [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164) tracks more.
- **The closure check proves dependencies, not signatures.** `dnf` downloads nothing in that check. The package signature check happens at install, on the pilot. P1-F8-S1 showed it on tgta-pilot01: `gpgcheck=1` and `rpm -K` both passed ([09](09-pilots-and-gate-1.md)).
- **The closure container reached its 700 MiB cap.** Its peak was 734,003,200 bytes, yet closure passed in 18 s. The likely cause is file cache from streaming two bundle archives of about 900 MB each. A local test used 23 MB of anonymous memory. No out-of-memory kill was seen, but the cgroup was gone before the counters could be read. A larger bundle might be killed, and the import would then fail closed with `NOT_CLOSED`. Phase 1 accepts this (Ruling F7S2-closure-cap).
- **Five paths are not yet proven live** ([#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163)). The store was empty before run 2, so these did not run:
  - re-tagging an existing `stable` on a redeploy;
  - the wrong-password 401 ping;
  - names with `+` or `^`;
  - restoring a moved tag (`skopeo copy repo@old_digest`);
  - the Docker v2 `dir:` copy. The bundle held no Docker v2 image. So the `.dir.tar` load and its digest check ran only in the unit tests.
- **A zstd bootc layer gives `NOT_CLOSED`.** The closure container is the plain AlmaLinux base, which has no `zstd` binary. `layers.py` needs it for such a layer. The release build has it and passes. The bundle imported live had no zstd layer.
- **An interrupted run is not rolled back.** An ssh drop, a `SIGTERM` or Ctrl-C skips the rollback, and the next run of that bundle fails at `LOAD_FAILED`. Run the command under `systemd-run` or `tmux`. The station's README has the clean-up. The code fix is issue [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169).
- **The rollback check fails on a different cause now.** It fails closure on "the bundle has no bootc baseline", not on an open repo. It still proves the rollback. The open-repo case is covered by the unit and real-dnf tests (Ruling F7S2-rollback-cause). Issue [#171](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/171) adds a small bootc baseline to the test bundle.
- **Rolled-back blobs stay on disk until Nexus compacts.** After the first run's rollback, the `default` blob store held 710 blobs, 8,467,162,921 bytes. They were soft-deleted and waiting for the compaction task. About 96.7 GB was free.
- **The telemetry upload isn't asserted.** The checks prove the proxy path and Nexus's settings. They don't read the last upload time, so the 30-day clock is not proven to be reset. The first upload may take a day.
- **Production telemetry terms are an open item.** The written confirmation for air-gapped Nexus Pro is still pending.
- **The Nexus image still arrives by the bootstrap.** No bundle carries it yet. That waits for the chain to reach the targets.
- **The dry run can't finish.** `nexus.yml --check` on vet-store01 stops at the shared `lab_tls_cert.yml`. On a host that was never deployed, it also stops at that file, because the key file is absent.
- **The first-run flake is unexplained.** See above.
- **The alias file needs care.** It is a single-file bind mount, read-only, with an SELinux label. Anything that replaces the file by rename leaves caddy-nexus looking at the old one. So the import rewrites it in place, runs `restorecon`, and restarts caddy-nexus. The live run checks the file by inode, because the label changes on a restart.
- **Import clients must use the address, not loopback.** The certificate is for `10.77.0.140`, and the allow list names that address, not `127.0.0.1`. A request from loopback gets 403.
- **tgta-pilot01 is still not in `target_store_checks.yml`.** Its reads are proven by the pilot's own checks on page [09](09-pilots-and-gate-1.md). The allow list covers every host in `target_a`, so the inventory was right. But the Caddyfile deployed on tgta-import01 predated the pilot, and the pilot got 403. P1-F8-S1 re-deployed the allow list by hand, and the pilot then got 200. The change applied only the "caddy-nexus Caddyfile" task and its restart handler from `nexus.yml`. The whole play was not re-run. `nexus.yml --check` stops in `tasks/lab_tls_cert.yml`, and a full run could restart Nexus on other drift. The template diff showed only the new address on 443 and 5000, and the alias file kept its inode.
- **A passing import prints no `sha384sum` line ([#257](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/257)).** Only a refusal names it. On a pass the log shows `VERIFY`, then `LOAD`. A repeat import says `ALREADY-IMPORTED`, so the pass can't be shown again. The fix is one log line per extra list, in a new image.

## Where the code is

| What | Path at `main` |
|---|---|
| The playbook for both stores | `lab/playbooks/nexus.yml` |
| Shared and per-store settings | `lab/inventory/group_vars/nexus_hosts.yml`, `lab/inventory/group_vars/nexus_servers.yml`, `lab/inventory/group_vars/target_stores.yml` |
| Groups and the telemetry switch | `lab/inventory/hosts.yml`, `lab/inventory/group_vars/all.yml` |
| Gateway and service templates | `lab/playbooks/templates/Caddyfile-nexus.j2`, `lab/playbooks/templates/caddy-nexus.container.j2` |
| The checks | `lab/playbooks/target_store_checks.yml` |
| Telemetry proxy | `lab/playbooks/telemetry_proxy.yml`, `lab/playbooks/telemetry_proxy_checks.yml` |
| Screenshot tool | `lab/tools/screenshots/` |
| Run guide | `lab/README.md`, step 19 |
| The import station's code and README | `lab/import-station/` |
| The import station's playbooks and command | `lab/playbooks/import_station.yml`, `lab/playbooks/import_station_checks.yml`, `lab/playbooks/templates/import-bundle.sh.j2` |
| The import station's settings | `lab/inventory/group_vars/target_stores.yml` |
| Import run guide | `lab/README.md`, step 24 |

See also: [README.md](README.md) (overview), [03-crossing-1-and-intake.md](03-crossing-1-and-intake.md) (the vetting store and the telemetry proxy), [05-lab-and-operations.md](05-lab-and-operations.md) (the hosts).
