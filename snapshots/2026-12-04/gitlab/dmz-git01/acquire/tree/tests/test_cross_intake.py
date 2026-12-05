"""The DMZ's drop checks and the intake's checks must agree on evidence (#57).

drop.py (in the acquire job) and verify.py (at the intake) each hold their own copy of the
evidence rules, because the DMZ is untrusted and neither may import the other. A copy can drift
without any single suite noticing. This test builds real drops with acquire_oci and acquire_rpm,
using their own test fixtures, and runs them through both sides. If one side's rules change, one
of these tests fails and names the side.

It needs the intake's folder next to this one, so it skips in the seeded acquire project,
which holds only the acquire folder.
"""
import hashlib
import json
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INTAKE_BIN = os.path.join(HERE, "..", "..", "intake", "bin")
sys.path.insert(0, HERE)

import drop  # noqa: E402,F401  (test_acquire_oci puts bin/ on the path first)
import test_acquire_oci as toci  # noqa: E402
import test_acquire_rpm as trpm  # noqa: E402

if os.path.isdir(INTAKE_BIN):
    sys.path.insert(0, INTAKE_BIN)
    import verify  # noqa: E402
else:
    verify = None


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def walk(root):
    return sorted(os.path.relpath(os.path.join(b, n), root).replace(os.sep, "/")
                  for b, _, files in os.walk(root) for n in files)


def merge(dst, *srcs):
    """One drop folder from the per-kind drops, as the intake sees them after the upload."""
    for src in srcs:
        for rel in walk(src):
            target = os.path.join(dst, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(src, *rel.split("/")), target)


def make_sums(root):
    """[(path, sha256)] for every file, as parse_sums returns them."""
    return [(p, hashlib.sha256(read(root, p)).hexdigest()) for p in walk(root)]


