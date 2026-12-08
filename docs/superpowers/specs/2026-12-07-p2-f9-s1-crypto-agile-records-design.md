# P2-F9-S1: crypto-agile records and checks

Issue [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251). Approved by Joe on 2026-12-07, with the full story rules (repo and live lab).

## The problem

The pipeline's own formats pin one hash and one key format. Every record, list and check assumes SHA-256 digests and 40-hex OpenPGP fingerprints.

Vendors are moving on. Red Hat now signs new products with a post-quantum (PQC) key as well as its RSA key. That key is an OpenPGP v6 key, with a 64-hex fingerprint. Customers who require CNSA 2.0 also need SHA-384 or SHA-512 digests.

Today a v6 fingerprint fails the catalog schema, so it can't even be pinned. And a stronger digest has nowhere to go. This story makes room for both, without breaking the records we already have.

## What changes, in one line each

1. **Fingerprints** are 40 hex (v4) or 64 hex (v6), in every schema and every check. Key IDs stay 8 to 16 hex.
2. **Records may carry extra digests.** SHA-256 stays required and unchanged. About 1,100 lab records still validate.
3. **Every check that verifies a file's digest checks every digest present.** An algorithm it doesn't know fails closed.
4. **One setting picks the extra digests.** It lives in the catalog. The default is none. The lab proof turns on SHA-384.
5. **The bundle may carry `BUNDLE-MANIFEST.sha384`.** The import station checks it when it's there.
6. **A probe answers the PQC question.** It tests whether the acquire and vetting images can check a Red Hat v6 signature.

## The digest shape

An acquisition record gets one optional field:

```json
"digest": "sha256:9f2c...e1",
"digests": {"sha384": "5b1e...07"}
```

- `digests` is an object. Its keys are `sha384` and `sha512`. Its values are lower-case hex: 96 for SHA-384, 128 for SHA-512.
- The schema sets `minProperties: 1` and `additionalProperties: false`. So a typo or an unknown name fails validation.
- `digest` stays as it is. Every reader that knows only SHA-256 keeps working.

**Why this shape:** one object holds every extra digest, so a check loops over one field, and a new algorithm is one schema line.

We rejected two other shapes. A list of `"sha384:<hex>"` strings needs parsing and allows duplicates. Separate `sha384` and `sha512` fields mean each check must name each field.

`digests` is not allowed on `oci` and `ocp` records. Their bytes are named by OCI digests, which stay SHA-256. We never rewrite a vendor's OCI digest.

## The setting

A new catalog file, `catalog/digests.yaml`:

```yaml
# The digests the pipeline adds beside SHA-256. Allowed: sha384, sha512. Empty means SHA-256 only.
extra_digests: []
```

- **Why the catalog:** both enclaves already read it, it's reviewed by MR, and it crosses with the rest of the catalog. One file sets the rule for every stage.
- `validate_catalog.py` checks it. An unknown name or a repeat fails the catalog check.
- The acquire jobs read it with a new `--digest-policy` flag. The release build reads it from its own catalog clone.
- **A missing file means none.** Older catalog commits have no such file. The job logs `DIGESTS none` so the run shows the choice.
- Intake, vetting and the import station never read the setting. They check whatever digests a record or bundle carries. So turning the setting off never strands a record already written.

## The shared helper

One small module, `digests.py`, holds the rules. Its main copy is `catalog/tools/digests.py`. The acquire, intake, vetting and release seeds each keep a byte-for-byte copy in their `bin/`, as the import station does with `layers.py`. A test checks the copies match.

- `KNOWN = {"sha384": 96, "sha512": 128}`.
- `parse_policy(path)` reads `digests.yaml` and gives the list. A bad file is an error.
- `hash_file(path, algs)` reads the file once and gives `{alg: hex}` for SHA-256 and each extra.
- `check(path, sha256, digests)` hashes once and compares every digest. It names the first mismatch.
- Two new codes. `DIGEST_UNSUPPORTED`: a name the helper doesn't know, or a value of the wrong length or case. `DIGEST_MISMATCH`: the bytes don't match a digest.

