#!/usr/bin/env python3
"""Check that measured RPM dependency closures are carried by the catalog.

Usage: check_closure.py [--catalog ENTRIES_DIR] [--measured MEASURED_JSON] [--candidates CANDIDATES_YAML]

catalog/sizing/measure.py records the full dependency closure of each RPM
entry's picks (`dnf download --resolve`). Every package in the closure of an
active catalog entry must be carried by some active rpm entry's
`source.packages`; otherwise it is missing on the high side of the air gap and
installs fail there.

  CLOSURE_MISSING     a closure package no active rpm entry carries (error)
  CLOSURE_UNMEASURED  an active rpm entry with no enabled measured record (warning)
  CLOSURE_STALE       an active rpm record not measured against exactly the baseline images
                      pinned in candidates.yaml (error)
  CLOSURE_NO_PICKS    a record does not hold the picks of its own entry (error)
  CLOSURE_PICK_DRIFT  a record holds a package its own entry pins, at another build (error)
  CLOSURE_WHOLE_REPO  an active whole-repo entry: its closure isn't checked (warning)

A whole-repo entry (source.whole_repo) carries a whole repository snapshot, not named builds. It is
never measured, and it does not count as carrying packages for other entries.

Matching is on name, version, release and arch. A missing epoch equals 0; when
both sides state an epoch they must match. Measured records for ids that are not
active catalog entries are sizing-only candidates and are skipped. Errors fail
the run (exit 1). In GitHub Actions, findings are printed as ::error/::warning
annotations; elsewhere (including GitLab CI) as plain lines.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import validate_catalog as vc  # noqa: E402

CATALOG_DIR = os.path.dirname(HERE)


def parse_nevra(nevra):
    """name-[epoch:]version-release.arch -> (name, epoch or None, version, release, arch), or None."""
    if not isinstance(nevra, str) or "." not in nevra:
        return None
    rest, arch = nevra.rsplit(".", 1)
    parts = rest.rsplit("-", 2)
    if len(parts) != 3 or not all(parts) or not arch:
        return None
    name, version, release = parts
    epoch = None
    if ":" in version:
        epoch, version = version.split(":", 1)
    return name, epoch, version, release, arch


def norm_epoch(epoch):
    return str(int(epoch)) if epoch not in (None, "") and str(epoch).isdigit() else (epoch or "0")


def load_catalog(entries_dir):
    """Return {id: entry} of active entries."""
    active = {}
    for path, data in vc.load_entries(entries_dir):
        if isinstance(data, dict):
            stem = os.path.splitext(os.path.basename(path))[0]
            active[data.get("id") or stem] = data
    return active


def carried_index(catalog):
    """{(name, version, release, arch): set of raw epochs (None if unstated)} over active rpm entries."""
    index = {}
    for entry in catalog.values():
        if entry.get("ecosystem") != "rpm" or vc.is_whole_repo(entry):
            continue
        for nevra in (entry.get("source") or {}).get("packages") or []:
            p = parse_nevra(nevra)
            if p:
                name, epoch, ver, rel, arch = p
                index.setdefault((name, ver, rel, arch), set()).add(epoch)
    return index


def is_stale(rec, pins=None):
    """True unless the record was measured against the baseline images' rpm databases (issue #46)
    and, when pins is given, against exactly those images: the digests in the record must equal the pins."""
    base = rec.get("baseline")
    if rec.get("resolve") != "installroot-baseline" or not isinstance(base, list) or not base:
        return True
    for b in base:
        count = b.get("package_count") if isinstance(b, dict) else None
        if not (isinstance(b, dict) and all(isinstance(b.get(k), str) and b[k] for k in ("image", "digest"))
                and isinstance(count, int) and not isinstance(count, bool) and count > 0):
            return True
    return pins is not None and sorted(b["digest"] for b in base) != sorted(pins)


def missing_picks(rec, picks):
    """The picks the record's packages do not hold at all (by name, and by arch for an exact build).
    A pick held at another build is not reported here: CLOSURE_PICK_DRIFT says that."""
    held_names = {p.get("name") for p in rec.get("packages") or []}
    held_arch = {(p.get("name"), p.get("arch")) for p in rec.get("packages") or []}
    out = []
    for spec in picks:
        n = parse_nevra(spec)
        if not (n and (n[0], n[4]) in held_arch) and spec not in held_names:
            out.append(spec)
    return out


def check(catalog, measured, pins=None, picks=None):
    """pins: the baseline digests in candidates.yaml. picks: {id: [the entry's picks in candidates.yaml]}.
    Return (findings, stats). stats: packages checked, matched, matched only via epoch normalization."""
    findings = []
    index = carried_index(catalog)
    stats = {"checked": 0, "epoch_normalized": 0, "measured_ids": 0}
    measured_ids = set()
    path = "catalog/sizing/measured.json"
    for rec in measured:
        if not isinstance(rec, dict) or rec.get("ecosystem") != "rpm" or not rec.get("enabled"):
            continue
        rid = rec.get("id")
        entry = catalog.get(rid)
        if entry is None or entry.get("ecosystem") != "rpm" or vc.is_whole_repo(entry):
            continue
        measured_ids.add(rid)
        stats["measured_ids"] += 1
        if is_stale(rec, pins):
            findings.append(vc.Finding(
                "error", "CLOSURE_STALE", path,
                f"{rid} was not measured against the baseline images pinned in candidates.yaml; "
                f"re-run catalog/sizing/run.sh (issue #46)"))
        want_picks = (picks or {}).get(rid)
        if want_picks is None:
            lost = [] if rec.get("packages") else ["(no packages at all)"]
        else:
            lost = missing_picks(rec, want_picks)
        if lost:
            findings.append(vc.Finding(
                "error", "CLOSURE_NO_PICKS", path,
                f"{rid}: the record does not hold the entry's own picks: {', '.join(lost)}; re-run catalog/sizing/run.sh"))
        own = {}  # (name, arch) -> [pinned "version-release"] from this entry's own source.packages
        for nevra in (entry.get("source") or {}).get("packages") or []:
            p = parse_nevra(nevra)
            if p:
                own.setdefault((p[0], p[4]), []).append(f"{p[1] + ':' if p[1] else ''}{p[2]}-{p[3]}")
        for pkg in rec.get("packages") or []:
            stats["checked"] += 1
            evr = str(pkg.get("evr", ""))
            epoch, _, vr = evr.rpartition(":") if ":" in evr else (None, "", evr)
            version, _, release = vr.rpartition("-")
            key = (pkg.get("name"), version, release, pkg.get("arch"))
            have = index.get(key, set())
            want = norm_epoch(epoch)
            hit = [h for h in have if norm_epoch(h) == want]
            if not hit and (pkg.get("name"), pkg.get("arch")) in own:
                # The measure picked another build than the catalog pins (for example an unpinned
                # candidate that followed the newest release). Say that, not "missing".
                findings.append(vc.Finding(
                    "error", "CLOSURE_PICK_DRIFT", path,
                    f"{rid}: {pkg.get('name')}.{pkg.get('arch')} measured {evr}, catalog pins "
                    f"{', '.join(own[(pkg.get('name'), pkg.get('arch'))])}; pin the candidate, or carry the new build in the entry"))
            elif not hit:
                nevra = f"{pkg.get('name')}-{evr}.{pkg.get('arch')}"
                findings.append(vc.Finding(
                    "error", "CLOSURE_MISSING", path,
                    f"{rid} needs {nevra} ({pkg.get('repo', '?')}), which no catalog entry carries"))
            elif epoch not in hit and not any(h == epoch for h in hit):
                stats["epoch_normalized"] += 1
    for cid, entry in sorted(catalog.items()):
        if vc.is_whole_repo(entry):
            findings.append(vc.Finding(
                "warning", "CLOSURE_WHOLE_REPO", os.path.join("catalog", "entries", f"{cid}.yaml"),
                f"{cid} is a whole-repo entry: its closure isn't checked, "
                f"and it carries no named builds for other entries"))
        elif entry.get("ecosystem") == "rpm" and cid not in measured_ids:
            findings.append(vc.Finding(
                "warning", "CLOSURE_UNMEASURED", os.path.join("catalog", "entries", f"{cid}.yaml"),
                f"{cid} has no enabled measured record, so its dependency closure was never checked"))
    return findings, stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", default=os.path.join(CATALOG_DIR, "entries"),
                    help="directory of catalog entries (default: catalog/entries)")
    ap.add_argument("--candidates", default=os.path.join(CATALOG_DIR, "sizing", "candidates.yaml"),
                    help="sizing candidates (default: catalog/sizing/candidates.yaml)")
    ap.add_argument("--measured", default=os.path.join(CATALOG_DIR, "sizing", "measured.json"),
                    help="measure.py output (default: catalog/sizing/measured.json)")
    args = ap.parse_args(argv)
    catalog = load_catalog(args.catalog)
    try:
        with open(args.measured, encoding="utf-8") as f:
            measured = json.load(f)
    except (OSError, ValueError) as e:
        print(f"cannot read {args.measured}: {e}", file=sys.stderr)
        return 2
    if not isinstance(measured, list):
        print(f"{args.measured}: expected a JSON list", file=sys.stderr)
        return 2
    try:
        with open(args.candidates, encoding="utf-8") as f:
            cand = vc.yaml.safe_load(f)
        pins = [i.split("@", 1)[1] for i in cand["baseline"]["images"]]
        picks = {c["id"]: c.get("packages") or [] for c in cand.get("rpm") or [] if "id" in c}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        print(f"cannot read the baseline pins in {args.candidates}: {e!r}", file=sys.stderr)
        return 2
    findings, stats = check(catalog, measured, pins, picks)
    gha = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITLAB_CI") != "true"
    for f in findings:
        if gha:
            print(f"::{f.level} file={f.path},title={f.code}::{f.message}")
        else:
            print(f"{f.level.upper():7} {f.code:18} {f.message}")
    errors = sum(f.level == "error" for f in findings)
    warnings = len(findings) - errors
    print(f"closure: {stats['measured_ids']} measured rpm entries, {stats['checked']} packages checked "
          f"({stats['epoch_normalized']} matched via epoch normalization), {errors} errors, {warnings} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
