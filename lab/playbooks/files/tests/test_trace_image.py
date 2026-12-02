"""Tests for trace_chain.py links B1 to B8 (P1-F8-S4, #183): the bootc image chain. Run in the job
images on the PXE VM.

Every test starts from gate1fix.build(), a copy of real records, changes one thing, and checks which
link fails. Digests, commits and paths come from the fixtures. A test types only the short ids the
spec names (3e7e6bc5, MR !15) and the tag the pilot boots (stable).
"""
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

BLINKS = (tc.b1_host, tc.b2_store, tc.b3_import, tc.b4_lock,
          tc.b5_mrs, tc.b6_vetting, tc.b7_acquisition, tc.b8_key)
STATUS = "pilot02/bootc-status.json"
SKOPEO = "pilot02/skopeo-digest.txt"
REGISTRY = "10.77.0.140:5000"


def run_b(root, upto=8):
    """Run B1 to B<upto> in order on one ctx. Returns (links, ctx)."""
    facts = tc.Facts(root)
    ctx, out = {}, []
    for fn in BLINKS[:upto]:
        out.append(fn(facts, ctx))
    return out, ctx


def failed(links):
    return [l.id for l in links if not l.ok]


class Base(th.Base):
    def setUp(self):
        super(Base, self).setUp()
        _, ctx = run_b(self.root, upto=4)
        entry = ctx["image_entry"]
        self.entry = entry
        self.drop, self.record = entry["drop"], entry["record"]
        self.bundle_copy = "target-raw/bundles/%s/vetting/%s.json" % (g.B3, g.D)
        self.approved = "vet-raw/approved-raw/" + self.record
        path_hash = self.record[len("records/sha256/%s/%s." % (g.D, self.drop)):-len(".json")]
        self.branch = "gitlab/bundles/vetting/records/sha256/%s/%s/%s/%s.json" % (g.D[:2], g.D, self.drop, path_hash)
        self.vet = json.loads(self.read(self.bundle_copy))
        self.acq = "vet-raw/quarantine-raw/drops/%s/%s" % (self.drop, self.vet["record_path"])
        self.sums = "vet-raw/quarantine-raw/drops/%s/SHA256SUMS" % self.drop
        self.catalog = "gitlab/catalog/at/%s/%s.yaml" % (self.vet["catalog_commit"], self.vet["product_id"])
        self.lock = "gitlab/manifests/at/%s/lock.yaml" % g.C3
        self.commits = "gitlab/manifests/commits-%s.json" % g.C3
        self.index = self.vet["catalog_match"]["value"][len("sha256:"):]

    def sub(self, rel, old, new):
        """Replace every `old`, for a value the file holds more than once."""
        text = self.read(rel)
        self.assertIn(old, text)
        self.write(rel, text.replace(old, new))

    def rewrite(self, rel, fn):
        doc = json.loads(self.read(rel))
        fn(doc)
        self.write(rel, json.dumps(doc, indent=1) + "\n")

    def reseal(self):
        """Put the acquisition record's new hash on its SHA256SUMS line, so a test edits one link only."""
        import hashlib
        path = self.vet["record_path"]
        old = [l for l in self.read(self.sums).splitlines() if l.endswith("  " + path)][0]
        with open(os.path.join(self.root, self.acq), "rb") as f:
            new = hashlib.sha256(f.read()).hexdigest()
        g.edit(self.root, self.sums, old, "%s  %s" % (new, path))

    def edit_acq(self, old, new):
        g.edit(self.root, self.acq, old, new)
        self.reseal()


