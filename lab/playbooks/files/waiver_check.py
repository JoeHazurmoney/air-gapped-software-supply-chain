#!/usr/bin/env python3
"""The W1 lab check of the scan waiver path (vetting_checks.yml, tag `waiver`; story P1-F1-S9).

It proves, with a harmless test signature, that a reviewed scan exception waives one hit for one
product and nothing else. It runs the vetting job's own code (lab/seed/vetting/bin), but not the
job: it writes nothing to Nexus, GitLab, the catalog or the schedule.

Usage:
  waiver_check.py fetch-db --verdict <file> --ledger <file> --entry <file> --feed-drop <drop> --out <dir>
      Reads a passed `-feed` drop's verdict (JSON), its ledger record (JSON) and the clamav-db catalog
      entry (JSON). Downloads the `.cvd` files from Nexus and copies them into <out>. Needs NEXUS_URL,
      VETTING_JOB_USER and VETTING_JOB_PASSWORD in the environment, and LAB_CA (a file) if Nexus
      uses the lab CA. The job's read-only Nexus user is enough.
  waiver_check.py cases --db <dir> --work <dir> [--min-mb N]
      Writes s9-test.ndb into <db>, builds two test files in <work>, and runs four cases. Needs no
      network. Prints one JSON line per case and exits 1 if any case is not as expected.

The cases (every file below is scanned by the real clamscan with the real database plus the test signature):
  reject    the marker file, as Snort, with no scan exception: failed MALWARE_FOUND.
  waive     the same file, as Snort, with the exception: passed. `waived` names the tar member and
            the whole file, each once.
  allmatch  a stored zip with the marker first and the standard antivirus test file second, as Snort,
            with the exception: failed MALWARE_FOUND on the antivirus name. A plain scan names only
            the marker, so only the --allmatch re-scan can see the second hit.
  scope     the marker file, as another product, in the same run as `waive`: failed MALWARE_FOUND.
The test signature and the exception live only here. They never reach the catalog or the job.
The standard antivirus test file is never written in this source: make_vet_test_drop.eicar_bytes()
builds it at run time. Run this only where a virus scanner may not delete files (the vet-git01 job image).
Python 3.12, standard library only. The vetting modules are imported inside functions, so the unit
tests of this file run without them.
"""
import argparse
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))

SIGNATURE = "S9-Test-Signature"
MARKER = b"S9-WAIVER-TEST-MARKER-c41e"
EXCEPTION_NAME = SIGNATURE + ".UNOFFICIAL"  # clamscan adds .UNOFFICIAL to a signature of a loose database file
REASON = "W1 lab check: a made-up test signature, never a real hit."
SNORT = "snort3-community-rules"
OTHER = "grype-db"
ITEM_DIR = "content/raw/%s"  # where a drop lists a raw product's file; the product id is filled in
QRAW = "quarantine-raw"
DROP = "drop-20260101-1-raw"
FEED_DROP = "drop-20260101-1-feed"
MEMBER_NAME = "marker.txt"
NDB_FILE = "s9-test.ndb"

# case -> (result, code) it must give
EXPECT = {
    "reject": ("failed", "MALWARE_FOUND"),
    "waive": ("passed", None),
    "allmatch": ("failed", "MALWARE_FOUND"),
    "scope": ("failed", "MALWARE_FOUND"),
}
CASE_ORDER = ("reject", "waive", "allmatch", "scope")


def ndb_line():
    """The test signature, as a line of a ClamAV `.ndb` file: it matches the marker bytes in any file."""
    return "%s:0:*:%s" % (SIGNATURE, MARKER.hex())


