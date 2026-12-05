"""Checks the seeded vuln-exceptions.json (story P1-F4-S7).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

This runs in the vetting project's merge request pipeline, so a bad edit to the file fails there
before anyone merges it. It checks the file's shape: five fields, real dates and no repeated
(id, package) pair. It also loads each line the way the job does, on that line's own expiry day.
Apart from one MR-only test (test_every_line_is_in_date_on_the_real_day), it never checks expiry
against today: the scheduled job runs these tests first, so a check that depends on today would stop
all vetting the day a line expired. The job checks expiry instead, and an expired line makes every
analysed item need approval (policy.load_policy).

The tests never require the file to be empty. An exception MR changes the live file, and its
pipeline must pass before a Maintainer can merge it (found live in P1-F4-S7, MR !17).
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin", "wd2l"))
import policy  # noqa: E402
import vuln_gate  # noqa: E402

FILE = os.path.join(os.path.dirname(HERE), "vuln-exceptions.json")


def shape_problems(doc):
    """What is wrong with a parsed exceptions file, as a list of short texts. An empty list is a good file."""
    if not isinstance(doc, dict):
        return ["the file is not a JSON object"]
    lines = doc.get("exceptions")
    if not isinstance(lines, list):
        return ["exceptions is not a list"]
    out, seen = [], set()
    for n, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            out.append("line %d is not an object" % n)
            continue
        if sorted(line) != sorted(vuln_gate.FIELDS):
            out.append("line %d does not have exactly the fields %s" % (n, ", ".join(vuln_gate.FIELDS)))
            continue
        if not all(isinstance(line[k], str) and line[k].strip() for k in vuln_gate.FIELDS):
            out.append("line %d has an empty field or one that is not text" % n)
            continue
        try:
            datetime.strptime(line["expires"], "%Y-%m-%d")
        except ValueError:
            out.append("line %d: expires is not a real date like 2026-12-20" % n)
        key = (line["id"], line["package"])
        if key in seen:
            out.append("line %d repeats %s in %s" % (n, key[0], key[1]))
        seen.add(key)
    return out


def load_problems(line):
    """The problems the job's loader finds in one line, loaded alone on its own expiry day, and
    whether it came back usable. A day the line can't be expired or too far off isolates every
    other check."""
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps({"exceptions": [line]}).encode("utf-8"))
        loaded = policy.load_policy(path, line["expires"], "a" * 40)
    finally:
        os.remove(path)
    return loaded.problems, loaded.exceptions == [line]


def utc_today():
    return datetime.now(timezone.utc).date()


def load_live_file(path, today):
    """What the job's loader makes of the file at `path` on `today`: a Policy."""
    return policy.load_policy(path, today.isoformat(), "a" * 40)


def good_line(**over):
    line = {"id": "CVE-2026-1234", "package": "git-lfs", "reason": "Not reachable", "expires": "2026-12-20",
            "approved_by": "taylor"}
    line.update(over)
    return line


