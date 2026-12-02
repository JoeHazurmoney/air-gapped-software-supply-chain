# P1-F5-S1: move to the approved store (design)

- **Story:** P1-F5-S1, move to the approved store. Vault: [P1-F5 Promote](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F5%20Promote.md), section P1-F5-S1. Plan decision P.14 in [phased-plan](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/phased-plan.md).
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:**
  - P1-F3-S1 (Nexus repos and roles) and P1-F4-S1 and S2 (the `vet-drops` job), all merged.
  - P1-F4-S3 (`origin/86-p1-f4-s3-catalog-match`) and P1-F4-S4 (`origin/87-p1-f4-s4-vetting-record`).
  - P1-F4-S7 (G3, the promotion decision), not yet designed in a branch.
  - P1-F1-S8 (G5) runs after this story.

## Goal and why

Vetting decides what is safe. This story moves what passed out of quarantine and into the approved store. Nothing is copied by hand, and every move is checked by hash.

Why it matters:
- Bundles (P1-F6) read only from `approved-*`. So nothing reaches a target unless it was promoted.
- P.14 says promotion is its own job, under its own identity, behind a person's approval. A scanner that is fooled can write a bad report. It still can't put a file into approved.
- Each approved file sits at a path built from its SHA-256. Anyone can find it, and its vetting record, from the hash alone.

## In and out

In:
- A `promote` stage in the `supply-chain/vetting` pipeline, right after `vet-drops`.
- Raw files and container images (S4 subject kinds `file` and `image`).
- `auto` items promote at once. `approval` items wait for one manual click by an approver.
- The vetting record goes beside the approved copy, with its `approval` block filled in.
- An index of approved content, by SHA-256, that P1-F1-S8 and P1-F6 read.
- A check play that proves the vetting identity can't write to approved.

Out (anti-goals):
- **OpenShift archives.** S1 logs `SKIP ocp` for them. P1-F5-S2 adds that handler to the same job.
- **Signing.** No HSM in Phase 1. The promotion job is the place where signing goes later (Phase 2).
- **Deciding.** S1 never judges an item. It reads P1-F4-S7's decision and acts on it.
- **Cleaning up rejected items.** They stay in quarantine as evidence.
- **A web page for approvers.** The approver reads the job log and G3's reviewer page (P1-F4-S5).

## The design

### The pipeline

```mermaid
flowchart LR
  subgraph VP["supply-chain/vetting pipeline (schedule, web, or catalog merge)"]
    V["vet-drops<br/>runner vet-job<br/>writes records + decision"] --> PA["promote-auto<br/>runner promote-job<br/>env promote/auto"]
    PA --> FU["follow-up<br/>trigger: child pipeline<br/>from follow-up.yml"]
  end
  subgraph CP["child pipeline (generated)"]
    PM1["propose-manifests-auto<br/>trigger manifests"]
    AP["approve-promotion<br/>manual, env promote/approved"] --> PM2["propose-manifests-approved<br/>trigger manifests"]
    RF["refuse-promotion<br/>manual, env promote/refused"]
  end
  FU --> CP
  PM1 --> S8["supply-chain/manifests<br/>P1-F1-S8 (G5)"]
  PM2 --> S8
```

- `promote-auto` reads the records the vetting run just wrote. It promotes every `auto` item at once. It also lists the `approval` items in `waiting.json`.
- It then writes `follow-up.yml`, a child pipeline that holds only the jobs needed. If anything promoted, it holds `propose-manifests-auto`. If items wait, it holds `approve-promotion`, `refuse-promotion` and `propose-manifests-approved`. If neither, it holds one `nothing-to-do` job.
- That is how "a manual job that runs only when needed" works in GitLab CE. The child pipeline is built after the decision is known.
- `follow-up` starts the child without `strategy: depend`, and the manual jobs are `allow_failure: true`. So the vetting pipeline ends after `promote-auto`. P1-F4-S6's catalog pipeline waits on vetting, and must not wait for a person's click.
- The child's jobs fetch `waiting.json` from `promote-auto` with `needs: pipeline: $PARENT_PIPELINE_ID`. That is GitLab's documented pattern for parent-to-child artifacts.
- Rejecting means running `refuse-promotion`, or never clicking. Either way the items stay in quarantine.

