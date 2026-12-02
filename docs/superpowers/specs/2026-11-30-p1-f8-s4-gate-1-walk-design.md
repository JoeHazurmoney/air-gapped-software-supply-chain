---
type: Spec
description: "P1-F8-S4 design, revision 2: a read-only walk from /usr/sbin/nginx on tgta-pilot01, and from tgta-pilot02's booted image, back to the vendor, built on the real record shapes."
story: P1-F8-S4
issue: 183
status: draft
created: 2026-11-30
---
# P1-F8-S4: Gate 1 walk-through (revision 2)

Issue [#183](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/183). Feature P1-F8, "Pilots patched (Gate 1)". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S4.

This revises the spec of 2026-11-27 (`docs/superpowers/specs/2026-11-27-p1-f8-s4-gate-1-walk-design.md`). That spec was written before any record it reads existed. Plan Task 1 then read one real record of each kind, on 2026-11-30. Its findings are in `.superpowers/sdd/2026-11-27-p1-f8-s4-gate-1-walk/task-1-shapes.md`, with raw copies in `gate-reads/` beside it. This revision takes all ten of its changes.

- **Approved:** the goal, the scope, the anti-goals and Calls 1a, 2a, 3a and 4a. Joe approved them on 2026-11-27 (batch #103). They are unchanged here.
- **New in this revision:** the links' exact sources, B8, the way L3 and L5 pick their answer, and the risks.
- **Base:** main `641ba8c`. S1 (#177), S2 (#178), S3 (#179) and S5 (#182) have merged and run live.

## Goal and why

The story: "As an auditor, I want to walk one installed file back to its vendor, so that the traceability chain is shown to work and isn't only claimed."

Phase 1 writes a record at every step. Nobody has yet followed one file through all of them. This story does that once, for the nginx binary S1 patched on tgta-pilot01. Each link is a hash or a commit that must match the next one. A name match alone is not a link.

The walk writes nothing new into the chain. It reads records that already exist. If a link can't be shown from them, that is a finding, and the fix goes to the story that owns the record.

This story also closes Phase 1. It updates the architecture doc "as built", marks two of its risks, and drafts the Phase 2 stories for Joe.

## What's in and out

**In:**
- A read-only playbook, `gate1_trace.yml`, that gathers each link's facts with plain reads.
- A small helper, `trace_chain.py`, that plans the reads, checks each link against the next, and prints one line per link.
- The same walk for the bootc pilot's booted image, as a second chain (Call 1).
- A runbook giving each link's command by hand, so an auditor can walk it without the playbook.
- The close-out docs: "as built" in `cross-enclave-architecture.md`, two risks marked, a draft Gate 1 change-log entry, and draft Phase 2 stories.

**Out:**
- Any new record, signature or field. Signing the chain is Phase 2 (P2-F3, P2-F5).
- Fixing a broken link. The walk reports it; the owning story fixes it.
- Walking every file. One RPM and one image are enough to show the chain works.
- An auditor account in GitLab (Call 2).
- Declaring Gate 1. Only Joe does that (Call 3).

**Anti-goals.** Any of these fails the story:
- **A link shown by name or version only.** Every link must match a hash, a digest or a commit. The one link that also needs time (L3's bundle choice) says so in its output.
- **A step that writes to a store, a repo or a host.** The walk is read-only, outside its own output folder and one temp folder on the pilot.
- **A token or password in the output,** the runbook or a screenshot.

## The real chain

These are the values the walk must find on 2026-11-30. Task 1 read each one live. Hashes are cut to 12 characters here; the fixtures hold them in full.

- **The file:** `/usr/sbin/nginx`, sha256 `e17ed72c7d6b`. Its owner is **`nginx-core`**, not `nginx`.
- **The package:** `nginx-core-2:1.26.3-16.el10_3.3.alma.1.x86_64`. Header digest `fba46790c1c5`, payload digest `442db4d0614d`, signing key id `dee5c11cc2a1e572`.
- **F, the RPM's sha256:** `54ace29d6475` (size 678019).
- **How it got there:** `dnf upgrade --advisory ALSA-2026:100744` (dnf history id 2), at 2026-11-30 07:30:38 UTC.
- **The bundle:** **`target-a-2026.11-3`**, imported 06:02:33 to 06:13:41 UTC. Bundle `target-a-2026.11-4` also holds F, but its import finished at 13:44:01, after the install.
- **The lock commit that first held F:** `3e7e6bc5`, in manifests MR !15 "target-a: lock update". The bot opened it, and root merged it at 2026-11-29 21:04:16 UTC. Pipeline 1093 passed. No approvals are recorded.
- **The product line:** `almalinux-10-appstream` came in with seed commit `da54f3bb`, MR !1, merged by root on 2026-11-22.
- **The vetting record:** verdict `passed`. Approved by root at 2026-11-29 20:12:48 UTC. Its decision was `approval`, because it has 5 Critical and 12 High findings (see risk 6).
- **The acquisition record:** in drop `drop-20261126-177-rpm`, signature checked with gpg against key `EE6DB7B98F5B…C2A1E572`.
- **D, the booted image's digest:** `1dcb742af9ae`, from bundle -3, lock commit `3e7e6bc5`, drop `drop-20261126-180-oci`. The vendor signed its index `6e00fd0ff19e` with cosign.

### Two meanings of `manifest_sha256`

The same field name holds two different hashes. The helper and the runbook never use the bare name.

| Name in this story | What it hashes | Where the field is called `manifest_sha256` |
|---|---|---|
| `system_manifest_sha256` | `manifests/target-a.yaml`, the system manifest (`58a651fcd333`) | The lock's top level; `bundle-manifest.json` `source` |
| `bundle_manifest_sha256` | The bundle's `BUNDLE-MANIFEST` file (`9f4dea1a77e1` for -3) | `builds/<bundle>.json`; the import marker; the `sc-import` journal line |

## The design

```mermaid
flowchart TB
  subgraph RUN["What this story builds (PXE VM, lab tools container)"]
    PB["gate1_trace.yml<br/>plain reads only"]
    TC["trace_chain.py<br/>reads: plans the next reads<br/>check: one line per link"]
    OUT[("/work/.gate1/&lt;stamp&gt;/<br/>fact files + .status")]
    PB -- "facts so far" --> TC
    TC -- "read list (JSON)" --> PB
    PB -- "saves" --> OUT
    TC -- "reads" --> OUT
  end
  subgraph TGT["Target A"]
    P1["L1 tgta-pilot01<br/>file sha256 = rpm FILEDIGEST<br/>header, payload, INSTALLTIME"]
    ST["L2 target store raw-hosted<br/>repos/B/catalog/Packages/file<br/>download: same header + payload; sha256 = F"]
    IM["L3 tgta-import01<br/>journal + runs log: F loaded<br/>B = current at install time"]
    P2["B1 tgta-pilot02<br/>bootc booted digest D"]
    RG["B2 target registry<br/>manifest at D hashes to D"]
  end
  subgraph VET["Vetting enclave"]
    LK["L4 / B4 release builds/B.json, lock at C<br/>resolved.yaml = lock at C; holds F and D"]
    MR["L5 / B5 manifests<br/>first commit whose lock holds F (or D)<br/>its MR; the MR that added the product"]
    VR["L6 / B6 vetting record<br/>bundle copy = approved-raw copy<br/>= vetting branch copy + approval"]
    AQ["L7 / B7 acquisition record<br/>quarantine drop, hash on SHA256SUMS"]
    KY["L8 / B8 key<br/>fingerprint or key sha256 = catalog pin"]
  end
  P1 --> ST --> IM --> LK --> MR
  LK --> VR --> AQ --> KY
  P2 --> RG --> IM
  PB -. "reads" .-> TGT
  PB -. "reads (token, no_log)" .-> VET
```

Each solid arrow is one comparison. The value on the left must equal a value on the right. The dotted arrows are the playbook's reads.

### How it runs

```mermaid
sequenceDiagram
  participant L as localhost (PXE VM)
  participant I as tgta-import01
  participant P as tgta-pilot01 / 02
  participant V as vet-git01, vet-store01
  L->>L: window check, make folder, "before" snapshot
  L->>I: idle check; journal, markers, runs logs, alias files
  L->>P: L1 reads; key file hash; bootc status
  L->>L: trace_chain.py reads bundles, then store
  L->>P: download candidates into mktemp -d, rpm -qp, rpm -Kv; skopeo hash
  L->>V: trace_chain.py reads chain, commits, history, records, mrs
  L->>L: trace_chain.py check; "after" snapshot; compare
```

- **Run:** `lab/run-tools.sh ansible-playbook lab/playbooks/gate1_trace.yml -e trace_file=/usr/sbin/nginx`, from the PXE VM. The bootc chain runs unless `-e trace_bootc=false`.
- **Where facts go:** `/work/.gate1/<stamp>/` in the lab copy (`trace_out`), never the repo.
- **Who decides what to read:** the helper, not the playbook. `trace_chain.py reads <facts_dir> <stage>` prints a JSON list of reads for one stage. A shared task file, `tasks/gate1_fetch.yml`, runs them. Then the playbook holds no chain logic, and every rule has a unit test.
- **Stages:** `bundles`, `store`, `chain`, `commits`, `history`, `records` and `mrs`, in that order. Each stage uses facts the earlier ones saved. `mrs` is last because an MR's number comes from the `records` stage's commit reads.
- **A read spec:** `{"save": <path under trace_out>, "source": "target-raw" | "gitlab" | "vet-raw" | "pilot-download", "path": <path>, "missing_ok": <bool>}`. The helper refuses a `save` that leaves the folder.
- **What a read saves:** the body, plus `<save>.status` with the HTTP status. A 404 with `missing_ok` is a fact, not a fault.
- **Accounts:** target-raw reads are anonymous, and they work. GitLab reads use vet-git01's existing API token (Call 2a). Vetting-store reads use the Nexus admin through `caddy-nexus`, as P1-F2-S7 does. Every task that sends one has `no_log: true`. No token goes in a URL.
- **Output:** `trace_chain.py check <facts_dir> [--no-bootc]` prints one line per link, then a summary. Example: `PASS L3 import  target-a-2026.11-3 (by time: current at install 07:30:38Z)  [journalctl -t sc-import; runs/…json]`.
- **Summary line:** `TRACE OK 16/16 links  unsigned chain (Phase 1)`, or `TRACE FAILED …`. Exit 0, 2 if a link fails, or 1 on a fault, such as a read that failed.
- **A failed L1** makes every later stage plan no reads. The playbook still runs `check`, which prints the L1 failure and exits 2.
- **In production,** L1 to L4 and L6 could run inside the target from the bundle's own copies. L5, L7 and L8 need read access to the vetting enclave (Call 4).

### The links, for the RPM

The walk starts from a file, not a package name. That mirrors an auditor's question: "where did this binary come from?" The bundle holds both the patched nginx-core and the older one (`.1.alma.3`). So a walk that picked the RPM by name could land on the wrong file.

| Link | Shown by | Must hold |
|---|---|---|
| L1 host | `sha256sum /usr/sbin/nginx`; `rpm -qf`; `rpm -q --qf '[%{FILENAMES} %{FILEDIGESTS}\n]'`; `rpm -V`; `rpm -q --qf '%{SHA256HEADER} %{PAYLOADDIGEST} %{INSTALLTIME} %{SIGPGP:pgpsig}'` | The file is owned by one package. Its hash equals rpm's FILEDIGEST for that path. `rpm -V` is clean for the package. INSTALLTIME is read as an integer. |
| L2 store | Candidate paths from each imported bundle's `bundle-manifest.json`, by file name. On tgta-pilot01, `curl` each into a `mktemp -d` folder; `sha256sum`; `rpm -qp --qf` the same tags; `rpm -Kv` | Only a candidate whose header digest, payload digest and FILEDIGEST for the path all equal the installed package's counts. Its sha256 is F, and it equals the `sha256` that `bundle-manifest.json` gives for that file. `rpm -Kv` is OK. The name is only a lookup. |
| L3 import | `journalctl -t sc-import -o cat`; `imported/<B>.json`; `runs/<B>-<stamp>.json` (root, mode 0600, read with `become`); `bundles/<B>/BUNDLE-MANIFEST` | B is the bundle `current` pointed at when the package was installed (see below). B's successful runs log has an `op: raw` intent with `sha256` F and a `done` line for the same path. `sha256(BUNDLE-MANIFEST)` equals the journal's and the marker's `bundle_manifest_sha256`. BUNDLE-MANIFEST lists F. |
| L4 bundle and lock | `builds/<B>.json` on release's `builds` branch; `bundles/<B>/bundle-manifest.json` and `resolved.yaml`; the lock and `manifests/target-a.yaml` at commit C | `state` is `sealed`. Its `bundle_manifest_sha256` equals L3's. Its `lock_commit` C equals `source.lock_commit`. The `resolved.yaml` hash is on BUNDLE-MANIFEST, equals `source.lock_sha256`, and equals the lock at C. The lock has F, with `drop` and `record`. `system_manifest_sha256` matches in three places: the lock, `source`, and `target-a.yaml` at C. |
| L5 manifest MRs | `GET …/repository/commits?ref_name=C&per_page=100`; the lock and `target-a.yaml` at each listed commit; `GET …/commits/:sha/merge_requests`; the MR; `…/merge_requests/:iid/approvals` | The oldest listed commit whose lock holds F belongs to a merged MR into `main`. That MR's merge or squash commit is among C's ancestors. The same holds for the oldest commit whose `target-a.yaml` lists the product. Prints each MR's link, author, merger, merge time, pipeline and approvals. |
| L6 vetting | `bundles/<B>/vetting/<F>.json`; approved-raw at the lock's `record` path; bundles `vetting` branch `records/sha256/<F[:2]>/<F>/<drop>/<path-hash>.json` | The bundle copy's hash is on BUNDLE-MANIFEST. The approved copy equals the bundle copy. The approved copy minus `approval` equals the vetting-branch copy. `subject.sha256` is F, `verdict` is `passed`, and `drop` equals the lock's. Prints the decision, the finding counts and the approver. |
| L7 acquisition | quarantine-raw `drops/<drop>/<record_path>` and `drops/<drop>/SHA256SUMS` | The record's hash is on the `SHA256SUMS` line for `record_path`. `digest` is `sha256:F`. `SHA256SUMS` also lists F for `subject.drop_path`. `product_id` matches the vetting record's. Prints `source_url`, `acquired_at`, `nevra` and the job. |
| L8 key | The acquisition record's `verification`; `catalog/entries/<product>.yaml` at the **vetting** record's `catalog_commit`; L2's `rpm -Kv`; L1's SIGPGP; the pilot's key file named by `gpgkey` in `target-a.repo` | `method` is `gpg` or `repo-metadata`, and `result` is `verified`. The fingerprint equals the catalog's `gpg_fingerprint`. `key_id` is its last 8 hex digits. `rpm -Kv` names the same key id. The installed SIGPGP key id is the fingerprint's last 16 hex digits. The pilot key file's sha256 equals the lock's `gpg_key.sha256`. |

Notes on the RPM links:
- **L2's path** is `raw-hosted/repos/<B>/<catalog>/Packages/<file>`. The walk builds it from `bundle-manifest.json` `entries[].files[].bundle_path`, by putting the bundle name after `repos/`. The store can't be listed without a login, and it doesn't need to be.
- **L3's bundle choice is by time.** dnf keeps no record of the bundle path; the repo file names `repos/current/`. So the walk takes the last journal line with `result: imported` and `alias_changed: true` that finished before INSTALLTIME. That is the bundle `current` pointed at during the install. The output says "by time" on this line, and names any later bundle that also holds F. The alias files (`alias.caddy.prev`, `alias.caddy`) are printed as a note, not checked.
- **The runs log for B** is the one whose stamp matches the journal line's `started`. For example, `target-a-2026.11-3-20261130T060233635488Z.json` matches `2026-11-30T06:02:33Z`. Earlier failed runs have their own logs.
- **L4's commit C can be an unrelated merge.** For -3, C is `237a40e1`, the merge of MR !17. So L5 never uses C's own MR.
- **L5 can't search.** The API has no `-S`, and `?path=` hides merge commits. So the walk lists C's ancestors and reads the lock at each one. That is a few dozen reads. A full page of 100 commits is a fault, not a guess. A 404 for the lock means "not created yet".
- **Missing approvals are a note, not a FAIL.** MR !15 was merged with none. The walk prints "approvals: none recorded". Phase 1 never required them.
- **`from_repo`** (`target-a-almalinux-10-appstream`) is a repo name. It is printed, never treated as a link.
- **L8 reads the vetting record's `catalog_commit`** (`f5ec0ede`). The acquisition record's `catalog_commit` (`0a200097`) is a DMZ commit. The vetting enclave doesn't have it.

### The links, for the bootc image (Call 1)

| Link | Shown by | Must hold |
|---|---|---|
| B1 host | `bootc status --json` on tgta-pilot02 | `.status.booted.image.imageDigest` is D. The image ref's host is the target registry `10.77.0.140:5000`. The ref is the tag `:stable`, and the output says so. |
| B2 store | `skopeo inspect --raw --no-creds docker://10.77.0.140:5000/almalinux-bootc-10.3@D \| sha256sum`, on tgta-pilot02 | The bytes hash to D. They are the 10739-byte linux/amd64 manifest. The target holds no index. The tag's hash is printed as a note. |
| B3 import | The same journal, and the runs logs | BI, the image's bundle, is the first imported bundle whose successful runs log has an `op: image` line with digest D and an `op: tag` line for D. The output says "by time: first bundle to load D". For -3, the `stable` tag line has `old: null`. |
| B4 lock | The lock at BI's lock commit CI | An `images[]` entry has `digest` D, `platform` `linux/amd64`, a `drop` and a `record`. There is no `index_digest`. |
| B5 MRs | As L5, for D, among CI's ancestors | The oldest commit whose lock holds D belongs to a merged MR into `main`, whose merge commit is among CI's ancestors. For -3 that is `3e7e6bc5`, MR !15. The product-line check is L5's alone. |
| B6 vetting | As L6, keyed by D | Three equal copies, as in L6. `subject` has `kind: image`, `platform: linux/amd64` and `sha256` D. `catalog_match.value` is the index digest. |
| B7 acquisition | quarantine-raw `drops/drop-20261126-180-oci/records/oci/…json` and that drop's `SHA256SUMS` | The record's hash is on `SHA256SUMS`. `content[]` has D for `linux/amd64`. Its `digest` and the digest in `source_url` are the index, and equal B6's `catalog_match.value`. |
| B8 key | The record's `verification`; `catalog/entries/almalinux-bootc-10.3.yaml` at B6's `catalog_commit`; `SHA256SUMS` | `method` is `cosign-key`, and `result` is `verified`. `key_sha256` equals the catalog's `cosign_key_sha256`. It also equals the `SHA256SUMS` line for `evidence/oci/<name>/cosign.pub`. `signed_digest` is the index digest. |

Revision 1 said there was no B8. That was wrong: the vendor signs its bootc index with cosign, and acquisition checked it. B8 is the same kind of hash match as L8.

The image's archive files in BUNDLE-MANIFEST carry only D's first 16 digits in their names. Their own hashes differ per bundle. So B3 relies on the runs log, which names D in full.

## Interfaces

**Offered:**

| What | Shape | For |
|---|---|---|
| `lab/playbooks/gate1_trace.yml` | Read-only. Vars `trace_file` (required), `trace_bootc` (default true), `trace_out` (default `/work/.gate1/<stamp>`). Writes only under `trace_out`, and one `mktemp -d` on tgta-pilot01, removed in `always:` | Joe, auditors, Phase 2 regression |
| `lab/playbooks/tasks/gate1_fetch.yml` | Runs one stage's read list. Inputs `__reads`, `__out` | `gate1_trace.yml` only |
| `lab/playbooks/files/trace_chain.py` | `reads(facts_dir, stage) -> list[dict]`; `check(facts_dir, bootc=True) -> list[Link]`; `Link(id, name, ok, shown_by, detail)`; `Fault`. CLI `reads` and `check` | P2-F6, which can rerun it with signatures |
| `docs/runbooks/gate-1-trace.md` | Each link's command by hand | Auditors |
| Draft Phase 2 stories | In the vault's [Phase 2 Trust](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/Phase%202%20Trust.md) note, marked draft | Joe, at Gate 1 |

**Facts this story relies on.** Revision 1 listed these as assumptions. Task 1 checked each one live on 2026-11-30. The sources are files in `.superpowers/sdd/2026-11-27-p1-f8-s4-gate-1-walk/gate-reads/`.

| Owner | Fact | Source |
|---|---|---|
| **P1-F8-S1** | `/usr/sbin/nginx` belongs to `nginx-core-…16.el10_3.3.alma.1`, installed by `ALSA-2026:100744` at 07:30:38 UTC. `from_repo` is `target-a-almalinux-10-appstream`. Each repo in `/etc/yum.repos.d/target-a.repo` has `baseurl …/repos/current/<catalog>/` and a local `gpgkey=file://…` | `host-reads/pilot01.txt` |
| **P1-F8-S1** | The appstream key file's sha256 equals the lock's `gpg_key.sha256` (`de57c3c0a2dc`) | `host-reads/pilot01.txt`; `gitlab/manifests-lock-at-237a40e1.yaml` |
| **P1-F8-S3** | tgta-pilot02 boots D from `10.77.0.140:5000/almalinux-bootc-10.3:stable`. The rollback slot holds the old digest `32d6ada8…` | `host-reads/pilot02.txt` |
| **P1-F8-S3** | The target registry's manifest at D hashes to D. It is a platform manifest, not an index | `host-reads/pilot02-inspect.txt` |
| **P1-F7-S2** | The journal has one JSON line per run, with `bundle, manifest_sha256, result, alias_changed, started, finished`. Results include `refused`, `failed` and `already-imported`, and test bundle `target-a-2000.01-1` | `host-reads/import01.txt` |
| **P1-F7-S2** | `imported/<B>.json` has `bundle, manifest_sha256, result, counts, finished` | `host-reads/import01.txt` |
| **P1-F7-S2** | `runs/<B>-<stamp>.json` is JSON lines, root 0600. Raw lines: `{bundle_path, op: raw, path, sha256, state: intent}` then `{asset_id, op: raw, path, state: done}`. Image lines: `{digest, op: image, repo, state: intent, tag}`. Tag lines: `{digest, old, op: tag, tag}`, then a `done` line with `component_id` | `host-reads/import01-nginx.txt` |
| **P1-F7-S2** | Store paths `raw-hosted/repos/<B>/<catalog>/Packages/<file>` and `raw-hosted/bundles/<B>/…`. Anonymous GET works; anonymous search returns nothing | `host-reads/store-rpm.txt`, `host-reads/import01-nginx.txt` |
| **P1-F6-S2** | BUNDLE-MANIFEST lines are `<sha256>  <path>`. It lists `resolved.yaml`, `bundle-manifest.json` and `vetting/<sha256>.json` | `target-a-2026.11-3/BUNDLE-MANIFEST` |
| **P1-F6-S2** | `bundle-manifest.json` has `source{approved_index_commit, catalog_commit, lock_commit, lock_sha256, manifest_sha256, system}` and `entries[].files[]{bundle_path, record, sha256}` | `target-a-2026.11-3/bundle-manifest.json` |
| **P1-F6-S2** | `builds/<B>.json` on release's `builds` branch has `bundle, created, lock_commit, manifest_sha256, pipeline_url, state, target, total_bytes` | `gitlab/release-builds-target-a-2026.11-3.json` |
| **P1-F1-S8** | The lock has `schema_version, system, manifest_sha256, catalog_commit, approved_index_commit, entries[]`. RPM files carry `name, version, sha256, size, store, drop, record`. Image entries carry `ref, version, platform, digest, size, store, drop, record`, with no `index_digest`. Entries carry `gpg_key{sha256, store}` | `gitlab/manifests-lock-at-3e7e6bc5.yaml` |
| **P1-F1-S8** | The lock first held F and D at `3e7e6bc5`, MR !15. Its parent `527efe0f` has no lock (404). The bundle's `lock_commit` is an unrelated merge | `gitlab/manifests-lock-history.json`, `gitlab/manifests-mr-15.json`, `gitlab/manifests-lock-at-527efe0f.txt` |
| **P1-F5-S1** | The approved record at approved-raw's lock `record` path, with `approval{approved_at, approved_by, environment}`. It equals the bundle's copy | `nexus/approved-raw-record.json`, `vetting/bundle3-<F>.json` |
| **P1-F5-S1** | Quarantine-raw keeps each drop's `records/` and `SHA256SUMS` after promotion. Only the content copy is gone (404) | `nexus/quarantine-SHA256SUMS.txt`, `misc/quarantine-content-status.txt` |
| **P1-F4-S4** | The vetting-branch record at `records/sha256/<F[:2]>/<F>/<drop>/<path-hash>.json` equals the approved copy minus `approval`. The path-hash comes from the lock's `record`; nobody recomputes it | `nexus/bundles-vetting-branch-record.json`, `gitlab/bundles-vetting-tree-F.json` |
| **P1-F2** | The acquisition record has `product_id, source_url, nevra, acquired_at, digest, verification{method, result, key_fingerprint, key_id}, repo_metadata, catalog_commit, job, drop_path`. The image record adds `content[]` and cosign `verification{key_sha256, signed_digest}` | `nexus/quarantine-acquisition-record.json`, `image/quarantine-acquisition-record.json` |
| **Catalog** | `catalog/entries/<product>.yaml` has `verification{method, gpg_fingerprint, gpg_key_url}` (RPM) or `verification{method, cosign_key_url, cosign_key_sha256}` (image) | `gitlab/catalog-almalinux-10-appstream-at-f5ec0ede.yaml`, `image/catalog-almalinux-bootc-10.3.yaml` |

## Acceptance criteria

1. **The RPM chain.** `gate1_trace.yml` prints PASS for L1 to L8 for `/usr/sbin/nginx` on tgta-pilot01. Each line names the command or file that showed it. L3's line says "by time". (Story AC1.)
2. **The bootc chain.** It prints PASS for B1 to B8 for tgta-pilot02's booted image (Call 1). With the RPM chain, that is 16 PASS lines.
3. **A broken link is caught.** Unit tests: each link fails alone when its compared value changes by one character. A live run with `trace_file=/etc/hostname` fails at L1 ("not owned by any package") and runs no later reads.
4. **Read-only.** A unit test checks every task in `gate1_trace.yml` against an allow-list of read commands and GET reads. A live check compares, before and after, the target store's asset list and the branch heads of manifests `main`, release `builds`, bundles `vetting`, `main` and `drops`, and catalog `main`.
5. **The runbook.** `docs/runbooks/gate-1-trace.md` gives every link's command by hand, with what to compare. Claude, following only the runbook, walks L1 to L8 once by hand, and the values match the playbook's. (Story AC2.)
6. **As built.** `cross-enclave-architecture.md` has a short "Phase 1 as built" section that links the as-built pages. It names where the lab differs from the design. (Story AC3.)
7. **Two risks marked.** "RHEL as static repos": proven for `dnf updateinfo` and advisories; module streams don't apply to EL10. "oc-mirror from the approved registry": proven by P1-F6-S4 and P1-F8-S5. (Story AC4.)
8. **Gate 1 and Phase 2.** A draft change-log entry and draft Phase 2 stories are in the vault for Joe. Gate 1 is declared only when Joe says so. (Story AC5, Call 3.)
9. **Screenshots** (story AC6): the trace output, the MR !15 page, and the vetting record in the GitLab file view. No secrets visible.
10. **Design and plan in Obsidian** (story AC7): this spec and its plan, copied by `sync_to_vault.py`.
11. **As-built page.** `docs/as-built/09-pilots-and-gate-1.md` gains an S4 section, and `check_pages.py` passes.

## Live proof

1. Run `gate1_trace.yml`. Expected: 16 PASS lines and `TRACE OK 16/16 links  unsigned chain (Phase 1)` (AC1, AC2).
2. Run it with `trace_file=/etc/hostname`. Expected: FAIL at L1 and exit 2 (AC3).
3. Before and after each run, record the store's asset list and the eight branch heads. Expected: no change (AC4).
4. Walk L1 to L8 by hand, following only the runbook. Expected: the same values as the playbook (AC5).
5. Take the screenshots (AC9).

## Cost

- **Build:** about a day. Task 1 already read the shapes. The helper has 16 checks and a read planner.
- **Run:** under five minutes. It downloads two copies of one RPM (one per bundle that lists the name) and reads about 60 small files and API pages. The largest reads are the lock (68 KB, once per commit) and the image vetting record (107 KB).
- **Disk and memory:** a few megabytes under `/work/.gate1/`. No new service.

## Risks

1. **Acquisition records are gone after promotion.** *Checked, did not happen.* Both drops still have `records/` and `SHA256SUMS`. Only the content copy is gone, as designed. If a later change deletes them, L7 fails and names the path.
2. **The lock commit isn't an MR's commit.** *Checked, did not happen.* The first commit with F, `3e7e6bc5`, belongs to MR !15. But the bundle's `lock_commit` can be a merge of an unrelated MR. So L5 never starts from it.
3. **A record shape differs from its design.** *It happened, and this revision handles it.* The changes: L3's bundle choice, L5's search, the two `manifest_sha256` meanings, the catalog commit for L8, the missing `index_digest`, and B8.
4. **Two bundles hold the same RPM.** Bundles -3 and -4 both hold F, so no hash says which one served the install. L3 takes the bundle `current` pointed at when the package was installed. The output says this one link is by time. dnf keeps no bundle path. Phase 2 could fix that with a pilot repo that names the bundle, not `current`.
5. **An auditor reads "PASS" as "signed".** Phase 1 records are unsigned. *Mitigation:* the summary line says "unsigned chain (Phase 1)". The runbook says plainly what Phase 2 adds.
6. **An auditor sees Critical findings in the nginx record.** The vetting record lists 5 Critical and 12 High findings, each marked `fix: fixed`. A person approved it, which is why `decision.result` is `approval`. Read alone, that looks alarming. *Mitigation:* L6 prints the counts and the approver. The runbook explains what the fields mean, after Task 7 checks them against the advisory's CVE list.

## Calls for Joe

All four were answered on 2026-11-27 (batch #103). The answers stand.

1. **Also walk the bootc image?** **(a) Yes, as a second chain.**
   - Decision P.6 says Gate 1 proves both pilots. The image chain has a different shape, with digests and an index.
   - Revision 2 adds B8 inside this call. B8 is the same kind of hash match as L8, and costs about an hour.
2. **Which account reads GitLab for the walk?** **(a) vet-git01's existing API token on the PXE VM.**
   - It adds nothing to build. Production should use a Reporter-only auditor account; that is a draft Phase 2 story.
3. **How is Gate 1 declared?** **(a) Claude drafts the change-log entry and the Phase 2 stories; Joe reviews and declares.**
   - The gate is Joe's decision. The Phase 2 stories shape months of work.
   - The goal of 2026-11-27 lets Claude run the read-only live walk without a fresh go-ahead. Gate 1 itself stays a draft.
4. **Where does Phase 2 carry the acquisition record?** **(a) A draft P2-F6 story: the bundle carries each file's acquisition record.**
   - Today, L5, L7 and L8 need the vetting enclave. A target-side auditor can't reach it in production.

## Claude's calls

- **Start from a file, not a package.** An auditor holds a binary and asks where it came from.
- **Match the RPM by header and payload digest,** not by name. The bundle holds two nginx-core builds. The digests can't collide; the names can.
- **Let the helper plan the reads.** The playbook only runs read lists. Then every rule, including "which bundle" and "which commit", has a unit test.
- **Find the first commit with F by reading the lock at each commit.** The API can't search, and the bundle's lock commit can belong to an unrelated MR.
- **Pick L3's bundle by what `current` pointed at during the install,** and say it is by time. It is the only link that can't be a hash.
- **Read the catalog at the vetting record's commit.** The acquisition record's commit lives only in the DMZ.
- **Check that the import is idle without taking its lock.** `lslocks` and `podman ps` only look. `flock -n` would hold the lock for a moment.
- **Missing MR approvals are a note, not a FAIL.** Phase 1 never required them. Phase 2's protected-branch work can.
- **Mark the module-stream risk "not applicable on EL10".** That is what P1-F8-S1 found. It is not a pass.
