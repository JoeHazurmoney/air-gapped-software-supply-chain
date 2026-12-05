---
type: Plan
description: "PC-F1-S3 plan: the guide checker, pages 10 to 12, notes on docs 01-17, the 12-stage rebuild guide, the S1/S2 wiring, the cold read and the record."
story: PC-F1-S3
issue: 193
status: draft
created: 2026-12-03
---
# PC-F1-S3 plan: Rebuild guide and design docs

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks marked **implementer** go to a subagent on the model named. Tasks marked **controller** are git merges, vault work or dispatching, done in the main session. Task 13 goes to a **fresh** subagent with the brief given there, and nothing else.

**Goal:** Write the small-wins page, the lab-versus-production page, the docs 01-17 reconciliation and a 12-stage rebuild guide. Prove the guide with a tested checker, a cold-reader walk and links to S1's and S2's snapshots.

**Architecture:**
- `docs/as-built/check_pages.py` learns that pages 10 to 12 are not stage pages.
- `docs/rebuild/check_guide.py` masks the `C:\Users\<user>\` placeholder, runs `check_pages.check_text` without the skeleton, then adds anchors, step links, step coverage, named files, the stage skeleton and the pending marker.
- The pages are Markdown. Every page passes its checker before it is committed.

**Tech Stack:** Markdown with Mermaid, rendered by GitHub. Python 3.14 on Windows, standard library only, tested with `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-04-pc-f1-s3-rebuild-guide-design.md`. Read it first. It is the authority where this plan is silent. Its eight-wins table, stage table and checker rules are the contract for Tasks 2 to 11.

**Branch:** `193-pc-f1-s3-rebuild-guide`, worktree `C:/Users/joe/Documents/claude-code/asc-193-pc-f1-s3-rebuild-guide`, from main `f53027e`. Task 12 merges main again once S1 (#186) and S2 (#187) have merged.

**Story folder** (git-excluded): `.superpowers/sdd/2026-12-04-pc-f1-s3-rebuild-guide/`, called `W` below. It holds `progress.md`, the ledger.

## Global Constraints

- **Docs and checkers only.** No lab login, no `ssh`, no lab run, no change to lab code. A bug found in lab code gets an issue, not a fix.
- **Don't copy `lab/README.md`.** Link each step by its heading anchor. Copy a command only where the guide adds to it.
- **Never reorder steps.** Stages follow `lab/README.md` order (spec Decision 6).
- **Shared files wait for Task 12.** Don't edit `docs/as-built/README.md`, `docs/as-built/05-lab-and-operations.md`, `lab/README.md` or `cross-enclave-architecture.md` before then. S1 and S2 edit the same lines.
- **The eight wins** use S4's names, order and features exactly. In order:
  "Write down what we run", "Fetch it automatically", "Send it through one door", "Check it again inside", "Approve and promote", "Pack a bundle per target", "Import and serve", "Patch and prove it".
- **Today's problems are hypotheticals.** Say what *could* go wrong with manual pulls. Never say something happened.
- **Step words.** "Step N" means a `lab/README.md` step, always as a link to its heading. The guide's own order is "stage N". A line that cites bootc-airgap's own steps must name bootc-airgap.
- **Sibling files** are written `architecture-bootc-airgap/<path>`, never as a bare name.
- **Git-ignored runtime paths** (the `vendor` folder under `lab/`, `.lab-secrets`, `.e2e-vars.yml`) are named in words or in code blocks, never as a backticked prose path.
- **Paths in pages.** Windows paths only as `C:\Users\<user>\...`, and only in `docs/rebuild/`. No vault paths and no `obsidian://` links in any repo page.
- **Python.** Standard library only. Runs as `python` on Windows. Tests use `unittest` and temp folders, like `docs/as-built/test_check_pages.py`.
- **Commits.** Conventional Commits ending `(#193)`, made with `git commit -F <file>`. End with a blank line and the committer's own trailer. A Sonnet implementer writes `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Any other model uses its own name in the same form. The controller writes `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Check with `git log -1 --format=%B | sed '/^$/d' | tail -1`.
- **Parallel tasks.** Tasks that may run at once touch different files. The controller makes their commits one at a time, so two agents never share the git index.
- **Writing.** About an 8th-grade reading level. Every sentence 30 words or fewer. Short and plain, not robotic. Say why, not what. The reader is an engineer on another team; never belittle them. Keep the audience generic: say "users" or "customers". If a person must be named, use "Joe Azurmoni" or "Joe". Use they/them for Joe.

## Review Focus

The inputs the spec implies that most need a pinned test.

1. **Comment lines in `lab/README.md`'s code blocks read as headings** (`# on bootc-lab-pxe`). Task 2, `test_slugs_skip_fenced_headings`.
2. **A step link whose text and anchor disagree** ("step 12" pointing at step 13). Task 2, `test_step_text_must_match_anchor_number`.
3. **A real user folder passing as the placeholder.** Task 3, `test_placeholder_home_allowed_real_home_flagged`.
4. **Backslash script paths in PowerShell blocks going unchecked.** Task 3, `test_backslash_paths_in_code_checked`.
5. **Git-ignored runtime paths failing the run.** Task 3, `test_ignored_runtime_paths_skipped`.
6. **A cold-read finding that quotes a wrong path failing the run.** Task 3, `test_proof_files_skip_paths`.
7. **Pages 10 to 12 failing the as-built skeleton.** Task 1, `test_non_stage_pages_skip_skeleton`.

## File structure

