"""Tests for bin/evidence.py, which finds a drop item's vendor evidence (story P1-F4-S1).

The layout is #57's contract: evidence/<eco>/<name>/<file>, one record per file.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import drop_map as dmap  # noqa: E402
import evidence as ev  # noqa: E402
from test_drop_map import build_drop, raw_drop, RAW  # noqa: E402

OCI = "drop-20261125-92-oci"
NAME = "almalinux-bootc-10.3--c9cf2e865a24db32"
FOLDER = "content/oci/" + NAME
RPM = "drop-20261125-94-rpm"


def oci_records(name=NAME, pid="almalinux-bootc-10.3", roles=("index-manifest", "cosign-key")):
    recs = {"oci/" + name: {"ecosystem": "oci", "product_id": pid, "drop_path": "content/oci/" + name}}
    for role in roles:
        recs["oci/%s--%s" % (name, role)] = {
            "ecosystem": "evidence", "evidence_for": "oci", "evidence_role": role, "product_id": pid,
            "drop_path": "evidence/oci/%s/%s" % (name, ev.FILES[role])}
    return recs


def oci_drop(records=None, evidence=None):
    evidence = {"evidence/oci/%s/%s" % (NAME, ev.FILES[r]): r.encode() for r in ("index-manifest", "cosign-key")} \
        if evidence is None else evidence
    images = {FOLDER: [{"platform": "linux/amd64", "digest": "sha256:" + "a" * 64}]}  # the map check wants one
    nexus, ssha = build_drop(OCI, {}, records or oci_records(), images=images, evidence=evidence)
    return nexus, dmap.read_drop(nexus, OCI, ssha)


class FindTests(unittest.TestCase):
    def test_no_evidence_key_gives_empty(self):
        nexus, ssha = raw_drop()
        dm = dmap.read_drop(nexus, RAW, ssha)
        for item in dm.items:
            self.assertEqual(ev.find(dm, item), {})
        nexus, dm = oci_drop(records={"oci/" + NAME: oci_records()["oci/" + NAME]}, evidence={})
        self.assertEqual(ev.find(dm, dm.items[0]), {})

    def test_oci_folder_matches_content_folder_name(self):
        nexus, dm = oci_drop()
        item = dm.items[0]
        self.assertEqual(ev.folder_for(item), "evidence/oci/" + NAME)
        found = ev.find(dm, item)
        self.assertEqual(sorted(found), ["cosign-key", "index-manifest"])
        self.assertEqual(found["cosign-key"], dm.index["evidence"]["evidence/oci/%s/cosign.pub" % NAME])

    def test_rpm_folder_is_product_id(self):
        content = {"content/rpm/jq/jq-1.7.rpm": b"rpm"}
        records = {
            "rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq"},
            "rpm/jq--gpg-key": {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                "product_id": "jq", "drop_path": "evidence/rpm/jq/gpg-key.asc"},
        }
        nexus, ssha = build_drop(RPM, content, records, evidence={"evidence/rpm/jq/gpg-key.asc": b"key"})
        dm = dmap.read_drop(nexus, RPM, ssha)
        item = dm.items[0]
        self.assertEqual(ev.folder_for(item), "evidence/rpm/jq")
        self.assertEqual(list(ev.find(dm, item)), ["gpg-key"])

    def test_rpm_metadata_key_found_by_role(self):
        content = {"content/rpm/jq/jq-1.7.rpm": b"rpm"}
        records = {"rpm/jq": {"ecosystem": "rpm", "product_id": "jq", "drop_path": "content/rpm/jq"}}
        evidence = {}
        for role in ("gpg-key", "gpg-metadata-key"):
            path = "evidence/rpm/jq/" + ev.FILES[role]
            records["rpm/jq--" + role] = {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": role,
                                          "product_id": "jq", "drop_path": path}
            evidence[path] = role.encode()
        nexus, ssha = build_drop(RPM, content, records, evidence=evidence)
        dm = dmap.read_drop(nexus, RPM, ssha)
        found = ev.find(dm, dm.items[0])
        self.assertEqual(sorted(found), ["gpg-key", "gpg-metadata-key"])
        self.assertEqual(ev.FILES["gpg-metadata-key"], "gpg-metadata-key.asc")

    def test_raw_file_has_no_evidence_folder(self):
        nexus, ssha = raw_drop()
        dm = dmap.read_drop(nexus, RAW, ssha)
        self.assertIsNone(ev.folder_for(dm.items[0]))

    def test_other_product_evidence_ignored(self):
        recs = oci_records(roles=("index-manifest",))
        other = oci_records(name="other-1.0--0123456789abcdef", pid="other-1.0", roles=("index-manifest",))
        recs.update({k: v for k, v in other.items() if "--index-manifest" in k})
        evidence = {"evidence/oci/%s/index-manifest.json" % NAME: b"a",
                    "evidence/oci/other-1.0--0123456789abcdef/index-manifest.json": b"b"}
        nexus, dm = oci_drop(records=recs, evidence=evidence)
        found = ev.find(dm, dm.items[0])
        self.assertEqual(list(found), ["index-manifest"])
        self.assertEqual(found["index-manifest"], dm.index["evidence"]["evidence/oci/%s/index-manifest.json" % NAME])

    def test_two_records_one_role_is_bad_map(self):
        recs = oci_records(roles=("index-manifest",))
        dup = dict(recs["oci/%s--index-manifest" % NAME])
        recs["oci/%s--index-manifest-again" % NAME] = dup
        nexus, dm = oci_drop(records=recs, evidence={"evidence/oci/%s/index-manifest.json" % NAME: b"a"})
        with self.assertRaises(dmap.MapError) as cm:
            ev.find(dm, dm.items[0])
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_role_that_does_not_match_the_file_name_is_bad_map(self):
        recs = oci_records(roles=("index-manifest",))
        recs["oci/%s--index-manifest" % NAME]["evidence_role"] = "cosign-key"
        nexus, dm = oci_drop(records=recs, evidence={"evidence/oci/%s/index-manifest.json" % NAME: b"a"})
        with self.assertRaises(dmap.MapError) as cm:
            ev.find(dm, dm.items[0])
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_unhashable_or_non_text_role_is_bad_map(self):
        for bad in (["index-manifest"], {"a": 1}, 5):
            recs = oci_records(roles=("index-manifest",))
            recs["oci/%s--index-manifest" % NAME]["evidence_role"] = bad
            nexus, dm = oci_drop(records=recs, evidence={"evidence/oci/%s/index-manifest.json" % NAME: b"a"})
            with self.assertRaises(dmap.MapError) as cm:
                ev.find(dm, dm.items[0])
            self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_odd_typed_other_fields_do_not_crash(self):
        recs = oci_records(roles=("index-manifest",))
        rec = recs["oci/%s--index-manifest" % NAME]
        rec["evidence_for"], rec["product_id"] = ["oci"], {"x": 1}
        nexus, dm = oci_drop(records=recs, evidence={"evidence/oci/%s/index-manifest.json" % NAME: b"a"})
        self.assertEqual(ev.find(dm, dm.items[0]), {})
        recs = oci_records(roles=("index-manifest",))
        recs["oci/%s--index-manifest" % NAME]["drop_path"] = ["x"]
        nexus, dm = oci_drop(records=recs, evidence={"evidence/oci/%s/index-manifest.json" % NAME: b"a"})
        self.assertEqual(ev.find(dm, dm.items[0]), {})

    def test_record_without_a_stored_file_is_bad_map(self):
        nexus, dm = oci_drop(evidence={"evidence/oci/%s/cosign.pub" % NAME: b"k"})
        with self.assertRaises(dmap.MapError) as cm:
            ev.find(dm, dm.items[0])
        self.assertEqual(cm.exception.code, "BAD_MAP")


class LoadTests(unittest.TestCase):
    def test_load_returns_bytes(self):
        nexus, dm = oci_drop()
        got = ev.load(nexus, dm, ev.find(dm, dm.items[0]))
        self.assertEqual(got, {"index-manifest": b"index-manifest", "cosign-key": b"cosign-key"})

    def test_load_checks_hash_against_sums(self):
        nexus, dm = oci_drop()
        found = ev.find(dm, dm.items[0])
        nexus.files[found["cosign-key"]] = b"swapped after the intake"
        with self.assertRaises(dmap.MapError) as cm:
            ev.load(nexus, dm, found)
        self.assertEqual(cm.exception.code, "MAP_CHANGED")


if __name__ == "__main__":
    unittest.main()
