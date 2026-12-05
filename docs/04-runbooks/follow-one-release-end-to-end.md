# Follow one release end to end

**Scope:** Carries to production. The path is the same in production, and each stage has its own runbook.

**In the lab:** The walk uses the lab's hosts and the bundle `target-a-2026.12-1`. See [lab hosts](../06-reference/lab-hosts.md).

This page is for anyone new who wants to see the whole path work once. It follows one real release, GitLab EE 19.6.2, from the vendor to target A. At each stage it says who or what acted and what they looked at. It also names the record they left and the runbook for that stage.

The release is a vendor update. The catalog held 19.6.1, and 19.6.2 came as two items: an RPM package and a container image. Every time below is UTC on 2026-12-04. The walk is also the deck's worked example, and the screenshots come from that day.

## The whole walk

```mermaid
flowchart LR
  V["Vendor release<br/>GitLab EE 19.6.2"]
  subgraph DMZ["DMZ"]
    S1["1 Renovate bot<br/>MR !43 and !44"]
    S2["2 Acquire<br/>runs 235 and 236"]
  end
  subgraph VET["Vetting enclave"]
    S3["3 Intake<br/>three drops loaded"]
    S4["4 Vetting<br/>import MR !48 and !49"]
    S5["5 Promotion<br/>jobs 1430 and 1454"]
    S6["6 Manifests<br/>owner MR !19, check-lock"]
    S7["7 Bundle<br/>target-a-2026.12-1"]
  end
  subgraph TA["Target A"]
    S8["8 Import<br/>tgta-import01"]
    P["Pilots check<br/>the RPM and the image"]
  end
  V --> S1
  S1 -->|"a person merges"| S2
  S2 -->|"crossing 1, write only"| S3
  S3 --> S4
  S4 --> S5
  S5 -->|"approved items only"| S6
  S6 -->|"a person merges the lock"| S7
  S7 -->|"crossing 2, media"| S8
  S8 --> P
  X["Not done: install on the pilots<br/>Not done: signed chain (Phase 2)"]
  P -.-> X
  classDef pending stroke-dasharray: 5 5
  class X pending
```

*Solid arrows are what ran on 2026-12-04. The dashed box is what the walk did not do. See "What the walk did not prove".*

At every stage, a person or a written rule decides before anything moves on.

## When to use it

Use it to learn the path before you work on any stage. It also helps when you explain the program to someone else. And it helps when a stage fails and you want to see what came before.

This page does not replace the stage runbooks. It tells the story, and each stage links to the page that has the steps.

## Before you start

