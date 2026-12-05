# Cold read of the rebuild guide

- **Date:** 2026-12-03
- **Commit read:** `d44e0c4`
- **Counts by severity:** 2 blockers, 8 confusing, 6 nits. That is 16 findings in all.

## How this read was done

The reader played an engineer on another team with a bare Windows PC and only this repo. The reader started at `docs/05-rebuild/README.md` and walked stages 1 to 11 in order.

The reader opened every repo file that a stage names or links. The reader did not read `docs/superpowers/`. The reader read nothing outside the repo except the sibling `architecture-bootc-airgap`, where the guide names it. The reader ran no command and logged in to nothing.

This is a read of the text and the files. A "blocker" here means the reader would be stuck on a static reading. No blocker was confirmed by a live run.

Severity words:

- **Blocker:** you would be stuck.
- **Confusing:** you could guess your way past it.
- **Nit:** small, and it does not slow you down.

## What was skipped

- **Stage 12** (`12-record-and-compare.md`) holds a `snapshot-pending` marker. It was skipped, apart from a look at its host-key step, which is noted under F1. The third read, at the end of this page, covered it.
- **Every "Compare with the lab as built" section** holds a `snapshot-pending` marker. All of them were skipped. The third read covered them.
- The step tables below list only the numbered items in each stage's Steps section.

## Stage 1: The PC, Hyper-V, the tools, the accounts and the two repos

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Windows 11 Pro, Hyper-V, group | yes | none | `Get-VM` and `Get-VMSwitch -Name 'Default Switch'` are valid and run on Windows | none |
| 2. Git for Windows | yes | none | `git`, `tar` and `ssh` checks are valid in Git Bash. `.gitattributes` does keep LF | none |
| 3. PowerShell 5.1, Python | partly | `ssh-keygen` on the `PATH`. A container engine, with no install help | `prepare_pxe_vm.py` does need docker or podman. It also calls `ssh-keygen` | F12 |
| 4. Both repos side by side | partly | Clone URLs. GitHub credentials for HTTPS from Git Bash | The pin check matches `lab/fetch-roles.sh`. The fetch URL there is hard-coded and the repo is private | F6 |
| 5. RAM and disk | yes | none | 34 GB of RAM and about 1.1 TB of disk add up. VM files sit under `HyperV\bootc-lab` and `HyperV\supply-chain` | F13 |
| 6. Internet access | yes | none | Matches the downloads the scripts make | none |
| 7. Red Hat pull secret | partly | How to get the service account. The file format | `acquire_pull_secret.yml` reads `rh-registry-auth.json` from the lab secrets folder | F5 |
| 8. Access to both repos | partly | Who grants access. Which repo to clone | Not a command. The page says it names no repo | F6 |

## Stage 2: The provisioning VM and the lab copy

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 1, build the PXE VM | yes | none | `-MemoryGB`, `-Cpu` and `-DiskGB` exist on `New-BootcLabPxeServer.ps1`. `prepare_pxe_vm.py` and `Get-BootcLabPxeIp.ps1` match | F14 |
| 2. Step 2, copy the lab | yes | none | The `tar` to `ssh` copy matches the README. `fetch-roles.sh` pins commit `a00a794...`, which exists in the sibling repo | F6 |
| 3. Step 3, register hosts | yes | none | `pxe_hosts.yml` and `pxe_servers.yml` list all seven hosts. Run in `~/supply-chain` on the PXE VM | none |

## Stage 3: The DMZ acquire host

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 4, create acquire01 | yes | none | `New-SupplyChainVm.ps1` has the acquire01 preset. `-ConnectUplink` and `-ApplyRunMemory` behave as the page says | none |
| 2. Step 5, day 1 and checks | yes | none | `acquire.yml` has the `uplink` tag, the 1800 second SSH wait and the quay.io check. Run on the PXE VM | F15 |

## Stage 4: The vetting hosts, their GitLab and target A's manifest

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 6, create the hosts, `isolated.yml` | yes | none | Presets match. `isolated.yml` has the 1800 second wait and the data disk check | none |
| 2. Step 7, bootstrap images and GitLab | partly | The page does not repeat that `bootstrap_images.yml` runs first | `gitlab.yml` has a 600 second wait. It checks that the catalog and release tool images exist. The guide moves the builds ahead of `gitlab.yml` | F9 |
| 3. Step 8, build, seed, prove | partly | Why the seed may fail. How to resume | `gitlab_seed.yml --limit vet-git01` seeds every project in `gitlab_seeds`, not two. `manifest_checks.yml` needs no limit | F3 |

## Stage 5: The DMZ GitLab and the acquire runner

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Create dmz-git01 | yes | none | Matches `New-SupplyChainVm.ps1`. The host is in `pxe_servers.yml` | none |
| 2. Rest of step 9 | yes | none | `isolated.yml`, `gitlab.yml`, `gitlab_seed.yml` and `gitlab_checks.yml` all take `--limit dmz-git01`. The seed already covers two projects | F8 |
| 3. Build the acquire image, seed acquire | partly | The seed was already done in item 2 | `built_images.yml` is valid. `host_vars/dmz-git01.yml` lists `catalog` and `acquire`, so the second seed only updates | F8 |
| 4. Register the runner and check | yes | none | `acquire_runner_checks.yml` task names match the page | none |

## Stage 6: Nexus, the intake, the telemetry exception and the first drop

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Deploy Nexus | yes | none | `bootstrap_images.yml`, `nexus.yml` and `nexus_checks.yml` match step 11 | none |
| 2. Give the DMZ its way in | yes | none | `intake_credential.yml` and `intake_reach_checks.yml` match step 11 | none |
| 3. Telemetry proxy | yes | none | `nexus.yml` acknowledges telemetry when `lab_telemetry_proxy` is true. The proxy is Squid on the PXE VM | none |
| 4. First drops | partly | What a good result looks like on a fresh build | `acquire_drop_checks.yml` runs on the PXE VM. It needs the vetting job from stage 7 for a green run | F10 |
| 5. Running the checks together | yes | none | Reading only | none |
| 6. Vetting-side intake job | partly | Build and pin `intake_tools` first | `intake_job.yml` pulls `intake_tools` by its pinned digest. No page tells you to build it | F4 |

