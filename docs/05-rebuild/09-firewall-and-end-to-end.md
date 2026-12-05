# Stage 9: The enclave firewall and one run end to end

## What this stage builds

This stage puts a firewall on every supply-chain host. Then it sends one real catalog change through every piece built so far. The change goes from a merge in the DMZ to a verified drop inside.

- **Hosts and services:** the DMZ, vetting and target A hosts, each with its own firewalld zones. The run also uses the DMZ GitLab, the acquire runner, the intake and Nexus.
- **Wins served:** [win 3, Send it through one door](../01-overview/03-small-wins.md#win-3-send-it-through-one-door). The door is only safe once a firewall leaves one flow between the zones. The run also shows [win 2, Fetch it automatically](../01-overview/03-small-wins.md#win-2-fetch-it-automatically) joined to win 3.
- **Time:** the firewall play is not measured as a whole. The [step 21](../../lab/README.md#21-one-run-from-a-catalog-change-to-a-verified-drop-p1-f2-s7-vm) README line says a whole run takes about 6 hours. One measured run had phases and checks that added up to about 53 minutes, with the heavy checks off. Plan for the longer figure.

## Before you start

- **The stage before:** [stage 8](08-target-a-and-media.md). All eight hosts must exist and answer, and the checks from stages 5 to 8 must pass.
- **Shells:** the firewall play and the end-to-end run go from the PXE VM, in `~/supply-chain`, through `lab/run-tools.sh`. The change recipe in item 2 starts in Git Bash on Windows. You copy the lab again before the run.
- **Nothing else running:** the firewall play restarts network zones one host at a time. The end-to-end run wants a quiet lab for its whole length.
- **A real catalog change:** the end-to-end run needs one change that is ready to merge. The lab has no built-in sample change or no-change mode. Item 2 gives a recipe. The README's example moves the OpenShift operators pin.

## Steps

1. [Step 20](../../lab/README.md#20-the-enclave-firewall-p1-f0-s4-vm) puts firewalld zones on every host. It runs on the PXE VM.
   - **Why:** the lab switch is flat. So without zones the DMZ, the vetting enclave and target A can reach each other. The policy page, [the DMZ to vetting firewall](../06-reference/firewall-policy.md), says what each wall must allow.
   - **What the README assumes:** the `bootc/server` image carries the `firewalld` package. It comes from architecture-bootc-airgap, so build the image from a checkout at or after the pinned commit in `lab/fetch-roles.sh`. The image leaves the service off. `enclave_firewall.yml` turns it on before it writes any zone. A host without the package is not covered.
   - **Check the package first.** Run `lab/run-tools.sh ansible supply_chain -m command -a "rpm -q firewalld"` on the PXE VM. Every host should print a package name. tgta-pilot02 is exempt, so it may report not installed. This command was not run on a fresh build.
   - **Order:** run `enclave_firewall.yml` with `--check --diff` first, then for real, then `enclave_checks.yml`. The play goes one host at a time and stops at the first failure. It loads the management rule before it moves the network card, so it can't lock you out.
   - **Two named flows stay open:** acquire01 to vet-store01 on port 8443, and acquire01 to dmz-git01 on port 443. Everything else between zones is refused.
   - **The exempt host:** tgta-pilot02 is marked exempt in its host variables. The vendor image it moves to later has no firewalld. The play names it and skips it.
2. [Step 21](../../lab/README.md#21-one-run-from-a-catalog-change-to-a-verified-drop-p1-f2-s7-vm) takes the change end to end. It runs on the PXE VM.
   - **Why:** each earlier stage was proven alone. This run proves that the pieces join up, and that the join still holds behind the new firewall.
   - **Make the change on Windows first.** Edit the files in the repo, then copy the lab again with the copy command in [step 2](../../lab/README.md#2-copy-this-repos-lab-to-the-vm-git-bash-on-windows). The copy must match the DMZ `main` except for your change files. The preflight fails on any other difference.
   - **A recipe for the change.** Use the OpenShift operators pin, as the README does. Follow the [ocp section of the changing guide](../../catalog/CHANGING.md#ocp). Do not follow section A, which is written for the gitlab-runner bump. Do the five parts below on your own checkout, and stop before the run. The run acquires, opens the DMZ merge request and carries it across for you.
     - Setup: run the [helper block](../../catalog/CHANGING.md#before-you-start-once-per-session) once in Git Bash. It defines `pxe`, `LS` and `ACQ`.
     - Part 1 (ocp item 1): look up the digest of the index tag the entry uses now. The new value changes over time, so this guide cannot print it. The command is in the code block below. It needs the Red Hat auth file from stage 7, and the `acquire-tools` image on the PXE VM. If that image is missing, `catalog/sizing/run.sh` builds it. The command is from the changing guide and was not run on a fresh build.
     - Part 2 (ocp item 2): put the new digest in by hand in three places. Nothing writes it for you.
       - `source.operators.catalog` in `catalog/entries/ocp-operators.yaml`. Keep the form `repo:tag@sha256:...`.
       - The `ocp-operators` entry in `catalog/sizing/candidates.yaml`, in the same form. The measure reads the digest from this file.
       - `__isc_catalog` in `lab/playbooks/acquire_ocp_checks.yml`. That one has no tag: `registry.redhat.io/redhat/redhat-operator-index@sha256:...`. It is lab code, so it is not a change file. Skip it and Phase C fails hours into the run, with its message hidden.
       - Check that the new digest is not the old one. If the tag has not moved, you have no change. Stop, and pick a different catalog change.
     - Part 3 (ocp item 3): re-measure with `catalog/sizing/run.sh`, without `--rpm-only`. Export `REGISTRY_AUTH_FILE` in the PXE shell first, as the code block shows. Without it the record quietly falls back to an estimate. Copy and run it as the changing guide's measure part says.
     - Part 4 (ocp item 4): check that each package's channel and version still exist in the new index. Compare the new image list in `measured.json` with the old one. Look for a missing operator or bundle image.
     - Part 5 (the changing guide's check part): run the three checks and make sure they pass.
   - **List every file you edited under `catalog/`** in `e2e_change_files`, as the code block below does. A listed file that is the same as DMZ `main` fails the preflight. An edited catalog file that is not listed fails it too. List `catalog/SIZING.md` only if `git diff` shows a change in it.
   - **No change to hand?** There is no flag to skip the change. A reader who changes nothing has nothing to merge, so the run cannot start.
   - **Write the vars file in the lab copy:** it holds the change files and a title. It lives beside `lab/` on the PXE VM, outside the folders that a new copy replaces. The lab copy there has no git, so nothing tracks the file.
   - **Run the preflight first.** It reads only, and it takes about a minute. It also fails when a merge request is open in the DMZ catalog. It fails as well when a `dmz/` import MR is open in the vetting catalog. It fails too when the clock is in the quiet hours.
   - **Then run it for real** in the background, with a log. Start between 02:35 and 17:00 UTC, and stay out of :17 to :30 and :47 to :58.
   - **Leave the import MR alone until you have read it.** The run stops with that MR open on purpose. A person merges it, and that merge starts vetting.

```bash
# Parts 1 and 3, on the PXE VM. The new digest is the sha256sum line, with "sha256:" in front.
export REGISTRY_AUTH_FILE=~/bootc/lab/.lab-secrets/rh-registry-auth.json
podman run --rm -v "$REGISTRY_AUTH_FILE:/auth.json:ro,Z" localhost/acquire-tools:latest sh -c 'skopeo inspect --raw --authfile /auth.json docker://registry.redhat.io/redhat/redhat-operator-index:v4.22 | sha256sum'

# The run, on the PXE VM, in ~/supply-chain
cat > .e2e-vars.yml <<'EOF'
e2e_change_files:
  - catalog/entries/ocp-operators.yaml
  - catalog/sizing/candidates.yaml
  - catalog/sizing/measured.json
  # add catalog/SIZING.md here only if git diff shows it changed
e2e_change_title: move ocp-operators to the current index
EOF
lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e @/work/.e2e-vars.yml
nohup lab/run-tools.sh ansible-playbook lab/playbooks/e2e_acquire.yml -e @/work/.e2e-vars.yml -e e2e_go=true > ~/e2e-run.log 2>&1 &
```

## What you should see

- **After [step 20](../../lab/README.md#20-the-enclave-firewall-p1-f0-s4-vm):** `enclave_checks.yml` ends with exit 0. Every cross-zone pair is `blocked`, and the two named flows are `open`. A second run of `enclave_firewall.yml` reports `changed=0`.
- **After the route check:** `enclave_checks.yml --tags route` adds a temporary route on acquire01 and removes it. It must still show that only the named port gets through.
- **After [step 21](../../lab/README.md#21-one-run-from-a-catalog-change-to-a-verified-drop-p1-f2-s7-vm), the preflight:** it passes all its checks and starts nothing.
- **After the full run:** Phase A ends with `JOIN OK` from `e2e_join.py`. Phase B shows the intake rejecting a broken drop with `MISSING_FILE`, then loading the re-send under a higher ID. Phase C prints one summary table of each earlier story's checks.
- **The import MR:** it stays open for a person to read and merge.

## Compare with the lab as built

Compare the firewall and the end-to-end run with the lab as built. Capture your build first (see [how to capture and diff your build](12-record-and-compare.md#steps)). Run this compare only after stage 11, when the whole lab exists. A capture needs tgta-import01, which stage 8 builds, so an earlier capture fails ([#211](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/211) covers capturing a partly built lab). Expected: only the lines in the [expected differences](12-record-and-compare.md#expected-differences).

**Running the checks.** Run each check on the PXE VM, from the lab copy in `~/supply-chain`. Use the command from the proof file's first lines. `enclave_checks.yml` touches vet-git01 and vet-store01. So keep it out of the quiet windows: :17 to :30, :47 to :58 and 01:40 to 02:35 UTC. [`run_proof.py`](../../lab/tools/as_built/README.md#3-proof-pxe-vm) waits for them by itself.

- **The zones.** Each host folder in `snapshots/2026-12-04/lab/hosts/` holds `files/etc/firewalld/zones/` and `policies/`. Compare each of yours with it by host. Use `diff -r`. The seven lab hosts have `sc-lab`, `sc-peers` and `sc-containers` zones, and they should match. The PXE VM has only `zones/internal.xml` and no `policies/`.
- **The rule table.** Each of the seven lab hosts has an `nft-sc_enclave.txt`, for example `snapshots/2026-12-04/lab/hosts/vet-git01/nft-sc_enclave.txt`. It lists the rules that hold the enclaves apart. Yours should match. The PXE VM's file says only `absent`, because it has no such table.
- **The enclave checks.** `snapshots/2026-12-04/lab/proof/02-enclave.txt` is the output of `enclave_checks.yml`. Its first lines name the command that was run. Run the same one, then compare the recap: it should say `failed=0` for every host.
- **The run's counts.** `snapshots/2026-12-04/gitlab/dmz-git01/acquire/pipelines.yaml` lists the acquire pipelines and their jobs. `snapshots/2026-12-04/gitlab/dmz-git01/acquire/records/` holds the records of the newest nightly. Compare the number of jobs and the kinds of record, not the file contents.

## If it goes wrong

- **A host is not covered by the firewall:** it has no `firewalld` package. Its image was built before the firewall change, so reinstall it from a current image.
- **A check expects 403 and gets 000.** With the zones on, acquire01 gets no HTTP answer from vet-store01 on ports 443, 5002 and 5003. Port 8443 still gives 403. The checks now accept both. See [page 02](../03-as-built/02-dmz-acquire.md) for the first run that found it.
- **`acquire-ocp` ends in `MIRROR_FAILED`:** the job makes up to 3 attempts at each oc-mirror call on a network error. It waits 60 s and then 180 s. `MIRROR_FAILED` means the attempts ran out. The first measured run failed on one dropped read, before the retry existed. As a fallback, merge a comment-only change in the entry, and the pipeline sends the pin again.
- **The preflight stops on the catalog:** your lab copy differs from the DMZ `main` in more than the change files. Prose `*.md` files are skipped. Copy the lab again, or reset the extra edits.
- **The preflight stops on the clock:** you are in a quiet window. See the [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows). Wait for the next free slot.
- **Phase C stops at `s6-ocp`, and the message is hidden:** the digest in `__isc_catalog` is the old one. Fix it in `lab/playbooks/acquire_ocp_checks.yml`, copy the lab again, and run `acquire_ocp_checks.yml` alone. Do not re-run with `e2e_phases=[C]`. The preflight always runs, and after Phase A it fails on the open import MR and on the drift check.
- **A run was killed part way:** the intake schedule was switched off for the run. Run `intake_job.yml` to put it back.
- **A `BREAK` line from the join:** it names a rule and a pin or record. Don't change acquire or intake code during the run. Open an issue for the story that owns the piece.
- **Something else touches the lab mid-run:** don't merge or play anything on either GitLab while the run goes. The [quiet windows](../03-as-built/05-lab-and-operations.md#quiet-windows) apply to every item in this stage.
