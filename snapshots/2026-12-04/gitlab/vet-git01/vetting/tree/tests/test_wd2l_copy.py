"""Tests for the vendored wd2l files in bin/wd2l/ (story P1-F4-S5, AC6 and AC8).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The two files are copies of the wd2l repo's vuln_gate.py and sbom_report.py. Each has a header and
a few marked local changes. These tests put the upstream text back and check its sha256, so a stray
edit to any other line is caught. Change the pins below only when the copy moves to a newer wd2l
commit, and update the header's commit line with them.
"""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WD2L = os.path.join(os.path.dirname(HERE), "bin", "wd2l")

COMMIT = "3afda9027d9eb75f1266db0dda6cfdb860966c09"
REPO = "architecture-wiredata-to-log"
# sha256 of each file's text at COMMIT (`git show 3afda90:<path> | sha256sum` in the wd2l repo).
UPSTREAM = {
    "vuln_gate.py": "8f826f6356d8fb3079e54c6d94cafe1123b10def80ba9227285a11d8bc91a0b9",
    "sbom_report.py": "d11f6beac3541f0cb4b8ba6611f90841f434da0ba6bbec8178772d198bb81e80",
}
UPSTREAM_PATH = {
    "vuln_gate.py": "packaging/container/vuln_gate.py",
    "sbom_report.py": "packaging/release/sbom_report.py",
}

HEADER_START = "# WD2L COPY HEADER"
HEADER_END = "# END WD2L COPY HEADER"
LOCAL_START = "# LOCAL CHANGE (P1-F4-S5):"
LOCAL_END = "# END LOCAL CHANGE"
UPSTREAM_MARK = "# UPSTREAM: "


