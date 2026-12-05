# 14. From the internet to the approved store

This page does two jobs. It records why content crosses in one [drop](../06-reference/glossary.md#drop) per kind. It also follows that content, step by step, from a vendor on the internet to the [approved store](../06-reference/glossary.md#approved-store).

It is for designers, reviewers and compliance readers. You do not need the other pages first. It follows [03 content pipelines](03-content-pipelines.md), which has the short version of the drop rule.

Read [A drop's path through Nexus](../01-overview/05-a-drop-through-nexus.md) for a short tour of the Nexus repositories. Read this page for why drops are shaped as they are, and for the steps before Nexus.

## What a drop is

A drop is one folder of checked files, their records and a hash list. One acquire job makes it for one kind of content. The DMZ pushes it to the vetting enclave.

```text
drop-20261124-57-rpm/
  content/<kind>/...        the vendor files, already checked in the DMZ
  records/<kind>/...json    one acquisition record per file or image
  evidence/<kind>/<name>/   the vendor's proof that the job checked
  SHA256SUMS                the closed list of every file, uploaded last
```

`SHA256SUMS` does two jobs. It [seals](../06-reference/glossary.md#seal) the drop, because the intake ignores a drop until the file is there. It is also the closed list. A file it does not name rejects the drop.

There are six kinds of content. They are images (`oci`), RPMs (`rpm`), raw files (`raw`), scanner feeds (`feed`), OpenShift content (`ocp`) and the DMZ catalog (`catalog`).

## The decision: one drop per kind

### The first rule

At first, a run made one drop. Every acquire job uploaded its part. A seal job then ran, but only if every acquire job had passed. It joined the part lists and uploaded `SHA256SUMS` last.

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    oci["acquire oci"]
    rpm["acquire rpm"]
    raw["acquire raw<br/>feeds too"]
    ocp["acquire ocp<br/>registry is down"]
    seal["one seal job<br/>needs every part"]
  end
  oci --> seal
  rpm --> seal
  raw --> seal
  ocp -. "failed" .-> seal
  seal -. "no seal, so nothing crosses" .-> in["intake"]
```

*The first shape. One failed job means no seal, so no content crosses that run.*

The rule was an operating choice. It was never a security control. It said that a drop holds everything the catalog asked for on that run.

### What went wrong

The rule worked while three small jobs always passed together. Then the OpenShift job joined. It depends on things the others do not. These are Red Hat's registry, a Red Hat credential that can be revoked, and the oc-mirror tool.

Under the first rule, any of these failures meant no drop at all that run. That held back RPM patches, images and files that had nothing to do with OpenShift.

The real risk was the scanner feeds. An unrelated vendor outage would hold back the malware signatures and vulnerability databases that vetting relies on. Nothing would be lost, only delayed. But a delay in the feeds delays all vetting.

### Two rules, and only one is about security

There are two all-or-nothing rules. They protect different things, and they can change separately.

| | Completeness rule | Integrity rule |
|---|---|---|
| Where | The DMZ, at the seal | The intake job in the vetting enclave |
| The rule | Seal only if every acquire job passed | Load the whole drop or none of it |
| Protects | That a drop holds everything asked for | That nothing tampered with, partial or swapped is loaded |
| Is it security? | No | Yes |

The integrity rule stays as it is. Vetting finds content only through a drop's index. A half-loaded drop could pass for a whole one. The completeness rule was the one to decide on.

### The options

| Option | What it means | Verdict |
|---|---|---|
| A. Keep one drop per run | Every drop needs every part. | Rejected. One vendor's outage stops every kind of content. |
| B. One drop of what passed | The seal runs even after a failure and lists only the parts that passed. | Rejected. A failed job may already have uploaded files. The intake then rejects the whole drop for an unlisted file. Fixing that would weaken the integrity rule. |
| C. One drop per kind | Each acquire job seals its own drop. | Chosen. |
| D. A core drop, plus one for OpenShift | The core kinds keep the first rule. OpenShift crosses alone. | Rejected. It is option C for one kind, with more special cases to explain. |

Joe chose option C on 2026-11-24. His reasons were two. The costs listed for C are differences, not drawbacks. And he prefers the asynchronous way, where each kind is acquired, sealed and dropped on its own.

Two choices followed the same day. Scanner feeds became a kind of their own, so a bad raw file cannot hold them back. The DMZ catalog also crosses as its own drop. That makes six kinds.

### The chosen shape

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    oci["acquire oci"] --> s1["seal oci"]
    rpm["acquire rpm"] --> s2["seal rpm"]
    raw["acquire raw"] --> s3["seal raw"]
    feed["acquire feed"] --> s4["seal feed"]
    ocp["acquire ocp<br/>registry is down"] -. "failed" .-> s5["no seal for ocp"]
    ctl["acquire catalog"] --> s6["seal catalog"]
  end
  s1 -->|"drop oci"| in["intake"]
  s2 -->|"drop rpm"| in
  s3 -->|"drop raw"| in
  s4 -->|"drop feed"| in
  s6 -->|"drop catalog"| in
  in --> job["intake job<br/>each drop on its own,<br/>still all or nothing"]
```

*The chosen shape. A failed kind loses only its own drop. The other kinds cross on the same run.*

Each job seals its own drop. A pin counts as sent only when its own drop is sealed. A failed kind marks nothing, so the next good run sends every pin not yet sent.

This happened in the lab. On 2026-11-28 the `ocp` job failed on a dropped read from Red Hat's download network. The catalog drop of the same pipeline still crossed and loaded. The `ocp` pin went again in the next run.

### What it costs

- **More drops.** A run makes up to six drops, so the ledger holds several records for one run.
- **Split arrivals.** One catalog change that touches two kinds may arrive in two drops, maybe on different runs. The design makes this safe. Vetting judges each item on its own. The bundle builder resolves by hash, never by drop. If a needed kind has not crossed, the build fails and names the missing product. That is a signal, not a fault.
- **A size budget per drop.** The 25 GiB budget applies to each drop, not each run. The catalog drop skips it.
- **One change at the intake.** The intake job's drop-name pattern had to accept a kind suffix. Without it, these drops would be treated as strays.
- **Duplicate OpenShift bytes.** An OpenShift archive changes its bytes on every run. Quarantine cannot share it between drops, so a resend adds its full size again.

> **Not yet proven.** The lab's first full run sent about 12 GiB. Production is expected to move several terabytes. How well the per-kind drops, their budgets and the hourly intake scale to that size is not shown.

## The whole path

The picture shows the path for all six kinds. Solid arrows move content. Dotted arrows carry records and decisions. The numbers match the walk-through below.

```mermaid
flowchart LR
  NET["Vendor sources on the internet<br/>images, packages, files, feeds,<br/>OpenShift content"]

  subgraph DMZ["DMZ: untrusted, holds no signing keys"]
    CAT["1. DMZ catalog<br/>says what to fetch"]
    LED["Sent ledger<br/>pins already sent"]
    subgraph JOBS["2 and 3. Acquire jobs: each checks, packs and seals its own drop"]
      oci["oci<br/>images"]
      rpm["rpm<br/>packages"]
      raw["raw<br/>files"]
      feed["feed<br/>scanner databases"]
      ocp["ocp<br/>OpenShift"]
      ctl["catalog<br/>the catalog itself"]
    end
  end

  subgraph VS["Vetting enclave: no route to the internet"]
    IN["4. Intake<br/>write-only for the DMZ"]
    JOB["5. Intake job, hourly<br/>checks the whole drop"]
    REJ["Rejected drop<br/>kept 7 days, reason recorded"]
    DL["Drops ledger<br/>one record per drop"]
    Q["Quarantine<br/>nothing trusted yet"]
    CIMP["6. Catalog import job"]
    VCAT["Enclave catalog<br/>import merge request,<br/>a person merges"]
    VET["7. Vetting<br/>re-check, scan, catalog match"]
    VB["Verdicts and records<br/>in git"]
    DEC{"8. Decision<br/>per item"}
    PERSON["A person approves<br/>or refuses"]
    STAY["Stays in quarantine"]
    PROM["9. Promotion<br/>copy by hash, read back"]
    AP["Approved store<br/>write-once"]
  end

  NET -->|"2. fetch from the pinned source"| JOBS
  CAT -->|"1. a merge starts a run"| JOBS
  LED -.->|"skip pins already sent"| JOBS
  JOBS -.->|"3. record pins after the seal"| LED
  JOBS ==>|"4. one-way push, one drop per kind"| IN
  IN --> JOB
  JOB -->|"5. every check passes"| Q
  JOB -->|"any check fails"| REJ
  JOB -.->|"every drop, any outcome"| DL
  DL -.-> CIMP
  CIMP -->|"6. catalog drop only"| VCAT
  Q -->|"read only"| VET
  VCAT -.->|"reviewed pins"| VET
  VET -->|"7. write"| VB
  VB -.-> DEC
  DEC -->|"auto"| PROM
  DEC -->|"approval"| PERSON
  PERSON -->|"approved"| PROM
  PERSON -->|"refused"| STAY
  DEC -->|"blocked"| STAY
  Q -->|"bytes"| PROM
  PROM -->|"9. approved items only"| AP
```

Content moves in four hops. It goes from the vendor to the DMZ. Then it crosses to quarantine, reaches a decision, and lands in the approved store. Each hop has a different owner and a different set of checks. No hop trusts the one before it.

> **Not yet proven.** The design puts an egress proxy with a per-vendor domain allowlist in the DMZ. The lab has no such proxy. Its acquire host can reach more than the catalog's sources. Production would limit it to the vendor sources.

## The walk-through

Each step says what moves, what checks it, what record is written and where, and what happens on failure. The lab's names are in brackets.

### 1. The catalog says what to fetch

- **What moves.** Nothing yet. People write a [catalog](../06-reference/glossary.md#catalog) entry for each product. Each entry is an exact [pin](../06-reference/glossary.md#pin), such as a version or a digest, plus the vendor's check.
- **What checks it.** A second person reviews the merge request. Validators reject a floating source. The merge needs a passing pipeline. A merge to the catalog's `main` starts an acquire run. A nightly run is the safety net.
- **The record.** The merge request and its history, in the DMZ GitLab.
- **On failure.** A bad entry cannot merge, so it never reaches an acquire job.

### 2. Each acquire job fetches one kind from its source

- **What moves.** Each of the six jobs fetches its own kind from the source its pin names. A job first reads the sent ledger and skips pins already sent. A kind with nothing new sends no drop. Feeds have no pin, so they are never skipped.
- **The route.** In the design, the fetch goes through the DMZ's egress proxy. The proxy allows only listed vendor domains. See the note under the picture.
- **What checks it.** The job checks the vendor's own proof before it keeps a file. That is a signature, a key fingerprint, a digest or a published hash. Each job runs in a fresh container. The [DMZ](../06-reference/glossary.md#dmz) holds no signing keys.
- **The record.** One acquisition record per file or image. It holds the source, digest, check method and result. Image and RPM drops also carry the vendor evidence the job checked.
- **On failure.** A failed check stops that file. Its kind's drop is never sealed. The ledger does not mark the pin as sent, so the next run tries again. The other kinds are not affected.

### 3. The job checks, packs and seals its own drop

- **What moves.** The checked files, their records and evidence are packed into one drop for the kind. The job uploads the files and then uploads `SHA256SUMS` last.
- **What checks it.** The job checks the 25 GiB size budget first. It seals only when Nexus's stored hashes match the list. A retry of an upload gets a refusal, so a sealed drop cannot gain files.
- **The record.** `SHA256SUMS` in the drop. After the seal, the job writes a file to the sent ledger. That is the `sent` branch of the DMZ's `acquire` project, one file per sealed drop.
- **On failure.** Over the budget, or a failed kind, means no seal. Parts that did upload sit unsealed and are deleted after 24 hours. If the ledger write fails, the next run sends those pins again. That is a duplicate, never a loss.

### 4. The drop crosses the one-way, write-only intake

- **What moves.** The sealed drop moves from the acquire host to the intake. This is [crossing 1](../06-reference/glossary.md#crossing). The DMZ opens the connection, and nothing flows back.
- **What checks it.** The firewall allows one flow. A gateway in front of Nexus passes only an upload to one path with the right login. The DMZ account can add files. It cannot read, list, change or delete.
- **The record.** The gateway's access log. Every minute, a logger turns it into one summary per drop. It holds the sender's address and the uploads accepted and refused.
- **On failure.** The gateway refuses anything else before Nexus sees it. A second upload of a path is refused. A drop without `SHA256SUMS` is ignored until it expires.

### 5. The hourly intake job checks the whole drop

- **What moves.** The intake job runs inside the enclave, once an hour. It takes each sealed drop and either loads all of it into [quarantine](../06-reference/glossary.md#quarantine) or rejects all of it.
- **What checks it.** The job checks every hash against `SHA256SUMS`. It looks for extra, missing and late files. It checks that the records cover the content one to one. It checks that every upload came from the acquire host, using the gateway's log. It never takes this from the drop.
- **The record.** One record per drop in the drops [ledger](../06-reference/glossary.md#ledger), a branch in the enclave's GitLab. It is written first. Then the intake copy is deleted. A loaded drop also gets an index file in quarantine, written last.
- **On failure.** A failed check rejects the whole drop with every reason recorded. Its bytes stay for 7 days so a person can look. A fault, such as a network error, is not a verdict. The job fails, writes no record and tries again next hour.

### 6. The catalog drop is imported by merge request

- **What moves.** Of the six kinds, only the catalog drop takes this route. The enclave keeps its own reviewed copy of the catalog. The DMZ copy travels in as one git bundle with full history.
- **What checks it.** A job turns the newest loaded catalog drop into a merge request. It runs the enclave's own reviewed tools, never the DMZ's. The new commit must descend from the last one imported. A person reads the diff and merges. The job's token cannot merge.
- **The record.** An import record on the drops branch, and the merge request itself.
- **On failure.** A refused import exits with a warning. The DMZ must then send the catalog again. Vetting does not vet a catalog drop, because the merge request is its review.

### 7. Vetting reads quarantine and writes verdicts to git

- **What moves.** No content moves. Vetting only reads quarantine. It judges each item on its own, inside the enclave, against the reviewed catalog. The DMZ's records say where to look. They are never the proof.
- **What checks it.** Each kind gets the check that suits it. The table below lists them. Every item is also scanned for malware with a database that came through the chain. Images and RPMs get a software list and a vulnerability scan. Each item is matched to the catalog by its own bytes.
- **The record.** A verdict file per drop and a record per file, on the `vetting` branch in git. Each item is `passed`, `rejected` or `not-checkable`. The bulky reports are kept as job artifacts.
- **On failure.** A `rejected` item stays in quarantine, and the rest of the drop is judged on its own. An item the catalog does not name is rejected. A `not-checkable` item is never treated as a pass. A fault writes nothing, and the next run tries again.
- **When it runs.** Vetting runs hourly, 30 minutes after the intake job. It also starts when the enclave's catalog changes. A drop waits, for at most 7 days, while a catalog import is in review.

### 8. A decision is made, by rule or by a person

- **What moves.** Nothing moves. Each item gets a decision from written rules: `auto`, `approval` or `blocked`.
- **What checks it.** A rejected item is `blocked`. An item with a fixable High or Critical finding, a secret, a failed scan or a missing check needs a person. So does every OpenShift archive. The rest are `auto`. Findings inform the rule. They never change a verdict.
- **The record.** The decision, with every reason, in the item's record. An approved item's record also names the person who clicked. An `auto` item's record names the policy.
- **On failure.** A blocked or refused item stays in quarantine. An approval nobody clicks never expires, and it moves nothing.

### 9. Promotion copies to the approved store

- **What moves.** A separate job copies each approved item out of quarantine. It runs under its own identity. Vetting has no right to write to the approved store.
- **What checks it.** The job re-checks the bytes against the record's hash. It copies, reads the copy back and compares. The approved repositories are [write-once](../06-reference/glossary.md#write-once), so a hash, once approved, always names the same bytes.
- **The record.** The item's record, with an `approval` block, stored beside the file. One entry per hash goes in an index in git. The quarantine copy is deleted last.
- **On failure.** A crash before the last step leaves the item in both places, never in neither. The next run finishes the job. Same bytes already approved is not a fault. Different bytes at an approved path stop the run.

After step 9, the bundle builder reads only the approved store. See [06 transfer and import](06-transfer-and-import.md) and the end of [03 content pipelines](03-content-pipelines.md#from-the-intake-to-the-bundle).

## The six kinds of content

| Kind | What it is | Where it comes from | What its drop holds | How it is vetted | Where it lands when approved |
|---|---|---|---|---|---|
| `oci` | Container images | A vendor registry, by pinned digest | Each platform image by digest, a record each, and the vendor evidence | The stored image must link to the pinned index. A signed image is checked offline against the pinned key. Layers are scanned. A software list, a vulnerability scan and a secret scan follow. | `approved-docker`, as `<product>:<first 16 hex digits>` |
| `rpm` | Software packages | A vendor package repository | Packages, the repository metadata, records and the vendor's key | Each package is checked against only the pinned key. The repository metadata is checked. The package's own signed header must match the catalog. Payloads are scanned, then listed and scanned for vulnerabilities. | `approved-raw`, at `sha256/<hex>/<name>`, with the vendor key beside it |
| `raw` | Single files, such as release files | The URL the catalog pins | The file and its record | The bytes are hashed again and compared with the catalog's pin. The file is scanned. | `approved-raw`, at `sha256/<hex>/<name>` |
| `feed` | Scanner databases and malware signatures | The scanner vendors' feed sites | The database files and a record each. It crosses on every run. | The malware signature files are re-hashed and signature-checked. The vulnerability database has an unsigned listing, so it is `not-checkable` and needs a person to approve. | `approved-raw`. Vetting reads the databases back from there. |
| `ocp` | OpenShift content | Red Hat's registry, through oc-mirror | The oc-mirror archive, and one record listing its tar files | The archive is read as a stream and never unpacked. Every blob must hash to its name. Every pinned image and operator version must be present. A person approves every archive. | `approved-docker` under `ocp/<set>`, and `approved-raw` for the set's description file |
| `catalog` | The DMZ catalog | The DMZ GitLab's catalog project | One git bundle of `main`, with full history, and one record | Not vetted. The import merge request is its review. | The enclave's catalog `main`, by merge. It never goes to the approved store. |

An OpenShift pass is weaker than an image pass. The catalog pins only the index, so some images in an archive are counted but not checked one by one.

## Why the path has this shape

- **The DMZ is never trusted.** It faces the internet, so it can seal anything. Its checks save time. Vetting repeats each one against reviewed pins that the DMZ cannot forge.
- **The seal proves arrival, not origin.** It shows a drop arrived as the DMZ sealed it. It cannot show that the vendor made the content. That is why step 7 exists.
- **Two checks, two owners.** The intake asks "did it arrive whole?" Vetting asks "is it good?" A fault in one does not block the other.
- **Bytes and decisions live apart.** Nexus holds the bytes. Git holds the verdicts and the approvals. A fooled scanner can write a bad report. It still cannot put a file in the approved store.
- **Late arrivals are expected.** Each kind moves on its own, so a bundle may wait for a kind that has not yet crossed. The failure names the product. It is not treated as a fault.

## What the lab built

**Built.**

- One drop per kind, with the sent ledger, a `RESEND` setting and the catalog drop. The integrity rule is unchanged. See [DMZ acquire](../03-as-built/02-dmz-acquire.md) and [crossing 1 and the intake](../03-as-built/03-crossing-1-and-intake.md).
- The write-only intake, the hourly intake job and the drops ledger. A drop loads whole or is rejected whole.
- Vetting with a re-check, a malware scan, a catalog match, reports and a decision for each item. See [the vetting re-check](../03-as-built/04-vetting-recheck.md).
- Promotion by hash into write-once repositories, with a person approving where the rules ask. See [promotion](../03-as-built/07-promote.md).
- One real vendor patch went from a catalog merge request to the approved store on 2026-12-04. A person approved the items that the rules held back.

**Changed while building.**

- The lab started with four kinds, not six. Feeds and the catalog became kinds of their own on 2026-11-24.
- The DMZ has no egress proxy. The acquire host reaches the internet directly, and the lab's firewalls limit only what it can reach inside the lab.
- The firewall between zones is a firewall on each host, not a separate appliance. The crossing is a network push into a write-only intake. The design chose that over a data diode on 2026-11-21 (see [phases and gates](../07-roadmap/01-phases-and-gates.md)).
- Vetting starts hourly and when the enclave's catalog changes. The design also allows a start when a drop loads. The lab has no such trigger.
- Approval is a manual job that only listed approvers may run. Production would use protected environments with required approvers.
- Rejected drops are deleted after 7 days. Production should keep them longer, under the incident process.

**Planned for Phase 2 or 3.** Promotion and bundle keys in a hardware module, with signed vetting records (Phase 2). Watching and narrowing the one DMZ flow into the enclave (Phase 3). See [phases 2 and 3](../07-roadmap/03-phase-2-and-3.md).

**Not planned.** A data diode at crossing 1. Vetting inside the DMZ. A single drop per run that needs every part.