## Stage 7: OpenShift content and the vetting job

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. OpenShift image and pull secret | partly | The pull secret, from stage 1 | The `acquire_pull_secret.yml` path matches `lab_secrets_dir`. The file must sit in `~/bootc/lab/.lab-secrets/` | F5 |
| 2. Refresh the acquire project, prove the job | yes | none | Matches step 14 | none |
| 3. Build `vet_tools` and pin it | yes | none | Matches step 15. Pin in `all.yml`, copy again | none |
| 4. Vetting project and job | yes | none | `gitlab.yml --limit vet-git01` then `vetting_job.yml`, as in step 15 | none |
| 5. Seed the vetting project | yes | none | Uses `gitlab_seed_update` with no merge flag. It only opens an MR | none |
| 6. Turn the schedule on | yes | none | `vetting_job.yml -e vetting_schedule_active=true` matches step 15 | none |

## Stage 8: Target A's hosts, the package pilot, the media and the store

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 16, create the first two target hosts | yes | none | Matches `New-SupplyChainVm.ps1` | none |
| 2. Check the new hosts | yes | none | `isolated.yml --limit target_a`, then all hosts | none |
| 3. Step 17, package-mode pilot | yes | none | The page renumbers the step's own list as items 1 to 7 | none |
| 4. Step 18, transfer media | no | The SSH host-key file `known_hosts_windows` | `Move-TransferMedia.ps1` uses `StrictHostKeyChecking=yes` with that file. Nothing in the repo or the guide makes it | F1 |
| 5. Step 19, target A's store | yes | none | Matches the README. The guide skips the `--check` run and the vet-store01 check, and says so | F16 |

## Stage 9: The enclave firewall and one run end to end

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 20, the firewall | yes | none | `enclave_firewall.yml` needs `firewalld` in the image. Stage 1 item 4 already ties the bootc-airgap checkout to the pinned commit | none |
| 2. Step 21, one run end to end | no | A real catalog change that the reader can make | `e2e_acquire.yml` needs `e2e_change_files` and `e2e_change_title`. The vars file path `/work/.e2e-vars.yml` is right for the container | F2 |

## Stage 10: Promotion, the media write and the import

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 22, promotion | yes | none | Order matches `promotion_job.yml`. `gitlab_checks.yml` makes `vet-dev` | none |
| 2. Release setup | yes | none | Matches the headers of `release_job.yml` and `bundle_job.yml`. The release README anchors exist | F11 |
| 3. Step 23, media write | partly | The host-key file from stage 8 | `Move-TransferMedia.ps1` needs `-PxeLabDir '~/supply-chain'`. It uses the same SSH check | F1 |
| 4. Step 24, import station | yes | none | `import_station.yml` and `import_station_checks.yml` tags match | none |

## Stage 11: The three pilots, OpenShift serving and the Gate 1 walk

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Step 25, dnf pilot | partly | A way to know your bundle has the right builds | `pilot_dnf.yml` and `pilot_dnf_checks.yml` tags match. The advisory id in `package_mode.yml` is `ALSA-2026:100744` | F7 |
| 2. Step 26, container pilot | yes | none | `pilot_podman_checks.yml` reads the digest from the bundle | none |
| 3. Step 27, bootc upgrade | partly | How to get a bundle with two builds | `pilot_bootc.yml` and `pilot_bootc_checks.yml` tags match | F7 |
| 4. Step 28, OpenShift load | partly | A bundle with an OpenShift archive | `ocp_load_checks.yml` tags match. The runbook exists | F7 |
| 5. Step 29, Gate 1 walk | yes | none | `gate1_trace.yml` takes `trace_file` and `trace_bootc`. The runbook exists | none |

## Findings

**F1. Blocker. Stage 8 item 4, and stage 10 item 3.** `Move-TransferMedia.ps1` runs SSH with `StrictHostKeyChecking=yes`. It reads a file named `known_hosts_windows` in the bootc-airgap lab secrets folder. Nothing in this repo, the guide or the sibling repo makes that file. `Start-Lab.ps1 -RecordPxeHostKey` adds the alias only if the PXE VM's key matches a fingerprint typed into `LabCommon.ps1`. A new PXE VM has a different key, so the script stops. The same step appears in stage 12 item 2. Fix: add a first-contact step that records the key of your own PXE VM. Also let the fingerprint come from a setting, or record it when the PXE VM is built.

**Resolution:** issue #194 (lab code). Fixed in [stage 8](../08-target-a-and-media.md) item 4, with a pointer from stages 10 and 12. The guide now has a first-contact step that records the reader's own PXE VM key in known_hosts_windows. It uses the lab key and `BatchMode=yes`. `Start-Lab.ps1 -RecordPxeHostKey` and the fixed fingerprint in `LabCommon.ps1` are lab code and are unchanged.

**F2. Blocker. Stage 9 item 2.** The end-to-end run needs one real catalog change. The guide says to pick a small one, such as a pin move. It does not say which pin, what its new value is, or how to keep the sizing files in step. A reader who changes nothing has no change to merge. Fix: give one ready-made change, as a patch file or a short recipe. Or add a flag that runs the preflight and Phase B and C with no new change.

**Resolution:** issue #195 (lab code). Fixed in [stage 9](../09-firewall-and-end-to-end.md) with a recipe. It uses parts 1 to 5 of section A in `catalog/CHANGING.md` on the OpenShift operators pin. Every edited file is listed in `e2e_change_files`. The new index value is not printed, because it changes over time. The missing no-change mode in `e2e_acquire.yml` is lab code.

**F3. Confusing. Stage 4 item 3.** `gitlab_seed.yml --limit vet-git01 -e gitlab_seed_merge=true` seeds every project listed for vet-git01. That is catalog, manifests, bundles, intake, vetting and release, not two. The intake, vetting and release pipelines need tool images that stages 6 and 7 build later. Those projects must pass their pipeline before they merge. The play will probably stop at intake. This was read, not run. Fix: seed only the two projects this stage needs, with `gitlab_seed_update` or a per-project flag. Say which projects the rest of the list leaves for later.

**Resolution:** issue #196 (lab code). Fixed in [stage 4](../04-vetting-gitlab.md), with follow-ons in stages 6, 7 and 10. The finding was partly wrong: the list has five projects (catalog, manifests, intake, vetting, release), not six. The guide now says what the play seeds and where it probably stops. The missing per-project switch in `gitlab_seed.yml` is lab code.

**F4. Confusing. Stage 6 item 6.** `intake_job.yml` pulls the `intake_tools` image by its pinned digest. Neither the page nor README step 13 says to run `built_images.yml -e built_image=intake_tools` and pin the digest first. On a new registry the pull fails. Stages 4 and 7 show the pattern, so a reader could guess. Fix: add the build and pin as the first command of this item.

**Resolution:** fixed in [stage 6](../06-store-and-first-drop.md) item 6. The cause is tracked in #198 (a clean registry's digest against the pin check). The build and pin of `intake_tools` now come first, and a matching bullet is under If it goes wrong.

