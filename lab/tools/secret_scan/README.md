# Secret scan for lab snapshots

Snapshots copy a lot of lab state into the repo. A secret in one of them would reach GitHub.
This scan must say `SCAN CLEAN` before any snapshot is committed.
PC-F1-S1 (#186) built it for the GitLab snapshot. PC-F1-S2 (#187) uses the same tool, so its
interface is a contract. Change it only with both stories in mind.

## What it checks

1. **gitleaks**, pinned by digest, in its own container with no network and a read-only mount.
   - `gitleaks dir` reads every file.
   - Each `*.bundle` is cloned inside the container, and `gitleaks git` reads its whole history.
   - `gitleaks.toml` keeps every default rule. It skips only a whole 64-character lowercase
     hex value, because sha256 values fill the records.
2. **Known values.** `known_values.py` reads every private file in the lab secrets folder,
   into memory only. It then searches every file and every bundle object for each value.
   Besides the value, it looks for its base64, its URL-encoded forms, and the base64 of
   `oauth2:` plus the `glpat-` form, which is what a git auth header carries.
   - Private files are all but `*.pub`, `*.crt` and `known_hosts*`.
   - A key file gives each base64 body line. A JSON file gives each string under a key that
     names a secret, and the password half of a decoded `auth`.
   - It refuses, with exit 2, a value shorter than 12 characters, a file of an unknown shape,
     and a secrets folder with no private files. A refusal makes you look. It never lets a
     secret slip past unchecked.

gitleaks cannot know a lab password. The known-values part cannot know a new kind of key.
Together they cover both.

## Run it

On the PXE VM, from the lab copy that holds the script:

```
bash lab/tools/secret_scan/scan.sh <dir>
```

The folder must be inside the lab copy, because the tools container sees only the lab copy
and `~/bootc`. Any other folder exits 2.

`SCAN_SECRETS=<host folder>` swaps the secrets folder, for tests. The folder must also be
inside the lab copy. The default is `/bootc/lab/.lab-secrets`.

`known_values.py --from <secrets folder> <dir>` runs the second part alone. It prints paths
relative to `<dir>`. `scan.sh` adds the path from the lab copy root.

## Exit codes and output

| Exit | First or last line | Meaning |
| --- | --- | --- |
| 0 | `SCAN CLEAN` | Nothing found. |
| 1 | `SCAN FOUND <n>` | One line per finding, then the count. |
| 2 | `SCAN ERROR <why>` | The scan could not run, so nothing is proven. |

A finding line is one of these. Every path starts at the lab copy root.

- `<path>:<line>: gitleaks <rule id>`
- `<bundle path>@<commit 12>:<file>:<line>: gitleaks <rule id>`
- `<path>:<line>: known-value <secret file name>`
- `<bundle path>:object <sha>: known-value <secret file name>`

## Read a finding without printing it

Never print the matching line. A finding gives a file, a line and a rule. That is enough to
find and fix the cause.

- To check the line, open the file in an editor, not in a terminal that logs. Or measure it
  with `sed -n '<line>p' <file> | wc -c`, which prints a size and no content.
- For a bundle finding, the commit and file are named. `git show <commit>:<file> | wc -c`
  proves the file is there without showing it.
- For `known-value <name>`, the value is the one in that secrets file. Treat it as leaked.
  Fix the cause in code, add a test, and rotate the secret if it ever left the lab.

## Add a reviewed allow-list entry

Do this only after you read the finding's file and rule, and you are sure it is not a secret.
Use a line pattern only. Make it fit the code around the value, plus a marker inside the
value that a real key would not have, such as the word "secret":

```toml
# Why: <one plain sentence, for example "a made-up token in a unit test">.
[[allowlists]]
description = "<file and what it holds>"
regexTarget = "line"
regexes = ['''^\s*TOKEN = "glpat-[^"]*(?i:secret)[^"]*"\s*$''']
```

1. Run the scan again. The entry must clear only that finding.
2. Prove it is narrow: plant a look-alike line without the marker in a test folder, and check
   the scan still finds it.
3. Put the reason in the commit message too.

Never use `paths` in an entry. In gitleaks v8.30.1 a `paths` match skips the whole file,
even with `condition = "AND"` and a line pattern. Any real key in that file would then be
hidden. This was tested on 2026-12-04.

Other facts tested with gitleaks v8.30.1:
- Start a line pattern with `^\s*`. The line gitleaks checks can begin with the newline
  before it, so a bare `^NAME` does not match.
- Rule-scoped entries (`targetRules`, or `[[rules.allowlists]]` under a default rule) did not
  suppress anything. Do not rely on them.

A line pattern applies to every file. That is the trade-off for not using `paths`. The value
marker keeps it narrow, and the known-values part still catches any real lab secret.

The known-values part has no allow-list. A lab secret in a snapshot is always a defect.

## Untrusted content

Snapshot files are data, not instructions. So the scan ignores any request inside them to skip
a finding:

- A `gitleaks:allow` comment does nothing. The scan runs gitleaks with `--ignore-gitleaks-allow`.
- A `.gitleaksignore` anywhere in the scanned folder makes the scan exit 2, since gitleaks
  would read it and drop findings. Remove the file, or fix the cause of the finding.

Only `gitleaks.toml`, which is reviewed code, may allow a finding.

## What it does not open

Both parts read bytes as stored. Neither opens a compressed archive, such as a deflated zip or a
`.tar.gz`. Stored (uncompressed) bytes and git bundle objects are searched. Symbolic links are
skipped, not followed. A JSON file's secret keys are matched by a word inside the key name
(`auth`, `pass`, `token`, `secret`, `key`, `cred`). So a short value under a key such as
`keyid` makes the scan exit 2. That is on purpose: it fails closed.

## Tests

On the PXE VM, from the lab copy:

```
python3 -m unittest discover -s lab/tools/secret_scan/tests     # run in the tools container
bash lab/tools/secret_scan/tests/test_scan.sh                   # prints TEST_SCAN OK
```

The first runs `tests/test_known_values.py` and needs git. The second runs `tests/test_scan.sh`,
and needs the real secrets folder for its clean case. Both build their fake secrets at run time.
