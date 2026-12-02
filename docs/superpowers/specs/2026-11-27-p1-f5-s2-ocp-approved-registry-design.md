# P1-F5-S2: OpenShift content into the approved registry (design)

- **Story:** P1-F5-S2, OpenShift content into the approved registry. Vault: [P1-F5 Promote](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F5%20Promote.md), section P1-F5-S2.
- **Issue:** #147.
  - *Changed by pre-flight (2026-11-29): the issue is #147. The plan's `#TBD` marks are now `#147` (Ruling G).*
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:**
  - P1-F5-S1 (G4, `docs/superpowers/specs/2026-11-27-p1-f5-s1-approved-store-design.md`): the promote stage, the `ocp-archive` hook, the index.
  - P1-F2-S6 and S8 (merged): the `ocp-operators` entry and its oc-mirror archive.
  - P1-F4-S4 (#87): one `ocp-archive` record per archive, with `set`.
  - P1-F4-S7 (G3): the decision.
  - *Changed by pre-flight (2026-11-29): the `Builds on` list was stale. S1 is built and live, but its PR #145 is open, so this branch is stacked on S1's head, 2fc9208 (Ruling A). The S4 branch name `origin/87-p1-f4-s4-vetting-record` is old: the S4 record schema is in this branch's history. S1's code skips `ocp-archive` in two places, `promote.py` `run_auto` and `promote_move.move_record`. This story removes both skips (D1).*

## Goal and why

The DMZ mirrors OpenShift operator content to disk with oc-mirror. The intake stores those `mirror_*.tar` archives in `quarantine-raw`, and vetting checks them. Targets can't use a tar file in a raw repo. They need the images in a registry.

This story runs oc-mirror's disk-to-mirror step in the vetting enclave. It pushes a vetted archive set into `approved-docker`, with no internet. Then it checks every image digest against what the DMZ recorded, and removes the archives from quarantine.

Why it matters:
- P1-F6-S4 (G6) builds each target's OpenShift archive from the approved registry. P1-F8-S5 (G7) serves it to a cluster. Both need the content in approved first.
- Checking each digest against the acquisition record proves that the registry holds exactly what was acquired, and nothing else came in.

## In and out

In:
- An `ocp-archive` handler for S1's promote job, in a new module `ocp_promote.py`.
- oc-mirror 4.22.22 in the `vet-tools` image, pinned to the catalog's `oc-mirror-client` hash.
- A per-set namespace in `approved-docker`, and a `set.json` in `approved-raw` that later stories read.
- A measurement first, of memory, disk and time, with a go rule.

Out (anti-goals):
- **OpenShift releases.** `ocp-release.yaml` stays commented out. A release is far bigger than this lab can hold.
- **Per-target archives.** That is P1-F6-S4 (G6).
- **A cluster.** No OpenShift cluster uses this content in this story.
- **Scanning the images inside.** Vetting already scanned the archive members (P1-F4-S2). G3's SBOM page covers images.

## The design

```mermaid
flowchart LR
  subgraph Q["vet-store01 quarantine"]
    QA["quarantine-raw<br/>sha256/&lt;hex&gt;/mirror_000001.tar<br/>drops/&lt;drop&gt;/records/ocp/&lt;pid&gt;.json"]
  end
  subgraph J["promote job on vet-git01 (promote-job runner, vet-tools + oc-mirror)"]
    R["1. records: every archive in the set<br/>passed or approved"]
    I["2. rebuild isc.yaml from the<br/>vet catalog main entry"]
    D["3. download archives, check sha256"]
    M["4. oc-mirror --v2 -c isc.yaml<br/>--from file://work/mirror<br/>docker://10.77.0.131:5003/ocp/&lt;set12&gt;"]
    C["5. every content[] digest<br/>answers in approved-docker"]
    W["6. set.json, isc.yaml, cluster-resources,<br/>records, index"]
  end
  subgraph A["vet-store01 approved"]
    AD["approved-docker<br/>ocp/&lt;set12&gt;/..."]
    AR["approved-raw<br/>ocp/&lt;set12&gt;/set.json"]
  end
  QA --> R --> I --> D --> M --> AD
  M --> C --> W --> AR
  W -. "7. delete archives (unless KEEP)" .-> QA
```

**The set.** One product in one drop can have several archives (`mirror_000001.tar`, and so on). S4 writes one record per archive, and each names the whole `set`. S2 moves a set as one unit:
- every archive's record must be promotable in the same mode, `auto` or approved;
  - *Changed by pre-flight (2026-11-29): there is no `auto` path (Ruling C, D2). `policy.py` has `OCP_NEEDS_APPROVAL = True`, so every ocp archive gets the decision `approval`. A set moves only when an approver (`root`) runs `approve-promotion`. An `auto` ocp record is refused as `NOT_PROMOTABLE`. `run_auto` never moves ocp.*
- if one is `failed`, none move;
- in the approver's list, a set is one waiting entry.
  - *Changed by pre-flight (2026-11-29): `waiting.json` lists every archive of the set, each with `record_path`, `record_sha256` and `sha256` (D3). `run_chosen` and `read_waiting` need every record of an item. A set listed once would stay WAITING and never move. The approver still sees one set, because the archives share one `item_path`, `content/ocp/<pid>`, and S1's `group_records` groups them.*

**`<set12>`** is the first 12 hex of the SHA-256 of the set's archive hashes, sorted and joined with newlines. It is the same every time for the same archives. So a retry lands in the same place, and a new acquisition lands in a new place.

**Steps, each checked before the next:**
1. **Records.** Read each archive's S4 record, validate it, and check the decision, as S1 does for a file.
2. **The acquisition record.**
   - Read `drops/<drop>/records/ocp/<pid>.json` from quarantine-raw and validate it against `catalog/schema/acquisition-record.schema.json`.
   - Its `archives` (name, sha256, size) must equal the set.
3. **The ISC.**
   - Rebuild the ImageSetConfiguration from the catalog entry at the record's `catalog_commit`. `ocp_isc.build_isc` is a copy of `acquire_ocp.build_isc`, and a test proves both give the same result.
   - d2m must use the same ISC as mirror-to-disk, or oc-mirror refuses the archive.
   - *Changed by pre-flight (2026-11-29): build the ISC from the vet catalog `main`, not at `catalog_commit` (P3-1). S1's catalog clone is `main` only, at depth 1, and the record's commit comes from the DMZ and may not exist there. Then compare the built ISC with the pinned and filtered configs inside the archive. A rebuilt filtered catalog has a different digest than the pinned index, which is why `extra[]` exists. A mismatch is the set fault `ISC_MISMATCH`.*
4. **The tool.**
   - The image's `/usr/local/share/oc-mirror/release` must name the entry's `oc_mirror_version`. Its tarball hash must equal the catalog's `oc-mirror-client` pin.
   - Otherwise the code is `VERSION_MISMATCH`, the same check that `acquire_ocp.py` makes.
5. **Download.** Stream each archive into `/tmp/promote/<set12>/mirror/` inside the job container, and check each sha256.
6. **Disk to mirror.**
   - The command is `oc-mirror --v2 -c isc.yaml --from file:///tmp/promote/<set12>/mirror --cache-dir /tmp/promote/<set12>/cache --authfile <auth.json> docker://10.77.0.131:5003/ocp/<set12>`.
   - The lab CA goes in `/etc/containers/certs.d/10.77.0.131:5003/ca.crt` in the container. The job clears every proxy variable.
   - Task 1 confirms each flag against `oc-mirror --v2 --help`.
7. **Check every digest.**
   - Each `content[]` entry of the acquisition record is `{image, digest}`. Its approved ref is `10.77.0.131:5003/ocp/<set12>/<repository path>@<digest>`.
   - `skopeo inspect --raw` of that ref must hash to the digest.
   - Anything oc-mirror pushed that isn't in `content[]`, such as a rebuilt catalog image, goes in `extra[]` with its digest (Call 3).
8. **Write.**
   - `approved-raw` gets `ocp/<set12>/isc.yaml`, `ocp/<set12>/cluster-resources/<file>` (oc-mirror's IDMS, ITMS and CatalogSource) and `ocp/<set12>/set.json`.
   - Each archive's record goes to S1's record path. Each archive gets an index entry of kind `ocp-archive` that points at `set.json`.
9. **Delete.** Delete each archive from `quarantine-raw` by asset id, after checking its hash. S1's `KEEP` rule applies.

**Retry.** If `set.json` already exists and every digest answers, the set counts as "already approved". If oc-mirror stopped part way, the next run pushes to the same namespace again. Task 1 measures whether Nexus accepts an identical re-push under ALLOW_ONCE. If it doesn't, a retry uses `ocp/<set12>-r<n>`, and the part-pushed namespace is logged `ORPHAN` for the admin to delete.

*Changed by pre-flight (2026-11-29): Task 1 does not test a re-push (Ruling F, C16, P3-12). `approved-docker` is `ALLOW_ONCE` and has no GC, so a test push would stay there. The design assumes an identical re-push is refused. Every step reads first and writes only what is missing, and a part-pushed namespace gets `-r<n>` and `ORPHAN`. An already-approved set skips only the push: its records, index entries and quarantine deletes still run (C4). The known limit goes in the docs (Task 7).*

**No internet.** vet-git01 has no route to the internet, and the job clears proxy settings. The check play also proves, from a container on the promote runner, that `registry.redhat.io` and `quay.io` can't be reached. Operator content needs no update graph, so oc-mirror has nothing to fetch.

## Interfaces

### Offered to later stories

| What | Where and format | Used by |
|---|---|---|
| The images | `approved-docker`, under `ocp/<set12>/<original repository path>`, by the same digests as acquired | P1-F6-S4 (G6), P1-F8-S5 (G7) |
| `set.json` | `approved-raw` `ocp/<set12>/set.json`, holding `schema_version`, `set12`, `product_id`, `drop` and `archives[{name, sha256, size_bytes}]`, plus: | P1-F6-S4 (G6) |
| | `isc` (path and sha256), `oc_mirror_version`, and `namespace` (`ocp/<set12>`) | |
| | `images[{source, digest, approved_ref}]`, `extra[{approved_ref, digest}]`, and `cluster_resources[{path, sha256}]` | |
| | `promoted_at` and `pipeline` | |
| The ISC | `approved-raw` `ocp/<set12>/isc.yaml`, the exact config d2m used | P1-F6-S4 (G6) |
| Index entries | S1's index, `approved/sha256/<xx>/<archive hex>.json`, `kind: ocp-archive`. `approved` is `{repository: "approved-docker", namespace, set_json}`. S2 adds this form to `promotion-entry.schema.json` | P1-F1-S8, P1-F6 (G5, G6) |
| | *Changed by pre-flight (2026-11-29): the set form is a third `oneOf` branch of `approved`, and the top-level `allOf` lets `ocp-archive` use it (D4). The current schema refuses this form twice. The catalog schema and the test fixture copy change in one commit. The change reaches vet `main` by a DMZ catalog MR, then a vet import MR, then the seed MR (P3-9). `set_json` is the path `ocp/<set12>/set.json` in `approved-raw`. Each archive has its own entry, and every entry of a set carries the same `approved` (D6).* | |
| | *Changed by pre-flight (2026-11-29): S8 derives an item's `name` from `approved.set_json`, so `name` is the set's and is equal for every entry of the set (D6). S8 must not treat equal names as duplicates. S8's Target A fails `NO_APPROVED_CONTENT` until this story ships.* | |
| Lookup by product | the index lists each set by `product_id`. The newest `promoted_at` for a product is its current set | P1-F1-S8 (G5) |

The cluster resources point at `10.77.0.131:5003/ocp/<set12>`. A target needs its own, so P1-F6-S4 or P1-F8-S5 makes them again for each target's registry.

### Assumed from other stories

- **P1-F5-S1 (G4):** `promote.py` dispatches `ocp-archive` to a handler. It also provides the `Writer`, the index, the `KEEP` check, `waiting.json`, and the approval flow.
- **P1-F4-S4:**
  - Each `ocp-archive` subject has `sha256`, `drop_path` (`content/ocp/<pid>/mirror_…tar`) and `set` (the list of archive hashes).
  - The acquisition record is in the drop's map at `records/ocp/<pid>.json`.
- **P1-F4-S7 (G3):** the decision block, as S1 assumes. Each archive in a set gets its own decision; S2 needs all of them to agree.
- **P1-F6-S4 (G6):** it reads `set.json` and `isc.yaml`, and it mirrors from `ocp/<set12>`. It doesn't assume one fixed `ocp/` namespace.

## Acceptance criteria

1. **Disk to mirror, with no internet.**
   - A promote job runs `oc-mirror --v2 --from file://… docker://10.77.0.131:5003/ocp/<set12>` and exits 0.
   - The check play shows the promote runner's containers can't reach `registry.redhat.io` or `quay.io`.
2. **Every digest matches.**
   - Every archive's sha256 equals its vetting record's `subject.sha256` and its acquisition record's entry.
   - Every `content[]` digest answers in `approved-docker`, and its raw manifest hashes to it.
   - The job prints one `MATCH` line per image and a count, and the count equals `len(content)`.
3. **Removed from quarantine.** `search/assets?repository=quarantine-raw&sha256=<archive hex>` is empty for each archive, unless a `KEEP` line names the unvetted drop that needs it.
4. **Mismatch stops.**
   - A unit test shows that if one digest is missing after d2m, the job stops with `DIGEST_MISSING`, writes no `set.json` and deletes nothing.
   - The same holds for a wrong archive hash (`HASH_MISMATCH`) and a wrong oc-mirror version (`VERSION_MISMATCH`).
5. **A set moves whole.** A unit test shows that if one archive in a set is `failed`, no archive in it moves.
6. **`set.json` is valid,** against `catalog/schema/ocp-set.schema.json`, and P1-F6-S4 can read its `namespace` and `isc`.
7. **Screenshots** (two, below) and the vault copy of this spec and plan.

## The live proof

Run only outside :47 to :58 and 01:40 to 02:20 UTC.

*Changed by pre-flight (2026-11-29): the windows are wider (P3-4). Make no call to vet-git01 or vet-store01 at :47 to :58 or at :17 to :30 UTC. Do nothing at all from 01:40 to 02:35 UTC, because Nexus GC runs at 02:25 and the blob compact at 02:30. Step 2 below changes too: the approve is Joe's click or OK (Ruling D), and it runs with `PROMOTION_SKIP` naming the three items that already wait on Joe, which are the two almalinux bootc images and grype-db `latest.json` (P3-7). It is one proof run, with no re-vet of a promoted drop (P3-8, issue #143). Step 1 first confirms a vetted ocp drop still has its archives in `quarantine-raw` (P3-2).*
1. Pick the newest `-ocp` drop of `ocp-operators` whose archives passed vetting.
2. Run the vetting pipeline from the web with `VET_AGAIN=<that drop>`. If S7 sends it to `approval`, run `approve-promotion` as the approver.
3. Read the job log: the oc-mirror run, then one `MATCH` per image and the count.
4. Check AC3 with the Nexus search. Check AC1's no-internet part with `promotion_checks.yml --tags ocp`.
5. Record the job's peak memory (`memory.peak` of its cgroup) and the free disk before and after, on vet-git01 and vet-store01.

Screenshots (story `P1-F5-S2`):
1. `ocp-promote-log.png` (`bottom` mode): the end of the job log, with the `MATCH` count and `PROMOTED`.
2. `approved-docker-ocp.png`: Nexus browse of `approved-docker` at `ocp/<set12>/`.

## Cost in the lab

- **Disk, vet-git01.** The archive (about 4.9 GiB) plus oc-mirror's cache (up to the same again) makes about 10 GiB in the job container's `/tmp`, freed when the job ends. Task 1 measures it, and the go rule needs 15 GiB free.
- **Disk, vet-store01.**
  - `approved-docker` gains about 4.9 GiB. `quarantine-raw` loses the same after the delete and the 02:30 compact.
  - The peak is about +5 GiB for one night.
  - The 200 GB data disk has room. Task 1 records free space.
- **Memory.**
  - oc-mirror's d2m peak isn't known yet. Task 1 measures it.
  - The promote runner's cap rises from 768 MB to the measured peak plus 300 MB, rounded up to 100 MB.
  - The go rule: the new cap must be at most 1,800 MB, the vetting job's cap. The two never run at once (`resource_group: vetting`).
  - *Changed by pre-flight (2026-11-29): the vetting cap is 2,000 MB, not 1,800 (P3-3), and the move does not run in the vetting job. It runs in the `approve-promotion` job, whose cap is `promotion_runner_memory_mb` 768 (Ruling E). The go rule is: peak plus 300 MB is at most 768 MB. If it fails, Task 1 reports the number and stops, and the controller rules on a raise and on keeping the job from overlapping vetting. The runner sets `memory` and `memory_swap` equal, so there is no swap.*
- **Time.** About 5 to 15 minutes for 4.9 GiB, measured in Task 1. The promote jobs' timeout rises to 2 hours.

## Risks

- **oc-mirror parses archive content in the promotion job.** That job holds the only write credential for approved. The archive passed vetting and the malware scan first. Still, it is a P.14 gap (Call 2).
- **An identical re-push under ALLOW_ONCE.** If Nexus refuses it, retries need the `-r<n>` namespaces, and an admin cleans up orphans by hand.
- **oc-mirror's name mapping.** If d2m renames repositories in a way the plan doesn't expect, the `MATCH` check fails loudly. Task 1 reads the real names from a run.
- **Version drift.** A new oc-mirror pin in the catalog needs a new `vet-tools` image. Until then, `VERSION_MISMATCH` stops promotion of new OpenShift drops. That is safe, but it is a step people must remember. The catalog's `CHANGING.md` gets that step.
- **Disk on vet-git01.** If another big job runs at the same time, `/tmp` could fill. `resource_group: vetting` prevents that among these jobs.

## Calls for Joe

1. **One namespace per archive set.** `approved-docker` is ALLOW_ONCE. A second OpenShift drop would re-push the same catalog tag, and Nexus would refuse it.
   - Option (a): a namespace per set, `ocp/<set12>`.
   - Option (b): one `ocp/` namespace in a new `approved-ocp` repo that allows redeploy.
   - Option (c): one `ocp/` namespace, with old sets deleted by an admin first.
   - Recommendation: (a). Approved content stays write-once, and each set is easy to find from `set.json`.
   - If (b): `approved-ocp` is new, with its own role rights and port. Write-once is lost for OpenShift content. G6 mirrors from a fixed path.
2. **Where disk-to-mirror runs.**
   - Options: (a) in the promotion job, as the story's AC1 says; (b) in the vetting job, into a `quarantine-docker` staging namespace, with promotion then copying each image by `skopeo`.
   - Recommendation: (a). It matches the story, keeps one copy of the bytes, and only vetted archives reach oc-mirror.
   - If (b): vet-store01 needs about 5 GiB more until promotion, and the vetting job runs oc-mirror on unvetted content. In return, the promotion job never parses content.
3. **What "every digest matches" covers.**
   - Images: their digests are checked against the acquisition record's `content[]`.
   - Archives: their hashes are checked against both records.
   - The vetting record holds no image digests, so the images can't be checked against it directly.
   - A catalog image that oc-mirror rebuilt is listed in `extra[]` with its digest, if it isn't in `content[]`.
   - Recommendation: accept this reading.
   - If Joe wants `extra[]` empty: the DMZ must record the rebuilt catalog's digest at acquire time. That is a change to `acquire_ocp.py` and the acquisition record.
4. **The go rule after the measurement.** The rule is: memory peak plus 300 MB is at most 1,800 MB, and vet-git01 has 15 GiB free.
   - If it fails, option (a) gives vet-git01 more RAM or disk.
   - Option (b) runs the OpenShift move only in a window with the vetting schedule off.
   - Option (c) stops, and keeps OpenShift content in quarantine for Phase 1.
   - Recommendation: decide after the numbers. Task 1 stops the build if the rule fails.

## Claude's calls

- **oc-mirror goes into `vet-tools`, not a new image.** One image and one pin. The unit tests already run in it, and the image holds no credentials.
- **The tarball is pinned to the catalog's `oc-mirror-client` sha256**, the same as `acquire-tools`. d2m then uses the tool that wrote the archive.
- **The ISC is rebuilt from the reviewed catalog entry,** not read from the drop. The DMZ's copy is not trusted, and the test ties the two builders together.
- **A set moves whole.** Half a set is useless to a target.
- **The work dir is the job container's `/tmp`.** It goes when the container goes, so a failed job leaves no 10 GiB behind on vet-git01.
- **The cluster resources are kept for reference only.** They name the vetting registry, which no target can reach.
- **The `MATCH` line prints the image name and digest, never a credential.**
