---
type: Plan
description: "Plan for one documentation set: move and preserve, a set-wide checker, the glossary, seven rewritten sections, 18 new runbooks and a final review."
story: docs-unification
issue: 227
status: draft
created: 2026-12-04
---
# Docs unification plan: one documentation set

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks marked **implementer** go to a Sonnet subagent. Tasks marked **orchestrator** are done by the Fable session itself.

**Goal:** Turn the Phase 1 documents in the repo and the vault into one numbered documentation set under `docs/`, with the history kept, 18 new runbooks, a glossary and a checker.

**Architecture:**
- Task 1 moves every file with `git mv` and copies the vault's plan folder. After it, every old path is gone and every existing test passes.
- `docs/check_docs.py` is the set-wide checker. It reuses the writing rules in `check_pages.py` and adds the new rules.
- Each writing task rewrites one group of pages from named sources. A page is done when `check_docs.py` passes on it and a reviewer has read it against its sources.

**Tech Stack:** Markdown with Mermaid, rendered by GitHub. Python 3.14 on Windows, standard library only, tested with `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-04-docs-unification-design.md`. Read it first. It is the authority where this plan is silent. Its page tables, runbook table and glossary rules are the contract.

**Branch:** `227-docs-one-unified-documentation-set-for-the-proof-of-concept`, in the main checkout, from main `86bf7a9`.

**Story folder** (git-excluded): `.superpowers/sdd/2026-12-04-docs-unification/`, called `W` below. It holds `progress.md` (the ledger) and `conflicts.md` (the disagreements between sources).

**Vault:** `C:/Users/<user>/OneDrive/Documents/obsidian/architecture-software-supply-chain`, called `V` below. Read only.

## Global Constraints

