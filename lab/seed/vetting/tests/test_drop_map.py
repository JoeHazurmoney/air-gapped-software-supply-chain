"""Tests for bin/drop_map.py, which reads a drop's map from quarantine-raw (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import drop_map as dmap  # noqa: E402
import nexus as nx  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeNexus:
    """A quarantine-raw holding a dict of path to bytes. `fault` makes every call fail."""

    def __init__(self, files=None):
        self.files = dict(files or {})
        self.fault = False
        self.too_large = set()  # paths that `get` refuses as over the size cap

    def get(self, repo, path):
        assert repo == "quarantine-raw"
        if path in self.too_large:
            raise nx.TooLarge("GET %s: the file is over the cap" % path)
        if self.fault or path not in self.files:
            raise nx.NexusError("GET %s: Nexus answered 500" % path)
        return self.files[path]

    def head(self, repo, path):
        if self.fault:
            raise nx.NexusError("HEAD %s: Nexus answered 500" % path)
        return path in self.files


def build_drop(drop, content, records, images=None, evidence=None):
    """Make a drop in a FakeNexus the way the intake lays it out.

    `content`: {path: bytes} (also files such as ocp archives). `records`: {name: dict}, put
    at records/<name>.json. `images`: {folder: [platform dicts]}. `evidence`: {path: bytes}.
    Returns (nexus, sums_sha256).
    """
    base = "drops/%s/" % drop
    nexus = FakeNexus()
    listed = {}
    index = {"drop": drop, "files": {}, "images": images or {}}
    if evidence:
        index["evidence"] = {}
    for path, data in content.items():
        listed[path] = sha(data)
        q = "sha256/%s/%s" % (sha(data), path.rsplit("/", 1)[-1])
        nexus.files[q] = data
        index["files"][path] = q
    for path, data in (evidence or {}).items():
        listed[path] = sha(data)
        q = base + path  # #57's layout: beside the records, not under a hash
        nexus.files[q] = data
        index["evidence"][path] = q
    for name, rec in records.items():
        data = json.dumps(rec).encode()
        listed["records/%s.json" % name] = sha(data)
        nexus.files[base + "records/%s.json" % name] = data
    sums = "".join("%s  %s\n" % (h, p) for p, h in sorted(listed.items())).encode()
    nexus.files[base + "SHA256SUMS"] = sums
    nexus.files[base + "index.json"] = json.dumps(index).encode()
    return nexus, sha(sums)


def unindex(nexus, drop, *paths):
    """Take paths out of index.json's files, as when the intake never indexed them. SHA256SUMS keeps them."""
    key = "drops/%s/index.json" % drop
    index = json.loads(nexus.files[key])
    for path in paths:
        del index["files"][path]
    nexus.files[key] = json.dumps(index).encode()


RAW = "drop-20261125-91-raw"


def raw_drop():
    content = {"content/raw/tool/tool-1.0.tar.gz": b"tarball", "content/raw/tool/checksums": b"sums"}
    records = {
        "raw/tool": {"ecosystem": "raw", "product_id": "tool", "drop_path": "content/raw/tool"},
    }
    return build_drop(RAW, content, records)


