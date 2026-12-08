# 04. Vetting and evidence

The checks every item gets in the vetting enclave, and the proof they leave behind. Reviewers and policy writers need it. It follows page [03](03-content-pipelines.md), which says how content arrives. Page [05](05-approval-and-findings.md) says what the policy does with the results.

Vetting happens once. Every target then gets the same, already-judged file.

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F4](../07-roadmap/02-phase-1-one-shot.md#os-f4-check-it-again-inside) builds this page. Signed attestations, Trivy vulnerability scans and licence checks wait for Phase 2.

## The ten stages

Every item runs the same stages in the same order. A stage that does not apply to a kind of content records "not applicable, with the reason". The evidence then shows a decision, not a gap.

```mermaid
flowchart LR
    S1["1 Identity<br/>digest, size,<br/>SHA-256 and SHA-384"] --> S2["2 Integrity<br/>against the vendor hash"]
    S2 --> S3["3 Authenticity<br/>vendor signature"]
    S3 --> S4["4 Malware<br/>two engines and YARA"]
    S4 --> S5["5 Composition<br/>SBOM"]
    S5 --> S6["6 Vulnerabilities<br/>Grype and Trivy,<br/>or vendor advisories"]
    S6 --> S7["7 Config, secrets, licence<br/>where they apply"]
    S7 --> S8["8 Policy decision"]
    S8 --> S9["9 Approval<br/>automatic, or the approver"]
    S9 --> S10["10 Promotion<br/>signed vetting attestation"]
```

Stages 1 to 4 are **hard gates**. A failure stops the item, and the approver cannot override it. Only a formal exception from the security officer can. Stages 5 to 7 produce findings, and the policy judges them.

The vetting workers are disposable, with no network and no route to the key hardware. They only produce results. Only the promotion job signs, and it signs after stage 9. Page [08](08-signing-and-keys.md) covers the keys.

## Checks and tools

| Stage | Check | Tools | Applies to |
|---|---|---|---|
| 1 Identity | Compute the digests. For OCI content, use the content address. | `sha256sum`, `sha384sum`, the OCI digest | All |
| 2 Integrity | The computed hash equals the vendor's hash. | The pipeline compares it with `vendor_hash` in the [catalog](../06-reference/glossary.md#catalog). A person captured that value from the vendor page, by a path separate from the download. | All, where the vendor publishes a hash |
| 3 Authenticity | The vendor signature is valid and chains to a pinned vendor key. | `rpm -K` or `rpmkeys` (RHEL), [cosign](../06-reference/glossary.md#cosign) verify (Iron Bank, Red Hat and others), `osslsigncode verify`, `sigcheck` or `Get-AuthenticodeSignature` (Windows), `gpg --verify` (open source), `helm verify` (charts). Firmware is checked on the device. | All, where the vendor signs |
| 4 Malware | No detections. | [ClamAV](../06-reference/glossary.md#clamav) plus a second engine (Defender or OPSWAT). YARA with curated rules. | All |
| 5 Composition | An SBOM is made. The vendor's SBOM is kept too, if there is one. | [Syft](../06-reference/glossary.md#syft) for images, file systems and archives. cdxgen for source trees and Windows. | Images, open-source software, builds, reference builds |
| 6 Vulnerabilities | A findings list with severity, fix state, KEV and EPSS. | [Grype](../06-reference/glossary.md#grype) and [Trivy](../06-reference/glossary.md#trivy), two opinions, merged by CVE and component. Vendor advisory APIs for network, VMware and Windows. Tenable, SCC and [OpenSCAP](../06-reference/glossary.md#openscap) on reference builds. | Each kind, see the [matrix](03-content-pipelines.md#what-each-kind-of-content-needs) |
| 7 Config | Misconfigurations in charts, manifests and code that builds systems. | Trivy config, kubeconform, kube-linter, ansible-lint, KICS or Checkov | Helm, manifests, Ansible, scripts |
| 7 Secrets | No embedded credentials or keys. | Trivy secret, gitleaks | Images, source, infrastructure code |
| 7 Licence | A licence inventory, with disallowed licences flagged. | Trivy licence, or `grant` on the SBOM | Open-source software |
| 8 Policy | Pass, review or fail, with reasons. | [OPA and Conftest](../06-reference/glossary.md#opa-and-conftest) on normalized findings | All |
| 9 Approval | The approver decides, when the policy flags the item. | A GitLab protected-environment approval and a DefectDojo risk acceptance | Flagged items, and every release |
| 10 Promotion | A signed statement: "approved by the vetting enclave at time T under policy P". | `cosign attest` | All |

**Every scan result records the tool version and the database build time.** "No criticals" means nothing without "as of Grype database built 2026-11-02".

## Evidence types

Each piece of evidence is bound to the file by its hash. The promotion job signs one vetting attestation per file. It holds the hash, checks run, results, tool versions and approver. The bundle key signs the bundle manifest. The first design signed each piece with a separate attest, approve or build key. The later design has two keys. See page [08](08-signing-and-keys.md).

| Evidence | Format | Where it is signed |
|---|---|---|
| Intake record: merge request link, requester, approver, source URL, vendor hash and where it was captured | JSON | In the vetting attestation |
| Identity and integrity result | JSON | In the vetting attestation |
| Vendor signature result: method, key fingerprint, outcome | JSON | In the vetting attestation |
| Vendor evidence: vendor SBOM, Iron Bank VAT, vendor signatures | The original files, unmodified | Signed by the vendor. The attestation lists their hashes. |
| Malware result: engines, signature versions, outcome | JSON | In the vetting attestation |
| SBOM | CycloneDX 1.6 JSON. SPDX is optional. | Its hash is in the attestation |
| Vulnerability reports | Grype JSON and Trivy JSON, raw, plus a normalized summary | Their hashes are in the attestation |
| Advisory assessment for network, VMware and Windows | JSON | In the vetting attestation |
| Config, secret and licence reports | Tool JSON or SARIF | Their hashes are in the attestation |
| VEX statements: our "not affected" decisions | OpenVEX | Signed by the promotion key. This set reads the first design's approve key as the promotion key. |
| Policy decision: inputs, policy version, outcome, reasons | JSON | In the vetting attestation |
| Approval record: who approved, the decision, risk acceptance IDs, expiry | JSON | In the vetting attestation |
| Build provenance for own builds | SLSA provenance v1 | Open question: the two-key model names no key for the build. See page [08](08-signing-and-keys.md). |
| Reference build results: Tenable, SCC, OpenSCAP, Grype and Trivy on hosts | Native exports and a summary | Attached at the bundle level |

The attestation format is an in-toto statement in a DSSE envelope, made with `cosign attest` or `cosign attest-blob`. Use standard predicate types where they exist: SLSA provenance, CycloneDX, SPDX, OpenVEX, and in-toto `vulns` and `test-result`. Otherwise use custom predicates under a namespace the program owns, with schemas in the policy repository.

## OCI artifacts and ORAS

This is the first design's way to attach evidence to files. It is a design option the lab did not build.

### What it is

- An **OCI registry**, such as the docker repositories in Nexus, is a content-addressed store. Every item in it is named by the SHA-256 digest of its contents.
- Registries now hold any file type. An "OCI artifact" is a small JSON manifest that says "this is an artifact of type X, here are its files, here are some labels". The files are stored as blobs.
- **OCI 1.1 referrers** let one artifact point at another as its subject. You can attach an SBOM, a scan report or a signature to an image, or to any other artifact, by its digest, then ask the registry "what is attached to digest X?". Nexus advertises referrers support.
- [ORAS](../06-reference/glossary.md#oras) is a command line tool that pushes, pulls, lists and copies OCI artifacts, with everything attached to them. cosign makes signatures and attestations, and stores them as referrers.

### Why it fits

1. **Evidence is welded to content by hash.** You cannot attach a clean scan report to the wrong file, because the attachment names the exact digest.
2. **One copy command moves content and all its evidence.** `oras copy -r` copies an artifact and its whole referrer tree. The target can be another registry or an OCI layout on disk. An OCI layout is a plain folder, so it can go on removable media.
3. **It works for every content type.** Wrap MSUs, firmware, ISOs and tarballs as OCI artifacts.

The first design let a second enclave add its own referrers to the same digest. The later design has no second round of vetting, so that use is gone.

### The three subject patterns

| Pattern | Used for | Subject |
|---|---|---|
| **Native** | Container images, Helm charts and OpenShift images | The image or chart manifest digest |
| **Wrapped file** | MSU, CAB, ISO, firmware, VMware bundles, open-source tarballs, scanner databases | An OCI artifact with `artifactType: application/vnd.<program>.file.v1`. One layer is the file. Annotations hold the vendor, product, version, original file name and vendor hash. |
| **Content-set descriptor** | Large sets that live in their native system, such as an oc-mirror archive | A small OCI artifact. Its content is the inventory: every file, package or image in the set, with its digest. Evidence attaches to the descriptor. The bulk data travels next to it in its native format. |

The first design listed a Satellite content view export under this pattern. The later design does not use Satellite.

### The evidence graph for one item

The picture shows the vetting-enclave evidence, and what the target adds when it imports.

```mermaid
flowchart TB
    SUBJ[("Subject<br/>sha256:ab12...<br/>for example cat9k_iosxe.17.12.04.SPA.bin<br/>wrapped as an OCI artifact")]

    subgraph VETEV["Vetting enclave evidence, signed with the promotion key"]
        E1["intake record"]
        E2["integrity and vendor hash match"]
        E3["vendor signature result"]
        E4["malware scan"]
        E5["advisory assessment"]
        E6["policy decision"]
        E7["approval and promotion"]
    end

    subgraph TGTEV["Target import evidence, checked against the bundle key"]
        F1["bundle signature and hash check"]
        F2["custody log entry"]
    end

    E1 & E2 & E3 & E4 & E5 & E6 & E7 -- "subject" --> SUBJ
    F1 & F2 -- "subject" --> SUBJ
```

The target does not re-scan. It checks hashes, and from Phase 2 signatures, and logs custody. Page [06](06-transfer-and-import.md) covers import.

### Commands

A wrapped file, an attestation, a listing and a copy to disk:

```bash
oras push nexus-q.vetting.example/files/cisco/cat9k-iosxe:17.12.04 \
  --artifact-type application/vnd.program.file.v1 \
  --annotation "org.opencontainers.image.title=cat9k_iosxe.17.12.04.SPA.bin" \
  --annotation "vnd.program.vendor=cisco" \
  --annotation "vnd.program.vendor-hash.sha512=<from intake>" \
  cat9k_iosxe.17.12.04.SPA.bin:application/octet-stream
```

```bash
cosign attest --key <promotion-key-ref> \
  --type https://supplychain.<program>.example/attestations/malware-scan/v1 \
  --predicate malware-scan.json \
  nexus-q.vetting.example/files/cisco/cat9k-iosxe@sha256:ab12...
```

```bash
oras discover nexus-q.vetting.example/files/cisco/cat9k-iosxe@sha256:ab12...   # list all attached evidence
```

```bash
oras copy -r nexus-a.vetting.example/files/cisco/cat9k-iosxe@sha256:ab12... \
  --to-oci-layout /media/transfer/oci:cat9k-iosxe   # content and evidence to disk
```

> **Not yet proven.** No step above was run in the lab. The lab uses no ORAS and no referrers. The host names are placeholders. The copy reads from the approved store, because only vetted content goes to media. The first design wrote the second command with a separate attest key. Under the two-key model, the promotion job runs it.

### Spike items to check early

- **cosign version against Nexus.** cosign 3.x defaults to the new bundle format, which requires the referrers API, and Nexus advertises referrers support. Test it end to end before committing: sign, discover, copy, verify.
- **Nexus staging move and referrers.** Check that a staging move from quarantine to the approved store carries the referrers along. If not, promotion becomes `oras copy -r` from quarantine to the approved store. That still works and is arguably cleaner.
- **Media file-type rules.** An OCI layout is a folder of hash-named files with no extensions. Check whether the media rules accept that, or else use one `.tar` per bundle. See page [06](06-transfer-and-import.md).

## Bundle-level evidence

Item evidence answers "is this file OK?". Approvers also need "is this bundle OK?". Each bundle gets:

- **A bundle index.** An OCI artifact that lists every subject digest in the bundle. The bundle key signs it, and it is the subject for bundle-level evidence.
- **Reference build results.** Tenable, SCC, OpenSCAP, and Grype and Trivy results from integration-lab hosts built from this content.
- **A rehearsal result.** Pass or fail of the rebuild from the exact media image. See page [07](07-release-engineering.md).
- **A policy rollup.** Counts by severity, everything flagged, and every risk acceptance with its expiry.
- **A human-readable report.** HTML or PDF, made from the signed evidence, for the approver to read. Machines verify the signed JSON. Put the report's own hash in the bundle index, so the PDF is provably made from that evidence.

## Scanner configuration

- **Two scanners, one truth.** Grype and Trivy sometimes disagree on matching or severity. Merge both by CVE and component, and the policy uses the **higher** severity.
- **Severity source.** For RHEL and other distro packages, both tools use the distro's own rating. Red Hat's rating is often lower than NVD's, which is correct for RHEL packages. Record which source each finding used.
- **Red Hat VEX** is already inside the Trivy and Grype databases. Red Hat's "not affected" and "will not fix" statements cut noise with no separate download.
- **Your own VEX.** If the approver decides that a CVE does not apply, for example because the vulnerable function is not reachable, record it as an OpenVEX `not_affected` statement with a reason. Both Grype and Trivy read OpenVEX. Suppressed findings still show as "suppressed by VEX", so the decision stays visible and carries into later scans.

## What the lab built

**Built.**

- The stages: a hash check against the pin, the vendor signature, a malware scan, SBOMs, a vulnerability scan, a secret scan for images, and a policy decision. See [vetting](../03-as-built/04-vetting-recheck.md).
- Each scan records the tool and the database build time. A database more than 14 days old makes every analysed item need approval. See [lab versus production](../03-as-built/11-lab-vs-production.md).
- The policy decides per item. An item promotes by itself, waits for a person, or is blocked. See [promote](../03-as-built/07-promote.md).
- A reviewed `vuln-exceptions.json` can waive one finding, for 90 days at most. The catalog's `scan_exception` field can waive a scan for one entry.
- SBOMs and full scan reports stay as job artifacts for 30 days.

**Changed while building.**

- Evidence is one unsigned JSON record per file, on the `vetting` branch in git. The design had signed attestations stored as OCI referrers. The lab uses no ORAS.
- One malware engine, ClamAV, runs in the vetting job's own container. A second engine and YARA are not built. Trivy runs only the secret scan.
- There is no DefectDojo and no OPA. Git keeps a reviewer page and the records, and the policy runs as code in the vetting job.
- Vendor evidence is re-checked in vetting. See [DMZ acquire](../03-as-built/02-dmz-acquire.md).

**Planned for Phase 2 or 3.** Signed records, with the promotion key in a hardware module, are Phase 2. Licence checks and SBOMs for raw content are Phase 2. Enforced policy is Phase 3. In Phase 3, the review view and vetting records also show how ready each item is for post-quantum cryptography. Examples: OpenSSL 3.5 or later is present, or an RPM carries an OpenPGP v6 signature. A CycloneDX CBOM lists each item's algorithms (P2-F9-S4). See [page 15](15-pqc-readiness-example.md). See the [three phases](../07-roadmap/01-phases-and-gates.md).

**Not built, and in no phase.** Reference builds scanned with host scanners, a second malware engine, DefectDojo and Dependency-Track. The OCI artifact and ORAS design is not built, and no phase names it.
