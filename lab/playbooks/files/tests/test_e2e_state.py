"""Tests for e2e_state.py (P1-F2-S7). Run in the job images on the PXE VM: run-tests.sh helpers."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import e2e_state as st  # noqa: E402


def at(text):
    """A UTC time from 'YYYY-MM-DD HH:MM'."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


class WindowTests(unittest.TestCase):
    def test_window_before_quiet_is_ok(self):
        ok, text = st.window(at("2026-11-28 23:00"), 160)   # ends 01:40 the next day
        self.assertTrue(ok, text)

    def test_window_into_quiet_is_refused(self):
        ok, text = st.window(at("2026-11-28 01:00"), 60)
        self.assertFalse(ok)
        self.assertIn("02:20", text)

    def test_window_crossing_midnight_is_refused(self):
        ok, text = st.window(at("2026-11-28 23:30"), 180)   # ends 02:30 the next day
        self.assertFalse(ok)
        self.assertIn("2026-11-29T02:20Z", text)

    def test_window_starting_at_quiet_end_is_ok(self):
        ok, text = st.window(at("2026-11-29 02:20"), 30)
        self.assertTrue(ok, text)

    def test_window_starting_inside_quiet_is_refused(self):
        ok, text = st.window(at("2026-11-29 02:00"), 5)
        self.assertFalse(ok)
        self.assertIn("2026-11-29T02:20Z", text)

    def test_window_one_minute_before_quiet_is_ok(self):
        self.assertTrue(st.window(at("2026-11-29 01:39"), 1)[0])
        self.assertFalse(st.window(at("2026-11-29 01:39"), 2)[0])

    def test_cross_rule_refuses_crossing_0200(self):
        self.assertTrue(st.window(at("2026-11-28 01:00"), 20, cross_rule=True)[0])
        ok, text = st.window(at("2026-11-28 01:30"), 40, cross_rule=True)   # also in the quiet span
        self.assertFalse(ok)
        self.assertIn("02:20", text)
        self.assertTrue(st.window(at("2026-11-28 02:25"), 60, cross_rule=True)[0])

    def test_cross_rule_without_a_quiet_span_still_refuses_crossing_0200(self):
        quiet = st.QUIET
        st.QUIET = []
        self.addCleanup(setattr, st, "QUIET", quiet)
        ok, text = st.window(at("2026-11-28 01:50"), 30, cross_rule=True)
        self.assertFalse(ok)
        self.assertIn("2026-11-28T02:00Z", text)   # the first start that does not cross 02:00
        self.assertTrue(st.window(at("2026-11-28 01:50"), 10, cross_rule=True)[0])   # ends at 02:00, no crossing
        self.assertTrue(st.window(at("2026-11-28 01:50"), 30)[0])

    def test_a_window_longer_than_the_gap_fits_no_day(self):
        ok, text = st.window(at("2026-11-28 10:00"), 24 * 60)
        self.assertFalse(ok)
        self.assertIn("No start", text)

    def test_window_that_ends_in_the_next_nights_quiet_span_is_refused(self):
        self.assertFalse(st.window(at("2026-11-28 03:00"), 23 * 60)[0])   # ends 02:00 the next day

    def test_window_needs_an_aware_time_and_a_positive_length(self):
        with self.assertRaises(ValueError):
            st.window(datetime(2026, 11, 28, 3, 0), 10)
        with self.assertRaises(ValueError):
            st.window(at("2026-11-28 03:00"), 0)

    def test_other_time_zones_are_converted_to_utc(self):
        now = datetime(2026, 11, 27, 20, 30, tzinfo=timezone(timedelta(hours=-5)))   # 01:30 UTC
        self.assertFalse(st.window(now, 20)[0])


