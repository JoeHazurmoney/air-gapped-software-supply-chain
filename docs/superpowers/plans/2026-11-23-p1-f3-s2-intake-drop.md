# P1-F3-S2 The intake job, verify and load into quarantine: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pipeline on vet-git01 checks each sealed drop in `intake-raw`, loads it into quarantine only if all of it passes, records every drop on `bundles`' `drops` branch, and cleans up `intake-raw`.

**Architecture:** A logger on vet-store01 turns `caddy-intake`'s access log into one summary per drop in a new `intake-log` repository. A new GitLab project, `intake`, runs `bin/intake_drop.py` hourly on its own locked runner, in a new `intake-tools` image. The job is split into pure checks (`verify.py`), a Nexus client (`nexus.py`), the ledger (`ledger.py`), and the orchestration (`intake_drop.py`), whose `plan()` decides and whose `run()` acts.

**Tech Stack:** Python 3.12 standard library (distro Python); `unittest`; GitLab CE 19.6.1 CI; Ansible; Nexus CE 3.98.3 REST API; Caddy 2.11.9; skopeo; systemd timers.

**Spec:** `docs/superpowers/specs/2026-11-23-p1-f3-s2-intake-drop-design.md`. Read it before any task. Where this plan and the spec differ, the spec wins; tell the controller.

## Global Constraints

