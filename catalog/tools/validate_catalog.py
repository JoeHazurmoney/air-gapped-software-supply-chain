#!/usr/bin/env python3
"""Validate the software catalog (story P1-F1-S1).

Usage: validate_catalog.py [ENTRIES_DIR] [--today YYYY-MM-DD]

Checks every catalog/entries/*.yaml file:
  SCHEMA       the entry matches catalog/schema/catalog-entry.schema.json
  ID_FILENAME  the entry's id matches its file name
  DUPLICATE_ID no two entries share an id
  FLOATING     the source can't change under us: no latest/stable/... path
               segments or tags, images pinned by digest, raw URLs carry a
               version (or latest_url_reason says why not), RPM repo URLs
               carry a minor version (or say why not)
  SCAN_EXCEPTION  a scan exception that can't be allowed: a limit or encrypted
               result, an EICAR signature (any case), or a name listed twice
  MISSING_PIN  the verification method has the pin it needs (schema), and RPM
               packages are exact builds or the entry is a whole repo
  REQUIRES     every id in an entry's `requires` is another active entry
               (a comment-only file is not in the catalog)
  SUPPORT_END  (warning) the vendor's end of support has passed
  DIGEST_UNSUPPORTED  catalog/digests.yaml (beside the entries folder) lists an
               extra digest the tools can't make, or isn't well formed

A file that holds only comments is a commented-out entry: listed, not checked.
Errors fail the run (exit 1). In GitHub Actions, findings are printed as
::error / ::warning annotations on the file.
"""
import argparse
import datetime
import json
import os
import re
import sys
from urllib.parse import urlparse

import jsonschema
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import digests  # noqa: E402
SCHEMA = os.path.join(os.path.dirname(HERE), "schema", "catalog-entry.schema.json")
FLOATING_WORDS = {"latest", "stable", "current", "nightly", "edge", "master", "main", "rolling", "head", "snapshot"}
VERSION_TOKEN = re.compile(r"\d+\.\d+")
MAJOR_ONLY_SEGMENT = re.compile(r"^\d+$")


class TextDateLoader(yaml.SafeLoader):
    """SafeLoader that leaves dates as text: the schema checks `support_end: 2035-05-31`
    as a string, but PyYAML would otherwise turn it into a datetime.date."""


TextDateLoader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class Finding:
    def __init__(self, level, code, path, message):
        self.level, self.code, self.path, self.message = level, code, path, message

    def __repr__(self):
        return f"{self.level} {self.code} {os.path.basename(self.path)}: {self.message}"


def floating_url(url):
    """Return a reason if a URL can change under us, else None."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    for p in parts:
        if p.lower() in FLOATING_WORDS:
            return f"path segment '{p}' moves when the vendor releases"
    return None


def floating_image(ref):
    name = ref.split("@", 1)[0]
    tag = name.rsplit(":", 1)[1] if ":" in name.rsplit("/", 1)[-1] else None
    if "@sha256:" not in ref:
        return "image is not pinned by digest"
    if tag and tag.lower() in FLOATING_WORDS:
        return f"tag '{tag}' moves; keep a versioned tag next to the digest"
    return None


def is_whole_repo(entry):
    """True for an rpm entry that carries the whole repository (source.whole_repo: true)."""
    source = entry.get("source")
    return entry.get("ecosystem") == "rpm" and isinstance(source, dict) and source.get("whole_repo") is True


def check_floating(entry, path):
    out = []
    src = entry.get("source") or {}
    eco = entry.get("ecosystem")

    def err(msg):
        out.append(Finding("error", "FLOATING", path, msg))

    if eco == "rpm":
        url = src.get("repo_url", "")
        why = floating_url(url)
        if why:
            err(f"repo_url {url}: {why}")
        segments = [p for p in urlparse(url).path.split("/") if p]
        has_minor = any(VERSION_TOKEN.fullmatch(p) for p in segments)
        major_only = any(MAJOR_ONLY_SEGMENT.fullmatch(p) for p in segments)
        if major_only and not has_minor and not src.get("major_only_reason"):
            err(f"repo_url {url} names only a major release, which moves at every minor release "
                "(lesson I1.1); use the minor-release path or give major_only_reason")
    elif eco == "oci":
        for ref in src.get("images", []):
            why = floating_image(ref)
            if why:
                err(f"{ref}: {why}")
    elif eco == "raw":
        url = src.get("url")
        if url:
            why = floating_url(url)
            if why:
                err(f"url {url}: {why}")
            elif not VERSION_TOKEN.search(urlparse(url).path) and not src.get("latest_url_reason"):
                err(f"url {url} has no version in its path; it can change without notice")
    elif eco == "ocp":
        ops = src.get("operators") or {}
        if ops.get("catalog"):
            why = floating_image(ops["catalog"])
            if why:
                err(f"operator catalog {ops['catalog']}: {why}")
        for ref in src.get("additional_images", []):
            why = floating_image(ref)
            if why:
                err(f"{ref}: {why}")
    return out


NEVER_WAIVED_PREFIXES = ("Heuristics.Limits.", "Heuristics.Encrypted.")


def check_scan_exceptions(entry, path):
    """Refuse exceptions the scan must never honor. Shape errors are the schema's job."""
    out = []
    items = entry.get("scan_exceptions")
    if not isinstance(items, list):
        return out
    seen = set()
    for item in items:
        name = item.get("signature") if isinstance(item, dict) else None
        if not isinstance(name, str):
            continue
        if name.startswith(NEVER_WAIVED_PREFIXES):
            out.append(Finding("error", "SCAN_EXCEPTION", path,
                               f"scan_exceptions '{name}': a limit or encrypted result can never be waived"))
        elif "eicar" in name.lower():
            out.append(Finding("error", "SCAN_EXCEPTION", path,
                               f"scan_exceptions '{name}': an EICAR signature can never be waived"))
        if name in seen:
            out.append(Finding("error", "SCAN_EXCEPTION", path, f"scan_exceptions '{name}' is listed twice"))
        seen.add(name)
    return out


