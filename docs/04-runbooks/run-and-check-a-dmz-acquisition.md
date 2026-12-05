# Run and check a DMZ acquisition

**Scope:** Carries to production

**In the lab:** The DMZ GitLab is dmz-git01, and the project is `supply-chain/acquire`. The runner is on acquire01, and the drops go to vet-store01. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for an operator at stage 2, the [DMZ](../06-reference/glossary.md#dmz) acquire step. The DMZ is the zone with internet access. In it, a pipeline fetches software from the vendors and checks the vendor's own proof. It then sends each kind of content as a [drop](../06-reference/glossary.md#drop), which is one sealed folder of checked files. You start a run when you need one, and you check that it did its job.

Most days you do nothing here. The nightly run and the catalog merges start it for you. Use this page to start a run yourself. Use it too when a run did not do what you expected. The design is on [page 02](../03-as-built/02-dmz-acquire.md).

```mermaid
flowchart LR
  N["Nightly schedule<br/>02:00 UTC"] --> P
  M["Catalog merge<br/>trigger-acquire job"] --> P
  H["You: Run pipeline<br/>on main"] --> P
  P["Acquire pipeline<br/>fresh-container, unit-tests"]
  P --> J["Six jobs, one at a time:<br/>oci, rpm, raw, feed, ocp, catalog"]
  L["Ledger: sent branch<br/>pins already sent"] -->|"skip these"| J
  V["Vendor sources"] --> J
  J -->|"files, records, then SHA256SUMS last"| D["Drop per kind<br/>in the intake store"]
  J -->|"after the seal"| L
  D --> I["Intake job<br/>runbook: review an import"]
```

## When to use it

Use it in four cases.

- You want a run now, and you do not want to wait for 02:00. An example is a catalog change that must cross today.
- You want to send an entry again. The vetting side rejected its drop, or it was lost.
- You are checking that the nightly run, or one a catalog merge started, did its job.
- A run failed, and you need to know what to do.

## Before you start

**What the pipeline does.** It runs on acquire01, the one DMZ host with internet. Each job runs in a fresh container, so nothing carries over from one job to the next. Two checks come first: `fresh-container` and `unit-tests`. Then six jobs run, one for each kind of content.

| Job | What it fetches |
|---|---|
| `acquire-oci` | Container images, by digest |
| `acquire-rpm` | RPM packages |
| `acquire-raw` | Single files, such as tools |
| `acquire-feed` | Scanner databases (ClamAV and Grype) |
| `acquire-ocp` | OpenShift content, with oc-mirror |
| `acquire-catalog` | The DMZ catalog itself, as a git bundle |

**What starts a run.** Three things do. The schedule `acquire (nightly)` starts one at 02:00 UTC with no variables. A merge to the DMZ catalog's `main` starts one, through the catalog's `trigger-acquire` job. And you can start one by hand. Each run only takes the protected `main` of `acquire`.

**Change-only.** A run sends only what the ledger says is new, plus the feeds. The ledger is the `sent` branch of `acquire`. It holds one file per sealed drop, `sent/<drop>.json`, and each file lists the pins that drop sent. A job skips a pin that is listed, and it writes its own file after it seals. So a run on an unchanged catalog sends little. A job with nothing new prints `NOTHING NEW <kind>` and passes.

**What feeds the run.** A change to the catalog is what gives a run something to fetch.

- A vendor ships a new release, and Renovate opens a merge request. See [Work Renovate's merge requests](work-renovate-merge-requests.md).
- A person adds a product or moves one to a new version. See [Add a product to the catalog](add-a-product-to-the-catalog.md) and [Move a product to a new version](move-a-product-to-a-new-version.md).

The merge starts the run. [`catalog/CHANGING.md`](../../catalog/CHANGING.md) has the detail.

**What you need.**

- Sign-in to dmz-git01. See [Reach the GitLabs and Nexus from Windows](reach-gitlab-and-nexus-from-windows.md). If you must run Ansible, see [Find the provisioning VM and run Ansible on it](find-the-provisioning-vm-and-run-ansible.md).
- Maintainer or higher on `acquire`. A run acts as the person who starts it, and it must push to the protected `sent` branch. In the lab the account is `root`.
- Room on the intake disk. Vet-store01's Nexus disk is 200 GB. A first run on an empty ledger sends about 7 GiB, plus about 4.9 GiB of OpenShift. Later runs send only what changed, plus the feeds.

**The quiet windows.** A run uploads to vet-store01, and the [quiet windows](plan-work-around-the-quiet-windows.md) ban changes on the vetting hosts. So start a run by hand outside them. Three more rules from that page apply here.

- The nightly run starts at 02:00, inside the nightly window. That is by design. Don't start your own run, or any acquire check run, across 02:00.
- A catalog merge starts a run. Don't let one overlap an intake check.
- Reading is always fine. Looking at a pipeline or a ledger file in a window changes nothing.

If your run lands beside another run, the two don't clash. Each kind has its own queue, so two runs of one kind can't overlap. A pin counts as sent only when its drop is sealed, so it can't be sent twice.

## Step 1: start a run by hand

1. On dmz-git01, open the project `supply-chain/acquire`.
2. Go to Build, then Pipelines, then **Run pipeline**.
3. Pick the branch `main`. No other branch gets a runner.
4. Add variables only if you need them (see the table below). A plain run needs none.
5. Start it.

**Variables that steer a run.** All are optional.

| Variable | Effect |
|---|---|
| `RESEND` | `all`, or a comma-separated list of catalog entry IDs, such as `syft,gitlab-runner-rpm`. Those entries are sent again, whatever the ledger says. The drop's ledger file says `"resend": true`. |
| `ACQUIRE_ONLY_OCI`, `ACQUIRE_ONLY_RPM`, `ACQUIRE_ONLY_RAW`, `ACQUIRE_ONLY_FEED`, `ACQUIRE_ONLY_OCP` | Limit that job to one catalog product ID. Each takes one ID, not a list. The run seals a smaller drop and records only the pins it sent. That is valid, just not the whole catalog. |
| `ACQUIRE_OCP` | `false` skips `acquire-ocp`, so there is no oc-mirror run, no drop and no ledger write. Any other value fails with `BAD_ACQUIRE_OCP`. |
| `DROP_PUSH` | `false` reads no ledger and acquires and checks everything. It uploads, seals and records nothing. |
| `DROP_BUDGET_GIB` | Can only lower the 25 GiB budget for a drop. A higher value is ignored. |

**What `RESEND` is for.** The DMZ counts a pin as sent once its drop is sealed. If the vetting side rejects or loses the drop, nothing tells the DMZ. So a plain re-run skips the pin. `RESEND` is how you send it again. For a rejected drop, see [Review an import and handle a reject](review-an-import-and-handle-a-reject.md), which names the entries to resend. After the enclave refuses a catalog import, the way back is `RESEND=dmz-catalog`.

**Take care with `DROP_PUSH=false`.** It downloads everything the catalog lists, with no skipping. The lab's check playbooks use it. Don't use it as a quick test. The lab's own check runs of this kind sent about 12 GiB.

## Step 2: watch the pipeline

1. In `supply-chain/acquire`, open Build, then Pipelines. Open your run. A run a catalog merge started shows the source `pipeline`.
2. Check the first two jobs. `fresh-container` and `unit-tests` must pass before the rest run.
3. Watch the six jobs. They run one at a time, so a full run can take a while. The `acquire-rpm` job has a 3 hour timeout.
4. Open a job to read its log.

## Step 3: read each job

For each of the six jobs, find one of three results in the log.

- **Sealed.** The job uploaded its files, then `SHA256SUMS` last. Its drop is `drop-<yyyymmdd>-<pipeline number>-<kind>`. The date is the pipeline's creation time in UTC. The job then wrote its ledger file.
- **`NOTHING NEW <kind>`.** The job passed and sent nothing. That is normal on a quiet night. The `feed` job is the exception, because feeds are never skipped. A `feed` drop crosses on every run.
- **Failed.** The log has a line that starts `ERROR` and a code. See "If something goes wrong".

A job also prints `SKIP <id> <key> sent in <drop>` for each pin the ledger already holds. These lines are good news.

A failed kind does not stop the others. If `acquire-ocp` fails, the other five can still seal and cross. A failed kind is never sealed, and the ledger does not mark its pins as sent. So the next good run tries them again. Nothing is lost, only delayed.

## Check it worked

Check four things, from the top down.

1. **The pipeline.** Every job is green, or you know why one is red. `fresh-container` and `unit-tests` passed.
2. **The ledger.** In `supply-chain/acquire`, switch to the `sent` branch. Open the `sent` folder. Each sealed drop has a file, `sent/<drop>.json`, which lists its pins. The drops of your run must each have one. A resend says `"resend": true`.
3. **The drops.** The sealed drops are the ones the intake picks up next. The intake job runs hourly, at minute 17, and its pipelines appear at about :23. Wait for that, then follow [Review an import and handle a reject](review-an-import-and-handle-a-reject.md). Each drop's record must say `loaded`. A catalog drop also opens an import merge request in the enclave.
4. **The records.** A job keeps `pins-<kind>.json` and `part-<kind>.json` as artifacts for 60 days. The acquisition records are kept as CI artifacts for 60 days too. Read them if you must show what was checked.

For one real release, with every stage in order, see [Follow one release end to end](follow-one-release-end-to-end.md).

## If something goes wrong

A failure prints `ERROR <CODE> <text>`. The [codes page](../06-reference/codes.md#acquire) says what each code means. Do not loosen a pin to make a failure go away. A pin that no longer matches the vendor needs a reviewed catalog change.

**A job failed with a signature, key or digest code.** The codes are `SIGNATURE_INVALID`, `KEY_FINGERPRINT_MISMATCH`, `DIGEST_MISMATCH`, `CHECKSUMS_MISMATCH` and the like. Treat it as a possible bad source. Check the pin in the catalog entry, then compare it with the vendor. If the vendor changed, fix the pin by a reviewed merge request. Nothing was sent for that kind.

**A job failed on the network.** `DOWNLOAD_FAILED`, `FETCH_FAILED` and `COPY_FAILED` often mean a dropped read. The `acquire-rpm` job already tries each package three times. The `acquire-ocp` job tries each oc-mirror call up to three times, but only for a network error. If it still fails, it ends with `MIRROR_FAILED` and the attempt count. A failed kind is not sealed, so the next run tries it again. Or start a new pipeline now.

**The job says `OVER_BUDGET`.** The drop is bigger than 25 GiB. Send fewer products in one drop, or raise the budget by a reviewed change. See the [drop codes](../06-reference/codes.md#drop-sealing-a-drop).

**`RESEND_UNKNOWN` fails every job.** `RESEND` names an entry the catalog does not have. It fails before any download, so nothing was sent. Start the run again with a real entry ID, `all` or `dmz-catalog`.

**`LEDGER_INVALID` fails a job.** A file in the `sent` branch is not valid. The job stops on purpose, so a broken ledger can't cause a silent skip or a silent resend. Open an issue. Do not edit the branch by hand.

**A job fails with `GIT_FAILED` after the seal.** The drop has already crossed. Only the ledger write failed. The next run sends those pins again, which is a duplicate and never a loss. A duplicate OpenShift entry adds about 4.9 GiB to quarantine, because oc-mirror's archive has new bytes every run.

1. Read the job log for the error. For a 403, the usual causes are that the job-token push setting is off, or that the person who started the run is below Maintainer on `acquire`.
2. If the setting drifted, the lab admin runs `lab/playbooks/acquire_runner.yml`, which puts it back.
3. Don't retry the job. Start a new pipeline: wait for the nightly run, or use Run pipeline on `main`.

> **Not yet proven.** To avoid a costly duplicate, a Maintainer can add the missing `sent/<drop>.json` to the `sent` branch by hand. The lab never did this, and a file in the wrong shape makes every later job fail with `LEDGER_INVALID`. The job keeps `pins-<kind>.json` and `part-<kind>.json` for 60 days. The lab's notes point to them for this, but never show the steps.

**A retried job fails with 409.** The intake allows each path once, and the DMZ account can't overwrite. A retry that uploads a file the first try already sent is refused. Nothing changed at the intake. The retry fails before it seals or writes the ledger. If the first try failed part way, its drop has no `SHA256SUMS` and never seals. The intake job removes such a drop 24 hours after its newest file. Start a new pipeline. A catalog change between the runs makes it worse. A retry could add files to a sealed drop, and the intake rejects that.

> **Not yet proven.** You can retry a job in the same pipeline if it failed before it uploaded anything. An example is a vendor download that dropped. The lab reasoned that this is safe. The ledger is written only after the seal. It was not tested live. If you are not sure the job uploaded nothing, start a new pipeline.

**A catalog merge started no run.** The catalog's `trigger-acquire` job may show `downstream_pipeline_creation_failed`. That happened on 2026-11-24, when a catalog change was merged 13 seconds before the acquire change it depends on. Acquire's `main` still had the old rules, so no run was made and nothing was downloaded. Once acquire's `main` is right, retry the catalog's `trigger-acquire` job, or use Run pipeline on `main`. Next time, merge the acquire change first.

**A run is failing on the rights.** A run that a catalog merge started acts as the person who merged. Below Maintainer on `acquire`, it fails or can't record what it sent. Ask for Maintainer, or start the run as a Maintainer.

**`fresh-container` failed.** This job fails if a marker from an earlier job is still there. It means a job left something behind, and the next jobs must not run on it. Stop, and tell the lab admin.

> **Not yet proven.** The lab's checks prove that two runs use different containers. No page shows `fresh-container` failing on a real run, or the steps to fix it. So the step above is only a safe stop.

**A drop was rejected at the intake.** That is a verdict, not a fault in the DMZ. Follow [Review an import and handle a reject](review-an-import-and-handle-a-reject.md). A repeat of the same reject points at a cause in the DMZ, so stop and ask.

**You are not sure what to do.** Don't retry in a loop. Note the pipeline number, the job name and the `ERROR` line. Send them to the lab admin. A run you stopped never harms the next one, because nothing is recorded as sent unless its drop is sealed.
