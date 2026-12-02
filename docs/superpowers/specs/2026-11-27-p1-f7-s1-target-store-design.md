# P1-F7-S1: target local store (design)

- **Story:** P1-F7-S1, target local store. Vault: [P1-F7 Target import and serve](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F7%20Target%20import%20and%20serve.md), section P1-F7-S1.
- **Issue:** #107, https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/107
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers"
- **Builds on:** P1-F0-S2 (tgta-import01 and its 100 GB data disk; `docs/superpowers/specs/2026-11-26-p1-f0-s2-target-a-hosts-design.md`), P1-F3-S1 (Nexus CE 3.98.3 on vet-store01; `lab/playbooks/nexus.yml`), #33 (the telemetry proxy) and #52 (the secrets key).

## Goal and why

Run target A's own Nexus on tgta-import01. Only the import station's `import` account can write to it. Pilots read from it. The story's words: "nothing inside the target can add content outside the pipeline."

Why it matters:
- Pilots must patch from inside their own enclave, not from the lab's PXE registry.
- If anyone in target A could upload, the chain could be skipped there. A single writer closes that door.
- It reuses the vetting store's playbook. One tested way to run Nexus is cheaper than two.

## In and out

**In:**
- Nexus CE 3.98.3 and Caddy on tgta-import01, from the same `bootstrap_images` entries as vet-store01, by digest.
- Two repositories: `docker-hosted` (the registry) and `raw-hosted` (static RPM trees, raw files, OpenShift archives).
- Roles: `tgt-import` (write) and `tgt-read` (read). The account `import`.
- Pilot read access (Call 2).
- A refactor so `nexus.yml` serves both stores, with vet-store01 proven unchanged.
- The telemetry decision (Call 1).
- `target_store_checks.yml` to prove the ACs.

**Out:**
- Loading content (P1-F7-S2). The repositories start empty.
- Pointing the pilots at the store (P1-F8, G7).
- Firewall zones (P1-F0-S4, G1). This story adds only a source filter in Caddy.
- Delivering the Nexus image in a bundle. That waits for the chain; the bootstrap is recorded (AC1).

**Anti-goals:**
- No yum-hosted repository. Nexus would rebuild the yum metadata, and the vendor's `updateinfo` and the bundle's hashes would be lost.
- No account but `import` can add, edit or delete. Not even a "temporary" admin upload.
- No path out of target A except the one Call 1 may allow.
- No change to how vet-store01 runs. A second run of `nexus.yml` on it reports `changed=0`.

## Design

```mermaid
flowchart LR
  subgraph PXE["bootc-lab-pxe (management)"]
    REG["registry :5000<br/>bootstrap/nexus3, caddy<br/>(bootstrap exception)"]
    ANS["Ansible control node<br/>nexus.yml, admin API calls"]
    SQ["Squid :3128<br/>Sonatype hosts only (#33)"]
  end
  subgraph TA["Target A"]
    subgraph IMP["tgta-import01 .140 (5 GB)"]
      CAD["caddy-nexus<br/>443 (UI, raw), 5000 (registry)<br/>target A and PXE only"]
      NX["Nexus CE 3.98.3<br/>/var/lib/blobstore/nexus-data"]
      DH[("docker-hosted")]
      RH[("raw-hosted")]
      IJ["import-bundle (P1-F7-S2)<br/>account import"]
    end
    P1["tgta-pilot01, tgta-pilot02<br/>read only (G7)"]
  end
  REG -->|"pull by digest, once"| NX
  ANS -->|"HTTPS via caddy"| CAD
  CAD --> NX --> DH & RH
  IJ -->|"write: tgt-import"| CAD
  P1 -->|"read: tgt-read"| CAD
  NX -.->|"Call 1: telemetry"| SQ
```

### 1. One playbook, two stores

Today `nexus.yml` runs on `nexus_servers`, and its group vars mix generic and vetting-only values. Other plays (`nexus_checks.yml`, `intake_logger.yml`, `telemetry_proxy_checks.yml`) treat `nexus_servers` as vet-store01. So `nexus_servers` stays as it is.

