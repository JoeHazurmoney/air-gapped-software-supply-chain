"""The bundle's manifest, its schema check and its two views (story P1-F6-S2).

A bundle must describe itself, so the target can check it with no lookup back into the vetting
enclave. This module makes that description:
- `build` makes `bundle-manifest.json`'s document from the lock and the files the build wrote.
- `validate` checks it against `schema/bundle-manifest.schema.json`. This is the only module in
  the seed that imports `jsonschema`.
- `render_md` makes `BUNDLE.md` from `templates/bundle.md.tmpl`. `render_html` makes `BUNDLE.html`
  in code. The JSON is the authority. Both views come from it and add nothing.
- `write_sums` writes `BUNDLE-MANIFEST`, the `sha256sum` list, so one `sha256sum -c` covers the
  whole transfer.

The document's shape follows the pattern of wd2l's `packaging/release/manifest.py` and its schema
at commit `3afda90`. That commit is not in this repo, so nothing is copied from it.

What the caller (build_bundle.py) passes to `build`:
- `bundle`: `{"name", "target", "created", "lock_commit"}`, plus `"pipeline_url"` when there is
  one. `created` is UTC, as `YYYY-MM-DDTHH:MM:SSZ`. `lock_commit` is the manifests commit
  (LOCK_COMMIT). `build` moves it into the document's `source`.
- `lock`: the parsed lock. `source` takes its header fields. `source.lock_sha256` is the SHA-256
  of `lock_bytes`, the committed bytes that the bundle's `resolved.yaml` holds. Without `lock_bytes` it is the
  SHA-256 of `lockfile.dump(lock)`, which is the same only when the lock was committed as written.
- `files`: one row per file in the bundle that the lock names:
  `{"catalog", "bundle_path", "sha256", "size", "record"}`, plus `"store_name"` for an image.
  `bundle_path` is relative to the bundle root, with forward slashes. `record` is the vetting
  record in the bundle, `vetting/<name>.json`. A file under `ocp/` may leave `record` out: the
  re-mirrored archive, `isc.yaml` and `images.txt` have no record of their own. So may a GPG
  key under `raw/gpg-keys/`: the lock pins its sha256, and it has no record. A row for a
  catalog that is not in the lock is refused, because a bundle holds only the lock's items.
- `proofs`: `[{"name", "result", "file"}]`. `result` is `pass` or `fail`. `file` is the proof's
  output in the bundle, such as `proofs/dnf-read-<catalog>.txt`.
- `tools`: `{"createrepo_c", "dnf", "skopeo"}`, each a version string, plus `"oc_mirror"` when an
  entry has an `ocp` object (`validate` insists on it).
- `ocp` (optional, a keyword): `{catalog_id: {"namespace", "catalog_digest",
  "rebuilt_catalog_digest", "image_count", "records"}}` for the OpenShift entry, from the S4
  builder. `set_json` is copied from that lock entry's own `ocp.set_json`. The document gets it
  as that entry's `ocp` object. A catalog id that is not in the lock is refused.

The folder names use the lock entry's `catalog` id. The lock has no product id, so the document
has none either. Python 3.12, standard library, plus `yaml` through lockfile and `jsonschema` in
`validate`.
"""
import copy
import hashlib
import html
import json
import os
import string

import digests
import lockfile

SCHEMA_VERSION = 1
SUMS_NAME = "BUNDLE-MANIFEST"
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCHEMA_PATH = os.path.join(_BASE, "schema", "bundle-manifest.schema.json")
_TEMPLATE_PATH = os.path.join(_BASE, "templates", "bundle.md.tmpl")
_FILE_KEYS = ("bundle_path", "sha256", "size", "record", "store_name")
_BUNDLE_KEYS = ("name", "target", "created", "pipeline_url")


class ManifestError(ValueError):
    """The document does not match the schema. The message names the field and the problem."""


def _need(mapping, key, what):
    if key not in mapping:
        raise ValueError("%s is missing %r" % (what, key))
    return mapping[key]


