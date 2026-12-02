"""Tests for the acquisition record schema (story P1-F2-S6). Run: python -m unittest discover -s catalog/tools/tests"""
import copy
import json
import os
import unittest

import jsonschema

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           "schema", "acquisition-record.schema.json")
with open(SCHEMA_PATH, encoding="utf-8") as fh:
    SCHEMA = json.load(fh)

H1 = "sha256:" + "a" * 64
H2 = "sha256:" + "b" * 64
H3 = "sha256:" + "c" * 64

OCP = {
    "schema_version": 1,
    "product_id": "ocp-operators",
    "ecosystem": "ocp",
    "source_url": "docker://registry.redhat.io/redhat/redhat-operator-index:v4.22@" + H1,
    "acquired_at": "2026-11-24T12:00:00Z",
    "digest": H1,
    "drop_path": "content/ocp/ocp-operators",
    "size_bytes": 1234,
    "verification": {"method": "digest", "result": "unsigned-digest-pinned"},
    "tool": {"name": "oc-mirror", "version": "4.22.22"},
    "catalog_commit": "0" * 40,
    "archives": [
        {"name": "mirror_000001.tar", "sha256": "d" * 64, "size_bytes": 1000},
        {"name": "mirror_000002.tar", "sha256": "e" * 64, "size_bytes": 234},
    ],
    "content": [
        {"image": "registry.redhat.io/redhat/redhat-operator-index@" + H1, "digest": H1},
        {"image": "registry.access.redhat.com/ubi10/ubi-minimal@" + H2, "digest": H2},
    ],
}

OCI = {
    "schema_version": 1,
    "product_id": "alpine",
    "ecosystem": "oci",
    "source_url": "docker://registry.example.com/alpine@" + H1,
    "acquired_at": "2026-11-24T12:00:00Z",
    "digest": H1,
    "media_type": "application/vnd.oci.image.index.v1+json",
    "size_bytes": 99,
    "verification": {"method": "digest", "result": "unsigned-digest-pinned"},
    "tool": {"name": "skopeo", "version": "1.20.0"},
    "catalog_commit": "0" * 40,
    "content": [{"platform": "linux/amd64", "digest": H3, "size_bytes": 99}],
}

CAT = {
    "schema_version": 1,
    "product_id": "dmz-catalog",
    "ecosystem": "catalog",
    "source_url": "https://dmz-git01.lab.example/supply-chain/catalog.git",
    "acquired_at": "2026-11-24T12:00:00Z",
    "digest": H1,
    "size_bytes": 131072,
    "drop_path": "content/catalog/dmz-catalog-0123456789ab.bundle",
    "verification": {"method": "git-bundle", "result": "verified", "tool": {"name": "git", "version": "2.52.0"}},
    "tool": {"name": "git", "version": "2.52.0"},
    "catalog_commit": "0123456789ab" + "0" * 28,
}

RPM = {
    "schema_version": 1,
    "product_id": "gitlab-runner-rpm",
    "ecosystem": "rpm",
    "source_url": "https://packages.gitlab.com/runner/gitlab-runner/el/10/x86_64/repodata/repomd.xml",
    "acquired_at": "2026-11-27T12:00:00Z",
    "digest": H1,
    "size_bytes": 4096,
    "drop_path": "content/rpm/p/repomd.xml",
    "metadata_type": "repomd",
    "verification": {"method": "repo-metadata", "result": "verified", "checked_against": "repomd.xml"},
    "tool": {"name": "acquire_rpm", "version": "1"},
    "catalog_commit": "0" * 40,
    "repo_metadata": {"revision": "1", "repomd_sha256": H1, "signature": "pinned-metadata-key"},
}

EVIDENCE = {
    "schema_version": 1,
    "product_id": "gitlab-runner-rpm",
    "ecosystem": "evidence",
    "evidence_for": "rpm",
    "evidence_role": "gpg-metadata-key",
    "source_url": "https://example.com/metadata-key.asc",
    "acquired_at": "2026-11-27T12:00:00Z",
    "digest": H1,
    "size_bytes": 1700,
    "drop_path": "evidence/rpm/p/gpg-metadata-key.asc",
    "verification": {"method": "https", "result": "https-only"},
    "tool": {"name": "acquire_rpm", "version": "1"},
    "catalog_commit": "0" * 40,
}


def errors(record):
    return list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(record))