**F5. Confusing. Stage 1 item 7, and stage 7 item 1.** The guide says to get a Red Hat registry service account, but not how. It does not link the Red Hat page. It does not say what the file `rh-registry-auth.json` holds. The path is right: `~/bootc/lab/.lab-secrets/rh-registry-auth.json`. Stage 1 only says "the lab secrets folder". Fix: link the Red Hat page and show the file's shape with fake values. Also write the full path in stage 1.

**Resolution:** fixed in [stage 1](../01-bare-pc.md) item 7 and [stage 7](../07-openshift-and-vetting.md). Stage 1 says what the file is, links the Red Hat registry service accounts page and gives the full path. Stage 7 shows the file's shape with a fake value and a `BatchMode=yes` copy command that uses the lab key.

**F6. Confusing. Stage 1 items 4 and 8, and stage 2 item 2.** `lab/fetch-roles.sh` fetches from a fixed GitHub address over HTTPS. The repo is private. The guide says only "ask whoever shared this guide for access". It gives no clone URLs. It does not say that Git Bash needs a stored GitHub login or a token for the fetch. Fix: name both repos and their URLs, and say how to sign in from Git Bash.

**Resolution:** fixed in [stage 1](../01-bare-pc.md) items 4 and 8 and [stage 2](../02-provisioning-vm.md) item 2. Stage 1 item 8 now gives both clone addresses, after the owner named this repo as the source (2026-12-04). The pages say both repos are private and need read access from whoever shared the guide. They also say what `lab/fetch-roles.sh` needs: a GitHub sign-in in Git Bash.

**F7. Confusing. Stage 11 items 1, 3 and 4.** Each pilot needs a bundle with certain content. The dnf runner install needs `tar`. The bootc upgrade needs two builds of `almalinux-bootc-10.3`. The OpenShift load needs an archive. The page says so but gives no way to check your bundle or to make one that fits. Fix: name the catalog entries that give each item. Add a one-line check you can run on the imported bundle.

**Resolution:** partly fixed in [stage 11](../11-pilots-and-gate-1.md). Not done: a one-line check against a live bundle. The page names the catalog entries and strings and gives four `grep` lines with their counts. It says to read the lock or `resolved.yaml` for the bundle itself. No one-line check against a live bundle was tried.

**F8. Confusing. Stage 5 items 2 and 3.** Item 2 runs `gitlab_seed.yml --limit dmz-git01`. `host_vars/dmz-git01.yml` lists both `catalog` and `acquire`, so this already seeds acquire. Item 3 says the acquire seed "comes after the build". The acquire project does not need its pipeline to pass, so nothing breaks. The page still misleads. Fix: say that item 2 seeds both, and that item 3 is a refresh.

**Resolution:** fixed in [stage 5](../05-dmz-gitlab.md) items 2 and 3. Item 2 says the run seeds both projects, and item 3 is now a refresh.

**F9. Confusing. Stage 4 item 2.** The page says to run `built_images.yml` before `gitlab.yml`. It does not repeat that `bootstrap_images.yml` still runs first, which the README says. The guide's order also differs from the README's order. Fix: list the commands in the order to run them, from first to last, in one block.

**Resolution:** fixed in [stage 4](../04-vetting-gitlab.md) item 2. The README's order and gaps are tracked in #201. One command block now lists the order from first to last, starting with `bootstrap_images.yml`.

**F10. Confusing. Stage 6 item 4.** The page's "If it goes wrong" says `intake_drop_checks.yml` expects the original lab's drops 78 to 88. So it cannot pass as written on a new build. This is honest. But it leaves no pass test for the stage. Fix: say which checks must pass on a new build and which to skip. Or make the check take the drop numbers from the ledger.

**Resolution:** issue #197 (lab code). Fixed in [stage 6](../06-store-and-first-drop.md): item 6 now has a pass test from the `drops` ledger. The checks section says to skip `intake_drop_checks.yml` on a fresh build. The hard-coded drop numbers in that playbook are lab code.

**F11. Nit. Stage 10 item 2.** The first release setup command builds `release_tools`. Stage 4 already built and pinned it. Re-running only wastes time. Fix: say "already done in stage 4, skip if pinned".

**Resolution:** fixed in [stage 10](../10-promote-bundle-import.md) item 2. The page says `release_tools` is already built in stage 4, so skip it if the pin is in place.

**F12. Nit. Stage 1 item 3.** The checks cover `py` and `docker`, but not `ssh-keygen`, which `prepare_pxe_vm.py` calls. The page gives no help to install Docker or Podman. Fix: add `ssh-keygen -?` to the checks, and link an install page.

**Resolution:** fixed in [stage 1](../01-bare-pc.md) item 3. It adds `ssh-keygen -?` to the checks and links the Docker Desktop and Podman install pages.

