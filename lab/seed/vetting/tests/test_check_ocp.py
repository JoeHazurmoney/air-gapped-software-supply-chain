"""Tests for bin/check_ocp.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

Small synthetic tars stand in for oc-mirror archives. A real drop is about 4.9 GiB and is not used here.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import check_ocp  # noqa: E402
import checks  # noqa: E402
from drop_map import Item  # noqa: E402
from verdict import combine  # noqa: E402

REPO = "ubi10/ubi-minimal"
BUNDLE_REPO = "openshift4/file-integrity-operator-bundle"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tar_bytes(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def blob(data, name=None):
    h = name or sha(data)
    return ("docker/registry/v2/blobs/sha256/%s/%s/data" % (h[:2], h), data)


def revision(repo, hexd):
    return ("docker/registry/v2/repositories/%s/_manifests/revisions/sha256/%s/link" % (repo, hexd),
            ("sha256:" + hexd).encode())


def catalog_member(pkg, image, version="1.5.0"):
    obj = {"schema": "olm.bundle", "name": pkg + ".v" + version, "image": image,
           "properties": [{"type": "olm.package", "value": {"packageName": pkg, "version": version}}]}
    path = ("working-dir/operator-catalogs/redhat-operator-index/%s/filtered-catalogs/x/catalog-config/%s/catalog.json"
            % ("a" * 64, pkg))
    head = json.dumps({"schema": "olm.package", "name": pkg}) + "\n"
    return path, (head + json.dumps(obj)).encode()


IMG = b"ubi image manifest"
BND = b"bundle image manifest"
EXTRA = b"extra layer"
IMG_HEX, BND_HEX = sha(IMG), sha(BND)


def good_members():
    image = "registry.redhat.io/%s@sha256:%s" % (BUNDLE_REPO, BND_HEX)
    return [blob(IMG), blob(BND), blob(EXTRA), revision(REPO, IMG_HEX), revision(BUNDLE_REPO, BND_HEX),
            catalog_member("file-integrity-operator", image)]


def entry(image_hex=IMG_HEX, version="1.5.0"):
    return {"id": "ocp-operators", "ecosystem": "ocp",
            "source": {"operators": {"catalog": "x",
                                     "packages": [{"name": "file-integrity-operator", "version": version}]},
                       "additional_images": ["registry.access.redhat.com/%s:10.3@sha256:%s" % (REPO, image_hex)]}}


class FakeNexus:
    def __init__(self, files):
        self.files = files  # qpath -> bytes
        self.downloads = []

    def size(self, repo, path):
        return len(self.files[path])

    def download(self, repo, path, dest):
        self.downloads.append(path)
        with open(dest, "wb") as f:
            f.write(self.files[path])


class Base(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)

    def make(self, *archives):
        """archives: each a list of members, or raw bytes. -> (item, ctx)."""
        files, members = {}, []
        for n, a in enumerate(archives):
            data = a if isinstance(a, bytes) else tar_bytes(a)
            q = "drop-1/content/ocp/ocp-operators/mirror_%02d.tar" % n
            files[q] = data
            members.append(("content/ocp/ocp-operators/mirror_%02d.tar" % n, sha(data), q))
        item = Item("content/ocp/ocp-operators", "ocp", files=members)
        return item, checks.Ctx(FakeNexus(files), None, None, self.work, None)

    def run_ocp(self, *archives, entry_=None):
        item, ctx = self.make(*archives)
        return {c.name: c for c in check_ocp.check_ocp(item, entry_ or entry(), ctx)}, ctx

class OcpTest(Base):
    def test_good_archive_passes(self):
        out, _ = self.run_ocp(good_members())
        self.assertEqual(list(out), ["blobs", "manifests", "additional_images", "packages", "catalog-match"])
        self.assertTrue(all(c.result == "passed" for c in out.values()), out)
        self.assertEqual(combine(list(out.values())), ("passed", None))

    def test_flipped_blob_rejected(self):
        m = good_members()
        m[2] = blob(b"tampered", name=sha(EXTRA))
        out, _ = self.run_ocp(m)
        self.assertEqual((out["blobs"].result, out["blobs"].code), ("failed", "BLOB_MISMATCH"))

    def test_revision_without_blob_rejected(self):
        m = [x for x in good_members() if "blobs/sha256" not in x[0] or IMG_HEX not in x[0]]
        out, _ = self.run_ocp(m)
        self.assertEqual((out["manifests"].result, out["manifests"].code), ("failed", "MANIFEST_MISSING"))

    def test_additional_image_missing_rejected(self):
        out, _ = self.run_ocp(good_members(), entry_=entry(image_hex="b" * 64))
        self.assertEqual((out["additional_images"].result, out["additional_images"].code),
                         ("failed", "IMAGE_MISSING"))

    def test_package_version_missing_rejected(self):
        out, _ = self.run_ocp(good_members(), entry_=entry(version="9.9.9"))
        self.assertEqual((out["packages"].result, out["packages"].code), ("failed", "PACKAGE_MISSING"))

    def test_package_with_no_catalog_rejected(self):
        m = [x for x in good_members() if "catalog.json" not in x[0]]
        out, _ = self.run_ocp(m)
        self.assertEqual(out["packages"].code, "PACKAGE_MISSING")

    def test_version_with_v_prefix_matches(self):
        out, _ = self.run_ocp(good_members(), entry_=entry(version="v1.5.0"))
        self.assertEqual(out["packages"].result, "passed")

    def test_bundle_image_not_in_archive_rejected(self):
        m = [x for x in good_members() if not ("revisions" in x[0] and BND_HEX in x[0])]
        out, _ = self.run_ocp(m)
        self.assertEqual((out["packages"].result, out["packages"].code), ("failed", "PACKAGE_MISSING"))

    def test_two_archives_scanned_together(self):
        m = good_members()
        first = [x for x in m if "catalog.json" not in x[0] and BND_HEX not in x[0]]
        second = [x for x in m if x not in first]
        out, ctx = self.run_ocp(first, second)
        self.assertTrue(all(c.result == "passed" for c in out.values()), out)
        self.assertEqual(len(ctx.nexus.downloads), 2)

    def test_unreferenced_revisions_are_counted_in_a_passing_check(self):
        out, _ = self.run_ocp(good_members())
        self.assertIn("0 of them not reached", out["manifests"].detail)
        extra = [revision("other/image", sha(EXTRA)), revision("other/two", sha(b"two")), blob(b"two")]
        out, _ = self.run_ocp(good_members() + extra)
        self.assertTrue(all(c.result == "passed" for c in out.values()), out)  # still passed, as ruled
        self.assertIn("4 image revision(s), each with its blob; 2 of them not reached", out["manifests"].detail)
        self.assertIn("not vetted", out["manifests"].detail)

    def test_entry_pinning_nothing_is_not_checkable_no_pin(self):
        for src in ({}, {"operators": {"catalog": "x", "packages": []}, "additional_images": []},
                    {"operators": None, "additional_images": None}, None):
            item, ctx = self.make(good_members())
            ent = {"id": "ocp-operators", "ecosystem": "ocp", "source": src}
            out = check_ocp.check_ocp(item, ent, ctx)
            self.assertEqual([(c.result, c.code) for c in out], [("not-checkable", "NO_PIN")], src)
            self.assertEqual(combine(out), ("not-checkable", "NO_PIN"))
            self.assertEqual(ctx.nexus.downloads, [], "no archive is fetched when nothing is pinned")
        # One pin of either kind is enough to compare. The archive holds no operator catalog, as the entry pins none.
        no_catalog = [x for x in good_members() if "catalog.json" not in x[0]]
        out, _ = self.run_ocp(no_catalog, entry_={"source": {"additional_images": [
            "registry.access.redhat.com/%s:10.3@sha256:%s" % (REPO, IMG_HEX)]}})
        self.assertEqual(combine(list(out.values())), ("passed", None))

    def test_malformed_entry_is_not_checkable_bad_entry(self):
        bad = ({"source": "nope"}, {"source": {"operators": {"packages": [{"version": "1"}]}}},
               {"source": {"operators": {"packages": ["not-a-dict"]}}}, {"source": {"additional_images": 5}})
        for ent in bad:
            item, ctx = self.make(good_members())
            out = check_ocp.check_ocp(item, ent, ctx)
            self.assertEqual([(c.result, c.code) for c in out], [("not-checkable", "BAD_ENTRY")], ent)
            self.assertEqual(os.listdir(self.work), [], "the archive is deleted")

    def test_not_a_tar_rejected(self):
        item, ctx = self.make(b"this is not a tar file" * 100)
        out = check_ocp.check_ocp(item, entry(), ctx)
        self.assertEqual([(c.name, c.result, c.code) for c in out], [("archive", "failed", "ARCHIVE_UNREADABLE")])
        self.assertEqual(os.listdir(self.work), [])

    def test_huge_catalog_rejected(self):
        item, ctx = self.make(good_members())
        with mock.patch.object(check_ocp, "MAX_CATALOG_BYTES", 10):
            out = check_ocp.check_ocp(item, entry(), ctx)
        self.assertEqual(out[0].code, "ARCHIVE_UNREADABLE")

    def test_no_space_is_fault(self):
        item, ctx = self.make(good_members())
        with mock.patch.object(check_ocp.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            with self.assertRaises(OSError) as cm:
                check_ocp.check_ocp(item, entry(), ctx)
        self.assertTrue(str(cm.exception).startswith("NO_SPACE need "))
        self.assertEqual(ctx.nexus.downloads, [])

    def test_notes_present(self):
        self.assertEqual(len(check_ocp.NOTES), 2)
        self.assertIn("index digest can't be compared", check_ocp.NOTES[0])
        self.assertIn("filtered catalog, made in the DMZ", check_ocp.NOTES[1])

    def test_archive_deleted_after_scan(self):
        self.run_ocp(good_members())
        self.assertEqual(os.listdir(self.work), [])

    def test_archive_deleted_when_scan_faults(self):
        item, ctx = self.make(good_members())
        with mock.patch.object(check_ocp, "scan", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                check_ocp.check_ocp(item, entry(), ctx)
        self.assertEqual(os.listdir(self.work), [])

    def test_scan_collects_everything(self):
        path = os.path.join(self.work, "a.tar")
        with open(path, "wb") as f:
            f.write(tar_bytes(good_members()))
        s = check_ocp.scan([path])
        self.assertEqual(s.bad_blobs, [])
        self.assertEqual(s.blobs, {IMG_HEX, BND_HEX, sha(EXTRA)})
        self.assertEqual(s.revisions, {(REPO, IMG_HEX), (BUNDLE_REPO, BND_HEX)})
        self.assertEqual(list(s.catalogs), ["file-integrity-operator"])

    def test_dispatch_from_checks(self):
        item, ctx = self.make(good_members())
        item.record, item.product_id = {"ecosystem": "ocp"}, "ocp-operators"
        ent = entry() | {"verification": {"method": "digest"}}
        out = checks.check_group("ocp-operators", [item], {"ocp-operators": ent}, ctx)
        self.assertEqual(combine(out[item.path]), ("passed", None))


class MatchTest(Base):
    """The `catalog-match` check (story P1-F4-S3): the archive may hold only the operators the entry pins."""

    def run_item(self, *archives, ent=None):
        item, ctx = self.make(*archives)
        item.record, item.product_id = {"ecosystem": "ocp"}, "ocp-operators"
        ent = (ent or entry()) | {"verification": {"method": "digest"}}
        out = checks.check_group("ocp-operators", [item], {"ocp-operators": ent}, ctx)[item.path]
        return out, combine(out)

    def extra_package_members(self):
        image = "registry.redhat.io/%s@sha256:%s" % (BUNDLE_REPO, BND_HEX)
        return good_members() + [catalog_member("compliance-operator", image)]

    def test_pinned_operator_only_matches(self):
        out, verdict = self.run_item(good_members())
        self.assertEqual(verdict, ("passed", None))
        self.assertEqual([c.name for c in out].count("catalog-match"), 1)
        m = out[-1]
        self.assertEqual(m.name, "catalog-match")
        self.assertEqual(m.match, {"entry": "ocp-operators", "by": "ocp", "value": "file-integrity-operator@1.5.0"})
        self.assertIn("0 image revisions not reached from a pin", m.detail)

    def test_match_counts_revisions_no_pin_reaches(self):
        extra = [revision("other/image", sha(EXTRA)), revision("other/two", sha(b"two")), blob(b"two")]
        out, verdict = self.run_item(good_members() + extra)
        self.assertEqual(verdict, ("passed", None))
        self.assertIn("2 image revisions not reached from a pin", out[-1].detail)

    def test_match_value_names_the_pinned_version_without_a_v(self):
        ent = entry(version="v1.5.0")
        out, _ = self.run_ocp(good_members(), entry_=ent | {"id": "ocp-operators"})
        self.assertEqual(out["catalog-match"].match["value"], "file-integrity-operator@1.5.0")

    def test_match_value_lists_every_pinned_package_sorted(self):
        pins = [{"name": "zeta", "version": "2"}, {"name": "alpha", "version": "1"}]
        ent = {"source": {"operators": {"packages": pins}}}
        s = check_ocp.Scan(catalogs={"zeta": [b""], "alpha": [b""]})
        self.assertEqual(check_ocp._operator_packages(ent, s, 0).match["value"], "alpha@1, zeta@2")

    def test_extra_operator_package_is_rejected(self):
        out, verdict = self.run_item(self.extra_package_members())
        self.assertEqual(verdict, ("rejected", "NOT_IN_CATALOG"))
        m = out[-1]
        self.assertEqual((m.name, m.result, m.code), ("catalog-match", "failed", "NOT_IN_CATALOG"))
        self.assertIn("compliance-operator", m.detail)
        self.assertNotIn("file-integrity-operator", m.detail)
        self.assertIsNone(m.match)

    def test_extra_package_allowed_when_switched_off(self):
        with mock.patch.object(check_ocp, "EXTRA_PACKAGES_REJECT", False):
            out, verdict = self.run_item(self.extra_package_members())
        self.assertEqual(verdict, ("passed", None))
        m = out[-1]
        self.assertEqual(m.match["value"], "file-integrity-operator@1.5.0")
        self.assertIn("compliance-operator", m.detail)

    def test_missing_package_keeps_package_missing(self):
        out, verdict = self.run_item(good_members(), ent=entry(version="9.9.9"))
        self.assertEqual(verdict, ("rejected", "PACKAGE_MISSING"))
        m = out[-1]
        self.assertEqual((m.name, m.result, m.code), ("catalog-match", "failed", "NOT_IN_CATALOG"))

    def test_missing_additional_image_keeps_image_missing(self):
        out, verdict = self.run_item(good_members(), ent=entry(image_hex="b" * 64))
        self.assertEqual(verdict, ("rejected", "IMAGE_MISSING"))
        self.assertEqual((out[-1].name, out[-1].result, out[-1].code), ("catalog-match", "failed", "NOT_IN_CATALOG"))

    def test_entry_with_only_an_additional_image_matches_by_digest(self):
        ent = {"id": "ocp-operators", "ecosystem": "ocp", "source": {"additional_images": [
            "registry.access.redhat.com/%s:10.3@sha256:%s" % (REPO, IMG_HEX)]}}
        out, verdict = self.run_item([x for x in good_members() if "catalog.json" not in x[0]], ent=ent)
        self.assertEqual(verdict, ("passed", None))
        self.assertEqual(out[-1].match["value"], "sha256:" + IMG_HEX)

    def test_catalog_nothing_pins_is_rejected_when_only_images_are_pinned(self):
        ent = {"id": "ocp-operators", "ecosystem": "ocp", "source": {"additional_images": [
            "registry.access.redhat.com/%s:10.3@sha256:%s" % (REPO, IMG_HEX)]}}
        out, verdict = self.run_item(good_members(), ent=ent)
        self.assertEqual(verdict, ("rejected", "NOT_IN_CATALOG"))

    def test_hostile_catalog_package_name_is_text_in_the_detail(self):
        path = ("working-dir/operator-catalogs/r/%s/filtered-catalogs/x/catalog-config/%s/catalog.json"
                % ("a" * 64, "evil‮-\x1b[31m"))
        out, verdict = self.run_item(good_members() + [(path, b"{ nope")])
        self.assertEqual(verdict, ("rejected", "NOT_IN_CATALOG"))

    def test_early_returns_get_no_match_from_check_ocp_and_one_from_ensure(self):
        """Finding 7: check_ocp adds no match on an early return; ensure copies the earlier check's code."""
        cases = {
            "ARCHIVE_UNREADABLE": ([b"this is not a tar file" * 100], entry()),
            "NO_PIN": ([good_members()], {"id": "ocp-operators", "ecosystem": "ocp", "source": {}}),
            "BAD_ENTRY": ([good_members()], {"id": "ocp-operators", "ecosystem": "ocp", "source": "nope"}),
        }
        for code, (archives, ent) in cases.items():
            item, ctx = self.make(*archives)
            raw = check_ocp.check_ocp(item, ent, ctx)
            self.assertEqual([c.name for c in raw if c.name == "catalog-match"], [], code)
            out, verdict = self.run_item(*archives, ent=ent)
            found = [c for c in out if c.name == "catalog-match"]
            self.assertEqual(len(found), 1, code)
            self.assertIs(out[-1], found[0])
            self.assertEqual((found[0].result, found[0].code), ("not-checkable", code), code)
            self.assertEqual(verdict[1], code)

    def test_unreadable_archive_gets_one_match_from_ensure(self):
        out, verdict = self.run_item(b"this is not a tar file" * 100)
        self.assertEqual(verdict, ("rejected", "ARCHIVE_UNREADABLE"))
        self.assertEqual([(c.name, c.result, c.code) for c in out],
                         [("archive", "failed", "ARCHIVE_UNREADABLE"),
                          ("catalog-match", "not-checkable", "ARCHIVE_UNREADABLE")])
        self.assertIsNone(out[-1].match)

    def test_hostile_mapping_never_raises(self):
        for src in ({"operators": {"packages": [{"name": None, "version": None}]}},
                    {"operators": {"packages": [{"name": ["x"], "version": {"a": 1}}]}},
                    {"operators": {"packages": [None]}}, {"additional_images": [None, 3, {}]}):
            ent = {"id": "ocp-operators", "ecosystem": "ocp", "source": src}
            out, verdict = self.run_item(good_members(), ent=ent)
            self.assertEqual(out[-1].name, "catalog-match", src)
            self.assertIn(verdict[0], ("rejected", "not-checkable", "passed"), src)