def build(bundle, lock, files, proofs, tools, ocp=None, lock_bytes=None):
    """Return the manifest document. Nothing in the arguments is changed.

    It does not check the values. `validate` does. It raises ValueError for a file row that names
    a catalog the lock does not have, and for two rows with the same `bundle_path`.
    """
    entries = []
    by_catalog = {}
    for entry in lock.get("entries") or []:
        out = {"catalog": entry["catalog"], "mode": entry.get("mode"),
               "version": entry.get("pinned") if entry.get("mode") == "pinned" else None,
               "state": entry.get("state"), "files": []}
        entries.append(out)
        by_catalog[entry["catalog"]] = out
    for catalog, info in sorted((ocp or {}).items()):
        if catalog not in by_catalog:
            raise ValueError("an ocp block is for catalog %r, which is not in the lock" % (catalog,))
        locked = next(e for e in lock["entries"] if e["catalog"] == catalog)
        by_catalog[catalog]["ocp"] = dict(
            {"set_json": copy.deepcopy((locked.get("ocp") or {}).get("set_json"))}, **copy.deepcopy(info))
    seen = set()
    total = 0
    for row in files:
        catalog = _need(row, "catalog", "a file row")
        if catalog not in by_catalog:
            raise ValueError("file %r is for catalog %r, which is not in the lock"
                             % (row.get("bundle_path"), catalog))
        path = _need(row, "bundle_path", "a file row")
        if path in seen:
            raise ValueError("bundle_path %r is listed twice" % (path,))
        seen.add(path)
        by_catalog[catalog]["files"].append({k: copy.deepcopy(row[k]) for k in _FILE_KEYS if k in row})
        total += row.get("size") or 0
    for out in entries:
        out["files"].sort(key=lambda f: f["bundle_path"])
    return {
        "schema_version": SCHEMA_VERSION,
        "bundle": {k: bundle[k] for k in _BUNDLE_KEYS if k in bundle},
        "source": {
            "lock_commit": _need(bundle, "lock_commit", "bundle"),
            "lock_sha256": hashlib.sha256(lock_bytes if lock_bytes is not None
                                          else lockfile.dump(lock).encode("utf-8")).hexdigest(),
            "system": lock.get("system"),
            "manifest_sha256": lock.get("manifest_sha256"),
            "catalog_commit": lock.get("catalog_commit"),
            "approved_index_commit": lock.get("approved_index_commit"),
        },
        "entries": entries,
        "proofs": copy.deepcopy(list(proofs)),
        "tools": copy.deepcopy(tools),
        "totals": {"files": len(seen), "bytes": total},
    }


def validate(doc):
    """Raise ManifestError when `doc` does not match the schema. Return None when it does."""
    import jsonschema  # here and nowhere else in the seed: only the job image has it

    with open(_SCHEMA_PATH, encoding="utf-8") as fh:
        schema = json.load(fh)
    error = jsonschema.exceptions.best_match(jsonschema.Draft202012Validator(schema).iter_errors(doc))
    if error is not None:
        where = "/".join(str(p) for p in error.absolute_path) or "(top)"
        raise ManifestError("bundle-manifest.json: %s: %s" % (where, error.message))
    # The schema can't say "required when some entry has ocp" cleanly, so it is checked here.
    if any("ocp" in e for e in doc["entries"]) and "oc_mirror" not in doc["tools"]:
        raise ManifestError("bundle-manifest.json: tools: an entry has an ocp object, so tools.oc_mirror is required")


# Markdown and HTML, built from the document only. ---------------------------------------------

def _md(text):
    """Make text safe in a Markdown table cell or heading: no HTML, no stray pipe, no new line."""
    text = html.escape("" if text is None else str(text), quote=False)
    for char in ("\\", "|", "`"):
        text = text.replace(char, "\\" + char)
    return " ".join(text.split())


def _num(n):
    return "{:,}".format(n)


def _table(head, rows):
    if not rows:
        return "None."
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join(" --- " for _ in head) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _source_rows(doc):
    src = doc["source"]
    return [("Lock commit", src["lock_commit"]), ("Lock SHA-256", src["lock_sha256"]),
            ("System", src["system"]), ("Manifest SHA-256", src["manifest_sha256"]),
            ("Catalog commit", src["catalog_commit"]),
            ("Approved index commit", src["approved_index_commit"])]


