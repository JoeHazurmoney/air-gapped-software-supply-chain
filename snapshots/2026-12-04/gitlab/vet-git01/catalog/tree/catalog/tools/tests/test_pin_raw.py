"""Tests for pin_raw.py (story P1-F1-S9). Run: python -m unittest discover -s catalog/tools/tests

Nothing here reaches the network. `download` and `fetch_text` are replaced by fakes, and the two
tests of the real functions use an opener whose "network" is a stub.
"""
import difflib
import http.client
import io
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import urllib.response
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pin_raw  # noqa: E402

OLD_SHA = "a" * 64
NEW_SHA = "b" * 64
OLD_MD5 = "8cc2561d" + "0" * 24
NEW_MD5 = "1f3e9a77" + "1" * 24
NAME = "snort3-community-rules.tar.gz"
URL = "https://www.snort.org/downloads/community/" + NAME
MD5_URL = "https://www.snort.org/downloads/community/md5s"

ENTRY = f"""\
# Catalog entry (test).
id: snort-community-rules
description: "Snort 3 community rules"
ecosystem: raw
license: GPL-2.0-only
support_end: 2027-11-27
owner: supply-chain
size_bytes: 333578
notes: >-
  Talos updates these about twice a week.
source:
  url: {URL}
  latest_url_reason: "Talos serves only the latest rules at this URL."
  md5_list_url: {MD5_URL}
verification:
  method: sha256
  sha256: {OLD_SHA}
"""

# The only indented `sha256:` line sits inside the notes block. The real pin is in flow style.
BLOCK_SCALAR_ENTRY = ENTRY.replace(
    "notes: >-\n  Talos updates these about twice a week.\n",
    "notes: |\n  Talos updates these about twice a week.\n  sha256: not-the-pin\n",
).replace(
    f"verification:\n  method: sha256\n  sha256: {OLD_SHA}\n",
    f"verification: {{method: sha256, sha256: {OLD_SHA}}}\n",
)

MD5_LIST = f"{NEW_MD5}  {NAME}\n0123456789abcdef0123456789abcdef  other-file.tar.gz\n"


def fake_download(sha=NEW_SHA, md5=NEW_MD5, size=334001):
    calls = []

    def download(url, cap=pin_raw.MAX_BYTES):
        calls.append(url)
        return sha, md5, size

    download.calls = calls
    return download


def fake_fetch(text=MD5_LIST):
    calls = []

    def fetch_text(url, cap=1024 ** 2):
        calls.append(url)
        return text

    fetch_text.calls = calls
    return fetch_text


class PinCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def put(self, text=ENTRY, name="snort-community-rules"):
        path = os.path.join(self.dir.name, name + ".yaml")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.utime(path, ns=(10 ** 18, 10 ** 18))  # an old time, so a rewrite would show
        return path

    @staticmethod
    def snapshot(path):
        with open(path, "rb") as f:
            return f.read(), os.stat(path).st_mtime_ns

    def pin(self, entry_id="snort-community-rules", download=None, fetch_text=None):
        out = io.StringIO()
        rc = pin_raw.pin(entry_id, self.dir.name, download=download or fake_download(),
                         fetch_text=fetch_text or fake_fetch(), out=out)
        return rc, out.getvalue()


