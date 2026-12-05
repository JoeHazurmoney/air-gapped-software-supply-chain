"""Tests for check_docs.py. Run: python -m unittest docs/test_check_docs.py -v"""
import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_docs  # noqa: E402


def words(n):
    return " ".join(["word"] * n) + "."


GLOSSARY = (
    "# Glossary\n\n## Acronyms\n\n| Term | Meaning |\n| --- | --- |\n"
    "| SBOM | Software bill of materials. |\n"
)
RUNBOOK = (
    "# A runbook\n\n**Scope:** Lab only\n\n"
    "## When to use it\n\nNow.\n\n## Before you start\n\nPrepare.\n\n"
    "## Check it worked\n\nLook.\n\n## If something goes wrong\n\nStop.\n"
)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def write(self, rel, text):
        full = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return full

    def check(self, rel, text):
        return check_docs.check_file(self.write(rel, text), self.root)

    def messages(self, rel, text):
        return [m for _, m in self.check(rel, text)]


class WritingRuleTests(Base):
    def test_sentence_of_21_words_fails(self):
        found = self.check("docs/01-overview/a.md", words(21) + "\n")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], 1)
        self.assertIn("21 words", found[0][1])
        self.assertEqual(self.check("docs/01-overview/a.md", words(20) + "\n"), [])

    def test_lists_tables_code_exempt(self):
        text = (
            "- " + words(40) + "\n"
            "  " + words(40) + "\n"
            "1. " + words(40) + "\n\n"
            "| Head | Head |\n| --- | --- |\n| ok | " + words(40) + " |\n\n"
            "```\n" + words(40) + "\n```\n"
        )
        self.assertEqual(self.check("docs/01-overview/a.md", text), [])
        # A paragraph after the list is checked again, with the right line number.
        found = self.check("docs/01-overview/a.md", "- item\n\n" + words(25) + "\n")
        self.assertEqual([n for n, _ in found], [3])

    def test_blockquoted_lists_and_tables_exempt(self):
        bullets = "".join(f"> - item number {n} is short\n" for n in range(6))
        self.assertEqual(self.check("docs/01-overview/a.md", "> **Not yet proven.**\n" + bullets), [])
        table = "> | a | b |\n> | --- | --- |\n> | ok | " + words(40) + " |\n"
        self.assertEqual(self.check("docs/01-overview/a.md", table), [])
        nested = ">> - " + words(30) + "\n"
        self.assertEqual(self.check("docs/01-overview/a.md", nested), [])
        found = self.check("docs/01-overview/a.md", "> " + words(21) + "\n")
        self.assertEqual(len(found), 1)
        self.assertIn("21 words", found[0][1])

    def test_non_utf8_file_is_reported_not_a_crash(self):
        full = self.write("docs/01-overview/a.md", "x\n")
        with open(full, "wb") as fh:
            fh.write(b"caf\xe9 text\n")
        found = check_docs.check_file(full, self.root)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], 1)
        self.assertIn("UTF-8", found[0][1])

    def test_wikilink_fails(self):
        found = self.messages("docs/01-overview/a.md", "See [[note]] now.\n")
        self.assertEqual(len(found), 1)
        self.assertIn("wikilink", found[0])
        self.assertEqual(self.check("docs/01-overview/a.md", "```\n[[note]]\n```\n`[[x]]`\n"), [])

    def test_user_path_placeholder_ok(self):
        self.assertEqual(self.check("docs/01-overview/a.md", "Go to C:\\Users\\<user>\\x now.\n"), [])
        found = self.messages("docs/01-overview/a.md", "Go to C:\\Users\\someone\\x now.\n")
        self.assertEqual(len(found), 1)

    def test_nist_allowed_on_any_page_but_government_reported_everywhere(self):
        # NIST is allowed by KNOWN_ACRONYMS, not by a per-page exemption.
        # The word "government" is still reported, even on the control-mapping page.
        page = "docs/02-design/10-control-mapping-example.md"
        self.write("docs/06-reference/glossary.md", GLOSSARY)
        mermaid = "```mermaid\nflowchart LR\n```\n"
        self.assertEqual(self.check(page, mermaid + "The NIST list applies.\n"), [])
        self.assertEqual(self.check("docs/01-overview/a.md", "The NIST list applies.\n"), [])
        found = self.messages(page, mermaid + "The government list applies.\n")
        self.assertEqual(len(found), 1)
        self.assertIn("government", found[0])

    def test_superpowers_and_presentation_skipped(self):
        bad = words(40) + " government [[x]]\n"
        self.assertEqual(self.check("docs/superpowers/specs/a.md", bad), [])
        self.assertEqual(self.check("docs/presentation/a.md", bad), [])


