# Content sizing

Generated 2026-12-04 13:23 UTC by `catalog/sizing/measure.py` from [candidates.yaml](sizing/candidates.yaml) (story P1-F1-S0).
Sizes come from repository metadata, registry manifests and HTTP `HEAD`. The `ocp` rows come from
an oc-mirror dry run and skopeo, which need a Red Hat pull secret.
Non-RPM rows keep their last measured values when `--rpm-only` is used; this line says when each was measured.
Last measured (UTC): oci 2026-12-04, ocp 2026-11-28, raw 2026-11-28, rpm 2026-12-04.
RPM closures are resolved against the rpm database of the baseline images `quay.io/almalinuxorg/almalinux-bootc:10.3-20261117@sha256:c9cf2e865a24db3294e4983d4041af7436a55a2561a3bafa5b54c8bd01443cb8` (462 packages) and `quay.io/almalinuxorg/almalinux-bootc:10.3-20261121@sha256:6e00fd0ff19e29f132045c75bffad11972ac4000342006d00aedf02554ce8cb2` (462 packages), and the closure carried is the union of them.
dnf lists what an image lacks or has too old. A package the image has at a new enough version
is not counted, except the entry's own picks, which are always counted. A package it has at an
older version is counted. Targets start from the older build and upgrade to the newer, so a bundle must carry both closures.
A pin's dependencies float to the repo's newest build on the day the measure runs.
Sizes are compressed (what crosses and what is stored).
A raw file at a fixed address skips the sizing run, because `pin_raw.py` measures the real file (see [ADDING.md](ADDING.md)).

## Summary

| | Size |
|---|---|
| Active set, one full drop | **10.02 GiB** (9.72 GiB measured, 305.6 MiB estimated) |
| Drop budget | 25 GiB: **within budget** |
| On disk across the lab (x4 copies) | about 40.08 GiB, plus VM disks |

## Entries

| Entry | Ecosystem | Active | Size | Method | Detail |
|---|---|---|---|---|---|
| `almalinux-10-baseos` | rpm | yes | 0.3 MiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 2 packages (0 older builds for the advisory pair) |
| `almalinux-10-appstream` | rpm | yes | 1.4 MiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 7 packages (3 older builds for the advisory pair) |
| `almalinux-10-crb` | rpm | yes | 0.2 MiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 1 packages (0 older builds for the advisory pair) |
| `epel-10` | rpm | yes | 2.4 MiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 4 packages (0 older builds for the advisory pair) |
| `gitlab-ee-rpm` | rpm | yes | 1.05 GiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 67 packages (0 older builds for the advisory pair) |
| `gitlab-runner-rpm` | rpm | yes | 573.7 MiB | dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize | 67 packages (0 older builds for the advisory pair) |
| `almalinux-10-baseos-snapshot` | rpm | **off** | 4.10 GiB | primary.xml package sizes (every package listed) | 1121 packages in https://repo.almalinux.org/almalinux/10.3/BaseOS/x86_64/os/ (repomd revision 1795696728) |
| `epel-10-full-reposync` | rpm | **off** | 24.16 GiB | repoquery --showduplicates (all versions) | 16112 packages in epel |
| `gitlab-ee-image` | oci | yes | 1.44 GiB | skopeo inspect (linux/amd64), shared layers counted once | gitlab-ee:19.6.2-ee.0 1,470 MiB |
| `gitlab-runner-image` | oci | yes | 114.9 MiB | skopeo inspect (linux/amd64), shared layers counted once | gitlab-runner:v19.6.1 115 MiB |
| `almalinux-bootc-10.3` | oci | yes | 1.15 GiB | skopeo inspect (linux/amd64), shared layers counted once | almalinux-bootc:10.3-20261117 855 MiB; almalinux-bootc:10.3-20261121 855 MiB |
| `renovate-image` | oci | yes | 428.5 MiB | skopeo inspect (linux/amd64), shared layers counted once | renovate:44.256.0 429 MiB |
| `syft` | raw | yes | 30.0 MiB | HTTP HEAD Content-Length | syft_1.57.2_linux_amd64.tar.gz |
| `grype` | raw | yes | 31.2 MiB | HTTP HEAD Content-Length | grype_0.122.1_linux_amd64.tar.gz |
| `trivy` | raw | yes | 50.3 MiB | catalog entry size_bytes | trivy_0.76.2_Linux-64bit.tar.gz |
| `grype-db` | raw | yes | 198.0 MiB | estimate | estimate: vulnerability-db_v6 archive, 207,137,785 bytes on 2026-11-22 |
| `ansible-community-general` | raw | yes | 2.6 MiB | Galaxy API (published size) | community-general-14.0.1.tar.gz sha256 816291784a33… |
| `oc-mirror-client` | raw | yes | 124.9 MiB | HTTP HEAD Content-Length | oc-mirror.rhel9.tar.gz |
| `clamav-db` | raw | yes | 107.6 MiB | estimate | estimate: main.cvd + daily.cvd + bytecode.cvd; fetched with ClamAV's cvdupdate at acquire time |
| `ocp-operators` | ocp | yes | 4.75 GiB | oc-mirror --v2 --dry-run + skopeo inspect | 4 images; unique blobs 1.842 GiB; operator index blobs 1,488.8 MiB, stored 3 times in the archive |
| `ocp-operators-docx-examples` | ocp | **off** | 12.00 GiB | estimate (disabled) | openshift-gitops-operator, kubevirt-hyperconverged |
| `ocp-release` | ocp | **off** | 15.00 GiB | estimate (disabled) | release 4.22.22 |

