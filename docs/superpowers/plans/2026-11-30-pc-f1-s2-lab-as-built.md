---
type: Plan
description: "PC-F1-S2 plan: a probe, the helpers, a read-only capture, the Hyper-V export and the proof runner. Then a live run, S1's scan, and the snapshot commit."
story: PC-F1-S2
issue: 187
status: draft
created: 2026-11-30
---
# PC-F1-S2 plan: The rest of the lab, as built

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks marked **controller** are live-lab, Windows-live or vault work. The controller does them in the main session, never a subagent. Tasks marked **implementer** go to a Sonnet subagent.

> **Test runs:** Implementers may run `W/run-tests.sh` against the PXE VM, following `C:/Users/joe/AppData/Local/Temp/claude/c--Users-joe-Documents-claude-code-architecture-software-supply-chain/3fe1693a-eada-4e76-bbf3-420194264701/scratchpad/live-rules.md`. They reach the VM only through that file's `hw.sh` helper. They never touch a lab host: no SSH to one, no playbook run against one, and no Nexus or registry read. Live reads and live checks stay with the controller.

**Goal:** Record every lab component other than the GitLabs, as built, read-only and re-runnable. That means host configs with secrets redacted, both Nexus stores, versions, Hyper-V and measured facts. Prove the lab worked at that moment with a final run of the safe checks. Commit it as `snapshots/<date>/lab/` once S1's scan is clean.

**Architecture:**
- `as_built.yml` runs plain reads on all eight hosts and GETs on both Nexus stores. It writes only under `as_built_out` (`/work/.as-built/<stamp>/`) on the PXE VM.
- File paths go through `as_built_redact.py --filter-paths` before any read. File text goes through the same script in memory before any write. `as_built_norm.py` sorts everything and moves volatile values to `measured/`. `as_built_versions.py` reads the pins and writes `compare.txt`.
- `Export-LabAsBuilt.ps1` reads Hyper-V on Windows. `as_built_norm.py hyperv` formats it.
- `run_proof.py` runs the safe checks in order, inside the allowed windows, with the idle check before target A steps.
- S1's `lab/tools/secret_scan/scan.sh` must exit 0 before the commit.

**Tech Stack:**
- Python 3.12 in the lab tools container: standard library, plus PyYAML in `as_built_versions.py` only. Tested with `unittest` in the acquire-tools image.
- `run_proof.py`: the PXE VM's own `python3` (AlmaLinux 10, 3.12), standard library only.
- Ansible through `lab/run-tools.sh`. Windows PowerShell 5.1 with Pester 3.4 for the Hyper-V script.
- Nexus CE 3.98.3 REST API on vet-store01 and tgta-import01.

**Spec:** `docs/superpowers/specs/2026-11-30-pc-f1-s2-lab-as-built-design.md`. Read it first. It is the authority where this plan is silent. Its layout table and proof table are the contract for Tasks 3 to 8.

