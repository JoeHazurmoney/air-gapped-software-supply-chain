# Pull an approved container image in target A

**Scope:** Carries to production

**In the lab:** The steps use the lab's host tgta-pilot02, the registry `10.77.0.140:5000` and the image `gitlab-runner-image`. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for a service owner on a host in target A that runs containers with podman. You pull an image by its digest from target A's own registry. The registry holds only images that came through the chain.

In the lab, the host is tgta-pilot02, the registry is `10.77.0.140:5000`, and the image is `gitlab-runner-image`. The design is on [page 09](../03-as-built/09-pilots-and-gate-1.md).

## When to use it

Use it when a service on a podman host needs an image that a bundle carries. You pull by digest, so you get the exact image that was vetted.

## Before you start

- A bundle must already be imported on tgta-import01. The import station does that (page [06](../03-as-built/06-target-a-store.md)).
- The host needs podman and the CA certificate of the store. On the lab's bootc pilot, podman is in the vendor image. The admin's prep step and `post` step add the CA, so you don't set anything up. If the host's image changes, see [the upgrade runbook](upgrade-an-image-mode-host.md).
- Don't add a registry to podman's config, and don't use a short name such as `busybox`. Every name in this runbook starts with the registry's address.
- The podman steps were proven as root, with `sudo podman`. Run them the same way.
- Warning: the admin's checks (see "Check it worked") remove that same image from root's image store when they finish. Pull it again if you need it after a check.
- In the lab, keep out of the quiet windows on [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).

## Step 1: find the digest

The bundle's `resolved.yaml` says which image is approved. The import station put it in the store. Anyone in target A can read it, with no login.

```bash
curl -fsS https://10.77.0.140/repository/raw-hosted/bundles/target-a-2026.11-3/resolved.yaml
```

Use the name of the newest bundle that was imported. The store admin gives it to you. The `import-bundle` command prints it when it reports `imported`. You can't read it yourself, because the import state is root-only on tgta-import01. Find the entry whose `catalog` is the image you want. Its `images` list gives the `ref` and the `digest`.

**What it prints.** In bundle `target-a-2026.11-3` (2026-11-30), for `gitlab-runner-image` on `linux/amd64`, the `ref` is `v19.6.1`. The `digest` starts `sha256:939239e4`. A digest is `sha256:` plus 64 characters.

Copy the digest from this file. Don't take it from a tag, a chat message or an old note. A tag can move. The digest in the bundle can't, because it is the one that was vetted.

## Step 2: pull by digest

```bash
podman pull 10.77.0.140:5000/gitlab-runner-image@sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b
```

Put in the digest from step 1. The pull needs no login.

**What it prints.** Podman copies the blobs and the manifest. It ends with the full image ID.

## Step 3: check the digest

```bash
podman image inspect --format '{{.Digest}}' 10.77.0.140:5000/gitlab-runner-image@sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b
```

**Check it worked.** The output must be the same digest as in `resolved.yaml`. If it differs in any character, stop. Remove the image with `podman rmi 10.77.0.140:5000/gitlab-runner-image@<digest>`, using the digest you pulled. Then tell the admin.

## Step 4: run it

```bash
podman run --rm --network none 10.77.0.140:5000/gitlab-runner-image@sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b --version
```

`--network none` is for this version check only. It needs nothing from outside. Your real service needs its own network settings.

**What it prints.** A `Version: 19.6.1` line, a Git revision, and `OS/Arch: linux/amd64`. In the lab the revision was `9afb29f8`.

## Check it worked

Step 3 is your own check. The admin can also run the read-only checks from the PXE VM. They find the newest bundle, pull the image by its digest, run it, and try the busybox pull. Then they remove what they pulled.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_podman_checks.yml --limit tgta-pilot02
```

Don't run them while an import is loading, because the tags move then.

## If something goes wrong

The failure to expect is a pull that says "manifest unknown".

```
reading manifest latest in 10.77.0.140:5000/busybox: manifest unknown
```

This is the right answer for an image the bundle doesn't carry. The registry holds only what the chain approved. In the lab, `10.77.0.140:5000/busybox:latest` gets this error on purpose.

Stop. Do not fix it on the host.

- Don't pull the image from a public registry, and don't load it from a file.
- Don't add a second registry to podman's config.
- Don't copy it in by hand with `skopeo copy`.

The fix is in the catalog. A reviewer adds the image, it is vetted, and a new bundle carries it. Then it is imported. The same path every other file takes.

If the error is about a certificate or a refused connection, that is a different problem. The registry or the host's trust is wrong. Tell the admin.

Send the admin these three things:
- the exact command you ran;
- the full error;
- the name of the bundle you read `resolved.yaml` from.

