# Walk the Gate 1 chain by hand

**Scope:** Carries to production

**In the lab:** The commands use the lab's hosts, tgta-pilot01, tgta-pilot02, tgta-import01, vet-git01 and vet-store01. See [lab hosts](../06-reference/lab-hosts.md) for what each one does.

This runbook is for an auditor or an operator. It lets you follow one installed file, and one booted image, back to the vendor. You check each link yourself, without the playbook.

The playbook `lab/playbooks/gate1_trace.yml` makes the same checks and prints one `PASS` or `FAIL` line per link. The design is on [page 09](../03-as-built/09-pilots-and-gate-1.md).

## When to use it

Walk the chain to show, by hand, where one installed file or booted image came from. Do it after a pilot installs or boots something from a bundle. Use the playbook instead when you only need the `PASS` or `FAIL` lines.

## What a link is

A link compares a hash, a digest or a commit with the next link's value. A name match alone never counts.

- **L1 to L8** follow one RPM file on tgta-pilot01, the dnf pilot. They end at the vendor's GPG key. In the lab, the file is `/usr/sbin/nginx`.
- **B1 to B8** follow the image tgta-pilot02, the bootc pilot, booted. They end at the vendor's cosign key.

You only read, and write nothing into any store, repo or host. The one exception is a temp folder on a pilot, which you remove.

**Two hashes share one field name.** The field `manifest_sha256` holds two different hashes. This page never uses the bare name and always says which hash it means.

| Name | What it hashes | Where the records call it `manifest_sha256` |
|---|---|---|
| `bundle_manifest_sha256` | The bundle's `BUNDLE-MANIFEST` file | The builds record, the import marker and the import journal |
| `system_manifest_sha256` | `target-a.yaml`, the system manifest | The top of the lock, and `source` in `bundle-manifest.json` |

**Names used below.**
- F is the sha256 of the RPM file. D is the digest of the image's platform manifest.
- B is the bundle that brought F into target A. BI is the bundle that brought D in.
- C is B's lock commit. CI is BI's lock commit.
- "In the lab today" marks a value from 2026-11-30. Your values will differ, and the lab's will move on.

## Before you start

- **Keep out of the quiet window.** Don't read between 01:40 and 02:35 UTC. See [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).
- **Check that target A's import station is idle.** A walk during an import compares moving data. Run these on tgta-import01.

```bash
sudo podman ps --format '{{.Names}}'
sudo lslocks --noheadings --output PATH
```

The first command should list only `nexus` and `caddy-nexus`. The second must not list `/var/lib/sc-import/.import.lock`. If either shows an import, wait and check again. Never use `flock` for this check. It takes the lock, and it could block an import.

- **Pick where each command runs.** Pilot commands run on the pilot, as the admin, with `sudo`. Import commands run on tgta-import01. All other commands run on a workstation that can reach the target store, vet-git01 and vet-store01. In the lab, that is the PXE VM.
- **Tools.** The workstation needs `curl`, `jq`, `awk` and `sha256sum`. Where a pilot command uses `jq`, copy its input to the workstation and run it there if the pilot has none.

**Set up the workstation once.** The three blanks are the lab CA certificate, the GitLab API token file and a scratch folder. Take the token file from your secrets folder. Never type a token into a command or a URL.

GitLab tokens start with `glpat-`. The lab's token file leaves that prefix off, so the `TOKEN=glpat-$TOKEN` line adds it back. Skip that line if your file holds the whole token. Without the prefix, GitLab answers 401.

```bash
LAB_CA=<path to the lab CA certificate>
TOKEN=$(cat <GitLab API token file from your secrets folder>)
TOKEN=glpat-$TOKEN
W=$(mktemp -d)
M=projects/supply-chain%2Fmanifests
gl()  { curl -fsS --cacert "$LAB_CA" -H "PRIVATE-TOKEN: $TOKEN" "https://10.77.0.130/api/v4/$1"; }
vr()  { curl -fsS --cacert "$LAB_CA" -u admin "https://10.77.0.131/repository/$1"; }
tgt() { curl -fsS --cacert "$LAB_CA" "https://10.77.0.140/repository/raw-hosted/$1"; }
```

- `gl` reads vet-git01, the vetting GitLab. It sends the token in a header.
- `vr` reads vet-store01, the vetting Nexus. It logs in as `admin`, and curl asks for the password each time. Take the password from your secrets folder.
- `tgt` reads target A's store. It needs no login.
- Delete `$W` when you finish.

**To skip the password prompt.** A script can't answer it. Use this `vr` instead. It hands curl the password through a pipe, so the password never lands in a file or a command line.

