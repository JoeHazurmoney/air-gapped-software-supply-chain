"""Tests for bin/catalog.py, the catalog entry loader (story P1-F4-S1)."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import catalog as cat  # noqa: E402

# The image refs of the real almalinux-bootc-10.3 entry. The test writes its own
# entry: in the seeded vetting project, tests/ has no catalog/ beside it.
BOOTC_ENTRY = """\
id: almalinux-bootc-10.3
ecosystem: oci
source:
  images:
    - quay.io/almalinuxorg/almalinux-bootc:10.3-20261117@sha256:c9cf2e865a24db3294e4983d4041af7436a55a2561a3bafa5b54c8bd01443cb8
    - quay.io/almalinuxorg/almalinux-bootc:10.3-20261121@sha256:6e00fd0ff19e29f132045c75bffad11972ac4000342006d00aedf02554ce8cb2
  platforms: [linux/amd64]
"""


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def put(self, name, text):
        with open(os.path.join(self.tmp, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def test_load_skips_comment_only_files(self):
        self.put("a.yaml", "id: a\necosystem: oci\n")
        self.put("b.yaml", "# COMMENTED OUT\n# id: b\n")
        self.put("notes.txt", "id: c\n")
        self.assertEqual(cat.load(self.tmp), {"a": {"id": "a", "ecosystem": "oci"}})

    def test_duplicate_id_raises(self):
        self.put("a.yaml", "id: same\n")
        self.put("b.yaml", "id: same\n")
        with self.assertRaises(cat.CatalogError):
            cat.load(self.tmp)

    def test_bad_entries_raise(self):
        self.put("a.yaml", "id: [unclosed\n")
        with self.assertRaises(cat.CatalogError):
            cat.load(self.tmp)
        self.put("a.yaml", "- just\n- a list\n")
        with self.assertRaises(cat.CatalogError):
            cat.load(self.tmp)
        self.put("a.yaml", "ecosystem: oci\n")
        with self.assertRaises(cat.CatalogError):
            cat.load(self.tmp)

    def test_check_size_accepts_normal_entries(self):
        self.put("a.yaml", "id: a\n")
        self.put("b.yml", "id: b\n")
        cat.check_size(self.tmp)

    def test_check_size_refuses_a_big_file_too_many_files_and_too_much_in_all(self):
        self.put("a.yaml", "id: a\n")
        self.put("b.yaml", "id: b\n")
        with self.assertRaises(cat.CatalogError):
            cat.check_size(self.tmp, max_file=5)
        with self.assertRaises(cat.CatalogError):
            cat.check_size(self.tmp, max_files=1)
        with self.assertRaises(cat.CatalogError):
            cat.check_size(self.tmp, max_total=10)  # 6 + 6 bytes
        cat.check_size(self.tmp, max_file=6, max_files=2, max_total=12)  # exactly at the limits is fine

    def test_check_size_refuses_a_file_that_is_not_regular(self):
        os.mkdir(os.path.join(self.tmp, "dir.yaml"))
        with self.assertRaises(cat.CatalogError):
            cat.check_size(self.tmp)

    def test_the_real_limits(self):
        self.assertEqual((cat.MAX_FILE_BYTES, cat.MAX_FILES, cat.MAX_TOTAL_BYTES),
                         (1024 * 1024, 5000, 8 * 1024 * 1024))

    def test_image_pins_from_refs(self):
        self.put("almalinux-bootc-10.3.yaml", BOOTC_ENTRY)
        entry = cat.load(self.tmp)["almalinux-bootc-10.3"]
        self.assertEqual(cat.image_pins(entry), [
            "sha256:c9cf2e865a24db3294e4983d4041af7436a55a2561a3bafa5b54c8bd01443cb8",
            "sha256:6e00fd0ff19e29f132045c75bffad11972ac4000342006d00aedf02554ce8cb2"])

    def test_image_pins_none_without_images(self):
        self.assertEqual(cat.image_pins({"id": "x"}), [])
        self.assertEqual(cat.image_pins({"id": "x", "source": {}}), [])

    def test_platforms_default_amd64(self):
        self.assertEqual(cat.platforms({"id": "x"}), ["linux/amd64"])
        self.assertEqual(cat.platforms({"source": {"images": []}}), ["linux/amd64"])
        self.assertEqual(cat.platforms({"source": {"platforms": ["linux/arm64"]}}),
                         ["linux/arm64"])


if __name__ == "__main__":
    unittest.main()
