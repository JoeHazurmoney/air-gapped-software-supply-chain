# Approve and promote content

**Scope:** Carries to production

**In the lab:** The steps use the lab's vetting host vet-git01, the project `supply-chain/vetting`, and the Nexus store on vet-store01. `root` is the only approver, and it stands in for a named member of the vetting team. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for an approver. Vetting has judged each item in a drop. Some items move by themselves. Others wait for one person to click. You read what waits, decide, and approve or refuse. An approved item moves from [quarantine](../06-reference/glossary.md#quarantine) into the [approved store](../06-reference/glossary.md#approved-store). Only approved content can reach a bundle.

The design on [page 07](../03-as-built/07-promote.md) explains why vetting and [promotion](../06-reference/glossary.md#promote) run under separate identities.

```mermaid
flowchart LR
  V["vet-drops<br/>writes a verdict and a decision<br/>per item"] --> PA["promote-auto<br/>moves the auto items"]
  PA -->|"auto"| AR[("approved store")]
  PA -->|"approval"| W["waiting.json<br/>the items that need you"]
  PA --> FU["follow-up<br/>starts a child pipeline"]
  FU --> CH["child pipeline"]
  W --> AP{"Approver reads<br/>the WAITING lines"}
  CH --> AP
  AP -->|"approve-promotion"| AR
  AP -->|"refuse-promotion"| RF["stays in quarantine for 30 days<br/>refusal entry written"]
  AR --> MB["propose-manifests-*<br/>tells supply-chain/manifests"]
```

## When to use it

Use it when a vetting pipeline has finished and its `promote-auto` log shows `WAITING` lines. Each needs a person.

An item needs you when its decision is `approval`. Usual reasons are a Critical or High finding with a fix, or a secret found in an image. A check that could not run to the end is another. An OpenShift set always needs you. A `blocked` item never moves, and you cannot approve it.

If nothing waits, the child pipeline holds one job, `nothing-to-do`, and you have no work.

## Before you start

- Be an approver. Your login must be in `promotion.json` on the vetting project's `main`. In the lab that is `root` alone. If you are not on the list, the job stops with `NOT_AN_APPROVER` and nothing moves.
- You also need the Maintainer role on the vetting project, because only a Maintainer can play a manual job on the protected `main` branch. The list then decides whether it works.
- Read the verdict first. [Read a vetting verdict](read-a-vetting-verdict.md) shows how to open the reviewer page for each item.
- Plan the time. Promotion changes the Nexus store on the vetting hosts. In the lab, keep out of the quiet windows. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- `approve-promotion` takes every item in `waiting.json`. That list covers all vetted drops, not only the one you came for. Decide which other items to leave alone (step 2).

> **Not yet proven.** In production, two people should approve, using GitLab protected environments with required approvers. The lab's GitLab Community Edition has neither, so the lab checks a list and a Maintainer role. A Maintainer can still merge a change to `promotion.json`. Do not read the lab's gate as a two-person control.

## Step 1: read what waits

1. Open the vetting pipeline and read the `promote-auto` job log.
2. Each `WAITING` line names an item by 12 hex digits, its kind, and the reasons.
3. For each item, open its reviewer page and read the findings.

The reasons you may see are `NOT_CHECKABLE`, `ANALYSIS_FAILED`, `NOT_ANALYSED`, `CRITICAL`, `HIGH_FIXABLE`, `SECRET`, `OS_NOT_COVERED`, `VULN_DB_OLD` and `EXCEPTIONS_PROBLEM`. A Critical or High finding with no fix adds no reason. The lab saw one real case. A GitLab package had Critical and High findings with a fix, in libraries bundled inside it. A person held it, read the findings, then approved it for the lab only.

## Step 2: choose what to leave alone

The approve job moves everything on the list. To leave items out, set the variable `PROMOTION_SKIP` when you play the job. Give it the 12 hex digits of each item to skip, separated by spaces. Read the list again on the day you click, because a new feed drop adds items.

The lab used this on job 742 and job 1430, so that only one set or package moved. The sources do not show where on the screen the variable is entered.

## Step 3: approve or refuse

1. Open the child pipeline. It is started by the `follow-up` job of the vetting pipeline.
2. Click `approve-promotion` to move the items on the list. Click `refuse-promotion` to refuse them.
3. Read the job log.

The job asks GitLab who started it, through its own API call, and does not trust the job's variables. If `GITLAB_USER_LOGIN` or `GITLAB_USER_ID` is set and differs, the job stops with `APPROVER_MISMATCH`.

The record then names you, with your login and id, and the pipeline and job. That is the approval on record.

Not clicking is the same as refusing, except that no refusal entry is written. A refused item stays in quarantine for the review window, 30 days by default. The hourly run then deletes it and logs `PURGED`. An approval nobody clicks never expires.

## Step 4: OpenShift sets

An OpenShift set moves only on a click, and it moves whole. The job mirrors the set into the approved registry with [oc-mirror](../06-reference/glossary.md#oc-mirror) and checks every image by digest. Only then does it write the set's files and delete the quarantine copies. The lab's proof run took 2 minutes 44 seconds.

The job needs about 10 GiB of free `/tmp`. A set that was only partly pushed goes to a new folder, `ocp/<set12>-r<n>`, on the retry. The old folder stays as `ORPHAN`.

Clearing an `ORPHAN` folder is an admin job. It was done once live. Joe approved the removal, and the 14 components were deleted through the Nexus API (page 07). No written procedure exists. Do not delete from the approved store without an admin.

## Check it worked

Read the approve job's log.

- `PROMOTED` lines name each item that moved. `ALREADY_APPROVED` and `KEEP` are normal. `KEEP` means another drop that is not vetted yet lists the same file, so the quarantine copy stays.
- `REFUSED` lines name the items you refused.
- The job exits 0.

A `PROMOTED` line may end with a note about the 02:25 UTC cleanup. The quarantine registry can still serve the digest until then. That is no fault.

Then check that the manifests project was told. The child's `propose-manifests-auto` or `propose-manifests-approved` job starts a pipeline in `supply-chain/manifests`. It passes `PROMOTED_COMMIT`, which is the index commit. If you approved nothing, the value arrives as the literal text `$PROMOTED_COMMIT`. The manifests project then skips the bridge. The bot still runs at 06:10 UTC each day.

Next: [Review the manifest bot's merge request and lock a target](review-the-manifest-bot-mr-and-lock-a-target.md) starts when the bot has opened a merge request.

## If something goes wrong

These are the codes an approver meets most. The [codes page](../06-reference/codes.md) has the full list.

| Code | What it means | What to do |
|---|---|---|
| `NOT_AN_APPROVER` | You are not in `promotion.json`. Nothing moved. | Ask the owner of the approver list. In the lab, that is a change to `promotion_approvers` in the inventory, then a seed merge request. |
| `APPROVER_MISMATCH` | A job variable named another user than GitLab's API did. Nothing moved. | The sources say only that nothing moves. This is a reading, not a source rule: remove the variable and play the job again as yourself. |
| `STALE` | The item's record changed after the list was made. You did not approve what is there now. Nothing moves. | Re-vet the drop with `VET_AGAIN=<drop>` to offer the item again. |
| `NOT_PROMOTABLE` | The record is not allowed to move, or a stored record differs. | Read the detail. Ask the admin. |
| `READBACK_MISMATCH`, `HASH_MISMATCH` | The copy did not read back right. Nothing was deleted. | Run the job again. If it repeats, tell the admin. |
| `BAD_CONFIG` | A setting is wrong, or GitLab named no user. The job failed closed. | Tell the admin. |

A fault in one item stops that item only. The job exits 1 at the end, and the next run tries it again. A child made after a failed `promote-auto` has dead buttons, because their `needs` job failed. They work in the next pipeline.

A re-vet can't read a file that was purged. Send the drop again from the DMZ first, which loads the bytes again.

A re-vet skips files that are already promoted. A promoted image or OpenShift archive still fails a re-vet with a 404 ([#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143)).
