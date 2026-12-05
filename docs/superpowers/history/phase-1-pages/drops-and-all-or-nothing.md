> **Moved.** The current page is [Crossing 1 and the intake](../../../03-as-built/03-crossing-1-and-intake.md).

# Drops and the all-or-nothing rule (design and architecture)

- **Status:** **decided: option C, one drop per kind of content** (Joe, 2026-11-24). P1-F2-S8 ([#47](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/47)) built it, so the pipeline now makes one drop per kind and has no `seal-drop` job. S6 shipped under rule 1, before the decision. See "Decision" at the end. The sections up to "The options" describe rule 1 as it worked before S8.
- **Written:** 2026-11-24, while building P1-F2-S6 (oc-mirror).
- **Covers:** what a drop is, the two all-or-nothing rules, what they cost once OpenShift content joins the drop, and the options. A, B and D stay below as the record of what was weighed.
- **Downstream:** what C and S8 mean for quarantine, vetting, promotion and bundles is in `docs/drops-downstream.md`.

## The question

Until S8, a drop was sealed only when **every** acquire job passed. S6 added a fourth job, `acquire-ocp`. Under that rule, a problem in that one job stopped the whole night's drop. That includes RPM patches and the security feeds.

Was that what we wanted? Or should each kind of content cross on its own? Joe chose the second, and S8 built it (see "Decision").

## What a drop is

Before S8, a drop was everything one acquire pipeline sent to the vetting enclave: one folder in `intake-raw` on vet-store01, named `drop-<yyyymmdd>-<pipeline number>`. Since S8, each kind of content has its own drop, named `drop-<yyyymmdd>-<pipeline number>-<eco>`. The layout inside is the same.

```text
drop-20261124-57/
  content/<eco>/...        the vendor files, checked in the DMZ
  records/<eco>/...json    one acquisition record per file or image
  SHA256SUMS               the closed list of every file; uploaded last
```

`<eco>` is the kind of content: `oci` (images), `rpm` (packages), `raw` (files and feeds), and from S6, `ocp` (oc-mirror's archive).

`SHA256SUMS` does two jobs:
1. **It seals the drop.** The intake job ignores a drop until this file is there.
2. **It's the closed list.** A file that isn't in it rejects the drop, so nothing can be slipped in after the seal.

## How a drop moved before S8 (rule 1)

```mermaid
flowchart LR
  subgraph DMZ["DMZ (dmz-git01, acquire01)"]
    cat["DMZ catalog<br/>(the request list)"]
    oci["acquire-oci"]
    rpm["acquire-rpm"]
    raw["acquire-raw"]
    ocp["acquire-ocp<br/>(S6)"]
    seal["seal-drop<br/>needs ALL parts"]
    cat --> oci & rpm & raw & ocp
    oci & rpm & raw & ocp -->|"part + part list"| seal
  end
  subgraph VS["Vetting enclave (vet-store01, vet-git01)"]
    in["intake-raw<br/>(write-only for the DMZ)"]
    job["intake-drop job<br/>(hourly)"]
    q["quarantine"]
    led["drops ledger<br/>(bundles, drops branch)"]
    in --> job
    job -->|"whole drop passes"| q
    job -->|"every drop, any outcome"| led
  end
  oci & rpm & raw & ocp -->|"files, as each job finishes"| in
  seal -->|"SHA256SUMS, last"| in
```

Each acquire job uploaded its own part as soon as it had checked it. The seal job ran only if every acquire job passed. It joined their part lists, checked the size budget, and uploaded `SHA256SUMS` last.

On the vetting side, the intake job runs every hour. It takes each sealed drop and either loads all of it into quarantine or rejects all of it. Then it writes a record and cleans up.

## Two all-or-nothing rules, not one

These two rules are easy to treat as one. They protect different things, and they can be changed separately.

| | Rule 1: completeness (DMZ, S5) | Rule 2: integrity (vetting, S2) |
|---|---|---|
| **Where** | `seal-drop` in the acquire pipeline (gone since S8) | The intake job |
| **The rule** | Seal only if every acquire job passed | Load the whole drop or none of it |
| **What it protects** | That a drop is everything the catalog asked for on that run | That nothing tampered with, partial or swapped is ever loaded |
| **What a failure does** | No seal. The parts that did upload sit unsealed and are deleted after 24 hours. | `rejected`, with every reason recorded. Nothing reaches quarantine. |
| **Is it about security?** | No. It's an operating choice. | **Yes.** It's the boundary check on the one place the DMZ can touch the vetting enclave. |

**Rule 2 should stay as it is.** A drop that fails any check must never be partly loaded. Vetting finds content only through a drop's index, so a half-loaded drop could be mistaken for a whole one.

**Rule 1 was the one to decide on.** It was chosen in S5, when three small jobs always passed together. With OpenShift content, and later terabytes in production, its cost changes. Joe replaced it with option C, and S8 removed it.

## What rule 1 costs once OpenShift joins

The OpenShift job depends on things the other jobs don't:
- Red Hat's registry being up;
- the Red Hat credential being valid (a registry service account can be revoked or deleted);
- oc-mirror itself, a large tool that changes with each OpenShift release.

Under rule 1, any of these failing means **no drop at all that run**:

| What fails | What doesn't cross |
|---|---|
| Red Hat registry outage | Everything: images, RPM patches, raw files, ClamAV and Grype feeds |
| A revoked credential | The same, every run, until someone replaces the credential |
| An oc-mirror bug on a new release | The same, until the pin moves back |

**The real risk is the feeds.** A vendor outage that has nothing to do with security would hold back the scanner databases and AV signatures the vetting side relies on.

Nothing is lost, only delayed. Under C, the other kinds cross on the same run. The next good run sends every pin not yet sent.

## What rule 1 buys

To be fair to today's design, rule 1 does give some things:
- **One drop = one catalog commit, complete.** The vetting side sees everything a catalog change asked for, at once.
- **Simple to reason about.** A drop is sealed or it isn't. There's no "partly sealed" state to explain.
- **One budget check** across all content.

The first point matters less than it seems. **Cross-content dependencies are enforced later, not at the drop.** The bundle builder resolves each system's manifest into a lockfile, and it can only use vetted content. If an operator needs an RPM that hasn't crossed yet, the bundle can't be built until it has. So nothing broken reaches a target because one drop was incomplete.

## The options

### A. Keep rule 1 (today)

Every drop needs every part.

- **Pros:** no change; simplest to explain; one drop per catalog commit.
- **Cons:** the widest blast radius. One vendor's outage stops every kind of content, feeds included.
- **Work:** none.

### B. Seal what passed, in one drop

`seal-drop` runs even when a job failed, and lists only the parts that passed.

- **Problem:** a job that fails part-way may already have uploaded some files. Those files sit in the drop folder, but `SHA256SUMS` doesn't list them. Rule 2 then rejects the **whole** drop as `UNLISTED_FILE`. This is rule 2 working correctly.
- **To make it work:** each job would upload only after everything in its part is checked, and a failed upload would still leave stray files. Or the intake job would have to ignore unlisted files from failed parts, which weakens rule 2.
- **Verdict:** not recommended. It fights rule 2.

### C. One drop per kind of content (chosen)

Each acquire job seals its own drop: `drop-<date>-<pipeline>-oci`, `…-rpm`, `…-raw`, `…-ocp`.

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    oci["acquire-oci"] --> s1["seal oci"]
    rpm["acquire-rpm"] --> s2["seal rpm"]
    raw["acquire-raw"] --> s3["seal raw"]
    ocp["acquire-ocp"] --> s4["seal ocp"]
  end
  s1 -->|"drop-…-57-oci"| in["intake-raw"]
  s2 -->|"drop-…-57-rpm"| in
  s3 -->|"drop-…-57-raw"| in
  s4 -->|"drop-…-57-ocp ✗ not sealed"| in
  in --> job["intake-drop<br/>(each drop on its own,<br/>still all or nothing)"]
```

- **Pros:**
  - A Red Hat outage stops only the OpenShift drop. Feeds and patches still cross.
  - **Rule 2 is unchanged.** Each drop is still loaded whole or not at all.
  - It fits S8: a pin is marked as sent when *its* drop is sealed.
  - It matches the production design's cadences (doc 06): the weekly feed run and the monthly content transfer are already separate.
- **Differences** (first listed as cons; Joe sees them as differences, not drawbacks):
  - Four drops per run instead of one, so four records in the ledger.
  - A catalog change that touches two kinds of content may arrive in two drops, possibly on different runs. The lockfile and bundle builder handle that (see "What rule 1 buys").
  - The budget is checked per drop, not per run.
- **Work:**
  - `drop.py`: the seal step runs per part, with the kind in the drop name.
  - The pipeline: four small seal jobs, or the seal folded into each acquire job.
  - **One small S2 change:** the intake job's drop-name pattern (`^drop-[0-9]{8}-[0-9]+$`) gains an optional `-<eco>` suffix. Without it, these drops would be treated as stray files and deleted after 24 hours.
  - The S5 and S2 checks that name drops.

### D. Required and best-effort parts

Rule 1 applies to a "required" set (for example `oci`, `rpm`, `raw`), while `ocp` crosses in its own drop when it passes.

- This is C for one kind of content, with A for the rest. It keeps one drop for the core content and isolates the riskiest job.
- **Work:** about the same as C, with more special cases to explain.

## How this connects to other open items

- **S8 (acquire only what changed).** Any option works with S8's ledger. C is the most natural, because "sent" means "its drop was sealed", and each drop has one kind of content.
- **OCP tars in quarantine (open question from the S6 spike).** oc-mirror's archive is about 4.9 GiB, and its bytes change every run. So quarantine can't share it between drops. With a daily drop, quarantine would grow by about 4.9 GiB a night. This is separate from the all-or-nothing rule. **Joe chose (2026-11-24) to skip OpenShift on the scheduled run until S8**, with `ACQUIRE_OCP=false`. S8's ledger replaced that stopgap: an unchanged `ocp` entry is skipped before oc-mirror runs. The variable stays for runs by hand.
- **Production cadence.** Production plans a weekly feed run and a monthly content transfer (doc 06). Under A, those would still need separate pipelines. Under C, they are already separate drops.

## Recommendation

1. **Keep rule 2 exactly as it is.** It's the security boundary.
2. **Build S6 under rule 1, as planned.** The lab's OpenShift content is small and the credential is fresh, so the risk is low for now.
3. **Decide between A and C before S8 starts.** S8's ledger is simplest if it's built on the final drop shape. If you choose C, it fits as the first part of S8, or as its own small story just before it.

My leaning is C. It shrinks the blast radius of a vendor outage to that vendor's content, and leaves the security check untouched.

## Decision

**Joe chose C on 2026-11-24.** The choices offered were:

| Choose | And this happens |
|---|---|
| A | Nothing changes. S8 builds on one drop per run. |
| **C (chosen)** | Drops per kind of content, built inside S8, and one pattern change in S2. |
| D | Like C, for `ocp` only. |

**Why C (Joe's reasons):**
- The cons listed for C aren't really cons. A catalog change may arrive in two drops, on different runs, and the lockfile and bundle builder handle that. The budget is checked per drop, not per run. "These are differences in my eyes vs a con."
- Joe likes the asynchronous approach: each kind is acquired, sealed and dropped on its own.

**Rule 2 doesn't change.** Each drop is still loaded whole or not at all.

**How S8 built it** (design: `docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md`):
- **Drop names:** `drop-<yyyymmdd>-<pipeline iid>-<eco>`, with eco one of `oci`, `rpm`, `raw`, `feed` or `ocp`. The layout inside a drop is unchanged.
- **Feeds are a kind of their own** (Joe, 2026-11-24). ClamAV and the Grype database leave the `raw` job for a `feed` job. A failed file still fails its whole kind, so this keeps a bad raw file from holding the feeds back.
- **The seal moves into each acquire job.** Each job acquires, uploads its part, then uploads `SHA256SUMS` for its own drop. The separate `seal-drop` job, which needed every part, is gone.
- **One `resource_group` per kind.** Two runs of the same kind never overlap.
- **"Sent" means that kind's drop sealed.** Only then are its pins written to the DMZ ledger (the `sent` branch of `acquire`). An unsealed drop marks nothing.
- **A kind with nothing new sends no drop.** Feeds are never skipped, so the `feed` drop goes every run.
- **The intake job's drop-name pattern** accepts the `-<eco>` suffix. Without that, these drops would be treated as strays.
- **S6's stopgap is gone:** the nightly schedule no longer sets `ACQUIRE_OCP=false`. The ledger skips an unchanged `ocp` entry instead.
- **As built:** `lab/README.md` (section 12) describes the running pipeline, the `sent` ledger and what to do when a ledger push fails. `catalog/CHANGING.md` covers the catalog trigger and `RESEND`.

## Where things are

- S5's design (the drop, rule 1): `docs/superpowers/specs/2026-11-23-p1-f2-s5-drop-design.md`.
- S2's design (the intake job, rule 2): `docs/superpowers/specs/2026-11-23-p1-f3-s2-intake-drop-design.md`.
- S6's design and plan: `docs/superpowers/specs/2026-11-24-p1-f2-s6-oc-mirror-design.md` and `docs/superpowers/plans/2026-11-24-p1-f2-s6-oc-mirror.md`.
- S8's design and plan: `docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md` and `docs/superpowers/plans/2026-11-24-p1-f2-s8-changed.md`. S9 is in the vault's P1-F2 feature note.
