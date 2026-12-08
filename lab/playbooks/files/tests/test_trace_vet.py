"""Tests for trace_chain.py links L5 to L8 (P1-F8-S4, #183): the MRs, the vetting record, the
acquisition record and the vendor key. Run in the job images on the PXE VM.

Every test starts from gate1fix.build(), a copy of real records, changes one thing, and checks which
link fails. Hashes, commits and paths come from the fixtures; a test types only the short ids the
spec names (3e7e6bc5, da54f3bb) and the figures the spec says the nginx record shows.
"""
import hashlib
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

BARE = th.BARE
LINKS = (tc.l1_host, tc.l2_store, tc.l3_import, tc.l4_lock,
         tc.l5_mrs, tc.l6_vetting, tc.l7_acquisition, tc.l8_key)


def run_links(root, upto=8):
    """Run L1 to L<upto> in order on one ctx. Returns (links, ctx)."""
    facts = tc.Facts(root)
    ctx, out = {}, []
    for fn in LINKS[:upto]:
        out.append(fn(facts, ctx))
    return out, ctx


def failed(links):
    return [l.id for l in links if not l.ok]


class Base(th.Base):
    def setUp(self):
        super(Base, self).setUp()
        # Every path below comes from the good run, so a test never types a hash.
        _, ctx = run_links(self.root, upto=4)
        entry = ctx["lock_entry"]
        self.F, self.entry = g.F, entry
        self.drop, self.record = entry["drop"], entry["record"]
        path_hash = self.record[len("records/sha256/%s/%s." % (g.F, self.drop)):-len(".json")]
        self.bundle_copy = "target-raw/bundles/%s/vetting/%s.json" % (g.B3, g.F)
        self.approved = "vet-raw/approved-raw/" + self.record
        self.branch = "gitlab/bundles/vetting/records/sha256/%s/%s/%s/%s.json" % (g.F[:2], g.F, self.drop, path_hash)
        vet = json.loads(self.read(self.bundle_copy))
        self.vet = vet
        self.acq = "vet-raw/quarantine-raw/drops/%s/%s" % (self.drop, vet["record_path"])
        self.sums = "vet-raw/quarantine-raw/drops/%s/SHA256SUMS" % self.drop
        self.catalog = "gitlab/catalog/at/%s/%s.yaml" % (vet["catalog_commit"], vet["product_id"])
        self.commits = "gitlab/manifests/commits-%s.json" % g.C3

    def sha(self, rel):
        with open(os.path.join(self.root, rel), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def reseal(self):
        """Put the acquisition record's new hash on its SHA256SUMS line, so a test edits one link only."""
        path = self.vet["record_path"]
        old = [l for l in self.read(self.sums).splitlines() if l.endswith("  " + path)][0]
        g.edit(self.root, self.sums, old, "%s  %s" % (self.sha(self.acq), path))

    def rewrite(self, rel, fn):
        doc = json.loads(self.read(rel))
        fn(doc)
        self.write(rel, json.dumps(doc, indent=1) + "\n")

    def commit_id(self, short):
        return [c["id"] for c in json.loads(self.read(self.commits)) if c["id"].startswith(short)][0]

    def mr_json(self, n):
        return json.loads(self.read("gitlab/manifests/mr/%d.json" % n))


class TestHelpers(unittest.TestCase):
    def test_first_commit_holding_takes_oldest_by_date_then_list_order(self):
        commits = [{"id": "c", "committed_date": "2026-11-30T07:00:00.000+00:00"},
                   {"id": "b2", "committed_date": "2026-11-29T07:00:00.000+00:00"},
                   {"id": "b1", "committed_date": "2026-11-29T07:00:00.000+00:00"},
                   {"id": "a", "committed_date": "2026-11-28T07:00:00.000+02:00"}]
        # "a" is 05:00Z on the 28th, so it is the oldest; between b2 and b1, b1 is later in the list.
        seen = []

        def test(facts, sha):
            seen.append(sha)
            return sha in ("b1", "b2", "c")
        self.assertEqual(tc.first_commit_holding(None, commits, test), "b1")
        self.assertEqual(seen, ["a", "b1"])
        self.assertIsNone(tc.first_commit_holding(None, commits, lambda f, s: False))

    def test_first_commit_holding_refuses_a_date_it_cannot_read(self):
        with self.assertRaises(tc.Fault):
            tc.first_commit_holding(None, [{"id": "a", "committed_date": "yesterday"}], lambda f, s: True)

    def test_strip_approval_removes_only_approval(self):
        rec = {"approval": {"x": 1}, "verdict": "passed"}
        self.assertEqual(tc.strip_approval(rec), {"verdict": "passed"})
        self.assertIn("approval", rec)

    def test_key_ids_gives_short_and_long_in_lower_case(self):
        fp = "ABCDEF0123456789" + "0123456789ABCDEF" + "89ABCDEF"
        self.assertEqual(tc.key_ids(fp), ("89abcdef", "89abcdef89abcdef"))
        self.assertEqual(tc.key_ids(fp.lower()), tc.key_ids(fp))

    def test_key_ids_v6_come_from_the_head(self):
        fp = "A1B2C3D4E5F60718" + "293A4B5C6D7E8F90" + "0123456789ABCDEF" + "FEDCBA9876543210"
        self.assertEqual(tc.key_ids(fp), ("e5f60718", "a1b2c3d4e5f60718"))
        self.assertEqual(tc.key_ids(fp.lower()), tc.key_ids(fp))

    def test_pin_regex_takes_40_and_64_hex(self):
        self.assertTrue(tc._PIN.match("A" * 40))
        self.assertTrue(tc._PIN.match("A" * 64))
        for bad in ("A" * 41, "A" * 50, "a" * 40, "A" * 63, ""):
            self.assertFalse(tc._PIN.match(bad), bad)

    def test_short_never_raises_on_a_value_that_is_not_text(self):
        # A fact file may hold a number or null where text is expected. The message is ugly but not a traceback.
        self.assertEqual(tc._short(1234567890123456, 4), "1234")
        self.assertEqual(tc._short(None), "none")
        self.assertEqual(tc._short("abcdef", 3), "abc")


class TestGood(Base):
    def test_good_vet_links_pass(self):
        links, ctx = run_links(self.root)
        self.assertEqual([(l.id, l.name, l.ok) for l in links],
                         [("L1", "host", True), ("L2", "store", True), ("L3", "import", True),
                          ("L4", "lock", True), ("L5", "manifests", True), ("L6", "vetting", True),
                          ("L7", "acquisition", True), ("L8", "key", True)],
                         [l.detail for l in links])
        self.assertEqual(ctx["vet_record"]["subject"]["sha256"], g.F)
        self.assertEqual(ctx["acq_record"]["digest"], "sha256:" + g.F)
        for l in links[4:]:
            self.assertTrue(l.shown_by, l.id)
            self.assertIsNone(BARE.search(l.detail), l.detail)
            self.assertIsNone(BARE.search(l.shown_by), l.shown_by)

    def test_missing_earlier_value_blocks_with_the_owner_named(self):
        ctx = {}
        facts = tc.Facts(self.root)
        self.assertEqual(tc.l5_mrs(facts, ctx).detail, "needs L2, L4")
        self.assertEqual(tc.l6_vetting(facts, ctx).detail, "needs L2, L3, L4")
        self.assertEqual(tc.l7_acquisition(facts, ctx).detail, "needs L2, L6")
        self.assertEqual(tc.l8_key(facts, ctx).detail, "needs L4, L6, L7")


class TestL5(Base):
    def test_l5_uses_first_commit_with_F_not_lock_commit(self):
        links, ctx = run_links(self.root, upto=5)
        self.assertTrue(links[4].ok, links[4].detail)
        self.assertTrue(g.C3.startswith("237a40e1"))  # the lock commit is the merge of MR !17
        self.assertIn("3e7e6bc5", links[4].detail)
        self.assertIn("MR !15", links[4].detail)
        self.assertNotIn("!17", links[4].detail)
        self.assertEqual(ctx["mr_F"]["iid"], 15)
        self.assertEqual(ctx["mr_F"]["commit"], self.commit_id("3e7e6bc5"))

    def test_l5_lock_404_before_creation_is_not_fault(self):
        early = self.commit_id("da54f3bb")
        rel = "gitlab/manifests/at/%s/lock.yaml.status" % early
        self.assertEqual(self.read(rel).strip(), "404")
        links, _ = run_links(self.root, upto=5)
        self.assertTrue(links[4].ok, links[4].detail)

    def test_l5_other_http_status_on_a_lock_is_fault(self):
        rel = "gitlab/manifests/at/%s/lock.yaml" % self.commit_id("3e7e6bc5")
        self.write(rel, "")
        self.write(rel + ".status", "500\n")
        with self.assertRaises(tc.Fault) as cm:
            run_links(self.root, upto=5)
        self.assertIn("HTTP status 500", str(cm.exception))

    def test_l5_full_page_is_fault(self):
        def pad(doc):
            doc.extend([doc[-1]] * (100 - len(doc)))
        self.rewrite(self.commits, pad)
        self.assertEqual(len(json.loads(self.read(self.commits))), 100)
        with self.assertRaises(tc.Fault) as cm:
            run_links(self.root, upto=5)
        self.assertIn("100", str(cm.exception))
        self.assertIn(self.commits, str(cm.exception))

    def test_l5_mr_not_merged_fails(self):
        g.edit(self.root, "gitlab/manifests/mr/15.json", '"state": "merged"', '"state": "opened"')
        links, _ = run_links(self.root, upto=5)
        self.assertEqual(failed(links), ["L5"], [l.detail for l in links])
        self.assertIn("not merged", links[4].detail)

    def test_l5_mr_target_not_main_fails(self):
        g.edit(self.root, "gitlab/manifests/mr/15.json", '"target_branch": "main"', '"target_branch": "dev"')
        links, _ = run_links(self.root, upto=5)
        self.assertEqual(failed(links), ["L5"], [l.detail for l in links])
        self.assertIn("main", links[4].detail)

    def test_l5_merge_commit_not_ancestor_fails(self):
        merge = self.mr_json(15)["merge_commit_sha"]
        listed = json.loads(self.read(self.commits))
        self.write(self.commits, json.dumps([c for c in listed if c["id"] != merge]))
        self.assertNotIn(merge, [c["id"] for c in json.loads(self.read(self.commits))])
        links, _ = run_links(self.root, upto=5)
        self.assertEqual(failed(links), ["L5"], [l.detail for l in links])
        self.assertIn("ancestor", links[4].detail)

    def test_l5_commit_with_no_mr_fails(self):
        self.write("gitlab/manifests/commit-mrs/%s.json" % self.commit_id("3e7e6bc5"), "[]\n")
        links, _ = run_links(self.root, upto=5)
        self.assertEqual(failed(links), ["L5"], [l.detail for l in links])
        self.assertIn("no merge request", links[4].detail)

    def test_l5_no_approvals_is_a_note(self):
        links, _ = run_links(self.root, upto=5)
        self.assertTrue(links[4].ok)
        self.assertIn("approvals: none recorded", links[4].detail)

    def test_l5_names_an_approver_when_there_is_one(self):
        self.write("gitlab/manifests/mr/15-approvals.json",
                   json.dumps({"approved": True, "approved_by": [{"user": {"username": "carol"}}]}))
        links, _ = run_links(self.root, upto=5)
        self.assertTrue(links[4].ok, links[4].detail)
        self.assertIn("approvals: carol", links[4].detail)

    def test_l5_product_line_mr_is_mr_1(self):
        links, ctx = run_links(self.root, upto=5)
        self.assertEqual(ctx["mr_product"]["iid"], 1)
        self.assertEqual(ctx["mr_product"]["commit"], self.commit_id("da54f3bb"))
        self.assertIn("da54f3bb", links[4].detail)
        self.assertIn("MR !1 ", links[4].detail)
        self.assertIn("almalinux-10-appstream", links[4].detail)

    def test_l5_prints_mr_facts(self):
        links, _ = run_links(self.root, upto=5)
        mr = self.mr_json(15)
        d = links[4].detail
        self.assertIn(mr["web_url"], d)
        self.assertIn(mr["author"]["username"], d)
        self.assertIn("merged by " + mr["merged_by"]["username"], d)
        self.assertIn(mr["merged_at"], d)
        self.assertIn("pipeline %d %s" % (mr["head_pipeline"]["id"], mr["head_pipeline"]["status"]), d)
        self.assertIn(mr["head_pipeline"]["web_url"], d)

    def test_l5_product_never_listed_fails(self):
        for c in json.loads(self.read(self.commits)):
            rel = "gitlab/manifests/at/%s/target-a.yaml" % c["id"]
            self.write(rel, self.read(rel).replace("catalog: almalinux-10-appstream\n", "catalog: other-product\n"))
        links, ctx = run_links(self.root, upto=5)
        self.assertFalse(links[4].ok)
        self.assertIn("almalinux-10-appstream", links[4].detail)
        self.assertIsNone(ctx["mr_product"])

    def test_l4_entry_without_record_leaves_l5_unblocked_and_l6_on_its_own_reason(self):
        g.edit(self.root, "gitlab/manifests/at/%s/lock.yaml" % g.C3, "        record: %s\n" % self.record, "")
        links, _ = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L4", "L6"], [l.detail for l in links])
        self.assertTrue(links[4].ok, links[4].detail)
        self.assertNotIn("needs", links[5].detail)
        self.assertIn("no drop or record path", links[5].detail)


class TestL6(Base):
    def test_l6_bundle_copy_hash_one_char_fails(self):
        g.edit(self.root, self.bundle_copy, '"vetted_at": "2026-11-29T18:39:39Z"', '"vetted_at": "2026-11-29T18:39:38Z"')
        links, ctx = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("BUNDLE-MANIFEST", links[5].detail)
        self.assertIn("vet_record", ctx)  # kept for the later links although L6 failed

    def test_l6_approved_differs_from_bundle_fails(self):
        g.edit(self.root, self.approved, '"vetted_at": "2026-11-29T18:39:39Z"', '"vetted_at": "2026-11-29T18:39:38Z"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("approved-raw copy", links[5].detail)

    def test_l6_approved_equals_vetting_plus_approval(self):
        g.edit(self.root, self.branch, '"vetted_at": "2026-11-29T18:39:39Z"', '"vetted_at": "2026-11-29T18:39:38Z"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("vetting branch", links[5].detail)

    def test_l6_branch_copy_that_carries_an_approval_fails(self):
        self.rewrite(self.branch, lambda doc: doc.update(approval={"approved_by": {"login": "root"}}))
        links, _ = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])

    def test_l6_approved_copy_without_approval_fails(self):
        # Both copies lose the approval, so they still equal each other. The branch copy never had one.
        for rel in (self.bundle_copy, self.approved):
            self.rewrite(rel, lambda doc: doc.pop("approval"))
        links, _ = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("no approval", links[5].detail)

    def test_l6_subject_sha_one_char_fails(self):
        g.edit(self.root, self.branch, '"sha256": "%s"' % g.F, '"sha256": "%s"' % g.flip(g.F))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("subject.sha256", links[5].detail)

    def test_l6_verdict_not_passed_fails(self):
        g.edit(self.root, self.branch, '"verdict": "passed"', '"verdict": "failed"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("verdict", links[5].detail)

    def test_l6_drop_differs_from_lock_fails(self):
        g.edit(self.root, self.branch, '"drop": "%s"' % self.drop, '"drop": "drop-20261126-999-rpm"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("drop", links[5].detail)

    def test_l6_product_id_differs_from_lock_fails(self):
        g.edit(self.root, self.branch, '"product_id": "%s"' % self.vet["product_id"], '"product_id": "epel-10"')
        links, _ = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn("product_id", links[5].detail)

    def test_l6_missing_approved_copy_fails_and_names_the_path(self):
        g.drop(self.root, self.approved)
        links, _ = run_links(self.root, upto=6)
        self.assertEqual(failed(links), ["L6"], [l.detail for l in links])
        self.assertIn(self.approved, links[5].detail)

    def test_l6_missing_bundle_copy_fails_and_blocks_l7(self):
        g.drop(self.root, self.bundle_copy)
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L6", "L7", "L8"], [l.detail for l in links])
        self.assertNotIn("vet_record", ctx)
        self.assertEqual(links[6].detail, "needs L6")

    def test_l6_prints_decision_counts_and_approver(self):
        links, ctx = run_links(self.root, upto=6)
        d = links[5].detail
        self.assertIn("Decision: approval.", d)
        self.assertIn("5 CRITICAL", d)
        self.assertIn("12 HIGH", d)
        self.assertIn("Approved by root at", d)
        self.assertIn(self.vet["approval"]["approved_at"], d)

    def test_l6_counts_come_from_the_gated_list(self):
        def one_more_critical(doc):
            doc["analysis"]["gated"].append({"fix": "fixed", "id": "CVE-0", "package": "x",
                                             "severity": "CRITICAL", "version": "1"})
        for rel in (self.branch, self.bundle_copy, self.approved):
            self.rewrite(rel, one_more_critical)
        links, _ = run_links(self.root, upto=6)
        self.assertIn("6 CRITICAL", links[5].detail)


class TestL7(Base):
    def test_l7_record_hash_on_sums_line(self):
        g.edit(self.root, self.acq, '"acquired_at": "2026-11-26T20:05:37Z"', '"acquired_at": "2026-11-26T20:05:38Z"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])
        self.assertIn("SHA256SUMS", links[6].detail)

    def test_l7_digest_one_char_fails(self):
        g.edit(self.root, self.acq, '"digest": "sha256:%s"' % g.F, '"digest": "sha256:%s"' % g.flip(g.F))
        self.reseal()
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])
        self.assertIn("digest", links[6].detail)

    def test_l7_content_line_missing_fails(self):
        line = [l for l in self.read(self.sums).splitlines() if l.startswith(g.F)][0]
        g.edit(self.root, self.sums, line + "\n", "")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])
        self.assertIn(self.vet["subject"]["drop_path"], links[6].detail)

    def test_l7_content_line_with_another_hash_fails(self):
        g.edit(self.root, self.sums, g.F + "  " + self.vet["subject"]["drop_path"],
               g.flip(g.F) + "  " + self.vet["subject"]["drop_path"])
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])

    def test_l7_product_id_differs_fails(self):
        g.edit(self.root, self.acq, '"product_id": "%s"' % self.vet["product_id"], '"product_id": "epel-10"')
        self.reseal()
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])
        self.assertIn("product_id", links[6].detail)

    def test_l7_missing_record_fails_and_names_the_path(self):
        g.drop(self.root, self.acq)
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L7", "L8"], [l.detail for l in links])
        self.assertIn(self.acq, links[6].detail)
        self.assertNotIn("acq_record", ctx)

    def test_l7_missing_sums_fails_and_names_the_path(self):
        g.drop(self.root, self.sums)
        links, _ = run_links(self.root, upto=7)
        self.assertEqual(failed(links), ["L7"], [l.detail for l in links])
        self.assertIn(self.sums, links[6].detail)

    def test_l7_record_path_that_is_not_plain_fails_with_a_reason(self):
        # reads() and check() share one rule, so a bad path fails L7 clearly and is never joined to a drop path.
        for bad in ("../x", "records/rpm/a?b.json", "records/rpm/%2e%2e/b.json", "/records/rpm/b.json",
                    "records/rpm/./b.json"):
            with self.subTest(record_path=bad):
                self.rewrite(self.bundle_copy, lambda d: d.update(record_path=bad))
                links, _ = run_links(self.root, upto=7)
                self.assertFalse(links[6].ok)
                self.assertIn("plain relative path", links[6].detail)
                self.assertIn(repr(bad), links[6].detail)

    def test_l7_prints_source(self):
        links, _ = run_links(self.root, upto=7)
        rec = json.loads(self.read(self.acq))
        d = links[6].detail
        self.assertIn("source_url", d)
        self.assertIn(rec["source_url"], d)
        self.assertIn("acquired_at", d)
        self.assertIn(rec["acquired_at"], d)
        self.assertIn("nevra", d)
        self.assertIn(rec["nevra"], d)
        self.assertIn(rec["job"]["job_url"], d)
        self.assertIn(str(rec["job"]["job_id"]), d)


