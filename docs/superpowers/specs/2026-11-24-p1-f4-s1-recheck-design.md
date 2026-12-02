# P1-F4-S1: re-check vendor signatures and hashes in the enclave (design)

- **Issue:** [#55](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/55). **Branch:** `55-p1-f4-s1-recheck`, from main. Worktree `Documents\claude-code\asc-55-vet-recheck`.
- **Status:** approved by Joe, 2026-11-24.
- **Feature note:** P1-F4 Vet (vault). Downstream notes: `docs/drops-downstream.md` (on S8's branch), questions 2 and 6.

## Why
The DMZ already checks every signature and hash before it sends anything. But the DMZ is the part of the chain most exposed to the internet. If it is compromised, its own records would say "verified" about anything. Principle 2: everything in quarantine is judged once, inside the enclave, and nothing the DMZ says is trusted. This story is the first judge. It also builds the vetting job that P1-F4-S2 (malware scan), S3 (catalog match), S4 (vetting record) and S5 (SBOM and scan) add to.

## Goals
1. Every file and image in a loaded drop is checked again in the enclave, against the pins in vet-git01's **reviewed** `catalog` (its `main`), never against the DMZ's records.
2. Each item gets a verdict: `passed`, `rejected`, or `not-checkable` (below). A failure rejects the item; it stays in quarantine.
3. The tool versions and the catalog commit used are recorded.
4. It runs on its own, after the intake, with no person in the loop.

## Non-goals
- No promotion. Nothing moves out of quarantine (P1-F5).
- Not the full vetting record (S4: approver, storage beside the file, the `bundles` index). This story writes a smaller per-drop file that S4 extends.
- No malware scan (S2), catalog match (S3) or SBOMs (S5). S3 is where "this product isn't in the catalog" is decided. Here, an item whose product isn't in the catalog is `not-checkable: NOT_IN_CATALOG`, because there's no pin to check it against.
- No change to the intake job's checks.

## Anti-goals
- Trusting anything the DMZ asserts. A DMZ record may tell vetting **where** to look (which product, which file). It never tells vetting **whether** something is good.
- A `not-checkable` item that later looks the same as `passed`.

## Decided by Joe (2026-11-24)
- **Trigger and records:** a scheduled job in a new `vetting` project on vet-git01. It finds loaded drops in the `drops` ledger with no verdict yet. It pushes one file per drop to a new `vetting` branch in `bundles`, the same pattern as the intake.
- **Network, Phase 1:** one job fetches from Nexus and checks. Its container can reach only the enclave (vet-store01, and the lab registry for its image). It is not "no network". P1-F0-S4's firewall zones tighten it later. The P1-F4 feature note's "no network" line is amended to say so.

## The gap: drops don't carry the vendor's evidence
Found while designing (2026-11-24). To re-check a signature or a pinned digest, vetting needs the vendor's evidence. Today it stays in the DMZ:

| Kind | What the catalog pins | What the drop carries | What's missing |
|---|---|---|---|
| Image (`digest`) | The multi-arch index digest | Only the amd64 manifest and its blobs | The index manifest's bytes, so vetting can check they hash to the pin and name the stored amd64 digest |
| Image (`cosign-key`) | The key's URL and sha256 | As above | The signature, and the public key |
| RPM (`gpg`) | The key's fingerprint and URL | The RPMs and repo metadata | The public key |
| Raw (`sha256`) | The file's sha256 | The file | Nothing |
| Feed | Its method (ClamAV `.cvd` signature, Grype listing checksum) | The feed files | Per feed; the builder lists them |
| `ocp` | Index digest, package versions, extra images' digests | oc-mirror's archives | Nothing for the archive check (below) |

Keys and signatures can safely come **from the DMZ**, because vetting checks them against the reviewed catalog: a key's fingerprint or sha256 must equal the pin, and an index's bytes must hash to the pinned digest. The DMZ can't forge any of those.

**Decided (Joe, 2026-11-24): split the story's code in two.**
- **Part A, DMZ ([#57](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/57), stacked on #56):** each acquire job puts the evidence it already fetched into its drop, under `evidence/<eco>/<product id>/`, with a record per evidence file so the intake's one-to-one rule holds. The intake's layout check accepts `evidence/`. It changes the acquire pipeline, so it deploys after S8's proof, with the rest of that stack.
- **Part B, vetting (this branch, from main):** the vetting job. Until Part A deploys, items that need missing evidence are `not-checkable: NO_EVIDENCE`. Raw files are fully checked tonight.

The alternative is to commit the public keys to the catalog and send the index manifests in the catalog too. That puts keys under review, but it makes every image bump a two-part catalog change, and still can't carry cosign signatures.

## Approaches (how the vetting job is built)
1. **A Python job in its own project, like the intake (chosen).** Same shape as `lab/seed/intake/`: unit-tested modules, a locked runner on protected `main`, a bot token, Nexus credentials as CI variables. Known to work in this lab, and S2 to S5 add modules to it.
2. **Shell steps in `.gitlab-ci.yml`.** Quicker to start, but hard to test, and four more stories will grow it.
3. **Run it inside the intake job.** One fewer project, but the intake would then decide both "did it arrive whole" and "is it good", and a fault in one would block the other.

## Design
### GitLab and Nexus (playbook `lab/playbooks/vetting_job.yml`, modelled on `intake_job.yml`)
- Project `supply-chain/vetting` on vet-git01. `main` protected, as the other projects.
- A runner locked to this project, protected refs only, tag `vetting`, its own config. MR pipelines run unit tests on the shared runner with no protected variables, as the intake does.
- Nexus user `vetting-job` with role `sc-vetting`. That role reads `quarantine-raw` and `quarantine-docker` and nothing else; the builder checks its privileges in `nexus_servers.yml` and trims them if needed. It can't write anywhere in Nexus.
- A `vetting` branch in `bundles`, protected with push level Developer, like `drops`. The bot is a Developer.
- A read-only deploy token on `catalog`, to clone its `main`.
- Schedule: hourly at minute 47, 30 minutes after the intake.

### The job image
`vet-tools`: AlmaLinux 10.3 with `rpm`, `gnupg2`, `skopeo`, `cosign` (the version `acquire-tools` pins), `python3`, `git`. Built and pinned by digest in `bootstrap_built_images`, as `intake-tools` is. S5 later adds syft and grype.

### What one run does
1. Read the `drops` ledger. Pick drops with `status: loaded` and no `vetting/<drop>.json`. Skip `-catalog` drops: the catalog is reviewed by MR (#56), not vetted here.
2. Clone vet-git01's `catalog` at `main`; note the commit.
3. For each drop, read `quarantine-raw/drops/<drop>/index.json` and its `records/`. The records say which product each path is. They are a map, not evidence.
4. For each item, find its catalog entry by `product_id` and run the check for that entry's `verification.method`:
   - **raw `sha256`:** download from quarantine, hash, compare with the catalog's sha256.
   - **rpm `gpg`:** import only the pinned key (fingerprint must equal the catalog's) into an empty rpm database, then `rpmkeys -K`. Signed repo metadata (`repomd.xml.asc`) is checked with `gpg --verify`. Unsigned repo metadata is `not-checkable: NO_VENDOR_SIGNATURE`; the catalog records that the vendor doesn't sign it.
   - **oci `digest`:** the index manifest's bytes hash to the pin, list the platform the catalog names, and name the digest stored in `quarantine-docker`, read back with `skopeo inspect --raw`.
   - **oci `cosign-key`:** as above, plus `cosign verify` offline, with the key whose sha256 equals the pin.
   - **feeds:** the method each feed's entry names. Any method with no offline re-check is `not-checkable` with a reason.
   - **`ocp`:** unpack each archive in a scratch folder. Every blob hashes to its name. Every manifest digest checks. Each of the catalog's `additional_images` digests is present. Each pinned operator version has its bundle image present. The index digest itself can't be compared, because oc-mirror rebuilds a filtered catalog, so the record says so. **Measure vet-git01's free disk against the largest `ocp` drop first.**
5. Write `vetting/<drop>.json` and push it. Then the next drop.

### The verdict file (`bundles`, branch `vetting`)
One per drop:
- `schema`, `drop`, `vetted_at`, `pipeline_url`, `catalog_commit`;
- `tools`: name and version of each tool used, and the `vet-tools` digest (AC3);
- `items`: per file or image: `path`, `sha256`, `product_id`, `checks` (each with `name`, `result`, `detail`), and `verdict`;
- `summary`: counts per verdict.

**Verdicts:** `passed` (every check ran and passed), `rejected` (a check ran and failed; AC2), `not-checkable` (a needed pin or evidence is missing, with a code). Claude's call: `not-checkable` is never promotable on its own. P1-F5 decides what a person may do with it.

### Faults versus verdicts
As in the intake: a failed check is a verdict, written down. A fault (Nexus 5xx, a failed git push, a full disk) writes no verdict for that drop, so the next run tries again. Log lines follow the intake's `OK`, `ERROR <CODE>` and `SUMMARY` forms.

### Re-vetting
A run with `VET_AGAIN=<drop>` vets a drop again, for example after a catalog fix, and pushes a new version of its file. Git history keeps the old one.

## Constraints
- **The lab is busy tonight:** the nightly from 02:00 UTC, then S8's checks. The vetting job's live runs avoid 02:00 UTC and the S8 check windows. The `ocp` check is heavy on disk; measure first.
- Rules from the handoff: lab code in this repo; GitLab changes by MR (`gitlab_seed.yml`), merged by Joe; screenshots at the end.
- Vet-side code only on this branch. It touches no DMZ project, so it can deploy while S8's proof runs.

## Acceptance tests (live)
1. Tonight's drops (one per kind, from the first S8 nightly) are vetted: raw files `passed`; images and RPMs `not-checkable: NO_EVIDENCE` until Part A.
2. **Negative:** a test drop with a raw file whose bytes differ from the catalog's pin, made by hand in the enclave (it never needs the DMZ), is `rejected`, and stays in quarantine.
3. After Part A deploys: images and RPMs `passed`, and a test drop with a swapped key or a mismatched index is `rejected`.
4. The verdict file names every tool version and the catalog commit.

## Settled after the builder check (Claude's calls)
1. **A verdict file means "vetted", even with `not-checkable` items.** Drops are not retried by themselves. Part A adds evidence only to new drops, so retrying an old drop would never change its answer. To vet an old drop properly after Part A, resend its entries from the DMZ (S8's `RESEND`); the new drop is vetted as usual. `VET_AGAIN` stays for a catalog fix.
2. **A DMZ label can't buy a weaker check.** The record's `product_id` picks the entry, but the check binds the file to it:
   - a raw file must hash to **that** entry's pin, so a mislabelled file is `rejected`;
   - an RPM must be signed by **that** entry's key;
   - an image's stored digest must be named by **that** entry's pinned index.
   A file labelled as a product with no offline check is `not-checkable`, which is never promotable. So mislabelling can't make anything promotable.
3. **`sha256` entries are checked by hash only.** Extra fields such as syft's Sigstore identity are what the DMZ used to find the hash. The reviewed hash pin is the stronger check.
4. **Verdicts are advisory in this story.** Enforcement is P1-F5: promotion reads the verdict file. Test 2 proves the verdict is `rejected` and the file is untouched in quarantine.
5. **The trust anchor is `catalog`'s protected `main`.** Only a Maintainer merges, and #56's import job opens MRs but can't merge. Each run reads `main` once, at the start, and records the commit, so the catalog can't change under a run. Signed commits are Phase 2.
6. **Size and overlap.** The full-reposync entries are commented out, and with S8 only new RPMs cross, so `rpmkeys -K` runs on every RPM in a drop. A `resource_group` stops two runs overlapping. A run that's still going at :47 makes the next one wait.
7. **The network rule is not enforced by anything new.** The enclave hosts have no route out today. The playbook adds no network config; P1-F0-S4 does.
8. **No room for an `ocp` archive** is a fault (`ERROR NO_SPACE`), as in the intake. The drop gets no verdict and is tried again next run.
9. **The schedule runs every hour,** 02:00 UTC included. It only reads quarantine. The "not across 02:00" rule is for the DMZ's check playbooks.
10. **Until Part A, no image or RPM can pass.** Acceptance test 1 proves the raw files and the job's plumbing. Images, RPMs and `almalinux-bootc`'s cosign check are proven by test 3, after Part A.

## Left to the builder
Module layout, test fixtures, the Nexus role's exact privileges, how `cosign verify` runs offline (a short spike first), and the scratch-space size for `ocp`.
