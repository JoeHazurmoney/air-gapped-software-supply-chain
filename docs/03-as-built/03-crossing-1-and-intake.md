# 03. Crossing 1 and the intake

Stage three: the write-only intake and the hourly job that loads quarantine. Also the drops ledger, the catalog import job, the secrets key and the telemetry proxy.

For the whole path through Nexus, see [A drop's path through Nexus](../01-overview/05-a-drop-through-nexus.md).

## What it's for

The [DMZ](../06-reference/glossary.md#dmz) touches the internet, so nothing it sends can be trusted. A compromised DMZ host could try to read the vetting store, overwrite a file, or reach Nexus's login and API. A drop could also arrive half sent, with a swapped file, or from the wrong machine.

Crossing 1 removes those risks. The DMZ can add bytes to one folder and do nothing else. The enclave checks each drop against its own hash list. A drop loads whole or not at all, and leaves a record.

The vetting enclave has no route to the internet, except vet-store01's telemetry proxy to two Sonatype hosts. `vet-store01` holds [Nexus](../06-reference/glossary.md#nexus-repository). `vet-git01` runs the intake job.

## How it works

```mermaid
flowchart LR
  ACQ["acquire01 in the DMZ<br/>acquire jobs"]
  subgraph VS["vet-store01"]
    CI["caddy-intake :8443<br/>PUT to intake-raw only"]
    CN["caddy-nexus :443, :5002, :5003<br/>refuses DMZ addresses"]
    NX["Nexus CE, no published port<br/>six repositories"]
    LG["intake-logger<br/>every minute"]
  end
  subgraph VG["vet-git01"]
    JOB["intake-drop job<br/>hourly, own locked runner"]
    LED["bundles project<br/>drops branch: the ledger"]
  end
  PX["PXE VM: Squid proxy<br/>lab only"]
  SON["Two Sonatype<br/>telemetry hosts"]
  ACQ ==>|"HTTPS PUT"| CI
  CI --> NX
  CI -. "access log" .-> LG
  LG -->|"one summary per drop"| NX
  JOB --> CN
  CN --> NX
  JOB -->|"record, then delete"| LED
  NX -. "telemetry, CONNECT 443" .-> PX
  PX -.-> SON
```

![The intake project's pipeline list on vet-git01, showing scheduled intake-drop runs](img/03-intake-pipelines.png)

*Scheduled `intake-drop` pipelines on vet-git01, captured during P1-F3-S2's tests on 2026-11-24. Runs were a minute apart then, not hourly. One run (#63) failed; the record does not say why.*

**The gateway.** `caddy-intake` is the DMZ's only way in. It forwards a request only if the method is `PUT` and the raw URI matches one pattern. The `dmz-intake` login must pass and the body must fit. Anything else gets 403, 401 or 413 from Caddy, and Nexus never sees it.

The pattern allows one to eight segments under `/repository/intake-raw`, each up to 120 characters. It allows no `%`, `?`, backslash or leading dot. The body limit is 20 GB (`intake_max_body_size`).

**Nexus.** Nexus CE 3.98.3 and Caddy 2.11.9 run as digest-pinned Quadlet services. Nexus publishes no host port, and only the two Caddy containers join its podman network. `intake-raw` takes the DMZ's uploads and is write-once. `intake-log` holds the logger's summaries. The intake job loads `quarantine-raw` and `quarantine-docker`. `approved-raw` and `approved-docker` are write-once, for later stages.

**The roles.** `sc-dmz-intake` holds only add and edit on `intake-raw`. Nexus needs edit to accept a raw `PUT`. Under write-once, a second `PUT` gets 409, and the account can't read, list or delete. `sc-intake-job` reads, browses and deletes in `intake-raw`, reads and browses `intake-log`, and writes quarantine.

**The logger.** Every minute, a timer on vet-store01 turns the gateway's log into one JSON summary per drop. It holds the sender's address and the uploads accepted and refused. The sender is learned here, not from the drop.

**The intake job.** The `intake-drop` pipeline is scheduled at minute 17 of every hour, UTC. Its pipelines appear at about :23 (`lab/playbooks/intake_job.yml:17`). Its own locked runner takes only protected branches. The password and token are protected CI variables, so only jobs on protected branches get them. The pipeline sends those jobs to the locked runner. For each top-level name in `intake-raw`, it picks one action:
- **A sealed drop** has a `SHA256SUMS` file. The job checks the hashes Nexus stores, then downloads every file and checks it against the list. It also looks for extra, missing and late files and for uploads from the wrong address. It checks that the records cover the content. Any failure rejects the whole drop.
- **A clean drop loads** from the copy just checked. Raw files go to `quarantine-raw` by hash, so a file in many drops is stored once. Images go to `quarantine-docker`. The drop's `index.json` is written last, so a half load never looks loaded.
- **An unsealed drop** waits, then expires 24 hours after its newest file. A **stray** is recorded, then removed once old enough.

**The ledger.** Each drop gets a JSON record on the protected `drops` branch of the `bundles` project. The record holds its status, reasons, sources and hashes. The record is pushed first, then the intake copy is deleted, so a failed push leaves the bytes. A rejected drop's bytes stay 7 days for inspection. Both times are variables in `lab/seed/intake/.gitlab-ci.yml`. Later steps are in [drops downstream](../superpowers/history/phase-1-pages/drops-downstream.md).

**The catalog import job (P1-F1-S5, #56).** A second job, `catalog-import`, runs in the same hourly pipeline after `intake-drop`, on the same locked runner. For the newest loaded `-catalog` drop it opens a merge request on the enclave's `catalog` project. A person reads the diff and merges it. The job's token, `catalog-import-bot`, is Developer on that project. It can push `dmz/*` branches and open and close its own merge requests, but can't merge to `main`. On a `dmz/*` branch the pipeline runs `main`'s `catalog/tools`. So the DMZ's own tools never run before a person reviews them. The ledger file `imports/<drop>.json` on the `drops` branch records what was imported. A refused import exits 2 and shows as a warning, and a fault exits 1 and fails the job. Vetting skips `-catalog` drops ([page 04](04-vetting-recheck.md)), because this merge request is their review.

**Drop names and contents.** The intake job accepts `drop-<yyyymmdd>-<pipeline>` with an optional kind suffix: `oci`, `rpm`, `raw`, `feed`, `ocp` or `catalog`. Any other name is a stray. The gateway checks path segments, not drop names, so the suffix passes it. Raw files load to `quarantine-raw/sha256/<hash>/<name>`. Images load to `quarantine-docker`, one repository per product. A drop's own files, including its `evidence/` files, and its `index.json` load to `quarantine-raw/drops/<drop>/`. The content checks keep no list of kinds. A drop of one kind passes the same checks as a mixed one. A file sent again loads cleanly. Raw files are keyed by hash, so the job skips a path that exists. `quarantine-docker` allows images to be pushed again.

**The secrets key (#52).** Nexus encrypts the secrets it stores with a key every install ships. `nexus.yml` makes a lab key once and keeps it outside the data directory, mode 0400 for Nexus's user. If Nexus reports secrets under the old key, the playbook asks it to re-encrypt.

**The telemetry proxy (#33).** Nexus CE 3.97 and later must upload telemetry to Sonatype. After 30 days without one it goes read-only (`lab/README.md`, the telemetry section). A [Squid](../06-reference/glossary.md#squid) proxy on the PXE VM lets vet-store01 tunnel to two Sonatype telemetry hosts on port 443. It allows nothing else. It is a home-lab-only exception, backed out by one switch, `lab_telemetry_proxy`.

**Extra digests (P2-F9-S1, [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)).** The intake job reads a drop's records before the full check. It builds a map from each drop path to its `digests`. The check then hashes each file once, for SHA-256 and the extras together. So a large drop is not read twice. A wrong digest refuses the drop with `DIGEST_MISMATCH`. An unknown name or a badly shaped value is `DIGEST_UNSUPPORTED`. The intake never reads `digests.yaml`. It checks whatever digests a record carries. So turning the setting off strands no record already written.

## Key decisions

- **A gateway in front of Nexus.** Nexus serves its whole UI and API on any port it listens on. Exposed to the DMZ, a bug in its login code could open the crossing. The gateway leaves one method on one path.
- **The seal proves arrival, not origin.** It proves the drop arrived exactly as the DMZ sealed it. It can't prove the vendor made the content, because a compromised DMZ could seal anything. So vetting checks each file again against the reviewed catalog.
- **A recomputed hash is not the real check.** The DMZ hashes a file and the enclave hashes it again. That only shows nobody changed it on the way, which the seal already proves. It can't catch a DMZ that fetched the wrong file and hashed it honestly. The check that matters compares the bytes with the reviewed pin, and vetting does that ([page 04](04-vetting-recheck.md)).
- **Two independent layers.** Caddy limits method, path and login, and Nexus's roles limit the account. One mistake alone doesn't open the crossing.
- **The raw URI is matched.** Caddy and Nexus could decode a cleaned path differently. Only plain characters pass, so they can't disagree.
- **caddy-nexus refuses DMZ addresses.** `INTAKE_TOKEN` is also a valid Nexus login. Without this, the DMZ could use it on port 443 to reach the API around the gateway. The firewall between zones is the real control, and this is the second layer behind it.
- **Nexus doesn't parse uploads.** Strict content-type checks are off on `intake-raw` and `quarantine-raw`.
- **Only accepted uploads count for the sender rule.** Otherwise anyone who could reach port 8443 could get a good drop rejected by probing.
- **A verdict is not a fault.** A failed check writes `rejected`. A Nexus error fails the job with no record, and the next run retries. A dropped connection never becomes a false reject.
- **A locked runner for the job.** GitLab gives protected variables to any job on a protected branch, and the shared runner isn't locked. So unit tests on `main` run inside `intake-drop`.
- **The ledger is a branch.** A bot token pushes with no human step, and git history shows who pushed.
- **The key sits beside Nexus, not in its data.** A copy of the data alone can't be decrypted.
- **The proxy matches names only.** Squid's `dstdomain -n` stops an IP address from passing on a Sonatype-looking reverse name.
- **Specs:** [the intake job](../superpowers/specs/2026-11-23-p1-f3-s2-intake-drop-design.md), [the telemetry proxy](../superpowers/specs/2026-11-23-nexus-telemetry-proxy-design.md), [drops and all-or-nothing](../superpowers/history/phase-1-pages/drops-and-all-or-nothing.md).

## What was proven

Built means merged to `main`. Proven means a check passed on the lab and was recorded on the date shown.

| Claim | Proof | What it asserts | PR |
|---|---|---|---|
| The intake takes uploads and nothing else (2026-11-22) | `lab/playbooks/nexus_checks.yml` | Nexus publishes no port, and anonymous access is off. A `PUT` gets 201 and a repeat gets 409. Other methods, paths, queries and encoded traversal get 403. No login or a wrong one gets 401 before Nexus. | [#32](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/32) |
| The DMZ's credential works, and reaches only the gateway (2026-11-22) | `lab/playbooks/intake_reach_checks.yml` | A rootless job container on acquire01 uploads with its credential and gets 201. Ports 443, 5002 and 5003 gave 403 on the flat switch. With the zones on (2026-11-28) they give no answer at all, and the check asserts that. | [#32](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/32) |
| A drop loads whole or is rejected whole (2026-11-24) | `lab/playbooks/intake_drop_checks.yml` | A changed byte, an extra, missing or late file, or a wrong sender each rejects the drop. No hash of a rejected drop reaches quarantine. A rerun changes nothing. With caddy-nexus stopped, the job fails with no record, and the next run loads the drop (check 12b). | [#44](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/44) |
| The DMZ can't reach the rest of Nexus (2026-11-24) | `lab/playbooks/intake_drop_checks.yml`, check 13 | From acquire01, requests to `intake-log`, the REST API and the docker ports all got 403 on the flat switch. So did a `PUT` and a `DELETE`. With the zones on, the requests sent through port 8443 still get 403, and the rest get no answer. The check was rewritten for that and is unit-tested. The full run takes about 90 minutes and was not repeated live with the zones on. | [#44](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/44) |
| Nexus uses the lab key (2026-11-24) | `lab/playbooks/nexus_checks.yml` | Both encryption status checks are healthy. The key file is outside the data directory, owned by uid 200, mode 0400. | [#53](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/53) |
| The proxy is narrow (2026-11-24) | `lab/playbooks/telemetry_proxy_checks.yml` | Both Sonatype hosts get `CONNECT` 200. `example.com`, port 8443, plain HTTP and an IP address get 403. vet-git01 can't reach the proxy. The last play asserts the last upload is 7 days old or newer. The first real upload on 2026-11-24 was read from the logs by hand, and the check doesn't assert it. | [#40](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/40) |
| The zones leave the DMZ one door into the vetting enclave (2026-11-28) | `lab/playbooks/intake_reach_checks.yml`, `lab/playbooks/enclave_checks.yml` | From acquire01's job container, vet-store01 answers on port 8443 only, vet-git01 on no port, and dmz-git01 on 443. The same probe on the flat switch found 22, 80, 443 and 2222 open on vet-git01. It found 22, 443, 5002, 5003 and 8443 open on vet-store01. Uploads through 8443 still get 201. `enclave_checks.yml` passed with `failed=0`, and every pair across a zone was blocked. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| Published container ports are refused too (2026-11-28) | `lab/playbooks/enclave_checks.yml`, the kernel log on vet-store01 | firewalld's own accept rule for translated packets let 443, 5002 and 5003 through at first. A second nftables table, `sc_enclave`, now refuses and logs them. The log shows `sc-enclave-dnat-reject` for those ports and never for 8443. The table loaded again at boot after a reboot of vet-store01, and `enclave_checks.yml --tags acquire01,route` passed. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| A drop crosses the firewall, loads and is vetted (2026-11-28) | `acquire (nightly)` schedule played by hand on dmz-git01 (pipeline 264, no variables), then the hourly `intake` (671) and `vetting` (673) runs | Pipeline 264 succeeded in 52 seconds. Five of six kinds had nothing new, because the ledger skips what was sent. The feed job sealed `drop-20261128-199-feed` (10 files, 0.30 GiB) through port 8443. Intake 671 loaded it. Vetting 673 vetted it: 3 passed, 0 rejected, 2 not-checkable. From 09:00 to 09:58 UTC no zoned host logged a `sc-enclave-dnat-reject` line. | [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108) |
| An incomplete drop is rejected, a re-send loads, and an older catalog drop is superseded (2026-11-28) | `lab/playbooks/e2e_acquire.yml`, Phases A and B, run `20261128T123654Z` | Phase B deleted `content/raw/ansible-community-general/community-general-14.0.1.tar.gz` from `drop-20261128-205-raw` in the intake. The intake rejected the drop with `MISSING_FILE` naming that path. A `RESEND` made `drop-20261128-206-raw`, which loaded. In Phase A the intake loaded `drop-20261128-203-catalog` and `-204-catalog` together. It imported only 204. The ledger marks 203 `superseded`, with `superseded_by` 204. It opened import MR !39, which is left open for a person. The 204 `ocp` drop also crossed and loaded. | [#123](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/123) |
| A wrong SHA-384 is refused (P2-F9-S1, 2026-12-08) | `intake_drop_checks.yml --tags digests` (check 17), pipeline 1607, drop `drop-20261208-9063115` | The raw record's `sha384` had its last hex digit changed, and every SHA-256 matched. The job logged `rejected DIGEST_MISMATCH`, and the ledger named the file. Nothing of the drop was in `quarantine-raw`, by hash or by path. | [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251) |
| Records with digests load (P2-F9-S1, 2026-12-08) | The hourly intake, pipeline 1618, at 07:23 UTC | It loaded the three `drop-20261208-245-*` drops. Their `quarantine-raw` records carry `digests.sha384`. | [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251) |
| Old records still validate as they did (P2-F9-S1, 2026-12-08) | `check_old_records.py`, run on the PXE VM in the vet-tools image | It read 3259 records in `quarantine-raw`. 166 fail. The schema from before the story rejects the same 166 with the same lines, and 17 more. Those 17 are new records with `digests`. So the story caused no regression. | [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251), [#257](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/257) |

On 2026-11-28, the end-to-end run saw a refused connection, not a 403, on ports 443, 5002 and 5003 from acquire01. The checks in `intake_reach_checks.yml` and `intake_drop_checks.yml` (check 13) still expect a 403. The firewall (P1-F0-S4) now closes those ports first. Both checks fail until they accept either answer; that is [#126](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/126).

For #52, nothing was stored under the old key, so the playbook skipped re-encryption. One re-encrypt by hand returned 202, and both checks stayed healthy. That is in PR #53's record, not in a check.

The intake job's unit tests run in the enclave GitLab, in merge requests and at each `intake-drop` start. GitHub CI doesn't run them. They aren't live proof.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Crossing | One flat switch. Firewalld on vet-store01 lets acquire01 reach port 8443 only, and caddy-nexus also refuses DMZ addresses. | A firewall allows only the one upload flow. |
| Store | Nexus CE 3.98.3. | Nexus Pro. |
| Telemetry | Squid on the PXE VM lets two Sonatype hosts through. | No path from an enclave to the internet. Nexus Pro under Sonatype's air-gapped terms, whose written confirmation is an open item. |
| Credential | The `dmz-intake` password lives in the lab secrets directory on the PXE VM. | A vault inside the vetting enclave. |
| Secrets key | A file on vet-store01, backed up with the lab secrets. | A home outside the host, not yet designed. |
| Rejected drops | Deleted after 7 days. | The same job, with the window set to suit the incident process. |

## Limits and open items

- **The firewall is a host firewall, not an appliance.** Firewalld on each lab host stands in for the firewall the design draws between zones (P1-F0-S4). It was proven live on 2026-11-28 (see "What was proven" above and [page 05](05-lab-and-operations.md)).
- **The PXE VM is a way around it.** acquire01 holds the registry's push login, and the PXE VM serves install files. Both are named limits, tracked in [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).
- **The telemetry proxy has no login.** Any host in its client list can use it, but only for two Sonatype hosts. Re-check the terms before any Nexus upgrade.
- **Production telemetry terms are an open item.** Sonatype's written confirmation for air-gapped Nexus Pro is still pending.
- **Anyone who can run an `intake` pipeline can override its variables.** Production should limit who can.
- **The key and the data share a host.** Root on vet-store01 reads both.
- **Built and merged to `main`, with limits:**
  - The catalog travels inward as a reviewed change. That is [#56](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56), in [PR #60](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/60). The 2026-11-28 end-to-end run loaded two catalog drops and opened import MR !39. Its check playbook, `catalog_import_checks.yml`, is recorded in `lab/README.md` as not run yet.
  - Drops carry the vendor's evidence for images and RPMs. That is [#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57), in [PR #61](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/61). The intake loads the `evidence/` files and vetting re-checks them. Page 04 records the live proof of 2026-11-26.
- **In flight, not built:**
  - The admin-token rule for shared playbooks is [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), in [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70).
- **The archive check for `ocp` drops is proven live once.** `drop-20261128-204-ocp` crossed and loaded on 2026-11-28, from the new index pin.
- **Malware scanning and SBOMs are next.** The intake checks hashes, not content. Both belong to the re-check on page 04.
- **166 old quarantine records fail the acquisition schema ([#257](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/257)).** They are 30 synthetic test drops and 6 early OpenShift records. They lack `size_bytes`, `tool`, `media_type` or `archives`. They failed before this story too. A baseline option for `check_old_records.py`, or a clean-up of the test drops, would make the check pass.
- **The refused test drop stays in `intake-raw`.** `drop-20261208-9063115` waits for the rejected-drop clean-up (`INTAKE_REJECTED_DAYS`), like any rejected drop.

## Where the code is

| What | Path at `main` |
|---|---|
| Intake job and tests | `lab/seed/intake/.gitlab-ci.yml`, `lab/seed/intake/bin/`, `lab/seed/intake/tests/`, `lab/seed/intake/README.md` |
| Nexus, repositories, roles | `lab/playbooks/nexus.yml`, `lab/inventory/group_vars/nexus_servers.yml` |
| Gateway templates | `lab/playbooks/templates/Caddyfile-intake.j2`, `lab/playbooks/templates/Caddyfile-nexus.j2` |
| Credential, logger, job setup | `lab/playbooks/intake_credential.yml`, `lab/playbooks/intake_logger.yml`, `lab/intake-logger/intake_logger.py`, `lab/playbooks/intake_job.yml` |
| Telemetry proxy | `lab/playbooks/telemetry_proxy.yml`, `lab/playbooks/templates/squid-telemetry.conf.j2` |
| Checks | `lab/playbooks/nexus_checks.yml`, `lab/playbooks/intake_reach_checks.yml`, `lab/playbooks/intake_drop_checks.yml`, `lab/playbooks/telemetry_proxy_checks.yml` |
| Run guide | `lab/README.md` |

See also: [README.md](README.md) (overview), [01-control-plane.md](01-control-plane.md), [02-dmz-acquire.md](02-dmz-acquire.md), [04-vetting-recheck.md](04-vetting-recheck.md), [05-lab-and-operations.md](05-lab-and-operations.md).
