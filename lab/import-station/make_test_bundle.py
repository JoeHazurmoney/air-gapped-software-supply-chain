"""Make a small test media in the bundle format (story P1-F7-S2, #159).

    make_test_bundle.py <dir> [--fixtures <dir>] [--alter <relpath>] [--open-repo] [--extra <alg>[,<alg>]]

`<dir>` becomes a whole media root. `<dir>/MEDIA-ID` says `m2`, and `<dir>/target-a-2000.01-1/` is a
bundle in the layout the release build writes (P1-F6-S2). That name is one no real bundle uses.
The bundle holds:
- one repo, `repos/test-rpm/`, copied from `<fixtures>/repo-closed` (its `repodata/` and its packages),
  its key at `raw/gpg-keys/test-rpm.asc` (from `<fixtures>/test-key.asc`), and one raw file, `raw/test-raw/x.txt`;
- one OCI archive, `images/test-oci/<digest16>.oci-archive.tar`, and one Docker v2 archive,
  `images/test-docker/<digest16>.dir.tar`. Each image has one layer;
- `resolved.yaml` (the lock), `bundle-manifest.json`, `vetting/`, `proofs/`, `BUNDLE.md`, `BUNDLE.html`
  and `BUNDLE-MANIFEST`.

As in a real bundle, `bundle-manifest.json` lists only the lock's items (the packages, the key, the raw
file and the images). `repodata/`, `vetting/`, `proofs/`, `resolved.yaml`, `bundle-manifest.json`,
`BUNDLE.md` and `BUNDLE.html` are in `BUNDLE-MANIFEST` alone.

`--fixtures` defaults to `tests/fixtures` beside this file. `--open-repo` copies `repo-open` instead,
a repo with a package whose dependency is missing, so the closure check fails.
`--alter <relpath>` changes one byte of that file after `BUNDLE-MANIFEST` is written, as a bad transfer would.
`--extra sha384` (or `sha512`) also writes `BUNDLE-MANIFEST.<alg>`, as the release build does (P2-F9-S1 R8): a
`<alg>sum` list, sorted, that names every file but the `BUNDLE-MANIFEST*` files at the root. `BUNDLE-MANIFEST`
then lists it. Repeat the option, or give a comma list, for both.

`build`, `sign` and `write_image` are public so the unit tests can make variants. Python 3.12, standard
library plus PyYAML.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile

import yaml

MEDIA_ID = "m2"
NAME = "target-a-2000.01-1"
RPM_CATALOG = "test-rpm"
RAW_CATALOG = "test-raw"
DEFAULT_IMAGES = (
    {"catalog": "test-oci", "ref": "v1.0.0", "version": "v1.0.0", "form": "oci"},
    {"catalog": "test-docker", "ref": "v2.0.0", "version": "v2.0.0", "form": "docker-v2"},
)
SUMS_NAME = "BUNDLE-MANIFEST"
EXTRA_ALGS = ("sha384", "sha512")
_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FIXTURES = os.path.join(_HERE, "tests", "fixtures")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def _tar_bytes(members):
    """A tar of `(name, bytes)` members with fixed times, so the same input gives the same bytes."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _json(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def write_image(path, form, seed):
    """Write a one-layer image archive at `path` and return its digest (`sha256:<hex>`).

    `form` is `oci` (an OCI layout tar) or `docker-v2` (a tar of a skopeo `dir:` copy). `seed` makes
    the layer, so a different seed gives a different digest.
    """
    layer_tar = _tar_bytes([("seed.txt", seed.encode("utf-8"))])
    layer = gzip.compress(layer_tar, mtime=0)
    config = _json({"architecture": "amd64", "os": "linux", "config": {},
                    "rootfs": {"type": "layers", "diff_ids": ["sha256:" + _sha(layer_tar)]}})
    if form == "oci":
        kinds = ("application/vnd.oci.image.manifest.v1+json", "application/vnd.oci.image.config.v1+json",
                 "application/vnd.oci.image.layer.v1.tar+gzip")
    else:
        kinds = ("application/vnd.docker.distribution.manifest.v2+json",
                 "application/vnd.docker.container.image.v1+json",
                 "application/vnd.docker.image.rootfs.diff.tar.gzip")
    manifest = _json({"schemaVersion": 2, "mediaType": kinds[0],
                      "config": {"mediaType": kinds[1], "digest": "sha256:" + _sha(config), "size": len(config)},
                      "layers": [{"mediaType": kinds[2], "digest": "sha256:" + _sha(layer), "size": len(layer)}]})
    digest = "sha256:" + _sha(manifest)
    if form == "oci":
        members = [("oci-layout", _json({"imageLayoutVersion": "1.0.0"})),
                   ("index.json", _json({"schemaVersion": 2, "manifests": [
                       {"mediaType": kinds[0], "digest": digest, "size": len(manifest)}]})),
                   ("blobs/sha256/" + _sha(manifest), manifest),
                   ("blobs/sha256/" + _sha(config), config),
                   ("blobs/sha256/" + _sha(layer), layer)]
    else:
        members = [("manifest.json", manifest), ("version", b"Directory Transport Version: 1.1\n"),
                   (_sha(config), config), (_sha(layer), layer)]
    _write(path, _tar_bytes(members))
    return digest