## Resolved RPM sets

The exact builds each active RPM entry resolves to today (input for the catalog, P1-F1-S2).

### `almalinux-10-baseos`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| jq | 1.7.1-13.el10_3 | x86_64 | baseos | 0.2 MiB |  |
| tree | 2.1.0-8.el10 | x86_64 | baseos | 0.1 MiB |  |

### `almalinux-10-appstream`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| almalinux-logos-httpd | 100.4-1.el10_2 | noarch | appstream | 0.0 MiB |  |
| nginx | 2:1.26.3-16.el10_3.3.alma.1 | x86_64 | appstream | 0.0 MiB |  |
| nginx | 2:1.26.3-16.el10_3.1.alma.3 | x86_64 | appstream | 0.0 MiB | before ALSA-2026:100744 |
| nginx-core | 2:1.26.3-16.el10_3.3.alma.1 | x86_64 | appstream | 0.6 MiB |  |
| nginx-core | 2:1.26.3-16.el10_3.1.alma.3 | x86_64 | appstream | 0.6 MiB | before ALSA-2026:100744 |
| nginx-filesystem | 2:1.26.3-16.el10_3.3.alma.1 | noarch | appstream | 0.0 MiB |  |
| nginx-filesystem | 2:1.26.3-16.el10_3.1.alma.3 | noarch | appstream | 0.0 MiB | before ALSA-2026:100744 |

### `almalinux-10-crb`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| libyaml-devel | 0.2.5-16.el10 | x86_64 | crb | 0.2 MiB |  |

### `epel-10`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| hwloc-libs | 2.11.1-4.el10 | x86_64 | baseos | 2.1 MiB |  |
| ocl-icd | 2.3.2-8.el10 | x86_64 | baseos | 0.1 MiB |  |
| htop | 3.3.0-5.el10_0 | x86_64 | epel | 0.2 MiB |  |
| ncdu | 1.22-1.el10_1 | x86_64 | epel | 0.1 MiB |  |

