---
type: Spec
description: "P1-F8-S4 design, first version (2026-11-27). Replaced by revision 2."
story: P1-F8-S4
issue: 183
status: superseded
created: 2026-11-27
---
> **Superseded** by [2026-11-30-p1-f8-s4-gate-1-walk-design.md](2026-11-30-p1-f8-s4-gate-1-walk-design.md) (revision 2). Kept for history.

# P1-F8-S4: Gate 1 walk-through (design)

- **Story:** P1-F8-S4, "Gate 1 walk-through". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S4.
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:** P1-F8-S1 dnf pilot and P1-F8-S3 bootc pilot (this group, G7); P1-F7-S2 import station (G6); P1-F6-S2 full bundle and P1-F1-S8 manifest bot (G5); P1-F5-S1 approved store (G4); P1-F4-S4 vetting record (branch `87-…`); P1-F2 acquire records (merged). All except P1-F2 are designed or in flight, not merged.

## Goal and why

The story: "As an auditor, I want to walk one installed file back to its vendor, so that the traceability chain is shown to work and isn't only claimed."

Phase 1 writes a record at every step. Nobody has yet followed one file through all of them. This story does that once, for the nginx binary S1 patched on tgta-pilot01. Each link is a hash or a commit that must match the next one. A name match alone is not a link.

The walk writes nothing new into the chain. It reads records that already exist. If a link can't be shown from them, that is a finding, and the fix goes to the story that owns the record.

This story also closes Phase 1. It updates the architecture doc "as built", marks two of its risks, and drafts the Phase 2 stories for Joe.

## What's in and out

**In:**
- A read-only playbook, `gate1_trace.yml`, that gathers each link's facts with plain commands.
- A small helper, `trace_chain.py`, that checks each link against the next and prints one line per link.
- The same walk for the bootc pilot's booted image, as a shorter second chain (Call 1).
- A runbook giving each link's command by hand, so an auditor can walk it without the playbook.
- The close-out docs: "as built" in `cross-enclave-architecture.md`, two risks marked, a draft Gate 1 change-log entry, and draft Phase 2 stories.

**Out:**
- Any new record, signature or field. Signing the chain is Phase 2 (P2-F3, P2-F5).
- Fixing a broken link. The walk reports it; the owning story fixes it.
- Walking every file. One RPM and one image are enough to show the chain works.
- An auditor account in GitLab (Call 2).
- Declaring Gate 1. Only Joe does that (Call 3).

**Anti-goals.** Any of these fails the story:
- **A link shown by name or version only.** Every link must match a hash, a digest or a commit.
- **A step that writes to a store, a repo or a host.** The walk is read-only, outside its own output folder.
- **A token or password in the output,** the runbook or a screenshot.

## The design

```mermaid
flowchart RL
  subgraph TGT["Target A"]
    H["L1 tgta-pilot01<br/>/usr/sbin/nginx sha256 = rpm file digest<br/>installed header = store RPM header"]
    S["L2 tgta-import01 store<br/>repos/&lt;bundle&gt;/appstream/…rpm<br/>sha256 = F"]
    I["L3 import record<br/>journal sc-import: bundle B, manifest_sha256 M<br/>sha256(BUNDLE-MANIFEST) = M, lists F"]
  end
  subgraph VET["Vetting enclave"]
    R["L4 release builds/B.json: lock commit C<br/>manifests C: resolved.yaml = bundle copy, entry sha256 F"]
    MR["L5 manifests MRs<br/>the MR that pinned F; the MR that added the product"]
    V["L6 vetting record<br/>bundle vetting/F.json = approved-raw record<br/>= bundles vetting branch records/sha256/F[:2]/F/drop/, plus approval"]
    A["L7 acquisition record<br/>quarantine-raw drops/drop/record_path<br/>source_url, acquired_at, verification; digest = F"]
    K["L8 key<br/>verification.key_fingerprint = catalog pin<br/>rpm -K on F: same key"]
  end
  H --> S --> I --> R --> MR
  R --> V --> A --> K
```

Each arrow is one comparison. The left box's value must equal a value in the right box.

### The links, for the RPM

The walk starts from a file, not a package name. That mirrors an auditor's question: "where did this binary come from?"

