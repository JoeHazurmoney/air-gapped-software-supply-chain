# Phase 1 design batch #103: overview

- **Covers:** the 20 Phase 1 story designs written on 2026-11-27, groups G1 to G7, with their plans.
- **Issue:** #103
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F4-S3 (#86), P1-F4-S4 (#87), P1-F1-S9 (#100) and P1-F2-S9 (#82), which are done or in flight.

## Joe's answers (2026-11-27)

- **C1 to C65:** every recommendation accepted, as written.
- **firewalld after the bootc switch:** exempt the pilot. P1-F8-S3 sets `enclave_firewall_exempt: true` for tgta-pilot02, so P1-F0-S4's playbook and checks skip it and name it. It is a known lab limit.
- **Vetting beside a bundle build:** add a memory check to vetting, and grow vet-git01 if needed. P1-F4-S6 adds the wait: up to 10 minutes per job (`VET_MEM_WAIT_S`) before `NO_MEMORY`. Its live proof counts `NO_MEMORY` lines. If any drop still fails, vet-git01 goes from 7 GB to 8 GB.
- **PR #104:** Claude may merge it.

Read this page first. It shows how the 20 designs fit, the order to build them, and every call Joe needs to make. The specs stay the authority on detail.

## The whole Phase 1 flow

Grey boxes are done or in flight before this batch. Every other box is a batch story.

```mermaid
flowchart LR
  classDef done fill:#ddd,stroke:#888,color:#333
  subgraph DMZ["DMZ"]
    S19["P1-F1-S9 #100<br/>add a product"]:::done
    S29["P1-F2-S9 #82<br/>repo snapshots"]:::done
    S27["P1-F2-S7<br/>end-to-end acquire"]
  end
  subgraph VET["Vetting enclave"]
    S43["P1-F4-S3 #86<br/>catalog match"]:::done
    S44["P1-F4-S4 #87<br/>vetting record"]:::done
    S46["P1-F4-S6<br/>vetting on catalog merge"]
    S45["P1-F4-S5<br/>SBOM and scans"]
    S47["P1-F4-S7<br/>promotion policy"]
    S51["P1-F5-S1<br/>approved store"]
    S52["P1-F5-S2<br/>OpenShift approved registry"]
    S18["P1-F1-S8<br/>manifest bot and lock"]
    S62["P1-F6-S2<br/>full bundle"]
    S64["P1-F6-S4<br/>OpenShift archive"]
    S63["P1-F6-S3<br/>write to media"]
  end
  S05["P1-F0-S5<br/>media m2 procedure"]
  subgraph TGT["Target A"]
    S71["P1-F7-S1<br/>target store"]
    S72["P1-F7-S2<br/>import station"]
    S03["P1-F0-S3<br/>package-mode pilot"]
    S81["P1-F8-S1<br/>dnf pilot"]
    S82["P1-F8-S2<br/>container pull"]
    S83["P1-F8-S3<br/>bootc upgrade"]
    S85["P1-F8-S5<br/>OpenShift serve"]
  end
  S84["P1-F8-S4<br/>Gate 1 walk"]
  S04["P1-F0-S4<br/>enclave firewalls"]
  S19 --> S29 --> S27 -->|"intake to quarantine"| S43
  S46 -->|"starts"| S43 --> S44 --> S45 --> S47 --> S51
  S51 --> S52
  S51 -->|"promotions index"| S18
  S52 -->|"set.json"| S18
  S18 -->|"lock"| S62
  S64 -->|"ocp/ part"| S62
  S62 --> S63 --> S05 --> S72
  S71 --> S72
  S72 --> S81 & S82 & S83 & S85
  S03 --> S81
  S81 & S82 & S83 & S85 --> S84
  S04 -.->|"walls between zones"| VET
```

## Build order

Each line says what the story waits on. "Live waits" means the code can merge, but its live proof needs a later story.

1. **P1-F0-S3** package-mode pilot. Waits on nothing. Parallel with 2 to 5.
2. **P1-F0-S4** enclave separation. Waits on nothing. Live waits for Joe's bootc-airgap firewalld PR (C4).
3. **P1-F0-S5** transfer media. Waits on nothing.
4. **P1-F7-S1** target store. Waits on P1-F0-S2, which is built.
5. **P1-F2-S7** end-to-end acquire. Waits on #82.
6. **P1-F4-S6** vetting on catalog merge. Waits on #86 and #87. First in the vetting track.
7. **P1-F4-S5** SBOM and scans. Waits on #86, #87, #100, #82 and P1-F4-S6.
8. **P1-F4-S7** promotion policy. Waits on P1-F4-S5.
9. **P1-F5-S1** approved store. Waits on #86, #87 and P1-F4-S7. Live AC14 waits for P1-F1-S8.
10. **P1-F5-S2** OpenShift approved registry. Waits on P1-F5-S1.
11. **P1-F1-S8** manifest bot. Waits on P1-F4-S6, P1-F4-S7, P1-F5-S1 and P1-F5-S2.
12. **P1-F6-S2** full bundle, code only. Waits on P1-F1-S8, P1-F5-S1 and P1-F5-S2. Live waits for P1-F6-S4 (C44).
13. **P1-F6-S4** OpenShift archive. Waits on P1-F5-S2, P1-F1-S8 and P1-F6-S2's code. Then P1-F6-S2's live proof runs.
14. **P1-F6-S3** write to media. Waits on P1-F6-S2 and P1-F0-S5. Can build beside 13.
15. **P1-F7-S2** import station. Waits on P1-F7-S1, P1-F6-S2, P1-F6-S3, P1-F6-S4 and P1-F0-S5.
16. **P1-F8-S1** dnf pilot. Waits on P1-F0-S3, P1-F7-S1, P1-F7-S2, P1-F6-S2 and one imported bundle.
17. **P1-F8-S2** container pull. Waits on 16 and P1-F1-S8.
18. **P1-F8-S3** bootc upgrade. Waits on 17. Needs bundles N and N+1.
19. **P1-F8-S5** OpenShift serve. Waits on P1-F6-S4, P1-F7-S1, P1-F7-S2 and 17. Can run beside 18.
20. **P1-F8-S4** Gate 1 walk. Last. Waits on 16 to 19, all run live.

Two timing rules cut across the order:

- **The bootc pin goes in before bundle N (C57).** Target A's manifest must pin the older bootc build before the first bundle. Stories 16, 17 and 19 then use bundle N.
- **The vetting track shares one job.** Stories 6 to 10 share the vetting CI, `vet_drop` and the `vet-tools` image. Each plan's first Global Constraint names its place. Only P1-F4-S5 (syft, grype, trivy) and P1-F5-S2 (oc-mirror) add tools.

## Calls for Joe

65 calls. P1-F6-S4's Call 2 is merged into C60, because P1-F8-S5 asked the same question. Each line gives the question and the recommendation.

**P1-F0-S3** ([spec](2026-11-27-p1-f0-s3-package-mode-pilot-design.md))
- C1. Make the pilot a closure baseline now? (a) A one-off report and a follow-up story, because a host baseline changes the checker.
- C2. Installer for a 10.3 package set? (a) The 10.2 boot ISO already served. No new ISO.
- C3. Pilot base release? (a) 10.3, the baseline's release, so the advisory pair fits.

**P1-F0-S4** ([spec](2026-11-27-p1-f0-s4-enclave-separation-design.md))
- C4. Where does firewalld come from on image hosts? (a) A bootc-airgap PR adds it to the base image. Joe merges it.
- C5. What may a host accept from its own enclave? (a) All ports, as the story says.
- C6. The PXE VM path around the firewall? (a) Record it as a known limit now, with a follow-up issue at build start.

**P1-F0-S5** ([spec](2026-11-27-p1-f0-s5-transfer-media-design.md))
- C7. Where does the custody log live? (a) On the Windows host, hash-chained, never on the media.
- C8. What does `-Wipe` do? (a) Delete and remake the VHDX, so no old blocks stay.

**P1-F7-S1** ([spec](2026-11-27-p1-f7-s1-target-store-design.md))
- C9. Telemetry from target A? A: widen the #33 proxy, home-lab only, behind its own switch.
- C10. How do pilots read? A: anonymous read, limited to `tgt-read`.

**P1-F2-S7** ([spec](2026-11-27-p1-f2-s7-e2e-acquire-design.md))
- C11. Run the heavy S5 and S8 checks? (a) No by default, since each adds 12 to 17 GiB.
- C12. How to make the drop incomplete? (a) Delete one file from the sealed drop, as a real loss would.
- C13. Move the pinned version to the head of `stable`? (a) Yes, when it is newer than 1.5.0.
- C14. Who merges the vet import MR? Joe, after reading it. Once P1-F4-S6 is live, its merge vets the 4.9 GiB ocp drop at once.

**P1-F4-S6** ([spec](2026-11-27-p1-f4-s6-vetting-on-catalog-merge-design.md))
- C15. Do rejects turn the catalog pipeline red? (a) No. Only a fault is red.
- C16. Who may merge catalog imports? (a) Someone allowed to merge vetting `main`; root in the lab.
- C17. Which change drives the live proof? (a) A `notes` change to `ansible-community-general`, about 3 MB.

**P1-F4-S5** ([spec](2026-11-27-p1-f4-s5-sbom-scans-design.md))
- C18. Which vuln DB counts as "the same drop"? A: the newest feed drop that passed.
- C19. The no-network fallback? Pre-agree A: offline switches only, under P.14's exception.
- C20. How to read AC8? A: an `oci:` layout by digest with an explicit name.
- C21. Where do the scan tools come from? A: baked into `vet-tools`, pinned to the catalog's sha256.
- C22. Trust an unsigned DB in Phase 1? A: yes, with the listing match, row count and age shown.

**P1-F4-S7** ([spec](2026-11-27-p1-f4-s7-promotion-policy-design.md))
- C23. Where does the exceptions file live? A: the vetting project, with the security owner its only Maintainer.
- C24. Raw and feed files with no SBOM? A: `auto` when they passed.
- C25. OpenShift archives? A: `approval`, since nothing scans their images yet.
- C26. Third-party RPMs? A: covered when the DB has `el10` data.
- C27. A rule for an old vuln DB? A: add `VULN_DB_OLD` past 14 days.
- C28. The issue bot's token? A: a Reporter project token, like `vetting-bot`.

**P1-F5-S1** ([spec](2026-11-27-p1-f5-s1-approved-store-design.md))
- C29. The approval gate in CE? (a) A manual job only Maintainers can run, checked against `PROMOTION_APPROVERS`.
- C30. AC2's status code? Change it to 409, which Nexus 3.98.3 returns.
- C31. Can `not-checkable` items promote? Yes, after approval, as P1-F4-S7 says. `failed` and `blocked` never do.
- C32. `approved_by` for auto items? (a) A schema change to allow `{"policy": "<commit>"}`.
- C33. Where does the index live? (a) A new project, `supply-chain/promotions`.
- C34. Shared quarantine copies? (a) Keep and log `KEEP` while another drop needs the file.

**P1-F5-S2** ([spec](2026-11-27-p1-f5-s2-ocp-approved-registry-design.md))
- C35. One namespace per archive set? (a) `ocp/<set12>`, so approved stays write-once. The batch builds on this.
- C36. Where does disk-to-mirror run? (a) The promotion job. The batch notes flag this as a P.14 gap, since that job then parses content. (b) avoids that, at 5 GiB more.
- C37. What does "every digest matches" cover? Accept the spec's reading, with rebuilt catalogs listed in `extra[]`.
- C38. The go rule after measuring? Decide after the numbers. Task 1 stops if it fails.

**P1-F1-S8** ([spec](2026-11-27-p1-f1-s8-manifest-bot-design.md))
- C39. Where does the bot run? (a) A new `supply-chain/release` project with its own runner.
- C40. An entry with no approved content? (a) Fail that target, with no MR.
- C41. What does the MR pipeline check against? (a) The `promotions` index, with no secrets in MR pipelines.
- C42. A channel entry only partly approved? (a) Hold the whole entry, so closure never breaks.

**P1-F6-S2** ([spec](2026-11-27-p1-f6-s2-full-bundle-design.md))
- C43. Where is the bundle written? (a) `/var/lib/sc-bundles/` on vet-git01.
- C44. `ocp/` before P1-F6-S4? (a) Build S4 first; S2's live proof waits.
- C45. How does a build start? (a) A manual job on `manifests` `main` after the lock merges.

**P1-F6-S4** ([spec](2026-11-27-p1-f6-s4-ocp-archive-design.md))
- C46. Prove the filter live? A: unit test only, because a second operator costs 1 to 3 GB.

**P1-F6-S3** ([spec](2026-11-27-p1-f6-s3-write-to-media-design.md))
- C47. Where does the write run? A: a manual GitLab job on its own runner.
- C48. Where does the record live? A: a protected `transfers` branch, pushed by `media-bot`.
- C49. One bundle per trip? A: the job refuses media that holds anything.

**P1-F7-S2** ([spec](2026-11-27-p1-f7-s2-import-station-design.md))
- C50. Closure as a gate? A: roll back the import if closure fails.
- C51. How is the import run? A: the operator runs `import-bundle` on tgta-import01.

**P1-F8-S1** ([spec](2026-11-27-p1-f8-s1-dnf-pilot-design.md))
- C52. Where do vendor keys come from? A: the bundle's `raw/gpg-keys/`, checked against the catalog. The batch designs this end to end.
- C53. AC4 modules on EL10? A: record "not applicable on EL10".
- C54. Prove with gitlab-runner, not GitLab EE? Yes; GitLab EE would add about 1.4 GB per bundle.

**P1-F8-S2** ([spec](2026-11-27-p1-f8-s2-container-pull-design.md))
- C55. A policy that rejects other registries? A: `default: reject`, target registry only.
- C56. Which pilot? A: tgta-pilot02, which has podman.

**P1-F8-S3** ([spec](2026-11-27-p1-f8-s3-bootc-upgrade-design.md))
- C57. How does the newer build arrive? A: pin `10.3-20261117` before bundle N; the bot's MR makes N+1.
- C58. Switch or reinstall? A: keep the install and `bootc switch` once.
- C59. The update timer after the proof? A: unmask it.

**P1-F8-S5** ([spec](2026-11-27-p1-f8-s5-openshift-serve-design.md))
- C60. Where does oc-mirror come from on the target? A: bake it into `import-tools`. **Merged:** this also answers P1-F6-S4's Call 2.
- C61. A separate `ocp-load` command? A: yes, so a failed load never rolls back the pilots' content.

**P1-F8-S4** ([spec](2026-11-27-p1-f8-s4-gate-1-walk-design.md))
- C62. Also walk the bootc image? (a) Yes, as a shorter second chain, because P.6 proves both pilots.
- C63. Which account reads GitLab? (a) The existing API token; an auditor user is a Phase 2 story.
- C64. How is Gate 1 declared? (a) Claude drafts; Joe reviews and declares.
- C65. Where does Phase 2 carry the acquisition record? (a) Propose a P2-F6 story to put it in the bundle.

## Cross-story decisions made in this review

1. **OpenShift namespace per set.** Approved images sit at `ocp/<set12>/<repo path>`, read from `set.json`. P1-F6-S4 uses `approved_registry` plus that namespace. Why: approved stays write-once (C35).
2. **The target keeps vendor paths.** Target A serves `10.77.0.140:5000/ocp/<vendor path>`, with no `<set12>`. Why: clusters mirror the vendor's names.
3. **oc-mirror on the target lives in `import-tools`.** P1-F8-S5 owns the call (C60). Why: target A's manifest stays as Joe set it.
4. **The promotions index gains fields.** It adds `size_bytes`, `platform` and `index_digest` for images (*Changed by P1-F5-S1 (2026-11-29): there is no `index_digest`. Image entries carry `platform` and the platform manifest `sha256`.*), and `gpg_key` for RPMs. Why: P1-F1-S8 no longer joins the vetting record.
5. **GPG keys travel the chain.** P1-F5-S1 copies each RPM's key evidence under the RPM's own decision. The lock carries `gpg_key`, and the bundle has `raw/gpg-keys/<product_id>.asc`. Why: the target trusts nothing unvetted (C52).
6. **Tags on the target.** Images get `<product_id>:<ref>`, plus `<product_id>:stable`. The import moves `stable` only after a good import. Why: P1-F8-S3 upgrades by `stable`, and a failed import must not move it.
7. **Quarantine keeps the evidence.** `drops/<drop>/` and its records stay after promotion. Why: the Gate 1 walk reads them.
8. **The catalog pipeline never waits for a click.** `follow-up` has no `strategy: depend`, and the manual jobs are `allow_failure: true`. Why: P1-F4-S6's trigger waits on the child pipeline, so a wait on a manual job would hang the catalog merge.
9. **One decision vocabulary.** The block is `auto`, `approval` or `blocked`. P1-F6-S2 accepts `passed`, or `not-checkable` with approval. Why: repodata and grype-db can't pass any other way (C31).
10. **The bundle is about 9 GB.** The first 4.3 GB figure left out P1-F6-S4's 4.8 GiB OpenShift archive. Why: the media and disk sizes depend on it.
11. **The media holds `MEDIA-ID` only.** The custody log stays on the Windows host, and the media runner is locked to `release`. Why: nothing flows back from the target (C7).
12. **Vetting build order.** P1-F4-S6, then S5, S7, P1-F5-S1 and S2. Why: they share one job and one image.
13. **vet-git01 is 7 GB.** P.17's size is the one used. Why: the vault's phased plan still says 6 GB and needs a fix.
14. **Whole-repo entries from #82 stay `UNSUPPORTED_ENTRY` in P1-F1-S8.** Why: they are a follow-up, not Phase 1.

## Conflicts Joe settled (2026-11-27)

- **firewalld after the bootc switch.** P1-F0-S4 adds firewalld to the lab's server image only. P1-F8-S3 moves tgta-pilot02 to the vendor `almalinux-bootc-10.3` image, which may lack it. **Joe: exempt the pilot.** P1-F8-S3 records whether firewalld is there but doesn't stop. It sets `enclave_firewall_exempt: true`, which P1-F0-S4's playbook and checks honour.
- **Vetting can overlap a bundle build.** P1-F6-S2 checks free memory and avoids the busy windows. But P1-F4-S6 starts vetting on any catalog merge, so vetting can start mid-build. **Joe: add a memory check to vetting, and grow vet-git01 if needed.** P1-F4-S6 Task 3 makes the scan wait up to 10 minutes for memory. Its live proof grows vet-git01 to 8 GB if a drop still fails `NO_MEMORY`.

## Story text changes proposed

- P1-F5-S1 AC2: HTTP 400 becomes 409 (C30).
- P1-F5-S1 AC3: "only in approved, unless a `KEEP` names the drop that needs it" (C34).
- P1-F5-S1 and P1-F4-S7: `not-checkable` promotes after approval; S4's handover said `passed` only (C31).
- P1-F5-S1: the `approval` block names a policy commit, a catalog schema change (C32).
- P1-F1-S8: it takes in P1-F6-S1, "Resolve the manifest".
- P1-F2-S7: "every entry has exactly one record" is read through change-only sending.
- P1-F6-S2: the bundle size is about 9 GB.
- P1-F6-S4: the AC fallback needs P1-F5-S2 to keep an archive copy in `approved-raw`.
- P1-F8-S1 AC4: "not applicable on EL10" (C53). AC5 proves with gitlab-runner (C54).
- P1-F8-S3 AC1: the pilot is switched, not reinstalled (C58).
- P1-F8-S4: also walk the bootc image (C62). AC5: Joe declares Gate 1 (C64).

## Joe's merge stops

- **Every story's GitHub PR.** Twenty PRs. Claude merges only the lab GitLab MRs.
- **The bootc-airgap firewalld PR** (C4). P1-F0-S4's live run waits for it.
- **The catalog schema import** before P1-F4-S5's vetting MR, and the C32 schema change.
- **The vet import MR** from P1-F2-S7 (C14).
- **The first lock MR**, after Joe reads it.
- **The bootc pin MR** before bundle N (C57), and the bot's MR for bundle N+1.
- **The Gate 1 declaration** (C64).

New secrets to back up with Joe's script:

- `vetting-issue-bot` token (P1-F4-S7).
- `promotion-bot`, plus `PROMOTION_USER`, `PROMOTION_PASSWORD` and `PROMOTIONS_TOKEN` (P1-F5-S1).
- `manifest-bot` token (P1-F1-S8).
- `release-bot` project token (P1-F6-S2).
- `bundle` account auth file, read only, shared by P1-F1-S8, P1-F6-S2 and P1-F6-S4.
- `media-bot` token (P1-F6-S3).
- tgta-import01 Nexus admin, key and import passwords (P1-F7-S1).

## Lab cost

### Disk

| Where | Size | What the batch adds | Flag |
|---|---|---|---|
| vet-git01 | 100 GB, about 85 GB free | Kept bundles at 9 GB each, two for P1-F8-S3. Peaks: build needs lock size plus 10 GiB; P1-F6-S4 7 GiB; P1-F5-S2 10 GiB (15 GiB go rule); P1-F4-S5 10 GB. | Worst overlap is about 55 GB. Fits. Pruning old bundles is a manual delete. |
| vet-store01 | 200 GB | P1-F5-S2 5 GiB peak. P1-F2-S7 5.3 GiB, or 12 to 17 GiB with heavy mode. | Fits. |
| tgta-import01 | 100 GB data disk | 9 GB per bundle, 1.85 GiB of OpenShift blobs, 7 GB of work space. | Fits. |
| Media m2 | 64 GB VHDX cap | One 9 GB bundle per trip. | Fits. |

The sum of content on disk is roughly 85 GB. Each 9 GB bundle sits in three places: vet-git01, the media and the target. That runs past the plan's 45 to 60 GB estimate. It is still far under C:'s 1.1 TB free and the per-VM disks.

### Memory

| Where | Size | Jobs | Flag |
|---|---|---|---|
| vet-git01 | 7 GB, about 3,050 MB free | Vetting 1,800 MB. Promotion 768 MB, up to 1,800 MB, in the same resource group. Release bot 512 MB. Build 1,024 MB, with oc-mirror under 1 GB. Media 512 MB. | **Over:** vetting, build and release bot together need about 3.3 GB. Settled: vetting waits up to 10 minutes for memory (P1-F4-S6), and vet-git01 goes to 8 GB if that isn't enough. |
| tgta-import01 | 5 GB | Nexus about 3.6 GB. Import and closure 700 MB each. | **Unknown:** `ocp-load` memory isn't measured. It may need 6 GB. |
| tgta-pilot02 | 2 GB | bootc upgrade stages an 855 MiB image. | **May need 3 GB** for the proof. |
| tgta-pilot01 | 2 GB | Needs 4 GB during install only. | Fits. |
| Windows host | P.17 freed 6 GB | Raising tgta-import01 or tgta-pilot02 uses that headroom. | **Check** host RAM before raising either. |
