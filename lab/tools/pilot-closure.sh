#!/bin/bash
# Closure report for tgta-pilot01, the package-mode pilot (P1-F0-S3).
# Run it on the PXE VM, from a copy of this repo, after the pilot is installed.
#
#   lab/tools/pilot-closure.sh [--out <dir>]      default: ~/s3-pilot-closure
#
# Question it answers: what does a catalog carry that the pilot still lacks? The #46 closure
# check measures each RPM entry against a baseline, meaning the packages a host already has.
# Here the baseline is the pilot's own rpm database, so the gaps are real for a package host.
# It writes three files into the out folder:
#   rpm-qa.txt        the pilot's installed packages, sorted
#   baseline-ref.txt  the one baseline ref used, host/tgta-pilot01:installed@sha256:<hash of rpm-qa.txt>
#   closure.txt       the output of catalog/tools/check_closure.py
# Findings are the point of this report, so it exits 0 even when closure.txt lists gaps.
# It exits non-zero only when a step could not run (no pilot, no rpm database, no measure).
#
# Nothing on the pilot changes. The one write is a temporary archive file in /tmp, deleted at the end.
# The measure needs the uplink for repo metadata, as catalog/sizing/run.sh does.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "${here}/../.." && pwd)"
host=tgta-pilot01
out="${HOME}/s3-pilot-closure"
pinned_image=10.77.0.10:5000/bootstrap/acquire-tools:inputs-6a3a00ab0cde

while [ $# -gt 0 ]; do
    case "$1" in
        --out) out="${2:?--out needs a folder}"; shift 2 ;;
        *) sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
    esac
done
mkdir -p "${out}"
out="$(cd "${out}" && pwd)"

fail() { echo "pilot-closure: $*" >&2; exit 1; }

# Container root may own files in the scratch tree, so plain rm can fail. unshare can remove them.
rm_tree() {
    [ -e "$1" ] || return 0
    rm -rf "$1" 2>/dev/null || podman unshare rm -rf "$1"
}

# The pinned job image, so a re-run uses the same tools. Only if that tag is not on this
# host, fall back to the local latest build, and say so.
if podman image exists "${pinned_image}"; then
    image="${pinned_image}"
else
    image=localhost/acquire-tools:latest
    echo "pilot-closure: pinned image ${pinned_image} is not on this host; falling back to ${image}" >&2
    podman image exists "${image}" || podman build -q -t "${image}" "${repo_root}/lab/images/acquire-tools" >/dev/null
fi

# 1. Fetch the pilot's rpm database. The archive module runs on the pilot's own Python, because
# a minimal install has no tar command (the first live run found that). It is read as root,
# since the database is not world-readable on every build. fetch puts the file under the repo
# copy, which run-tools.sh mounts as /work, then it moves into the out folder.
fetch_dir="${repo_root}/lab/.pilot-closure-fetch"
rm_tree "${fetch_dir}"
mkdir -p "${fetch_dir}"
remote_tar=/tmp/pilot-rpmdb.tgz
"${repo_root}/lab/run-tools.sh" ansible "${host}" -b -m ansible.builtin.archive \
    -a "path=/usr/lib/sysimage/rpm dest=${remote_tar} format=gz" >/dev/null \
    || fail "could not reach ${host} or archive its rpm database"
"${repo_root}/lab/run-tools.sh" ansible "${host}" -b -m ansible.builtin.fetch \
    -a "src=${remote_tar} dest=/work/lab/.pilot-closure-fetch/rpmdb.tgz flat=true" >/dev/null \
    || fail "could not fetch the rpm database from ${host}"
"${repo_root}/lab/run-tools.sh" ansible "${host}" -b -m ansible.builtin.file \
    -a "path=${remote_tar} state=absent" >/dev/null || echo "pilot-closure: left ${remote_tar} on ${host}" >&2
[ -s "${fetch_dir}/rpmdb.tgz" ] || fail "the fetched rpm database is empty"

rm_tree "${out}/root"
mkdir -p "${out}/root/usr/lib/sysimage"
tar -xzf "${fetch_dir}/rpmdb.tgz" -C "${out}/root/usr/lib/sysimage"
rm_tree "${fetch_dir}"
[ -n "$(ls -A "${out}/root/usr/lib/sysimage/rpm" 2>/dev/null)" ] || fail "the unpacked rpm database is empty"

# 2. The installed list, and the baseline ref made from it. The hash stands in for an image
# digest: the same package set always gives the same ref, and a changed set gives a new one.
podman run --rm -v "${out}/root:/run/baseline-root1:ro,Z" "${image}" \
    rpm --root /run/baseline-root1 -qa | LC_ALL=C sort > "${out}/rpm-qa.txt"
[ -s "${out}/rpm-qa.txt" ] || fail "rpm -qa listed nothing"
sum="$(sha256sum "${out}/rpm-qa.txt" | cut -d' ' -f1)"
ref="host/${host}:installed@sha256:${sum}"
printf '%s\n' "${ref}" > "${out}/baseline-ref.txt"
echo "installed packages: $(wc -l < "${out}/rpm-qa.txt")"
echo "baseline: ${ref}"

# 3. A scratch copy of catalog/, so the real candidates.yaml and measured.json stay as they are.
# Its baseline is the one pilot ref, so CLOSURE_STALE stays quiet when the records match it.
rm_tree "${out}/catalog"
cp -a "${repo_root}/catalog" "${out}/catalog"
podman run --rm -v "${out}/catalog:/work/catalog:Z" -w /work -e "PILOT_REF=${ref}" "${image}" python3 -c '
import os, yaml
p = "catalog/sizing/candidates.yaml"
d = yaml.safe_load(open(p, encoding="utf-8"))
d["baseline"]["images"] = [os.environ["PILOT_REF"]]
yaml.safe_dump(d, open(p, "w", encoding="utf-8"), sort_keys=False)
'

# 4. Measure every RPM entry against the pilot's own database. measure.py exits 1 when the
# total is over budget, which is not a failed run, so judge it by its "active total" line.
mlog="${out}/measure.log"
rc=0
podman run --rm -v "${out}/catalog:/work/catalog:Z" -w /work \
    -v "${out}/root:/run/baseline-root1:Z" \
    -e "SIZING_BASELINE_ROOTS=/run/baseline-root1" -e "SIZING_BASELINE_IMAGES=${ref}" \
    "${image}" python3 catalog/sizing/measure.py --rpm-only > "${mlog}" 2>&1 || rc=$?
if [ "${rc}" -gt 1 ] || ! grep -q '^active total' "${mlog}"; then
    tail -n 20 "${mlog}" >&2
    fail "the measure did not finish (exit ${rc}); see ${mlog}"
fi

# 5. The closure check. Exit 1 means it found gaps, which is the report. Exit 2 means it could not run.
rc=0
podman run --rm -v "${out}/catalog:/work/catalog:ro,Z" -w /work "${image}" \
    python3 catalog/tools/check_closure.py --catalog catalog/entries \
    --measured catalog/sizing/measured.json --candidates catalog/sizing/candidates.yaml \
    > "${out}/closure.txt" 2>&1 || rc=$?
[ "${rc}" -le 1 ] || { cat "${out}/closure.txt" >&2; fail "check_closure.py could not run (exit ${rc})"; }

cat "${out}/closure.txt"
echo "wrote ${out}/rpm-qa.txt, baseline-ref.txt, closure.txt"
exit 0