class GoodBumpTest(PinCase):
    def test_good_bump_changes_only_two_lines(self):
        path = self.put()
        dl, ft = fake_download(), fake_fetch()
        rc, out = self.pin(download=dl, fetch_text=ft)
        self.assertEqual(rc, 0)
        with open(path, encoding="utf-8", newline="") as f:
            new = f.read()
        diff = [d for d in difflib.unified_diff(ENTRY.splitlines(True), new.splitlines(True), n=0)
                if d[0] in "+-" and not d.startswith(("+++", "---"))]
        self.assertEqual(sorted(diff), sorted([
            "-size_bytes: 333578\n", "+size_bytes: 334001\n",
            f"-  sha256: {OLD_SHA}\n", f"+  sha256: {NEW_SHA}\n",
        ]))
        self.assertIn(f"sha256: {OLD_SHA} -> {NEW_SHA}", out)
        self.assertIn("size_bytes: 333578 -> 334001", out)
        self.assertEqual(dl.calls, [URL])
        self.assertEqual(ft.calls, [MD5_URL])

    def test_entry_without_an_md5_list_skips_the_check(self):
        text = ENTRY.replace(f"  md5_list_url: {MD5_URL}\n", "")
        path = self.put(text)
        ft = fake_fetch()
        rc, _ = self.pin(fetch_text=ft)
        self.assertEqual(rc, 0)
        self.assertEqual(ft.calls, [])
        with open(path, encoding="utf-8") as f:
            self.assertIn(NEW_SHA, f.read())

    def test_crlf_line_endings_and_trailing_comments_are_kept(self):
        text = ENTRY.replace(f"sha256: {OLD_SHA}", f"sha256: {OLD_SHA}  # pinned").replace("\n", "\r\n")
        path = self.put(text)
        self.pin()
        with open(path, "rb") as f:
            new = f.read().decode("utf-8")
        self.assertIn(f"  sha256: {NEW_SHA}  # pinned\r\n", new)
        self.assertIn("size_bytes: 334001\r\n", new)
        self.assertNotIn("\r\r", new)
        self.assertEqual(new.count("\r\n"), text.count("\r\n"))

    def test_same_values_write_the_same_bytes(self):
        path = self.put()
        before = self.snapshot(path)[0]
        self.pin(download=fake_download(sha=OLD_SHA, size=333578), fetch_text=fake_fetch(f"{NEW_MD5}  {NAME}\n"))
        self.assertEqual(self.snapshot(path)[0], before)


