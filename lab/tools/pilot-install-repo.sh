#!/bin/bash
# The fixed install repo for tgta-pilot01, the package-mode pilot (P1-F0-S3).
# Run it on the PXE VM (bootc-lab-pxe). The pilot has no network path to any repo,
# so its installer reads this one small copy from the PXE VM instead.
#
#   lab/tools/pilot-install-repo.sh build [--image <ref>] [--no-publish]
#   lab/tools/pilot-install-repo.sh remove
#
# build   Fetches the closure of lab/files/pilot01-packages.txt from AlmaLinux 10.3
#         BaseOS and AppStream, in one throwaway container with network. Then it:
#           1. checks every RPM's signature (one bad file fails the build),
#           2. makes the repo with createrepo_c,
#           3. dry-runs the install in a second container with NO network, against
#              that repo alone, so a package the repo lacks can't hide behind the internet.
#         It prints "signatures: <n> ok", "dry-run: ok" and "size: <MB>", then copies
#         the repo to /var/www/bootc/supply-chain/pilot01-install/. --no-publish stops
#         after the size line and leaves the web root alone (a test run).
# remove  Deletes the repo and the Kickstart from the web root, then checks that both
#         URLs return 404. Safe to run twice.
#
# The repo is a path around the chain, so it exists only for the install. Run `remove`
# as soon as the pilot is up. Later packages reach the pilot only through the chain.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "${here}/../.." && pwd)"
list="${repo_root}/lab/files/pilot01-packages.txt"

web_root="${PILOT_WEB_ROOT:-/var/www/bootc}"
web_repo="${web_root}/supply-chain/pilot01-install"
web_ks="${web_root}/supply-chain/tgta-pilot01.ks"
http_base="${PILOT_HTTP_BASE:-http://10.77.0.10/bootc/supply-chain}"
stage="${PILOT_STAGE:-${HOME}/pilot01-install.build}"

release=10.3
key=/etc/pki/rpm-gpg/RPM-GPG-KEY-AlmaLinux-10

usage() {
    sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//' >&2
    exit 2
}

# Delete a directory that container root may have written to. The files belong to this
# user already (rootless podman), but unshare can remove what plain rm can't.
rm_tree() {
    [ -e "$1" ] || return 0
    rm -rf "$1" 2>/dev/null || podman unshare rm -rf "$1"
}

# The job image: acquire-tools (AlmaLinux 10.3, dnf, rpmkeys, Python 3.12). Use the pinned
# tag, so a build always runs in the same image. Only if that tag is not on this host, fall
# back to the local latest build (as catalog/sizing/run.sh does), and say so.
pinned_image=10.77.0.10:5000/bootstrap/acquire-tools:inputs-6a3a00ab0cde
resolve_image() {
    local img=localhost/acquire-tools:latest
    if podman image exists "${pinned_image}"; then
        echo "${pinned_image}"
        return 0
    fi
    echo "pinned image ${pinned_image} is not on this host; falling back to ${img}" >&2
    if ! podman image exists "${img}"; then
        echo "building ${img} from lab/images/acquire-tools" >&2
        podman build -q -t "${img}" "${repo_root}/lab/images/acquire-tools" >/dev/null
    fi
    echo "${img}"
}

# Runs inside the first container, with network. Reads /in/packages.txt, writes /out.
# Both baseurls are listed so a build still works after 10.3 moves to the vault (lesson I1.1).
IFS= read -r -d '' fetch_script <<'INNER' || true
set -euo pipefail
rel=__RELEASE__
mkdir -p /tmp/repos /tmp/root1 /out/Packages
cat > /tmp/repos/pilot-upstream.repo <<REPO
[pilot-baseos]
name=AlmaLinux ${rel} BaseOS
baseurl=https://repo.almalinux.org/almalinux/${rel}/BaseOS/x86_64/os/
        https://vault.almalinux.org/${rel}/BaseOS/x86_64/os/
gpgcheck=1
gpgkey=file://__KEY__
enabled=1
[pilot-appstream]
name=AlmaLinux ${rel} AppStream
baseurl=https://repo.almalinux.org/almalinux/${rel}/AppStream/x86_64/os/
        https://vault.almalinux.org/${rel}/AppStream/x86_64/os/
gpgcheck=1
gpgkey=file://__KEY__
enabled=1
REPO
rpmkeys --import __KEY__

