"""Tests for the issue bot in bin/issues.py and its place in the run (story P1-F4-S7).

Nothing here calls GitLab: the bot's `urlopen` is a fake that records each request.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import issues  # noqa: E402
import vet_drops as vd  # noqa: E402

API = "https://vet-git01/api/v4"
TOKEN = "glpat-SECRET-TOKEN-VALUE"
TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 3, 0, 0, tzinfo=timezone.utc)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
DROP = "drop-20261127-5050629-raw"
PATH = "content/raw/eicar/eicar.com"


def sha16(path):
    return hashlib.sha256(path.encode()).hexdigest()[:16]


def item(path=PATH, verdict="rejected", code="MALWARE_FOUND", detail="Eicar-Signature found"):
    return {"path": path, "kind": "file", "verdict": verdict, "code": code,
            "checks": [{"name": "malware-scan", "result": "failed" if verdict == "rejected" else "passed",
                        "code": code if verdict == "rejected" else None, "detail": detail}]}


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status = status
        self._body = json.dumps(body).encode()
        self.headers = headers or {}

    def read(self):
        return self._body

    def close(self):
        pass


class FakeUrlopen:
    """Answers from a queue (or a function) and records (method, url, headers, body) for each request."""

    def __init__(self, answers=None):
        self.answers = list(answers or [])
        self.calls = []

    def __call__(self, req, timeout=None, **kw):
        body = json.loads(req.data.decode()) if req.data else None
        self.calls.append((req.get_method(), req.full_url, dict(req.header_items()), body))
        if not self.answers:
            return FakeResponse(200, [])
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    @property
    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


def http_error(code):
    return urllib.error.HTTPError(API + "/x", code, "reason with %s" % TOKEN, {}, None)


def bot(urlopen):
    return issues.IssueBot(API, "42", TOKEN, urlopen=urlopen)


class KeyAndTextTests(unittest.TestCase):
    def test_key_is_stable(self):
        key = issues.issue_key(DROP, PATH)
        self.assertEqual(key, "vet-key:%s:%s" % (DROP, sha16(PATH)))
        self.assertEqual(key, issues.issue_key(DROP, PATH))
        self.assertNotEqual(key, issues.issue_key(DROP, PATH + "2"))
        self.assertNotEqual(key, issues.issue_key("drop-20261127-5050630-raw", PATH))

    def test_title_has_no_dmz_text(self):
        nasty = "evil `/close` @root\nforged.txt"
        title = issues.issue_title(DROP, "MALWARE_FOUND", nasty)
        self.assertEqual(title, "Rejected: MALWARE_FOUND in %s (item %s)" % (DROP, sha16(nasty)[:8]))
        self.assertNotIn("evil", title)
        # A code that is not the checks' shape never reaches the title.
        self.assertEqual(issues.issue_title(DROP, "bad `code` @root", PATH),
                         "Rejected: UNKNOWN in %s (item %s)" % (DROP, sha16(PATH)[:8]))
        self.assertEqual(issues.issue_title(DROP, None, PATH),
                         "Rejected: UNKNOWN in %s (item %s)" % (DROP, sha16(PATH)[:8]))

    def test_body_fences_dmz_text(self):
        nasty = "a ```` b\n/close @root `x` /assign @root"
        it = item(path=nasty, detail="```` /close @root")
        key = issues.issue_key(DROP, nasty)
        body = issues.issue_body(DROP, it, key)
        lines = body.splitlines()
        # The key is on its own line, and only once.
        self.assertEqual(lines.count(key), 1)
        self.assertEqual(issues._KEY_LINE.findall(body), [key])
        # Every line that holds DMZ text is inside a fence, and the fence is longer than any backtick run in it.
        inside, fence = False, None
        for line in lines:
            if not inside and line.startswith("`"):
                inside, fence = True, line
                self.assertEqual(set(fence), {"`"})
                continue
            if inside and line == fence:
                inside = False
                continue
            if "/close" in line or "@root" in line or "`x`" in line:
                self.assertTrue(inside, line)
                self.assertGreater(len(fence), 4)  # longer than the four-backtick run in the path
        self.assertFalse(inside)
        self.assertIn("path: a ```` b /close @root `x` /assign @root", body)  # the newline became a space

    def test_body_text_cannot_forge_a_key_line(self):
        forged = issues.issue_key(DROP, "other")
        body = issues.issue_body(DROP, item(path=forged, detail=forged), issues.issue_key(DROP, forged))
        self.assertEqual(issues._KEY_LINE.findall(body), [issues.issue_key(DROP, forged)])


class RejectedItemsTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def put(self, drop, items):
        with open(os.path.join(self.dir, drop + ".json"), "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "drop": drop, "items": items}, f)

    def test_finds_only_rejected_items(self):
        self.put(DROP, [item("a"), item("b", verdict="passed", code=None), item("c", verdict="not-checkable")])
        got = issues.rejected_items(self.dir, TODAY, 14)
        self.assertEqual([(d, i["path"]) for d, i in got], [(DROP, "a")])

    def test_lookback_skips_old_drops(self):
        self.put("drop-20261114-1-raw", [item("old")])   # 14 days before: in
        self.put("drop-20261113-2-raw", [item("older")])  # 15 days before: out
        self.put("drop-20261128-3-raw", [item("today")])
        got = issues.rejected_items(self.dir, TODAY, 14)
        self.assertEqual([i["path"] for _, i in got], ["old", "today"])

    def test_a_drop_dated_after_tomorrow_is_skipped_and_named_once(self):
        self.put("drop-20261129-1-raw", [item("tomorrow")])  # one day ahead: in
        self.put("drop-20261130-2-raw", [item("a"), item("b")])  # two days ahead: out
        self.put("drop-20991231-3-raw", [item("c", verdict="passed", code=None)])  # future, nothing rejected
        future = []
        got = issues.rejected_items(self.dir, TODAY, 14, future)
        self.assertEqual([i["path"] for _, i in got], ["tomorrow"])
        self.assertEqual(future, ["drop-20261130-2-raw"])
        self.assertEqual(issues.future_lines(future),
                         ["WARN ISSUE drop-20261130-2-raw future drop date, no issue"])

    def test_skips_files_that_are_not_verdicts(self):
        self.put(DROP, [item("a")])
        for name, text in (("drop-20261127-9-raw.json", "{not json"), ("notes.json", "{}"),
                           ("drop-20261127-8-raw.json", '{"items": 5}'), ("drop-20261399-1-raw.json", "{}")):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write(text)
        self.assertEqual([i["path"] for _, i in issues.rejected_items(self.dir, TODAY, 14)], ["a"])
        self.assertEqual(issues.rejected_items(os.path.join(self.dir, "missing"), TODAY, 14), [])

    def test_a_name_with_a_trailing_newline_is_not_a_drop(self):
        # `DROP` ends in `$`, which would accept a newline at the end of the name.
        with open(os.path.join(self.dir, "drop-20261127-7-raw\n.json"), "w", encoding="utf-8") as f:
            json.dump({"items": [item("sneaky")]}, f)
        self.assertEqual(issues.rejected_items(self.dir, TODAY, 14), [])


class BotTests(unittest.TestCase):
    def test_new_rejected_item_opens_one_issue(self):
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {"iid": 1})])
        lines = bot(fake).ensure([(DROP, item())])
        self.assertEqual(lines, ["ISSUE %s %s opened #1" % (DROP, sha16(PATH)[:8])])
        (method, url, headers, body), = fake.posts
        self.assertEqual(url, API + "/projects/42/issues")
        self.assertEqual(headers["Private-token"], TOKEN)
        self.assertEqual(body["title"], issues.issue_title(DROP, "MALWARE_FOUND", PATH))
        self.assertEqual(body["labels"], "vetting-rejected")
        self.assertIn(issues.issue_key(DROP, PATH), body["description"].splitlines())
        # The list call asks for the label, all states and created_after one day before the drop's date (a margin).
        get_url = fake.calls[0][1]
        for part in ("labels=vetting-rejected", "state=all", "created_after=2026-11-26T00%3A00%3A00Z"):
            self.assertIn(part, get_url)

    def test_list_starts_a_day_before_the_oldest_drop(self):
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {}), FakeResponse(201, {})])
        bot(fake).ensure([("drop-20261101-1-raw", item("a")), ("drop-20261103-2-raw", item("b"))])
        self.assertIn("created_after=2026-10-31T00%3A00%3A00Z", fake.calls[0][1])

    def test_existing_key_is_not_reopened(self):
        key = issues.issue_key(DROP, PATH)
        have = [{"description": "text\n\n%s\n" % key}, {"description": None}]
        fake = FakeUrlopen([FakeResponse(200, have)])
        self.assertEqual(bot(fake).ensure([(DROP, item())]), [])
        self.assertEqual(fake.posts, [])

    def test_only_the_missing_item_is_opened(self):
        fake = FakeUrlopen([FakeResponse(200, [{"description": issues.issue_key(DROP, "a")}]),
                            FakeResponse(201, {})])
        bot(fake).ensure([(DROP, item("a")), (DROP, item("b"))])
        (post,) = fake.posts
        self.assertEqual(post[3]["title"], issues.issue_title(DROP, "MALWARE_FOUND", "b"))

    def test_pages_through_existing_issues(self):
        k1, k2, k3 = (issues.issue_key(DROP, p) for p in "abc")
        fake = FakeUrlopen([FakeResponse(200, [{"description": k1}], {"X-Next-Page": "2"}),
                            FakeResponse(200, [{"description": k2}], {"X-Next-Page": "3"}),
                            FakeResponse(200, [{"description": k3}], {"X-Next-Page": ""})])
        self.assertEqual(bot(fake).existing_keys("2026-11-14T00:00:00Z"), {k1, k2, k3})
        self.assertEqual([c[1].rsplit("page=", 1)[1] for c in fake.calls], ["1", "2", "3"])

    def test_pages_by_length_when_there_is_no_header(self):
        full = [{"description": "x"}] * issues.PER_PAGE
        fake = FakeUrlopen([FakeResponse(200, full), FakeResponse(200, [{"description": "y"}])])
        bot(fake).existing_keys("2026-11-14T00:00:00Z")
        self.assertEqual(len(fake.calls), 2)

    def test_opened_issue_is_logged_with_its_number(self):
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {"iid": 17})])
        lines = bot(fake).ensure([(DROP, item())])
        self.assertEqual(lines, ["ISSUE %s %s opened #17" % (DROP, sha16(PATH)[:8])])
        self.assertEqual(len(lines[0].split(" ")[2]), 8)  # the item id is 8 hex digits

    def test_opened_issue_without_a_number_is_logged_with_a_question_mark(self):
        for answer in ({}, {"iid": True}, {"iid": "5"}, []):
            fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, answer)])
            lines = bot(fake).ensure([(DROP, item())])
            self.assertEqual(lines, ["ISSUE %s %s opened #?" % (DROP, sha16(PATH)[:8])], answer)

    def test_api_error_is_error_issue_line(self):
        fake = FakeUrlopen([FakeResponse(200, []), http_error(500), FakeResponse(201, {"iid": 2})])
        lines = bot(fake).ensure([(DROP, item("a")), (DROP, item("b"))])
        self.assertEqual(lines, ["ERROR ISSUE %s GitLab answered 500" % DROP,
                                 "ISSUE %s %s opened #2" % (DROP, sha16("b")[:8])])
        self.assertEqual(len(fake.posts), 2)  # the next item is still tried

    def test_list_failure_opens_nothing(self):
        fake = FakeUrlopen([http_error(401)])
        self.assertEqual(bot(fake).ensure([(DROP, item())]), ["ERROR ISSUE - GitLab answered 401"])
        self.assertEqual(fake.posts, [])

    def test_network_and_bad_answers_are_lines_without_details(self):
        for first, why in ((OSError("no route to host, token " + TOKEN), "the request failed (OSError)"),
                           (FakeResponse(200, {"not": "a list"}), "unreadable answer (not a list)")):
            fake = FakeUrlopen([first])
            self.assertEqual(bot(fake).ensure([(DROP, item())]), ["ERROR ISSUE - " + why])
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(200, {})])  # 200 is not 201
        self.assertEqual(bot(fake).ensure([(DROP, item())]), ["ERROR ISSUE %s GitLab answered 200" % DROP])

    def test_token_never_in_a_line(self):
        fake = FakeUrlopen([FakeResponse(200, []), http_error(403), OSError(TOKEN)])
        lines = bot(fake).ensure([(DROP, item("a")), (DROP, item("b"))])
        self.assertEqual(len(lines), 2)
        self.assertFalse(any(TOKEN in l for l in lines))

    def test_no_items_calls_nothing(self):
        fake = FakeUrlopen()
        self.assertEqual(bot(fake).ensure([]), [])
        self.assertEqual(fake.calls, [])

    def test_no_redirect_by_default(self):
        b = issues.IssueBot(API, "42", TOKEN)
        self.assertIsNotNone(b._urlopen)
        handler = issues._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://elsewhere/"))


class RunTests(unittest.TestCase):
    """`issue_lines` (the step main passes to the run) and the run's exit code."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        with open(os.path.join(self.dir, DROP + ".json"), "w", encoding="utf-8") as f:
            json.dump({"drop": DROP, "items": [item()]}, f)
        self.env = {"VET_ISSUE_TOKEN": TOKEN, "CI_API_V4_URL": API, "CI_PROJECT_ID": "42"}

    def lines(self, env=None, dry=False, fake=None):
        return vd.issue_lines(self.env if env is None else env, self.dir, NOW, vd.Config(dry_run=dry), urlopen=fake)

    def test_dry_run_calls_nothing(self):
        fake = FakeUrlopen()
        self.assertEqual(self.lines(dry=True, fake=fake), ["PLAN ISSUE %s %s" % (DROP, sha16(PATH)[:8])])
        self.assertEqual(fake.calls, [])
        # No token is needed in a dry run.
        self.assertEqual(self.lines(env={}, dry=True, fake=fake), ["PLAN ISSUE %s %s" % (DROP, sha16(PATH)[:8])])
        self.assertEqual(fake.calls, [])

    def test_missing_settings_skip_only_the_bot(self):
        for gone, named in (("VET_ISSUE_TOKEN", "VET_ISSUE_TOKEN"), ("CI_API_V4_URL", "CI_API_V4_URL"),
                            ("CI_PROJECT_ID", "CI_PROJECT_ID")):
            env = {k: v for k, v in self.env.items() if k != gone}
            fake = FakeUrlopen()
            (line,) = self.lines(env=env, fake=fake)
            self.assertTrue(line.startswith("ERROR BAD_CONFIG %s " % named), line)
            self.assertEqual(fake.calls, [])

    def test_opens_the_issue(self):
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {"iid": 3})])
        self.assertEqual(self.lines(fake=fake), ["ISSUE %s %s opened #3" % (DROP, sha16(PATH)[:8])])
        self.assertEqual(len(fake.posts), 1)

    def test_run_with_an_opened_issue_exits_zero(self):
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {"iid": 5})])
        rc, lines = self.run_with(lambda: self.lines(fake=fake))
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["ISSUE %s %s opened #5" % (DROP, sha16(PATH)[:8]),
                                 "SUMMARY 0 drops vetted, 0 failed"])

    def test_a_future_dated_drop_warns_on_each_run_and_opens_no_issue(self):
        future_drop = "drop-20991231-1-raw"
        with open(os.path.join(self.dir, future_drop + ".json"), "w", encoding="utf-8") as f:
            json.dump({"drop": future_drop, "items": [item("f1"), item("f2")]}, f)
        warn = "WARN ISSUE %s future drop date, no issue" % future_drop
        have = [{"description": issues.issue_key(DROP, PATH)}]  # the normal drop already has its issue
        for _ in range(2):
            fake = FakeUrlopen([FakeResponse(200, have)])
            lines = self.lines(fake=fake)
            self.assertEqual(lines, [warn])
            self.assertEqual(fake.posts, [])
            # The list reaches back to the normal drop, so a future date can't push the window past it.
            self.assertIn("created_after=2026-11-26", fake.calls[0][1])
        self.assertEqual(self.lines(dry=True, fake=FakeUrlopen()),
                         [warn, "PLAN ISSUE %s %s" % (DROP, sha16(PATH)[:8])])

    def test_the_warning_does_not_fail_the_run(self):
        rc, lines = self.run_with(lambda: ["WARN ISSUE %s future drop date, no issue" % DROP])
        self.assertEqual(rc, 0)

    def test_a_bug_in_the_bot_is_a_line(self):
        def boom(*a, **k):
            raise KeyError(TOKEN)
        (line,) = self.lines(fake=boom)
        self.assertEqual(line, "ERROR ISSUE - BUG KeyError")

    def run_with(self, step, dry=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vd.run([], {}, {}, COMMIT, None, None, {}, NOW, vd.Config(dry_run=dry), validate=None, pipeline={},
                        issue_step=step)
        return rc, out.getvalue().splitlines()

    def test_job_exits_nonzero_after_issue_error(self):
        rc, lines = self.run_with(lambda: ["ERROR ISSUE %s GitLab answered 500" % DROP])
        self.assertEqual(rc, 1)
        self.assertEqual(lines, ["ERROR ISSUE %s GitLab answered 500" % DROP, "SUMMARY 0 drops vetted, 0 failed"])
        # A missing token is an ERROR line too.
        rc, _ = self.run_with(lambda: ["ERROR BAD_CONFIG VET_ISSUE_TOKEN is not set"])
        self.assertEqual(rc, 1)

    def test_bot_runs_when_one_drop_fails_and_another_is_rejected(self):
        # Ruling M: a failed drop does not stop the bot. The rejected item in the other drop gets its issue.
        with open(os.path.join(self.dir, "drop-20261127-6-raw.json"), "w", encoding="utf-8") as f:
            json.dump({"drop": "drop-20261127-6-raw", "items": [item("b")]}, f)
        fake = FakeUrlopen([FakeResponse(200, []), FakeResponse(201, {}), FakeResponse(201, {})])
        out = io.StringIO()
        broken = "drop-20261127-9-raw"

        class Branch:
            workdir = "unused"

        def boom(*a, **k):
            raise OSError("disk full")

        with contextlib.redirect_stdout(out):
            rc = vd.run([broken], {broken: {"status": "loaded"}}, {}, COMMIT, Branch(), boom, {}, NOW,
                        vd.Config(), validate=None, pipeline={},
                        issue_step=lambda: self.lines(fake=fake))
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 1)  # the failed drop
        self.assertEqual(lines[-1], "SUMMARY 0 drops vetted, 1 failed")
        self.assertTrue(lines[0].startswith("ERROR ") and broken in lines[0], lines)
        self.assertEqual(len(fake.posts), 2)  # both rejected items got an issue
        self.assertFalse(any(l.startswith("ERROR ISSUE") for l in lines))

    def test_job_without_the_step_is_unchanged(self):
        rc, lines = self.run_with(None)
        self.assertEqual((rc, lines), (0, ["SUMMARY 0 drops vetted, 0 failed"]))
        rc, lines = self.run_with(lambda: ["PLAN ISSUE %s 12345678" % DROP], dry=True)
        self.assertEqual(rc, 0)
        self.assertEqual(lines[0], "PLAN ISSUE %s 12345678" % DROP)

    def test_main_does_not_require_the_bot_settings(self):
        # A missing bot setting must never stop vetting: it is not in main's list of required variables.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vd.main([], {})
        self.assertEqual(rc, 1)
        said = out.getvalue()
        self.assertIn("ERROR BAD_CONFIG missing variables:", said)
        for name in ("VET_ISSUE_TOKEN", "CI_API_V4_URL", "CI_PROJECT_ID"):
            self.assertNotIn(name, said)


if __name__ == "__main__":
    unittest.main()
