# P1-F1-S8: a bot proposes each target's manifest change (design)

- **Story:** P1-F1-S8, "A bot proposes each target's manifest change". It takes in P1-F6-S1, "Resolve the manifest". Vault: [P1-F1 Control plane](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F1%20Control%20plane.md) and [P1-F6 Bundle build](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F6%20Bundle%20build.md). Decisions P.14, P.16, P.17 and P.18.
- **Issue:** #146
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F1-S4 (the `manifests` project and `target-a.yaml`), P1-F1-S7 (`catalog/CHANGING.md`, the 19.6.1 bump). P1-F4-S3 (`86-p1-f4-s3-catalog-match`) and P1-F4-S4 (`87-p1-f4-s4-vetting-record`), treated as merged. P1-F4-S7 (G3) and P1-F5-S1 and S2 (G4), designed in this batch.

## Goal and why

**Story:** "As a target system owner, I want an MR proposing my manifest's update opened for me once new content is approved, so that I review one change instead of tracking the catalog myself."

**Why (Joe):** in the 19.6.1 bump, someone ran the manifests pipeline by hand, saw target A go red and moved the pins by hand (`CHANGING.md` steps 9 and 10). Joe wants the flow to end in a ready-made MR that a person only reviews. Under P.18, the flow runs by itself after a catalog merge until a person must decide.

This story also does P1-F6-S1's work: it resolves each manifest to an exact list of files and hashes. The result is a **lock file** per target, `lockfiles/<target>.resolved.yaml`. The owner approves the lock by merging it, so they approve exactly what they will get. The bundle build (P1-F6-S2) reads only the merged lock.

## In and out

