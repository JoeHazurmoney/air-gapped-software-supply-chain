# PC-F1-S4 show-and-tell deck: narrative and slide outline

- **Story:** PC-F1-S4, issue [#189](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/189).
- **Status:** draft for Joe's review. No slides are built until Joe approves this outline.
- **Date:** 2026-11-30.

## Intent

Joe will present the Phase 1 proof of concept to their engineering team. The team ranges from 1 to 15 years of experience. The deck sells the vision, not the details. It should leave the team excited to build this for real.

The core message: **fetch once, vet once, deliver to every target.** The PoC proves it on one target. The same path then serves five more targets and many lab builds, with little extra work each.

## Goals, non-goals and anti-goals

- **Goals:**
  - Show today's pain, then the vision, then the proof.
  - Walk one real update end to end: gitlab-runner 19.6.0 to 19.6.1.
  - Show the force multiplier: more targets and lab builds for little extra work.
  - Break the build into eight simple steps that map to Phase 1 features.
  - Leave the team wanting to start.
- **Non-goals:**
  - Teaching each tool in depth. Backup slides hold the detail.
  - Phase 2 and Phase 3 design. They get one slide up front.
- **Anti-goals (a failure even if every slide is accurate):**
  - The team feels the work is too big to start.
  - A junior engineer gets lost in jargon.
  - The deck claims a check that wasn't built, or says a manual pull actually caused harm. Today's risks are phrased as what *could* go wrong.

## Constraints

- 30 minutes in total. The plan is about 25 minutes of talk and 5 minutes of questions.
- 20 core slides, and as many backup slides as help.
- One idea per slide. A takeaway headline, at most 5 short bullets, no paragraphs.
- Every slide has a supporting visual and speaker notes (the voice track plus the key takeaway).
- Real screenshots and records from the lab. No secrets appear; every vault screenshot was already checked for them.
- Never mention government or military. Say "users", "teams" or "targets".

## The narrative

The talk runs in four acts.

```mermaid
flowchart LR
  A1["<b>Act 1: Why</b><br/>slides 1-4, ~5 min<br/>today's pain,<br/>the vision, the phases"]
  A2["<b>Act 2: How it works</b><br/>slides 5-6, ~3 min<br/>zones, crossings,<br/>trust at every gate"]
  A3["<b>Act 3: Follow one update</b><br/>slides 7-16, ~12 min<br/>runner 19.6.1 from the<br/>vendor to a running host"]
  A4["<b>Act 4: Why it matters</b><br/>slides 17-20, ~5 min<br/>force multiplier, before/after,<br/>eight steps, the ask"]
  Q["Questions<br/>~5 min<br/>backup slides on call"]
  A1 --> A2 --> A3 --> A4 --> Q
```

**In one paragraph, as Joe would say it.** Today we patch by hand, one target at a time, and the only check is antivirus. We built a proof of concept that does it differently. Software is fetched once in a DMZ, checked again inside, and approved by people where it matters. Each target then gets a sealed bundle of exactly what it runs. We'll follow one real update from the vendor to a running server, and every step is a screenshot from the lab. Then we'll look at what this means when it's five targets and a dozen lab builds, not one. Finally, we'll see that it breaks into eight simple steps we can start on now.

## Core slides

Each slide lists its takeaway headline, its bullets, its visual and a draft voice track. The full speaker notes are written when the slides are built.

Slides 8 to 16 carry a small "journey bar" across the top. It shows the eight stops of the worked example and highlights the current one.

### Act 1: Why

#### 1. Title
- **Headline:** One path in: patching isolated systems, safely and at scale
- **Subtitle:** Phase 1 proof of concept, built and proven in a lab
- **Visual:** the whole path as one simple left-to-right picture: vendors, DMZ, vetting, targets.
- **Voice track:** "I want to show you what we built, and why I think it changes how we patch. Everything you'll see ran for real in a lab."
- **Takeaway:** This is real and working, not a slide-ware idea.

#### 2. Today
- **Headline:** Patching by hand doesn't scale, and it's hard to trust
- **Bullets:**
  - Pulled by hand, one item at a time
  - Easy to miss a package or dependency
  - Bad content could slip in unnoticed
  - Antivirus is the only check
  - Every target repeats the work
- **Visual:** a person downloading to a USB drive, then copying to six targets, one by one.
- **Voice track:** "Here's how it works today. Someone downloads what we need. It's easy to forget a dependency, and we only find out on the far side. Something malicious could ride along. Antivirus is our only check. Then we do it again for the next target."
- **Takeaway:** The manual way costs us time on every target, and it leaves risks open.

#### 3. The vision
- **Headline:** Fetch once, vet once, deliver to every target
- **Bullets:**
  - One reviewed list of what we run
  - One automated way in
  - One vetting step serves everyone
  - Each target gets only what it runs
  - Every file traces back to its vendor
- **Visual:** a fan-out picture. One pipeline feeds an approved store, which feeds Target A plus five more targets and several lab builds.
- **Voice track:** "Flip it around. We decide in one place what we run. A pipeline fetches it the same way every time. We check it once, inside, and every target benefits. Each target gets a bundle of just its own software."
- **Takeaway:** The hard work happens once, and every target shares it.

#### 4. Three phases
- **Headline:** Phase 1 already beats today; Phases 2 and 3 harden it
- **Bullets:**
  - Phase 1, Foundation: the working path, proven
  - Phase 2, Trust: signed bundles, imports fail closed
  - Phase 3, Automate: policy gates, change-only bundles
  - Each phase is usable on its own
  - Today is all about Phase 1
- **Visual:** the phases-and-gates picture from the phased plan, with "We are here" on Phase 1 and Gate 1.
- **Voice track:** "This is built in three phases. Phase 1 is a working path that's already far better than what we do now. Phase 2 adds signing keys. Phase 3 automates more of the decisions. Today I'm only talking about Phase 1."
- **Takeaway:** We don't need all three phases to get the big win.

### Act 2: How it works

#### 5. The path at a glance
- **Headline:** Three zones, two one-way crossings
- **Bullets:**
  - DMZ fetches, and holds no keys
  - Vetting enclave has no internet
  - Each target is isolated
  - Crossing 1: push to a write-only door
  - Crossing 2: one-way media per target
- **Visual:** a simplified redraw of the phased plan's lab architecture. It shows three zones, the firewall and the transfer drive, without IP addresses.
- **Voice track:** "There are three zones. The DMZ touches the internet, so we never trust it. The vetting enclave has no internet. Targets are isolated. Content only moves one way."
- **Takeaway:** Content moves inward only, and the internet-facing side is never trusted.

#### 6. Trust at every gate
- **Headline:** No stage trusts the one before it
- **Bullets:**
  - DMZ checks the vendor's signature
  - Intake checks the DMZ's seal
  - Vetting checks again, inside
  - Promotion reads back every hash
  - Target checks the bundle before loading
- **Visual:** five gates in a row, each with a check mark and one word: signature, seal, re-check, read-back, import.
- **Voice track:** "Every stage checks for itself. If the DMZ were compromised, it couldn't vouch for bad content. Vetting re-checks it against our own reviewed list. That's the core idea."
- **Takeaway:** A compromise at one stage can't sneak content past the next.

### Act 3: Follow one update

#### 7. Meet the example
- **Headline:** Follow one real update: gitlab-runner 19.6.0 to 19.6.1
- **Bullets:**
  - A real vendor update, in the real lab
  - Eight stops, from vendor to running server
  - People decide at every merge
  - Every picture is a live screenshot
- **Visual:** the journey bar, full size, with eight numbered stops: catalog, acquire, intake, vetting, promote, target lock, bundle, patch.
- **Voice track:** "Let's follow one update. GitLab released runner 19.6.1. Here's how it got from their website onto our servers."
- **Takeaway:** A concrete example makes the whole path easy to follow.

#### 8. Stop 1: the catalog change
- **Headline:** It starts with a reviewed change, not a download
- **Bullets:**
  - One merge request changes the version
  - Values measured, not typed
  - Checks find every dependency
  - Can't merge until it's green
- **Visual:** screenshot `P1-F1-S7/02-bump-mr-changes.png`, with a callout from `03-bump-mr-validate-job.png`: "16 entries, 0 errors; 148 dependencies found".
- **Voice track:** "The update starts as a merge request on the catalog. The new version's details are measured, not typed. The pipeline checks every dependency before anyone can merge. That's the missing-dependency problem, caught at the start."
- **Takeaway:** What we run is a reviewed list in Git, and it's checked before anything is fetched.

#### 9. Stop 2: acquire in the DMZ
- **Headline:** The DMZ fetches it the same way, every time
- **Bullets:**
  - The merge starts the pipeline
  - Fresh container for every job
  - Vendor signature checked
  - Sealed drop with a hash list
  - Only new content is sent
- **Visual:** screenshot `P1-F1-S7/04-acquire-pipeline.png`.
- **Voice track:** "Merging starts the acquire pipeline. Each job runs in a fresh container. It downloads the new version, checks the vendor's signature and seals the drop. A ledger remembers what was sent, so nothing is sent twice."
- **Takeaway:** No more hand downloads, and nothing forgotten.

#### 10. Stop 3: crossing 1 and intake
- **Headline:** One write-only door, and it's the whole drop or nothing
- **Bullets:**
  - The DMZ can add files, never read
  - Firewall allows that one flow
  - Every file must match the seal
  - One bad file rejects the drop
  - Lands in quarantine, not in use
- **Visual:** screenshot `P1-F1-S7/07-nexus-intake-raw.png` beside `09-intake-drop-log.png` ("all four drops loaded").
- **Voice track:** "The DMZ pushes the drop through one door. It can only add files there. Inside, an intake job checks every file against the seal. If one file is wrong or missing, the whole drop is refused."
- **Takeaway:** Content enters through one narrow, checked door.

#### 11. Stop 4: vetting
- **Headline:** Checked again inside, well beyond antivirus
- **Bullets:**
  - Vendor signature, re-checked
  - Malware scan (ClamAV)
  - Must match our reviewed catalog
  - Software bill of materials and vulnerability scan
  - Secret scan
- **Visual:** screenshot `P1-F1-S7/17b-vetting-verdict-rpm-passed.png`, with a small inset of the reviewer page `P1-F4-S5/01-reviewer-page-rpm-drop.png`.
- **Voice track:** "Vetting doesn't take the DMZ's word for anything. It re-checks the vendor's signature with the key in our catalog. It scans for malware, lists every component and checks for known vulnerabilities. Antivirus is one check of five."
- **Takeaway:** Every file is checked inside, by us, many ways.

#### 12. Stop 5: promote
- **Headline:** Rules handle the routine; people decide the risky items
- **Bullets:**
  - The rules are written down in Git
  - Fixable Critical or High findings need a person
  - Everything else promotes on its own
  - The approved store never overwrites
- **Visual:** screenshot `P1-F5-S1/pipeline-with-approval.png`.
- **Voice track:** "Most items pass the written rules and promote on their own. A serious finding with a fix available waits for a person to approve. Approved content can't be overwritten later."
- **Takeaway:** People spend time only where judgment is needed.

#### 13. Stop 6: the target's lock
- **Headline:** Each target's owner sees the change before it ships
- **Bullets:**
  - A bot opens a merge request per target
  - A lock file lists every change
  - Goes red if a pinned version is gone
  - A person merges; nothing ships before
- **Visual:** screenshot `P1-F1-S8/first-lock-mr.png`, with a small inset of `P1-F1-S7/24-manifests-main-red-then-green.png`.
- **Voice track:** "Once something is approved, a bot proposes the change for each target that uses it. The target's owner reviews a short list and merges. If the catalog drops a version a target still pins, the target goes red right away."
- **Takeaway:** Each target team stays in control of what reaches them.

#### 14. Stop 7: bundle and crossing 2
- **Headline:** Each target gets exactly what it runs, complete
- **Bullets:**
  - Built from the merged lock file
  - Every hash checked again
  - Proves every dependency is included
  - Written to media, then checked
  - Custody log for every move
- **Visual:** screenshot `P1-F6-S2/03-bundle-summary.png` (the bundle's own summary page, six proofs passing).
- **Voice track:** "The bundle holds only what the target's lock names. Before it leaves, the build proves the target can install every package with nothing else. That's the missing-dependency problem again, caught before the crossing, not after."
- **Takeaway:** A bundle arrives complete, or it doesn't leave.

#### 15. Stop 8: import and patch
- **Headline:** Patched with the tools we already use
- **Bullets:**
  - Import checks all 279 files first
  - All or nothing, then served locally
  - `dnf upgrade` patches a package host
  - `bootc upgrade` updates an image host, with rollback
  - Runner 19.6.1 installs, 68 packages, all local
- **Visual:** screenshot `P1-F7-S2/01-import-terminal.png`, plus a short terminal card from `P1-F8-S1/04-runner-install-bundle-4.txt`.
- **Voice track:** "On the target, the import checks every file before loading anything. Then servers patch the normal way, with dnf or bootc. Our runner update installed with all 68 of its packages from the local store. Nothing reached out to the internet."
- **Takeaway:** Nothing new for the target's admins to learn.

#### 16. The proof
- **Headline:** Any installed file traces back to its vendor
- **Bullets:**
  - 16 of 16 links pass
  - File, package, bundle, approval, vetting, vendor
  - Proven on both the dnf and bootc pilots
  - This is our Gate 1 test
- **Visual:** the chain as a picture: an installed file on the left, the vendor on the right, with 8 links between them. A terminal card shows `TRACE OK 16/16 links`.
- **Voice track:** "Here's the payoff. We picked one file on a patched server and walked it all the way back to the vendor. Every link checked out, on both kinds of server. If an auditor or a security team asks where something came from, we can show them."
- **Takeaway:** We can prove where everything came from.

### Act 4: Why it matters

#### 17. The force multiplier
- **Headline:** Built once; every new target is cheap
- **Bullets:**
  - Fetch and vetting are shared by every target
  - A new target needs a manifest, a store and media
  - A lab build is just another manifest
  - One fix reaches every target that runs it
  - Same evidence for every target
- **Visual:** the fan-out from slide 3. Target A is solid ("proven"); Targets B to F and the lab builds are dashed ("next").
- **Voice track:** "We proved this on one target. Now imagine five more, and every lab environment we stand up. They all reuse the fetching, the vetting and the approvals. Each new target adds a short list and a bundle, not a new process."
- **Takeaway:** The cost of each new target drops, while the safety stays the same.

#### 18. Before and after
- **Headline:** Worlds better than patching by hand
- **Bullets:** a two-column table instead of bullets, five rows:
  - Get software: by hand → pipeline, from a reviewed list
  - Dependencies: found missing on the far side → proven before crossing
  - Checks: antivirus → signatures, malware, vulnerabilities, secrets
  - Per target: repeat everything → a manifest and a bundle
  - Proof: someone's memory → a traced record for every file
- **Visual:** the table itself, with "Today" in grey and "Phase 1" in color.
- **Voice track:** "Put side by side, the difference is clear. And this is just Phase 1."
- **Takeaway:** Phase 1 alone is a big step up.

#### 19. Eight simple steps
- **Headline:** Eight simple steps, and each one is a win on its own
- **Bullets:**
  - Each step maps to one Phase 1 feature
  - Each one is useful by itself
  - Start with steps 1 and 2
  - The PoC code is our head start
- **Visual:** a staircase of eight steps (see "The eight steps" below), each with its feature ID and its win.
- **Voice track:** "This can look big. It isn't, when you break it down. There are eight steps, and each one makes life better on its own. Steps 1 and 2 alone end forgotten downloads. We don't start from zero; the lab code and docs are already in the repo."
- **Takeaway:** The work is a series of small, useful wins.

#### 20. Let's build it
- **Headline:** The path is proven; let's build it for real
- **Bullets:**
  - Proven end to end in the lab
  - Code, docs and screenshots in the repo
  - Start with step 1: the catalog
  - Questions
- **Visual:** the whole-path picture from slide 1, with the eight steps marked along it.
- **Voice track:** "We know it works, because we watched it work. Everything is in the repo for you to read. I'd like us to start with step 1. What questions do you have?"
- **Takeaway:** Leave excited, with a clear first step.

## The eight steps

Each step is one Phase 1 feature, and each one helps on its own. P1-F0, the lab's enclaves and media, folds into steps 3 and 7.

| Step | Plain name | Feature | The win on its own |
|---|---|---|---|
| 1 | Write down what we run | P1-F1 Control plane | One reviewed list of versions, with dependencies checked |
| 2 | Fetch it automatically | P1-F2 DMZ acquire | No more hand downloads or forgotten items |
| 3 | Send it through one door | P1-F3 Crossing 1 and quarantine (with P1-F0) | Nothing enters except whole, sealed drops |
| 4 | Check it again inside | P1-F4 Vet | Signatures, malware, vulnerabilities and secrets, not just antivirus |
| 5 | Approve and promote | P1-F5 Promote | People decide on the risky items; the rest flows |
| 6 | Pack a bundle per target | P1-F6 Bundle build | Each target gets only what it runs, complete |
| 7 | Import and serve | P1-F7 Target import and serve (with P1-F0) | One checked, all-or-nothing load per target |
| 8 | Patch and prove it | P1-F8 Pilots patched | Patch with dnf or bootc, and trace any file to its vendor |

## Backup slides

Each backup slide supports one core slide. It still follows the rules: one idea, a headline, at most 5 bullets and a visual.

| # | Supports | Headline | Visual |
|---|---|---|---|
| B1 | 2 | Each risk, and the check that removes it | risk-to-check table |
| B2 | 3 | Who does what: catalog owner, approver, target owner | a simple roles picture |
| B3 | 4 | Phase 2, Trust: signing keys and fail-closed imports | Phase 2 feature list from the plan |
| B4 | 4 | Phase 3, Automate: policy, change-only bundles, recall lists | Phase 3 feature list |
| B5 | 5 | The lab: eight VMs on one PC | lab architecture diagram from the phased plan |
| B6 | 5 | Lab stand-ins versus production | the phased plan's stand-ins table, trimmed |
| B7 | 5 | The firewall allows one flow, and logs the rest | `P1-F0-S4/01-before-reach-table.png` and `04-after-reach-table.png` |
| B8 | 6 | Who can touch what in the store | the Nexus roles table; `P1-F3-S1/04-nexus-roles.png` |
| B9 | 8 | Inside a catalog entry | `P1-F1-S2/02-entry-gitlab-runner-image.png` |
| B10 | 8 | Adding a new product takes about 3 minutes of typing | `P1-F1-S9/01-dmz-mr-pin-output.png`; the Snort rules went from first command to verdict in 73 minutes |
| B11 | 9 | An acquisition record: what, from where, how checked | `P1-F1-S7/05-acquire-rpm-records.png` |
| B12 | 9 | Only what changed crosses | `P1-F1-S7/06-sent-ledger-rpm.png` |
| B13 | 9 | OpenShift content takes the same path | `P1-F2-S6/02-acquire-ocp-job-log.png`, `P1-F5-S2/approved-docker-ocp.png` |
| B14 | 10 | A bad drop is refused, then fixed with one resend | `P1-F2-S7/03-…rejected-missing-file.png`, `04-…resent-loaded.png` |
| B15 | 11 | Malware is caught | `P1-F4-S2/02-eicar-verdict-malware-found.png` |
| B16 | 11 | Anything not in the catalog is rejected | `P1-F4-S3/02-extra-verdict-not-in-catalog.png` |
| B17 | 11 | The reviewer page and the bill of materials | `P1-F4-S5/01-reviewer-page-rpm-drop.png` |
| B18 | 12 | The promotion rules, and who can change them | `P1-F4-S7/01-promotion-decision-record.png`, `03-exception-mr-as-developer.png` |
| B19 | 13 | Red means a pinned version left the catalog | `P1-F1-S7/20-manifests-job-pinned-not-in-catalog.png` |
| B20 | 14 | Missing dependencies are caught before the crossing | the closure check found `oniguruma` and `tar` missing for the package host, in the lab, before any media moved |
| B21 | 14 | The media's chain of custody | `P1-F6-S3/02-write-media-job-log.png`, `03-transfer-record.png` |
| B22 | 15 | One changed byte, and the import refuses it | `P1-F7-S2/03-negative-hash-mismatch.png` |
| B23 | 15 | Image hosts upgrade and roll back | terminal card from `P1-F8-S3/03-rollback-and-upgrade-again.txt` |
| B24 | 16 | The 16 links, one by one | trace chain diagram with link IDs L1 to L8 and B1 to B8 |
| B25 | 16 | What Gate 1 doesn't prove yet | short list: unsigned chain, approvals not enforced; Phase 2 fixes |
| B26 | 17 | Cadence: fetch and vet weekly, release when ready | a weekly timeline |
| B27 | 19 | The eight steps, feature by feature | step, feature, stories and what was built |
| B28 | 19 | By the numbers | 50 Phase 1 stories done, 80 PRs merged, 8 VMs on one PC, a 279-file bundle (7.6 GB), vetting starts 7 s after a merge |
| B29 | any | What the lab taught us | `rpm -K` alone passed altered bytes, so acquire adds its own hash check; published container ports skipped firewalld, so a rule table closes them |
| B30 | any | Glossary | a simple two-column list |

## How it gets built (Claude's calls, for Joe to check)

- **Format:** a PowerPoint file, so the speaker notes live in the normal notes pane. It goes in the repo at `docs/presentation/`, and the PR carries it.
- **How it's made:** a Python script builds the `.pptx` with `python-pptx`, in a pinned `python:<version>-slim` container. So the deck can be rebuilt after Phases 2 and 3, as PC-F1 repeats.
- **Diagrams:** drawn as native PowerPoint shapes, so Joe can edit them. They are redrawn from the phased plan and the as-built docs, simplified for this audience.
- **Screenshots:** copied from the vault's `screenshots/` folder, cropped to the part that matters, with a callout where it helps. Text-only records become terminal-style cards.
- **The worked example's dates:** the runner bump ran on 2026-11-26. Promote, the bot, the bundle and the pilots were built later, from 2026-11-28 to 2026-11-30. Those slides use the later runs that carried the same 19.6.1 runner. The notes say so honestly.
- **Numbers:** every number on a slide comes from a screenshot caption, a record or the repo. Backup B28's counts are pulled from GitHub when the deck is built.

## What's left to the builder

- The exact crops and callouts on each screenshot.
- The final speaker notes, written from the voice tracks above. Each is about 150 to 200 words, ending with the takeaway.
- The slide design within the chosen theme.

## Open for Joe

- The theme: start from `Architectural Overview.pptx` in the repo root, or a clean new theme.
- Whether "Targets B to F" is right for the slide 17 picture, or the five targets have names the team knows.
