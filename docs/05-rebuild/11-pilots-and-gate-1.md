# Stage 11: The three pilots, OpenShift serving and the Gate 1 walk

## What this stage builds

This stage shows that the chain works for real hosts. A package host patches with `dnf`. An image host pulls and upgrades from target A's store. OpenShift content is served from its registry. Then one file is traced back to its vendor.

- **Hosts and services:** tgta-pilot01 (package mode), tgta-pilot02 (image mode), tgta-import01 (the store and the `ocp-load` command). The PXE VM's Ansible runs every play.
- **Wins served:** [win 8, Patch and prove it](../01-overview/03-small-wins.md#win-8-patch-and-prove-it). The OpenShift load also finishes [win 7, Import and serve](../01-overview/03-small-wins.md#win-7-import-and-serve), because it serves the cluster files from target A.
- **Time:** the notes give a few times. The first pass of [step 27](../../lab/README.md#27-the-bootc-upgrade-p1-f8-s3-vm) took about 6 minutes, and the rollback and re-upgrade took about 3 more. The OpenShift load in [step 28](../../lab/README.md#28-openshift-content-from-target-as-registry-p1-f8-s5-vm) took 39 seconds. The walk in [step 29](../../lab/README.md#29-the-gate-1-walk-p1-f8-s4-vm) took about 4 minutes. The dnf and container pilots are not measured.

## Before you start

- **The stage before:** [stage 10](10-promote-bundle-import.md). At least one bundle must be imported on target A, and the import must have said `imported`.
- **The right bundle:** the pilots need more than a bare import.
  - The dnf pilot's runner install needs `tar` in the bundle. A bundle built before that catalog change, issue #111, lacks it. The entry is `almalinux-10-baseos`, which carries `tar-2:1.35-13.el10_2.x86_64`. The nginx patch needs the new build `1.26.3-16.el10_3.3.alma.1` from the entry `almalinux-10-appstream`. That entry also carries the older nginx build, so the pilot has one to start on.
  - The bootc upgrade needs a bundle with two builds of `almalinux-bootc-10.3`, an older and a newer. The entry carries `10.3-20261117` and `10.3-20261121`.
  - The OpenShift load needs a bundle that carries an OpenShift archive. The entry is `ocp-operators`.
  - **Check your catalog first.** Run these in Git Bash, from your checkout's root. Each line should print the count shown. A different count means your catalog has changed since this guide was written.

    ```bash
    grep -c "tar-2:" catalog/entries/almalinux-10-baseos.yaml                      # 1
    grep -c "^    - nginx-2:" catalog/entries/almalinux-10-appstream.yaml          # 2
    grep -c "almalinux-bootc:10.3-2026" catalog/entries/almalinux-bootc-10.3.yaml  # 2
    grep -c "^id: ocp-operators" catalog/entries/ocp-operators.yaml                # 1
    ```

  - **Check what your bundle holds.** The catalog only says what a bundle could carry. The bundle is built from a lock, so read the lock on `manifests` `main` in the vetting GitLab, in `lockfiles/target-a.resolved.yaml`. You can also read the resolved list inside the newest imported bundle. Look for those same names there. No one-line check against a live bundle has been tried for this guide.
- **Shells:** every play runs on the PXE VM, in a fresh lab copy, through `lab/run-tools.sh`. Two commands run on tgta-import01 and the pilots, through Ansible or `ssh`.
- **The console:** before the bootc upgrade, check that the Hyper-V console login works for `labadmin` on tgta-pilot02. The console is the way back if the vendor image does not boot.
- **Nothing importing:** don't start a play here while `import-bundle` or `ocp-load` runs. The tags move during an import.

## Steps

1. [Step 25](../../lab/README.md#25-the-dnf-pilot-p1-f8-s1-vm) patches tgta-pilot01 with plain `dnf`. It runs on the PXE VM.
   - **Why:** this is how a package-mode fleet would patch with no repo of its own. The only source is target A's store.
   - **Use Ansible, not `ssh`.** The PXE VM can't resolve the name tgta-pilot01. Run `pilot_dnf.yml` with `--check --diff` first, then for real, then again for `changed=0`.
   - **The advisory is fixed in the inventory.** The pilot starts on an old nginx build, and `lab/inventory/group_vars/package_mode.yml` names the advisory and the new builds. Use the id the README gives, and make sure your bundle carries those builds.
   - **The store must answer the pilot.** The Caddyfile on tgta-import01 has to list tgta-pilot01. A stale file gives a 403.
   - **A `git archive` from Windows drops the exec bit** on the shell scripts. Run `bash lab/run-tools.sh`, or `chmod +x` the scripts in the copy.
   - **The runner install** comes after the patch. It runs `sudo dnf install` for the pinned runner package, then `systemctl disable --now gitlab-runner`, then `--tags runner`.
2. [Step 26](../../lab/README.md#26-the-container-pilot-p1-f8-s2-vm) pulls an approved image on tgta-pilot02. It runs on the PXE VM.
   - **Why:** it shows an image-mode host pulls only by digest from target A's registry. It also shows that an image the bundle doesn't carry is refused.
   - **The play reads the digest from the bundle,** from the resolved list, a YAML file inside the newest imported bundle. Nothing in the inventory holds one.
   - **Run it as `--check` first,** then for real, then again. Wait until `import-bundle` has said `imported`.
3. [Step 27](../../lab/README.md#27-the-bootc-upgrade-p1-f8-s3-vm) moves tgta-pilot02 to the vendor image and upgrades it. It runs on the PXE VM.
   - **Why:** it shows an image host can switch to the vendor image in target A's registry. The host can then follow `:stable`, upgrade and roll back.
   - **Run each tag as its own command,** in the README's order. The order is `prep`, `switch`, `post`, `retarget`, `upgrade`, `rollback`, then `upgrade` again. After each, run the matching check tag. The pairs are `switch` then `switched`, `post` then `vendor`, `retarget` then `retargeted`, `upgrade` then `upgraded`, and `rollback` then `rolledback`. After `prep`, run `prep`.
   - **Never run `--check` on the whole play.** Its later tags assert state the pilot does not have yet.
   - **Start each pull step at :00 to :14 or :31 to :46 of an hour.** Each one loads tgta-import01's Nexus.
   - **Run `isolated.yml` only after the retarget,** because it expects the image `:stable`. Then run the container pilot's checks again on the vendor image.
4. [Step 28](../../lab/README.md#28-openshift-content-from-target-as-registry-p1-f8-s5-vm) loads OpenShift content into target A's registry. It runs on the PXE VM and tgta-import01.
   - **Why:** the same chain that served packages now serves a cluster's images. A pilot can read each one by digest with no login.
   - **Deploy first:** `import_station.yml` limited to tgta-import01, twice. The second run reports `changed=0`. It also installs `ocp-load` beside `import-bundle`.
   - **Check the room:** about 10 GB free on `/var`, and available memory above 800 MB on tgta-import01. Stop a run that drops below it.
   - **The load itself:** the README gives `sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load <bundle>`, and the [runbook](../04-runbooks/load-openshift-content.md) has the rest. The lab's live run used a variant without a terminal.
   - **Run the `negative` check before the first load.** It skips itself once the bundle has a loaded marker.
5. [Step 29](../../lab/README.md#29-the-gate-1-walk-p1-f8-s4-vm) follows one installed file and one booted image back to the vendor. It runs on the PXE VM.
   - **Why:** this is the traceability proof. It shows each link from the host to the vendor's key, in 16 links.
   - **Pass `trace_file`.** It is an absolute path on tgta-pilot01, such as the nginx binary. The walk only reads. Run the other two commands too, for the RPM-only walk and the negative case.
   - **The by-hand version** is in the [Gate 1 runbook](../04-runbooks/gate-1-trace.md). It lets an auditor walk the same chain without the playbook.

## What you should see

- **After [step 25](../../lab/README.md#25-the-dnf-pilot-p1-f8-s1-vm):** `pilot_dnf_checks.yml` passes its `repos`, `before` and `modules` tags. After the patch, `--tags after` passes, and `--tags repos` shows the vendor repos stayed off. The second setup run reports `changed=0`.
- **After [step 26](../../lab/README.md#26-the-container-pilot-p1-f8-s2-vm):** `pilot_podman_checks.yml` ends with ok=22, changed=2, failed=0 and skipped=1. The two changes are the pull and the removal. A pull of `busybox:latest` fails with "manifest unknown".
- **After [step 27](../../lab/README.md#27-the-bootc-upgrade-p1-f8-s3-vm):** each check tag passes in turn. The end state passes `--tags prep,vendor,upgraded`. The pilot runs the newer image and follows `:stable`. The other tags fail by design at that point.
- **After [step 28](../../lab/README.md#28-openshift-content-from-target-as-registry-p1-f8-s5-vm):** the `loaded` checks pass on the journal line and the published files. The `pilot` play reads `load-record.json` with no login, and every image's manifest hashes to its digest.
- **After [step 29](../../lab/README.md#29-the-gate-1-walk-p1-f8-s4-vm):** `TRACE OK 16/16 links  unsigned chain (Phase 1)`, and the before and after compare says `SAME`. The negative run fails at L1 with exit 2.

## Compare with the lab as built

Compare the pilots with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

**Running the checks.** Run each check on the PXE VM, from the lab copy in `~/supply-chain`. Use the command from the proof file's first lines. They read target A, so avoid 01:40 to 02:35 UTC and any running import on tgta-import01. The vet quiet windows do not apply. `pilot_podman_checks.yml` writes a test image into target A's store and removes it again. [`run_proof.py`](../../lab/tools/as_built/README.md#3-proof-pxe-vm) waits for all of this by itself.

- **The package pilot.** `snapshots/2026-12-04/lab/proof/12-pilot_dnf.txt` is the output of `pilot_dnf_checks.yml`. Its first lines name the command that was run. Run the same one, then compare the recap: it should say `failed=0` for every host. `snapshots/2026-12-04/lab/versions/rpm-tgta-pilot01.txt` is its package list. Compare it with yours, using `diff`. The pilot patched `nginx`, so its version may differ.
- **The image pilot.** `snapshots/2026-12-04/lab/proof/13-pilot_bootc.txt` is the output of `pilot_bootc_checks.yml`. The `tgta-pilot02` line in `snapshots/2026-12-04/lab/versions/compare.txt` should say `CURRENT`.
- **The OpenShift load.** `snapshots/2026-12-04/lab/proof/14-ocp_load.txt` and `snapshots/2026-12-04/lab/proof/15-ocp_load_pilot.txt` are the output of `ocp_load_checks.yml`, run for the load and for the pilot's read. Compare the recap and its `failed=0`.
- **The container pilot.** `snapshots/2026-12-04/lab/proof/19-pilot_podman.txt` is the output of `pilot_podman_checks.yml`.
- **The 16-link walk.** The snapshot does not hold it. The lab snapshot README says `gate1_trace.yml` "is not a check". Its result is in [page 09](../03-as-built/09-pilots-and-gate-1.md) and in [step 29](../../lab/README.md#29-the-gate-1-walk-p1-f8-s4-vm): `TRACE OK 16/16`. The [Gate 1 runbook](../04-runbooks/gate-1-trace.md) is the by-hand way to walk the chain.

## If it goes wrong

- **A 403 from the store to tgta-pilot01:** the Caddyfile on tgta-import01 predates the pilot. The lab fixed it by applying one task from `nexus.yml`, the Caddyfile task and its restart. [Page 09](../03-as-built/09-pilots-and-gate-1.md) tells the story. A fresh `nexus.yml` run after the pilot joined `target_a` avoids it.
- **The runner install can't find `tar`:** the bundle lacks it. Fix it in the catalog and build a new bundle. Never install it on the pilot by hand.
- **A bootc upgrade tag stops with a clear message:** you ran it out of order. Go back to the README's order, one tag at a time.
- **The vendor image doesn't boot:** use the Hyper-V console and the `labadmin` login. That is why the login check comes first.
- **`/sysroot` is read-only on the retarget:** the play remounts it inside `unshare -m`. Don't change that to a plain remount on the host.
- **A check fails with a bundle moved under it:** an import was running. Wait for `imported`, then run the check again. The [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) apply to every play here.
- **`OCP_BUSY`:** `ocp-load` or the `negative` check found the import's lock held. Wait for the import to end.
- **`OCP_HASH_MISMATCH`:** a file in the OpenShift archive changed. The `negative` check does this on purpose. Anywhere else, treat the bundle as damaged and import a fresh copy.
- **`ROLLBACK_INCOMPLETE` from the import rollback check:** the lab saw this once, with the store unchanged, from an index race. Run it again. See [page 09](../03-as-built/09-pilots-and-gate-1.md) for the open issue.
- **`FAIL` at L1 on the walk:** no package owns the file. Some files, such as `/etc/yum.repos.d/target-a.repo`, are not owned by any package. The README uses that file as its negative case. Pick a file an RPM installed.
- **Walk and import overlap:** the before and after compare then differs. Run the walk only when tgta-import01 is idle.
- **No cluster applies the OpenShift files:** the lab has none. The files are checked as text and as pulls, which is the proof this stage gives.
