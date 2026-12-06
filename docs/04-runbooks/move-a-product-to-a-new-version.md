# Move a product to a new version

This runbook is for a catalog reviewer. A vendor has shipped a newer release of a product the catalog carries. Renovate finds most of them, and a person edits the rest. The steps are in [`catalog/CHANGING.md`](../../catalog/CHANGING.md), part A.

**Scope:** Carries to production

**In the lab:** The catalog is `supply-chain/catalog` on dmz-git01. Renovate runs from `supply-chain/renovate`. See [lab hosts](../06-reference/lab-hosts.md).

```mermaid
flowchart TD
  V["Vendor ships a release"] --> Q{"Does Renovate watch it?"}
  Q -->|"yes"| R["Renovate opens an MR,<br/>a job measures it"]
  Q -->|"no"| H["You edit by hand"]
  R --> P["You review and merge"]
  H --> P
  P --> I["Import MR in the enclave"]
  I --> M["Bot MR or hand edit<br/>moves the manifest pin"]
```

## When to use it

- **Renovate opens the MR** for 13 products, daily at 15:00 UTC. See [Work Renovate's merge requests](work-renovate-merge-requests.md).
- **You edit by hand** for the rest: the AlmaLinux AppStream pair, oc-mirror, the OpenShift sets, the Snort rules and a new minor release such as AlmaLinux 10.3 to 10.4. Do the same when a Renovate MR fails or is missing. [`catalog/RENOVATE.md`](../../catalog/RENOVATE.md) has the full list.

For a missing product, use [Add a product to the catalog](add-a-product-to-the-catalog.md).

## Before you start

- Know the release's exact version, date and support end date.
- Set up as `CHANGING.md`, "Before you start", says.

## The decisions you make

- **Is it old enough?** Wait until it is 14 days old. A security fix may go sooner if the MR names its advisory.
- **Is `support_end` right?** Use the vendor's policy.
- **Is a dependency missing?** Add any package the closure check names.
- **Are licence and key unchanged?** Get a second source for a new key.
- **Is it a major release?** A `renovate/major-...` MR needs a person to decide, after reading the upgrade notes.
- **Is it bootc?** It moves only inside its stream, so 10.4 is a hand edit.

## The path

1. Open the Renovate MR, or find the release by hand (`CHANGING.md`, steps 1 to 4).
2. Merge the DMZ MR. This starts an acquire run.
3. Merge the import MR in the enclave (step 8).
4. Move the manifest pin. Merge the bot's MR, or the owner edits the pin (steps 9 and 10).

> **Not yet proven.** Renovate MRs !43 and !44, for gitlab-ee 19.6.2, went through acquire and import on 2026-12-04. No bump has gone through the manifest bot. No major MR has happened live. The gitlab-runner move to 19.6.1 used the hand route.

## Check it worked

- Both MRs are merged and the verdict is `passed`. See [Read a vetting verdict](read-a-vetting-verdict.md).
- The `supply-chain/manifests` `main` pipeline is green.

## If something goes wrong

- **`PINNED_NOT_IN_CATALOG`.** A manifest pins the old version. Move it.
- **A retried acquire job fails.** Start a new pipeline.
- **The import MR is missing or refused.** See [Review an import and handle a reject](review-an-import-and-handle-a-reject.md).
- **Other symptoms.** See the table at the end of `CHANGING.md`.
