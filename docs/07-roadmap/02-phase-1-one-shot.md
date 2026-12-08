# Phase 1 in one shot: features and stories

This is the Phase 1 backlog we would plan if we started again from zero. It uses what the proof of concept (PoC) taught us. Fixes that came late are built in from the start, so the team doesn't learn them the hard way.

**Who it is for:** a production team building Phase 1 for real customers. It assumes real zones, a firewall appliance, RHEL, Nexus Pro, a licensed GitLab tier and transfer media. Lab-only work is left out.

**Licensed GitLab:** the design uses GitLab Ultimate. OS-F5-S8 depends on its merge request approval rules and `CODEOWNERS`.

**Nexus Pro in an air gap:** Sonatype says a waiver is available, so it is not a blocker. Get the waiver in writing before purchase (issue #33).

**Ready for post-quantum:** six stories carry crypto-agility ACs (Joe, 2026-12-07). They cost little now and avoid a redesign later. They are OS-F1-S2, OS-F2-S4, OS-F4-S1, OS-F6-S2, OS-F7-S2 and OS-F8-S7. Signing with ML-DSA-87 waits for Phase 2, in [P2-F9](03-phase-2-and-3.md#p2-f9-ready-for-post-quantum-signing).

**How to read it:** start with the table in section 2. OS-F9 applies only with RHEL 8 or 9 hosts. Each feature then has its goal and its acceptance criteria (AC). It also has any extra Definition of Done (DoD) items, its stories and a map. The map links each story to the design and back to the PoC. Section 6 lists what waits for Phase 2. Section 7 explains the cut.

## 1. The path in one picture

```mermaid
flowchart LR
  subgraph DMZ
    CAT[Catalog in DMZ GitLab] --> ACQ[Acquire jobs<br/>fresh container each]
    ACQ --> DROP[Sealed drops<br/>one per kind]
  end
  DROP -->|HTTPS PUT only| GW[Write-only intake gateway]
  subgraph Vetting enclave
    GW --> INT[Intake job<br/>all or nothing]
    INT --> Q[Quarantine]
    Q --> VET[Vetting<br/>signatures, malware, scans]
    VET --> POL{Policy}
    POL -->|auto| APP[Approved store]
    POL -->|approval| HUM[Approver] --> APP
    APP --> BOT[Manifest bot<br/>lock per target]
    BOT --> BUN[Bundle build<br/>closure proof]
  end
  BUN --> MED[Transfer media<br/>custody log]
  subgraph Target enclave
    MED --> IMP[Import station<br/>verify, load, closure, commit]
    IMP --> TS[Target store]
    TS --> PIL[dnf, podman, bootc, OpenShift]
  end
```

## 2. The eight features at a glance

| Feature | Goal in one line | Design | Deck step | PoC features it replaces | Stories |
|---|---|---|---|---|---|
| OS-F1 Write down what we run | One reviewed list, with dependencies checked before anything is fetched. | [03](../02-design/03-content-pipelines.md#the-catalog), [02](../02-design/02-architecture.md#the-control-plane-in-brief), [03](../02-design/03-content-pipelines.md#the-catalog-crosses-as-a-drop) | 1 | P1-F1 (most), P1-F2-S0 | 8 |
| OS-F2 Fetch it automatically | The DMZ fetches only what the list says, checks it, and seals it. | [14](../02-design/14-from-the-internet-to-the-approved-store.md#the-whole-path), [03](../02-design/03-content-pipelines.md), [02](../02-design/02-architecture.md#dmz) | 2 | P1-F2-S1 to S9 | 9 |
| OS-F3 Send it through one door | Only whole, sealed drops enter the vetting enclave, through one port. | [02](../02-design/02-architecture.md#crossing-1-the-network-push), [03](../02-design/03-content-pipelines.md#what-the-intake-job-checks), [14](../02-design/14-from-the-internet-to-the-approved-store.md#5-the-hourly-intake-job-checks-the-whole-drop) | 3 | P1-F3, P1-F0-S4 | 7 |
| OS-F4 Check it again inside | Every file is checked again, scanned and recorded inside. | [04](../02-design/04-vetting-and-evidence.md#the-ten-stages), [03](../02-design/03-content-pipelines.md#from-the-intake-to-the-bundle), [14](../02-design/14-from-the-internet-to-the-approved-store.md#7-vetting-reads-quarantine-and-writes-verdicts-to-git) | 4 | P1-F4, P1-F1-S9 (part) | 8 |
| OS-F5 Approve and promote | People decide risky items; the rest flows to the approved store. | [05](../02-design/05-approval-and-findings.md), [14](../02-design/14-from-the-internet-to-the-approved-store.md#8-a-decision-is-made-by-rule-or-by-a-person), [02](../02-design/02-architecture.md#artifact-lifecycle) | 5 | P1-F4-S7 (part), P1-F5, P1-F1-S9 (part) | 10 |
| OS-F6 Pack a bundle per target | Each target gets only what it runs, proven complete, on tracked media. | [06](../02-design/06-transfer-and-import.md#the-bundle), [07](../02-design/07-release-engineering.md#the-baseline-is-a-lock), [02](../02-design/02-architecture.md#the-control-plane-in-brief) | 6 | P1-F1-S8, P1-F6, P1-F0-S5, P1-F1-S7 (part) | 8 |
| OS-F7 Import and serve | Each bundle loads whole or not at all, after it is checked. | [06](../02-design/06-transfer-and-import.md#import-at-the-target), [02](../02-design/02-architecture.md#target) | 7 | P1-F7, P1-F0-S2 (part), P1-F8-S5 (part) | 6 |
| OS-F8 Patch and prove it | Hosts patch with their normal tools, and any file traces to its vendor. | [01](../02-design/01-scope-and-assumptions.md#design-principles), [06](../02-design/06-transfer-and-import.md#deploy-time-enforcement), [02](../02-design/02-architecture.md#one-item-end-to-end) | 8 | P1-F8, P1-F0-S2 (part), P1-F0-S3 | 7 |
| | | | | **Total** | **63** |
| OS-F9 Carry module data for RHEL 8 and 9 | Only with RHEL 8 or 9 hosts: bundles carry the vendor's module data for their streams. | [03](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | 1, 2, 4, 6, 8 | None (#240) | 6 |

The PoC had 52 stories across nine features (P1-F0 to P1-F8). This plan drops the lab-only ones and adds the lessons as their own stories. OS-F9 is a ninth, conditional feature. A team with no RHEL 8 or 9 hosts skips it, so the total leaves it out. "(part)" marks a PoC story that feeds more than one feature here. Each feature's map names the exact stories.

## 3. Sizes and roles

### Sizes

| Size | Meaning |
|---|---|
| **S** | Up to 3 working days for one engineer, including tests and the live check. |
| **M** | Up to one two-week sprint for one engineer. |
| **L** | More than one sprint. Split it if you can; it is used only where a split would leave half a control. |

### Roles

| Role | Who they are |
|---|---|
| **Catalog owner** | Keeps the list of what we run, its pins and the target manifests. |
| **DMZ operator** | Runs the DMZ GitLab, runner and acquire jobs. |
| **Enclave operator** | Runs the vetting enclave: GitLab, intake, stores and the firewall rules. |
| **Vetting reviewer** | Reads vetting results and the reviewer page. |
| **Approver** | Decides on items the policy sends for a person. Never the person who asked for the item. |
| **Security officer** | Owns the policy, waivers, scan exceptions and key trust. |
| **Configuration management (CM)** | Writes transfer media for official builds. |
| **Target owner** | Owns a target enclave and its hosts' baselines. Writes media for development and incremental test builds. |
| **Target operator** | Imports bundles and runs the target store. |
| **Service owner** | Runs a service on target hosts and patches it. |
| **Auditor** | Checks that the records really link up. |

## 4. Shared Definition of Done

A story is done only when all of these are true.

1. **Built from code.** Hosts, services and settings come from reviewed code, not from hand steps. A rebuild from that code gives the same result.
2. **Changed by review.** Every change lands through a merge request on a protected branch. Nobody pushes straight to `main`.
3. **Tests for the bad cases.** Unit tests feed in wrong hashes, wrong keys and missing files. Each failure stops the step with its own error code.
4. **A live check proves each AC.** A check script or playbook runs against the real environment. Its output is kept as the story's record.
5. **Limits are tested, not read.** Product limits, such as upload rules or scanner limits, are measured. The PoC found Nexus stricter than its docs.
6. **No secrets leak.** No secret appears in code, job logs, artifacts, screenshots or records. A secret goes only to the jobs that need it.
7. **Records link both ways.** Each stage's record names the record before it. The trace in OS-F8 depends on this.
8. **Records are kept.** Records live outside CI for at least one year. CI artifacts expire too soon.
9. **Docs match the build.** The design page and the as-built page each have a diagram. The runbook and the as-built page are updated.
10. **Backups restore.** Any new store or GitLab setting is in the backup, and a restore test passes.

## 5. Features and stories

The Design column in each feature's map links the design section that story builds. "(part)" means the section covers the topic but not every AC. "Process" means the story delivers documents or a sign-off, not a part of the system. Each design page names its features near the top.

---

### OS-F1 Write down what we run

**Description.** The catalog is the one reviewed list of everything the customer runs. Each entry names its vendor, source, pin and signing key. Each target has a manifest of the entries it uses. Dependencies are checked against the target's real baseline before anything is fetched. The PoC found missing packages (oniguruma, tar) only at install time, so this check comes first.

**Feature AC.**
1. Given a catalog change, when its MR opens, then schema, pin and closure checks run and must pass before merge.
2. Given a merged change in the DMZ, when it is carried inward, then it arrives in the enclave as an MR, never as a direct push.
3. Given a new vendor release, when Renovate finds it, then an MR with measured pins is waiting for a person within one day.

**Extra DoD.** Every catalog field has a written meaning in the catalog's README. Each work instruction has been followed once by someone who did not write it.

#### OS-F1-S1 Size the content before building (spike) — S
*As a* catalog owner, *I want* the size of each product and its yearly updates measured. *So that* stores, links and transfer media are sized before we buy them.

- **Given** the first product list, **when** the spike runs, **then** each product has a measured first-load size and a monthly change size.
- **Given** those numbers, **when** the spike ends, **then** a sizing note sets store sizes, media size and a drop size budget.
- **Given** a later catalog change, **when** a new product is added, **then** its size is recorded in the same table.

#### OS-F1-S2 Catalog schema and its checks — M
*As a* catalog owner, *I want* a catalog schema checked in CI. *So that* a bad pin or missing key is caught at review, not at fetch time.

- **Given** an entry, **when** CI runs, **then** it must have a vendor, kind, source URL, exact pin and the signing key's fingerprint.
- **Given** an entry with a floating tag such as `latest`, **when** CI runs, **then** the MR fails with a named error.
- **Given** a source URL on a host the catalog does not trust, **when** CI runs, **then** the MR fails. The check treats the URL scheme without regard to case.
- **Given** the representative product set, **when** it is entered, **then** it covers RPMs, container images, raw files, scanner feeds and OpenShift content.
- **Given** an entry, **when** CI runs, **then** each hash field names its algorithm. SHA-256, SHA-384 and SHA-512 are all accepted.
- **Given** a vendor key fingerprint, **when** CI runs, **then** both 40-hex (OpenPGP v4) and 64-hex ([OpenPGP v6](../06-reference/glossary.md#openpgp-v6)) fingerprints pass.

#### OS-F1-S3 GitLab in each zone, built from code — M
*As an* enclave operator, *I want* a GitLab in the DMZ and one in the enclave, both built from code. *So that* a stolen DMZ secret can't open the enclave.

- **Given** a clean host, **when** the build code runs, **then** GitLab comes up with protected `main`, MR-only merges and no shared secrets with the other zone.
- **Given** a backup, **when** it is restored to a new host, **then** CI variables decrypt. The backup includes `gitlab-secrets.json`, or the restore fails this check.
- **Given** an admin token, **when** any build task fails, **then** the token does not appear in the output.

#### OS-F1-S4 Target manifests with `requires` — S
*As a* target owner, *I want* a manifest that lists the catalog entries my target runs. *So that* my bundle carries only what my hosts use.

- **Given** a manifest, **when** CI runs, **then** every name must match a catalog entry, and an unknown name fails the MR.
- **Given** an entry that needs another, **when** it declares `requires`, **then** the manifest check fails unless the needed entry is also listed.
- **Given** two targets, **when** each has a manifest, **then** neither manifest can name the other's content.

#### OS-F1-S5 Closure check against target baselines — M
*As a* target owner, *I want* every new RPM checked for missing dependencies against my hosts' real installed set. *So that* nothing fails to install inside the air gap.

- **Given** a baseline from a bootc image's rpmdb or a package host's installed list, **when** an entry is added, **then** the check lists every unmet dependency.
- **Given** any unmet dependency, **when** the MR runs, **then** it fails and names the missing package.
- **Given** a new baseline, **when** a host image changes, **then** the stored baseline is updated by MR and the check re-runs.

#### OS-F1-S6 The catalog travels inward as a reviewed change — M
*As a* catalog owner, *I want* each DMZ catalog merge to reach the enclave as an MR. *So that* the enclave always reviews what it will vet against.

- **Given** a DMZ merge, **when** its drop is loaded, **then** the enclave GitLab opens an import MR with the same commit.
- **Given** a catalog history that is not a descendant of the enclave's `main`, **when** it arrives, **then** it is refused with `REFUSED_NOT_DESCENDANT`.
- **Given** two catalog drops in one load, **when** both pass, **then** only the newer one opens an MR and the older one is marked superseded.

#### OS-F1-S7 Renovate proposes updates — M
*As a* catalog owner, *I want* Renovate in the DMZ to open MRs for new vendor releases. *So that* updates are not missed and nobody pins them by hand.

- **Given** a daily Renovate run, **when** a vendor publishes a release, **then** one MR per product opens, and it is never merged automatically.
- **Given** a Renovate MR, **when** its finisher job runs, **then** it fetches, measures and writes every pin field the schema needs.
- **Given** Renovate's settings, **when** they change, **then** they come from a reviewed file in the repo, not from pipeline variables.
- **Given** a product Renovate cannot watch, **when** the docs are read, **then** they list it and its manual check.

#### OS-F1-S8 Work instructions and the 14-day rule — S
*As a* catalog owner, *I want* written steps for adding a product, bumping a pin and handling scan exceptions. *So that* any trained person can change the catalog safely.

- **Given** the add-product instruction, **when** someone new follows it for a raw file, **then** the helper writes the pin and the MR passes CI.
- **Given** a bump MR, **when** the release is under 14 days old, **then** the written rule says to wait, unless it is a security fix.
- **Given** the instructions, **when** they are reviewed, **then** each names its owner role and its check command.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F1-S1 | [06 Media build and custody](../02-design/06-transfer-and-import.md#media-build-and-custody) (part)<br/>[03 Each kind seals its own drop](../02-design/03-content-pipelines.md#each-kind-seals-its-own-drop) (part) | P1-F1-S0 | Same spike. |
| OS-F1-S2 | [03 The catalog](../02-design/03-content-pipelines.md#the-catalog) | P1-F1-S1, P1-F1-S2 | Case-blind URL check folds in #161. Algorithm-named hashes and 64-hex fingerprints come from P2-F9-S1. |
| OS-F1-S3 | [02 Why separate zones](../02-design/02-architecture.md#why-acquiring-and-vetting-are-separate-zones) (part)<br/>[02 DMZ](../02-design/02-architecture.md#dmz) (part) | P1-F1-S3, P1-F2-S0 | Backup includes the secrets file from the start. Token rule from #62. |
| OS-F1-S4 | [02 Control plane](../02-design/02-architecture.md#the-control-plane-in-brief) (part) | P1-F1-S4 | Same. |
| OS-F1-S5 | [03 The catalog](../02-design/03-content-pipelines.md#the-catalog) | P1-F1-S7 | P1-F1-S7 built this check beside the work instructions, after missing dependencies. Now it is its own story. |
| OS-F1-S6 | [03 The catalog crosses as a drop](../02-design/03-content-pipelines.md#the-catalog-crosses-as-a-drop)<br/>[14 Step 6](../02-design/14-from-the-internet-to-the-approved-store.md#6-the-catalog-drop-is-imported-by-merge-request) | P1-F1-S5 | Was built after the first crossings (#56). |
| OS-F1-S7 | [02 Component inventory](../02-design/02-architecture.md#component-inventory) (part) | P1-F1-S10 | Was the last Phase 1 story; now part of the catalog from the start. |
| OS-F1-S8 | Process<br/>[03 The catalog](../02-design/03-content-pipelines.md#the-catalog) (part) | P1-F1-S7, P1-F1-S9, #218 | The work-instruction half of P1-F1-S7. The 14-day rule was written at the end (PR #220). |

P1-F1-S6, the reuse spike for a lab tool, is left out. P1-F1-S8 moves to OS-F6.

---

### OS-F2 Fetch it automatically

**Description.** DMZ jobs fetch exactly what the catalog pins, and nothing else. Each job runs in a fresh container, checks the vendor's signature and hash, and writes a record. Content leaves as sealed drops, one per kind, so one vendor's outage doesn't stop the rest. Only changed content is sent, because the full set is several terabytes.

**Feature AC.**
1. Given a catalog merge, when the acquire pipeline runs, then every pinned item is fetched, checked and sealed, or the run fails with a named error.
2. Given a second run with no catalog change, when it ends, then only the scanner feed drop is sent.
3. Given any job, when its log and artifacts are searched, then no secret value appears.

**Extra DoD.** Each kind of content has a test where a changed byte, a wrong key and a missing file each fail. The DMZ host has no signing keys, and a check proves it.

#### OS-F2-S1 A locked-down DMZ runner — M
*As a* DMZ operator, *I want* each job in a fresh container on a protected-only runner. *So that* a bad job or branch can't reach secrets or leave anything behind.

- **Given** two jobs, **when** they run, **then** they use different containers and nothing from the first is seen by the second.
- **Given** a branch that removes the CI rules, **when** it is pushed, **then** no protected runner picks it up.
- **Given** a job that asks for an image not on the allow list, **when** it starts, **then** the runner refuses it.
- **Given** the firewall, **when** a job calls a host that is not a catalog source, **then** the call is blocked and logged.

#### OS-F2-S2 Secrets reach only the jobs that need them — S
*As a* security officer, *I want* each DMZ secret scoped to the few jobs that use it. *So that* one poisoned job can't read every secret.

- **Given** the scope list in code, **when** a unit test runs, **then** the CI file matches it and no secret has a `*` scope.
- **Given** a live pipeline, **when** each job prints the names of the secrets it holds, **then** only the OpenShift job holds the vendor pull secret.
- **Given** the intake password, **when** the credential is rotated, **then** one playbook creates it inside the enclave and updates the DMZ copy.

#### OS-F2-S3 Container images by digest — M
*As a* DMZ operator, *I want* images copied by pinned digest with their signatures checked. *So that* only the vendor's exact image leaves the DMZ.

- **Given** a pinned digest, **when** the job copies the image, **then** the copied digest matches the pin.
- **Given** a signed image, **when** its signature fails the pinned key, **then** the job stops before the download.
- **Given** each image, **when** the job ends, **then** one acquisition record names the source, digest, key and time.

#### OS-F2-S4 RPMs with a key check and our own hash check — M
*As a* DMZ operator, *I want* every RPM checked with its entry's key and matched to the repo's sha256. *So that* changed bytes are caught even when `rpm -K` passes.

- **Given** a package with one changed byte in its signature header, **when** the job runs, **then** it fails on the sha256 match. The PoC saw `rpm -K` pass such a file.
- **Given** a package signed by another vendor's key, **when** the job runs, **then** it fails.
- **Given** a repo whose metadata is unsigned, **when** the record is written, **then** it says `https-only` rather than claiming a signature.
- **Given** a package with an OpenPGP v6 or post-quantum signature, **when** the job runs, **then** it is checked with the pinned key or fails with a named error. It is never skipped.
- **Given** a vendor that adds a new signing key, **when** the catalog is updated, **then** the new key is pinned beside the old one, and both are checked.

#### OS-F2-S5 Whole-repo snapshots — M
*As a* catalog owner, *I want* to pin a whole vendor repository as one snapshot. *So that* hosts can take any package without a pin for each one.

- **Given** a snapshot entry, **when** the job runs, **then** it checks the signed `repomd.xml` and every package hash in it.
- **Given** a second run of the same snapshot, **when** it ends, **then** every package already sent is skipped.
- **Given** a large repo, **when** its metadata is parsed, **then** memory stays under a set limit.

#### OS-F2-S6 Raw files and scanner feeds — M
*As a* DMZ operator, *I want* raw files and scanner feeds checked against their pins or signed checksums. *So that* tools and scan data are as trusted as packages.

- **Given** a raw file, **when** its hash or cosign identity doesn't match, **then** the job fails with its own code.
- **Given** the ClamAV, grype and other feeds, **when** they are fetched, **then** each is checked, and the ClamAV files pass `sigtool`.
- **Given** feeds, **when** they are sealed, **then** they go in their own drop, so a bad raw file doesn't hold them back.

#### OS-F2-S7 OpenShift content with oc-mirror — L
*As a* DMZ operator, *I want* each target's OpenShift release and operators mirrored to an archive. *So that* a disconnected cluster can load them with oc-mirror's own step.

- **Given** a pinned version and operator list, **when** the job runs, **then** oc-mirror v2 writes an archive and one record lists every image in it.
- **Given** a network error from the vendor, **when** oc-mirror fails, **then** the job retries up to three times, and any other error stops at once.
- **Given** the job, **when** its log, artifacts and part list are searched, **then** the pull secret appears in none of them.

#### OS-F2-S8 Seal drops, one per kind — M
*As a* DMZ operator, *I want* one drop per kind of content, with `SHA256SUMS` sent last. *So that* the intake can tell a whole drop from a partial one.

- **Given** a drop, **when** all its files are uploaded, **then** `SHA256SUMS` is sent last and matches the store's own hashes.
- **Given** a failed kind or a drop over its size budget, **when** the job ends, **then** no seal is written for it.
- **Given** a retried upload, **when** it hits a path already written, **then** it gets a conflict and the job tells the operator to start a new pipeline.

#### OS-F2-S9 Send only what changed — M
*As a* DMZ operator, *I want* a ledger of what was already sent. *So that* unchanged content doesn't cross again.

- **Given** a ledger branch, **when** a run seals a drop, **then** the ledger is written only after the seal. A failed write means a resend, never a loss.
- **Given** a pin already in the ledger, **when** the next run starts, **then** it is skipped.
- **Given** an operator who names a pin in `RESEND`, **when** the run starts, **then** that pin is sent again.
- **Given** a catalog merge, **when** the pipeline runs end to end, **then** a join check shows every pin in the ledger has one record and no record is stray.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F2-S1 | [02 DMZ](../02-design/02-architecture.md#dmz) | P1-F2-S1 | Adds an egress limit. The lab left egress open. |
| OS-F2-S2 | [10 The mapping](../02-design/10-control-mapping-example.md#the-mapping) (part) | P1-F2-S1 (#50) | Scoping was added after the first build; now day one. |
| OS-F2-S3 | [03 Container images](../02-design/03-content-pipelines.md#container-images-and-helm-charts) | P1-F2-S2 | Same. |
| OS-F2-S4 | [03 RHEL repositories](../02-design/03-content-pipelines.md#rhel-repositories) (part) | P1-F2-S3 | The own hash check came from a lab finding. The v6 and new-key ACs come from P2-F9. |
| OS-F2-S5 | [03 RHEL repositories](../02-design/03-content-pipelines.md#rhel-repositories) (part) | P1-F2-S9 | Proven once in the PoC, then turned off. Memory bound from #96. |
| OS-F2-S6 | [03 Scanner feeds](../02-design/03-content-pipelines.md#scanner-feeds)<br/>[03 Open-source binaries](../02-design/03-content-pipelines.md#open-source-binaries) | P1-F2-S4 | Same. |
| OS-F2-S7 | [03 OpenShift](../02-design/03-content-pipelines.md#openshift) | P1-F2-S6 | Retry from #127 is built in. |
| OS-F2-S8 | [03 Each kind seals its own drop](../02-design/03-content-pipelines.md#each-kind-seals-its-own-drop)<br/>[14 Step 3](../02-design/14-from-the-internet-to-the-approved-store.md#3-the-job-checks-packs-and-seals-its-own-drop) | P1-F2-S5 | Same. |
| OS-F2-S9 | [03 Only what changed is sent](../02-design/03-content-pipelines.md#only-what-changed-is-sent) | P1-F2-S8, P1-F2-S7 | The end-to-end join check is an AC here, not its own story. |

P1-F2-S0 (the DMZ GitLab) is in OS-F1-S3.

---

### OS-F3 Send it through one door

**Description.** The DMZ can reach the vetting enclave on one port, for one upload method, on one path. A firewall allows that flow and logs every other try. A gateway in front of Nexus allows only `PUT`. The intake job loads a drop whole or rejects it whole. Two layers guard each step, so one mistake doesn't open the crossing.

**Feature AC.**
1. Given a probe from the DMZ, when it tries every port on every enclave host, then only the intake port answers.
2. Given a drop with any changed, missing, extra or late file, when the intake job runs, then the drop is rejected and nothing from it reaches quarantine.
3. Given a store or network fault, when the intake job runs, then it fails without a verdict, and the next run retries.

**Extra DoD.** Every firewall rule is in code and its deny log is shipped to the enclave's log store. The crossing check runs after every firewall change.

#### OS-F3-S1 Zone separation with one allowed flow — M
*As an* enclave operator, *I want* the firewall to allow only the DMZ's upload to the intake port. *So that* the DMZ can't reach the enclave's GitLab or store APIs.

- **Given** the firewall rules, **when** the DMZ probes every enclave host and port, **then** only the intake port answers.
- **Given** a container port published on an enclave host, **when** the DMZ probes it, **then** it is refused and logged. The PoC found published ports skipped the host firewall.
- **Given** a host reboot, **when** it comes back, **then** the rules load again and the probe gives the same result.

#### OS-F3-S2 A write-only intake gateway — M
*As a* security officer, *I want* a gateway that allows only `PUT` to one path. *So that* the DMZ can't reach a bug in the store's login or API.

- **Given** the gateway, **when** a `PUT` with a valid login arrives, **then** it gets 201, and a repeat gets 409.
- **Given** any other method, query or encoded path, **when** it arrives, **then** it gets 403 before the store sees it.
- **Given** the intake login used on the store's other ports, **when** it comes from a DMZ address, **then** the store refuses it.

#### OS-F3-S3 Intake and quarantine stores — S
*As an* enclave operator, *I want* add-only intake and quarantine repositories. *So that* nobody in the DMZ can change or delete what was sent.

- **Given** the intake account, **when** it tries to delete or overwrite, **then** the store refuses.
- **Given** an upload, **when** the store takes it, **then** it doesn't parse or reject the file by content type.
- **Given** the store's encryption key, **when** the data is copied alone, **then** it can't be decrypted. The key is kept off the data disk.

#### OS-F3-S4 The intake job — L
*As an* enclave operator, *I want* a job that checks each sealed drop against its `SHA256SUMS` and loads it whole. *So that* only complete drops reach vetting.

- **Given** a sealed drop, **when** every hash matches, **then** all files go to quarantine and an import record is written.
- **Given** a changed byte, an extra, missing or late file, or a wrong sender, **when** the job runs, **then** the whole drop is rejected with a named reason.
- **Given** the store is down, **when** the job runs, **then** it fails with no record, and the next run loads the drop.
- **Given** the job, **when** it runs, **then** it uses a runner locked to the intake project.

#### OS-F3-S5 Drop ledger, cleanup and evidence — S
*As an* enclave operator, *I want* a ledger of every drop and a cleanup rule. *So that* the intake doesn't fill up and every drop's fate is on record.

- **Given** an unsealed drop, **when** it is 24 hours old, **then** it is removed and the ledger says so.
- **Given** a rejected drop, **when** cleanup runs, **then** it is kept for the incident process's set period, then moved to evidence storage.
- **Given** a drop, **when** the ledger is read, **then** it shows loaded, rejected, superseded or cleaned, with the reason.

#### OS-F3-S6 Intake runs are limited to named people — S
*As a* security officer, *I want* only named operators to start an intake run or set its variables. *So that* nobody can change the checks at run time.

- **Given** a user who isn't an intake operator, **when** they try to run the pipeline with variables, **then** GitLab refuses.
- **Given** the job's settings, **when** they change, **then** the change comes from a reviewed file in the repo.

#### OS-F3-S7 Crossing check, end to end — S
*As an* auditor, *I want* one check that proves the crossing rules hold. *So that* a firewall or gateway change can't quietly open it.

- **Given** the check, **when** it runs from the DMZ, **then** it asserts one open port and either a 403 or no answer on everything else.
- **Given** a test drop with one file removed, **when** it crosses, **then** it is rejected as `MISSING_FILE`, and a resend loads.
- **Given** the check, **when** it finishes, **then** its output is kept as a record.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F3-S1 | [02 Crossing 1](../02-design/02-architecture.md#crossing-1-the-network-push) | P1-F0-S4 | In the PoC this came after the crossing worked (#108); now first. |
| OS-F3-S2 | [02 Crossing 1](../02-design/02-architecture.md#crossing-1-the-network-push) | P1-F3-S1 | Same. |
| OS-F3-S3 | [02 Enclave parts and flow](../02-design/02-architecture.md#the-vetting-enclave-parts-and-flow) (part) | P1-F3-S1 | Key placement was fixed after the first build (#52, #53). |
| OS-F3-S4 | [03 What the intake job checks](../02-design/03-content-pipelines.md#what-the-intake-job-checks)<br/>[14 Step 5](../02-design/14-from-the-internet-to-the-approved-store.md#5-the-hourly-intake-job-checks-the-whole-drop) | P1-F3-S2 | Same. |
| OS-F3-S5 | [03 What the intake job checks](../02-design/03-content-pipelines.md#what-the-intake-job-checks)<br/>[02 Artifact lifecycle](../02-design/02-architecture.md#artifact-lifecycle) | P1-F3-S2 | Rejected drops go to evidence storage in production. |
| OS-F3-S6 | [05 GitLab as the gate](../02-design/05-approval-and-findings.md#gitlab-as-the-gate) | None | A production gap the PoC named but didn't build. |
| OS-F3-S7 | [02 Crossing 1](../02-design/02-architecture.md#crossing-1-the-network-push) (part) | P1-F3-S1, P1-F0-S4, #123 | Accepts a refused connection, which the old checks didn't (#126). |

---

### OS-F4 Check it again inside

**Description.** The enclave doesn't trust the DMZ's checks. It checks every signature and hash again. It scans for malware, matches every file to the catalog, and makes SBOMs and scan results. Each file gets one vetting record. Vetting starts as soon as a drop or catalog change lands, with an hourly run as a safety net.

**Feature AC.**
1. Given a loaded drop, when vetting runs, then every file has a vetting record with each check's result.
2. Given a file not in the merged catalog, when vetting runs, then it is rejected as a stray.
3. Given a catalog merge or a loaded drop, when it lands, then vetting starts within one minute.

**Extra DoD.** The scanners use only feeds that crossed in a drop. Each scanner's limits are measured on the largest real item.

#### OS-F4-S1 Check signatures and hashes again — M
*As a* vetting reviewer, *I want* every file's signature and hash checked again inside. *So that* a DMZ compromise can't pass a file through.

- **Given** a file in quarantine, **when** vetting runs, **then** it checks the hash and signature against the enclave's own copy of the catalog.
- **Given** a mismatch, **when** it is found, **then** the file is rejected and its record names the failed check.
- **Given** a record with more than one digest, **when** vetting runs, **then** it checks every digest present, not only SHA-256.

#### OS-F4-S2 Malware scan with ClamAV — M
*As a* security officer, *I want* every file scanned with ClamAV using the carried feed. *So that* known malware is stopped before anyone uses it.

- **Given** a file, **when** ClamAV finds a match, **then** the file is rejected.
- **Given** a file over ClamAV's scan limit, **when** it is scanned, **then** it is marked `NOT_CHECKABLE` with `SCAN_LIMIT`, not passed.
- **Given** a known false match, **when** it is listed in `scan_exceptions`, **then** a re-check with `--allmatch` must show only the listed match.

#### OS-F4-S3 Match every file to the catalog — S
*As a* catalog owner, *I want* every vetted file to match a merged catalog entry. *So that* nothing enters that nobody asked for.

- **Given** a drop, **when** a file has no catalog entry, **then** it is rejected as a stray.
- **Given** an OpenShift archive, **when** it names images, **then** each image traces to a pin, or it is flagged in the record. Promotion stops on a flagged image (OS-F5-S5).

#### OS-F4-S4 One vetting record per file — S
*As an* auditor, *I want* one vetting record per file that names its acquisition record. *So that* I can trace any file back.

- **Given** a vetted file, **when** its record is written, **then** it holds the file hash, each check's result, tool versions and the acquisition record's ID.
- **Given** a record, **when** a schema check runs, **then** it passes, and the decision block is described in the schema.

#### OS-F4-S5 SBOMs, vulnerability and secret scans — L
*As a* vetting reviewer, *I want* an SBOM, a flaw scan and a secret scan per image. *So that* I see what is inside and its known flaws.

- **Given** an image, **when** vetting runs, **then** syft writes an SBOM, grype scans it, and trivy scans for secrets.
- **Given** a vendor test key or SSH host key in an image, **when** trivy finds it, **then** the item can't be promoted automatically.
- **Given** each result, **when** it is stored, **then** it sits beside the vetting record and is named in it.

#### OS-F4-S6 Reviewer page — M
*As a* vetting reviewer, *I want* one HTML page per drop that sums up every finding. *So that* I can decide without reading raw scanner output.

- **Given** a vetted drop, **when** the page is built, **then** it lists each item, its verdict and its top findings.
- **Given** the largest real image, **when** its page is built, **then** the page size is measured and recorded.

#### OS-F4-S7 Start on merge, with no overlap — S
*As an* enclave operator, *I want* vetting to start on a load or a catalog merge, with runs taking turns. *So that* results are fast and runs never clash.

- **Given** a catalog merge, **when** it lands, **then** a vetting run starts within one minute.
- **Given** a drop the intake has loaded, **when** the load ends, **then** a vetting run starts within one minute.
- **Given** a run in progress, **when** another starts, **then** it waits through a GitLab resource group.
- **Given** no trigger in an hour, **when** the hourly run starts, **then** it vets anything still waiting.

#### OS-F4-S8 Scanner data must be fresh — S
*As a* security officer, *I want* items scanned with old data sent to a person. *So that* "no findings" never means "no new data".

- **Given** a scanner database over 14 days old, **when** vetting runs, **then** each item's record says so and it goes to approval.
- **Given** a feed drop, **when** its database is noted as current, **then** that happens only after its own verdict is stored.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F4-S1 | [04 The ten stages](../02-design/04-vetting-and-evidence.md#the-ten-stages)<br/>[02 Why separate zones](../02-design/02-architecture.md#why-acquiring-and-vetting-are-separate-zones) | P1-F4-S1 | Adds the every-digest check from P2-F9-S1. |
| OS-F4-S2 | [04 Checks and tools](../02-design/04-vetting-and-evidence.md#checks-and-tools) (part)<br/>[05 Hard fail](../02-design/05-approval-and-findings.md#hard-fail-blocks-promotion) | P1-F4-S2, P1-F1-S9 | Exceptions file and re-check came with the first new product. |
| OS-F4-S3 | [03 From the intake to the bundle](../02-design/03-content-pipelines.md#from-the-intake-to-the-bundle) | P1-F4-S3 | Image check for OpenShift archives folds in part of #95. |
| OS-F4-S4 | [04 Evidence types](../02-design/04-vetting-and-evidence.md#evidence-types) | P1-F4-S4 | Schema for the decision block from #140. |
| OS-F4-S5 | [04 Checks and tools](../02-design/04-vetting-and-evidence.md#checks-and-tools) | P1-F4-S5 | Secret findings in vendor images were a lab surprise. |
| OS-F4-S6 | [11 Findings management](../02-design/11-options.md#findings-management) (part)<br/>[04 Bundle-level evidence](../02-design/04-vetting-and-evidence.md#bundle-level-evidence) (part) | P1-F4-S5 | Split out so page size is measured early. |
| OS-F4-S7 | [03 From the intake to the bundle](../02-design/03-content-pipelines.md#from-the-intake-to-the-bundle) (part) | P1-F4-S6 | Started at 7 seconds after a merge in the PoC. The start on a load is new: the PoC waited for the hourly run. |
| OS-F4-S8 | [05 Review](../02-design/05-approval-and-findings.md#review-an-approver-signs-off)<br/>[09 How often the design re-checks](../02-design/09-monitoring.md#how-often-the-design-re-checks) | P1-F4-S7 | Ordering rule from #98. |

---

### OS-F5 Approve and promote

**Description.** A written policy decides each item: block it, promote it automatically, or send it to a person. Risky items wait for a named approver. Approved items move to a store that can't be overwritten, with their record beside them. Every rejection opens an issue, so nothing is dropped quietly. Rejected and refused items leave quarantine after a review window, so storage can't grow with no limit. GitLab itself enforces the approvals on lock, exception and policy changes.

**Feature AC.**
1. Given a vetted item with no risk the policy names, when the policy runs, then it is promoted with no human step.
2. Given a risky item, when it is approved, then the record names the approver and the reason.
3. Given an approved file, when anyone tries to overwrite it, then the store refuses.
4. Given an item that can never promote, when the review window ends, then its bytes are gone and a removal record remains.

**Extra DoD.** The policy is code with a test for every rule. The approver can't be the person who opened the catalog change.

#### OS-F5-S1 The policy decision — M
*As a* security officer, *I want* one written policy that blocks each item, sends it to approval or promotes it. *So that* people only spend time on items that need them.

- **Given** a hard fail, such as a wrong hash, a bad signature or malware, **when** the policy runs, **then** the item is blocked and never promotes.
- **Given** a fixable Critical or High, a secret, an uncovered OS, a waivers problem, `NOT_CHECKABLE` or an OpenShift archive, **when** the policy runs, **then** the item goes to approval.
- **Given** none of those, **when** the policy runs, **then** the item is promoted automatically.
- **Given** each decision, **when** it is made, **then** the record names the rule that fired.

#### OS-F5-S2 Waivers that expire — S
*As a* security officer, *I want* each waiver to carry a reason and an end date. *So that* accepted risks are reviewed again.

A waiver accepts one real finding for a time. A scan exception (OS-F4-S2) marks a false malware match, and is a separate thing.

- **Given** a waiver, **when** CI checks it, **then** it must have a reason and an end date no more than 90 days out.
- **Given** an expired waiver, **when** vetting runs, **then** it no longer applies.
- **Given** a change to the waivers file, **when** it is merged, **then** only the security officer can approve it.

#### OS-F5-S3 Approval by a named person — M
*As an* approver, *I want* to approve or reject a waiting item from a protected job. *So that* my decision is recorded and can't be faked.

- **Given** a waiting item, **when** an approver runs the protected approval job, **then** the record gets their name, time and reason.
- **Given** someone who isn't an approver, **when** they run the job, **then** GitLab refuses.

#### OS-F5-S4 Promote to the approved store — M
*As an* enclave operator, *I want* promotion to copy, read back and only then remove from quarantine. *So that* a failed copy never loses a file.

- **Given** an approved item, **when** it is promoted, **then** its hash is read back from the approved store before quarantine deletes it.
- **Given** an existing path, **when** promotion writes to it, **then** the store refuses the overwrite.
- **Given** a promoted file, **when** it is stored, **then** its vetting record is stored beside it.

#### OS-F5-S5 OpenShift content into the approved registry — M
*As an* enclave operator, *I want* approved OpenShift content loaded into the approved registry. *So that* each target's archive is built from vetted images only.

- **Given** an approved archive, **when** it is loaded, **then** every image resolves by digest from the approved registry.
- **Given** an image no pin reaches, **when** it is found, **then** loading stops and names it.

#### OS-F5-S6 A rejection opens an issue — S
*As a* catalog owner, *I want* each rejected item to open a GitLab issue. *So that* someone owns the fix.

- **Given** a rejected item, **when** the decision is stored, **then** one issue opens with the item, the reason and a link to the record.
- **Given** the same item rejected again, **when** an issue is already open, **then** no second issue is opened.

#### OS-F5-S7 A waiting list for approvers — S
*As an* approver, *I want* one page that lists items waiting for me and how long they've waited. *So that* risky items aren't left to sit.

- **Given** waiting items, **when** the page is built, **then** each shows its age, its rule and a link to its reviewer page.
- **Given** an item waiting over a set time, **when** the page is built, **then** it is marked overdue.

#### OS-F5-S8 Required approvals on lock and exception changes — M
*As a* security officer, *I want* GitLab to require named approvals on lock, exception and policy changes. *So that* the rule is enforced and not only written down.

- **Given** an MR that changes a lock in the manifests project, **when** it is ready, **then** GitLab won't merge it without an approval from the target owner role.
- **Given** an MR that changes `scan_exceptions`, the waivers file or the policy, **when** it is ready, **then** GitLab won't merge it without an approval from the security officer role.
- **Given** an author who holds the approving role, **when** they try to approve their own MR, **then** GitLab refuses.
- **Given** an approved MR, **when** a new commit is pushed, **then** the approvals reset and must be given again.
- **Given** the rules, **when** they are set up, **then** they use the licensed tier's approval rules and `CODEOWNERS`, and a live check tries to merge without them and fails.

#### OS-F5-S9 Jobs that change a store take turns — M
*As an* enclave operator, *I want* the system to stop two jobs changing one store at once. *So that* nobody needs a timetable to keep stores safe.

- **Given** a job that writes to a store, such as intake, promotion, bundle build, media write or store upkeep. **When** another job holds that store's lock, **then** it waits or stops with a named error. It never writes beside it.
- **Given** the store's own upkeep tasks, such as cleanup and compaction, **when** they run, **then** they hold the same lock, so no pipeline writes during them.
- **Given** two runs of the same job, **when** both start, **then** a GitLab resource group lets only one run at a time.
- **Given** a job that dies while it holds the lock, **when** its time limit passes, **then** the lock is freed and the event is logged.
- **Given** the docs, **when** they are read, **then** they list no time windows that people must keep. A live check starts two writers at once and shows that one waits.

#### OS-F5-S10 Rejected items leave quarantine — S
*As an* enclave operator, *I want* rejected, blocked and refused items deleted after a review window. *So that* quarantine storage can't grow with no limit.

- **Given** an item whose every record is rejected, blocked or refused, **when** the newest decision is older than the window, **then** the promotion job deletes its quarantine copy.
- **Given** the window, **when** it is read, **then** it is a setting in whole days. The default is 30.
- **Given** a purge, **when** it runs, **then** a removal record is pushed before the delete. It names the hash, the reasons, the window used and the pipeline.
- **Given** a hash with a record that could still promote, or that waits for a person, **when** the purge runs, **then** the copy stays.
- **Given** a record with no decision, **when** the purge runs, **then** the copy stays, because nobody ruled on it.
- **Given** a copy that an unvetted drop lists, or bytes already in the approved store, **when** the purge runs, **then** the purge leaves them alone.
- **Given** a drop whose whole-drop check failed in vetting, **when** the window ends, **then** its files are purged too. The PoC misses this case (#241).
- **Given** a second run, **when** nothing new is old enough, **then** it deletes nothing and writes nothing.
- **Given** a purged file, **when** someone wants it vetted again, **then** the runbook says to send the drop again.
- **Given** the vetting job's account, **when** it tries to delete from quarantine, **then** the store refuses. Only the promotion job can purge.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F5-S1 | [05 Review](../02-design/05-approval-and-findings.md#review-an-approver-signs-off) (part)<br/>[05 Decision flow](../02-design/05-approval-and-findings.md#decision-flow) (part) | P1-F4-S7 | Moved here: the deck groups the decision with approval. |
| OS-F5-S2 | [05 Terms the policy needs](../02-design/05-approval-and-findings.md#terms-the-policy-needs) | P1-F1-S9, P1-F4-S7 | The 90-day limit is a policy rule. The PoC called its waivers file an exceptions file. |
| OS-F5-S3 | [05 GitLab as the gate](../02-design/05-approval-and-findings.md#gitlab-as-the-gate) | P1-F5-S1 | Follow-ups on record inputs from #144. |
| OS-F5-S4 | [14 Step 9](../02-design/14-from-the-internet-to-the-approved-store.md#9-promotion-copies-to-the-approved-store)<br/>[02 Artifact lifecycle](../02-design/02-architecture.md#artifact-lifecycle) | P1-F5-S1 | Same. |
| OS-F5-S5 | [03 OpenShift](../02-design/03-content-pipelines.md#openshift)<br/>[03 From the intake to the bundle](../02-design/03-content-pipelines.md#from-the-intake-to-the-bundle) | P1-F5-S2 | Archive image check folds in #95. |
| OS-F5-S6 | [11 Findings management](../02-design/11-options.md#findings-management) (part)<br/>[09 The loop](../02-design/09-monitoring.md#the-loop) (part) | P1-F4-S7, P1-F5-S1 | Where the PoC opened issues on rejection; split not checked. |
| OS-F5-S7 | [05 GitLab as the gate](../02-design/05-approval-and-findings.md#gitlab-as-the-gate) | None | A production need. The PoC had one approver. |
| OS-F5-S8 | [02 Control plane](../02-design/02-architecture.md#the-control-plane-in-brief)<br/>[05 GitLab as the gate](../02-design/05-approval-and-findings.md#gitlab-as-the-gate) | None | New; Phase 2 draft D4 in the PoC. Needs a licensed GitLab tier. |
| OS-F5-S9 | [02 Enclave parts and flow](../02-design/02-architecture.md#the-vetting-enclave-parts-and-flow) | None | New; from #158. The PoC used written time windows instead. Its memory-driven windows were a lab limit only, so they are left out. |
| OS-F5-S10 | [02 Artifact lifecycle](../02-design/02-architecture.md#artifact-lifecycle)<br/>[09 Retention](../02-design/09-monitoring.md#retention) | P1-F5-S3 | New on 2026-12-06, from a storage review (#239). The lab built it the same day. Its gap for a failed whole-drop check is #241. |

---

### OS-F6 Pack a bundle per target

**Description.** A bot proposes each target's lock file from its manifest and the approved store. A person merges it. A target owner can also add an entry to a locked manifest by one MR. A bundle is built from the merged lock only. It holds a dnf repo with advisories, images, raw files and the target's OpenShift archive. It also holds a manifest and a closure proof. The bundle goes onto transfer media, and every hand-off is logged.

**Feature AC.**
1. Given a merged lock, when the bundle is built, then it holds exactly what the lock names, and the build record proves it.
2. Given a bundle, when its closure proof runs, then every RPM installs against the target's baseline.
3. Given transfer media, when it leaves the enclave, then the custody log names the bundle, the media and each person who held it.

**Extra DoD.** The bundle build never reads from quarantine. A partly written bundle can never be picked up by the media job.

#### OS-F6-S1 The manifest bot proposes locks — M
*As a* target owner, *I want* a bot to propose my lock file by MR when approved content changes. *So that* I review exactly what my target will get.

- **Given** new approved content in my manifest, **when** the bot runs, **then** it opens or updates one MR for my target.
- **Given** an open MR, **when** the bot runs again, **then** it doesn't open a second one.
- **Given** the bot, **when** its settings change, **then** they come from a reviewed file in the repo, not pipeline variables.
- **Given** any MR, **when** it is ready, **then** only a person merges it.

#### OS-F6-S2 Build the bundle from the merged lock — L
*As a* target owner, *I want* the bundle built only from my merged lock. *So that* what I approved is what I get.

- **Given** a merged lock, **when** the build runs, **then** it writes a dnf repo with `createrepo_c` and `updateinfo`, the images, raw files and a `BUNDLE-MANIFEST`.
- **Given** a build, **when** it runs, **then** it writes to a `.partial` folder and renames it only when complete.
- **Given** a build, **when** it ends, **then** a build record names the lock commit and every file hash.
- **Given** the stronger-hash setting is on, **when** the build runs, **then** it also writes a SHA-384 hash list beside `BUNDLE-MANIFEST`.

#### OS-F6-S3 Prove closure in the bundle — M
*As a* target owner, *I want* the bundle to prove every RPM installs on my baseline. *So that* a missing dependency is found before the media leaves.

- **Given** a bundle and the target's bootc and package baselines, **when** the proof runs, **then** it lists any unmet dependency.
- **Given** any unmet dependency, **when** the build ends, **then** the bundle isn't renamed from `.partial`.

#### OS-F6-S4 A per-target OpenShift archive — M
*As a* target owner, *I want* an oc-mirror archive with only my target's OpenShift content. *So that* my clusters get only what they run.

- **Given** a target's manifest, **when** the archive is built from the approved registry, **then** it holds only that target's release and operators.
- **Given** oc-mirror's log, **when** it names a host other than the approved registry, **then** the build fails, even if oc-mirror exits with success.

#### OS-F6-S5 Write the bundle to transfer media — M
*As* configuration management, *I want* the media job to pick the bundle from the build record. *So that* a typo or a stale retry can't write the wrong bundle.

- **Given** a finished build, **when** the media job starts, **then** it lists finished bundles and writes the one chosen, not a typed name.
- **Given** media that isn't empty or a bundle that isn't complete, **when** the job starts, **then** it refuses before writing anything.
- **Given** a write, **when** it ends, **then** the job reads the media back and checks every hash. It never erases media.
- **Given** an official build, **when** the media job starts, **then** only configuration management can run it. A target owner can run it for a development or incremental test build.

#### OS-F6-S6 Custody log for transfer media — S
*As an* auditor, *I want* a log of every person and place each piece of media passes through. *So that* no media goes missing unseen.

- **Given** a media write, **when** it ends, **then** a custody entry names the media ID, bundle, time and operator.
- **Given** each hand-off, **when** it happens, **then** both people sign the log entry.
- **Given** the log, **when** it is saved, **then** a check confirms no line was lost.

#### OS-F6-S7 Push the build result after the write — S
*As* configuration management, *I want* a safe retry when the write result fails to reach GitLab. *So that* a good write isn't lost to a network blip.

- **Given** a good write and a failed push, **when** the writer re-runs the push step, **then** it records the same result without writing media again.

#### OS-F6-S8 A target owner adds an entry to a locked manifest — M
*As a* target owner, *I want* to add an entry to a locked manifest in one MR. *So that* I need no hand-run code.

- **Given** a manifest with a merged lock, **when** I add an entry in one MR, **then** the lock is brought up to date with no hand-run code.
- **Given** that MR, **when** the lock is produced, **then** it comes from a supported path: the bot adopts my MR, or I run a relock job.
- **Given** the MR, **when** `check-lock` runs, **then** it passes on the MR, and it passes again on `main` after the merge.
- **Given** a lock that doesn't match its manifest, **when** `check-lock` runs, **then** it still fails with `LOCK_STALE`.
- **Given** the work instructions, **when** a new target owner follows them, **then** they add an entry by this path without help.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F6-S1 | [02 Control plane](../02-design/02-architecture.md#the-control-plane-in-brief) (part)<br/>[07 The baseline is a lock](../02-design/07-release-engineering.md#the-baseline-is-a-lock) (part) | P1-F1-S8, P1-F6-S1 | Moved here: the deck places locks with the bundle. The PoC folded P1-F6-S1 into P1-F1-S8. |
| OS-F6-S2 | [06 The bundle](../02-design/06-transfer-and-import.md#the-bundle) | P1-F6-S2 | Adds the optional SHA-384 list from P2-F9-S1. |
| OS-F6-S3 | [06 The bundle](../02-design/06-transfer-and-import.md#the-bundle) (part)<br/>[07 Air-gap rehearsal](../02-design/07-release-engineering.md#air-gap-rehearsal) (part) | P1-F6-S2, P1-F1-S7 | Runs P1-F1-S7's closure check on the bundle. Same baselines as OS-F1-S5. |
| OS-F6-S4 | [03 OpenShift](../02-design/03-content-pipelines.md#openshift) | P1-F6-S4 | Log check before exit code from #181. |
| OS-F6-S5 | [06 Media build and custody](../02-design/06-transfer-and-import.md#media-build-and-custody) (part) | P1-F6-S3 | Picks from the build record. The PoC typed the name, and a retry kept an old empty value. |
| OS-F6-S6 | [06 Media build and custody](../02-design/06-transfer-and-import.md#media-build-and-custody) | P1-F0-S5 | Line check follows #157, where the log was cut short. |
| OS-F6-S7 | [06 Media build and custody](../02-design/06-transfer-and-import.md#media-build-and-custody) | P1-F6-S3 | Was a hand step in the PoC. |
| OS-F6-S8 | [02 Control plane](../02-design/02-architecture.md#the-control-plane-in-brief) (part) | None | New; the PoC gap is #223 (found 2026-12-04 adding GitLab EE to target A). Its live proof was #151. |

---

### OS-F7 Import and serve

**Description.** Each target enclave has an import station and a store. The station checks the media, loads it, proves closure and then commits. If any step fails, a journal rolls the store back. Hosts read from a stable `current` name, so a bad import never reaches them.

**Feature AC.**
1. Given good media, when the station imports it, then the store's `current` points at the new bundle and an import record is written.
2. Given media with any wrong hash, when the station runs, then nothing is loaded.
3. Given a failure after loading starts, when the station stops, then the store is back where it was.

**Extra DoD.** Only the import role can write the target store. Hosts read it without a login.

#### OS-F7-S1 Target enclave and store — M
*As a* target owner, *I want* a target store that only the import role can write. *So that* nobody can slip content onto my hosts.

- **Given** the store, **when** any account but the import role tries to write, **then** it is refused.
- **Given** a host in the target, **when** it reads the store, **then** it needs no login.
- **Given** the target enclave, **when** a host tries to reach the internet, **then** it is blocked.

#### OS-F7-S2 `VERIFY` before anything loads — M
*As a* target operator, *I want* every file checked against `BUNDLE-MANIFEST` first. *So that* damaged or changed media is refused before it touches the store.

- **Given** media with one changed byte, **when** the station runs, **then** it stops in `VERIFY` and names the file.
- **Given** good media, **when** `VERIFY` ends, **then** its result is written to the journal.
- **Given** media with more than one hash list, **when** `VERIFY` runs, **then** every list present must pass. A list the station does not know stops the import.

#### OS-F7-S3 `LOAD` and `COMMIT` with a journal — L
*As a* target operator, *I want* each load step written to a journal. *So that* the station knows what to undo if it stops.

- **Given** a load, **when** each step ends, **then** the journal records it.
- **Given** write-once paths, **when** an import is re-run, **then** it uses new paths and never overwrites.
- **Given** a first push to a new store that fails once, **when** the station retries, **then** the load succeeds.

#### OS-F7-S4 `CLOSURE` before `COMMIT` — S
*As a* target owner, *I want* closure checked again on the loaded content. *So that* `current` never points at a set that can't install.

- **Given** loaded content, **when** `CLOSURE` runs against my baseline, **then** any unmet dependency stops the import before `COMMIT`.

#### OS-F7-S5 A stable `current` name and rollback — M
*As a* service owner, *I want* hosts to read from a stable `current` name. *So that* a failed import never changes what my hosts see.

- **Given** `COMMIT`, **when** it succeeds, **then** `current` moves to the new bundle in one step.
- **Given** a failure after `LOAD`, **when** the station stops, **then** the journal rolls back and `current` is unchanged.
- **Given** a rollback, **when** it ends, **then** the station reports success only after the store's index shows the old state.

#### OS-F7-S6 Load OpenShift content into the target registry — M
*As a* target operator, *I want* the target's oc-mirror archive loaded into the target registry. *So that* clusters can install operators with no internet.

- **Given** the archive, **when** oc-mirror's disk-to-mirror step runs, **then** every image resolves by digest from the target registry.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F7-S1 | [02 Target](../02-design/02-architecture.md#target)<br/>[06 Import at the target](../02-design/06-transfer-and-import.md#import-at-the-target) | P1-F0-S2, P1-F7-S1 | Hosts and store in one story. |
| OS-F7-S2 | [06 Import at the target](../02-design/06-transfer-and-import.md#import-at-the-target) | P1-F7-S2 | Split out for clear testing. Adds the every-list check from P2-F9-S1. |
| OS-F7-S3 | [06 Import at the target](../02-design/06-transfer-and-import.md#import-at-the-target) | P1-F7-S2 | Retry on first push and new paths on re-run are lab findings. |
| OS-F7-S4 | [06 Import at the target](../02-design/06-transfer-and-import.md#import-at-the-target) | P1-F7-S2 | Same. |
| OS-F7-S5 | [06 Import at the target](../02-design/06-transfer-and-import.md#import-at-the-target) | P1-F7-S2 | Index wait follows #180. |
| OS-F7-S6 | [03 OpenShift](../02-design/03-content-pipelines.md#openshift) | P1-F8-S5 | Moved here: loading belongs to import, not to patching. |

---

### OS-F8 Patch and prove it

**Description.** Hosts patch with their normal tools: dnf, podman, bootc and OpenShift. Only where content comes from changes. Then one installed file is traced back to its vendor through every record. This is Gate 1.

**Feature AC.**
1. Given a package host and an image-mode host, when each is patched from the target store, then both reach the new version with their own tools.
2. Given one installed RPM on the package pilot and the image the image-mode pilot booted, when the trace runs, then all 16 links pass.

**Extra DoD.** Each patch path has a runbook that a target operator has followed once.

#### OS-F8-S1 Pilot hosts at a known older version — S
*As a* target owner, *I want* one package host and one image-mode host installed at an older version. *So that* we can prove a real upgrade.

- **Given** the pilot hosts, **when** they are built, **then** each runs a recorded older version of the test content.
- **Given** the package host, **when** its repo files are read, **then** they point only at the target store, with `gpgcheck=1`.

#### OS-F8-S2 Patch with dnf — S
*As a* service owner, *I want* my package host to patch with plain dnf. *So that* I keep the vendor's supported patch path.

- **Given** a carried advisory, **when** I run `dnf updateinfo list`, **then** it shows the advisory.
- **Given** that advisory, **when** I run `dnf upgrade --advisory <ID>`, **then** the new version installs and `rpm -K` passes.

#### OS-F8-S3 Run containers by digest — S
*As a* service owner, *I want* to pull approved images by digest from the target registry. *So that* containers run only vetted images.

- **Given** an image in my manifest, **when** I pull it by digest, **then** it pulls and runs.
- **Given** an image not in my manifest, **when** I pull it, **then** it isn't found.

#### OS-F8-S4 Upgrade and roll back with bootc — M
*As a* service owner, *I want* my image-mode host to update with `bootc upgrade` from the target registry. *So that* image-mode hosts patch through the same chain.

- **Given** the pilot, **when** I run `bootc switch` once and then `bootc upgrade` and reboot, **then** `bootc status` shows the new digest.
- **Given** an upgrade to a digest the host already has, **when** it runs, **then** the runbook checks `journalctl -t bootc`, because no pull happens.
- **Given** the upgraded host, **when** I run `bootc rollback` and reboot, **then** it returns to the old digest with no new crossing.

#### OS-F8-S5 OpenShift cluster settings point only inside — S
*As a* target owner, *I want* the generated cluster settings to name only the target registry. *So that* a cluster never tries to reach the internet.

- **Given** the loaded archive, **when** the IDMS, ITMS and CatalogSource are generated, **then** every registry they name is the target registry.

#### OS-F8-S6 Trace any file to its vendor — M
*As an* auditor, *I want* one command that walks an installed file back to its vendor. *So that* traceability is shown, not only claimed.

- **Given** the patched RPM, **when** the trace runs, **then** it checks 8 links, from the host's hash back to the acquisition record.
- **Given** the image the image-mode pilot booted, **when** the trace runs, **then** it checks the matching 8 links for the image.
- **Given** all 16 links pass, **when** the trace ends, **then** it prints `TRACE OK 16/16` and saves its output.

#### OS-F8-S7 Runbooks and Gate 1 sign-off — S
*As a* target owner, *I want* runbooks for patching, rollback and the trace, and a signed Gate 1 record. *So that* the next team can run it without us.

- **Given** the runbooks, **when** a new target operator follows them, **then** they patch, roll back and trace with no help.
- **Given** a passing trace, **when** Gate 1 is declared, **then** the plan's change log names who declared it and when.
- **Given** a change that adds or swaps an algorithm, **when** its merge request opens, **then** the [crypto inventory](../06-reference/crypto-inventory.md) is updated in the same change.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F8-S1 | [06 Deploy-time enforcement](../02-design/06-transfer-and-import.md#deploy-time-enforcement) (part) | P1-F0-S2, P1-F0-S3 | Pilot hosts only; the rest of the target is in OS-F7-S1. |
| OS-F8-S2 | [01 Design principles](../02-design/01-scope-and-assumptions.md#design-principles)<br/>[03 RHEL repositories](../02-design/03-content-pipelines.md#rhel-repositories) | P1-F8-S1 | Same. |
| OS-F8-S3 | [01 Design principles](../02-design/01-scope-and-assumptions.md#design-principles) (part) | P1-F8-S2 | Same. |
| OS-F8-S4 | [06 Deploy-time enforcement](../02-design/06-transfer-and-import.md#deploy-time-enforcement) | P1-F8-S3 | The journal check is a lab finding. |
| OS-F8-S5 | [06 Deploy-time enforcement](../02-design/06-transfer-and-import.md#deploy-time-enforcement)<br/>[03 OpenShift](../02-design/03-content-pipelines.md#openshift) | P1-F8-S5 | Loading moved to OS-F7-S6. |
| OS-F8-S6 | [02 One item, end to end](../02-design/02-architecture.md#one-item-end-to-end) (part) | P1-F8-S4 | Link names here are a summary; the PoC's trace defines L1 to L8 and B1 to B8. |
| OS-F8-S7 | Process | P1-F8-S4 | Gate 1 was declared by Joe on 2026-12-04. Keeping the crypto inventory current is new (P2-F9). |

---

### OS-F9 Carry module data for RHEL 8 and 9

**Description.** This feature is needed only when a target has RHEL 8 or 9 hosts. Those releases ship some software as module streams. Each bundle then carries the vendor's module data, cut down to the streams it holds. The work touches steps 1, 2, 4, 6 and 8. It stays one feature so a team can take it or leave it whole. The PoC could not build it. The lab had no RHEL 8 or 9 host and no room for one (issue #240).

**Feature AC.**
1. Given a RHEL 8 or 9 host and a bundle with a pinned stream, when the owner runs `dnf module list`, then it shows that stream and no stream the bundle lacks.
2. Given a pinned stream with a package missing, when acquire runs, then it fails and names the stream.
3. Given a package from a stream no entry pins, when vetting runs, then the package is rejected.

**Extra DoD.** Module data in a bundle is always cut from the vendor's signed copy, never written by hand. Each claim about `dnf` is measured on a real RHEL 8 host and a real RHEL 9 host.

#### OS-F9-S1 Spike: module data on a real host — S
*As a* catalog owner, *I want* to see what `dnf` does with whole, cut-down and missing module data. *So that* the design rests on measurements.

- **Given** a RHEL 8 host and a RHEL 9 host, **when** each reads a repository with no module data, **then** the spike records which stream `dnf` installs.
- **Given** module data cut down to one stream, **when** `dnf module list` runs, **then** the spike records what it shows and any warning.
- **Given** the filter tool options, **when** the spike ends, **then** one is chosen and it installs from the distro's own packages.

#### OS-F9-S2 The catalog names the stream — S
*As a* catalog owner, *I want* an RPM entry to name the module stream it pins. *So that* a reviewer sees which stream a baseline uses.

- **Given** an entry that pins modular packages, **when** it names no stream, **then** validation fails with its own error code.
- **Given** two entries in one baseline, **when** they pin two streams of one module, **then** the closure check fails and names both.
- **Given** an entry with a stream, **when** it merges, **then** the stream shows in the resolved manifest.

#### OS-F9-S3 Acquire keeps module data and proves each stream whole — M
*As a* DMZ operator, *I want* acquire to fetch the module data and check every pinned stream. *So that* a gap is caught before anything crosses.

- **Given** the vendor's signed index, **when** acquire fetches `modules.yaml`, **then** its hash matches the index or the job fails.
- **Given** a pinned stream, **when** the pins lack a package of that module build, **then** the job fails with `STREAM_INCOMPLETE` and names the package.
- **Given** a passing run, **when** the drop is sealed, **then** the module data is in it and in the acquisition record.

#### OS-F9-S4 Vetting checks module data again — S
*As a* vetting reviewer, *I want* the enclave to check streams itself. *So that* a stray stream never reaches the approved store.

- **Given** the module data in a drop, **when** vetting runs, **then** its hash is checked against the signed index again.
- **Given** a modular RPM, **when** its header names a stream no entry pins, **then** it is rejected with its own error code.
- **Given** a passing modular RPM, **when** its record is written, **then** the record names the module, stream, version and context.

#### OS-F9-S5 Bundle repositories carry cut-down module data — M
*As a* target owner, *I want* each bundle repository to carry module data for its streams only. *So that* my hosts see exactly what the bundle holds.

- **Given** a lock with a pinned stream, **when** the bundle builds, **then** the repository's index lists module data for that stream.
- **Given** a module whose default stream is not carried, **when** the bundle builds, **then** the default is left out.
- **Given** the built bundle, **when** the rehearsal runs `dnf` in a container of the same RHEL major version, **then** every baseline solves from the bundle alone.
- **Given** the bundle's hash list, **when** import checks it, **then** the module data is covered like any other file.

#### OS-F9-S6 Prove it on RHEL 8 and RHEL 9 pilots — S
*As a* service owner, *I want* a RHEL 8 and a RHEL 9 pilot patched from a bundle's stream. *So that* module streams are proven, not assumed.

- **Given** each pilot, **when** `dnf module list` runs, **then** it shows the pinned stream as the one in use.
- **Given** a newer build of the same stream in the next bundle, **when** the pilot patches, **then** it moves to that build and stays on the stream.
- **Given** the patched package, **when** the OS-F8 trace runs, **then** all 8 RPM links pass.

**Map**

| One-shot story | Design | PoC stories | Note |
|---|---|---|---|
| OS-F9-S1 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | None | A spike first: the lab measured nothing here. |
| OS-F9-S2 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9)<br/>[03 The catalog](../02-design/03-content-pipelines.md#the-catalog) (part) | None | Extends OS-F1-S2's schema and OS-F1-S5's closure check. |
| OS-F9-S3 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | None | Extends OS-F2-S4. Uses its signed-index check. |
| OS-F9-S4 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | None | Extends OS-F4-S1 and OS-F4-S3. |
| OS-F9-S5 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | None | Extends OS-F6-S2 and OS-F6-S3. The PoC's index kept errata only. |
| OS-F9-S6 | [03 Module data](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) | None | The PoC noted the gap on its AlmaLinux 10 pilot (P1-F8-S1). |

---

## 6. Not in Phase 1

These wait for Phase 2 on purpose. A production team should know they are open.

**Phase 2 features (from the Phase 2 plan)**

| Item | What it adds |
|---|---|
| P2-F1 | Signing keys in an HSM. |
| P2-F2 | SBOMs for RPMs and raw files, Trivy scans, licence checks and a readable review view. |
| P2-F3 | Signed attestations for each stage. |
| P2-F4 | Lock file baselines. |
| P2-F5 | Signed bundles. |
| P2-F6 | An import that fails closed on any missing signature. |
| P2-F7 | Every target, not just the first. |
| P2-F8 | SLSA Build L1 and L2 for the bundle and the job images. Gate 2 tests it. |
| P2-F0 | Three research spikes that run first: Nexus proxy repositories, Sonatype Firewall and Lifecycle, and keys and certificates. The keys spike also answers post-quantum questions. |
| P2-F9 | Ready for post-quantum signing. S2 adds ML-DSA-87 beside ECDSA P-384, with a verify policy setting. S3 puts all signing behind one wrapper. Gate 2 tests it. S1's record changes are folded into this plan's ACs. |
| D1, D2, D3 and D5 (drafts) | An auditor account, acquisition records in the bundle, the repo naming the bundle, and signed records. |

Phase 3 work waits too: change-only bundles, recall lists, drift checks and SLSA Build L3, which Gate 3 tests. So do P2-F9-S4 and S5: a post-quantum readiness view, and dual-signed recall lists and provenance. [Phases 2 and 3](03-phase-2-and-3.md) lists it all.

**Design rules not yet in a plan**

The design asks for these, and no story builds them yet. Joe placed them all in Phase 2 on 2026-12-06.

| Rule | Phase |
|---|---|
| Send any CVE on the Known Exploited Vulnerabilities (KEV) list to approval. | Phase 2, with the P2-F2 scans. |
| Send an item to approval when its vendor publishes no hash and no signature. | Phase 2, with P2-F2. |
| One sign-off on each bundle's summary. | Phase 2, with the P2-F5 signed bundles. |
| A second malware engine and YARA rules. | Phase 2, with P2-F2. |
| A separate media verifier, the read-only step and the root digest on the form. | Phase 2, with P2-F5 and P2-F6. |

**Open issues left for Phase 2**

The lab keeps a few more issues open for its own Phase 2. This plan builds their fixes into Phase 1 stories, so they are not in the table. They are #62 (OS-F1-S3), #95 (OS-F4-S3 and OS-F5-S5), #96 (OS-F2-S5), #180 (OS-F7-S5) and the record inputs of #144 (OS-F5-S3).

| Issue | Why it waits |
|---|---|
| #219 | Enforce the 14-day wait in code. Phase 1 has the written rule only. |
| #135 | A lighter reviewer page for very large images. |
| #97 | Scan the scanner-feed archive that hits ClamAV's limit, instead of marking it not checkable. |
| #139 | An issue when a drop check fails, not only when an item is rejected. |
| #163, #169, #170, #171 | Two rollback cases beyond OS-F7-S5: the commit itself fails, or the run is cut off. Related checks too. |
| #164 | Import images built for more than one platform. |
| #165 | Bake the import tool into the target image. |
| #156, #166 | Media job hardening. |
| #109 | The DMZ holds a registry push login. |
| #119, #116, #144 (the parked review findings), #184, #188, #212, #210 | Smaller hardening and follow-ups from final reviews. |

Lab rebuild issues (#194 to #202, #206, #209, #211, #213, #217) don't apply to a production build.

## 7. How this was cut

- **Start from the as-built, then match the deck.** Each PoC story was placed under the deck step whose outcome it serves. The deck's eight steps became the eight features.
- **Lessons became stories or ACs.** Where the PoC fixed something late, the fix is in the first story that needs it. Examples are the own hash check, the closure check, published-port blocking and picking the bundle from the build record.
- **Lab work was dropped.** Lab-only stories (P1-F0-S6, P1-F0-S7, P1-F1-S6), the PXE host and the media image scripts are left out. The lab's host stories (P1-F0-S0, P1-F0-S1) have no story here: each feature builds its own hosts from code (DoD 1). Production terms replace lab names.
- **Where it differs from the deck:**
  - The policy decision (P1-F4-S7) is in step 5, not step 4. The deck's step 5 says "people decide risky items", which is the policy's job.
  - The manifest bot and lock (P1-F1-S8) are in step 6, not step 1. A lock is built from approved content, so it can't come first.
  - The zone firewall (P1-F0-S4) is in step 3, and the target hosts (P1-F0-S2) are in step 7. The deck already shows P1-F0 beside those steps.
  - Loading OpenShift content into the target registry is in step 7, not step 8. It is an import, not a patch.
- **Hardening follow-ups stay in Phase 2.** Some, like import rollback (#163, #169), a production team may want to pull forward. That is a call for the team's risk owner.
- **Story count.** There are 63 stories, against the PoC's 52. One pair is the purge of rejected items, built late in both (OS-F5-S10, P1-F5-S3). The extras are lessons split into their own stories, plus two production needs the lab didn't have (OS-F3-S6, OS-F5-S7). Three more were pulled forward from Phase 2 (OS-F5-S8, OS-F5-S9, OS-F6-S8). Five open lab issues are folded into stories as ACs (section 6). OS-F9 adds six more stories for a team with RHEL 8 or 9 hosts.
- **Decided by Joe on 2026-12-06.** Six calls aligned this plan with the design. Promotion stops on an OpenShift image that no pin reaches, and vetting flags it. Waivers and scan exceptions are separate, and the security officer approves both. The policy has three outcomes: block, approval and auto. Design rules that no story builds go to Phase 2 (section 6). Configuration management writes media for official builds, and a target owner for development and incremental test builds. The licensed GitLab tier is Ultimate.
- **Module data (Joe, 2026-12-06).** The lab could not test RHEL 8 and 9 module streams, for lack of hosts and room. A production team does it in Phase 1, as OS-F9.
- **Decided by Joe on 2026-12-04.** Four calls changed this plan. The owner relock moved into Phase 1 (OS-F6-S8, from #223). Required approvals moved into Phase 1 on a licensed GitLab (OS-F5-S8, from draft D4). Nexus Pro in an air gap is not a blocker, because Sonatype offers a waiver. The store lock moved into Phase 1 (OS-F5-S9, from #158); the PoC's memory-driven windows were a lab limit and are left out.
