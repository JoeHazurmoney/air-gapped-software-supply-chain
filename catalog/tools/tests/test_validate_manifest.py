"""Tests for validate_manifest.py (story P1-F1-S4). Run: python -m unittest discover -s catalog/tools/tests"""
import copy
import os
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
CATALOG_DIR = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import validate_manifest as vm  # noqa: E402

# The seed manifest lives under lab/, which is absent where catalog/ is copied on its own.
REAL_CATALOG = os.path.join(CATALOG_DIR, "entries")
SEED = os.path.join(os.path.dirname(CATALOG_DIR), "lab", "seed", "manifests", "target-a.yaml")
D = "sha256:" + "a" * 64

CATALOG = {
    "base": {"id": "base", "ecosystem": "rpm", "source": {"packages": [
        "nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64", "gitlab-runner-19.6.0-1.x86_64"]}},
    "app": {"id": "app", "ecosystem": "rpm", "requires": ["base"], "source": {"packages": ["app-1.2.3-4.x86_64"]}},
    "repo": {"id": "repo", "ecosystem": "rpm", "source": {"repo": "baseos", "whole_repo": True}},
    "image": {"id": "image", "ecosystem": "oci", "source": {"images": [f"docker.io/gitlab/gitlab-runner:v19.6.0@{D}"]}},
    "tool": {"id": "tool", "ecosystem": "raw", "source": {"url": "https://example.com/rel/v1.57.2/tool_1.57.2_linux.tar.gz"}},
    "ocp": {"id": "ocp", "ecosystem": "ocp", "source": {
        "release": {"channel": "stable-4.22", "version": "4.22.22"},
        "operators": {
            "catalog": f"registry.redhat.io/redhat/redhat-operator-index:v4.22@{D}",
            "packages": [{"name": "x", "channel": "stable", "version": "1.3.6"}]}}},
}
GOOD = {
    "system": "sys-a", "owner": "team-a",
    "entries": [{"catalog": "base", "channel": {}}, {"catalog": "app", "channel": {"arch": "x86_64"}}],
}


