"""Tests for bin/checks.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import catalog  # noqa: E402
import checks  # noqa: E402
import drop_map as dmap  # noqa: E402
import scan_db  # noqa: E402
import test_check_oci as check_oci_tests  # noqa: E402
from verdict import combine  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


SYFT = b"the syft archive"
SUMS = "syft_1.57.2_checksums.txt"  # the base name of the syft entry's checksums_url
GRYPE = b"the grype archive"
ENTRIES = {
    "syft": {"id": "syft", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": sha(SYFT),
                                                                "identity": "i", "issuer": "x"},
             "source": {"url": "https://h/syft_1.57.2_linux_amd64.tar.gz",
                        "checksums_url": "https://h/syft_1.57.2_checksums.txt",
                        "checksums_bundle_url": "https://h/syft_1.57.2_checksums.txt.sigstore.json"}},
    "oc-mirror": {"id": "oc-mirror", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": sha(b"oc")},
                  "source": {"checksums_url": "https://h/4.22.22/sha256sum.txt",
                             "checksums_signed_url": "https://h/4.22.22/sha256sum.txt.gpg"}},
    "ansible-community-general": {"id": "ansible-community-general", "ecosystem": "raw",
                                  "verification": {"method": "sha256", "sha256": sha(b"ansible")},
                                  "source": {"url": "https://h/community-general-1.tar.gz"}},
    "grype": {"id": "grype", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": sha(GRYPE)}},
    "clamav-db": {"id": "clamav-db", "ecosystem": "raw",
                  "source": {"feed": "clamav-cvd", "files": ["main.cvd", "daily.cvd", "bytecode.cvd"]},
                  "verification": {"method": "vendor-signature"}},
    "grype-db": {"id": "grype-db", "ecosystem": "raw",
                 "source": {"feed": "grype-db-v6", "listing_url": "https://h/databases/v6/latest.json"},
                 "verification": {"method": "listing"}},
    "gl-image": {"id": "gl-image", "ecosystem": "oci", "verification": {"method": "cosign-keyless"}},
    "odd": {"id": "odd", "ecosystem": "oci", "verification": {"method": "magic"}},
    "weird-raw": {"id": "weird-raw", "ecosystem": "raw", "verification": {"method": "gpg"}},
}


class FakeNexus:
    def __init__(self, files):
        self.files, self.fault_bytes = files, None

    def download(self, repo, path, dest):
        assert repo == "quarantine-raw"
        with open(dest, "wb") as f:
            f.write(self.files[path])


class FakeTools:
    def __init__(self, rc=0, out=b"Version: 27\nVerification OK.\n"):
        self.rc, self.out = rc, out

    def run(self, argv, stdin=None):
        return self.rc, self.out, b""


def item(path, data, product, eco="raw", metadata_type=None, tag="x", rpath="records/r.json"):
    rec = {"product_id": product, "ecosystem": eco}
    if metadata_type:
        rec["metadata_type"] = metadata_type
    return dmap.Item(path, "file", sha256=sha(data), qpath="sha256/%s/%s" % (sha(data), tag),
                     record=rec, record_path=rpath, product_id=product)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.work = d.name
        self.files = {}

    def run_group(self, items, tools=None, dm=None):
        for i in items:
            if i.qpath:
                self.files[i.qpath] = self.data[i.path]
        ctx = checks.Ctx(FakeNexus(self.files), tools or FakeTools(), None, self.work, dm)
        return checks.check_group(items[0].product_id, items, ENTRIES, ctx)

    def verdict(self, items, tools=None, dm=None):
        out = self.run_group(items, tools, dm)
        return {p: combine(c) for p, c in out.items()}


class NotCheckableTest(Base):
    def test_supporting_file_keeps_its_code_on_the_match(self):
        self.data = {SUMS: b"sums"}
        out = self.run_group([item(SUMS, b"sums", "syft", metadata_type="checksums")])
        self.assertEqual((out[SUMS][0].name, out[SUMS][0].code), ("supporting-file", "SUPPORTING_FILE"))
        self.assertEqual((out[SUMS][-1].name, out[SUMS][-1].result), ("catalog-match", "passed"))

    def test_supporting_file_not_checkable(self):
        self.data = {SUMS: b"sums"}
        v = self.verdict([item(SUMS, b"sums", "syft", metadata_type="checksums")])
        self.assertEqual(v[SUMS], ("not-checkable", "SUPPORTING_FILE"))

    def test_grype_listing_not_checkable(self):
        self.data = {"l": b"{}"}
        v = self.verdict([item("l", b"{}", "grype-db")])
        self.assertEqual(v["l"], ("not-checkable", "NO_OFFLINE_CHECK"))

    def keyless_group(self, pinned):
        """check_group on a hash-correct image whose entry is cosign-keyless (pinned or not)."""
        idx, pin, dig, reg = check_oci_tests.synthetic()
        pins = (pin,) if pinned else ("sha256:" + "0" * 64,)
        ent = check_oci_tests.entry("cosign-keyless", platforms=["linux/amd64", "linux/arm64"], pins=pins)
        item, ctx = check_oci_tests.make(index=idx, digests=tuple(dig.values()), registry=reg,
                                         roles=("index-manifest",))
        self.addCleanup(lambda: shutil.rmtree(ctx.workdir, ignore_errors=True))
        return pin, checks.check_group(item.product_id, [item], {item.product_id: ent}, ctx)[item.path]

    def test_keyless_not_checkable(self):
        pin, out = self.keyless_group(pinned=True)
        self.assertEqual(combine(out), ("not-checkable", "NO_OFFLINE_CHECK"))
        self.assertEqual([c.name for c in out], ["stored", "index", "signature", "catalog-match"])
        self.assertEqual(out[-1].match["by"], "digest")
        self.assertEqual(out[-1].match["value"], pin)

    def test_keyless_entry_unpinned_image_is_rejected(self):
        _, out = self.keyless_group(pinned=False)
        self.assertEqual(combine(out), ("rejected", "NOT_PINNED"))

    def test_unknown_method(self):
        i = dmap.Item("img", "image", images=[], record={"product_id": "odd", "ecosystem": "oci"},
                      record_path="r", product_id="odd")
        out = checks.check_group("odd", [i], ENTRIES, checks.Ctx(None, None, None, self.work, None))
        self.assertEqual(combine(out["img"]), ("not-checkable", "METHOD_NOT_SUPPORTED"))

    def test_raw_entry_with_unsupported_method(self):
        self.data = {"a": b"x"}
        v = self.verdict([item("a", b"x", "weird-raw")])
        self.assertEqual(v["a"], ("not-checkable", "METHOD_NOT_SUPPORTED"))
        self.assertEqual(os.listdir(self.work), [])


class RejectedTest(Base):
    """An item the catalog does not name is rejected, not parked as not-checkable (story P1-F4-S3)."""

    def test_unknown_product_is_rejected_not_in_catalog(self):
        self.data = {"a": b"x"}
        out = self.run_group([item("a", b"x", "nope")])
        self.assertEqual(combine(out["a"]), ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual([c.name for c in out["a"]], ["catalog-match"])
        self.assertEqual(os.listdir(self.work), [])

    def test_no_record_is_rejected_not_in_catalog(self):
        i = dmap.Item("a", "file", sha256=sha(b"x"), qpath="q")
        out = checks.check_group(None, [i], ENTRIES, checks.Ctx(None, None, None, self.work, None))
        self.assertEqual(combine(out["a"]), ("rejected", "NOT_IN_CATALOG"))

    def test_wrong_ecosystem_is_rejected(self):
        self.data = {"s": SYFT}
        v = self.verdict([item("s", SYFT, "gl-image")])
        self.assertEqual(v["s"], ("rejected", "WRONG_ECOSYSTEM"))

    def test_commented_out_entry_is_not_in_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("big.yaml", "# id: big\n# ecosystem: raw\n"),
                               ("syft.yaml", "id: syft\necosystem: raw\n")):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            entries = catalog.load(d)
        self.assertNotIn("big", entries)
        i = item("a", b"x", "big")
        out = checks.check_group("big", [i], entries, checks.Ctx(None, None, None, self.work, None))
        self.assertEqual(combine(out["a"]), ("rejected", "NOT_IN_CATALOG"))


class EveryItemTest(Base):
    def test_every_item_ends_with_one_catalog_match(self):
        self.data = {"s": SYFT, "u": b"u", "sums": b"sums"}
        items = [item("s", SYFT, "syft"), item("sums", b"sums", "syft", metadata_type="checksums", tag="y"),
                 item("u", b"u", "nope")]
        ctx = checks.Ctx(FakeNexus({i.qpath: self.data[i.path] for i in items}), FakeTools(), None, self.work, None)
        out = {}
        for i in items:
            out.update(checks.check_group(i.product_id, [i], ENTRIES, ctx))
        gl = dmap.Item("img", "image", images=[], record={"product_id": "odd", "ecosystem": "oci"},
                       record_path="r", product_id="odd")
        out.update(checks.check_group("odd", [gl], ENTRIES, ctx))
        self.assertEqual(len(out), 4)
        for path, cs in out.items():
            names = [c.name for c in cs]
            self.assertEqual(names[-1], "catalog-match", path)
            self.assertEqual(Counter(names)["catalog-match"], 1, path)
        self.assertEqual(out["s"][-1].match, {"entry": "syft", "by": "sha256", "value": sha(SYFT)})
        self.assertIsNone(out["u"][-1].match)

    def test_one_group_of_several_items_gets_one_match_each(self):
        # One check_group call with a product file, two supporting files and one stray file.
        self.data = {"s": SYFT, SUMS: b"sums", "other.txt": b"other", "stray": b"stray"}
        items = [item("s", SYFT, "syft", tag="a"),
                 item(SUMS, b"sums", "syft", metadata_type="checksums", tag="b"),
                 item("other.txt", b"other", "syft", metadata_type="checksums", tag="c"),
                 item("stray", b"stray", "syft", tag="d")]
        out = self.run_group(items)
        self.assertEqual(set(out), {"s", SUMS, "other.txt", "stray"})
        for path, cs in out.items():
            self.assertEqual([c.name for c in cs].count("catalog-match"), 1, path)
            self.assertEqual(cs[-1].name, "catalog-match", path)
        self.assertEqual(out["s"][-1].match["by"], "sha256")
        self.assertEqual(out[SUMS][-1].match["by"], "file-name")
        self.assertEqual(combine(out["other.txt"]), ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(combine(out["stray"]), ("rejected", "HASH_MISMATCH"))


class RawTest(Base):
    def test_sha256_passes_and_workdir_is_cleaned(self):
        self.data = {"s": SYFT}
        v = self.verdict([item("s", SYFT, "syft")])
        self.assertEqual(v["s"], ("passed", None))
        self.assertEqual(os.listdir(self.work), [])

    def test_cvd_passes(self):
        self.data = {"c/main.cvd": b"cvd"}
        v = self.verdict([item("c/main.cvd", b"cvd", "clamav-db")])
        self.assertEqual(v["c/main.cvd"], ("passed", None))

    def test_raw_sha256_match_names_the_pin(self):
        self.data = {"s": SYFT}
        out = self.run_group([item("s", SYFT, "syft")])
        self.assertEqual(out["s"][-1].match, {"entry": "syft", "by": "sha256", "value": sha(SYFT)})

    def test_raw_wrong_hash_keeps_hash_mismatch(self):
        self.data = {"s": SYFT}
        out = self.run_group([item("s", SYFT, "grype")])
        self.assertEqual(combine(out["s"]), ("rejected", "HASH_MISMATCH"))
        self.assertEqual((out["s"][-1].result, out["s"][-1].code), ("failed", "NOT_IN_CATALOG"))

    def test_cvd_match_names_the_file(self):
        self.data = {"c/main.cvd": b"cvd"}
        out = self.run_group([item("c/main.cvd", b"cvd", "clamav-db")])
        self.assertEqual(out["c/main.cvd"][-1].match,
                         {"entry": "clamav-db", "by": "file-name", "value": "main.cvd"})

    def test_cvd_unlisted_name_keeps_not_listed(self):
        self.data = {"c/evil.cvd": b"cvd"}
        out = self.run_group([item("c/evil.cvd", b"cvd", "clamav-db")])
        last = out["c/evil.cvd"][-1]
        self.assertEqual(combine(out["c/evil.cvd"]), ("rejected", "NOT_LISTED"))
        self.assertEqual((last.name, last.result, last.code), ("catalog-match", "failed", "NOT_IN_CATALOG"))

    def test_cvd_not_listed_rejected(self):
        self.data = {"c/evil.cvd": b"cvd"}
        v = self.verdict([item("c/evil.cvd", b"cvd", "clamav-db")])
        self.assertEqual(v["c/evil.cvd"], ("rejected", "NOT_LISTED"))

    def test_fetch_hash_differs_is_map_changed(self):
        i = item("s", SYFT, "syft")
        i.sha256 = sha(b"something else")
        self.files[i.qpath] = SYFT
        ctx = checks.Ctx(FakeNexus(self.files), FakeTools(), None, self.work, None)
        with self.assertRaises(dmap.MapError) as cm:
            checks.fetch(ctx, i.path, i.qpath, i.sha256)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        self.assertEqual(os.listdir(self.work), [])


class FetchDigestsTest(Base):
    """checks.fetch also checks the extra digests of the item's record (P2-F9-S1 R7)."""
    DATA = b"the syft archive"
    D384 = hashlib.sha384(DATA).hexdigest()

    def ctx(self, dm=None, nexus=None):
        self.files = {"sha256/%s/x" % sha(self.DATA): self.DATA}
        return checks.Ctx(nexus or FakeNexus(self.files), FakeTools(), None, self.work, dm)

    def fetch(self, ctx, digests):
        return checks.fetch(ctx, "p/s", "sha256/%s/x" % sha(self.DATA), sha(self.DATA), digests)

    def test_right_sha384_passes(self):
        self.assertTrue(os.path.exists(self.fetch(self.ctx(), {"sha384": self.D384})))

    def test_no_digests_passes_as_before(self):
        self.assertTrue(os.path.exists(self.fetch(self.ctx(), None)))

    def test_wrong_sha384_is_map_changed_naming_it(self):
        with self.assertRaises(dmap.MapError) as cm:
            self.fetch(self.ctx(), {"sha384": "0" * 96})
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        self.assertIn("sha384", cm.exception.message)
        self.assertEqual(os.listdir(self.work), [])

    def test_bad_digest_maps_are_map_changed_and_leave_nothing(self):
        for bad in ("abc", {"md5": "x"}, {}, ["sha384"], {"sha384": "short"}):
            with self.subTest(bad=bad):
                with self.assertRaises(dmap.MapError) as cm:
                    self.fetch(self.ctx(), bad)
                self.assertEqual(cm.exception.code, "MAP_CHANGED")
                self.assertEqual(os.listdir(self.work), [])

    def test_skipped_item_from_approved_raw_checks_the_extras_too(self):
        class Both:
            def __init__(self, data):
                self.data = data

            def download(self, repo, path, dest):
                if repo == "quarantine-raw":
                    raise checks.NexusError("gone", 404)
                with open(dest, "wb") as f:
                    f.write(self.data)

        i = item("p/s", self.DATA, "syft")
        i.skipped = True
        dm = dmap.DropMap("d", {}, {}, {}, [i])
        ctx = self.ctx(dm, Both(self.DATA))
        self.assertTrue(os.path.exists(checks.fetch(ctx, i.path, i.qpath, i.sha256, {"sha384": self.D384})))
        with self.assertRaises(dmap.MapError) as cm:
            checks.fetch(ctx, i.path, i.qpath, i.sha256, {"sha384": "0" * 96})
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        self.assertIn("sha384", cm.exception.message)
        self.assertEqual(os.listdir(self.work), [])