### One item's move

```mermaid
sequenceDiagram
  participant J as promote job (promotion user)
  participant Q as quarantine-raw / -docker
  participant A as approved-raw / -docker
  participant I as supply-chain/promotions (index)
  J->>J: read record at the vetting commit, validate, check decision
  J->>Q: GET file (or image by digest), hash it
  J->>A: PUT sha256/<hex>/<name> (or skopeo copy --preserve-digests)
  J->>A: GET it back, hash it again
  J->>A: PUT records/sha256/<hex>/<drop>.<ph>.json (record + approval)
  J->>I: commit approved/sha256/<xx>/<hex>.json
  J->>Q: DELETE the quarantine copy (unless another drop still needs it)
```

Each step checks before it acts, so a re-run picks up where a crash stopped:
1. **Read.** Read the S4 record at the commit the vetting run pushed. Validate it against `catalog/schema/vetting-record.schema.json`. Promote only if `verdict` is `passed`, or `not-checkable` with an approval (Call 3). `decision.result` must be `auto` or `approval`; `blocked` never promotes. `subject.sha256` must match the bytes.
2. **Copy.**
   - A file goes to `approved-raw` at `sha256/<hex>/<basename>`, the same path it had in `quarantine-raw`.
   - An image goes to `approved-docker` as `<product_id>:<16 hex of the digest>`, the same tag as in quarantine. It uses `skopeo copy --preserve-digests`.
   - An RPM also brings the drop's `gpg-key` evidence, the vendor key vetting checked it against. The key is copied, under the RPM's own decision, to `approved-raw` at `sha256/<key hex>/gpg-key.asc`. A key already there counts as "already approved". The bundle needs the key, and it must not read quarantine.
3. **Read back.**
   - For a file, a GET of the approved copy must hash to the same SHA-256.
   - For an image, `skopeo inspect --raw` must hash to the digest, and a HEAD must answer for every blob.
4. **Already there.**
   - If the approved path already holds the same bytes, it counts as "already approved" (`docs/drops-downstream.md`, question 4).
   - Different bytes at the same path is `APPROVED_DIFFERS`. The job stops, exits 1, and deletes nothing.
   - Ruling Z (final review): if the approved record is already stored, the job compares content fields only: subject, drop, path, product, checks and decision. Pipeline ids, times, tool versions, notes and the policy commit may differ after a re-vet. The same content adopts the stored record, so the first approval stays. A different decision or different checks is an item fault, `NOT_PROMOTABLE`. A stored file that is not a valid approved record is `APPROVED_DIFFERS`.
5. **Record.**
   - The job adds `approval` to the record and validates it again.
   - It PUTs the record to `approved-raw` at `records/sha256/<hex>/<drop>.<path-hash>.json`, where `<path-hash>` is the 16-hex name from S4's `record_path`.
   - The path is unique per drop and per item, so ALLOW_ONCE never clashes.
6. **Index.** It commits one entry per hash to the index (see Interfaces). A later drop with the same hash adds itself to `seen[]`.
7. **Delete.**
   - Last, it deletes the quarantine copy by its Nexus asset id, after checking the asset's `checksum.sha256`.
   - For an image, it deletes the quarantine-docker component.
   - A new Nexus task, "Docker - Delete unused manifests and images", frees the orphaned layers before the nightly compact.
   - Ruling AA (final review): Nexus can serve a deleted manifest by digest until that task runs. If the asset search finds nothing, the approved copy is already read back and checked, and the registry still answers, the image counts as gone. The job adds a note to the `PROMOTED` line and raises no fault.

