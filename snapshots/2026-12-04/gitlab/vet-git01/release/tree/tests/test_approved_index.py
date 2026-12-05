"""Tests for bin/approved_index.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The fixtures follow what S1 writes (promotion-entry.schema.json) and the ocp set form that
P1-F5-S2 adds. Each test builds a small git repo from fixtures/records, because Records reads
the vetting records with git. The entries name a placeholder commit. The test swaps in the real
one when it copies the index.
"""
import copy
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
from approved_index import IndexProblem, Records, load, pick  # noqa: E402
from vercmp import rpmvercmp  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
PLACEHOLDER = "0" * 40
RPM, RAW, IMG, OCP1, OCP2 = "a1" * 32, "b2" * 32, "c3" * 32, "d4" * 32, "e5" * 32
KEY = "9f" * 32
REFUSED = "ff" * 32


def git(repo, *args):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


class IndexCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="approved-index-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bundles = os.path.join(self.tmp, "bundles")
        shutil.copytree(os.path.join(FIXTURES, "records"), self.bundles)
        git(self.bundles, "init", "-q")
        git(self.bundles, "add", "-A")
        git(self.bundles, "commit", "-q", "-m", "vetting records")
        self.commit = git(self.bundles, "rev-parse", "HEAD")
        self.promo = os.path.join(self.tmp, "promotions")
        shutil.copytree(os.path.join(FIXTURES, "index"), self.promo)
        for sha in (RPM, RAW, IMG, OCP1, OCP2):
            self.edit(sha, lambda e: e["vetting"].update(commit=self.commit))
        self.records = Records(self.bundles)
        self.addCleanup(self.records.close)

    def entry_file(self, sha):
        return os.path.join(self.promo, "approved", "sha256", sha[:2], sha + ".json")

    def read(self, sha):
        with open(self.entry_file(sha)) as fh:
            return json.load(fh)

    def write(self, path, doc):
        with open(path, "w", newline="\n") as fh:
            json.dump(doc, fh)

    def edit(self, sha, fn):
        doc = self.read(sha)
        fn(doc)
        self.write(self.entry_file(sha), doc)

    def load(self):
        return load(self.promo, "7" * 40, self.records)


