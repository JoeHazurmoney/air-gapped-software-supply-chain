# Import a bundle at a target

**Scope:** Carries to production

**In the lab:** The steps use the lab's import station tgta-import01, target A's own Nexus, and the transfer disk `m2`. In the lab it is a virtual disk with the label `SC-M2`. Production uses real removable media and a custody record. That part is not proven. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for the operator on the [import station](../06-reference/glossary.md#import-station). The command `import-bundle` reads one sealed [bundle](../06-reference/glossary.md#bundle) from the media and loads it into the target's own store. It is all or nothing. A bad transfer changes nothing.

The design is on [page 06](../03-as-built/06-target-a-store.md) and in the [import station's README](../../lab/import-station/README.md).

```mermaid
flowchart TB
  M[("media m2<br/>mounted read-only")] --> W["import-bundle<br/>host wrapper, root"]
  W --> V["1. Verify<br/>hashes, names, room<br/>writes nothing"]
  V -->|"a check fails"| RF["Refused<br/>nothing changed"]
  V -->|"same name and hash"| AI["already-imported"]
  V --> L["2. Load<br/>journal first, then each write"]
  L --> N[("target Nexus<br/>raw-hosted, docker-hosted")]
  L --> CL["3. Closure<br/>dnf solves against each<br/>boot image in the bundle"]
  CL -->|"NOT_CLOSED"| RB["Rollback<br/>by the journal"]
  CL --> C["4. Commit<br/>tags, alias, marker"]
  C -->|"a fault"| RB
  C --> IM["imported<br/>caddy serves the new alias"]
  W --> J["journal, tag sc-import"]
```

## When to use it

Use it when the media with a sealed bundle has arrived at the target. The bundle comes from the [previous runbook](build-a-bundle-and-write-it-to-media.md). One trip carries one bundle.

After a good import, pilot hosts read the new content from the store. They pull it. Nothing is pushed to them.

## Before you start

- You need `sudo` on tgta-import01.
- The store must be up. Nexus and `caddy-nexus` must run on tgta-import01. If they do not, the import is refused with `STORE_DOWN`.
- The media must be on the station. In the lab, [step 6 of the previous runbook](build-a-bundle-and-write-it-to-media.md#step-6-send-the-media) moves it there. The station sees the disk, with the label `SC-M2`, and does not mount it. The import mounts it read-only, by label.
- Only one import can run at a time. A second one stops with `another import is running`.
- The media must hold one bundle folder and no `.partial` folder. Check that the custody log is intact. From the Windows host, run `Move-TransferMedia.ps1 -Media m2 -Verify` with the same `-PxeLabDir` as before. It should say "Custody log OK".
- Check the free space. The store's blob store needs the bundle plus 10%. The scratch folder needs room for the largest image archive plus 10%.
- Decide how to run the command. An ssh drop or Ctrl-C ends the run with no rollback (issue [#169](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/169)). The README advises `ssh -t` with `systemd-run`, or `tmux`.
- The move of the media has its own timing rules in the lab. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).

> **Not yet proven.** In production, the media is a real drive, and the site's own process keeps its custody record. The sources give no steps for plugging in a drive, mounting it read-only, or checking a paper custody record. The import station's code and checks were proven only on the lab's virtual disk. The signature check on the bundle is Phase 2 and is not built. Today the import checks hashes and dependencies, not who built the bundle.

## What the import goes through

An import moves through the states below. Each box is one state. Each arrow is what sends the import to the next one. Every state ends in one of five ways: refused, already imported, imported, failed, or stopped before it began.

The picture comes from the code, and it shows what each failure leaves behind. The wrapper is the Bash script that mounts the media and starts the containers. After the import container ends, the wrapper restarts caddy and checks the alias. That is the `AliasCheck` state.

```mermaid
stateDiagram-v2
  [*] --> Stopped: wrapper pre-check fails
  [*] --> Verify
  Verify --> Refused: a check fails
  Verify --> AlreadyImported: same name and hash
  Verify --> Load
  Load --> Rollback: LOAD_FAILED or READBACK_MISMATCH
  Load --> Closure
  Closure --> Rollback: NOT_CLOSED
  Closure --> Commit
  Commit --> Rollback: COMMIT_FAILED
  Commit --> AliasCheck: record says imported
  AliasCheck --> Imported: caddy serves the new alias
  AliasCheck --> AliasRestored: caddy fails, old alias put back
  AliasCheck --> AliasNotRestored: old alias not put back
  Rollback --> Failed: store is as before
  Rollback --> RollbackIncomplete: leftovers in the store
  Stopped --> [*]
  Refused --> [*]
  AlreadyImported --> [*]
  Imported --> [*]
  Failed --> [*]
  RollbackIncomplete --> [*]
  AliasRestored --> [*]
  AliasNotRestored --> [*]
```

| State | What the import is doing | What you see | What to do |
|---|---|---|---|
| `Stopped` | The wrapper stops before any container runs. Nothing is imported. | One of five messages with no code. See [messages with no code](#messages-with-no-code). Exit 2 for a usage fault, exit 1 for the rest. | Fix the cause the message names, then run it again. |
| `Verify` | Reads the media, checks every file and manifest, and checks the room in the store. Writes nothing. | The line `VERIFY <bundle>`. | Wait. It took 13 seconds in the lab. |
| `Refused` | A check failed in verify, or the store was not ready. The store is untouched. | The record has `"result": "refused"` and a `"code"`. Exit 1. | Look up the code in [If something goes wrong](#if-something-goes-wrong). |
| `AlreadyImported` | The same bundle name and hash was imported before. Verify stops here, so it does not check the store's room. | The line `ALREADY-IMPORTED <bundle>`, then `"result": "already-imported"`. Exit 0. | Nothing. Nothing changed. |
| `Load` | Writes a journal, then uploads each file and image, then reads every hash back from Nexus. | The line `LOAD <bundle>`. | Wait. It took 10 minutes 26 seconds in the lab. Do not stop it. See [an interrupted run](#an-interrupted-run). |
| `Closure` | The wrapper runs a second container. It proves every package installs from the bundle alone. | The line `CLOSURE <bundle>`. It waits up to 30 minutes for an answer. | Wait. It took 18 seconds in the lab. A fault here is `NOT_CLOSED`. |
| `Commit` | Moves the image tags, writes the alias file, and writes the `imported` marker last. | The line `COMMIT <bundle>`. | Wait. It took 11 seconds in the lab. |
| `AliasCheck` | The wrapper restarts caddy and fetches each repo's `repomd.xml` through the alias. Each must match the bundle. | `"result": "imported"` first, then one more line. | Read the next line. Good is `import-bundle: caddy serves the new alias.` |
| `Imported` | Done. Pilots read the new content. | `import-bundle: caddy serves the new alias.` Exit 0. | Go to [check it worked](#check-it-worked). |
| `Rollback` | Undoes what the journal lists, then compares the store with a snapshot taken before the load. | The line `ROLLBACK <bundle>`. | Wait for the record. |
| `Failed` | The rollback worked. The store and the alias are as they were. | `"result": "failed"` and a `"code"`: `LOAD_FAILED`, `READBACK_MISMATCH`, `NOT_CLOSED` or `COMMIT_FAILED`. Exit 1. | Fix the cause and run it again. Space from deleted files returns when Nexus compacts. |
| `RollbackIncomplete` | The rollback could not put everything back. The store may hold leftovers. | The line `ROLLBACK_INCOMPLETE ... Check the journal`, and `"code": "ROLLBACK_INCOMPLETE"`. `cause` names the first code. Exit 1. | Do not re-import yet. Read the journal file the output names. See [an interrupted run](#an-interrupted-run) for the clean-up steps. |
| `AliasRestored` | The new alias did not serve. The wrapper put the old alias back. Nothing else is undone. | The record said `imported`, but the wrapper prints `COMMIT_FAILED. The old alias is back.` Exit 1. | The tags, raw files and marker stay, and a re-run says `already-imported`. See [a failed commit](#a-failed-commit). |
| `AliasNotRestored` | The wrapper could not put the old alias back. Caddy may be down. | `COMMIT_FAILED. ALIAS NOT RESTORED: <why>.` Exit 1. | Fix the alias file by hand. See [a failed commit](#a-failed-commit). |

> **Not yet proven.** The lab ran the paths to `Imported`, `AlreadyImported`, and a `Failed` rollback from `NOT_CLOSED`. No live run reached `AliasRestored`, `AliasNotRestored` or `RollbackIncomplete`. Those rows come from the code and its unit tests.

## Step 1: run the import

You type no bundle name. The command finds the only bundle on the media.

```bash
ssh tgta-import01 sudo /var/usrlocal/sbin/import-bundle
```

Use the full path. The bootc image's `/usr` is read-only, so the command lives in `/var/usrlocal/sbin`. Sudo leaves that folder out of its path, so the short name does not work.

To keep a dropped session from killing the run, use the form the README advises. The `-t` gives it a terminal.

```bash
ssh -t tgta-import01 sudo systemd-run --wait --pty /var/usrlocal/sbin/import-bundle
```

The lab's live run used the plain command above. The `systemd-run` form is the README's advice and was not run as typed.

> **Not yet proven.** The README gives the `systemd-run` command and says to use `ssh -t`. It does not show the two joined as above, and no lab run used it.

The command goes through the states in [the picture above](#what-the-import-goes-through). Verify checks every file against `BUNDLE-MANIFEST` and writes nothing. Load writes a journal, then uploads each file and image. Closure proves that every package installs from the bundle alone, against each boot image in the bundle. Commit moves the tags, writes the alias and the marker. Then the wrapper restarts caddy and checks the alias.

In the lab, a 7.6 GB bundle took about 11 minutes. Verify took 13 seconds. Load took 10 minutes 26 seconds. Closure took 18 seconds. Commit took 11 seconds.

## Step 2: read the result

The last container line is one JSON record. Read the exit status and the output.

- `"result": "imported"` means verify, load, closure and commit finished. The wrapper still has to check the alias. Look for a `COMMIT_FAILED` line after it. If you see one, go to [a failed commit](#a-failed-commit).
- `"result": "already-imported"` means the same bundle name and hash was imported before. Nothing changed.
- `"result": "refused"` or `"result": "failed"` comes with a `"code"`.

A good new alias adds one more line, `import-bundle: caddy serves the new alias.`

The same record goes to the journal. Read it later:

```bash
journalctl -t sc-import -n 3 -o cat
```

The command exits 0 for `imported` and `already-imported`. It exits 1 for any other failure. It exits 2 if you did not run it as root or used it wrongly.

Two harmless lines may appear. `restorecon` may print `alias.caddy not reset as customized by admin`. A single `curl` readiness check right after the restart may print a connection error, and the next try passes.

## Check it worked

- The record says `imported`, closure passed, and the alias changed. In the lab: 279 files, 4 repos, 115 RPMs, 3 images, 1 raw file and 1 OpenShift archive.
- Run the command again. The result should be `already-imported`, and nothing changes.
- The target's pilots read the new content with no login. In the lab, `curl` and `skopeo inspect --no-creds` from tgta-pilot02 returned the new repository metadata and the new image tags. Each repository's `repomd.xml` through the `current` alias matched the bundle's own copy.

From here the content is in the target's store. Pick the runbook for your host.

- A package-mode host: [patch a dnf host](patch-a-dnf-host.md).
- A container host: [pull an approved image](pull-an-approved-image.md).
- An image-mode host: [upgrade an image-mode host](upgrade-an-image-mode-host.md).
- OpenShift content: [load OpenShift content](load-openshift-content.md). It runs after `import-bundle` says `imported`.

## If something goes wrong

The full list is on the [codes page](../06-reference/codes.md). A refusal changes nothing. Most failures roll back. Two do not leave a clean store: `ROLLBACK_INCOMPLETE` and a `COMMIT_FAILED` from the wrapper. These are the codes met most.

| Code | Result | What to do |
|---|---|---|
| `NO_BUNDLE` | refused | Check that this is the right media. It also appears for a `.partial` folder, which is an unfinished write. Ask the vetting side to finish it. |
| `MANY_BUNDLES` | refused | Two or more bundles are on the media. Ask for media with one. |
| `HASH_MISMATCH` | refused | A file differs from `BUNDLE-MANIFEST`. The media was damaged or changed. Do not import it. Ask for a new copy. |
| `EXTRA_FILE`, `NOT_A_FILE` | refused | Something was added after sealing, or an entry is not a plain file. Do not import it. |
| `BAD_MANIFEST`, `LOCK_FILE_MISSING`, `IMAGE_MISSING` | refused | The bundle is wrong or incomplete. Read `message`, then ask for a rebuild. |
| `NAME_REUSED` | refused | This bundle name was imported before from other content. Ask which one is right. |
| `STORE_DOWN` | refused | Check `nexus` and `caddy-nexus` on tgta-import01, then run it again. |
| `NO_SPACE` | refused | Free disk. The message gives both figures. |
| `LOAD_FAILED`, `READBACK_MISMATCH` | failed | The run rolled back. Fix the cause and run again. |
| `NOT_CLOSED` | failed | The run rolled back. The cause is one of two kinds. See "Why `NOT_CLOSED` happens" below. |
| `COMMIT_FAILED` | failed | Not always a clean rollback. See "A failed commit" below. |
| `ROLLBACK_INCOMPLETE` | failed | The rollback could not put everything back. The store may hold leftovers. Read the journal file the output names. Clean up by hand, as in "An interrupted run" below. |

> **Not yet proven.** The README's advice for `ROLLBACK_INCOMPLETE` is to clean up by hand from the journal. No lab failure of this kind has been cleaned up that way. The one live report of the code was a false alarm from an index race ([#180](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/180)). The store was unchanged.

### Messages with no code

The wrapper prints a few messages that carry no code.

- Five stop it before the container runs, and nothing is imported: the usage line, `import-bundle: run it as root.`, `import-bundle: <dir> is not a folder.`, `import-bundle: another import is running.` and `import-bundle: ... is not mounted read-only`. Fix the cause and run it again.
- After the container ends, the alias check can print `<catalog> is not served at the stable path with the bundle's repomd.xml`. It is followed by a `COMMIT_FAILED` line. See [a failed commit](#a-failed-commit).
- `import-bundle: could not stop <unit>` means the media stayed mounted.
- If the container gave no result, the journal line says `the import container gave no result (exit <n>)`. Read the journal, and treat the run like an interrupted one.

> **Not yet proven.** These messages come from the wrapper's code and its stub tests. The repo records no live run that met them. The advice to treat a missing result like an interrupted run is a reading, not a source rule.

### Why `NOT_CLOSED` happens

The code means the closure check failed. The run then rolled back. There are two causes. The message ends with dnf's own text, which names the missing capability.

- **The bundle is wrong.** A package in the bundle cannot install from the bundle alone. The fix is on the vetting side. The lab's first live run failed this way, because its test bundle had no bootc baseline.
- **The station is the limit.** A bootc layer packed with zstd gives `NOT_CLOSED` here, though the build passed. The closure container has no `zstd` program, and the release build does. Also, the closure container has a 700 MiB memory cap. Its live peak was 734,003,200 bytes, and a larger bundle might be killed and fail the same way. Neither station case has been seen live.

The sources give no sure way to tell the two apart. The README says the closure check can also give no answer in 30 minutes. Read dnf's text in `message`. This is a reading, not a source rule. A missing package capability points to the bundle. A zstd boot image layer, or bigger image archives than the lab's, points to the station. Ask the vetting side whether its build passed.

### A failed commit

There are two kinds.

- **Inside the container.** A tag or the alias write failed. The container rolls back fully, and the store and alias go back as they were. If that rollback fails, the code is `ROLLBACK_INCOMPLETE` instead.
- **In the wrapper.** The new alias was written, but caddy would not start or did not serve the bundle's `repomd.xml`. This is not a clean rollback. The wrapper puts the old alias back and restarts caddy. That is all it undoes. The tags, the raw files and the `imported` marker stay, so a second run says `already-imported`. A hand clean-up is needed before a re-import.

The old alias text is kept at `/var/lib/sc-import/alias.caddy.prev` on the station. The container sees the same file as `/state/alias.caddy.prev`.

If the journal says `COMMIT_FAILED ALIAS NOT RESTORED`, fix `/etc/caddy-nexus/alias.caddy` by hand. Copy the saved alias file over it with `cat`, never `mv`. A new file would leave caddy reading the old one.

> **Not yet proven.** The hand clean-up after a wrapper-side commit failure is not proven. A full rollback there is issue [#163](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/163). The lab's one live failure was a `NOT_CLOSED` on the first run, and its rollback left the store empty.

### An interrupted run

An ssh drop, a `SIGTERM` or Ctrl-C ends the run with no rollback. What the load wrote stays. The next run of the same bundle fails at load with `LOAD_FAILED`, because the store takes each file once.

Do not guess. The run's journal, in `/var/lib/sc-import/runs/`, says what it wrote. The steps to read it and delete each item by its id are in the [import station's README](../../lab/import-station/README.md#when-a-run-is-interrupted). If the journal shows a tag or alias line, the commit had begun. Stop and ask for help.

> **Not yet proven.** The sources do not show the hand clean-up of an interrupted run done on a live store.
