# vetting

This project is the vetting job (P1-F4-S1). It also holds the malware scan (P1-F4-S2), the catalog match (P1-F4-S3), the vetting record (P1-F4-S4), the SBOM, scans and reviewer page (P1-F4-S5), the promotion decision (P1-F4-S7), and the promote stage (P1-F5-S1). It runs in the vetting enclave on vet-git01.
It re-checks each drop that the intake loaded into quarantine, against the catalog kept on vet-git01, and records a verdict for each one.

## What the job does

Every hour it reads the ledger, which is the `drops` branch of `supply-chain/bundles`. It picks every drop that is `loaded` and has no verdict yet.
For each one it reads the drop's map from `quarantine-raw` in Nexus, checks every item, and writes one verdict file, `vetting/<drop>.json`, to the `vetting` branch of the same project. It also writes one record per file in the same commit (see "The vetting record").

- A DMZ record only says where to look. It never says whether something is good. Every check is against the catalog's own entry.
- The job reads the catalog once, at the start, from the `main` branch of the `catalog` project. Every verdict records that commit.
- The job can't write to Nexus. It moves nothing out of quarantine. A verdict is advice for the promote job (see "Promotion").
- `-catalog` drops are skipped. The catalog is reviewed by merge request.
- After the checks, every image platform and RPM that was not rejected gets an SBOM and a vulnerability scan, and every image gets a secret scan. They only report. They never change a verdict (see "The SBOM and scan pass").
- Last, each item gets a promotion decision: `auto`, `approval` or `blocked`. The job only writes the decision. It never promotes anything (see "The promotion decision").
- A verdict file means the drop is vetted. The job never picks it again by itself, even when the verdict is `not-checkable`. There is no automatic retry.

## The malware scan

After the checks above, the job scans every item with ClamAV (`clamscan`). It scans the files in the drop, and also what is inside them: archive members, the payload of each RPM and the layers of each image. The job reads an RPM's payload as a cpio stream and stages each member as its own file, because ClamAV's scan-size budget is per file. One file holding a whole 550 MB payload of packed images ran out of budget. Every item gets a `malware-scan` check, and it is always the first check in the item's list. A detection beats the other codes, so a file that is both malware and a hash mismatch is `MALWARE_FOUND`.

- **The database rule.** The job scans with the newest `-feed` drop whose three ClamAV files all passed vetting. A drop vetted earlier in the same run counts. That is why `-feed` drops are vetted first in each run, then the rest, each in name order. The files are fetched from quarantine and must hash to what the verdict recorded.
- **No database is a fault.** With no vetted database yet, a drop waits: it gets no verdict, and the next run tries again. A drop never gets a verdict without a scan, unless its drop check failed. Then it has no items to scan.
- **A partial scan is never `passed`.** A limit, an encrypted archive, a failed unpack or a crash is `not-checkable`.
- **The size limit.** ClamAV 1.4.6 can't scan a single file over 2 GiB minus 1 byte. The job sets both size limits to 2047 MB, so such a file is a loud `SCAN_LIMIT`, not a silent skip.
- **The time limit.** A file that takes over 10 minutes is a loud `SCAN_LIMIT`. One `clamscan` run that gives no answer in 30 minutes is split in half to find the file at fault.
- **A dry run scans too.** A dry run means "check, but write nothing", so the scan runs and the PLAN lines show its codes.

The scan adds codes. `MALWARE_FOUND` is under `rejected`. The rest are under `not-checkable`.

### Scan exceptions

A product's catalog entry may list `scan_exceptions`: known false positives, each with a signature name and a reviewed reason. They let a harmless hit pass for that one product. They never apply to another product.

- **Where they come from.** The job reads the item's passed `catalog-match` check. Its `entry` names the catalog entry, and that entry's list is used. The label the DMZ put on the file is never used. A file whose bytes match no entry gets no exceptions, so its hit rejects. A match made by file name alone, such as a supporting file or a `.cvd` database, gets none either, because no bytes were pinned.
- **The name must match exactly.** It is the name `clamscan` prints, with no wildcards. An exception is tied to a signature, not to a file: it applies in any file of that item. A malformed list, or a list item without a valid `signature` and a `reason` of at least 20 characters, waives nothing and never stops the job.
- **The re-scan.** A plain scan reports one hit per file, so it could hide a second hit behind a listed one. When a hit is listed, the job scans that file again with `--allmatch`, before it deletes the staged copy. The re-scan names every hit. Each file with a listed hit gets its own full re-scan, which loads the whole database again. A listed hit in many members of one archive costs one re-scan each, in time and memory.
- **What passes.** The file passes only if every hit, in the first scan and the re-scan, is listed. Any unlisted hit is `MALWARE_FOUND`. A crashed re-scan is `SCAN_CRASHED`. A limit, an encrypted file or a read error in either scan keeps its usual code. A listed hit with no re-scan is `NOT_SCANNED`. So is a re-scan that does not repeat the listed hit the first scan named, because then the two scans disagree and neither can be trusted.
- **`limit` and `encrypted` are never waived.** Only a `found` result can be.
- **What the verdict records.** A passed `malware-scan` check gets a `waived` list. Each entry has the `signature`, the `file` (a member of an archive is named as such) and the catalog's `reason`. The list is sorted, with each signature and file once. The detail line ends with `nothing found except waived: <names>`. A check with no waived hit has no `waived` key. The vetting record copies the check, so it carries the list too.

## The catalog match

A good file is not always a file we asked for. The AlmaLinux key signs about 1,100 BaseOS packages, but the catalog names 32. Before this check, any of the other thousand would pass.
So every item also gets a `catalog-match` check. It asks one question: does the merged catalog name this item? "Merged" means the `main` branch the job already reads. The catalog is the list of approved products, so only approved products can pass.

- **Identity comes from the bytes.** A DMZ record only picks which catalog entry to compare with. The match then uses what the file itself shows: the signed RPM header, the stored digest, the file's hash. A record's `product_id` or `nevra` proves nothing alone.
- **It is the last check in the item's list.** `malware-scan` is first and `catalog-match` is last. When an earlier check already failed, its code decides the verdict code. The match decides only when nothing else failed.
- **A stray item is rejected on its own.** The rest of the drop keeps its verdicts. The drop check stays whole-drop only for a broken map.
- **Why it matters later.** Promotion (P1-F5) may move only items whose verdict is `passed`. A rejected item stays in quarantine, as evidence.

The item gets a `catalog_match` field with the entry it matched, how, and the value it found:

```json
"catalog_match": {"entry": "almalinux-10-baseos", "by": "nevra", "value": "jq-1.7.1-13.el10_3.x86_64"}
```

`by` is `nevra`, `digest`, `sha256`, `file-name`, `metadata`, `listing` or `ocp`. The field is `null` when the match did not pass, **and for every rejected item**. A malware hit on a file whose match passed is rejected, so its field is `null` too. A `not-checkable` item keeps it when the match passed, such as a supporting file.
The verdict file stays `schema: 1`, because a field was added and none changed.

### The rules, by kind

| Item | It matches when |
|---|---|
| No record, or a `product_id` with no active entry | Never. `rejected NOT_IN_CATALOG`. A commented-out entry is not active. |
| The record's ecosystem is not the entry's | Never. `rejected WRONG_ECOSYSTEM`. |
| RPM package, entry with `packages` | The NEVRA in the package's own signed header is in the list. The header is read only after the signature passed. |
| RPM package, entry with `whole_repo: true` | The header NEVRA is in the group's verified `primary.xml`, and the file's sha256 equals the checksum listed there. |
| RPM `repomd`, `repomd-signature` | The file is named `repomd.xml` or `repomd.xml.asc`, to match its role. |
| RPM `primary`, `updateinfo`, `modules` | The `repodata` check passed: the signed `repomd.xml` lists this file with this hash. |
| Any other file in an RPM group | Never. An RPM entry names packages and repository metadata, nothing else. |
| Image | The `index` check passed: a pinned index names every stored manifest. A keyless-signed image gets this check too. |
| Raw file with a `sha256` pin | Its hash equals the pin. |
| Raw supporting file (`checksums`, `checksums-signature`, `listing`) | Its name is the base name of one of the entry's URLs for that role. The verdict stays `not-checkable SUPPORTING_FILE`. |
| ClamAV database (`clamav-cvd` feed) | Its name is in the entry's `source.files`. |
| Feed with a vendor listing (grype-db) | Its sha256 equals the checksum in the drop's one `listing` file for that product. The verdict stays `not-checkable NO_OFFLINE_CHECK`. |
| OpenShift archive | S1's `packages` and `additional_images` checks passed, and every operator package with a filtered catalog in the archive is one the entry pins. |

A few of these need more words:

- **RPM headers.** The job builds the NEVRA as `name-[epoch:]version-release.arch`, with no epoch when it is 0. A record whose `nevra` differs from the signed header is `rejected RECORD_MISMATCH`, even if the header is in the catalog. That points to a DMZ bug or tampering, and a `RESEND` fixes it cheaply.
- **Whole-repo entries.** No active entry uses `whole_repo` yet (S9 adds the first), so this rule is built and unit-tested but dormant. It needs exactly one `primary.xml` that the signed `repomd.xml` lists. Without one, the package is `not-checkable NO_PRIMARY`.
- **Reading `primary.xml` is bounded,** because the DMZ chose its bytes. The job reads at most 128 MiB of XML, refuses a DOCTYPE or ENTITY, and limits depth (6 levels) and element counts (200,000 packages, 100,000 elements in one). Each package is dropped from memory as soon as it is read. A file that breaks a limit is `not-checkable NO_PRIMARY`, with the reason in the detail.
- **Zstandard `primary.xml`.** The job tries Python's `compression.zstd`, then `python3-zstandard`, then the `zstd` program that `vet-tools` carries, through a pipe. With none of them, the code is `DECOMPRESS_UNSUPPORTED`.
- **OpenShift.** The catalog pins operator versions and a few extra images, not every image in an archive. An extra operator package is rejected. Image revisions that no pin reaches are **counted in the `manifests` check, not rejected**. The follow-up is [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95): walk from each pinned bundle to its images, and reject what is left. The extra-package rule is one switch, `EXTRA_PACKAGES_REJECT` in `check_ocp.py`. The live check (AC6) on a real archive must confirm it. If oc-mirror adds packages of its own, the switch goes off before the seed merge, and those packages join #95 as a count.

### The coverage guard

The intake lists every `content/` file in an item or under an image folder. The job now checks that too. Every `content/` path in `SHA256SUMS` must be in at least one item. The guard doesn't look for a path in two. A gap is the drop check `BAD_MAP`, with up to 20 paths named, because the intake could not have written such a map.
This keeps "every item gets a `catalog-match`" literal.

### The catalog wait

A catalog change reaches vetting before a person merges its import. A catalog drop and the new product's content drop arrive together, and vetting runs 30 minutes later. Without a wait, every catalog change would reject the new product's files, and people would learn to ignore rejects.

- **When a change is in review.** The newest loaded `-catalog` drop has no `imports/<drop>.json` on the ledger yet. Or its record is `mr-opened`, and its `dmz_commit` is not the commit in `.dmz-import` on the catalog's `main`.
- **Which drops wait.** A drop waits only when both hold. Its date and number are the same as that catalog drop's or later (the number compared as a number). And it has an item the change could affect: a `product_id` with no active entry on `main`, or an entry that differs between `main` and the import's branch. Older drops are vetted now, and so are feeds whose products the change doesn't touch. When the import is unknown, every product counts as changed: before its record exists, and when its branch can't be used.
- **The import's branch** is read-only, with the job's usual token, and decides only whether to wait. It never judges an item. If it can't be used, the import counts as unknown, and newer drops wait up to the cap. That covers a failed clone and a file that can't be parsed. It also covers a branch that is too big: one file over 1 MiB, over 5,000 files, or over 8 MiB in all. So an unreadable branch delays vetting by up to a week. A future handled_at counts as past the cap, so no drop waits forever. We chose that over a false reject (Joe, 2026-11-27).
- **What a wait looks like.** The log says `WAIT <drop> catalog <catalog drop> in review`. No verdict is written, the run exits 0, and the `SUMMARY` line contains `, <n> waiting`. In a dry run it comes before `, nothing written`.
- **The cap.** `VET_CATALOG_WAIT_HOURS` (default 168, a week) counts from the drop's `handled_at` in the ledger. A missing or unreadable `handled_at` counts as past the cap. Past it, the drop is vetted against `main` as it is, and the log says `WARN CATALOG_WAIT_OVER <drop>`.
- **Unknown means wait, up to the cap.** With no import record yet, the log shows only the `WAIT` lines. If the record's branch can't be used, the job prints `WARN CATALOG_WAIT_INPUT cannot read the import, so newer drops wait for it up to the cap: <reason>`. If the imports folder or `.dmz-import` can't be read, the job can't tell a pending import from a merged one, so it prints `WARN CATALOG_WAIT_INPUT no wait: <reason>` and vets. The reason is the error type only, because the text could come from the DMZ. So a hostile catalog drop can delay a verdict by a week at most, and never makes anything `passed`.
- **`VET_AGAIN` never waits.** A person asked for it.
- **A late drop is judged by the new `main`.** If the change removed an old build, that build is rejected. "Merged" means what is approved now.

## The SBOM and scan pass

A reviewer who must decide on a drop needs to know what is inside it and what is wrong with it. So after the malware scan and the catalog match, the job looks inside each image platform and each RPM. It does this once per file, even when a drop holds the same file twice.

- **What runs.** `syft` writes an SBOM in two formats, SPDX and CycloneDX. `grype` scans that content for known vulnerabilities. For an image, Trivy also scans for secrets such as keys and tokens. Trivy does nothing else, so its secret scan never counts as vulnerability coverage.
- **What is scanned.** An image platform is copied from the registry to a local folder by digest, and the scan names that folder, so it can never scan the wrong image. An RPM is unpacked to a tree of its files, because syft needs paths to find programs.
- **Findings never change a verdict.** The verdict is still what the checks said. The findings go to the promotion decision (P1-F4-S7), which reads them.
- **A tool failure is not "clean".** If a tool fails on a file, that file's `analysis` is `failed` with a code, and only the parts that finished are kept. The drop still gets its verdict. Nothing reads a `failed` analysis as "no findings".
- **Skipped.** A rejected item is `skipped REJECTED`, because nothing leaves quarantine on a rejection. A file that is not an image or an RPM is `skipped NOT_ANALYSED`.
- **Drops with nothing to analyse.** Raw, feed and OpenShift drops (names ending `-raw`, `-feed` or `-ocp`) hold no images or RPMs, so they need none of this setup.

### The vulnerability database rule

grype needs a vulnerability database. It travels in `-feed` drops, not in the image or RPM drops it scans. So the job uses the newest `-feed` drop whose grype-db item passed everything the job can check offline. Anchore signs nothing, so these checks are all the proof there is.

- **The listing check.** The file's sha256 equals the checksum in that drop's own vendor listing. A grype-db item may be `not-checkable` only with `NO_OFFLINE_CHECK` or `SCAN_LIMIT`. Any other code, or any failed check, means the item is not trusted.
- **Import, then look inside.** The job runs `grype db import` and `grype db status`. It then opens the database with SQLite and counts rows. A database with fewer than 100,000 vulnerability rows, or fewer than 10 operating-system rows, is refused. A stripped database is the likeliest attack, because it would hide findings.
- **The age is shown, not enforced.** Every report says which feed drop, its build date and its age in days. A reviewer can judge an old database.
- **No database is a fault.** A drop with images or RPMs and no usable database gets no verdict, and the next run tries again. The log says `ERROR NO_VULN_DB`.

### Coverage

A scan with no match is only worth something if the database knows that operating system. So each scan records its coverage: the distro, its version, and whether the database has that OS. For an image, grype reads the distro from the image. For an RPM there is no `/etc/os-release`, so the job takes the number from the `.el<N>` tag in the release, and the name from `VET_EL_DISTRO`. A distro the database does not cover is shown as not covered, and the page says so.

### No network

The job container must reach Nexus, so it cannot run with no network. Each tool run is wrapped in `unshare --user --map-root-user --net --`, which gives it a fresh network namespace with no way out. The tools' own offline switches are set as well. This matters because the tools read hostile input. Only `PATH`, the locale and `HOME` pass to a tool. The job's tokens never do. The first log line of a run says which mode is in use (`INFO analysis network: ...`).

### Memory

Go tools can use a lot of memory on a big image. Two settings limit this. `VET_ANALYSE_MIN_MB` is the room the job must have before each tool run and before it builds the page. `GOMEMLIMIT` is set to 1,000 MiB on each tool, so Go cleans up before the container's cap kills it. Memory is judged on the working set (anonymous memory), not on `memory.peak`, because `memory.peak` counts file cache that the kernel can drop. Joe chose this on 2026-11-28. Low memory, or an out-of-memory kill during a run, is the fault `NO_MEMORY`, and the next run tries again.

Grype's report is read in a short-lived child process. A big image's report is about 209 MB and takes about 1 GB to parse. CPython keeps much of that memory after the parse, so Trivy's gate failed on the live run (1,484 MB free, 1,500 MB needed). The child loads the file, rewrites it without job paths and boils it down to the summary. Only the summary comes back, and the child's memory returns to the kernel when it exits. The job needs the same room before the child starts. A child that the kernel's out-of-memory killer ends is `NO_MEMORY`. A child that dies in any other way is `VULN_SCAN_FAILED` for that subject.

### Where the reports go

The files are big, so they go to two places, chosen by size.