```bash
NEXUS_PW=$(cat <Nexus admin password file from your secrets folder>)
vr()  { curl -fsS --cacert "$LAB_CA" --netrc-file <(printf 'machine 10.77.0.131 login admin password %s\n' "$NEXUS_PW") "https://10.77.0.131/repository/$1"; }
```

**List the imported bundles.** Several links need this list. Run it on tgta-import01.

```bash
sudo journalctl -t sc-import -o cat --no-pager | grep '"result": "imported"' \
  | grep -o '"bundle": "[^"]*"\|"manifest_sha256": "[^"]*"\|"alias_changed": [a-z]*\|"started": "[^"]*"\|"finished": "[^"]*"'
```

Each import prints five lines: `bundle`, `manifest_sha256`, `alias_changed`, `started` and `finished`. Here `manifest_sha256` is the bundle_manifest_sha256. Keep the list. In the lab today it holds `target-a-2026.11-3`, imported 06:02:33 to 06:13:41 UTC, and `target-a-2026.11-4`, finished 13:44:01 UTC.

**If a link fails.** Stop there, because the walk fixes nothing. Each section names the story that owns the failed record. Report it to that story.

## L1 Host: one package owns the file

Run these on tgta-pilot01. The checks: one package owns the file, the file's hash is the hash rpm recorded, and the package verifies clean.

```bash
TRACE=/usr/sbin/nginx
sudo sha256sum -- "$TRACE"
sudo rpm -qf --qf '%{NAME}|%{EPOCH}|%{VERSION}|%{RELEASE}|%{ARCH}\n' "$TRACE"
```

Set `NVRA=<name>-<version>-<release>.<arch>` from the second command. Then run:

```bash
sudo rpm -V "$NVRA"; echo "rpm -V exit code: $?"
sudo rpm -q --qf '[%{FILENAMES} %{FILEDIGESTS}\n]' "$NVRA" | grep "^$TRACE "
sudo rpm -q --qf '%{SHA256HEADER}|%{PAYLOADDIGEST}|%{INSTALLTIME}|%{SIGPGP:pgpsig}\n' "$NVRA"
date -u -d @<INSTALLTIME from the last command> +%Y-%m-%dT%H:%M:%SZ
```

**Compare.**
- `rpm -qf` prints one line. Two or more lines mean more than one package owns the file, so stop.
- The sha256 from `sha256sum` equals the digest on the `$TRACE` line from `rpm -q`.
- `rpm -V` prints nothing, and the exit code is 0.

**Keep.** The name, version, release, arch and epoch. The header digest, the payload digest, the `INSTALLTIME` and the key id at the end of `SIGPGP`. Also the time in UTC.

In the lab today the owner was `nginx-core`, not `nginx`. The file's sha256 began `e17ed72c`. The header digest began `fba46790`, and the key id was `dee5c11cc2a1e572`. The install was at 2026-11-30 07:30:38 UTC.

**If it fails.** The pilot's package state is wrong. The owner is P1-F8-S1, which patches the dnf pilot.

## L2 Store: a downloaded copy is the installed package

Run these on tgta-pilot01, in the same shell as L1, so `$TRACE` is still set. You find the file in the target store and check it is the same package. The file name only looks it up. The digests decide.

For each bundle in your imported list, ask for the file's entry. A file name carries no epoch. Set `RPM=<name>-<version>-<release>.<arch>.rpm`.

```bash
RPM=<name>-<version>-<release>.<arch>.rpm
b=<bundle>
curl -fsS "https://10.77.0.140/repository/raw-hosted/bundles/$b/bundle-manifest.json" | grep -F -A3 "Packages/$RPM"
```

The four lines are `bundle_path`, `record`, `sha256` and `size`. Then download that copy into a temp folder and read it.

```bash
T=$(mktemp -d)
BP=<bundle_path from above>
curl -fsS -o "$T/$b.rpm" "https://10.77.0.140/repository/raw-hosted/repos/$b/${BP#repos/}"
sha256sum "$T/$b.rpm"
rpm -qp --qf '%{SHA256HEADER}|%{PAYLOADDIGEST}\n' "$T/$b.rpm"
rpm -qp --qf '[%{FILENAMES} %{FILEDIGESTS}\n]' "$T/$b.rpm" | grep "^$TRACE "
rpm -Kv "$T/$b.rpm"
```

Repeat for each bundle. When you finish, run `rm -r "$T"`.

**Compare.**
- A copy counts only if its header digest, payload digest and file digest all equal L1's.
- For that copy, its sha256 is F. F equals the `sha256` that `bundle-manifest.json` gave.
- `rpm -Kv` shows OK on every line. Note the key id on the signature line.

