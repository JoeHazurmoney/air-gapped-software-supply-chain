# P1-F4-S5: SBOM, scans and reviewer page per image and RPM (design)

- **Story:** P1-F4-S5, "SBOM, scans and reviewer page per image and RPM". Vault: [P1-F4 Vet](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F4%20Vet.md), section S5. Spike: [P1-F1-S6 wd2l reuse](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/spikes/P1-F1-S6%20wd2l%20reuse.md). Decisions P.14, P.16, P.17 and P.18 in `plan/phased-plan.md`.
- **Issue:** [#125](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/125)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F4-S2 malware scan (merged, PR #99); P1-F4-S3 catalog match (`origin/86-p1-f4-s3-catalog-match`); P1-F4-S4 vetting record (`origin/87-p1-f4-s4-vetting-record`); P1-F1-S9 add a product (`origin/100-p1-f1-s9-add-a-product`); P1-F2-S9 repo snapshots (`origin/82-p1-f2-s9-repo-snapshots`). All are treated as merged first.

## Goal and why

S1 to S3 prove a file is the vendor's and is in the catalog. S2 proves it holds no known malware. None of them say whether the software has known holes. A reviewer needs that, and S7 needs it to decide what can promote by itself.

The story's words: every image and RPM gets an SBOM and a vulnerability scan, offline, against the database that came through the chain. One page per drop shows it all to a reviewer. P.18 moved RPM scans into Phase 1, so RPMs are in scope, not just images.

The spike (P1-F1-S6) showed wd2l's tools already do this. syft, grype and `sbom_report.py` ran on the runner image in about 10 s with no network. This story moves that into the vetting job.

## What's in and out

**In:**
- syft SBOMs (SPDX and CycloneDX) for each stored image platform and each RPM.
- A grype scan of each SBOM, against the newest vetted grype database.
- A Trivy secret scan of each image platform. Trivy as a vulnerability scanner stays in Phase 2.
- OS coverage read from grype's output and its database, not from a fixed list.
- One offline HTML page per drop, from wd2l's `sbom_report.py`.
- New record fields: `analysis`, `reports`, and a `decision` block that only S7 fills.
- syft, grype and Trivy in `vet-tools`, pinned by sha256. A `trivy` catalog entry.

**Out:**
- The promotion decision. S7 reads S5's findings and decides.
- SBOMs for raw files, feeds and OpenShift archives. The story names images and RPMs only.
- A second vulnerability scanner (Phase 2).
- Signing SBOMs or attestations (P2-F3).
- Re-scanning vetted drops on a timer when a newer database lands (a later story).

**Anti-goals.** These would fail the story even if every page rendered.
- **A finding that changes the verdict.** Findings go to S7. A rejected verdict means "not authentic or not clean", never "has a CVE" (AC5).
- **A missing scan that reads as clean.** If syft, grype or Trivy fails, the item says so. S7 then sends it for approval.
- **A database fetched from the internet.** grype must never update itself.
- **A secret copied into git.** Trivy's masked match and code lines are dropped before anything is stored.
- **The job falling over on hostile input.** A tool that crashes on one item marks that item. It is never a fault that repeats every hour (S2's lesson).

## The design

```mermaid
flowchart TD
  subgraph run["vet-drops job on vet-git01 (one run)"]
    F["Feed drops vetted first<br/>(S1, S2, S3)"] --> P["VulnDbPicker: newest feed drop<br/>whose grype-db item is usable"]
    P --> V["Stage the DB from quarantine-raw<br/>sha256 check, grype db import,<br/>status and sanity check"]
    D["Each other drop: S1 checks,<br/>S2 scan, S3 catalog match"] --> A{"Item kind and verdict"}
    A -->|"image or RPM,<br/>not rejected"| S["Stage: skopeo copy to oci: layout,<br/>or unpack the RPM payload"]
    A -->|"raw, feed, ocp,<br/>or rejected"| K["analysis: skipped"]
    S --> SY["syft: SPDX + CycloneDX + syft-json<br/>(no network)"]
    SY --> GR["grype on syft-json<br/>(no network, local DB)"]
    S --> TR["trivy --scanners secret<br/>(images only, no network)"]
    GR --> C["Coverage from grype's distro<br/>and the DB's OS table"]
    V --> GR
    C --> AN["analysis per subject"]
    TR --> AN
    AN --> PG["sbom_report.py: one page per drop"]
    AN --> R["S4 records gain analysis + reports"]
    PG --> R
  end
  R --> B[("bundles, vetting branch<br/>vetting/drop.json, records/..., reports/drop/...")]
  AN -.->|"same run"| S7["S7 decision (P1-F4-S7)"]
```

### Where it runs

Inside `vet_drop`, after S2's scan and S3's match, and before S4 builds records. *(Claude's call: then S7's decision and the records land in the same commit, and no new job or trigger is needed.)* The pass is `ctx.analyse.analyse_drop(drop, dm, ctx, items)`. It returns one `Analysis` per subject, keyed by the subject's sha256.

The pass skips any item whose verdict is `rejected`. *(Claude's call: it can't promote, and parsing hostile content that already failed adds risk for no gain.)* `not-checkable` items are analysed, because a reviewer will look at them.

Two subjects with the same sha256 in one drop are analysed once. *(Claude's call: same bytes, same answer, half the time.)*

### The vulnerability database ("the same drop")

AC2 says the database comes "in the same drop". It doesn't: grype-db travels in `-feed` drops (`content/feed/grype-db/`), not with images and RPMs. So this design reads it as "the database that came through the chain". See call 1.

`vuln_db.VulnDbPicker` copies `scan_db.DbPicker`. It picks the newest `-feed` drop whose grype-db item meets all of these:
- its `catalog-match` check passed (S3 matched the archive against the drop's listing);
- no check `failed`;
- every `not-checkable` check has code `NO_OFFLINE_CHECK` or `SCAN_LIMIT` (today's as-built result for grype-db).

Then, once per run, and only when the first drop with images or RPMs needs it. *(Claude's call: a run with nothing to analyse, such as S6's catalog-merge trigger, stays about 2 minutes.)*
1. Stage the archive from `quarantine-raw` by sha256, and check its sha256 again.
2. Check that sha256 against the drop's `latest.json` listing entry, as S3 did.
3. `grype db import <archive>` into `<work>/grype-db`, with no network.
4. `grype db status -o json`: it must say valid, and gives `built` and `schemaVersion`.
5. Sanity check, with stdlib `sqlite3` on the imported file: at least `VULN_DB_MIN_VULNS` (100,000) vulnerability rows and 10 OS rows. *(Claude's call: a DB with its CVEs stripped is the likeliest attack; this catches the crude version.)*

No usable database is the fault `NO_VULN_DB`. The drop gets no verdict and waits, as S2 does with `NO_SCAN_DB`. Only drops with images or RPMs wait. Feed drops are vetted first, so a run can use the database it just vetted.

The record and the page get `vuln_db`: `feed_drop`, `sha256`, `built`, `age_days` at scan time, `schema`, and the grype-db item's verdict code.

### No network (AC1)

The job container must reach Nexus, so it can't run with `--network none`. Each tool run is wrapped in `unshare --user --map-root-user --net`, a fresh network namespace with only a down loopback. Task 1 probes that this works under podman's default seccomp. See call 2 for the fallback.

Every run also sets the offline switches: `SYFT_CHECK_FOR_APP_UPDATE=false`, `GRYPE_CHECK_FOR_APP_UPDATE=false`, `GRYPE_DB_AUTO_UPDATE=false`, `GRYPE_DB_VALIDATE_AGE=false`, `GRYPE_DB_CACHE_DIR=<work>/grype-db`. Trivy gets `--offline-scan --skip-db-update --skip-java-db-update --skip-version-check --cache-dir <work>/trivy`. Each tool also gets `GOMEMLIMIT` (Task 1 sets the value). *(Claude's call: Go tools then collect garbage before the cgroup cap kills them.)*

### Staging (AC8)

- **Images.** `skopeo copy docker://<quarantine>/<repo>@<digest> oci:<work>/oci/<hex>:vet-<hex12>`. syft and Trivy then read `oci-dir:` by path. The name and digest are explicit, so the wrong image can't be scanned. See call 3 for the literal `containers-storage:` reading.
- **RPMs.** `stage.unpack_rpm_tree(path, dest)` reuses S2's cpio reader. It writes regular files and folders only, at cleaned relative paths, under S2's size and count limits. Symlinks, devices, `..`, absolute paths and names over 4,096 bytes are skipped and counted. The `.rpm` itself goes beside the tree, so syft's rpm cataloger records the package. *(Claude's call: the payload is where Go and Java binaries hide, such as the runner's `gitlab-runner`.)*

### The tools

| Tool | Run | Output kept |
|---|---|---|
| syft | `syft scan oci-dir:<dir>` or `dir:<tree>`, `-o syft-json=… -o spdx-json=… -o cyclonedx-json=…` | SPDX, CycloneDX (syft-json stays in the workdir) |
| grype | `grype sbom:<syft-json> -o json`; RPMs add `--distro <VET_EL_DISTRO>:<N>` | the JSON, gzipped |
| trivy | `trivy image --input <oci-dir> --scanners secret -f json` | a reduced JSON (below) |

- `<N>` comes from the RPM header's `.el<N>` dist tag (`rpm -qp --qf '%{RELEASE}'`). No dist tag means the item has no OS coverage. `VET_EL_DISTRO` is `almalinux` in the lab and `rhel` in production. Task 1 confirms the DB's name for AlmaLinux.
- Each run has a timeout (`ANALYSE_TIMEOUT`, 1,800 s) and a memory check first, reusing `clamscan.memory_room_mb` with `VET_ANALYSE_MIN_MB`.
- **A tool that exits non-zero, times out or writes bad JSON** marks that subject `failed`, with code `SBOM_FAILED`, `VULN_SCAN_FAILED` or `SECRET_SCAN_FAILED`. Low memory, a missing tool or a full disk is a fault, as in S2.
- **Trivy output is reduced** to `RuleID`, `Category`, `Severity`, `Title`, `Target`, `StartLine` and `EndLine`. `Match` and `Code` are dropped, even though Trivy masks them. *(Claude's call: no part of a real secret should enter git history.)*

### Coverage (AC4)

wd2l's `coverage()` uses a fixed `OS_DATA` list, so it calls an Ubuntu image uncovered. The change, a documented local edit in the copied `vuln_gate.py`:
- grype's JSON names the distro (`distro.name`, `distro.version`), or the `--distro` given for an RPM;
- the distro is **covered** when the imported DB's OS table lists that name and major version (with its alias table);
- no distro, or a distro the DB lacks, is **not covered**;
- Trivy in secret mode never counts toward coverage.

The OS rows are read once per run with `sqlite3` (`vuln_db.os_rows`). Task 1 confirms the v6 table and column names. The gitlab-runner image is Ubuntu-based, so it is the live proof. A unit test uses a made-up distro that the fake DB lists, then removes it.

### The wd2l copies (AC6)

`lab/seed/vetting/bin/wd2l/vuln_gate.py` and `.../wd2l/sbom_report.py`, copied from `architecture-wiredata-to-log` at commit `3afda9027d9eb75f1266db0dda6cfdb860966c09` (`packaging/container/vuln_gate.py`, `packaging/release/sbom_report.py`).
- Each copy starts with a header naming the repo, path and commit, and listing the local changes.
- Each local change sits between `# LOCAL CHANGE (P1-F4-S5): <why>` and `# END LOCAL CHANGE`. Upstream lines it replaces are kept inside as `# UPSTREAM: <line>`.
- `test_wd2l_copy.py` strips the header, drops the local lines, restores the `# UPSTREAM:` lines, and checks the sha256 against the upstream hash pinned in the test. Task 1 computes those hashes with `git show 3afda90:<path>`.
- `sbom_report.py` runs as a subprocess (`python3 bin/wd2l/sbom_report.py`), so its own `sys.path` line and `import vuln_gate` work unchanged.

S5's only planned local change was `coverage()`. The live run added two in `sbom_report.py`, so an RPM's view lists what syft found inside it. S7 adds the Critical rule in `gate()`.

### The page and the stored reports (AC3)

Two places, chosen by size (Joe, 2026-11-28, after Task 1 measured the files). Git keeps what a reviewer reads. The job's artifacts keep the full files.

On the `vetting` branch of `supply-chain/bundles`, beside S4's records:

```
reports/<drop>/index.html                  one page per drop (sbom_report.py)
reports/<drop>/<hex>/secrets.json          images only, reduced
```

In the `vet-drops` job's artifacts, kept 30 days:

```
reports/<drop>/<hex>/spdx.json.gz          per subject; <hex> is its sha256
reports/<drop>/<hex>/cyclonedx.json.gz
reports/<drop>/<hex>/grype.json.gz
```

- **Why the split.** Task 1 measured about 100 MB of gzipped reports for a 117-RPM drop, and 30 to 50 MB for a big image. In git that is several GB a year. The page, the record's `analysis` and `secrets.json` hold what a reviewer needs.
- **Finding a full file later.** Each record's `reports` list names the file, its sha256 and where it is. The record's `pipeline` block already names the job. After 30 days, a re-vet of the drop writes the files again.
- **The artifact limit.** vet-git01's instance limit on artifact size is raised to 2,048 MB by the job playbook, so one big drop fits. A failed upload fails the job, so it never passes silently.

- The page has one view per image platform and per RPM, and one scan block each. Its header shows the vuln DB's feed drop, build date and age.
- gzip runs with `mtime=0`, so a re-run with the same input writes the same bytes. *(Claude's call: git compresses anyway, but the job's clone and checkout stay small.)*
- A re-vet deletes `reports/<drop>/` from git's index first, in the same commit, as S4 does for records.
- A reviewer opens the page with GitLab's **Download** button, then opens the file in a browser. GitLab shows HTML in a repo as text. The page works offline under its own CSP. The vetting README writes this down in three steps.

### The record (S4's schema grows)

`catalog/schema/vetting-record.schema.json` gains three optional fields. `additionalProperties: false` stays at every level.
- `analysis`: `status` (`ok`, `skipped`, `failed`), `code`, `vuln_db` (above), `coverage` (list of `{distro, version, covered}`), `counts` by severity, `gated` (each High or Critical finding as `{id, package, version, severity, fix}`, at most 500, with `truncated`), and `secrets` (`{rule_id, category, target, line}`, at most 100).
- `reports`: a list of `{kind, path, sha256, location}`. `location` is `branch` (the page and `secrets.json`) or `artifacts` (the SBOMs and the grype JSON). Kinds: `sbom-spdx`, `sbom-cyclonedx`, `vuln-scan`, `secret-scan`, `page`. S4's spec named this field.
- `decision`: reserved for S7. Shape: `result` (`auto`, `approval`, `blocked`), `reasons` (list of `{code, detail, findings}`), `waived`, `policy_commit`, `exceptions_sha256`, `decided_at`. S5 never writes it, and a test proves that. *(Claude's call: one schema change, one trip through the catalog import, as S4 did for `approval`.)*

The verdict item gains `analysis` (without `gated` and `secrets`, to keep the file small). Its `schema` stays `1`.

The schema change must reach vet-git01's catalog before the vetting MR merges. So it goes GitHub PR, then the dmz-git01 catalog seed MR, then the next drop's catalog import (P1-F1-S5). A vetting MR merged first gives `ERROR BUG <drop> RecordInvalid` on every drop.

### Tools in `vet-tools` (AC7)

syft, grype and Trivy are release binaries from GitHub, pinned by version and sha256, as cosign is today. `test_tool_pins.py` checks that the Containerfile's syft and grype sha256 equal `catalog/entries/syft.yaml` and `grype.yaml`, and Trivy's equals the new `catalog/entries/trivy.yaml`. The new image digest is pinned in `bootstrap_built_images.vet_tools`. `tools.py` records all three versions in each drop's `tools` list. See call 4.

### Log lines

`OK`, `SUMMARY` and `RECORDS` lines don't change. New lines:
- `VULNDB <feed-drop> built <date> age <n>d` once per run;
- `ANALYSIS <drop> ok=<n> failed=<n> skipped=<n>` after each drop's pass;
- in a dry run, `PLAN <drop> - analyse <n>`.

## Interfaces

**Offered to later stories:**
- **P1-F4-S7 (G3):** `Analysis` objects in the same run (`status`, `code`, `coverage`, `vuln_db`, `secrets`, and `findings`: the full list in wd2l's `grype_findings` and `trivy_findings` shape, kept in memory only); the `decision` block in the schema; `wd2l/vuln_gate.py` with its copy test.
- **P1-F5-S1 (G4):** the record's `analysis` and `reports`. A promoted file's reviewer page is the `page` path.
- **P1-F5-S2 (G4):** `ocp` items carry `analysis.status: skipped`, code `NOT_ANALYSED`.
- **P1-F4-S6 (G2):** nothing new to trigger. A run gets longer (see Cost), inside the same `resource_group: vetting` and 3 h timeout.

**Assumed from earlier stories:**
- **S2 (merged):** `stage.py`'s cpio reader and limits, `clamscan.memory_room_mb`, `ToolError` faults, feed drops first, `note_verdict`.
- **S3 (in flight):** each item's `catalog-match` check, and grype-db matched by `listing`.
- **S4 (in flight):** `records.build(verdict, pipeline)`, `records.subjects(item)`, the schema at `catalog/schema/`, its test copy, `vbranch.clear_records(drop)`, the `RECORDS` line.
- **S9 (in flight):** the `waived` field on a check, and raw tar members in `stage.py`. S5 must not break them.
- **P1-F1-S5 (merged):** the catalog import that carries the schema change inward.

## Acceptance criteria

1. For every non-rejected image platform and RPM in a drop, the `vetting` branch holds an SPDX and a CycloneDX SBOM. syft ran in a fresh network namespace (or the agreed fallback), and the log says which.
2. grype scans each SBOM against the picked feed drop's DB. Its sha256 was checked before import, and `grype db status` said valid. The record and the page show `feed_drop`, `built` and `age_days`.
3. With no usable grype-db, a drop with images or RPMs gets no verdict, and the log says `ERROR NO_VULN_DB`. A drop with only raw files still gets one.
4. One `reports/<drop>/index.html` per drop opens offline in a browser. Every record of an analysed subject lists its reports with matching sha256 and their `location`. The SBOMs and grype JSON are in the job's artifacts, not on the branch.
5. Coverage comes from grype's output and the DB's OS table. The Ubuntu-based gitlab-runner image shows as covered (wd2l's fixed list would say not). A unit test proves a distro the DB lacks is not covered.
6. No finding changes a verdict. A unit test with a Critical finding keeps `passed`.
7. A tool crash on one subject marks only that subject `failed`, with its code. The drop still gets a verdict.
8. Both wd2l copies have the header, and `test_wd2l_copy.py` passes. Changing any upstream line makes it fail.
9. `vet-tools` holds syft, grype and Trivy at the catalog's sha256 (`test_tool_pins.py`). Its new digest is in `bootstrap_built_images.vet_tools`.
10. Images are copied by digest to an `oci:` layout under an explicit `vet-<hex12>` name (or the AC8 reading Joe picks).
11. Trivy's secret scan runs offline on each image platform. A real-tool unit test finds a generated token in a test layout. The token appears in neither the stored JSON nor the page, but the rule and file do.
12. The record schema accepts `analysis`, `reports` and `decision`. The vetting job never writes `decision`.
13. One to three screenshots in `lab/tools/screenshots/`. The spec and plan are copied to the vault.

## The live proof

Outside :47 to :58 and 01:40 to 02:20 UTC. Joe gives the go-ahead (the plan's live task).

1. Merge the catalog PR (schema and `trivy` entry). Seed it to dmz-git01, then let the next drop carry it inward. Merge the import MR on vet-git01.
2. Build `vet-tools`, pin its digest, and merge the vetting seed MR.
3. Run the vetting pipeline with `VET_AGAIN=<latest -oci drop>`, then the latest `-rpm` drop.
4. Check the log: `VULNDB`, `ANALYSIS`, the offline wrapper, and no `ERROR`.
5. Download the OCI drop's page and open it. Show the gitlab-runner view: Ubuntu covered, the git-lfs Go findings, the DB date.
6. Open one RPM record on the `vetting` branch and show `analysis` and `reports`.

**Screenshots:** `p1-f4-s5-page-runner.png` (the page, runner view), `p1-f4-s5-page-rpm.png` (an RPM view with the DB header), `p1-f4-s5-record.png` (an RPM record). No tokens or passwords are on screen.

## Cost in the lab

Estimates; Task 1 measures each and writes the real numbers to the as-built page.
- **Image:** `vet-tools` grows by about 330 MB (syft, grype, Trivy).
- **Disk per run:** the DB (about 207 MB packed, about 1 to 1.5 GB imported); one image at a time (gitlab-ee: 1.44 GiB copy, a few GB of syft and Trivy unpack). Peak about 10 GB under the workdir, removed after. vet-git01 has 85 GB free on `/var`.
- **Memory:** syft, grype and Trivy run one at a time, never beside `clamscan`. Each must stay under the 1,800 MB cap. Measured (2026-11-28): `memory.peak` counts file cache, so it sits near the cap. Working (anon) memory is under 1,300 MB for every tool and the page with `GOMEMLIMIT=1000MiB`, and nothing was killed. Joe chose to judge the gate on working memory.
- **Time:** measured about 1 minute of tool time for the three probe images, and 7 minutes for 117 RPMs (5 without one 552 MB RPM). S9's 1,104-RPM snapshot would take about 68 minutes.
- **Branch growth:** the pages and `secrets.json` only. Pages measured 1.2 to 28.6 MB each. The full files would have added about 100 MB per RPM drop, so they go to artifacts.

## Risks

- **The grype DB can't be proven.** Anchore signs nothing. A hostile DMZ could ship a DB with CVEs removed, so S7 says `auto` wrongly. The listing match, the sanity check and the shown age limit this. See call 5.
- **`unshare` may be blocked** in the job container. Task 1 finds out before any code is written.
- **syft or Trivy memory on gitlab-ee** may pass the cap. Task 1 measures. A cap hit is a fault, so it repeats hourly until fixed.
- **Third-party RPMs** (EPEL, GitLab) have no OS advisories in the AlmaLinux data. grype then finds only language matches in their files. The page says this plainly; S7 call 4 covers it.
- **Time on big RPM drops** may crowd the 3 h timeout once S6 triggers runs on catalog merges.
- **Hostile package names** reach the page. `sbom_report.py` escapes them and the page has a CSP; a unit test checks one with `<script>`.

## Calls for Joe

1. **Which DB counts as "the same drop".** (A) The newest feed drop whose grype-db item passed what can be checked. (B) Put the DB into every OCI and RPM drop. **Recommend A:** it is the DB that came through the chain, and B adds about 200 MB to each drop. If B, acquire and intake change, and the picker reads the drop itself.
2. **The no-network fallback.** If Task 1 shows `unshare` can't run, (A) run the tools with the offline switches only, recorded as part of P.14's Phase 1 exception, or (B) stop and add a second runner with `network_mode = "none"`. **Recommend pre-agreeing A:** the switches worked in the spike, and B needs the staged content handed between jobs (GBs of artifacts). If B, add a task and a runner config change.
3. **How to read AC8 ("loaded under an explicit name").** (A) An `oci:` layout by digest with an explicit name. (B) Literally `containers-storage:<name>`. **Recommend A:** it meets the intent (never scan the wrong image), and B unpacks each image again in vfs storage, about 4 GB more for gitlab-ee. If B, staging and disk cost change.
4. **Where the tools come from.** (A) Bake them into `vet-tools` from GitHub at bootstrap, pinned to the catalog's sha256, with a test. (B) Install them from vetted raw drops. **Recommend A:** the job can't vet its own scanner before it has one, and the test keeps both pins equal. If B, a bootstrap step and an image rebuild per drop are added.
5. **How far to trust an unsigned DB in Phase 1.** (A) Accept it with the listing match, the row-count check and the shown age. (B) Also require a second, independent source before `auto`. **Recommend A for Phase 1:** B needs Trivy's DB, a Phase 2 item. If B, S7 sends every item for approval until then.

## Claude's calls

- **Runs inside `vet_drop`, not a new job:** the decision and records share one commit, and S6 needs nothing new.
- **Rejected items aren't analysed:** they can't promote, and it avoids parsing failed hostile content.
- **Same sha256 analysed once per drop:** same bytes, same result.
- **The grype-db item may be `not-checkable` only for `NO_OFFLINE_CHECK` or `SCAN_LIMIT`:** those are today's known codes; anything else is new and suspect.
- **A row-count sanity check on the DB:** cheap, and it catches a stripped DB.
- **RPM payloads unpacked to cleaned paths:** syft needs paths to find binaries, and S2's reader already limits size.
- **`--distro` from the dist tag, with `VET_EL_DISTRO`:** an RPM has no `/etc/os-release`, and the lab and production differ.
- **Trivy JSON reduced before storage:** no part of a secret enters git.
- **Reports gzipped with `mtime=0`:** smaller clones, and the same input gives the same bytes.
- **The `decision` block is reserved now:** S7 then needs no second catalog import.
- **The verdict file carries `analysis` without the finding lists:** the record holds the detail.
- **The secret path is proven by a real-tool unit test:** a planted token never has to enter a real drop, as S2 kept EICAR out of the repo.
- **`GOMEMLIMIT` on each tool:** Go collects garbage before the cgroup cap kills the run. Set to 1,000 MiB: it cut syft's working memory on gitlab-ee from 1,656 MB to 1,001 MB at the same speed.
