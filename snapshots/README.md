# Snapshots of the lab

A snapshot is a readable copy of the lab as it stood on one day. It shows what the lab really held, not only the code that built it.

Each date has its own folder, `snapshots/<date>/`. Inside it, each part of the lab has a folder:

- `<date>/gitlab/`: both lab GitLabs. A read-only playbook, `lab/playbooks/gitlab_snapshot.yml`, made it (PC-F1-S1, #186).
- `<date>/lab/`: the rest of the lab: host configs, Nexus setup, versions, Hyper-V and a proof run (PC-F1-S2, #187). The first one is [2026-12-04/lab](2026-12-04/lab/README.md).

The secret scan in `lab/tools/secret_scan/` cleared each folder before it was committed. A folder only reaches the repo after the scan says `SCAN CLEAN`.

A new date folder comes at the end of Phases 2 and 3. Old folders stay, so you can compare the lab across phases.

Each part has its own `README.md` that says how it was made and what it left out.
