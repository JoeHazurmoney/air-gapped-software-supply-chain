# Adding a product: step by step

How to get a new file onto the high side of the supply chain. You need to know git, a shell with ssh, and a browser. You don't need to know the lab.

The example is the Snort 3 community rules. Talos publishes one file at one web address and replaces it twice a week. If you can add that, you can add most things.
For an RPM, an image or an OpenShift product, the entry differs, but the flow is the same. [CHANGING.md](CHANGING.md) has the entry details for each kind.

Seven steps. Steps 1 to 4 and 7 are hands-on. Steps 5 and 6 are reviews in a browser. The chain does the rest on its own.

Words used here:
- **MR:** a merge request, a proposed change that a person reviews before it merges.
- **DMZ:** the outer network that fetches files. **Enclave:** the closed inner network where files are checked. The enclave is the "high side".
- **Intake:** where files enter the enclave. **Quarantine:** where a file waits until it is checked.

## The flow on one screen

```mermaid
flowchart LR
  subgraph you["You (a shell and a browser)"]
    W1["1 Decide it belongs"] --> W2["2 Write the entry"]
    W2 --> W3["3 pin_raw.py<br/>fills sha256 and size"]
    W3 --> W4["4 Push: MR in the DMZ catalog"]
  end
  subgraph dmz["DMZ (runs on its own)"]
    W4 -->|"pipeline green,<br/>you merge"| ACQ["acquire run:<br/>fetch, check the pin"]
    ACQ --> DROP["raw drop + catalog drop<br/>to the write-only intake"]
  end
  subgraph vet["Vetting enclave"]
    DROP --> INT["intake loads<br/>into quarantine"]
    INT --> IMP["5 Import MR:<br/>you review and merge"]
    IMP --> VET["vetting: re-check the pin,<br/>scan, catalog match, record"]
    VET --> V{"6 verdict"}
    V -->|passed| OK["Done: the record<br/>says what was checked"]
    V -->|"MALWARE_FOUND"| FP["7 Look at the hit.<br/>False positive? Add an<br/>exception with a reason"]
    FP --> W4
  end
```

## The lab

Every lab name is in this box and nowhere else. In production, swap in your own. The rest of the page uses the variables set here.

| What | Lab value |
|---|---|
| Shell host (the "PXE VM") | `10.77.0.10`. It also holds the image registry, `10.77.0.10:5000`. |
| DMZ GitLab (dmz-git01) | `https://10.77.0.121`. The catalog project is `supply-chain/catalog`. |
| Vetting GitLab (vet-git01) | `https://10.77.0.130`. The projects used here are `supply-chain/catalog`, `supply-chain/vetting` and `supply-chain/bundles`. |
| Fetch host (acquire01), quarantine store (vet-store01) | You never sign in to either. They run the fetch and hold the file. |
| Images | `catalog-tools` runs the helper and the catalog checks. `acquire-tools` runs the fetch. `vet-tools` runs vetting. |

```bash
SECRETS=~/bootc/lab/.lab-secrets      # on the PXE VM
DMZ=https://10.77.0.121/supply-chain/catalog.git
REG=10.77.0.10:5000
TOOLS=$REG/bootstrap/catalog-tools@sha256:3c4fb8e019bf23eda15cfab94cc3e125c9ea5306c4d715d62f580fd561ee2859
G="-c http.sslCAInfo=$SECRETS/lab-ca.crt"
```

- `TOOLS` is the image the DMZ catalog's pipeline uses. It is the group variable `CATALOG_TOOLS_IMAGE` in the DMZ GitLab. If the two differ, use the GitLab one.
- The GitLab sign-in is `root`. Its password is in `$SECRETS/dmz-git01-gitlab-root-password` for the DMZ, and `$SECRETS/gitlab-root-password` for vetting.
- From Windows, you reach the PXE VM by its uplink address, not `10.77.0.10`. [CHANGING.md](CHANGING.md), "Before you start", sets `PXE` and `LS` for this. Then:

```bash
ssh -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$LS/known_hosts_windows -i $LS/id_ed25519 labadmin@$PXE       # a shell
ssh -N -D 127.0.0.1:1080 -o HostKeyAlias=bootc-lab-pxe -o UserKnownHostsFile=$LS/known_hosts_windows -i $LS/id_ed25519 labadmin@$PXE   # the tunnel, in its own window
```

- For the browser, set a SOCKS5 proxy at `127.0.0.1:1080` while the tunnel runs. It reaches both GitLabs.

**A lab gap.** Both GitLabs use one shared `root` sign-in, so one person can write, merge and approve. That is wrong for production. There, two different people approve: the one who writes an MR does not merge it.

## Before you start (once)

