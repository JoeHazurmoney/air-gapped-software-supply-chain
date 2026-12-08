"""Tests for bin/verify.py, the pure checks of the intake job (story P1-F3-S2).

    python -m unittest discover -s tests -v       # in lab/seed/intake
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import verify as vf  # noqa: E402

UTC = timezone.utc


def sha(data):
    return hashlib.sha256(data).hexdigest()


def code_of(test, fn, *args):
    with test.assertRaises(vf.Reject) as cm:
        fn(*args)
    return cm.exception


class ParseTime(unittest.TestCase):
    def test_parse_time(self):
        want = datetime(2026, 11, 24, 0, 7, 1, tzinfo=UTC)
        for s in ("2026-11-24T00:07:01Z", "2026-11-24T00:07:01+00:00",
                  "2026-11-24T00:07:01.123456789Z"):
            got = vf.parse_time(s)
            self.assertEqual(got.replace(microsecond=0), want, s)
            self.assertEqual(got.utcoffset(), timedelta(0), s)
        self.assertEqual(vf.parse_time("2026-11-24T00:07:01.123+00:00").microsecond, 123000)

    def test_parse_time_offset_converted(self):
        got = vf.parse_time("2026-11-24T02:07:01+02:00")
        self.assertEqual(got, datetime(2026, 11, 24, 0, 7, 1, tzinfo=UTC))
        self.assertEqual(got.utcoffset(), timedelta(0))


class ParseSums(unittest.TestCase):
    H1, H2 = sha(b"a"), sha(b"b")

    def test_parse_sums_ok(self):
        text = "%s  content/raw/p/a.rpm\n%s  records/a.json\n" % (self.H1, self.H2)
        self.assertEqual(vf.parse_sums(text), [("content/raw/p/a.rpm", self.H1),
                                               ("records/a.json", self.H2)])

    def test_parse_sums_empty(self):
        for t in ("", "\n"):
            self.assertEqual(code_of(self, vf.parse_sums, t).code, "EMPTY_SUMS")

    def test_parse_sums_bad_paths(self):
        for p in ("SHA256SUMS", "./x", "a/../b", "/x", "a\\b", ""):
            e = code_of(self, vf.parse_sums, "%s  %s\n" % (self.H1, p))
            self.assertEqual(e.code, "BAD_PATH", repr(p))

    def test_parse_sums_file_and_folder_conflict(self):
        e = code_of(self, vf.parse_sums, "%s  content/a\n%s  content/a/b\n" % (self.H1, self.H2))
        self.assertEqual((e.code, e.paths), ("BAD_PATH", ["content/a"]))
        e = code_of(self, vf.parse_sums, "%s  content/a/b/c\n%s  content/a/b\n" % (self.H1, self.H2))
        self.assertEqual((e.code, e.paths), ("BAD_PATH", ["content/a/b"]))
        self.assertEqual(len(vf.parse_sums("%s  content/a\n%s  content/ab\n" % (self.H1, self.H2))), 2)

    def test_parse_sums_bad_line(self):
        e = code_of(self, vf.parse_sums, "%s a.rpm\n" % self.H1)
        self.assertEqual(e.code, "BAD_SUMS_LINE")
        e = code_of(self, vf.parse_sums, "nothex  a.rpm\n")
        self.assertEqual(e.code, "BAD_SUMS_LINE")

    def test_parse_sums_duplicate(self):
        e = code_of(self, vf.parse_sums, "%s  a\n%s  a\n" % (self.H1, self.H2))
        self.assertEqual(e.code, "DUPLICATE_LISTED")
        self.assertEqual(e.paths, ["a"])


def asset(drop, rel, data, created):
    return vf.Asset(path="%s/%s" % (drop, rel), sha256=sha(data), size=len(data),
                    created=created, id="id-" + rel)


class QuickCheck(unittest.TestCase):
    DROP = "drop-20261124-79-rpm"
    T0 = datetime(2026, 11, 24, 0, 0, 0, tzinfo=UTC)

    def setUp(self):
        self.files = {"content/raw/p/a.rpm": b"aaa", "records/a.json": b"{}"}
        self.listed = [(p, sha(d)) for p, d in self.files.items()]
        self.sums = b"sums"
        self.assets = [asset(self.DROP, p, d, self.T0) for p, d in self.files.items()]
        self.assets.append(asset(self.DROP, "SHA256SUMS", self.sums, self.T0 + timedelta(minutes=1)))
        self.summary = {"name": self.DROP, "requests": [
            {"ts": "2026-11-24T00:00:00Z", "ip": "10.77.0.10", "method": "PUT",
             "path": p, "status": 201} for p in (*self.files, "SHA256SUMS")]}
        self.sources = {"10.77.0.10"}

    def run_check(self):
        return vf.quick_check(self.DROP, self.assets, self.listed, self.summary, self.sources)

    def test_ok(self):
        self.assertIsNone(self.run_check())

    def test_quick_check_each_code(self):
        # MISSING_FILE
        self.assets = [a for a in self.assets if not a.path.endswith("a.json")]
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("MISSING_FILE", ["records/a.json"]))
        self.setUp()
        # HASH_MISMATCH
        self.listed[0] = (self.listed[0][0], sha(b"other"))
        e = code_of(self, self.run_check)
        self.assertEqual(e.code, "HASH_MISMATCH")
        self.assertEqual(e.paths, ["content/raw/p/a.rpm"])
        self.assertEqual(e.detail["content/raw/p/a.rpm"],
                         {"listed": sha(b"other"), "actual": sha(b"aaa")})
        self.setUp()
        # UNLISTED_FILE
        self.assets.append(asset(self.DROP, "content/raw/p/extra", b"x", self.T0))
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("UNLISTED_FILE", ["content/raw/p/extra"]))
        self.setUp()
        # ARRIVED_AFTER_SEAL
        self.assets[0] = asset(self.DROP, "content/raw/p/a.rpm", b"aaa", self.T0 + timedelta(minutes=5))
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("ARRIVED_AFTER_SEAL", ["content/raw/p/a.rpm"]))
        self.setUp()
        # WRONG_SOURCE
        self.sources = {"10.77.0.99"}
        e = code_of(self, self.run_check)
        self.assertEqual(e.code, "WRONG_SOURCE")
        self.assertIn("10.77.0.10", e.paths)

    def test_no_sums_asset_rejects(self):
        self.assets = [a for a in self.assets if not a.path.endswith("SHA256SUMS")]
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("MISSING_FILE", ["SHA256SUMS"]))

    def test_duplicate_asset_rejects(self):
        # a second asset at the same path, and a second SHA256SUMS; checked before MISSING_FILE
        self.assets.append(asset(self.DROP, "records/a.json", b"evil", self.T0))
        self.assets.append(asset(self.DROP, "SHA256SUMS", b"two", self.T0))
        self.assets = [a for a in self.assets if a.path != self.DROP + "/content/raw/p/a.rpm"]
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("DUPLICATE_ASSET", ["SHA256SUMS", "records/a.json"]))

    def test_order_missing_before_hash(self):
        self.assets = [a for a in self.assets if not a.path.endswith("a.json")]
        self.listed[0] = (self.listed[0][0], sha(b"other"))
        self.assertEqual(code_of(self, self.run_check).code, "MISSING_FILE")

    def test_refused_put_does_not_reject(self):
        self.summary["requests"].append({"ts": "2026-11-24T00:00:00Z", "ip": "10.99.9.9",
                                         "method": "PUT", "path": "x", "status": 409})
        self.assertIsNone(self.run_check())

    def test_unlogged_upload_rejects(self):
        # no accepted PUT for one file (a refused one does not count), and none for the seal
        self.summary["requests"] = [r for r in self.summary["requests"] if r["path"] != "records/a.json"]
        self.summary["requests"].append({"ts": "t", "ip": "10.77.0.10", "method": "PUT",
                                         "path": "records/a.json", "status": 403})
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("UNLOGGED_UPLOAD", ["records/a.json"]))
        self.setUp()
        self.summary["requests"] = [r for r in self.summary["requests"] if r["path"] != "SHA256SUMS"]
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("UNLOGGED_UPLOAD", ["SHA256SUMS"]))
        self.setUp()
        self.summary = {}
        self.assertEqual(code_of(self, self.run_check).code, "UNLOGGED_UPLOAD")

    def test_a_409_retry_beside_the_201_passes(self):
        self.summary["requests"].append({"ts": "t", "ip": "10.77.0.10", "method": "PUT",
                                         "path": "records/a.json", "status": 409})
        self.assertIsNone(self.run_check())

    def test_same_time_as_seal_is_fine(self):
        self.assets[0] = asset(self.DROP, "content/raw/p/a.rpm", b"aaa", self.T0 + timedelta(minutes=1))
        self.assertIsNone(self.run_check())


class FullCheck(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.files = {"content/raw/p/a.bin": b"hello" * 1000, "records/a.json": b"{}"}
        for rel, data in self.files.items():
            full = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(data)
        with open(os.path.join(self.root, "SHA256SUMS"), "wb") as f:
            f.write(b"ignored")
        self.listed = [(p, sha(d)) for p, d in self.files.items()]

    def test_full_check(self):
        self.assertIsNone(vf.full_check(self.root, self.listed))
        # a flipped byte
        full = os.path.join(self.root, "content", "raw", "p", "a.bin")
        with open(full, "r+b") as f:
            f.seek(10)
            b = f.read(1)
            f.seek(10)
            f.write(bytes([b[0] ^ 1]))
        e = code_of(self, vf.full_check, self.root, self.listed)
        self.assertEqual((e.code, e.paths), ("HASH_MISMATCH", ["content/raw/p/a.bin"]))
        self.assertEqual(e.detail["content/raw/p/a.bin"]["listed"], sha(self.files["content/raw/p/a.bin"]))

    def test_full_check_extra_and_missing(self):
        with open(os.path.join(self.root, "stray.txt"), "wb") as f:
            f.write(b"x")
        e = code_of(self, vf.full_check, self.root, self.listed)
        self.assertEqual((e.code, e.paths), ("UNLISTED_FILE", ["stray.txt"]))
        os.remove(os.path.join(self.root, "stray.txt"))
        os.remove(os.path.join(self.root, "records", "a.json"))
        e = code_of(self, vf.full_check, self.root, self.listed)
        self.assertEqual((e.code, e.paths), ("MISSING_FILE", ["records/a.json"]))


def oci_record(dpath, digests):
    return {"ecosystem": "oci", "product_id": "gitlab-runner-image", "digest": "sha256:" + "1" * 64,
            "drop_path": dpath,
            "content": [{"platform": "linux/amd64", "digest": "sha256:" + d, "size_bytes": 5}
                        for d in digests]}


class FullCheckDigests(unittest.TestCase):
    """full_check with `want`: extra digests are checked in the same read as SHA-256."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data = b"hello" * 1000
        self.rel = "content/raw/p/a.bin"
        full = os.path.join(self.root, *self.rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(self.data)
        self.listed = [(self.rel, sha(self.data))]
        self.h384 = hashlib.sha384(self.data).hexdigest()
        self.h512 = hashlib.sha512(self.data).hexdigest()

    def test_right_digests_pass(self):
        want = {self.rel: {"sha384": self.h384, "sha512": self.h512}}
        self.assertIsNone(vf.full_check(self.root, self.listed, want))

    def test_one_wrong_hex_digit_is_digest_mismatch(self):
        bad = ("0" if self.h384[0] != "0" else "1") + self.h384[1:]
        e = code_of(self, vf.full_check, self.root, self.listed, {self.rel: {"sha384": bad}})
        self.assertEqual((e.code, e.paths), ("DIGEST_MISMATCH", [self.rel]))

    def test_want_path_not_in_sums_is_digest_mismatch(self):
        e = code_of(self, vf.full_check, self.root, self.listed, {"content/raw/p/other.bin": {"sha384": self.h384}})
        self.assertEqual((e.code, e.paths), ("DIGEST_MISMATCH", ["content/raw/p/other.bin"]))

    def test_sha256_mismatch_keeps_its_code(self):
        listed = [(self.rel, "0" * 64)]
        e = code_of(self, vf.full_check, self.root, listed, {self.rel: {"sha384": "0" * 96}})
        self.assertEqual(e.code, "HASH_MISMATCH")

    def test_no_want_behaves_as_before(self):
        self.assertIsNone(vf.full_check(self.root, self.listed))
        self.assertIsNone(vf.full_check(self.root, self.listed, {}))

    def test_each_file_is_opened_once(self):
        import builtins
        real, opened = builtins.open, []

        def counting(path, *a, **k):
            opened.append(str(path))
            return real(path, *a, **k)
        with mock.patch.object(builtins, "open", counting):
            vf.full_check(self.root, self.listed, {self.rel: {"sha384": self.h384, "sha512": self.h512}})
        self.assertEqual([p for p in opened if p.endswith("a.bin")], [os.path.join(self.root, *self.rel.split("/"))])


class Coverage(unittest.TestCase):
    IMG = "content/oci/gitlab-runner-image--fb454a097fd26ea3"
    D = "a" * 64

    def good(self):
        paths = {"records/f.json", "records/i.json", "content/raw/clamav-db/main.cvd",
                 self.IMG + "/oci-layout", self.IMG + "/index.json",
                 self.IMG + "/blobs/sha256/" + self.D}
        records = {"records/f.json": {"ecosystem": "raw", "drop_path": "content/raw/clamav-db/main.cvd"},
                   "records/i.json": oci_record(self.IMG, [self.D])}
        return paths, records

    def test_ok(self):
        self.assertIsNone(vf.check_coverage(*self.good()))

    def test_coverage_codes(self):
        paths, records = self.good()
        # NO_DROP_PATH
        r = dict(records)
        r["records/f.json"] = {"ecosystem": "raw"}
        e = code_of(self, vf.check_coverage, paths, r)
        self.assertEqual((e.code, e.paths), ("NO_DROP_PATH", ["records/f.json"]))
        # DROP_PATH_MISSING
        r = dict(records)
        r["records/f.json"] = {"ecosystem": "raw", "drop_path": "content/raw/clamav-db/gone.cvd"}
        e = code_of(self, vf.check_coverage, paths, r)
        self.assertEqual(e.code, "DROP_PATH_MISSING")
        self.assertEqual(e.paths, ["records/f.json"])
        # IMAGE_INCOMPLETE: a blob is missing
        p = paths - {self.IMG + "/blobs/sha256/" + self.D}
        e = code_of(self, vf.check_coverage, p, records)
        self.assertEqual(e.code, "IMAGE_INCOMPLETE")
        self.assertEqual(e.paths, ["records/i.json"])
        # IMAGE_INCOMPLETE: oci-layout missing
        p = paths - {self.IMG + "/oci-layout"}
        self.assertEqual(code_of(self, vf.check_coverage, p, records).code, "IMAGE_INCOMPLETE")
        # UNCOVERED_FILE
        p = paths | {"content/raw/other/stray.bin"}
        e = code_of(self, vf.check_coverage, p, records)
        self.assertEqual((e.code, e.paths), ("UNCOVERED_FILE", ["content/raw/other/stray.bin"]))
        # DOUBLY_COVERED_FILE: a second record owns the same file
        r = dict(records)
        r["records/g.json"] = {"ecosystem": "raw", "drop_path": "content/raw/clamav-db/main.cvd"}
        p = paths | {"records/g.json"}
        e = code_of(self, vf.check_coverage, p, r)
        self.assertEqual((e.code, e.paths), ("DOUBLY_COVERED_FILE", ["content/raw/clamav-db/main.cvd"]))

    def test_unparsed_record_rejects(self):
        paths, records = self.good()
        del records["records/f.json"]
        e = code_of(self, vf.check_coverage, paths, records)
        self.assertEqual((e.code, e.paths), ("NO_DROP_PATH", ["records/f.json"]))

    def test_bad_layout_rejects_first(self):
        paths, records = self.good()
        del records["records/f.json"]  # would be NO_DROP_PATH, but the layout check is first
        e = code_of(self, vf.check_coverage, paths | {"evil/x", "index.json"}, records)
        self.assertEqual((e.code, e.paths), ("BAD_LAYOUT", ["evil/x", "index.json"]))

    def test_doubly_covered_by_folder_and_file(self):
        paths, records = self.good()
        records["records/g.json"] = {"ecosystem": "raw", "drop_path": self.IMG}
        e = code_of(self, vf.check_coverage, paths | {"records/g.json"}, records)
        self.assertEqual(e.code, "DOUBLY_COVERED_FILE")

    def test_order_and_all_paths(self):
        paths, records = self.good()
        paths = paths | {"content/raw/x/1", "content/raw/x/2"}
        p2 = paths - {self.IMG + "/index.json"}
        # IMAGE_INCOMPLETE comes before UNCOVERED_FILE
        self.assertEqual(code_of(self, vf.check_coverage, p2, records).code, "IMAGE_INCOMPLETE")
        e = code_of(self, vf.check_coverage, paths, records)
        self.assertEqual((e.code, e.paths), ("UNCOVERED_FILE", ["content/raw/x/1", "content/raw/x/2"]))

    def test_oci_item_without_digest(self):
        paths, records = self.good()
        records["records/i.json"]["content"].append({"platform": "linux/arm64"})
        self.assertEqual(code_of(self, vf.check_coverage, paths, records).code, "IMAGE_INCOMPLETE")

    def test_image_folders(self):
        paths, records = self.good()
        records["records/j.json"] = oci_record("content/oci/aaa--1", [])
        got = vf.image_folders(records)
        self.assertEqual([d for d, _ in got], ["content/oci/aaa--1", self.IMG])
        self.assertIs(got[1][1], records["records/i.json"])


class EvidenceTests(unittest.TestCase):
    """Evidence files sit under evidence/, each with one record. The intake ties each record to its file."""
    EV = "evidence/oci/gitlab-runner-image--fb454a097fd26ea3/cosign.pub"
    DATA = b"public key"

    def rec(self, **kw):
        r = {"ecosystem": "evidence", "evidence_for": "oci", "evidence_role": "cosign-key",
             "product_id": "gitlab-runner-image", "drop_path": self.EV,
             "digest": "sha256:" + sha(self.DATA), "size_bytes": len(self.DATA)}
        r.update(kw)
        return r

    IMG = "content/oci/gitlab-runner-image--fb454a097fd26ea3"

    def img(self, **kw):
        """The image record the evidence belongs to."""
        r = {"ecosystem": "oci", "product_id": "gitlab-runner-image", "drop_path": self.IMG}
        r.update(kw)
        return r

    def recs(self, rec=None):
        """An evidence record (default: the good one) and its image's record."""
        return {"records/e.json": rec or self.rec(), "records/i.json": self.img()}

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        full = os.path.join(self.root, *self.EV.split("/"))
        os.makedirs(os.path.dirname(full))
        with open(full, "wb") as f:
            f.write(self.DATA)
        self.listed = [(self.EV, sha(self.DATA))]

    def test_layout_accepts_evidence(self):
        paths = {"records/e.json", self.EV}
        records = {"records/e.json": self.rec()}
        self.assertIsNone(vf.check_coverage(paths, records))
        e = code_of(self, vf.check_coverage, {self.EV}, {})
        self.assertEqual((e.code, e.paths), ("UNCOVERED_FILE", [self.EV]))
        e = code_of(self, vf.check_coverage, paths | {"other/x"}, records)
        self.assertEqual((e.code, e.paths), ("BAD_LAYOUT", ["other/x"]))

    def test_evidence_doubly_covered(self):
        paths = {"records/e.json", "records/f.json", self.EV}
        records = {"records/e.json": self.rec(), "records/f.json": self.rec()}
        e = code_of(self, vf.check_coverage, paths, records)
        self.assertEqual((e.code, e.paths), ("DOUBLY_COVERED_FILE", [self.EV]))

    def test_check_evidence_ok(self):
        self.assertIsNone(vf.check_evidence(self.listed, self.recs(), self.root))

    def test_check_evidence_ok_rpm(self):
        ev = "evidence/rpm/gitlab-ce/gpg-key.asc"
        rec = self.rec(evidence_for="rpm", evidence_role="gpg-key", product_id="gitlab-ce", drop_path=ev)
        self.assertIsNone(vf.check_evidence([(ev, sha(self.DATA))], {"records/e.json": rec}, self.root_rpm()))

    def test_check_evidence_ok_rpm_metadata_key(self):
        ev = "evidence/rpm/gitlab-ce/gpg-metadata-key.asc"
        rec = self.rec(evidence_for="rpm", evidence_role="gpg-metadata-key", product_id="gitlab-ce", drop_path=ev)
        full = os.path.join(self.root, *ev.split("/"))
        os.makedirs(os.path.dirname(full))
        with open(full, "wb") as f:
            f.write(self.DATA)
        self.assertIsNone(vf.check_evidence([(ev, sha(self.DATA))], {"records/e.json": rec}, self.root))
        # the role names its own file: the package key's file name under this role is refused
        wrong = "evidence/rpm/gitlab-ce/gpg-key.asc"
        e = code_of(self, vf.check_evidence, [(wrong, sha(self.DATA))],
                    {"records/e.json": dict(rec, drop_path=wrong)}, self.root)
        self.assertEqual(e.code, "EVIDENCE_MISMATCH")

    def root_rpm(self):
        full = os.path.join(self.root, "evidence", "rpm", "gitlab-ce", "gpg-key.asc")
        os.makedirs(os.path.dirname(full))
        with open(full, "wb") as f:
            f.write(self.DATA)
        return self.root

    def bad(self, listed=None, root=None, **kw):
        e = code_of(self, vf.check_evidence, self.listed if listed is None else listed,
                    self.recs(self.rec(**kw)), root or self.root)
        self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/e.json"]))

    def test_check_evidence_digest_differs(self):
        self.bad(digest="sha256:" + "0" * 64)
        self.bad(digest=sha(self.DATA))  # no "sha256:" prefix
        self.bad(listed=[(self.EV, "0" * 64)])
        self.bad(listed=[])  # the file is not listed at all

    def test_check_evidence_size_differs(self):
        self.bad(root=self.root, size_bytes=3)
        self.bad(root=self.root, size_bytes=True)
        self.bad(root=self.root, size_bytes="10")

    def test_check_evidence_wrong_folder(self):
        for dp in ("evidence/rpm/gitlab-runner-image--fb454a097fd26ea3/cosign.pub",   # not the record's evidence_for
                   "content/oci/gitlab-runner-image--fb454a097fd26ea3/cosign.pub",
                   "evidence/oci/cosign.pub",
                   "evidence/oci/gitlab-runner-image--fb454a097fd26ea3/deeper/cosign.pub",
                   "evidence/oci/other-product--fb454a097fd26ea3/cosign.pub",         # the folder is another product's
                   "evidence/oci/gitlab-runner-imagex--fb454a097fd26ea3/cosign.pub"):
            self.bad(listed=[(dp, sha(self.DATA))], drop_path=dp)
        rpm = self.rec(evidence_for="rpm", evidence_role="gpg-key", product_id="gitlab-ce",
                       drop_path="evidence/rpm/gitlab-ce--fb454a097fd26ea3/gpg-key.asc")
        e = code_of(self, vf.check_evidence, [(rpm["drop_path"], sha(self.DATA))], {"records/e.json": rpm}, self.root)
        self.assertEqual(e.code, "EVIDENCE_MISMATCH")  # an rpm folder is the product id, no suffix

    def test_check_evidence_oci_folder_suffix_is_16_lowercase_hex(self):
        for suffix in ("ab", "FB454A097FD26EA3", "fb454a097fd26ea30", "fb454a097fd26eag", ""):
            folder = "gitlab-runner-image--" + suffix
            dp = "evidence/oci/%s/cosign.pub" % folder
            records = {"records/e.json": self.rec(drop_path=dp),
                       "records/i.json": self.img(drop_path="content/oci/" + folder)}   # the image exists
            e = code_of(self, vf.check_evidence, [(dp, sha(self.DATA))], records, self.root)
            self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/e.json"]), suffix)

    def test_check_evidence_oci_evidence_needs_its_image_record(self):
        e = code_of(self, vf.check_evidence, self.listed, {"records/e.json": self.rec()}, self.root)
        self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/e.json"]))   # none at all
        for img in (self.img(product_id="other-product"),              # another product's
                    self.img(ecosystem="raw"),                        # not an oci record
                    self.img(drop_path=self.IMG + "0")):              # another folder
            e = code_of(self, vf.check_evidence, self.listed, {"records/e.json": self.rec(), "records/i.json": img},
                        self.root)
            self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/e.json"]), img)

    def test_check_evidence_refuses_a_file_over_1_mib(self):
        big = b"x" * ((1 << 20) + 1)
        full = os.path.join(self.root, *self.EV.split("/"))
        with open(full, "wb") as f:
            f.write(big)
        rec = self.rec(digest="sha256:" + sha(big), size_bytes=len(big))   # the record is honest: only the size is wrong
        e = code_of(self, vf.check_evidence, [(self.EV, sha(big))], self.recs(rec), self.root)
        self.assertEqual((e.code, e.paths), ("EVIDENCE_TOO_LARGE", [self.EV]))

    def test_check_evidence_accepts_a_file_of_exactly_1_mib(self):
        exact = b"x" * (1 << 20)
        full = os.path.join(self.root, *self.EV.split("/"))
        with open(full, "wb") as f:
            f.write(exact)
        rec = self.rec(digest="sha256:" + sha(exact), size_bytes=len(exact))
        self.assertIsNone(vf.check_evidence([(self.EV, sha(exact))], self.recs(rec), self.root))

    def test_check_evidence_oci_record_with_unhashable_fields_does_not_crash(self):
        for change in ({"product_id": ["x"]}, {"product_id": {"x": 1}}, {"drop_path": ["content"]}, {"drop_path": {"a": 1}}):
            records = {"records/e.json": self.rec(), "records/i.json": self.img(**change)}
            e = code_of(self, vf.check_evidence, self.listed, records, self.root)
            self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/e.json"]), change)   # orphaned, coded
        records = {"records/i.json": self.img(drop_path=["content"])}
        e = code_of(self, vf.check_coverage, {"records/i.json"}, records)
        self.assertEqual(e.code, "NO_DROP_PATH")   # as before the tie

    def test_check_evidence_wrong_file_name(self):
        dp = "evidence/oci/gitlab-runner-image--fb454a097fd26ea3/gpg-key.asc"
        self.bad(listed=[(dp, sha(self.DATA))], drop_path=dp)  # role cosign-key names cosign.pub

    def test_check_evidence_unknown_role(self):
        self.bad(evidence_role="mystery")
        self.bad(evidence_role=None)

    def test_check_evidence_only_oci_and_rpm(self):
        self.bad(evidence_for="catalog")
        self.bad(evidence_for="raw")

    def test_other_record_cannot_cover_evidence(self):
        for dp in (self.EV, "evidence/oci", "evidence"):
            records = dict(self.recs(), **{"records/g.json": {"ecosystem": "generic", "drop_path": dp}})
            e = code_of(self, vf.check_evidence, self.listed, records, self.root)
            self.assertEqual((e.code, e.paths), ("EVIDENCE_MISMATCH", ["records/g.json"]), dp)

    def test_check_evidence_ignores_other_records(self):
        records = dict(self.recs(),
                       **{"records/r.json": {"ecosystem": "raw", "drop_path": "content/raw/x", "digest": "junk"},
                          "records/j.json": {"ecosystem": "oci", "drop_path": "content/oci/nope"}})
        self.assertIsNone(vf.check_evidence(self.listed, records, self.root))

    def test_image_folders_ignores_evidence_records(self):
        records = {"records/e.json": self.rec()}
        self.assertEqual(vf.image_folders(records), [])


class CheckArchives(unittest.TestCase):
    """An ocp record names its tars. check_archives ties the files under its drop_path to that list."""
    D = "content/ocp/ocp-operators"
    TARS = {"mirror_000001.tar": b"first", "mirror_000002.tar": b"second tar"}

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.listed = []
        for n, d in sorted(self.TARS.items()):
            self.put(self.D + "/" + n, d)
        self.rec = {"ecosystem": "ocp", "drop_path": self.D,
                    "archives": [{"name": n, "sha256": sha(d), "size_bytes": len(d)}
                                 for n, d in sorted(self.TARS.items())]}
        self.records = {"records/ocp/ocp-operators.json": self.rec}

    def put(self, rel, data):
        p = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        self.listed = [(q, h) for q, h in self.listed if q != rel] + [(rel, sha(data))]

    def check(self):
        return vf.check_archives(self.listed, self.records, self.root)

    def test_ok(self):
        self.assertIsNone(self.check())

    def test_other_kinds_are_not_checked(self):
        self.records["records/raw.json"] = {"ecosystem": "raw", "drop_path": "content/raw/x"}
        self.assertIsNone(self.check())

    def test_no_archives(self):
        for bad in (None, [], "x", [5], [{"name": "a/b.tar", "sha256": "a" * 64, "size_bytes": 1}],
                    [dict(self.rec["archives"][0], sha256="nothex")],
                    [dict(self.rec["archives"][0], size_bytes=-1)],
                    [self.rec["archives"][0], dict(self.rec["archives"][0])]):
            rec = dict(self.rec)
            if bad is None:
                del rec["archives"]
            else:
                rec["archives"] = bad
            self.records["records/ocp/ocp-operators.json"] = rec
            e = code_of(self, self.check)
            self.assertEqual((e.code, e.paths), ("ARCHIVES_MISSING", ["records/ocp/ocp-operators.json"]), bad)

    def test_named_but_absent(self):
        self.listed = [x for x in self.listed if not x[0].endswith("2.tar")]
        e = code_of(self, self.check)
        self.assertEqual((e.code, e.paths), ("ARCHIVE_MISSING", [self.D + "/mirror_000002.tar"]))

    def test_present_but_not_named(self):
        self.put(self.D + "/stray.bin", b"x")
        self.put(self.D + "/sub/mirror_000003.tar", b"y")
        e = code_of(self, self.check)
        self.assertEqual((e.code, e.paths), ("ARCHIVE_UNLISTED", [self.D + "/stray.bin", self.D + "/sub/mirror_000003.tar"]))

    def test_hash_differs(self):
        self.listed = [(p, "f" * 64 if p.endswith("1.tar") else h) for p, h in self.listed]
        e = code_of(self, self.check)
        self.assertEqual((e.code, e.paths), ("ARCHIVE_MISMATCH", [self.D + "/mirror_000001.tar"]))

    def test_size_differs(self):
        self.rec["archives"][1]["size_bytes"] += 1
        e = code_of(self, self.check)
        self.assertEqual((e.code, e.paths), ("ARCHIVE_MISMATCH", [self.D + "/mirror_000002.tar"]))

    def test_uses_the_listed_hash_and_does_not_hash_again(self):
        called = []
        real = vf._sha256_file
        vf._sha256_file = lambda p: called.append(p) or real(p)
        self.addCleanup(setattr, vf, "_sha256_file", real)
        self.check()
        self.assertEqual(called, [])


class CheckImages(unittest.TestCase):
    """check_images reads the layout the drop carries, not the record's claims."""
    DP = "content/oci/img--1"

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.layers = [b"layer-one", b"layer-two"]
        self.config = b"{}"
        self.blobs = {}
        self.manifest = json.dumps({"schemaVersion": 2, "config": self.desc(self.config),
                                    "layers": [self.desc(x) for x in self.layers]}).encode()
        self.index = {"manifests": [{"digest": "sha256:" + sha(self.manifest), "annotations": {
            "org.opencontainers.image.ref.name": "x-linux-amd64"}}]}
        self.write_all()

    def desc(self, data):
        self.blobs[sha(data)] = data
        return {"digest": "sha256:" + sha(data), "size": len(data)}

    def write_all(self):
        self.blobs[sha(self.manifest)] = self.manifest
        self.paths = set()
        files = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}', "index.json": json.dumps(self.index).encode()}
        files.update({"blobs/sha256/" + h: d for h, d in self.blobs.items()})
        for rel, data in files.items():
            dest = os.path.join(self.root, *(self.DP + "/" + rel).split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(data)
            self.paths.add(self.DP + "/" + rel)
        self.records = {"records/i.json": {"ecosystem": "oci", "drop_path": self.DP}}

    def run_check(self):
        return vf.check_images(self.paths, self.records, self.root)

    def test_whole_layout_passes(self):
        self.assertIsNone(self.run_check())

    def test_missing_layer_blob(self):
        gone = "%s/blobs/sha256/%s" % (self.DP, sha(self.layers[1]))
        self.paths.discard(gone)
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("IMAGE_INCOMPLETE", [gone]))

    def test_missing_config_and_manifest_blob(self):
        gone = "%s/blobs/sha256/%s" % (self.DP, sha(self.config))
        self.paths.discard(gone)
        self.assertEqual(code_of(self, self.run_check).paths, [gone])
        self.setUp()
        gone = "%s/blobs/sha256/%s" % (self.DP, sha(self.manifest))
        self.paths.discard(gone)
        self.assertEqual(code_of(self, self.run_check).paths, [gone])

    def test_no_ref_name(self):
        self.index["manifests"][0]["annotations"] = {}
        self.write_all()
        e = code_of(self, self.run_check)
        self.assertEqual((e.code, e.paths), ("IMAGE_INCOMPLETE", [self.DP + "/index.json"]))

    def test_unreadable_index(self):
        with open(os.path.join(self.root, *(self.DP + "/index.json").split("/")), "w") as f:
            f.write("nope")
        self.assertEqual(code_of(self, self.run_check).code, "IMAGE_INCOMPLETE")

    def test_other_records_are_ignored(self):
        self.records["records/f.json"] = {"ecosystem": "raw", "drop_path": "content/raw/x"}
        self.assertIsNone(self.run_check())


