"""Tests for check_old_records.py. Run in the job images on the PXE VM: run-tests.sh helpers.

A fake client stands in for Nexus, and the real acquisition-record schema checks the records.
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "seed", "vetting", "bin"))

import check_old_records as c  # noqa: E402
import nexus  # noqa: E402

SCHEMA = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json"))
SHA384 = hashlib.sha384(b"x").hexdigest()
SHA512 = hashlib.sha512(b"x").hexdigest()


def raw_record(**more):
    """A raw record in the shape acquire_raw.py writes (the schema's required fields and the raw ones)."""
    rec = {"schema_version": 1, "product_id": "s2-test", "ecosystem": "raw",
           "source_url": "https://example.invalid/s2-test/hello.txt", "acquired_at": "2026-11-23T00:00:00Z",
           "digest": "sha256:" + "a" * 64, "size_bytes": 12,
           "verification": {"method": "https", "result": "https-only"},
           "tool": {"name": "acquire_raw.py", "version": "1"}, "catalog_commit": "0" * 40,
           "drop_path": "content/raw/s2-test/hello.txt"}
    rec.update(more)
    return rec


class FakeClient:
    def __init__(self, files):
        self.files = files   # path -> bytes

    def record_paths(self, repo):
        return sorted(p for p in self.files if c.RECORD_PATH.match(p))

    def get(self, repo, path):
        return self.files[path]


def as_bytes(doc):
    return json.dumps(doc).encode("utf-8")


class Check(unittest.TestCase):
    def setUp(self):
        self.validator = c.load_validator(SCHEMA)

    def run_check(self, files):
        return c.check_records(FakeClient(files), self.validator)

    def test_old_record_with_no_digests_passes(self):
        count, failures = self.run_check({"drops/d1/records/raw/a.json": as_bytes(raw_record())})
        self.assertEqual((count, failures), (1, []))

    def test_record_with_good_digests_passes(self):
        files = {"drops/d1/records/raw/a.json": as_bytes(raw_record(digests={"sha384": SHA384})),
                 "drops/d2/records/raw/b.json": as_bytes(raw_record(digests={"sha384": SHA384, "sha512": SHA512}))}
        self.assertEqual(self.run_check(files), (2, []))

    def test_bad_digests_fail_and_name_the_file_and_field(self):
        files = {"drops/d1/records/raw/ok.json": as_bytes(raw_record()),
                 "drops/d1/records/raw/bad.json": as_bytes(raw_record(digests={"sha384": SHA384[:-1]}))}
        count, failures = self.run_check(files)
        self.assertEqual(count, 2)
        self.assertTrue(failures)
        self.assertTrue(all(f.startswith("drops/d1/records/raw/bad.json: digests") for f in failures), failures)

    def test_record_missing_a_required_field_fails(self):
        rec = raw_record()
        del rec["source_url"]
        count, failures = self.run_check({"drops/d1/records/raw/a.json": as_bytes(rec)})
        self.assertEqual(count, 1)
        self.assertEqual(len(failures), 1)
        self.assertIn("source_url", failures[0])

    def test_not_json_and_not_an_object_fail(self):
        files = {"drops/d1/records/raw/a.json": b"{not json", "drops/d1/records/raw/b.json": b"[1]",
                 "drops/d1/records/raw/c.json": b"\xff\xfe"}
        count, failures = self.run_check(files)
        self.assertEqual(count, 3)
        self.assertEqual(sorted({f.split(":")[0] for f in failures}), sorted(files))
        self.assertEqual(len([f for f in failures if "not JSON" in f]), 2)

    def test_only_record_files_are_checked(self):
        files = {"drops/d1/records/raw/a.json": as_bytes(raw_record()),
                 "drops/d1/SHA256SUMS": b"nothing", "drops/d1/index.json": b"{}",
                 "sha256/abc/hello.txt": b"hi", "drops/d1/content/raw/records/x.txt": b"hi"}
        self.assertEqual(self.run_check(files), (1, []))


class Pager(unittest.TestCase):
    """The real client's listing, with Nexus's answers faked."""

    def run_pages(self, pages):
        seen = []

        def call(self_, method, target, ok, sink=None, limit=None):
            seen.append(target)
            return 200, json.dumps(pages[len(seen) - 1]).encode("utf-8")

        env = {"NEXUS_URL": "https://127.0.0.1", "VETTING_JOB_USER": "vetting", "VETTING_JOB_PASSWORD": "pw"}
        with mock.patch.object(nexus.Nexus, "_call", call):
            return c.make_client(env).record_paths("quarantine-raw"), seen

    def test_follows_the_token_and_keeps_only_records(self):
        pages = [{"items": [{"path": "/drops/d1/records/raw/a.json"}, {"path": "/drops/d1/SHA256SUMS"}],
                  "continuationToken": "tok 1"},
                 {"items": [{"path": "/drops/d2/records/rpm/b.json"}, {"path": "/sha256/x/y"}],
                  "continuationToken": None}]
        paths, seen = self.run_pages(pages)
        self.assertEqual(paths, ["drops/d1/records/raw/a.json", "drops/d2/records/rpm/b.json"])
        self.assertEqual(len(seen), 2)
        self.assertIn("repository=quarantine-raw", seen[0])
        self.assertNotIn("continuationToken", seen[0])
        self.assertTrue(seen[1].endswith("&continuationToken=tok%201"), seen[1])

    def test_an_unreadable_page_is_a_nexus_error(self):
        with self.assertRaises(nexus.NexusError):
            self.run_pages([{"nothing": []}])


class Main(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, argv, client=None, env=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = c.main(argv, env=env if env is not None else {}, client=client)
        return rc, out.getvalue(), err.getvalue()

    def test_every_record_passes_exits_0_and_prints_the_count(self):
        client = FakeClient({"drops/d1/records/raw/a.json": as_bytes(raw_record())})
        rc, out, _ = self.run_main(["--schema", SCHEMA], client)
        self.assertEqual(rc, 0)
        self.assertIn("records checked: 1\n", out)
        self.assertIn("failures: 0\n", out)

    def test_a_failure_exits_1_and_is_printed(self):
        client = FakeClient({"drops/d1/records/raw/a.json": as_bytes(raw_record(digests={"md5": "x"}))})
        rc, out, _ = self.run_main(["--schema", SCHEMA], client)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL drops/d1/records/raw/a.json", out)
        self.assertIn("records checked: 1\n", out)

    def test_no_records_is_a_failure(self):
        rc, out, err = self.run_main(["--schema", SCHEMA], FakeClient({}))
        self.assertEqual(rc, 1)
        self.assertIn("nothing was checked", err)

    def test_missing_variables_exit_2(self):
        rc, _, err = self.run_main(["--schema", SCHEMA], env={"NEXUS_URL": "https://x"})
        self.assertEqual(rc, 2)
        self.assertIn("VETTING_JOB_USER", err)
        self.assertNotIn("https://x", err)

    def test_a_missing_or_bad_schema_exits_1(self):
        client = FakeClient({"drops/d1/records/raw/a.json": as_bytes(raw_record())})
        rc, _, err = self.run_main(["--schema", os.path.join(self.tmp.name, "none.json")], client)
        self.assertEqual(rc, 1)
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w") as f:
            f.write('{"type": 12}')
        rc, _, err = self.run_main(["--schema", bad], client)
        self.assertEqual(rc, 1)
        self.assertIn("not valid", err)

    def test_a_nexus_fault_exits_1_without_the_password(self):
        class Down(FakeClient):
            def record_paths(self, repo):
                raise nexus.NexusError("GET /x: Nexus answered 503", 503)

        rc, _, err = self.run_main(["--schema", SCHEMA], Down({}))
        self.assertEqual(rc, 1)
        self.assertIn("NexusError", err)

    def test_the_schema_argument_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            c.main([], env={})
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
