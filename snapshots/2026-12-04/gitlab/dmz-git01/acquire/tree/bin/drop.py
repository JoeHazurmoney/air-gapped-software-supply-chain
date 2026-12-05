#!/usr/bin/env python3
"""Build and check the drops the DMZ acquire pipeline sends to the intake (stories P1-F2-S5, P1-F2-S8, P1-F1-S5).

Each kind of content makes its own drop, a folder tree named
`drop-<yyyymmdd>-<pipeline iid>-<eco>` (the date is the pipeline's creation time in UTC).
The kinds are oci, rpm, raw, feed, ocp and catalog. The catalog drop holds one git bundle,
`content/catalog/dmz-catalog-<commit12>.bundle`, and its record, `records/catalog/dmz-catalog.json`:

    drop-20261123-57-rpm/
      content/<eco>/...        the verified vendor files, under their real names
      evidence/<eco>/...       oci and rpm only: the vendor's keys, signatures and index manifests,
                               each with its own record (`ecosystem: "evidence"`) for vetting to re-check
      records/<eco>/...json    one acquisition record per file or image
      SHA256SUMS               `sha256sum` format, every file except itself

Each acquire job builds its kind's part (content/<eco>/, evidence/<eco>/ and records/<eco>/), checks it,
uploads it, then seals its own drop: it checks the list again and uploads SHA256SUMS last.
A drop with no SHA256SUMS is never complete. A job whose kind has nothing new has an empty
part, so it makes no drop: `empty` reports that and the job ends.

The checks are plain functions so the unit tests can feed them lists and small folders.
Four commands use them:

    part --dir D --eco E --candidates C --out part-E.json   check a part and list its files
    push --dir D --list part-E.json                          upload a part's files
    seal --list part-E.json --candidates C --out SHA256SUMS  check, write and upload SHA256SUMS
    empty --list part-E.json                                 exit 0 and say so if the part has no files

`empty` exits 0 for a part with no files, 1 for a part with files, and 2 (with `ERROR <CODE>`)
for a list it cannot read, so a CI `if` can never take a broken list for "nothing new".

The upload settings come from INTAKE_URL, INTAKE_USER, INTAKE_TOKEN and INTAKE_CA.
DROP_BUDGET_GIB may lower the budget. Every check fails with a DropError and a code,
so a job prints `ERROR <CODE> ...` and exits 1.
"""
import argparse
import base64
import datetime
import hashlib
import http.client
import json
import math
import os
import re
import ssl
import sys
import urllib.parse

GIB = 1073741824

# One path segment. This is a second copy of the pattern in `intake_path_regex`
# in lab/inventory/group_vars/nexus_servers.yml (the gateway's own check).
# Keep the two the same: a name we accept but the gateway refuses fails the upload.
SEGMENT_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}")
# The drop ID counts as one of the eight.
MAX_SEGMENTS = 8
MAX_SEGMENT_LEN = 120
# The kinds of content, one drop each.
ECOS = ("oci", "rpm", "raw", "feed", "ocp", "catalog")


class DropError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def drop_id(env, eco):
    if eco not in ECOS:
        raise DropError("BAD_ECO", "%r is not one of %s" % (eco, ", ".join(ECOS)))
    iid = env.get("CI_PIPELINE_IID") or ""
    created = env.get("CI_PIPELINE_CREATED_AT") or ""
    if not (iid.isascii() and iid.isdigit()):
        raise DropError("NO_PIPELINE", "CI_PIPELINE_IID is missing or not a number")
    try:
        when = datetime.datetime.fromisoformat(created)
    except ValueError:
        raise DropError("NO_PIPELINE", "CI_PIPELINE_CREATED_AT is missing or not a time: %r" % created)
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return "drop-%s-%s-%s" % (when.astimezone(datetime.timezone.utc).strftime("%Y%m%d"), iid, eco)


