#!/usr/bin/env python3
"""The head of an operator channel, read from a catalog's file-based config (story P1-F2-S7).

Joe's first real change moves the `ocp-operators` index pin. Pin step 3 asks what the
`stable` channel of `file-integrity-operator` now ends at, so the entry's `version` can follow.
Reading the channel's entries by eye is how a stale version slips in, so this does it.

    ocp_channel_head.py --package file-integrity-operator --channel stable <path>

prints `<bundle name> <version>` and exits 0. It exits 1, with the reason on stderr, when the
channel has no head or two. <path> is a file, a folder (searched for .json, .yaml and .yml
files), or `-` for standard input. The input is what `opm render` writes (JSON objects one
after another) or YAML documents.

The head is the one entry that no other entry names in `replaces` or `skips`. The version is
the one in that bundle's `olm.package` property. Python 3.12, standard library; PyYAML only if
a YAML file is read.
"""
import argparse
import json
import os
import sys


class HeadError(Exception):
    pass


def _json_stream(text, where):
    """Every JSON value in text, one after another (`opm render` output)."""
    dec, pos, out = json.JSONDecoder(), 0, []
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return out
        try:
            obj, pos = dec.raw_decode(text, pos)
        except ValueError as e:
            raise HeadError("%s is not valid JSON: %s" % (where, e))
        out.append(obj)


def _yaml_docs(text, where):
    try:
        import yaml
    except ImportError:
        raise HeadError("%s is YAML, and PyYAML is not installed" % where)
    try:
        return list(yaml.safe_load_all(text))
    except yaml.YAMLError as e:
        raise HeadError("%s is not valid YAML: %s" % (where, e))


def _parse(text, where):
    values = _json_stream(text, where) if text.lstrip().startswith(("{", "[")) else _yaml_docs(text, where)
    out = []
    for v in values:
        for obj in (v if isinstance(v, list) else [v]):
            if isinstance(obj, dict) and "schema" in obj:   # an object without a schema is not config
                out.append(obj)
    return out


def load_fbc(path):
    """The config objects in a file or a folder, in file order. `-` reads standard input."""
    # Limit: this loads every config object at once, so memory grows with the index size.
    if path == "-":
        return _parse(sys.stdin.read(), "standard input")
    if os.path.isdir(path):
        out = []
        for base, dirs, files in os.walk(path):
            dirs.sort()
            for name in sorted(files):
                if name.endswith((".json", ".yaml", ".yml")):
                    out.extend(load_fbc(os.path.join(base, name)))
        return out
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise HeadError("%s: %s" % (path, e.strerror or e))
    return _parse(text, path)


def _version(docs, package, bundle):
    for d in docs:
        if d.get("schema") == "olm.bundle" and d.get("name") == bundle and d.get("package", package) == package:
            for p in d.get("properties") or []:
                value = p.get("value") if isinstance(p, dict) else None
                if isinstance(p, dict) and p.get("type") == "olm.package" and isinstance(value, dict) and value.get("version"):
                    return str(value["version"])
    return None


def channel_head(docs, package, channel):
    """(bundle name, version) of the channel's head. Raises HeadError."""
    found = [d for d in docs if d.get("schema") == "olm.channel" and d.get("package") == package
             and d.get("name") == channel]
    if not found:
        raise HeadError("no channel %s in package %s" % (channel, package))
    if len(found) > 1:
        raise HeadError("channel %s of package %s is defined %d times" % (channel, package, len(found)))
    entries = [e for e in found[0].get("entries") or [] if isinstance(e, dict) and e.get("name")]
    named = set()   # every entry another entry replaces or skips
    for e in entries:
        if e.get("replaces"):
            named.add(e["replaces"])
        named.update(e.get("skips") or [])
    heads = sorted({e["name"] for e in entries if e["name"] not in named})
    if not heads:
        raise HeadError("channel %s of package %s has no head: every entry is replaced or skipped" % (channel, package))
    if len(heads) > 1:
        raise HeadError("channel %s of package %s has two heads: %s" % (channel, package, ", ".join(heads)))
    version = _version(docs, package, heads[0])
    if not version:
        raise HeadError("the head %s has no version (no olm.package property in its bundle)" % heads[0])
    return heads[0], version


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print the head bundle and version of an operator channel.")
    ap.add_argument("--package", required=True)
    ap.add_argument("--channel", required=True)
    ap.add_argument("path", help="a file, a folder of file-based config, or - for standard input")
    args = ap.parse_args(argv)
    try:
        bundle, version = channel_head(load_fbc(args.path), args.package, args.channel)
    except HeadError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    print("%s %s" % (bundle, version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
