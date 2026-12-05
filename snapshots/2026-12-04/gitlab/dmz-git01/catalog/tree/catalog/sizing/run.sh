#!/usr/bin/env bash
# Run the sizing spike (P1-F1-S0) on the PXE VM: build the acquire-tools image, copy the
# baseline bootc images' rpm databases out, then measure every candidate. Nothing is downloaded
# except metadata. The measure needs the uplink, so it does not run on acquire01.
# Usage, from the repo root on the PXE VM:  catalog/sizing/run.sh [--rpm-only]
# Extra arguments go to measure.py. --rpm-only re-measures only the RPM entries.
# Set TMPDIR to put the scratch copy of the root somewhere else than /tmp.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
image=localhost/acquire-tools:latest

podman build -q -t "${image}" "${repo}/lab/images/acquire-tools"

# Which images the RPM closures are resolved against: both builds pinned in candidates.yaml, one ref per line.
refs=$(podman run --rm -v "${repo}/catalog:/work/catalog:ro,Z" -w /work "${image}"     python3 catalog/sizing/measure.py --print-baseline)
[ -n "${refs}" ] || { echo "run.sh: candidates.yaml names no baseline image" >&2; exit 1; }
for ref in ${refs}; do
    case "${ref}" in
        *@sha256:*) ;;
        *) echo "run.sh: baseline image '${ref}' has no digest" >&2; exit 1 ;;
    esac
done

tmp=$(mktemp -d "${TMPDIR:-/tmp}/sizing-baseline.XXXXXX")
ctr=""
cleanup() {
    [ -z "${ctr}" ] || podman rm -f "${ctr}" >/dev/null 2>&1 || true
    # dnf runs as container root, which can leave files the host user can't remove; unshare can.
    rm -rf "${tmp}" 2>/dev/null || podman unshare rm -rf "${tmp}" || true
}
trap cleanup EXIT

# Disk check before the pulls (see disk-check.sh), over both images together.
# skopeo refuses a ref with both a tag and a digest, so the tag is dropped for this call.
image_bytes=0
for ref in ${refs}; do
    by_digest=${ref%@*}
    case "${by_digest##*/}" in *:*) by_digest=${by_digest%:*} ;; esac
    by_digest="${by_digest}@${ref#*@}"
    one=$(podman run --rm "${image}" skopeo inspect --override-os linux --override-arch amd64 "docker://${by_digest}"         | python3 -c 'import json,sys; print(sum(l["Size"] for l in json.load(sys.stdin)["LayersData"]))') || one=""
    case "${one}" in
        ''|*[!0-9]*) image_bytes=""; break ;;
    esac
    image_bytes=$(( image_bytes + one ))
done
# shellcheck source=disk-check.sh
. "$(dirname "$0")/disk-check.sh"
check_disk "${image_bytes}" "${tmp}" "$(podman info --format '{{.Store.GraphRoot}}')" || exit 1

# The rpm database is all dnf needs from an image. Pull by digest, copy it, drop the container.
# One scratch root per build; the sizing container gets them as SIZING_BASELINE_ROOTS, in the
# same order as the refs in SIZING_BASELINE_IMAGES.
mounts=()
roots=""
n=0
for ref in ${refs}; do
    n=$(( n + 1 ))
    podman pull -q "${ref}" >/dev/null
    ctr=$(podman create "${ref}")
    mkdir -p "${tmp}/root${n}/usr/lib/sysimage"
    if ! podman cp "${ctr}:/usr/lib/sysimage/rpm" "${tmp}/root${n}/usr/lib/sysimage/rpm"; then
        echo "run.sh: could not copy /usr/lib/sysimage/rpm out of ${ref}" >&2
        exit 1
    fi
    podman rm "${ctr}" >/dev/null
    ctr=""
    if [ -z "$(ls -A "${tmp}/root${n}/usr/lib/sysimage/rpm")" ]; then
        echo "run.sh: the rpm database copied from ${ref} is empty" >&2
        exit 1
    fi
    mounts+=(-v "${tmp}/root${n}:/run/baseline-root${n}:Z")
    roots="${roots:+${roots} }/run/baseline-root${n}"
done
# These images have no /var/lib/rpm, and rpm finds the database through its own _dbpath macro.
# If a future baseline ships /var/lib/rpm as a link, add the same link here.

auth=()
if [ -n "${REGISTRY_AUTH_FILE:-}" ]; then
    auth=(-v "${REGISTRY_AUTH_FILE}:/run/auth.json:ro,Z" -e REGISTRY_AUTH_FILE=/run/auth.json)
fi

# Each root is mounted read-write on this per-run copy: dnf --installroot writes its cache, logs
# and lock inside it. The copies are deleted on exit, so the images are never touched.
# No exec here: the trap must run after the container ends.
podman run --rm "${auth[@]}" -v "${repo}/catalog:/work/catalog:Z" -w /work \
    "${mounts[@]}" \
    -e "SIZING_BASELINE_ROOTS=${roots}" -e "SIZING_BASELINE_IMAGES=$(echo ${refs})" \
    "${image}" python3 catalog/sizing/measure.py "$@"