- `docs/as-built/check_pages.py`, `docs/as-built/test_check_pages.py` (modify): the exempt list and the `skeleton` argument.
- `docs/rebuild/check_guide.py`, `docs/rebuild/test_check_guide.py` (new): the guide checker.
- `docs/as-built/10-starting-from-zero.md`, `11-lab-vs-production.md`, `12-design-docs-reconciled.md` (new).
- `01-context-scope-assumptions.md` to `17-features-level0-and-1.md` (modify): one status note each, under the H1.
- `docs/rebuild/README.md` and the 12 stage pages in the spec's stage table (new).
- `docs/rebuild/proof/cold-read.md` (new, Task 13).
- Task 12 only: `docs/as-built/README.md`, `docs/as-built/05-lab-and-operations.md`, `lab/README.md`, `cross-enclave-architecture.md`.

## Order and parallel work

```mermaid
flowchart LR
  T0["0 Ledger, sync"] --> T1["1 check_pages"]
  T1 --> T2["2 checker: links"] --> T3["3 checker: files"]
  T1 --> T4["4 page 10"]
  T1 --> T5["5 page 11"]
  T1 --> T6["6 page 12"]
  T3 --> T7["7 status notes"]
  T6 --> T7
  T3 --> T8["8 stages 1-4"]
  T3 --> T9["9 stages 5-8"]
  T3 --> T10["10 stages 9-12"]
  T8 --> T11["11 start page"]
  T9 --> T11
  T10 --> T11
  T4 --> T12
  T5 --> T12
  T7 --> T12
  T11 --> T12["12 merge S1 and S2<br/>GATED"]
  T12 --> T13["13 cold read"] --> T14["14 fix findings"] --> T15["15 record"]
```

- **Can run in parallel:** Tasks 4, 5 and 6 beside Tasks 2 and 3. Then Tasks 7, 8, 9 and 10 together.
- **Gated:** Task 12 waits for #186 and #187 to merge. Every task before it can finish first.
- **If the gate is slow:** Task 13 may run before Task 12 on stages 1 to 11. Then a second fresh reader walks stage 12 and the compare sections after Task 12.

---

### Task 0: Ledger and first sync (controller)

- [ ] **Step 1:** Create `W/progress.md` with one line per task, all "todo".
- [ ] **Step 2:** After this spec and plan are committed, run `python docs/superpowers/sync_to_vault.py` from the worktree. Expected: both files listed as copied, and a PC-F1-S3 row in the vault's Implementation plans table.

### Task 1: Exempt pages 10 to 12 from the skeleton (implementer, sonnet)

**Files:**
- Modify: `docs/as-built/check_pages.py`, `docs/as-built/test_check_pages.py`.

**Interfaces:**
- Produces: `NOT_STAGE_PAGES = {"10-starting-from-zero.md", "11-lab-vs-production.md", "12-design-docs-reconciled.md"}`. `check_text(path, text, repo_root, skeleton=None) -> list[str]`. `None` means decide by name: `STAGE_FILE` matches and the name is not in `NOT_STAGE_PAGES`. `True` or `False` forces it. Task 3 calls it with `skeleton=False`.

- [ ] **Step 1: Write the failing tests** in `test_check_pages.py`:
  - `test_non_stage_pages_skip_skeleton`: for each name in the set, a page at `docs/as-built/<name>` with no headings gives `[]`. A page `docs/as-built/09-x.md` with no headings still gives seven "missing heading" messages.
  - `test_skeleton_argument_overrides_name`: `check_text(<root>/docs/as-built/01-x.md, "word.\n", root, skeleton=False) == []`. `check_text(<root>/docs/as-built/README.md, "word.\n", root, skeleton=True)` has seven "missing heading" messages.
- [ ] **Step 2: Run** `python -m unittest docs/as-built/test_check_pages.py -v`. Expected: the two new tests FAIL.
- [ ] **Step 3: Implement** the set and the argument. Keep every existing behaviour.
- [ ] **Step 4: Run** the same command. Expected: `OK`, 22 tests. Run `python docs/as-built/check_pages.py`. Expected: exit 0, no output.
- [ ] **Step 5: Commit** `feat(docs): exempt the non-stage as-built pages from the skeleton (#193)`.

**Acceptance:** both commands pass, and no existing test changed.

### Task 2: Guide checker, part 1: anchors, step links and coverage (implementer, sonnet)

**Files:**
- Create: `docs/rebuild/check_guide.py`, `docs/rebuild/test_check_guide.py`.

**Interfaces:**
- Consumes: nothing yet. Task 3 joins this to `check_pages`.
- Produces, in `check_guide.py`:
  - `github_slug(heading: str) -> str`: strip, lowercase, drop every character that is not a Unicode word character, a hyphen or a space, then turn each space into `-`.
  - `heading_slugs(text: str) -> dict[str, int]`: slug to line number, for ATX headings outside code fences. A repeated slug gets `-1`, `-2` and so on, as GitHub does.
  - `lab_steps(readme_text: str) -> dict[int, tuple[str, int]]`: step number to (slug, line), from headings matching `^#{2,4} (\d+)\. ` outside fences.
  - `check_anchors_and_steps(path: str, text: str, repo_root: str) -> list[tuple[int, str]]`: (line, message) pairs. See Step 3.
  - `check_coverage(texts: dict[str, str], repo_root: str) -> list[str]`: `path:line: message` strings.
  - `LAB_README = "lab/README.md"`.

