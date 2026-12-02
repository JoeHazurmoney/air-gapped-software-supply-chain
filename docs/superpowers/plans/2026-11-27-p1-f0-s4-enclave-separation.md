# P1-F0-S4 Enclave Separation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every supply-chain host runs firewalld with enclave zones. The DMZ reaches the vetting enclave only at vet-store01:8443 from acquire01, and dmz-git01 only on 443 from acquire01. Everything else across zones is refused and logged, and a check playbook proves it from each zone.

**Architecture:**
- firewalld comes into the bootc server image through a bootc-airgap PR, then a pin move and a host-by-host upgrade (spec Call 1, option a).
- One playbook, `enclave_firewall.yml`, writes three zones and three forward policies per host from templates, driven by enclave data in `group_vars/all.yml`.
- `enclave_checks.yml` probes from every zone, including a route through vet-store01, and reads the deny log.
- A short policy document states the same rules for a real firewall. A unit test keeps the two in step.

**Tech Stack:** Ansible in the bootc-airgap tools container (`lab/run-tools.sh`), with `ansible.builtin.template`, `command` and `nmcli`; firewalld XML (nftables backend); Python 3.12 `unittest` with PyYAML in the acquire-tools job image; bootc-airgap's `bootc_image_build` role.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f0-s4-enclave-separation-design.md`. Read it first, including both diagrams. It is the authority where this plan is silent.

## Global Constraints

- **Base:** written against `main` at `9e830d6`. Merge the newest `main` first (Task 1). S3 may or may not have merged; the play runs on whatever `supply_chain` holds.
- **Enclave CIDRs:** exactly as the spec's table in section 1. Management is `10.77.0.10/32`.
- **Exceptions:** exactly two. acquire01 (10.77.0.120) to vet-store01 8443/tcp; acquire01 to dmz-git01 443/tcp.
- **Zone and policy names:** `sc-lab`, `sc-peers`, `sc-containers`; `sc-lab-fwd`, `sc-peers-fwd`, `sc-containers-fwd`. Files under `/etc/firewalld/zones/` and `/etc/firewalld/policies/`.
- **Never lock out management:** `sc-peers` with 10.77.0.10/32 is written and loaded before the NIC moves to `sc-lab`. `serial: 1`.
- **The PXE VM's firewall is not touched.**
- **bootc-airgap:** changed only by its own PR, which Joe merges there. Then a pin move in a commit of its own.
- **Quiet times:** nothing live from 01:40 to 02:20 UTC. No upgrade, reboot or zone run on a vetting host from :47 to :58. Before each host, `lab/hyperv/lab-running-jobs.sh` must print nothing.
- **Python tests run in the job image on the PXE VM,** never Windows Python.
- **Commits:** Conventional Commits ending in `(#TBD)`, then a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Messages through files and `git commit -F`.
- **Writing:** plain words, about an 8th-grade level, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **The tests read the templates as text.** The job image may lack Jinja2. The live `--check --diff` run shows the rendered files.
2. **Podman subnets are read on each run.** A new podman network on a host then joins `sc-containers` on the next run, and the run reports `changed`.
3. **The off switch removes only `sc-*` files.** It leaves firewalld running, so the host falls back to `public`. `gitlab.yml` and `nexus.yml` then open their ports again on their next run.
4. **The follow-up issue for spec Call 3 is opened at build start,** titled "DMZ holds the lab registry's push login".

## Review Focus

Most likely first.

1. **A container path breaks.** GitLab job containers reach their own GitLab on the host IP. vet-git01's jobs reach Nexus through DNAT. Expected: `sc-containers` holds the right subnets, and the regression checks pass per host. Task 4, then Task 8.
2. **The forward path is open while the input path is closed.** Expected: the route probe and the 8081 probe fail from acquire01. Task 5, then Task 8.
3. **Management is cut off mid-run.** Expected: the template order, `serial: 1`, and a `wait_for_connection` after each reload. Task 4.
4. **The policy document drifts from the rules.** Expected: `test_policy_doc_matches_exceptions`. Task 6.
5. **A range in the wrong CIDRs.** `.120/29` and friends are easy to get wrong by one. Expected: `test_enclave_cidrs_cover_exact_ranges`. Task 3.

