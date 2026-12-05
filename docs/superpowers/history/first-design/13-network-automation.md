> **Moved.** The current page is [Network automation](../../../02-design/12-network-automation.md).

# 13 — Network Automation (Adjacent Scope)

> **Status (December 2026):** Not planned, since the PoC builds no network automation and no phase names it. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#13-network-automation).

## 13.1 About Cisco ISE

**ISE isn't a provisioning tool.** It's network access control (802.1X, posture, guest) and device administration AAA (TACACS+). It's valuable in this architecture as the AAA for network devices once they're up, but it doesn't push images or configs. What you're describing (device configs defined in GitLab, device provisioned and configured automatically) is **network config-as-code plus zero-touch provisioning**.

## 13.2 Proposed pattern

```mermaid
flowchart LR
    subgraph GITLAB["GitLab"]
        TPL["Templates + roles<br/>low side - lowersensitivity"]
        VARS["Env vars / inventory<br/>high side only"]
    end
    SOT["Source of truth<br/>NetBox or Nautobot<br/>devices, interfaces, IPs, VLANs"]
    VAL["Pre-deploy validation<br/>Batfish"]
    ANS["Ansible<br/>cisco.ios, cisco.nxos, cisco.asa,<br/>junipernetworks.junos, paloaltonetworks.panos"]
    ZTP["ZTP services<br/>DHCP + TFTP/HTTP"]
    IMG[("Trusted repo<br/>vetted device images")]
    DEV["Devices"]
    FMC["Cisco FMC<br/>for FTD"]
    ISE["Cisco ISE<br/>TACACS+ / 802.1X"]

    TPL --> ANS
    VARS --> SOT
    SOT --> ANS
    ANS --> VAL
    VAL --> ANS
    IMG --> ZTP
    ZTP -- "day 0: image + bootstrap config" --> DEV
    ANS -- "day 1+: full config" --> DEV
    ANS -- "FTD policy via API" --> FMC --> DEV
    ISE -. "AAA" .-> DEV
```

| Vendor | Day-0 mechanism |
|--------|-----------------|
| Cisco IOS-XE | ZTP (DHCP option → Python script) or PnP |
| Cisco NX-OS | POAP |
| Cisco ASA | Bootstrap config + Ansible |
| Cisco FTD | Register to FMC; policy via FMC API (`cisco.fmcansible`) |
| Juniper Junos | ZTP (DHCP options → image + config) |
| Palo Alto PAN-OS | Bootstrap package (`bootstrap.xml` via USB/ISO) or Panorama |

- **Batfish** analyzes generated configs offline before deployment (reachability, ACL behavior, routing). It catches mistakes before they hit a device, and its report is good evidence for CM-3/CM-4.
- **Drift detection:** Ansible check mode (diff) on a schedule, or Oxidized for config backups and diffs.
- **Fits the bare-metal requirement:** a rebuilt environment's network comes up from ZTP + Ansible using only the CS release + high-side inventory.

## 13.3 Commercial options

| Product | When it makes sense |
|---------|---------------------|
| Cisco NSO | Large multi-vendor estates; transactional config with rollback; expensive |
| Juniper Apstra | Data-center fabric (intent-based) |
| Itential | Orchestration layer over Ansible/NSO |

**Recommendation:** start with GitLab + NetBox/Nautobot + Ansible + ZTP + Batfish. All of it is open source, works air-gapped, and fits the release model. Revisit NSO if scale demands it.