- Read [the overview of the as-built pages](../03-as-built/README.md) if you do not know the three zones. The zones are the DMZ, the vetting enclave and target A.
- Know the terms you see: a [drop](../06-reference/glossary.md#drop) is a sealed folder of files, and a [bundle](../06-reference/glossary.md#bundle) is what a target imports.
- Plan to read, not to run. This page needs no login. If you later run a stage, keep out of the lab's quiet windows, as [the planning runbook](plan-work-around-the-quiet-windows.md) says.

## Stage 1: the catalog proposes the change

**Who acted.** [Renovate](../06-reference/glossary.md#renovate), a bot that runs once a day on the DMZ's GitLab. A finisher job then measured the new items.

**What it looked at.** Upstream for new versions of the products the catalog watches. It found GitLab EE 19.6.2.

**What it left.** Pipeline 321 opened two DMZ merge requests into the catalog's `main`. Merge request !43 was the RPM, and !44 was the image. The diff shows the version change and a new measured size. The finisher's note lists what a person still checks. That is the support end date, the licence and the signing key.

A person merged !43 at 13:11. !44 then conflicted on the shared sizing files. Ticking the rebase box made Renovate rebase and measure it again, and it merged at 13:31.

![Merge request !43 shows the version and size lines changed in the GitLab EE RPM entry](../presentation/img/s5-mr43-changes-inset.png)

**Runbook:** [Work Renovate's merge requests](work-renovate-merge-requests.md). **As-built:** [page 01](../03-as-built/01-control-plane.md).

## Stage 2: the DMZ fetches it

**Who acted.** The acquire pipeline on the DMZ. Merging the change starts it. Every job runs in a fresh container.

**What it looked at.** The vendor's own proof. For the RPM, it checked the vendor's signature. The image was pulled by its digest, because the vendor does not sign it.

**What it left.** Acquire runs 235 and 236 sealed the drops. The RPM drop is `drop-20261204-235-rpm`, with 8 files and 1.05 GiB. The log also shows two lines that skip items. The old runner packages were already sent, so nothing is sent twice.

![The acquire-rpm job log ends with the drop sealed and its ledger entry recorded](../presentation/img/s5-acquire-rpm-log-inset.png)

**Runbook:** [Run and check a DMZ acquisition](run-and-check-a-dmz-acquisition.md). This stage runs by itself once a person merges the catalog change. **As-built:** [page 02](../03-as-built/02-dmz-acquire.md).

## Stage 3: the first crossing and the intake

**Who acted.** The DMZ pushed each drop through a door that can only add files. Then the intake job on vet-git01 loaded them.

**What it looked at.** Each file against the drop's seal. It also checks that no extra file is present. One bad file refuses the whole drop.

**What it left.** Three sealed drops waited in the intake area: the catalog, the vendor feeds and the RPM. The intake log shows all three loaded at 13:23:47. The loaded RPM drop then waits in quarantine, and nothing installs from there.

![The intake area lists three drops named drop-20261204-235 for the catalog, the feed and the RPM](../presentation/img/s5-intake-raw-inset.png)

![The intake log shows the catalog, feed and rpm drops loaded, then the job succeeded](../presentation/img/s5-intake-drop-log-inset.png)

**Runbook:** [Review an import and handle a reject](review-an-import-and-handle-a-reject.md). **As-built:** [page 03](../03-as-built/03-crossing-1-and-intake.md).

## Stage 4: vetting checks it again

**Who acted.** The vetting job on vet-git01. Import merge requests !48 and !49 were merged and started vetting, in pipelines 1412 and 1437. !48 is the catalog change, now reviewed again on the inside.

**What it looked at.** The vendor's signature again, with the key pinned in the catalog. It also ran a malware scan and a match against the reviewed catalog. Then came a bill of materials with a vulnerability scan, and a secret scan.

**What it left.** A record for each file. For the RPM drop, the log says 1 passed, 0 rejected and 2 not-checkable. The two are repo metadata files with no vendor signature. Three items waited for a person.

![The import merge request !48 text names the DMZ catalog commit and the renovate commits](../presentation/img/s5-import-mr48-inset.png)

![The vet-drops log for the RPM drop shows 1 passed, 0 rejected and 2 not-checkable](../presentation/img/s5-vet-drops-rpm-inset.png)

**Runbook:** [Read a vetting verdict](read-a-vetting-verdict.md). **As-built:** [page 04](../03-as-built/04-vetting-recheck.md).

## Stage 5: promotion, where a person decides

**Who acted.** Rules in Git decided what waits. Then a named person approved.

**What they looked at.** The RPM waited on 35 Critical and 549 High findings that have a fix. The last version had 37 and 509. Approve job 1430 moved it at 13:58, with `PROMOTION_SKIP` naming the other waiting items.

The image waited on `NOT_CHECKABLE`, `CRITICAL` 17, `HIGH_FIXABLE` 107 and `SECRET` 21. The secret hits are built-in SSH host keys and test strings. Joe approved the image in job 1454, for the lab only, so the walk could finish.

**What it left.** A promotion decision for each item. The job checks who approved against a file in Git, and only the approved item moves.

![The promote-auto log says the gitlab-ee-rpm file needs a person because of critical and fixable high findings](../presentation/img/s5-promote-auto-rpm-inset.png)

![The approve-promotion log shows the gitlab-ee-rpm file promoted](../presentation/img/s5-approve-rpm-log-inset.png)

**Runbook:** [Approve and promote content](approve-and-promote-content.md). **As-built:** [page 07](../03-as-built/07-promote.md).

## Stage 6: the target's lock

**Who acted.** The [manifest bot](../06-reference/glossary.md#manifest-bot), then the target's owner.

**What it looked at.** Target A's manifest. GitLab EE was not in it yet, so the bot said `target-a nothing to change`.

**What it left.** The owner opened merge request !19, which adds both entries. The lock was built by hand, with the bot's own resolver code. The `check-lock` job re-resolved every entry, and it passed in 3 seconds. Then a person merged it.

The by-hand lock is a gap. A supported owner path is issue [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223).

![Merge request !19 adds a lock entry for the gitlab-ee-rpm catalog item, pinned at 19.6.2](../presentation/img/s5-lock-mr19-entry-inset.png)

![The check-lock job log lists the commits it matched and ends with the job succeeded](../presentation/img/s5-check-lock-log-inset.png)

**Runbook:** [Review the manifest bot's merge request and lock a target](review-the-manifest-bot-mr-and-lock-a-target.md). To add a product the lock does not know, see [Add a product to the catalog](add-a-product-to-the-catalog.md). **As-built:** [page 01](../03-as-built/01-control-plane.md) and [page 08](../03-as-built/08-bundle-build.md).

## Stage 7: the bundle is built and written to media

**Who acted.** A person started release pipeline 1456. Build job 1483 sealed the bundle `target-a-2026.12-1`. A person then played the media job.

**What it looked at.** Only what target A's merged lock names. Before it sealed the bundle, the build proved that the target can install every package with nothing else. That is the closure check.

**What it left.** The bundle's own page lists the commits it was built from. The media write copied 293 files and 10.3 GB, and `sha256sum -c` passed on the media. A custody log records each move of the media.

Two things went wrong, and they are worth knowing. The first media job, 1484, failed with `BAD_NAME` because `BUNDLE` was empty. Its retry, 1485, kept the empty variable. Playing job 1469 with `BUNDLE` set worked, at 16:31.

![The bundle page has a Built from table that lists the lock commit, the catalog commit and pipeline 1456](../presentation/img/s5-bundle-built-from-inset.png)

![The write-media log says the build record shows target-a-2026.12-1 is sealed, then 293 files copied](../presentation/img/s5-write-media-log-inset.png)

**Runbook:** [Build a bundle and write it to media](build-a-bundle-and-write-it-to-media.md). **As-built:** [page 08](../03-as-built/08-bundle-build.md).

## Stage 8: target A imports it, and the pilots check it

**Who acted.** The import station's `import-bundle` command on tgta-import01. Then the two pilots.

**What it looked at.** It verified the bundle first. Then it loaded it, ran the closure check and committed. The import is all or nothing.

**What it left.** The import ran from 16:32:56 to 16:44:56. It ended with `imported` and the counts 293 files, 5 repos, 118 RPMs and 4 images. The log shows the steps `VERIFY`, `LOAD`, `CLOSURE` and `COMMIT`. The closure check printed `ok` with no problems.

The [pilots](../06-reference/glossary.md#pilot) only read. tgta-pilot01 downloaded the GitLab EE 19.6.2 RPM from target A's local store. Its SHA-256 matched the vetted record, and `rpmkeys --checksig` passed in a private rpm database, as non-root. tgta-pilot02 inspected the image by digest, and it matched the lock.

![The import terminal on tgta-import01 shows the verify, load, closure and commit steps, then result imported](../presentation/img/s5-import-terminal-inset.png)

**Runbooks:** [Import a bundle at a target](import-a-bundle-at-a-target.md), then [Patch a dnf host](patch-a-dnf-host.md) and [Pull an approved image](pull-an-approved-image.md). To trace a file back to its vendor, see [Walk the Gate 1 chain by hand](gate-1-trace.md). **As-built:** [page 06](../03-as-built/06-target-a-store.md) and [page 09](../03-as-built/09-pilots-and-gate-1.md).

## What the walk did not prove

Read the walk as one good run, not as a full proof. These are its limits, from the as-built pages.

- **GitLab EE 19.6.2 was not installed on a pilot.** Joe chose not to. The pilots only checked the downloaded RPM and the image digest.
- **The image was approved for the lab only.** It had open findings, and Joe approved it so the walk could finish. That is not a safety rating.
- **The lock was built by hand.** The bot cannot add a new product for an owner ([#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223)). The `check-lock` job still checked it.
- **The chain is not signed.** A hash match shows that records agree. It does not show who wrote them. Signing is Phase 2 work.
- **It was one product, one target and one day.** Only target A took part, with one package-mode pilot and one image-mode pilot.
- **No Gate 1 walk of this release is recorded.** [Page 09](../03-as-built/09-pilots-and-gate-1.md) records the Gate 1 walk of 2026-11-30 only.
- **Two bot steps are still unproven.** Issue [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151) needs the owner's edit plus `relock` on a live merge request. It also needs a bump with no hand steps. It carries into Phase 2.

## Check it worked

You have followed the walk when you can answer these from the records, without guessing.

- Which two merge requests did Renovate open, and which runs sealed their drops? The answer is !43 and !44, and acquire runs 235 and 236.
- Who decided that the image could move on? Joe approved it in job 1454, for the lab only.
- Which bundle carried the release, and when did target A finish importing it? It was `target-a-2026.12-1`, imported at 16:44:56 UTC.
- What did the pilots prove, and what did they not? They checked a hash and a digest. They installed nothing.

To see a stage for yourself, open the as-built page linked under it. Each one has a proofs section with the live results.

## If something goes wrong

The walk itself is read only. If a stage fails in your own run, find the stage here, then use its runbook.

- **A merge request conflicts.** This happened with !44. Tick the rebase box and Renovate rebases it and measures it again.
- **A drop is not loaded.** One bad or missing file refuses the whole drop. See the intake runbook in stage 3.
- **An item waits for a person.** That is the rules working. Read the verdict, then decide. See stages 4 and 5.
- **The bot says `nothing to change` for a new product.** The product is not in the manifest yet. Stage 6 shows what was done, and #223 is the open gap.
- **A media job fails with `BAD_NAME`.** The `BUNDLE` variable was empty. Play a fresh manual job with the variable set. A retry keeps the old variables.
- **A job fails near the top of an hour or at night.** It may have met a quiet window. See [Plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- **You cannot find a GPG key.** The keys live at `raw/<bundle>/gpg-keys/` on target A's raw-hosted store, not under `bundles/`.
