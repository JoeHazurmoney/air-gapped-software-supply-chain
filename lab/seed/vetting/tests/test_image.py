"""Checks that the vet-tools image has the tools the vetting job needs.

These run only inside the image. Elsewhere (for example an MR pipeline on
another image) cosign is missing, so the class is skipped and the run doesn't
fail for the wrong reason.
"""
import json
import shutil
import subprocess
import unittest

COSIGN_VERSION = "v3.1.4"  # keep in step with lab/images/vet-tools/Containerfile


@unittest.skipUnless(shutil.which("cosign"), "not running in the vet-tools image")
class TestImage(unittest.TestCase):
    def test_tools_present(self):
        for argv in (["gpg", "--version"], ["rpmkeys", "--version"],
                     ["skopeo", "--version"], ["cosign", "version", "--json"],
                     ["sigtool", "--version"], ["git", "--version"]):
            with self.subTest(tool=argv[0]):
                r = subprocess.run(argv, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_cosign_is_pinned_version(self):
        r = subprocess.run(["cosign", "version", "--json"], capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["gitVersion"], COSIGN_VERSION)

    def test_yaml_imports(self):
        import yaml  # noqa: F401


if __name__ == "__main__":
    unittest.main()
