# 08. Signing and keys

This page says which keys the design uses, what each signature claims and who may use it. It also sets the path from today's hash lists to signed, hardware-backed keys. Read it if you design key custody, run key ceremonies or build signing steps. It follows [06 transfer and import](06-transfer-and-import.md), which says how the target checks signatures.

**Most of this page is Phase 2 work that the lab has not built.** Today every record is plain JSON and every crossing carries a hash list. The lab proves that hashes match, not who wrote the files. The end of this page says what exists.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F2](../07-roadmap/02-phase-1-one-shot.md#os-f2-fetch-it-automatically), [OS-F3](../07-roadmap/02-phase-1-one-shot.md#os-f3-send-it-through-one-door), [OS-F4](../07-roadmap/02-phase-1-one-shot.md#os-f4-check-it-again-inside), [OS-F6](../07-roadmap/02-phase-1-one-shot.md#os-f6-pack-a-bundle-per-target) and [OS-F7](../07-roadmap/02-phase-1-one-shot.md#os-f7-import-and-serve) build the hash lists and vendor checks. Keys and signing wait for Phase 2.

## Why hash lists come first

Phase 1 starts with hash lists, not signatures, to prove the pipeline and bundle format first. Phase 2 then adds keys to a working system, not to a design.

## The keys

The whole design rests on two keys that the program owns. Both live in a hardware security module (HSM) in the vetting enclave and are never exported. Each key makes a different claim.

| Key | Held in | What its signature claims | Used by |
|---|---|---|---|
| Promotion key | HSM, vetting enclave | This file passed vetting. | The promotion job only |
| Bundle key | HSM, vetting enclave | This bundle was built for target X from vetted files. | The bundle builder only |
| Vendor keys | Fingerprints pinned in the [catalog](../06-reference/glossary.md#catalog) | The vendor published this. | Checked in the DMZ, then again in vetting |

**Why two keys.** If the bundle builder is compromised, it still cannot mark a file as vetted. It can only package files that already carry the promotion signature. The import station checks both.

**What the HSM protects.** It keeps a key from being copied, not from being used. So only two jobs may ask it to sign, and each signs only after its approval step.

- The promotion job signs after a person approves. See [05](05-approval-and-findings.md).
- The bundle builder signs after the bundle is built and checked.
- Neither runs the analysis tools, and every signing request is logged.
- A compromised analysis worker has no route to either.

```mermaid
flowchart LR
  subgraph DMZ["DMZ: holds no keys"]
    V["Vendor keys<br/>pinned in the catalog"]
  end
  subgraph VET["Vetting enclave"]
    AN["Analysis workers<br/>no route to the HSM"]
    PJ["Promotion job<br/>after a person approves"]
    BB["Bundle builder"]
    HSM[("HSM<br/>promotion key, bundle key")]
  end
  subgraph TGT["Each target"]
    IS["Import station<br/>trust anchors: the two public keys"]
  end
  V -->|"checked, then checked again"| AN
  AN --> PJ
  PJ -->|"sign: this passed vetting"| HSM
  BB -->|"sign: this bundle is for target X"| HSM
  BB ==>|"signed bundle, on media"| IS
  classDef planned stroke-dasharray: 5 5
  class HSM planned
```

*The dashed box is planned for Phase 2. Today the pins and hash checks work and nothing is signed.*

### Keys that later features add

The first design gave each role its own key on each side of the gap. The current design needs fewer. The reason for separate keys holds: a compromised pipeline key must not forge an approval. Add a key only when a feature needs a new claim.

| Key | Needed when | Signs |
|---|---|---|
| Build key | The program builds its own software (Phase 3) | Build provenance, such as SLSA, and internal RPMs |
| Receipt key | A program wants signed receipts at the target | Receipt attestations, held on the target side |
| Target authority keys | The target runs its own re-vetting (the hub in [06](06-transfer-and-import.md)) | The target authority's own evidence, approval and spoke media |

The vetting-side keys the first design listed were attest, approve, build and release. In the current design the promotion key covers attest and approve. The bundle key covers release and transfer. A release index is signed with the bundle key.

### Signing tool

cosign signs container images and files with keys on a PKCS#11 token, which an HSM provides. That needs a cosign build with the `pkcs11key` tag. Key generation and rotation use two-person control.

Attestations are in-toto statements in DSSE envelopes signed with cosign. They are planned for Phase 2.

## What is checked where

| Check | DMZ | Vetting | Target import |
|---|---|---|---|
| Vendor signature or hash | Yes | Yes, again | Covered by the promotion signature |
| Promotion signature | None | Applied | Checked |
| Bundle signature | None | Applied | Checked |
| Every file hash | Recorded | Checked | Checked |
| Bundle sequence | None | None | Checked |

Hosts in a target check one more thing at deploy time. OpenShift runs only images with a valid promotion signature. RPM hosts check vendor and internal keys instead. See [06](06-transfer-and-import.md#deploy-time-enforcement).

## Trust anchors

Each import station holds the two public keys. Configuration management installs them after they arrive on the separate channel that [06](06-transfer-and-import.md#trust-anchors-travel-on-their-own-channel) describes. This works without an enterprise PKI trusted across enclaves.

When such a PKI exists, reissue the keys as code-signing certificates under it. The checks do not change.

## Recall without revocation lists

Distributing revocation lists across an air gap is unreliable. So each bundle carries a signed recall list. It names the hashes of withdrawn files, such as a patch a vendor pulled. The import station blocks or removes those files from the store. Signed recall lists are planned for Phase 3. See [09 monitoring](09-monitoring.md).

## The path to hardware keys

```mermaid
flowchart LR
  P1["Phase 1: now<br/>Hash lists on every crossing<br/>vendor keys pinned"]
  S1["Built: P2-F9-S1<br/>SHA-384 beside SHA-256<br/>64-hex OpenPGP v6 fingerprints"]
  P2["Phase 2<br/>Promotion key and bundle key in an HSM<br/>ECDSA P-384 and ML-DSA-87 side by side<br/>verify policy: either, both or PQC only<br/>public keys as trust anchors"]
  P2b["When the customer has a PKI<br/>reissue the keys as certificates<br/>root in the customer's PKI"]
  P3["Phase 3<br/>recall lists and L3 provenance<br/>carry both signatures<br/>drill: PQC only"]
  P4["Later, not planned<br/>private timestamp authority<br/>composite signatures"]
  P1 --> S1 --> P2 --> P3 --> P4
  P2 --> P2b
  classDef planned stroke-dasharray: 5 5
  classDef doing stroke-width:3px
  class P2,P2b,P3,P4 planned
  class S1 doing
```

### Phase 2: keys in an HSM

- Generate the two key pairs in the HSM. The private key never leaves it.
- Pipelines ask the HSM to sign through PKCS#11. They never see the key.
- Pipelines authenticate with short-lived identities, such as GitLab CI OIDC or JWT tokens. The promotion key's policy allows use only from the protected promotion job.
- Each key has two pairs: a classical ECDSA P-384 pair and a post-quantum ML-DSA-87 pair. See [Algorithms](#algorithms).
- Trust anchors are the raw public keys, delivered on the separate channel. The ML-DSA-87 keys go in the first delivery, before any bundle needs them.
- Use network HSMs at FIPS 140-3 Level 3 where your rules call for it.

**Option for a program without an HSM yet.** Hold the key pairs in [Vault](../06-reference/glossary.md#vault) or its open-source fork, OpenBao, in the transit engine. The private key never leaves transit, and cosign uses it through a `hashivault://` reference. Do not use plain key files in CI variables. Moving to an HSM later is then a backend swap, not a pipeline rewrite. Every signing operation is in the audit log.

### An internal PKI

The first design set out an internal PKI as a middle step. It is an option if the customer has no PKI.

- An offline root CA on a ceremony machine that is never networked.
- One intermediate CA for each boundary.
- Signing keys get certificates from their intermediate. cosign checks certificate chains (`--certificate-chain`, `--ca-roots`).
- The benefit: the target trusts the root, delivered once. Rotating a signing key then needs no new out-of-band key delivery, because the new certificate chains to the trusted root.
- Where the customer's PKI office issues code-signing certificates, use those instead of a new root.

With an HSM, the root key sits in an offline HSM. Intermediates and signing keys sit in network HSMs. Pipelines do not change, because they already call the signing service.

### Longevity and new algorithms

Post-quantum signing is now planned. Timestamps are still not planned.

- **Timestamps.** A signature is hard to validate after its certificate expires. A private RFC 3161 timestamp authority, or a private transparency log, fixes that. It matters little while keys live long. It matters once certificates are short-lived. Not planned.
- **Post-quantum signing.** This is Phase 2 posture, as feature [P2-F9](../07-roadmap/03-phase-2-and-3.md#p2-f9-ready-for-post-quantum-signing). Each signed record and bundle carries two independent signatures: ECDSA P-384 and ML-DSA-87. A verify policy setting says whether either, both or only the [PQC](../06-reference/glossary.md#acronyms) one must pass. Two separate signatures work with today's tools. A composite signature, which binds both into one, can follow once standards settle.
- **One signing wrapper.** All signing goes through one small wrapper, so an algorithm changes in one place. cosign's PQC support is partial. ML-DSA on `BUNDLE-MANIFEST` may use OpenSSL 3.5 directly. DSSE envelopes don't restrict the algorithm.
- **Stateful hash-based keys.** LMS and XMSS keep state in hardware, and reusing a one-time key breaks them. They suit firmware with few, planned signatures. The pipeline signs often, so they are not planned here.

[Page 15](15-pqc-readiness-example.md) maps this posture against CNSA 2.0, and the [crypto inventory](../06-reference/crypto-inventory.md) lists every algorithm in use today.

## Algorithms

Use the suite the customer's rules require for signatures verified in the target. Confirm the choice with the security manager (ISSM).

- **Signatures.** From Phase 2, the default is ECDSA P-384 with ML-DSA-87 beside it. The ECDSA one serves targets that can't check PQC yet, such as RHEL 8. RSA at 3072 bits or more can take ECDSA's place.
- **Hashes.** The lab's hash lists use SHA-256. P2-F9-S1 built SHA-384 lists beside them, behind a catalog setting that is off by default. Every check verifies every digest present, and a name it does not know fails closed. Vendor image digests stay SHA-256. Records for RPMs, raw files and evidence carry the extra digests beside SHA-256.
- **Who these defaults suit.** They meet CNSA 2.0, for customers who require it. Teams that follow NIST only may pick ML-DSA-65 or ML-DSA-44, which are smaller.
- **Size.** An ML-DSA-87 signature is 4,627 bytes, and its public key is 2,592 bytes. An ECDSA P-384 signature is about 100 bytes. For a bundle, the difference is small.

Vendor signatures are what they are. Red Hat signs with RSA-4096 GPG keys, Microsoft uses RSA chains and other vendors use their own keys. You verify these. You do not choose them. Red Hat has shown PQC-signed RPMs as a technology preview in RHEL 10.1. They use [OpenPGP v6](../06-reference/glossary.md#openpgp-v6) keys, whose fingerprints are 64 hex digits.

- **v6 fingerprints.** P2-F9-S1 lets every schema and check take a 64-hex fingerprint as well as a 40-hex (v4) one. The long key ID is the last 16 hex digits of a v4 fingerprint, but the first 16 of a v6 one. The short ID is the last 8 of the long ID. So pinning a v6 key no longer fails the catalog schema.
- **PQC signatures.** The P2-F9-S1 probe ran on 2026-12-08, in the acquire and vetting job images. `rpmkeys -Kv` verified a Red Hat v6 ML-DSA-87+Ed448 signature, and the RSA one, in both. No tool in the images prints the v6 key's fingerprint. `gpg` fails on the vendor's key file, which holds three keys. So the images can check the signature but can't read a v6 pin. Issue [#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254) lists the fixes. Pinning the key waits on one of them.

## Key ceremonies and records

| Event | Record |
|---|---|
| Key generation | Who, when, where, algorithm, fingerprint and witnesses |
| Trust anchor delivery | Separate-channel media serial, fingerprints, two-person check and signatures of both approvers |
| Rotation | Old and new fingerprints, the overlap window, and when the old key leaves the trust stores |
| Compromise | Remove the key from the trust stores. List everything it signed from the HSM audit log. Re-attest or recall. |

Default rotation: signing keys yearly. Intermediates follow the PKI policy.

## What the lab built

The lab built the pins and the hash checks, and no signing.

| Part | Status |
|---|---|
| Vendor keys pinned in the catalog, checked in the DMZ and again in vetting | Built. See [the control plane](../03-as-built/01-control-plane.md) and [DMZ acquire](../03-as-built/02-dmz-acquire.md). |
| A hash list on every crossing | Built. `BUNDLE-MANIFEST` is a plain `sha256sum` list. See [the bundle build](../03-as-built/08-bundle-build.md). |
| Signing of records, verdicts and bundles | Not built in Phase 1. They are plain JSON or a hash list. See [lab versus production](../03-as-built/11-lab-vs-production.md). |
| The approval record names who clicked | Built as a plain record. The promotion job is the place where signing goes. See [promotion](../03-as-built/07-promote.md). |
| The custody log | Built, chained but not signed. See [the lab and its operation](../03-as-built/05-lab-and-operations.md). |
| The key set | Changed. The current design uses two keys in an HSM, one for promotion and one for the bundle. The first design had keys for each role and each side, in a software vault. |
| The two keys in an HSM, signed attestations, and import checks of signature and bundle number | Planned for Phase 2. This ends at Gate 2, when only signed bundles import. |
| Trust-anchor delivery | Planned for Phase 2. |
| Reissue under the customer's PKI | Planned, when the customer has one. |
| Signed recall lists | Planned for Phase 3. |
| Stronger hashes and 64-hex OpenPGP v6 fingerprints in records (P2-F9-S1) | Built early, before Phase 2 (issue [#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)). The probe found the job images verify a PQC vendor signature but can't print its key's fingerprint ([#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254)). |
| ML-DSA-87 beside ECDSA P-384, with a verify policy setting (P2-F9-S2) | Planned for Phase 2. Gate 2 checks it. |
| One signing wrapper (P2-F9-S3) | Planned for Phase 2. |
| PQC readiness in the review view, and a CBOM (P2-F9-S4) | Planned for Phase 3. |
| Dual-signed recall lists and L3 provenance, and a "PQC only" drill (P2-F9-S5) | Planned for Phase 3. Gate 3 checks it. |
| Timestamp authority | Not planned. |

The Phase 1 walk follows one installed file and one booted image back to the vendor. Every pass is a hash match on an unsigned chain. So the walk shows that records agree, not who wrote them. Phase 2 signing closes that gap.
