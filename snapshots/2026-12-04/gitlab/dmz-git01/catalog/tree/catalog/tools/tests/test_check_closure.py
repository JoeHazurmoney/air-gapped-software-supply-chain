"""Tests for check_closure.py. Run: python -m unittest discover -s catalog/tools/tests"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import check_closure as cc  # noqa: E402


def entry(cid, *pkgs, eco="rpm"):
    return {"id": cid, "ecosystem": eco, "source": {"packages": list(pkgs)}}


def rec(cid, *pkgs, enabled=True, eco="rpm", stale=False):
    r = {"id": cid, "ecosystem": eco, "enabled": enabled, "packages": [
        {"name": n, "evr": evr, "arch": "x86_64", "size": 1, "repo": "baseos"} for n, evr in pkgs]}
    if not stale:
        r["baseline"] = [{"image": "almalinux-bootc-10.3", "digest": "sha256:" + "a" * 64, "package_count": 500}]
        r["resolve"] = "installroot-baseline"
    return r


class ClosureTest(unittest.TestCase):
    def run_check(self, catalog, measured):
        return cc.check({e["id"]: e for e in catalog}, measured)

    def codes(self, findings):
        return sorted((f.level, f.code) for f in findings)

    def test_parse_nevra(self):
        self.assertEqual(cc.parse_nevra("nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64"),
                         ("nginx", "2", "1.26.3", "16.el10_3.3.alma.1", "x86_64"))
        self.assertEqual(cc.parse_nevra("gitlab-runner-19.6.0-1.x86_64"),
                         ("gitlab-runner", None, "19.6.0", "1", "x86_64"))
        self.assertIsNone(cc.parse_nevra("garbage"))

    def test_all_carried_passes(self):
        cat = [entry("app", "app-1.0-1.x86_64", "libfoo-2.0-3.el10.x86_64")]
        findings, stats = self.run_check(cat, [rec("app", ("libfoo", "2.0-3.el10"))])
        self.assertEqual(findings, [])
        self.assertEqual(stats["checked"], 1)

    def test_carried_by_another_entry_ok(self):
        cat = [entry("app"), entry("base", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("libfoo", "2.0-3.el10")), rec("base", ("libfoo", "2.0-3.el10"))])
        self.assertEqual([f for f in findings if f.level == "error"], [])

    def test_missing_package(self):
        cat = [entry("app", "app-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("git-core", "2.52.0-1.el10"))])
        self.assertEqual([f.code for f in findings], ["CLOSURE_MISSING"])
        self.assertEqual(findings[0].message,
                         "app needs git-core-2.52.0-1.el10.x86_64 (baseos), which no catalog entry carries")

    def test_wrong_release_of_a_pinned_package_is_drift(self):
        cat = [entry("app", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("libfoo", "2.0-4.el10"))])
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_PICK_DRIFT")])

    def test_wrong_release_of_an_unpinned_package_is_missing(self):
        cat = [entry("app", "app-1.0-1.x86_64"), entry("other", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("libfoo", "2.0-4.el10")), rec("other", ("libfoo", "2.0-3.el10"))])
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_MISSING")])

    def test_epoch_missing_equals_zero(self):
        cat = [entry("a", "x-1.0-1.x86_64", "y-0:1.0-1.x86_64")]
        findings, stats = self.run_check(cat, [rec("a", ("x", "0:1.0-1"), ("y", "1.0-1"))])
        self.assertEqual(findings, [])
        self.assertEqual(stats["epoch_normalized"], 2)

    def test_epoch_mismatch(self):
        cat = [entry("a", "x-1:1.0-1.x86_64", "y-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("a", ("x", "2:1.0-1"), ("y", "1:1.0-1"))])
        # Same name and arch as a pin, other epoch: a different build of the entry's own package.
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_PICK_DRIFT")] * 2)

    def test_epoch_match_exact(self):
        findings, stats = self.run_check([entry("a", "x-2:1.0-1.x86_64")], [rec("a", ("x", "2:1.0-1"))])
        self.assertEqual(findings, [])
        self.assertEqual(stats["epoch_normalized"], 0)

    def test_dash_heavy_name(self):
        cat = [entry("a", "python3-dnf-plugin-versionlock-4.3.0-1.el10.x86_64")]
        ok, _ = self.run_check(cat, [rec("a", ("python3-dnf-plugin-versionlock", "4.3.0-1.el10"))])
        self.assertEqual(ok, [])
        bad, _ = self.run_check(cat, [rec("a", ("python3-dnf-plugin", "4.3.0-1.el10"))])
        self.assertEqual(self.codes(bad), [("error", "CLOSURE_MISSING")])

    def test_ignored_records(self):
        cat = [entry("a", "x-1.0-1.x86_64"), entry("img", eco="oci")]
        m = [rec("a", ("x", "1.0-1")),
             rec("a2", ("nope", "1-1")),                  # unknown id: sizing-only
             rec("img", ("nope", "1-1"), eco="oci"),      # non-rpm
             rec("a", ("nope", "1-1"), enabled=False)]    # disabled
        findings, _ = self.run_check(cat, m)
        self.assertEqual(findings, [])

    def test_unmeasured_is_warning_only(self):
        findings, _ = self.run_check([entry("a", "x-1.0-1.x86_64")], [rec("a", enabled=False)])
        self.assertEqual(self.codes(findings), [("warning", "CLOSURE_UNMEASURED")])

    def test_stale_record_is_error(self):
        cat = [entry("app", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("libfoo", "2.0-3.el10"), stale=True)])
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_STALE")])

    def test_pick_drift_reported_not_missing(self):
        cat = [entry("app", "foo-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("foo", "1.1-1"))])
        self.assertEqual([f.code for f in findings], ["CLOSURE_PICK_DRIFT"])
        self.assertIn("measured 1.1-1, catalog pins 1.0-1", findings[0].message)
        self.assertIn("carry the new build in the entry", findings[0].message)

    def test_pick_drift_message_shows_epoch_on_both_sides(self):
        cat = [entry("app", "foo-2:1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("foo", "2:1.1-1"))])
        self.assertIn("measured 2:1.1-1, catalog pins 2:1.0-1", findings[0].message)

    def test_pick_drift_not_raised_for_both_pinned_builds(self):
        cat = [entry("app", "foo-1.0-1.x86_64", "foo-1.1-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("foo", "1.0-1"), ("foo", "1.1-1"))])
        self.assertEqual(findings, [])

    def test_unpinned_name_is_still_missing(self):
        cat = [entry("app", "foo-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("bar", "1.1-1"))])
        self.assertEqual([f.code for f in findings], ["CLOSURE_MISSING"])

    def test_baseline_without_digest_is_stale(self):
        cat = [entry("app", "libfoo-2.0-3.el10.x86_64")]
        base = {"image": "almalinux-bootc-10.3", "digest": "sha256:" + "a" * 64, "package_count": 500}
        bad = [
            ("baseline", [{k: v for k, v in base.items() if k != "digest"}]),
            ("baseline", [dict(base, package_count=0)]),
            ("baseline", base),   # the old single-image shape
            ("baseline", []),
            ("resolve", "something-else"),
        ]
        for field, value in bad:
            r = rec("app", ("libfoo", "2.0-3.el10"))
            r[field] = value
            findings, _ = self.run_check(cat, [r])
            self.assertEqual(self.codes(findings), [("error", "CLOSURE_STALE")], (field, value))

    PIN_A = "sha256:" + "a" * 64
    PIN_B = "sha256:" + "b" * 64

    def two_image_rec(self, *digests):
        r = rec("app", ("libfoo", "2.0-3.el10"))
        r["baseline"] = [{"image": "i", "digest": d, "package_count": 5} for d in digests]
        return r

    def test_moved_pin_without_remeasure_is_stale(self):
        cat = [entry("app", "libfoo-2.0-3.el10.x86_64")]
        for pins, digests in [([self.PIN_B], [self.PIN_A]),                 # pin moved
                              ([self.PIN_A, self.PIN_B], [self.PIN_A]),     # pin added
                              ([self.PIN_A], [self.PIN_A, self.PIN_B])]:    # pin removed
            findings, _ = cc.check({e["id"]: e for e in cat}, [self.two_image_rec(*digests)], pins=pins)
            self.assertEqual(self.codes(findings), [("error", "CLOSURE_STALE")], (pins, digests))

    def test_digests_equal_to_pins_pass_in_any_order(self):
        cat = [entry("app", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = cc.check({e["id"]: e for e in cat}, [self.two_image_rec(self.PIN_B, self.PIN_A)],
                               pins=[self.PIN_A, self.PIN_B])
        self.assertEqual(findings, [])

    def test_empty_packages_is_no_picks(self):
        cat = [entry("app", "app-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app")])
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_NO_PICKS")])

    def test_record_without_the_entrys_picks_is_no_picks(self):
        cat = [entry("app", "app-1.0-1.x86_64", "dep-1.0-1.x86_64")]
        m = [rec("app", ("dep", "1.0-1"))]   # holds a dependency but not the pick
        findings, _ = cc.check({e["id"]: e for e in cat}, m, picks={"app": ["app-1.0-1.x86_64"]})
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_NO_PICKS")])
        self.assertIn("app-1.0-1.x86_64", findings[0].message)

    def test_record_with_its_picks_passes(self):
        cat = [entry("app", "app-1.0-1.x86_64", "nginx-2:1.26-1.x86_64")]
        m = [rec("app", ("app", "1.0-1"), ("nginx", "2:1.26-1"))]
        findings, _ = cc.check({e["id"]: e for e in cat}, m, picks={"app": ["app-1.0-1.x86_64", "nginx"]})
        self.assertEqual(findings, [])

    def test_one_stale_record_among_good(self):
        cat = [entry("good", "libfoo-2.0-3.el10.x86_64"), entry("old", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("good"), rec("old", stale=True)])
        stale = [f for f in findings if f.code == "CLOSURE_STALE"]
        self.assertEqual(len(stale), 1)
        self.assertIn("old was not measured against the baseline images", stale[0].message)

    def test_stale_record_still_checks_packages(self):
        cat = [entry("app", "app-1.0-1.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("git-core", "2.52.0-1.el10"), stale=True)])
        self.assertEqual(self.codes(findings), [("error", "CLOSURE_MISSING"), ("error", "CLOSURE_STALE")])

    def test_stale_ignored_for_disabled_or_non_catalog_records(self):
        cat = [entry("a", "x-1.0-1.x86_64"), entry("img", eco="oci")]
        m = [rec("a", ("x", "1.0-1")),
             rec("a2", stale=True),                    # unknown id
             rec("img", eco="oci", stale=True),        # non-rpm
             rec("a", enabled=False, stale=True)]      # disabled
        findings, _ = self.run_check(cat, m)
        self.assertEqual(findings, [])

    def write(self, d, name, text):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def write_candidates(self, d, pick):
        self.write(d, "candidates.yaml", "baseline:\n  images:\n    - \"quay.io/x/y:1@sha256:" + "a" * 64 + "\"\n"
                   "rpm:\n  - id: app\n    packages: [" + pick + "]\n")
        return os.path.join(d, "candidates.yaml")

    def test_comment_only_entry_does_not_carry(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, "app.yaml", "id: app\necosystem: rpm\nsource:\n  packages: [app-1.0-1.x86_64]\n")
            self.write(d, "dep.yaml", "# id: dep\n# source:\n#   packages: [libfoo-2.0-3.el10.x86_64]\n")
            self.write(d, "measured.json", json.dumps([rec("app", ("libfoo", "2.0-3.el10"))]))
            cand = self.write_candidates(d, "libfoo-2.0-3.el10.x86_64")
            self.assertEqual(cc.main(["--catalog", d, "--measured", os.path.join(d, "measured.json"),
                                      "--candidates", cand]), 1)

    # --- whole-repo entries (#82)
    def whole(self, cid, *pkgs):
        e = {"id": cid, "ecosystem": "rpm", "source": {"repo": "baseos", "whole_repo": True}}
        if pkgs:
            e["source"]["packages"] = list(pkgs)
        return e

    def test_whole_repo_entry_is_warned_not_checked(self):
        rec_ = rec("repo", stale=True)
        rec_["packages"] = []
        findings, _ = self.run_check([self.whole("repo")], [rec_])
        self.assertEqual(self.codes(findings), [("warning", "CLOSURE_WHOLE_REPO")])
        self.assertEqual(findings[0].message,
                         "repo is a whole-repo entry: its closure isn't checked, "
                         "and it carries no named builds for other entries")

    def test_whole_repo_entry_unmeasured_is_one_warning(self):
        findings, _ = self.run_check([self.whole("repo")], [])
        self.assertEqual(self.codes(findings), [("warning", "CLOSURE_WHOLE_REPO")])

    def test_whole_repo_entry_carries_nothing_for_others(self):
        # Even if a whole-repo entry listed the package, it must not count as carrying it.
        cat = [entry("app", "app-1.0-1.x86_64"), self.whole("repo", "libfoo-2.0-3.el10.x86_64")]
        findings, _ = self.run_check(cat, [rec("app", ("libfoo", "2.0-3.el10"))])
        self.assertEqual([f.code for f in findings if f.level == "error"], ["CLOSURE_MISSING"])

    def test_main_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, "app.yaml", "id: app\necosystem: rpm\nsource:\n  packages: [libfoo-2.0-3.el10.x86_64]\n")
            self.write(d, "measured.json", json.dumps([rec("app", ("libfoo", "2.0-3.el10"))]))
            cand = self.write_candidates(d, "libfoo-2.0-3.el10.x86_64")
            self.assertEqual(cc.main(["--catalog", d, "--measured", os.path.join(d, "measured.json"),
                                      "--candidates", cand]), 0)

    def test_main_stale_when_pin_moved(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, "app.yaml", "id: app\necosystem: rpm\nsource:\n  packages: [libfoo-2.0-3.el10.x86_64]\n")
            self.write(d, "measured.json", json.dumps([rec("app", ("libfoo", "2.0-3.el10"))]))
            cand = self.write_candidates(d, "libfoo-2.0-3.el10.x86_64")
            text = open(cand, encoding="utf-8").read().replace("a" * 64, "c" * 64)
            self.write(d, "candidates.yaml", text)
            self.assertEqual(cc.main(["--catalog", d, "--measured", os.path.join(d, "measured.json"),
                                      "--candidates", cand]), 1)


if __name__ == "__main__":
    unittest.main()
