# P1-F8-S1: dnf pilot patched from the bundle (design)

- **Story:** P1-F8-S1, "dnf pilot patched from the bundle". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S1.
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Note, 2026-11-30 (issue #168):** two rulings change the live proof. The runner install (AC6) waits for bundle `target-a-2026.11-4`, which carries `tar`. AC1 to AC5, AC7 and AC8 are proven on bundle `-3`. Before any live step, the store's Caddyfile is re-deployed, because it predates tgta-pilot01. See F8S1-H1-redeploy and F8S1-H2-split in `.superpowers/sdd/2026-11-27-p1-f8-s1-dnf-pilot/progress.md`. The plan lists its other differences from this spec.
- **Builds on:** P1-F7-S1 target store and P1-F7-S2 import station (G6); P1-F6-S2 full bundle (G5); P1-F0-S3 package-mode pilot (G1); P1-F0-S2 target hosts (done, #88). All designed in batch #103 and not merged.

## Goal and why

The story: "As the target A system owner, I want my package-mode host to patch with plain dnf from the local store, so that hosts keep their vendor-supported patch path and only how content arrives changes."

This is the first half of Gate 1 (decision P.6). It is also the first time a target installs content from the chain. So it is where a missing dependency would show. Joe was bitten by that in production, so the story proves closure with a real install, not a report.

The story is small on purpose. P1-F7 already serves the repos, and P1-F0-S3 already gives a host at the old nginx build. This story only points dnf at the store, trusts the right keys, and patches.

## What's in and out

**In:**
- One dnf repo file on tgta-pilot01, listing target A's four RPM repos, all on tgta-import01.
- The vendor keys, taken from the bundle and checked against the catalog's pinned fingerprints before `rpm --import`.
- The lab CA, so dnf trusts tgta-import01's HTTPS.
- A read-only check playbook with three stages: before the patch, after it, and the gitlab-runner install.
- The live patch of nginx by advisory, and the gitlab-runner install.

**Out:**
- Serving the repos, or loading them (P1-F7).
- Building the repo metadata or filtering `updateinfo` (P1-F6-S2).
- Installing the pilot and the old nginx (P1-F0-S3).
- Automatic patching (`dnf-automatic`). The owner runs one command.
- A GitLab Runner that registers anywhere. The RPM proves the install, then its service is stopped.

**Anti-goals.** Any of these fails the story, even if dnf works:
- **A key trusted only because the store served it.** Every key must match the catalog's pinned fingerprint first.
- **Any enabled repo that is not on tgta-import01,** including a vendor repo file brought back by a package update.
- **`gpgcheck=0` anywhere,** even "just for the test".
- **Fixing a missing dependency on the pilot by hand.** A missing package stops the story and goes back to the catalog.

## The design

```mermaid
flowchart LR
  subgraph VET["Vetting enclave"]
    CAT["reviewed catalog<br/>pinned key fingerprints"]
  end
  subgraph TGT["Target A"]
    subgraph IMP["tgta-import01 .140 (P1-F7)"]
      RAW["raw-hosted<br/>repos/current/&lt;product id&gt;/ (alias)<br/>repodata + updateinfo<br/>raw/&lt;bundle&gt;/gpg-keys/"]
    end
    subgraph P1["tgta-pilot01 .141 (P1-F0-S3)"]
      REPO["/etc/yum.repos.d/target-a.repo<br/>4 repos, gpgcheck=1"]
      KEYS["/etc/pki/rpm-gpg/<br/>RPM-GPG-KEY-target-a-&lt;product id&gt;"]
      DNF["dnf updateinfo, dnf upgrade --advisory,<br/>dnf install gitlab-runner"]
    end
  end
  PXE["bootc-lab-pxe<br/>Ansible: pilot_dnf.yml"]
  PXE -->|"1 fetch each key from the store"| RAW
  PXE -->|"2 fingerprint = catalog pin? then rpm --import"| KEYS
  CAT -.->|"fingerprints, from the repo copy"| PXE
  PXE -->|"3 repo file + lab CA"| REPO
  REPO --> DNF
  DNF -->|"HTTPS 443, lab CA"| RAW
```

### 1. The repos

Target A's manifest lists four RPM entries: `almalinux-10-baseos`, `almalinux-10-appstream`, `epel-10` and `gitlab-runner-rpm`. Each gets one section in `/etc/yum.repos.d/target-a.repo`:

```ini
[target-a-almalinux-10-appstream]
name=Target A: almalinux-10-appstream (from the bundle)
baseurl=https://10.77.0.140/repository/raw-hosted/repos/current/almalinux-10-appstream/
enabled=1
gpgcheck=1
repo_gpgcheck=0
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-target-a-almalinux-10-appstream
sslverify=1
skip_if_unavailable=0
```

- **The list comes from target A's manifest** (`lab/seed/manifests/target-a.yaml`), filtered to `ecosystem: rpm` through the catalog. *(Claude's call: a new RPM entry in the manifest then gets a repo without a code change.)*
- **The base URL is the stable alias, `repos/current/`** (P1-F7-S2 AC3). The pilot never names a bundle, so a new import needs no repo change.
- **`repo_gpgcheck=0`** because the bundle rebuilds the repo metadata (P1-F6-S2). The vendor signs each package, and dnf checks each one. The architecture's stand-ins table records this.
- **`skip_if_unavailable=0`** makes a missing repo a failure. A silent skip would hide a broken import.
- **The vendor repo files stay, disabled** (P1-F0-S3 AC3). They aren't deleted: `almalinux-release` marks them `%config(noreplace)`, so a deleted file comes back on its next update, enabled. An edited one is kept. *(Claude's call.)*

