"""The station's copies of the release build's readers must stay byte for byte the same (P1-F7-S2, #159).

closure_check.py reads each bootc baseline in the bundle with `layers.py` and `oci.py`, the release build's
own readers. The import image can't import lab/seed/release/bin, so the two files are copied here. If a
later fix landed in one place only, the target would read a baseline differently from the build. This
test fails then.

It finds the originals at `lab/seed/release/bin/`, two folders above `lab/import-station`. The test
runner copies that folder to the PXE VM with the station, so the test runs there. A copy of
`lab/import-station` alone has no originals, and the test is skipped with that reason.
"""
import hashlib
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STATION = os.path.dirname(HERE)
RELEASE_BIN = os.path.normpath(os.path.join(STATION, "..", "seed", "release", "bin"))
COPIED = ("layers.py", "oci.py")


def digest(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


@unittest.skipUnless(os.path.isdir(RELEASE_BIN),
                     "lab/seed/release/bin is not beside lab/import-station in this copy of the tree")
class CopiesTests(unittest.TestCase):
    def test_each_copy_is_byte_for_byte_the_original(self):
        for name in COPIED:
            with self.subTest(name):
                self.assertTrue(os.path.isfile(os.path.join(STATION, name)), "%s is missing in the station" % name)
                self.assertEqual(digest(os.path.join(STATION, name)), digest(os.path.join(RELEASE_BIN, name)),
                                 "%s differs from lab/seed/release/bin/%s: change both together" % (name, name))


ALL_YML = os.path.normpath(os.path.join(STATION, "..", "inventory", "group_vars", "all.yml"))


class ImageInputsTests(unittest.TestCase):
    """The Containerfile copies every Python file of the station, and the image's inputs list names each one.
    The inputs decide the image's tag, so a file left out would change the code and keep the tag."""

    def station_files(self):
        return sorted(n for n in os.listdir(STATION) if n.endswith(".py"))

    def test_the_containerfile_copies_every_python_file(self):
        with open(os.path.join(STATION, "Containerfile"), encoding="utf-8") as fh:
            text = fh.read()
        copy_lines = [ln for ln in text.splitlines() if ln.startswith("COPY ")]
        self.assertEqual(len(copy_lines), 1)
        words = copy_lines[0].split()
        for name in self.station_files():
            self.assertIn(name, words)
        for name in COPIED:
            self.assertIn(name, words)

    @unittest.skipUnless(os.path.isfile(ALL_YML), "lab/inventory is not beside lab/import-station in this copy")
    def test_the_pinned_inputs_name_every_python_file(self):
        import yaml
        with open(ALL_YML, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
        inputs = doc["bootstrap_built_images"]["import_tools"]["inputs"]
        self.assertEqual(sorted(inputs), sorted(["Containerfile"] + self.station_files()))