## File Structure

| File | Change | Task |
|---|---|---|
| `.superpowers/sdd/2026-11-27-p1-f0-s4-enclaves/run-tests.sh` | Create: the test runner | 1 |
| bootc-airgap `images/base/Containerfile` | `firewalld` in the install list (its own PR) | 2 |
| `lab/fetch-roles.sh` | Pin move | 2 |
| `lab/inventory/group_vars/all.yml` | Enclave data and the switch | 3 |
| `lab/tests/test_enclaves.py` | Create | 3, 4, 5, 6 |
| `lab/playbooks/templates/firewalld/*.xml.j2` | Create: three zones, three policies | 4 |
| `lab/playbooks/enclave_firewall.yml` | Create | 4 |
| `lab/playbooks/gitlab.yml`, `lab/playbooks/nexus.yml` | Skip their port opens when the switch is on | 4 |
| `lab/playbooks/enclave_checks.yml` | Create | 5 |
| `lab/playbooks/intake_reach_checks.yml` | Assert the port table | 5 |
| `docs/policy/dmz-to-vetting-firewall.md` | Create | 6 |
| `lab/README.md`, `docs/as-built/03-crossing-1-and-intake.md`, `docs/as-built/05-lab-and-operations.md`, `cross-enclave-architecture.md` | The zones, the policy, the limit | 7, 9 |

---

### Task 1: Gate and test runner

