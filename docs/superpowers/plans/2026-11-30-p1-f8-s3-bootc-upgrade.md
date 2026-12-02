---
type: Plan
description: "P1-F8-S3 plan, revision 2: spike, then a bootc-pair helper, a status helper and two playbooks for tgta-pilot02, then the live switch, upgrade and rollback, and the docs."
story: P1-F8-S3
issue: 175
status: draft
created: 2026-11-30
---
# P1-F8-S3 plan: bootc pilot upgraded from target A's registry (revision 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tgta-pilot02 switches to the vendor `almalinux-bootc-10.3` image in target A's registry, upgrades to the newer digest with `bootc upgrade`, and rolls back on the host.

**Architecture:**
- Option A, in place. A prep step writes the lab CA, the sshd hardening, `chrony.conf` and a masked update timer into the pilot's `/etc`. Then `bootc switch` to the older digest, `bootc switch --mutate-in-place` to follow `:stable` (inside `unshare -m` with `/sysroot` remounted read-write; the spike proved it on 2026-11-30), and `bootc upgrade` to the newer digest.
- Both digests come from the newest imported bundle's `resolved.yaml`, through a new `bootc-pair` command in `pilot_images.py`.
- One change playbook with a tag per step, one read-only checks playbook, and a helper that reads `bootc status --format=json`.

**Tech Stack:** Ansible through `lab/run-tools.sh`; Python 3.12 and PyYAML in the acquire-tools image; bootc 1.16.4, ostree and podman on AlmaLinux 10 image mode.

**Spec:** `docs/superpowers/specs/2026-11-30-p1-f8-s3-bootc-upgrade-design.md`. Read it first. It is the authority where this plan is unclear.

**Branch:** `175-p1-f8-s3-bootc-upgrade`, worktree `C:/Users/user/Documents/claude-code/asc-175-p1-f8-s3-bootc-upgrade`. It is based on main today, which lacks S1 and S2. See Tasks 1 and 3.

## Order and dependencies

