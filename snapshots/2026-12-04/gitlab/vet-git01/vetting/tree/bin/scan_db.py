"""Pick the ClamAV database to scan with, stage its files, and describe it (story P1-F4-S2).

The database is the newest vetted `-feed` drop whose `.cvd` files all passed. A drop vetted in
this run counts too, from its S1 results. Quarantine holds the files; each must hash to what the
verdict recorded, and `clamscan` checks each signature again as it loads them.
A drop dated more than a day after the run is not a candidate: a future date (a typo, or a bad
clock at the DMZ) would otherwise win the pick forever.
No candidate raises NoScanDb: the drop waits, and the next run tries again.
Python 3.12, standard library only.
"""
import os
import posixpath
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import check_raw
import drop_map
from drop_map import MapError
from tools import ToolError
from verdict import combine

MAX_DB_AGE_DAYS = 8  # at a weekly cadence, older than this means a missed week
PRODUCT = "clamav-db"
_FEED = re.compile(r"^drop-([0-9]{8})-([0-9]+)-feed$")
_HEADER = re.compile(r"^ClamAV-VDB:[^:]*:([0-9]+):([0-9]+):([0-9]+):[^:]*:[^:]*:[^:]*:([0-9]+)$")
_TIME = "%Y-%m-%dT%H:%M:%SZ"


class NoScanDb(ToolError):
    """No usable database. A fault: the drop gets no verdict and the next run tries again."""