**Keep.** F, the `bundle_path` and the key id.

In the lab today both bundles `-3` and `-4` held the same file. F began `54ace29d`.

**If it fails.** No copy in the store is the installed package, or the store's copy was changed. The owner is P1-F7-S2, the import service.

## L3 Import: the bundle that served the install

This link is matched by time, not by hash. Say so when you report it.

**Why.** dnf keeps no record of which bundle served an install. The pilot's repo file points at `repos/current/`, and the import moves `current`. Two bundles can hold F. No hash tells you which one was current at the install.

**The rule.** B is the bundle that `current` pointed at during the install. That is the last import with result `imported` and `alias_changed` true that finished before the package's `INSTALLTIME`. Use the list and the `INSTALLTIME` time from L1.

In the lab today, `-3` finished at 06:13:41 UTC, before the install at 07:30:38. Bundle `-4` also holds F, but it finished at 13:44:01, after the install. So B is `target-a-2026.11-3`.

**Check B's record.** Set `B=<bundle>`, `F=<F>` and `BP=<bundle_path>`. Then run on the workstation:

```bash
mkdir -p "$W/$B"
tgt bundles/$B/BUNDLE-MANIFEST > "$W/$B/BUNDLE-MANIFEST"
sha256sum "$W/$B/BUNDLE-MANIFEST"
grep "^$F  $BP$" "$W/$B/BUNDLE-MANIFEST"
```

Run on tgta-import01. Set `B` and `BP` on tgta-import01 too, with the same values. Set `STAMP` from the journal's `started` time, with the dashes, colons and the final Z removed. The runs log's name adds fractions of a second after `STAMP`, so the `grep` matches only the start.

```bash
B=<bundle>
BP=<bundle_path>
sudo grep manifest_sha256 /var/lib/sc-import/imported/$B.json
STAMP=$(echo <started time of the import> | tr -d ':Z-')
sudo ls /var/lib/sc-import/runs | grep "^$B-$STAMP"
sudo grep -F "repos/$B/${BP#repos/}" /var/lib/sc-import/runs/<runs log from the last command>
```

**Compare.**
- The sha256 of `BUNDLE-MANIFEST` equals the journal's `manifest_sha256` and the marker's. All three are the bundle_manifest_sha256.
- `BUNDLE-MANIFEST` has a line for `$BP` with sha256 F.
- The runs log has two lines for the store path. The first has `"state": "intent"` and sha256 F. The second has `"state": "done"`.

**Keep.** B, its `started` and `finished` times, and the bundle_manifest_sha256.

**If it fails.** The import's own records don't agree, or no import could have served the install. The owner is P1-F7-S2.

## L4 Lock: the sealed bundle holds F

Run these on the workstation. B must be sealed, and its lock, taken at its lock commit, must hold F and agree with the bundle.

```bash
gl "projects/supply-chain%2Frelease/repository/files/builds%2F$B.json/raw?ref=builds" | tee "$W/$B/builds.json" | jq '{state, bundle, lock_commit, manifest_sha256}'
tgt bundles/$B/bundle-manifest.json > "$W/$B/bundle-manifest.json"
tgt bundles/$B/resolved.yaml > "$W/$B/resolved.yaml"
jq '.source' "$W/$B/bundle-manifest.json"
```

Set `C=<lock_commit from the builds record>`. Then run:

```bash
LOCK=$M/repository/files/lockfiles%2Ftarget-a.resolved.yaml/raw
SYS=$M/repository/files/target-a.yaml/raw
gl "$LOCK?ref=$C" > "$W/lock-$C.yaml"
sha256sum "$W/$B/resolved.yaml" "$W/lock-$C.yaml" "$W/$B/bundle-manifest.json"
grep -e ' resolved.yaml$' -e ' bundle-manifest.json$' "$W/$B/BUNDLE-MANIFEST"
gl "$SYS?ref=$C" | sha256sum
grep '^manifest_sha256:' "$W/lock-$C.yaml"
```

Then find F in the lock. The `awk` script prints the entry's catalog, its key hash, its drop and its record path.

```bash
ENTRY='
/^  - catalog:/ {cat=$3; key=""; g=0}
/^    gpg_key:/ {g=1}
g && /^      sha256:/ {key=$2; g=0}
/^      - / {plat=""}
/^        platform:/ {plat=$2}
m && /^        (drop|record):/ {print $1, $2; if ($1=="record:") m=0}
$0 ~ ("^        (sha256|digest): (sha256:)?" k "$") {m=1; print "catalog:", cat; print "gpg_key sha256:", key; if (plat != "") print "platform:", plat}'
awk -v k="$F" "$ENTRY" "$W/lock-$C.yaml"
```

