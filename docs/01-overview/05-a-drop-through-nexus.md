# A drop's path through Nexus

This page shows where one [drop](../06-reference/glossary.md#drop) sits at each step, and what moves it. It is for anyone who finds the path from intake to quarantine to approved hard to follow. The detail lives on three as-built pages, linked below.

The short version: Nexus holds the bytes, and git holds the decisions. Only one step moves content from [quarantine](../06-reference/glossary.md#quarantine) to the [approved store](../06-reference/glossary.md#approved-store), and that step is promotion.

## The picture

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    AQ["Acquire job<br/>seals a drop"]
  end
  subgraph NX["Nexus on vet-store01: the bytes"]
    IR["intake-raw<br/>write-once, the DMZ can add only"]
    QR["quarantine-raw<br/>quarantine-docker<br/>nothing trusted yet"]
    AP["approved-raw<br/>approved-docker<br/>write-once"]
  end
  subgraph GIT["GitLab on vet-git01: the decisions"]
    LED["bundles project, drops branch<br/>the ledger"]
    VB["bundles project, vetting branch<br/>verdict, records, page, secrets.json"]
    IDX["promotions project<br/>the approved index"]
  end
  AQ -->|"crossing 1: PUT only"| IR
  IR -->|"intake job, minute 17 each hour<br/>whole drop or nothing"| QR
  IR -.->|"record first, then delete"| LED
  QR -.->|"vetting only reads"| VB
  QR -->|"promote job: copy, check hash,<br/>then delete the quarantine copy"| AP
  VB -.->|"the promote job reads<br/>each decision"| AP
  AP -.->|"one entry per hash"| IDX
```

*Solid arrows move bytes. Dotted arrows carry records and decisions. The intake job and the promote job also write to git, as the arrows show.*

## The repositories side by side

A repository is a named store inside Nexus. There are six.

| Repository | What lives there | Who may write | Who may read or delete | How content leaves |
|---|---|---|---|---|
| `intake-raw` | Drops sent by the DMZ. | The DMZ account `sc-dmz-intake`, which can add only. It is write-once, so a second upload of a path gets 409. | The intake job (`sc-intake-job`) reads, browses and deletes. The DMZ account can't read, list or delete. | The job deletes a loaded drop after its ledger record is pushed. A rejected drop's bytes are deleted after 7 days. |
| `intake-log` | One small summary per drop, made from the gateway's log. | The intake logger on vet-store01. | The intake job reads and browses it. | Nothing leaves. The job reads the sender's address from here. |
| `quarantine-raw` | Files, stored once per hash, and each drop's own files, `evidence/` and `index.json`. Nothing here is trusted yet. | The intake job. | Vetting reads. The promote job reads and deletes. | Promotion copies a file out, then deletes the quarantine copy. |
| `quarantine-docker` | Images, one repository per product. | The intake job. | Vetting reads. The promote job reads and deletes. | Promotion copies an image out by digest, then deletes the quarantine copy. |
| `approved-raw` | Promoted files at `sha256/<hex>/<name>`, each item's approved record, and an RPM's vendor key. It is write-once. | The promote job, with the `promotion` account. It adds and reads. | Bundles read it. Vetting may read it, for scan databases only, and never write. | Nothing leaves. A hash, once approved, always names the same bytes. |
| `approved-docker` | Promoted images, and OpenShift sets. It is write-once. | The promote job. | Bundles read it. Vetting can't read it. | Nothing leaves. |

The rows come from two as-built pages. [Page 03](../03-as-built/03-crossing-1-and-intake.md) covers intake and quarantine. [Page 07](../03-as-built/07-promote.md) covers approved and the access map.

## The key point: vetting moves nothing

Vetting reads quarantine and changes nothing in Nexus. It writes its verdict, its per-file records, the reviewer page and each image's `secrets.json` to the `vetting` branch in git. The full SBOMs and scans go to job artifacts.

That split is on purpose. A scanner can be fooled and write a bad report. It still can't put a file into approved, because it has no right to write there.

Promotion is the only step that moves content to approved. It runs as its own job, under its own account, and acts on the decision vetting wrote. The steps for one item are:

1. Read the record and check the bytes against its hash.
2. Copy the file to `approved-raw` at the same path, or the image to `approved-docker`. An RPM also brings its vendor key to `approved-raw` at `sha256/<key hex>/gpg-key.asc`, so a bundle never reads quarantine.
3. Read the copy back and compare.
4. Write the record, with an `approval` block, to `approved-raw`.
5. Add an entry to the approved index in git.
6. Delete the quarantine copy, last.

A crash before the last step leaves the item in both places, never in neither. The next run finishes the job.

## What happens to each outcome

| Outcome | What it means | Where the bytes are |
|---|---|---|
| Rejected at intake | A check on the whole drop failed. | They stay in `intake-raw` for 7 days, so someone can look. |
| Loaded at intake | The drop passed every check. | The job copies them to quarantine. After the ledger record is pushed, the job deletes them from `intake-raw`. |
| `PROMOTED` | The item moved and was checked. | In approved. The quarantine copy is deleted. |
| `ALREADY_APPROVED` | Approved already holds the same bytes. | The job deletes only this drop's quarantine copy. |
| `KEEP` | Another drop that isn't vetted yet needs the same file. | The quarantine copy stays. That drop's own promotion deletes it later. |
| `WAITING` | The item needs a person to approve it. | Still in quarantine. |
| `REFUSED` | An approver refused it. | Still in quarantine, with a refusal entry in the index. |
| Rejected or blocked in vetting | A check failed, or the policy blocks the item. | Still in quarantine. The record says why. |
| `PURGED` | A rejected, blocked or refused item is older than the review window. | Deleted from quarantine. A removal record in the index names the hash. |

The intake stores a file once per hash, which is why `KEEP` exists. Two drops can list one file, and the first to promote must not delete the other's copy.

The review window for `PURGED` is 30 days by default. It keeps quarantine from growing with no limit.

In the lab, a drop rejected at intake is deleted after 7 days. Its ledger record stays. The 7 days is a setting, so production can choose a longer window ([page 03](../03-as-built/03-crossing-1-and-intake.md)).

## Two special cases

**OpenShift sets move whole.** OpenShift content crosses as archive files that a target can't use as files. The approve job runs a mirror step on the whole vetted set and pushes the images into `approved-docker`. It never moves one archive alone, because half a set is useless to a target. It writes the set's files to `approved-raw` only after every image digest checks out. Every OpenShift archive needs a person's approval, so there is no automatic path ([page 07](../03-as-built/07-promote.md)).

**A deleted image may linger.** Deleting a quarantine image leaves its layers on disk. A Nexus cleanup task, "Docker - Delete unused manifests and images", runs at 02:25 UTC and frees them. Until then, the registry can still serve the deleted digest. The job notes this on the `PROMOTED` line. It is not a fault.

> **Not yet proven.** The lab shows the cleanup task exists, but not yet that it frees disk space. The comparison of disk use before and after the 02:25 and 02:30 tasks is still pending ([page 07](../03-as-built/07-promote.md)).

## Where to go next

- [03 Crossing 1 and the intake](../03-as-built/03-crossing-1-and-intake.md) covers the write-only intake, the hourly job and the ledger.
- [04 The vetting re-check](../03-as-built/04-vetting-recheck.md) covers what vetting reads and where its reports go.
- [07 Promotion](../03-as-built/07-promote.md) covers the six steps, the outcome codes and OpenShift sets.
- The glossary explains [quarantine](../06-reference/glossary.md#quarantine), the [approved store](../06-reference/glossary.md#approved-store), a [drop](../06-reference/glossary.md#drop) and the [ledger](../06-reference/glossary.md#ledger).
- [The whole path](02-the-whole-path.md) shows where this fits among all the stages.
- [14 From the internet to the approved store](../02-design/14-from-the-internet-to-the-approved-store.md) explains why there is one drop per kind. It also follows content from the vendor to this point and beyond.
