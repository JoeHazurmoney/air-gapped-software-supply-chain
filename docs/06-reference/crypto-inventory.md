# Cryptography inventory

A list of every place the chain uses cryptography. For each, it shows the file, the algorithm, whether a setting can change it, and what post-quantum work it needs.

Why keep one? You cannot move to new algorithms if you don't know where the old ones are. A reported advisory of 2 December 2026 names an inventory as the first of six actions (secondary source, pqchandbook.com). [Page 15](../02-design/15-pqc-readiness-example.md) maps the whole posture.

This list was checked against the code on 2026-12-08. It must stay current. Story OS-F8-S7 in the [one-shot backlog](../07-roadmap/02-phase-1-one-shot.md) makes that part of the docs check. Any change that adds or swaps an algorithm updates this page in the same pull request.

```mermaid
flowchart LR
  subgraph CHECK["Checks vendor content"]
    H["SHA-256 hashes<br/>files, images, bundles"]
    G["OpenPGP signatures<br/>RPMs and files"]
    C["cosign and Sigstore<br/>signed files"]
  end
  subgraph OWN["Signs our own records"]
    S["Nothing yet<br/>ECDSA P-384 and ML-DSA-87 planned"]
  end
  subgraph LINK["Protects links"]
    T["TLS with EC P-384 keys<br/>lab CA"]
    K["SSH keys<br/>ed25519 and ECDSA"]
  end
  H --> P2["P2-F9-S1<br/>SHA-384 built"]
  G --> P2
  S --> P3["P2-F9-S2 and S3<br/>dual signatures"]
  T --> L["Later<br/>make it a setting"]
```

## How to read the table