- **New inventory groups:** `target_stores` (tgta-import01) and a parent `nexus_hosts` with children `nexus_servers` and `target_stores`.
- **Vars split:**
  - `group_vars/nexus_hosts.yml` (new): what both stores share. That is `nexus_url`, `nexus_api`, the images, `nexus_data_dir`, `nexus_network`, the secrets dir and mount.
  - `group_vars/nexus_servers.yml`: what is vetting-only, under the same names. Repositories, roles, users, ports, the intake values, `nexus_refused_sources`.
  - `group_vars/target_stores.yml` (new): target A's lists and files.
- **Password and key files are per store.** `nexus_admin_password_file` and `nexus_secrets_key_file` get a `tgta-` prefix on target A. A leak of one store's admin doesn't open the other.
- **`nexus.yml`** moves to `hosts: nexus_hosts`. The caddy-intake tasks and their firewall port run only `when: nexus_intake_gateway | default(false)`, which is `true` in `nexus_servers.yml`.
- **Anonymous access** becomes a setting, `nexus_anonymous` (`{enabled, roles}`). It stays off for vet-store01.
- **The source filter.** `Caddyfile-nexus.j2` gains an allow list, `nexus_allowed_sources`. When set, any other client gets 403 on every port. On target A it is target A's hosts plus the PXE VM (the control node). vet-store01 keeps its refuse list.
- **Proof of no change on vet-store01:** `nexus.yml --check --diff --limit vet-store01` shows nothing, then `nexus_checks.yml` passes.

### 2. The repositories

| Name | Format | Write policy | Strict | Why |
|---|---|---|---|---|
| `docker-hosted` | docker, connector 8082, Caddy port 5000 | ALLOW | true | Tags such as `stable` move to the newest bundle's digest. |
| `raw-hosted` | raw | ALLOW_ONCE | false | Bundle paths are unique, so nothing is ever replaced. Not strict: repo trees mix `.rpm`, `.xml.gz` and `.zst`. |