**Status (2026-11-30):** Tasks 1 to 3 are done. S1 (#168) and S2 (#174) are merged, and this branch is rebased on main `0df8ba0`. The bullets below are the history. The spike was GO. Task 1 step 2 (the console login check) moved to Task 9's gates. Tasks 4 to 12 carry the preflight rulings (B1, B2, F2 to F10), so each task reads on its own.

- **S1 (#168) and S2 (#174) are not merged.** S2 uses the same pilot. S2's live proof is done (2026-11-30), so the spike (Tasks 1 and 2) may run now. It needs only: no import running, and no S2 check running.
- The later live steps (Tasks 9 to 11) run only after #174 merges, because they use the code that rebases onto main.
- This story reuses their files: `lab/playbooks/files/pilot_images.py`, `lab/playbooks/files/pilot_repos.py`, `lab/playbooks/tasks/pilot_bundle.yml`, the fixture `resolved-bundle-3.yaml`, the `podman_pilots` group and S2's `pilot_podman_checks.yml`. **The code tasks (4 to 8) rebase onto main after both merge.** Task 3 does the rebase and stops if either is missing.
- The spike (Task 2) comes before any code, because a NO-GO changes the design.

## Global constraints

- **Lab timing.** No changes on vet-git01 or vet-store01 during :47 to :58 or :17 to :30 UTC, or 01:40 to 02:35 UTC. Never run during an import on tgta-import01. tgta-pilot02 itself is not a protected host. The live tasks still start at :00 to :14 or :31 to :46 and avoid the windows, because each pull loads tgta-import01's Nexus.
- **No secrets.** Never print or commit a secret. The CA and the sshd hardening are copied on the host, so no certificate or sshd text enters the repo. The checks use no login.
- **No typed digests.** Never type a digest in the files this story adds: `pilot_bootc.yml`, `pilot_bootc_checks.yml`, `tasks/bootc_*.yml`, `group_vars/bootc_pilots.yml` and `host_vars/tgta-pilot02.yml`. It comes from `resolved.yaml` or the store. Unit tests of the helpers may use fixture digests. Other playbooks are out of scope: `acquire_ocp_checks.yml` pins one on purpose.
- **No retagging on the target,** and no `skopeo copy` into the store.
- **Reboots only when a step says so.** Ruling: timer stays masked — an unplanned upgrade and reboot of a pilot would break later proofs. It stays masked for the whole proof, and after it.
- **The firewall is conditional.** The owner's 2026-11-27 exemption stands. A vendor image without firewalld is not a NO-GO. The spike found nftables present and firewalld absent, so `enclave_firewall_exempt: true` is set for the pilot. Every firewall check reads the host (`rpm -q firewalld nftables`, or the staged commit's files through `ostree ls`), never a typed value. Absent means the check records "no firewalld on the pilot (owner exemption, 2026-11-27)" and passes. NO-GO stays for python3, sudo or openssh-server missing.
- **A firewall may vanish at the switch only (B1).** The `switch` step allows the loss when `enclave_firewall_exempt` is true. It prints "firewall not carried to the vendor image (owner exemption, 2026-11-27)" and passes. The `upgrade` step never allows it, so a firewall that is there and then vanishes fails the step.
- **`sc-enclave-nft.service` may still load (N2).** The unit is kept in `/etc`, and the vendor image has nftables. So the docs must not say "no host firewall" if the unit is active on the vendor image. The checks record its state.
- **Staged files are read from the commit (F2).** The staged deployment's folder may not exist before the reboot, because ostree finishes the checkout at shutdown. File checks use `ostree ls --repo=/sysroot/ostree/repo <status.staged.ostree.checksum> <path>`, never `stat` under a deploy folder.
- **One status helper in Ansible (F4).** Every read of `bootc status` plus `bootc_status.py check` goes through `tasks/bootc_expect.yml`. The five local files are one list, `bootc_pilot_local_files`. Nothing types them again.
- **The console is the way back.** Before the first switch, confirm the Hyper-V console login works for `labadmin`.
- Python helpers run with `python3 -I` on the control node (the PXE VM, Python 3.12, PyYAML). Standard library plus `yaml` only. Errors go to stderr and exit 1. Usage errors exit 2.
- Tests are `unittest`. Helper and play tests are in `lab/playbooks/files/tests/`, and run through `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/run-tests.sh helpers` (Task 3). The inventory and host-check tests are in `lab/tests/`. CI runs them, so the runner gets a `lab` mode (Task 6 step 1), run at Task 6 step 4 and Task 13 step 1. Windows Python has no PyYAML, so don't run them on Windows.
- Playbook style follows `lab/playbooks/pilot_dnf_checks.yml` and S2's `pilot_podman_checks.yml`: a header comment with the run commands, `check_mode: false` and `changed_when: false` on reads, and asserts whose `fail_msg` names what failed.
- Comments say why, not what. Sentences are 30 words or fewer. No first person, and no names of people (say "the owner"). Follow the standing style rules in the owner's instructions.
- Commits: a Conventional Commit naming `(#175)`, message by `git commit -F <file>`, ending with a blank line and `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` for a Sonnet implementer.

## Review Focus

1. **`bootc status` with an empty slot.** A `null` rollback or staged slot is "empty", not an error. Task 5, `test_null_slots_are_none`.
2. **Two images that sort wrongly.** Versions such as `10.3-20261117` must compare by their numbers, and a tie must fail. Task 4, `test_pair_sorts_by_numbers_not_text` and `test_equal_versions_fail`.
3. **More than two images in one catalog.** The pair is the oldest and newest only. Task 4, `test_middle_image_is_ignored`.
4. **A digest typed into a playbook.** Task 7, `test_no_digest_in_playbooks_or_vars`.
5. **`post` run before the switch.** It would do nothing useful and look like success. Task 7, `test_post_asserts_vendor_image_first`.

## File structure

- `lab/playbooks/files/pilot_images.py` (modify): `bootc-pair`, and shared helpers factored out of `image_ref`. Tests: `test_pilot_images.py` (modify).
- `lab/playbooks/files/bootc_status.py` (new), `tests/test_bootc_status.py` (new), `tests/fixtures/bootc-status-*.json` (new).
- `lab/inventory/hosts.yml` (modify), `group_vars/bootc_pilots.yml` (new; holds `bootc_pilot_local_files`, and does not hold `target_store_url` or `pilot_raw_repo`), `host_vars/tgta-pilot02.yml` (new).
- `lab/playbooks/tasks/host_checks.yml` (modify).
- `lab/playbooks/tasks/bootc_pair.yml` (new), `tasks/bootc_expect.yml` (new), `tasks/bootc_firewall_fact.yml` (new), `tasks/bootc_staged_checks.yml` (new), `pilot_bootc.yml` (new), `pilot_bootc_checks.yml` (new). Tests: `tests/test_bootc_play.py` (new).
- `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/run-tests.sh` (git-excluded): a `lab` mode, added in Task 6.
- Docs: `docs/as-built/09-pilots-and-gate-1.md`, `docs/runbooks/upgrade-an-image-mode-host.md` (new), `lab/README.md`, `cross-enclave-architecture.md`.

---

## Task 1 (controller): the spike gate (done; step 2 moved to Task 9's gates)

The spike needs only the pilot and the store. S2's live proof is done, so it may run before #174 merges.

- [ ] **Step 1:** Check that no import is running on tgta-import01, and that no S2 check is running. On the PXE VM, `podman ps` shows no tools container. Check that the clock is in an allowed window (Global constraints).
- [ ] **Step 2:** In Hyper-V, log in at tgta-pilot02's console as `labadmin`. If it fails, stop and report.
- [ ] **Step 3:** Copy the lab to the PXE VM (`lab/README.md`, "Copy this repo's lab to the VM"), into `~/p1-f8-s3-lab` so another story's copy is not touched. `lab/vendor` is git-ignored: copy it from the primary checkout first. The main-based lab is enough for the spike's ad hoc `ansible` call.
- [ ] **Step 4:** Confirm the store carries the pair. The newest imported bundle's `resolved.yaml` (read it with `curl` from the PXE VM, from `raw-hosted` at `bundles/<bundle>/resolved.yaml`) lists `almalinux-bootc-10.3` with two images, refs `10.3-20261117` and `10.3-20261121`.

If anything differs from the spec, stop and report.

## Task 2 (controller): the spike (done: GO, 2026-11-30)

The spike decides GO or NO-GO. It writes only podman's image store on the pilot, which it cleans. It changes the tracked ref twice, and puts it back. Run it in an allowed window.

**Files:** `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/spike.sh` (git-excluded).

- [ ] **Step 1:** Write `spike.sh` from the spec's section "The spike". It runs steps 1 and 2 as written there, with `set -u`. It prints every command's output. An `EXIT` trap runs `podman rmi` of the image and the retarget back to `10.77.0.10:5000/bootc/server:stable`, so a failure can't leave the pilot on the wrong ref. Add `bootc status --format=json` captured to a file before and after.
- [ ] **Step 2:** Copy it to `~/p1-f8-s3-lab/spike.sh` on the PXE VM. From `~/p1-f8-s3-lab`, run `bash lab/run-tools.sh ansible tgta-pilot02 -b -m ansible.builtin.script -a /work/spike.sh`. Save the output.
- [ ] **Step 3:** Judge each GO line in the spec, and fill the "Record, without blocking" list. That list includes whether `firewalld` and `nftables` are present. Check that the two digests the store reported appear in the newest bundle's `resolved.yaml`.
- [ ] **Step 4:** Verify the pilot is unchanged: `bootc status` shows booted `8c6c8802…`, tracked ref `10.77.0.10:5000/bootc/server:stable`, nothing staged, and `podman images` is empty.
- [ ] **Step 5:** Save the real `bootc status --format=json` output as the first fixture for Task 5. Remove anything secret (none is expected).
- [ ] **Step 6:** Write the decision into the vault's implementation notes, under a P1-F8-S3 section: GO or NO-GO, the record list, and the date. The vault note is `architecture-software-supply-chain/implementation-notes.md`.
- [ ] **Step 7:** On NO-GO (python3, sudo or openssh-server missing, the retarget refused, or `--check` not reporting the newer digest), stop. Report to the owner with the spec's NO-GO text for that line. A missing firewalld or nftables is not a NO-GO. A NO-GO for variant A2 needs a plan amendment. The code tasks below don't start.

On GO, give each later implementer these values from the record: the exact paths for `bootc_pilot_required_files` and `bootc_pilot_firewall_files`, whether the firewall is present, the exact `bootc upgrade --check` text, and the fixture.

## Task 3 (controller): the code gate and the test runner (done: #168 and #174 closed, rebased on `0df8ba0`, `helpers` run 216 OK)

- [ ] **Step 1:** `gh issue view 168 --json state` and the same for 174. Both must be `CLOSED` (merged). If not, stop. The code tasks wait.
- [ ] **Step 2:** In the worktree, `git fetch && git rebase origin/main`. Then confirm these exist: `lab/playbooks/files/pilot_images.py` with `image-ref` and `absent-ref`, `lab/playbooks/tasks/pilot_bundle.yml`, `lab/playbooks/files/tests/fixtures/resolved-bundle-3.yaml`, `lab/playbooks/pilot_podman_checks.yml`, group `podman_pilots` in `lab/inventory/hosts.yml`, and `docs/as-built/09-pilots-and-gate-1.md`.
- [ ] **Step 3:** Copy S2's `.superpowers/sdd/2026-11-30-p1-f8-s2-podman-pilot/run-tests.sh` (in the sibling worktree, or from the vault if it is gone) to `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/run-tests.sh`. Change `WT` to this worktree and the folder prefix to `p1-f8-s3-test`. Keep the `helpers` mode.
- [ ] **Step 4:** `bash <runner> helpers`. Expected: PASS, with S1's and S2's tests included.

## Task 4: `bootc-pair` in `pilot_images.py`

**Files:**
- Modify: `lab/playbooks/files/pilot_images.py`, `lab/playbooks/files/tests/test_pilot_images.py`

**Interfaces:**
- Consumes: S2's `_entries(text)`, `_images(entry)`, `DIGEST`, `image_ref`, and the `main()` argparse layout. The test file has `run(argv, stdin_text)` and `fixture_text()`.
- Produces: `bootc_pair(entries: list[dict], catalog: str, platform: str) -> dict`. It returns `{"catalog": str, "older": {"ref", "version", "digest"}, "newer": {"ref", "version", "digest"}}`.
- CLI: `pilot_images.py bootc-pair --catalog NAME --platform PLATFORM`, `resolved.yaml` on stdin, one JSON line on stdout.

**Share code with `image_ref` (F4).** Do not copy its checks. First factor two small helpers out of `image_ref`, keeping every message word for word, because S2's tests pin the messages:
- `_platform_images(entries, catalog, platform) -> list[dict]`: the catalog lookup, the "no images" check and the platform filter. It raises the same three errors `image_ref` raises today (catalog missing, no images, no image for the platform). It does not check how many images match.
- `_check_digest(catalog, image) -> str`: the `DIGEST.fullmatch` check. It returns the digest, or raises the same error text.
- `image_ref` keeps its own "more than one image for platform" check, and calls both helpers. `bootc_pair` calls both helpers too.

Rules for `bootc_pair`:
- Take `_platform_images`. Sort by `version`. The sort key is the tuple of integers from the digit runs in the version string. The first image is `older`, the last is `newer`.
- Fail, with a message that names the catalog, on any of these. Fewer than two images are on the platform. An image has no `version`. **A version has no digit run (N6).** Two images have equal sort keys. The two chosen digests are equal. Either chosen digest fails `_check_digest`. The catalog-missing and no-images errors come from `_platform_images`.

**`main()` (N6):** the command branch ends in `if image-ref ... else absent-ref`. Restructure it to `if image-ref`, `elif bootc-pair`, `else absent-ref`, so a third command can't fall into `absent-ref`.

- [ ] **Step 1: Failing tests** in `test_pilot_images.py`:
  - `test_pair_from_bundle_3`: on the real fixture, catalog `almalinux-bootc-10.3`, platform `linux/amd64`. `older.ref == "10.3-20261117"` and `newer.ref == "10.3-20261121"`. The digests start with `sha256:32d6ada8` and `sha256:1dcb742a`.
  - `test_pair_sorts_by_numbers_not_text`: versions `10.9` and `10.10` give older `10.9`.
  - `test_middle_image_is_ignored`: three images give the first and last.
  - `test_equal_versions_fail`, `test_equal_digests_fail`, `test_single_image_fails`, `test_missing_version_fails`, `test_version_without_digits_fails`, `test_bad_digest_fails`, `test_missing_catalog_fails`: each raises `ValueError` whose text contains the catalog name.
  - `test_cli_bootc_pair_prints_json` and `test_cli_bootc_pair_failure_exits_1_with_stderr`, using the file's `run(argv, stdin_text)`.
  - Extend the existing `test_malformed_input_is_one_line_not_a_traceback`: its command loop gains `bootc-pair` (with `--catalog` and `--platform`), so bad YAML gives one stderr line and exit 1.
  - The existing `image-ref` and `absent-ref` tests stay unchanged and must still pass. They prove the refactor kept the messages.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: the new tests FAIL.
- [ ] **Step 3:** Factor the two helpers, implement `bootc_pair` and the `bootc-pair` subparser, restructure `main()`. Update the module docstring's command list.
- [ ] **Step 4:** `bash <runner> helpers`. Expected: PASS, old and new.
- [ ] **Step 5: Commit** `feat(lab): pick the older and newer bootc image from the resolved list (#175)`.

## Task 5: `bootc_status.py`

**Files:**
- Create: `lab/playbooks/files/bootc_status.py`, `lab/playbooks/files/tests/test_bootc_status.py`
- Create: fixtures `lab/playbooks/files/tests/fixtures/bootc-status-today.json`, `bootc-status-staged.json`, `bootc-status-upgraded.json`

`bootc-status-today.json` is a copy of the spike's real capture, `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/spike-status/status-before.json` (git-excluded, so copy it with `cp`). Its keys are `spec.image.image`, `status.booted.image.image.image`, `status.booted.image.imageDigest`, `status.booted.ostree.{checksum,deploySerial,stateroot}`, and `status.staged: null`. Its `rollback` is not null: it holds `42c51a5c…` and a `cachedUpdate`. The other captures in that folder (`status-after.json`, `status-switched.json`, `status-retargeted.json`) are real too and may help.

The staged and upgraded fixtures are built by hand from the same shape: copy the real capture, then set `status.staged` or `status.rollback` as bootc fills them (`image.image.image`, `image.imageDigest`, `ostree.checksum`, `ostree.deploySerial`, `ostree.stateroot`). The live tasks replace them with real captures if the shape differs.

**Interfaces:**
- Produces: `summary(status: dict) -> dict` with keys `spec_image`, `booted_image`, `booted_digest`, `rollback_image`, `rollback_digest`, `staged_image`, `staged_digest`, `staged_checksum`. Each is `None` when the slot is `null` or absent.
- Reads: `status.spec.image.image`; for each slot `status.<slot>.image.image.image` and `status.<slot>.image.imageDigest`. `staged_checksum` is `status.staged.ostree.checksum`.
- **No `staged-dir` and no `staged_dir` (F2).** The staged deployment's folder may not exist before the reboot, so no check may `stat` under it. The file checks read the commit with `ostree ls --repo=/sysroot/ostree/repo <staged_checksum> <path>` (Task 7). The folder form is dropped. Bring it back only if the controller proves the folder exists at Task 9.
- Produces: `expect(status: dict, *, spec=None, booted=None, rollback=None, staged=None) -> list[str]`. One line per mismatch. A value of `None` is not checked. For `rollback` and `staged`, the string `"none"` means the slot must be empty. The `check` flags are exact matches. A prefix test, such as "booted image starts with the vendor registry", is not possible here. The `post` step does it in Ansible over `summary` (Task 7, N11).
- CLI, JSON on stdin: `bootc_status.py summary` prints the summary as JSON. `bootc_status.py staged-checksum` prints the staged commit's checksum, exit 1 when nothing is staged. `bootc_status.py check [--spec I] [--booted D] [--rollback D|none] [--staged D|none]` prints each mismatch and exits 1.

- [ ] **Step 1: Failing tests:**
  - `test_summary_today`: booted image `10.77.0.10:5000/bootc/server:stable`, digest starts `sha256:8c6c8802`, staged `None`.
  - `test_null_slots_are_none`: `rollback: null` and `staged: null` give `None`, no error.
  - `test_summary_reads_staged_checksum`: the staged fixture gives its `status.staged.ostree.checksum`. `summary` has no `staged_dir` key.
  - `test_expect_names_each_mismatch`: a wrong booted digest and a wrong spec give two lines.
  - `test_expect_none_means_empty`: `staged="none"` passes on today's fixture and fails on the staged one.
  - `test_cli_exit_codes`: `check` exits 0 on a match and 1 on a mismatch. `staged-checksum` exits 1 with nothing staged and prints the checksum on the staged fixture.
  - `test_malformed_json_fails_cleanly`: one stderr line, exit 1, no traceback.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3:** Implement. Standard library only.
- [ ] **Step 4:** `bash <runner> helpers`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): read bootc status for the pilot checks (#175)`.

## Task 6: inventory, host variable, host check and the `lab` test mode

**Files:**
- Modify: `lab/inventory/hosts.yml`, `lab/playbooks/tasks/host_checks.yml`
- Modify (git-excluded): `.superpowers/sdd/2026-11-30-p1-f8-s3-bootc-upgrade/run-tests.sh`
- Create: `lab/inventory/group_vars/bootc_pilots.yml`, `lab/inventory/host_vars/tgta-pilot02.yml`
- Create: `lab/playbooks/files/tests/test_bootc_play.py` (the first tests; Task 7 adds more)

`lab/tests/test_lab_hosts.py` and `test_enclaves.py` read `hosts.yml`, `host_checks.yml` and `host_vars`. CI runs them (`python -m unittest discover -s lab/tests`, `.github/workflows/catalog.yml`). The `helpers` mode does not, so this task adds the `lab` mode (F7).

**Interfaces:**
- `run-tests.sh` `lab` mode: it copies `lab/` (without `lab/vendor` and `lab/.lab-secrets`) and `catalog` to the PXE VM, then runs `python3 -m unittest discover -s lab/tests` from the copy's root, in the same acquire-tools image, with `--network none`. The mode `all` runs `helpers` and `lab`. If a test needs another folder, add it to the copy and say so in the commit. Update the usage comment at the top of the script.
- `hosts.yml`: a group `bootc_pilots` with host `tgta-pilot02`, beside S2's `podman_pilots`, with a comment: image-mode pilots that switch to the vendor image and upgrade from target A's registry (P1-F8-S3). Keep `podman_pilots`. The host stays in both groups.
- `group_vars/bootc_pilots.yml`, one comment line each on why. It does **not** define `target_store_url` or `pilot_raw_repo` (F8). The host is always in `podman_pilots`, and that group's file defines both. Say so in a comment.
  - `bootc_pilot_catalog: almalinux-bootc-10.3`, `bootc_pilot_platform: linux/amd64`.
  - `bootc_pilot_registry: "{{ hostvars[groups['target_stores'][0]].import_registry }}"`.
  - `bootc_pilot_follow_ref: "{{ bootc_pilot_registry }}/{{ bootc_pilot_catalog }}:stable"`.
  - `bootc_pilot_ca_source: /usr/share/pki/ca-trust-source/anchors/internal-registry-ca.crt`. The CA's place in the lab image.
  - `bootc_pilot_hardening_source: /etc/ssh/sshd_config.d/40-bootc-hardening.conf`.
  - `bootc_pilot_ntp: "{{ lab_pxe_ip }}"`.
  - `bootc_pilot_local_files` (F4): the five paths prep writes and every later check reads. They are `/etc/containers/certs.d/{{ bootc_pilot_registry }}/ca.crt`, `/etc/pki/ca-trust/source/anchors/lab-ca.crt`, `/etc/ssh/sshd_config.d/41-pilot-local.conf`, `/etc/chrony.conf` and `/etc/systemd/system/bootc-fetch-apply-updates.timer` (the mask link). Prep, the staged checks, the `config-diff` assert and the checks playbook all loop over this list. None of them types a path again.
  - `bootc_pilot_required_files`: `/usr/bin/python3`, `/usr/bin/sudo`, `/usr/sbin/sshd`. They must exist in every vendor commit. They are read with `ostree ls`, which does not follow a symlink in the middle of a path. `/usr/bin/python3` is itself a symlink to `python3.12`, which is fine at the end of a path. `/usr/sbin` is a real folder on the lab image today (no sbin merge), and `/usr/bin/sshd` does not exist. Read on 2026-11-30 at 14:30 UTC.
  - `bootc_pilot_firewall_files`: `/usr/sbin/nft`, `/usr/sbin/firewalld`, `/usr/bin/firewall-cmd`. They were read from the lab image, because the vendor image has no firewalld. They are checked only when a firewall is present (see Task 7).
  - `bootc_pilot_no_pull_pattern`: a regex for pull lines in the bootc journal. The starting value is provisional: `Fetching|Pulling|Fetched`. Task 10 step 2 replaces it with a pattern proved on the real journal lines (F6b).
  - `bootc_pilot_pull_control: true`: whether the `upgrade` step proves its own pattern. See Task 7 step 5.
- `host_vars/tgta-pilot02.yml`: `host_expected_image: "{{ bootc_pilot_follow_ref }}"`, with a comment that the value holds only after step 4. Also `enclave_firewall_exempt: true`, with a comment citing the owner's 2026-11-27 exemption and the spike (nftables present, firewalld absent). The flag takes effect for the enclave playbooks only once the pilot has no zones (after Task 9's switch). Until then they still check the pilot's zones. That is harmless (N2).
- `host_checks.yml`: the assert becomes `__image == (host_expected_image | default(lab_registry ~ '/bootc/server:stable'))`. The task keeps `lab_host_mode` in its `when`. Update the task name and header comment.

