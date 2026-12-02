# P1-F4-S7: promotion decision by policy (design)

- **Story:** P1-F4-S7, "Promotion decision by policy". Vault: [P1-F4 Vet](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F4%20Vet.md), section S7. Decision P.18 in [phased-plan](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/phased-plan.md). Gate rules: [P1-F1-S6 wd2l reuse](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/spikes/P1-F1-S6%20wd2l%20reuse.md).
- **Issue:** [#137](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/137)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F4-S5 (this batch, `docs/superpowers/specs/2026-11-27-p1-f4-s5-sbom-scans-design.md`); P1-F4-S4 vetting record (`origin/87-p1-f4-s4-vetting-record`); P1-F4-S3 catalog match (`origin/86-p1-f4-s3-catalog-match`); P1-F1-S9 add a product (`origin/100-p1-f1-s9-add-a-product`). All are treated as merged first.

## Goal and why

P.18 says what happens after a catalog merge: content flows by itself, unless policy says a person must look. This story is that policy. Each vetted item gets one decision: `auto` (promote with no click) or `approval` (a person must approve). Rejected items never promote.

The rule is wd2l's gate, unchanged, which already works in that project: **a Critical or High needs approval only when a fix exists.** A finding with no fix, and anything below High, promotes by itself.

**Changed after approval (Joe, 2026-11-28).** The approved design had one local change: every Critical needed approval, fix or not (P.18). Joe dropped it. A bootc image has thousands of findings with no fix. In view 0 of `drop-20261126-180-oci`, 141 of 31,797 findings are a fixable Critical or High (59 unique IDs). With the old rule, every bootc drop would wait for a person over findings nobody can fix.

Why it matters: if every update needs a click, people stop clicking and go around the chain. If nothing does, a Critical slips through. This puts a person only where one is needed.

## What's in and out

**In:**
- One decision per item, with every reason, in the verdict file and the S4 record.
- wd2l's `gate()` as it is, with no change to the vendored `vuln_gate.py` (Joe, 2026-11-28).
- `vuln-exceptions.json` in the vetting project, owned by the security owner.
- A bot issue in the vetting project for each rejected item.

**Out:**
- Promoting anything. P1-F5-S1 (G4) reads the decision and moves files.
- The approval itself. P1-F5-S1 fills the record's `approval` block.
- Policy as code in a policy engine (P3-F1).
- Notices for `approval` items. The promotion story lists what waits.
- New record fields. S5 reserved the `decision` block in the same schema change.

**Anti-goals.** These would fail the story even if every test passed.
- **A rejected item that can promote.** Its decision is `blocked`, always.
- **A decision with no reasons.** An `approval` always says why, finding by finding.
- **An exception that anyone can add.** A Developer must not be able to waive a Critical.
- **A silent auto when the scan didn't run.** A failed or missing analysis is `approval`.
- **A flood of duplicate issues.** One issue per rejected item, ever.

## The design

```mermaid
flowchart TD
  I["Item after S1-S3 checks,<br/>S5 analysis"] --> V{"verdict"}
  V -->|rejected| BL["blocked: REJECTED"]
  BL --> IS["Issue bot: one GitLab issue<br/>per rejected item"]
  V -->|not-checkable| NC["reason NOT_CHECKABLE"]
  V -->|passed| AN
  NC --> AN{"S5 analysis status"}
  AN -->|"skipped: raw or feed"| RF["no reason (call 2)"]
  AN -->|"skipped: ocp"| OC["reason NOT_ANALYSED (call 3)"]
  AN -->|failed| AF["reason ANALYSIS_FAILED"]
  AN -->|ok| G["vuln_gate.gate(findings, exceptions)"]
  X[("vuln-exceptions.json<br/>vetting project, main")] --> L["load_exceptions(today)"]
  L -->|valid| G
  L -->|"any problem"| EP["reason EXCEPTIONS_PROBLEM"]
  G --> R["CRITICAL, HIGH_FIXABLE, SECRET,<br/>OS_NOT_COVERED, VULN_DB_OLD"]
  RF & OC & AF & EP & R --> D{"any reason?"}
  D -->|yes| AP["approval"]
  D -->|no| AU["auto"]
  AP & AU & BL --> REC["verdict item + S4 record:<br/>decision block, same commit"]
  REC -.-> F5["P1-F5-S1 promotes auto,<br/>waits for a person on approval"]
```

### Where it runs

In `vet_drop`, right after S5's pass and before `records.build`. *(Claude's call: the decision lands in the same commit as the record it explains.)* `policy.decide(item, analysis, policy, cfg)` returns a `Decision`. The policy file is loaded once per run.