**F13. Nit. Stage 1 item 5.** The page says VM files go under `C:\Users\<user>\HyperV\`. They go under `HyperV\bootc-lab` and `HyperV\supply-chain`. Fix: name the two folders.

**Resolution:** fixed in [stage 1](../01-bare-pc.md) item 5. It names `HyperV\bootc-lab` and `HyperV\supply-chain`.

**F14. Nit. Stage 2 item 1.** The copy step in item 2 needs the PXE VM's address in a shell variable. The page only implies where it comes from. Fix: say "use the address that step 1 printed".

**Resolution:** fixed in [stage 2](../02-provisioning-vm.md) item 1. The finding was partly wrong: README step 2 works out the address itself. So item 2 needs none from the reader. The page now says that. The address in item 1 is the uplink address the second script printed.

**F15. Nit. Stage 3 item 2.** The page says a PXE install takes about 80 seconds. A comment in `acquire.yml` says 10 to 20 minutes. The play waits up to 30 minutes, so nothing breaks. Fix: give both, and say which one to expect.

**Resolution:** fixed in [stage 3](../03-acquire-host.md). The time line gives both figures, and the step says to allow up to 20 minutes.

**F16. Nit. Stage 8 item 5.** The guide tells you to skip the README's `--check` run and the vet-store01 check. It says so on the page, so this is only a note. Fix: none needed. Keep the explanation next to the skip.

**Resolution:** closed: no change. The page already says why it skips the README's check-mode run and the vet-store01 check. So the finding asked for nothing.

## Second read: stages 8 to 10

Date: 2026-12-03. Commit read: 52fc9b2.

Counts by severity: 1 blocker, 9 confusing, 10 nits. That is 20 findings.

I read this as an engineer on another team. I used only the repo, plus the sibling bootc-airgap checkout where the guide names it. I ran nothing and logged in nowhere. "Command check" means I compared each command with the script or playbook it calls.

### Stage 8: Target A's hosts, the pilot, the media and the store

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Create tgta-import01, then tgta-pilot02 | Yes | No signal for "installed and rebooted" | Matches README step 16 and New-SupplyChainVm.ps1 | S2-F11 |
| 2. Check hosts with isolated.yml, then the NIC check | Partly | tgta-pilot01 does not exist yet | Playbook and limit match the README. The limit includes a host that is not built | S2-F2 |
| 3. Package pilot, items 1 to 7 of README step 17 | Yes | PXE VM internet, sudo and the acquire-tools image are not named. The first Nexus upload has not happened | Matches README step 17, pilot-install-repo.sh and package_pilot_media.yml | S2-F4, S2-F12 |
| 4. Transfer media and the PXE host-key step | Partly | A second channel for the fingerprint. The README does not document the step | The ssh options match Get-PxeSshArgs in LabCommon.ps1. Move-TransferMedia.ps1 usage matches | S2-F3, S2-F5, S2-F13 |
| 5. Target A's store | Yes | "Fresh lab copy" is not said | Matches README step 19 and the playbooks | S2-F14 |

### Stage 9: The enclave firewall and one run end to end

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Enclave firewall | Yes | No way to check that an installed host has firewalld | Matches README step 20, enclave_firewall.yml and enclave_checks.yml | S2-F15 |
| 2. The change recipe and the end-to-end run | No | The edit to the pinned index digest in acquire_ocp_checks.yml. The Red Hat auth file path. The right section of `CHANGING.md` | The vars file path, the nohup line and the preflight default match e2e_acquire.yml. The recipe does not match what the run needs | S2-F1, S2-F6, S2-F7, S2-F8, S2-F16, S2-F17 |

### Stage 10: Promotion, the media write and the import

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Promotion | Yes | The approver list is not named. The OpenShift block is not linked | Matches README step 22 | S2-F10, S2-F20 |
| 2. Release setup | Yes | Where the bundle name comes from | Order matches the headers of release_job.yml and bundle_job.yml | S2-F18 |
| 3. Write a bundle to the media | Yes | None that blocks | Matches README step 23. The -PxeLabDir advice conflicts with stage 8 | S2-F5, S2-F19 |
| 4. Import station and the real import | Partly | `ssh -t`, which host to run from, and whether the PXE VM can resolve tgta-import01 | Playbooks and tags match README step 24. The import command is shortened | S2-F9 |

### Findings

1. **S2-F1. Blocker. Stage 9, item 2.** The recipe never says to edit the pinned index digest in `lab/playbooks/acquire_ocp_checks.yml`. That file holds the old digest in `__isc_catalog`, at line 47. The Phase C check s6-ocp asserts against it. With a new pin, Phase C fails hours into the run. The task uses `no_log`, so the message is hidden. A reader would be stuck. Fix: add a part that edits that digest in step with the entry. Say that `e2e_phases=[C]` re-runs only Phase C after a miss.

   **Resolution:** Cause is lab code: `lab/playbooks/acquire_ocp_checks.yml` hard-codes the index digest in `__isc_catalog`, and the guide cannot change that (issue #202). Confirmed against the code: line 47 holds the old digest, and the s6-ocp assert reads it at line 257. Worked around in [stage 9](../09-firewall-and-end-to-end.md) item 2. Part 2 now says to edit that digest by hand, in step with the entry and `catalog/sizing/candidates.yaml`. It also gives the tag-less form. A new If it goes wrong bullet covers a Phase C stop at s6-ocp. The finding's fix for a miss was wrong. `e2e_phases=[C]` still runs the preflight. After Phase A the preflight fails on the open import MR and on the drift check. The page says to run `acquire_ocp_checks.yml` alone instead.

2. **S2-F2. Confusing. Stage 8, item 2.** The check says `isolated.yml --limit target_a`, then all of `isolated`. Both include tgta-pilot01, which item 3 builds later. The play waits up to 30 minutes for a host that does not exist. The `Get-VMNetworkAdapter` check in README step 16 also names it. Fix: limit the first check to tgta-import01 and tgta-pilot02. Run the all-isolated check and the adapter check after item 3.

   **Resolution:** Confirmed against the README and `isolated.yml`: `target_a` holds tgta-pilot01, which item 3 builds later. Fixed in [stage 8](../08-target-a-and-media.md) item 2. The first check now uses `--limit tgta-import01,tgta-pilot02`. The all-isolated check and the `Get-VMNetworkAdapter` check move to after item 3. The "What you should see" line matches.

3. **S2-F3. Confusing. Stage 8, item 4.** The second-channel check expects the PXE VM's console to show host key fingerprints. Cloud-init prints them only on first boot. On a VM that has run for days, vmconnect shows a login prompt. The reader then falls to the "trust the network path" bullet by default. Fix: capture the fingerprint in stage 2, on the first boot. Or say how to read it from the VM another way, such as a reboot.

   **Resolution:** Issue #194 (lab code) covers the script side. Fixed in [stage 2](../02-provisioning-vm.md) item 1 and [stage 8](../08-target-a-and-media.md) item 4. The finding's idea of a console login is not possible, because the PXE VM has no console password. Stage 2 now says to open the console with `vmconnect` on the first boot. It says to copy the `ssh-ed25519` fingerprint into build notes. Stage 8 compares the saved key with that fingerprint. If none was captured, it says a reboot will not print it again. It also says the reader must state the trust choice in the build notes. Cloud-init printing the fingerprints was not checked on this lab's image, and the pages say so.

4. **S2-F4. Confusing. Stage 8, items 3 and 5.** Item 3 says to run `pilot-install-repo.sh remove` "as soon as" the host checks and `lab_health.yml` pass. The telemetry check in `lab_health.yml` fails until Nexus has made its first upload, which may take a day or more. The reader cannot tell if the install repo may stay up that long. Fix: say which checks must pass before `remove`. Or say it is safe to run `remove` after the host checks alone.

   **Resolution:** Confirmed: neither `isolated.yml` nor `lab_health.yml` reads the install repo. Fixed in [stage 8](../08-target-a-and-media.md) item 3. `remove` is safe as soon as the pilot's own host check passes. That is the first command in the README's item 5. The page says not to wait for the telemetry check in `lab_health.yml`.

5. **S2-F5. Confusing. Stage 8 item 4, and stage 10 item 3.** The two pages disagree about `-PxeLabDir`. Stage 8 says to add it only if the copy is not in `~/supply-chain`. Stage 10 says every move needs it and the script's default is not kept up to date. The script's default is `~/supply-chain`. Fix: pick one rule. State the real default and when to override it.

   **Resolution:** Confirmed: the script's default for `-PxeLabDir` is `~/supply-chain`. Fixed in stages [8](../08-target-a-and-media.md) and [10](../10-promote-bundle-import.md) with one rule: use the default. Add `-PxeLabDir` only if the lab copy is elsewhere. The README's section 23 still says the default "is not kept up to date". That is wrong; see issue #201.

6. **S2-F6. Confusing. Stage 9, item 2.** The recipe points to "section A" of `catalog/CHANGING.md`. Section A is written for the gitlab-runner bump. The OpenShift steps are under the "### ocp" heading, as pin steps 1 to 7. A reader who follows section A edits the wrong files. Fix: name the "### ocp" section and its step numbers. Map the guide's parts 1 to 5 to them.

   **Resolution:** Confirmed: the OpenShift pin steps are under the `### ocp` heading, as pin steps 1 to 7. Fixed in [stage 9](../09-firewall-and-end-to-end.md) item 2. The recipe now links that section and says not to follow section A. It also maps its five parts to the pin steps. This replaces the section A pointer from the fix for F2.

