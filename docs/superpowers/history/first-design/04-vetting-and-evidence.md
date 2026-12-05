> **Moved.** The current page is [Vetting and evidence](../../../02-design/04-vetting-and-evidence.md).

# 04 — Vetting and Evidence

> **Status (December 2026):** Changed while building, with one unsigned JSON record per file, not signed attestations. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#04-vetting-and-evidence).

## 4.1 The vetting stages

Every item runs the same stage order. Stages that don't apply to a content type record **"N/A with reason"** instead of disappearing, so the evidence shows a deliberate decision, not a gap.

```mermaid
flowchart LR
    S1["1 Identity<br/>digest, size,<br/>SHA-256 + SHA-384"] --> S2["2 Integrity<br/>vs vendor hash"]
    S2 --> S3["3 Authenticity<br/>vendor signature"]
    S3 --> S4["4 Malware<br/>2+ engines, YARA"]
    S4 --> S5["5 Composition<br/>SBOM"]
    S5 --> S6["6 Vulnerabilities<br/>Grype + Trivy or<br/>vendor advisories"]
    S6 --> S7["7 Config / secrets / license<br/>where applicable"]
    S7 --> S8["8 Policy decision"]
    S8 --> S9["9 Approval<br/>auto or SecurityOfficer"]
    S9 --> S10["10 Promotion attestation"]
```

Stages 1–4 are **hard gates**. A failure stops the item, and no SecurityOfficer override exists short of a formal exception from the AuthorizingBody. Stages 5–7 produce findings that the policy evaluates.

## 4.2 Checks and tools