**Compare.**
- In the builds record, `state` is `sealed` and `bundle` is B. Its `manifest_sha256` is the bundle_manifest_sha256, and it equals L3's.
- Its `lock_commit` equals `source.lock_commit` in `bundle-manifest.json`.
- One hash is the same in four places: `resolved.yaml`, its `BUNDLE-MANIFEST` line, `source.lock_sha256` and the lock at C.
- The system_manifest_sha256 is the same in three places: the hash of `target-a.yaml` at C, the lock's top `manifest_sha256`, and `source.manifest_sha256`.
- The lock has an entry for F, with a drop and a record path.
- The `BUNDLE-MANIFEST` line for `bundle-manifest.json` equals that file's hash.

**Keep.** C, the product (`catalog:`), the lock's `gpg_key sha256`, the drop and the record path.

In the lab today C began `237a40e1`. It is the merge of an unrelated MR (!17), so L5 doesn't start from it.

**If it fails.** The bundle and the lock disagree. The owners are P1-F6-S2 (the bundle build and the builds record) and P1-F1-S8 (the lock).

## L5 Manifests: the merge requests that put F in

Run these on the workstation. Find the first commit whose lock held F, and the first whose `target-a.yaml` listed the product. Check that each came into `main` by a merged MR.

**Never use the MR of C.** C is the bundle's `lock_commit`, and it can be a merge of an unrelated MR. The API can't search by content. So you list C's history, read the lock at each commit, and take the first commit that holds F.

```bash
gl "$M/repository/commits?ref_name=$C&per_page=100" | jq -r '.[] | "\(.committed_date) \(.id)"' | sort > "$W/commits-$C.txt"
wc -l < "$W/commits-$C.txt"
COMMITS="$W/commits-$C.txt"
PRODUCT=$(awk -v k="$F" "$ENTRY" "$W/lock-$C.yaml" | awk '$1=="catalog:" {print $2; exit}')
echo "product line: $PRODUCT"
first_commit() {
  while read -r d c; do
    n=$(gl "$M/repository/files/$1/raw?ref=$c" 2>/dev/null | grep -c "$2")
    [ "$n" -gt 0 ] && { echo "$d $c"; return; }
  done < "$COMMITS"
}
first_commit lockfiles%2Ftarget-a.resolved.yaml "$F"
first_commit target-a.yaml "catalog: $PRODUCT\$"
```

The count must be under 100. A full page of 100 may hide older commits, so don't guess. A missing file at an old commit just means the file wasn't made yet. The `first_commit` function skips it.

Set `SHA=<commit from the first call>`. Then run this once for F's commit and once for the product's commit.

```bash
gl "$M/repository/commits/$SHA/merge_requests" | jq '[.[] | {iid, state, target_branch}]'
IID=<the merged MR into main>
gl "$M/merge_requests/$IID" | jq '{iid, web_url, state, target_branch, author: .author.username, merged_by: .merged_by.username, merged_at, merge_commit_sha, squash_commit_sha, pipeline: (.head_pipeline // .pipeline | {id, status, web_url})}'
gl "$M/merge_requests/$IID/approvals" | jq '.approved_by'
grep -c <merge_commit_sha or squash_commit_sha> "$COMMITS"
```

**Compare.**
- The MR is `merged`, and its `target_branch` is `main`.
- Its merge or squash commit is in the list for C. The last command prints 1.
- Write down the author, who merged it, when, and the pipeline.

**Note on approvals.** An empty `approved_by` list is a note and not a failure. Phase 1 didn't require approvals on manifests MRs. Phase 2 adds them.

In the lab today F first appeared in the lock at commit `3e7e6bc5`, in MR !15. It was merged by root on 2026-11-29. Pipeline 1093 passed, and no approvals are recorded. The product line `almalinux-10-appstream` first appeared at `da54f3bb`, in MR !1.

**If it fails.** A change reached `main` without a merged MR. The owner is P1-F1-S8 for the lock. For the system manifest it is P1-F1-S4.

## L6 Vetting: three copies of one record agree

Run these on the workstation. The vetting record says F was checked and passed. Three copies of it must agree: the bundle's, the approved-raw copy and the vetting branch's.

Set `DROP=<drop from L4>` and `RECORD=<record path from L4>`. The vetting branch path has a hash. Read it from the record path. Never work it out.

