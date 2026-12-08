# Phases and gates

This page says where the work stands and what each gate proves, for anyone who needs the big picture first. Phase 1 is done. Gate 1 was declared on 2026-12-04. Phases 2 and 3 are ahead.

## The three phases

The design is built in three phases. Each phase works on its own, and a [gate](../06-reference/glossary.md#gate) proves it before the next one starts. The first design had six maturity levels. The build merged them into three [phases](../06-reference/glossary.md#phase) and two gates. Signed attestations and the hardware key module moved to Phase 2, and enforced policy to Phase 3. On 2026-12-06, Joe asked for a third gate to end Phase 3. Gate 3 checks all of Phase 3 and requires SLSA Build L3. Gates 2 and 3 each start with a [full rebuild](#gates-2-and-3-start-with-a-full-rebuild).

```mermaid
flowchart LR
  P1["<b>Phase 1: Foundation</b><br/>catalog + manifests<br/>DMZ acquire, vendor sig checks<br/>vetting enclave + store<br/>hash list on every crossing<br/>one pilot target"] --> G1{"<b>Gate 1</b><br/>pilot patched<br/>from a bundle<br/>(dnf AND bootc)"}
  G1 --> P2["<b>Phase 2: Trust</b><br/>HSM promotion + bundle keys<br/>SBOMs + vetting attestations<br/>import fails closed<br/>lockfile baselines<br/>all targets onboarded<br/>ML-DSA-87 beside ECDSA"] --> G2{"<b>Gate 2</b><br/>only signed<br/>bundles import,<br/>ML-DSA-87 signature checked,<br/>SLSA Build L1 and L2,<br/>on a rebuilt lab"}
  G2 --> P3["<b>Phase 3: Automate</b><br/>policy gates, change-only bundles<br/>3-way drift, signed recall lists<br/>internal builds, intake hardening<br/>DMZ host hygiene"] --> G3{"<b>Gate 3</b><br/>all of Phase 3,<br/>SLSA Build L3,<br/>PQC-only drill,<br/>on a rebuilt lab"}
```

| Phase | What it adds | Gate test | Status |
|---|---|---|---|
| 1. Foundation | A working path from the vendor to one pilot target, with hashes checked at every crossing | A pilot is patched from a bundle, with both a dnf host and a bootc host | Done. Gate 1 declared 2026-12-04 |
| 2. Trust | The program's two signing keys, signed records, and an import that fails closed | An unsigned, altered, wrongly signed or replayed bundle is refused, and the store is unchanged. A bundle needs a valid ML-DSA-87 signature. SLSA Build L1 and L2. All on a rebuilt lab | Not started. Three research spikes come first |
| 3. Automate | People leave the routine path, and the remaining guarantees are added | Every Phase 3 feature works, and every build reaches SLSA Build L3. A "PQC only" drill still imports. All on a rebuilt lab. See [Gate 3](03-phase-2-and-3.md#gate-3) | Not started. Its stories are written at Gate 2 |

## Gates 2 and 3 start with a full rebuild

Joe set this on 2026-12-06. Gate 2 and Gate 3 each begin by building the whole lab again. The rebuilt lab then tests everything built up to that point. The gate passes only on the rebuilt lab.

**Why.** The [rebuild guide](../05-rebuild/README.md) has had a careful read, but never a live run. A rebuild shows the docs are enough to build the system. It also finds any setting made by hand that no doc records. A missing step or dependency shows up here, not in production.

**The steps.**

1. **Refresh the record.** PC-F1-S1 to S3 run again, so the snapshot and the rebuild guide match the lab. The snapshot is also the record of the lab before the rebuild.
2. **Rebuild from the docs.** Follow the rebuild guide on fresh VMs, from stage 1. Where a step fails, fix the guide and log the fix.
3. **Run one real release end to end.** A vendor release goes from its catalog merge request to a patched pilot. PC-F1-S5, the GitLab EE 19.6.2 example, is the model.
4. **Test everything so far.** Every unit test suite passes. Every earlier gate test passes again. Every feature built so far passes its acceptance check.
5. **Run this gate's own test.**

| Step | Gate 2 | Gate 3 |
|---|---|---|
| Rebuild from | The docs for Phases 1 and 2 | The docs for Phases 1 to 3 |
| Earlier gate tests | The Gate 1 walk | The Gate 1 walk and the Gate 2 test |
| Features checked | P1-F0 to P1-F8, P2-F1 to P2-F8, and P2-F9-S1 to S3 | Those, plus P3-F1 to P3-F9 and P2-F9-S4 and S5 |
| The gate's own test | Five bad bundles are refused, one of them for a missing ML-DSA-87 signature. SLSA Build L1 and L2 ([page 03](03-phase-2-and-3.md#phase-2-trust)) | The Phase 3 checks, the "PQC only" drill and the SLSA Build L3 test ([page 03](03-phase-2-and-3.md#gate-3)) |

Gate 1 had no rebuild. It was declared on the lab as it was built, step by step. The first live rebuild comes at Gate 2.

The lab runs on one PC, so the rebuild replaces the running lab. Content comes back through the chain, from a fresh acquire.

## What each phase adds along the path

The path is the same in every phase, and each phase makes one stage stronger. The labels P1, P2 and P3 show which phase adds what.

```mermaid
flowchart LR
  A["Acquire (DMZ)<br/>catalog-driven<br/>vendor sig/hash check<br/>acquisition records"] ==>|"crossing 1: network push<br/>to the write-only intake<br/>P1: hash list"| Q["Quarantine<br/>intake checks the hash list<br/>only vetting reads"]
  Q --> V["Vet<br/>P1: re-check vendor sigs, ClamAV, catalog match,<br/>image + RPM SBOM, Grype, secret scan, reviewer page,<br/>promotion decision by policy<br/>P2: raw SBOMs, Trivy vulns, license"]
  V --> P["Promote<br/>move to approved, no overwrite<br/>P1: auto, or wait for an approver;<br/>then a bot MR per target manifest<br/>P2: promotion key signs attestation"]
  P --> B["Build bundle<br/>P1: full bundle, hash list<br/>P2: lockfile tag, bundle key signs<br/>P3: change-only, recall list"]
  B -->|"crossing 2<br/>per target"| I["Import + serve (target)<br/>P1: hash check<br/>P2: signatures, sequence, fail closed, SIEM log"]
  I --> C["Consume natively<br/>dnf, podman, bootc upgrade, oc-mirror"]
```

## Phase 1: Foundation

Phase 1 has nine features, P1-F0 to P1-F8, with 52 stories in all. The chain shows the order. P1-F0 also feeds P1-F3 and P1-F7, because they need the lab network and the transfer media.

```mermaid
flowchart LR
  F0["P1-F0<br/>Lab enclaves<br/>+ transfer media"] --> F1["P1-F1<br/>Control plane"]
  F1 --> F2["P1-F2<br/>DMZ acquire"] --> F3["P1-F3<br/>Crossing 1<br/>+ quarantine"] --> F4["P1-F4<br/>Vet"] --> F5["P1-F5<br/>Promote"] --> F6["P1-F6<br/>Bundle build"] --> F7["P1-F7<br/>Target import<br/>+ serve"] --> F8["P1-F8<br/>Pilots patched<br/>(Gate 1)"]
  F0 --> F3
  F0 --> F7
```

| Feature | What it delivers | Stories |
|---|---|---|
| P1-F0 Lab enclaves and transfer media | Vetting and target hosts, enclave separation with the single DMZ-to-intake flow, one-way media to targets | S0 to S7 (S6 and S7 are lab-only) |
| P1-F1 Control plane | Catalog, sizing, GitLab CE, system manifest, catalog travels inward, work instructions, and a bot that proposes each target's manifest change | S0 to S10 |
| P1-F2 DMZ acquire pipeline | DMZ GitLab, a fresh container per job, OCI, RPM, raw and oc-mirror acquire, acquisition records and the drop, repo snapshots | S0 to S9 |
| P1-F3 Crossing 1 and quarantine | Write-only intake and Nexus quarantine. The DMZ pushes, and the intake job hash-checks and loads | S1 to S2 |
| P1-F4 Vet | Signature re-check, ClamAV, catalog match, vetting record, SBOMs, Grype and a secret scan, a reviewer page, and a promotion decision by policy | S1 to S7 |
| P1-F5 Promote | Move to the no-overwrite approved store, automatically or after an approval. Purge rejected items after a window | S1 to S3 |
| P1-F6 Bundle build | Full bundle from the merged lock file, media, and a per-target oc-mirror archive | S1 to S4 (S1 was folded into P1-F1-S8) |
| P1-F7 Target import and serve | Target Nexus and an all-or-nothing import station | S1 to S2 |
| P1-F8 Pilots patched (Gate 1) | dnf, container, bootc and OpenShift consumption, and the traceability walk | S1 to S5 |

The story IDs in this table are the proof of concept's own. [Page 02](02-phase-1-one-shot.md) is a different list: the backlog a production team would plan from zero, with its own IDs.

## Gate 1: the record

Joe declared Gate 1 on 2026-12-04, after every Phase 1 story had merged. Gate 1 means the pilots patch from a bundle that came through the whole chain. The test was a walk that follows one installed file and one booted image back to the vendor.

**The walk.** The playbook `lab/playbooks/gate1_trace.yml` checks 16 links. L1 to L8 follow an nginx file on tgta-pilot01. B1 to B8 follow the image that tgta-pilot02 booted. Walk 3 printed `TRACE OK 16/16 links` on 2026-11-30, from 20:23 to 20:27 UTC. The store and the branch heads were the same before and after the walk. A negative run on a file that no package owns failed at L1, as it should.

**A walk by hand.** Claude also walked L1 to L8 from 20:31 to 20:35 UTC on the same day. It used only the runbook, [Walk the Gate 1 trace](../04-runbooks/gate-1-trace.md). Every value matched the playbook's. The walk's issue is [#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183).

**The first lock.** Manifests merge request !15 is where nginx first entered the lock, and proves link L5.

**Two design risks the build settled.**

- **oc-mirror from the approved registry.** P1-F6-S4 ran a spike with the approved registry as its only source. P1-F8-S5 ([#182](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/182)) then served that content from target A's registry.
- **RHEL as static repos.** `dnf updateinfo` works from the raw repository (P1-F8-S1, [#177](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/177)). That closes the errata half. Module streams do not apply on EL10, and are still unproven on RHEL 8 and 9.

**What the gate does not show.** Every `PASS` is a hash match on an unsigned chain. Signing is Phase 2 (P2-F3 and P2-F5). Links L3 and B3 are matched by time, not by hash. Links L5, L7 and L8 need access to the vetting enclave. The [as-built page](../03-as-built/09-pilots-and-gate-1.md) has the full list of limits.

**The last stories.** These merged on 2026-12-04 and closed Phase 1:

- PC-F1-S1, the GitLab snapshot (PR #207).
- PC-F1-S2, the rest of the lab as built (PR #208).
- PC-F1-S3, the rebuild guide and design docs (PR #214).
- P1-F1-S10, Renovate on the DMZ (PR #215).

PC-F1-S4, the show-and-tell deck, merged earlier on 2026-12-01 (PR #190). PC-F1-S5, a second worked example, also merged on 2026-12-04. The close-out feature is described on [page 03](03-phase-2-and-3.md#close-out-after-each-phase).

**Carried into Phase 2.** Two items cross the gate:

- The live proof for F1-S8's AC8, a real upstream release (issue [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151)).
- The issues labelled `phase-2`.

**Before Phase 2 starts,** the public copy of the repository needs a scrub ([#217](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/217)). The three P2-F0 research spikes must also run, as described on [page 03](03-phase-2-and-3.md#before-phase-2-three-research-spikes).

## Standing decisions that shape the phases

These decisions from the plan explain why the phases look as they do. The plan's change log has the full list.

| Decision | What it means |
|---|---|
| P.6 | Gate 1 proves both a dnf pilot and a bootc pilot. That covers the fleet as it patches today and image mode. |
| P.9 | Crossing 1 is a logically isolated network push into a write-only intake, not USB or a data diode. Crossing 2 stays one-way media. |
| P.14 | Analysis is kept apart from signing. Only the promotion job can ask the HSM to sign. |
| P.15 | There is no Red Hat Satellite in the solution. RPM repositories go through the same acquire, vet and bundle path as other content. |
| P.16 | In production, acquire and vet would run weekly, and the team releases when it is ready. The lab's nightly run is for building and testing. |
| P.18 | After a catalog merge, the flow runs on its own until a person must decide. A bot then opens a merge request on each affected target's manifest. |
| 2026-12-04 | A catalog bump is merged only once the release is 14 days old. A security fix may go sooner, with its advisory named. The rule is written in `catalog/RENOVATE.md` ([#218](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/218)). Making the lab enforce it is a Phase 2 story ([#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219)). |

## Where to go next

- [Phase 1 in one shot](02-phase-1-one-shot.md) is the backlog a production team would plan for Phase 1.
- [Phases 2 and 3](03-phase-2-and-3.md) lists the features and stories still ahead.
- [Risks and open questions](04-risks-and-open-questions.md) says what is still unproven.
