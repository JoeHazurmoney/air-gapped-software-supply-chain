# Renovate: what it can and can't find

Story P1-F1-S10 (#203). This page says what Renovate does for the DMZ catalog. It says what Renovate finds, what it can't find, and where it stops.

**Whether it is proven.** The "can find" column below comes from the config and its tests. Whether Renovate has run live on the DMZ, and when, is recorded in `docs/03-as-built/01-control-plane.md` in the project's GitHub repo.

**The day-to-day steps** for a reviewer are in the runbook `docs/04-runbooks/work-renovate-merge-requests.md`, in the project's GitHub repo. This page is the design and its limits.

## What Renovate does

Before Renovate, a person watched every vendor's release page. When a new version shipped, that person edited the catalog by hand ([CHANGING.md](CHANGING.md), part A). Renovate does the watching.

Renovate is a free tool that looks for newer releases. When it finds one, it opens a **merge request** (MR) on the DMZ catalog. A merge request is a proposed change that waits for a person to read it and approve it.

Renovate only proposes. A person merges every MR. Nothing merges by itself.

Here is one day, step by step.

```mermaid
sequenceDiagram
  participant S as Daily schedule
  participant R as Renovate job
  participant U as Upstream vendors
  participant C as DMZ catalog
  participant F as Finishing job
  participant P as A person
  S->>R: 15:00 UTC
  R->>C: read renovate.json and candidates.yaml
  R->>U: look for newer releases
  R->>C: one branch and MR per product
  S->>F: runs after Renovate
  F->>U: measure size, digest, checksum
  F->>C: write the measured facts onto the branch
  F->>C: comment: what a person still does
  C-->>P: MR pipeline runs the tests and the closure check
  P->>C: read, fix if needed, merge
  C->>C: the merge starts acquire, as before
```

In words:

1. Each day at 15:00 UTC, a schedule starts a pipeline on the project `supply-chain/renovate`. It runs on acquire01, the one DMZ host with an internet link.
2. The first job, `renovate`, compares upstream releases with the versions in `catalog/sizing/candidates.yaml`. For each product with a newer release, it opens one MR. The branch is `renovate/<entry id>`. A new major release gets a second MR, on `renovate/major-<entry id>`.
3. The second job, `finish-bumps`, does what a person did by hand. It measures the new release and writes its size, digest and checksum into the catalog entry. It then comments on the MR with what a person still has to do.
4. A person reviews the MR, fixes what the comment lists, and merges it. The merge starts the acquire run, the same as a hand-made change.

One MR moves one product. The product's name is the catalog entry id. For example, `gitlab-runner-rpm` moves the runner RPM and its helper-images RPM together.

At most 5 Renovate MRs are open at once (`prConcurrentLimit` in `renovate.json`). There are 13 watched products, so the rest wait for a later run.

### What Renovate edits, and what it doesn't

Renovate edits only two things:
- the version strings in `catalog/sizing/candidates.yaml`, and
- the two runner package names in `catalog/tools/tests/test_candidates.py`. An existing test, `test_runner_pair_is_exact`, requires them to match the candidates.

Renovate never writes a catalog entry. The finishing job writes the measured facts into `catalog/entries/`. Renovate also never merges, and it never runs commands from a repository's config.

The finishing job runs main's sizing scripts, not the branch's. It copies them out before it checks out any branch. So a branch that someone pushes to the catalog can't swap in its own sizing code on acquire01, where the token is.

### How an MR keeps up with new releases

Vendors often ship again before a reviewer gets to an MR. Renovate doesn't open a new MR for each release. It keeps one MR per product and moves it up.

**One MR per product, updated in place.**
- Renovate finds its own MR by the branch name, `renovate/<entry id>`.
- Each run, it compares the branch with the newest release. If a newer one shipped, it rebuilds the branch as one commit on top of current `main`. The MR's title and table change to the new version.
- So an MR that waits a week names the newest release, not the one from the first day. There is never a pile of MRs for one product.

**A major release gets its own MR** (`separateMajorMinor: true`, issue #221).
- Say gitlab-ee is on 19.6, and both 19.6.3 and 20.0.0 ship. Renovate opens `renovate/gitlab-ee-image` for 19.6.3 and `renovate/major-gitlab-ee-image` for 20.0.0.
- A reviewer can take the patch now and leave the major for later. Each MR keeps moving up on its own line.
- If the reviewer merges the major, Renovate closes the patch MR on its next run. Its line is no longer in use.
- Both MRs count toward the limit of 5 open MRs.

**The finishing job keeps up too.** It runs straight after Renovate, in the same pipeline. When Renovate rebuilds a branch, the finishing job measures the new release in that same run and comments again.

**What stops the updates: a person's commit.**
- If a person pushes a commit to the branch, Renovate stops touching it. It won't move it to a newer release, and it won't rebase it on `main`. This protects the person's work.
- The finishing job's commits don't count. The config lists its author, `catalog-finisher@lab.invalid`, in `gitIgnoredAuthors`.
- To hand the branch back, tick the rebase/retry box in the MR description. On the next run, Renovate rebuilds the branch from `main` and drops the person's commits.

**Closing an MR without merging.**
- For a patch or minor update, Renovate skips that one version. A newer release gets a new MR.
- For a major update, Renovate skips the whole major line. It proposes that line again only after someone moves to it by hand.
- If Renovate wants to close an MR that a person has changed, it leaves it open and adds "- abandoned" to the title. A person closes it.

```mermaid
stateDiagram-v2
  [*] --> Open: newer release found
  Open --> Open: a newer release ships, so the branch is rebuilt
  Open --> Held: a person pushes a commit
  Held --> Open: rebase/retry box ticked
  Open --> Merged: a person merges
  Held --> Merged: a person merges
  Open --> Closed: a person closes it
  Held --> Closed: a person closes it
  Merged --> [*]
  Closed --> [*]: this version (or this major line) is skipped
```

This behaviour comes from Renovate's own documentation: [Updating and rebasing branches](https://docs.renovatebot.com/updating-rebasing/) and [Pull requests](https://docs.renovatebot.com/key-concepts/pull-requests/). The lab saw an MR wait and a branch held on gitlab-ee 19.6.2 (MRs !43 and !44). A major MR has not happened live yet. The finishing job's tests cover its branch name.

## What Renovate can find

"Finds" means Renovate opens an MR when upstream ships a newer release. This table lists every catalog entry.

| Catalog entry | Kind | Renovate finds updates? | How | Limits |
| --- | --- | --- | --- | --- |
| gitlab-ee-image, gitlab-runner-image | Container image | Yes | Docker registry tags | The finishing job pins the digest. Tags such as release candidates and other editions don't match. |
| almalinux-bootc-10.3 | Container image, two builds | Newer build only | Registry tags like `10.3-YYYYMMDD` | The older build stays, because the pilot upgrades from it. A bump also moves the closure baseline, so every RPM entry is measured again. It never proposes 10.4. |
| renovate-image | Container image | Yes | Docker registry tags | It bumps the catalog entry only. The Renovate that actually runs moves by a GitHub pull request to `lab/inventory/group_vars/all.yml`. |
| syft, grype, trivy | Release file | Yes | GitHub releases | GitHub's limit without a token is 60 lookups an hour. trivy's signing identity holds the version tag, so the finishing job moves it too. |
| ansible-community-general | Release file | Yes | Ansible Galaxy | None known. |
| gitlab-ee-rpm, gitlab-runner-rpm | RPM picks | Yes | The vendor's repo metadata | Picks only. New dependencies stay a person's job. |
| almalinux-10-baseos, almalinux-10-crb, epel-10 | RPM picks | Yes | Each repo's metadata | Picks only. AlmaLinux minor releases change the repo URL, and Renovate can't move that. Epoch handling is untested. |
| almalinux-10-appstream | RPM advisory pair | No | None | The pair (the fixed build and the one before it) is chosen by hand for the pilot. |
| oc-mirror-client | Release file | No | None | It must move with `oc_mirror_version` in `ocp-operators`. That set needs the Red Hat pull secret (#202). |
| ocp-operators, ocp-release | OpenShift set | No | None | It needs the Red Hat pull secret. An operator's version is not a tag. `ocp-release` is commented out in the catalog today, so nothing is acquired for it. |
| ocp-operators-docx-examples | OpenShift set | No | None | Marked out in the catalog (commented out). It is not acquired, so there is nothing to watch. |
| snort3-community-rules | Rules file | No | None | The download has no version in its name. |
| grype-db, clamav-db | Daily feed | Not needed | None | Acquire fetches the newest one each run. |
| almalinux-10-full-reposync, epel-10-full-reposync, almalinux-10-baseos-snapshot | Whole repo | Not needed | None | These three are off in the catalog (commented out). If one were turned on, each acquire run would take a new copy. |

**Words in the table:**
- **MR:** a merge request, a proposed change that waits for a person to approve it.
- **Container image:** a packaged program, found by a name and a tag. A tag is a version label such as `v19.6.1`.
- **Digest:** a long fingerprint (a sha256) of one exact image or file. If a single byte changes, the fingerprint changes.
- **bootc image:** the AlmaLinux operating-system image that target machines boot from. The catalog keeps two builds of it.
- **Release file:** a program downloaded as one file from the vendor's release page.
- **RPM picks:** the exact package builds an entry carries, chosen by name. RPM is the package format AlmaLinux and GitLab use.
- **RPM advisory pair:** two builds chosen by hand, the fixed build and the one before it. A pilot uses them to test a security update.
- **Closure:** every package that a package needs in order to install. The closure check finds one the catalog doesn't carry.
- **Closure baseline:** the packages already inside the two bootc images. The closure counts only what is missing beyond them.
- **OpenShift set:** the container images for a Red Hat OpenShift cluster, copied by a tool called oc-mirror.
- **Daily feed:** a database a vendor updates every day, such as malware signatures.
- **Whole repo:** a copy of a full package repository, not a chosen list.
- **Red Hat pull secret:** the Red Hat login that lets the lab copy OpenShift images.

**What the entry ids mean:**
- `almalinux-10-baseos`: AlmaLinux's core operating-system packages.
- `almalinux-10-crb`: extra packages that programs need to be built (CRB).
- `almalinux-10-appstream`: AlmaLinux's add-on applications, such as the nginx web server.
- `epel-10`: extra community packages for AlmaLinux (EPEL).
- `snort3-community-rules`: a free rule set for the Snort network-monitoring tool.
- `grype-db` and `clamav-db`: the vulnerability database and the malware-signature database.
- `syft`, `grype` and `trivy`: scanning tools the vetting enclave runs.

That is 13 products Renovate watches. Every other entry is out of scope. This table has one row for each of the 24 entry files in `catalog/entries/`. The test `catalog/tools/tests/test_renovate_config.py` keeps the two lists honest. It fails if Renovate would touch an out-of-scope entry, or miss an in-scope one.

## What Renovate can't do: the limits

Read this part before you trust a Renovate MR.

**Renovate only proposes.** A person reads and merges each MR. There is no automerge.

**It moves version strings, nothing else.**
- Renovate edits only `catalog/sizing/candidates.yaml` and the runner package names in `test_candidates.py`.
- The finishing job writes the entry's measured facts: size, digest, checksum and source.
- The finishing job also updates `catalog/sizing/measured.json` and `catalog/SIZING.md`, which hold the measured sizes.
- On a bootc bump, it also moves `baseline.images` in `candidates.yaml`. That list names the two builds the closure is measured against.
- Prose in an entry's `notes` is not rewritten. This matters most for the bootc entry, whose notes hold layer counts. A person reads those notes and fixes them.

**New dependencies are a person's job.**
- A newer RPM can need packages the catalog doesn't carry yet.
- The finishing job runs the closure check (`check_closure.py`). It lists each missing package, marked `CLOSURE_MISSING`, in its MR comment.
- A person adds those builds to the entry for their repo, under a `# needed by` comment. The MR pipeline blocks the merge until this is done. A missing dependency would break an install in an enclave with no internet.

**A person sets `support_end`.** Vendors don't publish it as a version. The finishing job flags the date, and a person reads the vendor's support policy and sets it.

**Licences and signing keys are invisible to it.** Renovate can't see a licence change or a rotated signing key. The finishing job reminds the reviewer to check both. If a vendor rotated its key, the acquire job fails on the signature after the merge.

**bootc moves inside its stream only.**
- Renovate proposes only a newer build of the same 10.3 stream, such as `10.3-20261201`. It never proposes 10.4.
- A minor release changes repo URLs and bootc tags. That is a person's change, by [CHANGING.md](CHANGING.md).
- The same holds for the AlmaLinux and EPEL repos: their URLs name the minor release, and Renovate can't move them.

**Renovate doesn't wait for a release to age. The reviewer does.**
- The RPM source gives no release dates, so the config has no `minimumReleaseAge`. Renovate proposes the newest release, however new.
- **The rule (Joe, 2026-12-04):** don't merge a version bump until the vendor's release is at least 14 days old. Bad builds, pulled releases and tampering usually come to light in the first days.
- **The exception:** a security fix may merge sooner. Name the vendor's advisory in an MR comment, so the reason stays on record.
- The reviewer checks this by hand, in step 2 of "Work a Renovate MR". Making the lab enforce it is a Phase 2 story (GitHub issue #219).

**It proposes major releases, but in their own MR.**
- `separateMajorMinor` is true in `renovate.json`. A major jump, such as GitLab 19.x to 20.0, comes in a separate MR on `renovate/major-<entry id>`. Patches for the current line keep coming in the normal MR.
- This holds for every watched entry except bootc, which its versioning rule keeps to its stream.
- Renovate doesn't know the vendor's upgrade path. A person decides whether a jump is safe, and whether it skips a step the vendor requires.
- This comes from the config and its tests. No major release has shipped live yet.

**GitHub lookups use no token.**
- The three release-file products (syft, grype and trivy) are looked up on GitHub without a login. GitHub allows 60 such lookups an hour from acquire01's address.
- Three products are well under that. Heavy use, such as many test runs in one hour, could hit the limit. Lookups then fail until the limit resets, and the next day's run catches up.
- A GitHub token is a Phase 2 choice.

**It needs acquire01 and the internet.** Renovate reaches upstream only from acquire01. If acquire01 is off, the run fails. The next day's run catches up.

**The running Renovate is pinned apart.** It runs the image named in `lab/inventory/group_vars/all.yml`. Renovate can't see that file, because it lives on GitHub. The `renovate-image` entry only keeps the catalog's copy current. A person moves the running one by a GitHub pull request.

**A rebuild drops the finishing job's work, for a moment.**
- When Renovate rebuilds its branch, the finishing job's commit is lost. The finishing job runs right after, in the same pipeline, and measures again.
- A person's own commit on the branch is different. It stops Renovate from updating that branch at all. See "How an MR keeps up with new releases".

**Nothing warns you when the token ends.** The bot's token lasts 364 days and doesn't renew itself. When it ends, the daily job just stops signing in. Use a calendar reminder, and see "The bot token" below.

**Out of scope entirely.**
- The vetting enclave. The manifest bot stays alone on vet-git01.
- OpenShift content, oc-mirror and Snort rules.
- Daily feeds and whole-repo snapshots.
- Every entry the table marks "No" or "Not needed".

A person still changes those entries by hand, with [CHANGING.md](CHANGING.md).

## Work a Renovate MR

Use this when an MR from `renovate-bot` shows up on the DMZ catalog (`supply-chain/catalog`, label `renovate`). The branch is `renovate/<entry id>`, or `renovate/major-<entry id>` for a major release. A dot in the id may become a dash, so `almalinux-bootc-10.3` may show as `renovate/almalinux-bootc-10-3`. The finishing job accepts all of these. Find the MRs by the `renovate` label.

1. **Wait for the finishing comment.** Open the MR and look for a comment that starts `FINISH done <entry id>`. It lists what the finishing job wrote and what you still do. If it says `FINISH FAILED`, read the reason. The next daily run tries again, or run the pipeline by hand (see "Run it now").
2. **Check the release.** Find the new release on the vendor's page. Check its date: wait until it is at least 14 days old before you merge. A security fix may go sooner if you name its advisory in an MR comment. If the MR moved up to a newer release while it waited, the 14 days count from that newer release. Look at the version too. A major MR (branch `renovate/major-...`) needs a person to decide, after reading the vendor's upgrade notes. Only bootc is held to its stream.
3. **Read the diff.** Look at the finishing commit, `chore(catalog): finish the <id> bump`. Check that the version is the one you expect. Check `size_bytes`, the digest or sha256, and `source`. The commit also changes `catalog/sizing/measured.json` and `catalog/SIZING.md`. On a bootc MR it moves `baseline.images` in `candidates.yaml` too.
4. **Set `support_end`.** Read the vendor's support policy and put the date in the entry. The comment shows the current value.
5. **Add missing dependencies.** If the comment lists `CLOSURE_MISSING` builds, add each one under a `# needed by <id>` comment in the entry for its repo. Part A, step 4 of [CHANGING.md](CHANGING.md) shows how. Push your change to the MR's branch.
6. **Check the notes (bootc MRs).** Read the entry's `notes`. Fix prose the finishing job leaves alone, such as layer counts.
7. **Check the licence and the signing key.** Compare them with the last release. A new key needs a second source before you pin it.
8. **Wait for a green pipeline.** The MR pipeline runs the unit tests, the catalog check and the closure check. The merge button stays off until they pass.
9. **Merge.** The merge starts the acquire run. After that, steps 8 to 10 of [CHANGING.md](CHANGING.md) carry the change into the vetting enclave as for any change.

Good to know:
- **If you don't want the change,** close the MR without merging. Nothing is acquired. Renovate skips that version, and a newer one gets a new MR. Closing a major MR skips the whole major line.
- **Your own commit stops Renovate from touching the branch.** That is useful in step 5. If the branch then falls behind `main`, rebase it by hand. Or tick the rebase/retry box to hand it back, which drops your commit.
- **An MR that waits moves up by itself.** Check that the latest `FINISH done` comment names the same version as the MR title.
- **A lost finishing comment** comes back on the next run. If the comment failed to post, the finishing job posts it again.
- **The bootc entry carries two builds.** Renovate adds the newer one and keeps the older. Check that the pair is still the two builds the pilot needs.

### Run it now

The daily run is at 15:00 UTC. That is clear of the quiet window (01:40 to 02:35 UTC) and of the 02:00 acquire run. To run it at another time, open the `supply-chain/renovate` project on dmz-git01 and use **Build, Pipelines, Run pipeline** on `main`. Don't run it in a quiet window.

## The bot token

Renovate and the finishing job act on the catalog as one bot, `renovate-bot`. It uses one token, `RENOVATE_TOKEN`.

- It is a project access token on the catalog. Its role is Developer, so it can push branches and open MRs. It can't merge to `main`.
- It is stored as a masked, protected CI variable on the renovate project. It is never in a repository or a log.
- It lasts **364 days** and doesn't renew itself.

**To make or rotate it,** run the playbook from the repo root:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/renovate_bot.yml                         # make it, or fix it if GitLab refuses it
lab/run-tools.sh ansible-playbook lab/playbooks/renovate_bot.yml -e renovate_rotate=true # forget the old token, make a new one
```

**When to rotate:**
- About a month before the 364 days end. Put a reminder in your calendar on the day the token is first made.
- At once, if the token may have leaked.
- When the playbook says the token is not a Developer. It tells you to rotate.

If the token already ran out, a plain run of the playbook finds that GitLab refuses it, and makes a new one. The renovate job can't sign in until then.

## Check a config change

`renovate.json` is read by Renovate at runtime, so a typo only shows up when the job runs. Check it first with Renovate's own validator.

Run it in a folder that holds `renovate.json`, with **no path argument**. That makes it check the file as a repo config. With a path, it checks the file as a global config, which is not the check you want.

```bash
mkdir /tmp/rcheck && cp lab/seed/dmz-catalog/renovate.json /tmp/rcheck/    # from this repo's root; a scratch folder holding only the file
cd /tmp/rcheck
podman run --rm --entrypoint renovate-config-validator -v "$PWD":/work:ro,Z -w /work \
  ghcr.io/renovatebot/renovate@sha256:cc6ccdcfbb697d84cdf0d9fdc49bae3f3817a0af1cf93d95b574929968fe867c --strict
```

- **Use the image by digest only.** Never use a tag. The digest above is the one in `lab/inventory/group_vars/all.yml` on 2026-12-04. If that file moved on, use its digest.
- **Good:** exit 0, and `Config validated successfully`.
- **Not a pass:** exit 0 with `No files to perform configuration validation against`. The container could not read the folder, so nothing was checked. A folder made with `mktemp -d` does this, because only its owner can read it. Use `mkdir`, as above.
- **Bad:** exit 1, with one line per error.
- The catalog's own tests (`python -m unittest discover -s catalog/tools/tests`) also run the regexes on the real files. They catch a regex that matches nothing, which the validator can't.

## Add a product to Renovate's watch list

This is for a catalog entry that is not watched yet, and that Renovate can look up. The table above says which kinds it can.

1. **Make sure the version sits in `catalog/sizing/candidates.yaml`.** Renovate reads versions from that one file. Add a candidate line for the product if it isn't there. Use a versioned tag or URL, never `latest`.
2. **Add a manager or make an existing one match.** In `renovate.json`, `customManagers` holds the regexes that find versions. The existing ones cover RPM picks, image `ref:` lines, release-file URLs and Galaxy collections. If your line has the same shape, it may match already. If not, add a manager. Write every regex so it works in RE2: no lookahead, lookbehind or backreference.
3. **Add a `packageRules` entry.** It sets how that product is grouped and looked up:
   - `matchDepNames`, and `matchDatasources` where useful, say which dependency it is.
   - `groupName` and `groupSlug` must **both equal the catalog entry id**. That gives the branch `renovate/<entry id>` (a dot in the id may become a dash), and one MR for the one product. A major release adds `major-` in front. The finishing job reads the entry id from the branch name.
   - For an RPM product, add `registryUrls`: the repo's `repodata/` folder.
   - For an image, add a `versioning` rule so only the right tags match.
4. **Add the id to the test.** Add it to the `IN_SCOPE` set in `catalog/tools/tests/test_renovate_config.py`, and raise the count of 13 that `test_every_in_scope_id_has_a_dep` checks. That set is the list of what Renovate watches.
5. **Run the tests.** They fail until the config is right:
   - `test_every_in_scope_id_has_a_dep` fails if no regex finds your product.
   - `test_every_dep_has_a_group` fails if a found version has no `groupName`.
   - `test_group_slug_is_entry_id` fails if `groupName` or `groupSlug` isn't the entry id.
   - `test_out_of_scope_not_matched` fails if a regex reaches a disabled entry or an out-of-scope one.
   - `test_regexes_are_re2_safe`, `test_no_automerge` and `test_major_releases_get_their_own_mr` guard the rest.
6. **Check the config** with the validator above.
7. **Update this page.** Add the product to the table, with its limits.
8. **Send `renovate.json` to the DMZ catalog by an MR.** The catalog's seed runs once, so a change to the seed copy in `lab/seed/dmz-catalog/` doesn't reach the live catalog by itself.

If Renovate can't look the product up, don't force it. Add it to the "No" rows with the reason. A person keeps changing that entry by hand.

## Where the parts are

| Part | Where |
| --- | --- |
| What to watch and how to group it | `lab/seed/dmz-catalog/renovate.json` (seed copy; `renovate.json` at the root of the DMZ catalog is the live one) |
| The config tests | `catalog/tools/tests/test_renovate_config.py` |
| The finishing job | `catalog/tools/finish_bump.py` |
| Renovate's own settings and pipeline | `lab/seed/dmz-renovate/` (`config.js`, `.gitlab-ci.yml`, `README.md`) |
| The second runner on acquire01 | `lab/playbooks/acquire_runner.yml` |
| The bot token and CI variables | `lab/playbooks/renovate_bot.yml` |
| The design | `docs/superpowers/specs/2026-12-04-p1-f1-s10-renovate-design.md` |
| The reviewer's runbook | `docs/04-runbooks/work-renovate-merge-requests.md` |
