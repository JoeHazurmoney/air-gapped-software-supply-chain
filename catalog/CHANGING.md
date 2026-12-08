# Changing the catalog: work instructions

How to put a **new version of a product** or a **new product** into the catalog, acquire it,
and carry the change into the vetting enclave, where the reviewed catalog and the system
manifests live. Story P1-F1-S7.

**Where you work (P1-F2-S0, plan P.12):** the catalog's working home is the DMZ GitLab,
`supply-chain/catalog` on dmz-git01. You edit a clone of it, and changes merge there by MR.
This repo's `catalog/` holds the seed copy (from 2026-11-22) and the tools' source.

Some steps are manual stand-ins for parts not built yet. Each one says which story replaces it:

| Manual today | Replaced by |
|---|---|
| Acquire by hand on acquire01 | P1-F2, the DMZ acquire pipeline |
| ~~Carry the DMZ catalog's change to the enclave's GitLab as a patch, from Windows~~ | Replaced by P1-F1-S5: the catalog crosses in its own drop, and a job opens the import MR (step 8). The patch stays as a fallback. |
| Acquired content stays on acquire01 | P1-F3, crossing 1 and quarantine |
| Move the manifest's pins by hand (steps 9 and 10) | P1-F1-S8, the manifest bot. Built and live in the lab; no real bump has gone through it yet. |
| Find the new release and edit `candidates.yaml` (steps 1 to 4, for 13 products) | P1-F1-S10, Renovate. It opens the MR and the finishing job measures it. A person still reviews and merges. See [RENOVATE.md](RENOVATE.md). |

## The flow at a glance

```
 DMZ GitLab (dmz-git01)       acquire01 (DMZ)               Vetting enclave GitLab
 ──────────────────────       ───────────────               ──────────────────────
 1 find the release
 2 point sizing at it  ──►    3 re-resolve + measure
 4 edit the entries    ◄──      (measured.json back)
 5 check locally
                              6 acquire + verify
 7 MR, pipeline green, merge                           ──►  8 catalog MR, pipeline green, merge
                                                              vetting starts by itself (P1-F4-S6)
                                                              a person approves what policy holds
                                                              promotion starts the manifest bot
                                                            9 owner: review the bot's MR (pin + lock)
                                                           10 only if the bot made no MR: move the pin by hand
```

Step 3 runs on the PXE VM, not acquire01, because it needs the uplink.

```mermaid
flowchart LR
  M8["8 import MR merges"] --> V["vetting starts by itself"]
  V --> D{"policy decision"}
  D -->|"clean"| P["promotion"]
  D -->|"held"| A["a person approves"]
  A --> P
  P --> BOT["manifest bot<br/>(release project)"]
  BOT --> MR["MR manifest-bot/target:<br/>pin move + lock"]
  MR -->|"9 owner merges"| OK["manifests main"]
  BOT -.->|"no MR"| H["10 move the pin by hand"]
```

