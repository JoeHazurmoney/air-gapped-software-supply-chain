#!/bin/bash
# Makes pkg-d-1.0-1.noarch.rpm, one fixture of the import station's closure tests (P1-F7-S2, #159).
# It was run once, and the output is committed. Run it again only to change the fixture:
#   bash lab/import-station/tests/fixtures/make_provider_rpm.sh [out dir]
# It needs podman and network (rpm-build is installed in a throwaway container, never in an image).
# pkg-d provides `missing-dep`, the capability that pkg-c (repo-open) requires and no repo provides.
# The real-dnf test puts pkg-d into a copy of the base's rpm database with
# `rpm --root R -i --justdb --nodeps`, so the baseline holds the capability and the repos do not.
# It is built from the same base as the release fixtures, with the build time pinned.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HERE}
BASE=$(sed -n 's/^FROM //p' "$HERE/../../../images/release-tools/Containerfile")
[ -n "$BASE" ] || { echo "no FROM line in the release-tools Containerfile" >&2; exit 1; }
mkdir -p "$OUT"
MNT=$(cd "$OUT" && { pwd -W 2>/dev/null || pwd; })
MSYS_NO_PATHCONV=1 podman run --rm -v "$MNT:/out:Z" "$BASE" bash -ec '
dnf -y install --setopt=install_weak_deps=False rpm-build >/dev/null
export SOURCE_DATE_EPOCH=1788000000
B=/tmp/rpmbuild
mkdir -p $B/SPECS
cat > $B/SPECS/pkg-d.spec <<SPEC
Name: pkg-d
Version: 1.0
Release: 1
Summary: Test fixture pkg-d
License: MIT
BuildArch: noarch
Provides: missing-dep
%description
A test fixture for the import station. It provides missing-dep and holds one small file.
%install
mkdir -p %{buildroot}%{_datadir}/pkg-d
echo pkg-d > %{buildroot}%{_datadir}/pkg-d/id
%files
%{_datadir}/pkg-d/id
SPEC
rpmbuild -bb --quiet --define "_topdir $B" --define "_buildhost fixtures.invalid" \
  --define "use_source_date_epoch_as_buildtime 1" --define "clamp_mtime_to_source_date_epoch 1" \
  --define "source_date_epoch_from_changelog 0" $B/SPECS/pkg-d.spec
cp $B/RPMS/noarch/pkg-d-1.0-1.noarch.rpm /out/
chmod 0644 /out/pkg-d-1.0-1.noarch.rpm
'
ls -l "$OUT/pkg-d-1.0-1.noarch.rpm"
