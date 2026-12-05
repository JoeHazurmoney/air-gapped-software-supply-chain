# Review the manifest bot's merge request and lock a target

**Scope:** Carries to production

**In the lab:** The steps use the lab's GitLab on vet-git01, the projects `supply-chain/manifests` and `supply-chain/release`, and the target `target-a`. A lab Maintainer stands in for the target's owner, because GitLab Community Edition has no required approvers. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for a release reviewer, who is usually the target's owner. The [manifest bot](../06-reference/glossary.md#manifest-bot) reads what is approved and proposes a [lock](../06-reference/glossary.md#lock) for each target. The lock is the exact list of content the target gets. You read the bot's merge request and decide. Merging it locks the target. Nothing changes on `manifests` until you merge.

The design is on [page 01](../03-as-built/01-control-plane.md) and in the [release project's README](../../lab/seed/release/README.md).

To see where this merge request sits, read [the whole flow as a diagram](../07-roadmap/05-renovate-trade-study.md#the-decided-shape).

```mermaid
flowchart TD
  P["Promotion finished<br/>or the 06:10 UTC schedule<br/>or someone clicks Run pipeline"] --> B["Bot resolves each target<br/>against the approved index"]
  B -->|"nothing to change"| N["No push, no MR"]
  B -->|"first lock, a unit waits"| F["Fails NO_APPROVED_CONTENT<br/>no MR"]
  B -->|"something to change"| M["MR manifest-bot/target<br/>manifest and lock together"]
  M --> O{"Owner reads the diff"}
  O -->|"merge"| MAIN["manifests main<br/>the target is locked"]
  O -->|"revert a pin, click relock"| R["Bot keeps the edit<br/>and rebuilds the lock"]
  R --> M
  MAIN --> CL["check-lock passes on main"]
```

## When to use it

Use it when the bot has opened a merge request on `supply-chain/manifests`. The branch is named `manifest-bot/<target>`. The bot opens one when a target's lock should change. A run that finds nothing to change pushes nothing.

Three things start the bot. They are a promotion, the daily schedule at 06:10 UTC, and a person who clicks Run pipeline on `release`.

## Before you start

- A promotion has run. The [approve and promote runbook](approve-and-promote-content.md) ends where this one starts. You need the content you want in the lock to be approved.
- You are the target's owner, or someone the owner asked. In the lab, `main` on `manifests` is protected and only Maintainers merge. That stands in for required approvers, which need a licensed GitLab.
- To use the `relock` button you need the Developer role on `supply-chain/release`.
- Know that the bot is a proposal. The bot's token cannot merge. A push to `manifests` `main` with it was refused in the lab.

## Step 1: open the merge request and read what it holds

The branch holds the manifest and its lock file, `lockfiles/<target>.resolved.yaml`, changed together. The description lists:

- each changed entry,
- what is newer in the catalog but not approved,
- what waits.

A **held** entry means a channel has a unit that is not approved yet. The lock keeps the entry at the version on `main`, so a channel never takes half an update. A merge request that changes only `state` and `waiting` is on purpose. It tells you what waits.

## Step 2: read the diff

Read every changed line in the lock and the manifest. Then check that `.gitlab-ci.yml` is not in the diff.

This check matters. The merge request's pipeline reads its CI file from the branch. Anyone who can push a `manifest-bot/*` branch can edit it and turn `check-lock` green. A green check stops honest mistakes. It does not stop a hostile push. You are the real guard.

## Step 3: check the pipeline

The `check-lock` job on the merge request must pass before you can merge. It fails a hand-edited, stale or unapproved lock.

## Step 4: decide

You have three choices.

1. **Merge.** The target is locked at this content. Go to the check.
2. **Refuse a move.** On the branch, revert the pin for that entry. Then click `relock`, a manual job in the merge request's pipeline. The bot keeps your version of that entry and locks it, so the lock catches up. Leave the merge request open. If you close it by hand with commits that are not merged, the next bot push overwrites the branch and your edits are lost.
3. **Leave it open.** Nothing changes.

If your revert leaves nothing to change, the manifest and lock equal `main`. The bot then closes the merge request and deletes the branch. A later run may open it again.

Only pins are kept. An edit to `description`, `owner` or a comment on the branch is lost on the next run. Make that kind of edit on `main`, in your own merge request.

> **Not yet proven.** Two things have not run live. One is an owner reverting a pin on a bot branch and clicking `relock`. The other is a bump with no hand steps. Both are tracked on issue #151. The design says they work, and the unit tests cover the first.

## Step 5: a first lock needs every unit approved

A channel entry's first lock needs every unit of that entry approved. Half a channel can break dependency closure. In the lab, `gitlab-runner-rpm` needs `openssh-clients`, so a base lock without it would not install.

With one unit still waiting, the target fails with `NO_APPROVED_CONTENT` and gets no merge request. Other entries still resolve. You have three ways out, and the choice is yours.

1. Have an approver approve the waiting items. This is the fastest. It accepts the risk on record, for example a CVE that has a fix.
2. Move the catalog to fixed builds. That is a DMZ catalog merge request, then vetting and promotion. The bot locks on its next trigger. This is a catalog step, not a `manifests` step.
3. Drop the entry from the manifest. This fails when other entries depend on it.

An `AMBIGUOUS` RPM means two index entries share one name and version but have different bytes. A person clears it by removing or refusing one of the two entries in `promotions`. Nothing else clears it today.

## Step 6: merge

Merge the request. The lab's first lock was MR !15, merged at 21:04 UTC on 2026-11-29. It held 8 entries and nothing was held back.

> **Not yet proven.** A new product that the owner adds to a locked manifest has no supported path. The bot adopts owner edits only on its own branch. A plain owner merge request fails `check-lock` with `LOCK_STALE`. For GitLab EE in target A, the lock was built by hand. It used the bot's own resolver code (manifests !19, 2026-12-04). Issue [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223) asks for a supported way.

## Check it worked

- The merge request shows as merged.
- The pipeline on `manifests` `main` passes `check-lock`. Until a target's first lock merges, `main` fails with `NO_LOCK` for that target. That is expected. A merge request may still merge, because in merge-request mode a missing lock passes when `main` has none either.
- Note the merge commit. In the lab, the first one was `03f1adec860a`.

The `manifests` pipeline on `main` now carries a manual job for each target, such as `build-bundle:target-a`. The next runbook starts there. [Build a bundle and write it to media](build-a-bundle-and-write-it-to-media.md) needs a merged lock. It also needs a person with the Maintainer role on `release`.

## If something goes wrong

The full list is on the [codes page](../06-reference/codes.md). These are the ones you meet most.

| Code | What it means | What to do |
|---|---|---|
| `NO_APPROVED_CONTENT` | A first lock has a unit that is not approved. | Pick one of the three ways in step 5. |
| `NO_LOCK` | `main` has no lock for a target yet. | Expected until the first lock merges. |
| `LOCK_STALE` | `check-lock` found the lock out of date. A plain owner merge request that adds a product fails this way. | Use the bot and `relock`. For a new product, see issue #223. |
| `BAD_CONFIG` | A server address in the job differs from `bot.json`. The bot stops before any network call. | Tell the admin. |
| `AMBIGUOUS` | Two approved RPMs share a name and version with different bytes. | Step 5. |

If the bot did not open a merge request, read its job log on `release`. The lab's `propose-locks` run took about 20 seconds. The bridge on `manifests` runs only when `PROMOTED_COMMIT` is 40 hex digits. Otherwise the schedule catches up at 06:10 UTC.

If you closed a bot merge request by hand and lost edits, make them again on a new run's branch. Leave the merge request open next time.
