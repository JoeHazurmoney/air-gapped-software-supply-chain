# Phases 2 and 3

This page lists the features and stories for the two phases still ahead. It is for planners and anyone asking what comes after Gate 1. It is short on purpose. The full acceptance criteria are in the plan files, linked in each section.

Phase 2 (Trust) has features and some draft stories. Phase 3 (Automate) has features only. Its stories are written at Gate 2, using what Phase 2 teaches. Every story for these phases also carries two standing criteria. One is one to three screenshots of what the story built. The other is a copy of its design and plan under `docs/superpowers/plan/`.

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
  end
  F6 -.-> G2{"<b>Gate 2</b><br/>only signed<br/>bundles import,<br/>SLSA Build L1 and L2"}
  F7 -.-> G2
  F8 -.-> G2
  G2 --> P3["<b>Phase 3: Automate</b><br/>P3-F1 to P3-F8<br/>stories written at Gate 2"]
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

**The Gate 2 test.** Four bundles are each refused, and the store is unchanged after each:

- An unsigned bundle.
- A bundle with one byte changed.
- A bundle signed with the wrong key.
- An old bundle replayed.

**Gate 2 also requires SLSA Build L1 and L2.** Joe set this on 2026-12-04. The bundle and each job image must ship provenance that the build platform signed. The import station must check the bundle's provenance offline. It refuses a bundle with no provenance, or one that names the wrong builder. The levels are explained on [the SLSA page](../02-design/13-slsa-build-levels.md).

### Before Phase 2: three research spikes

Joe asked for two spikes on 2026-12-02, after a talk with a coworker. He ordered a third on 2026-12-05. All three are research and design only. None installs anything in the lab. The result of each goes in a spike note under `docs/superpowers/plan/`. S1 runs first, because Firewall works on proxy repositories. S2 needs S1's answer on where those would sit. S3 stands alone and must finish before P2-F1 starts. No note is written yet.

| Spike | The question | State |
|---|---|---|
| P2-F0-S1 | Which uses does a Nexus proxy repository serve, and where could one sit without breaking the chain's rules? Some target environments need language packages such as PyPI, npm, Maven and NuGet. Their dependency trees are deep. | To do. The issue opens when the spike starts |
| P2-F0-S2 | What would Sonatype Firewall and Lifecycle replace in what we built, and what would they add? | To do. It waits for S1 and for Sonatype's answers |
| P2-F0-S3 | How do keys, certificates and a trust chain work here? What stands in for an HSM in the lab, and how does that later become a certificate from an intermediate CA? | To do. It runs before P2-F1 |

S2 has five open questions that Joe is putting to Sonatype:

- Can we get trials and developer licences?
- Can the policy server run offline?
- Which formats does Firewall cover?
- Will Sonatype say in writing that Nexus Pro works air-gapped?
- Pro or Pro+?

The fourth is the open question left from #33. Only the fifth is a budget and sizing call for production.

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

The aim is SLSA Build Level 3 by the end of Phase 3. Page [13 of the design](../02-design/13-slsa-build-levels.md) has the path and the gaps no story covers yet.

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
