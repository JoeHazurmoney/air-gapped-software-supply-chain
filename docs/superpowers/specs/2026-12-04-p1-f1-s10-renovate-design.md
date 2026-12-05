# P1-F1-S10 Renovate proposes DMZ catalog bumps: design

Story: P1-F1-S10 (#203). Decision: the trade study's option C, chosen by Joe on 2026-12-04.
Renovate runs on the DMZ side only. The manifest bot (P1-F1-S8) stays alone on vet-git01.

## Goal and why

Today a person finds each new upstream release and edits the catalog by hand
(`catalog/CHANGING.md`, part A). That is the manual pull the Phase 1 talk asked to end.
Renovate is a mature tool that watches upstream releases and opens merge requests (MRs).

This story makes Renovate open one MR per product on the DMZ catalog (dmz-git01) when a
newer release ships. A finishing job then does the measuring a person does today. A person
still reviews and merges every MR. Nothing merges by itself.

The docs must say plainly what Renovate can find, what it can't, and why.

## In and out

**In:**
- A `supply-chain/renovate` project on dmz-git01, with Renovate's config and a daily
  schedule.
- A second runner registration on acquire01, for that project only. acquire01 is the
  only DMZ host with an uplink.
- `renovate.json` in the DMZ catalog: what to watch and how to group it.
- A finishing job, `finish-bumps`, that re-measures each Renovate branch and updates the
  catalog entries.
- A bot token for Renovate, made by a playbook, with `no_log`.
- A `renovate-image` catalog entry, so the image is acquired and vetted like any product.
- `catalog/RENOVATE.md`: the coverage table, the limits, and how to work a Renovate MR.

**Out:**
- **The vetting enclave.** The manifest bot stays as it is.
- **Automerge.** A person merges every MR.
- **A GitHub token.** Phase 1 uses GitHub's unauthenticated limit (see Limits).
- **Daily feeds, whole-repo snapshots, OpenShift content and Snort rules.** See the
  coverage table for why each is out.

## The design

### Where each part runs

```mermaid
flowchart LR
  subgraph net[Internet]
    up[Upstream: Docker Hub, quay.io, GitHub,<br/>Galaxy, packages.gitlab.com, AlmaLinux, EPEL]
  end
  subgraph dmz[DMZ]
    subgraph acq[acquire01 .120, has the uplink]
      r1[runner: acquire<br/>acquire-tools image only]
      r2[runner: renovate NEW<br/>renovate + acquire-tools images]
    end
    subgraph git[dmz-git01 .121, no uplink]
      cat[(supply-chain/catalog)]
      ren[(supply-chain/renovate NEW<br/>config.js, schedule)]
      aq[(supply-chain/acquire)]
      r3[runner: dmz-git01-podman<br/>validate-catalog]
    end
  end
  ren -- daily schedule --> r2
  r2 -- reads releases --> up
  r2 -- opens and finishes MRs --> cat
  cat -- MR pipeline --> r3
  cat -- merge to main --> aq
  aq --> r1
  r1 -- downloads --> up
```

The acquire runner does not change. It still allows only the acquire-tools image, and only
the acquire project. Renovate gets its own registration in the same gitlab-runner service on
acquire01. That costs no new runner image and no new service.

### One daily run

```mermaid
sequenceDiagram
  participant S as Schedule (renovate project)
  participant R as renovate job
  participant U as Upstream
  participant C as catalog (dmz-git01)
  participant F as finish-bumps job
  participant V as validate-catalog (MR pipeline)
  participant P as Person
  S->>R: 15:00 UTC daily
  R->>C: read renovate.json, candidates.yaml
  R->>U: look up newer releases
  R->>C: push renovate/<id> branch, open MR
  S->>F: after renovate
  F->>C: list open renovate/* branches
  F->>U: measure: size, digest, sha256, closure
  F->>C: commit entry edits as catalog-finisher
  C->>V: MR pipeline: tests, schema, closure
  V-->>P: green, or CLOSURE_MISSING
  P->>C: review, fix if needed, merge
  C->>C: main push triggers acquire (unchanged)
```

### What Renovate edits

Renovate edits one file for each bump: `catalog/sizing/candidates.yaml`. That file already
holds every version a person changes today: the RPM picks, the image tags and the release
file URLs. Regex managers in `renovate.json` match each kind.

Two other strings move in the same MR, because the existing tests demand them:
- The runner NEVRAs in `catalog/tools/tests/test_candidates.py` (`test_runner_pair_is_exact`).
- The `renovate-image` tag, which Renovate updates like any image.

`groupName` is the catalog entry id. So one MR moves one product. For example,
`gitlab-runner-19.6.1-1.x86_64` and `gitlab-runner-helper-images-19.6.1-1.noarch` move
together.

### What the finishing job does

Renovate can only change version strings. A catalog bump also needs measured facts. Today
a person runs `catalog/sizing/run.sh` and copies the results by hand (CHANGING.md steps 3
and 4). `finish-bumps` does that step for each open `renovate/*` branch:

1. Run `measure.py --only <id>` for the changed entry. For RPMs it also needs the baseline
   rpm databases. It gets them with `skopeo copy` and a tar extract, since jobs have no
   podman.
2. Write the entry from `measured.json`: `source`, `size_bytes`, the amd64 digest in
   `notes`, and the image digest pin.
3. For a release file, download it, check it against the vendor's checksums file, and
   write `verification.sha256`. The acquire job still checks the signature later.
4. Run `check_closure.py`. A new dependency shows as `CLOSURE_MISSING`.
5. Commit as `catalog-finisher <catalog-finisher@lab.invalid>` and push.
6. Comment on the MR with what a person must still do (see below).

Renovate lists that email in `gitIgnoredAuthors`. So it keeps managing the branch after the
finisher commits. If Renovate rebases the branch, the finisher's commit is lost. The next run
redoes it, because the job is idempotent: it finishes any branch whose entries don't match
candidates.yaml.

### What a person still does on each MR

- **`support_end`.** Read the vendor's policy and set the date. The finisher flags it.
- **New dependencies.** If the closure check fails, add the missing builds under a
  `# needed by` comment (CHANGING.md part A, step 4). The pipeline blocks the merge until then.
- **Licence or signing key changes.** Renovate can't see either. The acquire job catches a key
  change, after merge.
- **Merge.** That starts acquire, as today.

## Coverage: what Renovate finds

This table goes into `catalog/RENOVATE.md` as written. "Finds" means Renovate opens an MR
when upstream ships a newer release.

| Catalog entry | Kind | Renovate finds updates? | How | Limits |
| --- | --- | --- | --- | --- |
| gitlab-ee-image, gitlab-runner-image | image | ✅ Yes | docker datasource, tag | The finisher pins the digest. |
| almalinux-bootc-10.3 | image, two builds | ✅ Newer build only | docker datasource, custom versioning `10.3-YYYYMMDD` | The older build stays: the pilot upgrades from it. A bump also moves the closure baseline, so every RPM entry is re-measured. |
| renovate-image | image | ✅ Yes | docker datasource | Bumps the catalog entry only. The running Renovate moves by a GitHub PR to `all.yml`. |
| syft, grype, trivy | release file | ✅ Yes | github-releases datasource | GitHub's unauthenticated limit is 60 calls an hour. trivy's signing identity holds the tag, so it moves too. |
| ansible-community-general | release file | ✅ Yes | galaxy-collection datasource | None known. |
| gitlab-ee-rpm, gitlab-runner-rpm | RPM picks | ✅ Yes | rpm datasource on GitLab's repo | Picks only. New dependencies stay a person's job. |
| almalinux-10-baseos, -crb, epel-10 | RPM picks | ✅ Yes | rpm datasource on each repo | Picks only. AlmaLinux minor releases change the repo URL; Renovate can't move that. Epoch handling is untested. |
| almalinux-10-appstream | RPM advisory pair | ❌ No | — | The pair (fixed build and the one before) is chosen by hand for the pilot. |
| oc-mirror-client | release file | ❌ No | — | It must move with `oc_mirror_version` in ocp-operators. That set needs the Red Hat secret (#202). |
| ocp-operators, ocp-release | OpenShift set | ❌ No | — | Needs the Red Hat pull secret, and an operator's version isn't a tag. `ocp-release` is commented out in the catalog today, so nothing is acquired for it. |
| ocp-operators-docx-examples | OpenShift set | ❌ No | — | Marked out in the catalog (commented out). Nothing is acquired, so nothing to watch. |
| snort3-community-rules | rules file | ❌ No | — | The download has no version in its name. |
| grype-db, clamav-db | daily feed | ➖ Not needed | — | Acquire fetches the newest each run. |
| almalinux-10-full-reposync, epel-10-full-reposync, almalinux-10-baseos-snapshot | whole repo | ➖ Not needed | — | Off in the catalog (commented out). If turned on, each acquire takes a new snapshot. |

## Limits

These go into `catalog/RENOVATE.md` too.

- **Renovate proposes; it never merges.** A person merges each MR.
- **Dependencies.** Renovate watches only the picks. A new release can need new
  dependency builds. The closure check finds them, and a person adds them.
- **GitHub rate limit.** With no token, GitHub allows 60 calls an hour from acquire01's
  address. Three products is well under that. A GitHub token is a Phase 2 choice.
- **Upstream reach.** Renovate reaches upstream only from acquire01. If acquire01 is off,
  the run fails, and the next day's run catches up.
- **The running Renovate.** It runs the bootstrap image pinned in
  `lab/inventory/group_vars/all.yml`. Renovate can't see that file, which is in GitHub.
- **Text it can't read.** `support_end`, licences and signing keys aren't published as
  versions. Renovate can't update them.
- **Rebases.** A rebase discards the finisher's commit until the next run redoes it.
  A person's own commit on the branch stops Renovate from updating it.
- **Repo URL moves.** A new AlmaLinux minor release (10.3 to 10.4) changes repo URLs and
  bootc tags. That stays a person's change, by CHANGING.md.

## Interfaces

- **`supply-chain/renovate`** (new DMZ project). Seed: `lab/seed/dmz-renovate/` with
  `config.js` and `.gitlab-ci.yml`. Jobs: `renovate`, then `finish-bumps`. Schedule:
  15:00 UTC daily, clear of the 01:40 to 02:35 window and the 02:00 acquire run.
- **Runner registration** `acquire01-renovate`: tags `[dmz, renovate]`, protected refs, no
  untagged jobs, locked to the renovate project. `allowed_images`: the renovate and
  acquire-tools images, by digest. Made by `lab/playbooks/acquire_runner.yml`.
- **Token** `RENOVATE_TOKEN`: a project access token on `catalog`, role Developer, scopes
  `api` and `write_repository`, stored masked and protected on the renovate project. Made by
  `lab/playbooks/renovate_bot.yml` with `no_log: true`. It rotates by re-running that playbook.
- **Lab CA.** `NODE_EXTRA_CA_CERTS` points Renovate at dmz-git01's lab CA.
- **`catalog/tools/finish_bump.py`** with unit tests. `measure.py` gains `--only` for image
  and release-file ids.
- **`renovate.json`** at the DMZ catalog's root: `customManagers`, `packageRules`
  (`groupName`, custom versioning), `gitIgnoredAuthors`, `prConcurrentLimit`.

## Acceptance criteria

1. The renovate project runs daily on acquire01 and its log shows every in-scope entry looked up.
2. A planted older version in a test branch of candidates.yaml makes Renovate open one MR
   for that product only.
3. `finish-bumps` updates that MR's entry: size, digest or sha256, and source. The MR
   pipeline passes, or fails only on `CLOSURE_MISSING`.
4. The token is never printed. Every task that sends it has `no_log: true`.
5. The acquire runner's config is unchanged apart from the new registration, proven by
   `acquire_runner_checks.yml`.
6. `catalog/RENOVATE.md` holds the coverage table and the limits. CHANGING.md, the catalog
   README, the as-built page and `cross-enclave-architecture.md` point to it.
7. A `renovate-image` catalog entry passes `validate-catalog`.

## The live proof

On a test branch, set gitlab-runner back one release in candidates.yaml. Run the renovate
pipeline by hand, outside the quiet windows. Expect one MR, finished by the bot, with a green
pipeline. Close that MR without merging, so nothing is acquired. Screenshots: the MR list,
the finished MR diff, and the coverage table.

## Cost in the lab

- The Renovate slim image, a few hundred MiB, on acquire01 and in the bootstrap registry.
  The plan's first task measures it and the disk.
- One `renovate-image` entry in each drop when it changes.
- A few minutes of acquire01 time a day.

## Risks

- **Measuring RPMs without podman.** The finisher needs the baseline rpm databases. If
  `skopeo copy` plus a tar extract can't get them, RPM entries fall back to "Renovate
  proposes, a person measures". The plan's first task is a probe that settles this.
- **Regex managers miss a string.** Unit tests in the catalog run Renovate's regexes
  against the real files.
- **A wrong digest.** The finisher re-reads the digest with skopeo, and acquire checks it again.

## Rulings

- Renovate edits candidates.yaml only; the finisher writes the entries. One file to match
  keeps the regexes small, and the existing test already ties entries to candidates.
- A second registration, not a second runner service. It reuses the runner on acquire01.
- The `renovate-image` entry stays, as Joe asked. Vetting scans it even though Renovate runs
  only in the DMZ.
- No automerge in Phase 1. The study's recommendation keeps a person on every merge.