- [ ] **Step 1: Write the failing tests.** Each builds a temp repo with its own small `lab/README.md`, as `test_check_pages.py` does. The guide page sits at `<root>/docs/rebuild/page.md`.
  - `test_slug_examples`:
    - `github_slug("12. The drop: P1-F2-S5, one drop per kind from P1-F2-S8 (VM)") == "12-the-drop-p1-f2-s5-one-drop-per-kind-from-p1-f2-s8-vm"`
    - `github_slug("Home-lab-only exception: Nexus telemetry proxy (#33)") == "home-lab-only-exception-nexus-telemetry-proxy-33"`
    - ``github_slug("The `drop` job") == "the-drop-job"``
  - `test_slugs_skip_fenced_headings`: `"## Real\n```bash\n# on host\n```\n"` gives `{"real": 1}`.
  - `test_duplicate_heading_slugs`: `"## A\n## A\n"` gives `{"a": 1, "a-1": 2}`.
  - `test_lab_steps_reads_numbered_headings`: `"### 1. One\n### 2. Two (VM)\n#### OpenShift sets: P1-F5-S2 (#147)\n"` gives keys `{1, 2}`, with slugs `1-one` and `2-two-vm`.
  - `test_real_lab_readme_steps_are_contiguous`: read the real repo's `lab/README.md`. The keys equal `set(range(1, max + 1))`, and the max is at least 29.
  - `test_anchor_must_exist`: a link `[x](other.md#nope)` to a file holding `## Real` gives one message containing `anchor not found`. `[x](other.md#real)` gives none. A missing file gives nothing here, because `check_pages` already reports it.
  - `test_own_page_anchor`: `[x](#here)` passes when the page has `## Here`, and fails otherwise.
  - `test_step_text_must_match_anchor_number`: `[step 1](../../lab/README.md#2-two-vm)` gives one message containing `step 1`. `[step 2](../../lab/README.md#2-two-vm)` gives none.
  - `test_step_range_numbers_must_exist`: `[steps 1 to 9](../../lab/README.md#1-one)` gives one message naming 9.
  - `test_bare_step_mention_fails`: `"Run step 2 next.\n"` gives one message containing `link`.
  - `test_bootc_airgap_line_exempt`: `"Follow bootc-airgap's steps 1-3.\n"` gives none.
  - `test_stage_word_not_flagged`: `"Go back to stage 3.\n"` gives none.
  - `test_links_in_code_fences_ignored`: the bad links above inside a fence give none.
  - `test_coverage_reports_unlinked_steps`: with steps 1 and 2 in the README and one page linking only step 1, the result has one message. It points at the README's line for step 2 and contains `step 2`.
- [ ] **Step 2: Run** `python -m unittest docs/rebuild/test_check_guide.py -v`. Expected: FAIL, import error or missing names.
- [ ] **Step 3: Implement.** `check_anchors_and_steps` works on lines outside code fences:
  - For each Markdown link: skip URLs with a scheme. Resolve the path against the page's folder, or use the page itself for `#anchor`. If the target is an existing `.md` file and there is an anchor, the anchor must be in `heading_slugs` of that file.
  - If the target resolves to `<repo_root>/lab/README.md` and the link text matches `[Ss]teps? (\d+)`, the anchor must be the slug of that step. Every other number after "step" or "steps" in the text must be a step that exists.
  - Bare mentions: blank out link spans and code spans, then search `\b[Ss]teps? \d+`. Skip the line if it contains `bootc-airgap`.
  - Messages: `anchor not found: <link>`, `link says step N but points at <anchor>`, `step N does not exist in lab/README.md`, `step N cited without a link to lab/README.md`.
  - `check_coverage` reports `<repo_root>/lab/README.md:<line>: step N is not linked from any guide page`.
- [ ] **Step 4: Run** the same command. Expected: `OK`.
- [ ] **Step 5: Commit** `feat(rebuild): check anchors and lab step links in the guide (#193)`.

**Acceptance:** all tests pass, and the module imports nothing outside the standard library.

### Task 3: Guide checker, part 2: files, skeleton, pending and the CLI (implementer, sonnet)

**Files:**
- Modify: `docs/rebuild/check_guide.py`, `docs/rebuild/test_check_guide.py`.

**Interfaces:**
- Consumes: Task 1's `check_pages.check_text(path, text, repo_root, skeleton=False)`. Import it with `sys.path.insert(0, <repo>/docs/as-built)`, as the as-built tests do. Task 2's functions.
- Produces:
  - `check_text(path: str, text: str, repo_root: str, *, sibling: str | None = None, allow_pending: bool = False, paths: bool = True) -> list[str]`: `path:line: message` strings, sorted by line.
  - `check_links(path: str, text: str, repo_root: str) -> list[str]`: broken relative links and anchors only.
  - `main(argv: list[str]) -> int`. Flags: `--sibling DIR`, `--allow-pending`, `--links-only`. With no files, it checks `docs/rebuild/*.md` and `docs/rebuild/proof/*.md` and runs `check_coverage` on the first set.
  - Constants: `PENDING = "<!-- snapshot-pending -->"`. `STAGE_HEADINGS` is the spec's six headings, in order. `SCRIPT_EXT = (".yml", ".yaml", ".ps1", ".sh", ".py")`. `SIBLING_PREFIXES = ("architecture-bootc-airgap/", "../architecture-bootc-airgap/")`.

