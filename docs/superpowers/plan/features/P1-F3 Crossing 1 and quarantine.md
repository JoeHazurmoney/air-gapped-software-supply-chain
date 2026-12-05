---
type: Plan
description: "Feature P1-F3: the write-only quarantine intake that the DMZ pushes to, Nexus CE quarantine and approved repositories, and the hash-checked intake job."
tags: [architecture-software-supply-chain, feature, phase-1]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-22
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T07:25:08-07:00}
---
# P1-F3 Crossing 1 and quarantine

Phase 1: Foundation. [[architecture-software-supply-chain/plan/phased-plan|Phased plan]]. GitHub label `feature:P1-F3`.

- **Goal:** the DMZ pushes each drop over its one allowed network flow into a write-only intake. Inside the vetting enclave, the drop is checked against its hash list and then loaded into quarantine repositories that only vetting can read.
- **Design reference:** `cross-enclave-architecture.md`, data plane stages 2 and 3, and the risk "Network path into the vetting enclave".
- **Depends on:**
  - P1-F0-S1 (vet-store01);
  - P1-F0-S4 (the DMZ-to-intake flow);
  - P1-F1-S3 (GitLab and its runner);
  - P1-F2-S5 (a drop).
- **Changed 2026-11-21 (plan P.9):** this was a USB media crossing. It is now an isolated network push.

```mermaid
flowchart LR
  subgraph DMZ["DMZ (logically isolated)"]
    acq["acquire job<br/>write-only intake credential"]
  end
  subgraph VET["Vetting enclave"]
    intake["intake-raw<br/>DMZ: add only<br/>no read, list, overwrite, delete"]
    job["intake job (GitLab)<br/>sha256sum -c SHA256SUMS<br/>all or nothing"]
    q["quarantine-raw / quarantine-docker<br/>read: vetting role only"]
    rej["rejected drops<br/>kept for review, never loaded"]
  end
  gw["caddy-intake gateway<br/>PUT to intake-raw only<br/>checks the credential first"]
  acq ==>|"HTTPS push: the only allowed flow<br/>acquire01 to vet-store01 intake port"| gw
  gw --> intake
  intake --> job
  job -->|"pass"| q
  job -->|"fail"| rej
```

## Stories

