# Glossary: acronyms, tools and project terms

Short forms, tools and special words used across the set. It is for teammates who know the basics but are new to some of these tools. Other pages link here the first time they use a term.

[Acronyms](#acronyms) is a table. [Tools](#tools) says what each tool is, what it does in general, and what it does in this project. [Project terms](#project-terms) covers words this project uses in its own way.

A tool marked "design only" is named in the design but not built in the lab. "Planned" means a later phase is meant to add it.

## Acronyms

Common short forms such as URL, API, HTTP, SSH, TLS, DNS, JSON and YAML are not listed. Most rows below come from the lab. Rows about vendors, Windows and network gear come from the design.

| Short form | Long form | Meaning here |
|---|---|---|
| ACL | Access control list | A list of who may reach what. |
| AES | Advanced Encryption Standard | A symmetric cipher. CNSA 2.0 asks for AES-256 wherever data is encrypted. The chain itself encrypts nothing at rest. |
| ALSA | AlmaLinux Security Advisory | The ID of an AlmaLinux errata notice. A pilot host patches by one, for example ALSA-2026:100744. |
| ASA | Adaptive Security Appliance | A Cisco firewall product. It is one kind of vendor file in the design. |
| ASCII | American Standard Code for Information Interchange | Plain text with no special characters. |
| AVC | Access vector cache | An SELinux denial message. The lab checks that a store move caused none. |
| CAB | Cabinet file | A Microsoft archive format, used for Windows update metadata. |
| CBOM | Cryptographic bill of materials | A list of the algorithms, keys and crypto libraries inside an artifact. CycloneDX 1.6 defines one. Planned for Phase 3 (P2-F9-S4). |
| CDN | Content delivery network | A vendor's download network. One dropped CDN read once failed an acquire job. |
| CNSA 2.0 | An algorithm suite, known by its short name | The strictest common algorithm suite customers ask for: ML-KEM-1024, ML-DSA-87, LMS or XMSS, AES-256 and SHA-384 or SHA-512. See [page 15](../02-design/15-pqc-readiness-example.md). |
| CPE | Common Platform Enumeration | A naming scheme that scanners use to match a product to a vulnerability. |
| CRB | CodeReady Builder | An AlmaLinux and RHEL repository for developer packages. The catalog pins a few packages from it. |
| CRC | Cyclic redundancy check | A quick check for damaged data. |
| CRLF | Carriage return and line feed | The Windows line ending. Wrong line endings in lab copies are tracked in issue 72. |
| CSAF | Common Security Advisory Framework | A machine-readable format for vendor security advisories. |
| CSR | Certificate signing request | A request a host makes to get a certificate signed by a CA. |
| CVE | Common Vulnerabilities and Exposures | The public ID of one known vulnerability. |
| CVRF | Common Vulnerability Reporting Framework | A Microsoft advisory format. |
| DISM | Deployment Image Servicing and Management | A Windows tool that adds updates to install images. Design only. |
| DMZ | (used as a name) | The internet-facing zone where content is first fetched and sealed. It is not trusted and holds no keys. |
| DSA | Digital Signature Algorithm | A signature algorithm. |
| DSSE | Dead Simple Signing Envelope | The wrapper that carries a signed attestation. Planned for Phase 2. |
| DTA | Data Transfer Agent | The person allowed to move data onto the higher-sensitivity side. Design only. |
| ECDSA | Elliptic Curve Digital Signature Algorithm | A signature algorithm. The design uses the P-384 curve, with ML-DSA-87 beside it from Phase 2. |
| EICAR | European Institute for Computer Antivirus Research | Its test file is a harmless string that every scanner treats as a virus. The catalog refuses it as a scan exception. |
| EMBA | Embedded Analyzer | A firmware analysis tool. A possible future extra, not part of the baseline. |
| EPEL | Extra Packages for Enterprise Linux | A community repository of extra RPMs. The catalog pins some of them. |
| EPSS | Exploit Prediction Scoring System | A score for how likely a CVE is to be exploited soon. |
| ESU | Extended Security Updates | Paid updates for a Windows version past its normal support. |
| EVR | Epoch, version and release | The version part of an RPM name. |
| FIPS | Federal Information Processing Standards | A set of standards for cryptography. A FIPS-mode host needs a validated base image. |
| FMC | Firewall Management Center | A Cisco console for its firewalls. Design only. |
| FTD | Firepower Threat Defense | Cisco firewall software. Design only. |
| GNU | GNU's Not Unix | The project behind many Linux tools, such as GPG and GRUB. |
| GPG | GNU Privacy Guard | The tool that checks RPM and file signatures. See [GPG](#gpg) under Tools. |
| GPL | GNU General Public License | A common open-source licence. |
| GRUB | Grand Unified Bootloader | The boot menu on Linux hosts. A bootc host lists both images there, so you can pick the older one. |
| HSM | Hardware security module | A device that holds signing keys and never lets them out. Planned for Phase 2. |
| IDMS | ImageDigestMirrorSet | An OpenShift setting that sends image pulls by digest to a mirror registry. |
| IMA | Integrity Measurement Architecture | A Linux feature. Here it is also the name of a signature tag in an RPM header. |
| IOS | Internetwork Operating System | Cisco's network operating system, in forms such as IOS-XE. A design vendor file. |
| ISC | ImageSetConfiguration | The oc-mirror file that lists what to mirror. The bundle job builds it from the catalog. |
| ISE | Identity Services Engine | A Cisco network access control product. Design only. |
| ISO | International Organization for Standardization | Here it means an ISO disk image, such as a boot image. |
| ISSM | Information system security manager | The person who owns security for a system. |
| ISSO | Information system security officer | The person who accepts security checks for a system. |
| ITMS | ImageTagMirrorSet | An OpenShift setting that sends image pulls by tag to a mirror registry. |
| JSA | Juniper Security Advisories | Juniper's security notices. |
| JWT | JSON Web Token | A signed token that carries identity claims. |
| KEV | Known Exploited Vulnerabilities | A public list of CVEs that attackers already use. |
| KICS | Keeping Infrastructure as Code Secure | A scanner for misconfigurations in infrastructure code. Design only. |
| KEM | Key encapsulation mechanism | A way for two sides to agree a shared secret key. ML-KEM is the post-quantum one. |
| LCU | Latest cumulative update | The monthly Windows patch bundle. |
| LMS | Leighton-Micali Signature | A stateful hash-based signature scheme that resists quantum attacks. Each key signs a fixed number of times, and reusing a one-time key breaks it. Best for firmware. |
| LVFS | Linux Vendor Firmware Service | A firmware update service. The acquire host's firmware timer may call it. |
| MAC | Media access control | The hardware address of a network card. The PXE server finds a host by its MAC. |
| MDT | Microsoft Deployment Toolkit | A retired Windows imaging tool. |
| MECM | Microsoft Endpoint Configuration Manager | A Microsoft tool for deploying Windows. Design only. |
| MFA | Multi-factor authentication | Sign-in with more than a password. Some vendor portals require it. |
| MIME | Multipurpose Internet Mail Extensions | The labels that say what type a file is. |
| ML-DSA | Module-Lattice-Based Digital Signature Algorithm | The main post-quantum signature standard, FIPS 204. ML-DSA-87 is its strongest set and the one CNSA 2.0 asks for. Phase 2 adds it beside ECDSA P-384. |
| ML-KEM | Module-Lattice-Based Key-Encapsulation Mechanism | The post-quantum key agreement standard, FIPS 203. ML-KEM-1024 is the set CNSA 2.0 asks for. TLS defaults use ML-KEM-768 in a hybrid. |
| MSRC | Microsoft Security Response Center | Microsoft's source of security advisories. |
| MSRT | Malicious Software Removal Tool | A monthly Microsoft scan tool. |
| MSU | Microsoft Update Standalone Package | A Windows patch file. |
| MVP | Minimum viable product | The smallest slice worth having. Win 1 in the small-wins path is one. |
| NAT | Network address translation | How the lab's Default Switch shares one internet link. |
| NEVRA | Name, epoch, version, release and architecture | The full identity of an RPM. Vetting reads it from the package's own signed header. |
| NIC | Network interface card | A network adapter. An isolated lab host has only one. |
| NSO | Network Services Orchestrator | A Cisco tool for network automation. The design leaves it out. |
| NTFS | New Technology File System | The Windows file system. |
| NVD | National Vulnerability Database | The public database that scores and describes CVEs. |
| OBOM | Operations bill of materials | An inventory of an installed OS: its packages, apps and services. |
| OCI | Open Container Initiative | The standard for container images and registries. OCI content is stored by digest. |
| OCP | OpenShift Container Platform | Red Hat's Kubernetes platform. A catalog entry for it uses the `ocp` ecosystem. See [OpenShift](#openshift). |
| OIDC | OpenID Connect | A sign-in standard built on OAuth. |
| OOM | Out of memory | The kernel kills a process that uses too much. The scan reports this as `NO_MEMORY`, never as a verdict on a file. |
| OPA | Open Policy Agent | A policy engine. Design only. See [OPA and Conftest](#opa-and-conftest). |
| OPSWAT | OPSWAT MetaDefender | A commercial multi-engine malware scanner. Design only. |
| ORAS | OCI Registry as Storage | A tool that pushes and pulls any file as an OCI artifact. See [ORAS](#oras). |
| OSD | Operating system deployment | The MECM feature that installs Windows. |
| PAN | Palo Alto Networks | A firewall vendor. PAN-OS is its operating system. |
| PAT | Personal access token | A token tied to a user. The acquire host must hold none. |
| PCRE | Perl-compatible regular expression | A pattern format. ClamAV runs these only on files up to 100 MB by default. |
| PKCS | Public-Key Cryptography Standards | A family of key and certificate formats. PKCS#11 is how software talks to an HSM. |
| PKI | Public key infrastructure | The CA and certificates that let hosts trust each other. The lab uses its own CA. |
| POA | Plan of action | The start of POA&M, a list of known gaps and the plan to close each. |
| POAP | Power On Auto Provisioning | A Cisco way to set up a switch at first boot. Design only. |
| POSIX | Portable Operating System Interface | The Unix standard for commands and file behaviour. |
| PQC | Post-quantum cryptography | Algorithms that resist attack by a large quantum computer. See [page 15](../02-design/15-pqc-readiness-example.md). |
| PSIRT | Product Security Incident Response Team | Cisco's security advisory source. |
| PXE | Preboot Execution Environment | Booting a host over the network. See [PXE](#pxe) under Tools. |
| REST | Representational state transfer | The style of most web APIs. |
| RFC | Request for Comments | A numbered internet standard. |
| RHEL | Red Hat Enterprise Linux | The enterprise Linux that production targets run. The lab uses AlmaLinux in its place. |
| RMF | Risk Management Framework | A process for authorizing a system. The control mapping page uses it. |
| RPM | RPM Package Manager | The package format and file type used by RHEL, AlmaLinux and Fedora. |
| RSA | Rivest-Shamir-Adleman | A signature and encryption algorithm. Red Hat signs packages with RSA keys. |
| SARIF | Static Analysis Results Interchange Format | A JSON format for scanner results. |
| SBOM | Software bill of materials | A list of the components inside an artifact. The vetting job writes one in SPDX and CycloneDX. |
| SCC | Security Content Automation Protocol Compliance Checker | A compliance scanner for deployed hosts. Design only. |
| SCSI | Small Computer System Interface | A disk bus. The transfer disk m2 attaches at SCSI controller 0, location 2. |
| SHA | Secure Hash Algorithm | A family of hash functions. SHA-256 is the usual hash here. CNSA 2.0 asks for SHA-384 or SHA-512, which P2-F9-S1 added beside it, behind a setting. |
| SIEM | Security information and event management | A system that collects and alerts on logs. Planned, with no lab build. |
| SLSA | Supply-chain Levels for Software Artifacts | A framework for trusting how an artifact was built. Its Build Track has levels L0 to L3. See [page 13](../02-design/13-slsa-build-levels.md). |
| SLH-DSA | Stateless Hash-Based Digital Signature Algorithm | A post-quantum signature standard, FIPS 205. It keeps no state, but its signatures are large: 7,856 to 49,856 bytes. |
| SNO | Single-node OpenShift | A one-host OpenShift cluster. A stretch item, not built. |
| SOCKS | Socket Secure | A proxy protocol. The rebuild guide uses a SOCKS tunnel to open the GitLab web pages. |
| SPDX | Software Package Data Exchange | One of two standard SBOM formats. |
| SSL | Secure Sockets Layer | The old name for TLS. |
| SSU | Servicing stack update | A Windows update that fixes the update tool itself. |
| STIG | Security Technical Implementation Guide | A hardening checklist for a product. |
| TACACS | Terminal Access Controller Access-Control System | A sign-in protocol for network devices. |
| UBI | Universal Base Image | Red Hat's free base container image. Production job images should use it. |
| UMDS | Update Manager Download Service | A VMware tool that fetches updates over the internet. Not used here. |
| URI | Uniform Resource Identifier | A name for a resource, such as a path. |
| USB | Universal Serial Bus | A common port for drives. |
| UUID | Universally unique identifier | A random ID. |
| VAT | Vulnerability Assessment Tracker | A hardened-container registry's record of vulnerability findings and the reasons given for them. Its images ship with one. |
| VEX | Vulnerability Exploitability eXchange | Statements about whether a CVE really affects a product. |
| VHDX | Virtual Hard Disk, version 2 | A Hyper-V disk file. The transfer media m2 is one. |
| VIB | vSphere Installation Bundle | A VMware package format. |
| VLAN | Virtual local area network | A separate network on shared switches. |
| VLSC | Volume Licensing Service Center | Microsoft's portal for licensed downloads. A person uses it, not a job. |
| VMSA | VMware Security Advisory | VMware's security notice. |
| WAN | Wide area network | A network that spans sites. |
| WDAC | Windows Defender Application Control | A Windows rule for which programs may run. |
| WDS | Windows Deployment Services | Windows network install. The PXE route for Windows hosts. |
| WSUS | Windows Server Update Services | Microsoft's update server. The design keeps it as an option for Windows. |
| XFS | XFS file system | The file system on the transfer disk. Its label is `SC-M2`. |
| XML | Extensible Markup Language | A text format. Repository metadata uses it. |
| XMSS | eXtended Merkle Signature Scheme | A stateful hash-based signature scheme that resists quantum attacks, like LMS. NIST SP 800-208 covers both and requires the state to be kept in hardware. |
| YARA | YARA | A rule language for spotting malware by pattern. Design only. |
| ZTP | Zero-touch provisioning | Setting up a device with no hands-on steps. |

## Tools

Host names are the lab's.

### Ansible

**What it is.** An automation tool from Red Hat. You describe the state you want in YAML playbooks.

**In general.** It connects to hosts over SSH and makes each one match the playbook. Running it twice changes nothing the second time.

**Here.** Ansible runs from the PXE VM through `lab/run-tools.sh`, in a tools container. It builds and configures every host. It also runs the check playbooks, the files that end in `_checks.yml`, which prove each claim in the as-built pages. The bootc-airgap roles come first and this repo's inventory comes second.

### AlmaLinux

**What it is.** A free Linux distribution built to match RHEL.

**In general.** It lets you run the same packages and tools as RHEL without a subscription.

**Here.** AlmaLinux 10.2 stands in for RHEL 10.2 on the lab hosts, and AlmaLinux 10.3 is the pilot and job-image base. A move to RHEL changes the base image and the boot ISO only.

### bootc

**What it is.** A tool that runs an operating system as a container image, called image mode.

**In general.** A host boots a whole OS image and upgrades by switching to a new one. `bootc rollback` returns to the old one.

**Here.** Every lab host except tgta-pilot01 installs `bootc/server:stable` from the PXE VM's registry. The pilot tgta-pilot02 moves to the vendor AlmaLinux bootc image in target A's registry. It follows `:stable`, upgrades with `bootc upgrade` and rolls back with `bootc rollback`.

### Caddy

**What it is.** A web server and reverse proxy.

**In general.** It sits in front of another service. It decides which requests pass and handles TLS.

**Here.** Caddy 2.11.9 runs as two digest-pinned Quadlet services on vet-store01. `caddy-intake` on port 8443 is the DMZ's only way in. It passes a request only if the method is `PUT`, the path matches, the login passes and the body fits. `caddy-nexus` refuses DMZ addresses. Target A's store also sits behind Caddy.

### chrony

**What it is.** A time-sync service for Linux.

**In general.** It keeps a host's clock close to a time source.

**Here.** The prep play for the bootc pilot writes chrony settings. The health check expects every host's clock to be within 30 seconds of the PXE VM's.

### ClamAV

**What it is.** An open-source antivirus scanner.

**In general.** It compares files with a database of known malware signatures. `clamscan` is the command-line scanner. `sigtool` inspects a database file.

**Here.** The vetting job scans every file, package and image layer with ClamAV 1.4.6, in the `vet-tools` job image. The database arrives through the chain as a feed drop, and `sigtool` checks it. A database more than 14 days old sends every analysed item to a person. A scan limit gives a `not-checkable` verdict, not a pass.

### cosign

**What it is.** A command-line tool from the Sigstore project that signs and verifies container images and other files.

**In general.** A vendor signs an image with a private key. Anyone with the matching public key can check the signature.

**Here.** Where the vendor signs, the acquire job checks its cosign signature against a pinned key. It does this before it downloads an image. The lab itself signs nothing yet. In Phase 2, the design uses cosign to sign records and bundles.

### dnf

**What it is.** The package manager on RHEL and AlmaLinux. It installs and updates RPM packages.

**In general.** It reads repository metadata, picks the packages to install and checks their signatures.

**Here.** The acquire job runs `dnf download` in the `acquire-tools` image. The bundle build uses dnf to read each repository, and to prove every package installs from the bundle alone. The pilot tgta-pilot01 patches with plain dnf by advisory, with `gpgcheck=1`.

### firewalld

**What it is.** The Linux host firewall service.

**In general.** It groups rules into zones and applies them with nftables.

**Here.** The lab uses one flat private switch, so firewalld on each host accepts its own zone and the management address. It refuses the other zones, except two named flows from acquire01. This was proven live on 2026-11-28.

### GitHub

**What it is.** A hosting service for Git repositories, with pull requests and CI workflows.

**In general.** Teams use it to store code, review changes and run automatic checks.

**Here.** The project's repository is on GitHub, and its CI runs the catalog checks on every change. The free plan can't protect `main` on a private repo. "CI passes first" is a convention for the DMZ catalog.

### GitLab

**What it is.** A web service that hosts Git repositories, merge requests and CI pipelines.

**In general.** People review a change in a merge request. A pipeline then runs jobs that check it.

**Here.** GitLab Community Edition 19.6.1 runs on two hosts. dmz-git01 holds the DMZ's catalog copy, the `acquire` project and the `renovate` project. vet-git01 holds the `catalog`, `manifests`, `bundles`, `release`, `intake` and `vetting` projects. This edition has no required approvers, so "only Maintainers merge" stands in.

### GitLab Runner

**What it is.** The program that runs a GitLab project's CI jobs.

**In general.** It picks up a job, runs it in a shell or a container, and reports back.

**Here.** On acquire01 the runner runs rootless as the user `gitlab-runner`, from a Quadlet unit. Each job gets a fresh container from the `acquire-tools` image, and nothing is pulled at job time. vet-git01 has a runner of its own. It uses Podman with images pinned by digest.

### GPG

**What it is.** GNU Privacy Guard, the standard open-source tool for signing and encrypting with key pairs.

**In general.** A vendor signs a package or a file. You check it with the vendor's public key.

**Here.** The catalog pins each vendor key by its fingerprint. The acquire job checks every RPM against it. On pilots, the key is checked against the catalog's pin before dnf imports it. Then `gpgcheck=1` makes dnf verify every package.

### gitleaks

**What it is.** A scanner that looks for secrets such as passwords and tokens in files and Git history.

**In general.** It matches known secret patterns, and flags a match before it is shared.

**Here.** `lab/tools/secret_scan/` runs gitleaks, pinned by digest, in a container with no network. It must print `SCAN CLEAN` before a lab snapshot is committed. It runs beside a search for every lab secret value.

### Grype

**What it is.** A vulnerability scanner for container images and packages, from Anchore.

**In general.** It reads a package list and matches it against a vulnerability database.

**Here.** The vetting job scans each image platform and RPM with Grype, in a network-free namespace. The database arrives through the chain as a feed drop. A scan reports and never decides, so a finding alone can't reject a file.

### Hyper-V

**What it is.** The virtual machine host that ships with Windows.

**In general.** It runs several virtual machines on one PC, with virtual switches and disks.

**Here.** The whole lab is eight Hyper-V VMs on one Windows PC. PowerShell scripts in `lab/hyperv/` create each VM, start and stop the lab, and move the transfer disk. Ansible can't drive Hyper-V, so these run on Windows.

### Kickstart

**What it is.** An answer file for the Anaconda installer on RHEL and AlmaLinux.

**In general.** It lets an install run with no one at the keyboard.

**Here.** The PXE VM serves a Kickstart file to each registered host. A blank VM then installs `bootc/server:stable`, or for tgta-pilot01 a plain AlmaLinux 10.3, with no input.

### manifest bot

**What it is.** A script written for this project, `bin/propose_locks.py`, in the `release` project on vet-git01.

**In general.** A bot does a routine job and leaves the decision to a person.

**Here.** It resolves each target's manifest against the reviewed catalog, the approved index and the vetting records. When a lock should change, it pushes a branch named `manifest-bot/<target>` to `manifests`. It opens one merge request and never merges.

### Mermaid

**What it is.** A text-based way to draw diagrams.

**In general.** You write a few lines of text and the page shows a picture. GitHub and GitLab both draw it.

**Here.** The diagrams in these pages are Mermaid code. A reviewer can read and change one like any other line of text.

### Nexus Repository

**What it is.** A store for build artifacts, made by Sonatype.

**In general.** It holds hosted repositories of raw files and container images, with accounts and cleanup rules.

**Here.** Nexus Community Edition 3.98.3 runs on vet-store01, and a second one on tgta-import01 is target A's store. On vet-store01 the repositories are `intake-raw`, `intake-log`, `quarantine-raw`, `quarantine-docker`, `approved-raw` and `approved-docker`. Nexus publishes no host port, and Caddy fronts it. The edition has no move, so jobs copy, read back and then delete. Nexus must send telemetry, so a [Squid](#squid) proxy lets it reach two Sonatype hosts.

### nftables

**What it is.** The Linux packet filter that firewalld uses underneath.

**In general.** It holds the rules that allow or drop network traffic.

**Here.** A second nftables table covers the ports that Podman publishes. Firewalld rules alone don't reach those ports.

### nginx

**What it is.** A web server.

**In general.** It serves web pages and proxies requests.

**Here.** It is not part of the chain. It is the test package that the dnf pilot patches: tgta-pilot01 starts with three old nginx builds. The patch moves them to newer ones.

### oc-mirror

**What it is.** A Red Hat tool that copies OpenShift release images, operator images and operator catalogs.

**In general.** It builds a mirror that a disconnected cluster can install from. It can mirror to disk, and load from disk into a registry.

**Here.** The `acquire-ocp` job in the DMZ mirrors the pinned operator catalog to disk. The bundle build mirrors the archive again from the approved registry and checks it against the lock. On target A, the `ocp-load` command runs oc-mirror from disk to a registry on the import station. It checks every image by digest.

### OpenShift

**What it is.** Red Hat's Kubernetes platform. It is also called OCP.

**In general.** It runs containerized applications on a cluster, and it installs operators from catalogs of images.

**Here.** The lab has no cluster. The project serves the operator images from target A's registry and publishes the cluster files. Those files, an IDMS and a CatalogSource, name only that registry. A cluster owner would apply them.

### PXE

**What it is.** Preboot Execution Environment, a way to start a computer from the network.

**In general.** A new host asks the network for a boot file, and a server answers.

**Here.** The PXE VM `bootc-lab-pxe` (10.77.0.10) serves DHCP, the lab registry and Kickstart files. A blank VM with a registered MAC address installs with no keyboard input. The PXE VM also holds the lab secrets and the Ansible control node.

### Playwright

**What it is.** A tool that drives a headless web browser.

**In general.** It loads a page and takes a screenshot or clicks through it.

**Here.** `lab/tools/screenshots/` uses it with headless Chromium. It takes the same screenshots of both GitLabs and both Nexus stores for each story. It runs on the PXE VM, so passwords never leave it.

### Podman

**What it is.** A tool that runs containers without a background service.

**In general.** It runs the same container images as Docker, and it can run as a normal user.

**Here.** acquire01 runs every job container rootless. Nexus, Caddy and the runner run under Podman as Quadlet units. The container pilot pulls the approved image by digest with Podman. It checks that a pull of an image the bundle lacks fails with "manifest unknown".

### Quadlet

**What it is.** A systemd feature that runs a container from a small unit file.

**In general.** The service starts at boot and restarts on failure, like any systemd service.

**Here.** Nexus, Caddy and the GitLab runner run as digest-pinned Quadlet services. The acquire runner uses a user Quadlet, and it lingers so it starts at boot.

### Renovate

**What it is.** A bot that watches for new releases and proposes updates.

**In general.** It opens a merge request for each new version of a dependency.

**Here.** Renovate runs on the DMZ side only, on acquire01's runner. Each day at 15:00 UTC it looks for newer releases of 13 products. It opens a merge request on the DMZ catalog, edits one file, `catalog/sizing/candidates.yaml`, and never merges. A person merges. The written rule is to wait until a release is 14 days old, unless it is a security fix.

### RHEL

**What it is.** Red Hat Enterprise Linux, the paid enterprise Linux.

**In general.** It comes with a subscription and long vendor support.

**Here.** Production targets run RHEL 8, 9 and 10. The lab uses AlmaLinux 10 in its place. See [AlmaLinux](#almalinux).

### rpm

**What it is.** The command and file format behind RPM packages.

**In general.** `rpm -K` checks a package's signature and digest. `rpm` also reads a package's header.

**Here.** The acquire job checks each RPM's signature. A 2026-11-22 test flipped a byte in the signature tag, and `rpm -K` still passed. So each RPM's sha256 is also matched to the repository metadata.

### Skopeo

**What it is.** A tool that copies and inspects container images between registries.

**In general.** It needs no daemon, and it can keep the exact digest.

**Here.** The import station loads each image into Nexus with `skopeo copy --preserve-digests`, to a staging tag. Pilots check images with `skopeo inspect --no-creds` and compare the digest.

### Squid

**What it is.** A web proxy.

**In general.** It forwards requests for clients, and it can limit where they go.

**Here.** A Squid proxy on the PXE VM lets vet-store01 and tgta-import01 reach two Sonatype telemetry hosts. It allows port 443 and nothing else. Nexus needs this to avoid going read-only. It is a home-lab-only exception, switched off by `lab_telemetry_proxy`.

### Syft

**What it is.** A tool from Anchore that lists what is inside an image or package.

**In general.** It writes a software bill of materials.

**Here.** The vetting job runs Syft with no network on each image platform and RPM that was not rejected. It writes an SBOM in SPDX and in CycloneDX. Grype then scans the list.

### Trivy

**What it is.** A scanner from Aqua Security. It finds vulnerabilities, secrets and misconfigurations.

**In general.** It scans images and files with several modes.

**Here.** Only the secret scan runs, on images. Trivy masks its match, and the job drops the match and code lines anyway. It never counts as vulnerability coverage.

### zstd

**What it is.** A fast compression format and the command that reads it. The name is short for Zstandard.

**In general.** It packs files smaller than gzip does at similar speed. Many newer image layers and repository metadata files use it.

**Here.** Some bootc image layers and repository metadata files are zstd. A container that lacks the `zstd` program can't read them. That gives `NOT_CLOSED` at the import station or `DECOMPRESS_UNSUPPORTED` in the DMZ. The vetting job also unpacks zstd files itself.

### Dependency-Track

**What it is.** A platform that tracks SBOMs and watches them for new vulnerabilities.

**In general.** It holds the SBOM of every component and re-checks them as new CVEs appear.

**Here.** Design only. The lab does not run it. The first design used it for continuous monitoring. Phase 2 or 3 is meant to use signed recall lists of withdrawn hashes instead.

### DefectDojo

**What it is.** A vulnerability management tool that collects findings from scanners.

**In general.** It gives reviewers one place to triage findings.

**Here.** Design only. A reviewer page and git records stand in for it in the lab.

### Iron Bank

**What it is.** A registry of hardened container images. It publishes signatures, SBOMs and findings with each image.

**In general.** A team pulls a base image from it, instead of building one from scratch.

**Here.** Design only. The design prefers its images when one exists, and does not require them. The acquire job would check the cosign signature against a pinned key. It would keep the SBOM and the VAT findings as vendor evidence, beside the project's own scans.

### OPA and Conftest

**What it is.** Open Policy Agent is a policy engine. Conftest runs its rules against files.

**In general.** They turn written rules into pass or fail results.

**Here.** Design only. The lab runs its promotion policy as code in the vetting job instead.

### OpenBao

**What it is.** An open-source fork of [Vault](#vault), a service that holds secrets and signs on request.

**In general.** An app asks it to sign, and the private key never leaves it.

**Here.** Design only. It is an option for software signing keys until a hardware module is in place. The lab does not run it.

### OpenSCAP

**What it is.** A scanner that checks a host against a hardening profile.

**In general.** It reports where a host differs from a STIG or similar baseline.

**Here.** Design only. The design uses it, with Tenable and SCC, to scan reference builds before deploy. The lab does not run it.

### ORAS

**What it is.** A command-line tool for pushing and pulling any file as an OCI artifact.

**In general.** It treats a registry as general storage.

**Here.** Design only. The lab stores raw files in Nexus without it.

### Pulp

**What it is.** An open-source repository manager. It is the content engine inside Satellite.

**In general.** It keeps versioned copies of repositories.

**Here.** Design only. The first design listed it as an alternative. The lab does not use it.

### Satellite

**What it is.** Red Hat Satellite, a tool that manages RHEL content and hosts.

**In general.** It syncs repositories, freezes them as dated content views, and exports them to disconnected sites.

**Here.** Design only. The lab pulls a pinned RPM subset and serves RPM trees as raw files, with no Satellite. The first design's content view, Inter-Satellite Sync and Capsule terms came from it.

### SCC

**What it is.** The Security Content Automation Protocol Compliance Checker. It checks a deployed host against a hardening profile.

**In general.** It reports where a host differs from the baseline it was given.

**Here.** Design only. SCC and [Tenable](#tenable) stay the scanners for deployed hosts. The design adds supply-chain checks before deploy and does not replace them.

### Tenable

**What it is.** A vulnerability scanner for hosts.

**In general.** It scans running systems and reports known flaws.

**Here.** Design only. The design leaves it as the authority for deployed hosts. Supply-chain scans of items before deploy sit beside it.

### Vault

**What it is.** HashiCorp Vault, a service that holds secrets and keys. OpenBao is its open-source fork.

**In general.** An app asks Vault to sign, and the private key never leaves it.

**Here.** Design only. The first design used it for software signing keys, until a hardware module. The lab keeps secrets as files on the PXE VM. The design offers a software vault as an option until a hardware module is in place. See [HSM](#acronyms) in the table above.

## Project terms

These words have a special meaning here, and many were coined while building the lab.

### Approved store

The set of write-once repositories, `approved-raw` and `approved-docker`, on vet-store01. Only promotion writes to it. The bundle build reads only from it. A second upload of the same path is refused.

### Attestation

A signed statement about an artifact, such as "this SBOM describes this digest". Planned for Phase 2. It would use DSSE envelopes signed with cosign. [Provenance](#provenance) is one kind of attestation.

### bootc-airgap

A separate repository, `architecture-bootc-airgap`, that supplies the PXE role, the lab registry, the lab CA and the `bootc/server` image. This repo pins it by commit in `lab/fetch-roles.sh`.

### Bundle

One folder of content for one target. It holds RPM trees, image archives and an OpenShift archive. A hash list, `BUNDLE-MANIFEST`, covers every file. The build works in a `.partial` folder, so a half-built bundle is never mistaken for a whole one.

### Catalog

The reviewed list of approved software, with one YAML file per product in `catalog/entries/`. Each entry names the ecosystem, the exact source and the check the acquire job must pass. Validators fail a floating source or a missing dependency.

### Closure

The proof that a target can install every package with nothing else. The bundle build proves it with dnf. The import station proves it again against the bootc baselines. A failure is `NOT_CLOSED`.

### Crossing

A move of content between zones. Crossing 1 is the one-way push from the DMZ to the write-only intake. Crossing 2 is the move by media from the vetting enclave to a target.

### Crypto agility

The ability to change an algorithm by a setting, not a redesign. Here, signing sits behind one wrapper, the verify policy is a setting, and each record names its digest algorithm. See [page 15](../02-design/15-pqc-readiness-example.md).

### Custody log

The file `custody.jsonl` beside the transfer media. It has one line for each move. Each line holds the hash of the line before it, so a change in the middle shows. It is chained but not signed.

### Digest

A hash that identifies content exactly, such as `sha256:ab12...`. A tag or file name can point to different bytes tomorrow. A digest can't.

### DMZ

See [DMZ](#acronyms) in the Acronyms table. In this project the DMZ is acquire01 and dmz-git01.

### Drop

One folder of checked files, their records and a hash list. The DMZ pushes it to the intake in the vetting enclave. A drop loads whole or is rejected whole. There is one drop per kind, and feeds go on their own.

### Dual signatures

Two independent signatures on one artifact: one classical (ECDSA P-384) and one post-quantum (ML-DSA-87). A verify policy says whether either, both or only the PQC one must pass. Planned for Phase 2 (P2-F9-S2). It is not a composite signature, which binds both into one.

### Ecosystem

The kind of source a catalog entry has: `rpm`, `oci`, `raw` or `ocp`. It decides how the acquire job fetches and checks the file.

### Enclave

An isolated zone. The vetting enclave has no route to the internet. Its one exception is vet-store01's telemetry proxy to two Sonatype hosts. Each target is also isolated.

### Evidence

The vendor's own proof, such as a signature or a digest, that the acquire job checked. The drop's records carry it. The vetting job needs it to pass an image or RPM.

### Fail closed

When a check can't prove something, the answer is no. A drop that doesn't verify loads nothing. Phase 2 extends this to imports that don't verify a signature.

### Feed

A drop kind that holds scanner databases, such as the ClamAV and Grype databases. They arrive through the chain like any other file. See [ClamAV](#clamav) and [Grype](#grype).

### Gate

A proof that must pass before the next phase starts. Gate 1 ends Phase 1: the pilots patch from target A's store with nothing from outside. Gate 2 ends Phase 2: only signed bundles import. Gate 3 ends Phase 3: every Phase 3 feature works, and every build reaches SLSA Build L3. Gates 2 and 3 each start by rebuilding the lab from the docs, then retest everything before them.

A phase gate is written with a capital G. The lowercase gates on [the whole path](../01-overview/02-the-whole-path.md#how-a-file-earns-trust) are different. They are the four checks each file passes, and gate 3 there is vetting.

### Harvest now, decrypt later

An attack that records encrypted data today, to decrypt once a quantum computer exists. It threatens secrets. This chain carries mostly public software, so signatures matter more here.

### Hash list

A file of file hashes, checked in one pass with `sha256sum -c`. A drop has `SHA256SUMS`. A bundle has `BUNDLE-MANIFEST`.

### Hybrid key exchange

A key exchange that runs a classical method and a post-quantum one together, such as X25519MLKEM768. An attacker must break both. TLS and SSH defaults now use one, but it does not meet CNSA 2.0.

### Import station

The host that loads a bundle into a target's store. In the lab it is tgta-import01. `import-bundle` reads the bundle from the media. It is all or nothing, so a bad transfer changes nothing.

### Intake

The vetting enclave's way in for the DMZ. It is a write-only gateway, `caddy-intake`, plus an hourly job. The DMZ can add bytes to one folder. It can't read, list or delete there.

### Lab

The proof of concept: eight Hyper-V VMs on one Windows PC. Some parts are stand-ins for production. See [lab versus production](../03-as-built/11-lab-vs-production.md).

### Ledger

A record of what has crossed. The DMZ keeps a ledger of sent pins in its GitLab, so a run skips what it already sent. The vetting enclave keeps a ledger of drops on the `drops` branch of the `bundles` project. It holds one [record](#record) per drop. A ledger can only make a job send less. It never lets content in.

### Lock

A file that says exactly what a manifest meant on one day. The manifest bot proposes it, and a person merges it. The bundle build takes only what the merged lock names.

### Manifest

A file that lists which catalog entries one target runs, and nothing else. It says what people decided. A lock says what that meant on one day.

### Not yet proven

A label for a step the lab never ran. A runbook marks such a step with the words "Not yet proven" at the start of a block. No step is invented.

### OpenPGP v6

The newest OpenPGP key and signature format. Its key fingerprints are 64 hex digits, not 40, and its key ID is the first 16 of them. Post-quantum OpenPGP signatures build on this format, but that work is still a draft. RHEL 10.1 shows PQC-signed RPMs as a technology preview, not for production. P2-F9-S1 makes the records accept v6 keys.

### Phase

One of the three build stages. Phase 1 is Foundation. Phase 2 is Trust, with signing keys in a hardware module. Phase 3 is Automate. Each phase is usable alone, and a gate proves it.

### Pilot

A target A host that patches from the target's own store, to prove the path works. tgta-pilot01 is the package-mode pilot. tgta-pilot02 is the bootc pilot.

### Pin

An exact version plus the check for it, set by a person in a catalog entry. The check is a GPG fingerprint, a cosign key, a digest or a sha256. A source must never float.

### Promote

To move a file that vetting passed into the approved store. A separate job under its own identity does it by hash. Where policy asks, a person approves first. The job reads each copy back and checks it.

### Provenance

A record of how an artifact was built. It names the output by digest, the builder, the source and the inputs. SLSA calls a signed one build provenance. The bundle carries an unsigned record close to it today. See [page 13](../02-design/13-slsa-build-levels.md).

### Quarantine

The place a drop waits after loading and before vetting. On vet-store01 it is the `quarantine-raw` and `quarantine-docker` repositories. Nothing there is trusted yet.

### Quiet window

A time of day when nobody should change the lab. They are in UTC. They ban changes, merges, installs, plays and check runs, not reads. People keep them, and the system enforces only the bundle build's start rule. Phase 2 work (issue 158) replaces them with enforced controls. The one-shot backlog builds that in Phase 1 (OS-F5-S9).

### Record

A small file that says what was checked and what was found. A drop carries a record for each file it holds. The vetting job writes a record for each file it judges, and the [ledger](#ledger) holds one for each drop. A record is evidence for a person. It is never the reference for a check.

### Roles

The one-shot backlog's [role list](../07-roadmap/02-phase-1-one-shot.md#roles) is the source for role names. Older text used other names for four of them.

| Role | Older names |
|---|---|
| Approver | Security approver |
| Security officer | Security owner. Also "approving authority", where it meant who grants a scan exception. |
| Catalog owner | Supply chain owner |
| Target owner | System owner |

Configuration management writes transfer media for official builds. A target owner writes it for development and incremental test builds.

### Seal

The DMZ seals a drop by uploading its hash list last. It does so only after Nexus's stored hashes match. A drop with no seal is not loaded.

### Stand-in

A lab part that takes the place of a production part, such as AlmaLinux for RHEL. It is fine when it proves the same rule, or when the gap is written down.

### Story ID

An ID such as P1-F4-S2. It names a story in the project plan by phase, feature and story. P1-F4-S2 is Phase 1, feature 4, story 2.

### Target

An isolated system that receives a bundle and runs only what it holds. The lab has one, target A. It has hosts with no route to the internet.

### Transfer media

The disk that carries a bundle across crossing 2. In the lab it is one 64 GB VHDX named `m2`. It attaches to one VM at a time, and `Move-TransferMedia.ps1` is the only tool that moves it.

### Trust anchor

A public key or root certificate that verification starts from. It must reach the verifier by a separate channel.

### Verdict

The vetting job's result for one file: `passed`, `rejected` or `not-checkable`. A rejected file also opens an issue. A not-checkable file is one the job can't judge, for example one over a scan limit or with no evidence. It is never treated as a pass.

### Write-once

A repository setting that refuses a second upload of a path. The approved repositories and `raw-hosted` use it, so stored content never changes.
