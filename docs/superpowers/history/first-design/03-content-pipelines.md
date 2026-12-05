> **Moved.** The current page is [Content pipelines](../../../02-design/03-content-pipelines.md).

# 03 — Content Pipelines

> **Status (December 2026):** Changed while building, with a pinned RPM subset and no Satellite. See [what was built](../phase-1-pages/12-design-docs-reconciled.md#03-content-pipelines).

Each content type uses the tool that's native to it for acquisition and hosting. All of them feed **one evidence model** ([04](04-vetting-and-evidence.md)) and **one policy gate** ([05](05-approval-policy-and-findings.md)).

## 3.1 Intake: the declarative list

Admins request content by MR against `intake/` in GitLab. Every entry pins an exact version or digest and records where the vendor hash came from. A second admin approves the MR, and merging triggers ingest.

```yaml
# intake/2026-11/network.yaml
- id: cisco-iosxe-17.12.4
  class: network-firmware
  vendor: cisco
  product: catalyst-9300
  version: 17.12.4
  acquisition: manual            # ingest workstation; file uploaded to quarantine dropbox
  filename: cat9k_iosxe.17.12.04.SPA.bin
  vendor_hash:
    sha512: "<copied from software.cisco.com>"
    source: "https://software.cisco.com/download/home/..."
    captured_by: jdoe
    captured_at: 2026-11-03T14:10:00Z
  baselines: [B1, B2, B4]

# intake/2026-11/containers.yaml
- id: nginx-ironbank
  class: container-image
  source: registry1.dso.mil/ironbank/opensource/nginx/nginx
  digest: sha256:3f1c...          # tags are never accepted
  vendor_signature: cosign        # verify with Iron Bank public key
  vendor_evidence: [sbom, vat]    # pull Iron Bank's SBOM + VAT findings as vendor evidence
  baselines: [all]

- id: ingress-chart
  class: helm-chart
  source: https://kubernetes.github.io/ingress-nginx
  chart: ingress-nginx
  version: 4.11.3
  provenance: helm-prov           # verify .prov if published
  images_must_be_in_intake: true  # pipeline fails if the chart references an image not in intake
```

The pipeline rejects entries that use mutable references (`:latest` or bare tags), entries for non-allowlisted sources, and entries that are missing a vendor hash **when the vendor publishes one**.

## 3.2 Content matrix

| Content | Acquire with | Low-side home | High-side home | Integrity | Authenticity | Malware | SBOM | Vulnerability assessment | Other checks |
|---------|-------------|---------------|----------------|-----------|--------------|---------|------|--------------------------|--------------|
| **RHEL 8/9/10 repos** | Satellite sync from CDN | Satellite (Library → Trusted CV versions) | Satellite (ISS import) | Repodata checksums; export checksums | Red Hat GPG on every RPM (`rpm -K`) | ClamAV + #2 on export | Per **reference build** (Syft) | Grype + Trivy + OpenSCAP + Tenable on reference builds | Errata delta report ("what this month adds/fixes") |
| **Own-built RPMs** (e.g., Zeek) | Built in trusted zone | Satellite custom product | Satellite | Build provenance | Internal GPG + SLSA provenance | ClamAV + #2 | Syft (artifact) + cdxgen (source) | Grype + Trivy | Source intake vetted first; see 3.10 |
| **OCP release + operators** | oc-mirror v2 mirror-to-disk | Nexus docker (trusted) | Nexus docker | Image digests | Red Hat release signatures + image signatures | ClamAV on unpacked layers | Syft per image (+ Red Hat SBOM if published) | Grype + Trivy per image | Operator catalog curated in ImageSetConfiguration |
| **Container images** (FOSS, vendor, Iron Bank) | skopeo copy by digest | Nexus docker | Nexus docker | Digest | cosign verify vendor key (when signed) | ClamAV on layers | Syft (+ vendor SBOM) | Grype + Trivy | Trivy secret + image config (root user, etc.) |
| **Helm charts** | helm pull --version | Nexus helm | Nexus helm | Chart digest | `.prov` verify if published | ClamAV | Syft on chart | Images referenced → must be in intake | Render with values → Trivy config, kubeconform, kube-linter |
| **K8s manifests / operator bundles** | git or OCI | GitLab / Nexus | GitLab / Nexus | Commit or digest | Signed commit/tag | — | — | Referenced images → intake | Trivy config, kubeconform |
| **Windows patches** (LCU, SSU, .NET, ESU) | Update Catalog (workstation or script) | Nexus OCI-wrapped (+ raw view) | Same | SHA-1 in filename + SHA-256 recorded | **Authenticode** chain to Microsoft root | ClamAV + Defender | N/A (documented) | KB→CVE map from MSRC API; Tenable + SCC on reference build | |
| **Windows install media** | VLSC / M365 admin | Nexus OCI-wrapped | Same | Vendor SHA-256 | Authenticode on contents | ClamAV + Defender | cdxgen OBOM of reference build | Tenable + SCC on reference build | DISM-serviced WIMs built in lab |
| **Cisco IOS-XE / NX-OS / ASA / FTD** | Manual from software.cisco.com | Nexus OCI-wrapped | Same | Vendor **SHA-512** | Cisco image signing (verified on device at install) | ClamAV + #2 | Vendor SBOM if published | **Cisco PSIRT openVuln API**: advisories affecting this exact version | FTD/FMC packages are signed tarballs |
| **Juniper Junos** | Manual from support portal | Nexus OCI-wrapped | Same | Vendor SHA-256 | Junos package signatures (verified at install) | ClamAV + #2 | Vendor SBOM if published | Juniper security advisories for version | |
| **Palo Alto PAN-OS + content updates** | Manual from support portal | Nexus OCI-wrapped | Same | Vendor SHA-256 | PAN signed images/content | ClamAV + #2 | — | PAN security advisories (CSAF) for version | Content updates (apps/threats, AV) may need the weekly cadence |
| **VMware ESXi / vCenter** | Manual from Broadcom portal | Nexus OCI-wrapped | Same | Vendor SHA-256 | VIB signatures / acceptance level (verified by ESXi) | ClamAV + #2 | — | VMSA advisories for version | **vSphere 7 is past EoGS**, see [14](14-risks-and-open-questions.md) |
| **FOSS binaries** (tarballs, tools) | curl from allowlisted URL | Nexus OCI-wrapped | Same | Upstream checksum | Upstream GPG/minisign/cosign if offered | ClamAV + #2 | Syft on extracted | Grype + Trivy fs | License scan |
| **Python / Ansible collections** (tooling deps) | Nexus PyPI proxy in Z1 → quarantine | Nexus PyPI (trusted) | Same | Package hashes | Sigstore attestations where offered | ClamAV | Syft | Grype + Trivy | Nexus Firewall is worth evaluating here |
| **Scanner DBs, AV defs, Tenable plugins** | Scripted pulls | Nexus OCI / raw | Same | Digest / vendor checksum | Vendor signature where offered | — | — | — | Weekly cadence; see [06](06-transfer-to-high-side.md#66-weekly-feed-run) |

**"OCI-wrapped"** means the file is stored as an OCI artifact so evidence can attach to it and move with it. A raw-repo HTTP view is generated for consumers that need a plain URL (PXE servers, Ansible `get_url`). Details in [04](04-vetting-and-evidence.md#44-oci-artifacts-and-oras).

## 3.3 RHEL repositories (Satellite)

**Why Satellite and not Nexus:** Full RHEL repos contain every historical package version. You need frozen, dated snapshots ("the 2026-11 baseline") that you can export, import, diff, and roll back. Satellite content views do exactly that, and Inter-Satellite Sync (ISS) is Red Hat's supported export/import path for disconnected sites. Satellite also does PXE/kickstart provisioning, which matters for your bare-metal requirement.

```mermaid
flowchart LR
    CDN["Red Hat CDN"] --> SL["Satellite low<br/>Library"]
    SL --> CV["Content view version<br/>e.g. RHEL9-base v2026.11"]
    CV --> VET["Vetting<br/>rpm -K all, AV on export,<br/>errata delta"]
    CV --> REF["Integration lab<br/>kickstart reference builds"]
    REF --> SCAN["Grype + Trivy + OpenSCAP + Tenable + SCC<br/>on the built hosts"]
    VET --> GATE{{"Policy / SecurityOfficer-1"}}
    SCAN --> GATE
    GATE --> TR["Promote CV version<br/>to Trusted lifecycle env"]
    TR --> EXP["ISS export<br/>incremental after first"]
    EXP --> MEDIA["Transfer bundle"]
```

**Vetting specifics**

- **Signatures:** Every RPM is checked against the Red Hat GPG key(s), pre-loaded in the vetting image. Any unsigned or wrongly signed package is a hard fail.
- **Vulnerabilities:** Do *not* scan the repo itself. It contains old vulnerable versions by design, so every CVE ever published would show up. Scan **reference builds**: one kickstarted minimal host per RHEL major and role (base, OCP-adjacent, Zeek sensor, etc.), fully updated from the candidate content view, plus the matching UBI images. That answers "what CVEs remain in what we'll actually deploy."
- **Errata delta:** List the RHSAs, RHBAs, and RHEAs added since the last content view version. SecurityOfficers like this, because it shows what the month's update fixes.
- **Incremental exports:** The first transfer is a full export (large). After that, monthly incremental exports carry only what changed since the last exported version.

## 3.4 OpenShift (oc-mirror v2 + Nexus)

Nexus is a fine *registry* for OCP. Nexus is not the right *mirroring* tool. oc-mirror resolves the release payload, operator catalogs, and their dependency graph, and writes release signature ConfigMaps plus the `ImageDigestMirrorSet`/`ImageTagMirrorSet` resources the cluster needs.

```mermaid
flowchart LR
    ISC["ImageSetConfiguration<br/>in GitLab - curated operators"] --> OCM["oc-mirror v2<br/>mirror-to-disk in Z1"]
    OCM --> ARCH["mirror archive tar"]
    ARCH --> D2M["disk-to-mirror<br/>into Nexus quarantine"]
    D2M --> VET["Per-image: signature verify,<br/>Syft, Grype, Trivy, ClamAV"]
    VET --> GATE{{"Policy / SecurityOfficer-1"}}
    GATE --> NXT["Nexus trusted"]
    NXT --> LAB["Integration lab cluster<br/>agent-based install from trusted only"]
```

- **Curate operators.** Full operator catalogs are enormous. Unlike RHEL, the full-catalog approach doesn't work here. The ImageSetConfiguration is the intake list for OCP and goes through the same MR process.
- **The release payload is about 200 images.** Scan all of them. Expect a steady baseline of findings in Red Hat images, many of which Red Hat marks "will not fix" or "not affected." That's where Red Hat's VEX data (already inside the Trivy and Grype DBs) cuts the noise.
- **Transfer:** Carry the oc-mirror archive *and* the evidence. On the high side, run disk-to-mirror into hub quarantine, then re-vet. See [06](06-transfer-to-high-side.md).

## 3.5 Container images and Helm charts (Nexus)

- Pull by digest with `skopeo copy --all` (preserves multi-arch indexes) into the Nexus quarantine docker repo.
- **Iron Bank** images come with cosign signatures, SBOMs, and VAT findings (Iron Bank's own vulnerability justifications). Verify the signature and ingest the SBOM and VAT as **vendor evidence**. They don't replace your scans, but SecurityOfficers can see Iron Bank's justifications next to your findings.
- **Helm:** Render the chart with the values you'll actually use, then scan the rendered manifests. Extract every image reference. The pipeline **fails the chart** if any referenced image isn't also in intake (pinned by digest), so a chart can't pull in images that were never vetted. Store charts with image references rewritten to digests (via values overrides) in a trusted GitLab repo.

## 3.6 Windows

**Recommendation (Good, start here):** Per-KB from the Microsoft Update Catalog.

- Windows 10/11 and Server patches are cumulative now. Each month is roughly one Latest Cumulative Update, plus a Servicing Stack Update (where separate), a .NET cumulative update, and the MSRT per OS version. The file count is small and manageable.
- Each file gets its own evidence: an Authenticode signature chain to the Microsoft root, SHA-256 recorded, the SHA-1 embedded in the Catalog filename compared, and two AV engines.
- **What gets fixed and what stays open:** The MSRC Security Update Guide API maps KB → CVEs. The real "what's still vulnerable" answer comes from **Tenable credentialed scans + SCC on Windows reference builds** in the integration lab, patched from the candidate content *before* it goes high. That's the pre-deploy view you want, with Tenable as the authority.
- **Deployment on the high side:** Ansible (`win_hotfix` / `win_package`) plus **DISM offline servicing** of install WIMs, so freshly built machines come up already patched. That suits the bare-metal rebuild requirement.
- **Windows 10 needs ESU.** ESU updates are in the Catalog but install only on devices with an ESU key activated. Track ESU licensing as a dependency.

**Option (Better if the Windows team wants WSUS reporting):** Run a low-side WSUS in Z3. Export it (`wsusutil export` + content folder) and import into a high-side WSUS. Content files in the export are still individually vettable, but the metadata CAB is opaque. WSUS is deprecated (no new features) but **still included and supported in Windows Server 2025**, so it's not going away soon.

**SBOMs for Windows:** A KB patch SBOM has little value and Microsoft doesn't publish one. Mark it "N/A — Authenticode + vendor hash + AV + KB→CVE mapping" in the evidence, so SecurityOfficers see a deliberate decision rather than a gap. For **built Windows systems**, run cdxgen in OS mode (uses osquery) on the reference build to produce an inventory (OBOM). Tenable remains authoritative for Windows vulnerabilities, because CPE-based matching of Windows components in SBOM tools is weak.

**MDT is retired.** If your Windows PXE builds use MDT, plan the replacement: WDS + autounattend with DISM-serviced images, MECM OSD if licensed, or a commercial imaging tool.

## 3.7 Network devices (Cisco, Juniper, Palo Alto)

Grype and Trivy can't see inside vendor firmware. For network gear, the "know before you deploy" answer comes from **vendor advisories against the exact version**:

| Vendor | Advisory source | Automatable |
|--------|-----------------|-------------|
| Cisco (IOS-XE, NX-OS, ASA, FTD) | PSIRT **openVuln API** (query by product + version); Cisco Software Checker | Yes (API key, low side) |
| Juniper | Juniper Security Advisories (JSA) | Partially (feed / scrape) |
| Palo Alto | security.paloaltonetworks.com (CSAF) | Yes |

The pipeline generates an **advisory assessment** attestation: "version X is affected by advisories A, B, C (severities…), fixed in Y." That feeds the same policy as CVEs (critical → SecurityOfficer review, etc.).

Integrity is the vendor hash (Cisco gives SHA-512). Authenticity is the vendor's image signing, which the device itself enforces at install. ClamAV costs little and is worth running, but expect low value.

**Optional deep inspection:** Firmware analysis tools like EMBA can unpack some images and produce an SBOM. It's heavy, and results on proprietary firmware vary. Treat it as a future "best" item, not a baseline control.

## 3.8 VMware

- Manual download from the Broadcom support portal. Record the SHA-256 shown on the portal. (The Broadcom "download token" applies only to automated depot access, such as vLCM/UMDS pulling over the internet. You don't need it for manual downloads.)
- Integrity: vendor hash. Authenticity: VIB signatures and acceptance levels, enforced by ESXi at install. Vulnerabilities: VMSA advisories against the exact build.
- **vSphere 7 is past End of General Support (Oct 2, 2025).** No new patches will come without an extended support agreement. That's a program risk, not a pipeline problem. See [14](14-risks-and-open-questions.md).

## 3.9 FOSS binaries

- Download from an allowlisted URL, then verify the upstream checksum and signature (GPG, minisign, or cosign, whatever the project publishes).
- Unpack into an isolated directory, then run Syft, Grype + Trivy (filesystem), ClamAV + engine #2, and a license scan (Trivy license or `grant` on the Syft SBOM).
- If the project publishes nothing (no signature, no checksum), the policy flags it as **unverifiable provenance** and it goes to SecurityOfficer review. See [05](05-approval-policy-and-findings.md).

## 3.10 FOSS built from source (Zeek and others)

```mermaid
flowchart LR
    SRC["Upstream source tarball<br/>+ signature"] --> IN["Intake + vetting<br/>sig verify, secret scan,<br/>cdxgen source SBOM, SAST optional"]
    IN --> TS["Trusted source mirror<br/>GitLab"]
    TS --> BLD["Hermetic build<br/>GitLab runner in Z3<br/>no internet, deps from trusted only"]
    BLD --> ART["RPM / container"]
    BLD --> PROV["SLSA provenance"]
    ART --> V2["Standard vetting<br/>Syft, Grype, Trivy, AV"]
    PROV --> V2
    V2 --> GATE{{"Policy / SecurityOfficer-1"}}
    GATE --> NXT["Trusted: Satellite custom product<br/>or Nexus docker"]
```

- Build in the **trusted zone** from **trusted inputs only**. The source tarball goes through intake first, and build dependencies come only from trusted Satellite and Nexus. If the build needs something that isn't trusted, the build fails. That's the point: hermetic builds catch hidden dependencies.
- Produce SLSA provenance that records what was built, from which source digest, on which runner, and with which inputs. Sign the RPM with an internal GPG key and sign the provenance with cosign.
- Target: SLSA Build Level 2 at first (hosted build, signed provenance). Level 3 later (hardened, isolated builders).
