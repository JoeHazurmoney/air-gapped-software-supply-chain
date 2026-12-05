# Stage 5: The DMZ GitLab and the acquire runner

## What this stage builds

This stage adds two things to the DMZ. The first is `dmz-git01`, a second GitLab with no uplink. The second is the runner on `acquire01` that runs every acquire job in a fresh, throwaway container.

It serves two wins from [page 10](../01-overview/03-small-wins.md):

- [Write down what we run](../01-overview/03-small-wins.md#win-1-write-down-what-we-run). The DMZ GitLab becomes the working home of the catalog, so changes arrive as reviewed merge requests.
- [Fetch it automatically](../01-overview/03-small-wins.md#win-2-fetch-it-automatically). The runner is the machinery that fetches every pin. The pipeline itself is checked in the next stage.

Time: not measured for the whole stage. The two target A hosts, built from the same image, each installed in about 80 seconds. GitLab's first boot takes 5 to 10 minutes, and it answers about 3 minutes after any later start.

## Before you start

- Finish [stage 4](04-vetting-gitlab.md). It leaves the vetting GitLab running and the GitLab images in the lab registry. The DMZ GitLab reuses those images.
- `acquire01` must be running from [stage 3](03-acquire-host.md). It pulls the runner images from the lab registry, so it needs no internet for this stage.
- Use Windows PowerShell for the VM, from the repo root. The account must be in Hyper-V Administrators.
- Use Git Bash to log in to the PXE VM. Run every playbook there, from the lab copy that stage 2 made.
- The lab copy must be current. Each copy replaces `lab/` on the VM, so copy again after any edit on Windows.
- No new account or file is needed.

## Steps

1. Create `dmz-git01` in Windows PowerShell, using [step 9](../../lab/README.md#9-the-dmz-gitlab-dmz-git01-windows-then-the-vm). It must already be on the PXE server's host list from [step 3](../../lab/README.md#3-register-the-hosts-on-the-pxe-server-vm), which lists all seven hosts at once. The VM has no uplink NIC, so the installer sees only the lab network. It gets 6 GB of RAM and a 100 GB disk from its preset.
2. On the PXE VM, run the rest of [step 9](../../lab/README.md#9-the-dmz-gitlab-dmz-git01-windows-then-the-vm) in order: `isolated.yml`, `gitlab.yml`, `gitlab_seed.yml` and `gitlab_checks.yml`. Give each one `--limit dmz-git01`. Always add the limit, because the same playbooks also serve vet-git01.
   - `gitlab.yml` pulls GitLab from the lab registry by digest. That works only because the bootstrap copy ran in [step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm). A missing image fails here, not earlier.
   - The seed moves the catalog into the DMZ GitLab and merges it. The README also seeds the catalog in vetting; here it is the DMZ copy that becomes the working home.
   - The DMZ seed list holds two projects, catalog and acquire. So this one run also seeds the acquire project's pipeline files. The acquire project needs no passing pipeline to merge, so nothing waits on the image that item 3 builds.
   - Do not run these playbooks with `-vvv`. At that level Ansible prints the GitLab API token.
3. Build the acquire job image and refresh the acquire seed with [step 10](../../lab/README.md#10-the-acquire-runner-on-acquire01-vm). Start with `built_images.yml`, then `gitlab_seed.yml --limit dmz-git01`.
   - A fresh PXE VM has none of the built images. The play builds each one and gets a new digest. It stops with "Pin it" until you write that digest into `lab/inventory/group_vars/all.yml` on Windows.
   - Do the pin, then copy the lab to the VM again, then run the play again. Use `-e built_image=acquire_tools` to do one image at a time.
   - The seed in this item is a refresh. Item 2 already seeded the acquire project. On a fresh build this run should find main already matches and change nothing.
   - The build still comes first, because the acquire pipeline needs the image before it can run.
4. Register the runner with `acquire_runner.yml`, then run `acquire_runner_checks.yml`, both from [step 10](../../lab/README.md#10-the-acquire-runner-on-acquire01-vm). The runner is rootless, locked to the acquire project, and takes protected branches only.
   - `acquire_runner.yml` also turns on the nightly schedule at 02:00 UTC. Nothing in the DMZ can upload yet, because the intake comes in the next stage. The OpenShift job would also fail, because the pull secret comes in stage 7.
   - To avoid noise, finish stages 5 to 7 before the first 02:00 UTC. Or pause the schedule in the acquire project (Build, Pipeline schedules). A first run with an empty ledger sends everything once, about 12 GiB.
   - If you paused it, run `acquire_runner.yml` again when stages 6 and 7 are done. It turns the schedule back on.
   - `acquire_runner_checks.yml` cannot end clean yet. It asserts two secrets that later stages create. Expect it to fail at the tasks listed below, which skips the rest of acquire01's checks. Run it again after stage 7.

## What you should see

- `isolated.yml --limit dmz-git01`: the host has no default route, and `quay.io` and `1.1.1.1:443` are unreachable.
- `gitlab.yml`: a second run reports `changed=0`.
- `gitlab_checks.yml`: the recap shows `failed=0` for dmz-git01.
- `acquire_runner.yml`: a second run reports `changed=0`.
- `acquire_runner_checks.yml`, now: acquire01 fails at the first of two tasks, because Ansible stops a host at its first failure. Once that secret exists, the second may fail the same way. The first is `AC4 | RH_PULL_SECRET_B64 exists on the project, protected and masked`. The second is `AC4 | Each secret has one copy, scoped as designed`, for `INTAKE_TOKEN` and `RH_PULL_SECRET_B64`. Each message names the playbook that makes the secret. That is expected. Earlier tasks should pass, and the later ones for acquire01 do not run.
- `acquire_runner_checks.yml`, after stage 7: it ends with `failed=0` on acquire01 and dmz-git01. It proves the runner refuses another image and that two runs share nothing. It also proves that no token or signing key sits on either host.

You can also open `https://10.77.0.121` through the SOCKS tunnel from [step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm) and sign in as root. The password is in the lab secrets folder on the PXE VM, in a file named for dmz-git01.

## Compare with the lab as built

Compare the DMZ GitLab and the acquire runner with the lab as built. Capture your build first. Run [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) for the GitLab files. Run [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) for the host files, in the order [stage 12](12-record-and-compare.md#steps) item 1 gives. Below, "your GitLab folder" and "your capture folder" are the two folders that item names. Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). The GitLab snapshot holds each project as files, so compare shapes. Ids, commit ids and times will differ (see the [expected differences](12-record-and-compare.md#expected-differences)).

- **The GitLab.** In `snapshots/2026-12-04/gitlab/dmz-git01/`, `instance.yaml` has the version and `group.yaml` the group. Your version and group should match. Read the same files in your GitLab folder's `dmz-git01/`.
- **The projects.** Check that your DMZ GitLab has the `catalog` and `acquire` projects, as the folders `catalog/` and `acquire/` do. Compare the branch names in each `refs.yaml`.
- **The runner.** `snapshots/2026-12-04/gitlab/dmz-git01/runners.yaml` lists the acquire runner's tags and projects. Check that your runner has the same tags and is not shared.
- **The host files.** These are `gitlab.rb` and the runner's `config.toml` on dmz-git01, and the runner's `config.toml` on acquire01. A token shows as `<redacted>` in both. Compare them in Git Bash from the repo root. The first command takes two folders, and the second takes two files:

  ```bash
  diff -r snapshots/2026-12-04/lab/hosts/dmz-git01 .as-built/<your-stamp>/hosts/dmz-git01
  diff snapshots/2026-12-04/lab/hosts/acquire01/files/home/gitlab-runner/runner/config.toml .as-built/<your-stamp>/hosts/acquire01/files/home/gitlab-runner/runner/config.toml
  ```
- **The first drop's records.** `snapshots/2026-12-04/gitlab/dmz-git01/acquire/records/` holds the files the newest nightly acquire wrote, one folder for each kind. Check that yours has the same kinds. The contents depend on the day.

## If it goes wrong

- **The build play stops with "Pin it".** That is the pin check working. Copy the digest it prints into `lab/inventory/group_vars/all.yml`, copy the lab to the VM again, and run the play again.
- **`gitlab.yml` waits a long time.** GitLab's first boot takes 5 to 10 minutes. A check run right after a reboot can see "connection refused" for about 3 minutes.
- **A seed merge request stays open or stale.** Run the seed again. It adds one commit with the files that differ, so a re-run repairs the request.
- **The lab copy has the wrong line endings.** A copy made from a Windows checkout can carry CRLF into the seeds. Check the copy before you seed.
- **`acquire_runner_checks.yml` fails on a secret.** Until `intake_credential.yml` (stage 6) and `acquire_pull_secret.yml` (stage 7) have run, that is the expected result. Do not try to fix it here.
- **A job asks for the runner and nothing happens.** That is correct on an unprotected branch. Only protected `main` reaches acquire01's runner.
- **A check run fails oddly near 02:00 UTC.** Keep to the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows). The checks create and delete test branches, and a nightly pipeline starting mid-run could overlap them.
- **The checks leave pipelines in the project's history.** That is expected. Only the test branches are deleted.