| Stage | Check | Tools | Applies to |
|-------|-------|-------|-----------|
| 1 Identity | Compute digests; for OCI, the content address | `sha256sum`, `sha384sum`, OCI digest | All |
| 2 Integrity | Computed hash = vendor-published hash | Pipeline compare against `vendor_hash` in intake (captured by a person, from the vendor page, via a separate path from the download) | All where vendor publishes |
| 3 Authenticity | Vendor signature valid, chains to a pinned vendor key | `rpm -K` / `rpmkeys` (RHEL), `cosign verify` (Iron Bank, Red Hat, Chainguard, etc.), `osslsigncode verify` / `sigcheck` / `Get-AuthenticodeSignature` (Windows), `gpg --verify` (FOSS), `helm verify` (charts), vendor-on-device verification noted for firmware | All where vendor signs |
| 4 Malware | No detections | ClamAV + second engine (Defender or OPSWAT); YARA with curated rules (CISA, internal) | All |
| 5 Composition | SBOM produced (and vendor SBOM collected if published) | Syft (images, fs, archives), cdxgen (source trees, Windows OBOM) | Images, FOSS, builds, reference builds |
| 6 Vulnerabilities | Findings list with severity, fix state, KEV, EPSS | Grype + Trivy (two opinions, deduped in DefectDojo); vendor advisory APIs for network/VMware/Windows; Tenable + SCC + OpenSCAP on reference builds | Per content type, see [03](03-content-pipelines.md#32-content-matrix) |
| 7 Config | Misconfigurations in charts/manifests/IaC | Trivy config, kubeconform, kube-linter, ansible-lint, KICS or Checkov | Helm, manifests, Ansible, scripts |
| 7 Secrets | No embedded credentials or keys | Trivy secret, gitleaks | Images, source, IaC |
| 7 License | License inventory; flag disallowed | Trivy license or `grant` on SBOM | FOSS |
| 8 Policy | pass / review / fail with reasons | OPA/Conftest on normalized findings | All |
| 9 Approval | SecurityOfficer decision (when flagged) | GitLab protected environment approval + DefectDojo risk acceptance | Flagged items + every release |
| 10 Promotion | Signed statement "approved by AuthorizingBody-x boundary at time T under policy P" | cosign attest | All |

**Every scan result records the tool version and the DB version/build time.** "No criticals" means nothing without "as of Grype DB built 2026-11-02."

## 4.3 Evidence types

| Evidence | Format | Signed by |
|----------|--------|-----------|
| Intake record (MR link, requester, approver, source URL, vendor hash + where captured) | JSON predicate | Attest key |
| Identity + integrity result | JSON predicate | Attest key |
| Vendor signature verification result (method, key fingerprint, result) | JSON predicate | Attest key |
| Vendor evidence (vendor SBOM, Iron Bank VAT, vendor signatures as-is) | Original files, attached unmodified | Vendor (original) + attest key (wrapper) |
| Malware scan results (engines, signature versions, result) | JSON predicate | Attest key |
| SBOM | CycloneDX 1.6 JSON (SPDX optional) | Attest key |
| Vulnerability reports | Grype JSON, Trivy JSON (raw), plus normalized summary | Attest key |
| Advisory assessment (network/VMware/Windows) | JSON predicate | Attest key |
| Config / secret / license reports | Tool JSON / SARIF | Attest key |
| VEX statements (our "not affected" decisions) | OpenVEX | Approve key |
| Policy decision (inputs, policy version, outcome, reasons) | JSON predicate | Attest key |
| Approval record (SecurityOfficer identity, decision, risk acceptance IDs, expiry) | JSON predicate | Approve key |
| Build provenance (own builds) | SLSA provenance v1 | Build key |
| Promotion attestation | JSON predicate | Approve key |
| Reference build results (Tenable, SCC, OpenSCAP, Grype/Trivy on hosts) | Native exports + summary | Attest key (attached at **release** level) |

**Attestation format:** each piece is an [in-toto](https://in-toto.io) Statement in a DSSE envelope, created with `cosign attest` (OCI subjects) or `cosign attest-blob`. Use standard predicate types where they exist (SLSA provenance, CycloneDX, SPDX, OpenVEX, in-toto `vulns` and `test-result`). For everything else, use custom predicates under a namespace you control, e.g. `https://supplychain.<program>.mil/attestations/malware-scan/v1`. Define the schemas in the policy repo.

## 4.4 OCI artifacts and ORAS

### What it is, in plain terms

- An **OCI registry**, like the docker repos in Nexus, is a content-addressed store. Everything in it is identified by a SHA-256 digest of its contents.
- Registries now hold **any file type**, not just container images. An "OCI artifact" is a small JSON manifest that says "this is an artifact of type X, here are its file(s), here are some labels." The files are stored as blobs.
- **OCI 1.1 "referrers"** let one artifact point at another as its **subject**. You can attach an SBOM, a scan report, or a signature to an image (or to any other artifact) *by its digest*, then ask the registry "what's attached to digest X?" Nexus supports the referrers API.
- **ORAS** is a CLI for pushing, pulling, listing, and **copying** OCI artifacts, including everything attached to them. **cosign** creates signatures and attestations and stores them as referrers.

### Why it fits this problem

1. **Evidence is welded to content by hash.** You can't attach a clean scan report to the wrong file: the attachment names the exact digest.
2. **One copy command moves content plus all its evidence.** `oras copy -r` (recursive) copies an artifact and its whole referrer tree, to another registry or to an **OCI layout on disk**. An OCI layout is a plain directory, so it can go on removable media.
3. **The high side just adds more referrers.** AuthorizingBody-2's scans and approvals attach to the same digest. One subject ends up with both boundaries' evidence, each signed by its own keys.
4. **It works for every content type, not just containers.** Wrap MSUs, firmware, ISOs, and tarballs as OCI artifacts.

### The evidence graph for one item

```mermaid
flowchart TB
    SUBJ[("Subject<br/>sha256:ab12...<br/>e.g. cat9k_iosxe.17.12.04.SPA.bin<br/>wrapped as OCI artifact")]

    subgraph LOWEV["AuthorizingBody-1 evidence - signed with AuthorizingBody-1 keys"]
        E1["intake record"]
        E2["integrity + vendor hash match"]
        E3["vendor signature result"]
        E4["malware scan"]
        E5["advisory assessment"]
        E6["policy decision"]
        E7["approval / promotion AuthorizingBody-1"]
    end

    subgraph HIGHEV["AuthorizingBody-2 evidence - signed with AuthorizingBody-2 keys"]
        F1["receipt verification"]
        F2["AuthorizingBody-1 evidence verified"]
        F3["malware scan - high-side sigs"]
        F4["advisory / vuln re-assessment"]
        F5["policy decision AuthorizingBody-2"]
        F6["approval / promotion AuthorizingBody-2"]
    end

    E1 & E2 & E3 & E4 & E5 & E6 & E7 -- "subject" --> SUBJ
    F1 & F2 & F3 & F4 & F5 & F6 -- "subject" --> SUBJ
```

### Three subject patterns

| Pattern | Used for | Subject |
|---------|----------|---------|
| **Native** | Container images, Helm charts (OCI), OCP images | The image or chart manifest digest |
| **Wrapped file** | MSU, CAB, ISO, firmware, VMware bundles, FOSS tarballs, scanner DBs | An OCI artifact with `artifactType: application/vnd.<program>.file.v1`, one layer = the file, annotations for vendor, product, version, original filename, vendor hash |
| **Content-set descriptor** | Large sets that live in their native system: a Satellite content view export, an oc-mirror archive | A small OCI artifact whose content is the **inventory** (every file/package/image in the set with its digest). Evidence attaches to the descriptor. The bulk data travels in the native format next to it. |

Example (wrapped file):

```bash
oras push nexus-q.low.example/files/cisco/cat9k-iosxe:17.12.04 \
  --artifact-type application/vnd.program.file.v1 \
  --annotation "org.opencontainers.image.title=cat9k_iosxe.17.12.04.SPA.bin" \
  --annotation "vnd.program.vendor=cisco" \
  --annotation "vnd.program.vendor-hash.sha512=<from intake>" \
  cat9k_iosxe.17.12.04.SPA.bin:application/octet-stream
```

```bash
cosign attest --key <attest-key-ref> \
  --type https://supplychain.program.mil/attestations/malware-scan/v1 \
  --predicate malware-scan.json \
  nexus-q.low.example/files/cisco/cat9k-iosxe@sha256:ab12...
```

```bash
oras discover nexus-q.low.example/files/cisco/cat9k-iosxe@sha256:ab12...   # list all attached evidence
```

```bash
oras copy -r nexus-t.low.example/files/cisco/cat9k-iosxe@sha256:ab12... \
  --to-oci-layout /media/transfer/oci:cat9k-iosxe   # content + evidence to disk
```

### Things to verify early (spike items)

- **cosign version vs Nexus.** cosign 3.x defaults to the new bundle format, which *requires* the referrers API. Nexus advertises referrers support, but test it end to end (sign → discover → copy → verify) before committing.
- **Nexus staging move and referrers.** Confirm that a staging move from the quarantine repo to the trusted repo carries the referrers along. If it doesn't, promotion becomes "`oras copy -r` from quarantine to trusted" instead of a Nexus move. That still works fine and is arguably cleaner.
- **DTA file-type rules.** An OCI layout is a directory of hash-named files with no extensions. Check whether the DTA accepts that, or needs one `.tar` per bundle. See [06](06-transfer-to-high-side.md).

## 4.5 Release-level evidence

Item evidence answers "is this file OK?" SecurityOfficers and AuthorizingBodys also need "is this **release** OK?" Each monthly transfer and each CS release gets:

- **Release index**: an OCI artifact listing every subject digest in the release. It's signed by the release key and is the subject for release-level evidence.
- **Reference build results**: Tenable, SCC, OpenSCAP, and Grype/Trivy results from the integration lab hosts built from this release.
- **Air-gap rehearsal result**: pass/fail of the rebuild from the exact media image. See [08](08-cs-release-engineering.md#84-air-gap-rehearsal).
- **Policy rollup**: counts by severity, everything flagged, every risk acceptance with expiry.
- **Human-readable report** (HTML/PDF) rendered from the signed evidence. This is what the SecurityOfficer reads. The signed JSON is what machines verify. Include the report's own hash in the release index so the PDF is provably generated from that evidence.

## 4.6 Scanner configuration notes

- **Two scanners, one truth.** Grype and Trivy disagree sometimes, on matching or on severity source. Import both into DefectDojo, which dedupes by CVE + component. The policy uses the **higher** severity when they disagree.
- **Severity source.** For RHEL and other distro packages, both tools use the distro's severity (Red Hat's rating), which is often lower than NVD's. That's correct for RHEL packages. Record which source each finding used.
- **Red Hat VEX** is already inside the Trivy and Grype DBs. Red Hat's "not affected" and "will not fix" statements reduce noise without any separate download.
- **Your own VEX.** When an SecurityOfficer decides a CVE doesn't apply (e.g., the vulnerable function isn't reachable in your configuration), record it as an OpenVEX `not_affected` statement with a justification. Both Grype and Trivy consume OpenVEX. Suppressed findings still show as "suppressed by VEX," so the decision is visible and carries forward to re-scans and to the high side. AuthorizingBody-2 can choose to honor or ignore AuthorizingBody-1's VEX through its own policy.
