#!/usr/bin/env python3
"""Build a tiny synthetic drop in S5's layout (intake_drop_checks.yml).

Usage:
  make_test_drop.py <out_dir> <drop name> <case>
      Builds <out_dir>/<drop name>/ and prints the upload order, one path per
      line, relative to the drop folder. SHA256SUMS comes last, except for `late`.
  make_test_drop.py <out_dir> <drop name> catalog <bundle file> <commit>
      Builds the catalog kind: content/catalog/dmz-catalog-<commit12>.bundle (a copy of
      the bundle file), records/catalog/dmz-catalog.json (with catalog_commit set to
      <commit>, 40 hex) and SHA256SUMS. Prints the upload order, SHA256SUMS last.
  make_test_drop.py snapshot <nexus_url> <ca_file> <repository> [<repository> ...]
      Prints "<repository> <path> <sha256>" for every asset, sorted (the password
      is read from NEXUS_ADMIN_PASSWORD). The checks compare two snapshots.
  make_test_drop.py ages <nexus_url> <ca_file> <repository>
      Prints "<top-level name> <age in seconds of its newest file's blobCreated>" per name.
  make_test_drop.py bytes <nexus_url> <ca_file> <repository> [<repository> ...]
      Prints "<repository> <assets> <bytes>" per repository (the sum of each
      asset's fileSize), then "total <bytes>". Exit 1 if an asset has no fileSize.

Cases:
  good          a raw file, a one-layer OCI image with its evidence file (the pinned manifest), their
                records and SHA256SUMS
  byte-flipped  one byte of the raw file changed after hashing
  extra         a file that SHA256SUMS does not list
  missing       a listed file (the raw file) that the upload order leaves out
  late          a listed file that is uploaded after SHA256SUMS
  unsealed      no SHA256SUMS at all
  stray-evidence      a sealed drop with an evidence/ file that no record covers (UNCOVERED_FILE)
  evidence-mismatch   a sealed drop whose evidence record names a wrong digest (EVIDENCE_MISMATCH)
  digest-mismatch     a sealed drop whose raw record carries digests.sha384 with the last hex digit changed (DIGEST_MISMATCH)

The content carries the drop name, so every drop has its own hashes and its own
image digest. Python 3.12, standard library only.
"""
import base64
import gzip
import hashlib
import io
import json
import os
import re
import ssl
import sys
import tarfile
import urllib.parse
import urllib.request
from datetime import datetime, timezone

CASES = ("good", "byte-flipped", "extra", "missing", "late", "unsealed", "stray-evidence", "evidence-mismatch", "digest-mismatch")
CATALOG = "catalog"  # takes a bundle and a commit, so it is not in CASES
SUMS = "SHA256SUMS"
RAW_FILE = "content/raw/s2-test/hello.txt"
LATE_FILE = "content/raw/s2-test/late.txt"
EXTRA_FILE = "content/raw/s2-test/unlisted.txt"
STRAY_EVIDENCE = "evidence/oci/s2-test-stray--0123456789abcdef/cosign.pub"
PRODUCT_RAW = "s2-test"
PRODUCT_OCI = "s2-test-image"
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
CONFIG_TYPE = "application/vnd.oci.image.config.v1+json"
LAYER_TYPE = "application/vnd.oci.image.layer.v1.tar+gzip"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _put(root, rel, data):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _layer(drop):
    """(gzip bytes, sha256 of the uncompressed tar). Fixed times, so the same drop name gives the same bytes."""
    body = ("image layer of %s\n" % drop).encode("utf-8")
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo("hello.txt")
        info.size, info.mtime, info.mode = len(body), 0, 0o644
        tar.addfile(info, io.BytesIO(body))
    tar_bytes = raw.getvalue()
    gz = io.BytesIO()
    with gzip.GzipFile(fileobj=gz, mode="wb", mtime=0) as g:
        g.write(tar_bytes)
    return gz.getvalue(), _sha(tar_bytes)


