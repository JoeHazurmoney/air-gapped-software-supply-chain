"""Tests for bin/nexus.py, the vetting job's read-only Nexus client (story P1-F4-S1).

Adapted from lab/seed/intake/tests/test_nexus.py (the kept methods only).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import base64
import contextlib
import errno
import http.client
import http.server
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import nexus as nx  # noqa: E402
import vet_drops  # noqa: E402
from unittest import mock  # noqa: E402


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

            do_GET = do_HEAD = do_PUT = do_DELETE = handle_any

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


class NexusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_head(self):
        for status, want in ((200, True), (404, False)):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                self.assertIs(srv.client().head("r", "p"), want)
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().head("r", "p")

    def test_size(self):
        with Server(lambda m, p, b: (200, b"x" * 7)) as srv:
            self.assertEqual(srv.client().size("r", "p"), 7)
        self.assertEqual(srv.requests[0]["method"], "HEAD")
        for status in (404, 500):
            with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                with self.assertRaises(nx.NexusError):
                    srv.client().size("r", "p")

    def size_with_header(self, value):
        class H(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(200)
                if value is not None:
                    self.send_header("Content-Length", value)
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        c = nx.Nexus("https://127.0.0.1:%d" % port, "u", "pw", None,
                     connect=lambda h, p: http.client.HTTPConnection(h, p, timeout=5))
        return c.size("r", "p")

    def test_size_bad_length_is_error(self):
        # None: no header. the last value is a non-ASCII digit (superscript two) that str.isdigit() accepts.
        for value in (None, "abc", "", "\xb2"):
            with self.assertRaises(nx.NexusError, msg=repr(value)):
                self.size_with_header(value)

    def test_size_reads_length(self):
        self.assertEqual(self.size_with_header("12"), 12)

    def test_get(self):
        with Server(lambda m, p, b: (200, b"hello")) as srv:
            self.assertEqual(srv.client().get("quarantine-raw", "drop-1/SHA256SUMS"), b"hello")
        self.assertEqual(srv.requests[0]["path"], "/repository/quarantine-raw/drop-1/SHA256SUMS")
        want = "Basic " + base64.b64encode(b"u:pw").decode()
        self.assertEqual(srv.requests[0]["auth"], want)
        with Server(lambda m, p, b: (404, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().get("r", "p")

    def test_errors_hide_password(self):
        pw = "s3cr3t-pw"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for status in (401, 500):
                with Server(lambda m, p, b, s=status: (s, b"")) as srv:
                    c = srv.client(pw)
                    for call in (lambda: c.get("r", "p"), lambda: c.head("r", "p"),
                                 lambda: c.download("r", "p", os.path.join(self.tmp, "x"))):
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

    def test_has_no_write_methods(self):
        for name in ("put", "delete", "assets"):
            self.assertFalse(hasattr(nx.Nexus, name), name)

    def test_download_streams(self):
        body = bytes(range(256)) * (3 * 4096)   # 3 MiB
        dest = os.path.join(self.tmp, "out.bin")
        with Server(lambda m, p, b: (200, body)) as srv:
            srv.client().download("quarantine-raw", "drop-1/big", dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), body)
        self.assertEqual(srv.requests[0]["path"], "/repository/quarantine-raw/drop-1/big")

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

    def test_get_over_the_cap_is_too_large_not_a_nexus_fault(self):
        with mock.patch.object(nx, "MAX_GET_BYTES", 10):
            with Server(lambda m, p, b: (200, b"x" * 10)) as srv:
                self.assertEqual(srv.client().get("r", "p"), b"x" * 10)
            with Server(lambda m, p, b: (200, b"x" * 11)) as srv:
                with self.assertRaises(nx.TooLarge) as cm:
                    srv.client().get("r", "p")
        self.assertNotIsInstance(cm.exception, nx.NexusError)
        self.assertGreaterEqual(nx.MAX_GET_BYTES, 1 << 20)

    def test_download_to_a_full_disk_is_no_space_not_a_nexus_fault(self):
        class FullDisk:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def write(self, block):
                raise OSError(errno.ENOSPC, "No space left on device")

        dest = os.path.join(self.tmp, "out.bin")
        with mock.patch.object(nx, "open", create=True, return_value=FullDisk()):
            with Server(lambda m, p, b: (200, b"hello")) as srv:
                with self.assertRaises(OSError) as cm:
                    srv.client().download("r", "p", dest)
        self.assertNotIsInstance(cm.exception, nx.NexusError)
        self.assertTrue(str(cm.exception).startswith("NO_SPACE "))
        self.assertTrue(vet_drops._fault_line("drop-20261125-1", cm.exception).startswith(
            "ERROR NO_SPACE drop-20261125-1 cannot write"))

    def test_download_open_failure_other_than_full_disk_stays_a_nexus_error(self):
        with Server(lambda m, p, b: (200, b"hello")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().download("r", "p", os.path.join(self.tmp, "no-such-folder", "out.bin"))

    def test_download_error_leaves_no_file(self):
        dest = os.path.join(self.tmp, "out.bin")
        with Server(lambda m, p, b: (500, b"")) as srv:
            with self.assertRaises(nx.NexusError):
                srv.client().download("r", "p", dest)
        self.assertFalse(os.path.exists(dest))


if __name__ == "__main__":
    unittest.main()