- [ ] **Step 1: Merge.** `git fetch && git merge origin/main`. Expect text clashes in `lab/README.md` and `docs/as-built/`; keep both texts.
- [ ] **Step 2: Re-check the Interfaces** in the merged code: the groups `acquire`, `dmz_internal`, `vetting`, `target_a`, `supply_chain`; `intake_port: 8443` and `nexus_network: nexus`; the `PublishPort` lines in `caddy-intake.container.j2`, `caddy-nexus.container.j2` and `gitlab.container.j2`; the `__fw` port tasks in `gitlab.yml` and `nexus.yml`; `lab_registry_auth` in `acquire_runner.yml` (spec Call 3). If S3 merged, tgta-pilot01 is in `target_a`.
- [ ] **Step 3: Read the lab, read-only.** On vet-store01, vet-git01 and dmz-git01: `rpm -q firewalld`, `podman info --format '{{.Host.NetworkBackend}}'`, the `firewall_driver` in `/usr/share/containers/containers.conf` and `/etc/containers/containers.conf`, and `podman network ls`. Expected: firewalld absent; netavark with nftables. On vet-store01: `ip -4 addr` on the nexus bridge shows 10.89.0.0/24. **Stop and report** if netavark uses iptables, or if firewalld is already there.
- [ ] **Step 4: Runner.** Copy `C:/Users/user/Documents/claude-code/asc-86-p1-f4-s3-catalog-match/.superpowers/sdd/2026-11-26-p1-f4-s3-catalog-match/run-tests.sh`. Remote dir `~/tbd-s4-enclaves-test`; tar `lab/inventory lab/playbooks lab/tests docs/policy`; target `lab` runs `python3 -m unittest discover -s lab/tests`.
- [ ] **Step 5: Open the follow-up issue** for spec Call 3 (plan's call 4). No commit in this task.

### Task 2: firewalld in the image (cross-repo, GATED on Joe's merge there)

**Files:** bootc-airgap `images/base/Containerfile`; this repo `lab/fetch-roles.sh`.

- [ ] **Step 1: bootc-airgap issue and branch.** In `C:/Users/user/Documents/claude-code/architecture-bootc-airgap`, follow its handoff note's workflow. Issue: "Server image has no host firewall". Branch from its `origin/main`, not from the local `lab-backdate-certs` checkout.
- [ ] **Step 2: Change.** Add `firewalld \` to the `dnf -y ${opts} install` list in `images/base/Containerfile`, next to `chrony`. Run that repo's own lint and tests as its README says.
- [ ] **Step 3: PR there** with `Closes #<n>`, the PR body file ending `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. **Stop until Joe merges it.** Carry on with Tasks 3 to 7 meanwhile.
- [ ] **Step 4: Pin move.** `git -C ../architecture-bootc-airgap log --oneline eb78bdd..<merged sha>`; read every commit. Report any that touch `ansible/roles/bootc_pxe` or `lab/inventory`. Set `BOOTC_AIRGAP_REF` to the merge commit, run `lab/fetch-roles.sh`. Commit `chore(lab): move the bootc-airgap pin for firewalld in the server image (#TBD)`.

### Task 3: The enclaves as data

**Files:** Modify `lab/inventory/group_vars/all.yml`. Create `lab/tests/test_enclaves.py`.

**Interfaces:**
- `lab_enclaves: {dmz: {groups: [acquire, dmz_internal], cidrs: [...]}, vetting: {...}, target_a: {...}}`
- `lab_mgmt_sources: [10.77.0.10/32]`, `lab_fw_mgmt_only: [dmz-git01]`, `lab_enclave_firewall: true`
- `enclave_firewall_exempt` (per host, default `false`): `enclave_firewall.yml` and its checks skip a host with `true` and print `EXEMPT <host>`. Add a test, `test_exempt_host_is_skipped_and_named`. P1-F8-S3 sets it for tgta-pilot02 (Joe, 2026-11-27).
- `lab_fw_exceptions: [{to: vet-store01, from: acquire01, port: 8443, why: "P.9 intake"}, {to: dmz-git01, from: acquire01, port: 443, why: "P.12 runner"}]`
- `enclave_probe_ports: [22, 80, 443, 2222, 3128, 5000, 5002, 5003, 8081, 8443, 9090, 60999]`
- Test helpers: `load_all_vars() -> dict`, `host_enclave(name) -> str`, reusing `load_inventory` from `test_lab_hosts.py` by import.

- [ ] **Step 1: Failing tests:**
  - `test_enclave_cidrs_cover_exact_ranges`: for each enclave, `ipaddress.collapse_addresses(cidrs)` equals `summarize_address_range(first, last)` for .120-.129, .130-.139, .140-.149.
  - `test_enclaves_do_not_overlap_and_exclude_mgmt`: no two CIDRs overlap; 10.77.0.10 is in none.
  - `test_every_supply_chain_host_is_in_one_enclave`: each host with `ansible_host` under `supply_chain` is in exactly one enclave by group, and its IP is in that enclave's CIDRs.
  - `test_exceptions_are_exactly_two`: the list equals the two rows above; `8443` equals `intake_port` in `group_vars/nexus_servers.yml`.
  - `test_mgmt_only_hosts_exist`: every name in `lab_fw_mgmt_only` is an inventory host.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Add the vars,** each with a one-line comment saying why (P.9, P.11, P.12).
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit** `feat(lab): describe the enclaves and the two cross-zone flows as data (#TBD)`.

### Task 4: Zones, policies and the playbook

**Files:** Create `lab/playbooks/templates/firewalld/sc-lab.xml.j2`, `sc-peers.xml.j2`, `sc-containers.xml.j2`, `sc-lab-fwd.xml.j2`, `sc-peers-fwd.xml.j2`, `sc-containers-fwd.xml.j2`, `lab/playbooks/enclave_firewall.yml`. Modify `gitlab.yml`, `nexus.yml`, `test_enclaves.py`.

**Interfaces:**
- `enclave_firewall.yml`: `hosts: supply_chain`, `serial: 1`, `become: true`. Facts it sets: `__enclave`, `__peer_sources`, `__exceptions` (rows whose `to` is this host, with `from` resolved to its `ansible_host`), `__container_subnets`, `__lab_nic` (by MAC from `hostvars[groups['pxe_servers'][0]].bootc_pxe_hosts`).
- Order: assert firewalld running; set `LogDenied=unicast`; write `sc-peers` and `sc-containers`, then the three policies, then `sc-lab`; `firewall-cmd --reload` (handler, flushed); `nmcli connection modify <lab profile> connection.zone sc-lab` and `nmcli connection up`; `wait_for_connection`; read back with `firewall-cmd --get-active-zones` and assert.
- Off form (`lab_enclave_firewall: false`): zone back to `public` first, then delete the `sc-*` files, then reload.

- [ ] **Step 1: Failing tests** in `test_enclaves.py`:
  - `test_sc_lab_rejects_by_default`: `sc-lab.xml.j2` has `target="%%REJECT%%"`, no `<service`, and its rich rules loop over `__exceptions` only.
  - `test_forward_policies_mirror_zones`: each `*-fwd.xml.j2` has `<ingress-zone name="sc-...">`, `<egress-zone name="ANY">`, and the same target as its zone; `sc-lab-fwd` loops over `__exceptions` too.
  - `test_peers_written_before_lab_nic_moves`: in `enclave_firewall.yml`, the task that templates `sc-peers` comes before the `nmcli` task, and the play has `serial: 1`.
  - `test_log_denied_is_set`: the play sets `LogDenied=unicast`.
  - `test_port_opens_skip_when_zones_on`: the firewalld port tasks in `gitlab.yml` and `nexus.yml` name `lab_enclave_firewall` in `when`.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Subnets: `podman network ls --format '{{.Name}}'`, then `podman network inspect` per name, as root. A host with no podman gives an empty list and an `sc-containers` zone with no sources.
- [ ] **Step 4: Run, see them pass.** Then `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/enclave_firewall.yml`.
- [ ] **Step 5: Commit** `feat(lab): enclave zones and forward policies with firewalld (#TBD)`.

### Task 5: The checks

**Files:** Create `lab/playbooks/enclave_checks.yml`. Modify `lab/playbooks/intake_reach_checks.yml`, `test_enclaves.py`.

**Interfaces:**
- `enclave_checks.yml` tags: `acquire01`, `route`, `dmz-git01`, `vetting`, `target_a`, `mgmt`, `log`. Each probe task prints a table `src dst port result` with result `open` or `closed (<errno>)`.
- Expected results come from one var, `__expect`, built from `lab_enclaves`, `lab_fw_mgmt_only` and `lab_fw_exceptions`. Nothing is hand-listed.
- `intake_reach_checks.yml`: `__expect_open` = all ports on .10 that answered before, plus `.121:443` and `.131:8443`. Every other pair must be closed.

- [ ] **Step 1: Failing tests:**
  - `test_expectations_from_data`: a pure function in the test, `expected(src, dst, port)`, gives `open` only for same-enclave pairs (minus mgmt-only hosts), management, and the two exceptions. The test asserts the playbook's `__expect` expression names the same three vars.
  - `test_route_probe_cleans_up`: the `route` block has an `always:` that runs `ip route del 10.89.0.0/24`.
  - `test_reach_table_is_asserted`: `intake_reach_checks.yml` has an `assert` on the port table and no longer says "PRINTED, NOT ASSERTED".
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Probes run as one shell loop per source host. The route probe reads the nexus and caddy-nexus container IPs on vet-store01 first (`podman inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}'`). The log check greps `journalctl -k --since @<epoch>` for `SRC=10.77.0.120` and asserts at least one denied `DPT=` from the probe list.
- [ ] **Step 4: Run, see them pass.** `--syntax-check` both playbooks.
- [ ] **Step 5: Commit** `feat(lab): prove the enclave walls from every zone (#TBD)`.

### Task 6: The policy document

**Files:** Create `docs/policy/dmz-to-vetting-firewall.md`. Modify `test_enclaves.py`.

- [ ] **Step 1: Failing test** `test_policy_doc_matches_exceptions`: the doc's rule table, parsed by `|` rows, holds one `allow` row per `lab_fw_exceptions` entry (source IP, destination IP, port, `tcp`) and a final `deny and log` row for any source to any destination.
- [ ] **Step 2: Run, see it fail.**
- [ ] **Step 3: Write it.** Sections: what this firewall protects; the rule table; default deny; logging; "the vetting enclave never starts a connection to the DMZ"; how the lab enforces it (host firewalld, P.11); what a real appliance must do the same; the known limit from spec Call 3 with its issue link. Readers are a firewall admin and a compliance reader. Each sentence 30 words or fewer.
- [ ] **Step 4: Run, see it pass.**
- [ ] **Step 5: Commit** `docs(policy): the DMZ-to-vetting firewall policy (#TBD)`.

### Task 7: Docs before the live run

- [ ] **Step 1:** `lab/README.md`: an "Enclave firewall" section: what it allows, the off switch, how to add a flow (one data row plus one policy row), and how to read the deny log.
- [ ] **Step 2:** `docs/as-built/03-crossing-1-and-intake.md` and `05-lab-and-operations.md`: the "flat switch" limits become the zones; the PXE registry login becomes a named limit. `python docs/as-built/check_pages.py`.
- [ ] **Step 3: Commit** `docs: describe the enclave firewall (#TBD)`. Push the branch.

### Task 8: LIVE, GATED. Image, zones, proof

**Gates:** Joe's go-ahead, and Task 2's bootc-airgap PR merged. Tasks 3 to 7 pass. Quiet times. Lab copy at `~/tbd-s4-lab` on the PXE VM after `lab/fetch-roles.sh`.

- [ ] **Step 1: Before.** `intake_reach_checks.yml`, the old way (from `main`'s copy). Save the table.
- [ ] **Step 2: Image.** Build and push `bootc/server:stable` with bootc-airgap's `bootc_image_build` role (`bootc_build_action: build`, then promote), as its `lab_patch_cycle.yml` steps 1 and 2 do. Record the new digest. `skopeo inspect` it and confirm `firewalld` is in its rpm list.
- [ ] **Step 3: Host by host,** in power order (vet-store01, vet-git01, dmz-git01, acquire01, target A):
  1. `lab-running-jobs.sh` prints nothing.
  2. `sudo bootc upgrade --apply`; wait for SSH.
  3. `enclave_firewall.yml --limit <host> --check --diff`; read the diff. Then without `--check`.
  4. That host's regression playbook: `nexus_checks.yml`, `gitlab_checks.yml`, `acquire_runner_checks.yml`, or `isolated.yml` for target A.
  - If a regression check fails: run the off form on that host, record the issue, stop and report.
- [ ] **Step 4:** `enclave_firewall.yml` on all hosts: `changed=0`.
- [ ] **Step 5:** `enclave_checks.yml`. Save the output.
- [ ] **Step 6:** `intake_reach_checks.yml`: the "after" table, now asserted.
- [ ] **Step 7:** `intake_drop_checks.yml`, `telemetry_proxy_checks.yml`, `vetting_checks.yml`, and one acquire run to a quarantine drop.
- [ ] **Step 8:** The off-switch round trip on tgta-pilot02 (AC8). Then reboot vet-store01 and run `enclave_checks.yml --tags acquire01,route` (AC9).
- [ ] **Step 9: Screenshots** (`lab/tools/screenshots/`): before and after tables; the `enclave_checks.yml` recap; the vet-store01 log excerpt. No tokens or passwords on screen.

### Task 9: Record the story

- [ ] **Step 1: As-built:** "What was proven" rows in 03 and 05, with the check names. `check_pages.py`.
- [ ] **Step 2: `cross-enclave-architecture.md`:** the "Crossing 1 firewall" lab row now names the zones and the policy document.
- [ ] **Step 3: Vault:** implementation notes (decisions, the host-by-host log, issues, the Call 3 issue link); the Screenshots page under P1-F0-S4; the feature file's status.
- [ ] **Step 4: Commit** `docs: record the enclave firewall (#TBD)`.

### Task 10: Finish

- [ ] **Step 1:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 2: PR** titled `feat(lab): enclave firewall zones and the DMZ intake flow (P1-F0-S4)`. Body: `Closes #TBD`, the bootc-airgap PR link, the before and after tables, the plan's calls, ending `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. `gh pr create --body-file`. Joe merges.

## Self-review

- **Spec coverage:** image (Tasks 2, 8; AC1); zones and exceptions (3, 4, 8; AC2); logging (4, 5, 8; AC3); probes and route (5, 8; AC4); job view (5, 8; AC5); regressions (8; AC6); policy (6; AC7); off switch (4, 8; AC8); reboot (8; AC9); record (7, 9, 10; AC10).
- **Names:** the six zone and policy names, `lab_enclaves`, `lab_fw_exceptions`, `lab_fw_mgmt_only`, `lab_mgmt_sources`, `lab_enclave_firewall` and `enclave_probe_ports` match the spec.
- **Stops:** one planned stop, Joe's merge in bootc-airgap (Task 2 Step 3). Tasks 3 to 7 run during it.
