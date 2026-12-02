"""Tests for bin/vuln_db.py: pick, check and import the grype database (story P1-F4-S5).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The test database is built here with stdlib sqlite3 (never a committed binary). The grype calls go
through a fake `run` and a fake `offline`, so no tool runs. sbom.py (Task 6) supplies the real
`offline`.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import drop_map  # noqa: E402
import vuln_db  # noqa: E402
from drop_map import read_drop  # noqa: E402
from nexus import NexusError  # noqa: E402
from test_drop_map import build_drop  # noqa: E402
from test_run import FakeNexus  # noqa: E402
from tools import ToolError  # noqa: E402
from verdict import Check  # noqa: E402
from vuln_db import NoVulnDb, VulnDb, VulnDbPicker, os_rows, sanity, stage  # noqa: E402

ENTRY = {"id": "grype-db", "ecosystem": "raw", "source": {"feed": "grype-db-v6"},
         "verification": {"method": "listing"}}
ENTRIES = {"grype-db": ENTRY}
FEED24, FEED25, FEED26 = "drop-20261124-10-feed", "drop-20261125-11-feed", "drop-20261126-12-feed"
ARCHIVE = "content/feed/grype-db/vulnerability-db_v6.1.10_2026-11-21.tar.zst"
LISTING = "content/feed/grype-db/latest.json"
DB = b"pretend this is a 200 MB archive"
TODAY = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
BUILT = "2026-11-21T06:20:06Z"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def nc(name, code):
    return {"name": name, "result": "not-checkable", "code": code, "detail": "d"}


def archive_item(extra=(), data=DB, match_by="listing"):
    checks = [nc("listing", "NO_OFFLINE_CHECK"), nc("malware-scan", "SCAN_LIMIT"),
              {"name": "catalog-match", "result": "passed", "code": None, "detail": "d"}] + list(extra)
    return {"path": ARCHIVE, "kind": "file", "sha256": sha(data), "product_id": "grype-db",
            "verdict": "not-checkable", "code": "NO_OFFLINE_CHECK", "checks": checks,
            "catalog_match": {"entry": "grype-db", "by": match_by, "value": sha(data)}}


def listing_item():
    checks = [nc("supporting-file", "SUPPORTING_FILE"),
              {"name": "catalog-match", "result": "passed", "code": None, "detail": "d"}]
    return {"path": LISTING, "kind": "file", "sha256": sha(b"{}"), "product_id": "grype-db",
            "verdict": "not-checkable", "code": "SUPPORTING_FILE", "checks": checks,
            "catalog_match": {"entry": "grype-db", "by": "file-name", "value": "latest.json"}}


def verdict_of(*items, **top):
    v = {"schema": 1, "drop_check": {"result": "passed"}, "items": list(items) or [archive_item(), listing_item()]}
    v.update(top)
    return v


class PickerTests(unittest.TestCase):
    def picker(self, verdicts, entries=ENTRIES):
        return VulnDbPicker(verdicts, entries)

    def pick(self, p, drop="drop-20261128-20-oci"):
        return p.pick(drop, SimpleNamespace(items=[]), {}, today=TODAY)

    def test_a_skipped_archive_with_its_old_checks_still_gives_a_subject(self):
        # A re-vet skips a promoted file (#143) and carries its old checks forward, so the verdict stays usable.
        item = archive_item()
        skipped = {k: item[k] for k in ("path", "kind", "sha256", "product_id", "checks", "catalog_match", "verdict")}
        skipped["records"] = []
        v = verdict_of(listing_item(), skipped=[skipped])
        self.assertEqual(vuln_db.subject_from_verdict(v, ENTRY),
                         {"path": ARCHIVE, "sha256": sha(DB), "code": "NO_OFFLINE_CHECK"})
        bare = {k: skipped[k] for k in ("path", "kind", "sha256", "product_id", "records")}
        self.assertIsNone(vuln_db.subject_from_verdict(verdict_of(listing_item(), skipped=[bare]), ENTRY))

    def test_picks_newest_usable_feed_drop(self):
        feed, subject = self.pick(self.picker({FEED24: verdict_of(), FEED25: verdict_of()}))
        self.assertEqual(feed, FEED25)
        self.assertEqual(subject, {"path": ARCHIVE, "sha256": sha(DB), "code": "NO_OFFLINE_CHECK"})

    def test_rejected_newer_grype_db_is_skipped(self):
        bad = archive_item([{"name": "malware-scan", "result": "failed", "code": "MALWARE_FOUND", "detail": "d"}])
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), FEED25: verdict_of(bad, listing_item())}))[0],
                         FEED24)

    def test_unknown_not_checkable_code_is_skipped(self):
        odd = archive_item([nc("something-new", "UNHEARD_OF")])
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), FEED25: verdict_of(odd)}))[0], FEED24)

    def test_only_the_two_known_codes_are_allowed(self):
        self.assertEqual(vuln_db.ALLOWED_CODES, ("NO_OFFLINE_CHECK", "SCAN_LIMIT"))

    def test_failed_catalog_match_is_skipped(self):
        item = archive_item()
        item["checks"][-1] = {"name": "catalog-match", "result": "failed", "code": "NOT_IN_CATALOG", "detail": "d"}
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), FEED25: verdict_of(item)}))[0], FEED24)

    def test_a_match_that_is_not_by_listing_is_skipped(self):
        # A pinned-hash match is not the vendor listing's checksum, whatever else passed.
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), FEED25: verdict_of(archive_item(match_by="sha256"))}))[0],
                         FEED24)

    def test_the_listing_file_alone_is_not_a_database(self):
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({FEED25: verdict_of(listing_item())}))

    def test_two_archives_in_one_drop_are_ambiguous(self):
        other = archive_item(data=b"another")
        other["path"] = ARCHIVE + ".other"
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({FEED25: verdict_of(archive_item(), other)}))

    def test_a_failed_drop_check_or_odd_shape_is_skipped(self):
        failed = verdict_of(drop_check={"result": "failed", "code": "BAD_MAP"})
        for v in (failed, None, "passed", {"drop_check": {"result": "passed"}, "items": "x"}):
            with self.subTest(v=v), self.assertRaises(NoVulnDb):
                self.pick(self.picker({FEED25: v}))

    def test_an_entry_without_the_listing_method_gives_no_database(self):
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({FEED25: verdict_of()}, {"grype-db": {"verification": {"method": "sha256"}}}))
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({FEED25: verdict_of()}, {}))

    def test_no_feed_drop_raises_no_vuln_db(self):
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({}))
        self.assertTrue(issubclass(NoVulnDb, ToolError))  # run() treats it as a fault

    def test_a_non_feed_drop_never_counts(self):
        with self.assertRaises(NoVulnDb):
            self.pick(self.picker({"drop-20261125-11-oci": verdict_of()}))

    def test_a_future_dated_feed_drop_is_skipped(self):
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), "drop-20261230-1-feed": verdict_of()}))[0], FEED24)
        # One day ahead is allowed, for a DMZ clock that runs a little fast.
        self.assertEqual(self.pick(self.picker({FEED24: verdict_of(), "drop-20261129-1-feed": verdict_of()}))[0],
                         "drop-20261129-1-feed")

    def test_note_verdict_feeds_later_drops(self):
        p = self.picker({FEED24: verdict_of()})
        p.note_verdict(FEED26, verdict_of())
        self.assertEqual(self.pick(p)[0], FEED26)

    def test_names_compare_by_date_then_number(self):
        p = self.picker({"drop-20261125-9-feed": verdict_of(), "drop-20261125-10-feed": verdict_of()})
        self.assertEqual(self.pick(p)[0], "drop-20261125-10-feed")

    def test_current_feed_drop_uses_its_own_results(self):
        item = SimpleNamespace(path=ARCHIVE, kind="file", sha256=sha(DB), product_id="grype-db")
        cm = Check("catalog-match", "passed", None, "d", match={"entry": "grype-db", "by": "listing", "value": sha(DB)})
        results = {ARCHIVE: [Check("listing", "not-checkable", "NO_OFFLINE_CHECK", "d"), cm]}
        p = self.picker({})
        feed, subject = p.pick(FEED25, SimpleNamespace(items=[item]), results, today=TODAY)
        self.assertEqual((feed, subject["sha256"]), (FEED25, sha(DB)))
        results[ARCHIVE] = [Check("catalog-match", "failed", "NOT_IN_CATALOG", "d")]
        with self.assertRaises(NoVulnDb):
            p.pick(FEED25, SimpleNamespace(items=[item]), results, today=TODAY)


def make_db(path, vulns=120, systems=12, aliases=(), os_rows_=None):
    """A tiny stand-in for grype's v6 database, with the tables and columns the code reads."""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE vulnerability_handles (id INTEGER PRIMARY KEY, name TEXT)")
    con.executemany("INSERT INTO vulnerability_handles (name) VALUES (?)", [("CVE-%d" % i,) for i in range(vulns)])
    con.execute("CREATE TABLE operating_systems (id INTEGER PRIMARY KEY, name TEXT, release_id TEXT, "
                "major_version TEXT, minor_version TEXT, label_version TEXT, codename TEXT, channel TEXT, "
                "eol_date TEXT, eoas_date TEXT)")
    rows = os_rows_ if os_rows_ is not None else [("fakeos%d" % i, "1") for i in range(systems)]
    con.executemany("INSERT INTO operating_systems (name, major_version) VALUES (?, ?)", rows)
    con.execute("CREATE TABLE operating_system_specifier_overrides (alias TEXT, version TEXT, version_pattern TEXT, "
                "codename TEXT, rolling INTEGER, replacement TEXT, replacement_major_version TEXT)")
    con.executemany("INSERT INTO operating_system_specifier_overrides (alias, replacement, replacement_major_version) "
                    "VALUES (?, ?, ?)", aliases)
    con.commit()
    con.close()


