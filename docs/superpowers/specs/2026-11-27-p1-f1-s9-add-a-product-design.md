# P1-F1-S9: add a new product, step by step (design)

- **Story:** P1-F1-S9, issue [#100](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/100). Phase 1.
- **Branch:** `100-p1-f1-s9-add-a-product`, from `main` at `003afd7`. **Worktree:** `Documents\claude-code\asc-100-p1-f1-s9-add-a-product`.
- **Feature note (vault):** `plan/features/P1-F1 Control plane.md`, section P1-F1-S9 (new).
- **Builds on:** P1-F1-S7's `catalog/CHANGING.md`, P1-F2-S4's raw acquire, P1-F4-S2's malware scan (merged, PR #99), and P1-F4-S3 and S4 (code complete, not merged yet).
- **Status:** approved (Joe, 2026-11-27). Joe also concurred with plan calls 2, 3, 4, 7 and 8 (PyYAML, every EICAR name, the `.UNOFFICIAL` suffix, `support_end`, the entry copy-back). Plan: `docs/superpowers/plans/2026-11-27-p1-f1-s9-add-a-product.md`.

## Calls for Joe to check first

Most important first. Joe made calls 1, 2 and 4. The rest are Claude's, each marked.

1. **Each Snort update is a two-line bump** (a new SHA-256 and size), helped by a script. It is not an automatic feed. *(Joe, 2026-11-27.)*
2. **Known false positives are named exceptions in the catalog entry, each with a reason.** Any other detection still rejects. *(Joe, 2026-11-27.)*
3. **A file with a waived hit is scanned again with `--allmatch`.** ClamAV stops at the first match in a file. Without a second scan, waiving that first hit would hide any real one behind it. *(Claude's call: this is what keeps a named exception from becoming a blind spot.)*
4. **How the waiver path is proven live.** Today's Snort 3 rules scan clean. So the real Snort run may never use an exception. See "Live proof". *(Settled: W1, a lab check with a test signature. Joe, 2026-11-27.)*
5. **The hands-on steps run in one shell on the PXE VM.** It has the uplink, podman and a route to dmz-git01, so the shell work needs no tunnel and no Windows Python. Merges happen in the browser, set up once by the lab's existing GitLab access notes (the SOCKS tunnel). *(Claude's call: one place to type commands is the biggest single saving over `CHANGING.md`.)*
6. **The verdict names the file inside an archive.** The stager unpacks raw `.tar`, `.tar.gz` and `.tgz` files member by member, as it already does for OpenShift archives, and scans each member as well as the whole file. Otherwise a hit names only `snort3-community-rules.tar.gz`, and the reviewer must search 1.8 MB of rules by hand. *(Claude's call, after the builder check: the reviewer can't judge a hit they can't find.)*
7. **Who approves what.** In production, the person who adds a product merges the DMZ MR, and a different person in the vetting enclave merges the import, exceptions included. The lab signs in as `root` on both GitLabs, so one person does both. `ADDING.md` says this plainly, and this story adds no approval rules (GitLab CE has no required approvals). *(Claude's call: say the lab gap, don't paper over it.)*
8. **Builds after S3 and S4 merge.** This story changes `scan.py` and `stage.py`, and adds a field to S4's vetting record. *(Claude's call: avoids a three-way merge in the vetting code.)*

## Why

Joe (2026-11-27): if the process is hard, people go around the secure supply chain. If it is easy, they'll use it once they see how easy it is, and it makes their job easier.

Today the only written path is `catalog/CHANGING.md`, section B. It is 637 lines in total and starts with SSH tunnels, a lab CA and a sizing run. It also keeps hand steps that later stories replaced. It is a good reference but a poor first read.

Snort community rules are the worked example, for two reasons. They are a real need. And rule text often trips ClamAV signatures, which S2 rejects with no allowlist. So adding Snort tests the instruction and the false-positive path together.

## What already exists

- **A raw file needs no new code.** An entry with `url` and `verification.method: sha256` runs through acquire (`acquire_raw.py`), the drop, intake and vetting today. S1 checks the bytes against the reviewed catalog's pin, and S2 scans them.
- **The catalog checker refuses an unversioned URL.** `validate_catalog.py` (line 109) says "has no version in its path; it can change without notice". Snort's URL has no version.
- **A failed raw file fails the whole raw drop** (`docs/drops-and-all-or-nothing.md`). S8's ledger fetches only pins not sent before, so a Snort file is fetched only right after its bump merges.
- **S2 rejects every detection** (`scan.py`, `item_check`). Its spec left an allowlist to Phase 2. This story brings it into Phase 1, by Joe's call.
- **`clamscan` runs without `--allmatch`** (`clamscan.py`, lines 34 to 37). It reports one signature per file.
- **Re-vetting a drop** is a hand run with `VET_AGAIN=<drop>`. The new verdict replaces the old one, and git keeps both.
- **S4's record** copies each check's `name`, `result`, `code` and `detail`, with `additionalProperties: false`.

### Snort community rules (checked 2026-11-27)

- **URL:** `https://www.snort.org/downloads/community/snort3-community-rules.tar.gz`. No account or oinkcode is needed. It redirects (302) to a signed `snort-org-site.s3.amazonaws.com` link that lasts an hour. `acquire_raw.py` already follows https-only redirects.
- **Vendor check:** an MD5 list only, at `https://www.snort.org/downloads/community/md5s`, on a different host from the file. Each line reads `  <md5> <name>`. There is no signature.
- **Today's file:** 333,578 bytes, SHA-256 `950899a8a663cfa497d15ed979943f6754fc20673ac948a3d9bf40bab3d0922f`, MD5 `8cc2561d…` (it matches the list). The folder holds `snort3-community.rules` (1.8 MB), `sid-msg.map`, `LICENSE`, `VRT-License.txt` and `AUTHORS`, dated 2026-11-25.
- **Updates:** usually Tuesdays and Thursdays (Talos blog, June 2022). The URL serves only the latest.
- **Licence:** GPL-2.0-only (snort.org licence, section 2.3). The registered and subscriber rules have other terms and are out of scope.
- **Scan today:** clean. ClamAV 1.4.6 with the chain's database (`daily 28194`), `--allmatch`, on the archive and on each unpacked file, found nothing. Known false positives elsewhere include `Win.Trojan.Graftor-5726`, `Html.Trojan.Blackhole-65`, `Js.Coinminer.Moonify-6508852-2` and `Exploit.HTML.MHTRedir-8`. Those were on other rule sets or older databases.

## Goals

1. **One short work instruction for adding a product,** in plain words, that a person new to the chain can follow without help. Snort is the worked example throughout.
2. **The instruction says how the design keeps each step secure,** so a reader sees why the easy path is also the safe one.
3. **Snort 3 community rules come through acquire, drop and vet,** and pass vetting.
4. **Known false positives don't block a product.** A reviewed exception, with a reason, lets a named signature through for one product. Everything else still rejects.
5. **A Snort update is quick:** one command and two merges.

## Non-goals

- Promoting Snort or putting it in a system's manifest. The story stops at vetting, as Joe asked. The instruction still shows the manifest step in general terms.
- Snort 2.9 rules, and the registered or subscriber rules (they need an oinkcode, which is a secret).
- An automatic Snort feed (Joe chose the bump).
- Rewriting `CHANGING.md`. It stays the detailed reference. This story only links the two and fixes anything in it that the new page proves wrong.
- Making the import review or the policy gate automatic (P1-F4-S6, S7).

## Anti-goals

- **An exception that hides a real detection.** A waived signature must never mask a different one in the same file.
- **An exception that spreads.** It applies to one catalog entry, never to another product or to the whole scan.
- **An instruction longer than the work.** If a step needs a paragraph of caveats, the step is the problem.
- **A test product in the reviewed catalog** (S2's rule). Test content rides under real entry IDs, in lab-only drops.

## Approaches

### How an update reaches the chain

- **A. A two-line bump per update (Joe's pick).** A helper downloads the file and writes the new SHA-256 and size into the entry. A person opens the MR. No new trust rules are needed: the hash is reviewed, and vetting can pass it. The cost is about two small MRs a week.
- **B. An automatic feed.** There's nothing to do per update. But it needs a new acquire fetcher, and the only vendor check is MD5. Vetting could pass it only on "scanned and plain text", a weaker rule than anything else in the chain.

### How false positives are handled

- **1. Named exceptions in the catalog entry (Joe's pick).** The entry lists exact ClamAV signature names, each with a reason. The list reaches the enclave through the reviewed import, like the pin. It survives updates. The risk is a real threat that matches a waived name, in that one product.
- **2. Exceptions held by the vetting team, tied to one exact file.** This is strictest. But every update is rejected first, then needs a second MR to waive it, which makes about four MRs a week.
- **3. ClamAV's own ignore list (`.ign2`).** It's one line, but it turns a signature off for every product and leaves no record.

## Design

### Overview

```mermaid
flowchart LR
  subgraph you["You (the PXE VM shell and a browser)"]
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
    VET --> V{"verdict"}
    V -->|passed| OK["6 Done: the record<br/>says what was checked"]
    V -->|"MALWARE_FOUND"| FP["7 Look at the hit.<br/>False positive? Add an<br/>exception with a reason"]
    FP --> W4
  end
```

Steps 1 to 4 and 7 are the only hands-on work. Step 5 is a review in the browser. Everything else runs on its own.

### 1. The Snort entry

`catalog/entries/snort3-community-rules.yaml`:

```yaml
id: snort3-community-rules
description: "Snort 3 community rules (Cisco Talos)"
ecosystem: raw
license: GPL-2.0-only
support_end: <a date to check>
owner: supply-chain
size_bytes: 333578
notes: >-
  Talos updates these about twice a week at the same URL. Each update is a two-line
  bump made with catalog/tools/pin_raw.py. Talos publishes only an MD5 list, which the
  helper checks; the SHA-256 pin is the control.
source:
  url: https://www.snort.org/downloads/community/snort3-community-rules.tar.gz
  latest_url_reason: "Talos serves only the latest rules at this URL, with no versioned copy. The sha256 pin stops any change from passing unreviewed."
  md5_list_url: https://www.snort.org/downloads/community/md5s
verification:
  method: sha256
  sha256: <from pin_raw.py>
scan_exceptions: []      # filled only if vetting finds a false positive
```

- **`latest_url_reason`** (new, raw only). The checker accepts an unversioned `url` only with it, the way `major_only_reason` works for RPM repos. The pin is what keeps it safe: the bytes can't change without a reviewed MR.
- **`md5_list_url`** (new, optional, raw only). Only `pin_raw.py` reads it. The acquire job doesn't, because MD5 adds nothing that the SHA-256 pin doesn't already cover. *(Claude's call: one less code path in the DMZ.)*
- **`support_end`:** Talos publishes no end date. The builder sets a check date and says so in `notes`.

### 2. The helper: `catalog/tools/pin_raw.py`

`pin_raw.py <entry-id>` does the bump for any raw entry with a `url`:

1. It downloads the file over https, following https-only redirects, with a size cap.
2. It works out the SHA-256 and the size.
3. With `md5_list_url`, it checks the file's line in that list. A mismatch or a missing line stops it, and nothing is written.
4. It rewrites exactly two lines of the entry, `sha256:` and `size_bytes:`, and keeps the rest of the file byte for byte.
5. It prints the old and new values. That is the text to paste into the MR.

Rules:
- **No new dependency,** so it runs in the existing `catalog/tools` container on the PXE VM. It uses the standard library plus PyYAML, which that image already has, to read the entry. *(Claude's call: no new dependency to vet. Changed in the plan from "standard library only", since parsing YAML by hand is where bugs hide.)*
- **It never pushes or opens an MR.** A person reads the diff and pushes it. Making the change is automatic, and approving it stays with a person.
- **Unit tests** use a fake fetch: a good bump, an MD5 mismatch, a missing MD5 line, an entry with no `url`, and a file that isn't changed when a step fails.
- **Other raw entries:** it works for any raw `url` entry. For a versioned URL, the person edits the URL first, then runs it. *(Claude's call: one helper, not one per product.)*

### 3. Scan exceptions

**In the catalog (schema and checker).** An optional `scan_exceptions` list on any entry. Each item has:
- `signature`: an exact ClamAV signature name, such as `Html.Trojan.Blackhole-65`. It allows no wildcards. Its pattern is `^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$`.
- `reason`: why a person judged it a false positive, in at least 20 characters. The MR holds the evidence.

The checker refuses:
- `Heuristics.Limits.*` and `Heuristics.Encrypted.*`. Those are "couldn't scan", not detections, and S2 already makes them `not-checkable`.
- `Eicar-Test-Signature`, so the malware test can never be waived away.
- Duplicate names, and more than 10 items in one entry. *(Claude's call: a list that long means the product needs a person's look, not more exceptions.)*

**In vetting (`scan.py`).** For each item, the check looks up its entry's exceptions in the reviewed catalog at the run's commit. "Its entry" is the one the item's passed `catalog-match` check proved (S3), by the bytes. It is never the DMZ's product label, which the enclave doesn't trust. An item with no passed match gets no exceptions.

1. **No hits:** as today.
2. **Any hit whose name isn't listed:** `MALWARE_FOUND`, as today. It names the first unlisted signature.
3. **Every hit listed:** each file with a hit is scanned again, alone, with `--allmatch`. (`parse_clamscan` keeps one line per path today; it must keep every `FOUND` line for this scan.) The item passes only if every match in that second scan is listed. Any other match is `MALWARE_FOUND`. The crash, limit and unreadable rules then apply as today.
4. **A passed check with a waiver** keeps `code: null`. Its detail says "nothing found except waived: `<names>`". It gains a `waived` list of `{signature, file, reason}`.
5. **The verdict file and S4's record carry `waived`.** S4's record schema gains it as an optional field on a check. *(Claude's call: a list that S7's policy and an auditor can query, not only text.)*

**Names inside archives.** `stage.py` unpacks raw tar files (`.tar`, `.tar.gz`, `.tgz`) member by member, with S2's limits on members, size and depth. Each member is scanned, and so is the whole file, as today. A hit names the member, such as `snort3-community-rules/snort3-community.rules`. An exception matches on the signature name, whichever file it's in. A member that can't be unpacked is `SCAN_UNREADABLE`, as for RPM payloads. This changes how syft's, grype's and oc-mirror's archives are scanned too. Their re-vet verdicts are compared with today's in the live run.

Unused exceptions aren't flagged. *(Claude's call: a later story can add that.)*

### 4. The work instruction: `catalog/ADDING.md`

**Reader:** someone who needs a product on the high side and has never used the chain. They can use git and a browser. They don't know the lab.

**Shape:** one page, numbered steps. Each step says where it runs, the exact command, and what "done" looks like. The Snort example runs through every step. Target length: about 150 to 250 lines.

**Sections:**

1. **The flow on one screen:** the diagram above.
2. **Before you start (once):** open a shell on the PXE VM, and clone the DMZ catalog there. Set up the browser for both GitLabs, by the lab's existing access notes.
3. **Add a product (steps 1 to 7):**
   1. *Decide it belongs:* five short answers (need, licence, owner, how the vendor proves the file, size), pasted into the MR. The Snort answers are given as the example. A raw file skips `CHANGING.md`'s sizing run: `pin_raw.py` measures the real file. `SIZING.md` says so in one line. *(Claude's call: the sizing run exists for RPM dependency closures.)*
   2. *Write the entry:* copy the template, fill in the fields.
   3. *Pin it:* `pin_raw.py snort3-community-rules`.
   4. *Push and merge in the DMZ:* one push opens the MR. The pipeline runs the checker, and you merge when it's green. The merge starts the acquire run.
   5. *Review and merge the import* in the vetting enclave, about an hour later. The page lists what to look at in its diff.
   6. *Read the verdict.* It says where the file is and what `passed` means.
   7. *If it's `MALWARE_FOUND`:* how to look at the hit, how to decide whether it's a false positive, how to add the exception, and how to re-vet with `VET_AGAIN`. If you're unsure, it isn't a false positive: stop and ask.
4. **Update a product:** `pin_raw.py`, push, merge, and merge the import. Four steps.
5. **Use it on a system:** the system owner's manifest step, in general terms, linking `CHANGING.md` steps 9 and 10.
6. **Why this is safe:** one table, a row per step, with the control and what it stops. For example:
   - A reviewed MR in each enclave, so in production no one person changes the catalog alone. (The lab uses one account; the page says so.)
   - A SHA-256 pin, so the bytes can't change after review.
   - A fresh acquire container per job.
   - The write-only intake, so the DMZ can't read or change what it already sent.
   - Quarantine.
   - The re-check in the enclave against the reviewed catalog, so the DMZ's word counts for nothing.
   - The chain's own ClamAV database.
   - Exceptions that are named, reasoned, reviewed, scoped to one product and re-checked with `--allmatch`.
   - A record of every check.
7. **If something goes wrong:** five or six likely failures and what to do. For example, Talos updated before your merge, so the acquire run fails `DIGEST_MISMATCH`: run `pin_raw.py` again.

The rest of `catalog/README.md` and `CHANGING.md` link to it. Every lab name (host, IP, project) appears once, in a "the lab" box. That way a production reader can swap their own names in.

**Proven by use:** the live run follows the page exactly as written. Any step that didn't work as written is fixed in the page before the PR.

### 5. Build order

1. Schema, checker and `pin_raw.py`, with tests (repo).
2. `stage.py`'s raw tar members, then `scan.py`'s exceptions and `--allmatch` re-scan, with the `waived` field in the verdict and S4's record (repo, vetting seed).
3. `ADDING.md`, first draft.
4. Deploy: the schema change goes as its own DMZ catalog MR first, then crosses as an import MR (handoff rule). Then the vetting seed MR. Joe merges both, or OKs Claude merging them.
5. Live run, following `ADDING.md` exactly: add Snort.
6. The waiver proof (next section).
7. Fix the page from what the run taught. Then screenshots, as-built pages and the PR.

## Live proof

**The Snort run (required).** Follow `ADDING.md` with Snort, from the PXE VM shell and the browser. It should pass with no exceptions. Record the human steps and the minutes each one took. That is the measure of "easy".

**The waiver path.** Today's rules scan clean, so the Snort run alone may never use an exception. Joe chose W1 (2026-11-27).

- **W1. A lab check with the test file (chosen).** A new `vetting_checks.yml --tags waiver` builds lab-only test drops at run time, under the real `snort3-community-rules` ID. Its proof needs a test signature that isn't EICAR, since EICAR can't be waived. So the check uses a test database: one extra `.ndb` signature, `S9-Test-Signature`, that matches a harmless marker string. It is loaded only in a lab-only vetting run that names it. The check proves four things:
  - With no exception, the marker is `MALWARE_FOUND`.
  - With an exception, it passes, and `waived` is recorded.
  - With the marker and EICAR in the same file, it is still `MALWARE_FOUND` on EICAR. This proves `--allmatch`.
  - The same marker under `grype-db`, which has no exception, is `MALWARE_FOUND`. This proves the scope.

  The test database and the test exception must never reach the real catalog or the scheduled job. So the check calls the scan code directly in the `vet-tools` container. It uses its own database folder (a copy of the chain's database plus the `.ndb` file) and its own copy of the entry. The job gains no new option, so the scheduled run can't load a test database. It proves the code with the real `clamscan`, but not the live import.

  How it runs (settled in the plan): a second play in `vetting_checks.yml`, run by hand on vet-git01. It makes two runs of the `vet-tools` container. The first, on the network, fetches the chain's real database for a passed feed drop. The second, with no network, adds the test `.ndb` and runs the real `Scanning` code. Only its database folder is swapped, through a small `db_for` override.

Not chosen:
- **W2. A real exception through the real flow.** Add `Eicar-Test-Signature` as a Snort exception by MR, vet a test drop, then remove it by a second MR. It needs four MRs, and the checker would have to allow EICAR for a while.
- **W3. Unit tests only,** plus the clean Snort run. It's cheapest, but the waiver never runs in the lab.

## Acceptance criteria (story text for the feature note)

1. **`catalog/ADDING.md`** walks a new person through adding a product, with Snort 3 community rules as the example. Each step says where it runs, the exact command, and what "done" looks like. Updating a product is five steps.
2. **It says how the design keeps each step secure,** in a table a non-specialist can read.
3. **`pin_raw.py`** does a raw entry's bump: SHA-256 and size, with the vendor's MD5 list checked where one exists. It never pushes.
4. **The catalog accepts an unversioned raw URL only with a reason,** and `scan_exceptions` with an exact name and a reason. It refuses limit and encrypted heuristics, EICAR, duplicates and more than 10 items.
5. **Vetting honours exceptions per entry.** A listed hit passes only if a second scan with `--allmatch` finds nothing unlisted. The verdict and the vetting record name every waived signature, its file (inside an archive, the member) and its reason. Any other hit still rejects.
6. **Proven live:** Snort is added by following `ADDING.md` exactly, and its drop passes vetting. The waiver path is proven by the W1 lab check (`vetting_checks.yml --tags waiver`): reject, waive, the `--allmatch` re-scan beside EICAR, and the scope to one entry. The human steps and their minutes are recorded.
7. **Docs:** `CHANGING.md` and `catalog/README.md` link the new page. The as-built pages for the control plane and vetting say what changed, and `cross-enclave-architecture.md` names the exception rule.
8. **Screenshots:** one to three in [[architecture-software-supply-chain/screenshots/Screenshots|Screenshots]] under P1-F1-S9, with no secrets visible. Suggested: the DMZ MR with `pin_raw.py`'s output, the import MR's diff, and the passing verdict.
9. **Design and plan in Obsidian:** copied to [[architecture-software-supply-chain/plan/implementation-plans/Implementation plans|Implementation plans]], and again when the PR merges.

## Risks

- **Talos updates between `pin_raw.py` and the acquire run.** The fetch fails `DIGEST_MISMATCH`, and so does that run's raw drop, which holds back other raw files in it. The window is a few hours, twice a week. The fix is to run `pin_raw.py` again. The page says so.
- **The URL redirects to Amazon S3.** If Talos moves the host or drops https, the fetch fails safe.
- **A waived signature name that a real threat also matches.** It is limited to one product, needs a reason and a review, and is re-checked with `--allmatch`. It is still a real gap, and the page says so.
- **The page drifts from the pipeline.** The live run tests it once. Later stories (S6, S7, P1-F1-S8) change steps 5 and 7, and each must update `ADDING.md`. The plan adds that line to those stories.

## Settled after the builder check

- **The browser still needs the lab's one-time tunnel setup.** Only the shell work avoids it. (Call 5.)
- **Approvals:** named as a lab gap, with no new GitLab rules. (Call 7.)
- **Inner file names:** raw tar files are unpacked member by member. (Call 6.)
- **Sizing:** a raw file skips the sizing run; `SIZING.md` says so. (Section 4, step 1.)
- **`--allmatch` output:** `parse_clamscan` must keep every `FOUND` line. (Section 3.)

## Left to the builder

- The exact text and length of `ADDING.md`, within the shape above.
- How `scan.py` gets the entry's exceptions from the catalog it already reads.
- The `support_end` date for Snort.
- How the W1 check runs the vetting code by hand: settled in the plan (see "Live proof").
- Test layout and names.
