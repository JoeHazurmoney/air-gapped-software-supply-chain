# P1-F4-S3: catalog match (design)

- **Story:** P1-F4-S3, issue [#86](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/86).
- **Branch:** `86-p1-f4-s3-catalog-match`, from `main` at `a47a663`. **Worktree:** `Documents\claude-code\asc-86-p1-f4-s3-catalog-match`.
- **Feature note (vault):** `plan/features/P1-F4 Vet.md`, section P1-F4-S3.
- **Status:** approved by Joe, 2026-11-26, as written, including Task 8's catalog-import wait. Written by Claude while Joe slept, with Joe's standing instruction: "Make your best guess and why." Each choice Joe didn't make is marked *(Claude's call: why)*.

## Calls for Joe to check first

Most important first.

1. **`NOT_IN_CATALOG` becomes `rejected`.** In S1 it was `not-checkable`. Now any item that isn't one the merged catalog names is rejected, item by item. The rest of the drop is judged on its own. (Design, "Verdicts".)
2. **A drop waits while a catalog change is in review.** Without this, every catalog change rejects the new product's files, because they reach vetting before Joe merges the import MR. Only drops with an item the pending change could affect wait, so the daily feeds don't stall. The wait is capped at 7 days. The simpler choice is "reject, then re-run with `VET_AGAIN`". The plan builds the wait as its own task, so it can be dropped. (Approaches, B.)
3. **An RPM is matched by the NEVRA in its own signed header,** not the DMZ record's. A record whose `nevra` differs from the header is `rejected RECORD_MISMATCH`, even when the header is in the catalog. (Design, "RPM".)
4. **OpenShift is matched at the operator level only.** An extra operator package in the archive is rejected. Images that no pin reaches, such as related images, stay a counted note, not a rejection. A stricter image walk becomes a follow-up issue. (Design, "OpenShift".)
5. **A keyless-signed image now gets its stored and index checks,** so a stray image under a keyless product is rejected. Its verdict is still `not-checkable` for the signature. No catalog entry uses keyless today. (Design, "OCI".)
6. **Promotion (P1-F5) may move only items whose verdict is `passed`.** S3 states that rule in the docs; it builds no promotion. (Design, "How a rejected file is kept back".)

## Why

The catalog is the list of approved products. S1 re-checks each file's signature or hash against that catalog's pins. But S1 asks "is this file good?", not "is this a file we asked for?".

Some gaps show it. An AlmaLinux package that is signed by the pinned key, but isn't in the entry's package list, passes S1 today. A file labelled with a product that isn't in the catalog is only `not-checkable`.

The supply chain owner wants a firm rule: **only approved products can ever reach a target.** This story makes "in the merged catalog" a check of its own, on every file, with a written result.

## Goals

1. **Every item in a loaded drop gets one `catalog-match` check.** It says which catalog entry the item is, and by what: a NEVRA, a digest, a hash, a file name or a metadata role.
2. **An item that the merged catalog doesn't name is `rejected`.** That covers an unknown product, the wrong ecosystem, a build or digest the entry doesn't list, and a stray file the entry doesn't name.
3. **The rest of the drop proceeds.** One rejected item never changes another item's verdict (AC2).
4. **"Merged" means vet-git01's `catalog` `main`.** That's the catalog the job already reads, once per run, and records by commit.
5. **Whole-repo RPM entries (S9) are handled.** For those, "in the catalog" means listed in a `primary.xml` whose `repomd.xml` the pinned key signed.

## Non-goals

- **Promotion.** Nothing moves out of quarantine (P1-F5).
- **The per-file vetting record** (S4). S3 adds one item field that S4 can read.
- **Malware scanning** (S2) and SBOMs (S5).
- **Policy beyond membership.** For example, an entry past its `support_end`, or a licence rule. Those are Phase 3 policy gates.
- **A "drop is complete" check.** With S8, one catalog commit's content spreads over several drops. A drop never holds everything for a commit (`docs/drops-downstream.md`, question 3).
- **Changing the intake.** It stays all or nothing, and doesn't read the catalog (P.13).

