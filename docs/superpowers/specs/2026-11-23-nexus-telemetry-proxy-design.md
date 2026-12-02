# #33 Nexus telemetry proxy (home-lab-only exception): design

Issue [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33). Branch `p1-f3-telemetry-proxy`. Approach and spike approved by Joe on 2026-11-23. **This design approved by Joe on 2026-11-23.**

## Intent
Nexus Repository CE 3.98.3 on vet-store01 must upload "base telemetry" to Sonatype. If it can't for 30 days in a row, it goes read-only, around 2026-12-22 for this lab. Pinning to 3.96.x failed (spike 1), because those releases already have the read-only code.

Joe's fallback (2026-11-22): let the lab's Nexus send its telemetry to Sonatype, and nothing else. vet-store01 keeps no uplink, route or DNS.

**This is a home-lab-only exception (Joe, 2026-11-23).** Every place it is set up must say so, and must say how to back it out. Production is to run Nexus Pro under Sonatype's air-gapped terms, once they are confirmed in writing. It has no path from an enclave to the internet (the risk "Vendor phone-home in air-gapped enclaves").

## Goals
- A forward proxy on the PXE VM lets vet-store01 open TLS tunnels to Sonatype's two telemetry hosts, and nothing else.
- Nexus uses it, and uploads succeed. "Baseline Telemetry" shows a recent "Last successful upload".
- Everything is applied by Ansible, re-runs with changed=0, and is checked by a read-only playbook.
- One switch backs it all out. The back-out is tested once.

## Non-goals
- Nexus Pro, SAGE, or any production telemetry path.
- Firewall zones between enclaves (P1-F0-S4).
- Inspecting the TLS inside the tunnel. Squid sees only the `CONNECT` host and port.
- Other Sonatype calls (`rhc.sonatype.com`, `links.sonatype.com`). They stay refused; Nexus already logs errors for them and works.

## Anti-goals
These would make the work a failure even if telemetry uploaded:
- vet-store01 gains a default route, a DNS server, or an uplink NIC.
- Any other host, or any other destination, can use the proxy.
- The proxy listens on the PXE VM's uplink.
- The exception is set up somewhere that doesn't say it is lab-only and how to remove it.
- A secret appears in a log, a screenshot or the repo. (The proxy has no login, so there is none to leak.)

## What the spike found (2026-11-23)
The full record is in the implementation notes, "Nexus required telemetry", step 5.
- **Hosts:** the upload is `POST https://nxrm.telemetry.sonatype.com/production/oss/v2/ingest`. The licence check is `GET https://license.telemetry.sonatype.com/production`.
- **An upload counts only if Sonatype's reply signature verifies.** The key comes from `…/publickey`.
- **Two HTTP clients:**
  - The upload and the licence check use Nexus's own client. That follows Nexus's proxy setting (`PUT /service/rest/v1/http`, `httpsProxy`).
  - The key fetch uses Java's built-in client. That follows only Java's proxy flags (`-Dhttps.proxyHost`, `-Dhttps.proxyPort`).
  - **So Nexus needs both settings.**
- **The path works:** from the Nexus container, both hosts gave `TCP_TUNNEL/200`, and `example.com` gave `TCP_DENIED/403`. dmz-git01 was dropped by the firewall.
- **Timer:** uploads run on a timer. None was attempted in 15 hours and six restarts. The spike proxy stays up so that the first real upload can be observed (Joe is keeping the PC on for about a week).
- **Acknowledgement:** the lab Nexus is already acknowledged (`GET /v1/system/mandatory-telemetry-acknowledgement` → `true`). So acknowledgement is not why no upload has run yet.
- **Health check:** "Baseline Telemetry" is an entry in `GET /v1/status/check`, the same call `lab_health.yml` already makes. Today it reads `healthy: true`, message `Baseline Telemetry status: Active. Last successful upload: never.` It stays healthy even with no upload, so the check must read the message, not `healthy`.
- **No known trigger:** the `telemetry.upload.retry` task only retries reports that already failed. Re-posting the acknowledgement may trigger one, but that is Joe's act, not Claude's.
- **The PXE VM's firewall:** the lab NIC `eth1` is in the `internal` zone, and the uplink `eth0` is in `public`, verified live. bootc-airgap's `lab_site.yml` puts the lab NIC in `internal` and pins it in NetworkManager. It adds ports and services one by one; it never resets the zone, removes rich rules or removes packages. So a re-run leaves Squid and the rule alone. The lab IP is bootc-airgap's inventory variable `lab_pxe_ip` (10.77.0.10). The PXE VM's `ansible_host` is the changing uplink address, so it must not be used.
- **A bug already on main:** Quadlet splits `Environment=` on spaces. `nexus.container.j2` keeps only `-Xms2g` from `INSTALL4J_ADD_VM_PARAMS`. So Nexus runs with `-Xmx2703m` and `MaxDirectMemorySize=2703m` on a 6 GB VM. Joe approved fixing it here (2026-11-23).