| Where | What | How long |
|---|---|---|
| The `vetting` branch of `supply-chain/bundles` | `reports/<drop>/index.html` (the page) and `reports/<drop>/<hex>/secrets.json` (images only) | Kept by git |
| The job's artifacts | `artifacts/reports/<drop>/<hex>/spdx.json.gz`, `cyclonedx.json.gz` and `grype.json.gz` | 30 days |

`<hex>` is the sha256 of the image platform manifest or the RPM. Each record's `reports` list names every file, its sha256 and where it is (`branch` or `artifacts`). The record's `pipeline` block names the job that holds the artifacts. After 30 days, `VET_AGAIN=<drop>` writes the files again. The `secrets.json` file holds only the rule, category, severity, title, file and line numbers. It never holds the matched text, so no part of a secret enters git.

### How a reviewer opens the page

1. In GitLab, open `supply-chain/bundles`, switch to the `vetting` branch, and go to `reports/<drop>/index.html`.
2. Click **Download**. GitLab shows an HTML file in a repository as text, so you can't read it in place.
3. Open the downloaded file in a browser. It works offline and needs no network.

The page has one view for each image platform and each RPM. It shows the SBOM, the findings by severity and the secret scan. For the full SBOMs and scans, open the job named in the record's `pipeline` block, and download its artifacts within 30 days.

The page is built by `bin/wd2l/sbom_report.py`, run as a separate process. If it fails, or the drop's files are too big for the room, the log says `WARN PAGE_FAILED`. The SBOMs and scans are still stored, and the records have no `page` entry. That is a warning, not a fault, because trying again every hour would not help.

### New codes

These are the `analysis` codes. A `failed` or `skipped` subject carries one.

- `SBOM_FAILED`: syft failed, timed out, or wrote a file that is missing, empty or cut off.
- `VULN_SCAN_FAILED`: grype failed, or exited 0 with no `matches` list. That is never read as "no findings".
- `SECRET_SCAN_FAILED`: Trivy failed or did not print a Trivy report.
- `STAGE_FAILED`: the bytes could not be put in place for the tools. For an RPM that means the payload is over the unpack limit, could not be read cleanly, or rpm could not read the header. It also covers an item that names no product.
- `NOT_ANALYSED`: skipped. The item is not an image or an RPM.
- `REJECTED`: skipped. The item was rejected, so nothing was analysed.

Faults write no verdict, and the drop is tried again on the next run: `NO_VULN_DB`, `NO_MEMORY`, `NO_SPACE` and `TOOL`. They are in the log list below.

## The three verdicts

Each item gets one verdict, and a `not-checkable` or `rejected` item always has a code.

- `passed`: every check ran and passed.
- `rejected`: a check ran and failed. A failed check is a verdict, and it is written down.
- `not-checkable`: a pin or some evidence is missing, so the job can't tell. It never counts as `passed`, and it is never promotable on its own; P1-F5 decides what a person may do.

When checks are combined, `rejected` beats `not-checkable`, and `not-checkable` beats `passed`.

A fault is not a verdict. A Nexus 5xx, a tool that won't run, a full disk or a failed git push writes no verdict for that drop. The next run tries again.

### Codes for `not-checkable`

- `SUPPORTING_FILE`: a checksum or similar file. The product file's hash pin is the check.
- `NO_OFFLINE_CHECK`: the catalog pins no hash and the vendor signs nothing, or a keyless signature needs the vendor's transparency log.
- `METHOD_NOT_SUPPORTED`: no check exists yet for this ecosystem and method.
- `NO_PIN`: the catalog entry pins no key (`gpg_fingerprint` or `cosign_key_sha256`).
- `NO_EVIDENCE`: the drop has no copy of the vendor's key, signature or index manifest. Drops from before the evidence change have none.
- `NO_REGISTRY`: no registry reader was set up. This should not happen in a real run.
- `UNTRUSTED_HEADER`: the package's signature did not pass, so its header was not read and nothing was matched.
- `NO_PRIMARY`: a whole-repo package has no single verified `primary.xml`, or the file broke a size, depth or count limit.
- `DECOMPRESS_UNSUPPORTED`: a whole-repo `primary.xml` is zstd, and neither Python, `python3-zstandard` nor the `zstd` program can read it.
- `BAD_ENTRY`: an RPM entry has neither `source.packages` nor `source.whole_repo: true`, or both. The catalog is at fault, not the drop. OpenShift entries reuse the code.
- `NO_LISTING`: a feed file whose drop has no single vendor listing beside it.
- `NO_REPOMD`, `MULTIPLE_REPOMD`, `NO_VENDOR_SIGNATURE`: the repository metadata is missing, has more than one `repomd.xml`, or has no `repomd.xml.asc`.
- `UNPINNED_REPO_KEY`: the repository metadata is signed by a key the catalog does not pin. The RPMs themselves are still checked against the pinned package key.
- `SCAN_LIMIT`: a size, count, recursion or time limit was hit, so ClamAV did not look at all of it. This includes a single file over 2 GiB minus 1 byte and a file that took over 10 minutes.
- `SCAN_UNREADABLE`: an archive is encrypted, ClamAV could not read a file, or something could not be unpacked.
- `SCAN_CRASHED`: ClamAV crashed on a file, or gave no answer for 30 minutes on that file alone. A run killed for lack of memory is not this. It is the fault `NO_MEMORY`.
- `NOT_SCANNED`: nothing in the item could be scanned.

### Codes for `rejected`

- `HASH_MISMATCH`: a raw file does not hash to the catalog's pin.
- `NOT_LISTED`: a ClamAV database that the entry does not list.
- `SIGNATURE_INVALID`: a signature failed, or its key is expired or revoked.
- `CORRUPT_CVD`, `CORRUPT_RPM`: the file can't be read as a ClamAV database or an RPM.
- `KEY_MISMATCH`: the key file is not the key the catalog pins.
- `REPODATA_MISMATCH`: the repository metadata does not match its signed `repomd.xml`.
- `STORED_DIGEST_MISMATCH`: the registry's manifest does not hash to the digest the drop lists.
- `NOT_IN_CATALOG`: the catalog doesn't name this item. The record names no active product, or the file isn't a package, digest, hash, file or listing the entry states. S1 had this as `not-checkable`.
- `WRONG_ECOSYSTEM`: the record's ecosystem is not the catalog entry's. S1 had this as `not-checkable`.
- `RECORD_MISMATCH`: the record's `nevra` is not the one in the package's signed header.
- `NOT_PINNED`: the vendor's index manifest is not a pin in the catalog.
- `PLATFORM_MISMATCH`: the stored platforms do not match the pinned index.
- `ARCHIVE_UNREADABLE`: an OpenShift archive can't be read, or the scan ran past its time limit.
- `BLOB_MISMATCH`, `MANIFEST_MISSING`, `IMAGE_MISSING`, `PACKAGE_MISSING`: an OpenShift archive's contents do not match what the catalog entry asks for.
- `MALWARE_FOUND`: ClamAV found a signature in the item. The detail names the signature and the file.

### The drop check

If the drop's map is not what the intake recorded, the whole drop gets one verdict file with `drop_check` set to `failed`. It carries a code, a message and the paths. `items` is empty.
The codes are `MAP_CHANGED` (a file differs from `SHA256SUMS` or the ledger) and `BAD_MAP`. `BAD_MAP` means a map file is malformed or missing, or a `content/` file in `SHA256SUMS` is in no item.
It also means an item could not carry a record of its own, because every record needs a real hash for its file. That is any of these:

- an image with no digest in `index.json`;
- a digest that is not `sha256:` followed by 64 hex digits;
- a platform that is missing or is not `os/arch`, with an optional variant;
- one digest listed twice for the same image, even under two different platforms;
- an OpenShift folder with no archive file.

The intake writes `index.json`, so any of these means a bug or tampering. The drop fails once, with a verdict, and does not fault the job every hour. It gets no records.

## The verdict file

`vetting/<drop>.json` holds:

- `schema`: `1`.
- `drop`, `vetted_at` (UTC, ends in `Z`), `pipeline_url`.
- `catalog_commit`: the commit of the catalog the drop was checked against.
- `tools`: the version of each tool the job used. `tools_image`: the image, with its digest.
- `drop_check`: `{"result": "passed"}`, or `failed` with `code`, `message` and `paths`.
- `scan_db`: the database the drop was scanned with. It has `feed_drop`, `files` (each with `name`, `sha256`, `version`, `build_time`, `signatures` and `flevel`), `age_days` (the age of `daily.cvd` when the drop was vetted) and `notes`. A `notes` entry says when `daily.cvd` is over 8 days old, which means a weekly update was missed. A verdict with no `scan_db` was not scanned: it is either from before the scan existed, or its drop check failed.
- `items`: one entry per thing checked, sorted by path. Each has `path`, `kind` (`file`, `image` or `ocp`), `sha256`, `product_id`, `record_path`, `catalog_match`, `subjects`, `records`, `checks`, `verdict`, `code` and `notes`.
  - `catalog_match`: the entry, `by` and `value` that the item matched, or `null`. It is `null` for every rejected item.
  - `subjects`: the files the item covers, each with `kind`, `sha256` and `drop_path`, plus `platform` for an image. `records`: the path of each one's record.
  - `checks`: each check's `name`, `result`, `code` and `detail`. The first is always `malware-scan`, and the last is always `catalog-match`. A passed `malware-scan` check that waived a listed false positive also has `waived` (see Scan exceptions).
  - `notes`: facts a reader should know. An OpenShift item always carries two: the index digest can't be compared, because oc-mirror rebuilds a filtered catalog, and the bundle digests come from that catalog, which the DMZ made.