class LinkTests(Base):
    def test_broken_link_and_anchor_fail(self):
        self.write("docs/01-overview/b.md", "# Real heading\n")
        text = (
            "[a](missing.md)\n"
            "[b](b.md#no-such)\n"
            "[c](b.md#real-heading)\n"
            "[d](#nope)\n"
            "# Mine\n[e](#mine)\n"
        )
        found = self.check("docs/01-overview/a.md", text)
        self.assertEqual([n for n, _ in found], [1, 2, 4])
        self.assertIn("broken link", found[0][1])
        self.assertIn("anchor not found", found[1][1])
        self.assertIn("anchor not found", found[2][1])

    def test_escaped_and_angle_bracket_targets(self):
        self.write("docs/01-overview/Phase 2 Trust.md", "# T\n")
        text = (
            "[a](Phase%202%20Trust.md)\n"
            "[b](<Phase 2 Trust.md>)\n"
            "[c](<Phase%202%20Trust.md>)\n"
            "[d](Phase%202%20Gone.md)\n"
            "[e](<Gone Too.md>)\n"
        )
        found = self.check("docs/01-overview/a.md", text)
        self.assertEqual([n for n, _ in found], [4, 5])
        self.assertTrue(all("broken link" in m for _, m in found))

    def test_directory_argument_expands_to_pages(self):
        self.write("docs/02-design/b.md", "# B\n\n" + words(25) + "\n")
        self.write("docs/02-design/sub/a.md", "# A\n")
        self.write("docs/02-design/note.txt", "x\n")
        self.write("docs/superpowers/x.md", words(40) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_docs.main([os.path.join(self.root, "docs", "02-design")], root=self.root)
        text = out.getvalue()
        self.assertEqual(code, 1)
        self.assertNotIn("cannot read", text)
        self.assertIn("b.md:3:", text)
        self.assertIn("a.md:1:", text)  # sub/a.md has no Mermaid diagram
        self.assertLess(text.index("b.md"), text.index("a.md"))  # sorted: b.md before sub/
        # A directory that is exempt expands to nothing.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_docs.main([os.path.join(self.root, "docs", "superpowers")], root=self.root)
        self.assertEqual((code, out.getvalue()), (0, ""))

    def test_anchor_in_code_is_ignored(self):
        self.assertEqual(self.check("docs/01-overview/a.md", "`[x](#none)`\n```\n[x](#none)\n```\n"), [])

    def test_inbound_mode(self):
        self.write("docs/01-overview/a.md", "# Here\n")
        self.write("lab/README.md", "[ok](../docs/01-overview/a.md#here)\n[bad](../docs/01-overview/gone.md)\n"
                   "[badanchor](../docs/01-overview/a.md#nope)\n[out](../other/x.md)\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_docs.main(["--inbound"], root=self.root)
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("README.md:2:", lines[0])
        self.assertIn("README.md:3:", lines[1])
        # Without --inbound the lab README is not looked at.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check_docs.main([], root=self.root), 0)


class DesignAndRunbookTests(Base):
    def test_design_page_needs_mermaid(self):
        for folder in ("02-design", "03-as-built"):
            found = self.messages(f"docs/{folder}/01-x.md", "# X\n\nText.\n")
            self.assertEqual(len(found), 1, folder)
            self.assertIn("Mermaid", found[0])
            self.assertEqual(self.check(f"docs/{folder}/01-x.md", "```mermaid\nflowchart LR\n```\n"), [])
            self.assertEqual(self.check(f"docs/{folder}/README.md", "# X\n"), [])

    def test_runbook_skeleton(self):
        self.assertEqual(self.check("docs/04-runbooks/a.md", RUNBOOK), [])
        self.assertEqual(self.check("docs/04-runbooks/README.md", "# Index\n"), [])
        no_scope = RUNBOOK.replace("**Scope:** Lab only\n\n", "")
        self.assertIn("Scope", " ".join(self.messages("docs/04-runbooks/a.md", no_scope)))
        bad_scope = RUNBOOK.replace("Lab only", "Everywhere")
        self.assertIn("Scope", " ".join(self.messages("docs/04-runbooks/a.md", bad_scope)))
        for scope in ("Mostly lab", "Carries to production"):
            text = RUNBOOK.replace("Lab only", scope)
            if scope.startswith("Carries"):
                text = text.replace("## When", "**In the lab:** Different here.\n\n## When")
            self.assertEqual(self.check("docs/04-runbooks/a.md", text), [], scope)
        for heading in ("## When to use it", "## Before you start", "## Check it worked",
                        "## If something goes wrong"):
            found = self.messages("docs/04-runbooks/a.md", RUNBOOK.replace(heading, "## Other"))
            self.assertEqual(len(found), 1, heading)
            self.assertIn(heading, found[0])

    def test_production_runbook_needs_lab_line(self):
        text = RUNBOOK.replace("Lab only", "Carries to production")
        found = self.messages("docs/04-runbooks/a.md", text)
        self.assertEqual(len(found), 1)
        self.assertIn("In the lab", found[0])


class AcronymTests(Base):
    def test_acronym_must_be_in_glossary(self):
        self.write("docs/06-reference/glossary.md", GLOSSARY)
        found = self.messages("docs/01-overview/a.md", "The XYZQ tool and the SBOM file.\n")
        self.assertEqual(len(found), 1)
        self.assertIn("XYZQ", found[0])
        self.assertIn("glossary", found[0])
        found = self.messages("docs/01-overview/a.md", "Use the API and a URL. Run `XYZQ` here.\n")
        self.assertEqual(found, [])
        found = self.messages("docs/01-overview/a.md", "```\nXYZQ\n```\n[a link](https://x.test/XYZQ)\n")
        self.assertEqual(found, [])

    def test_acronym_in_heading_table_and_list_is_checked(self):
        self.write("docs/06-reference/glossary.md", GLOSSARY)
        text = "# The DMZ\n\n- A PXE box\n\n| a | b |\n| --- | --- |\n| x | OCI |\n"
        found = self.check("docs/01-overview/a.md", text)
        self.assertEqual([n for n, _ in found], [1, 3, 7])

    def test_glossary_acronym_rows_only_count_under_acronyms_heading(self):
        self.write("docs/06-reference/glossary.md",
                   "# G\n\n## Terms\n\n| Term | Meaning |\n| --- | --- |\n| SBOM | x |\n\n"
                   "## Acronyms\n\n| Acronym | Meaning |\n| --- | --- |\n| **DMZ** | y |\n")
        found = self.messages("docs/01-overview/a.md", "The DMZ and the SBOM.\n")
        self.assertEqual(len(found), 1)
        self.assertIn("SBOM", found[0])

    def test_missing_glossary_reports_no_acronyms(self):
        self.assertEqual(self.check("docs/01-overview/a.md", "The XYZQ and DMZ tools.\n"), [])


class CliTests(Base):
    def run_main(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_docs.main(argv, root=self.root)
        return code, out.getvalue().splitlines()

    def test_whole_set_skips_exempt_folders_and_formats_output(self):
        self.write("docs/01-overview/a.md", words(21) + "\n")
        self.write("docs/superpowers/x.md", words(99) + "\n")
        self.write("docs/presentation/x.md", words(99) + "\n")
        code, lines = self.run_main([])
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"a\.md:1: sentence has 21 words")

    def test_clean_set_exits_zero(self):
        self.write("docs/01-overview/a.md", "Short text.\n")
        self.assertEqual(self.run_main([]), (0, []))

    def test_named_files_only(self):
        a = self.write("docs/01-overview/a.md", words(21) + "\n")
        self.write("docs/01-overview/b.md", words(21) + "\n")
        code, lines = self.run_main([a])
        self.assertEqual(len(lines), 1)

    def test_not_yet_proven_block_listed(self):
        self.write("docs/04-runbooks/a.md", "# T\n\n> **Not yet proven.** Step two.\n> More.\n\n"
                   "Text.\n\n> **Not yet proven.** Step five.\n")
        self.write("docs/superpowers/x.md", "> **Not yet proven.** hidden\n")
        code, lines = self.run_main(["--list-unproven"])
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 2, lines)
        self.assertRegex(lines[0], r"a\.md:3:")
        self.assertRegex(lines[1], r"a\.md:8:")


if __name__ == "__main__":
    unittest.main()
