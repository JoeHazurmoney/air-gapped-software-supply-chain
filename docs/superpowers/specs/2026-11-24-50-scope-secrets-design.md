# #50: scope the two acquire secrets to the jobs that use them (short design)

- **Issue:** [#50](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/50). **Branch:** `50-scope-secrets`, stacked on `51-ocp-record-archives` (which is on S8's).
- **Status:** approved by Joe, 2026-11-24.

## Why
`RH_PULL_SECRET_B64` and `INTAKE_TOKEN` are project-level protected variables in dmz-git01's `acquire`. GitLab hands them to every job on a protected ref. So `unit-tests`, and jobs that run third-party tools such as cvdupdate from PyPI, hold the Red Hat pull secret. No job prints it today. This is defence in depth: a job that doesn't need a secret shouldn't have it.

## Goal
Each secret reaches only the jobs that need it, and a check proves it.

## Approaches
1. **GitLab environments (chosen; the issue's fix).** Scope each variable to an environment. Only the jobs that need it name that environment with `action: prepare`, so no deployment is recorded. GitLab CE supports environment-scoped variables.
2. **A file fetched at run time from another project.** That needs a second token to fetch the first, so it moves the problem.
3. **Separate pipelines per job.** Much more change, for the same result.

## Design
- Each job that sends a drop names its own environment: `drop/oci`, `drop/rpm`, `drop/raw`, `drop/feed` and `drop/ocp` (and `drop/catalog` once #56 adds that job). A job can name only one environment, so the names nest instead.
- `INTAKE_TOKEN` is scoped to `drop/*`, GitLab's wildcard scope. Every drop-sending job gets it; `unit-tests` and the preflight jobs don't.
- `RH_PULL_SECRET_B64` is scoped to `drop/ocp` only. With S8, only `acquire-ocp` pulls from Red Hat.
- One copy of each secret, so nothing can drift. Claude's call; a scope per secret (`redhat-pull`, `intake-upload`) fails because `acquire-ocp` needs both and can name only one.
- `acquire_runner.yml` sets the variables and scopes. `acquire_runner_checks.yml` gains a check: each secret's scope is as above, and no unscoped copy exists.
- **A live proof, after deploy:** `unit-tests` and `acquire-oci` print whether each variable is set (never its value), and only the right jobs say yes.

## Constraints
- **It changes the acquire pipeline, so it deploys only after S8's proof and #51.** Tonight it is built and unit-tested only.
- Order on deploy: the variables' new scopes and the CI change must land together, or a job loses its secret. `acquire_runner.yml` adds the scoped copies first, then the MR merges, then it removes the unscoped ones.

## Left to the builder
How the check reads variable scopes (the API's `environment_scope`), and the check's wording.

## Done when
Only `acquire-ocp` sees the pull secret, only the drop-sending jobs see the intake token, the checks pass, and a nightly run after deploy is green.
