# As-built docs, first half (PC-F1-S0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Write `docs/as-built/`: an overview and five stage pages describing what the PoC has built and proven, from the catalog through quarantine.

**Architecture:** A small stdlib Python checker enforces the writing rules, the page skeleton and the links. Five page tasks are independent and may run in parallel, one Sonnet agent each. The overview, screenshots and final review come after them.

**Tech Stack:** Markdown with Mermaid diagrams (rendered by GitHub); Python 3 stdlib (`unittest`) for the checker, run with Windows `python`.

**Spec:** `docs/superpowers/specs/2026-11-25-as-built-design-first-half-design.md` (approved by Joe, 2026-11-25). Every task reads it first.

## Global Constraints

- Reader: an engineer on another team who will review or rebuild it. Knows Linux, containers, GitLab CI and Ansible; has never seen this project or its vault.
- About an 8th-grade reading level. Every sentence 30 words or fewer. Plain, not robotic. Say why, not what the code already says. Never belittle the reader.
- Never mention government, military or anything like it. Say "users" or "customers".
- Risks are hypotheticals: what *could* go wrong with manual pulls, never something that happened, to anyone.
- Only checks that are built are named as built: vendor signatures and digests, the hash list on the crossing, all-or-nothing drops, and the re-check against the reviewed catalog. Malware scanning and SBOMs are "next".
- Built = merged to `main`. Proven = a recorded live result (a check playbook passed, a measurement, or a spike's decision record). Never "proven by review".
- In flight, never described as built: #50 (deployed, PR pending), #56 (PR #60), #57 (PR #61), #49 (PR #54), #62 (PR #70), #16.
- Facts come from the code at `main` and the check playbooks. The vault's notes give history and reasons only. Where they disagree, the code wins; report every disagreement in the task report.
- The pages must not need the vault: no `C:/` paths, no `obsidian://` links, no links outside the repo except GitHub PR and issue links.
- No secrets in pages, excerpts or images. Lab IPs and host names are fine.
- Stage pages are 1,200 to 2,000 words. Each has these seven `##` headings, in this order, with exactly this text:
  `## What it's for`, `## How it works`, `## Key decisions`, `## What was proven`, `## Lab versus production`, `## Limits and open items`, `## Where the code is`.
- Page agents do not add images. Where one belongs, they leave `<!-- image: <what it should show> -->`.

**Vault sources** (read-only, for reasons and history): root `C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/`; `implementation-notes.md` (search by story ID heading); `plan/phased-plan.md` (decisions P.1-P.14, "Lab stand-ins"); `plan/features/*.md` (acceptance criteria).

## Review Focus

1. **Over-claiming:** an in-flight change (for example #50's scoped secrets, #56's catalog import, #57's evidence) written as built. Expect it only in "Limits and open items", with its PR link. The checker can't catch this; each task's review greps the page for the in-flight issue numbers and reads each hit.
2. **Risks told as events:** a sentence saying something *was* missed or *got* in. Expect "could". Task reviews grep for `was missed`, `were missed`, `got in`, `happened`, `incident`.
3. **Stale numbers from the notes:** versions, test counts, sizes or schedule minutes copied from the notes but changed since. Expect every number checked at `main`. Each page task lists its numbers and where each was checked.
4. **Secrets in excerpts:** a log excerpt carrying a token or password. The checker flags `glpat-`, `PRIVATE-TOKEN:` followed by a value, `password:` followed by a value, and `-----BEGIN`.
5. **Vault leakage:** a `C:/` path or `obsidian://` link. The checker flags both.

---

### Task 1: The page checker

**Files:**
- Create: `docs/as-built/check_pages.py`
- Create: `docs/as-built/test_check_pages.py`

**Interfaces:**
- Produces: `python docs/as-built/check_pages.py [files...]` (default: every `docs/as-built/*.md`), exit 0 when clean, 1 with one `file:line: message` per problem. Every later task runs it.
- Produces: `check_text(path: str, text: str, repo_root: str) -> list[str]`.

- [ ] **Step 1: Write the failing tests** in `test_check_pages.py` (`unittest`, temp dirs for link targets):
  - `test_long_sentence`: a 31-word sentence gives one message containing `31 words`; a 30-word one gives none. Code blocks, Mermaid blocks, tables and headings are skipped.
  - `test_banned_words`: `government` or `military` (any case) gives a message.
  - `test_vault_leak`: `C:/Users/x` and `obsidian://open` each give a message.
  - `test_secret_patterns`: `glpat-abc123`, `PRIVATE-TOKEN: abc`, `password: hunter2` and `-----BEGIN` each give a message; `PRIVATE-TOKEN` alone (no value) gives none.
  - `test_broken_relative_link`: `[x](../../nope.md)` gives a message; a link to an existing file, with or without `#anchor`, gives none; `https://` links are not checked.
  - `test_backticked_repo_path`: `` `lab/playbooks/nope.yml` `` gives a message when it doesn't exist under `repo_root`; only paths starting `lab/`, `catalog/`, `docs/` or `.github/` are checked; a trailing `/` means a directory.
  - `test_stage_skeleton`: a file named `0N-*.md` missing a heading, or with them out of order, gives a message naming the heading; `README.md` is exempt.
- [ ] **Step 2: Run** `python -m unittest docs/as-built/test_check_pages.py -v` from the worktree root. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `check_text` and a `main()`** in `check_pages.py`, stdlib only. Sentences split on `.`, `!` or `?` followed by whitespace, after stripping `**` bold markers; words are runs of non-space characters.
- [ ] **Step 4: Run the tests.** Expected: all pass.
- [ ] **Step 5: Run the checker on the spec** as a smoke test: `python docs/as-built/check_pages.py docs/superpowers/specs/2026-11-25-as-built-design-first-half-design.md`. Report the output (problems there are not fixed; the spec isn't a page).
- [ ] **Step 6: Commit** `docs: a checker for the as-built pages (PC-F1-S0)`.

---

### Tasks 2-6: One stage page each

All five follow the same steps. They are independent and may run in parallel after Task 1. Each agent edits only its own page.

| Task | Create | Stories and issues covered (on `main`) | Main sources |
|---|---|---|---|
| 2 | `docs/as-built/01-control-plane.md` | P1-F1-S0, S1, S2, S3, S4, S6; #46 | `catalog/` (README, `CHANGING.md`, `SIZING.md`, schema, tools), `lab/seed/catalog`, `lab/seed/manifests`, `lab/playbooks/gitlab*.yml`, `manifest_checks.yml`, spec `2026-11-24-46-rpm-closure-baseline-design.md` |
| 3 | `docs/as-built/02-dmz-acquire.md` | P1-F2-S0 to S6, S8; #51 | `lab/seed/dmz-acquire`, `lab/seed/dmz-catalog`, `lab/playbooks/acquire*.yml`, specs for S5, S6, S8, `docs/drops-and-all-or-nothing.md` |
| 4 | `docs/as-built/03-crossing-1-and-intake.md` | P1-F3-S1, S2; #52; #33 | `lab/seed/intake`, `lab/playbooks/nexus*.yml`, `intake_*.yml`, `telemetry_proxy_checks.yml`, the Caddy and Nexus roles under `lab/`, specs for P1-F3-S2 and #33, `docs/drops-downstream.md` |
| 5 | `docs/as-built/04-vetting-recheck.md` | P1-F4-S1 part B (#55, merged as #64) | `lab/seed/vetting`, `lab/playbooks/vetting*.yml`, spec `2026-11-24-p1-f4-s1-recheck-design.md`, `docs/trust-gates-and-evidence.md` |
| 6 | `docs/as-built/05-lab-and-operations.md` | P1-F0-S0, S1, S6; hosts and sizes; how secrets are kept and scoped (on `main` only) | `lab/README.md`, `lab/hyperv/`, `lab/inventory/`, `lab/playbooks/lab_health.yml`, the vault's `plan/phased-plan.md` "Lab stand-ins" table |

**Interfaces:**
- Consumes: Task 1's checker.
- Produces: one page with the seven headings. Its first line under the title is one sentence saying which stage it covers. It ends with a "See also" line linking the overview (`README.md`) and the neighbouring pages by file name.

- [ ] **Step 1: Read** the spec, then the vault notes for each story in the row (history and reasons), then the sources at `main` (the facts).
- [ ] **Step 2: Write the page** in the seven sections. "What it's for" states the risk it removes as a hypothetical. "How it works" has one Mermaid diagram. In "What was proven", each claim names its check playbook (or measured record, or decision record) and what it asserts, plus the story's PR link.
- [ ] **Step 3: Run** `python docs/as-built/check_pages.py docs/as-built/0N-*.md`. Expected: exit 0. Fix and re-run until clean.
- [ ] **Step 4: Self-check the Review Focus.** Grep the page for `#50`, `#56`, `#57`, `#49`, `#62`, `#16`, `was missed`, `were missed`, `got in`, `happened`, `incident`. Read each hit and fix any that breaks a rule.
- [ ] **Step 5: Commit** `docs: as-built page 0N, <stage> (PC-F1-S0)`.
- [ ] **Step 6: Report:** the word count, every number on the page with where it was checked, every place the notes and the code disagreed, and each image placeholder.

---

### Task 7: The overview and the pointers

**Files:**
- Create: `docs/as-built/README.md`
- Modify: `cross-enclave-architecture.md` (one line near the top)
- Modify: `README.md` (one line under "Current design: start here")

**Interfaces:**
- Consumes: the five pages from Tasks 2-6. The overview says nothing a page doesn't.

- [ ] **Step 1: Write `README.md`**, about 1,000 words, in the spec's six parts:
  1. The three risks as hypotheticals, then how standardized, automated pulls and built checks remove them.
  2. One Mermaid diagram of the path: catalog → DMZ acquire → crossing 1 → intake → quarantine → vetting re-check. The unbuilt half is one dashed box.
  3. A table: stage, the risk it removes, how, where it's proven, and a link to its page.
  4. The trust boundaries.
  5. In flight (with PR links) and next.
  6. How to read the rest, with links to `cross-enclave-architecture.md` and `lab/README.md`.
- [ ] **Step 2: Add the pointers:** `What's built so far: [docs/as-built/](docs/as-built/README.md)` in both files.
- [ ] **Step 3: Run** `python docs/as-built/check_pages.py`. Expected: exit 0 over all six pages.
- [ ] **Step 4: Commit** `docs: as-built overview and pointers (PC-F1-S0)`.

---

### Task 8: Screenshots (controller only)

**Files:**
- Create: `docs/as-built/img/*.png` (at most two per page)
- Modify: the pages' `<!-- image: … -->` placeholders

- [ ] **Step 1:** For each placeholder, pick a matching image from the vault's `screenshots/` folder, using `screenshots/Screenshots.md` to find it by story ID.
- [ ] **Step 2:** Open each image and check it by eye for tokens, passwords and keys. Skip any with doubt.
- [ ] **Step 3:** Copy it to `docs/as-built/img/<page>-<what>.png` and replace the placeholder with `![<what it shows>](img/<file>)` and a one-line caption. Remove unused placeholders.
- [ ] **Step 4: Run** the checker. Expected: exit 0. **Commit** `docs: screenshots for the as-built pages (PC-F1-S0)`.

---

### Task 9: Final checks, review and PR (controller)

- [ ] **Step 1: In-flight re-check.** `gh pr view` for #54, #60, #61, #70, and #50's branch. For any that merged, move its work into its page as built, with its recorded live result.
- [ ] **Step 2: Vetting drift.** Check vet-git01's `vetting` main against `lab/seed/vetting`. If they still differ, add one line to page 04's "Limits and open items" with the fix.
- [ ] **Step 3: Whole-set review on Opus:** accuracy against the code at `main`, over-claiming, risks told as events, and the Review Focus list. Fix every finding, then re-run the checker.
- [ ] **Step 4: Open the PR** to `main`: title `docs: as-built design, catalog through quarantine (PC-F1-S0)`, body with `Closes #71`, built with `--body-file`. View each page on GitHub and confirm every Mermaid diagram renders.
- [ ] **Step 5: Vault updates:** the handoff's "after each story" rule gains `docs/as-built/`; one screenshot of the rendered overview in the Screenshots note under PC-F1-S0; the story's status and its Kanban card; a log line.