```bash
HASH=$(basename "$RECORD" .json); HASH=${HASH##*.}
tgt bundles/$B/vetting/$F.json > "$W/$B/bundle-$F.json"
vr "approved-raw/$RECORD" > "$W/approved-$F.json"
gl "projects/supply-chain%2Fbundles/repository/files/records%2Fsha256%2F${F:0:2}%2F$F%2F$DROP%2F$HASH.json/raw?ref=vetting" > "$W/branch-$F.json"
sha256sum "$W/$B/bundle-$F.json"
grep " vetting/$F.json$" "$W/$B/BUNDLE-MANIFEST"
cmp "$W/$B/bundle-$F.json" "$W/approved-$F.json" && echo "bundle copy equals approved copy"
diff <(jq -S 'del(.approval)' "$W/approved-$F.json") <(jq -S . "$W/branch-$F.json") && echo "approved copy without its approval equals branch copy"
for f in "$W/$B/bundle-$F.json" "$W/approved-$F.json" "$W/branch-$F.json"; do jq -c '{sha256: .subject.sha256, verdict, drop, product_id}' "$f"; done
```

Then read the decision.

```bash
jq '.decision | {result, reasons: [.reasons[] | {code, detail}]}' "$W/$B/bundle-$F.json"
jq '.approval | {approved_by: .approved_by.login, approved_at, environment, pipeline: .pipeline.url}' "$W/approved-$F.json"
jq -r '.analysis.gated | group_by([.severity, .fix])[] | "\(length) \(.[0].severity) \(.[0].fix)"' "$W/$B/bundle-$F.json"
jq -r '.analysis.gated[] | "\(.severity) \(.fix) \(.id) \(.package) \(.version)"' "$W/$B/bundle-$F.json"
```

**Compare.**
- The bundle copy's hash is on its `BUNDLE-MANIFEST` line.
- The bundle copy and the approved copy are the same file.
- The approved copy, without its `approval`, equals the vetting branch copy.
- All three have `subject.sha256` F, `verdict` `passed`, the lock's drop and the lock entry's product.

**Keep.** The record's `record_path`, `drop`, `catalog_commit` and `subject.drop_path`.

**Read the findings with care.** The record can list Critical and High findings and still be approved.

- **`analysis.gated`** lists the findings that the policy looks at. The counts come from it, by severity and `fix`. In the lab today: 5 `CRITICAL` fixed, 12 `HIGH` fixed and 2 `HIGH` not-fixed.
- **`fix: fixed`** means the scanner says a fixed version exists, and the bundle carries it. The package version on each line is the one in the bundle.
- **`fix: not-fixed`** means the scanner knows of no fixed version. In the lab today, the 2 not-fixed lines are one CVE listed for two package names. `decision.reasons` names only the findings that have a fix.
- **`decision.result: approval`** means policy needed a person to approve, and a person did. Look at `approval.approved_by`, `approved_at` and the pipeline URL. In the lab today the approval is from 2026-11-29.
- **The advisory.** The update came from ALSA-2026:100744, rated Critical and issued 2026-11-20. It lists six CVEs: CVE-2026-113425, CVE-2026-118899, CVE-2026-121810, CVE-2026-123007, CVE-2026-123633 and CVE-2026-123634. All six are on the record's list with `fix: fixed`. Four are Critical and two are High. The record lists 13 other findings. This advisory doesn't name them.

**If it fails.** The record in the bundle isn't the record that was approved. The owners are P1-F5-S1 (the approved copy) and P1-F4-S4 (the vetting branch copy).

## L7 Acquisition: the record that crossed in

Run these on the workstation. The acquisition record is the one made when the file entered the vetting enclave. Its hash must be on the drop's `SHA256SUMS`, and it must name F.

```bash
RP=$(jq -r .record_path "$W/$B/bundle-$F.json")
DROP=$(jq -r .drop "$W/$B/bundle-$F.json")
DP=$(jq -r .subject.drop_path "$W/$B/bundle-$F.json")
vr "quarantine-raw/drops/$DROP/$RP" > "$W/acq-$F.json"
vr "quarantine-raw/drops/$DROP/SHA256SUMS" > "$W/SHA256SUMS-$DROP"
sha256sum "$W/acq-$F.json"
grep " $RP$" "$W/SHA256SUMS-$DROP"
grep " $DP$" "$W/SHA256SUMS-$DROP"
jq '{digest, product_id, source_url, nevra, acquired_at, job}' "$W/acq-$F.json"
```

**Compare.**
- The sha256 of the record equals its `SHA256SUMS` line for `$RP`.
- The record's `digest` is `sha256:` and then F.
- The `SHA256SUMS` line for `$DP` is F.
- The record's `product_id` equals the vetting record's.