def _lines(root, skip):
    """`(path, bytes)` for every file under `root` whose path `skip` does not name, sorted by path."""
    found = []
    for folder, _dirs, names in os.walk(root):
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            if not skip(rel):
                with open(os.path.join(folder, name), "rb") as fh:
                    found.append((rel, fh.read()))
    return sorted(found)


def sign(root, extra=()):
    """Write `BUNDLE-MANIFEST` in `root`: `<hex>  <path>` for every file but itself, sorted by path.

    `extra` names the extra lists to write first, `sha384` or `sha512`. Each is `BUNDLE-MANIFEST.<alg>`,
    in the release build's shape: it leaves out every `BUNDLE-MANIFEST*` file at the root, so the SHA-256
    list can then name it. An extra list already on disk and not named in `extra` is left as it is.
    """
    for alg in extra:
        if alg not in EXTRA_ALGS:
            raise ValueError("unknown extra digest %r (use one of %s)" % (alg, ", ".join(EXTRA_ALGS)))
        files = _lines(root, lambda rel: rel == SUMS_NAME or rel.startswith(SUMS_NAME + "."))
        text = "".join("%s  %s\n" % (hashlib.new(alg, data).hexdigest(), rel) for rel, data in files)
        with open(os.path.join(root, SUMS_NAME + "." + alg), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    text = "".join("%s  %s\n" % (_sha(data), rel) for rel, data in _lines(root, lambda rel: rel == SUMS_NAME))
    with open(os.path.join(root, SUMS_NAME), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _file_row(root, rel, catalog, record_for):
    with open(os.path.join(root, *rel.split("/")), "rb") as fh:
        data = fh.read()
    row = {"catalog": catalog, "bundle_path": rel, "sha256": _sha(data), "size": len(data)}
    if record_for:
        record = "vetting/%s.json" % _sha(rel.encode("utf-8"))
        _write(os.path.join(root, *record.split("/")), _json({"path": rel, "sha256": row["sha256"],
                                                              "verdict": "approved"}))
        row["record"] = record
    return row


def build(dest, fixtures=None, alter=None, open_repo=False, images=None, name=NAME, extra=()):
    """Make the media at `dest` and return the bundle folder's path.

    `images` is a list of `{"catalog", "ref", "version", "form"}`. `version` may be None. `form` is
    `oci` or `docker-v2`. The default is `DEFAULT_IMAGES`. `extra` is a list of extra digest lists to write,
    `sha384` and `sha512` (see `sign`).
    """
    fixtures = fixtures or DEFAULT_FIXTURES
    images = [dict(i) for i in (DEFAULT_IMAGES if images is None else images)]
    root = os.path.join(dest, name)
    os.makedirs(root)
    _write(os.path.join(dest, "MEDIA-ID"), MEDIA_ID + "\n")

    repo_src = os.path.join(fixtures, "repo-open" if open_repo else "repo-closed")
    shutil.copytree(repo_src, os.path.join(root, "repos", RPM_CATALOG))
    os.makedirs(os.path.join(root, "raw", "gpg-keys"))
    shutil.copyfile(os.path.join(fixtures, "test-key.asc"), os.path.join(root, "raw", "gpg-keys", RPM_CATALOG + ".asc"))
    _write(os.path.join(root, "raw", RAW_CATALOG, "x.txt"), "a raw file for the test bundle\n")

    rows = []  # the lock's items, for bundle-manifest.json
    packages = os.path.join(root, "repos", RPM_CATALOG, "Packages")
    for fname in sorted(os.listdir(packages)) if os.path.isdir(packages) else []:
        rows.append(_file_row(root, "repos/%s/Packages/%s" % (RPM_CATALOG, fname), RPM_CATALOG, True))
    rows.append(_file_row(root, "raw/gpg-keys/%s.asc" % RPM_CATALOG, RPM_CATALOG, False))
    rows.append(_file_row(root, "raw/%s/x.txt" % RAW_CATALOG, RAW_CATALOG, True))

    entries = {RPM_CATALOG: {"catalog": RPM_CATALOG, "ecosystem": "rpm", "mode": "channel", "state": "current"},
               RAW_CATALOG: {"catalog": RAW_CATALOG, "ecosystem": "raw", "mode": "pinned", "pinned": "1",
                             "state": "current"}}
    for index, image in enumerate(images):
        catalog, form = image["catalog"], image["form"]
        suffix = "oci-archive.tar" if form == "oci" else "dir.tar"
        tmp = os.path.join(dest, "_image.tmp")  # outside the bundle, so it never lands in the tree
        digest = write_image(tmp, form, "%s-%d-%s" % (catalog, index, image["ref"]))
        rel = "images/%s/%s.%s" % (catalog, digest[7:23], suffix)
        os.makedirs(os.path.join(root, "images", catalog), exist_ok=True)
        os.replace(tmp, os.path.join(root, *rel.split("/")))
        row = _file_row(root, rel, catalog, True)
        row["store_name"] = "%s:%s" % (catalog, image["ref"])
        rows.append(row)
        entry = entries.setdefault(catalog, {"catalog": catalog, "ecosystem": "oci", "mode": "channel",
                                             "state": "current", "images": []})
        entry["images"].append({"ref": image["ref"], "version": image["version"], "platform": "linux/amd64",
                                "digest": digest})

    lock_bytes = yaml.safe_dump(
        {"schema_version": 1, "system": "target-a", "manifest_sha256": "0" * 64, "catalog_commit": "c" * 40,
         "approved_index_commit": "a" * 40, "entries": list(entries.values())},
        sort_keys=False).encode("utf-8")
    _write(os.path.join(root, "resolved.yaml"), lock_bytes)

    _write(os.path.join(root, "proofs", "dnf-read-%s.txt" % RPM_CATALOG), "dnf read the repo: ok\n")
    by_catalog = {c: [] for c in entries}
    for row in rows:
        by_catalog[row["catalog"]].append({k: v for k, v in row.items() if k != "catalog"})
    manifest = {
        "schema_version": 1,
        "bundle": {"name": name, "target": "target-a", "created": "2000-01-01T00:00:00Z"},
        "source": {"lock_commit": "b" * 40, "lock_sha256": _sha(lock_bytes), "system": "target-a",
                   "manifest_sha256": "0" * 64, "catalog_commit": "c" * 40, "approved_index_commit": "a" * 40},
        "entries": [{"catalog": c, "mode": e["mode"], "version": e.get("pinned"), "state": e["state"],
                     "files": sorted(by_catalog[c], key=lambda f: f["bundle_path"])} for c, e in entries.items()],
        "proofs": [{"name": "dnf-read-%s" % RPM_CATALOG, "result": "pass",
                    "file": "proofs/dnf-read-%s.txt" % RPM_CATALOG}],
        "tools": {"createrepo_c": "0", "dnf": "0", "skopeo": "0"},
        "totals": {"files": len(rows), "bytes": sum(r["size"] for r in rows)},
    }
    _write(os.path.join(root, "bundle-manifest.json"), json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    _write(os.path.join(root, "BUNDLE.md"), "# Bundle %s\n\nA test bundle.\n" % name)
    _write(os.path.join(root, "BUNDLE.html"), "<!DOCTYPE html><title>Bundle %s</title>\n" % name)
    sign(root, extra)

    if alter:
        path = os.path.join(root, *alter.split("/"))
        with open(path, "r+b") as fh:
            first = fh.read(1)
            if not first:
                raise ValueError("%s is empty, so no byte can change" % alter)
            fh.seek(0)
            fh.write(bytes([first[0] ^ 0x01]))
    return root


def main(argv=None):
    parser = argparse.ArgumentParser(description="Make a small test media in the bundle format.")
    parser.add_argument("dir", help="the media root to make (it must be empty or new)")
    parser.add_argument("--fixtures", default=DEFAULT_FIXTURES, help="the fixtures folder")
    parser.add_argument("--alter", metavar="RELPATH", help="change one byte of this file after signing")
    parser.add_argument("--open-repo", action="store_true", help="use repo-open, whose dependency is missing")
    parser.add_argument("--extra", action="append", default=[], metavar="ALG",
                        help="also write BUNDLE-MANIFEST.<alg>: sha384 or sha512. Repeat it or give a comma list")
    args = parser.parse_args(argv)
    extra = []
    for item in args.extra:
        for alg in item.split(","):
            if alg not in EXTRA_ALGS:
                parser.error("--extra takes %s, not %r" % (" or ".join(EXTRA_ALGS), alg))
            if alg not in extra:
                extra.append(alg)
    print(build(args.dir, fixtures=args.fixtures, alter=args.alter, open_repo=args.open_repo, extra=extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