- Port 5000 is the usual registry port, so pilots name `10.77.0.140:5000/<repo>:<tag>` *(Claude's call)*.
- The paths in `raw-hosted` are set by P1-F7-S2: `/repos/<bundle>/<repo>/`, `/raw/<bundle>/...`, `/ocp/<bundle>/...`.

*Changed at pre-flight (2026-11-29): `<product_id>` in the bundle layout is the lock entry's `catalog` id. The lock has no `product_id`. This story has no `images/<product_id>/` or `raw/gpg-keys/<product_id>.asc` of its own. The `<repo>` and `<product>` folders in the paths above, and the image names P1-F7-S2 loads, all use the catalog id.*
- **The stable alias** (`/repos/current/<repo>/`) is a Caddy rewrite, not a copy. S1 ships an empty `/etc/caddy-nexus/alias.caddy`, imported by the Caddyfile. P1-F7-S2 writes it after a good import. *(Claude's call: Nexus raw has no symlinks, and a copy doubles the disk.)*
- Nexus's default repositories are deleted, as on vet-store01.

### 3. Roles and accounts

| Role | Privileges | Who |
|---|---|---|
| `tgt-import` | `add`, `edit`, `read`, `browse`, `delete` on both repositories | account `import`, used by P1-F7-S2 |
| `tgt-read` | `read`, `browse` on both repositories | anonymous (Call 2) |

- `delete` lets the import roll back what it added when a load fails partway (P1-F7-S2's all-or-nothing rule).
- The `import` password is generated beside the lab secrets on the PXE VM: `{{ lab_secrets_dir }}/tgta-nexus-import-password`. P1-F7-S2 puts a copy on tgta-import01, root-only, because the import runs there.
- Privilege names follow the existing `<format>-<repo>-<action>` rule, so `nexus.yml`'s role tasks need no change.

### 4. Memory and disk

- Nexus runs with `-Xms2g -Xmx2g -XX:MaxDirectMemorySize=1g`, as on vet-store01. tgta-import01 has 5 GB and used 494 MB at rest.
- Expected use with Nexus running: about 3.6 GB. That leaves about 1.4 GB for Caddy and the import.
- Task 1 of the plan measures before and after. If less than 800 MB is free with Nexus idle, stop and report. P.17's fallback is a lighter store.
- Data lives on the 100 GB data disk, at `/var/lib/blobstore/nexus-data`, as on vet-store01. A compact task runs weekly.

### 5. The bootstrap (AC1)

- The images come from `bootstrap_images.nexus` and `bootstrap_images.caddy` in `group_vars/all.yml`, the same entries vet-store01 uses (Joe, 2026-11-21). No new list entry is needed.
- tgta-import01 pulls them from the PXE registry over the management path, which stays open until P1-F0-S4.
- The bootstrap is recorded in `cross-enclave-architecture.md` and the as-built page, as P1-F1-S3 did. "Once the chain exists" means a later bundle carries the Nexus image, and the target pulls it from its own registry. That is logged, not built.

### 6. Telemetry

Nexus CE goes read-only if it can't send telemetry for 30 days. vet-store01 sends it through Squid on the PXE VM (#33). P1-F0-S2 left this choice to S1. See Call 1.

- The design adds a switch, `target_store_telemetry` (default from Call 1).
- When on, `telemetry_proxy_clients` becomes `groups['nexus_servers'] + groups['target_stores']`. When off, only `nexus_servers`.
- When off, the proxy settings and the acknowledgement task are skipped on target A, because `lab_telemetry_proxy` is read per host.

## Interfaces

**Offers:**
- Store URL `https://10.77.0.140` (`target_store_url`) and registry `10.77.0.140:5000` (`target_registry`), TLS from the lab CA.
- Repositories `docker-hosted` and `raw-hosted`. Raw base: `https://10.77.0.140/repository/raw-hosted/`.
- Alias include file `/etc/caddy-nexus/alias.caddy` on tgta-import01, owned by root, empty at first. Restart `caddy-nexus` after changing it.
- Account `import` (role `tgt-import`), password file `{{ lab_secrets_dir }}/tgta-nexus-import-password` on the PXE VM.
- Pilot read: anonymous with `tgt-read` (or a `pilot` account, if Call 2 goes the other way).
- Groups `target_stores` and `nexus_hosts`, and the vars `nexus_intake_gateway`, `nexus_anonymous`, `nexus_allowed_sources`, `target_store_telemetry`.

**Assumes:**
- **P1-F0-S2 (built):** tgta-import01 at 10.77.0.140, 5 GB, data disk at `/var/lib/blobstore`, in `target_a`, not in `nexus_servers`.
- **G1 (P1-F0-S3):** tgta-pilot01 at .141 joins `target_a`. The allow list takes the whole `target_a` group, so it is covered when it joins.
- **G7 (P1-F8):** pilots trust the lab CA (every lab host does today) and read without a login.
- **G1 (P1-F0-S4):** firewalld zones come later. Caddy's allow list is the guard until then.

## Acceptance criteria

1. Nexus CE 3.98.3 and Caddy run on tgta-import01 at the pinned digests from `bootstrap_images`. The bootstrap is written in `cross-enclave-architecture.md` and the as-built page. (Story AC1.)
2. The store has exactly two repositories, `docker-hosted` and `raw-hosted`, with the settings in section 2. No yum-hosted repository exists. (Story AC2.)
3. Only `import` can write. Checked live: `import` can PUT a test file to `raw-hosted` and push a test image to `docker-hosted`. Anonymous writes, and writes by a test account with only `tgt-read`, get 401 or 403 on both. The test content is deleted after. (Story AC3.)
4. A pilot can read without a login: an anonymous GET of a raw file and `skopeo inspect` of an image both work from tgta-pilot02. (Story AC3.)
5. A client outside target A and the PXE VM (for example vet-git01) gets 403 on 443 and 5000.
6. vet-store01 is unchanged: `nexus.yml --check --limit vet-store01` reports no change, and `nexus_checks.yml` passes.
7. The telemetry switch works as Call 1 decides, and `target_store_checks.yml` proves the chosen state.
8. tgta-import01 has at least 800 MB available with Nexus idle, measured and recorded.
9. Screenshots and the vault sync. (Story AC4 and AC5.)

## Live proof

1. `nexus.yml --check --diff --limit vet-store01`: no change. Then `nexus.yml --limit tgta-import01`, run twice. The second run: `changed=0`.
2. `target_store_checks.yml`: repositories, roles, anonymous read, the write tests, the 403 from vet-git01, telemetry, memory.
3. From tgta-pilot02: `curl` a test file anonymously; `skopeo inspect docker://10.77.0.140:5000/smoke/hello@<digest>`.

**Screenshots** (vault `screenshots/P1-F7-S1/`; no passwords):
1. Nexus's repository list on tgta-import01, with the two repositories.
2. The `tgt-import` role's privileges.
3. The checks' summary.

## Cost in the lab

- **Memory:** about 3.1 GB more on tgta-import01 (Nexus plus Caddy). None on the PC beyond the VM's fixed 5 GB.
- **Disk:** Nexus's database and indexes, about 1 GB on the data disk at first.
- **Time:** about 10 minutes for the first `nexus.yml` run (image pull, first start).

## Risks

| Risk | Effect | Handling |
|---|---|---|
| The vars split changes vet-store01 | Intake or vetting breaks | `--check --diff` on vet-store01 first, then `nexus_checks.yml`. Done outside :17 to :30 and :47 to :58. |
| 5 GB is too tight | Nexus or the import is killed | Measure (AC8). Fallback: P.17's lighter store. |
| No telemetry (if Call 1 is B) | Nexus goes read-only after 30 days; imports stop | Logged with a date. Re-run `nexus.yml` from an empty data dir to reset, then re-import. |
| Anonymous read is global in Nexus | Other repositories could leak | The store has only two repositories, both meant for pilots. `tgt-read` is the only anonymous role. |
| The alias restart drops a pull in flight | One pilot retry | Restarts are seconds, once per import. |

## Calls for Joe

1. **Telemetry from target A.**
   - A: widen the #33 proxy to tgta-import01, home-lab only, behind its own switch.
   - B: no telemetry. Nexus goes read-only 30 days after first start, and imports stop.
   - C: a lighter store (a plain registry and a static file server), not Nexus.
   - **Recommend A.** It is the same home-lab exception Joe already took for vet-store01. The proxy allows two Sonatype hosts only, and production uses Pro's air-gapped terms.
   - If B: drop the switch, and add a date to the handoff when the store must be rebuilt. If C: AC1 changes, and this spec is rewritten around Caddy's file server and a registry image.
2. **How pilots read.**
   - A: anonymous read, limited to `tgt-read`.
   - B: a `pilot` account with `tgt-read`, its password on each pilot.
   - **Recommend A.** Nothing in the store is secret inside target A, and a password on every pilot is one more thing to rotate.
   - If B: G7 puts the password in each pilot's dnf repo file and container auth file. AC4 uses the account.

## Claude's calls

- **A parent group, not adding tgta-import01 to `nexus_servers`:** other plays and the proxy's client list treat that group as vet-store01.
- **Per-store password and key files:** one store's admin can't open the other.
- **`docker-hosted` ALLOW, `raw-hosted` ALLOW_ONCE:** tags must move; files must not.
- **`raw-hosted` not strict:** repo trees hold mixed file types.
- **Registry on port 5000:** the usual port, so pilot references stay short.
- **The alias as a Caddy rewrite:** no symlinks in Nexus raw, and no second copy on disk.
- **`delete` for `tgt-import`:** the import must undo a partial load.
- **An allow list in Caddy:** the target has no firewall zones until P1-F0-S4.
- **Same heap as vet-store01:** one tested setting; measure before changing it.
