# Stage 4: The vetting hosts, their GitLab and target A's manifest

## What this stage builds

Two hosts in the vetting enclave, and the first things on them.
- **vet-git01** at 10.77.0.130: GitLab CE and its runner. It has no uplink at all.
- **vet-store01** at 10.77.0.131: a host with a 200 GB data disk that Nexus will use in stage 6. It has no uplink either.
- On vet-git01's GitLab, the `supply-chain` group with its `catalog`, `manifests` and `bundles` projects. Target A's manifest is there, checked by the catalog's validators.

It builds win 1, [Write down what we run](../01-overview/03-small-wins.md#win-1-write-down-what-we-run): one reviewed list of versions, with its dependencies checked. The isolated hosts also prepare wins 3 and 4, where content is sent in and checked again.

Time: a PXE install took about 80 seconds in the as-built notes, measured on target A's hosts. GitLab's first boot takes 5 to 10 minutes, and it answers about 3 minutes after any later start. The rest is not measured.

## Before you start

- Stage 3 is done: acquire01 is up and its checks pass.
- **Windows PowerShell** to create the two VMs in [step 6](../../lab/README.md#6-vetting-enclave-hosts-windows-then-the-vm).
- **The PXE VM** for every playbook, in `~/supply-chain`. [Step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm) needs the PXE VM's internet, because it copies images from upstream.
- No vendor account is needed. Secrets, such as GitLab's root password, are made on first use in the lab secrets folder on the PXE VM. Back that folder up yourself, because the repo holds none of them.
- RAM: this stage adds 13 GB, 7 for vet-git01 and 6 for vet-store01. Both start at their run size, so neither needs `-ApplyRunMemory`.

## Steps

1. [Step 6](../../lab/README.md#6-vetting-enclave-hosts-windows-then-the-vm) runs on Windows, then on the PXE VM. It creates vet-git01 and vet-store01, then runs `isolated.yml`.
   - Why no uplink NIC at all: a NIC left unplugged could be plugged in by mistake. With none, there is nothing to plug in. The PXE DHCP also gives no router and no DNS.
   - Why the data disk sits on SCSI slot 1: the guest's `sdX` names can swap between boots. Day-1 formats it only if it is empty and exactly 200 GiB. It never reformats a disk that already holds a filesystem.
   - dmz-git01 and the target A hosts are in the `isolated` group, but they do not exist yet. Add `--limit vetting`, or `isolated.yml` waits up to 30 minutes for each missing host and then fails.

2. [Step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm) runs on the PXE VM. It copies the bootstrap images, installs GitLab and its runner, and checks them.
   - Why a bootstrap exception: GitLab has to exist before the chain that would deliver it. The images are copied once from upstream into the lab registry, and pulled from there by digest. The list is recorded in the inventory.
   - `gitlab.yml` pulls `catalog_tools` and `release_tools` from the lab registry by digest, and fails if either is missing. So two builds must come before it. [Step 8](../../lab/README.md#8-target-as-manifest-validated-in-the-enclave-vm) describes the `catalog_tools` build, and the README's order puts it after this item. This guide moves it up, and adds the `release_tools` build, which the README has no step for yet ([#201](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/201)).
   - Run these in this order, from first to last:

     ```bash
     # on the PXE VM, in ~/supply-chain
     lab/run-tools.sh ansible-playbook lab/playbooks/bootstrap_images.yml
     lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=catalog_tools   # stops at its pin check and prints a digest
     lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=release_tools   # the same
     # Now pin both digests on Windows and copy the lab again (see below). Then:
     lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit vet-git01
     lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_checks.yml --limit vet-git01
     ```

   - Each build stops at its pin check and prints a digest. Pin both digests as the next item describes, then copy again as in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows), and only then run `gitlab.yml`.
   - The `--limit vet-git01` matters. dmz-git01 is in the same inventory group and does not exist until stage 5. A run without the limit waits 10 minutes for it.
   - Never run these playbooks with `-vvv`. At that level Ansible prints the API token in each request.
   - To open GitLab in a browser, tunnel through the PXE VM as the step shows. The lab switch is private, so Windows has no direct route.

3. [Step 8](../../lab/README.md#8-target-as-manifest-validated-in-the-enclave-vm) runs on the PXE VM. It builds the validators' image and seeds the catalog and target A's manifest as merge requests. It also proves a bad manifest cannot merge.
   - Why the validators come from the reviewed catalog: a copy kept in `manifests` could drift from it.
   - `built_images.yml` tags each image by a hash of its build inputs. Builds are not reproducible, so a clean registry gives a new digest, and the play stops at its pin check. It prints the digest to pin.
   - You already built `catalog_tools` and `release_tools` before `gitlab.yml`, so this run finds them in the registry. Name an image with `-e built_image=<name>`. Without it the play loops over every built image, and later stages build the rest.
   - To pin a printed digest, edit `bootstrap_built_images` in `lab/inventory/group_vars/all.yml` on Windows, in your checkout. Then repeat the copy in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) and run the playbook again. An edit made only on the VM is lost at the next copy.
   - Once the pin is in, the image is in the registry, so the play does not build it again.
   - Add `--limit vet-git01` to `gitlab.yml` and `gitlab_seed.yml` here too, for the same dmz-git01 reason.
   - `-e gitlab_seed_merge=true` merges the seed merge requests for you. Without it, the playbook only opens them, so a person can review and merge.
   - **The seed play does more than the two projects this stage needs.** It seeds every vet-git01 project that has no seed yet, in the order catalog, manifests, intake, vetting, release. The play has no switch to skip a project that is not seeded yet. `gitlab_seed_update` only picks among projects that already have a seed.
   - Each merge waits for that project's pipeline. The intake, vetting and release pipelines need tool images and variables that stages 6, 7 and 10 make. Their merge requests cannot pass yet.
   - So expect the play to stop at the intake project, after it has merged catalog and manifests. This comes from reading the play. It was not run on a fresh build for this guide.
   - If it stops there, check that catalog and manifests merged, then run `manifest_checks.yml`. The intake merge request stays open. A later run of the same play adds a commit to it instead of making a new one. [Stage 6](06-store-and-first-drop.md), [stage 7](07-openshift-and-vetting.md) and [stage 10](10-promote-bundle-import.md) rely on that.

## What you should see

- **[Step 6](../../lab/README.md#6-vetting-enclave-hosts-windows-then-the-vm):** `isolated.yml` passes for both hosts: one NIC only, no default route, and `quay.io` and 1.1.1.1:443 both unreachable. A second run reports `changed=0`.
- **[Step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm):** `gitlab_checks.yml` passes the story's acceptance criteria. The services run the pinned digests, and the certificate is the lab CA's. A direct commit to `main` is refused, and the runner takes a job offline. A second run of `gitlab.yml` reports `changed=0`.
- **[Step 8](../../lab/README.md#8-target-as-manifest-validated-in-the-enclave-vm):** `manifest_checks.yml` passes. Three test merge requests fail with `UNKNOWN_ID`, `MISSING_REQUIRES` and `PINNED_NOT_IN_CATALOG`, and none can merge.

The checks leave `main` unchanged. They do leave a few traces: closed merge requests, pipeline records and the `vet-dev` account.

## Compare with the lab as built

Compare vet-git01's GitLab with the lab as built. Capture your build first. Run [step 30](../../lab/README.md#30-the-gitlab-snapshot-pc-f1-s1-vm) for the GitLab files. Run [step 31](../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) for the host files, in the order [stage 12](12-record-and-compare.md#steps) item 1 gives. Below, "your GitLab folder" and "your capture folder" are the two folders that item names. Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). The GitLab snapshot holds each project as files, so compare shapes: the same files, branches, runners and settings. Commit ids, ids and times will differ (see the [expected differences](12-record-and-compare.md#expected-differences)).

- **The GitLab itself.** In `snapshots/2026-12-04/gitlab/vet-git01/`, read `instance.yaml` for the version and `group.yaml` for the group. Read the same two files in your GitLab folder's `vet-git01/`. Check that your GitLab version matches and that your group is `supply-chain`.
- **The projects.** The folder has one folder for each project. Check that yours has `catalog`, `manifests`, `bundles`, `intake`, `vetting`, `promotions` and `release` once their stages are done. Their `refs.yaml` files list the branches.
- **Target A's manifest.** Compare `snapshots/2026-12-04/gitlab/vet-git01/manifests/tree/target-a.yaml` and `snapshots/2026-12-04/gitlab/vet-git01/manifests/tree/lockfiles/target-a.resolved.yaml` with the same files in your GitLab folder, under `vet-git01/manifests/tree/`. Run `diff` on each pair. The manifest should match. The lock file likely differs if your acquire run found newer packages.
- **The runners.** `snapshots/2026-12-04/gitlab/vet-git01/runners.yaml` lists each runner's tags and projects. Check your runners have the same tags. Compare it with `diff snapshots/2026-12-04/gitlab/vet-git01/runners.yaml <your GitLab folder>/vet-git01/runners.yaml`, and read tags, not ids.
- **The host files.** `gitlab.rb` and the runner `config.toml` files sit under `files/var/lib/` in the lab's `hosts/vet-git01/`. Compare that folder with yours. Run this in Git Bash from the repo root:

  ```bash
  diff -r snapshots/2026-12-04/lab/hosts/vet-git01/files/var/lib .as-built/<your-stamp>/hosts/vet-git01/files/var/lib
  ```

## If it goes wrong

- **A host with no `--limit` waits and fails.** dmz-git01 and target A are in the inventory before they exist. Limit each run to the hosts you have built.
- **`gitlab.yml` fails on a missing image in [step 7](../../lab/README.md#7-gitlab-ce-and-its-runner-on-vet-git01-vm).** `catalog_tools` or `release_tools` is not in the lab registry yet, or its digest is not pinned. Build and pin both, copy again, and re-run.
- **GitLab does not answer right after install or reboot.** The first boot takes 5 to 10 minutes. Later starts take about 3 minutes, and the checks wait for the sign-in page.
- **`gitlab_seed.yml` stops at the intake project.** That is expected here. Its pipeline needs an image variable that stage 6 makes. Catalog and manifests are already merged, so go on to `manifest_checks.yml`.
- **`built_images.yml` stops at "pinned".** This is expected on a clean lab. Pin the digest it prints in your Windows checkout, copy `lab/` again, and re-run.
- **`isolated.yml` stops at the data disk.** It will not touch a disk that is not exactly the expected empty size. The inventory names the disk by its SCSI slot, not by `sdX`.
- **Seed merge requests carry the wrong files.** The copy in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows) replaces the lab copy on purpose. Extracting over an old copy once made `gitlab_seed.yml` open two wrong merge requests. Re-copy from the branch you mean.
- **A check fails and you need the background.** [Page 01](../03-as-built/01-control-plane.md) says what the catalog and manifest checks prove, and why.
- **Quiet windows.** The hourly and nightly jobs do not exist yet, so none blocks you now. They start in later stages. If you re-run these steps on a lab that already has them, avoid every window in [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows).