- [ ] **Step 1: The runner.** Add the `lab` mode to `run-tests.sh` as above. Run `bash <runner> lab` on the unedited tree. Expected: PASS. That is the baseline.
- [ ] **Step 2: Failing tests** in `test_bootc_play.py` (load YAML from the repo, relative to the test file):
  - `test_bootc_pilots_group_holds_pilot02`, and `test_pilot02_is_still_in_podman_pilots`.
  - `test_store_vars_are_not_copied`: `bootc_pilots.yml` defines neither `target_store_url` nor `pilot_raw_repo`, and `podman_pilots.yml` defines both. Replaces the old "stay equal" test.
  - `test_local_files_lists_the_five_paths`: `bootc_pilot_local_files` has exactly five entries, and they end with `ca.crt`, `lab-ca.crt`, `41-pilot-local.conf`, `chrony.conf` and `bootc-fetch-apply-updates.timer`.
  - `test_file_lists_use_real_paths`: required files are `/usr/bin/python3`, `/usr/bin/sudo`, `/usr/sbin/sshd`. Firewall files are `/usr/sbin/nft`, `/usr/sbin/firewalld`, `/usr/bin/firewall-cmd`.
  - `test_only_pilot02_sets_expected_image`: scan every file in `lab/inventory/host_vars` and `group_vars`. Only `tgta-pilot02.yml` defines `host_expected_image`.
  - `test_pilot02_is_firewall_exempt`: `host_vars/tgta-pilot02.yml` sets `enclave_firewall_exempt` to true.
  - `test_host_check_reads_expected_image`: `host_checks.yml`'s assert text contains `host_expected_image | default(lab_registry ~ '/bootc/server:stable')`.
