---
type: Plan
description: "Kanban board for the supply-chain stories: Claude plan-mode plan."
tags: [architecture-software-supply-chain, plan, implementation-plan]
projects: [architecture-software-supply-chain]
status: archived
source: "~/.claude/plans/i-installed-this-plugin-nested-pearl-of-d701a359-1517-4031-8d91-cb025bd628e3.md"
source_date: 2026-11-24
found: "~/.claude/plans (plan mode)"
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-26T07:43:48-07:00}
---
# Kanban board for the supply-chain stories

## Context
Joe installed the Obsidian Kanban plugin and wants one simple board to see what's done, in progress, blocked and not started. An example board exists at `obsidian/architecture-software-supply-chain/plan/Untitled Kanban.md` with lanes to-do, in-progress, blocked, done (done marks cards complete). Each card should link to its story in the feature notes under `plan/features/`.

## Design (kept simple)
- **Keep Joe's four lanes.** They fit: the open PRs that wait on another PR go in "blocked". Keep the `**Complete**` marker under done and the settings block.
- **One card per story** (47 stories across P1-F0…P1-F8 and PC-F1). Phases 2 and 3 have no stories yet, so each gets one feature card in to-do.
- **Card format:** a heading link to the story, a feature tag for the plugin's search box, and a short reason line only where it helps:
  ```
  - [ ] [[P1-F2 DMZ acquire pipeline#P1-F2-S5 Acquisition records and the drop, pushed to the intake|P1-F2-S5 Drop pushed to the intake]] #P1-F2
  	PR #42 waits for #40
  ```
  The link opens the feature note at that story's heading, where the Status, Issue and ACs live. Done cards use `- [x]`.
- **Placement, taken from each story's `Status:` line (2026-11-24):**
  - **done (15):** P1-F0-S0, S1, S6; P1-F1-S0–S4, S6; P1-F2-S0–S4; P1-F3-S1.
  - **in-progress (1):** P1-F2-S6 (oc-mirror, #45).
  - **blocked (3):** P1-F2-S5 (PR #42 waits for #40); P1-F3-S2 (PR #44 waits for #42); P1-F1-S7 (AC5 waits for the next gitlab-runner release, #16).
  - **to-do (the rest):** in phased-plan order, P1-F0 then P1-F1 … P1-F8, then PC-F1, then Phase 2 and Phase 3 cards.
- **Name:** rename the file to `plan/Kanban.md` (nothing links to "Untitled Kanban" yet). Joe's "test" card is dropped.
- **Vault rules:** add `type: Kanban` and a one-line `description:` to the frontmatter, beside `kanban-plugin: board`. Add one line for it to the root `index.md`.
- **Upkeep:** add one rule to the handoff's "Rules for Claude": when a story's Status changes, move its card too. Add a link to the board under "Where things are".

## Files
- Write: `obsidian/architecture-software-supply-chain/plan/Kanban.md` (replaces `Untitled Kanban.md`, renamed).
- Edit: `obsidian/index.md` (one line), the handoff note (one link, one rule), `log.md` (one bullet under 2026-11-24).

## Verification
1. A short Python check (run with `-I` from the scratchpad) parses every `[[note#heading]]` on the board and confirms the note and heading exist. It also confirms all 47 story headings appear exactly once.
2. Joe opens `plan/Kanban.md` in Obsidian. It should show as a board with four lanes, and a card click should jump to its story. If the plugin rewrites the frontmatter, I'll move `type`/`description` to wherever it keeps them.
