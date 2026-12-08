# The acquire code (lab/seed/dmz-acquire/bin)

The scripts that the DMZ acquire pipeline (`../.gitlab-ci.yml`) runs in the
acquire-tools image. P1-F2-S8 changed the pipeline from one drop to one drop per kind.

## The pipeline

Six jobs run in parallel: `acquire-oci`, `acquire-rpm`, `acquire-raw`,
`acquire-feed`, `acquire-ocp` and `acquire-catalog`. Each job makes its own drop,
`drop-<yyyymmdd>-<pipeline iid>-<eco>`, and runs these steps (the shared `.acquire` template):

1. `ledger.py read` lists the pins already sent, from the `sent` branch, minus any `RESEND` entries.
2. The acquire script (`acquire_<eco>.py`) skips those pins, verifies the rest and writes `pins-<eco>.json`.
3. `drop.py part` lists the files. `drop.py empty` ends the job with `NOTHING NEW <eco>`
   when there are none: nothing is pushed, sealed or recorded.
4. `drop.py push`, then `drop.py seal` (SHA256SUMS goes up last), then `ledger.py write`.

An `ocp` record names its tar files in `archives` (`name`, `sha256`, `size_bytes`).
`acquire_ocp.py` hashes each tar once when it writes the record. `drop.py part` and `drop.py seal`
then check that the files under the record's `drop_path` are exactly those, with those hashes, so a stray
file can't ride along under the record. The codes are `ARCHIVES_MISSING` (no usable list),
`ARCHIVE_MISSING` (named, not there), `ARCHIVE_UNLISTED` (there, not named) and `ARCHIVE_MISMATCH`
(hash or size differs). Deploy this project before the intake: the intake rejects `ocp` records without `archives`.

`DROP_PUSH=false` reads no ledger and skips step 4's three commands. `raw` and `feed`
share `acquire_raw.py`, split by `--kind raw|feed`.

## Extra digests (P2-F9-S1, #251)

`acquire_rpm.py` and `acquire_raw.py` take `--digest-policy`. The CI file passes it the catalog's `digests.yaml`. The file lists the extra digests to write beside SHA-256, and a missing file means none (the log says `DIGESTS none`). Just before each record is checked against its schema, the job hashes the file once and adds `digests`. It also compares the SHA-256 with the record's `digest`. The codes are `DIGEST_UNSUPPORTED` (a bad policy, name or value) and `DIGEST_MISMATCH` (the bytes no longer match, so no record is written). `oci`, `ocp` and `catalog` records get no `digests`, and `SHA256SUMS` does not change. The shared helper is `digests.py`, a byte-for-byte copy of `catalog/tools/digests.py`. A test keeps the copies equal. Fingerprints may be 40 hex (OpenPGP v4) or 64 (v6). The long key ID is the last 16 hex of a v4 fingerprint and the first 16 of a v6 one.

## Vendor evidence (#57)

`acquire-oci` and `acquire-rpm` also put the vendor evidence they checked into the drop. The vetting job in the
enclave uses it to check again, because the DMZ is not trusted. Files go to `evidence/<eco>/<name>/`, each with
its own record (`ecosystem: "evidence"`) in `records/<eco>/`. `drop.py` counts them like content: every file
under `content/` or `evidence/` has exactly one record, and `SHA256SUMS` lists them all. An `oci` evidence folder is
`<product id>--<16 hex>` and needs an image record of that product in the drop. No evidence file may be over 1 MiB.

- **`oci`, every image:** `index-manifest.json`. With `cosign-key`: also `cosign.pub` and `cosign-signature.json`
  (the output of `cosign download signature`). The signature is fetched right after the check, and the enclave verifies
  it offline against the pinned key. Output over 1 MiB fails the image.
