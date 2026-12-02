"""Tests for trace_chain.py's read planner, `check`, `compare` and CLI (P1-F8-S4, #183).

Run in the job images on the PXE VM. Every test starts from gate1fix.build(), a copy of real records,
changes one thing, and checks the plan or the printed lines. A test types only the short ids the
spec names: the path-hash 6bfa16c03fa79f9c, the catalog commits f5ec0ede and 97e8477b, commit 3e7e6bc5
and the drop names. Every other hash and digest is read from the fixtures.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import gate1fix as g  # noqa: E402
import test_trace_host as th  # noqa: E402
import trace_chain as tc  # noqa: E402

SUMMARY = "unsigned chain (Phase 1)"
SECRETS = ("glpat-", "authorization", "private-token", "password")
RPM_DROP, OCI_DROP = "drop-20261126-177-rpm", "drop-20261126-180-oci"
LINKS = ["L%d" % n for n in range(1, 9)] + ["B%d" % n for n in range(1, 9)]


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = tc.main(argv)
    return rc, out.getvalue(), err.getvalue()


class Base(th.Base):
    def reads(self, stage, bootc=True, as_=None):
        return tc.reads(self.root, stage, bootc=bootc, as_=as_)

    def saves(self, stage, **kw):
        return [r["save"] for r in self.reads(stage, **kw)]

    def lines(self, argv):
        rc, out, err = run_main(argv)
        return rc, out.splitlines(), err


class TestReads(Base):
    def test_reads_bundles_lists_imported_only(self):
        rs = self.reads("bundles")
        names = set(r["path"].split("/")[1] for r in rs)
        self.assertEqual(names, {g.B3, g.B4})  # not target-a-2000.01-1, which never imported
        self.assertEqual(len(rs), 6)
        for r in rs:
            self.assertEqual(r["source"], "target-raw")
            self.assertEqual(r["save"], "target-raw/" + r["path"])
            self.assertFalse(r["missing_ok"])
        self.assertEqual(sorted(r["path"].split("/", 2)[2] for r in rs[:3]),
                         ["BUNDLE-MANIFEST", "bundle-manifest.json", "resolved.yaml"])

    def test_reads_store_builds_paths_with_bundle(self):
        rs = self.reads("store")
        self.assertEqual([r["source"] for r in rs], ["pilot-download", "pilot-download"])
        self.assertEqual([r["save"] for r in rs], ["pilot01/candidates/" + b for b in (g.B3, g.B4)])
        for r, b in zip(rs, (g.B3, g.B4)):
            self.assertTrue(r["path"].startswith("repos/%s/almalinux-10-appstream/Packages/nginx-core-" % b), r["path"])
            self.assertTrue(r["path"].endswith(".rpm"))

    def test_reads_chain_gives_the_bundle_copies_and_builds(self):
        rs = self.reads("chain")
        saves = [r["save"] for r in rs]
        for want in ("target-raw/bundles/%s/vetting/%s.json" % (g.B3, g.F),
                     "target-raw/bundles/%s/vetting/%s.json" % (g.B3, g.D),
                     "gitlab/release/builds/%s.json" % g.B3):
            self.assertIn(want, saves)
        self.assertEqual(len(saves), len(set(saves)))
        self.assertFalse([s for s in saves if g.B4 in s])  # -4 did not serve the install or load D first
        builds = [r for r in rs if r["save"].endswith("builds/%s.json" % g.B3)][0]
        self.assertEqual(builds["source"], "gitlab")
        self.assertIn("ref=builds", builds["path"])
        self.assertTrue(builds["path"].startswith("projects/supply-chain%2Frelease/repository/files/builds%2F"))

    def test_reads_commits_lists_and_lock_at_c(self):
        rs = self.reads("commits")
        self.assertEqual(sorted(r["save"] for r in rs),
                         sorted(["gitlab/manifests/commits-%s.json" % g.C3,
                                 "gitlab/manifests/at/%s/lock.yaml" % g.C3,
                                 "gitlab/manifests/at/%s/target-a.yaml" % g.C3]))
        lst = [r for r in rs if "commits-" in r["save"]][0]
        self.assertIn("ref_name=%s&per_page=100" % g.C3, lst["path"])
        self.assertFalse(lst["missing_ok"])
        self.assertTrue(all(r["missing_ok"] for r in rs if "/at/" in r["save"]))  # L4 reports a 404 itself

    def test_reads_history_one_lock_and_manifest_per_commit(self):
        shas = [c["id"] for c in json.loads(self.read("gitlab/manifests/commits-%s.json" % g.C3))]
        rs = self.reads("history")
        self.assertEqual(len(rs), 2 * len(shas))
        self.assertEqual(sorted(r["save"] for r in rs),
                         sorted("gitlab/manifests/at/%s/%s" % (s, n) for s in shas
                                for n in ("lock.yaml", "target-a.yaml")))
        self.assertTrue(all(r["missing_ok"] for r in rs))  # a file is not in every commit

    def test_reads_records_paths(self):
        saves = self.saves("records")
        self.assertEqual(len(saves), len(set(saves)))
        # The vetting-branch path uses the lock's path-hash. It is not computed.
        self.assertIn("gitlab/bundles/vetting/records/sha256/%s/%s/%s/6bfa16c03fa79f9c.json"
                      % (g.F[:2], g.F, RPM_DROP), saves)
        self.assertTrue([s for s in saves if s.startswith("gitlab/bundles/vetting/records/sha256/%s/%s/" % (g.D[:2], g.D))])
        self.assertTrue([s for s in saves if s.startswith("gitlab/catalog/at/f5ec0ede") and
                         s.endswith("/almalinux-10-appstream.yaml")])
        self.assertTrue([s for s in saves if s.startswith("gitlab/catalog/at/97e8477b") and
                         s.endswith("/almalinux-bootc-10.3.yaml")])
        for drop in (RPM_DROP, OCI_DROP):
            self.assertIn("vet-raw/quarantine-raw/drops/%s/SHA256SUMS" % drop, saves)
            self.assertTrue([s for s in saves if s.startswith("vet-raw/quarantine-raw/drops/%s/records/" % drop)])
        self.assertTrue([s for s in saves if s.startswith("vet-raw/approved-raw/records/sha256/%s/" % g.F)])
        self.assertTrue([s for s in saves if s.startswith("vet-raw/approved-raw/records/sha256/%s/" % g.D)])
        # The first commit with F and D, and the one that added the product.
        mrs = [s for s in saves if "/commit-mrs/" in s]
        self.assertEqual(sorted(s.split("/")[-1][:8] for s in mrs), ["3e7e6bc5", "da54f3bb"])

    def test_reads_have_one_shape_and_no_secret_in_a_path(self):
        for stage in tc.STAGES:
            for r in self.reads(stage):
                self.assertEqual(sorted(r), ["missing_ok", "path", "save", "source"], r)
                self.assertIn(r["source"], ("target-raw", "gitlab", "vet-raw", "pilot-download"))
                if r["source"] == "gitlab":
                    self.assertTrue(r["path"].startswith("projects/supply-chain%2F"), r["path"])
                for bad in ("token", "password", "authorization"):
                    self.assertNotIn(bad, json.dumps(r).lower())

    def test_reads_mrs_by_iid(self):
        saves = self.saves("mrs")
        self.assertEqual(sorted(saves), sorted("gitlab/manifests/mr/%s" % n for n in
                                               ("1-approvals.json", "1.json", "15-approvals.json", "15.json")))

    def test_reads_after_failed_l1_are_empty(self):
        self.write("pilot01/rpm-qf.rc", "1\n")
        self.write("pilot01/rpm-qf.txt", "file /etc/hostname is not owned by any package\n")
        for stage in tc.STAGES:
            self.assertEqual(self.reads(stage), [], stage)
        self.assertEqual(len(self.reads("heads", as_="before")), 6)  # the before and after heads must still match

    def test_reads_heads_name_six_branches(self):
        rs = self.reads("heads", as_="before")
        self.assertEqual(sorted(r["save"] for r in rs),
                         sorted("heads/before/%s.json" % n for n in
                                ("manifests-main", "release-builds", "bundles-vetting", "bundles-main",
                                 "bundles-drops", "catalog-main")))
        self.assertIn("projects/supply-chain%2Fmanifests/repository/branches/main", [r["path"] for r in rs])
        self.assertTrue(all(r["source"] == "gitlab" and not r["missing_ok"] for r in rs))
        self.assertEqual(sorted(r["save"] for r in self.reads("heads", as_="after")),
                         sorted(r["save"].replace("heads/before/", "heads/after/") for r in rs))

    def test_reads_heads_need_before_or_after(self):
        for as_ in (None, "later"):
            with self.assertRaises(tc.Fault):
                self.reads("heads", as_=as_)

    def test_reads_unknown_stage_is_a_fault(self):
        with self.assertRaises(tc.Fault):
            self.reads("everything")

    def test_reads_save_stays_in_folder(self):
        text = self.read("import01/journal.jsonl")
        m = json.loads([l for l in text.splitlines() if '"result": "imported"' in l][0])
        old = '"bundle": "%s", "manifest_sha256": "%s", "result": "imported"' % (m["bundle"], m["manifest_sha256"])
        g.edit(self.root, "import01/journal.jsonl", old, old.replace(m["bundle"], "../x"))
        with self.assertRaises(tc.Fault):
            self.reads("bundles")

    def test_reads_store_path_with_dotdot_is_a_fault(self):
        rel = "target-raw/bundles/%s/bundle-manifest.json" % g.B3
        doc = json.loads(self.read(rel))
        for entry in doc["entries"]:
            for f in entry.get("files") or []:
                if f["bundle_path"].endswith(".rpm"):
                    f["bundle_path"] = "repos/x/../../y/" + os.path.basename(f["bundle_path"])
        self.write(rel, json.dumps(doc))
        with self.assertRaises(tc.Fault) as cm:
            self.reads("store")
        self.assertIn("bundle_path", str(cm.exception))

    def test_reads_record_path_must_be_plain(self):
        rel = "target-raw/bundles/%s/vetting/%s.json" % (g.B3, g.F)
        good = self.reads("records")
        record_path = json.loads(self.read(rel))["record_path"]
        for bad in ("../x", "records/rpm/a?b.json", "records/rpm/a#b.json", "records/rpm/%2e%2e/b.json",
                    "records/rpm/a&b.json", "/records/rpm/b.json", "records/rpm/./b.json"):
            with self.subTest(record_path=bad):
                doc = json.loads(self.read(rel))
                doc["record_path"] = bad
                self.write(rel, json.dumps(doc))
                rs = self.reads("records")
                self.assertTrue(rs)  # the other reads stay
                for r in rs:
                    self.assertNotIn(bad, json.dumps(r))
                # Only the acquisition record and SHA256SUMS reads for that drop are left out.
                self.assertEqual(len(rs), len(good) - 2)
                self.assertFalse([r for r in rs if r["save"].startswith("vet-raw/quarantine-raw/drops/%s/" % RPM_DROP)])
        self.assertIn("vet-raw/quarantine-raw/drops/%s/%s" % (RPM_DROP, record_path), [r["save"] for r in good])

    def test_reads_no_bootc_skips_image_reads(self):
        for stage in ("chain", "commits", "history", "records", "mrs"):
            for r in self.reads(stage, bootc=False):
                blob = json.dumps(r)
                self.assertNotIn(g.D, blob)
                self.assertNotIn(OCI_DROP, blob)
                self.assertNotIn("bootc", blob)
        self.assertTrue(self.reads("records", bootc=False))


class TestCheck(Base):
    def test_main_good_prints_16_pass_and_exit_0(self):
        rc, lines, err = self.lines(["check", self.root])
        self.assertEqual(rc, 0, "\n".join(lines))
        self.assertEqual(err, "")
        self.assertEqual([l.split()[:2] for l in lines[:-1]], [["PASS", n] for n in LINKS])
        self.assertEqual(lines[-1], "TRACE OK 16/16 links  " + SUMMARY)
        self.assertTrue(lines[0].startswith("PASS L1 host  "), lines[0])
        for l in lines[:-1]:
            self.assertTrue(re.match(r"^PASS [LB]\d [a-z]+  .+  \[.+\]$", l), l)

    def test_main_no_bootc_prints_8(self):
        root = g.build(os.path.join(self.tmp, "nb"), bootc=False)
        rc, lines, _ = self.lines(["check", root, "--no-bootc"])
        self.assertEqual(rc, 0, "\n".join(lines))
        self.assertEqual([l.split()[1] for l in lines[:-1]], LINKS[:8])
        self.assertEqual(lines[-1], "TRACE OK 8/8 links  " + SUMMARY)

    def test_main_failed_link_exit_2(self):
        rel = "pilot01/candidates/%s/sha256.txt" % g.B4
        h = self.read(rel).split()[0]
        g.edit(self.root, rel, h, g.flip(h))
        rc, lines, _ = self.lines(["check", self.root])
        self.assertEqual(rc, 2)
        self.assertEqual([l.split()[1] for l in lines if l.startswith("FAIL")], ["L2"])
        self.assertEqual(lines[-1], "TRACE FAILED 1 of 16 links  " + SUMMARY)

    def test_main_unowned_file_exit_2_and_skips(self):
        self.write("pilot01/rpm-qf.rc", "1\n")
        self.write("pilot01/rpm-qf.txt", "file /etc/hostname is not owned by any package\n")
        rc, lines, _ = self.lines(["check", self.root])
        self.assertEqual(rc, 2)
        self.assertEqual([l.split()[1] for l in lines if l.startswith("FAIL")], ["L1"])
        skips = [l for l in lines if l.startswith("SKIP")]
        self.assertEqual(len(skips), 1)
        self.assertIn("L2 to L8, B1 to B8", skips[0])
        self.assertEqual(len(lines), 3)  # FAIL, SKIP, summary
        self.assertIn("not owned by any package", lines[0])

    def test_main_unowned_file_without_bootc_skips_only_the_rpm_links(self):
        root = g.build(os.path.join(self.tmp, "nb"), bootc=False)
        for rel, text in (("pilot01/rpm-qf.rc", "1\n"), ("pilot01/rpm-qf.txt", "not owned by any package\n")):
            with open(os.path.join(root, rel), "w") as f:
                f.write(text)
        rc, lines, _ = self.lines(["check", root, "--no-bootc"])
        self.assertEqual(rc, 2)
        skip = [l for l in lines if l.startswith("SKIP")][0]
        self.assertIn("L2 to L8", skip)
        self.assertNotIn("B1", skip)
        self.assertEqual(lines[-1], "TRACE FAILED 1 of 8 links  " + SUMMARY)

    def test_main_failed_b1_skips_the_rest_of_the_image_chain(self):
        text = self.read("pilot02/bootc-status.json").replace("10.77.0.140:5000", "10.99.0.1:5000")
        self.write("pilot02/bootc-status.json", text)
        rc, lines, _ = self.lines(["check", self.root])
        self.assertEqual(rc, 2)
        self.assertEqual([l.split()[1] for l in lines if l.startswith("FAIL")], ["B1"])
        skips = [l for l in lines if l.startswith("SKIP")]
        self.assertEqual(len(skips), 1)
        self.assertIn("B2 to B8", skips[0])
        self.assertEqual(len([l for l in lines if l.startswith("PASS")]), 8)

    def test_main_fault_exit_1_names_file(self):
        g.drop(self.root, "pilot01/pkg.txt")
        rc, out, err = run_main(["check", self.root])
        self.assertEqual(rc, 1)
        self.assertIn("pilot01/pkg.txt", err)
        self.assertNotIn("Traceback", err)

    def test_summary_says_unsigned(self):
        _, lines, _ = self.lines(["check", self.root])
        self.assertTrue(lines[-1].endswith(SUMMARY), lines[-1])
        g.edit(self.root, "pilot01/rpm-V.rc", "0", "1")
        _, lines, _ = self.lines(["check", self.root])
        self.assertTrue(lines[-1].endswith(SUMMARY), lines[-1])

    def test_l3_line_says_by_time(self):
        _, lines, _ = self.lines(["check", self.root])
        self.assertIn("by time", [l for l in lines if l.startswith("PASS L3 ")][0])
        self.assertIn("by time: first bundle to load D", [l for l in lines if l.startswith("PASS B3 ")][0])

    def test_output_has_no_secret(self):
        for argv in (["check", self.root], ["reads", self.root, "records"],
                     ["reads", self.root, "heads", "--as", "after"]):
            rc, out, err = run_main(argv)
            for bad in SECRETS:
                self.assertNotIn(bad, (out + err).lower(), (argv[0], bad))

    def test_reads_cli_prints_the_json_list(self):
        rc, out, _ = run_main(["reads", self.root, "mrs"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), self.reads("mrs"))
        rc, out, _ = run_main(["reads", self.root, "heads", "--as", "before"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)), 6)
        rc, out, _ = run_main(["reads", self.root, "chain", "--no-bootc"])
        self.assertEqual(json.loads(out), self.reads("chain", bootc=False))

    def test_reads_cli_fault_exit_1(self):
        rc, out, err = run_main(["reads", self.root, "nonsense"])
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("nonsense", err)


class TestLayoutFromMeta(Base):
    """The lab's names live in meta.json, which the playbook writes from the inventory. The helper
    holds none of them, so a missing one is a fault and a changed one changes the reads."""

    def setUp(self):
        super(TestLayoutFromMeta, self).setUp()
        self.meta0 = json.loads(self.read("meta.json"))

    def set_meta(self, **kw):
        doc = dict(self.meta0, **kw)
        self.write("meta.json", json.dumps(doc))

    def test_group_comes_from_meta(self):
        self.set_meta(gitlab_group="other-group")
        paths = [r["path"] for r in self.reads("heads", as_="before")]
        self.assertIn("projects/other-group%2Fmanifests/repository/branches/main", paths)
        self.assertFalse([p for p in paths if "supply-chain" in p])
        for stage in ("chain", "commits", "records", "mrs"):
            gl = [r for r in self.reads(stage) if r["source"] == "gitlab"]
            self.assertTrue(gl, stage)
            for r in gl:
                self.assertTrue(r["path"].startswith("projects/other-group%2F"), r["path"])

    def test_a_nested_group_is_one_encoded_project_path(self):
        self.set_meta(gitlab_group="top/sub")
        self.assertIn("projects/top%2Fsub%2Fmanifests/repository/branches/main",
                      [r["path"] for r in self.reads("heads", as_="before")])

    def test_lock_and_system_manifest_paths_come_from_meta(self):
        self.set_meta(lock_path="locks/a.yaml", system_manifest_path="systems/a.yaml")
        rs = [r for r in self.reads("commits") if "/at/" in r["save"]]
        self.assertTrue(rs)
        for r in rs:
            want = "locks%2Fa.yaml" if r["save"].endswith("lock.yaml") else "systems%2Fa.yaml"
            self.assertIn("/files/" + want + "/raw", r["path"])
            self.assertNotIn("target-a", r["path"])
        self.assertTrue(all("locks%2Fa.yaml" in r["path"] or "systems%2Fa.yaml" in r["path"] for r in rs))

    def test_catalog_dir_comes_from_meta(self):
        self.set_meta(catalog_dir="products")
        cats = [r for r in self.reads("records") if "/catalog/at/" in r["save"]]
        self.assertTrue(cats)
        for r in cats:
            self.assertIn("/files/products%2F", r["path"])
            self.assertNotIn("entries", r["path"])

    def test_a_missing_gitlab_key_is_a_fault_that_names_it(self):
        for key in ("gitlab_group", "lock_path", "system_manifest_path", "catalog_dir"):
            with self.subTest(key=key):
                doc = dict(self.meta0)
                del doc[key]
                self.write("meta.json", json.dumps(doc))
                for stage, kw in (("heads", {"as_": "before"}), ("commits", {})):
                    with self.assertRaises(tc.Fault) as cm:
                        self.reads(stage, **kw)
                    self.assertIn(key, str(cm.exception))
                    self.assertIn("meta.json", str(cm.exception))

    def test_an_unsafe_gitlab_value_is_a_fault(self):
        for key, bad in (("gitlab_group", "a?b"), ("gitlab_group", "../x"), ("lock_path", "/abs.yaml"),
                         ("catalog_dir", "a/../b"), ("system_manifest_path", "a#b")):
            with self.subTest(key=key, bad=bad):
                self.set_meta(**{key: bad})
                with self.assertRaises(tc.Fault) as cm:
                    self.reads("commits")
                self.assertIn(key, str(cm.exception))

    def test_registry_comes_from_meta(self):
        self.set_meta(target_registry="10.99.0.1:5000")
        link = tc.b1_host(tc.Facts(self.root), {})
        self.assertFalse(link.ok)
        self.assertIn("10.99.0.1:5000", link.detail)
        self.set_meta(target_registry="10.77.0.140:5000")
        self.assertTrue(tc.b1_host(tc.Facts(self.root), {}).ok)

    def test_a_missing_registry_is_a_fault_that_names_it(self):
        doc = json.loads(self.read("meta.json"))
        del doc["target_registry"]
        self.write("meta.json", json.dumps(doc))
        with self.assertRaises(tc.Fault) as cm:
            tc.b1_host(tc.Facts(self.root), {})
        self.assertIn("target_registry", str(cm.exception))
        self.assertIn("meta.json", str(cm.exception))

    def test_the_helper_keeps_no_registry_constant(self):
        self.assertFalse(hasattr(tc, "TARGET_REGISTRY"))


class TestCompare(Base):
    def good_pair(self):
        snap = "raw-hosted bundles/x 1\ndocker-hosted v2/y 2\n"
        self.write("snap-before.txt", snap)
        self.write("snap-after.txt", "".join(reversed(snap.splitlines(True))))  # order does not matter
        for name in ("manifests-main", "release-builds", "bundles-vetting", "bundles-main", "bundles-drops",
                     "catalog-main"):
            head = hashlib.sha1(name.encode()).hexdigest()
            for when in ("before", "after"):
                os.makedirs(os.path.join(self.root, "heads", when), exist_ok=True)
                self.write("heads/%s/%s.json" % (when, name), json.dumps({"name": name, "commit": {"id": head}}))

    def test_compare_same_and_different(self):
        self.good_pair()
        rc, out, _ = run_main(["compare", self.root])
        self.assertEqual((rc, out), (0, "SAME\n"))
        self.write("snap-after.txt", "raw-hosted bundles/x 1\ndocker-hosted v2/y 3\n")
        rc, out, _ = run_main(["compare", self.root])
        self.assertEqual(rc, 2)
        self.assertIn("only in snap-before.txt: docker-hosted v2/y 2", out)
        self.assertIn("only in snap-after.txt: docker-hosted v2/y 3", out)
        self.assertNotIn("SAME", out)

    def test_compare_a_moved_branch_head_is_a_difference(self):
        self.good_pair()
        head = hashlib.sha1(b"moved").hexdigest()
        self.write("heads/after/manifests-main.json", json.dumps({"name": "manifests-main", "commit": {"id": head}}))
        diffs = tc.compare(self.root)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertIn("manifests-main", diffs[0])
        self.assertIn(head[:12], diffs[0])

    def test_compare_a_head_in_one_folder_only_is_a_difference(self):
        self.good_pair()
        g.drop(self.root, "heads/after/catalog-main.json")
        diffs = tc.compare(self.root)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertIn("catalog-main", diffs[0])

    def test_compare_a_head_missing_on_both_sides_is_a_difference(self):
        # The same head lacking from both folders must not read as SAME. A read that never saved
        # one head would otherwise hide a moved branch.
        self.good_pair()
        for when in ("before", "after"):
            g.drop(self.root, "heads/%s/catalog-main.json" % when)
        diffs = tc.compare(self.root)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertIn("catalog-main", diffs[0])
        self.assertIn("missing", diffs[0])
        rc, out, _ = run_main(["compare", self.root])
        self.assertEqual(rc, 2)
        self.assertNotIn("SAME", out)

    def test_compare_names_every_expected_head_that_is_missing(self):
        self.good_pair()
        for when in ("before", "after"):
            for name in ("catalog-main", "bundles-drops"):
                g.drop(self.root, "heads/%s/%s.json" % (when, name))
        diffs = tc.compare(self.root)
        self.assertEqual(len(diffs), 2, diffs)
        self.assertTrue(any("catalog-main" in d for d in diffs))
        self.assertTrue(any("bundles-drops" in d for d in diffs))

    def test_compare_no_heads_saved_is_a_difference(self):
        self.good_pair()
        for when in ("before", "after"):
            for n in os.listdir(os.path.join(self.root, "heads", when)):
                os.remove(os.path.join(self.root, "heads", when, n))
        diffs = tc.compare(self.root)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertIn("no branch heads", diffs[0])

    def test_compare_missing_snapshot_is_a_fault(self):
        self.good_pair()
        g.drop(self.root, "snap-after.txt")
        rc, out, err = run_main(["compare", self.root])
        self.assertEqual(rc, 1)
        self.assertIn("snap-after.txt", err)


class TestEachLinkFailsAlone(Base):
    """One character changed in one place. Only the link that owns it may fail, and the run exits 2.

    The install time moves to after bundle -4 finished, so the RPM chain walks bundle -4 and the image
    chain walks bundle -3. Each chain then has its own bundle, builds record, commit list and lock, and
    an edit to one cannot reach the other.
    """

    def variant(self):
        g.edit(self.root, "pilot01/pkg.txt", str(g.INSTALLTIME), str(g.INSTALLTIME + 8 * 3600))

    def setUp(self):
        super(TestEachLinkFailsAlone, self).setUp()
        self.variant()

    def failed(self):
        rc, out, _ = run_main(["check", self.root])
        return rc, [l.split()[1] for l in out.splitlines() if l.startswith("FAIL")], out

    def walk(self, under, tail):
        """The one file under `under` whose path ends with `tail`."""
        hits = []
        for here, _, names in os.walk(os.path.join(self.root, under)):
            for n in names:
                rel = os.path.relpath(os.path.join(here, n), self.root).replace(os.sep, "/")
                if rel.endswith(tail):
                    hits.append(rel)
        self.assertEqual(len(hits), 1, (under, tail, hits))
        return hits[0]

    def flip_in(self, rel, value):
        g.edit(self.root, rel, value, g.flip(value))

    def drop_merge_of_mr15(self, C):
        merge = json.loads(self.read("gitlab/manifests/mr/15.json"))["merge_commit_sha"]
        rel = "gitlab/manifests/commits-%s.json" % C
        self.write(rel, json.dumps([c for c in json.loads(self.read(rel)) if c["id"] != merge]))

    def edit_acq(self, drop, old, new):
        """Edit a drop's acquisition record and put its new hash on SHA256SUMS, so one link fails alone."""
        rec = self.walk("vet-raw/quarantine-raw/drops/" + drop, ".json")
        g.edit(self.root, rec, old, new)
        name = rec.split("/drops/", 1)[1].split("/", 1)[1]
        sums = "vet-raw/quarantine-raw/drops/%s/SHA256SUMS" % drop
        line = [l for l in self.read(sums).splitlines() if l.endswith("  " + name)][0]
        with open(os.path.join(self.root, rec), "rb") as f:
            g.edit(self.root, sums, line, "%s  %s" % (hashlib.sha256(f.read()).hexdigest(), name))

    def vet_copy(self, key, drop):
        return self.walk("gitlab/bundles/vetting/records/sha256/%s/%s/%s" % (key[:2], key, drop), ".json")

    def row_edit(self, link):
        if link == "L1":
            self.flip_in("pilot01/sha256sum.txt", self.read("pilot01/sha256sum.txt").split()[0])
        elif link == "L2":  # the first matched copy sets F, so a change to -4's copy fails L2 and nothing after
            rel = "pilot01/candidates/%s/sha256.txt" % g.B4
            self.flip_in(rel, self.read(rel).split()[0])
        elif link == "L3":
            rel = "import01/imported/%s.json" % g.B4
            self.flip_in(rel, json.loads(self.read(rel))["manifest_sha256"])
        elif link == "L4":
            rel = "gitlab/release/builds/%s.json" % g.B4
            self.flip_in(rel, json.loads(self.read(rel))["manifest_sha256"])
        elif link == "L5":
            self.drop_merge_of_mr15(g.C4)
        elif link == "L6":
            g.edit(self.root, self.vet_copy(g.F, RPM_DROP), '"sha256": "%s"' % g.F, '"sha256": "%s"' % g.flip(g.F))
        elif link == "L7":
            self.edit_acq(RPM_DROP, '"digest": "sha256:%s"' % g.F, '"digest": "sha256:%s"' % g.flip(g.F))
        elif link == "L8":
            self.flip_in("pilot01/keyfiles.txt", self.read("pilot01/keyfiles.txt").split()[0])
        elif link == "B1":
            self.write("pilot02/bootc-status.json",
                       self.read("pilot02/bootc-status.json").replace("10.77.0.140:5000", "10.99.0.1:5000"))
        elif link == "B2":
            self.flip_in("pilot02/skopeo-digest.txt", self.read("pilot02/skopeo-digest.txt").split()[0])
        elif link == "B3":
            rel = "import01/runs/" + [n for n in os.listdir(os.path.join(self.root, "import01/runs"))
                                      if n.startswith(g.B3 + "-")][0]
            rows = [json.loads(l) for l in self.read(rel).splitlines() if l.strip()]
            self.write(rel, "".join(json.dumps(r) + "\n" for r in rows if r["op"] != "tag" or "bootc" not in r["repo"]))
        elif link == "B4":
            g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "open"')
        elif link == "B5":
            self.drop_merge_of_mr15(g.C3)
        elif link == "B6":
            g.edit(self.root, self.vet_copy(g.D, OCI_DROP), '"sha256": "%s"' % g.D, '"sha256": "%s"' % g.flip(g.D))
        elif link == "B7":
            self.edit_acq(OCI_DROP, '"digest": "sha256:%s"' % g.D, '"digest": "sha256:%s"' % g.flip(g.D))
        elif link == "B8":
            rec = self.walk("vet-raw/quarantine-raw/drops/" + OCI_DROP, ".json")
            key = json.loads(self.read(rec))["verification"]["key_sha256"]
            self.edit_acq(OCI_DROP, '"key_sha256": "%s"' % key, '"key_sha256": "%s"' % g.flip(key))
        else:
            self.fail(link)

    def test_variant_base_is_good(self):
        rc, failed, out = self.failed()
        self.assertEqual((rc, failed), (0, []), out)
        lines = out.splitlines()
        self.assertIn(g.B4, [l for l in lines if l.startswith("PASS L3 ")][0])  # the RPM chain walks -4
        self.assertIn(g.B3, [l for l in lines if l.startswith("PASS B3 ")][0])  # the image chain walks -3

    def test_each_link_fails_alone_on_one_char(self):
        for link in LINKS:
            with self.subTest(link=link):
                self.root = g.build(os.path.join(self.tmp, "row-" + link))
                self.variant()
                self.row_edit(link)
                rc, failed, out = self.failed()
                self.assertEqual((rc, failed), (2, [link]), out)


if __name__ == "__main__":
    unittest.main()
