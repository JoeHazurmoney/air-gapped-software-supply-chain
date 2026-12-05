"""Tests for bin/promo_index.py, the index entries of the approved store (story P1-F5-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import copy
import hashlib
import json
import os
import sys
import unittest

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import promo_index as pi  # noqa: E402
import records  # noqa: E402

with open(os.path.join(HERE, "fixtures", "promotion-entry.schema.json"), encoding="utf-8") as _f:
    VALIDATOR = jsonschema.Draft202012Validator(json.load(_f))

SHA = "ab12" + "0" * 60
KEY = "c" * 64
COMMIT = "d" * 40
POLICY = "e" * 40
DROP = "drop-20261127-3-raw"
RUN = {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901}
DECISION = {"result": "auto", "reasons": [{"code": "ALL_PASSED", "detail": "every check passed", "findings": []}],
            "policy_commit": POLICY, "exceptions_sha256": None, "decided_at": "2026-11-27T10:00:00Z"}
PERSON = {"approved_by": {"login": "approver", "id": 5}, "approved_at": "2026-11-27T11:00:00Z",
          "pipeline": RUN, "environment": "promote/approved"}
BOT = dict(PERSON, approved_by={"policy": POLICY}, environment="promote/auto")


def record(kind="file", sha=SHA, drop=DROP, path="content/raw/tool/tool-1.0.tar.gz", approval=BOT, **subject):
    subj = {"kind": kind, "sha256": sha, "drop_path": path, "item_path": path}
    subj.update(subject)
    return {"schema_version": 1, "subject": subj, "drop": drop, "product_id": "tool", "decision": copy.deepcopy(DECISION),
            "approval": copy.deepcopy(approval)}


def raw(name="tool-1.0.tar.gz", sha=SHA):
    return {"repository": "approved-raw", "path": "sha256/%s/%s" % (sha, name)}


def loc(rec):
    return {"path": pi.record_location(rec), "sha256": "f" * 64}


def valid(entry):
    errors = sorted(VALIDATOR.iter_errors(entry), key=lambda e: list(e.absolute_path))
    return [(list(e.absolute_path), e.message) for e in errors]


class PathTest(unittest.TestCase):
    def test_entry_path_two_level(self):
        self.assertEqual(pi.entry_path(SHA), "approved/sha256/ab/%s.json" % SHA)

    def test_refusal_path(self):
        self.assertEqual(pi.refusal_path(SHA, DROP, "0123456789abcdef"),
                         "refused/sha256/ab/%s/%s.0123456789abcdef.json" % (SHA, DROP))

    def test_paths_refuse_odd_input(self):
        for bad in ("", "AB" * 32, SHA[:-1], SHA + "0", "../" + SHA[3:], None):
            with self.assertRaises(ValueError):
                pi.entry_path(bad)
        with self.assertRaises(ValueError):
            pi.refusal_path(SHA, "../drop-20261127-3-raw", "0123456789abcdef")
        with self.assertRaises(ValueError):
            pi.refusal_path(SHA, DROP, "0123456789abcdeg")
        with self.assertRaises(ValueError):
            pi.refusal_path(SHA, DROP, "0123456789abcdef0")

    def test_record_location_uses_s4_path_hash(self):
        rec = record()
        s4 = records.path_for(rec["drop"], rec["subject"])
        s4_hash = s4.rsplit("/", 1)[1][:-len(".json")]
        # The same 16 hex as the SHA-256 of the item's path in the drop.
        self.assertEqual(s4_hash, hashlib.sha256(rec["subject"]["drop_path"].encode()).hexdigest()[:16])
        self.assertEqual(pi.record_location(rec), "records/sha256/%s/%s.%s.json" % (SHA, DROP, s4_hash))

    def test_record_location_differs_per_path_and_per_drop(self):
        a = pi.record_location(record(path="content/raw/a"))
        self.assertNotEqual(a, pi.record_location(record(path="content/raw/b")))
        self.assertNotEqual(a, pi.record_location(record(path="content/raw/a", drop="drop-20261128-4-raw")))


class NewEntryTest(unittest.TestCase):
    def test_new_entry_validates(self):
        rec = record()
        entry = pi.new_entry(rec, raw(), loc(rec), COMMIT, RUN, size_bytes=1234)
        self.assertEqual(valid(entry), [])
        self.assertEqual(entry["sha256"], SHA)
        self.assertEqual(entry["kind"], "file")
        self.assertEqual(entry["size_bytes"], 1234)
        self.assertEqual(entry["seen"], [])
        self.assertEqual(entry["vetting"], {"drop": DROP, "commit": COMMIT,
                                            "record_path": records.path_for(DROP, rec["subject"])})
        self.assertEqual(entry["record"], loc(rec))
        self.assertEqual(entry["decision"], DECISION)
        self.assertEqual(entry["approval"], BOT)
        self.assertEqual(entry["pipeline"], RUN)
        self.assertNotIn("platform", entry)
        self.assertNotIn("gpg_key", entry)

    def test_person_approval_validates(self):
        rec = record(approval=PERSON)
        entry = pi.new_entry(rec, raw(), loc(rec), COMMIT, RUN, size_bytes=0)
        self.assertEqual(valid(entry), [])
        self.assertEqual(entry["approval"]["approved_by"], {"login": "approver", "id": 5})

    def test_promoted_at_defaults_to_the_approval_time(self):
        rec = record()
        self.assertEqual(pi.new_entry(rec, raw(), loc(rec), COMMIT, RUN, size_bytes=1)["promoted_at"],
                         BOT["approved_at"])
        entry = pi.new_entry(rec, raw(), loc(rec), COMMIT, RUN, size_bytes=1, promoted_at="2026-11-28T01:02:03Z")
        self.assertEqual(entry["promoted_at"], "2026-11-28T01:02:03Z")
        self.assertEqual(valid(entry), [])

    def test_image_entry_has_a_platform_and_a_tag(self):
        rec = record(kind="image", path="content/oci/almalinux-bootc--c9cf", platform="linux/amd64")
        approved = {"repository": "approved-docker", "ref": "almalinux-bootc", "tag": SHA[:16]}
        entry = pi.new_entry(rec, approved, loc(rec), COMMIT, RUN, size_bytes=561)
        self.assertEqual(valid(entry), [])
        self.assertEqual((entry["kind"], entry["platform"], entry["approved"]), ("image", "linux/amd64", approved))
        self.assertNotIn("index_digest", entry)

    def test_rpm_entry_carries_the_gpg_key(self):
        rec = record(path="content/rpm/x/bash-5.2.rpm")
        entry = pi.new_entry(rec, raw("bash-5.2.rpm"), loc(rec), COMMIT, RUN, size_bytes=9, gpg_key_sha256=KEY)
        self.assertEqual(valid(entry), [])
        self.assertEqual(entry["gpg_key"], {"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY})

    def test_rpm_without_a_key_is_refused(self):
        rec = record(path="content/rpm/x/bash-5.2.rpm")
        with self.assertRaises(ValueError):
            pi.new_entry(rec, raw("bash-5.2.rpm"), loc(rec), COMMIT, RUN, size_bytes=9)

    def test_a_key_on_a_non_rpm_is_refused(self):
        rec = record()
        with self.assertRaises(ValueError):
            pi.new_entry(rec, raw(), loc(rec), COMMIT, RUN, size_bytes=9, gpg_key_sha256=KEY)

    def test_a_bad_key_hash_is_refused(self):
        rec = record(path="content/rpm/x/bash-5.2.rpm")
        with self.assertRaises(ValueError):
            pi.new_entry(rec, raw("bash-5.2.rpm"), loc(rec), COMMIT, RUN, size_bytes=9, gpg_key_sha256="../x")

    def test_the_inputs_are_not_shared_with_the_entry(self):
        rec = record()
        approved, run = raw(), dict(RUN)
        entry = pi.new_entry(rec, approved, loc(rec), COMMIT, run, size_bytes=1)
        entry["approved"]["path"] = "changed"
        entry["pipeline"]["id"] = 1
        entry["decision"]["reasons"].clear()
        entry["approval"]["approved_by"].clear()
        self.assertEqual(approved, raw())
        self.assertEqual(run, RUN)
        self.assertEqual(rec["decision"], DECISION)
        self.assertEqual(rec["approval"], BOT)


class ImageSizeTest(unittest.TestCase):
    OCI = "application/vnd.oci.image.manifest.v1+json"

    @staticmethod
    def manifest(layers, config=("1" * 64, 100), media=OCI, **extra):
        doc = {"schemaVersion": 2, "mediaType": media, "config": {"digest": "sha256:" + config[0], "size": config[1]},
               "layers": [{"digest": "sha256:" + d, "size": s} for d, s in layers]}
        doc.update(extra)
        return json.dumps(doc, sort_keys=True).encode()

    def test_counts_the_manifest_the_config_and_every_layer(self):
        raw = self.manifest([("2" * 64, 1000), ("3" * 64, 20)])
        self.assertEqual(pi.image_size(raw), len(raw) + 100 + 1000 + 20)

    def test_a_shared_layer_counts_once(self):
        raw = self.manifest([("2" * 64, 1000), ("2" * 64, 1000), ("3" * 64, 20)])
        self.assertEqual(pi.image_size(raw), len(raw) + 100 + 1000 + 20)

    def test_a_layer_equal_to_the_config_counts_once(self):
        raw = self.manifest([("1" * 64, 100)])
        self.assertEqual(pi.image_size(raw), len(raw) + 100)

    def test_an_image_with_no_layers(self):
        raw = self.manifest([])
        self.assertEqual(pi.image_size(raw), len(raw) + 100)

    def test_the_docker_media_type_is_an_image(self):
        raw = self.manifest([("2" * 64, 5)], media="application/vnd.docker.distribution.manifest.v2+json")
        self.assertEqual(pi.image_size(raw), len(raw) + 105)

    def test_a_manifest_list_or_index_is_refused(self):
        listing = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                              "manifests": [{"digest": "sha256:" + "4" * 64, "size": 7}]}).encode()
        for raw in (listing, self.manifest([], media="application/vnd.docker.distribution.manifest.list.v2+json"),
                    self.manifest([], manifests=[])):
            with self.assertRaises(ValueError):
                pi.image_size(raw)

    def test_bad_input_is_refused(self):
        ok = json.loads(self.manifest([("2" * 64, 5)]))

        def with_(change):
            doc = copy.deepcopy(ok)
            change(doc)
            return json.dumps(doc).encode()

        bad = [b"", b"nope", json.dumps(ok), None, 5, b"[]", b"null", b"{}",
               with_(lambda d: d.pop("config")),
               with_(lambda d: d.pop("layers")),
               with_(lambda d: d.update(layers="x")),
               with_(lambda d: d["config"].pop("size")),
               with_(lambda d: d["layers"][0].pop("size")),
               with_(lambda d: d["layers"][0].update(size="5")),
               with_(lambda d: d["layers"][0].update(size=-1)),
               with_(lambda d: d["layers"][0].update(size=True)),
               with_(lambda d: d["layers"][0].update(size=1.5)),
               with_(lambda d: d["layers"][0].update(digest="sha256:abc")),
               with_(lambda d: d["layers"][0].pop("digest")),
               with_(lambda d: d["layers"].append("x")),
               with_(lambda d: d["layers"].append({"digest": "sha256:" + "2" * 64, "size": 6}))]
        for raw in bad:
            with self.assertRaises(ValueError, msg=raw):
                pi.image_size(raw)


class AddSeenTest(unittest.TestCase):
    def setUp(self):
        self.rec = record()
        self.entry = pi.new_entry(self.rec, raw(), loc(self.rec), COMMIT, RUN, size_bytes=1)
        self.later = record(drop="drop-20261128-4-raw")

    def test_add_seen_lists_the_later_drop(self):
        out = pi.add_seen(self.entry, self.later, "9" * 64, "2026-11-28T09:00:00Z")
        self.assertEqual(out["seen"], [{"drop": "drop-20261128-4-raw", "record_sha256": "9" * 64,
                                        "record_path": records.path_for("drop-20261128-4-raw", self.later["subject"]),
                                        "at": "2026-11-28T09:00:00Z"}])
        self.assertEqual(valid(out), [])

    def test_add_seen_is_idempotent(self):
        once = pi.add_seen(self.entry, self.later, "9" * 64, "2026-11-28T09:00:00Z")
        twice = pi.add_seen(once, self.later, "9" * 64, "2026-11-29T09:00:00Z")
        self.assertEqual(len(twice["seen"]), 1)
        self.assertEqual(twice, once)  # the first time stays

    def test_the_first_drop_is_not_added_to_its_own_seen(self):
        self.assertEqual(pi.add_seen(self.entry, self.rec, "9" * 64, "2026-11-28T09:00:00Z"), self.entry)

    def test_the_same_drop_at_another_path_is_a_second_item(self):
        other = record(path="content/raw/tool/other-name.tar.gz")
        out = pi.add_seen(self.entry, other, "8" * 64, "2026-11-28T09:00:00Z")
        self.assertEqual([s["drop"] for s in out["seen"]], [DROP])
        self.assertEqual(len(pi.add_seen(out, other, "8" * 64, "2026-11-28T09:05:00Z")["seen"]), 1)

    def test_a_record_for_another_hash_is_refused(self):
        with self.assertRaises(ValueError):
            pi.add_seen(self.entry, record(sha="b" * 64, drop="drop-20261128-4-raw"), "9" * 64, "2026-11-28T09:00:00Z")

    def test_add_seen_leaves_its_input_alone(self):
        before = copy.deepcopy(self.entry)
        pi.add_seen(self.entry, self.later, "9" * 64, "2026-11-28T09:00:00Z")
        self.assertEqual(self.entry, before)


if __name__ == "__main__":
    unittest.main()
