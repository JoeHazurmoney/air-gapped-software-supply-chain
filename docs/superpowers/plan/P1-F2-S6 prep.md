---
type: Plan
description: "Prep for P1-F2-S6 (oc-mirror): the Red Hat account and registry credential Joe sets up, where the file goes, what was checked on 2026-11-22, and the decisions before the story starts."
tags: [architecture-software-supply-chain, phase-1, prep]
projects: [architecture-software-supply-chain]
status: draft
updated: 2026-11-22
generated: {by: claude-code/claude-opus-5-5, at: 2026-11-22T12:15:00-07:00}
---
# P1-F2-S6 prep: Red Hat credential and oc-mirror

The story: [[architecture-software-supply-chain/plan/features/P1-F2 DMZ acquire pipeline#P1-F2-S6 Acquire OpenShift content with oc-mirror|P1-F2-S6]]. This note covers only what has to be in place before it starts. No issue yet; the issue is created when the story starts.

## Why a credential is needed
`registry.redhat.io` needs a login even to read the operator index. Until there is one:
- `catalog/entries/ocp-operators.yaml` stays commented out, with its index digest and the operator version `<pending>`;
- AC0's `oc-mirror --v2 --dry-run` can't run, so `catalog/SIZING.md` still shows a 2 GiB **estimate** for `ocp-operators`.

The credential ends up as the CI/CD variable `RH_PULL_SECRET_B64` on dmz-git01, protected and masked. The name is already reserved in `lab/inventory/group_vars/acquire.yml`.

## Joe's steps (about 15 minutes)
1. **Red Hat account.** If you don't have a personal one, register at <https://developers.redhat.com/register>. It's free, and joining the Developer Program gives the Developer Subscription for Individuals (RHEL on up to 16 systems, renewed yearly). For a home lab, use a personal account, not a work one.
2. **A registry service account (recommended), not your personal login.** Go to <https://access.redhat.com/terms-based-registry/accounts>, choose **New Service Account**, and call it something like `supply-chain-lab-dmz-acquire`.
   - **Why:** the token works only for pulling from Red Hat's registries. It can be deleted without touching your account, and it isn't your password. Red Hat recommends service accounts for shared systems and automation.
   - **Download:** on the account's page, the **Docker Configuration** tab offers an `auth.json`-style file. If the tabs have different names, take the one that gives a JSON file with an `auths` key for `registry.redhat.io`.
3. **Save the file to** `C:\Users\joe\Documents\claude-code\architecture-bootc-airgap\lab\.lab-secrets\rh-registry-auth.json`. That folder is git-ignored (checked on 2026-11-22) and already holds the lab's other secrets. Then delete the copy in Downloads.
   - **Don't paste its contents into a Claude chat.** Claude copies the file to the PXE VM (`~/bootc/lab/.lab-secrets/`, mode 600) without reading it.
4. **Optional fallback:** the OpenShift pull secret at <https://console.redhat.com/openshift/install/pull-secret>. It covers more (quay.io, `cloud.openshift.com`), but it's tied to your account and is hard to revoke. Get it only if step 5 shows the service account isn't enough.

## Done 2026-11-22: the credential works, and both pins are known
- **Joe's steps 1-3 are done.** The file has one `auths` entry, for `registry.redhat.io` only. It's on the PXE VM at `~/bootc/lab/.lab-secrets/rh-registry-auth.json`, mode 600. Its contents were never printed.
- **Joe decided: S6 stays on OpenShift 4.22.**
- **The index pin**, for `ocp-operators.yaml`'s `catalog:`: `registry.redhat.io/redhat/redhat-operator-index:v4.22@sha256:8d13b90897ba159bd11758e551b5ba584a709d25c801b2f3d031dc2915945245`.
  - This is the sha256 of the manifest list's raw bytes, fetched with `skopeo inspect --raw` and the service-account file. The list has amd64, arm64, ppc64le and s390x.
  - amd64 image: `sha256:fc6d70f311211448543501de841cecbe04f90af05abc7504dee41c3797adb573`, five layers, about 470 MB.
- **The operator pin:** `file-integrity-operator`'s default channel is `stable`, and its head is **`file-integrity-operator.v1.5.0`**, so the version is **1.5.0**, not the 1.4.0 the docs show.
  - Read from `configs/file-integrity-operator/catalog.json` in the amd64 index. The other channels are `4.7`, `release-0.1` and `v1`, all old.
- **The registry service account is enough to read the index.** Whether it's also enough for oc-mirror's bundle and operator images is AC0's to show. The 1.4.x bundles in the index reference only `registry.redhat.io/compliance/…`, so it should be.
- **Gotchas:**
  - `skopeo copy` to `oci:` needs `--remove-signatures`, because the index has signatures and an OCI layout can't store them.
  - A non-raw `skopeo inspect` of the index hung for over three minutes; `--raw` was instant.

### Checked 2026-11-23: the service account covers the operator's images
- `file-integrity-operator.v1.5.0` in the amd64 index lists two images. `skopeo inspect --raw` with the service-account file read both:
  - bundle `registry.redhat.io/compliance/openshift-file-integrity-operator-bundle@sha256:bafc11174a80529da7f954f1636d3b3f83e4de63c445210293b20eee04527a3b`;
  - operator `registry.redhat.io/compliance/openshift-file-integrity-rhel8-operator@sha256:ffbe68cc2b7266123019f1f68341908d40ad78a9a941e168b78d3933083ade1e`.
- So the fallback OpenShift pull secret (step 4) isn't needed. The amd64 index copy is in `~/s6-probe` on the PXE VM (448 MB).

### Still to do, when S6 starts
1. Fill in the two `<pending>` values and uncomment `ocp-operators.yaml`, by MR in dmz-git01 (`catalog/CHANGING.md`). The index pin moves whenever Red Hat rebuilds the index, so re-check it first.
2. AC0: the dry run with the release off, then replace the 2 GiB estimate in `SIZING.md`.

## Checked 2026-11-22
- **oc-mirror 4.22.22 is still the newest 4.22** (stable-4.22, built 2026-11-05). The catalog pin matches, and the `oc-mirror.rhel9.tar.gz` sha256 matches the catalog.
- **OpenShift 5.0.1 is out** (stable-5.0, 2026-11-04), but **its client directory has no oc-mirror tarball**, only `openshift-client-*`. S6 stays on 4.22 (Joe, 2026-11-22). The handoff's open question "oc-mirror for OCP 5.x" stays open for later.
- **`sha256sum.txt.gpg` exists** for 4.22.22 (and 5.0.1). Red Hat's key page says release key 2 signs product releases, and a post-quantum key signs products released after October 2025; which key signs these files is still to be checked. The catalog entry's notes call checking it "a later hardening step".
- **oc-mirror v2 credentials:** it reads `${XDG_RUNTIME_DIR}/containers/auth.json`, then `~/.docker/config.json`, or `--authfile`. OCPBUGS-36953: `--authfile` was once ignored in some paths, so the job should **also** write the decoded secret to the default path, in the job's own throwaway home, never in the drop.

## Work that waits for S3 to merge
- **oc-mirror in the `acquire-tools` image.** Jobs run only in that image, and it doesn't have oc-mirror yet. Adding it changes `lab/images/acquire-tools/Containerfile` and the `bootstrap_built_images` pin (`built_images.yml`, then `acquire_runner.yml`). The S3 session is editing that Containerfile, so this waits.
  - Install it from the pinned tarball, checked against the catalog's sha256. The rhel9 build runs on the AlmaLinux 10.3 image (newer glibc).
- **Loading the variable:** a playbook step reads `rh-registry-auth.json`, base64-encodes it, and sets `RH_PULL_SECRET_B64` (protected, masked) on `supply-chain/acquire`. `acquire_runner_checks.yml` already asserts that both secrets are protected and masked.
- **Disk:** sizing estimated 2 GiB; measure in AC0 before any mirror-to-disk, as the story says.
