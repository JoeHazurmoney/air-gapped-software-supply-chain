---
type: Plan
description: "P1-F8-S3 plan, revision 1. Superseded by the 2026-11-30 revision."
story: P1-F8-S3
issue: 175
status: superseded
created: 2026-11-27
---
> **Superseded on 2026-11-30.** Read [the revised plan](2026-11-30-p1-f8-s3-bootc-upgrade.md) instead.

# P1-F8-S3 bootc Pilot Upgraded from the Target Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tgta-pilot02 switches once to target A's registry, upgrades to the newer vendor bootc build when bundle N+1 arrives, and rolls back on the host with no new crossing.

**Architecture:**
- Option A: the vendor `almalinux-bootc-10.3` at two digests. Bundle N carries the older (a manifest pin); bundle N+1 the newer (the bot's MR).
- The import station tags each image's newest version `stable`. The pilot follows `almalinux-bootc-10.3:stable`.
- `pilot_bootc.yml` makes the lab settings local `/etc` files first, so the switch keeps SSH, sudo, the address, the CA and time.
- `bootc_status.py` reads `bootc status --json` for the checks.

**Tech Stack:** Ansible through `lab/run-tools.sh`; Python 3.12; bootc, ostree and podman on AlmaLinux 10.3 image mode.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f8-s3-bootc-upgrade-design.md`. Read it first. It is the authority where this plan is silent.

**Base:** main after P1-F7-S1, P1-F7-S2 (G6), P1-F1-S8, P1-F6-S2 (G5) and P1-F8-S2 have merged. Bundle N, built with the older pin, is imported. Branch `<n>-p1-f8-s3-bootc-upgrade`.

## Global Constraints

- **The pin comes first** (spec Call 1). Target A's manifest must pin `almalinux-bootc-10.3` at `10.3-20261117` before bundle N is built. **This must happen before S1's bundle,** so the controller schedules it with G5's first build.
- **No retagging on the target,** and no `skopeo copy` into docker-hosted by hand. The newer digest arrives in bundle N+1.
- **Reboots only when the proof says.** The update timer is masked from Task 5 step 1 until step 8.
- **The Hyper-V console is the way back.** Before the switch, confirm the console login works for `labadmin`.
- **Unit tests** run with the S1 runner pattern on the PXE VM (Task 2).
- **Live work is gated** (Tasks 1 and 5). Not between 01:40 and 02:20 UTC.
- **GitLab changes:** the manifest pin and the bot's MR are MRs in vet-git01's `manifests` project. Claude may merge them. A change to G6's import code (Task 4) goes by seed MR, if that code is a seeded project.
- **Commits:** Conventional Commits ending in `(#TBD)`, a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **Task 1 measures before any code.** Config-diff, the image's file list and `rpm -q`, and the memory of `bootc upgrade --check`. These can stop the story.
2. **`chrony.conf` is always written by the playbook,** with the lab server. A local file is kept by every later switch, so this is safe either way.
3. **The checks read `bootc status --json`,** never the text form. The text form changes between bootc releases.

## Review Focus

1. **A lab setting that came from the image.** After the switch the host loses it. Task 1 step 3; Task 5 step 3.
2. **`bootc status --json` with a staged deployment,** or a null rollback slot. Task 3, `test_staged_and_null_rollback`.
3. **The `stable` tag moving before an import finishes.** Task 4, `test_stable_moves_only_after_ok`.

---

## File Structure

- `lab/playbooks/files/bootc_status.py` (new), `lab/playbooks/files/tests/test_bootc_status.py` (new), `lab/playbooks/files/tests/fixtures/bootc-status-*.json` (new, three).
- `lab/playbooks/pilot_bootc.yml` (new), `lab/playbooks/pilot_bootc_checks.yml` (new), `lab/playbooks/templates/chrony-lab.conf.j2` (new).
- `lab/playbooks/tasks/host_checks.yml`: `host_expected_image`.
- `lab/inventory/host_vars/tgta-pilot02.yml` (new): `host_expected_image`, `pilot_policy_extra_scopes: []`, `pilot_bootc_older`, `pilot_bootc_newer`.
- Only if G6 lacks it: the `stable` tag in G6's import code and its test (Task 4).
- Docs: `docs/as-built/07-pilots-and-gate-1.md`, `docs/runbooks/upgrade-a-bootc-host.md` (new), `lab/README.md`, `cross-enclave-architecture.md`.

---

### Task 1: The gate. Merge main, check every Interface, and measure

- [ ] **Step 1:** `git fetch && git merge origin/main`. Confirm the stories in **Base** have merged. If not, stop and report.
- [ ] **Step 2: Re-check each assumed Interface** (spec table):
  - G6 tags `<product id>:stable` after a good import. Record the file and function, or "missing" (then Task 4 runs).
  - G5's lock pins an OCI tag, and the bot proposes the newer build.
  - The imported bundle N's lock names only `10.3-20261117` for `almalinux-bootc-10.3`. **If it names the newer build, stop and report:** Call 1's pin didn't happen first.
  - S2's `certs.d`, `policy.json` and `pilot_policy_extra_scopes` are on tgta-pilot02.
  - G1's `when: lab_host_mode == 'image'` in `host_checks.yml`.
- [ ] **Step 3: Measure (LIVE, read-only, gated).** On tgta-pilot02:
  - `sudo ostree admin config-diff`. Record which of the spec's needs are local (`M` or `A`).
  - `sudo podman run --rm 10.77.0.140:5000/almalinux-bootc-10.3:stable rpm -q python3 podman chrony openssh-server firewalld`, then `sudo podman rmi` it. Expected: the first four installed. Record whether firewalld is there, but don't stop: Joe exempted the pilot (2026-11-27). Set `enclave_firewall_exempt: true` in `lab/inventory/host_vars/tgta-pilot02.yml`, and check that P1-F0-S4's `enclave_firewall.yml` and its checks skip a host with that flag and print its name. If they don't, add that skip as a small commit `feat(lab): let a host be exempt from the enclave firewall (#TBD)`, with a unit or syntax check.
  - For each need not local: list the file in the lab image and in the vendor image (`podman run … ls -l`). Add each to `pilot_bootc.yml`'s list.
  - `sudo bootc upgrade --check` while sampling `free -m` every second. Record the lowest available. If under 300 MB, stop and report (spec risk 3).
- [ ] **Step 4:** In Hyper-V, log in at tgta-pilot02's console as `labadmin`. If it fails, stop and report.

If anything differs from the spec, stop and report.

### Task 2: The test runner

- [ ] **Step 1:** Copy S2's runner to `.superpowers/sdd/2026-11-27-p1-f8-s3-bootc-upgrade/run-tests.sh` (git-excluded). Set `WT` and `~/p1-f8-s3-test`. Keep `helpers` and `labtests`.
- [ ] **Step 2:** `bash <runner> all`. Expected: PASS.

### Task 3: `bootc_status.py`

**Files:**
- Create: `lab/playbooks/files/bootc_status.py`, `lab/playbooks/files/tests/test_bootc_status.py`, three fixtures (Task 1's real output, cut: before the switch, after the upgrade, with a staged deployment)

**Interfaces:**
- `summary(status: dict) -> dict`: `{booted_image, booted_digest, rollback_image, rollback_digest, staged_digest}`. Each `None` if the slot is empty. Reads `status.booted.image.image.image` and `status.booted.image.imageDigest`, the same for `rollback` and `staged`.
- `expect(status: dict, image: str, booted: str, rollback: str | None = None) -> list[str]`: one error line per mismatch.
- CLI: `bootc_status.py check --image I --booted D [--rollback R]` reads the JSON on stdin; exit 1 and print each error.

- [ ] **Step 1: Failing tests:**
  - `test_summary_before_switch`: booted image `10.77.0.10:5000/bootc/server:stable`, rollback `None`.
  - `test_summary_after_upgrade`: booted `sha256:1dcb742a…`, rollback `sha256:32d6ada8…`, image `10.77.0.140:5000/almalinux-bootc-10.3:stable`.
  - `test_staged_and_null_rollback`: a staged slot is read; a `null` rollback is `None`, not an error.
  - `test_expect_names_each_mismatch`: a wrong image and a wrong digest give two lines.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): read bootc status for the pilot checks (#TBD)`.

### Task 4 (only if Task 1 found it missing): the `stable` tag at import

**Files:** G6's import module and its tests, as named in Task 1.

**Interfaces:**
- After an import's result is `ok`, for each OCI entry in the imported lock, tag its newest version (the last in lock order) as `<product id>:stable`. The digest is the entry's `digest`. A failed import moves nothing.

- [ ] **Step 1: Failing tests:** `test_stable_moves_only_after_ok` (a failed import leaves `stable` alone); `test_stable_names_the_lock_digest` (the tag's digest is the lock's `digest`, not `index_digest`).
- [ ] **Step 2:** Run in the import image's runner. Expected: FAIL.
- [ ] **Step 3: Implement,** following G6's code style for tags.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(import): tag each image's newest version as stable after a good import (#TBD)`. Tell G6's owner in the PR body.

### Task 5: The playbooks and the host check

**Files:**
- Create: `lab/playbooks/pilot_bootc.yml`, `lab/playbooks/pilot_bootc_checks.yml`, `lab/playbooks/templates/chrony-lab.conf.j2`, `lab/inventory/host_vars/tgta-pilot02.yml`
- Modify: `lab/playbooks/tasks/host_checks.yml`

**Interfaces:**
- `pilot_bootc.yml`, `hosts: target_a_image_pilots`, `become: true`:
  - copy the lab CA to `/etc/pki/ca-trust/source/anchors/target-a-lab-ca.crt`, then `update-ca-trust`;
  - template `/etc/chrony.conf` (server 10.77.0.10 iburst), then restart chronyd;
  - the extra files Task 1 found;
  - `systemd` mask or unmask `bootc-fetch-apply-updates.timer`, from `pilot_bootc_timer` (`masked` or `enabled`, required).
- `pilot_bootc_checks.yml`, same hosts:
  - `prep`: each need is local (`ostree admin config-diff` lists it); `rpm -q` in the older image passes.
  - `switched`: `bootc_status.py check --image <stable ref> --booted <older>`.
  - `upgraded`: `--booted <newer> --rollback <older>`.
  - `rolledback`: `--booted <older> --rollback <newer>`.
  - Every tag also asserts `sshd` and `chronyd` are active and `chronyc sources` lists 10.77.0.10.
- `host_checks.yml`: `that: __image == (host_expected_image | default(lab_registry ~ '/bootc/server:stable'))`.
- `host_vars/tgta-pilot02.yml`:
  ```yaml
  host_expected_image: 10.77.0.140:5000/almalinux-bootc-10.3:stable
  pilot_policy_extra_scopes: []
  pilot_bootc_older: sha256:32d6ada827761b63a578291da6f2cf75e995701a445e7f064a3a4ee7441bfea7
  pilot_bootc_newer: sha256:1dcb742af9ae2c25d5a05b5fc98b43d10b0c0f0d34c90dc179befdee803f559f
  ```
  The file is committed now, but its values only hold after the switch. So the live task applies S2's policy again only after the switch.

- [ ] **Step 1: Failing test** in `lab/tests/test_lab_hosts.py` (or a new `lab/tests/test_pilot_vars.py`): `test_pilot02_digests_are_in_the_catalog` (both digests appear in `almalinux-bootc-10.3.yaml`'s notes); `test_other_hosts_keep_the_default_image` (no other host sets `host_expected_image`).
- [ ] **Step 2:** `bash <runner> labtests`. Expected: FAIL.
- [ ] **Step 3: Implement** the playbooks, template, host vars and the `host_checks.yml` line. `--syntax-check` each playbook.
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): prepare and check the bootc pilot for target A's registry (#TBD)`.

### Task 6: LIVE, GATED. Switch, upgrade, roll back

**Gates:** Task 1 passed; bundle N (older pin) is imported; Joe has given the go-ahead. Not between 01:40 and 02:20 UTC. Refresh `~/p1-f8-s3-lab` first. If Task 4 ran, its seed MR merges and deploys first, and `stable` is re-checked.

- [ ] **Step 1:** `pilot_bootc.yml --limit tgta-pilot02 -e pilot_bootc_timer=masked`. Then `pilot_bootc_checks.yml --tags prep`. Expected: PASS (AC2).
- [ ] **Step 2:** On the pilot: `sudo bootc switch 10.77.0.140:5000/almalinux-bootc-10.3:stable`, then `sudo systemctl reboot`.
- [ ] **Step 3:** `--tags switched`. Expected: PASS. Then `pilot_image.yml --limit tgta-pilot02` (the policy now drops the lab registry), and `isolated.yml --limit tgta-pilot02`. Expected: PASS (AC3, AC6). Capture `sudo bootc status`.
  - If SSH fails, use the console: `sudo bootc rollback && sudo systemctl reboot`. Then stop and report.
- [ ] **Step 4:** `podman pull 10.77.0.10:5000/bootc/server:stable` on the pilot. Expected: "Source image rejected" (AC6).
- [ ] **Step 5:** Merge the bot's MR in vet-git01's `manifests` that moves the pin to `10.3-20261121`. Wait for bundle N+1's build, crossing and import (G5, G6 runbooks). Check `stable` now names `sha256:1dcb742a…` (`skopeo inspect` from the pilot).
- [ ] **Step 6:** `sudo bootc upgrade`, then reboot. `--tags upgraded`. Expected: PASS (AC4). Capture `bootc status`.
- [ ] **Step 7:** `sudo bootc rollback`, then reboot. `--tags rolledback`. Expected: PASS (AC5). Capture `bootc status`. Then `sudo bootc rollback` and reboot again; `--tags upgraded`. Expected: PASS.
- [ ] **Step 8:** `pilot_bootc.yml -e pilot_bootc_timer=enabled` (Call 3). Then `isolated.yml --limit tgta-pilot02`. Expected: PASS.
- [ ] **Step 9: Screenshots:** the three `bootc status` captures from steps 3, 6 and 7, as text. Save under the vault's `screenshots/P1-F8-S3/`, and add them to the Screenshots note.

### Task 7: Docs and finish

- [ ] **Step 1:** Add S3 to `docs/as-built/07-pilots-and-gate-1.md`, with the spike decision (AC1). Write `docs/runbooks/upgrade-a-bootc-host.md`: the switch (once), the upgrade, the rollback, and the console fallback. Update `cross-enclave-architecture.md`'s platform table (bootc row) and `lab/README.md`. `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: Commit** `docs: the bootc pilot upgraded from target A's registry (#TBD)`.
- [ ] **Step 3:** Add a P1-F8-S3 section to the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): Task 1's config-diff and memory, each reboot's time, and the calls. Run `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 4:** Push. `gh pr create --base main --title "feat(lab): upgrade the bootc pilot from target A's registry" --body-file <file>`. The body has `Closes #TBD` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

## Self-review

- **Spec coverage:** AC1 Task 7. AC2 Task 6 step 1. AC3 step 3. AC4 steps 5 and 6. AC5 step 7. AC6 steps 3 and 4. AC7 Tasks 6 and 7.
- **Risks:** settings from the image (Task 1 step 3); python3 in the image (Task 1 step 3); memory (Task 1 step 3); `stable` missing (Task 4); the MR merged too soon (Global Constraints, Task 6 step 5).
- **Names:** `bootc_status.py`, `summary`, `expect`; `host_expected_image`, `pilot_bootc_timer`, `pilot_bootc_older`, `pilot_bootc_newer`, `pilot_policy_extra_scopes`; group `target_a_image_pilots`; tag `stable`.
- **Order:** the manifest pin must land before G5's first bundle. That is outside this plan's tasks, so the controller must schedule it.
