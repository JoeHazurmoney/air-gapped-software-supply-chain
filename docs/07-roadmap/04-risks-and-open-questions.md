# Risks and open questions

This page lists what is still unproven or unfinished. It is for anyone deciding what to trust or build next. It draws on the first design's risk list, the as-built pages' "Limits and open items" sections, and the phased plan. Risks that the build closed are listed once, below, and then left out.

Each open item names the phase that is meant to close it. "Phase 2" means the signing and fail-closed work on [page 03](03-phase-2-and-3.md). "Production" means a decision that only a real deployment can make. "Lab only" means a stand-in that the lab needs and production would replace.

The last column names a story or issue where the plan or an as-built page gives one. Other labels, such as "Phase 1 limit", "Not planned yet" and "Production design", are this page's own classification. They are not plan commitments.

## Where the open items sit

```mermaid
flowchart LR
  A["Acquire (DMZ)<br/>egress not limited<br/>job secrets: scoped, not removed"] --> X1["Crossing 1<br/>host firewall, not an appliance<br/>PXE and registry login go around it"]
  X1 --> V["Vet<br/>scan limits, broad exceptions<br/>records unsigned"]
  V --> P["Promote<br/>auto items trust the record<br/>no cleanup of approved-docker"]
  P --> B["Bundle<br/>no signature<br/>closure proof vs bootc baseline"]
  B --> X2["Crossing 2 and import<br/>rollback gaps, one platform<br/>interrupted run not rolled back"]
  X2 --> T["Pilots and the Gate 1 walk<br/>every PASS is a hash match<br/>modules unproven on EL 8 and 9"]
  CT["Across the chain<br/>vendor terms for air-gapped use<br/>OCP 5.x, time sync, customer-side risks"] -.-> A
```

## What the build closed

These risks and questions from the first design no longer need tracking.