# Comments and blank lines out; what is left is dnf's own spec language (@group, name, nvr).
mapfile -t specs < <(grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' /in/packages.txt)
echo "specs: ${specs[*]}"

dnf -y --installroot /tmp/root1 --releasever "${rel}" \
    --setopt=reposdir=/tmp/repos --setopt=install_weak_deps=False \
    install --downloadonly --downloaddir /out/Packages "${specs[@]}"

# Every file must carry a good signature. rpmkeys prints "<file>: digests signatures OK"
# per file and "... NOT OK" otherwise. Count the OK lines against the files on disk.
files=$(find /out/Packages -name '*.rpm' | wc -l)
[ "${files}" -gt 0 ] || { echo "no RPMs were downloaded" >&2; exit 1; }
find /out/Packages -name '*.rpm' -print0 | xargs -0 rpmkeys --checksig > /tmp/checksig.txt || true
ok=$(grep -c ' digests signatures OK$' /tmp/checksig.txt || true)
if [ "${ok}" != "${files}" ]; then
    echo "signature check failed: ${ok} of ${files} OK. Not OK:" >&2
    grep -v ' digests signatures OK$' /tmp/checksig.txt >&2 || true
    exit 1
fi
echo "signatures: ${ok} ok"

# createrepo_c lives in the throwaway container only. -g takes BaseOS's comps file, which
# defines @core, so anaconda can resolve the group from this one repo.
dnf -y -q install createrepo_c >/dev/null
base=https://repo.almalinux.org/almalinux/${rel}/BaseOS/x86_64/os
fallback=https://vault.almalinux.org/${rel}/BaseOS/x86_64/os
for url in "${base}" "${fallback}"; do
    if curl -fsSL "${url}/repodata/repomd.xml" -o /tmp/repomd.xml; then break; fi
done
comps=$(python3 - <<'PY'
import re
x = open("/tmp/repomd.xml", encoding="utf-8").read()
m = re.search(r'<data type="group">.*?<location href="([^"]+)"', x, re.S)
print(m.group(1) if m else "")
PY
)
[ -n "${comps}" ] || { echo "BaseOS repomd.xml names no comps file" >&2; exit 1; }
curl -fsSL "${url}/${comps}" -o "/tmp/$(basename "${comps}")"
case "${comps}" in
    *.xz) xz -dc "/tmp/$(basename "${comps}")" > /tmp/comps.xml ;;
    *.gz) gzip -dc "/tmp/$(basename "${comps}")" > /tmp/comps.xml ;;
    *.zst) zstd -dc "/tmp/$(basename "${comps}")" > /tmp/comps.xml ;;
    *) cp "/tmp/$(basename "${comps}")" /tmp/comps.xml ;;
esac
createrepo_c -q -g /tmp/comps.xml /out
INNER
fetch_script="${fetch_script//__RELEASE__/${release}}"
fetch_script="${fetch_script//__KEY__/${key}}"

# Runs inside the second container, with --network none. The repo is the only source.
IFS= read -r -d '' dryrun_script <<'INNER' || true
set -uo pipefail
rel=__RELEASE__
mkdir -p /tmp/empty-repos /tmp/root2
mapfile -t specs < <(grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' /in/packages.txt)
# --assumeno resolves the whole transaction, then stops, so exit 1 with "Operation aborted"
# is the good result. Any other text means it could not resolve.
# gpgcheck is off here only: the files were checked with rpmkeys before the repo was made.
out=$(dnf -y --assumeno --installroot /tmp/root2 --releasever "${rel}" \
    --setopt=reposdir=/tmp/empty-repos --setopt=install_weak_deps=False \
    --setopt=pilot.gpgcheck=0 --repofrompath pilot,file:///out --repo pilot \
    install "${specs[@]}" 2>&1)
printf '%s\n' "${out}" | tail -n 25
if printf '%s\n' "${out}" | grep -q 'Operation aborted' \
   && printf '%s\n' "${out}" | grep -q 'Transaction Summary' \
   && ! printf '%s\n' "${out}" | grep -qiE 'no match for|problem|nothing provides|conflicting requests'; then
    echo "dry-run: ok"
else
    echo "dry-run: FAILED. The repo alone does not resolve the package list." >&2
    exit 1
fi
INNER
dryrun_script="${dryrun_script//__RELEASE__/${release}}"

build() {
    local image="" publish=1
    while [ $# -gt 0 ]; do
        case "$1" in
            --image) image="${2:?--image needs a reference}"; shift 2 ;;
            --no-publish) publish=0; shift ;;
            *) usage ;;
        esac
    done
    [ -f "${list}" ] || { echo "missing ${list}" >&2; exit 1; }
    [ -n "${image}" ] || image="$(resolve_image)"
    echo "image: ${image}"

    # No cache: each build starts empty, so a rebuild equals the first build.
    rm_tree "${stage}"
    mkdir -p "${stage}"

    # Container 1 has the network; it writes only to the stage folder.
    podman run --rm -v "${list}:/in/packages.txt:ro,Z" -v "${stage}:/out:Z" \
        "${image}" bash -c "${fetch_script}"

    # Container 2 has no network and sees the repo read-only.
    podman run --rm --network none -v "${list}:/in/packages.txt:ro,Z" -v "${stage}:/out:ro,Z" \
        "${image}" bash -c "${dryrun_script}"

    echo "size: $(du -sm "${stage}" | cut -f1) MB"

    if [ "${publish}" = 0 ]; then
        echo "not published (--no-publish). Staged in ${stage}"
        return 0
    fi

    # Copy from scratch rather than mount the web path with :Z, which would label the
    # files with a type httpd can't read. restorecon sets the web root's own label.
    sudo install -d -m 0755 "$(dirname "${web_repo}")"
    sudo rsync -a --delete --chown=root:root --chmod=D0755,F0644 "${stage}/" "${web_repo}/"
    sudo restorecon -R "${web_repo}"
    echo "published: ${http_base}/pilot01-install/"
    echo "Run '$0 remove' as soon as the pilot is up."
}

remove() {
    sudo rm -rf "${web_repo}"
    sudo rm -f "${web_ks}"
    rm_tree "${stage}"
    local rc=0 code url
    for url in "${http_base}/pilot01-install/repodata/repomd.xml" "${http_base}/tgta-pilot01.ks"; do
        code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "${url}" || true)
        echo "${code} ${url}"
        [ "${code}" = 404 ] || rc=1
    done
    if [ "${rc}" = 0 ]; then echo "removed: both URLs return 404"; else echo "NOT removed: a URL still answers" >&2; fi
    return "${rc}"
}

case "${1:-}" in
    build) shift; build "$@" ;;
    remove) shift; [ $# -eq 0 ] || usage; remove ;;
    *) usage ;;
esac