class FailureTest(PinCase):
    def scenarios(self):
        """(label, entry text, download, fetch_text, entry id) for every way a step can fail."""
        def boom(url, cap=pin_raw.MAX_BYTES):
            raise pin_raw.PinError("redirect to a non-https URL refused")

        return [
            ("md5 mismatch", ENTRY, fake_download(md5="f" * 32), fake_fetch(), "snort-community-rules"),
            ("missing md5 line", ENTRY, fake_download(), fake_fetch("0123456789abcdef0123456789abcdef  other.tar.gz\n"),
             "snort-community-rules"),
            ("two md5 lines", ENTRY, fake_download(), fake_fetch(MD5_LIST + MD5_LIST), "snort-community-rules"),
            ("no url", ENTRY.replace(f"  url: {URL}\n", ""), fake_download(), fake_fetch(), "snort-community-rules"),
            ("not raw", ENTRY.replace("ecosystem: raw", "ecosystem: rpm"), fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("not sha256 method", ENTRY.replace("method: sha256", "method: gpg"), fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("several sha256 lines", ENTRY + f"  sha256: {OLD_SHA}\n", fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("no size_bytes line", ENTRY.replace("size_bytes: 333578\n", ""), fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("several size_bytes lines", ENTRY + "size_bytes: 1\n", fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("download fails", ENTRY, boom, fake_fetch(), "snort-community-rules"),
            ("md5 list fetch fails", ENTRY, fake_download(), _raiser(), "snort-community-rules"),
            ("sha256 line inside a block scalar", BLOCK_SCALAR_ENTRY, fake_download(), fake_fetch(),
             "snort-community-rules"),
            ("not yaml", "id: [unclosed\n", fake_download(), fake_fetch(), "snort-community-rules"),
            ("bad id", ENTRY, fake_download(), fake_fetch(), "../snort-community-rules"),
            ("unknown id", ENTRY, fake_download(), fake_fetch(), "no-such-entry"),
        ]

    def test_bad_id_stops(self):
        self.put()
        dl = fake_download()
        with self.assertRaisesRegex(pin_raw.PinError, "not a catalog entry id"):
            self.pin("../snort-community-rules", download=dl)
        self.assertEqual(dl.calls, [])

    def test_md5_mismatch_stops(self):
        self.put()
        with self.assertRaisesRegex(pin_raw.PinError, "MD5"):
            self.pin(download=fake_download(md5="f" * 32))

    def test_missing_md5_line_stops(self):
        self.put()
        with self.assertRaisesRegex(pin_raw.PinError, NAME):
            self.pin(fetch_text=fake_fetch("0123456789abcdef0123456789abcdef  other.tar.gz\n"))

    def test_two_md5_lines_for_one_name_stops(self):
        self.put()
        with self.assertRaises(pin_raw.PinError):
            self.pin(fetch_text=fake_fetch(MD5_LIST + MD5_LIST))

    def test_entry_without_url_stops(self):
        self.put(ENTRY.replace(f"  url: {URL}\n", ""))
        dl = fake_download()
        with self.assertRaisesRegex(pin_raw.PinError, "url"):
            self.pin(download=dl)
        self.assertEqual(dl.calls, [])

    def test_non_raw_entry_stops(self):
        self.put(ENTRY.replace("ecosystem: raw", "ecosystem: rpm"))
        dl = fake_download()
        with self.assertRaisesRegex(pin_raw.PinError, "raw"):
            self.pin(download=dl)
        self.assertEqual(dl.calls, [])

    def test_unknown_id_stops(self):
        with self.assertRaisesRegex(pin_raw.PinError, "no-such-entry"):
            self.pin("no-such-entry")

    def test_several_sha256_lines_stops(self):
        self.put(ENTRY + f"  sha256: {OLD_SHA}\n")
        dl = fake_download()
        with self.assertRaisesRegex(pin_raw.PinError, "sha256"):
            self.pin(download=dl)
        self.assertEqual(dl.calls, [])

    def test_no_size_bytes_line_stops_before_the_download(self):
        self.put(ENTRY.replace("size_bytes: 333578\n", ""))
        dl = fake_download()
        with self.assertRaisesRegex(pin_raw.PinError, "size_bytes"):
            self.pin(download=dl)
        self.assertEqual(dl.calls, [])

    def test_sha256_line_in_a_block_scalar_is_not_the_pin(self):
        self.put(BLOCK_SCALAR_ENTRY)
        with self.assertRaisesRegex(pin_raw.PinError, "verification.sha256"):
            self.pin()

    def test_failed_step_leaves_the_entry_byte_identical(self):
        for label, text, dl, ft, entry_id in self.scenarios():
            if entry_id != "snort-community-rules":
                continue
            with self.subTest(label), tempfile.TemporaryDirectory() as d:
                self.dir = tempfile.TemporaryDirectory(dir=d)
                path = self.put(text)
                before = self.snapshot(path)
                with self.assertRaises(pin_raw.PinError):
                    self.pin(entry_id, download=dl, fetch_text=ft)
                self.assertEqual(self.snapshot(path), before)
                self.assertEqual(os.listdir(self.dir.name), ["snort-community-rules.yaml"])


def _raiser():
    def fetch_text(url, cap=1024 ** 2):
        raise pin_raw.PinError("could not fetch the MD5 list")
    return fetch_text


class WriteTest(PinCase):
    def test_write_goes_through_a_temp_file_and_replace(self):
        path = self.put()
        real = os.replace
        seen = []

        def spy(src, dst):
            seen.append((os.path.dirname(src), os.path.basename(src) != os.path.basename(dst)))
            return real(src, dst)

        with mock.patch.object(pin_raw.os, "replace", spy):
            self.pin()
        self.assertEqual(seen, [(os.path.dirname(path), True)])
        self.assertEqual(os.listdir(self.dir.name), ["snort-community-rules.yaml"])
        with open(path, encoding="utf-8") as f:
            self.assertIn(NEW_SHA, f.read())

    def test_a_failed_replace_leaves_the_entry_and_no_temp_file(self):
        path = self.put()
        before = self.snapshot(path)
        with mock.patch.object(pin_raw.os, "replace", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(pin_raw.PinError):
                self.pin()
        self.assertEqual(self.snapshot(path), before)
        self.assertEqual(os.listdir(self.dir.name), ["snort-community-rules.yaml"])

    def test_a_failed_temp_write_leaves_the_entry_and_no_temp_file(self):
        path = self.put()
        before = self.snapshot(path)
        with mock.patch.object(pin_raw.os, "fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaisesRegex(pin_raw.PinError, "No space"):
                self.pin()
        self.assertEqual(self.snapshot(path), before)
        self.assertEqual(os.listdir(self.dir.name), ["snort-community-rules.yaml"])


class RewriteTest(unittest.TestCase):
    def test_returns_the_old_values(self):
        new, old = pin_raw.rewrite(ENTRY, NEW_SHA, 5)
        self.assertEqual(old, {"sha256": OLD_SHA, "size_bytes": "333578"})
        self.assertIn(f"  sha256: {NEW_SHA}\n", new)
        self.assertIn("\nsize_bytes: 5\n", new)

    def test_zero_or_several_lines_raise(self):
        for text in (ENTRY.replace(f"  sha256: {OLD_SHA}\n", ""),
                     ENTRY + f"  sha256: {OLD_SHA}\n",
                     ENTRY.replace("size_bytes: 333578\n", ""),
                     ENTRY + "size_bytes: 7\n"):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.rewrite(text, NEW_SHA, 5)

    def test_a_nested_size_bytes_is_not_the_entry_size(self):
        text = ENTRY + "extra:\n  size_bytes: 9\n"
        new, _ = pin_raw.rewrite(text, NEW_SHA, 5)
        self.assertIn("  size_bytes: 9\n", new)


class Md5LineTest(unittest.TestCase):
    def test_md5_line_reads_the_vendor_format(self):
        text = f"  8cc2561d{'0' * 24} snort3-community-rules.tar.gz\n"
        self.assertEqual(pin_raw.md5_line(text, NAME), "8cc2561d" + "0" * 24)

    def test_other_names_and_a_missing_name(self):
        self.assertIsNone(pin_raw.md5_line(MD5_LIST, "nothing.tar.gz"))
        self.assertEqual(pin_raw.md5_line(MD5_LIST, "other-file.tar.gz"), "0123456789abcdef0123456789abcdef")

    def test_two_lines_for_one_name_raise(self):
        with self.assertRaises(pin_raw.PinError):
            pin_raw.md5_line(MD5_LIST + MD5_LIST, NAME)

    def test_upper_case_hex_is_lowered(self):
        self.assertEqual(pin_raw.md5_line("ABCDEF0123456789ABCDEF0123456789  x\n", "x"),
                         "abcdef0123456789abcdef0123456789")

    def test_a_line_that_is_not_an_md5_raises(self):
        with self.assertRaises(pin_raw.PinError):
            pin_raw.md5_line("not-a-hash  x\n", "x")


class _FakeHttps(urllib.request.HTTPSHandler):
    """Stands in for the network: serves `routes` {url: (code, headers, body)}."""

    def __init__(self, routes):
        super().__init__()
        self.routes = routes
        self.seen = []

    def https_open(self, req):
        self.seen.append(req.full_url)
        code, headers, body = self.routes[req.full_url]
        msg = http.client.HTTPMessage()
        for key, value in headers.items():
            msg[key] = value
        headers = msg
        fp = io.BytesIO(body) if isinstance(body, bytes) else body
        resp = urllib.response.addinfourl(fp, headers, req.full_url, code=code)
        resp.msg = "stub"
        return resp


class _DropsMidBody:
    """A body that sends `first` and then fails the way a closed chunked stream does."""

    def __init__(self, first):
        self.first = first
        self.closed = False

    def read(self, amt=-1):
        if self.first is None:
            raise http.client.IncompleteRead(b"", 5)
        data, self.first = self.first, None
        return data

    def close(self):
        pass


def opener_for(routes):
    fake = _FakeHttps(routes)
    return fake, (lambda: urllib.request.build_opener(pin_raw._HttpsRedirects, fake))


class RealFetchTest(unittest.TestCase):
    def test_download_hashes_while_streaming(self):
        import hashlib
        body = b"rules\n" * 1000
        fake, make = opener_for({URL: (200, {}, body)})
        with mock.patch.object(pin_raw, "_opener", make):
            sha, md5, size = pin_raw.download(URL, cap=len(body))
        self.assertEqual(sha, hashlib.sha256(body).hexdigest())
        self.assertEqual(md5, hashlib.md5(body).hexdigest())
        self.assertEqual(size, len(body))

    def test_redirect_to_http_is_refused(self):
        fake, make = opener_for({URL: (302, {"Location": "http://evil.example/x.tar.gz"}, b"")})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaisesRegex(pin_raw.PinError, "non-https"):
                pin_raw.download(URL, cap=100)
            with self.assertRaisesRegex(pin_raw.PinError, "non-https"):
                pin_raw.fetch_text(URL)
        self.assertEqual(fake.seen, [URL, URL])  # the http target was never requested

    def test_redirect_to_https_is_followed(self):
        other = "https://cdn.snort.org/x.tar.gz"
        fake, make = opener_for({URL: (302, {"Location": other}, b""), other: (200, {}, b"abc")})
        with mock.patch.object(pin_raw, "_opener", make):
            sha, md5, size = pin_raw.download(URL, cap=100)
        self.assertEqual(size, 3)
        self.assertEqual(fake.seen, [URL, other])

    def test_over_the_cap_stops(self):
        cap = 50
        fake, make = opener_for({URL: (200, {}, b"x" * (cap + 1))})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaisesRegex(pin_raw.PinError, "more than"):
                pin_raw.download(URL, cap=cap)
        fake, make = opener_for({URL: (200, {}, b"x" * cap)})
        with mock.patch.object(pin_raw, "_opener", make):
            self.assertEqual(pin_raw.download(URL, cap=cap)[2], cap)

    def test_a_body_shorter_than_its_content_length_stops(self):
        fake, make = opener_for({URL: (200, {"Content-Length": "100"}, b"x" * 10)})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaisesRegex(pin_raw.PinError, "10 of 100"):
                pin_raw.download(URL, cap=1000)
            with self.assertRaises(pin_raw.PinError):
                pin_raw.fetch_text(URL)

    def test_a_body_that_matches_its_content_length_passes(self):
        fake, make = opener_for({URL: (200, {"Content-Length": "10"}, b"x" * 10)})
        with mock.patch.object(pin_raw, "_opener", make):
            self.assertEqual(pin_raw.download(URL, cap=1000)[2], 10)

    def test_incomplete_read_becomes_pin_error(self):
        fake, make = opener_for({URL: (200, {}, _DropsMidBody(b"abc"))})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.download(URL, cap=1000)
            fake.routes[URL] = (200, {}, _DropsMidBody(b"abc"))
            with self.assertRaises(pin_raw.PinError):
                pin_raw.fetch_text(URL)

    def test_a_dropped_connection_while_opening_becomes_pin_error(self):
        make = lambda: mock.Mock(open=mock.Mock(side_effect=http.client.BadStatusLine("")))  # noqa: E731
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.download(URL, cap=10)

    def test_plain_http_url_is_refused_before_any_request(self):
        fake, make = opener_for({})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.download("http://www.snort.org/x", cap=10)
            with self.assertRaises(pin_raw.PinError):
                pin_raw.fetch_text("http://www.snort.org/md5s")
        self.assertEqual(fake.seen, [])

    def test_fetch_text_decodes_utf8_and_has_a_cap(self):
        fake, make = opener_for({MD5_URL: (200, {}, "café\n".encode("utf-8"))})
        with mock.patch.object(pin_raw, "_opener", make):
            self.assertEqual(pin_raw.fetch_text(MD5_URL), "café\n")
            with self.assertRaisesRegex(pin_raw.PinError, "more than"):
                pin_raw.fetch_text(MD5_URL, cap=3)

    def test_fetch_text_refuses_bytes_that_are_not_utf8(self):
        fake, make = opener_for({MD5_URL: (200, {}, b"\xff\xfe")})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.fetch_text(MD5_URL)

    def test_http_error_becomes_pin_error(self):
        fake, make = opener_for({URL: (404, {}, b"")})
        with mock.patch.object(pin_raw, "_opener", make):
            with self.assertRaises(pin_raw.PinError):
                pin_raw.download(URL, cap=10)


class MainTest(PinCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = pin_raw.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_failure_prints_one_error_line_and_exits_1(self):
        self.put()
        rc, out, err = self.run_main(["no-such-entry", "--entries", self.dir.name])
        self.assertEqual(rc, 1)
        self.assertEqual(len((out + err).strip().splitlines()), 1)
        self.assertTrue((out + err).startswith("ERROR "))

    def test_success_exits_0(self):
        self.put()
        with mock.patch.object(pin_raw, "download", fake_download()), \
                mock.patch.object(pin_raw, "fetch_text", fake_fetch()):
            rc, out, _ = self.run_main(["snort-community-rules", "--entries", self.dir.name])
        self.assertEqual(rc, 0)
        self.assertIn("sha256:", out)

    def test_the_helper_never_runs_git(self):
        with open(pin_raw.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("subprocess", src)


if __name__ == "__main__":
    unittest.main()
