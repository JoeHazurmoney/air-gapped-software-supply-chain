# P1-F8-S2 Container Image from the Target Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tgta-pilot02 pulls gitlab-runner by the lock file's digest from target A's registry and runs it with no network. An image outside target A's manifest is not there to pull.

**Architecture:**
- `resolved_images.py` turns the imported bundle's `resolved.yaml` into references by digest.
- `pilot_image.yml` installs the lab CA for the registry and a containers policy that rejects other registries.
- `pilot_image_checks.yml` is read-only, tagged `trust`, `pull`, `run` and `absent`.

**Tech Stack:** Ansible through `lab/run-tools.sh`; Python 3.12 with PyYAML; podman and curl on the bootc pilot.

**Spec:** `docs/superpowers/specs/2026-11-27-p1-f8-s2-container-pull-design.md`. Read it first. It is the authority where this plan is silent.

**Base:** main after P1-F7-S1, P1-F7-S2 (G6), P1-F6-S2 and P1-F1-S8 (G5), and P1-F8-S1 have merged, with one bundle imported. Branch `<n>-p1-f8-s2-container-pull`.

## Global Constraints

- **Every pull in the proof names a digest** from `resolved.yaml`, except the one negative pull of `:latest`.
- **No `--tls-verify=false`.** A "not found" must be the registry's answer, never a TLS or login error.
- **Read-only on the store.** The pilot's only change is `/etc/containers/` and a pulled image it removes.
- **Helper:** `python3 -I {{ playbook_dir }}/files/resolved_images.py`, on the control node. Standard library plus PyYAML.
- **Unit tests** run with S1's runner pattern on the PXE VM (Task 2).
- **Live work is gated** (Task 5). Not between 01:40 and 02:20 UTC.
- **Commits:** Conventional Commits ending in `(#TBD)`, a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `git commit -F`.
- **Writing:** plain words, sentences of 30 words or fewer. Never mention government or military.

## Plan's calls (tell Joe at the end)

1. **The newest imported state file picks the bundle,** through S1's `pilot_repos.py latest-imported`. This matches what the alias points at.
2. **Errors are matched as text** (`manifest unknown`, `name unknown`, `Source image rejected`). podman has no exit code per cause.
3. **The policy template writes JSON with `to_nice_json`,** so it is always valid JSON.

## Review Focus

1. **A negative pull that fails for the wrong reason** (401, TLS, refused). It must fail the check. Task 4, the `absent` tag; Task 3, `test_classify_pull_error`.
2. **The lock's index digest used in place of the platform digest.** Task 3, `test_platform_digest_is_chosen`.
3. **The policy breaking the bootc timer** before S3. Task 5, step 4.

---

## File Structure

- `lab/playbooks/files/resolved_images.py` (new), `lab/playbooks/files/tests/test_resolved_images.py` (new), `lab/playbooks/files/tests/fixtures/resolved-target-a.yaml` (new).
- `lab/playbooks/pilot_image.yml` (new), `lab/playbooks/pilot_image_checks.yml` (new), `lab/playbooks/templates/containers-policy.json.j2` (new).
- `lab/inventory/hosts.yml`: group `target_a_image_pilots`. `lab/inventory/group_vars/target_a_image_pilots.yml` (new).
- Docs: `docs/as-built/07-pilots-and-gate-1.md`, `lab/README.md`, `cross-enclave-architecture.md`.

---

### Task 1: The gate. Merge main and check every Interface

- [ ] **Step 1:** `git fetch && git merge origin/main`. Confirm P1-F7-S1, P1-F7-S2, P1-F6-S2, P1-F1-S8 and P1-F8-S1 have merged. If not, stop and report.
- [ ] **Step 2: Re-check each assumed Interface** (spec table) in the merged code and on the store (read-only, from the PXE VM):
  - The registry address and repo name in `target_a.yml`, and whether pulls are anonymous.
  - How P1-F7-S2 names images (assumed `<product id>`), its state files in `/var/lib/sc-import/imported/`, and `raw-hosted/bundles/<bundle>/resolved.yaml`.
  - `resolved.yaml`'s real shape for an OCI entry. G5's design gives `{ref, version, index_digest, platform, digest, size, store}`. **`digest` must be the linux/amd64 platform manifest.** If not, stop and report to G5.
  - `curl` the registry for a made-up repo, anonymously. Record the HTTP code and body. If it isn't 404 with `NAME_UNKNOWN` or `MANIFEST_UNKNOWN`, stop and report (spec risk 2).