class Sources(unittest.TestCase):
    def summary(self, reqs):
        return {"name": "drop-20261124-79", "requests": reqs, "updated": "2026-11-24T00:00:00Z"}

    def req(self, ip, method, path, status):
        return {"ts": "2026-11-24T00:00:00Z", "ip": ip, "method": method, "path": path, "status": status}

    def test_sources(self):
        s = self.summary([
            self.req("10.77.0.10", "PUT", "a", 201),
            self.req("10.77.0.10", "PUT", "b", 204),
            self.req("10.77.0.11", "PUT", "c", 409),
            self.req("10.77.0.12", "GET", "d", 200),
            self.req("10.77.0.13", "PUT", "e", 302),
            self.req("10.77.0.14", "PUT", "f", 500),
        ])
        self.assertEqual(vf.accepted_sources(s), {"10.77.0.10": 2})
        self.assertEqual(vf.refused_count(s), 3)  # the 409, 302 and 500; the GET got 200
        self.assertFalse(vf.sums_logged(s))

    def test_sums_logged(self):
        refused = self.summary([self.req("10.77.0.10", "PUT", "SHA256SUMS", 409)])
        self.assertFalse(vf.sums_logged(refused))
        ok = self.summary([self.req("10.77.0.10", "PUT", "SHA256SUMS", 201)])
        self.assertTrue(vf.sums_logged(ok))
        self.assertEqual(vf.accepted_sources({"requests": []}), {})


if __name__ == "__main__":
    unittest.main()
