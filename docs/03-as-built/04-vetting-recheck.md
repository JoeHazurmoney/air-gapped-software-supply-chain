# 04. The vetting re-check

This page covers stage four: the hourly vetting job on vet-git01. It re-checks each drop in quarantine against the reviewed catalog and scans it for malware. It also matches each item to the catalog and records a verdict. It builds an SBOM and a vulnerability scan for each image and RPM, with a reviewer page. It writes a vetting record for each file. Last, it gives each item a promotion decision by written rules, and opens an issue for each rejected item.

For the whole path through Nexus, see [A drop's path through Nexus](../01-overview/05-a-drop-through-nexus.md).

## What it's for

The DMZ checks every vendor signature and hash before it sends a drop. But the DMZ faces the internet. If it were compromised, its own records could say "verified" about anything. The intake only proves a drop arrived as the DMZ sealed it. It can't prove the DMZ fetched the right thing.

The re-check removes that risk. Every file and image in quarantine is judged again, inside the enclave, against the reviewed catalog. Nothing the DMZ says counts as a pass. A record from the DMZ may say where to look, never whether something is good.

The re-check is gate 3 of four. A later gate never trusts an earlier one.

```mermaid
flowchart LR
  V["Vendor<br/>(GitHub, Docker Hub,<br/>Red Hat, ...)"] --> A
  subgraph DMZ
    A["1. Acquire<br/>check vendor evidence<br/>against DMZ catalog pins"]
  end
  subgraph Enclave["Vetting enclave"]
    I["2. Intake<br/>check the DMZ's seal<br/>(SHA256SUMS, records, sender)"]
    Q["Quarantine"]
    T["3. Vetting<br/>check against the<br/>reviewed catalog's pins"]
    P["4. Promotion<br/>'passed' files only"]
  end
  A -->|"sealed drop"| I -->|"whole drop, or nothing"| Q --> T -->|"per file"| P
```

The reference for every check is a pin in the reviewed catalog, set by a person. The DMZ's own hashes and "verified" records are never the reference. Vetting checks a vendor's evidence against reviewed pins that the DMZ can't forge. Those are a key's fingerprint or sha256, or an image's pinned digest. So the evidence may safely travel in the drop.

The re-check (P1-F4-S1) checks integrity against pins. A hash or a signature can't say that a vendor's own content is clean. So the malware scan (P1-F4-S2) looks at the bytes themselves. Neither decides what may leave quarantine.

The catalog match (P1-F4-S3) asks a different question: is this a file we asked for? A file can be signed by the right key and still not be one the catalog approved. The AlmaLinux key signs far more packages than the catalog names. The snapshot took 1,121 BaseOS packages (page 02), but the `almalinux-10-baseos` entry names 34. The match turns "the catalog names it" into a check of its own, with a written result for every item.

The vetting record (P1-F4-S4) answers three questions about one file. What was checked? With what result? Who started the run? An auditor can find it by the file's hash, without reading the drop first.

The SBOM and scan pass (P1-F4-S5) answers a reviewer's question. What is inside this drop, and what is known to be wrong with it? The pass lists each package and scans the list against a vulnerability database. It reports and never decides, so a finding can't reject a file. The promotion decision (P1-F4-S7) reads it.

The promotion decision (P1-F4-S7) answers the approver's first question: does a person need to look at this at all? If every update needed a click, people would stop clicking and go around the chain. If none did, a Critical could slip through. So each item gets `auto`, `approval` or `blocked`, with reasons. A person is asked only where one is needed.

Scan exceptions (P1-F1-S9) answer another question. What if a vendor's file trips a signature, and a person has looked and knows it is harmless? Without an answer, every update of that product would be rejected. With a careless one, a real hit could slip through. The job lets one reviewed hit pass, for one product, and checks again that nothing else hides behind it.

## How it works

```mermaid
flowchart LR
  subgraph VG["vet-git01"]
    SCH["vet-drops schedule<br/>minute 47, hourly"]
    JOB["vet-drops job<br/>own locked runner, vet-tools image"]
    LED["bundles project<br/>drops branch: the ledger"]
    CAT["catalog project<br/>main: reviewed pins"]
    VER["bundles project<br/>vetting branch: a verdict file per drop,<br/>a record per file"]
  end
  subgraph VS["vet-store01"]
    NX["Nexus quarantine-raw, quarantine-docker<br/>read only"]
  end
  SCH --> JOB
  LED -->|"loaded, no verdict yet"| JOB
  CAT -->|"entries and record schema,<br/>read once per run"| JOB
  NX -->|"drop map, files and the ClamAV database"| JOB
  JOB -->|"verdict file and records,<br/>one commit"| VER
```

![The vetting project's pipeline list on vet-git01, showing scheduled vet-drops runs](img/04-vetting-pipelines.png)

*Scheduled `vet-drops` pipelines on vet-git01, captured for P1-F4-S1 on 2026-11-25. The runs this page cites (207, 209, 252 and 254) are in the list.*

**The trigger.** The `vet-drops` schedule runs at minute 47 of every hour, UTC (`lab/inventory/group_vars/gitlab_servers.yml`). That is 30 minutes after the intake job's minute 17. It runs on `main` or by hand. A second pipeline waits.

**The catalog trigger.** A merge to the vet catalog's `main` also starts the job. The catalog's `trigger-vetting` job is a trigger to `supply-chain/vetting`, on `main` only, with `strategy: depend`. So the catalog pipeline stays red if the vetting pipeline fails. The trigger sends no variables. Vetting accepts the source `pipeline` on protected `main`, and the resource group still makes a second run wait. It runs after `validate-catalog` passes, on a push to `main`. The hourly schedule stays as the backstop.

**The runner.** The job has its own runner on vet-git01. It is locked, takes protected branches only, and takes only the tag `vet-job`. The Nexus password and ledger token are protected CI variables. Only jobs on protected branches get them, and the pipeline sends those jobs to the locked runner. The job doesn't use the shared runner's `vetting` tag. The runner caps the job container's memory at 2,000 MB, with no swap (`vetting_runner_memory_mb`). If ClamAV runs away on hostile input, the kernel stops the job, not GitLab. When the kernel kills `clamscan` for lack of memory, the job sees it in the kernel's OOM kill counters. The drop gets the fault `NO_MEMORY`, never a verdict on a file.

**What one run does.**
1. It reads the ledger and picks each drop that is `loaded` and has no verdict. It skips `-catalog` drops (a drop kind #56 adds), because the catalog is reviewed by merge request. It vets `-feed` drops first, so a new ClamAV database can serve the same run.
2. It clones the catalog's `main` once and notes the commit.
3. It reads each drop's map from `quarantine-raw`. The map is `SHA256SUMS`, the records and `index.json`. Each file must match the hash the intake recorded.
4. If a catalog import is in review, a drop with an item that change could affect waits. It gets no verdict this run.
5. It checks each item against the catalog entry its record names, using that entry's method. Each item also gets a `catalog-match`.
6. It scans every item with ClamAV, using the newest vetted database.
7. It looks inside each image platform and RPM that was not rejected. It writes an SBOM, a vulnerability scan and, for images, a secret scan. It then builds the reviewer page.
8. It builds one record per file from the verdict and checks each against the catalog's record schema.
9. It writes the verdict file, the records and the reports. The `vetting` branch gets the verdict, the records, the page and each `secrets.json` in one commit. The gzipped SBOMs and scans go to the job's artifacts.

**The checks by kind.** Each runs in the job's container on vet-git01.
- **Raw files and ClamAV databases** are re-hashed and compared with the catalog's pin. ClamAV databases are also signature-checked.
- **RPMs** are checked with `rpmkeys` against only the key the catalog pins. The key file must have exactly the pinned fingerprint. Signed repository metadata is checked too. If the entry pins a separate metadata key (#58), `repomd.xml` is checked against that key in its own keyring. The package key is not used for it. No key evidence in the drop is `not-checkable NO_EVIDENCE`. A key whose fingerprint isn't the pin is `rejected KEY_MISMATCH`. The other metadata files inherit the `repomd.xml` result, as in the catalog match below. The job deletes each package right after its check, so only one package is on disk at a time.
- **Images** must link back to the catalog's pinned index. The vendor's index manifest must hash to a pin and name the stored image. Where the vendor signs, `cosign verify` runs offline with the pinned key. All four catalog image entries pin `linux/amd64`, which is also the acquire script's default.
- **OpenShift archives** are read as a stream, never unpacked. Every blob must hash to its name. Every pinned image and operator version must be present.

**Free software with no signature.** A release file from GitHub or an image from Docker Hub often has no vendor signature. It is still fully checkable. The catalog entry pins the hash or digest, and the job checks the bytes in quarantine against that pin.

| Source | What the catalog pins | What vetting checks | Evidence needed |
|---|---|---|---|
| A GitHub release file | its sha256 | re-hash the bytes in quarantine and compare with the pin | None |
| A Docker Hub image | its digest | the stored image must link back to the pinned digest | One file: the index manifest (#57) |

- **Why an image needs the index manifest.** A Docker Hub digest usually names a multi-arch index. The index manifest is the small vendor file that links that digest to the platform images that arrived. The job checks that it hashes to the pin and names the stored image.
- **A simpler option.** An entry can pin one image manifest's digest directly. Then the pin is the stored manifest, and the index check passes on that.
- **A common misreading.** "The DMZ computes a hash and quarantine recomputes it" is not the check. That only proves the bytes were not changed on the way, and the intake's seal already proves it. It can't catch a DMZ that fetched the wrong thing and hashed it honestly. The check that matters compares the bytes with the reviewed pin.
- **What a hash pin can't do.** It proves these are exactly the bytes a person approved. It doesn't prove the project published them. If a release was swapped before the pin was taken, the pin approves the swapped file.
- **Where the pin came from matters.** The strongest source is independent, such as the project's checksums file, its release page, or a second machine. The weakest is the DMZ's own output, which just trusts the DMZ.

**`NO_EVIDENCE`, and the codes it is not.** The `NO_EVIDENCE` code means the file's catalog entry needs vendor evidence for its check. The drop doesn't carry it.
- **What evidence is needed.** An image needs its index manifest. An image signed with a cosign key also needs the public key and the signature. An RPM needs the vendor's public key.
- **When it happens.** Every image and RPM drop sent before #57 lacks the evidence. To vet one properly, resend its entry from the DMZ with `RESEND`. The new drop then carries the evidence.
- **After #57 it should not happen.** The DMZ always adds the evidence it used. A newer drop without it points to a DMZ bug or tampering. Either way, the file stays blocked.
- **What it does.** The file is `not-checkable`, never `passed`, so promotion never takes it. It is not `rejected`, because nothing was found wrong. Vetting just couldn't judge it.
- **Other `not-checkable` codes.** `NO_VENDOR_SIGNATURE` means repo metadata the vendor doesn't sign. `NO_OFFLINE_CHECK` means a feed with no check that works offline, such as the Grype database's listing.
- **Two more codes.** `NO_PIN` means the entry pins nothing the check could compare. For OpenShift that is no operator package and no additional image. `BAD_ENTRY` means the catalog entry is not shaped as the check expects. The catalog is at fault, not the drop.
- **`NOT_IN_CATALOG` is not among them.** Since P1-F4-S3 it is `rejected`. An item the catalog doesn't name is never promoted, and it is not left as a gap.

**What an OpenShift `passed` means.** It is weaker than an image `passed`, and promotion (P1-F5) must treat the two differently.
- **What it doesn't prove.** An archive can hold more image revisions than the entry names. Those extra images pass unchecked.
- **How it shows.** The passing `manifests` check counts them. For example, it reads "12 of them not reached from a pinned additional image or bundle, so not vetted".
- **How honest the count is.** The DMZ made the filtered catalog that the count uses, and the reviewed entry pins only the index. So a compromised DMZ could hide images from the count. It is a hint for the reviewer, not proof.

**The malware scan.** After the checks above, `clamscan` scans every item. The code is in `lab/seed/vetting/bin/scan.py`, `lab/seed/vetting/bin/stage.py`, `lab/seed/vetting/bin/clamscan.py` and `lab/seed/vetting/bin/scan_db.py`.

```mermaid
flowchart LR
  FD["Newest -feed drop whose<br/>three ClamAV files passed"] --> DB["Database, staged<br/>and hash-checked"]
  IT["Each item of a drop"] --> ST["Staged files<br/>unpacked where ClamAV is blind"]
  DB --> CS["clamscan, in batches<br/>of about 2 GiB"]
  ST --> CS
  CS --> CK["malware-scan check<br/>first in the item's list"]
  CK --> V["Verdict file<br/>with scan_db"]
```

- **What is scanned.** It covers every file and every RPM's payload. It also covers every layer and config blob of each image platform, and every member of each OpenShift archive. It also scans every member of a raw `.tar`, `.tar.gz` or `.tgz` file. ClamAV can't open the zstd payloads of EL10 RPMs or `.tar.zst` files, so the job unpacks those first. It leaves everything else to ClamAV's own unpackers. The job reads each RPM's payload as a cpio stream and scans each member as its own file. ClamAV's scan-size budget is per file, so one 550 MB payload of packed images used it all up (`SCAN_LIMIT`).
- **The database.** It is the newest `-feed` drop whose `main`, `daily` and `bytecode` files all passed vetting. A feed drop vetted earlier in the same run counts. The job fetches the files from quarantine and checks that each hashes to what the verdict recorded.
- **No database means no verdict.** The drop waits and the next run tries again. This is the fault `NO_SCAN_DB`. A drop never gets a verdict that skipped the scan, unless its drop check failed and it has no items.
- **The main limits are loud.** ClamAV skips what is over its limits and says nothing by default. The job turns the alerts on. A file over the size limit, a count or recursion limit, or 10 minutes of scan time is `not-checkable`. Its code is `SCAN_LIMIT`. An encrypted archive or a failed unpack is `SCAN_UNREADABLE`. A file that crashes ClamAV is `SCAN_CRASHED`. None can be `passed`.
- **One quiet gap.** ClamAV runs PCRE subsignatures only on files up to 100 MB, its default. A larger file is still scanned by the other signature types. Raising the limit needs about the whole file in memory, so the job leaves it. See Known limits.
- **A detection rejects.** Any signature hit, heuristics included, is `rejected` with `MALWARE_FOUND`. It beats every other code, so a file that is malware and has a hash mismatch shows as malware.
- **A big file fails loudly.** ClamAV 1.4.6 can't scan a single file over 2 GiB minus 1 byte. The job sets both size limits to 2047 MB, so such a file is a `SCAN_LIMIT`, never a pass.
- **Memory is checked first.** Before each batch the job needs 1,500 MB of room (`vetting_scan_min_available_mb`). Room counts the cgroup's reclaimable page cache. With less, the drop gets the fault `NO_MEMORY`. A lack of memory is never blamed on a file. A run that the kernel kills for lack of memory is the same fault, so it is not `SCAN_CRASHED` either.

**Raw tar files, and scan exceptions (P1-F1-S9).** ClamAV may skip the inside of an archive it cannot open. So the job reads a raw tar itself and scans the files in it. Then it scans the whole file as before. A product's catalog entry may also list known false positives. The code is in `lab/seed/vetting/bin/stage.py` and `scan.py`.

```mermaid
flowchart LR
  RT["Raw .tar, .tar.gz or .tgz<br/>in quarantine"] --> MB["Staged member by member,<br/>then the whole file"]
  MB --> S1["clamscan, first scan"]
  S1 --> H{"Any hit?"}
  H -->|"no"| P["passed"]
  H -->|"yes"| L{"Hit named on the entry the<br/>item's passed catalog-match found?"}
  L -->|"no"| R["rejected MALWARE_FOUND"]
  L -->|"yes"| S2["Re-scan that file<br/>with --allmatch"]
  S2 --> O{"Only listed hits,<br/>and the listed hit repeated?"}
  O -->|"yes"| W["passed, with a waived list"]
  O -->|"another hit"| R
  O -->|"hit not repeated"| N["not-checkable NOT_SCANNED"]
```

- **Raw tar members.** A file with the suffix `.tar`, `.tar.gz` or `.tgz` is streamed one member at a time. Each member goes into a staged file and is scanned as its own file. Then the whole file is scanned too. A name inside the tar is only a label, such as `<file> (member <path>)`. It is never used as a path on disk.
- **Caps.** All of these fail closed. A bloated archive can't use up the host.
  - The data of all members together is capped at 4 GiB. The member that crosses the line is cut and marked `over_cap`, so the item is `SCAN_LIMIT`.
  - The count of members is capped by `check_ocp.MAX_MEMBERS`, 1,000,000.
  - The bytes after the gzip layer are counted. They may pass the data cap only by a small allowance for headers. Past that the item is `unreadable`, because the structure is bloated rather than the data too big.
  - One header record, such as a long name, may be at most 64 KiB.
- **What is `unreadable`.** These are all `SCAN_UNREADABLE`: a corrupt or cut stream, a sparse member, and a link or device that claims data. So are too many members, a header record over the cap and a bloated structure. So is bzip2 or xz content named `.tgz`, because it is not a tar or gzip stream. The members read before the fault are still scanned, and nothing is `passed`.
- **Where exceptions come from.** The job reads the item's passed `catalog-match` check. Its `entry` names the catalog entry, and that entry's `scan_exceptions` are used. The DMZ's label is never used, so a file whose bytes match no entry gets no exceptions. A malformed list waives nothing and never stops the job.
- **The re-scan.** A plain scan names one hit per file, so it could hide a second hit behind a listed one. When a hit is listed, the job scans that file again with `clamscan --allmatch`, which names every hit. Any hit that is not listed rejects the item with `MALWARE_FOUND`.
- **The re-scan must agree.** If it does not repeat the listed hit, the two scans disagree and neither is trusted. The item is `not-checkable` with `NOT_SCANNED`. A listed hit with no re-scan is the same. A crash, a limit or an unreadable result in the re-scan has its usual code, `SCAN_CRASHED`, `SCAN_LIMIT` or `SCAN_UNREADABLE`.
- **Only a hit can be waived.** A limit or an encrypted result never can, whatever the list says.
- **What it looks like.** The item is `passed`, with `code: null`. The `malware-scan` detail ends `nothing found except waived: <names>`. The check carries a `waived` list. Each entry has the `signature`, the `file` (a member is named as one) and the catalog's `reason`. The list is unique by signature and file. A check with no waived hit has no `waived` key.
- **Scope.** An exception covers its signature in any file of the item. It stays in the entry, so it also applies to later updates of the product.

**The catalog match.** Every item ends with one `catalog-match` check, last in its list. It passes only when the item's own bytes or header equal something the catalog entry states. The code is in `lab/seed/vetting/bin/match.py`, `checks.py`, `check_rpm.py`, `check_oci.py`, `check_ocp.py` and `primary.py`.

```mermaid
flowchart LR
  REC["DMZ record<br/>product_id: only picks the entry"] --> ENT["Catalog entry<br/>on main"]
  BY["The item's own bytes<br/>signed RPM header, stored digest,<br/>file hash, file name, listing"] --> M{"Does the entry<br/>state it?"}
  ENT --> M
  M -->|"yes"| P["catalog-match passed<br/>catalog_match: entry, by, value"]
  M -->|"no"| R["rejected NOT_IN_CATALOG<br/>catalog_match: null"]
  R --> Q["Stays in quarantine<br/>rest of the drop unaffected"]
```

- **Identity comes from the bytes.** An RPM is matched by the NEVRA in its own signed header, read only after the signature passed. A record whose `nevra` differs is `rejected RECORD_MISMATCH`. An image is matched by the pinned index that names every stored manifest. A raw file is matched by its hash or its file name, and a feed's file by the vendor's listing.
- **A stray item is rejected on its own.** `NOT_IN_CATALOG` and `WRONG_ECOSYSTEM` moved from `not-checkable` (S1) to `rejected`. One stray file never changes another item's verdict. Only a broken map rejects the whole drop.
- **`catalog_match` is `null` for any rejected item.** A passed item carries `{entry, by, value}`, for example `{"entry": "almalinux-10-baseos", "by": "nevra", "value": "jq-1.7.1-13.el10_3.x86_64"}`. The later per-file record (P1-F4-S4) reads it.
- **Repomd files must match their role.** `repomd.xml` and `repomd.xml.asc` match by name. The other metadata files match when the signed `repomd.xml` lists them. Any other file in an RPM group is rejected.
- **Whole-repo entries are built, and dormant.** For a `whole_repo` entry, a package matches when its header NEVRA and sha256 are in the group's verified `primary.xml`. No active entry uses it yet, so only unit tests exercise it. Without a verified `primary.xml`, the code is `NO_PRIMARY`.
- **Reading `primary.xml` is bounded.** The DMZ chose its bytes. The job reads at most 128 MiB of XML. It refuses a `DOCTYPE` or `ENTITY`, limits depth and element counts, and frees each package as it goes. Breaking a limit gives `NO_PRIMARY`. A zstd file is read with `compression.zstd`, then `python3-zstandard`, then the `zstd` program in `vet-tools`.
- **OpenShift is matched at the operator level.** An extra operator package in an archive is rejected. Images that no pin reaches are counted by the `manifests` check, not rejected. [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) tracks a stricter walk from each pinned bundle.
- **A coverage guard keeps "every item" literal.** Every `content/` path in `SHA256SUMS` must be in at least one item, or the drop check is `BAD_MAP`. The intake can't write such a map.

**The catalog wait.** A catalog change reaches vetting before a person merges it. That is because the `-catalog` drop and the new product's content arrive in the same hour. Without a wait, each change would falsely reject the new product's files.
- **When it applies.** The newest loaded `-catalog` drop has no import record, or its record is `mr-opened` and not yet merged. A content drop waits only if it is that drop's date and number or later. It must also have an item the change could affect. That is a product with no entry on `main`, or an entry the import's branch changes. When the import is unknown, every product counts as changed.
- **What it looks like.** The log says `WAIT <drop> catalog <catalog drop> in review`. No verdict is written, and the run still exits 0. The `SUMMARY` line contains `, <n> waiting`. In a dry run it comes before `, nothing written`.
- **The cap.** `VET_CATALOG_WAIT_HOURS` defaults to 168, a week, counted from the drop's `handled_at`. A missing or unreadable `handled_at` counts as past it. After that, the drop is vetted against `main` as it is, with `WARN CATALOG_WAIT_OVER`.
- **Unknown means wait, up to the cap.** With no import record yet, every newer drop waits. It also waits when the branch can't be cloned or parsed. The same holds when the branch is too big. That means over 1 MiB a file, 5,000 files, or 8 MiB in all. That is Joe's ruling of 2026-11-27. The alternative falsely rejected a bump of an existing product. So an unreadable branch delays vetting by up to the cap. A future handled_at counts as past the cap, so no drop waits forever. It prints `WARN CATALOG_WAIT_INPUT`. If the imports folder or `.dmz-import` can't be read, nothing waits. This happens because the job can't tell a pending import from a merged one.
- **`VET_AGAIN` never waits.** A person asked for it.
- **`VET_AGAIN` skips a file that is already promoted (#143).** Promotion deletes the quarantine copy, so the job could not read it and the whole drop failed with a 404. Now the job treats a file as promoted when quarantine-raw has no copy and `approved-raw` holds the same path. It prints `PROMOTED <hex12> already approved; not re-vetted`. It leaves the file's old record, if any, alone, because that record holds the approval. The rest of the drop is vetted as usual, and the drop counts as vetted. The skipped file stays in the drop's map as context (Ruling AJ). Other checks still read it from `approved-raw`, with its hash checked. Those are a `repomd.xml`, a vendor listing, and the drop's own ClamAV database. It gets no checks, scan or analysis of its own. The verdict lists the skipped file under `skipped`, with its product and its old checks. So a later drop can still pick this drop's database. A 404 for a file that is not in `approved-raw` is still an error. The hourly run never looks in `approved-raw`.

**The SBOM and scan pass (P1-F4-S5).** This pass runs after the malware scan and the match. The job looks inside each image platform and each RPM that was not rejected. A reviewer then sees what a drop holds and what is known to be wrong with it. The code is in `lab/seed/vetting/bin/analyse.py`, `lab/seed/vetting/bin/sbom.py`, `lab/seed/vetting/bin/vuln_db.py`, `lab/seed/vetting/bin/reports.py` and `lab/seed/vetting/bin/wd2l/sbom_report.py`.

```mermaid
flowchart LR
  FD["Newest -feed drop whose<br/>grype-db item passed"] --> DB["Listing checked, imported,<br/>row counts checked"]
  IT["Each image platform and RPM<br/>that was not rejected"] --> ST["Staged: an OCI folder<br/>or an RPM file tree"]
  DB --> TL["unshare: no network<br/>syft, grype, Trivy for images"]
  ST --> TL
  TL --> AN["analysis: coverage, counts,<br/>High and Critical, secrets"]
  TL --> RP["Reports<br/>page and gzipped files"]
  RP --> BR["vetting branch<br/>index.html, secrets.json"]
  RP --> AR["Job artifacts, 30 days<br/>SBOMs and grype scans"]
  AN --> RC["Record: analysis, reports"]
  BR --> RC
  AR --> RC
```

- **What runs.** `syft` writes an SBOM in SPDX and CycloneDX. `grype` scans it for known vulnerabilities. For an image, Trivy also scans for secrets. Trivy does nothing else, so it never counts as vulnerability coverage.
- **A finding never changes a verdict.** The verdict is what the checks said. The findings are for the promotion decision (P1-F4-S7), which reads each record's `analysis`.
- **A failed tool is never "clean".** A tool that fails on one file makes that file's `analysis` `failed`, with `SBOM_FAILED`, `VULN_SCAN_FAILED`, `SECRET_SCAN_FAILED` or `STAGE_FAILED`. A grype run that exits 0 but prints no `matches` list is also `VULN_SCAN_FAILED`. A rejected item is `skipped REJECTED`, and a file that is not an image or an RPM is `skipped NOT_ANALYSED`.
- **The vulnerability database rule.** grype's database travels in `-feed` drops. The job uses the newest `-feed` drop whose grype-db item passed everything that can be checked offline. Its sha256 must equal the vendor's own listing. It may be `not-checkable` only with `NO_OFFLINE_CHECK` or `SCAN_LIMIT`.
- **The database is checked twice more.** The job imports it with `grype db import`, then opens it with SQLite. It needs at least 100,000 vulnerability rows and 10 operating-system rows. Anchore signs nothing, so these checks and the age on the page are all the proof there is. With no usable database, a drop that has images or RPMs gets the fault `NO_VULN_DB`.
- **Coverage.** A scan with no match means little if the database doesn't know the operating system. Each scan records the distro, the version and whether the database covers it. An RPM has no `/etc/os-release`. So the job reads the number from its `.el<N>` tag and takes the name from `VET_EL_DISTRO`.
- **No-network mode.** The job container must reach Nexus, so it can't run with no network. Each tool run is wrapped in `unshare --user --map-root-user --net --`, which gives it a fresh network namespace. The tools' offline switches are set as well, and only `PATH`, the locale and `HOME` reach them. The job's tokens never do. If `unshare` could not run, the agreed fallback is the offline switches alone.
- **Memory.** `VET_ANALYSE_MIN_MB` is 1,500, the same room the malware scan needs. It is checked before each tool run and before the page. `GOMEMLIMIT` is 1,000 MiB on each tool, so Go collects garbage before the cap kills it. The gate is judged on the working set. `memory.peak` counts file cache, so it sits near the cap even when little is in use. Joe chose this on 2026-11-28. Low memory, or a kill during a run, is the fault `NO_MEMORY`.
- **Where the reports go.** Git keeps `reports/<drop>/index.html` and each image's `reports/<drop>/<hex>/secrets.json` on the `vetting` branch. The gzipped SBOMs and grype scans, `reports/<drop>/<hex>/spdx.json.gz`, `cyclonedx.json.gz` and `grype.json.gz`, are job artifacts kept 30 days. Each record's `reports` list names every file with its sha256 and where it is.
- **Phase 1 makes the files. Phase 2 presents them.** Phase 1's job is to produce the full SBOM and scan files for each image and RPM. The reviewer page is the only view of their results in Phase 1. A fuller way to present the results is Phase 2 work. That is why the [2026-12-04 snapshot](../../snapshots/2026-12-04/gitlab/README.md) holds the pages but not the full files.
- **How a reviewer opens the page.** Open `reports/<drop>/index.html` on the `vetting` branch, click Download, and open the file in a browser. GitLab shows HTML in a repository as text. The page works offline. The steps are in `lab/seed/vetting/README.md`.
- **The page may be missing.** If the page process fails, or the files are too big for the room, the log says `WARN PAGE_FAILED`. The SBOMs and scans are still stored, and the records have no `page` entry. Trying again every hour would not help, so it isn't a fault.
- **Cleanup.** The job's own copies of the files are removed in a `finally`. No path of the job reaches a record, a verdict or a log line.

**The verdicts.** Each item gets one of three.

| Verdict | Meaning |
|---|---|
| `passed` | Every check ran and passed. |
| `rejected` | A check ran and failed. The file stays in quarantine. |
| `not-checkable` | A pin or a piece of evidence is missing, or the scan couldn't look at all of it. It always has a code, and it never counts as `passed`. |

When checks combine, `rejected` beats `not-checkable`, and `not-checkable` beats `passed`. The drop's map may have changed since the intake, or be unreadable. Then the whole drop gets one file with `MAP_CHANGED` or `BAD_MAP`, and no item can pass.

**The verdict file.** `vetting/<drop>.json` holds the catalog commit and the version of each tool. It also holds the tools image with its digest, and per-item checks and codes. The first check of every item is `malware-scan`, and the last is `catalog-match`. A passed `malware-scan` that waived a hit also lists it in `waived`. Each item also has a `catalog_match` field. A `scan_db` block names the feed drop. It also gives each database file's version, build time and hash, and the age of `daily.cvd`. The full code list is in `lab/seed/vetting/README.md`. Each item also lists its `subjects` (the files it covers) and the `records` paths for them. An item that was analysed also has a small `analysis` summary for each subject, without the finding lists.

**The vetting record.** Each file, image platform and OpenShift archive gets its own JSON record at `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` on the `vetting` branch. `<xx>` is the first two digits of the hash, so no folder holds thousands of entries. The folder named for the whole hash is the index. To find a file, list `records/sha256/ab/abcdef.../` for a hash that starts `ab`. It shows every drop the file was vetted in.

```mermaid
flowchart LR
  VD["Verdict for a drop<br/>items, checks, scan_db"] --> B["records.build<br/>one record per subject"]
  RI["GitLab's run variables<br/>pipeline, source, started_by"] --> B
  B --> V{"Fits the schema<br/>in the catalog?"}
  SC["vetting-record.schema.json<br/>from the reviewed catalog"] --> V
  V -->|"yes"| W["One commit:<br/>verdict file, records,<br/>old records removed"]
  V -->|"no"| E["ERROR BUG RecordInvalid<br/>nothing written, tried again"]
  W --> PR["Promotion (P1-F5-S1) adds approval<br/>and stores the record beside the file"]
```

- **A record also holds the analysis.** Each record may have an `analysis` block and a `reports` list. The `analysis` block holds the status, code, database used, coverage, severity counts, High and Critical findings and secrets. Both are optional, so older records stay valid. The counts are findings, once per ID, package and version, as on the reviewer page. A bootc image's second copy of a file doesn't count again (#138). A `decision` block is reserved for P1-F4-S7, and the job writes nothing there.
- **A record copies, and never judges.** It holds the item's checks, verdict, code and notes exactly as the verdict file has them, including a `waived` list. It adds the hash, the tool versions, the catalog commit, the pipeline, and `scan_db`, the malware database used. A rejected item still names its database.
- **The product comes from the catalog.** When the item has a `catalog_match`, the record's `product_id` is that entry. The DMZ's label is used only when the item has no such field. A label that isn't a catalog id is recorded as `null`, so it can't fail the schema.
- **Who started it.** `started_by` is the login and ID GitLab gives the run. A manual run, such as `VET_AGAIN`, has `source: web` and names the person who clicked. The hourly schedule has `source: schedule` and names the schedule's owner, which is `root` in the lab. That is not an approval.
- **`approval` is empty until promotion.** The vetting job never writes it. Promotion adds the person who approved, then stores the record beside the file. Phase 1 records are unsigned.
- **The schema is the catalog's.** The job reads `catalog/schema/vetting-record.schema.json` from the catalog clone it already has, and checks every record before it writes. The schema refuses any field it doesn't list. A check name may hold underscores, because `additional_images` is a real one.
- **A bad record is a bug, not a verdict.** A record that fails the schema, or two records with one path, is `ERROR BUG`. Nothing is written for that drop, so the next run tries again.
- **The map check is stricter, so every record has a real hash.** An image with no digest, a bad digest, a missing or odd platform, or a digest listed twice is `BAD_MAP`. So is an OpenShift folder with no archive. The drop gets a verdict file and no records.
- **A re-vet replaces the records.** The job removes the drop's old records in the same commit as the new ones. Records for the same hash from other drops stay.
- **A bad run variable is one error.** A missing or wrong GitLab variable, including a `CI_PIPELINE_URL` that isn't `https://`, is one `ERROR BAD_CONFIG` before any work.
- **A failed push stops the run.** The job deletes its clone when it ends. So a commit that wasn't pushed is never carried to the next run.
- **No backfill.** Drops vetted before this change have no records. `VET_AGAIN=<drop>` makes them.

**A fault is not a verdict.** A Nexus error, a full disk or a failed push writes nothing for that drop. The next run tries again.

## Key decisions

- **The catalog is the only reference.** A drop's records pick which entry applies, then the check binds the file to that entry. A mislabelled raw file fails its own pin and is `rejected`. A label can't buy a weaker check.
- **A record never decides the match.** It may say which entry to look at. The identity comes from the bytes: the signed header, the stored digest, the hash.
- **A stray file is rejected alone.** The intake stays all or nothing, and it doesn't read the catalog. Vetting judges item by item, after the load, so one stray file never rejects a whole drop.
- **A drop waits for a catalog change in review.** The alternative was to reject, then re-run with `VET_AGAIN`. That gives a false reject on every catalog change, and people would learn to ignore rejects. The wait is capped, and an import that can't be read makes every newer drop wait up to the cap.
- **Only `passed` items may be promoted.** The promotion story (P1-F5) builds the rule. The match, the scan and the re-check feed it.
- **Evidence may come from the DMZ.** A key's fingerprint must equal the pin. An index must hash to the pinned digest. The DMZ can't forge either.
- **`not-checkable` is never promotable on its own.** It stays apart from `passed`, so a gap can't look like a pass. The later promotion story decides what a person may do with it.
- **Why `approved-raw`, not the promotions index.** The index is the record of truth for what was promoted. But the vetting job has no access to that project. The vetting account can already read `approved-raw`, and the path holds the file's hash. So the job needs no new account or permission.
- **A verdict file means "vetted".** The job doesn't retry it, because the answer wouldn't change. After a catalog fix, run `VET_AGAIN=<drop>` by hand. The new file and its records replace the old, and git keeps the history.
- **A record is derived from the verdict, in the same commit.** There is one source of truth. The scan and the match only add checks, and the record picks them up. The verdict file and its records can't disagree.
- **The path is the index.** A folder named for the hash needs no separate index file to keep in step.
- **The schema comes from the reviewed catalog.** The job reads one schema, as the DMZ does. A copy that the job kept itself could drift. A test checks the job's test copy against the catalog's.
- **The record names who started the run, not who approved.** Naming the schedule's owner as an approver would read as an approval that never happened. Promotion fills `approval`.
- **Rejected files stay.** The job's Nexus role, `sc-vetting`, can read quarantine and nothing else. It can't write or delete. A late mismatch likely means the DMZ was tampered with, so the bytes are evidence.
- **One job, own project.** Folding it into the intake would tie "did it arrive whole" to "is it good". A fault in one would block the other.
- **Corrupt input is a verdict.** A broken RPM or a truncated ClamAV database is `rejected`. A scan that runs past its limit is `rejected ARCHIVE_UNREADABLE`. A fault would retry the same hostile file every hour.
- **An OpenShift `passed` is weaker than an image `passed`.** It proves integrity and the pinned images. The catalog pins only the index, so bundle digests come from a catalog the DMZ made. The item notes say so.
- **The job calls only enclave hosts.** The enclave hosts have no route to the internet. The lab firewall refuses any connection from an enclave host to the DMZ (P1-F0-S4, [page 05](05-lab-and-operations.md)).
- **The scan sits in the job, not on a new host.** One `clamscan` run per batch needs no new runner, VM or long-lived daemon. Memory is held only while a drop is scanned. A measurement gated this choice (see What was proven).
- **The database comes through the chain.** It is never fetched from the internet. The signatures are checked twice, by `sigtool` in the re-check and by `clamscan` as it loads each file.
- **Unpack only where ClamAV is blind.** The job unpacks RPM payloads and zstd files, and leaves the rest to ClamAV. Fewer unpackers means less hostile parsing outside ClamAV.
- **The scan can't be skipped quietly.** Every limit, encrypted file, failed unpack and crash is a `not-checkable` code. A drop with no database waits. A scan that is short of memory, or killed for lack of it, is a fault, not a verdict.
- **Exceptions are not a quiet allowlist.** The first design had none, because a quiet list would hide a real hit. P1-F1-S9 allows a list that is loud. Each exception is named and reasoned, and it is reviewed in two merge requests. It covers one product, and it is checked again with `--allmatch`. Each use is written in the verdict and the record.
- **The entry comes from the match, not the label.** The DMZ chose the label, and it could name a product that has exceptions. Only the entry that the item's passed `catalog-match` found, from the item's own bytes, counts.
- **The re-scan must repeat the hit.** A plain scan shows one hit per file. A second scan that finds nothing, or something else, means the scans disagree. So the item is `NOT_SCANNED` rather than a pass.
- **A waiver never covers a gap.** Limits, encrypted files and crashes can't be waived, because "ClamAV could not look" is not a false positive.
- **A raw tar is read by the job.** ClamAV may not look inside every archive. Reading the members ourselves, with caps, means a hit inside a rules file is seen and named.
- **Findings inform, they never decide.** A High finding does not reject a file here. The decision story (P1-F4-S7) holds the rule, so the policy can change without touching the checks. The verdict stays what the checks said.
- **A Critical or High needs approval only when a fix exists.** This is wd2l's gate, unchanged. The first design made every Critical need approval. Joe dropped that on 2026-11-28. View 0 of `drop-20261126-180-oci` has 31,797 findings, and only 141 have a fix and a High or Critical rating. Joe also confirmed that the change covers vulnerability findings only. Secrets, failed scans and the other reasons still need approval.
- **Every item gets a decision, and every reason is kept.** Promotion (P1-F5-S1) reads one field for every item, and a reviewer sees the whole picture in one place. A rejected item is `blocked` with one reason.
- **A bad exceptions file sends every analysed item to approval.** Nothing auto-promotes on a broken policy. The job never faults on the file, so vetting carries on. A file that fails the shape tests can't merge, because the MR pipeline runs them. If one reached `main` anyway, the job's unit-test step would stop the run until it is fixed. Only problems the shape tests can't see, such as expiry and the 90-day limit, reach the job as `WARN EXCEPTIONS`.
- **The only control over exceptions is who can merge.** GitLab CE has no code owners. The security owner is the only Maintainer of the vetting project, and `main` takes no pushes.
- **One issue per rejected item, kept without extra state.** The key is in the issue's description, and the bot checks the last 14 days each run. A closed issue is never reopened.
- **A failed tool is `failed`, never clean.** An empty scan result and a scan that did not run look alike to a reader. So a failure is written down with a code, and a grype run with no `matches` list is a failure.
- **The vulnerability database comes through the chain, and it can't be proven.** It is never fetched from the internet. Anchore signs nothing, so a hostile DMZ could ship one with CVEs removed. The listing match, the row counts and the age on the page limit that risk. They do not remove it.
- **Two places for reports, chosen by size.** The page and `secrets.json` are small and stay in git. The full files are about 100 MB for one RPM drop, so they are job artifacts for 30 days. Joe chose this on 2026-11-28 after Task 1 measured the files.
- **The tools run with no network.** They read hostile input, so each run gets a fresh network namespace, and its own offline switches too. This is the same worry as P.14, with a cheaper fix than a new worker.
- **Memory is judged on the working set.** `memory.peak` counts file cache, so it would block a run that is in fact fine. Joe chose the working set on 2026-11-28.
- **No part of a secret enters git.** Trivy masks its match, and the job drops the match and code lines anyway. It keeps the rule, category, severity, title, file and line numbers.
- **The P.14 exception now covers `clamscan`.** Plan decision P.14 asks for scanners in disposable workers with no network. In Phase 1, `clamscan` parses hostile content in the same container that can reach Nexus. The re-check's own tools already do the same. The memory cap and the throw-away container limit the damage. A no-network scan worker waits for P1-F0-S4 or Phase 2.
- **SBOM and scan design:** [the SBOM and scans design](../superpowers/specs/2026-11-27-p1-f4-s5-sbom-scans-design.md).
- **Record design:** [the vetting record design](../superpowers/specs/2026-11-26-p1-f4-s4-vetting-record-design.md).
- **Specs:** [the catalog match design](../superpowers/specs/2026-11-26-p1-f4-s3-catalog-match-design.md), [the malware scan design](../superpowers/specs/2026-11-26-p1-f4-s2-malware-scan-design.md), [the re-check design](../superpowers/specs/2026-11-24-p1-f4-s1-recheck-design.md). See also [how a file is trusted](../02-design/04-vetting-and-evidence.md), which explains the gates and the evidence, and [drops and all-or-nothing](03-crossing-1-and-intake.md).

## What was proven

Built means merged to `main`. Proven means a check passed on the lab and was recorded. All runs below are on 2026-11-25 UTC, and the record is the story's pull request, [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64).

| Claim | Proof | What it asserts | PR |
|---|---|---|---|
| The job's setup is as designed | `lab/playbooks/vetting_checks.yml`, tag `setup` | The runner is online, locked, protected-refs only and tagged `vet-job`. The `vet-drops` schedule exists. The `vetting` branch lets Developers push, Maintainers merge, and no force push. | [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) |
| A real run vets every loaded drop | Pipeline 209, and the `tonight` check, recorded in PR #64 | The run vetted 39 drops, with 0 failed and 0 rejected (PR #64, Evidence). By kind (same source): `ocp` 1 passed. `feed` 3 passed, 2 not-checkable. `raw` 4 passed, 6 not-checkable. `oci` 0 passed, 4 not-checkable `NO_EVIDENCE`. `rpm` 0 passed, 136 not-checkable `NO_EVIDENCE`. The 4 intake-check test drops are `NOT_IN_CATALOG`. The `tonight` check takes a named list of drops (`lab/playbooks/vetting_checks.yml`, lines 171 to 180). The PR says it "passed for 35 drops". The PR doesn't say why that is 4 fewer than 39. | [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) |
| A wrong hash is rejected, and the bytes stay | `vetting_checks.yml`, tag `negative` (pipeline 252) | A raw file whose bytes differ from the catalog's pin is `rejected HASH_MISMATCH`. The same bytes are still in quarantine afterwards. | [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) |
| A rerun adds nothing | `vetting_checks.yml`, tag `rerun` (pipeline 254) | A run with nothing new adds no commit to the `vetting` branch. | [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) |
| A dry run plans without writing | Pipeline 207, started with a temporary `VET_DRY_RUN=true` | Its last line was `SUMMARY dry run, 39 drops planned, 0 failed, nothing written` (PR #64, Evidence). | [#64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64) |

The `NO_EVIDENCE` result for images and RPMs is expected, not a failure. Those drops were made before drops carried vendor evidence.

### The malware scan (P1-F4-S2)

The scan was proven on the lab on 2026-11-27 UTC. The record is story issue [#85](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/85). The job's code reached vet-git01 in two merge requests on its `vetting` project. Merge request !4 added the scan. Merge request !5 added the per-member scan of RPM payloads. Joe said to merge both.

**Measured first (Task 1).** This ran before any code was written, with ClamAV 1.4.6 in the `vet-tools` image.

| Fact | Result |
|---|---|
| Loading the full database (`main`, `daily`, `bytecode`, about 108 MB) | About 4 seconds |
| `clamscan`'s resident size with the database alone | About 965 MB |
| Peak on a 914 MB image (largest layer 303 MB) | 1,056 MB. This is the small-image case. |
| A 914 MB image | Scanned in 77 seconds |
| Peak on a 1.5 GB file | 1,271 MB |
| Peak on a 2,000 MB file, and on a 2,040 MB file | 1,371 MB, and 1,381 MB |
| vet-git01's available memory, when it had 6 GB | About 2,050 MB at rest, and 1,985 MB at the lowest during a vetting run |
| Swap, and free space on `/var` | No swap, and 85 GB free |

**The first decision: go.** The go rule is the peak plus 300 MB, which must fit in the available memory minus 500 MB. For the small image, 1,056 + 300 is 1,356 MB. That is at most 2,031 - 500 = 1,531 MB, so Joe said go and the code was built. The first values were a 1,400 MB cap and a 1,200 MB check.

**The 2 GiB finding and Joe's 7 GB call.** `clamscan`'s memory grows with the size of the file, so the small image understated big files. At the 2 GiB limit the rule gave about 1,690 MB against 1,552 MB allowed. So it failed on 6 GB. The options were a lower per-file limit (1 GiB), more RAM for vet-git01, or a separate scan VM. Joe chose 7 GB for vet-git01 and kept the 2 GiB limit. The VM was resized on 2026-11-27 and came back with 3,606 MB available on a fresh boot. The cap became 1,700 MB (1,381 + 300, rounded up to 50). The check became 1,500 MB (1,381 + 100, rounded up).

**The five drops, re-vetted with the scan.** Each ran by hand with `VET_AGAIN`, with the schedule off for the run and back on after. Every run logged `INFO memory cap 1700 MB, available 1681 MB`, which proves the cgroup cap live. Every run also logged `SCANDB drop-20261127-181-feed`, `daily 28194`, 1 day old. No real vendor item was `rejected MALWARE_FOUND`. The lowest memory and free disk during each run were not recorded.

| Drop (by acquire run) | Pipeline | Time | Result |
|---|---|---|---|
| `181-feed` | 480 | 31 s | 3 passed, 0 rejected, 2 not-checkable |
| `179-raw` | 482 | 62 s | 4 passed, 0 rejected, 6 not-checkable |
| `180-rpm` | 484 | 145 s | 1 passed, 0 rejected, 3 not-checkable |
| `180-oci` | 486 | 372 s | 3 passed, 0 rejected, 0 not-checkable |
| `177-ocp` | 488 | 1,138 s | 1 passed, 0 rejected, 0 not-checkable |

**The verdicts against the ones before the scan.** They were identical except for the scan's own limits. Two items changed, and both became `SCAN_LIMIT`:

- **The `grype-db` archive** (`vulnerability-db_v6.1.10_...tar.zst`) became not-checkable `SCAN_LIMIT` for its unpacked size. It was `NO_OFFLINE_CHECK` before, so it could never be promoted either way. It is still a limit, and [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97) tracks it.
- **`gitlab-runner-helper-images-19.6.1-1.noarch.rpm`** became not-checkable `SCAN_LIMIT` for its payload. It had been `passed`, so this would have blocked the 19.6.1 promotion. A probe found the cause: ClamAV's `--max-scansize` (2047M). The payload is one 549.5 MB cpio file that holds 12 helper images, which unpack to 2.53 GB. Raising the flag to 4000M and 6000M did not help. Scanning each member as its own file passed all 12 in 190 s. Joe chose that fix, which became Task 13 (merge request !5). The helper-images file now reads `passed`.

**The test file.** The `malware` check built a drop whose `grype-db` file holds the standard antivirus test file (EICAR). The file is put together at run time. The job rejected it in pipeline 492. The drop is `drop-20261127-5050629-raw`, and the verdict is `MALWARE_FOUND`: "ClamAV found Eicar-Test-Signature in content/raw/grype-db/vetting-s2-eicar.txt". Its verdict carries the scan database `drop-20261127-181-feed`. The bytes stayed in quarantine. The check passed with ok=91 and failed=0, and the rerun (pipeline 494) added no commit.

**`NO_MEMORY` on the 117-package drop, and the 1,800 MB cap.** After Task 13, `drop-20261126-177-rpm` stopped with `ERROR NO_MEMORY drop-20261126-177-rpm need 1500 MB, 1444 MB available` (pipeline 519, 190 s). It was a fault, nothing was written, and the schedule was restored. vet-git01 had 3,268 MB free, so the limit was the cap. The room inside the cap is 1,700 MB minus the job's own memory. That was about 256 MB on this drop. The cap left the job only 200 MB above the check. Joe chose a 1,800 MB cap. It was applied with `vetting_job.yml -e vetting_schedule_active=true`. Without that flag the playbook turns `vet-drops` off. That happened once, in Task 11's first step at 02:59, and was fixed within a minute.

**The 117-package drop, clean.** After the cap change, `drop-20261126-177-rpm` ran in pipeline 521 in 908 s. It ended with 129 passed, 0 rejected and 7 not-checkable. All 7 are repodata files with `NO_VENDOR_SIGNATURE`, the same as before the scan. Every item's `malware-scan` passed. The log shows `INFO memory cap 1800 MB, available 1781 MB`. The `180-rpm` re-vet in pipeline 517 took 268 s. It had 2 passed and 2 not-checkable (the same repodata files), and the helper-images file now passed.

**The `tonight` check.** It first failed for two reasons. Its rule for images and RPMs was stale from before the evidence work (#57). Also, two items hit a scan limit. The rule was fixed. A limit is allowed but printed. `MALWARE_FOUND` or any rejected image, RPM or raw file is never ok. It then passed with ok=16 and failed=0 on 2026-11-27 at 05:06, and listed the two limits. After Task 13 it passed again with ok=16 and failed=0 on `180-rpm` and `177-rpm`, and listed no limits.

The job's unit tests run in the enclave GitLab. Merge request pipelines run them on the shared runner, and each `vet-drops` run runs them first on its own runner. GitHub CI doesn't run them. They aren't live proof.

### The catalog match (P1-F4-S3)

The catalog match was proven live on 2026-11-27, with the `vet-drops` schedule paused until the real drops were judged.

- **Dry runs first.** Each of the six newest real drops ran once as a dry run, one of each kind. None was rejected, so the real runs went ahead.
- **Real drops.** The same six were vetted again with `VET_AGAIN` (pipelines 92 to 99). Every item ends with one `catalog-match`, and no real item was rejected. The matches, by how they matched:

  | Drop | Matched by |
  |---|---|
  | `20261127-181-feed` | file name 4, listing 1 |
  | `20261126-179-raw` | SHA-256 4, file name 6 |
  | `20261126-180-rpm` | NEVRA 2, metadata 1, none 1 |
  | `20261126-180-oci` | digest 3 |
  | `20261126-177-ocp` | OpenShift pins 1 |
  | `20261126-177-rpm` | NEVRA 117, metadata 15, none 4 |

- **Inherited results.** A repository's metadata files copy the result of its `repodata` check. GitLab's and EPEL's repositories have no pinned signature, so those files are `not-checkable` with `NO_VENDOR_SIGNATURE`, as designed. The `match` check allows this, and nothing else.
- **The extra-package rule held.** `EXTRA_PACKAGES_REJECT` was on for the real OpenShift drop, and it passed. So oc-mirror added no packages of its own there.
- **The memory cap went up.** With the match, the 136-item `177-rpm` drop used about 336 MB itself. The 1,800 MB cap left too little room, and it failed `NO_MEMORY` even alone. The cap is now 2,000 MB, and the drop then vetted as before: 129 passed, 0 rejected, 7 not-checkable.
- **A stray file and a mislabelled package.** `vetting_checks.yml --tags extra` built a test drop from `177-rpm`. It held one real raw file, one stray file, and one AppStream package labelled as BaseOS. Pipeline 561 vetted it 1 passed, 2 rejected, 0 not-checkable. The stray file and the package were `rejected` with `NOT_IN_CATALOG`, and the real file passed by its SHA-256. The package's key and signature checks passed; only the match failed.
- **Regression.** `--tags negative,rerun` passed. The negative drop was rejected `HASH_MISMATCH` (pipeline 558), and the rerun vetted nothing and made no commit (pipeline 560).
- **The wait.** Unit tests prove the wait for an unmerged catalog import. It was first seen live in P1-F4-S6, below.

### The vetting record (P1-F4-S4)

The record was proven live on 2026-11-27 UTC. The story issue is [#87](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/87). Pipeline numbers below are GitLab's project-wide ids, as in S1's table.

- **Deployed in order.** The schema is in the catalog, so it had to reach vet-git01 first.
  1. dmz-git01 catalog merge request !25 added the four schema files. It merged at 21:34 and started acquire run 182.
  2. The intake loaded `drop-20261127-182-catalog` and opened vet-git01 catalog merge request !29. It merged at 22:31. vet-git01's `catalog/schema/vetting-record.schema.json` is byte-equal to the branch's.
  3. `VET_TOOLS_IMAGE` was set at 21:42 with `vetting_job.yml -e vetting_schedule_active=true`, before the seed merge request.
  4. Vetting merge request !7 (12 files) passed its `unit-tests` pipeline 571 and merged at 22:33.
- **The job image.** `vet-tools` tag `inputs-ae5d9a40122d` is 616.2 MB, against 613.3 MB for S2's image. `import jsonschema` works in it (4.19.1). Nothing needed a rebuild after S3 merged, because S3 changed no image.
- **The schedule's owner is `root`.** The `vet-drops` schedule (id 2) was inactive when the proof began, though it should have been active. `vetting_job.yml -e vetting_schedule_active=true` turned it on. It is active, with no variables, now.
- **A manual run.** The `VET_AGAIN=drop-20261127-181-feed` variable was set in GitLab's "New pipeline" form, clicked by a headless browser signed in as `root`. Pipeline 572 (job 378) has source `web`, and it logged `RECORDS drop-20261127-181-feed 5`. The `records` check passed with 5 records, source `web` and `started_by` `root`. The login is whoever clicked, and here that was `root`.
- **Scheduled runs.** Each of six drops was re-vetted from the schedule with `VET_AGAIN` set on it. Every run has source `schedule`, and GitLab filled `started_by` with `root`, the schedule's owner. The `records` check passed for each.

  | Drop | Pipeline | Records |
  |---|---|---|
  | `20261127-181-feed` | 574 | 5 |
  | `20261126-179-raw` | 576 | 10 |
  | `20261126-180-oci` | 578 | 3 |
  | `20261126-180-rpm` | 580 | 4 |
  | `20261126-177-rpm` | 582 | 136 |
  | `20261126-177-ocp` | 584 | 1 |

- **The index finds a file in more than one drop.** The `gitlab-runner` RPM's two hashes (`4f65c129...` and `b7080f29...`) are in both `177-rpm` and `180-rpm`. Each hash folder holds two drop folders.
- **The folders match the verdicts.** One recursive tree listing of `records/sha256` on the `vetting` branch showed 165 record files. Every path has its first folder equal to the hash's first two digits. The count under each drop equals the verdict's `records`, for all eight drops. They are `177-ocp` 1, `177-rpm` 136, `179-raw` 10, `180-oci` 3, `180-rpm` 4, `181-feed` 5, `182-feed` 5, `8233502-raw` 1.
- **A wrong hash gives a rejected record.** `vetting_checks.yml --tags negative` built `drop-20261127-8233502-raw`. Pipeline 587 rejected it with `HASH_MISMATCH` and wrote one record, `rejected HASH_MISMATCH`.
- **A rerun adds nothing.** Pipeline 591 found nothing new and made no commit. The first `--tags negative,rerun` run failed on its rerun half. That is because a real nightly drop (`182-feed`) was vetted in the middle of it. That was a new drop, not a fault. The `rerun` tag alone passed.
- **A dry run writes nothing.** Pipeline 592 printed `PLAN drop-20261126-180-rpm - records 4` and `SUMMARY dry run, 1 drops planned, 0 failed, nothing written`. The branch head did not move.
- **The branch stayed small.** A `--depth 1` clone of `vetting` took 0.15 s before and 0.16 to 0.17 s after. The checkout grew from 1.2 MB (79 files) to 2.1 MB (246 files, 449 folders). That is far under the plan's 10 MB limit, so the sparse checkout isn't needed yet.
- **Three screenshots** are in the vault's `screenshots/P1-F4-S4/`. They are the job log with its `RECORDS` line, a record file, and a hash folder that holds two drops.

### Add a product, scan exceptions and raw tars (P1-F1-S9)

This was proven live on 2026-11-28 UTC. The story issue is [#100](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/100). Times are UTC.

- **Deployed in order.**
  1. dmz-git01 catalog merge request !29 (12 files) merged at 04:33 and started acquire run 254.
  2. vet-git01 vetting merge request !9 (12 files, `unit-tests` job green) merged at 04:36.
  3. The vet-git01 catalog needed S9's schema and tools before the Snort entry could cross. Seed update merge request !34 (12 files, no entry) merged at 05:35. Import merge request !33 had failed its own pipeline until then, and merged at 05:36.
- **Raw tars are read member by member.** The job re-vetted `drop-20261126-179-raw` (pipeline 645, 70 s, against 66 s before). All 10 items kept their old result: 4 `passed` and 6 `not-checkable SUPPORTING_FILE`. The tars now scan far more bytes. For oc-mirror, the scan went from 1 file and 131 MB to 2 files and 449 MB. For community-general, it went from 1 file to 3,340 files.
- **Memory held.** A 10 s sampler on vet-git01 showed a peak of 4,508 MB used of 6,670 MB. It also showed at least 2,161 MB available. The python and clamd processes peaked at 1,023 MB.
- **The matching checks passed.** `vetting_checks.yml --tags tonight,match,records` ran with 83 tasks ok and none failed. It found 10 records for the re-vetted drop.
- **Snort 3 community rules went through the page.** `catalog/ADDING.md` was followed word for word.
  - DMZ merge request !30 merged at 04:42. Acquire run 257 took 71 s, checked the SHA-256 and sent `drop-20261128-193-raw`.
  - The intake opened import merge request !33 at 05:23.
  - After the merge at 05:36, the 05:53 run gave `passed`. The item has `catalog_match` `snort3-community-rules` by `sha256`, and `malware-scan` says `ClamAV 1.4.6, daily 28194: 6 files, 2684485 bytes, nothing found`. No exception was needed.
- **The waiver path works (W1).** `vetting_checks.yml --tags waiver` ran with `drop-20261128-193-feed`, whose three `.cvd` files passed. It finished in 80 s with 38 tasks ok. It uses a made-up signature, `S9-Test-Signature`, in a lab-only database.

  | Case | Result |
  |---|---|
  | `reject` | `MALWARE_FOUND`: the signature is in `marker.txt` inside a tar, and the entry has no exception. |
  | `waive` | `passed`, with `nothing found except waived`. Two waived lines, the file and the member, each with its reason. |
  | `allmatch` | `MALWARE_FOUND` for `Eicar-Test-Signature`, which can't be waived and sits beside the listed hit. |
  | `scope` | `MALWARE_FOUND` for another product that has no exception. |

- **Two bugs in the W1 play showed only live.** The first run failed in 5 s. The play's first task is delegated to localhost, which gave vet-git01 the control node's python path. The cleanup then failed. The second run stopped on `NO_SPACE`, because the temp folder was on a 3.3 GB tmpfs. The stager also keeps 5 GiB free. The play now pins `/usr/bin/python3` and uses `/var/tmp`. A test guards both.
- **The page was followed by an agent, so its minutes are a floor.** The whole path took 73 minutes from the first command to the verdict. Most of it was waiting: 41 minutes for the intake, and 17 for the hourly run. The typed steps came to about 3 minutes up to a green acquire run.
- **Three screenshots** are in the vault's `screenshots/P1-F1-S9/`. They are the DMZ merge request with `pin_raw.py`'s output, the import diff, and the passing verdict.

### Vetting starts when the catalog merges (P1-F4-S6)

This was proven live on 2026-11-28 UTC. The story issue is [#122](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/122). Times are UTC.

- **Deployed in order.**
  1. The record's schema crossed first, alone. A live check found that a run started by a pipeline has the source `pipeline`. The schema and `records.py` allowed only `schedule` and `web`. Both now allow `pipeline`. The change went by DMZ catalog merge request !32 at 11:23. It then went through acquire, the intake and import merge request !36 at 11:32.
  2. Vetting merge request !10 merged at 11:34. It has the code and the CI change.
  3. Catalog merge request !37 merged at 11:34, with only the `trigger-vetting` job.
- **A merge started vetting.** Merging !37 started catalog pipeline 686 and vetting pipeline 687 (job 463). The run started 7 seconds after the merge, which is 0.1 minutes. Before, the wait was up to 60 minutes.
- **A held drop waited, then was vetted by the merge.**
  1. DMZ merge request !33 (merged at 11:37) changed the `notes` of one catalog entry, `ansible-community-general`. A resend sent its content as `drop-20261128-202-raw`. The intake opened import merge request !38.
  2. The :53 run (pipeline 696, job 467) printed `WAIT drop-20261128-202-raw catalog drop-20261128-201-catalog in review`. Its summary was `2 drops vetted, 0 failed, 1 waiting`. The drop got no verdict.
  3. Merging !38 at 12:00:13 started catalog pipeline 699 and vetting pipeline 700. The run (job 470) started at 12:00:20, 7 seconds later, which is 0.12 minutes. It said `OK drop-20261128-202-raw vetted 1 passed, 0 rejected, 0 not-checkable`, and `RECORDS ... 1`.
- **The record names the trigger.** `pipeline.source` is `pipeline` and `started_by` is `root`, the user who merged. The verdict's `catalog_commit` and the record's both equal the merge commit, `d8c81670141106f6743c500218bdc09d46da6782`. The earlier run's `drop-20261128-200-feed` matched its merge commit too (`a5ed3c18`).
- **Memory held.** `WAIT memory` and `NO_MEMORY` were 0 across jobs 463, 467 and 470.
- **The schedules were left as found.** `vet-drops` is still at minute 47, and the intake at minute 17. No merge request was left open.
- **Four screenshots** are in the vault's `screenshots/P1-F4-S6/`: the catalog's merge pipeline (699) and the vetting pipeline it started (700). The other two are the `vet-drops` logs of the waiting run (467) and the merge-started run (470).

### SBOM, scans and reviewer page (P1-F4-S5)

The story issue is [#125](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/125). The unit tests passed in the job image. The live proof ran on vet-git01 on 2026-11-28 UTC, on two drops. One was `drop-20261126-180-oci` (two almalinux-bootc builds and the gitlab-runner image). The other was `drop-20261128-191-rpm` (two gitlab-runner RPMs).

**Measured first (Task 1, 2026-11-28).** This ran before any code was written, on the three probe images and on RPM drops. The design is [the SBOM and scans design](../superpowers/specs/2026-11-27-p1-f4-s5-sbom-scans-design.md).

| Fact | Result |
|---|---|
| Working (anonymous) memory of syft, grype, Trivy and the page, with `GOMEMLIMIT=1000MiB` | Under 1,300 MB for every one. Nothing was killed. |
| `memory.peak` | Near the cap, because it counts file cache. This is why Joe chose the working set as the gate. |
| syft on the biggest image (gitlab-ee), before and after `GOMEMLIMIT` | 1,656 MB, then 1,001 MB, at the same speed. |
| Tool time for the three probe images | About 1 minute. |
| Tool time for 117 RPMs | 7 minutes, or 5 without one 552 MB RPM. |
| Page size | 1.2 to 28.6 MB each. |
| Gzipped full reports | About 100 MB for the 117-RPM drop, and 30 to 50 MB for a big image. |

That last row is why the full files are job artifacts and not git. In git they would add several GB a year.

**Measured cost.** Task 1 gave the numbers above. The live run on vet-git01 gives the rest.

| Cost | Result |
|---|---|
| Peak working memory of the whole analysis pass, live | 1.24 GB on the image drop and 1.52 GB on the RPM drop (anonymous memory). `memory.peak` was about 2.10 GB, because it counts file cache. |
| Free disk on `/var` before a run, and after | The image drop dipped from 85.0 GB to 78.4 GB, and the RPM drop by about 4.7 GB. Both came back once the job's temp files were removed. |
| Disk growth on a large RPM drop | Not measured: no large RPM drop was in the lab. On the 2-RPM drop, git grew by the 15 KB page. |
| Findings held in memory for about 1,000 RPMs | Not measured, for the same reason. Each grype report is now parsed in a short-lived child, so the job keeps only small summaries. |
| Time the pass takes for one drop | 571 s for the image drop, with its page (pipeline 790). 351 s for the RPM drop (pipeline 779). |
| `vet-tools` image size | 980 MB, up from 616 MB: 364 MB larger. |
| How the RPM page view looks | One view per RPM, listing the Go modules syft found inside it, with the RPM named on the Packages line. The OS shows as not covered, since a third-party RPM has no `.el` tag. Screenshot `p1-f4-s5-page-rpm`. |

The 1,104-RPM snapshot from P1-F2-S9 would take about 68 minutes of tool time, from the 7-minute figure above. That is a scaled estimate and not a measurement. The job's timeout is 3 hours.

**Deploy order.** The `vet-tools` image `inputs-77d7c82d1876` is built and pushed. The live deploy then follows the lab order in `lab/playbooks/vetting_job.yml`. That playbook sets `VET_ANALYSE_MIN_MB`, `VET_EL_DISTRO` and vet-git01's artifact limit of 2,048 MB. The live run went like this (times UTC):
1. Catalog import merge request !40 brought the schema change across first.
2. Vetting seed merge request !11 merged at about 18:15. Its unit-tests job had first failed. The tool pin tests need the repo layout, so they now skip in the seeded project.
3. Pipeline 777 (18:37) hit `NO_MEMORY` before Trivy. The job had parsed grype's 209 MB report in its own process and kept about 480 MB after. Merge request !12 (about 20:40) moved that parse into a short-lived child.
4. Pipeline 779 vetted the RPM drop, and pipeline 785 the image drop. Both passed, but the image drop got `WARN PAGE_FAILED`. Its two bootc views needed an estimated 2,167 MB against 1,705 MB of room.
5. Merge request !13 (about 21:32) builds the page from a trimmed grype copy. That is 5.8 MB instead of 216 MB per bootc view. Pipeline 790 then wrote the page.
6. Merge request !14 (23:04) fixed the RPM view, which had listed only syft's root for the file. Pipeline 796 then vetted the RPM drop again in 352 s.

### Promotion decision by policy (P1-F4-S7)

The story issue is [#137](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/137). The design is [the promotion policy design](../superpowers/specs/2026-11-27-p1-f4-s7-promotion-policy-design.md). The unit tests passed in the job image. The live proof ran on vet-git01 on 2026-11-29 UTC. Seed merge requests !15, !16 and !18 carried the code, and merge requests !17 and !19 changed the policy file.

```mermaid
flowchart TD
  V["Verdict item<br/>passed, not-checkable or rejected"] --> D
  A["S5 analysis<br/>findings, coverage, database age"] --> D
  X[("vuln-exceptions.json<br/>vetting project, main")] --> L["load_policy<br/>once per run, on today's date"]
  L -->|"valid lines, and any problem"| D
  D{"policy.decide<br/>one decision per subject"} --> C["policy.combine<br/>worst result, all reasons"]
  C --> VF["Verdict file item<br/>decision block"]
  C --> RC["Vetting record<br/>decision block, same commit"]
  VF --> LG["DECISION log line"]
  VF -->|"rejected items,<br/>drops of the last 14 days"| B["Issue bot<br/>once per run, after the drop loop"]
  B --> LI["List issues, state=all"]
  LI -->|"no vet-key yet"| IS["New issue<br/>label vetting-rejected"]
  LI -->|"key found, open or closed"| SK["Skip"]
  VF -.-> P["P1-F5-S1 promotes auto,<br/>waits for a person on approval"]
```

**What was built.**
- `lab/seed/vetting/bin/policy.py` decides each subject, then combines an image's platforms into one decision for the item. The rules and codes are in the vetting README.
- The decision is written into the verdict item and the record, in the same commit. The log gets `DECISION <drop> auto=<n> approval=<n> blocked=<n>` after `RECORDS`.
- `lab/seed/vetting/vuln-exceptions.json` starts empty. `lab/seed/vetting/tests/test_exceptions_file.py` checks its shape in the merge request pipeline.
- `lab/seed/vetting/bin/issues.py` is the issue bot. `lab/playbooks/vetting_job.yml` makes its token, its CI variable and the label. `lab/playbooks/gitlab_checks.yml` checks that `main` is protected and that `vet-dev` is a Developer at most.
- `vuln_gate.py` has no S7 change. The record schema has none either.

**How the bot behaves.**
- It runs once per run, after the drop loop, even if a drop failed. A dry run prints `PLAN ISSUE` lines and calls nothing.
- A missing bot setting is `ERROR BAD_CONFIG`, the bot is skipped, and the job exits 1. Merge request pipelines run only the unit tests, so they never need the token.
- It lists issues with `state=all`, so a closed issue is never reopened. The list has no author filter. Forging a key takes Reporter access, and those people can close bot issues anyway. The verdict still blocks the item, so the cost is at most one hidden notification.
- After a ledger fault it is skipped, and the next run does it.
- A rejected item in a drop dated after tomorrow (UTC) gets no issue. The list call would not show the issue the bot had just opened, so each run would open another. The verdict still blocks the item. The log shows one `WARN ISSUE <drop> future drop date, no issue` line per such drop, every run.
- It prints `ISSUE <drop> <hex8> opened #<iid>` for each issue. This line was added after the first live run opened issues and the log showed nothing.

**As-built notes.**
- **The schema still says "Reserved".** The record schema's `decision` description in `catalog/schema/vetting-record.schema.json` still says "Reserved for P1-F4-S7". S7 made no schema change, so the text is out of date. Fix it in the next schema story.
- **A `SECRET` reason can count fewer findings than the analysis shows.** The decision merges findings first, so the same rule in the same file counts once. The analysis's `gated` list is capped, so it can also differ from the decision's count.
- **The lab's `root` gap.** In the lab, `root` merges exception changes, and any admin can. In production, a named security owner must be the only Maintainer.
- **The first run made a backfill.** It opened 23 issues, for rejected items of the last 15 days. Joe closed all 23 on 2026-11-29. They stay counted, so the bot never reopens them.

**Found live: the tests blocked every exception.** Two tests in `lab/seed/vetting/tests/test_exceptions_file.py` required the live file to stay empty. The merge request pipeline runs them, and `main` needs a passing pipeline. So no exception could ever merge: MR !17's pipeline 811 failed. Commit `15fdf50` fixed it. The tests now check the shape, and load each line alone on its own expiry day. Nothing compares expiry with today, except one check that runs in merge request pipelines only. The scheduled job runs the unit tests first. So such a test would stop all vetting on the day a line expired.

**Live results (vet-git01, 2026-11-29 UTC).**

| Check | Result |
|---|---|
| The OCI drop `drop-20261126-180-oci`, pipeline 806 | `DECISION auto=0 approval=3 blocked=0`. The gitlab-runner item needs approval for 5 Criticals and 36 Highs with a fix (`CRITICAL`, `HIGH_FIXABLE`). |
| The RPM drop `drop-20261128-191-rpm`, pipeline 809 | `DECISION auto=5 approval=0 blocked=0`. |
| The EICAR test drop `drop-20261127-5050629-raw`, pipeline 815 | `DECISION` shows `blocked=1`. #12 opened in pipeline 806's first reconcile. Pipeline 815 re-vetted the drop after #12 was closed and opened no second issue. This meets AC7 ("re-vetting the EICAR drop opens one issue") in an equivalent way. |
| Exception MR !17, opened by the Developer `vet-dev` | One line for `GO-2024-2887` in `stdlib`, 30 days, `approved_by: joe`. Pipeline 813 passed. vet-dev's merge was refused (HTTP 401, `can_merge` false). |
| `root` merges !17 (`7285426`), then the OCI drop runs again as pipeline 817 | The runner item's `waived` lists `GO-2024-2887 stdlib` (joe, 2026-12-29). Its Critical count fell from 5 to 4. It still needs approval for the rest. |
| Removal MR !19, merged by `root` (`0c09c34`) | The file matches the seed again (sha256 `36881bbe…`). vet-dev's temporary token was revoked. |
| Issues after the proof | All 23 backfill issues are closed, and no run opened a new one. |

Screenshots are in the vault's `screenshots/P1-F4-S7/`: a record's decision block, the EICAR issue, and MR !17 as `vet-dev` saw it. The screenshot tool gained a `vet-dev` site for this (commit `32ee220`).

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Network | The job calls only enclave hosts, which have no route to the internet. Each host's firewall refuses the DMZ. | A firewall between zones enforces it. The design asks for no network beyond the enclave. |
| Bot token | `vetting-bot` is a Developer on `bundles`. GitLab CE protects branches by role only, so the bot could also push to `drops`. | A branch rule that limits each bot to its own branch. This is not designed yet. |
| Vetting record | A scheduled run's record names the schedule's owner as `started_by`, which is `root`. Plain JSON, unsigned, on a git branch. Promotion (P1-F5-S1) adds the approver. | The owner is a named member of the vetting team. Promotion names the approver in `approval`. The promotion key signs the record in Phase 2. |
| Verdict file | Plain JSON, unsigned, on a git branch. | The promotion key signs the vetting attestation in Phase 2 (`docs/superpowers/history/phase-1-pages/drops-downstream.md`). Phase 1 stays unsigned. |
| Old drops | `VET_FROM` is `20261125` in the lab inventory, so earlier test drops are skipped. | No such cutoff. |
| Job image | `vet-tools` is AlmaLinux 10.3, a stand-in for UBI 10, pinned by digest (`lab/images/vet-tools`). It holds ClamAV 1.4.6, `zstd`, syft, grype, Trivy and `unshare`. | A Red Hat UBI base. |
| Scan worker | `clamscan` runs in the job's own container, which can reach Nexus. The memory cap limits it. | A disposable worker with no network and no route to the signing service (plan decision P.14). |
| Scan memory | A 2,000 MB cap on vet-git01, which has 7 GB of RAM and no swap. The analysis pass uses the same cap, judged on the working set. | A host sized for ClamAV and the analysis tools beside its other services. |
| Analysis network | Each tool runs in a fresh network namespace made by `unshare`, with offline switches too. The job container itself can reach Nexus. | A disposable worker with no network (plan decision P.14). |
| Vulnerability database | The newest `-feed` drop whose grype-db item passed. Its age is shown and recorded. Over 14 days old, every analysed item needs approval (`VULN_DB_OLD`). | The same age rule, with a weekly cadence. |
| Report storage | The page and `secrets.json` in git. The full files as job artifacts for 30 days, with a 2,048 MB limit on vet-git01. | A retention period that matches the customer's audit rule. This is not designed yet. |
| Database age | One `-feed` drop every night. The age is recorded. Over 14 days old sends items to approval. | A weekly cadence. A note says when `daily.cvd` is over 8 days old. |
| Trust anchor | Whoever merges to the catalog's `main` on vet-git01. | A reviewed, signed change. Signed commits are Phase 2. |
| Exceptions file | `root` is the Maintainer of the vetting project and merges changes to `vuln-exceptions.json`. Any admin can merge. | A named security owner is the only Maintainer, and `main` takes no pushes. |
| Issue bot | A project access token, `vetting-issue-bot`, with the Reporter role. The list of issues has no author filter. | The same token pattern, backed up like the other secrets. |

## Limits and open items

- **Follow-ups from the P1-F1-S9 review** are in [#119](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/119). They are a blank exception reason, the end of a raw tar, and a cap on empty tar members. Two more are `Heuristics.*` waivers and a whole-repo exception.
- **Verdicts now drive promotion.** The promote job (P1-F5-S1) reads each record's decision and acts on it ([07](07-promote.md)).
- **Old drops need a resend to carry evidence.** Images and RPMs pass only when the drop carries vendor evidence (#57, proven live on 2026-11-26). Drops from before that stay not-checkable.
- **The admin-token rule for shared playbooks** is [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), in [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70).
- **A drop with no `SHA256SUMS` faults every run.** It never gets a verdict, so a person needs to look at it.
- **An untagged job could get the protected variables.** The shared runner takes untagged jobs. A Maintainer who adds one on a protected branch could reach them there. The intake has the same gap.
- **The `grype-db` archive is a scan limit.** Its unpacked size is over ClamAV's budget, so it is `not-checkable` with `SCAN_LIMIT`. It could not be promoted before either. [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97) tracks it.
- **The scan's peak feeds P1-F0-S7.** The job's cap is 2,000 MB on a 7 GB vet-git01. `clamscan` peaked at 1,381 MB. The job's own memory was about 256 MB on a 117-package drop. It was about 336 MB once the catalog match was added. The sizing story must keep that room.
- **A DMZ memory bug is filed apart.** [#96](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/96) bounds the memory of the `primary.xml` parse in acquire.
- **A false positive needs an exception.** Without one it is `rejected` with `MALWARE_FOUND`, and a person decides what to do. [`catalog/ADDING.md`](../../catalog/ADDING.md), step 7, shows how to add one.
- **An exception covers more than the file that tripped it.** It waives its signature in any file of the product, and it stays for later updates. A real threat that matches the same name would pass. The two reviews, the re-scan and the `waived` list narrow this, but they don't close it.
- **On a whole-repo entry, an exception covers every package in the repo.** Each package of a whole-repo entry matches that one entry, so its exceptions apply to all of them. Keep such a list short, and name only what you reviewed.
- **A raw tar is vetted by its members and caps.** A huge honest tar could hit a cap and be `SCAN_LIMIT` or `SCAN_UNREADABLE`. That is a rejection of a good file, which is safer than a pass of a bad one. Raise the cap if that happens.
- **bzip2 and xz content under a `.tar`, `.tar.gz` or `.tgz` name is `unreadable`.** Only plain and gzip streams are read member by member. A real `.tar.xz` is not read that way: it is scanned whole, as before. A vendor that ships bzip2 or xz under a tar name needs a code change.
- **The scan reads hostile content next to Nexus.** This is the P.14 exception under Key decisions. It stays until P1-F0-S4 or Phase 2.
- **A scan is only as good as its database.** The database can't be proven, because Anchore signs nothing. The page shows the database's feed drop, build date and age.
- **A distro the database doesn't cover is not "no findings".** The page and the record show coverage for each scan. An RPM's distro comes from its `.el<N>` tag and `VET_EL_DISTRO`, which is `almalinux` in the lab.
- **The full SBOMs and scans expire after 30 days.** After that, `VET_AGAIN=<drop>` writes them again. The page, `secrets.json` and the records stay in git. Phase 1 only makes these files. Presenting their results beyond the page is Phase 2 work.
- **The page can be missing.** A page that fails or is too big for the room is `WARN PAGE_FAILED`. The records then have no `page` entry.
- **The secret scan covers images only.** An RPM gets an SBOM and a vulnerability scan.
- **The analysis adds time and disk.** One drop's time and disk cost are in the Measured cost table above. A drop of about 1,000 RPMs was not measured live.
- **A page with big images is heavy.** The image drop's page is 35 MB, with about 32,000 findings in each bootc view. The screenshot browser on the 3.9 GB PXE VM could not open it. Free memory sat at 0 MB for about 15 minutes. [#135](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/135) tracks a lighter page.
- **A verdict with no `scan_db` was not scanned.** It is from before the scan existed, or its drop check failed. Promotion (P1-F5) must not treat it as scanned.
- **A promoted image or OpenShift archive still fails a re-vet with a 404.** Only files are skipped. The vetting account cannot read `approved-docker`, and an archive has no copy in `approved-raw`. Skipping them needs new read access, so it was left out ([#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143)).
- **Drops vetted before the scan are not scanned again.** A verdict means "vetted", and there is no automatic retry. Use `VET_AGAIN=<drop>` by hand.
- **PCRE subsignatures skip files over 100 MB.** This is ClamAV's default (`--pcre-max-filesize`), and it is a known gap. A larger file is still scanned by the other signature types. Raising the limit needs about the whole file in memory (2.4 GB for a 1.5 GB file). That is more than the 2,000 MB cap allows.
- **A file over 2 GiB minus 1 byte** is `not-checkable` with `SCAN_LIMIT`, because ClamAV 1.4.6 can't scan it. It is never `passed`.
- **Scan limits.** An OpenShift scan has a 2-hour limit (`SCAN_SECONDS` in `check_ocp.py`), inside the job's 3-hour timeout. A huge honest archive could be rejected. The fix is to raise the limit and resend.
- **Disk.** The OpenShift check needs free space of 1.1 times the archives' size (`SPACE_FACTOR` in `check_ocp.py`). Less is a fault, and the next run tries again.
- **GitLab repository metadata** can now have a pinned repo key ([#58](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/58), built in #82). The vetting job checks `repomd.xml` against it. The catalog entry for `gitlab-runner-rpm` doesn't pin it yet. So that repo's `repomd.xml` stays `not-checkable UNPINNED_REPO_KEY` until a catalog change adds the pin. Promotion needs it first.
- **OpenShift images that no pin reaches are counted, not rejected.** The catalog match rejects an extra operator package. It can't reject unreached images until something walks from each pinned bundle to its images. That is [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95). An OpenShift `passed` stays weaker than an image `passed`.
- **The extra-package rule is proven on one archive.** `EXTRA_PACKAGES_REJECT` in `check_ocp.py` passed the real `177-ocp` drop. A later oc-mirror could add packages of its own. If it does, turn the rule off and file an issue.
- **The whole-repo rule is dormant.** No active catalog entry uses `whole_repo` now. Its one live proof (P1-F2-S9, 2026-11-28) vetted 1,125 files in 23 minutes, with every check passed.
- **The catalog wait can hold a drop for a week.** A closed, unmerged import MR delays drops that touch the changed products until the cap. The `WAIT` line names the catalog drop.
- **The vetting record is proven on the lab, and only there.** It ran on eight real drops and made 165 records. The promote job (P1-F5-S1) reads each record ([07](07-promote.md)).
- **Records are unsigned.** Nothing proves a record is unaltered except git history. Any Developer on `bundles` can push to `vetting`. History keeps every change, because force-push is off. Phase 2 signs records with a detached signature.
- **`started_by` is not an approval.** For the hourly schedule it names the schedule's owner. The promote job adds the approver, or the policy, in the record's `approval` block ([07](07-promote.md)).
- **The record is not stored beside the file yet.** The vetting job writes it to the `vetting` branch. Promotion stores a copy beside the file in the approved store.
- **No records before this change.** Drops vetted earlier have none. Use `VET_AGAIN=<drop>`.
- **The `vetting` branch grows.** Each run clones it, and every record is checked out. If the clone gets slow, a sparse checkout can help. The job lists a drop's old records from git's index. So it removes them even when they are not checked out. Any sparse checkout should still include the drop's record folders, so the clone shows what the job sees.
- **The schema must reach vet-git01 first.** It travels inward with the catalog import. Without it, every run stops with `ERROR CATALOG`.
- **Promotion reads the decision.** The promote job (P1-F5-S1) moves `auto` items at once and waits for a click on `approval` items ([07](07-promote.md)).
- **The schema text for `decision` is out of date.** It still says "Reserved". Fix it in the next schema story.
- **A merged exception covers a finding in every item.** It matches on `id` and `package` alone. Keep the list short and the dates near.
- **An exceptions-file problem stops all `auto` for analysed items.** That is meant, but it surprises people. The `WARN EXCEPTIONS` line names the line to fix.
- **In the lab, `root` can merge an exception.** Production needs a named security owner as the only Maintainer.
- **The grype-db feed item needs approval every week.** It is always `not-checkable`, so it gets `NOT_CHECKABLE`.
- **The issue bot's list has no author filter.** A Reporter could forge a key line to hide one issue. The verdict still blocks the item.
- **The bot's token expires in 364 days.** `vetting_job.yml` makes a new one when GitLab refuses it.
- **Promotion is built** (P1-F5-S1, [07](07-promote.md)). It moves `auto` files out of quarantine, and `approval` files after a person approves. It never moves a `blocked` one.
- **Keyless signatures can't be checked offline yet.** Many open-source projects sign keyless with Sigstore, as syft and grype do. Checking one needs a trust root and transparency-log data inside the enclave. Until then the job checks those projects by hash. Phase 2's trust work fits this.
- **A pin's source is not recorded.** A suggestion, not yet adopted, is that the reviewer notes in the entry's `notes` where each pin came from. It is one line, and it makes the trust behind each hash visible.

## Where the code is

| What | Path at `main` |
|---|---|
| The job | `lab/seed/vetting/bin/vet_drops.py`, `lab/seed/vetting/bin/checks.py`, `lab/seed/vetting/bin/verdict.py`, `lab/seed/vetting/bin/drop_map.py` |
| Checks by kind | `lab/seed/vetting/bin/check_raw.py`, `lab/seed/vetting/bin/check_rpm.py`, `lab/seed/vetting/bin/check_oci.py`, `lab/seed/vetting/bin/check_ocp.py`, `lab/seed/vetting/bin/evidence.py` |
| The catalog match | `lab/seed/vetting/bin/match.py`, `lab/seed/vetting/bin/primary.py`, and the match step in each `check_*.py` and `checks.py` |
| The vetting record | `lab/seed/vetting/bin/records.py`, `catalog/schema/vetting-record.schema.json`, and the write step in `lab/seed/vetting/bin/vet_drops.py` and `lab/seed/vetting/bin/gitrepo.py` |
| The malware scan | `lab/seed/vetting/bin/scan.py`, `lab/seed/vetting/bin/stage.py`, `lab/seed/vetting/bin/clamscan.py`, `lab/seed/vetting/bin/scan_db.py` |
| Raw tar members and scan exceptions | `exceptions_for` and `item_check` in `scan.py`, `_raw_tar_members` in `stage.py`, `scan_all` in `clamscan.py`, `waived` in `verdict.py` and `catalog/schema/vetting-record.schema.json` |
| The SBOM and scan pass | `lab/seed/vetting/bin/analyse.py`, `lab/seed/vetting/bin/sbom.py`, `lab/seed/vetting/bin/vuln_db.py`, `lab/seed/vetting/bin/reports.py`, `lab/seed/vetting/bin/wd2l/sbom_report.py`, `lab/seed/vetting/bin/wd2l/vuln_gate.py`, and the `analysis` and `reports` fields in `lab/seed/vetting/bin/records.py` and `catalog/schema/vetting-record.schema.json` |
| The promotion decision | `lab/seed/vetting/bin/policy.py`, `lab/seed/vetting/vuln-exceptions.json`, `lab/seed/vetting/tests/test_exceptions_file.py`, and `decide_items` in `lab/seed/vetting/bin/vet_drops.py` |
| The issue bot | `lab/seed/vetting/bin/issues.py`, and `issue_lines` in `lab/seed/vetting/bin/vet_drops.py` |
| Scanner pins | `catalog/entries/syft.yaml`, `catalog/entries/grype.yaml`, `catalog/entries/trivy.yaml` |
| Tools and I/O | `lab/seed/vetting/bin/tools.py`, `lab/seed/vetting/bin/nexus.py`, `lab/seed/vetting/bin/gitrepo.py`, `lab/seed/vetting/bin/catalog.py`, `lab/seed/vetting/bin/registry.py` |
| Pipeline, tests, guide | `lab/seed/vetting/.gitlab-ci.yml`, `lab/seed/vetting/tests/`, `lab/seed/vetting/README.md` |
| Setup | `lab/playbooks/vetting_job.yml`, `lab/playbooks/gitlab_checks.yml`, `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/group_vars/nexus_servers.yml` |
| Checks and negative-test helper | `lab/playbooks/vetting_checks.yml` (tags `tonight`, `malware`, `records` and `waiver`), `lab/playbooks/tasks/vetting_records_tree.yml`, `lab/playbooks/files/make_vet_test_drop.py`, `lab/playbooks/files/waiver_check.py` |
| Job image | `lab/images/vet-tools` |

See also: [README.md](README.md) (overview), [01-control-plane.md](01-control-plane.md), [02-dmz-acquire.md](02-dmz-acquire.md), [03-crossing-1-and-intake.md](03-crossing-1-and-intake.md), [05-lab-and-operations.md](05-lab-and-operations.md).