- [ ] **Step 3:** Copy a real `resolved.yaml` into the fixture, cut to two OCI entries and one RPM entry. Check it holds no secret.

### Task 2: The test runner

- [ ] **Step 1:** Copy S1's runner to `.superpowers/sdd/2026-11-27-p1-f8-s2-container-pull/run-tests.sh` (git-excluded). Set `WT` and the remote folder `~/p1-f8-s2-test`. Keep the `helpers` target.
- [ ] **Step 2:** `bash <runner> all`. Expected: PASS.

### Task 3: `resolved_images.py`

**Files:**
- Create: `lab/playbooks/files/resolved_images.py`, `lab/playbooks/files/tests/test_resolved_images.py`, the fixture

**Interfaces:**
- `images(resolved: dict, platform: str = "linux/amd64") -> list[dict]`: one dict per OCI entry and version, `{product_id, version, platform, digest, ref}`. `ref` is `<registry>/<product id>@<digest>`; the registry is passed to the CLI. Raises `ValueError` if an entry has no digest for `platform`.
- `classify_pull_error(stderr: str) -> str`: `"absent"` (`manifest unknown`, `name unknown`), `"rejected"` (`Source image rejected`), `"auth"` (`unauthorized`, `401`, `403`), `"tls"` (`x509`, `certificate`), else `"other"`.
- CLI: `images --resolved F --registry R [--entry ID]` prints JSON; `classify` reads stderr text on stdin and prints the class.
- Group vars, `target_a_image_pilots.yml`:
  ```yaml
  pilot_image_entry: gitlab-runner-image
  pilot_image_version_text: "19.6.1"
  pilot_absent_images:
    - "{{ target_registry }}/gitlab-ee-image@sha256:99ccafa84e79e0979226a2476930ded6c71fb72454da8f1a82c4e4255aa6f776"
    - "{{ target_registry }}/gitlab-ee-image:19.6.1-ee.0"
    - "{{ target_registry }}/gitlab-runner-image:latest"
  pilot_policy_extra_scopes: ["{{ lab_registry }}/bootc"]
  ```

- [ ] **Step 1: Failing tests:**
  - `test_platform_digest_is_chosen`: with the fixture, gitlab-runner-image's digest is `sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b`, not the index `sha256:d10e5671…`.
  - `test_ref_is_by_digest`: the ref is `10.77.0.140:5000/gitlab-runner-image@sha256:939239e4…`, with no tag.
  - `test_rpm_entries_are_skipped`: the RPM entry gives no image.
  - `test_missing_platform_raises`: `platform="linux/arm64"` raises `ValueError` naming the entry.
  - `test_classify_pull_error`: one sample stderr per class, from real podman 5 messages, gives the right class.
  - `test_absent_list_is_not_in_the_manifest`: no product in `pilot_absent_images` (other than `gitlab-runner-image:latest`) is in `lab/seed/manifests/target-a.yaml`.
- [ ] **Step 2:** `bash <runner> helpers`. Expected: FAIL.
- [ ] **Step 3: Implement.** Adapt the reader to the shape found in Task 1. Keep the shape knowledge in one function, `_oci_digests(entry)`.
- [ ] **Step 4:** `bash <runner> all`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(lab): read image digests from the imported bundle's lock (#TBD)`.

### Task 4: `pilot_image.yml`, the policy and the checks

**Files:**
- Create: `lab/playbooks/pilot_image.yml`, `lab/playbooks/templates/containers-policy.json.j2`, `lab/playbooks/pilot_image_checks.yml`
- Modify: `lab/inventory/hosts.yml`