**Keep.** The `source_url`, `acquired_at` and `nevra`. Also the job link and the runner.

**If it fails.** The record is missing, or it isn't the one that was approved. The owners are P1-F2 (acquisition) and P1-F5-S1, which keeps each drop's records after promotion.

## L8 Key: the vendor's GPG key is the catalog's pin

The same key is seen four ways. These are the catalog entry, the acquisition record, rpm's checks and the key file the pilot trusts. They must agree.

**Which catalog commit.** Read the catalog at the `catalog_commit` in the vetting record. Don't use the one in the acquisition record. That one is a commit in the DMZ, and the vetting enclave doesn't hold it.

On the workstation:

```bash
CATC=$(jq -r .catalog_commit "$W/$B/bundle-$F.json")
PRODUCT=$(jq -r .product_id "$W/$B/bundle-$F.json")
gl "projects/supply-chain%2Fcatalog/repository/files/catalog%2Fentries%2F$PRODUCT.yaml/raw?ref=$CATC" | grep -A3 '^verification:'
jq '.verification | {method, result, key_fingerprint, key_id}' "$W/acq-$F.json"
FP=<gpg_fingerprint from the catalog>
echo "short: ${FP: -8}" | tr A-F a-f
echo "long: ${FP: -16}" | tr A-F a-f
```

On tgta-pilot01, run these lines one at a time in the same shell. The first line makes a temp folder, and dnf writes its logs there, not to `/var/log`. The last line removes the folder, so don't skip it. `<name>` is the package name from L1. Fill the repo id from the `repoquery` output, and the key path from the `gpgkey=file://` line that `sed` prints.

```bash
T=$(mktemp -d)
sudo dnf repoquery --cacheonly --setopt=logdir="$T" --installed --qf '%{from_repo}\n' <name>
sudo sed -n '/^\[<repo id from the last command>\]/,/^\[/p' /etc/yum.repos.d/target-a.repo
sudo sha256sum -- <path in gpgkey=file://...>
sudo rm -r -- "$T"
```

**Compare.**
- The acquisition record's `verification.method` is `gpg` or `repo-metadata`, and `result` is `verified`.
- Its `key_fingerprint` equals the catalog's `gpg_fingerprint`. Its `key_id` is the short ID: the last 8 hex digits of the 16-digit long ID.
- The long ID is the last 16 digits of a 40-digit (v4) fingerprint. For a 64-digit (v6) fingerprint it is the first 16.
- The key id from `rpm -Kv` in L2 is the short ID.
- The key id in the installed `SIGPGP` from L1 is the long ID.
- The pilot's key file has the same sha256 as the lock's `gpg_key sha256` from L4.

In the lab today the pin began `EE6DB7B98F5B` and ended `C2A1E572`.

The repo name is a note and not a link. It only tells you which key file to hash.

**If it fails.** The key that signed the file isn't the pinned key. The owners are P1-F2 (verification at acquisition) and the catalog entry, P1-F1-S2.

## B1 Host: the pilot booted a digest

Run this on tgta-pilot02. The image came from the target registry, by a tag. D is the digest of the platform manifest that the pilot booted.

```bash
sudo bootc status --json | jq '.status.booted.image | {ref: .image.image, digest: .imageDigest, arch: .architecture, version}'
```

Set `D=<digest without sha256:>`, `PLATFORM=linux/<arch>`, `REF=<ref without the tag>` and `TAG=<the tag>`.

**Compare.**
- The ref's host is the target registry, `10.77.0.140:5000`.
- The ref ends in a tag. A host that follows a bare digest can't move to a new build.
- `digest` is `sha256:` and 64 hex digits.

In the lab today the ref was `10.77.0.140:5000/almalinux-bootc-10.3:stable` and D began `1dcb742a`. The platform was `linux/amd64`, and the version was `10.3.20261121.0`.

**If it fails.** The pilot doesn't boot from the target registry. The owner is P1-F8-S3, the bootc pilot.

## B2 Store: the registry holds D

Run these on tgta-pilot02. The registry's manifest at D must hash to D.

```bash
sudo skopeo inspect --raw --no-creds "docker://$REF@sha256:$D" | sha256sum
sudo skopeo inspect --raw --no-creds "docker://$REF:$TAG" | sha256sum
```

**Compare.** The first hash equals D. The target holds the platform manifest, and not an index. If the first hash begins `e3b0c442`, skopeo returned nothing, so the check failed.

The second hash is a note only. It says whether the tag still points at D. A tag can move after the pilot booted. In the lab today they matched.