- [ ] **Step 1: Write the failing tests.**
  - `test_placeholder_home_allowed_real_home_flagged`: `C:\Users\<user>\Documents` and `C:/Users/<user>/x` give none. `C:\Users\alice\Documents` gives one message containing `vault path`, which is check_pages' leak message.
  - `test_code_paths_checked`: a fenced line `lab/run-tools.sh ansible-playbook lab/playbooks/missing.yml` gives one message naming `lab/playbooks/missing.yml`, once the temp repo has `lab/run-tools.sh`.
  - `test_backslash_paths_in_code_checked`: a fenced line `powershell -ExecutionPolicy Bypass -File lab\hyperv\Missing.ps1` gives one message.
  - `test_placeholder_tokens_skipped`: `lab/<name>.yml`, `$KEY`, `~/supply-chain/lab/x.yml` and `{{ var }}.yml` give none.
  - `test_ignored_runtime_paths_skipped`: `lab/vendor/roles/x.yml`, `../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519` and `.e2e-vars.yml` give none, in a fence and in backticks.
  - `test_bare_name_must_exist`: prose `` `acquire.yml` `` gives a message when no such file is in the repo, and none when `lab/playbooks/acquire.yml` exists.
  - `test_snapshot_prose_path_checked`: prose `` `snapshots/2026-12-04/lab/README.md` `` gives a message until that file exists.
  - `test_sibling_checked_only_with_flag`: `architecture-bootc-airgap/lab/missing.yml` gives none without `sibling`, and one message with `sibling=<a temp dir>`.
  - `test_stage_skeleton`: `docs/rebuild/01-x.md` missing `## Steps` gives a `missing heading` message. Headings out of order give an `out of order` message. `docs/rebuild/README.md` gets no skeleton check.
  - `test_pending_marker`: a page with `PENDING` gives one message by default, and none with `allow_pending=True`.
  - `test_proof_files_skip_paths`: `docs/rebuild/proof/cold-read.md` with a broken link and a missing `lab/x.yml` gives none. A 31-word sentence there still gives one.
  - `test_links_only`: `check_links` ignores a 31-word sentence and reports a broken link.
  - `test_main_exit_codes`: `main([<temp file with a 31-word sentence>]) == 1`. `main([<clean temp file>]) == 0`.
- [ ] **Step 2: Run** `python -m unittest docs/rebuild/test_check_guide.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - Masking: replace each match of `[A-Za-z]:[\\/]Users[\\/]<user>[\\/]` (any case) with `USERHOME/` before calling `check_pages.check_text`. Mask nothing else.
  - Code tokens: inside fences, split each line on whitespace and on `"'|;&()=,`. Turn `\` into `/`. Strip trailing `.,:;`. Check a token if it starts with `lab/`, `catalog/`, `docs/`, `snapshots/` or `.github/`, or ends in `SCRIPT_EXT`. Skip it if it has any of `<>{}*$~`, any path part starting with `.`, or starts with `lab/vendor`.
  - A token with no `/` must exist by base name anywhere in the repo, outside `.git`. Build that index once per run.
  - Prose backticks: bare names in `SCRIPT_EXT` follow the same base-name rule. `snapshots/` paths must exist. Other prefixes are already checked by `check_pages`.
  - Sibling paths: strip the prefix and check under `sibling`, only when it is given.
  - With `paths=False`, drop `check_pages` messages that contain `repo path not found` or `broken link`, and skip this module's path, anchor and step checks. `main` passes `paths=False` for files under `docs/rebuild/proof/`.
  - The stage skeleton applies to `docs/rebuild/NN-*.md` only. Messages match `check_pages`' wording: `missing heading: ...`, `heading out of order: ...`.
  - The pending message: `snapshot section still pending (fill it in Task 12)`.
- [ ] **Step 4: Run** `python -m unittest docs/rebuild/test_check_guide.py -v`. Expected: `OK`. Run `python -m unittest docs/as-built/test_check_pages.py`. Expected: `OK`.
- [ ] **Step 5: Docstring.** The module docstring gives the usage line from the spec and says the exit codes. Keep it under 15 lines.
- [ ] **Step 6: Commit** `feat(rebuild): check named files, stage skeleton and pending marks (#193)`.

**Acceptance:** both test files pass. `python docs/rebuild/check_guide.py --links-only 01-context-scope-assumptions.md` runs and prints its result (pass or fail is fine here).

### Task 4: Page 10, starting from zero (implementer, sonnet)

**Files:**
- Create: `docs/as-built/10-starting-from-zero.md`.

Read first: the spec's page 10 outline and eight-wins table, `docs/as-built/README.md` ("The risks this removes" shows the tone), and pages 01 to 09 for each win's "see it working".

- [ ] **Step 1: Write the page** to the spec's outline. Use this order:
  H1 "Starting from zero: eight small wins", why start small, today's process (problems A, B and C as hypotheticals), the Mermaid diagram, the summary table, one section per win, the MVP, after the eight wins.
  - The Mermaid diagram is `flowchart LR` with eight nodes, "1 Write down what we run" to "8 Patch and prove it". Each edge is labelled with what the win unlocks, in four words or fewer. Mark win 1 as the MVP.
  - Each win section is headed `## Win N: <plain name>` and has five bold-led parts: **What it delivers**, **Fixes**, **Needs first**, **Leaves for later**, **See it working**.
  - "See it working" uses full repo paths in backticks and links the as-built page. Check every path exists.
  - Name the feature ID in each section, and say that P1-F0 folds into wins 3 and 7.
  - The MVP section says why win 1 comes first (spec Decision 4), and that wins 1 and 2 together end forgotten downloads, as the deck says.
