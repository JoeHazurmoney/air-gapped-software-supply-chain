"""Tests for bin/tools.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import tools  # noqa: E402

OK = b"File: main.cvd\nBuild time: 01 Jan 2026 00:00 +0000\nVersion: 27\nVerification OK.\n"
BAD = b"File: main.cvd\nVersion: 27\nVerification FAILED.\n"

OUTPUTS = {
    "python3": (b"Python 3.12.9\n", b""),
    "git": (b"git version 2.47.1\n", b""),
    "gpg": (b"gpg (GnuPG) 2.4.5\nlibgcrypt 1.11\n", b""),
    "rpm": (b"RPM version 4.19.1.1\n", b""),
    "skopeo": (b"skopeo version 1.18.1\n", b""),
    "cosign": (b"GitVersion:    v3.1.4\nGitCommit:     abc\n", b""),
    "sigtool": (b"ClamAV 1.4.3/27000/Mon Jan  1 2026\n", b""),
    "clamscan": (b"ClamAV 1.4.6/28191/Tue Nov 25 08:31:00 2026\n", b""),
    "zstd": (b"*** Zstandard CLI (64-bit) v1.5.5, by Yann Collet ***\n", b""),
    "syft": (b"Application:   syft\nVersion:       1.57.2\nBuildDate:     2026-11-16T20:05:41Z\n", b""),
    # Real output. grype also prints a `Syft Version:` line; the parser must not take that one.
    "grype": (b"Application:         grype\nVersion:             0.122.1\nSyft Version:        v1.57.2\n", b""),
    "trivy": (b"Version: 0.76.2\n", b""),
}


class FakeRun(tools.Tools):
    def __init__(self, outputs):
        self.outputs = outputs

    def run(self, argv, stdin=None):
        out, err = self.outputs[argv[0]]
        return 0, out, err


FIX = os.path.join(HERE, "fixtures")


def fixture(*parts):
    with open(os.path.join(FIX, *parts), "rb") as f:
        return f.read()


class ToolsTest(unittest.TestCase):
    def test_run_oserror_is_toolerror(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("no such tool")):
            with self.assertRaises(tools.ToolError):
                tools.Tools().run(["nope"])

    def test_run_returns_exit_code_and_streams(self):
        rc, out, err = tools.Tools().run(["python3", "-c", "import sys; print('a'); sys.exit(3)"])
        self.assertEqual((rc, out.strip()), (3, b"a"))

    def test_versions_reads_each_tool(self):
        got = FakeRun(OUTPUTS).versions()
        self.assertEqual(got, [
            {"name": "python3", "version": "3.12.9"}, {"name": "git", "version": "2.47.1"},
            {"name": "gpg", "version": "2.4.5"}, {"name": "rpm", "version": "4.19.1.1"},
            {"name": "skopeo", "version": "1.18.1"}, {"name": "cosign", "version": "3.1.4"},
            {"name": "sigtool", "version": "1.4.3"}, {"name": "clamscan", "version": "1.4.6"},
            {"name": "zstd", "version": "1.5.5"}, {"name": "syft", "version": "1.57.2"},
            {"name": "grype", "version": "0.122.1"}, {"name": "trivy", "version": "0.76.2"}])

    def test_versions_include_scanners(self):
        got = {v["name"]: v["version"] for v in FakeRun(OUTPUTS).versions()}
        self.assertEqual((got["syft"], got["grype"], got["trivy"]), ("1.57.2", "0.122.1", "0.76.2"))

    def test_versions_lists_clamscan_and_zstd(self):
        got = FakeRun(OUTPUTS).versions()
        self.assertTrue({"sigtool", "clamscan", "zstd"} <= {v["name"] for v in got})
        by_name = {v["name"]: v["version"] for v in got}
        self.assertEqual(by_name["clamscan"], "1.4.6")
        self.assertEqual(by_name["zstd"], "1.5.5")

    def test_versions_unknown_output_is_toolerror(self):
        outputs = dict(OUTPUTS, rpm=(b"hello\n", b""))
        with self.assertRaises(tools.ToolError):
            FakeRun(outputs).versions()

    def test_parse_sigtool_ok_and_bad(self):
        self.assertEqual(tools.parse_sigtool_info(0, OK), (True, "27", None))
        self.assertEqual(tools.parse_sigtool_info(1, BAD), (False, "27", None))
        self.assertEqual(tools.parse_sigtool_info(0, BAD), (False, "27", None))

    def test_parse_sigtool_crash_or_no_output_is_toolerror(self):
        for rc, out in ((-11, b""), (-9, OK), (127, b""), (126, b"sh: not executable\n"),
                        (1, b"garbage\n")):
            with self.assertRaises(tools.ToolError, msg=(rc, out)):
                tools.parse_sigtool_info(rc, out)

    def test_parse_sigtool_corrupt_cvd_is_a_verdict(self):
        # Real output from sigtool 1.4 in vet-tools: a .cvd cut to 100 bytes, and a text file.
        # sigtool prints these ERROR lines on stderr and nothing on stdout.
        for name in ("corrupt-truncated.txt", "corrupt-not-a-cvd.txt", "corrupt-empty.txt"):
            err = fixture("sigtool", name)
            self.assertEqual(tools.parse_sigtool_info(1, b"", err), (False, "", "CORRUPT_CVD"), name)

    def test_parse_sigtool_corrupt_header_but_crash_is_still_a_fault(self):
        err = fixture("sigtool", "corrupt-truncated.txt")
        with self.assertRaises(tools.ToolError):
            tools.parse_sigtool_info(-11, b"", err)

    def test_parse_sigtool_truncated_body_is_a_plain_failure(self):
        # a .cvd cut to 1000 bytes: the header reads, the integrity check fails
        out = fixture("sigtool", "truncated-body-stdout.txt")
        err = fixture("sigtool", "truncated-body-stderr.txt")
        self.assertEqual(tools.parse_sigtool_info(1, out, err), (False, "339", None))

    def test_run_timeout_is_toolerror(self):
        with self.assertRaises(tools.ToolError):
            tools.Tools().run(["python3", "-c", "import time; time.sleep(5)"], timeout=0.2)

    def test_run_timeout_is_a_tooltimeout_and_a_start_failure_is_not(self):
        with self.assertRaises(tools.ToolTimeout):
            tools.Tools().run(["python3", "-c", "import time; time.sleep(5)"], timeout=0.2)
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("no such tool")):
            with self.assertRaises(tools.ToolError) as cm:
                tools.Tools().run(["nope"])
        self.assertNotIsInstance(cm.exception, tools.ToolTimeout)

    def test_parse_sigtool_ok_without_version_is_toolerror(self):
        with self.assertRaises(tools.ToolError):
            tools.parse_sigtool_info(0, b"Verification OK.\n")

    def test_primary_fingerprints_fixture(self):
        self.assertEqual(tools.primary_fingerprints(fixture("gpg", "show-keys-alma.txt")),
                         ["EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572"])

    def test_primary_fingerprints_skips_subkeys_and_finds_each_primary(self):
        colons = (b"pub:-:4096:1:AAAA:1::::::::\nfpr:::::::::" + b"a" * 40 + b":\n"
                  b"sub:-:4096:1:BBBB:1::::::::\nfpr:::::::::" + b"b" * 40 + b":\n"
                  b"pub:-:4096:1:CCCC:1::::::::\nfpr:::::::::" + b"c" * 40 + b":\n")
        self.assertEqual(tools.primary_fingerprints(colons), ["A" * 40, "C" * 40])
        self.assertEqual(tools.primary_fingerprints(b""), [])

    def test_parse_rpmkeys_fixtures(self):
        self.assertEqual(tools.parse_rpmkeys(0, fixture("rpmkeys", "Kv-ok.txt")), "ok")
        self.assertEqual(tools.parse_rpmkeys(1, fixture("rpmkeys", "Kv-nokey.txt")), "nokey")
        self.assertEqual(tools.parse_rpmkeys(1, fixture("rpmkeys", "Kv-bad.txt")), "bad")

    def test_parse_rpmkeys_untrusted_signature_states_are_bad_not_a_fault(self):
        # Built by hand: the lab never printed these states. Like EXPKEYSIG/REVKEYSIG in the gpg
        # parser, a signature rpm does not accept is a verdict about the file, not a tool fault.
        for state in ("NOTTRUSTED", "UNKNOWN", "NOTFOUND"):
            out = ("x.rpm:\n    Header SHA256 digest: OK\n    Header RSA signature, key ID 8483c65d: %s\n"
                   "    Payload SHA256 digest: OK\n" % state).encode()
            self.assertEqual(tools.parse_rpmkeys(1, out), "bad", state)
        # With exit 0 these lines are still not an OK signature, so not "ok"; and a crash is a fault.
        out = b"x.rpm:\n    Header RSA signature, key ID 8483c65d: NOTTRUSTED\n"
        self.assertEqual(tools.parse_rpmkeys(0, out), "nokey")
        with self.assertRaises(tools.ToolError):
            tools.parse_rpmkeys(-11, out)

    def test_parse_rpmkeys_unsigned_rpm_is_nokey(self):
        out = b"x.rpm:\n    Header SHA256 digest: OK\n    Payload SHA256 digest: OK\n    MD5 digest: OK\n"
        self.assertEqual(tools.parse_rpmkeys(0, out), "nokey")

    def test_parse_gpg_status_fixtures(self):
        pin = "F6403F6544A38863DAA0B6E03F01618A51312F3F"
        self.assertEqual(tools.parse_gpg_status(fixture("gpg", "verify-valid.txt"), pin), "valid")
        self.assertEqual(tools.parse_gpg_status(fixture("gpg", "verify-badsig.txt"), pin), "bad")
        self.assertEqual(tools.parse_gpg_status(fixture("gpg", "verify-no-key.txt"), pin), "other-key")
        self.assertEqual(tools.parse_gpg_status(fixture("gpg", "verify-valid.txt"), "A" * 40), "other-key")

    def test_parse_rpmkeys_corrupt_rpm_is_a_verdict(self):
        # Real rpmkeys 4.19 output: a text file named .rpm, an empty .rpm, and a jq rpm cut to
        # 2000 bytes all print only the file's name line and exit 1.
        for name in ("Kv-corrupt-not-an-rpm.txt", "Kv-corrupt-truncated.txt"):
            self.assertEqual(tools.parse_rpmkeys(1, fixture("rpmkeys", name)), "corrupt", name)

    def test_parse_rpmkeys_corrupt_but_crash_or_empty_is_a_fault(self):
        for rc, out in ((-11, b"x.rpm:\n"), (1, b""), (127, b"")):
            with self.assertRaises(tools.ToolError, msg=(rc, out)):
                tools.parse_rpmkeys(rc, out)

    def test_parse_gpg_status_expired_or_revoked_key_is_not_valid(self):
        # Built by hand from gpg's documented status lines (the lab has no expired key).
        pin = "F6403F6544A38863DAA0B6E03F01618A51312F3F"
        valid = fixture("gpg", "verify-valid.txt").decode()
        for tag, want in (("EXPKEYSIG", "expired"), ("REVKEYSIG", "revoked")):
            out = valid.replace("GOODSIG", tag).encode()
            self.assertEqual(tools.parse_gpg_status(out, pin), want)

    def test_primary_fingerprints_short_fpr_line_is_toolerror(self):
        with self.assertRaises(tools.ToolError):
            tools.primary_fingerprints(b"pub:-:4096:1:AAAA:1::::::::\nfpr:::\n")

    def test_unknown_output_is_toolerror(self):
        with self.assertRaises(tools.ToolError):
            tools.parse_rpmkeys(1, b"error: cannot open Packages database\n")
        with self.assertRaises(tools.ToolError):
            tools.parse_rpmkeys(-9, fixture("rpmkeys", "Kv-ok.txt"))
        with self.assertRaises(tools.ToolError):
            tools.parse_rpmkeys(0, b"")
        with self.assertRaises(tools.ToolError):
            tools.parse_gpg_status(b"gpg: some words\n", "A" * 40)
        with self.assertRaises(tools.ToolError):
            tools.parse_gpg_status(b"", "A" * 40)

    def test_rpm_qf_is_rpms_own_escape(self):
        # rpm reads backslash-n itself, so the string holds a backslash, not a newline.
        self.assertEqual(tools.RPM_QF, "%{NAME}\\n%{EPOCHNUM}\\n%{VERSION}\\n%{RELEASE}\\n%{ARCH}\\n%{SOURCERPM}\\n")
        self.assertNotIn("\n", tools.RPM_QF)

    def test_parse_rpm_query_plain(self):
        out = b"jq\n0\n1.7.1\n13.el10_3\nx86_64\njq-1.7.1-13.el10_3.src.rpm\n"
        self.assertEqual(tools.parse_rpm_query(0, out), ("jq", 0, "1.7.1", "13.el10_3", "x86_64"))
        out = b"gdbm\n1\n1.23\n12.el10_0\nx86_64\ngdbm-1.23-12.el10_0.src.rpm\n"
        self.assertEqual(tools.parse_rpm_query(0, out), ("gdbm", 1, "1.23", "12.el10_0", "x86_64"))

    def test_parse_rpm_query_source_rpm_is_src(self):
        out = b"jq\n0\n1.7.1\n13.el10_3\nx86_64\n(none)\n"
        self.assertEqual(tools.parse_rpm_query(0, out), ("jq", 0, "1.7.1", "13.el10_3", "src"))

    def test_parse_rpm_query_bad_exit_is_toolerror(self):
        for rc in (1, -11):
            with self.assertRaises(tools.ToolError) as caught:
                tools.parse_rpm_query(rc, b"jq\n0\n1.7.1\n13.el10_3\nx86_64\n(none)\n")
            self.assertNotIsInstance(caught.exception, tools.RpmQueryOutput)

    def test_parse_rpm_query_hostile_output_is_rpmqueryoutput(self):
        def q(*fields):
            return ("\n".join(fields) + "\n").encode()

        good = ["jq", "0", "1.7.1", "13.el10_3", "x86_64", "jq.src.rpm"]
        bad = [b"", q("jq"), q(*good[:5]), q(*good + ["extra"]),
               q("jq", "x", *good[2:]),            # epoch not a number
               q("jq", "-1", *good[2:]),
               q("jq", "0", "", *good[3:]),        # empty version
               q("j q", *good[1:]),                # a space in the name
               q("j\x01q", *good[1:]),             # a control character
               q(*good[:5]) + b"jq.src.rpm"]       # no final newline
        for out in bad:
            with self.assertRaises(tools.RpmQueryOutput, msg=out):
                tools.parse_rpm_query(0, out)


if __name__ == "__main__":
    unittest.main()
