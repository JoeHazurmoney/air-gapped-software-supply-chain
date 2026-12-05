"""Tests for the set.json schema (story P1-F5-S2). Run: python -m unittest discover -s catalog/tools/tests"""
import copy
import json
import os
import unittest

import jsonschema

CATALOG_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA_PATH = os.path.join(CATALOG_DIR, "schema", "ocp-set.schema.json")
# The promotion job's test copy lives under lab/, which is absent where catalog/ is copied on its own.
FIXTURE_PATH = os.path.join(os.path.dirname(CATALOG_DIR), "lab", "seed", "vetting", "tests", "fixtures",
                            "ocp-set.schema.json")
with open(SCHEMA_PATH, encoding="utf-8") as fh:
    SCHEMA = json.load(fh)
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())

H1 = "a" * 64
H2 = "b" * 64
D1 = "sha256:" + "1" * 64
D2 = "sha256:" + "2" * 64
D3 = "sha256:" + "3" * 64
SET12 = "0123456789ab"
RUN = {"project": "supply-chain/vetting", "id": 42,
       "url": "https://vet-git01.lab.example/supply-chain/vetting/-/pipelines/42", "job_id": 77}
SET = {
    "schema_version": 1,
    "set12": SET12,
    "product_id": "ocp-operators",
    "drop": "drop-20261128-204-ocp",
    "archives": [{"name": "mirror_000001.tar", "sha256": H1, "size_bytes": 5253693440}],
    "isc": {"path": "ocp/%s/isc.yaml" % SET12, "sha256": H2},
    "oc_mirror_version": "4.22.22",
    "namespace": "ocp/%s" % SET12,
    "images": [
        {"source": "registry.access.redhat.com/ubi10/ubi-minimal", "digest": D1,
         "approved_ref": "10.77.0.131:5003/ocp/%s/ubi10/ubi-minimal@%s" % (SET12, D1)},
        # A catalog image: the pinned digest, and the digest of the filtered copy oc-mirror pushed.
        {"source": "registry.redhat.io/redhat/redhat-operator-index", "digest": D2, "pushed_digest": D3,
         "approved_ref": "10.77.0.131:5003/ocp/%s/redhat/redhat-operator-index@%s" % (SET12, D3)},
    ],
    "extra": [{"approved_ref": "10.77.0.131:5003/ocp/%s/ubi10/ubi-minimal:sha256-%s.sig" % (SET12, "1" * 64),
               "digest": D3}],
    "cluster_resources": [{"path": "ocp/%s/cluster-resources/idms-oc-mirror.yaml" % SET12, "sha256": H1}],
    "promoted_at": "2026-11-29T12:00:00Z",
    "pipeline": RUN,
}


