---
type: Spec
description: "PC-F1-S1 design: a read-only playbook copies all nine projects on both lab GitLabs into snapshots/<date>/gitlab/, as plain trees, git bundles and readable settings and activity, and a shared secret scan clears it before commit."
story: PC-F1-S1
issue: 186
status: draft
created: 2026-11-30
---
# PC-F1-S1: GitLab snapshot (both instances)

Issue [#186](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/186). Feature PC-F1, "PoC close-out". Vault: [PC-F1 PoC close-out](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/PC-F1%20PoC%20close-out.md). Plan: `docs/superpowers/plans/2026-11-30-pc-f1-s1-gitlab-snapshot.md`.

- **Base:** main `70cface`, after P1-F8-S4 (#185). Phase 1's code is done and merged.
- **Runs beside:** PC-F1-S2 (#187), which records the rest of the lab. The two stories share a snapshot root and a secret scan. This story builds the scan, and S2 reuses it.
- **Settles:** the vault note's eight candidate acceptance criteria. The settled list is under "Acceptance criteria" below.

## Goal and why

The story: "As someone learning this architecture, I want a readable copy of every lab GitLab project as it actually was, so that I can see the real catalog, manifests and pipelines without reading the Ansible that seeded them."

The lab's real state lives on two GitLab servers. Ansible built them, but many things then happened that no file in this repo shows. Bots opened MRs, pipelines ran, and records piled up. A reader of this repo sees the recipe, not the meal.

This story copies what the GitLabs hold into the repo, once, at the end of Phase 1. It is a frozen, readable record. S3 (the rebuild guide) and S4 (the show-and-tell) both read it. The same playbook runs again at the end of Phases 2 and 3, so it must be re-runnable.

The hard part is safety. The GitLabs hold tokens, passwords and keys in several places. None may reach GitHub. So the design keeps secret values off disk where it can, cuts every export down to named fields, and scans the result twice before commit.

## What's in and out

**In:**
- All nine projects. On vet-git01: `catalog`, `manifests`, `bundles`, `intake`, `vetting`, `promotions` and `release`. On dmz-git01: `acquire` and `catalog`.
- For each project: the default branch as a plain tree, and a git bundle with every branch and tag.
- The settings that make the design work. These are protected branches and tags, approvals, CI/CD variable names and flags, schedules, members, access tokens (names and scopes only), the job token scope and environments.
- For each host: the GitLab version, the group and its members, the runners, the users and the token list (names and scopes only).
- Activity, as examples. These are the newest merged MRs and their notes, the newest pipelines and their jobs, one log per job name, and the newest nightly's acquisition records.
- A shared secret scan, `lab/tools/secret_scan/`, that S2 reuses.
- READMEs that say what each part is, what was left out and why, and which repo files built it.

**Out:**
- Values of any CI/CD variable, token, password or key. Names and flags only.
- Application settings and webhooks. Both can hold secrets, and neither shapes the design.
- Deploy keys, issues, wikis, the container and package registries, and audit events. The lab doesn't use them for the design. The probe counted them (0 deploy keys and 0 webhooks on all nine projects), and the README says so.
- Job artifacts, except the acquisition records. Vetting's artifacts alone are 151 MB.
- Triggering any pipeline. The snapshot reads what exists (Ruling 9 in the plan).

**Anti-goals.** Any of these fails the story:
- **A secret value in the repo,** in any file, any bundle object or any commit.
- **A write to a GitLab.** The playbook only sends GET requests and git clones.
- **A raw API answer copied into the snapshot.** Every exported field is on a named allow-list.
- **A snapshot that can't be checked.** Each bundle verifies, and each tree matches its bundle's default branch.

## The design

Everything runs on the PXE VM, in the lab tools container. No play targets a lab host. The only lab contact is HTTPS GET to the two GitLab APIs and `git clone` over HTTPS.

```mermaid
flowchart LR
  subgraph PXE["PXE VM: lab tools container, run from ~/pc-f1-s1-lab"]
    PB["gitlab_snapshot.yml<br/>(localhost only)"]
    H["files/gitlab_snapshot.py<br/>plan, pick, render, check"]
    TMP[".gitlab-snap/&lt;stamp&gt;/tmp<br/>raw answers, clones<br/>(removed in always:)"]
    OUT[".gitlab-snap/&lt;stamp&gt;/out/snapshots/&lt;date&gt;/gitlab/"]
    SCAN["lab/tools/secret_scan/scan.sh<br/>gitleaks + known values"]
    SEC[("~/bootc/lab/.lab-secrets<br/>read in memory only")]
  end
  V["vet-git01<br/>7 projects"]
  D["dmz-git01<br/>2 projects"]
  W["Windows worktree<br/>snapshots/&lt;date&gt;/gitlab/"]
  GH["GitHub (private repo)"]

  PB -- "GET, no_log" --> V
  PB -- "GET, no_log" --> D
  PB -- "git clone --bare<br/>header from env, no_log" --> V
  PB -- "git clone --bare" --> D
  PB -- "plain reads" --> TMP
  PB -- "credential reads<br/>via stdin, not kept on disk" --> H
  TMP --> H
  H -- "allow-listed YAML,<br/>trees, bundles, logs, records" --> OUT
  SCAN -- "reads" --> OUT
  SEC -- "known values" --> SCAN
  OUT -- "tar + scp + sha256<br/>(controller)" --> W
  W -- "commit, PR" --> GH
```

### How one run goes

```mermaid
sequenceDiagram
  participant C as Controller (Windows)
  participant P as gitlab_snapshot.yml
  participant H as gitlab_snapshot.py
  participant G as GitLab API (each host)
  participant S as scan.sh
  C->>P: run-tools.sh ansible-playbook ... (outside 01:40-02:35 UTC)
  P->>P: window check, make work dir
  loop each host, then each stage: base, projects, detail, activity, records, artifacts
    P->>H: reads <work> <host> <stage>
    H-->>P: list of reads, each marked plain or sensitive
    P->>G: GET plain reads, saved to tmp/raw
    P->>G: GET sensitive reads, kept in memory (no_log)
    P->>H: pick-batch (stdin, no_log)
    H-->>H: keep allow-listed fields in tmp/picked
  end
  P->>G: git clone --bare each project (header from env, no_log)
  P->>P: bundle create, bundle verify, archive, for-each-ref, log
  P->>H: render, then check, then people
  P->>P: always: remove tmp/
  C->>S: scan.sh .gitlab-snap/<stamp>/out
  S-->>C: SCAN CLEAN, exit 0
  C->>C: review people list, then tar, scp, sha256, copy, commit
```

### The stages

The helper plans each stage from the answers saved before it. This copies the shape of `gate1_trace.yml`, which worked. The plan's "reads" table gives every path.

| Stage | Reads, per host | Plans from |
|---|---|---|
| `base` | version; all projects; all runners; users; the token list; instance CI variables; the group, its members, variables and access tokens | nothing |
| `projects` | each project's object, protected branches and tags, approvals and approval rules, variables, schedules, members, access tokens, job token scope and allow-lists, environments | `base` |
| `detail` | each default branch head; each schedule in full; each runner in full; merged MRs; pipelines; jobs | `projects` |
| `activity` | each MR's notes and approvals; each pipeline's jobs and bridges; one job log per job name | `detail` |
| `records` | acquire only: the newest nightly pipeline and its jobs | `detail` |
| `artifacts` | acquire only: the artifacts of each `acquire-*` job in that pipeline | `records` |

The git clones run after `projects`, because they need each default branch.

### Keeping secrets off disk

Four layers, in order. Each one alone should be enough. Together they make a leak need four separate mistakes.

1. **Sensitive reads are never kept on disk.** Some answers can carry a value: CI variables, the project and group objects, runner details, schedule details and token lists. The playbook keeps these in memory with `no_log: true`. It passes them to the helper on stdin, and the helper keeps only allow-listed fields. Ansible may hold a task's arguments in a temp file inside the `--rm` container for a moment. Nothing sensitive reaches `out/` or `tmp/`, and the scan still covers `out/`. A unit test asserts which paths the planner marks sensitive.
2. **Allow-lists, not deny-lists.** The helper writes only named fields for each kind of answer. A new field GitLab adds later is dropped, not copied. Raw JSON never reaches `out/`.
3. **Job logs are cut and redacted.** Logs are free text, so allow-lists can't help. The helper strips token shapes, URL passwords, auth headers and private key blocks. It counts what it removed, per log.
4. **The scan.** `scan.sh` runs gitleaks and a known-values check over `out/` before anything leaves the PXE VM.

The git clone never puts the token in a URL, an argument, a config file or a log. It passes an HTTP Basic authorization header, built from `oauth2` and the token, through git's `GIT_CONFIG_COUNT` environment variables. `catalog_import_checks.yml` and the seed's `gitrepo.py` already do this. The task has `no_log: true`, and the clone's config holds no credential afterward.

### The git bundle and the plain tree

- `git clone --bare` fetches every branch and tag, and nothing else. GitLab's hidden refs, such as `refs/merge-requests/*`, stay out.
- `git -c pack.threads=1 bundle create <p>.bundle --branches --tags` makes the bundle. One thread keeps the pack the same from run to run, as far as git allows. `git bundle verify` then checks it.
- `git archive` writes the default branch as a tar. The helper extracts it with Python's `tarfile` "data" filter, which refuses links that leave the folder.
- `refs.yaml` lists every branch and tag with its commit. The helper checks the default branch's commit against the API's answer for that branch. A mismatch means a commit landed mid-run, so the run stops and says to run again.
- A symlink, a submodule or a path Windows can't hold stops the run. The repo is used from Windows, and a broken checkout there is worse than a missing file. The path limit is 200 characters from the repo root, counting the `snapshots/<date>/gitlab/<host>/<project>/tree/` prefix. The longest path on vet-git01 is about 198. The README tells Windows readers to set `git config core.longpaths true`. The plan's Task 7 re-measures on the default branch.

### Activity: how much

The aim is examples a reader can follow, not a full history. The bundles already hold every commit.

- **Merged MRs:** the newest 30 per project, by merge time. Each has its notes, including system notes such as "approved" and "merged", and its approvals. Promotions has 166 commits, so 30 keeps it readable.
- **Pipelines:** the newest 10 per project, with their jobs and bridges.
- **Job logs:** one per job name per project. It is the newest successful run, or the newest failed run if none succeeded. Each log keeps its first 1,500 and last 1,500 lines, with a marker line between. The jobs read takes the newest 100 jobs per project (`snap_jobs_limit`), so a job name whose runs are all older has no log. The README says so.
- **Acquisition records:** from the newest "acquire (nightly)" pipeline on dmz-git01. It must have succeeded and finished less than 26 hours before the run. If not, the run stops and says why.

Why not trigger a fresh acquire run? A real run is a change, not a read. It sends a drop to vet-store01, which starts intake, vetting and the ledger. A check run with no upload moves gigabytes and records content that was never sent. The nightly runs every day at 02:00 UTC, so the newest one is always fresh enough.

### Output layout

```text
snapshots/
  README.md                       index of both subtrees (S2's line says "added by #187")
  <date>/
    gitlab/
      README.md                   what each part is, what was left out, which files built it
      snapshot.yaml               when, which versions, which limits, which records
      SHA256SUMS                  every file below, so a copy can be checked
      <host>/                     vet-git01, dmz-git01
        instance.yaml             version, instance CI variable names, users, token list
        group.yaml                the group, its members, variable names and access tokens
        runners.yaml              each runner: tags, flags, projects, version
        <project>/
          tree/                   the default branch, as plain files
          <project>.bundle        every branch and tag, full history
          refs.yaml               each branch and tag, and its commit
          settings.yaml           project settings, protection, approvals, variable names, schedules,
                                  members, access tokens, job token scope, environments
          merge-requests/
            index.yaml            the MRs kept, newest first
            mr-<iid>.yaml         one MR, its notes and its approvals
          pipelines.yaml          the newest pipelines and their jobs
          job-logs/
            index.yaml            which job each log came from, its cut and its redaction count
            <job-name>.log
          records/                acquire on dmz-git01 only
            source.yaml           the pipeline and jobs the records came from
            <job-name>/...        the files exactly as the job wrote them
```

- **Format.** YAML, because a reader can scan it and git can diff it. Multi-line text, such as an MR description, uses YAML's block style.
- **Stable order.** Keys are sorted. Every list has a defined sort key, listed in the appendix. So two runs of an unchanged lab give the same files, except `snapshot.yaml` and `SHA256SUMS`.
- **No noise.** Fields that change on their own are dropped. These include a runner's contact time, IP address and online status, a project's last activity, and a schedule's next run.
- **A static header** on each YAML file names what it is and the playbook that made it. It holds no date, so it never makes a diff.
- **Line endings.** `.gitattributes` gets `snapshots/** -text`, so git stores every file's exact bytes. The records' `SHA256SUMS` must still match after a checkout on Windows. Bundles are also marked `binary`.
  - A `.gitattributes` or `.gitignore` inside a tree is kept as it is. A nested `.gitattributes` can override the root rule, and a nested `.gitignore` can hide files from `git add`. All files are LF, so this is accepted. The plan's Task 7 checks by `git ls-files --eol` and by file count.

### The secret scan (shared with S2)

`lab/tools/secret_scan/scan.sh <dir>` runs on the PXE VM. It needs only bash and podman on the host.

- **Exit codes:** 0 clean (it prints `SCAN CLEAN`), 1 findings, 2 the scan could not run.
- **Output:** one line per finding, `<path>:<line>: <rule>`, with the path from the lab copy root. A finding in a bundle object reads `<bundle path>:object <sha>: known-value <name>`. `known_values.py` alone prints paths relative to the folder it scans, and `scan.sh` adds the prefix. It never prints a matched value.
- **The folder must be inside the lab copy that holds `scan.sh`.** The known-values part runs in the tools container, which sees only the lab copy and `~/bootc`. Any other folder exits 2.

It has two parts:

1. **gitleaks**, in its own container, pinned by digest. The probe records the digest. It runs with `--network none`, a read-only mount and `--redact`. A template report writes only the file, line and rule.
   - `gitleaks dir` scans every file.
   - Each `*.bundle` is cloned inside the container, and `gitleaks git` scans its whole history.
   - `gitleaks.toml` extends the default rules. Its allow-list holds only 64-character sha256 values and reviewed path-and-rule pairs. Each pair has a comment saying why.
2. **Known values.** `known_values.py` reads every private file in `.lab-secrets` into memory. It then looks for each value, byte for byte, in every file and in every bundle object.
   - **Private files** are all but `*.pub`, `*.crt` and `known_hosts*`.
   - **Values per file:** a one-line file gives its trimmed text. A token file also gives its `glpat-` form. A PEM file gives each base64 body line. A JSON file gives each string under a key that names a secret (such as `auth` or `password`), and the password half of a decoded `auth`.
   - **Extra forms:** the base64 of each value, its URL-encoded form when that differs, and the base64 of `oauth2:` plus the `glpat-` form. That last one is what an auth header would carry.
   - **Refusals (exit 2):** a value shorter than 12 characters, since it would match ordinary text; and a file whose shape isn't one of the above. A refusal makes the controller look, rather than letting a secret slip past unchecked.
   - It is standard library only, and it never prints, logs or writes a value.

### Personal data

Commit history carries names and emails, and the bundles must keep them. So the helper's `people` command lists every distinct name and email in the bundles and the YAML. The controller reads run 2's list before the transfer, since run 2 is the one committed. The probe's 14 entries are pre-approved: lab bots, `Administrator` at `example.com`, the lab's own `Claude Code` and `live run` identities, and the vetting developer at a lab domain. The plan lists them. Any other address stops the run until Joe decides. GitLab user emails are never exported, since the allow-lists leave them out.

### Moving it to Windows

Only the controller can reach the PXE VM. After a clean scan:

1. On the PXE VM, tar `out/snapshots` and print its sha256.
2. `scp` the tar to an empty folder in the Windows scratchpad, with the Windows OpenSSH client. Check that the sha256 matches.
3. Extract it into a second empty scratchpad folder, and copy `snapshots/<date>/gitlab/` into the worktree.
4. Run `sha256sum -c SHA256SUMS` in the worktree copy, and `git bundle verify` on each bundle.

### Re-running it

- Each run writes a new work folder, `.gitlab-snap/<stamp>/`. That folder is git-ignored.
- The story runs it twice. Run 1 tests the path. Run 2's output is the one committed. The helper's `compare` command lists every difference between the two. Each must be `snapshot.yaml`, `SHA256SUMS`, a bundle, or real new lab activity.
- A later run on another day makes a new dated folder. `git diff --no-index` between two dated folders shows what changed in the lab.
- A run on the same day replaces that day's `gitlab/` folder (`git rm -r` first).
- The tmp folder, with the raw answers and clones, is removed in `always:`, even after a failure. `-e snap_keep_raw=true` keeps it for debugging. That flag is for the PXE VM only.

## Interfaces

- **Playbook:** `lab/playbooks/gitlab_snapshot.yml`, one play on localhost.
  - `snap_date`: default today in UTC. It must match `^\d{4}-\d{2}-\d{2}$`.
  - `snap_hosts`: default `[vet-git01, dmz-git01]`.
  - `snap_work`: default `/work/.gitlab-snap/<UTC stamp>`.
  - `snap_expected`: the nine projects, by host. A mismatch with the group's projects stops the run and names each extra or missing one.
  - `snap_mr_limit` 30, `snap_pipeline_limit` 10, `snap_jobs_limit` 100, `snap_left_out` `{deploy_keys: 0, webhooks: 0}` (the probe's counts, written to `meta.json` for the README), `snap_log_head` 1500, `snap_log_tail` 1500, `snap_records_max_age_h` 26, `snap_keep_raw` false.
- **Task files:** `tasks/gitlab_snap_host.yml` (one host: stages, clones) and `tasks/gitlab_snap_fetch.yml` (one list of reads).
- **Helper:** `lab/playbooks/files/gitlab_snapshot.py`, run as `python3 -I`. No network and no subprocess.
  - `reads <work> <host> <stage>` prints a JSON list of `{save, path, sensitive, missing_ok, kind}`.
  - `pick-batch <work> <host>` reads `[{save, status, json}]` on stdin and writes allow-listed JSON under `tmp/picked/`.
  - `plan-git <work> <host>` prints a JSON list of `{project, url, default_branch}`.
  - `render <work> --date <date>`, `check <work> --repo <root>`, `people <work>`, and `compare <outA> <outB>`.
  - Exit 0 is done, 1 is a failed check, 2 is a `Fault` (bad input, a full page, a moved branch).
- **Scan:** `lab/tools/secret_scan/scan.sh <dir>` and `known_values.py --from <folder> <scan dir>`, where `--from` names the secrets folder. `SCAN_SECRETS` overrides the secrets folder, for tests only. It is a host path inside the lab copy, and `scan.sh` passes its container form to `known_values.py`.

## Acceptance criteria

These settle the vault note's candidates.

1. **Every project, in full.** All nine projects are under `snapshots/<date>/gitlab/<host>/<project>/`. Each has `tree/`, `<project>.bundle` and `refs.yaml`. Each bundle passes `git bundle verify`. Each tree equals `git archive` of the bundle's default branch, and that branch's commit equals the API's.
2. **Settings, without values.** `settings.yaml`, `group.yaml`, `runners.yaml` and `instance.yaml` hold the fields in the appendix. CI variables show key, type, scope and flags, never a value. A unit test feeds fake values through every sensitive kind and finds none in the output.
3. **Activity, as examples.** Each project has its newest 30 merged MRs with notes and approvals, and its newest 10 pipelines with jobs. It has one cut, redacted log per job name found in its newest 100 jobs. `acquire` has the records of the newest nightly, which succeeded less than 26 hours before the run, with `source.yaml` naming it. Each line of the records' `SHA256SUMS` whose file is in the extract checks out. A line for a file that is not in the artifact is skipped, and a job that made no `SHA256SUMS` is fine.
4. **No secrets reach GitHub.** `scan.sh` prints `SCAN CLEAN` over the final `out/` folder before transfer. The playbook's tasks that send a token are all `no_log: true`, and a unit test proves it.
5. **READMEs.** `snapshots/README.md` indexes both subtrees. `gitlab/README.md` says what each part is, what was left out and why, and which repo files built each project. Every path it names exists in the repo.
6. **Read-only and re-runnable.** A unit test proves the playbook only reads. Run 2 follows run 1 on the same day, and `compare` explains every difference.
7. **Small enough.** The `gitlab/` folder is under 40 MB, and no file is over 50 MB. The measured total is about 12 MB of repos plus logs and records.
8. **Recorded.** `docs/as-built/05-lab-and-operations.md` gets a "Snapshots of the lab as built" section, and `python docs/as-built/check_pages.py` passes. `cross-enclave-architecture.md` gets a change-log line. `lab/README.md` gets step 30.
9. **Screenshots:** one to three, with no secrets, under the vault's `screenshots/PC-F1-S1/`.
10. **Design and plan in Obsidian:** synced with `python docs/superpowers/sync_to_vault.py`, after commit and again after merge.

## Live proof

- Run 1 and run 2 of `gitlab_snapshot.yml`, each ending in `check` OK and the people list.
- `scan.sh` exiting 0 on run 2's `out/`.
- `compare` between run 1 and run 2.
- On Windows: `sha256sum -c` and `git bundle verify` on the committed copy.

## Cost

- **Reads:** about 9 projects times 15 to 60 reads, so a few hundred GETs per run. The probe measures the time. Expect 5 to 15 minutes.
- **Repo growth:** about 15 MB per snapshot, mostly bundles. A snapshot is made three times in the project's life.
- **Lab load:** reads only. Nothing runs on a lab host.

## Risks

1. **A secret in free text.** An MR description, note or job log could hold one. Layer 3 (redaction) covers job logs only. MR descriptions and note bodies rely on the allow-list and the scan (layer 4). The scan's known-values part catches lab secrets even in shapes gitleaks doesn't know.
2. **A new API field carries a value.** The allow-lists drop it.
3. **A known value is short or common.** `known_values.py` refuses values under 12 characters, so the controller handles them by hand.
4. **A commit lands mid-run.** The branch check stops the run, and the controller runs it again. Starting at :00 or :31 past the hour helps, since lab jobs cluster in the quiet windows.
5. **More than one page of something.** Each list read asks for 100 items. A full page stops the run, since the rest would be silently missing. The one exception is the jobs list, which is a stated limit of the newest 100 (`snap_jobs_limit`), because three real lists fill a page. The probe found every other list far under 100.
6. **The nightly failed or is stale.** The run stops and says so. The fix is to look at the nightly, not to trigger one.
7. **Personal data in history.** The people review catches it before the transfer.
8. **CRLF or path trouble on Windows.** `-text` on `snapshots/**`, the 200-character path check and the `core.longpaths` note cover it.

## Appendix: what each kind keeps

Fields not listed are dropped. A missing field is written as absent, not as an error. Lists are sorted by the key in brackets.

- **Version:** `version`, `revision`.
- **Project list, runner list and schedule list** (planning only, never rendered) [`id`]: for projects, `id`, `name`, `path`, `path_with_namespace`. For runners and schedules, `id`, `description`.
- **Project** (sensitive): `id`, `path_with_namespace`, `name`, `description`, `default_branch`, `visibility`, `merge_method`, `squash_option`, `only_allow_merge_if_pipeline_succeeds`, `only_allow_merge_if_all_discussions_are_resolved`, `allow_merge_on_skipped_pipeline`, `remove_source_branch_after_merge`, `merge_requests_access_level`, `builds_access_level`, `issues_access_level`, `wiki_access_level`, `ci_config_path`, `ci_default_git_depth`, `ci_forward_deployment_enabled`, `ci_job_token_scope_enabled`, `ci_separated_caches`, `build_timeout`, `auto_cancel_pending_pipelines`, `shared_runners_enabled`, `group_runners_enabled`, `public_jobs`, `restrict_user_defined_variables`, `ci_pipeline_variables_minimum_override_role`, `keep_latest_artifact`, `printing_merge_request_link_enabled`, `resolve_outdated_diff_discussions`, `topics`.
- **Group** (sensitive): `id`, `full_path`, `name`, `description`, `visibility`, `default_branch_protection_defaults`, `project_creation_level`, `subgroup_creation_level`, `require_two_factor_authentication`, `shared_runners_setting`, `request_access_enabled`, `share_with_group_lock`.
- **Protected branch** [`name`]: `name`, `allow_force_push`, `code_owner_approval_required`, and for each of `push_access_levels`, `merge_access_levels` and `unprotect_access_levels`: `access_level`, `access_level_description`, `user_id`, `group_id`, `deploy_key_id`.
- **Protected tag** [`name`]: `name`, and `create_access_levels` with the same sub-fields.
- **Approvals and approval rules:** the whole answer if 200, else `{status: <code>, note: "not available in GitLab CE"}`. The probe checks which.
- **CI variable** (sensitive) [`key`, `environment_scope`]: `key`, `variable_type`, `environment_scope`, `protected`, `masked`, `hidden`, `raw`, `description`. Never `value`.
- **Schedule** (sensitive) [`description`]: `id`, `description`, `ref`, `cron`, `cron_timezone`, `active`, `owner.username`, and each variable's `key` and `variable_type`. The helper also keeps `last_pipeline.id` in `tmp/picked/` for planning, but never renders it.
- **Member** [`username`]: `username`, `name`, `access_level`, `state`, `expires_at`.
- **User** [`username`]: `username`, `name`, `state`, `bot`, `is_admin`. Never an email.
- **Access token and token list** (sensitive) [`name`, `id`]: `id`, `name`, `user_id`, `scopes`, `access_level`, `active`, `revoked`, `expires_at`, `created_at`.
- **Job token scope:** `inbound_enabled`, `outbound_enabled`; allow-lists as `path_with_namespace` or `full_path` [itself].
- **Environment** [`name`]: `name`, `state`, `tier`.
- **Runner** (sensitive) [`description`, `id`]: `id`, `description`, `runner_type`, `paused`, `is_shared`, `tag_list`, `run_untagged`, `locked`, `access_level`, `maximum_timeout`, `maintenance_note`, `version`, `projects[].path_with_namespace`, `groups[].full_path`.
- **Branch head:** `name`, `commit.id`.
- **MR** [index by `iid` descending]: `iid`, `title`, `description`, `state`, `source_branch`, `target_branch`, `author.username`, `merged_by.username`, `created_at`, `merged_at`, `sha`, `merge_commit_sha`, `squash_commit_sha`, `labels`, `web_url`.
- **Note** [`created_at`, `id`]: `id`, `author.username`, `created_at`, `system`, `type`, `body`, `resolvable`, `resolved`.
- **MR approvals:** `approved`, `approvals_required`, `approved_by[].user.username`.
- **Pipeline** [`id` descending]: `id`, `iid`, `status`, `source`, `ref`, `sha`, `created_at`, `started_at`, `finished_at`, `duration`, `user.username`, `web_url`; jobs and bridges below it.
- **Job** [`name`, `id`]: `id`, `name`, `stage`, `status`, `allow_failure`, `created_at`, `started_at`, `finished_at`, `duration`, `tag_list`, `runner.description`, `downstream_pipeline.id` (bridges only).
