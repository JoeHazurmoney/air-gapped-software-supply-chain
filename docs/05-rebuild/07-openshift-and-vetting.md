# Stage 7: OpenShift content and the vetting job

## What this stage builds

This stage adds two things. The first is the `acquire-ocp` job. It mirrors OpenShift operator content with oc-mirror and sends it through the same drop path. The second is the vetting job on `vet-git01`, which re-checks each drop in quarantine and writes a verdict.

It serves two wins from [page 10](../01-overview/03-small-wins.md):

- [Fetch it automatically](../01-overview/03-small-wins.md#win-2-fetch-it-automatically). OpenShift content joins the other kinds the pipeline fetches.
- [Check it again inside](../01-overview/03-small-wins.md#win-4-check-it-again-inside). The enclave no longer trusts the DMZ's word. It checks signatures, malware and the catalog itself.

Time: the OpenShift checks take about 6 minutes (two live runs took 323 s and 354 s). Vetting a 117-package drop took 908 s, and a drop of 1,125 files took 23.3 minutes. The rest of the stage was not timed on a first build.

## Before you start

- Finish [stage 6](06-store-and-first-drop.md). The intake must be loading drops into quarantine, because the vetting job reads from there.
- Check that a `-feed` drop has loaded. The scanner's virus database comes from the newest feed drop that passed vetting. A feed that is loaded but not yet vetted is fine. Each run vets feed drops first, and the other drops in that run use the new database. Until one has passed, other drops wait with `NO_SCAN_DB`.
- Use the PXE VM for every playbook, from the lab copy that stage 2 made. Copy it again after any edit on Windows.
- You need a Red Hat registry service account. [Stage 1](01-bare-pc.md) says what the file is and where it comes from. Its auth file is the pull secret that `acquire_pull_secret.yml` reads. It must end up on the PXE VM at the path below, with mode 600.

```bash
# on the PXE VM
~/bootc/lab/.lab-secrets/rh-registry-auth.json
```

- The file is JSON in the shape of a container `auth.json`. It has an `auths` entry for `registry.redhat.io`, with an `auth` value that holds the service account's user name and token. The value below is a fake, to show the shape only:

  `{"auths": {"registry.redhat.io": {"auth": "ZmFrZS11c2VyOmZha2UtdG9rZW4="}}}` <!-- secret-scan:allow: a made-up value that decodes to fake-user and fake-token -->


- Copy it in Git Bash on Windows. Run the command from this repo's root, because the `KEY` path is relative to it. Put the downloaded file's own path after the `<`, in place of the one shown. The lab key and `BatchMode=yes` make a wrong key fail at once, instead of hanging on a password prompt. `KEY` and `IP` are the same as in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows).

  ```bash
  KEY=../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519
  IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1)
  ssh -i $KEY -o BatchMode=yes labadmin@$IP 'umask 077 && cat > ~/bootc/lab/.lab-secrets/rh-registry-auth.json && chmod 600 ~/bootc/lab/.lab-secrets/rh-registry-auth.json' < /path/to/rh-registry-auth.json
  ```

- `umask 077` makes the file mode 600 as it is written. Never paste the file's contents into a chat, an issue or a repo file.

## Steps

1. Build the OpenShift job image and load the pull secret with the first commands of [step 14](../../lab/README.md#14-openshift-operators-with-oc-mirror-p1-f2-s6-vm): `built_images.yml`, then `acquire_pull_secret.yml`.
   - The pull secret becomes one protected, masked variable on the acquire project. It is scoped, so only `acquire-ocp` gets it.
   - `built_images.yml` with no name builds every built image and stops at the first one whose digest is not pinned. Pin it in `lab/inventory/group_vars/all.yml`, copy the lab again, and re-run.
   - A pull secret over about 10,000 characters fails at the API with only "censored" in the output. Check the file's size first.
2. Refresh the acquire project and prove the job. Use the rest of [step 14](../../lab/README.md#14-openshift-operators-with-oc-mirror-p1-f2-s6-vm): `gitlab_seed.yml --limit dmz-git01 -e gitlab_seed_merge=true`, then `acquire_ocp_checks.yml`.
   - On a fresh build the seed from stage 5 should already carry the job. So the seed run may change nothing.
   - The README's five-step deploy order is for moving an older deploy to scoped secrets. A fresh build does not need it.
   - The checks run oc-mirror twice for real and once as a skipped job. They upload nothing.
3. Build the vetting job image with the first command of [step 15](../../lab/README.md#15-the-vetting-job-p1-f4-s1-vm): `built_images.yml -e built_image=vet_tools`. Pin the digest it prints in `lab/inventory/group_vars/all.yml`, as in item 1, and copy the lab again. `vetting_job.yml` stops before it changes anything if the pin is missing.
4. Create the vetting project and the job with `gitlab.yml --limit vet-git01`, then `vetting_job.yml`, in [step 15](../../lab/README.md#15-the-vetting-job-p1-f4-s1-vm). This makes the runner, the `vetting` branch, the bot tokens and the variables. The schedule stays off.
5. Seed the vetting project with `gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'`. This command has no `gitlab_seed_merge=true`, so the play only opens a merge request. Someone with Maintainer rights on vet-git01 must merge it.
   - The job image and variables must exist first, because the request's own pipeline runs unit tests that need `VET_TOOLS_IMAGE`.
   - [Stage 6](06-store-and-first-drop.md)'s seed run probably left a vetting merge request open, because its pipeline could not pass then. This run adds a commit to that request instead of making a new one. It was read from the play, not run on a fresh build.
   - The play also opens a merge request for the release project, which is still unseeded. With no merge flag, it does not wait for that pipeline. Leave it open until [stage 10](10-promote-bundle-import.md).
6. Turn the schedule on with `vetting_job.yml -e vetting_schedule_active=true`. It then runs at minute 47 of every hour, UTC. Run `vetting_checks.yml --tags setup` to confirm the runner, tag, schedule and protected branch.
   - The other parts of `vetting_checks.yml` read real verdicts. They take the names of drops from your own ledger, passed with `-e`.
   - The memory check needs 1,500 MB of room before each scan batch. vet-git01 has 7 GB of RAM for this reason.

## What you should see

- `acquire_ocp_checks.yml`: seven checks pass. The job logs `OK ocp-operators`. Every image of the committed dry run is in the record. No credential form appears in any log or artifact.
- `acquire_pull_secret.yml`: a second run reports `changed=0`.
- `vetting_checks.yml --tags setup`: the runner is online, locked and tagged `vet-job`. The `vet-drops` schedule exists and the `vetting` branch is protected.
- After the first scheduled run, each loaded drop has a verdict file in the `vetting` branch of `supply-chain/bundles`. A drop with a verdict is never picked again by itself.

## Compare with the lab as built

Compare the vetting job with the lab as built. Capture your build first. Run [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) for the GitLab files. Run [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) for the host files, in the order [stage 12](12-record-and-compare.md#steps) item 1 gives. Below, "your GitLab folder" and "your capture folder" are the two folders that item names. Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). The GitLab snapshot holds each project as files, so compare shapes. Ids and times will differ (see the [expected differences](12-record-and-compare.md#expected-differences)).

- **The vetting project.** `snapshots/2026-12-04/gitlab/vet-git01/vetting/settings.yaml` holds its schedule, protection and variable names. The schedule is `vet-drops`, with the cron `47 * * * *`. Check that yours matches. Read the same file in your GitLab folder's `vet-git01/vetting/`. Variables show names only.
- **The runner.** `snapshots/2026-12-04/lab/hosts/vet-git01/files/var/lib/gitlab-runner-vetting/config/config.toml` and `snapshots/2026-12-04/lab/hosts/vet-git01/files/etc/containers/systemd/gitlab-runner-vetting.container` set up the vetting runner. Compare them with the same paths in your capture folder, under `hosts/vet-git01/`.
- **A verdict.** The `vetting` branch of the `bundles` project holds one verdict file for each vetted drop. `snapshots/2026-12-04/gitlab/vet-git01/bundles/refs.yaml` lists that branch. Check that yours has it, and that each drop has a verdict.
- **The vetting runs.** `snapshots/2026-12-04/gitlab/vet-git01/vetting/pipelines.yaml` lists the newest pipelines and their jobs, and `job-logs/` holds a cut log for each job name. Compare job names, not log lines.
- **The OpenShift part.** `snapshots/2026-12-04/gitlab/dmz-git01/acquire/records/acquire-ocp` holds the DMZ's OpenShift record. Check that your acquire run wrote one.

## If it goes wrong

- **A build play stops with "Pin it".** That is the digest pin working. Copy the digest into `lab/inventory/group_vars/all.yml`, copy the lab to the VM again, and re-run.
- **`vetting_checks.yml` names drops from the original lab.** Its examples use drop names such as the 177 rpm and 180 feed drops. Use drops from your own ledger. The `extra` part also needs a loaded rpm drop whose AppStream packages share BaseOS's signing key.
- **A drop waits and gets no verdict.** The usual cause is `NO_SCAN_DB`: no feed drop has passed vetting yet. Another is `NO_MEMORY`, where the job needs 1,500 MB free and finds less. The next run tries again.
- **`acquire-ocp` fails on a network read.** The job retries each oc-mirror call itself. If it still fails, start a new pipeline, because a retried job that already uploaded gets 409.
- **oc-mirror panics with `StorageDriver not registered`.** A `REGISTRY_*` variable leaked into its environment. The job strips them, so look for a changed job script.
- **The index pin no longer resolves.** The catalog pins the operator index by digest. To move it, follow the OpenShift steps in `catalog/CHANGING.md`, including the re-measure.
- **Each OpenShift crossing adds about 4.9 GiB to quarantine.** The archive's bytes change on every run. The ledger skips an unchanged entry, so it crosses on the first run, a pin change, or a `RESEND`.
- **The EICAR check on Windows.** Never run the `malware` check from Windows. Its virus scanner would delete the test file.
- **Checks collide with the hourly jobs.** Keep to the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows). The check play has its own guard for part of the nightly window, but it reads the clock only once. Follow the table, not the guard.
