# What Phase 1 proved

This page says what Gate 1 showed and did not show. It is for anyone deciding how far to trust the proof of concept. Joe declared Gate 1 on 2026-12-04, and Phase 1 is done.

## What Gate 1 asked for

Gate 1 is the test at the end of Phase 1. A pilot must patch from a bundle that came through the whole chain. The plan asks for two pilots: a package-mode host that uses `dnf` and an image-mode host that uses `bootc`. The test was a walk that follows one installed file and one booted image back to the vendor. See [phases and gates](../07-roadmap/01-phases-and-gates.md).

## What was proven

The record is the walk on 2026-11-30, plus the close-out stories that merged on 2026-12-04. Page [09](../03-as-built/09-pilots-and-gate-1.md) holds the proofs and the checks behind them.

```mermaid
flowchart LR
  F["Installed file<br/>/usr/sbin/nginx<br/>on tgta-pilot01"] -->|"L1, L2"| PK["The package<br/>nginx-core"]
  PK -->|"L3, L4"| BU["Bundle<br/>target-a-2026.11-3<br/>and its lock"]
  BU -->|"L5"| MR["Manifests merge request !15"]
  BU -->|"L6"| VR["Vetting record<br/>three copies agree"]
  VR -->|"L7"| AR["Acquisition record<br/>that crossed in"]
  AR -->|"L8"| K["The vendor's GPG key<br/>= the catalog's pinned key"]
```

*Each link compares a hash, a digest or a commit with the next link's value. The image that tgta-pilot02 booted has its own eight links, B1 to B8. They end at the vendor's cosign key.*

- **The chain is intact.** The walk checks 16 links. On 2026-11-30, walk 3 printed `TRACE OK 16/16 links`. The store and the branch heads were the same before and after.
- **A broken chain fails.** The same play on a file that no package owns failed at L1, as it should.
- **The runbook matches the play.** Claude walked L1 to L8 by hand with only the runbook. Every value matched the play's.
- **Both pilots patch from target A's store.** The dnf pilot, the container pilot and the bootc upgrade and rollback ran live on 2026-11-30. OpenShift operator images are served from target A's own registry, and each one answers by digest.
- **A real vendor release crossed the whole path.** On 2026-12-04, GitLab EE 19.6.2 reached target A ([#216](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/216)). Renovate opened the DMZ merge requests. At the manifests step the bot found nothing to change, so the owner's merge request !19 added the entries, with a lock built by hand ([#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223)). Build job 1483 sealed bundle `target-a-2026.12-1`. The import ended with 5 repos, 118 RPMs and 4 images.
- **Two design risks were settled.** oc-mirror works from the approved registry alone, and `dnf updateinfo` works from the raw repository.

## What it did not prove

These limits are as real as the wins. Each is also in the [risk list](../07-roadmap/04-risks-and-open-questions.md).

### Trust and evidence

- **The chain is unsigned.** Every `PASS` is a hash match. It shows that records agree, not who wrote them. Signing is Phase 2.
- **The custody log is chained, not signed.** It finds a change in the middle, but whoever can write the file could rewrite it all ([page 11](../03-as-built/11-lab-vs-production.md)).
- **Images are not signed.** The bundle carries no image signatures. Vetting checked the digest, and the pull proves it. No host checks an image signature.
- **Two links are matched by time.** L3 and B3 pick the bundle by the install time, because no hash can prove which bundle served an install.
- **The walk needs vetting access.** L5, L7 and L8 read the vetting hosts, and so do B5, B7 and B8. A reader inside target A can't do them in production.
- **One file per walk.** A pass shows the chain is intact for that file. It is not a safety rating.

### Gaps in the manifest and closure steps

- **A new product needed hand work.** The bot didn't add GitLab EE to the manifest, and the owner built the lock by hand ([#223](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/223), [page 09](../03-as-built/09-pilots-and-gate-1.md)).
- **Closure is solved against bootc images.** A bundle passed closure yet could not install the runner on the package pilot. Only a package host's own install proves it ([page 09](../03-as-built/09-pilots-and-gate-1.md)).

### What was not tried

- **Modules are untested.** The lab has no RHEL 8 or 9 host, and EL10 has no module data. So errata survive, but module streams are unproven. The lab has no room for such a host. The [design](../02-design/03-content-pipelines.md#module-data-for-rhel-8-and-9) says how production does it in Phase 1.
- **The pilots are small.** There is one host of each kind. A second of each has not been tried.
- **GitLab EE 19.6.2 was not installed on a pilot.** Joe chose not to. The pilots only checked the downloaded RPM and the image digest.
- **No cluster applies the OpenShift files.** The lab has no cluster. The files are checked as text and as pulls.
- **Unattended upgrades are unproven.** The update timer is masked, and a pull by tag still works ([page 09](../03-as-built/09-pilots-and-gate-1.md)).

### Controls the lab stands in for

- **The lab is one PC.** The firewall is a host firewall. [Lab versus production](../03-as-built/11-lab-vs-production.md) lists each stand-in.
- **Two paths go around the firewall.** The provisioning VM and the registry push login are outside the zones ([#109](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/109), [page 11](../03-as-built/11-lab-vs-production.md)).
- **The Nexus terms are unconfirmed.** Sonatype's written terms for air-gapped use are an open item. Without them, a production store could go read-only ([page 11](../03-as-built/11-lab-vs-production.md)).
- **No required approvers.** The lab's GitLab edition has one approver account, `root`. A Maintainer can still merge a change to the approver file ([page 11](../03-as-built/11-lab-vs-production.md)).
- **Secrets are plain files.** The secrets key is a file on vet-store01, and it has no designed home ([page 11](../03-as-built/11-lab-vs-production.md)).
- **Quiet windows are not enforced.** People and docs keep them. Enforced controls are Phase 2 ([#158](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/158)).

## What carries into Phase 2

Two items cross the gate. One is the live proof for F1-S8's AC8, a real upstream release ([#151](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/151)). The other is the issues labelled `phase-2`.

Two things must happen before Phase 2 starts. The public copy of the repository needs a scrub ([#217](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/217)), and the three P2-F0 research spikes must run.

Phase 2 adds the two signing keys, signed records and an import that fails closed. Its gate test is that an unsigned, altered, wrongly signed or replayed bundle is refused. [Phases 2 and 3](../07-roadmap/03-phase-2-and-3.md) lists the stories.

## Where to go next

- [Phases and gates](../07-roadmap/01-phases-and-gates.md) has the Gate 1 record in full.
- [Risks and open questions](../07-roadmap/04-risks-and-open-questions.md) lists what is still unproven.
- [The whole path](02-the-whole-path.md) shows where each limit sits.
