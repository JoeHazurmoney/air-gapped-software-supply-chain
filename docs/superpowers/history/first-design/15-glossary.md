> **Moved.** The current page is [Glossary](../../../06-reference/glossary.md).

# 15 — Glossary

> **Status (December 2026):** Built in Phase 1, with a few terms still describing the first design. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#15-glossary).

| Term | Meaning |
|------|---------|
| **Attestation** | A signed statement about an artifact ("this SBOM describes digest X", "SecurityOfficer approved digest X"). Here: in-toto Statements in DSSE envelopes, signed with cosign. |
| **CNSA** | NSA's Commercial National Security Algorithm Suite; required crypto for national security systems. |
| **Content view (CV)** | Satellite's frozen, versioned snapshot of repos. A CV version is a dated baseline. |
| **cosign** | Sigstore CLI for signing and verifying container images, files, and attestations. |
| **CS release** | Cybersecurity Patch release: quarterly per-baseline bundle of content pins, instructions, Ansible, scripts. |
| **CycloneDX / SPDX** | The two standard SBOM formats. |
| **Digest** | A cryptographic hash of content (e.g., `sha256:ab12…`). Identifies content exactly; unlike a tag or filename, it can't be changed without changing the content. |
| **DSSE** | Dead Simple Signing Envelope: the wrapper that carries a signed attestation. |
| **DTA** | Data Transfer Agent: the person authorized to move data onto the highersensitivity side. |
| **EPSS** | Exploit Prediction Scoring System: probability a CVE will be exploited in the next 30 days. |
| **ISS** | Inter-Satellite Sync: Satellite's export/import for disconnected Satellites. |
| **KEV** | CISA's Known Exploited Vulnerabilities catalog. |
| **OCI artifact** | Any content (not just a container image) stored in an OCI registry with a manifest and digest. |
| **OCI layout** | An OCI registry's contents laid out as a plain directory on disk. Portable on media. |
| **oc-mirror** | Red Hat tool to mirror OpenShift release, operator, and additional images for disconnected installs. |
| **OpenVEX** | A VEX format. Used here for "not affected" decisions that scanners honor. |
| **ORAS** | CLI for pushing, pulling, and copying OCI artifacts and their referrers. |
| **Provenance (SLSA)** | A signed record of how an artifact was built: source, builder, inputs. |
| **Pulp** | Open-source repo management (the content engine inside Satellite). |
| **Referrer** | An OCI artifact that points at another artifact (its *subject*) by digest, e.g., an SBOM attached to an image. |
| **Reference build** | A system built in the lab from the candidate release, scanned to show what will actually be deployed. |
| **Root digest** | SHA-384 of the transfer manifest; the single identity of a media bundle, written on the transfer form. |
| **SBOM** | Software Bill of Materials: list of components in an artifact. |
| **OBOM** | Operations BOM: inventory of an installed OS (packages, apps, services). |
| **Trust anchor** | A public key or root certificate that verification starts from. Must arrive through a separate channel. |
| **VEX** | Vulnerability Exploitability eXchange: statements of whether a CVE actually affects a product. |
