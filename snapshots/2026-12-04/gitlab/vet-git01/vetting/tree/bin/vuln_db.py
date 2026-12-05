"""Pick, check and import the grype vulnerability database (story P1-F4-S5).

grype's database travels in `-feed` drops (content/feed/grype-db/), not in the image and RPM drops
it scans. So "the database" means the newest feed drop whose grype-db item passed everything
that can be checked offline. Its sha256 equals the checksum in the drop's own vendor listing
(S3's `catalog-match`, by `listing`). No check failed, and every `not-checkable` check is one
of the two known codes. Anchore signs nothing. These checks, the row counts below and the
age shown on the page are all the proof there is.

`stage` fetches the archive, checks its bytes twice, imports it with `grype db import` and
opens the result with stdlib `sqlite3`. No usable database is `NoVulnDb`, a fault: the drop
gets no verdict and the next run tries again. Both tool calls go through `offline`, a callable
the caller passes (`sbom.offline`, Task 6), so a test can fake it. The tool never updates itself.
Python 3.12, standard library only.
"""
import glob
import json
import os
import posixpath
import re
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import check_raw
import checks
import drop_map
from drop_map import MapError
from match import CHECK as MATCH_CHECK
from tools import ToolError
from verdict import combine

PRODUCT = "grype-db"
# `not-checkable` codes a grype-db item may carry. NO_OFFLINE_CHECK is S1's: the vendor signs
# nothing. SCAN_LIMIT is S2's: the archive is bigger than ClamAV's limits. Any other code is new,
# so the item is not trusted.
ALLOWED_CODES = ("NO_OFFLINE_CHECK", "SCAN_LIMIT")
VULN_DB_MIN_VULNS = 100_000  # a database with its CVEs stripped is the likeliest attack
VULN_DB_MIN_OS = 10
TIMEOUT = 1800  # seconds per grype call; the same bound as the plan's ANALYSE_TIMEOUT
# grype must never reach for the network or a newer database. The caller's `offline` wrapper
# adds the namespace; these switches are the second guard, as in the spec.
GRYPE_ENV = {"GRYPE_CHECK_FOR_APP_UPDATE": "false", "GRYPE_DB_AUTO_UPDATE": "false",
             "GRYPE_DB_VALIDATE_AGE": "false"}
