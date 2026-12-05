> **Moved.** The current page is [Crossing 1 and the intake](../../../03-as-built/03-crossing-1-and-intake.md).

# Drops downstream: from the DMZ to the approved store (design and architecture)

- **Status:** for Joe to read. It changes nothing by itself. Items marked **S8** are built in P1-F2-S8 ([#47](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/47)). The rest are notes for the stories named.
- **Written:** 2026-11-24, after Joe chose option C (one drop per kind of content) in `docs/drops-and-all-or-nothing.md`.
- **Why:** C and S8 change what arrives at the intake. A drop now holds one kind of content and only pins not sent before. This doc follows a drop past the intake, through quarantine, vetting, promotion and bundles, to find what has to change further down.

## The whole path

Solid boxes are built and running in the lab. Dashed boxes are planned (a feature note only, no code yet).

```mermaid
flowchart LR
  subgraph DMZ["DMZ: dmz-git01, acquire01"]
    cat["DMZ catalog<br/>(main)"]
    led["sent ledger<br/>(acquire, sent branch)"]
    subgraph jobs["acquire jobs: each seals its own drop"]
      oci["acquire-oci + seal"]
      rpm["acquire-rpm + seal"]
      raw["acquire-raw + seal"]
      feed["acquire-feed + seal<br/>(every run, never skipped)"]
      ocp["acquire-ocp + seal"]
      ctl["acquire-catalog + seal<br/>(new catalog tree only)"]
    end
    cat -->|"merge or nightly"| jobs
    led -.->|"skip sent pins"| jobs
    jobs -.->|"record pins after seal"| led
  end

  subgraph VS["Vetting enclave: vet-store01, vet-git01"]
    in["intake-raw<br/>(write-only for the DMZ)"]
    log["intake-logger<br/>(intake-log)"]
    job["intake-drop job<br/>(hourly, :23)"]
    cimp["catalog-import job<br/>(after intake-drop)"]
    vcat["vet catalog<br/>(import MR, a person merges)"]
    dl["drops ledger<br/>(bundles, drops branch)"]
    q["quarantine-raw<br/>quarantine-docker"]
    vet["Vet P1-F4<br/>re-check, scan,<br/>catalog match, record"]
    prom["Promote P1-F5<br/>person approves"]
    ap["approved-raw<br/>approved-docker<br/>(write-once)"]
    bun["Bundle P1-F6<br/>manifest to lockfile"]
    in --> log
    in --> job
    job -->|"each drop: all or nothing"| q
    job --> dl
    dl --> cimp --> vcat
    q --> vet --> prom --> ap --> bun
  end

  subgraph T["Target"]
    media["media 2"]
    imp["import station P1-F7"]
    pil["pilots P1-F8"]
    media --> imp --> pil
  end

  oci -->|"drop-…-oci"| in
  rpm -->|"drop-…-rpm"| in
  raw -->|"drop-…-raw"| in
  feed -->|"drop-…-feed"| in
  ocp -->|"drop-…-ocp"| in
  ctl -->|"drop-…-catalog"| in
  bun --> media

  classDef planned stroke-dasharray: 5 5
  class vet,prom,ap,bun,media,imp,pil planned
```

`approved-raw` and `approved-docker` exist in Nexus already. The promotion job that writes to them does not, so the diagram draws the box as planned.

**Trust along the path:**
- **The DMZ is not trusted.** Its checks save time, but every one is repeated in vetting (P1-F4-S1), against the reviewed catalog, not the DMZ's records.
- **Quarantine is not trusted.** Only vetting reads it.
- **Approved is the trusted store.** It's write-once: a hash, once approved, always names the same bytes. Only the promotion job writes there, after a person approves. In Phase 2, the promotion key signs the vetting attestation and the bundle key signs the bundle manifest, both held in the HSM. Phase 1 uses hash lists and unsigned vetting records.

## Stage by stage

| Stage | Where | Trigger | Works on | Records | Status | What C and S8 change |
|---|---|---|---|---|---|---|
| **Acquire and seal** | acquire01, run by dmz-git01 `acquire` | Merge to the DMZ catalog's main (**S8**), or nightly at 02:00 UTC | One kind of content | Acquisition records (artifacts); `sent/<drop>.json` (**S8**) | Built (S1 to S6) | A drop per kind, sealed in its own job. Only unsent pins travel. A kind with nothing new sends no drop. |
| **Intake** | vet-store01, `caddy-intake` :8443 into `intake-raw` | Each upload | File | `intake-log/<drop>.json` (intake-logger) | Built (P1-F3-S1) | None. The gateway checks path segments, not drop names, so the suffix passes. |
| **Intake job into quarantine** | vet-git01 `intake`, reading and writing vet-store01 | Hourly at :23, or by hand | A whole drop, all or nothing | `drops/<drop>.json` on `bundles`' `drops` branch; `quarantine-raw/drops/<drop>/index.json` | Built (P1-F3-S2) | **S8:** the drop-name pattern accepts `-<eco>`. Each drop is still loaded whole or not at all. |
| **Vet** | Vetting workers, no network | Not set yet | File (SBOM and scan: image) | One vetting record per file, at `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` on the `vetting` branch | Planned (P1-F4). The re-check, malware scan, catalog match and record are built. | See questions 2 and 3. |
| **Promote** | Promotion job | By hand, in a protected environment, after a person approves | File; OCP archive | Stores the record beside the file and adds `approval` | Planned (P1-F5). Repos and the `sc-promotion` role exist. | See question 4. |
| **Bundle** | Bundle builder | Per target manifest | Target (`target-a-<yyyy.mm>-<n>`) | `resolved.yaml`, `BUNDLE-MANIFEST`, a record in `bundles` | Planned (P1-F6) | See question 5. |
| **Cross and import** | Media #2, the import station | Per bundle | Bundle | Import log | Planned (P1-F7, P1-F8) | None. These see bundles, never drops. |

## What has to change, and the open questions

### Built into S8

1. **The intake job's drop-name pattern.**
   - The problem: `lab/seed/intake/bin/intake_drop.py:25` is `^drop-[0-9]{8}-[0-9]+$`. A name like `drop-20261125-91-oci` fails it. The job would treat the drop as a stray and delete it after `INTAKE_UNSEALED_HOURS` (24).
   - The fix: S8 accepts an optional `-(oci|rpm|raw|feed|ocp)` suffix. Older numeric drops still match.
2. **Checks and tests that hard-code numeric drop names:**
   - `lab/playbooks/tasks/acquire_drop_run.yml:99`, which works out the drop name;
   - `lab/playbooks/intake_drop_checks.yml` (around lines 272, 283, 337 and 348);
   - `lab/seed/intake/tests/test_plan.py`, `test_run.py` and `test_verify.py`;
   - `lab/seed/dmz-acquire/tests/test_drop.py`.
3. **`drop.py`'s one-drop checks.** It requires exactly four parts for one drop (`drop.py:336-344`). S8 makes the seal work on one part.
4. **`cross-enclave-architecture.md`** (around lines 206 and 224) says a seal job runs "only when every part passed". It's updated once S8 is proven.

### Built in #57 (drops carry the vendor evidence)

- **What.** `acquire-oci` and `acquire-rpm` put the vendor evidence they checked into each drop, under `evidence/<eco>/<name>/`. Each file has a record. The cosign signature is fetched right after the check, and the enclave verifies it offline against the pinned key. The intake accepts `evidence/` and loads it to `quarantine-raw/drops/<drop>/evidence/...`. Vetting (P1-F4-S1) re-checks it inside the enclave.
- **Five roles.** `index-manifest` (every image), `cosign-key` and `cosign-signature` (images with a cosign key), `gpg-key` (rpm entries with a new package). A fifth, `gpg-metadata-key`, is for rpm entries that pin a separate key for `repomd.xml` (#58 and #82). A whole-repo rpm entry carries its key files in every drop, because its metadata travels every run. The roles and checks are in the "Acquisition records" section of [catalog/README.md](../../../../catalog/README.md).
- **Only new drops carry it.** A drop sent before #57 deploys has no `evidence/`. Vetting marks its images and RPMs not checkable until they are resent with `RESEND`. That code, `NO_EVIDENCE`, is #55's vetting code, not one of the intake's.
- **The keyless gap.** Many projects (syft, grype) sign keyless with Sigstore. That can't be checked offline yet, so those images carry only the index manifest. Vetting (#55) reports them as `NO_OFFLINE_CHECK` and checks them by hash. It fits the trust work in Phase 2. `docs/trust-gates-and-evidence.md` (on the #55 branch) explains the gates.
- **Deploy order.** Intake first, then acquire. Live deploy and proof wait for P1-F2-S8's proof.

### Checked, and already fine

- **A resent file loads cleanly.**
  - Raw files: quarantine keys them by hash, and the intake job skips a path that already exists (`intake_drop.py:303-305`).
  - Images: they are pushed again to `quarantine-docker`, which allows re-writes.
- **intake-logger** reads the first path segment and doesn't parse drop names (`lab/intake-logger/intake_logger.py:58-72`).
- **The intake's checks** (`verify.py`) keep no list of kinds. Only images are handled specially. A drop holding one kind passes the same checks as a mixed one.

### Questions for later stories

These don't block S8. Each one belongs to the story named, and each is best settled when that story starts.

1. **Which drop carries `catalog.bundle`?** (P1-F1-S5.) **Answered, 2026-11-24 (Joe): its own drop**, `drop-<yyyymmdd>-<n>-catalog`. It is one file, it changes only when the catalog does, and S8's ledger skips it like any pin.
   - **Built in P1-F1-S5.** The DMZ job `acquire-catalog` makes a git bundle of the catalog's `main`, with full history. Its ledger key is the tree of `catalog/`, so a commit that changes only files outside `catalog/`, such as the repo's CI file or its root README, sends nothing. Docs inside `catalog/` do cross.
   - **In the enclave,** the `catalog-import` job (after `intake-drop`, in the same project) turns the newest loaded catalog drop into a merge request on vet's catalog. A person merges it. A drop of this kind is not vetted by P1-F4. The MR is its review.
   - **The diagram above shows the new jobs:** `acquire-catalog` is a sixth acquire job, and `catalog-import` runs after the intake job.
2. **What triggers vetting?** (P1-F4.) The feature note doesn't say. One natural trigger is "a drop was loaded", read from the `drops` ledger.
   - With drops per kind, each kind can then be vetted on its own. The `feed` drop could clear vetting the same night, with no wait on a large OpenShift archive.
3. **Catalog match works file by file.** (P1-F4-S3.) **Built, #86.**
   - With S8, one catalog commit's content is spread over several drops and runs. A drop never holds "everything for a commit".
   - Vetting matches each item against the merged catalog, and never asks whether a drop is complete for a commit. A drop with only part of a commit is fine. A unit test (`test_partial_drop_is_fine` in `test_drop_map.py`) shows only that the map loads a drop with one of an entry's packages, and no rule asks for the rest. The item checks are tested elsewhere, and each item passes or is rejected by its own match.
   - An item the catalog doesn't name is `rejected NOT_IN_CATALOG`. The rest of the drop is judged on its own. **Promotion (P1-F5) may move only `passed` items.**
   - A drop that arrives while a catalog import is in review waits for up to 7 days (`VET_CATALOG_WAIT_HOURS`). Only drops with an item the change could affect wait. If what the import changes is unknown, every item counts. `VET_AGAIN` never waits.
   - OpenShift is matched at the operator level. Images that no pin reaches are counted, not rejected. [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) tracks the stricter walk.
4. **Promotion must treat "already approved" as done.** (P1-F5-S1.)
   - **Built, #142.** Promotion uploads to `approved-*`, reads it back, then deletes it from quarantine. Approved refuses a second upload (HTTP 409 on Nexus 3.98.3, "redeploy is not allowed").
   - A resend (S8's `RESEND`) can bring back a file that's already approved. Its upload would then fail.
   - Promotion should check first. If the same hash is already approved, it records "already approved" and removes the quarantine copy. A different hash at the same path is still an error.
5. **The bundle builder resolves by hash, never by drop.** (P1-F6-S1.)
   - This is what makes split arrivals safe, as Joe pointed out. P1-F6-S1 resolves the manifest against the approved store, and AC3 fails the job when an entry has no approved content yet.
   - That failure is the expected signal that a needed kind hasn't crossed yet. The job's message should say which product is missing, so nobody mistakes it for a fault.
6. **Who the vetting jobs run as.** The `sc-vetting`, `sc-promotion` and `sc-bundle` roles exist in Nexus (`lab/inventory/group_vars/nexus_servers.yml:74-101`), but no user has them yet. Only `dmz-intake`, `intake-job` and `intake-logger` exist. P1-F4 to P1-F6 create those users.
7. **A wording fix in the architecture doc.** **Answered, 2026-11-29 (P1-F5-S1, #142).**
   - The doc said content is "moved … by tag". It now says the move goes by hash: the job uploads to a path that includes the SHA-256, reads it back, then deletes the quarantine copy. Nexus CE has no move.
   - Stage 5 of `cross-enclave-architecture.md` also names the CE approval stand-in and the index project. How it works is in [07-promote.md](../../../03-as-built/07-promote.md).

## Where things are

- The drop shape and the decision: `docs/drops-and-all-or-nothing.md`.
- S8's design: `docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md`.
- The intake job's design: `docs/superpowers/specs/2026-11-23-p1-f3-s2-intake-drop-design.md`.
- The later stories: the vault's feature notes for P1-F4 (Vet), P1-F5 (Promote), P1-F6 (Bundle build) and P1-F1 (S5, the catalog travels inward).