### `gitlab-ee-rpm`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| checkpolicy | 3.11-2.el10 | x86_64 | appstream | 0.4 MiB |  |
| perl-AutoLoader | 5.74-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-B | 1.89-515.el10_2 | x86_64 | appstream | 0.2 MiB |  |
| perl-Carp | 1.54-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Class-Struct | 0.68-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Data-Dumper | 2.189-512.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Digest | 1.20-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Digest-MD5 | 2.59-6.el10 | x86_64 | appstream | 0.0 MiB |  |
| perl-DynaLoader | 1.56-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-Encode | 4:3.21-511.el10 | x86_64 | appstream | 1.1 MiB |  |
| perl-Errno | 1.38-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-Exporter | 5.78-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Fcntl | 1.18-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-File-Basename | 2.86-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-File-Path | 2.18-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-File-Temp | 1:0.231.100-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-File-stat | 1.14-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-FileHandle | 2.05-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Getopt-Long | 1:2.58-3.el10 | noarch | appstream | 0.1 MiB |  |
| perl-Getopt-Std | 1.14-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-HTTP-Tiny | 0.088-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-IO | 1.55-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-IO-Socket-IP | 0.42-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-IO-Socket-SSL | 2.085-3.el10 | noarch | appstream | 0.2 MiB |  |
| perl-IPC-Open3 | 1.22-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-MIME-Base64 | 3.16-511.el10 | x86_64 | appstream | 0.0 MiB |  |
| perl-Mozilla-CA | 20231213-5.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Net-SSLeay | 1.94-9.el10 | x86_64 | appstream | 0.3 MiB |  |
| perl-POSIX | 2.20-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-PathTools | 3.91-512.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Pod-Escapes | 1:1.07-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Pod-Perldoc | 3.28.01-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-Pod-Simple | 1:3.45-511.el10 | noarch | appstream | 0.2 MiB |  |
| perl-Pod-Usage | 4:2.03-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Scalar-List-Utils | 5:1.63-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-SelectSaver | 1.02-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Socket | 4:2.038-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Storable | 1:3.32-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Symbol | 1.09-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Term-ANSIColor | 5.01-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Term-Cap | 1.18-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Text-ParseWords | 3.31-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Text-Tabs+Wrap | 2024.001-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Time-Local | 2:1.350-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-URI | 5.27-4.el10_3 | noarch | appstream | 0.1 MiB |  |
| perl-Unicode-Normalize | 1.32-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-base | 2.27-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-constant | 1.33-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-if | 0.61.000-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-interpreter | 4:5.40.2-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-libnet | 3.15-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-libs | 4:5.40.2-515.el10_2 | x86_64 | appstream | 2.4 MiB |  |
| perl-locale | 1.12-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-mro | 1.29-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-overload | 1.37-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-overloading | 0.02-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-parent | 1:0.241-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-podlators | 1:5.01-511.el10 | noarch | appstream | 0.1 MiB |  |
| perl-vars | 1.05-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| policycoreutils-python-utils | 3.11-1.el10 | noarch | appstream | 0.0 MiB |  |
| python3-audit | 4.2.1-3.el10 | x86_64 | appstream | 0.1 MiB |  |
| python3-distro | 1.9.0-5.el10 | noarch | appstream | 0.0 MiB |  |
| python3-libselinux | 3.11-2.el10 | x86_64 | appstream | 0.2 MiB |  |
| python3-libsemanage | 3.11-1.el10 | x86_64 | appstream | 0.1 MiB |  |
| python3-policycoreutils | 3.11-1.el10 | noarch | appstream | 2.1 MiB |  |
| python3-setools | 4.7.1-1.1.el10_3 | x86_64 | baseos | 0.8 MiB |  |
| gitlab-ee | 19.6.2-ee.0.el10 | x86_64 | gitlab-ee | 1.04 GiB |  |

### `gitlab-runner-rpm`

