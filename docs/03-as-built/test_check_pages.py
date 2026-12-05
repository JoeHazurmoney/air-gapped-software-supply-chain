"""Tests for check_pages.py. Run: python -m unittest docs/03-as-built/test_check_pages.py -v"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_pages  # noqa: E402

HEADINGS = [
    "## What it's for",
    "## How it works",
    "## Key decisions",
    "## What was proven",
    "## Lab versus production",
    "## Limits and open items",
    "## Where the code is",
]


def words(n):
    return " ".join(["word"] * n) + "."


class CheckTextTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.page = os.path.join(self.root, "docs", "03-as-built", "page.md")

    def check(self, text, path=None):
        return check_pages.check_text(path or self.page, text, self.root)

    def touch(self, rel, directory=False):
        full = os.path.join(self.root, rel)
        if directory:
            os.makedirs(full, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").close()

    def test_long_sentence(self):
        msgs = self.check(words(21) + "\n")
        self.assertEqual(len(msgs), 1)
        self.assertIn("21 words", msgs[0])
        self.assertEqual(self.check(words(20) + "\n"), [])

    def test_long_sentence_skips_code_tables_headings(self):
        text = (
            "# " + words(40) + "\n\n"
            "```\n" + words(40) + "\n```\n\n"
            "```mermaid\n" + words(40) + "\n```\n\n"
            "| " + words(40) + " |\n"
        )
        self.assertEqual(self.check(text), [])

    def test_table_cells_are_checked(self):
        head = "| Head A | Head B |\n| --- | :-: |\n"
        self.assertEqual(self.check(head + "| short one. | " + words(20) + " |\n"), [])
        bad = self.check(head + "| short | " + words(21) + " |\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("21 words", bad[0])
        self.assertIn(":3:", bad[0])
        # Header and separator rows stay skipped.
        self.assertEqual(self.check("| " + words(40) + " | b |\n| --- | --- |\n"), [])
        # A pipe inside a code span does not split the cell.
        self.assertEqual(self.check(head + "| a | `x | y` " + words(19) + " |\n"), [])

    def test_sentence_splits_on_punctuation_and_bold(self):
        text = "**" + words(20) + "** " + words(20) + "\n"
        self.assertEqual(self.check(text), [])

    def test_html_comments_skipped(self):
        text = (
            "<!-- image: " + words(40) + " -->\n"
            "<!--\nmilitary government\n" + words(40) + "\n-->\n"
        )
        self.assertEqual(self.check(text), [])

    def test_banned_words(self):
        self.assertEqual(len(self.check("A government site.\n")), 1)
        self.assertEqual(len(self.check("MILITARY use.\n")), 1)
        self.assertEqual(self.check("Plain customers.\n"), [])

    def test_vault_leak(self):
        self.assertEqual(len(self.check("See C:/Users/x/notes.\n")), 1)
        self.assertEqual(len(self.check("See obsidian://open?vault=v\n")), 1)
        self.assertEqual(self.check("See https://example.com/a\n"), [])

    def test_secret_patterns(self):
        for bad in ("glpat-abc123", "PRIVATE-TOKEN: abc", "password: hunter2", "-----BEGIN KEY"):
            with self.subTest(bad=bad):
                self.assertEqual(len(self.check("x " + bad + "\n")), 1)
        self.assertEqual(self.check("The PRIVATE-TOKEN header\n"), [])
        self.assertEqual(self.check("PRIVATE-TOKEN\n"), [])

    def test_runner_token_pattern(self):
        self.assertEqual(len(self.check("token glrt-abc123_XYZ\n")), 1)
        self.assertEqual(self.check("A glrt- prefix marks runner tokens.\n"), [])

    def test_bearer_pattern(self):
        self.assertEqual(len(self.check("Authorization: Bearer abcdef123456\n")), 1)
        self.assertEqual(self.check("Authorization: Bearer {{ token }}\n"), [])
        self.assertEqual(self.check("Authorization: Bearer $TOKEN\n"), [])
        self.assertEqual(self.check("Authorization: Bearer <token>\n"), [])
        self.assertEqual(self.check("A Bearer token is sent.\n"), [])

    def test_broken_relative_link(self):
        self.touch("docs/03-as-built/other.md")
        self.assertEqual(len(self.check("[x](../../nope.md)\n")), 1)
        self.assertEqual(self.check("[x](other.md)\n"), [])
        self.assertEqual(self.check("[x](other.md#top)\n"), [])
        self.assertEqual(self.check("[x](https://example.com/nope)\n"), [])
        self.assertEqual(self.check("[x](#local)\n"), [])

    def test_backticked_repo_path(self):
        self.touch("lab/playbooks/real.yml")
        self.touch("catalog/sub", directory=True)
        self.assertEqual(len(self.check("`lab/playbooks/nope.yml`\n")), 1)
        self.assertEqual(self.check("`lab/playbooks/real.yml`\n"), [])
        self.assertEqual(self.check("`catalog/sub/`\n"), [])
        self.assertEqual(len(self.check("`catalog/missing/`\n")), 1)
        self.assertEqual(len(self.check("`.github/nope.yml`\n")), 1)
        self.assertEqual(len(self.check("`docs/nope.md`\n")), 1)
        self.assertEqual(self.check("`other/nope.yml`\n"), [])

    def test_backticked_patterns_skipped(self):
        for skip in ("lab/*.yml", "lab/<name>/x", "lab/x>y", "lab/{a,b}", "lab/a b"):
            with self.subTest(skip=skip):
                self.assertEqual(self.check("`" + skip + "`\n"), [])

    def test_backticked_path_suffixes(self):
        self.touch("lab/x.yml")
        self.touch("docs/foo.md")
        for ok in ("lab/x.yml:42", "lab/x.yml:10-20", "docs/foo.md#section", "lab/x.yml::test"):
            with self.subTest(ok=ok):
                self.assertEqual(self.check("`" + ok + "`\n"), [])
        self.assertEqual(len(self.check("`lab/nope.yml:42`\n")), 1)

    def test_sentence_split_after_closing_chars(self):
        for close in (")", '"', "'", "]"):
            with self.subTest(close=close):
                text = "(" + words(20)[:-1] + "." + close + " " + words(20) + "\n"
                self.assertEqual(self.check(text), [])

    def test_templated_secret_values_allowed(self):
        for ok in ("password: {{ vault_pw }}", 'password: "{{ pw }}"', "password: '{{ pw }}'",
                   "password: $PW", "PRIVATE-TOKEN: $TOKEN", "PRIVATE-TOKEN: {{ t }}"):
            with self.subTest(ok=ok):
                self.assertEqual(self.check(ok + "\n"), [])
        self.assertEqual(len(self.check("password: hunter2\n")), 1)
        self.assertEqual(len(self.check('password: "hunter2"\n')), 1)

    def test_no_false_splits_or_paths(self):
        self.assertEqual(self.check("Version 3.98.3 is pinned, see https://example.com/a.b/c.html now.\n"), [])
        self.assertEqual(self.check("See foo.py:42 for details.\n"), [])
        text = "Use 3.98.3 and https://example.com/a.b " + " ".join(["w"] * 15) + ".\n"
        self.assertEqual(self.check(text), [])

    def test_code_span_crossing_a_line(self):
        # A backtick span that runs onto the next line renders as a blank or as stray text.
        ok = "It saved a literal `\\n` in its facts.\n"
        self.assertEqual(self.check(ok), [])
        bad = "It saved a literal `\n` in its facts.\n"
        msgs = self.check(bad)
        self.assertEqual(len(msgs), 2)
        self.assertIn("code span", msgs[0])
        # A fenced block may hold any backticks.
        self.assertEqual(self.check("```\nit's a `lone one\n```\n"), [])

    def test_stage_skeleton(self):
        path = os.path.join(self.root, "docs", "03-as-built", "01-test.md")
        good = "# T\n\n" + "\n\nText.\n\n".join(HEADINGS) + "\n\nText.\n"
        self.assertEqual(self.check(good, path), [])
        missing = good.replace("## Key decisions", "## Other")
        msgs = self.check(missing, path)
        self.assertEqual(len(msgs), 1)
        self.assertIn("## Key decisions", msgs[0])
        swapped = list(HEADINGS)
        swapped[1], swapped[2] = swapped[2], swapped[1]
        msgs = self.check("# T\n\n" + "\n\nText.\n\n".join(swapped) + "\n", path)
        self.assertEqual(len(msgs), 1)
        self.assertIn("order", msgs[0])
        readme = os.path.join(self.root, "docs", "03-as-built", "README.md")
        self.assertEqual(self.check("# T\n", readme), [])

    def test_non_stage_pages_skip_skeleton(self):
        for name in sorted(check_pages.NOT_STAGE_PAGES):
            path = os.path.join(self.root, "docs", "03-as-built", name)
            self.assertEqual(self.check("# T\n", path), [], name)
        stage = os.path.join(self.root, "docs", "03-as-built", "09-x.md")
        msgs = self.check("# T\n", stage)
        self.assertEqual(len(msgs), 7)
        for msg in msgs:
            self.assertIn("missing heading", msg)

    def test_skeleton_argument_overrides_name(self):
        stage = os.path.join(self.root, "docs", "03-as-built", "01-x.md")
        self.assertEqual(
            check_pages.check_text(stage, "word.\n", self.root, skeleton=False), [])
        readme = os.path.join(self.root, "docs", "03-as-built", "README.md")
        msgs = check_pages.check_text(readme, "word.\n", self.root, skeleton=True)
        self.assertEqual(len(msgs), 7)
        for msg in msgs:
            self.assertIn("missing heading", msg)

    def test_line_numbers(self):
        msgs = self.check("ok.\n\nA government site.\n")
        self.assertTrue(msgs[0].startswith(self.page + ":3:"), msgs[0])


if __name__ == "__main__":
    unittest.main()
