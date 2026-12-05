# Renovate or the manifest bot: the trade study

This page records one design choice and why it was made. It is for anyone asking why the lab uses [Renovate](../06-reference/glossary.md#renovate) in the DMZ. The same reader may ask why the [manifest bot](../06-reference/glossary.md#manifest-bot) runs in the vetting enclave. It is a short version of the full [trade study](<../superpowers/plan/Renovate vs manifest bot trade study.md>), which is kept under `docs/superpowers/plan/`. The study belongs to story P1-F1-S10 ([#203](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/203)). The bot is P1-F1-S8 ([#146](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/146)).

## The decision

Joe decided on 2026-12-04. Renovate runs on the DMZ. The manifest bot runs alone on the vetting side, on vet-git01.

- **The DMZ side was settled in every option.** Renovate runs on dmz-git01 and opens catalog merge requests when upstream has a newer version. It replaces the hand bump in `catalog/CHANGING.md`.
- **The open choice was the vetting side.** That is where target manifests and lock files live.
- **The final design narrows the study's coverage table.** The oc-mirror client stays a hand bump. Renovate moves only bootc's newer build. The design's table is the one to trust, and [`catalog/RENOVATE.md`](../../catalog/RENOVATE.md) lists every limit.

The reviewer's steps are in the runbook [Work Renovate merge requests](../04-runbooks/work-renovate-merge-requests.md).

## The three options

| Option | Who opens the merge request on `manifests` | Who writes the lock file |
|---|---|---|
| A. Renovate only | Renovate | Our resolver, run by Renovate as a post-upgrade task |
| B. Renovate and the bot | Renovate for pinned entries, the bot for channel entries | The bot, every time |
| C. The bot only (chosen) | The bot, as today | The bot, as today |

## What "Renovate can't read the approved store" means

An early note said this badly. Here is what it means.

Renovate works in two steps. A "manager" reads a file and pulls out a name and a version. A "datasource" reads one kind of store, such as a registry's tag list or an RPM repo's `repomd.xml`. Renovate sorts the versions it gets back. If one is newer, it opens a merge request that changes the version string.

So Renovate can only propose what a datasource lists, in a form it can sort. The approved store has no such form. Take GitLab Runner 19.7.0 after it passes vetting and a person approves it:

- **The RPM file** sits in Nexus `approved-raw` in a plain folder named by its hash. There is no `repomd.xml` for Renovate's RPM reader.
- **The image** sits in `approved-docker`, tagged with 16 hex characters of its digest. Renovate can list the tags, but it can't tell which is newer.
- **The fact that it is approved** is a JSON file in the `promotions` repository. Renovate has no reader for that.
- **The catalog entry it belongs to** is the `catalog_match` field of the vetting record in the `bundles` repository.

The bot joins the last two to answer "what is approved for `gitlab-runner-rpm`?". The script `approved_index.py` does that join in 334 lines. So "can't read" means that no built-in datasource understands our layout. It does not mean Renovate is blocked. A small step could write a list that Renovate can read.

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

That list is an "approved versions" file for each catalog entry. Renovate's custom datasource feature can read it over HTTP. Anything in the list is already vetted and approved. So Renovate never needs to know when vetting finishes. The diagram shows the idea. It was the heart of options A and B, and it was not built.

## Three harder gaps

The feed solves "what is approved". Three gaps are left, and they drive the choice.

1. **The lock file.** A manifest says `pinned: 19.6.1`. Its lock file lists every file and image with its hash, size and store path. The bundle build reads the lock, not the manifest. Renovate can change the version, but only our resolver can write the lock. Renovate can run the resolver as a post-upgrade task, but only when self-hosted, and only for allow-listed commands.
2. **Channel entries have no version string.** An entry such as `almalinux-10-baseos` is a channel of errata. When new errata are approved, only the lock changes. Renovate has no version string to change. We would have to invent a number, which turns a channel back into a pin.
3. **The all-or-nothing hold.** The bot moves a channel only when all of its new content is approved. With Renovate, the feed would have to apply that rule.

## How the options compare

| What matters | A. Renovate only | B. Renovate and bot | C. Bot only |
|---|---|---|---|
| Only approved content reaches a merge request | Yes, through the feed | Yes, through the feed and the bot | Yes, built in |
| Lock file with every hash and size | Works with effort: our resolver as a post-upgrade task | Yes, the bot writes it | Yes |
| Channel entries (errata) | Works with effort: needs an invented version number | Yes, the bot keeps them | Yes |
| All-or-nothing channel hold | Works with effort: moves into the feed | Yes | Yes |
| Owner edits on the merge request branch | Renovate stops updating that request after an owner edit | Same, for Renovate's requests | Yes, the bot keeps the edits |
| Text for the reviewer | Renovate's text. Hash detail is only in the lock diff. | Mixed | Yes, it lists each change and its vetting record |
| Code we maintain on the vetting side | About 1,900 lines plus a feed and a custom image | Nearly all of today's, plus a feed | Today's, about 3,400 lines, nothing new |
| What runs inside the vetting enclave | A large Node app with many packages, plus our Python | Both | Our Python, standard library only |
| A standard tool people already know | Yes | Half | No, ours alone |
| Dashboard, schedules, grouping | Built in | For pinned entries | One request per target, daily run |
| New work before it runs live | About 3 stories | About 2 to 3 stories | None |
| Risk to Gate 1 | Replaces proven code | Changes proven code | None |

"About 3 stories" for option A means three pieces of work. The three are the feed, our own Renovate image and config, and retiring the bot's merge request code. The last needs a live proof. The DMZ setup is in every option, so it is not counted.

## Why option C

1. **The DMZ is where the manual pain is.** Today's catalog bump is ten hand steps in `catalog/CHANGING.md`. Renovate takes over steps 1, 4 and 7. That is the small win this story should deliver.
2. **On the vetting side, Renovate retires only the plumbing.** The hard parts stay our code in every option. They are approved-only, the lock and its hashes, the store check and the channel hold. Swapping costs about three stories and adds two new pieces.
3. **The vetting enclave should run as little as it can.** The bot is our own Python with only the standard library. Renovate is a large app, and its own updates must cross the supply chain too.
4. **The bot already works.** It was merged and proven live. Replacing it just before Gate 1 would put proven code at risk.

**Why not B.** It keeps nearly all of the bot and adds Renovate on top. Two tools would fight over one lock file. Every merged merge request forces the other tool to redo its lock. Renovate also stops updating a branch once anyone else commits to it. Its `gitIgnoredAuthors` setting lets a named bot commit without that. The lab's own config uses it for the finishing job. Little bot code would retire.

**When A would win.** If one standard tool across both GitLabs matters more than the extra work, A is workable. A would retire the bot's merge request code, about 1,460 lines. The resolver stays, about 1,490 lines, because only it can write the lock. A good time to revisit is Phase 3. By then Renovate will have run on the DMZ for a while.

## The decided shape

This is how a version change flows as built. Renovate runs in the DMZ. The manifest bot runs in the vetting enclave.

```mermaid
flowchart LR
  UP["Vendor ships<br/>a release"]
  subgraph DMZ["DMZ: dmz-git01 and acquire01"]
    RD["Renovate<br/>daily, 15:00 UTC"] --> CMR["catalog MR<br/>one per product,<br/>a major gets its own"]
    CMR --> FIN["finishing job:<br/>measures size, digest,<br/>checksum, comments"]
    FIN --> PM["PERSON: review,<br/>then merge"]
    PM -->|"merge starts a run"| ACQ["acquire run:<br/>checks vendor proof,<br/>seals drops"]
  end
  UP --> RD
  AGE["Phase 2, not built:<br/>Renovate waits 14 days<br/>(#219)"] -.-> PM
  ACQ -->|"crossing 1:<br/>drops, catalog too"| INT["intake loads<br/>each drop whole"]
  subgraph VET["Vetting enclave: vet-git01"]
    INT -->|"catalog drop"| IMP["catalog-import job,<br/>hourly: opens import MR"]
    IMP --> IM["PERSON: review,<br/>merge the import MR"]
    INT -->|"content drops"| V["vetting:<br/>verdict and decision"]
    IM -->|"starts vetting"| V
    V -->|"clean"| P["promote:<br/>approved store + index"]
    V -->|"policy holds it"| AP["PERSON: approve<br/>or refuse"]
    AP --> P
    P -->|"after promotion"| BOT["manifest bot<br/>also 06:10 daily"]
    BOT --> MMR["manifests MR:<br/>pins + lock file"]
    MMR --> CL["check-lock job"] --> OWN["PERSON: owner<br/>reads and merges"]
    OWN --> BB["PERSON: Maintainer plays<br/>build-bundle"] --> BUN["sealed bundle"]
  end
  classDef person stroke-width:4px
  class PM,IM,AP,OWN,BB person
  style AGE stroke-dasharray: 5 5
```

*A thick border means a person takes that step. Those boxes also say who acts. Every other box runs by itself. The dashed box is planned, not built. The 14-day wait is a rule the reviewer checks by hand today. No version change has yet gone through the whole chain, including the manifest bot ([#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151)).*

Renovate sits in the DMZ because its trouble is there. The hand bump took ten steps. Renovate needs the internet, and only acquire01 has an uplink. The finishing job measures the release, so the merge request arrives close to done. The bot sits in the vetting enclave because only it reads what is approved. It also writes the lock, with every hash. It is plain Python, so the enclave runs little. Neither tool merges. A person decides at each gate.

## What Renovate finds, by kind of content

The study checked the catalog on 2026-12-04. The common step after a bump is a post-upgrade task. It reruns the re-resolve, the closure check and the sizing, and it recomputes hashes. Without it, a merge request opens half done and a person finishes it.

| Kind of content | Renovate finds the update? | What still needs a step |
|---|---|---|
| RPM package lists | Yes, the RPM datasource reads `repomd.xml` | Dependency closure and sizing. Epoch versions are untested. A minor release such as 10.4 changes `repo_url`, which Renovate won't do. |
| Images, tag plus digest | Yes, tag and digest move together | bootc's date-style tags need a custom version rule. bootc keeps two images, and Renovate would move both. |
| Versioned files with a checksum list | Yes for GitHub releases and Galaxy. No for oc-mirror, which stays a hand bump. | The `sha256` in the entry must be recomputed. trivy's signing identity holds the tag too, so it must move as well. `oc_mirror_version` in `ocp-operators` must move with oc-mirror. |
| OpenShift sets: the operator index and the release | No. Out of scope, so a person bumps them by hand. | They need the Red Hat pull secret, and an operator's version is not a tag. Issue #202 is open. The `ocp-release` entry is off in the catalog today, so nothing is acquired for it. |
| Daily feeds, and whole-repo snapshots | Not needed | Acquire fetches the current feed each run |
| Latest-only URL with a hash pin | No version to see | A person, or a small job that hashes the file, still bumps it |

Renovate runs on acquire01, the only DMZ host with its own uplink, like acquire. Renovate can also propose bumps to its own catalog entry. Each new Renovate version then crosses the supply chain like anything else.

## What the study did not settle

The study listed four unknowns to check before the design:

- The size of the Renovate image.
- Its licence.
- How it behaves offline on the vetting side (option A only).
- Whether GitLab's RPM repository serves `repomd.xml` where Renovate expects it.

The study does not record the answers. The design's coverage table and [`catalog/RENOVATE.md`](../../catalog/RENOVATE.md) are the places to look.

The full study, with all four diagrams, is [Renovate vs manifest bot trade study](<../superpowers/plan/Renovate vs manifest bot trade study.md>).

## Where to go next

- [Phases and gates](01-phases-and-gates.md) shows where this choice fell in Phase 1.
- [Phases 2 and 3](03-phase-2-and-3.md) lists the 14-day release-age rule that Phase 2 enforces.