def build_files(work, eicar):
    """Write the two test files under `work` -> {"marker": path, "combo": path}.

    `eicar` is the bytes of the standard antivirus test file. The zip is stored, not compressed,
    so ClamAV sees both members' bytes as they are. The marker member comes first, so a plain scan
    stops at the marker and never names the second hit.
    """
    os.makedirs(work, exist_ok=True)
    marker = os.path.join(work, "s9-marker.tar.gz")
    with tarfile.open(marker, "w:gz") as t:
        info = tarfile.TarInfo(MEMBER_NAME)
        info.size = len(MARKER)
        t.addfile(info, io.BytesIO(MARKER))
    combo = os.path.join(work, "s9-combo.zip")
    with zipfile.ZipFile(combo, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo(MEMBER_NAME), MARKER, compress_type=zipfile.ZIP_STORED)
        z.writestr(zipfile.ZipInfo("second.bin"), eicar, compress_type=zipfile.ZIP_STORED)
    return {"marker": marker, "combo": combo}


class LocalNexus:
    """The two calls the stager makes, answered from a folder: `root/<qpath>`."""

    def __init__(self, root):
        self.root = root

    def _path(self, qpath):
        return os.path.join(self.root, *qpath.split("/"))

    def size(self, repo, qpath):
        return os.path.getsize(self._path(qpath))

    def download(self, repo, qpath, local):
        shutil.copyfile(self._path(qpath), local)


def _paths():
    """Make the vetting modules importable: from the repo, or from the play's temp folder (HERE/bin)."""
    for p in (os.path.join(HERE, "bin"), os.path.join(HERE, "..", "..", "seed", "vetting", "bin"), HERE):
        p = os.path.normpath(p)
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


_fixed_class = None


def db_files(db_dir):
    """The `.cvd` files in `db_dir`, as the job's ScanDb lists them, sorted by name.

    Each is {"name", "sha256", "version", "build_time", "signatures", "flevel"}, so a case's detail
    names the real daily.cvd version. A folder with no `.cvd` (the unit-test database) gives [].
    """
    _paths()
    import scan_db
    from check_raw import sha256_of

    out = []
    for name in sorted(os.listdir(db_dir)):
        if name.endswith(".cvd"):
            path = os.path.join(db_dir, name)
            out.append(dict(name=name, sha256=sha256_of(path), **scan_db.cvd_header(path)))
    return out


