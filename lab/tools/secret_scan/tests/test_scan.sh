#!/bin/bash
# End-to-end test for scan.sh. Run it on the PXE VM from the lab copy:
#   bash lab/tools/secret_scan/tests/test_scan.sh
# Every secret here is made up at run time. Nothing real is read except the default
# secrets folder in the clean case, which is read in memory and never printed.
set -u

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../.." && pwd -P)
scan=$root/lab/tools/secret_scan/scan.sh
T=$(mktemp -d "$root/.scan-test.XXXXXX") || exit 1
outside=
trap 'rm -rf "$T" ${outside:+"$outside"}' EXIT
failures=0

fail() { echo "FAIL: $*"; failures=$((failures + 1)); }

# expect <name> <want exit code> <got exit code> <output>
expect() {
    [ "$2" = "$3" ] || fail "$1: exit $3, wanted $2. Output: $4"
}
# contains <name> <output> <text>, and lacks, which must not.
contains() { case $2 in *"$3"*) ;; *) fail "$1: output lacks '$3'. Output: $2" ;; esac; }
lacks() { case $2 in *"$3"*) fail "$1: output holds a value it must not print" ;; esac; }
random() { LC_ALL=C tr -dc "$2" </dev/urandom | head -c "$1"; }

# 1. A clean folder, with the default (real) secrets folder.
mkdir -p "$T/clean"
printf 'nothing to see\nhere\n' >"$T/clean/a.txt"
out=$(bash "$scan" "$T/clean"); rc=$?
expect "clean" 0 "$rc" "$out"
contains "clean" "$out" "SCAN CLEAN"

# 2. A GitLab-token-shaped string, built now.
bits=$(random 20 'A-Za-z0-9')
token=glpat-$bits
mkdir -p "$T/shaped"
printf 'line one\nkey = %s\n' "$token" >"$T/shaped/b.txt"
mkdir -p "$T/fake-secrets"
printf '%s\n' "$(random 24 'A-Za-z0-9')" >"$T/fake-secrets/some-password"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/shaped"); rc=$?
expect "token shape" 1 "$rc" "$out"
contains "token shape" "$out" "gitleaks"
contains "token shape" "$out" "SCAN FOUND"
lacks "token shape" "$out" "$bits"
[[ $out =~ \.scan-test\.[A-Za-z0-9]+/shaped/b\.txt:2:\ gitleaks\ [a-z0-9-]+ ]] || fail "token shape: finding line has the wrong format. Output: $out"

# 3. A known value from a fake secrets folder.
value=$(random 24 'A-Za-z0-9')
printf '%s\n' "$value" >"$T/fake-secrets/lab-password"
mkdir -p "$T/snap"
printf 'a\nb\npass=%s\n' "$value" >"$T/snap/d.txt"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/snap"); rc=$?
expect "known value" 1 "$rc" "$out"
contains "known value" "$out" "${T#"$root"/}/snap/d.txt:3: known-value lab-password"
lacks "known value" "$out" "$value"

# make_bundle <name> <text after the token on the line>: a bundle in $T/<name>/x.bundle whose first
# commit holds the token-shaped string and whose second commit removes it. The tools container
# builds it, since it has git.
make_bundle() {
    mkdir -p "$T/$1"
    "$root/lab/run-tools.sh" sh -c '
        set -e
        repo=$1; out=$2; line=$3
        id="-c user.name=t -c user.email=t@t.invalid -c commit.gpgsign=false"
        git init -q -b main "$repo"
        echo "$line" >"$repo/note.txt"
        git -C "$repo" add note.txt
        git -C "$repo" $id commit -q -m first
        git -C "$repo" rm -q note.txt
        git -C "$repo" $id commit -q -m second
        git -C "$repo" bundle create "$out" --all
    ' sh "/work/${T#"$root"/}/repo-$1" "/work/${T#"$root"/}/$1/x.bundle" "key = $token$2" </dev/null >/dev/null 2>&1
    [ -f "$T/$1/x.bundle" ] || fail "bundle: could not build the test bundle $1"
}

