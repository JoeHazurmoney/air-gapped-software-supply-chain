"""Tests for bin/mr_text.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The index is built in memory with the helpers of test_resolve. A small fake stands in for the
vetting records, so no test needs git or the network.
"""
import dataclasses
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import mr_text  # noqa: E402
import resolve  # noqa: E402
from approved_index import Index  # noqa: E402
import test_resolve as tr  # noqa: E402

GITLAB = "https://gitlab.lab.example"
COMMIT = "c" * 40
POLICY = "5" * 40
META = {"manifest_sha256": "3f" * 32, "catalog_commit": "9a" * 20}
DROP = "drop-20261120-1-rpm"
VETTING_PIPELINE = GITLAB + "/supply-chain/vetting/-/pipelines/812"


class FakeRecords:
    """Answers Records.read from a dict {record_path: record}."""

    def __init__(self, docs):
        self.docs = docs

    def read(self, record_path, commit):
        return dict(self.docs[record_path])


def links(**over):
    out = {"gitlab_url": GITLAB, "bundles_project": "supply-chain/bundles",
           "catalog_project": "supply-chain/catalog",
           "promotion_pipeline": None, "import_mrs": {}}
    out.update(over)
    return out


def run(**over):
    """The run block S1 writes: the promote job's pipeline, in the vetting project."""
    return {"project": "supply-chain/vetting", "id": 41, "job_id": 7,
            "url": GITLAB + "/supply-chain/vetting/-/pipelines/41", **over}


class Case(unittest.TestCase):
    def setUp(self):
        self.cat = tr.catalog_with(gitlab_runner_rpm=tr.runner_with_19_7())
        self.old = tr.rpm_items(tr.RUNNER, tr.packages(tr.RUNNER))
        self.new = tr.rpm_items(tr.RUNNER, ["gitlab-runner-19.7.0-1.x86_64",
                                            "gitlab-runner-helper-images-19.7.0-1.noarch"])
        self.docs = {}
        self.items = [self.dress(i) for i in self.old + self.new]
        self.new_shas = {i.sha256 for i in self.new}

    def dress(self, item, verdict="passed", code=None, decision="auto", approver=None, pipeline=None):
        """Give an item a record, a decision, an approver and a pipeline."""
        path = "records/sha256/%s/%s/x.json" % (item.sha256[:2], item.sha256)
        self.docs[path] = {"verdict": verdict, "code": code}
        if decision == "auto":
            who = {"policy": POLICY}
        else:
            who = approver or {"login": "alice", "id": 5}
        return dataclasses.replace(
            item, vetting={"drop": DROP, "record_path": path, "commit": COMMIT},
            decision={"result": decision}, approval={"approved_by": who},
            pipeline=run() if pipeline is None else pipeline)

    def index(self, items=None):
        return Index("7" * 40, list(items if items is not None else self.items), FakeRecords(self.docs))

    def manifest(self, pin):
        return {"system": "target-a", "entries": [tr.pinned(tr.RUNNER, pin)]}

    def resolved(self, pin, index, main=None):
        res = resolve.resolve(self.manifest(pin), self.cat, index, main, META)
        self.assertEqual(res.errors, {})
        return res

    def describe(self, items=None, link=None, main_pin="19.6.1", new_pin="19.7.0", tweak=None):
        index = self.index(items)
        main = self.resolved(main_pin, index).lock
        res = self.resolved(new_pin, index, main)
        res.pin_moves = {tr.RUNNER: (main_pin, new_pin)}
        if tweak:
            tweak(res)
        return mr_text.describe("target-a", res, main, link or links(), index)


