#!/bin/bash
# Makes the closure fixtures of the import station's tests (P1-F7-S2, #159). It was run once, and the
# output is committed. Run it again only to change the fixtures:
#   bash lab/import-station/tests/fixtures/make_fixtures.sh
# It needs podman and the release-tools image (set RT to its ref).
# What it makes, beside this file:
#   repo-closed/  Packages/pkg-a, pkg-b and repodata/. pkg-a requires pkg-b, and both are there.
#   repo-open/    Packages/pkg-c and repodata/. pkg-c requires missing-dep, which nothing provides.
#   test-key.asc  a public GPG key, for the tests' GPG-on option. It signs nothing.
# The RPMs are copied from lab/seed/release/tests/fixtures/bundle/ (made there by make_fixtures.sh with
# rpmbuild in a throwaway container). repodata/ is made here by createrepo_c from the release-tools image.
# The key is made in the throwaway container's own folder. Only the public half is copied out, and the
# private half goes with the container. No rpmbuild or createrepo_c goes in the import image or the base.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RPMS="$HERE/../../../seed/release/tests/fixtures/bundle"
RT=${RT:?set RT to the release-tools image ref}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/repo-closed/Packages" "$WORK/repo-open/Packages"
cp "$RPMS/pkg-a-1.0-1.noarch.rpm" "$RPMS/pkg-b-1.0-1.noarch.rpm" "$WORK/repo-closed/Packages/"
cp "$RPMS/pkg-c-1.0-1.noarch.rpm" "$WORK/repo-open/Packages/"
MNT=$(cd "$WORK" && { pwd -W 2>/dev/null || pwd; })
MSYS_NO_PATHCONV=1 podman run --rm -v "$MNT:/work:Z" "$RT" bash -ec '
cd /work
createrepo_c --quiet repo-closed
createrepo_c --quiet repo-open
export GNUPGHOME=$(mktemp -d)
chmod 700 "$GNUPGHOME"
gpg --batch --pinentry-mode loopback --passphrase "" \
    --quick-generate-key "Import station test key <test@invalid>" rsa2048 sign never
gpg --armor --export "Import station test key" > test-key.asc
chmod 0644 test-key.asc
find /work -type f -exec chmod 0644 {} +
'
rm -rf "$HERE/repo-closed" "$HERE/repo-open" "$HERE/test-key.asc"
cp -r "$WORK/repo-closed" "$WORK/repo-open" "$WORK/test-key.asc" "$HERE/"
ls -lR "$HERE/repo-closed" "$HERE/repo-open" "$HERE/test-key.asc"
