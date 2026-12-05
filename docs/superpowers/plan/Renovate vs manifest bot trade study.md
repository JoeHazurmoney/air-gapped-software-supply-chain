---
type: Reference
description: Trade study for #203. Renovate only, Renovate plus the manifest bot, or the manifest bot only on the vetting GitLab, and what "Renovate can't read the approved store" means.
tags: [architecture-software-supply-chain, renovate, manifest-bot, trade-study, p1-f1]
projects: [architecture-software-supply-chain]
status: decided
updated: 2026-12-04
stale_after: 2027-01-03
generated: {by: claude-code/claude-opus-5-5, at: 2026-12-04T04:30:00-07:00}
---
# Renovate vs the manifest bot: trade study

Story: P1-F1-S10, [#203](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/203). The bot is P1-F1-S8 ([#146](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/146)).

## The decision

> [!success] Decided 2026-12-04
> Joe chose **C**: Renovate on the DMZ, and the manifest bot alone on vet-git01. The design is `docs/superpowers/specs/2026-12-04-p1-f1-s10-renovate-design.md` on #203's branch. It narrows the coverage table below: oc-mirror-client stays a hand bump, and Renovate moves only bootc's newer build. The design's table is the one to trust.

**The DMZ side is settled in every option.** Renovate runs on dmz-git01 and opens catalog MRs when upstream has a newer version. That replaces the hand bump in `catalog/CHANGING.md`.

**The open choice is the vetting side (vet-git01)**, where target manifests and lock files live:

| Option | Who opens the MR on `manifests` | Who writes the lock file |
|---|---|---|
| **A. Renovate only** | Renovate | Our resolver, run by Renovate as a "post-upgrade task" |
| **B. Renovate + manifest bot** | Renovate for pinned entries, the bot for channel entries | The bot, every time |
| **C. Manifest bot only** | The bot (as today) | The bot (as today) |

**Recommendation: C on the vetting side, with Renovate on the DMZ.** The reasons are in [Recommendation](#recommendation). Option A is workable if one standard tool matters most to you; it costs about three extra stories.

## First: what "Renovate can't read the approved store" means

I said this badly before. Here is what I meant.

### How Renovate finds updates

Renovate does two things on each run:

1. **Find versions in your files.** A "manager" reads a file and pulls out a name and a version, such as `pinned: 19.6.1`.
2. **Ask a "datasource" what versions exist.** A datasource is a reader for one kind of store. Examples: a container registry's tag list, an RPM repo's `repomd.xml`, PyPI, Ansible Galaxy.

It then sorts the versions it got back. If one is newer than the file's, it opens an MR that changes the version string.

So Renovate can only propose what some datasource lists, **in a form it can sort**.

### Why no built-in datasource fits our approved store

Take one real case: GitLab Runner 19.7.0 passes vetting, and someone clicks approve. Where does "19.7.0 is approved" live?

- **The RPM file** sits in Nexus `approved-raw` at `sha256/<hash>/gitlab-runner-19.7.0-1.x86_64.rpm`. That's a plain folder of files. It has no `repomd.xml`, so Renovate's RPM reader has nothing to read.
- **The image** sits in Nexus `approved-docker` as `gitlab-runner-image:939239e4f7e0792d`. The tag is the first 16 hex of the image's digest. Renovate *can* list these tags. But it can't tell which one is newer, or which version each one is.
- **The fact that it's approved** is a JSON file in the `promotions` GitLab repo: `approved/sha256/<xx>/<hash>.json`. Renovate has no reader for that.
- **Which catalog entry it belongs to** is in a different place again. It's the `catalog_match` field of the vetting record in the `bundles` repo.

The bot answers "what is approved for `gitlab-runner-rpm`?" by joining those last two. `approved_index.py` does that join in 334 lines.

**So "can't read" means "no built-in datasource understands our layout".** It doesn't mean Renovate is blocked. We can fix it with a small step that writes a list Renovate can read.

### The fix: publish an "approved versions" list

Renovate has a **custom datasource** feature. You point it at a JSON file over HTTP, and it reads the versions from it. Renovate's own docs show this with a Nexus raw repo, for offline use.

So promotion (or a small job after it) would write one file per catalog entry, for example `approved-raw/versions/gitlab-runner-rpm.json`:

```json
{ "releases": [ {"version": "19.6.1"}, {"version": "19.7.0"} ] }
```

Renovate reads it and sees 19.7.0. Anything in that list has already been vetted and approved. **That's why Renovate never needs to know when vetting finishes.** Promotion stays a person's approve click. Renovate's MR is the step after it: "move target A onto what was just approved."

```mermaid
flowchart LR
  VET[vetting] --> APR[person clicks approve]
  APR --> PRO[promotion copies to approved-raw / approved-docker]
  PRO --> IDX[promotions repo: approved/sha256/...json]
  PRO --> FEED["NEW: versions/&lt;entry&gt;.json"]
  FEED -->|custom datasource| REN[Renovate on vet-git01]
  IDX -->|approved_index.py join| BOT[manifest bot]
  REN --> MR[MR on manifests]
  BOT --> MR
```

### Reading the list is the easy part

The feed solves "what's approved". Three harder gaps are left, and they drive the choice:

1. **The lock file.** A target's manifest says `pinned: 19.6.1`. Its lock file, `lockfiles/target-a.resolved.yaml`, lists every file and image with its hash, size and store path. The bundle build reads the lock, not the manifest. Renovate can change `19.6.1` to `19.7.0`, but it can't write our lock. Only our resolver can. Renovate can run it as a post-upgrade task, but only when self-hosted, and only for commands on an allow-list.
2. **Channel entries have no version string.** `almalinux-10-baseos` is `channel: {arch: x86_64, errata: [security, bugfix]}`. When new errata are approved, only the lock file changes. Renovate works by changing a version string in a file, so it has nothing to change. We'd have to add a made-up number to the manifest, such as an "approved generation". That turns a channel back into a kind of pin.
3. **The all-or-nothing hold.** The bot moves a channel only when *all* of its new content is approved. With Renovate, the feed would have to apply that rule. It's doable, but it moves the rule out of the bot into the publish step.

## Today, and each option

### Today (C, and the DMZ by hand)

```mermaid
flowchart LR
  subgraph DMZ[DMZ: dmz-git01]
    H[person follows CHANGING.md:\nfind release, sizing, edit entry] --> CMR[catalog MR]
  end
  CMR --> ACQ[acquire + drop] --> IMP[import MR on vet catalog]
  subgraph VET[Vetting: vet-git01]
    IMP --> V[vetting + decision] --> P[approve + promote]
    P --> BOT[manifest bot\n06:10 daily + after promotion]
    BOT --> MMR[manifests MR:\npins + lock file]
    MMR --> CL[check-lock job] --> OWN[owner merges]
  end
```

### Option A: Renovate only

```mermaid
flowchart LR
  subgraph DMZ[DMZ: dmz-git01]
    RD[Renovate on acquire01] --> CMR[catalog MR]
  end
  CMR --> ACQ[acquire + drop] --> IMP[import MR]
  subgraph VET[Vetting: vet-git01]
    IMP --> V[vetting + decision] --> P[approve + promote]
    P --> F[NEW feed: versions per entry]
    F --> RV[Renovate]
    RV --> PU[post-upgrade task:\nour resolver writes the lock]
    PU --> MMR[manifests MR] --> CL[check-lock] --> OWN[owner merges]
  end
```

- Renovate opens every MR on `manifests`. The bot's own MR code retires: `propose_locks.py`, `gitops.py`, `gitlab_api.py`, `mr_text.py` and `manifest_edit.py`, about 1,460 lines.
- The resolver stays, because only it can write the lock. That's `resolve.py`, `approved_index.py`, `lockfile.py`, `store_check.py` and `vercmp.py`, about 1,490 lines, plus `check_lock.py`.
- Renovate's job image must also hold Python 3.12 and the resolver. So we build, vet and promote our own Renovate image.
- Channel entries need the made-up "approved generation" number from gap 2.

### Option B: Renovate + manifest bot

```mermaid
flowchart LR
  subgraph DMZ[DMZ: dmz-git01]
    RD[Renovate on acquire01] --> CMR[catalog MR]
  end
  CMR --> ACQ[acquire + drop] --> IMP[import MR]
  subgraph VET[Vetting: vet-git01]
    IMP --> V[vetting + decision] --> P[approve + promote]
    P --> F[NEW feed]
    F --> RV[Renovate:\npinned entries]
    RV --> RB[renovate/* branch]
    RB --> BJ[bot job on that branch:\nwrites the lock commit]
    P --> BOT[manifest bot:\nchannel entries only]
    BJ --> MMR[manifests MRs] --> CL[check-lock] --> OWN[owner merges]
    BOT --> MMR
  end
```

- Renovate bumps pinned versions. A job on Renovate's branch runs the bot's lock writer and pushes a commit as `manifest-bot`.
- Renovate normally stops updating a branch once anyone else commits to it. Its `gitIgnoredAuthors` setting lets a named bot commit without that happening. This is a documented pattern.
- The bot keeps channel entries, so gap 2 goes away.
- The cost: two tools on one repo, both editing one lock file. Every merge of one MR forces the other to redo its lock. That's more moving parts than A or C, and little bot code retires.

### Option C: manifest bot only

- No change on the vetting side. The bot is merged, tested and proven live.
- Renovate still runs on the DMZ, so the manual pulls end there.

## How they compare

✅ good · ⚠️ works with effort or a catch · ❌ a real loss

| What matters | A. Renovate only | B. Renovate + bot | C. Bot only |
|---|---|---|---|
| Only approved content reaches an MR | ✅ via the feed | ✅ via the feed and the bot | ✅ built in |
| Lock file with every hash and size | ⚠️ our resolver as a post-upgrade task | ✅ the bot writes it | ✅ |
| Channel entries (errata) | ⚠️ needs a made-up version number | ✅ the bot keeps them | ✅ |
| All-or-nothing channel hold | ⚠️ moves into the feed | ✅ | ✅ |
| Owner edits on the MR branch | ⚠️ Renovate stops updating that MR after an owner edit | ⚠️ same, for Renovate's MRs | ✅ the bot keeps the edits and carries on |
| MR text for the reviewer | ⚠️ Renovate's text; the hash detail is only in the lock diff | ⚠️ mixed | ✅ lists each change and its vetting record |
| Code we maintain on the vetting side | ⚠️ about 1,900 lines plus a feed and a custom image | ❌ nearly all of today's, plus a feed | ✅ today's, about 3,400 lines, nothing new |
| What runs inside the vetting enclave | ⚠️ a large Node app with many packages, plus our Python | ❌ both | ✅ our Python, standard library only |
| A standard tool people already know | ✅ | ⚠️ half | ❌ ours alone |
| Dependency dashboard, schedules, grouping | ✅ built in | ✅ for pinned entries | ⚠️ one MR per target, daily run |
| New work before it runs live | ❌ about 3 stories | ❌ about 2 to 3 stories | ✅ none |
| Risk to Gate 1 | ⚠️ replaces proven code | ⚠️ changes proven code | ✅ none |

"About 3 stories" for A: the feed, our Renovate image and config, then retiring the bot's MR code with a live proof. The Renovate catalog entry and DMZ setup are in every option, so they aren't counted.

## Recommendation

**Choose C on the vetting side, and Renovate on the DMZ.**

1. **The DMZ is where the manual pain is.** Today's catalog bump is ten hand steps in `catalog/CHANGING.md`. Renovate takes over steps 1, 4 and 7 there. That's the small win this story should deliver.
2. **On the vetting side, Renovate retires only the plumbing.** The hard parts stay our code in every option: approved-only, the lock and its hashes, the store check and the channel hold. Swapping costs about three stories and adds two new pieces, the feed and a custom image.
3. **The vetting enclave should run as little as it can.** The bot is our own Python with only the standard library. Renovate is a large app whose own updates must cross the supply chain too.
4. **The bot already works.** It's merged and proven live. Replacing it now would put proven code at risk just before Gate 1.

**When I'd pick A instead:** if one standard tool across both GitLabs matters more to you than the extra work. A good time to revisit is Phase 3 (Automate). By then Renovate will have run on the DMZ for a while, and you'll know how it behaves.

**I wouldn't pick B.** It keeps nearly all of the bot and adds Renovate on top. You'd run two tools that fight over one lock file.

## Notes for the DMZ side (all options)

These go into the design once you choose. They're here so the DMZ picture is complete.

- **Coverage by drop type** (checked against `catalog/entries/` on 2026-12-04):

| Drop type | Entries | Renovate finds the update? | Still needs a step after the bump |
|---|---|---|---|
| RPM package lists | baseos, appstream, crb, epel, gitlab-ee-rpm, gitlab-runner-rpm | ✅ RPM datasource reads `repomd.xml` | **Dependency closure** and sizing (CHANGING.md part 3). Epoch versions such as `nginx-2:...` are untested. Kept older builds would be replaced, not added. A minor release (10.4) changes `repo_url`, which Renovate won't do. |
| Images, tag plus digest | almalinux-bootc, gitlab-ee-image, gitlab-runner-image, ubi-minimal | ✅ container datasource updates tag and digest together | bootc's `10.3-20261121` tags need a custom version rule, or Renovate sees no newer date. bootc keeps two images, and Renovate would move both. |
| Versioned files with a checksum list | syft, grype, trivy, ansible-community-general, oc-mirror-client | ✅ GitHub releases and Galaxy; ⚠️ oc-mirror needs a custom datasource reading the mirror's folder page | The `sha256` in the entry must be recomputed. trivy's signing identity holds the tag too. `oc_mirror_version` in ocp-operators must move with oc-mirror. |
| OpenShift operator index | ocp-operators | ⚠️ digest updates for `v4.22`, with the Red Hat pull secret | The operator's own version (inside the index) isn't visible. #202 must be fixed first, or the acquire check fails on the new digest. |
| OpenShift release (off) | ocp-release | ⚠️ custom datasource on Red Hat's update graph | Too big for the lab anyway. |
| Daily feeds | clamav-db, grype-db | ➖ not needed | Nothing to bump: acquire fetches the current feed each run. |
| Latest-only URL with a hash pin | snort3-community-rules | ❌ no version to see | A person, or a small job that hashes the file, still bumps it. |
| Whole-repo snapshots (off) | baseos-snapshot, full reposyncs | ➖ not needed | Acquire takes the newest packages each run. |

- **The common follow-on step:** most bumps need a post-upgrade task. It reruns the re-resolve, closure check and sizing, and recomputes hashes. That's CHANGING.md parts 2 and 3. Without it, the MR opens half-done and a person finishes it.
- **Network:** Renovate runs on acquire01, the only DMZ host with its own uplink, like acquire does. (An earlier draft said Squid. That was wrong: the lab's Squid only carries Nexus's calls to Sonatype.)
- **Renovate's own updates:** Renovate can propose bumps to its own catalog entry. Each new Renovate version then crosses the supply chain like anything else.

## Unknowns to check before the design

- **Renovate image size**, for the disk budget. Measure it before adding the catalog entry.
- **Renovate's licence** (I believe AGPL-3.0), for the catalog's `license` field. Check it on the release page.
- **Offline behaviour on the vetting side** (option A only). Changelog lookups must be off, and it must reach only vet-git01 and the feed.
- **Whether GitLab's RPM repo serves `repomd.xml`** where the RPM datasource expects it, from acquire01.

## Where these facts come from

- Renovate's docs, checked 2026-12-04 through Context7:
  - Custom datasources, including the Nexus offline example.
  - `postUpgradeTasks` and `allowedCommands`, which is self-hosted only.
  - The RPM datasource, which reads `repomd.xml`.
  - "No rebasing if you have made edits" and `gitIgnoredAuthors`.
- The repo:
  - `lab/seed/manifests/target-a.yaml`.
  - `lab/seed/release/bin/approved_index.py` and `manifest_edit.py`.
  - A trimmed lock file, `lab/playbooks/files/tests/fixtures/resolved-bundle-3.yaml`.
  - `catalog/entries/gitlab-runner-*.yaml` and `catalog/CHANGING.md`.
- Earlier rejections:
  - The S8 spec says "No Renovate… need the approved store, which Renovate can't read" (`docs/superpowers/specs/2026-11-27-p1-f1-s8-manifest-bot-design.md`).
  - The S9 spec said Renovate "doesn't solve the race" but "may still suit pinned images and files later".
