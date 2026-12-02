# P1-F0-S4: enclave separation and the DMZ intake flow (design)

- **Story:** P1-F0-S4 Enclave separation and the DMZ intake flow, [P1-F0 in the vault](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F0%20Lab%20enclaves%20and%20transfer%20media.md)
- **Issue:** [#108](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/108)
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F0-S0, S1 and S2 (the hosts, done); P1-F3-S1 (Nexus, caddy-intake on 8443, caddy-nexus refusing DMZ sources); P1-F2-S0 and S1 (dmz-git01, acquire01's runner); #33 (the telemetry proxy). P1-F0-S3 (tgta-pilot01) if it merged first; this story works either way. Plan decisions P.9, P.11, P.12.

## Goal and why

The story, in Joe's words: "an attacker in the DMZ can add untrusted content to quarantine and do nothing else."

Today the lab switch is flat. Every host can reach every other host. caddy-nexus refusing DMZ addresses is the only network control, and it works by source IP inside one app. P1-F3-S1 measured what a DMZ job container could reach: SSH and GitLab on vet-git01, and every Caddy port on vet-store01.

This story adds the firewall that the design draws between the DMZ and the vetting enclave (P.11). It also walls off target A. In the lab, host firewalld on each host stands in for a firewall appliance. The rule set is written down as the policy a real appliance would enforce.

## In, out and anti-goals

**In:**
- firewalld on every supply-chain host, applied by one Ansible playbook, with an off switch.
- Zones by enclave, two named exceptions, deny-and-log for everything else.
- The rules also cover traffic that podman forwards to containers, and routing through vet-store01.
- A check playbook that probes from every zone and reads the deny log.
- The policy document (AC4).
- firewalld in the lab's bootc server image (Call 1). It isn't there today (implementation note F1S3.13).

**Out:**
- The PXE VM's own firewall. It is bootc-airgap's, and management must reach every host. See Call 3 for the gap this leaves.
- Per-port hardening inside an enclave. A host accepts all ports from its own enclave, as the story says.
- UDP probes. No lab service crosses a zone on UDP, except DHCP and NTP to the PXE VM, which are outbound.

**Anti-goals:**
- **No rule that only works because of the switch.** Each host refuses on its own, so a host moved to another network keeps its policy.
- **No lockout.** Management (10.77.0.10) is accepted on every host before any reject is applied.
- **Don't remove caddy-nexus's refusal of DMZ addresses.** It stays as a second layer.

## The design

### The picture

```mermaid
flowchart LR
  MG["bootc-lab-pxe 10.77.0.10<br/>management: accepted everywhere"]
  subgraph DMZ["DMZ 10.77.0.120-129"]
    ACQ["acquire01 .120<br/>uplink"]
    DG["dmz-git01 .121"]
  end
  FW{{"DMZ-to-vetting firewall<br/>(host firewalld in the lab)"}}
  subgraph VET["Vetting 10.77.0.130-139"]
    VG["vet-git01 .130"]
    VS["vet-store01 .131<br/>caddy-intake :8443"]
  end
  subgraph TA["Target A 10.77.0.140-149"]
    TI["tgta-import01 .140"]
    TP["tgta-pilot01 .141<br/>tgta-pilot02 .142"]
  end
  ACQ -->|"HTTPS 443 only (P.12)"| DG
  ACQ -->|"8443 only: the one allowed flow (P.9)"| FW --> VS
  VG <-->|"all ports, same enclave"| VS
  TI <-->|"all ports, same enclave"| TP
  VET -.->|"refused and logged"| DMZ
  DMZ -.->|"refused and logged"| TA
  TA -.->|"refused and logged"| VET
```

### How a packet is judged on one host

```mermaid
flowchart TD
  P["Packet arrives on the lab NIC"] --> S{"Source in sc-peers?<br/>own enclave CIDRs or 10.77.0.10"}
  S -->|yes| A["ACCEPT (to the host or forwarded to a container)"]
  S -->|no| C{"Source in sc-containers?<br/>this host's podman subnets"}
  C -->|yes| A
  C -->|no| E{"Matches a named exception?<br/>acquire01 to 8443 on vet-store01,<br/>acquire01 to 443 on dmz-git01"}
  E -->|yes| A
  E -->|no| R["REJECT, logged by LogDenied"]
```

### 1. The enclaves as data

`lab/inventory/group_vars/all.yml` gets the ranges as CIDR lists. The ranges don't fall on CIDR edges, so each one is a short list:

| Enclave | Groups | Range | CIDRs |
|---|---|---|---|
| `dmz` | `acquire`, `dmz_internal` | .120 to .129 | `10.77.0.120/29`, `10.77.0.128/31` |
| `vetting` | `vetting` | .130 to .139 | `10.77.0.130/31`, `10.77.0.132/30`, `10.77.0.136/30` |
| `target_a` | `target_a` | .140 to .149 | `10.77.0.140/30`, `10.77.0.144/30`, `10.77.0.148/31` |

Beside it:
- `lab_mgmt_sources: [10.77.0.10/32]`.
- `lab_fw_mgmt_only: [dmz-git01]`. Such a host does not accept its own enclave, only management and its exceptions.
- `lab_fw_exceptions`: the two cross-flows, `{to: vet-store01, from: acquire01, port: 8443}` (P.9) and `{to: dmz-git01, from: acquire01, port: 443}` (P.12).
- `lab_enclave_firewall: true`, the off switch.
- `enclave_firewall_exempt: false` per host, the exemption. A host with `true` is skipped by the playbook and its checks, and both print its name. P1-F8-S3 sets it for tgta-pilot02, whose vendor bootc image may lack firewalld (Joe, 2026-11-27).

A unit test proves each CIDR list covers exactly its range, with no overlap, and that every supply-chain host sits in one enclave.

### 2. Zones and policies on each host

`lab/playbooks/enclave_firewall.yml` runs on `supply_chain`, one host at a time (`serial: 1`). It writes firewalld XML from templates, then reloads. XML files make the result easy to diff and test. It writes:
- **Zone `sc-lab`:** the lab NIC. Target `%%REJECT%%`. No services. One rich rule per exception that names this host, e.g. `source address=10.77.0.120 port 8443/tcp accept`.
- **Zone `sc-peers`:** sources are the host's enclave CIDRs (none for a `lab_fw_mgmt_only` host) plus `lab_mgmt_sources`. Target `ACCEPT`.
- **Zone `sc-containers`:** sources are this host's podman network subnets, read with `podman network inspect` at apply time. Target `ACCEPT`. Without it, a GitLab job container could not reach GitLab on its own host.
- **Policies `sc-lab-fwd`, `sc-peers-fwd` and `sc-containers-fwd`:** the same three rules for forwarded traffic (ingress the zone, egress `ANY`).

The policies matter because podman's published ports use DNAT. A packet for caddy-intake on 8443 is forwarded to a container, not delivered to the host. Every published port keeps its number (`PublishPort=8443:8443`), so the same port match works on both paths. A reject in any nftables base chain is final, so podman's own accept rules can't undo it.

`LogDenied=unicast` goes in `/etc/firewalld/firewalld.conf`. Each reject then leaves a kernel log line with `SRC=` and `DPT=`.

The lab NIC is found by its MAC from `bootc_pxe_hosts`. Its NetworkManager profile gets `connection.zone=sc-lab`, so the zone survives a reboot. acquire01's uplink stays in `public`.

### 3. firewalld in the image

The bootc server image has no firewalld. Call 1 picks where it comes from. The recommendation is a bootc-airgap PR adding `firewalld` to `images/base/Containerfile`'s install list. The lab's RPM mirror already carries it, for the STIG layer.

After Joe merges it there:
1. Move the pin in `lab/fetch-roles.sh`.
2. Rebuild `bootc/server:stable` with bootc-airgap's `bootc_image_build` role.
3. Upgrade each host in power order with `bootc upgrade --apply`, then run `enclave_firewall.yml --limit` that host before moving on.

The new firewalld starts in `public` (SSH only), so GitLab and Nexus are down until step 3's playbook runs. Doing it host by host keeps that gap to minutes. tgta-pilot01 (S3) already has firewalld from its Kickstart.

### 4. Other playbooks stop opening ports

`gitlab.yml` and `nexus.yml` open their ports in the default zone when firewalld runs. After this story that zone holds no lab NIC, so those rules would do nothing but mislead. Their port tasks gain `and not (lab_enclave_firewall | bool)`.

### 5. The checks

`lab/playbooks/enclave_checks.yml` is read-only, except one temporary route. Each probe is `timeout 3 bash -c "</dev/tcp/$h/$p"` from the source host, so the source IP is real. Ports probed: `enclave_probe_ports: [22, 80, 443, 2222, 3128, 5000, 5002, 5003, 8081, 8443, 9090, 60999]`. That is every port a lab service uses, plus two unused ones.

| From | Must answer | Must fail (every probed port) |
|---|---|---|
| acquire01 | vet-store01 8443; dmz-git01 443 | the rest of vet-store01 and dmz-git01; vet-git01; target A |
| acquire01, routed via .131 | none | the nexus and caddy-nexus container IPs on 10.89.0.0/24 |
| dmz-git01 | none outside the DMZ | vetting; target A |
| vet-git01, vet-store01 | each other (443, 5002 on vet-store01) | acquire01; dmz-git01; target A |
| target A hosts | none outside target A | DMZ; vetting |
| bootc-lab-pxe | 22 on every host | none |

For the route probe, the play adds `10.89.0.0/24 via 10.77.0.131` on acquire01 and removes it in an `always:` block. A DMZ attacker with root could add that route, so the test does too. The container IPs come from `podman inspect` on vet-store01.

The log check reads `journalctl -k --since <play start>` on vet-store01 and vet-git01. It asserts lines with `SRC=10.77.0.120` and a denied `DPT=`.

`intake_reach_checks.yml`'s port table becomes an assertion too. From a rootless job container on acquire01, only .10's ports, .121:443 and .131:8443 may answer. That is the view a job has.

Regression: after the zones, the existing checks must still pass. They are `nexus_checks.yml`, `intake_drop_checks.yml`, `telemetry_proxy_checks.yml`, `acquire_runner_checks.yml`, `gitlab_checks.yml` (both GitLabs) and `vetting_checks.yml`.

### 6. The policy document (AC4)

`docs/policy/dmz-to-vetting-firewall.md` is written for a firewall admin who has not read this repo. It has one rule table: source, destination, port, protocol, action, why. It also covers default deny, logging, "nothing from vetting to the DMZ", and how the lab enforces it. A unit test compares the table rows with `lab_fw_exceptions`, so the document and the lab can't drift.

## Amendment (2026-11-28): Published container ports

**Found live (Task 8, #108).** Section 2 says a reject in the forward policies is final, so podman's DNAT can't undo it. That is true for netavark's own chains. It is not true for firewalld's: firewalld 2.4.3 puts `ct status dnat accept` in its `filter_FORWARD` chain, before the jump to the forward policies. Every DNAT'd packet is accepted there, so `sc-lab-fwd` never sees it. With the zones on, acquire01 still reached vet-store01 on 443, 5002 and 5003, and vet-git01 reached tgta-import01 on 443 and 5000. The input path was closed; the published ports were open.

**Tried and dropped.** A rich rule in `sc-lab-fwd` lands after the accept. `StrictForwardPorts=yes` replaces the accept with a reject for every DNAT'd packet, peers and named flows included, so it can't be used without per-port forward-ports.

**The fix (Joe's call, option b): a second table of ours.**
- `enclave_firewall.yml` writes `table inet sc_enclave` to `/etc/nftables/sc-enclave.nft` from the same data as the zones (`lab_enclaves`, `lab_fw_exceptions`, `lab_mgmt_sources`). `sc-enclave-nft.service` (oneshot, `After=firewalld.service`, `RemainAfterExit=yes`) loads it with `nft -f`.
- The file starts with `table inet sc_enclave {}` and `delete table inet sc_enclave`, so a reload replaces the table whole. `nft -c -f` checks the file before it lands.
- One base chain, `type filter hook forward priority filter - 10; policy accept;`. It runs before firewalld's chain at `filter + 10`. A reject in any base chain is final, so firewalld's later accept can't undo it.
- Every rule is for `iifname <lab NIC> ct status dnat`, in this order: accept management sources; accept this host's own enclave (none for a management-only host); accept each named flow that ends at this host, matched on `ct original proto-dst <port>` (the published port, not the rewritten one); then log with `sc-enclave-dnat-reject: ` and `reject with icmpx admin-prohibited`.
- Traffic from the host's own containers does not arrive on the lab NIC and is not touched.
- The off form stops and disables the unit, deletes the table, and removes the file and the unit. An exempt host gets none of it. A second run reports `changed=0`; the table is reloaded only when the file changed.

**Also fixed.** The play's "firewalld runs here" assert and `--check-config` now wait for a real run, so `--check --diff` works on a host whose firewalld is still off.

**Acceptance criteria 3 and 4 now hold on the DNAT path too.** The probes in section 5 are the proof: from acquire01 only 8443 on vet-store01 answers, and from a vetting host nothing on target A answers.

## Interfaces

**Offers:**
| What | Exact form | Used by |
|---|---|---|
| Enclave data | `lab_enclaves`, `lab_mgmt_sources`, `lab_fw_exceptions`, `lab_fw_mgmt_only`, `lab_enclave_firewall` in `group_vars/all.yml` | any later host or flow |
| Within target A | all ports accepted between .140 and .149, so pilots reach tgta-import01's Nexus on 443 | P1-F7-S1, P1-F8-S1 to S3 (G6, G7) |
| Within vetting | all ports between vet-git01 and vet-store01 | P1-F4, P1-F5 (G2, G3, G4) |
| A new cross-zone flow | one `lab_fw_exceptions` row plus one policy-doc row, both in the same PR | any later story |
| Checks | `lab/playbooks/enclave_checks.yml`; `enclave_probe_ports` | Gate 1 (P1-F8-S4, G7) |
| Policy | `docs/policy/dmz-to-vetting-firewall.md` | compliance readers |

**Assumes:**
- Done: groups `acquire`, `dmz_internal`, `vetting`, `target_a`, `supply_chain` in `hosts.yml`; `bootc_pxe_hosts` MACs; `intake_port: 8443`; `nexus_network: nexus` (10.89.0.0/24); the Caddy `PublishPort` lines.
- G1, P1-F0-S3: if merged, tgta-pilot01 is in `target_a` and runs firewalld. If not, the play covers seven hosts.
- G6, P1-F7-S1: target A's Nexus listens on tgta-import01 and is reached only from target A. No new exception.
- G6, P1-F6-S3 and G1, P1-F0-S5: media moves by Hyper-V, not the network, so no rule is needed.
- No story in the batch needs a new cross-zone network flow. If one does, it adds a row (above).

## Acceptance criteria

1. **Image (setup):** every image-mode supply-chain host boots a `bootc/server:stable` digest that contains `firewalld`. `firewall-cmd --state` says `running` on every supply-chain host.
2. **Zones (story AC1):** on every host, the lab NIC is in `sc-lab` and `sc-peers` holds exactly its enclave CIDRs plus 10.77.0.10/32. dmz-git01 holds only 10.77.0.10/32. Only vet-store01 and dmz-git01 have exception rich rules, and they match `lab_fw_exceptions`. A second run of `enclave_firewall.yml` reports `changed=0`.
3. **Logging (story AC2):** `LogDenied=unicast` on every host. After the probes, vet-store01's and vet-git01's kernel logs show rejects from `SRC=10.77.0.120`.
4. **Probes (story AC3):** `enclave_checks.yml` passes every row of the table in section 5, including the route probe and management SSH.
5. **Job view:** `intake_reach_checks.yml` passes with its port table asserted.
6. **Nothing broke:** the six regression playbooks in section 5 pass, and one scheduled acquire run lands a drop in quarantine end to end.
7. **Policy (story AC4):** `docs/policy/dmz-to-vetting-firewall.md` exists. `lab/tests/test_enclaves.py` proves its table matches the lab's rules.
8. **Off switch:** `enclave_firewall.yml -e lab_enclave_firewall=false` on one test host puts its NIC back in `public` and removes the `sc-*` files. Running it again with the switch on restores the zones. Tried on tgta-pilot02, which serves nothing yet.
9. **Survives a reboot:** after a reboot of vet-store01, `enclave_checks.yml --tags acquire01` still passes.
10. **Screenshots (story AC5)** and **design and plan in Obsidian (story AC6)**, as the story says.

## Live proof

1. Before anything changes, run `intake_reach_checks.yml` to save the flat-switch port table as the "before" picture.
2. After Joe merges the bootc-airgap PR: pin move, then the image rebuild.
3. Host by host in power order, run `bootc upgrade --apply`, then `enclave_firewall.yml --limit <host>`, then its regression check. Wait for no running jobs first (`lab/hyperv/lab-running-jobs.sh`).
4. `enclave_checks.yml` in full. Save the output.
5. `intake_reach_checks.yml` again: the "after" table.
6. The regression playbooks, then one acquire run to a quarantine drop.
7. The off-switch round trip on tgta-pilot02, and the reboot of vet-store01.

**Screenshots:**
- The "before" and "after" port tables side by side (check output).
- The `enclave_checks.yml` recap, with the probe table.
- A kernel log excerpt from vet-store01 with the `filter_IN_sc-lab_REJECT` lines. IPs and ports only, no secrets.

## Cost in the lab

| Item | Cost |
|---|---|
| Disk | About 40 MB more per image (firewalld and its Python), plus one new image in the PXE registry (about 1.5 GB until pruned) |
| RAM | firewalld uses about 40 MB per host, so about 0.3 GB across the lab. No new VM. |
| Time | Image build about 15 minutes. Upgrade and reboot about 5 minutes a host; vet-git01 and dmz-git01 need about 10 for GitLab. About 1.5 hours in all. |
| Outage | Each host is down for its reboot, and its services wait for its zone run. Plan around the acquire schedule and the quiet times. |

## Risks

| Risk | Effect | Answer |
|---|---|---|
| A container path is missed (DNAT, job containers, the nexus network) | GitLab, Nexus or a job breaks | `sc-containers` and the forward policies, then the six regression checks per host |
| The forward policy lets a DMZ packet reach a container | The policy is weaker than claimed | The route probe and the per-port probes test the forward path, not only the host |
| `firewall-cmd --reload` drops podman's rules | Containers lose their network | AlmaLinux 10's netavark uses its own nftables table, which a reload doesn't touch. Task 1 checks the driver. |
| A host auto-applies the new image before its zone run | That host's services are down until the run | The host-by-host order. The gap is a few minutes and is fixed by one command. |
| LogDenied floods the journal | Disk on small hosts | The lab sends little traffic. The check counts lines; the risk is noted in the as-built page. |
| The pin move brings other bootc-airgap changes | Surprise changes on the PXE VM | The gate reads the bootc-airgap diff between pins before moving |

## Calls for Joe

1. **Where firewalld comes from on image hosts.**
   - Options: (a) a bootc-airgap PR adds `firewalld` to the base image's package list, then a pin move; (b) this repo builds its own derived image, `bootc/supply-chain-host`, from `server:stable` plus firewalld, and every host does `bootc switch`; (c) no firewalld: native nftables rules from a file.
   - **Recommendation: (a).** A server image with no host firewall is a gap in bootc-airgap too. One image stream stays simple, and the host checks need no change.
   - If (b): no other repo's PR, but a second image stream to keep current, and `host_checks.yml` expects the new ref. If (c): the story's AC1 wording ("firewalld zones") changes, and the policy is harder for a RHEL admin to read.
   - With (a), the build stops after the PR until Joe merges it in bootc-airgap.
2. **What a host accepts from its own enclave.**
   - Options: (a) all ports, as the story says; (b) only the ports each host serves.
   - **Recommendation: (a).** It matches the AC and the story's aim, which is the zone edges. (b) needs a port list per host that every later story must keep up.
   - If (b): each host gets a `lab_fw_ports` list, and stories that add a service must add their port.
3. **The PXE VM is a path around the firewall.** acquire01 holds the lab registry login, written by `acquire_runner.yml` from `lab_registry_auth`. It is the same login the image build pushes with. The PXE VM also serves Kickstarts, which carry it, to every lab address. So a DMZ attacker with root could push a new `bootc/server:stable`, and the lab hosts would apply it.
   - Options: (a) record it now as a known limit, in the policy document and the as-built page, with a follow-up story: a pull-only login for the DMZ and the PXE web root closed to the DMZ; (b) do that story's work inside S4.
   - **Recommendation: (a), with the follow-up issue opened at build start.** The fix changes bootc-airgap's registry login model, which is its own story. S4 stays reviewable. This path is bootstrap plumbing, not part of the chain's design, which has its own registries per enclave.
   - If (b): S4 grows a bootc-airgap registry change and a second pin move, and its build waits on both.

## Claude's calls

- **Firewalld XML from templates, not one `firewalld` module call per rule:** the whole result is one diff, and the tests can read it.
- **REJECT, not DROP:** a fast refusal makes the probes quick and clear. A real appliance may drop; the policy document says either is fine.
- **Rules on both the input and the forward path:** podman's DNAT sends published ports through forward.
- **`serial: 1` and management accepted first:** no host is ever cut off from Ansible.
- **The route probe adds a real route on acquire01:** that is what an attacker would do. It is removed in `always:`.
- **caddy-nexus keeps refusing DMZ sources:** two layers are better than one, and it costs nothing.
- **The policy document lives in `docs/policy/`:** it is for readers outside the lab, so it stays apart from the as-built pages.
- **The probe list is the lab's service ports, not all 65,535:** default-deny means any other port gets the same reject. Two unused ports prove it.
