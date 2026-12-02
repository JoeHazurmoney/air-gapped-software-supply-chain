# OpenShift fixtures

These files are from a spike of oc-mirror 4.22.22 on tgta-import01. The bundle was `target-a-2026.11-4`. The spike ran on 2026-11-30.

The refs keep the spike's `spike-f8s5/` prefix. Test helpers rewrite it to `ocp/`. Do not edit it here.

## Cut files

- `bundle-manifest.json` is cut. It keeps `bundle`, `schema_version`, `tools` and the one `ocp-operators` entry. The other seven entries are gone.
- `BUNDLE-MANIFEST` is cut. It keeps four lines: `bundle-manifest.json` and the three `ocp/ocp-operators/` files.
- `catalog.json` is whole. The spike's catalog held only `file-integrity-operator`, so there was nothing to cut.

## The hash in BUNDLE-MANIFEST differs on purpose

The `bundle-manifest.json` line in `BUNDLE-MANIFEST` is the real hash of the full file. This cut file hashes to something else. A test that checks that line against this file will fail. That is expected.

The `images.txt` and `isc.yaml` lines match their files here. The `mirror_000001.tar` line is real, but the 5 GB tar is not kept.