- **`rpm`, an entry with a new package:** `gpg-key.asc`, the vendor's public key. An entry with no new package adds no key.
- **`rpm`, a pinned metadata key (#58):** `gpg-metadata-key.asc`, on the same runs. It is the key that signs `repomd.xml`, when that is not the package key. The enclave imports it only when its primary fingerprint is the pin.
- **`rpm`, a whole-repo entry:** its key files on every run, because the metadata travels every run.
- **A failed fetch fails that image or entry** with a coded `ERROR`. No half-evidence is written.
- **No key record without `--drop`.** With no drop, a record would point at a file that was never kept.
- **Keyless images** carry only `index-manifest.json`. Sigstore keyless can't be checked offline yet, so the enclave
  checks those by hash.
- **Only new drops carry evidence.** Pins already in the ledger are not sent again. To get evidence for an old item,
  use `RESEND`.
- **Deploy order:** the intake first, then acquire, as for the catalog job. The intake rejects a stray or mismatched evidence file.

## Whole-repo rpm entries (P1-F2-S9)

`acquire_rpm.py` handles an entry with `source.whole_repo: true` on the same path as a subset, with these differences.
The module's docstring lists every step and code.

- **The package list is `primary.xml`.** It is read only after `repomd.xml` verifies against a pinned key. No signature, or a key the catalog doesn't pin, is `METADATA_SIGNATURE_REQUIRED`.
- **Checks before any download:** sha256 only (`CHECKSUM_TYPE_UNSUPPORTED`), a safe `location href`, a file name of at most 120 characters and unique (`METADATA_INVALID`), and a NEVRA the record schema accepts (`NEVRA_UNSUPPORTED`).
- **The fetch is the script's own,** not `dnf`: by `location href`, four at a time, each streamed to disk. A failed download gets 3 tries, after 5 and then 20 seconds, then `DOWNLOAD_FAILED`. A check failure is never retried.
- **All or nothing.** A package that fails its hash or signature check fails the run (exit 1). The run keeps checking the rest, so one run names every bad package. Nothing is pushed, sealed or recorded.
- **Only unsent packages are fetched.** The ledger's `rpm-repo:` keys decide. Each skipped package prints one `SKIP` line.
- **The job's timeout is 3 hours.**

## The catalog job

`acquire-catalog` (P1-F1-S5) sends the DMZ catalog inward as a git bundle of `refs/heads/main`,
in its own drop. The drop holds `content/catalog/dmz-catalog-<commit12>.bundle` and
`records/catalog/dmz-catalog.json`. The enclave reviews it before it counts.

- It clones in full (`CATALOG_DEPTH` is `""` for this job, `"1"` for the rest), because the enclave
  checks that each new commit descends from the one it has. A shallow clone fails with `SHALLOW_CLONE`.
- Its pin is `catalog:<tree id of catalog/>`, id `dmz-catalog`. A commit that changes only the CI file or
  the README has the same tree, so the job prints `SKIP` and sends nothing.
- `RESEND=dmz-catalog` sends it again, and so does `all`. Entry IDs never use `dmz-catalog`.
- The record's `source_url` is `https://<host>/<project>.git`. The job token is never in it.
- The job's scratch folder is `/tmp/work-<eco>`, apart from the clone in `/tmp/catalog`,
  because `acquire_catalog.py` deletes its scratch folder when it ends.

## The ledger

The `sent` branch of the acquire project holds `sent/<drop>.json`, one file per sealed drop:
the pins sent, with their keys (`oci:`, `rpm:`, `rpm-repo:`, `raw:`, `ocp:`, `catalog:`; a feed has no key).
A whole-repo entry's keys are `rpm-repo:<entry id>:<nevra>`. `RESEND=<entry id>` clears only those, never a subset entry's `rpm:` keys.
It is written only after the seal, so a failed write causes a resend and never a loss.
`RESEND` (`all`, or a comma-separated list of catalog entry IDs) sends those entries again.

## Triggers

A schedule, "Run pipeline" by hand, or the catalog's `trigger-acquire` job when its main changes.
Each runs only on the protected main.