Who does what, in the PoC: the **catalog maintainer** does steps 1–8, and the **system owner**
(target A's, for `target-a.yaml`) does steps 9 and 10. The owner also approves what policy holds
for a person. In the lab both are you.

**What is proven, and what is not.** The bot, its checks and its link from promotion are live in the
lab (P1-F1-S8). No real bump has gone through it yet. So steps 9 and 10 below keep the hand route as
the fallback, and "vetting, promotion and the bot run on their own" is not yet a claim this page can make.
Until the bot's first lock for a target is merged, `check-lock` on `manifests` `main` shows `NO_LOCK`. See
step 9.

## Before you start (once per session)

All Windows commands are for **Git Bash**. Start in this repo's root; after the clone
below, work in the clone, which sits next to this repo.

```bash
LS=$(cd ../architecture-bootc-airgap/lab/.lab-secrets && pwd)
PXE=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1 | tr -d '\r')
ACQ="ssh -o UserKnownHostsFile=~/bootc/lab/.lab-secrets/known_hosts -i ~/bootc/lab/.lab-secrets/id_ecdsa labadmin@10.77.0.120"
G="-c http.proxy=socks5h://127.0.0.1:1080 -c http.sslBackend=openssl -c http.sslCAInfo=$LS/lab-ca.crt"   # git through the tunnel
pxe() { ssh -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$LS/known_hosts_windows -i $LS/id_ed25519 labadmin@$PXE "$@"; }
acq_shell() { ssh -t -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$LS/known_hosts_windows -i $LS/id_ed25519 labadmin@$PXE "${ACQ/ssh/ssh -t}"; }
echo "PXE VM: $PXE"
```

- `pxe '<command>'` runs a command on the PXE VM.
- `pxe "$ACQ '<command>'"` runs one on acquire01, through the PXE VM.
- `acq_shell` opens an interactive shell on acquire01. `exit` leaves it.
- `git $G …` runs git through the tunnel (below), trusting the lab CA.

If `PXE` comes back empty, start the `bootc-lab-pxe` VM. `HostKeyAlias=bootc-lab-pxe` makes ssh look
up the VM's key by name, so a new address does not matter. Without it, ssh refuses the key whenever
the address changes. If ssh still refuses, get the new key checked and recorded before going on.
Every `ssh` line in this document that reaches the PXE VM needs the same option.

**The tunnel, the lab CA and your clone of the DMZ catalog.** Steps 2 and 3 are needed once.
After that, open the tunnel each session.

1. **Open the tunnel** to the lab. Leave it running, in its own Git Bash window:
   ```bash
   ssh -N -D 127.0.0.1:1080 -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$LS/known_hosts_windows -i $LS/id_ed25519 labadmin@$PXE
   ```
2. **Get the lab CA:** `pxe 'cat ~/bootc/lab/.lab-secrets/lab-ca.crt' > $LS/lab-ca.crt`
3. **Clone the DMZ catalog**, then work in the clone from here on. Sign in as `root`; the
   password is in `~/bootc/lab/.lab-secrets/dmz-git01-gitlab-root-password` on the PXE VM.
   ```bash
   git $G clone https://10.77.0.121/supply-chain/catalog.git ../dmz-catalog
   cd ../dmz-catalog
   ```
   - `http.sslBackend=openssl` is needed: Git for Windows' default TLS library ignores `sslCAInfo`.
   - Next session: `cd ../dmz-catalog && git switch main && git $G pull`.

---

## A. A new version of a product

**Start from a Renovate MR when there is one (P1-F1-S10).** Renovate watches 13 products and
opens an MR on the DMZ catalog when a newer release ships. A finishing job then does steps 3 and 4
for you: it measures the release and writes the entry's size, digest and checksum. Open the MR
and follow ["Work a Renovate MR"](RENOVATE.md#work-a-renovate-mr). That page lists what you still do:
set `support_end`, add any dependency the closure check names, and check the licence and key.
Then merge, and carry on from step 7's "What the merge starts" and step 8.

**Keep the hand steps below for everything Renovate can't find.** That means the entries its
table marks "No" (the AlmaLinux AppStream advisory pair, oc-mirror, the OpenShift sets and the
Snort rules), a new product, and a minor release such as AlmaLinux 10.3 to 10.4. They are also the
fallback when a Renovate MR fails or has not opened yet. [RENOVATE.md](RENOVATE.md) has the full
coverage table and the limits.

The example throughout is gitlab-runner moving from 19.6.0 to a newer release, written as 19.7.0.
The real run, on 2026-11-26, went to 19.6.1 (see "Tested so far"). That one
touches two entries: `gitlab-runner-rpm` (the RPMs) and `gitlab-runner-image` (the container
image). The same steps apply to any entry; the commands for each ecosystem are in
[Acquire commands](#acquire-commands-by-ecosystem).

### 1. Find the release (Windows, browser)

- Take the version from the vendor's own release page or API:
  - gitlab-runner: `https://gitlab.com/gitlab-org/gitlab-runner/-/releases`
  - images: the registry's tags. Use the **versioned tag**, never `latest`.
  - Galaxy, GitHub releases: the vendor's API.
- Check the **release date**. Take a release only once it is at least 14 days old, because
  bad builds and tampering usually come to light in the first days. A security fix may go
  sooner: name its advisory in the MR. The rule is in [RENOVATE.md](RENOVATE.md).
- Find the new **support end**. For GitLab, endoflife.date: a monthly release is maintained
  until the third release after it ships. If the vendor publishes no date, use six months
  from today, and say so in `notes`.

**Done when:** you have the exact version, its release date and its support end date.

### 2. Point the sizing candidate at it (Windows, editor)

In `catalog/sizing/candidates.yaml`:

| Ecosystem | Change |
|---|---|
| `rpm` | `packages:` to the new exact builds, the same NEVRAs you will put in the entry's `source.packages` (step 4). A bare name would measure whatever is newest that day, not the build you will carry. If the repo URL is versioned (AlmaLinux 10.3 → 10.4), change `repo_urls` too. |
| `oci` | `ref:` to the new versioned tag, e.g. `docker.io/gitlab/gitlab-runner:v19.7.0` |
| `raw` | `url:` to the new release's URL (and `checksums_url` where there is one) |

`catalog/tools/tests/test_candidates.py` also holds gitlab-runner's two NEVRAs, in
`test_runner_pair_is_exact`. Change them with the candidate, or step 5's unit tests fail.

Move the candidate whenever you bump a version. If it still names the old build, the measure
sizes the wrong release. That happened once: the sizing step measured gitlab-runner 19.6.1, the
newest build, while the catalog pinned 19.6.0. `check_closure.py` reports `CLOSURE_PICK_DRIFT`
when a record holds another build of a package its own entry pins.

**Done when:** `candidates.yaml` names the exact builds of the new release.

### 3. Re-resolve and measure on the PXE VM (Windows → PXE VM)

This step catches a changed dependency closure: a new build can need packages the old one
didn't.

Each closure is measured against a **baseline**: the rpm databases of both pinned
`almalinux-bootc-10.3` builds. A package a build already has at a new enough version is
left out, except the entry's own picks, which are always counted. The record holds the union of
the two closures, because the pilot installs the older build first and upgrades later. A target
starts from those images, so the closure must not depend on what the sizing image happens to hold.

Which command to run depends on what you changed:

- **An RPM change:** run `catalog/sizing/run.sh --rpm-only`, as below. It leaves the other records alone.
- **An oci, raw or ocp change:** run `catalog/sizing/run.sh` without the flag. A full run
  re-measures every record. The RPM records stay put, because each is measured against the pinned
  baseline images. Commit all of `measured.json` and `SIZING.md`, once `check_closure.py` passes.
  An `ocp` run also needs the Red Hat pull secret, as in the `ocp` section's pin step 3.

`pxe` and `$ACQ` come from "Before you start". Run these lines from this repo's root, not the clone.

```bash
# copy only what the measure needs to a folder of its own on the PXE VM
pxe 'rm -rf ~/closure-measure && mkdir -p ~/closure-measure'
tar czf - --exclude=__pycache__ lab/images/acquire-tools catalog | pxe 'tar xzf - -C ~/closure-measure'
# resolve and measure the RPM entries (metadata only; takes a few minutes)
pxe 'cd ~/closure-measure && catalog/sizing/run.sh --rpm-only'
# bring the results back into your clone
pxe 'tar czf - -C ~/closure-measure catalog/sizing/measured.json catalog/SIZING.md' | tar xzf -
pxe 'rm -rf ~/closure-measure'
git diff --stat catalog/sizing/measured.json catalog/SIZING.md
```

- The first run pulls both baseline images, about 855 MiB each. `run.sh` checks the disk first and
  stops with a message if there is not enough room.
- `--rpm-only` leaves the `oci`, `raw` and `ocp` records alone.
- A full run without `REGISTRY_AUTH_FILE` does not fail. The `ocp` entry quietly falls back to its
  estimate, and the record you commit is the estimate, not a measure.
- Right after this step, `check_closure.py` reports `CLOSURE_PICK_DRIFT` for the new build. That is
  expected. The record holds the new build, and the entry still pins the old one. Step 4 moves it.
  Commit steps 3 and 4 together, or know that the first commit alone is red.
- The measure stops with an error if dnf names a package and the repo query returns no row for it.
- `CLOSURE_STALE` from `check_closure.py` means a record was not measured this way. Re-run this step.

**Done when:** `measured.json` shows the new version. For gitlab-runner, its record lists
`gitlab-runner` and `gitlab-runner-helper-images` at the new `evr`, plus every dependency the
baseline lacks. For the image, it lists the new index `digest` and `amd64_digest`.

### 4. Edit the catalog entries (Windows, editor)

Take every value from `measured.json`, not from memory or a web page.

**The product's own entry** (`catalog/entries/<id>.yaml`):

| Field | rpm | oci |
|---|---|---|
| `source` | `packages:` the new NEVRAs of the entry's own packages (`gitlab-runner-<v>-1.x86_64`, `gitlab-runner-helper-images-<v>-1.noarch`) | `images:` `docker.io/gitlab/gitlab-runner:<tag>@<digest>`. The digest is the **index** `digest` from `measured.json`. |
| `size_bytes` | Sum of `size` over the entry's own packages | The image's `new_bytes` |
| `notes` | Update anything version-specific | The `linux/amd64 manifest:` line, set to `amd64_digest` |
| `support_end` | From step 1 | From step 1 |

**Dependencies carried by other entries.** In the AlmaLinux and EPEL entries, packages are
grouped under `# needed by <id>` comments. Compare the measured closure with what the catalog
carries:

```bash
python catalog/tools/check_closure.py
```

- `CLOSURE_MISSING` names a package the new version needs that no entry carries. Add that
  exact NEVRA to the entry for its repo (the finding names the repo), under the right
  `# needed by` comment.
- A package the old version needed and the new one doesn't: remove it only if no other entry
  still needs it. Check the other `# needed by` groups and the other records in
  `measured.json`.
- **Don't skip this.** A missing dependency means an install that fails on the high side,
  where nothing can be fetched.

**Verification pins:** the method and key normally stay the same. If the vendor rotated its
signing key, step 6 fails on the signature. Pin the new key only after you have checked its
fingerprint against a second source (see the S2 decisions in the implementation notes).

**No manifests in the DMZ:** the DMZ never holds system manifests, so a pin the change breaks
shows up only in the vetting enclave, at step 9. That is by design: the DMZ never sees which
system runs which version.

**Replace, or carry both for a while?**
- **Replace** (the default): list only the new build. Every manifest that pins the old one
  fails at step 9 until its owner moves it.
- **Carry both:** list the old and the new builds (packages, images) side by side. Pinned
  manifests keep passing, and owners move when they're ready. It costs the size of both. Open
  a follow-up to remove the old one once no manifest pins it.

**Done when:** the entries match `measured.json`, and `check_closure.py` reports 0 errors.

### 5. Check (PXE VM)

The DMZ catalog's pipeline runs the same checks on the MR, so this step is optional. It is
quicker to fix things here. The tools need PyYAML and jsonschema. Windows' own Python lacks them,
so run the checks in the `acquire-tools` image on the PXE VM. Step 3's `run.sh` built it there as
`localhost/acquire-tools:latest`.

```bash
# from this repo's root
tar czf - --exclude=__pycache__ catalog | pxe 'rm -rf ~/catalog-check && mkdir ~/catalog-check && tar xzf - -C ~/catalog-check'
pxe 'podman run --rm -v ~/catalog-check:/w:Z -w /w localhost/acquire-tools:latest sh -c "python3 -m unittest discover -s catalog/tools/tests && python3 catalog/tools/validate_catalog.py catalog/entries && python3 catalog/tools/check_closure.py"'
pxe 'rm -rf ~/catalog-check'
```

**Done when:** all three pass: the unit tests, `validate_catalog.py` and `check_closure.py`.

### 6. Acquire and verify on acquire01 (Windows → acquire01)

This proves every pin before the MR merges: each RPM's signature, each image's digest, each
file's checksum. It also downloads the content. Copy the edited catalog over, then open a
shell there:

```bash
tar czf - --exclude=__pycache__ catalog | pxe "$ACQ 'mkdir -p ~/supply-chain && tar xzf - -C ~/supply-chain'"
acq_shell
```

On acquire01, create a folder for this acquisition and start the acquire-tools container in it:

```bash
D=~/acquire/$(date +%Y%m%d)-gitlab-runner-19.7.0      # one folder per change
mkdir -p $D && cd $D
podman run --rm -it -v "$PWD:/out:Z" -w /out localhost/acquire-tools:latest bash
```

Inside the container, run the [acquire commands](#acquire-commands-by-ecosystem) for every
entry the change touched. For gitlab-runner, that is the RPM commands with the
`gitlab-runner-rpm` values, the image commands with the `gitlab-runner-image` values, and the
RPM commands again for any dependency you added to an AlmaLinux entry. Then record what you
have:

```bash
find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
exit
```

**Done when:**
- every `rpm -Kv` line says `OK`, with the short ID of the entry's `gpg_fingerprint`. That is the last 8 hex for a v4 key, or hex 9 to 16 for a v6 key;
- every image's stored manifest digest equals the `amd64_digest`;
- `SHA256SUMS` exists.

Paste the `rpm -Kv` and digest output into the MR as the evidence. This hand check uploads
nothing, so the content stays in `$D`. The acquire pipeline builds the real drop and pushes it to
the intake (P1-F2-S5).

### 7. MR in the DMZ GitLab (Windows → dmz-git01)

In your clone of the DMZ catalog, first copy in the files you changed. Then check that the DMZ
catalog matches this repo's `catalog/` for those files. They should differ only by your change:

```bash
git diff --numstat      # the lines added and removed should match this repo's diff for the same files
```

If a file shows more lines than your change, the DMZ catalog lacks something that this repo's
`main` has. That happened on 2026-11-26. The ClamAV size estimate (#74) had never reached the DMZ
catalog, and the line counts caught it. Send the missing change as its own MR first, so this MR
holds only your change.

```bash
git switch -c gitlab-runner-19.7.0
git add catalog
git commit -m "catalog: gitlab-runner 19.7.0"
git $G push -o merge_request.create -o merge_request.target=main \
  -o merge_request.title="catalog: gitlab-runner 19.7.0" origin HEAD
```

Push options open the MR. Review it, paste in step 6's evidence, and merge at
`https://10.77.0.121/supply-chain/catalog/-/merge_requests`. The pipeline runs the tests, the
validator and the closure check, and the merge button stays disabled until it passes.

**Done when:** the pipeline is green, the evidence is in the MR, and it is merged.

#### What the merge starts (P1-F2-S8)

A merge to the catalog's `main` starts an acquire run. After `validate-catalog` passes, the
catalog's `trigger-acquire` job starts a pipeline in `supply-chain/acquire`. That run sends only
pins the DMZ hasn't sent before, so a change to one entry sends that entry, plus the vendor
feeds. The nightly run at 02:00 UTC stays as a safety net.

- **The merger needs Maintainer (or higher) on `acquire`.** The triggered run acts as the person
  who merged. It runs only on `acquire`'s protected `main`, and it must push to the protected
  `sent` branch, which is the ledger. Someone below Maintainer gets a run that fails or can't
  record what it sent. In the lab the merger is `root`.
- **Merge the acquire project's change before a catalog change that depends on it.** Learned
  live on 2026-11-24: catalog !16 was merged at 22:50:14 UTC, 13 seconds before acquire !11. Its
  `trigger-acquire` job failed with `downstream_pipeline_creation_failed`. Acquire's `main` still
  had the old workflow rules, which don't accept source `pipeline`. GitLab created no acquire
  run, so nothing was downloaded and nothing needed backing out.
  - **To recover:** run the acquire pipeline by hand (Build, Pipelines, Run pipeline, on `main`),
    or retry the catalog's `trigger-acquire` job. Do either once acquire's `main` is right.
- **Send an entry again.** The DMZ marks a pin as sent when its drop is sealed. If the vetting side
  rejects or loses a drop, nothing tells the DMZ. To send it again, go to `supply-chain/acquire`,
  Build, Pipelines, **Run pipeline**, on `main`. Add the variable `RESEND`:
  - a comma-separated list of catalog entry IDs, for example `syft,gitlab-runner-rpm`, or
  - `all`, to send every entry again, ignoring the ledger.
- **A typo in `RESEND` fails safe.** An ID that isn't in the catalog fails every acquire job with
  `ERROR RESEND_UNKNOWN`, before any download. A resent entry sends all its pins, sent or not.
  The ledger file for that drop says `"resend": true`.

### 8. Review and merge the import MR (vet-git01)

You carry nothing by hand. A catalog merge in the DMZ starts an acquire run. Its `acquire-catalog`
job sends the catalog as its own drop, `drop-<yyyymmdd>-<n>-catalog`, with the full git history.
The `catalog-import` job in the enclave's `intake` project runs every hour, at minute 17. For the
newest loaded catalog drop, it opens a merge request on `supply-chain/catalog` on vet-git01.
Nothing counts until a person merges it, and the job's token can't merge.

1. **Wait for the MR.** After the DMZ merge, allow time for the acquire run. The intake is scheduled for :17 and usually starts about :23, so wait until about :25.
   The MR is at `https://10.77.0.130/supply-chain/catalog/-/merge_requests`. Its source branch is
   `dmz/<first 12 characters of the DMZ commit>`. Its title is
   `catalog: import DMZ catalog <commit12> (<drop>)`.
2. **Read the description.** It names the drop and the DMZ commit. It lists the DMZ commits since
   the last import, with author and subject, and says whether the ancestry check ran.
   - **"first import, no ancestry check"** means vet's `main` has no `.dmz-import` file yet.
     Read the whole diff. It shows any drift between the two copies of the catalog. You read it once.
   - If the catalogs already match, the **first import may change only `.dmz-import`**. The
     description says so. Merge it. It sets the baseline, so later imports are checked.
3. **Read the diff.** An edit made only in the enclave shows up as a removed line. That is on
   purpose. Either keep it by putting it into the DMZ catalog first, or let it go.
4. **Wait for the pipeline.** `validate-catalog` runs the tests and the validator, and the merge
   button stays disabled until it passes. On a `dmz/*` branch the job runs **`main`'s**
   `catalog/tools` against the branch's entries. The DMZ's own tools never run before a person
   has reviewed them. So a change to the tools is checked by the old tools until it is merged.
   A new schema field is the same: an entry that uses it fails the old schema (`SCHEMA` errors), and
   the MR can't merge. It happened on the first live Snort import, when S9's schema and the Snort
   entry crossed in one drop. Merge a seed update MR with the new `catalog/schema` and `catalog/tools`
   first (lab README, "Seed update MRs"), then run the failed job again. The pipeline re-reads `main`.
5. **Merge it.** Any merge method is safe: merge commit, squash or fast-forward. The ancestry
   baseline is the `.dmz-import` file, which is in the diff and survives a squash. The
   `DMZ-Commit:` trailers are there for people reading the history. The check never trusts them.
   Don't edit `.dmz-import` by hand, except to recover (see below).

**Older import MRs.** When a newer import opens, an older bot MR closes with a comment, but only if
its commit is an ancestor of the new one's. If it is not, it stays open, and the new MR's
description names it. Read it, then close it yourself.

**A refused import.** If a check fails, the job opens no MR. It writes a `refused` record to
`imports/<drop>.json` and exits 2. The pipeline shows **"passed with warnings"**, so look for
yellow. In the job log, find `OK <drop> refused REFUSED_<CODE>`. The codes:

| Code | What it means | What to do |
|---|---|---|
| `REFUSED_NOT_DESCENDANT` | The DMZ commit doesn't descend from the baseline. An older catalog may have crossed, or the DMZ history was rewritten. | A person decides. Find out why. If the new catalog is the right one, set `.dmz-import` to its commit by MR, then resend. |
| `REFUSED_BAD_BASELINE` | `.dmz-import` on vet's `main` isn't one 40-digit commit id and a newline. The job fails closed. | Fix the file by MR, then resend. |
| `REFUSED_HASH` | The bundle's sha256 isn't the record's digest, or its stored path doesn't match it. | Treat it as tampering or a bad transfer. Look at the drop, then resend. |
| `REFUSED_BAD_BUNDLE` | `git bundle verify` failed, the bundle lacks its whole history, or git can't fetch it. | Look at the drop, then resend. |
| `REFUSED_BUNDLE_HEAD` | The bundle's only head must be `refs/heads/main`, at the record's commit. | As above. |
| `REFUSED_NO_CATALOG` | The DMZ commit has no `catalog/` folder. | As above. |
| `REFUSED_BAD_DROP` | The drop doesn't hold exactly one catalog record and one bundle, or `SHA256SUMS` or `index.json` can't be read, or `index.json` doesn't list the bundle. | As above. |
| `REFUSED_BAD_RECORD` | The record isn't JSON, doesn't match `SHA256SUMS`, or has wrong fields. | As above. |

**Recovery after any refusal needs `RESEND=dmz-catalog`.** The refused drop has a record, so the job
won't try it again. The DMZ's ledger also counts that catalog tree as sent, so a plain run
sends nothing. In `supply-chain/acquire` on dmz-git01, go to Build, Pipelines, **Run pipeline**, on
`main`, and add the variable `RESEND` with the value `dmz-catalog`. That makes a new drop with a
new number. Fix the cause first, or it is refused again. An older catalog drop that was waiting
stays pending after a refusal. The next hourly run may import it and open an MR before anyone resends.

**A revert crosses again.** If you revert the DMZ catalog to an earlier tree, the DMZ sends it as
a new drop. Its ledger skips only the newest catalog drop's tree. The enclave then checks
that it descends from the baseline. A `git revert` commit does. A reset to an old commit doesn't,
and it is refused (`REFUSED_NOT_DESCENDANT`).

**A fault is not a refusal.** A Nexus, GitLab or git fault exits 1, and the job turns red. It
writes no record, so the next hourly run tries again. You do nothing unless it keeps failing.
`catalog-import` runs even when `intake-drop` failed, so one bad drop doesn't hold it back.

**Fallback: the manual patch.** Use it only when the import is down and the change can't wait.
The patch doesn't set `.dmz-import`. So in the same MR, set that file to the DMZ commit you
carried. Otherwise the next import shows the patch's changes as drift and starts from an old baseline.

1. **Make the patch** in your DMZ clone, from main before and after the merge:
   ```bash
   git switch main && git $G pull
   git diff HEAD^1 HEAD -- catalog > ../catalog-change.patch     # HEAD = the MR's merge commit
   ```
2. **Clone the enclave's catalog**, apply the patch and push a branch. Sign in as `root`; this
   password is vet-git01's, in `~/bootc/lab/.lab-secrets/gitlab-root-password` on the PXE VM.
   ```bash
   git $G clone https://10.77.0.130/supply-chain/catalog.git ../vet-catalog
   cd ../vet-catalog
   git switch -c gitlab-runner-19.7.0
   git apply --index ../catalog-change.patch
   git commit -m "catalog: gitlab-runner 19.7.0 (from the DMZ catalog, <merge commit>)"
   git $G push -o merge_request.create -o merge_request.target=main \
     -o merge_request.title="catalog: gitlab-runner 19.7.0" origin HEAD
   cd ../dmz-catalog
   ```
   **If `git apply` fails, stop.** The two copies have diverged, and someone changed one without
   the other. Find out why before going on.
3. **Review and merge** in the enclave's GitLab: `https://10.77.0.130/supply-chain/catalog/-/merge_requests`.
   The pipeline runs the tests and the validator; the merge button stays disabled until it passes.

**Done when:** the import MR (or the patch MR) is merged in GitLab `catalog`.

**Merging starts vetting.** The merge to the catalog's `main` starts a vetting pipeline
within seconds. Open `https://10.77.0.130/supply-chain/catalog/-/pipelines`. The newest
pipeline has a `trigger-vetting` job, and its downstream pipeline is in `supply-chain/vetting`.
Check that it started and went green. A drop that was waiting for this merge gets its verdict
in that run, so you don't wait for the next hour's schedule. If it didn't start, the schedule
still runs it at minute 47.

### 9. Review the bot's merge request, or check the manifests (GitLab)

**The bot (P1-F1-S8).** After vetting and promotion, a pipeline in `supply-chain/release` reads the
approved content and opens a merge request on `supply-chain/manifests`. Its branch is
`manifest-bot/<target>`. It holds the pin move and the lock file together. The bot never merges.
Read the diff, then merge it. The owner's side, including how to refuse a move, is in
`lab/seed/release/README.md`.

- **A first lock needs every unit approved.** If a unit of a channel entry still waits for a person,
  the bot makes no MR and fails with `NO_APPROVED_CONTENT`. Approve the unit, or change the catalog.
- **`manifests` `main` is red with `NO_LOCK`** until a target's first lock merges. MRs still merge.

**The hand route (fallback).** If there is no bot MR, a catalog merge doesn't start the manifests
pipeline, so run it yourself. In GitLab, go to `supply-chain/manifests` → **Build → Pipelines →
Run pipeline**, choose branch `main`, and click **Run pipeline**.

- **Green:** no manifest pinned what changed. Channel entries simply follow the catalog. You're done.
- **Red, `PINNED_NOT_IN_CATALOG`:** a manifest pins a version the catalog no longer carries.
  The message names the manifest and lists the versions the catalog does carry. Go on to step 10.

<!-- TODO(#151): once a real bump runs through the bot, change steps 8 to 10 to "8 the import
     MR merges; vetting, promotion and the bot run on their own. 9 review and merge the bot's MRs",
     with the pipeline timestamps. Not before. -->

### 10. Move the pin by hand (system owner, GitLab; only if the bot made no MR)

In `supply-chain/manifests`, open the manifest (e.g. `target-a.yaml`) and choose **Edit →
Edit single file**. Change the pin, e.g. `pinned: 19.6.0` → `pinned: 19.7.0` for
`gitlab-runner-rpm` and `v19.6.0` → `v19.7.0` for `gitlab-runner-image`. Commit to a **new
branch**, and start a merge request. The pipeline must pass before the MR can merge.

**Done when:** the MR is merged and `main`'s pipeline is green again.

**Adding a product the manifest doesn't list yet.** This route doesn't work once the manifest has a lock. The edit changes the manifest's hash, so `check-lock` fails with `LOCK_STALE`. The bot won't help either, because it adopts edits only on its own branch. Until [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223) adds a supported path, the lock must be built with the bot's resolver code, as in #216 (manifests !19).

---

## B. A new product

For a first read, use [ADDING.md](ADDING.md): seven steps, with Snort as the example. This section is the reference.

The same flow, with these differences.

**Before step 1, decide it belongs.** Write down your answers; the MR description is a good place:
- **Need:** which system needs it? Principle 5: a product is in a manifest only where a system uses it.
- **Licence:** an SPDX expression, `Commercial`, or a `LicenseRef-`.
- **Support:** the vendor's support end date, or the date you'll next check.
- **Owner:** `supply-chain` unless a team owns it.
- **Verification:** what the vendor offers (a GPG-signed repo, a cosign signature, a published
  checksum, only a digest). That decides `verification.method`; see the table in [README.md](README.md).
- **Size:** step 3 measures it. A drop must stay under 25 GiB (`budget_gib`), and every byte is
  stored about four times.

**Step 2:** add the candidate to `candidates.yaml` under its ecosystem, as the existing items are.

**Step 4: write the entry.** Copy the closest existing entry in the same ecosystem to
`catalog/entries/<id>.yaml`. The file name is the id: lowercase, with dashes, e.g.
`node-exporter-image`. Fill every field from `measured.json` and from your answers above.
- **RPM dependencies from another repo:** add `requires: [<those entries>]`, and put the packages
  in those entries under a new `# needed by <id>` comment.
- **Proving a new verification key:** fetch it from two places (e.g. the vendor's site and the
  repo), compare the fingerprints, and record them in the MR.

**Steps 5–8:** as in A.

**Steps 9–10:** the system owner adds the product to the systems that need it, by MR in
GitLab `manifests`:

```yaml
  - catalog: <id>
    channel: {}          # follow whatever the catalog carries
  # or
  - catalog: <id>
    pinned: <version>    # this exact version
```

Also list the entries in its `requires`, or `MISSING_REQUIRES` fails the pipeline.

---

## C. A whole repository

Use this when an entry should carry **every package a repo lists**, not a list of builds. The shape and its rules
are in [README.md](README.md), "Two shapes of an `rpm` entry". Read that first. In short, `repomd.xml` must be signed
by a key the entry pins, and the entry is listed in manifests with `channel`, never `pinned`.

**When to use it.** Use a subset when a system needs a few packages and you can name them. Use a whole repo when
the system needs the repo as the vendor ships it. A whole repo costs the size of the repo, once, and then only
what is new on each run.

**Steps.**

1. **Size it.** Add a candidate with `whole_repo_url` to `catalog/sizing/candidates.yaml`, as
   `almalinux-10-baseos-snapshot` is. Run `catalog/sizing/run.sh --only <candidate id>` on the PXE VM, as in step 3.
   `--only` measures that one candidate, so it doesn't measure every entry again. It reads only metadata.
   A drop must stay under 25 GiB (`budget_gib`), and every byte is stored about four times.
2. **Find the keys.** You need the package key. If the vendor signs `repomd.xml` with another key, you need that
   one too. Check each fingerprint against a second source (step 4, "Verification pins"). If you can't find a
   signature on `repomd.xml`, stop: the entry can't be a whole repo.
3. **Write the entry.** Copy `catalog/entries/almalinux-10-baseos-snapshot.yaml`. Uncomment it and change the id, the
   `repo_url` and the keys. Set `size_bytes` from `SIZING.md`. Add `metadata_gpg_fingerprint` and
   `metadata_gpg_key_url` if the metadata key differs. List any entry it needs in `requires`.
4. **Check, MR, merge.** As in steps 5 to 7. `check_closure.py` prints `CLOSURE_WHOLE_REPO` as a warning for the new
   entry. That is expected, because the closure of a whole repo isn't measured.
5. **Watch the first run.** The job takes the snapshot, checks `repomd.xml` against the pinned key, then fetches
   every package it has not sent. Four downloads run at a time. A download that fails is tried three times, after
   5 and then 20 seconds. A package that fails its hash or signature check is never retried.
6. **Manifests.** The system owner adds the entry with `channel: {}`. A `pinned` value fails with `PINNED_WHOLE_REPO`.

**All or nothing.** If any package fails its check, the run exits 1. The job then pushes, seals and records nothing,
so no half snapshot crosses. The run keeps checking the other packages first, so one run names every bad package.

**Later runs.** The ledger keys each package as `rpm-repo:<entry id>:<nevra>`. A run sends only the NEVRAs not in the
ledger. The repo's metadata and the key files go in every run, so each drop is a whole snapshot. `RESEND=<entry id>`
clears only that entry's `rpm-repo:` keys. It never clears a subset entry's `rpm:` keys for the same repo URL.
Each skipped package prints one `SKIP` line.

**Turning it off.** Comment the entry out again, the way `almalinux-10-baseos-snapshot.yaml` is. Packages already
sent stay in the enclave. The nightly run then stops fetching the repo.

---

## Acquire commands by ecosystem

These run **inside the acquire-tools container** on acquire01 (step 6), in `/out`. Fill the
variables from the catalog entry.

### rpm (method `gpg`)

```bash
REPO_URL=https://packages.gitlab.com/runner/gitlab-runner/el/10/x86_64/        # source.repo_url
FPR=931DA69CFA3AFEBBC97DAA8C6C57C29C6BA75A4E                                   # verification.gpg_fingerprint
KEY_URL=https://packages.gitlab.com/runner/gitlab-runner/gpgkey/runner-gitlab-runner-49F16C5CC3A0F81F.pub.gpg
PKGS="gitlab-runner-19.7.0-1.x86_64 gitlab-runner-helper-images-19.7.0-1.noarch"  # the NEVRAs to fetch

curl -sSfL -o key.gpg "$KEY_URL"
gpg --show-keys --with-colons key.gpg 2>/dev/null | awk -F: '$1=="fpr"{print $10}' | grep -qx "$FPR" \
  && echo "key OK" || echo "KEY MISMATCH: stop"
rpm --import key.gpg
dnf download -q --setopt=install_weak_deps=False --repofrompath=src,"$REPO_URL" --repo src \
  --destdir rpms $PKGS
rpm -Kv rpms/*.rpm
```

- The key file can hold more than one key (GitLab's has two). `rpm -Kv` must show the key ID
  that ends `$FPR` (for this example, `6ba75a4e`), with `OK` on every line.
- Fetch exact NEVRAs only, never a bare name: a bare name takes whatever is newest that day.
- **A pinned metadata key (#58).** If the entry has `metadata_gpg_fingerprint`, repeat the key check with
  `metadata_gpg_key_url` and that fingerprint. Import it into a separate, throwaway `GNUPGHOME`, never into the rpm
  database. Then check the signature: `gpg --verify repomd.xml.asc repomd.xml`. It must say the key's primary
  fingerprint is the metadata pin. The pipeline does this by itself and fails the entry if it can't.
- **A whole-repo entry has no list of NEVRAs,** so there is nothing to give `dnf download`. The pipeline takes the
  list from `primary.xml`. Don't do this one by hand. Use section C.

### oci (methods `digest`, `cosign-key`)

```bash
INDEX=sha256:...    # the digest in source.images (the index)
AMD64=sha256:...    # the amd64_digest from measured.json (also in notes)
REPO=docker.io/gitlab/gitlab-runner
NAME=gitlab-runner-image:v19.7.0

# the amd64 manifest must be listed in the pinned index (plain amd64, no variant)
skopeo inspect --raw docker://$REPO@$INDEX \
  | jq -r '.manifests[] | select(.platform.os=="linux" and .platform.architecture=="amd64") | "\(.digest) \(.platform.variant // "-")"'
mkdir -p images
skopeo copy --preserve-digests docker://$REPO@$AMD64 oci:images/$NAME
echo "stored: sha256:$(skopeo inspect --raw oci:images/$NAME | sha256sum | cut -d' ' -f1)"   # must equal $AMD64
```

- Reference images **by digest only**: skopeo refuses a reference with both a tag and a digest.
- Some indexes list more than one linux/amd64 manifest (e.g. AlmaLinux's `v2` variant). Take
  the one the entry's notes name.
- `cosign-key` entries (the bootc images) also need `cosign verify --key <pinned key> $REPO@$INDEX`.
  The acquire-tools image has cosign from P1-F2-S2 (v3.1.4). Check the key file's sha256 against
  `cosign_key_sha256` first.
- The acquire pipeline does all of this for every image it hasn't sent yet (P1-F2-S2,
  `bin/acquire_oci.py` in dmz-git01's `acquire` project) and keeps an acquisition record per image.

### raw (method `sha256`)

```bash
URL=https://...       # source.url
SHA=...               # verification.sha256
mkdir -p files && curl -sSfL -o "files/$(basename "$URL")" "$URL"
echo "$SHA  files/$(basename "$URL")" | sha256sum -c -
```

Where the entry has `checksums_url`, the file's line there must equal `$SHA` too. With
`checksums_bundle_url` (syft, grype), also run `cosign verify-blob --bundle <bundle>
--certificate-identity <identity> --certificate-oidc-issuer <issuer> <checksums file>`. With
`checksums_signed_url` (oc-mirror), import the key at `gpg_key_url` (its fingerprint must be
`gpg_fingerprint`) into an empty `GNUPGHOME` and run `gpg --decrypt` on the signed file: the
signature is inline, and what it holds must equal `checksums_url`. A new version's bundle and
signature live next to its checksums file; keep the identity and fingerprint as they are unless
the vendor changed them. `acquire_raw.py` does all of this for every raw entry (P1-F2-S4).

The feed entries (`clamav-db`, `grype-db`) have no pin to update: `feed` names how the acquire job
fetches them.

### ocp

The `ocp` entry is pinned to the operator index's digest, so nothing moves until you move it.
Moving the pin is a planned change, not a side effect of another one. The first move was on
2026-11-25, from `sha256:8d13b908...` to `sha256:2fa59008...`, as P1-F2-S8's check 3. Its
re-measure (pin steps 3 and 5) came after; do them in the same change next time.

Do these in order. They are called "pin step" 1 to 7 here, to keep them apart from the main steps above.

1. Read the tag's new digest. It needs the Red Hat pull secret. Use the raw form, because the plain
   form hung on this multi-arch index. The sha256 of the raw manifest is the digest:
   `skopeo inspect --raw --authfile <auth.json> docker://registry.redhat.io/redhat/redhat-operator-index:v4.22 | sha256sum`.
   Run it in the `acquire-tools` image, with the auth file mounted read-only.
2. In `source.operators.catalog`, change the digest. Keep the form `repo:tag@sha256:...`. Change
   the same digest in `catalog/sizing/candidates.yaml` (the `ocp-operators` entry, near line 95).
   `measure.py` reads that file, so a re-measure gives the old digest until you change it. That
   was the cause of the stale `measured.json` on 2026-11-25. The live check names the pin too:
   `__isc_catalog` in `lab/playbooks/acquire_ocp_checks.yml` (near line 46) must move with it.
3. Measure it, as in main step 3, but run `catalog/sizing/run.sh` without `--rpm-only`. `measure.py` needs `oc-mirror` on the PATH and `REGISTRY_AUTH_FILE`
   set. Without either one, the `ocp` entry quietly falls back to its estimate. With both, it
   dry-runs each `ocp` entry and records its images and its size as a drop. `run.sh` mounts the
   pull secret only if `REGISTRY_AUTH_FILE` is set in your PXE shell. The lab keeps the secret as
   `rh-registry-auth.json` in the lab secrets folder (`~/bootc/lab/.lab-secrets/` on the PXE VM;
   copy it there if it is missing). On the PXE VM, run
   `export REGISTRY_AUTH_FILE=~/bootc/lab/.lab-secrets/rh-registry-auth.json` before the run line. Never print it.
4. Check that each package's `channel` and `version` still exist in the new index. Nothing checks
   this for you. A dry run fails only if oc-mirror errors or writes no usable list. A missing
   operator version could give fewer images and a smaller size (untested). Compare the new image
   list in `measured.json`, and SIZING.md's "OpenShift images" table, with the old one. Look for a
   missing operator or bundle image. The acquire job does check: it fails with `PACKAGE_MISSING`
   if a pinned version is not a bundle in the filtered catalog, or its image is not in the archive.
5. Commit all of `measured.json` and SIZING.md, including the `ocp` record, SIZING.md's
   `ocp-operators` row and its line in the "OpenShift images" table. The RPM records should not
   change. If one does, find out why before you commit.
6. Rebuild **both** images when the oc-mirror pin moves: `acquire-tools` (it writes the set) and
   `vet-tools` (the approve job moves the set with it). Each Containerfile pins the same version
   and sha256 as the `oc-mirror-client` entry. If you rebuild only one, the move stops with
   `VERSION_MISMATCH`. Then pin the new `vet-tools` digest and restart the promotion runner
   (`lab/playbooks/promotion_job.yml`); the runner never pulls an image by itself.
   `test_tool_pins.py` fails if the `vet-tools` pin and the catalog differ.
7. Prove it end to end with `lab/playbooks/e2e_acquire.yml` (P1-F2-S7). It sends the four `catalog/`
   files as a DMZ MR, merges it, follows the acquire run and the intake, and joins every record to
   the catalog. Run its preflight first, with no `e2e_go`. The steps are in `lab/README.md`, section 21.
   The import MR stays open for a person to merge. Then the system owner moves target A's pin
   (main step 10), or its manifests pipeline fails with `PINNED_NOT_IN_CATALOG`.

`oc_mirror_version` must equal the release the image installed. The oc-mirror binary reports
`4.22.0-<build>`, never `4.22.22`, so the acquire job reads
`/usr/local/share/oc-mirror/release` in the image and compares that. A new oc-mirror needs a new
`acquire-tools` image, with the tarball's sha256 pinned in its Containerfile.

## D. The extra digests setting

`catalog/digests.yaml` says which digests the pipeline adds beside SHA-256 (P2-F9-S1). Today it holds
`extra_digests: []`, which means none. Allowed names are `sha384` and `sha512`.

It changes by catalog MR, the same as an entry, so a second person reviews it. The reason is that one file sets the rule for
every stage, and both enclaves already read the catalog.

1. Edit the list in your clone, for example `extra_digests: [sha384]`.
2. Run `validate_catalog.py` (step 5). It fails with `DIGEST_UNSUPPORTED` on an unknown name or a repeat.
3. Open the MR in the DMZ GitLab and merge it (step 7). The acquire jobs read the file from that commit.
4. Carry it over by the import MR (step 8). The release build reads it from the enclave's catalog clone.

**Turn it on last.** The checkers (intake, vetting, release, the import station) and the new schema must be in place
before acquire starts writing `digests`. Acquire checks each record against the catalog's schema, so an old schema refuses
the new field. Turning the list off later is safe, because no stage needs the setting to read a record it already holds.

---

## If something goes wrong

| Symptom | Cause | What to do |
|---|---|---|
| `check_closure.py`: `CLOSURE_MISSING` | The new version needs a package no entry carries, or `measured.json` is stale | Add the package (step 4). If the names are all old versions, step 3 wasn't re-run. |
| `check_closure.py`: `CLOSURE_STALE` | An RPM record was not measured against the baseline images pinned in `candidates.yaml`: its `baseline` or `resolve` field is missing or old, or its digests differ from the pins | Re-run step 3 (`run.sh --rpm-only` on the PXE VM) and commit the new records. |
| `check_closure.py`: `CLOSURE_NO_PICKS` | A record does not hold its entry's own picks, or has no packages at all | Re-run step 3. If it persists, check the entry's `packages` in `candidates.yaml`. |
| `check_closure.py`: `CLOSURE_PICK_DRIFT` | A record holds another build of a package its own entry pins. The package can be a pick or a dependency the entry carries | Pin the candidate at the catalog's build (step 2), or carry the new build in the entry (step 4). Then re-run step 3. |
| An acquire job: `ERROR METADATA_SIGNATURE_REQUIRED` | A whole-repo entry's `repomd.xml` has no signature, or one by a key the entry doesn't pin. The same code fires when a metadata key is pinned and doesn't sign it | Check who signs `repomd.xml`. Pin that key as `metadata_gpg_fingerprint`, or don't use a whole repo for this vendor. |
| An acquire job: `ERROR METADATA_KEY_MISMATCH` | The file at `metadata_gpg_key_url` isn't the pinned metadata key | Stop, as for `KEY MISMATCH`. |
| An acquire job: `ERROR NEVRA_UNSUPPORTED` | A package in the whole repo has a name or arch the record schema refuses (an `i686` build, for example) | The run failed before any download. The vendor repo can't be carried whole as it is. Ask for a decision before changing the schema. |
| An acquire job: `ERROR DOWNLOAD_FAILED` | A package still didn't download after three tries | Check the mirror, then run again. The failed run recorded nothing, so the next run fetches the whole snapshot again. |
| `rpm -Kv` says `NOKEY` or a different key ID | The package is signed with a key that isn't pinned | Stop. The vendor may have rotated keys; prove the new key (step 4, "Verification pins") before changing anything. |
| `KEY MISMATCH` | The key at `gpg_key_url` isn't the pinned one | Stop, as above. |
| `skopeo copy` refuses the reference | It has both a tag and a digest | Use `repo@digest` only. |
| The stored digest isn't `$AMD64` | Wrong manifest copied, or the wrong variant | Re-check the index output; copy by the explicit digest. |
| `validate_catalog.py`: `FLOATING` | A `latest` or unversioned tag or URL | Use the versioned tag or path. |
| `git apply` fails in step 8 (the fallback) | The DMZ's and the enclave's catalogs differ | Stop. Find the change made on only one side. |
| No import MR after the DMZ merge | The acquire run isn't done, the drop isn't `loaded` yet, or the hourly job hasn't run | Check the run's `acquire-catalog` job, then the `drops` ledger, then wait until about :25. The intake is scheduled for :17 but usually starts about :23. |
| The `catalog-import` job says "passed with warnings" | The job refused the drop (exit 2) | Read the `REFUSED_*` code in the log (step 8). Fix the cause, then run acquire with `RESEND=dmz-catalog`. |
| The `catalog-import` job is red | A fault (exit 1): Nexus, GitLab or git | Read the `ERROR` line. No record was written, so the next hourly run tries again. |
| git: `SEC_E_UNTRUSTED_ROOT` | Windows' TLS library ignores the lab CA | Add `-c http.sslBackend=openssl` (it's in `$G`). |
| git: `Failed to connect to 127.0.0.1 port 1080` | The tunnel isn't running | "Before you start", step 1. |
| The catalog's `trigger-acquire` job failed: `downstream_pipeline_creation_failed` | Acquire's `main` doesn't yet accept source `pipeline`, or the merger can't run pipelines on `acquire` | Fix acquire's `main` or the merger's role, then run the acquire pipeline by hand or retry the job. No download happened. |
| A drop is `rejected` in the intake's ledger (`MISSING_FILE`, `SUMS_MISMATCH` or another code) | The drop was incomplete or changed on its way in. The DMZ ledger already counts its pins as sent, because nothing flows back from the intake. A plain re-run prints `SKIP` | Run the acquire pipeline again with `RESEND=<entry id>` for each entry in the drop. It makes a new drop under a higher ID. The rejected drop stays in `intake-raw` and the ledger for `INTAKE_REJECTED_DAYS` (7 days), then the intake removes it. P1-F2-S7's Phase B proved this. |
| An acquire job: `ERROR RESEND_UNKNOWN` | `RESEND` names an ID that isn't in the catalog | Fix the ID. Run the pipeline again. |
| The bot's run fails `NO_APPROVED_CONTENT` for a target with no lock yet | A channel entry's first lock needs every unit approved, and one still waits for a person | Approve the waiting items in the promotion pipeline, or change the catalog to fixed builds (step 4). `lab/seed/release/README.md` lists the ways out. |
| `check-lock` on `manifests` `main` says `NO_LOCK` | The target's first lock hasn't merged | Expected until it does. MRs still merge. |

## Tested so far

- **2026-11-21:** the rpm and oci acquire commands ran on acquire01 with the current
  gitlab-runner 19.6.0 pins: `rpm -Kv` OK with key ID `6ba75a4e`, and the stored digest
  equalled the pinned amd64 digest. The two-hop copy to and from acquire01 round-tripped
  byte-for-byte. git reached GitLab through the tunnel with the lab CA, up to the sign-in.
- **2026-11-22 (P1-F2-S0):** the DMZ GitLab exists and its catalog is seeded; the catalog's
  pipeline (tests, validator, closure check) passed on the seed MR. The clone, push and MR
  steps (7 and 8) have not been run with a person's sign-in yet.
- **2026-11-26 (P1-F1-S7, issue #16):** the real gitlab-runner 19.6.0 to 19.6.1 bump, end to end.
  The measure ran on the PXE VM, and the DMZ catalog MR !23 passed pipeline 210 and merged. The
  acquire run #212 sealed the rpm, image, catalog and feed drops, and the intake loaded all four.
  The vetting catalog took the change through import MR !26. Target A then went red: manifests
  pipeline #369 failed with `PINNED_NOT_IN_CATALOG` for both runner pins. Manifests MR !12 moved
  the pins to 19.6.1, and `main`'s pipeline #373 went green. This run found the fixes above.
- **Not yet run:** path B (a new product), and step 8's hand patch. The 2026-11-26 run used the
  automatic catalog import (P1-F1-S5) in its place. A real `ocp` index move is still planned
  (P1-F2-S7).