def _fixed_db_scanning():
    global _fixed_class
    if _fixed_class is None:
        _paths()
        import scan

        class FixedDbScanning(scan.Scanning):
            """The job's Scanning, with one database: the W1 folder, in place of a vetted feed drop."""

            def __init__(self, db, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.db = db

            def db_for(self, drop, dm, results):
                return self.db

        _fixed_class = FixedDbScanning
    return _fixed_class


def __getattr__(name):  # module attribute `FixedDbScanning`, made on first use
    if name == "FixedDbScanning":
        return _fixed_db_scanning()
    raise AttributeError(name)


def _entry(product, with_exception):
    entry = {"id": product}
    if with_exception:
        entry["scan_exceptions"] = [{"signature": EXCEPTION_NAME, "reason": REASON}]
    return entry


def _scan_items(db_dir, work, run, files, specs, entries, min_mb):
    """Scan hand-made items through the job's own Scanning -> {item path: malware-scan Check}.

    `specs` is [(file key, product id)]. Each item gets a passed `catalog-match` for its product,
    made by hand (the catalog match is not what this check tests). `run` names the run's folders.
    """
    _paths()
    import checks
    import drop_map
    import match
    import scan_db
    from tools import Tools
    from check_raw import sha256_of

    base = os.path.join(work, run)
    nexus_root = os.path.join(base, "nexus")
    ctx_dir = os.path.join(base, "ctx")
    os.makedirs(ctx_dir, exist_ok=True)
    items, results = [], {}
    for key, product in specs:
        src = files[key]
        name = os.path.basename(src)
        sha = sha256_of(src)
        qpath = "sha256/%s/%s" % (sha, name)
        os.makedirs(os.path.join(nexus_root, "sha256", sha), exist_ok=True)
        shutil.copyfile(src, os.path.join(nexus_root, "sha256", sha, name))
        item = drop_map.Item(path="%s/%s" % (ITEM_DIR % product, name), kind="file", sha256=sha, qpath=qpath,
                             product_id=product)
        items.append(item)
        results[item.path] = [match.passed(product, "sha256", sha, "W1: a match made by hand")]
    dm = drop_map.DropMap(DROP, {}, {}, {}, items)
    nexus = LocalNexus(nexus_root)
    tools = Tools()
    db = scan_db.ScanDb(FEED_DROP, db_dir, db_files(db_dir))
    scanning = _fixed_db_scanning()(db, nexus, tools, {}, None, os.path.join(base, "scan"), min_mb,
                                    entries=entries)
    ctx = checks.Ctx(nexus, tools, None, ctx_dir, dm, scanning)
    found, _ = scanning.scan_drop(DROP, dm, ctx, results)
    return found


def _case(name, check):
    return {"case": name, "result": check.result, "code": check.code, "detail": check.detail,
            "waived": check.waived or None}


def _path(product, src):
    return "%s/%s" % (ITEM_DIR % product, os.path.basename(src))


def run_cases(db_dir, work, min_mb=1):
    """Write the test signature into `db_dir`, run the four cases -> one dict per case.

    Each dict has `case`, `result`, `code`, `detail` and `waived` (a list or None). `min_mb` is the
    free memory the scan needs before each clamscan run (the job's VET_SCAN_MIN_MB).
    """
    _paths()
    import clamscan
    import make_vet_test_drop
    from tools import Tools

    with open(os.path.join(db_dir, NDB_FILE), "w", encoding="ascii") as f:
        f.write(ndb_line() + "\n")
    files = build_files(os.path.join(work, "build"), make_vet_test_drop.eicar_bytes())
    marker, combo = files["marker"], files["combo"]
    out = []

    found = _scan_items(db_dir, work, "reject", files, [("marker", SNORT)], {SNORT: _entry(SNORT, False)}, min_mb)
    out.append(_case("reject", found[_path(SNORT, marker)]))

    # waive and scope run together: one run, two items with the same bytes and two products.
    entries = {SNORT: _entry(SNORT, True), OTHER: _entry(OTHER, False)}
    found = _scan_items(db_dir, work, "waive", files, [("marker", SNORT), ("marker", OTHER)], entries, min_mb)
    out.append(_case("waive", found[_path(SNORT, marker)]))

    # The layout must hide the second hit from a plain scan. If it does not, the case proves nothing.
    tmp = os.path.join(work, "plain")
    os.makedirs(tmp, exist_ok=True)
    plain = clamscan.ClamScan(Tools(), db_dir, tmp, min_mb).scan([combo])[combo]
    if plain.kind != "found" or plain.name != EXCEPTION_NAME:
        out.append({"case": "allmatch", "result": "error", "code": "LAYOUT",
                    "detail": "LAYOUT: clamscan named %s first" % (plain.name or plain.kind), "waived": None})
    else:
        again = _scan_items(db_dir, work, "allmatch", files, [("combo", SNORT)], {SNORT: _entry(SNORT, True)}, min_mb)
        out.append(_case("allmatch", again[_path(SNORT, combo)]))

    out.append(_case("scope", found[_path(OTHER, marker)]))
    return out


def problem(row):
    """Why a case row is not what it must be, or None when it is."""
    case = row.get("case")
    if case not in EXPECT:
        return "unknown case %r" % (case,)
    want = EXPECT[case]
    if (row.get("result"), row.get("code")) != want:
        return "%s: expected %s %s, got %s %s (%s)" % (case, want[0], want[1], row.get("result"), row.get("code"),
                                                      row.get("detail"))
    detail = str(row.get("detail") or "")
    if case in ("reject", "scope") and EXCEPTION_NAME not in detail:
        return "%s: the detail does not name %s: %s" % (case, EXCEPTION_NAME, detail)
    if case == "allmatch" and ("EICAR" not in detail.upper() or EXCEPTION_NAME in detail):
        return "allmatch: the detail must name an antivirus test signature and not %s: %s" % (EXCEPTION_NAME, detail)
    if case == "waive":
        waived = row.get("waived")
        files = [w.get("file") for w in waived if isinstance(w, dict)] if isinstance(waived, list) else []
        members = [f for f in files if isinstance(f, str) and " (member " in f]
        wholes = [f for f in files if isinstance(f, str) and " (member " not in f]
        names = {w.get("signature") for w in waived if isinstance(w, dict)} if isinstance(waived, list) else set()
        if (len(files) != 2 or len(members) != 1 or len(wholes) != 1 or names != {EXCEPTION_NAME}
                or not members[0].startswith(wholes[0] + " (member ")):
            return "waive: `waived` must name one member and its whole file, each once: %s" % (waived,)
    return None


def _faults():
    """The faults the job's code raises for a host or Nexus problem: NoScanDb, NexusError, NoMemory and ToolError."""
    _paths()
    from clamscan import NoMemory
    from nexus import NexusError
    from scan_db import NoScanDb
    from tools import ToolError

    return (NoScanDb, NexusError, NoMemory, ToolError)


def _say_fault(err):
    """One `ERROR <text>` line on stderr, as the job prints its faults. The text is cut to one line."""
    text = " ".join(str(err).split()) or type(err).__name__
    print("ERROR %s: %s" % (type(err).__name__, text[:300]), file=sys.stderr)


def fetch_db(args):
    """Mode fetch-db: download the database's `.cvd` files from Nexus into args.out. -> 0, or 1 and a message."""
    _paths()
    import nexus as nexus_mod
    import scan_db

    env = os.environ
    missing = [k for k in ("NEXUS_URL", "VETTING_JOB_USER", "VETTING_JOB_PASSWORD") if not env.get(k)]
    if missing:
        print("ERROR missing variables: %s" % ", ".join(missing), file=sys.stderr)
        return 1
    loaded = {}
    for key in ("verdict", "ledger", "entry"):
        with open(getattr(args, key), encoding="utf-8") as f:
            loaded[key] = json.load(f)
    files = scan_db.files_from_verdict(loaded["verdict"], loaded["entry"])
    if not files:
        print("ERROR the verdict of %s does not say every database file passed" % args.feed_drop, file=sys.stderr)
        return 1
    # Built as vet_drops.main builds it: the same client, with the job's read-only user.
    nx = nexus_mod.Nexus(env["NEXUS_URL"], env["VETTING_JOB_USER"], env["VETTING_JOB_PASSWORD"],
                         env.get("LAB_CA") or None)
    tmp = tempfile.mkdtemp(prefix="w1-db-")
    try:
        db = scan_db.stage(nx, {args.feed_drop: loaded["ledger"]}, args.feed_drop, files, tmp)
        os.makedirs(args.out, exist_ok=True)
        for f in db.files:
            shutil.copyfile(os.path.join(db.dir, f["name"]), os.path.join(args.out, f["name"]))
    except _faults() as err:
        _say_fault(err)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"feed_drop": args.feed_drop, "files": [f["name"] for f in db.files]}))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="waiver_check.py", description="The W1 lab check of the scan waiver path.")
    sub = ap.add_subparsers(dest="mode", required=True)
    fd = sub.add_parser("fetch-db", help="download the vetted ClamAV database from Nexus")
    for key in ("verdict", "ledger", "entry", "feed-drop", "out"):
        fd.add_argument("--" + key, required=True)
    cs = sub.add_parser("cases", help="run the four cases (no network)")
    cs.add_argument("--db", required=True)
    cs.add_argument("--work", required=True)
    cs.add_argument("--min-mb", type=int, default=1)
    args = ap.parse_args(argv)
    try:
        return _run(args)
    except _faults() as err:
        _say_fault(err)
        return 1


def _run(args):
    if args.mode == "fetch-db":
        return fetch_db(args)
    rows = run_cases(args.db, args.work, min_mb=args.min_mb)
    bad = [] if {r.get("case") for r in rows} == set(CASE_ORDER) and len(rows) == len(CASE_ORDER) else [
        "the cases run were %s, not %s" % ([r.get("case") for r in rows], list(CASE_ORDER))]
    for r in rows:
        print(json.dumps(r, sort_keys=True))
        why = problem(r)
        if why:
            bad.append(why)
    for why in bad:
        print("MISMATCH %s" % why, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