Open the tunnel and a shell on the PXE VM, and set the browser's proxy, as the lab box says. In the shell, check the tools, set the variables from the box, and run:

```bash
git --version && podman --version      # both must work; if not, stop and ask
git $G clone $DMZ ~/dmz-catalog
cd ~/dmz-catalog && git config user.name "<your name>" && git config user.email "<your email>"
```

- Git asks for a sign-in. Use `root` and the DMZ password.
- If podman can't pull `$TOOLS`, sign in once: `podman login $REG --username bootc --password-stdin < $SECRETS/registry-password`
- Next time, `cd ~/dmz-catalog && git switch main && git $G pull`.
- Step 3 needs `catalog/tools/pin_raw.py`. If your clone lacks it, pull `main` first. It arrives with the catalog tools update.

## Add a product

### 1. Decide it belongs (browser, a few minutes)

Write five short answers. You paste them into the MR in step 4. A reviewer reads them to decide.

| Question | Snort's answer |
|---|---|
| Need | The intrusion-detection sensors need current community rules. |
| Licence | GPL-2.0-only (snort.org licence, section 2.3). |
| Owner | `supply-chain`. |
| How the vendor proves the file | Only an MD5 list, on another host. There is no signature. The SHA-256 pin is the real control. |
| Size | About 330 KB. Far under the 25 GiB drop budget. |

A raw file skips the sizing run in [CHANGING.md](CHANGING.md), because `pin_raw.py` measures the real file.

### 2. Write the entry (shell, a few minutes)

In `~/dmz-catalog`, make `catalog/entries/snort3-community-rules.yaml` with any editor on the PXE VM, such as `nano` or `vi`. The file name is the entry's `id`. Copy this and change the values for your product.

```yaml
id: snort3-community-rules
description: "Snort 3 community rules (Cisco Talos)"
ecosystem: raw
license: GPL-2.0-only
support_end: 2027-11-27
owner: supply-chain
size_bytes: 0
notes: >-
  Talos publishes no end date, so support_end is a date to check again. Talos updates these
  rules about twice a week at the same URL. Each update is a two-line bump made with
  catalog/tools/pin_raw.py. Talos publishes only an MD5 list, which the helper checks.
  The SHA-256 pin is the control.
source:
  url: https://www.snort.org/downloads/community/snort3-community-rules.tar.gz
  latest_url_reason: "Talos serves only the latest rules at this URL, with no versioned copy. The sha256 pin stops any change from passing unreviewed."
  md5_list_url: https://www.snort.org/downloads/community/md5s
verification:
  method: sha256
  sha256: "0000000000000000000000000000000000000000000000000000000000000000"
scan_exceptions: []      # leave empty unless step 7 shows a false positive
```

- Leave `size_bytes` and `sha256` as shown. Step 3 fills them.
- `latest_url_reason` is needed because the URL has no version. The checker refuses an unversioned URL without it.
- `md5_list_url` is optional. Use it when the vendor publishes only MD5 sums. Only `pin_raw.py` reads it.
- [README.md](README.md) explains every other field.
- Stage it with `git add catalog/entries/snort3-community-rules.yaml`, so step 3's `git diff` shows only what the helper changes.

### 3. Pin it (shell, about a minute)

```bash
cd ~/dmz-catalog
podman run --rm -v "$PWD":/w:Z -w /w "$TOOLS" python catalog/tools/pin_raw.py snort3-community-rules
```

It downloads the file over https and works out the SHA-256 and the size. It checks the vendor's MD5 line. Then it rewrites those two lines and nothing else. It never runs git. It prints:

```
sha256: "0000...0000" -> <new sha256>
size_bytes: 0 -> <new size>
```

The old value is printed as written, so the old hash has its quotes. Run `git diff`. Only those two lines should differ from the staged draft. The quotes around the old hash go too, so the new hash is bare. Paste the printed lines into the MR.

**Done when:** the command exits 0 and `git diff` shows the two new values. If it stops, it prints one `ERROR` line and writes nothing. An MD5 mismatch means a bad copy. Run it again, and if it repeats, stop and ask.

Check the entry before you push:

```bash
podman run --rm -v "$PWD":/w:Z -w /w "$TOOLS" python catalog/tools/validate_catalog.py catalog/entries
```

### 4. Push and merge in the DMZ (shell, then browser)

Start from a fresh `main`, and give each change its own branch name. A name used before would stop `git switch -c` with "already exists". Your staged file comes along.

```bash
git switch main && git $G pull
git switch -c snort3-$(date +%Y%m%d-%H%M)
git add catalog/entries/snort3-community-rules.yaml
git commit -m "catalog: add snort3-community-rules"
git $G push -o merge_request.create -o merge_request.target=main -o merge_request.title="catalog: add snort3-community-rules" origin HEAD
```

