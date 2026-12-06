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
  P2["Phase 2<br/>Promotion key and bundle key in an HSM<br/>cosign through PKCS#11<br/>public keys as trust anchors"]
  P2b["When the customer has a PKI<br/>reissue the keys as certificates<br/>root in the customer's PKI"]
  P4["Later, not planned<br/>private timestamp authority<br/>quantum-resistant algorithms"]
  P1 --> P2 --> P2b --> P4
  classDef planned stroke-dasharray: 5 5
  class P2,P2b,P4 planned
```

### Phase 2: keys in an HSM

- Generate the two key pairs in the HSM. The private key never leaves it.
- Pipelines ask the HSM to sign through PKCS#11. They never see the key.
- Pipelines authenticate with short-lived identities, such as GitLab CI OIDC or JWT tokens. The promotion key's policy allows use only from the protected promotion job.
- Trust anchors are the raw public keys, delivered on the separate channel.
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

These items are not planned. They are here so a later team knows the options.

- **Timestamps.** A signature is hard to validate after its certificate expires. A private RFC 3161 timestamp authority, or a private transparency log, fixes that. It matters little while keys live long. It matters once certificates are short-lived.
- **Quantum-resistant signing.** Published guidance calls for hash-based or lattice-based algorithms for software and firmware signing, such as LMS, XMSS and ML-DSA. cosign did not support them when the first design was written. Check the current release before you decide. The design lets you change algorithms by issuing new certificates, with no redesign.

## Algorithms

Use the suite the customer's rules require for signatures verified in the target. A common choice is ECDSA P-384 with SHA-384, or RSA at 3072 bits or more. Confirm the choice with the security manager (ISSM). The lab's hash lists use SHA-256.

Vendor signatures are what they are. Red Hat signs with RSA-4096 GPG keys, Microsoft uses RSA chains and other vendors use their own keys. You verify these. You do not choose them.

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
| Timestamp authority and new signature algorithms | Not planned. |

The Phase 1 walk follows one installed file and one booted image back to the vendor. Every pass is a hash match on an unsigned chain. So the walk shows that records agree, not who wrote them. Phase 2 signing closes that gap.
