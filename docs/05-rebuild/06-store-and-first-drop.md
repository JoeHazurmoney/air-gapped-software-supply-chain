# Stage 6: Nexus, the intake, the telemetry exception and the first drop

## What this stage builds

This stage gives the vetting enclave its store and its one door. It adds Nexus and the write-only intake on `vet-store01`. It then sends the first real drops across from the DMZ. Last, it adds the job on `vet-git01` that checks each drop and loads it into quarantine.

It serves two wins from [page 10](../01-overview/03-small-wins.md):

- [Send it through one door](../01-overview/03-small-wins.md#win-3-send-it-through-one-door). Only whole, sealed drops enter, through an upload-only gateway.
- [Fetch it automatically](../01-overview/03-small-wins.md#win-2-fetch-it-automatically). The first drops show the acquire pipeline from stage 5 doing real work.

Time: the stage is measured in hours, not minutes. The first drop checks take a few hours. The intake checks take about 90 minutes to two hours. A first run with an empty ledger sends about 12 GiB. The Nexus deploy alone was not timed on a first build.

## Before you start

- Finish [stage 5](05-dmz-gitlab.md). The DMZ GitLab and the acquire runner must be up, because the drops come from them.
- Use the PXE VM for every playbook, from the lab copy that stage 2 made. Copy it again after any edit on Windows.
- Nexus Community Edition must upload telemetry to Sonatype or it goes read-only after 30 days. Read the [telemetry section](../../lab/README.md#home-lab-only-exception-nexus-telemetry-proxy-33) before you run `nexus.yml`.
- `nexus.yml` also accepts Sonatype's mandatory telemetry notice for you when the telemetry switch is on. The lab's owner made that call for the proof of concept. Your team should make its own.
- No new account or file is needed. The playbooks make the Nexus passwords and the secrets key in the lab secrets folder on the PXE VM. Back that folder up.

## Steps

1. On the PXE VM, deploy Nexus with the first half of [step 11](../../lab/README.md#11-nexus-and-the-intake-on-vet-store01-vm): `bootstrap_images.yml`, `nexus.yml` and `nexus_checks.yml`.
   - The images were already copied in stage 4, so `bootstrap_images.yml` changes nothing. Run it anyway to be sure.
   - Add `--limit vet-store01` to `nexus.yml`. It runs on every Nexus host, and target A's store does not exist until stage 8.
   - The checks prove that Nexus publishes no host port and that anonymous access is off. They also prove that the upload-only gateway accepts one write and refuses everything else.
2. Give the DMZ its way in with the second half of [step 11](../../lab/README.md#11-nexus-and-the-intake-on-vet-store01-vm): `intake_credential.yml`, then `intake_reach_checks.yml`.
   - The credential is the only change made in the DMZ. It goes into four variables on the acquire project. The password is scoped so only the drop jobs get it.
   - The reach check uploads a 1 KB file from a throwaway job container, then deletes it.
3. Set up the home-lab-only telemetry proxy, from [the telemetry section](../../lab/README.md#home-lab-only-exception-nexus-telemetry-proxy-33). Run `telemetry_proxy.yml`, then `telemetry_proxy_checks.yml`.
   - This is a home-lab-only exception. A production enclave must not copy it. Production should run Nexus Pro under air-gapped terms that Sonatype has confirmed in writing.
   - The proxy lets Nexus open tunnels to two Sonatype hosts on port 443 and nothing else. The hosts still have no uplink and no default route.
   - `nexus.yml` already set Nexus's side of the proxy in item 1. If the checks complain, run `nexus.yml --limit vet-store01` again.
4. Send the first drops with [step 12](../../lab/README.md#12-the-drop-p1-f2-s5-one-drop-per-kind-from-p1-f2-s8-vm). Run `acquire_drop_checks.yml` on the PXE VM. It plays six kinds of drop with `RESEND=all`, so the empty ledger cannot hide a kind.
   - One kind needs a secret from stage 7. The `acquire-ocp` job fails with `NO_PULL_SECRET` until `acquire_pull_secret.yml` has run, and the playbook asserts that every job passes.
   - To get a green run now, do item 1 of [stage 7](07-openshift-and-vetting.md) first. It puts the Red Hat auth file in place and runs `acquire_pull_secret.yml`. That adds about 5 GiB of OpenShift content.
   - Or run it as is. The other five kinds still seal, and the playbook fails at its check 1. Then re-run it after stage 7 for the full result.
   - A drop is one folder in the intake, sealed by uploading `SHA256SUMS` last. The checks confirm every file's hash and that a retry gets a 409.
   - `acquire_changed_checks.yml` in the same step proves the ledger. Its third check needs a real catalog change and someone to approve the merge, so it runs in two passes. You can leave it for later. Its second check asserts that `acquire-ocp` seals a drop, which cannot happen before stage 7.
5. Read [Running the checks together](../../lab/README.md#running-the-checks-together) before you run any more checks. It lists three timing traps that make good checks fail.
6. Add the vetting-side intake job with [step 13](../../lab/README.md#13-the-vetting-side-intake-job-p1-f3-s2-vm). First build and pin its image, which the README does not list. Then run `nexus.yml` (again with `--limit vet-store01`), `intake_logger.yml`, `intake_job.yml` and the `gitlab_seed.yml` update for the intake project. Then prove the intake with the pass test in the last bullet.
   - **Build and pin first.** `intake_job.yml` pulls the `intake_tools` image by its pinned digest, and a new registry has no such image. Run `built_images.yml -e built_image=intake_tools`. It stops at its pin check and prints a digest. Pin it in `lab/inventory/group_vars/all.yml` on Windows, copy the lab again, and go on. It is the same pattern as in [stage 4](04-vetting-gitlab.md).
   - **The seed play may stop again.** It seeds every vet-git01 project that has no seed yet, and [stage 4](04-vetting-gitlab.md) left intake unseeded. This run should merge the intake project. It then reaches the vetting project, whose pipeline needs the image that stage 7 builds, so it may stop there. The intake is done by then. The vetting merge request stays open for stage 7.
   - The seed command carries `-e gitlab_seed_merge=true`, so the play merges its own request, as `root`, after the request's pipeline passes. Nobody needs to merge it by hand.
   - The hourly job loads every sealed drop into quarantine and deletes the intake copy. A drop that fails any check gets a `rejected` record and stays for review.
   - The drops from item 4 are already waiting. A full set of drops is about 12 GiB. vet-store01's Nexus disk is 200 GB, so check free space.
   - Add `-e intake_schedule_active=false` to `intake_job.yml` if you want the schedule off while you work.
   - **The pass test for a fresh build.** Skip `intake_drop_checks.yml`, because it expects the original lab's drops (see the first trap below). Instead, wait for one run of the intake job. It is hourly, or you can start it by hand in the intake project. The stage passes when all three hold. The job's pipeline is green. The `drops` branch of `supply-chain/bundles` holds a `loaded` record for each drop sealed in item 4. No record says `rejected`.

## What you should see

- `nexus_checks.yml`: it ends with `failed=0` on vet-store01.
- `intake_reach_checks.yml`: a 201 for the test upload, and a port table where only the named flows are reachable.
- `telemetry_proxy_checks.yml`: the proxy works for the two Sonatype hosts and refuses everything else.
- `acquire_drop_checks.yml`, with the pull secret in place: every job passes. Every file in each sealed drop has the hash in `SHA256SUMS`. Without it, the pipeline's `acquire-ocp` job shows `ERROR NO_PULL_SECRET`.
- The intake job: do not run `intake_drop_checks.yml` on a fresh build (see the first trap below). Use the pass test at the end of item 6. The intake's own result is a `loaded` record for each drop on the `drops` branch of `supply-chain/bundles`.

## Compare with the lab as built

Compare vet-store01's Nexus and the intake with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

- **Nexus setup.** Compare the folder `snapshots/2026-12-04/lab/nexus/vet-store01/` with your `nexus/vet-store01/`. Each file is one answer from Nexus and its HTTP status. Start with `repositories.json`, `roles.json` and `routing-rules.json`. Use `diff -r -x tasks.json`, because `tasks.json` holds ids and start dates that are always new. Read its task names and schedules by eye.
- **The host.** Compare `snapshots/2026-12-04/lab/hosts/vet-store01/` with your `hosts/vet-store01/`. It holds the Nexus and Caddy container units and the firewall zones.
- **Sizes.** `snapshots/2026-12-04/lab/measured/nexus/vet-store01/blobstores.json` shows the blob store's size and count. It differs on every build, so use it only to see that your store is not empty.
- **The intake ledger.** The `drops` branch of the `bundles` project holds one `loaded` record for each drop. `snapshots/2026-12-04/gitlab/vet-git01/bundles/refs.yaml` lists the branches, and `snapshots/2026-12-04/gitlab/vet-git01/intake/` holds the intake project. Check that yours has the same branches and a `loaded` record for each sealed drop.

## If it goes wrong

- **`intake_drop_checks.yml` expects drops from the original lab.** Its first checks name test drops 78 to 88 and assert exactly which load and which expire. A fresh build has none of them, so those checks cannot pass as written. Skip the playbook and use the pass test at the end of item 6. Each sealed drop from item 4 becomes a `loaded` record on the `drops` branch.
- **Telemetry looks unhealthy for a day.** `lab_health.yml` fails its telemetry check on purpose until Nexus makes its first upload, which may take a day or more.
- **`nexus.yml` tries to deploy to tgta-import01.** You left off `--limit vet-store01`. Target A's host does not exist yet, so the play cannot reach it.
- **The first deploy fails a check, then passes.** On a cold Nexus the first docker use can fail. Run the checks again before you dig.
- **`intake_job.yml` fails to pull `intake_tools`.** The image is not built or its digest is not pinned yet. Do the build and pin at the start of item 6, copy the lab again, and run it again.
- **Check 12c fails with extra blobs.** Nexus's cleanup only marks blobs about an hour old. Do not run `intake_drop_checks.yml` within an hour of `acquire_drop_checks.yml`.
- **A retried acquire job gets 409.** The intake allows each path once. Start a new pipeline instead.
- **`acquire_drop_checks.yml` fails on `acquire-ocp`.** Without the pull secret that is expected. Run `acquire_pull_secret.yml` and play the check again.
- **A checks run collides with a job.** Keep to the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows). Do not run the intake checks across 02:00 UTC, and start them after the nightly window ends at 02:35 UTC.
- **The air gap blocks telemetry.** bootc-airgap's `lab_airgap.yml -e airgap=on` also blocks the proxy. Turn it off again before the 30-day grace ends.
- **You need to back the proxy out.** The telemetry section lists the triggers and the five back-out steps.
