# Where the code is

This page is a map of the repository. It is for a newcomer. It shows which folder holds what, where the tests live, and how to run the checkers.

Most of the work is in two folders. `lab/` holds the code that builds and runs the proof of concept. `catalog/` holds the software catalog and its checkers. The `docs/` folder holds this documentation set.

```mermaid
flowchart TB
  ROOT["Repository root"] --> DOCS["docs/<br/>this documentation set"]
  ROOT --> LAB["lab/<br/>the proof of concept"]
  ROOT --> CAT["catalog/<br/>products and checkers"]
  ROOT --> SNAP["snapshots/<br/>records of the lab as built"]
  ROOT --> GH[".github/workflows/<br/>CI checks"]
  LAB --> HV["hyperv/<br/>Windows scripts"]
  LAB --> PB["playbooks/ and inventory/<br/>Ansible"]
  LAB --> SEED["seed/<br/>the pipeline projects"]
  LAB --> IS["import-station/<br/>target A import"]
  LAB --> IMG["images/<br/>job images"]
  LAB --> TOOLS["tools/<br/>as-built, screenshots, secret scan"]
  LAB --> TESTS["tests/<br/>lab-wide tests"]
  SEED --> ACQ["dmz-acquire"]
  SEED --> INT["intake"]
  SEED --> VET["vetting"]
  SEED --> REL["release"]
  SEED --> REN["dmz-renovate"]
  CAT --> ENT["entries/ and schema/"]
  CAT --> CTOOLS["tools/"]
  CAT --> SIZ["sizing/"]
```

## Top-level folders

| Folder | What it holds |
|---|---|
| `docs/` | The documentation set: overview, design, as-built pages, runbooks, rebuild guide, reference and roadmap. Start with [the repository README](../../README.md). |
| `lab/` | The proof of concept. Its [README](../../lab/README.md) walks through the build in numbered steps. |
| `catalog/` | One YAML entry for each product the program may use, plus schemas and checkers. See [the catalog README](../../catalog/README.md). |
| `snapshots/` | Copies of lab state, kept as records. The secret scan must pass before a snapshot is committed. |
| `.github/workflows/` | The GitHub checks that run the tests and checkers below. |
| `.superpowers/` | A working folder for the build process. Git ignores it. |

## Under `docs/`

| Folder | What it holds |
|---|---|
| `01-overview/` | Why the project exists and the small-wins plan. |
| `02-design/` | The design for production. |
| `03-as-built/` | What the lab does today, one page for each stage. |
| `04-runbooks/` | Step-by-step guides for operators. |
| `05-rebuild/` | The guide to rebuild the lab from a bare PC. |
| `06-reference/` | This section. |
| `07-roadmap/` | Phases, gates, risks and open questions. |
| `presentation/` | The Phase 1 slide deck and the scripts that build it. |
| `superpowers/` | Specs, plans, history and the diagram inventory. |

## Under `lab/`

| Folder | What it holds | README |
|---|---|---|
| `hyperv/` | PowerShell scripts that run on the Windows PC: start and stop the lab, make a VM, move the transfer media. Pester tests sit in `hyperv/tests`. | [lab README](../../lab/README.md) |
| `playbooks/` | Ansible playbooks. The `*_checks.yml` files prove what a story built. | [lab README](../../lab/README.md) |
| `inventory/` | Hosts and shared settings, including the firewall data. | [lab README](../../lab/README.md) |
| `images/` | Containerfiles for the job images: `acquire-tools`, `intake-tools`, `release-tools` and `vet-tools`. | [lab README](../../lab/README.md) |
| `intake-logger/` | The service on vet-store01 that logs each upload to the intake gateway. | [intake README](../../lab/seed/intake/README.md) |
| `files/` | Small input files, such as the pilot's package list. | |
| `vendor/` | A copy of the `architecture-bootc-airgap` project that the lab uses to provision hosts. Git ignores it. | |
| `tests/` | Tests that cross projects, such as the firewall tests in `test_enclaves.py`. | |
| `import-station/` | The target A import code: `import-bundle` and `ocp-load`. | [import station README](../../lab/import-station/README.md) |
| `seed/dmz-acquire/` | The acquire scripts. Its `bin/` folder holds `acquire_*.py`, `drop.py` and `ledger.py`. | [acquire README](../../lab/seed/dmz-acquire/bin/README.md) |
| `seed/intake/` | The intake job. It checks each sealed drop and loads it into quarantine. | [intake README](../../lab/seed/intake/README.md) |
| `seed/vetting/` | The vetting and promotion jobs. | [vetting README](../../lab/seed/vetting/README.md) |
| `seed/release/` | The bundle build, the manifest bot and the media writer. | [release README](../../lab/seed/release/README.md) |
| `seed/dmz-renovate/` | The daily Renovate job in the DMZ. | [Renovate README](../../lab/seed/dmz-renovate/README.md) |
| `seed/dmz-catalog/` and `seed/manifests/` | The seed files for the DMZ catalog project and for the system manifests. `manifests/target-a.yaml` is target A's manifest. | |
| `tools/as_built/` | Four commands that record the lab as built. | [as-built README](../../lab/tools/as_built/README.md) |
| `tools/screenshots/` | Takes the same screenshots each time. | [screenshots README](../../lab/tools/screenshots/README.md) |
| `tools/secret_scan/` | The secret scan. It must say `SCAN CLEAN` before a snapshot is committed. | [secret scan README](../../lab/tools/secret_scan/README.md) |

