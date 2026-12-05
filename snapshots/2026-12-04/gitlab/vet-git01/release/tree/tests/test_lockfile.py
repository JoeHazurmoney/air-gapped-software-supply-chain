"""Tests for bin/lockfile.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Pure functions, so there is nothing to fake.
"""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import lockfile  # noqa: E402
from lockfile import LockError, changed_entries, dump, entries_equal, load, manifest_sha256  # noqa: E402

SHA_A = "5e" * 32
SHA_B = "7c" * 32


def example():
    """The spec's example lock, without index_digest. Lists are already in dump order."""
    return {
        "schema_version": 1,
        "system": "target-a",
        "manifest_sha256": "3f" * 32,
        "catalog_commit": "9a0b" * 10,
        "approved_index_commit": "77de" * 10,
        "entries": [
            {
                "catalog": "almalinux-10-appstream",
                "ecosystem": "rpm",
                "mode": "channel",
                "channel": {"arch": "x86_64", "errata": ["security", "bugfix"]},
                "state": "current",
                "gpg_key": {"sha256": SHA_B,
                            "store": {"repo": "approved-raw", "path": "sha256/%s/gpg-key.asc" % SHA_B}},
                "files": [
                    {"name": "nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm",
                     "version": "2:1.26.3-16.el10_3.3.alma.1", "sha256": SHA_A, "size": 41233,
                     "store": {"repo": "approved-raw", "path": "sha256/%s/nginx.rpm" % SHA_A},
                     "drop": "2026-12-03-vet-1", "record": "records/sha256/%s/r.json" % SHA_A},
                    {"name": "openssl-3.2.2-1.el10.x86_64.rpm", "version": "1:3.2.2-1.el10",
                     "sha256": "aa" * 32, "size": 9000,
                     "store": {"repo": "approved-raw", "path": "sha256/%s/openssl.rpm" % ("aa" * 32)},
                     "drop": "2026-12-03-vet-1", "record": "records/sha256/%s/r.json" % ("aa" * 32)},
                ],
                "metadata": [
                    {"type": "updateinfo", "name": "x-updateinfo.xml.gz", "sha256": "bb" * 32,
                     "size": 700, "store": {"repo": "approved-raw", "path": "sha256/bb/u.gz"},
                     "drop": "2026-12-03-vet-1", "record": "records/sha256/bb/r.json"},
                ],
            },
            {
                "catalog": "gitlab-runner-image",
                "ecosystem": "oci",
                "mode": "pinned",
                "pinned": "v19.6.1",
                "state": "current",
                "images": [
                    {"ref": "v19.6.1", "version": "v19.6.1", "platform": "linux/amd64",
                     "digest": "sha256:" + "cc" * 32, "size": 112233445,
                     "store": {"repo": "approved-docker", "name": "gitlab-runner-image",
                               "tag": "1a2b3c4d5e6f7a8b"},
                     "drop": "2026-12-03-vet-2", "record": "records/sha256/cc/r.json"},
                    {"ref": "v19.6.1", "version": "v19.6.1", "platform": "linux/arm64",
                     "digest": "sha256:" + "dd" * 32, "size": 111000000,
                     "store": {"repo": "approved-docker", "name": "gitlab-runner-image",
                               "tag": "2b3c4d5e6f7a8b9c"},
                     "drop": "2026-12-03-vet-2", "record": "records/sha256/dd/r.json"},
                ],
            },
        ],
    }


def reverse_keys(value):
    """The same content with every dict's keys in the opposite order."""
    if isinstance(value, dict):
        return {k: reverse_keys(value[k]) for k in reversed(list(value))}
    if isinstance(value, list):
        return [reverse_keys(v) for v in value]
    return value


