#!/usr/bin/env python3
"""Target A's dnf repos and pinned keys, read from the catalog (story P1-F8-S1).

The playbook asks this helper instead of writing repo ids, URLs and fingerprints by hand, so the
catalog stays the one place that says which key a repo is signed with.

    pilot_repos.py repos --manifest M --entries D --store-url U --raw-repo R --alias-root A --bundle B
    pilot_repos.py latest-imported            (JSON list of import states on stdin; prints the bundle)
    pilot_repos.py check-key --expected F     (`gpg --show-keys --with-colons` output on stdin)
    pilot_repos.py check-advisory --entry E --advisory-json J

Exit 1 when a check fails. Every command writes its errors to stderr, one line each.
Python 3.12 and PyYAML, as in the acquire-tools image.
"""
import argparse
import json
import os
import sys


def _load_yaml(path):
    import yaml
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def rpm_repos(manifest, entries_dir, store_url, raw_repo, alias_root, bundle):
    """One dict per rpm entry in the manifest, in manifest order."""
    out = []
    for item in _load_yaml(manifest)["entries"]:
        pid = item["catalog"]
        path = os.path.join(entries_dir, pid + ".yaml")
        if not os.path.isfile(path):
            raise ValueError("manifest entry %s has no catalog file %s" % (pid, path))
        entry = _load_yaml(path)
        if entry.get("ecosystem") != "rpm":
            continue
        # A repo with no pin would be installed without checking its key, so refuse it here.
        fpr = ((entry.get("verification") or {}).get("gpg_fingerprint") or "").replace(" ", "").upper()
        if not fpr:
            raise ValueError("rpm entry %s has no verification.gpg_fingerprint" % pid)
        out.append({
            "product_id": pid,
            "repo_id": "target-a-" + pid,
            "name": "Target A: " + pid,
            "baseurl": "%s/repository/%s/%s/%s/" % (store_url, raw_repo, alias_root, pid),
            "key_url": "%s/repository/%s/raw/%s/gpg-keys/%s.asc" % (store_url, raw_repo, bundle, pid),
            "keyfile": "/etc/pki/rpm-gpg/RPM-GPG-KEY-target-a-" + pid,
            "fingerprint": fpr,
        })
    return out


def latest_imported(states):
    """The state with the newest `finished` among the good imports. S2 reuses this."""
    # The timestamps are fixed-width UTC ISO strings, so string order is time order.
    good = [s for s in states if s.get("result") == "imported"]
    if not good:
        raise ValueError("no imported bundle in the state files")
    return max(good, key=lambda s: s["finished"])


def primary_fingerprints(colons):
    """Fingerprints of primary keys: the `fpr` line right after a `pub` line. Subkeys are skipped."""
    out, prev = [], None
    for line in colons.splitlines():
        kind = line.split(":", 1)[0]
        if kind == "fpr" and prev == "pub":
            out.append(line.split(":")[9].upper())
        if kind in ("pub", "sub", "fpr"):   # uid and other lines can sit between pub and its fpr
            prev = kind
    return out


def check_key(colons, expected):
    """Every primary key in the file must be the catalog's pin."""
    primaries = primary_fingerprints(colons)
    if not primaries:
        raise ValueError("no primary key found in the key file")
    for fpr in primaries:
        if fpr != expected.replace(" ", "").upper():
            raise ValueError("key %s is not the catalog's %s" % (fpr, expected))


def _package_name(nevra):
    # NAME-[EPOCH:]VERSION-RELEASE.ARCH: the name is everything before the last two dashes.
    return nevra.rsplit("-", 2)[0]


def check_advisory(entry, advisory):
    """Problems with an advisory pair against the catalog entry; an empty list means it is sound."""
    source = entry.get("source") or {}
    errors = []
    if advisory["id"] not in (source.get("advisories") or []):
        errors.append("advisory %s is not in the entry's source.advisories" % advisory["id"])
    packages = set(source.get("packages") or [])
    for nevra in list(advisory["before"]) + list(advisory["after"]):
        if nevra not in packages:
            errors.append("%s is not in the entry's source.packages" % nevra)
    before = {_package_name(n) for n in advisory["before"]}
    after = {_package_name(n) for n in advisory["after"]}
    if before != after:
        errors.append("before and after name different packages: %s"
                      % ", ".join(sorted(before ^ after)))
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("repos")
    for name in ("manifest", "entries", "store-url", "raw-repo", "alias-root", "bundle"):
        p.add_argument("--" + name, required=True)
    sub.add_parser("latest-imported")
    p = sub.add_parser("check-key")
    p.add_argument("--expected", required=True)
    p = sub.add_parser("check-advisory")
    p.add_argument("--entry", required=True)
    p.add_argument("--advisory-json", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "repos":
            print(json.dumps(rpm_repos(args.manifest, args.entries, args.store_url, args.raw_repo,
                                       args.alias_root, args.bundle), indent=2))
        elif args.cmd == "latest-imported":
            print(latest_imported(json.load(sys.stdin))["bundle"])
        elif args.cmd == "check-key":
            check_key(sys.stdin.read(), args.expected)
        else:
            errors = check_advisory(_load_yaml(args.entry), json.loads(args.advisory_json))
            for e in errors:
                print(e, file=sys.stderr)
            return 1 if errors else 0
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