**Same bytes under another name.** A hash names one set of bytes. If another drop carries bytes that are already approved under a different file name (or an image under another repo name), that is not a fault. The job checks the index entry's approved copy by GET, writes no second copy, stores this drop's own record, adds the drop to `seen[]`, and deletes this drop's quarantine copy. If the entry's approved copy is missing or holds other bytes, it is `APPROVED_DIFFERS`.

**Codes the job prints.** Each line is `CODE <hex12> <detail>`, and the same lines go to `promote-report.json`.
- Outcomes (exit 0): `PROMOTED`, `ALREADY_APPROVED`, `KEEP`, `SKIP ocp`, `WAITING`, `STALE`, `REFUSED`, `PLAN`.
  - `SKIP ocp`: an OpenShift archive record, left for P1-F5-S2.
  - `PLAN`: a dry run says what it would do, and writes nothing.
- Item faults (that item stops, the rest go on, exit 1 at the end): `RECORD_INVALID`, `HASH_MISMATCH`, `READBACK_MISMATCH`, `NOT_PROMOTABLE`, `FAULT`.
  - `FAULT`: a transient Nexus, git, skopeo or disk fault on that item. Nothing is deleted, and the next run retries it.
- Run faults (stop at once, exit 1): `APPROVED_DIFFERS`, `NOT_AN_APPROVER`, `APPROVER_MISMATCH`, `BAD_CONFIG`.

**Shared copies (Call 6).** The intake stores a file once per hash, even when many drops carry it. So the job keeps a quarantine copy if a drop that is loaded but not yet vetted lists it in its `index.json`. It logs `KEEP <hex> needed by <drop>`. That drop's own promotion later finds "already approved" and deletes the copy.

**Which items each job takes:**
- `promote-auto` takes every `auto` item that isn't finished, not just this run's. "Finished" means indexed, with its quarantine copy gone or kept on purpose. So a fault in one run is caught up in the next.
- `approve-promotion` takes exactly the items in `waiting.json`. It reads each record again from the head of the `vetting` branch. If the record's bytes changed since the list was made, that item is `STALE` and is skipped, because the approver saw something else.

### Who can do what

```mermaid
flowchart TB
  subgraph G["GitLab vet-git01, project supply-chain/vetting"]
    VJ["vet-drops job<br/>no environment<br/>vars: VETTING_JOB_PASSWORD, BUNDLES_TOKEN"]
    PJ["promote jobs<br/>environment promote/*<br/>vars: PROMOTION_USER/PASSWORD, PROMOTIONS_TOKEN"]
  end
  subgraph N["Nexus vet-store01"]
    QR["quarantine-raw / -docker"]
    AR["approved-raw / -docker<br/>ALLOW_ONCE"]
  end
  VJ -- "vetting user: read" --> QR
  VJ -. "read only; write is 403" .-> AR
  PJ -- "promotion user: read, delete" --> QR
  PJ -- "promotion user: add, read" --> AR
  PJ -- "promotion-bot: push" --> IX["supply-chain/promotions"]
```

- The `promotion` Nexus user and its `sc-promotion` role already exist (P1-F3-S1). The role can read and delete in quarantine, and add and read in approved. The `vetting` user reads quarantine. It reads `approved-raw` only for the scan databases, and it never writes there (Ruling V, in the note under acceptance test 7).
- The new CI variables are scoped to the environment `promote/*`. `vet-drops` has no environment, so GitLab never gives it those values. #50 proved that scoping works in this lab's GitLab CE.
- The promote jobs run on a new locked runner, `vet-git01-promotion`, with the tag `promote-job`. It takes protected refs only, like the vetting runner.
- **The approval gate (Call 1).** GitLab CE has no protected environments; they need Premium. So in CE, anyone who can merge to the vetting project's `main` can run a manual job. Only Maintainers can. The job asks GitLab who started it and checks that person against the approver list. It refuses anyone else.
  - Ruling Y (final review): a variable set on a manual job outranks GitLab's own, so `GITLAB_USER_LOGIN` and a `PROMOTION_APPROVERS` variable can be forged by a Maintainer. The job reads neither.
  - It calls `GET <api>/job` with `JOB-TOKEN: $CI_JOB_TOKEN`, and uses the answer's `user.username` and `user.id` for the gate and the record. If the call fails or names no user, the job stops with `BAD_CONFIG`.
  - If `GITLAB_USER_LOGIN` or `GITLAB_USER_ID` is set and differs from the API, the job stops with `APPROVER_MISMATCH`, and nothing moves.
  - The API address and the approver list are in `promotion.json` on the vetting project's protected `main`. The lab playbook renders it from `promotion_approvers` and `gitlab_external_url`. The address is not taken from `CI_API_V4_URL`.
  - The job uses the lab CA bundle it already has, and follows no redirect.

