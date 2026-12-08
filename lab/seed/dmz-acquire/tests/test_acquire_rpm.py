"""Tests for bin/acquire_rpm.py (story P1-F2-S3).

    python3 -m unittest discover -s tests -v       # in the acquire project (the pipeline's unit-tests job)

A fake repository stands in for the network, dnf, rpm, rpmkeys and gpg. It
serves real repomd.xml, primary.xml.gz and updateinfo.xml.gz built here, so the
parsing and hashing code runs on real data, including tampered files. Each way
a file can be wrong has a test that must fail with its ERROR code. Where gpg
is installed, a few tests use the real thing against a throwaway key. The
records are also checked against catalog/schema/acquisition-record.schema.json
when that file and jsonschema are present.
"""
import contextlib
import gzip
import hashlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import acquire_rpm as ar  # noqa: E402
import drop  # noqa: E402
import ledger  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None
zstd = zstandard = None
try:
    from compression import zstd
except ImportError:
    try:
        import zstandard
    except ImportError:
        pass
try:
    import rpm as rpm_module
except ImportError:
    rpm_module = None

COMMIT = "0123456789abcdef0123456789abcdef01234567"
REPO = "https://repo.example.com/el10/AppStream/x86_64/os/"
KEY_URL = "https://repo.example.com/RPM-GPG-KEY-example"
FPR = "EE6D2F6A5F0A1C37B1D5E9A4A1B2C3D4C2A1E572"
SUBFPR = "0123456789ABCDEF0123456789ABCDEF0A0B0C0D"
OTHER_FPR = "AAAA2F6A5F0A1C37B1D5E9A4A1B2C3D4C2A1FFFF"
KEY_ID8 = "c2a1e572"
KEY_FILE = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfake\n-----END PGP PUBLIC KEY BLOCK-----\n"
META_FPR = "BBBB2F6A5F0A1C37B1D5E9A4A1B2C3D4C2A1B0B0"
META_URL = "https://repo.example.com/RPM-GPG-KEY-example-metadata"
META_KEY_FILE = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfake metadata key\n-----END PGP PUBLIC KEY BLOCK-----\n"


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
                     f"VALIDSIG {SUBFPR} 2026-11-01 1793000000 0 4 0 1 10 00 {FPR}")
OTHER_STATUS = status("NEWSIG", f"ERRSIG {OTHER_FPR[-16:]} 1 10 00 1793000000 9 {OTHER_FPR}", f"NO_PUBKEY {OTHER_FPR[-16:]}")
BAD_STATUS = status("NEWSIG", f"BADSIG {FPR[-16:]} Example")
META_STATUS = status("NEWSIG", f"KEY_CONSIDERED {META_FPR} 0", f"GOODSIG {META_FPR[-16:]} Example metadata",
                     f"VALIDSIG {META_FPR} 2026-11-01 1793000000 0 4 0 1 10 00 {META_FPR}")


def good_kv(path, key_id=KEY_ID8):
    return (f"{path}:\n    Header V4 RSA/SHA256 Signature, key ID {key_id}: OK\n    Header SHA256 digest: OK\n"
            f"    Header SHA1 digest: OK\n    Payload SHA256 digest: OK\n"
            f"    V4 RSA/SHA256 Signature, key ID {key_id}: OK\n    MD5 digest: OK\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Pkg:
    def __init__(self, name, ver, rel, arch="x86_64", epoch=0, size_lie=None):
        self.name, self.epoch, self.ver, self.rel, self.arch = name, epoch, ver, rel, arch
        self.data = f"rpm {name} {epoch} {ver} {rel} {arch}".encode() * 20
        self.fname = f"{name}-{ver}-{rel}.{arch}.rpm"
        self.href = f"Packages/{name[0]}/{self.fname}"
        self.size_lie = size_lie

    @property
    def pin(self):
        return f"{self.name}-{self.epoch}:{self.ver}-{self.rel}.{self.arch}" if self.epoch else \
            f"{self.name}-{self.ver}-{self.rel}.{self.arch}"

    @property
    def key(self):
        return (self.name, self.epoch, self.ver, self.rel, self.arch)

    def xml(self):
        # epoch 0 is written as epoch="0" by createrepo_c
        return (f'<package type="rpm"><name>{self.name}</name><arch>{self.arch}</arch>'
                f'<version epoch="{self.epoch}" ver="{self.ver}" rel="{self.rel}"/>'
                f'<checksum type="sha256" pkgid="YES">{sha(self.data)}</checksum><summary>s</summary>'
                f'<size package="{self.size_lie or len(self.data)}" installed="1" archive="1"/>'
                f'<location href="{self.href}"/></package>')


def build_primary(pkgs):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<metadata xmlns="http://linux.duke.edu/metadata/common" '
            f'xmlns:rpm="http://linux.duke.edu/metadata/rpm" packages="{len(pkgs)}">'
            + "".join(p.xml() for p in pkgs) + "</metadata>").encode()


def build_updateinfo(advisories):
    """advisories: {id: [Pkg...]}"""
    body = ""
    for uid, pkgs in advisories.items():
        body += (f"<update from='x' status='stable' type='security' version='1'><id>{uid}</id><title>t</title>"
                 "<references/><pkglist><collection short='el10'><name>el10</name>"
                 + "".join(f'<package name="{p.name}" version="{p.ver}" release="{p.rel}" epoch="{p.epoch}" arch="{p.arch}" src="x.src.rpm">'
                           f"<filename>{p.fname}</filename></package>" for p in pkgs)
                 + "</collection></pkglist></update>")
    return f'<?xml version="1.0"?><updates>{body}</updates>'.encode()


def data_xml(kind, href, packed, plain, ctype="sha256"):
    return (f'<data type="{kind}"><checksum type="{ctype}">{sha(packed)}</checksum>'
            f'<open-checksum type="{ctype}">{sha(plain)}</open-checksum><location href="{href}"/>'
            f'<timestamp>1</timestamp><size>{len(packed)}</size><open-size>{len(plain)}</open-size></data>')


def build_repomd(datas):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<repomd xmlns="http://linux.duke.edu/metadata/repo" '
            'xmlns:rpm="http://linux.duke.edu/metadata/rpm"><revision>1795285225</revision>'
            + "".join(datas) + "</repomd>").encode()


