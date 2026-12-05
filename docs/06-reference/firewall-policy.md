# DMZ-to-vetting firewall policy

This page states the rules for the firewall between the DMZ and the vetting enclave. It is written for a firewall administrator who has not read the rest of this repo. It is also for a compliance reader who wants to see what the network allows and why.

## What this firewall protects

The DMZ is where the supply chain pulls content from outside vendors. Anything it holds can be hostile. The vetting enclave is where that content is checked before anyone trusts it.

The aim is this: an attacker in the DMZ can add untrusted content to quarantine and do nothing else. The network enforces that, so it does not depend on every application behaving.

## The rule table

The diagram shows the two flows the table allows. The vetting enclave starts no connection to the DMZ.

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    ACQ["acquire01<br/>10.77.0.120"]
    DG["dmz-git01<br/>10.77.0.121"]
  end
  subgraph VET["Vetting enclave"]
    VS["vet-store01<br/>10.77.0.131"]
  end
  ACQ -->|"8443 tcp: upload to quarantine"| VS
  ACQ -->|"443 tcp: runner to GitLab"| DG
  VS -. "no rule: refused and logged" .-> ACQ
```

Rules are read top to bottom. The first match wins.

| Source | Destination | Port | Protocol | Action | Why |
|---|---|---|---|---|---|
| 10.77.0.120 (acquire01) | 10.77.0.131 (vet-store01) | 8443 | tcp | allow | The intake gateway. It accepts uploads into quarantine and refuses reads, deletes and logins (decision P.9). |
| 10.77.0.120 (acquire01) | 10.77.0.121 (dmz-git01) | 443 | tcp | allow | The runner on acquire01 talks to the DMZ GitLab over HTTPS (decision P.12). Both hosts are in the DMZ. |
| any | any | any | any | deny and log | Everything else between zones. Nothing is open by default. |

The second row sits between two DMZ hosts. It appears here because, in the lab, each host enforces the rules itself. A real firewall that sits only on the DMZ edge would not see this flow.

## Default deny

Anything the table does not allow is refused. A refusal may be a reject or a drop. Either is correct. The lab uses a reject so that its checks fail fast and show clearly.

Rules cover traffic to a host and traffic forwarded to a container on it. The lab publishes container ports with address translation, so a packet for a service often never reaches the host itself. A rule that covers only the first path leaves the second open.

## Logging

Every refusal is logged with the source address, the destination address and the destination port. The log is the evidence that the wall is working. In the lab, each host writes it to its kernel log, and the check playbook reads it after probing.

A real firewall should send these lines to the central log. An alert should fire on a burst from one source.

## The vetting enclave never starts a connection to the DMZ

No rule allows a connection from the vetting enclave to the DMZ. The enclave has no need to reach out. The intake job pulls from inside the enclave, and the DMZ only pushes to the gateway on port 8443.

The enclave also has no route to the internet. One exception exists: vet-store01 sends product telemetry through a proxy that allows only two named hosts. That path is not part of this firewall.

## What stays open inside a zone

A host accepts every port from the other hosts in its own enclave. It also accepts every port from the management host, 10.77.0.10, so that an administrator is never locked out. The DMZ GitLab, dmz-git01, is the one exception inside a zone. It accepts only management and acquire01's runner, so a compromised DMZ host gets nothing else from it.

These rules sit inside a zone, not between zones. A firewall appliance would not see them.

## How the lab enforces it

The lab has one flat switch and no firewall appliance. Each host runs its own firewalld instead, as plan decision P.11 sets out. The rules come from one data block, `lab_enclaves` and `lab_fw_exceptions` in `lab/inventory/group_vars/all.yml`. The playbook `lab/playbooks/enclave_firewall.yml` turns them into zones and forward policies.

A unit test compares the rule table above with the data, so the two cannot drift apart. The playbook `lab/playbooks/enclave_checks.yml` probes from every zone and proves each row.

To add a flow, add one row to the data and one row to this table in the same change.

## Published container ports

Lab services run in containers, and the container engine publishes their ports with address translation. A packet for such a port is forwarded to a container. It is not delivered to the host.

The lab's host firewall, firewalld, accepts every translated packet before it applies its own forward rules. So the zone rules alone leave every published port open. The lab found this in its first live run.

Each host therefore loads a second rule table, `sc_enclave`, ahead of firewalld's. It looks only at translated packets that arrive on the lab network card. It accepts management, the host's own enclave, and the named rows above. It matches the port the sender used, before translation. It refuses and logs the rest, with the prefix `sc-enclave-dnat-reject`.

A real appliance must also cover published ports, as the list below says. They are forwarded traffic and need the same allow list.

## What a real appliance must do the same

- Allow only the rows above between the DMZ and the vetting enclave, and refuse and log the rest.
- Apply the rules to forwarded traffic as well as traffic to a host.
- Refuse every connection from the vetting enclave to the DMZ, unless a new row is added and reviewed.
- Keep the management path open and separate, so a bad rule cannot lock out the administrators.
- Log each refusal with the source, destination and port, and keep the log.

## What the lab's walls trust

The lab's rules match on the sender's address. On one flat switch, nothing proves the address is true. A root user on acquire01 could claim another host's address and pass a rule meant for that host.

The rule for forwarded traffic has a second gap. After address translation, the packet's destination is a container, and the rule matches only the sender and the port. It does not pin the destination.

A real deployment must not rely on addresses alone. Separate the zones by interface or VLAN, so the wire says where traffic came from. Then pin the destination host and port in each rule.

## The known limit

The lab's provisioning server is a path around this firewall. acquire01 holds the lab registry's push login. That is the same login used to publish the images that every lab host boots. The provisioning server also hands out install files that carry the login.

So an attacker with full control of acquire01 could push a changed host image. The lab hosts would then apply it. This is setup plumbing for the lab. It is not part of the chain's own design, which has a separate registry in each enclave.

The fix is a pull-only login for the DMZ and a closed install web root. It is its own piece of work, tracked in [issue 109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109).