class HostileTest(Base):
    """Archives built to stall or exhaust the job are verdicts (ARCHIVE_UNREADABLE), never hangs or crashes."""

    def unreadable(self, *archives, patches=()):
        item, ctx = self.make(*archives)
        with contextlib.ExitStack() as st:
            for obj, attr, val in patches:
                st.enter_context(mock.patch.object(obj, attr, val))
            out = check_ocp.check_ocp(item, entry(), ctx)
        self.assertEqual([(c.name, c.result, c.code) for c in out], [("archive", "failed", "ARCHIVE_UNREADABLE")])
        self.assertEqual(os.listdir(self.work), [])
        return out

    def test_sparse_member_rejected(self):
        name = blob(b"x")[0]
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:", format=tarfile.PAX_FORMAT) as tf:
            ti = tarfile.TarInfo("sparse-placeholder")
            ti.size = 5
            ti.pax_headers = {"GNU.sparse.name": name, "GNU.sparse.map": "0,5", "GNU.sparse.size": str(10 ** 15),
                              "GNU.sparse.realsize": str(10 ** 15), "GNU.sparse.numblocks": "1",
                              "GNU.sparse.major": "0", "GNU.sparse.minor": "1"}
            tf.addfile(ti, io.BytesIO(b"x" * 5))
        self.unreadable(buf.getvalue())

    def test_member_larger_than_archive_rejected(self):
        # a header that claims more bytes than the file holds: cut a real tar short
        big = tar_bytes([blob(b"y" * 5000)])[:2000]
        self.unreadable(big)

    def test_tarfile_errors_that_are_not_tar_errors_are_unreadable(self):
        for exc in (ValueError, OverflowError, KeyError, TypeError, AttributeError, IndexError):
            self.unreadable(good_members(), patches=[(check_ocp.tarfile, "open", mock.Mock(side_effect=exc("x")))])

    def test_fuzzed_archives_never_escape_as_a_crash(self):
        import random
        rng = random.Random(55)
        base = tar_bytes(good_members())
        path = os.path.join(self.work, "fuzz.tar")
        for _ in range(400):
            data = bytearray(base)
            for _ in range(rng.randint(1, 12)):
                data[rng.randrange(len(data))] = rng.randrange(256)
            with open(path, "wb") as f:
                f.write(bytes(data) if rng.random() < 0.8 else bytes(data[:rng.randrange(len(data))]))
            try:
                check_ocp.scan([path])
            except check_ocp.ArchiveError:
                pass  # a verdict; any other exception fails the test

    def test_scan_time_limit(self):
        self.unreadable(good_members(), patches=[(check_ocp, "SCAN_SECONDS", -1)])

    def test_too_many_members(self):
        self.unreadable(good_members(), patches=[(check_ocp, "MAX_MEMBERS", 2)])

    def test_catalogs_total_cap(self):
        self.unreadable(good_members(), patches=[(check_ocp, "MAX_CATALOGS_TOTAL", 10)])

    def test_members_not_kept(self):
        path = os.path.join(self.work, "a.tar")
        with open(path, "wb") as f:
            f.write(tar_bytes(good_members()))
        seen = []
        real = tarfile.TarFile.next

        def spy(self_):
            m = real(self_)
            seen.append(len(self_.members))
            return m
        with mock.patch.object(tarfile.TarFile, "next", spy):
            check_ocp.scan([path])
        self.assertTrue(max(seen) <= 1, seen)

    def test_malformed_catalogs_fail_not_fault(self):
        pkg = "file-integrity-operator"
        path = ("working-dir/operator-catalogs/redhat-operator-index/%s/filtered-catalogs/x/catalog-config/%s/catalog.json"
                % ("a" * 64, pkg))
        bundle = lambda props: json.dumps({"schema": "olm.bundle", "image": "r/x@sha256:" + BND_HEX,
                                           "properties": props}).encode()
        cases = {
            "non-dict property": bundle([1, "x", None]),
            "int properties": bundle(5),
            "deep nesting": b"[" * 100000 + b"]" * 100000,
            "not json": b"{ nope",
            "string properties": bundle("abc"),
        }
        for label, data in cases.items():
            m = [x for x in good_members() if "catalog.json" not in x[0]] + [(path, data)]
            out, _ = self.run_ocp(m)
            self.assertEqual((out["packages"].result, out["packages"].code), ("failed", "PACKAGE_MISSING"), label)

    def test_revision_link_that_is_a_directory_not_counted(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:") as tf:
            for name, data in good_members():
                if "revisions" in name and BND_HEX in name:
                    ti = tarfile.TarInfo(name)
                    ti.type = tarfile.DIRTYPE
                    tf.addfile(ti)
                else:
                    ti = tarfile.TarInfo(name)
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))
        out, _ = self.run_ocp(buf.getvalue())
        self.assertEqual(out["packages"].code, "PACKAGE_MISSING")


if __name__ == "__main__":
    unittest.main()