def check_path(drop, rel):
    """Refuse a path the gateway would, before anything is uploaded."""
    if not SEGMENT_RE.fullmatch(drop or ""):
        raise DropError("BAD_PATH", "the drop ID %r is not an allowed name" % (drop,))
    segments = rel.split("/")
    for seg in segments:
        if len(seg) > MAX_SEGMENT_LEN:
            raise DropError("NAME_TOO_LONG", "%s: a name is %d characters; the limit is %d"
                            % (rel, len(seg), MAX_SEGMENT_LEN))
        if not SEGMENT_RE.fullmatch(seg):
            raise DropError("BAD_PATH", "%r: %r is not an allowed name" % (rel, seg))
    if len(segments) + 1 > MAX_SEGMENTS:
        raise DropError("BAD_PATH", "%s: %d folders deep with the drop's; the limit is %d"
                        % (rel, len(segments) + 1, MAX_SEGMENTS))


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# Only these kinds carry evidence.
EVIDENCE_ECOS = ("oci", "rpm")


def _allowed_prefixes(eco):
    allowed = ["content/%s/" % eco]
    if eco in EVIDENCE_ECOS:
        allowed.append("evidence/%s/" % eco)
    allowed.append("records/%s/" % eco)
    return tuple(allowed)


def scan_part(part_dir, eco):
    """List every file in a part folder. A part may only hold its own ecosystem's folders."""
    allowed = _allowed_prefixes(eco)
    entries = []
    for base, _dirs, files in os.walk(part_dir):
        for name in files:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, part_dir).replace(os.sep, "/")
            if not rel.startswith(allowed):
                raise DropError("OUTSIDE_PART", "%s is not under %s" % (rel, " or ".join(allowed)))
            entries.append({"path": rel, "sha256": _sha256_file(full), "size": os.path.getsize(full)})
    return sorted(entries, key=lambda e: e["path"])


def load_records(entries, root):
    records = []
    for e in entries:
        if e["path"].startswith("records/"):
            try:
                with open(os.path.join(root, *e["path"].split("/")), encoding="utf-8") as f:
                    rec = json.load(f)
            except ValueError as err:
                raise DropError("BAD_RECORD", "%s is not valid JSON: %s" % (e["path"], err))
            if not isinstance(rec, dict):
                raise DropError("BAD_RECORD", "%s is not a JSON object" % e["path"])
            records.append(rec)
    return records


def _prefixes(path):
    """The path and each parent folder, so a record's drop_path is a set lookup."""
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


_ARCHIVE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def check_archives(entries, rec, dpath):
    """An ocp record names its tar files. The files under drop_path must be exactly those, with those hashes."""
    archives = rec.get("archives")
    named = {}
    if isinstance(archives, list):
        for a in archives:
            ok = (isinstance(a, dict) and isinstance(a.get("name"), str) and _ARCHIVE_NAME.fullmatch(a["name"])
                  and isinstance(a.get("sha256"), str) and _HEX64.fullmatch(a["sha256"])
                  and isinstance(a.get("size_bytes"), int) and not isinstance(a["size_bytes"], bool)
                  and a["size_bytes"] >= 0 and a["name"] not in named)
            if not ok:
                named = {}
                break
            named[a["name"]] = a
    if not named:
        raise DropError("ARCHIVES_MISSING", "%s: the record has no usable archives list (name, sha256, size_bytes)"
                        % dpath)
    prefix = dpath + "/"
    have = {e["path"][len(prefix):]: e for e in entries if e["path"].startswith(prefix)}
    missing = sorted(set(named) - set(have))
    if missing:
        raise DropError("ARCHIVE_MISSING", "%s: the record names %s, which is not in the drop" % (dpath, missing[0]))
    unlisted = sorted(set(have) - set(named))
    if unlisted:
        raise DropError("ARCHIVE_UNLISTED", "%s: %s is in the drop but the record does not name it"
                        % (dpath, unlisted[0]))
    for name in sorted(named):
        if have[name]["sha256"] != named[name]["sha256"] or have[name]["size"] != named[name]["size_bytes"]:
            raise DropError("ARCHIVE_MISMATCH", "%s: %s differs from the record's sha256 or size" % (dpath, name))