def render_md(doc):
    """Return BUNDLE.md for `doc`."""
    with open(_TEMPLATE_PATH, encoding="utf-8") as fh:
        template = string.Template(fh.read())
    bundle = doc["bundle"]
    pipeline = bundle.get("pipeline_url")
    source = _source_rows(doc) + ([("Pipeline", pipeline)] if pipeline else [])
    contents = []
    for entry in doc["entries"]:
        contents.append("### %s\n\nMode: %s. Version: %s. State: %s."
                        % (_md(entry["catalog"]), _md(entry["mode"]),
                           _md(entry["version"]) if entry["version"] is not None else "(channel)",
                           _md(entry["state"])))
        if "ocp" in entry:
            o = entry["ocp"]
            contents.append(_table(("OpenShift set", "Value"), [
                ("Namespace", _md(o["namespace"])), ("Catalog digest", _md(o["catalog_digest"])),
                ("Rebuilt catalog digest", _md(o["rebuilt_catalog_digest"])),
                ("Images", _num(o["image_count"]))]))
        rows = [(_md(f["bundle_path"]), _num(f["size"]), _md(f["sha256"]),
                 _md(f.get("record", "(none)"))) for f in entry["files"]]
        contents.append(_table(("Path", "Size", "SHA-256", "Record"), rows))
    return template.substitute(
        name=_md(bundle["name"]), target=_md(bundle["target"]), created=_md(bundle["created"]),
        files=_num(doc["totals"]["files"]), bytes=_num(doc["totals"]["bytes"]),
        source=_table(("What", "Value"), [(a, _md(b)) for a, b in source]),
        tools=_table(("Tool", "Version"), [(_md(k), _md(v)) for k, v in sorted(doc["tools"].items())]),
        proofs=_table(("Proof", "Result", "File"),
                      [(_md(p["name"]), _md(p["result"]), _md(p["file"])) for p in doc["proofs"]]),
        contents="\n\n".join(contents))


_CSS = ("body{font:15px/1.5 system-ui,sans-serif;max-width:68rem;margin:2rem auto;padding:0 1rem;"
        "color:#1b1b1b;background:#fff}h1,h2,h3{line-height:1.2}table{border-collapse:collapse;"
        "width:100%;margin:.5rem 0 1.5rem}th,td{border:1px solid #bbb;padding:.25rem .5rem;"
        "text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eee}"
        "td.n{text-align:right}code{font-family:ui-monospace,monospace;font-size:.9em}"
        ".pass{color:#0a6b2d;font-weight:600}.fail{color:#b00020;font-weight:600}")


def _h(text):
    return html.escape("" if text is None else str(text))


def _html_table(head, rows):
    if not rows:
        return "<p>None.</p>"
    out = ["<table>", "<tr>" + "".join("<th>%s</th>" % _h(c) for c in head) + "</tr>"]
    out += ["<tr>" + "".join(cells) + "</tr>" for cells in rows]
    out.append("</table>")
    return "\n".join(out)


