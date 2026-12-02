# #33 Nexus telemetry proxy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A home-lab-only exception that lets Nexus CE on vet-store01 upload its required telemetry to Sonatype through a Squid proxy on the PXE VM, and nothing else, with one switch to back it out.

**Architecture:** Squid (AlmaLinux AppStream RPM) on bootc-lab-pxe listens on the lab IP only and allows only `CONNECT` to two Sonatype hosts on 443, only from vet-store01. Nexus reaches it through its own proxy setting (`/v1/http`) and through Java proxy flags. vet-store01 keeps no route or DNS. One variable, `lab_telemetry_proxy`, turns all of it on or off.

**Tech Stack:** Ansible (in the bootc-airgap tools container via `lab/run-tools.sh`), firewalld, Squid 6.10, podman Quadlet, Nexus Repository CE 3.98.3 REST API.

**Spec:** `docs/superpowers/specs/2026-11-23-nexus-telemetry-proxy-design.md` (approved by Joe 2026-11-23). Read it before starting a task. The spike record is in the vault: `C:\Users\user\OneDrive\Documents\obsidian\architecture-software-supply-chain\implementation-notes.md`, section "Nexus required telemetry", step 5.

## Global Constraints

- **Worktree:** `c:\Users\user\Documents\claude-code\asc-33-telemetry-proxy`, branch `p1-f3-telemetry-proxy`. Never touch the main checkout; another session works there. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write commit messages to a file and use `git commit -F`.
- **Lab-only marking:** every file this plan creates or changes for the exception says, in a comment, "home-lab-only exception (#33)", why, and how to back it out (set `lab_telemetry_proxy: false`, run `telemetry_proxy.yml` then `nexus.yml`).
- **Names (shared by all tasks), in `lab/inventory/group_vars/all.yml`:**
  - `lab_telemetry_proxy: true` — the switch. Always read as `lab_telemetry_proxy | bool`.
  - `telemetry_proxy_port: 3128`
  - `telemetry_proxy_hosts: [nxrm.telemetry.sonatype.com, license.telemetry.sonatype.com]`
  - `telemetry_proxy_clients:` vet-store01's lab address, from the inventory: `"{{ groups['nexus_servers'] | map('extract', hostvars, 'ansible_host') | list }}"`
  - `telemetry_proxy_url: "http://{{ lab_pxe_ip }}:{{ telemetry_proxy_port }}"`
  - `lab_pxe_ip` (10.77.0.10) comes from bootc-airgap's inventory. Never use the PXE VM's `ansible_host`; that's its changing uplink address.
