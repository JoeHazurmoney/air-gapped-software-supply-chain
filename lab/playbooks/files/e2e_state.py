#!/usr/bin/env python3
"""The clock window and the catalog drift check for the end-to-end run (story P1-F2-S7).

Two jobs, both read-only, both printed as JSON:

    e2e_state.py window --now 2026-11-28T10:00:00Z --minutes 90 [--cross-rule]
    e2e_state.py drift --local /work --remote tree.json --change catalog/entries/x.yaml ... [--ignore 'catalog/*.md']

`window` says whether a phase of <minutes> fits. The lab has quiet hours, 01:40 to 02:20 UTC
(backups and the nightly runs), and a phase must not touch them. With --cross-rule a phase
must also not cross 02:00 UTC: the acquire and intake checks read the day's runs, and a new
day in the middle of one confuses what they count. A phase that ends exactly when a span
starts, or starts exactly when one ends, is fine. When the phase doesn't fit, the text names
the next start that does.

`drift` compares the lab copy's `catalog/` folder (under --local) with the DMZ's `main`, using
git blob ids from the tree API (`/repository/tree?path=catalog&recursive=true`), so nothing
large is downloaded. The run is only a proof of a catalog somebody reviewed if the copy is the
same as `main`, except for the files this run is about to change, and each of those must
really differ. --ignore <glob>... skips paths such as prose docs (`catalog/*.md`): the acquire
run never reads them, and they can only reach the DMZ by their own MR. A skipped difference is
still listed, as `ignored`. A change file is never skipped.

Both commands exit 0 when ok, 1 when not, and 2 on input they can't use. Python 3.12, standard library.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone

# Times are UTC; the stamps in the messages end in Z for that.
QUIET = [("01:40", "02:20")]
NO_CROSS = ["02:00"]
ROOT = "catalog"   # the folder drift compares


def _hm(text):
    h, m = text.split(":")
    return time(int(h), int(m))


def _at(day, text):
    return datetime.combine(day, _hm(text), tzinfo=timezone.utc)


def _stamp(when):
    return when.strftime("%Y-%m-%dT%H:%MZ")


def _days(start, end):
    d = start.date() - timedelta(days=1)
    while d <= end.date() + timedelta(days=1):
        yield d
        d += timedelta(days=1)


def _problem(start, minutes, cross_rule):
    """The reason [start, start + minutes] is refused, or None."""
    end = start + timedelta(minutes=minutes)
    for day in _days(start, end):
        for a, b in QUIET:
            qa, qb = _at(day, a), _at(day, b)
            if start < qb and end > qa:
                return "%s to %s overlaps the quiet span %s to %s" % (_stamp(start), _stamp(end), _stamp(qa), _stamp(qb))
        if cross_rule:
            for t in NO_CROSS:
                at = _at(day, t)
                if start < at < end:
                    return "%s to %s crosses %s" % (_stamp(start), _stamp(end), _stamp(at))
    return None


def window(now, minutes, cross_rule=False):
    """(True, text) when [now, now + minutes] touches no quiet span, else (False, text with the next start that fits)."""
    if now.tzinfo is None:
        raise ValueError("now must have a time zone")
    if minutes <= 0:
        raise ValueError("minutes must be more than 0")
    now = now.astimezone(timezone.utc)
    why = _problem(now, minutes, cross_rule)
    if why is None:
        return True, "ok: %s to %s fits" % (_stamp(now), _stamp(now + timedelta(minutes=minutes)))
    # The next start is the end of a quiet span, or (with the cross rule) a no-cross time itself.
    candidates = []
    for day in _days(now, now + timedelta(days=2)):
        candidates += [_at(day, b) for _, b in QUIET]
        if cross_rule:
            candidates += [_at(day, t) for t in NO_CROSS]
    for c in sorted(set(candidates)):
        if c > now and _problem(c, minutes, cross_rule) is None:
            return False, "refused: %s. The next start that fits is %s" % (why, _stamp(c))
    return False, "refused: %s. No start time fits a phase of %d minutes" % (why, minutes)


def blob_id(data):
    """The id git gives a file's bytes."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _local_blobs(local_dir):
    out = {}
    base = os.path.join(local_dir, ROOT)
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".pyc"):
                continue
            full = os.path.join(folder, name)
            rel = ROOT + "/" + os.path.relpath(full, base).replace(os.sep, "/")
            with open(full, "rb") as f:
                out[rel] = blob_id(f.read())
    return out


