#!/bin/bash
# Fetch the architecture-bootc-airgap roles at the pinned commit into
# lab/vendor/ (git-ignored). Run it on Windows (Git Bash) before copying this
# repo to the provisioning VM; the VM has no git.
#
# To move the pin: change BOOTC_AIRGAP_REF in a commit of its own, run this
# again, and re-run the playbooks.
set -euo pipefail

BOOTC_AIRGAP_URL=https://github.com/JoeHazurmoney/architecture-bootc-airgap.git
BOOTC_AIRGAP_REF=a00a79460d6775635821a322b8730b153f873719

dest="$(cd "$(dirname "$0")" && pwd)/vendor/architecture-bootc-airgap"

if [ ! -d "${dest}/.git" ]; then
    mkdir -p "${dest}"
    git -C "${dest}" init -q
    git -C "${dest}" remote add origin "${BOOTC_AIRGAP_URL}"
fi
git -C "${dest}" fetch -q --depth 1 origin "${BOOTC_AIRGAP_REF}"
git -C "${dest}" checkout -q --detach FETCH_HEAD

got="$(git -C "${dest}" rev-parse HEAD)"
if [ "${got}" != "${BOOTC_AIRGAP_REF}" ]; then
    echo "Pinned ${BOOTC_AIRGAP_REF} but checked out ${got}" >&2
    exit 1
fi
echo "bootc-airgap roles at ${got} in ${dest}"
