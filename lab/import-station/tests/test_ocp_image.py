"""The import image carries oc-mirror, pinned to the catalog (P1-F8-S5, #176).

`ocp-load` runs oc-mirror disk-to-mirror on target A, inside this image. The version and the
sha256 in the Containerfile must be the catalog's oc-mirror-client entry, the same pin the
release build uses. If the two drifted, the station would run a tool the vetting never saw.

It finds the catalog two folders above `lab/import-station`. The test runner copies it to the
PXE VM with the station. A copy of `lab/import-station` alone has no catalog, so the pin test is
skipped with that reason.
"""
import os
import re
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
STATION = os.path.dirname(HERE)
CONTAINERFILE = os.path.join(STATION, "Containerfile")
ENTRY = os.path.normpath(os.path.join(STATION, "..", "..", "catalog", "entries", "oc-mirror-client.yaml"))


def containerfile():
    with open(CONTAINERFILE, encoding="utf-8") as fh:
        return fh.read()


def arg(text, name):
    found = re.search(r"^ARG %s=(\S+)\s*$" % name, text, re.M)
    return found.group(1) if found else None


class OcMirrorImageTests(unittest.TestCase):
    @unittest.skipUnless(os.path.isfile(ENTRY), "catalog/entries is not beside lab/ in this copy of the tree")
    def test_oc_mirror_pin_matches_the_catalog_entry(self):
        with open(ENTRY, encoding="utf-8") as fh:
            entry = yaml.safe_load(fh)
        text = containerfile()
        version = arg(text, "OC_MIRROR_VERSION")
        self.assertIsNotNone(version, "Containerfile has no ARG OC_MIRROR_VERSION")
        self.assertIn("/clients/ocp/%s/" % version, entry["source"]["url"])
        self.assertEqual(arg(text, "OC_MIRROR_SHA256"), entry["verification"]["sha256"])

    def test_the_tarball_is_checked_with_sha256sum_before_it_is_extracted(self):
        # That line is the only integrity gate on the oc-mirror tarball, so a later edit must not drop it.
        text = containerfile()
        tarball = "/tmp/oc-mirror.tar.gz"
        check = re.search(r"^.*sha256sum -c.*$", text, re.M)
        extract = re.search(r"^.*\btar\b.* -x\w*f? %s.*$" % re.escape(tarball), text, re.M)
        self.assertIsNotNone(check, "the Containerfile does not run sha256sum -c")
        self.assertIn(tarball, check.group(0))
        self.assertIn("${OC_MIRROR_SHA256}", check.group(0))
        self.assertIsNotNone(extract, "the Containerfile does not extract the tarball")
        self.assertLess(check.start(), extract.start(), "the tarball is extracted before it is checked")

    def test_release_file_is_written(self):
        text = containerfile()
        self.assertIn("/usr/local/share/oc-mirror/release", text)
        self.assertIn("release=%s", text)
        self.assertIn("tarball_sha256=%s", text)


if __name__ == "__main__":
    unittest.main()
