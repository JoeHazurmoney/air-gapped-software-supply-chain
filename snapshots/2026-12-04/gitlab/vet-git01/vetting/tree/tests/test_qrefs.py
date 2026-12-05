"""Tests for bin/qrefs.py, the check for a quarantine copy another drop still needs (story P1-F5-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import qrefs  # noqa: E402

HEX = "a" * 64
QPATH = "sha256/%s/tool-1.0.tar.gz" % HEX
IMAGE = "almalinux-bootc@sha256:" + HEX
THIS = "drop-20261127-3-raw"
OTHER = "drop-20261127-4-raw"
LOADED = {"status": "loaded"}


def file_index(*qpaths):
    return {"drop": "x", "files": {"content/raw/%d" % i: q for i, q in enumerate(qpaths)}, "images": {}}


def image_index(*digests):
    return {"drop": "x", "files": {},
            "images": {"content/oci/a": [{"platform": "linux/amd64", "digest": d, "tag": d[7:23]} for d in digests]}}


class Reader:
    """A read_index that keeps a list of the drops it was asked for."""

    def __init__(self, indexes):
        self.indexes, self.asked = indexes, []

    def __call__(self, drop):
        self.asked.append(drop)
        return self.indexes[drop]


class NeededByTest(unittest.TestCase):
    def test_kept_when_an_unvetted_drop_lists_it(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        read = Reader({OTHER: file_index(QPATH)})
        self.assertEqual(qrefs.needed_by(QPATH, THIS, ledger, set(), read), OTHER)

    def test_not_kept_when_that_drop_has_a_verdict(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        read = Reader({OTHER: file_index(QPATH)})
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, {OTHER}, read))
        self.assertEqual(read.asked, [])  # a vetted drop is not even read

    def test_this_drop_never_counts(self):
        ledger = {THIS: LOADED}
        read = Reader({THIS: file_index(QPATH)})
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), read))
        self.assertEqual(read.asked, [])

    def test_not_kept_when_no_other_drop_lists_it(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        read = Reader({OTHER: file_index("sha256/%s/other.bin" % ("b" * 64))})
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), read))

    def test_only_a_loaded_drop_counts(self):
        for status in ("rejected", "failed", "", None):
            ledger = {THIS: LOADED, OTHER: {"status": status}}
            read = Reader({OTHER: file_index(QPATH)})
            self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), read), status)
            self.assertEqual(read.asked, [])

    def test_odd_ledger_entries_are_skipped(self):
        ledger = {THIS: LOADED, OTHER: "loaded", "drop-20261127-5-raw": None}
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), Reader({})))

    def test_a_catalog_drop_never_keeps_a_copy(self):
        name = "drop-20261127-9-catalog"
        read = Reader({name: file_index(QPATH)})
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, {THIS: LOADED, name: LOADED}, set(), read))
        self.assertEqual(read.asked, [])

    def test_an_image_is_matched_by_its_digest(self):
        ledger = {THIS: LOADED, "drop-20261127-4-oci": LOADED}
        read = Reader({"drop-20261127-4-oci": image_index("sha256:" + "b" * 64, "sha256:" + HEX)})
        self.assertEqual(qrefs.needed_by(IMAGE, THIS, ledger, set(), read), "drop-20261127-4-oci")
        read = Reader({"drop-20261127-4-oci": image_index("sha256:" + "b" * 64)})
        self.assertIsNone(qrefs.needed_by(IMAGE, THIS, ledger, set(), read))

    def test_a_file_target_never_matches_an_image_and_the_other_way_round(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), Reader({OTHER: image_index("sha256:" + HEX)})))
        self.assertIsNone(qrefs.needed_by(IMAGE, THIS, ledger, set(), Reader({OTHER: file_index(QPATH)})))

    def test_a_file_path_ending_like_an_image_ref_is_still_a_file(self):
        target = "sha256/%s/x@sha256:%s" % (HEX, "b" * 64)
        ledger = {THIS: LOADED, OTHER: LOADED}
        read = Reader({OTHER: file_index(target)})
        self.assertEqual(qrefs.needed_by(target, THIS, ledger, set(), read), OTHER)
        # It is not searched as an image: an image with that digest does not keep it.
        read = Reader({OTHER: image_index("sha256:" + "b" * 64)})
        self.assertIsNone(qrefs.needed_by(target, THIS, ledger, set(), read))

    def test_a_target_of_neither_shape_raises(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        read = Reader({OTHER: file_index(QPATH)})
        for bad in ("", "x", "content/raw/tool", "sha256/%s" % HEX, "sha256/%s/" % HEX, "sha256/%s/a/b" % HEX,
                    "sha256/ab/x", "/sha256/%s/x" % HEX, "sha256:" + HEX, "@sha256:" + HEX, "A@sha256:" + HEX,
                    "a/b@sha256:" + HEX, "pid@sha256:abc", "Pid@sha256:" + HEX, "a@sha256:" + HEX, "good-pid@sha256:" + HEX + "0",
                    None, 5, b"x", ["x"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                qrefs.needed_by(bad, THIS, ledger, set(), read)
        self.assertEqual(read.asked, [])
        with self.assertRaises(ValueError):  # no drop to read, and still not None
            qrefs.needed_by("x", THIS, {}, set(), read)

    def test_the_first_drop_in_date_and_number_order_wins(self):
        names = ["drop-20261127-10-raw", "drop-20261127-9-raw", "drop-20261126-30-raw", "drop-20261128-1-oci"]
        ledger = dict.fromkeys(names + [THIS], LOADED)
        read = Reader({n: file_index(QPATH) for n in names})
        self.assertEqual(qrefs.needed_by(QPATH, THIS, ledger, set(), read), "drop-20261126-30-raw")
        ledger.pop("drop-20261126-30-raw")
        self.assertEqual(qrefs.needed_by(QPATH, THIS, ledger, set(), read), "drop-20261127-9-raw")

    def test_the_answer_does_not_depend_on_ledger_order(self):
        names = ["drop-20261127-4-raw", "drop-20261127-5-raw"]
        read = Reader({n: file_index(QPATH) for n in names})
        for order in (names, names[::-1]):
            ledger = dict.fromkeys(order, LOADED)
            self.assertEqual(qrefs.needed_by(QPATH, "drop-20261127-3-raw", ledger, set(), read), names[0])

    def test_a_missing_or_odd_index_does_not_match(self):
        ledger = {THIS: LOADED, OTHER: LOADED}
        for index in (None, [], "x", {}, {"files": None}, {"images": "x"}, {"images": {"p": "x"}}, {"images": {"p": ["x"]}}):
            self.assertIsNone(qrefs.needed_by(QPATH, THIS, ledger, set(), lambda d: index), repr(index))
            self.assertIsNone(qrefs.needed_by(IMAGE, THIS, ledger, set(), lambda d: index), repr(index))

    def test_a_fault_reading_an_index_passes_through(self):
        def boom(drop):
            raise OSError("nexus down")

        with self.assertRaises(OSError):
            qrefs.needed_by(QPATH, THIS, {THIS: LOADED, OTHER: LOADED}, set(), boom)


if __name__ == "__main__":
    unittest.main()
