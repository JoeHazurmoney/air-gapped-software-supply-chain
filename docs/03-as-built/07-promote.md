# 07. Promotion to the approved store

Stage five, first half: the promote stage of the vetting pipeline on vet-git01. It moves content that vetting passed from the [quarantine](../06-reference/glossary.md#quarantine) repositories to the [approved](../06-reference/glossary.md#approved-store) ones, and checks every move by hash. It keeps an index of what is approved and tells the manifests project about new arrivals. It sits between the vetting re-check (page [04](04-vetting-recheck.md)) and target A's store (page [06](06-target-a-store.md)). Signing is not built yet. OpenShift content is the exception to "copy by hash". It moves as a whole set (see "OpenShift sets").

For the whole path through Nexus, see [A drop's path through Nexus](../01-overview/05-a-drop-through-nexus.md).

## What it's for

Vetting decides what is safe, and promotion acts on that decision. Bundles read only from the approved store, so nothing reaches a target unless it was promoted first.

Promotion is its own job, under its own identity, for one reason. A scanner can be fooled into writing a bad report. It must not be able to put a file into approved, so the vetting job cannot write there. Only the promote jobs do.

Three questions drive the design:
- **Where is this hash?** Each approved file sits at a path built from its SHA-256. Anyone can find it, and its vetting record, from the hash alone.
- **Did a person look when one was needed?** An item with decision `auto` moves at once. An item with decision `approval` waits for one click by a named approver.
- **Can approved content change?** No. The approved repositories refuse a second upload of a path. A hash, once approved, always names the same bytes.

Promotion never judges an item. It acts on the decision that the policy step (P1-F4-S7) wrote into each record. A `blocked` item never moves.

## How it works

```mermaid
flowchart LR
  subgraph VS["vet-store01, Nexus"]
    QR["quarantine-raw<br/>quarantine-docker"]
    AR["approved-raw<br/>approved-docker<br/>no overwrite"]
  end
  subgraph VP["vet-git01, vetting pipeline"]
    VD["vet-drops<br/>vetting user<br/>writes records and decisions"]
    PA["promote-auto<br/>promote-job runner<br/>promotion user"]
    FU["follow-up<br/>starts a child pipeline"]
  end
  subgraph CH["child pipeline, built after the decision"]
    PM1["propose-manifests-auto"]
    AP["approve-promotion<br/>manual, approvers only"]
    RF["refuse-promotion<br/>manual, approvers only"]
    PM2["propose-manifests-approved"]
  end
  IX["supply-chain/promotions<br/>the index and the refusals"]
  MF["supply-chain/manifests<br/>the manifests bot"]
  QR -->|"read, delete last"| PA
  PA -->|"purge: removal record first,<br/>then delete"| QR
  VD --> PA
  PA -->|"copy, read back, compare"| AR
  PA -->|"index entry, per hash"| IX
  PA --> FU
  FU --> PM1
  FU --> AP
  FU --> RF
  AP -->|"same move,<br/>approver named"| AR
  AP --> PM2
  RF -->|"refusal entry"| IX
  PM1 -->|"PROMOTED_COMMIT"| MF
  PM2 -->|"PROMOTED_COMMIT"| MF
  VD -. "read only, scan databases" .-> AR
```

![The child pipeline of vetting pipeline 848: refuse job run, approve job unplayed, manifests trigger done](img/07-promote-pipeline.png)

*The child pipeline 859, started by vetting pipeline 848 on 2026-11-29. `approve-promotion` still waits. `refuse-promotion` already ran, and `propose-manifests-auto` started manifests pipeline 860.*

**The stage.** Two vetting pipeline jobs matter here. `vet-drops` writes records and decisions. `promote-auto` runs right after it, on its own locked runner with the tag `promote-job`. Both share the resource group `vetting`, so they never run together. `promote-auto` also runs when `vet-drops` failed, because a fault in one drop must not stall promotion of the others. It reads only records that are already pushed, and checks each one.

**What `promote-auto` does.**
1. It lists every record on the `vetting` branch and picks the `auto` items that are not finished. "Finished" means indexed, with the quarantine copy gone or kept on purpose. So a fault in one run is caught up in the next.
2. It moves each one (see below).
3. It lists the `approval` items in `waiting.json`, with the reasons.
4. It purges old rejected, blocked and refused items from quarantine (see "The purge").
5. It writes `follow-up.yml`, `waiting.json` and `promote-report.json`, even after a fault.

**The child pipeline.** GitLab CE can't show a manual job only when it is needed. So `promote-auto` builds a child pipeline once it knows the answer, and the `follow-up` job starts it.
- If anything promoted, the child has `propose-manifests-auto`.
- If items wait, it has `approve-promotion`, `refuse-promotion` and `propose-manifests-approved`.
- If neither, it has one `nothing-to-do` job, because GitLab refuses a pipeline with no jobs.

`follow-up` does not wait for the child, and the two manual jobs are `allow_failure`. So the vetting pipeline ends after `promote-auto`. The catalog's pipeline waits on vetting, and must not wait for a person's click. The child's jobs get `waiting.json` from the parent with `needs: pipeline`.

**One item's move.** Each step checks before it acts, so a re-run resumes after a crash.
1. **Read.** It reads the vetting record at the commit vetting pushed, and checks it against the record schema. An `auto` run promotes only a `passed` item. An approve run also takes a `not-checkable` item. The decision must be `auto` or `approval`. The bytes must hash to `subject.sha256`.
2. **Copy.**
   - A file goes to `approved-raw` at `sha256/<hex>/<basename>`, the path it had in quarantine.
   - An image goes to `approved-docker` as `<product_id>:<first 16 hex>`, with `skopeo copy --preserve-digests`. Each platform manifest is copied on its own, as the intake stores them.
   - An RPM also brings the vendor key vetting checked it against, to `approved-raw` at `sha256/<key hex>/gpg-key.asc`. A bundle needs the key and must not read quarantine.
3. **Read back and compare.** A file is fetched again and hashed. An image's manifest must hash to its digest, and every blob must answer a `HEAD`.
4. **Record.** The job adds an `approval` block to the record and stores it at `records/sha256/<hex>/<drop>.<path-hash>.json` in `approved-raw`.
5. **Index.** It commits one entry for the hash to the `promotions` project. A later drop with the same hash adds itself to the entry's `seen` list.
6. **Delete.** Last, it deletes the quarantine copy by its asset id, after checking the asset's hash. For an image it deletes the quarantine-docker component. A crash before this step leaves the item in both places, never in neither.

**What the job says.** Each line is `CODE <12 hex digits> <detail>`, and the same lines go to `promote-report.json`.
- **`PROMOTED`**: the item moved and was checked. It may end with a note that the quarantine registry can still serve the digest until the 02:25 UTC cleanup. That is no fault (see "The docker cleanup").
- **`ALREADY_APPROVED`**: the approved path already holds the same bytes. The job stores this drop's own record, adds the drop to `seen`, and deletes this drop's quarantine copy. The same bytes under another file name count too, so a resend can't fail this way.
- **`KEEP`**: a quarantine copy stays, because another drop that is not vetted yet lists the same file. The intake stores a file once per hash. That drop's own promotion later finds "already approved" and deletes the copy.
- **`WAITING`**: the item needs a person. It is still in quarantine.
- **`REFUSED`**: an approver refused it. It stays in quarantine for the review window, with a refusal entry.
- **`PURGED`**: a rejected, blocked or refused item left quarantine after the review window. Its removal record is in the index.
- **`STALE`**: the item's record changed after the waiting list was made. The approver did not see what is there now. Nothing moves for it.
- **`PLAN`**: a dry run says what it would do and writes nothing.
- **OpenShift sets** log `MATCH`, `EXEMPT`, `MATCHED` and `ORPHAN` too. Their faults are in "OpenShift sets".
- **Item faults** stop that item only, and the job exits 1 at the end: `RECORD_INVALID`, `HASH_MISMATCH`, `READBACK_MISMATCH`, `NOT_PROMOTABLE` and `FAULT`. Nothing is deleted for that item, and the next run tries it again. `NOT_PROMOTABLE` also covers an approved record that is already stored with other content or another decision than the new record.
- **Run faults** stop the job at once, with exit 1: `NOT_AN_APPROVER`, `APPROVER_MISMATCH` and `BAD_CONFIG`. So does `APPROVED_DIFFERS`, which means different bytes at an approved path, or a stored record that is not valid.

**The purge.** Rejected content must not pile up in quarantine, so the `auto` run ends with a purge. It is story P1-F5-S3.
- **The rule.** A quarantine copy goes when every record of its hash is dead and the newest is old enough. A record is dead when its verdict is `rejected`, its decision is `blocked`, or a refusal covers it.
- **The window.** `PROMOTE_REJECTED_DAYS` sets it in whole days. The default is 30. The age runs from `vetted_at`, or from `refused_at` for a refused item.
- **What it keeps.** It keeps a hash with any record that could still move or that waits for a person. It keeps a hash in the approved index. It logs `KEEP` when an unvetted drop lists the copy.
- **A record with no decision is kept.** Nobody ruled on it. The lab holds such records from before the policy step existed, and most of them passed.
- **Record first, then delete.** The job pushes `removed/sha256/<xx>/<hash>.json` to the promotions index. Only then does it delete the copy. A failed push leaves the bytes.
- **What the record says.** It names the hash, the kind, the window used and the pipeline. It lists each dead record with its reason and code.
- **A re-run is safe.** A copy that outlived its record is deleted, and nothing new is written. A purge adds nothing to `promote.env`, so no manifests trigger starts.
- **Only this job can do it.** It holds the one account that can delete from quarantine. The vetting job's account stays read-only.

**The approve and refuse jobs.** `approve-promotion` takes exactly the items in `waiting.json`. It reads each record again from the head of the `vetting` branch, and an item whose record changed is `STALE`. `refuse-promotion` writes a refusal entry for each item and moves nothing. The environment variable `PROMOTION_SKIP` lets a person leave named items alone. Not clicking acts like refusing, but writes no refusal entry.

**A record that is already stored.** If a crash left the approved record in place, the next run compares content fields only. These are the subject, the drop, the path, the product, the checks and the decision. Pipeline ids, times, tool versions, notes and the policy commit may differ after a re-vet. The same content adopts the stored record, so the first approval stays. A different decision or different checks is an item fault. A stored file that is not a valid approved record stops the run. For an `approval` item, it names the person who clicked, with their login and id, and the pipeline and job. For an `auto` item, it names the policy commit instead, because no person approved it. The record schema was changed to allow that.

**The approver gate in GitLab CE.** CE has no protected environments, which need Premium, so the gate has two parts.
- Only a Maintainer can run a manual job on the protected `main` branch of the vetting project.
- The job asks GitLab who started it, and stops with `NOT_AN_APPROVER` if that person is not on the approver list.

**Who clicked, and why not the job variables.** A variable set on a manual job outranks GitLab's own variables. A Maintainer could set `GITLAB_USER_LOGIN` to an approver's name, so the job never trusts it. Some other inputs still come from job variables: the job link, the CA file and the job token. [#144](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/144) tracks them.
- The job calls `GET /api/v4/job` with its job token. The answer holds `user.username` and `user.id`. The gate and the record both use those two values.
- If `GITLAB_USER_LOGIN` or `GITLAB_USER_ID` is set and differs from the API, the job stops with `APPROVER_MISMATCH`. Nothing moves.
- If the call fails or names no user, the job stops with `BAD_CONFIG`. It fails closed.
- The API address is pinned in `promotion.json`, not read from `CI_API_V4_URL` or `CI_SERVER_URL`. A job variable can't point the token elsewhere. The call follows no redirect.
- The approver list is in the same file, on the vetting project's protected `main`. The lab playbook renders it from `promotion_approvers`, and the seed update delivers it by merge request. The old `PROMOTION_APPROVERS` variable is gone, and `promotion_job.yml` deletes it if it finds one.

The three promotion secrets are CI variables with the environment scope `promote/*`. `vet-drops` has no environment, so GitLab never gives them to it.

```mermaid
flowchart TB
  subgraph G["GitLab vet-git01, project supply-chain/vetting"]
    VJ["vet-drops<br/>no environment"]
    PJ["promote jobs<br/>environment promote/auto, promote/approved, promote/refused"]
  end
  subgraph N["Nexus vet-store01"]
    QR["quarantine-raw, quarantine-docker"]
    AR["approved-raw, approved-docker<br/>no overwrite"]
  end
  VJ -->|"vetting user: read"| QR
  VJ -->|"vetting user: read only, scan databases"| AR
  PJ -->|"promotion user: read, delete"| QR
  PJ -->|"promotion user: add, read"| AR
  PJ -->|"promotion-bot: push"| IX["supply-chain/promotions"]
```

**The manifests trigger.** After a promotion, a job in the child pipeline triggers `supply-chain/manifests` on `main`. It passes `PROMOTED_COMMIT` (the index commit) and `PROMOTED_FROM` (the URL of the vetting pipeline). The manifests bot decides whether a manifest now has all its content. The trigger jobs are `allow_failure`, so the manifests project can lag behind.

**The docker cleanup.** Deleting a quarantine image leaves its layers on disk. A Nexus task, "Docker - Delete unused manifests and images" (`repository.docker.gc` on `quarantine-docker`), runs at 02:25 UTC. It runs before the 02:30 compact. The 01:40 to 02:35 quiet window covers it (see [05](05-lab-and-operations.md)); the bundle build's own start rule ends at 02:20.

**A deleted image may still answer until then.** Nexus can serve a deleted manifest by digest until that task runs. Suppose the asset search finds nothing but the registry still answers. If the approved copy is read back and checked, the job treats the image as gone. It adds a note to the `PROMOTED` line. It is no fault, and no red job. A later run finds nothing to delete.

![The approved-raw repository in Nexus, with a promoted file under its hash and the records folder](img/07-approved-raw.png)

*Nexus browse of `approved-raw` on 2026-11-29. Each promoted file sits under `sha256/<hex>/`. The `records/` folder holds each item's approved record.*

## OpenShift sets (P1-F5-S2)

OpenShift content crosses as `mirror_*.tar` archives, but a target needs the images in a registry. So the approve job runs oc-mirror's disk-to-mirror step on a vetted set of archives. It pushes the images into `approved-docker`, with no internet. The story issue is [#147](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/147).

```mermaid
flowchart LR
  subgraph VS["vet-store01, Nexus"]
    QR["quarantine-raw<br/>the archives"]
    AD["approved-docker<br/>ocp/set12/..."]
    AR["approved-raw<br/>ocp/set12/set.json, isc.yaml,<br/>cluster-resources/"]
  end
  subgraph AP["approve-promotion job, promote-job runner, vet-tools image"]
    DL["download and hash<br/>each archive"]
    CK["compare the ISC,<br/>run oc-mirror d2m"]
    DG["check every digest"]
  end
  IX["supply-chain/promotions<br/>one entry per archive"]
  QR --> DL --> CK -->|"push"| AD
  AD -->|"read back"| DG
  DG -->|"write only after every digest answers"| AR
  AR --> IX
  IX -->|"last: delete the quarantine copies"| QR
```

**Approve only.** Every OpenShift archive gets the decision `approval`, because the policy says an archive nobody scanned needs a person. An `auto` run lists the set as waiting and never moves it. A record with the decision `auto` is refused as `NOT_PROMOTABLE`.

**The waiting list names every archive.** The approver sees one set, because its archives share one item path. But `waiting.json` lists each archive with its record path and hashes, and the approve job needs all of them. A set listed only once stays `WAITING`.

**What the job does.** Routing is by group, in `run_chosen`, so a set never moves one archive at a time. A lone `ocp-archive` record that reaches the single-item move is `NOT_PROMOTABLE`.
1. **Records.** Every archive has an `approval` record that passed or was not checkable. The acquisition record, the drop's map files and the records name the same archives.
2. **Namespace.** The set's folder is `ocp/<set12>`. `<set12>` is the first 12 hex of the SHA-256 of the archive hashes, sorted and joined with newlines. The job first looks for a `set.json` in `ocp/<set12>`, `-r1`, `-r2` and so on, up to 20 folders. The lowest one found is the finished set, even if an earlier folder was deleted. If none has one, a folder with images but no `set.json` is logged `ORPHAN`. The job then uses the first folder with no images.
3. **Tool.** The oc-mirror in the `vet-tools` image must be the release the catalog entry pins. The job reads `/usr/local/share/oc-mirror/release`, because the binary prints only `4.22.0-<build>`.
4. **Download.** Each archive is fetched and hashed in 1 MB blocks.
5. **ISC.** The job builds the image set config from the vet catalog `main`, not from the drop. The pinned config inside each archive must cover it, or the set stops with `ISC_MISMATCH`.
6. **Mirror.** `oc-mirror --v2` runs disk-to-mirror into `approved-docker`. The job strips `REGISTRY_*` and the proxy variables first. The lab CA reaches oc-mirror as `SSL_CERT_FILE`.
7. **Digests.** Every image the DMZ recorded must answer by the hash of its raw manifest. The pinned catalog index and its children are exempt (five digests for this set).
8. **Write.** Only now does the job write `isc.yaml`, oc-mirror's cluster resource files and `set.json` to `approved-raw`. Then it stores each record, writes each index entry and deletes each quarantine copy. The `KEEP` rule still applies.

The work folder is `<tmp>/work/ocp-<set12>`, made fresh for each run and removed at the end. It needs about 10 GiB of writable `/tmp` for one set.

**The exempt digests.** The DMZ recorded 30 digests, and only 25 answer after the push. oc-mirror does not mirror the pinned operator catalog index. It builds a filtered copy and pushes that. So the pinned index and its four child manifests never appear. That makes five for this set. The rule in the code is wider. A recorded digest of the catalog repository that doesn't answer is exempt. The job doesn't check that it is a child of the pinned index. A missing digest in any other repository is a fault. So is wrong bytes under a recorded digest, anywhere. The pinned entry in `set.json` gets a `pushed_digest`, the digest of the filtered copy that does answer. The log says `EXEMPT` for each of the five.

The filtered copy has four child manifests of its own, and they answer as normal `MATCH` lines. So the job picks the filtered copy: the answering catalog digest that no other answering one lists in its `manifests[]`. Exactly one must remain, or the set stops with `DIGEST_MISSING`.

**What `set.json` holds.** It is `ocp/<set12>/set.json` in `approved-raw`, with the schema `catalog/schema/ocp-set.schema.json`. The job checks it against the reviewed catalog's copy before writing it.
- The set: `set12`, `product_id`, `drop`, `namespace`, `oc_mirror_version`, and every archive with its name, hash and size.
- `isc`: the path and hash of the image set config the job used.
- `images`: each recorded image with its `source`, its recorded `digest` and its `approved_ref`, the place where it answers in `approved-docker`.
- `extra`: what oc-mirror pushed that the DMZ did not list.
- `cluster_resources`: the path and hash of each IDMS or CatalogSource file. They name the vetting registry, so they are for reference only. A target makes its own.
- `promoted_at` and `pipeline`: when it was written, and which run wrote it.

Each archive has its own index entry. The entries of one set carry the same `approved` block, which names `set.json`. So a later story that reads the index sees the same `name` for every entry of a set.

**The `.sig` tags stay.** oc-mirror also pushes a `sha256-<hex>.sig` tag for each signature. They are not in the DMZ's list, so they are not checked digests. Tags that `skopeo list-tags` finds with an unrecorded digest go into `extra[]`.

**Set faults.** Each maps onto an item fault the job already counts. The log line carries the job code, and its detail starts with the set code. Every one makes the job exit 1.

| Set code | Job code | When |
|---|---|---|
| `SET_INCOMPLETE` | `NOT_PROMOTABLE` | The records, the acquisition record and the drop's map disagree, or there are no records. Also an archive's record isn't an approval whose verdict is `passed` or `not-checkable`. Or the quarantine copy of an archive is gone and the set isn't in `approved-docker`. |
| `RECORD_INVALID` | `RECORD_INVALID` | A record or `set.json` doesn't fit its schema, or the catalog has no set schema. |
| `HASH_MISMATCH` | `HASH_MISMATCH` | A downloaded archive doesn't hash to its record. |
| `VERSION_MISMATCH` | `FAULT` | The image's oc-mirror isn't the release the catalog pins. |
| `ISC_MISMATCH` | `NOT_PROMOTABLE` | The built image set config isn't covered by the archive's pinned one. Or the archive has none or can't be read. Also the catalog has no OpenShift entry for the product. Or the catalog can't be read, the entry doesn't give a config, or the job has no catalog. |
| `MIRROR_FAILED` | `FAULT` | oc-mirror stopped with an error. |
| `DIGEST_MISSING` | `READBACK_MISMATCH` | A recorded image doesn't answer by its digest. |

Nothing is written to `approved-raw`, the index or quarantine before the digest check passes. Tests cover this for the digest, ISC, version, hash and mirror faults.

**No internet.** vet-git01 has no route out. `promotion_checks.yml --tags ocp` runs a container of the job's image there. It shows that the approved registry answers, then that `registry.redhat.io` and `quay.io` don't. A timeout is the pass.

### What was measured

The measurement ran the real archive of `drop-20261128-204-ocp` through oc-mirror on vet-git01 on 2026-11-29. The drop had one archive of 5,253,693,440 bytes (4.89 GiB). The test pushed to `quarantine-docker`, not `approved-docker`, and was cleaned up after.

| | Cap 1,536 MiB | Cap 768 MiB, the job's cap |
|---|---|---|
| Download and hash | 102 s | 120 s |
| Disk-to-mirror | 26 s | 28 s |
| Whole run | 128 s | 148 s |
| `memory.peak` | 1,343 MiB | 774 MiB |
| Program memory (anon), largest sample | 60 MiB | about 19 MiB |
| Out-of-memory kills | 0 | 0 (18,242 reclaim events) |

- **Memory.** The peak is mostly page cache, which the kernel can reclaim. A full run at the job's 768 MiB cap, with no swap, finished with no kill. So `promotion_runner_memory_mb` stays 768. It runs close to the cap, so the first live run records the job's own peak. One kill there raises the cap to 1,024.
- **Disk.** A job needs about 9.8 GiB of `/tmp`: 7.94 GiB for the mirror and 1.84 GiB for oc-mirror's cache. vet-git01 had 79.6 GiB free before the run and 69.8 GiB with the container still there. vet-store01's blobstore had 139.6 GiB free, and the first namespace added 3.7 GiB. A second namespace added almost nothing, because the layers are shared. Space from deleted quarantine copies comes back only after the 02:25 cleanup and the 02:30 compact. Approved-docker has no cleanup task.
- **What oc-mirror pushed.** Four top-level images, and 14 components per namespace once the `.sig` tags are counted. The images are two operator images, `ubi10/ubi-minimal`, and the filtered catalog `redhat/redhat-operator-index`.
- **Names.** oc-mirror drops the registry host and keeps the repository path, so `registry.redhat.io/compliance/openshift-file-integrity-operator-bundle` becomes `ocp/<set12>/compliance/openshift-file-integrity-operator-bundle`. Three-segment names pass through Caddy, and Nexus answers a missing one with its own `NAME_UNKNOWN`.
- **Caveat.** In the 768 MiB run the blobs were already in quarantine, so its push was lighter than a first run.

### Where it stands live

Built, deployed and proven on 2026-11-29 UTC.
- The `vet-tools` image has oc-mirror 4.22.22, pinned by digest `sha256:10f036ce622e...`. Both runners were restarted on it. The promotion cap is still 768 MB.
- The set schema reached the vet catalog by DMZ merge request !38 and import merge request !44. The vetting code followed in merge requests !27, !28 and !29.
- Drop `drop-20261128-204-ocp` was vetted again on the new code. Its record says `approval`, with the reason `NOT_ANALYSED`.
- **The proof run.** Joe ran `approve-promotion` job 742 as `root` at 16:06, with `PROMOTION_SKIP` naming one other waiting item. It took 2 minutes 44 seconds.
  - It logged `ORPHAN` for `ocp/5a6192d2c311`, the folder an earlier try left (below), and pushed the set to `ocp/5a6192d2c311-r1`.
  - 25 digests matched and 5 were exempt: 30, the record's count.
  - `set.json` (26 images, one archive) passed its schema. It sits in `approved-raw` with `isc.yaml` and three cluster resource files.
  - The quarantine search for the archive's hash came back empty.
- `promotion_checks.yml --tags ocp` passed at 16:31, after the run. Its first run failed on a Python interpreter error until commit `8dcd649`. The approved registry answered HTTP 401. `registry.redhat.io` and `quay.io` timed out.
- Free disk after the run: 129.4 GiB on vet-store01's blob store, and 80.4 GiB on vet-git01's `/var`. The job's peak memory was not recorded, because the job doesn't log it. It finished under its 768 MB cap.

**Two bugs found live, and fixed.** Neither wrote a record, an index entry or anything in `approved-raw`.
1. **A new repository looked like an outage.** Job 716 stopped before it pushed. For a repository that doesn't exist yet, skopeo says "repository name not known to registry". The code matched only "name unknown", so it raised a Nexus error. Commit `258a015` added the text, with a test of the live message.
2. **The filtered catalog had children.** Job 732 pushed the set to `ocp/5a6192d2c311`, then failed its read-back with `DIGEST_MISSING`. The code expected one answering catalog digest besides the pin, and found five: the filtered copy and its four children. The tests had never modelled those children. Commit `3a7179f` picks the copy that is no one's child (see "The exempt digests").

Job 732's folder `ocp/5a6192d2c311` stayed in `approved-docker` with 14 components, and job 742 logged it as `ORPHAN`. Joe approved its removal. Its 14 components were deleted through the Nexus API at 16:35 UTC, and the 14 in `-r1` were left alone. `approved-docker` has no docker clean-up task, so only the blobs that `-r1` doesn't share are freed, by the 02:30 compact.

## Key decisions

Joe answered six calls on 2026-11-27 and accepted every recommendation. On 2026-11-28 Joe confirmed two points. A Maintainer who is not an approver must be stopped, and an `auto` approval records the policy.

- **The approval gate is a manual job plus a list (call 1a).** The other options were an MR in the promotions project, or waiting for Premium. One click is simpler, and the record names who clicked.
- **The person comes from the job API, not the job variables (final review, Ruling Y).** The first build trusted `GITLAB_USER_LOGIN` and the `PROMOTION_APPROVERS` variable, and a Maintainer could set both on a manual job. The list now lives in a committed file, and the job asks GitLab who started it.
- **A second upload is refused with 409 (call 2).** The story said 400. Nexus 3.98.3 answers 409, measured on the lab.
- **A `not-checkable` item may promote after approval (call 3).** A `failed` item never does. RPM repodata and the `grype-db` items can't pass any other way.
- **An `auto` approval names the policy (call 4a).** The record then says honestly that no person approved it. This changed the record schema in the catalog.
- **The index is its own project (call 5a).** In CE, branch rules work by role. A group Developer, such as the vetting bot, could write an index branch on `bundles`. So the job writes the index as `promotion-bot`. The `main` branch lets only Maintainers push: `promotion-bot` and the admins.
- **A shared quarantine copy stays while another drop needs it (call 6a).** The job logs `KEEP`.
- **The quarantine copy goes last.** A crash leaves two copies, never none.
- **An image moves all or nothing.** One image has a record per platform. It moves only when every record is promotable, and its decision is the worst of them. Each platform manifest gets its own approved record and index entry.
- **No `index_digest` in the index.** The intake stores platform manifests only, so an image entry carries `platform` and the platform manifest digest. Later stories that assumed an index digest were given a note.
- **The same bytes under another name are not a fault.** A hash names one set of bytes. The job writes no second copy and records the drop in `seen`.
- **`promote-auto` and `follow-up` run after a failure.** Approvers keep their buttons, and promoted items still reach the manifests bot.
- **The approver's list is a snapshot, and the job re-reads each record.** The approver approves what they saw, never something newer.
- **The vetting identity may read `approved-raw`, never write there.** Promotion moves the ClamAV database and the grype database out of quarantine, and the next scan needs them. Each read goes to quarantine first and tries approved only after a 404. This was found live (see below).
- **A new locked runner, `vet-git01-promotion`.** It keeps the promote identity apart from the vetting runner, and can move to a signing host in Phase 2.

OpenShift sets (P1-F5-S2). Joe approved the spec on 2026-11-27 (batch #103), and each recommended call was built.
- **One namespace per set (call 1).** `approved-docker` allows each tag once, so a second OpenShift drop can't re-push the same catalog tag. Each set gets `ocp/<set12>`.
- **The move runs in the approve job (call 2).** It runs under the promotion identity, with one copy of the bytes, so only vetted archives reach oc-mirror.
- **Digests are checked against the DMZ's list (call 3).** The vetting record holds no image digests. The rebuilt catalog is listed with its own digest. The pinned index and its children are exempt (five for this set).
- **No auto path.** The policy says every OpenShift archive needs approval, so there is no `auto` route to build or test.
- **The memory cap stays 768 MB.** The go rule counts the job's own memory, not page cache that the kernel reclaims.
- **oc-mirror lives in `vet-tools`.** It has the same release and hash as the catalog's `oc-mirror-client` entry. So d2m uses the tool that wrote the archive.
- **The ISC is rebuilt from the reviewed catalog.** The DMZ's copy in the drop is only compared, never trusted.
- **A set moves whole.** Half a set is useless to a target.
- **An `ocp-archive` entry has the set form only.** S1 never wrote such an entry, so no live entry breaks. A later story can rely on `set_json`.

## What was proven

Built means merged to `main`. Proven means a check ran on the lab and was recorded. The story issue is [#142](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/142), and the design is [the approved-store design](../superpowers/specs/2026-11-27-p1-f5-s1-approved-store-design.md). All runs are on 2026-11-29 UTC, on vet-git01 and vet-store01. Unit tests ran in the job image. The live proof ran from the vetting project's pipelines.

**Setup.**
- The Nexus task and the promotion accounts were made by playbooks that report no change on a second run. `promotion_checks.yml --tags setup` passed with 23 checks.
- The new schemas reached the vet catalog the long way, as the design requires. DMZ catalog merge request !37 carried them, and the intake opened import merge request !43 on vet-git01. The vetting code followed in merge request !21.

| Claim | Proof | What it showed |
|---|---|---|
| A dry run writes nothing | Pipeline 846, job 591 | Eight `PLAN` lines and seven `WAITING`. No `PROMOTED`, and the report says `dry_run:true`. |
| A file moves and one copy is left | Pipeline 848, job 597 | `snort3-community-rules.tar.gz` (sha256 `950899a8a663...`). A `GET` from `approved-raw` hashes to that value. The quarantine search is empty and the old path is 404. The uploader is `promotion`. |
| A shared copy is kept | Pipeline 848, job 597 | `main.cvd` and `bytecode.cvd` logged `KEEP ... needed by drop-20261124-78`. They stayed in quarantine. |
| Already approved is not a fault | Pipeline 848, job 597 | Duplicates in the 219 feed drop, and two RPMs half moved by an earlier run, logged `ALREADY_APPROVED`. The job exited 0. |
| An image moves by digest | Child pipeline 865, approve job 610 | `gitlab-runner-image` (digest `939239e4f7e0...`). The manifest from `approved-docker` hashes to the digest, and `skopeo inspect --raw` agrees. All seven blobs answered `HEAD` 200. The quarantine component is gone. |
| A second upload is refused | Nexus REST, as `admin` | Same bytes and different bytes at an approved path both got HTTP 409, "redeploy is not allowed". |
| Lookup works three ways | Path, index and Nexus search | The index entry `approved/sha256/95/950899...json` shows kind `file`, repository `approved-raw` and `seen: []`. Nexus search finds the file by hash. |
| The approved record is valid | Schema check | The snort record and an RPM record validate. `subject.sha256` is the item's hash. The `auto` approval names the policy, with environment `promote/auto`. The RPM entry has a `gpg_key` that exists in `approved-raw`. |
| The identities stay apart | `promotion_checks.yml --tags separation` (26 checks after the read fix) | The vetting user gets 403 on a `PUT` to `approved-raw`, and 403 on a push to port 5003. The promotion user gets 403 on a `PUT` to `quarantine-raw`. The group Developer `vet-dev` can't push `promotions` `main`. Each promote variable has no copy at another scope, except `BUNDLES_TOKEN`, which has two copies that differ. Only the promote jobs have an environment and the tag. |
| A Maintainer who isn't an approver is stopped | Child 847, job 593, played as `vet-maint` | `NOT_AN_APPROVER`. Nothing moved, and no manifests pipeline started. |
| Forged job variables are refused | Child 889, job 658, played as `vet-maint` with `GITLAB_USER_LOGIN=root` and `GITLAB_USER_ID=1`, 2026-11-29 08:41 UTC | `APPROVER_MISMATCH`. The job read `vet-maint` from the job API, and nothing moved. |
| The approver list variable is ignored | Child 889, job 659 (refuse) and child 891, job 664 (approve), played as `vet-maint` with `PROMOTION_APPROVERS=vet-maint` | `NOT_AN_APPROVER` both times. The variable was not read. The playbook had already deleted the real one, and `promotion_checks.yml --tags setup` passes. |
| Refusing leaves the item in place | Child 859, job 600 | `REFUSED` for the `grype-db` archive (`20e87eca6bc4`). Two refusal entries name `root` and the pipeline. The 210 MB quarantine copy is untouched. A later approve skips a refused item. |
| The manifests bot is started | Manifests pipelines 845, 860, 866 and 868 | Every promotion started one. Pipeline 860 got the right `PROMOTED_COMMIT`. |

**Three bugs found live, and fixed.**
1. **A strict repository refused text files.** `approved-raw` had strict content-type checking on. Nexus returned 400 for `.cvd` files and an ASCII-armoured key. They had been accepted into quarantine. Pipeline 840 faulted on five items. The fix turned it off for `approved-raw`. Overwrite protection is unchanged.
2. **`PROMOTED_FROM` arrived as literal text.** A job variable that names itself is not expanded, so manifests pipeline 860 got the text `$PROMOTED_FROM`. The trigger jobs now write the full parent pipeline URL. Pipeline 868 proved it: `PROMOTED_FROM` is the URL of pipeline 864, and `PROMOTED_COMMIT` equals the index commit of job 610.
3. **Promotion deleted the scan database vetting needed.** Pipeline 864 failed with a 404 on `daily.cvd`, because the scanner read only quarantine. The fix lets the scanner read the same path in `approved-raw` after a 404 in quarantine. The later vulnerability scan does the same. Pipeline 872 then passed, using a `daily.cvd` that exists only in approved. The grype fallback is proven by unit tests only. The `grype-db` archive was refused, and its `latest.json` listing still waits. The fallback is not used live until a grype database is promoted.

**An accident worth knowing.** The first "dry run" (pipeline 840) was a real run. Schedule variables reach each job when it starts, and the helper had removed them by then. It promoted three RPM items early, which is valid behavior. The tool now keeps the variables until the pipeline ends.

**OpenShift sets.** Proven by approve job 742 on 2026-11-29. The images are in `approved-docker` under `ocp/5a6192d2c311-r1`. Every recorded digest matched or was exempt, and `set.json` is in `approved-raw`. The details are in "Where it stands live" under "OpenShift sets".

**A real vendor patch, end to end ([#216](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/216)).** On 2026-12-04, GitLab EE 19.6.2 came in by Renovate's DMZ merge requests !43 and !44. `promote-auto` held the RPM for a person. It had 35 Critical and 549 High findings with a fix, in libraries bundled inside the package. Approve job 1430 moved it, and `PROMOTION_SKIP` left the other waiting items alone. The image waited with `NOT_CHECKABLE`, `CRITICAL` 17, `HIGH_FIXABLE` 107 and `SECRET` 21. The secret hits are built-in SSH host keys and test strings, not live credentials. Joe approved it in job 1454 for the lab only, to finish the walk. The record names who clicked.

**The purge (P1-F5-S3, [#239](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/239)).** Proven on 2026-12-06 by `promotion_checks.yml --tags purge`. The code reached the lab in vetting merge request !34.
- **A dry run with a window of 0 days** listed four rejected test files, 7 and 8 days old. It wrote nothing.
- **A real run with a window of 8 days** was pipeline 1557, job 1721. It logged `PURGED` for three files, each rejected 8 days before.
- **Each removal record was read back** from `removed/sha256/` in the promotions index. Each names its hash, window 8 and pipeline 1557.
- **Nexus held none of the three** in `quarantine-raw` afterwards. The search is by sha256.
- **The 7-day file stayed.** It is the antivirus test file, `275a021bbfb6`, and Nexus still holds it.
- **The run logged `KEEP` for 140 copies** that the unvetted drop `drop-20261124-78` lists.
- **A second run with the same window** was pipeline 1562. It purged nothing.
- **The first dry run found a fault in the rule.** It listed 1,087 OS packages that had passed vetting. Their records are from before the policy step, so they hold no decision. The rule had called that blocked. It now keeps them. Nothing was deleted, because the run was dry.
- **Not shown live:** a purge of an image, of a refused item, and at the default 30 days. Unit tests cover the first two. No lab item is 30 days old yet.

**Not shown live.**
- **A child with no manual job.** The `grype-db` database file `93ca664d02b2` still waits for a person, so every real child has the buttons. Joe approved the two bootc images and both `latest.json` listings in job 742. A unit test covers the empty case.
- **A stale item.** A re-vet to change a waiting record fails for drops that have promoted files (see below). Unit tests cover `STALE`.
- **The disk after cleanup.** The baseline was 200 GB, 60 GB used and 141 GB free on the blobstore disk. The comparison waits for the day after the 02:25 and 02:30 tasks. So does a re-check that the quarantine registry no longer answers for the promoted image's digest.

## Lab versus production

| Part | In the lab | In production |
|---|---|---|
| Approval gate | A Maintainer-only manual job. The job asks the job API who clicked, and checks that person against `promotion.json`. A Maintainer can still merge a change to that file, and `LAB_CA` is still a job variable. The record names who clicked. | GitLab Ultimate protected environments, with required approvers. Two people from Phase 2. |
| Approvers | `root` alone (`promotion_approvers`). `vet-maint` is a Maintainer who is not an approver, made to test the gate. | Named members of the vetting team. |
| The index bot | `promotion-bot` is a Maintainer on `promotions`, because CE can't limit a push to one user. The bot can edit that project's settings. | A branch rule that names the bot alone. |
| Nexus | CE has no move and no signing. The job copies, reads back, then deletes. A scheduled task frees docker layers. | The same, or Nexus Pro features if chosen. |
| Signing | None. The approved record is plain JSON, unsigned. | The promotion job asks the HSM to sign the attestation (Phase 2). The job is the place where signing goes. |
| Runner | One extra runner process on vet-git01, capped at 768 MB with no swap, sharing a resource group with vetting. It also runs oc-mirror for an OpenShift set, which needs about 10 GiB of `/tmp`. | A separate signing host with no route to the scanner, sized for the largest set. |
| Time and size | Seconds per file, under a minute per image. The promote jobs time out after 2 hours, and the oc-mirror step after 5,400 s (`MIRROR_TIMEOUT` in `ocp_promote.py`). Both leave room well above the measured 148 s run. | Sized by the largest image. |

## Limits and open items

- **A re-vet skips promoted files, but not promoted images.** `VET_AGAIN` prints `PROMOTED <hex12> already approved; not re-vetted` for a file that is in `approved-raw`. It leaves the file's old record, if any, alone. The rest of the drop is vetted. The skipped file stays in the drop's map as context, read from `approved-raw`. So a promoted `repomd.xml`, listing or ClamAV database still serves the rest of the drop. A promoted image or OpenShift archive still fails the re-vet with a 404. The cause is that the vetting account cannot read `approved-docker` ([#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143)).
- **Auto items trust the vetting record.** A fooled or broken vetting job could write a `passed` record. Promotion still moves only bytes that are in quarantine. A person's click guards `approval` items only. Signing in Phase 2 adds the next layer.
- **The CE gate is weaker than protected environments.** See the table above.
- **An approve that promotes nothing still starts the manifests trigger.** `PROMOTED_COMMIT` then arrives as the literal text `$PROMOTED_COMMIT`, seen in manifests pipeline 866. The manifests bridge, built in P1-F1-S8, must refuse any value that is not 40 hex digits.
- **A child made after a failed `promote-auto` has dead buttons.** Its approve and refuse jobs end `missing_dependency_failure`, because their `needs` job failed. They work in the next pipeline.
- **The other waiting items need a decision.** `promote-auto` lists every waiting item across all vetted drops. So each child has the manual jobs until a person approves or refuses them.
- **The purge misses a drop that fails vetting's whole-drop check.** Such a drop has a verdict but no file records, so nothing leads the purge to its files. Each drop's own `index.json` and evidence files stay too. This is [#241](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/241).
- **A record with no decision is never purged.** The lab holds about 1,100 from before the policy step. A re-vet gives each a decision.
- **Anyone who can run the pipeline can shorten the window.** `PROMOTE_REJECTED_DAYS` is a plain variable, as `INTAKE_REJECTED_DAYS` is. The removal record names the window used and the pipeline.
- **A purged file can't be re-vetted in place.** `VET_AGAIN` can't read it. Send the drop again from the DMZ.
- **Disk space returns later.** A delete frees space only when Nexus runs its cleanup and compact tasks.
- **An approval nobody clicks never expires.** `STALE` protects against a changed record. To offer the item again, re-vet its drop. A re-vet skips files that are already promoted, so it only offers items that are still in quarantine.
- **The docker cleanup is proven to exist, not yet to free space.** The disk comparison is pending.
- **`approved-docker` has no cleanup.** It allows each tag once and has no garbage collection. A retry after a part-pushed set goes to `ocp/<set12>-r<n>`. The old folder stays as `ORPHAN` until an admin deletes it. An identical re-push was assumed refused and was not tested, because a test push would have stayed there.
- **A part-written set leaves loose files.** Say `isc.yaml` is stored and then the `set.json` write fails. The files stay in `approved-raw`, which refuses an overwrite. The next run logs `ORPHAN` for the images but doesn't name those files. They do no harm, because a retry uses a new folder. An admin can delete them along with the orphan's images.
- **The index gets one commit per archive,** as S1 does, so a big set makes many commits.
- **Re-vetting a promoted OpenShift set fails with a 404.** This is [#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143) again. A set's archives have no copy in `approved-raw`, so a set's drop can't be re-vetted after the set moves.
- **A crash after the index step.** The waiting list drops a group once the index covers it. A crash there can leave quarantine copies that a fresh `auto` run doesn't list. Whether a repeat approve finishes the deletes is not shown.
- **The cluster resource files name the vetting registry.** They are for reference only. A target makes its own, in the later stories G6 and G7.
- **The `-r<n>` folders and the `.sig` tags are extra.** They stay in `approved-docker` with the set.
- **Equal names are not duplicates.** Every entry of one set has the same `name`. The bundle story (S8) must allow that. Its target A check fails with `NO_APPROVED_CONTENT` until a set is approved.
- **`promote-auto` reads every record to find unfinished items.** That is fine at proof-of-concept scale. Later, the index can hold a to-do list.
- **The job-log screenshot is not on this page.** It shows the first characters of a runner header, so it stays in the vault until someone has checked it.

## Where the code is

| What | Path at `main` |
|---|---|
| The job, its modes and codes | `lab/seed/vetting/bin/promote.py`, `lab/seed/vetting/bin/promote_move.py`, `lab/seed/vetting/bin/promote_services.py` |
| Writing to approved | `lab/seed/vetting/bin/approved.py`, `lab/seed/vetting/bin/image_move.py` |
| The purge rule and the removal record | `lab/seed/vetting/bin/purge.py` |
| The index and the shared-copy check | `lab/seed/vetting/bin/promo_index.py`, `lab/seed/vetting/bin/promo_git.py`, `lab/seed/vetting/bin/qrefs.py` |
| The child pipeline | `lab/seed/vetting/bin/followup.py`, `lab/seed/vetting/.gitlab-ci.yml` |
| Scan databases read from approved | `download_either` in `lab/seed/vetting/bin/drop_map.py`, `lab/seed/vetting/bin/scan_db.py`, `lab/seed/vetting/bin/vuln_db.py` |
| OpenShift sets | `lab/seed/vetting/bin/ocp_promote.py` (the move and its faults), `lab/seed/vetting/bin/ocp_isc.py` (the image set config and `<set12>`) |
| Schemas | `catalog/schema/promotion-entry.schema.json`, `catalog/schema/vetting-record.schema.json`, `catalog/schema/ocp-set.schema.json` |
| Tests | `lab/seed/vetting/tests/test_promote.py`, `lab/seed/vetting/tests/test_approved.py`, `lab/seed/vetting/tests/test_image_move.py`, `lab/seed/vetting/tests/test_promo_index.py`, `lab/seed/vetting/tests/test_followup.py`, `lab/seed/vetting/tests/test_ci.py`, `lab/seed/vetting/tests/test_ocp_promote.py`, `lab/seed/vetting/tests/test_ocp_isc.py` |
| Setup | `lab/playbooks/promotion_job.yml`, `lab/playbooks/nexus.yml`, `lab/inventory/group_vars/nexus_servers.yml`, `lab/inventory/group_vars/gitlab_servers.yml` |
| Checks | `lab/playbooks/promotion_checks.yml` (tags `setup`, `separation` and `ocp`) |
| Guides | `lab/seed/vetting/README.md` (section "Promotion"), `lab/README.md` (section 22) |

See also: [README.md](README.md) (overview), [04-vetting-recheck.md](04-vetting-recheck.md), [06-target-a-store.md](06-target-a-store.md), [05-lab-and-operations.md](05-lab-and-operations.md).
