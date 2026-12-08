"""Tests for validate_catalog.py (story P1-F1-S1). Run: python -m unittest discover -s catalog/tools/tests"""
import contextlib
import copy
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

import jsonschema
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import validate_catalog as vc  # noqa: E402

HERE_DIR = os.path.dirname(os.path.abspath(__file__))
D = "sha256:" + "a" * 64
TODAY = datetime.date(2026, 11, 21)

VALID = {
    "almalinux-10-appstream": {
        "id": "almalinux-10-appstream",
        "description": "AlmaLinux 10 AppStream, representative subset",
        "ecosystem": "rpm",
        "license": "LicenseRef-per-package",
        "support_end": "2035-05-31",
        "owner": "supply-chain",
        "source": {
            "repo_url": "https://repo.almalinux.org/almalinux/10.3/AppStream/x86_64/os/",
            "packages": ["nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64", "nginx-filesystem-2:1.26.3-16.el10_3.3.alma.1.noarch"],
            "advisories": ["ALSA-2026:100744"],
        },
        "verification": {"method": "gpg", "gpg_fingerprint": "A" * 40,
                         "gpg_key_url": "https://repo.almalinux.org/almalinux/RPM-GPG-KEY-AlmaLinux-10"},
    },
    "gitlab-runner-rpm": {
        "id": "gitlab-runner-rpm",
        "description": "GitLab Runner RPM",
        "ecosystem": "rpm",
        "license": "MIT",
        "support_end": "2027-05-21",
        "owner": "supply-chain",
        "source": {
            "repo_url": "https://packages.gitlab.com/runner/gitlab-runner/el/10/x86_64/",
            "major_only_reason": "packages.gitlab.com publishes per major EL release only",
            "packages": ["gitlab-runner-19.6.0-1.x86_64"],
        },
        "verification": {"method": "gpg", "gpg_fingerprint": "B" * 40,
                         "gpg_key_url": "https://packages.gitlab.com/runner/gitlab-runner/gpgkey"},
    },
    "gitlab-runner-image": {
        "id": "gitlab-runner-image",
        "description": "GitLab Runner container image",
        "ecosystem": "oci",
        "license": "MIT",
        "support_end": "2027-05-21",
        "owner": "supply-chain",
        "source": {"images": [f"docker.io/gitlab/gitlab-runner:v19.6.0@{D}"], "platforms": ["linux/amd64"]},
        "verification": {"method": "digest", "description": "no vendor signature; pinned by digest"},
    },
    "syft": {
        "id": "syft",
        "description": "Syft SBOM generator, release tarball",
        "ecosystem": "raw",
        "license": "Apache-2.0",
        "support_end": "2027-11-21",
        "owner": "supply-chain",
        "source": {"url": "https://github.com/anchore/syft/releases/download/v1.57.2/syft_1.57.2_linux_amd64.tar.gz"},
        "verification": {"method": "sha256", "sha256": "c" * 64},
    },
    "clamav-db": {
        "id": "clamav-db",
        "description": "ClamAV signature databases",
        "ecosystem": "raw",
        "license": "GPL-2.0-only",
        "support_end": "2030-01-01",
        "owner": "supply-chain",
        "source": {"feed": "clamav-cvd", "files": ["main.cvd", "daily.cvd", "bytecode.cvd"], "tool": "cvdupdate",
                   "feed_reason": "signature databases change daily; CVD files are signed by Cisco Talos"},
        "verification": {"method": "vendor-signature", "description": "CVD digital signature checked by sigtool"},
    },
    "grype-db": {
        "id": "grype-db",
        "description": "Grype vulnerability database",
        "ecosystem": "raw",
        "license": "LicenseRef-Anchore-Vulnerability-Data",
        "support_end": "2027-05-21",
        "owner": "supply-chain",
        "source": {"feed": "grype-db-v6", "listing_url": "https://grype.anchore.io/databases/v6/latest.json", "tool": "grype listing",
                   "feed_reason": "rebuilt daily at a new name; the vendor's listing names it"},
        "verification": {"method": "listing", "description": "sha256 from the vendor's unsigned listing"},
    },
    "ocp-operators": {
        "id": "ocp-operators",
        "description": "OpenShift 4.22 operators for target A",
        "ecosystem": "ocp",
        "license": "Commercial",
        "support_end": "2028-05-01",
        "owner": "openshift-platform",
        "source": {
            "oc_mirror_version": "4.22.22",
            "operators": {
                "catalog": f"registry.redhat.io/redhat/redhat-operator-index:v4.22@{D}",
                "packages": [{"name": "file-integrity-operator", "channel": "stable", "version": "1.3.6"}],
            },
            "additional_images": [f"registry.redhat.io/ubi10/ubi-minimal:10.1@{D}"],
        },
        "verification": {"method": "digest"},
    },
}


