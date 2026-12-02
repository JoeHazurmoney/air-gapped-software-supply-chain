"""Tests for bin/approved.py, the Nexus writer for the promotion job (story P1-F5-S1).

Uses the fake Nexus server from test_nexus.py.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import approved  # noqa: E402
import nexus as nx  # noqa: E402
from test_nexus import Server  # noqa: E402

SHA_A = "a" * 64
SHA_B = "b" * 64


def writer(srv, password="pw"):
    return approved.Writer("https://10.77.0.131", "u", password, None, connect=srv.connect)


def asset(path, sha=SHA_A, id_="id-1", repo="approved-raw"):
    return {"id": id_, "path": path, "repository": repo, "checksum": {"sha256": sha}}


def page(items, token=None):
    return (200, json.dumps({"items": items, "continuationToken": token}).encode())


class ApprovedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def make_file(self, body):
        path = os.path.join(self.tmp, "src.bin")
        with open(path, "wb") as f:
            f.write(body)
        return path

    def test_writer_extends_the_read_only_client(self):
        self.assertTrue(issubclass(approved.Writer, nx.Nexus))
        self.assertTrue(issubclass(approved.Conflict, nx.NexusError))
        # The vetting job's client stays read-only.
        self.assertFalse(hasattr(nx.Nexus, "put"))

    def test_put_sends_the_file(self):
        body = bytes(range(256)) * (10 * 1024)   # 2.5 MiB, more than one block
        src = self.make_file(body)
        for status in (201, 204):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                writer(srv).put("approved-raw", "pkg/1.0/a+b~c.bin", src)
            self.assertEqual(len(srv.requests), 1)
            req = srv.requests[0]
            self.assertEqual(req["method"], "PUT")
            self.assertEqual(req["path"], "/repository/approved-raw/pkg/1.0/a+b~c.bin")
            self.assertEqual(req["body"], body)
            self.assertTrue(req["auth"].startswith("Basic "))

    def test_put_an_empty_file(self):
        src = self.make_file(b"")
        with Server(lambda m, p, b: (201, b"")) as srv:
            writer(srv).put("approved-raw", "empty", src)
        self.assertEqual(srv.requests[0]["body"], b"")

    def test_put_streams_in_blocks(self):
        src = self.make_file(b"x" * 25)
        with mock.patch.object(approved, "BLOCK", 10):
            with Server(lambda m, p, b: (201, b"")) as srv:
                writer(srv).put("approved-raw", "p", src)
        self.assertEqual(srv.requests[0]["body"], b"x" * 25)

    def test_put_409_is_conflict(self):
        src = self.make_file(b"data")
        with Server(lambda m, p, b: (409, b"")) as srv:
            with self.assertRaises(approved.Conflict) as cm:
                writer(srv).put("approved-raw", "p", src)
        self.assertIsInstance(cm.exception, nx.NexusError)
        self.assertIn("409", str(cm.exception))

    def test_put_other_faults_are_nexus_errors_not_conflicts(self):
        src = self.make_file(b"data")
        for status in (200, 400, 401, 403, 500):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                with self.assertRaises(nx.NexusError) as cm:
                    writer(srv).put("approved-raw", "p", src)
            self.assertNotIsInstance(cm.exception, approved.Conflict)
            self.assertIn(str(status), str(cm.exception))

    def test_put_missing_source_is_a_nexus_error(self):
        with Server() as srv:
            with self.assertRaises(nx.NexusError) as cm:
                writer(srv).put("approved-raw", "p", os.path.join(self.tmp, "nope"))
        self.assertEqual(srv.requests, [])
        self.assertIn("cannot read", str(cm.exception))
        self.assertNotIn("the request failed", str(cm.exception))

    def test_put_connection_failure_is_nexus_error(self):
        def refuse(host, port):
            raise ConnectionRefusedError("no")
        w = approved.Writer("https://10.77.0.131", "u", "pw", None, connect=refuse)
        with self.assertRaises(nx.NexusError):
            w.put("approved-raw", "p", self.make_file(b"x"))

    def test_sha256_of_streams_and_hashes(self):
        body = bytes(range(256)) * (3 * 4096)   # 3 MiB
        with mock.patch.object(nx, "MAX_GET_BYTES", 10):   # a read into memory would be TooLarge
            with Server(lambda m, p, b: (200, body)) as srv:
                got = writer(srv).sha256_of("approved-raw", "pkg/big")
        self.assertEqual(got, hashlib.sha256(body).hexdigest())
        self.assertEqual(srv.requests[0]["method"], "GET")
        self.assertEqual(srv.requests[0]["path"], "/repository/approved-raw/pkg/big")

    def test_sha256_of_missing_is_none(self):
        with Server(lambda m, p, b: (404, b"not found")) as srv:
            self.assertIsNone(writer(srv).sha256_of("approved-raw", "pkg/none"))

    def test_sha256_of_server_fault_is_nexus_error(self):
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                writer(srv).sha256_of("approved-raw", "p")

    def test_find_by_sha256_follows_continuation(self):
        def answer(method, path, body):
            if "continuationToken=" not in path:
                return page([asset("a", id_="1")], "tok/1=")
            return page([asset("b", id_="2")], None)
        with Server(answer) as srv:
            got = writer(srv).find_by_sha256("approved-raw", SHA_A)
        self.assertEqual([a["id"] for a in got], ["1", "2"])
        self.assertEqual([a["path"] for a in got], ["a", "b"])
        self.assertEqual(len(srv.requests), 2)
        first, second = srv.requests[0]["path"], srv.requests[1]["path"]
        self.assertEqual(first, "/service/rest/v1/search/assets?repository=approved-raw&sha256=" + SHA_A)
        self.assertEqual(second, first + "&continuationToken=tok%2F1%3D")

    def test_find_by_sha256_strips_the_leading_slash(self):
        with Server(lambda m, p, b: page([asset("/pkg/a.bin", id_="1"), asset("pkg/b.bin", id_="2")])) as srv:
            got = writer(srv).find_by_sha256("approved-raw", SHA_A)
        self.assertEqual([a["path"] for a in got], ["pkg/a.bin", "pkg/b.bin"])
        self.assertEqual(got[0]["id"], "1")

    def test_find_by_sha256_none_found(self):
        with Server(lambda m, p, b: page([])) as srv:
            self.assertEqual(writer(srv).find_by_sha256("approved-raw", SHA_A), [])

    def test_find_asset_matches_the_exact_path(self):
        items = [asset("/pkg/a.bin.sig", id_="1"), asset("/pkg/a.bin", id_="2"), asset("/pkg/a.bin2", id_="3")]
        with Server(lambda m, p, b: page(items)) as srv:
            got = writer(srv).find_asset("approved-raw", "pkg/a.bin")
        self.assertEqual(got["id"], "2")
        self.assertEqual(got["path"], "pkg/a.bin")
        self.assertEqual(len(srv.requests), 1)
        self.assertEqual(srv.requests[0]["path"],
                         "/service/rest/v1/search/assets?repository=approved-raw&name=pkg%2Fa.bin")

    def test_find_asset_retries_with_a_leading_slash(self):
        # This Nexus only matches the name when it has the leading slash.
        def answer(method, path, body):
            if path.endswith("&name=%2Fpkg%2Fa.bin"):
                return page([asset("/pkg/a.bin", id_="7")])
            return page([])
        with Server(answer) as srv:
            got = writer(srv).find_asset("approved-raw", "pkg/a.bin")
        self.assertEqual(got["id"], "7")
        self.assertEqual(got["path"], "pkg/a.bin")
        self.assertEqual([r["path"].rsplit("&name=", 1)[1] for r in srv.requests],
                         ["pkg%2Fa.bin", "%2Fpkg%2Fa.bin"])

    def test_find_asset_tries_each_name_once(self):
        with Server(lambda m, p, b: page([])) as srv:
            self.assertIsNone(writer(srv).find_asset("approved-raw", "/pkg/a.bin"))
        self.assertEqual([r["path"].rsplit("&name=", 1)[1] for r in srv.requests],
                         ["pkg%2Fa.bin", "%2Fpkg%2Fa.bin"])

    def test_find_asset_looks_on_later_pages(self):
        def answer(method, path, body):
            if "continuationToken=" not in path:
                return page([asset("/pkg/a.bin.sig", id_="1")], "t")
            return page([asset("pkg/a.bin", id_="2")], None)
        with Server(answer) as srv:
            self.assertEqual(writer(srv).find_asset("approved-raw", "pkg/a.bin")["id"], "2")

    def test_find_asset_none_when_no_exact_match(self):
        with Server(lambda m, p, b: page([asset("/pkg/a.bin.sig")])) as srv:
            self.assertIsNone(writer(srv).find_asset("approved-raw", "pkg/a.bin"))

    def test_find_encodes_query_values(self):
        with Server(lambda m, p, b: page([])) as srv:
            writer(srv).find_asset("approved raw", "a b&c=d/e+f")
        self.assertEqual(srv.requests[0]["path"],
                         "/service/rest/v1/search/assets?repository=approved%20raw&name=a%20b%26c%3Dd%2Fe%2Bf")

    def test_search_with_unreadable_answer_is_nexus_error(self):
        for data in (b"not json", b"{}", b'{"items": [{"id": "1"}]}', b'{"items": 5}'):
            with Server(lambda m, p, b, d=data: (200, d)) as srv:
                with self.assertRaises(nx.NexusError, msg=data):
                    writer(srv).find_by_sha256("approved-raw", SHA_A)

    def test_delete_asset_sends_delete(self):
        with Server(lambda m, p, b: (204, b"")) as srv:
            writer(srv).delete_asset(asset("p", SHA_A, id_="a/b=c", repo="quarantine-raw"),
                                     "quarantine-raw", SHA_A.upper())
        self.assertEqual(srv.requests[0]["method"], "DELETE")
        self.assertEqual(srv.requests[0]["path"], "/service/rest/v1/assets/a%2Fb%3Dc")

    def test_delete_refuses_other_checksum(self):
        with Server(lambda m, p, b: (204, b"")) as srv:
            with self.assertRaises(nx.NexusError) as cm:
                writer(srv).delete_asset(asset("p", SHA_A), "approved-raw", SHA_B)
        self.assertEqual(srv.requests, [])
        self.assertIn("checksum", str(cm.exception))

    def test_delete_refuses_other_repository(self):
        # The approved copy has the same checksum as the quarantine copy.
        with Server(lambda m, p, b: (204, b"")) as srv:
            with self.assertRaises(nx.NexusError) as cm:
                writer(srv).delete_asset(asset("p", SHA_A, repo="approved-raw"), "quarantine-raw", SHA_A)
        self.assertEqual(srv.requests, [])
        self.assertIn("approved-raw", str(cm.exception))

    def test_delete_bad_input_is_a_nexus_error_and_sends_nothing(self):
        good = asset("p", SHA_A)
        bad_assets = ({"id": "1", "repository": "approved-raw", "path": "p"},
                      {"id": "1", "repository": "approved-raw", "checksum": {}},
                      {"id": "1", "checksum": {"sha256": SHA_A}},
                      {"repository": "approved-raw", "checksum": {"sha256": SHA_A}},
                      dict(good, id=5), dict(good, checksum=None), None, "text")
        with Server(lambda m, p, b: (204, b"")) as srv:
            for bad in bad_assets:
                with self.assertRaises(nx.NexusError, msg=repr(bad)):
                    writer(srv).delete_asset(bad, "approved-raw", SHA_A)
            for repo, sha in ((None, SHA_A), ("approved-raw", None)):
                with self.assertRaises(nx.NexusError):
                    writer(srv).delete_asset(good, repo, sha)
        self.assertEqual(srv.requests, [])

    def test_delete_server_fault_is_nexus_error(self):
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                writer(srv).delete_asset(asset("p"), "approved-raw", SHA_A)

    def test_password_never_in_argv_or_output(self):
        pw = "s3cr3t-pw"
        src = self.make_file(b"data")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for status in (401, 409, 500):
                with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                    w = writer(srv, pw)
                    calls = (lambda: w.put("approved-raw", "p", src),
                             lambda: w.sha256_of("approved-raw", "p"),
                             lambda: w.find_asset("approved-raw", "p"),
                             lambda: w.find_by_sha256("approved-raw", SHA_A),
                             lambda: w.delete_asset(asset("p"), "approved-raw", SHA_A))
                    for call in calls:
                        with self.assertRaises(nx.NexusError) as cm:
                            call()
                        self.assertNotIn(pw, str(cm.exception))
                        self.assertNotIn("Basic", str(cm.exception))
                        self.assertNotIn(base64.b64encode(("u:" + pw).encode()).decode(), str(cm.exception))
                    for req in srv.requests:
                        self.assertNotIn(pw, req["path"])
        self.assertNotIn(pw, out.getvalue() + err.getvalue())
        self.assertFalse(any(pw in a for a in sys.argv))


if __name__ == "__main__":
    unittest.main()
