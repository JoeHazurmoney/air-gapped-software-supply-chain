> **Moved.** The current page is [Vetting re-check](../../../03-as-built/04-vetting-recheck.md).

# How a file is trusted: the gates, the evidence, and what "not-checkable" means

- **Status:** explainer, written 2026-11-24 from a design discussion with Joe. Meant to be folded into the design (`cross-enclave-architecture.md`) and the PoC presentation (PC-F1-S4).
- **Stories it covers:** P1-F2 (acquire in the DMZ), P1-F3-S2 (the intake), P1-F4-S1 ([#55](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/55), vetting), [#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57) (drops carry the vendor's evidence) and P1-F4-S3 ([#86](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/86), catalog match).

## The short version

Every file passes through gates, and a later gate never trusts an earlier one.

1. **The DMZ** checks the vendor's evidence before anything leaves. A failure stops the file there.
2. **The intake** checks the DMZ's seal. It proves the drop arrived exactly as the DMZ sealed it. A failure rejects the whole drop.
3. **Vetting** checks the file again, inside the enclave, against the **reviewed catalog**. A failure rejects that one file.
4. **Promotion** (P1-F5) takes only files that vetting `passed`.

The key idea: the reference for every check is a **pin in the reviewed catalog**, set by a person. The DMZ's own hashes and "verified" records are never the reference.

## Gate by gate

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

### 1. Acquire, in the DMZ
- The acquire job checks the vendor's evidence against the DMZ catalog's pins, before or as it downloads:
  - a cosign signature, where the vendor signs;
  - the image's index digest;
  - `rpm -K` with the pinned key;
  - a file's sha256.
- **If any check fails, the file stops here.** The job fails. That kind's drop is never sealed or sent. The ledger doesn't mark the pin as sent, so the next run tries again.
- With #57, the DMZ puts the evidence it used into the drop: the exact bytes it checked.

### 2. The intake, at the enclave's edge
- It checks the DMZ's seal (`SHA256SUMS`) on every drop, with or without evidence:
  - every file is listed, and nothing extra arrived;
  - every hash matches;
  - the records cover the files one to one;
  - the sender and the upload log are right.
- **Any failure rejects the whole drop.** Nothing reaches quarantine.
- **What the seal proves, and what it doesn't:** it proves the drop arrived exactly as the DMZ sealed it. It can't prove the vendor made the content, because a compromised DMZ could seal anything.

### 3. Vetting, inside the enclave
- Vetting checks each file against the **reviewed** catalog in the enclave, using the vendor's evidence that came with the drop.
- Evidence can safely come from the DMZ. Vetting checks it against reviewed pins the DMZ can't forge: a key's fingerprint or sha256, or an image's pinned digest.
- **Vetting never counts the DMZ's word as a pass.** Not its seal, and not its records saying "verified". Trusting those would mean trusting the DMZ.
- **The result is per file** (Joe, 2026-11-24). One file can fail while the rest of its drop goes on.
- **A broken map is the exception.** If the drop's map changed since the intake, or it is not readable (`MAP_CHANGED` or `BAD_MAP`), vetting rejects the whole drop, not one file. Without a trusted map, it can't say which file is which.
- **A rejected file isn't deleted.** It stays in quarantine as evidence, because a mismatch this late likely means the DMZ was tampered with. It can never be promoted.
- **Every file is also matched to the catalog** (P1-F4-S3). A signature or a hash says the file is good. It doesn't say the file is one we asked for. The match asks whether the merged catalog names it. It is covered in the next section.

| Verdict | Meaning | Promotable? |
|---|---|---|
| `passed` | Every check ran and passed | Yes. **Promotion (P1-F5) may move only `passed` items.** |
| `rejected` | A check ran and failed | Never |
| `not-checkable` | A needed pin or piece of evidence is missing, with a code saying which | Never on its own; P1-F5 decides what a person may do |

## Is it a file we asked for? The catalog match

Gate 3 asks "is this file good?". The catalog match asks "is this a file we asked for?". A file can be properly signed and still not be approved. The AlmaLinux key signs about 1,100 BaseOS packages, but the catalog names 32. A package signed by that key and not in the list used to pass. Now it is `rejected NOT_IN_CATALOG`.

- **The rule:** only items the merged catalog names can pass. "Merged" is the catalog's `main` on vet-git01, which a person reviewed.
- **Identity comes from the bytes, never from the record.** The DMZ's record says which entry to look at. The match then uses what the file shows: an RPM's own signed header, an image's stored digest, a raw file's hash. A mislabelled file gains nothing. If the record says one package and the signed header says another, the file is `rejected RECORD_MISMATCH`.
- **The result is per item.** An unknown product, the wrong ecosystem, a build the entry doesn't list, or a stray file is `rejected`. The rest of the drop keeps its own verdicts. A rejected item's `catalog_match` field is `null`.
- **A passed match is written down.** The item names the entry and the fact it matched, for example a NEVRA, a digest or a hash. A later record per file reads it.
- **A drop can wait.** If a catalog change is still in review when its drop arrives, vetting holds the drop that could be affected, for up to 7 days. Otherwise every catalog change would reject the new product's files before a person merged it.
- **Only `passed` items can be promoted.** That rule belongs to P1-F5. The match feeds it, and a rejected item stays in quarantine.

The details are in `lab/seed/vetting/README.md` and [the as-built page](../../../03-as-built/04-vetting-recheck.md).

## Free and open-source software with no signature

A common case: a release file from GitHub, or an image from Docker Hub, where the project publishes no signature.

**It is still fully checkable.** The catalog entry pins the hash or digest, and vetting checks the bytes in quarantine against that pin.

| Source | What the catalog pins | What vetting checks | Evidence needed |
|---|---|---|---|
| A GitHub release file | its sha256 | re-hash the bytes in quarantine; compare with the pin | **None** |
| A Docker Hub image | its digest | the stored image must link back to the pinned digest | **One file:** the index manifest (#57) |

- **Why an image needs the index manifest:** a Docker Hub digest usually names a multi-arch index. Only the amd64 image crosses. The index manifest is the small vendor file that links the two. Vetting checks that it hashes to the pin, and that it names the amd64 image that arrived.
- **A simpler option:** an entry can pin the amd64 digest directly. Then nothing extra is needed.

### A common misreading
"The DMZ computes a hash, and quarantine recomputes it" sounds like the check, but it isn't. That only proves the bytes weren't changed on the way. The intake's seal already proves that. It can't catch a DMZ that fetched the wrong thing and hashed it honestly. The check that matters compares the bytes with the **reviewed pin**.

### What a hash pin can't do, and a signature can
- A hash pin proves "these are exactly the bytes a person approved". It doesn't prove the project published them.
- If a release was swapped before the pin was taken, the pin approves the swapped file.
- So the trust in a pin rests on **where the reviewer got it**:
  - **strongest:** from an independent source, such as the project's checksums file, its release page, or a second machine;
  - **weakest:** copied from the DMZ's own output, which just trusts the DMZ.
- **Suggestion (not yet adopted):** the reviewer records where each pin came from, in the entry's `notes`. It's one line, and it makes the trust behind each hash visible.
- **Keyless signatures:** many open-source projects sign "keyless" with Sigstore (syft and grype do). Vetting can't check those offline yet: that needs a trust root and transparency-log data carried into the enclave. Until then, those projects are checked by hash in the enclave. Checking keyless signatures there fits Phase 2's trust work.

## `NO_EVIDENCE`, in detail

- **What it means:** the file's catalog entry uses a check that needs vendor evidence, and the drop doesn't carry it:
  - an index manifest, for every image;
  - a public key and a signature, for an image signed with a cosign key;
  - the vendor's public key, for an RPM.
- **When it happens:**
  - **Every image and RPM drop sent before #57 deploys.** To vet those properly afterwards, resend their entries from the DMZ with `RESEND`. The new drop carries the evidence.
  - **After #57, it shouldn't happen.** The DMZ always adds the evidence it used. A newer drop without it points to a DMZ bug or tampering. Either way, the file stays blocked.
- **What it does:** the file is `not-checkable`, never `passed`, so promotion never takes it. It isn't `rejected`, because nothing was found wrong; vetting just couldn't judge it.
- **Other `not-checkable` codes, not to be confused with it:**
  - `NO_VENDOR_SIGNATURE`: repo metadata the vendor doesn't sign;
  - `NO_OFFLINE_CHECK`: a feed with no check that works offline, such as the Grype database's listing;
  - `NO_PIN`: the entry pins nothing the check could compare, such as an OpenShift entry with no operator package and no additional image;
  - `BAD_ENTRY`: the catalog entry is not shaped as the check expects. The catalog is at fault, not the drop.

`NOT_IN_CATALOG` is not one of these codes. Since P1-F4-S3 it is `rejected`: an item the catalog doesn't name is never promoted, and it is not left as a gap.

## What an OpenShift `passed` means

An OpenShift (`ocp`) archive is checked against the entry's pins. An `ocp` `passed` is weaker than an image `passed`, and P1-F5 must treat the two differently.

- **What it proves:** every blob hashes to its name, every image revision has its blob, each additional image the entry pins is in the archive, and each pinned operator version is a bundle whose image is stored.
- **What it doesn't prove:** that every image in the archive was pinned. An archive can hold more image revisions than the entry names. Those extra images pass unchecked.
- **How it shows:** the passing `manifests` check says how many image revisions no pin reaches, such as "12 of them not reached from a pinned additional image or bundle, so not vetted".
- **How honest the count is:** the number of unpinned images is only as honest as the filtered catalog. The DMZ made that catalog, and the reviewed entry pins only the index. So a compromised DMZ could shape the filtered catalog and hide images from the count. The count is a hint for the reviewer, not proof.
- **An image `passed`** covers every image the drop stores. P1-F5 should not give an `ocp` `passed` the same weight.
- **What the catalog match adds:** an extra operator package in the archive is `rejected NOT_IN_CATALOG`. The match is at the operator level only.
- **Joe may ask for more.** One option is to fail or hold an archive with unpinned images. The catalog match doesn't do this. [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) tracks the stricter walk, from each pinned bundle to its images.

## Why a mislabelled file can't slip through
The DMZ's record says which product a file is. A compromised DMZ could label a file as a product with a weaker check. It gains nothing:
- each check binds the file to **its own** entry: the hash, key or index of that entry must match, or the file is `rejected`;
- a file labelled as a product with no offline check is `not-checkable`, which is never promotable on its own; P1-F5 decides what a person may do.
