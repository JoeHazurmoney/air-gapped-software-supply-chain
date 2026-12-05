# Add a product to the catalog

This runbook is for a catalog reviewer. It shows the path for a product that the [catalog](../06-reference/glossary.md#catalog) does not carry yet, and the decisions you make. The commands are in [`catalog/ADDING.md`](../../catalog/ADDING.md). This page does not copy them.

**Scope:** Carries to production

**In the lab:** The catalog is `supply-chain/catalog` on dmz-git01 (the DMZ) and on vet-git01 (the enclave). The shell host is the PXE VM. See [lab hosts](../06-reference/lab-hosts.md).

```mermaid
flowchart LR
  A["Decide it belongs"] --> B["Write and pin the entry"]
  B --> C["MR in the DMZ catalog"]
  C -->|"merge starts acquire"| D["Import MR in the enclave"]
  D -->|"merge"| E["Vetting verdict"]
  E -->|"passed"| F["Owner adds it to a manifest"]
  E -->|"rejected"| G["Fix or add an exception"]
  G --> C
```

## When to use it

Use it when a system needs a product with no entry in `catalog/entries/`. For a new version of a product you have, use [Move a product to a new version](move-a-product-to-a-new-version.md).

## Before you start

- Get a shell on the PXE VM and a browser that reaches both GitLabs. `ADDING.md` lists how.
- In production, two people share the work. The one who writes the MR does not merge it.

## 1. Decide it belongs

Write five short answers for the MR.

- **Need:** which system uses it?
- **Licence:** an SPDX expression.
- **Owner:** `supply-chain`, unless a team owns it.
- **Proof:** how the vendor proves the file. This picks `verification.method`.
- **Size:** a drop must stay under 25 GiB.

## 2. Write the entry and merge it in the DMZ

Copy the closest entry of the same kind. For a raw file, `catalog/tools/pin_raw.py` fills the hash and size. Then push a branch and merge the MR. The merge starts an acquire run. See `ADDING.md`, steps 2 to 4.

> **Not yet proven.** The lab ran this path for one raw file, the Snort 3 community rules. [`catalog/CHANGING.md`](../../catalog/CHANGING.md), part B, is not run for an RPM, an image or an OpenShift product.

## 3. Review the import MR

A job opens an MR in the enclave's catalog. Check that your entry is in the diff, and its `url` and hash are right. If none appears, see [Review an import and handle a reject](review-an-import-and-handle-a-reject.md).

## 4. Read the verdict

Vetting records a verdict. See [Read a vetting verdict](read-a-vetting-verdict.md). Only a malware false positive means editing the entry again. `ADDING.md`, step 7, sets the rules.

## 5. Use it on a system

The system's owner adds `- catalog: <id>` to its manifest by MR (`CHANGING.md`, steps 9 and 10).

## Check it worked

- Both MRs are merged, and the file's verdict is `passed`.
- The manifest of the system that needs it lists the product.

## If something goes wrong

`ADDING.md` ends with a table of symptoms. Common ones:

- **`FLOATING`.** The `url` has no version. Add `latest_url_reason`.
- **No import MR.** Wait until about :25 after the acquire run.
- **`NOT_IN_CATALOG`.** Vetting ran before the import merged. Merge it, then vet again.