7. **S2-F7. Confusing. Stage 9, item 2.** Part 4 says to edit the entry to match `measured.json`. The OpenShift record in `measured.json` holds no digest. The digest in `catalog/entries/ocp-operators.yaml` is a hand edit. The guide gives no lookup command, such as `skopeo inspect`, and no tag to ask for. Fix: give the lookup command, and say the digest goes in by hand.

   **Resolution:** Partly wrong. `measured.json` does hold the index digest, at the `ref` and `digest` fields. But the measure reads it from `catalog/sizing/candidates.yaml`, so the record only repeats a hand edit. Fixed in [stage 9](../09-firewall-and-end-to-end.md) item 2. Part 1 gives the `skopeo inspect --raw` lookup, run in the `acquire-tools` image. Part 2 says the digest goes in by hand, in three places. The lookup command is from the changing guide and was not run on a fresh build.

8. **S2-F8. Confusing. Stage 9, item 2.** Part 3 needs the Red Hat auth file, but the guide gives no path or command. Without `REGISTRY_AUTH_FILE` set, the measure falls back quietly to an estimate. The "Before you start" helper block in the README (the `pxe`, `LS` and `ACQ` shortcuts) is not mentioned either. Fix: add the export line with the lab secrets path from stage 7. Link the helper block.

   **Resolution:** Confirmed against `catalog/sizing/run.sh`: it mounts the auth file only when `REGISTRY_AUTH_FILE` is set. Fixed in [stage 9](../09-firewall-and-end-to-end.md) item 2. The code block exports `REGISTRY_AUTH_FILE` with the stage 7 path, and part 3 says what happens without it. The recipe also links the once-per-session helper block in `catalog/CHANGING.md`.

