---
type: Spec
description: "P1-F8-S5 design, first version (2026-11-27). Replaced by revision 2."
story: P1-F8-S5
issue: 176
status: superseded
created: 2026-11-27
---
> **Superseded** by [2026-11-30-p1-f8-s5-openshift-serve-design.md](2026-11-30-p1-f8-s5-openshift-serve-design.md) (revision 2). Kept for history.

# P1-F8-S5: OpenShift content served from the target registry (design)

- **Story:** P1-F8-S5, "OpenShift content served from the target registry". Vault: [P1-F8 Pilots patched (Gate 1)](/C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/plan/features/P1-F8%20Pilots%20patched%20%28Gate%201%29.md), section P1-F8-S5.
- **Issue:** #TBD (created when the build starts).
- **Status:** approved by Joe 2026-11-27 (batch #103): every recommendation accepted; see the overview's "Joe's answers".
- **Builds on:** P1-F6-S4 per-target OpenShift archive, P1-F7-S1 target store, P1-F7-S2 import station (all G6); P1-F6-S2 bundle (G5); P1-F2-S6 oc-mirror in the DMZ (built); P1-F8-S2 (this group). All but P1-F2-S6 are designed in batch #103 and not merged.

## Goal and why

The story: "As the OpenShift platform owner, I want target A's operator content in the target registry with ready-to-apply cluster settings, so that a cluster here could install its operators with no internet."

OpenShift can't use a plain image list. A cluster needs the operator catalog, the bundle and related images, and settings that send its pulls to the local registry. oc-mirror's disk-to-mirror step makes all of that from the archive. This story runs it on the target and checks what it wrote.

It also settles half of the docx risk "oc-mirror from the approved registry": the archive was built from the approved registry (P1-F6-S4), and here it loads with no internet.

The story is small. P1-F6-S4 builds the archive, and P1-F7-S2 already lands it on the store as raw files. This story only loads it into the registry and checks it.

## What's in and out

**In:**
- oc-mirror 4.22.22 in the `import-tools` image (Call 1).
- `ocp-load`, a short host command on tgta-import01, run after `import-bundle`. It verifies the archive against the bundle's manifest, runs a dry run, then disk-to-mirror.
- A check that the generated IDMS, ITMS, CatalogSource and ClusterCatalog name **only** the target registry as mirrors.
- `skopeo inspect` of every image by digest, from the target registry.
- The cluster settings published to the store, for a cluster to apply.

**Out:**
- Building the archive (P1-F6-S4). Landing it on the store (P1-F7-S2).
- A cluster. There is none in the lab; CRC or SNO is a stretch item (story AC4).
- The OpenShift release payload (commented out in the catalog for disk).
- Signature checks (Phase 2).

**Anti-goals:**
- **No network call except to the target registry.** tgta-import01 has no route out, so a reach would fail the run. That is the proof.
- **No cluster file that names `registry.redhat.io` as a mirror.** Vendor names may appear only as the `source` being redirected.
- **No load from anything but the bundle's own files,** checked against `BUNDLE-MANIFEST` first.

## The design

```mermaid
flowchart LR
  subgraph IMP["tgta-import01 .140"]
    RAW["raw-hosted<br/>ocp/&lt;bundle&gt;/ocp-operators/<br/>mirror_000001.tar, isc.yaml, images.txt<br/>bundles/&lt;bundle&gt;/BUNDLE-MANIFEST"]
    subgraph C["import-tools container (oc-mirror 4.22.22)"]
      L["ocp_load.py<br/>1 fetch + sha256<br/>2 dry run<br/>3 disk-to-mirror<br/>4 check cluster files<br/>5 skopeo each image"]
    end
    REG["docker-hosted :5000<br/>ocp/redhat/redhat-operator-index<br/>ocp/compliance/...file-integrity...<br/>ocp/ubi10/ubi-minimal"]
    CR["raw-hosted<br/>ocp/&lt;bundle&gt;/ocp-operators/cluster-resources/<br/>idms, itms, cs, cc YAML"]
    DISK["/var/lib/blobstore/ocp-load/<br/>work + cache (deleted after)"]
  end
  OP["operator: sudo ocp-load"] --> L
  RAW --> L
  L --> DISK
  L -->|"push by digest, import account"| REG
  L -->|"after every check passed"| CR
  P2["tgta-pilot02"] -->|"podman pull one image by digest"| REG
```

### 1. Where it runs, and with what

- **On tgta-import01,** in G6's `import-tools` container, the same way `import-bundle` runs: a short host wrapper, `ocp-load`, then a pinned container.
- **oc-mirror 4.22.22** goes into `import-tools` the way `acquire-tools` and G6's `bundle_tools` add it (Call 1). Same release, same tarball SHA-256 (`catalog/entries/oc-mirror-client.yaml`). Using the same release as the archive's builder avoids a format mismatch.
- **A separate command, not part of `import-bundle`** *(Claude's call)*. G6's import is already a gate with a rollback. Keeping the OpenShift load apart means a failed load never undoes the RPMs and images the pilots use. The operator runs two commands, one after the other.

### 2. The steps

`ocp_load.py <bundle>`:

1. **Fetch and verify.** Download `ocp/<bundle>/<product>/` from raw-hosted into `/var/lib/blobstore/ocp-load/<bundle>/`. Each file's SHA-256 must match `bundles/<bundle>/BUNDLE-MANIFEST`. A mismatch is `OCP_HASH_MISMATCH`.
2. **Dry run.** `oc-mirror --v2 -c isc.yaml --from file://<work> docker://10.77.0.140:5000/ocp --dry-run --cache-dir <cache>`. Its `mapping.txt` must list exactly the images in `images.txt`, mapped under `10.77.0.140:5000/ocp/`. A difference is `OCP_PLAN_MISMATCH`.
3. **Disk-to-mirror.** The same command without `--dry-run`. Pushes use the `import` account, through an auth file built from the podman secret. TLS is verified with the lab CA. A non-zero exit is `OCP_MIRROR_FAILED`.
4. **Check the cluster files** in `working-dir/cluster-resources/` (section 3). A failure is `OCP_FOREIGN_MIRROR`.
5. **Check each image.** For each line of `images.txt`, `skopeo inspect --raw docker://10.77.0.140:5000/ocp/<path>@sha256:<hex>`. The raw manifest's SHA-256 must equal the digest. A failure is `OCP_IMAGE_MISSING`.
6. **Publish** the cluster files to raw-hosted at `ocp/<bundle>/<product>/cluster-resources/`, only after steps 1 to 5 pass.
7. **Record** one journal line, tag `sc-ocp-load`, in the shape of G6's `sc-import` line: bundle, product, result, code, image count, cluster files, started, finished.
8. **Clean up** the work folder and cache. The archive stays in raw-hosted for a re-run.

Steps 2 and 3 cap oc-mirror's work: `--parallel-images 1 --parallel-layers 2`, if 4.22.22 has them (Task 1 checks `--help`). The container gets `--memory` from Task 1's measurement.

### 3. The cluster-file check (AC2)

oc-mirror v2 writes these, and each is checked:

| File | Field that must start with `10.77.0.140:5000/` |
|---|---|
| `idms-oc-mirror.yaml` (ImageDigestMirrorSet) | every `spec.imageDigestMirrors[].mirrors[]` |
| `itms-oc-mirror.yaml` (ImageTagMirrorSet), if written | every `spec.imageTagMirrors[].mirrors[]` |
| `cs-*.yaml` (CatalogSource) | `spec.image` |
| `cc-*.yaml` (ClusterCatalog), if written | `spec.source.image.ref` |

- `source` fields keep the vendor names, such as `registry.redhat.io/compliance`. That is how a cluster knows what to redirect, so they are allowed.
- Any other file in `cluster-resources/` fails the check, so a new kind of file is looked at before it is trusted *(Claude's call)*.
- The CatalogSource's image digest must equal G6's `catalog_digest` from P1-F6-S4. oc-mirror rebuilds the filtered catalog, so this ties the target's catalog to the one vetting saw.
  - *Changed at pre-flight (2026-11-29): P1-F6-S4 found that the pinned catalog never answers on the target after disk-to-mirror, so its line in `images.txt` follows P1-F5-S2's Ruling M. `rebuilt_catalog_digest` is the digest that does answer (D15). The bundle's manifest records both, and `images.txt` names the pinned one. So the catalog check here, and the catalog line of the per-image check, use `rebuilt_catalog_digest`.*

### 4. Consumption from a pilot (AC3)

One `podman pull` from tgta-pilot02, of the operator image by digest, using S2's trust and policy. This shows a target client, not only the import station, can resolve OpenShift content. *(Claude's call: one pull is enough; the rest are checked with skopeo.)*

S2's `/v2/_catalog` check already allows repos under `ocp/`.

## Interfaces

### Offered to later stories

- `ocp-load <bundle>` on tgta-import01 (`/usr/local/sbin/ocp-load`, from `lab/playbooks/templates/ocp-load.sh.j2`, installed by G6's `import_station.yml`). `--source <dir>` is for the test archive only.
- `lab/import-station/bin/ocp_load.py`, beside G6's `import_bundle.py`, with tests in `lab/import-station/tests/test_ocp_load.py`.
- oc-mirror 4.22.22 in `lab/images/import-tools/Containerfile`, with `/usr/local/share/oc-mirror/release`, as in `acquire-tools`.
- Images at `10.77.0.140:5000/ocp/<original repo path>@sha256:<digest>`. The archive keeps the vendor refs, so G4's per-set `ocp/<set12>/` namespace doesn't appear on the target.
- Cluster files at `https://10.77.0.140/repository/raw-hosted/ocp/<bundle>/<product>/cluster-resources/`.
- Journal tag `sc-ocp-load`. Codes `OCP_HASH_MISMATCH`, `OCP_PLAN_MISMATCH`, `OCP_MIRROR_FAILED`, `OCP_FOREIGN_MIRROR`, `OCP_IMAGE_MISSING`, `OCP_NO_MEMORY`.
- `lab/playbooks/target_ocp_checks.yml`: reads the journal, the cluster files and one pull from tgta-pilot02.
- For P1-F8-S4: the docx risk "oc-mirror from the approved registry" can be marked proven at both ends.

### Assumed from earlier stories

| From | Owner | What this story assumes |
|---|---|---|
| P1-F6-S4 | G6 | The bundle holds `ocp/<product>/mirror_000001.tar`, `isc.yaml` and `images.txt` (one `<original ref>@sha256:<hex>` per line). `ocp_archive.build` returns `catalog_digest`, and it is recorded in `bundle-manifest.json` or `resolved.yaml`. |
| P1-F7-S2 | G6 | `ocp/<product>/**` lands at `raw-hosted/ocp/<bundle>/<product>/**`. `BUNDLE-MANIFEST` at `raw-hosted/bundles/<bundle>/`. The `import-tools` image (`lab/images/import-tools/Containerfile`), the host-wrapper pattern (`import-bundle.sh.j2`), the `import` podman secret, and the lab CA mount. Code in `lab/import-station/bin/`. |
| P1-F7-S1 | G6 | `docker-hosted` on port 5000, with the `import` account able to push nested paths such as `ocp/redhat/redhat-operator-index`. Room on `/var/lib/blobstore`. |
| P1-F6-S2 | G5 | `ocp/` listed in `BUNDLE-MANIFEST`. |
| P1-F5-S2 | G4 | Approved OpenShift content at `10.77.0.131:5003/ocp/<set12>/<original repo path>`. Only P1-F6-S4 reads that. The archive keeps the vendor refs, so the target path is `ocp/<original repo path>`. |
| P1-F8-S2 | G7 | Registry trust and policy on tgta-pilot02. |

## Acceptance criteria

1. **Loaded (story AC1):** `sudo ocp-load <bundle>` ends with `result: loaded`. The journal line names the bundle and four images.
2. **Only the target registry (story AC2):** every mirror field in section 3's table starts with `10.77.0.140:5000/`. A unit test feeds a file with a `quay.io` mirror and expects `OCP_FOREIGN_MIRROR`.
3. **By digest (story AC3):** each image in `images.txt` passes `skopeo inspect --raw` from the target registry, with a matching SHA-256. tgta-pilot02 pulls the operator image by digest.
4. **The catalog is the vetted one:** the CatalogSource's digest equals P1-F6-S4's `catalog_digest`.
5. **No cluster (story AC4):** recorded in the as-built page as a limit, with CRC or SNO as the stretch.
6. **A bad archive is refused:** a one-byte change to a test copy of `isc.yaml` gives `OCP_HASH_MISMATCH` before oc-mirror runs, and nothing is pushed.
7. **Screenshots (story AC5)** and **design in Obsidian (story AC6)**, as in the live proof.

## The live proof

On tgta-import01, after `import-bundle` loaded bundle N. Not between 01:40 and 02:20 UTC.

1. `free -m` and `df -h /var/lib/blobstore`. Record them.
2. `sudo ocp-load <bundle>`, sampling `free -m` each second. Show its last lines and `journalctl -t sc-ocp-load -n 1 -o cat`.
3. From the PXE VM: `target_ocp_checks.yml`.
4. The bad-archive test (AC6), with `--source` pointing at a test copy.

**Shown:** the dry run's image count, the push, the four `skopeo` matches, and the cluster files' mirror lines.

**Screenshots:** the target Nexus browse view of `docker-hosted` under `ocp/`, if the screenshot tool has the site. A text capture of the IDMS and CatalogSource. No secrets: the auth file is inside the container's temp folder and never printed.

## Cost in the lab

- **Disk:** the archive is 4.77 GiB in raw-hosted (P1-F7-S2's cost). This story adds about 1.85 GiB of registry blobs, plus up to about 7 GB of work and cache during the run, deleted after.
- **Memory:** the risk. tgta-import01 has 5 GB, and Nexus uses about 3.6 GB. oc-mirror must fit in what's left. Task 1 measures a dry run first. If it doesn't fit, see risk 1.
- **Time:** about 30 minutes for the load, most of it pushing into Nexus.

## Risks

| Risk | What would happen | Mitigation |
|---|---|---|
| oc-mirror needs more memory than tgta-import01 has free | The container or Nexus is killed | Measure the dry run first. Then cap the container and lower parallel pushes. If still short, raise tgta-import01 to 6 GB for the load and record it in P.17. |
| oc-mirror tries to reach the vendor's registry | The run fails | That is a real finding: record the error, and check the ISC and `--from`. Never add a route out. |
| Nexus refuses a nested path, or a manifest type | The push fails | Task 1 pushes one small test image to `ocp/test/x` first. |
| A failed run leaves blobs behind | Space is used | Cluster files publish only on success, so nothing points at them. Cleanup uses Nexus's own task. |
| oc-mirror's file names change | The check misses a file | Any unknown file in `cluster-resources/` fails the check. |

## Calls for Joe

1. **Where oc-mirror comes from on the target.** This also settles P1-F6-S4's Call 2, which asked the same question (batch overview C60).
   - A, recommended: baked into G6's `import-tools` image, from the same pinned tarball as `acquire-tools` and `bundle_tools`. This follows the bootstrap exception (P.14), like the import's other tools.
   - B: carried in the bundle, by adding `oc-mirror-client` to target A's manifest. The tool then crosses the chain like content. But target A's manifest leaves oc-mirror out on purpose, and each bundle grows by 131 MB.
   - Why A: it keeps your manifest choice and the import's tools in one place. If B, the manifest changes, and `ocp-load` runs the binary from the bundle.
2. **A separate `ocp-load` command, or a step in `import-bundle`.**
   - A, recommended: separate. A failed OpenShift load never rolls back what pilots already use.
   - B: one step at the end of `import-bundle`. One command, but a failure there rolls back the whole bundle, under G6's gate.
   - Why A: the dnf and bootc pilots shouldn't wait on OpenShift. If B, G6's rollback must also undo pushed `ocp/` images.

## Claude's calls

- Load from the store's copy, checked against `BUNDLE-MANIFEST`, because the store is what was read back and hashed.
- A dry run first, so the plan is checked before anything is pushed.
- Publish the cluster files only after every check, so nothing points at a half-loaded set.
- Fail on any unknown cluster file, so a new kind is reviewed before it's trusted.
- Tie the CatalogSource digest to P1-F6-S4's `catalog_digest`, because oc-mirror rebuilds the catalog.
- One pull from tgta-pilot02, to show a target client can resolve the content.
- Delete the work folder after the run, because disk on the store is shared with bundles.
