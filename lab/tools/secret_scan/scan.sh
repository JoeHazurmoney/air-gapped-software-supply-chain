#!/bin/bash
# Secret scan for lab snapshots. Run it on the PXE VM, from the lab copy that holds it.
#
#   lab/tools/secret_scan/scan.sh <dir>
#
# <dir> must be a folder inside the lab copy. The known-values part runs in the tools
# container, and that container sees only the lab copy and ~/bootc.
# Exit 0 prints SCAN CLEAN. Exit 1 prints one line per finding, then SCAN FOUND <n>.
# Exit 2 prints SCAN ERROR <why>: the scan could not run, so nothing is proven.
# A finding names a file and a rule, never the matched text.
#
# SCAN_SECRETS overrides the secrets folder, for tests. It is a host path inside the lab copy.
# The default is /bootc/lab/.lab-secrets, as the tools container sees it.
# See README.md in this folder.
set -u

# Pinned by digest, so a moved tag cannot change what the scan checks.
GITLEAKS_IMAGE=ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:b109bc5f8f76a38196a3e413704fc5b9e3c32360bce4e4b603bd6f45b3721dbb

here=$(realpath -e -- "$(dirname -- "$0")")
root=$(realpath -e -- "$here/../../..")

fail() { echo "SCAN ERROR $*"; exit 2; }