**If it fails.** The registry doesn't hold what the pilot booted. The owner is P1-F7-S2.

## B3 Import: the first bundle to load D

This link is matched by time, as L3 is. D is the same in every bundle that carries the image, so no hash picks one.

**The rule.** BI is the first imported bundle whose runs log shows the image D loaded into the repo. The log must also show the tag moved to it. First means the earliest `finished` time in your list. Only bundles with result `imported` count. Failed runs may also name D.

Run on tgta-import01. Set `REPO=<REF without the host>`.

```bash
sudo grep -rl --include='*.json' "sha256:$D" /var/lib/sc-import/runs
LOG=<runs log of the earliest imported bundle>
sudo grep -e '"op": "image"' -e '"op": "tag"' "$LOG" | grep "$REPO"
```

**Compare.**
- A line with `"op": "image"` has `"digest": "sha256:"` and D.
- A line with `"op": "tag"` and `"state": "intent"` moves your tag to D.
- A `"state": "done"` line for the same tag follows.

**Keep.** BI and its times. Say that BI was picked by time. The later links run on the workstation, so set BI there too.

```bash
BI=<bundle name of the runs log you picked>
```

In the lab today BI was `target-a-2026.11-3`. The `stable` tag line had `"old": null`. Bundle `-4` also loaded D later. It isn't used.

**If it fails.** No imported bundle can have brought D in. The owner is P1-F7-S2.

## B4 Lock: the image's bundle lists D

Run these on the workstation. Do the same checks as L4, with BI in place of B. Fetch the builds record, `bundle-manifest.json`, `resolved.yaml` and `BUNDLE-MANIFEST` for BI. Check the hashes. Set `CI=<lock_commit>` from the builds record.

If BI is the same bundle as B, and CI the same as C, L4 already did the seal checks. Then read only the lock.

```bash
gl "$LOCK?ref=$CI" > "$W/lock-$CI.yaml"
awk -v k="sha256:$D" "$ENTRY" "$W/lock-$CI.yaml"
grep -A9 "digest: sha256:$D" "$W/lock-$CI.yaml" | grep -c index_digest
```

**Compare.**
- The seal checks of L4 hold for BI and CI.
- An `images` entry has `digest` `sha256:` and D. Its `platform` equals B1's.
- The entry has a drop and a record path.
- The last command prints 0. The entry holds only the platform manifest digest, and no `index_digest`.

**Keep.** CI, the drop and the record path.

**If it fails.** The bundle and the lock disagree about D. The owners are P1-F6-S2 and P1-F1-S8.

## B5 Manifests: the merge request that put D in

Run these on the workstation. This link is like L5, but it looks for D, and it reads C's replacement, CI. It doesn't check the product line. L5 did that.

```bash
gl "$M/repository/commits?ref_name=$CI&per_page=100" | jq -r '.[] | "\(.committed_date) \(.id)"' | sort > "$W/commits-$CI.txt"
COMMITS="$W/commits-$CI.txt"
first_commit lockfiles%2Ftarget-a.resolved.yaml "sha256:$D"
```

Then use the commit with the MR commands from L5.

**Compare.** The MR is merged into `main`. Its merge or squash commit is in the list for CI.

In the lab today D first appeared in the lock at `3e7e6bc5`, in MR !15, the same as F.

**If it fails.** The owner is P1-F1-S8.

## B6 Vetting: three copies of D's record agree

Run these on the workstation. Do the same steps as L6, with D, BI and the record from B4. Name the files so they don't overwrite L6's.

```bash
DROP=<drop from B4>
RECORD=<record path from B4>
HASH=$(basename "$RECORD" .json); HASH=${HASH##*.}
mkdir -p "$W/$BI"
tgt bundles/$BI/vetting/$D.json > "$W/$BI/bundle-$D.json"
vr "approved-raw/$RECORD" > "$W/approved-$D.json"
gl "projects/supply-chain%2Fbundles/repository/files/records%2Fsha256%2F${D:0:2}%2F$D%2F$DROP%2F$HASH.json/raw?ref=vetting" > "$W/branch-$D.json"
tgt bundles/$BI/BUNDLE-MANIFEST > "$W/$BI/BUNDLE-MANIFEST"
grep " vetting/$D.json$" "$W/$BI/BUNDLE-MANIFEST"; sha256sum "$W/$BI/bundle-$D.json"
cmp "$W/$BI/bundle-$D.json" "$W/approved-$D.json" && echo "bundle copy equals approved copy"
diff <(jq -S 'del(.approval)' "$W/approved-$D.json") <(jq -S . "$W/branch-$D.json") && echo "approved copy without its approval equals branch copy"
jq -c '{sha256: .subject.sha256, kind: .subject.kind, platform: .subject.platform, verdict, drop, product_id, catalog_match}' "$W/$BI/bundle-$D.json"
```

