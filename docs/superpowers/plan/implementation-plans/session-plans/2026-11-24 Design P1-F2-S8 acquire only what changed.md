---
type: Plan
description: "design P1-F2-S8 (acquire only what changed), with one drop per kind of content: Claude plan-mode plan."
tags: [architecture-software-supply-chain, plan, implementation-plan]
projects: [architecture-software-supply-chain]
status: archived
source: "~/.claude/plans/while-s6-is-running-smooth-parrot-of-43dca34a-340d-4238-88de-401da2c08740.md"
source_date: 2026-11-24
found: "~/.claude/plans (plan mode)"
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-26T07:43:48-07:00}
---
# Plan: design P1-F2-S8 (acquire only what changed), with one drop per kind of content

## Context
- **Why:** each run sends the whole catalog again. That's fine for a few GiB in the lab, but not for terabytes in production. Each entry is an exact pin, so the DMZ can remember what it sent and skip it.
- **Where things stand:** S6 (oc-mirror) is on its last tasks in another session (worktree `asc-p1-f2-s6-oc-mirror`, branch `p1-f2-s6-oc-mirror`). S8 comes next, then S9 (repo snapshots, which need S8's ledger), then S7 (end-to-end).
- **Decided by Joe (2026-11-24):**
  - **Option C, one drop per kind of content.** Joe's reasons: the "cons" listed are differences, not drawbacks, and Joe likes the asynchronous acquire, seal and drop per kind.
  - **The ledger is a `sent` branch in `acquire`.**
  - Keep `docs/drops-and-all-or-nothing.md`, and update it to record C and why.
  - Add a new doc that carries the diagram through quarantine, vetting and trusted, so downstream changes show up early.
- **This plan writes the design and the build plan. It doesn't build anything.** The build follows in a later session, after Joe approves the written spec.

## Deliverables (in order)
1. **Issue and worktree.**
   - `gh issue create` for P1-F2-S8, with labels `phase-1` and `feature:P1-F2` and the milestone "Phase 1: Foundation".
   - `gh issue develop <n> --base p1-f2-s6-oc-mirror --name p1-f2-s8-changed`, then a worktree at `Documents\claude-code\asc-p1-f2-s8-changed`.
   - Never touch the main checkout or S6's worktree. Rebase onto main once S6 merges, as the other stacked PRs do.
2. **Update `docs/drops-and-all-or-nothing.md`.**
   - Status becomes "Decided: C (Joe, 2026-11-24)", with Joe's reasons in Joe's words.
   - Relabel C's "Cons" as "Differences". Add how S8 builds C: the seal runs inside each acquire job, there's one `resource_group` per kind, and "sent" means that kind's drop sealed.
   - Keep A, B and D as the record of what was weighed.
   - If S6's Task 9 also edits this file, settle it at rebase time.
3. **New `docs/drops-downstream.md`.** It carries the diagram from the DMZ through intake, quarantine, vetting, approved and bundle. Audience: Joe, as architect. Contents:
   - A mermaid flowchart with per-kind drops: `intake-raw`, then the intake job (hourly at :17), then `quarantine-raw` and `quarantine-docker` plus the `drops` ledger, then Vet (P1-F4), then Promote to `approved-raw` and `approved-docker` (P1-F5), then Bundle (P1-F6), then media and the target. Built and planned stages are styled differently.
   - A table per stage: host, Nexus repo, trigger, unit of work, what it records, built or planned, and **what C and S8 change there**.
   - **Changes and questions found** (from the research):
     - `intake_drop.py:25` `^drop-[0-9]{8}-[0-9]+$` would treat per-kind drops as strays. S8 fixes it.
     - The check playbooks and tests hard-code numeric names: `intake_drop_checks.yml`, `acquire_drop_run.yml:99`, and `test_plan.py`, `test_run.py`, `test_verify.py`, `test_drop.py`. S8 fixes them.
     - **`catalog.bundle` (P1-F1-S5):** under C, which drop carries the catalog? Either its own `-catalog` drop or every drop. This is Joe's call when S5 starts.
     - **Catalog match (P1-F4-S3):** with S8, one catalog commit's content spreads across drops and runs. Vetting must match each file against the catalog, never a whole drop against a commit.
     - **Bundle build (P1-F6):** resolve by hash from approved, never by drop. This confirms Joe's point that the lockfile handles split arrivals.
     - **Resends:** a resent file whose hash is already in quarantine must load cleanly. Verify how `intake_drop.py` treats an existing `sha256/<hash>/<name>` path.
     - Existing inconsistency: `cross-enclave-architecture.md:262` says "moved by tag", but P1-F5-S1 says a path with the sha256. Nexus CE has no move.
     - The `sc-vetting`, `sc-promotion` and `sc-bundle` roles exist but have no users yet.
4. **S8 design spec:** `docs/superpowers/specs/2026-11-24-p1-f2-s8-changed-design.md`, following S5's spec layout (Why, Goals, Non-goals, Anti-goals, Constraints, Approaches, Decided with Joe, The design, Checks, Order, Risks, Calls made, Left to the builder). Its content is the design below.
5. **Builder check.** A sonnet subagent reads the spec with the skill's `builder-check-prompt.md`. Answers already in hand go in the doc. Minor points I settle and mark. Anything only Joe can answer comes back in one message.
6. **Commit** the three docs, then push the branch. Allowed without asking. No PR yet.
7. **Vault:**
   - S8's section in the feature note: status "design", issue link, and AC9 rewritten for C. Also rewrite AC1, AC2 and AC4 so "sent" means per kind.
   - The Kanban card moves to in-progress.
   - A stub section in `implementation-notes`.
   - A `log.md` bullet.
   - Don't rewrite the handoff while S6's session owns it. Add one line under Next only.
8. **Then:** after Joe approves the spec, use `superpowers:writing-plans` to write `docs/superpowers/plans/2026-11-24-p1-f2-s8-changed.md`, and commit it.

## The S8 design (what the spec will say)
**The drop per kind (C).**
- Name: `drop-<yyyymmdd>-<iid>-<eco>`, where eco is `oci`, `rpm`, `raw` or `ocp`. The layout inside is unchanged.
- **The seal moves into each acquire job.** The steps are: acquire, part, push, seal (`drop.py seal` with one part list), then write to the ledger. The separate `seal-drop` job goes away.
- `drop.py` drops its "exactly four kinds, one drop" checks (`:336-344`). The budget is checked per drop.
- **One `resource_group: acquire-<eco>` per job.** Two runs of the same kind never overlap, so a pin is never sent twice by a race.
- **The intake side changes in one place:** the `DROP` regex accepts `-(oci|rpm|raw|ocp)` as an optional suffix. Old numeric drops still match. The tests and checks get suffixed names. This is a vet-git01 `intake` MR, which Joe merges.

**The ledger (Joe's pick).**
- It's a protected `sent` branch in `supply-chain/acquire` on dmz-git01. After a kind's drop seals, the job pushes `sent/<drop>.json`.
- The file holds the drop name, kind, pipeline, catalog commit, sealed time, `resend` (true or false), and the list of pins.
- Pushed with `CI_JOB_TOKEN`. The project setting `ci_push_repository_for_job_token_allowed` is set by the seed or admin playbook. **No new secret**, so S1 AC4 still holds.
- Job-token pushes start no pipeline.
- A ledger helper copies the pattern in `lab/seed/intake/bin/ledger.py`: the token goes only in `GIT_CONFIG_*` and is redacted from errors. On a non-fast-forward push it rebases and retries. One file per drop means no content conflicts.
- **A push that fails after the seal fails the job loudly.** The drop has already crossed. The worst case is a later resend, never lost content. The README says how to recover.
- **Why a tampered ledger is safe:** it can only hold content back. It can never let content in, because vetting checks every file. A resend by hand undoes it.

**Pin keys (my calls; the spec marks them so):**
- oci: repository, index digest, and the sorted platform list. A platform change is resent.
- rpm: NEVRA and sha256. A partly-sent entry fetches only its new builds. Its repo metadata travels with any new build and is skipped when every build has been sent.
- raw (`url` entries): URL and sha256.
- ocp: the sha256 of the entry's whole pin set (index digest, operator, channel, version, additional-image digests, oc-mirror version). If it has changed, the job mirrors it in full (AC8).
- **Feeds** (`source.feed`, already in the schema): never skipped. So the raw drop goes every run, which is the feeds' own cadence (AC7).

**Behaviour.**
- Each skip prints `SKIP <id> <pin> sent in <drop>` (AC3).
- **If a kind has nothing new,** it makes no drop and no ledger file, and prints `NOTHING NEW <eco>`. The job passes (AC4).
- **`RESEND`** is empty by default. Set it to `all` or to a comma list of entry IDs to ignore the ledger for those entries. The ledger file records `resend: true` (AC6).
- **`DROP_PUSH=false`** (the check schedule) ignores the ledger and writes nothing, so the S2 to S4 checks still acquire everything.
- **Triggers (AC5):** the DMZ catalog's pipeline on `main` gets a `trigger:` job for `supply-chain/acquire`. The acquire `workflow:rules` add `CI_PIPELINE_SOURCE == "pipeline"`. The nightly 02:00 UTC schedule stays as the safety net.
- **Remove S6's stopgap**, `ACQUIRE_OCP=false` on the nightly schedule (AC10).
- **The first run under S8 starts with an empty ledger and sends everything once** (about 7 GiB in the lab). There's no back-fill from older drops. That's my call.

**Checks (a new `lab/playbooks/acquire_changed_checks.yml`):**
1. Run twice. The second run skips every non-feed pin, makes only a raw (feeds) drop, and has a ledger file per sealed drop.
2. Run again on a catalog MR that moves one pin. Only that pin travels, and the merge itself starts the run.
3. `RESEND=<id>` resends it, and the ledger shows `resend: true`.
4. Make one kind fail. The other kinds still seal and load. The failed kind writes no ledger file.
5. Every per-kind drop passes the intake job into quarantine.
6. The S1 to S5 and S6 checks, and P1-F3-S2's checks, still pass.
7. One to three screenshots: a run that skips everything, a resend, and the `sent` branch.

Unit tests go in `tests/test_ledger.py` (new) and `test_drop.py` (per-kind seal). They run in the job image with the worktree's `run-tests.sh` pattern on the PXE VM, because Windows Python has no pyyaml.

## Critical files (for the build, not this session)
- `lab/seed/dmz-acquire/.gitlab-ci.yml`, `bin/drop.py`, `bin/acquire_{oci,rpm,raw,ocp}.py`, new `bin/ledger.py`
- `lab/seed/dmz-catalog/.gitlab-ci.yml` (the trigger job)
- `lab/seed/intake/bin/intake_drop.py:25` and its tests
- `lab/playbooks/gitlab_seed.yml` or the admin playbook (the `sent` branch, its protection, and the job-token push setting)
- `lab/playbooks/tasks/acquire_drop_run.yml`, `intake_drop_checks.yml`
- `cross-enclave-architecture.md:206, 224` (drop per kind), updated after the proof

## Verification of this session's output
- All three docs render: the mermaid diagrams parse (check in Obsidian or a mermaid CLI on the PXE VM).
- The builder check's questions are all resolved or brought to Joe.
- `git log` on `p1-f2-s8-changed` shows only docs commits on top of S6's tip, and the branch is pushed.
- The issue URL is written to S8's `Issue:` line in the vault.
