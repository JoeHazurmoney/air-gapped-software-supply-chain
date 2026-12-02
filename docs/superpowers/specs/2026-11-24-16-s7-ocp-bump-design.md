# P1-F1-S7 AC5: the real bump, with OpenShift (short design)

- **Issue:** [#16](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/16). **Branch:** `16-s7-ocp-bump`, stacked on `46-rpm-closure-baseline`.
- **Status:** approved by Joe, 2026-11-24.

## Amendment (2026-11-25)

Joe decided the AC5 bump is gitlab-runner 19.6.0 → 19.6.1, not the OpenShift index. Release v19.6.1 came out at 01:06 UTC on 2026-11-25. Joe "chose it for AC5, as AC5 was first written". Target A already pins runner 19.6.0 (rpm and image), so the bump turns it red for real.

- **Kept:** items 1 and 2 stay as built. A manifest can pin an `ocp` entry by index digest, and target A pins `ocp-operators`. A later index move will fail target A too.
- **Target A's ocp pin** is now `sha256:2fa59008…`, what vet-git01's reviewed catalog has pinned since 2026-11-25 (MR !18).
- **Changed:** item 3 is now `CHANGING.md` path A for `gitlab-runner-rpm` and `gitlab-runner-image`, 19.6.0 → 19.6.1. The `ocp` pin steps do not apply. The digests, sha256s and NEVRAs for 19.6.1 are read fresh from `measured.json`, as `CHANGING.md` says. Target A turns red, then moves to 19.6.1 and turns green.
- **Gates:** unchanged. Task 1's validator must be in both catalogs before target A's manifests MR. The live bump waits for #46's merge and for S8's live proof.
- **Moved back:** the OpenShift index move returns to P1-F2-S7's own scope, as first planned (item 5 is undone). AC5's text in the vault stays as first written.
- **Below:** "Why", "Approaches" and item 3 describe the first plan. Read them with this amendment.

## Why
AC5 proves `CHANGING.md` with one real version bump, and target A's manifest failing until its pin moves. The planned bump was gitlab-runner's next release, which won't ship until mid-December. Joe would rather prove it sooner. OpenShift's operator index is the only pinned entry that has moved (`v4.22` is past S6's `8d13b908…`). The targets are notional examples, so adding OpenShift to target A does no harm (Joe, 2026-11-24). With P1-F1-S5 (#56), this finishes P1-F1.

## The snag, and the fix
- A manifest pins an `ocp` entry by version. `validate_manifest.py`'s `carried()` offers only the release version and each operator's `version`; for `ocp-operators` that's `file-integrity-operator` 1.5.0.
- The bump moves the index digest. The operator's version may not move: 1.5.0 was the `stable` head on 2026-11-24. Then target A would stay green, and AC5's red path wouldn't happen.
- **Fix (Claude's proposal):** let a manifest pin an `ocp` entry by its operator index digest too, as `oci` entries are already pinned by digest. A target that pins an exact operator catalog snapshot is realistic, because a cluster's `CatalogSource` points at one index. The bump then changes the digest, and target A fails until its owner moves the pin.

## Approaches
1. **Pin the index digest (chosen, above).** Works whether or not the operator moved.
2. **Pin the operator version only.** It fails only if Red Hat shipped a newer file-integrity-operator. That's luck, not a proof.
3. **Wait for gitlab-runner 19.7.0.** Joe ruled this out.

## Design
1. **`carried()` for `ocp`:** add the `sha256:…` of `source.operators.catalog`. `pinned: sha256:<digest>` then matches, as for images. Unit tests for a match and a miss.
2. **Target A** gains `ocp-operators` with `pinned: sha256:2fa59008…`, the pin in vet-git01's reviewed catalog since 2026-11-25 (first built with `8d13b908…`). The seed copy's header loses "the OpenShift entries" from its "left out" list. The live copy changes by MR in vet-git01's `manifests`.
3. **The bump, by `CHANGING.md` A, exactly as written,** including the `ocp` pin steps 1 to 5. Any place the instructions are wrong is fixed in the same PR (the "Tested so far" rule).
   - Read the digest fresh at the time (pin step 1). Red Hat rebuilt the index twice on 2026-11-24.
   - If `file-integrity-operator` has a newer `stable` version, move it too, and record it.
   - Step 3's re-measure uses #46's fixed closures, so all of `measured.json` can be committed. Pin step 5's "#46" warning goes.
   - Steps 7 and 8 are done by hand: an MR in dmz-git01, then the patch into vet-git01. If #56 has deployed first, step 8 is its automatic MR instead, and this run proves #56 live too.
   - Step 9: the manifests pipeline fails with `PINNED_NOT_IN_CATALOG` for target A. Step 10 moves the pin, and it goes green.
4. **The evidence:** the MR links, the red and green manifests pipelines, and the acquire run the merge started. They go in the PR and the implementation notes. Screenshots: the red pipeline and the merged pin move.
5. **P1-F2-S7's note** changes: its first catalog change is no longer this bump, but the next fresh digest.

## Constraints and order
- Code (items 1 and 2) is built tonight.
- The live bump (item 3) waits for **S8's proof** (a catalog merge starts an acquire run, about 4.9 GiB for OpenShift) and **#46's merge** (step 3).
- Not across 02:00 UTC.

## Done when
AC5 holds with OpenShift: the real bump, target A red then green. The PR says `Closes #16`, and P1-F1-S7's status becomes done.
