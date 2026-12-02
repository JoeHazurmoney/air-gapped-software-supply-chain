import contextlib
import http.client
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import intake_logger as il  # noqa: E402

# A real line from caddy-intake, trimmed to the fields the logger reads
CADDY = {
    "level": "info", "ts": 1795479046.574959, "logger": "http.log.access.log0",
    "msg": "handled request",
    "request": {"remote_ip": "10.77.0.120", "method": "PUT", "host": "10.77.0.131:8443",
                "uri": "/repository/intake-raw/drop-20261124-79/SHA256SUMS"},
    "user_id": "dmz-intake", "status": 201,
}


def line(uri="/repository/intake-raw/drop-20261124-79/SHA256SUMS", status=201, ts=1795479046.5):
    d = json.loads(json.dumps(CADDY))
    d["request"]["uri"] = uri
    d["status"] = status
    d["ts"] = ts
    return json.dumps(d)


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


class ParseTests(unittest.TestCase):
    def test_parse_line(self):
        e = il.parse_line(json.dumps(CADDY))
        self.assertEqual(e["ip"], "10.77.0.120")
        self.assertEqual(e["method"], "PUT")
        self.assertEqual(e["uri"], "/repository/intake-raw/drop-20261124-79/SHA256SUMS")
        self.assertEqual(e["status"], 201)
        self.assertRegex(e["ts"], r"^2026-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
        self.assertIsNone(il.parse_line("not json"))
        self.assertIsNone(il.parse_line("{}"))
        self.assertIsNone(il.parse_line("[1]"))
        bad = json.loads(json.dumps(CADDY))
        del bad["request"]["remote_ip"]
        self.assertIsNone(il.parse_line(json.dumps(bad)))

    def test_drop_of(self):
        self.assertEqual(il.drop_of("/repository/intake-raw/drop-20261124-79/content/raw/p/a+b"),
                         ("drop-20261124-79", "content/raw/p/a+b"))
        self.assertEqual(il.drop_of("/repository/intake-raw/stray.bin"), ("stray.bin", ""))
        self.assertIsNone(il.drop_of("/repository/other/x"))
        self.assertIsNone(il.drop_of("/service/rest/v1/status"))
        self.assertIsNone(il.drop_of("/repository/intake-raw/../x"))
        for ok in ("drop-20261124-79", "checks", "a+b", "a~b", "a^b"):
            self.assertEqual(il.drop_of("/repository/intake-raw/" + ok + "/f"), (ok, "f"), ok)
        for bad in ("%2e%2e", "..", ".hidden", "a%5ct4", "a\\t4", "ok%0d%0a",
                    "a%2f..%2f..%2fquarantine-raw", "x?y", "a" * 121):
            self.assertIsNone(il.drop_of("/repository/intake-raw/" + bad + "/f"), bad)
            self.assertIsNone(il.drop_of("/repository/intake-raw/" + bad), bad)
        self.assertEqual(il.drop_of("/repository/intake-raw/" + "a" * 120), ("a" * 120, ""))
        self.assertIsNone(il.drop_of("/repository/intake-raw/"))


class ReadNewTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = self._t.name
        self.addCleanup(self._t.cleanup)

    def test_read_new_from_start_and_resume(self):
        append(os.path.join(self.d, "access-2026-11-23T00-00-00.000.log"), "r1\nr2\n")
        append(os.path.join(self.d, "access.log"), "a1\na2\n")
        lines, state = il.read_new(self.d, {})
        self.assertEqual(lines, ["r1", "r2", "a1", "a2"])
        append(os.path.join(self.d, "access.log"), "a3\n")
        lines, state = il.read_new(self.d, state)
        self.assertEqual(lines, ["a3"])
        lines, state = il.read_new(self.d, state)
        self.assertEqual(lines, [])

    def test_unicode_separators_in_a_header_do_not_split_a_line(self):
        entries = []
        for sep in ("\u0085", " ", "\x0b", "\x1c"):
            d = json.loads(line())
            d["request"]["headers"] = {"User-Agent": ["evil" + sep + "agent"]}
            entries.append(json.dumps(d, ensure_ascii=False))  # Caddy writes these raw
        for name in ("access-2026-11-23T00-00-00.000.log", "access.log"):
            with open(os.path.join(self.d, name), "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(entries) + "\n")
        lines, _state = il.read_new(self.d, {})
        self.assertEqual(len(lines), 8)
        self.assertEqual(len([e for e in map(il.parse_line, lines) if e]), 8)

    def test_partial_line_waits(self):
        p = os.path.join(self.d, "access.log")
        append(p, "a1\na2-par")
        lines, state = il.read_new(self.d, {})
        self.assertEqual(lines, ["a1"])
        append(p, "tial\n")
        lines, state = il.read_new(self.d, state)
        self.assertEqual(lines, ["a2-partial"])

    def test_read_new_after_roll(self):
        p = os.path.join(self.d, "access.log")
        append(p, "a1\n")
        lines, state = il.read_new(self.d, {})
        self.assertEqual(lines, ["a1"])
        append(p, "a2\n")
        os.rename(p, os.path.join(self.d, "access-2026-11-23T01-00-00.000.log"))
        append(p, "b1\n")
        lines, state = il.read_new(self.d, state)
        self.assertEqual(lines, ["a2", "b1"])
        lines, state = il.read_new(self.d, state)
        self.assertEqual(lines, [])

    def test_two_rolls_between_runs(self):
        p = os.path.join(self.d, "access.log")
        append(p, "a1\n")
        _, state = il.read_new(self.d, {})
        append(p, "a2\n")
        os.rename(p, os.path.join(self.d, "access-2026-11-23T01-00-00.000.log"))
        append(p, "b1\n")
        os.rename(p, os.path.join(self.d, "access-2026-11-23T02-00-00.000.log"))
        append(p, "c1\n")
        lines, _ = il.read_new(self.d, state)
        self.assertEqual(lines, ["a2", "b1", "c1"])

    # Windows can't rename a file that is open; the logger runs on Linux
    @unittest.skipIf(os.name == "nt", "needs rename of an open file (POSIX)")
    def test_roll_while_reading_loses_and_duplicates_nothing(self):
        p = os.path.join(self.d, "access.log")
        append(p, "a1\n")
        _, state = il.read_new(self.d, {})
        append(p, "a2\n")
        real_glob = il.glob.glob

        def roll_then_glob(pattern):
            # Caddy rolls right after we opened access.log
            rolled = os.path.join(self.d, "access-2026-11-23T01-00-00.000.log")
            if not os.path.exists(rolled):
                os.rename(p, rolled)
                append(p, "b1\n")
            return real_glob(pattern)

        il.glob.glob = roll_then_glob
        try:
            first, state = il.read_new(self.d, state)
        finally:
            il.glob.glob = real_glob
        second, state = il.read_new(self.d, state)
        self.assertEqual(first + second, ["a2", "b1"])
        self.assertEqual(il.read_new(self.d, state)[0], [])

    def test_empty_dir(self):
        lines, state = il.read_new(self.d, {})
        self.assertEqual((lines, state), ([], {}))


class SummaryTests(unittest.TestCase):
    def test_summaries_merge(self):
        old = {"drop-1": {"name": "drop-1", "updated": "2026-11-24T00:00:02.000Z", "requests": [
            {"ts": "2026-11-24T00:00:01.000Z", "ip": "1.1.1.1", "method": "PUT", "path": "a", "status": 201},
            {"ts": "2026-11-24T00:00:02.000Z", "ip": "1.1.1.1", "method": "PUT", "path": "b", "status": 201}]}}
        entries = [
            {"ts": "2026-11-24T00:00:03.000Z", "ip": "1.1.1.1", "method": "PUT",
             "uri": "/repository/intake-raw/drop-1/c", "status": 201},
            {"ts": "2026-11-24T00:00:04.000Z", "ip": "1.1.1.1", "method": "GET",
             "uri": "/repository/other/x", "status": 403},
        ]
        out = il.summaries(entries, old)
        self.assertEqual(list(out), ["drop-1"])
        self.assertEqual(len(out["drop-1"]["requests"]), 3)
        self.assertEqual(out["drop-1"]["requests"][2]["path"], "c")
        self.assertEqual(out["drop-1"]["updated"], "2026-11-24T00:00:03.000Z")
        self.assertEqual(len(old["drop-1"]["requests"]), 2)  # input untouched

    def test_summaries_new_name(self):
        out = il.summaries([{"ts": "T", "ip": "i", "method": "PUT",
                             "uri": "/repository/intake-raw/stray.bin", "status": 201}], {})
        self.assertEqual(out["stray.bin"]["name"], "stray.bin")
        self.assertEqual(out["stray.bin"]["requests"][0]["path"], "")


class FakeNexus:
    def __init__(self, status):
        self.status = status
        self.puts = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_PUT(self):
                n = int(self.headers.get("Content-Length", 0))
                outer.puts.append((self.path, self.rfile.read(n), self.headers.get("Authorization")))
                self.send_response(outer.status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def connect(self, host, port, ca):
        return http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class MainTests(unittest.TestCase):
    SECRET = "s3cr3t-Passw0rd-xyz"

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        d = self._t.name
        self.logdir = os.path.join(d, "log")
        os.mkdir(self.logdir)
        append(os.path.join(self.logdir, "access.log"),
               line() + "\n" + line("/repository/intake-raw/stray.bin") + "\n")
        self.state = os.path.join(d, "state", "state.json")
        os.mkdir(os.path.dirname(self.state))
        with open(self.state, "w") as f:
            f.write("{}")
        self.pw = os.path.join(d, "pw")
        with open(self.pw, "w") as f:
            f.write(self.SECRET + "\n")
        self.argv = ["--log-dir", self.logdir, "--state", self.state, "--nexus-url", "https://10.0.0.1",
                     "--ca", "unused.crt", "--user", "intake-logger", "--password-file", self.pw]

    def run_main(self, status):
        srv = FakeNexus(status)
        self.addCleanup(srv.close)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = il.main(self.argv, connect=srv.connect)
        return rc, out.getvalue(), err.getvalue(), srv

    def test_main_keeps_state_on_failed_put(self):
        rc, out, err, srv = self.run_main(500)
        self.assertEqual(rc, 1)
        with open(self.state) as f:
            self.assertEqual(f.read(), "{}")

    def test_refused_names_are_skipped_and_counted(self):
        p = os.path.join(self.logdir, "access.log")
        with open(p, "w") as f:
            f.write(line() + "\n"
                    + line("/repository/intake-raw/a%2f..%2f..%2fquarantine-raw", status=403) + "\n")
        rc, out, err, srv = self.run_main(201)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([p for p, _, _ in srv.puts], ["/repository/intake-log/drop-20261124-79.json"])
        self.assertIn("SKIP 1 requests with names the gateway refuses", out)
        self.assertNotIn("quarantine-raw", out + err)

    def test_failed_save_then_rerun_has_no_duplicates(self):
        real = il.os.replace

        def boom(*a, **k):
            raise OSError("disk full")

        il.os.replace = boom
        try:
            with self.assertRaises(OSError):
                self.run_main(201)
        finally:
            il.os.replace = real
        with open(self.state) as f:
            self.assertEqual(f.read(), "{}")  # nothing half-saved
        rc, out, err, srv = self.run_main(201)
        self.assertEqual(rc, 0)
        for _, body, _ in srv.puts:
            self.assertEqual(len(json.loads(body)["requests"]), 1)
        with open(self.state) as f:
            s = json.load(f)["summaries"]
        self.assertEqual(len(s["drop-20261124-79"]["requests"]), 1)

    def test_main_never_prints_password(self):
        rc, out, err, srv = self.run_main(401)
        self.assertEqual(rc, 1)
        self.assertNotIn(self.SECRET, out + err)
        self.assertTrue(srv.puts)  # it did try, with the password in the header only

    def test_main_success_saves_state_and_summaries_then_accumulates(self):
        rc, out, err, srv = self.run_main(201)
        self.assertEqual(rc, 0, out + err)
        paths = sorted(p for p, _, _ in srv.puts)
        self.assertEqual(paths, ["/repository/intake-log/drop-20261124-79.json",
                                 "/repository/intake-log/stray.bin.json"])
        self.assertTrue(srv.puts[0][2].startswith("Basic "))
        with open(self.state) as f:
            self.assertEqual(len(json.load(f)["summaries"]["drop-20261124-79"]["requests"]), 1)
        # a second run with one more line PUTs the merged summary (2 requests)
        append(os.path.join(self.logdir, "access.log"),
               line("/repository/intake-raw/drop-20261124-79/x") + "\n")
        rc, out, err, srv2 = self.run_main(201)
        self.assertEqual(rc, 0)
        self.assertEqual(len(srv2.puts), 1)
        self.assertEqual(len(json.loads(srv2.puts[0][1])["requests"]), 2)
        # a third run has nothing to do
        rc, out, err, srv3 = self.run_main(201)
        self.assertEqual((rc, srv3.puts), (0, []))


if __name__ == "__main__":
    unittest.main()
