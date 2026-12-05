#!/usr/bin/env python3
"""Validate system manifests against the software catalog (story P1-F1-S4).

Usage: validate_manifest.py [--catalog ENTRIES_DIR] MANIFEST [MANIFEST ...]

Checks every manifest:
  SCHEMA                 the manifest matches catalog/schema/manifest.schema.json
  SYSTEM_FILENAME        `system` matches the manifest's file name
  DUPLICATE_ENTRY        no catalog id is listed twice
  UNKNOWN_ID             every listed id is an active catalog entry
  MISSING_REQUIRES       every id in a listed entry's `requires` is listed too
  PINNED_NOT_IN_CATALOG  a `pinned` version is carried by the catalog entry
  PINNED_WHOLE_REPO      a whole-repo rpm entry is listed with `pinned`; it has no version, use `channel`

The catalog itself is checked by validate_catalog.py, not here. Errors fail the
run (exit 1). In GitHub Actions, findings are printed as ::error annotations;
elsewhere (including GitLab CI) as plain lines.
"""
import argparse
import json
import os
import re
import sys
from urllib.parse import urlparse

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import validate_catalog as vc  # noqa: E402

SCHEMA = os.path.join(os.path.dirname(HERE), "schema", "manifest.schema.json")
VERSION_TOKEN = re.compile(r"\d+(?:\.\d+)+")


def load_catalog(entries_dir):
    """Return (active entries keyed by id, ids of comment-only files)."""
    active, commented = {}, set()
    for path, data in vc.load_entries(entries_dir):
        stem = os.path.splitext(os.path.basename(path))[0]
        if data is None:
            commented.add(stem)
        elif isinstance(data, dict):
            active[data.get("id") or stem] = data
    return active, commented


def strip_v(s):
    return s[1:] if s[:1] in ("v", "V") else s


def image_tags_and_digests(ref):
    name, _, digest = ref.partition("@")
    tag = name.rsplit(":", 1)[1] if ":" in name.rsplit("/", 1)[-1] else None
    return ([tag] if tag else []) + ([digest] if digest else [])


def parse_nevra(nevra):
    """name-[epoch:]version-release.arch -> (version, release), or None."""
    parts = nevra.rsplit(".", 1)[0].rsplit("-", 2)
    if len(parts) != 3:
        return None
    _, version, release = parts
    if ":" in version:
        version = version.split(":", 1)[1]
    return version, release


def carried(entry):
    """Version strings that `pinned` may name for this entry."""
    src = entry.get("source") or {}
    eco = entry.get("ecosystem")
    out = []
    if eco == "oci":
        for ref in src.get("images", []):
            out += image_tags_and_digests(ref)
    elif eco == "rpm":
        for nevra in src.get("packages", []):
            parsed = parse_nevra(nevra)
            if parsed:
                out += [parsed[0], f"{parsed[0]}-{parsed[1]}"]
    elif eco == "raw":
        out += VERSION_TOKEN.findall(urlparse(src.get("url") or "").path)
    elif eco == "ocp":
        if (src.get("release") or {}).get("version"):
            out.append(str(src["release"]["version"]))
        for pkg in (src.get("operators") or {}).get("packages", []):
            if pkg.get("version"):
                out.append(str(pkg["version"]))
        # The operator index digest: a manifest may pin the whole index by it.
        index = (src.get("operators") or {}).get("catalog")
        if isinstance(index, str) and "@" in index:
            out.append(index.rsplit("@", 1)[1])
    return list(dict.fromkeys(out))


def pinned_matches(entry, pinned):
    have = carried(entry)
    if entry.get("ecosystem") in ("raw", "ocp"):
        return strip_v(pinned) in {strip_v(h) for h in have}
    return pinned in have


def make_validator():
    with open(SCHEMA, encoding="utf-8") as f:
        return jsonschema.Draft202012Validator(json.load(f))


def validate_manifest(path, catalog, commented, validator):
    """Return (findings, (pinned count, channel count)) for one manifest file."""
    findings = []

    def err(code, msg):
        findings.append(vc.Finding("error", code, path, msg))

    try:
        with open(path, encoding="utf-8") as f:
            data = vc.yaml.load(f.read(), Loader=vc.TextDateLoader)
    except (OSError, vc.yaml.YAMLError) as e:
        err("SCHEMA", f"cannot read manifest: {e}")
        return findings, (0, 0)
    if not isinstance(data, dict):
        err("SCHEMA", "manifest must be a YAML mapping")
        return findings, (0, 0)
    for e in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]):
        where = "/".join(str(p) for p in e.absolute_path) or "(manifest)"
        err("SCHEMA", f"{where}: {e.message}")
    stem = os.path.splitext(os.path.basename(path))[0]
    if isinstance(data.get("system"), str) and data["system"] != stem:
        err("SYSTEM_FILENAME", f"system '{data['system']}' must match the file name '{stem}'")

    raw = data.get("entries")
    entries = [e for e in raw if isinstance(e, dict) and isinstance(e.get("catalog"), str)] \
        if isinstance(raw, list) else []
    listed = {e["catalog"] for e in entries}
    seen = set()
    pinned_n = channel_n = 0
    for e in entries:
        cid = e["catalog"]
        if "pinned" in e:
            pinned_n += 1
        elif "channel" in e:
            channel_n += 1
        if cid in seen:
            err("DUPLICATE_ENTRY", f"'{cid}' is listed more than once")
            continue
        seen.add(cid)
        entry = catalog.get(cid)
        if entry is None:
            why = ("is commented out in the catalog (a comment-only file is not an entry)"
                   if cid in commented else "is not an entry in the catalog")
            err("UNKNOWN_ID", f"'{cid}' {why}")
            continue
        missing = [r for r in entry.get("requires") or [] if r not in listed]
        if missing:
            err("MISSING_REQUIRES", f"'{cid}' requires {', '.join(missing)}, which the manifest does not list")
        pin = e.get("pinned")
        if "pinned" in e and vc.is_whole_repo(entry):
            err("PINNED_WHOLE_REPO",
                f"'{cid}' is a whole-repo entry; it carries no version to pin. List it with channel.")
        elif isinstance(pin, str) and pin and not pinned_matches(entry, pin):
            have = carried(entry)
            err("PINNED_NOT_IN_CATALOG",
                f"'{cid}' pinned '{pin}', but the catalog entry carries: {', '.join(have) if have else '(no versions)'}")
    return findings, (pinned_n, channel_n)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", default=os.path.join(os.path.dirname(HERE), "entries"),
                    help="directory of catalog entries (default: catalog/entries)")
    ap.add_argument("manifests", nargs="+", metavar="MANIFEST")
    args = ap.parse_args(argv)
    validator = make_validator()
    catalog, commented = load_catalog(args.catalog)
    gha = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITLAB_CI") != "true"
    total = 0
    for path in args.manifests:
        findings, (pinned_n, channel_n) = validate_manifest(path, catalog, commented, validator)
        for f in findings:
            if gha:
                print(f"::{f.level} file={os.path.relpath(f.path)},title={f.code}::{f.message}")
            else:
                print(f"{f.level.upper():7} {f.code:21} {os.path.relpath(f.path)}: {f.message}")
        errors = sum(f.level == "error" for f in findings)
        total += errors
        print(f"manifest {os.path.relpath(path)}: {pinned_n + channel_n} entries "
              f"({pinned_n} pinned, {channel_n} channel), {errors} errors")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
