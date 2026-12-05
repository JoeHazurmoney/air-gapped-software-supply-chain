# GitLab snapshot, 2026-12-04

## What this is

A readable copy of both lab GitLabs, dmz-git01 and vet-git01. It holds all 9 projects: their files, their full
history, their settings and examples of their activity. Read it to see what the lab really held,
not only the Ansible that built it.

No person typed these files. A read-only playbook made them from the GitLab APIs. Each kept field
is on a named list, so a field GitLab adds later is left out, not copied. No secret value is in
here, and a scan checked that before the files left the PXE VM.

## How it was made

On the PXE VM, from the lab copy:

    lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml

The playbook only sends GET requests and runs `git clone`. The helper `lab/playbooks/files/gitlab_snapshot.py`
turns the answers into these files. Then `lab/tools/secret_scan/scan.sh` scans them.

## What each file is

- `SHA256SUMS`: a checksum of every file below, so a copy can be checked with `sha256sum -c`.
- `snapshot.yaml`: when it was made, the GitLab versions, the limits and the records used.
- `<host>/instance.yaml`: the GitLab version, instance variable names, users and the token list.
- `<host>/group.yaml`: the group, its members, variable names and access tokens.
- `<host>/runners.yaml`: each runner, with its tags, flags and projects.
- `<host>/<project>/tree/`: the default branch, as plain files.
- `<host>/<project>/<project>.bundle`: every branch and tag, with full history.
- `<host>/<project>/refs.yaml`: each branch and tag, and its commit.
- `<host>/<project>/settings.yaml`: settings, protection, variable names, schedules, members and more.
- `<host>/<project>/merge-requests/`: the newest merged merge requests, each with notes and approvals.
- `<host>/<project>/pipelines.yaml`: the newest pipelines, with their jobs.
- `<host>/<project>/job-logs/`: one cut and redacted log for each job name.
- `dmz-git01/acquire/records/`: the files the newest nightly acquisition wrote, exactly as it wrote them.

Variables and tokens show names and flags only, never a value.

## What was left out, and why

- Values of any CI/CD variable, token, password or key. They are secrets.
- Application settings and webhooks. Both can hold secrets, and neither shapes the design.
- Deploy keys, issues, wikis, the container and package registries, and audit events. The lab
  does not use them for the design.
- Job artifacts, except the acquisition records. They are large.
- So the vetting job's full SBOMs and vulnerability scans are not here. Phase 1 makes these
  files for each image and RPM, as job artifacts that GitLab keeps for 30 days. The reviewer
  pages that show their results are on the `vetting` branch of `vet-git01/bundles`. Clone
  `bundles.bundle` to read them. A fuller way to present the results is Phase 2 work. See
  `docs/03-as-built/04-vetting-recheck.md`.
- Anything that would start a pipeline. The snapshot only reads what exists.
- Counted when the run was planned: 0 deploy keys and 0 webhooks.

## Which repo files built each project

- dmz-git01, every project: `lab/playbooks/gitlab.yml`, `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/host_vars/dmz-git01.yml`
- dmz-git01/catalog: `catalog/`, `lab/seed/dmz-catalog/`, `lab/playbooks/gitlab_seed.yml`
- dmz-git01/acquire: `lab/seed/dmz-acquire/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/acquire_runner.yml`, `lab/playbooks/acquire_pull_secret.yml`, `lab/playbooks/intake_credential.yml`
- vet-git01, every project: `lab/playbooks/gitlab.yml`, `lab/inventory/group_vars/gitlab_servers.yml`, `lab/inventory/host_vars/vet-git01.yml`
- vet-git01/catalog: `catalog/`, `lab/seed/catalog/`, `lab/playbooks/gitlab_seed.yml`
- vet-git01/manifests: `lab/seed/manifests/`, `lab/playbooks/gitlab_seed.yml`
- vet-git01/bundles: `lab/playbooks/intake_job.yml`, `lab/playbooks/vetting_job.yml`, `lab/playbooks/release_job.yml`
- vet-git01/intake: `lab/seed/intake/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/intake_job.yml`
- vet-git01/vetting: `lab/seed/vetting/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/vetting_job.yml`
- vet-git01/promotions: `lab/playbooks/promotion_job.yml`
- vet-git01/release: `lab/seed/release/`, `lab/playbooks/gitlab_seed.yml`, `lab/playbooks/release_job.yml`, `lab/playbooks/bundle_job.yml`, `lab/playbooks/media_job.yml`

## The limits used

- `snap_mr_limit` = 30: the newest merged merge requests kept for each project.
- `snap_pipeline_limit` = 10: the newest pipelines kept for each project.
- `snap_jobs_limit` = 100: the newest finished jobs read for each project. A job name with no run
  in the newest 100 jobs has no log.
- Each log keeps its first 1500 and last 1500 lines, with a marker line between.
  `job-logs/index.yaml` gives the cut and the number of things redacted for each log.
- The acquisition records come from a nightly that finished at most 26 hours before the run.
- Every other list was read as one page of 100. A full page stops the run.
- No path is over 200 characters from the repo root. On Windows, run `git config core.longpaths true`
  before you check this folder out.
