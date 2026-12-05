"""Tests for bin/gitlab_api.py (story P1-F1-S5): the GitLab client, against a fake connection.

    python -m unittest discover -s tests -v       # in lab/seed/intake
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
PROJ = "supply-chain/catalog"
BASE = "/api/v4/projects/supply-chain%2Fcatalog"


class FakeResponse:
    def __init__(self, status, data):
        self.status = status
        self._data = data

    def read(self):
        return self._data


class FakeConn:
    def __init__(self, owner):
        self.o = owner
        self.sent = {}

    def request(self, method, target, body=None, headers=None):
        if self.o.fail:
            raise OSError("boom " + TOKEN)
        self.o.requests.append({"method": method, "path": target,
                                "body": json.loads(body) if body else None,
                                "headers": dict(headers or {})})

    def getresponse(self):
        status, data = self.o.answers.pop(0)
        return FakeResponse(status, data if isinstance(data, bytes) else json.dumps(data).encode())

    def close(self):
        pass


class Fake:
    def __init__(self, *answers, fail=False):
        self.answers = list(answers)
        self.requests = []
        self.fail = fail

    def connect(self, host, port):
        self.last = (host, port)
        return FakeConn(self)

    def client(self):
        return gl.GitLab(API, PROJ, TOKEN, None, connect=self.connect)


class GitLabTests(unittest.TestCase):
    def test_create_mr_body(self):
        f = Fake((201, {"iid": 7, "web_url": "https://vet-git01.lab/mr/7", "extra": 1}))
        mr = f.client().create_mr("dmz/abc123", "the title", "the text")
        r = f.requests[0]
        self.assertEqual((r["method"], r["path"]), ("POST", BASE + "/merge_requests"))
        self.assertEqual(r["body"], {"source_branch": "dmz/abc123", "target_branch": "main",
                                     "title": "the title", "description": "the text",
                                     "remove_source_branch": True, "squash": False})
        self.assertEqual(r["headers"]["PRIVATE-TOKEN"], TOKEN)
        self.assertEqual(r["headers"]["Content-Type"], "application/json")
        self.assertEqual((mr["iid"], mr["web_url"]), (7, "https://vet-git01.lab/mr/7"))

    def test_find_open_mr(self):
        f = Fake((200, [{"iid": 3}]), (200, []))
        c = f.client()
        self.assertEqual(c.find_open_mr("dmz/abc123")["iid"], 3)
        self.assertEqual(f.requests[0]["method"], "GET")
        self.assertEqual(f.requests[0]["path"],
                         BASE + "/merge_requests?state=opened&source_branch=dmz%2Fabc123")
        self.assertIsNone(c.find_open_mr("dmz/none"))

    def test_open_mrs_by_author(self):
        f = Fake((200, [{"iid": 1}, {"iid": 2}]))
        self.assertEqual([m["iid"] for m in f.client().open_mrs(42)], [1, 2])
        self.assertEqual(f.requests[0]["path"],
                         BASE + "/merge_requests?state=opened&author_id=42&per_page=100")

    def test_open_mrs_follows_pages(self):
        full = [{"iid": i} for i in range(100)]
        f = Fake((200, full), (200, [{"iid": 100}]))
        self.assertEqual(len(f.client().open_mrs(42)), 101)
        self.assertEqual(f.requests[1]["path"],
                         BASE + "/merge_requests?state=opened&author_id=42&per_page=100&page=2")

    def test_open_mrs_gives_up_on_endless_pages(self):
        f = Fake(*[(200, [{"iid": i} for i in range(100)])] * 20)
        with self.assertRaises(gl.GitLabError):
            f.client().open_mrs(42)

    def test_request_failure_hides_the_cause(self):
        with self.assertRaises(gl.GitLabError) as cm:
            Fake(fail=True).client().me()
        self.assertTrue(cm.exception.__suppress_context__)
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_me(self):
        f = Fake((200, {"id": 42, "username": "bot"}))
        self.assertEqual(f.client().me(), 42)
        self.assertEqual(f.requests[0]["path"], "/api/v4/user")

    def test_note_and_close(self):
        f = Fake((201, {"id": 1}), (200, {"iid": 7}))
        c = f.client()
        c.note(7, "superseded")
        c.close(7)
        self.assertEqual((f.requests[0]["method"], f.requests[0]["path"], f.requests[0]["body"]),
                         ("POST", BASE + "/merge_requests/7/notes", {"body": "superseded"}))
        self.assertEqual((f.requests[1]["method"], f.requests[1]["path"], f.requests[1]["body"]),
                         ("PUT", BASE + "/merge_requests/7", {"state_event": "close"}))

    def test_errors_never_show_token(self):
        cases = [Fake((500, b"oops " + TOKEN.encode())),
                 Fake(fail=True),
                 Fake((200, b"{not json " + TOKEN.encode()))]
        for f in cases:
            with self.assertRaises(gl.GitLabError) as cm:
                f.client().find_open_mr("dmz/x")
            msg = str(cm.exception)
            self.assertNotIn(TOKEN, msg)
            self.assertIn("GET", msg)
            self.assertIn("/merge_requests", msg)

    def test_unexpected_status_is_an_error(self):
        f = Fake((404, b"{}"))
        with self.assertRaises(gl.GitLabError) as cm:
            f.client().create_mr("b", "t", "d")
        self.assertIn("404", str(cm.exception))

    def test_wrong_shape_is_an_error(self):
        with self.assertRaises(gl.GitLabError):
            Fake((200, {"not": "a list"})).client().open_mrs(1)
        with self.assertRaises(gl.GitLabError):
            Fake((201, {"no": "iid"})).client().create_mr("b", "t", "d")


if __name__ == "__main__":
    unittest.main()
