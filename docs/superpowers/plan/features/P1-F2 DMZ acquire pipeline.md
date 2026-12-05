---
type: Plan
description: "Feature P1-F2: catalog-driven acquire in the DMZ, run by a DMZ GitLab with a fresh container per job on acquire01: OCI, RPM subset, raw files and oc-mirror, with acquisition records and a hash-listed drop."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-28
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T07:57:25-07:00}
---
# P1-F2 DMZ acquire pipeline

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F2`.

- **Goal:** a short-lived job, run by the DMZ GitLab (P.12) in a fresh container on acquire01, reads the catalog and pulls each product with the vendor's own tool. It checks vendor signatures or hashes, writes an acquisition record per file, and pushes a drop to the vetting enclave's quarantine intake (plan P.9).
- **Design reference:** `cross-enclave-architecture.md`, data plane stage 1, "Platform-specific handling", and principles 3 and 6.
- **Depends on:**
  - P1-F0-S0 (acquire01);
  - P1-F2-S0 (dmz-git01, the DMZ GitLab; P.12);
  - P1-F0-S4 (the DMZ-to-intake flow);
  - P1-F3-S1 (the intake);
  - P1-F1-S1 and P1-F1-S2 (the catalog).

## Stories

### P1-F2-S0 DMZ GitLab (dmz-git01)
- **Status:** done (2026-11-22): PR [#22](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/22), merged (main `7b59207`). **Issue:** [#21](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/21).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S0 DMZ GitLab, dmz-git01 (2026-11-22)]]
- **Story:** As the supply chain team, I want a GitLab instance in the DMZ that holds the catalog and runs the acquire pipeline, so that the DMZ works as the real implementation will, with GitLab only, and never needs a path into the vetting enclave.
- **Acceptance criteria:**
  1. dmz-git01 (10.77.0.121, 6 GB, 100 GB disk) is PXE-installed from the same `bootc/server` image as the other hosts, with **no uplink**: only acquire01 needs the internet. The Windows PC reaches it through the PXE VM.
  2. GitLab CE runs as a podman Quadlet from the bootstrap images, with HTTPS from the lab CA. It is built by the same playbooks as vet-git01 (P1-F1-S3), parameterised per instance rather than copied.
  3. The group `supply-chain` has the project `catalog`: protected main, MR-only, and it merges only on a passing pipeline. The pipeline runs the catalog tests, the validator and `check_closure.py` in the `catalog-tools` image.
  4. The catalog is seeded once, by MR, from this repo's `catalog/` (the `gitlab_seed.yml` pattern). From then on, the DMZ GitLab is the catalog's working home; the repo keeps the seed copy and the tools' source.
  5. dmz-git01 has no route to the vetting enclave, and the vetting enclave never connects to it (P1-F0-S4).
  6. `catalog/CHANGING.md` is updated: step 7 becomes an MR in the DMZ GitLab, and step 8's patch comes from there until P1-F1-S5.
  7. Backup and restore, as `gitlab_backup.yml` does for vet-git01.
  8. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F2-S1 A fresh container for every acquire job on acquire01
- **Status:** done (2026-11-22): PR [#24](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/24), merged (main `6e8dbee`). Branch `p1-f2-s1-acquire-runner`. **Issue:** [#23](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/23). **Rewritten 2026-11-22 (P.12):** GitLab runner, not GitHub Actions.
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S1 A fresh container for every acquire job on acquire01 (2026-11-22)]]
- **Story:** As the supply chain team, I want every acquire job to run in a brand-new container on the long-lived DMZ host, so that a compromised job leaves nothing behind for the next one and the DMZ holds no signing keys.
- **Scope (plan P.10):** acquire01 itself is *not* rebuilt per run. It is image-managed by bootc and upgraded or rebuilt from code when needed. Only the job containers are disposable.
- **Acceptance criteria:**
  1. gitlab-runner runs on acquire01 as a rootless podman Quadlet, with its image pinned by digest (a bootstrap item). It is registered to dmz-git01 with the tags `dmz,acquire`, `run_untagged = false`, and **runs only for protected branches** (`access_level = ref_protected`).
  2. Each job runs in a **fresh container** from the job image, through the rootless podman socket. The job image is the `acquire-tools` image (AlmaLinux 10.3, the UBI stand-in), digest-pinned in `bootstrap_built_images`. There is no cache and there are no shared volumes. The container and its volumes are removed when the job ends.
  3. The runner authentication token is created through the API by the admin playbook. It is stored only in the runner's config on acquire01, and it can only pick up jobs. **No admin token or PAT is on acquire01.**
  4. The only secrets a job sees are the Red Hat pull secret (P1-F2-S6) and the **write-only intake credential** (P1-F3-S1). Both are protected, masked CI/CD variables on dmz-git01. **There are no signing keys on acquire01 or dmz-git01**, and a check playbook asserts it.
  5. The acquire pipeline runs only on a schedule, or by hand from protected main. Pipelines from unprotected branches can't use the runner.
  6. **Proof of freshness:**
     - two consecutive jobs report different container IDs;
     - a marker file written by job 1 is absent in job 2;
     - after a job, `podman ps -a` and `podman volume ls` show nothing left behind.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F2-S2 Acquire container images by digest
- **Status:** done (2026-11-22): PR [#26](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/26), merged (main `24fa3fe`). Proven live in pipeline 36 (4 of 4 images). Branch `p1-f2-s2-acquire-oci`. **Issue:** [#25](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/25). Joe agreed to the listed-platforms change (AC1).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S2 Acquire container images by digest (2026-11-22)]]
- **Story:** As the supply chain team, I want images copied by digest, with the vendor's signature checked where one exists, so that a moved tag can't change what we carry.
- **Decided with Joe (2026-11-22):**
  - Until S5's drop exists, the job **verifies and then discards** the image content. Only the acquisition records are kept, as job artifacts.
  - The record format is S5 AC1's, fixed now in `catalog/schema/acquisition-record.schema.json`, so S2 to S4 all write the same records.
- **Acceptance criteria** (rewritten 2026-11-22; AC1 was `skopeo copy --all`):
  1. Each `oci` entry's images are acquired **by the digest pinned in the catalog**. The pinned index is fetched, and its bytes must hash to the pin. Each platform the entry lists (`source.platforms`, default `linux/amd64`) is taken from that index and copied with `skopeo copy --preserve-digests` into an OCI layout.
     - **Why not `--all`:** the catalog's `platforms`, its sizing (P1-F1-S0) and `CHANGING.md` step 6 carry only the listed platforms. `--all` would roughly triple each drop. A partial index (`--multi-arch`) would keep the index digest, but a registry later in the chain may refuse it.
  2. `cosign verify` runs where the vendor signs, with the key or identity pinned in the catalog. The key must match its pinned sha256, and the signature must cover the pinned digest in the pinned repository. Where there is no vendor signature, the record says `unsigned-digest-pinned`.
  3. **A digest mismatch fails the job:** the fetched index, every stored manifest and every blob are re-hashed. Unit tests in the job image prove each case fails.
  4. One JSON acquisition record per image, valid against the catalog's schema, kept as job artifacts.
  5. No regression: P1-F2-S1's checks still pass with the longer pipeline.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F2-S3 Acquire the RPM subset
- **Status:** done (2026-11-22): PR [#29](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/29), merged (main `2683d02`). Proven live in pipeline 46 (130 of 130 files). Branch `p1-f2-s3-acquire-rpm`. **Issue:** [#27](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/27).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S3 Acquire the RPM subset (2026-11-22)]]
- **Story:** As the supply chain team, I want the listed packages fetched with vendor metadata kept, so that errata reporting works downstream without pulling whole repos.
- **Same pattern as S2:** verify, then discard the content until S5's drop. Keep one acquisition record per file.
- **Acceptance criteria** (sharpened 2026-11-22 from what was measured; see the record):
  1. `dnf download` fetches each `rpm` entry's pinned builds (BaseOS, AppStream, CRB, EPEL, GitLab EE, gitlab-runner) from that entry's own `repo_url` only, in the pinned AlmaLinux 10.3 job image (`acquire-tools`).
  2. **Every package is checked, and any failure fails the job:**
     - `rpm -K` against **only** the catalog's pinned key, in a throwaway rpmdb. The key file's fingerprint must equal the pin.
     - Its sha256 must equal the checksum in the repo's own metadata. `rpm -K` doesn't cover the RPM's signature header, so this is what makes the record's digest true.
     - Its header NEVRA must equal the pin.
  3. The vendor's `repomd.xml` and `updateinfo` (and `modules.yaml`, where the repo has one; EL10 has none) are carried as-is, each checked against `repomd.xml`. `repomd.xml` is checked with the pinned key where the vendor signs it with that key (AlmaLinux). Elsewhere the record says the metadata rests on HTTPS only (EPEL doesn't sign it; GitLab signs it with a key the catalog doesn't pin).
  4. **The advisory pair:** each advisory an entry lists is in that repo's `updateinfo`, its fixed builds are carried, and so is an older build of each.
  5. One JSON acquisition record per file, valid against the catalog's schema, kept as job artifacts. The schema gains the RPM fields without changing what existing records mean.
  6. **No regression:** P1-F2-S1's and S2's checks still pass.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F2-S4 Acquire raw files
- **Status:** done (2026-11-22): PR [#30](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/30), merged (main `e1e5272`). Proven live in pipeline 54 (15 of 15 files). Branch `p1-f2-s4-acquire-raw`. **Issue:** [#28](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/28).
- **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S4 Acquire raw files (2026-11-22)]]
- **Story:** As the supply chain team, I want the long tail of vendor files fetched over HTTPS and checked against the vendor's published hash or signature, so that one path handles everything that isn't a repo or a registry.
- **Acceptance criteria** (sharpened 2026-11-22 from what was measured; see the record):
  1. Each `raw` entry with a `url` is downloaded from that versioned URL over HTTPS.
  2. **The SHA-256 must equal the catalog pin, and, where the vendor publishes a checksums file, that file's line too.**
     - Where the checksums file is signed, the signature is checked first: cosign keyless with the identity and issuer pinned in the catalog (syft, grype), or gpg with the pinned key (Red Hat's inline-signed `sha256sum.txt.gpg` for oc-mirror).
     - The checksums file and its signature are carried, so the vetting enclave can check them again offline.
  3. **The ClamAV database** is fetched with cvdupdate, the vendor's tool. It is pinned in the job image from hash-checked wheels, and its other dependencies come from dnf. Each `.cvd` must pass `sigtool --info`, and its version goes in the record.
  4. **`grype` and `grype-db`** become catalog entries (added 2026-11-22, [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]):
     - `grype` is the v0.122.1 release tarball, checked as in AC2.
     - `grype-db` is a vendor feed. Its URL and sha256 come from grype's own listing, and the record says that the listing rests on HTTPS only (it is unsigned).
  5. One JSON acquisition record per file, valid against the catalog's schema, kept as job artifacts.
  6. **No regression:** P1-F2-S1's to S3's checks still pass.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*

### P1-F2-S6 Acquire OpenShift content with oc-mirror
- **Status:** done (2026-11-24): [PR #48](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/48), merged (main `b915f0e`). dmz-git01 runs it (catalog !14 and !15, acquire !8 to !10, merged). The record: implementation notes, "P1-F2-S6". **Issue:** [#45](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/45). Built on P1-F3-S2's branch (PR #44). Branch `p1-f2-s6-oc-mirror` from `dd81e36`, worktree `Documents\claude-code\asc-p1-f2-s6-oc-mirror`.
- **Story:** As the OpenShift platform owner, I want OpenShift operator content mirrored to disk in the DMZ, so that it can cross into vetting the same way as everything else.
- **Acceptance criteria:**
  0. **First, from P1-F1-S0:** run `oc-mirror --v2 --dry-run` with the pull secret and replace the OCP estimates in `catalog/SIZING.md` with measured sizes, before any mirror-to-disk.
  1. The `ImageSetConfiguration` (v2) is generated from the catalog's `ocp-*` entries: a filtered operator catalog (one small operator, pinned channel and version), `additionalImages`, and the release, which is off by default.
  2. `oc-mirror --v2 -c isc.yaml file://…` (mirror-to-disk) runs with the Red Hat pull secret from a protected, masked CI/CD variable in the DMZ GitLab (P.12). The pull secret never lands in the drop.
  3. The archive size is checked against the drop budget.
  4. Every image digest in the archive is listed in the acquisition records.
  5. The oc-mirror version is pinned and recorded.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.

