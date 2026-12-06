# Supply-chain lab: the proof of concept on one Windows PC

New here? Read the [rebuild guide](../docs/05-rebuild/README.md) first. It puts these steps in order and explains them.

This is a working prototype of the design in the numbered docs. It's built one
step at a time and kept in step with the docs.
Hosts are provisioned the way the platform backlog describes: PXE + Kickstart
from a provisioning server, installing a bootc (RHEL image mode) image from an
internal registry. The provisioning server and the Ansible roles come from
[architecture-bootc-airgap](https://github.com/JoeHazurmoney/architecture-bootc-airgap).
The roles are pinned by commit in [fetch-roles.sh](fetch-roles.sh).

AlmaLinux 10.2 stands in for RHEL 10.2: same Anaconda, same `bootc`, no
subscription. Moving to RHEL changes the base image and the boot ISO only.

```text
 Windows host (Hyper-V)
 ├─ "Default Switch" (NAT) ─────────────┬──────────────────────────────┐
 │                                      │ uplink                       │ uplink (connected after install)
 │                          ┌───────────┴──────────┐       ┌───────────┴──────────┐
 │                          │ bootc-lab-pxe        │       │ acquire01            │  DMZ acquire host
 │                          │ 10.77.0.10           │       │ 10.77.0.120          │  bootc server image
 │                          │ PXE, registry :5000, │       │ podman; rootless     │  (Z1 Ingest in doc 02)
 │                          │ image build, Ansible │       │ acquire runner       │
 │                          │ Squid :3128 proxy    │       │                      │
 │                          │ (lab-only telemetry) │       │                      │
 │                          └───────────┬──────────┘       └───────────┬──────────┘
 └─ "bootc-lab" (Private switch) ───────┴──────────────────────────────┴──────┬──────────────────────────┬──────────────────────┐
                                                                              │ lab NIC only             │ lab NIC only         │ lab NIC only
                                                                 ┌────────────┴─────────┐   ┌────────────┴─────────┐ ┌──────────┴───────────┐
                                                                 │ dmz-git01            │   │ vet-git01            │ │ vet-store01          │
                                                                 │ 10.77.0.121          │   │ 10.77.0.130          │ │ 10.77.0.131          │
                                                                 │ DMZ GitLab (P1-F2-S0)│   │ GitLab (P1-F1-S3)    │ │ Nexus, data disk     │
                                                                 └──────────────────────┘   └──────────────────────┘ └──────────────────────┘
                                                                  DMZ: no uplink              vetting enclave: no uplink, no default route

 The same "bootc-lab" switch also carries target A (P1-F0-S2), two more hosts on lab NICs only.
tgta-pilot01 (10.77.0.141, P1-F0-S3) is a third target A host. It is a plain AlmaLinux
install, not a bootc image, and it is in the table below but not in this picture:

            ┌─────────────────────────┐   ┌─────────────────────────┐
            │ tgta-import01           │   │ tgta-pilot02            │
            │ 10.77.0.140             │   │ 10.77.0.142             │
            │ import station,         │   │ bootc pilot,            │
            │ 100 GB data disk        │   │ no data disk            │
            └────────────┬────────────┘   └────────────┬────────────┘
                         │ lab NIC only                │ lab NIC only
 ── "bootc-lab" (Private switch) ──────────────────────┴───────────────  (the same switch as above)
    target A: no uplink, no default route
```

| Host | IP (lab) | Lab NIC MAC | Uplink MAC | RAM | Disks | Image |
|---|---|---|---|---|---|---|
| bootc-lab-pxe | 10.77.0.10 | 02:00:77:00:00:10 | 02:00:77:00:00:0a | 4 GB | | AlmaLinux 10 cloud image |
| acquire01 | 10.77.0.120 | 02:00:77:00:00:78 | 02:00:77:01:00:78 | 2 GB | 200 GB | `bootc/server:stable` |
| dmz-git01 | 10.77.0.121 | 02:00:77:00:00:79 | none | 6 GB | 100 GB | `bootc/server:stable` |
| vet-git01 | 10.77.0.130 | 02:00:77:00:00:82 | none | 7 GB | 100 GB | `bootc/server:stable` |
| vet-store01 | 10.77.0.131 | 02:00:77:00:00:83 | none | 6 GB | 60 GB + 200 GB data (`/var/lib/blobstore`) | `bootc/server:stable` |
| tgta-import01 | 10.77.0.140 | 02:00:77:00:00:8c | none | 5 GB | 60 GB + 100 GB data (`/var/lib/blobstore`) | `bootc/server:stable` |
| tgta-pilot01 | 10.77.0.141 | 02:00:77:00:00:8d | none | 2 GB (4 GB to install) | 40 GB | AlmaLinux 10.3, package install (Kickstart) |
| tgta-pilot02 | 10.77.0.142 | 02:00:77:00:00:8e | none | 2 GB | 40 GB | `bootc/server:stable` (at install; moved to the vendor image in step 27) |

RAM is fixed (no dynamic memory). The sizes come from the compute spike, P1-F0-S7
([#77](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/77)).
Under a full acquire run, acquire01 peaked at 0.8 GB used and the PXE VM at 1.5 GB,
so both were cut to free RAM for target A. vet-git01 then grew from 6 to 7 GB for the
malware scan (P1-F4-S2, [#85](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/85)),
because `clamscan` needs more memory for files near 2 GiB. bootc-airgap's
`New-BootcLabPxeServer.ps1` defaults to 8 GB, so create this lab's PXE VM with
`-MemoryGB 4`. To resize a VM that exists, shut it down, then run
`Set-VMMemory -VMName <name> -StartupBytes <n>GB` and start it again.

Install memory: a network install needs about 3 GB, so `New-SupplyChainVm.ps1`
creates every new VM with the larger of 4 GB and its table size. tgta-pilot01 and
tgta-pilot02 each install at 4 GB and run at 2 GB after `-ApplyRunMemory` (steps 16 and 17).

Supply-chain hosts use 10.77.0.120 and up: the DMZ has .120 to .129, the vetting
enclave .130 to .139, and target A .140 to .149. The lab MAC ends in the IP's last octet in hex, and the uplink MAC is
the same with `01` in the fourth byte. Isolated hosts have no uplink NIC at all.
The PXE server's DHCP gives no router and no DNS, so they have no default route.

The lab switch is flat, so firewalld on each host keeps the enclaves apart
(P1-F0-S4, [section 20](#20-the-enclave-firewall-p1-f0-s4-vm)). A host accepts
its own enclave and the management address. It refuses the other enclaves, except
the two named flows from acquire01. That includes target A: tgta-import01,
tgta-pilot01 and tgta-pilot02 accept only their own enclave and the management
address. Having or lacking an uplink still decides who
reaches the internet. Until a host has the `firewalld` package, it
is not covered. The provisioning VM and the registry login are a known way around
the firewall ([#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109)).

## How the two repos fit

| Piece | From |
|---|---|
| Provisioning VM, lab registry, CA, RPM mirror, `bootc/server` image | architecture-bootc-airgap `lab/` (its `lab_site.yml`) |
| `bootc_pxe` and other roles | architecture-bootc-airgap at the pinned commit (`lab/vendor/`, git-ignored) |
| Supply-chain hosts, their PXE entries, checks | this repo, `lab/` |

[ansible.cfg](ansible.cfg) layers two inventories: the bootc-airgap lab's
(`/bootc/lab/inventory`), then this repo's (`/work/lab/inventory`). The later
one wins, so [pxe_servers.yml](inventory/group_vars/pxe_servers.yml) owns the
PXE host list. `bootc_pxe` removes entries for hosts that aren't listed, so
after re-running bootc-airgap's `lab_site.yml`, run `pxe_hosts.yml` again.

## Bring-up

### 1. Provisioning VM (Windows, then the VM)

Follow architecture-bootc-airgap's [lab/README.md](https://github.com/JoeHazurmoney/architecture-bootc-airgap/blob/main/lab/README.md)
steps 1-3, with one change: build only the `server` image.

```bash
# on bootc-lab-pxe, in ~/bootc
lab/run-tools.sh ansible-playbook -i lab/inventory lab/playbooks/lab_site.yml \
  -e '{"bootc_build_profiles":[{"name":"server","repository":"bootc/server","containerfile":"base/Containerfile"}]}'
```

Use a bootc-airgap checkout at or after the pinned commit. Older ones download
the boot ISO from the floating `almalinux/10/` path, which now holds 10.3, and
fail with a 404 ([PR #5](https://github.com/JoeHazurmoney/architecture-bootc-airgap/pull/5)).

### 2. Copy this repo's lab to the VM (Git Bash on Windows)

```bash
bash lab/fetch-roles.sh          # pinned bootc-airgap roles -> lab/vendor/
KEY=../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519
IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1)
tar czf - --exclude=__pycache__ lab catalog | ssh -i $KEY labadmin@$IP 'mkdir -p ~/supply-chain && rm -rf ~/supply-chain/lab ~/supply-chain/catalog && tar xzf - -C ~/supply-chain && chmod +x ~/supply-chain/lab/*.sh'
```

The copy **replaces** `lab/` and `catalog/` on the VM (`lab/vendor/` comes from Windows too).
Extracting over an old copy would leave files from another branch behind, and
`gitlab_seed.yml` would then seed them (that opened two wrong DMZ MRs on
2026-11-22).

### 3. Register the hosts on the PXE server (VM)

```bash
cd ~/supply-chain
lab/run-tools.sh ansible-playbook lab/playbooks/pxe_hosts.yml
```

### 4. Create acquire01 (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1      # PXE install, no keyboard input
vmconnect localhost acquire01                          # optional: watch shim -> GRUB -> Anaconda
```

The uplink NIC starts disconnected, so the installer sees only the lab
network. acquire01 is created at 4 GB so the install has enough memory; its run
size is 2 GB. When the install has finished and the VM has rebooted, drop it to
the run size. This shuts the VM down cleanly and starts it again:

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name acquire01 -ApplyRunMemory
```

Then connect the uplink (a separate call; the two can't be combined):

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -ConnectUplink
```

### 5. Day-1 and checks for acquire01 (VM)

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/acquire.yml
```

Day-1 work first. The uplink NIC was unplugged during the install, so Anaconda
gave it a profile with autoconnect off. The playbook replaces that with an
`uplink` profile, found by MAC (`acquire_uplink_mac`): DHCP, autoconnect,
firewalld zone `public`.

Then the checks:
- the hostname
- the booted image is `bootc/server:stable` from the lab registry
- podman, including rootless
- the default route goes through the uplink
- `https://quay.io/v2/` answers

Before the uplink is connected, add `--skip-tags uplink`. The playbook is idempotent: a second run reports `changed=0`.

The lab admin has a console password, so sudo asks for it. The inventory sets
`ansible_become_password` from the lab secrets, as bootc-airgap does for its
own clients.

SSH to acquire01 from the provisioning VM:
`ssh -i ~/bootc/lab/.lab-secrets/id_ecdsa labadmin@10.77.0.120`.

### 6. Vetting enclave hosts (Windows, then the VM)

Steps 2 and 3 already registered them on the PXE server. Each `-Name` has a preset
in `New-SupplyChainVm.ps1` (MAC, memory, disks, no uplink):

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name vet-git01
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name vet-store01
```

Then, on the VM (it waits for the installs):

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml
```

Day-1: on vet-store01, XFS on the data disk (SCSI slot 1, label `blobstore`),
mounted at `/var/lib/blobstore`. The playbook stops if that disk isn't the
expected empty 200 GiB one, and never reformats a disk that already has a filesystem.

The checks: the same hostname, image and podman checks as acquire01, then
- only the lab NIC exists;
- no IPv4 or IPv6 default route;
- `https://quay.io/v2/` is unreachable;
- a public IP (1.1.1.1:443) is unreachable, which proves there's no route and not just no DNS.

A second run reports `changed=0`.

### 7. GitLab CE and its runner on vet-git01 (VM)

`gitlab.yml` and its companions run on every GitLab in `gitlab_servers`: vet-git01 here, and dmz-git01 from step 9. Add `--limit vet-git01` to run one. What differs per instance is in [inventory/host_vars/](inventory/host_vars/).

GitLab arrives before the chain that should deliver it, so its images are a
recorded **bootstrap exception**: copied once from upstream into the lab
registry, then pulled from there by digest. The list, with each upstream
pin and amd64 digest, is `bootstrap_images` in
[group_vars/all.yml](inventory/group_vars/all.yml): GitLab CE 19.6.1 (the
catalog carries EE at the same version), gitlab-runner, the runner's helper
image and an AlmaLinux 10.3 minimal job image.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/bootstrap_images.yml   # PXE VM: upstream -> 10.77.0.10:5000/bootstrap/
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml             # vet-git01; first boot takes 5-10 minutes
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_checks.yml      # proves P1-F1-S3's acceptance criteria
```

`gitlab.yml`:
- makes an EC P-384 key on vet-git01, and has the lab CA sign its certificate (IP `10.77.0.130`, DNS `vet-git01`);
- pulls the bootstrap images and runs GitLab and the runner as Quadlets
  (`/etc/containers/systemd/gitlab{,-runner}.container`, data under
  `/var/lib/gitlab` and `/var/lib/gitlab-runner`);
- uses the API to create the group `supply-chain` with the projects `catalog`, `manifests` and
  `bundles`, each with `main` protected (push: no one; merge: Maintainers;
  no force push);
- registers a group runner (`vet-git01-podman`, docker executor on the host's
  podman socket, `pull_policy = never`).

A second run reports `changed=0`.

Secrets are made on first use beside the other lab secrets
(`~/bootc/lab/.lab-secrets/gitlab-*`): the root password, Ansible's API token,
and the `vet-dev` password that the checks use. Each GitLab has its own set: dmz-git01's
start with `dmz-git01-` (`gitlab_secret_prefix`). Don't run these playbooks
with `-vvv`: at that level Ansible prints the API token in each request's headers.

GitLab is at `https://10.77.0.130` (Git over SSH on port 2222). The lab switch is private, so to reach it
from Windows, tunnel through the PXE VM: `ssh -N -D 127.0.0.1:1080 labadmin@<PXE uplink IP>`, then use a browser
whose SOCKS5 proxy is `127.0.0.1:1080` (the same tunnel reaches dmz-git01 at `https://10.77.0.121`).

Backup and restore (the data stays on vet-git01 for now):

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_backup.yml                         # prints BACKUP=<name>
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_backup.yml -e gitlab_restore=<name>
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml                                # re-registers the runner if needed
```

A backup is GitLab's tar plus a copy of `gitlab-secrets.json`, both in
`/var/lib/gitlab/data/backups/`. The commands to run by hand are in the playbook's header.

### 8. Target A's manifest, validated in the enclave (VM)

The vetting enclave's GitLab gets two seeds (P1-F1-S4). Each one arrives as a merge request:
- **`supply-chain/catalog`:** this repo's `catalog/` tree (entries, schemas,
  validators), so manifests can be checked against a reviewed catalog. This seed is the
  first copy only. Since P1-F1-S5 the DMZ catalog also arrives as an import merge request
  (step 12 sends it, step 13 opens the MR), and a person merges it.
- **`supply-chain/manifests`:** target A's manifest,
  [lab/seed/manifests/target-a.yaml](seed/manifests/target-a.yaml). After the seed, the
  manifest's home is GitLab, not this repo.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml                # PXE VM: build the validators' image (and acquire-tools)
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml                       # pull it; CI variable, job-token access
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml -e gitlab_seed_merge=true
lab/run-tools.sh ansible-playbook lab/playbooks/manifest_checks.yml              # proves P1-F1-S4's acceptance criteria
```

- **`catalog-tools`** ([catalog/tools/Containerfile](../catalog/tools/Containerfile)) is the
  same pinned Python image and hash-pinned requirements that GitHub CI uses, plus git. It is a
  *built* bootstrap item. The build input hash names its tag, and its digest is pinned in
  `bootstrap_built_images` ([all.yml](inventory/group_vars/all.yml)). If the inputs change, the
  playbook builds, pushes and stops, and prints the new digest to pin.
- **`catalog` pipeline:** runs the unit tests and `validate_catalog.py`.
- **`manifests` pipeline:** clones `catalog`'s main with its job token and runs *that* copy's
  `validate_manifest.py` on every manifest. The tooling is therefore reviewed with the catalog.
- **Merging:** both projects merge MRs only after their pipeline passes.
- **The seed playbook:**
  - Without `gitlab_seed_merge`, it only opens the MRs, so a Maintainer can review and merge them.
  - A project whose main already has the seed's files is left alone.

### 9. The DMZ GitLab, dmz-git01 (Windows, then the VM)

The DMZ has its own GitLab (P1-F2-S0, plan P.12). It holds the catalog's working copy and,
from P1-F2-S1, the acquire pipeline. A runner can't use vet-git01's GitLab, because it would
be polling into the vetting enclave. dmz-git01 is as untrusted as the rest of the DMZ: it
holds no signing keys or enclave credentials, it has its own secrets, and it has no uplink.
Only acquire01's runner needs to reach it. The enclave firewall ([section 20](#20-the-enclave-firewall-p1-f0-s4-vm))
makes dmz-git01 accept only the management address and acquire01's runner. Credentials still
keep it out of the vetting enclave, and the zones add the network rule.

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name dmz-git01   # registered in step 3
```

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml --limit dmz-git01        # no internet path
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit dmz-git01          # waits for the install, then first boot
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01 -e gitlab_seed_merge=true
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_checks.yml --limit dmz-git01
```

- **Projects:**
  - `supply-chain/catalog`: protected main, MR-only, and it merges only when its pipeline passes. The pipeline runs the tests, the validator and `check_closure.py` ([lab/seed/dmz-catalog/.gitlab-ci.yml](seed/dmz-catalog/.gitlab-ci.yml)).
  - `supply-chain/acquire`: the acquire pipeline (step 10).
- **The catalog's working home:** after the seed, it's this project, and changes are made there by MR ([catalog/CHANGING.md](../catalog/CHANGING.md)). This repo's `catalog/` keeps the seed copy and the tools' source.
- **The local runner** (`dmz-git01-podman`) validates catalog MRs. It also takes untagged jobs from any branch of any project, but those jobs see no protected variables. Acquire jobs run on acquire01's runner (step 10); they need the tag `acquire`, which the local runner doesn't have.
- **Manifests stay out of the DMZ:** they live only in the vetting enclave, and the DMZ never holds them.
- **Reaching it:** the same SOCKS tunnel as step 7 reaches `https://10.77.0.121`. The root password is in `~/bootc/lab/.lab-secrets/dmz-git01-gitlab-root-password` on the PXE VM.
- **Backup:** `gitlab_backup.yml --limit dmz-git01`. A restore always needs `--limit`.

### 10. The acquire runner on acquire01 (VM)

Every acquire job runs in a brand-new container on acquire01 (P1-F2-S1). acquire01 itself
is long-lived and image-managed; only the job containers are disposable.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml                    # acquire-tools, once
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01 -e gitlab_seed_merge=true
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_runner.yml
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_runner_checks.yml           # proves P1-F2-S1's acceptance criteria
```

- **Rootless:** gitlab-runner runs as a user Quadlet (`/etc/containers/systemd/users/<uid>/`)
  for the user `gitlab-runner`. That user has no sudo and no login shell, and lingers, so the
  runner starts at boot. The runner talks to that user's podman socket, so every job container
  is rootless too. The runner, helper and job images are pulled by digest into that user's storage.
- **Registration:** a project runner on dmz-git01's `supply-chain/acquire`, made through the
  API on the control node: tags `dmz,acquire`, no untagged jobs, protected refs only, locked
  to the project. Only its `glrt-` token reaches acquire01. The admin token never does.
- **A fresh container per job** ([config template](playbooks/templates/gitlab-runner-config.toml.j2)):
  - `acquire-tools` ([Containerfile](images/acquire-tools/Containerfile)) is the default image and the only one a job may name, as its image or as a service.
  - `pull_policy = never`, so nothing is pulled at job time.
  - There is no cache and no volume. The build directory is a temporary volume, removed with the job.
- **The pipeline** ([lab/seed/dmz-acquire/.gitlab-ci.yml](seed/dmz-acquire/.gitlab-ci.yml)):
  - It runs on acquire01 only from protected `main`. Three things start it: the schedule `acquire (nightly)` (02:00 UTC, on because P1-F3-S2's intake job cleans up drops), a run by hand, and a merge to the DMZ catalog's `main` (P1-F2-S8). A branch can still run untagged jobs on dmz-git01's local runner, without protected variables.
  - Its first job, `fresh-container`, fails if anything from an earlier job survived.
- **The checks:**
  - a branch whose job asks for the runner stays pending;
  - a job that names another image is refused;
  - two scheduled runs use different containers and leave nothing behind;
  - no PAT, no unexpected CI/CD variable, and no signing key on acquire01 or dmz-git01.
  - The checks create and delete test branches. Their pipelines stay in the project's history.

#### Renovate on acquire01: P1-F1-S10 (VM)

Renovate proposes catalog updates in the DMZ (P1-F1-S10). It needs its own project, token and runner registration. Run these after step 10, in this order:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit dmz-git01                  # makes the supply-chain/renovate project
lab/run-tools.sh ansible-playbook lab/playbooks/renovate_bot.yml                              # bot token and CI variables
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01                           # config.js and the CI file (opens merge requests)
lab/run-tools.sh ansible-playbook lab/playbooks/bootstrap_images.yml                          # puts the Renovate image in the registry
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_runner.yml                            # second registration and the daily schedule
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_runner_checks.yml                     # the acquire runner is unchanged
```

- The seed run opens merge requests. Add `-e gitlab_seed_merge=true`, as in step 10, to merge them too.
- `renovate.json` reaches the live DMZ catalog by an ordinary merge request, because the catalog's seed runs only once.
- The token lasts 364 days. To rotate it, run `renovate_bot.yml` again with `-e renovate_rotate=true`.
- What Renovate can and can't find, its limits, and how to work its merge requests are in [catalog/RENOVATE.md](../catalog/RENOVATE.md).

### 11. Nexus and the intake on vet-store01 (VM)

vet-store01 holds the vetting store (P1-F3-S1): Nexus CE with its five repositories and
service accounts, and the DMZ's one way in, an upload-only gateway. Nexus itself publishes no
host port; two Caddy proxies on a private podman network front it.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/bootstrap_images.yml                 # Nexus and Caddy images, once
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml                            # Nexus, caddy-nexus (443, 5002, 5003), caddy-intake (8443)
lab/run-tools.sh ansible-playbook lab/playbooks/nexus_checks.yml                     # proves the acceptance criteria on vet-store01
lab/run-tools.sh ansible-playbook lab/playbooks/intake_credential.yml                # the dmz-intake password to dmz-git01's CI/CD variables
lab/run-tools.sh ansible-playbook lab/playbooks/intake_reach_checks.yml              # a DMZ job container uploads through the gateway
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy.yml                  # home-lab-only: Squid on the PXE VM, so Nexus can upload telemetry (see the exception below)
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy_checks.yml           # proves the proxy works and stays narrow
lab/run-tools.sh ansible-playbook lab/playbooks/intake_credential.yml -e intake_rotate=true   # rotate it
```

- **`nexus.yml` serves two stores since P1-F7-S1.** It runs on `nexus_hosts`, so add `--limit vet-store01` to the commands above when you mean only the vetting store. Step 17 has target A's.
- **The intake credential:** the `dmz-intake` password lives in `nexus-dmz-intake-password` in the lab secrets dir on the provisioning VM. In the lab that directory is the vetting enclave's home for it. `intake_credential.yml` puts it where it is used:
  - in Nexus, and as a bcrypt hash that `caddy-intake` checks logins against (with a sha256 marker, so the hash is regenerated only when the password changes);
  - in four CI/CD variables on dmz-git01's `supply-chain/acquire`: `INTAKE_TOKEN` (the password; protected, masked, raw), `INTAKE_USER`, `INTAKE_URL` (both protected) and `INTAKE_CA` (the lab CA, a file variable; protected). That is the only change it makes in the DMZ, through dmz-git01's API.
- **Its scope (#50):** `INTAKE_TOKEN` has the environment scope `drop/*`, so only the jobs that send a drop get it: `acquire-oci`, `-rpm`, `-raw`, `-feed` and `-ocp`. `unit-tests` and `fresh-container` get nothing. That way an attack on one job doesn't hand over every secret. `intake_credential.yml` sets the scoped copy, and there is one copy only. A future `drop/catalog` job (#56) is covered by `drop/*`, so it needs no change here. The other three variables hold no secret and keep the default scope. How to move an older deploy over is in [section 14](#14-openshift-operators-with-oc-mirror-p1-f2-s6-vm).
- **Rotation:** `-e intake_rotate=true` writes a new random password to the secrets file first, then updates Nexus, the Caddy hash (restarting `caddy-intake`) and `INTAKE_TOKEN`. The old password gets 401 at the gateway from then on. Without the flag a second run changes nothing.
- **The checks:** `intake_reach_checks.yml` reads the four variables back (flags and values, never printing the token), and from a throwaway rootless container on acquire01, run as the runner user from the `acquire-tools` image, uploads a 1 KB file to the intake with them (201). It deletes the test upload through caddy-nexus as admin.
- **Port table:** the same checks print which of 22, 80, 443, 2222, 5000, 5002, 5003 and 8443 that job container can reach on each lab host. It is asserted: the ports open to the management address (22, 80, 5000) and the named flows from `lab_fw_exceptions` must be reachable, and everything else must be refused (P1-F0-S4).
- **The secrets key (#52):** Nexus encrypts the secrets it stores (such as passwords for upstream repositories) with a key. Out of the box it uses a built-in key that everyone has, and its Status page warns about it. `nexus.yml` replaces it with a lab key:
  - the key is made once in `nexus-secrets-key` in the lab secrets dir, beside the other passwords;
  - on vet-store01 it sits in `/var/lib/nexus-secrets/secrets.json`, outside the data directory, mode 0400 for Nexus's user only; the container sees it read-only, and `nexus.properties` points at it;
  - while a status check says secrets still use the old key, the playbook asks Nexus to re-encrypt them, then waits until the checks pass. `nexus_checks.yml` fails if the warning comes back.
  - **Back up the key with the lab secrets.** Without it, Nexus can't read any secret it stored, and a copy of the data directory is no use on its own.
  - Changing the file restarts Nexus, which also puts its next telemetry upload off by a day (#33).

### Home-lab-only exception: Nexus telemetry proxy (#33)

**This is for the home lab only. A production enclave must not copy it.**
Production is to run Nexus Pro under Sonatype's air-gapped terms, once they are confirmed in writing. It has no path from an enclave to the internet.

- **What it is:** a small Squid proxy on the PXE VM (`10.77.0.10:3128`). It lets the Nexus hosts open an encrypted tunnel to two Sonatype hosts, `nxrm.telemetry.sonatype.com` and `license.telemetry.sonatype.com`, on port 443.
- **Why:** Nexus Community Edition 3.97 and later must upload "base telemetry" to Sonatype. After 30 days without an upload it goes read-only. For this lab that would start around 2026-12-22. Older releases have a similar rule (3.94 to 3.96 have a 10-day grace).
- **What it allows:** only the Nexus hosts may use the proxy: vet-store01 and, since P1-F7-S1, tgta-import01 (see step 19 for its own switch). It may only open tunnels, only to port 443, and only to those two Sonatype hosts. Everything else is refused and logged in `/var/log/squid/access.log` on the PXE VM.
- **What it does not change:** vet-store01 and tgta-import01 still have no uplink, no default route and no DNS. Squid listens on the lab address only, never on the uplink. The firewall rule is in the `internal` zone, and the `public` zone gets nothing.
- **How Nexus uses it:** Nexus needs two settings, because it has two HTTP clients. One is its own proxy setting, set through the API. The other is Java's `-Dhttps.proxyHost` and `-Dhttps.proxyPort` flags in the Nexus Quadlet.
- **The switch:** `lab_telemetry_proxy` in `lab/inventory/group_vars/all.yml`. It is `true` by default. The playbooks read it as a boolean, so `-e lab_telemetry_proxy=false` also turns it off.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy.yml          # Squid and its firewall rule on the PXE VM
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml                    # Nexus's proxy setting and Java flags (restarts Nexus if they changed)
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy_checks.yml   # read-only checks (sends test requests through the proxy)
```

`lab_health.yml` also checks that the last upload is 7 days old or newer. Nexus reports "Baseline Telemetry" as healthy even if it never uploaded, so the check reads the message. The first upload may take a day or more. Until then the telemetry check fails on purpose.

**When to back it out:**

- the lab moves to Nexus Pro under an air-gapped exemption;
- Sonatype drops the telemetry rule for Community Edition;
- Nexus leaves the lab;
- or Joe decides the lab can go read-only.

Know the cost first. With no uploads, Nexus goes read-only after 30 days.

**How to back it out:**

1. Set `lab_telemetry_proxy: false` in `lab/inventory/group_vars/all.yml`. For a test, pass `-e lab_telemetry_proxy=false` to each command below instead.
2. Run `telemetry_proxy.yml`. It stops Squid, removes the package and closes the firewall rule. It keeps `/var/log/squid` as a record.
3. Run `nexus.yml`. It turns off Nexus's HTTPS proxy and removes the Java flags. Nexus restarts, and `nexus.yml` waits until Nexus is writable again.
4. Run `telemetry_proxy_checks.yml`. In the off form it checks that Squid, the rule and Nexus's proxy are all gone, and that vet-store01 still has no route or DNS.
5. Optional: on the PXE VM, delete `/etc/squid/squid.conf.rpmsave`. Removing the package can leave it behind.

The back-out was tested once and re-applied on 2026-11-23. Nexus's off-form API call wasn't needed and didn't run, because Nexus was already in the off state. To turn the exception back on, set the switch to `true` (or drop the `-e`) and run the same three playbooks in the same order.

**The air-gap clash:** bootc-airgap's `lab_airgap.yml -e airgap=on` blocks new outbound connections from the PXE VM, so it also blocks telemetry. The 30-day grace covers short spells. Turn the air gap off again before the grace runs out.

### 12. The drop: P1-F2-S5, one drop per kind from P1-F2-S8 (VM)

The acquire pipeline builds one drop for each kind of content. A drop is one folder in `intake-raw` on vet-store01, named `drop-<yyyymmdd>-<pipeline number>-<kind>`. The date is the pipeline's creation time in UTC.

Six acquire jobs make six kinds: `acquire-oci`, `acquire-rpm`, `acquire-raw`, `acquire-feed`, `acquire-ocp` and `acquire-catalog`. Each job does its whole path alone: read the ledger, acquire, upload, seal, then write the ledger. There is no separate seal job. A job seals by uploading `SHA256SUMS` last. The vetting side (P1-F3-S2) counts a drop as finished only when that file is there. The intake itself checks nothing.

- **`raw` and `feed` share one script.** `acquire_raw.py` takes `--kind raw` or `--kind feed`. The `feed` job holds ClamAV and the Grype database. Their files go under `content/feed/` and `records/feed/`.
- **`oci` and `rpm` drops carry vendor evidence (#57).** The files sit under `evidence/<eco>/<name>/`. They are `index-manifest.json` for every image, and `cosign.pub` and `cosign-signature.json` for an image with a cosign key. An rpm entry with a new package adds `gpg-key.asc`, and one with a pinned metadata key also adds `gpg-metadata-key.asc`. A whole-repo entry adds its key files on every run, because its metadata travels every run. The DMZ fetches the signature right after it checks it, and the enclave verifies it offline against the pinned key. Each file has a record in `records/<eco>/`, and `SHA256SUMS` lists them. Keyless images carry only the index manifest, because Sigstore keyless can't be checked offline yet. Only new drops carry evidence. Resend an older item with `RESEND`.
- **`acquire-rpm` has two shapes of entry (P1-F2-S9, #82).** A subset entry names its builds and is fetched with `dnf download`. A whole-repo entry (`source.whole_repo: true`) takes every package the repo's `primary.xml` lists.
  - **Signed metadata first.** `repomd.xml` must verify against a pinned key, the package key or the entry's metadata key (#58). If it doesn't, the entry fails with `METADATA_SIGNATURE_REQUIRED` before any download. An entry with a metadata key pinned never falls back to the package key. A wrong metadata key file is `METADATA_KEY_MISMATCH`.
  - **Checks before any download.** Every package's checksum must be sha256, and its `location href` must be safe. Its file name must be unique and at most 120 characters. Its NEVRA must fit the record schema (`NEVRA_UNSUPPORTED`). A bad repo then fails in seconds.
  - **Fetch.** The script fetches each package by its `location href`, four at a time, each streamed to disk. A download that fails (a 404, a short file, a network error) gets 3 tries, after 5 and then 20 seconds, then `DOWNLOAD_FAILED`. A check failure is never retried. Every package still passes `rpmkeys -K` against the package key only.
  - **All or nothing.** If any package fails, the run keeps checking the rest and then exits 1. The job pushes, seals and records nothing, so a drop is always a whole snapshot. The job has a 3 hour timeout.
  - **Only new builds travel.** Run after run, the ledger skips every package it already sent and prints one `SKIP` line each. The metadata and the key files go in every run.
  - **The BaseOS snapshot is off.** `almalinux-10-baseos-snapshot` is a comment-only catalog entry. Whole repos were proven once on AlmaLinux 10.3 BaseOS on 2026-11-28, then turned off in the nightly run. See [catalog/CHANGING.md](../catalog/CHANGING.md), section C.
- **A kind that fails doesn't stop the others.** `acquire-rpm` can fail while `oci`, `raw`, `feed`, `ocp` and `catalog` seal and cross.
- **A kind with nothing new sends no drop.** The job prints `NOTHING NEW <kind>` and passes. It uploads nothing, seals nothing and writes no ledger file. A `feed` drop crosses every run, because feeds are never skipped.
- **`catalog` is the DMZ catalog itself (P1-F1-S5).** `acquire-catalog` sends one git bundle of the catalog's `main`, with full history, in `drop-<yyyymmdd>-<n>-catalog`. It clones in full, because the enclave checks ancestry.
  - **The catalog pin.** The ledger key is `catalog:<tree id of catalog/>`, and the pin id is `dmz-catalog`. A commit that changes only files outside `catalog/`, such as the repo's CI file or its root README, has the same tree, so nothing is sent. Docs inside `catalog/` (its README, CHANGING.md, SIZING.md) change the tree, so they do cross.
  - **A revert crosses again.** The ledger skips only the newest catalog drop's tree. A revert to an earlier tree is sent as a new drop.
  - **`RESEND=dmz-catalog`** sends it again, and so does `RESEND=all`. It is the only way to recover after the enclave refuses an import, because the DMZ's ledger already counts that tree as sent. See [catalog/CHANGING.md](../catalog/CHANGING.md), step 8.
  - **Deploy order (P1-F1-S5).** The catalog's schema change (ecosystem `catalog`) first, then the intake's change, then acquire's. The schema comes first because the catalog drop's record is checked against it. The intake comes before acquire so it can read a catalog drop's name before one is sent.
- **Each job has its own `resource_group`.** Two pipelines can't run the same kind at once, so a merge-triggered run and the nightly run can't send the same pin twice.

**The schedules** on dmz-git01's `supply-chain/acquire`. Only the nightly one is active. A person or a check plays the other two by hand.

| Schedule | Use |
|---|---|
| `acquire (nightly)` | The real run, at 02:00 UTC, with no variables. It sends what the ledger says is new, plus the feeds. Active since P1-F3-S2 (Joe, 2026-11-24). Since S8 it no longer sets `ACQUIRE_OCP=false`, because the ledger skips an OpenShift entry already sent. |
| `acquire checks (no upload)` | Sets `DROP_PUSH=false`. The S1 to S4 check playbooks play this one. The jobs read no ledger, so they acquire everything. They upload, seal and record nothing. |
| `acquire drop checks` | Used only by `acquire_drop_checks.yml` and `acquire_changed_checks.yml`. They set and clear its variables for each run. |

**A merge to the catalog starts a run too.** The catalog's `trigger-acquire` job starts a pipeline in `acquire` (source `pipeline`) after `validate-catalog` passes on `main`. That run acts as the person who merged, so the merger needs Maintainer or higher on `acquire`. In the lab, `root` has access 50. Merge the acquire project's change before a catalog change that depends on it. See [catalog/CHANGING.md](../catalog/CHANGING.md).

**Variables that steer a run** (a schedule or a manual run may set them):
- `DROP_PUSH`: `true` by default. `false` reads no ledger, acquires and checks everything, and uploads, seals and records nothing.
- `RESEND`: empty by default. `all`, or a comma-separated list of catalog entry IDs. Those entries are acquired and sent again, whatever the ledger says. An ID that isn't in the catalog fails every job with `ERROR RESEND_UNKNOWN`, before any download. For a whole-repo entry it clears only that entry's `rpm-repo:<id>:` keys, never a subset entry's `rpm:` keys on the same repo URL. The drop's ledger file says `"resend": true`.
- `ACQUIRE_OCP`: `true` by default. `false` skips `acquire-ocp` on a run by hand: no oc-mirror, no drop and no ledger write. Any other value fails with `BAD_ACQUIRE_OCP`. The nightly schedule doesn't set it any more.
- `ACQUIRE_ONLY_OCI`, `ACQUIRE_ONLY_RPM`, `ACQUIRE_ONLY_RAW`, `ACQUIRE_ONLY_FEED`, `ACQUIRE_ONLY_OCP`: limit that job to one catalog product ID. The CI passes a single `--only`, so it takes one ID per job, not a list. `ACQUIRE_ONLY_RAW` means the URL entries, and `ACQUIRE_ONLY_FEED` the feeds.
- `DROP_BUDGET_GIB`: it can only lower the catalog's `budget_gib` (25). A higher value is ignored. The budget is checked for each drop.

**The ledger of sent pins.** The `sent` branch of `acquire` holds one file for each sealed drop, `sent/<drop>.json`. It lists the pins that drop sent. A pin key is one line of text: `oci:<repo>@<index digest>:<platforms>`, `rpm:<repo url>:<nevra>` (a subset entry), `rpm-repo:<entry id>:<nevra>` (a whole-repo entry), `raw:<url>:<sha256>` or `ocp:<hash of the entry's source and verification>`. A feed has no key.
- **How a job uses it.** It reads every file at the start, and the acquire script skips a pin whose key is listed. It prints `SKIP <id> <key> sent in <drop>`. A file that isn't valid fails the job with `ERROR LEDGER_INVALID`. A broken ledger must never lead to a silent skip or a silent resend.
- **No new secret.** The job pushes with `CI_JOB_TOKEN`. The token goes to git only through scoped environment settings, never the command line, and is hidden from any error text.
- **The branch is protected.** Push and merge need Maintainer, and force push is off. The project setting `ci_push_repository_for_job_token_allowed` is on. `acquire_runner.yml` makes the branch from `main`, protects it and turns the setting on. It re-applies them when they drift. `acquire_runner_checks.yml` asserts all three, and that every schedule's owner is an admin or a Maintainer.
- **Only sealed pins are recorded.** A drop that never sealed marks nothing, so no pin is held back for a drop that never arrived.
- **A wrong ledger can't let content in.** An extra key holds a pin back. A missing key sends it again. Vetting checks every file whatever the ledger says. `RESEND` undoes either one.
- **The RPM key has no sha256:** it is `rpm:<repo url>:<nevra>`. The repo's metadata travels with any new build. The entry is skipped only when every build in it was sent.
- **A whole-repo entry has its own key space.** Its key is `rpm-repo:<entry id>:<nevra>`, so a whole-repo entry and a subset entry on the same repo URL never share a key. A whole-repo entry's metadata and key files cross on every run, even when every package was sent, so each drop holds a whole snapshot.

**Rules to know:**
- **A retry of a job that already uploaded gets 409 and needs a new pipeline.** The intake repository allows each path once (`ALLOW_ONCE`), and the DMZ's account cannot overwrite. So a retry that uploads a file the first attempt already sent is refused with 409 on its first upload.
  - It means nothing changed at the intake. The drop stays as the first attempt left it. The retry fails before it seals or writes the ledger.
  - If the first attempt sealed and only the ledger write failed, no retry can record it. If the first attempt failed part way, the drop has no `SHA256SUMS` and never seals. Either way, start a new pipeline.
  - If the catalog changed between the runs, a retry could add new files to a sealed drop. The vetting side treats `SHA256SUMS` as the closed list, so it ignores or rejects those files (P1-F3-S2).
  - A job that failed before uploading anything, such as a vendor download flake, can be retried in the same pipeline. The ledger is written only after the seal, so that is safe. This was reasoned from how the jobs work, not tested live.
- **A failed ledger push after the seal fails the job, and the next run sends those pins again.** See the next paragraph.
- **An `ACQUIRE_ONLY_*` run with `DROP_PUSH=true` seals a smaller drop** and records only the pins it sent. It is valid, just not the whole catalog.
- **Unsealed partial drops stay on vet-store01 for 24 hours.** A failed job can leave files with no `SHA256SUMS`. The DMZ cannot remove them. The intake job deletes them 24 hours after their newest file (P1-F3-S2).
- **Disk:** the first run under S8 starts with an empty ledger, so it sends everything once. That is about 7 GiB, plus about 4.9 GiB of OpenShift. After that, a run sends only what changed, plus the feeds. Vet-store01's Nexus disk is 200 GB. Check free space before many runs.

**If the ledger push fails.** `ledger.py write` runs after the seal, so the drop has already crossed. It clones `sent`, adds `sent/<drop>.json`, commits as `acquire-bot` and pushes.
- **If another job pushed first** (a non-fast-forward refusal), it fetches the new tip, rebases its commit on it and pushes again. It makes up to 5 push attempts. There are never content conflicts, because each drop has its own file.
- **Other refusals fail with `ERROR GIT_FAILED`** and git's own text. A 403 fails at once; common causes are the job-token push setting being off, or a merger below Maintainer. A refusal whose text says "rejected", such as a server hook's, is retried like a non-fast-forward, so it fails after 5 attempts. So does a fifth non-fast-forward.
- **The job then fails, and the drop is not recorded.** The intake loads the drop normally. The next run sends those pins again, which is a duplicate and never a loss. A duplicate `ocp` entry adds about 4.9 GiB to quarantine, because oc-mirror's archive has new bytes every run.
- **What a person does:**
  1. Read the job log for the error and fix the cause. For a 403, run `acquire_runner.yml` to put the setting back, and check the starter's role on `acquire`.
  2. Don't retry the job. It gets 409. Start a new pipeline: wait for the nightly run, or use Run pipeline on `main`.
  3. To avoid a costly duplicate such as `ocp`, a Maintainer can add the missing `sent/<drop>.json` to `sent` by hand. The job keeps `pins-<kind>.json` and `part-<kind>.json` as artifacts for 60 days. This is untested, and a file in the wrong shape makes every later job fail with `LEDGER_INVALID`.

**The checks.** Two playbooks prove the drop and the ledger.

`acquire_drop_checks.yml` (S5, reworked in S8) plays full drops with `RESEND=all`, so a full ledger can't make a kind say `NOTHING NEW`. It proves:
- every job passes, and in each sealed drop every file in Nexus has the sha256 in `SHA256SUMS`, with no missing or extra file;
- records and content match;
- `SHA256SUMS` was each drop's last `PUT` in `caddy-intake`'s log;
- a retry of `acquire-raw` gets 409 and changes nothing;
- `ACQUIRE_ONLY_RPM=no-such-product` fails `acquire-rpm`, leaves its drop with no `SHA256SUMS`, and the other kinds still seal;
- `DROP_BUDGET_GIB=1` fails a job before it uploads and leaves no seal in its drop;
- the no-upload schedule still has only `DROP_PUSH=false`.

Its last run under S8 passed on 2026-11-25, 05:45 to 05:59 UTC, in the regression run. It takes a few hours when it plays every kind in full. It clears the schedule's variables at the end, even if a check fails.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_drop_checks.yml
```

`acquire_changed_checks.yml` (S8) proves six things. Run `acquire_runner.yml` first, and merge the intake, acquire and catalog changes first, in that order.
1. **The ledger is set up.** `sent` is protected, the job-token push setting is on, and `acquire_job_secrets` is exactly the two names.
2. **Two runs.** Run 1 (`RESEND=all`) seals six drops and writes six ledger files. Run 2 prints `SKIP` lines and `NOTHING NEW` for `oci`, `rpm`, `raw`, `ocp` and `catalog`, and seals only a `feed` drop.
3. **A catalog change by MR.** The merge starts an acquire run, and only that entry's kind seals a drop, plus the feeds and the catalog (its tree changed).
4. **A resend.** `RESEND=<id>` sends that entry again, and its ledger file says `"resend": true`.
5. **One kind fails, the others cross.** `ACQUIRE_ONLY_RPM=no-such-product` fails `acquire-rpm`, and it writes no ledger file and no `SHA256SUMS`.
6. **The intake loads every drop.** After the hourly run, each drop sealed in checks 2 to 5 is `loaded` in the `drops` ledger.

Its last run passed on 2026-11-25. Checks 1, 2, 4, 5 and 6 ran from 03:41 to 04:32 UTC:
- check 2: pipeline 158 (run 122, `RESEND=all`) sealed five drops, `drop-20261125-122-*`. Pipeline 159 (run 123) printed `SKIP` lines, said `NOTHING NEW` four times, and sealed only `drop-20261125-123-feed`;
- check 4: pipeline 160 (run 124, `RESEND=syft`) sealed `drop-20261125-124-raw`, with `"resend": true`;
- check 5: pipeline 161 (run 125) failed `acquire-rpm` and sealed `drop-20261125-125-oci`, `-raw` and `-feed`;
- check 6: all 11 drops were loaded on vet-git01.

Check 3 ran in two passes. Pass 1 (about 04:34 UTC) opened catalog MR !17, which moves the `ocp-operators` index pin. After the merge, pass 2 (to 05:26 UTC) saw pipeline 126 (source `pipeline`) seal only `drop-20261125-126-ocp` and `drop-20261125-126-feed`, and both loaded. The regression run followed: every S1 to S6 check and both intake checks pass on the final code. A pipeline started by a catalog merge, #178 (run 138), said `NOTHING NEW` four times and sealed `drop-20261125-138-feed`.

The merge in check 3 needs Joe's approval, so it runs in two passes (see the playbook's header). Check 2 sends about 12 GiB, and check 5 about as much again. Don't run it across 02:00 UTC: the nightly run would add a pipeline of its own.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_changed_checks.yml -e s8_change_entry=<file>.yaml -e s8_change_src=/work/catalog/entries/<file>.yaml
```

`s8_change_src` is the container path of the new entry file. `run-tools.sh` mounts the repo at `/work`, so put the file under the repo. A relative path is looked up beside the playbook and fails.

### Running the checks together

- Don't run `intake_drop_checks.yml` within an hour of `acquire_drop_checks.yml` or any large upload. Nexus's blob cleanup marks only blobs made about an hour earlier. Until then, check 12c finds extra blobs and fails. It failed this way on 2026-11-25, and it passed once the uploads were over an hour old.
- The intake schedule's cron is minute 17, but its pipelines appear at about :23. GitLab's schedule worker runs on its own 10-minute cycle (:03, :13, :23, and so on). Allow for that when you wait for a drop to load.
- A catalog merge starts an acquire run. Don't let one overlap an intake check.

### 13. The vetting-side intake job: P1-F3-S2 (VM)

A job on vet-git01 takes each finished drop out of `intake-raw`, checks it, and loads it into quarantine. It writes one record per drop to a ledger. Nothing is loaded unless the whole drop passes. The job's own README is `lab/seed/intake/README.md`.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml                    # intake-log, intake-logger, the compact task
lab/run-tools.sh ansible-playbook lab/playbooks/intake_logger.yml            # the log timer on vet-store01
lab/run-tools.sh ansible-playbook lab/playbooks/intake_job.yml               # runner, ledger branch, variables, schedule
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml -e '{"gitlab_seed_update":["intake"]}' -e gitlab_seed_merge=true
lab/run-tools.sh ansible-playbook lab/playbooks/intake_drop_checks.yml       # the proof (about two hours)
```

- **What it does.** Each run lists `intake-raw`, skips any drop that already has a record, and checks each sealed drop. The quick checks use Nexus's own sha256 for each file. The full check downloads the files and hashes them again. A drop that passes is loaded and its intake copy is deleted. A drop that fails gets a `rejected` record and stays for review.
- **When it runs.** The schedule `intake-drop` is set to minute 17 of every hour (UTC), on `main`. Its pipelines appear at about :23, so plan around :23. `intake_job.yml` creates it. Run it with `-e intake_schedule_active=false` to keep it off.
- **The two times, and why.**
  - A drop with no `SHA256SUMS` is deleted 24 hours after its newest file arrived (`INTAKE_UNSEALED_HOURS`). A healthy pipeline seals within minutes. The window leaves time for a person to retry a failed job by hand.
  - A rejected drop is kept 7 days from the reject (`INTAKE_REJECTED_DAYS`). That covers a weekend plus a working week for someone to look at the bytes. The record keeps the reasons after the bytes are gone.
- **Run it by hand.** In `supply-chain/intake`, open Build, Pipelines, Run pipeline, pick `main`. It must be `main`, because only protected branches reach the intake runner. To change a time for one run, add the variable in that form.
- **Report-only mode.** Set `INTAKE_DRY_RUN` to `true` when you run the pipeline. The job prints a `PLAN` line for each drop, loads nothing, writes no record and deletes nothing. Use it first when you change a time.
- **Read the ledger.** The ledger is the `drops` branch of `supply-chain/bundles`. `drops/<drop name>.json` is one record. Read `status`, `reasons`, `sources` and `intake_removed_at` first. Each record is also a commit, so the history shows when it was written.
- **Where the content goes.** Raw files go to `quarantine-raw/sha256/<hash>/<name>`. Images go to `quarantine-docker`, one repository per product. Each drop's own files, including `evidence/` files, and an `index.json` go to `quarantine-raw/drops/<drop>/`. The index is written last, so a half-loaded drop has none.
- **The log timer.** The job learns each drop's source address from a summary that the intake logger writes to `intake-log`. The logger runs every minute, so a drop's summary can lag by up to a minute. The job skips a sealed drop until its summary shows the `SHA256SUMS` upload.
- **The checks.** `intake_drop_checks.yml` runs real pipelines on vet-git01:
  - a report-only run, then the real run on the real test drops 78 to 88 (it downloads about 16 GiB, so allow 90 minutes);
  - small synthetic drops, built by `playbooks/files/make_test_drop.py` and uploaded through `caddy-intake` from a job container on acquire01 (one from the PXE VM, for the wrong source): good, one byte changed, an extra file, a missing file, a file after the seal, no seal;
  - the cleanup times (`INTAKE_UNSEALED_HOURS=0`, `INTAKE_REJECTED_DAYS=0`), a rerun that changes nothing, late bytes under a handled name, and a run with Nexus stopped, which must fail and leave no record;
  - the compact task: space comes back after a drop is deleted;
  - from acquire01, `intake-log` and the other Nexus paths answer 403.

  **Don't run it across 02:00 UTC.** The nightly acquire drop would arrive mid-run, and the checks' own runs would load it, so "a rerun changes nothing" fails. Start it after about 02:30 UTC. Or pause `acquire (nightly)` on dmz-git01 first (Build, Pipeline schedules), and re-run `acquire_runner.yml` afterwards to turn it back on.

  The playbook sets the `intake-drop` schedule inactive at the start, and puts it back with no variables at the end, even on failure. It starts `caddy-nexus` again even on failure. It leaves the ledger records and the good drops' quarantine content. The helper's tests run with `cd lab/playbooks/files/tests && python -m unittest -v`.

- **The catalog import job (P1-F1-S5).** A second job in the same pipeline, `catalog-import`, runs after `intake-drop` on the same locked runner. For the newest `loaded` `-catalog` drop it opens a merge request on vet's `supply-chain/catalog`. A person reads the diff and merges. Its own README section is in `lab/seed/intake/README.md`.
  - **Its token.** `intake_job.yml` makes a project access token, `catalog-import-bot`, on the catalog project. Its role is Developer, and its scopes are `api` and `write_repository`. It can push `dmz/*` branches and open and close its own MRs. It can't merge to `main`. It is kept in `catalog_import_token_file` on the control node, and the CI variable `CATALOG_TOKEN` holds it (protected and masked, with `CATALOG_URL` and `CATALOG_PROJECT`).
  - **The vet catalog's CI.** On a `dmz/*` branch, `validate-catalog` runs `main`'s `catalog/tools` against the branch's entries. The DMZ's own tools never run before a person has reviewed them.
  - **The ledger.** `imports/<drop>.json` on the `drops` branch of `bundles` is what "already imported" means.
  - **A refusal exits 2.** The job allows exit 2, so the pipeline shows "passed with warnings". A fault exits 1, and the job is red.
  - **Seed update MRs.** `gitlab_seed.yml` puts a project's CI file at its root once. After this change, the vet catalog project and the intake project each need a seed update MR (`-e '{"gitlab_seed_update":["catalog","intake"]}'`), and Joe merges them.
  - **The checks.** `catalog_import_checks.yml` proves the import live, one pass at a time (`-e s5_pass=setup|first|resend|older|nightly`). Its last run: not run yet. It is gated behind S8's proof, #51 and #50.

### 14. OpenShift operators with oc-mirror: P1-F2-S6 (VM)

The `acquire-ocp` job mirrors OpenShift operator content to disk with oc-mirror. It needs a Red Hat registry service account. The credential stays in GitLab as a protected, masked variable.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml                    # acquire-tools with oc-mirror
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_pull_secret.yml             # RH_PULL_SECRET_B64
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit dmz-git01 -e gitlab_seed_merge=true
lab/run-tools.sh ansible-playbook lab/playbooks/acquire_ocp_checks.yml              # about 6 minutes
```

- **The credential.** Put the service account's auth file at `~/bootc/lab/.lab-secrets/rh-registry-auth.json` on the VM. `acquire_pull_secret.yml` loads it as `RH_PULL_SECRET_B64`. To rotate it, replace the file and run the playbook again. `acquire_runner_checks.yml` fails if the variable is missing, or is not protected and masked.
- **Who gets the secrets (#50).** Each secret is a project variable with an environment scope. GitLab gives a scoped variable only to a job that names a matching `environment:`. Each drop job names its own (`drop/oci`, `drop/rpm`, `drop/raw`, `drop/feed`, `drop/ocp`) with `action: prepare`, which unlocks the variables and makes no deployment. `unit-tests` and `fresh-container` name none.

  | Secret | Scope | Jobs that get it | Why |
  |---|---|---|---|
  | `RH_PULL_SECRET_B64` | `drop/ocp` | `acquire-ocp` | Only oc-mirror pulls from Red Hat's registry. |
  | `INTAKE_TOKEN` | `drop/*` | the five drop jobs | Each drop job pushes to the intake. A future `drop/catalog` job (#56) is covered too. |

  The scopes are written once, as `acquire_secret_scopes` in `lab/inventory/group_vars/acquire.yml`. The playbooks, the checks and a unit test read them from there, so a change can't leave one of them behind.
  - **Setting them.** `acquire_pull_secret.yml` and `intake_credential.yml` write the scoped copy. They never touch a copy with another scope.
  - **Removing old copies.** `acquire_runner.yml -e remove_unscoped_secrets=true` deletes any copy with the default scope `*`. Run it without `--limit`.
  - **The checks.** `acquire_runner_checks.yml` fails if either secret has more than one copy, or a copy with scope `*`. With `-e scope_pipeline=<id>` it also reads each job's `SECRET_SCOPE` lines in that pipeline's logs. Every job prints `SECRET_SCOPE <job> <name>=set` or `=unset`, never a value. Expect `unit-tests` to show both unset. Expect `INTAKE_TOKEN` set and `RH_PULL_SECRET_B64` unset in the other four drop jobs, and both set in `acquire-ocp`.
  - **Deploy order.** Follow it in this order, so no job loses a secret on the way:
    1. Add the scoped copies: run `intake_credential.yml` and `acquire_pull_secret.yml`. Each secret now exists twice, with equal values. Don't run the checks yet, because two copies fail them on purpose.
    2. Merge the CI change into `acquire`: `gitlab_seed.yml --limit dmz-git01 -e gitlab_seed_merge=true`. In the acquire project the merge starts no pipeline.
    3. Remove the unscoped copies with `acquire_runner.yml -e remove_unscoped_secrets=true`. Expect two deletions.
    4. Start a pipeline on `main` with `DROP_PUSH=true` and `ACQUIRE_OCP=true`: Run pipeline in the UI, or play the nightly schedule once. The API refuses pipelines here. Then run `acquire_runner_checks.yml -e scope_pipeline=<id>` for that pipeline.
    5. After the next 02:00 UTC nightly, confirm it is green. The Environments page lists the five `drop/*` environments with no deployments.
  - **Never across 02:00 UTC.** The nightly drop would start mid-run.
  - **Proven on the lab, 2026-11-25 and 2026-11-26.** The checks passed with `failed=0` on pipeline 194. The nightly pipeline 199 was green in all seven jobs.
- **What the job does.** It decodes the variable into a throwaway `$HOME`, which goes away with the container. It runs `acquire_ocp.py`, which works on each `ocp` entry in turn. About 80 seconds for `ocp-operators`.
- **Why a dry run comes first.** oc-mirror writes `working-dir/dry-run/mapping.txt` and lists every image it will copy. The job needs that list to map each repository to its registry. The real mirror then writes into the same folder, so the archive holds the list too. The job fails with `IMAGE_MISSING` if any listed image is not in the archive.
- **The `REGISTRY_*` trap.** oc-mirror's built-in registry reads every `REGISTRY_*` environment variable as its own config. `REGISTRY_AUTH_FILE` makes it panic with `StorageDriver not registered:`. So the job strips `REGISTRY_*` before it runs oc-mirror and passes the credential with `--authfile`. The job also writes the default auth paths (`~/.docker/config.json`, `$XDG_RUNTIME_DIR/containers/auth.json`), which works around OCPBUGS-36953.
- **The version check.** The binary reports `4.22.0-<build>`, never `4.22.22`. The job compares the catalog's `oc_mirror_version` with `/usr/local/share/oc-mirror/release` in the image.
- **What lands in the drop.** `content/ocp/<id>/mirror_000001.tar` (4.9 GiB) and one record, `records/ocp/ocp-operators.json`. The record's `content` has one `{image, digest}` item for each manifest revision in the archive. For `ocp-operators` that is 30: manifest lists, platform manifests and `.sig` signature manifests. The committed dry run in `measured.json` lists only 4 images, so the record has more items than that list. The job reads the digests from the archive's file names, not from the file bodies. Only `mirror_*.tar` moves into the drop, but that tar holds oc-mirror's own working folder: its logs (`logs/oc-mirror-*.log`, `logs/registry-*.log`), `dry-run/mapping.txt` and `missing.txt`, `isc_pinned` and `disc_pinned`, and the full and filtered catalog configs. That is why check 4 scans the log and every artifact file for the credential, in three forms. The job also checks that each pinned package version is a bundle in the filtered catalog inside the tar, and that the bundle's image is in the archive. If not, it fails with `PACKAGE_MISSING`.
- **Size.** The archive's bytes change on every run (timestamps and logs). Quarantine stores files by hash, so it can't share one between drops. Since S8 the ledger skips an unchanged `ocp` entry, so the archive crosses on the first run, when its pin changes, or on a `RESEND`. Each of those adds about 4.9 GiB there.
- **The checks.** `acquire_ocp_checks.yml` runs seven. Two of them are real oc-mirror runs, and a third run skips the job. None upload anything:
  - the job passes and logs `OK ocp-operators`;
  - every image of the committed dry run is in the record's `content`;
  - the record names oc-mirror 4.22.22, and the printed config pins the index by digest;
  - none of the credential's token forms (the whole file in base64, each `auth` value, each decoded password) is in the job log or any artifact file;
  - `DROP_BUDGET_GIB=4` fails the job with `OVER_BUDGET`;
  - `ACQUIRE_OCP=false` skips the job and lists no files;
  - the nightly schedule doesn't set `ACQUIRE_OCP` (S8 removed the stopgap).

  It takes about 6 minutes. The whole playbook ran twice live, in 323 s and 354 s, and passed (job 367). Don't run it across 02:00 UTC.
- **A failed or old seed MR.** `gitlab_seed.yml` reuses an open `seed-update` MR. It compares each seed file with the branch and adds one commit with the files that differ, so a re-run fixes the MR. The merge waits for the pipeline of the MR's newest commit. If the branch is left over from a closed MR, the run deletes it and starts again from `main`. Files that only the branch has are kept.
- **The index pin.** The catalog pins the operator index at `sha256:2fa59008...` since 2026-11-25 (P1-F2-S8's check 3). It was `sha256:8d13b908...`. To move it, follow the ocp pin steps in `catalog/CHANGING.md`, re-measure included. The checks name the pin too: `__isc_catalog` in `acquire_ocp_checks.yml`.

### 15. The vetting job: P1-F4-S1 (VM)

A job on vet-git01 re-checks each drop in quarantine against the reviewed catalog, scans it for malware (P1-F4-S2), and writes one verdict per drop. It never trusts the DMZ's word. Its own README is `lab/seed/vetting/README.md`.

Run these in order. The same list is at the top of `lab/playbooks/vetting_job.yml`.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=vet_tools    # build the job image; pin its digest in group_vars/all.yml
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit vet-git01                 # the vetting project
lab/run-tools.sh ansible-playbook lab/playbooks/vetting_job.yml                              # runner, vetting branch, bot token, variables; schedule off
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["vetting"]}'   # opens the seed MR; merge it
lab/run-tools.sh ansible-playbook lab/playbooks/vetting_job.yml -e vetting_schedule_active=true   # turn the schedule on
lab/run-tools.sh ansible-playbook lab/playbooks/vetting_checks.yml --tags setup               # the proof, in parts (see below)
```

- **What it does.** Each run reads the ledger, picks every `loaded` drop with no verdict, and checks each item against the catalog. It writes `vetting/<drop>.json` to the `vetting` branch of `supply-chain/bundles`. A drop that has a verdict is never picked again by itself.
- **The runner and its memory cap.** Each job runs in a fresh container, like the acquire runner's. This runner also caps the container's memory. `vetting_runner_memory_mb` is 2,000. `clamscan`'s memory grows with the size of the file. The peak for a 2,040 MB file, near ClamAV's 2 GiB limit, was 1,381 MB. That plus 300 MB is 1,681 MB, rounded up to 1,700. That left the job only 200 MB of its own under the 1,500 MB scan check. A 117-package rpm drop needed about 256 MB, so Joe raised the cap to 1,800 (2026-11-27). The catalog match (P1-F4-S3) made the same drop use about 336 MB, so the cap is now 2,000. A 914 MB image peaked at only 1,056 MB. The first cap, 1,400 MB, came from that small image and was too low for big files. The config sets `memory` and `memory_swap` to the same size, so the container gets no swap. If ClamAV runs away on hostile input, the kernel stops the job, not GitLab. vet-git01 has 7 GB of RAM and no swap. At 6 GB it had about 2,050 MB free, which was too little for files near 2 GiB, so Joe chose 7 GB (P1-F4-S2). Only this runner has a cap.
- **The malware scan.** After the checks, `clamscan` scans every item: files, RPM payloads, image layers and OpenShift archive members. It unpacks RPM payloads and zstd files first, because ClamAV can't open those.
  - **The database** is the newest `-feed` drop whose three ClamAV files all passed vetting. The job vets `-feed` drops first in each run. With no vetted database yet, a drop gets no verdict and waits (`NO_SCAN_DB`).
  - **The main limits are loud.** ClamAV 1.4.6 can't scan a single file over 2 GiB minus 1 byte, so both size limits are 2047 MB. A size, count, recursion or 10-minute time limit, an encrypted archive or a crash is `not-checkable`, never `passed`. A detection is `rejected` with `MALWARE_FOUND`.
  - **One quiet gap.** PCRE subsignatures run only on files up to 100 MB, ClamAV's default. Raising it needs about the whole file in memory. It is a known gap.
  - **The memory check.** Before each batch the job needs 1,500 MB of room (`vetting_scan_min_available_mb`, set as the variable `VET_SCAN_MIN_MB`). Room counts the cgroup's reclaimable page cache. With less, the drop gets the fault `NO_MEMORY` and the next run tries again. A run the kernel kills for lack of memory is the same fault.
  - **The P.14 exception.** `clamscan` reads hostile content in the job's own container, which can reach Nexus. This is a Phase 1 exception. A scan worker with no network waits for P1-F0-S4 or Phase 2.
- **When it runs.** The schedule `vet-drops` runs at minute 47 of every hour (UTC), on `main`. The intake runs at minute 17, so a new drop is vetted within the hour. Keep it off with `-e vetting_schedule_active=false`. A merge to the vet catalog's `main` also starts a run, through the catalog's `trigger-vetting` job (P1-F4-S6).
- **The settings.** They are pipeline variables.
  - `VET_DRY_RUN=true`: print a `PLAN` line per item. Write and push nothing. Use it first when you change something.
  - `VET_AGAIN=<drop>`: check only that drop, even if it has a verdict. The new file replaces the old one. Use it after a catalog fix. A file that is already promoted is skipped, not checked again.
  - `VET_FROM=<yyyymmdd>`: skip drops dated before it. The lab sets `20261125`, which keeps the old test drops out.
- **Run it by hand.** Only `main` reaches the job's runner, and a pipeline made through the API is refused. In `supply-chain/vetting`, open Build, Pipelines, Run pipeline, pick `main`. The playbooks play the schedule instead.
- **Where the verdicts are.** The `vetting` branch of `supply-chain/bundles`. Each verdict is also a commit, so the history shows when it was written. The job can't write to Nexus, and nothing leaves quarantine.
- **The proof.** `vetting_checks.yml` is the proof. It reads real verdicts and runs real pipelines, in nine parts:
  - `setup`: the runner is online, locked and tagged `vet-job`, the schedule exists, and the `vetting` branch is protected;
  - `tonight`: each real drop's verdict is what the catalog says it should be. Raw files and ClamAV databases pass. Images and RPMs are not-checkable `NO_EVIDENCE` until #57 puts the vendor's evidence in the drop;
  - `negative`: a raw file whose bytes don't match its pin is made in the enclave. The job must reject it with `HASH_MISMATCH`, and the bytes must stay in quarantine;
  - `negative-evidence` (#57): two test drops are copied from real, vetted rpm and oci drops, named with `-e '{"neg_rpm_source": "<drop>", "neg_oci_source": "<drop>"}'`. One swaps the vendor's gpg key; every rpm item must be rejected `KEY_MISMATCH`. The other adds a byte to one image's index manifest; that image must be rejected `NOT_PINNED`. The drop check must still pass;
  - `malware` (P1-F4-S2): a test drop labelled as a `grype-db` file holds the standard antivirus test file, built from pieces on the PXE VM at run time. Only the scan can reject it. The job must say `rejected` with `MALWARE_FOUND`, the bytes must stay in quarantine, and the verdict must carry a `scan_db`. Never run this on Windows, because its virus scanner would delete the file;
  - `match` (P1-F4-S3): reads the verdicts of the drops named in `-e '{"vet_drops": [...]}'`. Every item has one `catalog-match` check, last, and no real item is rejected. RPM metadata from an unsigned vendor repo may copy its `repodata` check's not-checkable result;
  - `extra` (P1-F4-S3): a test drop with a pinned raw file, a stray file and a package labelled as `almalinux-10-baseos`'s, taken from `-e extra_rpm_drop=<drop>`. The stray file and the package must be rejected `NOT_IN_CATALOG`, and the raw file must pass. Use `drop-20261126-177-rpm`: its AppStream packages share BaseOS's key;
  - `rerun`: a run with nothing new adds no commit.
  - `waiver` (P1-F1-S9, W1): a lab-only check of the scan exception path. It runs on vet-git01 in the `vet-tools` image and makes no drop and no verdict. It writes nothing to Nexus, GitLab or the schedule. It needs `-e waiver_feed_drop=<a -feed drop that passed>`, for example `lab/run-tools.sh ansible-playbook lab/playbooks/vetting_checks.yml --tags waiver -e waiver_feed_drop=drop-20261126-180-feed`. The job's read-only Nexus user fetches that drop's ClamAV database. `lab/playbooks/files/waiver_check.py` adds a made-up test signature, `S9-Test-Signature`, and runs four cases through the job's own scan code with no network. Each case line must be as expected:
    - `reject`: a file with the test marker, as Snort, with no exception, is `MALWARE_FOUND`;
    - `waive`: the same file with the exception passes, and `waived` names the tar member and the whole file once each;
    - `allmatch`: a file with the marker and then the standard antivirus test file is still `MALWARE_FOUND`, because only the `--allmatch` re-scan sees the second hit;
    - `scope`: the marker file, as another product, is `MALWARE_FOUND`.

    The test signature and the exception live only in a temp folder that the play removes. They never reach the catalog or the scheduled job. Never run it from 01:40 to 02:20 UTC, or in minutes :47 to :58, when the hourly job runs.
- **What the proof leaves behind.** Each `negative` or `negative-evidence` run adds ledger records, rejected verdicts and test files in quarantine. The vetting job can't remove them, because its account only reads quarantine. The promotion job's purge deletes the rejected files after `PROMOTE_REJECTED_DAYS` (30). The records stay.
- **Live results (2026-11-25).** A dry run (pipeline 207) planned 39 drops and wrote nothing. The real run (pipeline 209) vetted 39 drops, with 0 failed and 0 rejected. The negative test rejected `drop-20261125-8083938-raw` (pipeline 252). A rerun added no commit (pipeline 254).
- **Live results of the scan (2026-11-27).** Five drops were re-vetted with no `MALWARE_FOUND` on a real item, in 31 s to 1,138 s each. The EICAR test drop was `rejected MALWARE_FOUND` (pipeline 492). The `grype-db` archive stays a `SCAN_LIMIT` ([#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97)). The 117-package drop (`177-rpm`) ended with 129 passed, 0 rejected and 7 not-checkable in 908 s, under the 1,800 MB cap. Details are in `docs/03-as-built/04-vetting-recheck.md`.
- **Live results (2026-11-26, after #57).** Resent drops `drop-20261126-180-oci` and `-rpm` (acquire run 180) passed vetting (pipeline 457): 3 images, including both cosign checks, and both gitlab-runner 19.6.1 packages. `negative-evidence` rejected `drop-20261126-7232936-rpm` (4 items, `KEY_MISMATCH`, pipeline 464) and one image of `drop-20261126-6232936-oci` (`NOT_PINNED`, pipeline 466).
- **Live results of the catalog match (2026-11-27).** Six real drops, one of each kind, were re-vetted (pipelines 92 to 99). Every item has a `catalog-match`, and none was rejected. The `extra` drop `drop-20261127-4212214-raw` ended 1 passed, 2 rejected `NOT_IN_CATALOG` (pipeline 561). Details are in `docs/03-as-built/04-vetting-recheck.md`.
- **Don't run it across 02:00 UTC.** The nightly drop would arrive mid-run, and the checks would vet it, so "a rerun adds nothing" fails. The check play refuses to start between 01:40 and 02:20, but it reads the clock only once.

### 16. Target A hosts (Windows, then the VM)

Target A is the third kind of zone (P1-F0-S2). It gets content only on one-way media,
checks it and serves it. This step builds its first two hosts from the same image as the
rest: tgta-import01 (the import station, later Nexus) and tgta-pilot02 (the bootc pilot).
tgta-pilot01 (.141) is P1-F0-S3. Neither host has an uplink NIC. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md).

Steps 2 and 3 must have run since the two hosts were added: step 3 puts both on the PXE
server's host list, and re-renders all six hosts' entries. Then, on Windows, check the
free RAM first. The installs peak at 9 GB (5 GB plus 4 GB), so stop if it is under 12 GB:

```powershell
[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)   # GB free
```

Create the hosts one at a time. Wait for the first install to finish before you start
the second. Don't start an install between 01:40 and 02:20 UTC (the nightly run), or
between :17 and :30 or :47 and :58 of any hour (the intake and vetting jobs).

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name tgta-import01   # 5 GB, 60 GB OS disk + 100 GB data disk
# when it has installed and rebooted:
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name tgta-pilot02    # created with 4 GB, to install
# when it has installed and rebooted:
powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name tgta-pilot02 -ApplyRunMemory
```

`-ApplyRunMemory` shuts tgta-pilot02 down cleanly, sets it to its 2 GB run size, and starts
it again. It does nothing if the size is already right, and it can't be combined with
`-ConnectUplink`. Each new VM's start action is `Nothing`, so Windows never starts it by itself.

Then, on the VM (it waits for the installs):

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml --limit target_a
```

This is the same playbook as step 6, so the checks are the same:
- on tgta-import01, XFS on the data disk (SCSI slot 1, label `blobstore`), mounted at
  `/var/lib/blobstore`. The playbook stops if that disk isn't the expected empty 100 GiB
  one, and never reformats a disk that has a filesystem;
- the hostname, the booted image and rootless podman;
- only the lab NIC exists, there is no default route, and `quay.io` and `1.1.1.1:443` are unreachable.

A second run reports `changed=0`. Run it once on all of `isolated` to see that the vetting
hosts still pass. Then, on Windows, check each new VM has one network adapter, on `bootc-lab`:

```powershell
Get-VMNetworkAdapter -VMName tgta-import01, tgta-pilot01, tgta-pilot02 | Select-Object VMName, Name, SwitchName
```

tgta-import01 is not in `nexus_servers`, because that group drives the telemetry proxy's
client list, which is a path out. Its Nexus (step 19) lives in the new `target_stores` group.

### 17. Package-mode pilot: tgta-pilot01 (P1-F0-S3)

tgta-pilot01 is the one target A host that is not a bootc image. It is a plain AlmaLinux
10.3 install, so the patching story (P1-F8-S1) can prove that a dnf update arrives only
through the chain. It is installed by Kickstart from a fixed install repo on the PXE VM, with
nginx held at the old build the advisory replaces. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f0-s3-package-mode-pilot-design.md).

**The install repo is a path around the chain, so it is deleted after the install.** It
holds about 550 MB of signed packages on the PXE VM's web server. The pilot has no network
path to any other repo, and it ends with every vendor repo file kept but switched off. After
the install, run `remove` (step 6). Later packages reach the pilot only through the chain.

The steps, in order. Steps 2, 3 and 6 run on the PXE VM, step 4 on Windows. Don't start an
install between 01:40 and 02:20 UTC, or between :17 and :30 or :47 and :58 of any hour.

1. On Windows, check that at least 8 GB of RAM is free: 4 GB for the install, 3 GB for
   Windows and 1 GB of margin. Use the command in step 16.
2. Build the repo. It prints `signatures: <n> ok`, `dry-run: ok` and `size: <n> MB`. The
   dry run uses a container with no network, so a missing package can't hide behind the internet.
   `build --no-publish` stops before the web root and is safe to run any time.

   ```bash
   lab/tools/pilot-install-repo.sh build
   ```

3. Render the Kickstart and the GRUB entry. The Kickstart holds the admin password hash, so
   never print or commit it. `pxe_hosts.yml` then points the host's `inst.ks` at it.

   ```bash
   lab/run-tools.sh ansible-playbook lab/playbooks/package_pilot_media.yml
   lab/run-tools.sh ansible-playbook lab/playbooks/pxe_hosts.yml
   ```

4. On Windows, create the VM. When it has installed and answers on SSH, set its run size:

   ```powershell
   powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name tgta-pilot01
   powershell -ExecutionPolicy Bypass -File lab/hyperv/New-SupplyChainVm.ps1 -Name tgta-pilot01 -ApplyRunMemory
   ```

5. Check the host, then the whole lab. In package mode the checks are eight asserts
   (not an image host, `almalinux-release` 10.3, `rpm` works, no enabled repos, vendor
   repo files kept but off, the three old nginx builds, the dnf timer off, gnupg2 and firewalld).

   ```bash
   lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml --limit tgta-pilot01
   lab/run-tools.sh ansible-playbook lab/playbooks/isolated.yml
   lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml
   ```

6. Delete the repo and the Kickstart. It prints two 404 lines and `removed`. Run it as soon as
   step 5 passes. It is safe to run twice. After `remove`, the pilot's GRUB entry still
   points at the deleted Kickstart. To reinstall, run `build` and `package_pilot_media.yml`
   again first (steps 2 and 3).

   ```bash
   lab/tools/pilot-install-repo.sh remove
   ```

7. Report what the catalog still lacks for this host. It reads the pilot's own rpm database
   and writes `rpm-qa.txt`, `baseline-ref.txt` and `closure.txt` to `~/s3-pilot-closure/`.
   It exits 0 even when it lists gaps, because the gaps are the result. The real
   `catalog/` is not changed.

   ```bash
   lab/tools/pilot-closure.sh
   ```

The unit tests run in the job image, with no network, through the story's runner. Pester
covers the Hyper-V scripts. Neither needs the pilot to exist.

### 18. Transfer media (crossing 2): P1-F0-S5 (Windows)

The media is a virtual disk, `m2`, that moves between hosts one way. It goes from the vetting
host (vet-git01) to target A's import station (tgta-import01). It comes back only wiped, so
nothing from target A can flow into vetting. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f0-s5-transfer-media-design.md).

Before the first move, repeat steps 2 and 3 so the PXE VM has the new playbooks. Then, on the VM, once:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/transfer_media_hosts.yml
```

That puts the mount unit, `run-media-transfer.mount`, on both hosts. It is read-write on vet-git01 and read-only on tgta-import01.
The unit is named for the real path, `/run/media/transfer`, because `/media` is a link to `run/media` on these hosts. Users and containers still use `/media/transfer`.
Both VMs must be running (`Start-Lab.ps1`). Then, on Windows, from the repo root:

```powershell
$mv = 'lab\hyperv\Move-TransferMedia.ps1'
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -To vet-git01 -Wipe        # create: new 64 GB disk, XFS, label SC-M2, in vetting
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -To tgta-import01          # deliver: vetting to target A, after hashing the bundle
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -To vet-git01 -Wipe        # return: deletes the disk, makes a new empty one
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -Status                    # where it is, and the last custody line (reads only)
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -Verify                    # checks the custody log's hash chain (reads only)
powershell -ExecutionPolicy Bypass -File $mv -Media m2 -To tgta-import01 -WhatIf  # shows the plan, changes nothing
```

If `~/supply-chain` on the PXE VM is not your current lab copy, add `-PxeLabDir '~/<the lab copy>'` to each
move above (see section 23).

What a move does:
- It checks every rule before it changes anything. It stops if the media is on more than one VM, slot 2 on the destination is taken, or the destination is not running.
- On vet-git01 it runs `release`: no `.partial` folder, at most one bundle, a SHA-256 of `BUNDLE-MANIFEST`, a sync, then an unmount. Only then does it detach the disk, because a hot-remove of a mounted XFS can hang the guest.
- It attaches the disk at SCSI controller 0, location 2, and runs `arrive` on the destination.
- It appends one line to the custody log right after the attach succeeds, then runs `arrive` (and `format` after a wipe). The line holds the bundle name, the manifest hash and the hash of the line before it.
- It refuses a source VM that is not Running or Off. A Paused, Saved or Starting VM may still hold the disk. An Off source skips `release`, and its line has no bundle or hash.

Refusals, and what to do:

| It says | Why | What to do |
|---|---|---|
| Moves toward a target need no `-Wipe`, and moves into vetting need it | The way back must delete the disk. The first create needs it too | Add or drop `-Wipe` as the message says |
| `PARTIAL` | A `.partial` folder is on the media, so a bundle is half written | Finish or remove it on vet-git01, then move again. Nothing was detached |
| `MANY_BUNDLES` | More than one bundle is on the media | Leave one bundle per trip |
| `BUSY` | Something still uses the mount. Your own shell counts if it sits inside `/media/transfer` | Leave the folder and stop what uses it, then move again |
| `WRONG_SIZE`, `WRONG_DEVICE`, `NO_DEVICE`, `WRONG_LABEL`, `NOT_WRITER` | The guest does not see the disk it expects. Nothing was formatted | Check the attach with `-Status` and `Get-VMHardDiskDrive`. See the way out below |
| `UNEXPECTED` | The playbook failed in a way it does not name | Read its output on the PXE VM |

Where the records are, under `%USERPROFILE%\HyperV\supply-chain\media\`:
- `custody.jsonl` is the custody log. One JSON line per move, each holding the SHA-256 of the line before it. Never edit it. `-Verify` finds a changed line, except an edit to the very last one.
- `custody-errors.log` lists failed moves and the step that failed. It is not part of the chain.
- `m2.vhdx` is the disk itself. A wiped, formatted disk is about 132 MB (138,412,032 bytes), not a few MB. A fresh XFS on 64 GB writes that much metadata. `Get-VHD` shows 512-byte logical sectors; the 4096 in `blkid` is the XFS block size.

Checking by hand, as the live run did (2026-11-28). On vet-git01 or tgta-import01, from the PXE VM:
- **Where it is.** `-Status` names the VM. `Get-VM | Get-VMHardDiskDrive | Where-Object Path -like '*m2.vhdx'` must list exactly one VM, at controller 0, location 2.
- **The mount on target A.** Run `systemctl start run-media-transfer.mount`, then `findmnt -n -o OPTIONS /run/media/transfer`. The options must start with `ro`. Run `sha256sum -c BUNDLE-MANIFEST` in the bundle folder. A `touch` must fail with "Read-only file system".
- **Stopping it.** `systemctl stop run-media-transfer.mount` fails while any shell sits inside the mount. Change to `/` first.
- **A wipe.** Trust the filesystem UUID (`blkid`) and the guest listing, which must show only `MEDIA-ID`. The UUID changes on every wipe. Do not trust the file's creation time. NTFS file-name tunneling gives a file recreated within 15 seconds of a delete its old `CreationTime`. The write time is new.
- **After a restart.** `systemctl is-active run-media-transfer.mount` says `active` on vet-git01, and `cat /media/transfer/MEDIA-ID` says `m2`. To see GitLab is back, use `https://<vet-git01>/users/sign_in` (200) or `podman ps` (the `gitlab` container healthy). `/-/readiness` gives 404 on GitLab 19.6.1, so don't use it.

What a failure leaves behind depends on where it stopped. The message says where the media is now, and `custody-errors.log` names the step.
- **Before the attach** (a refusal, `release`, the detach, the new VHDX, or the attach itself): no custody line is written. Fix the cause and run the same move again, except in the two cases below.
- **After the attach** (`arrive` or `format` fails): the custody line is already written, because the media is on its new VM. Do not move it again. Fix the cause, then run the failed guest step by hand on the PXE VM:

```bash
cd ~/<the lab copy> && lab/run-tools.sh ansible-playbook lab/playbooks/transfer_media_guest.yml --tags arrive -l tgta-import01   # or --tags format -l vet-git01
```

  `format` refuses a disk that already has any signature, so if a first `format` stopped half way, detach the disk, delete `m2.vhdx`, and create it again.
- **The detach worked but the attach failed:** the media is on no VM, and the script refuses a repeat. Attach it by hand, then run the `arrive` step above. The custody line for that move is missing, so add it with a note in the issue. Do not edit the log.

```powershell
Add-VMHardDiskDrive -VMName tgta-import01 -Path "$env:USERPROFILE\HyperV\supply-chain\media\m2.vhdx" -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 2
```

- **The detach itself failed:** `release` already made the guest drop the disk, so the media is still attached in Hyper-V but the guest no longer sees it. A repeat fails with `NO_DEVICE`. Restart the guest (`Stop-VM`, then `Start-VM`, or `Start-Lab.ps1`), then run the same move again.
- **A create stopped after the attach, with a blank disk on vet-git01:** a repeat of the create is refused. Detach it, then create again:

```powershell
Remove-VMHardDiskDrive -VMName vet-git01 -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 2
```

Quiet times: don't move media to or from vet-git01 from :47 to :58 or from :17 to :30 of an hour, or while
`lab-running-jobs.sh` lists a job. The vetting pipelines run on that host.
Don't start a move across 02:00 UTC either.

### 19. Target A's local store: P1-F7-S1 (VM)

tgta-import01 runs Nexus CE and Caddy. It is target A's own store, so pilots can patch
from inside their enclave. Only the `import` account can write. The store starts empty:
P1-F7-S2 (section 24) loads it, and P1-F8 points the pilots at it (sections 25 and 26). The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f7-s1-target-store-design.md).

- **One playbook, two stores.** `nexus.yml` now runs on `nexus_hosts`, a parent group of
  `nexus_servers` (vet-store01, as before) and `target_stores` (tgta-import01). What both
  share is in `group_vars/nexus_hosts.yml`. Two switches cover the differences:
  `nexus_intake_gateway` (caddy-intake exists only on vet-store01) and `nexus_anonymous`
  (anonymous read is on only on target A).
- **Two repositories.** `docker-hosted` (the registry, Caddy port 5000) and `raw-hosted`
  (RPM trees, raw files, OpenShift archives). There is no yum repository, on purpose: Nexus
  would rebuild the metadata and the vendor's errata and the bundle's hashes would be lost.
- **Two roles.** `tgt-import` can add, edit, read, browse and delete. Only the `import`
  account has it. `tgt-read` can read and browse, and the anonymous user has only that.
- **A source filter.** caddy-nexus answers only target A's hosts and the PXE VM
  (`nexus_allowed_sources`). Anyone else gets 403 on 443 and 5000. With the enclave zones on
  (section 20), the firewall refuses a vetting host first, so `target_store_checks.yml` expects no HTTP
  answer from the outsider and reads the zones instead of the port list. Before the zones
  it expects 403.
- **The alias file.** `/etc/caddy-nexus/alias.caddy` starts as one comment line. The import
  (P1-F7-S2, section 24) now writes the stable-alias rewrite there, in place, and keeps the old
  text in `/var/lib/sc-import/alias.caddy.prev`. It is bind-mounted read-only into caddy-nexus.
- **Memory.** The heap is the same as vet-store01's (`-Xms2g -Xmx2g`, 1 GB direct memory).
  With Nexus idle, tgta-import01 has about 2,262 MB available of 4,654 MB (`free -m`,
  2026-11-27). Before Nexus it had 4,207 MB. The floor the checks enforce is 800 MB. The
  import will use some of this, and that is not measured yet.

Run these in order, on the PXE VM, from a fresh lab copy (step 2). The first two prove that
the shared playbook left vet-store01 alone. Don't touch vet-store01 from :17 to :30 or from
:47 to :58 of any hour, and do nothing between 01:40 and 02:20 UTC.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml --check --diff --limit vet-store01   # no change (see the note below)
lab/run-tools.sh ansible-playbook lab/playbooks/nexus_checks.yml --limit vet-store01           # still passes
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy.yml                            # adds 10.77.0.140 to Squid's clients
lab/run-tools.sh ansible-playbook lab/playbooks/telemetry_proxy_checks.yml
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml --limit tgta-import01                # deploys Nexus and Caddy
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml --limit tgta-import01                # second run: expect changed=0
lab/run-tools.sh ansible-playbook lab/playbooks/target_store_checks.yml                        # the proof
```

- **Use `--limit` with `nexus.yml`.** Section 11's commands name no host, so they now also
  deploy to tgta-import01. Add `--limit vet-store01` when you mean only the vetting store.
- **The check-mode note.** `nexus.yml --check --diff --limit vet-store01` reports no change
  on its first 18 tasks. Then it stops at the shared `lab_tls_cert.yml`, which can't finish
  in check mode. So the four rendered templates (`nexus.network`, `nexus.container`,
  `Caddyfile-nexus` and `caddy-nexus.container`) were also compared with the deployed files.
  They were equal.
- **New secrets.** Three files appear in the lab secrets dir on the PXE VM:
  `tgta-nexus-admin-password`, `tgta-nexus-import-password` and `tgta-nexus-secrets-key`.
  Back them up with the other lab secrets. `import_station.yml` (section 24) turns the import
  password into a podman secret on tgta-import01.
- **Telemetry (#33).** Target A's Nexus sends its telemetry through the same Squid proxy as
  vet-store01, so it doesn't go read-only after 30 days. It has its own switch,
  `target_store_telemetry` in `group_vars/all.yml`, which is `true`. It also follows the
  lab-wide `lab_telemetry_proxy`, so the back-out in the exception above covers both stores.
  To back out target A alone, set `target_store_telemetry: false` and run `telemetry_proxy.yml`
  and then `nexus.yml --limit tgta-import01`.
- **The checks.** `target_store_checks.yml` runs 40 checks and prints PASS or FAIL for each.
  It fails once at the end and lists every failure. Tags: `setup`, `access`, `reach`,
  `telemetry` and `memory`. It writes a test file, a test image and a test user, and
  deletes all three. The `reach` part uses vet-git01 as the outside client, so keep to the
  quiet times above. On 2026-11-27 it passed 40 of 40.
- **The cold-start note.** The first run of the checks after the first deploy failed two
  checks: the `import` push of `smoke/hello`, and the anonymous `skopeo inspect` that depends
  on it. The failure did not come back in three more runs, and nothing was changed to fix it.
  The cause is unknown. A cold Nexus, in its first docker use, is the likely one. If you see
  it after a fresh deploy, run the checks again. If it repeats, read skopeo's message in the
  failure line, which now shows up to 700 characters.
- **Why `import` and not an admin.** A temporary admin upload would skip the chain. The
  checks prove that anonymous users and a test user with only `tgt-read` get 401 or 403.

### 20. The enclave firewall: P1-F0-S4 (VM)

The lab switch is flat, so each supply-chain host runs its own firewalld to keep the enclaves
apart. This is the lab's stand-in for the firewall the design draws between zones (plan P.11).
The rules the policy states are in [docs/06-reference/firewall-policy.md](../docs/06-reference/firewall-policy.md).

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/enclave_firewall.yml --check --diff   # see what it would write
lab/run-tools.sh ansible-playbook lab/playbooks/enclave_firewall.yml                  # one host at a time
lab/run-tools.sh ansible-playbook lab/playbooks/enclave_checks.yml                    # prove every wall from every zone
```

- **What each host allows.** Its own enclave's addresses, and the management address 10.77.0.10.
  It also lets its own containers talk to it. It refuses everything else on the lab NIC, and logs each refusal.
  dmz-git01 is stricter: it accepts only the management address and the two named flows.
- **The two named flows** are in `lab_fw_exceptions` in [group_vars/all.yml](inventory/group_vars/all.yml):
  acquire01 to vet-store01 on 8443 (the intake gateway, P.9) and acquire01 to dmz-git01 on 443 (P.12).
  Nothing else crosses a zone.
- **Why it covers forwarded traffic.** Podman publishes container ports with address translation.
  A packet for a container goes through the forward path, not the input path. The playbook writes a
  matching policy for each zone so both paths have the same rules.
- **Why it can't lock you out.** The play runs one host at a time and stops on the first failure.
  It loads the management rule before it moves the NIC into the refusing zone. It keeps the zone on
  the NetworkManager profile, so it survives a reboot.
- **The off switch.** To take one host out, run
  `lab/run-tools.sh ansible-playbook lab/playbooks/enclave_firewall.yml -e lab_enclave_firewall=false --limit <host>`.
  It moves the NIC back to the default zone and removes only the `sc-*` zone and policy files. To keep a
  host out for good, set `enclave_firewall_exempt: true` in its host vars. The play then prints `EXEMPT <host>`
  and skips it. The checks name an exempt host and leave it out.
- **How to add a flow.** Add one row to `lab_fw_exceptions` (`from`, `to`, `port`, `why`). Then add the
  matching row to the table in the policy page, above the final deny row. A unit test compares the two.
  Run `enclave_firewall.yml`, then `enclave_checks.yml`. The checks read the same data, so the new flow
  must connect and everything near it must stay blocked.
- **How to read the deny log.** Refusals go to the kernel log of the host that refused them
  (`LogDenied=unicast`). On that host: `sudo journalctl -k | grep 'DPT='`. Each line has `SRC=` for the sender,
  `DST=` for the target and `DPT=` for the port. A burst from one `SRC=` is worth a look.
- **What the checks print.** Each source host tries every port in `enclave_probe_ports` on every other host.
  A result is `open` (it connected), `refused` (the firewall let it through and nothing listens), or
  `blocked (<why>)` (the firewall stopped it). A pair in the same enclave must be open or refused. A pair
  across enclaves must be blocked. A named flow must be open.
- **The route check.** `enclave_checks.yml --tags route` adds a temporary route on acquire01 to the
  vet-store01 container network through vet-store01, then removes it. It shows that the forward policy
  holds when a packet skips the host's own address. Rich rules in a forward policy match the source and the
  port, not the container's address. The check therefore proves that only the named port gets through, and that
  nothing listens on it behind the address translation.
- **Known limits.** The PXE VM holds the registry's push login and serves install files. Both are a way around
  the firewall, tracked in [#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).
  Hosts need the `firewalld` package in their image first (the `bootc/server` image change in architecture-bootc-airgap). The image leaves the service off, and `enclave_firewall.yml` enables and starts it before it writes any zone.

### 21. One run from a catalog change to a verified drop: P1-F2-S7 (VM)

`e2e_acquire.yml` takes one real catalog change through every piece built so far, then checks that the
pieces join up. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f2-s7-e2e-acquire-design.md). A whole run takes
about 6 hours, so start between 02:20 and 17:00 UTC and leave the lab alone meanwhile.

- **Phase A** sends the change files as a DMZ catalog MR and merges it. It follows the acquire pipeline
  the merge starts, the ledger, the intake and the import MR. Then `files/e2e_join.py` checks every join:
  each entry's pins are sent (or skipped because an older drop has them), each sent pin has one record, no
  record is stray, every record carries the merge commit, and the intake loaded each drop.
- **Phase B** makes a small raw drop incomplete before the intake sees it. The intake rejects it with
  `MISSING_FILE`. A re-send with `RESEND` makes a new drop under a higher ID, and that one loads.
- **Phase C** runs each earlier story's check playbook in order and prints one summary table.
- **The intake schedule** is set inactive for the run and restored in an `always` block. If the run is
  killed, run `intake_job.yml`. The vetting schedule stays on its hour.
- **The import MR stays open.** A person merges it. With P1-F4-S6 live, that merge starts vetting.

```bash
# 1. Copy lab/ and catalog/ to the VM (step 2), then fetch the roles: lab/fetch-roles.sh
# 2. Write .e2e-vars.yml in the lab copy (seen as /work/.e2e-vars.yml), here for an ocp pin move:
#      e2e_change_files: [catalog/entries/ocp-operators.yaml, catalog/sizing/candidates.yaml,
#                         catalog/sizing/measured.json, catalog/SIZING.md]
#      e2e_change_title: move ocp-operators to the current v4.22 index
# 3. Preflight only (read-only, about a minute). Stay out of :17 to :30 and :47 to :58.
lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e @/work/.e2e-vars.yml
# 4. The run, in the background, with a log
nohup lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e @/work/.e2e-vars.yml -e e2e_go=true > ~/e2e-run.log 2>&1 &
```

- The preflight fails if an MR is open on either GitLab, if the lab copy's `catalog/` differs from DMZ
  `main` in anything but the change files (prose `*.md` files are skipped), or if the clock is in the
  quiet hours (01:40 to 02:20 UTC).
- Each run writes `/work/.e2e/<stamp>/` (`summary.json`, `join.json`, the fetched drops, one log per check).
  None of it is committed, and none holds a token.
- A `BREAK` line from the join names the rule and the pin or record. Don't change acquire or intake code
  in this run; open an issue for the story that owns the piece.
- `e2e_phases=[A]` re-runs Phase A alone, as after a pin move. Add `e2e_heavy=true` for the S5 and S8
  checks, which put 24 to 34 GiB into quarantine.

### 22. Promotion: P1-F5-S1 (VM)

The promote stage moves vetted content from quarantine into the approved store. It is a stage of the vetting pipeline, right after `vet-drops`. Its code is in `lab/seed/vetting`, and its own README is `lab/seed/vetting/README.md`. This section builds what it runs on.

The section number is 22, not 16, because 16 to 21 already exist. It is the same step the plan calls "section 16".

Run these in order. The same list is at the top of `lab/playbooks/promotion_job.yml`.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/nexus.yml --limit vet-store01                  # the docker cleanup task on Nexus
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_job.yml                              # project, runner, tokens, variables, vet-maint
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 \
    -e '{"gitlab_seed_update":["catalog","vetting"]}'                                          # opens two MRs; merge both
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_checks.yml --tags setup              # the pieces are as designed
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_checks.yml --tags separation         # the identities stay apart
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_checks.yml --tags purge \n    -e purge_days=0 -e purge_dry_run=true                                                      # lists what a purge would remove; writes nothing
```

Only the seed step needs an `-e` flag. The vetting job's `vet_job_image` must already be pinned by digest. Run the live proof between the last two steps, and never from 01:40 to 02:20 UTC or in minutes :47 to :58. The `separation` tag also needs the account `vet-dev`, which `gitlab_checks.yml` makes.

- **Why the catalog is seeded too.** The promote job reads its schemas, `vetting-record` and `promotion-entry`, from the catalog's `main`. Merging the catalog MR also starts a vetting pipeline, so expect a `promote-auto` job right after.
- **`nexus.yml`.** It adds one Nexus task, "Docker - Delete unused manifests and images" (`repository.docker.gc`), for `quarantine-docker`. It runs at 02:25 UTC, after the quiet window and before the 02:30 compact. The play lists the tasks of that type and makes this one only if it is missing. If Nexus refuses the type, the play stops and says how to find the right one. The `promotion` Nexus user and its role already exist.
- **`promotion_job.yml` makes:**
  - the project `supply-chain/promotions`, where only Maintainers push or merge `main`, with no force push. `promotion-bot` pushes the index there;
  - the runner `vet-git01-promotion`, with the tag `promote-job`. It is locked, takes protected refs only, and takes no untagged jobs. Each job container is capped at `promotion_runner_memory_mb` (768) with no swap;
  - two tokens named `promotion-bot`. On `promotions` it is a Maintainer, and its token can only write the repository. On `bundles` it is a Reporter, because the job only reads the `drops` and `vetting` branches there. Both live in the secrets folder on the PXE VM;
  - six variables on the vetting project, all protected, all with the scope `promote/*`. Three are masked: `PROMOTION_PASSWORD`, `PROMOTIONS_TOKEN` and `BUNDLES_TOKEN`. The others are `PROMOTION_USER`, `PROMOTIONS_URL` and `NEXUS_DOCKER_APPROVED`. The play also deletes an old `PROMOTION_APPROVERS` variable if it finds one at that scope;
  - the account `vet-maint`, a project Maintainer on the vetting project only. It is not in the group, has no role on `promotions`, and is not an approver. Its password is in the secrets folder as `gitlab-maint-password`. Task 9 uses it to show that a Maintainer who is not an approver gets `NOT_AN_APPROVER`, and that forged job variables get `APPROVER_MISMATCH`.
- **Why only Maintainers push the index.** GitLab CE cannot limit a push to one user. The group-level Developer `vet-dev` would inherit push if the level were Developer. So the level is Maintainer, and `promotion-bot` is a project Maintainer. A group role for `vet-maint` would break this too, so the checks look for one.
- **Why the scope keeps `vet-drops` out.** GitLab gives a variable that has an environment scope only to a job whose environment matches. `vet-drops` has no environment, so it never gets these values. `BUNDLES_TOKEN` is the one key with two copies. At `*` it is the vetting bot's token. At `promote/*` it is `promotion-bot`'s, so the promote jobs never push under the vetting bot's name.
- **The approval gate in GitLab CE.** CE has no protected environments. Those are a Premium feature. So the gate is two things. A manual job on protected `main` can be run only by someone who may merge there, and that means a Maintainer. Then the job asks GitLab who started it and checks that person against the approver list.
  - **Why not the job variables.** A variable set on a manual job outranks GitLab's own. A Maintainer could set `GITLAB_USER_LOGIN` to an approver's name, or set the approver list. So the job reads neither.
  - **Who clicked.** The job calls `GET /api/v4/job` with its job token. The answer holds `user.username` and `user.id`, and the gate and the record both use those. If `GITLAB_USER_LOGIN` or `GITLAB_USER_ID` is set and differs, the job stops with `APPROVER_MISMATCH`. If the call fails, it stops with `BAD_CONFIG`.
  - **The pinned address.** The API address is in `promotion.json`, not in `CI_API_V4_URL`, so a job variable can't send the token elsewhere. The job sends the request with the lab CA, and it follows no redirect.
  - **The approver list.** It is `promotion.json` on the vetting project's `main`. The seed renders it from `promotion_approvers` and `gitlab_external_url`, using the `rendered:` list of the seed entry in `host_vars/vet-git01.yml`. Changing the list is a merge request that a Maintainer must merge.
  - **What is left.** `LAB_CA` is still a variable that a manual job could set. That only helps an attacker who can also sit on the network path to GitLab. The record names who clicked, so the audit trail stays true.
- **The purge (P1-F5-S3, #239).** Rejected content must not pile up in quarantine. So each hourly `promote-auto` run ends with a purge.
  - **The rule.** A quarantine copy goes when every record of its hash is rejected, blocked or refused, and the newest is older than the window. A record with no decision keeps its copy.
  - **The window.** `PROMOTE_REJECTED_DAYS` in the vetting project's `.gitlab-ci.yml`, in whole days. The default is 30.
  - **The record.** The job pushes `removed/sha256/<xx>/<hash>.json` to `supply-chain/promotions` first. Then it deletes the copy and prints `PURGED`.
  - **The `purge` tag runs the real job.** It plays the schedule with `PROMOTE_REJECTED_DAYS` set to `purge_days`. Without `purge_dry_run=true` it deletes what the rule allows. It refuses to start near a quiet window.
  - **What it checks.** Each `PURGED` hash has a removal record that names this window. Nexus no longer holds the file. Each hash in `purge_keep` is still there. A second run purges nothing.
  - **Start with a dry run.** `-e purge_days=0 -e purge_dry_run=true` prints a `PLAN` line for every dead item, with its age.
- **The proof.** `promotion_checks.yml` has three tags here. Each check says in one line what it proves.
  - `setup` reads only:
    - the runner is online, locked, protected-only and tagged, and it belongs to the vetting project;
    - the six variables exist once each, with the scope `promote/*`, protected, and masked where they hold a secret. `PROMOTION_APPROVERS` exists at no scope;
    - `promotion.json` on the vetting project's `main` holds the approvers from the inventory and the pinned API address;
    - the docker cleanup task exists and is on;
    - `main` of `promotions` lets only Maintainers push or merge, and allows no force push;
    - `promotion-bot` is a Maintainer on `promotions` and a Reporter on `bundles`;
    - `vet-maint` is a Maintainer on the vetting project only, with no group role and no role on `promotions`, and is not an approver.
  - `separation` shows the identities stay apart:
    - `vet-dev`, a group-level Developer, cannot push `main` of `promotions`. The check makes a short-lived token for it and revokes the token afterwards. It pushes nothing;
    - the `vetting` user gets 403 on a PUT to `approved-raw`, and is refused a push to the approved registry (port 5003);
    - the `promotion` user gets 403 on a PUT to `quarantine-raw`;
    - each variable has the scope `promote/*` and no copy at another scope, except `BUNDLES_TOKEN`, whose two copies differ;
    - only the promote jobs in `.gitlab-ci.yml` on `main` have an environment or the `promote-job` tag.
  - Run `separation` after the vetting seed MR is merged, because it reads that file.
  - The play changes nothing that stays. A test file that a write could leave behind is deleted afterwards, even on failure.
- **Run it again.** Both playbooks report `changed=0` on a second run. A token is made again only when GitLab refuses it. A token made before a role change keeps its old role until you delete it.

#### OpenShift sets: P1-F5-S2 (#147)

The approve job also moves an OpenShift set into the approved registry, with oc-mirror. It needs three things on top of the steps above.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=vet_tools   # builds the image if its tag is new, then stops at the pin assert
lab/run-tools.sh ansible-playbook lab/playbooks/vetting_job.yml -e vetting_schedule_active=true   # the vetting runner pulls the new digest
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_job.yml                           # so does the promotion runner
lab/run-tools.sh ansible-playbook lab/playbooks/promotion_checks.yml --tags ocp             # the approve job has no way to Red Hat
```

- **The image.** `vet-tools` now holds oc-mirror 4.22.22, with the same release and sha256 as the catalog's `oc-mirror-client` entry. Pin the new digest in `lab/inventory/group_vars/all.yml` after the build, then restart both runners. A runner never pulls an image by itself. If the pin and the catalog differ, the move stops with `VERSION_MISMATCH`.
- **The catalog and the seed.** The new `catalog/schema/ocp-set.schema.json` and the catalog change reach vet-git01 the long way. First comes a DMZ catalog merge request, then an import merge request, then the vetting seed merge request. The job stops with `RECORD_INVALID` if the vet catalog has no set schema.
- **The memory cap.** `promotion_runner_memory_mb` stays 768. A full run passed at that cap with no kill, so the first live run records the job's own peak. One kill raises the cap to 1,024.
- **Room.** A set needs about 10 GiB of writable `/tmp` in the job's container. vet-git01 had 79.6 GiB free before the measured run. The first namespace added 3.7 GiB to vet-store01's blobstore.
- **The proof.** `--tags ocp` runs a container of the job's image on vet-git01. It shows that the approved registry answers, and that `registry.redhat.io` and `quay.io` don't. A timeout is the pass. The approve click itself needs Joe, because an OpenShift archive is a "vetting couldn't fully check" case. Run it with `PROMOTION_SKIP` naming every other waiting item, and not from 01:40 to 02:35 UTC or in minutes :47 to :58 and :17 to :30.

### 23. Write a bundle to the media: P1-F6-S3 (#162)

The `write-media` job copies one sealed bundle onto the transfer media, `m2`, and checks it there. Then it
records the write on the `transfers` branch. It runs on its own runner, which is the only one that can reach
the media. How it works, the checks and the live results are in
[page 08](../docs/03-as-built/08-bundle-build.md#writing-the-bundle-to-media-p1-f6-s3). The operator's steps are in
[the seed README](seed/release/README.md#writing-a-bundle-to-the-media-p1-f6-s3-162).

**Deploy.** Do steps 2 and 3 again first, so the PXE VM has this branch's playbooks. Step 18 must be done, so
the media and its mount exist, and the bundle runner (`bundle_job.yml`) must be in place. Then, on the PXE VM:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/media_job.yml                        # the runner, the transfers branch, the media-bot token
lab/run-tools.sh ansible-playbook lab/playbooks/media_job_checks.yml                 # reads only: runner, branch, token, variable, volume shapes
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_seed.yml --limit vet-git01 -e '{"gitlab_seed_update":["release"]}' -e gitlab_seed_merge=true   # the write-media job's code
```

- **The play and the seed merge change things.** Keep both out of :47 to :58 and :17 to :30 UTC, and out of
  01:40 to 02:35 UTC. Run them only when Joe says go. The merge waits for the MR pipeline, so start it
  early enough to finish before :47. The checks only read, so they may run at any minute.
- **The new lab secret.** The `media-bot` token is made on first use and kept on the PXE VM in
  `~/bootc/lab/.lab-secrets/`, in the file `vet-git01-release-media-bot-token`. Joe backs it up with their
  own script. The play shows no token value.
- **The variable.** `MEDIA_BOT_TOKEN` is scoped to `media/*`. A copy at the scope `*` would reach every job,
  so the play stops if it finds one. The checks play also fails on a copy at any other scope.
- **The seed merge request.** A build made before the merge has no `write-media` job.

**The three operator steps.** Each step says why it is there.

1. **Attach `m2` to vet-git01.** Run this on Windows, from the repo root, in the PowerShell tool or a
   PowerShell window. It needs `-Wipe`, which deletes the disk and makes a new empty one. Do it only with
   Joe's say-so if `m2` holds anything.

   ```powershell
   powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe -PxeLabDir '~/<the lab copy>'
   ```

   `-PxeLabDir` is needed because the script's default folder on the PXE VM is not kept up to date.
   Name the folder that holds your current lab copy. Use the same flag with `-Verify` and `-Status`, and
   give them `-Media m2`. Skip this step if `-Status` already shows `m2` on vet-git01.
2. **Play `write-media`.** In the release project on vet-git01, play the `propose-locks` schedule, or start a
   pipeline on `main` with the web "Run pipeline" button (untried). Either gives a `main` pipeline with a manual
   `write-media` job. Play it with `BUNDLE` set to the bundle's name, for example `target-a-2026.11-3`. An API
   call to start a pipeline on `main` is refused. Do not play it in a quiet window: the job checks none.
3. **Read the record, then move the media.** When `transfers/<bundle>/` on the `transfers` branch shows a
   record, the bundle is recorded. Then move the media on:

   ```powershell
   powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -To tgta-import01 -PxeLabDir '~/<the lab copy>'
   powershell -ExecutionPolicy Bypass -File lab\hyperv\Move-TransferMedia.ps1 -Media m2 -Verify -PxeLabDir '~/<the lab copy>'
   ```

   After the move, tgta-import01 sees the disk (label `SC-M2`) but does not mount it. The target's import
   job mounts it read-only, by label. If the log says 'Do not move the media', the bundle is on the media but
   not recorded. Do not move the media. Tell Joe.

```mermaid
flowchart LR
  W["Windows host<br/>Move-TransferMedia.ps1"] -->|"1. attach m2, with -Wipe"| V["vet-git01<br/>/media/transfer"]
  R["release project<br/>manual job write-media"] -->|"2. play, BUNDLE=name"| V
  V -->|"checked copy, then the record"| T["transfers branch<br/>one record per write"]
  T -.->|"3. read the record"| W
  W -->|"3. move to the target"| I["tgta-import01<br/>sees SC-M2, does not mount"]
```

*The solid arrows are built. Step 3 waits for a person to read the record.*

The move has its own rules (the script header and section 18): not :47 to :58 or :17 to :30, not while a
CI job runs, and not across 02:00 UTC. The windows for the job itself are in "Busy windows for the media
write" on page 08.

**If a run is killed.** A cancel, a timeout or an out-of-memory kill can leave `<bundle>.partial` on the media.
Play the job again with the same name, and it removes that folder first. It never erases anything else.

**Measured, 2026-11-30 (UTC):** the job took 55 seconds. The copy and the check on the media took about 18
seconds for 7,642,839,796 bytes. The move to tgta-import01 took 18 seconds. Free memory on vet-git01 was lowest
at 2,622 MiB, during the unit tests.

### 24. The import station on target A: P1-F7-S2 (VM)

`import-bundle` runs on tgta-import01. It reads the bundle on the media `m2` and loads it into target A's Nexus, all or nothing. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f7-s2-import-station-design.md). The code and the list of every result code are in
[lab/import-station/README.md](import-station/README.md).

**Status: built, unit-tested and proven live.** The live run (issue #159) passed on 2026-11-30. Run 2 imported `target-a-2026.11-3` at 06:13 UTC. [Page 06 of the as-built pages](../docs/03-as-built/06-target-a-store.md) holds the results. Five paths did not run live yet (see the end of this step).

Run these on the PXE VM, from a fresh lab copy (step 2), after `nexus.yml` and `transfer_media_hosts.yml` (steps 19 and 18). Never run the checks from 01:40 to 02:20 UTC.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=import_tools   # only if the station's code changed: builds the image, then stops at the pin assert
lab/run-tools.sh ansible-playbook lab/playbooks/import_station.yml                             # the images, folders, CA, secret and the command
lab/run-tools.sh ansible-playbook lab/playbooks/import_station.yml                             # second run: expect changed=0
lab/run-tools.sh ansible-playbook lab/playbooks/import_station_checks.yml --tags setup         # the pieces are in place (reads only)
lab/run-tools.sh ansible-playbook lab/playbooks/import_station_checks.yml --tags negative      # one changed byte is refused
lab/run-tools.sh ansible-playbook lab/playbooks/import_station_checks.yml --tags rollback      # the test bundle has no bootc baseline, so closure fails and is rolled back (#171)
lab/run-tools.sh ansible-playbook lab/playbooks/import_station_checks.yml --tags record         # the newest journal line parses
```

- **`import_station.yml` puts on tgta-import01:**
  - the two images, by digest: `import-tools` (the code) and the AlmaLinux base (the closure check). They are pulled with the host's registry login, once;
  - `/var/lib/sc-import` (state) and `/var/tmp/sc-import-scratch`, both root-only (0700);
  - the lab CA at `/etc/sc-import/ca/lab-ca.crt`, so the station checks caddy-nexus's certificate;
  - the podman secret `tgta-import-password`, made from the `import` account's password file on the PXE VM. A marker file keeps the password's SHA-256, so a changed password replaces the secret;
  - the command, `/var/usrlocal/sbin/import-bundle`, checked with `bash -n`. The bootc image's `/usr` is read-only, and sudo's `secure_path` leaves out other folders. So the command lives in `/var/usrlocal/sbin`, and you run it by its full path.
  It runs no import. It is written so that a second run changes nothing, and the live run showed it: the second deploy gave changed=0.
- **The checks.** Each prints PASS or FAIL, and the play fails once at the end with every failure.
  - `setup` reads only: the images, the folders, the CA, the secret, the command and the media's mount unit.
  - `negative` makes a test media in the bundle's format and changes one byte. It must be refused with `HASH_MISMATCH`, and the store and the alias file must be exactly as they were.
  - `rollback` makes a test media with an open repo and no bootc image. The load runs. Closure fails with `NOT_CLOSED` because the bundle has no bootc baseline, not because of the open repo. The rollback must leave no raw asset and no staging tag. Issue [#171](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/171) adds a baseline to the test bundle, so the open repo fails it again.
  - `record` reads the newest `sc-import` journal line and checks it has every field.
  - `negative` and `rollback` write to the store and delete what they wrote. They use a bundle name, `target-a-2000.01-1`, that no real bundle uses, and they never leave a good import behind.
- **A real import.** Move the media (step 18), then run `ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle`. Read the last line. A second run with the same media says `already-imported`.
- **The wrapper's rules.** It takes a lock, so two imports can't run at once. It starts `run-media-transfer.mount`, checks it is read-only, and stops it on every exit. A new alias is live only after caddy restarts, so the wrapper restarts it and fetches each repo's `repomd.xml` through the alias.
- **If the alias check fails,** the wrapper puts the old alias back and logs `COMMIT_FAILED`. It does not undo the tags or the raw files. A second run then says `already-imported`, so clean up by hand first. If the log line says `ALIAS NOT RESTORED`, fix `/etc/caddy-nexus/alias.caddy` by hand, with `cat`, never `mv`. A full rollback is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163).
- **Only one platform.** A bundle with two images for the same `(catalog, ref)` is refused as `BAD_MANIFEST`. Phase 1 builds `linux/amd64` only. Issue [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164) tracks more.
- **The unit tests** run in containers on the PXE VM, with no network. The commands are in the station's README.
- **The live proof.** It ran on 2026-11-30, and page 06 records the numbers. The store was empty before run 2, so five paths did not run live. Issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163) tracks them:
  - re-tagging an existing `stable` on a redeploy;
  - the wrong-password 401 ping;
  - names with `+` or `^`;
  - restoring a moved tag (`skopeo copy repo@old_digest`);
  - the Docker v2 `dir:` copy. The bundle held no Docker v2 image.
- **An interrupted run is not rolled back.** Run the command with `sudo systemd-run --wait --pty /var/usrlocal/sbin/import-bundle`, or inside `tmux`. The station's README has the clean-up steps. The code fix is issue [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169).

### 25. The dnf pilot: P1-F8-S1 (VM)

tgta-pilot01 patches with plain `dnf` from target A's store (step 19), once a bundle is imported (step 24). The design is in
[the story's spec](../docs/superpowers/specs/2026-11-27-p1-f8-s1-dnf-pilot-design.md), and the results are on [page 09](../docs/03-as-built/09-pilots-and-gate-1.md).
The owner's two commands are in [the runbook](../docs/04-runbooks/patch-a-dnf-host.md).

**Status: the patch is proven live on bundle `target-a-2026.11-3`, and the runner install on bundle `target-a-2026.11-4` (both 2026-11-30).** Bundle -3 had no `tar`, which the runner needs. Catalog change #111 added it, and bundle -4 carries it.

**Quiet windows.** Run every play here as [page 05](../docs/03-as-built/05-lab-and-operations.md#quiet-windows) says: not in :17 to :30 or :47 to :58 of any hour, and not from 01:40 to 02:35. Don't use the older "01:40 to 02:20" line from the steps above. It is a different rule and a shorter window.

Run these on the PXE VM, from a fresh lab copy (step 2). The PXE VM can't resolve the name tgta-pilot01 for `ssh`, so the patch goes through Ansible. An owner on the host types the runbook's command. A `git archive` made on Windows drops the exec bit on `lab/**/*.sh`. Run `bash lab/run-tools.sh`, or `chmod +x` the scripts in the copy.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf.yml --limit tgta-pilot01 --check --diff   # read the diff: the CA, four keys, one repo file
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf.yml --limit tgta-pilot01                  # the setup
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf.yml --limit tgta-pilot01                  # second run: expect changed=0
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags repos,before,modules
lab/run-tools.sh ansible tgta-pilot01 -b -m shell -e ansible_python_interpreter=/usr/bin/python3 -a "dnf -y upgrade --advisory ALSA-2026:100744"   # the patch, as run live
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags after
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags repos   # the vendor repos stayed off after the patch
```

- **Before the first run,** the store must answer the pilot. tgta-import01's Caddyfile has to list tgta-pilot01 (it joins through the group `target_a`). A stale file gives 403. See page 09 for how that was fixed on 2026-11-30.
- **The wrong-key proof.** Add `-e '{"pilot_key_fingerprint_override": {"epel-10": "0000000000000000000000000000000000000000"}}'` to a run of `pilot_dnf.yml`. It must fail at the key check, and the host's keys and repo file must be as they were.
- **`pilot_dnf.yml` writes** the lab CA to the system trust store, four key files in `/etc/pki/rpm-gpg/`, and `/etc/yum.repos.d/target-a.repo`. It makes a work folder in `/var/tmp/p1-f8-s1` and removes it. It writes nothing on the store.
- **`pilot_dnf_checks.yml` reads only.** It writes dnf's cache, and the `after` tag's download folder, which it removes. Tags are `repos`, `before`, `after`, `runner` and `modules`.
- **The runner part** is two steps after the patch. It was proven on bundle -4 on 2026-11-30, with all 68 packages from `target-a-*` repos. The steps are `sudo dnf install gitlab-runner-19.6.1-1`, then `sudo systemctl disable --now gitlab-runner`. Then run `--tags runner`. A missing package stops the story. The fix is in the catalog, never on the pilot.
- **The unit tests** for the helper run in the job image with no network, as the other helpers' tests do. Windows Python has no PyYAML.

### 26. The container pilot: P1-F8-S2 (VM)

tgta-pilot02 pulls the approved runner image by digest from target A's registry (step 19), once a bundle is imported (step 24). It runs the image, and it is refused an image the bundle doesn't carry. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-30-p1-f8-s2-podman-pilot-design.md), and the results are on [page 09](../docs/03-as-built/09-pilots-and-gate-1.md).
The service owner's commands are in [the runbook](../docs/04-runbooks/pull-an-approved-image.md).

**Status: proven live on bundle `target-a-2026.11-3` (2026-11-30).**

**Quiet windows.** Follow [page 05](../docs/03-as-built/05-lab-and-operations.md#quiet-windows), as in step 25. Don't run the checks while an import is loading or committing, because the tags move then. Wait for `import-bundle` to report `imported`.

Run these on the PXE VM, from a fresh lab copy (step 2). Nothing needs setting up first on the lab image. If the pilot is on the vendor image, step 27's prep has already put the CA in place. Run step 27's `post` only if it has not run since the switch. The pilot's image ships podman and skopeo.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_podman_checks.yml --limit tgta-pilot02 --check   # reads the bundle, prints what it would pull
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_podman_checks.yml --limit tgta-pilot02           # pull, check, run, refuse, clean up
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_podman_checks.yml --limit tgta-pilot02           # second run: same result
```

- **The play reads the digest from the bundle.** It never holds one. It finds the newest imported bundle, and reads that bundle's `resolved.yaml` from `raw-hosted`, from the pilot.
- **It writes only podman's image store on the pilot,** and removes what it pulled, even after a failed check. It writes nothing on the store. Expect ok=22, changed=2 (the pull and the removal), failed=0 and skipped=1.
- **The refusal check** pulls `busybox:latest` from the registry. It must fail with "manifest unknown". The group var `podman_pilot_absent_name` sets the name. It must be a valid catalog id, because the registry names repos that way. The helper first checks that no catalog and no store name in the bundle is that name.
- **Tags.** Every task has the tag `pull`. `--tags pull` runs the whole play.
- **The unit tests** for `lab/playbooks/files/pilot_images.py` run in the job image, as step 25's do.

### 27. The bootc upgrade: P1-F8-S3 (VM)

tgta-pilot02 moves from the lab image to the vendor AlmaLinux bootc image in target A's registry (step 19). It then follows `:stable`, upgrades and rolls back. This needs a bundle that carries two builds of `almalinux-bootc-10.3`, imported by step 24. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-30-p1-f8-s3-bootc-upgrade-design.md), and the results are on [page 09](../docs/03-as-built/09-pilots-and-gate-1.md).
The owner's commands are in [the runbook](../docs/04-runbooks/upgrade-an-image-mode-host.md).

**Status: proven live on bundle `target-a-2026.11-4` (2026-11-30).** The spike was GO for switching in place. The pilot ended on the newer build, following `:stable`.

**Quiet windows.** Follow [page 05](../docs/03-as-built/05-lab-and-operations.md#quiet-windows), as in step 25. Never run these while an import is loading or committing, because `:stable` moves then. Each step that pulls loads tgta-import01's Nexus. Start each step at :00 to :14 or :31 to :46 of an hour.

**Before the first step,** check that the Hyper-V console login works for `labadmin`. The console is the way back if the vendor image does not boot.

Run each step on the PXE VM, from a fresh lab copy (step 2), as its own command and in this order. A step run out of order stops with a clear message. Don't run `--check` on the whole play, because its later steps assert state the pilot does not have yet.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags prep      # CA, sshd hardening, chrony, masked timer; no reboot
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags switch    # bootc switch to the older vendor image, reboot
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags switched
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags post      # rebuild the system trust
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags vendor
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags retarget  # follow :stable, no pull, no reboot
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags retargeted
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags upgrade   # bootc upgrade to the newer image, reboot
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags upgraded
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags rollback  # bootc rollback, reboot, no pull
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags rolledback
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc.yml --limit tgta-pilot02 --tags upgrade   # again: the end state. The newer image sits in the rollback slot, so the play skips the pull control
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep,vendor,upgraded
```

- **The play holds no digest.** It reads the older and newer image from the newest imported bundle's `resolved.yaml`, through `pilot_images.py bootc-pair`.
- **Prep writes only host-local files in `/etc`.** They are the registry CA in `certs.d` and in the trust anchors, `41-pilot-local.conf` for sshd, `chrony.conf`, and a mask on the vendor's update timer. A second run changes nothing.
- **The retarget runs in a private mount namespace.** `/sysroot` is read-only on a booted host, so the step remounts it read-write inside `unshare -m`. The host's own mount stays read-only.
- **The second upgrade pulls nothing.** After the rollback, the newer image is still on disk, in the rollback slot. The upgrade step reads the slot, skips its pull control and prints why. The live run used `-e bootc_pilot_pull_control=false` before this skip existed. The skip is proven by unit tests only and has not run live yet. The variable stays as a manual override.
- **Each status tag asserts one state.** After the last upgrade, run only `--tags prep,vendor,upgraded`. The other tags fail by design.
- **Then run the regression checks.** `pilot_podman_checks.yml` (step 26) and `isolated.yml --limit tgta-pilot02` both pass on the vendor image. Run `isolated.yml` only after the retarget, because it expects the image `:stable`.
- **The pilot is exempt from the zone firewall** (owner, 2026-11-27). The vendor image has no firewalld, but `sc-enclave-nft.service` is still active with its table loaded.
- **The unit tests** for `bootc_status.py` and `pilot_images.py` run in the job image with no network, as step 25's do. The inventory and host-check tests are in `lab/tests/`.

### 28. OpenShift content from target A's registry: P1-F8-S5 (VM)

`ocp-load` runs on tgta-import01 after `import-bundle`. It loads a bundle's OpenShift archive into target A's registry with oc-mirror, disk to mirror, and it publishes the cluster files. This needs a bundle that step 24 already imported. The design is in
[the story's spec](../docs/superpowers/specs/2026-11-30-p1-f8-s5-openshift-serve-design.md), and the results are on [page 09](../docs/03-as-built/09-pilots-and-gate-1.md).
The operator's commands are in [the runbook](../docs/04-runbooks/load-openshift-content.md).

**Status: proven live on bundle `target-a-2026.11-4` (2026-11-30).** The load took 39 seconds and served four images. A pilot read each one by digest with no login.

**Timing rules.**
- No changes on vet-git01 or vet-store01 during :47 to :58 or :17 to :30 UTC, or from 01:40 to 02:35 UTC. These steps touch tgta hosts and the PXE VM only. The rule still holds for heavy reads there.
- Never run `ocp-load` or the `negative` check during an import on tgta-import01. Both take the import's lock, and the second one says `OCP_BUSY`.
- Keep tgta-import01's available memory above 800 MB. Stop a run that drops below it. The load container has a 1,900 MB cap.
- Check `/var` for about 10 GB of free space first. The load deletes its work folder when it ends.

Run these on the PXE VM, from a fresh lab copy (step 2). Run the deploy first, then the checks in this order:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/built_images.yml -e built_image=import_tools   # only if the station's code changed: builds the image, then stops at the pin assert
lab/run-tools.sh ansible-playbook lab/playbooks/import_station.yml --limit tgta-import01       # pulls the new import-tools image and writes /var/usrlocal/sbin/ocp-load
lab/run-tools.sh ansible-playbook lab/playbooks/import_station.yml --limit tgta-import01       # second run: expect changed=0
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags setup               # the wrapper and the oc-mirror release (reads only)
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags negative            # one changed byte in isc.yaml is refused, before the first load
# the load itself, on tgta-import01 (see the runbook)
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags loaded              # the journal line, and the published files checked again
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags pilot --limit tgta-pilot02   # the pilot reads every image by digest, no login
lab/run-tools.sh ansible-playbook lab/playbooks/import_station_checks.yml --tags rollback      # the import's own rollback still works with ocp/ in the store
```

- **`import_station.yml` now also writes** the second command, `/var/usrlocal/sbin/ocp-load`. It has the same rules as `import-bundle`: the full path, because sudo's `secure_path` leaves the folder out, and the import's lock. The new `import-tools` image carries oc-mirror 4.22.22. The image is 593 MB, tag `inputs-497338cc6d96`. The first deploy pulls it.
- **The load.** Run `sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load <bundle>` on tgta-import01. The live run used `systemd-run --unit=... --collect` with its output sent to a file, because Ansible has no terminal. The command with `--wait --pty` was not run as typed in the lab.
- **The checks.** Each prints PASS or FAIL, and the play fails once at the end with every failure.
  - `setup` reads only: the wrapper is `root:root` 0755, and the oc-mirror release in the image equals the bundle's.
  - `negative` refuses a copy of `isc.yaml` with one changed byte, with `OCP_HASH_MISMATCH`. The store must be unchanged. It skips itself, with a message, once the bundle has a loaded marker.
  - `loaded` reads the newest `sc-ocp-load` journal line and the published files. It runs `ocp_check.py` on them again.
  - `pilot` is the second play. It reads `load-record.json` with no login, and fetches the manifest of every image by digest. Each must hash to its digest.
  - A run that finds no checks fails its verdict, so a skipped run is never a pass.
- **The next import still has to prove it works.** Run 1 of `import_station_checks.yml --tags rollback` hit an index race that was already on main. It reported `ROLLBACK_INCOMPLETE` with the store unchanged. The race is issue [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180). Run 2 passed all 6 checks. Both runs walked the `ocp/` repositories without error. Bundle -4 was imported before the load, so the next bundle's import repeats the proof.
- **Not in the lab.** There is no cluster, so nothing applies the IDMS or the CatalogSource. No image signature is checked on target A.
- **The unit tests** run in the `import-tools` image on the PXE VM, with no network. The commands are in the station's README.

### 29. The Gate 1 walk: P1-F8-S4 (VM)

`gate1_trace.yml` follows one file that tgta-pilot01 installed, and the image tgta-pilot02 booted, back to the vendor, in 16 links. It needs a bundle imported by step 24 and the pilots from steps 25 to 27. The results are on [page 09](../docs/03-as-built/09-pilots-and-gate-1.md), and the auditor's by-hand steps are in [the runbook](../docs/04-runbooks/gate-1-trace.md).

**Status: ran live on 2026-11-30.** Walk 3 printed `TRACE OK 16/16 links  unsigned chain (Phase 1)`, and the before and after compare said SAME. Every PASS is a hash match, because Phase 1 signs nothing.

**Timing rules.**
- The walk only reads, but don't run it from 01:40 to 02:35 UTC. The first play (the window check) stops there.
- Never run it during an import on tgta-import01. The before and after compare would fail.

Run it on the PXE VM, from a fresh lab copy (step 2):

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gate1_trace.yml -e trace_file=/usr/sbin/nginx -e trace_out=/work/.gate1/<stamp>
lab/run-tools.sh ansible-playbook lab/playbooks/gate1_trace.yml -e trace_file=/usr/sbin/nginx -e trace_bootc=false   # RPM links only
lab/run-tools.sh ansible-playbook lab/playbooks/gate1_trace.yml -e trace_file=/etc/yum.repos.d/target-a.repo        # a file no package owns: FAIL L1, exit 2
```

- **The vars.** `trace_file` is required, and it is an absolute path on tgta-pilot01. `trace_bootc` defaults to `true`. `trace_out` defaults to a folder named by the UTC time, inside the tools container.
- **What it writes.** It saves what each host and service prints into the facts folder, and `trace_chain.py` checks the folder. The one other write is a temp folder on tgta-pilot01, which it removes.
- **The result.** One PASS or FAIL line per link, then a summary. The play fails if any link fails or the before and after compare differs.
- **The unit tests** for `trace_chain.py` and the play run in the job image, as step 25's do.

### 30. The GitLab snapshot: PC-F1-S1 (VM)

`gitlab_snapshot.yml` reads both lab GitLabs and writes them as files for the repo: every project's files, its full history, its settings and examples of its activity. It only sends GET requests and runs `git clone`. The result is on [page 05](../docs/03-as-built/05-lab-and-operations.md#snapshots-of-the-lab-as-built), and the files are in [snapshots/](../snapshots/README.md).

**Status: ran live twice on 2026-12-04.** Run 1 started at 03:31 UTC and run 2 at 04:00 UTC. Each ended with `failed=0` and `CHECK OK: 763 files`, and the scan said `SCAN CLEAN`. The files are about 17 MB. The compare showed four `DIFF` lines, all from one vetting pipeline that ran between the runs.

**Timing rules.**
- Only 01:40 to 02:35 UTC is blocked, and the first task stops there. Start at :00 or :31 so no commit lands mid-run. Reads in the hourly windows are fine.
- Run it after that day's nightly has finished, so both runs of a pair share one UTC date.
- Never trigger a pipeline while it runs. The snapshot only reads what exists.

Run it on the PXE VM, from a fresh lab copy (step 2):

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml    # the work folder is .gitlab-snap/<stamp>
```

Then scan it. Run the scan on the PXE VM itself, not inside `run-tools.sh`, because it needs podman:

```bash
bash lab/tools/secret_scan/scan.sh .gitlab-snap/<stamp>/out           # must print SCAN CLEAN, exit 0
lab/run-tools.sh python3 -I lab/playbooks/files/gitlab_snapshot.py compare .gitlab-snap/<stamp1>/out .gitlab-snap/<stamp2>/out   # two runs: each DIFF must be new lab activity
```

- **The people list.** The play prints every name and email address in the git history. Read the list in the play's output before you copy anything. An address you do not expect does not fail the play. If you see one, stop and ask the owner before copying.
- **The vars.** `snap_date` names the date folder. `snap_hosts` limits the run to one GitLab. `snap_keep_raw=true` keeps the raw answers on the PXE VM for debugging. The playbook's header lists the rest.
- **The scan.** It runs gitleaks and a search for every lab secret value. The commands and exit codes are in `lab/tools/secret_scan/README.md`.

**Transfer to the repo** (Git Bash on Windows). Use the lab key, as in step 2. `scp` was not used.
1. On the PXE VM: `cd ~/<the lab copy>/.gitlab-snap/<stamp> && tar cf gitlab-snap.tar -C out snapshots && sha256sum gitlab-snap.tar`.
2. On Windows, fetch it with `ssh -o BatchMode=yes -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=<the known_hosts_windows beside the key> -i $KEY labadmin@$IP 'cat ~/<the lab copy>/.gitlab-snap/<stamp>/gitlab-snap.tar' > gitlab-snap.tar`. Run `sha256sum gitlab-snap.tar`. The two hashes must match. A login without the key makes sshd block the PC for about 10 minutes.
3. Extract with `tar xf gitlab-snap.tar --force-local -C <empty folder>`. Git Bash needs `--force-local` for a path with a drive letter. Then copy `snapshots/<date>/gitlab` into the repo.
4. In `snapshots/<date>/gitlab`, run `sha256sum -c --quiet SHA256SUMS` and `git bundle verify` on each bundle. Check the longest path from the repo root is 200 characters or fewer. Set `git config core.longpaths true`.

S1 owns step 30. S2 (PC-F1-S2, #187) adds its own step as step 31, after this one.

### 31. Recording the lab as built: PC-F1-S2 (VM)

`as_built.yml` records the rest of the lab: configs, ports, disks, memory, what runs and what booted. `run_proof.py` then runs 20 safe checks, and a second capture shows the proof left nothing behind. The commands and windows are in [lab/tools/as_built/README.md](tools/as_built/README.md).

Run these in order, from a fresh lab copy (step 2). Run them only after S1's live snapshot runs, never at the same time.

1. **Capture A.** `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml`. It refuses to start from 01:25 to 02:34 UTC, and it checks that tgta-import01 is idle before and after it reads that host. Read `INDEX.tsv` and `compare.txt`, and never fix a `DRIFT` by changing the lab.
2. **Hyper-V.** Run `Export-LabAsBuilt.ps1`, then `as_built_norm.py hyperv`, on Windows. Copy the result next to capture A.
3. **Proof.** Run `run_proof.py` with `--dry-run`, then for real. It waits for its own windows and takes up to four hours.
4. **Capture B.** The same command as step 1.
5. **Compare.** `diff -r -x measured -x .raw .as-built/<A> .as-built/<B>` must print nothing. Moving data lives under `measured/`, so it is left out. `.raw` is scratch space that the play deletes, so the flag is a safety net.
6. **Scan before commit.** Do this inside the lab copy on the PXE VM, because S1's scan exits 2 for a folder outside it. Pass each proof file through the redactor first, because it is raw Ansible output:
   `python3 -I lab/playbooks/files/as_built_redact.py --path <file> < <file> > <file>.new`, then move the result back. Then run `lab/tools/secret_scan/scan.sh <folder>`. It must exit 0.

`lab_health` can fail on one known check: vet-store01's Nexus H2 request limit (#188). The proof keeps it strict, so steps 1 and 20 can show FAIL for that one check. On 2026-12-04 it did not fail, and both steps passed. Any other failure is real.

## Power down and bring up (Windows)

The lab doesn't have to run all the time. Two scripts stop and start the eight
VMs in a safe order, and a read-only playbook checks the result (P1-F0-S6).
The eight are the PXE VM and seven hosts. `lab_health.yml` checks the seven hosts and
not the PXE VM, because Start-Lab checks that one first, on its own.
The rule they follow: **the PXE VM is the last to go off and the first to come
on**. Every lab host gets its 10.77.0.x address by DHCP from it. Target A starts
last and stops first, because nothing else depends on it.

```powershell
# from the repo root, in Windows PowerShell (Hyper-V cmdlets; no admin prompt needed on this PC)
powershell -ExecutionPolicy Bypass -File lab\hyperv\Stop-Lab.ps1     # tgta-pilot02, tgta-pilot01, tgta-import01, acquire01, dmz-git01, vet-git01, vet-store01, then bootc-lab-pxe
powershell -ExecutionPolicy Bypass -File lab\hyperv\Start-Lab.ps1    # bootc-lab-pxe, vet-store01, vet-git01, dmz-git01, acquire01, tgta-import01, tgta-pilot01, tgta-pilot02, then lab_health.yml
```

Start-Lab needs all eight VMs to exist. It refuses, before it starts anything,
if one is missing, and points to step 16. Stop-Lab marks a missing VM `absent` and still stops the others.

- **Stop-Lab.ps1:**
  - It re-applies the VM policy first, and prints the result.
  - It refuses if a CI job is running on either GitLab, or if it can't check (the PXE VM's address or the bootc-airgap checkout can't be found, or ssh fails).
  - It shuts each VM down gracefully, with up to 600 s for the GitLab and Nexus hosts and tgta-import01 (it will run Nexus), and 300 s for the others (tgta-pilot01 gets 300 s too).
  - It never saves state.
  - If a VM doesn't stop in time, it leaves that VM and the rest running and exits non-zero.
  - `-Force` overrides the job check, including a check that can't run, and turns off a VM that timed out.
- **Start-Lab.ps1:**
  - It stops straight away if a lab VM is Saved or Paused: a saved VM resumes with a stale clock and breaks TLS against the lab CA.
  - It starts the PXE VM and waits for SSH, `dnsmasq` and the registry.
  - It then starts vet-store01, vet-git01, dmz-git01, acquire01, tgta-import01, tgta-pilot01 and tgta-pilot02 in that order. It starts each only after the one before answers on its lab address (a ping from the PXE VM), and keeps going if one doesn't, reporting it at the end.
  - If `Start-VM` fails (for example not enough memory), it says so and doesn't wait for that VM.
  - It runs `lab/playbooks/lab_health.yml` on the PXE VM, so the lab copy there must be current (step 2).
  - It finishes by printing the PXE VM's uplink address and the SSH and browser-tunnel commands.
  - `-SkipHealth` skips the playbook.
- **Both scripts:**
  - They re-apply each lab VM's Hyper-V actions, as their first step, and print what they found: start `Nothing`, stop `ShutDown`. The lab is only started by hand or by Start-Lab.
  - They are safe to run again; VMs already in the right state are skipped.
  - `-WhatIf` shows the plan and changes nothing.
- **The PXE VM's SSH host key** is checked under the name `bootc-lab-pxe` (`HostKeyAlias`), so its changing uplink address doesn't matter. Record the alias once with `Start-Lab.ps1 -RecordPxeHostKey`. It is added only if the key already trusted for one of the PXE VM's addresses has the expected fingerprint, written in `LabCommon.ps1`.
- **`lab_health.yml`** (read-only, one-screen summary) checks:
  - each host is reachable, and the isolated hosts have no default route;
  - each host's clock is within 30 s of the PXE VM's;
  - the GitLab, runner, Nexus and Caddy services are active;
  - GitLab and Nexus answer over HTTPS with lab-CA certificates;
  - the three runners are online, and Nexus is writable and healthy;
  - the telemetry proxy's Squid is active, and Nexus's last telemetry upload is 7 days old or newer (home-lab-only exception, #33).

  A host applying a bootc update (a staged deployment, or the update service running) shows **updating**, not FAILED; re-run it a few minutes later. Only the last play decides the exit code: a check that errors, or a host that reboots or stops answering mid-run, is listed as a problem for that host (FAILED unless it is updating) and never fails the run by itself. It waits up to 15 minutes for GitLab after a boot.

  Run it on its own like any playbook: `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml`.

## Teardown

```powershell
foreach ($vm in 'acquire01','dmz-git01','vet-git01','vet-store01','tgta-import01','tgta-pilot01','tgta-pilot02') {
  Stop-VM $vm -TurnOff; Remove-VM $vm -Force
  Remove-Item -Recurse "$env:USERPROFILE\HyperV\supply-chain\$vm"
}
```

The transfer media lives apart from the VMs. Remove `$env:USERPROFILE\HyperV\supply-chain\media` too if you want a clean start. That deletes the custody log.

The provisioning VM and the switch go with architecture-bootc-airgap's
`lab/hyperv/Remove-BootcLab.ps1`.