def _record(ecosystem, product, drop_path, **more):
    rec = {
        "schema_version": 1,
        "ecosystem": ecosystem,
        "product_id": product,
        "source_url": "https://example.invalid/s2-test/%s" % product,
        "acquired_at": "2026-11-23T00:00:00Z",
        "verification": {"method": "sha256", "result": "ok"},
        "tool": "make_test_drop.py",
        "catalog_commit": "0" * 40,
        "drop_path": drop_path,
    }
    rec.update(more)
    return rec


def _evidence_record(oci_rec, data, drop_path, **more):
    """The record of one evidence file, in the shape bin/evidence.py writes for an oci image."""
    rec = _record("evidence", oci_rec["product_id"], drop_path, digest="sha256:" + _sha(data), size_bytes=len(data),
                  evidence_for="oci", evidence_role="index-manifest")
    rec.update(more)
    return rec


def _wrong_sha384(data):
    """The SHA-384 of data in lowercase hex, with its last digit changed."""
    good = hashlib.sha384(data).hexdigest()
    return good[:-1] + "%x" % (int(good[-1], 16) ^ 1)


def _build_files(root, drop, evidence_digest=None, wrong_sha384=False):
    """Write the good drop's files (no SHA256SUMS). With evidence_digest, the evidence record
    names that digest instead of the file's own. With wrong_sha384, the raw record also carries
    digests.sha384 with its last digit changed. Returns the evidence file's path."""
    hello = ("hello from %s\n" % drop).encode("utf-8")
    _put(root, RAW_FILE, hello)
    more = {"digests": {"sha384": _wrong_sha384(hello)}} if wrong_sha384 else {}
    _put(root, "records/raw/%s--hello.txt.json" % PRODUCT_RAW,
         _json(_record("raw", PRODUCT_RAW, RAW_FILE, digest="sha256:" + _sha(hello), **more)))

    layer, diff_id = _layer(drop)
    config = _json({"architecture": "amd64", "os": "linux",
                    "config": {"Labels": {"org.s2-test.drop": drop}},
                    "rootfs": {"type": "layers", "diff_ids": ["sha256:" + diff_id]},
                    "history": [{"created_by": "make_test_drop.py"}]})
    manifest = _json({"schemaVersion": 2, "mediaType": MANIFEST_TYPE,
                      "config": {"mediaType": CONFIG_TYPE, "digest": "sha256:" + _sha(config), "size": len(config)},
                      "layers": [{"mediaType": LAYER_TYPE, "digest": "sha256:" + _sha(layer), "size": len(layer)}]})
    mdigest = _sha(manifest)
    folder = "content/oci/%s--%s" % (PRODUCT_OCI, mdigest[:16])
    _put(root, folder + "/oci-layout", _json({"imageLayoutVersion": "1.0.0"}))
    _put(root, folder + "/index.json", _json({
        "schemaVersion": 2,
        "manifests": [{"mediaType": MANIFEST_TYPE, "digest": "sha256:" + mdigest, "size": len(manifest),
                       "annotations": {"org.opencontainers.image.ref.name": mdigest[:12] + "-linux-amd64"}}]}))
    for blob in (config, layer, manifest):
        _put(root, "%s/blobs/sha256/%s" % (folder, _sha(blob)), blob)
    _put(root, "records/oci/%s--%s.json" % (PRODUCT_OCI, mdigest[:16]),
         _json(_record("oci", PRODUCT_OCI, folder, digest="sha256:" + mdigest,
                       content=[{"platform": "linux/amd64", "digest": "sha256:" + mdigest, "size_bytes": len(manifest)}])))
    # The vendor file the image was checked against: the manifest, as the DMZ fetched it.
    ev_path = "evidence/oci/%s--%s/index-manifest.json" % (PRODUCT_OCI, mdigest[:16])
    _put(root, ev_path, manifest)
    rec = _evidence_record({"product_id": PRODUCT_OCI}, manifest, ev_path)
    if evidence_digest:
        rec["digest"] = evidence_digest
    _put(root, "records/oci/%s--%s--index-manifest.json" % (PRODUCT_OCI, mdigest[:16]), _json(rec))
    return ev_path


