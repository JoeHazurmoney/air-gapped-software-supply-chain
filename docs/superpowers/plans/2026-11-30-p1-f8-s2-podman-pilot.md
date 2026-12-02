---
type: Plan
description: "P1-F8-S2 plan: a helper that reads the resolved image, a checks playbook for tgta-pilot02, the live pull and the docs."
story: P1-F8-S2
issue: 174
status: draft
created: 2026-11-30
---
# P1-F8-S2 plan: image pulled by digest from target A's registry

**Spec:** `docs/superpowers/specs/2026-11-30-p1-f8-s2-podman-pilot-design.md`. Read it first. It is the authority where this plan is unclear.

**Branch:** `174-p1-f8-s2-podman-pilot`, stacked on `168-p1-f8-s1-dnf-pilot`. Worktree `C:/Users/user/Documents/claude-code/asc-174-p1-f8-s2-podman-pilot`.

## Global constraints

- Python helpers run with `python3 -I` on the control node (the PXE VM, Python 3.12, PyYAML available). Standard library plus `yaml` only.
- Every error from a helper goes to stderr, and the helper exits 1. Usage errors exit 2 (argparse's default).
- Tests are `unittest`, in `lab/playbooks/files/tests/`. They run through `.superpowers/sdd/2026-11-30-p1-f8-s2-podman-pilot/run-tests.sh` (copied from S1's, with `WT` and the folder prefix changed). Windows Python has no PyYAML, so don't run them on Windows.
- No digest, fingerprint or address is typed in a playbook. They come from `resolved.yaml`, the catalog or `hostvars`.
- Playbook style follows `lab/playbooks/pilot_dnf_checks.yml`: a header comment with the run commands, `check_mode: false` on reads, `changed_when: false` on reads, asserts with a `fail_msg` that names what failed.
- Comments say why, not what. Sentences of 30 words or fewer.
- Commits: Conventional Commits naming `(#174)`, message by `git commit -F <file>`, ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` for a Sonnet implementer.
- Never print or commit a secret. The checks use no login.

## Task 1: the bundle task split, the group and the image helper

**Files**
- Create `lab/playbooks/tasks/pilot_bundle.yml`. Move into it, unchanged, the first four tasks of `lab/playbooks/tasks/pilot_repo_list.yml`: "The target store's inventory name", "List the import state files…", "Read each import state file" and "Pick the newest imported bundle". Add a last task that sets `__bundle: "{{ __bundle_out.stdout | trim }}"` with `run_once: true`. Its header comment says it sets `__store` and `__bundle`, is read-only on the store, and is shared by the pilot checks.
- Edit `lab/playbooks/tasks/pilot_repo_list.yml`: replace the moved tasks with `- ansible.builtin.import_tasks: pilot_bundle.yml` (named "Read the newest imported bundle"). Keep the repo-list task. Its `--bundle` argument becomes `"{{ __bundle }}"`. The last set_fact keeps only `__repos`. Update its header comment.
- Edit `lab/inventory/hosts.yml`: add a group `podman_pilots` with host `tgta-pilot02`, beside `package_mode`, with a comment: image-mode pilots that pull approved images with podman (P1-F8-S2).
- Create `lab/inventory/group_vars/podman_pilots.yml` with:
  - `target_store_url: "{{ hostvars[groups['target_stores'][0]].nexus_url }}"` (the same expression as `package_mode.yml`);
  - `pilot_raw_repo: raw-hosted`. Check `package_mode.yml` for the value it uses, and use the same one;
  - `podman_pilot_catalog: gitlab-runner-image`;
  - `podman_pilot_platform: linux/amd64`;
  - `podman_pilot_absent_name: busybox`. It must be a valid catalog id. The guard checks catalog ids and store names.
  Give each a one-line comment on why.
- Create `lab/playbooks/files/pilot_images.py` and `lab/playbooks/files/tests/test_pilot_images.py`. Write the tests first.

**The helper's contract**

```
pilot_images.py image-ref --catalog NAME --platform PLATFORM   < resolved.yaml
    prints {"catalog": NAME, "ref": REF, "digest": "sha256:<64 hex>"} on one line
pilot_images.py absent-ref --name STORE_NAME                   < resolved.yaml
    prints STORE_NAME
```

- `resolved.yaml` has a top-level list (find its key by reading `lab/seed/release/bin/check_lock.py`). Each entry has `catalog`, and an OCI entry has `images`. Each image has `ref`, `platform`, `digest` and `store: {repo, name, tag}`.
- `image-ref` fails when: the catalog isn't in the file; it has no `images`; no image has that platform; more than one image has it; or the digest isn't `sha256:` plus 64 lowercase hex. Each message names the catalog.
- `absent-ref` fails when any image in any entry has `store.name` equal to the name. The message names the catalog that carries it.
- Input that isn't a YAML mapping with the expected list fails with a one-line message, not a traceback.

**Tests** (at least):
  - a good pick from a small fixture built in the test;
  - the real bundle `-3` shape: two almalinux-bootc images on one platform under one catalog, so `image-ref` on it must fail with "more than one";
  - a missing catalog, no images, no image on the platform, and a bad digest;
  - `absent-ref` for a name that is absent, one that is a store name, and one that is a catalog with images;
  - `main()` exit codes and stderr for one failure of each command;
  - malformed YAML.

**Verify:** run the helper tests through `run-tests.sh helpers`; all pass, S1's included. Then, on the PXE VM in a fresh copy of the branch (see S1's `lab/README.md` step 2 for how to copy, and use `bash lab/run-tools.sh`), run `ansible-playbook --syntax-check` on `lab/playbooks/pilot_dnf.yml` and `lab/playbooks/pilot_dnf_checks.yml`. Also run `pilot_dnf_checks.yml --limit tgta-pilot01 --tags repos` once. It is read-only, and it proves the split didn't change S1's result (expect no failed task). Don't run it between :47 and :58 or :17 and :30 UTC.

**Commit:** `refactor(lab): share the newest-bundle task, and read the resolved image (#174)`.

## Task 2: the checks playbook

**File:** create `lab/playbooks/pilot_podman_checks.yml`, as the spec's "The checks" section says. One play, hosts `podman_pilots`, `become: true`, `gather_facts: false`.

Steps, in order:
1. Import `tasks/pilot_bundle.yml`.
2. Set `__registry: "{{ hostvars[__store].import_registry }}"`.
3. On the pilot, fetch `{{ target_store_url }}/repository/{{ pilot_raw_repo }}/bundles/{{ __bundle }}/resolved.yaml` with `ansible.builtin.uri`, `return_content: true`, `validate_certs: true`, no login. It runs on the pilot so that the pilot's own trust and anonymous read are what is proven.
4. On localhost, run `pilot_images.py image-ref` with the content on stdin. Parse the JSON into `__image`. Run `pilot_images.py absent-ref` the same way into `__absent`.
5. A block, tag `pull`, with an `always` that runs `podman rmi --ignore {{ __registry }}/{{ __image.catalog }}@{{ __image.digest }}` (with `changed_when` true only when it removed something):
   - `podman pull {{ __registry }}/{{ __image.catalog }}@{{ __image.digest }}`. Assert rc 0.
   - `podman image inspect --format '{{ '{{' }}.Digest{{ '}}' }}'` of the same reference. Assert it equals `__image.digest`.
   - `skopeo inspect --no-creds --format '{{ '{{' }}.Digest{{ '}}' }}' docker://{{ __registry }}/{{ __image.catalog }}:{{ __image.ref }}`. Assert it equals `__image.digest`.
   - `podman run --rm --network none {{ __registry }}/{{ __image.catalog }}@{{ __image.digest }} --version`. Assert rc 0 and that stdout contains `__image.ref` with any leading `v` removed.
   - `podman pull {{ __registry }}/{{ __absent }}:latest`, with `failed_when: false`. Assert rc is not 0 and stderr matches `manifest unknown|not found|name unknown` (case-insensitive). The fail message must say a different error proves nothing.
6. A last debug line that prints the bundle, the reference pulled, the digest and the version line. This is the record for the vault.

The header comment lists the run command:
`bash lab/run-tools.sh ansible-playbook lab/playbooks/pilot_podman_checks.yml --limit tgta-pilot02`
and says what it writes (podman's image store, cleaned at the end).

**Verify:** `ansible-playbook --syntax-check` passes. `--check` runs with no failed task (the pull block is skipped or reports skipped). Don't do the live run: the controller does it in Task 3. Add a test in `test_pilot_images.py`, or a new `test_podman_play.py`, that loads the playbook YAML and checks that every task in step 1 to 4 has `check_mode: false` and that the absent pull has `failed_when: false`.

**Commit:** `feat(lab): pull the approved runner image by digest on the bootc pilot (#174)`.

## Task 3: the live run (controller)

On tgta-pilot02, after any running import has finished:
1. `pilot_podman_checks.yml --limit tgta-pilot02`. Expect no failed task.
2. Run it a second time to show it repeats cleanly.
3. Save the output as check text under the vault's `screenshots/P1-F8-S2/`, with a section in `Screenshots.md`.

## Task 4: docs

- `docs/as-built/09-pilots-and-gate-1.md`: a P1-F8-S2 section. What was built, the live results from Task 3 (the controller pastes them into the brief), the choices (pilot02, digest from `resolved.yaml`, fully qualified names, `--network none`) and the limits (no image signatures, no registry block-list drop-in). Run `python docs/as-built/check_pages.py`.
- `docs/runbooks/pull-an-approved-image.md`: for a service owner. How to find the digest in `resolved.yaml`, the pull command, how to check the digest, and what "manifest unknown" means.
- `lab/README.md`: a step after S1's, to run the checks.
- `cross-enclave-architecture.md`: an as-built line under "Platform-specific handling" for containers.

**Commit:** `docs: the bootc pilot pulls the approved image by digest (#174)`.

## Task 5: finish (controller)

The final review, the vault copy (`python docs/superpowers/sync_to_vault.py`), the rebase onto `origin/main` once #168 merges, the PR with `Closes #174`, the merge, the vault sync again and the Kanban card.