- [ ] **Step 3:** `bash <runner> helpers`. Expected: the new tests FAIL.
- [ ] **Step 4:** Make the edits above. Run `bash <runner> helpers` and `bash <runner> lab`. Expected: both PASS. `lab` proves `test_lab_hosts.py` and `test_enclaves.py` still hold with the new group.
- [ ] **Step 5: Commit** `feat(lab): name the bootc pilot group and its expected image (#175)`. The runner is git-excluded, so it is not in the commit.

## Task 7: the change playbook

**Files:**
- Create: `lab/playbooks/tasks/bootc_pair.yml`, `lab/playbooks/tasks/bootc_expect.yml`, `lab/playbooks/tasks/bootc_firewall_fact.yml`, `lab/playbooks/tasks/bootc_staged_checks.yml`, `lab/playbooks/pilot_bootc.yml`
- Modify: `lab/playbooks/files/tests/test_bootc_play.py`

**Before the brief (controller, read-only):** on the pilot, run `ostree ls --repo=/sysroot/ostree/repo <booted checksum> /usr/bin/python3` and the same for the other five paths in `bootc_pilot_required_files` and `bootc_pilot_firewall_files`. Paste the output into this brief. The paths were read on 2026-11-30 at 14:30 UTC. This proves the `ostree ls` form before it is written into a play.