## The flow

```mermaid
flowchart LR
  S["catalog/digests.yaml<br/>extra_digests: [sha384]"]
  subgraph DMZ["DMZ"]
    A["acquire_raw / acquire_rpm<br/>hash once: sha256 + sha384<br/>record.digests"]
  end
  subgraph VET["Vetting enclave"]
    I["intake<br/>full_check hashes once,<br/>checks every digest"]
    V["vetting<br/>fetch checks every digest,<br/>copies them to subject.digests"]
    R["release build<br/>checks fetched files,<br/>writes BUNDLE-MANIFEST.sha384"]
    M["write_media<br/>sha256sum -c and sha384sum -c"]
  end
  subgraph TGT["Target"]
    X["import station<br/>sha256sum -c and sha384sum -c<br/>refuses on any mismatch"]
  end
  S --> A
  S -. "crosses with the catalog" .-> R
  A -->|drop| I --> V --> R --> M -->|media| X
  I -->|DIGEST_MISMATCH| F1["drop refused"]
  X -->|HASH_MISMATCH| F2["bundle refused"]
```

## Stage by stage

### Acquire (DMZ)

- `acquire_raw.py` and `acquire_rpm.py` take `--digest-policy`. The CI file passes `/tmp/catalog/catalog/digests.yaml`.
- Each record that names a file gets `digests` just before schema validation. That's one place in each main loop. It covers raw files, RPM packages, repo metadata and evidence keys.
- The same pass rehashes SHA-256 and compares it with `digest`. A file that changed after its check fails with `DIGEST_MISMATCH`.
- `oci`, `ocp` and `catalog` records get no `digests`.
- The drop's `SHA256SUMS` doesn't change.

### Intake

- `intake_drop.py` reads the records before the full check, not after. It then builds a map of drop path to digests.
- `verify.full_check` takes that map. It hashes each file once, for SHA-256 and the extras together. So a big drop isn't read twice.
- A wrong digest refuses the drop with `DIGEST_MISMATCH`. An unknown name refuses it with `DIGEST_UNSUPPORTED`.
- `check_evidence` already ties each evidence record to `SHA256SUMS`. It doesn't change.

### Vetting

- `checks.fetch` gets the item's extra digests from its record, when the record's `drop_path` is the file. It checks them on every download, from quarantine or approved-raw.
- `records.py` copies them into the vetting record as `subject.digests`. The vetting-record schema gains that optional field, with the same rules.
- A mismatch is `MAP_CHANGED`, as for SHA-256 today. The log line names the algorithm.

### Release build

- After `copy_records`, the build checks each fetched file against `subject.digests` in its vetting record. A mismatch stops the build.
- When the setting names `sha384`, `seal` writes `BUNDLE-MANIFEST.sha384` first. It lists every file except itself and `BUNDLE-MANIFEST`, in `sha384sum` format.
- `seal` then writes `BUNDLE-MANIFEST`, which lists the `.sha384` file too. So the SHA-256 list still covers every byte.
- `seal` runs `sha384sum -c --strict --quiet` as well as `sha256sum -c`. The bundle's identity stays the SHA-256 of `BUNDLE-MANIFEST`.
- `write_media.py` runs `sha384sum --check` too when the list is in the bundle.

```mermaid
flowchart TD
  F["bundle files"] --> L384["BUNDLE-MANIFEST.sha384<br/>lists every file but the two lists"]
  F --> L256["BUNDLE-MANIFEST<br/>lists every file and the .sha384 list"]
  L384 --> L256
  L256 --> ID["manifest_sha256<br/>(the bundle's identity, unchanged)"]
```

### Import station

