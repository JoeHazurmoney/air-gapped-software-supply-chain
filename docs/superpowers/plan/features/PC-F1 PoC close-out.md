---
type: Plan
description: "The last feature of the proof of concept: snapshot what is actually in the lab's GitLabs, Nexus and hosts into the GitHub repo, then write the rebuild guide and the show-and-tell deck from it."
tags: [architecture-software-supply-chain, feature, close-out]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-30
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-25T09:30:00-07:00}
---
# PC-F1 PoC close-out

[[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. Asked for by Joe on 2026-11-22. It runs **last**, after the final phase the proof of concept covers, while the lab is still running.

- **Why:** the repo holds the code that *builds* the lab: the Ansible roles, the seeds and the playbooks. To see what the catalog and acquire projects actually look like, a reader would have to run that code in their head. Joe wants the as-built state kept in GitHub as plain, readable examples. They are the source for a show-and-tell presentation and for design docs that someone can follow to recreate the whole architecture.
- **Related:** the "straight shot" features and stories, reverse-engineered from [[architecture-software-supply-chain/implementation-notes]] ([[architecture-software-supply-chain/plan/phased-plan#Goal|plan goal]]), also happen at the end. They point at the same repo.
- **IDs:** `PC-F1-S1`… ("PoC close-out"). This was Claude's call, because the feature belongs to no phase. GitHub label `feature:PC-F1`. Issues are opened when each story starts.
- **When (Joe, 2026-11-30):** S1 to S4 run once the rest of Phase 1 is complete, as the last part of finishing Phase 1. Repeat them at the end of Phase 2 and again at the end of Phase 3.

## Candidate stories

### PC-F1-S0 As-built design: catalog through quarantine
- **Status:** done (2026-11-26): [PR #76](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/76), reviewed and merged by Joe (`f3b97cd`). The Mermaid diagrams render on GitHub, and the rendered overview is in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]]. **Issue:** [#71](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/71), branch `pc-f1-s0-as-built-design`, worktree `asc-71-as-built`. **Order:** now, ahead of the other PC-F1 stories. It brings the first half of S3 forward.
- **Story:** As an engineer on another team, I want one readable design of what the PoC has built and proven so far, so that I can review or rebuild it without reading the implementation notes.
- **Decided (Joe, 2026-11-25):**
  - **Scope:** only the done half. That is the catalog and control plane, DMZ acquire, crossing 1 and the intake, quarantine, and the first vetting re-check.
  - **Shape:** a new doc set in the repo at `docs/as-built/`. One overview page, then one page per stage. It links to the existing specs and decision docs instead of repeating them.
  - `cross-enclave-architecture.md` stays the target design and gets a pointer to the as-built set. Docs 01-17 wait for S3.
  - **Reader:** an engineer on another team who will review or rebuild it. Plain, and led by the problem each part fixes ([[#PC-F1-S3 Rebuild guide and design docs|S3's "starting from zero" note]]).
- **Candidate acceptance criteria:** set in its design doc, `docs/superpowers/specs/2026-11-25-as-built-design-first-half-design.md`.

### PC-F1-S1 GitLab snapshot (both instances)
- **Status:** done (2026-12-04): [PR #207](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/207) merged. **Issue:** [#186](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/186).
- **Story:** As someone learning this architecture, I want a readable copy of every lab GitLab project as it actually was, so that I can see the real catalog, manifests and pipelines without reading the Ansible that seeded them.
- **Candidate acceptance criteria:**
  1. Every project on vet-git01 (`catalog`, `manifests`, `bundles`) and dmz-git01 (`catalog`, `acquire`) goes under `snapshots/<date>/gitlab/<host>/<project>/`, with:
     - the default branch's files as a plain tree;
     - a `git bundle` holding the full history.
  2. The settings that make the design work are exported as readable JSON or YAML:
     - protected branches and tags, and the MR approval rules;
     - CI/CD variable **names, scopes and flags only, never values**;
     - pipeline schedules, and the runner registrations (tags, locked, protected; no tokens);
     - the group and its members and roles.
  3. Activity is exported as examples:
     - merged MRs with their discussion;
     - recent pipelines and their jobs;
     - one job log per job type;
     - the acquisition records (`records/`) from a run made just before the snapshot.
  4. **No secrets reach GitHub.** A secret scanner (for example gitleaks) runs over the snapshot before the commit and finds nothing. Tokens, passwords, keys and the lab CA's private key are absent.
  5. A short `README` in the snapshot says what each part is, what was left out and why, and which repo files built it.
  6. It is produced by a read-only playbook, so it can be run again.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  8. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### PC-F1-S2 The rest of the lab, as built
- **Status:** done (2026-12-04): [PR #208](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/208) merged. **Issue:** [#187](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/187).
- **Story:** As someone recreating this architecture, I want the configuration and versions of every other lab component captured as built, so that I can compare my build against a known-good one.
- **Candidate content** (to confirm at the start):
  - **Nexus:** repositories, blob stores, cleanup policies, content selectors, roles, privileges and users (no passwords), taken from its REST API.
  - **Rendered host configs, with secrets redacted:** the Quadlet units, the Caddyfiles, `gitlab.rb`, the runners' `config.toml` and the dnsmasq reservations.
  - **Image and version inventory:** each host's `bootc status`, with the image digest. The pinned versions and digests of GitLab, gitlab-runner, Nexus, Caddy, AlmaLinux and the tools images.
  - **Hyper-V:** each VM's settings (CPU, RAM, disks, NICs and MACs, switches, auto actions), from `Get-VM`.
  - **Measured facts:** the port table, the disk use per host, and the RAM use.
  - **Proof:** the output of a final run of every `*_checks.yml` playbook and of `lab_health.yml`.
- **Candidate acceptance criteria:**
  1. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  2. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### PC-F1-S3 Rebuild guide and design docs
- **Status:** done; PR [#214](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/214) merged 2026-12-04. **Issue:** [#193](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/193).
- **Story:** As an engineer on another program, I want design docs and a step-by-step rebuild guide, so that I can recreate this architecture from a bare PC (or real hardware) without the original builders.
- **Notes:**
  - Sources: `cross-enclave-architecture.md`, the implementation notes, `lab/README.md` and the S1/S2 snapshots.
  - Docs 01-17 are reconciled here, if not done earlier.
  - It says where the lab stands in for production: firewall appliance vs host firewalld, Nexus CE vs Pro, AlmaLinux vs RHEL.
  - **To decide at the start:** how the guide is proven. The strongest proof is a rebuild that follows only the guide.
  - **"Starting from zero": a path of small wins (Joe, 2026-11-25).** The docs show a team with nothing built how to get a working solution in place, one small win at a time. Each win is useful on its own and moves toward the full design.
    - **Why:** a design this size can look too big to start, which invites resistance. A simpler first slice that shows the benefit gets the work off the ground and builds momentum.
    - **Today's manual process, and the problems each win should answer:**
      - Software is pulled by hand, and every time something is missed or forgotten.
      - Something malicious could be pulled in by accident, or slipped in on purpose.
      - The only vetting is an antivirus scan.
    - **Phrase them as hypotheticals in the docs** (Joe, 2026-11-25): what *could* go wrong with manual pulls, never something that happened. Then say how standardized, automated pulls and checks remove each one.
    - **The MVP is defined when this story starts** (Joe, 2026-11-25). It is drawn from what the PoC actually built, not decided up front.
- **Candidate acceptance criteria:**
  1. **Starting from zero:** the design docs include the small-wins path. Each win says what it delivers, which of today's problems it fixes, what it needs first, and what it leaves for later. The first win is the MVP.
  2. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  3. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### PC-F1-S4 Show-and-tell presentation
- **Status:** done (2026-12-01): [PR #190](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/190) merged. **Issue:** [#189](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/189). Joe approved [[architecture-software-supply-chain/plan/implementation-plans/design-specs/2026-11-30-pc-f1-s4-show-and-tell-design|the outline]] on 2026-11-30. The deck is `docs/presentation/supply-chain-phase-1.pptx` (and `.pdf`): 20 core slides and 30 backup slides, with speaker notes on each. Screenshots: [[architecture-software-supply-chain/screenshots/Screenshots#2026-11-30: PC-F1-S4 The show-and-tell deck|PC-F1-S4]].
- **Story:** As the lab owner, I want a presentation that walks the supply chain end to end with real screenshots and real records, so that I can show and explain the result.
- **Notes:**
  - Built from S1-S3, plus the screenshots collected along the way in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]].
  - Joe's untracked `Architectural Overview.pptx` in the repo may be its starting point.
  - **The worked example is the gitlab-runner 19.6.0 → 19.6.1 bump** (Joe, 2026-11-26). It is #16's AC5, and it is how Joe will explain the workflow to others. The deck walks it from the catalog change through seal, sending and vetting. Screenshots are captured live, at each step, when the bump runs, beyond the usual one to three per story:
    1. The catalog MR on dmz-git01: the *Changes* tab (both entries), the description with the hand-check evidence, and the passed MR pipeline.
    2. The acquire pipeline the merge starts: the job graph, then the `acquire-rpm` and `acquire-oci` logs (`OK` lines, `pushed`, `sealed`, `ledger`), and a `NOTHING NEW` job for contrast.
    3. The `sent` ledger branch: the new `sent/drop-…-rpm.json` and `-oci.json`.
    4. vet-store01's Nexus: the drop folders landing in `intake-raw`.
    5. vet-git01's intake run: the log that loads the drops, and the `drops` record on `bundles`.
    6. The catalog import MR in vet-git01's catalog (#56): its diff and description.
    7. The vetting job's run on the new drops, and its record.
    8. `manifests`: target A red (`PINNED_NOT_IN_CATALOG`), the pin-move MR, then green.
  - Artifacts (acquisition records) expire after 30 days, so keep their text in the vault at the time; GitLab won't display artifact files in a screenshot.
- **Candidate acceptance criteria:**
  1. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
  2. **Design and plan in Obsidian:** the story's design spec and implementation plan are copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], with source frontmatter and a row in its table. They're copied again when the PR merges, so the vault keeps the final version. If the story had no design or plan, its row says so.

### PC-F1-S5 Second worked example: GitLab EE 19.6.2, from Renovate to target A
- **Status:** done (2026-12-04): deck [PR #224](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/224) merged (ca3e4ba). The one-shot backlog followed in [PR #226](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/226) (86bf7a9). **Issue:** [#216](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/216).
- **Story:** As the lab owner, I want a second worked example that starts from Renovate's merge request and ends on target A, so that the deck shows the automated path in one same-day run.
- **Notes:**
  - Walked live on 2026-12-04: DMZ !43 and !44, acquire runs 235 and 236, import MRs !48 and !49, approve jobs 1430 (RPM) and 1454 (image), owner manifests MR !19, bundle `target-a-2026.12-1`, write-media job 1469, import 16:44:56 UTC, read-only pilot proofs.
  - Joe approved the image despite NOT_CHECKABLE, CRITICAL, HIGH_FIXABLE and SECRET reasons, for the lab only. Joe chose not to install GitLab EE on the pilots.
  - Found two gaps: an owner can't add a new product to a locked manifest ([#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223)), and a GitLab retry keeps the old job variables.
  - The deck's core slides 7 to 15 now tell this run. The runner 19.6.1 story moved to backups, with new backups on Renovate and the manifest bot.
  - Screenshots: [[architecture-software-supply-chain/screenshots/Screenshots#2026-12-04: PC-F1-S5 GitLab EE 19.6.2 from Renovate's MR to target A (the deck's new worked example)|PC-F1-S5]] (66 shots).
- **Candidate acceptance criteria:**
  1. Every step from Renovate's MR to target A has a live screenshot, with no secrets visible.
  2. The deck's worked example uses this run, and its tests pass.
  3. Gaps found on the way have issues.

## Things to keep in mind before then
- **Acquisition records expire.** The acquire jobs keep `records/` as artifacts with `expire_in: 30 days` (`lab/seed/dmz-acquire/.gitlab-ci.yml`). GitLab keeps the latest successful job's artifacts per ref by default, but older runs' records disappear. S1 runs a fresh pipeline just before the snapshot. If older history matters, the expiry needs changing earlier; P1-F2-S5 is a natural place to decide.
- **Pipeline history is hard to recreate later, so screenshots are collected as each story is proven.** Decided by Joe on 2026-11-22: every story has a screenshots criterion. The first collection, for the stories done so far, is in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]].
- **The lab must still be running** when S1 and S2 run. Don't tear it down before then.
