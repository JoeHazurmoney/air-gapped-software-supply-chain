# Phases 2 and 3

This page lists the features and stories for the two phases still ahead. It is for planners and anyone asking what comes after Gate 1. It is short on purpose. The full acceptance criteria are in the plan files, linked in each section.

Phase 2 (Trust) has features and some draft stories. Phase 3 (Automate) has features only. Its stories are written at Gate 2, using what Phase 2 teaches. Phase 3 ends at Gate 3, which checks all of Phase 3 and requires SLSA Build L3. Gates 2 and 3 each start by rebuilding the lab from the docs. Every story for these phases also carries two standing criteria. One is one to three screenshots of what the story built. The other is a copy of its design and plan under `docs/superpowers/plan/`.

## How the work fits together

Two arrows are solid, because the plan states them. Draft D5 lands after P2-F1's keys exist. Phase 3 starts after Gate 2. The dotted arrows are a likely order that this page infers from the feature descriptions. For example, P2-F6 checks what P2-F3 and P2-F5 sign.

```mermaid
flowchart LR
  SP["P2-F0<br/>three research spikes<br/>(before Phase 2)"] -.-> F1
  subgraph P2["Phase 2: Trust"]
    F1["P2-F1<br/>Lab HSM and keys"] --> D5["D5 (draft)<br/>Signed walk records"]
    F1 -.-> F3["P2-F3<br/>Signed vetting<br/>attestations"]
    F1 -.-> F5["P2-F5<br/>Signed bundles"]
    F2["P2-F2<br/>RPM and raw SBOMs,<br/>second scanner, licences,<br/>readable review view"]
    F4["P2-F4<br/>Lockfile baselines"]
    F3 -.-> F6["P2-F6<br/>Import fails closed"]
    F5 -.-> F6
    F7["P2-F7<br/>All targets onboarded"]
    F1 -.-> F8["P2-F8<br/>SLSA Build L1 and L2"]
    F9["P2-F9<br/>Ready for post-quantum<br/>signing (S1 built early)"] -.-> F5
  end
  F6 -.-> G2{"<b>Gate 2</b><br/>only signed<br/>bundles import,<br/>ML-DSA-87 signature checked,<br/>SLSA Build L1 and L2,<br/>on a rebuilt lab"}
  F7 -.-> G2
  F8 -.-> G2
  G2 --> P3["<b>Phase 3: Automate</b><br/>P3-F1 to P3-F9<br/>stories written at Gate 2"]
  P3 --> G3{"<b>Gate 3</b><br/>all of Phase 3,<br/>SLSA Build L3,<br/>PQC-only drill,<br/>on a rebuilt lab"}
```

## Phase 2: Trust

The goal is to add the program's two keys to the working Phase 1 pipeline. The plan file is [Phase 2 Trust](<../superpowers/plan/features/Phase 2 Trust.md>). The GitHub label is `phase-2`.