**Compare.**
- The three copies agree, as in L6.
- `subject.sha256` is D, `subject.kind` is `image` and `subject.platform` is B1's platform.
- `verdict` is `passed`, and `drop` and `product_id` match the lock.
- `catalog_match.value` is the vendor's index digest. Set `IDX=<value without sha256:>`.

Read the decision and the findings as in L6. The image's record is large.

**Keep.** `IDX`, `record_path`, `drop`, `catalog_commit` and `subject.drop_path`.

In the lab today `IDX` began `6e00fd0f`. It is the digest the vendor signed.

**If it fails.** The owners are P1-F5-S1 and P1-F4-S4.

## B7 Acquisition: the record that crossed in

Run these on the workstation. The record's content holds D. Its digest, and the digest in its `source_url`, are the vendor's index.

```bash
RP=$(jq -r .record_path "$W/$BI/bundle-$D.json")
DP=$(jq -r .subject.drop_path "$W/$BI/bundle-$D.json")
vr "quarantine-raw/drops/$DROP/$RP" > "$W/acq-$D.json"
vr "quarantine-raw/drops/$DROP/SHA256SUMS" > "$W/SHA256SUMS-$DROP"
sha256sum "$W/acq-$D.json"
grep " $RP$" "$W/SHA256SUMS-$DROP"
jq '{digest, product_id, source_url, acquired_at, content, job}' "$W/acq-$D.json"
```

**Compare.**
- The sha256 of the record equals its `SHA256SUMS` line for `$RP`.
- `content[]` has an entry with B1's platform and digest `sha256:` and D.
- The record's `digest` is `sha256:` and `IDX`.
- The digest after the `@` in `source_url` is also `sha256:` and `IDX`.
- `product_id` equals the vetting record's.

**Keep.** The `source_url`, `acquired_at` and the job link.

**If it fails.** The owners are P1-F2 and P1-F5-S1.

## B8 Key: the vendor's cosign key is the catalog's pin

The vendor signed the image index with cosign. The key is seen three ways. These are the catalog entry, the acquisition record and the key file that crossed in the drop. They must agree.

Read the catalog at the `catalog_commit` in the vetting record, as in L8. Don't use the acquisition record's commit.

```bash
CATC=$(jq -r .catalog_commit "$W/$BI/bundle-$D.json")
PRODUCT=$(jq -r .product_id "$W/$BI/bundle-$D.json")
gl "projects/supply-chain%2Fcatalog/repository/files/catalog%2Fentries%2F$PRODUCT.yaml/raw?ref=$CATC" | grep -A3 '^verification:'
jq '.verification | {method, result, key_sha256, signed_digest}' "$W/acq-$D.json"
NAME=$(basename "$DP")
grep " evidence/oci/$NAME/cosign.pub$" "$W/SHA256SUMS-$DROP"
```

**Compare.**
- `verification.method` is `cosign-key`, and `result` is `verified`.
- `signed_digest` is `sha256:` and `IDX`.
- The record's `key_sha256` equals the catalog's `cosign_key_sha256`.
- The `SHA256SUMS` line for `cosign.pub` has the same hash.

In the lab today the key hash began `e9a7a126`.

**If it fails.** The key that signed the image isn't the pinned key. The owners are P1-F2 and the catalog entry, P1-F1-S2.

## Check it worked

The walk worked when all 16 links pass their Compare steps. That means L1 to L8 reach the vendor's GPG key, and B1 to B8 reach the vendor's cosign key. Write down what each **Keep** step lists.

## If something goes wrong

Stop at the first link that fails. Each **If it fails** line names the story that owns the fix. If the import station was busy, wait and run the idle check again. Then redo the link.

## What this does not show

- **The chain is unsigned in Phase 1.** A hash match shows that two records agree. It doesn't show who wrote them. P2-F3 and P2-F5 add signatures. The playbook's summary line says "unsigned chain (Phase 1)" for the same reason.
- **L3 and B3 are matched by time.** They are the two links that no hash can prove. They compare the pilot's clock with tgta-import01's, so they assume the two clocks agree.
- **Vetting access is needed.** L5, L7 and L8 read the vetting enclave, and so do B5, B7 and B8. A reader inside target A can't do them in production. L4 and L6 could, because the bundle holds its own lock and vetting copies.
- **A pass is not a safety rating.** The walk shows the chain is intact. It doesn't say the software is free of findings. Read the vetting record for that.