class BlobTests(unittest.TestCase):
    def test_blob_id_matches_git(self):
        self.assertEqual(st.blob_id(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")

    def test_blob_id_of_nothing_is_gits_empty_blob(self):
        self.assertEqual(st.blob_id(b""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")


def write(root, rel, data):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def tree(files):
    """The tree API's list for {path: bytes}, with a folder entry too."""
    out = [{"type": "tree", "path": "catalog", "id": "f" * 40}]
    out += [{"type": "blob", "path": p, "id": st.blob_id(d), "name": p.rsplit("/", 1)[-1]} for p, d in files.items()]
    return out


class DriftTests(unittest.TestCase):
    BASE = {"catalog/entries/a.yaml": b"id: a\n", "catalog/entries/b.yaml": b"id: b\n", "catalog/sizing/measured.json": b"{}\n"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def local(self, files):
        for p, d in files.items():
            write(self.root, p, d)

    def test_drift_ok_when_only_change_files_differ(self):
        self.local(dict(self.BASE, **{"catalog/entries/a.yaml": b"id: a\nversion: 2\n"}))
        r = st.drift(self.root, tree(self.BASE), ["catalog/entries/a.yaml"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["differ"], ["catalog/entries/a.yaml"])
        self.assertEqual(r["unexpected"], [])

    def test_drift_reports_only_local_only_remote_and_differ(self):
        local = dict(self.BASE, **{"catalog/entries/b.yaml": b"id: b\nchanged: 1\n", "catalog/entries/new.yaml": b"id: new\n"})
        del local["catalog/sizing/measured.json"]
        self.local(local)
        r = st.drift(self.root, tree(self.BASE), [])
        self.assertFalse(r["ok"])
        self.assertEqual(r["only_local"], ["catalog/entries/new.yaml"])
        self.assertEqual(r["only_remote"], ["catalog/sizing/measured.json"])
        self.assertEqual(r["differ"], ["catalog/entries/b.yaml"])
        self.assertEqual(r["unchanged_change_files"], [])
        self.assertEqual(r["unexpected"], ["catalog/entries/b.yaml", "catalog/entries/new.yaml", "catalog/sizing/measured.json"])

    def test_drift_change_file_unchanged_is_not_ok(self):
        self.local(self.BASE)
        r = st.drift(self.root, tree(self.BASE), ["catalog/entries/a.yaml"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["unchanged_change_files"], ["catalog/entries/a.yaml"])

    def test_drift_new_change_file_is_ok(self):
        self.local(dict(self.BASE, **{"catalog/entries/new.yaml": b"id: new\n"}))
        r = st.drift(self.root, tree(self.BASE), ["catalog/entries/new.yaml"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["only_local"], ["catalog/entries/new.yaml"])

    def test_drift_change_file_missing_locally_is_not_ok(self):
        self.local({k: v for k, v in self.BASE.items() if k != "catalog/entries/a.yaml"})
        r = st.drift(self.root, tree(self.BASE), ["catalog/entries/a.yaml"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["missing_change_files"], ["catalog/entries/a.yaml"])

    def test_drift_extra_difference_beside_a_change_file_is_not_ok(self):
        self.local(dict(self.BASE, **{"catalog/entries/a.yaml": b"changed\n", "catalog/entries/b.yaml": b"drifted\n"}))
        r = st.drift(self.root, tree(self.BASE), ["catalog/entries/a.yaml"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["unexpected"], ["catalog/entries/b.yaml"])

    def test_drift_ignores_folders_pycache_and_files_outside_catalog(self):
        self.local(dict(self.BASE, **{"catalog/tools/__pycache__/x.cpython-312.pyc": b"\0", "lab/other.txt": b"x"}))
        remote = tree(self.BASE) + [{"type": "blob", "path": "README.md", "id": "a" * 40}]
        self.assertTrue(st.drift(self.root, remote, [])["ok"])

    def test_drift_refuses_a_change_file_outside_catalog(self):
        self.local(self.BASE)
        for bad in ("lab/playbooks/e2e_acquire.yml", "catalog/../lab/x", "/catalog/entries/a.yaml", "catalog"):
            with self.assertRaises(ValueError, msg=bad):
                st.drift(self.root, tree(self.BASE), [bad])

    def test_drift_skips_ignored_paths_and_lists_them(self):
        base = dict(self.BASE, **{"catalog/CHANGING.md": b"old\n", "catalog/tools/README.md": b"old\n"})
        self.local(dict(base, **{"catalog/CHANGING.md": b"new\n", "catalog/tools/README.md": b"new\n",
                                 "catalog/ADDING.md": b"only here\n"}))
        remote = tree(base)
        self.assertFalse(st.drift(self.root, remote, [])["ok"])
        r = st.drift(self.root, remote, [], ignore=["catalog/*.md"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["ignored"], ["catalog/ADDING.md", "catalog/CHANGING.md", "catalog/tools/README.md"])
        self.assertEqual(r["differ"], [])
        self.assertEqual(r["only_local"], [])

    def test_drift_ignore_does_not_hide_other_files(self):
        self.local(dict(self.BASE, **{"catalog/entries/a.yaml": b"drifted\n", "catalog/NOTES.md": b"x\n"}))
        r = st.drift(self.root, tree(self.BASE), [], ignore=["catalog/*.md"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["unexpected"], ["catalog/entries/a.yaml"])
        self.assertEqual(r["ignored"], ["catalog/NOTES.md"])

    def test_drift_a_change_file_is_still_compared_when_it_matches_an_ignore(self):
        files = dict(self.BASE, **{"catalog/SIZING.md": b"same\n"})
        self.local(files)
        r = st.drift(self.root, tree(files), ["catalog/SIZING.md"], ignore=["catalog/*.md"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["unchanged_change_files"], ["catalog/SIZING.md"])
        self.local({"catalog/SIZING.md": b"changed\n"})
        r = st.drift(self.root, tree(files), ["catalog/SIZING.md"], ignore=["catalog/*.md"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["differ"], ["catalog/SIZING.md"])
        self.assertEqual(r["ignored"], [])


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = st.main(argv)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def test_window_cli_exit_codes(self):
        rc, out, _ = self.run_cli(["window", "--now", "2026-11-28T10:00:00Z", "--minutes", "60"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])
        rc, out, _ = self.run_cli(["window", "--now", "2026-11-28T01:00:00Z", "--minutes", "60"])
        self.assertEqual(rc, 1)
        self.assertIn("02:20", json.loads(out)["text"])
        rc, _, _ = self.run_cli(["window", "--now", "yesterday", "--minutes", "60"])
        self.assertEqual(rc, 2)
        rc, _, _ = self.run_cli(["window", "--now", "2026-11-28T10:00:00Z", "--minutes", "zero"])
        self.assertEqual(rc, 2)

    def test_window_cli_cross_rule(self):
        rc, _, _ = self.run_cli(["window", "--now", "2026-11-28T01:00:00Z", "--minutes", "20", "--cross-rule"])
        self.assertEqual(rc, 0)

    def test_drift_cli(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, "catalog/entries/a.yaml", b"id: a\nnew\n")
            remote = os.path.join(d, "tree.json")
            with open(remote, "w") as f:
                json.dump(tree({"catalog/entries/a.yaml": b"id: a\n"}), f)
            rc, out, _ = self.run_cli(["drift", "--local", d, "--remote", remote, "--change", "catalog/entries/a.yaml"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out)["ok"])
            rc, out, _ = self.run_cli(["drift", "--local", d, "--remote", remote, "--change", "catalog/entries/zzz.yaml"])
            self.assertEqual(rc, 1)
            write(d, "catalog/CHANGING.md", b"docs\n")
            rc, _, _ = self.run_cli(["drift", "--local", d, "--remote", remote, "--change", "catalog/entries/a.yaml"])
            self.assertEqual(rc, 1)   # a doc the DMZ doesn't have
            rc, out, _ = self.run_cli(["drift", "--local", d, "--remote", remote, "--change", "catalog/entries/a.yaml",
                                       "--ignore", "catalog/*.md"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)["ignored"], ["catalog/CHANGING.md"])
            rc, _, _ = self.run_cli(["drift", "--local", d, "--remote", os.path.join(d, "none.json"), "--change", "catalog/x"])
            self.assertEqual(rc, 2)
            rc, _, _ = self.run_cli(["drift", "--local", d, "--remote", remote, "--change", "lab/x"])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