class DescribeTests(Case):
    def test_row_per_changed_entry(self):
        text = self.describe()
        rows = [l for l in text.splitlines() if l.startswith("| %s |" % tr.RUNNER)]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        for want in ("19.6.1", "19.7.0", "passed", "auto", "policy"):
            self.assertIn(want, row)
        # The vetting record is at its own commit on the vetting branch, not at the Nexus path.
        sha = self.new[0].sha256
        record = "%s/supply-chain/bundles/-/blob/%s/records/sha256/%s/%s/x.json" % (GITLAB, COMMIT, sha[:2], sha)
        self.assertIn("(%s)" % record, text)
        self.assertIn("(%s/supply-chain/bundles/-/tree/drops/drops/%s/)" % (GITLAB, DROP), row)
        self.assertIn("(%s/supply-chain/vetting/-/pipelines/41)" % GITLAB, row)
        self.assertIn("(%s/supply-chain/bundles/-/blob/drops/imports/%s.json)" % (GITLAB, DROP), row)
        self.assertNotIn("/sha256/%s/gitlab-runner" % sha, text.replace(record, ""))

    def test_rejected_verdict_is_read_from_the_record(self):
        items = [self.dress(i, verdict="not-checkable", code="NO_SCAN") if i.sha256 == self.new[0].sha256 else i
                 for i in self.items]
        row = [l for l in self.describe(items).splitlines() if l.startswith("| %s |" % tr.RUNNER)][0]
        self.assertIn("not-checkable (NO\\_SCAN)", row)
        self.assertIn("passed", row)

    def test_only_changed_files_get_a_detail_line(self):
        text = self.describe()
        self.assertIn("<details>", text)
        self.assertIn(mr_text.escape(self.new[0].name), text)
        self.assertNotIn(mr_text.escape(self.old[0].name), text)

    def test_promotion_link_is_the_items_pipeline_url(self):
        text = self.describe(link=links(promotion_pipeline=VETTING_PIPELINE))
        self.assertIn("(%s/supply-chain/vetting/-/pipelines/41)" % GITLAB, text)
        self.assertNotIn(VETTING_PIPELINE, text)

    def test_promotions_project_pipeline_is_refused(self):
        # S1 writes the promote job's pipeline in the vetting project. A promotions URL is not one of its.
        bad = GITLAB + "/supply-chain/promotions/-/pipelines/41"
        items = [self.dress(i, pipeline=run(url=bad)) for i in self.items]
        text = self.describe(items)
        self.assertNotIn(bad, text)
        self.assertNotIn("/promotions/", text)

    def test_trusted_bridge_url_fills_in_when_the_item_has_none(self):
        items = [self.dress(i, pipeline={}) for i in self.items]
        self.assertIn("(%s)" % VETTING_PIPELINE, self.describe(items, links(promotion_pipeline=VETTING_PIPELINE)))

    def test_untrusted_promotion_url_is_not_used(self):
        items = [self.dress(i, pipeline={}) for i in self.items]
        for bad in ("https://evil.example/supply-chain/vetting/-/pipelines/812",
                    GITLAB + ".evil.example/supply-chain/vetting/-/pipelines/812",
                    GITLAB + "/supply-chain/vetting/-/pipelines/812?x=1",
                    GITLAB + "/supply-chain/vetting/-/pipelines/812/extra",
                    GITLAB + "/supply-chain/other/-/pipelines/812",
                    "javascript:alert(1)"):
            text = self.describe(items, links(promotion_pipeline=bad))
            self.assertNotIn(bad, text)
            self.assertNotIn("evil", text)
            self.assertNotIn("/pipelines/812", text)

    def test_item_pipeline_url_on_another_host_is_not_used(self):
        bad = "https://evil.example/supply-chain/vetting/-/pipelines/41"
        items = [self.dress(i, pipeline=run(url=bad)) for i in self.items]
        self.assertNotIn("evil", self.describe(items))

    def test_import_mr_link_is_used_when_it_is_a_catalog_mr(self):
        mr = GITLAB + "/supply-chain/catalog/-/merge_requests/12"
        self.assertIn("(%s)" % mr, self.describe(link=links(import_mrs={DROP: mr})))
        evil = "https://evil.example/supply-chain/catalog/-/merge_requests/12"
        text = self.describe(link=links(import_mrs={DROP: evil}))
        self.assertNotIn("evil", text)
        self.assertIn("imports/%s.json" % DROP, text)

    def test_auto_says_policy(self):
        row = [l for l in self.describe().splitlines() if l.startswith("| %s |" % tr.RUNNER)][0]
        self.assertIn("auto", row)
        self.assertIn("policy", row)
        self.assertNotIn("alice", row)

    def test_approval_names_the_person(self):
        items = [self.dress(i, decision="approval") for i in self.items]
        row = [l for l in self.describe(items).splitlines() if l.startswith("| %s |" % tr.RUNNER)][0]
        self.assertIn("approval", row)
        self.assertIn("alice", row)
        self.assertNotIn("policy", row)

    def test_held_and_newer_sections(self):
        helper = "gitlab-runner-helper-images-19.6.1-1.noarch.rpm"
        main = self.resolved("19.6.1", self.index()).lock
        # The helper package of 19.6.1 is no longer approved, so the entry keeps main's lock entry.
        partial = self.index([i for i in self.items if i.name != helper])
        res = resolve.resolve(self.manifest("19.6.1"), self.cat, partial, main, META)
        self.assertEqual(res.held, [tr.RUNNER])
        res.newer = {tr.RUNNER: ["19.7.0"]}
        text = mr_text.describe("target-a", res, main, links(), partial)
        self.assertIn("### Held entries", text)
        self.assertIn("**%s** waits for: %s" % (tr.RUNNER, helper), text)
        self.assertIn("### Newer in the catalog, not approved yet", text)
        self.assertIn("- **%s**: 19.7.0" % tr.RUNNER, text)
        # A held entry is not a change, so it has no row in the table.
        self.assertEqual([l for l in text.splitlines() if l.startswith("| %s |" % tr.RUNNER)], [])
        self.assertNotIn("### Changed entries", text)

    def test_no_empty_sections(self):
        index = self.index()
        main = self.resolved("19.6.1", index).lock
        res = self.resolved("19.6.1", index, main)
        text = mr_text.describe("target-a", res, main, links(), index)
        self.assertIn("no change", text)
        for heading in ("Changed entries", "Held entries", "Newer in the catalog"):
            self.assertNotIn(heading, text)

    def test_markdown_is_escaped(self):
        nasty = "evil|name`<b>[x](http://e)\nnext.rpm"

        def tweak(res):
            res.lock["entries"][0]["files"][0]["name"] = nasty

        items = [self.dress(i, decision="approval", approver={"login": "bob|`<i>", "id": 2},
                            code="A|B") if i.sha256 in self.new_shas else i
                 for i in self.items]
        text = self.describe(items, tweak=tweak)
        self.assertIn("evil\\|name", text)
        self.assertNotIn("evil|name", text)
        self.assertNotIn("<b>", text)
        self.assertNotIn("<i>", text)
        self.assertNotIn("[x](http", text)
        widths = set()
        for line in text.splitlines():
            if line.startswith("|"):
                widths.add(len(re.findall(r"(?<!\\)\|", line)))
        # The changed-entries table has 7 cells (8 pipes). The detail table has 5 (6 pipes).
        self.assertEqual(widths, {8, 6})

    def test_summary_line_is_html_escaped_without_markdown_backslashes(self):
        change = mr_text._Change("a_b*c|d<e>&f@g", "1", "2", [])
        summary = mr_text._detail(change, links(), None)[1]
        self.assertEqual(summary, "<summary>a_b*c|d&lt;e&gt;&amp;f&#64;g: 0 file(s) in detail</summary>")

    def test_first_record_link_skips_an_item_with_no_link(self):
        # The first new item's commit is not a commit, so it has no record link. The next one must be used.
        first, second = self.new[0], self.new[1]
        items = [dataclasses.replace(i, vetting={**i.vetting, "commit": "nope"}) if i.sha256 == first.sha256 else i
                 for i in self.items]
        row = [l for l in self.describe(items).splitlines() if l.startswith("| %s |" % tr.RUNNER)][0]
        self.assertIn("/records/sha256/%s/%s/x.json" % (second.sha256[:2], second.sha256), row)
        self.assertIn("[record]", row)

    def test_missing_verdict_says_unknown(self):
        items = [self.dress(i, verdict=None) if i.sha256 in self.new_shas else i for i in self.items]
        text = self.describe(items)
        self.assertNotIn("None", text)
        row = [l for l in text.splitlines() if l.startswith("| %s |" % tr.RUNNER)][0]
        self.assertIn("unknown", row)

    def test_cut_at_limit_with_note(self):
        saved = mr_text.MAX_DESCRIPTION_BYTES
        mr_text.MAX_DESCRIPTION_BYTES = 1500
        try:
            text = self.describe()
        finally:
            mr_text.MAX_DESCRIPTION_BYTES = saved
        self.assertLessEqual(len(text.encode("utf-8")), 1500)
        self.assertTrue(text.endswith(mr_text.CUT_NOTE))
        self.assertEqual(text.count("<details>"), text.count("</details>"))
        full = self.describe()
        self.assertGreater(len(full.encode("utf-8")), 1500)
        self.assertNotIn(mr_text.CUT_NOTE, full)

    def test_describe_is_deterministic(self):
        self.assertEqual(self.describe(), self.describe())