# What each evidence role's file is called. A second copy of FILES in evidence.py, because the
# scripts do not import each other; a test keeps the two the same.
EVIDENCE_FILES = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
                  "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc",
                  "gpg-metadata-key": "gpg-metadata-key.asc"}


def check_evidence(rec, dpath, entries_by_path, images=frozenset()):
    """An evidence record names one file, in its own folder, under the name its role has.

    Vetting finds evidence by role and path, so a file filed under the wrong role, folder or
    product would make it check the wrong bytes. The record's digest and size must also be the
    ones SHA256SUMS will list for the file. An oci folder is `<product_id>--<16 hex>` and must have
    an oci image record of that product in the drop: `images` is the set of (product_id, drop_path)
    of those records. rpm gets no such tie, as the intake's check_evidence says.
    """
    role = rec.get("evidence_role")
    want = EVIDENCE_FILES.get(role) if isinstance(role, str) else None
    if want is None:
        raise DropError("EVIDENCE_MISMATCH", "%s: evidence_role %r is not one of %s"
                        % (dpath, role, ", ".join(EVIDENCE_FILES)))
    eco = rec.get("evidence_for")
    pid = rec.get("product_id")
    if eco not in EVIDENCE_ECOS or not isinstance(pid, str) or not pid:
        raise DropError("EVIDENCE_MISMATCH", "%s: evidence_for must be oci or rpm, with a product_id" % dpath)
    parts = dpath.split("/")
    if len(parts) != 4 or parts[0] != "evidence" or parts[1] != eco:
        raise DropError("EVIDENCE_MISMATCH", "%s: an evidence file sits at evidence/%s/<name>/<file>" % (dpath, eco))
    name = parts[2]
    if not (name == pid if eco == "rpm" else re.fullmatch(re.escape(pid) + "--[0-9a-f]{16}", name)):
        raise DropError("EVIDENCE_MISMATCH", "%s: the folder %s does not belong to product %s" % (dpath, name, pid))
    if eco == "oci" and (pid, "content/oci/" + name) not in images:
        raise DropError("EVIDENCE_MISMATCH", "%s: the drop has no oci image record for %s" % (dpath, name))
    if parts[3] != want:
        raise DropError("EVIDENCE_MISMATCH", "%s: the role %s names a file called %s" % (dpath, role, want))
    listed = entries_by_path.get(dpath)
    if listed is None:
        raise DropError("EVIDENCE_MISMATCH", "%s: the record's file is not in the drop" % dpath)
    size = rec.get("size_bytes")
    if rec.get("digest") != "sha256:" + listed["sha256"] or size != listed["size"] or isinstance(size, bool):
        raise DropError("EVIDENCE_MISMATCH", "%s: the record's digest or size differs from the file's" % dpath)


