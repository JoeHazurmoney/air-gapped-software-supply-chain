"""The scanners baked into vet-tools match the catalog's pins (story P1-F4-S5, AC9).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The job can't vet its own scanner before it has one, so the Containerfile carries the release
binaries. Each Containerfile sha256 must equal the sha256 the catalog entry pins, or the image
would run a build the catalog never reviewed.
"""
import os
import re
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # .../lab
CONTAINERFILE = os.path.join(LAB, "images", "vet-tools", "Containerfile")
ENTRIES = os.path.join(os.path.dirname(LAB), "catalog", "entries")


def containerfile_args():
    with open(CONTAINERFILE, encoding="utf-8") as f:
        return dict(re.findall(r"^ARG (\w+)=(\S+)\s*$", f.read(), re.M))


def entry(name):
    with open(os.path.join(ENTRIES, name + ".yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


# The seeded vetting project has neither the Containerfile nor the catalog beside it, so this
# check runs only in the repo, where run-tests.sh runs it.
@unittest.skipUnless(os.path.exists(CONTAINERFILE) and os.path.isdir(ENTRIES),
                     "no Containerfile or catalog here (not the repo layout)")
class ToolPinTests(unittest.TestCase):
    def check_pin(self, name):
        args = containerfile_args()
        e = entry(name)
        up = name.upper()
        self.assertEqual(args[up + "_SHA256"], e["verification"]["sha256"])
        # The version in the Containerfile is the one in the entry's download URL.
        self.assertIn("/v%s/" % args[up + "_VERSION"], e["source"]["url"])

    def test_syft_pin_matches_catalog(self):
        self.check_pin("syft")

    def test_grype_pin_matches_catalog(self):
        self.check_pin("grype")

    def test_trivy_pin_matches_catalog(self):
        self.check_pin("trivy")

    def test_oc_mirror_pin_matches_catalog(self):
        # The approve job moves an OpenShift set with this oc-mirror (P1-F5-S2). It must be the
        # build the catalog pinned, in both entries that name it, or the move would run a build
        # nobody reviewed.
        args = containerfile_args()
        client = entry("oc-mirror-client")
        operators = entry("ocp-operators")
        self.assertEqual(args["OC_MIRROR_SHA256"], client["verification"]["sha256"])
        self.assertIn("/%s/" % args["OC_MIRROR_VERSION"], client["source"]["url"])
        self.assertEqual(args["OC_MIRROR_VERSION"], str(operators["source"]["oc_mirror_version"]))
        # The download is checked against the pin. The release file also names the sha256, so
        # count only the line that feeds sha256sum.
        with open(CONTAINERFILE, encoding="utf-8") as f:
            text = f.read()
        checks = [ln for ln in text.splitlines() if "${OC_MIRROR_SHA256}" in ln and "sha256sum -c -" in ln]
        self.assertEqual(len(checks), 1)
        self.assertRegex(checks[0], r"echo \"\$\{OC_MIRROR_SHA256\}\s+\S+\" \| sha256sum -c -")

    def test_every_scanner_download_is_checked(self):
        with open(CONTAINERFILE, encoding="utf-8") as f:
            text = f.read()
        # Each ARG has its own `${X_SHA256}  <file>` line piped to `sha256sum -c -`, so deleting
        # one check can't hide behind the others.
        for up in ("COSIGN", "SYFT", "GRYPE", "TRIVY"):
            self.assertRegex(text, r"(?m)^ARG %s_SHA256=" % up)
            lines = [ln for ln in text.splitlines() if "${%s_SHA256}" % up in ln]
            self.assertEqual(len(lines), 1, up)
            self.assertRegex(lines[0], r"echo \"\$\{%s_SHA256\}\s+\S+\" \| sha256sum -c -" % up)

    def test_unshare_is_installed(self):
        # The analysis runs each tool in a fresh network namespace with unshare (util-linux).
        with open(CONTAINERFILE, encoding="utf-8") as f:
            self.assertIn("unshare --help", f.read())


if __name__ == "__main__":
    unittest.main()