@unittest.skipIf(verify is None, "the intake folder is not next to the acquire folder")
class EvidenceAgrees(unittest.TestCase):
    """Real acquire output, through drop.py's checks and the intake's checks."""

    def setUp(self):
        self.oci = toci.Main("run_drop")
        self.oci.setUp()
        self.addCleanup(self.oci.doCleanups)
        self.rpm = trpm.Main("run_drop")
        self.rpm.setUp()
        self.addCleanup(self.rpm.doCleanups)
        # Two images: one pinned by digest only, one with a cosign key.
        cat = self.oci.write_catalog([toci.entry([self.oci.ref], id_="digest-image"),
                                      toci.entry([self.oci.ref], method="cosign-key", id_="key-image")])
        d_oci = os.path.join(self.oci.tmp.name, "drop")
        rc, out, _records, _work = self.oci.run_drop(cat, d_oci)
        self.assertEqual(rc, 0, out)
        # One rpm entry with new packages, so it carries the vendor's key.
        d_rpm = os.path.join(self.rpm.tmp.name, "drop")
        rc, out = self.rpm.run_drop(self.rpm.write_catalog([self.rpm.entry()]), d_rpm)
        self.assertEqual(rc, 0, out)
        self.root = os.path.join(self.oci.tmp.name, "merged")
        merge(self.root, d_oci, d_rpm)
        self.d_oci, self.d_rpm = d_oci, d_rpm

    def records(self, root):
        out = {}
        for p in walk(root):
            if p.startswith("records/"):
                out[p] = self.oci.read_json(os.path.join(root, *p.split("/")))
        return out

    def both(self, root):
        """Run every evidence check on both sides. Returns (drop.py's error code or None, the intake's or None)."""
        listed = make_sums(root)
        paths = {p for p, _ in listed}
        records = self.records(root)
        try:
            verify.check_coverage(paths, records)
            verify.check_evidence(listed, records, root)
            intake = None
        except verify.Reject as err:
            intake = err.code
        code = None
        for eco in ("oci", "rpm"):
            part = self.part(root, eco)
            try:
                entries = drop.scan_part(part, eco)
                drop.check_coverage(entries, drop.load_records(entries, part))
            except drop.DropError as err:
                code = err.code
        return code, intake

    def part(self, root, eco):
        """The files of one kind, as the acquire job holds them before the merge."""
        part = root + "-" + eco
        shutil.rmtree(part, ignore_errors=True)
        for rel in walk(root):
            if rel.split("/")[1] == eco:
                target = os.path.join(part, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(os.path.join(root, *rel.split("/")), target)
        return part

    def test_expected_evidence_is_there(self):
        """A digest image has one role, a cosign-key image three, an rpm entry the key. Both
        sides' contract (the file names) is the same list."""
        paths = set(walk(self.root))
        names = {p for p in paths if p.startswith("evidence/")}
        got = {}
        for p in names:
            _, eco, name, fname = p.split("/")
            got.setdefault((eco, name.split("--")[0]), set()).add(fname)
        self.assertEqual(got, {("oci", "digest-image"): {"index-manifest.json"},
                               ("oci", "key-image"): {"index-manifest.json", "cosign.pub", "cosign-signature.json"},
                               ("rpm", "example-appstream"): {"gpg-key.asc"}})
        self.assertEqual(verify._EVIDENCE_FILES, drop.EVIDENCE_FILES, "the two copies of the file names agree")

    def test_both_sides_accept_the_real_drop(self):
        self.assertEqual(self.both(self.root), (None, None))

    def test_both_sides_accept_rpm_metadata_key_evidence(self):
        """An rpm entry can carry the repository-metadata key beside the package key (#82)."""
        rel_key = "evidence/rpm/example-appstream/gpg-key.asc"
        rel_meta = "evidence/rpm/example-appstream/gpg-metadata-key.asc"
        self.assertIn(rel_key, walk(self.root))
        data = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nmetadata key\n"
        with open(os.path.join(self.root, *rel_meta.split("/")), "wb") as f:
            f.write(data)
        key_rec = self.oci.read_json(os.path.join(self.root, "records", "rpm", "example-appstream--gpg-key.json"))
        meta_rec = dict(key_rec, evidence_role="gpg-metadata-key", drop_path=rel_meta,
                        digest="sha256:" + hashlib.sha256(data).hexdigest(), size_bytes=len(data))
        with open(os.path.join(self.root, "records", "rpm", "example-appstream--gpg-metadata-key.json"),
                  "w", encoding="utf-8") as f:
            json.dump(meta_rec, f)
        self.assertEqual(self.both(self.root), (None, None))
        self.assertEqual(verify._EVIDENCE_FILES, drop.EVIDENCE_FILES)
        self.assertEqual(drop.EVIDENCE_FILES["gpg-metadata-key"], "gpg-metadata-key.asc")

    def test_both_sides_reject_a_stray_evidence_file(self):
        stray = os.path.join(self.root, "evidence", "oci", "digest-image--stray", "cosign.pub")
        os.makedirs(os.path.dirname(stray))
        with open(stray, "wb") as f:
            f.write(b"not recorded")
        self.assertEqual(self.both(self.root), ("UNCOVERED_FILE", "UNCOVERED_FILE"))

    def test_both_sides_reject_a_wrong_digest(self):
        rel = "records/rpm/example-appstream--gpg-key.json"
        path = os.path.join(self.root, *rel.split("/"))
        rec = self.oci.read_json(path)
        rec["digest"] = "sha256:" + "0" * 64
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        drop_code, intake_code = self.both(self.root)
        self.assertEqual(intake_code, "EVIDENCE_MISMATCH")
        self.assertEqual(drop_code, "EVIDENCE_MISMATCH")

    def test_both_sides_reject_a_role_filed_under_the_wrong_name(self):
        matches = [p for p in walk(self.root) if p.startswith("records/oci/key-image--") and p.endswith("cosign-key.json")]
        self.assertEqual(len(matches), 1, matches)
        path = os.path.join(self.root, *matches[0].split("/"))
        rec = self.oci.read_json(path)
        rec["evidence_role"] = "cosign-signature"   # the file is still cosign.pub
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        self.assertEqual(self.both(self.root), ("EVIDENCE_MISMATCH", "EVIDENCE_MISMATCH"))

    def image_records(self, product):
        return [p for p in walk(self.root) if p.startswith("records/oci/%s--" % product)
                and p.count("--") == 1 and p.endswith(".json")]

    def test_both_sides_reject_oci_evidence_with_no_image_record(self):
        matches = self.image_records("digest-image")
        self.assertEqual(len(matches), 1, matches)
        path = os.path.join(self.root, *matches[0].split("/"))
        rec = self.oci.read_json(path)
        rec["product_id"] = "another-image"   # the evidence of digest-image has no image of its own now
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        self.assertEqual(self.both(self.root), ("EVIDENCE_MISMATCH", "EVIDENCE_MISMATCH"))

    def test_both_sides_reject_an_oci_evidence_folder_without_a_16_hex_suffix(self):
        folders = {p.split("/")[2] for p in walk(self.root) if p.startswith("evidence/oci/digest-image--")}
        self.assertEqual(len(folders), 1, folders)
        old = folders.pop()
        new = "digest-image--ab"
        shutil.move(os.path.join(self.root, "evidence", "oci", old), os.path.join(self.root, "evidence", "oci", new))
        for rel in walk(self.root):
            if rel.startswith("records/oci/%s--" % old.split("--")[0]) and rel.endswith(".json"):
                path = os.path.join(self.root, *rel.split("/"))
                rec = self.oci.read_json(path)
                if rec.get("ecosystem") == "evidence":
                    rec["drop_path"] = rec["drop_path"].replace(old, new)
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(rec, f)
        self.assertEqual(self.both(self.root), ("EVIDENCE_MISMATCH", "EVIDENCE_MISMATCH"))

    def test_both_sides_give_a_code_for_unhashable_oci_record_fields(self):
        """A list or dict in product_id or drop_path must be a coded reject on both sides, never a crash."""
        matches = self.image_records("digest-image")
        self.assertEqual(len(matches), 1, matches)
        path = os.path.join(self.root, *matches[0].split("/"))
        good = self.oci.read_json(path)
        for field, value, want in (("product_id", ["x"], "EVIDENCE_MISMATCH"), ("product_id", {"x": 1}, "EVIDENCE_MISMATCH"),
                                   ("drop_path", ["x"], "NO_DROP_PATH")):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(dict(good, **{field: value}), f)
            drop_code, intake_code = self.both(self.root)
            self.assertEqual(intake_code, want, (field, value))
            # drop.py reads records in file order, so the orphaned evidence record may be refused first
            self.assertIn(drop_code, (want, "EVIDENCE_MISMATCH"), (field, value))

    def test_both_sides_reject_a_record_that_points_into_evidence(self):
        """Only an evidence record may own a file under evidence/."""
        rel = "evidence/rpm/some-product/gpg-key.asc"
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(b"owned by a package record")
        rec_path = os.path.join(self.root, "records", "rpm", "some-product--pkg.json")
        with open(rec_path, "w", encoding="utf-8") as f:
            json.dump({"ecosystem": "rpm", "product_id": "some-product", "drop_path": rel}, f)
        self.assertEqual(self.both(self.root), ("EVIDENCE_MISMATCH", "EVIDENCE_MISMATCH"))


if __name__ == "__main__":
    unittest.main()
