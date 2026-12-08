# Error codes and what to do

This page lists the codes the supply chain prints, one table for each stage. Use it when a job log, verdict, record or import result shows a code you do not know. Operators and reviewers need it most.

Every code here appears in the code for its stage. Each stage's README also explains its own codes. This page adds the codes those READMEs leave out. Some "what to do" steps are not in a README. Those are a plain reading of what the code checks.

A code is a short upper-case name such as `HASH_MISMATCH`. The same name can appear in more than one stage, and each stage's table says what it means there.

```mermaid
flowchart LR
  ACQ["Acquire<br/>acquire01, DMZ"] -->|"ERROR codes"| C1["Acquire, drop and ledger codes"]
  ACQ ==>|"drop sealed"| INT["Intake<br/>vet-store01"]
  INT -->|"reject reasons, REFUSED_*, ERROR"| C2["Intake codes"]
  INT ==>|"loaded drop"| VET["Vetting<br/>vet-git01"]
  VET -->|"verdict, analysis, decision, ERROR"| C3["Vetting codes"]
  VET ==>|"approved"| PRO["Promotion<br/>vet-git01"]
  PRO -->|"log codes, item and run faults"| C4["Promotion codes"]
  PRO ==>|"approved store"| BLD["Bundle build<br/>vet-git01"]
  BLD -->|"BuildError, lock, archive, media codes"| C5["Bundle build codes"]
  BLD ==>|"media m2"| IMP["Import<br/>tgta-import01"]
  IMP -->|"result code"| C6["Import codes"]
```

Thick arrows are the path of the content. Thin arrows show which codes each stage prints.

## Acquire

