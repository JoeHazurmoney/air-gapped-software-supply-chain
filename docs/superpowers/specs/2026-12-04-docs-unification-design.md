---
type: Spec
description: "Design for one documentation set: a numbered docs tree, the vault plan folder kept in the repo, new runbooks, a glossary, and a checker for the writing rules."
story: docs-unification
issue: 227
status: draft
created: 2026-12-04
---
# One documentation set for the proof of concept

Issue [#227](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/227). Branch `227-docs-one-unified-documentation-set-for-the-proof-of-concept`, from main `86bf7a9`.

## Why

Phase 1 is done. Its documents grew story by story, in two places: this repo and the Obsidian vault. They repeat each other. Some are out of date. Some disagree.

Teammates will read these documents next. Several of them have never used the tools. They need one set that explains the purpose, the design, what was built, and how to run it.

## Goals

1. One documentation set under `docs/`, in a clear reading order.
2. Only `README.md` and `LICENSE` remain as documents at the top of the repo.
3. Everything in the vault's `plan/` folder is kept in the repo, except the Kanban board.
4. Eighteen new runbooks, beside the six that exist. That makes 24.
5. One acronyms and glossary page that explains each tool.
6. The best Mermaid diagrams carry into the final pages.
7. The text reads at an 8th-grade level. No sentence is over 20 words.
8. Every fact in the new pages is checked against what was built.

## Non-goals

- No change to lab code, lab hosts, the catalog data or the deck's content.
- No rewrite of specs, plans, vault notes or other history. They are kept word for word.
- No rewrite of the READMEs that sit beside code in `lab/` and `catalog/`. The lab GitLabs ship those files.
- No recut of the public snapshot repo. That follows this work.
- No change to `snapshots/`. It is a record.

## Anti-goals

- A new page that states something the lab never proved, as if it were proven.
- A diagram lost because its source page was merged away.
- A fact lost because two pages were merged and only one was read.
- A page that talks down to the reader.

## What exists today

| Place | What | Size |
|---|---|---|
| Repo root | 17 numbered design docs and `cross-enclave-architecture.md` | About 52,000 words |
| `docs/as-built/` | 12 stage pages and an overview | 13 pages |
| `docs/rebuild/` | The rebuild guide and its cold-read proof | 14 pages |
| `docs/runbooks/` | 6 runbooks | 6 pages |
| `docs/` loose | Two pages on drops, one on trust gates, one firewall policy, one backlog | 5 pages |
| `docs/superpowers/` | 48 specs and 49 plans | 97 files |
| `archive/` | The first Word document and two figures | 3 files |
| `lab/`, `catalog/` | READMEs beside the code | About 60,000 words |
| Vault `plan/` | Phased plan, 12 feature notes, trade study, session plans, a spike, prep notes, an index note, a copy of the one-shot backlog | 23 files not yet in the repo, without the Kanban board |
| Vault project folder | Four how-to notes and the implementation notes | 5 files |

About 90 Mermaid blocks exist in the repo. The vault's plan folder holds 18 more, outside the synced specs and plans.

## Approaches

Three ways were weighed. Joe picked A on 2026-12-04.

- **A. Merge and rewrite (chosen).** One numbered tree. Each new page is rewritten from every source on its topic. Replaced sources move to history. It is the most work. It is the only one that removes repetition and stale text.
- **B. Index on top.** Keep today's folders. Add a front page, a glossary and a style pass. It is cheap. The overlap and the contradictions stay.
- **C. Write fresh.** New pages from scratch. The voice would be clean. Proven facts and diagrams would likely be lost.

## The new layout

```mermaid
flowchart TB
  R["README.md<br/>the only top-level document"] --> F["docs/README.md<br/>front page, reading paths by role"]
  F --> O["01-overview<br/>purpose, the whole path, small wins"]
  F --> T["02-design<br/>the production design"]
  F --> A["03-as-built<br/>what the lab proved, stage by stage"]
  F --> RB["04-runbooks<br/>how to do each job"]
  F --> RE["05-rebuild<br/>build the lab from a bare PC"]
  F --> RF["06-reference<br/>glossary, tools, codes, policy"]
  F --> RM["07-roadmap<br/>phases, backlog, open questions"]
  F --> H["superpowers<br/>specs, plans, plan folder, history"]
  T -. "each part says what was built" .-> A
  A -. "each stage links its runbooks" .-> RB
  RB -. "terms and codes" .-> RF
```

```
README.md
LICENSE
docs/
  README.md
  check_docs.py, test_check_docs.py
  01-overview/
  02-design/
  03-as-built/
  04-runbooks/
  05-rebuild/
  06-reference/
  07-roadmap/
  presentation/                 unchanged
  superpowers/
    specs/, plans/              unchanged
    plan/                       the vault's plan folder, word for word
    history/                    replaced pages, word for word
    diagram-inventory.md        where each diagram went
```

`lab/`, `catalog/`, `snapshots/`, `.github/` and `.superpowers/` stay where they are. They are code and records.

### How the content flows

```mermaid
flowchart LR
  subgraph S["Sources"]
    N["17 numbered docs<br/>cross-enclave-architecture.md"]
    AB["as-built pages"]
    L["loose docs pages"]
    V["vault how-to notes"]
    C["READMEs beside code"]
    I["implementation notes"]
  end
  N --> TD["02-design"]
  AB --> A3["03-as-built"]
  L --> A3
  L --> RF["06-reference"]
  V --> RB["04-runbooks"]
  C -. "read, not moved" .-> RB
  C -. "read, not moved" .-> RF
  I -. "read, not moved" .-> RB
  N --> H["superpowers/history"]
  L --> H
```

## The pages

Page names below are the plan's starting point. The builder may split or join pages when a topic calls for it. The section list may not change.

### `docs/README.md`
The front page. It says what the project is in five lines. It shows the whole-path diagram. It gives a reading path for each kind of reader: new teammate, operator, approver, target owner, reviewer of the design, and someone rebuilding the lab.

### `01-overview/`
| Page | From |
|---|---|
| `01-purpose.md`: the problem, the goal, what a proof of concept is for | Doc 01, as-built README, vault phased plan "Goal" |
| `02-the-whole-path.md`: the path of a file from the internet to a target, and how it earns trust | As-built README, `trust-gates-and-evidence.md` |
| `03-small-wins.md`: the eight small wins | As-built page 10 |
| `04-what-phase-1-proved.md`: Gate 1, the GitLab 19.6.2 run, what is still open | As-built 09, phased plan change log, handoff |

### `02-design/`
This is the production design. It is distilled from the 17 numbered docs and `cross-enclave-architecture.md`. Each page ends with a short "What the lab built" note that links to `03-as-built/`. As-built page 12 already says what was built, changed or deferred for each doc. Its findings fold into those notes.

| Page | From |
|---|---|
| `01-scope-and-assumptions.md` | Doc 01 |
| `02-architecture.md` | Doc 02, cross-enclave architecture |
| `03-content-pipelines.md` | Doc 03, `drops-and-all-or-nothing.md`, `drops-downstream.md` |
| `04-vetting-and-evidence.md` | Doc 04 |
| `05-approval-and-findings.md` | Doc 05 |
| `06-transfer-and-import.md` | Docs 06 and 07 |
| `07-release-engineering.md` | Doc 08 |
| `08-signing-and-keys.md` | Doc 09 |
| `09-monitoring.md` | Doc 10 |
| `10-control-mapping-example.md` | Doc 11 |
| `11-options.md`: good, better, best | Doc 12 |
| `12-network-automation.md` | Doc 13 |

**The control mapping page.** It keeps the NIST SP 800-53 Rev 5 control IDs. It is framed as an example of mapping the design to one popular compliance framework. Each row is checked. Each row says whether its evidence exists today, comes in Phase 2 or 3, or is not planned. Notes about one customer's baselines are removed.

### `03-as-built/`
The 12 as-built pages move here with `git mv` and are then edited in place. Pages 01 to 09 keep their stage numbers. Page 10 moves to the overview. Page 11 (lab versus production) stays. Page 12's content folds into the target design, and its original goes to history. The two drops pages and the trust-gates page fold into the matching stages and into the overview.

### `04-runbooks/`
Each runbook uses one shape: when to use it, before you start, numbered steps, check it worked, if something goes wrong. Each says at the top whether it is **lab only** or **carries to production**.

Existing, moved and restyled: Gate 1 trace, load OpenShift content, patch a dnf host, pull an approved image, upgrade an image-mode host, work Renovate merge requests.

New:

| # | Runbook | Scope | Main sources |
|---|---|---|---|
| 1 | Start up and shut down the lab | Lab only | Vault note |
| 2 | Reach the GitLabs and Nexus from Windows | Lab only | Two vault notes, merged |
| 3 | Back up the lab secrets | Lab only | Vault note |
| 4 | Find the provisioning VM and run Ansible on it | Lab only | Handoff note, `lab/README.md` |
| 5 | Add a product to the catalog | Production | `catalog/ADDING.md` |
| 6 | Move a product to a new version | Production | `catalog/CHANGING.md` |
| 7 | Review an import and handle an intake reject | Production | `lab/seed/intake/README.md` |
| 8 | Read a vetting verdict and act on it | Production | `lab/seed/vetting/README.md`, trust-gates page |
| 9 | Approve and promote content, with exceptions | Production | Vetting README, as-built 07 |
| 10 | Review the manifest bot's merge request and lock a target | Production | `lab/seed/release/README.md` |
| 11 | Build a bundle and write it to media | Production | Release README, as-built 08 |
| 12 | Import a bundle at a target, and recover a failed import | Production | `lab/import-station/README.md` |
| 13 | Follow one release end to end: GitLab 19.6.2 | Production | Implementation notes, the deck, images in `docs/presentation/img/` |
| 14 | Plan work around the quiet windows | Mostly lab | As-built 05 |
| 15 | Rotate tokens and certificates | Production | Scattered |
| 16 | Free disk space in the stores | Production | Scattered |
| 17 | Snapshot the lab and restore from it | Lab only | Close-out specs, `snapshots/README.md` |
| 18 | Look up a code: what it means and what to do | Production | Intake, vetting, release and import READMEs |

Notes on the list:

- **Runbooks 5 and 6** are short. They give the path and the decisions, then link to the full steps in `catalog/`. The steps are not copied, so they can't drift.
- **Runbook 14** says which windows are lab only. The two hourly windows exist because the lab hosts are small. The nightly window is different. It keeps two jobs from changing the Nexus store at once, and production needs a real lock for that (issue #158).
- **Runbooks 15, 16 and 17** may find that no tested steps exist. A runbook then says so in a clearly marked "Not yet proven" block. It never invents steps.
- **Runbook 18** lives in `06-reference/` as the codes page, and the runbook folder links to it. So `04-runbooks/` holds 23 runbooks.
- **"Production" means the job carries over.** The steps still use the lab's hosts and addresses, because that is what was proven. Each such runbook has an "In the lab" line that says so and links to `lab-hosts.md`. The builder takes the scope from the table above.

### `05-rebuild/`
The rebuild guide moves here and gets the style pass. Only prose changes. Commands, code blocks, step numbers and step order stay as they are. So the cold-read proof still stands, and no new cold read is run. `check_guide.py` moves with the guide and must still pass.

### `06-reference/`
| Page | From |
|---|---|
| `glossary.md`: acronyms, terms and tools | Doc 15, every page |
| `codes.md`: every code and what to do | Four READMEs beside code |
| `firewall-policy.md` | `docs/policy/dmz-to-vetting-firewall.md` |
| `lab-hosts.md`: hosts, addresses, projects, what runs where | Handoff, as-built 05, `lab/README.md` |
| `where-the-code-is.md`: a map of `lab/` and `catalog/`, with a link to each README | The READMEs |

`firewall-policy.md` is tied to `lab/inventory/group_vars/all.yml` by a unit test. The move updates the test and the comment.

**The glossary** is one page in three parts.

1. **Acronyms:** a table of short form, long form, and one line of meaning.
2. **Tools:** one entry per tool. Each says what the tool is, what it does in general, and what it does here. This covers GitLab, GitLab Runner, Nexus, Renovate, the manifest bot, oc-mirror, Squid, Caddy, cosign, GPG, Syft, Grype, Trivy, ClamAV, bootc, dnf, Podman, Ansible, PXE, Hyper-V, Mermaid, and any other tool the pages name.
3. **Project terms:** words this project gives a special meaning. Examples are drop, crossing, enclave, quarantine, verdict, not-checkable, promote, bundle, lock, pilot, gate and quiet window.

The reader is moderately technical. The glossary does not define common words such as "server", "repository" or "container". Each page links a term to the glossary the first time it uses it.

### `07-roadmap/`
| Page | From |
|---|---|
| `01-phases-and-gates.md` | Vault phased plan, doc 16 |
| `02-phase-1-one-shot.md` | `docs/backlog/phase-1-one-shot.md`, moved |
| `03-phase-2-and-3.md` | Vault feature notes for Phases 2 and 3, doc 17 |
| `04-risks-and-open-questions.md` | Doc 14, handoff open questions, as-built "limits" sections |
| `05-renovate-trade-study.md` | Vault trade study, restyled for the set |

## Keeping the history

Nothing is deleted. Each source lands in one of three places.

| Source | Where it goes | How |
|---|---|---|
| 17 numbered docs, `cross-enclave-architecture.md` | `docs/superpowers/history/first-design/` | `git mv`, word for word |
| `archive/` | `docs/superpowers/history/archive/` | `git mv` |
| Loose `docs/` pages, as-built page 12 | `docs/superpowers/history/phase-1-pages/` | `git mv`, word for word |
| Vault `plan/` (not Kanban, not the 97 files already synced) | `docs/superpowers/plan/`, same subfolders | Copy, word for word, with each note's front matter |
| As-built, rebuild and runbook pages | Their new folders | `git mv`, then edited in place. Git keeps the old text. |

`docs/superpowers/history/README.md` and `docs/superpowers/plan/README.md` each say what the folder is. They say the pages are records and are not kept current. They say that vault links (`[[...]]`) do not open on GitHub. The plan README also notes two special files. `phase-1-one-shot.md` is the vault's copy of the backlog, and the kept-current page is in `07-roadmap/`. `Implementation plans.md` is the vault's index as it stood on the copy date.

Each history page that has a newer page gets one line at its top that points to it. Nothing else in it changes.

**Vault copies are checked before commit.** The repo's secret scan (`lab/tools/secret_scan/`) runs on them. The vault itself is not changed.

**Untracked files at the repo root** stay as they are: two Word files, a slide file, a backlog file and a script named `x`. Git already ignores all but `x`.

## Diagrams

The first task builds `docs/superpowers/diagram-inventory.md`. It lists every Mermaid block in the sources: file, heading, and what it shows.

Rules:

- Every new design and as-built page has at least one diagram.
- Every runbook with more than one actor or system has a flow diagram.
- When two diagrams show the same thing, the clearer one is kept. The inventory records the choice.
- At the end, every row in the inventory has a fate: the page that uses it, "replaced by" another row, or "history only" with a reason.
- A diagram is corrected when the lab differs from it. It is not copied as is.
- Diagrams keep the look of the as-built pages: the same direction, node shapes and wording style.

## Writing rules

- 8th-grade reading level. No sentence over 20 words. This holds for every page in the set, moved or new. The moved as-built, rebuild and runbook pages were written to a 30-word limit, so each needs a full pass.
- Say why, where the page would otherwise only say what.
- Each page stands on its own. It links to the glossary instead of redefining terms.
- Use "Joe" or "Joe Azurmoni" for the owner. Write Windows paths as `C:\Users\<user>\...`.
- Say "users" or "customers". The control mapping page may name its framework.
- Lists, tables, code blocks and headings are exempt from the sentence limit.

History pages and the READMEs beside code are exempt from every rule in this section.

## Accuracy

When sources disagree, the builder trusts them in this order:

1. The code in `lab/` and `catalog/`, and the records in `snapshots/`.
2. The as-built pages.
3. The implementation notes and the phased plan's change log.
4. The specs and plans.
5. The 17 numbered docs.

Each rewriting task reports the disagreements it found and how it settled each one. The orchestrator collects them in the story's ledger. A disagreement that the order above can't settle goes to Joe.

Version numbers, host names, addresses, times and counts are copied from the source, never from memory.

## The checker

`docs/check_docs.py` is new. It uses the standard library only. It checks every Markdown page under `docs/`, except `superpowers/` and `presentation/`. Those two folders are records and a build tool, so no rule here applies to them.

- No sentence over 20 words, outside exempt blocks.
- Every relative link and anchor resolves.
- Every page under `02-design/` and `03-as-built/` has a Mermaid block.
- Every runbook has the five required headings and a scope line.
- Every acronym a page uses is in the glossary. A short allow-list covers common ones such as URL.
- No vault link syntax and no personal Windows path.

The checkers that exist today move with their pages: `check_pages.py` and `check_guide.py`. Their other rules stay in place. The 30-word limit in `check_pages.py` drops to 20. The workflow `.github/workflows/as-built.yml` is updated to the new paths, and it also runs `check_docs.py`.

Reading level is checked two ways. The checker counts words per sentence. The final review reads for plain words.

## Things that point at the old paths

The plan must find and fix every one of these.

- `README.md` at the root. It is rewritten as a short front door.
- `.github/workflows/as-built.yml`.
- `docs/as-built/check_pages.py`, `docs/rebuild/check_guide.py` and their tests.
- `docs/superpowers/sync_to_vault.py`. Its two folders do not move, so only its tests are re-run.
- `lab/inventory/group_vars/all.yml` and `lab/playbooks/files/tests/test_gate1_runbook.py`.
- Links from the READMEs in `lab/` and `catalog/` into `docs/`. Only the link targets change.

Links inside `snapshots/`, specs, plans and history are left as they are.

Unit tests that live in `lab/` run on the provisioning VM, as the handoff note describes. The quiet windows do not apply. This work changes nothing on vet-git01 or vet-store01.

## How the work runs

- **Orchestrator:** Fable. Joe asked for Fable for this run on 2026-12-04. It briefs each task, checks each result, keeps the ledger, and settles conflicts.
- **Implementers:** Sonnet subagents, one task each, through subagent-driven development.
- **Per-task review:** a Sonnet reviewer reads each result against its sources.
- **Final review:** Fable reads the whole set, start to finish, as each kind of reader.

The order:

1. Inventory the diagrams. Write the checker and its tests.
2. Move and preserve: every `git mv`, the vault copy, the path fixes. All existing tests pass.
3. Write the glossary's first full draft, so later pages can link to it.
4. Rewrite the sections. Target design, as-built, rebuild and roadmap can run side by side.
5. Write the runbooks. They can run side by side.
6. Write the overview, the front page and the root README last. They summarise the rest.
7. Finish the glossary and the codes page from what the pages use.
8. Close the diagram inventory. Run every checker. Do the final review.

It is one branch and one pull request that closes #227. Partial merges would leave broken links on main.

## Done means

- `git ls-files` shows only `README.md`, `LICENSE` and dot-files at the root, beside the folders.
- Every file in the vault's `plan/` folder, except `Kanban.md`, has a copy in the repo with the same text.
- `check_docs.py`, `check_pages.py`, `check_guide.py` and all their tests pass. The workflow is green.
- The moved lab tests pass on the provisioning VM.
- The diagram inventory has no row without a fate.
- All 24 runbooks exist: 23 in `04-runbooks/` and the codes page. Each "Not yet proven" block is listed in the pull request.
- The glossary has an entry for every tool and acronym the pages use.
- The final review found nothing open, or its open items are listed for Joe.

## After the merge

- The handoff note's rule about updating `cross-enclave-architecture.md` after each story changes. It will name the matching page in `02-design/`.
- The spec and plan sync to the vault with `sync_to_vault.py`.
- The public snapshot is recut by pull request, as the handoff note already plans.

## Left to the builder

- Final page names and splits inside each section.
- Which of two similar diagrams is clearer.
- The exact wording of each glossary entry.
- The checker's exempt-block rules and its allow-list.

## Calls made without asking

Joe can overrule any of these.

1. Kept `LICENSE` at the root. GitHub looks for it there.
2. As-built, rebuild and runbook pages are edited in place after the move. They get no second copy in history.
3. Vault notes are copied word for word, with their real names and paths. Scrubbing for the public copy is issue #217.
4. The four vault how-to notes stay in the vault as they are. The repo's runbooks become the kept-current copies.
5. The implementation notes are a source, and they are not copied into the repo. They sit outside the plan folder.
6. Runbook 13 uses only images already in the repo.
7. The trade study gets a restyled page in the roadmap, and its original is kept in `superpowers/plan/`.
8. One pull request for the whole run.
