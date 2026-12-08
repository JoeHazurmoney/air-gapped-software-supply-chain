"""Tests for make_test_drop.py. Run: cd lab/playbooks/files/tests && python -m unittest -v"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "seed", "intake", "bin"))

import make_test_drop as m  # noqa: E402
import verify  # noqa: E402

DROP = "drop-20261123-9123456"


def _read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, DROP)

    def build(self, case, drop=DROP):
        return m.build(self.tmp.name, drop, case)

    def listed(self):
        return verify.parse_sums(_read(self.root, "SHA256SUMS").decode())

    def records(self, paths):
        return {p: json.loads(_read(self.root, p)) for p in paths if p.startswith("records/")}

    def test_good_passes_the_jobs_own_checks(self):
        order = self.build("good")
        listed = self.listed()
        verify.full_check(self.root, listed)
        paths = {p for p, _ in listed}
        verify.check_coverage(paths, self.records(paths))
        verify.check_evidence(listed, self.records(paths), self.root)
        self.assertEqual(order[-1], "SHA256SUMS")
        self.assertEqual(sorted(order[:-1]), sorted(paths))

    def test_sums_are_sorted_and_leave_itself_out(self):
        self.build("good")
        paths = [p for p, _ in self.listed()]
        self.assertEqual(paths, sorted(paths))
        self.assertNotIn("SHA256SUMS", paths)

    def test_layout(self):
        self.build("good")
        paths = {p for p, _ in self.listed()}
        self.assertIn("content/raw/s2-test/hello.txt", paths)
        self.assertIn("records/raw/s2-test--hello.txt.json", paths)
        folders = {p.split("/")[2] for p in paths if p.startswith("content/oci/")}
        self.assertEqual(len(folders), 1)
        folder = "content/oci/" + folders.pop()
        self.assertTrue(folder.split("--")[1].isalnum() and len(folder.split("--")[1]) == 16)
        for need in ("oci-layout", "index.json"):
            self.assertIn(folder + "/" + need, paths)
        self.assertEqual(sum(p.startswith(folder + "/blobs/sha256/") for p in paths), 3)

    def test_oci_records_and_digests(self):
        self.build("good")
        paths = {p for p, _ in self.listed()}
        recs = self.records(paths)
        oci = [r for r in recs.values() if r["ecosystem"] == "oci"]
        self.assertEqual(len(oci), 1)
        r = oci[0]
        self.assertEqual(r["product_id"], "s2-test-image")
        self.assertEqual(r["content"][0]["platform"], "linux/amd64")
        self.assertEqual(r["digest"], r["content"][0]["digest"])
        digest = r["digest"].split(":")[1]
        manifest = _read(self.root, r["drop_path"] + "/blobs/sha256/" + digest)
        self.assertEqual(hashlib.sha256(manifest).hexdigest(), digest)
        index = json.loads(_read(self.root, r["drop_path"] + "/index.json"))
        (entry,) = index["manifests"]
        self.assertEqual(entry["digest"], r["digest"])
        self.assertEqual(entry["annotations"]["org.opencontainers.image.ref.name"], digest[:12] + "-linux-amd64")
        self.assertTrue(r["drop_path"].endswith("--" + digest[:16]))
        mf = json.loads(manifest)
        for blob in [mf["config"]] + mf["layers"]:
            data = _read(self.root, r["drop_path"] + "/blobs/sha256/" + blob["digest"].split(":")[1])
            self.assertEqual(len(data), blob["size"])
            self.assertEqual("sha256:" + hashlib.sha256(data).hexdigest(), blob["digest"])

    def test_good_carries_an_evidence_file_and_its_record(self):
        self.build("good")
        paths = {p for p, _ in self.listed()}
        (ev,) = [p for p in paths if p.startswith("evidence/")]
        folder = ev.split("/")[2]
        self.assertEqual(ev, "evidence/oci/%s/index-manifest.json" % folder)
        (oci,) = [r for r in self.records(paths).values() if r["ecosystem"] == "oci"]
        self.assertEqual(folder, oci["drop_path"].split("/")[2], "it sits beside the image it vouches for")
        (rec,) = [r for r in self.records(paths).values() if r["ecosystem"] == "evidence"]
        data = _read(self.root, ev)
        self.assertEqual((rec["evidence_for"], rec["evidence_role"], rec["drop_path"]), ("oci", "index-manifest", ev))
        self.assertEqual((rec["digest"], rec["size_bytes"]), ("sha256:" + hashlib.sha256(data).hexdigest(), len(data)))
        self.assertEqual(rec["digest"], oci["digest"], "it is the manifest the image pins")

    def test_stray_evidence_is_sealed_but_has_no_record(self):
        order = self.build("stray-evidence")
        self.assertIn(m.STRAY_EVIDENCE, order)
        listed = self.listed()
        self.assertIn(m.STRAY_EVIDENCE, [p for p, _ in listed])
        verify.full_check(self.root, listed)   # nothing else is wrong with it
        paths = {p for p, _ in listed}
        with self.assertRaises(verify.Reject) as cm:
            verify.check_coverage(paths, self.records(paths))
        self.assertEqual(cm.exception.code, "UNCOVERED_FILE")
        self.assertEqual(cm.exception.paths, [m.STRAY_EVIDENCE])

    def test_evidence_mismatch_has_a_wrong_digest_in_the_record(self):
        order = self.build("evidence-mismatch")
        self.assertEqual(order[-1], "SHA256SUMS")
        listed = self.listed()
        verify.full_check(self.root, listed)
        paths = {p for p, _ in listed}
        records = self.records(paths)
        verify.check_coverage(paths, records)   # coverage is fine: the file and record both exist
        with self.assertRaises(verify.Reject) as cm:
            verify.check_evidence(listed, records, self.root)
        self.assertEqual(cm.exception.code, "EVIDENCE_MISMATCH")
        self.assertEqual(len(cm.exception.paths), 1)
        self.assertIn("--index-manifest.json", cm.exception.paths[0])

    def test_digest_mismatch_has_a_wrong_sha384_in_the_raw_record(self):
        order = self.build("digest-mismatch")
        self.assertEqual(order[-1], "SHA256SUMS")
        listed = self.listed()
        verify.full_check(self.root, listed)   # the SHA-256 side is fine
        paths = {p for p, _ in listed}
        records = self.records(paths)
        (raw,) = [r for r in records.values() if r["ecosystem"] == "raw"]
        data = _read(self.root, m.RAW_FILE)
        good = hashlib.sha384(data).hexdigest()
        got = raw["digests"]["sha384"]
        self.assertEqual(list(raw["digests"]), ["sha384"])
        self.assertEqual((len(got), got[:-1]), (96, good[:-1]), "only the last digit changed")
        self.assertNotEqual(got, good)
        for r in records.values():
            if r is not raw:
                self.assertNotIn("digests", r)
        with self.assertRaises(verify.Reject) as cm:
            verify.full_check(self.root, listed, {m.RAW_FILE: raw["digests"]})
        self.assertEqual((cm.exception.code, cm.exception.paths), ("DIGEST_MISMATCH", [m.RAW_FILE]))
        verify.check_coverage(paths, records)  # coverage and evidence are fine
        verify.check_evidence(listed, records, self.root)

    def test_good_has_no_digests(self):
        self.build("good")
        for r in self.records({p for p, _ in self.listed()}).values():
            self.assertNotIn("digests", r)

    def test_records_have_the_schema_fields(self):
        self.build("good")
        paths = {p for p, _ in self.listed()}
        for r in self.records(paths).values():
            for key in ("schema_version", "source_url", "acquired_at", "verification", "tool",
                        "catalog_commit", "ecosystem", "product_id", "drop_path"):
                self.assertIn(key, r)
            self.assertEqual(r["schema_version"], 1)
        raw = [r for r in self.records(paths).values() if r["ecosystem"] == "raw"][0]
        self.assertEqual(raw["drop_path"], "content/raw/s2-test/hello.txt")

    def test_each_drop_has_its_own_hashes(self):
        self.build("good")
        first = dict(self.listed())
        other = "drop-20261123-9123457"
        self.build("good", other)
        root2 = os.path.join(self.tmp.name, other)
        second = dict(verify.parse_sums(_read(root2, "SHA256SUMS").decode()))
        for path in ("content/raw/s2-test/hello.txt",):
            self.assertNotEqual(first[path], second[path])
        oci1 = {p for p in first if p.startswith("content/oci/")}
        oci2 = {p for p in second if p.startswith("content/oci/")}
        self.assertFalse(oci1 & oci2)

    def test_byte_flipped_fails_the_full_check_on_the_raw_file_only(self):
        self.build("byte-flipped")
        with self.assertRaises(verify.Reject) as cm:
            verify.full_check(self.root, self.listed())
        self.assertEqual(cm.exception.code, "HASH_MISMATCH")
        self.assertEqual(cm.exception.paths, ["content/raw/s2-test/hello.txt"])
        good_len = len(("hello from %s\n" % DROP).encode())
        self.assertEqual(len(_read(self.root, m.RAW_FILE)), good_len)

    def test_extra_has_an_unlisted_file(self):
        order = self.build("extra")
        self.assertIn(m.EXTRA_FILE, order)
        self.assertNotIn(m.EXTRA_FILE, [p for p, _ in self.listed()])
        with self.assertRaises(verify.Reject) as cm:
            verify.full_check(self.root, self.listed())
        self.assertEqual(cm.exception.code, "UNLISTED_FILE")

    def test_missing_lists_a_file_the_order_leaves_out(self):
        order = self.build("missing")
        self.assertNotIn(m.RAW_FILE, order)
        self.assertIn(m.RAW_FILE, [p for p, _ in self.listed()])
        self.assertEqual(order[-1], "SHA256SUMS")

    def test_late_uploads_a_listed_file_after_the_seal(self):
        order = self.build("late")
        self.assertEqual(order[-2:], ["SHA256SUMS", m.LATE_FILE])
        self.assertIn(m.LATE_FILE, [p for p, _ in self.listed()])
        self.assertEqual(order.count(m.LATE_FILE), 1)
        verify.full_check(self.root, self.listed())

    def test_unsealed_has_no_sums(self):
        order = self.build("unsealed")
        self.assertNotIn("SHA256SUMS", order)
        self.assertFalse(os.path.exists(os.path.join(self.root, "SHA256SUMS")))
        self.assertTrue(order)

    def test_order_has_no_duplicates_and_all_exist(self):
        for case in m.CASES:
            with tempfile.TemporaryDirectory() as tmp:
                order = m.build(tmp, DROP, case)
                self.assertEqual(len(order), len(set(order)), case)
                for p in order:
                    self.assertTrue(os.path.isfile(os.path.join(tmp, DROP, *p.split("/"))), (case, p))

    def test_unknown_case(self):
        with self.assertRaises(ValueError):
            self.build("nope")

    def test_cli_prints_the_order(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = m.main(["make_test_drop.py", self.tmp.name, DROP, "good"])
        self.assertEqual(rc, 0)
        lines = buf.getvalue().splitlines()
        self.assertEqual(lines[-1], "SHA256SUMS")
        self.assertEqual(lines, sorted(lines[:-1]) + ["SHA256SUMS"])


class CatalogCase(unittest.TestCase):
    """The catalog kind: <out_dir> <drop> catalog <bundle> <commit> (P1-F1-S5)."""
    COMMIT = "ab12cd34ef56" + "0" * 28

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = os.path.join(self.tmp.name, "src.bundle")
        with open(self.bundle, "wb") as f:
            f.write(b"not a real bundle, only bytes to hash\n")
        self.drop = "drop-20261123-9123456-catalog"

    def test_catalog_case(self):
        order = m.build(self.tmp.name, self.drop, "catalog", bundle=self.bundle, commit=self.COMMIT)
        root = os.path.join(self.tmp.name, self.drop)
        name = "content/catalog/dmz-catalog-ab12cd34ef56.bundle"
        rec_path = "records/catalog/dmz-catalog.json"
        self.assertEqual(order, [name, rec_path, "SHA256SUMS"])
        data = _read(root, name)
        self.assertEqual(data, _read(self.tmp.name, "src.bundle"))
        rec = json.loads(_read(root, rec_path))
        self.assertEqual(rec["digest"], "sha256:" + hashlib.sha256(data).hexdigest())
        self.assertEqual(rec["size_bytes"], len(data))
        self.assertEqual(rec["catalog_commit"], self.COMMIT)
        self.assertEqual(rec["drop_path"], name)
        self.assertEqual((rec["product_id"], rec["ecosystem"]), ("dmz-catalog", "catalog"))
        self.assertEqual(rec["verification"]["method"], "git-bundle")
        self.assertEqual(rec["verification"]["result"], "verified")
        self.assertNotIn("@", rec["source_url"])
        listed = dict(verify.parse_sums(_read(root, "SHA256SUMS").decode()))
        self.assertEqual(sorted(listed), [name, rec_path])
        verify.full_check(root, sorted(listed.items()))

    def test_catalog_needs_a_bundle_and_a_commit(self):
        with self.assertRaises(ValueError):
            m.build(self.tmp.name, self.drop, "catalog")
        with self.assertRaises(ValueError):
            m.build(self.tmp.name, self.drop, "catalog", bundle=self.bundle, commit="abc")

    def test_catalog_cli(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = m.main(["make_test_drop.py", self.tmp.name, self.drop, "catalog", self.bundle, self.COMMIT])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().splitlines()[-1], "SHA256SUMS")


class Ages(unittest.TestCase):
    def test_newest_file_sets_the_age(self):
        from datetime import datetime, timezone
        now = datetime(2026, 11, 24, 3, 0, 0, tzinfo=timezone.utc)
        items = [{"path": "/drop-1/a", "blobCreated": "2026-11-24T01:00:00.123+00:00"},
                 {"path": "drop-1/b", "blobCreated": "2026-11-24T02:00:00.000Z"},
                 {"path": "drop-2/a", "blobCreated": "2026-11-23T03:00:00.000+00:00"}]
        self.assertEqual(m.newest_ages(items, now), [("drop-1", 3600), ("drop-2", 86400)])


class Bytes(unittest.TestCase):
    def test_sums_file_sizes(self):
        items = [{"path": "/a", "fileSize": 10}, {"path": "b", "fileSize": 0}, {"path": "c", "fileSize": 5}]
        self.assertEqual(m.asset_bytes(items), (3, 15))
        self.assertEqual(m.asset_bytes([]), (0, 0))

    def test_an_asset_without_a_size_is_an_error(self):
        with self.assertRaises(ValueError):
            m.asset_bytes([{"path": "/a", "fileSize": 1}, {"path": "/b"}])


if __name__ == "__main__":
    unittest.main()
