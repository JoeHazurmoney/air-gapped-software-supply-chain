"""Tests for bin/acquire_raw.py (story P1-F2-S4).

    python3 -m unittest discover -s tests -v       # in the acquire project (the pipeline's unit-tests job)

A fake stands in for the network, cosign, gpg, cvdupdate and sigtool, serving
files built here, so the hashing and parsing code runs on real bytes, including
tampered ones. Each way a file can be wrong has a test that must fail with its
ERROR code. Where gpg is installed, a few tests use the real thing against a
throwaway key. The records are also checked against
catalog/schema/acquisition-record.schema.json when that file and jsonschema are
present.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import acquire_raw as ar  # noqa: E402
import drop  # noqa: E402
import ledger  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None

COMMIT = "0123456789abcdef0123456789abcdef01234567"
FPR = "EE6D2F6A5F0A1C37B1D5E9A4A1B2C3D4C2A1E572"
SUBFPR = "0123456789ABCDEF0123456789ABCDEF0A0B0C0D"
OTHER_FPR = "AAAA2F6A5F0A1C37B1D5E9A4A1B2C3D4C2A1FFFF"
KEY_URL = "https://vendor.example.com/key.txt"
KEY_FILE = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfake\n-----END PGP PUBLIC KEY BLOCK-----\n"
BASE = "https://github.com/acme/tool/releases/download/v1.0.0/"
NAME = "tool_1.0.0_linux_amd64.tar.gz"
URL, SUMS = BASE + NAME, BASE + "tool_1.0.0_checksums.txt"
BUNDLE = SUMS + ".sigstore.json"
SIGNED = SUMS + ".gpg"
IDENTITY = "https://github.com/acme/tool/.github/workflows/release.yaml@refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"
ARCHIVE = b"the release archive" * 50
LISTING_URL = "https://grype.example.com/databases/v6/latest.json"
DB_PATH = "vulnerability-db_v6.1.10_2026-11-22T00:23:04Z_1795328399.tar.zst"
DB_BYTES = b"zstd database bytes" * 40


def hexsha(data):
    return hashlib.sha256(data).hexdigest()


def sums_text(pin, name=NAME, extra=()):
    return "".join(f"{h}  {n}\n" for h, n in [(hexsha(b"x"), "other.tar.gz"), (pin, name), *extra]).encode()


def listing(fprs=(FPR,), subs=(SUBFPR,)):
    """gpg --show-keys --with-colons output."""
    lines = []
    for f in fprs:
        lines += [f"pub:-:4096:1:{f[-16:]}:1700000000:::-:::scESC:::::::", f"fpr:::::::::{f}:", "uid:-::::1700000000::AAAA::Example::"]
    for f in subs:
        lines += [f"sub:-:4096:1:{f[-16:]}:1700000000::::::e::::::", f"fpr:::::::::{f}:"]
    return "\n".join(lines) + "\n"


def status(*lines):
    return "".join(f"[GNUPG:] {l}\n" for l in lines)


GOOD_STATUS = status("NEWSIG", f"KEY_CONSIDERED {FPR} 0", f"GOODSIG {FPR[-16:]} Example",
                     f"VALIDSIG {SUBFPR} 2026-11-05 1793000000 0 4 0 1 10 00 {FPR}", "TRUST_UNDEFINED 0 pgp")
OTHER_PRIMARY_STATUS = status("NEWSIG", f"GOODSIG {OTHER_FPR[-16:]} Other",
                              f"VALIDSIG {OTHER_FPR} 2026-11-05 1793000000 0 4 0 1 10 00 {OTHER_FPR}")
BAD_STATUS = status("NEWSIG", f"BADSIG {FPR[-16:]} Example")
NO_KEY_STATUS = status("NEWSIG", f"ERRSIG {OTHER_FPR[-16:]} 1 10 00 1793000000 9 {OTHER_FPR}", f"NO_PUBKEY {OTHER_FPR[-16:]}")

GOOD_INFO = """File: {name}
Build time: 22 Nov 2026 06:27 +0000
Version: {version}
Signatures: 1234
Functionality level: 90
Builder: svc.clamav-publisher
MD5: 0123
Digital signature: abcd
Verification OK.
"""


class FakeTools:
    """The network, cosign, gpg, cvdupdate and sigtool. Attributes break one thing."""

    def __init__(self):
        self.urls = {}                 # url -> bytes; anything else is a 404
        self.fetched = []
        self.cosign = (0, "Verified OK\n")
        self.cosign_calls = []
        self.listing = listing()
        self.status = GOOD_STATUS
        self.signed_content = None     # what gpg_decrypt writes
        self.imports = []
        self.cvd_fail = False
        self.cvd_files = {}            # name -> bytes cvd update writes
        self.cvd_calls = []
        self.sigtool = {}              # name -> (rc, stdout, stderr)

    def cosign_version(self):
        return "3.1.4"

    def gpg_version(self):
        return "2.4.7"

    def cvd_version(self):
        return "1.2.0"

    def sigtool_version(self):
        return "1.4.6"

    def fetch(self, url, max_bytes):
        self.fetched.append(url)
        if url not in self.urls:
            raise ar.AcquireError("FETCH_FAILED", f"{url}: HTTP 404")
        if len(self.urls[url]) > max_bytes:
            raise ar.AcquireError("FETCH_FAILED", f"{url}: more than {max_bytes} bytes")
        return self.urls[url]

    def fetch_file(self, url, dest, max_bytes):
        self.fetched.append(url)
        if url not in self.urls:
            raise ar.AcquireError("FETCH_FAILED", f"{url}: HTTP 404")
        data = self.urls[url]
        if len(data) > max_bytes:
            raise ar.AcquireError("FETCH_FAILED", f"{url}: more than {max_bytes} bytes")
        with open(dest, "wb") as f:
            f.write(data)
        return ar.sha256_bytes(data), len(data)

    def cosign_verify_blob(self, bundle, identity, issuer, blob):
        with open(blob, "rb") as f:
            self.cosign_calls.append((os.path.basename(bundle), identity, issuer, os.path.basename(blob), f.read()))
        return self.cosign

    def show_keys(self, home, keyfile):
        return self.listing

    def gpg_import(self, home, keyfile):
        self.imports.append(home)

    def gpg_decrypt(self, home, signed, out):
        if self.signed_content is not None:
            with open(out, "wb") as f:
                f.write(self.signed_content)
        return self.status

    def cvd_update(self, config, dbdir, logdir):
        self.cvd_calls.append((config, dbdir, logdir))
        if self.cvd_fail:
            raise ar.AcquireError("FETCH_FAILED", "cvd exited 1: no route")
        for name, data in self.cvd_files.items():
            with open(os.path.join(dbdir, name), "wb") as f:
                f.write(data)

    def sigtool_info(self, path):
        name = os.path.basename(path)
        if name in self.sigtool:
            return self.sigtool[name]
        return 0, GOOD_INFO.format(name=name, version=28191), ""


def file_entry(id_="example-tool", **kw):
    e = {"id": id_, "ecosystem": "raw", "source": {"url": URL}, "verification": {"method": "sha256", "sha256": hexsha(ARCHIVE)}}
    for k, v in kw.items():
        (e["verification"] if k in ("identity", "issuer", "gpg_fingerprint", "gpg_key_url", "sha256", "method") else e["source"])[k] = v
    return e


def bundle_entry(**kw):
    return file_entry(**dict(dict(checksums_url=SUMS, checksums_bundle_url=BUNDLE, identity=IDENTITY, issuer=ISSUER), **kw))


def signed_entry(**kw):
    return file_entry(**dict(dict(checksums_url=SUMS, checksums_signed_url=SIGNED, gpg_fingerprint=FPR, gpg_key_url=KEY_URL), **kw))


def clamav_entry(files=("main.cvd", "daily.cvd", "bytecode.cvd")):
    return {"id": "example-clamav", "ecosystem": "raw",
            "source": {"feed": "clamav-cvd", "files": list(files), "tool": "cvdupdate 1.2.0", "feed_reason": "a daily-changing feed"},
            "verification": {"method": "vendor-signature", "description": "sigtool"}}


def grype_db_entry():
    return {"id": "example-grype-db", "ecosystem": "raw",
            "source": {"feed": "grype-db-v6", "listing_url": LISTING_URL, "tool": "grype's listing", "feed_reason": "rebuilt daily"},
            "verification": {"method": "listing", "description": "unsigned listing"}}


def db_listing(**kw):
    doc = {"status": "active", "schemaVersion": "v6.1.10", "built": "2026-11-22T06:19:59Z", "path": DB_PATH,
           "checksum": "sha256:" + hexsha(DB_BYTES)}
    doc.update(kw)
    return json.dumps(doc).encode()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tools = FakeTools()
        t = self.tools
        t.urls[URL] = ARCHIVE
        t.urls[SUMS] = sums_text(hexsha(ARCHIVE))
        t.urls[BUNDLE] = b'{"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json"}'
        t.urls[SIGNED] = b"binary openpgp message"
        t.urls[KEY_URL] = KEY_FILE
        t.signed_content = t.urls[SUMS]
        t.urls[LISTING_URL] = db_listing()
        t.urls[LISTING_URL.rsplit("/", 1)[0] + "/" + DB_PATH] = DB_BYTES
        t.cvd_files = {n: n.encode() * 100 for n in ("main.cvd", "daily.cvd", "bytecode.cvd", "main.cld", "dns.txt")}
        self.work = os.path.join(self.tmp.name, "work")
        self.records = os.path.join(self.tmp.name, "records")

    def acquire(self, e):
        return ar.acquire_entry(self.tools, e, self.work, COMMIT, {})

    def assertFails(self, code, e):
        with self.assertRaises(ar.AcquireError) as cm:
            self.acquire(e)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return cm.exception

    def assertValid(self, rec):
        if jsonschema is None or not os.path.exists(SCHEMA):
            return
        with open(SCHEMA, encoding="utf-8") as f:
            errors = list(jsonschema.Draft202012Validator(json.load(f)).iter_errors(rec))
        self.assertEqual([e.message for e in errors], [])

    def recs(self, out):
        for _, r, _local in out.records:
            self.assertValid(r)
        return {n: r for n, r, _local in out.records}


class Pure(unittest.TestCase):
    def test_checksum_for_both_formats_and_crlf(self):
        pin = "a" * 64
        self.assertEqual(ar.checksum_for(f"{pin}  f.tar.gz\n", "f.tar.gz"), pin)
        self.assertEqual(ar.checksum_for(f"{pin.upper()} *f.tar.gz\r\n", "f.tar.gz"), pin)

    def test_checksum_for_needs_exactly_one_line_for_the_exact_name(self):
        pin = "a" * 64
        for text in ("", f"{pin}  g.tar.gz\n", f"{pin}  xf.tar.gz\n", f"{pin}  f.tar.gz.sig\n", f"{pin}  f.tar.gz\n{'b' * 64}  f.tar.gz\n"):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.checksum_for(text, "f.tar.gz")
            self.assertEqual(cm.exception.code, "CHECKSUMS_MISMATCH", text)

    def test_key_listing(self):
        ar.parse_key_listing(listing(), FPR)
        for bad, pin in ((listing((FPR, OTHER_FPR)), FPR), (listing((OTHER_FPR,)), FPR), ("", FPR)):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.parse_key_listing(bad, pin)
            self.assertEqual(cm.exception.code, "KEY_FINGERPRINT_MISMATCH")

    def test_signed_status(self):
        self.assertEqual(ar.check_signed_status(GOOD_STATUS, FPR), SUBFPR[-16:].lower())
        for st in (BAD_STATUS, OTHER_PRIMARY_STATUS, NO_KEY_STATUS, "",
                   status(f"VALIDSIG {SUBFPR} 2026-11-05 1 0 4 0 1 10 00 {FPR}", "EXPKEYSIG ABCD x"),
                   status(f"VALIDSIG {SUBFPR} 2026-11-05 1 0 4 0 1 10 00 {FPR}", "REVKEYSIG ABCD x"),
                   status(f"VALIDSIG {SUBFPR} 2026-11-05 1 0 4 0 1 10 00 {FPR}", "EXPSIG ABCD x")):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.check_signed_status(st, FPR)
            self.assertEqual(cm.exception.code, "SIGNATURE_INVALID", st)

    def test_sigtool_info(self):
        self.assertEqual(ar.parse_sigtool_info(0, GOOD_INFO.format(name="x", version=7), ""), ("7", "22 Nov 2026 06:27 +0000"))
        bad = GOOD_INFO.replace("Verification OK.", "Verification FAILED.")
        for args in ((0, bad, ""), (1, GOOD_INFO.format(name="x", version=7), "boom"), (0, "File: x\n", ""),
                     (0, GOOD_INFO.format(name="x", version=7).replace("Version: 7\n", ""), "")):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.parse_sigtool_info(*args)
            self.assertEqual(cm.exception.code, "SIGNATURE_INVALID")

    def test_listing(self):
        info = ar.parse_listing(db_listing())
        self.assertEqual((info["built"], info["path"], info["sha256"]), ("2026-11-22T06:19:59Z", DB_PATH, hexsha(DB_BYTES)))
        for raw in (b"not json", b"[]", db_listing(status="deprecated"), db_listing(status=None), db_listing(checksum="sha256:abc"),
                    db_listing(checksum="md5:" + "a" * 32), db_listing(checksum=None), db_listing(path="../x.tar.zst"),
                    db_listing(path="a/b.tar.zst"), db_listing(path="/etc/x.tar.zst"), db_listing(path="x.tar.gz"),
                    db_listing(path=".hidden.tar.zst"), db_listing(path=None), db_listing(path="..\\x.tar.zst"),
                    db_listing(built="yesterday"), db_listing(built=None)):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.parse_listing(raw)
            self.assertEqual(cm.exception.code, "LISTING_INVALID", raw)

    def test_record_name_keeps_tilde_caret(self):
        self.assertEqual(ar.record_name("a~b^c+d"), "a~b^c+d")
        self.assertEqual(ar.record_name("a b%c"), "a-b-c")

    def test_record_name_has_no_colons(self):
        self.assertEqual(ar.record_name(DB_PATH), DB_PATH.replace(":", "-"))
        self.assertEqual(ar.record_name("main.cvd"), "main.cvd")


class RealToolsRefuse(unittest.TestCase):
    """What can be tested of the real Tools without a network."""

    def test_http_is_refused(self):
        with self.assertRaises(ar.AcquireError) as cm:
            ar.Tools().fetch("http://example.com/x", 10)
        self.assertEqual(cm.exception.code, "FETCH_FAILED")
        self.assertIn("only https", str(cm.exception))
        with self.assertRaises(ar.AcquireError):
            ar.Tools().fetch_file("http://example.com/x", os.devnull, 10)

    def test_redirect_to_http_is_refused_and_to_https_followed(self):
        h = ar._HttpsRedirects()
        req = urllib.request.Request("https://github.com/x")
        with self.assertRaises(urllib.error.HTTPError):
            h.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "http://objects.example.com/x")
        new = h.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "https://objects.githubusercontent.com/x")
        self.assertEqual(new.full_url, "https://objects.githubusercontent.com/x")

    def test_missing_tool_is_coded(self):
        with self.assertRaises(ar.AcquireError) as cm:
            ar.Tools()._run(["definitely-not-a-tool-xyz"], "TOOL_MISSING")
        self.assertEqual(cm.exception.code, "TOOL_MISSING")


class UnsignedFile(Base):
    def test_no_checksums_file(self):
        out = self.acquire(file_entry())
        recs = self.recs(out)
        self.assertEqual(list(recs), [NAME])
        r = recs[NAME]
        self.assertEqual((r["digest"], r["size_bytes"], r["source_url"], r["ecosystem"]), ("sha256:" + hexsha(ARCHIVE), len(ARCHIVE), URL, "raw"))
        self.assertNotIn("metadata_type", r)
        self.assertEqual(r["tool"], ar.SELF_TOOL)
        self.assertEqual(r["verification"]["method"], "sha256")
        self.assertEqual(r["verification"]["result"], "verified")
        self.assertIn("publishes no checksums file", r["verification"]["checked_against"])

    def test_unsigned_checksums_file(self):
        recs = self.recs(self.acquire(file_entry(checksums_url=SUMS)))
        self.assertEqual(sorted(recs), sorted([NAME, "tool_1.0.0_checksums.txt"]))
        self.assertTrue(recs[NAME]["verification"]["checked_against"].endswith("tool_1.0.0_checksums.txt, unsigned"))
        s = recs["tool_1.0.0_checksums.txt"]
        self.assertEqual(s["metadata_type"], "checksums")
        self.assertEqual(s["verification"]["method"], "https")
        self.assertEqual(s["verification"]["result"], "https-only")
        self.assertEqual(s["digest"], ar.sha256_bytes(self.tools.urls[SUMS]))

    def test_digest_mismatch_on_the_product(self):
        self.tools.urls[URL] = ARCHIVE + b"!"
        e = self.assertFails("DIGEST_MISMATCH", file_entry())
        self.assertIn(NAME, str(e))

    def test_checksums_line_differs_from_the_pin(self):
        self.tools.urls[SUMS] = sums_text("c" * 64)
        self.assertFails("CHECKSUMS_MISMATCH", file_entry(checksums_url=SUMS))

    def test_checksums_line_missing(self):
        self.tools.urls[SUMS] = sums_text(hexsha(ARCHIVE), name="another.tar.gz")
        self.assertFails("CHECKSUMS_MISMATCH", file_entry(checksums_url=SUMS))

    def test_two_lines_for_the_name(self):
        self.tools.urls[SUMS] = sums_text(hexsha(ARCHIVE), extra=[(hexsha(ARCHIVE), NAME)])
        self.assertFails("CHECKSUMS_MISMATCH", file_entry(checksums_url=SUMS))

    def test_http_url_refused_by_the_entry_flow(self):
        # the fake serves anything, so the real Tools' refusal is tested in RealToolsRefuse; the entry still
        # reaches fetch with the URL as written
        e = file_entry()
        e["source"]["url"] = URL.replace("https://", "http://")
        self.tools.fetch_file = lambda url, dest, mx: ar.Tools().fetch_file(url, dest, mx)
        self.assertFails("FETCH_FAILED", e)

    def test_download_404(self):
        del self.tools.urls[URL]
        self.assertFails("FETCH_FAILED", file_entry())

    def test_checksums_404(self):
        del self.tools.urls[SUMS]
        self.assertFails("FETCH_FAILED", file_entry(checksums_url=SUMS))

    def test_download_over_the_cap(self):
        real = ar.MAX_DOWNLOAD_BYTES
        ar.MAX_DOWNLOAD_BYTES = 10
        self.addCleanup(setattr, ar, "MAX_DOWNLOAD_BYTES", real)
        self.assertFails("FETCH_FAILED", file_entry())

    def test_method_must_be_sha256_with_a_pin(self):
        self.assertFails("METHOD_NOT_SUPPORTED", file_entry(method="gpg"))
        self.assertFails("METHOD_NOT_SUPPORTED", file_entry(sha256="xyz"))

    def test_fpr_re_takes_64_hex(self):
        self.assertTrue(ar.FPR_RE.match("AB" * 32))
        self.assertTrue(ar.FPR_RE.match(FPR))
        self.assertFalse(ar.FPR_RE.match("AB" * 25))

    def test_signed_status_v6_gives_the_head_key_id(self):
        v6 = "A1B2C3D4E5F60718293A4B5C6D7E8F900123456789ABCDEFFEDCBA9876543210"
        st = status(f"VALIDSIG {v6} 2026-11-05 1793000000 0 6 0 1 10 00 {v6}")
        self.assertEqual(ar.check_signed_status(st, v6), v6[:16].lower())

    def test_bad_entry_shapes(self):
        e = file_entry()
        e["source"]["url"] = BASE   # ends in a slash: no file name
        self.assertFails("BAD_ENTRY", e)
        e = file_entry(checksums_bundle_url=BUNDLE, identity=IDENTITY, issuer=ISSUER)   # no checksums_url
        self.assertFails("BAD_ENTRY", e)
        e = bundle_entry(checksums_signed_url=SIGNED)
        self.assertFails("BAD_ENTRY", e)
        e = file_entry(checksums_url=URL)   # same file name as the product
        self.assertFails("BAD_ENTRY", e)
        self.assertFails("BAD_ENTRY", {"id": "no-source", "ecosystem": "raw", "source": {}, "verification": {}})
        self.assertFails("FEED_NOT_SUPPORTED", {"id": "odd-feed", "ecosystem": "raw", "source": {"feed": "x"}, "verification": {}})


class CosignBundle(Base):
    def test_verified(self):
        recs = self.recs(self.acquire(bundle_entry()))
        self.assertEqual(sorted(recs), sorted([NAME, "tool_1.0.0_checksums.txt", "tool_1.0.0_checksums.txt.sigstore.json"]))
        bundle, identity, issuer, blob, content = self.tools.cosign_calls[0]
        self.assertEqual((bundle, identity, issuer, blob), ("tool_1.0.0_checksums.txt.sigstore.json", IDENTITY, ISSUER, "tool_1.0.0_checksums.txt"))
        self.assertEqual(content, self.tools.urls[SUMS])
        v = recs[NAME]["verification"]
        self.assertEqual((v["method"], v["result"], v["identity"], v["issuer"]), ("sha256", "verified", IDENTITY, ISSUER))
        self.assertIn(f"signed (cosign keyless, {IDENTITY})", v["checked_against"])
        self.assertIn("the catalog pin and tool_1.0.0_checksums.txt", v["checked_against"])
        for n, t in (("tool_1.0.0_checksums.txt", "checksums"), ("tool_1.0.0_checksums.txt.sigstore.json", "checksums-signature")):
            r = recs[n]
            self.assertEqual(r["metadata_type"], t)
            v = r["verification"]
            self.assertEqual((v["method"], v["result"], v["tool"]), ("cosign-keyless", "verified", {"name": "cosign", "version": "3.1.4"}))
            self.assertEqual(v["signed_digest"], ar.sha256_bytes(self.tools.urls[SUMS]))
        self.assertEqual(recs["tool_1.0.0_checksums.txt.sigstore.json"]["digest"], ar.sha256_bytes(self.tools.urls[BUNDLE]))

    def test_cosign_refuses_the_bundle(self):
        self.tools.cosign = (1, "Error: none of the expected identities matched\n")
        e = self.assertFails("SIGNATURE_INVALID", bundle_entry())
        self.assertIn("matched", str(e))
        self.assertNotIn(URL, self.tools.fetched, "the archive is not downloaded after a bad signature")

    def test_bundle_needs_identity_and_issuer(self):
        e = bundle_entry()
        del e["verification"]["issuer"]
        self.assertFails("METHOD_NOT_SUPPORTED", e)

    def test_signed_checksums_that_disagree_with_the_pin(self):
        self.tools.urls[SUMS] = sums_text("c" * 64)
        self.assertFails("CHECKSUMS_MISMATCH", bundle_entry())


class GpgSignedChecksums(Base):
    def test_verified(self):
        recs = self.recs(self.acquire(signed_entry()))
        self.assertEqual(sorted(recs), sorted([NAME, "tool_1.0.0_checksums.txt", "tool_1.0.0_checksums.txt.gpg"]))
        self.assertEqual(len(self.tools.imports), 1)
        v = recs[NAME]["verification"]
        self.assertEqual((v["key_url"], v["key_fingerprint"], v["key_id"]), (KEY_URL, FPR, SUBFPR[-16:].lower()))
        self.assertIn(f"signed (gpg, {FPR})", v["checked_against"])
        for n, t in (("tool_1.0.0_checksums.txt", "checksums"), ("tool_1.0.0_checksums.txt.gpg", "checksums-signature")):
            self.assertEqual(recs[n]["metadata_type"], t)
            v = recs[n]["verification"]
            self.assertEqual((v["method"], v["result"], v["tool"]["name"], v["key_fingerprint"]), ("gpg", "verified", "gpg", FPR))
            self.assertEqual(v["signed_digest"], ar.sha256_bytes(self.tools.urls[SUMS]))
        self.assertEqual(recs["tool_1.0.0_checksums.txt.gpg"]["digest"], ar.sha256_bytes(self.tools.urls[SIGNED]))

    def test_badsig(self):
        self.tools.status = BAD_STATUS
        e = self.assertFails("SIGNATURE_INVALID", signed_entry())
        self.assertIn("BADSIG", str(e))

    def test_valid_but_another_primary_key(self):
        self.tools.status = OTHER_PRIMARY_STATUS
        self.assertFails("SIGNATURE_INVALID", signed_entry())

    def test_unsigned_message(self):
        self.tools.status = ""
        self.assertFails("SIGNATURE_INVALID", signed_entry())

    def test_plain_file_differs_from_the_signed_content(self):
        self.tools.signed_content = sums_text(hexsha(ARCHIVE), extra=[("d" * 64, "extra.tar.gz")])
        self.assertFails("CHECKSUMS_MISMATCH", signed_entry())

    def test_gpg_wrote_nothing(self):
        self.tools.signed_content = None
        self.assertFails("SIGNATURE_INVALID", signed_entry())

    def test_key_fingerprint_mismatch(self):
        self.tools.listing = listing((OTHER_FPR,))
        self.assertFails("KEY_FINGERPRINT_MISMATCH", signed_entry())
        self.assertEqual(self.tools.imports, [], "nothing is imported before the fingerprint matches")

    def test_two_keys_in_the_key_file(self):
        self.tools.listing = listing((FPR, OTHER_FPR))
        self.assertFails("KEY_FINGERPRINT_MISMATCH", signed_entry())

    def test_needs_the_pin_in_the_entry(self):
        e = signed_entry()
        del e["verification"]["gpg_key_url"]
        self.assertFails("METHOD_NOT_SUPPORTED", e)


class ClamAv(Base):
    def test_happy(self):
        out = self.acquire(clamav_entry())
        self.assertEqual(out.errors, [])
        recs = self.recs(out)
        self.assertEqual(sorted(recs), ["bytecode.cvd", "daily.cvd", "main.cvd"], "main.cld and dns.txt are not carried")
        r = recs["main.cvd"]
        self.assertEqual(r["source_url"], "https://database.clamav.net/main.cvd")
        self.assertEqual(r["version"], "28191")
        self.assertEqual(r["digest"], ar.sha256_bytes(b"main.cvd" * 100))
        self.assertEqual(r["size_bytes"], 800)
        self.assertEqual(r["tool"], {"name": "cvdupdate", "version": "1.2.0"})
        v = r["verification"]
        self.assertEqual((v["method"], v["result"], v["tool"]), ("vendor-signature", "verified", {"name": "sigtool", "version": "1.4.6"}))
        self.assertEqual(v["checked_against"], "sigtool --info: Verification OK (Cisco Talos signature, built 22 Nov 2026 06:27 +0000)")

    def test_cvdupdate_keeps_everything_under_work(self):
        self.acquire(clamav_entry())
        config, dbdir, logdir = self.tools.cvd_calls[0]
        for p in (config, dbdir, logdir):
            self.assertTrue(p.startswith(os.path.join(self.work, "example-clamav") + os.sep), p)

    def test_sigtool_verification_failed(self):
        self.tools.sigtool["daily.cvd"] = (0, GOOD_INFO.format(name="daily.cvd", version=1).replace("Verification OK.", "Verification FAILED."), "")
        out = self.acquire(clamav_entry())
        self.assertEqual([(c, i) for c, i, _ in out.errors], [("SIGNATURE_INVALID", "daily.cvd")])
        self.assertEqual(sorted(self.recs(out)), ["bytecode.cvd", "main.cvd"], "the other files still get records")

    def test_sigtool_exits_nonzero(self):
        self.tools.sigtool["main.cvd"] = (1, "", "LibClamAV Error: cl_cvdhead: Can't read")
        out = self.acquire(clamav_entry())
        self.assertEqual([(c, i) for c, i, _ in out.errors], [("SIGNATURE_INVALID", "main.cvd")])

    def test_a_cvd_is_missing(self):
        del self.tools.cvd_files["bytecode.cvd"]
        out = self.acquire(clamav_entry())
        self.assertEqual([(c, i) for c, i, _ in out.errors], [("FILE_MISSING", "bytecode.cvd")])
        self.assertEqual(len(out.records), 2)

    def test_cvdupdate_fails(self):
        self.tools.cvd_fail = True
        out = self.acquire(clamav_entry())
        self.assertEqual(sorted(i for c, i, _ in out.errors if c == "FETCH_FAILED"), ["bytecode.cvd", "daily.cvd", "main.cvd"])
        self.assertEqual(out.records, [])

    def test_a_crash_in_one_file_is_internal_and_the_others_go_on(self):
        def boom(path):
            if path.endswith("daily.cvd"):
                raise RuntimeError("segfault")
            return 0, GOOD_INFO.format(name="x", version=3), ""
        self.tools.sigtool_info = boom
        out = self.acquire(clamav_entry())
        self.assertEqual([(c, i) for c, i, _ in out.errors], [("INTERNAL", "daily.cvd")])
        self.assertEqual(len(out.records), 2)

    def test_file_names_from_the_catalog_are_checked(self):
        self.assertFails("BAD_ENTRY", clamav_entry(files=("../main.cvd",)))
        self.assertFails("BAD_ENTRY", clamav_entry(files=()))


class GrypeDb(Base):
    def test_happy(self):
        recs = self.recs(self.acquire(grype_db_entry()))
        arch_name = ar.record_name(DB_PATH)
        self.assertEqual(sorted(recs), sorted([arch_name, "latest.json"]))
        a = recs[arch_name]
        self.assertEqual(a["source_url"], "https://grype.example.com/databases/v6/" + DB_PATH)
        self.assertEqual((a["version"], a["digest"], a["size_bytes"]), ("2026-11-22T06:19:59Z", "sha256:" + hexsha(DB_BYTES), len(DB_BYTES)))
        self.assertNotIn("metadata_type", a)
        self.assertEqual(a["verification"], {"method": "https", "result": "https-only",
                         "checked_against": f"sha256 from {LISTING_URL}, an unsigned listing fetched over https"})
        l = recs["latest.json"]
        self.assertEqual((l["metadata_type"], l["digest"]), ("listing", ar.sha256_bytes(self.tools.urls[LISTING_URL])))
        self.assertEqual(l["verification"]["result"], "https-only")

    def test_listing_not_active(self):
        self.tools.urls[LISTING_URL] = db_listing(status="deprecated")
        self.assertFails("LISTING_INVALID", grype_db_entry())
        self.assertNotIn("https://grype.example.com/databases/v6/" + DB_PATH, self.tools.fetched)

    def test_listing_checksum_malformed(self):
        self.tools.urls[LISTING_URL] = db_listing(checksum="sha256:123")
        self.assertFails("LISTING_INVALID", grype_db_entry())

    def test_listing_path_unsafe(self):
        for path in ("../x.tar.zst", "a/b.tar.zst"):
            self.tools.urls[LISTING_URL] = db_listing(path=path)
            self.assertFails("LISTING_INVALID", grype_db_entry())
        self.assertEqual([u for u in self.tools.fetched if u != LISTING_URL], [])

    def test_archive_digest_mismatch(self):
        self.tools.urls["https://grype.example.com/databases/v6/" + DB_PATH] = DB_BYTES + b"x"
        self.assertFails("DIGEST_MISMATCH", grype_db_entry())

    def test_archive_404(self):
        del self.tools.urls["https://grype.example.com/databases/v6/" + DB_PATH]
        self.assertFails("FETCH_FAILED", grype_db_entry())

    def test_listing_url_must_be_https(self):
        e = grype_db_entry()
        e["source"]["listing_url"] = "http://grype.example.com/databases/v6/latest.json"
        self.assertFails("BAD_ENTRY", e)


class Main(Base):
    def write_catalog(self, entries, extra=None):
        d = os.path.join(self.tmp.name, "entries")
        os.makedirs(d, exist_ok=True)
        for e in entries:
            with open(os.path.join(d, e["id"] + ".yaml"), "w", encoding="utf-8") as f:
                f.write(ar.yaml.safe_dump(e))
        for name, text in (extra or {}).items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        return d

    def run_main(self, catalog, *more, tools=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ar.main(["--catalog", catalog, "--catalog-commit", COMMIT, "--records", self.records, "--work", self.work, *more],
                         tools=tools or self.tools, env={})
        return rc, out.getvalue()

    def all_entries(self):
        return [bundle_entry() | {"id": "bundle-tool"}, signed_entry() | {"id": "gpg-tool"},
                file_entry() | {"id": "plain-tool"}, clamav_entry(), grype_db_entry()]

    def test_happy_run_all_four_kinds(self):
        extra = {"commented.yaml": "# id: nothing\n", "an-image.yaml": ar.yaml.safe_dump({"id": "an-image", "ecosystem": "oci", "source": {}})}
        rc, out = self.run_main(self.write_catalog(self.all_entries(), extra))
        self.assertEqual(rc, 0, out)
        names = sorted(os.listdir(self.records))
        self.assertIn(f"bundle-tool--{NAME}.json", names)
        self.assertIn("bundle-tool--tool_1.0.0_checksums.txt.sigstore.json.json", names)
        self.assertIn("gpg-tool--tool_1.0.0_checksums.txt.gpg.json", names)
        self.assertIn("example-clamav--main.cvd.json", names)
        self.assertIn("example-grype-db--latest.json.json", names)
        self.assertTrue(all(":" not in n for n in names))
        self.assertEqual(len(names), 3 + 3 + 1 + 3 + 2)
        self.assertIn("12 of 12 files acquired and verified; content discarded (records only)", out)
        self.assertNotIn("an-image", out)
        self.assertEqual(os.listdir(self.work), [], "content is discarded")
        with open(os.path.join(self.records, "example-clamav--main.cvd.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["version"], "28191")

    def test_keep(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--keep")
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(os.path.join(self.work, "example-tool", NAME)))
        self.assertIn("1 of 1 files acquired and verified", out)
        self.assertNotIn("discarded", out)

    def test_only(self):
        rc, out = self.run_main(self.write_catalog(self.all_entries()), "--only", "plain-tool")
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.listdir(self.records), [f"plain-tool--{NAME}.json"])

    # ---- --drop (story P1-F2-S5)

    def run_drop(self, catalog, d, *more):
        return self.run_main(catalog, "--drop", d, *more)

    def read_json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def drop_records(self, d):
        base = os.path.join(d, "records", "raw")
        recs = {}
        for n in os.listdir(base):
            r = self.read_json(os.path.join(base, n))
            self.assertEqual(r, self.read_json(os.path.join(self.records, n)), "same record in both places")
            recs[n] = r
        return recs

    def check_drop(self, d):
        entries = drop.scan_part(d, "raw")
        drop.check_coverage(entries, drop.load_records(entries, d))

    def test_drop_moves_verified_files_signed_checksums(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([signed_entry() | {"id": "gpg-tool"}]), d)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw", "gpg-tool"))),
                         sorted([NAME, "tool_1.0.0_checksums.txt", "tool_1.0.0_checksums.txt.gpg"]))
        with open(os.path.join(d, "content", "raw", "gpg-tool", NAME), "rb") as f:
            self.assertEqual(f.read(), ARCHIVE)
        recs = self.drop_records(d)
        self.assertEqual(sorted(recs), sorted([f"gpg-tool--{NAME}.json", "gpg-tool--tool_1.0.0_checksums.txt.gpg.json",
                                               "gpg-tool--tool_1.0.0_checksums.txt.json"]))
        self.assertEqual(recs[f"gpg-tool--{NAME}.json"]["drop_path"], f"content/raw/gpg-tool/{NAME}")
        self.check_drop(d)
        self.assertEqual(os.listdir(self.work), [], "work folder is discarded")
        self.assertIn("files moved to the drop", out)

    def test_drop_moves_verified_files_clamav(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([clamav_entry()]), d)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw", "example-clamav"))),
                         ["bytecode.cvd", "daily.cvd", "main.cvd"], "no cvdupdate.json, log/ or unlisted db files")
        recs = self.drop_records(d)
        self.assertEqual(recs["example-clamav--main.cvd.json"]["drop_path"], "content/raw/example-clamav/main.cvd")
        self.check_drop(d)

    def test_drop_moves_verified_files_grype_db(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([grype_db_entry()]), d)
        self.assertEqual(rc, 0, out)
        local = DB_PATH.replace(":", "-")
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw", "example-grype-db"))), sorted([local, "latest.json"]))
        recs = self.drop_records(d)
        self.assertEqual(recs[f"example-grype-db--{local}.json"]["drop_path"], f"content/raw/example-grype-db/{local}")
        self.assertEqual(recs["example-grype-db--latest.json.json"]["drop_path"], "content/raw/example-grype-db/latest.json")
        self.check_drop(d)

    def test_drop_grype_listing_uses_the_local_file_name(self):
        other = "https://grype.example.com/databases/v6/listing-v6.json"
        self.tools.urls[other] = self.tools.urls[LISTING_URL]
        e = grype_db_entry()
        e["source"]["listing_url"] = other
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([e]), d)
        self.assertEqual(rc, 0, out)
        self.assertIn("latest.json", os.listdir(os.path.join(d, "content", "raw", "example-grype-db")))
        self.check_drop(d)

    def test_raw_and_feed_drops_have_no_evidence(self):
        """Only oci and rpm carry evidence (#57). Raw files and feeds stay as they were: no
        evidence/ folder, no evidence record, and drop.py refuses an evidence path in their part."""
        for kind, entries, eco in (("raw", [signed_entry() | {"id": "gpg-tool"}, file_entry(), bundle_entry() | {"id": "bundle-tool"}], "raw"),
                                   ("feed", [clamav_entry(), grype_db_entry()], "feed")):
            with self.subTest(kind=kind):
                d = os.path.join(self.tmp.name, "drop-" + kind)
                shutil.rmtree(os.path.join(self.tmp.name, "entries"), ignore_errors=True)
                shutil.rmtree(self.records, ignore_errors=True)
                rc, out = self.run_main(self.write_catalog(entries), "--drop", d, "--kind", kind)
                self.assertEqual(rc, 0, out)
                self.assertEqual(sorted(os.listdir(d)), ["content", "records"])
                found = [os.path.relpath(os.path.join(b, n), d).replace(os.sep, "/")
                         for b, _, files in os.walk(d) for n in files]
                self.assertTrue(found)
                self.assertEqual([p for p in found if p.startswith("evidence/")], [])
                records = [self.read_json(os.path.join(b, n)) for b, _, files in os.walk(os.path.join(d, "records")) for n in files]
                self.assertTrue(records)
                for rec in records:
                    self.assertNotEqual(rec["ecosystem"], "evidence")
                    self.assertNotIn("evidence_role", rec)
                    self.assertFalse(rec["drop_path"].startswith("evidence/"), rec["drop_path"])
                entries_ = drop.scan_part(d, eco)
                drop.check_coverage(entries_, drop.load_records(entries_, d))
                os.makedirs(os.path.join(d, "evidence", eco, "p"))   # a stray file is refused, not tolerated
                with open(os.path.join(d, "evidence", eco, "p", "gpg-key.asc"), "wb") as f:
                    f.write(b"key")
                with self.assertRaises(drop.DropError) as cm:
                    drop.scan_part(d, eco)
                self.assertEqual(cm.exception.code, "OUTSIDE_PART")

    def test_drop_skips_failed_file(self):
        self.tools.sigtool["daily.cvd"] = (1, "", "Verification FAILED")
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([clamav_entry()]), d)
        self.assertEqual(rc, 1, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw", "example-clamav"))), ["bytecode.cvd", "main.cvd"])
        self.assertNotIn("example-clamav--daily.cvd.json", os.listdir(os.path.join(d, "records", "raw")))
        self.check_drop(d)

    def test_a_tampered_product_gives_no_drop(self):
        self.tools.urls[URL] = ARCHIVE + b"x"
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([file_entry()]), d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_MISMATCH", out)
        self.assertFalse(os.path.exists(d))

    def test_drop_and_keep_conflict(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                self.run_main(self.write_catalog([file_entry()]), "--drop", os.path.join(self.tmp.name, "drop"), "--keep")
        self.assertEqual(cm.exception.code, 2)

    def test_without_drop_unchanged(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("drop_path", self.read_json(os.path.join(self.records, f"example-tool--{NAME}.json")))
        self.assertIn("content discarded", out)

    def test_drop_leaves_an_invalid_record_unmoved(self):
        d = os.path.join(self.tmp.name, "drop")
        orig = ar.record_validator

        class Never:
            def iter_errors(self, rec):
                class E:
                    path, message = [], "no"
                return [E()] if rec["source_url"].endswith("main.cvd") else []
        ar.record_validator = lambda _p: Never()
        self.addCleanup(setattr, ar, "record_validator", orig)
        rc, out = self.run_drop(self.write_catalog([clamav_entry()]), d, "--schema", SCHEMA)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR RECORD_INVALID example-clamav main.cvd", out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw", "example-clamav"))), ["bytecode.cvd", "daily.cvd"])
        self.assertNotIn("example-clamav--main.cvd.json", os.listdir(self.records))
        self.check_drop(d)

    def test_drop_failure_is_coded_and_the_run_goes_on(self):
        d = os.path.join(self.tmp.name, "drop")
        os.makedirs(os.path.join(d, "content", "raw", "example-clamav", "daily.cvd"))   # a folder is in the way
        rc, out = self.run_drop(self.write_catalog([clamav_entry()]), d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DROP_FAILED example-clamav daily.cvd", out)
        self.assertIn("2 of 3 files", out)
        self.assertNotIn("example-clamav--daily.cvd.json", os.listdir(self.records))
        self.assertIn("example-clamav--main.cvd.json", os.listdir(self.records))

    def test_failed_records_write_without_drop_is_not_drop_failed(self):
        os.makedirs(os.path.join(self.records, "example-tool--%s.json" % NAME))   # a folder is in the way
        rc, out = self.run_main(self.write_catalog([file_entry()]))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR INTERNAL example-tool %s" % NAME, out)
        self.assertNotIn("DROP_FAILED", out)

    def test_duplicate_record_fails_the_entry_and_moves_nothing(self):
        orig = ar.acquire_entry

        def dup(*a, **k):
            out = orig(*a, **k)
            out.records.append(out.records[0])
            return out
        ar.acquire_entry = dup
        self.addCleanup(setattr, ar, "acquire_entry", orig)
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([clamav_entry()]), d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DUPLICATE_RECORD example-clamav", out)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(os.listdir(self.records), [])

    def test_no_entries_is_an_error(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--only", "nothing-here")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)

    def test_error_line_names_code_product_and_item_and_counts_the_whole_entry(self):
        self.tools.cosign = (1, "no match")
        rc, out = self.run_main(self.write_catalog([bundle_entry(), file_entry() | {"id": "plain-tool"}]))
        self.assertEqual(rc, 1)
        self.assertIn(f"ERROR SIGNATURE_INVALID example-tool {URL}: ", out)
        self.assertIn("1 of 4 files acquired and verified", out)
        self.assertIn("OK plain-tool", out)

    def test_feed_error_lines_name_the_file(self):
        del self.tools.cvd_files["daily.cvd"]
        rc, out = self.run_main(self.write_catalog([clamav_entry()]))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR FILE_MISSING example-clamav daily.cvd: ", out)
        self.assertIn("2 of 3 files acquired and verified", out)

    def test_bad_id_names_no_path(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        cat = self.write_catalog([file_entry()])
        with open(os.path.join(cat, "evil.yaml"), "w", encoding="utf-8") as f:
            f.write(ar.yaml.safe_dump(file_entry() | {"id": "../outside"}))
        rc, out = self.run_main(cat)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR BAD_ENTRY ../outside", out)
        self.assertEqual(os.listdir(outside), [], "nothing outside --work is touched")
        self.assertIn("OK example-tool", out)

    def test_an_unexpected_crash_is_coded_and_the_run_goes_on(self):
        real, calls = self.tools.fetch_file, []

        def fetch_file(url, dest, mx):
            calls.append(url)
            if len(calls) == 1:
                raise RuntimeError("no route")
            return real(url, dest, mx)
        self.tools.fetch_file = fetch_file
        rc, out = self.run_main(self.write_catalog([file_entry() | {"id": "a-tool"}, file_entry() | {"id": "b-tool"}]))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR INTERNAL a-tool", out)
        self.assertIn("RuntimeError: no route", out)
        self.assertIn("OK b-tool", out)

    def test_job_info_goes_into_the_records(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ar.main(["--catalog", self.write_catalog([file_entry()]), "--catalog-commit", COMMIT, "--records", self.records,
                     "--work", self.work], tools=self.tools, env={"CI_PIPELINE_ID": "12", "CI_JOB_ID": "34", "CI_JOB_URL": "https://g/j/34"})
        with open(os.path.join(self.records, f"example-tool--{NAME}.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["job"], {"pipeline_id": 12, "job_id": 34, "job_url": "https://g/j/34"})

    @unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
    def test_schema_option_validates_every_record(self):
        rc, out = self.run_main(self.write_catalog(self.all_entries()), "--schema", SCHEMA)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("RECORD_INVALID", out)
        shutil.rmtree(self.records)
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = ar.main(["--catalog", os.path.join(self.tmp.name, "entries"), "--catalog-commit", "not-a-sha", "--records", self.records,
                           "--work", self.work, "--schema", SCHEMA], tools=self.tools, env={})
        self.assertEqual(rc2, 1)
        self.assertIn("ERROR RECORD_INVALID", out2.getvalue())

    # ---- S8: skip what the ledger says was sent; raw and feed are separate kinds

    def sent_file(self, *entries, drop_name="drop-20261101-5-raw"):
        path = os.path.join(self.tmp.name, "sent.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sent": {k["key"]: drop_name for e in entries for k in ledger.pin_keys(e)}}, f)
        return path

    def run_s8(self, catalog, sent, *more):
        d = os.path.join(self.tmp.name, "drop")
        pins_out = os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(catalog, "--drop", d, "--kind", "raw", "--sent", sent, "--pins-out", pins_out, *more)
        return rc, out, d, self.read_json(pins_out)

    def two_files(self):
        other = file_entry(id_="other-tool")
        other["source"] = dict(other["source"], url=URL.replace("1.0.0", "2.0.0"))
        self.tools.urls[other["source"]["url"]] = ARCHIVE
        return file_entry(), other

    def test_sent_skips_and_prints(self):
        sent_e, new_e = self.two_files()
        key = ledger.pin_keys(sent_e)[0]["key"]
        rc, out, d, pins = self.run_s8(self.write_catalog([sent_e, new_e]), self.sent_file(sent_e))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"SKIP example-tool {key} sent in drop-20261101-5-raw", out)
        self.assertNotIn(URL, self.tools.fetched)
        self.assertIn(new_e["source"]["url"], self.tools.fetched)
        self.assertEqual(os.listdir(os.path.join(d, "content", "raw")), ["other-tool"])
        self.assertEqual(pins, {"eco": "raw", "feeds": [], "pins": [
            {"id": "other-tool", "key": ledger.pin_keys(new_e)[0]["key"]}]})

    def test_all_skipped_exits_zero(self):
        e = file_entry()
        rc, out, d, pins = self.run_s8(self.write_catalog([e]), self.sent_file(e))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NO_ENTRIES", out)
        self.assertEqual(self.tools.fetched, [])
        self.assertFalse(os.path.exists(os.path.join(d, "content")))
        self.assertEqual(pins, {"eco": "raw", "feeds": [], "pins": []})

    def test_pins_out_lists_moved_only(self):
        good, bad = self.two_files()
        self.tools.urls[bad["source"]["url"]] = ARCHIVE + b"x"   # fails its sha256 pin
        rc, out, d, pins = self.run_s8(self.write_catalog([good, bad]), self.sent_file())
        self.assertEqual(rc, 1, out)
        self.assertEqual(pins["pins"], [{"id": "example-tool", "key": ledger.pin_keys(good)[0]["key"]}])

    def test_pins_out_leaves_out_an_entry_with_a_failed_support_file(self):
        e = bundle_entry()
        del self.tools.urls[BUNDLE]   # the main file is fine, its signature file can't be fetched
        rc, out, d, pins = self.run_s8(self.write_catalog([e]), self.sent_file())
        self.assertEqual(rc, 1, out)
        self.assertEqual(pins["pins"], [])

    def test_kind_split(self):
        cat = self.write_catalog(self.all_entries())
        d = os.path.join(self.tmp.name, "drop")
        pins_out = os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(cat, "--drop", d, "--kind", "feed", "--pins-out", pins_out)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content"))), ["feed"])
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "feed"))), ["example-clamav", "example-grype-db"])
        self.assertEqual(sorted(os.listdir(os.path.join(d, "records"))), ["feed"])
        entries = drop.scan_part(d, "feed")
        records = drop.load_records(entries, d)
        drop.check_coverage(entries, records)
        for r in records:
            self.assertTrue(r["drop_path"].startswith("content/feed/"), r["drop_path"])
            self.assertEqual(r["ecosystem"], "raw")
        pins = self.read_json(pins_out)
        self.assertEqual(pins["eco"], "feed")
        self.assertEqual(pins["pins"], [])
        self.assertEqual({f["id"] for f in pins["feeds"]}, {"example-clamav", "example-grype-db"})
        main_cvd = [f for f in pins["feeds"] if f["file"] == "main.cvd"]
        self.assertEqual(main_cvd, [{"id": "example-clamav", "file": "main.cvd",
                                     "sha256": hexsha(b"main.cvd" * 100)}])
        self.assertEqual(len(pins["feeds"]), 5)
        # --kind raw leaves the feeds out
        shutil.rmtree(d)
        shutil.rmtree(self.records)
        rc, out = self.run_main(cat, "--drop", d, "--kind", "raw", "--pins-out", pins_out)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "raw"))), ["bundle-tool", "gpg-tool", "plain-tool"])
        self.assertNotIn("clamav", out)
        pins = self.read_json(pins_out)
        self.assertEqual((pins["eco"], pins["feeds"], len(pins["pins"])), ("raw", [], 3))
        self.check_drop(d)

    def test_bad_sent_file_stops_before_any_fetch(self):
        cat = self.write_catalog([file_entry()])
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not json")
        rc, out = self.run_main(cat, "--sent", bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_SENT", out)
        self.assertNotIn("OK ", out)
        self.assertEqual(self.tools.fetched, [])

    def test_pins_out_with_kind_all_is_a_usage_error(self):
        cat = self.write_catalog([file_entry()])
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as cm:
            self.run_main(cat, "--pins-out", os.path.join(self.tmp.name, "p.json"))
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--kind raw or --kind feed", err.getvalue())
        self.assertEqual(self.tools.fetched, [])

    def test_kind_all_is_today(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_main(self.write_catalog(self.all_entries()), "--drop", d)
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.listdir(os.path.join(d, "content")), ["raw"])
        self.assertIn("example-clamav", os.listdir(os.path.join(d, "content", "raw")))

    def test_kind_with_no_entries_is_an_error(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--kind", "feed")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)


class ExtraDigests(Base):
    """P2-F9-S1 R5: the extra digests the catalog's policy file asks for."""
    write_catalog = Main.write_catalog
    run_main = Main.run_main
    read_json = Main.read_json

    def policy(self, text):
        path = os.path.join(self.tmp.name, "digests.yaml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def rec_path(self):
        return os.path.join(self.records, f"example-tool--{NAME}.json")

    def test_policy_sha384_is_written_and_validates(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--digest-policy", self.policy("extra_digests: [sha384]\n"))
        self.assertEqual(rc, 0, out)
        rec = self.read_json(self.rec_path())
        self.assertEqual(rec["digests"], {"sha384": hashlib.sha384(ARCHIVE).hexdigest()})
        self.assertValid(rec)
        self.assertIn("DIGESTS sha384", out)

    def test_empty_policy_leaves_the_record_as_it_was(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]))
        self.assertEqual(rc, 0, out)
        with open(self.rec_path(), encoding="utf-8") as fh:
            before = json.load(fh)
        self.assertNotIn("digests", before)
        shutil.rmtree(self.records)
        shutil.rmtree(os.path.join(self.tmp.name, "entries"))
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--digest-policy", self.policy("extra_digests: []\n"))
        self.assertEqual(rc, 0, out)
        with open(self.rec_path(), encoding="utf-8") as fh:
            after = json.load(fh)
        self.assertEqual(list(after), list(before), "same keys in the same order")
        for r in (before, after):
            r.pop("acquired_at")
        self.assertEqual(before, after)
        self.assertIn("DIGESTS none", out)

    def test_file_changed_after_its_check_is_a_mismatch_and_no_record(self):
        orig = ar.acquire_entry

        def tampered(*a, **kw):
            out = orig(*a, **kw)
            for _, rec, local in out.records:
                if rec["source_url"] == URL:
                    with open(local, "ab") as f:
                        f.write(b"changed")
            return out
        ar.acquire_entry = tampered
        self.addCleanup(setattr, ar, "acquire_entry", orig)
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--drop", d,
                                "--digest-policy", self.policy("extra_digests: [sha384]\n"))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_MISMATCH example-tool", out)
        self.assertNotIn(f"example-tool--{NAME}.json", os.listdir(self.records))
        self.assertFalse(os.path.exists(os.path.join(d, "records", "raw", f"example-tool--{NAME}.json")))
        self.assertFalse(os.path.exists(os.path.join(d, "content", "raw", "example-tool", NAME)))

    def test_missing_policy_file_means_no_digests(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]),
                                "--digest-policy", os.path.join(self.tmp.name, "nope.yaml"))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("digests", self.read_json(self.rec_path()))
        self.assertIn("DIGESTS none", out)

    def test_unsupported_policy_stops_before_any_download(self):
        rc, out = self.run_main(self.write_catalog([file_entry()]), "--digest-policy", self.policy("extra_digests: [md5]\n"))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_UNSUPPORTED", out)
        self.assertEqual(self.tools.fetched, [])
        self.assertFalse(os.path.exists(self.records) and os.listdir(self.records))


@unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
class Schema(Base):
    def validator(self):
        with open(SCHEMA, encoding="utf-8") as f:
            return jsonschema.Draft202012Validator(json.load(f))

    def invalid(self, rec):
        return list(self.validator().iter_errors(rec))

    def product(self):
        return self.recs(self.acquire(bundle_entry()))[NAME]

    def test_new_raw_records_are_valid(self):
        for e in (file_entry(), file_entry(checksums_url=SUMS), bundle_entry(), signed_entry(), clamav_entry(), grype_db_entry()):
            for r in self.recs(self.acquire(e)).values():
                self.assertEqual(self.invalid(r), [])

    def test_raw_needs_size_bytes(self):
        rec = self.product()
        del rec["size_bytes"]
        self.assertTrue(self.invalid(rec))

    def test_new_metadata_types_and_version(self):
        rec = self.product()
        for t in ("checksums", "checksums-signature", "listing"):
            rec["metadata_type"] = t
            self.assertEqual(self.invalid(rec), [], t)
        rec["metadata_type"] = "bogus"
        self.assertTrue(self.invalid(rec))
        del rec["metadata_type"]
        rec["version"] = "28191"
        self.assertEqual(self.invalid(rec), [])
        rec["version"] = 28191
        self.assertTrue(self.invalid(rec), "version is a string")

    def test_cosign_keyless_record_needs_identity_issuer_and_signed_digest(self):
        rec = self.recs(self.acquire(bundle_entry()))["tool_1.0.0_checksums.txt"]
        for k in ("identity", "issuer", "signed_digest", "tool"):
            r = json.loads(json.dumps(rec))
            del r["verification"][k]
            self.assertTrue(self.invalid(r), k)

    def test_old_oci_record_is_still_valid(self):
        rec = {"schema_version": 1, "product_id": "an-image", "ecosystem": "oci", "source_url": "docker://q/a@sha256:" + "a" * 64,
               "acquired_at": "2026-11-22T10:00:00Z", "digest": "sha256:" + "a" * 64, "media_type": "m", "size_bytes": 1,
               "content": [{"platform": "linux/amd64", "digest": "sha256:" + "b" * 64, "size_bytes": 1}],
               "verification": {"method": "digest", "result": "unsigned-digest-pinned"},
               "tool": {"name": "skopeo", "version": "1"}, "catalog_commit": COMMIT}
        self.assertEqual(self.invalid(rec), [])

    def test_old_rpm_records_are_still_valid(self):
        base = {"schema_version": 1, "product_id": "a-repo", "ecosystem": "rpm", "source_url": "https://r.example.com/Packages/j/jq.rpm",
                "acquired_at": "2026-11-22T10:00:00Z", "digest": "sha256:" + "a" * 64, "size_bytes": 5,
                "repo_metadata": {"revision": "1", "repomd_sha256": "sha256:" + "c" * 64, "signature": "pinned-key"},
                "tool": {"name": "dnf", "version": "4.20.0"}, "catalog_commit": COMMIT,
                "verification": {"method": "gpg", "result": "verified", "tool": {"name": "rpm", "version": "4.19"},
                                 "key_url": "https://r.example.com/key", "key_fingerprint": FPR, "key_id": "c2a1e572",
                                 "checked_against": "repomd.xml"}}
        pkg = dict(base, nevra="jq-1.7.1-13.el10.x86_64")
        self.assertEqual(self.invalid(pkg), [])
        meta = dict(base, metadata_type="repomd")
        self.assertEqual(self.invalid(meta), [])
        del meta["size_bytes"]
        self.assertTrue(self.invalid(meta))


