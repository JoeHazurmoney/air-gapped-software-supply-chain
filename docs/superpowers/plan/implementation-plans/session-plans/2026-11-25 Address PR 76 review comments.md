---
type: Plan
description: "address Joe's first two comments on PR #76: Claude plan-mode plan."
tags: [architecture-software-supply-chain, plan, implementation-plan]
projects: [architecture-software-supply-chain]
status: archived
source: "~/.claude/plans/ok-i-put-a-keen-flask-of-5346aff3-2b9f-4019-9636-a06911288d29.md"
source_date: 2026-11-25
found: "~/.claude/plans (plan mode)"
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-26T07:43:48-07:00}
---
# Plan: address Joe's first two comments on PR #76

Approach: inline, because it's one file plus one line of the spec, and the brief would be longer than the change.

## Context

Joe's review of PR #76 (as-built docs, issue #71) is still **pending**, with two comments, both on `docs/as-built/README.md`:

1. **On the risks intro (line 7):** replace "These are what could go wrong, not a record of past events." with exactly: **"These are a few examples of what could go wrong."**
2. **On line 1:** the overview starts too abruptly. It should first say:
   - what the repository is: an architecture for a secure software supply chain;
   - that it's built in three phases;
   - what the whole will provide, even though it isn't all built.

   It also needs a **higher-level diagram**, simplified from `docs/drops-downstream.md`'s whole path and `docs/trust-gates-and-evidence.md`'s gate-by-gate diagram and "The short version":
   - vendors and the internet on the left;
   - DMZ catalog, acquire and seal in **one** box;
   - then vetting;
   - then the targets.

   More narrative, to put the reader in the right mindset.

Because the review is pending, its comments aren't published. I can't reply on the threads, so I'll report back in chat.

## Changes

### 1. `docs/as-built/README.md` (worktree `C:/Users/joe/Documents/claude-code/asc-71-as-built`, branch `pc-f1-s0-as-built-design`)

**New opening, before the current content.** Title becomes "A secure software supply chain: what's built so far" (file name unchanged).

- **"What this is" (narrative, ~150 words).** From `cross-enclave-architecture.md` "Purpose and scope":
  - It's an architecture for bringing third-party software into isolated systems through one controlled path. Software comes in from the internet once and is vetted once.
  - Each isolated target receives only the software it runs, and every delivered file traces back to a reviewed, version-controlled baseline.
  - This repo holds the design and a working proof of concept, built step by step in a home lab.
  - Wording note: say "an organization" or "users", not "the program".
- **"Three phases" (short).** From the arch doc's "Phased roadmap":
  - Phase 1 Foundation, ending in Gate 1 (a pilot patched from a bundle).
  - Phase 2 Trust, ending in Gate 2 (only signed bundles import).
  - Phase 3 Automate.
  - One line each on what it adds, and that Phase 1 alone replaces hand transfers with a repeatable, hash-checked path.
  - Say plainly: the proof of concept is in Phase 1, and this set covers its first half.
- **"The whole path" diagram (new, Mermaid), as Joe described:**
  ```
  Vendors on the internet → [DMZ: catalog → acquire → seal, checks the vendor's evidence]
    → crossing 1: one-way push through the firewall to a write-only intake
    → [Vetting enclave: intake and quarantine → vetting (re-check against the reviewed catalog) → promote and bundle (a person approves)]
    → crossing 2: one-way media
    → [Each target: import, serve, systems patch]
  ```
  - Solid boxes are built (the DMZ, the intake and quarantine, the vetting re-check). Dashed boxes are not built yet (promote and bundle, crossing 2, targets).
  - One caption line explains the styles.
- **"How a file earns trust" (~100 words).** Adapted from `trust-gates-and-evidence.md` "The short version":
  - Every file passes gates, and a later gate never trusts an earlier one.
  - The gates are the DMZ (vendor evidence), the intake (the seal), vetting (the reviewed catalog's pins) and promotion ("passed" only). Mark promotion as not built.
  - The key idea: the reference for every check is a pin in the reviewed catalog, set by a person.
  - Link that doc.
- **"What the whole will provide" (bullets).** From the purpose and roadmap:
  - one path in, vetted once;
  - nothing reaches a target unvetted;
  - each target gets only what it runs;
  - every installed file traces to an approved baseline;
  - the DMZ is never trusted;
  - Phase 2 adds signing keys and fail-closed import, and Phase 3 automates policy and change-only bundles.
  - One sentence says these describe the full design, and the rest of this page says what's built.

**Then the existing content, as is, except:**
- Line 3's intro becomes the lead-in to "What's built so far" (the first half of Phase 1). Keep its text.
- **Comment 1:** line 7 becomes "Pulling software by hand carries risks. These are a few examples of what could go wrong."
- Rename the existing stage-level diagram's heading from "The path" to "The built half, stage by stage". This avoids two headings called "path". Keep it, because it links the five pages.

**Source rule (Claude's call):** the new context sections may cite the target design (`cross-enclave-architecture.md`, `trust-gates-and-evidence.md`), not only the stage pages, because they describe intent. Each one is framed as the design, and anything not built is marked "not built yet". Every "what's built" claim still comes from a stage page.

Risk wording stays hypothetical. No government or military wording. Sentences stay at 30 words or fewer.

### 2. `docs/superpowers/specs/2026-11-25-as-built-design-first-half-design.md`

Update the overview part of "The design":
- it now opens with context (what this is, three phases, a whole-path diagram, the trust gates, what the whole will provide);
- its target grows from "about 1,000 words" to "about 1,500".

Note Joe's review as the reason. This keeps the spec and the page in step.

## Verification

- `python docs/as-built/check_pages.py` exits 0: sentence length (prose and tables), banned words, links, paths and secrets.
- `python -m unittest docs/as-built/test_check_pages.py` still passes (no checker change expected).
- `wc -w docs/as-built/README.md` is about 1,400-1,600.
- Grep the overview for `was missed|were missed|got in|happened|incident|program`, expecting none.
- Read the new section against its sources: every phase, gate and "will provide" claim appears in `cross-enclave-architecture.md` or `trust-gates-and-evidence.md`. No unbuilt part is drawn solid or described as built.
- View the rendered overview on GitHub in Chrome (signed in now), and confirm both Mermaid diagrams render.
- Commit (`docs: overview opens with context and the whole path (PC-F1-S0)`, Co-Authored-By line) and push the feature branch.
- Report in chat how each comment was addressed, with the commit. The pending review's threads can't be replied to until Joe submits it.