**Interfaces:**
- `tasks/bootc_pair.yml`, read-only, every task `check_mode: false` and tagged `always`: import S2's `pilot_bundle.yml` (sets `__store`, `__bundle`). The `import_tasks` line carries `check_mode: false` and the tag, as S2 does, and the path is `pilot_bundle.yml`. On the pilot, fetch `{{ target_store_url }}/repository/{{ pilot_raw_repo }}/bundles/{{ __bundle }}/resolved.yaml` with `uri`, `return_content`, `validate_certs: true`, no login. Both variables come from `podman_pilots.yml`. Pass `ca_path: /etc/containers/certs.d/<registry>/ca.crt` only when that file exists (a `stat` first, then `default(omit)`). The vendor image has no system trust for the lab CA until the `post` step, and the `switched` check and `post` itself still need the bundle. On localhost run `pilot_images.py bootc-pair` with the content on stdin. Set `__older` and `__newer` (each `{ref, version, digest}`). The play and the checks share it.
- `tasks/bootc_expect.yml` (F4), read-only. Inputs, all optional: `__x_spec`, `__x_booted`, `__x_rollback`, `__x_staged`. It reads `bootc status --format=json` on the pilot (`check_mode: false`, `changed_when: false`, once, here). Then on localhost (`delegate_to: localhost`, `become: false`, `check_mode: false`, `changed_when: false`) it pipes the JSON to `bootc_status.py check`, with a flag only for each input that is set. It fails with the mismatch lines when the helper exits 1. It also pipes the JSON to `bootc_status.py summary` and sets `__summary` (parsed), for steps that need more than an exact match. The play and the checks import it. Nothing else runs `bootc status` or `bootc_status.py`.
- `tasks/bootc_firewall_fact.yml`, read-only, `check_mode: false`, `changed_when: false`: run `rpm -q firewalld nftables` on the running host with `failed_when: false`. Set `__booted_fw` to true when rc is 0. The staged checks and the `vendor` checks share it, so the answer comes from the host and is never typed.
- `tasks/bootc_staged_checks.yml` (F2, B1), run before a reboot. Input: `__fw_loss_allowed` (bool). Every read is `check_mode: false` and `changed_when: false`.
  - Read `bootc status --format=json`, pipe it to `bootc_status.py staged-checksum` on localhost, keep `__staged_checksum`.
  - For each path in `bootc_pilot_required_files`: `ostree ls --repo=/sysroot/ostree/repo {{ __staged_checksum }} {{ item }}`. Assert rc 0. There is no `stat` and no deploy folder.
  - Firewall: for each path in `bootc_pilot_firewall_files`, run the same `ostree ls` with `failed_when: false`. Set `__staged_fw` true when every one has rc 0. Import `bootc_firewall_fact.yml` for `__booted_fw`.
  - When `__booted_fw` is true and `__staged_fw` is false and `__fw_loss_allowed` is false: fail, because a firewall must not vanish in an upgrade.
  - When `__booted_fw` is true, `__staged_fw` is false and `__fw_loss_allowed` is true: print "firewall not carried to the vendor image (owner exemption, 2026-11-27)" and pass.
  - When both are false: print "no firewalld on the pilot (owner exemption, 2026-11-27)".
  - Assert that every path in `bootc_pilot_local_files` exists on the running host (`stat`, loop). Assert that `systemctl is-enabled bootc-fetch-apply-updates.timer` prints `masked`: that command exits 1 for a masked unit, so the task has `failed_when: false`, and the assert compares `stdout`.
- `pilot_bootc.yml`: one play, hosts `bootc_pilots`, `become: true`, `gather_facts: false`. The tags choose the step. The header comment lists each command and the order, and says each step reboots at most once.

Steps, each under its own tag. Each step first imports `bootc_expect.yml` with its precondition inputs, so a step run out of order fails with a clear message.

1. **`prep`** (no reboot):
   - Precondition: `__x_spec` is `{{ lab_registry }}/bootc/server:stable`.
   - Create `/etc/containers/certs.d/{{ bootc_pilot_registry }}/` and copy `bootc_pilot_ca_source` to `ca.crt` there, with `remote_src: true`, mode `0644`. Copy it also to `/etc/pki/ca-trust/source/anchors/lab-ca.crt`. Do not run `update-ca-trust` here.
   - Copy `bootc_pilot_hardening_source` to `/etc/ssh/sshd_config.d/41-pilot-local.conf` with `remote_src: true`, then `sshd -t` (`changed_when: false`).
   - Write `/etc/chrony.conf` with a comment line saying why the file is local, and `server {{ bootc_pilot_ntp }} iburst`. Restart `chronyd` only when the file changes.
   - Mask `bootc-fetch-apply-updates.timer` (`systemd`, `masked: true`).
   - Assert `ostree admin config-diff` lists each path in `bootc_pilot_local_files`. The command prints paths without the leading `/etc/`, so compare with that prefix stripped. This assert has `when: not ansible_check_mode`.
   - There is no `skopeo` check here. The proof that `certs.d` alone is enough moved to the `switched` check (N3), because on the lab image system trust would also satisfy it.
   - Every task must be idempotent. Task 9 runs `prep` twice and needs `changed=0` the second time.
2. **`switch`:** precondition: `__x_spec` is `{{ lab_registry }}/bootc/server:stable`. Run `bootc switch {{ bootc_pilot_registry }}/{{ bootc_pilot_catalog }}@{{ __older.digest }}`. Import `bootc_expect.yml` with `__x_staged: __older.digest`. Import `bootc_staged_checks.yml` with `__fw_loss_allowed: "{{ enclave_firewall_exempt | bool }}"` and `when: not ansible_check_mode`. The lab image has firewalld and nftables and the vendor image has no firewalld, so on this exempt host the loss is allowed here and only here (B1). Reboot with `ansible.builtin.reboot`, `reboot_timeout: 900`. Then import `bootc_expect.yml` with `__x_booted: __older.digest`.
3. **`post`:** the first tasks import `bootc_expect.yml` (no inputs, so it sets `__summary`), then an `assert` that `__summary.booted_image` starts with `{{ bootc_pilot_registry }}/{{ bootc_pilot_catalog }}`. Its `that` names `bootc_pilot_registry` and `bootc_pilot_catalog`. This is an Ansible prefix test, because `check` flags are exact (N11). Only then run `update-ca-trust`. It rewrites the bundle every time, so it has `changed_when: true` on purpose, with a comment, and `when: not ansible_check_mode`. Then fetch the bundle's `resolved.yaml` URL with `uri`, `validate_certs: true` and **no** `ca_path`. It must return 200. That proves system trust, which `update-ca-trust` just rebuilt.
4. **`retarget`:** precondition: `__x_booted` is `__older.digest`. Run `unshare -m sh -c "mount -o remount,rw /sysroot && bootc switch --mutate-in-place {{ bootc_pilot_follow_ref }}"`. The flag alone fails on a booted host, because `/sysroot` is read-only. The private namespace keeps the host's mount read-only. Import `bootc_expect.yml` with `__x_spec: bootc_pilot_follow_ref`, `__x_booted: __older.digest`, `__x_staged: none`. Run `bootc upgrade --check` (`check_mode: false`, `changed_when: false`). Assert its output contains `__newer.digest`. The assert is provisional (N8): Task 10 step 1 captures the real text, and a fix commit may tighten it.
5. **`upgrade`:**
   - Precondition: `__x_booted` is `__older.digest` and `__x_spec` is `bootc_pilot_follow_ref`.
   - Record the epoch: `date +%s` (`check_mode: false`, `changed_when: false`), kept as `__upgrade_t0` and printed with a `debug`. Never use `date -u` text, because `journalctl --since` reads local time unless told.
   - Run `bootc upgrade` inside a `block` with a `rescue` that fails with a hint to check the journal for an out-of-memory kill.
   - Positive control (F6b), only when `bootc_pilot_pull_control` is true: `journalctl --since @{{ __upgrade_t0 }} --no-pager -g '{{ bootc_pilot_no_pull_pattern }}'` must exit 0. That shows the same pattern the `rollback` step uses does match a real pull. A non-zero exit fails with "the pull pattern did not match a real pull". It runs before the reboot.
   - Import `bootc_expect.yml` with `__x_staged: __newer.digest`. Import `bootc_staged_checks.yml` with `__fw_loss_allowed: false` and `when: not ansible_check_mode`. Reboot.
   - After the reboot, import `bootc_expect.yml` with `__x_spec: bootc_pilot_follow_ref` (N5), `__x_booted: __newer.digest`, `__x_rollback: __older.digest`.
6. **`rollback`:**
   - Precondition: `__x_booted` is `__newer.digest`.
   - First, check the journal is persistent (F6b): `journalctl --list-boots --no-pager` (a read) must list more than one boot, so lines from before the reboot are not lost. Assert on `stdout_lines | length > 1`. On 2026-11-30 the pilot listed three boots.
   - Record `date +%s` as `__rollback_t0`. Run `bootc rollback`. Reboot. Import `bootc_expect.yml` with `__x_booted: __older.digest`, `__x_rollback: __newer.digest`.
   - Run `journalctl --since @{{ __rollback_t0 }} --no-pager -g '{{ bootc_pilot_no_pull_pattern }}'`. Exit code 1 (no match) is the pass. Exit 0 fails with the matching lines. Use `failed_when: rc != 1`.

