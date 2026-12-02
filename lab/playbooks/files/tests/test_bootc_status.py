"""Tests for bootc_status.py (P1-F8-S3). Run in the job images on the PXE VM: run-tests.sh helpers.

The today fixture is a real `bootc status --json` capture (bootc 1.17.1). The staged and upgraded
fixtures copy its shape, with fixture digests and checksums.
"""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import bootc_status as bs  # noqa: E402

TODAY_IMAGE = "10.77.0.10:5000/bootc/server:stable"
TODAY_DIGEST = "sha256:8c6c8802f40a7b325fa1fbc1ae2074b1c52b9cf0bbbdebb33b02907202dcfde6"
ROLLBACK_DIGEST = "sha256:42c51a5c0b0d0899b04da281e1a3d7fd51272b2ca4bd8397375afe9dc58c7134"
NEW_DIGEST = "sha256:" + "5e" * 32


def fixture_text(name):
    with open(os.path.join(HERE, "fixtures", "bootc-status-%s.json" % name), encoding="utf-8") as f:
        return f.read()


def fixture(name):
    return json.loads(fixture_text(name))


def run(argv, stdin_text):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("sys.stdin", io.StringIO(stdin_text)), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = bs.main(argv)
    return code, out.getvalue(), err.getvalue()


class SummaryTests(unittest.TestCase):
    def test_summary_today(self):
        got = bs.summary(fixture("today"))
        self.assertEqual(got["spec_image"], TODAY_IMAGE)
        self.assertEqual(got["booted_image"], TODAY_IMAGE)
        self.assertTrue(got["booted_digest"].startswith("sha256:8c6c8802"))
        self.assertEqual(got["rollback_digest"], ROLLBACK_DIGEST)
        self.assertIsNone(got["staged_image"])
        self.assertIsNone(got["staged_digest"])
        self.assertIsNone(got["staged_checksum"])

    def test_null_slots_are_none(self):
        status = {"spec": {"image": {"image": TODAY_IMAGE}},
                  "status": {"booted": None, "rollback": None, "staged": None}}
        got = bs.summary(status)
        for key in ("booted_image", "booted_digest", "rollback_image", "rollback_digest",
                    "staged_image", "staged_digest", "staged_checksum"):
            with self.subTest(key=key):
                self.assertIsNone(got[key])
        self.assertEqual(got["spec_image"], TODAY_IMAGE)

    def test_absent_slots_are_none(self):
        got = bs.summary({})
        self.assertEqual(set(got.values()), {None})

    def test_summary_reads_staged_checksum(self):
        status = fixture("staged")
        got = bs.summary(status)
        self.assertEqual(got["staged_checksum"], status["status"]["staged"]["ostree"]["checksum"])
        self.assertEqual(got["staged_digest"], NEW_DIGEST)
        self.assertEqual(got["booted_digest"], TODAY_DIGEST)
        self.assertNotIn("staged_dir", got)

    def test_summary_upgraded(self):
        got = bs.summary(fixture("upgraded"))
        self.assertEqual(got["booted_digest"], NEW_DIGEST)
        self.assertEqual(got["rollback_digest"], TODAY_DIGEST)
        self.assertIsNone(got["staged_digest"])

    def test_a_slot_that_is_not_a_mapping_is_a_value_error(self):
        with self.assertRaises(ValueError):
            bs.summary({"status": {"booted": "oops"}})
        with self.assertRaises(ValueError):
            bs.summary([])


class ExpectTests(unittest.TestCase):
    def test_expect_names_each_mismatch(self):
        wrong = "sha256:" + "00" * 32
        lines = bs.expect(fixture("today"), spec="registry.example/other:stable", booted=wrong)
        self.assertEqual(len(lines), 2)
        self.assertIn("spec", lines[0])
        self.assertIn("booted", lines[1])

    def test_expect_none_is_not_checked(self):
        self.assertEqual(bs.expect(fixture("today")), [])

    def test_expect_match_is_empty(self):
        self.assertEqual(bs.expect(fixture("today"), spec=TODAY_IMAGE, booted=TODAY_DIGEST,
                                   rollback=ROLLBACK_DIGEST, staged="none"), [])

    def test_expect_none_means_empty(self):
        self.assertEqual(bs.expect(fixture("today"), staged="none"), [])
        lines = bs.expect(fixture("staged"), staged="none")
        self.assertEqual(len(lines), 1)
        self.assertIn("staged", lines[0])

    def test_expect_rollback_none_fails_when_filled(self):
        self.assertEqual(len(bs.expect(fixture("today"), rollback="none")), 1)

    def test_expect_digest_on_an_empty_slot_is_a_mismatch(self):
        self.assertEqual(len(bs.expect(fixture("today"), staged=NEW_DIGEST)), 1)
        self.assertEqual(bs.expect(fixture("staged"), staged=NEW_DIGEST), [])

    def test_expect_is_an_exact_match_not_a_prefix(self):
        self.assertEqual(len(bs.expect(fixture("today"), booted=TODAY_DIGEST[:20])), 1)
        self.assertEqual(len(bs.expect(fixture("today"), spec="10.77.0.10:5000")), 1)


class CliTests(unittest.TestCase):
    def test_cli_summary_prints_json_on_one_line(self):
        code, out, err = run(["summary"], fixture_text("staged"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\n"), 1)
        self.assertEqual(json.loads(out), bs.summary(fixture("staged")))

    def test_cli_exit_codes(self):
        code, out, err = run(["check", "--booted", TODAY_DIGEST, "--staged", "none"], fixture_text("today"))
        self.assertEqual((code, out, err), (0, "", ""))
        code, out, err = run(["check", "--booted", NEW_DIGEST], fixture_text("today"))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("booted", out)
        code, out, err = run(["staged-checksum"], fixture_text("today"))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.count("\n"), 1)
        code, out, err = run(["staged-checksum"], fixture_text("staged"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, fixture("staged")["status"]["staged"]["ostree"]["checksum"] + "\n")

    def test_cli_check_prints_every_mismatch(self):
        code, out, err = run(["check", "--spec", "x", "--booted", NEW_DIGEST, "--rollback", "none"],
                             fixture_text("today"))
        self.assertEqual(code, 1)
        self.assertEqual(out.count("\n"), 3)

    def test_cli_usage_error_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                bs.main(["nope"])
        self.assertEqual(cm.exception.code, 2)

    def test_malformed_json_fails_cleanly(self):
        for text in ("{not json", "", "[]", "\"just a string\"", "null",
                     '{"status": {"staged": "oops"}}'):
            for argv in (["summary"], ["staged-checksum"], ["check", "--staged", "none"]):
                with self.subTest(text=text, cmd=argv[0]):
                    code, out, err = run(argv, text)
                    self.assertEqual((code, out), (1, ""))
                    self.assertEqual(err.count("\n"), 1)
                    self.assertNotIn("Traceback", err)


class FixtureTests(unittest.TestCase):
    def test_fixtures_hold_no_credentials(self):
        for name in ("today", "staged", "upgraded"):
            text = fixture_text(name).lower()
            for word in ("password", "token", "auth", "secret"):
                with self.subTest(name=name, word=word):
                    self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