class FakeTools:
    """The network, dnf, rpm, rpmkeys and gpg against a prepared repository. Attributes break one thing."""

    def __init__(self):
        self.urls = {}                 # url -> bytes; anything else is a 404
        self.listing = listing()
        self.verify_status = GOOD_STATUS
        self.listings = {}             # key file basename -> listing, when it differs from self.listing
        self.verify_by_home = {}       # gnupg home basename -> status, when it differs from self.verify_status
        self.files = {}                # file name -> bytes dnf writes
        self.dl_fail = False
        self.dl_extra = {}             # extra files dnf writes
        self.header = {}               # file name -> header NEVRA text, when it differs from the right one
        self.k = {}                    # file name -> (rc, stdout, stderr) for -K
        self.kv = {}                   # file name -> (rc, stdout, stderr) for -Kv
        self.downloads, self.fetched, self.imports = [], [], []
        self.fail_times = {}           # url -> how many FETCH_FAILED errors come before it is served
        self.short = {}                # url -> how many cut-off bodies come before the whole one
        self.sleeps = []               # what the retry code asked to wait; nothing really sleeps
        self.lock = threading.Lock()   # fetch_file and sleep run in worker threads

    # versions
    def rpm_version(self):
        return "4.19.1.1"

    def dnf_version(self):
        return "4.20.0"

    def gpg_version(self):
        return "2.4.7"

    # network
    def fetch(self, url, max_bytes):
        self.fetched.append(url)
        if url not in self.urls:
            raise ar.NotFound(f"{url}: HTTP 404")
        if len(self.urls[url]) > max_bytes:
            raise ar.AcquireError("FETCH_FAILED", f"{url}: more than {max_bytes} bytes")
        return self.urls[url]

    def fetch_file(self, url, dest, max_bytes):
        with self.lock:
            self.fetched.append(url)
            if url not in self.urls:
                raise ar.NotFound(f"{url}: HTTP 404")
            if self.fail_times.get(url, 0) > 0:
                self.fail_times[url] -= 1
                raise ar.AcquireError("FETCH_FAILED", f"{url}: connection reset")
            cut = self.short.get(url, 0) > 0
            if cut:
                self.short[url] -= 1
        data = self.urls[url][:max_bytes + 1]
        if cut:
            data = data[:len(data) // 2]
        with open(dest, "wb") as f:
            f.write(data)
        return ar.sha256_bytes(data), len(data)

    def sleep(self, seconds):
        with self.lock:
            self.sleeps.append(seconds)

    # gpg and rpmkeys
    def show_keys(self, home, keyfile):
        return self.listings.get(os.path.basename(keyfile), self.listing)

    def gpg_import(self, home, keyfile):
        self.imports.append(("gpg", home))

    def rpmkeys_import(self, dbpath, keyfile):
        self.imports.append(("rpmkeys", dbpath))

    def gpg_verify(self, home, sigfile, datafile):
        return self.verify_by_home.get(os.path.basename(home), self.verify_status)

    # dnf
    def dnf_download(self, rid, repo_url, cachedir, destdir, nevras):
        self.downloads.append((rid, repo_url, list(nevras)))
        if self.dl_fail:
            raise ar.AcquireError("DOWNLOAD_FAILED", "dnf exited 1: Cannot download")
        for n in nevras:
            fname = next(f for f, (_, pkg) in self.catalog.items() if pkg.key == ar.parse_nevra(n))
            if fname in self.files:
                with open(os.path.join(destdir, fname), "wb") as f:
                    f.write(self.files[fname])
        for fname, data in self.dl_extra.items():
            with open(os.path.join(destdir, fname), "wb") as f:
                f.write(data)

    # rpm
    def rpm_header_nevra(self, dbpath, path):
        name = os.path.basename(path)
        if name in self.header:
            return self.header[name]
        pkg = self.catalog[name][1]
        return f"{pkg.name}|{pkg.epoch}|{pkg.ver}|{pkg.rel}|{pkg.arch}"

    def rpmkeys_check(self, dbpath, path, verbose):
        name = os.path.basename(path)
        table = self.kv if verbose else self.k
        if name in table:
            return table[name]
        return 0, (good_kv(path) if verbose else f"{path}: digests signatures OK\n"), ""


class Repo:
    """A repository: its packages, optional advisories, and the FakeTools serving it."""

    def __init__(self, pkgs, advisories=None, primary_ext="gz", signed=True, extra_types=()):
        self.pkgs, self.tools = pkgs, FakeTools()
        t = self.tools
        t.catalog = {p.fname: (p.pin, p) for p in pkgs}
        t.files = {p.fname: p.data for p in pkgs}
        plain = build_primary(pkgs)
        self.primary_name = f"repodata/aaaa-primary.xml.{primary_ext}"
        packed = self.compress(plain, primary_ext)
        datas = [data_xml("primary", self.primary_name, packed, plain)]
        t.urls[REPO + self.primary_name] = packed
        self.updateinfo_name = None
        if advisories is not None:
            plain_u = build_updateinfo(advisories)
            packed_u = self.compress(plain_u, "gz")
            self.updateinfo_name = "repodata/bbbb-updateinfo.xml.gz"
            datas.append(data_xml("updateinfo", self.updateinfo_name, packed_u, plain_u))
            t.urls[REPO + self.updateinfo_name] = packed_u
        for kind in extra_types:   # e.g. modules
            plain_m = b"---\nmodules\n"
            name = f"repodata/cccc-{kind}.yaml.gz"
            packed_m = self.compress(plain_m, "gz")
            datas.append(data_xml(kind, name, packed_m, plain_m))
            t.urls[REPO + name] = packed_m
        self.repomd = build_repomd(datas)
        t.urls[REPO + "repodata/repomd.xml"] = self.repomd
        if signed:
            t.urls[REPO + "repodata/repomd.xml.asc"] = b"-----BEGIN PGP SIGNATURE-----\nfake\n-----END PGP SIGNATURE-----\n"
        t.urls[KEY_URL] = KEY_FILE

    @staticmethod
    def compress(data, ext):
        if ext == "gz":
            return gzip.compress(data)
        if ext == "xml":
            return data
        if ext == "zst":
            if zstd is not None:
                return zstd.compress(data)
            if zstandard is not None:
                return zstandard.ZstdCompressor().compress(data)
            return data   # no module: the bytes only have to hash right for the DECOMPRESS_UNSUPPORTED test
        raise ValueError(ext)


def entry(pkgs, id_="example-appstream", advisories=None, **ver):
    e = {"id": id_, "ecosystem": "rpm",
         "source": {"repo_url": REPO, "packages": [p.pin if isinstance(p, Pkg) else p for p in pkgs]},
         "verification": {"method": "gpg", "gpg_fingerprint": FPR, "gpg_key_url": KEY_URL}}
    if advisories:
        e["source"]["advisories"] = advisories
    e["verification"].update(ver)
    return e


NGINX_OLD = lambda: Pkg("nginx", "1.26.3", "15.el10", epoch=2)       # noqa: E731
NGINX_NEW = lambda: Pkg("nginx", "1.26.3", "16.el10", epoch=2)       # noqa: E731
JQ = lambda: Pkg("jq", "1.7.1", "13.el10")                           # noqa: E731


META_VER = {"metadata_gpg_fingerprint": META_FPR, "metadata_gpg_key_url": META_URL}


def pin_metadata_key(tools):
    """Serve the metadata key, and make gnupg-meta say the metadata key signed repomd.xml."""
    tools.urls[META_URL] = META_KEY_FILE
    tools.listings["pinned-metadata-key.asc"] = listing((META_FPR,), ())
    tools.verify_by_home["gnupg-meta"] = META_STATUS


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old, self.new, self.jq = NGINX_OLD(), NGINX_NEW(), JQ()
        self.fix = Pkg("nginx-mod-stream", "1.26.3", "16.el10", epoch=2)   # in the advisory, never pinned
        self.repo = Repo([self.old, self.new, self.jq],
                         advisories={"ALSA-2026:100744": [self.new, self.fix], "ALSA-2026:1": [self.jq]})
        self.tools = self.repo.tools
        self.work = os.path.join(self.tmp.name, "work")
        self.records = os.path.join(self.tmp.name, "records")

    def entry(self, **kw):
        return entry([self.old, self.new, self.jq], **kw)

    def acquire(self, e=None):
        return ar.acquire_repo(self.tools, e or self.entry(), self.work, COMMIT, {})

    def assertFails(self, code, fn, *args):
        with self.assertRaises(ar.AcquireError) as cm:
            fn(*args)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return cm.exception

    def assertValid(self, rec):
        if jsonschema is None or not os.path.exists(SCHEMA):
            return
        with open(SCHEMA, encoding="utf-8") as f:
            errors = list(jsonschema.Draft202012Validator(json.load(f)).iter_errors(rec))
        self.assertEqual([e.message for e in errors], [])

    def codes(self, out):
        return sorted(c for c, _, _ in out.errors)


class Nevra(unittest.TestCase):
    def test_parse_with_and_without_epoch(self):
        self.assertEqual(ar.parse_nevra("nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64"),
                         ("nginx", 2, "1.26.3", "16.el10_3.3.alma.1", "x86_64"))
        self.assertEqual(ar.parse_nevra("jq-1.7.1-13.el10_3.x86_64"), ("jq", 0, "1.7.1", "13.el10_3", "x86_64"))
        self.assertEqual(ar.parse_nevra("perl-DBD-Pg-3.18.0-1.el10.noarch"), ("perl-DBD-Pg", 0, "3.18.0", "1.el10", "noarch"))
        self.assertEqual(ar.parse_nevra("a-b-0:1-2.x86_64"), ("a-b", 0, "1", "2", "x86_64"))

    def test_epoch_zero_and_absent_are_the_same_build(self):
        self.assertEqual(ar.parse_nevra("jq-0:1.7.1-13.el10.x86_64"), ar.parse_nevra("jq-1.7.1-13.el10.x86_64"))
        self.assertEqual(ar.nevra_text(("jq", 0, "1.7.1", "13", "x86_64")), "jq-1.7.1-13.x86_64")
        self.assertEqual(ar.nevra_text(("jq", 2, "1.7.1", "13", "x86_64")), "jq-2:1.7.1-13.x86_64")

    def test_not_a_nevra(self):
        for bad in ("nginx", "nginx-1.0", "", "nginx-1.0-1"):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.parse_nevra(bad)
            self.assertEqual(cm.exception.code, "BAD_ENTRY")


class Evr(unittest.TestCase):
    CASES = [  # (a, b, expected) as (epoch, version, release)
        ((0, "1.0", "1"), (0, "1.0", "2"), -1),
        ((0, "1.10", "1"), (0, "1.9", "1"), 1),
        ((1, "0.1", "1"), (0, "9.9", "9"), 1),
        ((0, "1.0", "1.el10"), (0, "1.0", "1.el10"), 0),
        ((0, "1.0~rc1", "1"), (0, "1.0", "1"), -1),
        ((0, "1.0^git1", "1"), (0, "1.0", "1"), 1),
        ((0, "1.0^git1", "1"), (0, "1.0.1", "1"), -1),
        ((0, "1.0a", "1"), (0, "1.0", "1"), 1),
        ((0, "1.0", "16.el10_3.3.alma.1"), (0, "1.0", "16.el10_3.2.alma.1"), 1),
        ((0, "010", "1"), (0, "10", "1"), 0),
        ((0, "1.0", "1"), (0, "1_0", "1"), 0),
        ((0, "a", "1"), (0, "1", "1"), -1),
    ]

    def test_builtin_rpmvercmp(self):
        for a, b, want in self.CASES:
            self.assertEqual(self._builtin(a, b), want, (a, b))

    @staticmethod
    def _builtin(a, b):
        old, ar.USE_RPM = ar.USE_RPM, False
        try:
            return ar.compare_evr(a, b)
        finally:
            ar.USE_RPM = old

    @unittest.skipIf(rpm_module is None, "python3-rpm is not installed here")
    def test_builtin_agrees_with_rpm_labelcompare(self):
        for a, b, want in self.CASES:
            self.assertEqual(self._builtin(a, b), want, (a, b))
            self.assertEqual(ar.compare_evr(a, b), want, ("labelCompare", a, b))   # USE_RPM is on by default

    def test_epoch_beats_version(self):
        self.assertEqual(self._builtin((2, "1", "1"), (1, "9", "9")), 1)


class KeyAndSignatureChecks(unittest.TestCase):
    # OpenPGP v6: 64-hex fingerprints; the key ID comes from the HEAD of the fingerprint.
    V6 = "A1B2C3D4E5F60718" + "293A4B5C6D7E8F90" + "0123456789ABCDEF" + "FEDCBA9876543210"

    def test_key_ids_v4_and_v6(self):
        self.assertEqual(ar.key_ids(FPR), (FPR[-16:].lower(), FPR[-8:].lower()))
        self.assertEqual(ar.key_ids(self.V6), (self.V6[:16].lower(), self.V6[8:16].lower()))
        self.assertEqual(ar.key_ids(self.V6), ("a1b2c3d4e5f60718", "e5f60718"))

    def test_parse_key_listing_v6(self):
        self.assertEqual(ar.parse_key_listing(listing((self.V6,), ()), self.V6), [self.V6[:16].lower()])

    def test_kv_output_v6_uses_the_head(self):
        ids = ar.parse_key_listing(listing((self.V6,), ()), self.V6)
        self.assertEqual(ar.check_kv_output(0, good_kv("/t/a.rpm", self.V6[8:16].lower()), ids), "e5f60718")
        with self.assertRaises(ar.AcquireError) as cm:
            ar.check_kv_output(0, good_kv("/t/a.rpm", self.V6[-8:].lower()), ids)   # the old tail form
        self.assertEqual(cm.exception.code, "SIGNATURE_INVALID")

    def test_metadata_signature_v6(self):
        st = status(f"VALIDSIG {self.V6} 2026-11-01 1793000000 0 6 0 1 10 00 {self.V6}")
        self.assertEqual(ar.check_metadata_signature(st, self.V6), ("pinned-key", self.V6[:16].lower()))

    def test_fpr_re_takes_64_hex(self):
        self.assertTrue(ar.FPR_RE.match(self.V6))
        self.assertFalse(ar.FPR_RE.match(self.V6[:50]))
        self.assertFalse(ar.FPR_RE.match(self.V6.lower()))

    def test_key_ids_of_primary_and_subkey(self):
        self.assertEqual(ar.parse_key_listing(listing(), FPR), [FPR[-16:].lower(), SUBFPR[-16:].lower()])

    def test_wrong_fingerprint(self):
        with self.assertRaises(ar.AcquireError) as cm:
            ar.parse_key_listing(listing((OTHER_FPR,)), FPR)
        self.assertEqual(cm.exception.code, "KEY_FINGERPRINT_MISMATCH")

    def test_subkey_fingerprint_is_not_the_pin(self):
        with self.assertRaises(ar.AcquireError) as cm:
            ar.parse_key_listing(listing((OTHER_FPR,), (FPR,)), FPR)
        self.assertEqual(cm.exception.code, "KEY_FINGERPRINT_MISMATCH")

    def test_two_primary_keys(self):
        with self.assertRaises(ar.AcquireError) as cm:
            ar.parse_key_listing(listing((FPR, OTHER_FPR)), FPR)
        self.assertEqual(cm.exception.code, "KEY_FINGERPRINT_MISMATCH")
        self.assertIn("2 primary keys", str(cm.exception))

    def test_status_lines(self):
        self.assertEqual(ar.check_metadata_signature(GOOD_STATUS, FPR), ("pinned-key", SUBFPR[-16:].lower()))
        self.assertEqual(ar.check_metadata_signature(OTHER_STATUS, FPR), ("other-key", None))
        for bad in (BAD_STATUS, status(f"VALIDSIG {OTHER_FPR} 2026-11-01 1 0 4 0 1 10 00 {OTHER_FPR}"), "",
                    status("EXPKEYSIG 1234 x"), status("NODATA 1")):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.check_metadata_signature(bad, FPR)
            self.assertEqual(cm.exception.code, "METADATA_SIGNATURE_INVALID")

    def test_k_output(self):
        ar.check_k_output(0, "/t/a.rpm: digests signatures OK\n", "")
        for rc, out in ((0, "/t/a.rpm: digests OK\n"), (1, "/t/a.rpm: digests SIGNATURES NOT OK\n"),
                        (1, "/t/a.rpm: digests signatures OK\n"), (1, "")):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.check_k_output(rc, out, "error: signature tag[4]: BAD")
            self.assertEqual(cm.exception.code, "SIGNATURE_INVALID")

    def test_kv_output(self):
        ids = [FPR[-16:].lower()]
        self.assertEqual(ar.check_kv_output(0, good_kv("/t/a.rpm"), ids), KEY_ID8)
        nokey = good_kv("/t/a.rpm").replace(": OK", ": NOKEY", 2)
        for rc, out in ((1, nokey), (0, good_kv("/t/a.rpm", "deadbeef")), (0, "/t/a.rpm:\n    MD5 digest: OK\n")):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.check_kv_output(rc, out, ids)
            self.assertEqual(cm.exception.code, "SIGNATURE_INVALID")


class Acquire(Base):
    def test_happy_path(self):
        out = self.acquire(self.entry(advisories=["ALSA-2026:100744"]))
        self.assertEqual(out.errors, [])
        names = sorted(n for n, _, _ in out.records)
        self.assertEqual(names, sorted([self.old.fname + ".json", self.new.fname + ".json", self.jq.fname + ".json",
                                        "repomd.xml.json", "repomd.xml.asc.json", "bbbb-updateinfo.xml.gz.json",
                                        "aaaa-primary.xml.gz.json", "gpg-key.json"]))
        recs = {n: r for n, r, _ in out.records}
        r = recs[self.new.fname + ".json"]
        self.assertEqual((r["nevra"], r["digest"], r["size_bytes"], r["source_url"]),
                         (self.new.pin, "sha256:" + sha(self.new.data), len(self.new.data), REPO + self.new.href))
        self.assertEqual(r["verification"], {
            "method": "gpg", "result": "verified", "tool": {"name": "rpm", "version": "4.19.1.1"}, "key_url": KEY_URL,
            "key_fingerprint": FPR, "key_id": KEY_ID8,
            "checked_against": "repodata/repomd.xml revision 1795285225, signed with the pinned key"})
        self.assertEqual(r["repo_metadata"], {"revision": "1795285225", "repomd_sha256": ar.sha256_bytes(self.repo.repomd),
                                              "signature": "pinned-key"})
        self.assertEqual(r["tool"], {"name": "dnf", "version": "4.20.0"})
        self.assertEqual(recs[self.jq.fname + ".json"]["nevra"], "jq-1.7.1-13.el10.x86_64")
        m = recs["repomd.xml.json"]
        self.assertEqual((m["metadata_type"], m["verification"]["method"], m["verification"]["result"], m["tool"]),
                         ("repomd", "gpg", "verified", ar.SELF_TOOL))
        self.assertEqual(m["verification"]["key_id"], SUBFPR[-16:].lower())
        self.assertEqual(recs["repomd.xml.asc.json"]["metadata_type"], "repomd-signature")
        u = recs["bbbb-updateinfo.xml.gz.json"]
        self.assertEqual((u["metadata_type"], u["verification"]["method"], u["verification"]["result"]),
                         ("updateinfo", "repo-metadata", "verified"))
        self.assertIn(ar.sha256_bytes(self.repo.repomd).split(":")[1], u["verification"]["checked_against"])
        for _, rec, _ in out.records:
            self.assertValid(rec)
            if rec["ecosystem"] == "evidence":
                continue
            self.assertNotIn("nevra" if "metadata_type" in rec else "metadata_type", rec)
        self.assertEqual(out.advisories, [
            f"ADVISORY ALSA-2026:100744 example-appstream: fixed {self.new.pin}, before {self.old.pin}"])
        # one dnf call for the whole entry, with exactly the pins
        self.assertEqual(self.tools.downloads, [("acq-example-appstream", REPO, [self.old.pin, self.new.pin, self.jq.pin])])

    def test_key_record_added_with_new_packages(self):
        out = self.acquire()
        keys = [(n, r, p) for n, r, p in out.records if r["ecosystem"] == "evidence"]
        self.assertEqual(len(keys), 1)
        name, rec, local = keys[0]
        self.assertEqual((name, rec["evidence_role"], rec["product_id"]), ("gpg-key.json", "gpg-key", "example-appstream"))
        self.assertEqual(rec["digest"], "sha256:" + sha(KEY_FILE))
        self.assertEqual(rec["verification"], {"method": "gpg", "result": "verified", "tool": {"name": "gpg", "version": "2.4.7"},
                                               "key_url": KEY_URL, "key_fingerprint": FPR})
        self.assertEqual(os.path.basename(local), "pinned-key.asc")
        self.assertValid(rec)

    def test_no_key_record_when_every_pin_skipped(self):
        skip = frozenset(p.pin for p in (self.old, self.new, self.jq))
        out = ar.acquire_repo(self.tools, self.entry(), self.work, COMMIT, {}, skip=skip)
        self.assertEqual([n for n, _, _ in out.records if "gpg-key" in n], [])

    def test_key_record_is_not_counted_as_a_package(self):
        out = self.acquire()
        rec = {n: r for n, r, _ in out.records}["gpg-key.json"]
        self.assertNotIn("nevra", rec)
        self.assertEqual(sum("nevra" in r for _, r, _ in out.records), 3)

    def test_primary_has_a_record(self):
        out = self.acquire()
        recs = {n: r for n, r, _ in out.records}
        p = recs["aaaa-primary.xml.gz.json"]
        self.assertEqual(p["metadata_type"], "primary")
        self.assertEqual(p["source_url"], REPO + self.repo.primary_name)
        self.assertEqual(p["digest"], "sha256:" + sha(self.repo.tools.urls[REPO + self.repo.primary_name]))
        self.assertEqual(p["verification"]["method"], "repo-metadata")
        self.assertEqual(p["verification"]["result"], "verified")
        self.assertValid(p)

    def test_job_info_in_records(self):
        out = ar.acquire_repo(self.tools, self.entry(), self.work, COMMIT,
                              {"CI_PIPELINE_ID": "7", "CI_JOB_ID": "42", "CI_JOB_URL": "https://g/j/42", "CI_RUNNER_DESCRIPTION": "r"})
        self.assertEqual(out.records[0][1]["job"], {"pipeline_id": 7, "job_id": 42, "job_url": "https://g/j/42", "runner": "r"})

    def test_modules_and_other_data_files(self):
        repo = Repo([self.jq], advisories={}, extra_types=("modules",))
        out = ar.acquire_repo(repo.tools, entry([self.jq]), self.work, COMMIT, {})
        types = sorted(r.get("metadata_type", r.get("evidence_role", "package")) for _, r, _ in out.records)
        self.assertEqual(types, ["gpg-key", "modules", "package", "primary", "repomd", "repomd-signature", "updateinfo"])
        self.assertNotIn(REPO + "repodata/aaaa-filelists.xml.gz", repo.tools.fetched)

    def test_epochless_pin_matches_epoch_zero_and_explicit_epoch_matches(self):
        self.assertEqual(self.acquire().errors, [])
        e = entry(["jq-0:1.7.1-13.el10.x86_64"])
        out = ar.acquire_repo(self.tools, e, self.work + "-2", COMMIT, {})
        self.assertEqual(out.errors, [])
        self.assertEqual(out.records[0][1]["nevra"], "jq-0:1.7.1-13.el10.x86_64")

    def test_pin_with_the_wrong_epoch_is_not_in_the_repo(self):
        e = entry(["nginx-1:1.26.3-16.el10.x86_64"])
        self.assertFails("PACKAGE_NOT_IN_REPO", ar.acquire_repo, self.tools, e, self.work, COMMIT, {})

    def test_other_key_signature_is_https_only(self):
        self.tools.verify_status = OTHER_STATUS
        out = self.acquire()
        self.assertEqual(out.errors, [])
        recs = {n: r for n, r, _ in out.records}
        self.assertNotIn("repomd.xml.asc.json", recs)
        self.assertEqual(recs["repomd.xml.json"]["verification"]["result"], "https-only")
        self.assertEqual(recs["repomd.xml.json"]["verification"]["method"], "https")
        self.assertEqual(recs["bbbb-updateinfo.xml.gz.json"]["verification"]["result"], "https-only")
        self.assertEqual(recs[self.jq.fname + ".json"]["repo_metadata"]["signature"], "other-key")
        self.assertEqual(recs[self.jq.fname + ".json"]["verification"]["result"], "verified")   # the package's own signature
        for _, rec, _ in out.records:
            self.assertValid(rec)

    def test_unsigned_metadata_is_https_only(self):
        del self.tools.urls[REPO + "repodata/repomd.xml.asc"]
        out = self.acquire()
        self.assertEqual(out.errors, [])
        recs = {n: r for n, r, _ in out.records}
        self.assertNotIn("repomd.xml.asc.json", recs)
        self.assertEqual(recs["repomd.xml.json"]["repo_metadata"]["signature"], "unsigned")
        self.assertEqual(recs["repomd.xml.json"]["verification"]["method"], "https")
        for _, rec, _ in out.records:
            self.assertValid(rec)

    def test_zst_primary(self):
        if zstd is None and zstandard is None:
            self.skipTest("no zstd module here")
        repo = Repo([self.jq], primary_ext="zst")
        out = ar.acquire_repo(repo.tools, entry([self.jq]), self.work, COMMIT, {})
        self.assertEqual(out.errors, [])

    def test_zst_without_a_module_is_coded(self):
        if zstd is not None or zstandard is not None:
            self.skipTest("a zstd module is installed here")
        repo = Repo([self.jq], primary_ext="zst")
        self.assertFails("DECOMPRESS_UNSUPPORTED", ar.acquire_repo, repo.tools, entry([self.jq]), self.work, COMMIT, {})

    def test_uncompressed_primary(self):
        repo = Repo([self.jq], primary_ext="xml")
        self.assertEqual(ar.acquire_repo(repo.tools, entry([self.jq]), self.work, COMMIT, {}).errors, [])


class V6Entry(Base):
    def test_64_hex_pin_passes_the_entry_check(self):
        v6 = KeyAndSignatureChecks.V6
        # the key file still lists the v4 key, so the run gets past the entry check and stops at the pin
        self.assertFails("KEY_FINGERPRINT_MISMATCH", self.acquire, self.entry(gpg_fingerprint=v6))
        self.assertFails("METHOD_NOT_SUPPORTED", self.acquire, self.entry(gpg_fingerprint=v6[:50]))


class MetadataKey(Base):
    """#58: a separate, pinned key for repomd.xml.asc. It must verify; it never falls back to other-key."""

    def setUp(self):
        super().setUp()
        pin_metadata_key(self.tools)

    def entry(self, **kw):
        return super().entry(**META_VER, **kw)

    def by_name(self, out):
        return {n: r for n, r, _ in out.records}

    def homes(self, kind):
        return [os.path.basename(h) for k, h in self.tools.imports if k == kind]

    def test_pinned_metadata_key_records_pinned_metadata_key(self):
        out = self.acquire()
        self.assertEqual(out.errors, [])
        recs = self.by_name(out)
        for name, rec in recs.items():
            if rec["ecosystem"] != "evidence":
                self.assertEqual(rec["repo_metadata"]["signature"], "pinned-metadata-key", name)
        m = recs["repomd.xml.json"]
        self.assertEqual((m["metadata_type"], m["verification"]["method"], m["verification"]["result"]),
                         ("repomd", "gpg", "verified"))
        self.assertEqual((m["verification"]["key_fingerprint"], m["verification"]["key_url"]), (META_FPR, META_URL))
        self.assertEqual(m["verification"]["key_id"], META_FPR[-16:].lower())
        s = recs["repomd.xml.asc.json"]
        self.assertEqual(s["metadata_type"], "repomd-signature")
        self.assertEqual((s["verification"]["key_fingerprint"], s["verification"]["key_url"]), (META_FPR, META_URL))
        for name in ("bbbb-updateinfo.xml.gz.json", "aaaa-primary.xml.gz.json"):
            self.assertEqual(recs[name]["verification"]["result"], "verified", name)
        pkg = recs[self.jq.fname + ".json"]
        # the package's own check is still against the package key
        self.assertEqual((pkg["verification"]["key_fingerprint"], pkg["verification"]["key_url"]), (FPR, KEY_URL))
        self.assertTrue(pkg["verification"]["checked_against"].endswith("signed with the pinned metadata key"),
                        pkg["verification"]["checked_against"])
        self.assertEqual(sum("nevra" in r for r in recs.values()), 3)
        for _, rec, _ in out.records:
            self.assertValid(rec)

    def test_metadata_key_is_only_in_its_own_home(self):
        self.acquire()
        self.assertEqual(sorted(self.homes("gpg")), ["gnupg", "gnupg-meta"])
        self.assertEqual(self.homes("rpmkeys"), ["rpmdb"], "only the package key goes in the rpmdb")

    def test_metadata_key_fingerprint_mismatch(self):
        self.tools.listings["pinned-metadata-key.asc"] = listing((OTHER_FPR,), ())
        self.assertFails("METADATA_KEY_MISMATCH", self.acquire)
        self.assertEqual(self.tools.downloads, [])

    def test_metadata_key_file_with_two_primaries_is_a_mismatch(self):
        self.tools.listings["pinned-metadata-key.asc"] = listing((META_FPR, OTHER_FPR), ())
        self.assertFails("METADATA_KEY_MISMATCH", self.acquire)

    def test_package_key_mismatch_keeps_its_own_code(self):
        self.tools.listing = listing((OTHER_FPR,))
        self.assertFails("KEY_FINGERPRINT_MISMATCH", self.acquire)

    def test_pinned_metadata_key_but_signed_by_another_key_fails(self):
        # the package key's home would call this good; only gnupg-meta's answer counts
        self.tools.verify_by_home["gnupg-meta"] = OTHER_STATUS
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire)
        self.assertEqual(self.tools.downloads, [], "nothing is downloaded from a repository whose metadata is not verified")

    def test_pinned_metadata_key_but_signed_by_the_package_key_fails(self):
        self.tools.verify_by_home["gnupg-meta"] = GOOD_STATUS   # a valid signature, by a key that is not the metadata pin
        self.assertFails("METADATA_SIGNATURE_INVALID", self.acquire)

    def test_pinned_metadata_key_but_unsigned_fails(self):
        del self.tools.urls[REPO + "repodata/repomd.xml.asc"]
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire)
        self.assertEqual(self.tools.downloads, [])

    def test_pinned_metadata_key_and_a_bad_signature_is_invalid(self):
        self.tools.verify_by_home["gnupg-meta"] = status("NEWSIG", f"BADSIG {META_FPR[-16:]} Example metadata")
        self.assertFails("METADATA_SIGNATURE_INVALID", self.acquire)

    def test_metadata_fingerprint_without_its_url_is_a_bad_entry(self):
        e = self.entry()
        del e["verification"]["metadata_gpg_key_url"]
        self.assertFails("BAD_ENTRY", self.acquire, e)

    def test_metadata_key_evidence_record(self):
        out = self.acquire()
        recs = {n: (r, p) for n, r, p in out.records if r["ecosystem"] == "evidence"}
        self.assertEqual(sorted(recs), ["gpg-key.json", "gpg-metadata-key.json"])
        rec, local = recs["gpg-metadata-key.json"]
        self.assertEqual((rec["evidence_role"], rec["product_id"], rec["evidence_for"]),
                         ("gpg-metadata-key", "example-appstream", "rpm"))
        self.assertEqual(rec["drop_path"], "evidence/rpm/example-appstream/gpg-metadata-key.asc")
        self.assertEqual(rec["digest"], "sha256:" + sha(META_KEY_FILE))
        self.assertEqual(rec["source_url"], META_URL)
        self.assertEqual(rec["verification"], {"method": "gpg", "result": "verified", "tool": {"name": "gpg", "version": "2.4.7"},
                                               "key_url": META_URL, "key_fingerprint": META_FPR})
        self.assertEqual(os.path.basename(local), "pinned-metadata-key.asc")
        with open(local, "rb") as f:
            self.assertEqual(f.read(), META_KEY_FILE)
        self.assertEqual(recs["gpg-key.json"][0]["digest"], "sha256:" + sha(KEY_FILE), "the package key's evidence is unchanged")
        for r, _ in recs.values():
            self.assertValid(r)

    def test_no_key_evidence_when_every_pin_skipped(self):
        skip = frozenset(p.pin for p in (self.old, self.new, self.jq))
        out = ar.acquire_repo(self.tools, self.entry(), self.work, COMMIT, {}, skip=skip)
        self.assertEqual([r["evidence_role"] for _, r, _ in out.records if r["ecosystem"] == "evidence"], [])

    def test_without_a_metadata_key_nothing_changes(self):
        e = super().entry()   # no metadata pin
        self.assertNotIn("metadata_gpg_fingerprint", e["verification"])
        out = self.acquire(e)
        recs = self.by_name(out)
        self.assertNotIn("gpg-metadata-key.json", recs)
        self.assertEqual({r["repo_metadata"]["signature"] for r in recs.values() if "repo_metadata" in r}, {"pinned-key"})
        self.assertEqual(self.homes("gpg"), ["gnupg"])
        # and another key's signature is still other-key, not a failure
        self.tools.verify_status = OTHER_STATUS
        out = ar.acquire_repo(self.tools, e, self.work + "-2", COMMIT, {})
        self.assertEqual(out.errors, [])
        self.assertEqual(self.by_name(out)["repomd.xml.json"]["repo_metadata"]["signature"], "other-key")