## Under `catalog/`

| Folder | What it holds |
|---|---|
| `entries/` | One YAML file for each product. The file name is the product ID. |
| `schema/` | JSON Schemas for entries, manifests and the records the pipeline writes. |
| `sizing/` | The measured size of every candidate. |
| `tools/` | `validate_catalog.py`, `validate_manifest.py`, `check_closure.py`, `finish_bump.py` and `pin_raw.py`, with their tests in `tools/tests`. |

The catalog folder has four guides. [Adding a product](../../catalog/ADDING.md) is one. [Changing the catalog](../../catalog/CHANGING.md) covers a new version. [What Renovate can find](../../catalog/RENOVATE.md) is the third. [Content sizing](../../catalog/SIZING.md) holds the sizes.

## Where the tests and checkers live

The seed projects `dmz-acquire`, `intake`, `release` and `vetting` each have a `tests/` folder next to `bin/`. The `catalog`, `dmz-catalog`, `dmz-renovate` and `manifests` seeds have none. The pilot scripts `lab/tools/pilot-closure.sh` and `lab/tools/pilot-install-repo.sh` are shell helpers for the pilots. The tests use the Python standard library. They run with `python3 -m unittest discover -s tests`. The unit tests run in the job image on the provisioning VM. That image has the libraries the tests need.

| What | Where it lives | How it runs |
|---|---|---|
| Docs checker | `docs/check_docs.py`, tested by `docs/test_check_docs.py` | `python docs/check_docs.py` checks the writing rules, links, glossary terms and diagrams. The CI run uses `--inbound` too. |
| Personal words checker | `docs/check_personal.py`, tested by `docs/test_check_personal.py` | `python docs/check_personal.py --exclude snapshots` fails if the owner's real name or PC user name is in a file. Run it before a public copy is cut. |
| As-built page checker | `docs/03-as-built/check_pages.py` | `python docs/03-as-built/check_pages.py` |
| Rebuild guide checker | `docs/05-rebuild/check_guide.py` | The `as-built.yml` workflow runs its tests. |
| Catalog checkers | `catalog/tools/` | `python catalog/tools/validate_catalog.py catalog/entries`, then `check_closure.py` and `validate_manifest.py`. |
| Catalog and lab unit tests | `catalog/tools/tests`, `lab/seed/dmz-acquire/tests` and `lab/tests` | The `catalog.yml` workflow runs `python -m unittest discover` on each. |
| Import station tests | `lab/import-station/tests` | See "Run the unit tests" in the [import station README](../../lab/import-station/README.md). |
| Hyper-V script tests | `lab/hyperv/tests` | Pester, on Windows. |
| Secret scan | `lab/tools/secret_scan/` | `scan.sh`, as its README says. |

The firewall test `lab/tests/test_enclaves.py` also checks the table on the [firewall policy](firewall-policy.md) page against the lab's inventory.

## Other files at the root

`README.md` is the project's front page. The `.pptx`, `.docx` and backlog files are the project's earlier documents. They are earlier documents and are not part of the code.