class ManifestTest(unittest.TestCase):
    def run_manifest(self, manifest, commented=(), name="sys-a.yaml", text=None):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text if text is not None else yaml.safe_dump(manifest, sort_keys=False))
            findings, _ = vm.validate_manifest(path, CATALOG, set(commented), vm.make_validator())
            return findings

    def codes(self, findings):
        return sorted({f.code for f in findings})

    def with_entries(self, *entries):
        m = copy.deepcopy(GOOD)
        m["entries"] = list(entries)
        return m

    def pin(self, cid, value):
        return self.run_manifest(self.with_entries({"catalog": cid, "pinned": value}))

    # --- real files
    @unittest.skipUnless(os.path.exists(SEED), "lab/seed is not present (catalog/ copied on its own)")
    def test_seed_manifest_passes_against_real_catalog(self):
        self.assertEqual(vm.main(["--catalog", REAL_CATALOG, SEED]), 0)

    def test_good_manifest(self):
        self.assertEqual(self.run_manifest(GOOD), [])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            cat = os.path.join(d, "entries")
            os.mkdir(cat)
            for cid, entry in CATALOG.items():
                with open(os.path.join(cat, f"{cid}.yaml"), "w", encoding="utf-8") as f:
                    yaml.safe_dump(entry, f)
            with open(os.path.join(cat, "big.yaml"), "w", encoding="utf-8") as f:
                f.write("# id: big\n")
            path = os.path.join(d, "sys-a.yaml")
            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(GOOD, f)
            self.assertEqual(vm.main(["--catalog", cat, path]), 0)
            bad = self.with_entries({"catalog": "big", "channel": {}})
            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(bad, f)
            self.assertEqual(vm.main(["--catalog", cat, path]), 1)

    # --- error codes
    def test_schema_error(self):
        m = copy.deepcopy(GOOD)
        m.pop("owner")
        self.assertEqual(self.codes(self.run_manifest(m)), ["SCHEMA"])

    def test_not_a_mapping(self):
        self.assertEqual(self.codes(self.run_manifest(None, text="- a\n- b\n")), ["SCHEMA"])

    def test_system_filename(self):
        self.assertEqual(self.codes(self.run_manifest(GOOD, name="other.yaml")), ["SYSTEM_FILENAME"])

    def test_duplicate_entry(self):
        f = self.run_manifest(self.with_entries({"catalog": "base", "channel": {}}, {"catalog": "base", "channel": {}}))
        self.assertEqual(self.codes(f), ["DUPLICATE_ENTRY"])

    def test_unknown_id(self):
        f = self.run_manifest(self.with_entries({"catalog": "nope", "channel": {}}))
        self.assertEqual(self.codes(f), ["UNKNOWN_ID"])
        self.assertNotIn("commented out", f[0].message)

    def test_unknown_id_commented_out(self):
        f = self.run_manifest(self.with_entries({"catalog": "big", "channel": {}}), commented=["big"])
        self.assertEqual(self.codes(f), ["UNKNOWN_ID"])
        self.assertIn("commented out in the catalog", f[0].message)

    def test_missing_requires(self):
        f = self.run_manifest(self.with_entries({"catalog": "app", "channel": {}}))
        self.assertEqual(self.codes(f), ["MISSING_REQUIRES"])
        self.assertIn("base", f[0].message)
        self.assertIn("app", f[0].message)

    def test_pinned_not_in_catalog(self):
        f = self.pin("base", "9.9.9")
        self.assertEqual(self.codes(f), ["PINNED_NOT_IN_CATALOG"])
        self.assertIn("19.6.0", f[0].message)

    def test_whole_repo_with_channel_passes(self):
        self.assertEqual(self.run_manifest(self.with_entries({"catalog": "repo", "channel": {}})), [])

    def test_whole_repo_pinned_fails_with_its_own_code(self):
        f = self.pin("repo", "1.0")
        self.assertEqual([x.code for x in f], ["PINNED_WHOLE_REPO"])
        self.assertEqual(f[0].message, "'repo' is a whole-repo entry; it carries no version to pin. List it with channel.")

    # --- pinned matching
    def test_pinned_oci_tag_and_digest(self):
        self.assertEqual(self.pin("image", "v19.6.0"), [])
        self.assertEqual(self.pin("image", D), [])
        self.assertEqual(self.codes(self.pin("image", "19.6.0")), ["PINNED_NOT_IN_CATALOG"])

    def test_pinned_rpm_version_and_release(self):
        self.assertEqual(self.pin("base", "19.6.0"), [])
        self.assertEqual(self.pin("base", "19.6.0-1"), [])
        self.assertEqual(self.pin("base", "1.26.3"), [])  # epoch removed
        self.assertEqual(self.pin("base", "1.26.3-16.el10_3.3.alma.1"), [])
        self.assertEqual(self.codes(self.pin("base", "19.6")), ["PINNED_NOT_IN_CATALOG"])

    def test_pinned_raw_with_and_without_v(self):
        for p in ("1.57.2", "v1.57.2"):
            self.assertEqual(self.pin("tool", p), [], p)
        self.assertEqual(self.codes(self.pin("tool", "1.57.3")), ["PINNED_NOT_IN_CATALOG"])

    def test_pinned_ocp_versions(self):
        for p in ("4.22.22", "v4.22.22", "1.3.6"):
            self.assertEqual(self.pin("ocp", p), [], p)
        self.assertEqual(self.codes(self.pin("ocp", "4.22.1")), ["PINNED_NOT_IN_CATALOG"])

    def test_pinned_ocp_index_digest(self):
        self.assertEqual(self.pin("ocp", D), [])

    def test_pinned_ocp_index_digest_miss(self):
        other = "sha256:" + "b" * 64
        f = self.pin("ocp", other)
        self.assertEqual(self.codes(f), ["PINNED_NOT_IN_CATALOG"])
        self.assertIn(D, f[0].message)

    def test_pinned_ocp_digest_needs_prefix(self):
        self.assertEqual(self.codes(self.pin("ocp", "a" * 64)), ["PINNED_NOT_IN_CATALOG"])

    def test_ocp_without_operator_catalog(self):
        entry = {"ecosystem": "ocp", "source": {"release": {"channel": "stable-4.22", "version": "4.22.22"}}}
        self.assertEqual(vm.carried(entry), ["4.22.22"])

    def test_ocp_catalog_without_digest(self):
        entry = {"ecosystem": "ocp", "source": {"operators": {
            "catalog": "registry.redhat.io/redhat/redhat-operator-index:v4.22"}}}
        self.assertFalse([c for c in vm.carried(entry) if c.startswith("sha256:")])

    def test_parse_nevra(self):
        self.assertEqual(vm.parse_nevra("gitlab-runner-19.6.0-1.x86_64"), ("19.6.0", "1"))
        self.assertEqual(vm.parse_nevra("nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64"), ("1.26.3", "16.el10_3.3.alma.1"))

    # --- channel / pinned shape
    def test_empty_channel_allowed(self):
        self.assertEqual(self.run_manifest(self.with_entries({"catalog": "base", "channel": {}})), [])

    def test_both_channel_and_pinned(self):
        f = self.run_manifest(self.with_entries({"catalog": "base", "channel": {}, "pinned": "19.6.0"}))
        self.assertIn("SCHEMA", self.codes(f))

    def test_neither_channel_nor_pinned(self):
        f = self.run_manifest(self.with_entries({"catalog": "base"}))
        self.assertIn("SCHEMA", self.codes(f))


if __name__ == "__main__":
    unittest.main()
