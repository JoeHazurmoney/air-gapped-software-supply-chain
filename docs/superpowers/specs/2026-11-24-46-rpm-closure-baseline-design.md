# #46: RPM closures measured against a fixed baseline (short design)

- **Issue:** [#46](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/46). **Branch:** `46-rpm-closure-baseline`, from main.
- **Status:** approved by Joe, 2026-11-24.

## Why
`measure.py` finds each RPM entry's dependency closure with `dnf download --resolve`. That leaves out anything already installed where it runs. The sizing image (`acquire-tools`) has grown, so closures now come out too small: gitlab-runner-rpm fell from 83 to 68 packages. `check_closure.py` trusts those numbers. An understated closure hides a missing dependency, and a missing dependency means an install that fails in an enclave. That is what bit Joe in production.

## Goal
A closure that doesn't depend on what the sizing image has installed. Re-running it on any day, in any image, gives the same answer for the same catalog.

## Non-goals
- No change to how the acquire jobs pick or download RPMs.
- No change to the OCI, raw or `ocp` measures.

## Approaches
1. **Resolve against the baseline image's own package database (chosen; Joe, 2026-11-24, after the plan review found the version gap).** Copy the bootc image's rpm database into a scratch install root. Then resolve with `--installroot` on that root. dnf lists whatever the root lacks or has too old. Nothing is subtracted afterwards.
2. **Resolve everything with `--alldeps`, then subtract the baseline by `name.arch` (replaced by approach 1).** Joe first picked the baseline on 2026-11-24, with this method. It drops a package even when an RPM needs a newer build than the bootc image has. A target install could then fail for want of that newer build, which is the failure this issue exists to prevent.
3. **Resolve inside an empty install root** (`--installroot` with nothing installed). Every closure then includes the whole base OS, a few hundred packages per entry. That overstates what a target needs, and every entry would "need" glibc.
4. **Keep `--resolve`, but run in a minimal image.** It still drifts when that image changes, which is the bug.

## Design
- **The baseline is the bootc target image (Joe).** Claude's call on which one: the catalog's own `almalinux-bootc-10.3` entry, at its pinned digest. It's what targets boot from, it's pinned and reviewed, and it needs no new pin. A derived target image would add packages, so this baseline is the cautious one: it can only make closures larger.
- `run.sh` runs on the host, before the sizing container starts. It copies the rpm database out of the pinned `almalinux-bootc-10.3` image (by digest) into a scratch install root, and mounts that root into the sizing container. The sizing container doesn't need podman. On EL10 bootc the database is under `/usr/lib/sysimage/rpm`. The builder confirms the path, and whether `/var/lib/rpm` is a link to it. `run.sh` checks disk before it pulls the image.
- **Both pinned bootc builds are the baseline (Joe, 2026-11-25).** The catalog pins two builds, `10.3-20261117` and `10.3-20261121`, and the pilot installs the older one first and upgrades later. A package only one build has must still be carried. So `candidates.yaml` names both images by digest. `run.sh` copies both rpm databases, one scratch root each, and its disk check covers both pulls. `measure.py` resolves each RPM entry against each root and keeps the union. Each record's `baseline` is a list of `{image, digest, package_count}`. `check_closure.py` calls a record stale unless its digests equal the pins.
- `measure.py` resolves each RPM entry with `dnf download --resolve --url --installroot <that root>`, the right `--releasever`, and repo options (`--setopt=reposdir=` and the catalog's repos) so the catalog's repos are used, not the root's. Nothing is installed. dnf lists anything the root is missing or has too old. Nothing is subtracted afterwards, so a newer build that an RPM needs stays in the closure.
- The packages picked in `entry["packages"]` are always in the closure, even when the root already has them.
- An empty or unreadable rpm database is refused. It would make every closure huge.
- `measured.json` gains, per RPM record, `baseline: {image, digest, package_count}` and `resolve: "installroot-baseline"`. `check_closure.py` refuses an RPM record without them (`CLOSURE_STALE`), so an old-style record can't hide a gap.
- **Then re-measure every RPM entry and commit the records.** If `check_closure.py` then reports `CLOSURE_MISSING`, the missing packages are added to the catalog in this issue (Claude's call): an entry gains the package, or a new entry is made. Each one is listed in the PR, with why it's needed.
- `CHANGING.md` step 3 and its pin step 5 lose their "#46" warnings. `SIZING.md` explains the baseline.

## Constraints
- The measure needs the uplink. Run it in `acquire-tools` on the PXE VM (the issue's own method), not on acquire01, so it can't meet the 02:00 UTC nightly. It reads metadata only.
- Unit tests run in the job image on the PXE VM, as for every story.
- **Deploying waits for S8's proof.** The catalog MR to dmz-git01 starts an acquire run. If new packages were added, that run sends them.

## Left to the builder
How `measure.py` takes the baseline list (a flag or an environment variable), and the test fixtures.

## Done when
- Re-running the measure in two different images gives the same closures.
- `check_closure.py` passes on the new records, with any missing packages added.
- The PR lists the closure changes per entry and the packages added.