- **Docs and checkers only.** No lab login, no `ssh`, no lab run, no change to lab code beyond the path fixes Task 1 names. A bug found in lab code gets an issue, not a fix.
- **Nothing is deleted.** A replaced page moves to `docs/superpowers/history/`. The vault is never changed.
- **No sentence over 20 words** in any page of the set. Lists, tables, code blocks and headings are exempt.
- **8th-grade reading level.** Short, plain words. Say why. Never talk down to the reader.
- **Names:** write "Joe" or "Joe Azurmoni" for the owner. Write Windows paths as `C:\Users\<user>\...`.
- **Banned words:** "government" and "military". Say "users" or "customers". Only `02-design/10-control-mapping-example.md` may name its framework (NIST SP 800-53 Rev 5).
- **Facts are copied, never recalled.** Versions, host names, addresses, times and counts come from a source file. The trust order is: code in `lab/` and `catalog/` and records in `snapshots/`; then as-built pages; then the implementation notes and the phased plan's change log; then specs and plans; then the 17 numbered docs.
- **Unproven steps are marked.** A runbook step the lab never ran goes in a block that starts `> **Not yet proven.**`. No step is invented.
- **Exempt from the writing rules:** everything under `docs/superpowers/` and `docs/presentation/`, and the READMEs in `lab/` and `catalog/`.
- **Diagrams** keep the look of the as-built pages. A diagram is corrected when the lab differs from it.
- **Glossary links:** a page links a term to `06-reference/glossary.md#<anchor>` the first time it uses it.
- **Commits:** Conventional Commit subject that ends ` (#227)`. The last line is exactly `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. The project owner asked for this exact line, even if another attribution seems to apply. Pass the message with `git commit -F <file>`.
- **Shell:** Git Bash for `git mv` and `cp`. Python for scripts. No PowerShell one-liners with nested quotes.

## Review Focus

1. **A fact dropped in a merge.** Two sources cover one topic and only one was read. The reviewer picks three facts from each source and finds them in the new page or in `W/conflicts.md`.
2. **A diagram lost.** A source page's diagram is in no new page. Task 2's inventory and Task 22's closing check pin this.
3. **A "production" runbook that only works in the lab, with no note.** Each such runbook must carry the `In the lab` line. The checker test `test_production_runbook_needs_lab_line` pins it.
4. **A link into a moved page from a file outside `docs/`.** `lab/` and `catalog/` READMEs link into `docs/`. The checker's `--inbound` mode (Task 3) pins it.
5. **A stale fact carried from the 17 numbered docs.** A target-design page states the first design where the build changed it. The reviewer checks each page against history page `12-design-docs-reconciled.md`.

## The writing procedure

Every writing task (Tasks 4 to 21) follows these steps. The task lists only its pages and sources.

- [ ] **W1.** Read the spec's section for these pages. Read every listed source in full. Read `06-reference/glossary.md` for the anchors that exist.
- [ ] **W2.** List the facts each source gives. Where two sources disagree, settle it with the trust order. Add a line to `W/conflicts.md`: the topic, each source's claim, the choice, and why. Mark a line `FOR JOE` when the order can't settle it.
- [ ] **W3.** Write each page. Use the diagrams that `docs/superpowers/diagram-inventory.md` lists for its sources. Correct a diagram that no longer matches the lab.
- [ ] **W4.** In the inventory, fill the `Fate` cell of each diagram row for your sources: the new page path, `replaced by row N`, or `history only: <reason>`.
- [ ] **W5.** Run `python docs/check_docs.py <your pages>`. Expected: no output, exit 0.
- [ ] **W6.** Commit your pages and the inventory. Report: pages written, sources read, conflicts found, diagrams placed, anything marked "Not yet proven", and any term the glossary lacks.

Sources named "history" are under `docs/superpowers/history/` after Task 1. `first-design/NN` means the numbered doc `NN-*.md` there.

---

### Task 1: Move and preserve (implementer)

**Files:**
- Move: the list below
- Create: `docs/superpowers/plan/` (vault copy), `docs/superpowers/history/README.md`, `docs/superpowers/plan/README.md`
- Modify: `.github/workflows/as-built.yml`, `docs/03-as-built/check_pages.py`, `docs/05-rebuild/check_guide.py`, both test files, `lab/tests/test_enclaves.py:430`, `lab/inventory/group_vars/all.yml:66`, `lab/playbooks/files/tests/test_gate1_runbook.py`, links in `lab/README.md`, `lab/import-station/README.md`, `lab/tools/as_built/README.md`, `catalog/README.md`

**Produces:** the folder layout every later task writes into.

- [ ] **Step 1: Move with `git mv`.**

| From | To |
|---|---|
| `01-*.md` … `17-*.md`, `cross-enclave-architecture.md` | `docs/superpowers/history/first-design/` |
| `archive/*` | `docs/superpowers/history/archive/` |
| `docs/drops-and-all-or-nothing.md`, `docs/drops-downstream.md`, `docs/trust-gates-and-evidence.md`, `docs/as-built/12-design-docs-reconciled.md` | `docs/superpowers/history/phase-1-pages/` |
| `docs/as-built/` (the rest, with `img/` and both `.py` files) | `docs/03-as-built/` |
| `docs/03-as-built/10-starting-from-zero.md` | `docs/01-overview/03-small-wins.md` |
| `docs/runbooks/` | `docs/04-runbooks/` |
| `docs/rebuild/` | `docs/05-rebuild/` |
| `docs/policy/dmz-to-vetting-firewall.md` | `docs/06-reference/firewall-policy.md` |
| `docs/backlog/phase-1-one-shot.md` | `docs/07-roadmap/02-phase-1-one-shot.md` |

- [ ] **Step 2: Copy the vault plan folder.** Copy every file under `V/plan/` to `docs/superpowers/plan/` with the same subfolders. Skip `Kanban.md`, `implementation-plans/design-specs/` and `implementation-plans/story-plans/`. Expected: 23 files. Check each copy with `cmp`.
- [ ] **Step 3: Scan the copies.** Run the secret scan in `lab/tools/secret_scan/` on `docs/superpowers/plan/`, as its README describes. Expected: `SCAN CLEAN`. If the scan can't run on this PC, stop and report. Do not add any `secret-scan:allow` marker.
- [ ] **Step 4: Write the two READMEs** as the spec's "Keeping the history" section says. Include the notes on `phase-1-one-shot.md` and `Implementation plans.md`.
- [ ] **Step 5: Fix what points at old paths.**
  - `check_pages.py`: default glob to `docs/03-as-built/*.md`; drop pages 10 and 12 from `NOT_STAGE_PAGES`; keep `MAX_WORDS = 30` for now (Task 3 changes it).
  - `check_guide.py`: the `sys.path` insert names `03-as-built`; defaults name `docs/05-rebuild`.
  - Both test files: every `docs/as-built` and `docs/rebuild` path.
  - The workflow: paths `docs/**` and the workflow file; commands at the new paths; add a step for `python -m unittest docs/05-rebuild/test_check_guide.py -v`.
  - `test_enclaves.py`: `POLICY_MD = ROOT / "docs" / "06-reference" / "firewall-policy.md"`. Fix the comment in `all.yml`.
  - `test_gate1_runbook.py`: the runbook path.
  - Links from `lab/` and `catalog/` READMEs into moved pages. Change the link target only.
  - Relative links inside moved pages that now break, such as `../../cross-enclave-architecture.md`. Point them at the history copy for now. Later tasks repoint them.
- [ ] **Step 6: Verify.**

Run: `python -m unittest docs/03-as-built/test_check_pages.py docs/05-rebuild/test_check_guide.py -v` — expected: OK.
Run: `python docs/03-as-built/check_pages.py` and `python docs/05-rebuild/check_guide.py` — expected: exit 0. Link errors that only a later task can fix are listed in the report, not hidden.
Run: `git ls-files | grep -v /` — expected: only `.gitattributes`, `.gitignore`, `LICENSE`, `README.md`.
Run: `git grep -nE "docs/(as-built|runbooks|rebuild|policy|backlog)/" -- . ":!docs/superpowers" ":!snapshots"` — expected: no output.

- [ ] **Step 7: Commit** as `docs: move pages into the numbered tree and keep the history (#227)`.

The two lab tests (`test_enclaves.py`, `test_gate1_runbook.py`) need PyYAML and run on the provisioning VM. The orchestrator runs them in Task 22.

### Task 2: Diagram inventory (implementer)

**Files:**
- Create: `docs/superpowers/diagram-inventory.md`, `W/list_diagrams.py`

- [ ] **Step 1:** Write `W/list_diagrams.py`. It walks `docs/` (not `presentation/`, not `superpowers/specs`, not `superpowers/plans`), `lab/**/README.md` and `catalog/*.md`. For each Mermaid block it prints the file, the nearest heading above, the first line of the block and the node count.
- [ ] **Step 2:** Build the inventory table: `# | Source file | Heading | What it shows | Fate`. Write "What it shows" by reading each diagram. Leave `Fate` empty.
- [ ] **Step 3:** Under the table, list groups of diagrams that show the same thing, and name the clearest in each group with one line of reason.
- [ ] **Step 4: Verify.** The row count equals the script's block count. Commit as `docs: inventory every diagram before the rewrite (#227)`.

### Task 3: The set-wide checker (implementer)

**Files:**
- Create: `docs/check_docs.py`, `docs/test_check_docs.py`
- Modify: `docs/03-as-built/check_pages.py` (`MAX_WORDS = 20`), `.github/workflows/as-built.yml`

**Interfaces:**
- Consumes: the writing rules in `check_pages.py` (sentence length, banned words, leaks, secrets, links). Read the file for the function to call. `check_guide.py` shows how to reuse it and how to mask `C:\Users\<user>\`.
- Produces: `python docs/check_docs.py [--inbound] [--list-unproven] [files...]`. With no files it checks every `*.md` under `docs/`, except `superpowers/` and `presentation/`. Output is `file:line: message`, exit 0 or 1. `check_file(path: str, root: str) -> list[tuple[int, str]]`.

- [ ] **Step 1: Write the failing tests** in `docs/test_check_docs.py`. Each builds a temp tree.

| Test | Asserts |
|---|---|
| `test_sentence_of_21_words_fails` | A 21-word sentence is reported; a 20-word one is not |
| `test_lists_tables_code_exempt` | A long list item, table cell and code line are not reported |
| `test_broken_link_and_anchor_fail` | A link to a missing file, and to a missing `#anchor`, are each reported |
| `test_design_page_needs_mermaid` | A page in `02-design/` or `03-as-built/` with no Mermaid block is reported; `README.md` there is not |
| `test_runbook_skeleton` | A page in `04-runbooks/` (not `README.md`) must have a line starting `**Scope:**` with `Lab only`, `Mostly lab` or `Carries to production`, and the headings `## When to use it`, `## Before you start`, `## Check it worked`, `## If something goes wrong` |
| `test_production_runbook_needs_lab_line` | Scope `Carries to production` with no line starting `**In the lab:**` is reported |
| `test_acronym_must_be_in_glossary` | `XYZQ` in prose with no `XYZQ` row in `06-reference/glossary.md` is reported; one in the allow-list or in code is not |
| `test_wikilink_fails` | `[[note]]` in prose is reported |
| `test_user_path_placeholder_ok` | `C:\Users\<user>\x` passes; `C:\Users\someone\x` is reported |
| `test_framework_page_exemption` | `NIST` passes anywhere; "government" is reported even in `10-control-mapping-example.md` |
| `test_superpowers_and_presentation_skipped` | A bad page under either folder is not checked |
| `test_inbound_mode` | With `--inbound`, a broken link from `lab/README.md` into `docs/` is reported |
| `test_not_yet_proven_block_listed` | `--list-unproven` prints each `> **Not yet proven.**` block's file and line |

- [ ] **Step 2:** Run `python -m unittest docs/test_check_docs.py -v`. Expected: every test fails or errors.
- [ ] **Step 3: Implement.** An acronym is a word of three or more capital letters, outside code. The glossary's acronym rows are table rows under its `## Acronyms` heading. The steps between the fixed runbook headings are free-form, because the six existing runbooks name theirs differently.
- [ ] **Step 4:** Run the tests. Expected: OK. Set `MAX_WORDS = 20` in `check_pages.py` and fix any unit test of its own that pinned 30.
- [ ] **Step 5:** Add to the workflow: `python -m unittest docs/test_check_docs.py -v` and `python docs/check_docs.py --inbound`.
- [ ] **Step 6: Commit** as `feat(docs): set-wide checker for the writing rules (#227)`. The whole-set run fails until the pages are rewritten. That is expected, and Task 22 is its gate.

### Task 4: Glossary, first full draft (implementer)

**Files:**
- Create: `docs/06-reference/glossary.md`

**Sources:** history `first-design/15`; the tool list in the spec; `lab/README.md`; every README under `lab/seed/`; `catalog/README.md`, `catalog/RENOVATE.md`; `docs/03-as-built/*.md`.

**Produces:** anchors later tasks link to. Headings are `## Acronyms`, `## Tools`, `## Project terms`. Each tool and term is a `###` heading, so its anchor is its name in lower case with hyphens.

- [ ] Follow W1 to W6. Each tool entry has three short parts: what it is, what it does in general, what it does here. Find the tools by searching the sources, not from the spec's list alone. Do not define common words such as "server" or "container".
- [ ] End the report with the list of anchors.

### Tasks 5 to 7: Target design (implementer, one task each)

**Files:** create under `docs/02-design/`. Each page ends with `## What the lab built`, which links to the matching `03-as-built/` page. Use history `phase-1-pages/12-design-docs-reconciled.md` for that section on every page, and `first-design/cross-enclave-architecture.md` as the newer source wherever it differs from a numbered doc.

| Task | Pages | Sources (history) |
|---|---|---|
| 5 | `01-scope-and-assumptions.md`, `02-architecture.md`, `03-content-pipelines.md`, `04-vetting-and-evidence.md` | `first-design/01` to `04`, `phase-1-pages/drops-and-all-or-nothing.md`, `phase-1-pages/drops-downstream.md` |
| 6 | `05-approval-and-findings.md`, `06-transfer-and-import.md`, `07-release-engineering.md`, `08-signing-and-keys.md` | `first-design/05` to `09` |
| 7 | `09-monitoring.md`, `10-control-mapping-example.md`, `11-options.md`, `12-network-automation.md`, `README.md` | `first-design/10` to `13` |

- [ ] Each task follows W1 to W6.
- [ ] **Task 7, the control mapping page.** Open by saying it is an example of mapping the design to one popular compliance framework. Keep every NIST SP 800-53 Rev 5 control ID and check each ID's short title. Add a `Status` column: `Evidence exists today`, `Phase 2`, `Phase 3` or `Not planned`. Take each status from the as-built pages and the phased plan. Remove notes about one customer's baselines and overlays. List any control ID or title you could not confirm in the report.

### Tasks 8 to 10: As built (implementer, one task each)

**Files:** edit in place under `docs/03-as-built/`. Keep the seven stage headings that `check_pages.py` requires. Keep every proven fact and every diagram, unless the inventory names a clearer duplicate.

| Task | Pages | Extra sources to fold in |
|---|---|---|
| 8 | `01-control-plane.md`, `02-dmz-acquire.md`, `03-crossing-1-and-intake.md` | history `phase-1-pages/drops-*.md` (what was built), `phase-1-pages/trust-gates-and-evidence.md` gates 1 and 2 |
| 9 | `04-vetting-recheck.md`, `05-lab-and-operations.md`, `06-target-a-store.md` | `trust-gates-and-evidence.md` gate 3 and the "not-checkable" sections |
| 10 | `07-promote.md`, `08-bundle-build.md`, `09-pilots-and-gate-1.md`, `11-lab-vs-production.md`, `README.md` | `V/plan/phased-plan.md` change log for Gate 1 and the 19.6.2 run |

- [ ] Each task follows W1 to W6, then runs `python docs/03-as-built/check_pages.py <pages>`. Expected: exit 0.
- [ ] Move step-by-step operator text out to the matching runbook's source list in `W/progress.md`. Leave a link where it was. The runbook tasks pick it up.
- [ ] Task 10 rewrites `README.md` as the section's index. The whole-path story moves to the overview (Task 21), so the README keeps a short version and links there.

### Tasks 11 and 12: Rebuild guide (implementer, one task each)

**Files:** edit in place under `docs/05-rebuild/`.

| Task | Pages |
|---|---|
| 11 | `README.md`, `01-bare-pc.md` to `06-store-and-first-drop.md` |
| 12 | `07-openshift-and-vetting.md` to `12-record-and-compare.md`, `proof/cold-read.md` |

- [ ] **Prose only.** Do not change a command, a code block, a step number, the step order or a stage heading. `proof/cold-read.md` is a record: shorten sentences only, and change no finding.
- [ ] Follow W3 to W6, then run `python docs/05-rebuild/check_guide.py`. Expected: exit 0.
- [ ] Verify: `git diff -U0 <base> -- docs/05-rebuild | grep -E "^[-+]( {4}|\t|```)"` shows no changed code line. Report the output.

### Task 13: Roadmap (implementer)

**Files:** create under `docs/07-roadmap/`: `README.md`, `01-phases-and-gates.md`, `03-phase-2-and-3.md`, `04-risks-and-open-questions.md`, `05-renovate-trade-study.md`. Edit `02-phase-1-one-shot.md` for the writing rules only.

**Sources:** `docs/superpowers/plan/phased-plan.md`, `docs/superpowers/plan/features/Phase 2 Trust.md`, `Phase 3 Automate.md`, `PC-F1 PoC close-out.md`, `docs/superpowers/plan/Renovate vs manifest bot trade study.md`; history `first-design/14`, `16`, `17`; the "Limits and open items" section of each as-built page.

- [ ] Follow W1 to W6. Page 01 states that Gate 1 was declared on 2026-12-04. Page 03 says which Phase 2 stories are drafts (D1 to D5) that Joe has not yet accepted. Keep story and issue numbers exactly.

### Task 14: The six existing runbooks (implementer)

**Files:** edit in place under `docs/04-runbooks/`: the six pages. Create `README.md` (an index table: runbook, scope, who uses it) and list all 23 runbook file names from Tasks 15 to 19, so links can be written now.

- [ ] Add the `**Scope:**` line and the four fixed headings to each. All six are `Carries to production`, so each gets an `**In the lab:**` line that links to `../06-reference/lab-hosts.md`.
- [ ] `gate-1-trace.md` is checked by `lab/playbooks/files/tests/test_gate1_runbook.py`. Read that test first and keep every heading and string it asserts.
- [ ] Follow W3 to W6.

### Tasks 15 to 19: New runbooks (implementer, one task each)

**Files:** create under `docs/04-runbooks/`. Use the shape from Task 14. Read `upgrade-an-image-mode-host.md` as the model for tone and depth. Give a flow diagram to each runbook with more than one actor or system.

| Task | Runbooks (file name) | Scope | Sources |
|---|---|---|---|
| 15 | `start-up-and-shut-down-the-lab.md`; `reach-gitlab-and-nexus-from-windows.md`; `back-up-the-lab-secrets.md`; `find-the-provisioning-vm-and-run-ansible.md` | Lab only | `V/Lab shutdown and startup.md`; `V/GitLab access from Windows.md` and `V/GitLab access dmz-git01.md`; `V/Back up the lab secrets.md`; `V/architecture-software-supply-chain-handoff.md` ("Where things are"), `lab/README.md` steps 1 to 3, `lab/run-tools.sh` |
| 16 | `add-a-product-to-the-catalog.md`; `move-a-product-to-a-new-version.md`; `review-an-import-and-handle-a-reject.md`; `read-a-vetting-verdict.md` | Production | `catalog/ADDING.md`; `catalog/CHANGING.md`, `catalog/RENOVATE.md`; `lab/seed/intake/README.md`; `lab/seed/vetting/README.md`, history `trust-gates-and-evidence.md` |
| 17 | `approve-and-promote-content.md`; `review-the-manifest-bot-mr-and-lock-a-target.md`; `build-a-bundle-and-write-it-to-media.md`; `import-a-bundle-at-a-target.md` | Production | `lab/seed/vetting/README.md` ("The promotion decision", "Promotion"), `03-as-built/07`; `lab/seed/release/README.md`; the same and `03-as-built/08`; `lab/import-station/README.md` |
| 18 | `follow-one-release-end-to-end.md`; `plan-work-around-the-quiet-windows.md` | Production; Mostly lab | `V/implementation-notes.md` (search "19.6.2" and "#216"), `docs/presentation/deck/core.py` slides 7 to 15, images in `docs/presentation/img/`; `03-as-built/05` "Quiet windows", `03-as-built/08` "Busy windows" |
| 19 | `rotate-tokens-and-certificates.md`; `free-disk-space-in-the-stores.md`; `snapshot-the-lab-and-restore-from-it.md` | Production; Production; Lab only | Search `lab/` READMEs, `catalog/RENOVATE.md` ("The bot token"), `lab/seed/dmz-renovate/README.md` and `V/implementation-notes.md` for "token", "rotate", "certificate", "expire"; the same for "disk", "cleanup", "compact", plus `catalog/SIZING.md`; `snapshots/README.md`, `lab/tools/as_built/README.md`, specs `2026-11-30-pc-f1-s1-*` and `-s2-*` |

- [ ] Each task follows W1 to W6.
- [ ] **Task 15:** the vault notes carry real user paths and a real name. Write `C:\Users\<user>\...` and "Joe". Show no password or token value.
- [ ] **Task 16, first two runbooks:** give the path and the decisions in under 500 words each, then link to the full steps in `catalog/`. Do not copy the steps.
- [ ] **Task 18, quiet windows:** say that the two hourly windows are lab only, because the hosts are small. Say that the nightly window is not: it keeps two jobs from changing the Nexus store at once, and production needs a real lock (issue #158). Copy the window times from `03-as-built/05`.
- [ ] **Task 18, the release walk:** use only images already under `docs/presentation/img/`. Copy MR numbers, the bundle name `target-a-2026.12-1` and times from the notes.
- [ ] **Task 19:** expect gaps. Where the lab never ran a step, use the `Not yet proven` block and say what is known. The restore half of the snapshot runbook is likely such a block.

### Task 20: Reference pages (implementer)

**Files:** create `docs/06-reference/codes.md`, `lab-hosts.md`, `where-the-code-is.md`, `README.md`. Edit `firewall-policy.md` for the writing rules.

**Sources:** `lab/seed/intake/README.md`, `lab/seed/vetting/README.md`, `lab/seed/release/README.md`, `lab/import-station/README.md` (every code); `03-as-built/05`, `lab/README.md`, `lab/inventory/` (hosts); every README under `lab/` and `catalog/`.

- [ ] `codes.md`: one table per stage, with the columns code, what it means, what to do. Check each code against the code in `lab/seed/*/bin` with `git grep`. List any code a README names that the code no longer has.
- [ ] `firewall-policy.md`: read `lab/tests/test_enclaves.py` near line 430 first. Keep the rule table byte for byte, because the test compares it with the inventory.
- [ ] `lab-hosts.md`: no secret, and no home-network address. The lab switch addresses (10.77.0.x) are fine.
- [ ] Follow W1 to W6.

### Task 21: Overview, front page and root README (implementer)

Runs after Tasks 5 to 20, because it summarises them.

**Files:** create `docs/01-overview/01-purpose.md`, `02-the-whole-path.md`, `04-what-phase-1-proved.md`, `README.md`; edit `03-small-wins.md`; create `docs/README.md`; rewrite `README.md` at the root.

**Sources:** history `first-design/01`; history `phase-1-pages/trust-gates-and-evidence.md`; `docs/03-as-built/README.md` as it was at `86bf7a9` (`git show 86bf7a9:docs/as-built/README.md`); `docs/superpowers/plan/phased-plan.md`; `docs/03-as-built/09-pilots-and-gate-1.md`; every section README.

- [ ] `docs/README.md`: what the project is in five lines, the whole-path diagram, and a reading path for each reader the spec names.
- [ ] Root `README.md`: under 300 words. What this is, the diagram, where to start, the license.
- [ ] Follow W1 to W6.

### Task 22: Close the set (orchestrator)

- [ ] **Glossary:** run `python docs/check_docs.py`. Add every missing acronym and every term the task reports asked for. Remove entries no page uses.
- [ ] **History pointers:** add one line at the top of each history page that has a newer page: `> **Moved.** The current page is [name](path).` Change nothing else in it.
- [ ] **Repoint** the links that Task 1 aimed at history copies, and the `lab/` and `catalog/` README links, to the new pages.
- [ ] **Inventory:** every row has a fate. Fix any that does not.
- [ ] **Verify.**

Run: `python docs/check_docs.py --inbound` — expected: exit 0.
Run: `python docs/03-as-built/check_pages.py`; `python docs/05-rebuild/check_guide.py` — expected: exit 0.
Run: `python -m unittest docs/test_check_docs.py docs/03-as-built/test_check_pages.py docs/05-rebuild/test_check_guide.py docs/superpowers/test_sync_to_vault.py` — expected: OK.
Run on the provisioning VM, with the helper earlier stories used (`.superpowers/sdd/*/run-tests.sh`): `lab/tests/test_enclaves.py` and `lab/playbooks/files/tests/test_gate1_runbook.py` — expected: OK. If the VM is off, list this for Joe; do not skip it silently.
Run: `python docs/check_docs.py --list-unproven` — keep the output for the pull request.
Run: `git log --format=%B 86bf7a9..HEAD | grep -c "Co-Authored-By: Claude Fable 5.2"` — expected: the commit count.

- [ ] **Vault copy check:** `cmp` every file in `docs/superpowers/plan/` against `V/plan/` again. Expected: no difference.

### Task 23: Final review and hand-over (orchestrator)

- [ ] Read the whole set in order, once as each reader in `docs/README.md`. Check each Review Focus line. Check that no two pages contradict each other on a version, host, time or count.
- [ ] Read `W/conflicts.md`. Settle what can be settled. List each `FOR JOE` line.
- [ ] Fix small findings directly. Send a larger finding back to a fresh implementer with the page and the finding.
- [ ] Push the branch. Open the pull request with `Closes #227`, the title `docs: one unified documentation set for the proof of concept (#227)`, the list of "Not yet proven" blocks, and the `FOR JOE` list.
- [ ] After Joe merges: run `python docs/superpowers/sync_to_vault.py`, update the handoff note's rule that names `cross-enclave-architecture.md`, and add the log entry.

## Order and parallel work

Tasks 1, 2, 3 and 4 run in that order. Tasks 5 to 20 touch separate files, so they may run side by side in groups of three or four. The orchestrator makes the commits one at a time when tasks overlap in time, because they share `diagram-inventory.md`. Task 14 runs before Tasks 15 to 19. Task 21 runs after Task 20. Tasks 22 and 23 are last.

Each implementer task gets a Sonnet reviewer. The reviewer reads the new pages against the listed sources and against Review Focus lines 1, 2 and 5.
