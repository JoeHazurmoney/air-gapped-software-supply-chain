#!/bin/bash
# Run a command in the bootc-airgap tools container on the provisioning VM
# (bootc-lab-pxe), with two inventories (lab/ansible.cfg):
#   /bootc/lab/inventory   the bootc-airgap lab: PXE VM, registry, lab secrets
#   /work/lab/inventory    this repo: the supply-chain hosts (acquire01, ...)
# and the bootc-airgap roles at the commit pinned in lab/fetch-roles.sh.
#
#   lab/run-tools.sh ansible-playbook lab/playbooks/pxe_hosts.yml
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
lab="${BOOTC_LAB_DIR:-${HOME}/bootc}"
image="${BOOTC_TOOLS_IMAGE:-localhost/bootc-tools:latest}"

if [ ! -d "${repo}/lab/vendor/architecture-bootc-airgap/ansible/roles" ]; then
    echo "Pinned roles missing: run lab/fetch-roles.sh on Windows, then copy the repo again." >&2
    exit 1
fi
if [ ! -d "${lab}/lab/inventory" ]; then
    echo "bootc-airgap lab not found at ${lab} (set BOOTC_LAB_DIR)." >&2
    exit 1
fi
if ! podman image exists "${image}"; then
    echo "Tools image ${image} missing: run ${lab}/lab/run-tools.sh once (lab_site.yml builds it)." >&2
    exit 1
fi

tty_flags=(-i)
[ -t 0 ] && [ -t 1 ] && tty_flags=(-it)

exec podman run --rm "${tty_flags[@]}" \
    --network host \
    --userns keep-id --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e ANSIBLE_CONFIG=/work/lab/ansible.cfg \
    -v "${repo}:/work:z" -v "${lab}:/bootc:z" -w /work \
    "${image}" "$@"