Step 7 of the spec is step 5 run again. A last debug task, tag `always`, prints the bundle, both digests and `__summary` for the record.

Reads carry `check_mode: false`. Writes and `bootc` commands are skipped under `--check`, so each assert that needs their output has `when: not ansible_check_mode`.

**Reads rule (F6).** Every task that runs a read gets `check_mode: false`, and a `command` or `shell` read gets `changed_when: false` too. Reads are: `bootc status`, `bootc upgrade --check`, `ostree admin config-diff`, `ostree ls`, `skopeo inspect`, `rpm -q`, `journalctl`, `sshd -T`, `sshd -t`, `systemctl is-enabled`, `date`, and the `stat`, `uri` and `slurp` modules. `systemctl is-enabled` also has `failed_when: false`.

- [ ] **Step 1: Failing tests** in `test_bootc_play.py`. Put a helper in the file that loads a play or task file and walks every task, including those inside `block`, `rescue` and `always`.
  - `test_play_shape`: one play, hosts `bootc_pilots`, `become` true, `gather_facts` false.
  - `test_every_step_has_a_tag`: the top-level tasks and blocks carry exactly the tags `prep`, `switch`, `post`, `retarget`, `upgrade`, `rollback` (plus `always`).
  - `test_reads_run_under_check`: in `pilot_bootc.yml` and every `tasks/bootc_*.yml`, each task whose command or module is a read (the list above) has `check_mode: false`, and each `command` or `shell` read has `changed_when: false`. This replaces the old test that covered `bootc_pair.yml` only. The `import_tasks` of `pilot_bundle.yml` in `bootc_pair.yml` carries `check_mode: false` and a tag.
  - `test_systemctl_is_enabled_tolerates_masked`: every task running `systemctl is-enabled` has `failed_when: false`, and the assert that follows compares `stdout`.
  - `test_staged_checks_import_skips_under_check`: each `import_tasks` of `bootc_staged_checks.yml` has a `when` containing `not ansible_check_mode`.
  - `test_update_ca_trust_reports_change_on_purpose`: the `update-ca-trust` task has `changed_when: true`.
  - `test_no_digest_in_playbooks_or_vars` (B2): none of `pilot_bootc.yml`, `pilot_bootc_checks.yml` (once it exists), `tasks/bootc_*.yml`, `group_vars/bootc_pilots.yml` and `host_vars/tgta-pilot02.yml` matches `sha256:[0-9a-f]{16,}`. It does not scan other playbooks, because `acquire_ocp_checks.yml:47` pins a digest on purpose.
  - `test_post_asserts_vendor_image_first` (F9): find the `post` tasks. Find the index of the task that runs `update-ca-trust`, and the index of an `assert` whose `that` mentions both `bootc_pilot_registry` and `bootc_pilot_catalog`. Require both to exist and the assert index to be lower. A test of position alone is not enough.
  - `test_timer_is_masked_never_enabled`: the playbook has `masked: true`, and no `enabled: true` for the timer.
  - `test_rollback_pass_is_exit_1`: the rollback journal task sets `failed_when: rc != 1`, so rc 0 fails and rc 1 passes.
  - `test_no_pull_proof_uses_epoch_and_a_control`: the `upgrade` tag records `date +%s` and runs `journalctl --since @` with `-g` and the pull pattern, with a `when` on `bootc_pilot_pull_control`. The `rollback` tag also uses `--since @`. No task in the play uses `date -u`. The `rollback` tag runs `journalctl --list-boots` before `bootc rollback`.
  - `test_steps_use_the_expect_helper`: `pilot_bootc.yml` has no task that runs `bootc_status.py` or `bootc status` itself. Every status assert is an `import_tasks` of `bootc_expect.yml`. `bootc_expect.yml` runs `bootc status --format=json` once and `bootc_status.py check`.
  - `test_local_files_come_from_the_variable`: the play and the task files loop over `bootc_pilot_local_files`, and none of them contains the text `41-pilot-local.conf`, `lab-ca.crt` or `/etc/chrony.conf` outside the single prep tasks that write each file.
  - `test_staged_checks_read_the_commit`: `bootc_staged_checks.yml` runs `ostree ls --repo=/sysroot/ostree/repo` with `__staged_checksum`, loops over `bootc_pilot_required_files`, and has no `stat` of a deploy folder and no `staged-dir`. `bootc_pilot_firewall_files` is used only in tasks that read the files or are conditional on `__booted_fw` or `__staged_fw`.
  - `test_switch_allows_firewall_loss_upgrade_does_not` (B1, F9): the `switch` tag imports `bootc_staged_checks.yml` with `__fw_loss_allowed` containing `enclave_firewall_exempt`. The `upgrade` tag imports it with `__fw_loss_allowed: false`. The staged checks have a `fail` task conditional on `__fw_loss_allowed`, and both exemption messages exist. This replaces the old comment-text test.
  - `test_firewall_fact_comes_from_the_host`: `bootc_firewall_fact.yml` runs `rpm -q`, and no inventory file defines `__booted_fw` or a firewall-present variable.
  - `test_retarget_uses_unshare`: the `retarget` command contains `unshare -m` and `remount,rw /sysroot` before `bootc switch --mutate-in-place`.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3:** Write the playbook and task files as above.
- [ ] **Step 4:** `bash <runner> helpers`. Expected: PASS.
- [ ] **Step 5:** On the PXE VM, in a refreshed copy of the lab (Task 1 step 3, redone after the rebase), run `bash lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/pilot_bootc.yml` on the whole play. Expected: no error. Then `... pilot_bootc.yml --limit tgta-pilot02 --check --tags prep` and no other tag set. Expected: no failed task, and the bundle and both digests printed. Do not run `--check` on the whole play: its later steps assert state the pilot does not have yet. Don't run it in a protected window.
- [ ] **Step 6: Commit** `feat(lab): switch, upgrade and roll back the bootc pilot (#175)`.

## Task 8: the checks playbook

**Files:**
- Create: `lab/playbooks/pilot_bootc_checks.yml`
- Modify: `lab/playbooks/files/tests/test_bootc_play.py`

**Interfaces:**
- One play, hosts `bootc_pilots`, `become: true`, `gather_facts: false`. Read-only. It imports `tasks/bootc_pair.yml`, `tasks/bootc_expect.yml` and `tasks/bootc_firewall_fact.yml` (all from Task 7). Reads are `check_mode: false` and `changed_when: false`. It never runs `bootc status` or `bootc_status.py` itself.
- Tags:
  - `prep`: every path in `bootc_pilot_local_files` exists (loop), `ostree admin config-diff` lists each one, and the timer is masked (`systemctl is-enabled` with `failed_when: false`, compare `stdout`). No `skopeo` here (N3). On the lab image, system trust would pass it too.
  - `switched`: `bootc_expect.yml` with `__x_booted: <older>`. Also `skopeo inspect --no-creds docker://{{ bootc_pilot_follow_ref }}` must succeed (N3). On the vendor image before `post`, only `certs.d` can make it pass, so this proves the prep CA works.
  - `vendor`: `uri` to the `resolved.yaml` URL with `validate_certs` and no `ca_path`, timer masked, `sshd -T` contains `passwordauthentication no`, `sshd` and `chronyd` active. Firewall checks run when `bootc_firewall_fact.yml` finds firewalld and nftables: `firewall-cmd --get-active-zones` lists a zone starting `sc-`, and `sc-enclave-nft.service` is active. When it doesn't, the play prints "no firewalld on the pilot (owner exemption, 2026-11-27)" and passes. In both cases it also records `systemctl is-active sc-enclave-nft.service` (`failed_when: false`) in a debug line (N2). The unit lives in `/etc` and the vendor image has nftables, so it may still load the `sc_enclave` table. The docs must say what this shows.
  - `retargeted`: `__x_spec: <follow ref>`, `__x_booted: <older>`, `__x_staged: none`.
  - `upgraded`: `__x_spec: <follow ref>`, `__x_booted: <newer>`, `__x_rollback: <older>`.
  - `rolledback`: `__x_booted: <older>`, `__x_rollback: <newer>`.