def cvd_header(path):
    """The first 512 bytes of a .cvd -> version, signature count, functionality level, build time.

    The header is `ClamAV-VDB:<time>:<version>:<sigs>:<flevel>:<md5>:<dsig>:<builder>:<stime>`.
    The file already passed sigtool and clamscan, so any other shape is unexpected.
    """
    with open(path, "rb") as f:
        raw = f.read(512)
    try:
        text = raw.decode("ascii").strip(" \x00\r\n")
    except UnicodeDecodeError:
        raise ToolError("%s has a header that is not ClamAV-VDB text" % os.path.basename(path))
    m = _HEADER.match(text)
    if not m:
        raise ToolError("%s has a header that is not ClamAV-VDB text" % os.path.basename(path))
    version, sigs, flevel, stime = m.groups()
    try:
        built = datetime.fromtimestamp(int(stime), timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise ToolError("%s has a build time that is not a date" % os.path.basename(path))
    return {"version": version, "signatures": int(sigs), "flevel": int(flevel),
            "build_time": built.strftime(_TIME)}


def _wanted(entry):
    names = ((entry or {}).get("source") or {}).get("files")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        return None
    return names


def _files_from(rows, entry):
    """`rows` is (path, kind, sha256, product_id, verdict) per item; the rule is the spec's step 1."""
    names = _wanted(entry)
    if names is None:
        return None
    out = {}
    for name in names:
        mine = [r for r in rows if r[3] == PRODUCT and posixpath.basename(r[0]) == name]
        if len(mine) != 1:
            return None
        _, kind, sha256, _, verdict = mine[0]
        if kind != "file" or verdict != "passed" or not isinstance(sha256, str) or not sha256:
            return None
        out[name] = sha256
    return out


def _skipped(verdict):
    """The verdict's `skipped` entries that are dicts: files a re-vet found promoted and did not vet."""
    found = verdict.get("skipped")
    return [i for i in found if isinstance(i, dict)] if isinstance(found, list) else []


def files_from_verdict(verdict, entry):
    """{file name: sha256} when a stored verdict passed every database file, else None.

    A re-vet leaves a promoted file out of `items` and lists it in `skipped` (#143). It counts too: its
    old verdict if the entry carries one, else passed, since only a passed file is promoted.
    """
    if not isinstance(verdict, dict) or (verdict.get("drop_check") or {}).get("result") != "passed":
        return None
    items = verdict.get("items")
    if not isinstance(items, list):
        return None
    rows = [(i.get("path") or "", i.get("kind"), i.get("sha256"), i.get("product_id"), i.get("verdict"))
            for i in items if isinstance(i, dict)]
    rows += [(i.get("path") or "", i.get("kind"), i.get("sha256"), i.get("product_id"), i.get("verdict") or "passed")
             for i in _skipped(verdict)]
    return _files_from(rows, entry)


def files_from_results(items, results, entry):
    """The same rule over this run's S1 results for the drop.

    A file a re-vet skipped because it is promoted (#143) has no results. It passed when it was promoted,
    so it counts as passed here, unless the drop's earlier verdict gave it another verdict. That is the
    rule `files_from_verdict` uses, so a later drop picks the same way.
    """
    rows = []
    for item in items:
        checks = results.get(item.path)
        verdict = combine(checks)[0] if checks else None
        if getattr(item, "skipped", False):
            verdict = getattr(item, "prior_verdict", None) or "passed"
        rows.append((item.path, item.kind, item.sha256, item.product_id, verdict))
    return _files_from(rows, entry)


def _key(drop):
    """(date, number) of a `-feed` drop name, or None for any other name."""
    m = _FEED.match(drop) if isinstance(drop, str) else None
    return (m.group(1), int(m.group(2))) if m else None


class DbPicker:
    def __init__(self, verdicts, entries):
        self.verdicts = dict(verdicts)
        self.entry = (entries or {}).get(PRODUCT)

    def note_verdict(self, drop, verdict):
        """Remember a verdict written in this run, so a later drop can use it."""
        self.verdicts[drop] = verdict

    def pick(self, drop, dm, results, today=None):
        """-> (feed drop, {file name: sha256}) of the newest candidate.

        `today` is the run's date or time (default: now, UTC). A candidate dated after the day
        following it is skipped. The day of slack covers a DMZ clock that runs ahead.
        """
        today = today or datetime.now(timezone.utc)
        latest = (today + timedelta(days=1)).strftime("%Y%m%d")
        found = {}
        for name, verdict in self.verdicts.items():
            if name != drop and _key(name) and _key(name)[0] <= latest:
                files = files_from_verdict(verdict, self.entry)
                if files:
                    found[name] = files
        if _key(drop) and _key(drop)[0] <= latest:
            # The drop's own results beat any stored verdict from an earlier run.
            files = files_from_results(dm.items, results, self.entry)
            if files:
                found[drop] = files
        if not found:
            raise NoScanDb("no vetted ClamAV database yet; the drop waits")
        best = max(found, key=_key)
        return best, found[best]


@dataclass
class ScanDb:
    feed_drop: str
    dir: str
    files: list  # {"name", "sha256", "version", "build_time", "signatures", "flevel"}, by name

    def record(self, vetted_at):
        """The verdict's `scan_db` block."""
        notes, age = [], None
        daily = next((f for f in self.files if f["name"] == "daily.cvd"), None)
        if daily:
            built = datetime.strptime(daily["build_time"], _TIME)
            age = (datetime.strptime(vetted_at, _TIME) - built).days
            if age > MAX_DB_AGE_DAYS:
                notes.append("daily.cvd is %d days old; over %d days means a weekly update was missed"
                             % (age, MAX_DB_AGE_DAYS))
        return {"feed_drop": self.feed_drop, "files": [dict(f) for f in self.files],
                "age_days": age, "notes": notes}


def stage(nexus, ledger, feed_drop, files, root):
    """Fetch the feed drop's database files to root/clamdb-<feed drop>/ and read their headers.

    This downloads through the Nexus method that checks.fetch uses, not checks.fetch itself:
    fetch needs a Ctx and saves under the file's hash, and the scan wants the real file names.
    A file that is not what the verdict recorded is NoScanDb: that database is not used.
    """
    rec = ledger.get(feed_drop)
    if not isinstance(rec, dict):
        raise NoScanDb("the ledger has no record of %s; its database is not used" % feed_drop)
    try:
        dm = drop_map.read_drop(nexus, feed_drop, rec.get("sums_sha256"))
    except MapError as err:
        raise NoScanDb("%s's map is not what the intake recorded (%s); its database is not used"
                       % (feed_drop, err.code))
    folder = os.path.join(root, "clamdb-" + feed_drop)
    os.makedirs(folder, exist_ok=True)
    staged = []
    for name in sorted(files):
        item = next((i for i in dm.items if i.kind == "file" and i.product_id == PRODUCT
                     and posixpath.basename(i.path) == name and i.sha256 == files[name]), None)
        if item is None:
            raise NoScanDb("%s has no %s that matches its verdict; its database is not used"
                           % (feed_drop, name))
        local = os.path.join(folder, name)
        drop_map.download_either(nexus, item.qpath, local, NoScanDb)
        if check_raw.sha256_of(local) != files[name]:
            os.remove(local)
            raise NoScanDb("%s in %s is not the file its verdict recorded; its database is not used"
                           % (name, feed_drop))
        staged.append(dict(name=name, sha256=files[name], **cvd_header(local)))
    return ScanDb(feed_drop, folder, staged)
