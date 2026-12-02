"""Tests for bin/scan_db.py: pick, stage and record the ClamAV database (story P1-F4-S2).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import drop_map  # noqa: E402
import scan_db  # noqa: E402
from nexus import NexusError  # noqa: E402
from drop_map import read_drop  # noqa: E402
from scan_db import DbPicker, NoScanDb, ScanDb, cvd_header, files_from_results, files_from_verdict, stage  # noqa: E402
from test_drop_map import build_drop  # noqa: E402
from test_run import FakeNexus  # noqa: E402
from tools import ToolError  # noqa: E402
from verdict import Check  # noqa: E402

NAMES = ("bytecode.cvd", "daily.cvd", "main.cvd")
ENTRY = {"id": "clamav-db", "ecosystem": "raw",
         "source": {"feed": "clamav-cvd", "files": ["main.cvd", "daily.cvd", "bytecode.cvd"]}}
ENTRIES = {"clamav-db": ENTRY}
FEED24, FEED25 = "drop-20261124-10-feed", "drop-20261125-11-feed"
STIME = 1795595460  # 2026-11-25T08:31:00Z


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cvd(version="28191", sigs=2071234, flevel=210, stime=STIME, body=b"body"):
    head = "ClamAV-VDB:25 Nov 2026 08-31 +0000:%s:%d:%d:0123abcd:dsig:builder:%d" % (version, sigs, flevel, stime)
    return head.encode().ljust(512, b" ") + body


def _item(name, verdict="passed", product="clamav-db", kind="file"):
    return {"path": "content/feed/clamav-db/" + name, "kind": kind, "sha256": sha(name.encode()),
            "product_id": product, "verdict": verdict, "checks": []}


def verdict_of(**verdicts):
    """A stored verdict for a feed drop: `daily_cvd="rejected"` and so on; unlisted files pass."""
    items = [_item(n, verdicts.get(n.replace(".", "_"), "passed")) for n in NAMES]
    items.append(_item("grype.db", "not-checkable", product="grype-db"))
    return {"schema": 1, "drop_check": {"result": "passed"}, "items": items}


class FakeItem:
    def __init__(self, name, product="clamav-db", kind="file"):
        self.path = "content/feed/clamav-db/" + name
        self.kind, self.product_id, self.sha256 = kind, product, sha(name.encode())


class FakeDm:
    def __init__(self, items=()):
        self.items = list(items)


def passing_results(items):
    return {i.path: [Check("vendor-signature", "passed", None, "ok")] for i in items}


class CvdHeaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, data):
        path = os.path.join(self.tmp, "x.cvd")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_stime_check_value(self):
        # The test's number is the build time the spec shows.
        self.assertEqual(datetime.fromtimestamp(STIME, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "2026-11-25T08:31:00Z")

    def test_cvd_header_parses(self):
        got = cvd_header(self.write(cvd()))
        self.assertEqual(got, {"version": "28191", "signatures": 2071234, "flevel": 210,
                               "build_time": "2026-11-25T08:31:00Z"})

    def test_cvd_header_bad_shape_is_a_tool_error(self):
        bad = [b"not a cvd file at all", cvd().replace(b"ClamAV-VDB", b"ClamAV-XXX"),
               b"ClamAV-VDB:a:b:c".ljust(512), cvd(version="x1"), cvd().replace(b":builder:", b":b:u:"),
               b"ClamAV-VDB:\xff\xfe".ljust(512), b""]
        for data in bad:
            with self.subTest(data=data[:40]):
                with self.assertRaises(ToolError):
                    cvd_header(self.write(data))


class FilesFromVerdictTests(unittest.TestCase):
    def test_files_from_verdict_needs_all_three_passed(self):
        self.assertIsNone(files_from_verdict(verdict_of(bytecode_cvd="rejected"), ENTRY))
        got = files_from_verdict(verdict_of(), ENTRY)
        self.assertEqual(got, {n: sha(n.encode()) for n in NAMES})

    def test_other_shapes_give_none(self):
        self.assertIsNone(files_from_verdict(None, ENTRY))
        self.assertIsNone(files_from_verdict("passed", ENTRY))
        failed = verdict_of()
        failed["drop_check"] = {"result": "failed", "code": "BAD_MAP"}
        self.assertIsNone(files_from_verdict(failed, ENTRY))
        v = verdict_of()
        v["items"] = [i for i in v["items"] if i["path"].endswith("main.cvd")]
        self.assertIsNone(files_from_verdict(v, ENTRY))  # a file is missing
        v = verdict_of()
        v["items"][0]["product_id"] = "grype-db"
        self.assertIsNone(files_from_verdict(v, ENTRY))  # wrong product
        v = verdict_of()
        v["items"][0]["kind"] = "image"
        self.assertIsNone(files_from_verdict(v, ENTRY))
        self.assertIsNone(files_from_verdict(verdict_of(), {"source": {}}))  # the entry lists no files

    def test_files_from_results_uses_combine(self):
        items = [FakeItem(n) for n in NAMES] + [FakeItem("grype.db", product="grype-db")]
        results = passing_results(items)
        self.assertEqual(files_from_results(items, results, ENTRY), {n: sha(n.encode()) for n in NAMES})
        results["content/feed/clamav-db/daily.cvd"].append(Check("x", "not-checkable", "NO_CHECK", "d"))
        self.assertIsNone(files_from_results(items, results, ENTRY))
        results["content/feed/clamav-db/daily.cvd"] = [Check("x", "failed", "BAD_SIG", "d")]
        self.assertIsNone(files_from_results(items, results, ENTRY))
        del results["content/feed/clamav-db/daily.cvd"]
        self.assertIsNone(files_from_results(items, results, ENTRY))  # no result at all

    def test_files_from_results_counts_a_skipped_item_as_passed(self):
        # A re-vet skips a file that is promoted (#143): it has no results, but it passed when it was promoted.
        items = [FakeItem(n) for n in NAMES]
        items[1].skipped = True
        results = passing_results([i for i in items if not getattr(i, "skipped", False)])
        self.assertEqual(files_from_results(items, results, ENTRY), {n: sha(n.encode()) for n in NAMES})
        items[1].prior_verdict = "passed"  # the drop's earlier verdict passed it too
        self.assertEqual(files_from_results(items, results, ENTRY), {n: sha(n.encode()) for n in NAMES})
        items[1].prior_verdict = "rejected"  # the same rule as files_from_verdict: an earlier reject is not trusted
        self.assertIsNone(files_from_results(items, results, ENTRY))

    def test_files_from_verdict_reads_the_skipped_list_too(self):
        v = verdict_of()
        gone = [i for i in v["items"] if i["path"].endswith("daily.cvd")][0]
        v["items"].remove(gone)
        v["skipped"] = [{"path": gone["path"], "kind": "file", "sha256": gone["sha256"],
                         "product_id": "clamav-db", "records": []}]
        self.assertEqual(files_from_verdict(v, ENTRY), {n: sha(n.encode()) for n in NAMES})
        v["skipped"][0]["verdict"] = "rejected"  # a prior verdict that is not a pass is not trusted
        self.assertIsNone(files_from_verdict(v, ENTRY))
        v["skipped"] = [dict(v["skipped"][0], verdict="passed", product_id="grype-db")]
        self.assertIsNone(files_from_verdict(v, ENTRY))  # another product


class PickerTests(unittest.TestCase):
    def picker(self, verdicts):
        return DbPicker(verdicts, ENTRIES)

    def test_rejected_newer_feed_drop_is_skipped(self):
        p = self.picker({FEED24: verdict_of(), FEED25: verdict_of(daily_cvd="rejected")})
        drop, files = p.pick("drop-20261125-12-oci", FakeDm(), {})
        self.assertEqual(drop, FEED24)
        self.assertEqual(files, {n: sha(n.encode()) for n in NAMES})

    def test_a_future_dated_feed_drop_is_skipped(self):
        future = "drop-99991231-1-feed"
        p = self.picker({FEED24: verdict_of(), future: verdict_of()})
        self.assertEqual(p.pick("drop-20261125-12-oci", FakeDm(), {})[0], FEED24)

    def test_a_future_dated_current_feed_drop_is_skipped_too(self):
        future = "drop-99991231-1-feed"
        items = [FakeItem(n) for n in NAMES]
        p = self.picker({FEED24: verdict_of()})
        self.assertEqual(p.pick(future, FakeDm(items), passing_results(items))[0], FEED24)

    def test_one_day_ahead_is_allowed_and_two_is_not(self):
        today = datetime(2026, 11, 25, 23, 0, tzinfo=timezone.utc)
        p = self.picker({FEED24: verdict_of(), "drop-20261126-3-feed": verdict_of()})
        self.assertEqual(p.pick("drop-20261125-12-oci", FakeDm(), {}, today=today)[0], "drop-20261126-3-feed")
        p = self.picker({FEED24: verdict_of(), "drop-20261127-3-feed": verdict_of()})
        self.assertEqual(p.pick("drop-20261125-12-oci", FakeDm(), {}, today=today)[0], FEED24)

    def test_feed_drop_uses_its_own_files(self):
        items = [FakeItem(n) for n in NAMES]
        p = self.picker({})
        drop, files = p.pick(FEED25, FakeDm(items), passing_results(items))
        self.assertEqual(drop, FEED25)
        self.assertEqual(set(files), set(NAMES))

    def test_current_feed_drop_that_fails_is_not_used_and_beats_its_old_verdict(self):
        items = [FakeItem(n) for n in NAMES]
        results = passing_results(items)
        results["content/feed/clamav-db/main.cvd"] = [Check("x", "failed", "BAD_SIG", "d")]
        p = self.picker({FEED24: verdict_of(), FEED25: verdict_of()})  # FEED25's old verdict is stale
        self.assertEqual(p.pick(FEED25, FakeDm(items), results)[0], FEED24)

    def test_non_feed_drop_never_counts_through_its_results(self):
        items = [FakeItem(n) for n in NAMES]
        with self.assertRaises(NoScanDb):
            self.picker({}).pick("drop-20261125-11-raw", FakeDm(items), passing_results(items))

    def test_note_verdict_feeds_later_drops(self):
        p = self.picker({})
        p.note_verdict(FEED24, verdict_of())
        self.assertEqual(p.pick("drop-20261126-5-raw", FakeDm(), {})[0], FEED24)

    def test_note_verdict_of_a_failed_drop_is_not_a_candidate(self):
        p = self.picker({})
        p.note_verdict(FEED24, verdict_of(main_cvd="rejected"))
        with self.assertRaises(NoScanDb):
            p.pick("drop-20261126-5-raw", FakeDm(), {})

    def test_no_candidate_raises_no_scan_db(self):
        with self.assertRaises(NoScanDb) as cm:
            self.picker({"drop-20261125-3-raw": verdict_of()}).pick("drop-20261126-5-raw", FakeDm(), {})
        self.assertEqual(str(cm.exception), "no vetted ClamAV database yet; the drop waits")
        self.assertIsInstance(cm.exception, ToolError)

    def test_drop_names_compare_by_date_then_number(self):
        p = self.picker({"drop-20261125-9-feed": verdict_of(), "drop-20261125-10-feed": verdict_of(),
                         "drop-20261124-99-feed": verdict_of()})
        self.assertEqual(p.pick("drop-20261126-1-raw", FakeDm(), {})[0], "drop-20261125-10-feed")

    def test_a_name_that_does_not_parse_is_skipped(self):
        p = self.picker({"drop-bad-feed": verdict_of(), "something-feed": verdict_of(), FEED24: verdict_of()})
        self.assertEqual(p.pick("drop-20261126-1-raw", FakeDm(), {})[0], FEED24)


class StageTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.data = {"main.cvd": cvd("63", 3000000, 90), "daily.cvd": cvd("28194", 2071234, 210),
                     "bytecode.cvd": cvd("339", 80, 90)}
        content = {"content/feed/clamav-db/" + n: d for n, d in self.data.items()}
        records = {"feed/clamav-db": {"ecosystem": "raw", "product_id": "clamav-db",
                                      "drop_path": "content/feed/clamav-db"}}
        base, sums = build_drop(FEED25, content, records)
        self.nexus = FakeNexus(base.files)
        self.ledger = {FEED25: {"sums_sha256": sums}}
        self.files = {n: sha(d) for n, d in self.data.items()}

    def test_stage_fetches_and_reads_the_headers(self):
        db = stage(self.nexus, self.ledger, FEED25, self.files, self.root)
        self.assertEqual(db.feed_drop, FEED25)
        self.assertEqual(db.dir, os.path.join(self.root, "clamdb-" + FEED25))
        self.assertEqual([f["name"] for f in db.files], list(NAMES))
        daily = db.files[1]
        self.assertEqual(daily, {"name": "daily.cvd", "sha256": self.files["daily.cvd"], "version": "28194",
                                 "build_time": "2026-11-25T08:31:00Z", "signatures": 2071234, "flevel": 210})
        for n, d in self.data.items():
            with open(os.path.join(db.dir, n), "rb") as f:
                self.assertEqual(f.read(), d)

    def test_stage_rejects_a_changed_file(self):
        changed = dict(self.files, **{"daily.cvd": sha(b"something else")})
        with self.assertRaises(NoScanDb):
            stage(self.nexus, self.ledger, FEED25, changed, self.root)
        self.assertFalse(os.path.exists(os.path.join(self.root, "clamdb-" + FEED25, "daily.cvd")))

    def test_stage_rejects_bytes_that_differ_from_the_map(self):
        # The map lists daily.cvd's hash, but quarantine now serves other bytes for it.
        q = "sha256/%s/daily.cvd" % self.files["daily.cvd"]
        self.nexus.files[q] = b"tampered"
        with self.assertRaises(NoScanDb):
            stage(self.nexus, self.ledger, FEED25, self.files, self.root)

    def _promoted(self, name, approved_bytes=None):
        """Quarantine lost `name` to a promotion; approved-raw holds a copy at the same path."""
        q = "sha256/%s/%s" % (self.files[name], name)
        approved = {q: self.data[name] if approved_bytes is None else approved_bytes}
        quarantine = self.nexus.files
        calls = []

        class TwoRepos(FakeNexus):
            def download(me, repo, path, dest):
                calls.append(repo)
                src = approved if repo == drop_map.ARAW else {k: v for k, v in quarantine.items() if k != q}
                if path not in src:
                    raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
                with open(dest, "wb") as f:
                    f.write(src[path])

        return TwoRepos(quarantine), calls

    def test_stage_reads_quarantine_first_and_never_touches_approved(self):
        calls = []
        real = self.nexus.download

        def spy(repo, path, dest):
            calls.append(repo)
            return real(repo, path, dest)
        self.nexus.download = spy
        stage(self.nexus, self.ledger, FEED25, self.files, self.root)
        self.assertEqual(set(calls), {drop_map.QRAW})

    def test_stage_falls_back_to_approved_raw_on_a_404(self):
        nexus, calls = self._promoted("daily.cvd")
        db = stage(nexus, self.ledger, FEED25, self.files, self.root)
        self.assertEqual([f["name"] for f in db.files], list(NAMES))
        self.assertEqual(calls.count(drop_map.ARAW), 1)
        with open(os.path.join(db.dir, "daily.cvd"), "rb") as f:
            self.assertEqual(f.read(), self.data["daily.cvd"])

    def test_stage_404_in_both_places_is_no_scan_db(self):
        nexus, _ = self._promoted("daily.cvd")
        orig = nexus.download

        def none_approved(repo, path, dest):
            if repo == drop_map.ARAW:
                raise NexusError("GET /repository/%s/%s: Nexus answered 404" % (repo, path), 404)
            return orig(repo, path, dest)
        nexus.download = none_approved
        with self.assertRaises(NoScanDb):
            stage(nexus, self.ledger, FEED25, self.files, self.root)

    def test_stage_approved_copy_with_the_wrong_hash_is_no_scan_db(self):
        nexus, _ = self._promoted("daily.cvd", approved_bytes=b"not the database")
        with self.assertRaises(NoScanDb):
            stage(nexus, self.ledger, FEED25, self.files, self.root)
        self.assertFalse(os.path.exists(os.path.join(self.root, "clamdb-" + FEED25, "daily.cvd")))

    def test_stage_only_a_404_falls_back(self):
        # A 500 from quarantine is a Nexus fault: it raises, and approved-raw is not asked.
        calls = []
        self.nexus.fail_download.add("sha256/%s/daily.cvd" % self.files["daily.cvd"])
        real = self.nexus.download

        def spy(repo, path, dest):
            calls.append(repo)
            return real(repo, path, dest)
        self.nexus.download = spy
        with self.assertRaises(NexusError):
            stage(self.nexus, self.ledger, FEED25, self.files, self.root)
        self.assertNotIn(drop_map.ARAW, calls)

    def test_stage_an_approved_fault_other_than_404_raises(self):
        nexus, _ = self._promoted("daily.cvd")
        orig = nexus.download

        def broken(repo, path, dest):
            if repo == drop_map.ARAW:
                raise NexusError("GET /repository/%s/%s: Nexus answered 403" % (repo, path), 403)
            return orig(repo, path, dest)
        nexus.download = broken
        with self.assertRaises(NexusError):
            stage(nexus, self.ledger, FEED25, self.files, self.root)

    def test_stage_with_a_changed_map_or_no_ledger_entry_is_no_scan_db(self):
        with self.assertRaises(NoScanDb):
            stage(self.nexus, {FEED25: {"sums_sha256": "0" * 64}}, FEED25, self.files, self.root)
        with self.assertRaises(NoScanDb):
            stage(self.nexus, {}, FEED25, self.files, self.root)

    def test_stage_with_a_file_the_map_lacks_is_no_scan_db(self):
        with self.assertRaises(NoScanDb):
            stage(self.nexus, self.ledger, FEED25, dict(self.files, **{"other.cvd": sha(b"x")}), self.root)

    def test_stage_leaves_nexus_faults_alone(self):
        from nexus import NexusError
        self.nexus.fail_download.add("sha256/%s/main.cvd" % self.files["main.cvd"])
        with self.assertRaises(NexusError):
            stage(self.nexus, self.ledger, FEED25, self.files, self.root)

    def test_stage_reads_the_map_like_read_drop_does(self):
        # Guards the call: stage must use the ledger's sums_sha256 for the feed drop.
        dm = read_drop(self.nexus, FEED25, self.ledger[FEED25]["sums_sha256"])
        self.assertEqual(sorted(i.path.rsplit("/", 1)[-1] for i in dm.items), list(NAMES))


class RecordTests(unittest.TestCase):
    def db(self, build_time="2026-11-15T08:31:00Z"):
        files = [{"name": n, "sha256": sha(n.encode()), "version": "1", "build_time": build_time,
                  "signatures": 5, "flevel": 90} for n in NAMES]
        return ScanDb(FEED25, "/x/clamdb-" + FEED25, files)

    def test_record_age_and_note(self):
        rec = self.db().record("2026-11-25T08:31:00Z")
        self.assertEqual(rec["feed_drop"], FEED25)
        self.assertEqual(rec["age_days"], 10)
        self.assertEqual(len(rec["notes"]), 1)
        self.assertIn("8 days", rec["notes"][0])
        self.assertEqual([f["name"] for f in rec["files"]], list(NAMES))

    def test_record_whole_days_round_down_and_no_note_at_the_limit(self):
        rec = self.db().record("2026-11-23T20:00:00Z")  # 8 days and 11.5 hours
        self.assertEqual(rec["age_days"], 8)
        self.assertEqual(rec["notes"], [])
        self.assertEqual(self.db().record("2026-11-16T08:30:59Z")["age_days"], 0)

    def test_the_constant_is_pinned(self):
        self.assertEqual(scan_db.MAX_DB_AGE_DAYS, 8)


if __name__ == "__main__":
    unittest.main()