- Each status tag also compares the expected digest with `skopeo inspect --no-creds --format {% raw %}{{.Digest}}{% endraw %}` of the matching store tag (`:stable` for the newer digest, the ref tag for the older). The status JSON goes to localhost through `bootc_expect.yml`, as S2 does for `pilot_images.py`. No file is copied to the pilot.
- The play ends with a debug of `__summary`, as the record for the vault.
- At the end state the booted digest is the newer one, so run only `prep,vendor,upgraded` there (Task 11). The `switched`, `retargeted` and `rolledback` tags assert the older digest and fail by design at that point. Never run this playbook untagged after the last upgrade.

- [ ] **Step 1: Failing tests:**
  - `test_checks_play_shape`: hosts and become.
  - `test_checks_has_every_tag`: the six tags above.
  - `test_checks_write_nothing`: no task uses `copy`, `template`, `lineinfile` or `systemd` with `state`. No `command` task runs `bootc switch`, `bootc upgrade` (except `--check`) or `bootc rollback`.
  - `test_checks_reads_run_under_check`: the same reads rule as Task 7's `test_reads_run_under_check`, applied to this file. Reuse the helper.
  - `test_checks_use_the_expect_helper`: no direct `bootc status` or `bootc_status.py` in this file. The status tags import `bootc_expect.yml`.
  - `test_checks_loop_over_local_files`: the `prep` tag loops over `bootc_pilot_local_files` and types none of the five paths.
  - `test_skopeo_certs_proof_is_in_switched`: the `skopeo inspect --no-creds` of `bootc_pilot_follow_ref` is under the `switched` tag, and no task under `prep` runs `skopeo inspect` (N3).
  - `test_checks_firewall_is_conditional`: every task that names `sc-` zones or asserts `sc-enclave-nft.service` active has a `when` on the firewall fact. The exemption message exists. The `vendor` tag has a task that records `systemctl is-active sc-enclave-nft.service` without a `when` on the fact.
  - `test_no_digest_in_checks`: covered by Task 7's `test_no_digest_in_playbooks_or_vars`, which now finds this file. Confirm it passes.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3:** Write the playbook.
- [ ] **Step 4:** `bash <runner> helpers`. Expected: PASS.
- [ ] **Step 5:** Syntax-check on the PXE VM, as in Task 7 step 5. Also syntax-check `isolated.yml`, `acquire.yml`, `pilot_dnf_checks.yml` and `pilot_podman_checks.yml`. Run `isolated.yml --check --limit tgta-import01` once to prove the `host_checks.yml` edit left other hosts alone. Expected: no failed task. Do not run `pilot_bootc_checks.yml` untagged.
- [ ] **Step 6: Commit** `feat(lab): check the bootc pilot step by step (#175)`.

## Task 9 (controller): LIVE. Prep, switch and post

**Gates:** Tasks 1 to 8 done; the spike was GO; the owner has given the go-ahead; the clock is allowed; no import is running. **The console login works (N10):** in Hyper-V, log in at tgta-pilot02's console as `labadmin`. This was Task 1 step 2, deferred because the spike never reboots. If the login fails, stop and report. Run from `~/p1-f8-s3-lab` on the PXE VM, after refreshing the copy.

- [ ] **Step 1:** `bash lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags prep`. Run the same command a second time. Expected: no failed task, and the second run ends with `changed=0` (F5). That is the idempotence proof, and it replaces the old `prep --check` after the switch. Then `pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep`. Expected: no failed task. The check output shows the five paths in `config-diff`.
- [ ] **Step 2:** `pilot_bootc.yml --limit tgta-pilot02 --tags switch`. Expected: no failed task. The staged checks read the staged commit with `ostree ls`. The firewall loss is allowed here, and the play prints "firewall not carried to the vendor image (owner exemption, 2026-11-27)". SSH returns within the reboot timeout. If SSH doesn't, use the console: pick the older GRUB entry, then `sudo bootc rollback`, then stop and report.
- [ ] **Step 3:** `pilot_bootc_checks.yml --tags switched`. It includes the `skopeo inspect --no-creds` proof that `certs.d` works before `post`. Then `enclave_checks.yml --limit tgta-pilot02`, which must agree with the spike's finding: it names the pilot as exempt. Then `pilot_bootc.yml --tags post`, and `pilot_bootc_checks.yml --tags vendor`. Expected: no failed task. Capture `sudo bootc status`, `sudo ostree admin config-diff`, and `systemctl is-active sc-enclave-nft.service` (N2). Record whether the unit still loads on the vendor image. If it does, the docs must not say "no host firewall".
- [ ] **Step 4:** Save the real `bootc status --format=json` as a fixture if its shape differs from Task 5's. If the vendor image moved a path, fix `bootc_pilot_required_files` or `bootc_pilot_firewall_files`. Fix `bootc_status.py`, the lists and their tests in a small commit `fix(lab): match the real bootc status shape (#175)`.

## Task 10 (controller): LIVE. Retarget and upgrade

- [ ] **Step 1:** `pilot_bootc.yml --tags retarget`, then `pilot_bootc_checks.yml --tags retargeted`. Expected: no failed task. `bootc upgrade --check` output names the newer digest. Capture the exact text, and tighten the `retarget` assert to it in a fix commit (N8).
- [ ] **Step 2:** Time the next steps. Run `pilot_bootc.yml --tags upgrade -e bootc_pilot_pull_control=false`. The control is off this first time, because the provisional pattern is not proved yet. Expected: no failed task. Right after the play, capture the real bootc journal lines for the pull: `journalctl --since @<epoch from the play> --no-pager` on the pilot. The play prints the epoch. Choose the pattern from those lines (F6b). Prove it with `journalctl --since @<epoch> --no-pager -g '<pattern>'`, which must exit 0. Put it in `bootc_pilot_no_pull_pattern` in a fix commit. Then `pilot_bootc_checks.yml --tags upgraded`. Expected: no failed task. Booted is the newer digest and rollback is the older one. Capture `sudo bootc status`, and the time the pull and the reboot took.
- [ ] **Step 3:** On the pilot, run `free -m` and `journalctl -k -g 'Out of memory'`. Record the result. On an out-of-memory kill, stop and report, with the option to raise the VM's run memory.
- [ ] **Step 4:** Run `isolated.yml --limit tgta-pilot02`, then `pilot_podman_checks.yml --limit tgta-pilot02`. Expected: no failed task. This proves the booted image is `:stable` and that S2's checks hold on the vendor image.

## Task 11 (controller): LIVE. Rollback, upgrade again and end state