- **oc-mirror from the approved registry.** Settled by P1-F6-S4. A spike ran it with the approved registry as the only source, and the fallback was not built. P1-F8-S5 then loaded the archive into target A's registry with no internet.
- **RHEL errata as static repos.** `dnf updateinfo` works from the raw repository (P1-F8-S1). Module streams are a separate item below.
- **The hub and Satellite questions (first design Q1 to Q4, and R8).** Closed. The design vets once and uses no Satellite (plan decision P.15).
- **First-load size (R7).** Measured in Phase 1. See [lab versus production](../03-as-built/11-lab-vs-production.md).
- **Scanner database staleness (R13).** Now recorded. Each vetting page shows the database's feed drop, build date and age.
- **Cold start after a power loss.** P1-F0-S6 found that the lab's DHCP started before its network interface existed. It now waits for the interface. A full shutdown and start-up kept all data and passed every check.
- **Incomplete drops piling up on the intake.** The intake job records an unsealed drop, then removes it 24 hours after its newest file (P1-F3-S2).
- **Nexus telemetry in the lab.** Issue [#33](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/33) settled it. The lab lets Nexus's telemetry out to Sonatype, and nothing else. The production terms stay open, below.
- **Re-scanning in the target.** Vetting once replaced the target re-scan and second approval.

## Open: trust and signing

These are known gaps in Phase 1. Phase 2 closes most of them.

| Item | What is the gap | Where it stands |
|---|---|---|
| Vetting records are unsigned | Nothing proves a record is unaltered except git history. Any Developer on `bundles` can push to the `vetting` branch. Force-push is off, so history keeps every change. | Phase 2 (P2-F3) |
| Bundles carry no signature | A hash list proves a bundle is whole. It does not prove who built it. | Phase 2 (P2-F5) |
| Images are not signed in the bundle | Vetting checked the digest, and the pull proves it. No host checks an image signature. | Phase 2 |
| The Gate 1 walk is unsigned | Every `PASS` is a hash match. It shows that records agree, not who wrote them. | Phase 2 (D5) |
| L3 and B3 match by time | No hash proves which bundle served an install. | Phase 2 (D3) |
| The walk needs vetting access | L5, L7, L8, B5, B7 and B8 read the vetting hosts. A reader inside target A can't do them in production. | Phase 2 (D2) |
| No required approvals on the lock | Manifests MR !15 merged with no approvals. The walk reports it as a note. | Phase 2 (D4) |
| Auto items trust the vetting record | A fooled or broken vetting job could write a `passed` record. Promotion still moves only bytes that are in quarantine. | Phase 2 signing |
| `started_by` is not an approval | For the hourly schedule it names the schedule's owner. Promotion adds the approver in the record's `approval` block. | Production design |
| No registry block-list on the pilot | The pilot has no route out and every name is fully qualified. A drop-in that blocks other registries is Phase 2 hardening. | Phase 2 |

## Open: post-quantum readiness

Joe added these on 2026-12-07, with feature [P2-F9](03-phase-2-and-3.md#p2-f9-ready-for-post-quantum-signing). The goal is that the chain never holds customers back when they move to post-quantum cryptography. [Page 15](../02-design/15-pqc-readiness-example.md) maps the posture. Items marked "reported" come from a vendor or a news report, not a check of our own.

| Item | What is the gap | Where it stands |
|---|---|---|
| cosign lags on PQC | Reported: cosign signs and checks ML-DSA only for loose files (`sign-blob` and `verify-blob`). Container signature policy files have no PQC. The public Sigstore services have none either. | Phase 2 (P2-F9-S3). The wrapper may call OpenSSL 3.5 directly. |
| Validation lags the algorithms | Customers who require FIPS-validated modules need ML-DSA inside one. Reported in November 2026: the OpenSSL FIPS provider's certificate #5586 covers ML-KEM and ML-DSA. Red Hat reports its RHEL validation is in progress. | Spike P2-F0-S3, then the production HSM choice |
| HSM support varies | Reported: Thales Luna 7.9, Entrust nShield 13.8 and Utimaco ship ML-DSA. No YubiHSM 2 support was found. SoftHSM2 support for the lab is not confirmed. | Spike P2-F0-S3 |
| LMS keeps state | Each LMS key signs a fixed number of times. Backups, clones and failover can reuse a one-time key, which breaks it. | Not planned. Firmware only, if ever |
| Vendors move at their own pace | Red Hat's PQC-signed RPMs are a technology preview in RHEL 10.1, not for production. Other vendors have no date. The chain can only check what vendors sign. | Phase 2 (P2-F9-S1 tests Red Hat's RPMs) |
| Old targets may never check PQC | RHEL 8 may never verify an ML-DSA signature. | By design. The import station checks on their behalf. |
| TLS defaults fall short of CNSA 2.0 | New defaults use ML-KEM-768 in a hybrid, not ML-KEM-1024. Reported: Squid, GitLab's bundled nginx and Nexus's Java TLS have no PQC TLS yet. | Not planned. TLS is lower priority than signing. |
| Standards are still moving | Composite signatures and hybrid rules are not settled. NIST IR 8547's final dates are reported to hold, but its page does not show them. | Watch. Dual independent signatures avoid betting on one format. |
| 2030 for software signing | CNSA 2.0 asks for PQC software signing only, by 2030. A classical root that outlives 2030 needs a PQC root beside it. | Phase 2 posture, Phase 3 drill |

## Open: network and isolation

| Item | What is the gap | Where it stands |
|---|---|---|
| The firewall is a host firewall | Firewalld on each lab host stands in for the firewall the design draws between zones. It was proven live on 2026-11-28. | Production: a firewall appliance |
| The walls trust source addresses | On a flat switch, a root user on acquire01 could claim another host's address. A real deployment separates zones by interface or VLAN. | Production |
| Two paths go around the zones | The PXE VM and the registry's push login sit outside them. acquire01 holds that login, so full control of it could push a changed host image ([#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109)). | Lab only, with a Phase 2 candidate |
| The DMZ's egress is not limited | acquire01 can reach more than the catalog's sources. Production would limit it to the vendor sources. | Production |
| A drop job can still see its secret | Scoping limits the damage to one job's needs. A compromised drop job still holds the intake password, because it has to push. | Phase 3 (P3-F8, per-run credentials) |
| An untagged job could get protected variables | The shared runner takes untagged jobs. A Maintainer who adds one on a protected branch could reach the variables. The intake has the same gap. | Production |
| Vetting reads hostile content next to Nexus | This is the P.14 exception. The scan runs in the vetting job's own container, not in a disposable worker with no network. | P1-F0-S4 or Phase 2 |
| The key and the data share a host | Root on vet-store01 reads both. | Production |
| In the lab, `root` can merge an exception | Production needs a named security owner as the only Maintainer. | Production |

## Open: vetting limits

| Item | What is the gap | Tracked in |
|---|---|---|
| An exception covers more than one file | It waives its signature in any file of the product and stays for later updates. A real threat that matches the same name would pass. | Phase 1 limit |
| On a whole-repo entry, an exception covers every package | Keep such a list short. No active entry uses `whole_repo` now. | Phase 1 limit |
| The `grype-db` archive is `not-checkable` | Its unpacked size is over ClamAV's budget (`SCAN_LIMIT`). It needs approval every week. | [#97](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/97) |
| OpenShift images that no pin reaches are counted, not rejected | An OpenShift `passed` stays weaker than an image `passed`. | [#95](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/95) |
| A promoted image or OpenShift set can't be re-vetted | The re-vet fails with a 404, because the vetting account can't read `approved-docker`. | [#143](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/143) |
| Hostile-content hardening | The tar reader, the `primary.xml` parse memory in acquire, and a blank exception reason. | [#119](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/119), [#96](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/96) |
| Keyless signatures can't be checked offline | Many open-source projects sign keyless with Sigstore, as syft and grype do. Checking one needs a trust root and transparency-log data inside the enclave. Until then the job checks them by hash. | Phase 2's trust work fits this, per the as-built page |
| Large files | A file over 2 GiB minus 1 byte is `not-checkable`. PCRE subsignatures skip files over 100 MB. | Phase 1 limit |
| A distro the scan database doesn't cover | It is not "no findings". The page and the record show coverage for each scan. | Phase 1 limit |
| The full SBOMs and scans expire after 30 days | `VET_AGAIN=<drop>` writes them again. The page and the records stay in git. | Phase 1 limit |
| A big image page is heavy | The image drop's page is 35 MB. A small VM could not open it. | [#135](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/135) |
| The secret scan covers images only | An RPM gets an SBOM and a vulnerability scan. | Not planned yet |

## Open: bundles, import and the pilots

| Item | What is the gap | Tracked in |
|---|---|---|
| Import rollback | A failed alias check leaves the import half done. An interrupted run (ssh drop, `SIGTERM`) is not rolled back. One live run reported a false `ROLLBACK_INCOMPLETE`. | [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163), [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169), [#171](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/171), [#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180) |
| One platform per image | A duplicate `(catalog, ref)` is refused. | [#164](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/164) |
| The closure proof covers bootc baselines only | A package-mode host needs its own baseline. Bundle -3 lacked `tar` for the runner, and a catalog change fixed it. | Phase 1 limit |
| The closure container reached its memory cap | A larger bundle might be killed. The import would then fail closed with `NOT_CLOSED`. | Phase 1 limit |
| The bundle build's memory peak sat at its cap | Most of it is page cache. The next live build should sample `anon` memory too. | Phase 1 limit |
| Nothing prunes old bundles | Each bundle is about 7.6 GB. A person prunes by a written step. | Phase 1 limit |
| A retry keeps the old job variables | A retried write-media job failed `BAD_NAME` on 2026-12-04. Play a fresh manual job. | Phase 1 limit |
| An owner can't add a new product to a locked manifest | A plain owner merge request fails `check-lock` with `LOCK_STALE`. | [#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223) |
| Several paths are not proven live | Re-tagging `stable`, the wrong-password 401 ping, names with `+` or `^`, restoring a moved tag, and the Docker v2 `dir:` copy. | [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163) |
| Only one host of each kind | One package-mode pilot and one image-mode pilot. A second of either has not been tried. | Not planned yet |
| No cluster applies the OpenShift files | The lab has no cluster, so the IDMS and CatalogSource are checked as text and as pulls. A CRC or SNO cluster is a stretch item. | Stretch item |
| Module streams on RHEL 8 and 9 | Not testable on EL10. The risk is half proven: errata yes, modules no. A RHEL 8 or 9 host is needed. | Needs a host |
| A later AlmaLinux build is unproven | When a later bundle moves `:stable`, a plain `bootc upgrade` should patch the pilot. Record it when it happens. | Next bundle |
| The update timer stays masked, and there is no automatic rollback | Unattended upgrades are not proven. A vendor image that fails to boot needs the console. | Phase 1 limit |
| `dnf` output is parsed | The checks matched on dnf4. A move to dnf5 may need a fix to the patterns. | Phase 1 limit |

## Open: the control plane and Renovate

| Item | What is the gap | Tracked in |
|---|---|---|
| The live proof for the manifest bot | An owner's edit plus `relock` on a live merge request, and a bump with no hand steps. | [#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151) |
| Renovate's live run found one gap | A base-branch override did not take effect on a manual run. The gitlab-runner leg did not run live. | [#212](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/212) |
| Renovate covers 13 products | It can't find the AlmaLinux AppStream pair, oc-mirror, the OpenShift sets or the Snort rules. `catalog/RENOVATE.md` lists every limit. | Phase 1 limit |
| The enclave's catalog pipeline is weaker than the DMZ's | It does not run `check_closure.py`. Only RPM closures are checked at all. | Phase 1 limit |
| A bot merge request's CI file comes from its branch | Anyone who can push a `manifest-bot/*` branch could change it. The owner who merges is the guard. | Production design |
| The 14-day release-age rule is written, not enforced | The lab does not yet block a younger release. | [#219](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/219) |
| GitLab backups stay on the GitLab host | A restore needs the same GitLab version. | Production |

## Open questions

No source answers these yet.

1. **oc-mirror for OpenShift 5.x.** OpenShift 5.0.1 came out as stable on 2026-11-04. Its client directory had no oc-mirror tarball, only `openshift-client-*`. The lab stays on 4.22. It is on the plan as a Phase 2 question under P2-F7.
2. **Time sync for the production installer.** The plan lists it as a Phase 2 question under P2-F6, with no detail. The sources do say how the lab's pilots keep time: a prep play points chrony at the lab's time source, because the vendor's pool is not reachable from the enclave. A production installer needs its own answer.
3. **Sonatype's written word on air-gapped Nexus Pro.** Nexus 3.97.0 and later send daily telemetry, and the instance goes read-only after a grace period without it. The lab sends only that. Production Pro relies on Sonatype's air-gapped terms, and the written confirmation is pending. Joe is asking, with the P2-F0-S2 questions.
4. **Where Nexus proxy repositories fit.** Some targets need language packages with deep dependency trees. P2-F0-S1 asks which uses a proxy serves. It also asks whether the chain's rules still hold.
5. **What Sonatype Firewall and Lifecycle would replace.** P2-F0-S2 asks whether we rebuilt something we could buy, or whether these tools add depth. Firewall's formats beyond Maven, npm, PyPI and NuGet are unconfirmed.

## Risks from the first design that the lab never tested

The first design was written for a customer environment. The proof of concept ran in a home lab and could not test these risks. They stay open for any production team. The first design's [risk list](../superpowers/history/first-design/14-risks-and-open-questions.md) has the full wording.

| Risk | Why it still matters |
|---|---|
| vSphere 7 reached the end of general support on 2025-10-02 | Without an extended support agreement, no new fixes ship. The plan is vSphere 8, or a move to OpenShift Virtualization. |
| Windows 10 reached end of support on 2025-10-14 | Patches need paid yearly ESU licences, with a key activated on each device. |
| MDT is retired | Bare-metal Windows builds that use it need a new tool. |
| Windows Server 2016 extended support ends in January 2027 | Check which Windows Server versions are in use. |
| The media acceptance rules for file types | Nested archives and OCI layouts may not pass the customer's rules. This is settled before tooling is built. |
| cosign 3.x bundle format and Nexus referrers | Untested. The first design asks for a spike that signs, discovers, moves and verifies end to end. Phase 2 signing needs it. |
| Manual vendor downloads | Cisco, Juniper, Palo Alto and Broadcom files are a human-error point. The downloader captures the vendor hash into the merge request. |
| Scanner disagreement and noise | Findings from Red Hat and OpenShift images can swamp reviewers. The first design says to run policy report-only for one cycle. The PoC's bootc image has about 32,000 findings in each view. |
| Staffing and separation of duties | The design assumes distinct admin, security, approver and change-management roles. Check that headcount supports two-person rules. |
| Algorithm transition | The stronger suite has arrived: FIPS 203 to 205 and CNSA 2.0. A PKI alone does not swap algorithms. P2-F9 plans dual signatures and a policy setting. See [post-quantum readiness](#open-post-quantum-readiness). |
| An integration lab for the air-gap rehearsal | The first design asks whether there is budget and space for one. The PoC's lab was built, but a repeatable quarterly rehearsal was not. |
| Records retention and key custodians | Does one year of retention satisfy the customer's rules? Who holds the keys on each side? |

## Where to go next

- [Phases 2 and 3](03-phase-2-and-3.md) lists the stories that close many of these items.
- [Lab versus production](../03-as-built/11-lab-vs-production.md) says where the lab stands in for production.
