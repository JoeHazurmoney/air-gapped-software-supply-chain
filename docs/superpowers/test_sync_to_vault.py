"""Tests for sync_to_vault.py. Run: python -m unittest docs/superpowers/test_sync_to_vault.py -v"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_to_vault as sv  # noqa: E402

FOLDER = sv.FOLDER
INDEX_TEXT = """---
type: Index
---
# Implementation plans

## Story designs and plans
Intro text.

| Story | Design | Plan | Found |
|---|---|---|---|
| Old story | [[{f}/design-specs/2026-01-01-old-design\\|design]] | [[{f}/story-plans/2026-01-01-old\\|plan]] | branch `1-old` |
| Half story | [[{f}/design-specs/2026-01-02-half-design\\|design]] | none | on main |

## Session plans
| Plan | Date |
|---|---|
""".format(f=FOLDER)


def run(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


def git(cwd, *args):
    run(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@example.com",
        "-c", "commit.gpgsign=false", *args)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.vault = os.path.join(tmp.name, "vault")
        os.makedirs(os.path.join(self.repo, "docs", "superpowers", "plans"))
        os.makedirs(os.path.join(self.repo, "docs", "superpowers", "specs"))
        os.makedirs(os.path.join(self.vault, FOLDER))
        self.index = os.path.join(self.vault, FOLDER, sv.INDEX)
        with open(self.index, "w", encoding="utf-8", newline="\n") as f:
            f.write(INDEX_TEXT)
        git(self.repo, "init", "-q", "-b", "main")
        self.write("README.md", "x\n")
        self.commit("init")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def commit(self, msg):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)

    def head(self):
        out = subprocess.run(["git", "log", "-1", "--format=%h"], cwd=self.repo,
                             capture_output=True, text=True, check=True)
        return out.stdout.strip()

    def copy_of(self, sub, name):
        with open(os.path.join(self.vault, FOLDER, sub, name), encoding="utf-8") as f:
            return f.read()

    def index_text(self):
        with open(self.index, encoding="utf-8") as f:
            return f.read()

    def sync(self, *files):
        return sv.sync(self.repo, self.vault, list(files), dry_run=False,
                       now="2026-11-26T08:00:00-07:00")


class LabelTests(unittest.TestCase):
    def test_plan_suffix_is_removed(self):
        self.assertEqual(sv.label("P1-F4-S2 Malware Scan Implementation Plan"), "P1-F4-S2 Malware Scan")

    def test_design_suffixes_are_removed(self):
        self.assertEqual(sv.label("P1-F2-S8: acquire only what changed (design)"),
                         "P1-F2-S8: acquire only what changed")
        self.assertEqual(sv.label("#50: scope the secrets (short design)"), "#50: scope the secrets")
        self.assertEqual(sv.label("P1-F0-S6 Lab power: design"), "P1-F0-S6 Lab power")


class CopyTests(Base):
    def test_committed_plan_is_copied_with_frontmatter(self):
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n\nBody.\n")
        self.commit("plan")
        sha = self.head()
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        results = self.sync("docs/superpowers/plans/2026-02-01-p1-new.md")
        self.assertEqual(results[0].status, "written")
        text = self.copy_of("story-plans", "2026-02-01-p1-new.md")
        self.assertTrue(text.startswith("---\ntype: Plan\n"))
        self.assertIn('description: "P1 New: story plan (on main)."', text)
        self.assertIn(f'source: "docs/superpowers/plans/2026-02-01-p1-new.md @ {sha}"', text)
        self.assertIn('found: "on main"', text)
        self.assertIn("generated: {by: sync_to_vault.py, at: 2026-11-26T08:00:00-07:00}", text)
        self.assertTrue(text.endswith("---\n# P1 New Implementation Plan\n\nBody.\n"))

    def test_design_goes_to_design_specs_as_type_design(self):
        self.write("docs/superpowers/specs/2026-02-01-p1-new-design.md", "# P1 New (design)\n")
        self.commit("design")
        self.sync("docs/superpowers/specs/2026-02-01-p1-new-design.md")
        text = self.copy_of("design-specs", "2026-02-01-p1-new-design.md")
        self.assertIn("type: Design\n", text)
        self.assertIn('description: "P1 New: design spec (branch main)."', text)

    def test_second_run_with_no_change_writes_nothing(self):
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n")
        self.commit("plan")
        self.sync("docs/superpowers/plans/2026-02-01-p1-new.md")
        before = self.index_text()
        results = sv.sync(self.repo, self.vault, ["docs/superpowers/plans/2026-02-01-p1-new.md"],
                          dry_run=False, now="2027-01-01T00:00:00Z")
        self.assertEqual(results[0].status, "unchanged")
        self.assertIn("2026-11-26T08:00:00-07:00", self.copy_of("story-plans", "2026-02-01-p1-new.md"))
        self.assertEqual(before, self.index_text())

    def test_uncommitted_change_is_refused(self):
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n")
        self.commit("plan")
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\nedit\n")
        with self.assertRaises(sv.SyncError):
            self.sync("docs/superpowers/plans/2026-02-01-p1-new.md")
        self.assertFalse(os.path.exists(os.path.join(self.vault, FOLDER, "story-plans")))

    def test_untracked_file_is_refused(self):
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n")
        with self.assertRaises(sv.SyncError):
            self.sync("docs/superpowers/plans/2026-02-01-p1-new.md")

    def test_file_outside_specs_and_plans_is_refused(self):
        with self.assertRaises(sv.SyncError):
            self.sync("README.md")

    def test_found_names_the_branch_when_main_differs(self):
        git(self.repo, "checkout", "-q", "-b", "7-story")
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n")
        self.commit("plan")
        self.sync("docs/superpowers/plans/2026-02-01-p1-new.md")
        self.assertIn('found: "branch 7-story"', self.copy_of("story-plans", "2026-02-01-p1-new.md"))

    def test_no_files_means_every_spec_and_plan(self):
        self.write("docs/superpowers/plans/2026-02-01-a.md", "# A Implementation Plan\n")
        self.write("docs/superpowers/specs/2026-02-01-a-design.md", "# A (design)\n")
        self.commit("both")
        results = self.sync()
        self.assertEqual(sorted(r.relpath for r in results),
                         ["docs/superpowers/plans/2026-02-01-a.md",
                          "docs/superpowers/specs/2026-02-01-a-design.md"])

    def test_dry_run_writes_nothing(self):
        self.write("docs/superpowers/plans/2026-02-01-a.md", "# A Implementation Plan\n")
        self.commit("plan")
        before = self.index_text()
        results = sv.sync(self.repo, self.vault, [], dry_run=True, now="x")
        self.assertEqual(results[0].status, "would write")
        self.assertFalse(os.path.exists(os.path.join(self.vault, FOLDER, "story-plans")))
        self.assertEqual(before, self.index_text())


class IndexTests(Base):
    def rows(self):
        text = self.index_text()
        section = text.split("## Story designs and plans")[1].split("## Session plans")[0]
        return [line for line in section.splitlines() if line.startswith("| ") and "---" not in line][1:]

    def test_new_pair_adds_one_row(self):
        self.write("docs/superpowers/plans/2026-02-01-p1-new.md", "# P1 New Implementation Plan\n")
        self.write("docs/superpowers/specs/2026-02-01-p1-new-design.md", "# P1 New (design)\n")
        self.commit("both")
        self.sync()
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            rows[2],
            f"| P1 New | [[{FOLDER}/design-specs/2026-02-01-p1-new-design\\|design]] "
            f"| [[{FOLDER}/story-plans/2026-02-01-p1-new\\|plan]] | branch `main` |")

    def test_plan_without_design_says_none(self):
        self.write("docs/superpowers/plans/2026-02-01-solo.md", "# Solo Implementation Plan\n")
        self.commit("plan")
        self.sync()
        self.assertEqual(self.rows()[2],
                         f"| Solo | none | [[{FOLDER}/story-plans/2026-02-01-solo\\|plan]] | branch `main` |")

    def test_existing_row_keeps_label_and_gets_new_found(self):
        self.write("docs/superpowers/plans/2026-01-01-old.md", "# Renamed Implementation Plan\n")
        self.commit("plan")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.sync("docs/superpowers/plans/2026-01-01-old.md")
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("| Old story | "))
        self.assertTrue(rows[0].endswith("| on main |"))

    def test_plan_fills_the_row_that_holds_its_design(self):
        self.write("docs/superpowers/plans/2026-01-02-half.md", "# Half Implementation Plan\n")
        self.commit("plan")
        self.sync("docs/superpowers/plans/2026-01-02-half.md")
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            rows[1],
            f"| Half story | [[{FOLDER}/design-specs/2026-01-02-half-design\\|design]] "
            f"| [[{FOLDER}/story-plans/2026-01-02-half\\|plan]] | branch `main` |")

    def test_a_name_that_only_starts_the_same_gets_its_own_row(self):
        self.write("docs/superpowers/plans/2026-01-02-hal.md", "# Hal Implementation Plan\n")
        self.commit("plan")
        self.sync("docs/superpowers/plans/2026-01-02-hal.md")
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        self.assertIn("| none | on main |", rows[1])

    def test_design_does_not_change_found_when_the_row_has_a_plan(self):
        self.write("docs/superpowers/specs/2026-01-01-old-design.md", "# Old (design)\n")
        self.commit("design")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.sync("docs/superpowers/specs/2026-01-01-old-design.md")
        self.assertTrue(self.rows()[0].endswith("| branch `1-old` |"))

    def test_missing_index_is_an_error(self):
        os.remove(self.index)
        self.write("docs/superpowers/plans/2026-02-01-a.md", "# A Implementation Plan\n")
        self.commit("plan")
        with self.assertRaises(sv.SyncError):
            self.sync()


if __name__ == "__main__":
    unittest.main()
