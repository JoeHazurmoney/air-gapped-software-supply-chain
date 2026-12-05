# Lab hosts

This page lists each lab host with its zone, address, services, ports and production stand-in. Use it to find where a service runs, or to read a job log that names a host.

The whole lab runs on one Windows PC under [Hyper-V](glossary.md#hyper-v). The PC has a private switch called `bootc-lab`. Every host has an address on it in the range 10.77.0.x. The lab also has a [stand-in](glossary.md#stand-in) for each production part. See [Lab versus production](../03-as-built/11-lab-vs-production.md) for the full list.

## Hosts by zone

A zone is a group of hosts with one trust level. The switch is flat, so each host runs its own [firewalld](glossary.md#firewalld) to enforce the zones. The rules are on the [firewall policy](firewall-policy.md) page.

Target A hosts have no uplink and no default route. Thick arrows show where the transfer media, the disk `m2`, can move. It is attached to one host at a time, so nothing crosses the switch.

```mermaid
flowchart TB
  subgraph PC["One Windows PC, Hyper-V"]
    INET["Default Switch<br/>NAT, internet"]
    subgraph LAB["bootc-lab: private switch, flat"]
      subgraph MGT["Management zone"]
        PXE["bootc-lab-pxe 10.77.0.10<br/>PXE, registry, Ansible"]
      end
      subgraph DMZ["DMZ zone, 10.77.0.120 to .129"]
        ACQ["acquire01 10.77.0.120<br/>DMZ"]
        DG["dmz-git01 10.77.0.121<br/>DMZ GitLab"]
      end
      subgraph VET["Vetting zone, 10.77.0.130 to .139"]
        VG["vet-git01 10.77.0.130<br/>enclave GitLab"]
        VS["vet-store01 10.77.0.131<br/>Nexus, data disk"]
      end
      subgraph TA["Target A zone, 10.77.0.140 to .149: no uplink, no default route"]
        TI["tgta-import01 10.77.0.140<br/>import station, data disk"]
        TP1["tgta-pilot01 10.77.0.141<br/>package-mode pilot"]
        TP["tgta-pilot02 10.77.0.142<br/>bootc pilot"]
      end
    end
  end
  PXE -->|"uplink NIC"| INET
  ACQ -->|"uplink NIC"| INET
  PXE -->|"lab NIC: DHCP, PXE, Ansible over SSH"| ACQ
  PXE --> DG
  PXE --> VG
  PXE --> VS
  PXE --> TI
  PXE --> TP1
  PXE --> TP
  PS["Start-Lab.ps1, Stop-Lab.ps1<br/>run on Windows"] -.->|"Hyper-V"| PC
  VG ==>|"m2 disk: deliver, no wipe"| TI
  TI ==>|"m2 disk: return, wiped"| VG

  classDef target fill:#d9ead3,stroke:#38761d,color:#000
  class TI,TP1,TP target
```

## The hosts

| Host | Zone | Address | Role |
|---|---|---|---|
| bootc-lab-pxe | Management | 10.77.0.10 | The provisioning VM. It builds and configures every other host. |
| acquire01 | DMZ | 10.77.0.120 | The acquire host. It runs the acquire jobs. |
| dmz-git01 | DMZ | 10.77.0.121 | The DMZ GitLab. It holds the catalog's working home. |
| vet-git01 | Vetting | 10.77.0.130 | The vetting GitLab. It runs intake, vetting, promotion and release jobs. |
| vet-store01 | Vetting | 10.77.0.131 | The vetting store. It holds quarantine and the approved store. |
| tgta-import01 | Target A | 10.77.0.140 | The import station and target A's store. |
| tgta-pilot01 | Target A | 10.77.0.141 | A package-mode pilot, a plain AlmaLinux install. |
| tgta-pilot02 | Target A | 10.77.0.142 | A bootc pilot. It is exempt from the firewall rules. |

## Services and ports

| Host | Main services and ports | Stands in for |
|---|---|---|
| bootc-lab-pxe | [PXE](glossary.md#pxe) and DHCP. Registry on 5000. [Squid](glossary.md#squid) on 3128, a lab-only proxy for vendor telemetry. [Ansible](glossary.md#ansible) control node. Lab secrets as files. | A vault in each zone holds secrets in production. No enclave has a path to the internet in production. |
| acquire01 | Acquire runners, run by rootless [Podman](glossary.md#podman). The image is `bootc/server:stable`. | A real host in the DMZ. |
| dmz-git01 | [GitLab](glossary.md#gitlab) CE. HTTPS on 443. Git over SSH on 2222, because the host's own sshd keeps port 22. It accepts only management and acquire01's runner. | A licensed GitLab edition with approvers. |
| vet-git01 | GitLab CE with locked runners for intake (tag `intake`), vetting (`vet-job`), release, bundle and media write. It also writes the media `m2`. | A licensed GitLab edition with approvers. |
| vet-store01 | [Nexus Repository](glossary.md#nexus-repository) CE behind [Caddy](glossary.md#caddy). Caddy listens on 443, on 5002 for the quarantine image repository and on 5003 for the approved one. A second Caddy listens on 8443 and accepts only `PUT`, which is the gateway the DMZ uploads to. A logger records every upload. Blobs sit on the data disk. | Nexus Pro. |
| tgta-import01 | Nexus CE behind Caddy on 443. A registry on 5000, at 10.77.0.140:5000. The [import station](glossary.md#import-station) with `import-bundle` and `ocp-load`. It reads the media `m2` through a read-only mount at `/media/transfer`. | Nexus Pro. Per-target drives with a custody process. |
| tgta-pilot01 | A plain AlmaLinux install that takes updates from a bundle with dnf. | A real target host. |
| tgta-pilot02 | A bootc host that upgrades from target A's registry. | A real target host. |

Nexus itself publishes no host port. Caddy reaches it by name. The lab CA signs the certificates, and hosts are reached by address, not by name. In production the customer's own PKI and DNS do this.

## Finding the provisioning VM's uplink address

The provisioning VM has two network cards. The lab address 10.77.0.10 is fixed. The uplink address comes from DHCP on the Default Switch, so it changes. Do not copy an address from a note.

The function `Get-PxeUplinkIp` in `lab/hyperv/LabCommon.ps1` finds it. `Start-Lab.ps1` prints the address when the lab starts. The runbook [Find the provisioning VM and run Ansible](../04-runbooks/find-the-provisioning-vm-and-run-ansible.md) uses it.

## Memory and disks

| Host | Memory | Disks |
|---|---|---|
| bootc-lab-pxe | 4 GB | Not listed in the sources. |
| acquire01 | 2 GB | 200 GB |
| dmz-git01 | 6 GB | 100 GB |
| vet-git01 | 7 GB | 100 GB |
| vet-store01 | 6 GB | 60 GB, and a 200 GB data disk |
| tgta-import01 | 5 GB | 60 GB, and a 100 GB data disk |
| tgta-pilot01 | 2 GB, or 4 GB during install | 40 GB |
| tgta-pilot02 | 2 GB, or 4 GB during install | 40 GB |

## Uplinks

- bootc-lab-pxe and acquire01 have an uplink card on the Default Switch.
- vet-store01 and tgta-import01 reach the internet only through a proxy. It allows two Sonatype hosts, for product telemetry.
- Every other host has no uplink.

See [Lab and operations](../03-as-built/05-lab-and-operations.md) for how each host was built and checked.