def whole_entry(**ver):
    """A whole-repo entry over Base's repo: every package primary.xml lists, nothing pinned by name."""
    e = {"id": "example-snap", "ecosystem": "rpm",
         "source": {"repo_url": REPO, "whole_repo": True},
         "verification": {"method": "gpg", "gpg_fingerprint": FPR, "gpg_key_url": KEY_URL}}
    e["verification"].update(ver)
    return e


class Sha1Pkg(Pkg):
    def xml(self):
        return super().xml().replace('<checksum type="sha256"', '<checksum type="sha1"')


class WholeRepo(Base):
    """A whole-repo entry: every package primary.xml lists is fetched by its location href, with retries."""

    def setUp(self):
        super().setUp()
        self.serve([self.old, self.new, self.jq])

    def serve(self, pkgs):
        for p in pkgs:
            self.tools.urls[REPO + p.href] = p.data

    def use(self, pkgs, **kw):
        """Replace the repository with one that lists exactly these packages."""
        self.repo = Repo(pkgs, **kw)
        self.tools = self.repo.tools
        self.serve(pkgs)

    def entry(self, **kw):
        return whole_entry(**kw)

    def acquire(self, e=None, sent=None):
        return ar.acquire_repo(self.tools, e or self.entry(), self.work, COMMIT, {}, sent=sent)

    def url(self, p):
        return REPO + p.href

    def package_urls_fetched(self):
        return [u for u in self.tools.fetched if u.endswith(".rpm")]

    def package_records(self, out):
        return {r["nevra"]: r for _, r, _ in out.records if "nevra" in r}

    def test_every_listed_package_is_fetched_and_checked(self):
        out = self.acquire()
        self.assertEqual(out.errors, [])
        recs = self.package_records(out)
        self.assertEqual(set(recs), {self.old.pin, self.new.pin, self.jq.pin})
        self.assertEqual(len([n for n, r, _ in out.records if "nevra" in r]), 3)
        self.assertEqual(self.tools.downloads, [], "no dnf for a whole-repo entry")
        for p in (self.old, self.new, self.jq):
            self.assertIn(self.url(p), self.tools.fetched)
        for rec in recs.values():
            self.assertEqual(rec["tool"], ar.SELF_TOOL)
            self.assertEqual(rec["verification"]["method"], "gpg")
            self.assertEqual(rec["verification"]["key_id"], KEY_ID8)
        self.assertEqual(recs[self.jq.pin]["digest"], "sha256:" + sha(self.jq.data))
        self.assertEqual(recs[self.jq.pin]["size_bytes"], len(self.jq.data))
        self.assertEqual(recs[self.jq.pin]["source_url"], self.url(self.jq))

    def test_records_share_one_snapshot(self):
        out = self.acquire()
        want = {"revision": "1795285225", "repomd_sha256": "sha256:" + sha(self.repo.repomd), "signature": "pinned-key"}
        seen = [r["repo_metadata"] for _, r, _ in out.records if r["ecosystem"] != "evidence"]
        self.assertGreaterEqual(len(seen), 7)   # 3 packages, repomd, its signature, primary, updateinfo
        for meta in seen:
            self.assertEqual(meta, want)

    def test_unsigned_metadata_fails_the_entry(self):
        self.use([self.old, self.new, self.jq], signed=False)
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_other_key_metadata_fails_the_entry(self):
        self.tools.verify_status = OTHER_STATUS
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_bad_metadata_signature_fails(self):
        self.tools.verify_status = BAD_STATUS
        self.assertFails("METADATA_SIGNATURE_INVALID", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_a_pinned_metadata_key_follows_task_6_rules(self):
        pin_metadata_key(self.tools)
        out = self.acquire(self.entry(**META_VER))
        self.assertEqual(out.errors, [])
        sigs = {r["repo_metadata"]["signature"] for _, r, _ in out.records if "repo_metadata" in r}
        self.assertEqual(sigs, {"pinned-metadata-key"})
        self.assertEqual(sorted(n for n, r, _ in out.records if r["ecosystem"] == "evidence"),
                         ["gpg-key.json", "gpg-metadata-key.json"])
        self.tools.verify_by_home["gnupg-meta"] = OTHER_STATUS
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire, self.entry(**META_VER))
        del self.tools.urls[REPO + "repodata/repomd.xml.asc"]
        self.assertFails("METADATA_SIGNATURE_REQUIRED", self.acquire, self.entry(**META_VER))

    def test_download_error_is_retried(self):
        self.tools.fail_times[self.url(self.jq)] = 2
        out = self.acquire()
        self.assertEqual(out.errors, [])
        self.assertIn(self.jq.pin, self.package_records(out))
        self.assertEqual(self.tools.sleeps, [5, 20])

    def test_download_error_after_three_tries_fails_the_package(self):
        self.tools.fail_times[self.url(self.jq)] = 3
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DOWNLOAD_FAILED"])
        self.assertEqual((out.errors[0][1], out.file_failures), (self.jq.pin, 1))
        self.assertEqual(self.tools.sleeps, [5, 20])
        self.assertEqual(set(self.package_records(out)), {self.old.pin, self.new.pin})

    def test_a_404_is_retried_too(self):
        del self.tools.urls[self.url(self.jq)]   # a mirror in the middle of a sync can miss a file for a while
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DOWNLOAD_FAILED"])
        self.assertEqual(self.tools.fetched.count(self.url(self.jq)), 3)
        self.assertEqual(self.tools.sleeps, [5, 20])

    def test_short_file_is_retried(self):
        self.tools.short[self.url(self.jq)] = 1
        out = self.acquire()
        self.assertEqual(out.errors, [])
        self.assertIn(self.jq.pin, self.package_records(out))
        self.assertEqual(self.tools.sleeps, [5])

    def test_file_that_stays_short_fails_the_package(self):
        self.tools.short[self.url(self.jq)] = 3
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DOWNLOAD_FAILED"])
        self.assertEqual(self.tools.sleeps, [5, 20])
        self.assertNotIn(self.jq.fname, os.listdir(os.path.join(self.work, "example-snap", "packages")),
                         "a cut-off file is not left behind")

    def test_wrong_hash_is_not_retried(self):
        self.tools.urls[self.url(self.jq)] = self.jq.data[:-1] + b"X"   # same length
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DIGEST_MISMATCH"])
        self.assertEqual(self.tools.sleeps, [])
        self.assertEqual(self.tools.fetched.count(self.url(self.jq)), 1)
        # the run keeps checking the others (plan call 13); the caller exits 1 on file_failures
        self.assertEqual(set(self.package_records(out)), {self.old.pin, self.new.pin})
        self.assertEqual(out.file_failures, 1)

    def test_longer_file_is_not_retried(self):
        # the stream stops one byte past primary.xml's size, so the extra bytes cannot fill the disk; the hash fails it
        self.tools.urls[self.url(self.jq)] = self.jq.data + b"extra"
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DIGEST_MISMATCH"])
        self.assertEqual(self.tools.sleeps, [])
        self.assertEqual(self.tools.fetched.count(self.url(self.jq)), 1)

    def test_package_signed_by_another_key_fails(self):
        bad = good_kv("/d/x.rpm").replace("Signature, key ID c2a1e572: OK", "Signature, key ID c2a1e572: NOKEY")
        self.tools.kv[self.jq.fname] = (1, bad, "")
        out = self.acquire()
        self.assertEqual((self.codes(out), out.errors[0][1]), (["SIGNATURE_INVALID"], self.jq.pin))
        self.assertEqual(set(self.package_records(out)), {self.old.pin, self.new.pin})

    def test_header_nevra_is_checked_too(self):
        self.tools.header[self.jq.fname] = "jq|0|1.7.2|13.el10|x86_64"
        self.assertEqual(self.codes(self.acquire()), ["NEVRA_MISMATCH"])

    def test_sent_packages_are_skipped(self):
        key = ledger.repo_pin_key("example-snap", self.jq.pin)
        out = self.acquire(sent={key: "drop-20261126-1-rpm"})
        self.assertEqual(out.errors, [])
        self.assertNotIn(self.url(self.jq), self.tools.fetched)
        self.assertEqual(out.skipped, [(self.jq.pin, key, "drop-20261126-1-rpm")])
        self.assertEqual(set(self.package_records(out)), {self.old.pin, self.new.pin})
        names = [n for n, _, _ in out.records]
        for n in ("repomd.xml.json", "repomd.xml.asc.json", "aaaa-primary.xml.gz.json", "gpg-key.json"):
            self.assertIn(n, names)

    def test_nothing_new_still_carries_metadata_and_key(self):
        sent = {ledger.repo_pin_key("example-snap", p.pin): "drop-1" for p in (self.old, self.new, self.jq)}
        out = self.acquire(sent=sent)
        self.assertEqual(out.errors, [])
        self.assertEqual(self.package_records(out), {})
        self.assertEqual(self.package_urls_fetched(), [])
        self.assertEqual(len(out.skipped), 3)
        self.assertEqual(sorted(n for n, _, _ in out.records),
                         ["aaaa-primary.xml.gz.json", "bbbb-updateinfo.xml.gz.json", "gpg-key.json",
                          "repomd.xml.asc.json", "repomd.xml.json"])

    def test_new_snapshot_sends_only_new_builds(self):
        # Review Focus 3: the last drop held old nginx and jq, and a build the repo has dropped since.
        sent = {ledger.repo_pin_key("example-snap", p.pin): "drop-1" for p in (self.old, self.jq)}
        sent[ledger.repo_pin_key("example-snap", "gone-1.0-1.el10.x86_64")] = "drop-1"
        out = self.acquire(sent=sent)
        self.assertEqual(out.errors, [])
        self.assertEqual(self.package_urls_fetched(), [self.url(self.new)])
        self.assertEqual(set(self.package_records(out)), {self.new.pin})
        self.assertEqual(sorted(t for t, _, _ in out.skipped), sorted([self.old.pin, self.jq.pin]))
        self.assertEqual(out.file_failures, 0)

    def test_sent_for_another_entry_does_not_skip(self):
        key = ledger.repo_pin_key("some-other-entry", self.jq.pin)
        out = self.acquire(sent={key: "drop-1"})
        self.assertEqual((out.skipped, len(self.package_records(out))), ([], 3))

    def test_arch_the_record_schema_refuses_fails_before_download(self):
        self.use([self.old, self.new, Pkg("glibc", "2.39", "1.el10", arch="i686")])
        self.assertFails("NEVRA_UNSUPPORTED", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_odd_characters_in_a_nevra_fail_before_download(self):
        self.use([self.old, Pkg("a~b", "1", "1.el10")])   # ~ may be in a file name, not in a name
        self.assertFails("NEVRA_UNSUPPORTED", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_sha1_checksum_fails_before_download(self):
        self.use([self.old, Sha1Pkg("jq", "1.7.1", "13.el10")])
        self.assertFails("CHECKSUM_TYPE_UNSUPPORTED", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_unsafe_href_fails_before_download(self):
        evil = Pkg("evil", "1", "1.el10")
        evil.href = "Packages/../evil-1-1.el10.x86_64.rpm"
        self.use([self.old, evil])
        self.assertFails("METADATA_INVALID", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_two_packages_with_one_file_name_fail_before_download(self):
        # the file name has no epoch, so two epochs of one build share it
        self.use([Pkg("foo", "1", "1.el10", epoch=1), Pkg("foo", "1", "1.el10", epoch=2), self.jq])
        err = self.assertFails("METADATA_INVALID", self.acquire)
        self.assertIn("foo-1-1.el10.x86_64.rpm", str(err))
        self.assertEqual(self.package_urls_fetched(), [])

    def test_long_file_name_fails_before_download(self):
        long = Pkg("foo", "1", "1.el10")
        long.fname = "a" * 117 + ".rpm"   # 121 characters
        long.href = "Packages/a/" + long.fname
        self.use([long, self.jq])
        self.assertFails("METADATA_INVALID", self.acquire)
        self.assertEqual(self.package_urls_fetched(), [])

    def test_a_file_name_of_120_characters_is_fine(self):
        edge = Pkg("foo", "1", "1.el10")
        edge.fname = "a" * 116 + ".rpm"   # 120 characters
        edge.href = "Packages/a/" + edge.fname
        self.use([edge, self.jq])
        self.tools.header[edge.fname] = "foo|0|1|1.el10|x86_64"
        out = self.acquire()
        self.assertEqual(out.errors, [])
        self.assertEqual(len(self.package_records(out)), 2)

    def test_empty_primary_fails(self):
        self.use([])
        self.assertFails("METADATA_INVALID", self.acquire)

    def test_whole_repo_with_advisories_is_a_bad_entry(self):
        e = self.entry()
        e["source"]["advisories"] = ["ALSA-2026:1"]
        self.assertFails("BAD_ENTRY", self.acquire, e)
        self.assertEqual(self.tools.fetched, [])

    def test_whole_repo_with_packages_is_a_bad_entry(self):
        e = self.entry()
        e["source"]["packages"] = [self.jq.pin]
        self.assertFails("BAD_ENTRY", self.acquire, e)

    def test_whole_repo_false_keeps_the_subset_path(self):
        e = super().entry()
        e["source"]["whole_repo"] = False
        out = ar.acquire_repo(self.tools, e, self.work, COMMIT, {})
        self.assertEqual(len(self.tools.downloads), 1)
        self.assertEqual({r["tool"]["name"] for _, r, _ in out.records if "nevra" in r}, {"dnf"})

    def test_four_downloads_run_at_a_time(self):
        pkgs = [Pkg(f"pkg{i}", "1", "1.el10") for i in range(9)]
        self.use(pkgs)
        gate, lock, state = threading.Barrier(4, timeout=20), threading.Lock(), {"calls": 0, "active": 0, "most": 0}
        real = self.tools.fetch_file

        def watched(url, dest, max_bytes):
            if not url.endswith(".rpm"):   # repodata files are fetched one by one, outside the pool
                return real(url, dest, max_bytes)
            with lock:
                state["calls"] += 1
                first = state["calls"] <= 4
                state["active"] += 1
                state["most"] = max(state["most"], state["active"])
            try:
                if first:
                    gate.wait()   # the first four must all be inside at the same time, or this breaks
                return real(url, dest, max_bytes)
            finally:
                with lock:
                    state["active"] -= 1
        self.tools.fetch_file = watched
        out = self.acquire()
        self.assertEqual(out.errors, [])
        self.assertEqual(len(self.package_records(out)), 9)
        self.assertEqual(state["most"], ar.FETCH_WORKERS)

    def test_whole_repo_records_are_valid(self):
        out = self.acquire()
        self.assertGreater(len(out.records), 3)
        for _, rec, _ in out.records:
            self.assertValid(rec)

    def test_record_nevra_pattern_is_the_schemas(self):
        if not os.path.exists(SCHEMA):
            self.skipTest("no record schema beside the tests")
        with open(SCHEMA, encoding="utf-8") as f:
            self.assertEqual(ar.RECORD_NEVRA_RE.pattern, json.load(f)["properties"]["nevra"]["pattern"])


class RealToolsFetching(unittest.TestCase):
    def test_incomplete_read_is_a_fetch_failure(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                raise http.client.IncompleteRead(b"ab", 10)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ar.Tools, "_open", staticmethod(lambda url: Resp())):
            with self.assertRaises(ar.AcquireError) as cm:
                ar.Tools().fetch_file("https://repo.example.com/x.rpm", os.path.join(d, "x.rpm"), 10)
        self.assertEqual(cm.exception.code, "FETCH_FAILED")

    def test_sleep_calls_time_sleep(self):
        with mock.patch.object(ar.time, "sleep") as slept:
            ar.Tools().sleep(5)
        slept.assert_called_once_with(5)


class EntryFailures(Base):
    """Failures that stop the entry before any package is downloaded."""

    def stops(self, code):
        self.assertFails(code, self.acquire)
        self.assertEqual(self.tools.downloads, [], "nothing is downloaded")

    def test_key_fingerprint_mismatch(self):
        self.tools.listing = listing((OTHER_FPR,))
        self.stops("KEY_FINGERPRINT_MISMATCH")
        self.assertEqual(self.tools.imports, [], "an unpinned key is never imported")

    def test_two_pub_keys_in_the_key_file(self):
        self.tools.listing = listing((FPR, OTHER_FPR))
        self.stops("KEY_FINGERPRINT_MISMATCH")

    def test_key_is_imported_into_both_throwaway_stores(self):
        self.acquire()
        self.assertEqual(sorted(t for t, _ in self.tools.imports), ["gpg", "rpmkeys"])
        self.assertTrue(all(self.work in p for _, p in self.tools.imports))

    def test_repomd_badsig(self):
        self.tools.verify_status = BAD_STATUS
        self.stops("METADATA_SIGNATURE_INVALID")

    def test_repomd_signed_by_another_primary_key(self):
        self.tools.verify_status = status(f"VALIDSIG {OTHER_FPR} 2026-11-01 1 0 4 0 1 10 00 {OTHER_FPR}")
        self.stops("METADATA_SIGNATURE_INVALID")

    def test_primary_digest_mismatch(self):
        name = REPO + self.repo.primary_name
        self.tools.urls[name] = self.tools.urls[name][:-1] + b"x"
        self.stops("METADATA_DIGEST_MISMATCH")

    def test_primary_bigger_than_repomd_says(self):
        name = REPO + self.repo.primary_name
        self.tools.urls[name] += b"padding"
        self.stops("METADATA_DIGEST_MISMATCH")

    def test_sha1_in_repomd_is_not_accepted(self):
        plain = build_primary([self.jq])
        packed = gzip.compress(plain)
        self.tools.urls[REPO + "repodata/repomd.xml"] = build_repomd([data_xml("primary", self.repo.primary_name, packed, plain, "sha1")])
        self.tools.urls[REPO + self.repo.primary_name] = packed
        self.assertFails("CHECKSUM_TYPE_UNSUPPORTED", self.acquire, entry([self.jq]))

    def test_package_not_in_repo(self):
        e = entry([self.jq, "jq-9.9-1.el10.x86_64"])
        exc = self.assertFails("PACKAGE_NOT_IN_REPO", self.acquire, e)
        self.assertIn("jq-9.9-1.el10.x86_64", str(exc))
        self.assertEqual(self.tools.downloads, [])

    def test_http_key_url_is_refused(self):
        for url in ("http://example.com/key", "file:///etc/passwd"):
            self.assertFails("FETCH_FAILED", ar.Tools().fetch, url, 100)
            self.assertFails("FETCH_FAILED", ar.Tools().fetch_file, url, os.path.join(self.tmp.name, "x"), 100)

    def test_repo_url_must_be_https(self):
        e = self.entry()
        e["source"]["repo_url"] = "http://repo.example.com/el10/"
        self.assertFails("BAD_ENTRY", self.acquire, e)

    def test_method_must_be_gpg_with_pins(self):
        for k in ("gpg_fingerprint", "gpg_key_url"):
            e = self.entry()
            del e["verification"][k]
            self.assertFails("METHOD_NOT_SUPPORTED", self.acquire, e)

    def test_repomd_without_primary(self):
        self.tools.urls[REPO + "repodata/repomd.xml"] = build_repomd([])
        self.assertFails("METADATA_INVALID", self.acquire)

    def test_unsafe_href_in_metadata(self):
        for href in ("../../etc/passwd", "/abs/x.rpm", "https://evil/x.rpm", "Packages/.hidden"):
            self.assertFails("METADATA_INVALID", ar.safe_href, href)
        self.assertEqual(ar.safe_href("Packages/n/nginx-1.rpm"), "Packages/n/nginx-1.rpm")


class DownloadFailures(Base):
    def test_dnf_download_fails_for_every_package(self):
        self.tools.dl_fail = True
        out = self.acquire()
        self.assertEqual(self.codes(out), ["DOWNLOAD_FAILED"] * 3)
        self.assertEqual(out.records, [])
        self.assertEqual(out.file_failures, 3)

    def test_extra_file(self):
        self.tools.dl_extra["evil-1.0-1.el10.x86_64.rpm"] = b"x"
        out = self.acquire()
        self.assertEqual(self.codes(out), ["UNEXPECTED_FILE"])
        self.assertEqual(out.errors[0][1], "evil-1.0-1.el10.x86_64.rpm")
        self.assertEqual(len([n for n, _, _ in out.records if n.endswith(".rpm.json")]), 3)

    def test_missing_file(self):
        del self.tools.files[self.jq.fname]
        out = self.acquire()
        self.assertEqual(self.codes(out), ["FILE_MISSING"])
        self.assertEqual(out.errors[0][1], self.jq.pin)
        self.assertEqual(len([n for n, _, _ in out.records if n.endswith(".rpm.json")]), 2)


class PackageFailures(Base):
    """Each way a package can be wrong fails only that package."""

    def only_jq_fails(self, code):
        out = self.acquire()
        self.assertEqual(self.codes(out), [code], out.errors)
        self.assertEqual(out.errors[0][1], self.jq.pin)
        self.assertNotIn(self.jq.fname + ".json", [n for n, _, _ in out.records])
        self.assertIn(self.new.fname + ".json", [n for n, _, _ in out.records])
        return out

    def test_sha256_mismatch_even_when_rpm_says_ok(self):
        # The IMA case: rpm -K does not cover the signature header, so rpmkeys still prints OK (the
        # fake's default). Only the sha256 against the repository metadata catches it.
        data = bytearray(self.jq.data)
        data[10] ^= 1
        self.tools.files[self.jq.fname] = bytes(data)
        self.only_jq_fails("DIGEST_MISMATCH")

    def test_size_mismatch(self):
        repo = Repo([self.old, self.new, Pkg("jq", "1.7.1", "13.el10", size_lie=5)], advisories={})
        out = ar.acquire_repo(repo.tools, self.entry(), self.work, COMMIT, {})
        self.assertEqual(self.codes(out), ["SIZE_MISMATCH"])

    def test_nevra_mismatch(self):
        self.tools.header[self.jq.fname] = "jq|0|1.7.2|13.el10|x86_64"
        self.only_jq_fails("NEVRA_MISMATCH")

    def test_header_epoch_differs(self):
        self.tools.header[self.new.fname] = "nginx|0|1.26.3|16.el10|x86_64"
        out = self.acquire()
        self.assertEqual((self.codes(out), out.errors[0][1]), (["NEVRA_MISMATCH"], self.new.pin))

    def test_unsigned_package(self):
        self.tools.k[self.jq.fname] = (0, f"/d/{self.jq.fname}: digests OK\n", "")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_nokey(self):
        p = f"/d/{self.jq.fname}"
        self.tools.k[self.jq.fname] = (1, f"{p}: digests SIGNATURES NOT OK\n", "")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_tampered_payload_per_rpm(self):
        self.tools.k[self.jq.fname] = (1, f"/d/{self.jq.fname}: DIGESTS SIGNATURES NOT OK\n", "")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_corrupt_signature_header(self):
        self.tools.k[self.jq.fname] = (1, "", "error: x.rpm: signature tag[4]: BAD, invalid\n")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_signed_by_a_key_that_is_not_the_pinned_one(self):
        # -K says OK (another key is in the real rpmdb in this imagined case); -Kv names the wrong key ID
        self.tools.kv[self.jq.fname] = (0, good_kv(f"/d/{self.jq.fname}", "deadbeef"), "")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_nokey_in_verbose_output(self):
        out = good_kv("/d/x.rpm").replace("Signature, key ID c2a1e572: OK", "Signature, key ID c2a1e572: NOKEY")
        self.tools.kv[self.jq.fname] = (1, out, "")
        self.only_jq_fails("SIGNATURE_INVALID")

    def test_one_internal_error_fails_one_package(self):
        real = self.tools.rpm_header_nevra

        def boom(db, path):
            if path.endswith(self.jq.fname):
                raise RuntimeError("disk full")
            return real(db, path)
        self.tools.rpm_header_nevra = boom
        out = self.only_jq_fails("INTERNAL")
        self.assertIn("RuntimeError: disk full", out.errors[0][2])


class UpdateinfoAndAdvisories(Base):
    def test_updateinfo_digest_mismatch_fails_the_file_and_the_advisories(self):
        name = REPO + self.repo.updateinfo_name
        self.tools.urls[name] = self.tools.urls[name][:-1] + b"x"
        out = self.acquire(self.entry(advisories=["ALSA-2026:100744"]))
        self.assertEqual(self.codes(out), ["METADATA_DIGEST_MISMATCH", "UPDATEINFO_MISSING"])
        self.assertEqual((out.file_failures, out.advisory_failures), (1, 1))
        self.assertEqual(len([n for n, _, _ in out.records if n.endswith(".rpm.json")]), 3)

    def test_advisory_pair_is_reported(self):
        out = self.acquire(self.entry(advisories=["ALSA-2026:100744"]))
        self.assertEqual(out.errors, [])
        self.assertEqual(len(out.advisories), 1)
        self.assertIn(f"fixed {self.new.pin}, before {self.old.pin}", out.advisories[0])

    def test_repo_without_updateinfo(self):
        repo = Repo([self.jq])
        out = ar.acquire_repo(repo.tools, entry([self.jq], advisories=["ALSA-2026:1"]), self.work, COMMIT, {})
        self.assertEqual(self.codes(out), ["UPDATEINFO_MISSING"])
        self.assertEqual(len(out.records), 5)   # repomd.xml, its signature, primary, the package, and the key

    def test_advisory_not_found(self):
        out = self.acquire(self.entry(advisories=["ALSA-2026:999"]))
        self.assertEqual(self.codes(out), ["ADVISORY_NOT_FOUND"])
        self.assertEqual(out.advisory_failures, 1)
        self.assertEqual(len(out.records), 8)

    def test_fix_not_carried(self):
        repo = Repo([self.old, self.jq], advisories={"ALSA-2026:5": [self.new]})
        out = ar.acquire_repo(repo.tools, entry([self.old, self.jq], advisories=["ALSA-2026:5"]), self.work, COMMIT, {})
        self.assertEqual(self.codes(out), ["ADVISORY_FIX_NOT_CARRIED"])

    def test_fix_for_another_arch_is_not_carried(self):
        aarch = Pkg("jq", "1.7.1", "13.el10", arch="aarch64")
        repo = Repo([self.jq], advisories={"ALSA-2026:5": [aarch]})
        out = ar.acquire_repo(repo.tools, entry([self.jq], advisories=["ALSA-2026:5"]), self.work, COMMIT, {})
        self.assertEqual(self.codes(out), ["ADVISORY_FIX_NOT_CARRIED"])

    def test_pair_incomplete_without_an_older_build(self):
        out = self.acquire(self.entry(advisories=["ALSA-2026:1"]))   # fixes jq, only one jq pinned
        self.assertEqual(self.codes(out), ["ADVISORY_PAIR_INCOMPLETE"])
        self.assertIn(self.jq.pin, out.errors[0][2])

    def test_pair_incomplete_when_the_other_build_is_newer(self):
        newer = Pkg("nginx", "1.26.3", "17.el10", epoch=2)
        repo = Repo([self.new, newer], advisories={"ALSA-2026:7": [self.new]})
        out = ar.acquire_repo(repo.tools, entry([self.new, newer], advisories=["ALSA-2026:7"]), self.work, COMMIT, {})
        self.assertEqual(self.codes(out), ["ADVISORY_PAIR_INCOMPLETE"])

    def test_epoch_decides_which_build_is_older(self):
        # 9.0-1 with epoch 1 is newer than 1.0-1 with epoch 2? no: epoch 2 wins, so the epoch-1 build is the older one
        a, b = Pkg("tool", "9.0", "1.el10", epoch=1), Pkg("tool", "1.0", "1.el10", epoch=2)
        repo = Repo([a, b], advisories={"ALSA-2026:8": [b]})
        out = ar.acquire_repo(repo.tools, entry([a, b], advisories=["ALSA-2026:8"]), self.work, COMMIT, {})
        self.assertEqual(out.errors, [])
        self.assertIn(f"fixed {b.pin}, before {a.pin}", out.advisories[0])

    def test_pair_check_with_the_builtin_comparison(self):
        old, ar.USE_RPM = ar.USE_RPM, False
        self.addCleanup(setattr, ar, "USE_RPM", old)
        out = self.acquire(self.entry(advisories=["ALSA-2026:100744", "ALSA-2026:1"]))
        self.assertEqual(self.codes(out), ["ADVISORY_PAIR_INCOMPLETE"])
        self.assertEqual(len(out.advisories), 1)

    def test_closest_older_build_is_chosen(self):
        older = Pkg("nginx", "1.26.3", "10.el10", epoch=2)
        repo = Repo([older, self.old, self.new], advisories={"ALSA-2026:9": [self.new]})
        out = ar.acquire_repo(repo.tools, entry([older, self.old, self.new], advisories=["ALSA-2026:9"]), self.work, COMMIT, {})
        self.assertIn(f"before {self.old.pin}", out.advisories[0])


class Main(Base):
    def write_catalog(self, entries, extra=None):
        d = os.path.join(self.tmp.name, "entries")
        os.makedirs(d)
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

    def test_happy_run_writes_records_and_discards_content(self):
        cat = self.write_catalog([self.entry()], extra={"commented.yaml": "# id: nothing\n"})
        cat_oci = os.path.join(cat, "oci.yaml")
        with open(cat_oci, "w", encoding="utf-8") as f:
            f.write(ar.yaml.safe_dump({"id": "an-image", "ecosystem": "oci", "source": {"images": []}}))
        rc, out = self.run_main(cat)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(self.records)), sorted(
            [f"example-appstream--{n}" for n in (self.old.fname + ".json", self.new.fname + ".json", self.jq.fname + ".json",
                                                  "repomd.xml.json", "repomd.xml.asc.json", "bbbb-updateinfo.xml.gz.json",
                                                  "aaaa-primary.xml.gz.json")]))
        self.assertIn("7 of 7 files acquired and verified; content discarded (records only)", out)
        self.assertIn("OK example-appstream nginx-2:1.26.3-16.el10.x86_64 sha256:", out)
        self.assertEqual(os.listdir(self.work), [], "content is discarded")
        with open(os.path.join(self.records, f"example-appstream--{self.jq.fname}.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["nevra"], self.jq.pin)

    def run_drop(self, catalog, d, *more):
        return self.run_main(catalog, "--drop", d, *more)

    def read_json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_drop_moves_verified_files(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([self.entry()]), d)
        self.assertEqual(rc, 0, out)
        base = os.path.join(d, "content", "rpm", "example-appstream")
        self.assertEqual(sorted(os.listdir(os.path.join(base, "packages"))),
                         sorted([self.old.fname, self.new.fname, self.jq.fname]))
        self.assertEqual(sorted(os.listdir(os.path.join(base, "repodata"))),
                         ["aaaa-primary.xml.gz", "bbbb-updateinfo.xml.gz", "repomd.xml", "repomd.xml.asc"])
        with open(os.path.join(base, "packages", self.jq.fname), "rb") as f:
            self.assertEqual(f.read(), self.jq.data)
        recs = {}
        for n in os.listdir(os.path.join(d, "records", "rpm")):
            r = self.read_json(os.path.join(d, "records", "rpm", n))
            self.assertEqual(r, self.read_json(os.path.join(self.records, n)), "same record in both places")
            recs[n] = r
        self.assertEqual(len(recs), 8)
        everything = list(recs.values())
        recs = {n: r for n, r in recs.items() if n != "example-appstream--gpg-key.json"}   # the key: its own test
        want = f"content/rpm/example-appstream/packages/{self.jq.fname}"
        self.assertEqual(recs[f"example-appstream--{self.jq.fname}.json"]["drop_path"], want)
        self.assertEqual(recs["example-appstream--repomd.xml.json"]["drop_path"],
                         "content/rpm/example-appstream/repodata/repomd.xml")
        entries = drop.scan_part(d, "rpm")
        drop.check_coverage(entries, everything)
        self.assertEqual(os.listdir(os.path.join(self.work)), [], "work folder is discarded")

    # ---- #57: the vendor's key is evidence

    def test_main_drop_puts_key_under_evidence(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([self.entry()]), d)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(d, "evidence", "rpm", "example-appstream", "gpg-key.asc"), "rb") as f:
            self.assertEqual(f.read(), KEY_FILE, "the exact bytes the DMZ fetched")
        rec = self.read_json(os.path.join(d, "records", "rpm", "example-appstream--gpg-key.json"))
        self.assertEqual(self.read_json(os.path.join(self.records, "example-appstream--gpg-key.json")), rec)
        self.assertEqual(rec["drop_path"], "evidence/rpm/example-appstream/gpg-key.asc")
        self.assertEqual((rec["ecosystem"], rec["evidence_for"], rec["evidence_role"]), ("evidence", "rpm", "gpg-key"))
        self.assertIn("OK example-appstream gpg-key (evidence) sha256:", out)
        records = [self.read_json(os.path.join(d, "records", "rpm", n)) for n in os.listdir(os.path.join(d, "records", "rpm"))]
        drop.check_coverage(drop.scan_part(d, "rpm"), records)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "evidence", "rpm", "example-appstream"))), ["gpg-key.asc"])

    def test_key_adds_no_moved_pin(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file())
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(pins["pins"]), 3)
        self.assertTrue(os.path.exists(os.path.join(d, "evidence", "rpm", "example-appstream", "gpg-key.asc")))

    def test_all_sent_entry_writes_no_key(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file(self.old, self.new, self.jq))
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(os.path.join(d, "evidence")))
        self.assertEqual([n for n in os.listdir(self.records) if "gpg-key" in n], [])

    def test_partial_entry_still_carries_the_key(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file(self.new, self.jq))
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(os.path.join(d, "evidence", "rpm", "example-appstream", "gpg-key.asc")))

    def test_without_drop_no_key_record_is_written(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]))
        self.assertEqual(rc, 0, out)
        self.assertEqual([n for n in os.listdir(self.records) if "gpg-key" in n], [])
        self.assertIn("7 of 7 files", out)

    def test_key_record_never_breaks_describe(self):
        rec = {n: r for n, r, _ in self.acquire().records}["gpg-key.json"]
        self.assertIn("gpg-key", ar.describe(rec))

    # ---- S8: skip what the ledger says was sent

    def sent_file(self, *pkgs):
        path = os.path.join(self.tmp.name, "sent.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sent": {f"rpm:{REPO}:{p.pin}": "drop-20261101-5-rpm" for p in pkgs}}, f)
        return path

    def run_s8(self, catalog, sent, *more):
        d = os.path.join(self.tmp.name, "drop")
        pins_out = os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(catalog, "--drop", d, "--sent", sent, "--pins-out", pins_out, *more)
        return rc, out, d, self.read_json(pins_out)

    def test_sent_skips_and_prints(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file(self.jq))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"SKIP example-appstream rpm:{REPO}:{self.jq.pin} sent in drop-20261101-5-rpm", out)
        self.assertEqual([x[2] for x in self.tools.downloads], [[self.old.pin, self.new.pin]])
        self.assertNotIn(self.jq.fname, os.listdir(os.path.join(d, "content", "rpm", "example-appstream", "packages")))
        self.assertEqual(sorted(p["key"] for p in pins["pins"]),
                         sorted(f"rpm:{REPO}:{p.pin}" for p in (self.old, self.new)))

    def test_all_skipped_exits_zero(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file(self.old, self.new, self.jq))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NO_ENTRIES", out)
        self.assertEqual(self.tools.fetched, [], "nothing is fetched for a fully sent entry")
        self.assertEqual(self.tools.downloads, [])
        self.assertFalse(os.path.exists(os.path.join(d, "content")))
        self.assertEqual(pins, {"eco": "rpm", "feeds": [], "pins": []})

    def test_partial_entry(self):
        e = self.entry(advisories=["ALSA-2026:100744"])   # the fix (new) was sent earlier, old is not
        rc, out, d, pins = self.run_s8(self.write_catalog([e]), self.sent_file(self.new, self.jq))
        self.assertEqual(rc, 0, out)
        self.assertEqual([x[2] for x in self.tools.downloads], [[self.old.pin]], "only the unsent build is downloaded")
        self.assertIn(f"SKIP example-appstream rpm:{REPO}:{self.new.pin} sent in", out)
        self.assertIn(f"SKIP example-appstream rpm:{REPO}:{self.jq.pin} sent in", out)
        self.assertIn("ADVISORY ALSA-2026:100744", out, "the advisory check still ran over every pin")
        base = os.path.join(d, "content", "rpm", "example-appstream")
        self.assertEqual(os.listdir(os.path.join(base, "packages")), [self.old.fname])
        self.assertEqual(sorted(os.listdir(os.path.join(base, "repodata"))),
                         ["aaaa-primary.xml.gz", "bbbb-updateinfo.xml.gz", "repomd.xml", "repomd.xml.asc"])
        self.assertEqual(pins, {"eco": "rpm", "feeds": [], "pins": [
            {"id": "example-appstream", "key": f"rpm:{REPO}:{self.old.pin}", "sha256": sha(self.old.data)}]})

    def test_pins_out_lists_moved_only(self):
        bad = bytearray(self.jq.data)
        bad[0] ^= 1
        self.tools.files[self.jq.fname] = bytes(bad)   # fails its digest check
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file())
        self.assertEqual(rc, 1, out)
        self.assertEqual(sorted(p["key"] for p in pins["pins"]),
                         sorted(f"rpm:{REPO}:{p.pin}" for p in (self.old, self.new)))
        self.assertTrue(all(p["sha256"] for p in pins["pins"]))

    def test_bad_sent_file_stops_before_any_fetch(self):
        cat = self.write_catalog([self.entry()])
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not json")
        rc, out = self.run_main(cat, "--sent", bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_SENT", out)
        self.assertNotIn("OK ", out)
        self.assertEqual(self.tools.fetched, [])

    def test_no_entries_still_an_error_with_sent(self):
        rc, out, d, pins = self.run_s8(self.write_catalog([self.entry()]), self.sent_file(), "--only", "nothing-here")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)

    def test_acquire_repo_skip_argument(self):
        out = ar.acquire_repo(self.tools, self.entry(), self.work, COMMIT, {}, skip=frozenset([self.old.pin]))
        self.assertEqual(out.errors, [])
        self.assertEqual([x[2] for x in self.tools.downloads], [[self.new.pin, self.jq.pin]])
        self.assertEqual(sorted(n for n, _, _ in out.records if n.endswith(".rpm.json")),
                         sorted([self.new.fname + ".json", self.jq.fname + ".json"]))

    def test_drop_skips_failed_file(self):
        data = bytearray(self.jq.data)
        data[10] ^= 1
        self.tools.files[self.jq.fname] = bytes(data)
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([self.entry()]), d)
        self.assertEqual(rc, 1, out)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "content", "rpm", "example-appstream", "packages"))),
                         sorted([self.old.fname, self.new.fname]))
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(os.path.join(d, "records", "rpm")))
        drop.check_coverage(drop.scan_part(d, "rpm"), drop.load_records(drop.scan_part(d, "rpm"), d))

    def test_drop_leaves_an_invalid_record_unmoved(self):
        d = os.path.join(self.tmp.name, "drop")
        orig = ar.record_validator

        class Never:
            def iter_errors(self, rec):
                class E:
                    path, message = [], "no"
                return [E()] if rec.get("nevra") == self.jq_pin else []
        v = Never()
        v.jq_pin = self.jq.pin
        ar.record_validator = lambda _p: v
        self.addCleanup(setattr, ar, "record_validator", orig)
        rc, out = self.run_drop(self.write_catalog([self.entry()]), d, "--schema", SCHEMA)
        self.assertEqual(rc, 1, out)
        self.assertNotIn(self.jq.fname, os.listdir(os.path.join(d, "content", "rpm", "example-appstream", "packages")))
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(os.path.join(d, "records", "rpm")))
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(self.records))

    def test_drop_failure_is_coded_and_the_run_goes_on(self):
        d = os.path.join(self.tmp.name, "drop")
        real = os.replace

        def flaky(src, dst):
            if os.path.basename(src) == self.jq.fname and "example-appstream" in src:
                raise OSError(18, "Invalid cross-device link")
            return real(src, dst)
        os.replace = flaky
        self.addCleanup(setattr, os, "replace", real)
        cat = self.write_catalog([self.entry(), self.entry() | {"id": "other-repo"}])
        rc, out = self.run_drop(cat, d)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"ERROR DROP_FAILED example-appstream {self.jq.fname}.json: OSError", out)
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(self.records))
        self.assertIn(f"other-repo--{self.jq.fname}.json", os.listdir(os.path.join(d, "records", "rpm")))
        self.assertIn("15 of 16 files", out)

    def test_failed_records_write_without_drop_is_not_drop_failed(self):
        os.makedirs(os.path.join(self.records, f"example-appstream--{self.jq.fname}.json"))   # a folder is in the way
        rc, out = self.run_main(self.write_catalog([self.entry()]))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"ERROR INTERNAL example-appstream {self.jq.fname}.json", out)
        self.assertNotIn("DROP_FAILED", out)

    def test_drop_and_keep_conflict(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            ar.main(["--catalog", "c", "--catalog-commit", COMMIT, "--records", self.records, "--work", self.work,
                     "--drop", os.path.join(self.tmp.name, "drop"), "--keep"], tools=self.tools, env={})
        self.assertEqual(cm.exception.code, 2)

    def test_without_drop_unchanged(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]))
        self.assertEqual(rc, 0, out)
        for n in os.listdir(self.records):
            self.assertNotIn("drop_path", self.read_json(os.path.join(self.records, n)))

    def test_keep(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--keep")
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(os.path.join(self.work, "example-appstream", "packages")))
        self.assertIn("7 of 7 files acquired and verified", out)
        self.assertNotIn("discarded", out)

    def test_only(self):
        cat = self.write_catalog([self.entry(), self.entry() | {"id": "other-repo"}])
        rc, out = self.run_main(cat, "--only", "other-repo")
        self.assertEqual(rc, 0, out)
        self.assertTrue(all(n.startswith("other-repo--") for n in os.listdir(self.records)))

    def test_no_entries_is_an_error(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--only", "nothing-here")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)

    def test_an_error_line_names_code_product_and_item(self):
        self.tools.header[self.jq.fname] = "jq|0|1.7.2|13.el10|x86_64"
        rc, out = self.run_main(self.write_catalog([self.entry()]))
        self.assertEqual(rc, 1)
        self.assertIn(f"ERROR NEVRA_MISMATCH example-appstream {self.jq.pin}: ", out)
        self.assertIn("6 of 7 files acquired and verified", out)
        self.assertEqual(len([n for n in os.listdir(self.records) if n.endswith(".rpm.json")]), 2)

    def test_advisory_failure_fails_the_run_but_records_are_written(self):
        rc, out = self.run_main(self.write_catalog([self.entry(advisories=["ALSA-2026:999"])]))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR ADVISORY_NOT_FOUND example-appstream ALSA-2026:999", out)
        self.assertIn("7 of 7 files acquired and verified; 1 advisory checks failed", out)
        self.assertEqual(len(os.listdir(self.records)), 7)

    def test_entry_level_failure_counts_every_package_and_the_run_goes_on(self):
        self.tools.listing = listing((OTHER_FPR,))
        # both entries fail the same way (the fake serves one key listing); the second must still be reached
        cat = self.write_catalog([self.entry(), self.entry() | {"id": "second-repo"}])
        rc, out = self.run_main(cat)
        self.assertEqual(rc, 1)
        self.assertEqual(out.count("ERROR KEY_FINGERPRINT_MISMATCH"), 2)
        self.assertIn("0 of 6 files acquired and verified", out)
        self.assertEqual(os.listdir(self.work), [])

    def test_bad_id_names_no_path(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        cat = self.write_catalog([self.entry()])
        with open(os.path.join(cat, "evil.yaml"), "w", encoding="utf-8") as f:
            f.write(ar.yaml.safe_dump(self.entry() | {"id": "../outside"}))
        rc, out = self.run_main(cat)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR BAD_ENTRY ../outside", out)
        self.assertEqual(os.listdir(outside), [], "nothing outside --work is touched")
        self.assertIn("OK example-appstream", out)

    def test_an_unexpected_crash_is_coded_and_the_run_goes_on(self):
        real, calls = self.tools.fetch, []

        def fetch(url, max_bytes):
            if url == KEY_URL:
                calls.append(url)
                if len(calls) == 1:
                    raise RuntimeError("no route")
            return real(url, max_bytes)
        self.tools.fetch = fetch
        rc, out = self.run_main(self.write_catalog([self.entry() | {"id": "a-repo"}, self.entry() | {"id": "b-repo"}]))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR INTERNAL a-repo", out)
        self.assertIn("RuntimeError: no route", out)
        self.assertIn("OK b-repo", out)

    @unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
    def test_schema_option_validates_every_record(self):
        rc, out = self.run_main(self.write_catalog([self.entry(advisories=["ALSA-2026:100744"])]), "--schema", SCHEMA)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("RECORD_INVALID", out)
        shutil.rmtree(self.records)
        shutil.rmtree(self.work, ignore_errors=True)
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = ar.main(["--catalog", os.path.join(self.tmp.name, "entries"), "--catalog-commit", "not-a-sha", "--records", self.records,
                           "--work", self.work, "--schema", SCHEMA], tools=self.tools, env={})
        self.assertEqual(rc2, 1)
        self.assertIn("ERROR RECORD_INVALID", out2.getvalue())

    def test_main_drop_carries_both_keys(self):
        pin_metadata_key(self.tools)
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([self.entry(**META_VER)]), d)
        self.assertEqual(rc, 0, out)
        base = os.path.join(d, "evidence", "rpm", "example-appstream")
        self.assertEqual(sorted(os.listdir(base)), ["gpg-key.asc", "gpg-metadata-key.asc"])
        with open(os.path.join(base, "gpg-metadata-key.asc"), "rb") as f:
            self.assertEqual(f.read(), META_KEY_FILE)
        with open(os.path.join(base, "gpg-key.asc"), "rb") as f:
            self.assertEqual(f.read(), KEY_FILE)
        rec = self.read_json(os.path.join(d, "records", "rpm", "example-appstream--gpg-metadata-key.json"))
        self.assertEqual(self.read_json(os.path.join(self.records, "example-appstream--gpg-metadata-key.json")), rec)
        self.assertEqual((rec["evidence_role"], rec["drop_path"]),
                         ("gpg-metadata-key", "evidence/rpm/example-appstream/gpg-metadata-key.asc"))
        self.assertIn("OK example-appstream gpg-metadata-key (evidence) sha256:", out)
        records = [self.read_json(os.path.join(d, "records", "rpm", n)) for n in os.listdir(os.path.join(d, "records", "rpm"))]
        entries = drop.scan_part(d, "rpm")
        drop.check_coverage(entries, records)   # runs drop.check_evidence on every evidence record
        by_path = {e["path"]: e for e in entries}
        for r in records:
            if r["ecosystem"] == "evidence":
                drop.check_evidence(r, r["drop_path"], by_path)

    # ---- #82: a whole-repo entry through main

    def serve_packages(self):
        """The whole-repo path fetches each package itself, so the fake must serve its bytes."""
        for p in (self.old, self.new, self.jq):
            self.tools.urls[REPO + p.href] = p.data

    def repo_sent_file(self, *pkgs, pid="example-snap", drop_name="drop-20261126-1-rpm"):
        path = os.path.join(self.tmp.name, "sent.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sent": {ledger.repo_pin_key(pid, p.pin): drop_name for p in pkgs}}, f)
        return path

    def package_records(self):
        recs = [self.read_json(os.path.join(self.records, n)) for n in sorted(os.listdir(self.records))]
        return [r for r in recs if "nevra" in r]

    def test_whole_repo_run_writes_pins_with_repo_keys(self):
        self.serve_packages()
        d, pins_out = os.path.join(self.tmp.name, "drop"), os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(self.write_catalog([whole_entry()]), "--drop", d, "--pins-out", pins_out)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("INTERNAL", out)
        doc = self.read_json(pins_out)
        recs = self.package_records()
        self.assertEqual(len(recs), 3)
        self.assertEqual(len(doc["pins"]), 3, "one pin per package record")
        self.assertTrue(all(p["key"].startswith("rpm-repo:example-snap:") for p in doc["pins"]))
        by_key = {p["key"]: p for p in doc["pins"]}
        for rec in recs:
            key = ledger.repo_pin_key("example-snap", rec["nevra"])
            self.assertEqual(by_key[key], {"id": "example-snap", "key": key, "sha256": rec["digest"].split(":", 1)[1]})
        ledger.make_record("drop-20261126-1-rpm", doc["eco"], 1, COMMIT, "2026-11-26T02:00:00Z", False, doc["pins"], doc["feeds"])

    def test_whole_repo_second_run_skips_and_prints(self):
        self.serve_packages()
        d, pins_out = os.path.join(self.tmp.name, "drop"), os.path.join(self.tmp.name, "pins-out.json")
        sent = self.repo_sent_file(self.old, self.new)
        rc, out = self.run_main(self.write_catalog([whole_entry()]), "--drop", d, "--sent", sent, "--pins-out", pins_out)
        self.assertEqual(rc, 0, out)
        for p in (self.old, self.new):
            self.assertIn(f"SKIP example-snap rpm-repo:example-snap:{p.pin} sent in drop-20261126-1-rpm", out)
        self.assertNotIn(f"SKIP example-snap rpm-repo:example-snap:{self.jq.pin}", out)
        base = os.path.join(d, "content", "rpm", "example-snap")
        self.assertEqual(os.listdir(os.path.join(base, "packages")), [self.jq.fname])
        self.assertEqual(sorted(os.listdir(os.path.join(base, "repodata"))),
                         ["aaaa-primary.xml.gz", "bbbb-updateinfo.xml.gz", "repomd.xml", "repomd.xml.asc"])
        self.assertEqual(os.listdir(os.path.join(d, "evidence", "rpm", "example-snap")), ["gpg-key.asc"])
        self.assertEqual([p["key"] for p in self.read_json(pins_out)["pins"]], [f"rpm-repo:example-snap:{self.jq.pin}"])
        self.assertEqual([u for u in self.tools.fetched if u.endswith(".rpm")], [REPO + self.jq.href],
                         "a sent package is not downloaded")

    def test_whole_repo_and_subset_on_one_url_keep_separate_keys(self):
        self.serve_packages()
        subset = entry([self.jq])   # the same REPO, jq pinned by name
        sent = self.sent_file(self.jq)   # holds only rpm:<REPO>:<jq>
        d, pins_out = os.path.join(self.tmp.name, "drop"), os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(self.write_catalog([subset, whole_entry()]), "--drop", d, "--sent", sent, "--pins-out", pins_out)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"SKIP example-appstream rpm:{REPO}:{self.jq.pin} sent in drop-20261101-5-rpm", out)
        self.assertNotIn("SKIP example-snap", out)
        self.assertEqual(self.tools.downloads, [], "the subset entry was skipped whole, so dnf never ran")
        self.assertIn(REPO + self.jq.href, self.tools.fetched, "the whole-repo entry still fetches jq")
        keys = sorted(p["key"] for p in self.read_json(pins_out)["pins"])
        self.assertEqual(keys, sorted(f"rpm-repo:example-snap:{p.pin}" for p in (self.old, self.new, self.jq)))

    def test_bad_package_fails_the_run(self):
        self.serve_packages()
        bad = bytearray(self.jq.data)
        bad[0] ^= 1
        self.tools.urls[REPO + self.jq.href] = bytes(bad)   # right size, wrong sha256
        d, pins_out = os.path.join(self.tmp.name, "drop"), os.path.join(self.tmp.name, "pins-out.json")
        rc, out = self.run_main(self.write_catalog([whole_entry()]), "--drop", d, "--pins-out", pins_out)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_MISMATCH example-snap", out)
        self.assertEqual(sorted(p["key"] for p in self.read_json(pins_out)["pins"]),
                         sorted(f"rpm-repo:example-snap:{p.pin}" for p in (self.old, self.new)), "the bad build is not pinned")

    def test_whole_repo_entry_level_failure_counts_as_one_file(self):
        del self.tools.urls[REPO + "repodata/repomd.xml.asc"]   # no signature: the entry fails before any package
        rc, out = self.run_main(self.write_catalog([whole_entry()]))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR METADATA_SIGNATURE_REQUIRED example-snap", out)
        self.assertIn("0 of 1 files acquired and verified", out)

    def test_whole_repo_drop_passes_the_drop_checks(self):
        self.serve_packages()
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_drop(self.write_catalog([whole_entry()]), d)
        self.assertEqual(rc, 0, out)
        records = [self.read_json(os.path.join(d, "records", "rpm", n)) for n in os.listdir(os.path.join(d, "records", "rpm"))]
        entries = drop.scan_part(d, "rpm")
        drop.check_coverage(entries, records)
        by_path = {e["path"]: e for e in entries}
        evidence_records = [r for r in records if r["ecosystem"] == "evidence"]
        self.assertEqual(len(evidence_records), 1)
        for r in evidence_records:
            drop.check_evidence(r, r["drop_path"], by_path)

    def test_subset_entry_still_uses_dnf(self):
        self.serve_packages()
        subset = entry([self.jq])
        rc, out = self.run_main(self.write_catalog([subset, whole_entry()]), "--drop", os.path.join(self.tmp.name, "drop"))
        self.assertEqual(rc, 0, out)
        self.assertEqual([(x[0], x[2]) for x in self.tools.downloads], [("acq-example-appstream", [self.jq.pin])])
        by_product = {}
        for rec in self.package_records():
            by_product.setdefault(rec["product_id"], []).append(rec)
        self.assertEqual({r["tool"]["name"] for r in by_product["example-appstream"]}, {"dnf"})
        self.assertEqual({r["tool"]["name"] for r in by_product["example-snap"]}, {ar.SELF_TOOL["name"]})
        self.assertEqual(len(by_product["example-snap"]), 3)


