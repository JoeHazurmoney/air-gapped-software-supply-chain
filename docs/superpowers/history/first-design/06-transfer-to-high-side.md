> **Moved.** The current page is [Transfer and import](../../../02-design/06-transfer-and-import.md).

# 06 — Transfer to the High Side

> **Status (December 2026):** Changed while building, with a 64 GB virtual disk moved by script, not hardware-encrypted drives. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#06-transfer-to-the-targets).

## 6.1 What moves, and when

| Run | Cadence | Contents |
|-----|---------|----------|
| **Content transfer** | Monthly (+ emergency) | Newly approved content since the last transfer: Satellite incremental export, oc-mirror archive (incremental), OCI layout of wrapped files/images + all evidence referrers, release index, release evidence report |
| **Feed run** | Weekly (rides with your existing AV + Tenable plugin run) | Grype DB, Trivy DB + Trivy Java DB, Trivy checks bundle, ClamAV signatures, second-engine AV defs, Tenable plugins, Palo Alto content updates (if you choose this cadence) |
| **CS release** | Quarterly per baseline | Release manifest + Ansible/scripts as git bundles + install docs. It references content **already transferred** by digest; it carries content only for anything missing. See [08](08-cs-release-engineering.md). |
| **Trust anchor delivery** | Once, then on key rotation | Public keys + fingerprints, through a **separate channel** (6.5) |

## 6.2 Transfer bundle layout

```text
XFER-2026-11-M01/
├── TRANSFER-MANIFEST.json        # every file: path, size, sha384; bundle metadata
├── TRANSFER-MANIFEST.json.sig    # signed with AuthorizingBody-1 transfer key (cosign sign-blob)
├── TRANSFER-MANIFEST.json.cert   # signing cert (chain) once PKI is in place
├── README.txt                    # human-readable summary for DTA / security
├── oci/                          # OCI layout: wrapped files, images, charts + referrers
│   └── (or oci.tar if DTA requires single archive files)
├── satellite/                    # ISS export (incremental) + its metadata
├── ocp/                          # oc-mirror archive tar(s)
├── git/                          # *.bundle for IaC/release repos (CS releases)
├── reports/                      # release evidence report (PDF/HTML) + its hash
└── feeds/                        # only on feed runs
```

- **Hash algorithm:** SHA-384 in the manifest (CNSA-aligned for NSS). OCI digests stay SHA-256 internally; that's the registry's content address, and the manifest's SHA-384 covers every file, including the OCI blobs.
- **Root digest:** The SHA-384 of `TRANSFER-MANIFEST.json` is the bundle's single identity. **It goes on the transfer request form** (see 6.4). That gives the high side a second, independent check that doesn't depend on any key.

## 6.3 Media build and chain of custody

```mermaid
sequenceDiagram
    autonumber
    participant MB as Media build station (Z4)
    actor CM1 as CM (builder)
    actor CM2 as CM (verifier)
    actor SEC as Security
    actor DTA as DTA / SA (high side)
    participant RX as Receipt station (H1)

    CM1->>MB: build bundle from trusted repos only (release index drives it)
    MB->>MB: generate TRANSFER-MANIFEST, sign with AuthorizingBody-1 transfer key
    CM1->>MB: write to Apricorn drive (R/W mode)
    CM2->>MB: independent verify: re-hash drive contents vs manifest, verify signature
    CM2->>CM2: record drive serial + root digest on transfer form
    CM1->>CM1: set drive read-only (CM PIN)
    CM1->>SEC: hand off drive + form, custody log entry
    SEC->>DTA: custody transfer, log entry
    DTA->>RX: unlock (read PIN), media scan
    RX->>RX: verify signature with pre-provisioned AuthorizingBody-1 key
    RX->>RX: recompute root digest, compare to transfer form
    RX->>RX: hash every file vs manifest
    RX-->>DTA: pass: load to hub quarantine / fail: quarantine media, report
```

**Controls this gives you**

| Control | How |
|---------|-----|
| Two-person integrity at creation | CM builder + CM verifier; the verifier recomputes independently |
| Read-only after verification | Apricorn read-only mode, CM PIN |
| Custody | Drive serial + root digest on the form; log entries at every handoff (CM → Security → DTA) |
| Tamper evidence | Signature (key-based) **and** root digest on the form (paper-based). An attacker would need to defeat both. |
| One-way | Drives that enter the highersensitivity side don't come back (standard for low→high). Budget drive inventory accordingly. |

