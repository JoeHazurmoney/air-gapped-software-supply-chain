# P1-F8-S2: Container image consumed from the target registry (design)

- **Story:** P1-F8-S2, "Container image consumed from the target registry". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S2.
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:** P1-F7-S1 target store and P1-F7-S2 import station (G6); P1-F6-S2 full bundle and P1-F1-S8 lock file (G5); P1-F0-S2 target hosts (done, #88); P1-F8-S1 (this group), for the as-built page and the helper folder. All but P1-F0-S2 are designed in batch #103 and not merged.

## Goal and why

The story: "As a target A service owner, I want to pull approved images by digest from the local registry, so that containers run only vetted images."

Pulling by digest is what makes "vetted" mean something on the target. A tag can move; a digest names the exact bytes that vetting checked. The second half matters as much: an image target A didn't ask for must not be there to pull.

This story is small. P1-F7 already loads the images. This story only trusts the registry, pulls one image by the digest the lock file names, runs it, and shows that an image outside target A's manifest is absent.

## What's in and out

**In:**
- Trust for the target registry on tgta-pilot02: the lab CA in `/etc/containers/certs.d/`.
- A containers policy that accepts images only from the target registry (Call 1).
- A helper that reads the imported bundle's `resolved.yaml` and gives each image's reference by digest.
- A read-only check playbook: the pull and digest match, the run, and the negative pulls.

**Out:**
- Loading images into the registry (P1-F7-S2).
- Signing or signature checks on the target (Phase 2, P2-F2).
- Running the runner as a service. `--version` is enough.
- The bootc base image. S3 pulls that with bootc, not podman.

**Anti-goals:**
- **Pulling by tag in the proof.** Every pull names a digest from the lock file.
- **A "not found" that is really a login or TLS error.** The negative test must see the registry say "unknown". A 401, 403, refused connection or certificate error fails the test.
- **`--tls-verify=false`** anywhere.

## The design

```mermaid
flowchart LR
  subgraph IMP["tgta-import01 .140 (P1-F7)"]
    RAW["raw-hosted<br/>bundles/&lt;bundle&gt;/resolved.yaml"]
    ST["/var/lib/sc-import/imported/<br/>&lt;bundle&gt;.json"]
    REG["docker-hosted, via Caddy :5000<br/>gitlab-runner-image@sha256:9392…<br/>almalinux-bootc-10.3@…<br/>ocp/… (S5)"]
  end
  subgraph P2["tgta-pilot02 .142 (bootc)"]
    CERT["/etc/containers/certs.d/<br/>10.77.0.140:5000/ca.crt"]
    POL["/etc/containers/policy.json<br/>reject, except the target registry"]
    POD["podman pull @digest<br/>podman run --network none --version"]
  end
  PXE["bootc-lab-pxe<br/>pilot_image.yml, pilot_image_checks.yml"]
  PXE -->|"1a newest imported bundle"| ST
  PXE -->|"1b its resolved.yaml"| RAW
  PXE -->|"2 CA and policy"| CERT
  PXE --> POL
  PXE -->|"3 refs by digest"| POD
  POD -->|"HTTPS, lab CA"| REG
```

### 1. Which digest

The lock file is the authority, not the registry. The check:

1. Reads the newest state file with `result: imported` in `/var/lib/sc-import/imported/` on tgta-import01 (P1-F7-S2). That names the bundle in use. S1's `latest_imported` does this.
2. Reads that bundle's `resolved.yaml` from raw-hosted.
3. A helper, `resolved_images.py`, lists each OCI entry's stored digests. For `gitlab-runner-image` at `v19.6.1`, that is the linux/amd64 manifest `sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b`.

The digest is the **platform manifest**, not the multi-arch index. The intake stores only platform manifests (`intake_drop.push_image`), so the index digest would not pull. G5's lock design lists both, as `index_digest` and `digest`; the helper reads `digest`.

### 2. The pull and the run

Rootless, as the admin user, because a service owner needs no root to run a container. *(Claude's call.)*

```bash
podman pull 10.77.0.140:5000/gitlab-runner-image@sha256:939239e4…
podman image inspect --format '{{.Digest}}' <same ref>
podman run --rm --network none --pull never <same ref> --version
```

- The inspected digest must equal the lock's.
- `--network none` and `--pull never` show the image needs nothing else to start. That is the container form of dependency closure.
- The image's entrypoint passes its arguments to `gitlab-runner`, so `--version` prints `Version: 19.6.1`.

After the checks, `podman rmi` removes the image. *(Claude's call: the pilot's disk is small, and the next run should pull again.)*

### 3. The negative pulls (AC3)

Two pulls must fail with "not found":

- **`gitlab-ee-image`, by its linux/amd64 manifest digest `sha256:99ccafa8…` and by its tag `19.6.1-ee.0`.** It is vetted and in the approved store, but not in target A's manifest. So it is the honest test: approved is not enough; target A must have asked for it.
  - The catalog's pinned digest is the index, which the intake never stores, so it would be absent anyway. The amd64 digest is in the entry's `notes`, so it is copied into `pilot_absent_images` in group vars. *(Claude's call.)*
- **`gitlab-runner-image:latest`.** No tag but the lock's should exist.

"Not found" means podman's error contains `manifest unknown` or `name unknown`. Anything else fails the check, with the error shown.

The check also reads `/v2/_catalog` with curl. Every repo listed must be a target A entry, or under `ocp/` (S5). *(Claude's call: one cheap read shows the registry holds nothing extra.)*

### 4. Trust and policy

- `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` holds the lab CA. On a bootc host, `/etc` persists across upgrades, so S3 reuses it.
- `/etc/containers/policy.json` (Call 1): `default: reject`. The `docker` transport allows `10.77.0.140:5000` with `insecureAcceptAnything`, meaning no signature check yet. Until S3 switches the host, it also allows `{{ lab_registry }}/bootc`, so the auto-update timer keeps working. S3 removes that line.
- A pull from any other registry then fails with "Source image rejected". The check proves this with `docker.io/library/busybox`. It fails at the policy, before any network call.

## Interfaces

### Offered to later stories

- `lab/playbooks/pilot_image.yml`: CA and policy on hosts in `target_a_image_pilots`. Idempotent.
- `lab/playbooks/pilot_image_checks.yml`, tags `trust`, `pull`, `run`, `absent`.
- `lab/playbooks/templates/containers-policy.json.j2`, with the variable `pilot_policy_extra_scopes` (default `[lab_registry ~ '/bootc']`). S3 sets it to `[]`.
- `lab/playbooks/files/resolved_images.py`: `images(resolved: dict) -> list[dict]`, each `{product_id, version, platform, digest, ref}`. S3 and S4 use it.
- New inventory group **`target_a_image_pilots`** under `target_a`, holding tgta-pilot02. Its vars, in `lab/inventory/group_vars/target_a_image_pilots.yml`: `pilot_image_entry: gitlab-runner-image`, `pilot_image_version_text: "19.6.1"`, and `pilot_absent_images` (the refs that must be absent).
- `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` on tgta-pilot02, for S3.

### Assumed from earlier stories

| From | Owner | What this story assumes |
|---|---|---|
| P1-F7-S1 | G6 | Nexus docker repo `docker-hosted`, served by Caddy with a lab-CA certificate at `10.77.0.140:5000`. Anonymous pull (role `tgt-read`). Vars `target_registry`, `target_store_url`. `stable` tags move to the newest bundle's digest. |
| P1-F7-S2 | G6 | Images at `10.77.0.140:5000/<repo>@sha256:<digest>` and `:<tag>`, with the names and tags `resolved.yaml` gives. This design assumes `<repo>` is the product id. State files `/var/lib/sc-import/imported/<bundle>.json`. The bundle's `resolved.yaml` at `raw-hosted/bundles/<bundle>/resolved.yaml`. |
| P1-F6-S2, P1-F1-S8 | G5 | `resolved.yaml` (`schema_version: 1`) lists each image as `{ref, version, index_digest, platform, digest, size, store}`, where `digest` is the platform manifest. G5's spec has this shape. *Changed by P1-F5-S1 (2026-11-29): promotion index entries carry no `index_digest`. Image entries carry `platform` and the platform manifest `sha256`.* |
| P1-F0-S2 | done | tgta-pilot02 at 10.77.0.142, image mode, with podman and rootless podman working. |
| P1-F0-S4 | G1 | If merged: tgta-import01 accepts 5000 from the pilots. |

## Acceptance criteria

1. **Pulled by digest (story AC1):** `pilot_image_checks.yml --tags pull` passes on tgta-pilot02. The pull names the lock's digest, and `podman image inspect` returns the same digest.
2. **Runs (story AC2):** `--tags run` passes. `podman run --network none --pull never … --version` prints `19.6.1`.
3. **Not in the manifest, not there (story AC3):** `--tags absent` passes. `gitlab-ee-image` by its amd64 digest and by its tag, and `gitlab-runner-image:latest`, both fail with `manifest unknown` or `name unknown`. `/v2/_catalog` lists only target A entries and `ocp/`.
4. **Other registries refused:** a pull from `docker.io` fails with "Source image rejected" (Call 1).
5. **Trust:** `--tags trust` passes: the CA file matches the lab CA's sha256, and the policy's default is `reject`.
6. **Idempotent:** a second `pilot_image.yml` run is `changed=0`.
7. **Screenshots (story AC4)** and **design in Obsidian (story AC5)**, as in the live proof.

## The live proof

From `~/p1-f8-s2-lab` on the PXE VM.

1. `pilot_image.yml --limit tgta-pilot02 --check --diff`, then for real, then again (`changed=0`).
2. `pilot_image_checks.yml --tags trust,pull,run`.
3. `pilot_image_checks.yml --tags absent`.
4. `isolated.yml --limit tgta-pilot02`. The P1-F0-S2 host checks still pass, so the policy didn't break the host.

**Shown:** the pull naming the digest, the inspect matching it, the version line, and the two "manifest unknown" errors.

**Screenshots:** if G6 added the target Nexus to `lab/tools/screenshots/pages.json`, one browse view of `docker-hosted/gitlab-runner-image`, showing the digest. Then one text capture of steps 2 and 3. No secrets: the pull is anonymous, and the read account (if any) never prints.

## Cost in the lab

- **Disk:** about 300 MB unpacked on tgta-pilot02, removed after the checks. Nothing new on the store.
- **Memory:** under 100 MB for the run.
- **Time:** about 10 minutes.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| The lock's image shape changes before merge | The helper reads the wrong field | Task 1 checks the merged `resolved.yaml`. The shape is read in one function. |
| Nexus answers 401 for an unknown repo with anonymous on | The negative test fails for the wrong reason | The check names the error. If Nexus does this, Task 1 records it, and the test accepts Nexus's form only after Joe agrees. |
| The policy blocks the bootc timer's update from the lab registry | The pilot stops updating | The lab registry's `bootc` scope stays allowed until S3. |
| The image needs the network to start | `run` fails | That is a real closure finding. Report it; don't add `--network`. |

## Calls for Joe

1. **A containers policy that rejects other registries.**
   - A, recommended: `default: reject`, allowing only the target registry (and the lab registry's `bootc` path until S3). This is how a target should run: a pull from anywhere else fails before the network.
   - B: keep the AlmaLinux default (`insecureAcceptAnything` for all). AC4 is dropped, and the pilot could pull from any registry it can reach.
   - Why A: it makes "only vetted images" true on the host, not only on the network. If B, the template and AC4 go.
2. **Which pilot.** tgta-pilot02 has podman; tgta-pilot01 doesn't, by G1's design.
   - A, recommended: tgta-pilot02. No new package.
   - B: add podman to tgta-pilot01. That needs podman and its dependencies in the bundle's repos, and a closure check of their own.
   - Why A: it proves the registry with no new content. If B, S2 also becomes a dnf install story.

## Claude's calls

- Pull rootless, because a service owner shouldn't need root to run a container.
- `--network none --pull never` on the run, as the container form of closure.
- `gitlab-ee-image` is the negative test, because it is approved but not in target A's manifest.
- The digests come from `resolved.yaml`, not the registry, because the lock is the authority.
- `/v2/_catalog` is checked, because one read shows nothing extra was loaded.
- The image is removed after the checks, to keep the pilot's disk free.
- A new group, `target_a_image_pilots`, for S2 and S3.