def read(path):
    """The file's text with its line ends untouched (an LF checkout must stay LF)."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def restore(text):
    """The upstream text: no header, no local lines, and each `# UPSTREAM: ` line put back."""
    out, in_header, in_local = [], False, False
    for line in text.splitlines(keepends=True):
        bare = line.strip()
        if in_header:
            in_header = bare != HEADER_END
        elif in_local:
            if bare == LOCAL_END:
                in_local = False
            elif line.lstrip().startswith(UPSTREAM_MARK):
                out.append(line.lstrip()[len(UPSTREAM_MARK):])
        elif bare == HEADER_START:
            in_header = True
        elif bare.startswith(LOCAL_START):
            in_local = True
        else:
            out.append(line)
    return "".join(out)


def upstream_text(path):
    return restore(read(path))


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CopyTests(unittest.TestCase):
    def test_vuln_gate_matches_upstream(self):
        text = upstream_text(os.path.join(WD2L, "vuln_gate.py"))
        self.assertEqual(sha256_text(text), UPSTREAM["vuln_gate.py"])

    def test_sbom_report_matches_upstream(self):
        text = upstream_text(os.path.join(WD2L, "sbom_report.py"))
        self.assertEqual(sha256_text(text), UPSTREAM["sbom_report.py"])

    def test_vuln_gate_local_changes_listed(self):
        # The header lists the S5 coverage change only. Taylor dropped the S7 Critical rule (2026-11-28),
        # so gate() is wd2l's and no S7 marker may stay in the file.
        text = read(os.path.join(WD2L, "vuln_gate.py"))
        head = text.split(HEADER_END)[0]
        self.assertIn("Local changes (story P1-F4-S5)", head)
        self.assertNotIn("P1-F4-S7", text)
        self.assertNotIn("Critical", head)
        markers = [l.strip() for l in text.splitlines() if l.strip().startswith(LOCAL_START)]
        self.assertTrue(markers)
        self.assertTrue(all(m.startswith("# LOCAL CHANGE (P1-F4-S5):") for m in markers), markers)

    def test_header_names_repo_path_commit(self):
        for name in UPSTREAM:
            text = read(os.path.join(WD2L, name))
            head = text.split(HEADER_END)[0]
            self.assertIn(HEADER_START, head, name)
            self.assertIn(REPO, head, name)
            self.assertIn(UPSTREAM_PATH[name], head, name)
            self.assertIn(COMMIT, head, name)

    def test_changed_upstream_line_fails(self):
        # Edit one line that is not local and not in the header: the restored text must differ.
        for name in UPSTREAM:
            lines = read(os.path.join(WD2L, name)).splitlines(keepends=True)
            # A top-level import is never in the header or a local block.
            i = next(n for n, x in enumerate(lines) if x.startswith("import "))
            lines[i] = lines[i].replace("import ", "import  ", 1)
            with tempfile.TemporaryDirectory() as td:
                p = os.path.join(td, name)
                with open(p, "w", encoding="utf-8", newline="") as f:
                    f.write("".join(lines))
                self.assertNotEqual(sha256_text(upstream_text(p)), UPSTREAM[name], name)

    def test_changed_upstream_comment_line_fails(self):
        # A replaced line that was edited inside its # UPSTREAM: copy also breaks the hash.
        path = os.path.join(WD2L, "vuln_gate.py")
        text = read(path)
        self.assertIn(UPSTREAM_MARK + "def coverage(", text)
        broken = text.replace(UPSTREAM_MARK + "def coverage(", UPSTREAM_MARK + "def coverage_(", 1)
        self.assertNotEqual(sha256_text(restore(broken)), UPSTREAM["vuln_gate.py"])

    def test_local_change_blocks_are_closed(self):
        for name in UPSTREAM:
            text = read(os.path.join(WD2L, name))
            starts = [x for x in text.splitlines() if x.strip().startswith(LOCAL_START)]
            ends = [x for x in text.splitlines() if x.strip() == LOCAL_END]
            self.assertEqual(len(starts), len(ends), name)
            self.assertEqual(text.count(HEADER_START), 1, name)
            self.assertEqual(text.count(HEADER_END), 1, name)
            # No block opens inside another one.
            depth = 0
            for x in text.splitlines():
                if x.strip().startswith(LOCAL_START):
                    depth += 1
                elif x.strip() == LOCAL_END:
                    depth -= 1
                self.assertIn(depth, (0, 1), name)
            self.assertEqual(depth, 0, name)

    def test_sbom_report_has_only_the_two_rpm_view_changes(self):
        # The live run showed an RPM's view as one component: syft's FILE root. Two marked changes fix
        # it. A third would need its own reason, so this count must change with it.
        text = read(os.path.join(WD2L, "sbom_report.py"))
        starts = [x for x in text.splitlines() if x.strip().startswith(LOCAL_START)]
        self.assertEqual(len(starts), 2)
        self.assertTrue(all("RPM" in x for x in starts), starts)

    def test_files_use_lf(self):
        for name in UPSTREAM:
            with open(os.path.join(WD2L, name), "rb") as f:
                self.assertNotIn(b"\r", f.read(), name)


class CoverageTests(unittest.TestCase):
    """The one local change: a distro is covered when the database's OS table lists it."""

    @classmethod
    def setUpClass(cls):
        cls.gate = load_module(os.path.join(WD2L, "vuln_gate.py"), "vuln_gate_under_test")

    UBUNTU = {"distro": {"name": "ubuntu", "version": "22.04"}, "matches": []}

    def test_listed_distro_is_covered(self):
        c = self.gate.coverage("grype", self.UBUNTU, {("ubuntu", "22")})
        self.assertTrue(c["os_packages"])
        self.assertEqual(c["os"], "ubuntu 22.04")

    def test_unlisted_distro_is_not_covered(self):
        c = self.gate.coverage("grype", self.UBUNTU, {("almalinux", "10")})
        self.assertFalse(c["os_packages"])

    def test_different_major_is_not_covered(self):
        c = self.gate.coverage("grype", self.UBUNTU, {("ubuntu", "24")})
        self.assertFalse(c["os_packages"])

    def test_no_distro_is_not_covered(self):
        c = self.gate.coverage("grype", {"matches": []}, {("ubuntu", "22")})
        self.assertFalse(c["os_packages"])
        self.assertEqual(c["os"], "")

    def test_old_fixed_list_no_longer_decides(self):
        # Upstream called redhat covered; here the database's table decides, so an empty table says no.
        doc = {"distro": {"name": "redhat", "version": "9.8"}, "matches": []}
        self.assertFalse(self.gate.coverage("grype", doc, set())["os_packages"])

    def test_trivy_never_counts(self):
        doc = {"SchemaVersion": 2, "ArtifactName": "x", "Metadata": {"OS": {"Family": "ubuntu", "Name": "22.04"}}}
        c = self.gate.coverage("trivy", doc, {("ubuntu", "22")})
        self.assertFalse(c["os_packages"])
        self.assertTrue(c["secrets"])

    def test_two_argument_call_reads_the_rows_file(self):
        # sbom_report.py calls coverage(kind, doc) with two arguments; the job names the rows in a file.
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "os_rows.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump([["ubuntu", "22"]], f)
            old = os.environ.get("WD2L_OS_ROWS")
            os.environ["WD2L_OS_ROWS"] = p
            try:
                self.assertTrue(self.gate.coverage("grype", self.UBUNTU)["os_packages"])
            finally:
                if old is None:
                    del os.environ["WD2L_OS_ROWS"]
                else:
                    os.environ["WD2L_OS_ROWS"] = old

    def test_two_argument_call_without_rows_is_not_covered(self):
        old = os.environ.pop("WD2L_OS_ROWS", None)
        try:
            self.assertFalse(self.gate.coverage("grype", self.UBUNTU)["os_packages"])
        finally:
            if old is not None:
                os.environ["WD2L_OS_ROWS"] = old


if __name__ == "__main__":
    unittest.main()
