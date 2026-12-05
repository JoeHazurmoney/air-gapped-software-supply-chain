"""Tests for check_personal.py. Run: python -m unittest docs/test_check_personal.py -v"""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_personal  # noqa: E402

# A stand-in word, so the tests never hold a real one.
BANNED = frozenset((hashlib.sha256(b"zzyzx").hexdigest(),))
LENGTHS = (5,)


class FindHitsTests(unittest.TestCase):
    def hits(self, data):
        return check_personal.find_hits(data, BANNED, LENGTHS)

    def test_clean_text_has_no_hits(self):
        self.assertEqual(self.hits(b"one\ntwo\nthree\n"), [])

    def test_reports_the_line(self):
        self.assertEqual(self.hits(b"one\nask Zzyzx first\nthree\n"), [2])

    def test_any_case_and_inside_a_longer_word(self):
        self.assertEqual(self.hits(b"C:/Users/ZZYZX/x\nzzyzxs\nc--Users-zzyzx-Documents\n"), [1, 2, 3])

    def test_a_split_word_is_not_a_hit(self):
        self.assertEqual(self.hits(b"zzy zx\nzzyz\n"), [])

    def test_utf16_text(self):
        self.assertEqual(self.hits("by zzyzx".encode("utf-16-le")), [1])

    def test_the_real_list_is_two_hashes(self):
        self.assertEqual(len(check_personal.BANNED), 2)
        self.assertTrue(all(len(h) == 64 for h in check_personal.BANNED))


class TreeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def write(self, rel, data):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_personal.main([self.root, *argv], BANNED, LENGTHS)
        return code, out.getvalue()

    def test_clean_tree_passes(self):
        self.write("docs/a.md", b"fine\n")
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("PERSONAL CHECK CLEAN: 1 files", out)

    def test_a_hit_fails_and_names_the_file_and_line(self):
        self.write("docs/a.md", b"fine\nzzyzx\n")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("docs/a.md:2:", out)
        self.assertNotIn("zzyzx", out)

    def test_a_hit_inside_a_zip_member(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("ppt/slides/slide1.xml", "<a:t>Zzyzx</a:t>")
        self.write("deck.pptx", buf.getvalue())
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("deck.pptx!ppt/slides/slide1.xml", out)

    def test_a_hit_in_a_file_name(self):
        self.write("notes/zzyzx-plan.md", b"fine\n")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("in the file's name", out)

    def test_exclude_skips_a_top_folder_only(self):
        self.write("snapshots/a.txt", b"zzyzx\n")
        self.write("docs/snapshots/b.txt", b"zzyzx\n")
        code, out = self.run_main("--exclude", "snapshots")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("a banned personal word"), 1)
        self.assertIn("docs/snapshots/b.txt:1", out)


if __name__ == "__main__":
    unittest.main()