The push opens an MR. Paste step 1's answers and step 3's output into its description. The pipeline runs the unit tests, the checker and the closure check. The merge button stays off until it is green.

Merge it. A merge starts an acquire run at once. It fetches the file, checks the SHA-256 against your pin, and sends a raw drop and a catalog drop to the intake. The run takes about a minute and a half.

**Done when:** the MR is merged and the acquire run in the DMZ is green.

### 5. Review and merge the import (browser, about an hour later)

The intake loads the drops into quarantine. Then a job opens an import MR on the catalog project in the vetting GitLab. The intake runs at :17 and usually starts about :23. Look from about :25.

In the diff, check:
- Your new entry file is in it. Everything else is something you expect: the description lists the DMZ commits since the last import.
- The `url` is the address you meant, and it is https.
- The `sha256` is the one in your DMZ MR.
- `scan_exceptions` is empty. If it lists any, read each reason and the evidence in the DMZ MR. Don't merge unless you are convinced.

Merge it when its pipeline is green. [CHANGING.md](CHANGING.md) step 8 has the refusal codes.

**If the pipeline is red with `SCHEMA` errors** that name `scan_exceptions`, `latest_url_reason` or `md5_list_url`, the vetting catalog's schema is older than your entry. On this kind of branch the job checks your entry with the schema and tools on `main`. This happens only when the same import also carries the catalog's own schema or tool change. It does not happen for an ordinary product. Don't merge. Have the lab maintainer merge a seed update MR with the new schema and tools first (CHANGING.md step 8, point 4). Then run the failed job again.

**Vetting waits for you.** While the import MR is open, vetting holds the new drop. So a late merge only delays the verdict. After a week, vetting goes ahead without it and rejects the file as `NOT_IN_CATALOG`. If that happens, merge, then re-vet (step 7).

**Done when:** the import MR is merged.

### 6. Read the verdict (browser)

Vetting runs every hour, at about :53, and a run takes about a minute. After you merge the import, look from the next :55. In the vetting GitLab, open the `bundles` project, branch `vetting`, file `vetting/<drop>.json`. The drop is the newest `drop-<yyyymmdd>-<n>-raw`. Find the item for `snort3-community-rules.tar.gz`. Its `path` starts `content/raw/snort3-community-rules/`.

It should say:
- `verdict: passed`
- `catalog_match` with `entry: snort3-community-rules`
- `malware-scan` as `passed`

`passed` means that the bytes equal your reviewed pin, ClamAV found nothing, and the reviewed catalog names the file. The file sits in quarantine, at `quarantine-raw/sha256/<hash>/<name>`. A record for the file is also in `records/` on the same branch. Nothing is released yet.

The item also has a `decision` block. It says whether a person must look before the file promotes. A raw file like this one has no SBOM, so a `passed` one is `auto`: nothing waits for a click. For other products, `approval` means a person must look first. That happens for:
- a fixable Critical or High finding, or a secret;
- a failed or missing scan;
- an operating system the database doesn't cover, or an old vulnerability database;
- a problem in the exceptions file;
- an OpenShift item, or an item the checks couldn't decide.

The `reasons` list names each one. `blocked` is a rejected item, and it never promotes.

**Done when:** the verdict is `passed`.

### 7. If it is `MALWARE_FOUND`

The scan found a signature in the file. Stop. Don't add anything yet.

**Read the hit.** The item's `malware-scan` check names the signature and the file. For a `.tar.gz`, the file reads `<file> (member <path inside>)`. If the check ends `(+2 more)`, there are more hits. Find every one before you decide, and never judge only the first.

Also check that the item's other checks passed, the pin and `catalog-match`. An exception is honoured only when the file matched the catalog.

**Decide: is it a false positive?** It is only if all of these hold:
- You can open the named file and see what text or bytes the signature matched.
- That content has a plain, harmless reason. Rule files hold attack strings on purpose, so a rule that quotes one can trip a signature.
- The signature describes something that could really be in this kind of file.
- The hit is only on this vendor's file, which still matches your pin.

**If you're unsure, it isn't a false positive: stop and ask.** Never add an exception to get a green run.

**If it is one,** start from a fresh `main` (`git switch main && git $G pull`) and add it to the entry. Then send it through steps 4 and 5 again, on a new branch name as step 4 shows. Put the evidence in the DMZ MR: the verdict line, the member name and the text that matched. The second person decides from that.

```yaml
scan_exceptions:
  - signature: <name exactly as the verdict prints it>
    reason: "<what bytes matched, why they are harmless, who looked, date>"
```

