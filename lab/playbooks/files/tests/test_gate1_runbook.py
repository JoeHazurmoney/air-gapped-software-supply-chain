"""Shape of docs/04-runbooks/gate-1-trace.md (P1-F8-S4, #183). Run through run-tests.sh helpers.

The runbook is the by-hand version of the Gate 1 walk. These tests keep it complete (one section for
each of the 16 links), keep secrets out of its commands, and keep the plain-language rules that the
walk's readers depend on: L3 and B3 are said to be matched by time, the chain is said to be unsigned,
and every prose sentence stays short.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUNBOOK = os.path.join(HERE, "..", "..", "..", "..", "docs", "04-runbooks", "gate-1-trace.md")
LINKS = ["L%d" % n for n in range(1, 9)] + ["B%d" % n for n in range(1, 9)]
FENCE = re.compile(r"^```.*?^```[ \t]*$", re.S | re.M)
INLINE = re.compile(r"`[^`\n]*`")
MAX_WORDS = 30


def _text():
    with open(RUNBOOK, encoding="utf-8") as f:
        return f.read()


def _code_blocks(text):
    return [m.group(0) for m in FENCE.finditer(text)]


def _prose(text):
    """The text outside code blocks, with each inline code span cut to one word."""
    return INLINE.sub("CODE", FENCE.sub("", text))


def _commands(text):
    """Every shell command in the code blocks, with a trailing backslash joined to the next line."""
    out = []
    for block in _code_blocks(text):
        body = block.split("\n", 1)[1].rsplit("```", 1)[0]
        out.extend(re.sub(r"\\\n\s*", " ", body).splitlines())
    return out


def _section(text, link):
    m = re.search(r"^## %s\b.*?(?=^## |\Z)" % link, text, re.S | re.M)
    return m.group(0) if m else ""


class RunbookTests(unittest.TestCase):
    def test_every_link_has_a_section(self):
        found = re.findall(r"^## ((?:L|B)[1-8])\b", _text(), re.M)
        self.assertEqual(found, LINKS)

    def test_no_secret_in_runbook(self):
        text = _text()
        # The prefix alone may be named; a prefix with token characters after it may not.
        self.assertNotRegex(text, r"glpat-[A-Za-z0-9_]")
        self.assertIsNone(re.search(r"Authorization:\s*\S", text, re.I))
        self.assertIsNone(re.search(r"password=", text, re.I))
        self.assertNotIn("lab-secrets", text)
        self.assertNotIn("/bootc/lab", text)

    def test_vetting_store_login_has_no_password(self):
        for cmd in _commands(_text()):
            if "curl" not in cmd:
                continue
            for m in re.finditer(r"(?:^|\s)(?:-u|--user)[ =]?(\S+)", cmd):
                self.assertEqual(m.group(1), "admin", cmd)
        self.assertNotRegex(_text(), r"-u\s+admin:")

    def test_token_read_from_file(self):
        text = _text()
        self.assertRegex(text, r"TOKEN=\$\(cat [^)]+\)")
        gitlab = [c for c in _commands(text) if "api/v4" in c]
        self.assertTrue(gitlab, "no GitLab read in the runbook")
        for cmd in gitlab:
            self.assertIn("PRIVATE-TOKEN: $TOKEN", cmd)
            self.assertIn("curl", cmd)
        for cmd in _commands(text):
            if "PRIVATE-TOKEN" in cmd:
                self.assertIn("PRIVATE-TOKEN: $TOKEN", cmd)

    def test_says_by_time_and_unsigned(self):
        text = _text()
        self.assertIn("by time", text)
        self.assertIn("unsigned", text)
        self.assertIn("by time", _section(text, "L3"))
        self.assertIn("by time", _section(text, "B3"))

    def test_two_manifest_hashes_are_named(self):
        text = _text()
        self.assertIn("bundle_manifest_sha256", text)
        self.assertIn("system_manifest_sha256", text)

    def test_l5_never_starts_from_the_bundles_lock_commit_mr(self):
        sec = _section(_text(), "L5")
        self.assertIn("lock_commit", sec)
        self.assertRegex(sec, r"(?i)never|not use|do not|don't")
        self.assertIn("approvals", sec)
        self.assertIn("Phase 2", sec)

    def test_l8_and_b8_read_the_vetting_records_catalog_commit(self):
        for link in ("L8", "B8"):
            sec = _section(_text(), link)
            self.assertIn("catalog_commit", sec, link)
            self.assertIn("vetting record", sec, link)

    def test_catalog_reads_use_the_catalog_entries_folder(self):
        text = _text()
        self.assertNotIn("files/entries%2F", text)
        for link in ("L8", "B8"):
            self.assertIn("files/catalog%2Fentries%2F$PRODUCT.yaml", _section(text, link), link)

    def test_vetting_findings_are_explained(self):
        sec = _section(_text(), "L6")
        for needle in ("fix: fixed", "decision.result", "approval", "approved_by", "ALSA-2026:100744",
                       "CVE-2026-113425", "analysis.gated"):
            self.assertIn(needle, sec)

    def test_the_window_and_idle_check_come_first(self):
        text = _text()
        before = re.search(r"^## Before you start.*?(?=^## )", text, re.S | re.M)
        self.assertIsNotNone(before, "no Before you start section")
        body = before.group(0)
        self.assertIn("01:40", body)
        self.assertIn("02:35", body)
        self.assertIn("sudo podman ps --format '{{.Names}}'", body)
        self.assertIn("sudo lslocks --noheadings --output PATH", body)
        self.assertIn("/var/lib/sc-import/.import.lock", body)

    def test_no_flock_command(self):
        for cmd in _commands(_text()):
            self.assertNotIn("flock", cmd)
        self.assertRegex(_text(), r"(?i)never use `?flock")

    def test_import_tool_is_named_by_full_path_only(self):
        for line in _text().splitlines():
            for m in re.finditer(r"(\S*)import-bundle", line):
                self.assertEqual(m.group(1).lstrip("`("), "/var/usrlocal/sbin/", line)

    def test_what_this_does_not_show(self):
        text = _text()
        m = re.search(r"^## What this does not show.*?(?=^## |\Z)", text, re.S | re.M)
        self.assertIsNotNone(m)
        body = m.group(0)
        for needle in ("unsigned", "P2-F3", "P2-F5", "L5", "L7", "L8", "vetting"):
            self.assertIn(needle, body)

    def test_no_forbidden_words(self):
        self.assertIsNone(re.search(r"(?i)\b(government|military)\b", _text()))

    def test_every_prose_sentence_is_short(self):
        long_ones = []
        for line in _prose(_text()).splitlines():
            line = re.sub(r"^\s*(?:[-*]|\d+\.|\|)\s*", "", line).strip()
            line = re.sub(r"\*\*|\|", " ", line)
            for sentence in re.split(r"(?<=[.!?:;])\s+", line):
                words = sentence.split()
                if len(words) > MAX_WORDS:
                    long_ones.append("%d words: %s" % (len(words), sentence[:90]))
        self.assertEqual(long_ones, [])

    def test_product_is_set_before_it_is_used(self):
        """A walker pastes the blocks in order, so PRODUCT= must come before the first $PRODUCT."""
        set_at = None
        for n, cmd in enumerate(_commands(_text())):
            if set_at is None and re.search(r"(?:^|\s)PRODUCT=", cmd):
                set_at = n
            if "$PRODUCT" in cmd:
                self.assertIsNotNone(set_at, "$PRODUCT used before any PRODUCT= line: " + cmd)
        for link in ("L5", "L8", "B8"):
            sec = _section(_text(), link)
            if "$PRODUCT" in sec:
                self.assertRegex(sec, r"(?m)^\s*PRODUCT=", link + " uses $PRODUCT without setting it")

    def test_bi_is_set_before_it_is_used(self):
        """BI is the bundle that brought the image in. B6 to B8 build paths from it, so B3 must set it."""
        set_at = None
        for n, cmd in enumerate(_commands(_text())):
            if set_at is None and re.search(r"(?:^|\s)BI=", cmd):
                set_at = n
            if re.search(r"\$\{?BI\b", cmd):
                self.assertIsNotNone(set_at, "$BI used before any BI= line: " + cmd)

    def test_first_hand_walk_fixes(self):
        """Gaps the first by-hand walk (2026-11-30) hit. Each one stopped or misled the walker."""
        text = _text()
        start = _section(text, "Before you start") or text.split("## L1", 1)[0]
        # The lab's token file leaves off GitLab's prefix, so the bare file gives a 401.
        self.assertIn("TOKEN=glpat-$TOKEN", start)
        # A script can't answer curl's password prompt; a netrc on a pipe keeps it off disk.
        self.assertIn("--netrc-file <(", start)
        self.assertNotRegex(text, r"--netrc-file\s+[^<\s]")
        # L2 runs in L1's shell, which is where $TRACE comes from.
        self.assertIn("same shell as L1", _section(text, "L2"))
        # L3's import-host commands use $B and $BP, which were set on the workstation.
        self.assertRegex(_section(text, "L3"), r"Set `B` and `BP` on tgta-import01")
        # The runs log name has fractions of a second after STAMP.
        self.assertIn("fractions of a second", _section(text, "L3"))
        # L8's pilot block makes a temp folder for dnf's logs and removes it at the end.
        # Two blanks come from earlier lines of the block, so it runs one line at a time in one shell.
        l8 = _section(text, "L8")
        self.assertIn("one at a time in the same shell", l8)
        self.assertIn("don't skip it", l8)
        self.assertNotIn("in one go", l8)
        self.assertNotIn("Fill in the blanks first", l8)

    def test_links_to_page_09(self):
        self.assertIn("../03-as-built/09-pilots-and-gate-1.md", _text())

    def test_has_no_frontmatter(self):
        self.assertFalse(_text().startswith("---"))
        self.assertTrue(_text().startswith("# "))


if __name__ == "__main__":
    unittest.main()
