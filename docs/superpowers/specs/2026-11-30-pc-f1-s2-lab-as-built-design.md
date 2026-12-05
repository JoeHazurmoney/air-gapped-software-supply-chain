---
type: Spec
description: "PC-F1-S2 design: a read-only, re-runnable record of the lab hosts, both Nexus stores, versions, Hyper-V and measured facts, with a final check run as proof."
story: PC-F1-S2
issue: 187
status: draft
created: 2026-11-30
---
# PC-F1-S2: The rest of the lab, as built

Issue [#187](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/187). Feature PC-F1, "PoC close-out". Vault: [PC-F1 PoC close-out](/C:/Users/joe/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/PC-F1%20PoC%20close-out.md), section PC-F1-S2.

- **Base:** main `70cface`. Phase 1 code is merged. P1-F8-S4 (#183) walked the trace chain read-only on 2026-11-30.
- **Sibling:** PC-F1-S1 (#186) snapshots both GitLabs into `snapshots/<date>/gitlab/`. It also builds the secret scan this story uses. S3 (the rebuild guide) reads both.

## Goal and why

The story: "As someone recreating this architecture, I want the configuration and versions of every other lab component captured as built, so that I can compare my build against a known-good one."

The repo holds the code that built the lab. It does not hold what that code produced. A rendered Quadlet, a Nexus role made through the API, or a VM's memory size can differ from what the code implies. Someone rebuilding the lab needs the real result to compare against.

This story records that result once, from the live lab, read-only. It also runs the lab's checks one last time, so the record comes with proof the lab worked when it was taken. A re-run later gives a clean diff, so drift shows up as changed lines.

## What's in and out

**In:**
- Rendered config files from all eight lab hosts, with secrets redacted.
- Both Nexus stores' setup: vet-store01 and target A's store on tgta-import01. Reads use GET only.
- The versions: the repo's pins, what each host runs, each bootc host's booted image, and a comparison.
- Measured facts: listening ports, disk, memory, and Hyper-V's view of each VM.
- The proof: a final run of every check that leaves the lab as it was.
- A README per snapshot, a section on as-built page 05, and a line in the architecture doc.

**Out:**
- GitLab projects, settings and CI variables. S1 records those.
- Nexus content: no artifact, blob or component list. Only the setup and counts.
- Any check that changes the lab and does not clean up. The table below names each one and why.
- The bootc-airgap repo's own code. The record keeps its pinned commit and what the PXE VM runs.

**Anti-goals:**
- No write to a host, a store, a GitLab or the lab secrets, other than the output folder on the PXE VM. The proof's write-and-clean checks are the one exception, and they restore what they touch.
- No secret value in any saved file, even briefly on disk.
- No approve-promotion click or trigger, by any path.

## What's built

```mermaid
flowchart LR
  subgraph Win["Windows PC"]
    HV["Export-LabAsBuilt.ps1<br/>Get-VM and friends, read-only"]
  end
  subgraph PXE["bootc-lab-pxe (control node)"]
    PLAY["as_built.yml<br/>(tools container)"]
    RED["as_built_redact.py<br/>in memory, before any write"]
    NORM["as_built_norm.py<br/>sort, split volatile"]
    VER["as_built_versions.py<br/>pins and compare"]
    OUT[(".as-built/&lt;stamp&gt;/")]
    PROOF["run_proof.py<br/>slots, idle check, checks"]
    PDIR[(".as-built/proof-&lt;stamp&gt;/")]
    SCAN["S1 scan.sh<br/>gitleaks + known values"]
  end
  subgraph Hosts["Lab hosts (SSH, read-only)"]
    H1["acquire01, dmz-git01, vet-git01,<br/>vet-store01, tgta-import01,<br/>tgta-pilot01, tgta-pilot02, bootc-lab-pxe"]
  end
  subgraph Stores["Nexus REST, GET only"]
    N1["vet-store01 .131"]
    N2["tgta-import01 .140"]
  end
  REG["Lab registry :5000<br/>manifest GET"]
  REPO[("repo: snapshots/&lt;date&gt;/lab/")]

  PLAY -- "find, slurp, ss, df,<br/>podman ps, bootc status" --> H1
  H1 -- "file text (no_log)" --> RED --> OUT
  PLAY -- "GET as admin (no_log)" --> N1
  PLAY -- "GET as admin (no_log)" --> N2
  N1 --> NORM
  N2 --> NORM --> OUT
  PLAY --> VER
  REG -- "digest header" --> VER --> OUT
  PROOF -- "*_checks.yml" --> H1
  PROOF --> PDIR
  HV -- "hyperv/, measured/hyperv.json" --> SCAN
  OUT --> SCAN
  PDIR --> SCAN
  SCAN -- "exit 0 only" --> REPO
```

Redaction runs on the control node, in memory. A file's text crosses SSH to the PXE VM, which already holds every lab secret. So that hop adds no new exposure. Nothing unredacted is ever written to disk.

## How the live run goes

```mermaid
sequenceDiagram
  participant C as Controller
  participant P as PXE VM
  participant L as Lab hosts
  participant W as Windows
  Note over C,L: Never 01:40 to 02:35 UTC
  C->>P: import_idle.yml (tgta-import01 idle?)
  C->>P: as_built.yml, run A (reads only, any slot)
  P->>L: reads, Nexus GETs
  C->>W: Export-LabAsBuilt.ps1
  C->>P: run_proof.py
  loop each step
    P->>P: wait for a slot that fits the step
    P->>L: idle check, if the step touches target A
    P->>L: the check playbook
  end
  Note over P,L: Read-only checks first, then write-and-clean
  C->>P: as_built.yml, run B
  C->>P: diff A B outside measured/ (expect none)
  Note over C,P: After #186 merges: merge main
  C->>P: scan.sh on the assembled folder
  C->>C: copy to snapshots/<date>/lab/, commit
```

The committed capture is run B, taken after the proof. A clean A-to-B diff shows the proof changed no setup. The capture refuses to start after 01:25 UTC, so it ends before 01:40.

## The design

### Layout

Everything below is relative to `snapshots/<date>/lab/`. `<date>` is the UTC date of run B.

| Path | What | Volatile? |
|---|---|---|
| `README.md` | What's here, how it was made, how to re-run, every non-MATCH line explained | No |
| `hosts/<host>/INDEX.tsv` | One line per file looked for: path, status, number of redactions | No |
| `hosts/<host>/files/<absolute path>` | Each saved config, at its path on the host | No |
| `hosts/<host>/os-release`, `units.txt`, `nft-sc_enclave.txt` | OS release, enabled units, the `sc_enclave` table (stateless) | No |
| `nexus/<store>/<name>.json`, `<name>.status` | One GET each, normalized, and its HTTP status | No |
| `nexus/<store>/privileges-builtin-count.txt` | How many built-in privileges were left out of `privileges.json` | No |
| `versions/pins.json` | Every pin in `all.yml`, plus the bootc-airgap roles commit | No |
| `versions/running.json` | Every container on every host: name, image ref, image digest | No |
| `versions/bootc.json` | Booted, staged and rollback image per bootc host | No |
| `versions/registry.json` | Each pin's presence in the lab registry, and each bootc tag's digest now | No |
| `versions/rpm-<host>.txt` | Sorted package list, for the two package-mode hosts only | No |
| `versions/compare.txt`, `compare.rc` | The comparison, one line per item | No |
| `hyperv/vms.json`, `hyperv/switches.json` | Each VM's settings, and the switches. `as_built_norm.py hyperv` makes them from the script's raw JSON | No |
| `measured/run.json` | Stamp, start and end times, tool versions | Yes |
| `measured/<host>/ports.txt`, `disk.txt`, `memory.txt`, `containers-mem.txt` | What was measured on each host | Yes |
| `measured/nexus/<store>/blobstores.json`, `tasks.json` | Blob counts and sizes, task run times | Yes |
| `measured/tgta-import01/idle-before.txt`, `idle-after.txt` | The idle check around the capture | Yes |
| `measured/hyperv.json` | VM state, memory assigned now, disk file sizes | Yes |
| `proof/NN-<step>.txt`, `proof/SUMMARY.md` | Each check's output, and a table of results | Yes |

`<store>` is the inventory host name: `vet-store01` or `tgta-import01`.

### Stable order, and what a second run does

- JSON is written with sorted keys, two-space indents, and a final newline. Lists of objects are sorted by `name`, then `id`.
- Text files use LF and end with a newline. Line lists are sorted.
- No time, uptime, count or size appears outside `measured/` and `proof/`.
- A second run writes a new `.as-built/<stamp>/` folder. It never overwrites an earlier one.
- Two runs with no lab change give `diff -r -x measured` with no output. Any line that differs is drift, or a change since the last run.
- A later date makes a new `snapshots/<date>/lab/`. Comparing two dates shows what changed between them.

### Host files

A vars file, `lab/playbooks/files/as_built_files.yml`, lists what to look for per inventory group. Each entry is a folder and file patterns, read with `ansible.builtin.find`. The list is an allow-list. Plan Task 1's probe fixes the exact paths.

| Group or host | Folders and patterns |
|---|---|
| all eight | `/etc/containers/systemd` (`*.container`, `*.network`, `*.volume`, `*.pod`, `*.kube`, and `*.conf` in `*.d/`), recursive, which includes `users/<uid>/`. `/etc/firewalld/zones/*.xml`, `/etc/firewalld/policies/*.xml`, `/etc/firewalld/firewalld.conf`. `/etc/systemd/system/` files the probe names as the repo's own. |
| `gitlab_servers` | `/var/lib/gitlab/config/gitlab.rb`. Runner `config.toml` under `/etc/gitlab-runner*` and `/var/lib/gitlab-runner*`. vet-git01 has seven runner configs, and dmz-git01 has one. |
| `acquire` | The rootless runner's `config.toml` at the path in `acquire_runner.yml` (`/home/gitlab-runner/runner/config.toml`). |
| `nexus_servers` | `/etc/caddy-nexus/Caddyfile`, `/etc/caddy-nexus/*.caddy`, `/etc/caddy-intake/Caddyfile`. |
| `target_stores` | `/etc/caddy-nexus/Caddyfile`, `/etc/caddy-nexus/*.caddy`. |
| `pxe_servers` | The dnsmasq config and reservations, the Squid config, and the registry's Quadlet, at the probe's paths. |

**Measured on 2026-11-30:**
- acquire01 has no root Quadlets. Its only Quadlet is `/etc/containers/systemd/users/1001/gitlab-runner.container`. tgta-pilot01 and tgta-pilot02 have none.
- Runner configs sit at `/var/lib/gitlab-runner*/config/config.toml` on the GitLab hosts, `/etc/gitlab-runner/config.toml` on tgta-pilot01, and `/home/gitlab-runner/runner/config.toml` on acquire01.
- Every file in `/etc/systemd/system` is repo-owned. The PXE VM adds `squid.service.d/lab-telemetry.conf`, at depth 2.

**Statuses in `INDEX.tsv`** are `saved`, `refused:denied`, `refused:content`, `refused:path`, `too-big` and `missing`. `refused:path` marks a host path that Windows can't hold, such as a systemd unit name with `\x2d`.

**The deny list** is checked twice, before a read and again in the redactor. A denied path is never fetched. It covers private keys (`*.key`, `*.p12`, `*.pfx`, `id_*` but not `*.pub`), hashes (`*.hash`, `*.sha256`, `*htpasswd*`), `gitlab-secrets.json`, `nexus-secrets.json`, any `*secrets*.json`, `auth.json`, anything under `.lab-secrets/` or `.ssh/`, and `nexus.properties`. Files over 1 MiB are skipped and marked `too-big`. The `*.sha256` entry covers `/etc/caddy-intake/dmz-intake.sha256` on vet-store01, which the probe found. The first check pipes the `find` result through `as_built_redact.py --filter-paths`, which calls the same `denied()` as the second. `find` `excludes` match base names only, so they carry just the base-name patterns, as a first filter. The `.pub` exception lives in `denied()`.

### Redaction

`as_built_redact.py --path <host path>` reads the file on stdin and writes the redacted text to stdout. It prints `redactions=<n>` on stderr. Its exit codes:
- 0: the text is clean, or redacted.
- 3: the path is on the deny list. Nothing is written.
- 4: the text holds a private key block, or isn't UTF-8. Nothing is written.

`as_built_redact.py --filter-paths` reads host paths on stdin, one per line, and writes the allowed ones to stdout. The play uses it before any read.

The play sends the file to it with `no_log: true` and saves only its stdout. A refused file gets a `refused:<reason>` line in `INDEX.tsv`, and no copy. The play saves the redactor's stdout and one final newline, so every saved file ends in exactly one newline. The README says so.

The rules:
- **A secret-named key keeps its name and loses its value.** The key matches `password`, `passwd`, `token`, `secret`, `private_key`, `api_key`, `access_key`, `key_base` or `otp_key`, in any case. The value becomes `<redacted>`, inside the same quotes.
- **This covers every syntax the lab uses.** That means `key = 'v'` (gitlab.rb, including `gitlab_rails['initial_root_password']`), `key = "v"` (TOML), `KEY=v` (Quadlet `Environment=`), `key: v` (YAML) and `key => v` (Ruby hashes).
- **References are kept.** A value that starts with `/`, `{file.`, `{{` or `$` is a path or a variable, not a secret. Caddy's `{file./etc/caddy/dmz-intake.hash}` stays readable.
- **Quadlet `Secret=` lines are kept.** Their value is a podman secret's name, such as `tgta-import-password`, not its value.
- **Known secret shapes go anywhere they appear.** These are `glpat-…`, `glrt-…`, `glrunner-…`, and bcrypt hashes (`$2a$`, `$2b$`, `$2y$`).

Redaction and S1's scan are two layers. The redactor knows the file formats. The scan knows every real secret value. Either alone could miss something. The snapshot is committed only when the scan exits 0.

### Nexus

For each store, a localhost play sends these GETs to `{{ nexus_api }}` as admin. It uses `url_username`, `url_password` and `force_basic_auth`, with `no_log: true`. It accepts 200 and 404, and saves the status beside each answer.

| Name | Path under `/service/rest/v1/` |
|---|---|
| `repositories` | `repositorySettings` |
| `blobstores` | `blobstores`, then `blobstores/<type>/<name>` for each, with the type in lowercase (`file`) |
| `cleanup-policies` | `cleanup-policies` (CE answers 404; the status records it, and it isn't a failure) |
| `content-selectors` | `security/content-selectors` |
| `roles` | `security/roles` |
| `privileges` | `security/privileges` |
| `users` | `security/users` |
| `realms` | `security/realms/active` |
| `anonymous` | `security/anonymous` |
| `tasks` | `tasks` (the answer is `{continuationToken, items: [...]}`, not a list) |
| `routing-rules` | `routing-rules` |

Before any GET, the play checks that the store's password file exists, with `stat`. The password comes from `lookup('ansible.builtin.password', …)`, which would create a missing file. The `stat` stops that write.

`as_built_norm.py nexus` then tidies each answer:
- Blob counts and sizes, and task run times and states, move to `measured/nexus/<store>/`.
- Any key named like a password is dropped, at any depth. The users API returns none, and this keeps it so.
- `emailAddress`, `firstName` and `lastName` are dropped too. The users answer holds them, and the record shouldn't hold personal data. S1 never exports email addresses.
- Privileges keep only the ones that a custom role names, plus a count of the rest in `privileges-builtin-count.txt`. The probe found every privilege `readOnly: true` (327 on one store and 283 on the other), so a `readOnly: false` filter would keep none. Built-ins come with the Nexus version and run to hundreds. The custom roles' privileges are what the lab built.

### Versions

`as_built_versions.py` has two subcommands. `pins` reads `lab/inventory/group_vars/all.yml` and `lab/fetch-roles.sh`. `compare` reads the pins and the facts, and writes `compare.txt`.

Each line of `compare.txt` is `<STATUS>  <host or pin>  <name>  <detail>`, sorted.

| Status | Meaning | Fails? |
|---|---|---|
| `MATCH` | A running container's digest equals its pin. | No |
| `DRIFT` | A running container uses a pinned repo with a different digest. | Yes |
| `UNPINNED` | A running container matches no pin, such as the PXE VM's registry. | No |
| `IDLE` | A pin with no running container, such as the job images. | No |
| `IN-REGISTRY` | A pin's digest answers 200 in the lab registry. | No |
| `MISSING` | A pin's digest is not in the lab registry. | Yes |
| `CURRENT` | A bootc host's booted digest equals its tag's digest in the registry now. | No |
| `BEHIND` | The tag has moved on since the host booted. | No |
| `STAGED` | A staged deployment waits for a reboot. | No |
| `UNCHECKED` | The tag's digest couldn't be read. The detail says why. | No |
| `ROLES` | The bootc-airgap commit from `fetch-roles.sh`. | No |

The lab registry needs a login. Pin reads use basic auth (user `bootc`, the `registry-password` file), with `no_log`, and never put the password in a URL. Target A's registry allows anonymous manifest reads, and its `/v2/` answers 401, so the play never pings it. Built pins (`bootstrap_built_images`) have no tag. Plan Task 2b fixes the path and media type the registry holds them under.

`compare.rc` is 1 when any line fails, else 0. The capture saves it and carries on. The snapshot's README explains every line that isn't `MATCH`, `IN-REGISTRY`, `IDLE`, `CURRENT` or `ROLES`.

### Measured facts

- **Ports:** `ss -Htlnp` and `ss -Hulnp`. The normalizer keeps the protocol, the local address and port, and the process name. It drops pids and file descriptors, then sorts and removes duplicates.
- **Disk:** `df -B1 --output=target,fstype,size,used,avail`, for real filesystems only. It drops `tmpfs`, `devtmpfs`, `overlay`, `squashfs` and `composefs`.
- **Memory:** `MemTotal`, `MemAvailable` and `SwapTotal` from `/proc/meminfo`. Plus `podman stats --no-stream` per container, as name and memory used.
- **Hyper-V:** what changes while running: state, memory assigned, and each disk file's size.

### Hyper-V

`lab/hyperv/Export-LabAsBuilt.ps1 -OutFile <path>` runs on Windows. Reading Hyper-V is a Windows-only job, so it is PowerShell. It uses only `Get-*` cmdlets. It writes one raw JSON file, `{"vms": [...], "switches": [...]}`. `as_built_norm.py hyperv` sorts it and writes `hyperv/vms.json` and `hyperv/switches.json`, so the format code lives in one place. For each VM in `$LabVms` it records:
- generation, processor count, memory (startup, minimum, maximum, dynamic or not);
- each network adapter's switch and MAC address;
- each disk's controller slot, path, type and maximum size;
- firmware boot order and Secure Boot template;
- automatic start and stop actions, and checkpoint type.

It also records each switch's name and type. Paths under the user's folder become `%USERPROFILE%`, and the PC's name becomes `<pc>`. Python formats the output as sorted JSON, like the rest.

### The proof run

`lab/tools/as_built/run_proof.py` runs on the PXE VM with its own `python3` and the standard library only. It runs each step below in order through `lab/run-tools.sh`. It writes each output, without colour codes, to `proof/NN-<step>.txt`, then writes `proof/SUMMARY.md`.

**Its guards:**
- **The nightly blackout.** No step runs from 01:40 to 02:35 UTC. The window is half-open: 01:40 is banned and 02:35 is allowed. A step starts only if every minute of its budget is allowed, so a budget may end on the first banned minute, 01:40.
- **Vet slots.** A step that touches vet-git01 or vet-store01 starts only in :31 to :46 or :59 to :16. Its budget must end inside that slot.
- **The idle check.** Before a step that touches target A, it runs `lab/playbooks/import_idle.yml`. If tgta-import01 isn't idle, it waits five minutes and tries again, up to six times, then stops. When the check passes, it works out the start again. If an idle wait moved the start, it waits for the next slot and checks idle again.
- **Failures.** A failed read-only step is recorded and the run goes on. A failed write-and-clean step stops the run, because the lab may be part-changed. Step 20, `lab_health_end`, still runs after that stop, because that is when the lab most needs checking.

| # | Step | Command (after `ansible-playbook lab/playbooks/`) | Kind | Guards | Budget |
|---|---|---|---|---|---|
| 01 | `lab_health` | `lab_health.yml` | read | vet, idle | 10 min |
| 02 | `enclave` | `enclave_checks.yml --skip-tags route` | read | vet, idle | 10 min |
| 03 | `telemetry_proxy` | `telemetry_proxy_checks.yml` | read | vet | 8 min |
| 04 | `media_job` | `media_job_checks.yml` | read | vet | 8 min |
| 05 | `promotion` | `promotion_checks.yml --tags setup,ocp` | read | vet | 12 min |
| 06 | `vetting_match` | `vetting_checks.yml --tags setup,match -e '{"vet_drops": [<probe>]}'` | read | vet | 12 min |
| 07 | `vetting_records` | `vetting_checks.yml --tags setup,records -e records_drop=<probe> -e records_source=schedule` | read | vet | 10 min |
| 08 | `catalog_import` | `catalog_import_checks.yml -e s5_pass=setup` | read | vet | 8 min |
| 09 | `acquire_snapshot` | `acquire_snapshot_checks.yml -e snapshot_entry=almalinux-10-baseos-snapshot -e snapshot_pipeline=<probe>` | read | blackout only | 8 min |
| 10 | `import_station` | `import_station_checks.yml --tags setup,record` | read | idle | 8 min |
| 11 | `target_store_read` | `target_store_checks.yml --tags setup,telemetry,memory` | read | idle | 8 min |
| 12 | `pilot_dnf` | `pilot_dnf_checks.yml --limit tgta-pilot01 --tags repos,modules,after,runner` | read | idle | 10 min |
| 13 | `pilot_bootc` | `pilot_bootc_checks.yml --limit tgta-pilot02 --tags prep,vendor,upgraded` | read | idle | 8 min |
| 14 | `ocp_load` | `ocp_load_checks.yml --tags setup,loaded` | read | idle | 8 min |
| 15 | `ocp_load_pilot` | `ocp_load_checks.yml --tags pilot --limit tgta-pilot02` | read | idle | 8 min |
| 16 | `nexus` | `nexus_checks.yml` | write-clean | vet | 14 min |
| 17 | `intake_reach` | `intake_reach_checks.yml` | write-clean | vet | 10 min |
| 18 | `target_store_write` | `target_store_checks.yml --tags access,reach` | write-clean | vet, idle | 10 min |
| 19 | `pilot_podman` | `pilot_podman_checks.yml --limit tgta-pilot02` | write-clean | idle | 10 min |
| 20 | `lab_health_end` | `lab_health.yml` | read | vet, idle | 10 min |

`<probe>` values come from plan Task 1. Read-only steps run first, so a write-and-clean failure can't spoil them.

**Known limit.** `lab_health.yml` (steps 01 and 20) fails today on one check: vet-store01's Nexus "Recommended Limits for H2", at 32,209 requests a day against 20,000. It is filed as #188. The proof keeps `lab_health` strict and doesn't hide it. The README records that one check as a known limit that names #188. Any other failure is real.

**Why these four write and still belong:**
- `nexus_checks.yml` writes test files under `checks/<stamp>/` and PUTs to intake-raw through caddy-intake. Its `always:` block deletes them. Intake reads intake-raw at :17, so it must finish in a vet slot.
- `intake_reach_checks.yml` uploads one file from an acquire01 container to intake-raw, then deletes it. It has the same slot rule.
- `target_store_checks.yml --tags access,reach` writes and deletes a test file, an image and the user `tgt-read-probe`. `reach` uses vet-git01 as the outsider, so it needs a vet slot.
- `pilot_podman_checks.yml` pulls into tgta-pilot02's podman store and removes what it pulled. Tags move during an import, so it needs the idle check.

Run B's diff shows they left no setup behind. The blob counts in `measured/` may move, and that is expected.

**Left out, and why:**

| Check | Why it's left out |
|---|---|
| `gitlab_checks.yml` | Leaves a closed MR, pipelines and test branches on both GitLabs. That would change S1's snapshot. |
| `manifest_checks.yml` | Opens test MRs and runs pipelines. |
| `acquire_runner_checks.yml` | Pushes test branches, runs pipelines, and changes branch protection for a while. |
| `acquire_oci_checks.yml`, `acquire_rpm_checks.yml`, `acquire_raw_checks.yml`, `acquire_ocp_checks.yml` | Start pipelines with large downloads, and must not cross 02:00. |
| `acquire_drop_checks.yml` | Uploads drops, and must not cross 02:00. |
| `acquire_changed_checks.yml` | Opens MRs and adds drops and ledger entries. |
| `intake_drop_checks.yml` | Loads and deletes drops, and must not cross 02:00. |
| `catalog_import_checks.yml` other passes | `first`, `resend` and `older` run pipelines and upload drops. `nightly` only says whether the last nightly found anything new, which is not a fact about the build. |
| `vetting_checks.yml` other tags | `tonight` asserts the newest catalog commit, so it's stale now. `negative`, `malware`, `extra`, `negative-evidence`, `rerun` and `waiver` run the job and leave records. |
| `promotion_checks.yml --tags separation` | Makes and revokes a token, leaving a revoked token, and tries PUTs on approved-raw. |
| `import_station_checks.yml` other tags | `negative` and `rollback` leave "refused" lines in the import journal. |
| `ocp_load_checks.yml --tags negative` | Leaves a journal line. |
| `enclave_checks.yml --tags route` | Adds a temporary route on acquire01. |
| `pilot_dnf_checks.yml --tags before`, `pilot_bootc_checks.yml` other tags | They assert the state before the patch or upgrade, so they fail by design now. |
| `gate1_trace.yml` | Not a check. P1-F8-S4 ran and recorded it on 2026-11-30. |

No included step clicks or triggers approve-promotion. A unit test proves every `*_checks.yml` is either in the steps or in this table.

## Interfaces

**Offered:**
- `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml [-e as_built_out=<dir>]`. The default is `/work/.as-built/<UTC stamp>`. It refuses to start after 01:25 UTC.
- `lab/run-tools.sh ansible-playbook lab/playbooks/import_idle.yml`. Exit 0 means tgta-import01 is idle. It is read-only.
- `python3 lab/tools/as_built/run_proof.py --vars <proof-vars.json> --out <dir> [--from NN] [--only NN] [--dry-run]`, from the lab copy's root on the PXE VM.
- `powershell -ExecutionPolicy Bypass -File lab/hyperv/Export-LabAsBuilt.ps1 -OutFile <path>`. It writes raw JSON, and `as_built_norm.py hyperv` formats it.
- `snapshots/<date>/lab/` in the layout above, and its line in `snapshots/README.md`.

**Relied on:**
- S1's `lab/tools/secret_scan/scan.sh <dir>`: exit 0 clean, 1 findings, 2 couldn't run. It prints no values.
- S1's `snapshots/README.md` index. S2 edits only its own line.
- The inventory groups and vars named above, and `lab_secrets_dir` for the CA and password files.
- `gate1_trace.yml`'s pattern for windows, the idle check and GET-only reads.

## Acceptance criteria

1. **Host files.** Each of the eight hosts has `hosts/<host>/INDEX.tsv`. Every path it lists is `saved`, `refused:<reason>`, `too-big` or `missing`. The README explains every line that isn't `saved`. The files listed in "Host files" above are present for each group. `gitlab.rb` on both GitLab hosts and every runner `config.toml` are `saved`.
2. **Redaction.** `gitlab.rb` on both GitLab hosts shows `initial_root_password` as `<redacted>`. Every runner `config.toml` shows `token = "<redacted>"`. No denied path appears anywhere in the snapshot. Unit tests cover every rule.
3. **Secret scan.** S1's `scan.sh snapshots/<date>/lab` exits 0 before the commit. It's run again on the final folder, after the README is added.
4. **Nexus.** Both stores have every file in the Nexus table, each with a `.status`. `cleanup-policies` may be a 404 status with no `.json`. `users.json` holds no key with `password` in its name, and no `emailAddress`, `firstName` or `lastName`. `privileges.json` holds only the privileges custom roles name, and `privileges-builtin-count.txt` holds the count of the rest.
5. **Versions.** `pins.json` lists every entry of `bootstrap_images` and `bootstrap_built_images`, and the roles commit. `compare.txt` has a line for every running container, every pin and every bootc host. Every line that isn't a pass is explained in the README.
6. **Measured.** Each host has `ports.txt`, `disk.txt` and `memory.txt`. Hosts that run containers also have `containers-mem.txt`. `measured/hyperv.json` covers all eight VMs.
7. **Hyper-V.** `hyperv/vms.json` lists the eight VMs in `$LabVms`, each with the fields in "Hyper-V" above. No path shows the Windows user name. A Pester test proves the script calls no cmdlet that changes anything.
8. **Read-only.** Unit tests prove every capture task is a read: `uri` is GET only, writes go only to `as_built_out` on localhost, and there's no `shell` or `flock`. The idle check passes before and after the capture.
9. **Proof.** `proof/` has one file per step and a `SUMMARY.md`. Every step has exit 0, or the README explains it. The known `lab_health` limit (#188) is explained this way. Its start and end times show no step in a blackout or a quiet window. A unit test proves every `*_checks.yml` is classified.
10. **Stable.** Runs A and B give `diff -r -x measured` with no output, or each difference is in the README. Two runs of each helper on the same input give the same bytes.
11. **Size.** `snapshots/<date>/lab/` is under 5 MB, and no file is over 1 MB.
12. **Docs.** The snapshot's README is written. The `snapshots/README.md` line for `lab/` points at it. Page 05 has an "As built" section, and `python docs/as-built/check_pages.py` exits 0. `cross-enclave-architecture.md` links the snapshot.
13. **Screenshots.** One to three, with no secrets, saved in the vault's `screenshots/PC-F1-S2/` and listed in Screenshots.
14. **Design and plan in the vault.** `python docs/superpowers/sync_to_vault.py` runs after the commit, and again after merge.

## Live proof

The run of plan Task 10 is the proof. It's recorded in the snapshot's `proof/` folder, the README and the PR body. S1's live runs finish before it starts. The two never overlap, so S2's reads and writes can't look like drift in S1's compares.

## Cost

- **Build:** nine coded tasks. Four small Python helpers and their tests, one playbook, one PowerShell script, and the proof runner.
- **Live:** about 15 minutes per capture. The proof takes two to four hours, mostly waiting for vet slots. It needs a clear evening away from 01:40.
- **Repo:** about 1 to 3 MB. Privileges are trimmed, and Nexus content isn't copied.

## Risks

1. **A secret gets past the redactor.** The deny list stops key files before a read. S1's scan blocks the commit on any known value or gitleaks rule. A finding means a new redactor rule, a test, and a fresh capture.
2. **The capture writes by accident.** The password lookup could create a file, so `stat` comes first. The play-shape test rejects any write module, any non-GET `uri`, and any `shell`.
3. **A proof check leaves the lab changed.** Only the four write-and-clean checks write, and they clean up in `always:`. Run B's diff catches a leftover in setup.
4. **A read during an import.** The idle check runs before and after the capture, and before each target A step. Nobody starts an import during the run. That leaves a small gap between check and step, which the lab accepts, as P1-F8-S4 did.
5. **A step crosses a quiet window.** Each step has a budget and starts only if it fits. A step that runs over is marked `OVERRAN` in the summary, and the controller checks it.
6. **State has moved since a check was written.** The snapshot pipeline's artifacts expire about 2026-12-26. The probe picks values that exist now. A failure is recorded with its reason, not hidden.
7. **S1 lands late.** Everything up to the scan proceeds. The scan and commit wait for #186.

## Calls for Joe

None block the build. Each ruling is in the plan's "Plan's calls", with its cost if wrong. One line in the result needs Joe's eye: the known `lab_health` limit, #188.

## Claude's calls

1. Redact on the control node, in memory, not on the host. The host stays untouched, and the PXE VM already holds every secret.
2. Keep only custom Nexus privileges. The built-ins come with the version.
3. Keep `rpm -qa` for the two package-mode hosts only. A bootc host's packages follow from its image digest.
4. Capture twice, around the proof, and commit run B. The diff is the evidence the proof changed nothing that matters.
5. Leave out every check that leaves records, MRs, pipelines or journal lines, even if it would pass.
6. Put S2's section on page 05, "The lab and its operation", since the record is about the lab, not a stage.
