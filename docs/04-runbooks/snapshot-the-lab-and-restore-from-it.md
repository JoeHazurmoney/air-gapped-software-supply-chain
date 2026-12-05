# Snapshot the lab and restore from it

This runbook is for the lab admin. It shows how to record the lab on one day. It also says what you can and cannot restore. The word "snapshot" here means a readable record. It does not mean a [Hyper-V](../06-reference/glossary.md#hyper-v) checkpoint.

**Scope:** Lab only. The snapshot tools read this lab's eight VMs and two GitLabs. A production site would use its own records and backups.

## When to use it

- At the end of a phase. New date folders come at the end of Phases 2 and 3, so you can compare the lab across phases.
- Before a teardown, a rebuild or a risky change, when you want a record of what the lab held.
- Before you restore a GitLab. A backup is the way back, and a record is the way to compare.

A snapshot is a copy to read. It is not a copy to restore from. Read "What a snapshot can and cannot do" before you rely on one.

## Before you start

- You need the lab running, a fresh lab copy on the PXE VM (README step 2), and the lab key for Windows. See [find the provisioning VM and run Ansible](find-the-provisioning-vm-and-run-ansible.md).
- Run the GitLab snapshot first, then the as-built record. Never run the two at the same time. The proof in the second one makes pipelines and test data that the first would read as drift.
- Do not start a pipeline while either one runs.
- Check the quiet windows in [plan work around the quiet windows](plan-work-around-the-quiet-windows.md). Reads are allowed in the hourly windows. The 01:40 to 02:35 UTC night window is blocked.
- Never put a secret in a snapshot. The secret scan must say `SCAN CLEAN` before anything reaches the repo.

## What the record holds

```mermaid
flowchart LR
  P["PXE VM<br/>lab copy"] -->|"gitlab_snapshot.yml<br/>GET and git clone only"| G["Both lab GitLabs"]
  P -->|"as_built.yml<br/>reads configs, ports, disks"| H["The lab hosts"]
  W["Windows PC"] -->|"Export-LabAsBuilt.ps1<br/>reads Hyper-V"| V["Hyper-V"]
  P --> S["Secret scan<br/>must print SCAN CLEAN"]
  W --> S
  S --> R[("snapshots/date/<br/>in the repo")]
```

Each date has a folder, `snapshots/<date>/`. It has two parts:

| Part | Made by | Holds |
|---|---|---|
| `gitlab/` | `lab/playbooks/gitlab_snapshot.yml` (PC-F1-S1, #186) | Every project's files, full history, settings and examples of activity, for both lab GitLabs. |
| `lab/` | `as_built.yml`, `Export-LabAsBuilt.ps1`, `as_built_norm.py` and `run_proof.py` (PC-F1-S2, #187) | Host configs, ports, disks, memory, what runs and what booted, each Nexus store's settings, and the Hyper-V setup. |

The first one is `snapshots/2026-12-04/`. Each part has its own `README.md` that says what it left out.

## Step 1: record the GitLabs

Run this on the PXE VM, from a fresh lab copy. It only reads, with read requests and `git clone`.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml
```

The work folder is `.gitlab-snap/<stamp>`.

- Only 01:40 to 02:35 UTC is blocked, and the first task stops there. Start at :00 or :31, so no commit lands mid-run.
- Run it after that day's nightly job is done, so both runs of a pair share one UTC date.
- The play prints every name and email address in the git history. Read the list before you copy anything. If you see an address you do not expect, stop and ask the owner.
- `snap_date` names the date folder. `snap_hosts` limits the run to one GitLab. `snap_keep_raw=true` keeps the raw answers for debugging.

The lab ran it twice on 2026-12-04, at 03:31 and 04:00 UTC. Each run ended with `failed=0` and `CHECK OK: 763 files`. The files total about 17 MB.

## Step 2: scan it for secrets

Run the scan on the PXE VM itself, not inside `run-tools.sh`, because it needs podman.

```bash
bash lab/tools/secret_scan/scan.sh .gitlab-snap/<stamp>/out
```

It must print `SCAN CLEAN` and exit 0. It runs [gitleaks](../06-reference/glossary.md#gitleaks) and a search for every lab secret value. If it does not, stop. Do not copy the folder.

To compare two runs, use the compare command. Each `DIFF` must be new lab activity.

```bash
lab/run-tools.sh python3 -I lab/playbooks/files/gitlab_snapshot.py compare .gitlab-snap/<stamp1>/out .gitlab-snap/<stamp2>/out
```

On 2026-12-04 the compare showed four `DIFF` lines. All came from one vetting pipeline that ran between the runs.

## Step 3: move it to the repo

Do this in Git Bash on Windows, with the lab key. `scp` was not used.

1. On the PXE VM, pack it and note the hash. Run `cd ~/<the lab copy>/.gitlab-snap/<stamp> && tar cf gitlab-snap.tar -C out snapshots && sha256sum gitlab-snap.tar`.
2. On Windows, fetch the file with `ssh`, using `-o BatchMode=yes`, `-o HostKeyAlias=bootc-lab-pxe` and the lab key. Redirect the output to `gitlab-snap.tar`. Run `sha256sum gitlab-snap.tar`. The two hashes must match.
3. Extract it with `tar xf gitlab-snap.tar --force-local -C <empty folder>`. Git Bash needs `--force-local` for a path with a drive letter. Then copy `snapshots/<date>/gitlab` into the repo.
4. In `snapshots/<date>/gitlab`, run `sha256sum -c --quiet SHA256SUMS`. Run `git bundle verify` on each bundle. Keep the longest path from the repo root at 200 characters or fewer, and set `git config core.longpaths true`.

A login without the key makes sshd block the PC for about 10 minutes. The full command line is in `lab/README.md`, step 30.

## Step 4: record the rest of the lab

This is README step 31. Run it only after step 1 above has finished. The full commands are in `lab/tools/as_built/README.md`.

1. **Capture A.** Run `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml` on the PXE VM. It refuses to start from 01:25 to 02:34 UTC. It checks that tgta-import01 is idle before and after it reads that host. Read `INDEX.tsv` and `versions/compare.txt`. Never fix a `DRIFT` by changing the lab.
2. **Hyper-V.** On Windows, run `Export-LabAsBuilt.ps1` with `-OutFile <raw.json>`. Then run `as_built_norm.py hyperv <raw.json> --out-root <folder>`. Copy the result next to capture A.
3. **Proof.** Run `run_proof.py` with `--dry-run`, then for real. It waits for its own windows, and it can take up to four hours.
4. **Capture B.** Run the same command as in step 1.
5. **Compare.** Run `diff -r -x measured -x .raw .as-built/<A> .as-built/<B>`. It must print nothing.
6. **Scan before commit.** Run the file through the redactor, then run `lab/tools/secret_scan/scan.sh <folder>`. It must exit 0. Do this inside the lab copy.

Capture A ran at 04:17 UTC on 2026-12-04, and capture B at 05:01. The proof passed 20 of 20 checks in about 40 minutes. The compare printed nothing.

The `lab_health` check can fail on one known item: vet-store01's Nexus H2 request limit (issue #188). Any other failure is real.

## Restore a GitLab from its backup

This is the one restore the lab has proven. It is not a snapshot. It is a backup that `gitlab_backup.yml` makes inside each GitLab host.

Make a backup:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_backup.yml --limit <host>
```

Restore it, then run the GitLab play again:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_backup.yml --limit <host> -e gitlab_restore=<BACKUP>
lab/run-tools.sh ansible-playbook lab/playbooks/gitlab.yml --limit <host>
```

- A backup is a tar file plus `<BACKUP>_gitlab-secrets.json`, in `/var/lib/gitlab/data/backups/` on the host. The secrets file holds the keys that decrypt CI variables, runner tokens and 2FA. A restore without it loses them.
- `gitlab.rb` and the TLS key are not in the backup. `gitlab.yml` writes them again.
- A restore needs the same GitLab version as the backup. It refuses to run on more than one host, so use `--limit`.
- The tars are pruned after 7 days. The secrets copies are not.
- The playbook header lists the same steps by hand. They end with `gitlab-rake gitlab:doctor:secrets`.

The lab proved this restore on vet-git01 in PR #13 and on dmz-git01 in PR #22.

## What a snapshot can and cannot do

A snapshot is a read-only record. It holds no secrets, because the scan blocks them. So it cannot rebuild a host or the lab. For the way to rebuild, see `docs/05-rebuild/`.

> **Not yet proven.** Restoring a whole VM, or the whole lab, from a snapshot is not proven. The record shows what the lab held, but it holds no secrets and no disk images. No lab run has tried a rebuild from it. The lab's rebuild guidance is in `docs/05-rebuild/`. A teardown deletes the PXE VM, which holds the secrets folder, the lab CA and the registry. Back up the secrets first. See [back up the lab secrets](back-up-the-lab-secrets.md).

> **Not yet proven.** Hyper-V checkpoints are not part of the lab's workflow. The VM script turns automatic checkpoints off. The 2026-12-04 record shows the checkpoint type as Standard. `Stop-Lab.ps1` never saves state. `Start-Lab.ps1` stops if a VM is Saved or Paused. A saved VM resumes with a stale clock, and that breaks TLS against the lab CA. No source says whether a checkpoint restore would work. Do not use one as a backup.

> **Not yet proven.** Backing up anything other than the GitLabs is not covered. Only GitLab has a backup and restore play. The Nexus stores, the PXE VM registry and the media have none in the sources.

## Check it worked

- For a record: `SCAN CLEAN`, `SHA256SUMS` passing, and an empty `diff -r` between two captures.
- For a GitLab restore: `gitlab-rake gitlab:doctor:secrets` reports no errors. Then log in, and open a project that had CI variables. Run `lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml` to check the lab.

## If something goes wrong

- **The scan does not say `SCAN CLEAN`.** Stop. Find the file it names, fix the cause in the lab, and record again. Never copy a folder that failed.
- **The playbook refuses to start.** You are inside a blocked time. Wait until 02:35 UTC for the snapshot, or 02:35 for `as_built.yml`.
- **`compare.rc` is 1.** `DRIFT` or `MISSING` was found. Read it. Do not change the lab to hide it.
- **The two hashes differ after the transfer.** Fetch the tar file again, and check both hashes.
- **`lab_health` fails on the Nexus H2 request limit.** This is known, as issue #188. Any other failure is real.
- **A restore stops on a version mismatch.** Restore needs the same GitLab version as the backup. Use the pinned image for that backup.
- **A secret was found in a committed snapshot.** Stop and tell Joe. Do not push.