def load_entries(entries_dir):
    """Yield (path, data or None). None means the file is only comments."""
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        path = os.path.join(entries_dir, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        yield path, yaml.load(text, Loader=TextDateLoader) if text.strip() else None


def validate(entries_dir, today, digests_path=None):
    with open(SCHEMA, encoding="utf-8") as f:
        schema = json.load(f)
    validator = jsonschema.Draft202012Validator(schema)
    findings, seen, active, commented = [], {}, 0, []
    loaded = []  # (path, data) of active entries, for checks across entries
    for path, data in load_entries(entries_dir):
        if data is None:
            commented.append(os.path.basename(path))
            continue
        if not isinstance(data, dict):
            findings.append(Finding("error", "SCHEMA", path, "entry must be a YAML mapping"))
            continue
        active += 1
        loaded.append((path, data))
        errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        for e in errors:
            where = "/".join(str(p) for p in e.absolute_path) or "(entry)"
            pin = e.validator in ("required", "dependentRequired") and ("verification" in list(e.absolute_path) or "'verification'" in e.message)
            code = "MISSING_PIN" if pin else "SCHEMA"
            findings.append(Finding("error", code, path, f"{where}: {e.message}"))
        eid = data.get("id")
        stem = os.path.splitext(os.path.basename(path))[0]
        if eid and eid != stem:
            findings.append(Finding("error", "ID_FILENAME", path, f"id '{eid}' must match the file name '{stem}'"))
        if eid in seen:
            findings.append(Finding("error", "DUPLICATE_ID", path, f"id '{eid}' is also used by {os.path.basename(seen[eid])}"))
        elif eid:
            seen[eid] = path
        findings += check_floating(data, path)
        findings += check_scan_exceptions(data, path)
        end = data.get("support_end")
        try:
            end_date = datetime.date.fromisoformat(str(end)) if end else None
        except ValueError:
            findings.append(Finding("error", "SCHEMA", path, f"support_end '{end}' is not a valid date"))
            end_date = None
        if end_date and end_date < today:
            findings.append(Finding("warning", "SUPPORT_END", path,
                                    f"vendor support ended {end_date}; content flows only under an extended support contract"))
    findings += check_requires(loaded, commented)
    if digests_path:
        findings += check_digests_policy(digests_path)
    return findings, active, commented


def check_digests_policy(path):
    """The extra-digest setting must name only digests the tools can make."""
    try:
        digests.parse_policy(path)
    except digests.DigestError as e:
        return [Finding("error", e.code, path, e.detail)]
    except yaml.YAMLError as e:
        return [Finding("error", "DIGEST_UNSUPPORTED", path, f"not valid YAML: {e}")]
    return []


def check_requires(loaded, commented):
    """Each id in an active entry's `requires` must be another active entry."""
    out = []
    active_ids = {d.get("id") for _, d in loaded}
    commented_ids = {os.path.splitext(c)[0] for c in commented}
    for path, data in loaded:
        reqs = data.get("requires")
        if not isinstance(reqs, list):
            continue  # a schema error already reported it
        for rid in reqs:
            if rid == data.get("id"):
                out.append(Finding("error", "REQUIRES", path, f"requires '{rid}', which is the entry itself"))
            elif rid in active_ids:
                continue
            elif rid in commented_ids:
                out.append(Finding("error", "REQUIRES", path,
                                   f"requires '{rid}', which is commented out in the catalog (a comment-only file is not an entry)"))
            else:
                out.append(Finding("error", "REQUIRES", path, f"requires '{rid}', which is not a catalog entry"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("entries_dir", nargs="?", default=os.path.join(os.path.dirname(HERE), "entries"))
    ap.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today())
    args = ap.parse_args(argv)
    digests_path = os.path.join(os.path.dirname(os.path.abspath(args.entries_dir)), "digests.yaml")
    findings, active, commented = validate(args.entries_dir, args.today, digests_path)
    gha = os.environ.get("GITHUB_ACTIONS") == "true"
    for f in findings:
        if gha:
            print(f"::{f.level} file={os.path.relpath(f.path)},title={f.code}::{f.message}")
        else:
            print(f"{f.level.upper():7} {f.code:12} {os.path.relpath(f.path)}: {f.message}")
    errors = sum(f.level == "error" for f in findings)
    warnings = sum(f.level == "warning" for f in findings)
    print(f"catalog: {active} active entries, {len(commented)} commented out"
          f"{' (' + ', '.join(commented) + ')' if commented else ''}; {errors} errors, {warnings} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
