# 12. Network automation

This page is adjacent scope. It sketches how a program could manage network devices from the same release model. It is for teams that must provision and configure switches, routers and firewalls without hands-on steps. The lab builds none of it.

## Where ISE fits

Cisco ISE is not a provisioning tool. It is network access control (802.1X, posture and guest access) and device administration sign-in (TACACS+). It is useful as the sign-in service for network devices once they are up. It does not push images or configs.

What a team usually wants is different. Device configs live in GitLab, and a device is provisioned and configured by itself. That is network config-as-code plus zero-touch provisioning.

## The pattern

```mermaid
flowchart LR
  subgraph GITLAB["GitLab"]
    TPL["Templates and roles<br/>low side, lower sensitivity"]
    VARS["Environment variables and inventory<br/>high side only"]
  end
  SOT["Source of truth<br/>NetBox or Nautobot<br/>devices, interfaces, IPs, VLANs"]
  VAL["Pre-deploy validation<br/>Batfish"]
  ANS["Ansible<br/>cisco.ios, cisco.nxos, cisco.asa,<br/>junipernetworks.junos, paloaltonetworks.panos"]
  ZTP["ZTP services<br/>DHCP and TFTP or HTTP"]
  IMG[("Approved store<br/>vetted device images")]
  DEV["Devices"]
  FMC{{"Cisco FMC<br/>for FTD"}}
  ISE{{"Cisco ISE<br/>TACACS+ and 802.1X"}}
  TPL --> ANS
  VARS --> SOT
  SOT --> ANS
  ANS --> VAL
  VAL --> ANS
  IMG --> ZTP
  ZTP -- "day 0: image and bootstrap config" --> DEV
  ANS -- "day 1 on: full config" --> DEV
  ANS -- "FTD policy by API" --> FMC --> DEV
  ISE -. "sign-in" .-> DEV
  classDef notbuilt fill:#fef7e0,stroke:#b06000,stroke-dasharray: 5 5
  class TPL,VARS,SOT,VAL,ANS,ZTP,IMG,DEV,FMC,ISE notbuilt
```

*Nothing here is built. Every box has a dashed outline for that reason.*

The vetted device images reach the approved store by the same path as other raw files. Templates and roles hold the lower-sensitivity data on the low side. Inventory and variables stay on the high side only.

## Day-0 setup by vendor

| Vendor | Day-0 mechanism |
|---|---|
| Cisco IOS-XE | ZTP (a DHCP option that runs a Python script) or PnP |
| Cisco NX-OS | POAP |
| Cisco ASA | Bootstrap config plus Ansible |
| Cisco FTD | Register to FMC, then set policy through the FMC API (`cisco.fmcansible`) |
| Juniper Junos | ZTP (DHCP options give the image and config) |
| Palo Alto PAN-OS | A bootstrap package (`bootstrap.xml` on USB or ISO), or Panorama |

## Checks around the pattern

- **Batfish** analyses generated configs offline before they deploy. It checks reachability, ACL behavior and routing. It catches mistakes before a device sees them, and its report is good change-control evidence.
- **Drift detection** uses Ansible check mode to show a diff on a schedule. Oxidized is an alternative for config backups and diffs.
- **Bare-metal rebuild.** A rebuilt environment's network comes up from ZTP and Ansible. It needs only the release bundle and the high-side inventory.

## Commercial options

| Product | When it makes sense |
|---|---|
| Cisco NSO | Large multi-vendor estates that need transactional config with rollback. It is expensive. |
| Juniper Apstra | Data-center fabrics built from intent. |
| Itential | An orchestration layer over Ansible or NSO. |

**Recommendation.** Start with GitLab, NetBox or Nautobot, Ansible, ZTP and Batfish. All are open source, work air-gapped and fit the release model. Revisit NSO if scale demands it.

## What the lab built

**Built.** None of it. The lab has one flat switch and host firewalls, and no step automates network devices. See [firewall policy](../06-reference/firewall-policy.md).

**Changed while building.** Nothing. The page was always adjacent scope, and the platform table in the later design has no row for network gear.

**Planned for Phase 2 or 3.** None. No phase names it.

**Not planned.** All of it. A program that needs it can start from the pattern above. Vetted device images would reach it by the same path as other raw files. See [lab versus production](../03-as-built/11-lab-vs-production.md).