def _all_files(root):
    out = []
    for dirpath, _dirs, names in os.walk(root):
        for n in names:
            out.append(os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/"))
    return sorted(out)


def _catalog_record(bundle_rel, data, commit):
    """The acquisition record of the DMZ catalog bundle, in the shape acquire_catalog.py writes."""
    tool = {"name": "git", "version": "2.47.0"}
    return {
        "schema_version": 1,
        "product_id": "dmz-catalog",
        "ecosystem": "catalog",
        "source_url": "https://dmz-git01.example.invalid/supply-chain/catalog.git",
        "acquired_at": "2026-11-23T00:00:00Z",
        "digest": "sha256:" + _sha(data),
        "size_bytes": len(data),
        "verification": {"method": "git-bundle", "result": "verified", "tool": dict(tool)},
        "tool": tool,
        "catalog_commit": commit,
        "drop_path": bundle_rel,
    }


def build_catalog(out_dir, drop, bundle, commit):
    """Build a catalog drop. Returns the upload order, SHA256SUMS last."""
    if not (bundle and commit and re.fullmatch(r"[0-9a-f]{40}", commit)):
        raise ValueError("the catalog case needs a bundle file and a 40-hex commit")
    root = os.path.join(out_dir, drop)
    os.makedirs(root, exist_ok=True)
    with open(bundle, "rb") as f:
        data = f.read()
    bundle_rel = "content/catalog/dmz-catalog-%s.bundle" % commit[:12]
    rec_rel = "records/catalog/dmz-catalog.json"
    _put(root, bundle_rel, data)
    _put(root, rec_rel, _json(_catalog_record(bundle_rel, data, commit)))
    listed = sorted([bundle_rel, rec_rel])
    lines = []
    for p in listed:
        with open(os.path.join(root, *p.split("/")), "rb") as f:
            lines.append("%s  %s\n" % (_sha(f.read()), p))
    _put(root, SUMS, "".join(lines).encode("utf-8"))
    return listed + [SUMS]


def build(out_dir, drop, case, bundle=None, commit=None):
    """Build the drop under out_dir/drop. Returns the upload order (a list of relative paths)."""
    if case == CATALOG:
        return build_catalog(out_dir, drop, bundle, commit)
    if case not in CASES:
        raise ValueError("unknown case %r (one of %s)" % (case, ", ".join(CASES)))
    root = os.path.join(out_dir, drop)
    os.makedirs(root, exist_ok=True)
    wrong = "sha256:" + "0" * 64 if case == "evidence-mismatch" else None
    _build_files(root, drop, wrong, wrong_sha384=(case == "digest-mismatch"))
    if case == "stray-evidence":
        _put(root, STRAY_EVIDENCE, ("evidence nobody recorded, in %s\n" % drop).encode("utf-8"))
    if case == "late":
        _put(root, LATE_FILE, ("a file that arrives after the seal, in %s\n" % drop).encode("utf-8"))

    listed = _all_files(root)  # everything so far, hashed before any change below
    if case != "unsealed":
        lines = []
        for p in listed:
            with open(os.path.join(root, *p.split("/")), "rb") as f:
                lines.append("%s  %s\n" % (_sha(f.read()), p))
        _put(root, SUMS, "".join(lines).encode("utf-8"))

    if case == "byte-flipped":  # after hashing: the list keeps the original hash
        path = os.path.join(root, *RAW_FILE.split("/"))
        with open(path, "rb") as f:
            data = bytearray(f.read())
        data[0] ^= 0x01
        with open(path, "wb") as f:
            f.write(data)
    if case == "extra":
        _put(root, EXTRA_FILE, ("a file SHA256SUMS does not list, in %s\n" % drop).encode("utf-8"))

    order = [p for p in _all_files(root) if p != SUMS]
    if case == "missing":
        order.remove(RAW_FILE)
    if case == "late":
        order.remove(LATE_FILE)
        return order + [SUMS, LATE_FILE]
    if case == "unsealed":
        return order
    return order + [SUMS]


def _assets(nexus_url, cafile, repo):
    ctx = ssl.create_default_context(cafile=cafile)
    auth = "Basic " + base64.b64encode(("admin:" + os.environ["NEXUS_ADMIN_PASSWORD"]).encode()).decode()
    token = None
    while True:
        q = "repository=" + urllib.parse.quote(repo) + ("&continuationToken=" + urllib.parse.quote(token) if token else "")
        req = urllib.request.Request(nexus_url + "/service/rest/v1/assets?" + q, headers={"Authorization": auth})
        with urllib.request.urlopen(req, context=ctx, timeout=120) as r:
            page = json.loads(r.read())
        yield from page.get("items", [])
        token = page.get("continuationToken")
        if not token:
            return


def newest_ages(items, now):
    """[(top-level name, seconds since its newest blobCreated)], sorted by name."""
    newest = {}
    for a in items:
        name = a["path"].lstrip("/").split("/", 1)[0]
        t = datetime.fromisoformat(a["blobCreated"].replace("Z", "+00:00"))
        if name not in newest or t > newest[name]:
            newest[name] = t
    return sorted((n, int((now - t).total_seconds())) for n, t in newest.items())


def asset_bytes(items):
    """(number of assets, sum of their fileSize). ValueError if one has none."""
    count = total = 0
    for a in items:
        size = a.get("fileSize")
        if not isinstance(size, int):
            raise ValueError("asset %s has no fileSize" % a.get("path"))
        count += 1
        total += size
    return count, total


def snapshot(nexus_url, cafile, repos):
    ctx = ssl.create_default_context(cafile=cafile)
    auth = "Basic " + base64.b64encode(("admin:" + os.environ["NEXUS_ADMIN_PASSWORD"]).encode()).decode()
    lines = []
    for repo in repos:
        token = None
        while True:
            q = "repository=" + urllib.parse.quote(repo) + ("&continuationToken=" + urllib.parse.quote(token) if token else "")
            req = urllib.request.Request(nexus_url + "/service/rest/v1/assets?" + q, headers={"Authorization": auth})
            with urllib.request.urlopen(req, context=ctx, timeout=120) as r:
                page = json.loads(r.read())
            for a in page.get("items", []):
                lines.append("%s %s %s" % (repo, a["path"].lstrip("/"), (a.get("checksum") or {}).get("sha256", "")))
            token = page.get("continuationToken")
            if not token:
                break
    return sorted(lines)


def main(argv):
    if len(argv) == 5 and argv[1] == "ages":
        now = datetime.now(timezone.utc)
        for name, age in newest_ages(_assets(argv[2], argv[3], argv[4]), now):
            print("%s %d" % (name, age))
        return 0
    if len(argv) >= 5 and argv[1] == "bytes":
        grand = 0
        for repo in argv[4:]:
            try:
                count, total = asset_bytes(_assets(argv[2], argv[3], repo))
            except ValueError as err:
                print("ERROR %s: %s" % (repo, err), file=sys.stderr)
                return 1
            print("%s %d %d" % (repo, count, total))
            grand += total
        print("total %d" % grand)
        return 0
    if len(argv) >= 5 and argv[1] == "snapshot":
        print("\n".join(snapshot(argv[2], argv[3], argv[4:])))
        return 0
    if len(argv) not in (4, 6) or (len(argv) == 6) != (argv[3] == CATALOG):
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    try:
        order = build(argv[1], argv[2], argv[3], *argv[4:])
    except ValueError as err:
        print("ERROR %s" % err, file=sys.stderr)
        return 2
    print("\n".join(order))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