def _check_change_path(path):
    parts = path.split("/")
    if not (path.startswith(ROOT + "/") and all(p not in ("", ".", "..") for p in parts)):
        raise ValueError("%r is not a file path under %s/" % (path, ROOT))


def drift(local_dir, remote, change, ignore=()):
    """Compare <local_dir>/catalog with the tree API's list. Paths are from the repo root.

    `differ`, `only_local` and `only_remote` list every difference, the change files included.
    `unexpected` is the ones that are not change files. `ok` needs no unexpected difference, and
    every change file present locally and different from `main` (or new). A difference whose
    path matches a glob in `ignore` (and is not a change file) is left out of those lists and
    named in `ignored` instead.
    """
    for p in change:
        _check_change_path(p)
    local = _local_blobs(local_dir)
    far = {e["path"]: e["id"] for e in remote
           if e.get("type") == "blob" and e["path"].startswith(ROOT + "/")}
    only_local = sorted(set(local) - set(far))
    only_remote = sorted(set(far) - set(local))
    differ = sorted(p for p in set(local) & set(far) if local[p] != far[p])
    chg = set(change)
    skipped = {p for p in set(only_local) | set(only_remote) | set(differ)
               if p not in chg and any(fnmatch.fnmatchcase(p, g) for g in ignore)}
    only_local = [p for p in only_local if p not in skipped]
    only_remote = [p for p in only_remote if p not in skipped]
    differ = [p for p in differ if p not in skipped]
    out = {
        "only_local": only_local,
        "only_remote": only_remote,
        "differ": differ,
        "ignored": sorted(skipped),
        "unchanged_change_files": sorted(p for p in chg if p in local and p in far and local[p] == far[p]),
        "missing_change_files": sorted(p for p in chg if p not in local),
        "unexpected": sorted((set(only_local) | set(only_remote) | set(differ)) - chg),
    }
    out["ok"] = not (out["unexpected"] or out["unchanged_change_files"] or out["missing_change_files"])
    return out


def _parse_now(text):
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("--now %r is not an ISO time like 2026-11-28T10:00:00Z" % text)
    if when.tzinfo is None:
        raise ValueError("--now %r has no time zone; end it with Z" % text)
    return when


def main(argv=None):
    ap = argparse.ArgumentParser(description="Clock window and catalog drift checks for the e2e run.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("window")
    p.add_argument("--now", required=True)
    p.add_argument("--minutes", required=True)
    p.add_argument("--cross-rule", action="store_true")
    p = sub.add_parser("drift")
    p.add_argument("--local", required=True)
    p.add_argument("--remote", required=True)
    p.add_argument("--change", nargs="*", default=[])
    p.add_argument("--ignore", nargs="*", default=[])
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        if args.cmd == "window":
            try:
                minutes = int(args.minutes)
            except ValueError:
                raise ValueError("--minutes %r is not a whole number" % args.minutes)
            ok, text = window(_parse_now(args.now), minutes, args.cross_rule)
            result = {"ok": ok, "text": text}
        else:
            with open(args.remote, encoding="utf-8") as f:
                remote = json.load(f)
            if not isinstance(remote, list):
                raise ValueError("%s is not the tree API's list" % args.remote)
            result = drift(args.local, remote, args.change, args.ignore)
    except (ValueError, OSError, KeyError, TypeError) as e:
        print("ERROR %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