### The rules (AC1 to AC3)

In this order. Every rule that applies adds a reason; the first doesn't stop the rest.

| Case | Reason code | Outcome |
|---|---|---|
| verdict `rejected` | `REJECTED` | `blocked` (no other reasons) |
| verdict `not-checkable` | `NOT_CHECKABLE` (with the verdict code) | approval |
| analysis `failed` | `ANALYSIS_FAILED` (with its code) | approval |
| `ocp` item (not analysed) | `NOT_ANALYSED` | approval (call 3) |
| raw or feed file (not analysed) | none | auto (call 2) |
| a Critical with a fix | `CRITICAL` | approval |
| a High with a fix | `HIGH_FIXABLE` | approval |
| a secret in an image | `SECRET` | approval |
| a distro not covered, or none found | `OS_NOT_COVERED` | approval |
| any problem in the exceptions file | `EXCEPTIONS_PROBLEM` | approval |
| vuln DB older than 14 days | `VULN_DB_OLD` | approval (call 5) |
| none of the above | none | auto |

A Critical or High with no fix, and anything below High, add nothing, so they can promote by themselves (AC3, Joe 2026-11-28).

The grype-db feed item is always `not-checkable` (`NO_OFFLINE_CHECK`, as-built). So with AC1 as written, it always needs approval. That is about one click a week. *(Claude's call: it follows the story text; S5 call 5 explains why that DB deserves a look.)*

Each reason is `{code, detail, findings}`. `findings` lists `id package version` strings, all of them, from the full in-memory list, not S5's capped `gated` list. `detail` is cleaned with S2's `clean_label`.

### The gate rule (AC6)

wd2l's `gate()` gates `secret or (severity in GATED and fixable)`. S7 uses it as it is (Joe, 2026-11-28). The approved design had this local change, now dropped:

```python
# LOCAL CHANGE (P1-F4-S7): every Critical needs approval, fix or not (P.18)
if not (f["secret"] or f["severity"] == "CRITICAL"
        or (f["severity"] == "HIGH" and f["fixable"])):
    continue
# UPSTREAM:         if not (f["secret"] or (f["severity"] in GATED and f["fixable"])):
# END LOCAL CHANGE
```

So `vuln_gate.py` carries only S5's changes, and S5's `test_wd2l_copy.py` proves the rest matches commit `3afda90`. Exceptions for secrets work as in wd2l.

Joe confirmed on 2026-11-28 that the change only covers vulnerability findings. Secrets, items the checks couldn't decide, failed scans and the other reasons still need approval.

`decide` runs `vuln_gate.merge` on the findings before `gate`, as the page does. So a finding grype reports twice, such as a Go binary and its copy in a bootc image's ostree store, counts once (#138).

`fixable` is wd2l's: grype's fix state is `fixed`. `not-fixed`, `wont-fix` and `unknown` are not fixable.

### The exceptions file (AC4)

`vuln-exceptions.json` at the root of the vetting project, in wd2l's shape:

```json
{"_how": "One line per accepted finding. Ask the security owner.",
 "exceptions": [{"id": "CVE-2026-1234", "package": "git-lfs",
   "reason": "Not reachable: runner never calls git-lfs", "expires": "2026-12-20",
   "approved_by": "joe"}]}
```

- wd2l's `load_exceptions(doc, today)` checks it: all five fields, a real date, not expired, at most 90 days from the scan's date.
- An exception waives a finding with the same `id` and `package`, in any item. Waived findings go in the decision's `waived` list, with `approved_by` and `expires`.
- **Any problem in the file adds `EXCEPTIONS_PROBLEM` to every analysed item in the run.** *(Claude's call: the story lists "an exceptions-file problem" as a reason, and wd2l fails its whole gate the same way. An expired line is a prompt to review it.)*
- A file that isn't valid JSON is the same: every analysed item needs approval, and the log says `WARN EXCEPTIONS <why>`. It is never a fault, so vetting carries on.
- A unit test in the vetting MR pipeline checks the file's shape and that `(id, package)` pairs are unique. Expiry is checked by the job on its own date.

**Who can change it.** GitLab CE has no code owners or required approvers (S9 found the same). So the only control CE has is who can merge to the vetting project's `main`. See call 1. With the recommended option:
- the security owner is the only Maintainer of the vetting project;
- `main` is protected: Maintainers merge, no one pushes;
- Developers, such as `vet-dev`, can propose an MR but can't merge it.

`gitlab_checks.yml` gains a check that `main` is protected this way and that `vet-dev` is no more than a Developer. In the lab, `root` is the Maintainer and stands in for the security owner, as it does for every merge. The as-built page says so plainly.

**Lab path versus production path.** In production, an exception is an MR in the vetting project. In the lab, the vetting project is seeded from GitHub, so a lasting exception is a GitHub PR and then a seed MR. The seed MR shows the file's diff, so a GitLab-only edit can't be overwritten unseen.

### Recording it (AC5)

The S4 record's `decision` block (reserved by S5):
- `result`: `auto`, `approval` or `blocked` (the name P1-F5-S1's design reads);
- `reasons`: the list above;
- `waived`: `{id, package, approved_by, expires}` for each waived finding;
- `policy_commit`: `CI_COMMIT_SHA`, the vetting project's commit, which holds both the code and the exceptions file;
- `exceptions_sha256`: the file's sha256, so an auditor can tell which list applied;
- `decided_at`: UTC, ending in `Z`.

The verdict item gets the same block. `CI_COMMIT_SHA` joins the variables that must be set, so a missing one is `ERROR BAD_CONFIG`. A new log line follows `RECORDS`: `DECISION <drop> auto=<n> approval=<n> blocked=<n>`. `OK`, `SUMMARY` and `RECORDS` don't change.

### The issue bot (AC7)

After the run's commits are pushed, `issues.IssueBot` makes sure each rejected item has one open or closed issue in the vetting project.
- **Key:** `vet-key:<drop>:<16 hex of sha256(item path)>`, on its own line in the description. One paged listing reads the keys: issues with label `vetting-rejected`, open or closed, created from one day before the oldest drop date being reconciled. Drops dated after tomorrow (UTC) are skipped with a `WARN ISSUE` line.
- **Reconcile:** each run checks every verdict file whose drop date is in the last 14 days (`VET_ISSUE_DAYS`, a module constant in `vet_drops.py`, not a setting). So an issue that failed to open is tried again next hour. *(Claude's call: no extra state to keep, and no duplicates.)*
- **Title:** `Rejected: <code> in <drop> (item <hex8>)`. The drop name and code are checked patterns, so no DMZ text is in the title.
- **Body:** the drop, the verdict code and detail, each check's result, and the item path inside a fenced code block. DMZ text is cleaned with `clean_label`, and the fence is longer than any backtick run in it. *(Claude's call: GitLab runs quick actions like `/close` and pings `@names` in descriptions; a code block stops both.)*
- **Token:** a project access token `vetting-issue-bot` on the vetting project, role Reporter, scope `api`, 364 days. It is made and kept like the existing `vetting-bot` token: `{{ lab_secrets_dir }}/vet-git01-vetting-issue-bot-token` on the control node, and CI variable `VET_ISSUE_TOKEN`, masked and protected. MR pipelines never see it.
- **Failure:** `ERROR ISSUE <drop> <why>`. The verdicts are already pushed, so nothing else changes, and the next run tries again. The job ends non-zero, so the pipeline shows red.
- The label `vetting-rejected` is made by `vetting_job.yml`, not the bot.
- A dry run prints `PLAN ISSUE <drop> <hex8>` and calls nothing.

## Interfaces

**Offered to later stories:**
- **P1-F5-S1 (G4):** the record's `decision.result`, `reasons`, `waived`, `policy_commit`, `exceptions_sha256`, `decided_at`. These match the names P1-F5-S1's draft assumes, plus `blocked`, `waived` and `exceptions_sha256`. `auto` may promote with no person. `approval` needs the manual job, which fills `approval`. `blocked` never promotes. The same block is in `vetting/<drop>.json` items.
- **P1-F5-S2 (G4):** OpenShift items are `approval` with `NOT_ANALYSED` (call 3).
- **P1-F1-S8 (G5):** nothing direct. Its bot MR comes after promotion, so an `approval` item delays it until a person approves.
- **P1-F4-S6 (G2):** no change; S7 runs inside the same job.
- **P1-F1-S9 (in flight):** `catalog/ADDING.md` step 6 gets a line on what `approval` means for a new product, as S9's spec asks of S7.

**Assumed from earlier stories:**
- **S5 (G3, this batch):** `Analysis` with `status`, `code`, `coverage`, full `findings` in memory (wd2l `grype_findings` and `trivy_findings` shape), `vuln_db.age_days`; the reserved `decision` block in the schema; the vendored `bin/wd2l/vuln_gate.py` and its copy test.
- **S4 (in flight):** `records.build`, the `RECORDS` line, the verdict item shape, `commit_push`.
- **S2 (merged):** `scan.clean_label`, `LABEL_MAX`.
- **`vetting_job.yml`:** the `vetting-bot` token pattern and the CI variable list.

## Acceptance criteria

1. Every item in a verdict file and its records has `decision.result`. A rejected item is always `blocked`. A `not-checkable` item is never `auto`.
2. Unit tests cover each rule in the table, one test each. They include a Critical with a fix (`approval`), and a Critical and a High with no fix (`auto`).
3. An exception with the matching `id` and `package` waives a finding and is listed in `waived`. Expired, over 90 days, or missing a field gives `EXCEPTIONS_PROBLEM` on every analysed item.
4. `vuln_gate.py` has no S7 change (Joe, 2026-11-28). S5's copy test passes.
5. The record holds `policy_commit` (the pipeline's `CI_COMMIT_SHA`) and `exceptions_sha256`. Both validate against the schema.
6. Live: `vet-dev` opens an MR that changes `vuln-exceptions.json` and can't merge it. `gitlab_checks.yml` passes its new protection check.
7. Live: re-vetting the EICAR drop opens one issue in the vetting project. A second run opens no second issue.
8. Live: the latest OCI and RPM drops get decisions. At least one item is `auto` and one is `approval`, with reasons.
9. The log keeps `OK`, `SUMMARY` and `RECORDS` unchanged and adds `DECISION`.
10. One to three screenshots in `lab/tools/screenshots/`. The spec and plan are copied to the vault.

## The live proof

Outside :47 to :58 and 01:40 to 02:20 UTC, with Joe's go-ahead.

1. Run `vetting_job.yml -e vetting_schedule_active=true` (the token, the variable, the label). Merge the vetting seed MR.
2. `VET_AGAIN=<latest -oci drop>`. The gitlab-runner image should be `approval`, with `CRITICAL` or `HIGH_FIXABLE` on the git-lfs Go findings.
3. `VET_AGAIN=<latest -rpm drop>`. Expect a mix: RPMs with no gated findings are `auto`.
4. `VET_AGAIN=drop-20261127-5050629-raw` (the EICAR test drop). One issue opens. Run the pipeline again: no second issue.
5. As `vet-dev`, open an MR in GitLab that adds one exception for a runner finding. Show that `vet-dev` can't merge. As `root` (the lab's security owner), merge it.
6. `VET_AGAIN=<latest -oci drop>`. The finding is in `waived`. Then a second MR, merged by `root`, removes the exception. The file is back at the seeded version, so the next seed update has no diff.

**Screenshots:** `p1-f4-s7-decision.png` (a record's `decision` block, approval with reasons), `p1-f4-s7-issue.png` (the bot's issue), `p1-f4-s7-exception-mr.png` (`vet-dev`'s MR with merge blocked). No tokens are on screen.

## Cost in the lab

- **Time:** the decision is pure Python on in-memory data, under a second per drop. Each run adds one issue-list API call, plus one per new rejected item.
- **Disk:** the `decision` block adds a few KB per record. An item with many findings lists them all, so gitlab-ee's records may reach about 100 KB each.
- **Memory:** none worth measuring.
- **A new secret:** the issue bot's token. Joe backs it up with the usual script.

## Risks

- **`root` bypasses the merge rule.** An admin can always merge. That gap is the same for every GitLab control in the lab, and the as-built page says so.
- **Approval fatigue.** Weekly gitlab-ee and runner bumps will often carry a fixable Critical or High, so some will need a click. Findings with no fix don't (Joe, 2026-11-28). The page and the reasons list keep each click short. Exceptions handle known, reviewed findings.
- **A false `auto` from a thin DB.** S5's sanity check and the age rule (call 5) limit it. Third-party RPMs are call 4.
- **The token expires in 364 days.** `vetting_job.yml` makes it again when GitLab refuses it, as for `vetting-bot`.
- **An expired exception sends everything to approval.** That is meant, but it surprises people. The log's `WARN EXCEPTIONS` line names the line to fix.

## Calls for Joe

1. **Where the exceptions file lives, given CE has no code owners.** (A) In the vetting project, with the security owner its only Maintainer. (B) A separate project, `supply-chain/vetting-policy`, that the job reads like the catalog. **Recommend A:** it is the story's text, and whoever merges the vetting code can change the gate anyway, so one owner is the honest control. If B, add a project, a job-token allowlist entry, and a second commit in the record.
2. **Raw and feed files, which have no SBOM.** (A) `auto` when they passed. (B) `approval`. **Recommend A:** a person already approved the pin in the reviewed catalog, and a click on every weekly ClamAV DB would push people around the chain. If B, every feed drop waits for a person.
3. **OpenShift archives, which S5 doesn't analyse.** (A) `approval`. (B) `auto` when they passed S1's checks. **Recommend A:** nothing has scanned their images for holes yet. If B, P1-F5-S2 can promote OpenShift content with no person.
4. **Third-party RPMs (EPEL, GitLab), which the AlmaLinux data doesn't cover.** (A) Covered when the DB has data for `el10`. (B) Not covered, so `approval`, unless a new catalog field says otherwise. **Recommend A for Phase 1:** grype still matches the Go and Java code inside them, and B makes every runner bump wait. If B, S3's catalog schema gains a field.
5. **A rule for an old vuln DB, not in the story.** (A) Add `VULN_DB_OLD` when the DB is over 14 days old (two missed weeks, P.16). (B) No age rule. **Recommend A:** an old DB makes `auto` mean less, and it costs nothing when the feed runs weekly. If B, the age is only shown.
6. **The issue bot needs a new token.** (A) A project access token with Reporter role, as designed. (B) Leave AC7 to a later story. **Recommend A:** it reuses the `vetting-bot` pattern, and its rights reach only the vetting project. If B, rejected items show only in verdict files.

## Claude's calls

- **Every item gets a decision, with `blocked` for rejected:** P1-F5-S1 reads one field for every item.
- **All reasons are kept, not just the first:** a reviewer sees the whole picture in one place.
- **Reasons list every finding from the full list:** AC5 says every reason, and S5's 500 cap is for display.
- **A file problem applies to every analysed item:** the story lists it as a reason, and wd2l fails the whole gate the same way.
- **Bad JSON in the exceptions file is approval, not a fault:** vetting goes on, and nothing auto-promotes on a broken policy.
- **Secrets can be waived, as in wd2l:** S7 doesn't change the gate.
- **The grype-db feed item needs approval each week:** that is AC1 as written.
- **The issue bot reconciles over 14 days:** a failed issue is retried with no extra state.
- **DMZ text goes in a code block, never the title:** this stops quick actions, mentions and links.
- **The live exception is made and removed in GitLab:** it shows the production path and leaves the seeded file unchanged.