### P1-F3-S1 Write-only intake, quarantine and approved repositories
- **Status:** done 2026-11-22. [PR #32](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/32) merged by Joe (main `4639ac3`; closed #31). **Issue:** [#31](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/31). **Branch:** `p1-f3-s1-intake`.
- **Story:** As the vetting team, I want a write-only intake for the DMZ, plus separate quarantine and approved repositories with access rules, so that the DMZ can only add untrusted content and untested content can never be pulled by mistake.
- **Decided 2026-11-22 (Joe), AC7 / P.13: Nexus CE behind a Caddy upload-only gateway.** Nexus CE on vet-store01 is the store. The DMZ reaches only `caddy-intake`, never Nexus.
  - **Why a gateway is needed:** the intake is the one place an attacker in the DMZ can touch the vetting enclave. Nexus serves its whole UI and REST API on any port it listens on, so exposing it directly would put all of Nexus's login, API and UI code within the DMZ's reach, with only Nexus's permission checks in the way. The gateway shrinks what the DMZ can reach to one method (`PUT`) on one path (`intake-raw`), and checks the credential before anything is forwarded. Nexus's add-only privilege and "disable redeploy" still apply behind it: two independent layers, so a mistake in either one alone doesn't open the crossing.
  - **Why Caddy:** Joe's choice. Small, a single static binary, automatic TLS from a given lab-CA certificate, and request matchers (method, path, query, basic auth) in a few lines of Caddyfile.
  - **Why not a separate receiver host now (vet-intake01):** Nexus is the target product, and a WebDAV receiver would be thrown away later. The gateway is its own Quadlet, so it can move to vet-intake01 (.132) unchanged when there is RAM for it.
  - vet-store01 was raised from 4 GB to 6 GB of RAM for Nexus (Joe, 2026-11-22).
- **Acceptance criteria** (revised 2026-11-22 for the gateway; the issue has the same list):
  1. Nexus CE runs as a podman Quadlet on vet-store01 at a pinned digest, published on **localhost only**. Its blob store is on the data disk.
     - **Decided 2026-11-21 (Joe):** the Nexus image joins `bootstrap_images` in `lab/inventory/group_vars/all.yml`. It is copied and digest-verified by `bootstrap_images.yml`, as in P1-F1-S3 (decisions F1S3.1-2), so every pre-chain image is in one recorded list. The Caddy image joins it the same way.
  2. Two Caddy Quadlets, with lab-CA certificates:
     - `caddy-intake` (the DMZ-facing intake port): only `PUT /repository/intake-raw/<path>` with no query string, with the `dmz-intake` login checked by Caddy before forwarding. Everything else gets 403 and never reaches Nexus. Each request is logged with its source IP.
     - `caddy-nexus` (vetting enclave): HTTPS to the full Nexus.
  3. The repositories are:
     - `intake-raw`: deployment policy "disable redeploy", strict content type validation **off** (so Nexus doesn't inspect the bytes). The `dmz-intake` service account has **add only**: no read, browse, edit or delete. The intake job's role can read it.
     - `quarantine-raw` and `quarantine-docker`: writable by the intake job, readable **only** by the vetting role.
     - `approved-raw` and `approved-docker`: deployment policy "disable redeploy", writable only by the promotion role, readable by the bundle role.
  4. Tests with the `dmz-intake` credential, through the intake port:
     - uploading a new file → 201; re-uploading the same path → refused;
     - GET, HEAD, listing, DELETE → 403; any other repository, the UI or `/service/rest` → 403;
     - path tricks (`..`, encoded `%2e%2e` and `%2f`) that would leave `intake-raw` → 403;
     - no credential or a wrong one → refused by Caddy, with nothing in Nexus's request log.

     And directly at Nexus, on vet-store01: `dmz-intake` can't read or list `intake-raw` (this proves the second layer).
  5. Anonymous access is off.
  6. The configuration is applied by Ansible through the Nexus REST API and is idempotent.
  7. The `dmz-intake` password is generated in the vetting enclave and handed to the DMZ once, as the protected, masked CI/CD variable `INTAKE_TOKEN` in the DMZ GitLab (P.12). A playbook rotates it, in Nexus and Caddy together.
  8. A job container on acquire01 can reach the intake port. What else it can reach on 10.77.0.x is recorded for P1-F0-S4.
  9. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead. *(Collected 2026-11-22.)*
- **Notes:** Nexus CE's usage limits are far above the lab's needs, which is recorded. Whether Nexus grants a raw `PUT` with the `add` privilege alone is checked first, in a spike. If it also needs read, the gateway still keeps the DMZ from reading, and the result is recorded. S2's drop record takes the source IP from Caddy's log, since Nexus sees only the gateway.

### P1-F3-S2 Intake job: verify and load into quarantine
- **Status:** done (2026-11-24): [PR #44](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/44), merged (main `5c87d5b`). **Issue:** [#43](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/43). **Branch:** `p1-f3-s2-intake`, worktree `Documents\claude-code\asc-p1-f3-s2-intake`. **Record:** [[architecture-software-supply-chain/implementation-notes#P1-F3-S2 Intake job: verify and load into quarantine (2026-11-23 to 24)]].
- **Decided with Joe (2026-11-23):**
  - The record goes to a protected `drops` branch of `bundles` (not main).
  - The source IP comes from a logger on vet-store01 that writes one summary per drop to a new `intake-log` repository.
  - An unsealed drop is deleted 24 hours after its newest file; a rejected drop is kept 7 days; a loaded drop is deleted once its record is pushed.
  - Claude may merge this story's GitLab MRs (and P1-F2-S6's).
- **Changed while building:** AC3's oc-mirror archive moves to P1-F2-S6 (the job already loads any `content/` file by hash). AC4's record goes to the `drops` branch.
- **From P1-F2-S5 (2026-11-24), to settle when this story starts:**
  - **Unsealed drops pile up.** A failed run leaves parts with no `SHA256SUMS`, and the DMZ can't delete them. This job should remove a drop that has no `SHA256SUMS` after a set time. Drops 80 and 81 on vet-store01 are examples.
  - **Each record's `drop_path`** joins it to its file, or for an image to its OCI layout folder.
  - **Nexus already stores each file's sha256,** so `SHA256SUMS` can be checked without downloading the drop. `acquire_drop_checks.yml` (`files/drop_verify.py`) does this.
  - **`SHA256SUMS` is the closed list of the drop.** The intake stops overwrites, not new names. A job retried after a catalog change can add new files to a drop that is already sealed. Never load a file that `SHA256SUMS` doesn't list, or one that arrived after it. **Joe, 2026-11-24: reject the whole drop.**
  - **Test drops to keep** on vet-store01 (Joe, 2026-11-24):
    - 78, 79 and 86 are complete and sealed. Each also had a refused retry of `acquire-raw`.
    - 80 and 87 have no `SHA256SUMS` (rpm failed): only the oci and raw parts.
    - 81 and 88 have no `SHA256SUMS` (over budget): only the raw part.
- **Story:** As the vetting team, I want each pushed drop verified against its hash list before anything is loaded, so that a tampered, partial or swapped transfer is rejected as a whole.
- **Acceptance criteria:**
  1. A GitLab pipeline (`intake-drop`) on vet-git01 runs on a schedule, or by hand, and picks up drops whose `SHA256SUMS` has arrived.
  2. It runs `sha256sum -c SHA256SUMS` and **rejects the whole drop** on any mismatch, missing file or extra file.
  3. On success, it loads content into the quarantine repos, keyed by SHA-256:
     - raw files and RPMs into raw;
     - images into docker, by digest;
     - the oc-mirror archive into raw, as an archive.
  4. A drop record (drop ID, time, file count, total size, SHA256SUMS hash, source IP from the `caddy-intake` request log; changed 2026-11-22, since Nexus sees only the gateway) is committed to the `bundles` project.
  5. Rejected drops are marked and never loaded. Nothing is sent back to the DMZ.
  6. **Negative tests:**
     - a drop with one byte changed is refused, and nothing lands in quarantine;
     - a drop with no `SHA256SUMS` is never picked up.
  7. **Screenshots:** one to three screenshots of what the story built (for example a pipeline, an MR or a settings page) are added to [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under the story's ID, with no secrets visible. If the story has nothing to show on screen, its check output is the record instead.