- **Where** gives the file and line, so a reviewer can check it. Line numbers drift; search for the name if a line has moved.
- **Fixed or setting** says whether the algorithm is written into the code, or can change without a code edit.
- **PQC action** is what the [P2-F9 feature](../07-roadmap/03-phase-2-and-3.md#p2-f9-ready-for-post-quantum-signing) or later work does about it.

## Hashes

| What | Where | Algorithm | Fixed or setting | PQC action |
|---|---|---|---|---|
| File hash in an acquisition record | `catalog/schema/acquisition-record.schema.json:36` and `:212` | SHA-256, `sha256:` plus 64 hex digits | Fixed in the schema | Keep. Built (P2-F9-S1): an optional `digests` field at `:40` and `:202` holds SHA-384 and SHA-512 beside it. |
| Image and blob digest in a record | `catalog/schema/acquisition-record.schema.json:106` and `:212` | `sha256:` digest | Fixed in the schema | Keep. Vendor image digests stay SHA-256. Records for oci, ocp and catalog get no extra digests. |
| Pinned image in a catalog entry | `catalog/schema/catalog-entry.schema.json:131` | `@sha256:` digest | Fixed in the schema | Keep, as above. |
| Pinned file hash and cosign key hash | `catalog/schema/catalog-entry.schema.json:281` and `:283` | SHA-256 | Fixed in the schema | Not built. An entry can't pin a SHA-384 hash yet. That is follow-up 3. |
| Extra digest setting | `catalog/digests.yaml:3` | `sha384` and `sha512`, off when the list is empty | Setting | Built (P2-F9-S1). Add an algorithm to the list to turn it on. `validate_catalog.py` checks the file at MR time. |
| Shared digest helper | `catalog/tools/digests.py:11` | Known extras: SHA-384 (96 hex) and SHA-512 (128 hex) | Fixed in code | Built (P2-F9-S1). Four byte-identical copies sit in the lab seeds, and a test guards them. |
| Hashing during acquire | `lab/seed/dmz-acquire/bin/acquire_raw.py:115` and `:293`, `acquire_rpm.py:180` and `:547`, `acquire_oci.py:85`, `acquire_ocp.py:157`, `acquire_catalog.py:115` | `hashlib.sha256`, plus the extras for raw and rpm | Fixed in code | Built (P2-F9-S1). Raw and rpm records carry every digest the setting asks for. The other kinds stay SHA-256. |
| Drop hash list | `lab/seed/dmz-acquire/bin/drop.py:100` and `:462` | `SHA256SUMS` | Fixed in code | Not built. A `SHA384SUMS` list in the drop is follow-up 2. |
| Intake check of the drop | `lab/seed/intake/bin/verify.py:24` and `:193` | `SHA256SUMS`, plus the extra digests in records | Fixed in code | Built (P2-F9-S1). `full_check` reads each file once and checks the extras (DIGEST_MISMATCH). |
| Bundle hash list | `lab/seed/release/bin/bundle_manifest.py:54` and `:287` | `BUNDLE-MANIFEST`, SHA-256, plus `BUNDLE-MANIFEST.sha384` and `.sha512` | Setting for the extras | Built (P2-F9-S1). The extra lists are written first and listed in `BUNDLE-MANIFEST`, so they are signed too. |
| Media check | `lab/seed/release/bin/write_media.py:404` and `:411` | `sha256sum`, then `sha384sum` and `sha512sum` on each extra list | Fixed in code | Built (P2-F9-S1). It runs `-c --strict` on every list and fails with MEDIA_CHECK. |
| Import check of the bundle | `lab/import-station/import_bundle.py:68` and `:76` | SHA-256 lines and `sha256:` digests | Fixed in code | Keep. SHA-256 stays the bundle's identity. |
| Import check of extra lists | `lab/import-station/import_bundle.py:71` and `:323` | `EXTRA_SUMS`: `sha384sum` and `sha512sum` | Fixed in code | Built (P2-F9-S1). The station checks each list present and refuses unknown suffixes. It doesn't require one yet. That is follow-up 5. |
| Short names cut from a digest | `lab/import-station/import_bundle.py:366`; `closure_check.py:65` | First 16 hex digits of SHA-256 | Fixed in code | Names only, not a security check. Keep. |
| Archive blob paths | `lab/import-station/archive.py:26` and `:83` | `blobs/sha256/` (the OCI layout) | Fixed by the OCI layout | Keep. |
| Version bump checks | `catalog/tools/finish_bump.py:60` to `:67` | SHA-256 patterns | Fixed in code | Not changed by P2-F9-S1. Stronger vendor hashes are follow-up 3. |
| Git commit names | `lab/seed/dmz-acquire/bin/acquire_catalog.py:46`; `ledger.py:57` and `:59` | SHA-1, 40 hex digits | Fixed by Git | Not a blocker. The bundle hash lists protect the content. |
| Hash note in the design | [Page 06](../02-design/06-transfer-and-import.md#what-the-lab-built) | Says SHA-384 where rules require it | Design text | Built (P2-F9-S1). |

## Signatures and keys

| What | Where | Algorithm | Fixed or setting | PQC action |
|---|---|---|---|---|
| Vendor key fingerprint in a record | `catalog/schema/acquisition-record.schema.json:127` and `:197` | OpenPGP v4 (40 hex digits) or v6 (64 hex digits) | Fixed in the schema | Built (P2-F9-S1). Both lengths pass. |
| Vendor key ID in a record | `catalog/schema/acquisition-record.schema.json:128` | 8 to 16 hex digits | Fixed in the schema | Fits both. A v4 key ID is the tail of the fingerprint. A v6 key ID is hex 1 to 16, and its short ID is hex 9 to 16. |
| Verify method names | `catalog/schema/acquisition-record.schema.json:117` | gpg, cosign, vendor signature and others | Fixed list | Add a method name if a PQC check needs one. |
| GPG fingerprint in a catalog entry | `catalog/schema/catalog-entry.schema.json:271`, `:275` and `:125` | 40 or 64 hex digits | Fixed in the schema | Built (P2-F9-S1). Both lengths pass. |
| Fingerprint checks during acquire | `lab/seed/dmz-acquire/bin/acquire_raw.py:88` and `:198`; `acquire_rpm.py:132` and `:166` | 40 or 64 hex digits | Fixed in code | Built (P2-F9-S1). The key IDs come from the tail for v4 and the head for v6. |
| RPM and file signature checks | `lab/seed/dmz-acquire/bin/acquire_rpm.py:588` (`gpg --verify`) and `:607` (`rpmkeys -K`) | Whatever the vendor key uses | Follows the tool | The P2-F9-S1 probe (2026-12-08): `rpmkeys -Kv` in the job images verified a Red Hat ML-DSA-87+Ed448 signature. The images can't print a v6 fingerprint, so a v6 pin waits on [#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254). |
| Package checks at import | `lab/import-station/closure_check.py:247` | `gpgcheck=1` | Fixed in code | Follows the RPM on the station. Old targets rely on the station. |
| Sigstore signed files | `lab/seed/dmz-acquire/bin/acquire_raw.py:318` | cosign `verify-blob`, classical keys | Follows the vendor | Watch cosign PQC support. |
| cosign version in the job images | `lab/images/acquire-tools/Containerfile:44`; `lab/images/vet-tools/Containerfile:44` | cosign v3.1.4 | Build argument | Upgrade when ML-DSA support is needed. |
| Our own signatures on records and bundles | Not built | ECDSA P-384, then ML-DSA-87 beside it | Will be a setting | P2-F9-S2 and S3. See [page 08](../02-design/08-signing-and-keys.md#algorithms). |
| Git commits in the lab | All repositories | Unsigned | Not used | None for now. |

## Links between hosts

| What | Where | Algorithm | Fixed or setting | PQC action |
|---|---|---|---|---|
| Lab TLS server keys | `lab/playbooks/tasks/lab_tls_cert.yml:21`; `lab/playbooks/gitlab.yml:85` | EC P-384 | Fixed in code | Make it a setting later. Not on the critical path. |
| Lab TLS certificate life | `lab/playbooks/tasks/lab_tls_cert.yml:78` | 825 days | Fixed in code | None. Short lives make a switch easier. |
| Lab certificate authority | The vendored bootc-airgap lab site playbook (not in this repository) | Elliptic curve secp384r1 (P-384) | Fixed there | Plan a PQC root beside it when the production CA is chosen. |
| TLS versions and key exchange | Nowhere; each service uses its defaults | System defaults | Follows the OS | Mostly free from new defaults. Defaults use ML-KEM-768, not ML-KEM-1024. |
| SSH keys for lab access | `lab/hyperv/LabCommon.ps1:43`; `catalog/CHANGING.md:72` | ed25519 and ECDSA | Fixed in scripts | Newer OpenSSH adds a hybrid key exchange by default. Login keys stay classical for now. |

## Related pages

- [Page 08: signing and keys](../02-design/08-signing-and-keys.md) sets the algorithms.
- [Page 15: post-quantum readiness](../02-design/15-pqc-readiness-example.md) maps what customers ask for.
- [Glossary](glossary.md#acronyms) explains PQC, ML-DSA, ML-KEM and CNSA 2.0.
