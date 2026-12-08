# Documentation

This is the front page for the documentation set. Start here, pick the reading path that fits you, and follow the links.

## The project in five lines

- Some networks have no link to the internet, and they still need software and patches.
- This project designs one controlled path that brings software into them.
- Each file is fetched once, vetted once and approved by a person where policy asks.
- Each target gets a bundle with only the software it runs, and the build checks the bundle is complete.
- A home lab proves the path. It is not a production system. Phase 1 is done, and Joe declared Gate 1 on 2026-12-04.

## The whole path

```mermaid
flowchart LR
  V["Vendors<br/>on the internet"] --> D["DMZ<br/>acquire and seal"]
  D -->|"crossing 1<br/>one-way push"| E["Vetting enclave<br/>intake, vet, approve,<br/>build a bundle"]
  E -->|"crossing 2<br/>one-way media"| T["Target<br/>import and serve"]
  T --> H["Hosts patch<br/>from the target's store"]
```

*A later gate never trusts an earlier one. [The whole path](01-overview/02-the-whole-path.md) has the full picture, with each stage linked.*

## Reading paths

### A new teammate

1. [Purpose](01-overview/01-purpose.md): the problem, in plain words.
2. [The whole path](01-overview/02-the-whole-path.md): one file's trip, start to finish.
3. [Follow one release end to end](04-runbooks/follow-one-release-end-to-end.md): the same trip as a story you can follow.
4. [Glossary](06-reference/glossary.md): the terms and tools, so you can read the rest.
5. [What Phase 1 proved](01-overview/04-what-phase-1-proved.md): where the work stands.

### An operator

1. [The whole path](01-overview/02-the-whole-path.md): orientation, before you pick a job.
2. [Runbooks](04-runbooks/README.md): pick the job you need.
3. [Follow one release end to end](04-runbooks/follow-one-release-end-to-end.md): the whole trip, with each job in order.
4. [Plan work around the quiet windows](04-runbooks/plan-work-around-the-quiet-windows.md): when changes and check runs are banned.
5. [Approve and promote content](04-runbooks/approve-and-promote-content.md): the step that needs a person.
6. [Error codes and what to do](06-reference/codes.md): look up a code a tool printed.
7. [Glossary](06-reference/glossary.md): the terms and tools.

### An approver

1. [The whole path](01-overview/02-the-whole-path.md): where your decision sits, and what comes before it.
2. [Read a vetting verdict](04-runbooks/read-a-vetting-verdict.md): what `passed`, `rejected` and `not-checkable` mean.
3. [Approve and promote content](04-runbooks/approve-and-promote-content.md): the steps for your decision.
4. [Approval and findings](02-design/05-approval-and-findings.md): the policy behind it.

### A target owner

1. [The whole path](01-overview/02-the-whole-path.md): what reaches your target, and how it is checked.
2. [Target A's local store](03-as-built/06-target-a-store.md): what the lab built for a target.
3. [Patch a dnf host](04-runbooks/patch-a-dnf-host.md): the steps for a package-mode host.
4. [Upgrade an image-mode host](04-runbooks/upgrade-an-image-mode-host.md): the steps for an image-mode host.
5. [Walk the Gate 1 chain by hand](04-runbooks/gate-1-trace.md): trace one file back to its vendor.

### A reviewer of the design

1. [Purpose](01-overview/01-purpose.md): the goals the design serves.
2. [Design](02-design/README.md): the production design, page by page.
3. [As built](03-as-built/README.md): what the lab proved, and where it differs.
4. [Where the lab stands in for production](03-as-built/11-lab-vs-production.md): each stand-in and why.
5. [Risks and open questions](07-roadmap/04-risks-and-open-questions.md): what is still unproven.
6. [Phases and gates](07-roadmap/01-phases-and-gates.md): what each gate proves.
7. [Post-quantum readiness](02-design/15-pqc-readiness-example.md): how the design gets ready for post-quantum signing.

### Someone rebuilding the lab

1. [The rebuild guide](05-rebuild/README.md): what you need and the order of the stages.
2. [Lab hosts](06-reference/lab-hosts.md): the hosts you will build.
3. [Where the code is](06-reference/where-the-code-is.md): a map of the repository.
4. [Lab versus production](03-as-built/11-lab-vs-production.md): what changes on real hardware.
5. [Start up and shut down the lab](04-runbooks/start-up-and-shut-down-the-lab.md): how to run it once it exists.

## The sections

| Section | What it holds |
|---|---|
| [01 Overview](01-overview/README.md) | The purpose, the whole path, the small wins and what Phase 1 proved. |
| [02 Design](02-design/README.md) | The design as it should work in production. |
| [03 As built](03-as-built/README.md) | What the lab built and proved, stage by stage. |
| [04 Runbooks](04-runbooks/README.md) | The steps for each job, with its scope. |
| [05 Rebuild](05-rebuild/README.md) | How to build the lab from a bare PC. |
| [06 Reference](06-reference/README.md) | The glossary, codes, lab hosts, code map, firewall policy and cryptography inventory. |
| [07 Roadmap](07-roadmap/README.md) | The phases, the backlog, and the open risks. |

## Two other folders

- [presentation](presentation/README.md) builds the show-and-tell slide deck for Phase 1. It follows one GitLab release from the vendor to a patched server.
- [superpowers](superpowers/history/README.md) holds plans, specs and history. It is the record of how the work was done. It is kept word for word, so the writing rules do not apply there.