| Package | EVR | Arch | Repo | Size | Note |
|---|---|---|---|---|---|
| git | 2.52.0-1.el10 | x86_64 | appstream | 0.0 MiB |  |
| git-core | 2.52.0-1.el10 | x86_64 | appstream | 5.1 MiB |  |
| git-core-doc | 2.52.0-1.el10 | noarch | appstream | 2.9 MiB |  |
| perl-AutoLoader | 5.74-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-B | 1.89-515.el10_2 | x86_64 | appstream | 0.2 MiB |  |
| perl-Carp | 1.54-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Class-Struct | 0.68-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Data-Dumper | 2.189-512.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Digest | 1.20-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Digest-MD5 | 2.59-6.el10 | x86_64 | appstream | 0.0 MiB |  |
| perl-DynaLoader | 1.56-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-Encode | 4:3.21-511.el10 | x86_64 | appstream | 1.1 MiB |  |
| perl-Errno | 1.38-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-Error | 1:0.17029-18.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Exporter | 5.78-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Fcntl | 1.18-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-File-Basename | 2.86-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-File-Path | 2.18-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-File-Temp | 1:0.231.100-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-File-stat | 1.14-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-FileHandle | 2.05-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Getopt-Long | 1:2.58-3.el10 | noarch | appstream | 0.1 MiB |  |
| perl-Getopt-Std | 1.14-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Git | 2.52.0-1.el10 | noarch | appstream | 0.0 MiB |  |
| perl-HTTP-Tiny | 0.088-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-IO | 1.55-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-IO-Socket-IP | 0.42-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-IO-Socket-SSL | 2.085-3.el10 | noarch | appstream | 0.2 MiB |  |
| perl-IPC-Open3 | 1.22-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-MIME-Base64 | 3.16-511.el10 | x86_64 | appstream | 0.0 MiB |  |
| perl-Mozilla-CA | 20231213-5.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Net-SSLeay | 1.94-9.el10 | x86_64 | appstream | 0.3 MiB |  |
| perl-POSIX | 2.20-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-PathTools | 3.91-512.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Pod-Escapes | 1:1.07-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Pod-Perldoc | 3.28.01-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-Pod-Simple | 1:3.45-511.el10 | noarch | appstream | 0.2 MiB |  |
| perl-Pod-Usage | 4:2.03-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Scalar-List-Utils | 5:1.63-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-SelectSaver | 1.02-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Socket | 4:2.038-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Storable | 1:3.32-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-Symbol | 1.09-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-Term-ANSIColor | 5.01-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Term-Cap | 1.18-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-TermReadKey | 2.38-24.el10 | x86_64 | appstream | 0.0 MiB |  |
| perl-Text-ParseWords | 3.31-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Text-Tabs+Wrap | 2024.001-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-Time-Local | 2:1.350-511.el10 | noarch | appstream | 0.0 MiB |  |
| perl-URI | 5.27-4.el10_3 | noarch | appstream | 0.1 MiB |  |
| perl-Unicode-Normalize | 1.32-511.el10 | x86_64 | appstream | 0.1 MiB |  |
| perl-base | 2.27-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-constant | 1.33-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-if | 0.61.000-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-interpreter | 4:5.40.2-515.el10_2 | x86_64 | appstream | 0.1 MiB |  |
| perl-lib | 0.65-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-libnet | 3.15-512.el10 | noarch | appstream | 0.1 MiB |  |
| perl-libs | 4:5.40.2-515.el10_2 | x86_64 | appstream | 2.4 MiB |  |
| perl-locale | 1.12-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-mro | 1.29-515.el10_2 | x86_64 | appstream | 0.0 MiB |  |
| perl-overload | 1.37-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-overloading | 0.02-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| perl-parent | 1:0.241-512.el10 | noarch | appstream | 0.0 MiB |  |
| perl-podlators | 1:5.01-511.el10 | noarch | appstream | 0.1 MiB |  |
| perl-vars | 1.05-515.el10_2 | noarch | appstream | 0.0 MiB |  |
| gitlab-runner | 19.6.1-1 | x86_64 | gitlab-runner | 32.6 MiB |  |
| gitlab-runner-helper-images | 19.6.1-1 | noarch | gitlab-runner | 526.4 MiB |  |

## Images

| Image | Digest (as published) | linux/amd64 digest | Layers | Size | New layers |
|---|---|---|---|---|---|
| `docker.io/gitlab/gitlab-ee:19.6.2-ee.0` | `sha256:21a4d17cf032…` | `sha256:2ab3607fab50…` | 9 | 1.44 GiB | 1.44 GiB |
| `docker.io/gitlab/gitlab-runner:v19.6.1` | `sha256:d10e5671b9ab…` | `sha256:939239e4f7e0…` | 6 | 114.9 MiB | 114.9 MiB |
| `quay.io/almalinuxorg/almalinux-bootc:10.3-20261117` | `sha256:c9cf2e865a24…` | `sha256:32d6ada82776…` | 65 | 854.8 MiB | 854.8 MiB |
| `quay.io/almalinuxorg/almalinux-bootc:10.3-20261121` | `sha256:6e00fd0ff19e…` | `sha256:1dcb742af9ae…` | 65 | 855.2 MiB | 324.0 MiB |
| `ghcr.io/renovatebot/renovate:44.256.0` | `sha256:cc6ccdcfbb69…` | `sha256:662b94b29e59…` | 13 | 428.5 MiB | 428.5 MiB |

## OpenShift images

| Entry | Image | Digest |
|---|---|---|
| `ocp-operators` | `registry.redhat.io/compliance/openshift-file-integrity-rhel8-operator` | `sha256:ffbe68cc2b7266123019f1f68341908d40ad78a9a941e168b78d3933083ade1e` |
| `ocp-operators` | `registry.access.redhat.com/ubi10/ubi-minimal` | `sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753` |
| `ocp-operators` | `registry.redhat.io/compliance/openshift-file-integrity-operator-bundle` | `sha256:bafc11174a80529da7f954f1636d3b3f83e4de63c445210293b20eee04527a3b` |
| `ocp-operators` | `registry.redhat.io/redhat/redhat-operator-index` | `sha256:3fe5bd1af7d48416025234ad02f549b0e16e68032aa08d6a631cbbb1ee6662c3` |

## Re-running

On the PXE VM, not acquire01: `catalog/sizing/run.sh` builds the acquire-tools image,
copies the baseline image's rpm database, then runs this script. `run.sh --rpm-only` re-measures only the RPM entries.
