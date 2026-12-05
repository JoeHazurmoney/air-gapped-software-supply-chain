# Renovate in the DMZ

This project runs Renovate once a day. Renovate looks for newer releases of what the catalog lists. It opens one merge request for each catalog entry that has a newer release.

Joe reviews and merges every request. Nothing here merges anything.

## What runs

A schedule starts the pipeline at 15:00 UTC. It has two jobs, one after the other.

1. `renovate` finds newer releases. It edits `catalog/sizing/candidates.yaml` on a branch named `renovate/<entry id>` and opens a merge request.
2. `finish-bumps` measures each new release. It writes the size, the digest and the checksums into the entry, so a person does not copy them by hand.

Both jobs run on acquire01's second runner. It has the tags `dmz` and `renovate`. It takes jobs from this project only, from protected refs only, and it may run only two images, both pinned by digest.

## Files

- `config.js` tells Renovate where the GitLab is, which project to watch and which name to use on its commits. What it edits is in `renovate.json`, at the root of the catalog.
- `.gitlab-ci.yml` has the two jobs. It runs only from the protected `main`, on the schedule or by hand.

## The token

Both jobs use one token, `RENOVATE_TOKEN`. It is a project access token on `supply-chain/catalog` with the Developer role and the scopes `api` and `write_repository`. A Developer can push branches and open requests. A Developer cannot merge to `main`.

The token is a masked and protected CI variable on this project. It is not in this repository. The playbook `lab/playbooks/renovate_bot.yml` makes it and keeps a copy in the lab secrets folder on the control node. To rotate it, run the playbook again with `-e renovate_rotate=true`.

## If a run fails

- Open the failed job's log. The finisher prints `FINISH FAILED <entry id>` and the reason.
- Nothing is lost. The next daily run starts from the open requests and tries again.
- To run it now, use "Run pipeline" on `main`.
