# P1-F2-S6: acquire OpenShift content with oc-mirror (design)

- **Story:** P1-F2-S6, issue [#45](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/45).
- **Branch:** `p1-f2-s6-oc-mirror`, based on `p1-f3-s2-intake` at `dd81e36` (PR #44, itself on #42 and #40). **Worktree:** `Documents\claude-code\asc-p1-f2-s6-oc-mirror`.
- **Feature note (vault):** `plan/features/P1-F2 DMZ acquire pipeline.md`, section P1-F2-S6. **Prep (vault):** `plan/P1-F2-S6 prep.md`.
- **Status:** approved by Joe 2026-11-24. The design below is the short design Joe approved, written down unchanged in meaning. "Settled before the story" lists facts from the prep note. "Left to the plan" lists what the design doesn't decide.

## Story

As the OpenShift platform owner, I want OpenShift operator content mirrored to disk in the DMZ, so that it can cross into vetting the same way as everything else.

## The design (approved)

**What it does.** A fourth acquire job, `acquire-ocp`, runs `oc-mirror --v2` mirror-to-disk on acquire01. Its archive crosses in the same drop, under `content/ocp/`. S2's intake job then loads it into quarantine by hash with no change, as built.

- **oc-mirror itself** goes into the `acquire-tools` image, from the catalog's pinned 4.22.22 tarball, with its sha256 checked.
- **The pull secret** becomes the masked, protected CI/CD variable `RH_PULL_SECRET_B64` on dmz-git01. Each job decodes it into a throwaway home folder, so it never lands in the drop.
- **The records:** one record for the archive, listing every image digest inside it in `content[]`. That satisfies "every digest is recorded" without breaking S5's rule that each file has exactly one record.
- **Size first (AC0):** a dry run replaces the 2 GiB estimate in `catalog/SIZING.md` before any mirror-to-disk. The release payload stays off.

**Why not copy each image on its own, as S2 does.** A disconnected install loads content with oc-mirror's own disk-to-mirror step, and that step needs oc-mirror's archive.

## Acceptance criteria (from the story)

0. First, `oc-mirror --v2 --dry-run` with the pull secret replaces the OCP estimates in `catalog/SIZING.md` with measured sizes, before any mirror-to-disk.
1. The `ImageSetConfiguration` (v2) is generated from the catalog's `ocp-*` entries: a filtered operator catalog (one small operator, pinned channel and version), `additionalImages`, and the release, which is off by default.
2. `oc-mirror --v2 -c isc.yaml file://…` (mirror-to-disk) runs with the Red Hat pull secret from a protected, masked CI/CD variable in the DMZ GitLab (P.12). The pull secret never lands in the drop.
3. The archive size is checked against the drop budget.
4. Every image digest in the archive is listed in the acquisition records.
5. The oc-mirror version is pinned and recorded.
6. Screenshots: one to three, with no secrets visible, in the vault's Screenshots note under P1-F2-S6. If there's nothing to show on screen, the check output is the record instead.

## Settled before the story (prep note, 2026-11-22 and 23)

- **OpenShift 4.22, oc-mirror 4.22.22** (Joe, 2026-11-22). It's already in the catalog as `oc-mirror-client`, with the tarball's sha256. OpenShift 5.0.1 ships no oc-mirror tarball, so 5.x stays an open question.
- **The index pin:** `registry.redhat.io/redhat/redhat-operator-index:v4.22@sha256:8d13b90897ba159bd11758e551b5ba584a709d25c801b2f3d031dc2915945245` (the manifest list). Red Hat rebuilds the index, so re-check the pin before using it.
- **The operator:** `file-integrity-operator`, channel `stable`, version **1.5.0**.
- **The credential:** Joe's registry service account, at `~/bootc/lab/.lab-secrets/rh-registry-auth.json` on the PXE VM (mode 600, never printed). It reads the index and both of the operator's images (bundle and operator), so the fallback OpenShift pull secret isn't needed.
- **The release payload stays off** (about 15 GiB).
- **oc-mirror credentials:** v2 reads `${XDG_RUNTIME_DIR}/containers/auth.json`, then `~/.docker/config.json`, or `--authfile`. `--authfile` was once ignored in some paths (OCPBUGS-36953), so the job also writes the decoded secret to the default path, in its own throwaway home.
- **skopeo gotchas:** copying the index to `oci:` needs `--remove-signatures`. A non-raw `skopeo inspect` of the index hung; `--raw` was instant.
- **`ocp-operators.yaml`** in the catalog is commented out, with `<pending>` values. Filling it in goes by MR on dmz-git01 (`catalog/CHANGING.md`).

## Left to the plan

These aren't decided by the design. The plan proposes each one, and anything that changes behaviour goes back to Joe.

- How the job generates `isc.yaml` from the `ocp-*` entries, and where the generator lives (beside S1 to S4's acquire scripts).
- What lands under `content/ocp/` when oc-mirror splits its archive into more than one tar. The design says "one record for the archive", so one record covers every tar file of the archive.
- Where oc-mirror's cache and working folder go, so only the archive is uploaded.
- How the digests for the record are read from the archive.
- The AC0 dry run: run by hand on the PXE VM or as a job. Either way it runs before any mirror-to-disk.
- The checks playbook (`acquire_ocp_checks.yml` or similar), and the end-to-end proof: an S6 drop passes the intake job and loads into quarantine with no change to S2.
