# Work Renovate's merge requests

**Scope:** Carries to production

**In the lab:** The catalog is `supply-chain/catalog` on dmz-git01, and the schedule project is `supply-chain/renovate`. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for the person who reviews the DMZ catalog. Renovate opens merge requests (MRs) there when a vendor ships a newer release. You read each one and decide.

The design is in [`catalog/RENOVATE.md`](../../catalog/RENOVATE.md). That page says what Renovate can find, and every limit. This page says what to do, day to day.

In the lab, the catalog is `supply-chain/catalog` on dmz-git01. Renovate's MRs carry the label `renovate` and come from `renovate-bot`.

To see where your merge fits, read [the whole flow as a diagram](../07-roadmap/05-renovate-trade-study.md#the-decided-shape).

## When to use it

Use it each day Renovate has opened merge requests in the catalog. Use it too when an MR has waited, when a major release arrives, or when Renovate stops updating an MR.

## Before you start

- You need access to the catalog on dmz-git01. Renovate's MRs carry the label `renovate`.
- Know the rules in [`catalog/RENOVATE.md`](../../catalog/RENOVATE.md). It lists what Renovate can find and every limit.
- Keep out of the quiet window (01:40 to 02:35 UTC) if you run Renovate by hand.

## What to expect

- **One MR per product.** The branch is `renovate/<entry id>`, such as `renovate/gitlab-ee-image`.
- **A second MR for a major release.** If a new major version ships, such as GitLab 20.0, it gets its own MR on `renovate/major-<entry id>`. So you can take 19.6.3 now and leave 20.0 for later.
- **The MR moves up by itself.** If a newer release ships while the MR waits, Renovate rebuilds the same branch with the newer version. You don't get a pile of MRs. The title and the table change to the new version.
- **The finishing job runs after Renovate.** Each run it measures the release again and commits the size, digest and checksum. Then it comments with what you still do. The comment starts `FINISH done <entry id>`.
- **At most 5 Renovate MRs are open at once.** Major MRs count too. The rest wait for a later run.

Renovate runs every day at 15:00 UTC.

## Daily: review the open MRs

1. Open the catalog's merge requests and filter by the label `renovate`.
2. For each MR, find the latest `FINISH done` comment. Check that it names the same version as the MR title. If the version moved since the comment, wait for the next run.
3. Work the MR with the nine steps in [Work a Renovate MR](../../catalog/RENOVATE.md#work-a-renovate-mr). They cover the 14-day rule, the diff, `support_end`, missing dependencies, the licence and the key.
4. Merge it when the pipeline is green and the release is old enough. The merge starts the acquire run.

**The 14-day rule.** Merge a version bump only when the vendor's release is at least 14 days old. A security fix may go sooner if you name its advisory in an MR comment.

## An MR that has waited a while

This is normal. Leave it open if the release is too new, or you aren't ready.

- Each day a newer release ships, the same MR moves up to it. The finishing job measures it again in the same run.
- The release date to check is the one for the version the MR names **now**. If the MR moved up yesterday, its 14 days start from that release.
- If releases ship often, the MR may never name a version that is 14 days old. Then you have two choices. You can merge an older version by hand, through [`CHANGING.md`](../../catalog/CHANGING.md). Or you can wait for a quiet spell. Phase 2 story [#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219) will make Renovate wait for you.

## A major release

A major MR has a title like `update ... to v20` and a branch starting `renovate/major-`.

1. Read the vendor's upgrade notes. Look for a required stop on the way, such as "upgrade to 19.11 first".
2. Decide whether the targets are ready for it. A major release can change how the product is set up.
3. Then pick one:
   - **Take it now.** Work it like any other MR. After the merge, Renovate closes the other MR for that product on its next run, because the old line is no longer in use.
   - **Not yet, but later.** Leave it open. It moves up to each newer release of that major line.
   - **Not this major at all.** Close it without merging. Renovate then won't propose any release of that major line again. You still get patches for the line you're on. If you later move to that major by hand, Renovate starts proposing its patches.

If you merge the patch MR first, the major MR is rebuilt on top of it. That's expected.

## Renovate stopped updating an MR

A person's commit on a Renovate branch stops Renovate from touching it. It won't move the MR up to newer releases, and it won't fix conflicts.

**How to tell.** The MR sits behind `main`, or shows a conflict. A newer release has shipped, but the MR still names the old one. The commit list shows a commit from someone other than `renovate-bot` or `catalog-finisher`.

The finishing job's commits don't count, because the config tells Renovate to ignore them (`gitIgnoredAuthors`).

**What to do.** Pick one:

- **Keep your change.** Finish the MR yourself: rebase it on `main` by hand, wait for a green pipeline, and merge. Use this when your commit adds something the release needs, such as a missing dependency.
- **Hand it back.** Tick the box "If you want to rebase/retry this MR, check this box" in the MR description. On its next run, Renovate rebuilds the branch from `main` and **drops your commits**. The finishing job then measures it again. Run Renovate now (below) to avoid waiting a day.

## You don't want an update

Close the MR without merging. Nothing is acquired.

- **For a patch or minor update,** Renovate skips only that version. When a newer one ships, it opens a new MR.
- **For a major update,** Renovate skips the whole major line, as above.
- **To stop watching a product for good,** remove it from Renovate's config by a GitHub pull request. See "Add a product to Renovate's watch list" in [`RENOVATE.md`](../../catalog/RENOVATE.md), in reverse.

## Run Renovate now

Use this after you tick a rebase box, or to test a change.

1. Check the time. Don't run it in a quiet window (01:40 to 02:35 UTC), or across the 02:00 acquire run.
2. Open the `supply-chain/renovate` project on dmz-git01.
3. Go to **Build, Pipeline schedules**, and press **Play** on the daily schedule. Or use **Build, Pipelines, Run pipeline** on `main`.
4. Wait for both jobs, `renovate` and then `finish-bumps`. Each takes about a minute.
5. Check the MR again. Look for a new `FINISH done` comment.

A manual run once ignored a base-branch setting ([#212](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/212)). The daily schedule is the tested path.

## Check it worked

An MR is done when you merge it or close it on purpose. A merge starts the acquire run. A closed MR acquires nothing.

After a manual run, look for a new `FINISH done` comment on the MR.

## If something goes wrong

| What you see | What it means | What to do |
| --- | --- | --- |
| `FINISH FAILED <id>` | The finishing job couldn't measure the release. The reason follows. | Read the reason. The next run tries again. If it fails twice, change the entry by hand with [`CHANGING.md`](../../catalog/CHANGING.md). |
| `FINISH skipped renovate/<name>: no entry` | The branch name doesn't match a catalog entry. | Check the entry's `groupSlug` in the config. It must equal the entry id. |
| `CLOSURE_MISSING` in the comment | The new release needs a package the catalog doesn't carry. | Add it, as step 5 of [Work a Renovate MR](../../catalog/RENOVATE.md#work-a-renovate-mr) says. This is your own commit, so finish the MR yourself. |
| The MR title ends in `- abandoned` | Renovate wanted to close it, but a person's commit is on the branch. So it left it open. | Close it, or finish and merge it yourself. |
| No MR, though a release shipped | The product isn't watched, the 5-MR limit is full, or you closed that version before. | Check the coverage table in [`RENOVATE.md`](../../catalog/RENOVATE.md#what-renovate-can-find). |

## Where this comes from

Renovate's behaviour here is from its own documentation: [Updating and rebasing branches](https://docs.renovatebot.com/updating-rebasing/), [Pull requests](https://docs.renovatebot.com/key-concepts/pull-requests/) and the [`separateMajorMinor`](https://docs.renovatebot.com/configuration-options/#separatemajorminor) option. The lab's config is `lab/seed/dmz-catalog/renovate.json`.

The lab has seen a waiting MR and a blocked branch live, on gitlab-ee 19.6.2 (MRs !43 and !44, 2026-12-04). A major MR hasn't happened live yet. The finishing job's tests cover its branch name.