class FakeGrype:
    """`run` for stage: `db import` puts a prepared database in the cache folder, `db status` answers."""

    def __init__(self, tmp, db_kwargs=None, status=None, import_rc=0, status_rc=0, status_out=None):
        self.calls = []
        self.status = {"schemaVersion": "v6.1.10", "from": "manual import", "built": BUILT, "valid": True}
        self.status.update(status or {})
        self.import_rc, self.status_rc, self.status_out = import_rc, status_rc, status_out
        self.src = os.path.join(tmp, "prepared.db")
        make_db(self.src, **(db_kwargs or {}))

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        cache = kw["env"]["GRYPE_DB_CACHE_DIR"]
        argv = argv[argv.index("grype"):]  # `offline` may put a wrapper in front
        if argv[:3] == ["grype", "db", "import"]:
            assert os.path.isfile(argv[3]), "the archive must exist while grype imports it"
            if self.import_rc == 0:
                os.makedirs(os.path.join(cache, "6"), exist_ok=True)
                shutil.copy(self.src, os.path.join(cache, "6", "vulnerability.db"))
            return SimpleNamespace(returncode=self.import_rc, stdout=b"", stderr=b"boom\n\x1b[31mred")
        if argv[:3] == ["grype", "db", "status"]:
            out = self.status_out if self.status_out is not None else json.dumps(self.status).encode()
            return SimpleNamespace(returncode=self.status_rc, stdout=out, stderr=b"")
        raise AssertionError("unexpected argv %s" % argv)


class StageTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The stand-in database has 120 vulnerabilities, so the floor drops to 100 for these tests.
        patch = mock.patch.object(vuln_db, "VULN_DB_MIN_VULNS", 100)
        patch.start()
        self.addCleanup(patch.stop)
        self.set_drop()

    def set_drop(self, listing_checksum=None, archive=DB, listing=None, records=None):
        stated = "sha256:" + (listing_checksum or sha(DB))
        listing = listing if listing is not None else json.dumps(
            {"schemaVersion": "6.1.10", "built": BUILT, "path": "x.tar.zst", "checksum": stated}).encode()
        content = {ARCHIVE: archive, LISTING: listing}
        recs = records or {
            "feed/grype-db": {"ecosystem": "raw", "product_id": "grype-db", "drop_path": "content/feed/grype-db"},
            "feed/grype-db-listing": {"ecosystem": "raw", "product_id": "grype-db", "metadata_type": "listing",
                                      "drop_path": LISTING}}
        base, sums = build_drop(FEED25, content, recs)
        self.nexus = FakeNexus(base.files)
        self.ledger = {FEED25: {"sums_sha256": sums}}
        self.subject = {"path": ARCHIVE, "sha256": sha(archive), "code": "NO_OFFLINE_CHECK"}

    def stage(self, run=None, listing=None, offline=None, subject=None, **kw):
        run = run or FakeGrype(self.root, **kw)
        return run, stage(self.nexus, self.ledger, FEED25, subject or self.subject, listing, self.root,
                          run=run, offline=offline)

    def test_stage_imports_checks_and_describes_the_database(self):
        seen = []
        run, db = self.stage(offline=lambda argv: seen.append(list(argv)) or ["unshare", "--net"] + argv,
                             db_kwargs={"aliases": [("alma", "fakeos1", None)]})
        self.assertEqual((db.feed_drop, db.sha256, db.built, db.schema, db.code),
                         (FEED25, sha(DB), BUILT, "v6.1.10", "NO_OFFLINE_CHECK"))
        self.assertTrue(db.path.endswith(os.path.join("cache", "6", "vulnerability.db")))
        self.assertEqual(db.cache_dir, os.path.join(self.root, "grypedb-" + FEED25, "cache"))
        self.assertIn(("fakeos1", "1"), db.os)
        self.assertIn(("alma", "1"), db.os)  # an alias
        # Both grype calls went through offline, with the cache folder and the offline switches set.
        argvs = [c[0] for c in run.calls]
        self.assertEqual([a[:2] for a in argvs], [["unshare", "--net"]] * 2)
        self.assertEqual([a[2:5] for a in argvs], [["grype", "db", "import"], ["grype", "db", "status"]])
        self.assertEqual(argvs[1][-2:], ["-o", "json"])
        for _, kw in run.calls:
            self.assertEqual(kw["env"]["GRYPE_DB_CACHE_DIR"], db.cache_dir)
            self.assertEqual(kw["env"]["GRYPE_DB_AUTO_UPDATE"], "false")
            self.assertEqual(kw["env"]["GRYPE_DB_VALIDATE_AGE"], "false")
            self.assertEqual(kw["env"]["GRYPE_CHECK_FOR_APP_UPDATE"], "false")
            self.assertEqual(kw["timeout"], vuln_db.TIMEOUT)
        self.assertEqual(seen[0][:3], ["grype", "db", "import"])
        # The 200 MB archive is gone after the import; the database stays.
        self.assertEqual(os.listdir(os.path.join(self.root, "grypedb-" + FEED25)), ["cache"])

    def test_stage_without_offline_runs_the_argv_as_given(self):
        run, _ = self.stage()
        self.assertEqual(run.calls[0][0][:3], ["grype", "db", "import"])

    def test_odd_archive_name_is_no_vuln_db(self):
        # The path comes from the DMZ. A name that is not a plain file name must not reach the disk.
        real = vuln_db.drop_map.read_drop
        for odd in ("content/feed/grype-db/..", "content/feed/grype-db/.", "content/feed/grype-db/",
                    "content/feed/grype-db/a b.tar.zst", "content/feed/grype-db/-x.tar.zst",
                    "content/feed/grype-db/a\b.tar.zst"):
            def reading(nexus, drop, sums, odd=odd):
                dm = real(nexus, drop, sums)
                for i in dm.items:
                    if i.path == ARCHIVE:
                        i.path = odd
                return dm
            with self.subTest(odd=odd), mock.patch.object(vuln_db.drop_map, "read_drop", reading):
                subject = dict(self.subject, path=odd)
                with self.assertRaises(NoVulnDb):
                    self.stage(subject=subject)

    def test_archive_is_saved_under_a_name_that_cannot_clash(self):
        # A file called `cache` or `listing.json` would break the folder, so the name gets a prefix.
        real = vuln_db.drop_map.read_drop
        seen = []

        def reading(nexus, drop, sums):
            dm = real(nexus, drop, sums)
            for i in dm.items:
                if i.path == ARCHIVE:
                    i.path = "content/feed/grype-db/cache"
            return dm
        run = FakeGrype(self.root)
        orig = run.__call__

        def spy(argv, **kw):
            if "import" in argv:
                seen.append(os.path.basename(argv[-1]))
            return orig(argv, **kw)
        with mock.patch.object(vuln_db.drop_map, "read_drop", reading):
            self.stage(run=spy, subject=dict(self.subject, path="content/feed/grype-db/cache"))
        self.assertEqual(seen, ["archive-cache"])

    def test_stage_takes_a_listing_from_the_caller(self):
        stated = json.dumps({"checksum": sha(DB)}).encode()  # no sha256: prefix is fine too
        self.set_drop(listing=b"not json")  # the drop's own listing would fail; the caller's wins
        _, db = self.stage(listing=stated)
        self.assertEqual(db.sha256, sha(DB))

    def test_sha256_mismatch_raises(self):
        # The map lists DB's hash, but the verdict named other bytes.
        with self.assertRaises(NoVulnDb):
            self.stage(subject=dict(self.subject, sha256=sha(b"other")))
        # Quarantine now serves other bytes for the hash SHA256SUMS lists.
        self.nexus.files["sha256/%s/%s" % (sha(DB), ARCHIVE.rsplit("/", 1)[-1])] = b"tampered"
        run = FakeGrype(self.root)
        with self.assertRaises(NoVulnDb):
            stage(self.nexus, self.ledger, FEED25, self.subject, None, self.root, run=run)
        self.assertEqual(run.calls, [])  # grype never saw the tampered file
        self.assertFalse(os.path.exists(os.path.join(self.root, "grypedb-" + FEED25, os.path.basename(ARCHIVE))))

    def test_archive_that_hashes_differently_from_the_verdict_raises(self):
        # SHA256SUMS and the stored file agree with each other but not with the verdict's subject.
        other = b"a different archive"
        self.set_drop(archive=other, listing_checksum=sha(other))
        with self.assertRaises(NoVulnDb):
            self.stage(subject=dict(self.subject, sha256=sha(DB)))

    def test_listing_mismatch_raises(self):
        self.set_drop(listing_checksum=sha(b"another archive"))
        run = FakeGrype(self.root)
        with self.assertRaises(NoVulnDb):
            self.stage(run=run)
        self.assertEqual(run.calls, [])  # no import for an archive the listing does not name

    def test_unreadable_or_missing_listing_raises(self):
        self.set_drop(listing=b"not json")
        with self.assertRaises(NoVulnDb):
            self.stage()
        self.set_drop(records={"feed/grype-db": {"ecosystem": "raw", "product_id": "grype-db",
                                                 "drop_path": "content/feed/grype-db"}})
        with self.assertRaises(NoVulnDb):
            self.stage()

    def test_status_invalid_raises(self):
        for kw in ({"status": {"valid": False}}, {"status": {"valid": "yes"}}, {"status_out": b"not json"},
                   {"status_out": b"[]"}, {"status": {"built": "yesterday"}}, {"status": {"schemaVersion": ""}},
                   {"status_rc": 1}):
            with self.subTest(kw=kw), self.assertRaises(NoVulnDb):
                self.stage(**kw)

    def test_import_failure_raises_with_a_clean_message(self):
        with self.assertRaises(NoVulnDb) as cm:
            self.stage(import_rc=1)
        self.assertIn("exited 1", str(cm.exception))
        self.assertNotIn("\x1b", str(cm.exception))

    def test_a_tool_that_cannot_run_or_hangs_raises(self):
        def missing(argv, **kw):
            raise FileNotFoundError("grype")

        def hangs(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)
        for run in (missing, hangs):
            with self.subTest(run=run.__name__), self.assertRaises(NoVulnDb):
                self.stage(run=run)

    def test_low_row_count_database_is_not_used(self):
        with self.assertRaises(NoVulnDb):
            self.stage(db_kwargs={"vulns": 5})

    def test_ledger_and_map_problems_raise(self):
        with self.assertRaises(NoVulnDb):
            stage(self.nexus, {}, FEED25, self.subject, None, self.root, run=FakeGrype(self.root))
        with self.assertRaises(NoVulnDb):
            stage(self.nexus, {FEED25: {"sums_sha256": "0" * 64}}, FEED25, self.subject, None, self.root,
                  run=FakeGrype(self.root))
        with self.assertRaises(NoVulnDb):  # the map has no such archive
            self.stage(subject=dict(self.subject, path="content/feed/grype-db/other"))

    def _promoted(self, *gone, approved=None):
        """Quarantine has lost the files in `gone` (a promotion moved them). approved-raw holds them, or `approved`."""
        quarantine, calls = dict(self.nexus.files), []
        held = {self.nexus_path(g): quarantine[self.nexus_path(g)] for g in gone}
        held.update(approved or {})
        for g in gone:
            del quarantine[self.nexus_path(g)]

        class TwoRepos(FakeNexus):
            def download(me, repo, path, dest):
                calls.append((repo, path))
                if repo == drop_map.QRAW and path in me.fail_download:
                    raise NexusError("GET /repository/%s/%s: Nexus answered 500" % (repo, path), 500)
                src = held if repo == drop_map.ARAW else quarantine
                if path not in src:
                    raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
                with open(dest, "wb") as f:
                    f.write(src[path])
        self.nexus = TwoRepos(quarantine)
        return calls

    def nexus_path(self, content_path):
        """Where the stored file sits in Nexus: sha256/<hex>/<name>."""
        name = "/" + content_path.rsplit("/", 1)[-1]
        return next(k for k in self.nexus.files if k.startswith("sha256/") and k.endswith(name))

    def test_quarantine_hit_never_touches_approved(self):
        calls = self._promoted()
        self.stage()
        self.assertEqual({r for r, _ in calls}, {drop_map.QRAW})

    def test_a_promoted_archive_is_read_from_approved_raw(self):
        calls = self._promoted(ARCHIVE)
        _, db = self.stage()
        self.assertEqual(db.sha256, sha(DB))
        self.assertEqual([r for r, _ in calls].count(drop_map.ARAW), 1)

    def test_a_promoted_listing_is_read_from_approved_raw(self):
        calls = self._promoted(LISTING)
        _, db = self.stage()
        self.assertEqual(db.sha256, sha(DB))
        self.assertEqual([r for r, _ in calls].count(drop_map.ARAW), 1)

    def test_404_in_both_places_is_no_vuln_db(self):
        self._promoted(ARCHIVE)
        orig = self.nexus.download

        def none_approved(repo, path, dest):
            if repo == drop_map.ARAW:
                raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
            return orig(repo, path, dest)
        self.nexus.download = none_approved
        with self.assertRaises(NoVulnDb):
            self.stage()

    def test_an_approved_archive_with_the_wrong_hash_is_no_vuln_db(self):
        self._promoted(ARCHIVE, approved={self.nexus_path(ARCHIVE): b"not the database"})
        with self.assertRaises(NoVulnDb):
            self.stage()

    def test_only_a_404_falls_back(self):
        calls = self._promoted()
        self.nexus.fail_download.add(self.nexus_path(ARCHIVE))
        with self.assertRaises(NexusError):
            self.stage()
        self.assertNotIn(drop_map.ARAW, {r for r, _ in calls})

    def test_nexus_faults_pass_through(self):
        self.nexus.fail_download.add("sha256/%s/%s" % (sha(DB), ARCHIVE.rsplit("/", 1)[-1]))
        with self.assertRaises(NexusError):
            self.stage()

    def test_stage_reads_the_map_like_read_drop_does(self):
        dm = read_drop(self.nexus, FEED25, self.ledger[FEED25]["sums_sha256"])
        self.assertEqual(sorted(i.path for i in dm.items), sorted([ARCHIVE, LISTING]))


class SanityAndOsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = os.path.join(self.tmp, "v.db")

    def test_sanity_accepts_a_full_database(self):
        make_db(self.path, vulns=vuln_db.VULN_DB_MIN_VULNS, systems=vuln_db.VULN_DB_MIN_OS)
        sanity(self.path)

    def test_the_minimums_are_pinned(self):
        self.assertEqual((vuln_db.VULN_DB_MIN_VULNS, vuln_db.VULN_DB_MIN_OS), (100_000, 10))

    def test_sanity_low_row_count_raises(self):
        make_db(self.path, vulns=vuln_db.VULN_DB_MIN_VULNS - 1)
        with self.assertRaises(NoVulnDb):
            sanity(self.path)
        make_db(os.path.join(self.tmp, "b.db"), systems=vuln_db.VULN_DB_MIN_OS - 1)
        with self.assertRaises(NoVulnDb):
            sanity(os.path.join(self.tmp, "b.db"))

    def test_sanity_on_something_that_is_not_a_database_raises(self):
        with open(self.path, "wb") as f:
            f.write(b"this is not sqlite" * 100)
        with self.assertRaises(NoVulnDb):
            sanity(self.path)
        with self.assertRaises(NoVulnDb):
            sanity(os.path.join(self.tmp, "missing.db"))  # mode=ro never creates it
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "missing.db")))

    def test_sanity_with_the_tables_missing_raises(self):
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE other (x)")
        con.commit()
        con.close()
        with self.assertRaises(NoVulnDb):
            sanity(self.path)

    def test_os_rows_lists_name_and_major_in_lower_case(self):
        make_db(self.path, os_rows_=[("AlmaLinux", "10"), ("almalinux", "9"), ("ubuntu", "24"), ("ubuntu", "24"),
                                     ("nomajor", None), ("blank", "")])
        self.assertEqual(os_rows(self.path), {("almalinux", "10"), ("almalinux", "9"), ("ubuntu", "24")})

    def test_os_rows_applies_aliases(self):
        make_db(self.path, os_rows_=[("rhel", "8"), ("rhel", "9"), ("rhel", "10"), ("ubuntu", "24")],
                aliases=[("alma", "rhel", None), ("rocky", "RHEL", "9"), ("centos", "rhel", "8"),
                         ("ghost", "nothing-like-it", None)])
        got = os_rows(self.path)
        self.assertEqual({r for r in got if r[0] == "alma"}, {("alma", "8"), ("alma", "9"), ("alma", "10")})
        self.assertEqual({r for r in got if r[0] == "rocky"}, {("rocky", "9")})  # pinned to major 9
        self.assertEqual({r for r in got if r[0] == "centos"}, {("centos", "8")})
        self.assertFalse([r for r in got if r[0] == "ghost"])
        self.assertIn(("rhel", "10"), got)

    def test_table_that_is_a_view_is_no_vuln_db(self):
        # A view in a table's place could make COUNT(*) run for ever, so only real tables are read.
        for name in (vuln_db.T_VULNS, vuln_db.T_OS):
            make_db(self.path)
            con = sqlite3.connect(self.path)
            con.execute("DROP TABLE %s" % name)
            con.execute("CREATE VIEW %s AS SELECT 1 AS id, 'x' AS name, '1' AS major_version" % name)
            con.commit()
            con.close()
            with self.subTest(name=name):
                with self.assertRaises(NoVulnDb):
                    sanity(self.path)
                if name == vuln_db.T_OS:  # os_rows never reads the vulnerability table
                    with self.assertRaises(NoVulnDb):
                        os_rows(self.path)

    def test_an_alias_table_that_is_a_view_is_no_vuln_db(self):
        make_db(self.path)
        con = sqlite3.connect(self.path)
        con.execute("DROP TABLE %s" % vuln_db.T_ALIAS)
        con.execute("CREATE VIEW %s AS SELECT 'a' AS alias, 'b' AS replacement" % vuln_db.T_ALIAS)
        con.commit()
        con.close()
        with self.assertRaises(NoVulnDb):
            os_rows(self.path)

    def test_the_connection_distrusts_the_schema(self):
        make_db(self.path)
        con = vuln_db._connect(self.path)
        try:
            self.assertEqual(con.execute("PRAGMA trusted_schema").fetchone()[0], 0)
        finally:
            con.close()

    def test_slow_query_is_aborted(self):
        make_db(self.path)
        ticks = iter(range(0, 10_000_000, 1000))  # a fake clock: every look is 1000 s later
        with mock.patch.object(vuln_db, "_clock", lambda: next(ticks)),                 mock.patch.object(vuln_db, "PROGRESS_STEPS", 1):
            with self.assertRaises(NoVulnDb) as ctx:
                sanity(self.path)
            self.assertIn("too long", str(ctx.exception))
            with self.assertRaises(NoVulnDb):
                os_rows(self.path)

    def test_a_fast_query_is_not_aborted(self):
        make_db(self.path, os_rows_=[("ubuntu", "24")])
        with mock.patch.object(vuln_db, "PROGRESS_STEPS", 1):
            self.assertEqual(os_rows(self.path), {("ubuntu", "24")})
        self.assertEqual(vuln_db.QUERY_LIMIT, 120)

    def test_alias_with_version_pattern_is_skipped(self):
        # An alias that sets a version, a pattern or a channel is narrower than "every major".
        make_db(self.path, os_rows_=[("rhel", "8"), ("rhel", "9")],
                aliases=[("alma", "rhel", None)])
        con = sqlite3.connect(self.path)
        con.execute("ALTER TABLE %s ADD COLUMN channel TEXT" % vuln_db.T_ALIAS)
        con.executemany("INSERT INTO %s (alias, replacement, version, version_pattern, channel) "
                        "VALUES (?, 'rhel', ?, ?, ?)" % vuln_db.T_ALIAS,
                        [("pinned", "9.1", None, None), ("pattern", None, "9.*", None),
                         ("chan", None, None, "eus"), ("blank", "", "", "")])
        con.commit()
        con.close()
        got = os_rows(self.path)
        self.assertEqual({r[0] for r in got}, {"rhel", "alma", "blank"})
        self.assertEqual({r for r in got if r[0] == "alma"}, {("alma", "8"), ("alma", "9")})

    def test_os_rows_without_the_alias_columns_still_returns_the_table(self):
        make_db(self.path, os_rows_=[("ubuntu", "24")])
        con = sqlite3.connect(self.path)
        con.execute("DROP TABLE operating_system_specifier_overrides")
        con.execute("CREATE TABLE operating_system_specifier_overrides (something_else TEXT)")
        con.commit()
        con.close()
        self.assertEqual(os_rows(self.path), {("ubuntu", "24")})  # an unknown alias is never covered

    def test_os_rows_on_a_broken_file_raises(self):
        with open(self.path, "wb") as f:
            f.write(b"nope" * 100)
        with self.assertRaises(NoVulnDb):
            os_rows(self.path)

    def test_a_path_with_odd_characters_opens(self):
        odd = os.path.join(self.tmp, "a b#c?d%e")
        os.makedirs(odd)
        path = os.path.join(odd, "v.db")
        make_db(path, os_rows_=[("ubuntu", "24")])
        self.assertEqual(os_rows(path), {("ubuntu", "24")})


class RecordTests(unittest.TestCase):
    def db(self, built=BUILT):
        return VulnDb(FEED25, sha(DB), built, "v6.1.10", "/x/vulnerability.db", frozenset(), "/x", "NO_OFFLINE_CHECK")

    def test_record_has_age_days(self):
        rec = self.db().record("2026-11-28T06:20:05Z")
        self.assertEqual(rec, {"feed_drop": FEED25, "sha256": sha(DB), "built": BUILT, "age_days": 6,
                               "schema": "v6.1.10", "code": "NO_OFFLINE_CHECK"})

    def test_age_is_whole_days_rounded_down(self):
        self.assertEqual(self.db().record("2026-11-22T06:20:05Z")["age_days"], 0)
        self.assertEqual(self.db().record("2026-11-22T06:20:06Z")["age_days"], 1)


if __name__ == "__main__":
    unittest.main()