# The only variables a tool inherits. The job's own environment holds tokens (CI_JOB_TOKEN, the
# Nexus and registry logins), and these tools read hostile input, so none of it is passed on.
PASS_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "HOME")
QUERY_LIMIT = 120  # seconds one SQLite query may run; the file is DMZ-sourced, so a view could loop
PROGRESS_STEPS = 10_000  # SQLite virtual-machine steps between looks at the clock
_clock = time.monotonic
_FEED = re.compile(r"^drop-([0-9]{8})-([0-9]+)-feed$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_ARCHIVE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_TIME = "%Y-%m-%dT%H:%M:%SZ"
# Tables of grype's v6 database (measured in P1-F4-S5 Task 1 on schema v6.1.10).
T_VULNS = "vulnerability_handles"
T_OS = "operating_systems"
T_ALIAS = "operating_system_specifier_overrides"


class NoVulnDb(ToolError):
    """No usable database. A fault: the drop gets no verdict and the next run tries again."""


def _key(drop):
    """(date, number) of a `-feed` drop name, or None for any other name."""
    m = _FEED.match(drop) if isinstance(drop, str) else None
    return (m.group(1), int(m.group(2))) if m else None


def _subject(entry, rows):
    """{path, sha256, code} of the one grype-db archive that passed, else None.

    `rows` is (path, kind, sha256, product_id, checks, match) per item. `checks` are dicts with
    `name`, `result` and `code`; `match` is the catalog fact of a passed `catalog-match`. The
    archive is the one file whose match is by `listing`: the listing file matches by file name.
    """
    method = ((entry or {}).get("verification") or {}).get("method")
    if method != "listing":
        return None
    found = []
    for path, kind, sha256, product, cs, match in rows:
        if product != PRODUCT or kind != "file" or not isinstance(match, dict) or match.get("by") != "listing":
            continue
        if not isinstance(sha256, str) or not _SHA.match(sha256):
            return None
        ok = (isinstance(cs, list) and all(isinstance(c, dict) for c in cs)
              and not any(c.get("result") == "failed" for c in cs)
              and any(c.get("name") == MATCH_CHECK and c.get("result") == "passed" for c in cs)
              and all(c.get("code") in ALLOWED_CODES for c in cs if c.get("result") == "not-checkable"))
        if not ok:
            return None
        found.append({"path": path, "sha256": sha256,
                      "code": next((c.get("code") for c in cs if c.get("result") == "not-checkable"), None)})
    return found[0] if len(found) == 1 else None  # two archives in one drop: which is it?


def subject_from_verdict(verdict, entry):
    """The grype-db subject of a stored verdict, or None."""
    if not isinstance(verdict, dict) or (verdict.get("drop_check") or {}).get("result") != "passed":
        return None
    items = verdict.get("items")
    if not isinstance(items, list):
        return None
    rows = [(i.get("path") or "", i.get("kind"), i.get("sha256"), i.get("product_id"), i.get("checks"),
             i.get("catalog_match")) for i in items if isinstance(i, dict)]
    # A promoted file a re-vet skipped (#143) is in `skipped`, with the checks and match of its old verdict.
    skipped = verdict.get("skipped")
    rows += [(i.get("path") or "", i.get("kind"), i.get("sha256"), i.get("product_id"), i.get("checks"),
              i.get("catalog_match")) for i in (skipped if isinstance(skipped, list) else []) if isinstance(i, dict)]
    return _subject(entry, rows)


def subject_from_results(items, results, entry):
    """The same rule over this run's S1 and S3 results for the drop (no malware scan yet)."""
    rows = []
    for item in items:
        cs = results.get(item.path)
        if not cs or combine(cs)[0] == "rejected":
            continue
        match = next((c.match for c in cs if c.name == MATCH_CHECK and c.result == "passed"), None)
        rows.append((item.path, item.kind, item.sha256, item.product_id, [c.to_json() for c in cs], match))
    return _subject(entry, rows)


class VulnDbPicker:
    def __init__(self, verdicts, entries):
        self.verdicts = dict(verdicts)
        self.entry = (entries or {}).get(PRODUCT)

    def note_verdict(self, drop, verdict):
        """Remember a verdict written in this run, so a later drop can use it."""
        self.verdicts[drop] = verdict

    def pick(self, drop, dm, results, today=None):
        """-> (feed drop, {path, sha256, code}) of the newest candidate.

        A candidate dated more than a day after `today` is skipped, so a future date at the DMZ
        (a typo, or a bad clock) cannot win the pick for ever. No candidate raises NoVulnDb.
        """
        today = today or datetime.now(timezone.utc)
        latest = (today + timedelta(days=1)).strftime("%Y%m%d")
        found = {}
        for name, verdict in self.verdicts.items():
            if name != drop and _key(name) and _key(name)[0] <= latest:
                subject = subject_from_verdict(verdict, self.entry)
                if subject:
                    found[name] = subject
        if _key(drop) and _key(drop)[0] <= latest:
            # The drop's own results beat any stored verdict from an earlier run.
            subject = subject_from_results(dm.items, results, self.entry)
            if subject:
                found[drop] = subject
        if not found:
            raise NoVulnDb("no vetted grype database yet; the drop waits")
        best = max(found, key=_key)
        return best, found[best]


@dataclass
class VulnDb:
    feed_drop: str
    sha256: str  # of the archive
    built: str  # the database's own build time, from `grype db status`
    schema: str
    path: str  # the imported vulnerability.db
    os: frozenset  # (name, major) pairs of its OS table, aliases applied (os_rows)
    cache_dir: str = ""  # GRYPE_DB_CACHE_DIR for every later grype call
    code: str | None = None  # the grype-db item's `not-checkable` code, if it had one

    def record(self, vetted_at):
        """The record's and the page's `vuln_db` block."""
        built = datetime.strptime(self.built, _TIME)
        age = (datetime.strptime(vetted_at, _TIME) - built).days
        return {"feed_drop": self.feed_drop, "sha256": self.sha256, "built": self.built,
                "age_days": age, "schema": self.schema, "code": self.code}


def _short(raw):
    """A tool's message, safe for a log line: ASCII only, one line, 200 characters."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
    return re.sub(r"[^\x20-\x7e]+", " ", text).strip()[:200]


def clean_env(**extra):
    """A tool's environment: the PASS_ENV variables the job has, plus `extra`. Never the whole of os.environ."""
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env.update(extra)
    return env


def _grype(run, offline, argv, cache_dir):
    """Run grype and return its stdout. Any failure is NoVulnDb."""
    env = clean_env(GRYPE_DB_CACHE_DIR=cache_dir, **GRYPE_ENV)
    wrapped = offline(list(argv)) if offline else list(argv)
    try:
        r = run(wrapped, env=env, capture_output=True, timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise NoVulnDb("%s: no answer after %d seconds" % (" ".join(argv[:3]), TIMEOUT))
    except OSError as err:
        raise NoVulnDb("%s: cannot run (%s)" % (argv[0], type(err).__name__))
    if r.returncode != 0:
        raise NoVulnDb("%s exited %d: %s" % (" ".join(argv[:3]), r.returncode, _short(r.stderr)))
    return r.stdout


def _listing_item(dm):
    """The drop's one grype-db vendor listing, or None when there are not exactly one."""
    paths = [p for p, rec in dm.records.items()
             if rec.get("product_id") == PRODUCT and rec.get("metadata_type") == "listing"]
    files = [i for i in dm.items if i.record_path in paths and i.kind == "file"]
    return files[0] if len(paths) == 1 and len(files) == 1 else None


def _stated(raw):
    """The sha256 a listing states, or None."""
    return checks._listing_checksum(raw) if len(raw) <= checks.MAX_LISTING_BYTES else None


def _db_file(cache_dir, status):
    """The imported vulnerability.db: the path grype reports, else the one under the cache folder."""
    named = status.get("path")
    if isinstance(named, str) and os.path.isfile(named):
        return named
    found = glob.glob(os.path.join(cache_dir, "*", "vulnerability.db"))
    if len(found) != 1:
        raise NoVulnDb("grype imported the database but the cache folder holds %d vulnerability.db files" % len(found))
    return found[0]


def stage(nexus, ledger, feed_drop, subject, listing, root, run=subprocess.run, offline=None):
    """Fetch the feed drop's grype archive, check it, import it and read it -> VulnDb.

    `listing` is the bytes of the drop's vendor listing (latest.json), or None to read the one in
    the drop. `run` is subprocess.run, `offline` the wrapper for each grype argv. Everything lands
    under root/grypedb-<feed drop>/. The archive is deleted after the import; the database stays.
    A file or listing that is not what the verdict said is NoVulnDb: that database is not used.
    Nexus faults pass through untouched.
    """
    rec = ledger.get(feed_drop)
    if not isinstance(rec, dict):
        raise NoVulnDb("the ledger has no record of %s; its database is not used" % feed_drop)
    try:
        dm = drop_map.read_drop(nexus, feed_drop, rec.get("sums_sha256"))
    except MapError as err:
        raise NoVulnDb("%s's map is not what the intake recorded (%s); its database is not used"
                       % (feed_drop, err.code))
    want = subject["sha256"]
    item = next((i for i in dm.items if i.kind == "file" and i.product_id == PRODUCT and i.sha256 == want
                 and i.path == subject["path"]), None)
    if item is None:
        raise NoVulnDb("%s has no grype archive that matches its verdict; its database is not used" % feed_drop)
    # The path is the DMZ's. Only a plain file name is kept, and the prefix stops it clashing
    # with the cache folder or the listing file. grype reads the extension, so that stays.
    name = posixpath.basename(item.path)
    if not _ARCHIVE_NAME.fullmatch(name):
        raise NoVulnDb("the grype archive in %s has a file name that is not plain; its database is not used"
                       % feed_drop)
    folder = os.path.join(root, "grypedb-" + feed_drop)
    os.makedirs(folder, exist_ok=True)
    cache = os.path.join(folder, "cache")
    archive = os.path.join(folder, "archive-" + name)
    drop_map.download_either(nexus, item.qpath, archive, NoVulnDb)
    try:
        if check_raw.sha256_of(archive) != want:
            raise NoVulnDb("the grype archive in %s is not the file its verdict recorded; its database is not used"
                           % feed_drop)
        # The vendor's own listing must still state this hash, as S3 checked.
        if listing is None:
            li = _listing_item(dm)
            if li is None:
                raise NoVulnDb("%s has no single grype listing to check the archive against" % feed_drop)
            local = os.path.join(folder, "listing.json")
            drop_map.download_either(nexus, li.qpath, local, NoVulnDb)
            try:
                if check_raw.sha256_of(local) != li.sha256:
                    raise NoVulnDb("the grype listing in %s is not the file SHA256SUMS lists" % feed_drop)
                with open(local, "rb") as f:
                    listing = f.read(checks.MAX_LISTING_BYTES + 1)
            finally:
                if os.path.exists(local):
                    os.remove(local)
        stated = _stated(listing)
        if stated != want:
            raise NoVulnDb("the vendor listing says %s, the archive is %s"
                           % (stated or "nothing readable", want))
        os.makedirs(cache, exist_ok=True)
        _grype(run, offline, ["grype", "db", "import", archive], cache)
    finally:
        if os.path.exists(archive):
            os.remove(archive)  # about 200 MB, and the import has its own copy
    out = _grype(run, offline, ["grype", "db", "status", "-o", "json"], cache)
    try:
        status = json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise NoVulnDb("grype db status did not print JSON")
    if not isinstance(status, dict) or status.get("valid") is not True:
        raise NoVulnDb("grype db status says the imported database is not valid")
    built, schema = status.get("built"), status.get("schemaVersion")
    try:
        datetime.strptime(built, _TIME)
    except (TypeError, ValueError):
        raise NoVulnDb("grype db status gives no build time in the form %s" % _TIME)
    if not isinstance(schema, str) or not schema:
        raise NoVulnDb("grype db status gives no schema version")
    path = _db_file(cache, status)
    sanity(path)
    return VulnDb(feed_drop, want, built, schema, path, frozenset(os_rows(path)), cache, subject.get("code"))


def _connect(db_file):
    """A read-only connection that distrusts the file's schema and gives up after QUERY_LIMIT seconds."""
    con = sqlite3.connect("file:%s?mode=ro" % quote(os.path.abspath(db_file)), uri=True)
    try:
        con.execute("PRAGMA trusted_schema=OFF")  # a view or trigger in the file may not run functions
        start = _clock()
        # A non-zero return makes the running query fail with "interrupted".
        con.set_progress_handler(lambda: 1 if _clock() - start > QUERY_LIMIT else 0, PROGRESS_STEPS)
    except sqlite3.Error:
        con.close()
        raise
    return con


def _has_table(con, name):
    """True when `name` is a real table. A view of that name could run for ever."""
    row = con.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    return row is not None and row[0] == "table"


def _unreadable(err, what):
    if "interrupted" in str(err):
        return NoVulnDb("%s: a query took too long (over %d seconds)" % (what, QUERY_LIMIT))
    return NoVulnDb("%s (%s)" % (what, type(err).__name__))


def sanity(db_file):
    """At least VULN_DB_MIN_VULNS vulnerabilities and VULN_DB_MIN_OS OS rows, else NoVulnDb."""
    try:
        con = _connect(db_file)
        try:
            for table in (T_VULNS, T_OS):
                if not _has_table(con, table):
                    raise NoVulnDb("the imported database has no table %s" % table)
            vulns = con.execute("SELECT COUNT(*) FROM %s" % T_VULNS).fetchone()[0]
            systems = con.execute("SELECT COUNT(*) FROM %s" % T_OS).fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as err:
        raise _unreadable(err, "the imported database cannot be read")
    if vulns < VULN_DB_MIN_VULNS:
        raise NoVulnDb("the database holds %d vulnerabilities, fewer than %d" % (vulns, VULN_DB_MIN_VULNS))
    if systems < VULN_DB_MIN_OS:
        raise NoVulnDb("the database holds %d operating systems, fewer than %d" % (systems, VULN_DB_MIN_OS))


def os_rows(db_file):
    """The database's (name, major) pairs, lower case, with grype's aliases applied.

    The OS table lists names such as `almalinux` and `ubuntu`. The alias table says `alma` means
    `rhel`: each alias gets the majors of the OS it points to (all of them, or the one the alias
    pins). An alias row that sets `version`, `version_pattern` or `channel` is narrower than
    "every major", so it is skipped. Aliases only add coverage, so skipping one is the safe side.
    A major is text, as grype's JSON gives it after splitting `10.3`. A database that cannot be
    read is NoVulnDb.
    """
    try:
        con = _connect(db_file)
        try:
            if not _has_table(con, T_OS):
                raise NoVulnDb("the imported database has no table %s" % T_OS)
            rows = {(str(n).lower(), str(m)) for n, m in
                    con.execute("SELECT DISTINCT name, major_version FROM %s WHERE name IS NOT NULL "
                                "AND major_version IS NOT NULL AND major_version != ''" % T_OS)}
            aliases = []
            has_alias_table = con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (T_ALIAS,)).fetchone()
            if has_alias_table and not _has_table(con, T_ALIAS):
                raise NoVulnDb("the imported database's %s is not a table" % T_ALIAS)
            cols = {r[1] for r in con.execute("PRAGMA table_info(%s)" % T_ALIAS)}
            if {"alias", "replacement"} <= cols:
                pin = "replacement_major_version" if "replacement_major_version" in cols else "NULL"
                plain = "".join(" AND (%s IS NULL OR %s = '')" % (c, c)
                                for c in ("version", "version_pattern", "channel") if c in cols)
                aliases = con.execute("SELECT alias, replacement, %s FROM %s WHERE alias IS NOT NULL "
                                      "AND replacement IS NOT NULL%s" % (pin, T_ALIAS, plain)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as err:
        raise _unreadable(err, "the OS table cannot be read")
    out = set(rows)
    for alias, target, major in aliases:
        for name, m in rows:
            if name == str(target).lower() and (not major or m == str(major)):
                out.add((str(alias).lower(), m))
    return out