## Approaches considered
1. **Squid from AlmaLinux AppStream on the PXE VM.** *Chosen.*
   - The PXE VM is the only lab host with an uplink.
   - Squid has exact `CONNECT` host and port rules, and it logs every refusal.
   - It is a supported OS package (6.10), updated with the PXE VM.
2. **Squid or tinyproxy in a pinned container on the PXE VM.** Rejected: more moving parts (an image to pin and copy) for no gain. tinyproxy is only in EPEL.
3. **Routing or NAT through the PXE VM, limited by firewall rules.** Rejected: vet-store01 would need a default route and DNS. That breaks an anti-goal, and it is harder to show it reaches nothing else.

## Design

### The switch
- One variable, `lab_telemetry_proxy` in `lab/inventory/group_vars/all.yml`, defaults to `true`.
- Its comment says: home-lab-only exception, issue #33, why, and the back-out steps.
- `false` makes both playbooks below remove what they added.

### `lab/playbooks/telemetry_proxy.yml` (hosts: `pxe_servers`, new)
- Header comment: the lab-only exception, why, and the back-out.
- **When `lab_telemetry_proxy` is true:**
  - Install `squid`, and template `/etc/squid/squid.conf` (validated with `squid -k parse`).
  - It listens on `{{ lab_pxe_ip }}:3128` only (10.77.0.10, from bootc-airgap's inventory).
  - Rules, in order:
    1. Deny any source but vet-store01's address (from the inventory).
    2. Deny anything but `CONNECT`.
    3. Deny any port but 443.
    4. Allow `dstdomain` `nxrm.telemetry.sonatype.com` and `license.telemetry.sonatype.com`. The list lives in a variable.
    5. Deny all.
  - No caching. Default access log at `/var/log/squid/access.log`, rotated by the RPM's logrotate.
  - Enable and start `squid`.
  - A **permanent** firewalld rich rule in the `internal` zone: source vet-store01, port 3128/tcp, accept. The uplink zone (`public`) gets nothing.
  - Remove the spike's leftover `squid.conf.dist-spike`.
- **When false:** stop and disable Squid, remove the package and the rich rule, and print what was removed. The access log is left for the record (Claude's call).
- Idempotent: a second run reports changed=0.

### Nexus (`lab/playbooks/nexus.yml`, `nexus.container.j2`)
- **Heap fix:** quote the whole assignment, `Environment="INSTALL4J_ADD_VM_PARAMS=…"`. After a restart, the JVM shows `-Xmx2g` and `MaxDirectMemorySize=1g`.
  - This is the limit P1-F3-S1 meant to set. It lowers Nexus's ceiling from about 5.4 GB (2.7 heap plus 2.7 direct) to 3 GB. vet-store01 has 6 GB (Hyper-V, checked 2026-11-23; the README table's "4 GB" is out of date). So it is safer than today. The container has no memory limit. (Claude's call.)
- **Java proxy flags:** when the switch is true, the template adds `-Dhttps.proxyHost=<PXE lab IP> -Dhttps.proxyPort=3128` to `INSTALL4J_ADD_VM_PARAMS`. That replaces the spike's drop-in, and `nexus.yml` deletes the drop-in file.
- **Nexus's proxy setting:** read `GET /v1/http`; `PUT` only if it differs.
  - True: `httpsProxy` enabled at `<PXE lab IP>:3128`, no login.
  - False: `httpsProxy` disabled.
  - `httpProxy` stays disabled either way.
- **The telemetry acknowledgement on a fresh install: by API (Joe, 2026-11-23).** `nexus.yml` reads `GET /v1/system/mandatory-telemetry-acknowledgement` and POSTs only when it is `false`. The task's comment records it as Joe's decision, like the EULA. It runs only when the switch is true.

### Checks
- **`lab/playbooks/telemetry_proxy_checks.yml`** (new, read-only). When the switch is true:
  1. Squid listens on the lab IP only, not on the uplink or `0.0.0.0`.
  2. From the Nexus container: both hosts give `CONNECT` 200.
  3. From the Nexus container: `example.com:443` gives 403, and a `TCP_DENIED` line for it appears in the access log.
  4. From vet-git01 (vetting enclave, wrong source): the proxy can't be reached. The task runs on vet-git01 and uses bash's `/dev/tcp` with a timeout, since the bootc image may lack `nc`. A timeout or refusal passes. If vet-git01 itself is down, Ansible can't reach it, and the check fails rather than passing (Claude's call).
  5. vet-store01 still has no default route and no `nameserver`.
  6. Nexus's `/v1/http` and the JVM's flags match the design.
  7. "Baseline Telemetry" shows a successful upload within the last 7 days. `never` fails, with a message saying the first upload can take a day or more.

  When the switch is false, it checks the opposite: no Squid, no rule, no proxy in Nexus.
- **`lab_health.yml`:** add the telemetry age check (item 7), so a stalled upload shows up in the daily health run. The 7-day limit leaves 23 days of the 30-day grace to fix it (Claude's call).
- **Unchanged and must still pass:** `nexus.yml` changed=0, `nexus_checks.yml`, `intake_credential.yml` changed=0, `intake_reach_checks.yml`, `acquire_runner_checks.yml`.

### Back-out (documented and tested once)
1. Set `lab_telemetry_proxy: false`.
2. Run `telemetry_proxy.yml`, then `nexus.yml`, then `telemetry_proxy_checks.yml`, which checks that everything is gone.

**When to back out:**
- The lab moves to Nexus Pro under an air-gapped exemption;
- Sonatype drops the requirement for CE;
- Nexus leaves the lab;
- or Joe decides the lab can go read-only.

The build runs the back-out once, then turns the switch back on and re-applies.

### Documentation
- **`lab/README.md`:** a section "Home-lab-only exception: Nexus telemetry proxy". It covers what, why, what it allows, how to check it, and the back-out steps.
- **`cross-enclave-architecture.md`:** the risk row "Vendor phone-home…" notes the lab exception and that production must not copy it.
- **The implementation notes, the handoff and the lab diagram:** the PXE VM gains "Squid :3128 (lab-only telemetry exception)".
- **The airgap clash:** bootc-airgap's `lab_airgap.yml -e airgap=on` also blocks telemetry. This is noted in the README section. The 30-day grace covers short spells.

### Acceptance criteria (they replace #33's AC1-AC3)
1. `telemetry_proxy.yml` sets up Squid as designed, and re-runs with changed=0.
2. `nexus.yml` sets Nexus's proxy setting, the Java flags and the heap fix, removes the spike's drop-in, and re-runs with changed=0. vet-store01 still has no uplink, default route or DNS.
3. Nexus uploads telemetry: "Baseline Telemetry" shows a successful upload, and Squid logs the tunnels. `telemetry_proxy_checks.yml` passes.
4. All of P1-F3-S1's checks still pass (unchanged AC4).
5. The docs above are updated. The back-out has been run once and re-applied (extends AC5).
6. Screenshots: "Baseline Telemetry" with a successful upload, and the Squid log with a refused destination. No secrets visible.

### Waiting for the first upload (Claude's call)
- The build doesn't wait for an upload. It builds, checks and documents everything else (AC1, AC2, AC4, AC5, and the refused-destination screenshot), then opens the PR.
- **The PR is not merged until AC3 passes,** with a real "Last successful upload" and the screenshot. That upload is the evidence the whole exception works.
- If no upload appears within 3 days of the build, Claude brings it back to Joe. Options then include re-posting the acknowledgement (Joe's act) or reading the timer.
- If an upload fails (for example `FAILED_SIGNATURE`), it is a bug in this story. Fix it, then run the retry task.

## Left to the builder
- Task order, and how to sequence the waits for Nexus restarts.
- How the checks run commands inside the Nexus container (`podman exec`, as the spike did).
- How the telemetry age is parsed from the health-check message.

## Decisions made in review (Joe, 2026-11-23)
1. **Acknowledgement on a fresh install: by API**, as above.

## Claude's calls (flagged for Joe in review)
- The build doesn't wait for an upload. The PR merges only after AC3.
- The heap goes to 2 GB plus 1 GB direct memory.
- The wrong-source check fails when vet-git01 is down.
- The telemetry age limit is 7 days.
- Squid's access log is kept on back-out.
