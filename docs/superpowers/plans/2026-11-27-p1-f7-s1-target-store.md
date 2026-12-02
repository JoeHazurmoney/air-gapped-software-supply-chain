# P1-F7-S1 Target Local Store Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Target A's Nexus CE runs on tgta-import01 with two repositories, `docker-hosted` and `raw-hosted`. Only the `import` account writes; pilots read. vet-store01 is unchanged.

**Architecture:**
- A parent inventory group `nexus_hosts` holds `nexus_servers` (vet-store01, as today) and a new `target_stores` (tgta-import01). `nexus.yml` runs on the parent.
- Shared values move to `group_vars/nexus_hosts.yml`. Vetting-only steps (caddy-intake) and settings (anonymous off, the refuse list) become switches.
- Caddy on target A gets an allow list and an empty alias include for P1-F7-S2.

**Tech Stack:** Nexus CE 3.98.3 and Caddy from `bootstrap_images`, Podman Quadlets, firewalld, Ansible through `lab/run-tools.sh` on the PXE VM, Nexus REST API.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f7-s1-target-store-design.md`. Read it first. It is the authority where this plan is silent.

## Global Constraints

- **vet-store01 must not change.** After every task that touches `nexus.yml`, its templates or its vars, run `nexus.yml --check --diff --limit vet-store01`. Expected: no change. If anything shows, stop and fix before going on.
- **No vetting-side change from :17 to :30 (intake) or :47 to :58 (vetting),** and nothing at all from 01:40 to 02:20 UTC.
- **Call 1 (telemetry) must be answered before Task 5.** The default in this plan is the spec's recommendation, A.
- **Passwords and keys** are generated on the PXE VM in `lab_secrets_dir` with a `tgta-` prefix. After they are made, remind Joe once to back up the lab secrets.
- **Pinned values:** heap `-Xms2g -Xmx2g -XX:MaxDirectMemorySize=1g`; registry Caddy port 5000, Nexus connector 8082; at-rest floor 800 MB available.
- **Ansible** runs from a fresh lab copy on the PXE VM, `~/<n>-target-store-lab` (`lab/README.md` step 2).
- **Commits:** Conventional Commits ending in `(#TBD)`, a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, about an 8th-grade reading level, sentences of 30 words or fewer.

## Plan's calls (tell Joe at the end)

1. **The check playbook is new** (`target_store_checks.yml`), not a branch of `nexus_checks.yml`. That file is 824 lines and about intake.
2. **The write test uses a throwaway path** (`/smoke/<timestamp>.txt`) and image (`smoke/hello`, the PXE registry's smallest bootstrap image), deleted at the end with the admin account.
3. **No unit tests and no test runner.** The story is Ansible and Nexus settings only; the checks playbook is the test.

## Review Focus

1. **The vars split.** A variable moved to `nexus_hosts.yml` but still overridden in `nexus_servers.yml` with another value. `--check --diff` on vet-store01 catches it. Task 2.
2. **caddy-intake on target A.** It must not exist, and port 8443 must not be open there. Task 3; checked in Task 4.
3. **Anonymous access.** It must be on only on target A, with only `tgt-read`. Task 3; checked in Task 4.
4. **The telemetry proxy's client list.** It changes only when `target_store_telemetry` is on. `telemetry_proxy.yml --check` shows the one added address. Task 5.

---

## File Structure

- `lab/inventory/hosts.yml`: groups `target_stores` and `nexus_hosts`.
- `lab/inventory/group_vars/nexus_hosts.yml` (new), `nexus_servers.yml` (trimmed), `target_stores.yml` (new), `all.yml` (`telemetry_proxy_clients`, `target_store_telemetry`).
- `lab/playbooks/nexus.yml`: `hosts: nexus_hosts`; switches `nexus_intake_gateway` and `nexus_anonymous`.
- `lab/playbooks/templates/Caddyfile-nexus.j2`: `nexus_allowed_sources` and the alias import.
- `lab/playbooks/target_store_checks.yml` (new).
- `lab/playbooks/lab_health.yml`: its Nexus play also covers `target_stores`, if Task 1 finds it generic.
- Docs: `lab/README.md`, a new as-built page section for target A, `cross-enclave-architecture.md` ("Local store per enclave", the bootstrap), the handoff's host list.

---

### Task 1: The gate. Merge main, confirm what this builds on, re-check every interface

- [ ] **Step 1:** `git fetch && git merge origin/main`. Confirm P1-F0-S2 is live (it is built) and see whether P1-F0-S3 (tgta-pilot01) has merged.
- [ ] **Step 2: Re-read** `nexus.yml`, `group_vars/nexus_servers.yml`, `group_vars/all.yml` lines for `telemetry_proxy_*`, and every play with `hosts: nexus_servers`. List every vetting-only task and variable. Compare with the spec's section 1.
- [ ] **Step 3: Measure, read-only.** On tgta-import01: `free -m`, `df -h /var/lib/blobstore /var/lib/containers`. Record them.
- [ ] **Step 4:** If a play or variable doesn't fit the spec's split, stop and report.

### Task 2: Split the vars and add the groups, with vet-store01 unchanged

**Files:** `lab/inventory/hosts.yml`, `lab/inventory/group_vars/nexus_hosts.yml` (new), `lab/inventory/group_vars/nexus_servers.yml`, `lab/inventory/group_vars/target_stores.yml` (new, minimal for now)

**Interfaces:**
- `hosts.yml`: `target_stores: {hosts: {tgta-import01: {}}}` and `nexus_hosts: {children: {nexus_servers: {}, target_stores: {}}}`, beside the other function groups.
- `nexus_hosts.yml`: `nexus_url`, `nexus_api`, `nexus_image`, `caddy_image`, `nexus_data_dir`, `nexus_network`, `nexus_secrets_dir`, `nexus_secrets_mount`, `nexus_secrets_key_id`, and the `lookup` expressions for `nexus_admin_password` and `nexus_secrets_key` (reading `nexus_admin_password_file` and `nexus_secrets_key_file`).
- `nexus_servers.yml`: everything else, plus `nexus_admin_password_file`, `nexus_secrets_key_file` (same paths as today), `nexus_intake_gateway: true`, `nexus_anonymous: {enabled: false, roles: []}`.

- [ ] **Step 1: Failing check.** `lab/run-tools.sh ansible-inventory --graph nexus_hosts`. Expected now: error, no such group.
- [ ] **Step 2: Implement** the groups and the split.
- [ ] **Step 3: Check.** The graph shows both stores. `ansible -m debug -a var=nexus_admin_password_file vet-store01` prints today's path. `nexus.yml --check --diff --limit vet-store01`. Expected: no change.
- [ ] **Step 4: Commit** `refactor(lab): share the Nexus settings between the vetting and target stores (#TBD)`.

### Task 3: `nexus.yml` serves both stores

**Files:** `lab/playbooks/nexus.yml`, `lab/playbooks/templates/Caddyfile-nexus.j2`, `lab/inventory/group_vars/target_stores.yml`

**Interfaces:**
- `nexus.yml`: `hosts: nexus_hosts`. The caddy-intake block, its port and its summary line run `when: nexus_intake_gateway | default(false) | bool`. The anonymous task sets `enabled: nexus_anonymous.enabled` and `roles: nexus_anonymous.roles`.
- `Caddyfile-nexus.j2`: if `nexus_allowed_sources` is defined, each site starts with `@other not remote_ip {{ nexus_allowed_sources | join(' ') }}` and `respond @other "Forbidden" 403`. The 443 site ends with `import /etc/caddy/alias.caddy` when `nexus_alias_include | default(false)`. The `@dmz` lines stay only when `nexus_refused_sources` is defined.
- `target_stores.yml`:
  - `nexus_admin_password_file: "{{ lab_secrets_dir }}/tgta-nexus-admin-password"`, `nexus_secrets_key_file: "{{ lab_secrets_dir }}/tgta-nexus-secrets-key"`;
  - `nexus_docker_ports: {docker-hosted: {nexus: 8082, caddy: 5000}}`;
  - `nexus_repositories`: the spec's two rows;
  - `nexus_roles`: `tgt-import` and `tgt-read` with the spec's privileges;
  - `nexus_users: [{id: import, role: tgt-import, password_file: "{{ lab_secrets_dir }}/tgta-nexus-import-password"}]`;
  - `nexus_anonymous: {enabled: true, roles: [tgt-read]}` (Call 2 A);
  - `nexus_intake_gateway: false`, `nexus_alias_include: true`;
  - `nexus_allowed_sources: "{{ (groups['target_a'] + groups['pxe_servers']) | map('extract', hostvars, 'ansible_host') | list }}"`.
- The alias file: `/etc/caddy-nexus/alias.caddy`, mode 0644, created only if missing, holding `# Written by import-bundle (P1-F7-S2). Empty until the first import.` The Quadlet mounts it read-only at `/etc/caddy/alias.caddy`.

- [ ] **Step 1: Failing check.** `nexus.yml --check --limit tgta-import01`. Expected now: it fails on missing variables or tries caddy-intake.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Check.** `nexus.yml --check --diff --limit vet-store01`: no change. `--check --limit tgta-import01`: no caddy-intake task runs, and the Caddyfile diff shows the allow list and the import line.
- [ ] **Step 4: Commit** `feat(lab): run Nexus on target A's import station (#TBD)`.

### Task 4: `target_store_checks.yml`

**Files:** `lab/playbooks/target_store_checks.yml` (new)

**Interfaces:** tags `setup`, `access`, `reach`, `telemetry`, `memory`. Each check prints PASS or FAIL with a reason; the play fails at the end if any failed.
- `setup`: the two Quadlets active; images at the pinned digests; exactly two repositories with the spec's settings; no yum repository; roles and the `import` user as listed; anonymous on with only `tgt-read`; no caddy-intake unit; port 8443 closed.
- `access`: `import` PUTs `/smoke/<ts>.txt` (201) and pushes `smoke/hello` (copied with skopeo from the PXE registry, by digest); anonymous GET of the file (200); anonymous PUT (401); a temporary `tgt-read` user PUT (403), deleted after; the test file and image deleted with admin.
- `reach`: from tgta-pilot02, anonymous GET and `skopeo inspect` work; from vet-git01, 443 and 5000 return 403.
- `telemetry`: per `target_store_telemetry`, the JVM flags and Nexus's proxy settings are on or off, as `telemetry_proxy_checks.yml` checks them on vet-store01.
- `memory`: `MemAvailable` on tgta-import01 is at least 800 MB with Nexus idle; it prints the number.

- [ ] **Step 1:** Write the playbook. Run `--syntax-check`. Expected: OK.
- [ ] **Step 2: Commit** `test(lab): checks for target A's store (#TBD)`.

### Task 5: The telemetry switch

**Files:** `lab/inventory/group_vars/all.yml`, `lab/inventory/group_vars/target_stores.yml`

**Interfaces:**
- `all.yml`: `target_store_telemetry: true` (Call 1 A), with the #33 comment. `telemetry_proxy_clients: "{{ (groups['nexus_servers'] + (groups['target_stores'] if target_store_telemetry | bool else [])) | map('extract', hostvars, 'ansible_host') | list }}"`.
- `target_stores.yml`: `lab_telemetry_proxy: "{{ target_store_telemetry }}"`.

- [ ] **Step 1: Check before.** `telemetry_proxy.yml --check --diff`. Expected: no change.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Check after.** `telemetry_proxy.yml --check --diff` adds only `10.77.0.140` (A) or shows no change (B). `nexus.yml --check --diff --limit vet-store01`: no change.
- [ ] **Step 4: Commit** `feat(lab): telemetry for target A's Nexus through the lab proxy (#33) (#TBD)`.

### Task 6: LIVE, GATED. Deploy and prove

**Gates:** Joe's go-ahead and answers to Calls 1 and 2. Not 01:40 to 02:20 UTC. The vet-store01 check runs outside :17 to :30 and :47 to :58.

- [ ] **Step 1:** Refresh the lab copy. `nexus.yml --check --diff --limit vet-store01`: no change. Then `nexus_checks.yml --limit vet-store01`: PASS.
- [ ] **Step 2:** If Call 1 is A: `telemetry_proxy.yml`, then `telemetry_proxy_checks.yml`. PASS.
- [ ] **Step 3:** `nexus.yml --limit tgta-import01`. Then run it again. Expected: `changed=0`. Back up the lab secrets (new `tgta-` files).
- [ ] **Step 4:** `target_store_checks.yml`. Expected: PASS. Record the memory number.
- [ ] **Step 5: Screenshots,** one to three (spec, Live proof), with no passwords. Vault `screenshots/P1-F7-S1/`.

### Task 7: Docs

- [ ] **Step 1:** Write the target store in `lab/README.md`, the as-built page for target A (new section, linked from the index), and `cross-enclave-architecture.md` ("Local store per enclave", the bootstrap note, the telemetry exception). Add tgta-import01's Nexus to the handoff's host list.
- [ ] **Step 2:** `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 3: Commit** `docs: target A's local store (#TBD)`.

### Task 8: Finish

- [ ] **Step 1:** A P1-F7-S1 section in the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): memory, the calls, and what P1-F7-S2 relies on.
- [ ] **Step 2:** `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 3: PR:** `gh pr create --base main --title "feat(lab): target A's local Nexus store" --body-file <file>`. The body has `Closes #TBD` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 4:** After Joe merges, sync again.

## Self-review

- **Spec coverage:** AC1 Tasks 3, 6 and 7; AC2 Tasks 3 and 4; AC3 and AC4 Task 4; AC5 Tasks 3 and 4; AC6 Tasks 2, 3 and 6; AC7 Task 5; AC8 Tasks 4 and 6; AC9 Tasks 6 and 8.
- **Names** match the spec: `nexus_hosts`, `target_stores`, `docker-hosted`, `raw-hosted`, `tgt-import`, `tgt-read`, `import`, `nexus_allowed_sources`, `nexus_intake_gateway`, `nexus_anonymous`, `target_store_telemetry`, `/etc/caddy-nexus/alias.caddy`.
- **Known difference from the brief:** no unit-test runner, because the story has no Python. The checks playbook is the test, and each task's failing check comes before its change.
