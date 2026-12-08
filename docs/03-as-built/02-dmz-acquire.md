# 02. DMZ acquire

Stage two: the DMZ GitLab, the fresh-container runner, acquisition records, the drop pushed to the intake, and change-only acquiring.

## What it's for

Pulling software by hand leaves room for mistakes. A person could skip a signature check, or take a file from a mirror instead of the vendor. A long-lived download host could carry leftovers between jobs. A hand pull could leave no trail.

Acquiring in the DMZ removes those risks. Every pull follows the reviewed catalog in a clean container. The vendor's own proof is checked before a file is kept. Each file leaves with a record of what was checked.

The [DMZ](../06-reference/glossary.md#dmz) is the zone with internet access. It holds no signing keys or system manifests. A [drop](../06-reference/glossary.md#drop) is one folder of checked files, their records and a hash list. The DMZ pushes it to the intake in the vetting enclave.

## How it works

```mermaid
flowchart LR
  V["Vendor sources"]
  subgraph DG["dmz-git01: DMZ GitLab, no uplink"]
    CAT["catalog project<br/>working home of the catalog"]
    ACQ["acquire project<br/>pipeline code, sent branch"]
  end
  subgraph AQ["acquire01: uplink, rootless runner"]
    JOBS["six jobs, one at a time,<br/>each in a fresh container:<br/>oci, rpm, raw, feed, ocp, catalog"]
  end
  IN["Intake in the vetting enclave<br/>write-only (page 03)"]
  CAT -- "merge to main starts a run" --> ACQ
  ACQ -- "queues jobs" --> JOBS
  JOBS -- "clone catalog main<br/>with the job token" --> CAT
  V --> JOBS
  JOBS -- "files and records,<br/>then SHA256SUMS last" --> IN
  JOBS -. "pins written after the seal" .-> ACQ
```

![A passed acquire pipeline on dmz-git01, with fresh-container and unit-tests, then acquire-oci, acquire-ocp, acquire-raw and acquire-rpm](img/02-acquire-pipeline.png)

*A scheduled acquire pipeline (#132) on dmz-git01, captured for P1-F2-S6 on 2026-11-24. Later stories changed the pipeline, so this shows its shape then, not at `main`.*

**The forge.** dmz-git01 runs GitLab CE from the same playbooks as the enclave's GitLab, with its own settings and secrets. Its `catalog` project is the catalog's working home. Its pipeline runs the unit tests, `validate_catalog.py` and `check_closure.py`, and a merge needs a passing pipeline. Its `acquire` project holds the pipeline and code. On both, `main` takes no direct push and only Maintainers merge.

**The runner.** acquire01 is the one DMZ host with internet. Its runner is rootless, locked to the `acquire` project, and takes jobs from protected branches only. It runs one job at a time and allows one image, as an image or a service. It pulls no images at job time and keeps no cache. A job that asks for another image is refused.

**The pipeline.** A run starts from the nightly schedule (02:00 UTC), by hand, or when the catalog's `main` changes. The rules accept only the protected `main`. `fresh-container` fails if a marker from an earlier job is still there. `unit-tests` run the acquire code's tests. Then six jobs run, one per kind of content. Five check the vendor's proof first, and `catalog` sends the catalog itself:
- **`oci` (images):** The cosign signature is checked before any download, where the vendor signs. The pinned index is hash-checked, each platform is copied by digest, and every blob is re-hashed.
- **`rpm` (packages):** Each package must pass `rpm -K` with only the pinned key. Its sha256 must match the repo metadata, and its build must be the pinned one. Each listed advisory must be in the vendor's `updateinfo`. An entry may pin a second key for the repo metadata, and that key must then verify `repomd.xml`. An entry may also be a whole repo (`whole_repo: true`). The job then takes every package `primary.xml` lists, but only if `repomd.xml` verifies against a pinned key. A bad package fails the run, and nothing is sent.
- **`raw` (files):** The sha256 must match the catalog pin. Where the vendor publishes a signed checksums file, the signature is checked first and the file must match its line.
- **`feed` (scanner databases):** ClamAV files must pass `sigtool`. The Grype database is matched to its listing, which is unsigned, so its record says `https-only`.
- **`ocp` (OpenShift):** oc-mirror mirrors the pinned operator catalog to disk. The job checks the tool's release and hash first, and fails if a pinned version is missing.
- **`catalog` (the DMZ catalog itself):** The job clones the catalog in full. It sends one git bundle of its `main`, with one record. Its pin is the tree id of `catalog/`. A commit that changes only files outside `catalog/` sends nothing. The enclave turns the drop into an import merge request ([page 03](03-crossing-1-and-intake.md)). Vetting skips this kind, because that merge request is its review.

**The records.** Each file or image gets one record: source, digest, check method and result, catalog commit and job. The job checks it against `catalog/schema/acquisition-record.schema.json`. An `ocp` record also lists its tar files and their hashes.

**The evidence (#57).** Drops from the `oci` and `rpm` jobs also carry the vendor's proof that the job checked. It sits under `evidence/<eco>/<name>/`, and each file has a record. An image carries `index-manifest.json`, plus `cosign.pub` and `cosign-signature.json` if it has a cosign key. An RPM entry with a new package adds `gpg-key.asc`. One with a pinned metadata key adds `gpg-metadata-key.asc` too. A whole-repo entry adds its key files on every run. The job fetches the signature right after it checks it, so the enclave can verify it offline. A keyless image carries only the index manifest, because Sigstore keyless can't be checked offline yet. Vetting re-checks the evidence ([page 04](04-vetting-recheck.md)).

**The drop.** Each job makes its own drop, `drop-<date>-<pipeline>-<kind>`. It checks the 25 GiB budget, uploads the files, then uploads `SHA256SUMS` last. The intake ignores a drop until that file is there, and a file the list doesn't name rejects the drop. A kind with nothing new sends no drop. The kinds are `oci`, `rpm`, `raw`, `feed`, `ocp` and `catalog`. A drop looks like this:

```text
drop-<date>-<pipeline>-<kind>/
  content/<eco>/...          the vendor files, checked in the DMZ
  records/<eco>/...json      one acquisition record per file or image
  evidence/<eco>/<name>/...  the vendor's proof, in oci and rpm drops
  SHA256SUMS                 the closed list of every file, uploaded last
```

In this run the `ocp` job failed. The other kinds still cross, and each drop still loads whole or not at all.

```mermaid
flowchart LR
  subgraph DMZ["DMZ: acquire01"]
    OCI["acquire-oci"] --> S1["seal oci"]
    RPM["acquire-rpm"] --> S2["seal rpm"]
    RAW["acquire-raw"] --> S3["seal raw"]
    FEED["acquire-feed"] --> S4["seal feed"]
    OCP["acquire-ocp"] --> S5["seal ocp"]
    CATJ["acquire-catalog"] --> S6["seal catalog"]
  end
  S1 -->|"drop-...-oci"| IN["intake-raw"]
  S2 -->|"drop-...-rpm"| IN
  S3 -->|"drop-...-raw"| IN
  S4 -->|"drop-...-feed"| IN
  S5 -. "drop-...-ocp: failed, never sealed" .-> IN
  S6 -->|"drop-...-catalog"| IN
  IN --> JOB["intake-drop job:<br/>each drop on its own,<br/>still all or nothing"]
```

**Change-only.** The `sent` branch of `acquire` holds one file per sealed drop, listing its pins. Each job skips those pins before downloading. It writes its file after the seal, with the job token, so no new secret is needed. `RESEND` sends chosen entries again. A catalog merge starts a run, with the nightly run as the safety net.

**Extra digests (P2-F9-S1, [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)).** The `raw` and `rpm` jobs can add a `digests` map to each record. It holds `sha384`, `sha512`, or both. SHA-256 stays required and unchanged. The map goes on raw files, RPM packages, repo metadata and key evidence. `oci`, `ocp` and `catalog` records never get one, because OCI digests stay SHA-256. One catalog file, `catalog/digests.yaml`, picks the algorithms. The jobs read it with `--digest-policy`. Each run logs `DIGESTS sha384`, or `DIGESTS none` when the file is missing or empty. Just before the schema check, the job hashes each file once with every chosen algorithm. It also re-checks the SHA-256. A file that changed after its check fails with `DIGEST_MISMATCH`.

**The lab differs from the repo on this one setting, by design.** The repo's `digests.yaml` says `extra_digests: []`. The lab's DMZ catalog says `[sha384]`. It was set by DMZ catalog !54, and vet import !52 carried it inward. So the repo default stays off, and the lab proves the feature on.

## Key decisions

- **The DMZ has its own GitLab.** A runner can't poll the enclave's GitLab. Secrets differ between the two, so a stolen DMZ secret can't open the enclave's.
- **The runner enforces the rules.** Anyone who can push a branch can change that branch's `.gitlab-ci.yml`. So the runner itself takes protected refs only and allows one image.
- **A fresh container for every job.** A compromised job then leaves nothing for the next one. `fresh-container` runs in every pipeline.
- **Every later gate repeats the check.** The DMZ's checks save time, but vetting repeats each one against the reviewed catalog, never against the DMZ's records. A failed check stops that file in the DMZ, and its kind's drop is never sealed. The ledger doesn't mark the pin as sent, so the next run tries again.
- **Verify, then keep.** A signature failure stops an image before it downloads. Unit tests feed in wrong digests and signatures, and each must fail with its own code.
- **RPMs get a whole-file check too.** The `acquire_rpm.py` header records a 2026-11-22 check where a flipped byte in the IMA signature tag still passed `rpm -K`. So each sha256 is also matched to the repo metadata. `test_sha256_mismatch_even_when_rpm_says_ok` checks that catch, with a fake `rpmkeys`.
- **Trust is recorded as found.** AlmaLinux signs its repository metadata, and the pinned key verifies it. EPEL and GitLab's repos don't, or use a key the catalog doesn't pin, so those records say `https-only`.
- **One drop per kind, and feeds on their own.** A Red Hat outage should stop only OpenShift, and a bad raw file shouldn't hold back the scanner feeds. Each drop still loads whole or not at all. See [drops and the all-or-nothing rule](03-crossing-1-and-intake.md).
- **The seal comes before the ledger write.** If the write fails, the next run sends those pins again. That is a resend, never a loss.
- **Each secret goes only to the jobs that need it.** An attack on one job, for example a poisoned package it installs, then can't read every secret. GitLab gives a scoped variable only to a job that names a matching environment. The six drop jobs each name one. Only `acquire-ocp` gets the Red Hat pull secret. The scopes are set once in `lab/inventory/group_vars/acquire.yml`, and a unit test checks the CI file against them.
- **oc-mirror's archive crosses as it is.** A disconnected install loads content with oc-mirror's own step, which needs that archive. One record lists every image in it. The archive is 4.91 GiB and its bytes change every run, so quarantine can't share it between drops.
- **Sealing needs one kind to pass, not all of them.** At first, a drop was sealed only if every acquire job passed. A Red Hat outage, a revoked credential or an oc-mirror bug then stopped everything, feeds included. Joe chose one drop per kind on 2026-11-24, and #47 built it. Nothing is lost, only delayed, because the next good run sends every pin not yet sent. The design record is [page 14 of the design](../02-design/14-from-the-internet-to-the-approved-store.md). The intake's own rule is unchanged: each drop still loads whole or not at all.
- **Each kind queues on its own.** A `resource_group` per kind stops two runs of one kind from overlapping. So a merge-triggered run and the nightly run can't send the same pin twice. A pin counts as sent only when its kind's drop is sealed.
- **A kind with nothing new sends nothing.** The job prints `NOTHING NEW <kind>` and passes. Feeds are never skipped, so a `feed` drop crosses every run. The scheduled run once skipped OpenShift with `ACQUIRE_OCP=false`. The ledger now skips an unchanged `ocp` entry, and the variable stays for runs by hand.
- **Specs:** [the drop](../superpowers/specs/2026-11-23-p1-f2-s5-drop-design.md), [oc-mirror](../superpowers/specs/2026-11-24-p1-f2-s6-oc-mirror-design.md), [change-only](../superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md).

## What was proven

Built means merged to `main`. Proven means a check passed on the lab and was recorded, between 2026-11-22 and 2026-11-26. Each row names that record.

| Claim | Proof | What it asserts | PR |
|---|---|---|---|
| The DMZ GitLab works and restores | `lab/playbooks/gitlab_checks.yml`, `lab/playbooks/gitlab_backup.yml` | The enclave's GitLab checks pass on dmz-git01, and a restore leaves no decryption failures. | [#22](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/22) |
| Jobs run fresh, with no keys | `lab/playbooks/acquire_runner_checks.yml` | Two runs use different containers, with no marker carried over. Another image or service is refused. A branch that drops the rules gets no runner. No signing keys are on acquire01 or dmz-git01. | [#24](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/24) |
| Images match their digests | `lab/playbooks/acquire_oci_checks.yml` | Each image is copied by its pinned digest, with one record each. Signed images verify with the pinned key. | [#26](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/26) |
| RPMs are the vendor's | `lab/playbooks/acquire_rpm_checks.yml` | Every pinned package passes with only its entry's key and matches the repo's sha256. Live, a wrong fingerprint, another vendor's key and a missing build each fail. | [#29](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/29) |
| Raw files and feeds are the vendor's | `lab/playbooks/acquire_raw_checks.yml` | Each file matches its pin and signed checksums line. Live, a wrong pin, cosign identity and fingerprint each fail. ClamAV files pass `sigtool`. | [#30](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/30) |
| A drop is complete or not sealed | `lab/playbooks/acquire_drop_checks.yml` | Nexus's stored hashes equal `SHA256SUMS`, the last upload. A retry gets a 409. A failed kind or `OVER_BUDGET` gives no seal. | [#42](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/42) |
| OpenShift crosses without the credential | `lab/playbooks/acquire_ocp_checks.yml` | Seven checks pass, including the version, the over-budget failure and the skip switch. No form of the pull secret is in the log, artifacts or part list. | [#48](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/48) |
| Only what changed crosses | `lab/playbooks/acquire_changed_checks.yml` | Checks 1 to 6 pass. A second run seals only a feed drop. A catalog merge seals only that kind. `RESEND` works. The intake loads every sealed drop. | [#63](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/63) |
| Secrets reach only their jobs | `lab/playbooks/acquire_runner_checks.yml`, with `-e scope_pipeline=<id>` | Each secret has one copy, with no `*` scope. The checks passed on pipeline 194. In the nightly pipeline 199 each job printed which secrets it held, never a value. `unit-tests` held neither. The four jobs `acquire-oci`, `-rpm`, `-raw` and `-feed` held `INTAKE_TOKEN` only. `acquire-ocp` held both. The Environments page shows five `drop/*` environments with no deployments. | [#83](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/83) |
| An `ocp` record names its tar files | `lab/playbooks/acquire_ocp_checks.yml`, check 3 | The record lists its archive, and the sizes add up to the record's size. | [#68](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/68) |
| One run joins every piece, from a catalog change to a verified drop (2026-11-28) | `lab/playbooks/e2e_acquire.yml`, run `20261128T123654Z` | DMZ MR !35 merged, and it started acquire pipeline 204. That pipeline sealed the catalog, feed and `ocp` drops (`drop-20261128-204-*`), and the intake loaded all three. `files/e2e_join.py` printed `JOIN OK`. Every catalog pin was in the ledger, each sent file had one record, and no record was stray. Each record carried the merge commit, the intake's sums matched, and the catalog drop had an import record. Nine of the eleven summary rows passed. The first try, MR !34 and pipeline 203, failed in `acquire-ocp` on a CDN read. So the second MR re-sent the pin. | [#123](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/123) |
| Acquire adds SHA-384 to its records (P2-F9-S1, 2026-12-08) | Acquire pipeline 376 (schedule 3, played with `ACQUIRE_ONLY_RAW` and `ACQUIRE_ONLY_RPM`), jobs 1472 (`acquire-rpm`), 1473 (`acquire-raw`) and 1474 (`acquire-feed`) | Each log says `DIGESTS sha384`. The jobs sealed `drop-20261208-245-rpm`, `-raw` and `-feed`. The raw, RPM, metadata and key-evidence records carry `digests.sha384`. Each of the two jobs was limited to one entry that still matched upstream. | [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251) |

The drop check compares `SHA256SUMS` with Nexus's own hashes, not a download. The intake's check is on page 03. The acquire unit tests run in GitHub CI and in the `unit-tests` job on the DMZ GitLab. They aren't live proof.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Network | One flat switch. Each host's own firewall lets acquire01 reach only the intake and dmz-git01. Likewise dmz-git01 accepts only acquire01's runner and management ([page 05](05-lab-and-operations.md)). Credentials still keep dmz-git01 out of the enclave. | A firewall allows only the one push to the intake. |
| Runner host | acquire01 is long-lived (2 GB of RAM since P1-F0-S7). Only its job containers are fresh. | A short-lived runner host. |
| Content | AlmaLinux stands in for RHEL. RPMs are a subset pinned build by build, and a whole-repo entry is built but off. | RHEL, and whole repositories as snapshots (P1-F2-S9: built, to be proven once, then off in the nightly). |
| Volume | The first check run sends about 12 GiB with OpenShift. Check 5 sends about as much again (estimates, from the `acquire_changed_checks.yml` header and `lab/README.md`). The OpenShift archive is 4.91 GiB (`catalog/README.md:133`). | Several terabytes (`docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md:11`), so unchanged content is skipped. |
| Records | Kept 60 days as CI artifacts. | At least a year, kept somewhere longer-lived. |

## Limits and open items

- **A job that names a drop environment can still see its secret.** `RH_PULL_SECRET_B64` is scoped to `drop/ocp` and `INTAKE_TOKEN` to `drop/*`, so `fresh-container` and `unit-tests` get neither ([#50](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/50), built). A compromised drop job still holds the intake password, because it has to push. A compromised `acquire-ocp` also holds the Red Hat pull secret. Scoping limits the damage to one job's needs but doesn't remove it.
- **Only new drops carry evidence.** Drop evidence is [#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57), merged to `main` in [PR #61](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/61). Images and RPMs sent before it have none. Vetting marks them not-checkable `NO_EVIDENCE` until `RESEND` sends them again. Page 04 records the live proof of 2026-11-26.
- **The catalog travels inward as a reviewed change, but its own check hasn't run.** That is [#56](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56), merged to `main` in [PR #60](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/60). Page 01 gives the detail.
- **The admin-token rule isn't applied everywhere.** Some shared playbook tasks could print the GitLab admin token if they fail. The rule is [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), in [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70).
- **A re-sent seed merge request could keep an old pipeline.** The fix is [#49](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/49), merged to `main` in [PR #54](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/54).
- **Whole repos are proven, then turned off.** P1-F2-S9 (#82) took all 1,121 AlmaLinux 10.3 BaseOS packages (4.1 GiB) in one 4-minute job on 2026-11-28. A second run skipped every package it had sent. The `almalinux-10-baseos-snapshot` entry is commented out again, so the nightly carries the subset.
- **The end-to-end run found two stale checks and one fragile job, now fixed.** `intake_reach_checks.yml` (AC8) and `intake_drop_checks.yml` (check 13) expect a 403 from caddy-nexus's other ports. Since the enclave firewall (P1-F0-S4), acquire01 gets a refused connection instead, so both rows failed on 2026-11-28. The ports are closed, which is the stronger result. One dropped CDN read failed `acquire-ocp` in pipeline 203. The job now retries each oc-mirror call itself ([#127](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/127)), up to 3 attempts, waiting 60 s and then 180 s. It retries only on a network error in the output. These are `unexpected EOF`, `connection reset by peer`, `i/o timeout`, `TLS handshake timeout`, or a 502, 503 or 504 reply. Any other failure stops at once. Each retry logs one `RETRY` line, and the retry limit ends in `MIRROR_FAILED` with the attempt count. Before a retry the job deletes the failed attempt's `mirror_*.tar` files and oc-mirror's history. So no part-written archive reaches the drop. It keeps the dry run's `mapping.txt` and the cache, so the retry fetches only what is missing. All of this happens before anything is sealed or uploaded. The runner bump, [#16](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/16), hasn't run.
- **An unprotected branch's job can run on dmz-git01's own runner.** That runner is rootful with a cache, but sees no protected variables.
- **Egress isn't limited.** acquire01 can reach more than the catalog's sources. Its firmware timer may call out to LVFS. Production would limit it to the vendor sources.
- **Retries need care.** A retried job usually fails with a 409. After a catalog change, a retry could add files to a sealed drop, which the intake rejects. Start a new pipeline.
- **The RPM ledger key can miss a re-signed build.** Re-signed bytes aren't resent unless `RESEND` names it.
- **The intake's side of #51 isn't proven live.** The check ran with no upload, so no `ocp` drop crossed.
- **Malware scanning and SBOMs are next.** Neither is built.
- **Scheduled `acquire-raw` and `acquire-rpm` fail on upstream drift until [#256](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/256) is fixed.** On 2026-12-08 the snort3 community rules changed in place. EPEL also dropped `ncdu-1.22-1.el10_1`. The raw pin refused the new bytes, as designed. Both entries need a re-pin by a person. The #251 positive run limited each job to one entry that still matched.
- **A new acquire unit test failed in the project checkout.** It used a repo-relative schema path that the acquire project does not have. Commit `4e98b87` fixed the test, and `run-tests.sh alone` now mounts each seed project by itself. This caught the gap before any real run.
- **A catalog seed update can undo live catalog changes ([#255](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/255)).** It put the repo's stale GitLab EE 19.6.1 over the lab's 19.6.2. Page 08 has the detail.

## Where the code is

| What | Path at `main` |
|---|---|
| Acquire pipeline, code and tests | `lab/seed/dmz-acquire/.gitlab-ci.yml`, `lab/seed/dmz-acquire/bin/`, `lab/seed/dmz-acquire/tests/` |
| DMZ catalog pipeline | `lab/seed/dmz-catalog/.gitlab-ci.yml` |
| Record schema | `catalog/schema/acquisition-record.schema.json` |
| Job image | `lab/images/acquire-tools/Containerfile` |
| Runner, schedules, secrets | `lab/playbooks/acquire_runner.yml`, `lab/playbooks/acquire_pull_secret.yml`, `lab/inventory/group_vars/acquire.yml` |
| DMZ GitLab settings | `lab/inventory/host_vars/dmz-git01.yml`, `lab/playbooks/gitlab.yml`, `lab/playbooks/gitlab_seed.yml` |
| Checks for runner, images, packages, files | `lab/playbooks/acquire_runner_checks.yml`, `lab/playbooks/acquire_oci_checks.yml`, `lab/playbooks/acquire_rpm_checks.yml`, `lab/playbooks/acquire_raw_checks.yml` |
| Checks for drops, OpenShift, change-only | `lab/playbooks/acquire_drop_checks.yml`, `lab/playbooks/acquire_ocp_checks.yml`, `lab/playbooks/acquire_changed_checks.yml` |
| Run guide and catalog changes | `lab/README.md`, `catalog/CHANGING.md` |
| The operator's runbook | `docs/04-runbooks/run-and-check-a-dmz-acquisition.md` |

See also: [README.md](README.md) (overview), [01-control-plane.md](01-control-plane.md), [03-crossing-1-and-intake.md](03-crossing-1-and-intake.md), [04-vetting-recheck.md](04-vetting-recheck.md), [05-lab-and-operations.md](05-lab-and-operations.md).
