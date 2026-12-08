# 03. Content pipelines

How each kind of content gets from the internet to the approved store. Designers use it to plan what to bring in, and reviewers to check that each kind has the right checks. Each kind uses its native tool. All feed one evidence model (page [04](04-vetting-and-evidence.md)) and one policy gate (page [05](05-approval-and-findings.md)).

**[Phase 1 backlog](../07-roadmap/02-phase-1-one-shot.md):** [OS-F1](../07-roadmap/02-phase-1-one-shot.md#os-f1-write-down-what-we-run) builds the catalog, [OS-F2](../07-roadmap/02-phase-1-one-shot.md#os-f2-fetch-it-automatically) the acquire jobs and drops, and [OS-F3](../07-roadmap/02-phase-1-one-shot.md#os-f3-send-it-through-one-door) the intake. [OS-F4](../07-roadmap/02-phase-1-one-shot.md#os-f4-check-it-again-inside) to [OS-F8](../07-roadmap/02-phase-1-one-shot.md#os-f8-patch-and-prove-it) build the later RHEL and OpenShift steps. [OS-F9](../07-roadmap/02-phase-1-one-shot.md#os-f9-carry-module-data-for-rhel-8-and-9) builds the module data, for a team with RHEL 8 or 9 hosts. No story builds the Windows, network device, VMware or Helm sections.

## The catalog

The [catalog](../06-reference/glossary.md#catalog) is the intake list. It names every product the program may use. Admins change it by merge request in GitLab, a second person approves, and the merge starts the acquire run.

Each entry is an exact [pin](../06-reference/glossary.md#pin): a version or a digest, plus the vendor's check.

| Field | Example | Why it is there |
|---|---|---|
| Product ID | `rhel-9-baseos` | A stable key that manifests refer to. |
| Ecosystem | rpm, msu, oci, vmware-depot, raw | Picks the acquire, carry and serve tools. |
| Source | A Red Hat CDN repository ID, Microsoft Update, `registry.redhat.io` | Where the DMZ pulls from, and nowhere else. |
| Verification | A vendor GPG key fingerprint (40 hex, or 64 for an OpenPGP v6 key), an Authenticode publisher, an image signing key, a published SHA-256 | How authenticity is proven at intake. |
| Licence | Commercial, or an SPDX ID | Tracks open-source licences. |
| Support end | 2025-10-02 | Flags end-of-support software on its own. |
| Owner | A team name | Who answers for the entry. |

Two sample entries show the shape. The fields are illustrative.

```yaml
- id: cisco-iosxe-17.12.4
  ecosystem: raw
  vendor: cisco
  version: 17.12.4
  acquisition: manual            # an ingest workstation puts the file into quarantine
  filename: cat9k_iosxe.17.12.04.SPA.bin
  vendor_hash:
    sha512: "<copied from the vendor's download page>"
    source: "<the vendor page URL>"
    captured_by: <person>
    captured_at: 2026-11-03T14:10:00Z

- id: ingress-chart
  ecosystem: helm
  source: https://kubernetes.github.io/ingress-nginx
  chart: ingress-nginx
  version: 4.11.3
  provenance: helm-prov          # verify the .prov file if the project publishes one
  images_must_be_in_catalog: true  # fail the chart if it refers to an image the catalog lacks
```

The pipeline rejects an entry that:

- uses a mutable reference, such as `:latest` or a bare tag;
- names a source that is not on the allowlist;
- has no vendor hash, when the vendor publishes one.

A person captures the vendor hash from the vendor's page, by a path separate from the download. Each system's manifest says which catalog entries it runs, and its lock file fixes the exact files. Page [02](02-architecture.md#the-control-plane-in-brief) describes both.

**Closure is checked at review.** A catalog change runs a [closure](../06-reference/glossary.md#closure) check before anything is fetched. The check solves each new package against every target's stored baseline. A baseline is an image-mode host's package database or a package host's installed list. Any unmet dependency fails the merge request and names the missing package. A new host image updates its baseline by merge request, and the check runs again. The bundle build proves closure once more (page [06](06-transfer-and-import.md#the-bundle)).

**A new release waits 14 days.** A version bump is merged only once the release is 14 days old. A security fix may go sooner, with its advisory named. The rule is written today, and code enforces it in Phase 2 ([#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219)).

## What each kind of content needs

"Wrapped file" means the file is stored as an OCI artifact. Evidence can then attach and travel with it. A plain-URL view is generated for consumers that need one, such as PXE servers and Ansible `get_url`. Page [04](04-vetting-and-evidence.md#oci-artifacts-and-oras) has the detail.

| Content | Acquire with | Stored and served as | Integrity | Authenticity | Malware | SBOM | Vulnerability assessment | Other checks |
|---|---|---|---|---|---|---|---|---|
| **RHEL 8, 9, 10 repositories** | `reposync --download-metadata` from the Red Hat CDN | Static repository: a raw repository in the store, or plain HTTPS | Repository metadata checksums | Red Hat GPG on every RPM (`rpm -K`) | ClamAV plus a second engine | Per reference build (Syft) | Grype, Trivy, OpenSCAP and Tenable on reference builds | Errata delta report |
| **Own-built RPMs** (for example Zeek) | Built inside the vetting enclave | The approved store, as for other RPMs | Build provenance | Internal GPG and SLSA provenance | ClamAV plus a second engine | Syft on the artifact, cdxgen on source | Grype and Trivy | Source is vetted first |
| **OpenShift release and operators** | oc-mirror v2, mirror to disk | The target's local registry, by oc-mirror disk-to-mirror | Image digests | Red Hat release and image signatures | ClamAV on unpacked layers | Syft per image, plus Red Hat's SBOM if published | Grype and Trivy per image | Operator catalog curated in the image set configuration |
| **Container images** (open source, vendor, Iron Bank) | `skopeo copy` by digest | The target's local registry | Digest | `cosign verify` with the vendor key, when signed | ClamAV on layers | Syft, plus the vendor's SBOM | Grype and Trivy | Trivy secret scan and image config checks |
| **Helm charts** | `helm pull --version` | Nexus Helm | Chart digest | `.prov` check, if published | ClamAV | Syft on the chart | Every referenced image must be in the catalog | Render with real values. Run Trivy config, kubeconform and kube-linter. |
| **Kubernetes manifests, operator bundles** | Git or OCI | GitLab or Nexus | Commit or digest | Signed commit or tag | None | None | Referenced images must be in the catalog | Trivy config, kubeconform |
| **Windows patches** (LCU, SSU, `.NET`, ESU) | An upstream WSUS | A disconnected WSUS per target | SHA-1 in the file name and a recorded SHA-256 | Authenticode chain to the Microsoft root | ClamAV plus Defender | Not applicable, with the reason recorded | KB to CVE map from the MSRC API. Tenable and SCC on a reference build. | |
| **Windows install media** | VLSC or the M365 admin portal | Wrapped file | Vendor SHA-256 | Authenticode on the contents | ClamAV plus Defender | cdxgen OBOM of a reference build | Tenable and SCC on a reference build | DISM-serviced images are built in the lab |
| **Network firmware** (Cisco, Juniper, Palo Alto) | By hand from each vendor's support portal | Wrapped file | Vendor hash (SHA-512 for Cisco) | The vendor's image signing, checked by the device at install | ClamAV plus a second engine | Vendor SBOM, if published | Vendor advisories for the exact version, see [Network devices](#network-devices) | FTD and FMC packages are signed tarballs. PAN content updates may need the weekly cadence. |
| **VMware ESXi and vCenter** | By hand from the Broadcom portal | Raw files, served to vLCM or Update Manager | Vendor SHA-256 | VIB signatures and acceptance level, checked by ESXi | ClamAV plus a second engine | None | VMSA advisories for the version | See [VMware](#vmware) |
| **Open-source binaries** | `curl` from an allowlisted URL | Wrapped file | Upstream checksum | Upstream GPG, minisign or cosign, if offered | ClamAV plus a second engine | Syft on the unpacked files | Grype and Trivy on the file system | Licence scan |
| **Python packages, Ansible collections** | Nexus PyPI proxy in the DMZ, into quarantine | Nexus PyPI | Package hashes | Sigstore attestations, where offered | ClamAV | Syft | Grype and Trivy | Evaluate Nexus Firewall here |
| **Scanner databases, antivirus signatures, Tenable plugins** | Scripted pulls | Wrapped file or raw | Digest or vendor checksum | Vendor signature, where offered | None | None | None | Weekly cadence |

Every row runs the same stages (page [04](04-vetting-and-evidence.md#the-ten-stages)). A stage that does not apply is recorded as "not applicable, with the reason".

## RHEL repositories

RHEL repositories are acquired with `reposync --download-metadata`. A target serves each tree as a static repository. Three vendor items must survive: the signature on every RPM, the errata and the module data. With them, `gpgcheck`, `dnf updateinfo` and security reports work.

The vendor's index (`repomd.xml`) survives only when a bundle carries the whole repository. A pinned subset can't keep it. That index lists every package, and trimming it breaks its signature. So acquire and vetting check the vendor's signed index, and the bundle build writes a new one with `createrepo_c`. It copies the vendor's errata, filtered to the packages carried. Hosts then set `repo_gpgcheck=0` and still check every package. Module data needs more care. See [module data for RHEL 8 and 9](#module-data-for-rhel-8-and-9).

**Why not Nexus yum repositories?** Nexus rebuilds the metadata of a hosted yum repository and does not support yum v4 features. The vendor's errata and the bundle's hashes would be lost.

**Why not Satellite?** The first design used Satellite and its Inter-Satellite Sync, for dated content views. The later design vets once and carries only changes by hash. A pinned package list per entry gives the same frozen baseline. Satellite's provisioning role is outside this design's scope.

```mermaid
flowchart LR
    CDN["Red Hat CDN"] --> RS["Acquire<br/>reposync with metadata"]
    RS --> DROP["rpm drop<br/>packages and vendor metadata"]
    DROP --> VET["Vetting<br/>rpm -K on every RPM, AV,<br/>errata delta"]
    DROP --> REF["Integration lab<br/>reference builds from the candidate content"]
    REF --> SCAN["Grype, Trivy, OpenSCAP, Tenable, SCC<br/>on the built hosts"]
    VET --> GATE{{"Policy and approver"}}
    SCAN --> GATE
    GATE --> AS["Promote to the approved store<br/>only new builds cross after the first"]
    AS --> BUN["Bundle"]
```

**Vetting specifics**

- **Signatures.** The Red Hat GPG keys are pinned in the catalog and loaded into the vetting image. An unsigned or wrongly signed package is a hard fail.
- **Vulnerabilities.** Do not scan the repository itself, because it holds old vulnerable versions by design. Scan reference builds instead. Kickstart one minimal host per RHEL major version and role, such as base or Zeek sensor, update it fully from the candidate content, and add the matching UBI images. That answers "what CVEs remain in what we will deploy".
- **Errata delta.** List the RHSAs, RHBAs and RHEAs added since the last baseline, to show what the month's update fixes.
- **Incremental transfer.** The first transfer is a large full copy. Afterwards only new builds cross. Size the media for the first full bundle.

### Module data for RHEL 8 and 9

**A limit of the Phase 1 lab.** The lab build does not carry module data. The lab has no RHEL 8 or 9 host. Its one PC has no memory or disk left for one. Its pilots run AlmaLinux 10, which has no modules, so nothing there could test it. Issue [#240](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/240) tracks the gap. A production team with RHEL 8 or 9 hosts must close it in Phase 1.

**Why it matters.** RHEL 8 and 9 ship some AppStream software as module streams, such as `nodejs:20`. One file in the vendor's metadata, `modules.yaml`, says which packages belong to which stream. Without it, `dnf` treats the packages of every stream as one pool. A host can then install the wrong stream, or mix two. RHEL 10 has no modules, so it needs none of this.

**The rule.** A bundle carries the vendor's module data, cut down to the streams it holds. Nobody writes module data by hand. Every line in a bundle comes from the vendor's signed copy.

```mermaid
flowchart LR
    CAT["Catalog<br/>the entry names the stream,<br/>such as nodejs:20"] --> ACQ["Acquire<br/>fetch modules.yaml,<br/>check it against the signed index,<br/>check the stream is whole"]
    ACQ --> DROP["rpm drop<br/>packages and module data"]
    DROP --> VET["Vetting<br/>check the hash again,<br/>match each modular RPM to its stream"]
    VET --> BLD["Bundle build<br/>keep only the streams carried,<br/>add them to the new index"]
    BLD --> REH["Rehearsal<br/>dnf solves the baseline<br/>from the bundle alone"]
    REH --> HOST["RHEL 8 or 9 host<br/>dnf module list,<br/>installs from the pinned stream"]
```

Each step adds one thing.

1. **Catalog.** An RPM entry that pins modular packages names their module and stream. A baseline uses one stream of a module. The validators reject a modular package whose entry names no stream.
2. **Acquire.** The job fetches `modules.yaml` and checks its hash against the vendor's signed index. For each pinned stream it finds the module build that the pins belong to. It then checks that the pins hold every package of that build that the repository holds. A stream with a gap fails with `STREAM_INCOMPLETE`. The module data travels in the drop as vendor evidence.
3. **Vetting.** The enclave checks the module data against the signed index again. A modular RPM carries its stream in its own header. Vetting matches that label to a pinned stream, and rejects a package from any other stream. The vetting record names the module, stream, version and context.
4. **Bundle build.** The build keeps the module documents whose packages the bundle carries. It keeps a module's default only when the bundle carries that default stream. It adds the result to the new index with `modifyrepo_c`, and the bundle's hash list covers it.
5. **Rehearsal.** The closure check runs `dnf` in a container of the same RHEL major version. It solves each baseline from the bundle alone, with module filtering on.
6. **Hosts.** Nothing changes for an owner. `dnf module list` shows the carried streams, and `dnf` installs from the pinned one.

**What stays the same.** Every RPM's own signature is still checked on the host. The bundle's index is still rebuilt, so hosts keep `repo_gpgcheck=0`. The errata are still filtered the same way.

**What a spike must settle first.** These are untested, because the lab could not run them.

- Which tool filters the module data. The vendor's own library (`libmodulemd`) is the first choice, from the distro's packages.
- How `dnf` on RHEL 8 and on RHEL 9 acts when the module data names a package the bundle lacks.
- Whether the vendor's stream retirement notes must cross too, so an owner sees that a stream has ended.

The work is one feature, [OS-F9](../07-roadmap/02-phase-1-one-shot.md#os-f9-carry-module-data-for-rhel-8-and-9), with six stories. A team with only RHEL 10 hosts skips it.

## OpenShift

Nexus is a fine registry for OpenShift, but not the right mirroring tool. oc-mirror resolves the release payload, the operator catalogs and their dependency graph. It writes the release signature config maps and the `ImageDigestMirrorSet` and `ImageTagMirrorSet` resources that the cluster needs.

```mermaid
flowchart LR
    ISC["Image set configuration<br/>in GitLab, curated operators"] --> OCM["oc-mirror v2<br/>mirror to disk in the DMZ"]
    OCM --> ARCH["Mirror archive<br/>in an ocp drop"]
    ARCH --> Q["Quarantine<br/>per-image checks"]
    Q --> VET["Signature check, Syft,<br/>Grype, Trivy, ClamAV"]
    VET --> GATE{{"Policy and approver"}}
    GATE --> REG["Approved registry<br/>oc-mirror disk to mirror"]
    REG --> BB["Bundle build<br/>mirror again from the approved registry,<br/>only this target's operators"]
    BB --> TGT["Target registry<br/>oc-mirror disk to mirror, no internet"]
```

- **Curate operators.** Full operator catalogs are enormous, so unlike RHEL the full-catalog approach does not work. The image set configuration is the intake list for OpenShift, and it goes through the same merge request.
- **The release payload is about 200 images.** Scan all of them. Expect a steady baseline of findings, and note that Red Hat's VEX data, already inside the Trivy and Grype databases, cuts the "will not fix" noise.
- **Mirror once, then again per target.** The DMZ mirrors what every target needs, combined, and vetting loads that archive into the approved registry. The bundle builder then mirrors again for each target, from its manifest, so it gets only its release and operators. This route is settled, and no DMZ fallback is needed.
- **Two catalog digests.** oc-mirror rebuilds the filtered catalog. The bundle records both, and the target must use the rebuilt one.

## Container images and Helm charts

- Pull by digest with `skopeo copy`, into the quarantine registry. Copy only the platforms the catalog lists, which keeps a drop to about a third of the full size. Check the pinned index first, because that is what a vendor signature covers.
- **Iron Bank** images come with cosign signatures, SBOMs and VAT findings, which are Iron Bank's own vulnerability justifications. Verify the signature against the pinned key. Ingest the SBOM and the VAT as **vendor evidence**. They do not replace your scans, but show the approver Iron Bank's justifications next to your findings.
- **Helm.** Render the chart with the values you will use, scan the rendered manifests and extract every image reference. The pipeline fails the chart if any referenced image is not also in the catalog, pinned by digest. So a chart cannot pull in an image that was never vetted. Store the chart in a trusted GitLab repository with its image references rewritten to digests, through values overrides.

## Windows

The later design acquires Windows updates through an **upstream WSUS** that syncs only the products and classifications in the catalog. A bundle carries the WSUS metadata export plus the update files that the lock lists. Each target runs a disconnected WSUS, with approvals set from the lock file.

- WSUS is deprecated and gets no new features, but is still supported and included in Windows Server 2025. Microsoft kept driver sync in April 2025 after feedback about disconnected use.
- WSUS sits only at the acquire end and the serve end, so swapping it later leaves the pipeline untouched.
- The metadata is small, so each target gets all of it but only the update files it needs. The metadata cabinet file is opaque.
- The first design started with per-KB downloads from the Microsoft Update Catalog, and vetted each file on its own. The sources do not say whether the later design keeps that path.

**Per-file evidence.** Windows 11 and Server patches are cumulative now. A month is roughly one Latest Cumulative Update per OS version. Add a Servicing Stack Update where one is separate, a `.NET` cumulative update and the MSRT. The file count is small, and each file gets the checks in the matrix.

**What is fixed.** The MSRC Security Update Guide API maps each KB to its CVEs. The real answer to "what is still vulnerable" comes from Tenable and SCC. They run on Windows reference builds, patched from the candidate content before it crosses. Tenable is the authority.

**Deploying.** Ansible (`win_hotfix` or `win_package`) plus DISM offline servicing of install images, so freshly built machines come up already patched.

**Other notes.**

- **Windows 10 needs ESU (first design only).** The later scope lists Windows 11. If a target still runs Windows 10, ESU updates are in the Catalog. They install only on devices with an ESU key activated. Track ESU licensing as a dependency.
- **SBOMs.** A KB patch SBOM has little value, and Microsoft publishes none. For built Windows systems, run cdxgen in OS mode on the reference build to get an inventory (an OBOM). Tenable stays authoritative, because CPE matching of Windows components in SBOM tools is weak.
- **MDT is retired.** If Windows PXE builds use MDT, plan a replacement: WDS with DISM-serviced images, MECM OSD if licensed, or a commercial imaging tool.

## Network devices

This section comes from the first design. The later design and the lab did not cover network gear. Page [12](12-network-automation.md) holds that design.

Grype and Trivy cannot see inside vendor firmware. For network gear, the "know before you deploy" answer comes from **vendor advisories checked against the exact version**.

| Vendor | Advisory source | Automatable |
|---|---|---|
| Cisco (IOS-XE, NX-OS, ASA, FTD) | The PSIRT openVuln API, queried by product and version. Cisco Software Checker. | Yes, with an API key on the DMZ side |
| Juniper | Juniper Security Advisories (JSA) | Partly, by feed or scrape |
| Palo Alto | security.paloaltonetworks.com, in CSAF | Yes |

The pipeline writes an **advisory assessment**. An example is "version X is affected by advisories A, B and C, and is fixed in Y". It feeds the same policy as CVEs, so a critical advisory goes to the approver.

ClamAV costs little and is worth running on firmware, but expect low value.

**Optional deep inspection.** Firmware tools such as EMBA can unpack some images and produce an SBOM, but they are heavy and results vary. Treat this as a future "best" item, not a baseline control.

## VMware

- Download by hand from the Broadcom support portal, and record the SHA-256 shown there. The Broadcom download token applies only to automated depot access, such as vLCM or UMDS pulling over the internet. Manual downloads do not need it.
- **vSphere 6.7 and 7 are past general support.** 6.7 ended in October 2022 and 7.0 on October 2, 2025. No new patches come without an extended support contract. The catalog flags both. Record it as an accepted risk until the upgrade, because it is a program risk, not a pipeline problem.

## Open-source binaries

- Download from an allowlisted URL, verify whichever checksum and signature the project publishes, and unpack into an isolated directory before the checks in the matrix.
- Use Trivy's licence check, or `grant` on the Syft SBOM, for the licence scan.
- If the project publishes nothing, the policy flags **unverifiable provenance**, and the item goes to the approver. See page [05](05-approval-and-findings.md).

## Open-source software built from source

Zeek is an example. Build inside the vetting enclave, from trusted inputs only.

```mermaid
flowchart LR
    SRC["Upstream source tarball<br/>and signature"] --> IN["Catalog and vetting<br/>signature check, secret scan,<br/>cdxgen source SBOM, optional SAST"]
    IN --> TS["Trusted source mirror<br/>in GitLab"]
    TS --> BLD["Hermetic build<br/>runner in the vetting enclave<br/>no internet, dependencies from the approved store only"]
    BLD --> ART["RPM or container"]
    BLD --> PROV["SLSA provenance"]
    ART --> V2["Standard vetting<br/>Syft, Grype, Trivy, AV"]
    PROV --> V2
    V2 --> GATE{{"Policy and approver"}}
    GATE --> AS["Approved store"]
```

- The source tarball goes through the catalog first. Build dependencies come only from the approved store, so the build fails if it needs something not approved. That is the point: a hermetic build catches hidden dependencies.
- Produce SLSA provenance. It records what was built, from which source digest, on which runner and with which inputs. Sign the RPM with an internal GPG key and the provenance with cosign.
- Aim for SLSA Build Level 2 at first: a hosted build and signed provenance. Aim for Level 3 later, with hardened, isolated builders.

## Scanner feeds

Scanner databases, antivirus signatures and Tenable plugins cross on a weekly cadence. They have no pin, so they are never skipped. They are a drop of their own, so a bad raw file cannot hold them back. Vetting uses the newest feed drop whose items passed, so no database is fetched from the internet.

## The drop and the intake

A [drop](../06-reference/glossary.md#drop) is what one acquire job sends the vetting enclave for one kind of content. It is a folder named `drop-<yyyymmdd>-<pipeline number>-<kind>`.

```text
drop-20261124-57-rpm/
  content/<kind>/...        the vendor files, already checked in the DMZ
  records/<kind>/...json    one acquisition record per file or image
  evidence/<kind>/<name>/   the vendor evidence that was checked
  SHA256SUMS                the closed list of every file, uploaded last
```

**There are six kinds.** They are images (`oci`), RPMs (`rpm`), raw files (`raw`), vendor feeds (`feed`), OpenShift content (`ocp`) and the DMZ catalog (`catalog`).

`SHA256SUMS` does two jobs. It [seals](../06-reference/glossary.md#seal) the drop, because the intake ignores a drop until the file is there. It is also the closed list, because a file it does not name rejects the drop. Nothing can be slipped in after the seal.

### Each kind seals its own drop

Two all-or-nothing rules protect different things.

| | Completeness rule | Integrity rule |
|---|---|---|
| **Where** | The DMZ, at the seal | The intake job |
| **The rule** | Seal only if every acquire job passed | Load the whole drop or none of it |
| **What it protects** | That a drop holds everything the catalog asked for | That nothing tampered with, partial or swapped is ever loaded |
| **Is it security?** | No. It is an operating choice. | Yes. It is the boundary check at the one place the DMZ touches the vetting enclave. |

**Keep the integrity rule.** A drop that fails any check must never be partly loaded. Vetting finds content only through a drop's index, so a half-loaded drop could pass for a whole one.

**Drop the completeness rule.** With it, a problem in one job stops the whole run's drop. The OpenShift job needs things the others do not. These are Red Hat's registry, a Red Hat credential that can be revoked, and oc-mirror itself.

A Red Hat registry outage would stop everything under the old rule. So would a revoked credential or an oc-mirror bug. That includes RPM patches and the scanner feeds. The real risk is the feeds, because an unrelated vendor outage would hold back the databases that vetting relies on.

The design therefore gives **one drop per kind**, and each acquire job seals its own. A Red Hat outage stops only the OpenShift drop, and the integrity rule is unchanged.

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    oci["acquire oci"] --> s1["seal oci"]
    rpm["acquire rpm"] --> s2["seal rpm"]
    raw["acquire raw"] --> s3["seal raw"]
    ocp["acquire ocp"] --> s4["seal ocp"]
    feed["acquire feed"] --> s5["seal feed"]
  end
  s1 -->|"drop oci"| in["intake"]
  s2 -->|"drop rpm"| in
  s3 -->|"drop raw"| in
  s4 -->|"drop ocp, failed, not sealed"| in
  s5 -->|"drop feed"| in
  in --> job["intake job<br/>each drop on its own,<br/>still all or nothing"]
```

[Page 14](14-from-the-internet-to-the-approved-store.md) records this decision in full and follows a drop from the internet to the approved store.

One drop per kind matches the weekly feed run and the monthly content transfer, which were already separate. A pin counts as sent when its own drop is sealed. Three options were rejected:

- One drop per run, sealed only if every part passes. It has the widest blast radius.
- One drop of what passed. A failed job may already have uploaded files, so the integrity rule rejects the drop for an unlisted file.
- One drop for the core kinds and one for OpenShift. It is the chosen option plus special cases.

The costs are differences, not drawbacks. A run makes several drops, so the ledger holds several records. A catalog change that touches two kinds may arrive in two drops. See [From the intake to the bundle](#from-the-intake-to-the-bundle). The 25 GiB size budget applies to each drop, and the catalog drop skips it.

### Only what changed is sent

Every catalog entry is an exact pin, so "did it change?" means "has this pin been sent?". The DMZ keeps a **ledger of sent pins** in its GitLab, one file for each sealed drop.

- A job reads the ledger first and skips pins already sent, before any download, so a kind with nothing new sends no drop.
- A job writes the ledger only after its drop is sealed. If the write fails, the next run sends those pins again, which is a duplicate and never a loss.
- The ledger can only make the DMZ send less. The vetting enclave checks every file whatever the ledger says, so a changed ledger cannot let content in.
- Feeds have no pin, so a feed drop crosses on every run.
- A `RESEND` setting sends named entries again, or all of them, and ignores the ledger. Use it when the vetting side reports that a drop was rejected or lost. Nothing else tells the DMZ.
- A merge to the catalog starts a run, and a change to one entry sends only that entry. A nightly run stays as a safety net.
- A large archive, such as an OpenShift mirror, changes its bytes on every run. Quarantine cannot share it between drops, so a resend adds the full size again.

### What the intake job checks

An intake job inside the vetting enclave, which the DMZ cannot reach, checks each pushed drop against its hash list. Any problem rejects the **whole** drop:

- a file whose hash does not match, a listed file that is missing, or a file the list does not name;
- a file that arrived after `SHA256SUMS`;
- records that do not cover the content, so there is no trail back to the vendor;
- an upload from an address that is not the acquire host, taken from the gateway's own log and never from the drop;
- a file that does not match an extra digest its record carries, or a record with a digest value the job cannot use.

**Records may carry extra digests.** The record for an RPM, raw or evidence file keeps its required SHA-256 `digest`. It may also hold `digests`, with `sha384` or `sha512` values. A catalog setting picks which ones the DMZ writes, and the default is none. Each later check verifies every digest it finds and fails closed on a name it does not know. Why: a stronger hash can be added without breaking a single record we already hold. Image and OpenShift records stay SHA-256, because vendors name those bytes by OCI digest.

A drop that passes is loaded into quarantine repositories, keyed by SHA-256. Only vetting reads them. Every drop gets a record in a ledger, loaded or rejected. The job loads from its own checked copy. It writes each drop's index last, so a half-finished load is never taken for a loaded drop. A fault such as a network error is no verdict. The job fails, writes no record and retries next run.

The vetting side cleans up the intake, because the DMZ can only add files. The record is always written before anything is deleted.

| Drop state | What happens |
|---|---|
| Loaded | Deleted at once, because quarantine holds every byte. |
| Rejected | Kept 7 days so a person can look. Its record keeps the reasons for good. |
| Unsealed | Deleted 24 hours after its newest file. A healthy drop seals within minutes, and a short window limits what a broken DMZ can pile up. |

The intake refuses a re-upload. A failed kind can leave an incomplete drop with no `SHA256SUMS`, and the next run uses a new drop ID. In production, keep rejected drops longer under the incident process.

**Records are the trail from a file back to its vendor.** The lab keeps their CI artifacts for 60 days. In production, keep them at least 1 year, somewhere that outlasts CI artifacts, such as the bundles project.

### The catalog crosses as a drop

The catalog is maintained in the DMZ, because the acquire pipeline needs it. The enclave keeps its own reviewed copy and rejects anything not in it. So the DMZ catalog travels in as a drop of its own.

- It is one git bundle with full history. The enclave needs the history to check that each new commit descends from the last one it imported.
- Its pin is the tree of the `catalog/` folder, not the commit. A commit that changes only files outside it sends nothing. The ledger skips only the newest catalog drop's tree, so a revert to an earlier tree crosses again.
- A job in the enclave puts the bundle's catalog on a branch and opens a merge request. Its token cannot merge, so a person reads the diff and merges. Any edit made only in the enclave shows in that diff.
- A file at the repository root records the last imported DMZ commit. A missing file means a first import. A malformed one is refused.
- The new commit must descend from that baseline, or the import is refused and a person decides. So an older catalog cannot undo a newer one.
- The enclave's catalog checks never run the DMZ's own tools on an import branch. They run the reviewed tools from `main` against the branch's entries. Otherwise a tampered DMZ catalog could run code before a person reads it.
- Catalog drops are not vetted. The merge request is their review.

## From the intake to the bundle

```mermaid
flowchart LR
  subgraph DMZ["DMZ"]
    cat["Catalog"]
    led["Ledger of sent pins"]
    subgraph jobs["Acquire jobs, each seals its own drop"]
      oci["oci"]
      rpm["rpm"]
      raw["raw"]
      feed["feed<br/>every run"]
      ocp["ocp"]
      ctl["catalog<br/>new tree only"]
    end
    cat -->|"merge or nightly"| jobs
    led -.->|"skip sent pins"| jobs
    jobs -.->|"record pins after seal"| led
  end

  subgraph VS["Vetting enclave"]
    in["Intake<br/>write-only for the DMZ"]
    log["Intake logger"]
    job["Intake job<br/>each drop all or nothing"]
    cimp["Catalog import job"]
    vcat["Enclave catalog<br/>import MR, a person merges"]
    dl["Drops ledger"]
    q["Quarantine"]
    vet["Vetting<br/>re-check, scan,<br/>catalog match, record"]
    prom["Promote<br/>a person approves where policy says"]
    ap["Approved store<br/>write-once"]
    bun["Bundle build<br/>manifest to lock file"]
    in --> log
    in --> job
    job -->|"loaded"| q
    job --> dl
    dl --> cimp --> vcat
    q --> vet --> prom --> ap --> bun
  end

  subgraph T["Target"]
    media["Media"]
    imp["Import station"]
    pil["Hosts patch natively"]
    media --> imp --> pil
  end

  jobs -->|"one drop per kind"| in
  bun --> media
```

**Trust along the path.** The DMZ and quarantine are not trusted, and vetting repeats every DMZ check. Only the [write-once](../06-reference/glossary.md#write-once) approved store is trusted. A hash, once approved, always names the same bytes. Page [02](02-architecture.md#why-acquiring-and-vetting-are-separate-zones) gives the reasons, and page [08](08-signing-and-keys.md) covers the keys.

**Rules for what happens after the intake**

- **The DMZ's evidence travels in the drop.** Image and RPM drops carry the vendor evidence they checked. The cosign signature is fetched right after the check. The enclave verifies it offline against the pinned key.
- **Keyless signatures cannot be checked offline yet.** Many projects, such as Syft and Grype, sign keyless with Sigstore. Their images carry only the index manifest. Vetting reports that no offline check was possible and checks them by hash. This fits the trust work in Phase 2.
- **A drop sent before the evidence feature has none.** Vetting marks its images and RPMs as not checkable until they are resent.
- **Vetting matches each item against the catalog, one by one.** A drop never holds "everything for a commit", so a drop with part of a commit is fine. An item the catalog does not name is rejected, and the rest of the drop is judged on its own. **Promotion may move only items that passed.**
- **A drop waits while a catalog import is in review.** The wait is at most 7 days, and only drops with an item that the change could affect wait. If the change is unknown, every item counts. A catalog change then cannot falsely reject the new product's files. A manual re-vet never waits.
- **OpenShift is matched at the operator level.** Vetting flags an image that no pin reaches. Promotion then stops and names it. The lab only counts such images, so its OpenShift pass is weaker than an image or RPM pass ([#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95)).
- **Promotion treats "already approved" as done.** A resend can bring back a file that is already approved. If the same hash is approved, promotion records that and removes the quarantine copy. A different hash at the same path is still an error.
- **The bundle builder resolves by hash, never by drop.** That makes split arrivals safe. If an entry has no approved content yet, the build fails and names the missing product. That is the expected signal that a kind has not crossed yet, not a fault.
- **Vetting can start on a loaded drop, and when the enclave's catalog merges.** An hourly schedule stays as the backstop. Each kind is vetted on its own, so the feed drop need not wait on a large OpenShift archive.

## What the lab built

**Built.**

- The catalog is the intake list. Each reviewed entry pins an exact version or digest, with the vendor's check. A floating source fails validation. The one exception is a raw URL that has a written reason. See [the control plane](../03-as-built/01-control-plane.md).
- Images by digest with signature checks, RPMs by key fingerprint, OpenShift content by oc-mirror, raw files and scanner feeds. See [DMZ acquire](../03-as-built/02-dmz-acquire.md).
- One drop per kind, with the ledger of sent pins, `RESEND` and the catalog drop. The integrity rule is unchanged. See [crossing 1 and the intake](../03-as-built/03-crossing-1-and-intake.md).
- Vendor evidence travels in the drop and is re-checked in the enclave. Vetting matches each item against the catalog. See [vetting](../03-as-built/04-vetting-recheck.md).
- The OpenShift route. The enclave mirrors again from the approved registry, and a spike proved it works. A target then loads it with no internet. See [bundle build](../03-as-built/08-bundle-build.md) and [pilots and Gate 1](../03-as-built/09-pilots-and-gate-1.md).

**Changed while building.**

- RHEL content is a pinned RPM subset, with no Satellite and no `reposync` of every version. A whole-repo snapshot works. It took 1,121 packages and 4.1 GiB for AlmaLinux 10.3 BaseOS, and it is off in the nightly run. Full reposync stays commented out in the catalog, at 26 GiB for AlmaLinux 10 and 24 GiB for EPEL 10. A target serves RPM trees as raw files, so the vendor's errata survive.
- The lab acquires with GitLab and a runner in the DMZ, not a WSUS or a Broadcom depot.
- OpenShift is re-mirrored inside the vetting enclave, from the approved registry.

**A lab limit.** Bundle repositories carry no module data, so RHEL 8 and 9 module streams are unproven. The lab has no RHEL 8 or 9 host and no room for one. The design is in [module data for RHEL 8 and 9](#module-data-for-rhel-8-and-9), and issue [#240](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/240) tracks it.

**Planned for Phase 2 or 3.** Own-built software joins in Phase 3, as internal builds. Signed vetting attestations are Phase 2.

**Not built, and in no phase.** Windows and VMware content, network firmware, Helm charts and Kubernetes manifests. Also the Python and Ansible package path, host-scanned reference builds and the manual ingest workstation. The Windows, VMware and network sections above are design only. See [lab versus production](../03-as-built/11-lab-vs-production.md) and the [phase 1 overview](../07-roadmap/01-phases-and-gates.md).