| Link | Shown by | Must hold |
|---|---|---|
| L1 host | `sha256sum /usr/sbin/nginx`; `rpm -qf`; `rpm -q --qf '[%{FILENAMES} %{FILEDIGESTS}\n]'`; `rpm -V`; `dnf repoquery --installed --qf '%{from_repo}'` | The file's hash equals rpm's digest for it. `rpm -V` is clean. `from_repo` is a `target-a-*` repo. |
| L2 store | `curl` the RPM from the fixed path `raw-hosted/repos/<bundle>/<repo>/`, then `sha256sum` (F); `rpm -qp --qf '%{SHA256HEADER} %{PAYLOADDIGEST}'` | The store file's header and payload digests equal the installed package's. So F is the exact file installed. |
| L3 import | `journalctl -t sc-import -o cat` (or `/var/lib/sc-import/imported/<bundle>.json`); `sha256sum` of `raw-hosted/bundles/<bundle>/BUNDLE-MANIFEST` | `result: imported`, bundle B, `manifest_sha256` M. The manifest's hash is M. It has a line with F and the RPM's bundle path. |
| L4 bundle and lock | `bundle-manifest.json`; `resolved.yaml` from `raw-hosted/bundles/<bundle>/`; `builds/<bundle>.json` on release's `builds` branch; `git show C:lockfiles/target-a.resolved.yaml` | The bundle's `resolved.yaml` is in `BUNDLE-MANIFEST`, and its hash equals the file at commit C. It has an entry with sha256 F. |
| L5 manifest MRs | `git log -S <F> --format=%H -- lockfiles/target-a.resolved.yaml` (oldest); `GET /projects/:id/repository/commits/:sha/merge_requests`; the same for the product's line in `manifests/target-a.yaml` | Each commit belongs to a merged MR. The walk prints the MR's link, author, merger and merge time. |
| L6 vetting | The bundle's `vetting/<F>.json`; the record on approved-raw at the lock entry's `record` path; `records/sha256/<F[:2]>/<F>/<drop>/` on the bundles `vetting` branch | All three have `subject.sha256` F and `verdict: passed`. The bundle copy equals the approved copy. The approved copy equals the vetting-branch record plus `approval`. |
| L7 acquisition | quarantine-raw `drops/<drop>/<record_path>`, using `drop` and `record_path` from L6; that drop's `SHA256SUMS` | `digest` is `sha256:F`. The record's own hash is on its `SHA256SUMS` line. The walk prints `source_url`, `acquired_at` and `verification`. |
| L8 key | `verification.key_fingerprint` (or `repo_metadata.signature: pinned-key`); the catalog entry at `catalog_commit`; `rpm -K` and `rpm -qp --qf '%{SIGPGP:pgpsig}'` on F | The fingerprint equals the catalog's `verification.gpg_fingerprint`. The RPM's signing key ID belongs to that key. |

L7's `SHA256SUMS` check matters. It shows the record is the one that crossed into the vetting enclave, not one rebuilt later.

L8 accepts either RPM method the acquisition schema allows. With `gpg`, the record names the fingerprint. With `repo-metadata`, it names `pinned-key` for the signed `repomd.xml`. The walk prints which one it found.

### The links, for the bootc image (Call 1)

| Link | Must hold |
|---|---|
| B1 host | `bootc status --json` on tgta-pilot02: the booted image's digest D, from `10.77.0.140:5000`. |
| B2 store | `skopeo inspect --raw` of the image at D hashes to D. |
| B3 import, B4 lock, B5 MRs | As L3 to L5. The lock's image entry has `digest` D; `BUNDLE-MANIFEST` lists the image's files. |
| B6 vetting | The vetting record for the image subject, with platform `linux/amd64`, has verdict `passed`. |
| B7 acquisition | `source_url` is `docker://…@sha256:<index>`, and the lock entry's `index_digest` equals it. The record's `content` lists D. *Changed by P1-F5-S1 (2026-11-29): there is no `index_digest`. Image entries carry `platform` and the platform manifest `sha256`. Check the platform digest D here instead.* |

There is no B8. The vendor bootc image is not signed, so its pinned digest is the only check. The walk prints the record's `verification.result` as it is.

### How it runs

- `lab/run-tools.sh ansible-playbook lab/playbooks/gate1_trace.yml` from the PXE VM. It needs `-e trace_file=/usr/sbin/nginx`. The bootc chain runs unless `-e trace_bootc=false`.
- Facts go to `/work/.gate1/<stamp>/` in the lab copy, never the repo. The PXE VM can read both enclaves in the lab. In production, links L1 to L4 and L6 can run inside the target from the bundle's own copies. L5, L7 and L8 need read access to the vetting enclave.
- `trace_chain.py` reads the facts folder and prints one line per link: `PASS L3 import  bundle target-a-2026.12-1, manifest 4f1c…`, with the command that showed it.
- It ends with one summary line and exits non-zero if any link fails.
- GitLab reads use vet-git01's existing API token. Nexus reads use the admin through `caddy-nexus`, as P1-F2-S7 does. Every task that sends one is `no_log: true`.

