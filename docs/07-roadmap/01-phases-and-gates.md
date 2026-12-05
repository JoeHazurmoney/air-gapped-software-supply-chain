# Phases and gates

This page says where the work stands and what each gate proves. It is for anyone who needs the big picture before reading the detail. Phase 1 is done. Gate 1 was declared on 2026-12-04. Phases 2 and 3 are ahead.

## The three phases

The design is built in three phases. Each phase works on its own, and a [gate](../06-reference/glossary.md#gate) proves it before the next one starts. The first design had six maturity levels. The build merged them into three [phases](../06-reference/glossary.md#phase) and two gates. Signed attestations and the hardware key module moved to Phase 2. Enforced policy moved to Phase 3.

```mermaid
flowchart LR
  P1["<b>Phase 1: Foundation</b><br/>catalog + manifests<br/>DMZ acquire, vendor sig checks<br/>vetting enclave + store<br/>hash list on every crossing<br/>one pilot target"] --> G1{"<b>Gate 1</b><br/>pilot patched<br/>from a bundle<br/>(dnf AND bootc)"}
  G1 --> P2["<b>Phase 2: Trust</b><br/>HSM promotion + bundle keys<br/>SBOMs + vetting attestations<br/>import fails closed<br/>lockfile baselines<br/>all targets onboarded"] --> G2{"<b>Gate 2</b><br/>only signed<br/>bundles import,<br/>SLSA Build L1 and L2"}
  G2 --> P3["<b>Phase 3: Automate</b><br/>policy gates, change-only bundles<br/>3-way drift, signed recall lists<br/>internal builds, intake hardening<br/>DMZ host hygiene"]
```

| Phase | What it adds | Gate test | Status |
|---|---|---|---|
| 1. Foundation | A working path from the vendor to one pilot target, with hashes checked at every crossing | A pilot is patched from a bundle, with both a dnf host and a bootc host | Done. Gate 1 declared 2026-12-04 |
| 2. Trust | The program's two signing keys, signed records, and an import that fails closed | An unsigned, altered, wrongly signed or replayed bundle is refused, and the store is unchanged | Not started. Two research spikes come first |
| 3. Automate | People leave the routine path, and the remaining guarantees are added | None in the plan. Its stories are written at Gate 2 | Not started |

## What each phase adds along the path

The path is the same in every phase. Each phase makes one stage stronger. The labels P1, P2 and P3 in the diagram show which phase adds what.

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

Phase 1 has nine features, P1-F0 to P1-F8. Each feature is a block of stories. The chain below shows the order. P1-F0 also feeds P1-F3 and P1-F7, because they need the lab network and the transfer media.

```mermaid
flowchart LR
  F0["P1-F0<br/>Lab enclaves<br/>+ transfer media"] --> F1["P1-F1<br/>Control plane"]
  F1 --> F2["P1-F2<br/>DMZ acquire"] --> F3["P1-F3<br/>Crossing 1<br/>+ quarantine"] --> F4["P1-F4<br/>Vet"] --> F5["P1-F5<br/>Promote"] --> F6["P1-F6<br/>Bundle build"] --> F7["P1-F7<br/>Target import<br/>+ serve"] --> F8["P1-F8<br/>Pilots patched<br/>(Gate 1)"]
  F0 --> F3
  F0 --> F7
```

| Feature | What it delivers | Stories |
|---|---|---|
| P1-F0 Lab enclaves and transfer media | Vetting and target hosts, enclave separation with the single DMZ-to-intake flow, one-way media to targets | S0 (done), S1 to S5 |
| P1-F1 Control plane | Catalog, sizing, GitLab CE, system manifest, catalog travels inward, work instructions, and a bot that proposes each target's manifest change | S0 to S10 |
| P1-F2 DMZ acquire pipeline | DMZ GitLab, a fresh container per job, OCI, RPM, raw and oc-mirror acquire, acquisition records and the drop, repo snapshots | S0 to S9 |
| P1-F3 Crossing 1 and quarantine | Write-only intake and Nexus quarantine. The DMZ pushes, and the intake job hash-checks and loads | S1 to S2 |
| P1-F4 Vet | Signature re-check, ClamAV, catalog match, vetting record, SBOMs, Grype and a secret scan, a reviewer page, and a promotion decision by policy | S1 to S7 |
| P1-F5 Promote | Move to the no-overwrite approved store, automatically or after an approval | S1 to S2 |
| P1-F6 Bundle build | Full bundle from the merged lock file, media, and a per-target oc-mirror archive | S2 to S4 |
| P1-F7 Target import and serve | Target Nexus and an all-or-nothing import station | S1 to S2 |
| P1-F8 Pilots patched (Gate 1) | dnf, container, bootc and OpenShift consumption, and the traceability walk | S1 to S5 |

The story IDs in this table are the proof of concept's own. [Page 02](02-phase-1-one-shot.md) is a different list. It is the backlog a production team would plan from zero, with its own IDs.

## Gate 1: the record

Joe declared Gate 1 on 2026-12-04, after every Phase 1 story had merged. Gate 1 means the pilots patch from a bundle that came through the whole chain. The gate test was a walk that follows one installed file and one booted image back to the vendor.

**The walk.** The playbook `lab/playbooks/gate1_trace.yml` checks 16 links. L1 to L8 follow an nginx file on tgta-pilot01. B1 to B8 follow the image that tgta-pilot02 booted. Walk 3 printed `TRACE OK 16/16 links` on 2026-11-30, from 20:23 to 20:27 UTC. The store and the branch heads were the same before and after the walk. A negative run on a file that no package owns failed at L1, as it should.

**A walk by hand.** Claude also walked L1 to L8 from 20:31 to 20:35 UTC on the same day. It used only the runbook, [Walk the Gate 1 trace](../04-runbooks/gate-1-trace.md). Every value matched the playbook's. The walk's issue is [#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183).

**The first lock.** Manifests merge request !15 is where nginx first entered the lock. It is the proof for link L5.

**Two design risks the build settled.**

- **oc-mirror from the approved registry.** P1-F6-S4 ran a spike with the approved registry as its only source. P1-F8-S5 ([#182](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/182)) then served that content from target A's registry.
- **RHEL as static repos.** `dnf updateinfo` works from the raw repository (P1-F8-S1, [#177](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/177)). That closes the errata half. Module streams do not apply on EL10. They are still unproven on RHEL 8 and 9.

**What the gate does not show.** Every `PASS` is a hash match on an unsigned chain. Signing is Phase 2 (P2-F3 and P2-F5). Links L3 and B3 are matched by time, not by hash. Links L5, L7 and L8 need access to the vetting enclave. The [as-built page](../03-as-built/09-pilots-and-gate-1.md) has the full list of limits.

**The last stories.** These merged on 2026-12-04 and closed Phase 1:

- PC-F1-S1, the GitLab snapshot (PR #207).
- PC-F1-S2, the rest of the lab as built (PR #208).
- PC-F1-S3, the rebuild guide and design docs (PR #214).
- P1-F1-S10, Renovate on the DMZ (PR #215).

PC-F1-S4, the show-and-tell deck, merged earlier on 2026-12-01 (PR #190). PC-F1-S5, a second worked example, also merged on 2026-12-04. The close-out feature is described on [page 03](03-phase-2-and-3.md#close-out-after-each-phase).

**Carried into Phase 2.** Two items cross the gate with the work:

- The live proof for F1-S8's AC8, a real upstream release (issue [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151)).
- The issues labelled `phase-2`.

**Before Phase 2 starts,** two things are needed. One is the scrub of the public copy of the repository ([#217](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/217)). The other is the three P2-F0 research spikes, described on [page 03](03-phase-2-and-3.md#before-phase-2-three-research-spikes).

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
