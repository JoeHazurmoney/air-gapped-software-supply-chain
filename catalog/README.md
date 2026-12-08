# Software catalog

One entry per product the program may use. The DMZ acquire job pulls only what
the catalog lists, from the source it names, and verifies it the way the entry
says. The vetting enclave keeps its own reviewed copy and rejects anything that
isn't in it. Design: [cross-enclave-architecture.md](../docs/02-design/02-architecture.md#the-control-plane-in-brief),
"Control plane". To add a product, start with [ADDING.md](ADDING.md). For a new version, check
[RENOVATE.md](RENOVATE.md) first: Renovate may have opened the merge request already.

| Path | What |
|---|---|
| `entries/<id>.yaml` | One product per file; the file name is the product ID |
| `schema/catalog-entry.schema.json` | JSON Schema for an entry |
| `schema/manifest.schema.json` | JSON Schema for a system manifest |
| `schema/acquisition-record.schema.json` | JSON Schema for an acquisition record: what the DMZ acquired, from where, how it was verified (P1-F2-S2, S3, S5) |
| `schema/vetting-record.schema.json` | JSON Schema for a vetting record: what the vetting enclave checked about one stored file, and what it decided (P1-F4-S4). A copy for the vetting project's tests is in `lab/seed/vetting/tests/fixtures/`; a catalog test fails if the two differ |
| `schema/promotion-entry.schema.json` | JSON Schema for one promotion index entry: an approved file, image platform or mirror archive, where its approved copy is, who approved it, and which later drops carried it (P1-F5-S1). A copy for the vetting project's tests is in `lab/seed/vetting/tests/fixtures/`; a catalog test fails if the two differ |
| `schema/ocp-set.schema.json` | JSON Schema for `set.json`: what the promotion job learned when it pushed one vetted OpenShift archive set into the approved registry, stored at `ocp/<set12>/set.json` in `approved-raw` (P1-F5-S2). A copy for the vetting project's tests is in `lab/seed/vetting/tests/fixtures/`; a catalog test fails if the two differ |
| `digests.yaml` | The extra digests the pipeline adds beside SHA-256. `extra_digests: []` means none. Allowed names are `sha384` and `sha512`. Changes by catalog MR (P2-F9-S1) |
| `tools/validate_catalog.py` | Schema plus the rules a schema can't express |
| `tools/validate_manifest.py` | Checks a system manifest against the catalog |
| `tools/check_closure.py` | Every package in a measured RPM dependency closure is carried by an active entry |
| `SIZING.md`, `sizing/` | Measured size of every candidate (story P1-F1-S0) |
| `RENOVATE.md` | What Renovate can and can't find for the DMZ catalog, its limits, how to work a Renovate MR, and how to add a product to its watch list (story P1-F1-S10) |
| `CHANGING.md` | **Work instructions:** a new version or a new product, from the DMZ GitLab (the catalog's working home) to the enclave's manifests |

## An entry

```yaml
id: almalinux-10-appstream                 # = file name; manifests reference it
description: AlmaLinux 10 AppStream, representative subset
ecosystem: rpm                             # rpm | oci | raw | ocp
license: LicenseRef-per-package            # SPDX expression, Commercial, or LicenseRef-
support_end: 2035-05-31                    # past dates warn
owner: supply-chain
requires: [almalinux-10-baseos]            # optional: entries this one needs at install time
source:
  repo_url: https://repo.almalinux.org/almalinux/10.3/AppStream/x86_64/os/
  packages:                                # exact builds, never just names
    - nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64
verification:
  method: gpg
  gpg_fingerprint: <40 or 64 hex characters>
```

| Ecosystem | `source` | Allowed `verification.method` |
|---|---|---|
| `rpm` | `repo_url`, then **either** `packages` (exact NEVRAs, with optional `advisories`) **or** `whole_repo: true` (every package the repo lists, no `advisories`). See "Two shapes of an `rpm` entry" | `gpg` + `gpg_fingerprint` + `gpg_key_url`, and optionally `metadata_gpg_fingerprint` + `metadata_gpg_key_url` |
| `oci` | `images` (each `…@sha256:`), optional `platforms` | `cosign-key`, `cosign-keyless`, or `digest` (no vendor signature; the digest is the pin) |
| `raw` | `url` (versioned path), optional `checksums_url` and, for the vendor's signature on it, `checksums_bundle_url` (Sigstore; needs `identity` + `issuer`) or `checksums_signed_url` (inline gpg; needs `gpg_fingerprint` + `gpg_key_url`); or a vendor feed: `feed` (`clamav-cvd` with `files`, `grype-db-v6` with `listing_url`) + `tool` + `feed_reason` | `sha256`, `gpg` or `vendor-signature`; `vendor-signature` for `clamav-cvd`, `listing` (the checksum comes from the vendor's own unsigned listing; needs `description`) for `grype-db-v6` |
| `ocp` | `oc_mirror_version`, plus `operators` (catalog by digest; each package with channel and version) and/or `release` | `digest` |

