# As-built design, first half: catalog through quarantine (PC-F1-S0)

- **Issue:** [#71](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/71). Branch `pc-f1-s0-as-built-design`.
- **Status:** approved by Joe (2026-11-25), with one change: the problems are phrased as hypotheticals.

## Intent

The proof of concept has built and proven the first half of the supply chain. But what it built is spread across many places:
- the target design, `cross-enclave-architecture.md` (about 8,700 words);
- eight dated specs in `docs/superpowers/specs/`;
- three decision docs in `docs/`;
- `lab/README.md` and `catalog/CHANGING.md`;
- about 36,000 words of implementation notes in Joe's private Obsidian vault.

Nobody outside the project can read that and come away knowing what exists. This work writes one readable as-built design of the done half. It brings the first part of PC-F1-S3 (rebuild guide and design docs) forward, while the details are fresh.

**Why it matters.** Pulling software by hand carries risks that this design removes. A manual pull could miss a package or forget a dependency. Malicious content could come in by accident, or be slipped in on purpose. An antivirus scan alone would catch little of that. Joe worries the full design looks too big to start. A clear picture of what already works, tied to the risks it removes, makes the case and feeds S3's later "starting from zero" path of small wins.

## Reader

An engineer on another team who will review this design or rebuild it (Joe, 2026-11-25). They know Linux, containers, GitLab CI and Ansible. They have never seen this project, its vault or its history. They read on GitHub.

## Goals

1. One place, `docs/as-built/`, that says what the done half is, why each part exists, how it's built, and what was proven live.
2. Each part is tied to the problem it fixes, in the reader's terms.
3. A reader can find the code and the check behind any claim in one click.
4. Pages are shaped so the second half (promote, bundle, crossing 2, target) adds pages without rewriting these.

## Non-goals

- **The second half.** Promote, bundle, crossing 2, the target and the pilots aren't built. They show only as a dashed "not built yet" box in the overview diagram.
- **The MVP and the small-wins path.** Those belong to PC-F1-S3 (Joe, 2026-11-25).
- **Docs 01-17.** They're reconciled in PC-F1-S3.
- **A rebuild guide.** `lab/README.md` stays the step-by-step guide. These pages link to it.
- **Rewriting the target design.** `cross-enclave-architecture.md` only gains a pointer.

## Anti-goals (it fails if…)

- **It claims more than is proven.** A page that describes an open PR's work as built would mislead a reviewer. Anything not on `main` and proven live is labelled "in flight", with its PR.
- **It copies the specs.** A second copy drifts. Pages summarise and link.
- **It reads like the implementation notes.** No session history, no dated play-by-play, no "Task 7 fix round 2". The reader wants the result.
- **It needs the vault.** The vault is private. Every fact a reader needs must be in the repo.
- **It reports the risks as events.** The problems are hypotheticals: what *could* go wrong with manual pulls. No page says or implies that any of them has happened, to anyone (Joe, 2026-11-25).

## Constraints

- **Joe's writing rules:** about an 8th-grade reading level, and every sentence 30 words or fewer. Plain, not robotic. Say why, not what the code already says. Never belittle the reader. Never mention government, military or anything like it; say "users" or "customers".
- **No secrets.** No tokens, passwords or keys, and no screenshot that shows one. Lab IP addresses and host names are fine; they're a private lab.
- **Diagrams in Mermaid**, as the repo already uses. GitHub renders them.
- **Truth is `main`.** Facts come from the code at `main` and the check playbooks, not from memory or the notes alone. Where the notes and the code disagree, the code wins, and the page says so if it matters.

## Approaches

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| **A** | A new doc set, `docs/as-built/`: an overview, then one page per stage | A second doc set to keep in step with the target design. Easy to read by stage, and the second half just adds pages. | **Chosen** (Joe, 2026-11-25) |
| B | Rewrite `cross-enclave-architecture.md` as built | One source of truth, but it's already 8,700 words. It would mix proven and unproven, and readers would lose where the design is going. | Rejected |
| C | One long file, `docs/as-built-design.md` | Easy to hand over, but 5,000-7,000 words is hard to read one stage at a time. | Rejected |

## The design

### Pages

```
docs/as-built/
  README.md                      overview: the problems, the path, the boundaries
  01-control-plane.md            catalog, sizing, the system manifest, GitLab in vetting
  02-dmz-acquire.md              dmz-git01, acquire01, one job per kind, the drop, change-only
  03-crossing-1-and-intake.md    the write-only intake, the intake job, quarantine
  04-vetting-recheck.md          the re-check of each loaded drop against the reviewed catalog
  05-lab-and-operations.md       hosts, lab stand-ins, power, health, secrets handling
  img/                           a few screenshots, at most two per page
```

**The overview (`README.md`), about 1,500 words.** After Joe's PR review (2026-11-25), it opens with context before the parts below:
- **What this is:** an architecture for a secure software supply chain, and a proof of concept of it (from `cross-enclave-architecture.md`, "Purpose and scope").
- **Three phases** and their two gates (from its "Phased roadmap"), and where the proof of concept stands.
- **The whole path** as one simple diagram: vendors on the internet, the DMZ as one box, the vetting enclave, then the targets. Unbuilt parts are dashed.
- **How a file earns trust:** the gates, from `docs/trust-gates-and-evidence.md`, "The short version".
- **What the whole will provide** when all three phases are built.

These context parts may cite the target design, framed as intent. Every claim about what's built still comes from a stage page. Then:
1. **The risks, as hypotheticals** (Joe, 2026-11-25). Each is phrased as what *could* happen with manual pulls, never as something that did:
   - a manual pull could miss a package, a version or a dependency;
   - malicious content could come in by accident, or be slipped in on purpose;
   - an antivirus scan alone would catch little of that.

   Then how the design removes them: pulls are **standardized and automated** from a reviewed catalog, and every file is **checked before it's trusted**. Name only checks that are built: vendor signatures and digests, the hash list on the crossing, all-or-nothing drops, and the re-check against the reviewed catalog. Malware scanning and SBOMs are named as next, not as built.
2. **The path, in one diagram:** catalog → DMZ acquire → crossing 1 → intake → quarantine → vetting re-check. The unbuilt second half shows dashed.
3. **What each stage fixes**, as a table: stage, the problem it answers, how, and where it's proven.
4. **The trust boundaries:** what the DMZ can and can't reach, what nothing ever does (the vetting enclave never calls the DMZ), and where keys live (not in the DMZ).
5. **What's in flight**, with PR links, and **what's next** (the second half).
6. **How to read the rest**, and where the target design and the rebuild guide are.

**Each stage page uses the same sections**, so readers know where to look:
1. **What it's for:** the risk it removes, as a hypothetical, in two or three sentences.
2. **How it works:** a diagram, then a short walk through it.
3. **Key decisions:** the choices that shape it, each with its reason, and a link to the spec or decision doc.
4. **What was proven:** each claim with the check playbook that proves it, and what that check asserts. Link to the story's PR.
5. **Lab versus production:** where the lab stands in for the real thing, and what changes in production. Examples: firewalld for a firewall appliance, Nexus CE for Pro, AlmaLinux for RHEL.
6. **Limits and open items:** known gaps and open issues, with links.
7. **Where the code is:** the paths at `main`.

Target length: 1,200 to 2,000 words per stage page.

### What goes on which page

| Page | Stories and issues it covers (all on `main`) | Main sources |
|---|---|---|
| 01 control plane | P1-F1-S0 sizing, S1 schema and CI, S2 initial catalog, S3 GitLab in vetting, S4 target A manifest, S6 the wd2l reuse spike; #46 RPM closure sizing | `catalog/`, `catalog/CHANGING.md`, `catalog/SIZING.md`, `lab/seed/catalog`, `lab/seed/manifests`, spec `2026-11-24-46-rpm-closure-baseline-design.md` |
| 02 DMZ acquire | P1-F2-S0 dmz-git01, S1 a fresh container per job, S2 images, S3 RPMs, S4 raw files, S5 records and the drop, S6 oc-mirror, S8 change-only; #51 the ocp record's archive | `lab/seed/dmz-acquire`, `lab/seed/dmz-catalog`, specs for S5, S6 and S8, `docs/drops-and-all-or-nothing.md` |
| 03 crossing 1 and intake | P1-F3-S1 the write-only intake, S2 the intake job; #52 Nexus's secrets key; #33 the telemetry proxy | `lab/seed/intake`, the Caddy and Nexus roles and playbooks, specs for S2 and #33, `docs/drops-downstream.md` |
| 04 vetting re-check | P1-F4-S1 part B (#55, merged as #64) | `lab/seed/vetting`, spec `2026-11-24-p1-f4-s1-recheck-design.md`, `docs/trust-gates-and-evidence.md` |
| 05 lab and operations | P1-F0-S0, S1 and S6; the hosts and their sizes; how secrets are kept and scoped | `lab/README.md`, `lab/hyperv/`, `lab/playbooks/lab_health.yml`, the vault's `plan/phased-plan.md` "Lab stand-ins" table |

**In flight** (named and linked, never described as built):
- #50 scoped secrets (deployed, PR pending);
- #56 the catalog travels inward (PR #60);
- #57 drop evidence (PR #61);
- #49 the seed update (PR #54);
- #62 the token rule (PR #70);
- #16 the runner bump.

**One live drift to state on page 04 (Claude's call):** on 2026-11-25, vet-git01's `vetting` project was found 8 files behind `main`'s seed. Page 04 describes `main`. If the drift is still there when the page is written, it says so, with its fix.

### Screenshots

At most two per page, so the repo stays small and the pages stand alone. Who picks them, and how they're checked, is under "Screenshots" below.

### Keeping it current (Claude's call)

When an in-flight PR merges, that PR updates its stage page. The handoff's "after each story" rule gains `docs/as-built/` beside `cross-enclave-architecture.md`. Otherwise the set goes stale the first time something merges.

### Links into the set

- `cross-enclave-architecture.md`: one line near the top, "What's built so far: `docs/as-built/`".
- The repo `README.md`: a line under "Current design: start here".

## How it gets built (Claude's call)

1. **One Sonnet agent per stage page**, five in parallel. Each gets its row of the table above, the common sections, the writing rules, and the rule "facts from `main`'s code and checks". Each reports any place where the notes and the code disagree.
2. **The overview last**, written from the five pages, so it never says something a page doesn't about what's built.
3. **Checks:**
   - a script that flags any sentence over 30 words;
   - a link check (relative links resolve; every path named exists at `main`);
   - a secret scan over the pages and images;
   - the Mermaid diagrams render on GitHub (viewed on the PR).
4. **An Opus review of the whole set**, for accuracy against the code and for over-claiming.
5. **A PR** with `Closes #71`.

The implementation notes live in the vault. The agents read them for history and reasons, then confirm each fact in the repo. Cost: five Sonnet agents and one Opus review.

## Sources outside the repo, and how they're used (Claude's calls, after the builder check)

- **The vault holds the history and the reasons.** Its root is `C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/`. The files that matter:
  - `implementation-notes.md`: per story, the decisions and reasons, the runbook as run, and the live results;
  - `plan/phased-plan.md`: the plan's decisions P.1 to P.14 and the "Lab stand-ins" table;
  - `plan/features/*.md`: each story's acceptance criteria;
  - `screenshots/Screenshots.md`: the screenshots taken per story.
- **Agents may quote reasons from the vault into the pages.** Once on a page, a reason is in the repo, and the page stands alone. The repo stays the proof of *what* exists. Where a story has no spec, its "Key decisions" give the reason on the page, with no link.
- **Page 05's "Lab versus production" comes from the phased plan's stand-ins table**, checked against `lab/README.md` and the code.
- **Acceptance criterion 7 is a vault edit, not a repo change.** The controller makes it in the handoff note, `architecture-software-supply-chain-handoff.md` in the vault, when the PR opens.

## What counts as "proven" (Claude's call)

- **Built** means merged to `main`. **Proven** means the story's live result is recorded: a check playbook passed on the lab, or a measured result was written down.
- Each claim names its proof. That may be a check playbook (for example `intake_drop_checks.yml`) or a measured record (for example `catalog/SIZING.md`). It may also be a decision record, for a spike such as P1-F1-S6. The implementation notes say which runs passed.
- No claim says "proven by review". If a story has no live check, the page says what was done instead: "measured", "decided" or "built and run once by hand", with the record.

## Screenshots (Claude's call, after the builder check)

The controller, not the page agents, picks the screenshots. It opens each image from the vault's `screenshots/` folder, checks it by eye for secrets, and copies at most two per page into `docs/as-built/img/`. Page agents use short code-block excerpts of check output and leave a marked place for an image.

## The in-flight list and the live drift (Claude's calls)

- **The in-flight list is re-checked just before the PR opens.** If one of those PRs has merged by then, its work moves into the page as built, with its PR's recorded live result. The controller makes that edit.
- **The vetting drift is the controller's to check.** Page agents describe `main`. Before the PR opens, the controller checks vet-git01 and adds one line to page 04 if the drift is still there.

## Acceptance criteria

1. `docs/as-built/` holds the overview and the five stage pages, laid out as above. Each stage page has the seven common sections.
2. The overview leads with the three risks, phrased as hypotheticals, and says how standardized, automated pulls and checks remove them. Its table maps each stage to the risk it removes. No page says a risk has happened.
3. Every "proven" claim names the check playbook that proves it. Every component names its code path at `main`. Every link resolves.
4. Nothing that isn't on `main` and proven live is described as built. In-flight work is listed with its PR.
5. Every sentence is 30 words or fewer (the script passes). No secrets in the pages or images (the scan passes). No mention of government or military.
6. `cross-enclave-architecture.md` and the repo `README.md` point to the set.
7. The handoff's "after each story" rule includes `docs/as-built/`.
8. The Opus review finds no accuracy or over-claiming issues left open.
9. **Screenshots:** the record is the rendered overview on GitHub. One screenshot of it goes in the vault's Screenshots note under PC-F1-S0.

## Left to the builder

- Each page's exact headings below the common seven, and its diagrams.
- Which screenshots to use, within the limit.
- Wording, within the writing rules.
- Splitting a page in two if it runs well past 2,000 words. Note it in the PR.