def check_coverage(entries, records):
    """Every content or evidence file belongs to exactly one record, and every record has its file."""
    # Sets and counts, not nested loops: an EPEL-sized drop has about 26,000 files.
    by_path = {e["path"]: e for e in entries}
    paths = set(by_path)
    exists = set()
    for p in paths:
        exists.update(_prefixes(p))
    owners = {}
    into_evidence = []
    # Only str pairs: a list or dict value is not hashable, and other checks give those records their own code
    images = {(r["product_id"], r["drop_path"]) for r in records if r.get("ecosystem") == "oci"
              and isinstance(r.get("product_id"), str) and isinstance(r.get("drop_path"), str)}
    for rec in records:
        dpath = rec.get("drop_path")
        if not dpath or not isinstance(dpath, str):
            raise DropError("NO_DROP_PATH", "a record for %s has no drop_path" % rec.get("product_id", "?"))
        if dpath not in exists:
            raise DropError("DROP_PATH_MISSING", "%s: no such file or folder in the drop" % dpath)
        owners[dpath] = owners.get(dpath, 0) + 1
        if rec.get("ecosystem") == "evidence":
            check_evidence(rec, dpath, by_path, images)
        elif dpath == "evidence" or dpath.startswith("evidence/"):
            into_evidence.append(dpath)   # refused below, after the coverage checks, as the intake orders them
        if rec.get("ecosystem") == "ocp":
            check_archives(entries, rec, dpath)
        if rec.get("ecosystem") == "oci":
            # The image is useless without its layout files and every blob it names.
            need = [dpath + "/oci-layout", dpath + "/index.json"]
            content = rec.get("content") or []
            if not isinstance(content, list):
                raise DropError("BAD_RECORD", "%s: content is not a list" % dpath)
            for item in content:
                digest = item.get("digest") if isinstance(item, dict) else None
                if not isinstance(digest, str) or not digest:
                    raise DropError("BAD_RECORD", "%s: a content item has no digest" % dpath)
                need.append("%s/blobs/sha256/%s" % (dpath, digest.split(":", 1)[-1]))
            for n in need:
                if n not in paths:
                    raise DropError("IMAGE_INCOMPLETE", "%s: %s is missing" % (dpath, n[len(dpath) + 1:]))
    for e in entries:
        if not e["path"].startswith(("content/", "evidence/")):
            continue
        n = sum(owners.get(pre, 0) for pre in _prefixes(e["path"]))
        if n == 0:
            raise DropError("UNCOVERED_FILE", "%s belongs to no record" % e["path"])
        if n > 1:
            raise DropError("DOUBLY_COVERED_FILE", "%s belongs to %d records" % (e["path"], n))
    if into_evidence:
        # Only an evidence record may own a file under evidence/ (the intake refuses the same)
        raise DropError("EVIDENCE_MISMATCH", "%s: only an evidence record may point into evidence/" % into_evidence[0])


def effective_budget(catalog_gib, override):
    """The override may only lower the catalog's budget, so a typo can't raise it."""
    if override is None:
        return catalog_gib
    try:
        value = float(override)
    except ValueError:
        raise DropError("BAD_BUDGET", "DROP_BUDGET_GIB is not a number: %r" % override)
    if not math.isfinite(value) or value <= 0:
        raise DropError("BAD_BUDGET", "DROP_BUDGET_GIB must be above zero: %r" % override)
    return min(catalog_gib, value)


