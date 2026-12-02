# Lab screenshots

Every story ends with one to three screenshots of what it built. They go in the vault's
`architecture-software-supply-chain/screenshots/<story>/`, with a caption in its
`Screenshots.md`. This tool takes them the same way every time:
- headless Chromium at 1440×960, light theme;
- signed in as `root` on both GitLabs and `admin` on both Nexus stores. The `vet-dev` site signs in to vet-git01 as the Developer `vet-dev` instead, to show what a Developer can't do;
- run on the PXE VM, so the passwords never leave it.

| File | What it is |
|---|---|
| `pages.json` | The pages, one entry per screenshot: `story`, `name` (the file name), `site` (`vet`, `vet-dev`, `dmz`, `nexus`, `tgta` or `file`), `path`, `mode`, and optionally `click` (the text of a row or tab to open, for a page with no URL of its own), `scroll_to` (the text of a heading or row to bring to the top) and `timeout_s` (seconds to load, 60 by default, for a heavy page). |
| `shots.py` | Signs in and saves `/out/<story>/<name>.png` for each entry. |
| `Containerfile` | Playwright for Python, pinned by digest. |
| `run.sh` | Builds the image once, then runs it with the five password files mounted read-only. |

The `mode` values:
- `top`: the first screen. This is the default.
- `full`: the whole page, where the page itself scrolls.
- `bottom`: the end of a job log.

The `file` site shows a file you downloaded, such as a drop's reviewer page. GitLab shows HTML in a repo as text, so fetch the file with the API first. Put it under `~/screenshots-files` on the PXE VM, or set `SHOTS_FILES`. The entry's `path` is then relative to that folder, such as `/drop-20261126-180-oci/index.html`.

## Adding a story's screenshots

1. **Add entries to `pages.json`.** Pick pages that show the story's result: a pipeline graph, a job log's end, an MR, a settings page.
   - Avoid pages that can show a secret, for example CI/CD variable values or a runner's registration page.
   - GitLab won't display a file inside job artifacts, only offer it for download. Copy such a file next to the screenshots as text instead.
2. **On the PXE VM,** after copying the lab (`lab/README.md` step 2):

   ```bash
   cd ~/supply-chain && lab/tools/screenshots/run.sh P1-F2-S5
   ```
3. **From Git Bash on Windows,** copy the files into the vault, then open each one and check it shows no secret:

   ```bash
   K=../architecture-bootc-airgap/lab/.lab-secrets
   IP=$(powershell -ExecutionPolicy Bypass -File ../architecture-bootc-airgap/lab/hyperv/Get-BootcLabPxeIp.ps1)
   ssh -o UserKnownHostsFile=$K/known_hosts_windows -i $K/id_ed25519 labadmin@$IP 'cd ~/screenshots-out && tar cf - P1-F2-S5' \
     | tar xf - -C ~/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots
   ```
4. **Add the captions** to `Screenshots.md`, then delete `~/screenshots-out` on the VM.

An entry that shows a moment in time, such as an open MR or an open issue, may not look the same if taken again. The vault copies are the record.

The first build pulls about 2.5 GB onto the PXE VM. The image is kept for later runs.