- [ ] **Step 1:** `pilot_bootc.yml --tags rollback`, then `pilot_bootc_checks.yml --tags rolledback`. Expected: no failed task. The play proves the journal is persistent, and the journal task finds no pull since the epoch. Capture `sudo bootc status`.
- [ ] **Step 2:** `pilot_bootc.yml --tags upgrade` again, then `pilot_bootc_checks.yml --tags upgraded`. The target digest already sits in the rollback slot, and bootc's behavior then is unproven (N7). If bootc stages nothing or pulls nothing, the positive control fails: rerun with `-e bootc_pilot_pull_control=false` only if the staged digest is right, and record why. If bootc does nothing, stop and report: AC2 does not need step 7 (spec, step 7). Expected otherwise: no failed task. The pilot ends booted on the newer digest, tracking `:stable`.
- [ ] **Step 3:** At the end state, run `pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep,vendor,upgraded`. Expected: no failed task. Do not run `prep --check`: its precondition wants the lab image, and its copy sources are lab-image files. Do not run the checks untagged: `switched`, `retargeted` and `rolledback` assert the older digest. Idempotence of `prep` was proved in Task 9 step 1.
- [ ] **Step 4:** Screenshots (story AC4). Save the `bootc status` captures from after the switch, the upgrade, the rollback and the final upgrade, plus the spike output and each play's output, as text under the vault's `screenshots/P1-F8-S3/`. Add a section to the vault's `Screenshots.md`. Nothing in them is secret. Check that no secret appears.
- [ ] **Step 5:** Record in the vault's implementation notes: the times, the memory result, the exact `--check` text, the `sc-enclave-nft.service` state, the journal pattern and any deviations.

## Task 12: docs

**Files:** `docs/as-built/09-pilots-and-gate-1.md`, `docs/as-built/README.md`, `docs/runbooks/upgrade-an-image-mode-host.md` (new), `docs/runbooks/pull-an-approved-image.md`, `lab/README.md`, `cross-enclave-architecture.md`.

- [ ] **Step 1:** In the as-built page, add a P1-F8-S3 section. It holds:
  - the spike decision (AC1) with the record;
  - the spec's Mermaid picture and the deployment-slot table;
  - the live results from Tasks 9 to 11, which the controller pastes into the brief;
  - the choices: Option A, the `/etc` prep, the retarget, staying on the vendor image;
  - the limits: no image signatures, no registry block-list, no health check, the timer left masked;
  - the firewall wording: it follows what Task 9 recorded for `sc-enclave-nft.service`. If the unit loads on the vendor image, the page must not say "no host firewall" (N2).
  Fix what S3 makes stale (F10). In the S2 section, the line "Podman and skopeo ship in the bootc image, and the host already trusts the lab CA" (about line 153) stops being true after the switch. The pilot trusts the CA because prep and `post` add it. Update the "Where the code is" table (about line 235) with the new files. Update the page's intro and status lines. Add the S3 runbook to `docs/as-built/README.md`'s list. Run `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2:** Write the runbook for the owner, in plain words. It has these sections:
  - When to use it.
  - The commands `sudo bootc upgrade --check` and `sudo bootc upgrade`, then a reboot, and what `bootc status` should show.
  - The rollback: `sudo bootc rollback`, then a reboot.
  - The console fallback.
  - What a host needs in its own `/etc` before it changes image lineage: the trust anchor and the update policy.
  - How to opt in to unattended upgrades, by unmasking the timer.
  - The 10.4 note: a new minor release needs one `bootc switch`.
  In `docs/runbooks/pull-an-approved-image.md` (line 10), the sentence "On the lab's bootc pilot, both are in the image" is no longer true. Say that prep and `post` add the CA, and link the new runbook. Link the new runbook from the as-built page and from `lab/README.md`.
- [ ] **Step 3:** `lab/README.md`: a step after S2's with the run commands for `pilot_bootc.yml` and `pilot_bootc_checks.yml`. `cross-enclave-architecture.md`: an as-built note under "Platform-specific handling" for image-mode hosts.
- [ ] **Step 4: Commit** `docs: the bootc pilot upgraded from target A's registry (#175)`.

## Task 13 (controller): finish

- [ ] **Step 1:** Run the whole test suite once more: `bash <runner> helpers` and `bash <runner> lab`. Expected: both PASS. CI runs the `lab` tests too. Run a final whole-branch review on opus.
- [ ] **Step 2:** `git fetch`, then rebase onto `origin/main` if it moved. Run `python docs/superpowers/sync_to_vault.py` from this checkout. Check that the spec and plan appear in the vault's implementation-plans index.
- [ ] **Step 3:** Push the branch. Create the PR with `gh pr create --base main --title "feat(lab): upgrade the bootc pilot from target A's registry" --body-file <file>`. The body says `Closes #175`, lists the live proof, and ends with the attribution line from the session's instructions.
- [ ] **Step 4:** Merging needs the owner's OK. After the merge, run the vault sync again, move the Kanban card, and note whether the later "natural" proof (a newer AlmaLinux build arriving in a bundle) is still open.

## Self-review

- **Spec coverage:**
  - Decisions 1 to 5: Tasks 2, 6, 7 and 9.
  - The spike and GO list: Task 2.
  - The `/etc` table and prep: Tasks 7 and 9.
  - Step order and slot table: Tasks 7 and 9 to 11.
  - Checks and host check: Tasks 6 and 8.
  - Rollback: Task 11. Recovery: Tasks 9 and 12.
  - Timing: Global constraints. Limits: Task 12.
  - Acceptance 1 to 7: Tasks 2, 10, 11, 12 and 13.
- **Preflight rulings, by task:**
  - B1: Task 7 (`__fw_loss_allowed`, `switch` and `upgrade`), Task 9 step 2.
  - B2: Task 7 (`test_no_digest_in_playbooks_or_vars`) and Global constraints.
  - F2: Tasks 5 and 7 (`ostree ls` on the staged commit, no `staged-dir`).
  - F3: Task 6 (file lists, provisional pattern) and Task 10 step 1 (the `--check` text).
  - F4: Task 4 (shared helpers), Task 6 (`bootc_pilot_local_files`), Tasks 7 and 8 (`bootc_expect.yml`).
  - F5: Task 7 step 5, Task 9 step 1, Task 11 step 3, Task 8.
  - F6: Task 7 (reads rule and tests). F6b: Tasks 6, 7, 10 and 11.
  - F7: Task 6 step 1, Task 13 step 1. F8: Task 6. F9: Task 7 tests. F10: Task 12.
  - N2: Tasks 6, 8, 9 and 12. N3: Task 8. N5: Task 7 step 5. N6: Task 4. N8: Tasks 7 and 10. N10: Task 9. N11: Tasks 5 and 7.
- **Names** (identifiers, not prose): `bootc_pair`, `bootc-pair`; `summary`, `expect`, `staged-checksum`; `bootc_pilot_catalog`, `bootc_pilot_platform`, `bootc_pilot_registry`, `bootc_pilot_follow_ref`, `bootc_pilot_ca_source`, `bootc_pilot_hardening_source`, `bootc_pilot_ntp`, `bootc_pilot_local_files`, `bootc_pilot_required_files`, `bootc_pilot_firewall_files`, `bootc_pilot_no_pull_pattern`, `bootc_pilot_pull_control`, `host_expected_image`; task inputs `__x_spec`, `__x_booted`, `__x_rollback`, `__x_staged`, `__fw_loss_allowed`; group `bootc_pilots`; tags `prep`, `switch`, `post`, `retarget`, `upgrade`, `rollback`, and in the checks `switched`, `vendor`, `retargeted`, `upgraded`, `rolledback`.
- **Risks in the spec:**
  - The vendor image's contents: Task 2.
  - The lost `/etc` settings: Tasks 7 and 9.
  - Memory: Task 10 step 3.
  - A moving `:stable`: Global constraints and Task 1.
  - The refused flag: Task 2.
  - Out-of-order steps: the Task 7 preconditions.
