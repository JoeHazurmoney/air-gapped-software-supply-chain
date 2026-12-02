"""Tests for the promotion index entry schema (story P1-F5-S1). Run: python -m unittest discover -s catalog/tools/tests"""
import copy
import json
import os
import unittest

import jsonschema

CATALOG_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA_PATH = os.path.join(CATALOG_DIR, "schema", "promotion-entry.schema.json")
# The promotion job's test copy lives under lab/, which is absent where catalog/ is copied on its own.
FIXTURE_PATH = os.path.join(os.path.dirname(CATALOG_DIR), "lab", "seed", "vetting", "tests", "fixtures",
                            "promotion-entry.schema.json")
with open(SCHEMA_PATH, encoding="utf-8") as fh:
    SCHEMA = json.load(fh)
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())

H1 = "a" * 64
H2 = "b" * 64
H3 = "c" * 64
RUN = {"project": "supply-chain/vetting", "id": 42,
       "url": "https://vet-git01.lab.example/supply-chain/vetting/-/pipelines/42", "job_id": 77}
DECISION = {"result": "approval",
            "reasons": [{"code": "NO_VENDOR_SIGNATURE", "detail": "repodata has no vendor signature", "findings": []}],
            "policy_commit": "1" * 40, "exceptions_sha256": None, "decided_at": "2026-11-27T03:00:00Z"}
APPROVAL = {"approved_by": {"login": "alice", "id": 7}, "approved_at": "2026-11-27T09:00:00Z",
            "pipeline": RUN, "environment": "promote/approval"}
COMMON = {
    "schema_version": 1,
    "product_id": "some-tool",
    "size_bytes": 1048576,
    "record": {"path": "records/sha256/%s/drop-20261126-3-raw.0123456789abcdef.json" % H1, "sha256": H3},
    "vetting": {"drop": "drop-20261126-3-raw",
                "record_path": "records/sha256/aa/%s/drop-20261126-3-raw/0123456789abcdef.json" % H1,
                "commit": "2" * 40},
    "decision": DECISION,
    "approval": APPROVAL,
    "promoted_at": "2026-11-27T09:01:00Z",
    "pipeline": RUN,
    "seen": [],
}
FILE = dict(COMMON, sha256=H1, kind="file",
            approved={"repository": "approved-raw", "path": "sha256/%s/tool.tar.gz" % H1})
IMAGE = dict(COMMON, sha256=H2, kind="image", product_id="alpine", platform="linux/amd64",
             approved={"repository": "approved-docker", "ref": "alpine", "tag": H2[:16]})
RPM = dict(FILE, approved={"repository": "approved-raw", "path": "sha256/%s/git-lfs-3.4.1.x86_64.rpm" % H1},
           gpg_key={"path": "sha256/%s/gpg-key.asc" % H3, "sha256": H3})
# S1 allowed an ocp-archive in approved-raw, by path. S2 takes that form away (Ruling P), so OCP_RAW must fail.
OCP_RAW = dict(FILE, kind="ocp-archive", product_id="ocp-operators",
               approved={"repository": "approved-raw", "path": "sha256/%s/mirror_000001.tar" % H1})
SET_FORM = {"repository": "approved-docker", "namespace": "ocp/0123456789ab", "set_json": "ocp/0123456789ab/set.json"}
OCP = dict(OCP_RAW, approved=SET_FORM)
SEEN = {"drop": "drop-20261127-1-raw",
        "record_path": "records/sha256/aa/%s/drop-20261127-1-raw/fedcba9876543210.json" % H1,
        "record_sha256": H2, "at": "2026-11-28T03:05:00Z"}