- Any top-level file named `BUNDLE-MANIFEST.<alg>` must use a known algorithm. It must be listed in `BUNDLE-MANIFEST`. Otherwise it's `BAD_MANIFEST`.
- Its file set must equal the SHA-256 list's, less the two lists. A file in one list only is `BAD_MANIFEST`.
- The station runs `sha384sum --check --strict --quiet`. A failure is `HASH_MISMATCH`, as for SHA-256 today.
- A bundle with no extra list is checked as today. The station doesn't yet require one (see the follow-ups).
- The import image's tag changes, because `import_bundle.py` is one of its inputs. The new digest is pinned in `all.yml`.

## Fingerprints and key IDs

The schemas accept `^[0-9A-F]{40}$|^[0-9A-F]{64}$` for every pinned fingerprint. That covers `gpg_fingerprint` and `metadata_gpg_fingerprint` in catalog entries, and `key_fingerprint` in records.

A v6 key ID is not the tail of the fingerprint. It's the head. So the code gets one rule:

| Key | Long key ID (16 hex) | Short key ID (8 hex, `rpm -K`) |
|---|---|---|
| v4, 40-hex fingerprint | the last 16 | the last 8 |
| v6, 64-hex fingerprint | the first 16 | hex 9 to 16 |

These places change:

- `acquire_rpm.py`: `FPR_RE`, `parse_key_listing`, `check_kv_output` and `check_metadata_signature`.
- `acquire_raw.py`: `FPR_RE`.
- `lab/playbooks/files/trace_chain.py`: `key_ids` and the pin regex. Also `pilot_repos.py` and `make_vet_evidence_test_drop.py`.
- Vetting's `tools.py` parsers are length-agnostic already. Tests prove that with a 64-hex value.

## The PQC probe

This answers one question. Can the acquire and vetting images check a Red Hat RPM's v6 (PQC) signature?

It runs on the PXE VM, inside `acquire-tools` and `vet-tools`, with `--network none`. The VM downloads the inputs first:

- A Red Hat RPM built after October 2025, from the public UBI 10 repos.
- Red Hat's release keys, from the public `ubi10` image's `/etc/pki/rpm-gpg/`.

It records:

1. `rpm --version`, `gpg --version`, and whether `sq` is in the image.
2. `rpmkeys --import` of each key, then `rpmkeys -Kv` with the RSA key only, the PQC key only, and both.
3. `gpg --show-keys --with-colons` on each key file. That's how the jobs read a pinned fingerprint.

**"Can"** means `rpmkeys` verifies the PQC signature **and** a tool in the image reports the key's primary fingerprint. Both are needed. A pin we can't read can't be checked.

**If it can't** (likely, since gpg 2.4 may not read v6 keys): we open a new issue with the outputs as evidence. That issue is this story's acceptance for PQC.

**If it can:** the next story pins the PQC key in the same catalog entry as the RSA key, through a new optional list `gpg_also_fingerprints`. That needs a Red Hat entry and a rule (Joe decides; see below). The probe's notes say which tool reads the fingerprint.

**A risk the probe also checks.** If Red Hat ships both keys in one file, `parse_key_listing` sees two `pub` lines and refuses. Or gpg may skip the v6 key with a warning. The probe records which.

## Rollout order

```mermaid
flowchart LR
  C1["1. catalog MR on dmz:<br/>schemas + digests.yaml (empty)"] --> C2["2. vet import MR<br/>of that catalog commit"]
  C2 --> S1["3. seed MRs: intake,<br/>vetting, release, acquire"]
  S1 --> IM["4. rebuild the import image,<br/>pin it, redeploy"]
  IM --> ON["5. catalog MR:<br/>extra_digests: [sha384]"]
  ON --> ON2["6. vet import MR"] --> P["7. positive and<br/>negative runs"]
```

- **Checkers go in before writers start.** Old vetting code ignores `digests` without a word, because intake and vetting don't schema-validate acquisition records. So the setting turns on last.
- **The schema goes in before acquire writes `digests`.** Acquire validates each record against the catalog's schema, so an old schema would refuse the new field (`RECORD_INVALID`).