Three optional fields (story P1-F1-S9, adding a product):

- `source.latest_url_reason` (raw, with `url`): why the URL has no version in its path, for a vendor that
  publishes one file at a fixed address. The pinned `verification.sha256` still catches any change.
  A floating word such as `latest` in the path is refused even with a reason.
- `source.md5_list_url` (raw, with `url`): the vendor's list of MD5 sums, for a vendor that publishes
  only MD5. Only the `pin_raw.py` helper reads it, to check the file when it writes a new pin. The acquire job doesn't.
- `scan_exceptions` (top level, up to 10): known false positives of the malware scan for this product only.
  Each item has `signature` (the exact name `clamscan` prints, no wildcards) and `reason` (at least 20
  characters). The validator refuses limit and encrypted results, any EICAR name, and duplicates.

### Two shapes of an `rpm` entry

An `rpm` entry says what it carries in one of two ways. It must use exactly one.

- **A subset** (`packages`) names every build it carries. This is the default. Use it when you know what
  the systems need, as with the AlmaLinux and GitLab entries. The builds don't change until you change the entry.
- **A whole repo** (`whole_repo: true`) carries every package the repo lists on the day the job runs. Use it when
  the real need is "the whole repository", for example a vendor repo kept as a snapshot. There is no
  package list to keep, so nothing can drift out of date. The cost is size and a stricter signature rule.

```yaml
source:
  repo_url: https://repo.almalinux.org/almalinux/10.3/BaseOS/x86_64/os/
  whole_repo: true
verification:
  method: gpg
  gpg_fingerprint: EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572
  gpg_key_url: https://repo.almalinux.org/almalinux/RPM-GPG-KEY-AlmaLinux-10
```

**A whole repo needs a signed `repomd.xml`.** With no package list, the only thing that says which packages
belong is the repo's own metadata. So `repomd.xml` must have a signature that verifies against a key the
catalog pins. Without one, the job fails the entry (`METADATA_SIGNATURE_REQUIRED`). A signature by a key the
catalog doesn't pin (`other-key`), or no signature (`unsigned`), is never enough. Every package still gets its own
`rpmkeys -K` check against the package key.