- **Python:** 3.12 compatible, standard library only. No `pip install`. The job runs in `intake-tools` (AlmaLinux 10.3's Python 3.12). The logger runs on vet-store01's host Python (also 3.12).
- **Tests:** `cd lab/seed/intake && python -m unittest discover -s tests -v`, and `cd lab/intake-logger && python -m unittest discover -s tests -v`. Both run on Windows (`python`, 3.14) and in the image (`python3`). Don't use anything newer than 3.12.
- **Output style**, as S2 to S5: `OK …` lines, `ERROR <CODE> …` lines, a summary line, exit 1 on any failure.
- **Never print a password or token.** Not in errors, the job log, git output or URLs. Credentials go in headers, an auth file or the environment, never in argv or a URL.
- **Names:** repository `intake-log`; role `sc-intake-logger`; user `intake-logger`; project `supply-chain/intake`; branch `drops` in `supply-chain/bundles`; runner `vet-git01-intake`, tag `intake`; image `intake-tools`; resource group `intake`.
- **Times:** `INTAKE_UNSEALED_HOURS` default `24`; `INTAKE_REJECTED_DAYS` default `7`. The 24-hour clock starts at the newest file's `blobCreated`. The 7-day clock starts at the record's `handled_at`.
- **Statuses:** `loaded`, `rejected`, `expired-unsealed`, `stray`.
- **Quarantine layout:**
  - a raw file: `quarantine-raw/sha256/<64 hex>/<file name>`;
  - a drop's own files: `quarantine-raw/drops/<drop>/SHA256SUMS`, `…/records/…` and `…/index.json`, with `index.json` written last;
  - images: `quarantine-docker`, repository `<product_id>`.
- **A drop name** matches `^drop-[0-9]{8}-[0-9]+$`. Every other top-level name in `intake-raw` is a stray.
- **Sources:** only a `PUT` with a 2xx status counts as an accepted upload. Refused requests are only counted.
- **A verdict is not an error.** A failed check gives `rejected`. A transient fault raises and fails the job with no record: a Nexus 5xx, a timeout, `OSError`, or a failed `git push`.
- **The PXE VM's lab copy for this story is `~/s2-lab`.** Never use `~/supply-chain` (#40's copy) or `~/s5-lab`. Copy `lab/` and `catalog/` with README step 2's tar-over-ssh, into `~/s2-lab`.
- **`nexus.yml` runs only from this branch** (it has #40's and #42's commits).
- **GitLab MRs** for this story: Claude may merge them (Joe, 2026-11-23). GitHub PRs need Joe.
- **Commits:** Conventional Commits, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write the message to a file and use `git commit -F`.

## Review Focus

1. **File names with `+`, `~` or `^`** (`libstdc++…rpm`). Expect: the quarantine path keeps the name exactly, with no percent-encoding, on `PUT` and `HEAD`. Test in Task 6: `test_put_sends_names_unencoded`.
2. **A `SHA256SUMS` with no lines, or that lists itself, `./x`, `../x` or `/x`.** Expect: `rejected` with `EMPTY_SUMS` or `BAD_PATH`. Never a `loaded` record for zero files. Tests in Task 5: `test_parse_sums_empty`, `test_parse_sums_bad_paths`.
3. **Not enough disk on the runner for the download.** Expect: `ERROR NO_SPACE` before downloading, no record, and the job fails (transient). Test in Task 8: `test_no_space_is_transient`.
4. **The bot token in a failed `git push`'s output.** Expect: the token never appears, because it goes in an `http.extraHeader` from the environment, not in the remote URL. Test in Task 7: `test_push_failure_hides_token`.
5. **Times with `Z`, `+00:00` or fractional seconds,** at exactly 24 hours and 7 days. Expect: consistent UTC parsing, and expiry only when the age is strictly greater than the limit. Test in Task 7: `test_plan_time_edges`.

---

### Task 1: Spikes (inline, lab)

The controller runs this task, not a subagent. Nothing is committed except the findings.

- [ ] **Step 1: The compact task.** As Nexus admin through `caddy-nexus`, try `POST /service/rest/v1/tasks` for type `blobstore.compact`, blob store `default`, daily at 02:30. Record whether CE 3.98.3 accepts it, and the exact JSON body. If it refuses, **stop and tell Joe** (spec: fallback is one UI step).
- [ ] **Step 2: Image push.** Take one image folder from drop 79 (`content/oci/<pid>--<digest16>/`). Download it as admin to `~/s2-spike` on the PXE VM. Push it to `10.77.0.131:5002` with skopeo, as `intake-job`, using an auth file. Find the form that stores each `content[]` manifest by its own digest. Read each one back by digest and check `sha256(raw) == digest`. Record the exact skopeo commands.
- [ ] **Step 3: Delete what the spike pushed** (as admin) and the local folder. Write both findings into this plan, under Task 1, and commit `docs: P1-F3-S2 spike results`.

**Findings (2026-11-24, done):**
- **Compact task: CE 3.98.3 accepts it** (`POST /service/rest/v1/tasks` → 201). `GET /v1/tasks/templates/blobstore.compact` lists its properties: `blobstoreName` (required) and `blobsOlderThan` (days, optional, default 0). `DELETE /v1/tasks/<id>` → 204. Use this body; Task 2 uses it as is:
  ```json
  {"type": "blobstore.compact", "name": "Compact blob store default", "enabled": true,
   "alertEmail": null, "notificationCondition": "FAILURE",
   "frequency": {"schedule": "cron", "cronExpression": "0 30 2 * * ?"},
   "properties": {"blobstoreName": "default"}}
  ```
  - `startDate` with `daily` is read as **milliseconds** (seconds gave 1970). Use `cron`, so no date is needed. (The cron form wasn't tried. If Nexus refuses it, use `daily` with `startDate` in ms and `timeZoneOffset` `"+00:00"`.)
  - Idempotent: find the task by `name` in `GET /v1/tasks`; create it only if missing.
- **Image push: by the layout's ref name.** An S2 image layout's `index.json` lists one manifest per `content[]` entry, each with the annotation `org.opencontainers.image.ref.name` (e.g. `fb454a097fd2-linux-amd64`). skopeo 1.24.1 reads `oci:<dir>:@N` as an index **number**, not a digest. What works, for each `content[]` digest:
  ```
  REF=<index.json manifest whose digest == content digest>.annotations["org.opencontainers.image.ref.name"]
  skopeo copy --quiet --preserve-digests --dest-authfile <auth.json> --dest-cert-dir <dir with ca.crt> \
      oci:<layout>:<REF> docker://<NEXUS_DOCKER>/<product_id>:<digest hex[:16]>
  skopeo inspect --raw --authfile <auth.json> --cert-dir <dir> docker://<NEXUS_DOCKER>/<product_id>@<digest>   # sha256 of stdout == digest
  ```
  - The read-back by digest matched (`sha256:f956cf0b…` for `gitlab-runner-image`). The tag is the manifest digest's first 16 hex characters, so each platform gets its own tag.
  - The auth file is `{"auths": {"<NEXUS_DOCKER>": {"auth": base64("user:password")}}}`, mode 0600. The cert dir holds the lab CA as `ca.crt`.
  - A manifest with no ref-name annotation fails the drop (`IMAGE_PUSH_MISMATCH`).
  - Clean-up as admin: `GET /v1/components?repository=quarantine-docker`, then `DELETE /v1/components/<id>` → 204.

### Task 2: Nexus configuration

**Files:**
- Modify: `lab/inventory/group_vars/nexus_servers.yml` (repositories, roles, users)
- Modify: `lab/playbooks/nexus.yml` (the compact task, from Task 1)
- Modify: `lab/playbooks/templates/Caddyfile-intake.j2` (log roll rules)
- Modify: `lab/playbooks/nexus_checks.yml` (play 2's access matrix; new asserts)

**Interfaces:**
- Produces:
  - `nexus_repositories` gains `{name: intake-log, format: raw, write_policy: ALLOW, strict: false}`. `quarantine-raw` becomes `strict: false`, with a comment giving the spec's reason.
  - `sc-intake-job` gains `raw-intake-raw-delete`, `raw-intake-log-read`, `raw-intake-log-browse`.
  - New role `sc-intake-logger`: `[raw-intake-log-add, raw-intake-log-edit]`. New user `{id: intake-logger, role: sc-intake-logger, password_file: "{{ lab_secrets_dir }}/nexus-intake-logger-password"}`, and a var `intake_logger_password` looked up like `intake_password`.
  - Caddy log block: `output file /var/log/caddy/access.log { roll_size 100MiB  roll_keep 10  roll_keep_for 2160h }`.
  - `nexus.yml` makes the compact task idempotently (find by name `Compact blob store default`, create if missing).

- [ ] **Step 1: Change the vars, template and playbook.** The nexus playbook already creates repositories, roles and users from these lists. Confirm by reading it, and change code only if a field is new.
- [ ] **Step 2: Extend `nexus_checks.yml`.**
  - `dmz-intake` gets 403 on `intake-log` (GET, list, PUT).
  - `intake-logger` can PUT and GET in `intake-log`, and gets 403 everywhere else.
  - `intake-job` can read `intake-log` and DELETE in `intake-raw`, and still can't write `approved-*`.
  - `vetting` can't read `intake-log`.
  - The compact task exists.
  - `quarantine-raw` reports strict validation off.
- [ ] **Step 3: Syntax-check** both playbooks: `lab/run-tools.sh ansible-playbook --syntax-check lab/playbooks/nexus.yml lab/playbooks/nexus_checks.yml`, with no errors.
- [ ] **Step 4: Commit** `feat(intake): Nexus side of the intake job (P1-F3-S2)`.
- [ ] **Step 5 (lab, controller):** copy to `~/s2-lab`. Run `nexus.yml`, then `nexus_checks.yml`, `intake_reach_checks.yml` and `telemetry_proxy_checks.yml`. All pass. A second `nexus.yml` gives changed=0. Only `caddy-intake` restarts, not Nexus.

### Task 3: The intake logger

**Files:**
- Create: `lab/intake-logger/intake_logger.py`
- Create: `lab/intake-logger/tests/test_intake_logger.py`
- Create: `lab/playbooks/intake_logger.yml`
- Create: `lab/playbooks/templates/intake-logger.service.j2`, `lab/playbooks/templates/intake-logger.timer.j2`

**Interfaces:**
- Produces, in `intake_logger.py`:
  - `parse_line(line: str) -> dict | None`: from one Caddy JSON line, `{"ts": <ISO 8601 UTC>, "ip": request.remote_ip, "method", "uri": request.uri, "status": int}`. Returns `None` for a line that isn't JSON or lacks a field.
  - `drop_of(uri: str) -> tuple[str, str] | None`: for `/repository/intake-raw/<top>/<rest>`, returns `(top, rest)`. For a file at the top level, `rest` is `""`. Returns `None` otherwise.
  - `read_new(log_dir: str, state: dict) -> tuple[list[str], dict]`: lines since the saved place. State is `{"inode": int, "offset": int}`. With an empty state, it reads every file from the start: rolled files (`access-*.log`, oldest first), then `access.log`. If the inode changed, it reads the rest of the rolled file that has the old inode, then the new file.
  - `summaries(entries: list[dict], old: dict[str, dict]) -> dict[str, dict]`: merges new entries into each name's summary `{"name": top, "requests": [{"ts","ip","method","path","status"}], "updated": ts}`, where `path` is `rest`. Only names with new lines are returned.
  - `main(argv=None) -> int`: `--log-dir`, `--state`, `--nexus-url`, `--ca`, `--user`, `--password-file`. It PUTs each changed summary to `intake-log/<name>.json`, then saves the state. A failed PUT exits 1 **without** saving the state, so the next run retries.
- Produces, in `intake_logger.yml` (hosts `nexus_servers`):
  - the script at `/var/lib/intake-logger/intake_logger.py` (0700 root), its state in `/var/lib/intake-logger/state.json`;
  - the password in `/etc/intake-logger/password` (0600 root, `diff: false`, `no_log`), and the lab CA in `/etc/intake-logger/lab-ca.crt`;
  - a `oneshot` service with `ProtectSystem=strict`, `ReadWritePaths=/var/lib/intake-logger`, `NoNewPrivileges=yes`, `PrivateTmp=yes`, and a timer `OnCalendar=*-*-* *:*:00` with `Persistent=true`;
  - the Nexus URL is `https://{{ ansible_host }}` (caddy-nexus on the same host).

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_line`: a real-shaped Caddy line (copy the fields from `caddy-intake`'s format: `ts` as a float epoch, `request.remote_ip`, `request.method`, `request.uri`, `status`) parses. Garbage gives `None`.
  - `test_drop_of`: `/repository/intake-raw/drop-20261124-79/content/raw/p/a+b` gives `("drop-20261124-79", "content/raw/p/a+b")`. `/repository/intake-raw/stray.bin` gives `("stray.bin", "")`. `/repository/other/x` and `/service/rest/v1/status` give `None`.
  - `test_read_new_from_start_and_resume`: in a temp dir with `access-2026-11-23T00-00-00.000.log` and `access.log`, the first call returns both files' lines in order. A second call after appending one line returns only that line.
  - `test_read_new_after_roll`: rename `access.log` to a rolled name, append one line to it first, then make a new `access.log` with one line. The call returns both new lines, and none twice.
  - `test_summaries_merge`: old summary with 2 requests plus 1 new gives 3, and `updated` is the newest `ts`.
  - `test_main_keeps_state_on_failed_put`: with a fake server answering 500, `main` returns 1 and the state file is unchanged.
  - `test_main_never_prints_password`: the password from `--password-file` doesn't appear in stdout or stderr, even on a 401.
- [ ] **Step 2: Run them; they fail.** `cd lab/intake-logger && python -m unittest discover -s tests -v`
- [ ] **Step 3: Implement** `intake_logger.py`. Use `http.client.HTTPSConnection` with `ssl.create_default_context(cafile=…)`, and send paths without percent-encoding (the gateway's names are safe).
- [ ] **Step 4: Run the tests; all pass.**
- [ ] **Step 5: Write `intake_logger.yml` and the two templates.** Syntax-check.
- [ ] **Step 6: Commit** `feat(intake): the intake logger, one summary per drop (P1-F3-S2)`.
- [ ] **Step 7 (lab, controller):** run `intake_logger.yml`; then again with changed=0. Within two minutes, `intake-log/drop-20261124-79.json` exists. It has 468 requests: 467 `PUT` 201 and one 409, all from `10.77.0.120`. Each of the seven test drops has a summary.

### Task 4: The `intake-tools` image and the runner template

**Files:**
- Create: `lab/images/intake-tools/Containerfile`
- Modify: `lab/inventory/group_vars/all.yml` (`bootstrap_built_images.intake_tools`)
- Modify: `lab/playbooks/templates/gitlab-runner.container.j2` (`ContainerName={{ __runner.container | default('gitlab-runner') }}`)

**Interfaces:**
- Produces:
  - `intake-tools`: `FROM` the same pinned AlmaLinux 10.3 image as `acquire-tools`. `dnf -y install --setopt=install_weak_deps=False skopeo python3 git-core jq`, then `dnf clean all`. The header comment says what it's for and that only the intake runner uses it.
  - `bootstrap_built_images.intake_tools: {repo: intake-tools, context: lab/images/intake-tools, inputs: [Containerfile], digest: <from the build>}`.
  - A var in `group_vars/gitlab_servers.yml`: `intake_job_image: "{{ bootstrap_ref_base }}/{{ bootstrap_built_images.intake_tools.repo }}@{{ bootstrap_built_images.intake_tools.digest }}"`.
- [ ] **Step 1: Write the Containerfile and the template change.** Existing runners render the same, because the default is `gitlab-runner`.
- [ ] **Step 2: Commit** `feat(intake): intake-tools image (P1-F3-S2)`.
- [ ] **Step 3 (lab, controller):** run `built_images.yml`. It stops for the new pin. Pin the digest in `all.yml`, re-run (changed=0), and commit `chore(intake): pin intake-tools`. Then run `gitlab.yml --limit vet-git01` and `acquire_runner.yml --check --diff`: no change to either existing runner's Quadlet.

### Task 5: `verify.py`, the pure checks

**Files:**
- Create: `lab/seed/intake/bin/verify.py`
- Create: `lab/seed/intake/tests/test_verify.py`

**Interfaces:**
- Produces:
  - `class Reject(Exception)`: `Reject(code: str, message: str, paths: list[str] = (), detail: dict | None = None)`, with the same attributes.
  - `@dataclass(frozen=True) class Asset: path: str; sha256: str; size: int; created: datetime; id: str`. `path` is the full path in the repository, with no leading `/`. `created` is timezone-aware UTC.
  - `parse_time(s: str) -> datetime`: accepts `Z`, `+00:00` and fractional seconds. Always returns aware UTC.
  - `parse_sums(text: str) -> list[tuple[str, str]]`: `(path, sha256)` in file order. Codes: `BAD_SUMS_LINE`, `DUPLICATE_LISTED`, `EMPTY_SUMS` (no lines), `BAD_PATH` (empty, absolute, a `.` or `..` segment, a backslash, or `SHA256SUMS` itself).
  - `accepted_sources(summary: dict) -> dict[str, int]`: IP to the count of 2xx `PUT`s.
  - `refused_count(summary: dict) -> int`.
  - `sums_logged(summary: dict) -> bool`: an accepted `PUT` of `SHA256SUMS` is in it.
  - `quick_check(drop: str, assets: list[Asset], listed: list[tuple[str, str]], summary: dict, sources: set[str]) -> None`. `assets` are the drop's own assets, with full paths (`<drop>/…`). It compares the part after `<drop>/` with the listed paths. Codes, checked in this order: `MISSING_FILE`, `HASH_MISMATCH`, `UNLISTED_FILE`, `ARRIVED_AFTER_SEAL` (any `created` later than `SHA256SUMS`'s), `WRONG_SOURCE` (an accepted source not in `sources`). Each `Reject` names the paths. `HASH_MISMATCH`'s detail maps each path to `{"listed", "actual"}`.
  - `full_check(root: str, listed: list[tuple[str, str]]) -> None`: hashes the files under `root` in 1 MiB blocks. Codes `MISSING_FILE`, `HASH_MISMATCH`, `UNLISTED_FILE` (any file on disk not listed, other than `SHA256SUMS`).
  - `check_coverage(paths: set[str], records: dict[str, dict]) -> None`: S5's rules, ported from `lab/playbooks/files/drop_verify.py` lines 70-107. `records` maps each `records/…` path to its JSON. Codes: `NO_DROP_PATH`, `DROP_PATH_MISSING`, `UNCOVERED_FILE`, `DOUBLY_COVERED_FILE`, `IMAGE_INCOMPLETE`.
  - `image_folders(records: dict[str, dict]) -> list[tuple[str, dict]]`: `(drop_path, record)` for each `oci` record, sorted by `drop_path`.

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_time`: `"2026-11-24T00:07:01Z"`, `"2026-11-24T00:07:01+00:00"` and `"2026-11-24T00:07:01.123456789Z"` (Nexus gives nine digits; truncate to six) give the same second, aware UTC.
  - `test_parse_sums_ok`: two lines in `sha256sum` format.
  - `test_parse_sums_empty`: `""` and `"\n"` raise `EMPTY_SUMS`.
  - `test_parse_sums_bad_paths`: `SHA256SUMS`, `./x`, `a/../b`, `/x`, `a\b` and `""` each raise `BAD_PATH`. One space in place of two raises `BAD_SUMS_LINE`. A repeated path raises `DUPLICATE_LISTED`.
  - `test_quick_check_each_code`: one test per code, built from a small asset list. `WRONG_SOURCE` uses a summary with one accepted `PUT` from `10.77.0.10`. A refused `PUT` from `10.77.0.10` alone does **not** reject.
  - `test_full_check`: a temp folder that matches passes. One flipped byte gives `HASH_MISMATCH`, and an extra file gives `UNLISTED_FILE`.
  - `test_coverage_codes`: the five codes, using records shaped like the real ones (`ecosystem`, `drop_path`, `content[].digest`).
  - `test_sources`: `accepted_sources` counts only 2xx `PUT`s. `sums_logged` is false when the only `SHA256SUMS` request got 409.
- [ ] **Step 2: Run them; they fail.** `cd lab/seed/intake && python -m unittest tests.test_verify -v`
- [ ] **Step 3: Implement `verify.py`.**
- [ ] **Step 4: Run the tests; all pass.**
- [ ] **Step 5: Commit** `feat(intake): drop checks (P1-F3-S2)`.

### Task 6: `nexus.py`, the Nexus client

**Files:**
- Create: `lab/seed/intake/bin/nexus.py`
- Create: `lab/seed/intake/tests/test_nexus.py`

**Interfaces:**
- Consumes: `verify.Asset`, `verify.parse_time`.
- Produces:
  - `class NexusError(Exception)`: a transient fault. The message names the method, path and status, never the password.
  - `class Nexus`: `__init__(self, url: str, user: str, password: str, cafile: str | None, connect=None)`. `connect(host, port)` returns an `http.client.HTTPConnection`-like object; the default is HTTPS with `ssl.create_default_context(cafile=cafile)`.
    - `assets(self, repo: str) -> list[Asset]`: every asset, through `/service/rest/v1/assets` with `continuationToken`.
    - `get(self, repo: str, path: str) -> bytes`.
    - `download(self, repo: str, path: str, dest: str) -> None`: streams to `dest` in 1 MiB blocks.
    - `head(self, repo: str, path: str) -> bool`: 200 gives True, 404 gives False, anything else raises.
    - `put(self, repo: str, path: str, src: str | bytes) -> None`: streams a file, or sends bytes. 201 or 204 is success.
    - `delete(self, asset: Asset) -> None`: `DELETE /service/rest/v1/assets/<id>`. 204 is success; 404 counts as already gone.
  - Paths go into the request line exactly as given, with no percent-encoding.
  - Every 5xx, other unexpected status, `OSError` or `http.client.HTTPException` raises `NexusError`.

- [ ] **Step 1: Write the failing tests**, with a local `http.server.ThreadingHTTPServer` in a thread, as `test_drop.py` does in `dmz-acquire`:
  - `test_assets_paginates`: two pages joined; `created` parsed; `id` kept.
  - `test_put_sends_names_unencoded`: `sha256/<hex>/libstdc++-1.rpm` and `a~b^c` arrive with literal `+`, `~` and `^`.
  - `test_head`: 200 is True, 404 is False, 500 raises `NexusError`.
  - `test_delete_404_ok`.
  - `test_errors_hide_password`: with password `s3cr3t-pw`, a 401 and a 500 raise messages without it.
  - `test_download_streams`: a 3 MiB body lands intact.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement `nexus.py`.**
- [ ] **Step 4: Run the full suite; all pass.**
- [ ] **Step 5: Commit** `feat(intake): Nexus client (P1-F3-S2)`.

### Task 7: The ledger and the plan

**Files:**
- Create: `lab/seed/intake/bin/ledger.py`
- Create: `lab/seed/intake/bin/intake_drop.py` (`Config`, `Action`, `plan()`; Task 8 adds the rest)
- Create: `lab/seed/intake/tests/test_ledger.py`, `lab/seed/intake/tests/test_plan.py`

**Interfaces:**
- Consumes: `verify.Asset`, `verify.parse_time`, `verify.sums_logged`.
- Produces, in `ledger.py`:
  - `class LedgerError(Exception)`: a transient fault.
  - `class Ledger`: `__init__(self, workdir: str, remote_url: str, token: str, cafile: str | None, branch: str = "drops", git: str = "git")`.
    - `clone(self) -> None`: a shallow clone of `branch`. The token goes only in `GIT_CONFIG_*` environment variables as `http.extraHeader: Authorization: Bearer <token>`, never in the URL or argv. `http.sslCAInfo` is `cafile`.
    - `records(self) -> dict[str, dict]`: reads `drops/*.json`. The key is the drop name. Strays are under `strays/` and aren't returned.
    - `write(self, record: dict, stray: bool = False) -> str`: writes `drops/<name>.json` or `strays/<name>-<YYYYmmddTHHMMSSZ>.json`, sorted keys and 2-space indent, and returns the path.
    - `commit_push(self, message: str) -> None`: commits as `intake-bot <intake-bot@vet-git01>` and pushes. A failure raises `LedgerError`, whose message has git's output with the token removed.
- Produces, in `intake_drop.py`:
  - `@dataclass class Config: unsealed_hours: float = 24; rejected_days: float = 7; sources: frozenset = frozenset(); dry_run: bool = False`. `Config.from_env(env)` reads `INTAKE_UNSEALED_HOURS`, `INTAKE_REJECTED_DAYS`, `INTAKE_SOURCES` (comma- or space-separated) and `INTAKE_DRY_RUN` (`true` only). A bad or negative number raises `ConfigError("BAD_CONFIG", message)`, a `ValueError` subclass with `.code`. `main` prints it as `ERROR BAD_CONFIG …` and returns 1.
  - `@dataclass class Action: kind: str; name: str; assets: list[Asset]; reason: str = ""`. The kinds are:
    - `check` (sealed, no record, log summary has the seal);
    - `wait-log` (sealed, no record, no seal in the log yet, within the window);
    - `reject-no-log` (the same, past `unsealed_hours` since the seal's `created`);
    - `expire` (unsealed, no record, newest `created` older than `unsealed_hours`);
    - `stray` (a non-drop name, newest older than `unsealed_hours`);
    - `redelete` (record `loaded`, the drop's own files still there);
    - `late` (any record, files newer than the record's `handled_at`, older than `unsealed_hours`);
    - `remove-rejected` (record `rejected`, `handled_at` older than `rejected_days`, files still there);
    - `keep` (nothing to do yet; for the summary).
  - `plan(assets: list[Asset], records: dict[str, dict], summaries: dict[str, dict], now: datetime, cfg: Config) -> list[Action]`: groups `intake-raw` assets by their first path segment, and returns one action per name (`late` can sit beside `redelete` or `remove-rejected`, as a second action for the same name). Drops come in name order, then strays. Ages compare with `>`, strictly.

- [ ] **Step 1: Write the failing tests** for the ledger: `test_clone_and_records`, `test_write_names`, `test_push_failure_hides_token`. Use a local bare git repo as the remote (`git init --bare` in a temp dir, with a `drops` branch). For the token test, use a remote that rejects the push (a pre-receive hook that exits 1). Check that the token isn't in the raised message.
- [ ] **Step 2: Write the failing tests** for `plan` in `test_plan.py`, one per kind, plus:
  - `test_plan_time_edges`: an unsealed drop exactly 24 hours old is `keep`, and 24 h + 1 s is `expire`. A reject exactly 7 days old is `keep`, and 7 d + 1 s is `remove-rejected`.
  - `test_plan_test_drops`: the seven test drops as they are on vet-store01. 78, 79 and 86 are sealed with summaries, and 80, 81, 87 and 88 have no `SHA256SUMS`, all over 24 hours old. They give three `check` and four `expire`.
  - `test_plan_checks_folder_is_stray`: `checks/<ts>/new.bin` gives `stray` after 24 hours.
  - `test_config_from_env`: the defaults; `INTAKE_DRY_RUN=TRUE` isn't true (only `true`); `INTAKE_UNSEALED_HOURS=x` and `-1` raise `ConfigError` with code `BAD_CONFIG`.
- [ ] **Step 3: Run them; they fail.**
- [ ] **Step 4: Implement `ledger.py` and `plan()`.**
- [ ] **Step 5: Run the full suite; all pass.**
- [ ] **Step 6: Commit** `feat(intake): ledger and run plan (P1-F3-S2)`.

### Task 8: The run: check, load, record, clean up

**Files:**
- Modify: `lab/seed/intake/bin/intake_drop.py`
- Create: `lab/seed/intake/tests/test_run.py`

**Interfaces:**
- Consumes: Tasks 5 to 7. Task 1's skopeo commands.
- Produces, in `intake_drop.py`:
  - `class Skopeo`: `__init__(self, docker_host: str, user: str, password: str, cafile: str | None, run=subprocess.run)`. It writes a temporary auth file (0600) and a cert dir, and deletes both in `close()`.
    - `push_image(self, layout_dir: str, repo: str, record: dict) -> list[dict]`: pushes as Task 1 found. Returns `[{"platform", "digest", "tag"}]`. It reads each manifest back by digest and checks its sha256. A mismatch raises `verify.Reject("IMAGE_PUSH_MISMATCH")`; a failed command raises `NexusError`.
  - `check_drop(nexus, drop: str, assets: list[Asset], summary: dict, cfg: Config, workdir: str) -> tuple[list[tuple[str,str]], dict[str,dict]]`: steps 3.2 to 3.5 of the spec, in that order. It returns `(listed, records)` or raises `Reject`. Before downloading, it checks free space in `workdir`: the drop's total size × 1.1 must fit, or it raises `NexusError("NO_SPACE …")`.
  - `load_drop(nexus, skopeo, drop: str, workdir: str, listed, records) -> dict`: the spec's step 3.7, from the checked copy only. It returns the index: `{"drop", "files": {drop_path: "sha256/<hex>/<name>"}, "images": {drop_path: [{"platform","digest","tag"}]}}`. It skips a `PUT` when `head()` is true. `index.json` is written last.
  - `make_record(drop, status, assets, summary, now, env, reasons=(), index_path=None) -> dict`, with these fields (the checks playbook reads them):
    - `schema` (1), `name`, `status`, `handled_at` (ISO UTC);
    - `pipeline_url` (`CI_PIPELINE_URL`) and `tools_image` (`INTAKE_TOOLS_IMAGE`);
    - `file_count`, `total_size`, `sums_sha256` (`null` when there's none);
    - `sources` (ip to count), `refused` (int);
    - `reasons`: a list of `{"code", "message", "paths", "detail"}`;
    - `index` (`quarantine-raw/drops/<drop>/index.json`, or `null`);
    - `late_arrivals` (a list of `{"path", "created"}`) and `intake_removed_at` (`null` or ISO UTC).
  - `run(actions, nexus, ledger, skopeo, summaries, cfg, now, env, workdir) -> int`: carries out each action, in order:
    - `check`: `check_drop`. A `Reject` writes a `rejected` record. Otherwise it runs `load_drop`, writes a `loaded` record, pushes, then deletes the drop's assets.
    - `reject-no-log`: writes a `rejected` record with `NO_GATEWAY_LOG`.
    - `expire` and `stray`: write the record, push, then delete.
    - `redelete`: delete.
    - `late`: append to the record's `late_arrivals`, push, then delete those assets.
    - `remove-rejected`: delete, then set `intake_removed_at`, then push.
    - **One commit and push per drop**, before its deletes.
    - It prints `OK <name> <status>` or `ERROR <CODE> <name> …` per action, then a summary line.
    - A transient fault stops the run and returns 1, with nothing written for that drop.
    - With `cfg.dry_run`, it prints `PLAN <kind> <name> <reason>` per action and calls nothing that writes.
  - `main(argv=None, env=None) -> int`. It reads `NEXUS_URL`, `NEXUS_DOCKER`, `LAB_CA`, `INTAKE_JOB_USER`, `INTAKE_JOB_PASSWORD`, `BUNDLES_URL` and `BUNDLES_TOKEN`. It lists `intake-raw`, fetches `intake-log/<name>.json` for each name (a 404 means no summary yet), clones the ledger, runs `plan`, then `run`.

- [ ] **Step 1: Write the failing tests** with an in-memory `FakeNexus` (same methods as `Nexus`, with a call log and an injectable fault), a `FakeSkopeo` and a `FakeLedger`:
  - `test_good_drop_loads`: every content file is under `sha256/…`, and the image was pushed. `index.json` is the last `put`. There's one `loaded` record, and the push comes before the first delete.
  - `test_reject_writes_nothing_to_quarantine`: one hash mismatch gives `rejected`, with zero `put`s to `quarantine-*` and no deletes.
  - `test_transient_fault_leaves_no_record`: a `NexusError` on the third `put` gives return 1, no record, and no deletes.
  - `test_loaded_skip_existing`: a file whose quarantine path already exists isn't put again.
  - `test_dry_run_writes_nothing`: the fakes record no writes, and stdout has one `PLAN` line per action.
  - `test_expire_and_stray_record_then_delete`.
  - `test_late_bytes_never_loaded`: files under a `loaded` name are deleted and listed in `late_arrivals`, and never put to quarantine.
  - `test_remove_rejected_sets_removed_at`.
  - `test_no_space_is_transient`: free space below the drop's size gives `ERROR NO_SPACE`, no record, and return 1.
  - `test_main_never_prints_secrets`: with all the env secrets set to known strings, none appears in stdout or stderr.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite; all pass.**
- [ ] **Step 5: Commit** `feat(intake): check, load, record and clean up (P1-F3-S2)`.

### Task 9: The GitLab side

**Files:**
- Create: `lab/seed/intake/.gitlab-ci.yml`, `lab/seed/intake/README.md`
- Modify: `lab/inventory/host_vars/vet-git01.yml` (`gitlab_projects`, `gitlab_seeds`)
- Modify: `lab/inventory/group_vars/gitlab_servers.yml` (intake vars)
- Create: `lab/playbooks/intake_job.yml`

**Interfaces:**
- Produces:
  - `gitlab_projects` gains `{name: intake, description: "Intake job: verify drops and load quarantine (P1-F3-S2)", pipeline_must_pass: true}`. `gitlab_seeds` gains `{project: intake, marker: .gitlab-ci.yml, title: "Seed the intake job (P1-F3-S2)", sources: [{dir: lab/seed/intake, prefix: ""}]}`.
  - `.gitlab-ci.yml` has two jobs:
    - `unit-tests` runs on every pipeline, with tags `[podman, vetting]`, image `$INTAKE_TOOLS_IMAGE` and `python3 -m unittest discover -s tests -v`.
    - `intake-drop` runs only for `schedule` or `web` on the protected default branch (copy `dmz-acquire`'s workflow rules). It has tags `[intake]`, `resource_group: intake`, `timeout: 3h`, and `needs: [unit-tests]`. It runs `python3 bin/intake_drop.py`.
    - Defaults at the top: `INTAKE_UNSEALED_HOURS: "24"`, `INTAKE_REJECTED_DAYS: "7"`, `INTAKE_DRY_RUN: "false"`. A comment gives each time's reason, from the spec, and the production advice.
  - `intake_job.yml`, hosts `vet-git01`, in this order:
    1. pull `intake_job_image`;
    2. register runner `vet-git01-intake` as a project runner on `intake`, with tags `[intake]`, `run_untagged: false`, `access_level: ref_protected` and `locked: true`, through `tasks/gitlab_runner_token.yml`;
    3. render its config with `__runner: {name: vet-git01-intake, container: gitlab-runner-intake, config_dir: /var/lib/gitlab-runner-intake/config, image: "{{ intake_job_image }}", rootless: false, cache: false, …}`, and a Quadlet `gitlab-runner-intake.container`;
    4. on `bundles`, create the `drops` branch from `main` if it's missing, and protect it: push 30, merge 40, no force push;
    5. a project access token on `bundles`, `intake-bot`, Developer, scope `write_repository`, 365 days. It's kept in `{{ lab_secrets_dir }}/vet-git01-bundles-bot-token`, and made again only when `GET /personal_access_tokens/self` refuses it;
    6. the `intake` CI variables, all protected: `NEXUS_URL`, `NEXUS_DOCKER` (`10.77.0.131:5002`), `LAB_CA` (file), `INTAKE_JOB_USER`, `INTAKE_JOB_PASSWORD` (masked), `BUNDLES_URL`, `BUNDLES_TOKEN` (masked), `INTAKE_SOURCES` (the `ansible_host` of group `acquire`) and `INTAKE_TOOLS_IMAGE`;
    7. the schedule `intake-drop`, cron `17 * * * *`, with `active: "{{ intake_schedule_active | default(true) }}"`.
    - A second run gives changed=0.
- [ ] **Step 1: Write the files.** Syntax-check `intake_job.yml`. Lint the CI file with `python -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" lab/seed/intake/.gitlab-ci.yml` (on the PXE VM, where pyyaml exists).
- [ ] **Step 2: Commit** `feat(intake): intake project, runner, ledger branch and schedule (P1-F3-S2)`.
- [ ] **Step 3 (lab, controller):**
  - Run `gitlab.yml --limit vet-git01` to create the project.
  - Run `gitlab_seed.yml -e '{"gitlab_seed_update":["intake"]}' -e gitlab_seed_merge=true` (Joe allowed merging S2's MRs).
  - Run `intake_job.yml -e intake_schedule_active=false`, then again with changed=0.
  - `unit-tests` passes in the MR pipeline.
  - The runner is online, locked, `ref_protected` and tagged `intake`.
  - `gitlab_checks.yml --limit vet-git01` still passes.

### Task 10: The checks

**Files:**
- Create: `lab/playbooks/intake_drop_checks.yml`
- Create: `lab/playbooks/files/make_test_drop.py`
- Modify: `lab/README.md` (S2: what the job does, the times and why, how to run it by hand and in report-only mode, how to read the ledger)

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `make_test_drop.py <out_dir> <drop name> <case>`: builds a tiny drop in S5's layout. It has one raw file and its record, plus one minimal OCI image (config, one gzip layer, a manifest, `index.json`, `oci-layout`) and its record. The records match the schema's required fields. It writes `SHA256SUMS`. The cases:
    - `good`;
    - `byte-flipped` (one byte of the raw file changed after hashing);
    - `extra` (an unlisted file);
    - `missing` (a listed file not uploaded);
    - `late` (a file uploaded after `SHA256SUMS`);
    - `unsealed` (no `SHA256SUMS`).
    It prints the upload order, one path per line, with `SHA256SUMS` last except for `late`.
  - The playbook uploads synthetic drops through `caddy-intake` as `dmz-intake`, from a rootless container on acquire01, as `intake_reach_checks.yml` does. The `wrong-source` case is uploaded from the PXE VM. Synthetic names are `drop-<today>-9<6 digits>`, so they sort after real drops and never collide.
  - It sets the schedule inactive at the start and restores it at the end (`always:`). It triggers `intake-drop` with `POST /projects/:id/pipeline` and variables, and waits for the result.

- [ ] **Step 1: Write the playbook** for the spec's checks 1 to 13 (including 12a, 12b and 12c), in that order:
  - 12b stops caddy-nexus during a run, then starts it again in an `always:`;
  - 12c runs the compact task through the API and compares `GET /v1/blobstores/default/quota-status` or the blob store's `totalSizeInBytes` before and after.
- [ ] **Step 2: Commit** `test(lab): intake drop checks (P1-F3-S2)`.
- [ ] **Step 3 (lab, controller):** run it.
  - **Check 1 (report-only) must pass before checks 2 and 3,** which use up the test drops.
  - All pass. Then run the S1 and S5 checks (`nexus_checks.yml`, `intake_reach_checks.yml`, `acquire_drop_checks.yml` check 7 only), and `telemetry_proxy_checks.yml`. All pass.
  - Turn the schedule on: `intake_job.yml` with changed=1, then changed=0.

### Task 11: Records, notes, screenshots and the PR (controller)

**Files:**
- Modify: `cross-enclave-architecture.md` (data plane stage 3 as built; the cleanup times and their reasons; the risk "incomplete drops" now handled)
- Modify: `lab/tools/screenshots/pages.json` (P1-F3-S2 pages)
- Vault:
  - `implementation-notes.md` (a "P1-F3-S2" section with Decisions, Runbook, Issues, Result, Story seeds);
  - the P1-F3 feature note (S2 status; AC3's oc-mirror moved to S6; AC4's `drops` branch);
  - `screenshots/Screenshots.md`;
  - the handoff note.

- [ ] **Step 1:** Take 1 to 3 screenshots with no secrets: the `intake-drop` pipeline, a record on `drops`, and `quarantine-raw` in Nexus.
- [ ] **Step 2:** Write the notes. Commit the repo files: `docs: P1-F3-S2 as built`.
- [ ] **Step 3:** Request the final whole-branch review (Opus), fix what it finds, and re-run the affected checks.
- [ ] **Step 4:** Push, then open the PR: title `feat(intake): verify drops and load quarantine (P1-F3-S2)`, body `Closes #43`, with `--body-file`. Note in the body that it stacks on #42 and #40.