GPG = shutil.which("gpg")


class OfflineRealTools(ar.Tools):
    """The real gpg calls with the network replaced by a dict."""

    def __init__(self, urls):
        self.urls = urls

    def fetch(self, url, max_bytes):
        return self.urls[url]

    def fetch_file(self, url, dest, max_bytes):
        write = self.urls[url]
        with open(dest, "wb") as f:
            f.write(write)
        return ar.sha256_bytes(write), len(write)


@unittest.skipIf(GPG is None, "gpg is not installed here")
class RealGpg(unittest.TestCase):
    """Real gpg against throwaway keys: an inline-signed (binary, not detached) checksums file."""

    def gnupg_home(self):
        home = tempfile.mkdtemp(prefix="g-")   # short: gpg-agent sockets live in the home
        os.chmod(home, 0o700)
        self.addCleanup(self.kill_agent, home)
        return home

    @staticmethod
    def kill_agent(home):
        try:
            subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            pass
        shutil.rmtree(home, ignore_errors=True)

    def make_key(self, uid):
        home = self.gnupg_home()
        r = subprocess.run([GPG, "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
                            "--quick-gen-key", uid, "default", "default", "never"], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        colons = subprocess.run([GPG, "--homedir", home, "--batch", "--with-colons", "--list-keys"], capture_output=True).stdout.decode()
        fpr = next(l.split(":")[9] for l in colons.splitlines() if l.startswith("fpr"))
        pub = subprocess.run([GPG, "--homedir", home, "--batch", "--armor", "--export", fpr], capture_output=True).stdout
        return home, fpr, pub

    def sign_inline(self, home, fpr, data):
        d = tempfile.mkdtemp(prefix="s-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        src = os.path.join(d, "sha256sum.txt")
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run([GPG, "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "-z", "0",
                            "--local-user", fpr, "--output", src + ".gpg", "--sign", src], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        with open(src + ".gpg", "rb") as f:
            return f.read()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.signer, self.fpr, self.pub = self.make_key("Signer <signer@example.com>")
        self.sums = sums_text(hexsha(ARCHIVE))
        self.signed = self.sign_inline(self.signer, self.fpr, self.sums)
        self.urls = {URL: ARCHIVE, SUMS: self.sums, SIGNED: self.signed, KEY_URL: self.pub}
        self.work = os.path.join(self.tmp.name, "work")

    def entry(self, fpr=None):
        return signed_entry(gpg_fingerprint=fpr or self.fpr)

    def acquire(self, fpr=None):
        return ar.acquire_entry(OfflineRealTools(self.urls), self.entry(fpr), self.work, COMMIT, {})

    def assertSignatureFails(self, code, fpr=None):
        with self.assertRaises(ar.AcquireError) as cm:
            self.acquire(fpr)
        self.assertEqual(cm.exception.code, code, str(cm.exception))

    def test_a_good_inline_signature_is_validsig_and_pinned(self):
        out = self.acquire()
        recs = {n: r for n, r, _local in out.records}
        self.assertEqual(sorted(recs), sorted([NAME, "tool_1.0.0_checksums.txt", "tool_1.0.0_checksums.txt.gpg"]))
        v = recs[NAME]["verification"]
        self.assertEqual(v["key_fingerprint"], self.fpr.upper())
        self.assertEqual(v["key_id"], self.fpr[-16:].lower())
        self.assertEqual(v["tool"], ar.SELF_TOOL)

    def test_a_flipped_byte_in_the_signed_content_fails(self):
        i = self.signed.index(self.sums[10:30])
        bad = bytearray(self.signed)
        bad[i + 5] ^= 1
        self.urls[SIGNED] = bytes(bad)
        self.assertSignatureFails("SIGNATURE_INVALID")

    def test_a_flipped_byte_in_the_plain_file_fails_the_equality(self):
        bad = bytearray(self.sums)
        bad[3] ^= 1
        self.urls[SUMS] = bytes(bad)
        self.assertSignatureFails("CHECKSUMS_MISMATCH")

    def test_another_key_signing_fails(self):
        other_home, other_fpr, _ = self.make_key("Other <other@example.com>")
        self.urls[SIGNED] = self.sign_inline(other_home, other_fpr, self.sums)
        self.assertSignatureFails("SIGNATURE_INVALID")

    def test_a_pin_that_is_not_the_key_file(self):
        self.assertSignatureFails("KEY_FINGERPRINT_MISMATCH", fpr="0" * 40)

    def test_a_signed_file_that_is_not_signed(self):
        self.urls[SIGNED] = self.sums
        self.assertSignatureFails("SIGNATURE_INVALID")


class UserAgent(unittest.TestCase):
    """grype.anchore.io's CDN answers 403 to urllib's default User-Agent (measured
    2026-11-22), so every real fetch names this client."""

    def test_every_fetch_sends_our_user_agent(self):
        seen = []

        class Opener:
            def open(self, req, timeout=None):
                seen.append(req)
                return io.BytesIO(b"{}")

        real = ar.urllib.request.build_opener
        ar.urllib.request.build_opener = lambda *handlers: Opener()
        try:
            ar.Tools._open("https://example.invalid/latest.json")
        finally:
            ar.urllib.request.build_opener = real
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].get_header("User-agent"), ar.USER_AGENT)
        self.assertEqual(seen[0].full_url, "https://example.invalid/latest.json")


if __name__ == "__main__":
    unittest.main()
