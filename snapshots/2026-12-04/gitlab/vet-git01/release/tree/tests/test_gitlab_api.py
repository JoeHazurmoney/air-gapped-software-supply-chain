"""Tests for bin/gitlab_api.py (story P1-F1-S8): the parts added for the bot, against a fake connection.

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The intake folder tests the shared calls. This file tests `delete_branch` (final review I2), and
`update_mr` and `close`, which the bot uses.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import gitlab_api as gl  # noqa: E402

TOKEN = "glpat-SECRET-TOKEN-456"
API = "https://vet-git01.lab/api/v4"
PROJ = "supply-chain/manifests"
BASE = "/api/v4/projects/supply-chain%2Fmanifests"


class FakeResponse:
    def __init__(self, status, data):
        self.status = status
        self._data = data

    def read(self):
        return self._data


class FakeConn:
    def __init__(self, owner):
        self.o = owner

    def request(self, method, target, body=None, headers=None):
        self.o.requests.append({"method": method, "path": target, "body": json.loads(body) if body else None,
                                "headers": dict(headers or {})})

    def getresponse(self):
        status, data = self.o.answers.pop(0)
        return FakeResponse(status, data if isinstance(data, bytes) else json.dumps(data).encode())

    def close(self):
        pass


class Fake:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def client(self):
        return gl.GitLab(API, PROJ, TOKEN, None, connect=lambda host, port: FakeConn(self))


class DeleteBranchTests(unittest.TestCase):
    def test_the_branch_is_deleted_with_an_encoded_name(self):
        f = Fake((204, b""))
        f.client().delete_branch("manifest-bot/target-a")
        r = f.requests[0]
        self.assertEqual((r["method"], r["path"]), ("DELETE", BASE + "/repository/branches/manifest-bot%2Ftarget-a"))
        self.assertEqual(r["headers"]["PRIVATE-TOKEN"], TOKEN)
        self.assertIsNone(r["body"])

    def test_a_branch_that_is_already_gone_is_fine(self):
        f = Fake((404, {"message": "404 Branch Not Found"}))
        f.client().delete_branch("manifest-bot/target-a")

    def test_other_answers_are_errors(self):
        for status in (401, 403, 500):
            with self.subTest(status):
                f = Fake((status, b""))
                with self.assertRaises(gl.GitLabError) as cm:
                    f.client().delete_branch("manifest-bot/target-a")
                self.assertIn(str(status), str(cm.exception))
                self.assertNotIn(TOKEN, str(cm.exception))

    def test_a_name_that_is_not_a_branch_is_refused_before_any_call(self):
        f = Fake()
        for bad in ("", "../main", "manifest-bot/", "manifest-bot/a b", "a//b", "-x", 5):
            with self.subTest(bad):
                with self.assertRaises(gl.GitLabError):
                    f.client().delete_branch(bad)
        self.assertEqual(f.requests, [])

    def test_the_other_calls_still_want_a_json_answer(self):
        f = Fake((200, b""))
        with self.assertRaises(gl.GitLabError):
            f.client().close(3)


class MergeRequestCallTests(unittest.TestCase):
    def test_close_and_update(self):
        f = Fake((200, {}), (200, {}))
        c = f.client()
        c.close(4)
        c.update_mr(4, "t", "d")
        self.assertEqual([(r["method"], r["path"], r["body"]) for r in f.requests], [
            ("PUT", BASE + "/merge_requests/4", {"state_event": "close"}),
            ("PUT", BASE + "/merge_requests/4", {"title": "t", "description": "d"})])


if __name__ == "__main__":
    unittest.main()