def render_html(doc):
    """Return BUNDLE.html for `doc`: escaped text, inline CSS, no script."""
    bundle = doc["bundle"]
    pipeline = bundle.get("pipeline_url")
    source = _source_rows(doc) + ([("Pipeline", pipeline)] if pipeline else [])
    parts = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Bundle %s</title>" % _h(bundle["name"]), "<style>%s</style>" % _CSS, "</head>", "<body>",
        "<h1>Bundle %s</h1>" % _h(bundle["name"]),
        "<p>This bundle is for <strong>%s</strong>. It was built on %s (UTC). It holds %s files, %s bytes in all.</p>"
        % (_h(bundle["target"]), _h(bundle["created"]), _num(doc["totals"]["files"]),
           _num(doc["totals"]["bytes"])),
        "<p>To check it, run <code>sha256sum -c BUNDLE-MANIFEST</code> in the bundle folder. "
        "The same facts are in <code>bundle-manifest.json</code>, which is the authority.</p>",
        "<h2>Built from</h2>",
        _html_table(("What", "Value"), [("<td>%s</td>" % _h(a), "<td><code>%s</code></td>" % _h(b))
                                        for a, b in source]),
        "<h2>Tools</h2>",
        _html_table(("Tool", "Version"), [("<td>%s</td>" % _h(k), "<td>%s</td>" % _h(v))
                                          for k, v in sorted(doc["tools"].items())]),
        "<h2>Proofs</h2>",
        _html_table(("Proof", "Result", "File"),
                    [("<td>%s</td>" % _h(p["name"]),
                      '<td class="%s">%s</td>' % ("pass" if p["result"] == "pass" else "fail", _h(p["result"])),
                      "<td>%s</td>" % _h(p["file"])) for p in doc["proofs"]]),
        "<h2>Contents</h2>",
    ]
    for entry in doc["entries"]:
        version = _h(entry["version"]) if entry["version"] is not None else "(channel)"
        parts.append("<h3>%s</h3>" % _h(entry["catalog"]))
        parts.append("<p>Mode: %s. Version: %s. State: %s.</p>" % (_h(entry["mode"]), version, _h(entry["state"])))
        if "ocp" in entry:
            o = entry["ocp"]
            parts.append(_html_table(("OpenShift set", "Value"), [
                ("<td>Namespace</td>", "<td>%s</td>" % _h(o["namespace"])),
                ("<td>Catalog digest</td>", "<td><code>%s</code></td>" % _h(o["catalog_digest"])),
                ("<td>Rebuilt catalog digest</td>", "<td><code>%s</code></td>" % _h(o["rebuilt_catalog_digest"])),
                ("<td>Images</td>", "<td>%s</td>" % _num(o["image_count"]))]))
        parts.append(_html_table(("Path", "Size", "SHA-256", "Record"),
                                 [("<td>%s</td>" % _h(f["bundle_path"]),
                                   '<td class="n">%s</td>' % _num(f["size"]),
                                   "<td><code>%s</code></td>" % _h(f["sha256"]),
                                   "<td>%s</td>" % _h(f.get("record", "(none)"))) for f in entry["files"]]))
    parts += ["</body>", "</html>", ""]
    return "\n".join(parts)


# BUNDLE-MANIFEST --------------------------------------------------------------------------------

def _sum_of(path, alg):
    digest = hashlib.new(alg)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sums_name(alg="sha256"):
    """The list's file name: `BUNDLE-MANIFEST` for sha256, `BUNDLE-MANIFEST.<alg>` for an extra one."""
    return SUMS_NAME if alg == "sha256" else "%s.%s" % (SUMS_NAME, alg)


def write_sums(root, alg="sha256"):
    """Write the checksum list for `alg` in `root` and return its text.

    For `sha256` it writes `BUNDLE-MANIFEST` and lists every file under `root` but itself. For
    `sha384` or `sha512` it writes `BUNDLE-MANIFEST.<alg>` and leaves out every `BUNDLE-MANIFEST*`
    file: itself, `BUNDLE-MANIFEST` and the other extra lists. So all extra lists name the same
    paths, and the import station can compare them with `BUNDLE-MANIFEST` less its extra lists.
    Files are sorted by path and written as `<hex>  <path>`. Paths are relative to `root` with
    forward slashes, so `<alg>sum -c <list>` run in `root` works. Write the extra lists first:
    the SHA-256 list then covers them. A name with a backslash or a new line is refused
    (ValueError): the sum tools would need escaping.
    """
    if alg != "sha256" and alg not in digests.KNOWN:
        raise ValueError("unknown digest algorithm %r" % (alg,))
    own = sums_name(alg)
    extra = alg != "sha256"
    paths = []
    for folder, _dirs, names in os.walk(root):
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            if rel == own or (extra and (rel == SUMS_NAME or rel.startswith(SUMS_NAME + "."))):
                continue
            if "\\" in rel or "\n" in rel or "\r" in rel:
                raise ValueError("a file name %ssum can't list without escaping: %r" % (alg, rel))
            paths.append(rel)
    paths.sort()
    text = "".join("%s  %s\n" % (_sum_of(os.path.join(root, *p.split("/")), alg), p) for p in paths)
    with open(os.path.join(root, own), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return text
