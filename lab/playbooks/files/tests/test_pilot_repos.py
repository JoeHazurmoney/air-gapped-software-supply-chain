"""Tests for pilot_repos.py (P1-F8-S1). Run in the job images on the PXE VM: run-tests.sh helpers.

The group vars hold a Jinja string for the store address, so these tests pass a literal one.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import pilot_repos as pr  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
MANIFEST = os.path.join(ROOT, "lab", "seed", "manifests", "target-a.yaml")
ENTRIES = os.path.join(ROOT, "catalog", "entries")
GROUP_VARS = os.path.join(ROOT, "lab", "inventory", "group_vars", "package_mode.yml")
STORE = "https://10.77.0.140"
BUNDLE = "target-a-2026.11-3"
RUNNER_COLONS = os.path.join(HERE, "fixtures", "gitlab-runner-key.colons")
RUNNER_PIN = "931DA69CFA3AFEBBC97DAA8C6C57C29C6BA75A4E"
RUNNER_SUBKEY = "6F7A06E1C93F1934E0441B1A49F16C5CC3A0F81F"
APPSTREAM_PIN = "EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572"


def repos():
    return pr.rpm_repos(MANIFEST, ENTRIES, STORE, "raw-hosted", "repos/current", BUNDLE)


def entry(name):
    with open(os.path.join(ENTRIES, name + ".yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def group_vars():
    with open(GROUP_VARS, encoding="utf-8") as f:
        return yaml.safe_load(f)


def colons(*primaries):
    # one pub block per fingerprint, each with a subkey, like gpg prints them
    out = []
    for fpr in primaries:
        out += ["pub:-:4096:1:AAAA:1:2::-:::scESC::::::23::0:", "fpr:::::::::%s:" % fpr,
                "sub:-:4096:1:BBBB:1:2:::::e::::::23:", "fpr:::::::::%s:" % ("0" * 40)]
    return "\n".join(out) + "\n"


class RpmReposTests(unittest.TestCase):
    def test_rpm_repos_are_the_four_rpm_entries(self):
        self.assertEqual([r["product_id"] for r in repos()],
                         ["almalinux-10-baseos", "almalinux-10-appstream", "epel-10", "gitlab-runner-rpm"])

    def test_rpm_repo_fields(self):
        r = [r for r in repos() if r["product_id"] == "almalinux-10-appstream"][0]
        self.assertEqual(r["repo_id"], "target-a-almalinux-10-appstream")
        self.assertEqual(r["baseurl"], "https://10.77.0.140/repository/raw-hosted/repos/current/almalinux-10-appstream/")
        self.assertEqual(r["key_url"], "https://10.77.0.140/repository/raw-hosted/raw/target-a-2026.11-3/"
                                       "gpg-keys/almalinux-10-appstream.asc")
        self.assertEqual(r["keyfile"], "/etc/pki/rpm-gpg/RPM-GPG-KEY-target-a-almalinux-10-appstream")
        self.assertEqual(r["fingerprint"], APPSTREAM_PIN)
        self.assertTrue(r["name"])
        self.assertNotIn("local_key", r)

    def test_missing_fingerprint_raises(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "no-pin.yaml"), "w", encoding="utf-8") as f:
                f.write("id: no-pin\necosystem: rpm\nverification: {method: gpg}\n")
            m = os.path.join(d, "m.yaml")
            with open(m, "w", encoding="utf-8") as f:
                f.write("entries:\n  - catalog: no-pin\n")
            with self.assertRaises(ValueError):
                pr.rpm_repos(m, d, STORE, "raw-hosted", "repos/current", BUNDLE)

    def test_manifest_entry_without_catalog_file_raises(self):
        with tempfile.TemporaryDirectory() as d:
            m = os.path.join(d, "m.yaml")
            with open(m, "w", encoding="utf-8") as f:
                f.write("entries:\n  - catalog: ghost\n")
            with self.assertRaises(ValueError):
                pr.rpm_repos(m, d, STORE, "raw-hosted", "repos/current", BUNDLE)


class LatestImportedTests(unittest.TestCase):
    def state(self, bundle, finished, result="imported"):
        return {"bundle": bundle, "result": result, "finished": finished}

    def test_latest_imported_picks_the_newest(self):
        old = self.state("b1", "2026-11-20T10:00:00Z")
        new = self.state("b2", "2026-11-25T10:00:00Z")
        self.assertEqual(pr.latest_imported([old, new])["bundle"], "b2")
        self.assertEqual(pr.latest_imported([new, old])["bundle"], "b2")

    def test_latest_imported_skips_refused(self):
        # Only a good import writes a state file today. This guards a later change.
        states = [self.state("b1", "2026-11-20T10:00:00Z"), self.state("b2", "2026-11-22T10:00:00Z"),
                  self.state("b3", "2026-11-25T10:00:00Z", result="refused")]
        self.assertEqual(pr.latest_imported(states)["bundle"], "b2")

    def test_latest_imported_with_none_raises(self):
        with self.assertRaises(ValueError):
            pr.latest_imported([self.state("b3", "2026-11-25T10:00:00Z", result="refused")])


class KeyTests(unittest.TestCase):
    def test_primary_fingerprints_skip_subkeys(self):
        with open(RUNNER_COLONS, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(pr.primary_fingerprints(text), [RUNNER_PIN])
        self.assertNotIn(RUNNER_SUBKEY, pr.primary_fingerprints(text))
        pr.check_key(text, RUNNER_PIN)

    def test_check_key_rejects_the_subkey_as_a_pin(self):
        with open(RUNNER_COLONS, encoding="utf-8") as f:
            text = f.read()
        with self.assertRaises(ValueError):
            pr.check_key(text, RUNNER_SUBKEY)

    def test_two_primaries_both_must_match(self):
        with self.assertRaises(ValueError) as cm:
            pr.check_key(colons(APPSTREAM_PIN, "1" * 40), APPSTREAM_PIN)
        self.assertIn("is not the catalog's", str(cm.exception))

    def test_a_64_hex_v6_pin_is_checked_like_a_v4_pin(self):
        v6 = "A1B2C3D4E5F60718293A4B5C6D7E8F900123456789ABCDEFFEDCBA9876543210"
        pr.check_key(colons(v6), v6)
        pr.check_key(colons(v6), v6.lower())
        with self.assertRaises(ValueError):
            pr.check_key(colons(v6), APPSTREAM_PIN)

    def test_no_primary_raises(self):
        with self.assertRaises(ValueError):
            pr.check_key("", APPSTREAM_PIN)


class AdvisoryTests(unittest.TestCase):
    def pair(self):
        g = group_vars()
        return {"id": g["pilot_advisory_id"], "before": g["pilot_advisory_old"], "after": g["pilot_advisory_new"]}

    def test_group_vars_pair_matches_the_catalog(self):
        self.assertEqual(pr.check_advisory(entry(group_vars()["pilot_advisory_entry"]), self.pair()), [])

    def test_advisory_nevra_not_in_entry_fails(self):
        pair = self.pair()
        bad = "nginx-2:1.26.3-16.el10_3.9.alma.9.x86_64"
        pair["after"] = [bad] + pair["after"][1:]
        errors = pr.check_advisory(entry(group_vars()["pilot_advisory_entry"]), pair)
        self.assertEqual(len(errors), 1)
        self.assertIn(bad, errors[0])

    def test_advisory_id_not_in_entry_fails(self):
        pair = self.pair()
        pair["id"] = "ALSA-2026:000000"
        errors = pr.check_advisory(entry(group_vars()["pilot_advisory_entry"]), pair)
        self.assertEqual(len(errors), 1)
        self.assertIn("ALSA-2026:000000", errors[0])

    def test_before_and_after_must_name_the_same_packages(self):
        pair = self.pair()
        pair["after"] = pair["after"][:2]
        errors = pr.check_advisory(entry(group_vars()["pilot_advisory_entry"]), pair)
        self.assertEqual(len(errors), 1)
        self.assertIn("nginx-filesystem", errors[0])


class GroupVarsTests(unittest.TestCase):
    def test_allowed_repos_match_rpm_repos(self):
        self.assertEqual(group_vars()["pilot_allowed_repos"], [r["repo_id"] for r in repos()])

    def test_closure_packages_are_in_the_entry(self):
        closure = group_vars()["pilot_dnf_closure"]
        packages = entry(closure["entry"])["source"]["packages"]
        for nevra in closure["expect"]:
            self.assertIn(nevra, packages)


class CliTests(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pr.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def advisory_args(self, pair):
        return ["check-advisory", "--entry", os.path.join(ENTRIES, group_vars()["pilot_advisory_entry"] + ".yaml"),
                "--advisory-json", json.dumps(pair)]

    def good_pair(self):
        g = group_vars()
        return {"id": g["pilot_advisory_id"], "before": g["pilot_advisory_old"], "after": g["pilot_advisory_new"]}

    def test_repos_prints_json(self):
        rc, out, _ = self.run_main(["repos", "--manifest", MANIFEST, "--entries", ENTRIES, "--store-url", STORE,
                                    "--raw-repo", "raw-hosted", "--alias-root", "repos/current", "--bundle", BUNDLE])
        self.assertEqual(rc, 0)
        found = json.loads(out)
        self.assertEqual([r["repo_id"] for r in found], group_vars()["pilot_allowed_repos"])
        self.assertEqual(found[0]["baseurl"],
                         "https://10.77.0.140/repository/raw-hosted/repos/current/almalinux-10-baseos/")

    def test_check_advisory_good_pair_exits_0(self):
        rc, out, err = self.run_main(self.advisory_args(self.good_pair()))
        self.assertEqual((rc, out, err), (0, "", ""))

    def test_check_advisory_bad_pair_exits_1_with_one_line_per_error(self):
        pair = self.good_pair()
        pair["id"] = "ALSA-2026:000000"
        pair["after"] = ["nginx-2:9.9.9-1.x86_64"] + pair["after"][1:]
        rc, out, err = self.run_main(self.advisory_args(pair))
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        lines = err.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("ALSA-2026:000000", lines[0])
        self.assertIn("nginx-2:9.9.9-1.x86_64", lines[1])


if __name__ == "__main__":
    unittest.main()