**Questions to settle with your DTA / security office**

1. **File types.** Many DTA procedures restrict allowed file types and inspect archives. An OCI layout has extension-less, hash-named blob files. Options: (a) get the OCI layout approved as a structure, (b) ship `oci.tar` as a single archive, or (c) document the structure in `README.txt` and the transfer form. Decide this **before** building tooling.
2. **Nested archives.** oc-mirror archives and Satellite exports are tarballs containing compressed content. Confirm the DTA's scanning tools can process them, or that pre-scanning on the low side plus the signed manifest is acceptable.
3. **Size per drive.** First hydration (full RHEL 8/9/10 repos + OCP + images) will be large, likely several hundred GB to low TB depending on operator selection and repo set. Monthly increments are much smaller. Confirm drive capacities and whether a single transfer may span drives.

## 6.4 Media receipt (H1)

The receipt station is a **standalone** high-side machine: not domain-joined to production, no network path to mission environments, connected to hub quarantine only.

1. Media scan (DTA standard procedure; multi-engine kiosk if available).
2. Verify `TRANSFER-MANIFEST.json.sig` against the **pre-provisioned** AuthorizingBody-1 transfer public key.
3. Compute the root digest; compare it to the transfer form.
4. Hash every file; compare against the manifest. Extra or missing files = fail.
5. Record a **receipt attestation** (signed with the AuthorizingBody-2 receipt key) referencing the root digest.
6. Load into H2 quarantine: `oras copy` from the OCI layout into Nexus quarantine, Satellite ISS import into a quarantine organization/lifecycle environment, oc-mirror disk-to-mirror into Nexus quarantine.

Any failure: the media is quarantined, nothing is loaded, and security is notified.

## 6.5 Trust anchors through a separate channel

The public keys that verify low-side signatures **can't arrive on the same media they're verifying**. Otherwise, anyone who can alter the media can swap the keys too.

| Item | Channel | Who |
|------|---------|-----|
| AuthorizingBody-1 public keys (attest, approve, transfer, build) | Separate one-time media, handled by a different person than the content media (e.g., the SecurityOfficer or a designated key custodian), loaded by the high-side key custodian | SecurityOfficer-1 → key custodian → SecurityOfficer-2 |
| Fingerprints of those keys | Written on a signed key-ceremony record, kept with security | Both SecurityOfficers |
| Vendor public keys (Red Hat GPG, Iron Bank cosign key, Microsoft root, etc.) | Same separate channel, with fingerprints checked against vendor documentation by two people | Key custodians |
| Later: internal root CA certificate | Same separate channel; very rare (root rotation is a multi-year event) | Key ceremony |

After that, routine signatures are verifiable on any media, because the anchors are already in place. Rotation of an intermediate/signing key can be announced *on* the media if it's signed by the already-trusted root. That's one of the main reasons to move to the PKI model in [09](09-signing-and-key-management.md).

## 6.6 Weekly feed run

| Feed | Low-side source | High-side consumer | Notes |
|------|-----------------|---------------------|-------|
| Grype DB | `grype db` download (listing + archive) | Grype runners: `grype db import`, or point `GRYPE_DB_UPDATE_URL` at an internal listing on Nexus raw | Already includes NVD, GitHub advisories, distro data (incl. Red Hat), KEV, EPSS |
| Trivy DB + Java DB | OCI artifacts (`ghcr.io/aquasecurity/trivy-db`, `trivy-java-db`) mirrored with `oras copy` | Trivy runners with `--db-repository` / `--java-db-repository` pointing at high-side Nexus | Includes Red Hat VEX/CSAF data |
| Trivy checks bundle | OCI artifact | `--checks-bundle-repository` | Needed for offline misconfiguration scans |
| ClamAV, AV #2, Tenable plugins | Existing process | Existing process | Same media run |

**On the NVD/VEX question:** you were right to be skeptical. The Grype and Trivy DBs already contain NVD, Red Hat, KEV, and EPSS data. You don't need separate NVD or Red Hat VEX downloads, as long as Dependency-Track on the high side uses **Trivy as its analyzer** rather than its own NVD-mirror analyzer. See [10](10-continuous-monitoring.md). The only reason to carry raw feeds would be if AuthorizingBody-2 wanted Dependency-Track's internal analyzer or direct NVD lookups. That's not recommended.

Feeds are signed and hashed like any other content, but they skip SBOM/vuln stages. Integrity + authenticity + malware scanning still apply.