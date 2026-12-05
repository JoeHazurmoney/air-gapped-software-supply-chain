"""Tests for bin/nexus.py (story P1-F3-S2): the Nexus client, against a local HTTP server.

    python -m unittest discover -s tests -v       # in lab/seed/intake
"""
import base64
import contextlib
import http.client
import http.server
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import nexus as nx  # noqa: E402
from verify import Asset  # noqa: E402

HEX = "a" * 64


class Server:
    """A local stand-in for Nexus. `answer(method, path, body)` returns (status, body bytes)."""

    def __init__(self, answer=None):
        self.requests = []
        outer = self
        fn = answer or (lambda method, path, body: (200, b""))

        class Handler(http.server.BaseHTTPRequestHandler):
            def handle_any(self):
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n) if n else b""
                outer.requests.append({"method": self.command, "path": self.path, "body": body,
                                       "auth": self.headers.get("Authorization")})
                status, data = fn(self.command, self.path, body)
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            do_GET = do_PUT = do_HEAD = do_DELETE = handle_any

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def connect(self, host, port):
        return http.client.HTTPConnection("127.0.0.1", self.port)

    def client(self, password="pw"):
        return nx.Nexus("https://10.77.0.131", "u", password, None, connect=self.connect)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def item(path, n):
    return {"id": "id%d" % n, "path": "/" + path, "checksum": {"sha256": HEX, "sha1": "x"},
            "fileSize": n, "blobCreated": "2026-11-23T10:00:00.123456789+00:00"}


class NexusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_assets_paginates(self):
        def answer(method, path, body):
            if "continuationToken=" in path:
                self.assertIn("continuationToken=tok%2F1%3D", path)
                return 200, json.dumps({"items": [item("drop-1/b", 2)], "continuationToken": None}).encode()
            return 200, json.dumps({"items": [item("drop-1/a", 1)], "continuationToken": "tok/1="}).encode()
        with Server(answer) as srv:
            got = srv.client().assets("intake-raw")
        self.assertEqual([a.path for a in got], ["drop-1/a", "drop-1/b"])
        self.assertEqual([a.id for a in got], ["id1", "id2"])
        self.assertEqual(got[0].sha256, HEX)
        self.assertEqual(got[1].size, 2)
        self.assertEqual(got[0].created, datetime(2026, 11, 23, 10, 0, 0, 123456, tzinfo=timezone.utc))
        self.assertEqual(len(srv.requests), 2)
        self.assertEqual(srv.requests[0]["path"], "/service/rest/v1/assets?repository=intake-raw")
        want = "Basic " + base64.b64encode(b"u:pw").decode()
        self.assertTrue(all(r["auth"] == want for r in srv.requests))

    def test_put_sends_names_unencoded(self):
        with Server(lambda m, p, b: (201, b"")) as srv:
            c = srv.client()
            c.put("quarantine-raw", "sha256/%s/libstdc++-1.rpm" % HEX, b"abc")
            src = os.path.join(self.tmp, "f")
            with open(src, "wb") as f:
                f.write(b"x" * 2500000)
            c.put("quarantine-raw", "drops/d/a~b^c", src)
        self.assertEqual([r["method"] for r in srv.requests], ["PUT", "PUT"])
        self.assertEqual(srv.requests[0]["path"], "/repository/quarantine-raw/sha256/%s/libstdc++-1.rpm" % HEX)
        self.assertEqual(srv.requests[0]["body"], b"abc")
        self.assertEqual(srv.requests[1]["path"], "/repository/quarantine-raw/drops/d/a~b^c")
        self.assertEqual(srv.requests[1]["body"], b"x" * 2500000)

    def test_put_204_ok_and_other_raises(self):
        with Server(lambda m, p, b: (204, b"")) as srv:
            srv.client().put("r", "p", b"1")
        with Server(lambda m, p, b: (400, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().put("r", "p", b"1")

    def test_head(self):
        for status, want in ((200, True), (404, False)):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                self.assertIs(srv.client().head("r", "p"), want)
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().head("r", "p")

    def test_get(self):
        with Server(lambda m, p, b: (200, b"hello")) as srv:
            self.assertEqual(srv.client().get("intake-raw", "drop-1/SHA256SUMS"), b"hello")
        self.assertEqual(srv.requests[0]["path"], "/repository/intake-raw/drop-1/SHA256SUMS")
        with Server(lambda m, p, b: (404, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().get("r", "p")

    def test_delete_404_ok(self):
        a = Asset("drop-1/a", HEX, 1, datetime(2026, 1, 1, tzinfo=timezone.utc), "abc123")
        for status in (204, 404):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                srv.client().delete(a)
            self.assertEqual((srv.requests[0]["method"], srv.requests[0]["path"]),
                             ("DELETE", "/service/rest/v1/assets/abc123"))
        with Server(lambda m, p, b: (403, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().delete(a)

    def test_errors_hide_password(self):
        a = Asset("p", HEX, 1, datetime(2026, 1, 1, tzinfo=timezone.utc), "i")
        pw = "s3cr3t-pw"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for status in (401, 500):
                with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                    c = srv.client(pw)
                    for call in (lambda: c.get("r", "p"), lambda: c.assets("r"),
                                 lambda: c.put("r", "p", b"1"), lambda: c.delete(a)):
                        with self.assertRaises(nx.NexusError) as cm:
                            call()
                        msg = str(cm.exception)
                        self.assertNotIn(pw, msg)
                        self.assertNotIn(base64.b64encode(("u:" + pw).encode()).decode(), msg)
                        self.assertIn(str(status), msg)

    def test_connection_failure_is_nexus_error(self):
        def refuse(host, port):
            raise ConnectionRefusedError("no")
        c = nx.Nexus("https://10.77.0.131", "u", "pw", None, connect=refuse)
        with self.assertRaises(nx.NexusError):
            c.get("r", "p")

    def test_bad_json_is_nexus_error(self):
        with Server(lambda m, p, b: (200, b"{nope")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().assets("r")

    def test_download_streams(self):
        body = bytes(range(256)) * (3 * 4096)   # 3 MiB
        dest = os.path.join(self.tmp, "out.bin")
        with Server(lambda m, p, b: (200, body)) as srv:
            srv.client().download("intake-raw", "drop-1/big", dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), body)
        self.assertEqual(srv.requests[0]["path"], "/repository/intake-raw/drop-1/big")

    def test_download_truncated_body_raises(self):
        import socket
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(1)
        port = lsock.getsockname()[1]

        def serve():
            c, _ = lsock.accept()
            c.recv(65536)
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n" + b"x" * 10)
            c.close()
        t = threading.Thread(target=serve, daemon=True)
        t.start()
        self.addCleanup(lsock.close)
        dest = os.path.join(self.tmp, "out.bin")
        c = nx.Nexus("https://10.77.0.131", "u", "pw", None,
                     connect=lambda h, p: http.client.HTTPConnection("127.0.0.1", port))
        with self.assertRaises(nx.NexusError):
            c.download("r", "p", dest)
        self.assertFalse(os.path.exists(dest))
        t.join(5)

    def test_download_error_leaves_no_file(self):
        dest = os.path.join(self.tmp, "out.bin")
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().download("r", "p", dest)
        self.assertFalse(os.path.exists(dest))


if __name__ == "__main__":
    unittest.main()