def catalog_budget(candidates_yaml):
    import yaml
    try:
        data = yaml.safe_load(candidates_yaml)
    except yaml.YAMLError as err:
        raise DropError("BAD_CATALOG", "candidates.yaml is not valid YAML: %s" % err)
    value = data.get("budget_gib") if isinstance(data, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DropError("BAD_CATALOG", "candidates.yaml has no numeric budget_gib: %r" % (value,))
    return value


def check_budget(entries, budget_gib):
    total = sum(e["size"] for e in entries)
    if total > budget_gib * GIB:
        # Bytes too, so an overrun of one byte can be seen.
        raise DropError("OVER_BUDGET", "the drop is %d bytes (%.2f GiB); the budget is %d bytes (%.2f GiB)"
                        % (total, total / GIB, int(budget_gib * GIB), budget_gib))


def sha256sums(entries):
    lines = ["%s  %s" % (e["sha256"], e["path"])
             for e in sorted(entries, key=lambda e: e["path"]) if e["path"] != "SHA256SUMS"]
    return "".join(line + "\n" for line in lines)


PUSH_TIMEOUT = 300   # seconds; a stalled intake fails the job instead of holding it until GitLab's timeout


def push(root, entries, intake_url, user, password, cafile, drop, connect=None):
    """PUT each file to the intake, in list order. The first failure stops it: no retries."""
    url = urllib.parse.urlsplit(intake_url)
    host = url.hostname
    port = url.port or 443
    base = url.path.rstrip("/")
    if connect is None:
        # Hostname checking stays on: the intake's certificate has an IP SAN.
        ctx = ssl.create_default_context(cafile=cafile)

        def connect(h, p):
            return http.client.HTTPSConnection(h, p, context=ctx, timeout=PUSH_TIMEOUT)
    # Built by hand so the password is never in a URL.
    auth = "Basic " + base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
    sent = 0
    for e in entries:
        rel = e["path"]
        # Not percent-encoded: the gateway's allow-list needs + ~ ^ to arrive as they are.
        target = "%s/%s/%s" % (base, drop, rel)
        full = os.path.join(root, *rel.split("/"))
        # SHA256SUMS vouches for the listed bytes, so a file that changed since the part step is not sent.
        try:
            actual = os.path.getsize(full)
        except OSError as err:
            raise DropError("LIST_MISMATCH", "%s: cannot read it (%s)" % (rel, err.strerror or type(err).__name__))
        if actual != e["size"]:
            raise DropError("LIST_MISMATCH", "%s is %d bytes; the part list says %d" % (rel, actual, e["size"]))
        conn = None
        try:
            conn = connect(host, port)
            conn.putrequest("PUT", target, skip_accept_encoding=True)
            conn.putheader("Authorization", auth)
            conn.putheader("Content-Length", str(actual))   # the size just checked
            conn.putheader("Content-Type", "application/octet-stream")
            conn.endheaders()
            with open(full, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    conn.send(block)
            resp = conn.getresponse()
            resp.read()
            status = resp.status
        except (OSError, http.client.HTTPException) as err:
            raise DropError("PUSH_FAILED", "%s: the upload failed (%s)" % (rel, type(err).__name__))
        finally:
            if conn is not None:
                conn.close()
        if status != 201:
            raise DropError("PUSH_FAILED", "%s: the intake answered %d, not 201" % (rel, status))
        sent += 1
    return sent


def _budget(candidates_path, env):
    try:
        with open(candidates_path, encoding="utf-8") as f:
            text = f.read()
    except OSError as err:
        raise DropError("BAD_CATALOG", "cannot read %s: %s" % (candidates_path, err.strerror or err))
    # An empty variable means unset: a CI file may define it as "".
    return effective_budget(catalog_budget(text), env.get("DROP_BUDGET_GIB") or None)


def _read_list(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        raise DropError("BAD_LIST", "cannot read %s: %s" % (path, err))
    ok = (isinstance(data, dict) and isinstance(data.get("drop"), str) and isinstance(data.get("eco"), str)
          and isinstance(data.get("files"), list))
    for e in data["files"] if ok else ():
        if not (isinstance(e, dict) and isinstance(e.get("path"), str) and isinstance(e.get("sha256"), str)
                and isinstance(e.get("size"), int) and not isinstance(e.get("size"), bool)):
            ok = False
    if not ok:
        raise DropError("BAD_LIST", "%s is not a part list" % path)
    return data


def _upload_settings(env):
    for key in ("INTAKE_URL", "INTAKE_USER", "INTAKE_TOKEN"):
        if not env.get(key):
            raise DropError("NO_INTAKE", "%s is not set" % key)
    return env["INTAKE_URL"], env["INTAKE_USER"], env["INTAKE_TOKEN"], env.get("INTAKE_CA") or None


def _cmd_part(args, env):
    drop = drop_id(env, args.eco)
    budget = _budget(args.candidates, env)
    entries = scan_part(args.dir, args.eco)
    for e in entries:
        check_path(drop, e["path"])
    check_coverage(entries, load_records(entries, args.dir))
    check_budget(entries, budget)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"drop": drop, "eco": args.eco, "files": entries}, f, indent=1)
        f.write("\n")
    print("OK part %s: %d files, %.2f GiB" % (args.eco, len(entries), sum(e["size"] for e in entries) / GIB))


def _cmd_push(args, env, connect):
    data = _read_list(args.list)
    for e in data["files"]:
        check_path(data["drop"], e["path"])
    url, user, token, ca = _upload_settings(env)
    n = push(args.dir, data["files"], url, user, token, ca, data["drop"], connect=connect)
    print("OK pushed %d files to %s" % (n, data["drop"]))


def _cmd_seal(args, env, connect):
    data = _read_list(args.list)
    eco = data["eco"]
    drop = drop_id(env, eco)
    if data["drop"] != drop:
        raise DropError("DROP_MISMATCH", "the list is for %s; this pipeline's %s drop is %s"
                        % (data["drop"], eco, drop))
    allowed = _allowed_prefixes(eco)
    for e in data["files"]:
        if not e["path"].startswith(allowed):
            raise DropError("OUTSIDE_PART", "%s is not under %s" % (e["path"], " or ".join(allowed)))
    entries = data["files"]
    for e in entries:
        check_path(drop, e["path"])
    check_budget(entries, _budget(args.candidates, env))
    # This job has the records but not the content. The records must be the ones the part listed.
    for e in entries:
        if e["path"].startswith("records/"):
            try:
                got = _sha256_file(os.path.join(args.root, *e["path"].split("/")))
            except OSError:
                raise DropError("RECORD_MISMATCH", "%s is not in the records artifacts" % e["path"])
            if got != e["sha256"]:
                raise DropError("RECORD_MISMATCH", "%s differs from the record its part listed" % e["path"])
    check_coverage(entries, load_records(entries, args.root))
    if os.path.basename(args.out) != "SHA256SUMS":
        raise DropError("BAD_OUT", "--out must be a file named SHA256SUMS")
    settings = None if args.no_push else _upload_settings(env)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(sha256sums(entries))
    if settings:
        url, user, token, ca = settings
        sums = {"path": "SHA256SUMS", "sha256": _sha256_file(args.out), "size": os.path.getsize(args.out)}
        push(os.path.dirname(os.path.abspath(args.out)), [sums], url, user, token, ca, drop, connect=connect)
    print("OK sealed %s: %d files, %.2f GiB" % (drop, len(entries), sum(e["size"] for e in entries) / GIB))


def _cmd_empty(args):
    """Exit 0 and say so for a part with no files; exit 1, silently, for a part with files."""
    data = _read_list(args.list)
    if data["files"]:
        return 1
    print("NOTHING NEW %s" % data["eco"])
    return 0


def main(argv=None, env=None, connect=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description="Build, check and upload the drop.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("part", help="check one ecosystem's part and list its files")
    p.add_argument("--dir", required=True)
    p.add_argument("--eco", required=True, choices=ECOS)
    p.add_argument("--candidates", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("push", help="upload a part's files")
    p.add_argument("--dir", required=True)
    p.add_argument("--list", required=True)
    p = sub.add_parser("seal", help="check one part's drop, write SHA256SUMS and upload it")
    p.add_argument("--list", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--root", default=".", help="the folder that holds records/ from the acquire jobs")
    p.add_argument("--no-push", action="store_true")
    p = sub.add_parser("empty", help="exit 0 if the part has no files (nothing new), 1 if it has")
    p.add_argument("--list", required=True)
    args = ap.parse_args(argv)
    # `empty` is used as an `if` condition, so its failures can't share exit code 1 with "has files".
    failed = 2 if args.cmd == "empty" else 1
    try:
        if args.cmd == "empty":
            return _cmd_empty(args)
        if args.cmd == "part":
            _cmd_part(args, env)
        elif args.cmd == "push":
            _cmd_push(args, env, connect)
        else:
            _cmd_seal(args, env, connect)
    except DropError as err:
        print("ERROR %s %s" % (err.code, err))
        return failed
    except OSError as err:
        # An unreadable record, an unwritable --out: report it like any other failure.
        print("ERROR IO_ERROR %s: %s" % (err.filename or "", err.strerror or type(err).__name__))
        return failed
    return 0


if __name__ == "__main__":
    sys.exit(main())