The [acquire](glossary.md#drop) jobs run on acquire01 in the [DMZ](glossary.md#acronyms). They fetch what the [catalog](glossary.md#catalog) lists and check it against the catalog's pins. A failure prints `ERROR <CODE> <text>`. A failed fetch fails that image or entry with a coded line, and no half-evidence is written.

Do not loosen a pin to make a failure go away. A pin that no longer matches the vendor needs a reviewed catalog change. The runbook [Move a product to a new version](../04-runbooks/move-a-product-to-a-new-version.md) shows how.

### Pins, keys and signatures

| Code | What it means | What to do |
|---|---|---|
| `KEY_FINGERPRINT_MISMATCH` | The key file does not hold exactly one primary key, or that key is not the catalog's pin. | Check the key URL and the pinned fingerprint in the catalog entry. Fix the entry by a reviewed merge request. |
| `KEY_HASH_MISMATCH` | An image's signing key does not hash to the pinned `cosign_key_sha256`. | Same as above. Do not accept a changed key without review. |
| `METADATA_KEY_MISMATCH` | The repository metadata key does not match the catalog's `metadata_gpg_fingerprint`. | Check the pin against the vendor's published key. |
| `SIGNATURE_INVALID` | A signature failed, signs the wrong thing, or was made by a key that is not the pin. | Treat it as a possible bad source. Check the pin, then ask the vendor before you retry. |
| `METADATA_SIGNATURE_INVALID` | The signature on `repomd.xml` failed. | Same as `SIGNATURE_INVALID`. Check the repository and the metadata key. |
| `METADATA_SIGNATURE_REQUIRED` | The catalog pins a metadata key, but the repository publishes no valid `repomd.xml.asc`. | Fix the source, or remove the metadata pin by a reviewed change if the vendor does not sign. |
| `METADATA_DIGEST_MISMATCH` | A metadata file does not hash to what `repomd.xml` says, or is larger than allowed. | Retry once. If it repeats, the mirror is inconsistent, so tell the catalog owner. |
| `CHECKSUMS_MISMATCH` | The checksums file has no line, or more than one line, for the file. It may also disagree with the catalog pin or with its signature. | Check the entry's file name and pin. Compare with the vendor's checksums file. |
| `DIGEST_MISMATCH` | Bytes hash to something other than the pin, the listing or the metadata. It also means a file changed before its record was written, so its bytes no longer match the SHA-256 or an extra digest. | Do not retry blindly. The file may have changed. Compare with the vendor, then update the pin by a reviewed change. |
| `DIGEST_UNSUPPORTED` | The `--digest-policy` file names an algorithm or value the job does not know. Only `sha384` and `sha512` are allowed. A YAML syntax error stops the job with a plain error, not this code. `validate_catalog.py` catches it at MR time. | Fix `catalog/digests.yaml` by a reviewed catalog change. |
| `NOT_DIGEST_PINNED` | An image reference is not in the form `registry/repo[:tag]@sha256:<64 hex>`. | Pin the image by digest in the catalog. |
| `EVIDENCE_FAILED` | The signature evidence could not be fetched, or is larger than the size cap. | Check the registry and the entry. Run again. |

### Repository metadata and packages

| Code | What it means | What to do |
|---|---|---|
| `METADATA_INVALID` | `repomd.xml`, `primary.xml` or `updateinfo` is not usable. A package record may be incomplete, or two files share a name. | Check the repository. Tell the catalog owner if it repeats. |
| `CHECKSUM_TYPE_UNSUPPORTED` | The repository uses a checksum type other than sha256. | The job checks only sha256. Choose another source, or raise it with the owner. |
| `DECOMPRESS_UNSUPPORTED` | A metadata file is zstd and the acquire image cannot read it. | Rebuild the acquire image with zstd support. |
| `NEVRA_UNSUPPORTED` | A package's name, version, release or architecture cannot be recorded. The schema takes `x86_64`, `noarch`, `aarch64` and `src`. | Leave that package out of the entry. |
| `NEVRA_MISMATCH` | The package's own header says a different version than the pin. | Check the pin. The repository may have replaced the build. |
| `PACKAGE_NOT_IN_REPO` | A pinned package is not listed in `primary.xml`. | Check the pin. The vendor may have removed that build. |
| `SIZE_MISMATCH` | A file or blob has a different size than its metadata says. | Retry once. If it repeats, treat it like `DIGEST_MISMATCH`. |
| `DOWNLOAD_FAILED` | A package did not download or arrived short after the retries. | Check the network from acquire01. Run the job again. |
| `UNEXPECTED_FILE` | The download left a file that no pinned package names. | Look at the job's work folder. Do not send the drop. |
| `FILE_MISSING` | A tool did not leave a file it should have made. | Read the message for the file name. Run again. |
| `FETCH_FAILED` | A fetch failed. Only `https://` is fetched, and each fetch has a size cap. | Check the URL and the size. Run again. |
| `UPDATEINFO_MISSING` | The repository's `updateinfo` is missing for a pinned advisory. | Check the advisory name in the entry. |
| `ADVISORY_NOT_FOUND` | A pinned advisory is not in the repository's `updateinfo`. | Check the advisory name. |
| `ADVISORY_FIX_NOT_CARRIED` | None of the advisory's packages is among the pinned packages. | Pin the packages that fix the advisory. |
| `ADVISORY_PAIR_INCOMPLETE` | No older build of the same name and architecture is pinned beside the fix. | Pin the older build too, so the fix can be shown. |

### Images and OpenShift archives

| Code | What it means | What to do |
|---|---|---|
| `MANIFEST_INVALID` | An image manifest is not a JSON object. | Check the source image. |
| `BLOB_MISSING` | A blob or `index.json` named by the manifest is not in the stored image. | Run again. If it repeats, check the registry. |
| `PLATFORM_NOT_IN_INDEX` | The platform the entry wants is not in the pinned image index. | Check `platforms` and the pin. |
| `PLATFORM_AMBIGUOUS` | More than one image in the index matches the platform. | Pin a single image. |
| `COPY_FAILED` | The image copy did not finish. | Check the registry and disk space. Run again. |
| `MIRROR_FAILED` | `oc-mirror` exited with an error, or is not installed. | Read the tail of the output in the message. Run again. |
| `NO_ARCHIVE` | `oc-mirror` wrote no `mirror_*.tar`. | Read the job log. Run again. |
| `NO_IMAGES_IN_ARCHIVE` | An archive or its `mapping.txt` holds no images, or cannot be read. | Run again. Check the catalog entry's operators. |
| `UNMAPPED_REPO` | A repository is in the archive but not in `mapping.txt`. | Run again. If it repeats, raise it with the owner. |
| `AMBIGUOUS_REPO` | One repository is mapped to two registries. | Same as above. |
| `PACKAGE_MISSING` | An operator package or its bundle image is not in the archive. | Check the operator name, channel and version in the entry. |
| `IMAGE_MISSING` | Images that `mapping.txt` lists are not in the archive. | Run again. |
| `VERSION_MISMATCH` | The `oc-mirror` in the job image is not the version the entry pins. | Rebuild the acquire image, or change the pin by a reviewed change. |
| `RELEASE_NOT_SUPPORTED` | An entry with a release and no operators is not mirrored by this job. | Add operators, or leave the entry out. |

### Entries, tools and feeds

| Code | What it means | What to do |
|---|---|---|
| `BAD_ENTRY` | The catalog entry is malformed for this job. Examples are a product id that is not a catalog id, a bad URL, or two signature settings that conflict. | Fix the entry. Run the catalog checker first. |
| `METHOD_NOT_SUPPORTED` | The entry's verification method or its settings are not ones this job can use. | Fix the entry. |
| `TOOL_MISSING` | A tool the job needs, such as `cosign`, `cvd` or `sigtool`, is missing or prints no version. | Rebuild the acquire image. |
| `LISTING_INVALID` | A vendor listing for a feed is not valid. | Check the feed URL. Tell the catalog owner. |
| `FEED_NOT_SUPPORTED` | The entry names a feed this job does not know. | Use a supported feed, or ask for support. |
| `DUPLICATE_RECORD` | Two records have the same name. Nothing from that entry is kept. | Fix the entry so file names differ. |
| `RECORD_INVALID` | The acquisition record fails its schema. | This is a bug in the job. Open an issue with the log. |
| `INTERNAL` | The job hit an unexpected error on one file. The message names the type. | Open an issue with the log. |
| `NO_ENTRIES` | No entry of this kind is in the catalog, or none matches `--only`. | Check the entry id and ecosystem. |
| `NO_IMAGES` | No image entry has an image listed. | Same as above. |

### Catalog acquire

| Code | What it means | What to do |
|---|---|---|
| `SHALLOW_CLONE` | The clone is shallow. The enclave's ancestry check needs full history. | Make the job clone the full history. |
| `BAD_BUNDLE` | The catalog bundle holds heads other than the one expected. | Rebuild the bundle from a clean clone. |
| `NO_CATALOG` | The commit has no `catalog/` folder, or it is not a tree. | Check the commit. |
| `BAD_SOURCE_URL` | The source URL is not `https://<host>/<project>.git`, or holds a credential. | Fix the setting. |
| `COMMIT_MISMATCH` | `--catalog-commit` is not 40 hex digits, or is neither `HEAD` nor `main`. | Pass the commit that `main` points to. |
| `GIT_FAILED` | A `git` command failed or is not installed. | Read the message. The credential is hidden in it. |

### Drop (sealing a drop)

These come from `drop.py`. They stop the drop before it is sealed.

| Code | What it means | What to do |
|---|---|---|
| `BAD_ECO` | The ecosystem is not one of the known four. | Fix the pipeline setting. |
| `NO_PIPELINE` | `CI_PIPELINE_IID` or `CI_PIPELINE_CREATED_AT` is missing. | Run it as a GitLab job. |
| `BAD_PATH` | A drop id or file name is not an allowed name, or sits too deep. | Fix the name. |
| `NAME_TOO_LONG` | A name is longer than the limit. | Shorten the name. |
| `OUTSIDE_PART` | A file is not under the folders this part may use. | Check which job made the file. |
| `BAD_RECORD` | A record is not valid JSON, not an object, or has a bad `content` list. | This is a bug in the job. Open an issue. |
| `NO_DROP_PATH` | A record has no `drop_path`. | Same as above. |
| `DROP_PATH_MISSING` | A record's `drop_path` is not in the drop. | Same as above. |
| `IMAGE_INCOMPLETE` | An image folder lacks a blob its manifest names. | Run the image acquire again. |
| `UNCOVERED_FILE` | A file in the drop belongs to no record. | Run again. |
| `DOUBLY_COVERED_FILE` | A file belongs to more than one record. | Run again. |
| `EVIDENCE_MISMATCH` | An evidence file does not match its record. The role, product, digest or size may differ. | Run the acquire again. |
| `ARCHIVES_MISSING` | An OpenShift record has no usable `archives` list. | Run the OpenShift acquire again. |
| `ARCHIVE_MISSING` | The record names an archive that is not in the drop. | Same as above. |
| `ARCHIVE_UNLISTED` | An archive is in the drop but the record does not name it. | Same as above. |
| `ARCHIVE_MISMATCH` | An archive differs from the record's hash or size. | Same as above. |
| `BAD_BUDGET` | `DROP_BUDGET_GIB` is not a number above zero. | Fix the setting. |
| `BAD_CATALOG` | `candidates.yaml` is not valid YAML, or has no numeric `budget_gib`. | Fix the file. |
| `OVER_BUDGET` | The drop is larger than the budget in GiB. | Send fewer products in one drop, or raise the budget by a reviewed change. |
| `BAD_LIST` | A part list cannot be read, or is not a part list. | Run the part step again. |
| `LIST_MISMATCH` | A file's size differs from the part list. | Run again. |
| `DROP_MISMATCH` | The list is for a different drop than this pipeline's. | Use the list from the same pipeline. |
| `RECORD_MISMATCH` | A file is not in the records artifacts, or differs from the record its part listed. | Run again. |
| `BAD_OUT` | `--out` is not a file named `SHA256SUMS`. | Fix the call. |
| `NO_INTAKE` | The intake address setting is missing. | Fix the pipeline variables. |
| `PUSH_FAILED` | An upload failed, or the intake did not answer 201. | Check the gateway on vet-store01. Run again. |
| `DROP_FAILED` | The drop folder already exists, or could not be written. | Read the message. Run again. |
| `IO_ERROR` | A file could not be read or written. | Check disk space and permissions on acquire01. |

### Ledger (what was already sent)

These come from `ledger.py`. The ledger is the `sent` branch that stops the job from sending a pin twice.

| Code | What it means | What to do |
|---|---|---|
| `LEDGER_INVALID` | A file in the ledger is not a valid drop record. | Open an issue. Do not edit the branch by hand. |
| `BAD_SENT` | The `sent` map is not an object of text keys and drop names. | Same as above. |
| `BAD_COMMIT` | `--catalog-commit` is not 40 lowercase hex digits. | Fix the call. |
| `BAD_PART` | The part needs a text drop and an ecosystem. | Fix the call. |
| `BAD_PINS` | The pins file has the wrong shape, or is for another ecosystem. | Fix the file. |
| `NO_SETTING` | A required setting, such as the pipeline number, is not set. | Fix the pipeline variables. |
| `RESEND_UNKNOWN` | `RESEND` names an entry the catalog does not have. | Use a real entry id, `all`, or `dmz-catalog`. |

Two lines are not errors. `NOTHING NEW <eco>` ends a job that has nothing to send. `SKIP` marks a package that was sent before.

## Intake

The [intake](glossary.md#intake) job runs on vet-git01. It checks each sealed [drop](glossary.md#drop) in [quarantine](glossary.md#quarantine) against its `SHA256SUMS`. A drop it rejects is a verdict, not a fault, and the ledger record holds the reason code. A rejected drop means tampering, a swapped transfer or an acquire bug. A person must look at the bytes.

### Reject reasons

| Code | What it means | What to do |
|---|---|---|
| `BAD_SUMS_LINE` | A line of `SHA256SUMS` is malformed. | Read the record. Ask the DMZ to send the drop again. |
| `EMPTY_SUMS` | `SHA256SUMS` lists nothing. | Same as above. |
| `DUPLICATE_LISTED` | `SHA256SUMS` lists a path twice. | Same as above. |
| `BAD_PATH` | A path is not allowed, or is a file and a folder at once. | Same as above. |
| `DUPLICATE_ASSET` | The store holds the same file twice. | Look at the bytes in quarantine before they expire. |
| `MISSING_FILE` | A listed file is not in the store. | Ask the DMZ to send again. |
| `HASH_MISMATCH` | A file's hash differs from `SHA256SUMS`. A tampered record gets this code before any digest check. | Inspect the bytes. This may be tampering. |
| `DIGEST_UNSUPPORTED` | A record's `digests` value is not valid. The name may be unknown, or the value may be the wrong length or not lower-case hex. | Ask the DMZ to send the drop again. This may be a bug in acquire. |
| `DIGEST_MISMATCH` | A file does not hash to an extra digest in its record. A record may also carry digests for a path that `SHA256SUMS` does not list. | Inspect the bytes. This may be tampering. |
| `UNLISTED_FILE` | The store holds a file that `SHA256SUMS` does not list. | Same as above. |
| `ARRIVED_AFTER_SEAL` | A file arrived after `SHA256SUMS`. | Same as above. |
| `WRONG_SOURCE` | An upload came from an address not in `INTAKE_SOURCES`. | Find who sent it. This may be tampering. |
| `UNLOGGED_UPLOAD` | A file has no accepted upload in the gateway log. | Check the `intake-logger`. Look at the bytes. |
| `NO_GATEWAY_LOG` | The seal is old and the log never showed its upload. | Same as above. |
| `CHANGED_DURING_CHECK` | The drop changed while the job read it. | Look at who wrote to it. Ask for a new drop. |
| `BAD_LAYOUT` | The records do not cover the content one to one. | A bug in the acquire pipeline. Open an issue. |
| `NO_DROP_PATH` | A record has no `drop_path`. | Same as above. |
| `DROP_PATH_MISSING` | A record's `drop_path` is not in the drop. | Same as above. |
| `UNCOVERED_FILE` | A content file belongs to no record. | Same as above. |
| `DOUBLY_COVERED_FILE` | A content file belongs to more than one record. | Same as above. |
| `EVIDENCE_MISMATCH` | An evidence file does not match its evidence record. | Same as above. |
| `EVIDENCE_TOO_LARGE` | An evidence file is over the size limit. | Same as above. |
| `ARCHIVES_MISSING` | An OpenShift record has no usable archives list. | Same as above. |
| `ARCHIVE_MISSING` | A named archive is not in the drop. | Same as above. |
| `ARCHIVE_UNLISTED` | An archive is in the drop but not named. | Same as above. |
| `ARCHIVE_MISMATCH` | An archive differs from its record's hash or size. | Same as above. |
| `IMAGE_INCOMPLETE` | An image folder lacks a layout file or a blob its manifests name. | Same as above. Nothing was loaded. |
| `BAD_IMAGE_RECORD` | An image record has no usable `product_id`. | Same as above. |
| `IMAGE_PUSH_MISMATCH` | The pushed manifest's digest differs from the drop's. | Same as above. |

A rejected drop stays for `INTAKE_REJECTED_DAYS` days, which is 7 by default. An unsealed drop is swept after `INTAKE_UNSEALED_HOURS`, which is 24 by default.

### Catalog import refusals

The `catalog-import` job brings a changed catalog into the vetting enclave. It prints a status: `mr-opened`, `no-change`, `refused` or `superseded`. A refusal exits 2. After any refusal, the DMZ must send the catalog again with `RESEND=dmz-catalog`.

| Code | What it means | What to do |
|---|---|---|
| `REFUSED_NOT_DESCENDANT` | The new catalog does not descend from the one already imported. | Ask the DMZ to resend from the right history. |
| `REFUSED_BAD_BASELINE` | The baseline the drop names is not the enclave's. | Same as above. |
| `REFUSED_HASH` | A file's hash differs from the drop's list. | Same as above. |
| `REFUSED_BAD_BUNDLE` | The git bundle is not usable. | Same as above. |
| `REFUSED_BUNDLE_HEAD` | The bundle's head is not the commit the record names. | Same as above. |
| `REFUSED_NO_CATALOG` | The commit has no `catalog/` folder. | Same as above. |
| `REFUSED_BAD_DROP` | The drop is malformed. | Same as above. |
| `REFUSED_BAD_RECORD` | The catalog record is malformed. | Same as above. |

### Job faults

A fault prints `ERROR <CODE> <name> <text>`, then `SUMMARY stopped, no record written`. The job exits 1. The next run tries again.

| Code | What it means | What to do |
|---|---|---|
| `NEXUS` | The store did not answer or refused. | Check Nexus and `caddy-nexus` on vet-store01. |
| `GITLAB` | A GitLab call failed (catalog import). | Check vet-git01. |
| `GIT` | A `git` call failed (catalog import). | Read the message. |
| `IO` | A file could not be read or written. | Check disk space. |
| `LEDGER` | The ledger could not be read or written. | Check the `drops` branch of `supply-chain/bundles`. |
| `NO_SPACE` | Not enough free disk. | Free disk space, then run again. |
| `BAD_CONFIG` | A setting is wrong or missing, such as `INTAKE_SOURCES`. Nothing is read or written. | Fix the setting. |
| `NO_LOG_YET` | A warning, not a fault. A drop was sealed over an hour ago and the gateway log shows nothing. | The logger may be down. Check `intake-logger`. |

## Vetting

The vetting job checks each loaded [drop](glossary.md#drop) and writes a [verdict](glossary.md#verdict) for each file: `passed`, `rejected` or `not-checkable`. A `rejected` verdict beats `not-checkable`, which beats `passed`. Each verdict carries a code. The runbook [Read a vetting verdict](../04-runbooks/read-a-vetting-verdict.md) shows where to find it.

### Not checkable

The job could not decide. The item needs a person, and the catalog or the drop may need a fix.

| Code | What it means | What to do |
|---|---|---|
| `SUPPORTING_FILE` | A checksum or similar file. The product file's hash pin is the check. | Nothing. This is normal. |
| `NO_OFFLINE_CHECK` | The catalog pins no hash, the vendor signs nothing, or a keyless signature needs the vendor's log. | Add a pin to the catalog entry. |
| `METHOD_NOT_SUPPORTED` | No check exists yet for this ecosystem and method. | Use a supported method, or approve by hand. |
| `NO_PIN` | The catalog entry pins no key. | Add the key pin. |
| `NO_EVIDENCE` | The drop has no copy of the vendor's key, signature or index manifest. | Acquire the product again. |
| `NO_REGISTRY` | No registry reader was set up. | This should not happen. Open an issue. |
| `UNTRUSTED_HEADER` | The package signature did not pass, so its header was not read. | Look at the signature result for that file. |
| `NO_PRIMARY` | A whole-repo package has no single verified `primary.xml`, or the file broke a limit. | Check the repository drop. |
| `DECOMPRESS_UNSUPPORTED` | A `primary.xml` is zstd and nothing in the job can read it. | Rebuild the job image with zstd. |
| `BAD_ENTRY` | An RPM entry has neither `source.packages` nor `whole_repo`, or both. The catalog is at fault. | Fix the catalog entry. |
| `NO_LISTING` | A feed file has no single vendor listing beside it. | Acquire the feed again. |
| `NO_REPOMD` | The repository metadata has no `repomd.xml`. | Acquire again. |
| `MULTIPLE_REPOMD` | There is more than one `repomd.xml`. | Same as above. |
| `NO_VENDOR_SIGNATURE` | There is no `repomd.xml.asc`. | Same as above. |
| `UNPINNED_REPO_KEY` | The metadata is signed by a key the catalog does not pin. | Pin the key by a reviewed change. |
| `SCAN_LIMIT` | A size, count, recursion or time limit stopped the malware scan. | A person must decide. |
| `SCAN_UNREADABLE` | An archive is encrypted or could not be unpacked. | Same as above. |
| `SCAN_CRASHED` | ClamAV crashed, or gave no answer in 30 minutes on one file. | Same as above. |
| `NOT_SCANNED` | Nothing in the item could be scanned. | Same as above. |
| `NO_CHECK` | The fallback when no check passed and no other code applies. It is in the code and not in the README. | Read the check results for the item. |

### Rejected

The bytes or the record contradict the catalog. The item is blocked.

| Code | What it means | What to do |
|---|---|---|
| `HASH_MISMATCH` | A raw file does not hash to the catalog's pin. | Do not approve. Compare with the vendor. |
| `NOT_LISTED` | A ClamAV database that the entry does not list. | Same as above. |
| `SIGNATURE_INVALID` | A signature failed, or its key is expired or revoked. | Same as above. |
| `CORRUPT_CVD` | The file cannot be read as a ClamAV database. | Acquire again. |
| `CORRUPT_RPM` | The file cannot be read as an RPM. | Acquire again. |
| `KEY_MISMATCH` | The key file is not the key the catalog pins. | Check the pin. |
| `REPODATA_MISMATCH` | The repository metadata does not match its signed `repomd.xml`. | Acquire again. |
| `STORED_DIGEST_MISMATCH` | The registry's manifest does not hash to the digest the drop lists. | Acquire again. |
| `NOT_IN_CATALOG` | The catalog does not name this item. | Add it by a reviewed change, or drop it. |
| `WRONG_ECOSYSTEM` | The record's ecosystem is not the catalog entry's. | Check the entry. |
| `RECORD_MISMATCH` | The record's `nevra` is not the one in the package's signed header. | Do not approve. Acquire again. |
| `NOT_PINNED` | The vendor's index manifest is not a pin in the catalog. | Check the pin. |
| `PLATFORM_MISMATCH` | The stored platforms do not match the pinned index. | Check the pin. |
| `ARCHIVE_UNREADABLE` | An OpenShift archive cannot be read, or the scan ran past its time limit. | Acquire again. |
| `BLOB_MISMATCH` | An OpenShift archive's blobs do not match what the entry asks for. | Same as above. |
| `MANIFEST_MISSING` | A manifest the entry asks for is not in the archive. | Same as above. |
| `IMAGE_MISSING` | An image the entry asks for is not in the archive. | Same as above. |
| `PACKAGE_MISSING` | An operator package the entry asks for is not in the archive. | Same as above. |
| `MALWARE_FOUND` | ClamAV found a signature. The detail names the signature and the file. | Do not approve. Tell the owner. |

### Drop checks

The job checks the drop against the intake's map before it reads any file.

| Code | What it means | What to do |
|---|---|---|
| `MAP_CHANGED` | A file differs from `SHA256SUMS` or the ledger. An extra digest that does not match, or a `digests` value the job cannot use, also gives this code, when the file is fetched. The log line names the algorithm when one is known. | Look at the drop. Ask for a new one. |
| `BAD_MAP` | A map file is malformed or missing, or a `content/` file is in no item. | This is a bug in intake or acquire. Open an issue. |

### Analysis

The analysis step builds an SBOM, scans for vulnerabilities and scans for secrets. These codes mark a step that did not finish.

| Code | What it means | What to do |
|---|---|---|
| `SBOM_FAILED` | `syft` failed, timed out, or wrote a bad file. | Run `VET_AGAIN` for the drop. |
| `VULN_SCAN_FAILED` | `grype` failed, or exited 0 with no `matches` list. It is never read as "no findings". | Same as above. |
| `SECRET_SCAN_FAILED` | Trivy failed or printed no report. | Same as above. |
| `STAGE_FAILED` | The bytes could not be put in place for the tools, or the item names no product. | Read the detail. |
| `NOT_ANALYSED` | Skipped. The item is not an image or an RPM. | Nothing. This is normal. |
| `REJECTED` | Skipped. The item was rejected. | Nothing. |

### Decision reasons

A decision is `auto`, `approval` or `blocked`. Every rule that applies adds a reason. An item with no reason is `auto`. The runbook [Approve and promote content](../04-runbooks/approve-and-promote-content.md) covers the approval step.

| Code | What it means | What to do |
|---|---|---|
| `REJECTED` | The verdict is `rejected`. The result is `blocked`. | Fix the cause and acquire again. |
| `NOT_CHECKABLE` | The verdict is not `passed`. The result is `approval`. | A person reviews and approves, or fixes the catalog. |
| `ANALYSIS_FAILED` | The SBOM and scan pass failed or has no result. | Same as above. |
| `NOT_ANALYSED` | An OpenShift archive, which is not analysed. Raw and feed files give it too, when policy asks for approval. | Review, then approve. |
| `CRITICAL` | A critical finding with a fix exists. | Review, then approve with a reason, or move to a fixed build. |
| `HIGH_FIXABLE` | A high finding with a fix exists. | Same as above. |
| `SECRET` | A secret was found in an image. | Review. Do not approve a real secret. |
| `OS_NOT_COVERED` | The vulnerability database does not cover the distro, or none was found. | Review, then approve. |
| `EXCEPTIONS_PROBLEM` | A problem in `vuln-exceptions.json`. | Fix the file. Every analysed item waits until then. |
| `VULN_DB_OLD` | The vulnerability database is over 14 days old. | Refresh the database. |

### Run faults and warnings

A fault prints `ERROR <CODE> <drop> <text>`. No verdict is written, and the next run tries the drop again. The job exits 1 at the end.

| Code | What it means | What to do |
|---|---|---|
| `NEXUS` | The store failed. | Check vet-store01. |
| `TOOL` | A tool will not run. At the start of a run it stops the run. | Check the job image. |
| `NO_SPACE` | Not enough free disk. | Free disk space. |
| `IO` | A file could not be read or written. | Check disk space. |
| `BUG` | The job met input it did not expect. The line shows the exception type only. | A person must look. Open an issue. |
| `NO_SCAN_DB` | No vetted ClamAV database could be used. | Refresh the database. |
| `NO_VULN_DB` | No vetted vulnerability database could be used for a drop with images or RPMs. | Refresh the database. |
| `NO_MEMORY` | Too little free memory to run the scan, or the kernel killed the run. | Wait out the [quiet window](glossary.md#quiet-window), then run again. |
| `NO_SUMS` | A loaded drop has no `SHA256SUMS` in quarantine. It faults every run. | A person must look. |
| `LEDGER` | The ledger could not be read or written. | Check the `drops` branch. |
| `CATALOG` | The catalog cannot be read, or its record schema is missing. It stops the run. | Check the catalog project. |
| `BAD_CONFIG` | A required variable is missing or wrong, such as `VET_TOOLS_IMAGE` or `VET_SCAN_MIN_MB`. | Fix the variable. |

The log also has `WARN` lines for `EXCEPTIONS`, `ISSUE`, `ANALYSIS_FAILED`, `PAGE_FAILED`, `CATALOG_WAIT_OVER` and `CATALOG_WAIT_INPUT`. `WAIT` lines show a drop waiting for memory or a catalog import in review. It also has `PLAN` and `SUMMARY` lines. None of these is a fault.

## Promotion

The promotion job moves approved items from quarantine to the [approved store](glossary.md#approved-store). It prints one code for each item. Normal outcomes exit 0.

### Outcomes

| Code | What it means | What to do |
|---|---|---|
| `PROMOTED` | The item moved to the approved store and was read back. | Nothing. |
| `ALREADY_APPROVED` | The item was already in the approved store. | Nothing. |
| `KEEP` | A quarantine copy stays because another drop not yet vetted lists the same file. | Nothing. |
| `WAITING` | The item needs a person to approve it. The line names the reasons. | Approve it in the `approve-promotion` job. |
| `STALE` | The item's record changed after the approval list was made. Nothing moves. | Run the drop again with `VET_AGAIN`, then approve what is there now. |
| `REFUSED` | A person refused the item. | Nothing. |
| `PURGED` | A rejected, blocked or refused item left quarantine after the review window. A removal record is in the index. | Nothing. To vet it again, send the drop again. |
| `PLAN` | A dry run line. Nothing was written. | Nothing. |
| `MATCH`, `EXEMPT`, `MATCHED`, `ORPHAN` | OpenShift set lines. They show how each archive matches its set. | Nothing. They exit 0. |

### Item faults

The item stops and the job exits 1. The rest go on. Nothing is deleted for that item, and the next run tries it again.

| Code | What it means | What to do |
|---|---|---|
| `RECORD_INVALID` | The item's record fails its schema. | A bug. Open an issue. |
| `HASH_MISMATCH` | The bytes do not hash to the record. | Do not retry blindly. Look at quarantine. |
| `READBACK_MISMATCH` | The approved copy read back differently. A missing digest in an OpenShift set (`DIGEST_MISSING`) prints as this. | Check Nexus, then run again. |
| `NOT_PROMOTABLE` | The item cannot be promoted. A stored approved record may differ from the new one. An incomplete OpenShift set (`SET_INCOMPLETE`) or a mismatch with the mirror file (`ISC_MISMATCH`) prints as this. | Read the detail. |
| `FAULT` | Another fault. A version mismatch or a failed mirror of an OpenShift set prints as this. | Read the detail. |

### Run faults

These stop the whole run, and the job exits 1.

| Code | What it means | What to do |
|---|---|---|
| `APPROVED_DIFFERS` | The approved store holds something different from what the run expected. | A person must look. |
| `NOT_AN_APPROVER` | The person who started the job is not on the approver list. Nothing moves. | Ask an approver to run it. |
| `APPROVER_MISMATCH` | The job's variables name a different user than GitLab does. Nothing moves. | Remove the variable. Run it again as yourself. |
| `BAD_CONFIG` | A setting is wrong or missing. | Fix the setting. |

## Bundle build

The release job builds a signed [bundle](glossary.md#bundle) from a [lock](glossary.md#lock). The runbook [Build a bundle and write it to media](../04-runbooks/build-a-bundle-and-write-it-to-media.md) shows the steps. A build may start only from :00 to :14 past the hour (UTC). It may not start from 01:10 to 01:14 or 02:00 to 02:14.

### Build errors

`BuildError` has a closed list of nine codes. A build that fails prints one of them.

| Code | What it means | What to do |
|---|---|---|
| `BUSY_WINDOW` | The build started in a time vetting needs. Nothing changed. | Start it again in the window. |
| `NO_MEMORY` | Not enough free memory for the build. | Wait, then run again. |
| `NO_DISK` | Not enough free disk for the lock's size plus a margin. | Free disk on vet-git01. |
| `NOT_MERGED` | The commit is not on `main` of the manifests project, or has no manifest for the target. | Merge the lock first. |
| `LOCK_STORE_MISMATCH` | The store does not match the lock. A name may not be plain, a fetch may differ, or the store may have failed. | Read the message. Run again. |
| `RECORD_MISMATCH` | A vetting record does not match the approved index or the lock row. A fetched file that does not match its record's extra digests also gives this code, and the message says `DIGEST_MISMATCH`. A `digests` value that is not valid says `DIGEST_UNSUPPORTED`. A `digests.yaml` with a YAML syntax error stops the build with a plain error, not this code. `validate_catalog.py` catches it at MR time. | Do not build. Open an issue. |
| `CLOSURE_FAILED` | A bootc baseline is missing, or dnf cannot resolve the packages from inside the bundle. | The bundle would not install alone. Fix the lock. |
| `REPO_UNREADABLE` | dnf cannot read a repository the build made, or sees a different number of packages. | Fix the lock, then run again. |
| `OCP_BUILDER_FAILED` | The OpenShift archive builder failed. The message starts with one of the archive codes below. | Read the archive code. |

### OpenShift archive

Each of these ends the build as `OCP_BUILDER_FAILED`, with the code in the message.

| Code | What it means | What to do |
|---|---|---|
| `BAD_LOCK` | The lock's OpenShift entry is not usable. | Fix the lock. |
| `VERSION_MISMATCH` | The image's `oc-mirror` is not the version the entry pins. | Rebuild the release tools image. |
| `FOREIGN_SOURCE` | The run log names a host that is not allowed. | Read the log. |
| `ARCHIVE_INCOMPLETE` | `oc-mirror` did not finish, or the archive lacks mapped images. | Run again. |
| `PACKAGE_MISSING` | An operator package is not in the archive. | Check the lock. |
| `EXTRA_PACKAGE` | The archive has a package the lock does not name. | Same as above. |
| `EXTRA_IMAGE` | The archive holds images the vetted set does not list. | Same as above. |
| `IMAGE_MISSING` | The archive lacks a vetted image. | Same as above. |
| `NOT_APPROVED` | An image is not in the approved registry, or its manifest hash differs. | Promote it first. |
| `SECRET_IN_ARCHIVE` | An archive file holds the registry password. | Stop. Tell Joe. |

### Lock checks and the manifest bot

The `check-lock` job and the manifest bot use a second closed list. It reports on the lock file.

| Code | What it means | What to do |
|---|---|---|
| `NO_LOCK` | A target has no lock. On `main`, that fails the build mode check. | Let the bot open the first lock merge request. |
| `LOCK_STALE` | The lock does not match its manifest. | Ask the bot to relock. |
| `PIN_MISMATCH` | The manifest pins a version the lock does not have. | Same as above. |
| `NOT_APPROVED` | A locked item is not in the approved index, or differs from it. | Promote it, or change the lock. |
| `NOT_RESOLVED` | The resolver gave no entry, or the entry is stale or held wrongly. | Ask the bot to relock. |
| `NO_APPROVED_CONTENT` | A first lock needs every unit approved, and a unit still waits. | Approve it, move the catalog to a fixed build, or drop the entry. |
| `CHANNEL_MISMATCH` | The manifest's channel is not the stream of its entry. | Fix the manifest. |
| `UNKNOWN_CHANNEL_KEY` | The manifest names a channel key that is not known. | Fix the manifest. |
| `UNSUPPORTED_ENTRY` | A whole-repo entry or a feed with no versioned file cannot be locked. | Use an entry the bot supports. |
| `STORE_MISMATCH` | A file or image in the lock is missing from the store, or has the wrong hash or size. | Check the approved store. |
| `AMBIGUOUS` | A hash is approved for two products, or packages carry more than one key. | A person must look. |
| `BAD_INDEX` | A vetting record cannot be read to build the approved index. | A person must look. |
| `BAD_CONFIG` | The GitLab address of the job differs from `bot.json`. The run stops before any call. | Fix the job's settings. |

### Write to media

The `write-media` job copies a built bundle to the transfer media `m2`. Nothing is written until every check has passed.

| Code | What it means | What to do |
|---|---|---|
| `BAD_NAME` | The bundle name is not `target-a-<yyyy>.<mm>-<n>`. | Use the right name. |
| `NOT_SEALED` | The build record is missing, not sealed, or its manifest hash differs. | Build the bundle first. |
| `BAD_MANIFEST` | `BUNDLE-MANIFEST` is not valid. | Rebuild. |
| `STAGING_DIFFERS` | The staging folder does not match its manifest, or holds a link or special file. | Rebuild. |
| `NO_MEDIA` | The media is not a mounted xfs drive, or its `MEDIA-ID` is not `m2`. | Attach the right media. |
| `MEDIA_NOT_EMPTY` | The media already holds something else. | A person decides what to do. |
| `NO_SPACE` | The media lacks room for the bundle plus 1 GiB. | Use larger media. |
| `WRITE_FAILED` | The copy or the sync failed. | Play the job again for the same name. It removes its own `.partial` folder. |
| `MEDIA_CHECK` | `sha256sum --check`, or the check of an extra `BUNDLE-MANIFEST.<alg>` list, failed on the media. A bad or changed extra list fails here, not as `BAD_MANIFEST`. It is also given when the manifest hash differs from the record. | Do not use the media. Write it again. |
| `PUSH_FAILED` | The record could not be pushed three times. The bundle is on the media and checked, but not recorded. | Do not move the media. Tell Joe. |
| `BAD_INPUT` | A setting or input is not valid. | Fix it. |

## Import

The [import station](glossary.md#import-station) on tgta-import01 prints one JSON result. It holds `"result"`, which is `imported`, `already-imported`, `refused` or `failed`, and `"code"`. The command exits 0 for `imported` and `already-imported`, 1 for other failures, and 2 if not run as root. The runbook [Import a bundle at a target](../04-runbooks/import-a-bundle-at-a-target.md) shows the steps. The runbook [Review an import and handle a reject](../04-runbooks/review-an-import-and-handle-a-reject.md) covers what follows.

A refusal comes before anything is loaded and changes nothing. A failure rolls back what the run wrote.

### import-bundle

| Code | Result | What it means | What to do |
|---|---|---|---|
| `NO_BUNDLE` | refused | No bundle folder was found, or `MEDIA-ID` is missing or does not say `m2`. A folder that ends in `.partial` is an unfinished write. | Check the media. Ask the vetting side to finish or redo the write. |
| `MANY_BUNDLES` | refused | Two or more bundle folders are on the media. | Ask for media with one bundle. |
| `HASH_MISMATCH` | refused | A file differs from `BUNDLE-MANIFEST`, or from an extra list such as `BUNDLE-MANIFEST.sha384`. `path` names it. | The media was damaged or changed. Ask for a new copy. |
| `BAD_MANIFEST` | refused | A manifest is missing, unreadable or unsafe, or a name, hash, key, tag or digest is wrong. An extra list can also cause it. It may have an unknown suffix or a bad line, or its paths may differ from `BUNDLE-MANIFEST` less the extra lists. | Read `message`. Ask for a rebuild. |
| `EXTRA_FILE` | refused | The media holds a file that `BUNDLE-MANIFEST` does not list. An extra list that `BUNDLE-MANIFEST` does not list is one. | Do not import it. |
| `NOT_A_FILE` | refused | An entry is a link, a device or another thing that is not a plain file. | Do not import it. |
| `LOCK_FILE_MISSING` | refused | A file that `bundle-manifest.json` lists is not in `BUNDLE-MANIFEST`, or has another hash. | Ask for a rebuild. |
| `IMAGE_MISSING` | refused | An image in `resolved.yaml` has no archive whose digest matches. | Ask for a rebuild. |
| `NAME_REUSED` | refused | This bundle name was imported before, from other content. | Ask which bundle is right. |
| `STORE_DOWN` | refused | Nexus does not answer, is not writable, or refuses the `import` login. It also covers some unexpected faults. | Check `nexus` and `caddy-nexus` on tgta-import01, then run again. |
| `NO_SPACE` | refused | The blob store or the scratch folder lacks room. | Free disk. The message gives both figures. |
| `LOAD_FAILED` | failed | An upload or an image copy failed, a file changed after verify, or a staging tag already exists. | Read `message`. Run again when the cause is fixed. |
| `READBACK_MISMATCH` | failed | After the load, Nexus holds a different hash or manifest. | Check Nexus's disk and run again. |
| `NOT_CLOSED` | failed | A package cannot install from the bundle alone, or the closure check gave no answer in 30 minutes. | Fix the bundle on the vetting side. |
| `COMMIT_FAILED` | failed | Moving the tags or writing the alias failed. | Read `message` and the import README's "When the commit fails". |
| `ROLLBACK_INCOMPLETE` | failed | The rollback could not put everything back. `cause` holds the first code. | Read the journal file the output names, and clean up by hand. |

### ocp-load

The `ocp-load` command runs after `import-bundle` says `imported`. A refusal comes before any push. A failure after the push puts the tags back from the snapshot. The wrapper exits 0 for `loaded` and `already-loaded`, else 1.

| Code | Result | What it means | What to do |
|---|---|---|---|
| `OCP_BUSY` | refused | Another import or load holds the lock. | Wait for it, then run again. |
| `STORE_DOWN` | refused | The store fails, or an unexpected fault comes before the push. | Check the store, then run again. |
| `OCP_NOT_IMPORTED` | refused | The bundle has no import marker. | Run `import-bundle` first. |
| `OCP_NO_SPACE` | refused | The scratch folder has less than 2.2 times the archive. | Free disk. |
| `OCP_VERSION_MISMATCH` | refused | The `oc-mirror` in the image is not the release the bundle was built with. | Use the matching image. |
| `OCP_HASH_MISMATCH` | refused | A downloaded file differs from `BUNDLE-MANIFEST`, or is not in the store. | Ask for a rebuild. |
| `OCP_PLAN_MISMATCH` | refused or failed | The dry run's mapping, or the checked image set, differs from `images.txt`. | Ask for a rebuild. |
| `OCP_MIRROR_FAILED` | failed | `oc-mirror` exited with an error, ran past 1,800 seconds, or was interrupted. | Read `message`. Run again. |
| `OCP_FOREIGN_HOST` | refused or failed | The `oc-mirror` log names a host that is not allowed. | Read the log. Do not retry blindly. |
| `OCP_FOREIGN_MIRROR` | failed | A cluster file names a registry other than `10.77.0.140:5000/ocp/`, or breaks another rule. | Same as above. |
| `OCP_CATALOG_MISMATCH` | failed | The rebuilt catalog does not answer, or the CatalogSource leads elsewhere. | Read `message`. |
| `OCP_IMAGE_MISSING` | failed | An image does not answer by its digest. | Read `message`. |
| `OCP_PUBLISH_FAILED` | failed | A cluster file, the record or the marker could not be stored, or an existing file differs. | Read `message`. |
| `OCP_ROLLBACK_INCOMPLETE` | failed | A moved or new tag could not be put back. `cause` holds the first code. | Check the registry's tags by hand. |