## Interfaces

**Offered:**

| What | Shape | For |
|---|---|---|
| `lab/playbooks/gate1_trace.yml` | Read-only. Vars `trace_file`, `trace_bootc`. Writes only `/work/.gate1/<stamp>/` | Joe, auditors, Phase 2 regression |
| `lab/playbooks/files/trace_chain.py` | `check(facts_dir) -> list[Link]`; `Link(id, name, ok, shown_by, detail)`; CLI prints one line per link | P2-F6, which can rerun it with signatures |
| `docs/runbooks/gate-1-trace.md` | Each link's command by hand | Auditors |
| Draft Phase 2 stories | In the vault's [Phase 2 Trust](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/Phase%202%20Trust.md) note, marked draft | Joe, at Gate 1 |

**Assumed:**

| Owner | What this story assumes |
|---|---|
| **P1-F8-S1 (G7)** | nginx was patched on tgta-pilot01 from `target-a-appstream`. Its keys were imported only after the fingerprint check. |
| **P1-F8-S3 (G7)** | tgta-pilot02 is booted from `10.77.0.140:5000` by digest. |
| **P1-F7-S2 (G6)** | The `sc-import` journal line and `/var/lib/sc-import/imported/<bundle>.json`, with `bundle`, `manifest_sha256` and `result`. The fixed repo path `raw-hosted/repos/<bundle>/<repo>/`. The bundle's own files at `raw-hosted/bundles/<bundle>/`. |
| **P1-F6-S2 (G5)** | `BUNDLE-MANIFEST` lists `resolved.yaml` and `bundle-manifest.json`. `vetting/<sha256>.json` holds each file's approved record. `builds/<name>.json` on release's `builds` branch names the lock commit. |
| **P1-F1-S8 (G5)** | `lockfiles/target-a.resolved.yaml` on manifests changes only through merged MRs. Each RPM entry carries `sha256`, `drop` and `record`. Image entries carry `index_digest` and `digest`. *Changed by P1-F5-S1 (2026-11-29): there is no `index_digest`. Image entries carry `platform` and the platform manifest `sha256`.* |
| **P1-F5-S1 (G4)** | The approved record at approved-raw `records/sha256/<hex>/<drop>.<path-hash>.json`, with `approval`. **Quarantine-raw keeps each drop's `records/` and `SHA256SUMS` after promotion.** G4 deletes only the content copy, and its Interfaces now say the `drops/<drop>/` map is kept (batch overview). |
| **P1-F4-S4 (`87-…`)** | Records at `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` on bundles' `vetting` branch, with `subject`, `drop`, `record_path`, `verdict` and `catalog_commit`. |
| **P1-F2 (merged)** | The acquisition record schema: `source_url`, `acquired_at`, `digest`, `verification` with `key_fingerprint`, `repo_metadata`. |

## Acceptance criteria

1. **The RPM chain.** `gate1_trace.yml` prints PASS for L1 to L8 for `/usr/sbin/nginx` on tgta-pilot01. Each line names the command that showed it. (Story AC1.)
2. **The bootc chain.** It prints PASS for B1 to B7 for tgta-pilot02's booted image. (Call 1.)
3. **A broken link is caught.** Unit tests: each link fails alone when its value changes by one character. A live run with `trace_file=/etc/hostname` fails at L1 ("not owned by any package") and stops.
4. **Read-only.** A unit test checks every task in `gate1_trace.yml` is a read command, or writes under `/work/.gate1/` or the pilot's temp folder. A live check compares the store's asset count and the three projects' branch heads before and after.
5. **The runbook.** `docs/runbooks/gate-1-trace.md` gives every link's command by hand, with what to compare. Joe (or Claude, following only the runbook) walks L1 to L8 once by hand. (Story AC2.)
6. **As built.** `cross-enclave-architecture.md` has a short "Phase 1 as built" section that links the as-built pages. It names where the lab differs from the design. (Story AC3.)
7. **Two risks marked.** "RHEL as static repos": proven for `dnf updateinfo` and advisories; module streams don't apply to EL10. "oc-mirror from the approved registry": proven, with S5's and P1-F6-S4's evidence. Or "not proven", with why. (Story AC4.)
8. **Gate 1 and Phase 2.** A draft change-log entry and draft Phase 2 stories are in the vault for Joe. Gate 1 is declared only when Joe says so. (Story AC5, Call 3.)
9. **Screenshots** (story AC6): the trace output, the manifest MR page, and the vetting record in the GitLab file view. No secrets visible.
10. **Design and plan in Obsidian** (story AC7): this spec and its plan, copied by `sync_to_vault.py`.