# 4. A bundle whose first commit holds the token-shaped string, removed by the second.
make_bundle bundled ""
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/bundled"); rc=$?
expect "bundle" 1 "$rc" "$out"
contains "bundle" "$out" "x.bundle@"
contains "bundle" "$out" "gitleaks"
lacks "bundle" "$out" "$bits"
[[ $out =~ /bundled/x\.bundle@[0-9a-f]{12}:note\.txt:1:\ gitleaks\ [a-z0-9-]+ ]] || fail "bundle: finding line has the wrong format. Output: $out"

# 4b. Snapshot content is untrusted: a gitleaks:allow comment must not silence a finding,
# in a file or in a bundle's history.
mkdir -p "$T/allowed"
printf 'key = %s # gitleaks:allow\n' "$token" >"$T/allowed/a.txt"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/allowed"); rc=$?
expect "allow comment in a file" 1 "$rc" "$out"
contains "allow comment in a file" "$out" "gitleaks"
make_bundle allowedbundle " # gitleaks:allow"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/allowedbundle"); rc=$?
expect "allow comment in a bundle" 1 "$rc" "$out"
contains "allow comment in a bundle" "$out" "x.bundle@"

# 4c. A .gitleaksignore inside the scanned folder could hide findings, so the scan refuses it.
mkdir -p "$T/ignored/sub"
printf 'key = %s\n' "$token" >"$T/ignored/a.txt"
printf 'a.txt:gitlab-pat:1\n' >"$T/ignored/sub/.gitleaksignore"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/ignored"); rc=$?
expect "gitleaksignore" 2 "$rc" "$out"
contains "gitleaksignore" "$out" "SCAN ERROR"

# 4d. The known-values step must really run. If the tools container cannot start, run-tools.sh
# exits 1 with no finding, and that must be an error and not SCAN CLEAN.
out=$(BOOTC_LAB_DIR=$T/nowhere SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/clean"); rc=$?
expect "tools container cannot start" 2 "$rc" "$out"
contains "tools container cannot start" "$out" "SCAN ERROR"
mkdir -p "$T/empty-secrets"
out=$(SCAN_SECRETS=$T/empty-secrets bash "$scan" "$T/clean"); rc=$?
expect "empty secrets folder" 2 "$rc" "$out"
contains "empty secrets folder" "$out" "SCAN ERROR"

# 5. A broken bundle must be an error, not a pass.
mkdir -p "$T/broken"
printf 'this is not a bundle\n' >"$T/broken/y.bundle"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/broken"); rc=$?
expect "broken bundle" 2 "$rc" "$out"
contains "broken bundle" "$out" "SCAN ERROR"

# 6. A whole sha256 value is allowed. One hex digit more is not.
hex=$(random 64 'a-f0-9')
mkdir -p "$T/hexok" "$T/hexlong"
printf 'api_key = "%s"\n' "$hex" >"$T/hexok/h.txt"
printf 'api_key = "%sa"\n' "$hex" >"$T/hexlong/h.txt"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/hexok"); rc=$?
expect "sha256 allowed" 0 "$rc" "$out"
out=$(SCAN_SECRETS=$T/fake-secrets bash "$scan" "$T/hexlong"); rc=$?
expect "65 hex digits" 1 "$rc" "$out"
lacks "65 hex digits" "$out" "$hex"

# 7. A folder outside the lab copy.
outside=$(mktemp -d /tmp/scan-outside.XXXXXX)
out=$(bash "$scan" "$outside"); rc=$?
expect "outside" 2 "$rc" "$out"
contains "outside" "$out" "SCAN ERROR"

[ "$failures" = 0 ] || { echo "TEST_SCAN FAILED ($failures)"; exit 1; }
echo "TEST_SCAN OK"
