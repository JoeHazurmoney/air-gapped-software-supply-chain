# The rest of the lab, as built on 2026-12-04

This folder records the lab as it stood on 2026-12-04, apart from the two GitLabs. The GitLabs are in `../gitlab/` (PC-F1-S1, #186). This part is PC-F1-S2 (#187).

It holds the config files from all eight lab hosts, both Nexus stores' setup, the versions, measured facts, and Hyper-V's view of each VM. It also holds a proof run: 20 safe checks that left the lab as it was.

Nothing here is a secret. Every file passed a redactor, and the secret scan said `SCAN CLEAN` before the commit.

## What each folder holds

| Path | What it holds |
| --- | --- |
| `hosts/<host>/INDEX.tsv` | One line per file looked for: its path, what happened to it, and how many values were redacted. |
| `hosts/<host>/files/` | Each saved config, at its path on the host. |
| `hosts/<host>/os-release`, `units.txt`, `nft-sc_enclave.txt` | The OS release, the enabled units, and the `sc_enclave` firewall table. |
| `nexus/<store>/` | Nexus setup for `vet-store01` and `tgta-import01`. Each file is one GET answer and its HTTP status. No artifacts or blobs are listed. |
| `versions/` | The repo's pins, what each host runs, each bootc host's booted image, the registry check, and `compare.txt`. |
| `hyperv/` | Each VM's settings, and the virtual switches. |
| `measured/` | Facts that move between runs: ports, disk, memory, blob counts, VM state. |
| `proof/` | The output of each of the 20 checks, and `SUMMARY.md`. |

## How it was made

On 2026-12-04 (UTC), from a lab copy on the PXE VM:

1. **Capture A** at 04:17: `lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml`. It ended with `failed=0`.
2. **Hyper-V** at 04:21: `lab/hyperv/Export-LabAsBuilt.ps1` on Windows, then `as_built_norm.py hyperv`. It ran without admin rights.
3. **Proof** at 04:21: `lab/tools/as_built/run_proof.py`. It took about 40 minutes, because it waited out the :17 and :47 quiet windows.
4. **Capture B** at 05:01: the same command as capture A. This folder is capture B, plus the Hyper-V files and the proof.

The recorded commands and rules are in `lab/README.md` (step 31) and `lab/tools/as_built/README.md`.

## Check that a re-run found no change

Run the capture again. Then compare the new folder with an older one:

```bash
diff -r -x measured -x .raw .as-built/<older> .as-built/<newer>
```

No output means the lab did not change. `measured/` is left out because sizes and times always move. On 2026-12-04, captures A and B gave no output. So the proof left nothing behind.

## Redaction and the scan

- A key named like `password`, `token` or `secret` keeps its name and loses its value, which becomes `<redacted>`. Known token shapes and bcrypt hashes go too.
- A file with a private key block, or on the deny list, is not saved at all. The proof's raw Ansible output also went through the redactor, because nothing else cleans it. That made 11 redactions in five files.

S1's scan (`lab/tools/secret_scan/`) ran twice, once on the new files and once on the committed tree. Both runs said `SCAN CLEAN`.

Other details:
- Every saved config file ends in exactly one newline. Two files in `measured/` are empty. `acquire01/containers-mem.txt` is empty because that host's only container is the rootless runner, and `podman stats` runs as root, so it can't see it. `tgta-pilot02/containers-mem.txt` is empty because that host runs no container. A later story can run the stats as the runner user, as the container list already does.
- The Nexus users' email and name keys are dropped.
- Counts and sizes appear only in `measured/` and `proof/`.

## Lines that are not routine

**`INDEX.tsv` lines that are not `saved`.** There are three. Each is a folder the lab does not have, so there was nothing to save:

- `/etc/firewalld/policies` on `bootc-lab-pxe`.
- `/etc/containers/systemd` on `tgta-pilot01`.
- `/etc/containers/systemd` on `tgta-pilot02`.

No file was `refused`. The capture play prints a "files not saved" summary at the end. Capture B ran before commit c521a2d fixed that summary, so it printed "none" by mistake. A re-run now prints these three lines. `INDEX.tsv` is the full record.

**`versions/compare.txt` lines that are not `MATCH`, `IN-REGISTRY`, `IDLE`, `CURRENT` or `ROLES`.** There is one, an `UNPINNED` line. It is the registry container on `bootc-lab-pxe`. No pin in `all.yml` covers that image's repository, so the compare cannot say whether it matches. This is a gap in the pins, not a fault in the lab. There is no `DRIFT` and no `MISSING`.

**The small runner config.** On `tgta-pilot01`, the runner `config.toml` is 98 bytes. It has no runners and no token. That is why a check for the text `token = "<redacted>"` flagged it: there is no token to redact. A second check, for any token value that is not redacted, found nothing.

## Known limit: `lab_health` and #188

`lab_health` has one check that can fail: the Nexus H2 request limit on `vet-store01` (#188). The proof keeps `lab_health` strict, so it can show `FAIL` on steps 01 and 20. On 2026-12-04 it did not fail, and both steps passed. Any other failure is real.

## The proof summary

All 20 steps passed. None ran over its time budget (`OVERRAN`). Sixteen steps only read. Four (16 to 19) wrote a test item and cleaned it up.

| Steps | What they checked |
| --- | --- |
| 01, 20 | `lab_health` before and after. |
| 02 to 08 | The enclave rules, the telemetry proxy, the media job, promotion, vetting matches and records, and the catalog import. |
| 09 to 11 | The acquire snapshot, the import station, and target A's store. |
| 12 to 15 | The pilot hosts' packages, their bootc image, and the OpenShift image load. |
| 16 to 19 | Nexus, the intake route, target A's store and the pilot's podman. Each wrote a test item and removed it. |

See `proof/SUMMARY.md` for times.

## What the proof left out, and why

| Check | Why it was left out |
| --- | --- |
| `gitlab_checks.yml` | It leaves a closed MR, pipelines and test branches on both GitLabs. That would change the GitLab snapshot. |
| `manifest_checks.yml` | It opens test MRs and runs pipelines. |
| `acquire_runner_checks.yml` | It pushes test branches, runs pipelines, and changes branch protection for a while. |
| `acquire_oci_checks.yml`, `acquire_rpm_checks.yml`, `acquire_raw_checks.yml`, `acquire_ocp_checks.yml` | They start pipelines with large downloads. |
| `acquire_drop_checks.yml` | It uploads drops. |
| `acquire_changed_checks.yml` | It opens MRs and adds drops and ledger entries. |
| `intake_drop_checks.yml` | It loads and deletes drops. |
| `catalog_import_checks.yml`, other passes | They run pipelines and upload drops, or say nothing about the build. |
| `vetting_checks.yml`, other tags | They are stale now, or run the job and leave records. |
| `promotion_checks.yml --tags separation` | It makes and revokes a token. |
| `import_station_checks.yml`, other tags | They leave "refused" lines in the import journal. |
| `ocp_load_checks.yml --tags negative` | It leaves a journal line. |
| `enclave_checks.yml --tags route` | It adds a temporary route on `acquire01`. |
| `pilot_dnf_checks.yml --tags before`, `pilot_bootc_checks.yml`, other tags | They check the state before a patch or upgrade, so they fail by design now. |
| `gate1_trace.yml` | It is not a check. P1-F8-S4 ran it on 2026-11-30. |

Checks that must not cross 02:00 UTC were left out for that reason too. The proof never ran from 01:40 to 02:35 UTC.

## What a later snapshot does

A new date folder comes at the end of Phases 2 and 3. Compare two dates to see what changed between them. Joe owns this lab.