class SupportingFileTest(Base):
    def supporting(self, path, product, kind):
        self.data = {path: b"sums"}
        out = self.run_group([item(path, b"sums", product, metadata_type=kind)])
        return out[path]

    def test_syft_bundle_matches(self):
        cs = self.supporting("syft_1.57.2_checksums.txt.sigstore.json", "syft", "checksums-signature")
        self.assertEqual(cs[-1].match, {"entry": "syft", "by": "file-name",
                                        "value": "syft_1.57.2_checksums.txt.sigstore.json"})
        self.assertEqual(combine(cs), ("not-checkable", "SUPPORTING_FILE"))

    def test_checksums_file_matches(self):
        cs = self.supporting("dir/syft_1.57.2_checksums.txt", "syft", "checksums")
        self.assertEqual(cs[-1].match["by"], "file-name")
        self.assertEqual(combine(cs), ("not-checkable", "SUPPORTING_FILE"))

    def test_oc_mirror_gpg_signature_matches(self):
        cs = self.supporting("sha256sum.txt.gpg", "oc-mirror", "checksums-signature")
        self.assertEqual(cs[-1].match, {"entry": "oc-mirror", "by": "file-name", "value": "sha256sum.txt.gpg"})
        self.assertEqual(combine(cs), ("not-checkable", "SUPPORTING_FILE"))

    def test_supporting_file_with_another_name_is_rejected(self):
        cs = self.supporting("other.txt", "syft", "checksums")
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))
        self.assertIsNone(cs[-1].match)

    def test_supporting_file_for_an_entry_without_that_url_is_rejected(self):
        cs = self.supporting("checksums.txt", "ansible-community-general", "checksums")
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))

    def test_checksums_name_does_not_match_the_signature_role(self):
        cs = self.supporting("syft_1.57.2_checksums.txt", "syft", "checksums-signature")
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))

    def test_unknown_metadata_type_is_rejected(self):
        cs = self.supporting("syft_1.57.2_checksums.txt", "syft", "mystery")
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))