class CatalogTest(unittest.TestCase):
    def run_catalog(self, entries, extra_files=None):
        with tempfile.TemporaryDirectory() as d:
            for name, data in entries.items():
                with open(os.path.join(d, f"{name}.yaml"), "w", encoding="utf-8") as f:
                    yaml.safe_dump(data, f, sort_keys=False)
            for name, text in (extra_files or {}).items():
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            return vc.validate(d, TODAY)

    def codes(self, findings, level="error"):
        return sorted({f.code for f in findings if f.level == level})

    def mutate(self, name, fn):
        entries = copy.deepcopy(VALID)
        fn(entries[name])
        return self.run_catalog(entries)

    # --- valid catalog
    def test_valid_catalog_has_no_findings(self):
        findings, active, commented = self.run_catalog(VALID, {"ocp-release.yaml": "# id: ocp-release\n# off: ~15 GiB\n"})
        self.assertEqual(findings, [])
        self.assertEqual(active, len(VALID))
        self.assertEqual(commented, ["ocp-release.yaml"])

    # --- P2-F9-S1 R2: the digests setting and long fingerprints
    SHIPPED_DIGESTS = os.path.join(os.path.dirname(os.path.dirname(HERE_DIR)), "digests.yaml")

    def write_entries(self, root):
        entries_dir = os.path.join(root, "entries")
        os.makedirs(entries_dir)
        for name, data in VALID.items():
            with open(os.path.join(entries_dir, name + ".yaml"), "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, sort_keys=False)
        return entries_dir

    def test_shipped_digests_yaml_passes(self):
        with tempfile.TemporaryDirectory() as d:
            findings, _, _ = vc.validate(self.write_entries(d), TODAY, digests_path=self.SHIPPED_DIGESTS)
        self.assertEqual(findings, [])

    def test_unsupported_extra_digest_fails(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "digests.yaml")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("extra_digests: [md5]\n")
            findings, _, _ = vc.validate(self.write_entries(d), TODAY, digests_path=bad)
        self.assertEqual(self.codes(findings), ["DIGEST_UNSUPPORTED"])

    def test_main_reads_digests_yaml_beside_entries(self):
        with tempfile.TemporaryDirectory() as d:
            entries_dir = self.write_entries(d)
            with open(os.path.join(d, "digests.yaml"), "w", encoding="utf-8") as fh:
                fh.write("extra_digests: [md5]\n")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = vc.main([entries_dir, "--today", "2026-11-21"])
        self.assertEqual(rc, 1)
        self.assertIn("DIGEST_UNSUPPORTED", out.getvalue())

    def test_64_hex_fingerprints_pass(self):
        def longer(e):
            e["verification"]["gpg_fingerprint"] = "A" * 64
            e["verification"]["metadata_gpg_fingerprint"] = "B" * 64
            e["verification"]["metadata_gpg_key_url"] = "https://repo.almalinux.org/key2"
        f, _, _ = self.mutate("almalinux-10-appstream", longer)
        self.assertEqual(f, [])

    def test_bad_fingerprint_length_fails(self):
        for n in (39, 41, 63):
            f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e["verification"].update(gpg_fingerprint="A" * n))
            self.assertEqual(self.codes(f), ["SCHEMA"], n)

    # --- AC1: schema
    def test_missing_required_field(self):
        f, _, _ = self.mutate("syft", lambda e: e.pop("owner"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_unknown_ecosystem(self):
        f, _, _ = self.mutate("syft", lambda e: e.update(ecosystem="msi"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_bad_license(self):
        f, _, _ = self.mutate("syft", lambda e: e.update(license="some license"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_rpm_package_must_be_exact_build(self):
        f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e["source"].update(packages=["nginx"]))
        self.assertIn("SCHEMA", self.codes(f))

    def test_wrong_method_for_ecosystem(self):
        f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e.update(verification={"method": "sha256", "sha256": "c" * 64}))
        self.assertIn("SCHEMA", self.codes(f))

    def test_reserved_entry_id(self):
        entries = {"dmz-catalog": copy.deepcopy(VALID["syft"])}
        entries["dmz-catalog"]["id"] = "dmz-catalog"
        findings, _, _ = self.run_catalog(entries)
        self.assertIn("SCHEMA", self.codes(findings))

    # --- AC2: duplicate id
    def test_duplicate_id(self):
        entries = copy.deepcopy(VALID)
        entries["syft-copy"] = copy.deepcopy(VALID["syft"])
        findings, _, _ = self.run_catalog(entries)
        self.assertIn("DUPLICATE_ID", self.codes(findings))

    def test_id_must_match_filename(self):
        entries = {"other-name": copy.deepcopy(VALID["syft"])}
        findings, _, _ = self.run_catalog(entries)
        self.assertIn("ID_FILENAME", self.codes(findings))

    # --- AC2: floating sources
    def test_image_without_digest(self):
        f, _, _ = self.mutate("gitlab-runner-image", lambda e: e["source"].update(images=["docker.io/gitlab/gitlab-runner:v19.6.0"]))
        self.assertIn("FLOATING", self.codes(f))

    def test_latest_tag_even_with_digest(self):
        f, _, _ = self.mutate("gitlab-runner-image", lambda e: e["source"].update(images=[f"docker.io/gitlab/gitlab-runner:latest@{D}"]))
        self.assertIn("FLOATING", self.codes(f))

    def test_raw_url_with_latest_segment(self):
        f, _, _ = self.mutate("syft", lambda e: e["source"].update(url="https://github.com/anchore/syft/releases/latest/download/syft_linux_amd64.tar.gz"))
        self.assertIn("FLOATING", self.codes(f))

    def test_raw_url_without_version(self):
        f, _, _ = self.mutate("syft", lambda e: e["source"].update(url="https://example.com/downloads/tool-linux-amd64.tar.gz"))
        self.assertIn("FLOATING", self.codes(f))

    # --- raw URLs with no version, and scan exceptions (P1-F1-S9)
    SNORT_URL = "https://www.snort.org/downloads/community/snort3-community-rules.tar.gz"

    def snort(self, e, reason=True, **source_more):
        e["source"].update(url=self.SNORT_URL, **source_more)
        if reason:
            e["source"]["latest_url_reason"] = "Talos publishes one rules file at a fixed address"

    def test_unversioned_raw_url_needs_a_reason(self):
        f, _, _ = self.mutate("syft", lambda e: self.snort(e, reason=False))
        self.assertEqual(self.codes(f), ["FLOATING"])
        f, _, _ = self.mutate("syft", self.snort)
        self.assertEqual(f, [])

    def test_floating_word_still_fails_with_a_reason(self):
        f, _, _ = self.mutate("syft", lambda e: (self.snort(e), e["source"].update(
            url="https://example.com/rules/latest/file.tar.gz")))
        self.assertEqual(self.codes(f), ["FLOATING"])

    def test_latest_url_reason_needs_url(self):
        def feed(e):
            e["source"]["latest_url_reason"] = "this is not a url entry at all"
        entries = copy.deepcopy(VALID)
        feed(entries["clamav-db"])
        f, _, _ = self.run_catalog(entries)
        self.assertIn("SCHEMA", self.codes(f))

    def test_short_latest_url_reason_is_schema(self):
        f, _, _ = self.mutate("syft", lambda e: (self.snort(e), e["source"].update(latest_url_reason="too short")))
        self.assertIn("SCHEMA", self.codes(f))

    def test_md5_list_url_must_be_https(self):
        f, _, _ = self.mutate("syft", lambda e: self.snort(e, md5_list_url="http://www.snort.org/downloads/md5s"))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("syft", lambda e: self.snort(e, md5_list_url="https://www.snort.org/downloads/md5s"))
        self.assertEqual(f, [])

    def test_md5_list_url_needs_url(self):
        entries = copy.deepcopy(VALID)
        entries["clamav-db"]["source"]["md5_list_url"] = "https://www.snort.org/downloads/md5s"
        f, _, _ = self.run_catalog(entries)
        self.assertIn("SCHEMA", self.codes(f))

    REASON = "A known false positive in the rules file"

    def with_exceptions(self, items):
        return self.mutate("syft", lambda e: e.update(scan_exceptions=items))

    def test_scan_exception_refuses_limits_encrypted_and_eicar(self):
        for name in ("Heuristics.Limits.Exceeded.MaxFileSize", "Heuristics.Encrypted.Zip",
                     "Eicar-Test-Signature", "Win.Test.EICAR_HDB-1"):
            f, _, _ = self.with_exceptions([{"signature": name, "reason": self.REASON}])
            self.assertEqual([x.code for x in f], ["SCAN_EXCEPTION"], name)

    def test_scan_exception_refuses_duplicates(self):
        item = {"signature": "Html.Trojan.Blackhole-65", "reason": self.REASON}
        f, _, _ = self.with_exceptions([item, dict(item)])
        self.assertEqual([x.code for x in f], ["SCAN_EXCEPTION"])

    def test_scan_exception_short_reason_is_schema(self):
        f, _, _ = self.with_exceptions([{"signature": "Html.Trojan.Blackhole-65", "reason": "too short"}])
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_eleven_scan_exceptions_is_schema(self):
        items = [{"signature": f"Html.Trojan.Test-{i}", "reason": self.REASON} for i in range(11)]
        f, _, _ = self.with_exceptions(items)
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_wildcard_signature_is_schema(self):
        f, _, _ = self.with_exceptions([{"signature": "Html.Trojan.*", "reason": self.REASON}])
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_good_scan_exception_passes(self):
        f, _, _ = self.with_exceptions([{"signature": "Html.Trojan.Blackhole-65", "reason": "x" * 20}])
        self.assertEqual(f, [])

    def test_malformed_scan_exceptions_do_not_crash_the_checker(self):
        for bad in ("text", {"signature": "x"}, [None], [{"reason": self.REASON}], [{"signature": 5, "reason": self.REASON}]):
            f, _, _ = self.with_exceptions(bad)
            self.assertIn("SCHEMA", self.codes(f))

    def test_rpm_major_only_repo_is_floating(self):
        # Lesson I1.1: almalinux/10/ moved from 10.2 to 10.3 and broke the lab.
        f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e["source"].update(repo_url="https://repo.almalinux.org/almalinux/10/AppStream/x86_64/os/"))
        self.assertIn("FLOATING", self.codes(f))

    def test_rpm_major_only_allowed_with_reason(self):
        f, _, _ = self.mutate("gitlab-runner-rpm", lambda e: None)
        self.assertEqual(self.codes(f), [])

    def test_rpm_major_only_without_reason(self):
        f, _, _ = self.mutate("gitlab-runner-rpm", lambda e: e["source"].pop("major_only_reason"))
        self.assertIn("FLOATING", self.codes(f))

    def test_ocp_catalog_without_digest(self):
        f, _, _ = self.mutate("ocp-operators", lambda e: e["source"]["operators"].update(catalog="registry.redhat.io/redhat/redhat-operator-index:v4.22"))
        self.assertIn("FLOATING", self.codes(f))

    # --- raw sources and their verification (P1-F2-S4)
    BASE = "https://github.com/anchore/syft/releases/download/v1.57.2/"

    def signed_syft(self, e, **more):
        e["source"].update(checksums_url=self.BASE + "sums.txt", checksums_bundle_url=self.BASE + "sums.txt.sigstore.json")
        e["verification"].update(identity="https://github.com/anchore/syft/.github/workflows/release.yaml@refs/heads/main",
                                 issuer="https://token.actions.githubusercontent.com")
        e["source"].update(more)

    def test_raw_bundle_with_identity_and_issuer_is_valid(self):
        f, _, _ = self.mutate("syft", self.signed_syft)
        self.assertEqual(f, [])

    def test_raw_bundle_needs_identity_and_issuer(self):
        for k in ("identity", "issuer"):
            def drop(e, k=k):
                self.signed_syft(e)
                del e["verification"][k]
            f, _, _ = self.mutate("syft", drop)
            self.assertIn("MISSING_PIN", self.codes(f), k)

    def test_raw_bundle_needs_checksums_url(self):
        f, _, _ = self.mutate("syft", lambda e: (self.signed_syft(e), e["source"].pop("checksums_url")))
        self.assertIn("SCHEMA", self.codes(f))

    def test_raw_signed_checksums_need_the_pinned_key(self):
        def signed(e, key=True):
            e["source"].update(checksums_url=self.BASE + "sums.txt", checksums_signed_url=self.BASE + "sums.txt.gpg")
            if key:
                e["verification"].update(gpg_fingerprint="A" * 40, gpg_key_url="https://example.com/key.txt")
        f, _, _ = self.mutate("syft", signed)
        self.assertEqual(f, [])
        f, _, _ = self.mutate("syft", lambda e: signed(e, key=False))
        self.assertTrue(self.codes(f))

    def test_raw_bundle_and_signed_copy_together_are_refused(self):
        def both(e):
            self.signed_syft(e, checksums_signed_url=self.BASE + "sums.txt.gpg")
            e["verification"].update(gpg_fingerprint="A" * 40, gpg_key_url="https://example.com/key.txt")
        f, _, _ = self.mutate("syft", both)
        self.assertIn("SCHEMA", self.codes(f))

    def test_raw_checksums_url_http_is_refused(self):
        f, _, _ = self.mutate("syft", lambda e: e["source"].update(checksums_url="http://example.com/sums.txt"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_feed_needs_tool_and_reason(self):
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].pop("feed"))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("grype-db", lambda e: e["source"].pop("feed_reason"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_clamav_feed_needs_files(self):
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].pop("files"))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].update(files=["../main.cvd"]))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].update(files=["main.cvd", "main.cvd"]))
        self.assertIn("SCHEMA", self.codes(f))

    def test_grype_db_feed_needs_listing_url_https(self):
        f, _, _ = self.mutate("grype-db", lambda e: e["source"].pop("listing_url"))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("grype-db", lambda e: e["source"].update(listing_url="http://grype.anchore.io/latest.json"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_feed_and_url_are_exclusive(self):
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].update(url="https://example.com/v1.2.3/x.tar.gz"))
        self.assertIn("SCHEMA", self.codes(f))

    def test_feed_methods(self):
        f, _, _ = self.mutate("grype-db", lambda e: e.update(verification={"method": "vendor-signature", "description": "x"}))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("clamav-db", lambda e: e.update(verification={"method": "listing", "description": "x"}))
        self.assertIn("SCHEMA", self.codes(f))
        f, _, _ = self.mutate("syft", lambda e: e.update(verification={"method": "listing", "description": "x"}))
        self.assertIn("SCHEMA", self.codes(f), "a file at a URL is pinned, not taken from a listing")

    def test_listing_method_needs_a_description(self):
        f, _, _ = self.mutate("grype-db", lambda e: e.update(verification={"method": "listing"}))
        self.assertTrue(self.codes(f))

    def test_feed_property_unknown_value(self):
        f, _, _ = self.mutate("clamav-db", lambda e: e["source"].update(feed="freshclam"))
        self.assertIn("SCHEMA", self.codes(f))

    # --- AC2: missing verification pin
    def test_gpg_without_fingerprint(self):
        f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e.update(verification={"method": "gpg"}))
        self.assertIn("MISSING_PIN", self.codes(f))

    def test_sha256_without_hash(self):
        f, _, _ = self.mutate("syft", lambda e: e.update(verification={"method": "sha256"}))
        self.assertIn("MISSING_PIN", self.codes(f))

    def test_no_verification(self):
        f, _, _ = self.mutate("syft", lambda e: e.pop("verification"))
        self.assertIn("MISSING_PIN", self.codes(f))

    # --- whole-repo rpm entries and the pinned metadata key (P1-F2-S9)
    @staticmethod
    def whole_repo(e):
        """Turn the subset entry into a whole-repo one."""
        e["source"].pop("packages")
        e["source"].pop("advisories")
        e["source"]["whole_repo"] = True

    def test_whole_repo_entry_is_valid(self):
        f, _, _ = self.mutate("almalinux-10-appstream", self.whole_repo)
        self.assertEqual(f, [])

    def test_whole_repo_and_packages_together_fail(self):
        def both(e):
            self.whole_repo(e)
            e["source"]["packages"] = ["nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64"]
        f, _, _ = self.mutate("almalinux-10-appstream", both)
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_neither_whole_repo_nor_packages_fails(self):
        def neither(e):
            e["source"].pop("packages")
            e["source"].pop("advisories")
        f, _, _ = self.mutate("almalinux-10-appstream", neither)
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_whole_repo_false_fails(self):
        def off(e):
            self.whole_repo(e)
            e["source"]["whole_repo"] = False
        f, _, _ = self.mutate("almalinux-10-appstream", off)
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_whole_repo_with_advisories_fails(self):
        def advised(e):
            self.whole_repo(e)
            e["source"]["advisories"] = ["ALSA-2026:100744"]
        f, _, _ = self.mutate("almalinux-10-appstream", advised)
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_whole_repo_without_fingerprint_is_missing_pin(self):
        def no_pin(e):
            self.whole_repo(e)
            e["verification"].pop("gpg_fingerprint")
        f, _, _ = self.mutate("almalinux-10-appstream", no_pin)
        self.assertEqual(self.codes(f), ["MISSING_PIN"])

    def test_rpm_without_key_url_is_missing_pin(self):
        f, _, _ = self.mutate("almalinux-10-appstream", lambda e: e["verification"].pop("gpg_key_url"))
        self.assertEqual(self.codes(f), ["MISSING_PIN"])

    def test_whole_repo_major_only_url_is_floating(self):
        def major(e):
            self.whole_repo(e)
            e["source"]["repo_url"] = "https://repo.almalinux.org/almalinux/10/BaseOS/x86_64/os/"
        f, _, _ = self.mutate("almalinux-10-appstream", major)
        self.assertEqual(self.codes(f), ["FLOATING"])

    METADATA_KEY = {"metadata_gpg_fingerprint": "C" * 40,
                    "metadata_gpg_key_url": "https://packages.gitlab.com/runner/gitlab-runner/gpgkey/metadata"}

    def test_metadata_key_pair_is_valid(self):
        f, _, _ = self.mutate("gitlab-runner-rpm", lambda e: e["verification"].update(self.METADATA_KEY))
        self.assertEqual(f, [])

    def test_metadata_key_half_is_missing_pin(self):
        for field in self.METADATA_KEY:
            half = {field: self.METADATA_KEY[field]}
            f, _, _ = self.mutate("gitlab-runner-rpm", lambda e: e["verification"].update(half))
            self.assertEqual(self.codes(f), ["MISSING_PIN"], field)

    def test_metadata_key_on_oci_fails(self):
        f, _, _ = self.mutate("gitlab-runner-image", lambda e: e["verification"].update(self.METADATA_KEY))
        self.assertEqual(self.codes(f), ["SCHEMA"])

    def test_is_whole_repo(self):
        whole = copy.deepcopy(VALID["almalinux-10-appstream"])
        self.whole_repo(whole)
        self.assertIs(vc.is_whole_repo(whole), True)
        text = copy.deepcopy(whole)
        text["source"]["whole_repo"] = "true"
        self.assertIs(vc.is_whole_repo(text), False)
        self.assertIs(vc.is_whole_repo(VALID["almalinux-10-appstream"]), False)
        oci = copy.deepcopy(VALID["gitlab-runner-image"])
        oci["source"]["whole_repo"] = True
        self.assertIs(vc.is_whole_repo(oci), False)

    # --- AC3: support end
    def test_past_support_end_is_a_warning_not_an_error(self):
        f, _, _ = self.mutate("syft", lambda e: e.update(support_end="2025-10-02"))
        self.assertEqual(self.codes(f), [])
        self.assertEqual(self.codes(f, "warning"), ["SUPPORT_END"])

    def test_unquoted_dates_are_read_as_text(self):
        # yaml.safe_dump quotes '2035-05-31', so the other tests never see what a person
        # writes by hand: an unquoted date, which PyYAML turns into a datetime.date.
        for end, warnings in (("2035-05-31", []), ("2025-10-02", ["SUPPORT_END"])):
            text = yaml.safe_dump(dict(VALID["syft"], support_end="X"), sort_keys=False).replace(
                "support_end: X", f"support_end: {end}")
            self.assertIn(f"support_end: {end}\n", text)
            f, _, _ = self.run_catalog({}, {"syft.yaml": text})
            self.assertEqual(self.codes(f), [], f)
            self.assertEqual(self.codes(f, "warning"), warnings)

    # --- requires
    def requires_codes(self, req, extra_files=None):
        entries = copy.deepcopy(VALID)
        entries["gitlab-runner-rpm"]["requires"] = req
        f, _, _ = self.run_catalog(entries, extra_files)
        return f

    def test_requires_known_id_passes(self):
        self.assertEqual(self.requires_codes(["almalinux-10-appstream"]), [])

    def test_requires_unknown_id_fails(self):
        f = self.requires_codes(["no-such-entry"])
        self.assertEqual(self.codes(f), ["REQUIRES"])
        self.assertIn("not a catalog entry", f[0].message)

    def test_requires_comment_only_id_fails(self):
        f = self.requires_codes(["ocp-release"], {"ocp-release.yaml": "# id: ocp-release\n"})
        self.assertEqual(self.codes(f), ["REQUIRES"])
        self.assertIn("commented out", f[0].message)

    def test_requires_self_fails(self):
        f = self.requires_codes(["gitlab-runner-rpm"])
        self.assertEqual(self.codes(f), ["REQUIRES"])
        self.assertIn("itself", f[0].message)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "syft.yaml"), "w", encoding="utf-8") as f:
                yaml.safe_dump(VALID["syft"], f)
            self.assertEqual(vc.main([d, "--today", "2026-11-21"]), 0)
            bad = dict(VALID["syft"], source={"url": "https://example.com/latest/tool.tar.gz"})
            with open(os.path.join(d, "syft.yaml"), "w", encoding="utf-8") as f:
                yaml.safe_dump(bad, f)
            self.assertEqual(vc.main([d, "--today", "2026-11-21"]), 1)


