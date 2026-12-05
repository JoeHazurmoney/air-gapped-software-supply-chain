"""Tests for bin/sbom.py (story P1-F4-S5).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The tools are faked here: `FakeRun` stands in for subprocess.run and writes the output files a real
syft or grype would. The fixtures are small hand-made files shaped like the real tools' output.
The real Trivy is in test_trivy_real.py.
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import sbom  # noqa: E402
import vuln_db  # noqa: E402
from clamscan import NoMemory  # noqa: E402
from tools import ToolError  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def fixture(*parts):
    with open(os.path.join(FIX, *parts), "rb") as f:
        return f.read()


OUTPUTS = re.compile(r"^(syft-json|spdx-json|cyclonedx-json|json)=(.+)$")
SYFT_FILES = {"syft-json": "syft.json", "spdx-json": "spdx.json", "cyclonedx-json": "cdx.json"}


class FakeRun:
    """A subprocess.run that records its calls and writes the files a tool would write for `-o fmt=path`."""

    def __init__(self, rc=0, out=b"", err=b"", exc=None, grype=None, files=True):
        self.rc, self.out, self.err, self.exc, self.files = rc, out, err, exc, files
        self.grype = grype if grype is not None else fixture("grype", "grype-ubuntu-image.json")
        self.calls = []

    def __call__(self, argv, env=None, capture_output=None, timeout=None, check=None):
        self.calls.append({"argv": list(argv), "env": env, "timeout": timeout})
        if self.exc:
            raise self.exc
        if self.files and self.rc == 0:
            for a in argv:
                m = OUTPUTS.match(a)
                if m and m.group(1) == "json":
                    with open(m.group(2), "wb") as f:
                        f.write(self.grype)
                elif m:
                    with open(m.group(2), "wb") as f:
                        f.write(fixture("syft", SYFT_FILES[m.group(1)]))
        return subprocess.CompletedProcess(argv, self.rc, self.out, self.err)


def room(mb=5000):
    return lambda: mb


QUIET = lambda: (0, 0)  # noqa: E731  the kernel's OOM kill counters, never rising


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = tmp.name
        self.out = os.path.join(self.work, "out")
        os.mkdir(self.out)
        self.cache = os.path.join(self.work, "grype-db")

    def kw(self, run, **extra):
        kw = {"run": run, "room": room(), "oom": QUIET}
        kw.update(extra)
        return kw

    def syft(self, run, **extra):
        return sbom.Syft(self.work, 1500, **self.kw(run, **extra))

    def grype(self, run, **extra):
        return sbom.Grype(self.work, 1500, self.cache, **self.kw(run, **extra))

    def trivy(self, run, **extra):
        return sbom.TrivySecrets(self.work, 1500, **self.kw(run, **extra))

    def syft_json(self):
        path = os.path.join(self.out, "syft.json")
        with open(path, "wb") as f:
            f.write(fixture("syft", "syft.json"))
        return path


class OfflineTests(unittest.TestCase):
    def test_offline_wraps_with_unshare(self):
        self.assertEqual(sbom.offline(["syft", "scan", "dir:/x"], "unshare"),
                         ["unshare", "--user", "--map-root-user", "--net", "--", "syft", "scan", "dir:/x"])

    def test_offline_switches_mode_leaves_the_command_alone(self):
        argv = ["grype", "db", "status"]
        self.assertEqual(sbom.offline(argv, "switches"), argv)
        self.assertIsNot(sbom.offline(argv, "switches"), argv)  # a copy: the caller's list is never changed

    def test_offline_refuses_an_unknown_mode(self):
        with self.assertRaises(ValueError):
            sbom.offline(["x"], "none")

    def test_offline_for_fits_vuln_dbs_one_argument_callable(self):
        wrap = sbom.offline_for("unshare")
        self.assertEqual(wrap(["grype", "db", "import", "/a"])[:5], ["unshare", "--user", "--map-root-user", "--net", "--"])
        self.assertEqual(sbom.offline_for("switches")(["grype"]), ["grype"])
        with self.assertRaises(ValueError):
            sbom.offline_for("bad")

    def test_offline_for_is_what_vuln_db_calls(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, b"", b"stop here")
        with self.assertRaises(vuln_db.NoVulnDb):
            vuln_db._grype(run, sbom.offline_for("unshare"), ["grype", "db", "status", "-o", "json"], "/c")
        self.assertEqual(calls[0][:5], ["unshare", "--user", "--map-root-user", "--net", "--"])
        self.assertEqual(calls[0][5:], ["grype", "db", "status", "-o", "json"])

    def test_grype_db_run_env_has_no_job_token(self):
        seen = []

        def run(argv, **kw):
            seen.append(kw["env"])
            return subprocess.CompletedProcess(argv, 1, b"", b"stop here")
        with mock.patch.dict(os.environ, {"CI_JOB_TOKEN": "glcbt-secret"}):
            with self.assertRaises(vuln_db.NoVulnDb):
                vuln_db._grype(run, None, ["grype", "db", "status"], "/c")
        self.assertNotIn("CI_JOB_TOKEN", seen[0])
        self.assertEqual(seen[0]["GRYPE_DB_CACHE_DIR"], "/c")


class ToolRunTests(Base):
    """What every tool does before and after a run."""

    def test_offline_env_switches_always_set(self):
        for mode in ("unshare", "switches"):
            for make, call in ((lambda r, m: self.syft(r, mode=m), lambda t: t.sbom("dir:/t", self.out)),
                               (lambda r, m: self.grype(r, mode=m), lambda t: t.scan(self.syft_json())),
                               (lambda r, m: self.trivy(r, mode=m), lambda t: t.scan("/oci/x"))):
                run = FakeRun(out=fixture("trivy", "trivy-clean.json"))
                call(make(run, mode))
                env = run.calls[0]["env"]
                self.assertEqual(env["SYFT_CHECK_FOR_APP_UPDATE"], "false", mode)
                self.assertEqual(env["GRYPE_CHECK_FOR_APP_UPDATE"], "false")
                self.assertEqual(env["GRYPE_DB_AUTO_UPDATE"], "false")
                self.assertEqual(env["GRYPE_DB_VALIDATE_AGE"], "false")
                self.assertEqual(env["GOMEMLIMIT"], "1000MiB")
                self.assertEqual(env["TMPDIR"], os.path.join(self.work, "tmp"))
                self.assertTrue(os.path.isdir(env["TMPDIR"]))

    def test_tool_env_has_no_job_token(self):
        old = {k: os.environ.get(k) for k in ("CI_JOB_TOKEN", "REGISTRY_PASSWORD")}
        os.environ.update(CI_JOB_TOKEN="glcbt-secret", REGISTRY_PASSWORD="hunter2")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])
        for make, call in ((lambda r: self.syft(r), lambda t: t.sbom("dir:/t", self.out)),
                           (lambda r: self.grype(r), lambda t: t.scan(self.syft_json())),
                           (lambda r: self.trivy(r), lambda t: t.scan("/oci/x"))):
            run = FakeRun(out=fixture("trivy", "trivy-clean.json"))
            call(make(run))
            env = run.calls[0]["env"]
            self.assertNotIn("CI_JOB_TOKEN", env)
            self.assertNotIn("REGISTRY_PASSWORD", env)
            self.assertLessEqual(set(env) - {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "HOME"},
                                 {"SYFT_CHECK_FOR_APP_UPDATE", "GOMEMLIMIT", "TMPDIR", "GRYPE_DB_CACHE_DIR",
                                  *vuln_db.GRYPE_ENV})

    def test_the_wrapper_is_used_in_unshare_mode_only(self):
        run = FakeRun()
        self.syft(run, mode="unshare").sbom("dir:/t", self.out)
        self.assertEqual(run.calls[0]["argv"][:5], ["unshare", "--user", "--map-root-user", "--net", "--"])
        run = FakeRun()
        self.syft(run, mode="switches").sbom("dir:/t", self.out)
        self.assertEqual(run.calls[0]["argv"][0], "syft")

    def test_every_run_has_the_analyse_timeout(self):
        run = FakeRun()
        self.syft(run).sbom("dir:/t", self.out)
        self.assertEqual(run.calls[0]["timeout"], sbom.ANALYSE_TIMEOUT)
        self.assertEqual(sbom.ANALYSE_TIMEOUT, 1800)

    def test_tool_timeout_is_failed_not_fault(self):
        gone = subprocess.TimeoutExpired("x", 1)
        for call, code in ((lambda: self.syft(FakeRun(exc=gone)).sbom("dir:/t", self.out), "SBOM_FAILED"),
                           (lambda: self.grype(FakeRun(exc=gone)).scan(self.syft_json()), "VULN_SCAN_FAILED"),
                           (lambda: self.trivy(FakeRun(exc=gone)).scan("/oci/x"), "SECRET_SCAN_FAILED")):
            with self.assertRaises(sbom.AnalysisFailed) as cm:
                call()
            self.assertEqual(cm.exception.code, code)
            self.assertIn("no answer after", cm.exception.detail)

    def test_missing_binary_is_tool_error(self):
        with self.assertRaises(ToolError) as cm:
            self.syft(FakeRun(exc=FileNotFoundError()), mode="switches").sbom("dir:/t", self.out)
        self.assertIn("syft", str(cm.exception))
        self.assertNotIsInstance(cm.exception, NoMemory)
        with self.assertRaises(ToolError):
            self.trivy(FakeRun(exc=PermissionError())).scan("/oci/x")

    def test_low_memory_is_no_memory(self):
        run = FakeRun()
        with self.assertRaises(NoMemory):
            self.syft(run, room=room(1499)).sbom("dir:/t", self.out)
        self.assertEqual(run.calls, [])  # nothing ran
        self.syft(run, room=room(1500)).sbom("dir:/t", self.out)  # exactly the floor is enough
        self.assertEqual(len(run.calls), 1)

    def test_every_tool_checks_memory_first(self):
        for call in (lambda: self.grype(FakeRun(), room=room(10)).scan(self.syft_json()),
                     lambda: self.trivy(FakeRun(), room=room(10)).scan("/oci/x")):
            with self.assertRaises(NoMemory):
                call()

    def test_an_oom_kill_during_a_run_is_no_memory(self):
        counters = iter([(0, 0), (1, 0)])
        with self.assertRaises(NoMemory):
            self.syft(FakeRun(rc=-9), oom=lambda: next(counters)).sbom("dir:/t", self.out)

    def test_unshare_that_cannot_run_is_a_fault_not_a_failed_subject(self):
        run = FakeRun(rc=1, err=b"unshare: unshare failed: Operation not permitted\n")
        with self.assertRaises(ToolError) as cm:
            self.syft(run).sbom("dir:/t", self.out)
        self.assertIn("unshare", str(cm.exception))
        # In switches mode the same words from a tool are only a failed subject.
        with self.assertRaises(sbom.AnalysisFailed):
            self.syft(run, mode="switches").sbom("dir:/t", self.out)

    def test_a_full_disk_is_a_fault(self):
        run = FakeRun(rc=1, err=b"failed to write: write /w/spdx.json: no space left on device\n")
        with self.assertRaises(OSError) as cm:
            self.syft(run, free=lambda: 1 << 20).sbom("dir:/t", self.out)
        self.assertTrue(str(cm.exception).startswith("NO_SPACE"))

    def test_no_space_text_with_plenty_of_disk_is_only_a_failed_subject(self):
        run = FakeRun(rc=1, err=b"write /w/spdx.json: no space left on device\n")  # say, a small tmpfs or a quota
        for free in (lambda: 10 << 30, lambda: 64 << 20):  # 64 MiB exactly is not under the line
            with self.assertRaises(sbom.AnalysisFailed) as cm:
                self.syft(run, free=free).sbom("dir:/t", self.out)
            self.assertEqual(cm.exception.code, "SBOM_FAILED")

    def test_a_disk_check_that_fails_is_a_failed_subject(self):
        def broken():
            raise OSError("no such folder")
        with self.assertRaises(sbom.AnalysisFailed):
            self.syft(FakeRun(rc=1, err=b"no space left on device"), free=broken).sbom("dir:/t", self.out)

    def test_the_disk_check_reads_the_scratch_folder_by_default(self):
        run = FakeRun(rc=1, err=b"no space left on device")
        with mock.patch.object(sbom.shutil, "disk_usage", return_value=mock.Mock(free=5)) as usage:
            with self.assertRaises(OSError):
                self.syft(run).sbom("dir:/t", self.out)
        usage.assert_called_once_with(self.work)

    def test_a_zero_exit_never_asks_the_disk(self):
        with mock.patch.object(sbom.shutil, "disk_usage", side_effect=AssertionError("asked")):
            self.syft(FakeRun(err=b"no space left on device")).sbom("dir:/t", self.out)


class StaleOutputTests(Base):
    """A file from an earlier run must not pass for the output of this one."""

    def test_syft_that_writes_nothing_fails_even_if_old_files_are_there(self):
        for _, _, name in sbom.SYFT_OUT:
            with open(os.path.join(self.out, name), "wb") as f:
                f.write(b"{}")  # looks like a finished SBOM
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.syft(FakeRun(files=False)).sbom("dir:/t", self.out)
        self.assertEqual(cm.exception.code, "SBOM_FAILED")
        self.assertEqual(sorted(os.listdir(self.out)), [])

    def test_grype_that_writes_nothing_fails_even_if_an_old_report_is_there(self):
        syft_json = self.syft_json()
        with open(os.path.join(self.out, "grype.json"), "wb") as f:
            f.write(fixture("grype", "grype-ubuntu-image.json"))
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.grype(FakeRun(files=False)).scan(syft_json)
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")
        self.assertFalse(os.path.exists(os.path.join(self.out, "grype.json")))

    def test_the_old_files_are_removed_before_the_tool_runs(self):
        seen = []

        def run(argv, **kw):
            seen.append(sorted(os.listdir(self.out)))
            return FakeRun()(argv, **kw)
        for _, _, name in sbom.SYFT_OUT:
            with open(os.path.join(self.out, name), "wb") as f:
                f.write(b"{}")
        self.syft(run).sbom("dir:/t", self.out)
        self.assertEqual(seen, [[]])


class GuardedRunTests(unittest.TestCase):
    """vuln_db.stage gets the same memory check as the scans, through the `run` it is given."""

    def run_import(self, run):
        return vuln_db._grype(run, sbom.offline_for("unshare"), ["grype", "db", "import", "/a.tar.zst"], "/cache")

    def test_grype_db_import_is_not_started_without_room(self):
        inner = FakeRun()
        with self.assertRaises(NoMemory):
            self.run_import(sbom.guarded_run(inner, 1500, room(1499), QUIET))
        self.assertEqual(inner.calls, [])
        self.run_import(sbom.guarded_run(inner, 1500, room(1500), QUIET))
        self.assertEqual(len(inner.calls), 1)

    def test_an_oom_kill_during_grype_db_import_is_no_memory_not_no_vuln_db(self):
        counters = iter([(0, 0), (0, 1)])
        guarded = sbom.guarded_run(FakeRun(rc=137), 1500, room(), lambda: next(counters))
        with self.assertRaises(NoMemory) as cm:
            self.run_import(guarded)
        self.assertIn("grype", str(cm.exception))

    def test_a_timeout_that_was_an_oom_kill_is_no_memory(self):
        counters = iter([(1, 0), (2, 0)])
        guarded = sbom.guarded_run(FakeRun(exc=subprocess.TimeoutExpired("x", 1)), 0, room(), lambda: next(counters))
        with self.assertRaises(NoMemory):
            guarded(["grype"], timeout=1)

    def test_a_plain_timeout_passes_through(self):
        guarded = sbom.guarded_run(FakeRun(exc=subprocess.TimeoutExpired("x", 1)), 0, room(), QUIET)
        with self.assertRaises(subprocess.TimeoutExpired):
            guarded(["grype"], timeout=1)


class SyftTests(Base):
    def test_syft_writes_three_outputs(self):
        run = FakeRun()
        paths = self.syft(run).sbom("oci-dir:/work/oci/abc", self.out)
        self.assertEqual(set(paths), {"syft", "spdx", "cyclonedx"})
        for kind, name in (("syft", "syft.json"), ("spdx", "spdx.json"), ("cyclonedx", "cdx.json")):
            self.assertEqual(paths[kind], os.path.join(self.out, name))
            self.assertTrue(os.path.getsize(paths[kind]) > 0)
        argv = run.calls[0]["argv"][5:]
        self.assertEqual(argv[:4], ["syft", "scan", "-q", "oci-dir:/work/oci/abc"])
        self.assertEqual(sorted(a for a in argv if "=" in a),
                         sorted("%s=%s" % (f, os.path.join(self.out, n)) for f, n in SYFT_FILES.items()))

    def test_syft_nonzero_is_sbom_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.syft(FakeRun(rc=1, err=b"panic: bad layer\nstack\n")).sbom("dir:/t", self.out)
        self.assertEqual(cm.exception.code, "SBOM_FAILED")
        self.assertIn("exited 1", cm.exception.detail)
        self.assertIn("panic: bad layer", cm.exception.detail)
        self.assertNotIn("\n", cm.exception.detail)

    def test_syft_output_that_is_missing_empty_or_cut_is_sbom_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.syft(FakeRun(files=False)).sbom("dir:/t", self.out)  # exit 0, wrote nothing
        self.assertEqual(cm.exception.code, "SBOM_FAILED")
        with open(os.path.join(self.out, "spdx.json"), "wb") as f:
            f.write(b'{"spdxVersion": "SPDX-2.3", "packages": [')  # cut off
        for name in ("syft.json", "cdx.json"):
            with open(os.path.join(self.out, name), "wb") as f:
                f.write(fixture("syft", "syft.json"))
        with self.assertRaises(sbom.AnalysisFailed):
            self.syft(FakeRun(files=False)).sbom("dir:/t", self.out)

    def test_syft_gets_a_neutral_source_name_and_version(self):
        run = FakeRun()
        self.syft(run).sbom("oci-dir:/work/oci/abc", self.out, "vet-0123456789ab")
        argv = run.calls[0]["argv"]
        self.assertEqual(argv[argv.index("--source-name") + 1], "vet-0123456789ab")
        self.assertEqual(argv[argv.index("--source-version") + 1], "vet-0123456789ab")
        self.assertLess(argv.index("--source-name"), argv.index("-o"))  # the flags come before the outputs

    def test_no_name_means_no_flags(self):
        run = FakeRun()
        self.syft(run).sbom("dir:/t", self.out)
        self.assertNotIn("--source-name", run.calls[0]["argv"])

    def test_a_source_name_is_vet_and_twelve_hex_digits(self):
        for bad in ("/work/x", "vet-xyz", "vet-0123456789abc", "vet-0123456789a", "-o", "x vet-0123456789ab", ""):
            with self.assertRaises(ValueError, msg=bad):
                self.syft(FakeRun()).sbom("dir:/t", self.out, bad)

    def test_source_name_is_the_first_twelve_digits_of_the_sha256(self):
        self.assertEqual(sbom.source_name("ab" * 32), "vet-" + "ab" * 6)
        sbom.Syft(self.work, 1500, run=FakeRun(), room=room(), oom=QUIET).sbom(
            "dir:/t", self.out, sbom.source_name("0f" * 32))

    def test_syft_source_must_be_a_layout_or_a_folder(self):
        for source in ("-o", "docker:alpine", "registry:x", "/etc", ""):
            with self.assertRaises(ValueError):
                self.syft(FakeRun()).sbom(source, self.out)


class GrypeTests(Base):
    def test_grype_returns_where_the_report_is_and_what_reduce_made_of_it(self):
        run = FakeRun()
        res = self.grype(run).scan(self.syft_json(), reduce=lambda doc: len(doc["matches"]))
        self.assertEqual(res["path"], os.path.join(self.out, "grype.json"))
        self.assertEqual(res["result"], 2)
        self.assertNotIn("doc", res)
        self.assertEqual(run.calls[0]["env"]["GRYPE_DB_CACHE_DIR"], self.cache)
        argv = run.calls[0]["argv"][5:]
        self.assertEqual(argv, ["grype", "-q", "sbom:" + os.path.join(self.out, "syft.json"),
                                "-o", "json=" + os.path.join(self.out, "grype.json")])

    def test_grype_rpm_gets_distro_flag(self):
        run = FakeRun()
        self.grype(run).scan(self.syft_json(), distro="almalinux:10")
        argv = run.calls[0]["argv"]
        self.assertEqual(argv[argv.index("--distro") + 1], "almalinux:10")

    def test_an_image_gets_no_distro_flag(self):
        run = FakeRun()
        self.grype(run).scan(self.syft_json())
        self.assertNotIn("--distro", run.calls[0]["argv"])

    def test_grype_distro_must_be_name_colon_major(self):
        for bad in ("almalinux", "almalinux:10.3", "-o:1", "alma linux:10", ""):
            with self.assertRaises(ValueError):
                self.grype(FakeRun()).scan(self.syft_json(), distro=bad)

    def test_grype_without_matches_is_failed(self):
        for doc in (b'{"distro": {"name": "x"}}', b'{"matches": null}', b'{"matches": {}}', b"[]", b"", b"not json {"):
            with self.assertRaises(sbom.AnalysisFailed, msg=doc) as cm:
                self.grype(FakeRun(grype=doc)).scan(self.syft_json())
            self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")

    def test_an_empty_matches_list_is_a_clean_scan_not_a_failure(self):
        res = self.grype(FakeRun(grype=fixture("grype", "grype-rpm-no-matches.json"))).scan(
            self.syft_json(), "almalinux:10", reduce=lambda doc: doc["matches"])
        self.assertEqual(res["result"], [])

    def test_grype_nonzero_is_vuln_scan_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.grype(FakeRun(rc=1, err=b"failed to load vulnerability db")).scan(self.syft_json())
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")

    def test_grype_output_file_that_was_not_written_is_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.grype(FakeRun(files=False)).scan(self.syft_json())
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")



class GrypeChildTests(Base):
    """The report is read in a short-lived child, so the job's own process never holds the parsed JSON.

    The live run (#125): parsing a 209 MB report took 1.1 GB, and CPython kept 480 MB of it after
    `del doc`. Trivy's gate then found 1,484 MB of room where it needs 1,500. The child gives it all back.
    """

    def scan(self, reduce=None, run=None, **extra):
        return self.grype(run or FakeRun(), **extra).scan(self.syft_json(), reduce=reduce)

    def test_the_report_is_parsed_in_the_child_and_never_in_the_job(self):
        with mock.patch.object(sbom.json, "load", wraps=json.load) as load:
            res = self.scan(reduce=lambda doc: os.getpid())
            load.assert_not_called()  # a call in the child counts on the child's copy of the mock
        self.assertNotEqual(res["result"], os.getpid())

    def test_only_the_boiled_down_fields_come_back(self):
        def boil(doc):
            return {"n": len(doc["matches"]), "ids": [m["vulnerability"]["id"] for m in doc["matches"]]}
        res = self.scan(reduce=boil)
        self.assertEqual(set(res), {"path", "result"})
        self.assertNotIn("doc", res)
        self.assertEqual(res["result"]["n"], 2)
        self.assertFalse(any(isinstance(v, dict) and "matches" in v for v in res.values()))

    def test_without_reduce_the_result_is_none_and_the_file_is_still_written(self):
        res = self.scan()
        self.assertIsNone(res["result"])
        self.assertTrue(os.path.exists(res["path"]))

    def test_an_analysis_failed_in_the_child_arrives_with_the_same_code_and_detail(self):
        def boil(doc):
            raise sbom.AnalysisFailed("VULN_SCAN_FAILED", "grype's JSON is not in a shape the reader accepts")
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(reduce=boil)
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")
        self.assertEqual(cm.exception.detail, "grype's JSON is not in a shape the reader accepts")

    def test_bad_json_in_the_child_keeps_todays_code_and_detail(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(run=FakeRun(grype=b"not json {"))
        self.assertEqual((cm.exception.code, cm.exception.detail),
                         ("VULN_SCAN_FAILED", "grype exited 0 but its JSON is missing or unreadable"))
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(run=FakeRun(grype=b'{"matches": null}'))
        self.assertEqual(cm.exception.detail, "grype exited 0 but its JSON has no matches list")

    def test_another_error_in_the_child_is_raised_in_the_job_as_it_was(self):
        def boil(doc):
            raise OSError("NO_SPACE the disk is full")
        with self.assertRaises(OSError) as cm:
            self.scan(reduce=boil)
        self.assertEqual(str(cm.exception), "NO_SPACE the disk is full")

    def test_an_error_that_cannot_cross_the_pipe_still_arrives_as_an_error(self):
        class Odd(Exception):
            def __init__(self, a, b):  # pickle cannot rebuild this from its args
                super().__init__("odd")

        def boil(doc):
            raise Odd(1, 2)
        with self.assertRaises(RuntimeError) as cm:
            self.scan(reduce=boil)
        self.assertIn("Odd", str(cm.exception))

    def test_a_child_that_exits_non_zero_is_vuln_scan_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(reduce=lambda doc: os._exit(3))
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")
        self.assertIn("3", cm.exception.detail)

    def test_a_child_that_dies_on_a_signal_is_vuln_scan_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(reduce=lambda doc: os.kill(os.getpid(), signal.SIGSEGV))
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")
        self.assertIn("signal %d" % signal.SIGSEGV, cm.exception.detail)

    def test_a_child_that_sends_nothing_is_vuln_scan_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.scan(reduce=lambda doc: os._exit(0))
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")

    def test_an_answer_that_is_not_readable_is_vuln_scan_failed(self):
        with mock.patch.object(sbom.pickle, "dumps", return_value=b"not a pickle"):
            with self.assertRaises(sbom.AnalysisFailed) as cm:
                self.scan(reduce=lambda doc: 1)
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")

    def test_a_system_exit_in_the_child_does_not_escape_into_the_job(self):
        def boil(doc):
            raise SystemExit(0)
        with self.assertRaises(sbom.AnalysisFailed) as cm:  # the child must end by os._exit, not by unwinding
            self.scan(reduce=boil)
        self.assertEqual(cm.exception.code, "VULN_SCAN_FAILED")

    def oom_after_child(self):
        """An OOM counter that rises once the child has left a marker, as the kernel's would during its run."""
        marker = os.path.join(self.work, "oom-marker")
        return marker, (lambda: (1 if os.path.exists(marker) else 0, 0))

    def test_a_child_killed_by_the_oom_killer_is_no_memory(self):
        marker, oom = self.oom_after_child()

        def boil(doc):
            open(marker, "w").close()
            os.kill(os.getpid(), signal.SIGKILL)
        with self.assertRaises(NoMemory) as cm:
            self.scan(reduce=boil, oom=oom)
        self.assertIn("lack of memory", str(cm.exception))

    def test_a_raised_oom_counter_is_no_memory_even_if_the_child_answered(self):
        marker, oom = self.oom_after_child()

        def boil(doc):
            open(marker, "w").close()
            return "answer"
        with self.assertRaises(NoMemory):
            self.scan(reduce=boil, oom=oom)

    def test_too_little_room_before_the_fork_is_no_memory(self):
        report = os.path.join(self.out, "grype.json")
        low_once_grype_ran = lambda: 100 if os.path.exists(report) else 5000  # noqa: E731
        with mock.patch.object(sbom.os, "fork") as fork:
            with self.assertRaises(NoMemory) as cm:
                self.scan(reduce=lambda doc: 1, room=low_once_grype_ran)
        fork.assert_not_called()
        self.assertEqual(str(cm.exception), "need 1500 MB, 100 MB available")

    def test_the_room_check_uses_min_mb_and_passes_with_enough(self):
        report = os.path.join(self.out, "grype.json")
        exactly = lambda: 1500 if os.path.exists(report) else 5000  # noqa: E731
        self.assertEqual(self.scan(reduce=lambda doc: 7, room=exactly)["result"], 7)

    def test_a_big_answer_does_not_block_on_a_full_pipe(self):
        big = "x" * (1 << 20)  # far over the pipe's 64 KB: the job must read while the child writes
        self.assertEqual(len(self.scan(reduce=lambda doc: big)["result"]), len(big))

    def test_the_child_is_reaped_and_no_zombie_is_left(self):
        pids = []
        real_fork = os.fork

        def fork():
            pid = real_fork()
            if pid:
                pids.append(pid)
            return pid
        with mock.patch.object(sbom.os, "fork", fork):
            self.scan(reduce=lambda doc: 1)
            with self.assertRaises(sbom.AnalysisFailed):
                self.scan(reduce=lambda doc: os._exit(2))
        self.assertEqual(len(pids), 2)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):  # a zombie would still answer signal 0
                os.kill(pid, 0)


