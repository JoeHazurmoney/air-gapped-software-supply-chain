# 09. Pilots and Gate 1

This page covers three [pilots](../06-reference/glossary.md#pilot) so far. P1-F8-S1 is the dnf pilot: package-mode host tgta-pilot01 patches with plain `dnf` from target A's store. P1-F8-S2 is the container pilot: bootc host tgta-pilot02 pulls the approved runner image by digest from target A's registry. P1-F8-S3 is the bootc upgrade. tgta-pilot02 moves to the vendor AlmaLinux bootc image in target A's registry, follows its `:stable` tag, upgrades and rolls back. Gate 1 is the Phase 1 gate: the pilots patch from target A's store, with nothing from outside. S1 to S3 are its first part.

P1-F8-S5 is not a pilot. It adds the OpenShift content. `ocp-load` serves a bundle's operator images from target A's own registry. It also serves the cluster files that point a cluster at them. It has no host of its own, because the lab has no cluster.

P1-F8-S4 is the Gate 1 walk. It traces one installed file, and one booted image, back to the vendor, one link at a time. It is built and ran live on 2026-11-30. See [The Gate 1 walk (P1-F8-S4)](#the-gate-1-walk-p1-f8-s4).

Status: built and proven live on 2026-11-30. The patch is proven on bundle `target-a-2026.11-3`, and the runner install on bundle `target-a-2026.11-4`. The image pull and the refusal are proven live on bundle `target-a-2026.11-3` (2026-11-30). The proofs are in the section [Proofs: the container pilot (P1-F8-S2)](#proofs-the-container-pilot-p1-f8-s2). The bootc switch, upgrade and rollback are proven live on bundle `target-a-2026.11-4` (2026-11-30). The proofs are in the section [Proofs: the bootc upgrade (P1-F8-S3)](#proofs-the-bootc-upgrade-p1-f8-s3). The OpenShift load is proven live on bundle `target-a-2026.11-4` (2026-11-30). Four images are served from target A's registry, and every one answers by digest with no login. See [Proofs: OpenShift content (P1-F8-S5)](#proofs-openshift-content-p1-f8-s5). The S4 walk passed 16 of 16 links live on 2026-11-30, on an unsigned chain. The section [Proofs: the Gate 1 walk (P1-F8-S4)](#proofs-the-gate-1-walk-p1-f8-s4) shows it. Joe declared Gate 1 on 2026-12-04, as [Gate 1 declared](#gate-1-declared-2026-12-04) records.

## What it's for

A host in target A must keep its vendor-supported patch path. The owner runs `dnf`, as always. Only how the packages arrive changes. They come from the bundle, through the chain, and not from the internet.

This is also the first time a target installs content from the chain. So it is where a missing dependency would show up. Missing dependencies in an air-gapped target have cost the owner real time in production. So the story proves closure with a real install, not a report.

Three things must not happen, even if dnf works:
- **A key trusted only because the store served it.** Every key must match the catalog's pinned fingerprint first.
- **Any enabled repo that is not on tgta-import01.** That includes a vendor repo file that an update brings back.
- **`gpgcheck=0` anywhere.** Not even "just for the test".

A missing package stops the story. The fix goes in the catalog, never on the pilot by hand.

## How it works

```mermaid
flowchart LR
  subgraph VET["Vetting enclave"]
    CAT["reviewed catalog<br/>pinned key fingerprints"]
  end
  subgraph TGT["Target A"]
    subgraph IMP["tgta-import01"]
      RAW["raw-hosted<br/>repos/current/ (the alias)<br/>raw/bundle/gpg-keys/"]
    end
    subgraph P1["tgta-pilot01"]
      REPO["target-a.repo<br/>4 repos, gpgcheck=1"]
      KEYS["4 key files, imported<br/>only after the check"]
      DNF["dnf upgrade --advisory"]
    end
  end
  PXE["bootc-lab-pxe<br/>pilot_dnf.yml"]
  PXE -->|"1 fetch each key"| RAW
  PXE -->|"2 fingerprint equals the pin?"| KEYS
  CAT -.->|"pins, from the repo copy"| PXE
  PXE -->|"3 repo file and lab CA"| REPO
  REPO --> DNF
  DNF -->|"HTTPS 443"| RAW
  R["runner install, 68 packages<br/>tar was missing in bundle 3, fixed in bundle 4"]
  DNF --> R
```

*Every arrow is built and proven. The last box is the runner install. Bundle -3 lacked `tar`, so it waited for bundle -4, and it ran on 2026-11-30.*

**Two playbooks, run from the PXE VM.** `pilot_dnf.yml` sets the host up. `pilot_dnf_checks.yml` only reads. Both act on the group `package_mode`, so they never touch the bootc pilot. They share one task file that reads the newest imported bundle and the repo list.

**The repo list comes from the manifest.** The helper `pilot_repos.py` reads target A's manifest and the catalog. It keeps the RPM entries, which are `almalinux-10-baseos`, `almalinux-10-appstream`, `epel-10` and `gitlab-runner-rpm`. A new RPM entry gets a repo with no code change. An entry with no pinned fingerprint is refused.

**One repo file.** Each repo gets a section in `/etc/yum.repos.d/target-a.repo`. The base URL is the store's stable alias, `repos/current/`. So a new import needs no repo change. Each section has `gpgcheck=1`, `sslverify=1` and `skip_if_unavailable=0`. The last one makes a missing repo a failure, because a silent skip would hide a broken import.

**`repo_gpgcheck` is 0.** The bundle rebuilds each repo's metadata, so the vendor's signature on it no longer applies. The vendor signs each package, and dnf checks every package against the key.

**The keys, checked first.** The play runs in two loops. Loop 1 fetches each key from the bundle's `raw/gpg-keys/` in the store and reads it with `gpg`. The control node then compares its fingerprint to the catalog's pin. Loop 2 runs only if all four passed. It keeps each key file and imports it with `rpm --import`, then writes the repo file. A mismatch fails the play before anything is written.

**The lab CA.** The CA certificate goes in the system trust store first, because the keys come over HTTPS. The rebuild of the trust store is a task, not a handler, so it runs before the fetch.

**The checks.** Each tag runs at its step of the proof.

| Tag | When | What it asserts |
|---|---|---|
| `repos` | Any time | Exactly the four `target-a-*` repos are enabled. Each base URL is the store's alias. Nothing uses a mirrorlist or metalink. Every repo has `gpgcheck=1`. Each key is in the rpm database. The store serves each `repomd.xml`. |
| `before` | Before the patch | nginx, nginx-core and nginx-filesystem are at the old build. `dnf updateinfo list` lists the advisory for all three. |
| `after` | After the patch | All three are at the new build. The advisory is no longer listed. `rpm -K` on each new package says digests and signatures are OK. |
| `runner` | After the install | The runner and its helper images are installed at 19.6.1. Every package the install added came from a `target-a-*` repo. |
| `modules` | Any time | Records what `dnf module list` prints, and whether any `repomd.xml` lists module data. |

The owner's two commands are in [the runbook](../04-runbooks/patch-a-dnf-host.md).

## Key decisions

- **The vendor repo files are disabled, not deleted.** `almalinux-release` marks them `%config(noreplace)`. A deleted file comes back, enabled, on the next update. A file that was edited is kept. So the files stay with `enabled=0`. The pilot was built that way (P1-F0-S3), and `pilot_dnf.yml` does not set it. The `repos` check fails if any repo other than the four `target-a-*` ones is enabled. Run it after each patch, because a package update could bring a vendor file back. On 2026-11-30 the live run did that check before the patch. It did the check again after the patch and the runner install (13:58 and 13:59:47 UTC, changed=0).
- **Keys are checked against the catalog, not against the store.** The store serving a key proves nothing about it. The catalog's pin is the reviewed reference. The keys still travel in the bundle, so they pass through the chain like the packages.
- **No local key fallback.** The design allowed AlmaLinux's own key on the host as a fallback. It can never run. The import refuses any repo that has no key in its bundle, so every key comes from the bundle.
- **The pin check runs on the control node.** It is the same code the unit tests cover. The host only fetches and reads the key.
- **Nothing is imported until all four keys pass.** A wrong key then leaves the repo file and the host's keys as they were. The live run showed it.
- **The advisory pair lives in group vars.** The catalog marks the old build only in a comment, so the checks can't read it there. A unit test ties the pair to the catalog entry, so the two can't drift.
- **`rpm -K` runs on a fresh `dnf download`.** dnf deletes its package files after an install. The check downloads the three new builds, checks them, and removes them.
- **The runner's service is stopped after the install.** Nothing will register it, and a runner with no GitLab only logs errors. The RPM install is the closure proof.
- **The store's allow list was fixed narrowly.** Caddy on tgta-import01 had an allow list from before tgta-pilot01 joined `target_a`, so the pilot got 403. The inventory was right and the host was stale. The fix applied one task from `nexus.yml`, the Caddyfile task and its restart handler, ad hoc. The whole play was not run. `nexus.yml --check` stops in `tasks/lab_tls_cert.yml`, because check mode skips the CSR command. A full run could also restart Nexus on unrelated drift. The cost is that other drift on tgta-import01 stays unseen until the whole play runs. The template diff showed only the new address on ports 443 and 5000, and the alias file kept its inode.
- **Modules are recorded, not proven.** EL10 ships no module streams, so there is nothing to list. See the limits.

Specs: [the dnf pilot](../superpowers/specs/2026-11-27-p1-f8-s1-dnf-pilot-design.md). The plan lists where the build differs from the spec.

## What was proven

Proven means a check or a command ran on the lab and was recorded, on the date shown. The work is on issue [#168](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/168). All times are UTC. The patch rows are on bundle `target-a-2026.11-3`, and the runner rows are on bundle `target-a-2026.11-4`.

| Claim | Proof | What it asserts |
|---|---|---|
| The pilot can read the store (2026-11-30) | A read-only `HEAD` of `repos/current/almalinux-10-appstream/repodata/repomd.xml` from tgta-pilot01 | It gave 200 from Nexus through Caddy. Before the Caddyfile fix it gave 403. |
| A dry run shows the right changes (2026-11-30) | `pilot_dnf.yml --limit tgta-pilot01 --check --diff` | It passed with 4 changed. The diff showed the CA, four key files and one repo file with four sections, all `gpgcheck=1`. |
| The setup is repeatable (2026-11-30) | `pilot_dnf.yml`, run twice | Run 1 had ok=18, changed=5. Run 2 had ok=17, changed=0. |
| The right keys are in (2026-11-30) | `rpm -q gpg-pubkey` after run 1 | Three keys: AlmaLinux (`c2a1e572`, shared by BaseOS and AppStream), EPEL (`e37ed158`) and GitLab (`6ba75a4e`). |
| A wrong key is refused (2026-11-30) | `pilot_dnf.yml` with a wrong pin for `epel-10` | It failed at the key check with "key 7D8D15CB... is not the catalog's 0000...". Nothing was imported. The repo file's hash and the three keys were the same after. The work folder was gone. |
| The repos check passes (2026-11-30) | `pilot_dnf_checks.yml --tags repos,before,modules` | ok=27, failed=0. Four repos from the bundle, `gpgcheck=1`, keys pinned, and `repomd.xml` gave 200 for each. |
| The advisory is listed (2026-11-30) | The same run, tag `before` | `ALSA-2026:100744` is listed for nginx, nginx-core and nginx-filesystem. |
| The patch installs (2026-11-30) | `dnf -y upgrade --advisory ALSA-2026:100744`, then `--tags after` | Three packages moved from `1.26.3-16.el10_3.1.alma.3` to `1.26.3-16.el10_3.3.alma.1`, from `target-a-almalinux-10-appstream`. No key prompt came, because the keys were already in. `after` passed with ok=12, and `rpm -K` said digests and signatures OK for all three. |
| Errata survive the trip (2026-11-30) | The two rows above | The advisory came from the bundle's own `updateinfo`, and the upgrade by advisory worked. |

The captures are text, because nothing new shows in a browser. They are in the vault's screenshots notes for P1-F8-S1. The patch took 2 seconds on the pilot and downloaded about 706 KB.

### Proofs: the container pilot (P1-F8-S2)

The work is on issue [#174](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/174). The runs were on tgta-pilot02, bundle `target-a-2026.11-3`, at commit `9b7a917`, starting at 08:04 UTC on 2026-11-30. The re-run after the guard fix was at commit `edb596e`, at 13:25 UTC.

| Claim | Proof | What it asserts |
|---|---|---|
| The checks pass (2026-11-30) | `pilot_podman_checks.yml --limit tgta-pilot02`, run twice | Run 1 had ok=22, changed=2, failed=0, skipped=1. Run 2 was the same. The two changes are the pull and the removal. The skip is the dry-run message. |
| The pull used the bundle's digest (2026-11-30) | The same run | It pulled `10.77.0.140:5000/gitlab-runner-image@sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b`. That is the digest in `resolved.yaml`. |
| Podman and the tag agree (2026-11-30) | `podman image inspect`, and `skopeo inspect --no-creds` of tag `v19.6.1` | Both gave the digest above. |
| The image runs (2026-11-30) | `podman run --rm --network none ... --version` | It printed "Version: 19.6.1", Git revision `9afb29f8`, and OS/Arch `linux/amd64`. |
| An image the bundle lacks is refused (2026-11-30) | `podman pull 10.77.0.140:5000/library/busybox:latest` | It failed with "reading manifest latest in 10.77.0.140:5000/library/busybox: manifest unknown". The helper first confirmed no store name in `resolved.yaml` is `library/busybox`. |
| After the guard fix, the refusal holds (2026-11-30, 13:25 UTC) | The same playbook at `edb596e`: the helper now checks catalog ids and store names, and the refused name is `busybox` | All 22 tasks passed, with none failed. The pull of `10.77.0.140:5000/busybox:latest` failed with "manifest unknown". The helper first confirmed no catalog and no store name in `resolved.yaml` is `busybox`. |
| The pilot is left clean (2026-11-30) | Podman's image list, before and after | It was empty both times. |

The refusal row records a run that used the name `busybox` with a `library/` prefix. The registry names repos by catalog id, and an id has no slash, so that name could never exist there. After the run, the guard was changed to check catalog ids. The refused name is now `busybox`. The live check was then run again with `busybox`, and the row after it records that run.

The captures are text, in the vault's screenshots notes for P1-F8-S2: the first run and the second run.

### Proofs: the bootc upgrade (P1-F8-S3)

The work is on issue [#175](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/175). All times are UTC, on 2026-11-30, on tgta-pilot02. No import was running at any step. The older and newer images came from the newest imported bundle, `target-a-2026.11-4`.

**The spike decision (story AC1): GO for Option A, in place.** It ran from 14:02 to 14:05, through the PXE VM's Ansible, ad hoc. It changed nothing that lasts.

| Check | Result |
|---|---|
| Tags in target A's registry | `:stable` is `sha256:1dcb742a…` (`10.3-20261121`). `10.3-20261117` is `sha256:32d6ada8…`. |
| Pull of the older digest over TLS | It worked. |
| Packages that Ansible and SSH need | python3 3.12.16, sudo, openssh-server, podman 6.1.1, skopeo and bootc 1.17.1 are all there. |
| Firewall in the vendor image | nftables is there. firewalld is not. The pilot is exempt from the zone firewall (owner, 2026-11-27). |
| Vendor defaults that prep must override | The update timer is enabled. chrony points at `2.almalinux.pool.ntp.org`. The CA anchors folder is empty. |
| `bootc switch --mutate-in-place` alone | It failed with "Writing origin: Read-only file system (os error 30)". Nothing changed. |
| The same, inside `unshare -m` with `/sysroot` remounted read-write | It worked. `bootc upgrade --check` named `10.3.20261121.0` and `sha256:1dcb742a…`, with no certificate error. |
| The retarget back | It worked. The spec was `bootc/server:stable` again, booted `8c6c8802…`, nothing staged. The host's own `/sysroot` stayed read-only. |

**The live run.**

| Claim | Time | What it asserts |
|---|---|---|
| The console is a way back (N10) | 15:36 | Checked by proxy, not typed. The `labadmin` hash matches the lab secret, the account is unlocked and in `wheel`, and `getty@tty1` runs. |
| Prep is repeatable | 15:36 to 15:37 | `prep` run twice. Run 1 changed 7. Run 2 changed 0. |
| The switch to the older image works | 15:37:29 to 15:38:30 | `switch` staged `sha256:32d6ada8…`, checked the staged commit and rebooted. SSH was back in about a minute. |
| The vendor image trusts the lab CA | 15:38 to 15:39 | `post` and the `vendor` checks had no failed task. The enclave check names the pilot `EXEMPT`. |
| The pilot follows `:stable` | 15:39 to 15:40 | `retarget`. `bootc upgrade --check` offered the newer digest. |
| The upgrade works | 15:40:28 to 15:41:21 | `upgrade` ended on `sha256:1dcb742a…`. The pull took 9 s (22 layers, 339.7 MB), the deploy 2 s and the reboot about 20 s. |
| S2's checks still pass | 15:42 | `isolated.yml` and `pilot_podman_checks.yml` passed on the vendor image. Podman was 6.1.4. |
| The rollback works | 16:00:40 to 16:01:13 | `rollback` booted the older digest. Bootc's journal shows no pull. |
| A second upgrade needs no pull | 16:01 to 16:02:37 | `upgrade` staged the newer image from the local store. It ended on the newer digest, tracking `:stable`. |
| The end state holds | 16:03 | The `prep`, `vendor` and `upgraded` checks passed. |

- **Memory.** After the upgrade the pilot had 1,640 MB in total and 1,237 MB available, with no swap. Neither boot had an out-of-memory kill.
- **What `--check` prints.** `Update available for: docker://10.77.0.140:5000/almalinux-bootc-10.3:stable`, then `Version: 10.3.20261121.0` and `Digest: sha256:1dcb742a…`. The play asserts both lines.
- **The firewall.** `sc-enclave-nft.service` is still active on the vendor image. `/sbin/nft` is there, and the table `inet sc_enclave` loads, because the unit file lives in `/etc`. Only firewalld is gone, so the zone rules do nothing. The pilot's enclave rules are not gone.
- **skopeo** is in the vendor image, at `/bin/skopeo`.
- **The real status JSON matches the test fixtures.** Its one extra field is `status.readOnly`. No fixture changed.
- **The second upgrade pulled nothing.** After the rollback, the newer image still sat in the rollback slot. `bootc upgrade` then logged only "Staging image for deployment", and it staged the right digest. The play's pull-control step expects a pull, so it failed as the plan foresaw. The run used `-e bootc_pilot_pull_control=false`. The play now reads the rollback slot and skips that control when the newer image already sits there. It prints why. This skip was added after the live run. Unit tests prove it, and it has not run live yet.

The captures are text, in the vault's screenshots notes for P1-F8-S3.

### Proofs: OpenShift content (P1-F8-S5)

These ran on bundle `target-a-2026.11-4` on 2026-11-30, as part of issue [#176](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/176). Times are UTC. The bundle was imported at 13:44 UTC the same day.

| Claim | Proof | What it asserts |
|---|---|---|
| The deploy is repeatable | `import_station.yml --limit tgta-import01`, one `--check` and two applies | `--check --diff` gave ok=9, changed=2. Run 1 gave ok=11, changed=3, and it pulled the missing import images. Run 2 gave ok=10, changed=0. |
| The command and the tool are in place | `ocp_load_checks.yml --tags setup` | The wrapper is `root:root` 0755 at `/var/usrlocal/sbin/ocp-load`. The oc-mirror in the image is 4.22.22, the same as the bundle's. |
| A changed `isc.yaml` is refused | `ocp_load_checks.yml --tags negative`, before the first load | The result was `OCP_HASH_MISMATCH`, with "isc.yaml does not match its line in `BUNDLE-MANIFEST`". The wrapper exited 1. The store held 561 assets before and 561 after. |
| The load works | `ocp-load target-a-2026.11-4`, 16:35:08 to 16:35:47 | It took 39 seconds. The last line said `loaded`, with `"code": null` and `"images": 4`. The journal tag `sc-ocp-load` held the same line. The marker `ocp-loaded/target-a-2026.11-4.json` was written. |
| Both catalog digests are recorded | The same last line | `catalog_pinned` is `sha256:e977f335…`. `catalog_rebuilt` is `sha256:ab60b0ea…`. They differ, as the design says they must. |
| The cluster files are published | The same last line, then reads from `raw-hosted` with no login | The record lists three files: `cc-redhat-operator-index-sha256-ab60b.yaml`, `cs-redhat-operator-index-sha256-ab60b.yaml` and `idms-oc-mirror.yaml`. With `load-record.json`, all four files in `ocp-cluster/target-a-2026.11-4/ocp-operators/` gave HTTP 200. |
| The files name only target A's registry | The IDMS, the CatalogSource and `ocp_check.py` | Two IDMS sets send `registry.redhat.io/compliance` and `registry.access.redhat.com/ubi10` to `10.77.0.140:5000/ocp/...`. The CatalogSource image is `10.77.0.140:5000/ocp/redhat/redhat-operator-index:sha256-ab60b0ea…`. Only `10.77.0.140:5000` is named. |
| The load fits the host | Samples every second, and the container list | `MemAvailable` was 2,016 MB at the start and 1,957 MB at its lowest during the load. The work folder peaked at 10,212 MB, and it was removed after. Nexus was not restarted, and stderr was empty. |
| A second run changes nothing | `ocp-load` again, in a throwaway play on the lab copy | It exited 0 with `already-loaded` and `"images": 4`, in under a second. The store held 579 assets before and after. |
| The loaded checks pass | `ocp_load_checks.yml --tags loaded` | 9 `PASS`, failed=0. |
| A pilot reads every image by digest | `ocp_load_checks.yml --tags pilot --limit tgta-pilot02` | 7 `PASS`, failed=0. All four images came back by digest with no credentials, and each hashed to its digest. |

The four images sit in repositories under `ocp/`. Two are from `compliance`: the file-integrity operator's bundle and its operator image. One is the rebuilt catalog, `redhat/redhat-operator-index`. One is `ubi10/ubi-minimal`.

**AC8 is half proven.** The rollback test's snapshots read the `ocp/` repositories without error, before and after. One rollback run hit an index race that was already on main. It reported `ROLLBACK_INCOMPLETE`, though the store and alias were unchanged. It is filed as [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180). A rerun passed all 6 checks. The `record` check passed too, with 2 `PASS`. Bundle -4 was imported before the load, so its import is not the proof. The next real bundle import repeats it.

The captures are text, because nothing new shows in a browser. They are in the vault under P1-F8-S5: "01 ocp-load record", "02 cluster files" and "03 pilot reads by digest". The first holds the journal lines of the refusal, the load and the second run. The second holds the IDMS and the CatalogSource. The third holds a pilot's read of one image by digest.

## The runner install

**Status: built and proven on bundle `target-a-2026.11-4` (2026-11-30).** The install of `gitlab-runner-19.6.1-1` needs `tar`. Bundle `target-a-2026.11-3` has none. The bundle's metadata shows the runner lists `tar` as a requirement. No repo in that bundle holds a `tar` package. So the install waited for a new bundle.

Catalog change [#111](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/111) adds `tar` and `oniguruma` (which `jq` needs). It merged on 2026-11-30 as PR #172. After vetting and promotion, bundle -4 carried both.

All times are UTC, on 2026-11-30.

| Claim | Proof | What it asserts |
|---|---|---|
| Bundle -4 is in (13:44) | The import on tgta-import01 | The result was `imported`. |
| The setup holds on the new bundle (13:58) | `pilot_dnf.yml --limit tgta-pilot01`, then `pilot_dnf_checks.yml --tags repos` | The play had ok=17, changed=0. The check found 4 target-a repos from bundle `target-a-2026.11-4`, `gpgcheck=1`, keys pinned, and `repomd.xml` gave 200. |
| `tar` is in the store (13:59:09) | `dnf repoquery` with only the `target-a-*` repos | It found `tar-2:1.35-13.el10_2` in `target-a-almalinux-10-baseos`. |
| The runner installs from the store alone (13:59:11) | `sudo dnf install gitlab-runner-19.6.1-1` | dnf installed 68 packages, all from `target-a-*` repos. It took gitlab-runner and gitlab-runner-helper-images (526 MB) from `target-a-gitlab-runner-rpm`. Git, the perl modules and `tar-2:1.35-13.el10_2` came from BaseOS and AppStream. It ended with "Complete!" and rc=0. |
| The runner's service is off (13:59) | `systemctl disable --now gitlab-runner` | It returned rc 0. Nothing will register the runner. |
| The `runner` check passes (13:59:41) | `pilot_dnf_checks.yml --tags runner` | ok=8, changed=0, failed=0. It found gitlab-runner-19.6.1-1.x86_64 and gitlab-runner-helper-images-19.6.1-1.noarch. `gitlab-runner --version` says Version: 19.6.1, Git revision 9afb29f8. |
| The repos are still clean (13:59:47) | `--tags repos` again | ok=18, changed=0. |

The capture is `screenshots/P1-F8-S1/04-runner-install-bundle-4.txt` in the vault.

**What this teaches.** The closure checks upstream solve against the bootc images. Those images ship `tar`. So "closure passed" said nothing about a package-mode host. The import of bundle -3 passed closure, yet the runner could not have installed on the pilot. Only the pilot's own install proves closure for a package host. A lasting fix is a package-host baseline in the closure check. It is not in this story.

## The container pilot (P1-F8-S2)

The second pilot is tgta-pilot02, an image-mode (bootc) host. A service owner there pulls an approved image by its digest from target A's registry and runs it. An image the bundle does not carry must be refused.

**Why pilot02.** Podman and skopeo ship in the bootc image. Both the lab image and the vendor image carry them. The host trusts the lab CA on the lab image because the image holds it. On the vendor image, S3's prep step and `post` step add the CA (see the next section). Adding podman to tgta-pilot01 would pull a large set of packages into target A's dnf subset, for no gain. The story is about using containers, not installing podman.

```mermaid
flowchart LR
  subgraph IMP["Target A: tgta-import01"]
    RAW["raw-hosted<br/>bundles/&lt;bundle&gt;/resolved.yaml"]
    REG["docker-hosted :5000<br/>gitlab-runner-image"]
    ST["import state<br/>newest bundle"]
  end
  subgraph P2["tgta-pilot02"]
    POD["podman pull by digest<br/>podman run --network none<br/>podman pull busybox"]
  end
  PXE["bootc-lab-pxe<br/>pilot_podman_checks.yml<br/>pilot_images.py"]
  ST -->|"1 which bundle"| PXE
  PXE -->|"2 fetch resolved.yaml, from the pilot"| RAW
  PXE -->|"3 digest, ref, refused name"| POD
  POD -->|"4 pull, no login"| REG
  X["no image signature check<br/>no registry block-list<br/>Phase 2"]
  POD -.-> X
  classDef pending stroke-dasharray: 5 5
  class X pending
```

*Solid arrows are built and proven. The dotted box is what Phase 2 adds.*

**One playbook, run from the PXE VM.** `pilot_podman_checks.yml` acts on the new group `podman_pilots`, which holds tgta-pilot02. A later image-mode pilot needs only a line in that group. The play is read-only on the store. On the pilot it writes only podman's image store, and it removes what it pulled, even after a failed check.

**The bundle says which image.** The play does not hold a digest. It finds the newest imported bundle and fetches that bundle's `resolved.yaml` from the store. The fetch runs on the pilot. So it also proves the pilot trusts the store's certificate and can read without a login. The helper `pilot_images.py` reads the file. `image-ref` gives the ref and digest of the catalog's one image on `linux/amd64`. It fails if the catalog is missing or if there are two images on that platform. It also fails if the digest is not `sha256:` plus 64 hex characters.

**The newest-bundle task is shared.** S1's play used to hold the steps that read the import state. They moved to `lab/playbooks/tasks/pilot_bundle.yml`. S1's tasks import it, so S1 behaves as before, and both pilots agree on which bundle is newest.

**The checks.**

| Check | What it asserts |
|---|---|
| Pull by digest | `podman pull` of the registry's address, the catalog name and the digest succeeds. `podman image inspect` gives the same digest. |
| The tag agrees | `skopeo inspect --no-creds` of the tag the import set (`v19.6.1`) gives the same digest. A tag that disagrees means a bad import. |
| It runs | `podman run --rm --network none ... --version` exits 0 and prints the ref's version. |
| A missing image is refused | `podman pull` of `busybox:latest` from the registry fails, and the error says the image was not found. Another error, such as TLS, does not count. |
| Clean up | The pulled image is removed at the end. |

The owner's commands are in [the runbook](../04-runbooks/pull-an-approved-image.md).

**Key decisions for S2.**

- **The digest comes from `resolved.yaml`, not from the play.** The bundle is the one place that says which image is approved. The play cannot drift from it.
- **Every name is fully qualified.** Each reference starts with the registry's address, so podman's short-name list and `docker.io` never play a part. The registry is `10.77.0.140:5000`, because the pilots do not resolve lab names.
- **The refusal is a real refusal.** The helper's `absent-ref` first confirms that no catalog and no store name in `resolved.yaml` is `busybox`. The registry names repos by catalog id, so the catalog check is the one that counts. The pull must then fail with "not found", so a TLS or network error cannot pass as a refusal.
- **The tag is checked as well as the digest.** The pull by digest proves the registry holds the vetted bytes. The tag check proves the import tagged them correctly, which is what an owner who pulls by tag would get.
- **The run uses `--network none`.** The version check needs nothing from outside, and this shows the image runs with nothing more.
- **Podman's config is not changed.** Full names make a `registries.conf.d` drop-in unneeded. A drop-in that blocks other registries is Phase 2 hardening.
- **Dry run.** Under `--check`, the play reads the bundle and prints what it would pull. It pulls and runs nothing.

The live results are under "What was proven".

## The bootc upgrade (P1-F8-S3)

**Status: built and proven live on bundle `target-a-2026.11-4` (2026-11-30).** The same pilot, tgta-pilot02, moves from the lab's own image to the vendor AlmaLinux bootc image in target A's registry. It then follows the registry's `:stable` tag, upgrades with `bootc upgrade`, and rolls back. Nothing crosses and nothing comes from outside. The owner's steps are in [the runbook](../04-runbooks/upgrade-an-image-mode-host.md). The design is in [the story's spec](../superpowers/specs/2026-11-30-p1-f8-s3-bootc-upgrade-design.md).

```mermaid
flowchart LR
  subgraph IMP["Target A: tgta-import01"]
    RAW[("raw-hosted<br/>bundles/&lt;bundle&gt;/resolved.yaml")]
    REG[("docker-hosted :5000<br/>almalinux-bootc-10.3<br/>:10.3-20261117 = 32d6…<br/>:10.3-20261121 = 1dcb…<br/>:stable = 1dcb…")]
  end
  subgraph CTL["Control node: PXE VM"]
    PB["pilot_bootc.yml<br/>one tag per step"]
    PC["pilot_bootc_checks.yml<br/>read-only"]
    PI["pilot_images.py bootc-pair<br/>bootc_status.py"]
  end
  subgraph P2["tgta-pilot02"]
    ETC["host-local /etc<br/>certs.d CA, CA anchor, sshd drop-in,<br/>chrony.conf, timer masked"]
    D0["bootc/server<br/>8c6c8802 (before)"]
    D1["vendor 32d6… (older)"]
    D2["vendor 1dcb… (newer)"]
  end
  RAW -->|"older and newer digest"| PI
  PI --> PB
  PB -->|"1 prep"| ETC
  D0 -->|"2 switch to @32d6…, reboot"| D1
  D1 -->|"3 post: update-ca-trust"| D1
  D1 -->|"4 retarget to :stable, no pull"| D1
  D1 -->|"5 bootc upgrade, reboot"| D2
  D2 -.->|"6 bootc rollback, reboot, no pull"| D1
  D1 -->|"7 bootc upgrade, reboot"| D2
  REG -->|"TLS, no login"| D1
  REG -->|"TLS, no login"| D2
  PC -.->|"reads status and /etc"| P2
  X["no image signature check<br/>no registry block-list<br/>Phase 2"]
  P2 -.-> X
  classDef pending stroke-dasharray: 5 5
  class X pending
```

*Numbers are the order of steps. The dotted arrow from the newer image is the rollback. It uses the copy already on disk. The dotted box is what Phase 2 adds. Steps 1 to 7 are built and proven.*

**Why a plain switch is not enough.** bootc merges `/etc` three ways when the image changes. A file the host added or changed is kept. A file the lab image shipped and the host never touched takes the vendor's copy, or vanishes. `/usr` is the image, so anything the lab put there is gone. Three things would break: the lab CA, the sshd hardening and the update policy. So a prep step writes them into `/etc` first, where the merge keeps them.

**What prep writes.** All five are host-local files, so nothing secret enters the repo. The CA and the sshd hardening are copied on the host from files the lab image already holds.

| What | Where | Why |
|---|---|---|
| Registry CA for bootc, podman and skopeo | `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` | These tools read it here, so they don't depend on the system bundle. |
| CA for curl and Ansible | `/etc/pki/ca-trust/source/anchors/lab-ca.crt` | The `post` step runs `update-ca-trust` after the first vendor boot. The play does not rely on a boot-time rebuild of the trust, so `post` runs `update-ca-trust` itself. |
| sshd hardening | `/etc/ssh/sshd_config.d/41-pilot-local.conf` | A new name counts as a local addition, so the merge keeps it. Password login stays off. |
| Time source | `/etc/chrony.conf` | The vendor's pool is not reachable from the enclave. The file points at the lab's time source. |
| No surprise reboots | The update timer, masked in `/etc/systemd/system` | The vendor timer is enabled. A mask in `/etc` wins over it. The pilot must never upgrade and reboot on its own. |

Each file must show in `ostree admin config-diff`, or prep fails. A second run of prep changed nothing.

**One playbook, run from the PXE VM.** `pilot_bootc.yml` acts on the new group `bootc_pilots`, which holds tgta-pilot02. It has one tag per step, and a step run out of order stops with a clear message. `pilot_bootc_checks.yml` only reads. Both read the older and newer digest from the newest imported bundle's `resolved.yaml`, through `pilot_images.py bootc-pair`. No digest is typed in the files.

**The steps.** Each step asserts its digests before and after its reboot.

| # | Tag | What it does |
|---|---|---|
| 1 | `prep` | Writes the five items above. No reboot. |
| 2 | `switch` | `bootc switch` to the older vendor digest. It checks the staged commit, then reboots. |
| 3 | `post` | Rebuilds the system trust. Ansible's own call to the store must then work with system trust alone. |
| 4 | `retarget` | Points the host at `:stable`. It pulls and stages nothing. `bootc upgrade --check` must then offer the newer digest. |
| 5 | `upgrade` | `bootc upgrade`, a check of the staged commit, and a reboot. The newer image is booted and the older one is the rollback. |
| 6 | `rollback` | `bootc rollback` and a reboot. The older image is booted again, and bootc's journal shows no pull. |
| 7 | `upgrade` again | The same tag as step 5. The pilot ends on the newer image, tracking `:stable`. |

The deployment slots across the steps:

| After step | Booted | Rollback slot | Tracks |
|---|---|---|---|
| Before | `bootc/server` 8c6c8802… | `bootc/server` 42c51a5c… | `10.77.0.10:5000/bootc/server:stable` |
| 2 | vendor 32d6… | `bootc/server` 8c6c8802… | the 32d6… digest |
| 4 | vendor 32d6… | `bootc/server` 8c6c8802… | `:stable` |
| 5 | vendor 1dcb… | vendor 32d6… | `:stable` |
| 6 | vendor 32d6… | vendor 1dcb… | `:stable` |
| 7 | vendor 1dcb… | vendor 32d6… | `:stable` |

After step 5, the `bootc/server` deployment is gone. bootc keeps only a booted, a rollback and a staged slot.

**The checks.** Each tag runs after its step.

| Tag | What it asserts |
|---|---|
| `prep` | The five local items exist and are in the config diff. The timer is masked. |
| `switched` | The older digest is booted. `skopeo inspect --no-creds` reads the follow ref, which only the `certs.d` CA can make pass at that point. |
| `vendor` | System trust alone fetches `resolved.yaml`. The timer is masked. `sshd -T` shows passwords off. sshd and chronyd run. It records the state of `sc-enclave-nft.service`. |
| `retargeted` | The spec is `:stable`, the older digest is booted, and nothing is staged. |
| `upgraded` | The newer digest is booted and the older one is the rollback. |
| `rolledback` | The older digest is booted and the newer one is the rollback. |

Every status tag reads `bootc status --format=json`, never the text form, which changes between bootc releases. Each tag also compares the store's tag for the digest it expects. The status tags describe the state after one step. At the end state only `prep`, `vendor` and `upgraded` still hold. So nobody runs the checks untagged after the last upgrade.

**Key decisions for S3.**

- **Option A: stay in place on the vendor image.** The bundle already carries the vendor image at two digests, so one bundle is enough. The lab's own `bootc/server` build waits for P3-F6. The pilot stays on the vendor image afterwards, because the lab registry at `10.77.0.10` sits outside target A.
- **The retarget runs in a private mount namespace.** On a booted host `/sysroot` is read-only, so `bootc switch --mutate-in-place` alone fails. The retarget runs `unshare -m`, remounts `/sysroot` read-write inside it, and runs the switch. That is what bootc's own switch and upgrade do before they write. A fresh Kickstart install was the fallback, and it was not needed.
- **Why the retarget is a separate step.** `bootc upgrade` rereads the tag the host follows. A switch to a digest would make the upgrade do nothing. Step 4 rewrites only the tracked ref, as Kickstart's `--target-imgref` does. Step 5 then pulls what the import put on `:stable`, the same path a production host takes after each import.
- **Nothing is retagged on the target.** The import moves `:stable` to the catalog's highest version. Moving it by hand would write to the store from inside the target.
- **The pilot is exempt from the zone firewall.** The owner's 2026-11-27 exemption stands, and `enclave_firewall_exempt: true` is in the pilot's host vars. firewalld is gone on the vendor image, so the zone rules do nothing. nftables is there, and `sc-enclave-nft.service` is still active with the `inet sc_enclave` table loaded. Only the `switch` step may lose the firewall, and it says so. The `upgrade` step fails when the staged image lacks `/usr/sbin/nft` and the running host has nftables. It also fails when a host with both firewalld and nftables loses any firewall file. Every firewall check reads the host and types no answer.
- **The staged files are read from the commit.** The staged deployment's folder may not exist before the reboot, because ostree finishes the checkout at shutdown. The checks use `ostree ls` on the staged commit for python3, sudo and sshd.
- **The no-pull proof can't pass while proving nothing.** The step records the time with `date +%s` and reads the journal with `--since @<epoch>`. It checks the journal is persistent. Both journal reads add `-t bootc`, because Ansible logs each command line, pattern included, so an unscoped read matched itself. The pull pattern is `Pulling new image|layers needed|Successfully imported image`. With `-t bootc`, two of those lines match.
- **An upgrade to an image bootc already holds pulls nothing.** The positive control for the pattern would fail in that case. The play now skips the control when the newer digest sits in the rollback slot, and prints why. The live second upgrade ran with the control switched off by hand. The skip itself is proven by tests only and has not run live.
- **The update timer stays masked.** An unplanned upgrade and reboot of a pilot would break later proofs. The runbook says how an owner opts in.
- **The 10.4 note.** The catalog id holds the minor release, so 10.4 will be a new repository with its own `:stable`. Each host then needs one `bootc switch` per minor release. That is a stated choice, and a reasonable control point.
- **`host_checks.yml` expects the new image on this host.** Only tgta-pilot02 sets `host_expected_image`, to the store's `:stable`. No other host's check changed. Run `isolated.yml --limit tgta-pilot02` only after the retarget.

**Recovery.** If the vendor image fails to boot, open the pilot's console in Hyper-V. GRUB lists both deployments. Pick the older one, and run `bootc rollback` once it is up. The last resort is a PXE reinstall from `bootc/server:stable`. There is no automatic rollback on the vendor image, because the lab's health check lived in the lab image's `/usr`. This path was designed and not exercised in the lab.

## OpenShift content served from target A's registry (P1-F8-S5)

**Status: built and proven live on bundle `target-a-2026.11-4` (2026-11-30).** `ocp-load` runs oc-mirror in disk-to-mirror mode on tgta-import01, with no route out. It loads the bundle's OpenShift archive into target A's registry. It then checks the cluster files and every image, and it publishes the files. The operator's steps are in [the runbook](../04-runbooks/load-openshift-content.md). The design is in [the story's spec](../superpowers/specs/2026-11-30-p1-f8-s5-openshift-serve-design.md).

A cluster can't use a plain image list. It needs the operator catalog, the bundle and its related images. It also needs settings that send its pulls to the local registry. Disk-to-mirror makes all of that from the archive.

```mermaid
flowchart TB
  subgraph IMP["tgta-import01, no route out"]
    LOCK["import lock<br/>shared with import-bundle"]
    MARK["imported marker<br/>written by import-bundle"]
    RAW[("raw-hosted<br/>ocp/&lt;bundle&gt;/ocp-operators/<br/>tar, isc.yaml, images.txt<br/>bundles/&lt;bundle&gt;/BUNDLE-MANIFEST")]
    subgraph C["import-tools container, with oc-mirror 4.22.22"]
      F["1 fetch and hash<br/>against BUNDLE-MANIFEST"]
      D["2 dry run<br/>mapping equals images.txt"]
      M["3 disk-to-mirror push"]
      K["4 check the cluster files<br/>only 10.77.0.140:5000"]
      S["5 read each image back<br/>by digest"]
      P["6 publish the files,<br/>then the record, then the marker"]
    end
    REG[("docker-hosted :5000<br/>ocp/compliance/...<br/>ocp/redhat/redhat-operator-index<br/>ocp/ubi10/ubi-minimal")]
    OUT[("raw-hosted<br/>ocp-cluster/&lt;bundle&gt;/ocp-operators/<br/>idms, cs, cc, load-record.json")]
    LOADED["ocp-loaded marker"]
    J["journald, tag sc-ocp-load"]
  end
  OP["operator<br/>ocp-load &lt;bundle&gt;"]
  PIL["tgta-pilot02<br/>skopeo inspect, no login"]
  CL["a cluster owner<br/>applies the files<br/>not built in the lab"]
  OP --> LOCK --> MARK --> F
  RAW --> F
  F --> D --> M
  M -->|"push"| REG
  M --> K --> S
  REG -->|"read back"| S
  S --> P
  P --> OUT
  P --> LOADED
  P --> J
  PIL -->|"by digest"| REG
  OUT -.->|"later"| CL
  classDef pending stroke-dasharray: 5 5
  class CL pending
```

*Numbers are the order of steps. Every solid arrow is built and proven live. The dashed box is the cluster owner's part, which the lab does not have.*

**One command, after the import.** `ocp-load <bundle>` runs on tgta-import01, as root, through `sudo`. It lives in `/var/usrlocal/sbin` because bootc's `/usr` is read-only. A host wrapper takes the import's lock, starts the container and puts the last output line in the journal. The container runs `ocp_load.py`, which calls the pure checks in `ocp_check.py`.

**It loads only an imported bundle.** The bundle's marker from `import-bundle` must exist. Otherwise the result is `OCP_NOT_IMPORTED`. A bundle that failed or rolled back never reaches the registry.

**What it reads.** The archive comes from `raw-hosted`, where the import put it, and not from the media. Disk-to-mirror writes into its source folder, and the media is read-only. The code hashes `isc.yaml` and `images.txt` first, then each `mirror_*.tar`, against `BUNDLE-MANIFEST`. A bad small file stops the run before the 5 GB tar is fetched.

**The checks after the push.**
- **The plan.** The dry run's mapping must equal `images.txt`. After the push, the set of images must equal it too, with the pinned catalog swapped for the rebuilt one.
- **The cluster files.** Each mirror field must start with `10.77.0.140:5000/ocp/`. Every `source` must be a vendor repository that `images.txt` names. A wider scan checks every string that looks like an image reference. An unknown file or kind fails.
- **The catalog.** oc-mirror never pushes the pinned catalog. It pushes a rebuilt one, under a tag that holds the rebuilt digest, such as `sha256-ab60b0ea…`. The rebuilt digest comes from the bundle's `bundle-manifest.json`. The CatalogSource must lead to it.
- **The images.** The code reads the bundle and related images from the rebuilt catalog's own entries. Each one is read by digest with `skopeo inspect --raw`, and its bytes must hash to that digest.

**What the registry holds.** One shared prefix, `ocp/`, with the vendor's path kept. For example, `registry.redhat.io/compliance/openshift-file-integrity-operator-bundle` becomes `10.77.0.140:5000/ocp/compliance/openshift-file-integrity-operator-bundle`. In the lab, the store held 561 assets before the load and 579 after, with 19 in `docker-hosted`. The `.sig` tags that oc-mirror pushes are in the store too.

**Every result.** The last line is one JSON record. `result` is `loaded`, `already-loaded`, `refused` or `failed`. A refusal or failure carries a code. The codes are `OCP_BUSY`, `STORE_DOWN`, `OCP_NOT_IMPORTED`, `OCP_NO_SPACE`, `OCP_VERSION_MISMATCH`, `OCP_HASH_MISMATCH`, `OCP_PLAN_MISMATCH`, `OCP_MIRROR_FAILED`, `OCP_FOREIGN_HOST`, `OCP_FOREIGN_MIRROR`, `OCP_CATALOG_MISMATCH`, `OCP_IMAGE_MISSING`, `OCP_PUBLISH_FAILED` or `OCP_ROLLBACK_INCOMPLETE`. [The runbook](../04-runbooks/load-openshift-content.md) says what each one means.

**The checks.** `ocp_load_checks.yml` has one play for the store and one for a pilot. Each tag runs at its step.

| Tag | When | What it asserts |
|---|---|---|
| `setup` | Any time | The wrapper is in place at 0755. The oc-mirror in the image is the release the bundle was built with. |
| `negative` | Before the first load | A copy of `isc.yaml` with one changed byte is refused with `OCP_HASH_MISMATCH`. The store is unchanged. It skips itself once the bundle has a loaded marker. |
| `loaded` | After the load | The newest journal line says `loaded` or `already-loaded`, and its fields match the manifest. The published files pass `ocp_check.py` again on the control node. |
| `pilot` | After the load, on tgta-pilot02 | The pilot reads the published record with no login. Each image answers by digest, and its bytes hash to that digest. |

**Key decisions for S5.**

- **A separate command.** A failed OpenShift load must never roll back the packages and images that the pilots use. So `ocp-load` runs after `import-bundle` and shares its lock. The wrapper is the lock's only owner. A second lock inside the container would wait on its own parent.
- **One shared prefix, `ocp/`.** The IDMS is then the same for every bundle. By the design's reasoning, a changed IDMS can restart the nodes of a real cluster in turn. So a prefix for each bundle could restart them for each bundle. The lab has no cluster, so this was not tested. Images are pulled by digest, so two bundles never clash.
- **Load from `raw-hosted`, not the media.** Disk-to-mirror writes a `working-dir` into its source folder. The media is mounted read-only and only while the import runs. A copy in the store also lets a load run again later.
- **Publish last.** The cluster files go to `raw-hosted` only after every check passes. The record follows, and the marker comes last. Nothing points at pushed content until then. The files sit in `ocp-cluster/<bundle>/`, beside and not inside the import's own `ocp/<bundle>/` folder, so each clean-up stays simple.
- **The files are kept as oc-mirror wrote them.** The record names the pinned and the rebuilt catalog digest, each for what it is.
- **No delete by digest.** A failed load deletes no image. The content is shared with earlier bundles, and a delete could break one that works. The load writes a snapshot of every `ocp/` tag first. After a failure, a moved tag is set back to its old digest. A new tag that is not itself a digest is deleted by its component id.
- **A foreign host in the log fails the run.** The rule is the build's own: Red Hat's names are allowed only as image names, never as `https://` URLs. The enclave has no route out, and the log names an image's registry, not where the bytes came from.
- **The import's snapshot skips an empty `ocp/` component.** The next `import-bundle` reads every repository, `ocp/...` included. A guard in `Store.tags()` skips a component with no manifest asset, but only under `ocp/`. The import also refuses the bare catalog id `ocp`.
- **One catalog.** Phase 1 has one, `ocp-operators`, so the code takes no catalog option and the marker is keyed by bundle alone.
- **The container's memory cap is 1,900 MB.** It is the spike's peak plus 300. The spike found that most of that peak was page cache. The live load kept `MemAvailable` at 1,957 MB or more.

## The Gate 1 walk (P1-F8-S4)

**Status: built and ran live on 2026-11-30.** The walk follows one file that tgta-pilot01 installed, and one image that tgta-pilot02 booted, back to the vendor. It has 16 links. Each link compares a hash, a digest or a commit with the next link's value. A name match never counts.

**Every `PASS` is a hash match on an unsigned chain.** It shows that records agree. It doesn't show who wrote them. Signing is Phase 2. The walk does not declare Gate 1 passed. A person does that, and Joe declared it on 2026-12-04 (see [Gate 1 declared](#gate-1-declared-2026-12-04)).

| Link | What it checks | Where it reads |
|---|---|---|
| L1 | One package owns the file, and the file's hash matches the package | tgta-pilot01 |
| L2 | A copy of the package, downloaded from target A's store, hashes the same as the installed one | tgta-pilot01 and the store |
| L3 | The bundle that served the install, matched by time | tgta-import01 |
| L4 | The sealed bundle's lock holds the package | The bundle and vet-git01 |
| L5 | The manifests merge requests that put the package in the lock | vet-git01 |
| L6 | Three copies of the vetting record agree: the bundle's, the approved copy and the vetting branch's | vet-store01 and vet-git01 |
| L7 | The acquisition record that crossed in | vet-store01 |
| L8 | The vendor's GPG key is the catalog's pinned key | vet-git01 |
| B1 to B8 | The same eight links for the image tgta-pilot02 booted, ending at the vendor's cosign key | The same hosts, and the registry |

**L3 and B3 are matched by time.** dnf keeps no record of which bundle served an install, and no hash can prove it. For L3, the walk picks the last import that moved `current` before the install time. For B3, it picks the first import that loaded the image. These are the two weaker links, and the runbook says so.

**What the walk reads.** The pilots, the import journal and markers on tgta-import01, target A's store and registry, and the two vetting hosts. It writes nothing into any store, repo or host. It saves what each host prints into a facts folder, and `trace_chain.py` checks the folder link by link. A snapshot of the store and the branch heads is taken before and after, and the two must match. The one thing it writes outside the facts folder is a temp folder on tgta-pilot01, which it removes.

**How it is run and checked.** `lab/playbooks/gate1_trace.yml` makes the reads and prints one `PASS` or `FAIL` line per link. It exits non-zero on any `FAIL`. The runbook [Walk the Gate 1 chain by hand](../04-runbooks/gate-1-trace.md) lets an auditor repeat every link with plain commands. The commands are in [lab/README.md](../../lab/README.md), step 29.

### Proofs: the Gate 1 walk (P1-F8-S4)

These ran on 2026-11-30, as part of issue [#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183). Times are UTC.

| Claim | Proof | What it asserts |
|---|---|---|
| The chain is intact for an installed file | `gate1_trace.yml -e trace_file=/usr/sbin/nginx`, walk 3, from 20:23:42 | It printed `TRACE OK 16/16 links  unsigned chain (Phase 1)`. |
| The walk changes nothing | The same run | The store snapshot and branch heads before and after compared `SAME`. |
| A broken chain fails | The same play on `/etc/yum.repos.d/target-a.repo`, a file no package owns | It printed `FAIL` on L1 and one `SKIP` line, and exited 2. |
| The runbook matches the play | A by-hand walk of L1 to L8 with the runbook | Every value matched the play's. |

The chain it walked: `/usr/sbin/nginx` is owned by nginx-core 1.26.3-16.el10_3.3.alma.1. It came from bundle `target-a-2026.11-3`, matched by time. It entered the lock at manifests commit `3e7e6bc5`, in merge request !15. The vetting record was approved by root on 2026-11-29. The acquisition record was checked by gpg against the catalog's pinned AlmaLinux key. The bootc pilot's image adds B1 to B8, and they end at the vendor's cosign key.

The first two live runs failed, and both were fixed. The first used the wrong download name prefix and the wrong catalog path, which is `catalog/entries` (commit `fdc62e5`). The second saved a literal `\n` in its facts under ansible-core 2.22 (commit `615341f`). Walk 3 was the first clean run.

### Gate 1 declared (2026-12-04)

Joe declared Gate 1 on 2026-12-04, and Phase 1 is done. Every Phase 1 story had merged by then. The record is the 2026-11-30 walk above, plus the close-out stories PC-F1-S1 to S4. The last stories merged on 2026-12-04: PC-F1-S1 (PR #207), S2 (PR #208), S3 (PR #214) and P1-F1-S10, Renovate (PR #215).

Two things carry into Phase 2. One is F1-S8's AC8, a live proof against a real upstream release, tracked in [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151). The other is the `phase-2` issues. The walk stays an unsigned chain, so signing is still Phase 2 work.

**A real vendor release on target A: GitLab EE 19.6.2 ([#216](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/216)).** The same day, one real release went from Renovate's merge request to target A. Times are UTC.
- **DMZ and vetting.** Renovate pipeline 321 opened DMZ merge requests !43 (the RPM) and !44 (the image). Acquire runs 235 and 236 sealed the drops. Import merge requests !48 and !49 started vetting. Page [07](07-promote.md) covers the approvals, jobs 1430 and 1454.
- **Manifests.** The bot found nothing to change, because GitLab EE was not in the target A manifest. Owner merge request !19 added both entries, with a lock built by hand from the bot's resolver code. `check-lock` passed. This gap is [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223).
- **Bundle.** Build job 1483 sealed bundle `target-a-2026.12-1`. Playing `write-media` job 1469 with `BUNDLE` set worked at 16:31. The bundle held 293 files and 10.3 GB.
- **Import.** The import on target A ran from 16:32:56 to 16:44:56. It ended with 5 repos, 118 RPMs and 4 images.
- **Pilots, read only.** tgta-pilot01 downloaded the RPM from the local store. The hash matched the vetted SHA-256, and `rpmkeys --checksig` passed in a private rpm database, as non-root. tgta-pilot02 inspected the image by digest, and it matched the lock. Nothing was installed, by Joe's choice.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Who runs it | Ansible on the PXE VM sets up the host. The owner then runs `dnf` on it. | Configuration management installs the repo file and the keys from the catalog. The owner runs `dnf`. |
| Keys | From the bundle, checked against the catalog's pin. | The same. A signed bundle (Phase 2) adds a check on the bundle itself. |
| Reads | Anonymous, limited to a read-only role. | The same, or an account per host if the enclave's rules need one. |
| Trust in the store's certificate | The lab CA is put in the system trust store. | The enclave's own CA. |
| The OS | AlmaLinux 10.3. | RHEL 8, 9 and 10. RHEL 8 and 9 have module streams, so modules can be tested on them. |
| Closure proof | A real install on the pilot. | The same, on a host of each kind that the target has. |
| Images | Anonymous pull by digest from the store's registry at `10.77.0.140:5000`. | The same, from the enclave's own registry name, or an account per host if the enclave's rules need one. |
| Image trust | The digest from the bundle. No signature is checked yet. | A signed image, checked on the host, once Phase 2 adds signing. |
| Podman's config | Unchanged. Every name is fully qualified. | A drop-in that allows only the local registry, set by configuration management. |
| Image-mode host's image | The vendor AlmaLinux bootc image, from target A's registry. The pilot follows `:stable`. | The program's own image, built and carried through the chain (P3-F6), or the vendor image. |
| Host-local `/etc` | A prep play writes the CA, the sshd hardening, chrony and a masked timer before the switch. | Configuration management owns the same files. A host that changes image lineage keeps them. |
| Upgrade timing | The update timer is masked. The owner upgrades by hand and reboots. | A policy sets when the timer runs, and the owner opts in. |
| Host firewall | The pilot is exempt from the zone firewall (owner, 2026-11-27). The enclave's nft unit is still active. | Every host has the enclave's zones, or a recorded exemption. |
| OpenShift registry | `ocp-load` pushes into `docker-hosted` on tgta-import01 under `ocp/`, with oc-mirror 4.22.22. | The same, into the enclave's own registry and name. Its address must match the IDMS's mirrors. |
| Cluster files | Published to `raw-hosted`, and read with no login. Nothing applies them. | A cluster owner applies the IDMS and the CatalogSource, and the cluster trusts the registry's CA. |
| The Gate 1 walk | The play runs from the PXE VM and reads every host, including the two vetting hosts. | An auditor runs the runbook by hand, or a read-only account runs the play. Signed records (Phase 2) turn each hash match into a proof of who wrote it. |
| Load timing | The operator runs it after the import, in a quiet window. It needs about 10 GB of scratch space. | The same, with the memory and disk of the production station. |

## Limits and open items

- **Modules are not testable on EL10.** No `repomd.xml` in the bundle lists module data, and `dnf module list` printed only a deprecation warning. The risk "errata and module data survive" is half proven: errata yes, modules no. A RHEL 8 or 9 host would be needed, and the lab had none on 2026-11-30.
- **Images are not signed.** The bundle carries no image signatures. Vetting checked the digest, and the pull proves it. Image signing is Phase 2.
- **Nothing stops a pull from another registry.** The pilot has no route out, and every name is fully qualified. A podman drop-in that blocks other registries is Phase 2 hardening. A pull by tag also works. Only the runbook says to use the digest.
- **Only one image-mode host.** The play acts on the group `podman_pilots`, and tgta-pilot02 is its one member. The check pulls and runs one image, the runner. It does not register it.
- **A running import moves the tags.** Run the container checks only after `import-bundle` reports `imported`.
- **No image signature is checked on the pilot (S3).** bootc doesn't enforce `policy.json` unless asked, and the bundle carries no signatures. The guard is the digest check against `resolved.yaml`. Vetting checked AlmaLinux's cosign signature. A host check needs the image index and its signature in the bundle, and that is Phase 2.
- **No registry block-list (S3).** The pilot has no route out, and every name is fully qualified. A drop-in that blocks other registries is Phase 2.
- **No health check or automatic rollback (S3).** They lived in the lab image's `/usr`. A vendor image that fails to boot needs the console.
- **The update timer stays masked (S3).** Unattended upgrades are not proven. The runbook says how an owner opts in.
- **A later AlmaLinux build is unproven.** The proof used two builds that were already in bundle -4. When a later bundle moves `:stable`, a plain `bootc upgrade` with no retarget should patch the pilot. Record it when it happens.
- **The lab image's extras were not carried (S3).** cloud-init, hyperv-daemons, qemu-guest-agent, jq and ipmitool came from the lab image. The vendor image may not ship them, and the pilot's checks need none.
- **One image-mode pilot, and a 10.4 move is manual (S3).** A new minor release needs one `bootc switch` on each host.
- **The closure check still solves against bootc images.** A package-host baseline is the lasting fix.
- **No cluster applies the files (S5).** The lab has no OpenShift cluster, so nothing applies the IDMS or the CatalogSource. The files are checked as text and as pulls. A CRC or SNO cluster is a stretch item.
- **Signatures are not checked on target A (S5).** The `.sig` tags are in the registry, but nothing reads them. Image signing is Phase 2.
- **The next import repeats the AC8 proof (S5).** The rollback test's snapshots read the `ocp/` repositories without error. Bundle -4 was imported before the first load, so only the next bundle's import tests it for real.
- **The rollback test can hit an index race (S5).** One live run reported `ROLLBACK_INCOMPLETE` while the store was unchanged. It was on main already, and it is issue [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180).
- **The operator's command was not run as typed (S5).** The live run used `systemd-run --unit=... --collect`, because Ansible has no terminal. The runbook shows `--wait --pty`.
- **One catalog, and no `current` alias (S5).** The code fixes the catalog at `ocp-operators`. The newest bundle with a `load-record.json` is the current one.
- **The Caddyfile fix was narrow.** Other drift on tgta-import01 stays unseen until the whole `nexus.yml` runs. As of 2026-11-30, a dry run of it can't finish, because of `tasks/lab_tls_cert.yml`.
- **The walk is unsigned (S4).** Every `PASS` is a hash match, and it shows that records agree. It doesn't show who wrote them. Signing is Phase 2.
- **L3 and B3 are matched by time (S4).** No hash proves which bundle served an install. The runbook says so at each link.
- **The walk needs vetting access (S4).** L5, L7 and L8 read the vetting hosts, and so do B5, B7 and B8. A reader inside target A can't do them in production.
- **One file per run (S4).** `trace_file` names one file on tgta-pilot01. A pass shows the chain is intact. It is not a safety rating, so the vetting record still holds the findings.
- **GitLab EE 19.6.2 was not installed on a pilot (2026-12-04).** Joe chose not to. The pilots only checked the downloaded RPM and the image digest.
- **Only one host.** The plays act on the group `package_mode`, and tgta-pilot01 is its one member. A second host has not been tried.
- **The lab copy needs exec bits.** A `git archive` made on Windows drops the exec bit on `lab/**/*.sh`. Run `bash lab/run-tools.sh`, or `chmod +x` the scripts in the lab copy.
- **`dnf` output is parsed.** The checks read `dnf repolist -v`, `dnf updateinfo list`, `dnf module list`, `dnf history list` and `dnf history info`. They matched on the first try with dnf4. A move to dnf5 may need a fix to the patterns.

## Where the code is

| What | Path at `main` |
|---|---|
| The setup play | `lab/playbooks/pilot_dnf.yml` |
| The checks | `lab/playbooks/pilot_dnf_checks.yml` |
| The shared repo-list tasks | `lab/playbooks/tasks/pilot_repo_list.yml` |
| The repo file template | `lab/playbooks/templates/target-a.repo.j2` |
| The helper: repo list, key check, advisory check | `lab/playbooks/files/pilot_repos.py` |
| The helper's tests | `lab/playbooks/files/tests/test_pilot_repos.py` |
| The store address, repos, advisory pair and runner settings | `lab/inventory/group_vars/package_mode.yml` |
| The owner's runbook | `docs/04-runbooks/patch-a-dnf-host.md` |
| Run guide | `lab/README.md`, step 25 |
| The newest-bundle tasks, shared by both pilots | `lab/playbooks/tasks/pilot_bundle.yml` |
| The container checks (S2) | `lab/playbooks/pilot_podman_checks.yml` |
| The helper: image to pull, refused name (S2) | `lab/playbooks/files/pilot_images.py` |
| The helper's tests (S2) | `lab/playbooks/files/tests/test_pilot_images.py` |
| The catalog, platform and refused name (S2) | `lab/inventory/group_vars/podman_pilots.yml` |
| The service owner's runbook (S2) | `docs/04-runbooks/pull-an-approved-image.md` |
| Run guide (S2) | `lab/README.md`, step 26 |
| The bootc change play, one tag per step (S3) | `lab/playbooks/pilot_bootc.yml` |
| The bootc read-only checks (S3) | `lab/playbooks/pilot_bootc_checks.yml` |
| The bootc status helper (S3) | `lab/playbooks/files/bootc_status.py` |
| The bootc tests (S3) | `lab/playbooks/files/tests/test_bootc_status.py` and `lab/playbooks/files/tests/test_bootc_play.py` |
| The bundle's older and newer image: `bootc-pair` (S3) | `lab/playbooks/files/pilot_images.py` |
| The shared bootc tasks (S3) | `lab/playbooks/tasks/bootc_pair.yml`, `bootc_expect.yml`, `bootc_firewall_fact.yml`, `bootc_staged_checks.yml`, `bootc_prep_done.yml` and `bootc_store_digest.yml`, all in `lab/playbooks/tasks/` |
| The pilot's settings: catalog, follow ref, local files (S3) | `lab/inventory/group_vars/bootc_pilots.yml` |
| The pilot's expected image and firewall exemption (S3) | `lab/inventory/host_vars/tgta-pilot02.yml` |
| The owner's runbook (S3) | `docs/04-runbooks/upgrade-an-image-mode-host.md` |
| Run guide (S3) | `lab/README.md`, step 27 |
| The pure checks: plan, cluster files, catalog (S5) | `lab/import-station/ocp_check.py` |
| The load: oc-mirror run, tag put-back, publish (S5) | `lab/import-station/ocp_load.py` |
| The host wrapper, which holds the import lock (S5) | `lab/playbooks/templates/ocp-load.sh.j2` |
| The deploy of the wrapper and its image (S5) | `lab/playbooks/import_station.yml` |
| The checks: setup, negative, loaded, pilot (S5) | `lab/playbooks/ocp_load_checks.yml` |
| The guard for `ocp/` repositories in the import's snapshot (S5) | `lab/import-station/store.py` and `lab/import-station/import_bundle.py` |
| The tests (S5) | `lab/import-station/tests/test_ocp_check.py`, `test_ocp_load.py`, `test_ocp_store.py`, `test_ocp_import_guard.py`, `test_ocp_image.py`, `test_ocp_play.py`, `test_ocp_vars.py` and `test_ocp_wrapper.sh` |
| The operator's runbook (S5) | `docs/04-runbooks/load-openshift-content.md` |
| Run guide (S5) | `lab/README.md`, step 28 |
| The Gate 1 walk play (S4) | `lab/playbooks/gate1_trace.yml` |
| The walk's checker, which reads the facts folder link by link (S4) | `lab/playbooks/files/trace_chain.py` |
| The checker's tests (S4) | `lab/playbooks/files/tests/test_trace_cli.py`, `test_trace_host.py`, `test_trace_image.py` and `test_trace_vet.py`, and the play's and runbook's tests, `test_gate1_play.py` and `test_gate1_runbook.py` |
| The auditor's runbook (S4) | `docs/04-runbooks/gate-1-trace.md` |
| Run guide (S4) | `lab/README.md`, step 29 |

See also: [README.md](README.md) (overview), [06-target-a-store.md](06-target-a-store.md) (the store the pilot reads), [05-lab-and-operations.md](05-lab-and-operations.md) (the hosts and the quiet windows).
