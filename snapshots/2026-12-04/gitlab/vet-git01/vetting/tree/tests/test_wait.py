"""Tests for the wait while a catalog import is in review (story P1-F4-S3, task 8).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import vet_drops as vd  # noqa: E402
from gitrepo import GitError  # noqa: E402
from nexus import NexusError  # noqa: E402
from test_drop_map import FakeNexus, build_drop  # noqa: E402

NOW = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
BASE = "a" * 40
CAT = "drop-20261126-5-catalog"
BRANCH = "dmz/" + "b" * 12
ENTRIES = {"almalinux-10-baseos": {"id": "almalinux-10-baseos", "v": 1}, "clamav-db": {"id": "clamav-db", "v": 1}}


def cfg(**kw):
    return vd.Config(**kw)


def ago(hours):
    return (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def say(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = fn(*args)
    return got, out.getvalue().splitlines()


def loaded(*names):
    return {n: {"status": "loaded"} for n in names}


class PendingTests(unittest.TestCase):
    def test_no_catalog_drop_never_waits(self):
        self.assertIsNone(vd.pending_import(loaded("drop-20261126-1-raw"), {}, BASE))
        self.assertIsNone(vd.pending_import({}, {}, None))
        self.assertIsNone(vd.pending_import({CAT: {"status": "rejected"}}, {}, BASE))

    def test_unimported_catalog_drop_is_pending(self):
        self.assertEqual(vd.pending_import(loaded(CAT), {}, BASE), {"drop": CAT, "branch": None})

    def test_mr_opened_not_merged_is_pending(self):
        imports = {CAT: {"status": "mr-opened", "dmz_commit": "c" * 40, "branch": BRANCH}}
        self.assertEqual(vd.pending_import(loaded(CAT), imports, BASE), {"drop": CAT, "branch": BRANCH})

    def test_mr_opened_and_merged_is_not_pending(self):
        imports = {CAT: {"status": "mr-opened", "dmz_commit": BASE, "branch": BRANCH}}
        self.assertIsNone(vd.pending_import(loaded(CAT), imports, BASE))

    def test_no_change_and_refused_are_not_pending(self):
        for status in ("no-change", "refused", "superseded"):
            imports = {CAT: {"status": status, "dmz_commit": "c" * 40}}
            self.assertIsNone(vd.pending_import(loaded(CAT), imports, BASE), status)

    def test_first_import_with_no_baseline_is_pending(self):
        imports = {CAT: {"status": "mr-opened", "dmz_commit": "c" * 40, "branch": BRANCH}}
        self.assertEqual(vd.pending_import(loaded(CAT), imports, None), {"drop": CAT, "branch": BRANCH})

    def test_the_newest_catalog_drop_counts_by_number(self):
        old, new = "drop-20261126-9-catalog", "drop-20261126-10-catalog"
        imports = {old: {"status": "mr-opened", "dmz_commit": "c" * 40, "branch": BRANCH}}
        self.assertEqual(vd.pending_import(loaded(old, new), imports, BASE), {"drop": new, "branch": None})

    def test_a_record_that_is_not_an_object_is_not_pending(self):
        self.assertIsNone(vd.pending_import(loaded(CAT), {CAT: ["mr-opened"]}, BASE))

    def test_changed_entries(self):
        main = {"a": {"id": "a"}, "b": {"id": "b"}, "c": {"id": "c"}}
        branch = {"a": {"id": "a"}, "b": {"id": "b", "x": 1}, "d": {"id": "d"}}
        self.assertEqual(vd.changed_entries(main, branch), {"b", "c", "d"})


class ShouldWaitTests(unittest.TestCase):
    PENDING = {"drop": CAT, "branch": BRANCH}

    def wait(self, drop="drop-20261126-6-feed", ids=("almalinux-10-baseos",), at=None, pending=PENDING,
             changed=frozenset({"almalinux-10-baseos"}), c=None, entries=ENTRIES):
        rec = {"status": "loaded", "handled_at": at or ago(1)}
        return say(vd.should_wait, drop, rec, set(ids), entries, pending, changed, NOW, c or cfg())

    def test_drop_with_a_new_product_waits(self):
        got, lines = self.wait(ids=["brand-new"], changed=set())
        self.assertEqual((got, lines), (True, []))

    def test_drop_with_a_changed_entry_waits(self):
        self.assertEqual(self.wait(ids=["almalinux-10-baseos"])[0], True)

    def test_feed_drop_untouched_by_the_change_does_not_wait(self):
        self.assertEqual(self.wait(ids=["clamav-db"], changed={"almalinux-10-baseos"}), (False, []))

    def test_a_drop_with_no_product_ids_does_not_wait(self):
        self.assertEqual(self.wait(ids=[]), (False, []))

    def test_no_pending_import_does_not_wait(self):
        self.assertEqual(self.wait(ids=["brand-new"], pending=None), (False, []))

    def test_older_drop_does_not_wait(self):
        self.assertEqual(self.wait(drop="drop-20261126-4-raw", ids=["brand-new"]), (False, []))
        self.assertEqual(self.wait(drop="drop-20261125-99-raw", ids=["brand-new"]), (False, []))

    def test_a_drop_at_the_same_number_waits(self):
        self.assertEqual(self.wait(drop="drop-20261126-5-raw", ids=["brand-new"])[0], True)

    def test_cap_stops_the_wait(self):
        self.assertEqual(self.wait(ids=["brand-new"], at=ago(167))[0], True)
        got, lines = self.wait(ids=["brand-new"], at=ago(168))
        self.assertEqual((got, lines), (False, ["WARN CATALOG_WAIT_OVER drop-20261126-6-feed"]))

    def test_a_future_handled_at_counts_as_past_the_cap(self):
        self.assertEqual(vd._past_cap({"handled_at": ago(-1)}, NOW, cfg()), True)

    def test_the_cap_is_the_config_value(self):
        self.assertEqual(self.wait(ids=["brand-new"], at=ago(2), c=cfg(wait_hours=2))[0], False)
        self.assertEqual(self.wait(ids=["brand-new"], at=ago(2), c=cfg(wait_hours=3))[0], True)

    def test_no_warning_for_a_drop_that_would_not_wait_anyway(self):
        self.assertEqual(self.wait(ids=["clamav-db"], at=ago(900)), (False, []))

    def test_a_missing_or_bad_handled_at_counts_as_past_the_cap(self):
        for rec in ({}, {"handled_at": None}, {"handled_at": "yesterday"}, {"handled_at": 7}):
            got, lines = say(vd.should_wait, "drop-20261126-6-feed", rec, {"brand-new"}, ENTRIES,
                             self.PENDING, set(), NOW, cfg())
            self.assertEqual((got, lines), (False, ["WARN CATALOG_WAIT_OVER drop-20261126-6-feed"]), rec)

    def test_vet_again_never_waits(self):
        self.assertEqual(self.wait(ids=["brand-new"], c=cfg(again="drop-20261126-6-feed")), (False, []))

    def test_an_unknown_import_makes_every_product_count_as_changed(self):
        # Taylor, 2026-11-27: with no record, or an unreadable branch, a bump of a product the
        # catalog already has must wait too. It cannot be told apart from the change in review.
        self.assertEqual(self.wait(ids=["almalinux-10-baseos"], changed=None), (True, []))
        self.assertEqual(self.wait(ids=["clamav-db"], changed=None), (True, []))
        self.assertEqual(self.wait(ids=["almalinux-10-baseos", "brand-new"], changed=None), (True, []))

    def test_an_unknown_import_still_has_the_cap_and_the_other_exits(self):
        got, lines = self.wait(ids=["almalinux-10-baseos"], changed=None, at=ago(168))
        self.assertEqual((got, lines), (False, ["WARN CATALOG_WAIT_OVER drop-20261126-6-feed"]))
        self.assertEqual(self.wait(ids=[], changed=None), (False, []))
        self.assertEqual(self.wait(ids=["clamav-db"], changed=None, pending=None), (False, []))
        self.assertEqual(self.wait(drop="drop-20261126-4-raw", ids=["clamav-db"], changed=None), (False, []))
        self.assertEqual(self.wait(ids=["clamav-db"], changed=None, c=cfg(again="drop-20261126-6-feed")),
                         (False, []))

    def test_hostile_name_still_capped(self):
        name = "drop-99991231-999999-raw"
        self.assertEqual(self.wait(drop=name, ids=["unknown"], at=ago(167), changed=None)[0], True)
        got, lines = self.wait(drop=name, ids=["unknown"], at=ago(168), changed=None)
        self.assertEqual((got, lines), (False, ["WARN CATALOG_WAIT_OVER " + name]))


def raw_drop_of(name, *product_ids):
    content = {"content/raw/%s/f" % p: ("data " + p).encode() for p in product_ids if p}
    records = {"raw/%s" % p: {"ecosystem": "raw", "product_id": p, "drop_path": "content/raw/%s/f" % p}
               for p in product_ids if p}
    return build_drop(name, content, records)


class MakeWaitTests(unittest.TestCase):
    PENDING = {"drop": CAT, "branch": BRANCH}
    NAME = "drop-20261126-6-raw"

    def make(self, nexus, sums, pending=PENDING, changed=None, c=None):
        ledger = {self.NAME: {"status": "loaded", "sums_sha256": sums, "handled_at": ago(1)}}
        return vd.make_wait(nexus, ledger, ENTRIES, pending, changed, NOW, c or cfg())

    def test_waits_for_an_unknown_product_and_names_the_catalog_drop(self):
        nexus, sums = raw_drop_of(self.NAME, "brand-new")
        self.assertEqual(self.make(nexus, sums)(self.NAME), CAT)

    def test_waits_for_a_changed_product(self):
        nexus, sums = raw_drop_of(self.NAME, "almalinux-10-baseos")
        self.assertEqual(self.make(nexus, sums, changed={"almalinux-10-baseos"})(self.NAME), CAT)
        self.assertIsNone(self.make(nexus, sums, changed={"clamav-db"})(self.NAME))

    def test_no_record_yet_makes_a_bump_of_an_existing_product_wait(self):
        nexus, sums = raw_drop_of(self.NAME, "almalinux-10-baseos")
        self.assertEqual(self.make(nexus, sums, pending={"drop": CAT, "branch": None}, changed=None)(self.NAME),
                         CAT)

    def test_a_drop_with_no_sums_does_not_wait_so_vet_drop_names_the_fault(self):
        nexus, sums = raw_drop_of(self.NAME, "brand-new")
        del nexus.files["drops/%s/SHA256SUMS" % self.NAME]
        self.assertIsNone(self.make(nexus, sums)(self.NAME))

    def test_an_item_with_no_record_is_ignored(self):
        # Its path is in SHA256SUMS and the index, but no record names it: product_id is None.
        nexus, sums = build_drop(self.NAME, {"content/raw/x/f": b"x", "content/raw/almalinux-10-baseos/f": b"y"},
                                 {"raw/almalinux-10-baseos": {"ecosystem": "raw", "product_id": "almalinux-10-baseos",
                                                              "drop_path": "content/raw/almalinux-10-baseos/f"}})
        self.assertIsNone(self.make(nexus, sums, changed=set())(self.NAME))

    def test_a_bad_map_does_not_wait(self):
        nexus, sums = raw_drop_of(self.NAME, "brand-new")
        self.assertIsNone(self.make(nexus, "0" * 64)(self.NAME))  # SHA256SUMS is not what the intake recorded

    def test_a_nexus_fault_passes_through(self):
        nexus, sums = raw_drop_of(self.NAME, "brand-new")
        nexus.fault = True
        with self.assertRaises(NexusError):
            self.make(nexus, sums)(self.NAME)

    def test_reads_nothing_when_nothing_is_pending(self):
        wait = self.make(FakeNexus(), "x", pending=None)
        self.assertIsNone(wait(self.NAME))  # a read would raise: the fake has no files
        self.assertIsNone(self.make(FakeNexus(), "x", c=cfg(again=self.NAME))(self.NAME))
        older = "drop-20261126-4-raw"
        wait = vd.make_wait(FakeNexus(), {older: {}}, ENTRIES, self.PENDING, None, NOW, cfg())
        self.assertIsNone(wait(older))


class FakeGit:
    """Stands in for GitBranch in `_pending_inputs`."""
    made = []

    def __init__(self, workdir, url, user, token, cafile, branch):
        self.workdir, self.branch = workdir, branch
        FakeGit.made.append(self)
        self.timeout = "not called"

    def clone(self, timeout=None):
        self.timeout = timeout
        if FakeGit.fail:
            raise GitError("git clone failed")
        d = os.path.join(self.workdir, "catalog", "entries")
        os.makedirs(d)
        for name, text in (("n.yaml", "id: almalinux-10-baseos\nv: 2\n"), ("c.yaml", "id: clamav-db\nv: 1\n")):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        if FakeGit.symlink:
            os.symlink(os.path.join(d, "n.yaml"), os.path.join(d, "link.yaml"))

    fail = False
    symlink = False


class FakeCat:
    def __init__(self, text=".unset"):
        self.text = BASE + "\n" if text == ".unset" else text

    def read_text(self, rel):
        assert rel == ".dmz-import"
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


class FakeDrops:
    def __init__(self, imports):
        self.imports = imports

    def read_json_dir(self, sub):
        assert sub == "imports"
        if isinstance(self.imports, Exception):
            raise self.imports
        return self.imports


class PendingInputsTests(unittest.TestCase):
    ENV = {"CATALOG_URL": "https://vet-git01/catalog.git", "CI_JOB_TOKEN": "tok"}
    MR = {CAT: {"status": "mr-opened", "dmz_commit": "c" * 40, "branch": BRANCH}}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        FakeGit.made, FakeGit.fail, FakeGit.symlink = [], False, False
        p = mock.patch.object(vd, "GitBranch", FakeGit)
        p.start()
        self.addCleanup(p.stop)

    def inputs(self, cat=None, imports=None, ledger=None):
        return say(vd._pending_inputs, cat or FakeCat(), FakeDrops(self.MR if imports is None else imports),
                   loaded(CAT) if ledger is None else ledger, self.tmp, self.ENV, None, ENTRIES)

    def test_no_catalog_drop_reads_nothing(self):
        got, lines = self.inputs(cat=FakeCat(GitError("x")), imports=GitError("y"), ledger=loaded("drop-1-raw"))
        self.assertEqual((got, lines, FakeGit.made), ((None, None), [], []))

    def test_pending_branch_is_cloned_with_a_timeout_and_diffed(self):
        (pending, changed), lines = self.inputs()
        self.assertEqual((pending, lines), ({"drop": CAT, "branch": BRANCH}, []))
        self.assertEqual(changed, {"almalinux-10-baseos"})
        (git,) = FakeGit.made
        self.assertEqual((git.branch, git.timeout), (BRANCH, vd.PENDING_CLONE_SECONDS))
        self.assertEqual(os.path.basename(git.workdir), "catalog-pending")

    def test_a_merged_import_is_not_pending_and_is_not_cloned(self):
        (pending, changed), _ = self.inputs(cat=FakeCat("c" * 40 + "\n"))
        self.assertEqual((pending, changed, FakeGit.made), (None, None, []))

    def test_a_bad_branch_is_never_cloned(self):
        for bad in ("--upload-pack=x", "dmz/" + "B" * 12, "dmz/" + "b" * 12 + "\n", "dmz/abc", "main",
                    "dmz/../" + "b" * 12, None, 7, ["dmz/" + "b" * 12]):
            imports = {CAT: dict(self.MR[CAT], branch=bad)}
            (pending, changed), _ = self.inputs(imports=imports)
            self.assertIsNotNone(pending, repr(bad))
            self.assertIsNone(changed, repr(bad))
        self.assertEqual(FakeGit.made, [])

    def test_no_record_yet_is_pending_with_changed_unknown(self):
        (pending, changed), _ = self.inputs(imports={})
        self.assertEqual((pending, changed, FakeGit.made), ({"drop": CAT, "branch": None}, None, []))
        # changed None means "unknown", and should_wait then counts every product as changed.
        self.assertTrue(vd.should_wait("drop-20261126-6-feed", {"handled_at": ago(1)}, {"almalinux-10-baseos"},
                                       ENTRIES, pending, changed, NOW, cfg()))

    UNKNOWN = "WARN CATALOG_WAIT_INPUT cannot read the import, so newer drops wait for it up to the cap: "

    def assert_unknown_change(self, kind, **kw):
        """No crash: the import is still pending, `changed` is unknown (so newer drops wait), and one WARN."""
        (pending, changed), lines = self.inputs(**kw)
        self.assertEqual((pending["branch"], changed), (BRANCH, None))
        self.assertEqual(lines, [self.UNKNOWN + kind])

    def test_a_clone_failure_gives_changed_none(self):
        FakeGit.fail = True
        self.assert_unknown_change("GitError")

    def test_a_catalog_error_in_the_branch_gives_changed_none(self):
        with mock.patch.object(vd.catalog, "load", side_effect=vd.catalog.CatalogError("bad")):
            self.assert_unknown_change("CatalogError")

    def test_a_value_error_from_the_entry_parser_gives_changed_none(self):
        with mock.patch.object(vd.catalog, "load", side_effect=ValueError("day is out of range")):
            self.assert_unknown_change("ValueError")

    def test_a_recursion_error_from_the_entry_parser_gives_changed_none(self):
        with mock.patch.object(vd.catalog, "load", side_effect=RecursionError("too deep")):
            self.assert_unknown_change("RecursionError")

    def test_real_hostile_entry_files_give_changed_none(self):
        for name, text in (("date", "id: x\nd: 2026-13-45\n"), ("deep", "id: x\nd: " + "[" * 3000 + "\n")):
            with self.subTest(name):
                orig = FakeGit.clone

                def clone(self, timeout=None, text=text, orig=orig):
                    orig(self, timeout)
                    with open(os.path.join(self.workdir, "catalog", "entries", "bad.yaml"), "w") as f:
                        f.write(text)

                with mock.patch.object(FakeGit, "clone", clone):
                    (pending, changed), lines = self.inputs()
                self.assertEqual((pending["branch"], changed), (BRANCH, None))
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith(self.UNKNOWN), lines)
                shutil.rmtree(os.path.join(self.tmp, "catalog-pending"))

    def test_a_bad_branch_name_warns_and_waits(self):
        imports = {CAT: dict(self.MR[CAT], branch="--upload-pack=x")}
        (pending, changed), lines = self.inputs(imports=imports)
        self.assertEqual((pending["branch"], changed), ("--upload-pack=x", None))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(self.UNKNOWN), lines)

    def with_extra_entries(self, make):
        orig = FakeGit.clone

        def clone(git, timeout=None):
            orig(git, timeout)
            make(os.path.join(git.workdir, "catalog", "entries"))

        return mock.patch.object(FakeGit, "clone", clone)

    def test_an_oversize_entry_file_gives_changed_none(self):
        def make(d):
            with open(os.path.join(d, "big.yaml"), "w") as f:
                f.write("id: big\nnote: " + "x" * 200 + "\n")

        with self.with_extra_entries(make), mock.patch.object(vd.catalog, "MAX_FILE_BYTES", 100):
            self.assert_unknown_change("CatalogError")

    def test_too_many_entry_files_gives_changed_none(self):
        def make(d):
            for n in range(5):
                with open(os.path.join(d, "e%d.yaml" % n), "w") as f:
                    f.write("id: e%d\n" % n)

        with self.with_extra_entries(make), mock.patch.object(vd.catalog, "MAX_FILES", 6):
            self.assert_unknown_change("CatalogError")

    def test_entry_files_too_big_in_all_give_changed_none(self):
        # Each file is under the one-file limit; together they are over the total.
        with mock.patch.object(vd.catalog, "MAX_TOTAL_BYTES", 40):
            self.assert_unknown_change("CatalogError")

    def test_normal_entries_load_under_the_real_limits(self):
        (pending, changed), lines = self.inputs()
        self.assertEqual((changed, lines), ({"almalinux-10-baseos"}, []))

    def test_an_unreadable_branch_makes_a_bump_of_an_existing_product_wait(self):
        FakeGit.fail = True
        (pending, changed), _ = self.inputs()
        nexus, sums = raw_drop_of("drop-20261126-6-raw", "clamav-db")  # in the catalog, not in the change
        rec = {"status": "loaded", "sums_sha256": sums, "handled_at": ago(1)}
        wait = vd.make_wait(nexus, {"drop-20261126-6-raw": rec}, ENTRIES, pending, changed, NOW, cfg())
        self.assertEqual(wait("drop-20261126-6-raw"), CAT)
        late = dict(rec, handled_at=ago(168))
        past = vd.make_wait(nexus, {"drop-20261126-6-raw": late}, ENTRIES, pending, changed, NOW, cfg())
        got, lines = say(past, "drop-20261126-6-raw")
        self.assertEqual((got, lines), (None, ["WARN CATALOG_WAIT_OVER drop-20261126-6-raw"]))

    def test_a_symlinked_entry_file_gives_changed_none(self):
        FakeGit.symlink = True
        self.assert_unknown_change("CatalogError")

    def test_a_symlinked_entries_dir_gives_changed_none(self):
        orig = FakeGit.clone

        def clone(self, timeout=None):
            orig(self, timeout)
            real = os.path.join(self.workdir, "catalog", "entries")
            os.rename(real, real + "-real")
            os.symlink(real + "-real", real)

        with mock.patch.object(FakeGit, "clone", clone):
            self.assert_unknown_change("CatalogError")

    def test_no_baseline_file_is_the_first_import(self):
        (pending, _), _ = self.inputs(cat=FakeCat(None), imports={CAT: dict(self.MR[CAT], dmz_commit=BASE)})
        self.assertIsNotNone(pending)

    def test_unreadable_inputs_mean_no_wait(self):
        for cat, imports in ((FakeCat(GitError("unreadable")), None), (None, GitError("bad json"))):
            got, lines = self.inputs(cat=cat, imports=imports)
            self.assertEqual(got, (None, None))
            self.assertEqual(lines, ["WARN CATALOG_WAIT_INPUT no wait: GitError"])

    def test_a_recursion_error_reading_imports_means_no_wait(self):
        for err in (RecursionError("too deep"), ValueError("x"), OSError("x")):
            got, lines = self.inputs(imports=err)
            self.assertEqual(got, (None, None))
            self.assertEqual(lines, ["WARN CATALOG_WAIT_INPUT no wait: " + type(err).__name__])

    def test_a_non_git_error_reading_the_baseline_means_no_wait(self):
        got, lines = self.inputs(cat=FakeCat(RecursionError("x")))
        self.assertEqual((got, lines), ((None, None), ["WARN CATALOG_WAIT_INPUT no wait: RecursionError"]))

    def test_a_garbled_baseline_means_no_wait(self):
        for text in ("", "not a commit\n", "A" * 40, BASE + " extra"):
            got, lines = self.inputs(cat=FakeCat(text))
            self.assertEqual(got, (None, None), repr(text))
            self.assertTrue(lines[0].startswith("WARN CATALOG_WAIT_INPUT"), repr(text))


if __name__ == "__main__":
    unittest.main()
