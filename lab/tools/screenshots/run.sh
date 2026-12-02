#!/bin/bash
# Take the lab screenshots listed in pages.json, on bootc-lab-pxe (the only VM
# that reaches both GitLabs and Nexus). The passwords stay on this VM: five
# files from the lab secrets are mounted read-only into the container.
#
#   lab/tools/screenshots/run.sh                  # every page
#   lab/tools/screenshots/run.sh P1-F2-S2 ...     # some stories, or entries by name
#
# PNGs land in ${SHOTS_OUT:-~/screenshots-out}/<story>/. Copy them to the vault
# from Windows (lab/tools/screenshots/README.md).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
secrets="${BOOTC_LAB_DIR:-${HOME}/bootc}/lab/.lab-secrets"
out="${SHOTS_OUT:-${HOME}/screenshots-out}"
image=localhost/lab-screenshots:1.65.2

if ! podman image exists "${image}"; then
    echo "Building ${image} (first run only)..."
    podman build -q -t "${image}" -f "${here}/Containerfile" "${here}" >/dev/null
fi
mkdir -p "${out}"

mounts=()
for f in gitlab-root-password dmz-git01-gitlab-root-password gitlab-dev-password nexus-admin-password tgta-nexus-admin-password; do
    [ -f "${secrets}/${f}" ] || { echo "missing ${secrets}/${f}" >&2; exit 1; }
    mounts+=(-v "${secrets}/${f}:/secrets/${f}:ro,z")
done

# Downloaded files for the "file" site in pages.json, such as a drop's reviewer page.
files="${SHOTS_FILES:-${HOME}/screenshots-files}"
if [ -d "${files}" ]; then
    mounts+=(-v "${files}:/files:ro,z")
fi

exec podman run --rm --network host --ipc host \
    --userns keep-id --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "${here}:/tool:ro,z" -v "${out}:/out:z" "${mounts[@]}" \
    "${image}" python3 /tool/shots.py "$@"
