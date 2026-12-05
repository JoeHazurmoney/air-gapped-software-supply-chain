---
type: Plan
description: "Feature P1-F4: the vetting pipeline: re-check vendor signatures, ClamAV scan, catalog match, a vetting record per file, SBOMs and scans per image and RPM, vetting that starts when the catalog merges, and a promotion decision by policy."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-28
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T07:25:08-07:00}
---
# P1-F4 Vet

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F4`.

- **Goal:** everything in quarantine is judged once, here, and nothing from the DMZ's verdict is trusted.
- **Design reference:** `cross-enclave-architecture.md`, data plane stage 4, and principle 2.
- **Depends on:** P1-F3 (content in quarantine).
- **Applies to every story (P.14):** analysis runs in disposable containers with no network and no route to the signing service. **Phase 1 exception (Joe, 2026-11-24):** S1's job fetches from Nexus and checks in one container that can reach only the enclave. P1-F0-S4's firewall zones tighten this later. It runs under a role that can read quarantine and write vetting records, and nothing else: it can't write to `approved-*` or promote.
- **Phase 2 adds:** licence checks, SBOMs for raw content, Trivy as a second vulnerability scanner, and signed attestations. Image SBOMs and the Grype scan moved into Phase 1 as S5 (Joe, 2026-11-22, after the [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]).
- **The automatic flow after a catalog merge (Joe, 2026-11-26).** Once a person merges a catalog import, everything runs on its own until a person must decide. Vetting starts (S6). Each passing item gets a promotion decision by written rules (S7). `auto` items promote at once, and `approval` items wait for a person (P1-F5-S1). Then a bot opens an MR on each affected target's manifest (P1-F1-S8). Nothing reaches a target until a person merges that MR. This moved into Phase 1:
  - RPM SBOMs and scans (S5), so the rules cover RPMs as well as images;
  - wd2l's gate rules (S7), made stricter for Criticals. They were P3-F1's starting policy.

## Stories

### P1-F4-S1 Re-check vendor signatures and hashes
- **Status:** done (2026-11-26). Part B, the vetting job, is done: [PR #64](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/64), merged (main `6d1bdc7`), tested live on 2026-11-25. Joe closed #55. Part A, [#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57), is deployed and proven live (2026-11-26); [PR #61](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/61) merged (main `f1ab045`). Acceptance test 3 passed live: resent drop 180's images and 19.6.1 RPMs `passed` (vetting #457); a swapped key (`KEY_MISMATCH`) and a mismatched index (`NOT_PINNED`) were `rejected` (pipelines 464, 466). Screenshots 04-06. **Issue:** [#55](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/55) (B), #57 (A).
- **Story:** As the vetting team, I want every vendor signature and hash checked again inside the enclave, so that a compromised DMZ can't vouch for content.
- **Acceptance criteria:**
  1. The checks, all against the pins in the **reviewed GitLab catalog** rather than the DMZ's records:
     - RPMs: `rpm -K`;
     - images: digest, plus `cosign verify` where the vendor signs;
     - raw files: SHA-256 or signature;
     - oc-mirror: every image digest in the archive.
  2. Any failure marks the file `rejected`, and it stays in quarantine.
  3. Tool versions are recorded.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S2 Malware scan
- **Status:** done (2026-11-27): [PR #99](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/99) merged (main `003afd7`), approved by Joe. Live proof: vetting !4 and !5 merged; no malware on real drops; EICAR rejected; Task 13 scans each RPM payload member (Joe); job cap 1,800 MB on a 7 GB vet-git01 (Joe). Follow-up [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97). Design and plan approved by Joe (2026-11-26): `docs/superpowers/specs/2026-11-26-p1-f4-s2-malware-scan-design.md` and `docs/superpowers/plans/2026-11-26-p1-f4-s2-malware-scan.md` on branch `85-p1-f4-s2-malware-scan`. Main calls: `clamscan` runs in the `vet-drops` job on vet-git01 under a memory cap, gated by a read-only memory measurement first (fallbacks: a separate scan job or VM, or `clamd` on vet-store01); the database is the newest feed drop whose ClamAV files passed vetting; any detection rejects; EICAR rides as a mislabelled `grype-db` in the negative test. Builds after #57. **Issue:** [#85](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/85).
- **Story:** As a security officer, I want every file scanned for malware with current signatures, so that known-bad content is stopped before promotion.
- **Acceptance criteria:**
  1. `clamscan` runs on every file and image layer, using the ClamAV database that came in through the chain itself, on the latest drop.
  2. Any detection marks the file `rejected`.
  3. The record holds the scan result and the database version.
  4. **Negative test:** the EICAR test file, added as a catalog entry in a test drop, is rejected.
  5. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  6. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S3 Catalog match
- **Status:** done. Proven live 2026-11-27; [PR #110](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/110) merged 2026-11-28. Six real drops passed the match, and the extra drop was 1 passed, 2 rejected `NOT_IN_CATALOG`. The vetting cap is now 2,000 MB. Joe: an unknown catalog import means every newer drop waits (capped). Follow-ups [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95), [#96](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/96). Design and plan approved by Joe (2026-11-26): `docs/superpowers/specs/2026-11-26-p1-f4-s3-catalog-match-design.md` and `docs/superpowers/plans/2026-11-26-p1-f4-s3-catalog-match.md` on branch `86-p1-f4-s3-catalog-match`. Main calls: every item gets one `catalog-match` check (always last); RPMs match by their signed header NEVRA; an item the catalog doesn't name is `rejected` and the rest proceeds; a drop waits up to 7 days while a catalog import that touches it is in review (Task 8, droppable). Why it matters: the AlmaLinux key signs about 1,100 BaseOS packages but the entry names 32, and S1 passes the others today. Builds after #57. **Issue:** [#86](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/86).
- **Story:** As the supply chain owner, I want content that isn't in the reviewed catalog rejected, so that only approved products can ever reach a target.
- **Acceptance criteria:**
  1. Every file's product ID and its version or digest must match an entry in the **merged** GitLab `catalog`.
  2. **Negative test:** a drop containing an extra file that is not in the catalog has that file rejected, and the rest proceeds.
  3. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  4. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S4 Vetting record per file
- **Status:** done. Proven live 2026-11-27; [PR #113](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/113) merged 2026-11-28. Eight real drops now have 165 records on the `vetting` branch, in `records/sha256/<xx>/<hash>/<drop>/`. A manual run records `source: web` and a scheduled run `source: schedule`, both with `started_by` `root` here. A wrong hash gives a `rejected HASH_MISMATCH` record. **AC2 is split:** the "indexed in the `bundles` project" half is done here, by the path. The "stored next to the file in the approved store" half moved to P1-F5-S1, which now has it as AC10 (added by P1-F4-S4, for Joe's review). Joe: two-level layout `records/sha256/<xx>/<hash>/<drop>/…`. Follow-up [#98](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/98). Design and plan approved by Joe (2026-11-26): `docs/superpowers/specs/2026-11-26-p1-f4-s4-vetting-record-design.md` and `docs/superpowers/plans/2026-11-26-p1-f4-s4-vetting-record.md` on branch `87-p1-f4-s4-vetting-record`. Main calls: records are built from S1's verdict and stored on `bundles`' `vetting` branch by SHA-256, so the path is the index. The approver in Phase 1 is whoever started the pipeline. `scan_db` and `catalog_match` from S2 and S3 are carried into the record. The branch includes S3's branch until [PR #110](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/110) merges. **Issue:** [#87](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/87).
- **Story:** As an auditor, I want one record per file of what was checked and the result, so that the approval of every file can be shown later.
- **Acceptance criteria:**
  1. There is a JSON vetting record per file: SHA-256, product ID, the checks run, results, tool versions, pipeline ID, and the approver (the person who ran or approved the pipeline).
  2. It is indexed in the `bundles` project by SHA-256: the record's path is the index. Storing it next to the file in the approved store moved to P1-F5-S1 (AC10, added by P1-F4-S4).
  3. Phase 1 records are **unsigned**; P2-F3 adds the signature.
  4. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  5. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S5 SBOM, scans and reviewer page per image and RPM
- **Status:** Done (2026-11-28). [PR #136](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/136) merged. Proven live on vet-git01 the same day: vetting MRs !11 to !14, pipelines 790 (image drop, 571 s) and 796 (RPM drop, 352 s). Found live: the page needed a trimmed grype copy, and an RPM's view now lists the modules inside it. A bootc drop's 35 MB page is heavy ([#135](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/135)). **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F4-S5 SBOM, scans and reviewer page per image and RPM (2026-11-28)]]. Branch `125-p1-f4-s5-sbom-scans`. Added 2026-11-22, approved by Joe from the [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]; widened to RPMs and a secret scan on 2026-11-26, for S7. Joe (2026-11-28): judge memory on the working set, so `VET_ANALYSE_MIN_MB` 1,500 and `GOMEMLIMIT` 1,000 MiB. Git keeps only the page and `secrets.json`; the SBOMs and grype JSON stay 30 days in job artifacts. Design and plan: `docs/superpowers/specs/2026-11-27-p1-f4-s5-sbom-scans-design.md` and `docs/superpowers/plans/2026-11-27-p1-f4-s5-sbom-scans.md`. **Issue:** [#125](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/125).
- **Story:** As the person who approves promotion, I want an SBOM, a vulnerability scan and one readable page for every image and RPM in a drop, so that I know what I'm approving, for example a bundled binary built with an old Go runtime.
- **Depends on:** P1-F2-S4 (`grype` and `grype-db` acquired), P1-F3 (the drop in quarantine), S4 (the vetting record). A `trivy` catalog entry, acquired like grype, for the secret scan.
- **Acceptance criteria:**
  1. For each OCI entry **and each RPM** in a drop, syft writes SPDX and CycloneDX SBOMs in the vetting enclave, run with `--network none`. *(RPMs added 2026-11-26, Joe: the promotion rules in S7 must cover RPMs, most of target A's content.)*
  2. grype scans each image and each RPM's SBOM against the database that came in **the same drop**. The import is checksum-verified first. The database's build date and age go in the record and on the page.
  3. wd2l's `sbom_report.py` renders one offline HTML page per drop, stored with the vetting record (S4).
  4. **OS coverage comes from the scanner's own output, not a fixed list.** wd2l's `vuln_gate.OS_DATA` lists only Red Hat and Hummingbird, so in the spike the page wrongly said an Ubuntu image's packages weren't scanned. A test with an Ubuntu-based image proves the fix.
  5. **Findings feed the promotion decision; they don't fail vetting** (Joe, 2026-11-26). S7 turns them into `auto` or `approval`. The page is what the approver reads.
  6. **wd2l code is copied in (Joe, 2026-11-22):** `sbom_report.py` and `vuln_gate.py`, with a header naming the wd2l path and commit (`3afda90` or newer). A test checks the copy still matches that commit, apart from the documented changes.
  7. **A `vet-tools` image** (Python, syft, grype and the two scripts) is built, and its digest is pinned in `bootstrap_built_images`, as `catalog-tools` is (F1S4.4).
  8. Images are loaded under an explicit name, for example with `skopeo copy oci:… containers-storage:<name>` (spike issue IF1S6.1).
  9. **A secret scan of each image:** `trivy --scanners secret`, offline, as wd2l runs it. Any secret found is in the record and on the page, and S7 sends the image for approval. Trivy as a second *vulnerability* scanner stays in Phase 2.
  10. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  11. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S6 Vetting starts when the catalog merges
- **Status:** done; [PR #124](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/124) merged 2026-11-28, after a live proof the same day. A merge to the vet catalog's `main` started vetting in 7 seconds. A held drop waited "in review", then passed when its import merged, with the merge commit as `catalog_commit`. No memory waits. Found live: records now allow the source `pipeline`. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F4-S6 Vetting starts when the catalog merges (2026-11-28)]]. **Issue:** [#122](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/122).
- **Story:** As the vetting team, I want vetting to start on its own when a catalog import merges, so that content waiting on that change is judged at once and nobody has to start the next step.
- **Depends on:** P1-F1-S5 (catalog imports), S3 (a drop waits while its catalog change is in review).
- **Doc to update (P1-F1-S9):** update `catalog/ADDING.md` steps 5 and 7. Step 5 says vetting runs at about :53 and that a merged import waits for it. Step 7 says how to re-vet after an exception. Those steps change when vetting starts on its own at the merge (S6), or when promotion decides (S7).
- **Why:** today vetting runs only on its hourly schedule, and nothing follows a catalog merge on the vet side. The 19.6.1 bump showed this (2026-11-26). Its content was vetted before the import merged, and the manifests pipeline had to be started by hand.
- **Acceptance criteria:**
  1. A merge to vet-git01's catalog `main` starts the vetting pipeline, through a trigger job like the DMZ's `trigger-acquire`. An import MR's own pipeline, on a `dmz/*` branch, never starts it.
  2. The drops that S3 held while the import was in review are vetted in that run, against the new `main`.
  3. The hourly schedule stays as a safety net. Two vetting runs never overlap (a GitLab resource group).
  4. The catalog merge's pipeline shows the vetting run's result, so a failure is seen where the change was made.
  5. **Live test:** a catalog change crosses, and its content drop waits. Merging the import MR starts vetting within minutes, and the drop is vetted against the new catalog.
  6. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  7. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### P1-F4-S7 Promotion decision by policy
- **Status:** done; [PR #141](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/141) merged 2026-11-29, after a live proof on vet-git01 (MR !20). Follow-ups: [#139](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/139) and [#140](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/140). Story text approved by Joe (2026-11-26). Added 2026-11-26 by Joe. Branch `137-p1-f4-s7-promotion-policy`. **Issue:** [#137](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/137).
- **Story:** As the security officer, I want every vetted item given a promotion decision by written rules, so that routine updates promote on their own and risky ones wait for a person.
- **Depends on:** S1 to S3 (the verdicts), S4 (the record), S5 (SBOMs, vulnerability and secret scans).
- **Doc to update (P1-F1-S9):** update `catalog/ADDING.md` steps 5 and 7. Step 5 says vetting runs at about :53 and that a merged import waits for it. Step 7 says how to re-vet after an exception. Those steps change when vetting starts on its own at the merge (S6), or when promotion decides (S7).
- **Source:** wd2l's gate, `packaging/container/vuln_gate.py` and `vuln-exceptions.json`, checked in the code on 2026-11-26. wd2l sends a finding to review only if it is a secret, or a High or Critical **with a fix**. Joe made Criticals stricter on 2026-11-26 (every Critical needs approval, fix or not), then dropped that on 2026-11-28. S7 now uses wd2l's rule as it is.
- **Acceptance criteria:**
  1. **One decision per item that `passed` vetting: `auto` or `approval`.** A `rejected` item never promotes. A `not-checkable` item never promotes by itself; it needs approval. *(Claude's call: vetting couldn't confirm it, so a person decides.)*
  2. **`approval` when any of these is true** (Joe, 2026-11-26):
     - a Critical or High finding with a fix available (Joe, 2026-11-28; it was "a Critical, with or without a fix");
     - a secret found in an image (S5);
     - no scanner's data covers the item's operating system (S5 AC4);
     - the exceptions file has a problem: an expired exception, one longer than 90 days, or a missing field.
  3. **Otherwise `auto`:** a Critical or High with no fix, and anything below High, fixed or not (Joe, 2026-11-28). Why: a bootc image has thousands of findings with no fix. In view 0 of `drop-20261126-180-oci`, only 141 of 31,797 findings are a fixable Critical or High (59 unique IDs).
     - **Joe confirmed on 2026-11-28 that the change only covers vulnerability findings.** Secrets, items the checks couldn't decide, failed scans and the other reasons still need approval.
  4. **Exceptions, as wd2l does them:** `vuln-exceptions.json` in the vetting project. Each one has `id`, `package`, `reason`, `expires` (at most 90 days from the scan) and `approved_by`. It matches by finding ID and package. A valid exception clears that finding. Only the security owner can merge a change to the file (a protected-branch or code-owner rule).
  5. **The decision is written down:** the item's vetting record (S4) gets the decision, every reason, and the policy's commit.
  6. **wd2l's code is copied in, as S5 does it:** a header names the wd2l path and commit. S7 makes no change to it (Joe, 2026-11-28). Tests cover each rule, including a Critical with a fix (`approval`), and a Critical and a High with no fix (`auto`).
  7. **A rejected item is reported, not just logged.** A bot opens a GitLab issue in the vetting project, naming the item, its drop and the reason.
  8. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  9. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.
- **Notes:** this moves wd2l's rules out of P3-F1 into Phase 1. P3-F1 keeps policy as code (OPA or conftest), licence rules, and anything beyond these rules.