**The metadata key (#58).** Some vendors sign `repomd.xml` with a different key from the one that signs the
packages. GitLab's runner repo is the known case. Pin that second key with `metadata_gpg_fingerprint` and
`metadata_gpg_key_url`. They go together, and either one alone is `MISSING_PIN`. Any `rpm` entry may use them,
subset or whole repo. Once pinned, the metadata key must verify `repomd.xml`. If the signature is by another key,
or missing, the entry fails with `METADATA_SIGNATURE_REQUIRED`. It never falls back to the package key. The
metadata key checks the metadata only, never a package.

`gpg_key_url` is now required for every `rpm` entry, because the acquire job always fetches the key.

**A whole repo moves.** Each run takes the snapshot the mirror serves at that moment, so two runs can differ.
The ledger records every package it sent, and the next run sends only the packages it has not sent. A build the
repo dropped is not taken back from anything already sent. It just isn't offered again.

**It is listed in a manifest with `channel`, never `pinned`.** A whole repo has no version to pin.
`validate_manifest.py` fails it with `PINNED_WHOLE_REPO`.

**On or off.** `almalinux-10-baseos-snapshot` is in the repo as a comment-only file. It is large, and
the proof of concept carries the BaseOS subset. To turn it on, uncomment the lines between `# BEGIN ENTRY` and
`# END ENTRY`. They already hold `size_bytes`, from the measure of 2026-11-28. A test keeps those lines valid.

## Acquisition records

The DMZ acquire jobs write one record per file or image. Common fields: `product_id`, `ecosystem`,
`source_url`, `acquired_at`, `digest`, `size_bytes`, `verification`, `tool`, `catalog_commit`, `job`.
`verification.method` is the entry's method, or `https` (only the TLS connection vouches for the file)
or `repo-metadata` (checked against the repository's `repomd.xml`); `result` is `verified`,
`unsigned-digest-pinned` or `https-only`.

An `ocp` record (oc-mirror, P1-F2-S6) has `size_bytes`, `tool` (oc-mirror and its version) and `content`:
one `{image, digest}` item for each image it mirrored, where `image` is the source reference
(`<registry>/<repo>@sha256:<hex>`). Its `drop_path` is `content/ocp/<id>`. The vendor doesn't sign the
operator index, so `verification` says `digest` / `unsigned-digest-pinned`. An `oci` record's `content`
items are platform manifests instead: each needs `platform` and `size_bytes`.

An `rpm` record has `repo_metadata` (the `repomd.xml` revision and sha256 it was checked against, and
whether `repomd.xml.asc` verified: `pinned-key` for the package key, `pinned-metadata-key` for the entry's metadata key,
`other-key` or `unsigned`) and
exactly one of `nevra` (a package) or `metadata_type` (`repomd`, `repomd-signature`, `primary`, `updateinfo`,
`modules`). A package's `digest` is the whole-file sha256 that the repository's `primary.xml` lists.
When a metadata key is pinned, the `repomd` and `repomd-signature` records name it in `verification.key_url`
and `key_fingerprint`. Package records keep the package key. A whole-repo entry writes one record per package it
sends. Their `tool` is `acquire_rpm.py`, because the script fetches those packages itself and `dnf` doesn't.

`drop_path` (optional) is where the file, or an image's OCI layout folder, sits in the drop, relative to the drop folder.

**Extra digests (P2-F9-S1, #251).** `digest` stays the required SHA-256. An `rpm`, `raw` or evidence record may also
carry `digests`, an object with `sha384` (96 lower-case hex digits) and `sha512` (128). It needs at least one name and
allows no others, so a typo fails validation. `oci`, `ocp` and `catalog` records never carry it, because OCI digests stay
SHA-256. Every check that reads a file's digest checks every digest the record carries. A name it doesn't know fails closed.

**`digests.yaml` picks which extras the pipeline writes.** The acquire `rpm`, `raw` and `feed` jobs read it with
`--digest-policy`, and the release build reads it from its catalog clone. A missing file means none, because older catalog
commits have no such file. Intake, vetting and the import station never read it. They check whatever digests a record or
bundle carries, so turning the setting off never strands a record already written. Change it by catalog MR, like any other
catalog file. See [CHANGING.md](CHANGING.md#d-the-extra-digests-setting).

**Fingerprints.** Every pinned fingerprint (`gpg_fingerprint`, `metadata_gpg_fingerprint`, a record's `key_fingerprint`)
is 40 hex digits (OpenPGP v4) or 64 (v6). The long key ID is the last 16 hex digits of a v4 fingerprint and the first 16 of
a v6 one. The short ID is the last 8 of the long ID.
`primary` is repodata's `primary.xml`, which `repomd.xml` lists.

An evidence record (#57) describes a file the DMZ checked, kept so the enclave can check it again. It has
`ecosystem: "evidence"`, `evidence_for` (`oci` or `rpm`), `evidence_role`, `product_id`, `drop_path` and
`digest` (the file's own `sha256:`). The file sits at `evidence/<eco>/<name>/<file>` and the record at
`records/<eco>/<name>--<role>.json`. The five roles:

| Role | For | File | What the enclave checks |
|---|---|---|---|
| `index-manifest` | every `oci` image | `index-manifest.json` | its bytes hash to the pinned digest, and it names the stored platform digest |
| `cosign-key` | `oci` with `cosign-key` | `cosign.pub` | its sha256 equals the entry's `cosign_key_sha256` |
| `cosign-signature` | `oci` with `cosign-key` | `cosign-signature.json` | the signature verifies offline with `cosign.pub`, and its payload names the pinned digest |
| `gpg-key` | `rpm` with a new package; a whole-repo entry on every run | `gpg-key.asc` | its primary fingerprint equals the entry's `gpg_fingerprint` |
| `gpg-metadata-key` | `rpm` with a pinned metadata key, on the same runs as `gpg-key` | `gpg-metadata-key.asc` | its primary fingerprint equals the entry's `metadata_gpg_fingerprint` |

Each evidence file has exactly one record, the same one-to-one rule as for `content/`. For `oci`, `<name>` is
`<product id>--<digest16>`, the image's folder name under `content/oci/`. For `rpm` it is the product id.
Evidence is allowed for `oci` and `rpm` only. The enclave finds an item's evidence by `product_id` and
`drop_path`, and checks the file's bytes against the catalog. It never trusts the record.

Not carried: raw `sha256` files, `clamav-db` (a `.cvd` holds its own signature) and `grype-db` (its listing is
already a file). An `oci` image with `cosign-keyless` carries only its `index-manifest`. Many projects, such as syft
and grype, sign keyless with Sigstore. Checking that offline needs a trust root and a transparency-log bundle that
Phase 1 doesn't build. So the enclave checks those images by hash only and marks the signature not checkable.
That fits the trust work in Phase 2. Only new drops carry evidence: see `docs/superpowers/history/phase-1-pages/drops-downstream.md`.

A `raw` record has `size_bytes`. The product file's record has no `metadata_type`; the files that vouch
for it do: `checksums`, `checksums-signature` (the Sigstore bundle or the signed copy) and `listing`.
`version` is the vendor's version of the content where it has one (a ClamAV `.cvd`'s `Version`, the
grype database's `built` time). A file checked against a signed checksums file records who signed it
(`identity` and `issuer`, or `key_url`, `key_fingerprint` and `key_id`); the grype database has only
the vendor's unsigned listing, so its records say `https` / `https-only`.

## Rules the validator enforces

| Code | Fails when |
|---|---|
| `SCHEMA` | The entry doesn't match the schema |
| `ID_FILENAME` | `id` differs from the file name |
| `DUPLICATE_ID` | Two entries share an `id` |
| `REQUIRES` | An id in `requires` isn't an active entry (a comment-only file doesn't count), or an entry requires itself |
| `FLOATING` | The source can move under us: a `latest`/`stable`/`current`/… path segment or tag; an image without a digest; a raw URL with no version in its path unless `latest_url_reason` says why; an RPM repo URL with only a major release (as `almalinux/10/` was when 10.3 replaced 10.2, lesson I1.1) unless `major_only_reason` says why |
| `SCAN_EXCEPTION` | A `scan_exceptions` item names a limit or encrypted result (`Heuristics.Limits.`, `Heuristics.Encrypted.`), an EICAR signature, or repeats another item |
| `MISSING_PIN` | The verification block or the pin its method needs is missing, or only one of `metadata_gpg_fingerprint` and `metadata_gpg_key_url` is given |
| `SUPPORT_END` | *Warning only:* the vendor's support has ended |
| `DIGEST_UNSUPPORTED` | `digests.yaml` names a digest the tools can't make, repeats a name, or is not well formed |

**RPM subsets are explicit package lists.** An RPM entry names every build it carries,
including the dependencies of other entries that come from its repo. Example: `gitlab-ee-rpm`
holds only `gitlab-ee`; the Perl modules it needs are in `almalinux-10-appstream`, grouped
under a `# needed by gitlab-ee-rpm` comment. A manifest that lists `gitlab-ee-rpm` therefore
also lists the AlmaLinux entries. The entry says so in `requires` (for `gitlab-ee-rpm`: `almalinux-10-baseos` and `almalinux-10-appstream`), and the manifest validator fails a manifest that leaves one out. The lists were resolved by `catalog/sizing/measure.py`
(`dnf download --resolve` in AlmaLinux 10.3) against a minimal system. This is a pinned
stand-in for the design's channel resolution; see "Control plane" in the design.

**Whole-repo entries.** An entry with `source.whole_repo: true` carries a snapshot, not a list of builds.
It has no `packages`, so the "RPM subsets" rule above doesn't apply to it. The closure check skips it and warns
(see below), and it doesn't count as carrying any package for another entry.

**`support_end` when the vendor publishes none** (syft, grype, community.general): the date we
next check for a newer release, said so in `notes`. Six months out is the default.

**Old minor releases move.** AlmaLinux 10.3 and EPEL 10.3 are current, so their trees are on
the live mirrors. When 10.4 ships they move to `vault.almalinux.org/10.3/` and
`dl.fedoraproject.org/pub/archive/epel/10.3/`, and `repo_url` has to follow (lesson I1.1).

**Commented-out entries.** A file that holds only comments is a product we know about
but don't carry, usually because of size. The validator lists it and doesn't check it.
Its measured size is in `SIZING.md`. `almalinux-10-baseos-snapshot.yaml` is one: the whole entry sits between
`# BEGIN ENTRY` and `# END ENTRY`, commented out.

### Dependency closure check

`tools/check_closure.py` compares `sizing/measured.json` with the catalog. Run it after
`catalog/sizing/run.sh --rpm-only` regenerates `measured.json` on the PXE VM; CI runs it too. A product's closure can change
when it moves to a new version, and a package no entry carries is missing on the high side of the
air gap.

| Code | Level | Meaning |
|---|---|---|
| `CLOSURE_MISSING` | error | A package in the closure of an active RPM entry isn't carried by any active RPM entry (matched on name, version, release, arch; a missing epoch equals 0) |
| `CLOSURE_STALE` | error | An enabled, active RPM record was not measured against exactly the two bootc baseline images pinned in `sizing/candidates.yaml` (missing fields, or digests that differ from the pins) |
| `CLOSURE_NO_PICKS` | error | An enabled, active RPM record does not hold its entry's own picks, or has no packages |
| `CLOSURE_PICK_DRIFT` | error | A record holds another build of a package its own entry pins, whether a pick or a carried dependency |
| `CLOSURE_UNMEASURED` | warning | An active RPM entry has no enabled measured record, so its closure was never checked |
| `CLOSURE_WHOLE_REPO` | warning | An active whole-repo entry. Its closure isn't checked, because the catalog names no builds. It doesn't count as carrying packages for other entries |

The measure resolves each RPM entry against the rpm database of each pinned `almalinux-bootc-10.3`
build and keeps the union. A closure leaves out only what both builds already have at a new enough
version. The entry's own picks are always counted. A pin's dependencies float to the repo's newest
build on the day the measure runs.

Measured records whose id isn't an active entry are sizing-only candidates and are skipped.

**Sizing a whole repo.** A candidate in `sizing/candidates.yaml` with `whole_repo_url` is measured from the repo's
`repomd.xml` and `primary.xml`. The measure adds up every package's size. It needs no `dnf` and no baseline images.
`almalinux-10-baseos-snapshot` is the candidate, and it is off (`enabled: false`) except during a proof. To
measure one candidate and leave the other records alone, run `catalog/sizing/run.sh --only <id>` on the PXE VM.

**Sizing `ocp` entries.** `measure.py` dry-runs oc-mirror for each `ocp` entry when
`REGISTRY_AUTH_FILE` is set, and skips them when it isn't. The record holds the image list, the
unique blobs, and the size as a drop. oc-mirror's archive stores the operator index three times,
so the drop is about 2.6 times the blob total. `ocp-operators` is 4 images, 1.850 GiB of blobs
and 4.77 GiB as a drop. The real archive was 4.91 GiB. The closure check ignores `ocp` records.

**The oc-mirror version.** `oc_mirror_version` is the release (`4.22.22`). The binary reports
`4.22.0-<build>`, so the acquire job compares the entry with a release file in the image.

## System manifests

A manifest lists the catalog entries one system runs, and nothing else (principle 5).
One file per system, named after it: `target-a.yaml`.

```yaml
system: target-a                           # = file name
description: Pilot system A.               # optional
owner: target-a
entries:
  - catalog: almalinux-10-baseos           # a catalog entry id
    channel: {arch: x86_64, errata: [security, bugfix]}
  - catalog: gitlab-runner-rpm
    pinned: 19.6.0
```

Each entry has `catalog` and exactly one of:

- `channel`: take whatever the reviewed catalog entry carries now. As the catalog entry is
  updated (new builds, a new image digest), the system follows. The keys record the intent the
  bundle builder applies (P1-F6); they are free-form and may be empty (`{}`).
- `pinned`: this exact version. It must be carried by the catalog entry (an RPM version, an
  image tag or digest, a version in a raw URL). If a catalog update drops it, validation fails
  until the manifest is changed.

What `pinned` is matched against, by ecosystem:

| Ecosystem | `pinned` equals |
|---|---|
| `oci` | The tag of an image in `source.images`, or its `sha256:` digest |
| `rpm` | The version or `version-release` of a package in `source.packages` (epoch ignored). A whole-repo entry can't be pinned: use `channel` |
| `raw` | A version number in the path of `source.url` (a leading `v` is ignored on both sides) |
| `ocp` | `source.release.version` or the version of an operator package (a leading `v` is ignored) |

Manifests live in the vetting enclave's GitLab `manifests` project. `lab/seed/` holds only the
seed copy that is proposed there once; after that, change it in GitLab.

| Code | Fails when |
|---|---|
| `SCHEMA` | The manifest doesn't match the schema, isn't a mapping, or has both or neither of `channel` and `pinned` on an entry |
| `SYSTEM_FILENAME` | `system` differs from the file name |
| `DUPLICATE_ENTRY` | A catalog id is listed twice |
| `UNKNOWN_ID` | The id isn't an active catalog entry (the message says so when its file is commented out) |
| `MISSING_REQUIRES` | An entry's `requires` ids aren't all listed in the manifest |
| `PINNED_NOT_IN_CATALOG` | The `pinned` value isn't carried by the catalog entry; the message lists what it does carry |
| `PINNED_WHOLE_REPO` | A whole-repo `rpm` entry is listed with `pinned`. It has no version; list it with `channel` |

The manifest validator doesn't check the catalog; run `validate_catalog.py` for that.

```bash
python catalog/tools/validate_manifest.py --catalog catalog/entries lab/seed/manifests/*.yaml
```

## Running the checks

CI runs them on every pull request that touches `catalog/` (`.github/workflows/catalog.yml`).
Locally, in the same pinned container:

```bash
podman run --rm -v "$PWD:/work:Z" -w /work \
  docker.io/library/python:3.15.2-slim-trixie@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928 \
  sh -c 'pip install -q --require-hashes -r catalog/tools/requirements.txt &&
         python -m unittest discover -s catalog/tools/tests &&
         python catalog/tools/validate_catalog.py catalog/entries &&
         python catalog/tools/validate_manifest.py --catalog catalog/entries lab/seed/manifests/*.yaml'
```

To change dependencies, edit `tools/requirements.in` and regenerate `requirements.txt`
with `pip-compile --generate-hashes --strip-extras --allow-unsafe` in that container.

## Changing the catalog

Every change goes through a pull request to `main`. In the design, the supply chain
owner approves catalog changes. The vetting enclave reviews each change again when
it arrives with a drop (story P1-F1-S5).