**Base:** `187-pc-f1-s2-lab-as-built`, worktree `C:/Users/joe/Documents/claude-code/asc-187-pc-f1-s2-lab-as-built`, from main `70cface`. Task 11 merges main again once S1 (#186) has merged.

**Story folder** (git-excluded): `.superpowers/sdd/2026-11-30-pc-f1-s2-lab-as-built/`, called `W` below. It holds `progress.md` (the ledger), `probe/` (the raw reads, and `task-2b.md` after Task 2b), `proof-vars.json` and `run-tests.sh`. Tasks 1 and 2 are done. The facts from Task 1 are in the ledger's `## Task 1 probe` section, and there is no `probe/summary.md`.

**Lab copy:** `~/pc-f1-s2-lab` on the PXE VM, made with `lab/README.md` step 2. Run outputs stay in its `.as-built/` folder, which step 2 doesn't touch.

## Global Constraints

- **Read-only.** The capture writes nothing to a host, a store, a GitLab or the lab secrets. Its only writes are under `as_built_out` on the PXE VM.
  - The proof's four write-and-clean steps (spec, proof table, 16 to 19) are the one exception. They restore what they touch.
  - Never click or trigger approve-promotion, by any path.
- **No secrets anywhere:** not in `.as-built/`, the snapshot, fixtures, test data, logs, commits, the PR or screenshots.
  - Every task that sends `nexus_admin_password` has `no_log: true`. So does every `slurp` of a host file, and every task that passes file text to the redactor.
  - Tokens and passwords never go in a URL. Nexus reads use `url_username`, `url_password` and `force_basic_auth`.
  - Fixtures use made-up values only, such as `glpat-FAKEFAKEFAKEFAKEFAKE` and `hunter2-not-real`. Never copy a value from the lab.
  - `stat` each Nexus password file before the first use of `nexus_admin_password`. The `password` lookup creates a missing file.
  - The lab registry (`{{ lab_registry }}`) needs a login. Pin reads use `url_username: bootc`, the `registry-password` file in `lab_secrets_dir`, `force_basic_auth` and `no_log: true`. `stat` that file first, as for Nexus. The password never goes in a URL.
  - Target A's registry (`10.77.0.140:5000`) allows anonymous manifest reads. Never GET its `/v2/`, which answers 401.
- **No personal data.** Drop the Nexus users' `emailAddress`, `firstName` and `lastName`. The Windows user name and the PC name never appear.
- **Live windows.**
  - Nothing live from 01:40 to 02:35 UTC. The window is half-open: 01:40 is banned and 02:35 is allowed. Use this in all code and asserts, although `lab/README.md` line 1233 says 02:20. The capture refuses to start after 01:25.
  - Quiet windows on vet-git01 and vet-store01 are :47 to :58 and :17 to :30 each hour. They ban changes and check runs, not reads. So the capture may run in them, and the proof's vet steps may not.
  - Don't run `intake_drop_checks.yml` or the acquire checks across 02:00 UTC. This plan runs neither, except the read-only `acquire_snapshot_checks.yml`, inside the blackout rule.
  - Never read tgta-import01 during an import. Check first: `sudo podman ps --format '{{.Names}}'` lists only `nexus` and `caddy-nexus`, and `sudo lslocks --noheadings --output PATH` does not list `/var/lib/sc-import/.import.lock`. Never use `flock -n` for this. Nobody starts an import while this story's live tasks run.
- **Python.** New code is Python, except the Hyper-V reads, which are a Windows-only job. `as_built_redact.py`, `as_built_norm.py` and `run_proof.py` use the standard library only. Each runs as `python3 -I`.
- **Stable output.** JSON: `json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"`. Text: LF, sorted where it's a list, final newline. No time, size or count outside `measured/` and `proof/`. Every saved host file ends in exactly one newline, so the play adds one after the redactor's output.
- **Tests run on the PXE VM** in the acquire-tools image, with `--network none`. Windows Python has no PyYAML. Use `bash W/run-tests.sh helpers|tools|syntax|pester|all`. Set `PATTERN=test_<name>.py` to run one file. The `tools` target skips with a message while `lab/tools/as_built/tests` is missing.
- **Windows shell.** Write files with the Write tool. For a remote command beyond plain words, write a script, convert it to LF in Git Bash, `scp` it, check its sha256, then run it. SSH with `C:/Windows/System32/OpenSSH/ssh.exe`, the lab key, `HostKeyAlias=bootc-lab-pxe` and `BatchMode=yes`. PowerShell scripts run with `-ExecutionPolicy Bypass`, from the PowerShell tool.
- **Commits.** Conventional Commits ending `(#187)`, made with `git commit -F <file>`. End with a blank line and `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` for a Sonnet implementer, or `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` for the controller.
- **Writing.** About an 8th-grade reading level. Every sentence 30 words or fewer. Follow the house word list: say "users" or "customers". Use they/them for Joe. Comments say why, not what.

## Plan's calls

- Ruling: both Nexus stores and all eight hosts, target A's included — the rebuild needs every host — a missed host costs a second live run.
- Ruling: use S1's `scan.sh`, merging main after #186, just before the scan — one tool, built once — if S1 slips, only S2's commit waits.
- Ruling: PowerShell reads Hyper-V with `Get-*` cmdlets only, and Python formats it — Hyper-V is Windows-only; Python keeps one format — a missed field costs a one-minute re-run.
- Ruling: redact in memory on the control node, never on the host — code run on a host writes there — a missed pattern still stops at S1's scan.
- Ruling: allow-list folders per group, plus a deny list checked twice — a stray key file is never read — an unlisted file is missed until the list grows.
- Ruling: a refused file is logged in `INDEX.tsv` and the run goes on — one odd file shouldn't block the record — the README must list each refusal.
- Ruling: Nexus by GET only, as admin, after a `stat` of the password file — the `stat` stops the lookup creating one — a missing endpoint shows as 404.
- Ruling: keep the Nexus privileges that custom roles name, plus a built-in count — every privilege is `readOnly: true`, so a `readOnly: false` filter keeps none — a changed built-in wouldn't show, though Nexus forbids that.
- Ruling: only `DRIFT` and `MISSING` fail in `compare.txt` — they mean the lab differs from the repo; `BEHIND` is normal between upgrades — the README explains each non-pass line.
- Ruling: `rpm -qa` only on tgta-pilot01 and bootc-lab-pxe — a bootc host's packages follow from its image digest — reading them would need the image pulled.
- Ruling: ports, disk and memory go in `measured/` — they're observed and can move between runs — a reader comparing setups looks in two places.
- Ruling: the proof is the spec's 20 steps, read-only first, `lab_health.yml` first and last — a write failure can't spoil the reads — each left-out check has a stated reason.
- Ruling: the vet-slot rule covers read-only checks too — the quiet windows ban check runs, not only changes — the proof takes two to four hours.
- Ruling: leave out the `nightly` pass of `catalog_import_checks.yml` — it reports news, not the build — none, since `setup` still proves the import is in place.
- Ruling: split `vetting_checks.yml` into `setup,match` and `setup,records` steps — each fits a 16-minute vet slot alone — one extra `setup` pass, about a minute.
- Ruling: capture before and after the proof, and commit the second — their diff shows the proof left setup alone — about 15 more minutes of reads.
- Ruling: `run_proof.py` uses the PXE VM's own `python3` and the standard library — it only starts `lab/run-tools.sh` — none; host scripts may do this.
- Ruling: the snapshot date is capture B's UTC date, even if S1's differs — each date marks its own proof — S3 may read two date folders, via the index.
- Ruling: S2's as-built section goes on page 05, "The lab and its operation" — the record is about the lab, not one stage — none.
- Ruling: under 5 MB in all, and no file over 1 MB — easy to review and diff — a big Nexus answer would need trimming.
- Ruling: `Export-LabAsBuilt.ps1` takes `-OutFile <path>` and writes raw JSON, and `as_built_norm.py hyperv` formats it (pre-flight 1) — format code stays in one place — the spec said `-OutRoot` and now matches.
- Ruling: the capture stops only on a play failure, a secret hit or a missing required file (pre-flight 2) — other refusals and non-pass lines go in the README — a stop on `DRIFT` would tempt a lab change. Never fix `DRIFT` by changing the lab.
- Ruling: Task 10 step 3a checks the required files are `saved`, `initial_root_password` is `<redacted>`, and every Nexus `.status` exists (pre-flight 3) — a missing `gitlab.rb` would otherwise pass — none.
- Ruling: after an idle wait the proof works out its start again (pre-flight 4) — a stale start could run into a quiet window — none.
- Ruling: step 20 still runs after a write-clean stop (pre-flight 4) — that is when the lab most needs checking — the record may gain a red line.
- Ruling: per-host container and bootc facts go to `.raw/` (pre-flight 5) — hosts run in parallel and would race on a shared file — none. One `aggregate` call on localhost builds the two version files.
- Ruling: the redactor gets a `--filter-paths` mode (pre-flight 6) — Jinja has no fnmatch — none. The play runs it on `find`'s result before any `slurp`. `as_built_deny` stays as a base-name first filter.
- Ruling: the play saves the redactor's stdout plus one newline, with `stdin_add_newline: false` (pre-flight 7) — Ansible strips trailing newlines — the README says each saved file ends in one newline.
- Ruling: a host path that Windows can't hold is marked `refused:path` — S1 stops a run on such a path — one file is missing from the record. An example is a systemd unit name with `\x2d`.
- Ruling: Task 2b probes the facts Tasks 5, 6 and 7 lacked (pre-flight 8 to 10) — they were written blind there — a separate probe agent ran it on 2026-11-30. It covers:
  - one built pin by digest, and one index-type pin;
  - the blob store detail answer;
  - the bootc, rpm and rootless-podman host lists;
  - the Windows Hyper-V reads.
- Ruling: pin reads on the lab registry use basic auth (user `bootc`, `registry-password`), with `no_log`, never in a URL — Task 1 measured that it needs a login — none. Target A allows anonymous manifest reads, and its `/v2/` is never pinged.
- Ruling: `lab_health.yml` fails today on vet-store01's Nexus check "Recommended Limits for H2" (issue #188). The proof keeps it strict and records that check as a known limit naming #188 — hiding it would make the proof lie — the record shows a red line.
- Ruling: the probe facts change the spec — measured — none. They are:
  - `cleanup-policies` is missing_ok (404 on CE);
  - blob store paths use a lowercase type;
  - `tasks` is `{items: [...]}`;
  - verdict files come back as text/plain, so any task that reads one uses `from_json`;
  - acquire01 has only a user Quadlet, and vet-git01 has seven runner configs;
  - `*.sha256` joins the deny list.
- Ruling: drop the Nexus users' `emailAddress`, `firstName` and `lastName` (pre-flight 12) — S1 never exports email addresses — a new personal key would show at the Task 12 check for `@` addresses.
- Ruling: Task 12 scans inside `~/pc-f1-s2-lab` (pre-flight 12) — S1's scan exits 2 outside the lab copy — none. It also passes every proof file through the redactor first.
- Ruling: a false positive from the scan goes to a reviewed entry in S1's `gitleaks.toml`, with a comment (pre-flight 12) — a new redactor rule would hide nothing real — none.
- Ruling: Task 9 writes `### 31. Recording the lab as built: PC-F1-S2 (VM)` before `## Power down and bring up`, and Task 11 keeps S1's 30 above it (pre-flight 11) — one anchor for both stories — none.
- Ruling: the `tools` target skips with a message while `lab/tools/as_built/tests` is missing, and the tar list holds only folders that exist (pre-flight 13) — the baseline would fail otherwise — none.
- Ruling: S2's proof (Task 10) runs after S1's live runs, never at the same time (pre-flight 14) — S2's pipelines would look like drift in S1's runs — S2 waits. The order goes in the ledger.
- Ruling: each story edits the vault's `Screenshots.md` and `implementation-notes.md` in its own section (pre-flight 14) — both stories write those notes — none.
- Ruling: after the merge, Task 13 edits S1's H2 on page 05 and replaces "added by #187" with the S2 text (pre-flight 15) — one record, not two — none.
- Ruling: Task 13 puts S2's rows beside S1's, and adds a change-log line to the architecture doc, as S1 does (pre-flight 15) — none — none.
- Ruling: keep the half-open window rule, with the test case at 01:31 and budget 10 (pre-flight 16) — a budget may end on the first banned minute — none. The spec now says so.
- Ruling: `strip_ansi(text)` is a pure function that the `Runner` calls (pre-flight 16) — the old test could not fail — none.
- Ruling: `test_catalog_import_pass_is_setup` checks the `s5_pass` value (pre-flight 16) — `first`, `resend`, `older` and `nightly` are not tags — none.
- Ruling: a playbook may be in both `STEPS` and `EXCLUDED`, with partial exclusions noted (pre-flight 16) — some excluded checks are other tags of a playbook that runs — none.
- Ruling: scale read budgets by `ceil(measured / 8)` minutes, and cap each budget at 16 (pre-flight 16) — record any step that needs more — nothing scales today, since `lab_health.yml` took 13 seconds.
- Ruling: use the window `[01:40, 02:35)` in code, and make the capture's play-0 assert match (pre-flight 16) — `gate1_trace.yml` and `lab/README.md` disagree — none.
- Ruling: add `nexus/<store>/privileges-builtin-count.txt` to the spec's layout table (pre-flight 16) — Task 4 writes it — none.
- Ruling: the snapshot date may differ from S1's (pre-flight 16) — each folder has its own README and the index names both — none.

## Review Focus

The inputs and conditions that the spec implies, and the test that pins each one.

1. **A secret value saved.** Task 3: `test_gitlab_rb_initial_root_password`, `test_toml_token`, `test_known_shapes_anywhere`, `test_private_key_block_refused`. Task 6: `test_secret_tasks_are_no_log`.
2. **A denied file read.** Task 3: `test_deny_list`, `test_filter_paths_mode`, `test_filter_paths_keeps_pub`. Task 6: `test_deny_list_matches_redactor`, `test_find_excludes_deny_list`, `test_filter_paths_before_slurp`.
3. **A write hidden in the capture.** Task 6: `test_play_is_read_only`, `test_uri_get_only`, `test_no_shell_or_flock`.
4. **The password lookup making a file.** Task 6: `test_password_file_stat_before_use`, which covers the Nexus and registry password files.
5. **A token or password in a URL.** Task 6: `test_no_secret_in_url`.
6. **A read during an import.** Task 6: `test_idle_check_before_and_after`. Task 8: `test_idle_check_before_idle_steps`.
7. **A check in a quiet window or the blackout.** Task 8: `test_vet_step_waits_for_slot`, `test_vet_step_budget_must_fit`, `test_blackout`, `test_idle_wait_recomputes_slot`.
8. **A lab-changing check slipped into the proof.** Task 8: `test_every_check_classified`, `test_no_banned_tags`, `test_step_tags_exist`, `test_catalog_import_pass_is_setup`.
9. **Output that changes between identical runs.** Task 4: `test_same_input_same_bytes`. Task 5: `test_compare_sorted_and_stable`.
10. **A password or personal field in Nexus users.** Task 4: `test_password_keys_dropped_any_depth`, `test_user_personal_keys_dropped`.
11. **A wrong version verdict.** Task 5: `test_match_drift_unpinned_idle`, `test_digest_in_ref_wins`, `test_bootc_current_behind_staged`.
12. **The Windows user name or a write in Hyper-V.** Task 7: Pester `replaces the user profile path` and `uses only read cmdlets`.
13. **Saved bytes that change.** Task 3: `test_no_final_newline_kept`. Task 6: `test_redactor_stdin_no_newline`.
14. **Parallel hosts racing on a shared file.** Task 4: `test_containers_repeat_replaces`, `test_aggregate_sorted`. Task 6: `test_aggregate_after_hosts`.

## File Structure

- `lab/playbooks/files/as_built_redact.py` (new): the deny list, the redaction rules and the `--filter-paths` mode.
- `lab/playbooks/files/as_built_norm.py` (new): `nexus`, `ports`, `disk`, `meminfo`, `podman-stats`, `containers`, `bootc`, `aggregate` and `hyperv` normalizers.
- `lab/playbooks/files/as_built_versions.py` (new): `pins` and `compare`.
- `lab/playbooks/files/as_built_files.yml` (new): the per-group file lists and the deny list.
- `lab/playbooks/files/tests/test_as_built_redact.py`, `test_as_built_norm.py`, `test_as_built_versions.py`, `test_as_built_play.py` (new).
- `lab/playbooks/files/tests/fixtures/as_built/` (new): small made-up inputs, shaped like Task 1's probe.
- `lab/playbooks/as_built.yml`, `lab/playbooks/tasks/as_built_host.yml`, `lab/playbooks/tasks/as_built_nexus.yml` (new).
- `lab/playbooks/tasks/import_idle.yml`, `lab/playbooks/import_idle.yml` (new): the idle check, shared by the capture and the proof.
- `lab/hyperv/Export-LabAsBuilt.ps1`, `lab/hyperv/tests/Export-LabAsBuilt.Tests.ps1` (new).
- `lab/tools/as_built/run_proof.py`, `lab/tools/as_built/tests/test_run_proof.py`, `lab/tools/as_built/README.md` (new).
- `snapshots/<date>/lab/` (new) and one line in `snapshots/README.md` (S1's file).
- Docs: `lab/README.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md`.

The output layout is the spec's "Layout" table. Every path in Tasks 3 to 8 is relative to `as_built_out`.

---

### Task 1: Probe the facts the build needs (controller, LIVE, read-only)

**Status: done 2026-11-30.** The facts are in the ledger's `## Task 1 probe` section, and the raw reads are in `W/probe/`. There is no `W/probe/summary.md`, so read the ledger wherever this plan says `summary.md`. Two results differ from the steps below. The lab registry needs a login, so step 7's note that reads need none was wrong for it. And `lab_health.yml` took 13 seconds in a vet slot, so step 9 needs no budget scaling. Task 2b fills the gaps this probe left.

**Window:** not 01:40 to 02:35 UTC. Run the idle check before any read of tgta-import01. Reads only, so the quiet windows don't apply.

**Files:**
- Create (git-excluded): `W/probe/` and `W/proof-vars.json`.

**Rule for every probe read:** save names, key names, sizes, status codes and digests. Never save a file's contents, or a value of a secret-named key. Every task that sends a password has `no_log: true`.

- [ ] **Step 1: Lab copy.** Copy this worktree to `~/pc-f1-s2-lab` with `lab/README.md` step 2.
- [ ] **Step 2: Hosts.** `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml --list-hosts`, and the same for a one-line play on `supply_chain:pxe_servers`. Expected: the eight hosts. Then `lab/run-tools.sh ansible bootc-lab-pxe -m ping`. Expected: `pong`. Save to `W/probe/hosts.txt`.
- [ ] **Step 3: Config file names.** On each host, with `become`, run the command below. Save it to `W/probe/files-<host>.txt`.
  `find /etc/containers/systemd /etc/caddy-nexus /etc/caddy-intake /etc/gitlab-runner* /var/lib/gitlab-runner* /var/lib/gitlab/config /etc/firewalld /etc/dnsmasq.d /etc/dnsmasq.conf /etc/squid /etc/systemd/system -maxdepth 4 -type f -printf '%p %s\n' 2>/dev/null | sort`.
  On acquire01, also find the rootless runner's folder from `acquire_runner.yml` (`__runner.config_dir`) and list it the same way.
  Mark which `/etc/systemd/system/` files this repo or bootc-airgap writes (`grep -rl` their names in `lab/` and the vendored roles).
- [ ] **Step 4: Secret key names.** For `gitlab.rb` on both GitLab hosts, save the key names only: `grep -oE "^[a-z_]+\['[a-z_]+'\]" gitlab.rb | sort -u`. For each runner `config.toml`: `grep -oE '^\s*[a-z_]+\s*=' config.toml | sort -u`. For each Quadlet: `grep -oE '^(Environment|Secret|PodmanArgs)=[A-Za-z_]+' *.container | sort -u`. Save to `W/probe/keys-<host>.txt`.
- [ ] **Step 5: Nexus endpoints.** On both stores, GET each path in the spec's Nexus table. Save only `<name> <status> <bytes>` to `W/probe/nexus-<store>.txt`. For `users`, also save the set of keys: `jq '[.[]|keys[]]|unique'`. For `privileges`, save the total and the `readOnly: false` count. For `blobstores` and `tasks`, save the key set of one item.
- [ ] **Step 6: Version shapes.** On vet-store01 and acquire01 (root and the runner user), save `podman ps --format json | jq '.[0]|keys'` and `podman container inspect <one name> | jq '.[0]|{Name,ImageName,ImageDigest,Image}'`. On one bootc host, save `bootc status --json | jq '{spec:.spec.image, booted:.status.booted.image, staged:.status.staged, rollback:(.status.rollback|.image)}'`. Note which bootc hosts there are.
- [ ] **Step 7: Registry reads.** From the tools container, GET `https://<lab_registry>/v2/bootstrap/gitlab-ce/manifests/<gitlab_ce digest>` and the `bootc/server:stable` tag manifest, with the OCI and Docker v2 `Accept` headers. Save the status, the `Docker-Content-Digest` header and the media type. Do the same for tgta-pilot02's booted ref on `10.77.0.140:5000`. Note whether reads need a login. They should not.
- [ ] **Step 8: Proof inputs.** Find and save in `W/proof-vars.json`, as `{"vet_drops": [...], "records_drop": "...", "snapshot_pipeline": <id>}`:
  - `vet_drops`: two drops with vetting records on the bundles `vetting` branch, one `-rpm` and one `-oci`. Start from `drop-20261126-177-rpm` and `drop-20261126-180-oci`, and confirm both exist.
  - `records_drop`: a `-rpm` drop with a schedule verdict file. Start from `drop-20261126-180-rpm`.
  - `snapshot_pipeline`: the dmz-git01 acquire pipeline id of run 1 for `almalinux-10-baseos-snapshot`, with artifacts not yet expired.
- [ ] **Step 9: Timing.** Run `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml` once, in a vet slot. Note how long it took. If over 8 minutes, raise every read budget in Task 8 by the same factor, rounded up.
- [ ] **Step 10: Check the probe.** `grep -rniE 'glpat-|glrt-|password"?\s*[:=]\s*\S|\$2[aby]\$|BEGIN .*PRIVATE' W/probe/`. Expected: nothing. Write `W/probe/summary.md`: exact folders for `as_built_files.yml`, the secret key names, the Nexus statuses and key sets, the version field paths, the registry results, and the timing.
- [ ] **Step 11: Ledger.** Add a line to `W/progress.md`: the probe time, and anything that changes the spec.

### Task 2: The test runner (controller)

**Status: done 2026-11-30.** See the ledger's `## Task 2 test runner` section. Baseline: the helper tests pass (579 tests), and `tools`, `syntax` and `pester` skip with a message.

**Files:**
- Create: `W/run-tests.sh` (git-excluded).

**Interfaces:**
- `bash W/run-tests.sh [helpers|tools|syntax|pester|all]`. `PATTERN` picks one test file. `VERBOSE=1` adds `-v`.

- [ ] **Step 1: Copy** `C:/Users/joe/Documents/claude-code/asc-147-p1-f5-s2-ocp-approved/.superpowers/sdd/2026-11-27-p1-f5-s2-ocp-approved-registry/run-tests.sh`. Change:
  - `WT` to this worktree, and `TD=187-as-built-test-$$-$RANDOM`.
  - The tar list to `lab/playbooks lab/inventory lab/fetch-roles.sh`, plus `lab/seed`, `lab/images`, `catalog` and `docs/runbooks`, which the helper tests read. Add `lab/tools/as_built` only once it exists, because `tar` fails on a missing folder. With the short list, the helper run had 37 errors.
  - `run()` to `python3 -m unittest discover -s tests -p "${PATTERN:-test*.py}" ${VERBOSE:+-v}`.
  - Targets: `helpers` in `$ACQ` at `/t/lab/playbooks/files`; `tools` in `$ACQ` at `/t/lab/tools/as_built`, skipping with a message while `lab/tools/as_built/tests` is missing.
  - `syntax`: copy `lab/playbooks`, `lab/inventory` and `lab/tools` over `~/pc-f1-s2-lab/lab/`. Then `cd ~/pc-f1-s2-lab && lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/as_built.yml lab/playbooks/import_idle.yml`. Skip with a message while a playbook is missing.
  - `pester`: run locally, `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Invoke-Pester -Script lab/hyperv/tests/Export-LabAsBuilt.Tests.ps1 -EnableExit"`. Skip with a message while the test file is missing.
- [ ] **Step 2: Run it.** `bash W/run-tests.sh all`. Expected: the existing helper tests PASS, and `tools`, `syntax` and `pester` say they skipped.
- [ ] **Step 3: Ledger.** Record the runner's path and the baseline counts.

### Task 2b: Probe the missing facts (controller, LIVE, read-only)

**Status:** done by a separate probe agent on 2026-11-30. Its results go in `W/probe/task-2b.md`. Read that file before Tasks 4, 5, 6 and 7.

**Why:** Task 1 did not collect these facts (pre-flight problems 8, 9 and 10). Without them Tasks 5, 6 and 7 are written blind.

**Window and rules:** the same as Task 1 and `live-rules.md`. Reads only. Run the idle check before any read of tgta-import01. Save names, key names, sizes, status codes and digests. Never save a secret value. Registry reads use basic auth, with `no_log: true`, and never put the password in a URL.

**Files:**
- Create (git-excluded): `W/probe/task-2b.md`.

- [ ] **Step 1: Registry pins.** From the tools container, GET the manifest of two pins by digest: one of the six `bootstrap_built_images` (`all.yml`, line 140 onward), and one pin whose manifest is an image index. Use `https://<lab_registry>/v2/<bootstrap_registry_namespace>/<repo>/manifests/<digest>`, with the OCI and Docker v2 `Accept` headers. Save for each: the status, the `Docker-Content-Digest` header, the media type and the path used. If a built pin answers 404, try the other paths it could sit under and note which one works. The result fixes the registry path rule that Tasks 5 and 6 use.
- [ ] **Step 2: Blob store detail.** On both stores, GET `blobstores`, then `blobstores/<type>/<name>` for each one, with the type in lowercase. Save the status, the key set, and which keys move between reads (counts and sizes). Task 4 needs this to name its raw files.
- [ ] **Step 3: Host lists.** Save three lists, host by host:
  - the bootc hosts: where `bootc status --json` works;
  - the rpm hosts: where `rpm -qa` is the way to list packages (the inventory's `package_mode` hosts, and the PXE VM);
  - the rootless podman users on each host, with a count of their containers.
- [ ] **Step 4: Windows Hyper-V reads.** In the PowerShell tool, for one lab VM, run `Get-VM`, `Get-VMProcessor`, `Get-VMMemory`, `Get-VMNetworkAdapter`, `Get-VMHardDiskDrive`, `Get-VHD`, `Get-VMDvdDrive`, `Get-VMFirmware` and `Get-VMSwitch`. Save:
  - the field names each one returns, and the type of each enum field;
  - whether each cmdlet needs an elevated session or Hyper-V Administrators rights;
  - which `Get-VHD` form works on the disk of a running VM, `-Path` or `-VMId`;
  - whether a Generation 1 VM lacks `Get-VMFirmware`.

  Never save the Windows user name or the PC name. Save paths with `%USERPROFILE%` in place of the user folder.
- [ ] **Step 5: Check and ledger.** `grep -niE 'glpat-|glrt-|password"?\s*[:=]\s*\S|\$2[aby]\$|BEGIN .*PRIVATE' W/probe/task-2b.md`. Expected: nothing. Add a line to `W/progress.md` with the time, and anything that changes the spec.

### Task 3: The redactor (implementer)

**Files:**
- Create: `lab/playbooks/files/as_built_redact.py`, `lab/playbooks/files/tests/test_as_built_redact.py`.

**Interfaces:**
- `python3 -I as_built_redact.py --path <host path>`: stdin is the file's bytes. stdout is the redacted text. stderr is one line, `redactions=<n>`. stdout is the text byte for byte apart from the redactions. It adds no newline, and a file with no final newline comes back with none.
- `python3 -I as_built_redact.py --filter-paths`: stdin is host paths, one per line. stdout is the paths that `denied()` allows, in the same order. Exit 0. The play uses this to drop denied paths before any `slurp`. Giving both `--path` and `--filter-paths` is exit 2.
- Exit 0: written (clean or redacted). Exit 3: path denied, nothing on stdout. Exit 4: private key block, or not UTF-8, nothing on stdout. Exit 2: bad arguments.
- `DENY: tuple[str, ...]`, fnmatch patterns on the full path:
  `*.key`, `*.p12`, `*.pfx`, `*/id_*`, `*.hash`, `*.sha256`, `*htpasswd*`, `*/gitlab-secrets.json`, `*/nexus-secrets.json`, `*secrets*.json`, `*/auth.json`, `*/.lab-secrets/*`, `*/.ssh/*`, `*/nexus.properties`. A path ending `.pub` is never denied. That exception lives in `denied()`, not in `DENY`, so a Jinja or `find` mirror can't copy it. The `*.sha256` entry comes from the probe: `/etc/caddy-intake/dmz-intake.sha256` on vet-store01.
- `denied(path) -> bool`, `redact(text, path) -> tuple[str, int]`.

**The rules** (the spec's "Redaction" section is the authority):
- `SECRET_KEY = r"(?i)(?:password|passwd|token|secret|private_key|api_key|access_key|key_base|otp_key)"`, matched anywhere in the key name.
- Forms handled, each keeping quotes and spacing: `key = 'v'`, `key = "v"`, `key = v`, `key: v`, `KEY=v`, `key => 'v'`, and Ruby `x['some_password'] = 'v'`.
- A value that starts with `/`, `{file.`, `{{` or `$` is kept.
- A Quadlet `Secret=` line is kept whole.
- Anywhere in the text, replace `glpat-[A-Za-z0-9_-]{10,}`, `glrt-[A-Za-z0-9_-]{10,}`, `glrunner-[A-Za-z0-9_-]{10,}` and `\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}` with `<redacted>`.
- `-----BEGIN [A-Z ]*PRIVATE KEY-----` anywhere means exit 4.

- [ ] **Step 1: Failing tests.** All values are made up. Names:
  - `test_gitlab_rb_initial_root_password`: `gitlab_rails['initial_root_password'] = 'hunter2-not-real'` becomes `… = '<redacted>'`, count 1.
  - `test_gitlab_rb_other_keys`: `gitlab_rails['smtp_password']`, `gitlab_rails['db_password']`, and `gitlab_rails['otp_key_base']` redacted. `external_url 'https://10.77.0.130'` unchanged.
  - `test_toml_token`: `  token = "glrt-FAKEFAKEFAKEFAKE"` becomes `  token = "<redacted>"`. `url = "https://10.77.0.130"` and `name = "vet-runner"` unchanged.
  - `test_quadlet_environment`: `Environment=GITLAB_ROOT_PASSWORD=x1` redacted. `Environment=TZ=UTC` unchanged.
  - `test_quadlet_secret_line_kept`: `Secret=tgta-import-password,type=env,target=SC_PASS` unchanged, count 0. secret-scan:allow
  - `test_yaml_and_ruby_hash`: `password: abc123` and `'api_token' => 'abc123'` redacted.
  - `test_references_kept`: `password_file = "/etc/x"`, `token: {{ t }}`, `PASS=$VAR` and Caddy `{file./etc/caddy/dmz-intake.hash}` unchanged.
  - `test_known_shapes_anywhere`: a `glpat-…` in a comment and a bcrypt hash in a Caddy `basic_auth` line both become `<redacted>`.
  - `test_private_key_block_refused`: exit 4, empty stdout.
  - `test_not_utf8_refused`: bytes `b"\xff\xfe"`, exit 4.
  - `test_deny_list`: each `DENY` example path gives exit 3 and empty stdout, including `/etc/caddy-intake/dmz-intake.sha256`; `/root/.ssh/id_ed25519.pub` is not denied.
  - `test_filter_paths_mode`: a mix of allowed and denied paths on stdin gives only the allowed ones on stdout, in order.
  - `test_filter_paths_keeps_pub`: `/root/.ssh/id_ed25519.pub` passes the filter.
  - `test_no_final_newline_kept`: a one-line config with no final newline comes back with none.
  - `test_clean_file_unchanged`: a Caddyfile with no secrets comes back byte-identical, `redactions=0`.
  - `test_cli_stderr_count`: stderr is exactly `redactions=<n>\n`.
  - `test_same_input_same_bytes`: two runs give identical output.
- [ ] **Step 2:** `PATTERN=test_as_built_redact.py bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.** Standard library only.
- [ ] **Step 4:** `bash W/run-tests.sh helpers`. Expected: PASS, with the earlier tests still passing.
- [ ] **Step 5: Commit** `feat(lab): redact secrets from captured host files (#187)`.

### Task 4: The normalizer (implementer)

**Files:**
- Create: `lab/playbooks/files/as_built_norm.py`, `lab/playbooks/files/tests/test_as_built_norm.py`, fixtures in `lab/playbooks/files/tests/fixtures/as_built/`.

**Interfaces:** `python3 -I as_built_norm.py <sub> <in> --out-root <dir> [--host <h>] [--store <s>] [--user <u>]`. Standard library only. Each writes its files under `--out-root` and prints the paths it wrote, sorted. The shapes come from the ledger's `## Task 1 probe` section, the raw reads in `W/probe/`, and `W/probe/task-2b.md`.

| Sub | Input | Writes |
|---|---|---|
| `nexus` | A folder of raw GET answers, `<name>.json` and `<name>.status` | `nexus/<store>/<name>.json` and `.status`; `measured/nexus/<store>/blobstores.json`, `tasks.json` |
| `ports` | `ss -Htlnp` then `ss -Hulnp` output, one file | `measured/<host>/ports.txt`: `<proto> <local addr:port> <process>`, sorted, unique |
| `disk` | `df -B1 --output=target,fstype,size,used,avail` | `measured/<host>/disk.txt`, without `tmpfs`, `devtmpfs`, `overlay`, `squashfs`, `composefs`, sorted by target |
| `meminfo` | `/proc/meminfo` | `measured/<host>/memory.txt`: `MemTotal`, `MemAvailable`, `SwapTotal` in kB |
| `podman-stats` | `podman stats --no-stream --format json` | `measured/<host>/containers-mem.txt`: `<name> <mem usage>`, sorted |
| `containers` | `podman container inspect` JSON, with `--host <h>` and `--user root` or `--user <name>` | `.raw/versions/containers-<host>-<user>.json`, replacing any earlier file for that host and user: `[{host, user, name, image, image_digest}]` |
| `bootc` | `bootc status --json`, with `--host <h>` | `.raw/versions/bootc-<host>.json`: `{booted, staged, rollback}`, each `{ref, digest, version}` or null |
| `aggregate` | The `.raw/versions/` folder | `versions/running.json`: every container row, sorted by host, user, name. `versions/bootc.json`: `{host: {booted, staged, rollback}}` |
| `hyperv` | The raw JSON that `Export-LabAsBuilt.ps1 -OutFile` writes: `{"vms": [...], "switches": [...]}` | `hyperv/vms.json`, `hyperv/switches.json`, `measured/hyperv.json` |

Hosts run in parallel, so `containers` and `bootc` never write a shared file. Two calls that merge into one file could lose a write. Only `aggregate`, run once on localhost after every host, writes `running.json` and `bootc.json`.

**Nexus rules:**
- Sort lists of objects by `name`, then `id`, then the JSON text.
- `tasks` is `{continuationToken, items: [...]}`, not a list. Read `items`. `cleanup-policies` answers 404 on CE, and that is not an error.
- Move to `measured/`: `blobCount`, `totalSizeInBytes`, `availableSpaceInBytes`, `unavailable` (blob stores) and `lastRun`, `nextRun`, `lastRunResult`, `currentState`, `message` (tasks). Keep the item's `name` beside them.
- Drop any key whose name holds `password`, any case, at any depth.
- Drop `emailAddress`, `firstName` and `lastName` in every answer. The users answer holds them, S1 never exports email addresses, and the record shouldn't hold personal data.
- `privileges`: keep the items that a custom role lists in its `privileges`. The probe found every privilege `readOnly: true`, so a `readOnly: false` filter would keep none. Write `nexus/<store>/privileges-builtin-count.txt` with the number dropped.
- A `.status` other than 200 is copied, with no `.json`.

**Hyper-V rules:** volatile keys are `State`, `MemoryAssigned`, `Uptime`, `Status`, `CPUUsage`, and each disk's `FileSize`. They go to `measured/hyperv.json`, keyed by VM name. VMs are sorted by `Name`.

- [ ] **Step 1: Failing tests.** Made-up fixtures shaped like the probe. Names:
  - `test_nexus_lists_sorted_by_name`.
  - `test_nexus_volatile_split` (blob store counts and task times land in `measured/`).
  - `test_password_keys_dropped_any_depth` (`password`, `Password`, `nested.userPassword`).
  - `test_privileges_custom_only_with_count`.
  - `test_user_personal_keys_dropped` (`emailAddress`, `firstName`, `lastName`).
  - `test_nexus_tasks_items_wrapper` (a `{continuationToken, items}` answer is read through `items`).
  - `test_nexus_404_kept_as_status`.
  - `test_ports_drop_pids_and_dedupe` (input with `users:(("caddy",pid=812,fd=7))`).
  - `test_disk_filters_pseudo_filesystems`.
  - `test_meminfo_three_keys`.
  - `test_containers_repeat_replaces` (a second call for the same host and user replaces that file, never appends).
  - `test_aggregate_sorted` (two hosts, root and the runner user).
  - `test_bootc_booted_staged_rollback` (staged null, rollback set).
  - `test_hyperv_split_and_sorted`.
  - `test_same_input_same_bytes` (each sub, run twice, gives identical files).
  - `test_json_format` (two-space indent, sorted keys, final newline, LF only).
- [ ] **Step 2:** `PATTERN=test_as_built_norm.py bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** `bash W/run-tests.sh helpers`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): normalize as-built captures into a stable layout (#187)`.

### Task 5: Pins and the version comparison (implementer)

**Files:**
- Create: `lab/playbooks/files/as_built_versions.py`, `lab/playbooks/files/tests/test_as_built_versions.py`.

**Interfaces:**
- `python3 -I as_built_versions.py pins --all-yml lab/inventory/group_vars/all.yml --fetch-roles lab/fetch-roles.sh --out <file>`. It writes `{"images": {<key>: {repo, tag?, digest, built: bool}}, "roles_commit": "<40 hex>"}`. `bootstrap_images` and `bootstrap_built_images` both feed `images`. The commit is `BOOTC_AIRGAP_REF=` in `fetch-roles.sh`.
- `python3 -I as_built_versions.py compare --root <as_built_out>`. It reads `versions/pins.json`, `running.json`, `bootc.json` and `registry.json`. It writes `versions/compare.txt` and `versions/compare.rc`, and exits 0.
- `registry.json` (written by the playbook): `{"pins": {<key>: {"status": int}}, "tags": {<host>: {"ref": str, "status": int, "digest": str|null, "media_type": str|null}}}`.
- Built pins (`bootstrap_built_images`) have no `tag`. The path and media type under which the registry holds them come from `W/probe/task-2b.md`. Follow what that probe found, so a built pin is not `MISSING` by mistake.
- Line format: `f"{status:<11} {subject:<14} {name}  {detail}"`, sorted by the whole line.

**Rules:**
- A container's repo is the last path part of its image ref, before `@` or `:`. It matches a pin with the same `repo`.
- The digest is the one in the ref after `@`, if present, else `image_digest`.
- `MATCH`: the digests are equal. `DRIFT`: a repo matches and the digest differs. `UNPINNED`: no repo matches.
- `IDLE`: a pin no container uses. `IN-REGISTRY`: the pin's registry status is 200. `MISSING`: any other status.
- For each bootc host: `CURRENT` when the booted digest equals the tag's digest. `BEHIND` when it doesn't. `UNCHECKED` when the status isn't 200, or the media type is an index, with the reason. Also `STAGED` when a staged deployment exists.
- One `ROLES` line with the commit.
- `compare.rc` holds `1` if any `DRIFT` or `MISSING`, else `0`.

- [ ] **Step 1: Failing tests.** Names:
  - `test_pins_reads_real_all_yml`: every key under `bootstrap_images` and `bootstrap_built_images` in the real file is present, each digest matches `^sha256:[0-9a-f]{64}$`, and `roles_commit` is 40 hex.
  - `test_match_drift_unpinned_idle`.
  - `test_digest_in_ref_wins` (a ref with `@sha256:` beats a different `image_digest`).
  - `test_two_containers_one_pin` (caddy-nexus and caddy-intake both `MATCH` caddy).
  - `test_registry_in_and_missing`.
  - `test_bootc_current_behind_staged`.
  - `test_bootc_unchecked_index_or_404`.
  - `test_rc_only_for_drift_or_missing`.
  - `test_compare_sorted_and_stable` (two runs, identical bytes).
- [ ] **Step 2:** `PATTERN=test_as_built_versions.py bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.** Standard library and PyYAML.
- [ ] **Step 4:** `bash W/run-tests.sh helpers`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): compare running images with the repo's pins (#187)`.

### Task 6: The capture playbook (implementer)

**Files:**
- Create: `lab/playbooks/as_built.yml`, `lab/playbooks/tasks/as_built_host.yml`, `lab/playbooks/tasks/as_built_nexus.yml`, `lab/playbooks/tasks/import_idle.yml`, `lab/playbooks/import_idle.yml`, `lab/playbooks/files/as_built_files.yml`, `lab/playbooks/files/tests/test_as_built_play.py`.

**Interfaces:**
- Vars: `as_built_out` (default `/work/.as-built/<UTC stamp %Y%m%dT%H%M%SZ>`), `as_built_hosts` (default `supply_chain:pxe_servers`).
- `files/as_built_files.yml` holds three vars. Use the exact folders in the ledger's `## Task 1 probe` section.
  - `as_built_deny`: the base-name patterns of `DENY` in Task 3, for `find` `excludes` only. `find` `excludes` match base names, so `*/.ssh/*` and `*/.lab-secrets/*` do nothing there. `denied()` decides the rest.
  - `as_built_max_bytes: 1048576`.
  - `as_built_files`: a map from group name to a list of `{path, patterns, recurse}`. The groups are `all`, `gitlab_servers`, `acquire`, `nexus_servers`, `target_stores` and `pxe_servers`.
- `tasks/import_idle.yml`: input `__idle_save` (a path under `as_built_out`, or empty). It runs the two idle commands with `become`, saves their output when `__idle_save` is set, and asserts idle with a `fail_msg` naming what was running.
- `import_idle.yml`: one play on `target_stores` that includes `tasks/import_idle.yml` with no save. Exit 0 means idle.

**Plays, in order:**
0. **localhost.** First task: assert the UTC time (`now(utc=true, fmt='%H%M')`) is not 0125 to 0234, in the style of `gate1_trace.yml`. The window is [01:40, 02:35), and a start after 01:25 is refused so a capture can't run into 01:40. Make `as_built_out`. Write `measured/run.json` with the stamp, start time and `ansible --version`'s first line. Run `as_built_versions.py pins` to `versions/pins.json`. Set `module_defaults` for `uri`: `ca_path: "{{ lab_secrets_dir }}/lab-ca.crt"`, `validate_certs: true`.
1. **tgta-import01, `become: true`.** Include `tasks/import_idle.yml`, saving `measured/tgta-import01/idle-before.txt`.
2. **`as_built_hosts`, `become: true`.** Include `tasks/as_built_host.yml`. Per host:
   - Build the entry list from `as_built_files['all']` plus each group in `group_names`.
   - `find` each entry with `excludes` built from `as_built_deny`'s base-name patterns, `file_type: file`, `size: "-{{ as_built_max_bytes }}"`.
   - On localhost, pipe the `find` paths through `as_built_redact.py --filter-paths`, one path per line on stdin. Keep the paths it prints. Write every other path from `find` to `INDEX.tsv` as `refused:denied`. Do this before any `slurp`.
   - A path that Windows can't hold, such as a systemd unit name with `\x2d`, is written as `refused:path` and not saved.
   - `slurp` each, with `no_log: true`.
   - On localhost, `command: python3 -I {{ playbook_dir }}/files/as_built_redact.py --path {{ item.path }}` with `stdin` the decoded text, `stdin_add_newline: false`, `no_log: true`, `failed_when: rc not in [0, 3, 4]`.
   - Save stdout plus one newline (`content: "{{ stdout }}\n"`) with `copy` to `hosts/<host>/files<path>` for rc 0. Ansible strips trailing newlines from stdout, so this keeps every saved file ending in exactly one newline.
   - Write `hosts/<host>/INDEX.tsv`, sorted: `<path>\t<saved|refused:denied|refused:content|refused:path|too-big|missing>\t<n>`. A folder with no match gets one `missing` line.
   - Save `os-release` (`cat /etc/os-release`), `units.txt` (`systemctl list-unit-files --state=enabled --no-legend --plain`, sorted), and `nft-sc_enclave.txt` (`nft -s list table inet sc_enclave`, or `absent` when rc is not 0).
   - Measured: `ss -Htlnp`, `ss -Hulnp`, `df -B1 --output=target,fstype,size,used,avail`, `cat /proc/meminfo`, `podman stats --no-stream --format json`. Each goes through `as_built_norm.py` on localhost.
   - Versions: `podman ps --format json`, then `podman container inspect` on the names, through `as_built_norm.py containers --host <h> --user <u>`, which writes a per-host file under `.raw/versions/`. On acquire01, do the same as the runner user, with the `runuser … env XDG_RUNTIME_DIR=…` prefix that `acquire_runner_checks.yml` uses. On the bootc hosts listed in `W/probe/task-2b.md` (Task 1 found all but tgta-pilot01 and the PXE VM), `bootc status --json` through `as_built_norm.py bootc --host <h>`. Run the rootless `podman` reads for each user that file lists. On the rpm hosts in `W/probe/task-2b.md` (tgta-pilot01 and bootc-lab-pxe), `rpm -qa --qf '%{NAME}-%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}\n'`, sorted, to `versions/rpm-<host>.txt`.
3. **localhost.** First, run `as_built_norm.py aggregate .raw/versions --out-root {{ as_built_out }}` once, to build `versions/running.json` and `versions/bootc.json` from the per-host files. Then, for each host in `groups['nexus_servers'] + groups['target_stores']`, include `tasks/as_built_nexus.yml`. It `stat`s `hostvars[h].nexus_admin_password_file` first and fails if it's missing. Blob store detail paths use the type in lowercase (`blobstores/file/<name>`), and `cleanup-policies` answers 404 on CE, which is expected. Then it GETs each spec path to a raw folder under `as_built_out/.raw/nexus/<h>/`, with `no_log: true` and `status_code: [200, 404]`. Then it runs `as_built_norm.py nexus` and removes the raw folder.
4. **localhost.** The registry reads: a GET per pin (`https://{{ lab_registry }}/v2/{{ bootstrap_registry_namespace }}/<repo>/manifests/<digest>`), and per bootc host its booted ref's tag. Reads on the lab registry use basic auth (`url_username: bootc`, `url_password` from the `registry-password` file, `force_basic_auth`, `no_log: true`), after a `stat` of that file. Reads on target A's registry (`10.77.0.140:5000`) are anonymous, and the play never GETs its `/v2/`. Use the path rule and the `Accept` headers from `W/probe/task-2b.md`. Write `versions/registry.json`. Run `as_built_versions.py compare`.
5. **tgta-import01, `become: true`.** The idle check again, saving `idle-after.txt`.
6. **localhost.** Add the end time to `measured/run.json`. Print `as_built_out`, the `compare.txt` lines that aren't passes, and every `INDEX.tsv` line that isn't `saved`.

Every read task has `check_mode: false` and `changed_when: false`. Each `assert` has a `fail_msg`. The header comment gives the run commands, as `gate1_trace.yml` does.

- [ ] **Step 1: Failing tests** in `test_as_built_play.py`. Load every file with `yaml.safe_load`, as `test_gate1_play.py` does. Walk tasks inside `block`, `rescue` and `always`. Names:
  - `test_play_order_and_hosts`: the seven plays target localhost, target_stores (or tgta-import01), `as_built_hosts`, localhost, localhost, tgta-import01, localhost.
  - `test_play_is_read_only`: every task's module is in this allow-list:
    - `command`. First strip a leading `runuser -u <u> -- env XDG_RUNTIME_DIR=<d>`. The argv must then start with one of these:
      `cat /etc/os-release`, `cat /proc/meminfo`, `ss -H`, `df -B1`, `podman ps`, `podman container inspect`, `podman stats --no-stream`, `bootc status --json`, `rpm -qa`, `systemctl list-unit-files`, `nft -s list table`, `lslocks`, `id -u`, `python3 -I`, `ansible --version`;
    - `uri` (see the next test), `find`, `slurp`, `stat`, `set_fact`, `assert`, `debug`, `fail`;
    - `include_vars`, and the play-level `vars_files`, only for `files/as_built_files.yml`;
    - `copy` and `file`, only on localhost and only with `dest` or `path` starting `{{ as_built_out }}`;
    - `include_tasks` and `import_tasks`, only for the three new task files.
  - `test_uri_get_only`: every `uri` has no `method`, or `GET`, and no `body`.
  - `test_no_shell_or_flock`: no `shell`, `raw`, `script` or `flock` anywhere.
  - `test_python_only_on_localhost`: every `python3 -I` task runs on localhost or is delegated there.
  - `test_secret_tasks_are_no_log`: every task naming `nexus_admin_password`, every `slurp`, every redactor call, and every registry read that sends the registry password has `no_log: true`.
  - `test_no_secret_in_url`: no `url` holds `password`, `token`, `url_password` or `@`.
  - `test_password_file_stat_before_use`: in `as_built_nexus.yml`, a `stat` of `nexus_admin_password_file` and an assert come before the first `uri`. The same holds for the `registry-password` file before the first registry read.
  - `test_window_check_first`: play 0's first task asserts the window, and the assert covers 0125 to 0234.
  - `test_idle_check_before_and_after`: plays 1 and 5 include `import_idle.yml`; it uses `lslocks` and `podman ps`.
  - `test_deny_list_matches_redactor`: `as_built_deny` agrees with `as_built_redact.DENY` on base names. The `.pub` exception is not in `as_built_deny`, because `denied()` holds it.
  - `test_find_excludes_deny_list`: every `find` passes `excludes` built from `as_built_deny`, and a `size` limit.
  - `test_redactor_codes_handled`: the redactor task's `failed_when` allows 0, 3 and 4 only.
  - `test_filter_paths_before_slurp`: in `as_built_host.yml`, a `--filter-paths` task comes before the first `slurp`.
  - `test_redactor_stdin_no_newline`: the redactor task sets `stdin_add_newline: false`, and the save task's `content` ends in a newline.
  - `test_aggregate_after_hosts`: the `aggregate` call is in play 3, after play 2's per-host `containers` and `bootc` calls.
- [ ] **Step 2:** `PATTERN=test_as_built_play.py bash W/run-tests.sh helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** `bash W/run-tests.sh helpers` and `bash W/run-tests.sh syntax`. Expected: PASS, and `playbook: lab/playbooks/as_built.yml` and `playbook: lab/playbooks/import_idle.yml`.
- [ ] **Step 5: Commit** `feat(lab): capture the lab as built, read-only (#187)`.

### Task 7: The Hyper-V export (implementer)

**Files:**
- Create: `lab/hyperv/Export-LabAsBuilt.ps1`, `lab/hyperv/tests/Export-LabAsBuilt.Tests.ps1`.

**Interfaces:** `Export-LabAsBuilt.ps1 -OutFile <path>`. It dot-sources `LabCommon.ps1` for `$LabVms`. It writes one UTF-8 file without a BOM, with LF line ends: `{"vms": [...], "switches": [...]}`. It exits 1 with a message naming the VM if any `$LabVms` VM is missing. Run it the way Task 2b found it must run, elevated or not. Use the `Get-VHD` form that `W/probe/task-2b.md` shows works on a running VM's disk, which is `-VMId` if `-Path` fails. A Generation 1 VM has no `Get-VMFirmware`, so leave `Firmware` out for it.

Per VM, from `Get-VM`, `Get-VMProcessor`, `Get-VMMemory`, `Get-VMNetworkAdapter`, `Get-VMHardDiskDrive`, `Get-VHD`, `Get-VMDvdDrive` and `Get-VMFirmware`:
- `Name`, `Generation`, `Version`, `ProcessorCount`, `ExposeVirtualizationExtensions`;
- `MemoryStartup`, `DynamicMemoryEnabled`, `MemoryMinimum`, `MemoryMaximum`;
- `AutomaticStartAction`, `AutomaticStartDelay`, `AutomaticStopAction`, `CheckpointType`, `Path`;
- `NetworkAdapters`: `Name`, `SwitchName`, `MacAddress`, `DynamicMacAddressEnabled`;
- `Disks`: `ControllerType`, `ControllerNumber`, `ControllerLocation`, `Path`, `VhdType`, `Size`, `FileSize`, `LogicalSectorSize`;
- `DvdDrives`: `ControllerNumber`, `ControllerLocation`, `Path`;
- `Firmware` (Gen 2): `SecureBoot`, `SecureBootTemplate`, and `BootOrder` as strings (`Disk:<path>`, `Network:<switch>`, `Dvd:<path>`);
- volatile: `State`, `MemoryAssigned`, `Uptime` (as whole seconds), `Status`, `CPUUsage`.

Per switch, from `Get-VMSwitch`: `Name`, `SwitchType`, `AllowManagementOS`.

Replace `$env:USERPROFILE` in every string with `%USERPROFILE%`, case-insensitive. Replace `$env:COMPUTERNAME` with `<pc>`. Enum values are written as their names.

- [ ] **Step 1: Failing tests** in Pester 3.4 style, mocking every cmdlet, as `Stop-Lab.Tests.ps1` does:
  - `uses only read cmdlets`: parse the script with `[System.Management.Automation.Language.Parser]::ParseFile`. Every command name is a `Get-*` cmdlet, or one of `ConvertTo-Json`, `Sort-Object`, `Select-Object`, `ForEach-Object`, `Where-Object`, `New-Object`, `Join-Path`, `Split-Path`, `Test-Path`, `Write-Error`, `Write-Output`. The dot-source of `LabCommon.ps1` has no command name, so the test allows that one dot-source and no other.
  - `writes every lab VM`: all eight names from `$LabVms` appear.
  - `replaces the user profile path`: a mocked disk path under `C:\Users\someone` comes out as `%USERPROFILE%\…`, and `someone` appears nowhere.
  - `replaces the computer name`.
  - `writes no BOM and LF only`.
  - `fails when a lab VM is missing`: exit 1 and the VM's name in the message.
  - `writes enum names`: `AutomaticStartAction` is `Nothing`, not `0`.
- [ ] **Step 2:** `bash W/run-tests.sh pester`. Expected: FAIL.
- [ ] **Step 3: Implement.** Write with `[IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding $false))` after replacing CRLF with LF. Use `ConvertTo-Json -Depth 6`.
- [ ] **Step 4:** `bash W/run-tests.sh pester`, then the full Pester suite: `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Invoke-Pester -Script lab/hyperv/tests -EnableExit"`. Expected: PASS, with the old tests still passing.
- [ ] **Step 5: Commit** `feat(lab): export Hyper-V settings for the as-built record (#187)`.

### Task 8: The proof runner (implementer)

**Files:**
- Create: `lab/tools/as_built/run_proof.py`, `lab/tools/as_built/tests/test_run_proof.py`.

**Interfaces:**
- `python3 -I lab/tools/as_built/run_proof.py --vars <json> --out <dir> [--from NN] [--only NN] [--dry-run]`, run from the lab copy's root.
- `STEPS`: the spec's proof table, exactly, as a list of `Step(num, name, playbook, args, kind, vet, idle, budget)`. `kind` is `read` or `write-clean`. `args` hold `{vet_drops_json}`, `{records_drop}` and `{snapshot_pipeline}` placeholders. `vet_drops_json` is `json.dumps({"vet_drops": [...]})`.
- `EXCLUDED`: a dict from playbook name to the reason, copied from the spec's "Left out" table. A playbook may be in both `STEPS` and `EXCLUDED`, when only some of its tags are left out. Note each partial exclusion in its reason. Also `BANNED_TAGS = {"separation", "negative", "rollback", "tonight", "malware", "extra", "negative-evidence", "rerun", "waiver", "before", "route", "first", "resend", "older", "nightly"}`.
- `allowed(minute_dt, vet) -> bool`: false from 01:40 to 02:34 UTC (02:35 is allowed). When `vet`, also false at minutes 17 to 30 and 47 to 58.
- `next_start(now, step) -> datetime`: the first whole minute at or after `now` where every minute in `[start, start + budget)` is allowed. It raises `ValueError` if none within 24 hours. A budget may end on the first banned minute, because the end of the range is not part of it.
- Budgets are the spec's. If a measured run takes longer than 8 minutes, scale the read budgets by `ceil(measured / 8)`, cap each budget at 16, and record any step that needs more. `lab_health.yml` took 13 seconds in a vet slot, so nothing scales today.
- `Runner(clock, sleep, run)`: `run(argv, out_path) -> rc` is injected, so tests need no subprocess. The real `run` starts `subprocess.run(argv, stdout=file, stderr=STDOUT)`. `strip_ansi(text) -> str` is a pure function. The `Runner` calls it on each saved file, so a test with a fake `run` can still check it.
- Each step's command is `["lab/run-tools.sh", "ansible-playbook", "lab/playbooks/<playbook>", *args]`.
- The idle check is `["lab/run-tools.sh", "ansible-playbook", "lab/playbooks/import_idle.yml"]`. Not idle (rc not 0) means sleep 300 and retry, up to 6 tries in all, then stop. When the check passes, call `next_start(now, step)` again. If the start moved, sleep to it and run the idle check again. This stops a long idle wait from pushing a step into a quiet window.
- Output: `NN-<name>.txt` starts with `# step`, `# command`, `# start`, `# end`, `# rc` lines. `SUMMARY.md` has a table: `| # | Step | Kind | Start (UTC) | Minutes | rc | Result |`. Result is `PASS`, `FAIL`, `OVERRAN` (passed but ran past its budget), `SKIPPED` or `STOPPED`.
- Exit codes: 0 all `PASS` or `OVERRAN`; 1 any `FAIL`; 3 stopped (idle never came, or a write-clean step failed); 2 bad vars. After a write-clean failure, step 20 (`lab_health_end`) still runs, because that is when the lab most needs checking. The other later steps are `SKIPPED`.

- [ ] **Step 1: Failing tests.** Fake clock, sleep and run. Names:
  - `test_vet_step_waits_for_slot`: now 10:20, vet, budget 8 → 10:31.
  - `test_vet_step_budget_must_fit`: now 10:40, vet, budget 8 → 10:59.
  - `test_nonvet_step_ignores_quiet_windows`: now 10:20, not vet → 10:20.
  - `test_blackout`: now 01:35, not vet, budget 8 → 02:35. Now 01:31, budget 10 → 02:35. Now 01:30, budget 10 → 01:30, because a budget may end on the first banned minute.
  - `test_budget_longer_than_slot_refused`: the :59 to :16 slot is 18 minutes. Budget 17 at 10:31 gives 10:59. Budget 18 also gives 10:59. Budget 19 raises `ValueError`.
  - `test_every_check_classified`: each `lab/playbooks/*_checks.yml` is in `STEPS` or `EXCLUDED`, or both. Find the folder from `Path(__file__).resolve().parents[3] / "playbooks"`.
  - `test_step_tags_exist`: each `--tags` and `--skip-tags` value appears as a tag in its playbook. Use PyYAML here; the test image has it.
  - `test_no_banned_tags`: no step's `--tags` holds a banned tag; `route` appears only after `--skip-tags`. `first`, `resend`, `older` and `nightly` are `s5_pass` values, not tags, so the next test covers them.
  - `test_catalog_import_pass_is_setup`: the only `s5_pass` value in `STEPS` is `setup`.
  - `test_order`: steps 1 and 20 are `lab_health.yml`; every `write-clean` step comes after every `read` step except step 20.
  - `test_idle_check_before_idle_steps`: the fake `run` sees the idle argv right before each step with `idle`, and never before a step without it.
  - `test_idle_retry_then_stop`: idle fails six times → exit 3, five sleeps of 300, later steps `SKIPPED`.
  - `test_idle_wait_recomputes_slot`: idle fails twice, and the wait moves the clock to a quiet window. The step then waits for the next slot, and the idle check runs again before it.
  - `test_read_failure_continues` and `test_write_failure_stops_run`. In the second, every later step is `SKIPPED` except step 20.
  - `test_step_20_runs_after_write_failure`: after a write-clean failure, step 20 runs and its result is in `SUMMARY.md`, and the exit code is 3.
  - `test_overran_marked`.
  - `test_ansi_stripped`: tests `strip_ansi` directly, and that the `Runner` calls it on the saved file.
  - `test_vars_substituted` and `test_missing_var_exit_2`.
  - `test_dry_run_runs_nothing`: it prints each step's planned start and command, and `run` is never called.
  - `test_summary_table`.
- [ ] **Step 2:** `PATTERN=test_run_proof.py bash W/run-tests.sh tools`. Expected: FAIL.
- [ ] **Step 3: Implement.** Standard library only in `run_proof.py`.
- [ ] **Step 4:** `bash W/run-tests.sh tools`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): run the safe checks as proof, inside the allowed windows (#187)`.

### Task 9: How to run it (implementer)

**Files:**
- Create: `lab/tools/as_built/README.md`.
- Modify: `lab/README.md`. Add `### 31. Recording the lab as built: PC-F1-S2 (VM)` before `## Power down and bring up`. S1 (#186) adds `### 30.` above that same heading. In this branch step 29 is the last, so write 31 and leave the gap. Task 11 keeps both.

- [ ] **Step 1: `lab/tools/as_built/README.md`.** Under 80 lines. The four commands (capture, Hyper-V, proof, compare two captures), what each writes, the windows and the idle rule, and why the proof leaves out the checks it does. Link the spec for the full table.
- [ ] **Step 2: `lab/README.md`.** About 25 lines: the run order of Task 10, the `diff -r -x measured` check, and the scan before commit. Link `lab/tools/as_built/README.md`.
- [ ] **Step 3:** `python docs/as-built/check_pages.py` still exits 0. Read both files once for sentence length.
- [ ] **Step 4: Commit** `docs(lab): how to record the lab as built (#187)`.

### Task 10: Capture, prove, capture again (controller, LIVE)

**Window:** start between 02:35 and 20:30 UTC, so the proof ends well before 01:40. The runner enforces the vet slots itself. Allow four hours.

**Gate:** Tasks 1 to 9 are done, and `bash W/run-tests.sh all` passes. S1's live runs (its Task 7) are done. Never run this task at the same time as S1's runs 1 and 2, because the proof's writes and reads would look like drift in S1's compares. Record the order in the ledger. The goal of 2026-11-27 covers these checks. Write-and-clean checks are the lab's usual checks, run in the usual way.

- [ ] **Step 1: Refresh** `~/pc-f1-s2-lab` with README step 2. Copy `W/proof-vars.json` to `~/pc-f1-s2-lab/.as-built/proof-vars.json`.
- [ ] **Step 2: Capture A.** `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml`. Note the folder it prints as A. Expected: `failed=0`. Read the printed `INDEX.tsv` and `compare.txt` lines. Stop only on a play failure, a secret hit, or a required file that is missing (step 3a). Record every other `refused:`, `DRIFT` or `MISSING` line for the README. Never fix a `DRIFT` by changing the lab.
- [ ] **Step 3: Secrets, quick check.** `grep -rnE 'glpat-|glrt-|glrunner-|\$2[aby]\$|BEGIN .*PRIVATE' ~/pc-f1-s2-lab/.as-built/<A>/`. Expected: nothing. The full scan is Task 12.
- [ ] **Step 3a: Required files** (AC1, AC2, AC4). Check that capture A holds what the spec requires. In A's folder on the PXE VM:
  ```
  cd ~/pc-f1-s2-lab/.as-built/<A>
  for h in dmz-git01 vet-git01; do grep -cP 'gitlab\.rb\tsaved' hosts/$h/INDEX.tsv; grep -c 'initial_root_password.*<redacted>' hosts/$h/files/var/lib/gitlab/config/gitlab.rb; done
  grep -P 'config\.toml\t(?!saved)' hosts/*/INDEX.tsv
  grep -rL 'token = "<redacted>"' hosts/*/files --include=config.toml
  for s in vet-store01 tgta-import01; do for n in repositories blobstores cleanup-policies content-selectors roles privileges users realms anonymous tasks routing-rules; do test -f nexus/$s/$n.status || echo "no status: $s $n"; done; done
  ```
  Expected: each count is 1 or more, and the other commands print nothing. A gap stops the task: find the cause, fix it, and capture again.
- [ ] **Step 4: Hyper-V** (Windows, PowerShell tool). `powershell -ExecutionPolicy Bypass -File lab/hyperv/Export-LabAsBuilt.ps1 -OutFile <scratchpad>/hyperv-raw.json`. Then `python lab/playbooks/files/as_built_norm.py hyperv <scratchpad>/hyperv-raw.json --out-root <scratchpad>/hv`. Run it the way Task 2b found it must run, elevated or not. Check that `Get-ChildItem -Recurse -File <scratchpad>/hv | Select-String -SimpleMatch -Pattern 'joe', $env:COMPUTERNAME` finds nothing. Use `Select-String` here, because `grep` may not exist in this shell. Copy `hv/` to `~/pc-f1-s2-lab/.as-built/hyperv-<stamp>/` with `scp`.
- [ ] **Step 5: Plan the proof.** `python3 -I lab/tools/as_built/run_proof.py --vars .as-built/proof-vars.json --out .as-built/proof-<stamp> --dry-run`. Check each planned start against the windows. Expected: all 20 steps fit before 01:40.
- [ ] **Step 6: Run the proof.** Start it so an SSH drop can't stop it: `nohup setsid python3 -I lab/tools/as_built/run_proof.py --vars .as-built/proof-vars.json --out .as-built/proof-<stamp> > .as-built/proof-<stamp>.log 2>&1 &`. Watch `SUMMARY.md` with read-only checks. Expected: exit 0, and every step `PASS`. One known exception: `lab_health.yml` (steps 01 and 20) fails today on vet-store01's Nexus check "Recommended Limits for H2", at 32,209 requests a day against a limit of 20,000. It is filed as #188. Keep `lab_health` strict. Record that one failed check as a known limit that names #188, in the ledger and the README. Any other failed check is a real failure. The red line stays in the record for Joe to read, and the exit code is then 1.
  - If a read step fails, read its file. Record the reason. Re-run that step alone with `--only NN` once the cause is clear and fixed. A failure that comes from moved state, not a broken lab, is recorded in the README instead.
  - If a write-clean step fails, stop. Check that its test data is gone: `checks/` folders on vet-store01, the `tgt-read-probe` user, and pulled images on tgta-pilot02. Clean up by hand only with the commands its `always:` block uses. Record it.
  - If a step is `OVERRAN`, check that it did not touch a vet host during a quiet window. Record it.
- [ ] **Step 7: Capture B.** The same command as step 2. Note the folder as B. Its date is the snapshot date.
- [ ] **Step 8: The diff** (AC10). `diff -r -x measured -x .raw ~/pc-f1-s2-lab/.as-built/<A> ~/pc-f1-s2-lab/.as-built/<B>`. Expected: no output. Save any output to `W/diff-A-B.txt`, and explain each line in the README draft.
- [ ] **Step 9: Ledger.** Record the run times, A, B, the proof folder, any failure and its reason.

### Task 11: Merge main after S1 (controller)

**Gate:** PR for #186 has merged into main. Until then, stop here. Every earlier task can finish first.

- [ ] **Step 1:** `git fetch origin && git merge origin/main` in this worktree. Resolve any conflict in `lab/README.md` by keeping both sections. S1's `### 30.` stays above S2's `### 31.`, and both stay before `## Power down and bring up`.
- [ ] **Step 2:** Check that `lab/tools/secret_scan/scan.sh` and `snapshots/README.md` exist. Read S1's README on how to run the scan.
- [ ] **Step 3:** `bash W/run-tests.sh all`. Expected: PASS.
- [ ] **Step 4:** Refresh `~/pc-f1-s2-lab` with README step 2. Its `.as-built/` folder stays.

### Task 12: Scan and commit the snapshot (controller, LIVE on the PXE VM only)

**Window:** any time except 01:40 to 02:35 UTC. It touches only the PXE VM.

**Gate:** Tasks 10 and 11 are done.

- [ ] **Step 1: Assemble** on the PXE VM, with `D=snapshots/<B's date>/lab`:
  `mkdir -p ~/pc-f1-s2-lab/$D && cd ~/pc-f1-s2-lab && cp -a .as-built/<B>/. $D/ && cp -a .as-built/hyperv-<stamp>/hyperv $D/ && cp .as-built/hyperv-<stamp>/measured/hyperv.json $D/measured/ && cp -a .as-built/proof-<stamp> $D/proof`. Then pass every file in `$D/proof` (each `NN-*.txt` and `SUMMARY.md`) through `python3 -I lab/playbooks/files/as_built_redact.py --path <file>`, write the result back, and record the `redactions=` counts. The proof output is raw Ansible output, and nothing else redacts it.
- [ ] **Step 2: The README.** Write `$D/README.md` on Windows with the Write tool, then copy it up. It covers:
  - what each folder holds (the spec's layout table, in short);
  - how it was made: the commands, the date, runs A and B;
  - what a re-run does, and the `diff -r -x measured` check;
  - the redaction rules in two lines, and that S1's scan passed;
  - every `INDEX.tsv` line that isn't `saved`;
  - every `compare.txt` line that isn't `MATCH`, `IN-REGISTRY`, `IDLE`, `CURRENT` or `ROLES`;
  - that every saved file ends in one newline, that the Nexus users' email and name keys are dropped, and that proof files were passed through the redactor;
  - the known `lab_health` limit on steps 01 and 20, naming #188, if it still shows;
  - the proof summary, the left-out checks in one line each, and any failure or `OVERRAN` with its reason.
- [ ] **Step 3: Scan** (AC3). `lab/tools/secret_scan/scan.sh $D`. Expected: exit 0. On exit 1, read the file and rule it names. Never print the value. For a real secret, add a redactor rule and a test (Task 3's file), then re-run capture B and Task 12 from step 1. For a false positive, such as a digest or a base64 blob, add a reviewed path-and-rule entry to `lab/tools/secret_scan/gitleaks.toml`, with a comment that says why. S1's README describes how. On exit 2, fix the scan's setup. Then check for personal addresses: `grep -rnE '[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}' $D`. Expected: nothing personal.
- [ ] **Step 4: Size** (AC11). `du -sb $D` under 5,000,000, and `find $D -type f -size +1M` prints nothing.
- [ ] **Step 5: Copy down.** `tar -C ~/pc-f1-s2-lab -cf - $D | <ssh> ... > <scratchpad>/lab-snapshot.tar`, then extract into the worktree. Compare `find $D -type f -exec sha256sum {} + | sort` on both sides. Expected: identical.
- [ ] **Step 6: Index line.** In `snapshots/README.md`, change S2's line from "added by #187" to the real link and date.
- [ ] **Step 7: Line ends.** `git add snapshots/` then `git ls-files --eol snapshots/<date>/lab | grep -v 'i/lf'`. Expected: nothing.
- [ ] **Step 8: Commit** `docs(snapshots): the rest of the lab as built on <date> (#187)`.
- [ ] **Step 9: Scan again** on the committed tree. Copy the committed `$D` up to a fresh folder inside `~/pc-f1-s2-lab`, because S1's scan exits 2 for a target outside the lab copy, and run `scan.sh` on it. Expected: exit 0.

### Task 13: Record and finish (controller)

- [ ] **Step 1: Page 05** (AC12). Task 11's merge brought S1's H2, "Snapshots of the lab as built", into `docs/as-built/05-lab-and-operations.md`. Edit that H2: replace "added by #187" with the S2 text. Put S2's row beside S1's in "What was proven": the claim, `as_built.yml` plus `run_proof.py`, what it asserts (20 steps, the A-to-B diff), and the PR. Put S2's new paths beside S1's in "Where the code is". Run `python docs/as-built/check_pages.py`. Expected: exit 0. (An implementer may draft this step.)
- [ ] **Step 2: Architecture doc** (AC12). In `cross-enclave-architecture.md`'s "Phase 1 as built" section, add one or two lines linking `snapshots/<date>/lab/README.md`, next to S1's GitLab snapshot. Add a change-log line to the same file, as S1 does.
- [ ] **Step 3: Commit** `docs: the lab as built, on page 05 and in the architecture doc (#187)`.
- [ ] **Step 4: Screenshots** (AC13), with `lab/tools/screenshots/`, as text captures:
  - `versions/compare.txt`;
  - `proof/SUMMARY.md`;
  - optional: the Nexus roles page on vet-store01.

  Check each for tokens, passwords and the Windows user name. Save them under the vault's `screenshots/PC-F1-S2/`, and add them under a PC-F1-S2 heading, apart from S1's, in [Screenshots](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/Screenshots.md).
- [ ] **Step 5: Notes.** Add a PC-F1-S2 section, apart from S1's, to the vault's [implementation-notes](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): run times, the probe's findings, any refused file or failed step, and the rulings.
- [ ] **Step 6: Sync** (AC14). `python docs/superpowers/sync_to_vault.py` from this worktree.
- [ ] **Step 7: Final review.** Dispatch an Opus whole-branch review (`model: opus`, because it's the final whole-branch review). Act on its findings, and re-run `bash W/run-tests.sh all`.
- [ ] **Step 8: PR.** Push the branch. Write the body to a file and run `gh pr create --base main --title "feat(lab): record the rest of the lab as built (#187)" --body-file <file>`. The body has `Closes #187`, the proof summary, the A-to-B diff result, the scan result, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 9: Merge** if the Phase 1 goal still covers PC-F1; otherwise ask Joe. Squash, then sync to the vault again (#89). Move the story's Kanban card. Update the handoff note.

## Self-review

- **Spec coverage:**
  - AC1: Task 6 (`INDEX.tsv`) and Task 10 steps 2 and 3a.
  - AC2: Task 3's tests (including `--filter-paths`), Task 6's `test_deny_list_matches_redactor`, and Task 10 steps 3 and 3a.
  - AC3: Task 12 steps 3 and 9.
  - AC4: Task 4 (`test_password_keys_dropped_any_depth`, `test_privileges_custom_only_with_count`) and Task 6 play 3.
  - AC5: Task 5 and Task 6 play 4.
  - AC6: Task 4 (`ports`, `disk`, `meminfo`, `podman-stats`) and Task 10 step 4.
  - AC7: Task 7 and Task 10 step 4.
  - AC8: Task 6's read-only tests, and the idle files from plays 1 and 5.
  - AC9: Task 8 and Task 10 step 6.
  - AC10: Task 4 and 5 stability tests, and Task 10 step 8.
  - AC11: Task 12 step 4.
  - AC12: Task 12 steps 2 and 6, and Task 13 steps 1 and 2.
  - AC13: Task 13 step 4.
  - AC14: Task 13 step 6.
- **Risks** (spec): 1, Task 3 and Task 12 step 3. 2, Task 6's read-only tests. 3, Task 10 step 8. 4, Tasks 6 and 8 idle tests. 5, Task 8's window tests and `OVERRAN`. 6, Task 1 step 8. 7, Task 11's gate.
- **Names used the same way everywhere:** `as_built_redact.py --filter-paths`, `as_built_norm.py aggregate`, `strip_ansi`, `W/probe/task-2b.md`, `as_built.yml`, `as_built_out`, `as_built_hosts`, `as_built_files`, `as_built_deny`, `as_built_redact.py` (`DENY`, `denied`, `redact`), `as_built_norm.py`, `as_built_versions.py` (`pins`, `compare`), `import_idle.yml`, `run_proof.py` (`STEPS`, `EXCLUDED`, `BANNED_TAGS`, `allowed`, `next_start`, `Runner`), `Export-LabAsBuilt.ps1`, `proof-vars.json`.
- **Order:** the probe (Tasks 1 and 2b) comes first, because Tasks 3 to 7 need its shapes and paths. The helpers come before the playbook that calls them. Capture A, the proof and capture B run in one window. The scan waits for S1, and nothing else does.
- **No placeholders:** every task names its files, tests and expected results. The blanks are the probe's values (in the ledger's probe section, `W/probe/task-2b.md` and `W/proof-vars.json`) and the values the live run prints.