class ExtraDigests(Base):
    """P2-F9-S1 R5: the extra digests the catalog's policy file asks for."""
    write_catalog = Main.write_catalog
    run_main = Main.run_main

    def policy(self, text):
        path = os.path.join(self.tmp.name, "digests.yaml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def records_in(self, folder):
        recs = {}
        for n in os.listdir(folder):
            with open(os.path.join(folder, n), encoding="utf-8") as f:
                recs[n] = json.load(f)
        return recs

    def test_policy_sha384_on_package_metadata_and_key_records(self):
        d = os.path.join(self.tmp.name, "drop")
        # The acquire project has no catalog/schema; validate only where the repo provides it.
        schema = ["--schema", SCHEMA] if jsonschema and os.path.exists(SCHEMA) else []
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--drop", d, *schema,
                                "--digest-policy", self.policy("extra_digests: [sha384]\n"))
        self.assertEqual(rc, 0, out)
        self.assertIn("DIGESTS sha384", out)
        recs = self.records_in(self.records)
        self.assertEqual(len(recs), 8)
        jq = recs[f"example-appstream--{self.jq.fname}.json"]
        self.assertEqual(jq["digests"], {"sha384": hashlib.sha384(self.jq.data).hexdigest()})
        self.assertIn("digests", recs["example-appstream--repomd.xml.json"])
        key = recs["example-appstream--gpg-key.json"]
        self.assertEqual(key["digests"], {"sha384": hashlib.sha384(KEY_FILE).hexdigest()})
        for n, r in recs.items():
            self.assertEqual(list(r["digests"]), ["sha384"], n)
            self.assertEqual(r["digests"]["sha384"], hashlib.sha384(self.local_bytes(d, r)).hexdigest(), n)

    def local_bytes(self, d, rec):
        with open(os.path.join(d, *rec["drop_path"].split("/")), "rb") as f:
            return f.read()

    def test_empty_policy_adds_no_digests(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--digest-policy", self.policy("extra_digests: []\n"))
        self.assertEqual(rc, 0, out)
        self.assertIn("DIGESTS none", out)
        for n, r in self.records_in(self.records).items():
            self.assertNotIn("digests", r, n)

    def test_file_changed_after_its_check_is_a_mismatch_and_no_record(self):
        orig = ar.acquire_repo

        def tampered(*a, **kw):
            out = orig(*a, **kw)
            for _, rec, local in out.records:
                if rec.get("nevra") == self.jq.pin:
                    with open(local, "ab") as f:
                        f.write(b"changed")
            return out
        ar.acquire_repo = tampered
        self.addCleanup(setattr, ar, "acquire_repo", orig)
        d = os.path.join(self.tmp.name, "drop")
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--drop", d,
                                "--digest-policy", self.policy("extra_digests: [sha384]\n"))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_MISMATCH example-appstream", out)
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(self.records))
        self.assertNotIn(f"example-appstream--{self.jq.fname}.json", os.listdir(os.path.join(d, "records", "rpm")))
        self.assertNotIn(self.jq.fname, os.listdir(os.path.join(d, "content", "rpm", "example-appstream", "packages")))

    def test_missing_policy_file_means_no_digests(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]),
                                "--digest-policy", os.path.join(self.tmp.name, "nope.yaml"))
        self.assertEqual(rc, 0, out)
        self.assertIn("DIGESTS none", out)
        for n, r in self.records_in(self.records).items():
            self.assertNotIn("digests", r, n)

    def test_unsupported_policy_stops_before_any_download(self):
        rc, out = self.run_main(self.write_catalog([self.entry()]), "--digest-policy", self.policy("extra_digests: [md5]\n"))
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_UNSUPPORTED", out)
        self.assertEqual(self.tools.fetched, [])
        self.assertEqual(self.tools.downloads, [])
        self.assertFalse(os.path.exists(self.records) and os.listdir(self.records))


@unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
class Schema(Base):
    def validator(self):
        with open(SCHEMA, encoding="utf-8") as f:
            return jsonschema.Draft202012Validator(json.load(f))

    def good(self):
        return {n: r for n, r, _ in self.acquire().records}[self.jq.fname + ".json"]

    def invalid(self, rec):
        return list(self.validator().iter_errors(rec))

    def test_an_rpm_record_is_valid(self):
        self.assertEqual(self.invalid(self.good()), [])

    def test_rpm_needs_repo_metadata_and_size(self):
        for k in ("repo_metadata", "size_bytes"):
            rec = self.good()
            del rec[k]
            self.assertTrue(self.invalid(rec), k)

    def test_exactly_one_of_nevra_and_metadata_type(self):
        rec = self.good()
        rec["metadata_type"] = "repomd"
        self.assertTrue(self.invalid(rec))
        del rec["metadata_type"], rec["nevra"]
        self.assertTrue(self.invalid(rec))

    def test_gpg_needs_its_pins_and_verified(self):
        for k in ("tool", "key_url", "key_fingerprint"):
            rec = self.good()
            del rec["verification"][k]
            self.assertTrue(self.invalid(rec), k)
        rec = self.good()
        rec["verification"]["result"] = "https-only"
        self.assertTrue(self.invalid(rec))

    def test_https_and_repo_metadata_rules(self):
        rec = {n: r for n, r, _ in self.acquire().records}["repomd.xml.json"]
        rec["verification"] = {"method": "https", "result": "https-only"}
        self.assertEqual(self.invalid(rec), [])
        rec["verification"] = {"method": "https", "result": "verified"}
        self.assertTrue(self.invalid(rec))
        rec["verification"] = {"method": "repo-metadata", "result": "https-only"}
        self.assertTrue(self.invalid(rec), "checked_against is required")
        rec["verification"]["checked_against"] = "repomd.xml"
        self.assertEqual(self.invalid(rec), [])
        rec["verification"]["result"] = "unsigned-digest-pinned"
        self.assertTrue(self.invalid(rec))

    def test_the_old_rules_still_hold(self):
        rec = {"schema_version": 1, "product_id": "an-image", "ecosystem": "oci", "source_url": "docker://q/a@sha256:" + "a" * 64,
               "acquired_at": "2026-11-22T10:00:00Z", "digest": "sha256:" + "a" * 64, "media_type": "m", "size_bytes": 1,
               "content": [{"platform": "linux/amd64", "digest": "sha256:" + "b" * 64, "size_bytes": 1}],
               "verification": {"method": "digest", "result": "unsigned-digest-pinned"},
               "tool": {"name": "skopeo", "version": "1"}, "catalog_commit": COMMIT}
        self.assertEqual(self.invalid(rec), [])
        rec["verification"] = {"method": "cosign-key", "result": "unsigned-digest-pinned", "tool": {"name": "cosign", "version": "3"}}
        self.assertTrue(self.invalid(rec))
        rec["verification"] = {"method": "sha256", "result": "verified"}
        self.assertTrue(self.invalid(rec), "a tool is still required")