- [ ] **Step 2: Verify.**
  - `python docs/as-built/check_pages.py docs/as-built/10-starting-from-zero.md`. Expected: exit 0, no output.
  - `python docs/rebuild/check_guide.py --links-only docs/as-built/10-starting-from-zero.md` if Task 3 has landed. Expected: exit 0.
  - In Git Bash: `for n in "Write down what we run" "Fetch it automatically" "Send it through one door" "Check it again inside" "Approve and promote" "Pack a bundle per target" "Import and serve" "Patch and prove it"; do grep -cF "$n" docs/as-built/10-starting-from-zero.md; done`. Expected: eight numbers, each 3 or more (diagram, table and heading).
  - `grep -c '```mermaid' docs/as-built/10-starting-from-zero.md`. Expected: 1 or more.
  - Read every sentence about problems A, B and C. Each says "could" or "might", and none says something happened.
- [ ] **Step 3: Commit** `docs(as-built): starting from zero, eight small wins (#193)`.

**Acceptance:** AC1 and AC7 of the spec hold for this page.

### Task 5: Page 11, lab versus production (implementer, sonnet)

**Files:**
- Create: `docs/as-built/11-lab-vs-production.md`.

Read first: the spec's page 11 outline, and the "Lab versus production" section of each of pages 01 to 09. The issues named in the spec: #33, #109, #158.

- [ ] **Step 1: Write the page.** H1 "Where the lab stands in for production". Then:
  - one short paragraph on why a PoC uses stand-ins;
  - a Mermaid diagram with two subgraphs, "The lab" and "Production". It shows one PC, one switch and host firewalls beside separate networks, a firewall appliance and real hosts;
  - the table, with columns Part, In the lab, For production, Why it was safe for a PoC, and Page. Include every row in the spec's list, and any other row in pages 01 to 09 that a rebuilder would need. Merge repeats into one row;
  - each "Why it was safe" cell starts with **Same rule:** or **Named gap:**, as the spec defines them;
  - a short section, "What carries over unchanged".
  Don't name a hardware vendor. Write "a hardware security module".
- [ ] **Step 2: Verify.**
  - `python docs/as-built/check_pages.py docs/as-built/11-lab-vs-production.md`. Expected: exit 0.
  - In Git Bash: `for n in firewalld "Nexus Pro" AlmaLinux RHEL "#33" "#109" "#158" "Hyper-V" PKI; do grep -cF "$n" docs/as-built/11-lab-vs-production.md; done`. Expected: each 1 or more.
  - `grep -cE '^\|.*\*\*(Same rule|Named gap):\*\*' docs/as-built/11-lab-vs-production.md` equals the number of table body rows.
- [ ] **Step 3: Commit** `docs(as-built): where the lab stands in for production (#193)`.

**Acceptance:** AC3 holds.

### Task 6: Page 12, design docs reconciled (implementer, sonnet)

**Files:**
- Create: `docs/as-built/12-design-docs-reconciled.md`.

Read first: the spec's page 12 outline; each of docs 01-17 (headings, then the parts that matter); `cross-enclave-architecture.md`'s change log and "Phase 1 as built"; `docs/as-built/README.md`.

**Interfaces:**
- Produces: one `### NN <plain name>` heading per doc, using exactly these plain names, so Task 7 can link the anchors:

| Doc | Plain name | Anchor |
|---|---|---|
| 01 | Context, scope and assumptions | `#01-context-scope-and-assumptions` |
| 02 | Architecture overview | `#02-architecture-overview` |
| 03 | Content pipelines | `#03-content-pipelines` |
| 04 | Vetting and evidence | `#04-vetting-and-evidence` |
| 05 | Approval policy and findings | `#05-approval-policy-and-findings` |
| 06 | Transfer to the targets | `#06-transfer-to-the-targets` |
| 07 | Operations inside the targets | `#07-operations-inside-the-targets` |
| 08 | Release engineering for target systems | `#08-release-engineering-for-target-systems` |
| 09 | Signing and key management | `#09-signing-and-key-management` |
| 10 | Continuous monitoring | `#10-continuous-monitoring` |
| 11 | Security control mapping | `#11-security-control-mapping` |
| 12 | Options: good, better, best | `#12-options-good-better-best` |
| 13 | Network automation | `#13-network-automation` |
| 14 | Risks and open questions | `#14-risks-and-open-questions` |
| 15 | Glossary | `#15-glossary` |
| 16 | Implementation roadmap | `#16-implementation-roadmap` |
| 17 | Level 0 and Level 1 features | `#17-level-0-and-level-1-features` |