class TestGood(Base):
    def test_good_image_links_pass(self):
        links, ctx = run_b(self.root)
        self.assertEqual([(l.id, l.name, l.ok) for l in links],
                         [("B1", "host", True), ("B2", "store", True), ("B3", "import", True),
                          ("B4", "lock", True), ("B5", "manifests", True), ("B6", "vetting", True),
                          ("B7", "acquisition", True), ("B8", "key", True)],
                         [l.detail for l in links])
        self.assertEqual(ctx["D"], g.D)
        self.assertEqual(ctx["BI"], g.B3)
        self.assertEqual(ctx["CI"], g.C3)
        self.assertEqual(ctx["index_digest"], self.index)
        self.assertNotEqual(ctx["index_digest"], g.D)

    def test_every_link_shows_where_it_read(self):
        links, _ = run_b(self.root)
        for l in links:
            self.assertTrue(l.shown_by, l.id)

    def test_good_run_never_prints_a_bare_manifest_hash_name(self):
        links, _ = run_b(self.root)
        for l in links:
            self.assertIsNone(th.BARE.search(l.detail), l.detail)
            self.assertIsNone(th.BARE.search(l.shown_by), l.shown_by)

    def test_missing_earlier_value_blocks_with_the_owner_named(self):
        g.edit(self.root, STATUS, "sha256:" + g.D, "sha256:" + g.D[:-1] + "g")
        links, ctx = run_b(self.root)
        self.assertEqual(failed(links), ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8"])
        self.assertEqual(links[1].detail, "needs B1")
        self.assertEqual(links[3].detail, "needs B1, B3")
        self.assertNotIn("D", ctx)


class TestB1(Base):
    def test_b1_digest_one_char_fails(self):
        # A character that is not a hex digit leaves no usable D, so later links say what they need.
        g.edit(self.root, STATUS, "sha256:" + g.D, "sha256:" + g.D[:-1] + "g")
        links, ctx = run_b(self.root, upto=2)
        self.assertFalse(links[0].ok)
        self.assertIn("imageDigest", links[0].detail)
        self.assertNotIn("D", ctx)

    def test_b1_foreign_registry_fails(self):
        self.sub(STATUS, REGISTRY, "10.99.0.1:5000")
        links, ctx = run_b(self.root, upto=2)
        self.assertEqual(failed(links), ["B1"], [l.detail for l in links])
        self.assertIn(REGISTRY, links[0].detail)
        self.assertEqual(ctx["D"], g.D)  # found, even though the compare failed

    def test_b1_detail_says_tag(self):
        links, ctx = run_b(self.root, upto=1)
        self.assertTrue(links[0].ok, links[0].detail)
        self.assertIn("the tag :stable", links[0].detail)
        self.assertEqual(ctx["tag"], "stable")
        self.assertIn(REGISTRY, links[0].detail)

    def test_b1_ref_without_a_tag_fails(self):
        self.sub(STATUS, "almalinux-bootc-10.3:stable", "almalinux-bootc-10.3")
        links, _ = run_b(self.root, upto=1)
        self.assertFalse(links[0].ok)
        self.assertIn("no tag", links[0].detail)

    def test_b1_no_booted_image_is_a_fault(self):
        self.write(STATUS, json.dumps({"status": {"booted": None}}))
        with self.assertRaises(tc.Fault) as cm:
            run_b(self.root, upto=1)
        self.assertIn(STATUS, str(cm.exception))


class TestB2(Base):
    def test_b2_hash_one_char_fails(self):
        h = self.read(SKOPEO).split()[0]
        g.edit(self.root, SKOPEO, h, g.flip(h))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B2"], [l.detail for l in links])
        self.assertIn("skopeo", links[1].detail)

    def test_b2_prints_the_tag_hash_as_a_note(self):
        links, _ = run_b(self.root, upto=2)
        self.assertIn("The tag :stable hashes to", links[1].detail)
        h = self.read("pilot02/skopeo-tag.txt").split()[0]
        g.edit(self.root, "pilot02/skopeo-tag.txt", h, g.flip(h))
        links, _ = run_b(self.root, upto=2)
        self.assertTrue(links[1].ok, links[1].detail)  # a note, never a compare
        self.assertIn("not the same", links[1].detail)


class TestB3(Base):
    def test_b3_first_bundle_to_load_D(self):
        links, ctx = run_b(self.root, upto=3)
        self.assertTrue(links[2].ok, links[2].detail)
        self.assertEqual(ctx["BI"], g.B3)
        self.assertIn("by time: first bundle to load D", links[2].detail)
        self.assertIn("old: null", links[2].detail)

    def test_b3_first_means_by_finish_time_not_journal_order(self):
        lines = self.read("import01/journal.jsonl").splitlines()
        self.write("import01/journal.jsonl", "\n".join(reversed(lines)) + "\n")
        links, ctx = run_b(self.root, upto=3)
        self.assertTrue(links[2].ok, links[2].detail)
        self.assertEqual(ctx["BI"], g.B3)

    def test_b3_no_tag_line_fails(self):
        rel = self.runs3()
        rows = [json.loads(l) for l in self.read(rel).splitlines() if l.strip()]
        self.write(rel, "".join(json.dumps(r) + "\n" for r in rows if r["op"] != "tag" or "almalinux" not in r["repo"]))
        links, ctx = run_b(self.root, upto=3)
        self.assertEqual(failed(links), ["B3"], [l.detail for l in links])
        self.assertIn("tag", links[2].detail)
        self.assertEqual(ctx["BI"], g.B3)  # the bundle that loaded D is still known

    def test_b3_no_bundle_loaded_D_fails_and_blocks_b4(self):
        for b in (g.B3, g.B4):
            rel = [n for n in os.listdir(os.path.join(self.root, "import01/runs")) if n.startswith(b + "-")][0]
            self.sub("import01/runs/" + rel, "sha256:" + g.D, "sha256:" + g.flip(g.D))
        links, ctx = run_b(self.root, upto=4)
        self.assertEqual(failed(links), ["B3", "B4"])
        self.assertEqual(links[3].detail, "needs B3")
        self.assertNotIn("BI", ctx)

    def test_b3_unreadable_bundle_name_is_a_fault(self):
        self.sub("import01/journal.jsonl", '"bundle": "%s", "manifest_sha256": "%s", "result": "imported"'
                 % (g.B3, json.loads(self.read("import01/imported/%s.json" % g.B3))["manifest_sha256"]),
                 '"bundle": "../x", "manifest_sha256": "x", "result": "imported"')
        with self.assertRaises(tc.Fault):
            run_b(self.root, upto=3)


class TestB4(Base):
    def lock_text(self):
        return self.read(self.lock)

    def test_b4_names_the_entry_drop_and_record(self):
        links, ctx = run_b(self.root, upto=4)
        self.assertTrue(links[3].ok, links[3].detail)
        self.assertIn(self.drop, links[3].detail)
        self.assertIn("amd64", links[3].detail)
        self.assertEqual(ctx["image_entry"]["digest"], "sha256:" + g.D)
        self.assertEqual(ctx["image_entry"]["catalog"], "almalinux-bootc-10.3")

    def test_b4_no_image_entry_fails(self):
        g.edit(self.root, self.lock, "digest: sha256:" + g.D, "digest: sha256:" + g.flip(g.D))
        links, ctx = run_b(self.root, upto=4)
        self.assertFalse(links[3].ok)
        self.assertIn("does not list D", links[3].detail)
        self.assertNotIn("image_entry", ctx)

    def test_b4_platform_differs_fails(self):
        text = self.lock_text()
        new = re.sub(r"platform: linux/amd64(\s+digest: sha256:%s)" % g.D, r"platform: linux/arm64\1", text)
        self.assertNotEqual(new, text)
        self.write(self.lock, new)
        links, _ = run_b(self.root, upto=4)
        self.assertFalse(links[3].ok)
        self.assertIn("platform", links[3].detail)
        self.assertIn("linux/arm64", links[3].detail)

    def test_b4_entry_with_an_index_digest_fails(self):
        text = self.lock_text()
        new = re.sub(r"(\n(\s+)digest: sha256:%s)" % g.D, r"\1\n\2index_digest: sha256:%s" % self.index, text)
        self.assertNotEqual(new, text)
        self.write(self.lock, new)
        links, _ = run_b(self.root, upto=4)
        self.assertFalse(links[3].ok)
        self.assertIn("index_digest", links[3].detail)

    def test_b4_entry_without_a_record_fails(self):
        g.edit(self.root, self.lock, "record: " + self.record, "record: ''")
        links, _ = run_b(self.root, upto=4)
        self.assertFalse(links[3].ok)
        self.assertIn("record", links[3].detail)

    def test_b4_unsealed_bundle_fails_when_l4_did_not_look_at_it(self):
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "open"')
        links, _ = run_b(self.root, upto=4)
        self.assertFalse(links[3].ok)
        self.assertIn("not sealed", links[3].detail)

    def run_l_then_b(self, upto_l=4, upto_b=3):
        """L1 to L<upto_l> and B1 to B<upto_b> on one ctx, as `check` runs them, so ctx holds what L4 left."""
        facts = tc.Facts(self.root)
        ctx = {}
        for fn in (tc.l1_host, tc.l2_store, tc.l3_import, tc.l4_lock)[:upto_l]:
            fn(facts, ctx)
        for fn in BLINKS[:upto_b]:
            fn(facts, ctx)
        return facts, ctx

    def test_b4_same_bundle_as_l4_leaves_the_seal_to_l4(self):
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "open"')
        facts, ctx = self.run_l_then_b()
        self.assertEqual(ctx["C"], g.C3)  # L4 ran its seal check, so it set C
        link = tc.b4_lock(facts, ctx)
        self.assertTrue(link.ok, link.detail)
        self.assertIn("L4 checked", link.detail)

    def test_b4_checks_the_seal_itself_when_l4_never_ran_it(self):
        # L4 is blocked (L2 to L4 not run), so ctx has the bundle but no lock commit. B4 must not say
        # that L4 checked a seal it never looked at.
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "open"')
        facts, ctx = self.run_l_then_b(upto_l=1)
        ctx["B"] = g.B3
        self.assertNotIn("C", ctx)
        link = tc.b4_lock(facts, ctx)
        self.assertFalse(link.ok)
        self.assertIn("not sealed", link.detail)
        self.assertNotIn("L4 checked", link.detail)

    def test_b4_good_when_l4_never_ran_checks_the_seal_and_says_so(self):
        facts, ctx = self.run_l_then_b(upto_l=1)
        ctx["B"] = g.B3
        link = tc.b4_lock(facts, ctx)
        self.assertTrue(link.ok, link.detail)
        self.assertIn("The bundle is sealed", link.detail)
        self.assertNotIn("L4 checked", link.detail)

    def test_b4_other_bundle_than_l4_checks_its_own_seal(self):
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "open"')
        facts, ctx = self.run_l_then_b()
        ctx["B"] = g.B4  # L4 walked another bundle, even with the same lock commit
        link = tc.b4_lock(facts, ctx)
        self.assertFalse(link.ok)
        self.assertIn("not sealed", link.detail)
        self.assertNotIn("L4 checked", link.detail)


class TestB5(Base):
    def test_b5_first_commit_with_D(self):
        links, ctx = run_b(self.root, upto=5)
        self.assertTrue(links[4].ok, links[4].detail)
        self.assertIn("3e7e6bc5", links[4].detail)
        self.assertIn("MR !15", links[4].detail)
        self.assertNotIn("!17", links[4].detail)
        self.assertEqual(ctx["mr_D"]["iid"], 15)
        self.assertNotIn("product line", links[4].detail)  # that check belongs to L5

    def test_b5_merge_commit_not_ancestor_fails(self):
        merge = json.loads(self.read("gitlab/manifests/mr/15.json"))["merge_commit_sha"]

        def drop_merge(doc):
            doc[:] = [c for c in doc if c["id"] != merge]
        self.rewrite(self.commits, drop_merge)
        links, _ = run_b(self.root, upto=5)
        self.assertEqual(failed(links), ["B5"], [l.detail for l in links])
        self.assertIn("ancestor", links[4].detail)

    def test_b5_D_in_no_listed_lock_fails(self):
        for c in json.loads(self.read(self.commits)):
            rel = "gitlab/manifests/at/%s/lock.yaml" % c["id"]
            if self.read(rel + ".status").strip() == "200":
                self.write(rel, self.read(rel).replace("sha256:" + g.D, "sha256:" + g.flip(g.D)))
        links, ctx = run_b(self.root, upto=5)
        self.assertEqual(failed(links), ["B4", "B5"], [l.detail for l in links])
        self.assertIsNone(ctx["mr_D"])

    def test_b5_commit_with_no_mr_fails(self):
        self.write("gitlab/manifests/commit-mrs/%s.json" % [c["id"] for c in json.loads(self.read(self.commits))
                                                            if c["id"].startswith("3e7e6bc5")][0], "[]\n")
        links, _ = run_b(self.root, upto=5)
        self.assertEqual(failed(links), ["B5"], [l.detail for l in links])
        self.assertIn("no merge request", links[4].detail)


class TestB6(Base):
    def test_b6_three_copies_equal(self):
        links, _ = run_b(self.root, upto=6)
        self.assertTrue(links[5].ok, links[5].detail)
        self.assertIn("kind image", links[5].detail)
        self.assertIn("Decision: ", links[5].detail)

    def test_b6_catalog_match_is_index(self):
        links, ctx = run_b(self.root, upto=6)
        self.assertEqual(self.vet["catalog_match"]["by"], "digest")
        self.assertEqual(ctx["index_digest"], self.index)
        self.assertIn("index digest " + self.index[:12], links[5].detail)

    def test_b6_approved_differs_from_bundle_fails(self):
        g.edit(self.root, self.approved, '"vetted_at": "%s"' % self.vet["vetted_at"],
               '"vetted_at": "%s"' % (self.vet["vetted_at"][:-2] + "0Z"))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B6"], [l.detail for l in links])
        self.assertIn("approved-raw copy", links[5].detail)

    def test_b6_subject_sha_one_char_fails(self):
        g.edit(self.root, self.branch, '"sha256": "%s"' % g.D, '"sha256": "%s"' % g.flip(g.D))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B6"], [l.detail for l in links])
        self.assertIn("subject.sha256", links[5].detail)

    def test_b6_subject_kind_or_platform_other_fails(self):
        for what, old, new in (("kind", '"kind": "image"', '"kind": "file"'),
                               ("platform", '"platform": "linux/amd64"', '"platform": "linux/arm64"')):
            for rel in (self.bundle_copy, self.approved, self.branch):
                self.sub(rel, old, new)
            links, _ = run_b(self.root, upto=6)
            self.assertFalse(links[5].ok, what)
            self.assertIn("subject." + what, links[5].detail)
            for rel in (self.bundle_copy, self.approved, self.branch):
                self.sub(rel, new, old)

    def test_b6_no_catalog_match_by_digest_leaves_no_index(self):
        for rel in (self.bundle_copy, self.approved, self.branch):
            self.rewrite(rel, lambda doc: doc.pop("catalog_match"))
        links, ctx = run_b(self.root)
        self.assertFalse(links[5].ok)
        self.assertNotIn("index_digest", ctx)
        self.assertEqual(links[6].detail, "needs B6")

    def test_b6_missing_branch_copy_fails_and_names_the_path(self):
        g.drop(self.root, self.branch)
        links, _ = run_b(self.root, upto=6)
        self.assertFalse(links[5].ok)
        self.assertIn(self.branch, links[5].detail)


class TestB7(Base):
    def test_b7_record_hash_on_sums(self):
        links, _ = run_b(self.root, upto=7)
        self.assertTrue(links[6].ok, links[6].detail)
        self.assertIn("SHA256SUMS", links[6].detail)
        g.edit(self.root, self.acq, '"acquired_at": "2026-11-26T22:17:44Z"', '"acquired_at": "2026-11-26T22:17:45Z"')
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])
        self.assertIn("SHA256SUMS", links[6].detail)

    def test_b7_content_digest_one_char_fails(self):
        self.edit_acq('"digest": "sha256:%s"' % g.D, '"digest": "sha256:%s"' % g.flip(g.D))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])
        self.assertIn("linux/amd64", links[6].detail)

    def test_b7_content_for_another_platform_fails(self):
        self.edit_acq('"platform": "linux/amd64"', '"platform": "linux/arm64"')
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])

    def test_b7_index_differs_from_catalog_match_fails(self):
        self.edit_acq('"digest": "sha256:%s"' % self.index, '"digest": "sha256:%s"' % g.flip(self.index))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])
        self.assertIn("catalog_match", links[6].detail)

    def test_b7_source_url_digest_differs_fails(self):
        self.edit_acq("almalinux-bootc@sha256:" + self.index, "almalinux-bootc@sha256:" + g.flip(self.index))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])
        self.assertIn("source_url", links[6].detail)

    def test_b7_product_id_differs_fails(self):
        self.edit_acq('"product_id": "%s"' % self.vet["product_id"], '"product_id": "epel-10"')
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B7"], [l.detail for l in links])

    def test_b7_missing_record_names_the_path(self):
        g.drop(self.root, self.acq)
        links, ctx = run_b(self.root, upto=7)
        self.assertFalse(links[6].ok)
        self.assertIn(self.acq, links[6].detail)
        self.assertNotIn("acq_image", ctx)

    def test_b7_prints_source(self):
        links, _ = run_b(self.root, upto=7)
        rec = json.loads(self.read(self.acq))
        self.assertIn(rec["source_url"], links[6].detail)
        self.assertIn(rec["acquired_at"], links[6].detail)
        self.assertIn(rec["job"]["job_url"], links[6].detail)


