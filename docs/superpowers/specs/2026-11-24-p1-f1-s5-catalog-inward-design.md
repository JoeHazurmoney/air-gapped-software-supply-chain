# P1-F1-S5: the catalog travels inward (design)

- **Issue:** [#56](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/56). **Branch:** `56-p1-f1-s5-catalog-inward`, stacked on `50-scope-secrets` → `51-ocp-record-archives` → `p1-f2-s8-changed`. Worktree `Documents\claude-code\asc-56-catalog-inward`.
- **Status:** approved by Joe, 2026-11-24.
- **Feature note:** P1-F1 Control plane (vault). With P1-F1-S7 (#16), it finishes P1-F1.

## Why
The DMZ catalog decides what gets acquired. The vetting enclave's catalog decides what may be promoted. Today a person carries each change across by hand (`CHANGING.md` step 8): make a patch, clone, apply, push, open an MR. It's slow and easy to get wrong. A tampered upstream catalog must still not be able to get software approved. So the change must arrive by the same one-way path as the content, and a person must review it before it counts.

## Goals
1. Each new DMZ catalog commit crosses in its own drop, as a `git bundle`.
2. In the enclave, a job turns it into an MR on vet-git01's `catalog`. A person reviews and merges it. Nothing counts until then.
3. Nothing flows back out of the enclave (AC4). This design adds no outbound path.

## Non-goals
- The vetting catalog match itself (P1-F4-S3).
- Changing how the DMZ catalog is reviewed.
- Merging automatically. The person's merge is the control.

## Anti-goals
- An older catalog crossing late and quietly undoing a newer one.
- The enclave's catalog drifting from the DMZ's without anyone seeing it.

## Decided by Joe (2026-11-24)
- **Its own drop kind,** `drop-<yyyymmdd>-<iid>-catalog`, sent only when the catalog commit is new. S8's ledger skips it like any pin.

## Approaches (what the MR contains)
1. **Copy the DMZ's `catalog/` tree into the enclave's (chosen, Claude's call).** The import job checks out the bundle's commit, replaces vet's `catalog/` folder with it on a new branch, and opens the MR. The two repos have different CI files and histories (`lab/seed/dmz-catalog` and `lab/seed/catalog`), so only the `catalog/` folder is shared. The MR's diff is exactly what changed, and any enclave-only edit shows up as a diff too.
2. **Merge the DMZ history into the enclave's.** The histories are unrelated, so the first merge would be the whole repo. It would also import the DMZ's CI file.
3. **Apply the last commit as a patch,** as step 8 does by hand. It breaks if a crossing is missed, and it hides drift.

## Design
### DMZ side (acquire pipeline)
- A new job, `acquire-catalog`, in the acquire stage. It has the catalog checked out at the run's commit, as the other jobs do; the clone must be full depth, for `git bundle`.
- **Its pin is the catalog commit.** If the `sent` ledger has it, the job prints `NOTHING NEW catalog` and passes. Otherwise it makes `content/catalog/dmz-catalog-<commit12>.bundle` with `git bundle create … <commit>` (full history, so the enclave can check ancestry), and `git bundle verify`s it.
- Its record (the acquisition-record schema, ecosystem `catalog`): `product_id: dmz-catalog`, the commit, the bundle's sha256 and size, `drop_path`, `catalog_commit`. The schema's ecosystem list gains `catalog`.
- It seals and records like the other kinds: `drop.py` on one part, then `sent/<drop>.json`.
- **#50:** it names environment `drop/catalog`, so it gets `INTAKE_TOKEN` and not the pull secret.
- **`RESEND`:** the ID `dmz-catalog` resends it; `all` includes it. Claude's call: a reserved ID, because it isn't a catalog entry.

### Intake
- The drop-name pattern gains `catalog`. Nothing else changes: the bundle is a plain file, and its record covers it one to one.

### Enclave side (the import job)
- **Where it runs (Claude's call):** a second job, `catalog-import`, in the `intake` project's pipeline, after `intake-drop`, on the same locked runner. Reason: that runner already reads the `drops` ledger and quarantine, and runs hourly. A new project would need a new runner and Nexus user for one small job. It gets its own bot token: Developer on `catalog`, enough to push a branch and open an MR, not to merge.
- **What one run does:**
  1. List `-catalog` drops with `status: loaded` in the `drops` ledger.
  2. For the newest one not yet imported: fetch the bundle from quarantine via the drop's `index.json`, and check its sha256 against the index.
  3. `git bundle verify`, then clone it into a scratch folder, and check out the record's commit.
  4. **Ancestry check:** read the last imported DMZ commit from the file `.dmz-import` at the root of vet catalog's `main`. The new commit must descend from it. If not, write `REFUSED_NOT_DESCENDANT` and open no MR. A person decides.
     - **First import:** a missing file means a first import. It is allowed, and its MR says so. The first MR may change only `.dmz-import`, when the catalogs already match.
     - **A bad file:** a file that is not exactly 40 hex digits and a newline is `REFUSED_BAD_BASELINE`.
     - **Why a file (2026-11-25 ruling):** a squash merge drops commit trailers, but it keeps a file's content. So any merge method is safe.
  5. On a branch `dmz/<commit12>` from vet's `main`, replace `catalog/` with the bundle's, and commit with the trailers `DMZ-Commit:`, `Drop:` and `Bundle-SHA256:`.
     - **The same commit writes `.dmz-import`** outside `catalog/`, so the catalog tree and its pin stay as sent.
     - **The trailers** are for people reading the history. The check does not trust them.
  6. If the tree is unchanged, record `no-change` and open no MR.
  7. Push and open the MR. Its description lists the DMZ commits since the last import (subject and author) and the drop. Vet catalog's pipeline runs the tests and the validator on it.
  8. **An older open import MR** is closed with a comment naming the new one, but only if its commit is an ancestor of the new one's. Otherwise a newer drop with an older catalog could close a newer pending MR. An MR that stays open is named in the new description.
- **Its record:** `imports/<drop>.json` on the `drops` branch of `bundles`, with the status (`mr-opened`, `no-change`, `refused`) and the MR link. It is what "already imported" means.
- **Faults versus verdicts**, as in the intake: a fault writes no record, so the next run tries again. A refusal writes a `refused` record and exits 2. The job allows exit 2, so the pipeline shows "passed with warnings". A fault exits 1.
- **Recovery after a refusal needs `RESEND=dmz-catalog`.** The `refused` record stops the job trying that drop again. The DMZ's ledger also counts the tree as sent.
- **The vet catalog's CI** runs `main`'s `catalog/tools` against the branch's entries on a `dmz/*` branch. The branch's own tools never run before review.

### Vetting (#55)
`-catalog` drops are not vetted. The MR is their review.

### Docs
- `CHANGING.md` step 8 becomes "review and merge the import MR", with the manual patch kept as a fallback.
- `cross-enclave-architecture.md` and `docs/drops-downstream.md`: question 1 is answered.

## Constraints
- **It changes the acquire pipeline.** It's built and unit-tested tonight. It deploys only after S8's proof, #51 and #50, in that order.
- Deploy order (ruling F3): the catalog's schema change (ecosystem `catalog`), then intake's MR, then acquire's. Intake goes before acquire so it can read a catalog drop's name before the DMZ sends one.
- GitLab changes by MR, merged by Joe.

## Acceptance tests (live, after deploy)
1. A catalog merge in dmz-git01 produces one `-catalog` drop. The nightly after it sends none (`NOTHING NEW catalog`).
2. The drop loads, and the import opens an MR on vet catalog with the right diff and trailers. Joe merges it.
3. **Negative:** an older catalog bundle (a hand-made test drop in the enclave) is refused as not a descendant.
4. **Negative:** an unchanged catalog resent with `RESEND=dmz-catalog` gives `no-change`, and no MR.
5. No new outbound route: `intake_reach_checks.yml` still passes.
6. Screenshots: the import MR, and the acquire run with `acquire-catalog`.

## Settled after the builder check (Claude's calls)
1. **The pin is the `catalog/` tree, not the commit.** The ledger key is `git rev-parse <commit>:catalog`. A commit in the DMZ repo that changes only files outside `catalog/`, such as the repo's CI file or its root README, then sends nothing. Docs inside `catalog/` do cross. The ledger skips only the newest catalog drop's tree, so a revert to an earlier tree crosses again. The bundle and the record still name the commit, and ancestry is checked on commits.
2. **The bundle carries full history.** The ancestry check needs it. Every commit in the DMZ catalog came from this GitHub repo by reviewed MR, and secrets never go in a repo, so its history holds nothing the enclave shouldn't see.
3. **The first import** has no `.dmz-import` file to check against. Its MR says "first import, no ancestry check", and its diff shows any drift between the two copies. A person sees that once and merges it. If the catalogs already match, the MR only adds `.dmz-import`.
4. **The import's token:** a project access token on vet catalog, role Developer, enough to push `dmz/*` branches, open MRs and close its own. The intake runner already reaches vet-git01's API (it pushes the `drops` branch).
5. **Older drops are superseded, not skipped.** When the newest catalog drop is imported, each older unimported one gets `imports/<drop>.json` with status `superseded`, so no run tries it again.
6. **The record:** `source_url` is the DMZ catalog's git URL; `digest` is the bundle's sha256; `verification` is `{method: git-bundle, result: verified}` with git's version as `tool`; `catalog_commit` is the commit. The schema gains a `catalog` branch. `drop.py` gains the `catalog` kind, and its size budget skips it (a few hundred KiB).
7. **`RESEND=dmz-catalog`:** `ledger.py` knows the reserved ID, and the other jobs ignore it, as they ignore IDs of other kinds.
8. **To check while building:** that `acquire-tools` has git and the job can clone the catalog at full depth, and that vet catalog's MR pipeline runs on a bot-pushed `dmz/*` branch. A gap becomes a task in the plan, not a design change.
9. **Deploy:** the whole stack at once, after S8's proof, in the order above: schema, then intake, then acquire.

## Left to the builder
Module layout and tests, the trailer parsing, and how the MR description is built.
