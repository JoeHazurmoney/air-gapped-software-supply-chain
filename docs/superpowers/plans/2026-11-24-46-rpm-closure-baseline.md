# RPM closures measured against a fixed baseline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make each RPM entry's measured dependency closure independent of what the sizing image has installed, and make `check_closure.py` refuse records measured the old way.

**Architecture:** `measure.py` resolves each RPM entry with `dnf download --resolve --url --installroot <root>`. The root holds the rpm database of the pinned bootc image, so dnf lists anything the image lacks or has too old. Nothing is subtracted afterwards. `run.sh` copies that database out of the image on the host with podman and mounts the root into the sizing container. Each RPM record carries the baseline's image, digest and package count, and `resolve: "installroot-baseline"`. `check_closure.py` rejects a record without them (`CLOSURE_STALE`).

**Tech Stack:** Python 3.12 (AlmaLinux 10.3 distro Python), PyYAML and rpm from dnf, unittest, bash, podman, dnf.

**Spec:** `docs/superpowers/specs/2026-11-24-46-rpm-closure-baseline-design.md` (issue #46)

## Global Constraints

- Resolve with `dnf download --resolve --url --installroot <root> --releasever <n>`, with repo options (`--setopt=reposdir=` plus the catalog's repos) so the catalog's repos are used, not the root's. Install nothing. Subtract nothing afterwards. The root holds the rpm database copied from the baseline image.
- The picked packages in `entry["packages"]` are always in the closure, even when the root already has them.
- An empty or unreadable baseline rpm database is refused.
- Each RPM record in `measured.json` gains `baseline: {image, digest, package_count}` and `resolve: "installroot-baseline"`.
- `check_closure.py` reports `CLOSURE_STALE` (an error) for an enabled, active RPM record without both fields.
- The baseline is the catalog's `almalinux-bootc-10.3` image at its pinned digest. No new pin.
- No change to how acquire jobs pick or download RPMs. No change to the OCI, raw or `ocp` measures.
- The measure needs the uplink. It runs in `acquire-tools` on the PXE VM, not on acquire01.
- Unit tests run in the job image on the PXE VM, never on Windows Python.
- Host scripts on AlmaLinux use the distro `python3` (3.12). Libraries come from dnf only.
- Deploying (catalog MR on dmz-git01, then vet-git01) waits for S8's proof and Joe's go-ahead.
- Never plan a DMZ change or an acquire or intake check run across 02:00 UTC.
- Writing style: plain, sentences of 30 words or fewer.

## Review Focus

1. **A picked package is already in the baseline root** (for example `jq`, if the bootc image has it). It must stay in the closure, or the catalog would stop carrying it. Test: `test_picked_package_in_closure_when_root_has_it` (Task 1).
2. **The root has a package at an OLDER version than the repo requires.** That package must be kept in the closure, or a target install could fail for want of the newer build. Test: `test_older_version_in_root_kept` (Task 1), and the live check in Task 4 Step 4.
3. **Baseline rpm database empty or unreadable.** An empty database would silently give a huge closure and a false pass. `measure.py` must refuse it. Test: `test_empty_baseline_root_refused` (Task 1).
4. **Old-style record next to new ones.** One stale record in `measured.json` must fail the check even when the others pass. Test: `test_one_stale_record_among_good` (Task 2).
5. **A `--rpm-only` run must not disturb other records.** The `oci`, `raw` and `ocp` records, and their order, stay as committed. Test: `test_merge_keeps_other_records_in_order` (Task 3).

---

### Task 1: Test runner, and `measure.py` baseline functions

**Files:**
- Create: `.superpowers/sdd/2026-11-24-46-rpm-closure-baseline/run-tests.sh` (git-excluded, not committed)
- Modify: `catalog/sizing/measure.py` (RPM section, `measure_rpm`, `main`)
- Create: `catalog/tools/tests/test_measure_rpm.py`

**Interfaces:**
- Produces:
  - `baseline_package_count(root: str) -> int`: runs `rpm --root <root> -qa` and returns the number of lines. Raises `RuntimeError` if rpm fails or the count is 0 (empty or unreadable database).
  - `baseline_info(root: str, image: str) -> dict`: returns `{"image": <repo:tag>, "digest": "sha256:...", "package_count": <int>}`, with the count from `baseline_package_count`. Splits `image` on `@`.
  - `dnf_baseline_args(root: str, releasever: str, repos: ...) -> list[str]`: the dnf options `--installroot <root>`, `--releasever <n>`, `--setopt=reposdir=` and the catalog's repo options, so the root's own repos are never used. Pure, so it can be tested.
  - `measure_rpm(entry, baseline=None)`: when `baseline` is a dict with keys `root` (str) and `info` (dict), resolves with `dnf download --resolve --url` plus `dnf_baseline_args`, keeps every URL dnf returns, adds the picked packages (see Step 4), and adds `baseline` and `resolve` to the result. Nothing is subtracted.
  - Environment variables `SIZING_BASELINE_ROOT` (the scratch install root) and `SIZING_BASELINE_IMAGE` (`repo:tag@sha256:...`). `main()` reads them. Without the root, `main()` exits 2 with a message when `cand["rpm"]` is non-empty. A baseline-less RPM measure must not be possible.

- [ ] **Step 1: Create the test runner.** Copy the shape of `C:\Users\user\Documents\claude-code\asc-p1-f2-s8-changed\.superpowers\sdd\2026-11-24-p1-f2-s8-changed\run-tests.sh`. Set `WT=/c/Users/user/Documents/claude-code/asc-46-closures`, the PXE VM folder to `~/46-rpm-closure-baseline-test`, and only the `catalog` target (tar `catalog` only; the tests need nothing from `lab/`). Run `unittest discover -s catalog/tools/tests` in the acquire-tools image `ACQ` tag, as in the model. Run it once on an unchanged tree.
  Expected: existing tests pass.

- [ ] **Step 2: Write the failing tests** in `catalog/tools/tests/test_measure_rpm.py`. Import `measure` the way `test_measure_ocp.py` does. Tests, all pure (no dnf):
  - `test_baseline_package_count`: patch `measure.run` to return `"bash-5.2\nglibc-2.39\nzlib-1.3\n"`; `baseline_package_count("/r")` is 3, and the `rpm` argv contains `--root /r`.
  - `test_empty_baseline_root_refused`: patch `measure.run` to return an empty string; `baseline_package_count` raises `RuntimeError`. So does a patched `measure.run` that raises `CalledProcessError` (unreadable database).
  - `test_baseline_info`: with the count patched to 3, `baseline_info("/r", "quay.io/x/y:10.3-1@sha256:" + "a"*64)` equals `{"image": "quay.io/x/y:10.3-1", "digest": "sha256:" + "a"*64, "package_count": 3}`.
  - `test_dnf_baseline_args`: the result holds `--installroot` with the root, `--releasever`, and `--setopt=reposdir=` with an empty value, and no `--alldeps`.
  - `test_older_version_in_root_kept`: patch `measure.run` so the resolve call returns a URL for `libfoo-2.0-1.el10.x86_64.rpm` (the case where the root has libfoo 1.0 and dnf asks for 2.0). The record's `packages` holds libfoo-2.0. The test also asserts `measure_rpm` has no subtraction step: every URL dnf returned is in `packages`.
  - `test_picked_package_in_closure_when_root_has_it`: picked `["jq-1.7-1.el10.x86_64"]`; the patched resolve call omits jq (the root already has it). The record's `packages` still holds jq, because `measure_rpm` fetches the picked packages by name.
  - `test_measure_rpm_records_baseline`: patch `measure.run` to return a fixed URL list and `measure.repoquery` to return rows; call `measure_rpm(entry, baseline=...)`. Assert the record has `resolve == "installroot-baseline"`, the `baseline` dict, and that the `dnf download` argv contains `--installroot` and the root.

- [ ] **Step 3: Run the tests; they must fail** (`AttributeError: ... baseline_package_count`).
  Run: `bash .superpowers/sdd/2026-11-24-46-rpm-closure-baseline/run-tests.sh` and expect the new module to fail.

- [ ] **Step 4: Implement** in `catalog/sizing/measure.py`.
  `baseline_package_count` runs `rpm --root <root> -qa` through `measure.run`, so tests can patch it. Count the non-blank lines.
  In `measure_rpm`, when a baseline is given, add `dnf_baseline_args(...)` to the `dnf download --resolve --url` argv. Take `--releasever` from the sizing image's own release file, or from the catalog entry if it has one; the builder confirms which in Task 4. Without a baseline the old path is unchanged, so the other callers and tests keep working.
  The picked packages (`entry["packages"]`) must always be in the closure. dnf may leave one out when the root already has it at that version. So run a second call, `dnf download --url` with `dnf_baseline_args` and the picked names but no `--resolve`, and union its URLs with the resolve output. Do not drop anything from either.
  Add `baseline` and `resolve` to `res.update(...)` and set the `method` text to `"dnf download --resolve --url --installroot <baseline rpmdb>, + repoquery downloadsize"` in that case. `full_repos` entries are not resolved, so they get no baseline fields. Say so in a comment.
  Resolve with one `--arch x86_64,noarch` filter if the live run returns `i686` packages (Task 4 checks this; fix then if it shows).
  Update the module docstring: the RPM line now names the install root and the baseline, and says it runs on the PXE VM.

- [ ] **Step 5: Run the full catalog tests; they must pass.** Same command. Expected: all pass, none skipped.

- [ ] **Step 6: Commit** `feat(sizing): resolve RPM closures against the baseline image's rpm database (#46)`.

---

### Task 2: `check_closure.py` refuses stale records

**Files:**
- Modify: `catalog/tools/check_closure.py` (`check`, docstring)
- Modify: `catalog/tools/tests/test_check_closure.py` (the `rec` helper, new tests)

**Interfaces:**
- Consumes: record fields from Task 1.
- Produces: finding `Finding("error", "CLOSURE_STALE", path, message)` once per stale record.

- [ ] **Step 1: Update the `rec` helper** to add `baseline` and `resolve` by default, with a keyword `stale=False` that leaves them out. Existing tests then keep meaning what they meant. Write the failing tests:
  - `test_stale_record_is_error`: `rec("app", ..., stale=True)` for a carried package gives `[("error", "CLOSURE_STALE")]` and nothing else.
  - `test_baseline_without_digest_is_stale`: `baseline` present but missing `digest` is stale. So is `resolve` with any other value, and `package_count` of 0.
  - `test_one_stale_record_among_good`: two entries, one stale. Exactly one `CLOSURE_STALE`, naming the stale id.
  - `test_stale_record_still_checks_packages`: a stale record with a missing package gives both `CLOSURE_STALE` and `CLOSURE_MISSING`.
  - `test_stale_ignored_for_disabled_or_non_catalog_records`: same skips as today.

- [ ] **Step 2: Run; the new tests must fail.** Use the runner from Task 1.

- [ ] **Step 3: Implement.** In `check`, after the record passes the existing skip rules, call a new `is_stale(rec) -> bool` that is true unless `rec["resolve"] == "installroot-baseline"` and `rec["baseline"]` is a dict with non-empty string `image` and `digest` and an int `package_count > 0`. The message: `"{rid} was measured without the fixed baseline; re-run catalog/sizing/run.sh (issue #46)"`. Add `CLOSURE_STALE` to the docstring list.

- [ ] **Step 4: Run the full catalog tests; expect all pass.** `test_main_passes` uses its own records; update it if it builds records by hand.

- [ ] **Step 5: Commit** `feat(catalog): check_closure refuses RPM records without the baseline (#46)`.

---

### Task 3: `run.sh`, the baseline pin, and `--rpm-only`

**Files:**
- Modify: `catalog/sizing/candidates.yaml` (new top-level `baseline:`)
- Modify: `catalog/sizing/run.sh`
- Modify: `catalog/sizing/measure.py` (`main`, `report_lines`, new `merge_rpm_records`, new flags)
- Modify: `catalog/tools/tests/test_measure_rpm.py`

**Interfaces:**
- Consumes: `baseline_package_count`, `baseline_info`, `measure_rpm` (Task 1).
- Produces:
  - `candidates.yaml`: `baseline: {image: "quay.io/almalinuxorg/almalinux-bootc:10.3-20261121@sha256:6e00fd0ff19e29f132045c75bffad11972ac4000342006d00aedf02554ce8cb2"}`. This is the newer of the catalog entry's two builds; the newer one is closer to what targets run after the upgrade. Joe may prefer the older build; the plan states the choice.
  - `measure.py --print-baseline`: prints that image ref and exits 0, with no dnf and no other input.
  - `measure.py --rpm-only`: measures only RPM entries, then `merge_rpm_records(old: list, new: list) -> list`, which replaces records with the same `id` in place, appends new ids, and leaves all others untouched. Then it regenerates `SIZING.md` from the merged list.
  - `run.sh` passes extra arguments through to `measure.py` (so `run.sh --rpm-only` works).

- [ ] **Step 1: Write failing tests.**
  - `test_merge_keeps_other_records_in_order`: old `[rpm-a, oci-b, ocp-c]`, new `[rpm-a']` gives `[rpm-a', oci-b, ocp-c]`.
  - `test_merge_appends_new_id`.
  - `test_baseline_pin_matches_catalog_entry`: the `baseline.image` in `candidates.yaml` equals one of `source.images` in `catalog/entries/almalinux-bootc-10.3.yaml`, with a digest. This stops the two drifting apart.
  - `test_report_explains_baseline`: `report_lines` output mentions "baseline" and no longer contains `issue #46`.

- [ ] **Step 2: Run; they must fail.**

- [ ] **Step 3: Implement.**
  - Add the `baseline:` key to `candidates.yaml`, with a comment: why this image (the target image, already pinned, can only make closures larger), and that moving it means re-measuring every RPM entry.
  - `run.sh`: after the `podman build`, run `podman run --rm "$image" python3 catalog/sizing/measure.py --print-baseline` (with the catalog mounted) to get the ref. Check disk against the image size first, as Task 4 Step 1 does. Then `podman pull "$ref"` and copy the rpm database out of it into a scratch install root: `ctr=$(podman create "$ref")`, then `podman cp "$ctr:/usr/lib/sysimage/rpm" "$tmp/root/usr/lib/sysimage/rpm"`, then `podman rm "$ctr"`. The builder confirms in the pulled image that the database is at that path and whether `/var/lib/rpm` is a link to it. If it is, make the same link in `$tmp/root/var/lib/rpm`, so `rpm --root` and `dnf --installroot` both find it. Refuse if the copy fails or the directory is empty. Mount `$tmp/root` read-only at `/run/baseline-root`, and set `SIZING_BASELINE_ROOT=/run/baseline-root` and `SIZING_BASELINE_IMAGE=$ref` in the sizing container. If dnf needs to write to the root, mount it read-write on a copy instead; the builder decides. Delete `$tmp` and the container on exit (trap). Pass `"$@"` to `measure.py`. Run `bash -n` on it.
  - `main()`: parse `--print-baseline` and `--rpm-only` by hand with `sys.argv`; no new dependency. In `--rpm-only` mode, load `measured.json`, merge, write, regenerate the report from the merged records.
  - `report_lines`: replace the two "#46" lines with a short paragraph. RPM closures are resolved against the rpm database of the baseline image (named, with its digest from the records). Say that dnf lists what that image lacks or has too old, so a package the image has at a new enough version is not counted, and a package it has at an older version is. Change the "Re-running" line to say: run on the PXE VM with `catalog/sizing/run.sh` (not acquire01). The "Only the `ocp` row..." line becomes a date-free statement that non-RPM rows keep their last measured values when `--rpm-only` is used.

- [ ] **Step 4: Run the full catalog tests; expect all pass.**

- [ ] **Step 5: Commit** `feat(sizing): run.sh copies the baseline rpm database; --rpm-only re-measures RPMs (#46)`.

---

### Task 4 (LIVE, PXE VM): Measure the baseline image, then re-measure every RPM entry

Not gated by S8: it reads metadata only and touches no DMZ host. Pushing these records is a feature-branch push.

**Files:**
- Modify: `catalog/sizing/measured.json`, `catalog/SIZING.md`

- [ ] **Step 1: Check the disk first.** On the PXE VM: `df -h ~ /var/lib/containers` (or the runner's graph root; use `podman info --format '{{.Store.GraphRoot}}'`). Measure the image before pulling it, in the acquire-tools image: `skopeo inspect --override-os linux --override-arch amd64 docker://<baseline ref>`, then sum `LayersData` sizes. Compare with free space. Stop and ask Joe if the image is more than half of what's free. Record both numbers in the task notes. Also confirm the rpm database path in the pulled image (`/usr/lib/sysimage/rpm`, and whether `/var/lib/rpm` is a link to it), and record it for Task 3's `run.sh`.

- [ ] **Step 2: Copy the tree to its own folder.** From Git Bash, as in `lab/README.md` step 2 but with only what `run.sh` needs, into a folder that is not `~/supply-chain`: `tar czf - --exclude=__pycache__ lab/images/acquire-tools catalog | ssh ... 'rm -rf ~/46-measure && mkdir -p ~/46-measure && tar xzf - -C ~/46-measure && chmod +x ~/46-measure/catalog/sizing/run.sh'`. Use the SSH options from `run-tests.sh`.

- [ ] **Step 3: Run it.** `cd ~/46-measure && catalog/sizing/run.sh --rpm-only`. It takes a few minutes. Expected: it prints `rpm <id>` for each RPM entry and ends with the active total line. The first call is the slow one (image pull).

- [ ] **Step 4: Prove the result does not depend on the sizing image.** Run the same measure a second time in a different image: edit nothing in the repo; instead start the sizing container from the plain `quay.io/almalinuxorg/almalinux:10.3-20261116@sha256:498b0b31dab82c3be22ac50efb8bf865adce85576495da20de8cedc48b29eec6` with `dnf -y install python3 python3-pyyaml python3-rpm` first, mounting the same baseline root. Compare the two `measured.json` RPM records with `diff` after `jq -S`. Expected: the package lists are identical. If they differ, stop: the difference is the bug this issue exists to fix. Report it; don't commit.
  Also check the version rule live. List the closure packages whose name the baseline root also has (`rpm --root <root> -q <name>`). Expect each to be at a higher version in the closure than in the root, because dnf leaves out packages the root has at a new enough version. Any closure package at the same or a lower version than the root's is a bug: stop and report it.
  Also check no `i686` or other foreign-arch rows appear (`jq -r '.[]|select(.ecosystem=="rpm")|.packages[].arch' | sort | uniq -c`). If they do, return to Task 1 Step 4 and add the arch filter.

- [ ] **Step 5: Bring the files back and review the change.** `tar czf - -C ~/46-measure catalog/sizing/measured.json catalog/SIZING.md` to the worktree. Run `git diff --stat`. Write a table of closure size per entry, old and new package counts (use `jq` on the old file from `git show HEAD:...`). Expect larger counts. Only RPM records and the SIZING.md RPM parts change; check `oci`, `raw`, `ocp` records are byte-identical (`git diff` shows no hunks there).

- [ ] **Step 6: Commit** `data(sizing): re-measure RPM closures against the bootc baseline (#46)` with the table in the body.

---

### Task 5 (LIVE, but local): Close any gap `check_closure.py` finds

The size of this task is unknown until Task 4's records exist. Do Step 1, then follow one branch.

**Files:**
- Maybe modify or create: `catalog/entries/*.yaml`
- Maybe modify: `catalog/sizing/candidates.yaml` (only if a new RPM entry needs a sizing candidate)
- Create: `.superpowers/sdd/2026-11-24-46-rpm-closure-baseline/closure-gap.md` (git-excluded notes for the PR body)

- [ ] **Step 1: Run the check in the job image.** `python3 catalog/tools/check_closure.py` on the PXE VM (add a `closure` mode to the test runner, or run it by hand in `~/46-rpm-closure-baseline-test`). Save the output.

- [ ] **Step 2a: If it exits 0** with no `CLOSURE_STALE` and no `CLOSURE_MISSING`: note "no gap" in the notes file and go to Step 5.

- [ ] **Step 2b: If it reports `CLOSURE_MISSING`.** Group the missing packages by the entry that needs them. For each group, decide: add the packages to that entry's `source.packages`, or make a new entry. Follow `catalog/README.md`'s rules for entries (ecosystem, `source.packages` as NEVRA strings, `size_bytes`, `support_end`, `verification`) and `catalog/CHANGING.md` step 4. Take the exact NEVRA, repo and size from the `measured.json` record, so the entry matches what was measured. A new `x86_64` entry that is a library for several products is better as one entry than several copies. Write each package and one line of why (which entry needs it, and that the baseline lacks it) into the notes file.
  Add a sizing candidate for a new entry only if `candidates.yaml` has one for its neighbours; the closure check itself needs the record, not the candidate. If you add a candidate, re-run Task 4 Steps 2 to 5 with `--rpm-only` and commit the new records.

- [ ] **Step 3: Loop.** Re-run the check until `CLOSURE_MISSING` is gone. A package added to an entry can itself have dependencies, and the next measure shows them.

- [ ] **Step 4: Validate the catalog.** Run `python3 catalog/tools/validate_catalog.py` and the full unit tests in the job image. Expected: no errors. Signature checks of new packages happen at acquire time, in the gated Task 7, not here.

- [ ] **Step 5: Commit** `feat(catalog): carry the packages the baseline-relative closures need (#46)`, or skip the commit if there was no gap. List each added package and its reason in the commit body.

---

### Task 6: Docs

**Files:**
- Modify: `catalog/CHANGING.md` (step 3, the `ocp` section, pin step 5, the "If something goes wrong" table row for `CLOSURE_MISSING`)
- Modify: `catalog/README.md` (only if it describes the closure check; add `CLOSURE_STALE`)
- Verify: `catalog/SIZING.md` (regenerated by Task 4; it must already hold the baseline paragraph: closures are resolved against the baseline image's rpm database, so a package the image lacks or has too old is counted)

- [ ] **Step 1: Rewrite `CHANGING.md` step 3.** It runs on the PXE VM now, not acquire01. Use the Before-you-start `pxe` helper. Copy only `lab/images/acquire-tools` and `catalog` to a folder of its own, run `catalog/sizing/run.sh --rpm-only`, bring `measured.json` and `SIZING.md` back. Explain in two sentences what the baseline is and why (a closure must not depend on what the sizing image has). Say that the first run pulls the baseline image (give its measured size from Task 4). Say `CLOSURE_STALE` means the records were not measured this way. Keep the "Done when" text.

- [ ] **Step 2: Remove the "#46" warnings.** Pin step 5 becomes: "Commit only the `ocp` record from `measured.json`. Measure it without `--rpm-only` and with the pull secret; the RPM records are not touched when you commit only the `ocp` one." Check the wording against what Task 3 built: a full run still measures RPMs, so say "a full run re-measures RPMs too; commit only the `ocp` record unless you meant to move the RPMs". Then `grep -rn "#46" catalog/` must show nothing except the issue link in a commit-style note, if any.

- [ ] **Step 3: Update the troubleshooting row** for `CLOSURE_MISSING` ("or `measured.json` is stale") and add a `CLOSURE_STALE` row: cause, what to do.

- [ ] **Step 4: Verify.** `grep -n "acquire01" catalog/CHANGING.md` near step 3 must show no stale instruction. Read the changed text once for the 30-word sentence rule. Run the full catalog tests.

- [ ] **Step 5: Commit** `docs(catalog): closures are measured against the bootc baseline (#46)`.

---

### Task 7 (LIVE, DMZ and vet-git01, WAITS FOR S8'S PROOF AND JOE'S GO-AHEAD): Deploy the catalog change

Skip this task if Task 5 added no packages and changed no entries: then the catalog is unchanged, and only `measured.json`, docs and tools moved. Say so in the PR. Even then, `catalog/` is a DMZ-synced tree: ask Joe whether the docs-and-records-only change should go through the same MRs. Don't assume.

**Files:** none in this repo. Follows `catalog/CHANGING.md` steps 7 and 8.

- [ ] **Step 1: Confirm the gate.** Ask Joe that S8's live proof is done and that a DMZ acquire run is allowed now. Don't start between 01:30 and 02:30 UTC; the nightly pipeline runs at 02:00 UTC.
- [ ] **Step 2: Make a fresh lab copy** with `lab/README.md` step 2 into its own folder (for example `~/46-lab`, by changing the target path in that command). Run Ansible with `lab/run-tools.sh` from there.
- [ ] **Step 3: Open the catalog MR on dmz-git01** (CHANGING step 7, with `lab/playbooks/gitlab_seed.yml`). **Joe merges it.** The merge starts an acquire run that fetches any new packages. Watch it to green. Capture the pipeline page as the screenshot (`lab/tools/screenshots/`, no tokens visible).
- [ ] **Step 4: Carry the change into vet-git01** (CHANGING step 8) once acquire and intake are green. Check manifests (step 9). Take a second screenshot of the green check.
- [ ] **Step 5: If the acquire run fails** (for example `NOKEY` or a missing package), stop. Don't retry in a loop. Report the log lines and the entry.

---

### Task 8: Open the pull request

**Files:** none. A later session runs this task.

- [ ] **Step 1: Check the branch.** `git fetch`, then `git log origin/main..HEAD --oneline` shows the plan's commits. Run the full catalog tests in the job image one last time. Run `python3 catalog/tools/check_closure.py` and `validate_catalog.py`. Expected: all clean.
- [ ] **Step 2: Write the PR body** to a file in the scratchpad. It holds: a short why; the closure table per entry (old and new counts from Task 4 Step 5); the list of packages added in Task 5 with one line of why each, or "No packages added"; the deploy status from Task 7 (done, or "not deployed; waits for S8's proof"); the baseline choice (newer of the two pinned builds); the check output as the record. Add `Closes #46`. End with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 3: Open it.** `gh pr create --base main --title "feat(sizing): measure RPM closures against a fixed baseline" --body-file <file>`. Don't merge.

---

## Self-review notes

- Spec coverage: install-root resolve, picked packages always kept, empty database refused (Task 1); baseline rpm database copied by `run.sh` on the host (Task 3); record fields and `CLOSURE_STALE` (Tasks 1, 2); re-measure and commit (Task 4); missing packages added and listed (Tasks 5, 8); docs (Tasks 3, 6); same closures in two images (Task 4 Step 4); deploy gated (Task 7).
- Names used across tasks: `baseline_package_count`, `baseline_info`, `dnf_baseline_args`, `merge_rpm_records`, `SIZING_BASELINE_ROOT`, `SIZING_BASELINE_IMAGE`, `--print-baseline`, `--rpm-only`, `CLOSURE_STALE`, `resolve: "installroot-baseline"`. The old names `read_baseline`, `subtract_baseline`, `SIZING_BASELINE_LIST` and `alldeps-minus-baseline` appear nowhere else.
- No screenshots apply before Task 7. Until then the check output is the record.