**In:**
- A resolver that turns a manifest, the reviewed catalog and the approved store into a lock file.
- `manifest-bot`, which opens or updates one MR per affected target on `manifests`, and moves pins to the newest approved version.
- A `check-lock` job in the `manifests` pipeline, which must pass before a merge.
- A new GitLab project, `supply-chain/release`, that holds the bot (and S2's build later), with its own locked runner.

**Out (anti-goals):**
- **The bot never merges.** It is a Developer on `manifests`, and `main` stays protected.
  - *Changed by pre-flight (2026-11-29): `manifest-bot` is a regular lab user, Developer on `manifests` and Reporter on `catalog`, `promotions`, `bundles` and `release` (Ruling E). A project bot belongs to one project, so its MR pipelines could not read the other four. The ledger has the reason.*
- **No content waiting for approval goes in a lock.** Not as "pending", not commented out.
- **No bundle is built here.** That is P1-F6-S2.
- **No whole-repo RPM entries** (P1-F2-S9, #82). The resolver fails such an entry with `UNSUPPORTED_ENTRY`. Target A lists none, and S9 comments its entry out after its proof. A follow-up adds them.
- **No partial channel updates.** A channel entry moves only when all of its new content is approved (Call 4).
- **No Renovate.** S9 weighed it. The bot's rules are short and need the approved store, which Renovate can't read.

## The design

### The flow

```mermaid
flowchart LR
  subgraph DMZ[DMZ]
    CM[catalog merge] --> AQ[acquire + drop]
  end
  AQ -->|intake| IMP[catalog import MR\nmerged on vet catalog]
  IMP --> VET[vetting\nP1-F4, G2 starts it]
  VET --> DEC[policy decision\nP1-F4-S7, G3]
  DEC --> PRO[promotion\nP1-F5-S1/S2, G4]
  PRO -->|trigger| BR[manifests main:\npropose-locks bridge]
  BR -->|trigger| BOT[release: propose-locks]
  SCH[daily schedule\n06:10 UTC] -.safety net.-> BOT
  BOT -->|reads| IDX[(approved index\npromotions main)]
  BOT -->|checks bytes| NX[(Nexus approved-raw,\napproved-docker)]
  BOT -->|push branch\nopen/update MR| MR[manifests MR\nmanifest-bot/target-a]
  MR --> CL[check-lock\n+ validate-manifests]
  CL --> OWN{owner reviews}
  OWN -->|merge| MAIN[manifests main\nlockfiles/target-a.resolved.yaml]
  MAIN --> S2[P1-F6-S2 bundle build]
```

### One bot run

```mermaid
sequenceDiagram
  participant R as propose-locks (release main)
  participant G as manifests (GitLab)
  participant I as promotions: approved index
  participant N as Nexus (read only)
  R->>G: clone main; fetch manifest-bot/* branches
  R->>I: clone promotions main; bundles drops, vetting (job token)
  loop each target manifest
    R->>R: keep the owner's edits on the bot branch
    R->>R: move pins to the newest fully approved version
    R->>R: resolve to a lock; hold what isn't fully approved
    R->>N: every file and image in the lock is there, same hash
    alt lock entries and manifest equal main's
      R->>G: close the bot MR if open
    else changed
      R->>G: rebuild branch on main, push --force-with-lease
      R->>G: create the MR, or update its description
    end
  end
```

### Where it runs (Call 1)

A new project, `supply-chain/release`, from a new seed `lab/seed/release/`. Its `propose-locks` job runs only on `main`, on a locked project runner `vet-git01-release` (tag `release`, protected refs only). The job image is a new `release-tools` image (AlmaLinux 10.3, Python 3.12, PyYAML, git, skopeo).

The job starts three ways. G4's promotion pipeline triggers `manifests` `main` when a change's items are all promoted (P1-F5-S1 AC7). There a one-job bridge, `propose-locks`, runs only for source `pipeline` and triggers `release` `main`. A daily schedule at 06:10 UTC catches anything missed. A person can click "Run pipeline" and set `MANIFEST_BOT_TARGET` to re-lock one target.

*Changed by pre-flight (2026-11-29): the trigger does not fire once per completed change. P1-F5-S1's `followup.py` fires after any run that promoted something, and after every approve, even one that promotes nothing. Runs are frequent and most are no-ops, so the bot must be safe to run again and again, and `propose-locks` keeps its `resource_group` (D3). The bridge starts the bot only for a `PROMOTED_COMMIT` of 40 hex digits. An approve that promotes nothing sends the text `$PROMOTED_COMMIT`, and a visible no-op job takes that case so the trigger does not fail (D4). The trigger jobs are `allow_failure`.*

### The lock file

`lockfiles/<target>.resolved.yaml` on `manifests`. It is written in a fixed key order, so the same inputs give the same bytes.

```yaml
schema_version: 1
system: target-a
manifest_sha256: 3f1c…            # sha256 of target-a.yaml as committed with this lock
catalog_commit: 9a0b…             # vet catalog main the bot read
approved_index_commit: 77de…      # supply-chain/promotions main the bot read
entries:
  - catalog: almalinux-10-appstream
    ecosystem: rpm
    mode: channel
    channel: {arch: x86_64, errata: [security, bugfix]}
    state: current                # current | held
    gpg_key: {sha256: 7c…, store: {repo: approved-raw, path: sha256/7c…/gpg-key.asc}}
    files:
      - {name: nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm, version: "2:1.26.3-16.el10_3.3.alma.1",
         sha256: 5e…, size: 41233, store: {repo: approved-raw, path: sha256/5e…/nginx-…rpm},
         drop: 2026-12-03-vet-…, record: records/sha256/5e…/2026-12-03-vet-….9f3e….json}
    metadata:
      - {type: updateinfo, name: …-updateinfo.xml.gz, sha256: …, size: …, store: {…}, drop: …, record: …}
  - catalog: gitlab-runner-image
    ecosystem: oci
    mode: pinned
    pinned: v19.6.1
    state: current
    images:
      - {ref: v19.6.1, version: v19.6.1, index_digest: sha256:…, platform: linux/amd64,
         digest: sha256:…, size: 112233445, store: {repo: approved-docker, name: gitlab-runner-image, tag: 1a2b3c4d5e6f7a8b},
         drop: …, record: records/sha256/….json}
```

> **Changed by P1-F5-S1 (2026-11-29).** There is no `index_digest`. The intake stores platform manifests only, so an image entry carries `platform` and the platform manifest's `sha256`. The `index_digest` in the example above and in the "Settled with G4" line below was never built.
>
> The bridge must refuse a `PROMOTED_COMMIT` that is not 40 hex digits. An approve job that promotes nothing still sends the literal text `$PROMOTED_COMMIT`, seen live in manifests pipeline 866. `PROMOTED_FROM` is the URL of the parent vetting pipeline.

A held entry also has `waiting:`, the units that are not approved yet. That field is the only part that may differ from main's copy of a held entry.

Each entry gives the product ID, version, file or digest, SHA-256 and size, as AC2 asks. An image's SHA-256 is its platform manifest digest. An RPM entry also names its vendor key, `gpg_key`, which G4 promotes with the packages. The bundle carries it as `raw/gpg-keys/<product_id>.asc`. An OpenShift entry has `ocp:` with the index digest, the package list, the approved `set.json` (`approved-raw` `ocp/<set12>/set.json`) and its images, as P1-F5-S2 records them. P1-F6-S4 (G6) reads that.

### Resolving one entry

The **units** of an entry are what the catalog says it carries, after the manifest's filters.

| Entry | Units |
| --- | --- |
| RPM | The catalog's NEVRAs whose arch is the channel's `arch` or `noarch`. The newest approved `updateinfo` and `modules` of that product. |
| Image | Each catalog tag or digest, for each platform in the channel's `platform` (or the catalog's `platforms`). |
| Raw | The catalog file whose URL carries the version, with the catalog's pinned sha256. |
| OpenShift | The catalog's index digest, and the `ocp-archive` index entry P1-F5-S2 wrote for it. |

*Changed by pre-flight (2026-11-29): S1 skips `ocp-archive`, and P1-F5-S2 is specced but not built. S2 writes one entry per archive hash, with `approved: {repository, namespace, set_json}`. The plan builds the ocp units against fixtures in that form. They can't run on live data until S2 ships, so the live proof waits for it (Ruling D, D9).*

A unit is **approved** when the approved index has it, with the same product ID and sha256. An RPM or raw unit matches by the file name in `approved.path`. For a raw file, the catalog's pinned sha256 must match too.

*Changed by pre-flight (2026-11-29): the index has no catalog link, so the match goes through the vetting record (Ruling C, D1, D12). The bot reads the record at the entry's `vetting.record_path` and `vetting.commit` on `bundles` `vetting`. The item counts as approved only when the record's `catalog_match.entry` equals the catalog id. A null `catalog_match` refuses the item. An image also needs `catalog_match.value` to equal the catalog's index digest. A file with a `product_id` of null matches by sha256 and name only (D11). RPM and raw units match by sha256 first where the catalog pins one, then by name. S1 records the same bytes under a second name only in `seen[]` (D13). If one name has two approved items, the newer version wins, and the same version twice is `AMBIGUOUS` (D14). An item's `name` is the basename of `approved.path`, or `<product_id>:<tag16>` for an image (D10). The bot reads only `approved/…` entries, never `refused/…` (D8).*

- **Pinned entry:** the units for the pinned version, all approved. Otherwise it is held at main's lock entry.
- **Channel entry:** all units approved gives the new set. Anything less holds the entry at main's lock entry, and the MR names what waits (Call 4).
- **No approved content at all,** and nothing on main to hold: the target fails with `NO_APPROVED_CONTENT` (P1-F6-S1 AC3, Call 2). Other targets still run.
- **A first lock needs every unit approved.** With nothing on main to hold, one waiting unit fails the target with `NO_APPROVED_CONTENT` (Calls 2a and 4a). The message names the way out: approve the units, or change the catalog.
- **Channel keys.** `arch` and `platform` filter units. `stream` must equal the catalog entry's stream, or `CHANNEL_MISMATCH`. *Changed by pre-flight (2026-11-29): catalog entries have no `stream` key. The stream is the version suffix of the catalog id (`10.3` for `almalinux-bootc-10.3`), and a tag is a unit only if it starts with it (C6).* `errata` is kept in the lock for the bundle build, which filters `updateinfo` by advisory type. Any other key fails with `UNKNOWN_CHANNEL_KEY`, so a typo can't widen a target.

**Moving a pin.** For a pinned entry, the bot finds the newest version the catalog carries whose units are all approved. If it is newer than the pin, it moves the pin. It keeps the pin's form: a version stays a version, a tag a tag, a digest a digest. RPM versions compare with the rpm rule (`rpmvercmp`, written in the job and tested). Tags and raw versions compare as number tuples. A digest pin moves to the catalog's current digest.

A pin move waits while an entry it `requires` is held. The MR also lists, per pinned entry, "newer in the catalog, not approved yet".

The bot edits the manifest's `pinned:` line in place, so comments stay. It then parses both files and asserts only that entry's pin changed.

### One MR per target

The branch is `manifest-bot/<target>`. Each run rebuilds it on `main` and pushes with `--force-with-lease`, so the diff never carries old merges.

The branch holds two commits. Commit A is the bot's manifest, with a `Manifest-Bot: <target>` trailer. Commit B holds the owner's edits and the lock, with a `Manifest-Bot-Edits` trailer. That shape stands (Ruling AB): the bot compares A with the branch tip to find the owner's edits.

**The owner may edit the bot's branch,** for example to take a pin move out. The bot finds those edits by comparing the branch's manifest with the manifest in its own last commit. On its next run it keeps the owner's version of those entries, and re-locks them. An owner who edits the branch clicks the manual `relock` job in the MR pipeline. That triggers the bot for this one target, so the lock catches up at once.

**An edit counts only while the bot's MR is open** (Ruling AL). The bot looks for its open MR first. With none, it builds from `main` and reads no edits. When it closes its MR because nothing is left to change, it also deletes the branch. Without this, an old revert could come back later and undo a pin move that main now wants. The lease on the branch tip still guards the push.

**Affected** means the lock's `entries` or the manifest differ from main's. Header-only changes, such as a new `catalog_commit`, open no MR. A hold alone does open one: an entry that goes from `current` to `held` counts as changed, so the MR changes only `state` and `waiting`. That is kept on purpose. It is safe, and it tells the owner what waits. If the bot's MR would now equal main, the bot closes it with a note.

### The MR description

For each changed entry, one table row: entry, old and new version, the vetting result, the decision (`auto`, or `approval` and who approved it), and links.
- The links go to the drop (`drops/<drop>/` on `bundles`), the vetting record, the promotion pipeline and the catalog import MR (`imports/<drop>.json` on the `drops` branch).
- *Changed by pre-flight (2026-11-29): the entry holds no verdict. The vetting result is read from the record. The record link is the entry's `vetting.record_path` at `vetting.commit` on `bundles` `vetting`, not `record.path`, which is a Nexus path (D6).*
- Held entries come next, with what they wait for. Then "newer in the catalog, not approved yet".
- Per-file detail sits in a `<details>` block. The description is cut at 900 KB with a note, below GitLab's 1 MB limit.

### `check-lock` in the `manifests` pipeline

A new job beside `validate-manifests`. It runs on MR pipelines and on `main`. It holds no Nexus credentials, because anyone who can push a branch can change an MR pipeline. It clones the catalog, the approved index (`promotions`), the vetting records (`bundles` `vetting`) and the `release` code with the job token.

*Changed by pre-flight (2026-11-29): the job token carries the permissions of the user who runs the pipeline. A bot's MR pipeline runs as `manifest-bot`, a regular user with Reporter on those four projects, and each project's job-token allowlist includes `manifests` (Ruling E). Task 1 checks this live, read only.* For each manifest it checks:
1. The lock exists, its schema is valid, and its `manifest_sha256` matches the manifest. A missing lock passes only while `main` has none for that target either (the first lock).
2. Each manifest entry has one lock entry, and each pin equals the lock's `pinned`.
3. Every file and image in the lock is in the approved index, with the same sha256 and product. Its size matches its vetting record.
   - *Changed by pre-flight (2026-11-29): the vetting record has no size. The lock's size must equal the index entry's `size_bytes`, and the bot's store check compares the same size with Nexus (D2). The check also reads the record, and `catalog_match.entry` must equal the lock entry's catalog id (Ruling C).*
4. Each entry equals a fresh resolution, or equals main's lock entry (held).

*Changed in Task 12 (Ruling AD): MR pipelines run all four checks (`--mode mr`). `main` runs checks 1 to 3 only (`--mode build`). On `main` the lock would be compared with itself, so check 4 would turn `main` red whenever new content is approved.*

The bot checks the same lock against Nexus itself before it pushes. S2 checks the bytes again when it builds (Call 3).

## Interfaces

**Offers:**
- `lockfiles/<target>.resolved.yaml` on `manifests` main (schema above, `schema_version: 1`). P1-F6-S2 reads it (G5). P1-F7-S2 reads the bundle's copy, `resolved.yaml` (G6).
- `lab/seed/release/bin/lockfile.py` (`load`, `dump`, `entries_equal`) and `check_lock.py` (`check(manifest, lock, catalog, index, main_lock=None, mode="mr"|"build")`). S2 reuses both.
- GitLab project `supply-chain/release`, runner tag `release`, image `release-tools`. S2 adds `build-bundle` there.
- The trigger contract: a pipeline on `supply-chain/release` `main` with source `pipeline`, optional variables `PROMOTION_PIPELINE_URL` and `MANIFEST_BOT_TARGET`. On `manifests` `main`, the bridge accepts G4's `PROMOTED_COMMIT` and `PROMOTED_FROM`, and is safe to run more than once.
  - *Changed by pre-flight (2026-11-29): the bridge refuses a `PROMOTED_COMMIT` that is not 40 hex digits (D4). `PROMOTED_FROM` is the URL of the parent vetting pipeline, and anyone who can trigger can set it. The bot uses it only if it is on the lab host and matches `/supply-chain/vetting/-/pipelines/<digits>` (D5). The MR's "promotion pipeline" link is the item's own `pipeline.url`.*
- Branch `manifest-bot/<target>`; MR author `manifest-bot`; check codes `NO_LOCK`, `LOCK_STALE`, `PIN_MISMATCH`, `NOT_APPROVED`, `NOT_RESOLVED`, `NO_APPROVED_CONTENT`, `CHANNEL_MISMATCH`, `UNKNOWN_CHANNEL_KEY`, `UNSUPPORTED_ENTRY`, `STORE_MISMATCH`.

**Assumes:**
- **G4 (P1-F5-S1), the approved store,** as its spec offers. Files at `approved-raw` `sha256/<hex>/<basename>`. Images at `approved-docker` `<product_id>:<16 hex>`. Records at `approved-raw` `records/sha256/<hex>/<drop>.<path-hash>.json`.
- **G4, the approved index,** as its spec offers. Project `supply-chain/promotions`, branch `main`, `approved/sha256/<xx>/<hex>.json`, with `sha256`, `kind`, `product_id`, `approved`, `record`, `vetting`, `decision`, `approval`, `promoted_at`, `pipeline` and `seen[]`. Only `approved_index.py` reads it.
  - **Settled with G4 (batch overview):** each entry has `size_bytes`; images add `platform` (and had `index_digest`, dropped: see the note under the lock example); RPMs add `gpg_key` (`path`, `sha256`). The promote job already knows them, so no join with the S4 record is needed.
  - *Changed by pre-flight (2026-11-29): a join is needed after all, for the catalog link only. The index has no catalog id and no index digest, and an image entry carries only the platform manifest's `sha256`, so the bot reads the record (Ruling C). `size_bytes`, `platform` and `gpg_key` are as settled. The S1 schema doesn't change and nothing is backfilled.*
- **G4 (P1-F5-S2).** An `ocp-archive` index entry per promoted operator set, pointing at `set.json`, which names the index digest and the approved image refs.
  - *Changed by pre-flight (2026-11-29): S2 is not built. Entries are per archive hash, not per set (D9). Tasks 1 to 12 go ahead with fixtures. The live work, Task 13, waits for S2 and for Joe's decision on the three items that still wait for a person (Ruling D).*
- **G4, the trigger,** as its spec offers: a multi-project trigger to `supply-chain/manifests` `main`, with `PROMOTED_COMMIT` and `PROMOTED_FROM`. Because of the bridge, the user who triggers needs Developer on `manifests` and on `release`. If G4 points the trigger at `release` instead, the bridge goes away.
- **G4, the backlog.** Content vetted before promotion existed gets promoted once, or target A's first lock fails `NO_APPROVED_CONTENT`.
- **G3 (P1-F4-S7).** The decision and approver are in the index (`decision`, `approval`), as G4 copies them from the record.
- **G2 (P1-F4-S6).** Vetting starts on its own after the catalog import merges. Without it, AC8's "no hand steps" can't pass.
- **#87.** Record paths and `subject` fields as in the S4 spec. **#86.** `catalog_match` gives each item's `product_id`.
- **Existing:** `validate-manifests` globs `*.yaml` at the root, so `lockfiles/` is never read as a manifest. `intake/bin/gitlab_api.py` (`find_open_mr`, `create_mr`, `note`, `close`) is copied in, with `update_mr` added.

## Acceptance criteria

1. **Resolve.** Unit tests: a pinned entry locks to its version's files. A channel entry locks to all its approved units. An entry with nothing approved, and nothing on main, fails `NO_APPROVED_CONTENT`. So does a first lock with one unit still waiting. Output for the same inputs is byte-identical.
2. **Hold.** A channel entry with one unit not approved stays exactly as main's lock entry, with `waiting:` naming that unit. A pin whose `requires` entry is held doesn't move.
3. **Newest pin.** With 19.6.1 and 19.7.0 carried and all of 19.7.0 approved, the pin moves to 19.7.0. With one 19.7.0 file not approved, it stays. Comments in the manifest survive the edit.
4. **One MR per target.** A second run with new content updates the same MR (same iid), not a new one. A run with nothing changed closes the bot's MR.
5. **Owner edits kept.** After the owner reverts a pin move on the branch, the next run keeps the revert and re-locks that entry.
6. **Description.** It shows, per changed entry, old and new version, vetting result, decision and approver, and links to the drop, record, promotion pipeline and import MR.
7. **Check.** `check-lock` fails on a lock file hash edited by hand, on a pin without a matching lock, and on a file not in the approved index. It passes on the bot's MR. `main` won't merge a red MR.
8. **Never merges.** The bot's token is Developer on `manifests`. A test push to `main` with it is refused. *Changed by pre-flight (2026-11-29): the bot is a regular user, and Developer on `manifests` only for writes (Ruling E). `main` stays protected, so the push is still refused.*
9. **Live:** the first run opens target A's first lock MR, green, and Claude merges it after Joe's look.
10. **Live:** the next real version bump runs with no hand steps between the DMZ catalog merge and the bot's MR, except approvals the policy asks for. `CHANGING.md` steps 8 to 10 become "review and merge the bot's MRs".
11. **Screenshots and vault:** as the story's AC9 and AC10.

## The live proof

1. Deploy in order (plan Task 13): image, project and runner, `manifests` CI, then the bot.
2. Run the bot by hand. Target A's first lock MR opens. Screenshot 1: the MR's description table.
3. `check-lock` is green. Merge it.
4. Pick the next real bump the catalog carries. Recommended: `ansible-community-general`, because it is a few MB. A runner release is the fallback; its helper images are 586 MB.
5. Do only `CHANGING.md` steps 1 to 7 in the DMZ. Then touch nothing, except approvals the policy asks for.
6. Show the chain by its timestamps: import MR, vetting pipeline, promotion pipeline, the bot's pipeline, the MR update. Screenshot 2: the bot's pipeline, started by the promotion pipeline.
7. On the bot branch, revert the pin move and click `relock`. Show the lock catch up and `check-lock` pass. Screenshot 3: the MR diff with the pin move and the lock change.

## Cost in the lab

- **Disk:** `release-tools` is about 400 MB, in the lab registry and once on vet-git01. Each lock file is under 200 KB. The `release` repo is small.
- **Memory:** the job is capped at 512 MB. It reads the index and the catalog, never content. The runner itself takes about 60 MB. Task 1 measures vet-git01's free memory while vetting runs.
- **Time:** about 2 to 4 minutes per run. That is one Nexus search per file, about 1,500 files for target A, at about 20 ms each.
- **Network:** no content moves. Only HEAD and search calls go to Nexus.

## Risks

- **G4's index differs.** Contained by `approved_index.py`, and the plan's gate checks it first. *Changed by pre-flight (2026-11-29): it did differ (D1 to D14), and the plan carries the rulings. The gate is now "S1 is in this branch's ancestry" (Ruling F), because PR #145 is still open.*
- **Two bot runs at once** could race on a branch. The runner runs one job at a time, and the job uses `resource_group: propose-locks`.
- **Index and Nexus drift,** for example after a failed move. The bot checks Nexus before it pushes, and fails with `STORE_MISMATCH` instead of proposing.
- **A force push loses an owner's commit** made between the bot's fetch and its push. `--force-with-lease` refuses the push, and the next run picks it up.
- **`relock` needs Developer on `release`** for whoever clicks it. In the lab that is root. In production, owners would get that role, which lets them run release pipelines on `main`. The code is fixed, and so are the inputs. GitLab lets a pipeline variable override a project variable, even a protected one. So the bot reads its endpoints and project paths from `bot.json` on `release` `main`, which the seed renders from the inventory and which lands by merge request. From the environment it takes only its two secrets, the target and the promotion URL. It stops before any network call if `CI_SERVER_URL` or `CI_API_V4_URL` differs from the file. It starts `git` and `skopeo` with a small allowlist environment (Ruling AK).
- **The description grows** with a big channel change. It is cut with a note, and the per-file list stays in the lock.

## Calls for Joe

1. **Where the bot runs.**
   - (a) New project `supply-chain/release` with its own runner.
   - (b) `bundles`, as the vault calls it "Bundle build pipelines".
   - (c) `manifests`.
   - **Recommend (a).** The intake and vetting bots can push to `bundles`' protected branches. A broken vetting job could then push CI that reads release secrets. (c) mixes bot code with what owners maintain.
   - If (b), the jobs move to `bundles` and need protected tags or a separate runner. If (c), owners can change the bot's code by MR.
2. **An entry with no approved content.**
   - (a) Fail that target, as P1-F6-S1 AC3 says; no MR.
   - (b) Lock the rest and mark the entry missing.
   - **Recommend (a),** so a lock never means less than the manifest. It means S8's live run waits until P1-F5-S2 has promoted the operator index. If (b), S2 and the import must handle missing entries.
3. **What the MR pipeline checks the lock against.**
   - (a) The approved index in `promotions`, with no secrets in MR pipelines. The bot and S2 check Nexus itself.
   - (b) Nexus directly, with read credentials on protected `manifest-bot/*` branches.
   - **Recommend (a).** Under (b), anyone allowed to push those branches can read the credentials, and owners need to push there. If (b), owners edit by suggestion only.
4. **A channel entry with part of its new content approved.**
   - (a) Hold the whole entry until all is approved.
   - (b) Take each approved file as it comes.
   - **Recommend (a).** Half an update can break dependency closure on the target, the failure that bit Joe. If (b), S2's closure proof becomes the only guard.

## Claude's calls

- **The lock carries vetting and store links,** not just hashes. The MR and S2 then need no second lookup.
- **Header changes open no MR.** Otherwise every catalog merge would open one per target.
- **`rpmvercmp` is written in the job,** about 40 lines with tests. `python3-rpm` would add a large package for one function.
- **One `resource_group`** so runs never overlap.
- **The safety net runs at 06:10 UTC.** That's outside the 01:40 to 02:20 and :47 to :58 windows.
- **Unknown channel keys fail.** A typo shouldn't widen what a target gets.
- **The bot reuses the Nexus `bundle` user** (role `sc-bundle`, read only), not a new one. Both release jobs read the same store, and it is one fewer secret.
- **The live bump uses the smallest real product,** to spare vet-git01's disk.
