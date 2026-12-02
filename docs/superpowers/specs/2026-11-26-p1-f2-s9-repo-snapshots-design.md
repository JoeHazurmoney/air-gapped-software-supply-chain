# P1-F2-S9: whole-repo snapshot entries (design)

- **Story:** P1-F2-S9, issue [#82](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/82). It also settles [#58](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/58) (pin repo-metadata signing keys).
- **Branch:** `82-p1-f2-s9-repo-snapshots`, from `main` at `cfa761f`. **Worktree:** `Documents\claude-code\asc-82-p1-f2-s9-repo-snapshots`.
- **Feature note (vault):** `plan/features/P1-F2 DMZ acquire pipeline.md`, section P1-F2-S9. Plan decisions P.15 and P.16 in `plan/phased-plan.md`.
- **Status:** approved by Joe, 2026-11-26.

## Why

Pinning every package build doesn't scale to a whole vendor repository. AlmaLinux 10.3 BaseOS alone lists 1,104 packages.

The solution won't use Red Hat Satellite (P.15). So whole repositories must travel the same acquire, vet and bundle path as everything else.

In production, acquiring and vetting run once a week (P.16). That keeps a vetted set of patches ready. The team bundles it and cuts a release to a target when they choose.

## The decision this design rests on

**Approve the source once** (Joe, 2026-11-26). The catalog pins the repo URL and its signing key, and a person reviews that once. Each run takes whatever snapshot the mirror serves now. It checks that snapshot against the pinned key, and records its `repomd.xml` hash. People approve again at vetting and when a release is cut.

Approaches weighed the same day:

| Approach | Trade-off | Outcome |
|---|---|---|
| Approve the source once; take and record each snapshot | No per-snapshot review before fetching. Simplest: no race, no staging, no proposal job. | **Chosen** |
| Pin each snapshot's `repomd.xml` hash; a person approves each one first | Mirrors keep only the current `repomd.xml`, so upstream can move between approval and fetch. Needs staging ("fetch when proposing") or a retry loop. | Rejected: chosen first, then replaced once the weekly cadence was clear |
| Renovate opens the per-snapshot MR | Good at proposing updates, but doesn't solve the race. | Not needed for S9. It may still suit pinned images and files later. |
| A Nexus proxy repo in the DMZ | Follows upstream metadata and keeps no snapshots. It adds a store to the thin DMZ, plus RAM the lab doesn't have (P1-F0-S7). | Rejected |

The vendor's signatures still prove every package. Joe's test for S9 was "no loss of confidence that only approved software gets in", with approval counted at vetting.

## What already exists

`lab/seed/dmz-acquire/bin/acquire_rpm.py` (P1-F2-S3) does most of the work for a pinned subset:

- It pins the key: exactly one primary key, with the pinned fingerprint, in a throwaway GnuPG home and rpmdb.
- It fetches `repomd.xml` and `repomd.xml.asc`. It labels the signature `pinned-key`, `other-key` (GitLab's repos) or `unsigned`, and fails a bad one.
- It fetches `primary.xml`, checked against `repomd.xml`, and indexes every package with its sha256 and size.
- It downloads the pinned NEVRAs with one `dnf download`. It checks each one's sha256, size and header NEVRA, and runs `rpmkeys -K` against the pinned key only.
- Every record already carries `repo_metadata`: `revision`, `repomd_sha256` and `signature`.

The ledger (`ledger.py`, P1-F2-S8) keys an RPM pin as `rpm:<repo url>:<nevra>`, with the package's sha256.

The vetting re-check (`lab/seed/vetting/bin/check_rpm.py`, P1-F4-S1) re-checks the key, each package and the repo metadata. It doesn't compare NEVRAs with the catalog's list. That's P1-F4-S3, not yet built.

## Goals

1. **A whole-repo RPM entry.** The source names a repo URL and says "every package", with no package list. The verification block pins the package key as today.
2. **An optional pinned metadata key** for any RPM entry. It's for vendors who sign `repomd.xml` with a different key from their packages. GitLab's runner repo is the known case (#58).
3. **A whole-repo entry needs a verified signature on its metadata.** `repomd.xml.asc` must verify against the pinned metadata key, or the package key when no metadata key is pinned. `other-key` and `unsigned` fail the entry.
4. **Every package `primary.xml` lists** is fetched and checked exactly as a pinned package is today.
5. **The snapshot is recorded.** Every record of the entry names the same `repomd_sha256` and `revision`. A reader can name the exact snapshot a drop carried.
6. **Only new packages travel (S8).** The first run is a full sync. Later runs skip NEVRAs the ledger has sent, and the metadata files always travel.
7. **The rest of the pipeline accepts the entry.** That covers the validator, the closure check, the sizing tool, the manifest validator, the intake job and the vetting re-check.
8. **Proven once on AlmaLinux 10.3 BaseOS** (Joe: about 4 GB is the right proof). Its drop passes the intake job and loads into quarantine.
9. **After the proof, the entry is commented out,** like the other full-reposync entries. Its size and run time go in the implementation notes for production planning.

## Non-goals

- **A review before each snapshot is fetched.** That was weighed and rejected above.
- **Renovate, or any job that proposes catalog changes.** It isn't needed for S9.
- **Lockfiles.** A system's lockfile, the exact builds a release carries, belongs to P1-F6-S1 (resolve the manifest). S9 only makes the manifest validator handle whole-repo entries.
- **Catalog match in vetting** (P1-F4-S3). S9 records what that story needs: for a whole-repo entry, "in the catalog" means listed in a `primary.xml` whose `repomd.xml` the pinned key signed.
- **Repos other than BaseOS in the proof.** AppStream (12.7 GB) and CRB (13.3 GB) stay commented out.
- **Keeping old snapshots in the DMZ.** Nothing is staged between runs. Jobs stay fresh (P1-F2-S1).

## Anti-goals

These would make S9 a failure even if the proof passed.

- **A whole-repo entry trusts unsigned or unpinned metadata.** Without a pinned signature on `repomd.xml`, a mirror could add any package it signed for another reason. Goal 3 is the guard.
- **A package passes without its own signature check.** The metadata signature is not a substitute for `rpmkeys -K` on each package.
- **The pinned-subset entries change behaviour.** Today's eight RPM entries must acquire, record and ledger exactly as before, unless a metadata key is now pinned for them.
- **A second secret, or state carried between jobs.** The proof uses the existing job, its token and the ledger.
- **The routine nightly pulls 4 GB.** The entry is enabled for the proof only, then commented out.

## Constraints

- **Catalog rules (`validate_catalog.py`).** A repo URL must name the minor release (`FLOATING`, lesson I1.1), unless `major_only_reason` explains why not. BaseOS uses `.../almalinux/10.3/BaseOS/x86_64/os/`. When 10.4 ships, 10.3 moves to `vault.almalinux.org`.
- **AlmaLinux signs its metadata with the package key** (checked 2026-11-26): `repomd.xml.asc` exists for 10.3 BaseOS, AppStream and CRB, from key `DEE5C11CC2A1E572`. That's the key `almalinux-10-baseos` already pins. So BaseOS needs no metadata key.
- **GitLab's runner repo signs metadata with `F6403F6544A38863DAA0B6E03F01618A51312F3F`** (docs.gitlab.com, "package signatures"). Its packages use `931DA69CFA3AFEBBC97DAA8C6C57C29C6BA75A4E`. Pinning the metadata key for `gitlab-runner-rpm` is #58's proof.
- **Evidence comes from #57, so S9 is built after it.** On `main`, nothing writes drop evidence yet. The vetting re-check (`check_rpm.py`) finds no key copy and returns `NOT_CHECKABLE`. Drops start carrying the vendor's key as evidence in #57, draft PR #61, which is stacked on #56 and #50. **S9's implementation starts once PR #61 has merged** *(Claude's call)*. S9 then owns the metadata key's evidence: a new role in `evidence.FILES`, its record value, and the second key file. "Passes the vetting re-check" means every check `passed`.
- **Size.** BaseOS 10.3 is 1,104 packages and 3.93 GB. A drop's budget is 25 GiB. vet-store01's Nexus disk had about 197 GB free.
- **Lab compute (P1-F0-S7).** acquire01 may shrink from 4 GB of RAM. A 1,104-package fetch must not hold the whole repo in memory. The job's `/tmp` is on the container's disk, not tmpfs (the runner config mounts no tmpfs), and acquire01 had about 190 GB free.
- **Vetting disk and time.** The vetting job's timeout is 3 hours. `check_rpm.py` keeps every fetched package until its group ends, so a whole-repo group would need about 3.9 GB at once. S9 changes it to delete each package after its checks.
- **Schema order.** The acquire job validates records against the schema on the catalog's `main`. So the catalog MR with `pinned-metadata-key` and `whole_repo` merges before the acquire MR that emits them. That reverses the usual "acquire first" order, so the plan must say which MR goes first.
- **DMZ changes go by MR** (`gitlab_seed.yml`). Joe merges them, or OKs Claude merging with `gitlab_seed_merge=true`. Merge the acquire MR before a catalog MR that depends on it.
- **Don't run a DMZ change or check across 02:00 UTC.** The nightly runs then.
- **The job image:** AlmaLinux 10, Python 3.12, standard library and `jsonschema`. Unit tests run in the job images on the PXE VM (`run-tests.sh`).

## The design

### 1. The catalog entry

`source_rpm` gains one way to say "every package". Proposed shape:

```yaml
id: almalinux-10-baseos-snapshot
ecosystem: rpm
source:
  repo_url: https://repo.almalinux.org/almalinux/10.3/BaseOS/x86_64/os/
  whole_repo: true          # instead of packages:
verification:
  method: gpg
  gpg_fingerprint: EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572
  gpg_key_url: https://repo.almalinux.org/almalinux/RPM-GPG-KEY-AlmaLinux-10
  # Optional, any rpm entry (#58). Absent: the package key must sign repomd.xml.
  # metadata_gpg_fingerprint: ...
  # metadata_gpg_key_url: ...
```

- `whole_repo: true` and `packages` are mutually exclusive, and exactly one is required. `advisories` is not allowed on a whole-repo entry *(Claude's call)*. Its pair check needs an older build, and a mirror may keep only the newest one. The advisory demo stays on the subset entries.
- `metadata_gpg_fingerprint` and `metadata_gpg_key_url` come as a pair, on `rpm` entries only.
- The new entry gets its own ID, so `almalinux-10-baseos`, the pinned subset other entries `require`, stays as it is. The old comment-only `almalinux-10-full-reposync.yaml` is replaced by a commented-out example in this shape, or by this entry once it is commented out after the proof. *(Builder's call.)*
- `size_bytes` comes from the sizing tool, as for other entries.

### 2. Acquiring

`acquire_rpm.py` handles both entry kinds in one code path. For a whole-repo entry:

- **The metadata signature must verify against a pinned key.** The metadata key is used when one is pinned, the package key otherwise. Anything else fails the entry. A new code such as `METADATA_SIGNATURE_REQUIRED` covers `other-key` and `unsigned`.
- **The package list is `primary.xml`.** Every package it lists becomes a pinned NEVRA for this run, minus the ones the ledger has sent.
- **Fetching.** Today one `dnf download` fetches a short list. For 1,104 packages, fetching each `location href` from `primary.xml` over HTTPS may be simpler and more predictable. It streams to disk with bounded parallelism. *(Builder's call; the checks after the fetch are unchanged either way.)*
- **Checks per package are unchanged:** sha256 and size against `primary.xml`, header NEVRA, and `rpmkeys -K` with the package key only.
- **Metadata files travel every run:** `repomd.xml`, its `.asc`, `primary.xml`, and every `updateinfo` and `modules` file. They are small, and vetting needs the whole snapshot's metadata to re-check any package from it.
- **For a pinned-subset entry with a pinned metadata key,** the signature label becomes a pinned verification instead of `other-key`. Without a metadata key, behaviour is exactly as today.

### 3. The record

- `repo_metadata.signature` gains `pinned-metadata-key`: verified against the entry's pinned metadata key. Adding an enum value doesn't change a field's meaning, so `schema_version` stays 1.
- Every record of a whole-repo entry carries the same `repo_metadata`, which is the snapshot's identity. No new field is needed.

### 4. The ledger

`ledger.py` builds pin keys from the catalog before anything is fetched. A whole-repo entry has no package list to build them from. Today's keys, `rpm:<repo url>:<nevra>`, name no entry, and the subset entry `almalinux-10-baseos` shares BaseOS's URL. So *(Claude's call)*:

- **A whole-repo entry gets its own key space,** with the entry ID in the key, for example `rpm-repo:<id>:<nevra>` (sha256 still required). The subset entries' keys don't change, so the existing ledger stays valid.
- Its first run is then a true full sync, and each snapshot's group in vetting is whole. The 40 or so packages both entries carry are sent twice. The intake already stores by sha256, so that costs only transfer.
- `read` returns every sent key under the entry's prefix. The acquire script skips those NEVRAs once it has `primary.xml`.
- `--pins-out` lists the NEVRAs actually moved, as today, so `write` records them.
- A resend of the entry by ID clears only its own keys.

### 5. The rest of the pipeline

| Tool | Change |
|---|---|
| `catalog/schema/catalog-entry.schema.json` | `whole_repo`; the metadata key pair; the exactly-one rule |
| `validate_catalog.py` | Accepts both shapes. Still rejects a missing key pin and a floating URL. |
| `check_closure.py` | A whole-repo entry carries every package in its repo. Builder's call: count them from a measured `primary.xml`, or skip closure for whole-repo entries with a warning. |
| `catalog/sizing/measure.py`, `candidates.yaml` | Size from the sum of `primary.xml` sizes. `candidates.yaml` lists `almalinux-10-full-reposync` by ID, so it follows the new entry's ID. |
| `validate_manifest.py` | A whole-repo entry may be listed with `channel`. `pinned` on one is an error, because the catalog carries no version to pin. |
| Intake job (P1-F3-S2) | Expected to need no change: it loads files under the drop's record paths. Confirm it with the proof. |
| `check_rpm.py` (vetting re-check) | Accepts a pinned metadata key and its evidence copy. Re-checks a whole-repo group the same way as a subset group. |
| `lab/README.md`, `catalog/README.md`, `catalog/CHANGING.md` | The new shape, when to use it, and the metadata key |

### 6. The proof

1. Measure BaseOS fresh, and write its size into the entry.
2. Add the entry to the DMZ catalog by seed MR, with the acquire changes merged first.
3. Run the acquire pipeline for `rpm` only (`ACQUIRE_ONLY_RPM`), outside 01:40 to 02:20 UTC. Record the run time, the drop size, and acquire01's peak memory. The last one feeds P1-F0-S7.
4. The intake job loads the drop into quarantine. The vetting re-check passes it.
5. Run again, and show the second run sends only the metadata files: nothing new, or only the packages that changed upstream.
6. Comment the entry out by seed MR. Record the size and run time in the implementation notes.
7. #58's proof: pin the metadata key for `gitlab-runner-rpm`, and show its records say `pinned-metadata-key`.

## Acceptance criteria

1. An entry with `whole_repo: true` validates. One with both `whole_repo` and `packages`, or neither, fails. One with no key pin fails.
2. A whole-repo run fails when `repomd.xml.asc` is missing, made by an unpinned key, or invalid.
3. Every package in `primary.xml` is checked (sha256, size, NEVRA, `rpmkeys -K` with the pinned key). A download error is retried first. A package that still fails stops the run, and nothing is sent.
4. Every record of the entry names the same `repomd_sha256` and `revision`.
5. A second run sends only what the ledger hasn't seen, plus the metadata files.
6. `gitlab-runner-rpm` with its metadata key pinned records `pinned-metadata-key`. Without it, the record says `other-key`, as today.
7. The eight existing RPM entries acquire and record exactly as before (the unit tests and one check run).
8. The BaseOS proof passes the intake job, loads into quarantine and passes the vetting re-check. Its size, run time and acquire01's peak memory are recorded.
9. After the proof, the entry is commented out, and the nightly carries no whole-repo entry.
10. One to three screenshots, with no secrets visible.

## Risks

- **A whole-repo entry is a bigger trust surface.** Any package the vendor signs and lists is carried, including ones no system needs. That's by design: manifests and the bundle builder pick what each target gets.
- **Upstream moves mid-run.** The job fetches `repomd.xml` first, then files it names. If the mirror swaps metadata mid-run, a file's hash fails and the run fails. The next run picks up the new snapshot. That's acceptable at a weekly cadence.
- **acquire01's memory.** If acquire01 has been shrunk under P1-F0-S7, the proof is its heaviest RPM run. Watch it, and record the peak.

## One bad package: all or nothing, with retries

**Decided (Joe, 2026-11-26).** Today any failed file makes `acquire_rpm.py` exit 1. The job then stops before push, seal and the ledger write, so nothing is sent. That stays true for whole-repo entries, with one addition:

- **A download error is retried** a few times before it counts as a failure. *(The count and back-off are the builder's call.)*
- **A package that fails its hash or signature check stops the run,** and nothing is sent. A bad signature in a signed vendor repo deserves a person's look.
- Every drop is therefore a complete snapshot.

The alternative was sending the good packages and failing the job. It keeps patches flowing, but a drop could be a partial snapshot, and the shared job script and ledger rules would change.

## Left to the builder

- Fetch with `dnf download` or by `location href`.
- `check_closure.py`: count a whole-repo entry's packages, or skip with a warning.
- The new entry's file and ID, and what happens to `almalinux-10-full-reposync.yaml`.
- New error codes' exact names, following each tool's existing style.