class TestB7Path(Base):
    def test_b7_record_path_that_is_not_plain_fails_with_a_reason(self):
        for bad in ("../x", "records/oci/a?b.json", "records/oci/%2e%2e/b.json", "/records/oci/b.json"):
            with self.subTest(record_path=bad):
                self.rewrite(self.bundle_copy, lambda d: d.update(record_path=bad))
                links, _ = run_b(self.root, upto=7)
                self.assertFalse(links[6].ok)
                self.assertIn("plain relative path", links[6].detail)
                self.assertIn(repr(bad), links[6].detail)

    def test_the_planner_reads_no_record_for_a_bad_record_path(self):
        # The same rule keeps a bad path out of the reads, so no URL is ever built from it.
        self.rewrite(self.bundle_copy, lambda d: d.update(record_path="../x"))
        for r in tc.reads(self.root, "records"):
            self.assertNotIn("..", r["path"])
            self.assertNotIn("/x", r["path"])


class TestB8(Base):
    def cat_key(self):
        return re.search(r"cosign_key_sha256: ([0-9a-f]{64})", self.read(self.catalog)).group(1)

    def test_b8_good_names_method_and_key(self):
        links, _ = run_b(self.root)
        d = links[7].detail
        self.assertTrue(links[7].ok, d)
        self.assertIn("method cosign-key", d)
        self.assertIn(self.cat_key()[:12], d)
        self.assertIn("evidence/oci/", d)

    def test_b8_key_sha_one_char_fails(self):
        k = self.cat_key()
        self.edit_acq('"key_sha256": "%s"' % k, '"key_sha256": "%s"' % g.flip(k))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("key_sha256", links[7].detail)

    def test_b8_catalog_key_one_char_fails(self):
        k = self.cat_key()
        g.edit(self.root, self.catalog, "cosign_key_sha256: " + k, "cosign_key_sha256: " + g.flip(k))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("catalog", links[7].detail)

    def test_b8_cosign_pub_line_differs_fails(self):
        k = self.cat_key()
        g.edit(self.root, self.sums, k, g.flip(k))
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("cosign.pub", links[7].detail)

    def test_b8_missing_cosign_pub_line_fails(self):
        line = [l for l in self.read(self.sums).splitlines() if l.endswith("cosign.pub")][0]
        g.edit(self.root, self.sums, line + "\n", "")
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("cosign.pub", links[7].detail)

    def test_b8_no_key_anywhere_fails_and_never_says_same_sha256(self):
        # Both sides None used to compare equal and print "the same sha256".
        k = self.cat_key()
        self.edit_acq('"key_sha256": "%s"' % k, '"key_sha256": null')
        line = [l for l in self.read(self.sums).splitlines() if l.endswith("cosign.pub")][0]
        g.edit(self.root, self.sums, line + "\n", "")
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("no key_sha256", links[7].detail)
        self.assertNotIn("same sha256", links[7].detail)

    def test_b8_signed_digest_not_index_fails(self):
        self.edit_acq('"signed_digest": "sha256:%s"' % self.index, '"signed_digest": "sha256:%s"' % g.D)
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("signed_digest", links[7].detail)

    def test_b8_method_other_fails(self):
        self.edit_acq('"method": "cosign-key"', '"method": "sha256"')
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn("method", links[7].detail)

    def test_b8_result_not_verified_fails(self):
        self.edit_acq('"result": "verified"', '"result": "https-only"')
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])

    def test_b8_reads_the_vetting_catalog_commit(self):
        acq_commit = json.loads(self.read(self.acq))["catalog_commit"]
        self.assertNotEqual(acq_commit, self.vet["catalog_commit"])
        links, _ = run_b(self.root)
        self.assertIn(self.vet["catalog_commit"][:8], links[7].detail)
        self.assertNotIn(acq_commit[:8], links[7].detail)
        g.drop(self.root, self.catalog)
        links, _ = run_b(self.root)
        self.assertEqual(failed(links), ["B8"], [l.detail for l in links])
        self.assertIn(self.vet["catalog_commit"], links[7].detail)


if __name__ == "__main__":
    unittest.main()