class CutTests(unittest.TestCase):
    def test_short_text_is_untouched(self):
        self.assertEqual(mr_text._cut("a\nb\n", 100), "a\nb\n")

    def test_cut_counts_bytes_and_keeps_whole_lines(self):
        line = "\u00e9" * 10 + "\n"  # 21 bytes, 11 characters
        text = line * 10
        self.assertLess(len(text), 200)
        self.assertGreater(len(text.encode("utf-8")), 200)
        out = mr_text._cut(text, 200)
        self.assertLessEqual(len(out.encode("utf-8")), 200)
        self.assertTrue(out.endswith(mr_text.CUT_NOTE))
        body = out[:-len(mr_text.CUT_NOTE)]
        self.assertEqual(body, line * (len(body) // len(line)))
        self.assertGreater(len(body), 0)

    def test_cut_closes_an_open_details_block(self):
        text = "head\n<details>\n" + "row\n" * 100 + "</details>\n"
        out = mr_text._cut(text, 120)
        self.assertEqual(out.count("<details>"), out.count("</details>"))
        self.assertLessEqual(len(out.encode("utf-8")), 120)


class TitleTests(unittest.TestCase):
    def test_title_names_each_move(self):
        self.assertEqual(mr_text.title("target-a", {"gitlab-runner-rpm": ("19.6.1", "19.7.0")}),
                         "target-a: lock update (gitlab-runner-rpm 19.6.1 → 19.7.0)")

    def test_title_without_moves(self):
        self.assertEqual(mr_text.title("target-a", {}), "target-a: lock update")

    def test_title_stays_short_and_on_one_line(self):
        moves = {"entry-%d\nx" % i: ("1.0.%d" % i, "2.0.%d" % i) for i in range(60)}
        text = mr_text.title("target-a", moves)
        self.assertLessEqual(len(text), 250)
        self.assertNotIn("\n", text)
        self.assertIn("more", text)


class TrustedPromotionUrlTests(unittest.TestCase):
    OK = GITLAB + "/supply-chain/vetting/-/pipelines/812"

    def test_accepts_the_exact_shape(self):
        self.assertTrue(mr_text.trusted_promotion_url(self.OK, GITLAB))
        self.assertTrue(mr_text.trusted_promotion_url(self.OK, GITLAB + "/"))

    def test_refuses_everything_else(self):
        for bad in (None, 5, "", "https://evil.example/supply-chain/vetting/-/pipelines/812",
                    GITLAB + ".evil.example/supply-chain/vetting/-/pipelines/812",
                    GITLAB + "@evil.example/supply-chain/vetting/-/pipelines/812",
                    self.OK + "?a=b", self.OK + "#x", self.OK + "/", self.OK + "/jobs/1",
                    self.OK + "\n", self.OK + " [x](y)", self.OK[:-3] + "٨١٢",
                    GITLAB + "/supply-chain/vetting/-/pipelines/", GITLAB + "/supply-chain/vetting/-/pipelines/x",
                    GITLAB + "/other/vetting/-/pipelines/812", GITLAB + "/supply-chain/vetting/pipelines/812"):
            self.assertFalse(mr_text.trusted_promotion_url(bad, GITLAB), repr(bad))

    def test_needs_a_gitlab_url(self):
        self.assertFalse(mr_text.trusted_promotion_url(self.OK, ""))
        self.assertFalse(mr_text.trusted_promotion_url(self.OK, None))


class EscapeTests(unittest.TestCase):
    def test_escape_hides_the_markdown_characters(self):
        out = mr_text.escape("a|b`c<d>e[f]g\nh\\i&j@k")
        self.assertIsNone(re.search(r"(?<!\\)[|`<>\[\]\n@]", out), out)
        self.assertIn("\\|", out)
        self.assertIn("&lt;", out)


if __name__ == "__main__":
    unittest.main()