**Interfaces:**
- `pilot_image.yml`, `hosts: target_a_image_pilots`, `become: true`: copy the lab CA to `/etc/containers/certs.d/{{ target_registry }}/ca.crt` (0644); template the policy to `/etc/containers/policy.json` (0644), after saving the vendor file once as `policy.json.vendor`.
- Policy: `{"default": [{"type": "reject"}], "transports": {"docker": {<target_registry>: [insecureAcceptAnything], <each extra scope>: [insecureAcceptAnything]}, "docker-daemon": {"": [insecureAcceptAnything]}, "containers-storage": {"": [insecureAcceptAnything]}}}`. Local storage stays allowed so `podman run --pull never` works.
- `pilot_image_checks.yml`, `hosts: target_a_image_pilots`, not `become` except for `trust`:
  - `trust`: the CA file's sha256 equals the lab CA's; the policy's `default[0].type` is `reject`.
  - `pull`: read the state files on tgta-import01 (`delegate_to`, `become`), pick the bundle with `pilot_repos.py latest-imported`, and fetch its `resolved.yaml` from raw-hosted (`uri`, lab CA); helper `images --entry {{ pilot_image_entry }}`; `podman pull <ref>`; `podman image inspect --format '{{ '{{' }}.Digest{{ '}}' }}'` equals the digest.
  - `run`: `podman run --rm --network none --pull never <ref> --version`; stdout contains `pilot_image_version_text`. Then `podman rmi <ref>`.
  - `absent`: each `pilot_absent_images` pull fails, and `classify` says `absent`. A `docker.io/library/busybox:latest` pull fails, and `classify` says `rejected`. `curl --cacert` of `/v2/_catalog`: each repo is a target A product id or starts with `ocp/`.

- [ ] **Step 1:** Add `target_a_image_pilots: {hosts: {tgta-pilot02: {}}}` under `target_a` in `hosts.yml`. Add `lab/tests` to the runner as a `labtests` target (`run "$ACQ" /t/lab tests`) and run it: P1-F0-S2's `test_lab_hosts.py` must PASS.
- [ ] **Step 2:** Write the playbooks and the template. `--syntax-check` both.
- [ ] **Step 3: Commit** `feat(lab): trust target A's registry on the bootc pilot and refuse others (#TBD)`.

### Task 5: LIVE, GATED. Pull, run, and prove the absent images

**Gates:** Task 1 passed; a bundle is imported; Joe has given the go-ahead. Not between 01:40 and 02:20 UTC. Refresh `~/p1-f8-s2-lab` first. No seed MR: no GitLab project changes.

- [ ] **Step 1:** `pilot_image.yml --limit tgta-pilot02 --check --diff`, then for real, then again. Expected: `changed=0` the second time (AC6).
- [ ] **Step 2:** `pilot_image_checks.yml --tags trust,pull,run`. Expected: PASS (AC1, AC2, AC5).
- [ ] **Step 3:** `--tags absent`. Expected: PASS (AC3, AC4). If any pull fails as `auth` or `tls`, stop and report.
- [ ] **Step 4:** `isolated.yml --limit tgta-pilot02`. Expected: PASS. Then `sudo bootc upgrade --check` on the pilot. Expected: it reaches the lab registry (the `bootc` scope is allowed).
- [ ] **Step 5: Screenshots,** one to three: the target Nexus browse view of `gitlab-runner-image` if the screenshot tool has the site; a text capture of steps 2 and 3. Check for secrets. Save under the vault's `screenshots/P1-F8-S2/` and add them to the Screenshots note.

### Task 6: Docs and finish

- [ ] **Step 1:** Add S2 to `docs/as-built/07-pilots-and-gate-1.md`. Add the policy to `cross-enclave-architecture.md` (target stage, "only vetted images"). One line in `lab/README.md`. `python docs/as-built/check_pages.py`. Expected: exit 0.
- [ ] **Step 2: Commit** `docs: images pulled by digest from target A's registry (#TBD)`.
- [ ] **Step 3:** Add a P1-F8-S2 section to the vault's [implementation-notes](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/implementation-notes.md): Task 1's Nexus error form, the digests, the calls. Run `python docs/superpowers/sync_to_vault.py`.
- [ ] **Step 4:** Push. `gh pr create --base main --title "feat(lab): pull images by digest from target A's registry" --body-file <file>`. The body has `Closes #TBD` and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

## Self-review

- **Spec coverage:** AC1 Tasks 3, 4, 5 (step 2). AC2 step 2. AC3 and AC4 step 3. AC5 step 2. AC6 step 1. AC7 Tasks 5 and 6.
- **Risks:** index-only lock (Task 1 step 2); Nexus's error form (Task 1 step 2); the bootc timer (Task 5 step 4).
- **Names:** `resolved_images.py`, `images`, `classify_pull_error`, `_oci_digests`; `pilot_image_entry`, `pilot_image_version_text`, `pilot_absent_images`, `pilot_policy_extra_scopes`; group `target_a_image_pilots`.
- **Size:** six tasks. No GitLab change.