class RecordSchemaTests(unittest.TestCase):
    def test_ocp_record_valid(self):
        self.assertEqual(errors(OCP), [])

    def test_oci_record_valid(self):
        self.assertEqual(errors(OCI), [])

    def test_ocp_item_needs_image(self):
        r = copy.deepcopy(OCP)
        r["content"].append({"digest": H3})
        self.assertTrue(errors(r))

    def test_ocp_needs_content(self):
        r = copy.deepcopy(OCP)
        del r["content"]
        self.assertTrue(errors(r))

    def test_ocp_needs_size_and_tool(self):
        for field in ("size_bytes", "tool"):
            r = copy.deepcopy(OCP)
            del r[field]
            self.assertTrue(errors(r), field)

    def test_ocp_needs_archives(self):
        r = copy.deepcopy(OCP)
        del r["archives"]
        self.assertTrue(errors(r))
        r["archives"] = []
        self.assertTrue(errors(r))

    def test_ocp_archive_item_is_strict(self):
        bad = [
            {"name": "mirror_000001.tar", "sha256": "d" * 64},                        # no size
            {"name": "mirror_000001.tar", "size_bytes": 1},                           # no hash
            {"sha256": "d" * 64, "size_bytes": 1},                                    # no name
            {"name": "mirror_000001.tar", "sha256": "D" * 64, "size_bytes": 1},       # upper case
            {"name": "mirror_000001.tar", "sha256": "d" * 63, "size_bytes": 1},       # short
            {"name": "mirror_000001.tar", "sha256": "sha256:" + "d" * 64, "size_bytes": 1},
            {"name": "mirror_000001.tar", "sha256": "d" * 64, "size_bytes": -1},
            {"name": "mirror_000001.tar", "sha256": "d" * 64, "size_bytes": 1.5},
            {"name": "sub/mirror_000001.tar", "sha256": "d" * 64, "size_bytes": 1},   # a slash
            {"name": "..", "sha256": "d" * 64, "size_bytes": 1},
            {"name": "", "sha256": "d" * 64, "size_bytes": 1},
            {"name": "mirror_000001.tar", "sha256": "d" * 64, "size_bytes": 1, "extra": 1},
        ]
        for item in bad:
            r = copy.deepcopy(OCP)
            r["archives"] = [item]
            self.assertTrue(errors(r), item)

    def test_ocp_archive_size_zero_is_allowed(self):
        r = copy.deepcopy(OCP)
        r["archives"][0]["size_bytes"] = 0
        self.assertEqual(errors(r), [])

    def test_ocp_archive_names_are_not_repeated(self):
        r = copy.deepcopy(OCP)
        r["archives"] = [r["archives"][0], dict(r["archives"][0])]
        self.assertTrue(errors(r))

    def test_oci_item_still_needs_platform(self):
        r = copy.deepcopy(OCI)
        r["content"] = [{"image": "registry.example.com/alpine@" + H3, "digest": H3, "size_bytes": 99}]
        self.assertTrue(errors(r))

    def test_oci_item_still_needs_size(self):
        r = copy.deepcopy(OCI)
        r["content"] = [{"platform": "linux/amd64", "digest": H3}]
        self.assertTrue(errors(r))

    def test_pinned_metadata_key_signature_is_valid(self):
        self.assertEqual(errors(RPM), [])

    def test_unknown_signature_still_fails(self):
        r = copy.deepcopy(RPM)
        r["repo_metadata"]["signature"] = "some-other-key"
        self.assertTrue(errors(r))

    def test_gpg_metadata_key_evidence_is_valid(self):
        self.assertEqual(errors(EVIDENCE), [])

    def test_catalog_record_valid(self):
        self.assertEqual(errors(CAT), [])

    def test_catalog_record_is_strict(self):
        def edit(fn):
            r = copy.deepcopy(CAT)
            fn(r)
            return r
        bad = {
            "product_id": edit(lambda r: r.update(product_id="other-catalog")),
            "drop_path pattern": edit(lambda r: r.update(drop_path="content/catalog/dmz-catalog-XYZ.bundle")),
            "drop_path folder": edit(lambda r: r.update(drop_path="content/raw/dmz-catalog-0123456789ab.bundle")),
            "no size_bytes": edit(lambda r: r.pop("size_bytes")),
            "no tool": edit(lambda r: r.pop("tool")),
            "no drop_path": edit(lambda r: r.pop("drop_path")),
            "method sha256": edit(lambda r: r["verification"].update(method="sha256")),
            "result https-only": edit(lambda r: r["verification"].update(result="https-only")),
            "no verification.tool": edit(lambda r: r["verification"].pop("tool")),
        }
        for name, record in bad.items():
            with self.subTest(name):
                self.assertTrue(errors(record))

    def test_git_bundle_only_for_catalog(self):
        r = copy.deepcopy(OCI)
        r["verification"] = {"method": "git-bundle", "result": "verified", "tool": {"name": "git", "version": "2.52.0"}}
        self.assertTrue(errors(r))


if __name__ == "__main__":
    unittest.main()
