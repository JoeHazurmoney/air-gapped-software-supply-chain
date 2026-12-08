# 15. An example post-quantum readiness mapping

This page is an example of how the design gets ready for post-quantum cryptography ([PQC](../06-reference/glossary.md#acronyms)). A large enough quantum computer could forge the RSA and elliptic-curve signatures that protect software today. The page lines the design up against [CNSA 2.0](../06-reference/glossary.md#acronyms) and the NIST PQC standards. CNSA 2.0 is the strictest common suite that customers ask for.

It is for security reviewers, and for customers who require CNSA 2.0. A team that needs only the NIST standards can use the same rows. It can pick lower parameter sets, such as ML-DSA-65.

This page is not an assessment. It says where the design provides a mechanism and what record it leaves. It does not say that any system meets CNSA 2.0. A team must confirm each row against its own rules.

The standards and dates were checked on 2026-12-07. Some tool facts come from late-2026 secondary sources. The page marks those as "reported", with the source and date, so you can check them first.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** Context. No story builds this page. Some stories carry crypto-agility criteria, such as [OS-F1](../07-roadmap/02-phase-1-one-shot.md#os-f1-write-down-what-we-run) and [OS-F7](../07-roadmap/02-phase-1-one-shot.md#os-f7-import-and-serve). Phase 2 feature P2-F9 builds the rest.

## The goal, and why signing comes first

Joe set the goal on 2026-12-07. The supply chain must never be the bottleneck when customers move to PQC. It should be ready to switch as soon as the tools allow.

Signatures matter more than encryption here. Most content is public software, so the job is integrity, not secrecy. A [harvest now, decrypt later](../06-reference/glossary.md#harvest-now-decrypt-later) attack steals secrets for later, and this chain carries few. A forged signature, though, would let fake updates through. So signing leads the plan, and encryption follows the operating system defaults.

## How the phases build up the posture

```mermaid
flowchart LR
  P1["Phase 1: done<br/>SHA-256 hash lists<br/>vendor keys pinned<br/>no signing of our own"]
  S1["P2-F9-S1: built<br/>64-hex v6 fingerprints<br/>SHA-384 beside SHA-256<br/>Red Hat PQC RPMs probed"]
  P2["Phase 2: Trust<br/>S2 two signatures:<br/>ECDSA P-384 and ML-DSA-87<br/>S3 one signing wrapper<br/>PQC keys in the first<br/>trust-anchor delivery"]
  G2{"Gate 2 adds<br/>a valid ML-DSA-87 signature,<br/>and 'both' refuses<br/>a bundle without it"}
  P3["Phase 3: Automate<br/>S4 readiness view and CBOM<br/>S5 recall lists and<br/>L3 provenance, dual-signed"]
  G3{"Gate 3 adds<br/>the 'PQC only' drill"}
  END["Classical keys retire<br/>by a setting change"]
  P1 --> S1 --> P2 --> G2 --> P3 --> G3 --> END
  classDef built fill:#e6f4ea,stroke:#1e8e3e
  classDef planned fill:#fef7e0,stroke:#b06000,stroke-dasharray: 5 5
  class P1,S1 built
  class P2,G2,P3,G3,END planned
```

*The solid green boxes are built. Dashed yellow boxes are planned for Phases 2 and 3.*

P2-F9 is the Phase 2 feature "Ready for post-quantum signing". [Phases 2 and 3](../07-roadmap/03-phase-2-and-3.md#p2-f9-ready-for-post-quantum-signing) lists its five stories.

## The dates that matter

| When | What happens | Source | What it means here |
|---|---|---|---|
| 2025 | Software and firmware signing: support and prefer CNSA 2.0 algorithms | CNSA 2.0 | This is the chain's own category. The design reaches "prefer" when P2-F9-S2 adds ML-DSA-87 signatures. |
| 1 Jan 2027 | New acquisitions should meet CNSA 2.0 | The CNSA 2.0 questions and answers | A customer who buys this design from 2027 may ask for it. |
| 2030 | Software and firmware signing: use CNSA 2.0 algorithms only | CNSA 2.0 | Classical-only signatures must stop. The Gate 3 drill proves the "PQC only" setting works well before then. |
| After 2030 | RSA and elliptic-curve algorithms at 112-bit strength are deprecated | NIST IR 8547 | ECDSA P-384 has more than 112-bit strength, so this date does not touch it. The 2035 date does. |
| 2033 | Web servers, cloud services and operating systems: CNSA 2.0 only | CNSA 2.0 | Covers the TLS on the chain's stores and GitLabs, and the target operating systems the chain delivers. |
| After 2035 | RSA and elliptic-curve algorithms are disallowed | NIST IR 8547 | No classical signature is accepted. Classical keys must be gone. |
| 2035 | The whole move is complete | CNSA 2.0 | Every part of the chain uses CNSA 2.0 algorithms only. |

The IR 8547 dates come from its November 2024 draft. The final report came out on 2026-10-27. Summaries say the dates held, so confirm them in the [final text](https://csrc.nist.gov/pubs/ir/8547/final). Whether hybrid schemes count after 2035 is not clear.

## How to read the table

The Status column has exactly one of four values, as on page [10](10-control-mapping-example.md). The status rests on the main mechanism in the row. A gap sentence names any shortfall.

- **Evidence exists today.** The lab or the docs already produce the evidence the row names.
- **Phase 2.** The main mechanism arrives with P2-F9's first three stories, the HSM or signed bundles.
- **Phase 3.** The main mechanism arrives with the readiness view, the dual-signed recall lists or the Gate 3 drill.
- **Not planned.** No phase builds it. The design still describes it, and a team on real hardware would add it.

## The mapping

| Requirement | Source | How the design meets it | Evidence produced | Status |
|---|---|---|---|---|
| **Know what cryptography you use** | NIST IR 8547. Reported: an advisory of 2 December 2026 names an inventory as the first of six actions (secondary source, pqchandbook.com). | The [crypto inventory](../06-reference/crypto-inventory.md) lists each hash, key, signature check and TLS setting. It gives the file and line, and the PQC action for each. | The inventory page, kept current by OS-F8-S7 in the one-shot backlog | Evidence exists today |
| **A cryptographic bill of materials for delivered content** | CycloneDX 1.6 and later define a [CBOM](../06-reference/glossary.md#acronyms) | Vetting writes a CBOM beside each SBOM. It lists the algorithms and libraries inside each delivered item (P2-F9-S4). | One CBOM for each vetted item | Phase 3 |
| **Sign software with ML-DSA-87** | CNSA 2.0, FIPS 204 | CNSA 2.0 lists ML-DSA-87 for all digital signatures. It also allows LMS or XMSS for software and firmware, so they are an option, not a must. Each artifact gets two independent signatures, ECDSA P-384 and ML-DSA-87 (P2-F9-S2). That covers vetting records and `BUNDLE-MANIFEST`. A verify policy setting says "either", "both" or "PQC only". | Two signatures on each record and bundle. The Gate 2 test. | Phase 2 |
| **LMS or XMSS for firmware signing** | CNSA 2.0, NIST SP 800-208 | The program signs no firmware. Vendor firmware keeps its vendor's own signature. Pipeline signing uses ML-DSA-87, which keeps no state. Spike P2-F0-S3 records the choice. | The spike note | Not planned |
| **Hash with SHA-384 or SHA-512** | CNSA 2.0 | Records may carry SHA-384 or SHA-512 beside SHA-256. Every check verifies every digest present (P2-F9-S1). A setting turns on SHA-384 writers and a second bundle hash list. Vendor OCI digests stay SHA-256, and our own stronger hash sits beside them. | Records with a stronger digest, and the second bundle hash list | Phase 2 |
| **ML-KEM-1024 and TLS 1.3 where TLS can be chosen** | CNSA 2.0, FIPS 203 | TLS is lower priority, because the crossings carry signed files of public software. Hybrid ML-KEM comes free from defaults in RHEL 10.1, OpenSSH 10 and Go 1.24 or later for Caddy. Gap: those defaults use X25519MLKEM768, which is not CNSA 2.0. The two hard-coded P-384 lab TLS keys become a setting later. | None yet. No TLS version or cipher is set anywhere. | Not planned |
| **AES-256 where the chain encrypts** | CNSA 2.0 | The chain encrypts nothing at rest by itself. Transfer media are bought FIPS 140 hardware-encrypted drives, so check their cipher when you buy. TLS ciphers come from the defaults. The lab's disk is not encrypted. | The media purchase record | Not planned |
| **Trust anchors and a PQC root** | CNSA 2.0. Reported: the same advisory names PQC certificate authorities. | ML-DSA-87 public keys go out with the first [trust-anchor](../06-reference/glossary.md#trust-anchor) delivery, before any bundle uses them. Spike P2-F0-S3 sets root and intermediate lifetimes. No classical root outlives about 2030, or a PQC root stands beside it. | The trust-anchor delivery record, with both fingerprints | Phase 2 |
| **A hardware module with validated PQC** | FIPS 140-3, FIPS 204 | The production HSM must support ML-DSA, ideally in a FIPS-validated module. Reported: Thales Luna 7.9, Entrust nShield 13.8 and Utimaco ship ML-DSA. The lab's stand-in, SoftHSM2, has no confirmed PQC support. Spike P2-F0-S3 checks it. | HSM settings and key ceremony records | Phase 2 |
| **Switch algorithms by a setting** | NIST IR 8547 | Signing sits behind one small wrapper, so the tool can change (P2-F9-S3). The verify policy is a setting. Each record names its digest algorithm, and an unknown one fails closed (P2-F9-S1). | The wrapper's settings, and refusals for unknown algorithms | Phase 2 |
| **Verify vendor PQC signatures** | CNSA 2.0. Reported: the same advisory names vendor readiness. | Records accept 64-hex [OpenPGP v6](../06-reference/glossary.md#openpgp-v6) fingerprints (P2-F9-S1). A new vendor key is pinned beside the old one. The S1 probe found that the job images verify v6 ML-DSA-87+Ed448 signatures but can't print the key's fingerprint, and `gpg` fails on the vendor's 3-key file ([#254](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/254)). | The S1 test result, and vetting records that name the key | Phase 2 |
| **Deliver PQC-capable updates** | CNSA 2.0 dates for operating systems | The chain carries updates such as OpenSSL 3.5 like any other content, with a closure proof. Old targets such as RHEL 8 may never verify PQC signatures. The import station, which the program controls, verifies on their behalf. Gap: the readiness view of what was delivered is Phase 3 (P2-F9-S4). | Closure proofs and import records | Evidence exists today |
| **Use FIPS-validated modules** | FIPS 140-3 | A standard is not a validated module. Reported: OpenSSL's FIPS provider, certificate 5586, covers ML-KEM and ML-DSA (November 2026). Red Hat says PQC validation for RHEL is in progress. Spike P2-F0-S3 picks validated modules where they exist. | Module certificate numbers in the key ceremony record | Phase 2 |
| **Hybrid or pure PQC** | CNSA 2.0 | Two independent signatures, not one composite signature, because composite tools are too new. "PQC only" is the pure end state. Hybrid TLS key exchange comes from the defaults. Gap: check CNSA 2.0's current stance on hybrids during the move. | The verify policy setting | Phase 2 |
| **Dual-sign every signed record** | CNSA 2.0 | Signed recall lists and SLSA Build L3 provenance get the same two signatures (P2-F9-S5). | Two signatures on each recall list and provenance record | Phase 3 |
| **Retire classical keys by 2030 and 2035** | CNSA 2.0, NIST IR 8547 | The Gate 3 drill sets the policy to "PQC only", and an import still works. Retiring the classical key is then a setting change and a logged rotation. | The Gate 3 drill record | Phase 3 |

## What to know before you rely on this

- **Common defaults are not CNSA 2.0.** Tools often default to X25519MLKEM768 and ML-DSA-65. CNSA 2.0 needs ML-KEM-1024 and ML-DSA-87. Set them on purpose.
- **A standard is not a validated module.** FIPS 203, 204 and 205 were final on 13 August 2024. A FIPS 140-3 validated module that includes them can lag well behind the standard.
- **Stateful signatures are easy to get wrong.** An LMS or XMSS key holds many one-time keys. Using one twice breaks its security. HSM backups, clones and failover make reuse easy. NIST SP 800-208 requires the state to be kept in hardware. Use them only for firmware, with few planned signatures.
- **Signatures and keys get bigger.** An ML-DSA-87 public key is 2,592 bytes, and a signature is 4,627 bytes. An ECDSA P-384 signature is about 96 to 104 bytes. SLH-DSA signatures run from 7,856 to 49,856 bytes. An ML-KEM-1024 key and ciphertext are 1,568 bytes each. A bundle of gigabytes won't notice. Ten thousand signed records add about 46 MB.
- **Tools are still catching up.** Reported for late 2026: cosign signs with ML-DSA only through `sign-blob` and `verify-blob`. Its container policy has no PQC, and the public Sigstore services have none. So P2-F9-S3 may sign `BUNDLE-MANIFEST` with OpenSSL 3.5 directly. DSSE envelopes don't restrict the algorithm.
- **Vendors move at their own pace.** The chain verifies what vendors sign. It can't choose for them. Red Hat describes RPM signing with ML-DSA-87 and Ed448 as a technology preview in RHEL 10.1 ([Red Hat developer article, 2025-10-07](https://developers.redhat.com/articles/2025/10/07/signing-rpm-packages-using-quantum-resistant-cryptography)).
- **Old targets may never verify PQC.** RHEL 8 and similar hosts may keep classical checks only. The import station verifies the PQC signatures for them. The host still checks the vendor's classical signature with `gpgcheck=1`.
- **SHA-256 is not broken.** A quantum search leaves it about 128-bit strength. CNSA 2.0 still asks for SHA-384 or SHA-512, so the design adds a stronger hash beside it.
- **The standards are still moving.** New signature and key standards are still in draft. Composite signatures are not settled yet. The wrapper and the settings exist so a change stays small.
- **No one knows when.** No one can say when a quantum computer will break RSA or elliptic curves. Reported: Google set 2029 as its own migration target in March 2026, which is not a prediction. Plan by the published dates, not by a guess.

## What the lab built

**Built.** The [crypto inventory](../06-reference/crypto-inventory.md). SHA-256 is still the required hash. P2-F9-S1 ([#251](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/251)) lets records carry SHA-384 or SHA-512 beside it. Bundles can carry a SHA-384 list, behind a catalog setting that is off by default. The lab turns it on. Vendor keys are pinned by 40 or 64 hex fingerprints and checked twice. The lab signs nothing of its own. See [DMZ acquire](../03-as-built/02-dmz-acquire.md), [bundle build](../03-as-built/08-bundle-build.md) and [signing and keys](08-signing-and-keys.md#what-the-lab-built).

**Planned for Phase 2 or 3.** Dual signatures, the signing wrapper and PQC trust anchors (Phase 2). The readiness view, the CBOM, dual-signed recall lists and provenance, and the "PQC only" drill (Phase 3).

**Not planned.** ML-KEM-1024 for TLS, encryption at rest by the chain, and LMS signing. A customer who requires them would add them.