### The approval block

The S4 schema's `approval` needs `approved_by` (login and id), `approved_at`, `pipeline` (project, id, url, job_id) and `environment`. The job fills `approved_by` from the job API's `user.username` and `user.id`, never from the job variables. It fills the rest from `CI_PROJECT_PATH`, `CI_PIPELINE_ID`, `CI_PIPELINE_URL`, `CI_JOB_ID` and `CI_ENVIRONMENT_NAME`.

For an `approval` item, `approved_by` is the person who clicked. For an `auto` item, the story says the block names `policy`. The schema can't say that today (Call 4).

## Interfaces

### Offered to later stories

| What | Where and format | Used by |
|---|---|---|
| Approved files | `approved-raw` at `sha256/<hex>/<basename>` | P1-F6-S2 (G5) |
| Approved images | `approved-docker` as `<product_id>:<16 hex>`, the same digest as acquired. Pulled by `10.77.0.131:5003/<product_id>@sha256:<hex>` | P1-F6-S2 (G5), P1-F8-S2 (G7) |
| Approved records | `approved-raw` at `records/sha256/<hex>/<drop>.<path-hash>.json`: the S4 record plus `approval` | P1-F6 bundles (G5), Phase 2 signing |
| The index | Project `supply-chain/promotions`, branch `main`. `approved/sha256/<xx>/<hex>.json` holds `schema_version`, `sha256`, `kind`, `product_id`, `size_bytes`, `approved` (`repository` plus `path`, or `ref` and `tag`), `record` (`path`, `sha256`), `vetting` (`drop`, `record_path`, `commit`), `decision`, `approval`, `promoted_at`, `pipeline`, and `seen[]`. Images add `platform`; an image item gives one entry per platform manifest, and `sha256` is that manifest's digest. (No `index_digest`: the intake stores platform manifests only.) RPMs add `gpg_key` (`path`, `sha256`). Schema: `catalog/schema/promotion-entry.schema.json` | P1-F1-S8, P1-F6-S2 (G5) |
| Refusals | Same project. `refused/sha256/<xx>/<hex>/<drop>.<path-hash>.json`: who refused, when, and the record's sha256 | Audits |
| The S8 trigger | A multi-project trigger to `supply-chain/manifests` `main`. Variables: `PROMOTED_COMMIT` (the index commit) and `PROMOTED_FROM` (the vetting pipeline URL) | P1-F1-S8 (G5) |
| Kept in quarantine | `quarantine-raw` keeps each drop's `drops/<drop>/` map (`records/`, `SHA256SUMS`, `index.json`) and its evidence after promotion. Only the content copies are deleted | P1-F8-S4 (G7) |
| Lookup by SHA-256 | The path convention; the index file; and Nexus `GET /service/rest/v1/search/assets?repository=approved-raw&sha256=<hex>` | Everyone |
| Promote-job hook for OpenShift | `promote.py` dispatches on the subject kind. `ocp-archive` goes to a handler that S1 leaves as `SKIP ocp` | P1-F5-S2 (G4) |

### Assumed from other stories