JOB = "/tmp/vet-zz9/analysis/drop-1/" + "a" * 64


def grype_doc_with_job_paths(**extra):
    doc = {"matches": [{"vulnerability": {"id": "CVE-2026-1"},
                        "artifact": {"locations": [{"path": "/usr/lib/libx.so"}]}}],
           "source": {"type": "sbom", "target": {"userInput": "sbom:" + JOB + "/syft.json", "type": "file"}},
           "distro": {"name": "almalinux", "version": "10"},
           "descriptor": {"name": "grype", "version": "0.9",
                          "configuration": {"db": {"cache-dir": "/tmp/vet-zz9/grype-db", "auto-update": False},
                                            "log": {"file": ""}}}}
    doc.update(extra)
    return doc


class NeutraliseGrypeTests(Base):
    def test_job_paths_in_source_and_descriptor_become_path(self):
        doc = grype_doc_with_job_paths()
        self.assertTrue(sbom.neutralise_grype(doc))
        self.assertEqual(doc["source"]["target"]["userInput"], "sbom:<path>")
        self.assertEqual(doc["descriptor"]["configuration"]["db"]["cache-dir"], "<path>")
        self.assertNotIn("/tmp/vet-zz9", json.dumps(doc))
        self.assertEqual(doc["matches"][0]["artifact"]["locations"], [{"path": "/usr/lib/libx.so"}])  # findings stay
        self.assertEqual(doc["distro"], {"name": "almalinux", "version": "10"})
        self.assertFalse(doc["descriptor"]["configuration"]["db"]["auto-update"])

    def test_a_document_without_job_paths_is_left_alone(self):
        doc = {"matches": [], "source": {"type": "sbom", "target": {"userInput": "sbom:<path>"}},
               "descriptor": {"name": "grype", "configuration": {"log": {"file": ""}}}}
        before = json.dumps(doc, sort_keys=True)
        self.assertFalse(sbom.neutralise_grype(doc))
        self.assertEqual(json.dumps(doc, sort_keys=True), before)

    def test_text_that_is_only_part_path_is_not_touched(self):
        doc = {"matches": [], "source": {"note": "see /x/y for more", "blob": "QUJD/REVG/R0hJ", "n": 3}}
        self.assertFalse(sbom.neutralise_grype(doc))  # base64 holds slashes, and is not a path

    def test_grype_scan_writes_the_neutral_document(self):
        run = FakeRun(grype=json.dumps(grype_doc_with_job_paths()).encode())
        res = self.grype(run).scan(self.syft_json(), reduce=lambda doc: doc)
        with open(res["path"], encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("/tmp/vet-zz9", text)
        self.assertIn("sbom:<path>", text)
        self.assertEqual(json.loads(text), res["result"])  # reduce saw the neutral document, the one on disk
        self.assertEqual(os.listdir(self.out).count("grype.json.part"), 0)  # no half-written file is left

    def test_grype_scan_leaves_a_clean_document_as_the_tool_wrote_it(self):
        raw = json.dumps({"matches": [], "source": {"target": {"userInput": "sbom:<path>"}}}).encode()
        res = self.grype(FakeRun(grype=raw)).scan(self.syft_json())
        with open(res["path"], "rb") as f:
            self.assertEqual(f.read(), raw)


class TrivyTests(Base):
    def test_trivy_scan_argv_and_reduced_result(self):
        run = FakeRun(out=fixture("trivy", "trivy-secret-masked.json"))
        doc = self.trivy(run).scan("/work/oci/abc")
        argv = run.calls[0]["argv"][5:]
        self.assertEqual(argv, ["trivy", "image", "-q", "--input", "/work/oci/abc", "--scanners", "secret",
                                "--offline-scan", "--skip-db-update", "--skip-java-db-update", "--skip-version-check",
                                "--cache-dir", os.path.join(self.work, "trivy"), "-f", "json"])
        self.assertEqual([r["Target"] for r in doc["Results"]], ["app/config.env", "opt/keys/id rsa"])
        self.assertEqual(doc["Results"][0]["Secrets"][0]["RuleID"], "github-pat")

    def test_trivy_cache_is_removed_after_a_scan_good_or_bad(self):
        cache = os.path.join(self.work, "trivy")

        def run_with(rc, out):
            def run(argv, **kw):
                os.makedirs(os.path.join(cache, "fanal"))
                with open(os.path.join(cache, "fanal", "fanal.db"), "wb") as f:
                    f.write(b"cache")
                return subprocess.CompletedProcess(argv, rc, out, b"boom")
            return run
        self.trivy(run_with(0, fixture("trivy", "trivy-clean.json"))).scan("/work/oci/abc")
        self.assertFalse(os.path.exists(cache))
        with self.assertRaises(sbom.AnalysisFailed):
            self.trivy(run_with(1, b"")).scan("/work/oci/abc")
        self.assertFalse(os.path.exists(cache))
        with self.assertRaises(sbom.AnalysisFailed):
            self.trivy(run_with(0, b"not json")).scan("/work/oci/abc")
        self.assertFalse(os.path.exists(cache))

    def test_trivy_reduce_drops_match_and_code(self):
        doc = sbom.reduce_trivy(json.loads(fixture("trivy", "trivy-secret-masked.json")))
        text = json.dumps(doc)
        for gone in ("Match", "Code", "GITHUB_TOKEN", "****", "Layer", "DiffID", "Metadata", "Lines"):
            self.assertNotIn(gone, text)
        secret = doc["Results"][0]["Secrets"][0]
        self.assertEqual(secret, {"RuleID": "github-pat", "Category": "GitHub", "Severity": "CRITICAL",
                                  "Title": "GitHub Personal Access Token", "StartLine": 2, "EndLine": 2})
        # What wd2l's page reads: a Trivy-shaped document that its own detector recognises.
        self.assertEqual((doc["SchemaVersion"], doc["Results"][0]["Class"]), (2, "secret"))
        self.assertIn("ArtifactName", doc)

    def test_trivy_reduce_keeps_only_results_that_hold_secrets(self):
        doc = sbom.reduce_trivy(json.loads(fixture("trivy", "trivy-secret-masked.json")))
        self.assertNotIn("etc/os-release", json.dumps(doc))
        clean = sbom.reduce_trivy(json.loads(fixture("trivy", "trivy-clean.json")))
        self.assertEqual(clean["Results"], [])

    def test_trivy_reduce_cleans_control_characters_in_a_target(self):
        doc = sbom.reduce_trivy(json.loads(fixture("trivy", "trivy-secret-masked.json")))
        self.assertNotIn("\x07", doc["Results"][1]["Target"])

    def test_trivy_reduce_is_defensive_about_odd_shapes(self):
        odd = {"SchemaVersion": 2, "ArtifactName": "x", "Results": [
            "text", {"Target": 5, "Secrets": "no"},
            {"Target": "t", "Secrets": [None, {"RuleID": ["list"], "StartLine": "7", "Title": "x" * 500}]}]}
        doc = sbom.reduce_trivy(odd)
        secret = doc["Results"][0]["Secrets"][0]
        self.assertEqual((secret["RuleID"], secret["StartLine"]), (None, None))
        self.assertLessEqual(len(secret["Title"]), 200)

    def test_trivy_reduce_caps_the_secrets_it_keeps(self):
        many = [{"RuleID": "r", "Category": "c", "Severity": "HIGH", "Title": "t", "StartLine": i, "EndLine": i}
                for i in range(sbom.SECRETS_KEEP + 5)]
        doc = sbom.reduce_trivy({"SchemaVersion": 2, "ArtifactName": "x", "Results": [{"Target": "t", "Secrets": many}]})
        self.assertEqual(len(doc["Results"][0]["Secrets"]), sbom.SECRETS_KEEP)
        self.assertTrue(doc["Truncated"])

    def test_trivy_output_that_is_not_a_trivy_document_is_failed(self):
        for out in (b"", b"not json", b"[]", b'{"matches": []}', b'{"SchemaVersion": 2}'):
            with self.assertRaises(sbom.AnalysisFailed, msg=out) as cm:
                self.trivy(FakeRun(out=out)).scan("/oci/x")
            self.assertEqual(cm.exception.code, "SECRET_SCAN_FAILED")

    def test_trivy_nonzero_is_secret_scan_failed(self):
        with self.assertRaises(sbom.AnalysisFailed) as cm:
            self.trivy(FakeRun(rc=1, err=b"FATAL image scan error")).scan("/oci/x")
        self.assertEqual(cm.exception.code, "SECRET_SCAN_FAILED")

    def test_the_raw_trivy_json_never_reaches_the_disk(self):
        self.trivy(FakeRun(out=fixture("trivy", "trivy-secret-masked.json"))).scan("/oci/x")
        for base, _, files in os.walk(self.work):
            for name in files:
                with open(os.path.join(base, name), "rb") as f:
                    self.assertNotIn(b"GITHUB_TOKEN", f.read())

    def test_trivy_oci_dir_cannot_be_a_flag(self):
        with self.assertRaises(ValueError):
            self.trivy(FakeRun()).scan("--input")


class AnalysisFailedTests(unittest.TestCase):
    def test_carries_code_and_detail(self):
        err = sbom.AnalysisFailed("SBOM_FAILED", "syft exited 1")
        self.assertEqual((err.code, err.detail), ("SBOM_FAILED", "syft exited 1"))
        self.assertIn("SBOM_FAILED", str(err))
        self.assertNotIsInstance(err, ToolError)  # a failed subject is never a fault


if __name__ == "__main__":
    unittest.main()