class OcpSetSchemaTests(unittest.TestCase):
    def valid(self, doc):
        VALIDATOR.validate(doc)

    def invalid(self, doc):
        with self.assertRaises(jsonschema.ValidationError):
            VALIDATOR.validate(doc)

    def with_(self, **changes):
        out = copy.deepcopy(SET)
        out.update(changes)
        return out

    def test_schema_is_a_valid_schema(self):
        jsonschema.Draft202012Validator.check_schema(SCHEMA)

    def test_set_json_is_valid(self):
        self.valid(SET)

    def test_empty_extra_and_cluster_resources_are_valid(self):
        self.valid(self.with_(extra=[], cluster_resources=[]))

    def test_every_required_field_is_needed(self):
        for name in ("schema_version", "set12", "product_id", "drop", "archives", "isc", "oc_mirror_version",
                     "namespace", "images", "extra", "cluster_resources", "promoted_at", "pipeline"):
            doc = copy.deepcopy(SET)
            del doc[name]
            with self.subTest(field=name):
                self.invalid(doc)

    def test_set12_is_12_hex(self):
        for bad in ("0123456789a", "0123456789abc", "0123456789AB", "0123456789ag", ""):
            with self.subTest(value=bad):
                self.invalid(self.with_(set12=bad))

    def test_namespace_matches_set12(self):
        # The schema can't compare two fields. It fixes the shape: ocp/ and 12 hex, with an optional
        # -r<n> for a retry in a new namespace. The job checks that it equals set12.
        self.valid(self.with_(namespace="ocp/%s-r2" % SET12))
        for bad in ("ocp/0123456789a", "ocp/0123456789abc", "ocp/0123456789AB", "0123456789ab",
                    "ocp/%s/x" % SET12, "ocp/%s-r" % SET12, "ocp/%s-r0x" % SET12, "other/%s" % SET12):
            with self.subTest(value=bad):
                self.invalid(self.with_(namespace=bad))

    def test_isc_path_is_in_the_set_folder(self):
        self.invalid(self.with_(isc={"path": "isc.yaml", "sha256": H2}))
        self.invalid(self.with_(isc={"path": "ocp/%s/isc.yaml" % SET12}))

    def test_archives_need_name_sha256_and_size(self):
        self.invalid(self.with_(archives=[]))
        for name in ("name", "sha256", "size_bytes"):
            item = {k: v for k, v in SET["archives"][0].items() if k != name}
            with self.subTest(missing=name):
                self.invalid(self.with_(archives=[item]))
        self.invalid(self.with_(archives=[dict(SET["archives"][0], sha256="sha256:" + H1)]))
        self.invalid(self.with_(archives=[dict(SET["archives"][0], size_bytes=-1)]))

    def test_oc_mirror_version_is_a_release(self):
        for bad in ("4.22", "v4.22.22", "4.22.22-x"):
            with self.subTest(value=bad):
                self.invalid(self.with_(oc_mirror_version=bad))

    def test_image_digests_carry_the_algorithm(self):
        self.invalid(self.with_(images=[dict(SET["images"][0], digest="1" * 64)]))
        self.invalid(self.with_(images=[dict(SET["images"][0], pushed_digest="x")]))

    def test_pushed_digest_is_optional(self):
        # Ruling M: a rebuilt, filtered catalog image has two digests, the pinned one and the pushed one.
        item = SET["images"][0]
        self.assertNotIn("pushed_digest", item)
        self.valid(self.with_(images=[item]))
        self.valid(self.with_(images=[SET["images"][1]]))

    def test_image_needs_source_digest_and_approved_ref(self):
        for name in ("source", "digest", "approved_ref"):
            item = {k: v for k, v in SET["images"][0].items() if k != name}
            with self.subTest(missing=name):
                self.invalid(self.with_(images=[item]))

    def test_extra_and_cluster_resource_shapes(self):
        self.invalid(self.with_(extra=[{"approved_ref": "x"}]))
        self.invalid(self.with_(cluster_resources=[{"path": "ocp/%s/cluster-resources/x.yaml" % SET12}]))
        self.invalid(self.with_(cluster_resources=[{"path": "x.yaml", "sha256": H1}]))

    def test_unknown_field_is_refused(self):
        self.invalid(self.with_(signature="x"))
        for name, item in (("archives", SET["archives"][0]), ("images", SET["images"][0]),
                           ("extra", SET["extra"][0]), ("cluster_resources", SET["cluster_resources"][0])):
            with self.subTest(block=name):
                self.invalid(self.with_(**{name: [dict(item, extra=1)]}))
        self.invalid(self.with_(isc=dict(SET["isc"], extra=1)))
        self.invalid(self.with_(pipeline=dict(RUN, extra=1)))

    def test_schema_version_is_1(self):
        self.invalid(self.with_(schema_version=2))

    def test_times_are_utc(self):
        self.invalid(self.with_(promoted_at="2026-11-29 12:00:00"))

    def test_drop_and_product_id_shapes(self):
        self.invalid(self.with_(drop="drop-1"))
        self.invalid(self.with_(product_id="X"))

    @unittest.skipUnless(os.path.exists(FIXTURE_PATH), "the vetting project is not beside catalog/")
    def test_vetting_project_copy_matches(self):
        with open(SCHEMA_PATH, "rb") as a, open(FIXTURE_PATH, "rb") as b:
            self.assertEqual(a.read(), b.read(), "run: cp catalog/schema/ocp-set.schema.json "
                             "lab/seed/vetting/tests/fixtures/")


if __name__ == "__main__":
    unittest.main()