class ExceptionsFileTests(unittest.TestCase):
    def test_exceptions_file_well_formed(self):
        with open(FILE, "rb") as f:
            doc = json.loads(f.read().decode("utf-8"))
        self.assertEqual(shape_problems(doc), [])

    def test_the_file_says_how_to_use_it(self):
        with open(FILE, encoding="utf-8") as f:
            doc = json.load(f)
        self.assertIsInstance(doc["exceptions"], list)
        self.assertIn("security owner", doc["_how"])

    def test_the_job_loads_the_file(self):
        loaded = policy.load_policy(FILE, "2026-11-28", "a" * 40)
        self.assertRegex(loaded.sha256, r"^[0-9a-f]{64}$")
        self.assertFalse([p for p in loaded.problems if "could not be read" in p or "JSON" in p],
                         loaded.problems)

    def test_a_line_with_the_longest_life_leaves_the_live_checks_green(self):
        """A copy of the live file plus a line that expires 89 days after the real UTC today.

        The live-file checks above must pass on it. Without this guard, a test that tied the file to a fixed
        date would pass today and then block every exception MR (found live in P1-F4-S7, C1 of the final
        review). The scheduled job runs the unit tests first, so no test may tie the live file to a date.
        """
        today = utc_today()
        with open(FILE, encoding="utf-8") as f:
            doc = json.load(f)
        doc["exceptions"] = list(doc["exceptions"]) + [
            good_line(id="CVE-2099-0001", package="guard-test-pkg",
                      expires=(today + timedelta(days=89)).isoformat())]
        fd, path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(json.dumps(doc).encode("utf-8"))
            self.assertEqual(shape_problems(doc), [])
            loaded = load_live_file(path, today)
            self.assertRegex(loaded.sha256, r"^[0-9a-f]{64}$")
            self.assertFalse([p for p in loaded.problems if "could not be read" in p or "JSON" in p],
                             loaded.problems)
            self.assertIn("guard-test-pkg", [e["package"] for e in loaded.exceptions])
        finally:
            os.remove(path)

    def test_each_line_loads_with_no_problem_on_its_expiry_day(self):
        with open(FILE, encoding="utf-8") as f:
            lines = json.load(f)["exceptions"]
        for line in lines:
            with self.subTest(id=line.get("id"), package=line.get("package")):
                self.assertEqual(load_problems(line), ([], True))

    @unittest.skipUnless(os.environ.get("CI_PIPELINE_SOURCE") == "merge_request_event",
                         "dates are checked in merge request pipelines only")
    def test_every_line_is_in_date_on_the_real_day(self):
        """Each live line is not expired and expires no more than 90 days from the real UTC today.

        It runs in merge request pipelines only (GitLab sets CI_PIPELINE_SOURCE on every job). The scheduled
        job runs these tests first and never sets that value, so an expiring line can't stop vetting. The
        job itself warns about a bad date and sends the item to approval, which fails closed. This test
        catches a line like `2099-01-01` at review, before it merges.
        """
        today = utc_today()
        with open(FILE, encoding="utf-8") as f:
            lines = json.load(f)["exceptions"]
        for line in lines:
            with self.subTest(id=line.get("id"), package=line.get("package")):
                expires = datetime.strptime(line["expires"], "%Y-%m-%d").date()
                self.assertGreaterEqual(expires, today, "expired: renew or remove it")
                self.assertLessEqual(expires, today + timedelta(days=vuln_gate.MAX_DAYS),
                                     "more than %d days from today" % vuln_gate.MAX_DAYS)


class ShapeCheckTests(unittest.TestCase):
    """The check itself must catch what it is there for."""

    def test_a_good_line_passes(self):
        self.assertEqual(shape_problems({"exceptions": [good_line()]}), [])

    def test_a_missing_or_extra_field_is_caught(self):
        no_reason = {k: v for k, v in good_line().items() if k != "reason"}
        self.assertTrue(shape_problems({"exceptions": [no_reason]}))
        self.assertTrue(shape_problems({"exceptions": [good_line(note="x")]}))

    def test_an_empty_or_non_text_field_is_caught(self):
        self.assertTrue(shape_problems({"exceptions": [good_line(approved_by="")]}))
        self.assertTrue(shape_problems({"exceptions": [good_line(id=12)]}))

    def test_a_date_that_is_not_real_is_caught(self):
        for bad in ("2026-02-30", "2026-13-01", "20-12-2026", "soon", "2026-12-20T00:00:00Z"):
            with self.subTest(bad=bad):
                self.assertTrue(shape_problems({"exceptions": [good_line(expires=bad)]}))

    def test_a_repeated_pair_is_caught_but_the_same_id_in_another_package_is_not(self):
        self.assertTrue(shape_problems({"exceptions": [good_line(), good_line(reason="again")]}))
        self.assertEqual(shape_problems({"exceptions": [good_line(), good_line(package="curl")]}), [])

    def test_the_loader_check_passes_a_good_line(self):
        self.assertEqual(load_problems(good_line()), ([], True))
        self.assertEqual(load_problems(good_line(expires="2020-01-01")), ([], True))

    def test_the_loader_check_catches_what_the_job_would_drop(self):
        problems, usable = load_problems(good_line(approved_by=None))
        self.assertTrue(problems)
        self.assertFalse(usable)

    def test_an_expired_date_is_not_checked_here(self):
        self.assertEqual(shape_problems({"exceptions": [good_line(expires="2020-01-01")]}), [])

    def test_a_wrong_top_level_shape_is_caught(self):
        self.assertTrue(shape_problems([]))
        self.assertTrue(shape_problems({"exceptions": {}}))
        self.assertTrue(shape_problems({}))
        self.assertTrue(shape_problems({"exceptions": ["x"]}))


if __name__ == "__main__":
    unittest.main()