class SnapshotExampleTest(unittest.TestCase):
    """The commented-out BaseOS snapshot entry must stay valid, so turning it on is only uncommenting it."""
    PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "entries", "almalinux-10-baseos-snapshot.yaml")

    def test_snapshot_example_validates_when_uncommented(self):
        with open(self.PATH, encoding="utf-8") as f:
            lines = f.read().splitlines()
        start = lines.index("# BEGIN ENTRY") + 1
        end = lines.index("# END ENTRY")
        body = "\n".join(l[2:] if l.startswith("# ") else l.lstrip("#") for l in lines[start:end])
        entry = yaml.load(body, Loader=vc.TextDateLoader)
        self.assertIsInstance(entry, dict)
        with open(vc.SCHEMA, encoding="utf-8") as f:
            schema = json.load(f)
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(entry))
        self.assertEqual([e.message for e in errors], [])
        self.assertEqual(entry["id"], "almalinux-10-baseos-snapshot")
        self.assertTrue(vc.is_whole_repo(entry))
        self.assertEqual(vc.check_floating(entry, self.PATH), [])

    def test_snapshot_file_is_comment_only(self):
        loaded = dict(vc.load_entries(os.path.dirname(self.PATH)))
        self.assertIsNone(loaded[self.PATH])


if __name__ == "__main__":
    unittest.main()