- `summary`: how many items are `passed`, `rejected` and `not-checkable`.
- `skipped`: only in a `VET_AGAIN` run that skipped a promoted file. Each entry has `path`, `kind`, `sha256`, `product_id` and `records`. `records` lists only the record paths the branch holds. These files are not in `items` or `summary`, and their old records, if any, were left alone. An entry also carries `verdict`, `checks` and `catalog_match` from the drop's earlier verdict, when the same file was in it. A later drop reads them to pick this drop's databases.

## The vetting record

An auditor needs to show what was checked for one file, and who let it through. The verdict file answers that for a drop. The vetting record answers it for a file, so you can find it by the file's hash.

Each stored file gets its own JSON record. It is written in the same commit as its drop's verdict file:

```
records/sha256/<xx>/<hex>/<drop>/<path-hash>.json
```

- `<xx>` is the first two hex digits of `<hex>`. It splits the records into at most 256 folders, so no folder grows
  to many thousands of entries. The job refuses to write a path where `<xx>` is not the start of `<hex>`.
- `<hex>` is the file's SHA-256. For an image, it is the digest of each stored platform manifest, so one image gives one record per platform. For an OpenShift item, each archive file gets a record.
- `<drop>` keeps a resent file's records apart from the first drop's.
- `<path-hash>` is the first 16 hex digits of the SHA-256 of the file's path in the drop. Two files in one drop can have the same bytes, and each gets its own record.
- The path holds only hashes and the drop's name. It never holds a name the DMZ chose.
- `<path-hash>` is 16 hex digits, which is 64 bits. Someone who chose file paths on purpose could make two paths collide with about 2^32 tries. The result is one drop that is never vetted: its run says `ERROR BUG <drop> DuplicateRecordPath`. Other drops are not affected.

**Find a file by its hash.** Take the first two digits of the hash, then list the folder `records/sha256/<xx>/<hex>/` on the `vetting` branch of `supply-chain/bundles`. For `abcdef...` that is `records/sha256/ab/abcdef.../`. It holds one folder per drop the file arrived in, so it shows every time the file was vetted. The path is the index, so there is no separate index file to keep in step.

**What a record holds.** It copies the item's checks, verdict, code and notes exactly as the verdict file has them. It never adds a result of its own. It also holds:

- `subject`: the `kind` (`file`, `image` or `ocp-archive`), the `sha256`, the path in the drop, the item's path, the `platform` for an image, and `set` for an archive. An archive's record lists every archive in its item, because the item is checked as a whole.
- `drop`, `record_path` (the DMZ record's path, or `null`), `catalog_commit`, `vetted_at`, `tools` and `tools_image`.
- `product_id`: the product the catalog matched. When the item has a `catalog_match`, the record takes the entry from it and never the DMZ's label. A rejected item has no match, so its `product_id` is `null`. A value that is not a catalog id is also `null`, so a strange DMZ label can't fail the schema.
- `catalog_match`: copied from the item, when the item has one.
- `scan_db`: the malware database the drop was scanned with, copied from the verdict. A rejected or not-checkable item still names its database. A drop with no `scan_db` was not scanned, so its records carry none.
- `pipeline`: the run. It has the project, pipeline ID and URL, job ID and `source`, and `started_by` with a login and a numeric ID.
- `approval`: absent. See below.

**What `started_by` means.** GitLab sets it, and no DMZ text reaches it. With a manual run, such as `VET_AGAIN`, `source` is `web` and `started_by` is the person who clicked Run pipeline. With the hourly schedule, `source` is `schedule` and `started_by` is the schedule's owner, who is probably `root`. That is not an approval. Nobody approved the file at this point.

**Extra digests (P2-F9-S1, #251).** When the item's DMZ record carries `digests` and its `drop_path` is the file, the fetch step checks them on every download, from quarantine or approved-raw. A mismatch, or a `digests` value the job cannot use, is `MAP_CHANGED`, and the log line names the algorithm. The record copies them into `subject.digests`, an optional field with the same rules in the vetting-record schema. The job never reads `digests.yaml`. `digests.py` is a byte-for-byte copy of `catalog/tools/digests.py`.

**`approval` is filled only at promotion.** The vetting job never writes it, and a unit test proves that. Promotion (P1-F5-S1) adds the person who approved, the time, the promotion pipeline and the protected environment. It then stores the record beside the file. Phase 1 records are unsigned. Phase 2 signs them with a detached signature.

**The schema.** The record is checked against `catalog/schema/vetting-record.schema.json`. The job reads it from the reviewed catalog clone it already has, once per run, and checks every record before it writes anything. The schema refuses any field it doesn't know. The job's unit tests use a test copy in `tests/fixtures/`, and a catalog test fails if the copy differs.

- A missing or unreadable schema is `ERROR CATALOG`, and the run stops.
- A record that fails the schema is the job's own bug. It is `ERROR BUG <drop> RecordInvalid at <field path> (<keyword>)`, such as `at $.checks[0].result (enum)`. The line names the field and the schema rule and never a value. Every other bug prints its type only. Nothing is written for that drop, not even its verdict file, so the next run tries again.
- Two records of one drop with the same path would overwrite each other. That is `ERROR BUG <drop> DuplicateRecordPath`, with nothing written.
- A check name may hold underscores, because one shipped check is `additional_images`.
- A drop whose drop check failed gets its verdict file and no records. None of its files can be promoted.

**A re-vet replaces the drop's records.** Before it writes, the job lists the drop's records from git's index (`records/sha256/*/*/<drop>/*`) and stages their deletion. It reads the index and not the files on disk, so a partial or sparse checkout still clears them all. The new verdict, the new records and the deletions go in one commit, and git keeps the old versions. Records for the same hash from other drops stay. So a re-run that now fails the map check leaves no `passed` record behind.

**No backfill.** A drop vetted before this change has no records. `VET_AGAIN=<drop>` makes them.

## The promotion decision

Every item in a verdict file gets one decision. It says whether the item may promote with no click (`auto`), needs a person (`approval`), or can never promote (`blocked`). The reasons come with it, finding by finding, so the person who clicks can see why. Promotion (P1-F5-S1) reads it. This job only writes it.

The rule is the gate from the wd2l project, as it is. **A Critical or High needs approval only when a fix exists.** A bootc image has thousands of findings with no fix, and a person can't act on them. Joe confirmed on 2026-11-28 that this covers vulnerability findings only. Secrets, failed scans and the other reasons below still need approval.

### The decision rules

Every rule that applies adds a reason. The first one doesn't stop the rest. An item with no reason is `auto`.

| Case | Reason code | Result |
|---|---|---|
| The verdict is `rejected` | `REJECTED` | `blocked`, with no other reason |
| The verdict is `not-checkable`, or anything but `passed` | `NOT_CHECKABLE` | `approval` |
| The SBOM and scan pass failed, or has no result | `ANALYSIS_FAILED` | `approval` |
| An OpenShift archive, which is not analysed | `NOT_ANALYSED` | `approval` |
| A raw or feed file, which is not analysed | none | `auto` |
| A Critical finding with a fix | `CRITICAL` | `approval` |
| A High finding with a fix | `HIGH_FIXABLE` | `approval` |
| A secret found in an image | `SECRET` | `approval` |
| A distro the vulnerability database doesn't cover, or no distro found | `OS_NOT_COVERED` | `approval` |
| Any problem in `vuln-exceptions.json` | `EXCEPTIONS_PROBLEM` | `approval` |
| The vulnerability database is over 14 days old | `VULN_DB_OLD` | `approval` |
| None of the above | none | `auto` |

- A Critical or High with no fix, and anything below High, adds no reason. They can promote by themselves.
- `fixable` is wd2l's meaning: grype's fix state is `fixed`. `not-fixed`, `wont-fix` and `unknown` are not fixable.
- The job merges duplicate findings first, as the page does. A Go binary and its copy in a bootc image's ostree store count once.
- The grype-db feed item is always `not-checkable` (`NO_OFFLINE_CHECK`), so it needs approval each week.
- Three outcomes were Joe's calls: OpenShift archives, raw and feed files, and third-party RPMs. Each is a constant at the top of `bin/policy.py`.

An image has one analysis per platform. Each platform is decided alone. The item gets the worst result (`blocked`, then `approval`, then `auto`) with all their reasons. An exact repeat is listed once.

Each reason is `{code, detail, findings}`. `findings` lists `id package version` for every finding, from the full list. It is not the page's list, which stops at 500.

**Where it is written.** The verdict item and each record get a `decision` block:

| Field | What it holds |
|---|---|
| `result` | `auto`, `approval` or `blocked` |
| `reasons` | The list above |
| `waived` | `{id, package, approved_by, expires}` for each finding an exception waived |
| `policy_commit` | `CI_COMMIT_SHA`: the vetting project's commit, which holds both the code and the exceptions file |
| `exceptions_sha256` | The exceptions file's hash, so an auditor can tell which list applied |
| `decided_at` | UTC time, ending in `Z` |

### The exceptions file

`vuln-exceptions.json` sits at the root of this project. It lets a person accept one finding they have reviewed. It uses wd2l's format:

```json
{"_how": "One line per accepted finding. Ask the security owner.",
 "exceptions": [{"id": "CVE-2026-1234", "package": "git-lfs",
   "reason": "Not reachable: runner never calls git-lfs", "expires": "2026-12-20",
   "approved_by": "joe"}]}
```

- **Five fields, all needed:** `id`, `package`, `reason`, `expires` and `approved_by`. An empty one counts as missing.
- **`expires`** is a real date, not in the past, and at most 90 days away. Pick the shortest time that fits.
- **A line waives** a finding with the same `id` and `package`, in any item. The finding moves to the decision's `waived` list, with `approved_by` and `expires`.
- **A secret can be waived too.** That is how wd2l works, and S7 doesn't change it.

**How to add one.** Open a merge request on this project that adds a line. A Developer can open it. Only a Maintainer can merge it, because `main` takes no pushes. The MR pipeline runs `tests/test_exceptions_file.py`, which checks the file's shape: five fields, real dates and no repeated `(id, package)` pair. Merge it only when you agree the finding is safe. Remove the line in a second MR when you no longer need it. The MR pipeline also checks the dates: each line must not be expired and must expire within 90 days of the pipeline's date. That check runs in MR pipelines only, so an expiring line never stops the scheduled job.

**Who may merge.** GitLab CE has no code owners and no required approvers. So the only control is who can merge to `main`. In production, the security owner is the only Maintainer. `lab/playbooks/gitlab_checks.yml` checks that `main` is protected that way and that `vet-dev` is no more than a Developer. In the lab, `root` is the Maintainer and stands in for the security owner. Any admin can merge, so production must name a security owner instead.

**In the lab,** this project is seeded from GitHub. A lasting exception also goes in `lab/seed/vetting/vuln-exceptions.json` in the repo. If it doesn't, the next seed MR shows the file's diff, so a GitLab-only edit can't be overwritten unseen.

**What a bad line does.** The job checks the file once per run, on that day's date. Only the MR pipeline checks expiry. The scheduled job runs the unit tests first, so a test that depended on today would stop all vetting on the day a line expired. The date check is skipped there.
- A line that is expired, over 90 days away, missing a field or not valid is dropped. Each problem prints `WARN EXCEPTIONS <problem>`.
- Every analysed item in the run then gets `EXCEPTIONS_PROBLEM` and needs approval. Good lines still waive their findings.
- A file that is not valid JSON, or can't be read, is the same, with no exceptions at all. The job itself never faults on it, so vetting carries on.
- **A file that fails the shape tests can't merge.** The MR pipeline fails, and `main` needs a passing pipeline. If one reached `main` anyway, the job's unit-test step would stop the run until it is fixed. Only problems the shape tests can't see, such as expiry and the 90-day limit, reach the job as `WARN EXCEPTIONS`.
- An expired line is meant as a prompt: review it, then renew or remove it. The log line names the line to fix.

### The issue bot

Each rejected item gets one issue in this project, so a rejection doesn't sit unseen in a verdict file. `bin/issues.py` does it.

- **One issue per rejected item, ever.** The label is `vetting-rejected`. `vetting_job.yml` makes the label, and the bot never does.
- **The key** is the line `vet-key:<drop>:<16 hex>` in the issue's description. The 16 hex are the first digits of the SHA-256 of the item's path. The title is `Rejected: <code> in <drop> (item <hex8>)`, with no text from the DMZ.
- **It runs once per run,** after the drop loop and before `SUMMARY`, even when a drop failed. It checks every verdict file whose drop date is in the last 14 days. So an issue that failed to open is tried again on the next run, and no state is kept.
- **It lists issues with `state=all`.** A closed issue still counts, so the bot never reopens one. Closing an issue means "I have seen this".
- **Keep the `vetting-rejected` label and the `vet-key:` line. Close the issue instead.** The bot finds its issues by both. If either is removed, the next run opens a new issue while the drop is in the window.
- **The list has no author filter.** Forging a key line takes Reporter access, and those people can close bot issues anyway. The verdict still blocks the item. The cost is at most one hidden notification.
- **The body** has the drop, the code, each check's result and the item's path, in fenced code blocks. GitLab runs quick actions such as `/close` and pings `@names` in descriptions, and a code block stops both.
- **After a ledger fault,** the bot is skipped. The next run does it.
- **A drop dated after tomorrow (UTC) gets no issue.** The drop name comes from the DMZ, whose clock may be wrong. The list call only reaches back to one day before a drop's date. So it would never show the issue the bot had just opened, and the bot would open another every run. The item stays blocked. The log shows one `WARN ISSUE <drop> future drop date, no issue` line per such drop, every run, until the date passes.
- **A dry run** prints `PLAN ISSUE <drop> <hex8>` and calls nothing.
- **The first run opens a backfill.** On the first live run it opened 23 issues, for the last 15 days of rejected items. Closing them is fine, because closed issues stay counted.

The bot's token is a project access token, `vetting-issue-bot`, with the Reporter role and the `api` scope, good for 364 days. `vetting_job.yml` makes it and keeps it on the control node. It is made again when GitLab refuses it.

## Promotion

The vetting job never moves anything. A second job, `promote-auto`, does that, right after `vet-drops` in the same pipeline (P1-F5-S1). It moves vetted items from the quarantine repositories in Nexus into the approved ones. Bundles read only from approved.

The two jobs have different identities, on purpose. A fooled scanner can write a bad report, but it can't put a file into approved.

| | `vet-drops` | `promote-auto` and the child's jobs |
|---|---|---|
| Runner tag | `vet-job` | `promote-job` |
| GitLab environment | none | `promote/auto`, `promote/approved`, `promote/refused` |
| Nexus user | the vetting user: reads quarantine | the promotion user: reads and deletes in quarantine, adds and reads in approved |
| Secrets it can see | `VETTING_JOB_PASSWORD`, `BUNDLES_TOKEN` | `PROMOTION_USER`, `PROMOTION_PASSWORD`, `PROMOTIONS_TOKEN`, and the `*`-scoped `VETTING_JOB_PASSWORD` |

GitLab gives the promotion variables only to jobs of an environment named `promote/*`. `vet-drops` has no environment, so it never sees them. The two jobs share the resource group `vetting`, so they never run together.

The promote jobs see more than the promotion set. Project variables with the scope `*` reach every job on a protected ref, so they get `VETTING_JOB_PASSWORD` too. `refuse-promotion` also gets `PROMOTION_PASSWORD`, though a refusal writes only to the index. GitLab CE can't narrow this further.

### What happens in a pipeline

1. `vet-drops` writes a record and a decision for each item. The decision is `auto`, `approval` or `blocked`.
2. `promote-auto` promotes every `auto` item at once. It lists the `approval` items in `waiting.json`. It never touches a `blocked` item. An OpenShift set always has the decision `approval`, so it is listed there and waits for a click (P1-F5-S2).
3. `promote-auto` writes `follow-up.yml`, and the `follow-up` job starts it as a child pipeline. The child holds only the jobs that are needed:
   - `propose-manifests-auto`, if anything was promoted. It tells the `supply-chain/manifests` project.
   - `approve-promotion`, `refuse-promotion` and `propose-manifests-approved`, if items wait for a person.
   - `nothing-to-do`, if neither applies. GitLab refuses a pipeline with no jobs.

`promote-auto` and `follow-up` run even when an earlier job failed. A fault in one drop must not stall the others. `promote-auto` reads only records that are already pushed, and checks each one against its schema and hash. `promote.py auto` always writes `waiting.json`, `follow-up.yml` and `promote-report.json` before it exits, so `follow-up` always has a child to start. The child says what the run did:
- It holds `propose-manifests-auto` only when something was really promoted, with the index commit of the last push.
- It holds the approve and refuse buttons when items wait, even after a fault.
- A run that stopped before it read any record gives a child with only `nothing-to-do`.

`promote.env` exists only when a push happened. With no push there is no commit to hand on, so the manifests project is never triggered with an empty commit.

The `follow-up` job does not wait for the child. The two manual jobs are `allow_failure`, so an item nobody clicks does not hold the pipeline. The catalog's pipeline waits on this one, and it must not wait for a person. The `propose-manifests-*` jobs may fail too, because the manifests project may not have a pipeline to start yet.

An item that is not promoted stays in quarantine. Nothing is deleted from quarantine until the approved copy is read back and checked, its record is stored and its index entry is pushed.

### The purge

The `auto` run ends with a purge. A rejected or blocked item, or one an approver refused, would otherwise stay in quarantine for good. One rejected OpenShift archive is about 5 GB. The purge deletes a quarantine copy when all of this holds:
- Every record of those bytes, in every drop, is dead. It is rejected, or its decision is `blocked` or missing, or a refusal covers it. A record that could still promote, or that waits for a person, keeps the copy.
- The newest of those decisions is older than `PROMOTE_REJECTED_DAYS`. A rejected or blocked record is dated by `vetted_at`, a refused one by its refusal's `refused_at`. A time that is missing or bad never counts as old.
- No drop that is loaded but not vetted lists the copy. This is the same `KEEP` check that promotion makes.
- The bytes have no approved index entry. Promotion owns that case.

The job pushes a removal record to the promotions project, at `removed/sha256/<xx>/<hash>.json`, and then deletes the copy. A failed push leaves the bytes. If a run dies between the push and the delete, the next run finds the record, deletes the copy and writes nothing new. The record names the window the run used, the newest decision's time, every record of the hash and the pipeline.

The purge is not a promotion. It adds nothing to `promote.env`, so it never starts the manifests trigger. It deletes bytes only: the records, refusals, issues and each drop's own `index.json` and `evidence/` stay. To vet a purged drop again, have the DMZ send it again, because `VET_AGAIN` can't read a file that is gone.

### The approver's three steps

An item needs approval when its decision is `approval`. Items the scans could not fully check always do, such as an RPM's repodata and the `grype-db` feed.

1. Open the pipeline and read the `promote-auto` log. Each `WAITING` line names an item, its kind and the reasons. The reviewer page for the item (see "How a reviewer opens the page") shows what is inside it.
2. Open the child pipeline. Click `approve-promotion` to promote the items on the list. Click `refuse-promotion` to refuse them. Both are manual jobs, and your login must be in `promotion.json`.
3. Read the job log. `PROMOTED` lines name the items that moved. `STALE` means the item's record changed after the list was made, so you did not approve what is there now. Nothing moves for a stale item. Re-vet its drop with `VET_AGAIN` to offer it again.

If you are not on that list, the job stops with `NOT_AN_APPROVER` and nothing moves. GitLab CE has no protected environments, so this check stands in for one. A Maintainer can run the job, and the list decides whether it works.

The job asks GitLab who started it. It calls `GET /job` on the pinned API address with its own job token, and it reads `user.username` and `user.id` from the answer. It does not trust the job's variables, because a Maintainer can set `GITLAB_USER_LOGIN` or `GITLAB_USER_ID` on a manual job. If either is set and differs from the API, the job stops with `APPROVER_MISMATCH` and nothing moves. If the call fails or names no user, the job stops with `BAD_CONFIG`. The record and the refusal name the person the API gave.

`promotion.json` sits in the vetting project on `main`. The lab playbook renders it from the inventory (`promotion_approvers` and the GitLab address), and the seed update opens a merge request for it. The API address is in that file, not in `CI_API_V4_URL`, so a job variable can't point the call elsewhere.

A refused item stays in quarantine, with a refusal entry in the index. Never clicking has the same effect, except that no refusal is written.

### OpenShift sets

An OpenShift set moves only when an approver clicks `approve-promotion` (P1-F5-S2). There is no `auto` path. `bin/ocp_promote.py` moves the whole set in one go. It never moves one archive at a time.

- **What it does.** It downloads each archive and checks its hash. It builds the image set config from the catalog's `main` and compares it with the one inside the archive. It runs `oc-mirror --v2` disk-to-mirror into `approved-docker` as `ocp/<set12>`. Then it checks that every image the DMZ recorded answers by its digest. Only after that does it write `set.json`, the image set config and oc-mirror's cluster resource files to `approved-raw`, store the records, write the index entries and delete the quarantine copies.
- **The waiting list.** `waiting.json` lists every archive of the set, each with its record path and hashes. A set that is listed only once stays `WAITING`.
- **`PROMOTION_SKIP`.** Name each other waiting item by its 12 hex digits, so that only the set moves. Re-read the list on the day of the click, because a new feed drop adds items.
- **The image.** oc-mirror is in the `vet-tools` image. The job reads `/usr/local/share/oc-mirror/release` and stops with `VERSION_MISMATCH` if it isn't the release the catalog pins.
- **Room.** A set needs about 10 GiB of writable `/tmp` in the job's container. The cap is 768 MB of memory with no swap. A measured run passed at that cap.
- **A part-pushed set.** `approved-docker` allows each tag once and has no cleanup. A retry goes to `ocp/<set12>-r<n>`, and the old folder stays as `ORPHAN` until an admin deletes it.
- **The log.** `MATCH` is an image that answers. `EXEMPT` is a recorded digest of the catalog repository that doesn't answer: the pinned index and its children, which oc-mirror never pushes (five for this set). `MATCHED` is the summary.

### Promotion settings

| Variable | What it is |
|---|---|
| `PROMOTION_SKIP` | Optional. Item ids (12 hex digits) that the job leaves alone, separated by spaces. |
| `PROMOTE_REJECTED_DAYS` | Default `30`. A whole number of days, `0` to `3650`. How long a copy stays after its newest decision (see "The purge"). Only `promote-auto` reads it. Anything else is `BAD_CONFIG`, and the job stops before it clones or moves anything. |
| `VET_DRY_RUN` | The same variable as for vetting. `true` makes `promote-auto` print `PLAN` lines and write nothing. It does not reach the child's approve and refuse jobs, so they still move items. |

The promotion secrets (`PROMOTION_USER`, `PROMOTION_PASSWORD`, `PROMOTIONS_TOKEN`) and the addresses (`PROMOTIONS_URL`, `NEXUS_DOCKER_APPROVED`) are project variables with the scope `promote/*`. A playbook sets them. They are not in `.gitlab-ci.yml`, and you should not edit them in the UI.

The approver list is not a variable. It is `promotion.json` in the repository. Change it in the inventory (`promotion_approvers`), then run the seed update and merge the request. The playbook `promotion_job.yml` deletes an old `PROMOTION_APPROVERS` variable if it finds one.

### Reading a promote log

Each line is `CODE <12 hex digits> <detail>`.

- `PROMOTED`, `ALREADY_APPROVED` and `KEEP` are normal. `KEEP` says a quarantine copy stays because another drop that is not vetted yet lists the same file.
- `WAITING`, `STALE`, `REFUSED`, `PLAN` and `PURGED` exit 0.
- `PURGED <hex12> <kind> removed from quarantine after <n> days (<why>)` is the purge at work. `<why>` is `rejected`, `blocked` or `refused`. The removal record is pushed and the copy is deleted.
- `PLAN <hex12> would remove <kind> <product> after <n> days (<why>)` is the same step in a dry run. Nothing is written or deleted. A copy that another drop still lists prints `KEEP` instead.
- An OpenShift set also logs `MATCH`, `EXEMPT`, `MATCHED` and `ORPHAN`, all exit 0. Its faults print the job code, and the detail starts with the set code. `SET_INCOMPLETE` and `ISC_MISMATCH` print as `NOT_PROMOTABLE`. `VERSION_MISMATCH` and `MIRROR_FAILED` print as `FAULT`. `DIGEST_MISSING` prints as `READBACK_MISMATCH`. `HASH_MISMATCH` and `RECORD_INVALID` print as themselves.
- `RECORD_INVALID`, `HASH_MISMATCH`, `READBACK_MISMATCH`, `NOT_PROMOTABLE` and `FAULT` stop one item. `NOT_PROMOTABLE` also covers a stored approved record with other content or another decision than the new record. The rest go on, and the job exits 1. Nothing is deleted for that item, and the next run tries it again.
- `APPROVED_DIFFERS`, `NOT_AN_APPROVER`, `APPROVER_MISMATCH` and `BAD_CONFIG` stop the whole run, and the job exits 1.
- `PROMOTED` may end with a note that the quarantine registry can still serve the digest until its 02:25 UTC cleanup. That is no fault. Nexus found no asset to delete, and the approved copy was already read back and checked.

`promote-report.json` holds the same lines. It is kept 30 days, even when the job fails.

## Settings

They are pipeline variables. The defaults are in `.gitlab-ci.yml`.

| Variable | Default | What it does |
|---|---|---|
| `VET_DRY_RUN` | `false` | `true` checks the drops and prints a `PLAN` line per item. It writes and pushes nothing. |
| `VET_AGAIN` | empty | A drop name. The job checks only that drop, even if it has a verdict. The drop must be `loaded` in the ledger. A file that is already promoted is skipped, not checked again. |
| `VET_FROM` | empty | Eight digits, like `20261125`. Drops dated before it are skipped. This keeps the old test drops out. |
| `VET_CATALOG_WAIT_HOURS` | `168` | Digits. How long a drop waits while a catalog import is in review. After it, the drop is vetted anyway. `VET_AGAIN` never waits. |
| `VET_SCAN_MIN_MB` | none | Digits. The least memory, in MB, that must be free before each scan. The lab sets 1500. It has no default, so a missing or non-numeric value is `ERROR BAD_CONFIG` and nothing runs. |
| `VET_MEM_WAIT_S` | `600` | Digits, `0` to `3600`. When free memory is under `VET_SCAN_MIN_MB`, the scan waits up to this many seconds in all, checking every 30. Then it fails with `NO_MEMORY` as before. `0` turns the wait off. Empty means 600. More than 3600 is `ERROR BAD_CONFIG`, so a run-pipeline variable can't push the job past its 3 hour timeout. A catalog merge can start vetting during a bundle build, and memory often comes back. If the job's own memory cap causes the shortage, it waits the full time and then gives `NO_MEMORY`, because nothing frees that memory. |
| `VET_ANALYSE_MIN_MB` | none | Digits. The least memory, in MB, that must be free before the job builds a report page. It is judged on the working set. The lab sets 1500. It is required when a drop may hold images or RPMs. A non-numeric value is `ERROR BAD_CONFIG`. |
| `VET_EL_DISTRO` | none | Lower-case letters, like `almalinux`. The distro the vulnerability scan assumes for an RPM, which has no `/etc/os-release`. The lab sets `almalinux`. It is required with `VET_ANALYSE_MIN_MB`. A wrong value is `ERROR BAD_CONFIG`. |
| `VET_TOOLS_IMAGE` | none | Required. The job image with its digest, which must end in `@sha256:` and 64 hex digits. It is a project variable, which `vetting_job.yml` sets, and it is the image the job runs in. Every verdict and record carries it as `tools_image`. A missing value, or one without a digest, is `ERROR BAD_CONFIG` and nothing runs. |

The record also needs eight variables that GitLab sets itself. Don't set them by hand.

| Variable | Goes into the record as |
|---|---|
| `CI_PROJECT_PATH` | `pipeline.project` |
| `CI_PIPELINE_ID` | `pipeline.id` |
| `CI_PIPELINE_URL` | `pipeline.url`. It must start with `https://`. |
| `CI_JOB_ID` | `pipeline.job_id` |
| `CI_PIPELINE_SOURCE` | `pipeline.source`. It must be `schedule`, `web` or `pipeline`. `pipeline` is a run started by a merge to the vet catalog's `main`. |
| `GITLAB_USER_LOGIN` | `pipeline.started_by.login` |
| `GITLAB_USER_ID` | `pipeline.started_by.id` |
| `CI_COMMIT_SHA` | `decision.policy_commit`. It must be 40 lowercase hex digits. A wrong value is `ERROR BAD_CONFIG CI_COMMIT_SHA must be 40 lowercase hex digits`. |

If a drop that may hold images or RPMs is up for vetting and either `VET_ANALYSE_MIN_MB` or `VET_EL_DISTRO` is missing, the run is `ERROR BAD_CONFIG` and writes no verdict. A drop named raw, feed or OpenShift that turns out to hold an image or an RPM is `ERROR BAD_CONFIG` too. That way it is never vetted with no analysis and no line saying so.

A missing one is `ERROR BAD_CONFIG missing variables: ...`. A wrong value is one `ERROR BAD_CONFIG` too. That covers an ID that isn't a whole number of 1 or more, a source other than `schedule`, `web` or `pipeline`, and a URL that isn't `https://`. Either way nothing is checked, so the problem shows once and not once per drop.

Free memory is the smaller of `MemAvailable` and the cgroup's room. Inside a cgroup, room is `memory.max` minus what is in use, and reclaimable page cache does not count as in use. Below the minimum, the drop is a fault, `NO_MEMORY`. So is a run the kernel kills for lack of memory: the job reads the kernel's OOM kill counters before and after each run.

The issue bot needs three more settings. They are not in the list of required variables, so a missing one skips the bot and not the run.

| Variable | What it is |
|---|---|
| `VET_ISSUE_TOKEN` | The `vetting-issue-bot` token. `vetting_job.yml` sets it as a protected, masked project variable, so merge request pipelines never see it. |
| `CI_API_V4_URL` | GitLab's API address. GitLab sets it. |
| `CI_PROJECT_ID` | This project's number. GitLab sets it. |

A missing one is `ERROR BAD_CONFIG <names> not set; no issues are opened for rejected items`. The bot is skipped, no issue opens, and the job exits 1. A dry run needs none of them.

A verdict is never retried by itself. After a catalog fix, run a pipeline by hand with `VET_AGAIN=<drop>`. The new file replaces the old one, and its records replace the old records. Git keeps the history.

A re-vet skips a file that is already promoted. Promotion deletes the quarantine copy, so the job could not read it. The job calls a file promoted when quarantine-raw has no copy and `approved-raw` holds the same path. It prints `PROMOTED <hex12> already approved; not re-vetted` and leaves that file's old record, if any, alone, because the record holds the approval. The rest of the drop is vetted as usual. The skipped file stays in the drop's map as context. A check that reads it still finds it: a `repomd.xml`, a vendor listing, or a ClamAV database. The job reads its bytes from `approved-raw` and checks the hash. A wrong hash is an error, never a pass. The file gets no checks, scan or analysis of its own. A 404 for a file that is not in `approved-raw` stays an error, and so does any other Nexus fault. Images and OpenShift archives are not skipped yet: the vetting account cannot read `approved-docker`, and an archive has no copy in `approved-raw`.

## Running it

Two things start a run: the schedule and a merge to the vet catalog.
The schedule `vet-drops` runs every hour (UTC), on `main`.
A merge to the vet catalog's `main` starts one too. The catalog's `trigger-vetting` job starts a vetting pipeline on `main`, and the record's source is `pipeline`.
The trigger sends no variables, so a run it starts has no `VET_AGAIN` or `VET_DRY_RUN`.
The hourly schedule stays as the backstop. If the trigger fails, the next hour's run still vets the drop.
To run it by hand, open CI/CD, Pipelines, Run pipeline, pick `main`, add any variable, and start it.
It must be `main`, because only protected branches reach the job's runner.
A resource group means a second pipeline waits, so two runs never check the same drop.

## Reading a job log

- `OK <drop> vetted <p> passed, <r> rejected, <n> not-checkable` is one drop done. The verdict file is pushed.
- `PROMOTED <hex12> already approved; not re-vetted` is a `VET_AGAIN` run skipping a file that was promoted. `<hex12>` is the first 12 digits of the file's hash. The file's old record, if any, is left alone. The drop still counts as vetted.
- `RECORDS <drop> <n>` follows the `OK` line. It says how many records were written in that commit. A drop whose drop check failed has `0`.
- `DECISION <drop> auto=<n> approval=<n> blocked=<n>` follows `RECORDS`. It counts the drop's items by decision, not its subjects. The three numbers add up to the items in the verdict file.
- `WARN EXCEPTIONS <problem>` names one problem in `vuln-exceptions.json`. It prints once per problem, once per run, before the first drop. Every analysed item then needs approval. Vetting carries on.
- `ISSUE <drop> <hex8> opened #<iid>` says the bot opened an issue for one rejected item. `<hex8>` is the first 8 hex digits of the hash of the item's path, as in the issue's title. It shows `#?` if GitLab's answer had no number. It never changes the exit code.
- `WARN ISSUE <drop> future drop date, no issue` means the drop's name is dated after tomorrow (UTC) and it has a rejected item. The bot skips it, so no duplicate issues pile up. The item is still blocked. It prints once per drop per run, before the bot's other lines, and never changes the exit code.
- `ERROR ISSUE <drop> <why>` means the bot could not open the issue for that drop. The reason is a status code or a kind of failure, never the token. The verdicts are already pushed. The exit code is 1, and the next run tries again.
- `ERROR ISSUE - <why>` is the same when no drop is involved, such as when the list of issues could not be read. Nothing is opened then, so a duplicate is not possible. An unexpected bug in the bot prints `ERROR ISSUE - BUG <type>`.
- `PLAN ISSUE <drop> <hex8>` is what a dry run would open. It calls nothing.
- `PLAN <drop> <path> <verdict> <code>` is one item in a dry run. `-` means no code.
- `PLAN <drop> - records <n>` ends each drop's lines in a dry run. It says how many records would be written. A dry run builds and checks the records too, but writes none.
- `SCANDB <drop> <feed drop> daily <version>, <age> days` says which database a drop was scanned with. It prints once for each drop that was scanned, before its `OK` or `PLAN` lines.
- `INFO memory cap <n> MB, available <m> MB` prints once per run, before the first scan. `<n>` is the cgroup's `memory.max`, or `none` with no cap. `<m>` is the memory the scan can use. It is the live proof that the cap took effect.
- `INFO analysis network: ...` prints once per run. It says whether the tools run in a fresh network namespace (`unshare`) or on their offline switches only.
- `VULNDB <feed drop> built <date> age <n>d` says which vulnerability database a drop was analysed with. It prints before that drop's `ANALYSIS` line.
- `ANALYSIS <drop> ok=<n> failed=<n> skipped=<n>` counts subjects, one per sha256, not items. It follows each analysed drop.
- `WARN ANALYSIS_FAILED <drop> <sha12> <CODE>: <reason>` names one subject that failed, by the first 12 digits of its sha256. The drop still gets its verdict.
- `WARN PAGE_FAILED <drop> no page: <reason>` means the page was not built. The SBOMs and scans are stored, and the records have no `page` entry. Nothing is retried.
- `PLAN <drop> - analyse <n>` ends each drop's lines in a dry run, with how many subjects would be analysed. A dry run writes no reports.
- `ERROR NO_VULN_DB <drop> <text>` means no vetted vulnerability database could be used for a drop that has images or RPMs. It is a fault: no verdict, and the next run tries again.
- `WAIT memory need <n> MB, <m> MB available` means the scan is short of memory and is waiting for it (see `VET_MEM_WAIT_S`). It prints once for each drop that waits. The job goes on if the memory comes back, and gives `NO_MEMORY` if not. A shortage caused by the job's own cap waits the full time and then gives `NO_MEMORY`, because nothing frees it.
- `WAIT <drop> catalog <catalog drop> in review` means the drop has an item that the pending catalog change could affect. It gets no verdict now, and the next run looks again.
- `WARN CATALOG_WAIT_OVER <drop>` means the drop waited `VET_CATALOG_WAIT_HOURS` and is vetted against `main` as it is.
- `WARN CATALOG_WAIT_INPUT no wait: <reason>` means the imports folder or `.dmz-import` could not be read. The job vets without waiting. `WARN CATALOG_WAIT_INPUT cannot read the import, so newer drops wait ...` means the import's branch could not be used, so newer drops wait up to the cap. The reason is an error type only.
- `ERROR <CODE> <drop> <text>` is a fault on one drop. `<CODE>` is `NEXUS`, `TOOL`, `NO_SPACE`, `IO`, `BUG`, `NO_SCAN_DB`, `NO_VULN_DB` or `NO_MEMORY`. No verdict is written. The job goes on to the next drop and exits 1 at the end.
- `ERROR NO_SCAN_DB <drop> <text>` means no vetted ClamAV database could be used. `ERROR NO_MEMORY <drop> <text>` means too little memory was free to run `clamscan`. Both are faults: the drop is tried again on the next run.
- `ERROR BUG <drop> <exception type>` means the job hit input or a state it did not expect. `RecordInvalid` and `DuplicateRecordPath` are two of these. It shows the type only, because the message could carry text from the DMZ. No verdict is written, and the next run tries the drop again. A person should look at it.
- `ERROR NO_SUMS <drop> ...` means a loaded drop has no `SHA256SUMS` in `quarantine-raw`. It faults every run and never gets a verdict, so a person needs to look at it.
- `ERROR LEDGER <drop> ...` means a git commit or push failed, or the clone could not be put back after a failed write. The run stops at once, with `SUMMARY stopped after <n> of <m> drops`. The job deletes its clone when it ends, so a commit that was not pushed is never carried into another run.
- `ERROR BAD_CONFIG <text>` is a setting problem. It can be a missing variable (`CI_COMMIT_SHA` included), a wrong `CI_COMMIT_SHA`, a bad `VET_FROM`, `VET_SCAN_MIN_MB`, `VET_ANALYSE_MIN_MB` or `VET_EL_DISTRO`, or a wrong GitLab variable the record needs. It can also be a `VET_AGAIN` drop that is not loaded. Nothing is checked. The one exception is a missing bot setting (see Settings): that skips only the issue bot.
- `ERROR TOOL <text>` at the start means a tool won't run. `ERROR CATALOG <text>` means the catalog can't be read, or its record schema is missing or not valid. Both stop the run.
- `SUMMARY ...` is the last line. It contains `, <n> waiting` when any drop waited. In a dry run it comes before `, nothing written`.

Each line is one line. A record or a tool can't forge an `OK` line by sneaking in a newline.

## Tests

The job runs its unit tests first, on its own locked runner. If they fail, it stops before it touches Nexus.
Merge request pipelines run the same tests on the shared podman runner, and nothing else.
The tests do not run there on `main`. GitLab gives every protected variable, such as the Nexus password and the bot token, to any job on a protected branch. The shared runner is not locked, so only the vet job's runner may run jobs on `main`.
The runner tag is `vet-job`. The shared runner also has the tag `vetting`, so that tag is not used for this job.

## Setup

Deploy the record schema first. It must reach vet-git01's `catalog` before this code runs. The catalog import replaces vet-git01's `catalog/` with the DMZ catalog's, so the schema goes into the DMZ catalog first and travels inward with it. A seed merge straight into vet-git01 would be undone by the next import. Without the schema, every run stops with `ERROR CATALOG`.

The GitLab side is made by playbooks in the repo. In the lab, run these in order. The same list is at the top of `lab/playbooks/vetting_job.yml`.

1. `built_images.yml -e built_image=vet_tools` builds the job image. It carries `python3-jsonschema`, and now `syft`, `grype`, Trivy and `unshare` too. Pin the digest it prints in `group_vars/all.yml` (`bootstrap_built_images.vet_tools.digest`).
2. `gitlab.yml --limit vet-git01` makes the project.
3. `vetting_job.yml` makes the runner, the `vetting` branch, the bot token, the CI variables and the artifact limit. The job keeps its gzipped reports as artifacts, which can pass GitLab's 100 MB default. So the playbook raises vet-git01's `max_artifacts_size` to 2,048 MB. It leaves the schedule off, because the job's code is not on `main` yet. The schedule is off unless you pass `-e vetting_schedule_active=true`.
4. `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'` puts these files here by opening a merge request. Joe merges it.
5. `vetting_job.yml -e vetting_schedule_active=true` runs again and turns the schedule on.

The CI variables (`NEXUS_URL`, `VETTING_JOB_PASSWORD`, `BUNDLES_TOKEN`, `CATALOG_URL` and the rest) are set by that playbook. Don't edit them in the UI.

## Known limits

- Verdicts are advice. The promote job (P1-F5-S1) reads the decision on each record and acts on it. It moves a `passed` item when the decision is `auto`. A `not-checkable` item moves only after an approver clicks. A `rejected` item never moves. An OpenShift set moves only after a click (P1-F5-S2).
- `vetting-bot` is a Developer on `bundles`. GitLab CE protects branches by role only, so the bot could also push to `drops`, and the intake bot could push to `vetting`. The git history shows who pushed.
- An OpenShift `passed` proves integrity and the pinned images. It does not prove that every image in the archive was pinned. The passing `manifests` check says how many were not. P1-F5 must not treat it like an image `passed`. The catalog match rejects an extra operator package, but images that no pin reaches are counted, not rejected. [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) tracks the stricter walk.
- OpenShift bundle digests come from the filtered catalog that the DMZ made. The catalog pins only the index, so these digests are not independent.
- A drop with no `SHA256SUMS` faults every run until someone fixes it.
- A `VET_AGAIN` run still fails on a promoted image or OpenShift archive, with a 404. Only files are skipped. Skipping images needs read access to `approved-docker`, which the vetting account does not have. [#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143) tracks it.
- Phase 1 has a P.14 exception. `clamscan` reads hostile content in the same container that can reach Nexus. S1 allowed this for its own tools, and it now covers `clamscan` too. A scan worker with no network waits for P1-F0-S4 or Phase 2. The memory cap limits the damage, and the container is thrown away.
- A false positive is `rejected` with `MALWARE_FOUND` until a person adds a reviewed exception to that one catalog entry. See "Scan exceptions" above. There is no general allowlist.
- The vulnerability database can't be proven. Anchore signs nothing. A hostile DMZ could ship a database with CVEs removed, and the job would report fewer findings. The listing match, the row counts and the age on the page limit this. They do not remove it.
- A scan can only judge an operating system the database covers. The page shows the coverage, and a distro that is not covered must not be read as "no findings".
- The gzipped SBOMs and grype scans are job artifacts and expire after 30 days. The page and `secrets.json` stay in git. A re-vet writes the artifacts again.
- A page that is too big for the room, or that fails, is `WARN PAGE_FAILED`. The drop is vetted, and its records have no `page` entry.
- The secret scan covers images only. An RPM gets an SBOM and a vulnerability scan.
- A verdict with no `scan_db` was not scanned. It is from before the scan existed, or its drop check failed.
- ClamAV 1.4.6 can't scan a single file over 2 GiB minus 1 byte. Such a file is a loud `SCAN_LIMIT`, never a pass.
- PCRE subsignatures run only on files up to 100 MB, ClamAV's default (`--pcre-max-filesize`). This is a known gap. A larger file is still scanned by the other signature types. Raising the limit needs about the whole file in memory: 2.4 GB for a 1.5 GB file.