| Feature | Goal |
|---|---|
| P2-F1 Lab HSM and keys | A PKCS#11 token holds a promotion key and a bundle key that are never exported. SoftHSM2 on vet-git01 stands in for the hardware module. |
| P2-F2 SBOMs for RPM and raw content, a second scanner, licence checks | Vetting extends P1-F4-S5 to RPM sets and raw files, adds Trivy and licence results, and gives a person a readable review view of every vetting result |
| P2-F3 Signed vetting attestations | The promotion key signs each vetting record, which says "this file passed vetting" |
| P2-F4 Lockfile baselines | Each bundle maps one-to-one to a tagged lockfile in Git, so "what changed between two months" is a git diff |
| P2-F5 Signed bundles | The bundle key signs `BUNDLE-MANIFEST`, which says "built for target X from vetted files" |
| P2-F6 Import fails closed | The import checks both signatures, every hash and the bundle sequence. Import records go to a log collector, the stand-in for a SIEM. |
| P2-F7 All targets onboarded | A second target with a different manifest gets only what it lists |
| P2-F8 SLSA build levels | The bundle and the job images reach SLSA Build L1 and L2. Issues [#230](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/230) to [#236](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/236) hold the work. |
| P2-F9 Ready for post-quantum signing | The chain can sign with ML-DSA-87 beside ECDSA P-384, and change algorithms by a setting. [Its section](#p2-f9-ready-for-post-quantum-signing) lists the stories. |

**The Gate 2 test.** Five bundles are each refused, and the store is unchanged after each:

- An unsigned bundle.
- A bundle with one byte changed.
- A bundle signed with the wrong key.
- An old bundle replayed.
- A bundle with no ML-DSA-87 signature, while the verify policy is "both".

**Gate 2 also checks post-quantum signing.** Joe set this on 2026-12-07. The good bundle must carry a valid ML-DSA-87 signature beside its ECDSA one. [P2-F9](#p2-f9-ready-for-post-quantum-signing) holds the work.

**Gate 2 also requires SLSA Build L1 and L2.** Joe set this on 2026-12-04. The bundle and each job image must ship provenance that the build platform signed. The import station must check the bundle's provenance offline. It refuses a bundle with no provenance, or one that names the wrong builder. The levels are explained on [the SLSA page](../02-design/13-slsa-build-levels.md).

**Gate 2 runs on a rebuilt lab.** Joe set this on 2026-12-06. The whole lab is built again from the docs first. Then it retests everything from Phases 1 and 2, as [phases and gates](01-phases-and-gates.md#gates-2-and-3-start-with-a-full-rebuild) explains.

### P2-F9 Ready for post-quantum signing

Joe added this feature on 2026-12-07. The goal: the supply chain must never be the bottleneck when customers move to post-quantum cryptography. Signatures come first. The content is mostly public software, so a forged signature is the real risk, not someone reading it. [Page 15](../02-design/15-pqc-readiness-example.md) maps the posture against CNSA 2.0. The [crypto inventory](../06-reference/crypto-inventory.md) lists every algorithm in use today.

| Story | When | What it does | State |
|---|---|---|---|
| P2-F9-S1 Algorithm-agile records | Built early, before Phase 2 | Records accept 64-hex OpenPGP v6 fingerprints. SHA-384 and SHA-512 sit beside SHA-256, and every check verifies every digest present. A setting turns on SHA-384 writers and a second bundle hash list. The probe found that our images verify Red Hat's v6 ML-DSA-87+Ed448 RPM signatures but can't print the key's fingerprint ([#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254)). | Built, issue [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251) |
| P2-F9-S2 Dual signatures | Phase 2, with P2-F1, P2-F5 and P2-F6 | Each signed record and bundle carries two independent signatures: ECDSA P-384 and ML-DSA-87. A verify policy setting says "either", "both" or "PQC only". The PQC public keys reach each target with the first trust-anchor delivery, before any bundle needs them. It is not a composite signature yet. | Planned |
| P2-F9-S3 One signing wrapper | Phase 2 | All signing goes through one small wrapper, so an algorithm changes in one place. cosign's PQC support is partial. ML-DSA on `BUNDLE-MANIFEST` may call OpenSSL 3.5 directly. DSSE envelopes don't restrict the algorithm. | Planned |
| P2-F9-S4 Readiness in the review view | Phase 3 | The review view and vetting records show how ready delivered content is for PQC. Examples: OpenSSL 3.5 or later is present, or an RPM carries a v6 signature. It adds a CycloneDX CBOM. | Planned |
| P2-F9-S5 Dual-signed recalls and provenance | Phase 3 | Signed recall lists (P3-F4) and SLSA Build L3 provenance (P3-F9) carry both signatures. A drill switches the policy to "PQC only", and an import still works. | Planned |

**Defaults.** The defaults meet CNSA 2.0. Signatures use ML-DSA-87, and our own hash lists use SHA-384. Where a team sets TLS, CNSA 2.0 asks for ML-KEM-1024. This repo does not plan that yet. Teams that follow NIST only may pick lower parameter sets. Vendor image digests stay SHA-256, with our stronger hash beside them.

**TLS comes later.** It is lower priority, and it mostly comes free with new defaults. RHEL 10.1, OpenSSH 10 and Go 1.24 or later (for Caddy) already use a hybrid key exchange. That hybrid uses ML-KEM-768, so it does not meet CNSA 2.0. Two lab TLS keys are hard-coded as P-384. They become a setting later.

**Old targets.** RHEL 8 targets may never check a PQC signature. The import station checks on their behalf, as it does today.

### Before Phase 2: three research spikes

Joe asked for two spikes on 2026-12-02, after a talk with a coworker. He ordered a third on 2026-12-05. All three are research and design only. None installs anything in the lab. The result of each goes in a spike note under `docs/superpowers/plan/`. S1 runs first, because Firewall works on proxy repositories. S2 needs S1's answer on where those would sit. S3 stands alone and must finish before P2-F1 starts. No note is written yet.

| Spike | The question | State |
|---|---|---|
| P2-F0-S1 | Which uses does a Nexus proxy repository serve, and where could one sit without breaking the chain's rules? Some target environments need language packages such as PyPI, npm, Maven and NuGet. Their dependency trees are deep. | To do. The issue opens when the spike starts |
| P2-F0-S2 | What would Sonatype Firewall and Lifecycle replace in what we built, and what would they add? | To do. It waits for S1 and for Sonatype's answers |
| P2-F0-S3 | How do keys, certificates and a trust chain work here? What stands in for an HSM in the lab, and how does that later become a certificate from an intermediate CA? It also answers the post-quantum questions below. | To do. It runs before P2-F1 |

S2 has five open questions that Joe is putting to Sonatype:

- Can we get trials and developer licences?
- Can the policy server run offline?
- Which formats does Firewall cover?
- Will Sonatype say in writing that Nexus Pro works air-gapped?
- Pro or Pro+?

The fourth is the open question left from #33. Only the fifth is a budget and sizing call for production.

Joe added post-quantum questions to S3 on 2026-12-07:

- Which algorithm does each key use, and what is its plan to move?
- ML-DSA-87 or LMS? LMS is stateful, so it suits firmware only.
- The production HSM must support ML-DSA, ideally FIPS-validated. Which ones do?
- Does SoftHSM2 support PQC algorithms for the lab?
- How long do the root and intermediate certificates live? No classical root may outlive about 2030, or a PQC root must stand beside it.
- Can cosign and OpenSSL check an ML-DSA chain offline?

### Keys in the home lab

Joe added this note on 2026-12-05. It applies to every Phase 2 feature that signs or checks a signature.

- The home lab has no HSM, so it needs a stand-in, presumably a self-signed key.
- The design must adapt easily to a certificate signed by an intermediate CA. That should be a small change, not a redesign.
- Spike P2-F0-S3 covers this: HSM options, the chain from a root CA to an intermediate CA, and the exchange of a signing request.

The plan file holds the full note.

### Draft stories from the Gate 1 walk (not yet accepted)

These five stories are drafts. Claude wrote them from the Gate 1 walk, and Joe has not yet accepted them. Each is `status: draft` until he reviews it. The IDs D1 to D5 are placeholders. Real IDs come when Joe accepts a draft.

| Draft | Feature | The story, in short |
|---|---|---|
| D1 | P2-F6 | An auditor gets a read-only GitLab account and a read-only Nexus role. The Gate 1 walk used admin tokens, which is fine for the lab and not for production. |
| D2 | P2-F6 | The bundle carries each file's acquisition record. Then an auditor inside a target can walk the chain without the vetting enclave. |
| D3 | P2-F4 | The pilot's repo file names the bundle, not `current`. Then links L3 and B3 match by hash and not by time. |
| D4 | P2-F4 | A lock change needs a named approver. Manifests MR !15 merged with no approvals, because Phase 1 never required them. |
| D5 | P2-F3 and P2-F5 | Each record the walk reads is signed. A `PASS` then means "signed and matched", not only "matched". It lands after P2-F1's keys exist. |

One cross-reference: the [one-shot backlog](02-phase-1-one-shot.md) already holds D4 as story OS-F5-S8, for a licensed GitLab. That is a planning choice for a fresh build, and does not accept the draft for the proof of concept.

### Other candidates (not decisions)

These come from Phase 1's open issues and open questions. Each is a candidate only, and Joe picks which become stories. The plan file has the full table with every issue number.

| Group | Fits under | Issues |
|---|---|---|
| Live proofs for the manifest bot: a real upstream bump and an owner's relock | P2-F4 | [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151) |
| Keep GitLab tokens out of failed tasks, and the DMZ's push login to the lab registry | P2-F1 | [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109) |
| Import rollback, one platform per image, closure wait and baking `import-bundle` into the target image | P2-F6 and P2-F7 | [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163), [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164), [#165](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/165), [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169), [#170](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/170), [#171](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/171), [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180) |
| Controls the system enforces, in place of quiet windows. The one-shot backlog builds the store lock in Phase 1 (OS-F5-S9). | P2-F6 | [#156](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/156), [#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158) |
| Hostile-content hardening: the tar reader, `primary.xml` memory, the grype-db archive and ClamAV | P2-F2 | [#96](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/96), [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97), [#119](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/119) |
| OpenShift: reject archive images that no catalog pin reaches. The one-shot backlog does this in Phase 1 (OS-F4-S3, OS-F5-S5). | P2-F6 | [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) |
| Enforce the 14-day release-age rule in the lab | Phase 2 story | [#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219) |
| Open questions: oc-mirror for OpenShift 5.x, time sync for the production installer, and Sonatype's written word on Nexus Pro | P2-F7 and P2-F6 | [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33) (the lab part is settled) |
| Design rules placed in Phase 2 by Joe on 2026-12-06: the KEV rule, unverifiable provenance, and a second malware engine with YARA | P2-F2 | None yet |
| Also placed on 2026-12-06: one sign-off per bundle summary, a separate media verifier, the read-only step and the root digest check | P2-F5 and P2-F6 | None yet |
| A small trade study: DefectDojo against the reviewer page and issues (Joe, 2026-12-06) | P2-F2 | None yet |

[Page 04](04-risks-and-open-questions.md) explains the three open questions.

## Phase 3: Automate

The goal is to take people out of the routine path and add the remaining guarantees from the design. The plan file is [Phase 3 Automate](<../superpowers/plan/features/Phase 3 Automate.md>). The GitHub label is `phase-3`. Stories are written at Gate 2.

| Feature | Goal |
|---|---|
| P3-F1 Automated policy gates | Policy as code decides vetting results, not a person reading reports. It turns the Phase 1 rules into code and adds licence and other rules. |
| P3-F2 Change-only bundles | Monthly bundles carry only what changed since the target's last imported lockfile. A first load or a rebuild still gets a full bundle. |
| P3-F3 Three-way drift report | Approved, delivered and installed are compared for each system |
| P3-F4 Signed recall lists | A withdrawn file is blocked on every target without certificate revocation lists. The bundle key signs the list. |
| P3-F5 Rollback and SBOM search | A target rolls back without a new crossing. "Do we run X anywhere?" is answered in minutes. |
| P3-F6 Internal builds join | The program's own images enter the approved store with the same checks and signatures |
| P3-F7 DMZ host hygiene | The long-lived acquire01 host stays known-good, with a scheduled `bootc upgrade`, a drift check and a tested one-command rebuild |
| P3-F8 Intake path hardening | The one DMZ-to-vetting flow is watched and as narrow as it can be. This replaces the dropped "data diode" idea. |
| P3-F9 SLSA Build L3 | Every artifact the program builds reaches SLSA Build L3, and each import station checks it. Gate 3 tests it with six attacks. |

Two stories from Phase 2's [P2-F9](#p2-f9-ready-for-post-quantum-signing) also land in Phase 3. S4 shows post-quantum readiness in the review view. S5 dual-signs recall lists and L3 provenance.

### Gate 3

Joe asked on 2026-12-06 for a gate that ends Phase 3. It proves all of Phase 3 works, and it requires SLSA Build L3. Gate 3 has three parts, run in this order:

1. **A full rebuild.** The whole lab is built again from the docs. It then retests everything from Phases 1 and 2. [Phases and gates](01-phases-and-gates.md#gates-2-and-3-start-with-a-full-rebuild) explains this step.
2. **The Phase 3 checks.** Each Phase 3 feature shows it works on the rebuilt lab.
3. **The SLSA Build L3 test.** Six attacks on the build each fail.

Don't confuse this with "gate 3" on [the whole path](../01-overview/02-the-whole-path.md#how-a-file-earns-trust). That one is the vetting check every file passes. Phase gates are always written with a capital G.

#### The Phase 3 checks

Phase 3's stories are written at Gate 2. Each story must feed one of these checks.

| Feature | What Gate 3 checks on the rebuilt lab |
|---|---|
| The phase goal | One release goes from a catalog merge to a patched pilot. A person acts only where policy asks for a decision. |
| P3-F1 Automated policy gates | Policy as code decides each vetting result. A planted item that breaks a rule, such as a banned licence, is blocked with no person involved. |
| P3-F2 Change-only bundles | A monthly bundle holds only what changed since the target's last imported lockfile, and it imports cleanly. A first load still gets a full bundle. |
| P3-F3 Three-way drift report | The report compares approved, delivered and installed for each host. It flags a difference planted on a pilot. |
| P3-F4 Signed recall lists | A recall list in a bundle blocks a withdrawn file on the target. An unsigned or wrongly signed list is refused. |
| P3-F5 Rollback and SBOM search | A target rolls back to its previous bundle with no new crossing. "Do we run X anywhere?" is answered from the SBOM index in minutes. |
| P3-F6 Internal builds join | An internal image, such as `bootc/server`, goes through vetting, promotion and a bundle, like vendor content. |
| P3-F7 DMZ host hygiene | acquire01 passes its drift check, and its one-command rebuild works. |
| P3-F8 Intake path hardening | A denied DMZ connection raises an alert. The intake refuses a push that breaks its size or rate limit. |
| P3-F9 SLSA Build L3 | The SLSA Build L3 test below. |
| P2-F9-S4 and S5 Post-quantum readiness | The review view shows the PQC readiness of delivered content. A drill sets the verify policy to "PQC only", and an import still works. |

#### The SLSA Build L3 test

Gate 2 proves who built an artifact. This part proves that the build itself could not lie about it.

**What it covers.** Every artifact the program builds:

- Each bundle.
- Each job image, such as `release-tools` and `import-tools`.
- Each internal image from P3-F6, such as `bootc/server`.

Vendor content is not a build here, so the gate does not rate it. Page [13](../02-design/13-slsa-build-levels.md#what-counts-as-a-build-here) explains why.

**What must be true.** These are the SLSA 1.2 Build L3 requirements, as they apply here.

| Requirement | What it means in this chain |
|---|---|
| Provenance is unforgeable | A provenance step outside the build code writes and signs the record. Build steps can't reach the signing key or the step's own login. The record lists every outside input by digest. |
| Isolated | Each build starts in a fresh environment that is thrown away after. No read-write folder or cache is shared between builds. Build steps can't read platform secrets. |
| Hosted | Every step runs in the vetting enclave's GitLab CI. No artifact is built by a person's play. |
| Consumer check | Each import station lists the builders it trusts, and the highest level each may claim. A record from a builder trusted only to L2 fails an L3 check. |

**The attacks.** Like Gate 2, the test tries each attack in the lab and expects it to fail. After each refused import, the target's store is unchanged.

1. **A build asks for the key.** A build step calls the signing service. The service refuses and logs the request.
2. **A build forges its record.** A build step writes its own provenance, or changes a field such as the lock commit. The import station refuses the bundle.
3. **A build pulls a hidden input.** A build fetches a file the merged lock doesn't name. The build fails, or the provenance lists the file and the import station refuses the bundle.
4. **One build tampers with another.** Two bundle builds run at once, and one tries to change the other's files or a shared cache. It can't. The second bundle's hashes match a clean rebuild.
5. **A build leaves something behind.** A build writes a file into its workspace. The next build starts without it.
6. **An L2 record claims L3.** A bundle with valid provenance from the Gate 2 builder goes to a target that expects L3. The import station refuses it.

**The positive run.** One bundle, one job image and one internal image each ship L3 provenance and import cleanly. The Gate 1 walk then runs again and checks every signature.

**What Gate 3 does not cover.** The SLSA Source Track stays out of scope.

**The work the L3 test needs.** P3-F9 holds it. Two items are already open as Phase 2 issues, and Gate 3 now requires them.

| Item | Source | Why Gate 3 needs it |
|---|---|---|
| Sign the bundle's provenance from a step outside the build code | [#234](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/234) | Unforgeable provenance |
| A fresh, isolated runner for each bundle build | [#235](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/235) | Isolated |
| A spike: can GitLab CE keep the key and the provenance step's login away from build steps? | New. Runs first | Page [13](../02-design/13-slsa-build-levels.md#the-air-gap-angle) says this is not checked. The answer may need a separate signing runner or a licensed edition. |
| The same L3 setup for the job images and for P3-F6's internal images | New | [#233](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/233) takes the job images to L2 only |
| Trusted builders with a top level each, installed on every import station | New | Consumer check |
| A play that runs the six attacks and records each result | New | The gate's evidence, like `gate1_trace.yml` for Gate 1 |

Page [13 of the design](../02-design/13-slsa-build-levels.md#gate-3-build-l3) maps each L3 requirement to an attack.

## Close-out after each phase

PC-F1 is the proof of concept's close-out feature. It snapshots what is really in the lab's GitLabs, Nexus and hosts into the repository. It then writes the rebuild guide and the show-and-tell deck from it. The plan file is [PC-F1 PoC close-out](<../superpowers/plan/features/PC-F1 PoC close-out.md>).

| Story | What it did | State |
|---|---|---|
| PC-F1-S0 | The as-built design for the first half of the chain | Done 2026-11-26 (PR #76) |
| PC-F1-S1 | A readable snapshot of both GitLabs | Done 2026-12-04 (PR #207) |
| PC-F1-S2 | The rest of the lab, as built | Done 2026-12-04 (PR #208) |
| PC-F1-S3 | The rebuild guide and design docs | Done 2026-12-04 (PR #214) |
| PC-F1-S4 | The show-and-tell deck | Done 2026-12-01 (PR #190) |
| PC-F1-S5 | A second worked example: GitLab EE 19.6.2, from Renovate's merge request to target A | Done 2026-12-04 (PR #224) |

Joe decided on 2026-11-30 that S1 to S4 repeat. They run again at the end of Phase 2 and at the end of Phase 3. The lab must still be running when they do. Acquisition records expire after 30 days, so each snapshot starts with a fresh pipeline.

## Where to go next

- [Phases and gates](01-phases-and-gates.md) has the Gate 1 record.
- [Risks and open questions](04-risks-and-open-questions.md) says what is still unproven.
- [The Renovate trade study](05-renovate-trade-study.md) explains a Phase 1 choice that Phase 2 builds on.