GPG = shutil.which("gpg")


@unittest.skipIf(GPG is None, "gpg is not installed here")
class RealGpg(unittest.TestCase):
    """The real Tools.gpg_* methods against a throwaway key (no network, no rpm)."""

    def gnupg_home(self):
        # short: gpg-agent sockets live in the home and their paths are limited
        home = tempfile.mkdtemp(prefix="g-")
        os.chmod(home, 0o700)
        self.addCleanup(self.kill_agent, home)
        return home

    @staticmethod
    def kill_agent(home):
        for cmd in (["gpgconf", "--homedir", home, "--kill", "all"],):
            try:
                subprocess.run(cmd, capture_output=True, timeout=20)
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

    def sign(self, home, fpr, path):
        r = subprocess.run([GPG, "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--armor",
                            "--detach-sign", "--local-user", fpr, "--output", path + ".asc", path], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tools = ar.Tools()
        self.signer, self.fpr, self.pub = self.make_key("Signer <signer@example.com>")
        self.repomd = os.path.join(self.tmp.name, "repomd.xml")
        with open(self.repomd, "wb") as f:
            f.write(build_repomd([]))
        self.sign(self.signer, self.fpr, self.repomd)
        # the throwaway home the job would build: only the pinned key
        self.home = self.gnupg_home()
        self.keyfile = os.path.join(self.tmp.name, "key.asc")
        with open(self.keyfile, "wb") as f:
            f.write(self.pub)

    def verify(self):
        return self.tools.gpg_verify(self.home, self.repomd + ".asc", self.repomd)

    def test_key_listing_and_import(self):
        ids = ar.parse_key_listing(self.tools.show_keys(self.home, self.keyfile), self.fpr.upper())
        self.assertEqual(ids[0], self.fpr[-16:].lower())
        self.assertGreaterEqual(len(ids), 2, "the default key has an encryption subkey")
        self.assertRaises(ar.AcquireError, ar.parse_key_listing, self.tools.show_keys(self.home, self.keyfile), "0" * 40)
        self.assertTrue(self.tools.gpg_version()[0].isdigit())

    def test_pinned_key_verifies(self):
        self.tools.gpg_import(self.home, self.keyfile)
        sig, key_id = ar.check_metadata_signature(self.verify(), self.fpr.upper())
        self.assertEqual(sig, "pinned-key")
        self.assertEqual(key_id, self.fpr[-16:].lower())

    def test_flipped_byte_is_badsig(self):
        self.tools.gpg_import(self.home, self.keyfile)
        with open(self.repomd, "rb") as f:
            data = bytearray(f.read())
        data[-3] ^= 1
        with open(self.repomd, "wb") as f:
            f.write(data)
        with self.assertRaises(ar.AcquireError) as cm:
            ar.check_metadata_signature(self.verify(), self.fpr.upper())
        self.assertEqual(cm.exception.code, "METADATA_SIGNATURE_INVALID")
        self.assertIn("BADSIG", str(cm.exception))

    def test_a_different_key_is_other_key(self):
        other_home, other_fpr, _ = self.make_key("Other <other@example.com>")
        os.remove(self.repomd + ".asc")
        self.sign(other_home, other_fpr, self.repomd)
        self.tools.gpg_import(self.home, self.keyfile)   # only the pinned key is present
        self.assertEqual(ar.check_metadata_signature(self.verify(), self.fpr.upper()), ("other-key", None))

    def test_no_pinned_key_in_the_home_is_other_key_too(self):
        self.assertEqual(ar.check_metadata_signature(self.verify(), self.fpr.upper()), ("other-key", None))

    def test_signed_by_another_primary_with_its_key_present(self):
        other_home, other_fpr, other_pub = self.make_key("Other <other@example.com>")
        os.remove(self.repomd + ".asc")
        self.sign(other_home, other_fpr, self.repomd)
        other_key = os.path.join(self.tmp.name, "other.asc")
        with open(other_key, "wb") as f:
            f.write(other_pub)
        self.tools.gpg_import(self.home, other_key)   # a home that wrongly holds the other key
        with self.assertRaises(ar.AcquireError) as cm:
            ar.check_metadata_signature(self.verify(), self.fpr.upper())
        self.assertEqual(cm.exception.code, "METADATA_SIGNATURE_INVALID")

    def test_real_gpg_metadata_key_verifies(self):
        # self.signer is key B, the metadata key: it signed repomd.xml. Key A is the package key.
        _, a_fpr, a_pub = self.make_key("Package <package@example.com>")
        b_fpr = self.fpr.upper()
        meta_home = self.gnupg_home()
        self.tools.gpg_import(meta_home, self.keyfile)   # only the metadata key
        self.assertEqual(ar.check_metadata_signature(self.tools.gpg_verify(meta_home, self.repomd + ".asc", self.repomd), b_fpr),
                         ("pinned-key", self.fpr[-16:].lower()))
        # the package key's home cannot vouch for it: without a metadata pin this is other-key
        pkg_home, pkg_keyfile = self.gnupg_home(), os.path.join(self.tmp.name, "a.asc")
        with open(pkg_keyfile, "wb") as f:
            f.write(a_pub)
        self.tools.gpg_import(pkg_home, pkg_keyfile)
        self.assertEqual(ar.check_metadata_signature(self.tools.gpg_verify(pkg_home, self.repomd + ".asc", self.repomd),
                                                     a_fpr.upper())[0], "other-key")

    def test_real_gpg_metadata_key_through_acquire_repo(self):
        _, a_fpr, a_pub = self.make_key("Package <package@example.com>")
        jq = JQ()
        repo = Repo([jq], advisories={})
        with open(self.repomd, "wb") as f:   # sign the bytes the fake repository serves, with key B
            f.write(repo.repomd)
        os.remove(self.repomd + ".asc")
        self.sign(self.signer, self.fpr, self.repomd)
        with open(self.repomd + ".asc", "rb") as f:
            repo.tools.urls[REPO + "repodata/repomd.xml.asc"] = f.read()
        repo.tools.urls[KEY_URL], repo.tools.urls[META_URL] = a_pub, self.pub
        tools = repo.tools
        tools.kv[jq.fname] = (0, good_kv(jq.fname, a_fpr[-8:].lower()), "")   # the package is signed by key A
        real = ar.Tools()
        tools.show_keys, tools.gpg_import, tools.gpg_verify = real.show_keys, real.gpg_import, real.gpg_verify
        work = os.path.join(self.tmp.name, "work")
        for suffix in ("", "-2", "-3"):
            for home in ("gnupg", "gnupg-meta"):
                self.addCleanup(self.kill_agent, os.path.join(work + suffix, "example-appstream", home))
        e = entry([jq], gpg_fingerprint=a_fpr.upper(), metadata_gpg_fingerprint=self.fpr.upper(), metadata_gpg_key_url=META_URL)
        out = ar.acquire_repo(tools, e, work, COMMIT, {})
        self.assertEqual(out.errors, [])
        recs = {n: r for n, r, _ in out.records}
        self.assertEqual({r["repo_metadata"]["signature"] for r in recs.values() if "repo_metadata" in r}, {"pinned-metadata-key"})
        self.assertEqual(recs["repomd.xml.json"]["verification"]["key_fingerprint"], self.fpr.upper())
        # the same signature, with no metadata pin, is other-key: the package key cannot vouch for it
        e2 = entry([jq], gpg_fingerprint=a_fpr.upper())
        out = ar.acquire_repo(tools, e2, work + "-2", COMMIT, {})
        self.assertEqual({r["repo_metadata"]["signature"] for _, r, _ in out.records if "repo_metadata" in r}, {"other-key"})
        # and a metadata pin that is the wrong key fails, even though the signature is good
        e3 = entry([jq], gpg_fingerprint=a_fpr.upper(), metadata_gpg_fingerprint=a_fpr.upper(), metadata_gpg_key_url=KEY_URL)
        with self.assertRaises(ar.AcquireError) as cm:
            ar.acquire_repo(tools, e3, work + "-3", COMMIT, {})
        self.assertEqual(cm.exception.code, "METADATA_SIGNATURE_REQUIRED")


if __name__ == "__main__":
    unittest.main()