class PromotionEntrySchemaTests(unittest.TestCase):
    def valid(self, entry):
        VALIDATOR.validate(entry)

    def invalid(self, entry):
        with self.assertRaises(jsonschema.ValidationError):
            VALIDATOR.validate(entry)

    def with_(self, base, **changes):
        out = copy.deepcopy(base)
        out.update(changes)
        return out

    def without(self, base, *names):
        out = copy.deepcopy(base)
        for name in names:
            del out[name]
        return out

    def test_schema_is_a_valid_schema(self):
        jsonschema.Draft202012Validator.check_schema(SCHEMA)

    def test_file_entry_is_valid(self):
        self.valid(FILE)

    def test_image_ocp_and_rpm_entries_are_valid(self):
        for entry in (IMAGE, OCP, RPM):
            self.valid(entry)

    def test_every_required_field_is_needed(self):
        for name in ("schema_version", "sha256", "kind", "product_id", "size_bytes", "approved", "record",
                     "vetting", "decision", "approval", "promoted_at", "pipeline", "seen"):
            with self.subTest(field=name):
                self.invalid(self.without(FILE, name))

    def test_image_entry_needs_ref_and_tag(self):
        self.valid(IMAGE)
        for name in ("ref", "tag"):
            entry = copy.deepcopy(IMAGE)
            del entry["approved"][name]
            with self.subTest(missing=name):
                self.invalid(entry)
        with self.subTest(missing="platform"):
            self.invalid(self.without(IMAGE, "platform"))

    def test_image_entry_has_no_index_digest(self):
        # The intake stores each platform manifest on its own, so there is no index digest (#142).
        self.assertNotIn("index_digest", SCHEMA["properties"])
        self.invalid(self.with_(IMAGE, index_digest=H3))

    def test_image_entry_is_one_platform_record(self):
        # A multi-arch image has one entry per platform, and each names its own manifest digest.
        arm = self.with_(IMAGE, sha256=H3, platform="linux/arm64",
                         approved={"repository": "approved-docker", "ref": "alpine", "tag": H3[:16]})
        self.valid(arm)
        self.invalid(self.with_(IMAGE, platform="amd64"))

    def test_image_must_be_in_the_docker_repository(self):
        self.invalid(self.with_(IMAGE, approved=FILE["approved"]))

    def test_file_must_be_in_the_raw_repository(self):
        self.invalid(self.with_(FILE, approved=IMAGE["approved"]))

    def test_file_with_platform_fails(self):
        self.invalid(self.with_(FILE, platform="linux/amd64"))

    def test_tag_is_16_hex(self):
        entry = copy.deepcopy(IMAGE)
        entry["approved"]["tag"] = "latest"
        self.invalid(entry)

    def test_rpm_entry_carries_gpg_key(self):
        self.valid(RPM)
        self.invalid(self.without(RPM, "gpg_key"))

    def test_gpg_key_needs_path_and_sha256(self):
        for name in ("path", "sha256"):
            entry = copy.deepcopy(RPM)
            del entry["gpg_key"][name]
            with self.subTest(missing=name):
                self.invalid(entry)

    def test_non_rpm_file_has_no_gpg_key(self):
        # An RPM is a file whose approved path ends in .rpm. Repodata and plain files have no key to carry.
        self.valid(FILE)
        self.invalid(self.with_(FILE, gpg_key=RPM["gpg_key"]))
        self.invalid(self.with_(OCP, gpg_key=RPM["gpg_key"]))

    def test_gpg_key_path_is_the_key_hash_and_gpg_key_asc(self):
        for bad in ("sha256/%s/key.asc" % H3, "sha256/%s/gpg-key.asc/x" % H3, "gpg-key.asc", "sha256/abc/gpg-key.asc"):
            entry = copy.deepcopy(RPM)
            entry["gpg_key"]["path"] = bad
            with self.subTest(path=bad):
                self.invalid(entry)

    def test_image_ref_is_a_product_id(self):
        for bad in ("", "Alpine", "a b", "10.77.0.131:5003/alpine", "-x"):
            entry = copy.deepcopy(IMAGE)
            entry["approved"]["ref"] = bad
            with self.subTest(ref=bad):
                self.invalid(entry)

    def test_image_with_gpg_key_fails(self):
        self.invalid(self.with_(IMAGE, gpg_key=RPM["gpg_key"]))

    def test_entry_ocp_form_is_valid(self):
        # An ocp-archive entry points at its set: one entry per archive, the same approved for every entry.
        self.valid(OCP)
        self.valid(self.with_(OCP, sha256=H2, approved=dict(SET_FORM)))
        retry = dict(SET_FORM, namespace="ocp/0123456789ab-r1", set_json="ocp/0123456789ab-r1/set.json")
        self.valid(self.with_(OCP, approved=retry))

    def test_ocp_entry_refuses_raw_form(self):
        # An ocp-archive takes the set form only (Ruling P). S8 needs set_json, so the raw path form fails.
        self.valid(OCP)
        self.invalid(OCP_RAW)
        self.invalid(self.with_(OCP, approved=OCP_RAW["approved"]))
        # The set form is for ocp-archive only.
        self.invalid(self.with_(IMAGE, approved=SET_FORM))
        self.invalid(self.with_(FILE, approved=SET_FORM))
        self.invalid(self.with_(RPM, approved=SET_FORM))
        # An ocp-archive is not an image: the image form (ref, tag) is refused for it.
        self.invalid(self.with_(OCP, approved=IMAGE["approved"]))

    def test_set_form_needs_namespace_and_set_json(self):
        for name in ("namespace", "set_json"):
            entry = copy.deepcopy(OCP)
            del entry["approved"][name]
            with self.subTest(missing=name):
                self.invalid(entry)

    def test_set_form_shape(self):
        for field, bad in (("namespace", "ocp/0123456789a"), ("namespace", "ocp/0123456789AB"),
                           ("namespace", "0123456789ab"), ("set_json", "set.json"),
                           ("set_json", "ocp/0123456789ab/other.json"), ("set_json", "../set.json"),
                           ("set_json", "ocp/0123456789abc/set.json")):
            entry = copy.deepcopy(OCP)
            entry["approved"][field] = bad
            with self.subTest(field=field, value=bad):
                self.invalid(entry)

    def test_set_form_does_not_mix_with_other_forms(self):
        for extra in ({"path": "sha256/%s/mirror_000001.tar" % H1}, {"ref": "ocp-operators"}, {"tag": H1[:16]},
                      {"extra": 1}):
            with self.subTest(extra=extra):
                self.invalid(self.with_(OCP, approved=dict(SET_FORM, **extra)))
        self.invalid(self.with_(OCP, approved=dict(SET_FORM, repository="approved-raw")))

    def test_ocp_set_entry_has_no_platform_and_no_gpg_key(self):
        self.invalid(self.with_(OCP, platform="linux/amd64"))
        self.invalid(self.with_(OCP, gpg_key=RPM["gpg_key"]))

    def test_existing_forms_unchanged(self):
        # Every S1 form still passes, except the ocp-archive raw form that Ruling P removed.
        for entry in (FILE, IMAGE, RPM):
            self.valid(entry)
        self.invalid(self.with_(FILE, approved=IMAGE["approved"]))
        self.invalid(self.with_(IMAGE, approved=FILE["approved"]))
        self.invalid(self.with_(OCP, approved=IMAGE["approved"]))

    def test_unknown_field_is_refused(self):
        self.invalid(self.with_(FILE, signature="x"))

    def test_unknown_nested_fields_are_refused(self):
        for name in ("approved", "record", "vetting", "pipeline", "decision", "approval"):
            entry = copy.deepcopy(FILE)
            entry[name]["extra"] = 1
            with self.subTest(block=name):
                self.invalid(entry)

    def test_kind_enum(self):
        self.invalid(self.with_(FILE, kind="rpm"))

    def test_sha256_is_64_hex(self):
        for bad in (H1.upper(), "a" * 63, "a" * 65, ""):
            with self.subTest(value=bad):
                self.invalid(self.with_(FILE, sha256=bad))

    def test_other_hashes_are_64_hex(self):
        entry = copy.deepcopy(FILE)
        entry["record"]["sha256"] = H3.upper()
        self.invalid(entry)
        entry = copy.deepcopy(RPM)
        entry["gpg_key"]["sha256"] = "c" * 10
        self.invalid(entry)

    def test_schema_version_is_1(self):
        self.invalid(self.with_(FILE, schema_version=2))

    def test_size_bytes_is_a_whole_number_of_bytes(self):
        self.valid(self.with_(FILE, size_bytes=0))
        for bad in (-1, 1.5, "10"):
            with self.subTest(value=bad):
                self.invalid(self.with_(FILE, size_bytes=bad))

    def test_product_id_may_be_null_for_a_file(self):
        self.valid(self.with_(FILE, product_id=None))
        self.invalid(self.with_(FILE, product_id="X"))

    def test_decision_blocked_never_promotes(self):
        self.invalid(self.with_(FILE, decision=dict(DECISION, result="blocked")))
        self.valid(self.with_(FILE, decision=dict(DECISION, result="auto")))

    def test_approval_by_a_person(self):
        self.valid(self.with_(FILE, approval=APPROVAL))

    def test_approval_by_policy(self):
        self.valid(self.with_(FILE, approval=dict(APPROVAL, approved_by={"policy": "3" * 40})))

    def test_approval_missing_environment_fails(self):
        self.invalid(self.with_(FILE, approval=self.without(APPROVAL, "environment")))

    def test_seen_item_shape(self):
        self.valid(self.with_(FILE, seen=[SEEN]))
        for name in SEEN:
            item = {k: v for k, v in SEEN.items() if k != name}
            with self.subTest(missing=name):
                self.invalid(self.with_(FILE, seen=[item]))
        self.invalid(self.with_(FILE, seen=[dict(SEEN, extra=1)]))
        self.invalid(self.with_(FILE, seen=[dict(SEEN, record_sha256="x")]))
        self.invalid(self.with_(FILE, seen=[dict(SEEN, at="yesterday")]))

    def test_times_are_utc(self):
        self.invalid(self.with_(FILE, promoted_at="2026-11-27 09:01:00"))

    def test_approved_raw_path_names_the_hash(self):
        self.invalid(self.with_(FILE, approved={"repository": "approved-raw", "path": "tool.tar.gz"}))
        self.invalid(self.with_(FILE, approved={"repository": "approved-raw", "path": "../x"}))

    @unittest.skipUnless(os.path.exists(FIXTURE_PATH), "the vetting project is not beside catalog/")
    def test_vetting_project_copy_matches(self):
        with open(SCHEMA_PATH, "rb") as a, open(FIXTURE_PATH, "rb") as b:
            self.assertEqual(a.read(), b.read(), "run: cp catalog/schema/promotion-entry.schema.json "
                             "lab/seed/vetting/tests/fixtures/")


if __name__ == "__main__":
    unittest.main()