- `signature` is the exact name `clamscan` printed. No wildcards. 3 to 128 characters.
- `reason` is at least 20 characters. It states the decision. The MR holds the evidence.
- The checker refuses a "couldn't scan" result (`Heuristics.Limits.*` or `Heuristics.Encrypted.*`) and any EICAR name. It also refuses a name listed twice, and more than 10 items.
- The exception covers this one product, and no other.
- **It stays in the entry.** It applies to every later update of this product, and to that signature in any file of the product. A later update could add a real threat that matches the same name, and it would pass. Remove the exception when you no longer need it.

**Re-vet.** When the import MR is merged, open the `vetting` project in the vetting GitLab. Go to Build, Pipelines, Run pipeline, on `main`. Add the variable `VET_AGAIN` with the name of the drop from step 6, the one with the hit. The new verdict replaces the old one, and git keeps both.

**What to expect.** Vetting scans the file again, alone, with `--allmatch`. It passes only if every hit is on your list. It then says `nothing found except waived: <names>` and fills a `waived` list. A second, unlisted signature is still `MALWARE_FOUND`. Stop and ask.

## Update a product

Talos changes the file at the same address, so an update is five steps:
1. In `~/dmz-catalog`, run `git switch main && git $G pull`, then step 3's command.
2. Push a new branch from a fresh `main` and open the MR, as in step 4. Paste the printed old and new values.
3. Merge it when the pipeline is green.
4. Merge the import MR (step 5).
5. Read the new verdict (step 6). If it has a `waived` list, read it. A file or member you never reviewed is a new decision, so treat it as step 7. Remove an exception you no longer need.

For a versioned URL, change the `url` first, then run `pin_raw.py`.

## Use it on a system

A product is in the catalog, but no system uses it yet. The owner of a system adds `- catalog: snort3-community-rules` to its manifest, by MR in the vetting GitLab's `manifests` project. They then fix any pin that broke. [CHANGING.md](CHANGING.md) steps 9 and 10 show how.

## Why this is safe

| Control | What it stops |
|---|---|
| A reviewed MR in each enclave. In production, two people. | One person changing the catalog alone. |
| A SHA-256 pin in the entry | The bytes changing after review. A changed file fails at the fetch and again in vetting. |
| A fresh container for each acquire job | One job leaving anything behind for the next. |
| A write-only intake | The DMZ reading or changing what it already sent. |
| Quarantine | A file being used before it is judged. |
| A re-check in the enclave against its own reviewed catalog | The DMZ's word counting for anything. A file the catalog doesn't name is rejected. |
| The chain's own ClamAV database | A hit that depends on a database an outsider chose. |
| Exceptions that are named, reasoned, reviewed, limited to one product and re-checked with `--allmatch` | A hit being waved through, or a second hit hiding behind a listed one. |
| A record of every check | Not knowing, later, what was checked. |

**One real gap.** An exception waives its signature in any file of the product, for as long as it stays in the entry. A real threat that matches the same name would pass. The review, the re-scan and `waived` in each verdict narrow this, but they don't close it. On a whole-repo entry it is wider still: every package in the repo matches that one entry, so the exception covers all of them.

## If something goes wrong

| What you see | Why | What to do |
|---|---|---|
| The acquire run fails with `DIGEST_MISMATCH` | Talos updated the file after you ran `pin_raw.py` | Follow "Update a product", which starts with a pull. The whole raw drop fails with it, so do this soon. |
| `pin_raw.py` prints `ERROR` | `MD5 mismatch`: a bad copy, or Talos is mid-update. A refused redirect or failed download: Talos moved the file or dropped https. | Try again in a few minutes. If it repeats, stop and ask. The fetch fails safe. |
| The pipeline shows `FLOATING` | The `url` has no version and no `latest_url_reason` | Add `latest_url_reason` (10 characters or more). |
| The pipeline shows `SCAN_EXCEPTION` | An exception the checker can never allow | Remove it. See step 7 for what is refused. |
| No import MR after the merge | The acquire run, the intake or the hourly job isn't done | Check the run, then wait until about :25. [CHANGING.md](CHANGING.md) has more. |
| The verdict is `NOT_IN_CATALOG` | Vetting ran before the import MR merged, or after the wait ended | Merge the import MR, then re-vet with `VET_AGAIN`. |
| The verdict is `SCAN_LIMIT` or `SCAN_UNREADABLE` | ClamAV could not read all of it | This is not a false positive and can't be waived. Stop and ask. |
| The verdict is `NOT_SCANNED` after you added an exception | The second scan did not repeat the listed hit, so the two scans disagree | Vetting fails closed. Don't add more exceptions. Stop and ask. |
