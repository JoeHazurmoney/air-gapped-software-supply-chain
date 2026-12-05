> **Moved.** The current page is [Signing and keys](../../../02-design/08-signing-and-keys.md).

# 09 — Signing and Key Management

> **Status (December 2026):** Planned for Phase 2 or 3, with a changed key set and signing waiting for Phase 2. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#09-signing-and-key-management).

## 9.1 Keys by boundary and role

Separate keys per role means a compromised pipeline key can't forge an SecurityOfficer approval, and a compromised low-side key can't forge AuthorizingBody-2 approval.

| Key | Low side (AuthorizingBody-1) | High side (AuthorizingBody-2) | Signs | Held by / used by |
|-----|-----------------|------------------|-------|-------------------|
| **Attest** | `AuthorizingBody1-attest` | `AuthorizingBody2-attest` | Scan results, SBOMs, policy decisions | Vetting pipeline (via KMS; never sees the private key) |
| **Approve** | `AuthorizingBody1-approve` | `AuthorizingBody2-approve` | Promotion + approval attestations, VEX | Promotion job, usable **only** after the protected-environment approval |
| **Build** | `AuthorizingBody1-build` | (if building high side) | SLSA provenance, internal RPMs (GPG) | Hermetic build runners |
| **Release / Transfer** | `AuthorizingBody1-release` | `AuthorizingBody2-release` | Release index, transfer manifest | CM media build station |
| **Receipt** | — | `AuthorizingBody2-receipt` | Receipt attestations | Receipt station |

**Verification at the high side:** H1 verifies `AuthorizingBody1-release`. H2 verifies `AuthorizingBody1-attest`, `AuthorizingBody1-approve`, and `AuthorizingBody1-build`. Mission environments verify `AuthorizingBody2-approve` (deploy-time) and `AuthorizingBody2-release` (spoke media).

## 9.2 Phased path

```mermaid
flowchart LR
    P1["Phase 1 - now<br/>Software keys in Vault/OpenBAuthorizingBody Transit<br/>cosign hashivault:// refs<br/>raw public keys as trust anchors"]
    P2["Phase 2<br/>Internal PKI<br/>offline root CA, per-boundary intermediates,<br/>short-lived signing certs"]
    P3["Phase 3<br/>HSM-backed<br/>root offline in HSM, intermediates + signing keys in HSM,<br/>Vault managed keys / PKCS#11"]
    P4["Phase 4 - optional<br/>Private timestamp authority,<br/>CNSA 2.0 algorithms when tooling supports them"]
    P1 --> P2 --> P3 --> P4
```

### Phase 1 — start here

- Generate key pairs (ECDSA P-384) in **Vault or OpenBAuthorizingBody Transit** (OpenBAuthorizingBody is the open-source fork of Vault). The private key never leaves Transit. cosign uses it via `hashivault://<key>`.
- Pipelines authenticate to Vault with short-lived identities (GitLab CI OIDC / JWT). The `approve` key policy allows use only from the protected promotion job.
- Trust anchors = the raw public keys, delivered through the separate channel.
- **Why not plain key files in CI variables:** the move to HSM later becomes a backend swap in Vault instead of a pipeline rewrite, and audit logs of every signing operation come for free.

### Phase 2 — internal PKI

- **Offline root CA** (a ceremony machine, not networked). Per-boundary **intermediate CAs** (AuthorizingBody-1 intermediate, AuthorizingBody-2 intermediate).
- Signing keys get certificates from their intermediate. cosign supports cert + chain verification (`--certificate-chain`, `--ca-roots`).
- **Benefit:** the high side trusts the **root** (delivered once). Rotating a signing key no longer needs a new out-of-band key delivery, because the new cert chains to the trusted root.
- **Option:** use CustomerOrg or NSS PKI-issued code-signing certificates where your PKI office supports it, instead of standing up your own root.

### Phase 3 — HSM

- Root CA key in an offline HSM. Intermediates and signing keys in network HSMs (FIPS 140-3 Level 3).
- Vault Enterprise managed keys (PKCS#11) or direct PKCS#11 from cosign. Pipelines don't change, because they already call Vault.

### Phase 4 — longevity and post-quantum

- **Timestamping:** without a timestamp, a signature becomes hard to validate after its cert expires. A private RFC 3161 timestamp authority (or a private Rekor transparency log) fixes that. It's low priority while keys are long-lived (Phase 1); it's needed once certs are short-lived (Phase 2+).
- **CNSA 2.0:** NSA's CNSA 2.0 calls for quantum-resistant algorithms for software and firmware signing (LMS/XMSS, ML-DSA), with a transition this decade. cosign doesn't support these yet. Track it. The phased design lets you change algorithms by issuing new certs, without redesigning anything.

## 9.3 Algorithms

For signatures verified on NSS (the highersensitivity side), use CNSA 1.0 algorithms: **ECDSA P-384 with SHA-384**, or RSA-3072+. Confirm with your ISSM. Vendor signatures (Red Hat RSA-4096 GPG, Microsoft RSA chains, Iron Bank keys) are what they are; you verify them, you don't choose them.

## 9.4 Key ceremonies and records

| Event | Record |
|-------|--------|
| Key generation | Who, when, where, algorithm, fingerprint, witnesses |
| Trust anchor delivery to high side | Separate-channel media serial, fingerprints, two-person check, signatures of both SecurityOfficers |
| Rotation | Old/new fingerprints, overlap window, and when the old key is removed from trust stores |
| Compromise | Revocation procedure: remove from trust stores, list everything signed by that key (Vault audit log), re-attest or recall |

Rotation default: signing keys yearly (Phase 1); intermediates per PKI policy (Phase 2+).