class DumpTests(unittest.TestCase):
    def test_dump_is_stable(self):
        a = example()
        b = reverse_keys(example())
        self.assertNotEqual(list(a), list(b))
        self.assertEqual(dump(a), dump(b))

    def test_dump_does_not_depend_on_list_order(self):
        a = example()
        b = example()
        b["entries"][0]["files"].reverse()
        b["entries"][1]["images"].reverse()
        self.assertEqual(dump(a), dump(b))

    def test_same_name_different_sha256_dumps_the_same_bytes(self):
        a = example()
        f1 = copy.deepcopy(a["entries"][0]["files"][0])
        f2 = copy.deepcopy(f1)
        f2["sha256"] = "00" * 32
        m1 = copy.deepcopy(a["entries"][0]["metadata"][0])
        m2 = copy.deepcopy(m1)
        m2["sha256"] = "ff" * 32
        a["entries"][0]["files"] = [f1, f2]
        a["entries"][0]["metadata"] = [m1, m2]
        b = copy.deepcopy(a)
        b["entries"][0]["files"].reverse()
        b["entries"][0]["metadata"].reverse()
        self.assertEqual(dump(a), dump(b))

    def test_dump_sorts_lists(self):
        lock = example()
        lock["entries"][0]["files"].reverse()
        lock["entries"][1]["images"].reverse()
        out = load(dump(lock))
        names = [f["name"] for f in out["entries"][0]["files"]]
        self.assertEqual(names, sorted(names))
        plats = [(i["ref"], i["platform"]) for i in out["entries"][1]["images"]]
        self.assertEqual(plats, sorted(plats))

    def test_dump_key_order_and_form(self):
        text = dump(example())
        self.assertTrue(text.startswith("schema_version: 1\nsystem: target-a\nmanifest_sha256:"))
        self.assertTrue(text.endswith("\n"))
        self.assertFalse(text.endswith("\n\n"))
        self.assertNotIn("\r", text)
        self.assertNotIn("index_digest", text)
        keys = [line.split(":")[0] for line in text.splitlines() if not line.startswith(" ")]
        self.assertEqual(keys, list(lockfile.KEY_ORDER["header"]))

    def test_dump_does_not_change_its_input(self):
        lock = example()
        lock["entries"][0]["files"].reverse()
        before = copy.deepcopy(lock)
        dump(lock)
        self.assertEqual(lock, before)

    def test_dump_keeps_unknown_keys_in_sorted_order(self):
        lock = example()
        lock["entries"][1]["ocp"] = {"packages": ["b", "a"], "index_digest": "sha256:x"}
        text = dump(lock)
        self.assertLess(text.index("index_digest"), text.index("packages"))
        self.assertEqual(load(text)["entries"][1]["ocp"]["packages"], ["b", "a"])

    def test_versions_that_look_like_numbers_stay_text(self):
        lock = example()
        lock["entries"][0]["files"][0]["version"] = "1.10"
        lock["entries"][1]["pinned"] = "2"
        out = load(dump(lock))
        self.assertEqual(out["entries"][0]["files"][0]["version"], "1.10")
        self.assertEqual(out["entries"][1]["pinned"], "2")


