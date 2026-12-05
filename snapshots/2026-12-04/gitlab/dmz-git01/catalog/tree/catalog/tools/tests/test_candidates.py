"""Every active RPM candidate that has an exact-build catalog entry must list that entry's builds.

An unpinned candidate follows the newest release, so a re-measure would size a build the catalog
does not ship (issue #46: gitlab-runner 19.6.1 against a catalog that pins 19.6.0).
Run: python -m unittest discover -s catalog/tools/tests
"""
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
CATALOG = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import check_closure as cc  # noqa: E402


class CandidatePinsTest(unittest.TestCase):
    def test_candidates_pin_the_catalog_builds(self):
        with open(os.path.join(CATALOG, "sizing", "candidates.yaml"), encoding="utf-8") as f:
            cand = yaml.safe_load(f)
        catalog = cc.load_catalog(os.path.join(CATALOG, "entries"))
        checked = 0
        for c in cand["rpm"]:
            entry = catalog.get(c["id"])
            if c.get("enabled") is False or c.get("whole_repo_url") or entry is None or entry.get("ecosystem") != "rpm":
                continue
            if c.get("advisory_pair"):
                continue  # selected by advisory: the entry pins the fixed and the previous build
            pinned = (entry.get("source") or {}).get("packages") or []
            picks = c.get("packages") or []
            self.assertTrue(picks, f"{c['id']}: no packages")
            for spec in picks:
                self.assertIsNotNone(cc.parse_nevra(spec), f"{c['id']}: '{spec}' is not an exact build (name-version-release.arch)")
                self.assertIn(spec, pinned, f"{c['id']}: '{spec}' is not in the catalog entry's source.packages")
                checked += 1
        self.assertGreater(checked, 0)

    def test_whole_repo_candidates_name_no_packages(self):
        with open(os.path.join(CATALOG, "sizing", "candidates.yaml"), encoding="utf-8") as f:
            cand = yaml.safe_load(f)
        whole = [c for c in cand["rpm"] if c.get("whole_repo_url")]
        self.assertTrue(whole, "no whole_repo_url candidate")
        for c in whole:
            for key in ("packages", "repos", "full_repos"):
                self.assertNotIn(key, c, f"{c['id']}: a whole-repo candidate has no {key}")

    def test_runner_pair_is_exact(self):
        with open(os.path.join(CATALOG, "sizing", "candidates.yaml"), encoding="utf-8") as f:
            cand = yaml.safe_load(f)
        runner = next(c for c in cand["rpm"] if c["id"] == "gitlab-runner-rpm")
        self.assertEqual(sorted(runner["packages"]),
                         ["gitlab-runner-19.6.1-1.x86_64", "gitlab-runner-helper-images-19.6.1-1.noarch"])


if __name__ == "__main__":
    unittest.main()
