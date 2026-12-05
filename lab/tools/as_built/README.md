# Recording the lab as built

Four commands record the lab as built (PC-F1-S2, #187). The full design, with the proof table and the left-out table, is in [the spec](../../../docs/superpowers/specs/2026-11-30-pc-f1-s2-lab-as-built-design.md).

None of them changes a lab host, except the four write-and-clean proof steps below. Those delete what they make.

## 1. Capture (PXE VM)

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/as_built.yml
... -e as_built_out=/work/.as-built/<name>      # pick the folder
... -e as_built_hosts=vet-store01               # one host or group, not the default
```

It reads configs, ports, disks, memory, running containers, booted images and each Nexus store's settings. It writes them to `.as-built/<UTC stamp>/` on the PXE VM and prints a summary.

- Every file passes the redactor first, and a denied path is never read. A secret-named value becomes `<redacted>`.
- `hosts/<host>/INDEX.tsv` says what happened to each file. A `refused:` line is a file the redactor would not save.
- `versions/compare.txt` has one line per item. `DRIFT` and `MISSING` set `compare.rc` to 1 and are printed at the end. The play still ends `failed=0`, so read `compare.rc`. The rest are information.
- Anything that moves between runs, such as blob sizes, goes under `measured/`.
- It refuses to start from 01:25 to 02:34 UTC, so a run of about 15 minutes can't reach the 01:40 blackout. Reads are fine in the vet quiet windows, so it doesn't wait for them.
- It checks that tgta-import01 is idle before it reads that host, and again at the end. A busy station stops the play, because a read during an import would record moving data.

## 2. Hyper-V (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File lab/hyperv/Export-LabAsBuilt.ps1 -OutFile <raw.json>
python lab/playbooks/files/as_built_norm.py hyperv <raw.json> --out-root <folder>
```

The script only reads, because Hyper-V is a Windows job. It hides the user's profile path and the PC name, so the file is safe to commit. The second command sorts it into `hyperv/vms.json` and `hyperv/switches.json`.

Copy the result to the PXE VM, next to a capture, to keep it with the rest.

## 3. Proof (PXE VM)

```bash
python3 -I lab/tools/as_built/run_proof.py --vars .as-built/proof-vars.json --out .as-built/proof-<stamp> --dry-run
nohup setsid python3 -I lab/tools/as_built/run_proof.py --vars .as-built/proof-vars.json --out .as-built/proof-<stamp> > .as-built/proof-<stamp>.log 2>&1 &
```

It runs 20 steps over 16 check playbooks, in order. It writes `NN-<step>.txt` for each, then `SUMMARY.md`. `--only NN` runs one step. `--from NN` starts there. Use `--dry-run` first to see each planned start.

**The vars file.** Some steps need real data from the lab, so `--vars` points at a small JSON file. It is git-excluded and holds no secrets. The plan's Task 1 probe finds the values.
- `vet_drops`: a non-empty list of drop names vetting already holds.
- `records_drop`: one drop name.
- `snapshot_pipeline`: a pipeline number, as an integer.

```json
{"vet_drops": ["<drop-name>"], "records_drop": "<drop-name>", "snapshot_pipeline": 123}
```

**It waits for the windows by itself:**
- No step runs from 01:40 to 02:35 UTC, the nightly blackout.
- A step that touches a vet host skips the vet quiet windows, :17 to :30 and :47 to :58.
- Before steps 1, 2, 10 to 15 and 18 to 20, it checks that tgta-import01 is idle, because an import moves tags and data. Those steps read or write that host, among others. It waits five minutes and tries up to six times, then stops.

**Exit codes:** 0 every step passed or ran over its budget (`OVERRAN`). Read any `OVERRAN` step by hand. 1 a step failed. 2 bad arguments. 3 it stopped, because the import station never went idle or a write-and-clean step failed.

**Known failure.** `lab_health` (steps 1 and 20) can fail on one check: vet-store01's Nexus H2 request limit (#188). On 2026-12-04 it did not, and steps 1 and 20 passed. The proof stays strict on purpose, so if that check fails, the line shows FAIL. Any other failure is real.

Run it only after S1's live snapshot runs, never at the same time. Its pipelines and test data would look like drift to them.

## 4. Compare two captures

```bash
diff -r -x measured -x .raw .as-built/<A> .as-built/<B>
```

No output means the lab did not change, and the proof left nothing behind. `measured/` is left out because sizes and times always move. `.raw` is the capture's scratch folder. The play deletes it, so the flag is only a safety net.

## Why some checks are left out

The proof is only checks that read, or that write and then delete their own test data. A check that opens a merge request, starts a pipeline, uploads a drop or leaves a log line would change the lab, and the next capture would show it. The spec lists each left-out check and its reason.