### 2. The keys

- The bundle carries the vendor keys in `raw/` (P1-F7-S2 assumes this of G5). This design assumes the path `raw/gpg-keys/<product id>.asc`, served at `raw-hosted/raw/<bundle>/gpg-keys/`. The keys came in the drops as `gpg-key` evidence, so they went through the chain.
- The bundle is the newest one in `/var/lib/sc-import/imported/` on tgta-import01, read by the control node.
- AlmaLinux's key is already on the host from its install. For baseos and appstream, the bundle's copy is used if present, else `/etc/pki/rpm-gpg/RPM-GPG-KEY-AlmaLinux-10`. Either way it is checked.
- `pilot_dnf.yml` downloads each key on the pilot, then runs `gpg --show-keys --with-colons` on it.
- The primary key's fingerprint must equal the catalog entry's `verification.gpg_fingerprint`. The fingerprints are read from the repo's `catalog/entries/` on the control node. That is the reviewed catalog's seed.
- Only then is the key copied to `/etc/pki/rpm-gpg/RPM-GPG-KEY-target-a-<product id>` and imported with `rpm --import`.
- A mismatch fails the play before any repo file is written. *(Claude's call: in production, configuration management installs keys from the catalog. Fetching from the store and checking the pin gives the same trust with less to carry.)*

All four repos go through the same check, so they are handled one way.

### 3. HTTPS trust

The lab CA's certificate (`{{ lab_secrets_dir }}/lab-ca.crt`, public) goes to `/etc/pki/ca-trust/source/anchors/lab-ca.crt`, then `update-ca-trust`. dnf then trusts tgta-import01's lab-CA certificate with no per-repo setting. P1-F0-S3 leaves this to S1, by design.

### 4. Reads

The pilot reads anonymously, as P1-F7-S1 allows. If P1-F7-S1 chose a read account, the repo file gains `username` and `password` from a lab secret. That is the only change.

### 5. The checks

`lab/playbooks/pilot_dnf_checks.yml` runs on tgta-pilot01. It is read-only, except for `--refresh` of dnf's cache. Tags:

| Tag | When | Asserts |
|---|---|---|
| `repos` | Any time | Enabled repos are exactly the four `target-a-*`. Every enabled baseurl starts with the store's alias URL. No enabled `mirrorlist` or `metalink`. Every repo has `gpgcheck=1`. Each key's short ID is in `rpm -q gpg-pubkey`. |
| `before` | Before the patch | nginx, nginx-core and nginx-filesystem are at `1.26.3-16.el10_3.1.alma.3`. `dnf updateinfo list` lists `ALSA-2026:100744` for all three. |
| `after` | After the patch | All three are at `1.26.3-16.el10_3.3.alma.1`. The advisory is no longer listed. `rpm -K` on each new package file says the digests and signatures are OK. |
| `runner` | After the install | `gitlab-runner-19.6.1-1` and `gitlab-runner-helper-images-19.6.1-1` are installed. `gitlab-runner --version` prints 19.6.1. Every package dnf added came from a `target-a-*` repo. |
| `modules` | Any time | Records what `dnf module list` prints. See section 6. |

The old builds are G1's `pilot_advisory_old`. S1 adds `pilot_advisory_id` and `pilot_advisory_new` beside them, in `lab/inventory/group_vars/package_mode.yml`. The catalog marks the old build only in a YAML comment, so it can't be read from there. A unit test checks that the advisory is in the entry's `source.advisories`, and that every NEVRA is in its `source.packages`. *(Claude's call: the pair then can't drift from the catalog, and a later pair is a vars change.)*

`rpm -K` needs a package file, and dnf deletes its downloads after installing. So the `after` check runs `dnf download` of the three new builds into `/var/tmp/p1-f8-s1/`, runs `rpm -K` on them, and deletes them.

"Came from a target-a repo" is read from `dnf history info` for the install transaction. That covers dependencies too.

### 6. Modules (AC4)

AC4 says "One AppStream module, if it is in the subset". AlmaLinux 10, like RHEL 10, ships no module streams. So AC4 has nothing to list. The `modules` check records the empty output, and that `repomd.xml` lists no `modules` data. The docx risk "errata and module data survive" is then half proven: errata yes, modules not testable on EL10. See Call 2.

### 7. The patch and the install

The owner's steps are two commands, written in the runbook:

```bash
sudo dnf upgrade --advisory ALSA-2026:100744
sudo dnf install gitlab-runner-19.6.1-1
```

After the install, `systemctl disable --now gitlab-runner` stops the service. Nothing registers it. *(Claude's call: the RPM proves closure; a runner with no GitLab would only log errors.)*

The install is the closure proof. Its dependencies come from AppStream and BaseOS: git, perl and the rest that the catalog carries for it. With only target A's repos enabled, any gap fails the install.

## Interfaces

### Offered to later stories

- `lab/playbooks/pilot_dnf.yml`: configures dnf on any host in G1's group `package_mode`. Idempotent.
- `lab/playbooks/pilot_dnf_checks.yml`, tags `repos`, `before`, `after`, `runner`, `modules`.
- `lab/playbooks/templates/target-a.repo.j2`, and the helper `lab/playbooks/files/pilot_repos.py` (repo list, key check, advisory check).
- `docs/runbooks/patch-a-dnf-host.md`: the owner's two commands. It starts the `docs/runbooks/` folder.
- G1's `pilot_allowed_repos`, set to the four `target-a-*` ids in `lab/inventory/group_vars/package_mode.yml`, so G1's host checks and S1's checks agree.
- Repo IDs `target-a-<product id>`. Key files `/etc/pki/rpm-gpg/RPM-GPG-KEY-target-a-<product id>`.
- For P1-F8-S4: tgta-pilot01 runs nginx-core `1.26.3-16.el10_3.3.alma.1`, installed from `target-a-almalinux-10-appstream`. Its `/usr/sbin/nginx` is the file the walk traces.
- `docs/as-built/07-pilots-and-gate-1.md`: a new stage page. This story creates it with the seven headings, and S2, S3, S5 and S4 add to it.

### Assumed from earlier stories

| From | Owner | What this story assumes |
|---|---|---|
| P1-F7-S1 | G6 | Nexus on tgta-import01, served by Caddy with a lab-CA certificate at `https://10.77.0.140` (443). Raw repo `raw-hosted`. Pilots read anonymously (role `tgt-read`). Var `target_store_url`. Clients outside target A and the PXE VM get 403. |
| P1-F7-S2 | G6 | Each bundle's repos at `raw-hosted/repos/<bundle>/<repo>/`, plus the alias `https://10.77.0.140/repository/raw-hosted/repos/current/<repo>/` (a Caddy rewrite), which moves only after a good import. `<repo>` is assumed to be the product id. Raw files at `raw-hosted/raw/<bundle>/`. State files `/var/lib/sc-import/imported/<bundle>.json`. |
| P1-F6-S2 | G5 | `repos/<product id>/` is a dnf repo with `repodata/` and the vendor `updateinfo` filtered to the files present. The vendor keys are at `raw/gpg-keys/<product id>.asc`, one per RPM entry. G4 promotes each from the drop's `gpg-key` evidence, and G5's lock and layout carry it (settled in the batch overview). |
| P1-F1-S8 | G5 | The merged lock file lists both nginx builds and both gitlab-runner packages, with their dependencies. |
| P1-F0-S3 | G1 | tgta-pilot01 at 10.77.0.141, AlmaLinux 10.3 package mode, in groups `target_a` and `package_mode`. Vendor repo files kept, all `enabled=0`. nginx, nginx-core and nginx-filesystem at the old build, listed as `pilot_advisory_old`. `pilot_allowed_repos` (default `[]`) for S1 to set. gnupg2 installed. No lab CA. The closure report `lab/tools/pilot-closure.sh`. |
| P1-F0-S4 | G1 | If it has merged: firewalld on tgta-import01 accepts 443 from the pilots. |

If P1-F7-S2's alias has another name, only `target_alias` in `target_a.yml` changes.

## Acceptance criteria

1. **Repos (story AC1):** `pilot_dnf_checks.yml --tags repos` passes on tgta-pilot01. Every enabled repo points at tgta-import01, with `gpgcheck=1`, and every key matched its catalog fingerprint before it was imported.
2. **A wrong key is refused:** with one key's expected fingerprint changed in a test run, `pilot_dnf.yml` fails before writing the repo file, and the host's keys and repo file are unchanged.
3. **Advisory listed (story AC2):** `--tags before` passes. Its output shows `ALSA-2026:100744` for the three old nginx packages.
4. **Patched (story AC3):** after `sudo dnf upgrade --advisory ALSA-2026:100744`, `--tags after` passes, including `rpm -K`.
5. **Modules (story AC4):** `--tags modules` records that EL10 has no module streams. The docx risk is marked "errata proven; modules not testable on EL10".
6. **Closure (story AC5):** `sudo dnf install gitlab-runner-19.6.1-1` succeeds with only target A's repos, and `--tags runner` passes.
7. **Idempotent:** a second `pilot_dnf.yml` run reports `changed=0`.
8. **Screenshots (story AC6)** and **design in Obsidian (story AC7)**, as in the live proof.

## The live proof

Run from a fresh lab copy on the PXE VM, `~/p1-f8-s1-lab`. Not between 01:40 and 02:20 UTC.

1. `pilot_dnf.yml --limit tgta-pilot01 --check --diff`. Read the diff: one repo file, four keys, the CA.
2. `pilot_dnf.yml --limit tgta-pilot01`. Then again: `changed=0`.
3. The wrong-key run (AC2), with `-e pilot_key_fingerprint_override=...` on one product.
4. `pilot_dnf_checks.yml --tags repos,before,modules`.
5. Over SSH, `sudo dnf upgrade --advisory ALSA-2026:100744`. Keep the terminal output.
6. `--tags after`.
7. Over SSH, `sudo dnf install gitlab-runner-19.6.1-1`, then `sudo systemctl disable --now gitlab-runner`.
8. `--tags runner`.

**Shown:** the advisory listed, the upgrade transaction naming only `target-a-*` repos, `rpm -K` saying OK, and the runner install's dependency list.

**Screenshots:** nothing new appears in a browser, so the record is text *(Claude's call)*. Three captures of check output go in the vault's `screenshots/P1-F8-S1/`: steps 4, 5 and 7. If G6 added the target Nexus to `lab/tools/screenshots/`, one browse view of `repos/current/` replaces one of them.

## Cost in the lab

- **Disk:** tgta-pilot01 downloads about 600 MB for the runner and nginx, and uses about 1.2 GB installed. Nothing new on the store.
- **Memory:** dnf on a 2 GB host is fine for 67 packages. The check watches for an OOM kill in the journal.
- **Time:** about 20 minutes of live work. Most of it is the 526 MiB helper-images package.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| **The pilot's package set differs from the closure baseline.** `check_closure.py` resolves closures against the two almalinux-bootc images, not a package-mode install. | A dependency present in bootc but absent on pilot01 is missing. The install fails on the pilot. | Task 1 reads G1's closure report (`lab/tools/pilot-closure.sh`) for the runner's closure. A missing package is fixed in the catalog (a pick, or pilot01 as a third baseline), never by hand on the pilot. |
| The bundle carries no vendor keys | The key step has nothing to check | Task 1 checks the bundle's `raw/`. If keys are missing, stop and report: G5 adds them, or Joe picks the fallback in Call 1. |
| `updateinfo` was filtered too hard | `dnf updateinfo list` shows nothing | Task 1 checks the bundle's `updateinfo` holds `ALSA-2026:100744`. That is G5's AC4 area. |
| A BaseOS update brings back a vendor repo file | dnf tries the internet and fails | The vendor files are edited, not deleted. The `repos` check runs after every patch. |
| The alias moves during the patch | dnf sees half of two bundles | P1-F7-S2 moves the alias only after a full import. The proof doesn't overlap an import. |

## Calls for Joe

1. **Where the vendor keys come from.**
   - A, recommended: in the bundle's `raw/gpg-keys/`, checked against the catalog's fingerprint before import. The keys then travel the chain like the packages. The batch now designs this in G4, G5 and G6.
   - B: Ansible copies them from the catalog's `gpg_key_url` on the PXE VM, as a bootstrap.
   - Why A: the target trusts nothing that skipped vetting. If B, G4 and G5 drop the `gpg_key` field and folder, G6's closure check needs another key source, and the key step reads from the PXE VM.
2. **AC4 has nothing to prove on EL10.** AlmaLinux 10 ships no module streams.
   - A, recommended: record it as "not applicable on EL10" and mark the docx risk "errata proven; modules not testable".
   - B: add an AlmaLinux 9 pilot to prove modules. That costs a VM (2 GB), a new catalog entry and its own bundle content.
   - Why A: the lab's fleet is EL10. If B, a new story is needed.
3. **The proof installs gitlab-runner, not GitLab EE** (AC5 allows either). Target A's manifest leaves GitLab EE out on purpose. The runner's 67 packages are a good closure test. If Joe wants GitLab EE, it must be added to target A's manifest, and it adds about 1.4 GB per bundle.

## Claude's calls

- The repo list comes from the manifest, so a new RPM entry needs no code change.
- The vendor repo files are disabled, not deleted, because `noreplace` would bring a deleted one back.
- The advisory pair lives in group vars, with a test that ties it to the catalog entry, because the entry marks the old build only in a comment.
- `rpm -K` runs on a fresh `dnf download`, because dnf keeps no package files.
- The runner's service is stopped after the install, because nothing will register it.
- The record is check output, because nothing new shows in a browser.
- S1 targets G1's `package_mode` group, so its plays never touch the bootc pilot.
- This story creates `docs/as-built/07-pilots-and-gate-1.md`, the first of the five to build.
