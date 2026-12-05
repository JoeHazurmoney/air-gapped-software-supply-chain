---
type: Spec
description: "PC-F1-S3 design: the small-wins path, the lab-versus-production page, docs 01-17 reconciled, and a rebuild guide that orders lab/README.md and is proven by a checker and a cold read."
story: PC-F1-S3
issue: 193
status: draft
created: 2026-12-03
---
# PC-F1-S3: Rebuild guide and design docs

Issue [#193](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/193). Feature PC-F1, "PoC close-out". Vault: [PC-F1 PoC close-out](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/PC-F1%20PoC%20close-out.md), section PC-F1-S3.

- **Base:** main `f53027e`, branch `193-pc-f1-s3-rebuild-guide`.
- **Runs beside:** S1 ([#186](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/186), the GitLab snapshot) and S2 ([#187](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/187), the rest of the lab as built). Both merge before this story's PR. One late task waits for them.
- **Agrees with:** S4's deck. Page 10 uses the deck's eight steps, with the same names and the same order (`docs/superpowers/specs/2026-11-30-pc-f1-s4-show-and-tell-design.md`, "The eight steps").

## The problem

The story: "As an engineer on another program, I want design docs and a step-by-step rebuild guide, so that I can recreate this architecture from a bare PC (or real hardware) without the original builders."

Today a reader has the pieces but no path through them.

- `lab/README.md` holds every build command, in 29 numbered steps. S1 and S2 add steps 30 and 31. It was written as the lab grew, so it assumes a PC that is already set up and a reader who knows the history.
- The as-built pages, 01 to 09, explain each stage. They don't say where a new team should start.
- Docs 01-17 are the first design. Some of it was built, some changed while building, and some is for later. Nothing says which.
- The design is large. A team with nothing built could look at it and decide it is too big to start.

This story fixes all four. It writes no lab code and touches no lab host.

## What it adds

```mermaid
flowchart LR
  subgraph SRC["Sources already in the repo"]
    LR["lab/README.md<br/>steps 1 to 31"]
    AB["As-built pages<br/>01 to 09"]
    D17["Design docs<br/>01 to 17"]
    S4["S4 deck<br/>the eight steps"]
    S1["S1 snapshot<br/>snapshots/date/gitlab"]
    S2["S2 snapshot<br/>snapshots/date/lab"]
  end
  subgraph NEW["New in this story"]
    P10["10 Starting from zero<br/>eight small wins"]
    P11["11 Lab versus production"]
    P12["12 Design docs reconciled"]
    RB["docs/rebuild/<br/>README and 12 stages"]
  end
  subgraph PROOF["How the guide is proven"]
    CG["check_guide.py<br/>with unit tests"]
    CR["Cold-reader walk<br/>proof/cold-read.md"]
    CMP["Compare with<br/>the lab as built"]
  end
  S4 --> P10
  AB --> P10
  AB --> P11
  D17 --> P12
  LR --> RB
  AB --> RB
  S1 --> CMP
  S2 --> CMP
  RB --> CG
  RB --> CR
  RB --> CMP
  P12 -.->|"status note at the top"| D17
```

*The S1 and S2 snapshots arrive when those stories merge. Until then, the guide marks its compare sections as pending.*

## Decisions

Calls marked **(C)** are Claude's, as controller, under Joe's standing goal for Phase 1. Joe may redirect any of them. Calls marked **(S)** are this spec's own, made while reading the repo.

1. **(C) Three new as-built pages.** `docs/as-built/10-starting-from-zero.md`, `11-lab-vs-production.md` and `12-design-docs-reconciled.md`. They sit with the stage pages, because a reader of the as-built set will look there.
2. **(C) A rebuild guide in `docs/rebuild/`.** It does not copy `lab/README.md`. It orders that file, explains why each step is there, and links each step by its heading. It adds what the README assumes: the bare PC, the sibling `architecture-bootc-airgap` repo, the accounts and the time.
3. **(C) Docs 01-17 keep their bodies.** Page 12 holds the reconciliation. Each of 01-17 gets a one- or two-line status note at the top that points to it.
4. **(C) Win 1, the catalog, is the MVP.** It needs only a git server with review and CI. Every later check uses its pins as the reference. It is also the first thing the PoC built.
5. **(C) The proof has three parts.** A checker with unit tests, a cold-reader walk and a comparison against S2's capture. A full rebuild from a bare PC is out of scope.
6. **(S) Twelve stages, in `lab/README.md` order.** The guide never reorders steps. The README's order is the one that was proven, and a new order would be untested. Stages group runs of steps that build one thing.
7. **(S) Pages 10 to 12 skip the seven-heading skeleton.** `check_pages.py` applies it to every `NN-*.md` page. These pages are not stages, so the checker gets a short list of exempt names.
8. **(S) A separate checker for the guide.** `docs/rebuild/check_guide.py` reuses `check_pages.check_text` for sentences, banned words, secrets and links. It adds the guide's own rules. The guide needs `C:\Users\<user>\` paths, which `check_pages.py` refuses, so it can't simply run on the guide.
9. **(S) Step citations are links.** The guide cites a `lab/README.md` step only as a link to its heading, such as `[step 12](../../lab/README.md#12-the-drop-...)`. The checker can then prove each cited step exists, and that every step is cited somewhere.
10. **(S) Sibling-repo files carry a prefix.** A file from the other repo is always written as `architecture-bootc-airgap/...`. The checker skips those unless it is given `--sibling <dir>`.
11. **(S) Shared files change after the merge.** S1 and S2 both edit `docs/as-built/README.md`, page 05, `lab/README.md` and `cross-enclave-architecture.md`. This story edits those four only in the late task, after merging main. That avoids three-way conflicts in the same lines.
12. **(S) The cold reader sees only the repo and the guide.** It gets no spec, no plan, no vault and no conversation. A reader handed the design tends to confirm it, and the real reader won't have it.

## The pages

### `docs/as-built/10-starting-from-zero.md`

For a team that has nothing built. It shows the design as eight wins, each useful by itself.

- **Why start small.** A design this size can look too big to start. A first slice that shows a benefit gets work going and builds momentum.
- **Today's process, and what could go wrong.** These are written as things that *could* happen with manual pulls. They never describe something that happened.
  - **A.** Software is pulled by hand, so an item, a version or a dependency could be missed or forgotten.
  - **B.** Something malicious could come in by accident, or be slipped in on purpose.
  - **C.** The only vetting is an antivirus scan, which would catch little of that.
- **The eight wins.** A Mermaid diagram of the wins in order, with what each one unlocks on its edge. Then the summary table below.
- **One section per win**, each with five parts. They are what it delivers, which of A, B and C it fixes, what it needs first, what it leaves for later, and "see it working". The last part names the PoC files, the check playbook and the as-built page.
- **The MVP: win 1.** Why it comes first, and what "done" looks like: entries merged through review, and the validators failing a floating source or a missing dependency.
- **After the eight wins.** Phase 2 adds signing and imports that fail closed. Phase 3 adds automated policy and change-only bundles. Each is one line, with a link.

#### The eight wins

Names, order and features are S4's. "Fixes" uses the letters above.

| Win | Plain name | Feature | Delivers | Fixes | Needs first | Leaves for later | See it working |
|---|---|---|---|---|---|---|---|
| 1 (MVP) | Write down what we run | P1-F1 Control plane | One reviewed list of versions, with dependencies checked | A | A git server with review and CI; an owner for the list | Pulls are still by hand, from the list | `catalog/`, `lab/seed/manifests/`, `manifest_checks.yml`; page 01 |
| 2 | Fetch it automatically | P1-F2 DMZ acquire | Every pin fetched by a pipeline and checked against the vendor's signature or digest | A, B (by accident) | Win 1; a DMZ host with internet and a runner | The transfer is still by hand; nothing is checked again inside | `lab/seed/dmz-acquire/`, `acquire_*_checks.yml`; page 02 |
| 3 | Send it through one door | P1-F3 Crossing 1 and quarantine, with P1-F0 | Only whole, sealed drops enter, through a write-only intake | B (on purpose) | Win 2; a store with a write-only intake; one firewall flow | Content sits in quarantine; nobody has judged it | `lab/seed/intake/`, `intake_drop_checks.yml`, `enclave_firewall.yml`; pages 03 and 05 |
| 4 | Check it again inside | P1-F4 Vet | Signatures, malware, vulnerabilities and secrets, not just antivirus | C, B | Win 3; scanner images and databases that came through the chain | No approval step; nothing reaches a target | `lab/seed/vetting/`, `lab/images/vet-tools/`, `vetting_checks.yml`; page 04 |
| 5 | Approve and promote | P1-F5 Promote | People decide on the risky items; the rest flows into an approved store | B | Win 4; named approvers | Nothing is packed for a target | `promotion_job.yml`, `promotion_checks.yml`; page 07 |
| 6 | Pack a bundle per target | P1-F6 Bundle build | Each target gets only what it runs, complete, with every dependency proven | A | Win 5; a manifest and lock per target; transfer media | The target can't load it yet | `lab/seed/release/`, `bundle_job.yml`, `media_job.yml`; page 08 |
| 7 | Import and serve | P1-F7 Target import and serve, with P1-F0 | One checked, all-or-nothing load per target, into a store only the import can write | B | Win 6; a store inside the target | Hosts don't patch from it yet | `lab/import-station/`, `target_store_checks.yml`; page 06 |
| 8 | Patch and prove it | P1-F8 Pilots patched | Patch with dnf or bootc, and trace any file to its vendor | A, B, C, shown end to end | Win 7; one host of each kind | Signing waits for Phase 2 | `pilot_dnf.yml`, `pilot_bootc.yml`, `gate1_trace.yml`, `docs/runbooks/`; page 09 |

The implementer checks every path in this table against the repo, and the page uses the full repo path. `check_pages.py` fails a path that doesn't exist.

### `docs/as-built/11-lab-vs-production.md`

Where the lab stands in for production, what to change, and why the lab's choice was safe for a PoC.

- **One Mermaid diagram:** the lab (one PC, one switch, host firewalls) beside production (separate networks, a firewall appliance, real hosts).
- **One table**, with these columns: part, in the lab, for production, why the lab choice was safe for a PoC, and where it is described. The rows come from the "Lab versus production" sections of pages 01 to 09, gathered and de-duplicated. At least these:
  - hardware: Hyper-V on one Windows PC, versus real hosts sized for the load;
  - operating system: AlmaLinux 10.2 for RHEL 10.2; the vet-tools image on AlmaLinux for a UBI base;
  - zone separation: one flat switch with firewalld on each host, versus separate networks and a firewall appliance with one allowed flow;
  - crossing 2: a VHDX moved by `Move-TransferMedia.ps1`, versus per-target drives and a custody process;
  - Nexus CE 3.98.3 versus Nexus Pro;
  - the telemetry proxy, a home-lab-only exception ([#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33)), versus Sonatype's air-gapped terms, not yet confirmed in writing;
  - GitLab CE, where "only Maintainers merge" stands in for required approvers, versus a licensed edition;
  - the lab CA and access by IP, versus the customer's PKI and DNS names;
  - secrets as files on the PXE VM, versus a vault inside each zone;
  - no signing, versus a hardware security module (Phase 2);
  - a pinned RPM subset, versus whole repositories as snapshots;
  - the long-lived acquire host, versus a short-lived runner host;
  - quiet windows kept by people, versus guards the system enforces ([#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158));
  - one target, and no OpenShift cluster;
  - the PXE VM and its registry login as a known way around the firewall ([#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109));
  - record retention: 30 or 60 days of CI artifacts, versus the customer's audit period.
- **What carries over unchanged.** The catalog, the checks, the record formats and the playbooks' logic. That is why the lab proves the design and not just the lab.

"Safe for a PoC" means one of two things. Either the stand-in proves the same rule (firewalld proves the rule set, not the appliance), or the gap is named and tracked (the telemetry proxy). Each row says which.

### `docs/as-built/12-design-docs-reconciled.md`

Says, for each of docs 01-17, how it relates to what was built.

- **The four statuses:**
  - **Built in Phase 1:** the PoC built what the doc describes, maybe in a smaller form.
  - **Changed while building:** the PoC built it differently, and `cross-enclave-architecture.md` records the change.
  - **Planned for Phase 2 or 3:** not built yet, and in the phased plan.
  - **Not planned:** outside what the PoC will build.
  A doc can mix statuses. The table gives its main one, and its section lists the rest.
- **A summary table:** doc, a plain name, main status, and a link to its section.
- **One short section per doc**, headed `### NN Plain name`, so each status note can link straight to it. Each section has two to five bullets: what was built, what changed and why, what is for later, with links to as-built pages and change-log entries.
- **A Mermaid diagram:** the 17 docs grouped by main status.
- **Plain names.** Some docs use terms from their first audience. Page 12 names each doc in plain words and describes it neutrally. The link target keeps the real file name.

The status note in each of 01-17 goes right under the H1:

```markdown
> **Status (December 2026):** <one line: main status and the biggest change>. See [what was built](docs/as-built/12-design-docs-reconciled.md#<anchor>).
```

### `docs/rebuild/` (the guide)

**`README.md`, start here:**
- what the guide is, and what it is not: it orders `lab/README.md` and does not replace it;
- **what you need:**
  - a Windows 11 Pro PC with Hyper-V, and an account in Hyper-V Administrators;
  - the RAM the VMs need at run size, from the `lab/README.md` host table (34 GB), plus room for Windows;
  - disk for the virtual disks and the 64 GB transfer media, with the measured use from S2's capture;
  - Git Bash, Windows PowerShell 5.1 and Python;
  - internet access for the DMZ and the PXE VM;
  - this repo and `architecture-bootc-airgap`, cloned side by side under `C:\Users\<user>\...`, because `lab/README.md` reaches the second by `../`;
  - any vendor accounts the steps need, such as the Red Hat pull secret for OpenShift content;
- **the order:** a Mermaid diagram of the 12 stages, grouped by zone;
- **how long:** a time per stage where the build notes give one, otherwise "not measured". It also says how the quiet windows and the first download stretch the total to days;
- **how to check your build:** a table of what to compare with S1's and S2's snapshots (filled in by the late task);
- **real hardware:** a pointer to page 11.

**Twelve stage pages.** Each has the same six headings, in order, which the checker enforces:

```markdown
## What this stage builds
## Before you start
## Steps
## What you should see
## Compare with the lab as built
## If it goes wrong
```

- **Steps** is a numbered list. Each item links one `lab/README.md` step and says where it runs (Windows or the PXE VM). It says why the step is there and adds anything the README assumes. It copies a command only where the guide adds to it.
- **What you should see** names the check playbook for the stage and its expected result, as `lab/README.md` gives it.
- **Compare with the lab as built** names the snapshot files to compare against. Until the late task it holds the pending marker.
- **If it goes wrong** gathers the stage's known traps from `lab/README.md` and the as-built pages.
- Each page names the wins from page 10 that it builds.

| Page | Stage | `lab/README.md` steps |
|---|---|---|
| `01-bare-pc.md` | The PC, Hyper-V, the tools, the accounts and the two repos | none: this is what the README assumes |
| `02-provisioning-vm.md` | The provisioning VM and the lab copy | 1 to 3 (step 1 runs bootc-airgap's own steps 1-3) |
| `03-acquire-host.md` | The DMZ acquire host | 4 and 5 |
| `04-vetting-gitlab.md` | The vetting hosts, their GitLab and target A's manifest | 6 to 8 |
| `05-dmz-gitlab.md` | The DMZ GitLab and the acquire runner | 9 and 10 |
| `06-store-and-first-drop.md` | Nexus, the intake, the telemetry exception and the first drop | 11, the telemetry section, 12, "Running the checks together", 13 |
| `07-openshift-and-vetting.md` | OpenShift content and the vetting job | 14 and 15 |
| `08-target-a-and-media.md` | Target A's hosts, the package pilot, the media and the store | 16 to 19 |
| `09-firewall-and-end-to-end.md` | The enclave firewall and one run end to end | 20 and 21 |
| `10-promote-bundle-import.md` | Promotion, the media write and the import | 22 to 24 |
| `11-pilots-and-gate-1.md` | The three pilots, OpenShift serving and the Gate 1 walk | 25 to 29 |
| `12-record-and-compare.md` | Record your build and compare; power down; teardown | 30, 31, "Power down and bring up", "Teardown" |

If S1 or S2 number their steps differently, the late task follows what merged.

**`proof/cold-read.md`:** written by the cold reader, then updated with each fix.

### Changes to existing files

All of these happen in the late task, after the merge (Decision 11).

- `docs/as-built/README.md`: pages 10 to 12 in "How to read the rest", and its last line points to `docs/rebuild/README.md`.
- `cross-enclave-architecture.md`: a "How to rebuild it" pointer under "What's built so far". The note "Docs 01-17 will be reconciled with it later" now links page 12. Pages 10 to 12 join the "Phase 1 as built" table. One change-log line.
- `docs/as-built/05-lab-and-operations.md`: in "Where the code is", a pointer to the guide and to `check_guide.py`.
- `lab/README.md`: one line under the H1 that points a new reader to `docs/rebuild/README.md` first.
- `docs/as-built/check_pages.py`: the exempt list (Decision 7). This one can change at once, because S1 and S2 don't edit it.

## The checker: `docs/rebuild/check_guide.py`

Standard library only. It runs on Windows Python, like `check_pages.py`. It prints one `path:line: message` per problem and exits 0 when clean, 1 otherwise.

**Usage:** `python docs/rebuild/check_guide.py [--sibling DIR] [--allow-pending] [--links-only] [files...]`. With no files, it checks `docs/rebuild/*.md` and `docs/rebuild/proof/*.md`, plus coverage.

It checks:
1. **Everything `check_pages.py` checks,** except the as-built skeleton. Before that, it masks `C:\Users\<user>\` and `C:/Users/<user>/`, so only the placeholder passes. A real user folder still fails.
2. **Anchors.** A relative link to a `.md` file with `#anchor` must match a heading in that file, using GitHub's slug rules. A heading inside a code fence doesn't count.
3. **Step links.** A link into `lab/README.md` whose text says "step N" must point at the heading for step N. A plain "step N" outside such a link fails, unless its line names bootc-airgap.
4. **Coverage.** In the default run, every numbered step in `lab/README.md` is linked from at least one guide page.
5. **Files named in code.** In fenced code, any token that looks like a repo path (`lab/`, `catalog/`, `docs/`, `snapshots/`) or a script (`.yml`, `.yaml`, `.ps1`, `.sh`, `.py`) must exist. Backslashes count as slashes. Tokens with `<`, `>`, `{`, `}`, `*`, `$` or `~` are placeholders and are skipped. So are git-ignored runtime paths: any path part that starts with a dot, and the `vendor` folder that `lab/fetch-roles.sh` makes.
6. **Bare file names.** A backticked name like `acquire.yml`, in prose or code, must exist somewhere in this repo.
7. **Sibling files.** Paths starting `architecture-bootc-airgap/` or `../architecture-bootc-airgap/` are checked only with `--sibling DIR`.
8. **Stage skeleton.** Each `docs/rebuild/NN-*.md` page has the six headings, in order.
9. **Pending marker.** `<!-- snapshot-pending -->` fails, unless `--allow-pending` is given.
10. **Proof files.** Files under `proof/` get the writing rules only. A finding may quote a path that was wrong, so path and link checks are off there.

`--links-only` runs only check 2 and the plain link check. It is for docs 01-17 and `cross-enclave-architecture.md`, whose bodies this story doesn't rewrite.

Unit tests: `docs/rebuild/test_check_guide.py`, run with `python -m unittest docs/rebuild/test_check_guide.py -v`. They use temp folders, as `test_check_pages.py` does. One test reads the real `lab/README.md` and checks that its steps run from 1 with no gap.

## How the guide is proven

| Layer | What it shows | How it is checked |
|---|---|---|
| 1. The checker | Every path, script, playbook, step and link the guide names exists. Every `lab/README.md` step is covered. | `python docs/rebuild/check_guide.py` exits 0, with no `--allow-pending`. Its tests pass. |
| 2. The cold-reader walk | A reader with only the repo can follow each step. Prerequisites are named. Each command matches the file it calls. | A fresh subagent writes `docs/rebuild/proof/cold-read.md`. Every finding is fixed, or closed with a reason, before the PR. |
| 3. The comparison target | A rebuilder can tell whether their build matches a known-good one. | Each stage's compare section, and the README's table, point at real files in S1's and S2's snapshots. The checker proves those paths exist. |
| 4. A full rebuild | The guide works on a bare PC. | **Out of scope.** It is a Phase 2 candidate (below). |

**The cold reader's brief.** It starts at `docs/rebuild/README.md` and walks every stage in order. It may read any file in the repo the guide names, but not `docs/superpowers/` or the vault. It runs no command that changes anything, and has no lab login. For each step it records:
- whether it can be followed: yes, partly or no;
- any prerequisite that is missing;
- whether each command matches the file it calls: the script's parameters, the playbook's name and path, and the host it runs on;
- a severity for each finding: blocker, confusing or nit.

If a blocker is fixed, a second fresh reader walks the changed stages again.

## Out of scope

- **A full rebuild from a bare PC, following only the guide.** The lab PC's disk is limited, and a rebuild would take days. It is the strongest proof, so it is a Phase 2 candidate: [#209](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/209).
- Rewriting the bodies of docs 01-17.
- A step-by-step guide for real hardware. Page 11 says what changes, and the guide points there.
- Any change to lab code, or any lab run. A wrong command found in `lab/README.md` is fixed there, as a doc fix, in the late task. A bug in code gets an issue.
- Phase 2 and 3 content, beyond one line each on page 10.

## Acceptance criteria

1. **Starting from zero:** the design docs include the small-wins path. Each win says what it delivers, which of today's problems it fixes, what it needs first, and what it leaves for later. The first win is the MVP.
2. **The rebuild guide:** `docs/rebuild/README.md` and the 12 stage pages exist. They are built from `lab/README.md`, the as-built pages and the S1/S2 snapshots. Every numbered `lab/README.md` step is linked from a stage page, and nothing is copied that the guide doesn't add to.
3. **Lab versus production:** page 11 covers at least the rows listed above, including firewall appliance versus host firewalld, Nexus CE versus Pro and AlmaLinux versus RHEL. Each row says why the lab choice was safe for a PoC.
4. **Docs 01-17 reconciled:** page 12 gives each doc a status and a section. Each of 01-17 has a status note at the top that links its section. `check_guide.py --links-only` passes on all 17.
5. **The guide is proven:** `python docs/rebuild/check_guide.py` exits 0 with no `--allow-pending`, and its tests pass. `docs/rebuild/proof/cold-read.md` exists, and every finding in it is fixed or closed with a reason. The README's compare table points at real S1 and S2 files.
6. **The index pages:** `docs/as-built/README.md`, `cross-enclave-architecture.md`, page 05 and `lab/README.md` point to the new pages. `python docs/as-built/check_pages.py` exits 0.
7. **Diagrams:** pages 10, 11 and 12 and the guide's README each have at least one Mermaid diagram. Page 10's shows the eight wins in order and what each unlocks.
8. **Writing:** every new page passes its checker: sentences of 30 words or fewer, no banned words, no secrets and no real Windows user folder. Today's problems are written as hypotheticals.
9. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [Screenshots](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/Screenshots.md) under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
10. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [Implementation plans](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/implementation-plans/Implementation%20plans.md), with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

**Screenshots, in practice.** The first choice is page 10 rendered on GitHub, Mermaid and all, from the PR's file view. `lab/tools/screenshots/` can't take it: it runs on the PXE VM and signs in to the lab's GitLabs and Nexus stores only. So the controller uses a browser that is signed in to GitHub. If none is available, the record is the text output of `check_guide.py` and the cold read's summary, as AC9 allows.

## Risks

| Risk | Effect | What we do |
|---|---|---|
| S1 or S2 slips | The late task waits, and so does the PR | Every other task runs now. The pending marker keeps the gap visible, and the checker fails until it is filled. |
| S2's snapshot date isn't 2026-12-04 | Paths in the guide would be wrong | The late task reads the real folder names from `snapshots/README.md` after the merge. Nothing earlier names a date. |
| S1 or S2 number their steps differently | Step links break | Links use heading anchors, and the checker fails on any that don't match. |
| The cold reader is too generous | Gaps reach a real reader | It never sees the spec. It must check each command against its file. A fixed blocker gets a second fresh reader. |
| The "step N" rule flags normal prose | False failures | The guide says "stage N" for its own order. Lines that name bootc-airgap are exempt. A test pins both. |
| Page 12 misjudges a doc | A reader trusts a wrong status | Each status links its evidence. The task's reviewer checks each one against the change log. |
| The repos are private | A reader on another team can't clone them | Decided 2026-12-04: readers clone this private repo plus bootc-airgap, and "what you need" says so. The public copy is recut after the docs finish. |
| Phase 2 changes the lab | The guide goes stale | The feature repeats S1 to S4 at the end of Phases 2 and 3. The checker catches broken paths and steps on every run. |

## Open questions for Joe (both answered 2026-12-04)

1. **Answered 2026-12-04: readers clone this private repo plus `architecture-bootc-airgap`. The public copy is recut after the docs finish.** *Question:* which repo should a reader clone? This private repo, or the public snapshot `air-gapped-software-supply-chain`? And can a reader on another team get `architecture-bootc-airgap`? The guide's "what you need" now says so.
2. **Answered 2026-12-04: the OpenShift stages need a Red Hat account. The guide offers no skip path.** *Question:* OpenShift without a Red Hat account. Stage 7 needs a Red Hat pull secret. Should the guide offer a path that skips OpenShift? That path has never been run, so the default is no: the pull secret is listed as a prerequisite.