### P1-F2-S5 Acquisition records and the drop, pushed to the intake
- **Status:** done (2026-11-24): [PR #42](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/42), merged (main `916d824`). DMZ MRs catalog !12 and !13 and acquire !6 and !7 are merged. Design: `docs/superpowers/specs/2026-11-23-p1-f2-s5-drop-design.md`. Branch `p1-f2-s5-drop`, worktree `Documents\claude-code\asc-p1-f2-s5-drop`. **Issue:** [#41](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/41).
- **Decided with Joe (2026-11-23):** `catalog.bundle` waits for P1-F1-S5. The records' artifacts are kept 60 days in the lab; 1 year is the production recommendation.
- **From P1-F3-S1 (2026-11-22), the intake is ready:** `PUT ${INTAKE_URL}/<path>` with `INTAKE_USER`/`INTAKE_TOKEN` and `--cacert $INTAKE_CA`; these are protected CI variables on dmz-git01 `supply-chain/acquire`, so the job must run on a protected branch. **Drop paths must match the gateway's allow-list:** at most 8 segments, each 1-120 characters from `A-Z a-z 0-9 . _ -`, not starting with `.` (no `%`, `?` or `\`). A re-upload of the same path is refused (409), so each drop gets a unique ID in its path.
- **Story:** As the vetting team, I want every file to arrive in the quarantine intake with a record of where it came from and a hash list for the whole drop, so that I can verify the drop on arrival and trace any file back to its vendor.
- **Acceptance criteria:**
  1. There is one JSON acquisition record per file or image: product ID, source URL, time, vendor hash or digest, verification method and result, tool and version, and the catalog commit.
  2. The drop layout is `drop-<yyyymmdd>-<n>/`, containing `content/`, `records/`, `catalog.bundle` (P1-F1-S5) and `SHA256SUMS` covering every file.
  3. The job's last step **pushes** the drop over HTTPS to the intake on vet-store01 with the write-only credential. `SHA256SUMS` is uploaded **last**, as the "drop complete" marker.
  4. A failed or partial push fails the job. The job can't delete or overwrite what it already pushed, so the intake job rejects the incomplete drop (P1-F3-S2), and the next run uses a new drop ID.
  5. The job fails if the drop exceeds the budget.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
- **Changed 2026-11-21 (P.9):** this was "written to media #1".

### P1-F2-S7 End-to-end: a catalog change through to a verified drop
- **Status:** done; [PR #128](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/128) merged 2026-11-28 by Joe, after a live proof the same day. DMZ MR !35 started acquire 204, which sealed catalog, feed and `ocp` drops; the intake loaded them and the join said `JOIN OK`. A drop missing a file was rejected, and its re-send loaded. 7 of 9 checks passed; the 2 failures were stale 403 checks, already fixed on `main` by #121 ([#126](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/126)). The first try failed on a CDN read ([#127](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/127)). Joe merged import MR !39, which started vetting pipeline 755. Target A's `ocp-operators` pin moves by manifests MR !13. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S7 End-to-end, a catalog change through to a verified drop (2026-11-28)]]. **Issue:** [#123](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/123).
- **Story:** As the supply chain team, I want one end-to-end run that takes a catalog change all the way to a drop verified at the intake, so that we know the pieces built story by story work together, not just one at a time.
- **Acceptance criteria** (draft; refine when S5 is done):
  1. **One command** (`lab/playbooks/e2e_acquire.yml`) starts from a known state:
     - it makes a small catalog change by MR in dmz-git01 and merges it once its pipeline passes. **The first real one (Joe, 2026-11-24):** move `ocp-operators`' index pin from `sha256:8d13b908…` (S6's pin) to the current `v4.22` digest, and re-read `file-integrity-operator`'s `stable` head with it. **Read the digest fresh** (`skopeo inspect --raw … | sha256sum`, catalog/CHANGING.md): Red Hat rebuilt the index twice on 2026-11-24 alone (`48c715dc…`, then `3a76a1fa…`);
     - it runs the acquire schedule and follows the drop to the intake.
  2. **Everything joins up:**
     - every catalog entry the acquire jobs cover (S2 to S4, and S6 when enabled) has exactly one record per file or image in the drop;
     - every record names the catalog commit that was just merged;
     - the drop's `SHA256SUMS` verifies at the intake (P1-F3).
  3. **Every story's check passes in sequence:** the P1-F2-S1 to S5 check playbooks, and P1-F3's checks as far as they exist, with one summary at the end.
  4. **A failure is caught end to end:** an incomplete or altered drop is rejected at the intake, and the next run uses a new drop ID.
  5. The run and its result are recorded in the implementation notes, and it can be re-run on demand (for example after a pin moves).
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Order (2026-11-24):** best run after S8 and S9, so it covers change-only acquiring.

### P1-F2-S8 Acquire only what changed
- **Status:** done (2026-11-25): [PR #63](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/63), merged (main `8edaade`). dmz-git01 runs it (intake !3, acquire !11, catalog !16 merged on 2026-11-24). All six checks in `acquire_changed_checks.yml` passed, and so did the S1 to S6 and intake checks, after five fixes to the check playbooks. Proof: pipeline 159 (nothing new), 160 (`RESEND=syft`), 161 (one kind fails), 126 (a catalog merge) and 178. The record: implementation notes, "P1-F2-S8". Plan: `docs/superpowers/plans/2026-11-24-p1-f2-s8-changed.md`. **Issue:** [#47](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/47). Branch `p1-f2-s8-changed`, worktree `Documents\claude-code\asc-p1-f2-s8-changed`. Design: `docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md`. Downstream notes: `docs/drops-downstream.md`. Screenshots: [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]], P1-F2-S8.
- **Decided with Joe (2026-11-24):**
  - **Option C, one drop per kind of content** (`docs/drops-and-all-or-nothing.md`). Joe sees C's listed cons as differences, and likes each kind being acquired, sealed and dropped on its own.
  - **The ledger is a protected `sent` branch in `acquire`**, pushed with the job token (no new secret).
  - **Feeds are a fifth kind, `feed`,** with their own job and drop. A failed file still fails its whole kind, so this keeps a bad raw file from holding back the AV and scanner feeds.
- **Why:** today every run downloads and sends every catalog entry again. The lab carries a few GiB. Production carries several terabytes, so re-sending unchanged content every run isn't workable. Each entry is already an exact pin, so "did it change?" becomes "has this pin been sent?"
- **Story:** As the supply chain team, I want the acquire pipeline to send only pins it hasn't sent before, so that terabytes of unchanged content aren't downloaded and transferred again on every run.
- **Acceptance criteria** (draft; refine when the story starts):
  1. **A ledger of sent pins, kept in the DMZ.** The vetting side can't tell the DMZ what arrived, because nothing flows back out. Each entry names the pin and the drop it went in:
     - an image digest;
     - an RPM build and its sha256;
     - a raw file's sha256;
     - an `ocp` entry's whole pin set.
     
     The ledger is the protected `sent` branch of `acquire` on dmz-git01, with one file per sealed drop (`sent/<drop>.json`), as P1-F3-S2's `drops` branch does on the vetting side.
  2. **A pin is marked as sent only after its kind's drop is sealed:** after that drop's `SHA256SUMS` uploads. A failed or unsealed drop marks nothing, and other kinds' drops are unaffected.
  3. **Each acquire job skips a sent pin before downloading it,** and says so (`SKIP <id> <pin> sent in <drop>`).
  4. **A kind with nothing new sends nothing.** No drop of that kind is uploaded, and its job passes with a clear `NOTHING NEW <eco>` line.
  5. **Triggers:** a merge to the catalog's `main` starts a run. The scheduled run stays as a safety net (daily in the lab, weekly in production).
  6. **Resend by hand** (Joe): a pipeline variable resends named entries, or everything, while ignoring the ledger. The ledger records the resend. Use it when the vetting side reports a drop was rejected or lost.
  7. **Feeds are the exception** (Joe): ClamAV, the Grype database and similar feeds change daily by design. They're already marked as feeds in the catalog (`source.feed`). They're acquired every run in their own `feed` job and drop, with no ledger skip.
  8. **oc-mirror:** an `ocp` entry counts as sent while its pin set is unchanged. A changed entry is mirrored in full, because oc-mirror's incremental archives need history kept between runs, and each job runs in a fresh container. Keeping that history is a later question.
  9. **One drop per kind of content** (option C, Joe, 2026-11-24): `drop-<yyyymmdd>-<iid>-<eco>`, each sealed by its own acquire job. The layout inside a drop doesn't change. The intake job (P1-F3-S2) changes in one place: its drop-name pattern accepts the `-<eco>` suffix. Each drop is still loaded whole or not at all.
  10. **Remove S6's stopgap:** the nightly schedule's `ACQUIRE_OCP=false` (Joe, 2026-11-24, option A). oc-mirror's tar changes bytes every run, so until the ledger exists, a daily OpenShift mirror would add about 4.9 GiB a night to quarantine. With the ledger, an unchanged `ocp` entry is skipped anyway.
  11. **Screenshots:** one to three, with no secrets visible, in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under P1-F2-S8. For example, a run that skips everything, and a resend.

### P1-F2-S9 Repo snapshot entries
- **Status:** done; [PR #117](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/117) merged 2026-11-28, after a live proof the same day. All 1,121 AlmaLinux 10.3 BaseOS packages (4.1 GiB) crossed as one snapshot: a 4-minute acquire job and a 23-minute vetting run, 1,125 passed. A second run sent only the metadata. The entry is commented out again. Also closes #58 (a pinned metadata key, now on `gitlab-runner-rpm`). Left: check the 2026-11-29 nightly. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F2-S9 Whole-repo RPM snapshots: live proof on AlmaLinux 10.3 BaseOS (2026-11-28)]]. **Issue:** [#82](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/82).
- **Why:** pinning every package build doesn't scale to whole vendor repositories. A whole repo can be pinned as a snapshot by its signed metadata instead. Design doc 03 planned RHEL repositories this way with Satellite content-view versions, but the solution won't use Satellite (P.15, 2026-11-26), so this path carries them. The vendor's signatures still prove every package (Joe: "logistically more manageable", with no loss of confidence that only approved software gets in).
- **Found 2026-11-26 (web check, read-only):** AlmaLinux 10.3 signs `repomd.xml` (`repomd.xml.asc`) for BaseOS, AppStream and CRB with the package key, `DEE5C11CC2A1E572`, so no new key is needed for AlmaLinux. #58's case (a separate metadata key) is GitLab's runner repo. Sizes: BaseOS 1,104 packages, 3.93 GB; AppStream 5,414, 12.7 GB; CRB 1,377, 13.3 GB. BaseOS is the proof repo.
- **The race (found 2026-11-26):** mirrors keep only the current `repomd.xml`. If a person approved each snapshot first, upstream could move before the fetch, and the approved snapshot couldn't be fetched.
- **Decided 2026-11-26 (Joe): approve the source once.** The catalog pins the repo URL and its signing key, reviewed once. Each run takes the snapshot that is current, checks it against the pinned key, and records its `repomd.xml` hash. People approve again at vetting and when a release is cut. With the weekly cadence (P.16), this keeps a vetted set ready. No race handling, staging or proposal job is needed. It supersedes the same day's "fetch when proposing"; Renovate and a Nexus proxy were weighed and not needed here.
- **Story:** As the supply chain team, I want a whole RPM repository carried as a signed, recorded snapshot each run, so that large vendor repos follow upstream with no pin per package and no per-snapshot change.
- **Acceptance criteria** (draft; refine when the story starts):
  1. **A new RPM source type:** a repo URL plus its pinned signing key. The commented-out `almalinux-10-full-reposync` entry is the starting shape. The validator accepts it, and still rejects a repo with no pinned key. *(Proposed: an optional, separately pinned metadata key, which would also settle #58.)*
  2. **The acquire job checks the snapshot:**
     - the `repomd.xml` it fetches must carry a valid signature from the pinned key, or the job fails;
     - it then fetches every package `primary.xml` lists;
     - each package must match its sha256 there and pass `rpmkeys -K` with only the pinned key.
  3. **The snapshot is recorded.** The acquisition record holds the `repomd.xml` sha256, its signature, and the time fetched. Vetting and every later record can name the exact snapshot.
  4. **With S8, only new packages travel.** The first sync is full; after that, only packages the ledger hasn't seen.
  5. **Proven on one repository, once** (Joe: one is enough): AlmaLinux 10.3 BaseOS, the smallest (1,104 packages, 3.93 GB). Its drop must pass the intake job and load into quarantine.
  6. **After the proof, the entry is commented out** (like the other full-reposync entries), so routine runs don't pull it again. The proof's size and run time go in the implementation notes for production planning.
  7. **Manifests:** a system's `channel` entry follows each vetted snapshot, and its lockfile records the exact builds. A `pinned` entry stays put until its owner moves it.
  8. **Screenshots:** one to three, with no secrets visible, in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under P1-F2-S9.
  9. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
