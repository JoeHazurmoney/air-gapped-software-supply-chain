# 01. The control plane

This page covers stage one. It covers the catalog of approved software, its size budget, and the system manifest. It also covers the GitLab inside the vetting enclave that holds and checks them.

## What it's for

Pulling software by hand leaves room for mistakes. A person could forget a dependency, or pull a version nobody approved. A moving source, such as a `latest` tag, could hand back different content tomorrow.

The control plane removes those risks before any download starts. It writes down what the project may use, and it checks that list automatically. The acquire job later pulls only what the list names. The vetting enclave later never marks anything the list doesn't name as passed.

Three things make that work:
- **The [catalog](../06-reference/glossary.md#catalog)** lists each approved product, where it comes from, and how to verify it.
- **The [manifest](../06-reference/glossary.md#manifest)** lists which catalog entries one system runs, and nothing else.
- **[GitLab](../06-reference/glossary.md#gitlab) in the vetting enclave** keeps the reviewed copies.

The vetting [enclave](../06-reference/glossary.md#enclave) is the isolated zone with no route to the internet. The one exception is vet-store01's telemetry proxy to two Sonatype hosts ([page 03](03-crossing-1-and-intake.md)). `vet-git01` is its GitLab host.

## How it works

```mermaid
flowchart LR
  subgraph GH["GitHub repo"]
    CAT["catalog/<br/>entries, schemas, validators"]
    SEED["lab/seed/<br/>manifest and CI files"]
    GCI["GitHub CI<br/>catalog.yml"]
  end
  subgraph DMZ["DMZ"]
    DG["dmz-git01<br/>catalog: working home"]
  end
  subgraph VET["Vetting enclave: vet-git01"]
    RC["catalog project<br/>reviewed copy"]
    MF["manifests project<br/>target-a.yaml + lock"]
    REL["release project<br/>the manifest bot"]
    RUN["runner: podman,<br/>images by digest, no pulls"]
  end
  CAT --> GCI
  CAT -- "seeded once by MR" --> DG
  CAT -- "seeded once by MR" --> RC
  SEED -- "seeded once by MR" --> MF
  MF -- "job clones catalog main<br/>with its job token" --> RC
  RC -- "bot reads the reviewed catalog" --> REL
  REL -- "branch + merge request<br/>(never merges)" --> MF
  RUN -. "runs both pipelines" .-> RC
  RUN -.-> MF
```

![vet-git01's supply-chain group, listing the bundles, manifests and catalog projects](img/01-vet-git01-projects.png)

*vet-git01's `supply-chain` group on 2026-11-22, when P1-F1-S3 was built. The `intake` and `vetting` projects came later. The catalog arriving with each drop (P1-F1-S5, #56) came later.*

**The catalog.** One YAML file per product sits in `catalog/entries/`. Each file names the ecosystem (`rpm`, `oci`, `raw` or `ocp`) and the exact source. It also names the check the acquire job must pass. That check is a GPG fingerprint, a cosign key, a digest or a sha256. At `main` there are 16 active entries and 4 comment-only ones.

**The rules.** `catalog/tools/validate_catalog.py` checks every entry against a JSON Schema, then applies rules a schema can't express:
- the file name must equal the `id`, and ids must be unique;
- a source must not float. There is no `latest`-style path or tag, and no image without a digest. A raw URL has a version unless `latest_url_reason` says why (10 characters or more);
- the pin its check needs must be present;
- every `requires` id must be an active entry;
- a `scan_exceptions` item must be one the scan can honour (`SCAN_EXCEPTION`). It may not be a limit or encrypted result, an EICAR name in any case, or a name listed twice.

An entry past its `support_end` date only warns.

**The fields P1-F1-S9 added.** Three optional fields help a raw file that a vendor replaces in place:
- `source.latest_url_reason` says why a URL has no version. The pinned SHA-256 still catches a change, so the reason is not a way around the check. A word such as `latest` is still refused.
- `source.md5_list_url` names a vendor's MD5 list. Only `pin_raw.py` reads it. The acquire job never does.
- `scan_exceptions` is a list of up to 10 known false positives of the malware scan, for this product only. Each item has a `signature`, the exact name `clamscan` prints. It also has a `reason` of at least 20 characters: what matched, why it is harmless and who looked. [Page 04](04-vetting-recheck.md) shows how vetting uses them.

**The bump helper and the page for newcomers.** `catalog/tools/pin_raw.py <entry-id>` downloads a raw entry's file over https, with a 2 GiB cap. It works out the SHA-256 and the size, and checks the vendor's MD5 line if the entry names one. It then rewrites only the `sha256:` and `size_bytes:` lines. It prints the old and new values, to paste into the merge request. It runs in `catalog-tools`, never runs git, and leaves the file untouched if any step fails. `catalog/ADDING.md` is the page for a new person. It has seven steps, uses the Snort 3 community rules as its example, and holds the entry template.

**RPM entries are explicit lists.** An RPM entry names every build it carries, not a whole repository. A dependency goes in the entry for the repo it comes from, and `requires` links the entries. So a manifest that lists `gitlab-ee-rpm` must also list the two AlmaLinux entries it needs.

**Renovate proposes updates (P1-F1-S10).** A person used to watch each vendor's release page and edit the catalog by hand. Now [Renovate](../06-reference/glossary.md#renovate) does the watching, on the DMZ side only. Each day at 15:00 UTC it looks for newer releases of 13 products. For each one it opens a merge request on the DMZ catalog. A major release, such as GitLab 20.0, gets a second request of its own on `renovate/major-<entry id>` (#221). If a newer release ships while a request waits, Renovate rebuilds the same branch. The request moves up in place. A finishing job, `catalog/tools/finish_bump.py`, then measures the release and writes the size, digest and checksum into the entry. It comments with what a person still does. It runs main's sizing scripts, copied out before any branch is checked out. So a pushed `renovate/*` branch can't run its own code on acquire01. A person reviews and merges every request. Nothing merges by itself. `catalog/RENOVATE.md` is the page to read. It has a diagram of one daily run. It holds the table of what Renovate can and can't find, and its limits. It also explains how a request keeps up with new releases, with a second diagram. The day-to-day steps are in the runbook [work Renovate's merge requests](../04-runbooks/work-renovate-merge-requests.md). A diagram of the whole flow, from release to bundle, is in [the decided shape](../07-roadmap/05-renovate-trade-study.md#the-decided-shape).

**Sizing and closure.** `catalog/sizing/measure.py` measures each candidate from repository metadata and registry manifests, without downloading content. For RPM entries it also resolves the dependency closure. It resolves against the package database of both pinned `almalinux-bootc-10.3` images, because those are what targets boot from. Two builds are pinned because the pilot installs the older one first and upgrades later. `catalog/tools/check_closure.py` then fails if any package in a measured closure is not carried by some active entry. It runs in GitHub CI and in the DMZ catalog's pipeline. The enclave's catalog pipeline does not run it.

**The catalog travels inward (P1-F1-S5, #56).** The DMZ catalog is the working home, and the enclave needs a reviewed copy. A merge to the DMZ catalog starts an acquire run. Its `acquire-catalog` job sends the catalog as its own `-catalog` drop ([page 02](02-dmz-acquire.md)). The `catalog-import` job in the enclave opens a merge request on the `catalog` project. A person merges it ([page 03](03-crossing-1-and-intake.md)). The job's token can't merge. The diagram's "seeded once" arrows show only the first copy.

**The manifest.** `lab/seed/manifests/target-a.yaml` lists 7 catalog entries: 3 pinned to an exact version and 4 on a channel. A channel takes whatever the reviewed entry carries now. A pin must be a version the entry still carries. `catalog/tools/validate_manifest.py` fails an unknown id, a missing `requires` entry, or a pin the catalog doesn't carry.

**GitLab in the vetting enclave.** `lab/playbooks/gitlab.yml` builds GitLab CE on `vet-git01` from code. It runs as a podman Quadlet, with HTTPS from the lab certificate authority. The group `supply-chain` holds the projects `catalog` and `manifests`, and also `bundles`, `intake`, `vetting` and `release` (later pages and below). On each project, `main` takes no direct push, even from an admin, and only Maintainers merge. Merges to `catalog`, `manifests`, `intake` and `vetting` also need a passing pipeline.

A runner on the same host uses the docker executor on podman's socket with `pull_policy = never`. A job can use only images already on the host, so nothing is fetched at job time. The `catalog` pipeline runs the unit tests and the catalog validator. The `manifests` pipeline clones `main` of the reviewed catalog and runs that copy's `validate_manifest.py`. The rules that judge a manifest are therefore reviewed with the catalog.

**The lock file and the manifest bot (P1-F1-S8).** A manifest says what people decided. A lock file says exactly what that meant on one day. The `release` project holds a [bot](../06-reference/glossary.md#manifest-bot), `bin/propose_locks.py`. It resolves each manifest against the reviewed catalog, the approved index and the vetting records. When a target's lock should change, it pushes a branch `manifest-bot/<target>` to `manifests` and opens one merge request. The branch holds the manifest and `lockfiles/<target>.resolved.yaml` together. A person reads the diff and merges. The bot never merges and can't write `main`.

- **`check-lock`** runs in the `manifests` pipeline on every merge request and on `main`. It uses the release project's checker with the job token and no secrets. A hand-edited, stale or unapproved lock fails. On `main` it fails `NO_LOCK` for a target until that target's first lock merges. A merge request may add the first lock, so the first lock can merge.
- **The bot's endpoints** come from `bot.json` on `release` `main`, not from pipeline variables. The seed renders the file, and a merge request lands it. Only the secrets and two trigger values come from the environment. A `CI_SERVER_URL` that differs from the file stops the run with `BAD_CONFIG`.
- **`manifest-bot` is a regular lab user,** not a project bot. A project bot belongs to one project, so its pipelines could not clone the other four. The user is Developer on `manifests` only and Reporter on `catalog`, `promotions`, `bundles` and `release`. `manifests` `main` stays protected, so its push there is refused.
- **A first lock needs every unit approved.** After that, a waiting unit holds the entry at its old version. Target A shows why: `gitlab-runner-rpm` needs `openssh-clients`. The owner's side is in `lab/seed/release/README.md`.

## Key decisions

- **One file per product, named by its id.** Reviews see one product per diff. A product we know about but skip stays visible as a comment-only file, with its size in `catalog/SIZING.md`.
- **Pins, not trust.** A missing [pin](../06-reference/glossary.md#pin) is a schema failure, not a convention. Images with no vendor signature are pinned by digest, and the record says so.
- **A pin is only as good as its source.** A pin shows that the bytes are the ones a person approved. It doesn't show that the project published them. So the trust rests on where the reviewer got the pin. An independent source is strongest, such as the project's checksums file, its release page or a second machine. The DMZ's own output is weakest, because it just trusts the DMZ. A suggestion from 2026-11-24 is to record each pin's source in the entry's `notes`. No source here shows it adopted.
- **Closures are measured against the targets, not the sizing image.** An earlier measure used whatever the sizing image already had, so closures came out too small as that image grew. A closure that is too small could hide a dependency that nothing carries. In an enclave, that is an install with nothing to fetch. Design: [RPM closure baseline](../superpowers/specs/2026-11-24-46-rpm-closure-baseline-design.md).
- **A raw URL may float, but never silently.** Some vendors publish one file at one address. A written `latest_url_reason` lets that pass the checker. The SHA-256 pin is the real control, and a reviewer reads the reason.
- **An exception is narrow on purpose.** It names one signature, gives a reason, goes through two reviews, and covers one product. The checker refuses the ones that would hide a real threat, such as EICAR names and limit results.
- **The helper writes two lines and nothing else.** A person reads the diff. The helper never commits, so a bad run can't push a pin nobody saw.
- **Renovate edits one file and never merges.** It changes only version strings in `catalog/sizing/candidates.yaml`, plus two runner package names in a test. The finishing job writes the measured facts. A person merges. One file keeps Renovate's patterns small and ties every bump to a file a person already reads.
- **The reviewer, not Renovate, waits for a release to age.** The RPM source gives no release dates, so Renovate can't wait. The written rule (Joe, 2026-12-04) is to merge a bump only once the release is 14 days old. A security fix is the exception. The first days are when bad or tampered releases come to light. Enforcing it is Phase 2 (#219).
- **A major release gets its own merge request (#221).** With one request per product, a reviewer who wasn't ready for GitLab 20.0 would also lose the 19.x patches. Now the patch request and the major request move on their own. A request that waits moves up to the newest release. So the 14 days count from the version it names now.
- **A person's commit holds the branch.** Renovate then stops updating it, so it can't wipe out a person's fix. The finishing job's commits are left out of that rule (`gitIgnoredAuthors`). The rebase/retry box hands the branch back.
- **The bot proposes and never merges.** A lock that nobody reads is a lock nobody owns. The merge request puts the owner's review between new content and `main`. The runner that holds the bot's secrets takes jobs from protected branches only.
- **Where the bot sends its secrets is in a reviewed file.** GitLab lets a pipeline variable override a project variable, even a protected one. So the endpoints are in `bot.json`, which changes only by merge request.
- **The manifest's home is the enclave's GitLab.** Target intent never sits on the DMZ side. The repo keeps only a seed copy, which `gitlab_seed.yml` proposes once by merge request.
- **The validator comes from the reviewed catalog.** A copy in `manifests` could drift from the catalog.
- **The validators run in one pinned image.** `catalog-tools` is the GitHub CI Python image plus hash-pinned requirements. GitHub CI uses the same Python image and requirements, so the validators match. A new digest must be pinned on purpose.
- **GitLab itself is a recorded bootstrap exception.** Four images were copied once from upstream into the lab registry. They are GitLab CE 19.6.1, the runner, its helper image and a job image. They are pinned by digest in `lab/inventory/group_vars/all.yml`. An offline runner can't fetch its own helper or job image.
- **A backup includes `gitlab-secrets.json`.** `gitlab-backup` leaves it out on purpose, so `gitlab_backup.yml` copies it in beside the tar. Without it, CI variables and runner tokens can't be decrypted after a restore.

## What was proven

Built means merged to `main`. Proven means a check passed and was recorded. Each row names that record.

| Claim | Proof | What it asserts | PR |
|---|---|---|---|
| Content fits the budget | `catalog/SIZING.md`, `catalog/sizing/measured.json` (a measured record) | The active set is 9.32 GiB for one full drop, within the 25 GiB budget. That is 9.21 GiB measured plus 107.6 MiB for ClamAV's database. The database size was measured on 2026-11-22, but `SIZING.md` still lists it as an estimate. | [#5](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/5) |
| Bad entries fail CI on every change | `.github/workflows/catalog.yml` | Unit tests, `validate_catalog.py`, `check_closure.py` and the seed-manifest check run on a hosted runner for each pull request. A failure shows on the PR. CI can't block a merge: `main` is unprotected. Built; CI ran on the PR, with no live lab run recorded. | [#7](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/7) |
| Pins were checked against the vendor | Checked by hand when the entries were written. Recorded in PR #9's body; no check playbook repeats it. | That record shows three things. Each GPG fingerprint verified a real package from its repo. Each cosign key verified its pinned digests. Each sha256 matched a vendor checksum line. | [#9](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/9) |
| GitLab meets its acceptance criteria | `lab/playbooks/gitlab_checks.yml` | Quadlet services run the pinned digests. The certificate validates against the lab CA only. A direct commit to `main` is refused for the admin. A Developer's merge is refused, a Maintainer's allowed. The runner takes a job offline. | [#13](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/13) |
| GitLab survives a restore | `lab/playbooks/gitlab_backup.yml` | A backup, a restore, and `gitlab:doctor:secrets` with no failures. A later `gitlab.yml` run changes nothing. | [#13](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/13) |
| A bad manifest change can't merge | `lab/playbooks/manifest_checks.yml` | `target-a.yaml` has pinned and channel entries, and leaves out at least one active entry. Three test merge requests fail with `UNKNOWN_ID`, `MISSING_REQUIRES` and `PINNED_NOT_IN_CATALOG`, and each merge is refused. | [#15](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/15) |
| SBOMs, scans and a reviewer page run offline | A spike's decision record, in the design's "Vet" stage | On `vet-store01` with no network, syft made SBOMs. Grype scanned an image against a database that arrived through the chain. A report script rendered one HTML page in about ten seconds, with no keys. Built and run once by hand. | [#19](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/19) |
| A new product can be added by following one page | `catalog/ADDING.md`, followed live for Snort 3 community rules (P1-F1-S9). Details in [page 04](04-vetting-recheck.md). | An agent ran the typed steps. They took about 3 minutes up to a green acquire run. The intake then took 41 minutes, and vetting 17. The verdict was `passed`. The page gained one warning, about an import that carries a new schema field. | [#100](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/100) |
| The bot can't write `main` | The bot's own token, tried live on 2026-11-29 at 19:07 UTC (P1-F1-S8) | The bot cloned `manifests` and pushed to `main`. GitLab refused: "You are not allowed to push code to protected branches on this project." `main` kept its commit. | [#146](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/146) |
| The bot reads its endpoints from `bot.json` | Release pipeline 1083, job 796, at 20:01 UTC on 2026-11-29 | The 356 tests passed. The bot read `bot.json`, found `CI_SERVER_URL` equal to it, and stopped at target A with `NO_APPROVED_CONTENT`. Seven RPMs wait for a person. | [#146](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/146) |
| Closures no longer depend on the sizing image | `catalog/sizing/measured.json`, `check_closure.py` | Two live measures, in two different images, gave byte-identical records. `check_closure.py` reported 0 errors. | [#59](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/59) |
| Renovate finds an update and the finisher completes it | Renovate pipeline 321 at 05:42 UTC on 2026-12-04, then MR pipelines 329 and 330 at 06:04 (P1-F1-S10). Record in the plan's "Proof record". | Renovate found gitlab-ee 19.6.2 and opened !43 (RPM) and !44 (image) into catalog `main`. The finisher committed to both and posted `FINISH done`. The first MR pipelines failed on a version-pinned test. After the fix merged and each MR was rebased, both pipelines passed. No job log held a token. Not proven: a base-branch override ([#212](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/212)). | [#203](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/203) |

The manifest and GitLab checks ran against the lab's real GitLab. The spike proves the approach works, not that the chain does it today. SBOMs and scans are next, not built.

## Lab versus production

| Part | In the lab | In production (from the project's plans and docs, not code) |
|---|---|---|
| Review of changes | GitLab CE has no required approvers. "Only Maintainers merge" stands in. | GitLab Premium or Ultimate, with approval rules and the owner as approver. |
| The DMZ copy of the catalog | GitHub's free plan can't protect `main` on a private repo, so pull requests are by convention, with CI green first. | Branch protection or a ruleset that requires the catalog check and an approval. |
| Certificates | A lab certificate authority. The lab has no DNS, so GitLab is reached by IP (`10.77.0.130`). | The organisation's own PKI and DNS names. |
| Network | The switch is flat, and firewalld on each host keeps the zones apart (P1-F0-S4, [page 05](05-lab-and-operations.md)). The enclave has no route to the internet, except vet-store01's telemetry proxy ([page 03](03-crossing-1-and-intake.md)). | A firewall allows only the one push into the enclave. |
| Hosts | `vet-git01` is a Hyper-V VM with 7 GB of RAM and 100 GB of disk. So GitLab runs with memory-constrained settings. | Hosts sized for GitLab's real load. |
| Bootstrap images | Copied once, by hand, into the lab registry. | The same recorded exception, delivered by an approved route. |

## Limits and open items

- **The catalog now travels inward as a reviewed change, but its own check hasn't run.** The enclave's catalog was seeded once by merge request. Later changes arrive by the `catalog-import` job and a person's merge (`catalog/CHANGING.md`, step 8). That is #56 ([PR #60](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/60)), merged to `main`. The 2026-11-28 end-to-end run loaded two catalog drops and opened import MR !39 ([page 03](03-crossing-1-and-intake.md)). `catalog_import_checks.yml`, which proves the import pass by pass, is recorded in `lab/README.md` as not run yet.
- **`ADDING.md` ran once, by an agent.** The Snort 3 example passed on 2026-11-28, so its minutes are a floor for a person. A person following it for the first time is the next test.
- **An exception outlives the bump that added it.** It covers its signature in any file of the product, and it stays for later updates. A real threat that matches the same name would pass. The review, the re-scan and the `waived` list in each verdict narrow this, but they don't close it.
- **The work instructions haven't run end to end.** `catalog/CHANGING.md` is written and its parts were tried. The first full run is the next version bump, tracked in [#16](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/16).
- **#59 tooling in the GitLab catalogs.** PR #59 lists its two catalog merge requests as pending at merge. No later deploy is recorded here.
- **The enclave's catalog pipeline is weaker than the DMZ's.** `lab/seed/catalog/.gitlab-ci.yml` runs the unit tests and `validate_catalog.py`, not `check_closure.py`. The DMZ copy (`lab/seed/dmz-catalog`) and GitHub CI run all three.
- **Only RPM closures are checked.** `check_closure.py` ignores `oci`, `raw` and `ocp` entries. A pinned RPM's dependencies float to the repo's newest build on the day the measure runs.
- **GitLab backups stay on the GitLab host.** A restore needs the same GitLab version.
- **Renovate ran live on 2026-12-04, with one gap.** It found gitlab-ee 19.6.2 and opened two merge requests, and the finishing job worked on both. A base-branch override did not take effect on a manual run, so a one-branch test is not proven ([#212](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/212)). The gitlab-runner leg did not run live. Joe merged !43 at 13:11 UTC and !44 at 13:31 UTC, later the same day.
- **Renovate covers 13 of the catalog's products.** It can't find the AlmaLinux AppStream pair, oc-mirror, the OpenShift sets or the Snort rules. It can propose a major-version jump for every product except bootc, always in a separate merge request. It never proposes a minor release such as 10.4 for bootc. A person sets `support_end`, adds any new dependency, and checks licences and keys. `catalog/RENOVATE.md` lists every limit.
- **The bot has not made a lock yet.** Target A's first lock needs every unit approved. Seven RPMs wait for a person: three `openssh` builds and four `nginx` builds. Until the first lock merges, `check-lock` on `manifests` `main` shows `NO_LOCK`.
- **Live since 2026-11-29:** target A's first lock merge request (MR !15, merged at 21:04 UTC). `check-lock` is green on main. The daily schedule is live.
- **Not yet live (#151):** two things. One is the owner's edit plus `relock` on a live merge request. The other is a bump with no hand steps. Don't read the bot's design as proof of these.
- **A branch whose merge request was closed by hand loses its edits.** The owner's edits count only while the bot's merge request is open. To refuse a move, leave the merge request open with the revert.
- **A bot merge request's CI file comes from its branch.** Anyone who can push a `manifest-bot/*` branch could change it. This gap is older than the bot, and `validate-manifests` has it too. The owner who merges is the guard.
- **Malware scanning and SBOMs are next.** Neither is built.

## Where the code is

| What | Path at `main` |
|---|---|
| Catalog entries | `catalog/entries/` |
| Schemas | `catalog/schema/` |
| Validators and closure check | `catalog/tools/` |
| Sizing, with the record | `catalog/sizing/`, `catalog/SIZING.md` |
| Catalog guide and work instructions | `catalog/README.md`, `catalog/CHANGING.md`, `catalog/ADDING.md` |
| Renovate's coverage, limits and how to work its merge requests | `catalog/RENOVATE.md` |
| The reviewer's runbook for Renovate's merge requests | `docs/04-runbooks/work-renovate-merge-requests.md` |
| Renovate's config and its tests | `lab/seed/dmz-catalog/renovate.json`, `catalog/tools/tests/test_renovate_config.py` |
| The finishing job | `catalog/tools/finish_bump.py` |
| Renovate's project, runner and token | `lab/seed/dmz-renovate/`, `lab/playbooks/acquire_runner.yml`, `lab/playbooks/renovate_bot.yml` |
| Raw pin helper and its tests | `catalog/tools/pin_raw.py`, `catalog/tools/tests/test_pin_raw.py` |
| Target A manifest, seeds | `lab/seed/manifests/`, `lab/seed/catalog/` |
| GitHub CI | `.github/workflows/catalog.yml` |
| GitLab build and checks | `lab/playbooks/gitlab.yml`, `lab/playbooks/gitlab_checks.yml` |
| Seeding and backup | `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/gitlab_backup.yml` |
| Manifest checks | `lab/playbooks/manifest_checks.yml` |
| The manifest bot, its checker and tests | `lab/seed/release/` (`bin/propose_locks.py`, `bin/check_lock.py`) |
| The bot's runner, user and token | `lab/playbooks/release_job.yml` |
| `check-lock`, `relock` and the promotion bridge | `lab/seed/manifests/.gitlab-ci.yml` |
| Per-host GitLab settings | `lab/inventory/host_vars/vet-git01.yml`, `lab/inventory/group_vars/gitlab_servers.yml` |
| Bootstrap and built image pins | `lab/inventory/group_vars/all.yml` |

See also: [README.md](README.md) (overview), [02-dmz-acquire.md](02-dmz-acquire.md), [03-crossing-1-and-intake.md](03-crossing-1-and-intake.md), [04-vetting-recheck.md](04-vetting-recheck.md), [05-lab-and-operations.md](05-lab-and-operations.md).
