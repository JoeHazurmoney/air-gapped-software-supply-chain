#!/usr/bin/env python3
"""Read one drop from intake-raw as Nexus admin and check it (acquire_drop_checks.yml).

Usage: drop_verify.py <nexus_url> <ca_file> <drop>   (password in NEXUS_ADMIN_PASSWORD)
Prints one JSON object. It never exits non-zero: a failure comes back as {"error": ...},
so the playbook can show it. Nexus's own sha256 for each asset is used, so no
multi-GiB file is downloaded; only SHA256SUMS and the small records are.
"""
import base64
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request


def main(url, cafile, drop):
    ctx = ssl.create_default_context(cafile=cafile)
    auth = "Basic " + base64.b64encode(("admin:" + os.environ["NEXUS_ADMIN_PASSWORD"]).encode()).decode()

    def get(u):
        req = urllib.request.Request(u, headers={"Authorization": auth})
        with urllib.request.urlopen(req, context=ctx, timeout=120) as r:
            return r.read()

    # The assets list comes from Nexus's database, so it has no search-index lag.
    assets = {}
    token = None
    while True:
        q = "repository=intake-raw" + ("&continuationToken=" + urllib.parse.quote(token) if token else "")
        page = json.loads(get(url + "/service/rest/v1/assets?" + q))
        for a in page.get("items", []):
            path = a["path"].lstrip("/")
            if path.startswith(drop + "/"):
                assets[path[len(drop) + 1:]] = (a.get("checksum") or {}).get("sha256", "")
        token = page.get("continuationToken")
        if not token:
            break

    out = {"drop": drop, "assets": assets, "file_count": len(assets),
           "has_sums": "SHA256SUMS" in assets,
           "bad_sha": [], "unlisted": [], "listed_missing": [], "bad_lines": [], "duplicate_listed": [],
           "unsorted": False, "uncovered": [], "doubly_covered": [], "record_no_drop_path": [],
           "record_path_missing": [], "oci_incomplete": [], "records": 0}
    if not out["has_sums"]:
        return out

    base = url + "/repository/intake-raw/" + drop + "/"
    listed = []
    for line in get(base + "SHA256SUMS").decode("utf-8").splitlines():
        m = re.match(r"^([0-9a-f]{64})  (\S.*)$", line)
        if not m:
            out["bad_lines"].append(line)
            continue
        listed.append((m.group(2), m.group(1)))
    paths = [p for p, _ in listed]
    out["listed"] = len(listed)
    out["unsorted"] = paths != sorted(paths)
    out["duplicate_listed"] = sorted({p for p in paths if paths.count(p) > 1}) if len(set(paths)) != len(paths) else []
    for p, sha in listed:
        if p in assets and assets[p] != sha:
            out["bad_sha"].append(p)
    others = {p for p in assets if p != "SHA256SUMS"}
    out["listed_missing"] = sorted(set(paths) - others)
    out["unlisted"] = sorted(others - set(paths))

    # How records cover content: each content file has exactly one record
    # whose drop_path is that file or a folder above it.
    exists = set()
    for p in others:
        parts = p.split("/")
        exists.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    owners = {}
    for p in sorted(others):
        if not p.startswith("records/"):
            continue
        out["records"] += 1
        rec = json.loads(get(base + p))
        dpath = rec.get("drop_path")
        if not dpath:
            out["record_no_drop_path"].append(p)
            continue
        if dpath not in exists:
            out["record_path_missing"].append(p + " -> " + dpath)
        owners[dpath] = owners.get(dpath, 0) + 1
        if rec.get("ecosystem") == "oci":
            # An image needs its layout files and a blob for each digest it names.
            need = [dpath + "/oci-layout", dpath + "/index.json"]
            for item in rec.get("content") or []:
                digest = item.get("digest") if isinstance(item, dict) else None
                if not isinstance(digest, str) or not digest:
                    out["oci_incomplete"].append(p + ": a content item has no digest")
                    continue
                need.append("%s/blobs/sha256/%s" % (dpath, digest.split(":", 1)[-1]))
            out["oci_incomplete"].extend(p + ": missing " + n for n in need if n not in others)
    for p in sorted(others):
        if not p.startswith("content/"):
            continue
        parts = p.split("/")
        n = sum(owners.get("/".join(parts[:i]), 0) for i in range(1, len(parts) + 1))
        if n == 0:
            out["uncovered"].append(p)
        elif n > 1:
            out["doubly_covered"].append(p)
    return out


if __name__ == "__main__":
    try:
        res = main(sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3])
    except (OSError, ValueError, KeyError, urllib.error.URLError) as err:
        res = {"error": "%s: %s" % (type(err).__name__, err)}
    print(json.dumps(res))
