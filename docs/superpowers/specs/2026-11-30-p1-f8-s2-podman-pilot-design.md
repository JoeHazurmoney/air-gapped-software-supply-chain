---
type: Spec
description: "P1-F8-S2 design: a target A pilot pulls the approved runner image by digest from tgta-import01's registry, runs it, and is refused an image the bundle doesn't carry."
story: P1-F8-S2
issue: 174
status: draft
created: 2026-11-30
---
# P1-F8-S2: container image pulled by digest from target A's registry

Issue [#174](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/174). Feature P1-F8, "Pilots patched (Gate 1)". This branch stacks on P1-F8-S1's (#168), because it reuses S1's "newest imported bundle" task.

## Goal

A service owner on target A pulls an approved image by its digest from the local registry and runs it. The digest must be the one the bundle's resolved list names. An image the bundle doesn't carry can't be pulled.

## What is already there

- The import (P1-F7-S2) loads each image into `docker-hosted` on tgta-import01. Caddy serves it on port 5000 (`import_registry`, `10.77.0.140:5000`). Each image gets its lock `ref` as a tag, and the catalog's highest version also gets `stable`.
- The import also puts the bundle's `resolved.yaml` in `raw-hosted`, at `/bundles/<bundle>/resolved.yaml`. A pilot can read it with no login.
- `resolved.yaml` lists `gitlab-runner-image` with `ref: v19.6.1` and digest `sha256:939239e4…` in bundle `-3`.
- Anonymous pulls are allowed. The `tgt-read` role and the `DockerToken` realm allow it (P1-F7-S1).
- tgta-pilot02 is a bootc host. Its image ships podman 5.8.2 and skopeo, and it trusts the lab CA. tgta-pilot01, the dnf host, has neither tool.

## Design

```mermaid
flowchart LR
  subgraph store["tgta-import01"]
    ST["/var/lib/sc-import/imported/*.json<br/>(import state)"]
    RAW[("raw-hosted<br/>/bundles/&lt;bundle&gt;/resolved.yaml")]
    DH[("docker-hosted :5000<br/>gitlab-runner-image@sha256")]
  end
  subgraph ctl["control node (PXE VM)"]
    PB["pilot_podman_checks.yml"]
    PI["pilot_images.py<br/>image-ref / absent-ref"]
  end
  subgraph pilot["tgta-pilot02 (bootc)"]
    POD["podman pull by digest<br/>podman run --version<br/>podman pull absent image"]
  end
  ST -- "slurp: newest bundle" --> PB
  RAW -- "GET, no login (from the pilot)" --> PI
  PI -- "digest, ref, absent name" --> PB
  PB --> POD
  POD -- "pull, no login" --> DH
```

### Which pilot

**tgta-pilot02.** It is the image-mode pilot, and podman ships in its image. The story is about consuming containers, not installing podman. Adding podman to pilot01 would pull a large dependency set into target A's dnf subset, for no gain. A new inventory group, `podman_pilots`, holds tgta-pilot02. The playbook targets that group, so a later pilot only needs a group line.

### Where the digest comes from

The pilot fetches `resolved.yaml` for the newest imported bundle, from `raw-hosted`, with no login. A new helper, `lab/playbooks/files/pilot_images.py`, reads it and prints the image to pull. The playbook never types a digest.

- **The newest bundle.** S1's `tasks/pilot_repo_list.yml` reads the import state files and asks `pilot_repos.py latest-imported`. S2 moves those steps into `tasks/pilot_bundle.yml`. `pilot_repo_list.yml` imports it, so S1's behaviour doesn't change. S2's playbook imports only `pilot_bundle.yml`.
- **`pilot_images.py image-ref --catalog <name> --platform linux/amd64`** reads `resolved.yaml` on stdin. It prints JSON `{catalog, ref, digest}` for the catalog's one image on that platform. It fails, with a message on stderr, if the catalog is missing, or has no image or more than one image on that platform. It also fails if the digest isn't `sha256:` plus 64 hex.
- **`pilot_images.py absent-ref --name <name>`** reads `resolved.yaml` on stdin. It fails if any image in the file has that store name. Otherwise it prints the name. This proves the "not carried" image really isn't in target A's list. It isn't merely absent from the store by chance.
- The catalog to pull is a group var, `podman_pilot_catalog: gitlab-runner-image`. The absent name is `podman_pilot_absent_name: busybox`. Busybox is a common image the catalog doesn't carry. The guard fails when a catalog with images, or a store name, is that name. The registry names repos by catalog id, so the name must be a valid catalog id.

### The checks

`lab/playbooks/pilot_podman_checks.yml`, hosts `podman_pilots`, `become: true`. It is read-only on the store. On the pilot, it writes only podman's image store, and it removes what it pulled.

| AC | Check | Fails when |
|---|---|---|
| 1 | `podman pull <registry>/<catalog>@<digest>` succeeds. `podman image inspect` gives the same digest. `skopeo inspect --no-creds docker://<registry>/<catalog>:<ref>` gives the same digest too, so the tag the import set agrees with the lock. | The pull fails, or any digest differs from `resolved.yaml`. |
| 2 | `podman run --rm --network none <registry>/<catalog>@<digest> --version` exits 0, and its output names the ref's version (`19.6.1` for `v19.6.1`). | It exits non-zero, or the version is missing. |
| 3 | `podman pull <registry>/<absent>:latest` fails. Its error says the image wasn't found (`manifest unknown`, `not found` or `name unknown`). | The pull succeeds, or fails for another reason, such as TLS or a refused connection. Another reason doesn't prove anything. |
| — | The pulled image is removed at the end, even when a check failed. | — |

- **Fully qualified names only.** Every reference names the registry, so podman's short-name list and `docker.io` never play a part. The pilot has no route out anyway.
- **The registry address** is the target store's `import_registry`, read through `hostvars`. It is `10.77.0.140:5000`, not the host name, because the pilots don't resolve lab names. The AC's `tgta-import01/…` means this registry.
- **`--network none` on the run.** The version check needs no network. It also shows that the image runs with nothing more from outside.
- **Check mode.** The reads carry `check_mode: false`, as S1's do. The pull, the run and the removal are skipped under `--check`.

### What it doesn't do

- It doesn't change podman's config on the pilot (no `registries.conf.d` drop-in). Fully qualified names make one unneeded. A drop-in that blocks other registries is Phase 2 hardening.
- It doesn't check the image's signature. The bundle carries no image signatures yet. Vetting checked the digest, and the pull proves the digest. Image signing is Phase 2.

## Timing

- Reads on tgta-import01 are fine at any time. tgta-pilot02 isn't a protected host.
- Don't run the checks while an import is loading or committing, because the tags move then. Run them after `import-bundle` reports `imported`.
- If bundle `-4` is imported first, the checks use `-4`. Its runner image is the same `v19.6.1` digest.

## Testing

- Unit tests for `pilot_images.py` are in `lab/playbooks/files/tests/test_pilot_images.py`. They run in the acquire-tools image, through the story's `run-tests.sh`.
- They cover a good pick, a missing catalog, two images on one platform, and no image on the platform.
- They also cover a bad digest and an absent name that is really absent.
- They cover an absent name that is a store name or a catalog, and the CLI's exit codes and stderr.
- `ansible-playbook --syntax-check` of the new playbook, and S1's two playbooks after the task split.
- The live run on tgta-pilot02 is the proof. Its output goes to the vault as the story's screenshots, under P1-F8-S2.

## Docs

- `docs/as-built/09-pilots-and-gate-1.md` gets a P1-F8-S2 section: what was built, the live results and the limits.
- A short runbook, `docs/runbooks/pull-an-approved-image.md`: how a service owner finds the digest and pulls it.
- `lab/README.md` gets a step for the checks. `cross-enclave-architecture.md` gets an as-built line under "Platform-specific handling".