## Anti-goals

These would make S3 a failure even if its tests passed.

- **A DMZ record decides the match.** A record may say where to look. The identity comes from the bytes: the signed RPM header, the stored digest, the file's hash.
- **One stray file rejects the whole drop.** AC2 says the rest proceeds.
- **A false reject on every catalog change.** That would train people to ignore rejects.
- **S1's codes change for files S1 already rejects.** A raw file with the wrong bytes stays `HASH_MISMATCH`.

## Constraints

- **Code base.** The vetting job in `lab/seed/vetting/`. Its code on `main` is the same as #57's (draft PR #61, head `818bd7d`, on #56). But S3 needs #56's `imports/` records and `.dmz-import` for the wait, and #57's evidence for the live tests. So S3 is built after PR #61 merges. *(Claude's call: the wait reads #56's record format, and the live RPM and image matches need #57's evidence.)*
- **S9 (#82) also changes `check_rpm.py`.** S9 adds a metadata key and frees each package after its check. S3 doesn't need S9. Whichever merges second fits its change into the per-package loop (see "Order with siblings").
- **Job image.** `vet-tools`: AlmaLinux 10, Python 3.12, standard library plus PyYAML. It has `rpm`, `gpg`, `skopeo` and `cosign`. S3 adds no tool. *(Assumption for the lab to check: `rpm -qp --qf` works in `vet-tools`.)*
- **Disk and RAM** (P.17). S3 adds no download beyond what S1 fetches. Reading an RPM header is a small `rpm -qp` on a file already on disk. A whole repo's `primary.xml` is parsed as a stream.
- **Faults versus verdicts**, as in S1. A failed match is a verdict. A tool that won't run is a fault: no verdict, and the next run tries again.
- **GitLab changes go by seed MR.** Joe merges, or OKs Claude merging with `gitlab_seed_merge=true`. Vetting changes avoid :47 to :58. No check run between 01:40 and 02:20 UTC.

## Approaches

### A. Where the per-item match lives

| Approach | Trade-off | Outcome |
|---|---|---|
| **1. A `catalog-match` check inside each ecosystem's checker, plus a coverage guard on the drop map** | Each checker already holds the facts: the hash, the stored digests, the fetched RPM, the scanned archive. No extra download. The match logic is spread over five modules, so one test makes sure every item gets exactly one `catalog-match`. | **Chosen** *(Claude's call: no second fetch, and S1's fixtures already cover each checker)* |
| 2. A separate pass, `match.py`, after S1's checks | One place for all the rules. But it would fetch every file again, including whole OpenShift archives and RPMs, or need S1 to hand it many facts. | Rejected: the disk and time cost, on a 2-hour scan budget |
| 3. Match at the intake, and refuse to load | Stops stray files before quarantine. But the intake is all or nothing (F3S2.4), so one stray file would reject the whole drop, breaking AC2. The intake also doesn't read the catalog, by design (P.13). | Rejected |

### B. A drop that arrives before its catalog change is merged

A catalog merge in the DMZ starts an acquire run. That run sends a `-catalog` drop and the new product's content drop together. The intake loads both in the same hour, and `catalog-import` opens an MR on vet's `catalog`. Vetting runs 30 minutes later, before a person has reviewed it. S9's live plan hits exactly this (its Task 12, step 10).

| Approach | Trade-off | Outcome |
|---|---|---|
| **1. Wait while the enclave has a catalog import in review, up to 7 days** | Verdicts are right the first time, with no false rejects. It reads only enclave state the job already clones. A person who closes an import MR without merging delays later drops until the cap. | **Chosen** *(Claude's call: a false reject on every catalog change would teach people to ignore rejects)* |
| 2. Reject now; a person re-runs with `VET_AGAIN` after merging | No new code. But every catalog change gives a false `rejected`, and someone must remember the re-run. | The fallback if Joe prefers less code |
| 3. Re-vet automatically when the catalog's commit changes | No wait. But a `rejected` verdict could later flip to `passed` by itself, which muddies what "rejected" means for an auditor. It also breaks S1's rule that a verdict is never retried by itself. | Rejected |

## The design

### The `catalog-match` check

Every item in a vetted drop gets exactly one check named `catalog-match`. It comes **last** in the item's `checks` list. So where S1 (or S2) already failed the item, that code still decides the verdict code. Where nothing else failed, the match decides. *(Claude's call: keeps S1's codes and tests stable.)*

Each item also gains one field, `catalog_match`. It's the enclave's own statement of identity, for S4 and P1-F5:

```json
"catalog_match": {"entry": "almalinux-10-baseos", "by": "nevra", "value": "jq-1.7.1-13.el10_3.x86_64"}
```

`by` is one of `nevra`, `digest`, `sha256`, `file-name`, `metadata`, `listing` or `ocp`. It is `null` when the match didn't pass. The verdict file stays `schema: 1`, because the field is added, not changed. *(Claude's call: as S9 did for its new enum value.)*

### The rules, per kind of item

The record's `product_id` picks the entry. The rule then binds the item to that entry from the bytes. "Fails" below means `catalog-match` is `failed` with `NOT_IN_CATALOG`, unless another code is named.

| Item | Passes when | Notes |
|---|---|---|
| No record, or a `product_id` with no active entry | Never | Commented-out entries are not active. Fails `NOT_IN_CATALOG`. |
| Record's ecosystem differs from the entry's | Never | Fails `WRONG_ECOSYSTEM` (S1 had it `not-checkable`). |
| **RPM package**, subset entry | The NEVRA from the package's own signed header is in `source.packages` | Read only after `package-signature` passed. |
| **RPM package**, whole-repo entry (S9) | The header NEVRA is in the group's verified `primary.xml`, and the package's sha256 equals the checksum listed there | See "Whole-repo RPM entries". |
| RPM metadata: `repomd`, `repomd-signature` | Its file name is `repomd.xml` or `repomd.xml.asc` | One of each per group, as S1 already requires. |
| RPM metadata: `primary`, `updateinfo`, `modules` | S1's `repodata` check passed: `repomd.xml` lists this file with this hash | Inherits `repodata`'s result when it didn't pass. |
| Any other file in an RPM group | Never | An RPM entry names packages and repo metadata, nothing else. |
| **OCI image** | S1's `index` check passed: a pinned index (or single manifest) names every stored manifest | Fails when `index` failed. `not-checkable NO_EVIDENCE` when there's no index manifest copy. |
| **Raw** file, `sha256` entry | Its hash equals the entry's pin | Same fact as S1's `sha256` check, stated as identity. |
| Raw supporting file: `checksums`, `checksums-signature`, `listing` | Its file name equals the base name of one of the entry's supporting URLs for that role: `checksums_url` for `checksums`; `checksums_bundle_url` or `checksums_signed_url` for `checksums-signature`; `listing_url` for `listing` | The verdict stays `not-checkable SUPPORTING_FILE` when it passes. `oc-mirror-client` uses `checksums_signed_url`. |
| An entry whose method S1 has no check for | Never decided | `not-checkable METHOD_NOT_SUPPORTED`, as S1. |
| **Feed** `clamav-cvd` | Its file name is in `source.files` | Same fact as S1's `NOT_LISTED`. |
| **Feed** with a `listing` (grype-db) | Its sha256 equals the checksum in the drop's one `listing` file for that product | `not-checkable NO_LISTING` when the drop has no listing, or more than one. The verdict stays `not-checkable NO_OFFLINE_CHECK`. |
| **OpenShift** archive | Every operator package in the archive's filtered catalogs is one the entry pins, and S1's `packages` and `additional_images` checks passed | See "OpenShift". |

### RPM

`check_rpm.py`'s per-package loop gains one step. After `rpmkeys -Kv` says the pinned key signed the package, the job reads the header with `rpm --root <the group's rpm root> -qp --qf …`. It builds the NEVRA in the catalog's own form: `name-[epoch:]version-release.arch`, with the epoch left out when it is 0.

- **The header is the identity, not the record.** The header is signed by the vendor; the record is the DMZ's. *(Claude's call.)*
- **A record that names a different NEVRA** is `rejected RECORD_MISMATCH`, even if the header's NEVRA is in the catalog. A wrong label means a DMZ bug or tampering. A `RESEND` fixes it cheaply. *(Claude's call.)*
- **When the signature check didn't pass,** the header isn't read. `catalog-match` is `not-checkable UNTRUSTED_HEADER`. The item is already `rejected` by its signature check.
- **A source RPM** has no `SOURCERPM` tag; its arch is `src`.
- **A query tool failure** (non-zero exit on a package whose signature passed) is a fault (`ToolError`).

**Why this matters most:** the AlmaLinux key signs about 1,100 BaseOS packages, but `almalinux-10-baseos` names 32. Today any of the other thousand would pass S1.

### Whole-repo RPM entries (S9)

S9 adds `source.whole_repo: true` in place of `source.packages`. S3 builds that rule in now, so S9's BaseOS proof exercises it.

- **The rule:** the package's header NEVRA is listed in the group's `primary.xml`, and the package's sha256 equals the checksum `primary.xml` lists for it. *(Claude's call: the checksum binds the exact bytes, and it costs nothing.)*
- **"Verified `primary.xml`"** means the group's `primary` item passed S1's `repodata` check. That check needs `repomd.xml` signed by a pinned key: the package key, or S9's metadata key once S9 lands.
- **No verified `primary.xml`:** every package's `catalog-match` is `not-checkable NO_PRIMARY`. A whole-repo package can't be matched without it.
- **Compressed `primary.xml`:** gzip, xz and bz2 come from the standard library. Zstandard needs `python3-zstandard` in `vet-tools`; without it, `not-checkable DECOMPRESS_UNSUPPORTED`. The parser is copied from `acquire_rpm.py` (`decompressed`, `parse_primary`), with a header naming its source, because this job can't import it.
- **An entry with neither `packages` nor `whole_repo: true`** is `not-checkable BAD_ENTRY`. The catalog is at fault, not the drop.

**Before S9 lands:** no active entry has `whole_repo`, and vet's validator refuses one. So the rule is unit-tested only and lies dormant. Every RPM entry is a subset entry and uses the `packages` rule.

### OCI

- The match comes from S1's `index` check. S3 doesn't fetch anything new.
- **Keyless-signed entries change.** Today S1 stops at `NO_OFFLINE_CHECK` and checks nothing. S3 runs the `stored` and `index` checks for them too, so a stray image is rejected. The signature stays `not-checkable NO_OFFLINE_CHECK`. *(Claude's call: identity is checkable offline even when the signature isn't. No entry uses keyless today.)*

### OpenShift

The catalog pins operator versions and a few extra images, not every image in the archive. Related images, platform manifests and the rebuilt catalog image come with those versions. S1 already counts the images no pin reaches.

- **S3 adds one real rule:** every operator package with a filtered catalog in the archive must be one the entry pins. An extra operator package fails `NOT_IN_CATALOG`. The data is already in S1's scan.
- **If the live check (AC6) shows a real archive with extra packages** that oc-mirror added, such as dependencies, the rule is turned off before the seed MR merges. The extra packages then become a counted note, like unreached images, and join the follow-up issue. *(Claude's call: the rule sits behind one function, so this is a small change.)*
- **Images no pin reaches stay a counted note,** not a reject. Walking from each pinned bundle to its related images and manifests is a bigger change. It's a story seed, filed as an issue. *(Claude's call: a reject rule here would reject every real archive until the walk exists.)*
- The README's limit stays: an OpenShift `passed` is not like an image `passed`.

### Every listed file is an item (coverage guard)

The intake's `index.json` covers every `content/` file, except those inside an image folder (`intake_drop.py`, `load_drop`). Vetting doesn't check that today. S3 adds the check to `drop_map.read_drop`: every `content/` path in `SHA256SUMS` must be in exactly one item. A gap is the drop check `BAD_MAP`, as for any map the intake couldn't have written. *(Claude's call: "every file" in AC1 should be literal. The intake can't produce this, so it's a whole-drop map fault, not a per-file reject.)*

### Waiting for a catalog change in review

The job already clones the `drops` branch of `bundles`, which holds `imports/`, and the catalog's `main`, which holds `.dmz-import`.

- **A catalog change is in review** when the newest loaded `-catalog` drop in the ledger has either no `imports/<drop>.json` yet, or one with `status: mr-opened` whose `dmz_commit` isn't the commit in `.dmz-import`.
- **Which drops wait:** a content drop waits only when both of these hold. *(Claude's call, after the builder check: the daily feed drops must not stall for a week over an unrelated change.)*
  1. Its `<date>-<id>` is the same as that catalog drop's, or later. The date is compared as text and the id as a number. A catalog drop and the content of the same acquire run share both. Older drops were acquired against the older catalog, so they're vetted now.
  2. It has at least one item the change could affect. That is an item whose `product_id` has no active entry on `main`, or whose entry file differs between `main` and the import's branch (`imports/<drop>.json`, field `branch`, for example `dmz/<commit12>`).
- **Reading the import's branch:** the job fetches it from vet's `catalog`, read-only, with the same token it uses for `main`. It is used only to decide whether to wait, never to judge an item. The import is unknown when there is no record yet, or the branch can't be used. Then every product counts as possibly changed, so every newer drop waits until the cap (Joe, 2026-11-27). The branch is refused before anything is parsed when a file is over 1 MiB, there are over 5,000 files, or the files total over 8 MiB. If the imports folder or `.dmz-import` can't be read, there is no way to tell a pending import from a merged one, so nothing waits.
- **A drop vetted after the merge** is judged by the new `main`, even if it was acquired earlier. If the change removed an old build, that build is rejected. That's what "the merged catalog" means: what is approved now.
- **What waiting means:** no verdict is written. The log has `WAIT <drop> catalog <catalog drop> in review`. The run exits 0. The `SUMMARY` line contains `, <n> waiting` when n is above 0. In a dry run it comes before `, nothing written`.
- **The cap:** `VET_CATALOG_WAIT_HOURS`, default `168` (7 days, P.16's weekly cadence), counted from the content drop's ledger `handled_at`. After it, the drop is vetted against `main` as it is, with `WARN CATALOG_WAIT_OVER <drop>`.
- **`VET_AGAIN` never waits.** A person asked for it.
- **Who can cause a wait:** only the enclave's own import job, which a catalog drop starts. A hostile DMZ could send catalog drops to delay vetting, but never past the cap, and never to a `passed`. *(Claude's call.)*

### Verdicts and codes

`NOT_IN_CATALOG` and `WRONG_ECOSYSTEM` move from `not-checkable` to `rejected`. New codes:

| Code | Verdict | Meaning |
|---|---|---|
| `RECORD_MISMATCH` | rejected | The record's `nevra` isn't the package header's |
| `UNTRUSTED_HEADER` | not-checkable | The signature didn't pass, so the header wasn't read |
| `NO_PRIMARY` | not-checkable | Whole-repo: no verified `primary.xml` in the group |
| `DECOMPRESS_UNSUPPORTED` | not-checkable | Whole-repo: `primary.xml` is in a format the image can't read |
| `BAD_ENTRY` | not-checkable | An RPM entry with neither `packages` nor `whole_repo` (reuses S1's ocp code) |
| `NO_LISTING` | not-checkable | A listing feed's file with no single listing beside it |

### How a rejected file is kept back

- **The intake stays all or nothing.** It decides "did the drop arrive whole". Vetting decides "is each file good and approved", item by item, after the load.
- **A rejected item stays in quarantine.** The vetting job can't write to Nexus, so nothing moves.
- **Its record** is its entry in `vetting/<drop>.json`: `verdict: rejected`, the code, the `catalog-match` detail naming the entry it was compared with, and `catalog_match: null`.
- **Promotion (P1-F5) may move only `passed` items.** S3 writes that rule into the vetting README, `docs/drops-downstream.md` and `cross-enclave-architecture.md`. P1-F5 builds it.
- **Other items in the drop** keep their own verdicts. A rejected RPM doesn't touch the group's other packages. The shared `key` check is per group, as in S1.

### Order with siblings

The default order is S2, then S3, then S4. S3 assumes:

- **S2 (#85, malware scan)** adds its own per-item check. S3's `catalog-match` goes after it, so S2's code decides the verdict code when both fail. S3 doesn't care whether S2 runs before or after the fetch cleanup. If S3 merges first, S2 inserts its check before `catalog-match`.
- **S4 (#87, record per file)** reads `catalog_match` for the record's product ID, instead of the DMZ's `product_id`. It may bump the verdict schema; S3 doesn't.
- **S9 (#82)** frees each package right after its signature check. S3's header read goes between the signature check and that delete. Whichever merges second puts it there.

## Acceptance criteria

1. **Unit:** every item in a vetted drop has exactly one `catalog-match` check, last in its list, and a `catalog_match` field (`null` unless it passed).
2. **Unit:** each row of the rules table has a passing and a failing test. That includes a signed package not in `packages`, a record with the wrong `nevra`, a whole-repo package missing from `primary.xml`, a whole-repo package whose hash differs from it, and an extra operator package.
3. **Unit:** a drop with one stray item gives that item `rejected` and leaves every other item's verdict as it was without the stray.
4. **Unit:** the catalog wait: a drop waits while an import is in review, doesn't wait for an older drop, stops waiting at the cap, and never waits under `VET_AGAIN`.
5. **Unit:** S1's existing tests pass, apart from the two codes that move to `rejected` and the new last check.
6. **Live, AC1:** the newest real drops of every kind are vetted again. Every item has a `catalog-match`. No real catalog item is `rejected NOT_IN_CATALOG`.
7. **Live, AC2 (negative):** a hand-made test drop in the enclave holds three items. One is a real pinned raw file, which passes. One is a raw file under a product the catalog doesn't have, rejected `NOT_IN_CATALOG`. One is a real AlmaLinux-signed package from another entry, labelled as `almalinux-10-baseos`, rejected `NOT_IN_CATALOG` with its header NEVRA in the detail. The log says `1 passed, 2 rejected, 0 not-checkable`, and all three stay in quarantine.
8. **Screenshots:** one to three, with no secrets, or the check output if nothing shows on screen.

## Risks

- **Real data may not match the rules.** For example, a real NEVRA format the catalog writes differently (epochs, `alma` releases), or an archive with filtered catalogs for packages oc-mirror adds. Live AC1 is there to catch it before anything relies on it.
- **The wait could hold drops for a week** if an import MR is closed unmerged. The `WAIT` line names the catalog drop, so a person can see why.
- **Two stories editing `check_rpm.py` at once** (S3 and S9). The plan names the exact spot, so the second to merge can fit in.

## Settled after the builder check (Claude's calls)

A fresh reviewer read this design as its builder. What it raised, and how each is settled:

1. **The wait is its own plan task,** after the match tasks. If Joe picks "reject, then `VET_AGAIN`", that task is dropped and nothing else changes.
2. **The wait is narrowed** to drops with an item the pending change could affect (see "Waiting for a catalog change in review"). The drop ids compare as numbers.
3. **A late, older drop is judged by the current `main`.** A build the change removed is then rejected. That's intended.
4. **`checksums_signed_url`** counts as a `checksums-signature` URL, so `oc-mirror-client`'s `.gpg` file matches.
5. **An unsupported method** gives `catalog-match` `not-checkable METHOD_NOT_SUPPORTED`, as S1.
6. **OpenShift's extra-package rule** is turned off before merging if live AC6 shows real extra packages. It becomes a note and joins the follow-up issue.
7. **Plan against `main` after PR #61,** with S2 and S9 not yet merged. The plan names where S2's check and S9's per-package delete fit. The whole-repo rule ships dormant and unit-tested.

## Left to the builder

- Function names and how each checker returns the match facts.
- The exact `rpm --qf` format string, and the fixture RPM headers.
- The grype listing's JSON field names, read from a real `latest.json` fixture.
- Wording of each check's `detail`.