## What it doesn't touch (named follow-ups)

Each is a short story, to open as an issue when the slice is merged.

1. **OCI, OpenShift and catalog records.** No extra digests. OCI digests stay SHA-256 by rule.
2. **A drop-level `SHA384SUMS`.** The records carry the digests, so intake can already check every byte. A second list is redundant for now.
3. **Vendor checksums in SHA-384 or SHA-512.** `checksum_for` reads 64 hex only. Catalog `verification.sha256` pins stay SHA-256.
4. **Repos whose `primary.xml` uses SHA-512.** Acquire refuses them (`CHECKSUM_TYPE_UNSUPPORTED`), and `check_rpm` is SHA-256 only.
5. **The import station requiring an extra list.** A target whose customers require CNSA 2.0 should refuse a bundle with no `.sha384` list. That's one station setting.
6. **Pinning and carrying a second (PQC) key**, if the probe says the tools can. That includes the bundle and the targets' `dnf` key files.
7. **The 16-hex cuts in image file names.** They're names, not checks, so they stay.

## Risks

- **Hashing time.** A whole-repo drop is read once more at the DMZ. Acquire reads each file again even when the list is empty. Intake hashes once, with both algorithms together. SHA-384 costs about as much as SHA-256, or a little more on CPUs with SHA-256 instructions.
- **The import image rebuild.** It's a new tag and a new pin. The station's checks playbook proves it before the positive run.
- **Quiet windows and the 02:00 rule.** No changes or check runs on vet-git01 or vet-store01 at :47-:58, :17-:30 or 01:40-02:35 UTC. Never run `intake_drop_checks.yml` or the acquire checks across 02:00 UTC.
- **Two checkers disagreeing.** All four seeds share one helper, and a test keeps the copies the same.

## How we prove it

- **Unit tests** in each job image, on the PXE VM, through the story's `run-tests.sh`.
- **Positive run.** With SHA-384 on: a raw file and an RPM go from acquire through intake, vetting and promotion into a bundle. The bundle carries `BUNDLE-MANIFEST.sha384`, and the import station loads it.
- **Negative run 1.** A test drop has a record whose SHA-384 is wrong by one hex digit. Intake refuses it with `DIGEST_MISMATCH`.
- **Negative run 2.** A copy of the bundle has one file changed and `BUNDLE-MANIFEST` rewritten to match. Only the `.sha384` list catches it. The import station refuses it with `HASH_MISMATCH`.
- **Old records.** Every acquisition record in quarantine still validates against the new schema. A read-only script checks them all.
- **The probe's notes**, and either a new issue or a pin plan.

## Pages to update

- Design: `06-transfer-and-import.md` (the extra list; line 229 becomes "built"), `08-signing-and-keys.md` (v6 fingerprints; PQC moves from "Later, not planned" to the probe's result), `03-content-pipelines.md` (the record field).
- As-built: `02-dmz-acquire.md`, `03-crossing-1-and-intake.md`, `04-vetting-recheck.md`, `08-bundle-build.md`, `06-target-a-store.md`.
- Reference: `docs/06-reference/codes.md` (`DIGEST_MISMATCH`, `DIGEST_UNSUPPORTED`).
- Catalog: `catalog/README.md` and `catalog/CHANGING.md` (the setting).
- Plan: P2-F9 in `Phase 2 Trust.md`, the Kanban card and the implementation notes.

## Joe's decisions

1. **If the probe says "can": must every pinned key sign?** Requiring every key stops anyone stripping the PQC signature. But Red Hat's older packages in the same repo have no PQC signature, so that rule would refuse them. The suggestion: the RSA signature stays required, and the PQC one is checked when present. A per-entry switch can require it later.
2. **Follow-ups 3 to 5.** Should vendor SHA-384 checksums, SHA-512 repos or the station's "require" setting join this story? The suggestion: keep them as follow-ups, so this slice stays small.