class TestL8(Base):
    def edit_acq(self, old, new):
        g.edit(self.root, self.acq, old, new)
        self.reseal()

    def fingerprint(self):
        return re.search(r"gpg_fingerprint: ([0-9A-F]{40})", self.read(self.catalog)).group(1)

    def test_l8_fingerprint_one_char_fails(self):
        fp = self.fingerprint()
        g.edit(self.root, self.catalog, "gpg_fingerprint: " + fp, "gpg_fingerprint: " + g.flip(fp))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("catalog", links[7].detail)

    def test_l8_key_id_mismatch_fails(self):
        kid = json.loads(self.read(self.acq))["verification"]["key_id"]
        self.edit_acq('"key_id": "%s"' % kid, '"key_id": "%s"' % g.flip(kid))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("key_id", links[7].detail)

    def test_l8_rpm_Kv_key_id_mismatch_fails(self):
        kv = "pilot01/candidates/%s/kv.txt" % g.B3
        _, ctx = run_links(self.root, upto=2)
        old = "Header V4 RSA/SHA256 Signature, key ID %s" % ctx["kv_keyid"]
        g.edit(self.root, kv, old, old.replace(ctx["kv_keyid"], g.flip(ctx["kv_keyid"])))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("rpm -Kv", links[7].detail)

    def test_l8_sigpgp_mismatch_fails(self):
        _, ctx = run_links(self.root, upto=1)
        g.edit(self.root, "pilot01/pkg.txt", "Key ID " + ctx["sigpgp_keyid"], "Key ID " + g.flip(ctx["sigpgp_keyid"]))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("SIGPGP", links[7].detail)

    def test_l8_sigpgp_with_only_the_short_id_fails(self):
        # A short id is ambiguous. SIGPGP must give the whole 16 digits, and rpm -Kv only 8.
        _, ctx = run_links(self.root, upto=1)
        g.edit(self.root, "pilot01/pkg.txt", "Key ID " + ctx["sigpgp_keyid"], "Key ID " + ctx["sigpgp_keyid"][-8:])
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("SIGPGP", links[7].detail)

    def test_l8_rpm_Kv_with_the_long_id_fails(self):
        kv = "pilot01/candidates/%s/kv.txt" % g.B3
        _, ctx = run_links(self.root, upto=2)
        long_id = "dee5c11c" + ctx["kv_keyid"]
        old = "Header V4 RSA/SHA256 Signature, key ID %s" % ctx["kv_keyid"]
        g.edit(self.root, kv, old, old.replace(ctx["kv_keyid"], long_id))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("rpm -Kv", links[7].detail)

    def test_l8_no_installed_key_id_fails_without_a_needs(self):
        _, ctx = run_links(self.root, upto=1)
        g.edit(self.root, "pilot01/pkg.txt", ", Key ID " + ctx["sigpgp_keyid"], "")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertNotIn("needs", links[7].detail)

    def test_l8_keyfile_sha_one_char_fails(self):
        keyfile_hash = self.read("pilot01/keyfiles.txt").split()[0]
        g.edit(self.root, "pilot01/keyfiles.txt", keyfile_hash, g.flip(keyfile_hash))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("key file", links[7].detail)

    def test_l8_empty_from_repo_fails(self):
        # dnf repoquery --cacheonly gives nothing when the pilot's cache is empty. L8 must fail, not pass.
        repo = self.read("pilot01/from_repo.txt")
        self.assertTrue(repo.strip())
        g.edit(self.root, "pilot01/from_repo.txt", repo, "\n")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("dnf cache is empty or repoquery failed (rc 0)", links[7].detail)

    def test_l8_repoquery_rc_not_zero_fails(self):
        # A failed repoquery may still print a repo id. A non-zero rc means the text can't be trusted.
        self.assertEqual(self.read("pilot01/from_repo.rc").strip(), "0")
        g.edit(self.root, "pilot01/from_repo.rc", "0\n", "1\n")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("dnf cache is empty or repoquery failed (rc 1)", links[7].detail)

    def test_l8_method_other_fails(self):
        self.edit_acq('"method": "gpg"', '"method": "sha256"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn("method", links[7].detail)

    def test_l8_result_not_verified_fails(self):
        self.edit_acq('"result": "verified"', '"result": "https-only"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])

    def test_l8_repo_metadata_method_passes(self):
        self.edit_acq('"method": "gpg"', '"method": "repo-metadata"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), [], [l.detail for l in links])
        self.assertIn("repo-metadata", links[7].detail)

    def test_l8_repo_metadata_without_pinned_key_or_fingerprint_fails(self):
        def strip(doc):
            doc["verification"]["method"] = "repo-metadata"
            del doc["verification"]["key_fingerprint"]
            doc["repo_metadata"]["signature"] = "other-key"
        self.rewrite(self.acq, strip)
        self.reseal()
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])

    def test_l8_reads_vetting_catalog_commit(self):
        acq_commit = json.loads(self.read(self.acq))["catalog_commit"]
        self.assertNotEqual(acq_commit, self.vet["catalog_commit"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "gitlab/catalog/at", acq_commit)))
        links, _ = run_links(self.root)
        self.assertTrue(links[7].ok, links[7].detail)
        self.assertIn(self.vet["catalog_commit"][:8], links[7].detail)
        self.assertNotIn(acq_commit[:8], links[7].detail)
        g.drop(self.root, self.catalog)
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L8"], [l.detail for l in links])
        self.assertIn(self.vet["catalog_commit"], links[7].detail)

    def test_l8_prints_method_and_key_ids(self):
        links, ctx = run_links(self.root)
        d = links[7].detail
        self.assertIn("method gpg", d)
        self.assertIn(self.fingerprint(), d)
        self.assertIn(ctx["kv_keyid"], d)
        self.assertIn(ctx["sigpgp_keyid"], d)


if __name__ == "__main__":
    unittest.main()