- [ ] **Step 1: Write the page.** H1 "Design docs 01-17, reconciled". Then: what the four statuses mean (the spec's definitions), the Mermaid diagram (docs grouped by main status), the summary table (Doc, Plain name, Main status, Section), and the 17 sections.
  - Each section has two to five bullets: what was built, what changed and why, what is for later. Each claim links its evidence: an as-built page, a change-log entry in `cross-enclave-architecture.md`, or an issue.
  - Describe each doc neutrally. Don't carry over terms from the docs' first audience, such as their names for review bodies, sides or frameworks. Link targets keep the real file names.
  - Page 10 replaces the shape of docs 16 and 17 for a new team. Say so in their sections.
- [ ] **Step 2: Verify.**
  - `python docs/as-built/check_pages.py docs/as-built/12-design-docs-reconciled.md`. Expected: exit 0.
  - `python docs/rebuild/check_guide.py --links-only docs/as-built/12-design-docs-reconciled.md` once Task 3 has landed. Expected: exit 0.
  - `python -c "import sys; sys.path.insert(0,'docs/rebuild'); import check_guide as c; s=c.heading_slugs(open('docs/as-built/12-design-docs-reconciled.md',encoding='utf-8').read()); print(sum(1 for k in s if k[:2].isdigit()))"`. Expected: `17`.
- [ ] **Step 3: Commit** `docs(as-built): design docs 01-17 reconciled (#193)`.

**Acceptance:** each doc has a status, a section and evidence links. The reviewer checks five statuses at random against the change log.

### Task 7: Status notes on docs 01-17 (implementer, haiku)

Mechanical, with a complete spec, so Haiku.

**Files:**
- Modify: the 17 root docs, `01-context-scope-assumptions.md` to `17-features-level0-and-1.md`.

**Interfaces:**
- Consumes: Task 6's anchors and each doc's main status from its summary table.

- [ ] **Step 1:** In each doc, insert one blank line and the note right after the H1 line, leaving the rest of the file unchanged:
  `> **Status (December 2026):** <main status, then the biggest change in a few words>. See [what was built](docs/as-built/12-design-docs-reconciled.md#<anchor>).`
  Keep it to two sentences, each 30 words or fewer. Take the words from page 12's section for that doc.
- [ ] **Step 2: Verify.**
  - `python docs/rebuild/check_guide.py --links-only 0*.md 1*.md`. Expected: exit 0.
  - `git diff --stat` shows 17 files, each with 2 lines added and none removed.
  - In Git Bash: `for f in 0*.md 1*.md; do sed -n 3p "$f" | grep -c '^> \*\*Status (December 2026):\*\*'; done`. Expected: seventeen `1`s.
- [ ] **Step 3: Commit** `docs: status notes on design docs 01-17 (#193)`.

**Acceptance:** AC4 holds, apart from the index pages in Task 12.

### Tasks 8, 9 and 10: The stage pages (implementer, sonnet; one task each)

Three tasks with the same shape. Each writes four stage pages from the spec's stage table:
- **Task 8:** `01-bare-pc.md`, `02-provisioning-vm.md`, `03-acquire-host.md`, `04-vetting-gitlab.md`.
- **Task 9:** `05-dmz-gitlab.md`, `06-store-and-first-drop.md`, `07-openshift-and-vetting.md`, `08-target-a-and-media.md`.
- **Task 10:** `09-firewall-and-end-to-end.md`, `10-promote-bundle-import.md`, `11-pilots-and-gate-1.md`, `12-record-and-compare.md`.

Read first:
- the spec's guide section;
- the `lab/README.md` steps the pages cover, and every playbook and script those steps call;
- the as-built pages the stages match;
- page 10, for which wins each stage builds.
 For times, read the vault's `architecture-software-supply-chain/implementation-notes.md`, and never put a vault path in a page.

**Interfaces:**
- Consumes: `check_guide.py` (Task 3), and page 10's win names.
- Produces: pages named exactly as in the spec's stage table. Task 11 links them. Each page's first line is `# Stage N: <stage name from the table>`.

- [ ] **Step 1: Write each page** with the six headings, in order.
  - **What this stage builds:** the hosts and services, the wins it serves, and a time if the notes give one, else "not measured".
  - **Before you start:** the stage before, the shell each step needs (Windows PowerShell, Git Bash or the PXE VM), and any account or file the step needs.
  - **Steps:** a numbered list. Each item links one step, as `[step N](../../lab/README.md#<anchor>)`, says where it runs, and says why it is there. Add what the README assumes, then check it against the file it calls. For example, read `New-SupplyChainVm.ps1` before writing about `-ApplyRunMemory`.
  - **What you should see:** the step's own check playbook and the result `lab/README.md` gives, such as `failed=0` or "a second run reports `changed=0`".
  - **Compare with the lab as built:** one line saying what this stage's snapshot will show, then `<!-- snapshot-pending -->` on its own line. Task 12 fills it.
  - **If it goes wrong:** the stage's traps, from `lab/README.md` and the as-built pages. Link [quiet windows](../as-built/05-lab-and-operations.md#quiet-windows) wherever a step must avoid them.
- [ ] **Step 2: Stage-specific content.**
  - **Stage 1** (Task 8) has no step links. It lists what the README assumes, each checked against a file:
    - Windows 11 Pro with Hyper-V, and the user in Hyper-V Administrators;
    - Git for Windows, for Git Bash, `tar` and `ssh`, plus Windows PowerShell 5.1 and Python;
    - both repos cloned side by side, under `C:\Users\<user>\...`, with bootc-airgap at or after the commit pinned in `lab/fetch-roles.sh`;
    - RAM and disk from the `lab/README.md` host table (34 GB of RAM at run size);
    - internet access, and the Red Hat pull secret that `acquire_pull_secret.yml` reads;
    - access to both repos, as in spec open question 1.
  - **Stage 2** (Task 8) says that [step 1](../../lab/README.md#1-provisioning-vm-windows-then-the-vm) runs bootc-airgap's own steps 1-3, on a line that names bootc-airgap.
  - **Stage 6** (Task 9) covers the telemetry section and "Running the checks together". Link their anchors, and say plainly that the telemetry proxy is a home-lab-only exception that production must not copy.
  - **Stage 12** (Task 10) links "Power down and bring up" and "Teardown" now. Steps 30 and 31 don't exist on this branch yet, so leave them to Task 12. Put the pending marker in its Steps section too.
- [ ] **Step 3: Verify** the task's four pages:
  `python docs/rebuild/check_guide.py --allow-pending --sibling ../architecture-bootc-airgap docs/rebuild/<page1> docs/rebuild/<page2> docs/rebuild/<page3> docs/rebuild/<page4>`. Expected: exit 0, no output.
  Then `grep -c 'lab/README.md#' docs/rebuild/<page>` for each page except stage 1. Expected: 1 or more.
- [ ] **Step 4: Commit** `docs(rebuild): stages 1 to 4 (#193)`, `stages 5 to 8` or `stages 9 to 12`.

**Acceptance:** the four pages pass the checker with `--allow-pending`. Every step in the task's range is linked once or more.

### Task 11: The start page (implementer, sonnet)

**Files:**
- Create: `docs/rebuild/README.md`.

**Interfaces:**
- Consumes: the 12 stage pages and their times.

- [ ] **Step 1: Write the page** to the spec's README outline. H1 "Rebuild the supply-chain lab". Sections:
  - **What this guide is:** it orders `lab/README.md` and explains it; it doesn't replace it.
  - **What you need:** the list from stage 1, in short, linking stage 1 for detail.
  - **The order:** a Mermaid diagram of the 12 stages, grouped by zone. The zones are Windows and the PXE VM, the DMZ, the vetting enclave, target A, and all zones. Then a table with Stage, Page, Steps and Time.
  - **How long:** the sum of known times, and why quiet windows and the first download stretch it to days.
  - **How to check your build:** one line, then `<!-- snapshot-pending -->`. Task 12 fills it.
  - **Real hardware:** a link to [page 11](../as-built/11-lab-vs-production.md).
  - **How this guide is checked:** `check_guide.py` and the cold read in `proof/`, in two lines.
- [ ] **Step 2: Verify** the whole guide:
  `python docs/rebuild/check_guide.py --allow-pending --sibling ../architecture-bootc-airgap`. Expected: exit 0, no output. This run includes coverage, so every step from 1 to 29 is linked.
- [ ] **Step 3: Commit** `docs(rebuild): the start page (#193)`.

**Acceptance:** the default run passes with `--allow-pending`.

### Task 12: Merge S1 and S2, wire in the snapshots (controller, then implementer, sonnet) — GATED

**Gate:** #186 and #187 have both merged. Check with `gh issue view 186 --json state -q .state` and the same for 187. Both should print `CLOSED`, and `git log origin/main --oneline -20` should show both squash commits. Until then, stop here.

**Files:**
- Modify: the 12 stage pages, `docs/rebuild/README.md`, `docs/as-built/README.md`, `docs/as-built/05-lab-and-operations.md`, `lab/README.md`, `cross-enclave-architecture.md`.

- [ ] **Step 1 (controller): Merge.** `git fetch origin && git merge origin/main`. Expected: no conflict, because this branch hasn't touched the shared files. If one appears, keep both sides.
- [ ] **Step 2 (controller): Read the facts.** Record three things in the ledger. They are the snapshot folder names from `snapshots/README.md`, the step 30 and 31 headings in `lab/README.md`, and the "expected differences" in S2's snapshot README. Hand these to the implementer.
- [ ] **Step 3: Compare sections.** In each stage page, replace the pending line with a short list. Each item gives what to compare, the snapshot file or folder as a backticked path, and how to compare it. Use real paths only. A guide:
  - stages 2 and 3: the PXE VM's and acquire01's `hosts/<host>/` and `versions/bootc.json` in S2's folder;
  - stages 4 and 5: each GitLab's `<host>/<project>/` in S1's folder, and its `gitlab.rb` and runner configs in S2's;
  - stage 6: `nexus/vet-store01/` in S2's folder;
  - stages 7 to 11: the matching S1 projects (`bundles`, `manifests`, `release` where present), S2's `versions/compare.txt`, and `nexus/tgta-import01/`;
  - stage 12: S2's `proof/SUMMARY.md`.
- [ ] **Step 4: Stage 12.** Add links to steps 30 and 31. Explain how to capture your own build with S2's `as_built.yml`, then run `diff -r -x measured` against S2's folder. List the expected differences from S2's README.
- [ ] **Step 5: The start page.** Replace its pending line with the compare table: Component, Snapshot path, How to compare. Fill "what you need" with the measured RAM and disk from S2's `hyperv/vms.json` and `measured/hyperv.json`.
- [ ] **Step 6: Shared files,** as the spec's "Changes to existing files" lists them:
  - `docs/as-built/README.md`: pages 10, 11 and 12 in "How to read the rest", and the last line points to `docs/rebuild/README.md`;
  - `cross-enclave-architecture.md`: the "How to rebuild it" pointer, the page 12 link in the reconciliation note, rows for 10 to 12 in "Phase 1 as built", and a change-log line dated the day of the merge;
  - page 05: the guide and `check_guide.py` in "Where the code is";
  - `lab/README.md`: one line under the H1 pointing to `docs/rebuild/README.md`.
- [ ] **Step 7: Verify.**
  - `python docs/rebuild/check_guide.py --sibling ../architecture-bootc-airgap`. Expected: exit 0, with **no** `--allow-pending`. Coverage now includes steps 30 and 31.
  - `python docs/as-built/check_pages.py`. Expected: exit 0.
  - `python -m unittest docs/as-built/test_check_pages.py docs/rebuild/test_check_guide.py`. Expected: `OK`. `test_real_lab_readme_steps_are_contiguous` now sees 31 steps.
  - `python docs/rebuild/check_guide.py --links-only 0*.md 1*.md cross-enclave-architecture.md lab/README.md`. Expected: exit 0. Fix any break this story caused. Record any older break in the ledger and fix it if it is one line.
  - `grep -rn 'snapshot-pending' docs/rebuild`. Expected: nothing.
- [ ] **Step 8: Commit** `docs(rebuild): wire in the S1 and S2 snapshots (#193)`.

**Acceptance:** AC2, AC5's comparison part and AC6 hold.

### Task 13: Cold-reader walk (fresh subagent, sonnet)

**Files:**
- Create: `docs/rebuild/proof/cold-read.md`.

The controller dispatches a **new** agent with `model: sonnet`, not a fork. It sends this brief and nothing else: no spec, no plan, no summary of the design.

> You are an engineer on another team. You want to rebuild a lab from a bare Windows PC, and all you have is the repository at `C:/Users/joe/Documents/claude-code/asc-193-pc-f1-s3-rebuild-guide`. Start at `docs/rebuild/README.md` and walk every stage in order.
>
> Rules: read any file in the repository that the guide names or links. Don't read `docs/superpowers/` or anything outside the repository, except the sibling repository `../architecture-bootc-airgap` when the guide names it. Run no command that changes anything, and log in to nothing. You are judging whether the guide can be followed, not running it.
>
> For each numbered item in each stage's Steps, record:
> 1. Can it be followed? yes, partly or no.
> 2. Is a prerequisite missing? Name it.
> 3. Does each command match the file it calls? Open the script or playbook. Check the parameters, the path and the host it runs on.
> 4. For each problem, a severity: blocker (you would be stuck), confusing (you could guess) or nit.
>
> Write `docs/rebuild/proof/cold-read.md`. Start with the date, the commit you read (`git rev-parse --short HEAD`) and counts by severity. Then one table per stage, with columns Item, Followable, Missing, Command check, Finding. Then a numbered list of findings, F1, F2 and so on, each with its severity, the page and item, and what would fix it. Write plainly, with every sentence 30 words or fewer. Don't commit. Report the counts and the path.

- [ ] **Step 1:** Dispatch as above.
- [ ] **Step 2: Check the output** with `python docs/rebuild/check_guide.py docs/rebuild/proof/cold-read.md`. Expected: exit 0. Fix only the writing if it fails.
- [ ] **Step 3: Commit** (controller) `docs(rebuild): cold-reader walk of the guide (#193)`.

### Task 14: Fix the findings (implementer, sonnet)

**Files:**
- Modify: the guide pages the findings name. `lab/README.md` only for a wrong command or fact in it, as a doc fix.

- [ ] **Step 1:** Fix each finding. For a lab code bug, don't fix it. The controller files an issue instead.
- [ ] **Step 2:** In `cold-read.md`, add a "Resolution" line to each finding: "fixed in <page>", or "closed: <reason>", or "issue #<n>".
- [ ] **Step 3: Verify.** `python docs/rebuild/check_guide.py --sibling ../architecture-bootc-airgap` and `python docs/as-built/check_pages.py`. Expected: both exit 0.
- [ ] **Step 4: Second read** (controller). If any blocker was fixed, dispatch a new reader with Task 13's brief, limited to the changed stages. It appends a "Second read" section to `cold-read.md`. Repeat Task 14 for anything it finds.
- [ ] **Step 5: Commit** `docs(rebuild): fix the cold-read findings (#193)`.

**Acceptance:** AC5 holds in full.

### Task 15: Record and finish (controller)

- [ ] **Step 1: Notes.** Add a PC-F1-S3 section to the vault's [implementation-notes](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): the pages, the checker, the cold-read counts, the fixes and any issue filed.
- [ ] **Step 2: Screenshots** (AC9). Push the branch first, so GitHub can render it.
  - Page 10 rendered on GitHub, with the eight-wins diagram, from a browser signed in to GitHub. Optionally, the guide's stage diagram.
  - If no signed-in browser is available, save the text output of `python docs/rebuild/check_guide.py` and the cold read's counts instead.
  - Check each image for tokens and the Windows user name. Save under the vault's `screenshots/PC-F1-S3/` and add a PC-F1-S3 heading in [Screenshots](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/Screenshots.md).
- [ ] **Step 3: Phase 2 issue.** File the full-rebuild proof as a Phase 2 candidate, with `gh issue create --body-file`. Link it from the spec's "Out of scope".
- [ ] **Step 4: Sync** (AC10). `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 5: Final review.** Dispatch an Opus whole-branch review (`model: opus`, because it's the final whole-branch review). Act on its findings, then re-run every check in Task 12 Step 7.
- [ ] **Step 6: PR.** Write the body to a file. Run `gh pr create --base main --title "docs: rebuild guide and design docs reconciled (#193)" --body-file <file>`. The body has `Closes #193`, the page list, the checker result, the cold-read counts, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 7: Merge** if the Phase 1 goal still covers PC-F1; otherwise ask Joe. Squash, then sync to the vault again. Move the story's Kanban card and update the handoff note.

## Self-review

- **Spec coverage:**
  - Pages 10, 11 and 12 are Tasks 4, 5 and 6. Status notes are Task 7. The guide is Tasks 8 to 11.
  - Checker rules 1 to 10 are Tasks 2 and 3.
  - Proof layer 1 is Tasks 3, 11 and 12. Layer 2 is Tasks 13 and 14. Layer 3 is Task 12.
  - Shared files are Task 12, and the record is Task 15.
- **Names:** `check_text`, `check_links`, `check_coverage`, `heading_slugs`, `lab_steps` and `PENDING` match across Tasks 2, 3, 6 and 12. Page names match the spec's stage table.
- **Review Focus:** each of its seven lines has a named test in Task 1, 2 or 3.
- **Proportion:** the plan gives signatures, tests and rules. The checker bodies and the page text are the implementers'.