class LoadTests(IndexCase):
    def test_loads_file_image_and_ocp_archive_items(self):
        index = self.load()
        self.assertEqual(index.commit, "7" * 40)
        self.assertEqual(len(index), 5)
        rpm, img, ocp = index.by_sha256(RPM), index.by_sha256(IMG), index.by_sha256(OCP1)
        self.assertEqual((rpm.kind, rpm.size, rpm.product_id), ("file", 1802240, "rhel9-bash"))
        self.assertEqual(rpm.approved["repository"], "approved-raw")
        self.assertEqual((img.kind, img.platform, img.size), ("image", "linux/amd64", 90112345))
        # The set form of P1-F5-S2 is kept as it is.
        self.assertEqual(ocp.kind, "ocp-archive")
        self.assertEqual(ocp.approved, {"repository": "approved-docker", "namespace": "ocp/0123456789ab",
                                        "set_json": "ocp/0123456789ab/set.json"})
        self.assertEqual(ocp.promoted_at, "2026-11-20T10:05:00Z")
        self.assertEqual(ocp.pipeline["job_id"], 77)
        self.assertEqual(ocp.seen, [])
        self.assertIsNone(index.by_sha256("12" * 32))

    def test_image_without_platform_is_bad_index(self):
        self.edit(IMG, lambda e: e.pop("platform"))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_image_has_no_index_digest(self):
        img = self.load().by_sha256(IMG)
        self.assertEqual(img.platform, "linux/amd64")
        self.assertEqual(img.sha256, IMG)
        self.assertFalse(hasattr(img, "index_digest"))

    def test_image_joins_catalog_through_record(self):
        img = self.load().by_sha256(IMG)
        self.assertEqual(img.catalog_entry, "mirror-registry")
        self.assertEqual(img.catalog_value, "sha256:" + "7" * 64)

    def test_join_reads_the_record_at_the_commit_the_entry_names(self):
        # A later commit changes the match. The entry still names the first commit.
        path = os.path.join(self.bundles, "records", "sha256", IMG[:2], IMG, "drop-20261120-3-oci",
                            "22cc22cc22cc22cc.json")
        with open(path) as fh:
            doc = json.load(fh)
        doc["catalog_match"]["entry"] = "other-entry"
        self.write(path, doc)
        git(self.bundles, "commit", "-q", "-a", "-m", "later")
        self.assertEqual(self.load().by_sha256(IMG).catalog_entry, "mirror-registry")

    def test_a_git_variable_from_the_job_cannot_steer_the_records_read(self):
        # Ruling AK: a pipeline variable such as GIT_DIR must not point git at another repo.
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(self.tmp, "nowhere")}):
            self.assertEqual(self.load().by_sha256(IMG).catalog_entry, "mirror-registry")

    def test_record_method_returns_the_full_record(self):
        index = self.load()
        doc = index.record(index.by_sha256(RPM))
        self.assertEqual(doc["subject"]["sha256"], RPM)
        self.assertEqual(doc["catalog_match"]["by"], "nevra")
        self.assertEqual(doc["catalog_match"]["value"], "bash-5.1.8-6.el9.x86_64")
        doc["product_id"] = "changed"  # a copy: the next read is not affected
        self.assertEqual(index.record(index.by_sha256(RPM))["product_id"], "rhel9-bash")

    def test_null_catalog_match_gives_none(self):
        raw = self.load().by_sha256(RAW)
        self.assertIsNone(raw.catalog_entry)
        self.assertIsNone(raw.catalog_value)

    def test_item_with_no_catalog_entry_is_never_for_a_catalog_entry(self):
        index = self.load()
        self.assertNotIn(RAW, [i.sha256 for i in index.for_catalog("rhel9-baseos")])
        self.assertEqual(index.for_catalog(None), [])
        self.assertEqual(index.by_name("rhel9-baseos", "notes.txt"), [])

    def test_missing_record_is_bad_index(self):
        self.edit(RPM, lambda e: e["vetting"].update(record_path="records/sha256/no/such.json"))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_missing_commit_is_bad_index(self):
        self.edit(RPM, lambda e: e["vetting"].update(commit="1" * 40))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_rpm_gpg_key_is_read(self):
        index = self.load()
        self.assertEqual(index.by_sha256(RPM).gpg_key, {"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY})
        self.assertIsNone(index.by_sha256(RAW).gpg_key)

    def test_rpm_without_gpg_key_is_bad_index(self):
        self.edit(RPM, lambda e: e.pop("gpg_key"))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_refused_entries_are_ignored(self):
        # The fixture's refusal is not JSON, so reading it would fail the load.
        refused = os.path.join(self.promo, "refused", "sha256", REFUSED[:2], REFUSED)
        self.assertTrue(os.path.isdir(refused))
        index = self.load()
        self.assertIsNone(index.by_sha256(REFUSED))
        self.assertEqual(len(index), 5)

    def test_name_rules(self):
        index = self.load()
        self.assertEqual(index.by_sha256(RPM).name, "bash-5.1.8-6.el9.x86_64.rpm")
        self.assertEqual(index.by_sha256(RAW).name, "notes.txt")
        self.assertEqual(index.by_sha256(IMG).name, "mirror-registry:" + IMG[:16])
        # An ocp item is named by its set's namespace. set.json is the same for every set.
        self.assertEqual(index.by_sha256(OCP1).name, "ocp/0123456789ab")
        self.assertEqual(index.by_sha256(OCP2).name, "ocp/0123456789ab")

    def test_product_id_none_file_is_loaded(self):
        index = self.load()
        raw = index.by_sha256(RAW)
        self.assertIsNone(raw.product_id)
        self.assertNotIn(RAW, [i.sha256 for i in index.for_product(None)])
        self.assertEqual(index.for_product(None), [])
        self.assertEqual([i.sha256 for i in index.for_product("rhel9-bash")], [RPM])

    def test_for_catalog_and_by_name(self):
        index = self.load()
        self.assertEqual([i.sha256 for i in index.for_catalog("openshift-mirror")], [OCP1, OCP2])
        self.assertEqual([i.sha256 for i in index.by_name("rhel9-baseos", "bash-5.1.8-6.el9.x86_64.rpm")], [RPM])
        self.assertEqual(index.by_name("rhel9-baseos", "other.rpm"), [])
        self.assertEqual(index.by_name("no-such-entry", "bash-5.1.8-6.el9.x86_64.rpm"), [])

    def test_unknown_field_is_ignored_missing_field_fails(self):
        good = self.read(RAW)
        self.edit(RAW, lambda e: e.update(future_field={"a": 1}))
        self.assertEqual(self.load().by_sha256(RAW).sha256, RAW)
        for field in ("size_bytes", "decision", "vetting", "seen", "approved"):
            with self.subTest(field=field):
                broken = copy.deepcopy(good)
                del broken[field]
                self.write(self.entry_file(RAW), broken)
                with self.assertRaises(IndexProblem) as cm:
                    self.load()
                self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_entry_that_is_not_json_is_bad_index(self):
        with open(self.entry_file(RAW), "w") as fh:
            fh.write("{")
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_same_hash_two_products_is_ambiguous(self):
        # The same file name in the wrong shard folder: the name still matches its hash.
        other = self.read(RPM)
        other["product_id"] = "another-product"
        folder = os.path.join(self.promo, "approved", "sha256", "b2")
        self.write(os.path.join(folder, RPM + ".json"), other)
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "AMBIGUOUS")

    def test_same_hash_twice_for_one_product_is_bad_index(self):
        folder = os.path.join(self.promo, "approved", "sha256", "b2")
        self.write(os.path.join(folder, RPM + ".json"), self.read(RPM))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_file_name_that_is_not_the_entry_hash_is_bad_index(self):
        entry = self.read(RPM)
        self.write(os.path.join(self.promo, "approved", "sha256", "a1", "a1" + "00" * 31 + ".json"), entry)
        os.remove(self.entry_file(RPM))
        with self.assertRaises(IndexProblem) as cm:
            self.load()
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_missing_clone_folder_is_bad_index(self):
        with self.assertRaises(IndexProblem) as cm:
            load(os.path.join(self.tmp, "nowhere"), "7" * 40, self.records)
        self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_empty_index_is_fine(self):
        shutil.rmtree(os.path.join(self.promo, "approved"))
        self.assertEqual(len(self.load()), 0)


class PickTests(IndexCase):
    def items(self, *versions):
        """Copies of the RPM item, one per version, each with its own hash and approved block."""
        base = self.load().by_sha256(RPM)
        out, by_sha = [], {}
        for n, version in enumerate(versions):
            sha = ("%02x" % (n + 16)) * 32
            approved = {"repository": "approved-raw", "path": "sha256/%s/bash.rpm" % sha}
            out.append(dataclasses.replace(base, sha256=sha, approved=approved))
            by_sha[sha] = version
        return out, lambda item: by_sha[item.sha256]

    def test_pick_newest_by_version(self):
        items, version_of = self.items("1.2", "1.10", "1.9")
        self.assertEqual(pick(items, version_of, rpmvercmp), items[1])

    def test_pick_one_item_wins_by_default(self):
        items, version_of = self.items("1.2")
        self.assertEqual(pick(items, version_of, rpmvercmp), items[0])

    def test_pick_same_version_is_ambiguous(self):
        items, version_of = self.items("1.2", "1.2")
        with self.assertRaises(IndexProblem) as cm:
            pick(items, version_of, rpmvercmp)
        self.assertEqual(cm.exception.code, "AMBIGUOUS")

    def test_pick_same_version_below_the_newest_is_fine(self):
        items, version_of = self.items("1.2", "1.2", "1.3")
        self.assertEqual(pick(items, version_of, rpmvercmp), items[2])

    def test_pick_one_set_many_archives_is_one_candidate(self):
        index = self.load()
        archives = [index.by_sha256(OCP1), index.by_sha256(OCP2)]
        self.assertEqual(archives[0].approved, archives[1].approved)
        got = pick(archives, lambda item: "4.17.9", rpmvercmp)
        self.assertEqual(got.approved["namespace"], "ocp/0123456789ab")

    def test_pick_two_different_sets_with_one_version_is_ambiguous(self):
        index = self.load()
        first = index.by_sha256(OCP1)
        second = dataclasses.replace(index.by_sha256(OCP2), approved={
            "repository": "approved-docker", "namespace": "ocp/aaaaaaaaaaaa",
            "set_json": "ocp/aaaaaaaaaaaa/set.json"})
        with self.assertRaises(IndexProblem) as cm:
            pick([first, second], lambda item: "4.17.9", rpmvercmp)
        self.assertEqual(cm.exception.code, "AMBIGUOUS")

    def test_pick_nothing_is_an_error(self):
        with self.assertRaises(ValueError):
            pick([], lambda item: "1", rpmvercmp)


class RecordsTests(IndexCase):
    def test_reads_are_cached(self):
        path = "records/sha256/%s/%s/drop-20261120-2-raw/11bb11bb11bb11bb.json" % (RAW[:2], RAW)
        first = self.records.read(path, self.commit)
        self.assertEqual(first["subject"]["sha256"], RAW)
        self.assertEqual(len(self.records._cache), 1)
        self.records.read(path, self.commit)
        self.assertEqual(len(self.records._cache), 1)

    def test_bad_arguments_are_bad_index(self):
        for path, commit in (("a\nb", self.commit), ("", self.commit), ("x.json", "HEAD"), (None, self.commit)):
            with self.subTest(path=path, commit=commit):
                with self.assertRaises(IndexProblem) as cm:
                    self.records.read(path, commit)
                self.assertEqual(cm.exception.code, "BAD_INDEX")

    def test_read_after_a_miss_still_works(self):
        with self.assertRaises(IndexProblem):
            self.records.read("records/nope.json", self.commit)
        path = "records/sha256/%s/%s/drop-20261120-2-raw/11bb11bb11bb11bb.json" % (RAW[:2], RAW)
        self.assertEqual(self.records.read(path, self.commit)["subject"]["sha256"], RAW)


if __name__ == "__main__":
    unittest.main()