class ReadDropTests(unittest.TestCase):
    def test_raw_drop_gives_one_file_item_per_content_file(self):
        nexus, ssha = raw_drop()
        dm = dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual([i.path for i in dm.items],
                         ["content/raw/tool/checksums", "content/raw/tool/tool-1.0.tar.gz"])
        for item in dm.items:
            self.assertEqual(item.kind, "file")
            self.assertEqual(item.product_id, "tool")
            self.assertEqual(item.record["ecosystem"], "raw")
            self.assertEqual(item.record_path, "records/raw/tool.json")
            self.assertEqual(item.sha256, dm.listed[item.path])
            self.assertEqual(item.qpath, dm.index["files"][item.path])
        self.assertEqual(dm.drop, RAW)
        self.assertIn("records/raw/tool.json", dm.records)

    def test_image_drop_gives_one_image_item_per_folder(self):
        drop = "drop-20261125-92-oci"
        folder = "content/oci/almalinux-bootc-10.3--c9cf2e865a24db32"
        platforms = [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64, "tag": "t1"}]
        nexus, ssha = build_drop(
            drop, {}, {"oci/almalinux-bootc-10.3--c9cf2e865a24db32":
                       {"ecosystem": "oci", "product_id": "almalinux-bootc-10.3", "drop_path": folder}},
            images={folder: platforms})
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(len(dm.items), 1)
        item = dm.items[0]
        self.assertEqual((item.path, item.kind, item.images, item.product_id),
                         (folder, "image", platforms, "almalinux-bootc-10.3"))

    def test_ocp_record_groups_its_archives(self):
        drop = "drop-20261125-93-ocp"
        content = {"content/ocp/mirror/mirror_000001.tar": b"a", "content/ocp/mirror/mirror_000002.tar": b"b"}
        records = {"ocp/mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror", "drop_path": "content/ocp/mirror"}}
        nexus, ssha = build_drop(drop, content, records)
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(len(dm.items), 1)
        item = dm.items[0]
        self.assertEqual((item.kind, item.path, item.product_id), ("ocp", "content/ocp/mirror", "ocp-mirror"))
        self.assertEqual([f[0] for f in item.files], sorted(content))
        for path, h, q in item.files:
            self.assertEqual(h, sha(content[path]))
            self.assertEqual(q, dm.index["files"][path])

    def test_evidence_records_are_not_items(self):
        drop = "drop-20261125-94-rpm"
        content = {"content/rpm/jq/jq-1.7.rpm": b"rpm"}
        ev = {"evidence/rpm/jq/gpg-key.asc": b"key"}
        records = {
            "rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq"},
            "rpm/jq--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                "product_id": "jq", "drop_path": "evidence/rpm/jq/gpg-key.asc"},
        }
        nexus, ssha = build_drop(drop, content, records, evidence=ev)
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual([i.path for i in dm.items], ["content/rpm/jq/jq-1.7.rpm"])
        self.assertEqual(dm.items[0].record["ecosystem"], "rpm")

    def test_item_gets_the_digests_of_its_own_record(self):
        sha384 = "ab" * 48
        content = {"content/rpm/jq/jq-1.7.rpm": b"rpm"}
        records = {"rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq/jq-1.7.rpm",
                              "digests": {"sha384": sha384}}}
        nexus, ssha = build_drop("drop-20261125-96-rpm", content, records)
        item = dmap.read_drop(nexus, "drop-20261125-96-rpm", ssha).items[0]
        self.assertEqual(item.digests, {"sha384": sha384})

    def test_item_under_a_folder_record_gets_no_digests(self):
        records = {"raw/tool": {"ecosystem": "raw", "product_id": "tool", "drop_path": "content/raw/tool",
                                "digests": {"sha384": "ab" * 48}}}
        nexus, ssha = build_drop("drop-20261125-97-raw", {"content/raw/tool/a.bin": b"a"}, records)
        item = dmap.read_drop(nexus, "drop-20261125-97-raw", ssha).items[0]
        self.assertIsNone(item.digests)

    def test_a_malformed_digests_value_is_kept_so_fetch_can_refuse_it(self):
        for bad in (["x"], {}, "abc"):
            records = {"rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq/jq-1.7.rpm",
                                  "digests": bad}}
            nexus, ssha = build_drop("drop-20261125-98-rpm", {"content/rpm/jq/jq-1.7.rpm": b"rpm"}, records)
            item = dmap.read_drop(nexus, "drop-20261125-98-rpm", ssha).items[0]
            self.assertEqual(item.digests, bad)

    def test_record_with_no_digests_gives_none(self):
        nexus, ssha = raw_drop()
        self.assertEqual({i.digests for i in dmap.read_drop(nexus, RAW, ssha).items}, {None})

    def test_file_with_no_record_has_none(self):
        nexus, ssha = build_drop("drop-20261125-95-raw", {"content/raw/x/x.bin": b"x"}, {})
        item = dmap.read_drop(nexus, "drop-20261125-95-raw", ssha).items[0]
        self.assertEqual((item.record, item.record_path, item.product_id), (None, None, None))

    def test_sums_changed_is_map_changed(self):
        nexus, ssha = raw_drop()
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, "0" * 64)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")

    def test_record_changed_is_map_changed(self):
        nexus, ssha = raw_drop()
        nexus.files["drops/%s/records/raw/tool.json" % RAW] = b'{"ecosystem": "raw", "product_id": "other"}'
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        self.assertEqual(cm.exception.paths, ["records/raw/tool.json"])

    def test_index_path_hash_differs_is_map_changed(self):
        nexus, ssha = raw_drop()
        key = "drops/%s/index.json" % RAW
        index = json.loads(nexus.files[key])
        index["files"]["content/raw/tool/checksums"] = "sha256/%s/checksums" % ("f" * 64)
        nexus.files[key] = json.dumps(index).encode()
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        self.assertEqual(cm.exception.paths, ["content/raw/tool/checksums"])

    def test_no_index_is_bad_map(self):
        nexus, ssha = raw_drop()
        del nexus.files["drops/%s/index.json" % RAW]
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_unreadable_index_is_bad_map(self):
        nexus, ssha = raw_drop()
        nexus.files["drops/%s/index.json" % RAW] = b"{not json"
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def _bad_index(self, mutate):
        nexus, ssha = raw_drop()
        key = "drops/%s/index.json" % RAW
        index = json.loads(nexus.files[key])
        mutate(index)
        nexus.files[key] = json.dumps(index).encode()
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, RAW, ssha)
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_wrong_typed_index_sections_are_bad_map(self):
        for section in ("files", "evidence", "images"):
            for bad in ([], "text", 5):
                self._bad_index(lambda i, s=section, b=bad: i.__setitem__(s, b))

    def test_non_text_stored_path_is_bad_map(self):
        self._bad_index(lambda i: i["files"].__setitem__("content/raw/tool/checksums", 7))
        self._bad_index(lambda i: i.__setitem__("evidence", {"content/raw/tool/checksums": ["x"]}))

    def test_malformed_image_entry_is_bad_map(self):
        self._bad_index(lambda i: i.__setitem__("images", {"content/oci/x": "nope"}))
        self._bad_index(lambda i: i.__setitem__("images", {"content/oci/x": ["nope"]}))

    def test_index_path_not_listed_is_bad_map(self):
        self._bad_index(lambda i: i["files"].__setitem__("content/raw/tool/ghost", "sha256/%s/ghost" % ("a" * 64)))

    def test_fault_only_on_head_is_a_fault(self):
        nexus, ssha = raw_drop()
        nexus.head = lambda repo, path: (_ for _ in ()).throw(nx.NexusError("HEAD: Nexus answered 500"))
        with self.assertRaises(nx.NexusError):
            dmap.read_drop(nexus, RAW, ssha)

    def test_nexus_fault_passes_through(self):
        nexus, ssha = raw_drop()
        nexus.fault = True
        with self.assertRaises(nx.NexusError):
            dmap.read_drop(nexus, RAW, ssha)

    def test_product_id_that_is_not_a_nonempty_string_is_no_product(self):
        # A record is the DMZ's text. An unhashable product_id once crashed the grouping in the run.
        for bad in (["x"], {"a": 1}, 5, True, "", None):
            content = {"content/raw/tool/tool-1.0.tar.gz": b"tarball", "content/ocp/m/a.tar": b"a"}
            records = {"raw/tool": {"ecosystem": "raw", "product_id": bad, "drop_path": "content/raw/tool"},
                       "ocp/m": {"ecosystem": "ocp", "product_id": bad, "drop_path": "content/ocp/m"},
                       "oci/i": {"ecosystem": "oci", "product_id": bad, "drop_path": "content/oci/i"}}
            images = {"content/oci/i": [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64}]}
            nexus, ssha = build_drop(RAW, content, records, images=images)
            dm = dmap.read_drop(nexus, RAW, ssha)
            self.assertEqual(len(dm.items), 3, bad)
            groups = {}
            for item in dm.items:
                groups.setdefault(item.product_id, []).append(item)  # must be hashable
            self.assertEqual(list(groups), [None], bad)

    def test_a_good_product_id_is_kept(self):
        nexus, ssha = raw_drop()
        self.assertEqual({i.product_id for i in dmap.read_drop(nexus, RAW, ssha).items}, {"tool"})

    def test_file_over_the_size_cap_is_bad_map(self):
        base = "drops/%s/" % RAW
        for path in (base + "SHA256SUMS", base + "index.json", base + "records/raw/tool.json"):
            nexus, ssha = raw_drop()
            nexus.too_large = {path}
            with self.assertRaises(dmap.MapError) as cm:
                dmap.read_drop(nexus, RAW, ssha)
            self.assertEqual((cm.exception.code, cm.exception.paths), ("BAD_MAP", [path]), path)

    def _evidence_drop(self, stored):
        """A drop with one evidence file whose index.json value is `stored` (a function of drop and path)."""
        drop, path = "drop-20261125-94-rpm", "evidence/rpm/jq/gpg-key.asc"
        records = {"rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq"},
                   "rpm/jq--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                       "product_id": "jq", "drop_path": path}}
        nexus, ssha = build_drop(drop, {"content/rpm/jq/jq-1.7.rpm": b"rpm"}, records, evidence={path: b"key"})
        index = json.loads(nexus.files["drops/%s/index.json" % drop])
        index["evidence"][path] = stored(drop, path)
        nexus.files["drops/%s/index.json" % drop] = json.dumps(index).encode()
        return nexus, drop, ssha

    def test_evidence_layout_is_the_57_contract(self):
        # Copied from the #57 intake (lab/seed/intake/bin/intake_drop.py, load_drop) and its plan,
        # docs/superpowers/plans/2026-11-24-57-drop-evidence.md, "Evidence contract": evidence is put at
        # drops/<drop>/<path> beside the records, and index["evidence"][path] is that same string.
        nexus, drop, ssha = self._evidence_drop(
            lambda d, p: "drops/drop-20261125-94-rpm/evidence/rpm/jq/gpg-key.asc")
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(dm.index["evidence"], {
            "evidence/rpm/jq/gpg-key.asc": "drops/drop-20261125-94-rpm/evidence/rpm/jq/gpg-key.asc"})
        self.assertEqual(dmap.get_capped(nexus, dm.index["evidence"]["evidence/rpm/jq/gpg-key.asc"]), b"key")

    def test_evidence_stored_anywhere_else_is_map_changed(self):
        for stored in (lambda d, p: "sha256/%s/gpg-key.asc" % sha(b"key"),
                       lambda d, p: "drops/drop-20261125-99-rpm/" + p,   # another drop's folder
                       lambda d, p: "drops/%s/records/x.json" % d,         # another file of this drop
                       lambda d, p: "/drops/%s/%s" % (d, p)):
            nexus, drop, ssha = self._evidence_drop(stored)
            with self.assertRaises(dmap.MapError) as cm:
                dmap.read_drop(nexus, drop, ssha)
            self.assertEqual(cm.exception.code, "MAP_CHANGED")

    def test_evidence_key_outside_evidence_folder_or_unlisted_is_rejected(self):
        nexus, drop, ssha = self._evidence_drop(lambda d, p: "drops/%s/%s" % (d, p))
        base = "drops/%s/" % drop
        index = json.loads(nexus.files[base + "index.json"])
        index["evidence"]["content/rpm/jq/jq-1.7.rpm"] = base + "content/rpm/jq/jq-1.7.rpm"
        nexus.files[base + "index.json"] = json.dumps(index).encode()
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")
        del index["evidence"]["content/rpm/jq/jq-1.7.rpm"]
        index["evidence"]["evidence/rpm/jq/ghost.asc"] = base + "evidence/rpm/jq/ghost.asc"
        nexus.files[base + "index.json"] = json.dumps(index).encode()
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_unindexed_content_file_is_bad_map(self):
        drop = "drop-20261125-97-raw"
        content = {"content/raw/tool/b.bin": b"b", "content/raw/tool/a.bin": b"a", "content/raw/tool/c.bin": b"c"}
        nexus, ssha = build_drop(drop, content, {})
        unindex(nexus, drop, "content/raw/tool/b.bin", "content/raw/tool/a.bin")
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(cm.exception.code, "BAD_MAP")
        self.assertEqual(cm.exception.message, "content files the index does not cover")
        self.assertEqual(cm.exception.paths, ["content/raw/tool/a.bin", "content/raw/tool/b.bin"])

    def test_many_unindexed_files_name_a_short_sorted_list_and_the_count(self):
        drop = "drop-20261125-97-raw"
        content = {"content/raw/t/f%03d" % n: b"x%d" % n for n in range(dmap.MAX_UNCOVERED_SHOWN + 5)}
        nexus, ssha = build_drop(drop, content, {})
        unindex(nexus, drop, *content)
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual(cm.exception.paths, sorted(content)[:dmap.MAX_UNCOVERED_SHOWN])
        self.assertIn("%d in all" % len(content), cm.exception.message)

    def test_image_folder_files_are_covered(self):
        drop = "drop-20261125-98-oci"
        folder = "content/oci/app--0123456789abcdef"
        content = {folder + "/oci-layout": b"l", folder + "/blobs/sha256/aa": b"b"}
        records = {"oci/app": {"ecosystem": "oci", "product_id": "app", "drop_path": folder}}
        platforms = [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64, "tag": "t1"}]
        nexus, ssha = build_drop(drop, content, records, images={folder: platforms})
        unindex(nexus, drop, *content)
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual([(i.kind, i.path) for i in dm.items], [("image", folder)])

    def test_ocp_members_are_covered(self):
        drop = "drop-20261125-93-ocp"
        content = {"content/ocp/mirror/mirror_000001.tar": b"a", "content/ocp/mirror/mirror_000002.tar": b"b"}
        records = {"ocp/mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror", "drop_path": "content/ocp/mirror"}}
        nexus, ssha = build_drop(drop, content, records)
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual([f[0] for f in dm.items[0].files], sorted(content))

    def _bad_images(self, platforms, folder="content/oci/app--0123456789abcdef"):
        """Read an oci drop whose one image entry lists `platforms`; the read must be BAD_MAP naming the folder."""
        drop = "drop-20261125-98-oci"
        records = {"oci/app": {"ecosystem": "oci", "product_id": "app", "drop_path": folder}}
        nexus, ssha = build_drop(drop, {}, records, images={folder: platforms})
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual((cm.exception.code, cm.exception.paths), ("BAD_MAP", [folder]))

    def test_image_entry_with_no_digest_is_bad_map(self):
        self._bad_images([])

    def test_image_digest_not_sha256_is_bad_map(self):
        for bad in ("sha512:" + "a" * 128, "sha256:ABC", "sha256:" + "A" * 64, "sha256:" + "a" * 64 + "\n",
                    "a" * 64, None, 7):
            self._bad_images([{"platform": "linux/amd64", "digest": bad}])
        self._bad_images([{"platform": "linux/amd64"}])

    def test_image_platform_missing_or_odd_is_bad_map(self):
        digest = "sha256:" + "a" * 64
        for bad in ("linux", "Linux/AMD64", "linux/amd64/v8/x", "linux/amd64\n", "", None, 7):
            self._bad_images([{"platform": bad, "digest": digest}])
        self._bad_images([{"digest": digest}])

    def test_image_digest_listed_twice_is_bad_map(self):
        digest = "sha256:" + "a" * 64
        self._bad_images([{"platform": "linux/amd64", "digest": digest},
                          {"platform": "linux/amd64", "digest": digest}])
        # Two platforms on one digest would share a record path, so one record would overwrite the other.
        self._bad_images([{"platform": "linux/amd64", "digest": digest},
                          {"platform": "linux/arm64", "digest": digest}])

    def test_image_that_is_not_first_is_named(self):
        drop = "drop-20261125-98-oci"
        good, bad = "content/oci/a--0123456789abcdef", "content/oci/b--fedcba9876543210"
        ok = [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64}]
        records = {"oci/a": {"ecosystem": "oci", "drop_path": good}, "oci/b": {"ecosystem": "oci", "drop_path": bad}}
        nexus, ssha = build_drop(drop, {}, records, images={good: ok, bad: []})
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual((cm.exception.code, cm.exception.paths), ("BAD_MAP", [bad]))

    def test_ocp_record_with_no_archive_is_bad_map(self):
        drop = "drop-20261125-93-ocp"
        folder = "content/ocp/mirror"
        records = {"ocp/mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror", "drop_path": folder}}
        nexus, ssha = build_drop(drop, {}, records)
        with self.assertRaises(dmap.MapError) as cm:
            dmap.read_drop(nexus, drop, ssha)
        self.assertEqual((cm.exception.code, cm.exception.paths), ("BAD_MAP", [folder]))

    def test_good_image_and_ocp_drops_still_read(self):
        drop = "drop-20261125-99-oci"
        folder, ocp = "content/oci/app--0123456789abcdef", "content/ocp/mirror"
        platforms = [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64, "tag": "t1"},
                     {"platform": "linux/arm64/v8", "digest": "sha256:" + "b" * 64}]
        records = {"oci/app": {"ecosystem": "oci", "product_id": "app", "drop_path": folder},
                   "ocp/mirror": {"ecosystem": "ocp", "product_id": "ocp-mirror", "drop_path": ocp}}
        nexus, ssha = build_drop(drop, {ocp + "/mirror_000001.tar": b"a"}, records, images={folder: platforms})
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertEqual([(i.kind, i.path) for i in dm.items], [("image", folder), ("ocp", ocp)])
        self.assertEqual(dm.items[0].images, platforms)

    def test_records_and_evidence_are_not_items(self):
        drop = "drop-20261125-94-rpm"
        records = {"rpm/jq--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                       "product_id": "jq", "drop_path": "evidence/rpm/jq/gpg-key.asc"}}
        nexus, ssha = build_drop(drop, {"content/rpm/jq/jq-1.7.rpm": b"rpm"}, records,
                                 evidence={"evidence/rpm/jq/gpg-key.asc": b"key"})
        dm = dmap.read_drop(nexus, drop, ssha)
        self.assertIn("records/rpm/jq--gpg-key.json", dm.listed)
        self.assertIn("evidence/rpm/jq/gpg-key.asc", dm.listed)
        self.assertEqual([i.path for i in dm.items], ["content/rpm/jq/jq-1.7.rpm"])

    def test_partial_drop_is_fine(self):
        # One of an entry's three packages: no rule says a drop must be complete for a commit.
        drop = "drop-20261125-94-rpm"
        records = {"rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq"}}
        nexus, ssha = build_drop(drop, {"content/rpm/jq/jq-1.7.rpm": b"rpm"}, records)
        self.assertEqual(len(dmap.read_drop(nexus, drop, ssha).items), 1)

    def test_drop_regex(self):
        for name in ("drop-20261125-1", "drop-20261125-91-raw", "drop-20261125-92-oci", "drop-20261125-93-ocp",
                     "drop-20261125-94-rpm", "drop-20261125-95-feed", "drop-20261125-96-catalog"):
            self.assertTrue(dmap.DROP.match(name), name)
        for name in ("drop-2026112-1", "drop-20261125-1-zip", "drop-20261125-", "xdrop-20261125-1"):
            self.assertFalse(dmap.DROP.match(name), name)


if __name__ == "__main__":
    unittest.main()