class LoadTests(unittest.TestCase):
    def test_round_trip(self):
        lock = example()
        self.assertEqual(load(dump(lock)), lock)

    def test_dump_of_a_loaded_lock_is_the_same_bytes(self):
        text = dump(example())
        self.assertEqual(dump(load(text)), text)

    def test_bad_schema_version_fails(self):
        lock = example()
        lock["schema_version"] = 2
        with self.assertRaises(LockError) as cm:
            load(dump(lock))
        self.assertEqual(cm.exception.code, "LOCK_STALE")

    def test_missing_schema_version_is_stale(self):
        lock = example()
        del lock["schema_version"]
        with self.assertRaises(LockError) as cm:
            load(dump(lock))
        self.assertEqual(cm.exception.code, "LOCK_STALE")

    def test_empty_is_no_lock(self):
        for text in ("", "   \n", "# only a comment\n"):
            with self.assertRaises(LockError) as cm:
                load(text)
            self.assertEqual(cm.exception.code, "NO_LOCK")

    def test_malformed_lock_fails(self):
        lock = example()
        del lock["entries"]
        for text in ("- a\n- b\n", "key: [unclosed\n", dump(lock)):
            with self.assertRaises(LockError) as cm:
                load(text)
            self.assertEqual(cm.exception.code, "LOCK_STALE")

    def test_malformed_lock_says_what_is_wrong(self):
        with self.assertRaises(LockError) as cm:
            load("- a\n- b\n")
        self.assertIn("mapping", cm.exception.message)

    def test_duplicate_catalog_ids_fail(self):
        lock = example()
        lock["entries"].append(copy.deepcopy(lock["entries"][0]))
        with self.assertRaises(LockError) as cm:
            load(dump(lock))
        self.assertEqual(cm.exception.code, "LOCK_STALE")
        self.assertIn("almalinux-10-appstream", cm.exception.message)

    def test_missing_or_non_string_catalog_id_fails(self):
        for bad in (["a"], 5, "", None, {"a": 1}):
            lock = example()
            lock["entries"][0]["catalog"] = bad
            with self.assertRaises(LockError) as cm:
                load(dump(lock))
            self.assertEqual(cm.exception.code, "LOCK_STALE")
        lock = example()
        del lock["entries"][0]["catalog"]
        with self.assertRaises(LockError) as cm:
            load(dump(lock))
        self.assertEqual(cm.exception.code, "LOCK_STALE")

    def test_float_and_bool_schema_versions_fail(self):
        for value in ("1.0", "true"):
            text = dump(example()).replace("schema_version: 1\n", "schema_version: %s\n" % value, 1)
            with self.assertRaises(LockError) as cm:
                load(text)
            self.assertEqual(cm.exception.code, "LOCK_STALE")

    def test_load_does_not_run_yaml_tags(self):
        with self.assertRaises(LockError):
            load("schema_version: !!python/object/apply:os.getcwd []\n")


class CompareTests(unittest.TestCase):
    def test_header_only_change_is_not_a_change(self):
        old = example()
        new = example()
        new["catalog_commit"] = "ffff" * 10
        new["approved_index_commit"] = "eeee" * 10
        new["manifest_sha256"] = "00" * 32
        self.assertEqual(changed_entries(old, new), [])

    def test_changed_entry_is_named(self):
        old = example()
        new = example()
        new["entries"][1]["pinned"] = "v19.7.0"
        self.assertEqual(changed_entries(old, new), ["gitlab-runner-image"])

    def test_new_and_removed_entries_are_changes(self):
        old = example()
        new = example()
        gone = new["entries"].pop(0)
        extra = copy.deepcopy(gone)
        extra["catalog"] = "another"
        new["entries"].append(extra)
        self.assertEqual(changed_entries(old, new), ["another", "almalinux-10-appstream"])

    def test_no_old_lock_means_all_changed(self):
        self.assertEqual(changed_entries(None, example()),
                         ["almalinux-10-appstream", "gitlab-runner-image"])

    def test_list_order_is_not_a_change(self):
        old = example()
        new = example()
        new["entries"][0]["files"].reverse()
        self.assertEqual(changed_entries(old, new), [])

    def test_waiting_is_ignored_in_equal(self):
        a = example()["entries"][0]
        b = copy.deepcopy(a)
        b["waiting"] = ["nginx-1.26.4-1.el10.x86_64.rpm"]
        self.assertTrue(entries_equal(a, b))
        self.assertFalse(entries_equal(a, b, ignore=()))

    def test_other_fields_are_not_ignored(self):
        a = example()["entries"][0]
        b = copy.deepcopy(a)
        b["files"][0]["sha256"] = "00" * 32
        self.assertFalse(entries_equal(a, b))

    def test_waiting_only_change_is_not_a_change(self):
        old = example()
        new = example()
        new["entries"][0]["waiting"] = ["x.rpm"]
        self.assertEqual(changed_entries(old, new), [])


class ManifestHashTests(unittest.TestCase):
    def test_manifest_sha256(self):
        self.assertEqual(manifest_sha256(b"abc"),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


if __name__ == "__main__":
    unittest.main()