- **Idempotent:** every playbook's second run reports `changed=0`.
- **Read-only checks:** `*_checks.yml` and `lab_health.yml` change nothing. The one exception: `telemetry_proxy_checks.yml` may send test requests through the proxy.
- **Don't do these:**
  - re-post the telemetry acknowledgement by hand;
  - decompile Nexus;
  - add a route, DNS or uplink to vet-store01;
  - open 3128 in the `public` zone.
  - (Auto mode blocked the first two, and they are Joe's calls.)
- **Lab access** (Git Bash on Windows):
  ```bash
  B=../architecture-bootc-airgap; S=$B/lab/.lab-secrets
  IP=$(powershell -ExecutionPolicy Bypass -File $B/lab/hyperv/Get-BootcLabPxeIp.ps1)
  SSH="C:/Windows/System32/OpenSSH/ssh.exe -o BatchMode=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$(cygpath -w $S/known_hosts_windows) -i $(cygpath -w $S/id_ed25519) labadmin@$IP"
  # Copy this worktree's lab/ to the VM right before every run (it replaces ~/supply-chain/lab and catalog):
  bash lab/fetch-roles.sh && tar czf - --exclude=__pycache__ lab catalog | $SSH 'mkdir -p ~/supply-chain && rm -rf ~/supply-chain/lab ~/supply-chain/catalog && tar xzf - -C ~/supply-chain && chmod +x ~/supply-chain/lab/*.sh'
  $SSH 'cd ~/supply-chain && lab/run-tools.sh ansible-playbook lab/playbooks/<x>.yml' < /dev/null
  ```
  `run-tools.sh` reads stdin, so give it `< /dev/null` inside scripts. In `ansible -a '…'`, Jinja reads `{{ }}`, so avoid podman `--format` templates there.
- **The spike state now on the lab** (the tasks replace it):
  - PXE VM: Squid with a hand-written `/etc/squid/squid.conf`, a backup `squid.conf.dist-spike`, and a runtime-only firewalld rich rule (10.77.0.131 → 3128/tcp).
  - Nexus: `/v1/http` `httpsProxy` = 10.77.0.10:3128.
  - vet-store01: the drop-in `/etc/containers/systemd/nexus.container.d/spike-33-proxy.conf` (`JAVA_TOOL_OPTIONS`).

## Review Focus

1. **The PXE VM restarts.** Expected: Squid starts once the lab IP exists, and the firewall rule is still there. Task 2 adds a `network-online` drop-in, uses a permanent rule, and proves it with `firewall-cmd --reload` plus the checks.
2. **The switch passed as a string** (`-e lab_telemetry_proxy=false` arrives as `"false"`). Expected: treated as off. Every `when:` uses `| bool`. Task 4's back-out passes it this way on purpose.
3. **The first real upload's date format is unknown.** Expected: a format the check can't parse fails loudly, with the raw message, and doesn't pass silently. Task 1's shared age task does this.
4. **`nexus.yml` changes the Quadlet while Nexus is serving.** Expected: Nexus restarts, and the API steps wait for `/status/writable`, as today. Task 3 re-runs `nexus.yml` (changed=0) and all P1-F3-S1 checks.
5. **The spike's drop-in left behind.** If it stays next to the new flags, the JVM gets the proxy twice. Expected: `nexus.yml` deletes it, and the checks fail if it exists. (Task 1 check, Task 3 removal.)

---

### Task 1: The checks (written first; they fail against the spike state)

**Files:**
- Create: `lab/playbooks/telemetry_proxy_checks.yml`
- Create: `lab/playbooks/tasks/telemetry_age.yml`
- Modify: `lab/inventory/group_vars/all.yml` (add the shared names above, with the lab-only comment)

**Interfaces:**
- Produces: `tasks/telemetry_age.yml`.
  - Input: `__telemetry_msg` (string), the `message` of the "Baseline Telemetry" entry from `GET {{ nexus_api }}/status/check` (admin auth).
  - Output: fact `__telemetry_problem`, an empty string when the last upload is 7 days old or newer, else a sentence that says why. It never fails the play itself. Callers decide.
  - Cases: `never` → "no successful upload yet (the first can take up to a day)". Unparseable → "cannot read the upload date: <raw message>". Older than 7 days → "last upload <date>, older than 7 days".
- Produces: the shared names in `all.yml` (Global Constraints).

- [ ] **Step 1: Write `telemetry_proxy_checks.yml`.** Header: what it proves, the lab-only note, and how to run it. Plays, with the switch on:
  1. **pxe_servers:**
     - `ss -ltn` shows `{{ lab_pxe_ip }}:{{ telemetry_proxy_port }}` and no `0.0.0.0:3128` or `*:3128`.
     - `firewall-cmd --permanent --zone=internal --query-rich-rule='rule family="ipv4" source address="<client>/32" port port="3128" protocol="tcp" accept'` succeeds for each client.
     - `firewall-cmd --zone=public --list-all` doesn't mention 3128.
     - `/etc/squid/squid.conf.dist-spike` is absent.
  2. **nexus_servers (become):** from `podman exec nexus curl -sS -o /dev/null -m 15 -x {{ telemetry_proxy_url }} -w '%{http_connect}'`:
     - each `telemetry_proxy_hosts` URL gives `200`;
     - `https://example.com/` gives `403`.

     Also:
     - `ip route` has no `default`;
     - `/etc/resolv.conf` has no `nameserver` line;
     - the spike drop-in is absent;
     - the running java command line (`ps -o args= -C java`) contains `-Xmx2g`, `-XX:MaxDirectMemorySize=1g`, `-Dhttps.proxyHost={{ lab_pxe_ip }}` and `-Dhttps.proxyPort={{ telemetry_proxy_port }}`.
  3. **pxe_servers:** `/var/log/squid/access.log` has a `TCP_DENIED/403` line for `example.com:443` from a client address. Read it with `become`.
  4. **vet_git (vet-git01):** `timeout 5 bash -c '</dev/tcp/{{ lab_pxe_ip }}/{{ telemetry_proxy_port }}'` fails. That's a pass. If the host is unreachable, the play fails; don't use `ignore_unreachable`.
  5. **nexus_servers, delegate_to localhost:**
     - `GET /v1/http`: `httpsProxy.enabled` true, host `lab_pxe_ip`, port `telemetry_proxy_port`, and `httpProxy.enabled` false;
     - `GET /v1/system/mandatory-telemetry-acknowledgement` gives `true`;
     - `GET /v1/status/check` → include `tasks/telemetry_age.yml`, and assert `__telemetry_problem == ''`.

  With the switch off, the same plays assert the opposite:
  - no `squid` package, no listener and no rich rule;
  - `httpsProxy.enabled` is false;
  - no `-Dhttps.proxyHost` on the java command line;
  - the CONNECT tests are skipped, and the age check is skipped.

  Find the vet-git01 group name in `lab/inventory/hosts.yml`.
- [ ] **Step 2: Write `tasks/telemetry_age.yml`.**
  - Extract with `regex_search('Last successful upload: (.+?)\\.?$')`.
  - Try `to_datetime` with ISO 8601 forms (with and without `T`, fractional seconds, zone).
  - Compare with `now(utc=true)`.
- [ ] **Step 3: Copy to the lab and run `telemetry_proxy_checks.yml`.** Expected: **FAIL**, against the spike state. These should be among the failures:
  - the permanent rich rule (it's runtime-only);
  - `squid.conf.dist-spike` present;
  - the drop-in present;
  - `-Xmx2g` missing;
  - `-Dhttps.proxyHost` missing (the flag is in `JAVA_TOOL_OPTIONS`);
  - the age check ("never").

  These should pass: both CONNECT 200s, `example.com` 403, vet-git01 can't connect, no route or DNS, and `/v1/http`. Record the output for the review.
- [ ] **Step 4: Commit:** `test(lab): telemetry proxy checks (#33)`.

### Task 2: Squid on the PXE VM

**Files:**
- Create: `lab/playbooks/telemetry_proxy.yml` (hosts `pxe_servers`, become)
- Create: `lab/playbooks/templates/squid-telemetry.conf.j2`

**Interfaces:**
- Consumes: the names in `all.yml` (Task 1).
- Produces: Squid on `{{ lab_pxe_ip }}:{{ telemetry_proxy_port }}`, its log at `/var/log/squid/access.log`, and the permanent rich rule in `internal`.

- [ ] **Step 1: Template `squid-telemetry.conf.j2`.**
  - `http_port {{ lab_pxe_ip }}:{{ telemetry_proxy_port }}`.
  - ACLs and `http_access` in this order:
    1. deny `!clients`;
    2. deny `!CONNECT`;
    3. deny `!SSL_ports` (443 only);
    4. allow `CONNECT telemetry` (`dstdomain` from `telemetry_proxy_hosts`);
    5. deny all.
  - `cache deny all`; `access_log daemon:/var/log/squid/access.log squid`.
  - Don't redefine the built-in `squid` logformat.
  - Header: the lab-only note.
- [ ] **Step 2: Write `telemetry_proxy.yml`.** When the switch is on:
  1. `dnf` installs `squid`.
  2. Template to `/etc/squid/squid.conf` with `validate: squid -k parse -f %s`; notify restart.
  3. A drop-in `/etc/systemd/system/squid.service.d/lab-telemetry.conf` with `Wants=network-online.target`, `After=network-online.target`, `Restart=on-failure`; daemon-reload, and notify restart.
  4. Remove `/etc/squid/squid.conf.dist-spike`.
  5. Enable and start `squid`.
  6. `ansible.posix.firewalld` `rich_rule` per client in zone `internal`, `permanent: true`, `immediate: true`.

  When off:
  - stop and disable Squid;
  - remove the rich rules, the drop-in and the package (`dnf state: absent`);
  - leave `/var/log/squid/`;
  - print what was removed.

  `--check` must not break. Header: the lab-only note, how to run it, and the back-out.
- [ ] **Step 3: Copy, run, run again.** Expected: the first run changes things, and the second gives `changed=0`.
- [ ] **Step 4: `sudo firewall-cmd --reload` on the PXE VM**, then run `telemetry_proxy_checks.yml`. Expected: play 1, play 3 and both CONNECT 200s pass. The Nexus items still fail, and Task 3 fixes them.
- [ ] **Step 5: Commit:** `feat(lab): telemetry-only Squid on the PXE VM, home-lab-only exception (#33)`.

### Task 3: Nexus uses the proxy, and the heap fix

**Files:**
- Modify: `lab/playbooks/templates/nexus.container.j2` (the `Environment=` line)
- Modify: `lab/playbooks/nexus.yml` (host section: delete the spike drop-in; API section: `/v1/http` and the acknowledgement)
- Modify: `lab/inventory/group_vars/nexus_servers.yml` only if a Nexus-only name is needed (e.g. the JVM flag string)

**Interfaces:**
- Consumes: `lab_telemetry_proxy`, `telemetry_proxy_port`, `lab_pxe_ip` (Task 1).
- Produces: the java command line and `/v1/http` state that Task 1's play 2 and play 5 assert.

- [ ] **Step 1: The template.** One quoted assignment: `Environment="INSTALL4J_ADD_VM_PARAMS=-Xms2g -Xmx2g -XX:MaxDirectMemorySize=1g -Djava.util.prefs.userRoot=/nexus-data/javaprefs{% if lab_telemetry_proxy | bool %} -Dhttps.proxyHost={{ lab_pxe_ip }} -Dhttps.proxyPort={{ telemetry_proxy_port }}{% endif %}"`. Add a comment: Quadlet splits unquoted values on spaces (the P1-F3-S1 bug), and the proxy flags are the home-lab-only exception (#33) for Java's built-in client (the telemetry key fetch).
- [ ] **Step 2: `nexus.yml` host section.** Remove `/etc/containers/systemd/nexus.container.d/spike-33-proxy.conf`, and the directory if it's empty. Notify `Reload systemd` and `Restart Nexus`.
- [ ] **Step 3: `nexus.yml` API section, after "Turn anonymous access off".**
  - `GET /v1/http`, and `PUT` only when it differs from the wanted body. Wanted, switch on:
    - `httpsProxy {enabled: true, host: lab_pxe_ip, port: telemetry_proxy_port, authInfo disabled}`;
    - `httpProxy` disabled; `nonProxyHosts []`; `timeout 20`; `retries 2`.

    Switch off: the same, with `httpsProxy` disabled and its host empty. Compare only `enabled`, `host` and `port` (as an int) of both proxies.
  - When the switch is on: `GET /v1/system/mandatory-telemetry-acknowledgement`, then `POST {"acknowledgement": true}` only when it's `false`. Comment: "Accepted by Joe's decision (2026-11-23), like the EULA: Sonatype's mandatory-telemetry notice, home-lab-only (#33)." Find the expected status code from `/service/rest/swagger.json`. Don't send it by hand.
  - Add the proxy to the Summary.
- [ ] **Step 4: Copy and run `nexus.yml`, then run it again.** Expected: the first run restarts Nexus, and the second gives `changed=0`.
- [ ] **Step 5: Run `telemetry_proxy_checks.yml`.** Expected: everything passes except the age check, while no upload has happened yet. Record the output.
- [ ] **Step 6: Regression.** Run `nexus_checks.yml`, `intake_credential.yml` (changed=0), `intake_reach_checks.yml` and `acquire_runner_checks.yml`. Expected: all pass.
- [ ] **Step 7: Commit:** `fix(lab): Nexus uses the telemetry proxy; quote its JVM options (#33)`.

### Task 4: Health check, back-out test, and docs

**Files:**
- Modify: `lab/playbooks/lab_health.yml` (the "Nexus is up" play, after the status/check task near line 249)
- Modify: `lab/README.md` (new section after "### 11. Nexus and the intake"; the PXE VM box in the diagram; the vet-store01 RAM in the table: 6 GB)
- Modify: `cross-enclave-architecture.md` (the risk row "Vendor phone-home in air-gapped enclaves")

**Interfaces:**
- Consumes: `tasks/telemetry_age.yml` (Task 1), both playbooks (Tasks 2 and 3).

- [ ] **Step 1: `lab_health.yml`.** When the switch is on, pass the "Baseline Telemetry" message to `tasks/telemetry_age.yml`. A non-empty `__telemetry_problem` is appended to `__problems`, like the other Nexus problems; it doesn't fail mid-play. Update the header comment.
- [ ] **Step 2: Run `lab_health.yml`.** Expected: green except the telemetry line, as long as no upload has happened yet. The line should read "no successful upload yet…".
- [ ] **Step 3: Back-out test.**
  1. Run with `-e lab_telemetry_proxy=false` (a string, on purpose): `telemetry_proxy.yml`, then `nexus.yml`, then `telemetry_proxy_checks.yml`. Expected: all pass in the "off" form.
  2. Run `lab_health.yml -e lab_telemetry_proxy=false`. Expected: no telemetry line.
  3. Re-apply without `-e`: `telemetry_proxy.yml`, then `nexus.yml`, then `telemetry_proxy_checks.yml`. Expected: as at the end of Task 3.
  4. Record all outputs.
- [ ] **Step 4: README section "Home-lab-only exception: Nexus telemetry proxy".**
  - What: Squid on the PXE VM, the two hosts, vet-store01 only.
  - Why: Nexus 3.97+ goes read-only after 30 days without telemetry.
  - That production must not copy it.
  - Commands to apply and check it.
  - **"How to back it out"**, as numbered steps, with when to back out (the spec's list).
  - The `lab_airgap.yml -e airgap=on` clash.
  - Short sentences, 8th-grade level, 30 words or fewer each.
- [ ] **Step 5: `cross-enclave-architecture.md`.** In the risk row, one or two sentences: the home lab runs a telemetry-only proxy as a recorded exception (#33), and production must not copy it.
- [ ] **Step 6: Run `ansible-playbook --syntax-check`** on every changed playbook (in the tools container).
- [ ] **Step 7: Commit:** `docs(lab): the telemetry proxy exception and how to back it out; health check (#33)`.

---

## After the tasks (main session)
- Final whole-branch review (opus).
- Open the PR (`Closes #33`, title `feat(lab): telemetry-only proxy for Nexus, a home-lab-only exception (#33)`). Rewrite #33's AC1-AC3 on the issue to match the spec.
- Take the refused-destination screenshot.
- **Don't merge until AC3:** a real "Last successful upload" (the checks and `lab_health.yml` turn green), and the "Baseline Telemetry" screenshot. If no upload appears within 3 days, go back to Joe.
- Vault: implementation notes, the handoff, and `log.md`.
