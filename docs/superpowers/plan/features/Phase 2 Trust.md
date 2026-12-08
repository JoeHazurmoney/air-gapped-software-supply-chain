---
type: Plan
description: "Phase 2 (Trust) features for the cross-enclave proof of concept: three spikes first (Nexus proxy repos; Sonatype Firewall and Lifecycle; keys and PKI), then lab HSM keys, SBOMs, signed attestations and bundles, lockfile baselines, fail-closed import, more targets, post-quantum signing (P2-F9). Draft stories from the Gate 1 walk wait for Joe."
tags: [architecture-software-supply-chain, feature, phase-2]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-12-07
generated: {by: claude-code/claude-opus-5-5, at: 2026-12-02T20:25:18-07:00}
---
# Phase 2: Trust

[[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `phase-2`.

- **Goal:** add the program's two keys to the working Phase 1 pipeline. **Gate 2:** only signed bundles import, each with a valid ML-DSA-87 signature, and the bundle and the job images reach SLSA Build L1 and L2.
- **Design reference:** `cross-enclave-architecture.md`, "Trust model" and the roadmap.
- **When the stories get written:** at Gate 1 (P1-F8-S4), using what Phase 1 taught. The candidate stories below are placeholders.
- **Every story written for these features gets a screenshots acceptance criterion** (Joe, 2026-11-22): one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
- **Every story written for these features also gets a design-and-plan criterion** (Joe, 2026-11-26): its design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table, and copied again at merge.

| Feature | Goal | Candidate stories |
|---|---|---|
| **P2-F1 Lab HSM and keys** | A PKCS#11 token holds a promotion key and a bundle key that are never exported | SoftHSM2 on vet-git01 (or a YubiKey); key ceremony with a two-person procedure written down; cosign built with `pkcs11key`; public keys published as trust anchors; only the promotion job and the bundle builder can reach the signing service, each after its approval step, and every request is logged (P.14); cosign 3 run with wd2l's `signing-config.json` (no transparency log, no timestamp service, which suits an air gap; [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]) |
| **P2-F2 SBOMs for RPM and raw content, a second scanner, licence checks** | Vetting extends P1-F4-S5, which already covers image SBOMs and Grype, to RPM sets and raw files, adds Trivy and licence results, and gives a person a readable review view of every vetting result (draft D6) | Syft or wd2l's `package_sbom.py` pattern for RPM sets (reuse `rpm_header.py`); Trivy with offline DBs (airgap-vuln-scan); licence check against the catalog's SPDX ID; supplier from the catalog entry (pattern: `sbom_enrich.py`). Changed 2026-11-22 ([[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]). |
| **P2-F3 Signed vetting attestations** | The promotion key signs each vetting record ("this file passed vetting") | in-toto/cosign attestation per file; signature stored with the file in the approved store |
| **P2-F4 Lockfile baselines** | Each bundle maps one-to-one to a tagged lockfile in Git | `resolved.yaml` becomes the lockfile; tag `target-a-<yyyy.mm>-<n>`; "what changed between two months" is a git diff |
| **P2-F5 Signed bundles** | The bundle key signs `BUNDLE-MANIFEST` ("built for target X from vetted files") | Sign at build; Ansible installs both public keys on the import stations |
| **P2-F6 Import fails closed** | The import checks both signatures, every hash and the bundle sequence | Bundle-signature check; promotion signature per file; sequence check (no skip, no replay); negative tests; import records forwarded to a log collector (the SIEM stand-in) |
| **P2-F7 All targets onboarded** | A second target with a different manifest gets only what it lists | Target B enclave and hosts; its own manifest and media; optionally Windows/WSUS, if Windows Server evaluation VMs are added |
| **P2-F8 SLSA build levels** | The bundle and the job images reach SLSA Build L1 and L2. Gate 2 requires both (Joe, 2026-12-04). Three more items start the Build L3 work early. | Needed for Gate 2: bundle provenance in the SLSA format ([#230](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/230)); choose the key and sign the provenance ([#231](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/231)); check it offline at the import station ([#232](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/232)); build the job images in enclave CI with signed provenance ([#233](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/233)). Also Phase 2, not needed for Gate 2: sign from a step outside the build code ([#234](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/234)); a fresh, isolated runner for each build ([#235](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/235)); check a vendor's SLSA provenance where published ([#236](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/236)). The source is `docs/02-design/13-slsa-build-levels.md`. |
| **P2-F9 Ready for post-quantum signing** | The supply chain is never the bottleneck when customers move to post-quantum cryptography (PQC). It can sign with ML-DSA-87 beside ECDSA P-384, and change algorithms by a setting (Joe, 2026-12-07). | S1 algorithm-agile records ([#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)), built early. It is built and proven in the lab (2026-12-08), PR pending. It adds 64-hex OpenPGP v6 fingerprints and SHA-384 and SHA-512 beside SHA-256. It also tests whether our images check Red Hat's PQC-signed RPMs. The probe found the images verify the PQC signature but can't print the key's fingerprint. Follow-up items are four. [#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254) is a way to read v6 fingerprints. [#255](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/255) is the catalog seed update that can undo live changes. [#256](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/256) is a re-pin of snort3 rules and ncdu. [#257](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/257) is the old-record check, pass logging and a live cross-check. S2 dual signatures, with P2-F1, P2-F5 and P2-F6: ECDSA P-384 plus ML-DSA-87, a verify policy of "either", "both" or "PQC only", and PQC public keys sent with the first trust anchors. S3 one signing wrapper, so an algorithm changes in one place. S4 (Phase 3) PQC readiness in the review view, with a CycloneDX CBOM. S5 (Phase 3) dual-signed recall lists and L3 provenance. The source is `docs/02-design/15-pqc-readiness-example.md`. |

**Gate 2 test:** an unsigned bundle, a bundle with one byte changed, a bundle signed with the wrong key, and an old bundle replayed are each refused, and the store is unchanged.

**Gate 2 also checks post-quantum signing** (Joe, 2026-12-07). The good bundle must carry a valid ML-DSA-87 signature beside its ECDSA one. A fifth bad bundle, with no ML-DSA-87 signature while the verify policy is "both", is refused too. P2-F9 lists the work.

**Gate 2 also requires SLSA Build L1 and L2** (Joe, 2026-12-04). The bundle and each job image ship provenance that the build platform signed. The import station checks the bundle's provenance offline. A bundle with no provenance, or one that names the wrong builder, is refused. P2-F8 lists the work.

**Gate 2 runs on a rebuilt lab** (Joe, 2026-12-06: "gate 2 and 3 should do an end to end rebuild and test of everything up to that point"). PC-F1-S1 to S3 run again first. Then the whole lab is rebuilt on fresh VMs from `docs/05-rebuild/`, fixing the guide where a step fails. One real vendor release goes from its catalog merge request to a patched pilot. Every unit test suite passes, the Gate 1 walk passes again, and every Phase 1 and Phase 2 feature passes its acceptance check. Only then does the Gate 2 test above run. The source is `docs/07-roadmap/01-phases-and-gates.md`.

## Keys in the home lab: a stand-in, not an HSM (Joe, 2026-12-05)

This note applies to every Phase 2 feature and draft story that signs or checks a signature. That covers P2-F1, P2-F3, P2-F5, P2-F6, P2-F8 and draft D5.

- **The home lab has no HSM.** It needs a stand-in. That is presumably a self-signed key.
- **The design must adapt easily.** Moving from the self-signed key to a certificate signed by an intermediate CA should be a small change, such as a setting and a new trust anchor. It should not be a redesign.
- **A spike is ordered: P2-F0-S3** (Joe, 2026-12-05: "it will be needed. PKI is a weak spot of mine."). It talks through:
  - HSM options, and what a lab stand-in can and can't show.
  - Root CA to intermediate CA architectures, and the trust chain a target checks.
  - The data exchange for a certificate, such as the `.csr` sent for signing and the signed certificate that comes back.
- **It runs before P2-F1,** because P2-F1 picks the keys. The spike is written up below.

## Before Phase 2: spikes (P2-F0)

Joe asked for the first two spikes on 2026-12-02, after a talk with a coworker. He ordered a third, S3, on 2026-12-05. All three run before Phase 2 starts.

- **Research and architecture only.** No spike installs anything in the lab. If one recommends a hands-on trial, that becomes a later story.
- **The spike note is the record.** Each result goes in `plan/spikes/`, like the [[architecture-software-supply-chain/plan/spikes/P1-F1-S6 wd2l reuse|S6 spike]]. There is no design spec or plan to copy to Implementation plans.
- **Each note has a Mermaid diagram** of where the pieces would sit in the chain.
- **Plan changes go to Joe first,** before anything in `plan/features/` changes.
- **The order:** S1, then S2. S3 stands alone and must finish before P2-F1 starts. Firewall works on proxy repositories, so S2 needs S1's answer on where those would sit.

### P2-F0-S1 Spike: where Nexus proxy repositories fit
- **Status:** to-do (2026-12-02). **Issue:** opens when the spike starts. **Result:** `plan/spikes/P2-F0-S1 Nexus proxy repos.md`, not written yet.
- **Story:** As the supply chain owner, I want to know which uses a Nexus proxy repository serves, and where one could sit, so that we add one only where it helps and the chain's rules still hold.
- **Background:**
  - Every Nexus repository in the chain is hosted today. The DMZ fetches only what the catalog pins. Only promotion and the import station write to a store.
  - P1-F2-S9 rejected a DMZ yum proxy on 2026-11-26. It follows upstream, keeps no snapshots, and needs RAM the lab lacks ([design](https://github.com/JoeHazurmoney/architecture-software-supply-chain/blob/main/docs/superpowers/specs/2026-11-26-p1-f2-s9-repo-snapshots-design.md)).
  - The original docs planned a PyPI proxy in the DMZ for Python and Ansible tooling (`03-content-pipelines.md`, line 62). It never reached the living design.
  - **Some target environments need language packages** (Joe, 2026-12-02). PyPI, npm, Maven and NuGet have deep dependency trees. A hand-pinned catalog struggles to keep those complete, and a missing dependency costs another drop and crossing.
  - Inside an enclave, a proxy can't reach upstream. There it could only front another store in the same enclave, for example as a group repository.
- **Acceptance criteria:**
  1. **Use cases.** Each enclave (DMZ, vetting, target) is crossed with each format: PyPI, npm, Maven, NuGet, Docker, yum and raw. Each cell says who would use it and what it replaces, or "no use".
  2. **Fit with the chain's rules.** Each use case is checked against four rules: catalog pins, approve the source once, vet once, and nothing in a target writes to its store. A use case that breaks one says which, and what would have to change.
  3. **The language-package flow.** One flow is described end to end. It starts from a lockfile with hashes, resolves the whole dependency tree through a DMZ proxy, and crosses as a drop. It says what the catalog holds (an entry per package, or per lockfile) and how closure is checked before the crossing.
  4. **Target group repositories.** The spike says whether a group repository in a target helps users. That is one URL over the hosted repositories, with no upstream. It says how that works with bundle paths and the `current` alias.
  5. **The yum proxy rejection.** P1-F2-S9's reasons are re-checked. The decision is reopened only if something has changed.
  6. **Cost.** Each recommended use names its lab RAM, disk and Community Edition limits. That includes the 40,000-component limit and the request limit in [#188](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/188).
  7. **Recommendation.** Each use case is marked adopt, defer or reject, with one line on why.
  8. **Plan changes, approved first.** New or changed stories go to Joe, then into `plan/features/` once approved.
  9. **Timebox:** one session.
  10. **Screenshots:** nothing on screen; the spike note is the record.
- **Open questions:**
  1. **When to run it?** Claude recommends now. It is research only, so it doesn't touch the paused PC-F1 work. The other choice is after Joe declares Gate 1.
  2. **Which targets need which formats?** The spike needs the formats and rough volumes for each target that uses language packages. Without them, it assumes all four ecosystems.

### P2-F0-S2 Spike: Sonatype Firewall and Lifecycle, buy versus built
- **Status:** to-do (2026-12-02). Runs after S1, and after Sonatype answers questions 1 to 3 below. **Issue:** opens when the spike starts. **Result:** `plan/spikes/P2-F0-S2 Sonatype Firewall and Lifecycle.md`, not written yet.
- **Story:** As the supply chain owner, I want to know what Sonatype Firewall and Lifecycle would replace in what we built, and what they would add. Then we know whether we rebuilt something we could buy, or whether they're defense in depth.
- **Background, from Sonatype's public docs (2026-12-02):**
  - **Firewall** sits on a proxy repository. It checks a package against Sonatype's data the first time it's requested. It can log only (audit) or block it (quarantine). Its listed formats are Maven, npm, PyPI and NuGet. Yum, raw and Go aren't listed. Docker has its own page, not yet read ([Firewall Enterprise](https://help.sonatype.com/en/sonatype-firewall-enterprise.html), [Firewall configuration](https://help.sonatype.com/en/firewall-configuration-for-nexus-repository.html)).
  - **Release Integrity** holds back suspicious new Maven, npm and PyPI releases for review. Firewall serves the last known-good version meanwhile ([Sonatype blog](https://www.sonatype.com/blog/stop-open-source-malware-at-the-gate-with-repository-firewall)).
  - **Lifecycle** is IQ Server's policy engine. It reads CycloneDX SBOMs and container images, including their RPM databases. It judges them against policy, keeps waivers, and re-checks released content when new CVEs appear ([CycloneDX analysis](https://help.sonatype.com/iqserver/analysis/cyclonedx-application-analysis), [container coverage](https://help.sonatype.com/en/container-vulnerability-data-sources-and-operating-system-coverage.html)).
  - **What it needs:** Community Edition can't run Firewall. Pro needs a separate Firewall licence, and Pro+ includes it from 3.97.0. IQ Server needs 8 cores, 16 GB RAM, and PostgreSQL in production ([tiers](https://help.sonatype.com/en/nexus-repository-tiers-and-feature-availability.html), [IQ Server requirements](https://help.sonatype.com/iqserver/product-information/system-requirements)).
  - **Where the data comes from:** IQ Server calls `clm.sonatype.com`, and that host can't be changed. SAGE, Sonatype's air-gapped option, fetches daily data bundles on a connected machine. They are carried in and applied offline ([SAGE](https://www.sonatype.com/sonatype-air-gapped-environment-overview)).
  - **Claude's first view (2026-12-02), for the spike to test:** neither product replaces the air-gap plumbing. That is the catalog pins, custody, the crossings, hash and signature re-checks, signed bundles, fail-closed import and the closure check. The real overlap is Lifecycle against syft, grype and the promotion policy. Firewall's malware check overlaps ClamAV, for language packages only.
- **Acceptance criteria:**
  1. **Stage map.** Every stage we built is marked for each product: replaces, adds depth, or doesn't cover. So are the planned P2-F2 scanner, the P3-F1 gate and continuous monitoring. Each mark has a source.
  2. **Format coverage.** Each product's coverage is stated for our content: RPMs, container images, OpenShift, raw files, and the language packages from S1.
  3. **Placement across the air gap.** Where IQ Server and Firewall would run: the DMZ, the vetting enclave, or targets. How SAGE's data crosses, likely as a `-feed` drop like the grype and ClamAV databases. What happens when that data goes stale.
  4. **Policy and records.** Lifecycle's policy and waivers are compared with the promotion policy (P1-F4-S7) and the planned P3-F1 gate. The spike says whether the Gate 1 trace walk could read Lifecycle's records as a link.
  5. **Needs and cost.** The licence tier per enclave, IQ Server's size and database, the lab's spare RAM, and the phone-home risk (#33). Prices come only from Sonatype's answers.
  6. **Recommendation.** For each stage: buy, keep what we built, or run both as defense in depth. Each has one line on why.
  7. **The next step.** If a hands-on trial is recommended, a story for it is proposed, with the licence and host it needs.
  8. **Plan changes, approved first.** New or changed stories go to Joe, then into `plan/features/` once approved.
  9. **Timebox:** one session.
  10. **Screenshots:** nothing on screen; the spike note is the record.
- **Open questions, which Joe is asking Sonatype (2026-12-02):**
  1. **Trials and developer licences.** Can we get Firewall and Lifecycle trials? Does Sonatype offer developer licences, like Red Hat's and Splunk's? A trial seems to run 30 days, so start one only when the lab can use it.
  2. **IQ Server offline.** What are SAGE's exact steps, and what does it cost? Does Lifecycle work with no route to `clm.sonatype.com`?
  3. **Firewall's formats.** Does it cover yum/RPM, Docker, raw or Go? The public docs list only Maven, npm, PyPI and NuGet.
  4. **Air-gapped Pro, in writing.** Sonatype's written word that Pro works air-gapped, with no phone-home. This is the open question left from #33.
  5. **Pro or Pro+.** Firewall needs one of them plus IQ Server; Community Edition can't run it. That is a budget and sizing call for production. It also sets what a lab trial would need.

### P2-F0-S3 Spike: keys, an HSM stand-in and the certificate chain
- **Status:** to-do (2026-12-05). Runs before P2-F1, because P2-F1 picks the keys. It does not wait for S1 or S2. **Issue:** opens when the spike starts. **Result:** `plan/spikes/P2-F0-S3 Keys and PKI.md`, not written yet.
- **Story:** As the supply chain owner, I want the key and certificate design talked through in plain words, so that the lab's stand-in key can later become a certificate from an intermediate CA without a redesign.
- **Why**, in Joe's words (2026-12-05): "it will be needed. PKI is a weak spot of mine."
- **Background:**
  - The home lab has no HSM. It needs a stand-in, presumably a self-signed key (Joe, 2026-12-05).
  - P2-F1 names SoftHSM2 on vet-git01, or a YubiKey, and cosign built with `pkcs11key`. Cosign would run with no transparency log and no timestamp service.
  - The design must adapt easily to a certificate signed by an intermediate CA.
  - The keys in play are the promotion key and the bundle key. Issue [#231](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/231) asks which key signs build provenance.
- **Acceptance criteria:**
  1. **A plain explainer.** The note teaches the basics from the start: key pairs, certificates, a root CA, an intermediate CA, a trust chain, and what a signature proves. It assumes no PKI background. Each term is explained where it first appears.
  2. **The exchange, step by step.** It shows who makes the key, what goes in a signing request (`.csr`), who signs it, what comes back, and where each file then lives. It says which files are secret and which are public.
  3. **The architectures.** It compares a self-signed key, one root CA that signs directly, and a root CA with an intermediate CA. For each, it says what a target must hold to check a signature, and what happens when a key is replaced or revoked.
  4. **HSM options.** It says what an HSM does, and compares SoftHSM2, a YubiKey and a production HSM. It says what the lab stand-in can prove and what it cannot.
  5. **The adaptation path.** It lists exactly what changes when the lab's key becomes a certificate from an intermediate CA: settings, trust anchors and import-station checks. Anything larger than a setting is called out.
  6. **Offline checking.** It says how a target checks a chain with no network: no online revocation check, no time service, and how expiry is handled. It says whether cosign can check a certificate chain offline, with a source.
  7. **Fit with the plan.** It maps the result onto P2-F1, P2-F3, P2-F5, P2-F6, P2-F8 and draft D5, and answers or narrows #231.
  8. **Diagrams.** At least two Mermaid diagrams: the trust chain, and the signing-request exchange.
  9. **Recommendation.** One lab stand-in and one production shape, each with one line on why.
  10. **Post-quantum questions** (Joe, 2026-12-07). The spike answers each one, with a source:
      - The algorithm for each key. The defaults meet CNSA 2.0: ML-DSA-87 beside ECDSA P-384.
      - ML-DSA-87 or LMS? LMS is stateful, so it suits firmware only. Say why it does or doesn't fit here.
      - Which production HSMs support ML-DSA, ideally FIPS-validated? This is a must-have for buying one.
      - Does SoftHSM2 support PQC algorithms for the lab? If not, what stands in?
      - How long do the root and intermediate certificates live? No classical root may outlive about 2030, or a PQC root must stand beside it.
      - Can cosign and OpenSSL check an ML-DSA chain offline?
  11. **Plan changes, approved first.** New or changed stories go to Joe, then into `plan/features/` once approved.
  12. **Timebox:** one session. **Screenshots:** nothing on screen; the spike note is the record.

## Draft stories from the Gate 1 walk (2026-11-30, for Joe)

Claude drafted these from the P1-F8-S4 walk ([#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183)). Each one is `status: draft` until Joe reviews it at Gate 1. Joe declared Gate 1 on 2026-12-04; these drafts still wait for that review. The IDs D1 to D5 are placeholders; real story IDs come when Joe accepts them. The walk's record is the [Gate 1 draft](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/phased-plan.md) in the phased plan's change log.

**Every draft below also carries the two standing criteria.** One to three screenshots go in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets. Its design spec and plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], and again at merge.

### D1: a Reporter-only auditor account
- **Status:** draft. **Feature:** P2-F6. **Source:** Call 2 of P1-F8-S4.
- **Story:** As an auditor, I want my own read-only GitLab account, so that I can walk the chain without an admin token.
- **Why:** the Gate 1 walk read GitLab with vet-git01's admin API token, and the vetting store with the Nexus admin. That was fine for the lab, not for production.
- **Criteria:**
  1. An auditor account with the Reporter role on `manifests`, `bundles` and `catalog`, and nothing more.
  2. A read-only Nexus role for the vetting store, used by `vr`.
  3. `gate1_trace.yml` and the runbook use these accounts and pass 16/16.
  4. A write with either account is refused, and the check output shows it.

### D2: the bundle carries each file's acquisition record
- **Status:** draft. **Feature:** P2-F6. **Source:** Call 4a of P1-F8-S4.
- **Story:** As an auditor inside a target, I want the bundle to hold each file's acquisition record, so that I can walk the whole chain without the vetting enclave.
- **Why:** today L5, L7 and L8 (and B5, B7, B8) read the vetting enclave. A target-side auditor can't reach it in production.
- **Criteria:**
  1. The bundle holds each file's acquisition record and the catalog entry it was checked against, listed in `BUNDLE-MANIFEST`.
  2. The walk runs from inside target A alone and passes 16/16.
  3. A changed record in the bundle fails the walk at the right link.

### D3: the pilot repo names the bundle, not `current`
- **Status:** draft. **Feature:** P2-F4. **Source:** risk 4 of P1-F8-S4.
- **Story:** As an auditor, I want each installed package tied to the bundle that served it, so that L3 is a hash link and not a match by time.
- **Why:** bundles `-3` and `-4` both hold the same nginx-core. dnf records no bundle path, so the walk picks the bundle by when `current` moved.
- **Criteria:**
  1. Each pilot's repo file names the bundle's own path. A bundle change rewrites the repo file in the same step.
  2. L3 and B3 match by hash, and the trace output no longer says "by time".
  3. An install from an older bundle path is named as that bundle, not the newest.

### D4: required MR approvals on the manifests lock
- **Status:** draft. **Feature:** P2-F4. **Source:** L5 of the walk.
- **Story:** As the program owner, I want a lock change to need a named approver, so that no lock reaches a bundle with nobody's sign-off.
- **Why:** manifests MR !15, which first put the patched nginx in the lock, merged with no approvals. Phase 1 never required them, so the walk reports this as a note, not a FAIL.
- **Criteria:**
  1. `main` on `manifests` is protected and needs at least one approval from an owner, not the bot.
  2. An MR with no approval can't merge. The check output or a screenshot shows the refusal.
  3. L5 turns a missing approval into a FAIL for any MR merged after the rule starts.

### D5: sign the records the walk reads
- **Status:** draft. **Feature:** P2-F3 and P2-F5. **Source:** the walk's summary line, "unsigned chain (Phase 1)".
- **Story:** As an auditor, I want each link's record to be signed, so that a PASS means "signed and matched", not only "matched".
- **Why:** every PASS today is a hash match. Anyone who can write the store or a branch could change a record and its hash together.
- **Criteria:**
  1. The walk checks the promotion key's signature on each vetting record (P2-F3) and the bundle key's signature on `BUNDLE-MANIFEST` (P2-F5).
  2. The summary line says "signed chain". An unsigned or wrongly signed record fails its link.
  3. This lands after P2-F1's keys exist.

## Draft story for P2-F2: a review view (2026-12-04, for Joe)

Claude drafted this from Joe's request on 2026-12-04. Joe chose to add it to P2-F2, not make a new feature. Joe reviewed it on 2026-12-05. The criteria and open questions are good for now, and Joe will revisit them when the build starts. The ID D6 is a placeholder, like D1 to D5; a real story ID comes when Joe accepts it. It carries the same two standing criteria as the other drafts: screenshots, and a copy of the design and plan.

### D6: a review view a person can read, for every vetting result
- **Status:** draft. **Feature:** P2-F2. **Source:** Joe, 2026-12-04.
- **Story:** As a reviewer or auditor, I want each drop's vetting results in a clear, easy view, so that I can judge it without reading raw JSON.
- **Why**, in Joe's words: "I don't want to miss this. I really like being able to view an sbom and vulnerability reports and any other vetting type info in a user friendly, easy to digest format. It makes the vetting useful to a human reviewer/reader."
- **What exists today:** P1-F4-S5 builds one HTML reviewer page per drop, on the `vetting` branch. Three things make it hard to use:
  - A reviewer must download it, because GitLab shows HTML as text.
  - The full SBOMs and scans expire with the job artifacts after 30 days.
  - A bootc image drop's page is 35 MB, and the lab browser couldn't open it ([#135](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/135)).
- **Scope today:** the page covers images and RPMs only. Raw files get no SBOM yet; that is already P2-F2 scope.
- **Must have (from Joe's words):**
  1. Show the SBOM, the vulnerability findings and the other vetting results for each item. The other results are the malware scan, catalog match, secrets, verdict, and the promotion decision with its reasons and waivers.
  2. Plain and easy to take in. A summary comes first: one line per item saying clean, needs a look, or failed. Detail comes after.
  3. Cover everything P2-F2 adds: RPM and raw-file SBOMs, Trivy results beside grype, and licence results.
- **Also accepted for now** (Joe, 2026-12-05). Claude suggested these. Joe will revisit them when the build starts.
  4. It opens in a normal browser without a download step, inside the enclave, with no network and no keys.
  5. It opens quickly for the heaviest drop. This would absorb #135.
  6. Its data lasts for a set period that is easy to change (Joe, 2026-12-05). In the home lab, 30 days is fine. In production, one year would be great. So the period must be a setting, not a fixed value.
  7. It shows each finding's severity, fixed version and any exception, plus the database's age and coverage. It must never show "no findings" for an OS the database doesn't cover.
  8. It shows what changed since the last approved version of the same product: new and fixed vulnerabilities.
  9. The standing criteria: one to three screenshots, and a copy of the design and plan.
- **Open questions, left open until the build starts** (Joe, 2026-12-05):
  1. **Where does the view live?** Options include GitLab Pages on vet-git01, a static site served from Nexus, or a page carried in the bundle for target auditors (see D2).
  2. **Build or buy?** Spike P2-F0-S2 already asks what Sonatype Lifecycle would replace, and Lifecycle reads CycloneDX SBOMs. An open-source SBOM viewer is another option. Answer this after that spike.

## Other candidates (not decisions)

These come from Phase 1's open issues, "out" lists and open questions. Each is a candidate only. Joe picks which become stories.

| Candidate | Source | Fits under |
|---|---|---|
| F1-S8 live proofs: a real upstream bump and an owner's relock (F1-S8's AC8) | [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151) | P2-F4 |
| Keep GitLab tokens out of failed tasks in the remaining playbooks | [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62) | P2-F1 |
| OpenShift: reject archive images that no catalog pin reaches | [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) | P2-F6 |
| The DMZ holds the lab registry's push login | [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109) | P2-F1 |
| F5-S1 follow-ups: approval-record inputs and parked findings | [#144](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/144) | P2-F3 |
| Find why the custody log was cut to 1 line on 2026-11-28 | [#157](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/157) | P2-F6 |
| Controls the system enforces, in place of quiet windows | [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158), [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156) | P2-F6 |
| Import rollback: full rollback on a failed commit or an interrupt, a bootc baseline in its test, and no false ROLLBACK_INCOMPLETE | [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163), [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169), [#171](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/171), [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180) | P2-F6 |
| Import an image for more than one platform | [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164) | P2-F7 |
| Bake `import-bundle` into the target image | [#165](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/165) | P2-F6 |
| Import closure wait, exit code and cache clean-up | [#170](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/170) | P2-F6 |
| Gate 1 walk follow-ups: L5 paging past 100 commits, refuse a reused `trace_out`, two-host clocks, split `trace_chain.py` | [#184](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/184) | P2-F6 |
| Hostile-content hardening: the tar reader, primary.xml memory, the grype-db archive and ClamAV | [#119](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/119), [#96](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/96), [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97) | P2-F2 |
| Foreign-host checks: oc-mirror's log before its exit code, and a capital URL scheme | [#181](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/181), [#161](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/161) | P2-F2 |
| The record schema describes the decision block as built | [#140](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/140) | P2-F3 |
| Smaller follow-ups: the issue bot on a failed drop check, the 35 MB bootc reviewer page, feed scan-DB timing, media write hardening, #82's review | [#139](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/139), [#135](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/135), [#98](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/98), [#166](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/166), [#116](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/116) | spread across features |
| Sonatype's written word that Nexus Pro works air-gapped | open question; telemetry was settled in closed [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33). Joe is asking, with P2-F0-S2's questions (2026-12-02) | P2-F6 |
| oc-mirror for OpenShift 5.x | open question | P2-F7 |
| Time sync for the production installer | open question | P2-F6 |
