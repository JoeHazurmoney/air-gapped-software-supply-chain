"""Tests for trace_chain.py links L1 to L4 (P1-F8-S4, #183). Run in the job images on the PXE VM.

Every test starts from gate1fix.build(), a copy of real records, changes one thing, and checks that
only the link that owns it fails. A one-character change must fail its own link and no other.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import gate1fix as g  # noqa: E402
import trace_chain as tc  # noqa: E402

BARE = re.compile(r"(?<![a-z_])manifest_sha256")
INSTALL_TIME_BEFORE_IMPORT = g.INSTALLTIME - 2 * 3600  # 05:30:38Z, before -3 finished at 06:13:41Z


def run_links(root, upto=4):
    """Run L1 to L<upto> in order on one ctx. Returns (links, ctx)."""
    facts = tc.Facts(root)
    ctx, out = {}, []
    for fn in (tc.l1_host, tc.l2_store, tc.l3_import, tc.l4_lock)[:upto]:
        out.append(fn(facts, ctx))
    return out, ctx


def failed(links):
    return [l.id for l in links if not l.ok]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gate1-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = g.build(self.tmp)

    def read(self, rel):
        with open(os.path.join(self.root, rel), "r", encoding="utf-8") as f:
            return f.read()

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def pkg(self):
        return self.read("pilot01/pkg.txt").strip().split("|")

    def candidates(self):
        return [os.path.join("pilot01/candidates", b) for b in (g.B3, g.B4)]

    def runs3(self):
        names = [n for n in os.listdir(os.path.join(self.root, "import01/runs")) if n.startswith(g.B3 + "-")]
        self.assertEqual(len(names), 1)
        return "import01/runs/" + names[0]


class TestGood(Base):
    def test_good_host_to_lock_pass(self):
        links, ctx = run_links(self.root)
        self.assertEqual([(l.id, l.name, l.ok) for l in links],
                         [("L1", "host", True), ("L2", "store", True),
                          ("L3", "import", True), ("L4", "lock", True)],
                         [l.detail for l in links])
        self.assertEqual(ctx["B"], g.B3)
        self.assertEqual(ctx["C"], g.C3)
        self.assertEqual(ctx["F"], g.F)
        self.assertEqual(ctx["nevra"], "nginx-core-2:1.26.3-16.el10_3.3.alma.1.x86_64")
        self.assertEqual(ctx["installtime"], g.INSTALLTIME)
        self.assertIsInstance(ctx["installtime"], int)
        self.assertEqual(ctx["sigpgp_keyid"], "dee5c11cc2a1e572")
        self.assertEqual(ctx["kv_keyid"], "c2a1e572")
        self.assertEqual(ctx["rpm_bundle_path"],
                         "repos/almalinux-10-appstream/Packages/nginx-core-1.26.3-16.el10_3.3.alma.1.x86_64.rpm")
        entry = ctx["lock_entry"]
        self.assertEqual(entry["catalog"], "almalinux-10-appstream")
        self.assertEqual(entry["drop"], "drop-20261126-177-rpm")
        self.assertTrue(entry["record"].endswith(".json"))
        self.assertTrue(entry["gpg_key"])
        self.assertIn("system_manifest_sha256", ctx)
        self.assertIn("bundle_manifest_sha256", ctx)

    def test_every_link_shows_where_it_read(self):
        links, _ = run_links(self.root)
        for l in links:
            self.assertTrue(l.shown_by, l.id)

    def test_good_run_never_prints_a_bare_manifest_hash_name(self):
        links, _ = run_links(self.root)
        for l in links:
            self.assertIsNone(BARE.search(l.detail), l.detail)
            self.assertIsNone(BARE.search(l.shown_by), l.shown_by)


class TestL1(Base):
    def test_l1_file_hash_one_char_fails(self):
        h = tc.Facts(self.root).text("pilot01/sha256sum.txt").split()[0]
        g.edit(self.root, "pilot01/sha256sum.txt", h, g.flip(h))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L1"], [l.detail for l in links])

    def test_l1_missing_file_fails_with_the_sha256sum_text(self):
        self.write("pilot01/sha256sum.rc", "1\n")
        self.write("pilot01/sha256sum.txt", "sha256sum: /usr/sbin/nginx: No such file or directory\n")
        links, ctx = run_links(self.root)
        self.assertFalse(links[0].ok)
        self.assertIn("No such file or directory", links[0].detail)
        self.assertIn("nothing to trace", links[0].detail)
        self.assertEqual(links[1].detail, "needs L1")
        self.assertNotIn("file_sha256", ctx)

    def test_l1_empty_sha256sum_without_a_saved_code_is_still_a_fault(self):
        self.write("pilot01/sha256sum.txt", "\n")
        with self.assertRaises(tc.Fault):
            run_links(self.root)

    def test_l1_unowned_file_fails_with_rpm_text(self):
        self.write("pilot01/rpm-qf.rc", "1\n")
        self.write("pilot01/rpm-qf.txt", "file /etc/hostname is not owned by any package\n")
        links, ctx = run_links(self.root)
        self.assertFalse(links[0].ok)
        self.assertIn("file /etc/hostname is not owned by any package", links[0].detail)
        self.assertEqual(links[1].detail, "needs L1")
        self.assertNotIn("nevra", ctx)

    def test_l1_rpm_V_not_clean_fails(self):
        self.write("pilot01/rpm-V.rc", "1\n")
        self.write("pilot01/rpm-V.txt", "S.5....T.    /usr/sbin/nginx\n")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L1"], [l.detail for l in links])
        self.assertIn("rpm -V", links[0].detail)

    def test_l1_rpm_digest_differs_fails_only_l1(self):
        d = g.F  # any other 64 hex digits will do; the point is that it is not the file's hash
        old = tc.Facts(self.root).text("pilot01/filedigests.txt").split()[1]
        g.edit(self.root, "pilot01/filedigests.txt", old, d)
        links, _ = run_links(self.root, upto=1)
        self.assertFalse(links[0].ok)
        self.assertIn("file digest", links[0].detail)

    def test_l1_installtime_not_integer_is_fault(self):
        g.edit(self.root, "pilot01/pkg.txt", str(g.INSTALLTIME), "yesterday")
        with self.assertRaises(tc.Fault) as cm:
            run_links(self.root)
        self.assertIn("pilot01/pkg.txt", str(cm.exception))


class TestL2(Base):
    def test_l2_name_match_is_not_enough(self):
        header = self.pkg()[0]
        for c in self.candidates():
            g.edit(self.root, c + "/qp.txt", header, g.flip(header))
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L2", "L3", "L4"])
        self.assertIn("name is not enough", links[1].detail)
        self.assertEqual(links[2].detail, "needs L2")
        self.assertNotIn("F", ctx)

    def test_l2_picks_matching_candidate_only(self):
        header = self.pkg()[0]
        g.edit(self.root, self.candidates()[1] + "/qp.txt", header, g.flip(header))
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), [], [l.detail for l in links])
        self.assertEqual(ctx["l2_bundles"], [g.B3])
        self.assertIn("Did not match: %s" % g.B4, links[1].detail)

    def test_l2_reads_the_name_the_playbook_downloads_under(self):
        # The playbook saves each copy as <bundle>-<rpm name>, so two bundles can share one temp folder.
        for b in (g.B3, g.B4):
            line = self.read("pilot01/candidates/%s/sha256.txt" % b).split()[1]
            self.assertTrue(os.path.basename(line).startswith(b + "-"), line)
        links, _ = run_links(self.root, upto=2)
        self.assertEqual(failed(links), [], [l.detail for l in links])

    def test_l2_still_reads_a_name_with_no_bundle_prefix(self):
        for b in (g.B3, g.B4):
            rel = "pilot01/candidates/%s/sha256.txt" % b
            g.edit(self.root, rel, "/" + b + "-", "/")
        links, _ = run_links(self.root, upto=2)
        self.assertEqual(failed(links), [], [l.detail for l in links])

    def test_l2_strips_only_its_own_bundle_prefix(self):
        # A copy named for the other bundle is a wrong file, not a prefixed one.
        rel = "pilot01/candidates/%s/sha256.txt" % g.B3
        g.edit(self.root, rel, "/" + g.B3 + "-", "/" + g.B4 + "-")
        links, _ = run_links(self.root, upto=2)
        self.assertFalse(links[1].ok)
        self.assertIn("does not list", links[1].detail)

    def test_l2_payload_one_char_fails(self):
        payload = self.pkg()[1]
        for c in self.candidates():
            g.edit(self.root, c + "/qp.txt", payload, g.flip(payload))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links)[:1], ["L2"])
        self.assertTrue(links[0].ok)

    def test_l2_filedigest_one_char_fails(self):
        digest = tc.Facts(self.root).text("pilot01/filedigests.txt").split()[1]
        for c in self.candidates():
            g.edit(self.root, c + "/filedigests.txt", digest, g.flip(digest))
        links, _ = run_links(self.root)
        self.assertTrue(links[0].ok)
        self.assertFalse(links[1].ok)

    def test_l2_sha_must_equal_bundle_manifest_json(self):
        rel = "target-raw/bundles/%s/bundle-manifest.json" % g.B3
        g.edit(self.root, rel, '"sha256": "%s"' % g.F, '"sha256": "%s"' % g.flip(g.F))
        links, ctx = run_links(self.root, upto=2)
        self.assertTrue(links[0].ok)
        self.assertFalse(links[1].ok)
        self.assertIn("bundle-manifest.json", links[1].detail)
        # The link keeps what it found, so a later link can still fail alone.
        self.assertEqual(ctx["F"], g.F)

    def test_l2_rpm_Kv_not_ok_fails(self):
        c = self.candidates()[0]
        g.edit(self.root, c + "/kv.txt", "Payload SHA256 digest: OK", "Payload SHA256 digest: BAD")
        self.write(c + "/kv.rc", "1\n")
        links, _ = run_links(self.root, upto=2)
        self.assertTrue(links[0].ok)
        self.assertFalse(links[1].ok)
        self.assertIn("rpm -Kv", links[1].detail)

    def test_l2_rpm_Kv_rc_alone_fails(self):
        self.write(self.candidates()[0] + "/kv.rc", "1\n")
        links, _ = run_links(self.root, upto=2)
        self.assertFalse(links[1].ok)

    def test_store_path_puts_bundle_after_repos(self):
        self.assertEqual(
            tc.store_path("target-a-2026.11-3", "repos/almalinux-10-appstream/Packages/x.rpm"),
            "repos/target-a-2026.11-3/almalinux-10-appstream/Packages/x.rpm")
        with self.assertRaises(tc.Fault):
            tc.store_path("b", "raw/gpg-keys/k.asc")


class TestL3(Base):
    def test_l3_picks_current_at_install(self):
        links, ctx = run_links(self.root, upto=3)
        self.assertTrue(links[2].ok, links[2].detail)
        self.assertEqual(ctx["B"], g.B3)
        self.assertIn("by time", links[2].detail)
        self.assertIn(g.B4, links[2].detail)
        self.assertEqual(ctx["later_with_F"], [g.B4])

    def test_l3_skips_refused_failed_already_imported_and_test_bundle(self):
        journal = [
            {"bundle": "t-1", "result": "refused", "alias_changed": False,
             "started": "2026-11-30T05:00:00Z", "finished": "2026-11-30T05:00:01Z"},
            {"bundle": "b-3", "result": "failed", "alias_changed": False,
             "started": "2026-11-30T05:10:00Z", "finished": "2026-11-30T05:20:00Z"},
            {"bundle": "b-3", "result": "imported", "alias_changed": True,
             "started": "2026-11-30T06:00:00Z", "finished": "2026-11-30T06:10:00Z"},
            {"bundle": "b-3", "result": "already-imported", "alias_changed": True,
             "started": "2026-11-30T06:20:00Z", "finished": "2026-11-30T06:20:09Z"},
            {"bundle": "t-1", "result": "failed", "alias_changed": False,
             "started": "2026-11-30T06:30:00Z", "finished": "2026-11-30T06:31:00Z"},
            {"bundle": "b-4", "result": "imported", "alias_changed": True,
             "started": "2026-11-30T13:00:00Z", "finished": "2026-11-30T13:10:00Z"},
        ]
        line, later = tc.pick_current_bundle(journal, g.INSTALLTIME)
        self.assertEqual(line["bundle"], "b-3")
        self.assertEqual(line["result"], "imported")
        self.assertEqual([x["bundle"] for x in later], ["b-4"])

    def test_pick_current_ignores_an_import_that_did_not_move_the_alias(self):
        journal = [
            {"bundle": "b-3", "result": "imported", "alias_changed": True, "finished": "2026-11-30T06:10:00Z"},
            {"bundle": "b-5", "result": "imported", "alias_changed": False, "finished": "2026-11-30T07:00:00Z"},
        ]
        line, _ = tc.pick_current_bundle(journal, g.INSTALLTIME)
        self.assertEqual(line["bundle"], "b-3")

    def test_pick_current_with_nothing_before_install_is_none(self):
        line, later = tc.pick_current_bundle([], g.INSTALLTIME)
        self.assertIsNone(line)
        self.assertEqual(later, [])

    def test_l3_real_journal_never_picks_the_test_bundle(self):
        journal = tc.Facts(self.root).jsonl("import01/journal.jsonl")
        self.assertTrue(any(j["bundle"] == "target-a-2000.01-1" for j in journal))
        _, ctx = run_links(self.root, upto=3)
        self.assertEqual(ctx["B"], g.B3)

    def test_l3_runs_log_matched_by_started(self):
        decoy = "import01/runs/%s-20261130T052324000000Z.json" % g.B3
        self.write(decoy, '{"op": "raw", "path": "repos/other", "sha256": "%s", "state": "intent"}\n' % ("0" * 64))
        links, ctx = run_links(self.root, upto=3)
        self.assertTrue(links[2].ok, links[2].detail)
        self.assertIn("T060233", ctx["runs_log"])

    def test_l3_runs_log_needs_intent_and_done(self):
        store = "repos/%s/almalinux-10-appstream/Packages/nginx-core-1.26.3-16.el10_3.3.alma.1.x86_64.rpm" % g.B3
        g.edit(self.root, self.runs3(), store + '", "state": "done"', store + '", "state": "intent"')
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L3"], [l.detail for l in links])
        self.assertIn("intent and done", links[2].detail)
        self.assertEqual(ctx["B"], g.B3)

    def test_l3_runs_log_without_intent_fails(self):
        g.edit(self.root, self.runs3(), '"sha256": "%s", "state": "intent"' % g.F,
               '"sha256": "%s", "state": "other"' % g.F)
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L3"])

    def test_l3_no_runs_log_fails(self):
        os.remove(os.path.join(self.root, self.runs3()))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L3"])
        self.assertIn("no runs log", links[2].detail)

    def test_l3_bundle_manifest_hash_one_char_fails(self):
        marker = "import01/imported/%s.json" % g.B3
        h = json.loads(self.read(marker))["manifest_sha256"]
        g.edit(self.root, marker, h, g.flip(h))
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L3"], [l.detail for l in links])
        self.assertIn("bundle_manifest_sha256", links[2].detail)
        # L3 keeps the hash it computed from the file, so L4 can still pass.
        self.assertEqual(ctx["bundle_manifest_sha256"], h)

    def test_l3_journal_hash_one_char_fails(self):
        j = tc.Facts(self.root).jsonl("import01/journal.jsonl")
        h = [x for x in j if x["bundle"] == g.B3 and x["result"] == "imported"][0]["manifest_sha256"]
        g.edit(self.root, "import01/journal.jsonl", '"manifest_sha256": "%s", "result": "imported"' % h,
               '"manifest_sha256": "%s", "result": "imported"' % g.flip(h))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L3"])

    def test_l3_no_import_before_install_fails(self):
        g.edit(self.root, "pilot01/pkg.txt", str(g.INSTALLTIME), str(INSTALL_TIME_BEFORE_IMPORT))
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L3", "L4"])
        self.assertIn("no import", links[2].detail)
        self.assertEqual(links[3].detail, "needs L3")
        self.assertNotIn("B", ctx)

    def test_l3_current_bundle_without_F_fails(self):
        rel = self.runs3()
        keep = [l for l in self.read(rel).splitlines(True) if g.F not in l and "nginx-core" not in l]
        self.write(rel, "".join(keep))
        links, ctx = run_links(self.root)
        self.assertEqual(failed(links), ["L3"], [l.detail for l in links])
        # -4 also holds F, but it was not current at the install. The walk must not fall back to it.
        self.assertEqual(ctx["B"], g.B3)
        self.assertIn(g.B4, links[2].detail)


class TestL4(Base):
    def test_l4_not_sealed_fails(self):
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "building"')
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"], [l.detail for l in links])
        self.assertIn("not sealed", links[3].detail)

    def test_l4_lock_commit_differs_fails(self):
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, g.C3, g.C4)
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"], [l.detail for l in links])
        self.assertIn("differs", links[3].detail)

    def test_l4_builds_record_manifest_hash_differs_fails(self):
        h = json.loads(self.read("gitlab/release/builds/%s.json" % g.B3))["manifest_sha256"]
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, h, g.flip(h))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"])

    def test_l4_resolved_hash_one_char_fails(self):
        g.edit(self.root, "gitlab/manifests/at/%s/lock.yaml" % g.C3, "schema_version: 1", "schema_version: 2")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"], [l.detail for l in links])
        self.assertIn("resolved.yaml", links[3].detail)

    def test_l4_resolved_yaml_edit_fails_only_l4(self):
        g.edit(self.root, "target-raw/bundles/%s/resolved.yaml" % g.B3, "schema_version: 1", "schema_version: 2")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"])

    def test_l4_lock_without_F_fails(self):
        g.edit(self.root, "gitlab/manifests/at/%s/lock.yaml" % g.C3, "sha256: %s" % g.F, "sha256: %s" % g.flip(g.F))
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"], [l.detail for l in links])
        self.assertIn("does not list F", links[3].detail)

    def test_l4_system_manifest_hash_one_char_fails(self):
        g.edit(self.root, "gitlab/manifests/at/%s/target-a.yaml" % g.C3, "catalog: ocp-operators\n",
               "catalog: ocp-operators #\n")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"], [l.detail for l in links])
        self.assertIn("system_manifest_sha256", links[3].detail)

    def test_l4_missing_lock_at_commit_fails_without_fault(self):
        rel = "gitlab/manifests/at/%s/lock.yaml" % g.C3
        self.write(rel, "")
        self.write(rel + ".status", "404\n")
        links, _ = run_links(self.root)
        self.assertEqual(failed(links), ["L4"])
        self.assertIn("404", links[3].detail)

    def test_l4_names_both_manifest_hashes(self):
        links, ctx = run_links(self.root)
        self.assertIn("bundle_manifest_sha256", links[3].detail)
        self.assertIn("system_manifest_sha256", links[3].detail)
        self.assertIsNone(BARE.search(links[3].detail), links[3].detail)
        self.assertNotEqual(ctx["bundle_manifest_sha256"], ctx["system_manifest_sha256"])

    def test_l4_failure_detail_names_no_bare_manifest_hash_either(self):
        g.edit(self.root, "gitlab/manifests/at/%s/target-a.yaml" % g.C3, "catalog: ocp-operators\n",
               "catalog: ocp-operators #\n")
        g.edit(self.root, "gitlab/release/builds/%s.json" % g.B3, '"state": "sealed"', '"state": "building"')
        links, _ = run_links(self.root)
        self.assertIsNone(BARE.search(links[3].detail), links[3].detail)

    def test_l4_notes_unrelated_merge(self):
        links, _ = run_links(self.root)
        self.assertIn("may be a merge of an unrelated MR", links[3].detail)

    def test_l4_entry_without_record_fails_but_is_still_kept_for_later_links(self):
        _, good = run_links(self.root)
        g.edit(self.root, "gitlab/manifests/at/%s/lock.yaml" % g.C3,
               "        record: %s\n" % good["lock_entry"]["record"], "")
        links, ctx = run_links(self.root)
        self.assertFalse(links[3].ok)
        self.assertIn("no drop or record path", links[3].detail)
        self.assertEqual(ctx["lock_entry"]["catalog"], "almalinux-10-appstream")
        self.assertEqual(ctx["lock_entry"]["drop"], good["lock_entry"]["drop"])
        self.assertNotIn("record", ctx["lock_entry"])


class TestFixtureLayout(unittest.TestCase):
    """Windows stops a path at 260 characters, and a checkout adds a long prefix of its own."""

    def test_fixture_paths_stay_short(self):
        repo = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
        longest = ""
        for d, _, names in os.walk(g.FIX):
            for n in names:
                rel = os.path.relpath(os.path.join(d, n), repo).replace(os.sep, "/")
                if len(rel) > len(longest):
                    longest = rel
        self.assertLessEqual(len(longest), 150, longest)

    def test_layout_names_every_fixture_file_once(self):
        on_disk = sorted(os.listdir(os.path.join(g.FIX, "facts")))
        self.assertEqual(on_disk, sorted(g.LAYOUT))
        self.assertEqual(len(set(g.LAYOUT.values())), len(g.LAYOUT))
        for name in g.LAYOUT:
            self.assertLessEqual(len(name), 60, name)


class TestFacts(Base):
    def test_missing_fact_is_fault_naming_file(self):
        g.drop(self.root, "pilot01/pkg.txt")
        with self.assertRaises(tc.Fault) as cm:
            run_links(self.root)
        self.assertIn("pilot01/pkg.txt", str(cm.exception))

    def test_facts_path_refuses_escape(self):
        f = tc.Facts(self.root)
        for bad in ("../x", "pilot01/../../x", "/etc/passwd", ""):
            with self.assertRaises(tc.Fault, msg=bad):
                f.path(bad)

    def test_non_200_status_is_fault_unless_missing_ok_and_404(self):
        self.write("x.txt", "")
        self.write("x.txt.status", "404\n")
        f = tc.Facts(self.root)
        with self.assertRaises(tc.Fault):
            f.text("x.txt")
        self.assertIsNone(f.text("x.txt", missing_ok=True))
        self.write("y.txt", "boom")
        self.write("y.txt.status", "500\n")
        with self.assertRaises(tc.Fault):
            f.text("y.txt", missing_ok=True)

    def test_status_is_none_without_a_status_file(self):
        self.assertIsNone(tc.Facts(self.root).status("meta.json"))
        self.assertEqual(tc.Facts(self.root).status("gitlab/manifests/at/%s/lock.yaml" % g.C3), 200)

    def test_jsonl_skip_bad(self):
        self.write("j.jsonl", '{"a": 1}\nnot json\n{"a": 2}\n')
        f = tc.Facts(self.root)
        with self.assertRaises(tc.Fault):
            f.jsonl("j.jsonl")
        self.assertEqual(f.jsonl("j.jsonl", skip_bad=True), [{"a": 1}, {"a": 2}])

    def test_parse_sums(self):
        a, b = "a" * 64, "b" * 64
        got = tc.parse_sums("%s  one/two.txt\n%s *three.bin\nnot a line\n" % (a, b))
        self.assertEqual(got, {"one/two.txt": a, "three.bin": b})

    def test_runs_stamp(self):
        self.assertEqual(tc.runs_stamp("2026-11-30T06:02:33Z"), "20261130T060233")
        with self.assertRaises(tc.Fault):
            tc.runs_stamp("2026-11-30 06:02:33")


if __name__ == "__main__":
    unittest.main()
