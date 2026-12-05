"""Tests for bin/evidence.py and the evidence part of the acquisition record schema (issue #57).

    python3 -m unittest discover -s tests -v       # in the acquire project

Needs catalog/schema/acquisition-record.schema.json and jsonschema (both are in the job image).
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import evidence as ev  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
# The schema sits beside this folder only in the GitHub repo. In the GitLab acquire project it
# doesn't, so the schema tests skip there, as test_acquire_oci.py's do. Loading it unconditionally
# failed the whole unit-tests job on dmz-git01 (acquire pipeline 218, 2026-11-26).
VALIDATOR = None
if os.path.exists(SCHEMA):
    with open(SCHEMA, encoding="utf-8") as fh:
        VALIDATOR = jsonschema.Draft202012Validator(json.load(fh))

COMMIT = "0123456789abcdef0123456789abcdef01234567"
PARENT = {"ecosystem": "oci", "product_id": "app", "catalog_commit": COMMIT,
          "job": {"pipeline_id": 5, "job_id": 6}}
NAME = "app--0123456789abcdef"
VERIFICATION = {"method": "https", "result": "https-only"}
TOOL = {"name": "skopeo", "version": "1.20.0"}


def make(role, parent=PARENT, data=b"some bytes"):
    return ev.evidence_record(parent, role, NAME, data, "docker://q/a@sha256:" + "a" * 64, VERIFICATION, TOOL)


def errors(rec):
    if VALIDATOR is None:
        raise unittest.SkipTest("the acquisition record schema is not beside this folder")
    return [e.message for e in VALIDATOR.iter_errors(rec)]


class EvidenceSchemaTest(unittest.TestCase):
    def test_every_role_validates(self):
        for role in ev.ROLES:
            self.assertEqual(errors(make(role)), [], role)

    def test_rpm_evidence_validates(self):
        rec = make("gpg-key", dict(PARENT, ecosystem="rpm"))
        self.assertEqual(rec["evidence_for"], "rpm")
        self.assertEqual(errors(rec), [])

    def test_evidence_needs_a_role(self):
        rec = make("cosign-key")
        del rec["evidence_role"]
        self.assertNotEqual(errors(rec), [])

    def test_evidence_needs_evidence_for_and_size(self):
        for key in ("evidence_for", "size_bytes"):
            rec = make("cosign-key")
            del rec[key]
            self.assertNotEqual(errors(rec), [], key)

    def test_unknown_role_fails(self):
        self.assertNotEqual(errors(dict(make("cosign-key"), evidence_role="other")), [])

    def test_evidence_is_for_oci_or_rpm_only(self):
        for eco in ("catalog", "raw", "ocp", "feed", "evidence"):
            self.assertNotEqual(errors(dict(make("cosign-key"), evidence_for=eco)), [], eco)

    def test_drop_path_prefixes(self):
        rec = make("cosign-key")
        self.assertTrue(rec["drop_path"].startswith("evidence/"))
        self.assertEqual(errors(rec), [])
        # content/ and records/ stay allowed for the other kinds of record.
        for path in ("content/raw/app/f.tgz", "records/raw/app.json"):
            other = dict(rec, ecosystem="raw", drop_path=path)
            for key in ("evidence_for", "evidence_role"):
                del other[key]
            self.assertEqual(errors(other), [], path)
        # ...but an evidence record may only point under evidence/.
        self.assertNotEqual(errors(dict(rec, drop_path="content/oci/app--0123456789abcdef/cosign.pub")), [])
        self.assertNotEqual(errors(dict(rec, drop_path="elsewhere/x")), [])


class OtherRecordsTest(unittest.TestCase):
    """The other kinds of record must not carry evidence fields or an evidence/ path."""

    def records(self):
        h = "sha256:" + "a" * 64
        base = {"schema_version": 1, "product_id": "app", "source_url": "https://example.com/x",
                "acquired_at": "2026-11-24T00:00:00Z", "digest": h, "catalog_commit": COMMIT,
                "verification": VERIFICATION, "tool": TOOL, "size_bytes": 1}
        yield dict(base, ecosystem="raw", drop_path="content/raw/app/f")
        yield dict(base, ecosystem="oci", drop_path="content/oci/app--0123456789abcdef", media_type="x",
                   content=[{"digest": h, "platform": "linux/amd64", "size_bytes": 1}])
        yield dict(base, ecosystem="rpm", drop_path="content/rpm/app/p.rpm", nevra="a-1-1.x86_64",
                   repo_metadata={"revision": "1", "repomd_sha256": h, "signature": "unsigned"})
        yield dict(base, ecosystem="ocp", drop_path="content/ocp/app",
                   content=[{"digest": h, "image": "q/a@" + h}],
                   archives=[{"name": "m.tar", "sha256": "a" * 64, "size_bytes": 1}])

    def test_baselines_validate(self):
        for rec in self.records():
            self.assertEqual(errors(rec), [], rec["ecosystem"])

    def test_evidence_fields_and_path_are_refused(self):
        for rec in self.records():
            eco = rec["ecosystem"]
            self.assertNotEqual(errors(dict(rec, evidence_for="oci")), [], eco)
            self.assertNotEqual(errors(dict(rec, evidence_role="cosign-key")), [], eco)
            self.assertNotEqual(errors(dict(rec, drop_path="evidence/oci/app--0123456789abcdef/cosign.pub")), [], eco)


class EvidenceModuleTest(unittest.TestCase):
    def test_roles_and_files(self):
        self.assertEqual(ev.ROLES, ("index-manifest", "cosign-key", "cosign-signature", "gpg-key",
                                    "gpg-metadata-key"))
        self.assertEqual(ev.FILES, {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
                                    "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc",
                                    "gpg-metadata-key": "gpg-metadata-key.asc"})

    def test_evidence_record_fields(self):
        data = b"-----BEGIN PUBLIC KEY-----"
        rec = make("cosign-key", data=data)
        self.assertEqual(rec["digest"], "sha256:" + hashlib.sha256(data).hexdigest())
        self.assertEqual(rec["size_bytes"], len(data))
        self.assertEqual(rec["drop_path"], "evidence/oci/app--0123456789abcdef/cosign.pub")
        self.assertEqual((rec["ecosystem"], rec["evidence_for"], rec["evidence_role"]),
                         ("evidence", "oci", "cosign-key"))
        self.assertEqual((rec["product_id"], rec["catalog_commit"], rec["job"]), ("app", COMMIT, PARENT["job"]))
        self.assertEqual((rec["verification"], rec["tool"]), (VERIFICATION, TOOL))
        self.assertRegex(rec["acquired_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(rec["schema_version"], 1)

    def test_job_is_optional(self):
        parent = {k: v for k, v in PARENT.items() if k != "job"}
        self.assertNotIn("job", make("cosign-key", parent))

    def test_parent_must_be_oci_or_rpm(self):
        for eco in ("raw", "ocp", "catalog", "feed"):
            with self.assertRaises(ValueError):
                make("cosign-key", dict(PARENT, ecosystem=eco))

    def test_unknown_role_is_refused(self):
        with self.assertRaises(ValueError):
            make("nope")

    def test_place_writes_file_and_record(self):
        rec = make("cosign-key", data=b"key")
        with tempfile.TemporaryDirectory() as d:
            ev.place(d, rec, b"key", NAME + "--cosign-key.json")
            with open(os.path.join(d, "evidence", "oci", NAME, "cosign.pub"), "rb") as f:
                self.assertEqual(f.read(), b"key")
            with open(os.path.join(d, "records", "oci", NAME + "--cosign-key.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f), rec)


if __name__ == "__main__":
    unittest.main()