[ $# -eq 1 ] || fail "usage: scan.sh <dir>"
target=$(realpath -e -- "$1" 2>/dev/null) || fail "folder not found: $1"
[ -d "$target" ] || fail "not a folder: $1"
case $target in
    "$root"/*) ;;
    *) fail "$1 is not inside the lab copy at $root" ;;
esac
rel=${target#"$root"/}

secrets_dir=/bootc/lab/.lab-secrets
if [ -n "${SCAN_SECRETS:-}" ]; then
    host_secrets=$(realpath -e -- "$SCAN_SECRETS" 2>/dev/null) || fail "SCAN_SECRETS folder not found"
    case $host_secrets in
        "$root"/*) secrets_dir=/work/${host_secrets#"$root"/} ;;
        *) fail "SCAN_SECRETS must be inside the lab copy at $root" ;;
    esac
fi
command -v podman >/dev/null 2>&1 || fail "podman not found"

# Snapshot content is untrusted. gitleaks reads a .gitleaksignore from the scanned folder, so a
# file there could silence its own finding. Refuse the scan rather than trust it. (A
# gitleaks:allow comment is switched off by --ignore-gitleaks-allow below.)
if [ -n "$(find "$target" -name .gitleaksignore -print -quit)" ]; then
    fail "a .gitleaksignore file is inside $1; it could hide findings, so the scan refuses it"
fi

tmp=$(mktemp -d) || fail "could not make a temp folder"
trap 'rm -rf "$tmp"' EXIT
: >"$tmp/findings"
: >"$tmp/errors"

mounts=(-v "$target:/scan:ro,z" -v "$here:/cfg:ro,z" -v "$tmp:/out:z")
# --redact keeps matched text out of gitleaks' own logs, and the template prints only file, line and rule.
flags=(--config /cfg/gitleaks.toml --redact --no-banner --ignore-gitleaks-allow --report-format template
       --report-template /cfg/finding.tmpl --exit-code 1)

# Exit 0 and 1 are normal. Anything else means gitleaks did not finish its job. A fatal error
# such as a broken report template also exits 1, so exit 1 needs a report and no FTL log line.
gitleaks_status() { # <what> <exit code> <stderr file> <report file>
    case $2 in
        0) ;;
        1) if grep -q 'FTL' "$3" || ! grep -q . "$4" 2>/dev/null; then
               echo "$1 failed: $(tail -n 5 "$3" | tr '\n' ' ')" >>"$tmp/errors"
           fi ;;
        *) echo "$1 exited $2: $(tail -n 5 "$3" | tr '\n' ' ')" >>"$tmp/errors" ;;
    esac
}

# Turn "/scan/<file>:<line>: <rule>" into "<path from root>:<line>: gitleaks <rule>".
add_dir_findings() {
    local line path
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        path=${line#/scan/}
        printf '%s/%s: gitleaks %s\n' "$rel" "${path%: *}" "${path##*: }" >>"$tmp/findings"
    done <"$tmp/dir.txt"
}

# Turn "@<commit 12>:<file>:<line>: <rule>" into "<bundle>@<commit 12>:<file>:<line>: gitleaks <rule>".
add_bundle_findings() { # <bundle path under target> <report file>
    local line commit path
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        commit=
        path=$line
        if [ "${line:0:1}" = "@" ]; then
            commit=@${line:1:12}
            path=${line:14}
        fi
        printf '%s/%s%s:%s: gitleaks %s\n' "$rel" "$1" "$commit" "${path%: *}" "${path##*: }" >>"$tmp/findings"
    done <"$2"
}

podman run --rm --network none "${mounts[@]}" "$GITLEAKS_IMAGE" dir /scan "${flags[@]}" \
    --report-path /out/dir.txt </dev/null >"$tmp/dir.out" 2>"$tmp/dir.err"
rc=$?
gitleaks_status "gitleaks dir" "$rc" "$tmp/dir.err" "$tmp/dir.txt"
[ -s "$tmp/dir.txt" ] && add_dir_findings

# A bundle is cloned inside the container, so gitleaks reads its whole history. --mirror, not
# --bare, so refs outside heads and tags (merge requests) come along.
n=0
while IFS= read -r -d '' bundle; do
    n=$((n + 1))
    b=${bundle#"$target"/}
    podman run --rm --network none "${mounts[@]}" --entrypoint sh "$GITLEAKS_IMAGE" -c \
        'bundle=$1; n=$2; shift 2; git clone --mirror --quiet "/scan/$bundle" /tmp/b && gitleaks git /tmp/b "$@" --report-path "/out/$n.txt"' \
        sh "$b" "$n" "${flags[@]}" </dev/null >"$tmp/b$n.out" 2>"$tmp/b$n.err"
    rc=$?
    gitleaks_status "gitleaks on bundle $b" "$rc" "$tmp/b$n.err" "$tmp/$n.txt"
    [ -s "$tmp/$n.txt" ] && add_bundle_findings "$b" "$tmp/$n.txt"
done < <(find "$target" -type f -name '*.bundle' -print0 | sort -z)

"$root/lab/run-tools.sh" python3 -I /work/lab/tools/secret_scan/known_values.py \
    --from "$secrets_dir" "/work/$rel" </dev/null >"$tmp/kv.out" 2>"$tmp/kv.err"
rc=$?
case $rc in
    0) ;;
    1) # run-tools.sh also exits 1 when it cannot start (roles, lab folder or image missing). Only
       # real finding lines prove the check ran.
       if [ -s "$tmp/kv.out" ] && ! grep -qv -E ':([0-9]+|object [0-9a-f]+): known-value ' "$tmp/kv.out"; then
           while IFS= read -r line; do printf '%s/%s\n' "$rel" "$line" >>"$tmp/findings"; done <"$tmp/kv.out"
       else
           echo "known values check exited 1 without findings: $(tail -n 5 "$tmp/kv.err" | tr '\n' ' ')" >>"$tmp/errors"
       fi ;;
    2) echo "known values: $(sed -n 's/^SCAN ERROR //p' "$tmp/kv.err" | head -n 3 | tr '\n' ' ')" >>"$tmp/errors" ;;
    *) echo "known values check exited $rc: $(tail -n 5 "$tmp/kv.err" | tr '\n' ' ')" >>"$tmp/errors" ;;
esac

if [ -s "$tmp/errors" ]; then
    while IFS= read -r line; do echo "SCAN ERROR $line"; done <"$tmp/errors"
    exit 2
fi
count=$(wc -l <"$tmp/findings")
if [ "$count" -gt 0 ]; then
    sort -u "$tmp/findings"
    echo "SCAN FOUND $(sort -u "$tmp/findings" | wc -l)"
    exit 1
fi
echo "SCAN CLEAN"
