# Read a vetting verdict

This runbook is for a reviewer of vetting results. Vetting re-checks every file that the [intake](../06-reference/glossary.md#intake) loaded into [quarantine](../06-reference/glossary.md#quarantine). It writes a [verdict](../06-reference/glossary.md#verdict) for each file. You read it, you learn what it means and you decide what to do next.

You do not need to know the tools. Each step says what you are looking at first.

**Scope:** Carries to production

**In the lab:** The vetting GitLab is vet-git01. Verdicts are in the project `supply-chain/bundles`, on the `vetting` branch. The catalog that vetting checks against is `supply-chain/catalog`. See [lab hosts](../06-reference/lab-hosts.md).

```mermaid
flowchart LR
  Q["Quarantine<br/>(loaded drop)"] --> V["Vetting job<br/>hourly"]
  CAT["Reviewed catalog<br/>(main)"] --> V
  V --> F["Verdict file<br/>vetting/DROP.json"]
  V --> I["Issue for each<br/>rejected item"]
  F --> R["You read it"]
  R -->|"passed, auto"| OK["Nothing to do"]
  R -->|"approval"| A["An approver looks"]
  R -->|"rejected or not-checkable"| D["You decide:<br/>fix and vet again"]
```

## When to use it

Use it after an import merges and you want to know if a file passed. Use it when an issue labelled `vetting-rejected` appears. Use it when an approver asks why an item needs a click.

## Before you start

**What the job does.** Every hour, vetting picks each drop that is `loaded` and has no verdict yet. It checks every item against the reviewed catalog. A record from the DMZ only says where to look. It never says if a file is good. Vetting writes one file, `vetting/<drop>.json`. It cannot move or release anything. A verdict is advice for the promote step.

**The three verdicts.** Each item gets one.

- `passed`: every check ran and passed.
- `rejected`: a check ran and failed. The item is blocked and never promotes.
- `not-checkable`: a pin or some evidence is missing, so vetting cannot tell. It never counts as `passed`.

A `rejected` or `not-checkable` item always has a code. The [codes page](../06-reference/codes.md) lists them all.

**The decision.** Each item also has a `decision` block. It says if the file may promote with no click (`auto`), needs a person (`approval`), or can never promote (`blocked`). Its `reasons` list says why.

**A fault is not a verdict.** A Nexus error, a full disk or a failed git push writes no verdict. The next run tries again.

In the lab, reading is always safe. Starting a vetting run is a change. See [Plan work around the quiet windows](plan-work-around-the-quiet-windows.md).

## 1. Open the verdict file

1. In vet-git01, open `supply-chain/bundles` and switch to the `vetting` branch.
2. Open `vetting/<drop>.json`. Pick the newest drop of the right kind, such as `drop-<yyyymmdd>-<n>-raw`.
3. Vetting runs at about :53 each hour. Look from about :55.

If the file is not there, the drop may be waiting. The job waits while a catalog change for the drop's products is still in an open import MR. It gives up after a week. See [Review an import and handle a reject](review-an-import-and-handle-a-reject.md).

## 2. Read the summary

`summary` counts the items that are `passed`, `rejected` and `not-checkable`. `drop_check` should read `passed`. If it says `failed`, the whole drop got one verdict and no items. The code is `MAP_CHANGED` or `BAD_MAP`. `MAP_CHANGED` means a file differs from `SHA256SUMS` or the ledger. `BAD_MAP` means a map file is malformed or missing, or a `content/` file is in no item. Stop and ask for either.

## 3. Find your item

`items` has one entry for each thing checked. Find yours by `path`. For a raw file, the path starts `content/raw/<product>/`. Read these fields:

- `verdict` and `code`.
- `catalog_match`: the catalog entry the file matched. It is `null` for every rejected item.
- `checks`: each check's result. The first is `malware-scan` and the last is `catalog-match`.
- `notes`: facts a reader should know.

## 4. Know what the verdict means

| You see | What it means | What to do |
|---|---|---|
| `passed` | The bytes match the reviewed pin, the scan found nothing, and the catalog names the file. | Check `decision`. `auto` needs nothing more. |
| `rejected` with `NOT_IN_CATALOG` | The catalog does not name this file. | Vetting may have run before the import MR merged. Merge it, then vet again. |
| `rejected` with `MALWARE_FOUND` | The malware scanner found a signature. | Read every hit before you judge. The false-positive rules are in [`ADDING.md`](../../catalog/ADDING.md), step 7. If unsure, stop and ask. |
| `rejected` with `HASH_MISMATCH` | A raw file's hash is not the catalog's pin. | The file does not hash to the catalog's pin. Do not promote. See the note below the table. |
| `not-checkable` with `NO_EVIDENCE` | The drop lacks the vendor's key, signature or index. Drops sent before the evidence change have none. | Send the entry again from the DMZ with `RESEND`. The new drop carries the evidence. |
| `not-checkable` with `NO_PIN` | The catalog entry pins no key, or no OpenShift package or image. | The catalog is at fault. Fix the entry by MR. |
| `not-checkable` with `NO_OFFLINE_CHECK` | The catalog pins no hash and the vendor signs nothing. Or a keyless signature needs the vendor's transparency log. | A person decides. The vulnerability database feed is always this and needs approval each week. |
| `not-checkable` with `SCAN_LIMIT` or `SCAN_UNREADABLE` | The scanner could not read all of the file. | This is not a false positive and cannot be waived. Stop and ask. |

> **Not yet proven.** The lab saw `HASH_MISMATCH` only with a deliberately wrong test file (see [vetting as built](../03-as-built/04-vetting-recheck.md)). Real causes are not recorded. The vendor may have changed the file. The enclave catalog's pin may be stale. The file may have changed on the way. Find out which before you act. A next step, such as a new pin and review, is not yet decided.

`not-checkable` is not a failure. Nothing was found wrong, so the item is not `rejected`. Vetting just could not judge it.

## 5. Read the decision

For an item that is not `blocked`, read `decision.reasons`. Common reasons:

- `NOT_CHECKABLE`: the verdict was not `passed`.
- `CRITICAL` or `HIGH_FIXABLE`: a serious finding has a fix available.
- `SECRET`: a secret was found in an image.

A Critical or High finding with no fix does not need approval. Approval itself is in [Approve and promote content](approve-and-promote-content.md).

## 6. Open the report page (images and RPMs)

1. On the `vetting` branch, open `reports/<drop>/index.html`.
2. Click **Download**. GitLab shows HTML as text, so you cannot read it in place.
3. Open the file in a browser. It works offline.

The page shows the software list, the findings by severity and the secret scan. The full lists are job artifacts, kept 30 days.

## 7. Follow up on a reject

Each rejected item gets one GitLab issue in the `vetting` project, with the label `vetting-rejected`. Close the issue when you have seen it. Do not remove its label or the `vet-key:` line in it. After you fix the cause, run the `vetting` pipeline on `main` with the variable `VET_AGAIN=<drop>`. The new verdict replaces the old one, and git keeps both.

## Check it worked

- The item you care about says `passed`, with a `catalog_match`.
- Its `decision` is `auto`, or an approver has seen the `approval` reasons.
- Every rejected item has an issue that someone has read.

## If something goes wrong

- **No verdict file.** See step 1. If the log shows `ERROR`, it is a fault. The next run tries again.
- **A verdict file says `not-checkable` for a whole old drop.** Expected for image and RPM drops from before the evidence change. Send the entries again.
- **`VET_AGAIN` skips a file.** A file that is already promoted is skipped, and the log says `PROMOTED <hex12> already approved; not re-vetted`.
- **A second hit after an exception.** If the scan finds a signature that is not on the list, the item is still `MALWARE_FOUND`. Stop and ask.