DB = b"the grype database archive"


def listing_doc(checksum="sha256:" + sha(DB)):
    return json.dumps({"status": "active", "schemaVersion": "v6.1.10", "built": "2026-11-22T06:19:59Z",
                       "path": "vulnerability-db_v6.1.10.tar.zst", "checksum": checksum}).encode()


class FeedListingTest(Base):
    """grype-db: the archive must hash to the checksum in the drop's own listing (story P1-F4-S3)."""

    def drop(self, listings):
        """The archive item plus one listing item per entry of `listings` (bytes), with a DropMap."""
        db = item("db/vulnerability-db_v6.1.10.tar.zst", DB, "grype-db", tag="d", rpath="records/db.json")
        items, records = [db], {"records/db.json": db.record}
        self.data = {db.path: DB}
        for n, raw in enumerate(listings):
            li = item("listing/latest%d.json" % n, raw, "grype-db", metadata_type="listing", tag="l%d" % n,
                      rpath="records/l%d.json" % n)
            items.append(li)
            records[li.record_path] = li.record
            self.data[li.path] = raw
        for i in items:
            self.files[i.qpath] = self.data[i.path]
        return db, dmap.DropMap("drop-x", {}, records, {}, items)

    def checks_for(self, listings, product=None):
        db, dm = self.drop(listings)
        if product:
            for rec in dm.records.values():
                if rec.get("metadata_type"):
                    rec["product_id"] = product
        ctx = checks.Ctx(FakeNexus(self.files), FakeTools(), None, self.work, dm)
        return checks.check_group("grype-db", [db], ENTRIES, ctx)[db.path]

    def test_grype_db_matches_its_listing(self):
        cs = self.checks_for([listing_doc()])
        self.assertEqual(combine(cs), ("not-checkable", "NO_OFFLINE_CHECK"))
        self.assertEqual(cs[-1].match, {"entry": "grype-db", "by": "listing", "value": sha(DB)})
        self.assertEqual(os.listdir(self.work), [])

    def test_grype_db_matches_a_bare_hex_checksum(self):
        self.assertEqual(self.checks_for([listing_doc(sha(DB))])[-1].match["by"], "listing")

    def test_grype_db_other_hash_is_rejected(self):
        cs = self.checks_for([listing_doc("sha256:" + sha(b"another archive"))])
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))
        self.assertIsNone(cs[-1].match)

    def test_grype_db_unreadable_listing_is_rejected(self):
        cs = self.checks_for([b"not json"])
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(cs[-1].detail, "the listing is not readable")

    def test_grype_db_deeply_nested_listing_is_rejected(self):
        cs = self.checks_for([b"[" * 200000])
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(cs[-1].detail, "the listing is not readable")

    def test_grype_db_listing_that_is_not_an_object_is_rejected(self):
        cs = self.checks_for([b"[1, 2]"])
        self.assertEqual(cs[-1].detail, "the listing is not readable")

    def test_grype_db_oversize_listing_is_rejected(self):
        pad = b" " * checks.MAX_LISTING_BYTES
        cs = self.checks_for([listing_doc() + pad])
        self.assertEqual(combine(cs), ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(cs[-1].detail, "the listing is not readable")

    def test_grype_db_listing_at_the_cap_is_read(self):
        doc = listing_doc()
        cs = self.checks_for([doc + b" " * (checks.MAX_LISTING_BYTES - len(doc))])
        self.assertEqual(cs[-1].match["by"], "listing")

    def test_grype_db_listing_without_a_checksum_is_rejected(self):
        self.assertEqual(combine(self.checks_for([b'{"status": "active"}'])), ("rejected", "NOT_IN_CATALOG"))

    def test_grype_db_without_listing_is_no_listing(self):
        cs = self.checks_for([])
        self.assertEqual((cs[-1].result, cs[-1].code), ("not-checkable", "NO_LISTING"))
        self.assertEqual(combine(cs), ("not-checkable", "NO_OFFLINE_CHECK"))

    def test_grype_db_two_listings_is_no_listing(self):
        cs = self.checks_for([listing_doc(), listing_doc()])
        self.assertEqual((cs[-1].result, cs[-1].code), ("not-checkable", "NO_LISTING"))

    def test_grype_db_without_a_drop_map_is_no_listing(self):
        self.data = {"db": DB}
        out = self.run_group([item("db", DB, "grype-db")])
        self.assertEqual((out["db"][-1].result, out["db"][-1].code), ("not-checkable", "NO_LISTING"))

    def test_a_listing_for_another_product_does_not_count(self):
        self.assertEqual(self.checks_for([listing_doc()], product="grype")[-1].code, "NO_LISTING")

    def test_listing_method_on_a_non_feed_entry_has_no_offline_check(self):
        entries = dict(ENTRIES)
        entries["odd-listing"] = {"id": "odd-listing", "ecosystem": "raw", "verification": {"method": "listing"}}
        i = item("a", b"x", "odd-listing")
        ctx = checks.Ctx(FakeNexus({i.qpath: b"x"}), FakeTools(), None, self.work, None)
        cs = checks.check_group("odd-listing", [i], entries, ctx)["a"]
        self.assertEqual((cs[-1].name, cs[-1].result, cs[-1].code),
                         ("catalog-match", "not-checkable", "NO_OFFLINE_CHECK"))
        self.assertEqual(combine(cs), ("not-checkable", "NO_OFFLINE_CHECK"))


class ScanDatabaseTest(Base):
    """S2 picks the ClamAV database only if every .cvd passed. S3's match must not break that."""

    def items(self, names):
        self.data = {"c/%s" % n: n.encode() for n in names}
        return [item("c/%s" % n, n.encode(), "clamav-db", tag=n) for n in names]

    def test_clamav_db_files_come_back_from_files_from_results(self):
        items = self.items(["main.cvd", "daily.cvd", "bytecode.cvd"])
        results = self.run_group(items)
        self.assertEqual([cs[-1].result for cs in results.values()], ["passed"] * 3)
        got = scan_db.files_from_results(items, results, ENTRIES["clamav-db"])
        self.assertEqual(got, {i.path.split("/")[-1]: i.sha256 for i in items})

    def test_a_cvd_not_in_the_entry_gives_none(self):
        items = self.items(["main.cvd", "daily.cvd", "evil.cvd"])
        results = self.run_group(items)
        self.assertIsNone(scan_db.files_from_results(items, results, ENTRIES["clamav-db"]))
        listed = dict(ENTRIES["clamav-db"], source={"feed": "clamav-cvd", "files": ["main.cvd", "evil.cvd"]})
        self.assertIsNone(scan_db.files_from_results(items, results, listed))


class MislabelTest(Base):
    """A DMZ label can't buy a weaker check (design, settled item 2)."""

    def test_raw_file_labelled_as_other_raw_entry_rejected(self):
        self.data = {"s": SYFT}
        v = self.verdict([item("s", SYFT, "grype")])
        self.assertEqual(v["s"], ("rejected", "HASH_MISMATCH"))

    def test_raw_file_labelled_as_oci_entry_not_passed(self):
        self.data = {"s": SYFT}
        v = self.verdict([item("s", SYFT, "gl-image")])
        self.assertNotEqual(v["s"][0], "passed")
        self.assertEqual(v["s"], ("rejected", "WRONG_ECOSYSTEM"))

    def test_raw_file_labelled_as_feed_entry_not_passed(self):
        self.data = {"s": SYFT, "g": SYFT}
        for product in ("clamav-db", "grype-db"):
            v = self.verdict([item("s", SYFT, product)])
            self.assertNotEqual(v["s"][0], "passed")


if __name__ == "__main__":
    unittest.main()