## Live proof

1. Run `gate1_trace.yml`. Expected: 15 PASS lines and `TRACE OK` (AC1, AC2).
2. Run it with `trace_file=/etc/hostname`. Expected: FAIL at L1 and exit 2 (AC3).
3. Before and after each run, record the store's asset count and the branch heads of manifests, release and bundles. Expected: no change (AC4).
4. Walk L1 to L8 by hand, following only the runbook. Expected: the same values as the playbook (AC5).
5. Take the screenshots (AC9).

## Cost

- **Build:** about half a day. The helper is small. Most of the time is checking each other group's record shape at Task 1.
- **Run:** under five minutes. It downloads one RPM, two small JSON records and two manifests.
- **Disk and memory:** a few megabytes under `/work/.gate1/`. No new service.

## Risks

1. **Acquisition records are gone after promotion.** G4 deletes the quarantine copy of content, and says it keeps the drop's map. If the merged code removes `records/` anyway, L7 can't be shown. *Mitigation:* Task 1 checks. If they are deleted, the walk stops at L6 and reports it to G4. Phase 2 should carry the acquisition record in the bundle.
2. **The lock commit isn't an MR's commit.** If the bot pushes the lock straight to main after a merge, the commits API returns no MR. *Mitigation:* L5 searches the history for the commit that first added F, then for its MR. Task 1 checks the bot's flow.
3. **A record shape differs from its design.** Six groups' designs feed this walk. *Mitigation:* Task 1 reads one real record of each kind before any code is written.
4. **nginx was patched again by a later bundle.** Then L3's newest import isn't the one that brought the file. *Mitigation:* L3 picks the import whose `BUNDLE-MANIFEST` lists F, not the newest.
5. **An auditor reads "PASS" as "signed".** Phase 1 records are unsigned. *Mitigation:* the summary line says "unsigned chain (Phase 1)". The runbook says plainly what Phase 2 adds.

## Calls for Joe

1. **Also walk the bootc image?**
   - (a) Yes, as a second, shorter chain (recommended). (b) RPM only, as the story text says.
   - Why: decision P.6 says Gate 1 proves both pilots. The image chain has a different shape, with digests and an index. It costs about an hour.
   - Changes: with (b), AC2 and the B links go.
2. **Which account reads GitLab for the walk?**
   - (a) vet-git01's existing API token on the PXE VM (recommended). (b) A new Reporter-only `auditor` user on manifests, release and bundles.
   - Why: (a) adds nothing to build. (b) proves an auditor needs no write right, but adds a user and a token to manage. Production should have (b); it is noted as a Phase 2 story.
   - Changes: with (b), the plan adds a task to the GitLab playbook and a new secret file on the PXE VM.
3. **How is Gate 1 declared?**
   - (a) Claude drafts the change-log entry and the Phase 2 stories; Joe reviews and declares (recommended). (b) Claude writes both as final when the walk passes.
   - Why: the gate is Joe's decision. The Phase 2 stories shape months of work.
   - Changes: with (b), the plan's last task writes the entry directly.
4. **Where does Phase 2 carry the acquisition record?**
   - (a) Propose a P2-F6 story: the bundle carries each file's acquisition record, so a target can walk the whole chain alone (recommended). (b) Leave it to read access into the vetting enclave.
   - Why: today, L5, L7 and L8 need the vetting enclave. A target-side auditor can't reach it in production.
   - Changes: one more draft story. Nothing in Phase 1.

## Claude's calls

- **Start from a file, not a package.** An auditor holds a binary and asks where it came from.
- **Match the RPM by header and payload digest,** not by name. Two builds can share a NEVRA if a vendor rebuilds; the digests can't.
- **Check facts in a helper, gather them in Ansible.** Then the checks have unit tests, and the playbook stays plain reads.
- **Search the lock's history for F.** The newest lock commit may be a later MR that didn't touch nginx.
- **Mark the module-stream risk "not applicable on EL10".** That is what P1-F8-S1 found. It is not a pass.
