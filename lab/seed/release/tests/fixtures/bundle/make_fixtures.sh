#!/bin/bash
# Builds the bundle tests' fixtures (P1-F6-S2, #154). Run it once, on a host with podman and
# network, and commit what it writes beside itself:
#   bash lab/seed/release/tests/fixtures/bundle/make_fixtures.sh
# The RPMs are built in a throwaway container from the same base image as release-tools, with
# rpm-build installed there. Nothing is added to the job image: rpm-build is never in it.
# Files written:
#   pkg-a-1.0-1.noarch.rpm   requires pkg-b
#   pkg-b-1.0-1.noarch.rpm
#   pkg-c-1.0-1.noarch.rpm   requires missing-dep, which no fixture provides
#   almalinux-release-10.3-1.noarch.rpm   closure tests put it in a root with
#                            `rpm --root R -i --justdb --nodeps`, so baseline_releasever works
#   modules.yaml             a tiny modulemd document, for the modules test
#   catalog-grype.yaml       a catalog entry for grype. It is here, not in tests/fixtures/catalog/,
#                            so the existing counts don't change. A test adds it to a temp copy.
# Every RPM is under 10 KB. The build time is pinned, so a rerun gives the same package contents.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HERE}
# Same base as the release-tools image: its FROM line, by digest.
BASE=$(sed -n 's/^FROM //p' "$HERE/../../../../../images/release-tools/Containerfile")
[ -n "$BASE" ] || { echo "no FROM line in the release-tools Containerfile" >&2; exit 1; }
mkdir -p "$OUT"

# Git Bash on Windows needs MSYS_NO_PATHCONV and a Windows path for the mount; elsewhere pwd -W is absent.
MNT=$(cd "$OUT" && { pwd -W 2>/dev/null || pwd; })
MSYS_NO_PATHCONV=1 podman run --rm -v "$MNT:/out:Z" "$BASE" bash -ec '
dnf -y install --setopt=install_weak_deps=False rpm-build >/dev/null
export SOURCE_DATE_EPOCH=1788000000
B=/tmp/rpmbuild
mkdir -p $B/SPECS

# spec NAME VERSION [REQUIRES]: one tiny noarch package with one small file.
spec() {
  local name=$1 version=$2 requires=${3:-}
  {
    echo "Name: $name"
    echo "Version: $version"
    echo "Release: 1"
    echo "Summary: Test fixture $name"
    echo "License: MIT"
    echo "BuildArch: noarch"
    [ -z "$requires" ] || echo "Requires: $requires"
    echo "%description"
    echo "A test fixture for the bundle build. It holds one small file."
    echo "%install"
    echo "mkdir -p %{buildroot}%{_datadir}/$name"
    echo "echo $name > %{buildroot}%{_datadir}/$name/id"
    echo "%files"
    echo "%{_datadir}/$name/id"
  } > $B/SPECS/$name.spec
}
spec pkg-a 1.0 pkg-b
spec pkg-b 1.0
spec pkg-c 1.0 missing-dep
spec almalinux-release 10.3
for s in $B/SPECS/*.spec; do
  rpmbuild -bb --quiet --define "_topdir $B" --define "_buildhost fixtures.invalid" \
    --define "use_source_date_epoch_as_buildtime 1" --define "clamp_mtime_to_source_date_epoch 1" \
    --define "source_date_epoch_from_changelog 0" "$s"
done
cp $B/RPMS/noarch/*.rpm /out/
chmod 0644 /out/*.rpm
'

cat > "$OUT/modules.yaml" <<'EOF'
---
document: modulemd
version: 2
data:
  name: fixture
  stream: "1.0"
  version: 1
  context: 00000000
  arch: noarch
  summary: A tiny module for the bundle tests
  description: >-
    Holds pkg-a and pkg-b. The bundle build copies this file unchanged and never reads inside it.
  license:
    module:
      - MIT
  artifacts:
    rpms:
      - pkg-a-0:1.0-1.noarch
      - pkg-b-0:1.0-1.noarch
...
EOF

cat > "$OUT/catalog-grype.yaml" <<'EOF'
# Cut down from catalog/entries/grype.yaml (notes left out).
id: grype
description: "Grype vulnerability scanner, linux amd64 release archive (the vetting enclave's scanner)"
ecosystem: raw
license: Apache-2.0
support_end: 2027-05-21
owner: supply-chain
size_bytes: 32723797
source:
  url: https://github.com/anchore/grype/releases/download/v0.122.1/grype_0.122.1_linux_amd64.tar.gz
  checksums_url: https://github.com/anchore/grype/releases/download/v0.122.1/grype_0.122.1_checksums.txt
  checksums_bundle_url: https://github.com/anchore/grype/releases/download/v0.122.1/grype_0.122.1_checksums.txt.sigstore.json
verification:
  method: sha256
  sha256: f1ba7e2917ee1395618de20a98da0aa7c0fb1788927797651047c50502a37538
  identity: https://github.com/anchore/grype/.github/workflows/release.yaml@refs/heads/main
  issuer: https://token.actions.githubusercontent.com
EOF
ls -l "$OUT"