- **P1-F4-S7 (G3), the decision,** as its spec in this batch offers.
  - Each S4 record gains `decision: {result: "auto"|"approval"|"blocked", reasons: [{code, detail}], waived, policy_commit, exceptions_sha256, decided_at}`.
  - The vetting job writes it in the same commit as the record, and the S4 schema gains it.
  - Records with `verdict: failed` are always `blocked`. S1 never promotes those.
  - `not-checkable` items get `approval`, never `auto`.
  - If G3 picks other names, only `promote.py`'s `decision_of(record)` changes.
- **P1-F4-S4 (G4's own input, `origin/87`).**
  - The record path is `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` on the `vetting` branch of `supply-chain/bundles`.
  - S1 uses `records.load_validator`, `records.subjects`, `records.path_for` and `RecordInvalid`.
  - Each record's `pipeline.id` is the vetting run's `CI_PIPELINE_ID`.
- **P1-F4-S6 (G2).** A catalog merge can also start the vetting pipeline. The promote stage runs the same way, whatever started it.
- **P1-F1-S8 (G5).**
  - The manifests project accepts the trigger above, and it is safe to run more than once.
  - S8, not S1, checks whether every item a manifest needs is in approved. That is how AC7's "when a change's items are all promoted" is met.
  - The user who triggers it needs Developer on `supply-chain/manifests`.
- **P1-F4-S5 (G3).** The approver reads its reviewer page per item. `waiting.json` lists each item's record path, so a link can be built from it.

## Acceptance criteria

1. **Move.** For a `passed`, `auto` file, `promote-auto` copies it to `approved-raw` at `sha256/<hex>/<basename>`. A GET of that copy hashes to `<hex>`. The quarantine asset is then gone.
2. **Move, image.** For a `passed`, `auto` image, `approved-docker` answers `skopeo inspect --raw` for `<pid>@sha256:<hex>`, and the result hashes to `<hex>`. Every blob answers a HEAD. The quarantine-docker component is gone.
3. **Refused re-upload.** A second PUT of the same path to `approved-raw` gets HTTP **409** (Call 2). The job's own re-run finds "already approved" and exits 0.
4. **Only in approved.** After promotion, `search/assets?repository=quarantine-raw&sha256=<hex>` is empty. The one exception is a logged `KEEP` naming the unvetted drop that needs the copy.
5. **Lookup.** Given only a SHA-256, all three ways (path, index, Nexus search) find the approved copy and its record.
6. **Record.** The approved record validates against the S4 schema, holds `approval`, and its `subject.sha256` is the item's hash.
7. **Separation.**
   - `lab/playbooks/promotion_checks.yml` shows the `vetting` user gets 403 on a PUT to `approved-raw`, and is denied a push to `approved-docker`.
   - It shows the `vetting` user gets 200 on a GET of a promoted file in `approved-raw`. See the note below.
   - It shows the three promotion variables are scoped to `promote/*`.
   - A unit test of `.gitlab-ci.yml` shows that only the promote jobs have an environment, and only they use the `promote-job` tag.
   - **Note (Ruling V, from the live run).** The vetting identity may read `approved-raw`, so the scans can use promoted databases, the ClamAV database and the grype database with its vendor listing. Promotion moves those files out of quarantine, and the next scan needs them. Each read goes to quarantine first and tries `approved-raw` only after a 404. The vetting identity still can't write there.
8. **Auto at once.** A pipeline with only `auto` items promotes them, and its child pipeline has no manual job.
9. **Approval.**
   - A pipeline with an `approval` item has a manual `approve-promotion` job.
   - Before the click, the item is still in quarantine.
   - After an approver clicks, the same pipeline promotes it. The record's `approval.approved_by.login` is the approver. `propose-manifests-approved` then runs.
10. **Wrong person.** A Maintainer who isn't an approver in `promotion.json` runs `approve-promotion`. The job fails with `NOT_AN_APPROVER`, and nothing moves. The same Maintainer sets `GITLAB_USER_LOGIN=root` and `GITLAB_USER_ID=1` on the job. The job fails with `APPROVER_MISMATCH`, and nothing moves.
11. **Reject.** Running `refuse-promotion` leaves the items in quarantine and writes a refusal entry. No approved copy exists.
12. **Stale.** If a waiting item's record changes before the click, the approve job skips it with `STALE`, and promotes the rest.
13. **Different bytes.** A unit test shows that if the approved path holds other bytes, the job stops with `APPROVED_DIFFERS` and deletes nothing.
14. **S8 starts.** After any promotion, the manifests project gets a pipeline with `PROMOTED_COMMIT` set.
15. **Screenshots** (two or three, below) and the vault copy of this spec and plan.

## The live proof

Run only outside :47 to :58 and 01:40 to 02:20 UTC. Every step is in the plan's LIVE task.
1. Pick one `-raw` drop with a `passed` file, and one `-oci` drop with a `passed` image. Pick one drop with a `not-checkable` item, such as RPM repodata or `grype-db`, which S7 sends to `approval`.
2. Run the vetting pipeline from the web with `VET_AGAIN=<the three drops>`.
3. Watch `promote-auto` promote the auto items. Then check AC1, AC2, AC4 and AC5 with the Nexus REST calls in the plan.
4. Try a second PUT as `admin`; see 409.
5. Run `approve-promotion` as a Maintainer who isn't an approver; see `NOT_AN_APPROVER`. Then run it as the approver; see the item promoted and the manifests pipeline start.
6. Run a second web pipeline on one more `approval` item, and run `refuse-promotion`. See the refusal entry, with the item still in quarantine.
7. Run `promotion_checks.yml`.

Screenshots (`lab/tools/screenshots/pages.json`, story `P1-F5-S1`):
1. `pipeline-with-approval.png`: the vetting pipeline graph, with `promote-auto` done and the child's `approve-promotion` waiting.
2. `approved-raw-browse.png`: Nexus browse of `approved-raw`, showing `sha256/<hex>/<file>` and `records/sha256/<hex>/`.
3. `approve-job-log.png` (`bottom` mode): the approve job's end, naming the approver and the items promoted. No secrets are in that log.

## Cost in the lab

- **Disk.** On vet-store01, an approved copy is the same size as its quarantine copy, which is then deleted. So the net change is 0, after the docker cleanup and the nightly compact. The peak is twice the largest item while one move runs. On vet-git01 the job holds one file at a time in its temp dir; the largest raw item today is a few hundred MB.
- **Memory.** One more runner process on vet-git01, about 50 MB. Each job container is capped at `promotion_runner_memory_mb: 768`. The promote jobs share `resource_group: vetting` with `vet-drops`, so no two of these jobs run at once. vet-git01 has 7 GB of RAM and no swap.
- **Time.** Seconds per file and under a minute per image. The job timeout is 1 hour.

## Risks

- **Auto items trust the vetting record.** A fooled or broken vetting job can write a `passed` record. P.14 accepts that for Phase 1, since the job can still only promote bytes that are in quarantine. The person's click guards only `approval` items. Signing in Phase 2 adds the next layer.
- **The CE approval stand-in is weaker than protected environments.** A Maintainer can still merge a change to `promotion.json`, and `LAB_CA` is still a job variable. The job reads who clicked from the job API, so job variables can't forge the approver. The record names who clicked, so the audit trail stays true.
- **Docker layer cleanup.** Deleting a quarantine image leaves its layers until the new docker cleanup task runs. If that task is missing or wrong, disk use grows on vet-store01. The plan checks free space before and after.
- **Scanning every record.** `promote-auto` lists all records to find unfinished ones. That is fine at PoC scale. Later, the index can hold a "to do" list instead.
- **An approval nobody clicks.** It never expires on its own, but `STALE` protects against a changed record. To offer the item again, re-vet its drop with `VET_AGAIN`.

## Calls for Joe

1. **The approval gate in GitLab CE.** Protected environments and deployment approvals need Premium.
   - Option (a): a manual job that only Maintainers can run, which also checks the approver list.
   - Option (b): the approver merges an MR in `supply-chain/promotions` that lists the items. The merge runs the promotion.
   - Option (c): wait for Premium.
   - Recommendation: (a). It is one click, and the record still names who clicked.
   - If (b): the child pipeline goes away, and an MR-driven pipeline in `promotions` takes its place. That adds a day of work and an extra step for each approval.
2. **AC2's status code.** The story says HTTP 400 "redeploy disabled". Nexus 3.98.3 answers 409, measured in `nexus_checks.yml`.
   - Recommendation: change the AC to "refused (HTTP 409 on Nexus 3.98.3)".
   - If Joe keeps 400: it can't pass on this Nexus.
3. **Can `not-checkable` items promote?** S4's handover says "promote only `passed`". P1-F4-S7's AC1 lets `not-checkable` promote after a person approves.
   - Recommendation: S7's rule. `not-checkable` items promote only after approval, and `failed` items never do. RPM repodata (`NO_VENDOR_SIGNATURE`) and `grype-db` can't pass any other way.
   - If "passed only": those items never leave quarantine, and P1-F8-S1's dnf pilot has no repodata.
4. **`approval` for auto items.** The story says the block names `policy`. The S4 schema needs `approved_by` to be a GitLab user, with an id of at least 1.
   - Options: (a) change the schema so `approved_by` is a user or `{"policy": "<policy_commit>"}`, a catalog schema change; (b) write the promotion bot's user, with `login: "promotion-bot"`.
   - Recommendation: (a). The record then says honestly that no person approved it.
   - If (b): no schema change, but readers must know the bot's login means "policy".
5. **Where the index lives.** S4 suggested a branch on `supply-chain/bundles`. But the vetting bot is a Developer there, and CE protects branches by role only. So a fooled vetting job could write the index.
   - Options: (a) a new project `supply-chain/promotions`, where only `promotion-bot` writes; (b) a `promotions` branch on `bundles`.
   - Recommendation: (a). It costs one more project and keeps P.14's line clean.
   - If (b): the layout is the same, and only the repo URL changes for G5.
6. **Shared quarantine copies.** The intake stores a file once, even if two drops carry it.
   - Options: (a) keep the copy while an unvetted drop still lists it, and log `KEEP`; (b) always delete, so the other drop fails vetting with a missing file.
   - Recommendation: (a). AC3 then reads "only in approved, unless a `KEEP` names the drop that needs it".
   - If (b): a drop whose shared file was promoted first fails `IMAGE_MISSING` or `FILE_MISSING` and must be acquired again.

## Claude's calls

- **The stage lives in the vetting project.** The AC says the same pipeline promotes, and that puts the decision and the move in one view.
- **A generated child pipeline.** In CE it is the only way to show a manual job only when items wait.
- **A separate locked runner (`promote-job`).** It keeps P.14's identity apart, and it can move to the HSM host in Phase 2.
- **`resource_group: vetting` for the promote jobs.** vet-git01 has 7 GB, and the vetting job alone may take 1.8 GB.
- **Same path and tag in approved as in quarantine.** Then a hash finds the item in either place, and the downstream notes still hold.
- **The quarantine copy is deleted last, after the index commit.** A crash then leaves the item in both places, never in neither.
- **`promote-auto` catches up on any unfinished `auto` item.** A fault never strands an item.
- **The approve job takes only its own list, and re-reads each record.** The approver approves what they saw, never something newer.
- **`VET_DRY_RUN=true` makes the promote stage plan only.** A dry run writes nothing anywhere.
- **One "Docker - Delete unused manifests and images" task, daily at 02:25.** It runs before the 02:30 compact, after the 01:40 to 02:20 quiet window. The builder confirms its type id on Nexus 3.98.3.
- **No new image for S1.** `vet-tools` already has `skopeo`, `git-core`, Python 3.12 and `python3-jsonschema`.
- **The drop's own `drops/<drop>/` map stays in quarantine.** It is small, and it is the record of the crossing.