9. **S2-F9. Confusing, and a possible blocker. Stage 10, item 4.** The real import is `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. Sudo on that host asks for a password, so it needs `ssh -t`. The guide does not say which host to run it from, or which user and key. Stage 11 says the PXE VM cannot resolve the name tgta-pilot01, so tgta-import01 may fail the same way. The guide offers `systemd-run --wait --pty` or tmux but not the full command. Fix: write one full command, with the user, the key or inventory address, `-t`, and the `systemd-run` form.

   **Resolution:** Fixed in [stage 10](../10-promote-bundle-import.md) item 4. The page now has one full command, run from the PXE VM. It uses `ssh -t` with the lab key, the user `labadmin`, the address 10.77.0.140 and `systemd-run --wait --pty`. It names the sudo password file, labadmin-password, without showing a value. The command was assembled from the README and the inventory and was not run. The README's own `ssh tgta-import01 ...` form is not usable from the PXE VM, see issue #201.

10. **S2-F10. Confusing. Stage 10, item 1.** The OpenShift sets block is "a second block under the same heading". It is not linked, and it needs a rebuilt vet-tools image and a runner restart. A reader cannot tell whether it is required for the bundle in item 2. Fix: link the exact README block. Say whether target-a's bundle needs it.

   **Resolution:** Fixed in [stage 10](../10-promote-bundle-import.md) item 1. The page links the exact README block. It says the block is needed, because target A's manifest lists `ocp-operators` and the first lock needs every unit approved. It also says what stage 7 and this item's order already cover.

11. **S2-F11. Nit. Stage 8, item 1.** Nothing says how to know that an install has finished and rebooted. A reader may start the next VM too early. Fix: say to wait until `ssh` answers, or until the host shows in the PXE VM's ping check.

   **Resolution:** Fixed in [stage 8](../08-target-a-and-media.md) item 1. A host has installed when its console shows a login prompt, or when `ssh` from the PXE VM answers.

12. **S2-F12. Nit. Stage 8, item 3.** The prerequisites for the package pilot are not listed: internet on the PXE VM, sudo there, and the acquire-tools image. The README's `chmod` in step 2 covers only `lab/*.sh`, not `lab/tools/*.sh`. Fix: add the three prerequisites to "Before you start". Mention the `chmod` for the tools scripts.

   **Resolution:** Fixed in [stage 8](../08-target-a-and-media.md), Before you start. It now lists the PXE VM's internet, `sudo` and the `acquire-tools` image, and it gives the `chmod +x lab/tools/*.sh` fallback.

13. **S2-F13. Nit. Stage 8, item 4.** The host-key block has four small gaps. `Get-BootcLabPxeIp.ps1` prints nothing if the VM is off. The saved key type may not be ed25519. "Delete the file" removes every line, not only the PXE line. The "secrets folder" means the Windows sibling checkout here and a folder on the PXE VM elsewhere. Fix: add one line for each. Use `ssh-keygen -R` instead of "delete the file".

   **Resolution:** Fixed in [stage 8](../08-target-a-and-media.md) item 4. One line each: an empty address means the VM is off. The key type shows in brackets. The two secrets folders are different. `ssh-keygen -R` replaces deleting the file.

14. **S2-F14. Nit. Stage 8, item 5.** The step omits "fresh lab copy", which stage 10 asks for. "It fails once at the end" reads as if the checks always fail. It means the run ends with a list of failures if any occurred. Fix: reword to "It lists every failure at the end. Expect none."

   **Resolution:** Fixed in [stage 8](../08-target-a-and-media.md) item 5 and its What you should see line. The item asks for a fresh lab copy, and the line now reads "It lists every failure at the end. Expect none."

15. **S2-F15. Nit. Stage 9, item 1.** The page says a host without firewalld is not covered. It gives no way to check that an installed host has the package. Fix: add a one-line check, such as `rpm -q firewalld` through Ansible, before the play.

   **Resolution:** Fixed in [stage 9](../09-firewall-and-end-to-end.md) item 1 with an Ansible `rpm -q firewalld` check across `supply_chain`. It notes that tgta-pilot02 is exempt. The command was not run on a fresh build.

16. **S2-F16. Nit. Stage 9, item 2.** The repo already pins an index digest. If the tag has not moved since, the recipe changes nothing and the preflight fails. `catalog/SIZING.md` is listed as a change file, but it only counts if it differs. Fix: say to check that the new digest is not the old one. Say to list `SIZING.md` only if it changed.

   **Resolution:** Issue #195 (lab code) covers the missing no-change mode. Fixed in [stage 9](../09-firewall-and-end-to-end.md) item 2. Part 2 says to check that the new digest is not the old one. It says to stop if the tag has not moved. `SIZING.md` is listed only if `git diff` shows a change.

17. **S2-F17. Nit. Stage 9, item 2.** Three small mistakes. The vars file is not git-ignored, because `.gitignore` lists only `.e2e/`. "An MR open on either GitLab" is broader than the preflight's check 3. "Every step runs on the PXE VM" conflicts with the Windows edits the recipe asks for. Fix: correct each sentence.

   **Resolution:** Confirmed against `.gitignore`, `tasks/e2e_preflight.yml` and the page. Fixed in [stage 9](../09-firewall-and-end-to-end.md). The vars file is no longer called git-ignored. The page says it sits outside the folders a new copy replaces, in a copy with no git. The preflight sentence now names check 3. It is an open DMZ catalog MR, or a `dmz/` import MR in the vetting catalog. The Shells line says the recipe starts on Windows.

18. **S2-F18. Nit. Stage 10, item 2.** The page does not say where the bundle name comes from for `BUNDLE`. It appears in the staging folder listing. The headers of the release playbooks and the READMEs also use a personal name for the lab owner. Fix: say where to read the bundle name. Say "the lab owner" in headers.

   **Resolution:** Bundle-name half only, as asked. Fixed in [stage 10](../10-promote-bundle-import.md) item 2. The page says the name is a folder in `/var/lib/sc-bundles` on vet-git01, such as `target-a-2026.11-3`. The personal name in lab file headers is existing text, so it was left alone.

19. **S2-F19. Nit. Stage 10, item 3.** The `gitlab_seed.yml` run for `release` with `gitlab_seed_merge=true` may do nothing if the release seed already merged in item 2. A reader may think it failed. Fix: say that no change is a good result.

   **Resolution:** Fixed in [stage 10](../10-promote-bundle-import.md) item 3. The page says no change is a good result when the release seed already merged in item 2.

20. **S2-F20. Nit. Stage 10, item 1.** The approver list in `promotion_approvers` is `[root]`, but the page does not say so. The tunnel and the root sign-in are not repeated. It is unclear whether `gitlab_checks.yml` makes the `vet-dev` account on this build. Fix: add the approver name. Link the GitLab access note. Confirm the account step.

   **Resolution:** Confirmed: `promotion_approvers` is `[root]`, and `gitlab_checks.yml` makes `vet-dev`, with `gitlab_dev_user` set in the vet-git01 host variables. Fixed in [stage 10](../10-promote-bundle-import.md). The page names the approver, points to the SOCKS tunnel and the root sign-in, and says stage 4 ran `gitlab_checks.yml`. The GitLab access notes live outside the repo, so the page links the README step instead.

## Third read: stage 12 and the compare sections

Date: 2026-12-03. Commit read: bb42d66.

Counts by severity: 0 blockers, 8 confusing, 8 nits. That is 16 findings.

I read this as an engineer on another team. I used only the repo, plus the sibling bootc-airgap checkout where the guide names it. I logged in nowhere and ran no lab command. "Command check" means I compared each command with the script or playbook it calls. I also opened snapshot files to test the expected-differences list. I ran `check_guide.py` once, and it printed nothing.

### Stage 12: Record your build and compare; power down; teardown

| Item | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 1. Record, bring it to the PC, diff | Partly | The order of steps 30 and 31. The capture's path on the VM. Where to put it in the repo. The vars file for the proof | `as_built.yml` window, default folder and idle check match. The `-x` list fits the folders. Every snapshot path named exists | S3-F1, S3-F3, S3-F7, S3-F12, S3-F13 |
| 2. Power down and bring up | Yes | What to do if the host key was not recorded in stage 8. The `-ExecutionPolicy Bypass` part of the command | Matches the lab README section and `Start-Lab.ps1`. The 600 s and 300 s limits match | S3-F9, S3-F10 |
| 3. Teardown | Yes | That the PXE VM holds the lab secrets and the registry. That the removal script asks first | Matches the README loop. The README loop has no `-Force` on `Remove-Item` | S3-F8, S3-F11 |
| Expected differences | Partly | Files that depend on what you did, such as the bundle name | Five files tested. One real difference is not listed | S3-F4, S3-F15, S3-F16 |
| Compare with the lab as built | Yes | None that blocks | The proof file names and the `failed=0` recaps match | none |

### Stages 2 to 11: the compare sections

| Stage | Followable | Missing | Command check | Finding |
|---|---|---|---|---|
| 2. Provisioning VM | Partly | How to get your own `hyperv/` files | All five snapshot paths exist | S3-F5 |
| 3. Acquire host | Partly | The same Hyper-V gap | Paths exist. The 2 GB and 200 GB values match `vms.json` | S3-F5 |
| 4. Vetting GitLab | Partly | "Capture first" and step 30. A way to compare your GitLab files | Paths exist. `group.yaml` shows `supply-chain` | S3-F2, S3-F14 |
| 5. DMZ GitLab | Partly | The same two gaps | Paths exist. The runner is not shared | S3-F2, S3-F14 |
| 6. Nexus and intake | Yes | None that blocks | `diff -r -x tasks.json` fits the folder. `refs.yaml` lists `drops` | S3-F16 |
| 7. OpenShift and vetting | Partly | "Capture first" and step 30 | The cron is `47 * * * *`. The `vetting` branch exists | S3-F2 |
| 8. Target A and media | Partly | The Hyper-V gap | `CURRENT` and `MATCH` lines exist. Three disks on tgta-import01 match | S3-F5, S3-F16 |
| 9. Firewall and end to end | Partly | Where and when to run the check | The `02-enclave.txt` header and the `failed=0` recap match | S3-F6 |
| 10. Promotion, bundle, import | Partly | "Capture first" and step 30. Where and when to run the checks | The three proof files match. `approved/` and `refused/` exist | S3-F2, S3-F6 |
| 11. Pilots and Gate 1 | Partly | Where and when to run the checks. The podman check writes test data | The proof files match. Links to page 09 and step 29 work | S3-F6 |

### Findings

1. **S3-F1. Confusing. Stage 12, item 1.** The page says to follow step 31, then says step 30 "the same way". It never gives an order. Step 31 says to run only after step 30, never at the same time. A reader may start both at once. Fix: say "run step 30, wait for it to end, then step 31". Add the no-overlap rule.

   **Resolution:** Confirmed: [step 31](../../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) says to run only after step 30, never at the same time. Fixed in [stage 12](../12-record-and-compare.md) item 1, under Order: run step 30, wait for it to end, then step 31. The page gives the reason: the proof's pipelines and test data would show up as changes in the snapshot.

2. **S3-F2. Confusing. Stages 4, 5, 7 and 10.** Stages 2, 3, 6, 8, 9 and 11 say "Capture your build first" with a link. These four do not. They tell the reader to compare GitLab files and "your capture". Only stage 12 says that step 30 makes the GitLab files. The GitLab files land under the reader's own date, not `2026-12-04`. Fix: add the same capture sentence to the four pages. Say it needs step 30. Say your folder is `.gitlab-snap/<stamp>/out/snapshots/<your-date>/gitlab`.

   **Resolution:** Confirmed: stages 4, 5, 7 and 10 had no capture sentence. Fixed in the compare intro of each page. It names step 30 for the GitLab files and step 31 for the lab files. It also defines "your GitLab folder" and "your capture folder". The reader's path with `out/` is the folder on the PXE VM. [Stage 12](../12-record-and-compare.md) gives both that path and the path in the repo after the copy.

3. **S3-F3. Confusing. Stage 12, item 1, "Bring it to your PC".** The capture's path on the VM is not given. The play prints `/work/.as-built/<stamp>`. That is a path inside the tools container. On the VM it is `~/supply-chain/.as-built/<stamp>`. Step 30's `tar` line is for a different folder, so "the same method" needs changes. The diff then needs the folder at `.as-built/<stamp>` in the repo root. Fix: give a three-line block. It should tar the folder on the VM and fetch it with the lab key. It should extract it into `.as-built/` in the repo.

   **Resolution:** Confirmed against `as_built.yml` and `lab/run-tools.sh`. The default folder is `/work/.as-built/<stamp>`, and the tools container mounts the lab copy at `/work`. Fixed in [stage 12](../12-record-and-compare.md) item 1. The page says the VM path is `~/supply-chain/.as-built/<stamp>`. It gives a block that streams the folder over `ssh` with the lab key into `.as-built/` in the repo. The block was assembled from the stage 8 host-key block and was not run. It has no hash check, but `tar` fails on a cut stream.

4. **S3-F4. Confusing. Stage 12, expected differences.** I tested five files. `hosts/tgta-import01/files/etc/caddy-nexus/alias.caddy` names the bundle `target-a-2026.11-4`. Your bundle name will differ. It is in `hosts/`, so the diff shows it. It is not on the list. The page says to "fix your build" for an unlisted line. That is the wrong move here. The same holds for `versions/rpm-tgta-pilot01.txt`, which holds the nginx that the dnf pilot patched. The same holds for pilot02's image if you did not run the image pilot. Fix: add a bullet for files that record what you did. Name `alias.caddy` and say the bundle name is your own.

   **Resolution:** Confirmed in the snapshot: `alias.caddy` names `target-a-2026.11-4`, and `rpm-tgta-pilot01.txt` holds the patched nginx. Fixed in [stage 12](../12-record-and-compare.md), expected differences: a new bullet for files that record what you did. It names `alias.caddy`, says the bundle name is your own, and covers `rpm-tgta-pilot01.txt` and the `tgta-pilot02` lines. The diff step now also says a line that records your own run is not a real difference.

5. **S3-F5. Confusing. Stages 2, 3 and 8.** These pages ask the reader to check the PXE VM, acquire01 and the target A hosts against `hyperv/vms.json` and `switches.json`. Stage 12 calls the Hyper-V export optional and skips `hyperv` in the diff. Nothing tells the reader how to get their own files. Step 31 item 2 shows no arguments, and the export needs `-OutFile`. Fix: add one line in each page. Point to `lab/tools/as_built/README.md` section 2, or give `Get-VM` and `Get-VMSwitch` as a quick check.

   **Resolution:** Confirmed. Nothing told the reader how to make their own `hyperv/` files. Fixed in [stage 12](../12-record-and-compare.md) item 1, in a bullet called "Your own Hyper-V files". It gives the two commands from section 2 of `lab/tools/as_built/README.md`, with `-OutFile` set to the temp folder. It also gives a `Get-VM` and `Get-VMSwitch` check by hand. Stages 2, 3 and 8 now point to it. The commands were not run.

6. **S3-F6. Confusing. Stages 9, 10 and 11.** The bullets say "Run the same one". They do not say where. They do not give the windows. Those checks touch vet-git01 and vet-store01. So they must stay out of :17 to :30, :47 to :58 and 01:40 to 02:35 UTC. Step 19, the podman check in stage 11, also writes a test image and removes it. The proof runner waits for the windows by itself, but the page does not say so. Fix: say to run on the PXE VM from the lab copy, and name the windows. Say that `run_proof.py` does all of this for you.

   **Resolution:** Partly confirmed. The checks run on the PXE VM from `~/supply-chain`, and `run_proof.py` waits for the windows by itself. Fixed with a "Running the checks" paragraph in stages [9](../09-firewall-and-end-to-end.md), [10](../10-promote-bundle-import.md) and [11](../11-pilots-and-gate-1.md). Not every check touches the vet hosts. Per the proof runner's table, only the enclave, promotion and media job checks do. The import and pilot checks read target A only. So stage 11 says the vet windows do not apply. It also warns about a running import. The podman check's test image is now mentioned in stage 11.

7. **S3-F7. Confusing. Stage 12, and step 31 item 3.** The proof needs a vars file, `.as-built/proof-vars.json`. Step 31 does not mention it. The tools README says "the plan's Task 1 probe finds the values", and that plan is not in the guide. A reader cannot tell which pipeline number to use for `snapshot_pipeline`. Step 9 of the proof also expects the `almalinux-10-baseos-snapshot` entry to exist. Fix: say how to find a drop name and a pipeline number. Or say to skip the proof and run the checks one at a time, as stages 9 to 11 do.

   **Resolution:** Confirmed. [Stage 12](../12-record-and-compare.md) now says the proof is optional. That is because stages 9 to 11 run the same checks one at a time. If you run it, the page shows how to find each vars value. The `almalinux-10-baseos-snapshot` entry exists in the catalog, but the nightly leaves it off. So step 9 needs a whole-repo run of your own. The page says to skip the proof if you have none. [step 31](../../../lab/README.md#31-recording-the-lab-as-built-pc-f1-s2-vm) not naming the vars file fits #201. The tools README still says "the plan's Task 1 probe finds the values". The guide can't change that file: **issue needed**.

8. **S3-F8. Confusing. Stage 12, "A decision about the data" and teardown.** The page names only the media and the custody log. `Remove-BootcLab.ps1` also deletes the PXE VM. That VM holds the lab secrets, the lab CA and the registry with every image you built, about 84 GiB. The script asks before it deletes, unless you pass `-Force`. Fix: add the PXE VM to the list of what to decide. Say that you need to rebuild all images afterwards.

   **Resolution:** Confirmed against `Remove-BootcLab.ps1`: it removes every `bootc-lab-*` VM, so the PXE VM goes too. It asks first (`ConfirmImpact High`) unless you pass `-Force`. The playbooks read `lab-ca.crt` from the lab secrets folder, which is on the PXE VM. Fixed in [stage 12](../12-record-and-compare.md). Before you start and the teardown item both name the PXE VM, its secrets, CA and registry. They also name the 84 GiB disk from 2026-12-04. The page says you must rebuild all images afterwards.

9. **S3-F9. Nit. Stage 12, item 2.** The host-key bullet says what to skip and what fails. It does not say what to do if you skipped stage 8 item 4. The script lines also lack `-ExecutionPolicy Bypass`, which the lab README has. On Windows PowerShell 5.1 a plain `.\Stop-Lab.ps1` may be refused. Fix: add "if you did not, do it now, as in stage 8 item 4". Show the full command once.

   **Resolution:** Confirmed. Fixed in [stage 12](../12-record-and-compare.md) item 2. The host-key bullet now says to do it now, as in stage 8 item 4, if you skipped it. A new bullet shows both scripts with `powershell -ExecutionPolicy Bypass -File`, as the lab README does.

10. **S3-F10. Nit. Stage 12, "Before you start".** It says `lab_health.yml` runs "in a lab copy that is current". `Start-Lab.ps1` looks only in `~/supply-chain`. A reader whose copy is elsewhere gets a "can't find a current copy" failure. Fix: name `~/supply-chain`.

   **Resolution:** Confirmed in `Start-Lab.ps1`: it tests for `~/supply-chain/lab/playbooks/lab_health.yml` and runs from `~/supply-chain`. Fixed in [stage 12](../12-record-and-compare.md), Before you start: it names `~/supply-chain` and says the copy must be current.

11. **S3-F11. Nit. Stage 12, "If it goes wrong".** The last bullet says the README's teardown commands use `-Force` and `-Recurse`. They use `Remove-VM -Force` and `Remove-Item -Recurse`. `Remove-Item` has no `-Force`. Fix: say "use `-Force` and `-Recurse`" and name each command.

   **Resolution:** Confirmed: the README's teardown loop has `Remove-VM -Force` and `Remove-Item -Recurse`, with no `-Force` on `Remove-Item`. Fixed in [stage 12](../12-record-and-compare.md), If it goes wrong. The bullet names each command with its flag.

12. **S3-F12. Nit. Stage 12, "Time", and the README table.** Both give the capture time, about 15 minutes. Neither gives the GitLab snapshot's time or its rules: start at :00 or :31, and run after the nightly. Stage 12 gives the capture's refusal window of 01:25 to 02:34, but step 30 blocks 01:40 to 02:35. Fix: add the snapshot's time and one line that the two tools use different edges.

   **Resolution:** Confirmed. Fixed in [stage 12](../12-record-and-compare.md) and in the table of [the guide README](../README.md). A GitLab snapshot takes under 30 minutes, because the two runs on 2026-12-04 started at 03:31 and 04:00 UTC. No exact time was kept. Item 1 gives step 30's rules (start at :00 or :31, run after the nightly). It also says the two tools use different edges, with the reason for each.

13. **S3-F13. Nit. Stage 12, item 1.** Step 30 says to scan and to read the people list. Both guard a commit to GitHub. A reader who only compares does not need them. The scan also needs podman and its image on the PXE VM. Fix: say the scan and the people list are for committing, and may be skipped.

   **Resolution:** Confirmed. Fixed in [stage 12](../12-record-and-compare.md) item 1, in the bullet "If you only compare". The scan and the people list guard a commit, so skip both. The page says the scan needs podman. The scan's image was not checked, so the page doesn't claim it.

14. **S3-F14. Nit. Stages 4 and 5.** The host-files bullets say to compare a single `config.toml` with your capture and "use `diff -r`". `diff -r` takes two folders or two files, and one path is a file inside a host folder. Fix: write one full `diff` command with both paths.

   **Resolution:** Confirmed. `diff -r` takes two folders or two files. Fixed in [stage 4](../04-vetting-gitlab.md) and [stage 5](../05-dmz-gitlab.md). Each now has full commands with both paths. In stage 4 the `config.toml` files are not next to `gitlab.rb`, so the command compares the whole `files/var/lib` folder. Stage 5 has one folder command and one file command.

15. **S3-F15. Nit. Stage 12, expected differences, part one.** The first bullet lists four built images, and `pins.json` has six. `catalog-tools` and `import-tools` appear only under `versions/`, which the next bullet covers. The upstream list leaves out the registry image in the PXE unit. It matches only if bootc-airgap is at the pin. Fix: add both facts in one sentence.

   **Resolution:** Checked against `pins.json` and the host files. Four built images appear in `hosts/`, and `catalog-tools` and `import-tools` appear only under `versions/`. The reader missed two upstream images in the runner `config.toml` files: `gitlab-runner-helper` and `almalinux-10-minimal`. Fixed in [stage 12](../12-record-and-compare.md). The first bullet now says six built images and where each shows. It lists all six upstream images. It says the registry image matches only if bootc-airgap is at the pin.

16. **S3-F16. Nit. Stage 12, item 1 and the Nexus bullet.** The page says "You can skip them with `-x tasks.json`", but the printed command lacks it. So the diff always shows those lines. It says the files hold dates from 2026-11-23. Only vet-store01's do. tgta-import01's tasks start on 2026-11-27. Fix: add `-x tasks.json` to the command, or say the lines will show. Say "late November".

   **Resolution:** Confirmed: tgta-import01's earliest task starts 2026-11-27, and vet-store01's starts 2026-11-23. Fixed in [stage 12](../12-record-and-compare.md). The diff command now has `-x tasks.json`, and the flag list says why. The Nexus bullet says "late November" and says to take the flag out to see those lines.
