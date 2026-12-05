"""Tests for bin/reports.py (story P1-F4-S5).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

Most tests use a fake for the page subprocess. `RealPageTests` runs the vendored sbom_report.py on the
small files in tests/fixtures/page, offline, to prove the page escapes hostile names and shows the
database's age and coverage.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import check_raw  # noqa: E402
import reports  # noqa: E402
import sbom  # noqa: E402
import analyse  # noqa: E402
from analyse import Analysis  # noqa: E402
from clamscan import NoMemory  # noqa: E402
from tools import ToolError  # noqa: E402

DROP = "drop-20261128-7-oci"
SHA_A, SHA_B = "a" * 64, "b" * 64
PAGE = os.path.join(HERE, "fixtures", "page")
DB = {"feed_drop": "drop-20261121-1-feed", "sha256": "ab" * 32, "built": "2026-11-21T06:20:06Z", "age_days": 7,
      "schema": "v6.1.10", "code": "NO_OFFLINE_CHECK"}


class FakeRun:
    """Stands for subprocess.run for the page. `code` is the exit status; it writes the page when it is 0."""

    def __init__(self, code=0, stderr=b"", exc=None, write=True):
        self.code, self.stderr, self.exc, self.write = code, stderr, exc, write
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        if self.exc:
            raise self.exc
        if self.write:
            out = argv[argv.index("--out") + 1]
            with open(out, "w", encoding="utf-8") as f:
                f.write("<html>page</html>")
        return SimpleNamespace(returncode=self.code, stdout=b"", stderr=self.stderr)


def make_analysis(tmp, sha, kind="image", secrets=True, label=None, files=("spdx", "cdx", "grype")):
    """An Analysis whose files exist on disk, as analyse.py leaves them."""
    base = os.path.join(tmp, "analyse", DROP, sha)
    os.makedirs(base, exist_ok=True)
    out = {}
    for key, src, name in (("spdx", "spdx.json", "spdx.json"), ("cdx", "cdx.json", "cdx.json"),
                           ("grype", "grype.json", "grype.json")):
        if key in files:
            shutil.copyfile(os.path.join(PAGE, src), os.path.join(base, name))
            out[key] = os.path.join(base, name)
    if secrets and kind == "image":
        out["secrets"] = os.path.join(base, "secrets.json")
        with open(out["secrets"], "w") as f:
            json.dump({"SchemaVersion": 2, "ArtifactName": "image sha256:" + sha, "Results": []}, f)
    rows = os.path.join(tmp, "analyse", DROP, "os-rows.json")
    with open(rows, "w") as f:
        json.dump([["ubuntu", "24"]], f)
    out["os_rows"] = rows
    return Analysis("ok", kind=kind, label=label or "%s %s" % (kind, sha[:4]), vuln_db=dict(DB), files=out)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="reports-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.branch = os.path.join(self.tmp, "branch")
        self.art = os.path.join(self.tmp, "artifacts")
        self.said = []

    def write(self, analyses, run=None, min_mb=1500, room=lambda: 10 ** 6, oom=lambda: (0, 0), **kw):
        return reports.write_reports(DROP, analyses, self.branch, self.art, min_mb, run=run or FakeRun(), room=room,
                                     oom=oom, say=self.said.append, **kw)

    def tree(self, root):
        return sorted(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
                      for d, _, fs in os.walk(root) for f in fs)


class GzipTests(Base):
    def test_reports_gzip_is_deterministic(self):
        src = os.path.join(self.tmp, "in.json")
        with open(src, "w") as f:
            f.write('{"a": 1}' * 1000)
        one = reports.gz(src, os.path.join(self.tmp, "x", "one.json.gz"), "spdx.json")
        os.utime(src, (1, 1))  # a different modification time must not change the bytes
        two = reports.gz(src, os.path.join(self.tmp, "y", "two.json.gz"), "spdx.json")
        self.assertEqual(one, two)
        with open(os.path.join(self.tmp, "x", "one.json.gz"), "rb") as f:
            raw = f.read()
        self.assertEqual(raw[4:8], b"\0\0\0\0")  # MTIME
        self.assertIn(b"spdx.json\0", raw[:30])  # FNAME is fixed, not the temp path
        self.assertNotIn(self.tmp.encode(), raw)
        with open(src, "rb") as f:
            self.assertEqual(gzip.decompress(raw), f.read())
        self.assertEqual(one, check_raw.sha256_of(os.path.join(self.tmp, "x", "one.json.gz")))

    def test_no_part_file_is_left_when_it_fails(self):
        with self.assertRaises(OSError):
            reports.gz(os.path.join(self.tmp, "missing"), os.path.join(self.tmp, "o", "x.gz"), "x")
        self.assertEqual([f for _, _, fs in os.walk(self.tmp) for f in fs if f.endswith(".part")], [])

    def test_same_files_give_same_entries(self):
        a = self.write({SHA_A: make_analysis(self.tmp, SHA_A)})
        shutil.rmtree(self.art)
        b = self.write({SHA_A: make_analysis(self.tmp, SHA_A)})
        self.assertEqual(a, b)


class LayoutTests(Base):
    def test_reports_split_branch_and_artifacts(self):
        self.write({SHA_A: make_analysis(self.tmp, SHA_A)})
        self.assertEqual(self.tree(self.branch), ["reports/%s/%s/secrets.json" % (DROP, SHA_A),
                                                  "reports/%s/index.html" % DROP])
        self.assertEqual(self.tree(self.art), ["reports/%s/%s/%s" % (DROP, SHA_A, n)
                                               for n in ("cyclonedx.json.gz", "grype.json.gz", "spdx.json.gz")])
        self.assertFalse([p for p in self.tree(self.branch) if p.endswith(".gz")])

    def test_entries_name_kind_path_sha256_and_location(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A)})
        entries = out[SHA_A]
        self.assertEqual([e["kind"] for e in entries], ["sbom-spdx", "sbom-cyclonedx", "vuln-scan", "secret-scan", "page"])
        self.assertEqual([e["location"] for e in entries], ["artifacts"] * 3 + ["branch"] * 2)
        for e in entries:
            self.assertEqual(set(e), {"kind", "path", "sha256", "location"})
            root = self.art if e["location"] == "artifacts" else self.branch
            self.assertEqual(check_raw.sha256_of(os.path.join(root, *e["path"].split("/"))), e["sha256"])
        self.assertEqual(entries[0]["path"], "reports/%s/%s/spdx.json.gz" % (DROP, SHA_A))
        self.assertEqual(entries[4]["path"], "reports/%s/index.html" % DROP)

    def test_secrets_json_is_on_the_branch_and_is_the_scanned_file(self):
        a = make_analysis(self.tmp, SHA_A)
        self.write({SHA_A: a})
        with open(a.files["secrets"], "rb") as f, open(
                os.path.join(self.branch, "reports", DROP, SHA_A, "secrets.json"), "rb") as g:
            self.assertEqual(f.read(), g.read())

    def test_an_rpm_has_no_secret_scan_entry(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A, kind="rpm")})
        self.assertEqual([e["kind"] for e in out[SHA_A]], ["sbom-spdx", "sbom-cyclonedx", "vuln-scan", "page"])

    def test_every_viewed_subject_lists_the_one_page(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A), SHA_B: make_analysis(self.tmp, SHA_B, kind="rpm")})
        pages = [e for entries in out.values() for e in entries if e["kind"] == "page"]
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0], pages[1])

    def test_a_subject_with_only_some_files_gets_only_those(self):
        a = make_analysis(self.tmp, SHA_A, secrets=False, files=("spdx",))
        out = self.write({SHA_A: a})
        self.assertEqual([e["kind"] for e in out[SHA_A]], ["sbom-spdx"])  # no cdx, so no view and no page

    def test_skipped_and_failed_subjects_without_files_are_left_out(self):
        out = self.write({SHA_A: Analysis("skipped", "REJECTED"), SHA_B: Analysis("failed", "SBOM_FAILED")})
        self.assertEqual(out, {})
        self.assertFalse(os.path.exists(self.branch))

    def test_bad_names_are_refused(self):
        with self.assertRaises(ValueError):
            reports.write_reports("../x", {}, self.branch, self.art, 1)
        with self.assertRaises(ValueError):
            self.write({"../" + "a" * 61: Analysis("skipped", "REJECTED")})


class PageCallTests(Base):
    def test_page_runs_the_vendored_script_without_i_and_without_a_shell(self):
        run = FakeRun()
        a = make_analysis(self.tmp, SHA_A)
        self.write({SHA_A: a}, run=run)
        argv, kw = run.calls[0]
        self.assertEqual(argv[:2], ["python3", reports.SCRIPT])
        self.assertTrue(reports.SCRIPT.endswith(os.path.join("wd2l", "sbom_report.py")))
        self.assertNotIn("-I", argv)
        self.assertNotIn("-I", argv[:2])
        self.assertFalse(kw.get("shell"))
        self.assertIsInstance(argv, list)
        self.assertEqual(kw["timeout"], sbom.ANALYSE_TIMEOUT)
        self.assertFalse(kw["check"])
        self.assertEqual(argv[argv.index("--out") + 1], os.path.join(self.branch, "reports", DROP, "index.html"))
        i = argv.index("--view")
        self.assertEqual(argv[i:i + 5], ["--view", SHA_A, "image aaaa", a.files["spdx"], a.files["cdx"]])
        self.assertIn(["--scan", SHA_A, "grype=" + a.files["grype"]], [argv[j:j + 3] for j in range(len(argv))])
        self.assertIn(["--scan", SHA_A, "trivy=" + a.files["secrets"]], [argv[j:j + 3] for j in range(len(argv))])
        self.assertIn("drop-20261121-1-feed", argv[argv.index("--intro") + 1])
        self.assertIn("7 days old", argv[argv.index("--intro") + 1])

    def test_the_page_reads_the_trimmed_grype_copy_and_the_full_json_is_stored(self):
        run = FakeRun()
        a = make_analysis(self.tmp, SHA_A)
        a.files["grype_page"] = os.path.join(os.path.dirname(a.files["grype"]), "grype-page.json")
        with open(a.files["grype_page"], "w") as f:
            json.dump({"distro": None, "matches": []}, f)
        out = self.write({SHA_A: a}, run=run)
        argv, _ = run.calls[0]
        scans = [argv[j + 2] for j in range(len(argv)) if argv[j] == "--scan"]
        self.assertIn("grype=" + a.files["grype_page"], scans)
        self.assertNotIn("grype=" + a.files["grype"], scans)
        stored = next(e for e in out[SHA_A] if e["kind"] == "vuln-scan")
        with gzip.open(os.path.join(self.art, *stored["path"].split("/")), "rb") as f, open(a.files["grype"], "rb") as g:
            self.assertEqual(f.read(), g.read())

    def test_os_rows_travel_as_a_file_named_in_the_environment(self):
        run = FakeRun()
        a = make_analysis(self.tmp, SHA_A)
        self.write({SHA_A: a}, run=run)
        env = run.calls[0][1]["env"]
        self.assertEqual(env["WD2L_OS_ROWS"], a.files["os_rows"])
        with open(env["WD2L_OS_ROWS"]) as f:
            self.assertEqual(json.load(f), [["ubuntu", "24"]])
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")

    def test_views_are_in_label_order_so_the_page_is_stable(self):
        run = FakeRun()
        self.write({SHA_B: make_analysis(self.tmp, SHA_B, label="image b"), SHA_A: make_analysis(self.tmp, SHA_A, label="image z")},
                   run=run)
        argv = run.calls[0][0]
        self.assertEqual([argv[i + 1] for i, x in enumerate(argv) if x == "--view"], [SHA_B, SHA_A])

    def test_no_page_when_no_subject_has_an_sbom(self):
        run = FakeRun()
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A, files=("grype",), secrets=False)}, run=run,
                         room=lambda: 1)  # not even the memory check: nothing to run
        self.assertEqual(run.calls, [])
        self.assertEqual([e["kind"] for e in out[SHA_A]], ["vuln-scan"])
        self.assertEqual(self.said, [])


class MemoryTests(Base):
    def test_page_waits_for_memory(self):
        run = FakeRun()
        with self.assertRaises(NoMemory):
            self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=run, min_mb=1500, room=lambda: 1499)
        self.assertEqual(run.calls, [])  # no process was started
        self.assertFalse(os.path.exists(os.path.join(self.branch, "reports", DROP, "index.html")))

    def test_enough_memory_runs_the_page(self):
        run = FakeRun()
        self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=run, min_mb=1500, room=lambda: 1500)
        self.assertEqual(len(run.calls), 1)

    def test_an_oom_kill_during_the_page_is_a_fault_not_a_warning(self):
        seq = iter([(0, 0), (1, 0)])
        with self.assertRaises(NoMemory):
            self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(code=-9), oom=lambda: next(seq))
        self.assertEqual(self.said, [])


class PageSizeTests(Base):
    MB = 1 << 20

    def sized(self, sha, spdx, cdx, grype, secrets):
        a = make_analysis(self.tmp, sha)
        for key, mb in (("spdx", spdx), ("cdx", cdx), ("grype", grype), ("secrets", secrets)):
            os.truncate(a.files[key], mb * self.MB)
        return a

    def test_page_size_estimate_weights_grype(self):
        a = self.sized(SHA_A, 1, 2, 10, 1)
        self.assertEqual(reports.GRYPE_WEIGHT, 5)
        self.assertEqual(reports.page_estimate_mb({SHA_A: a}), 1 + 2 + 5 * 10 + 1)
        # Subjects without a view (no SBOM pair) are not in the page, so they do not count.
        b = make_analysis(self.tmp, SHA_B, files=("grype",), secrets=False)
        os.truncate(b.files["grype"], 100 * self.MB)
        self.assertEqual(reports.page_estimate_mb({SHA_A: a, SHA_B: b}), 54)
        self.assertEqual(reports.page_estimate_mb({}), 0)

    def test_the_estimate_counts_the_trimmed_grype_copy_when_there_is_one(self):
        a = self.sized(SHA_A, 1, 2, 200, 1)
        a.files["grype_page"] = os.path.join(os.path.dirname(a.files["grype"]), "grype-page.json")
        with open(a.files["grype_page"], "wb") as f:
            f.truncate(2 * self.MB)
        self.assertEqual(reports.page_estimate_mb({SHA_A: a}), 1 + 2 + 5 * 2 + 1)
        os.remove(a.files["grype_page"])  # no copy on disk: the full JSON counts
        self.assertEqual(reports.page_estimate_mb({SHA_A: a}), 1 + 2 + 5 * 200 + 1)

    def test_two_bootc_sized_views_fit_with_the_trimmed_copy(self):
        # Drop 180-oci (2026-11-28): two 216 MB grype files gave 2,167 MB against 1,705 MB of room.
        found = {}
        for sha in (SHA_A, SHA_B):
            a = self.sized(sha, 32, 16, 216, 1)
            a.files["grype_page"] = os.path.join(os.path.dirname(a.files["grype"]), "grype-page.json")
            with open(a.files["grype_page"], "wb") as f:
                f.truncate(6 * self.MB)
            found[sha] = a
        self.assertLess(reports.page_estimate_mb(found), 1705)

    def test_page_too_big_is_a_warning(self):
        run = FakeRun()
        a = self.sized(SHA_A, 1, 1, 60, 1)  # 303 MB estimated
        out = self.write({SHA_A: a}, run=run, min_mb=100, room=lambda: 400)  # 400 - 200 margin = 200 usable
        self.assertEqual(run.calls, [])
        self.assertEqual(self.said, ["WARN PAGE_FAILED %s: too big for one page (303 MB, room 200 MB)" % DROP])
        self.assertEqual([e["kind"] for e in out[SHA_A]], ["sbom-spdx", "sbom-cyclonedx", "vuln-scan", "secret-scan"])
        self.assertFalse(os.path.exists(os.path.join(self.branch, "reports", DROP, "index.html")))

    def test_a_page_that_just_fits_runs(self):
        run = FakeRun()
        a = self.sized(SHA_A, 1, 1, 60, 1)
        self.write({SHA_A: a}, run=run, min_mb=100, room=lambda: 503)  # 503 - 200 = 303: not over
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(self.said, [])

    def test_low_room_is_still_a_fault_not_a_too_big_warning(self):
        run = FakeRun()
        a = self.sized(SHA_A, 1, 1, 60, 1)
        with self.assertRaises(NoMemory):
            self.write({SHA_A: a}, run=run, min_mb=1500, room=lambda: 1000)
        self.assertEqual((run.calls, self.said), ([], []))


class EnvTests(Base):
    def test_page_env_has_no_job_token(self):
        run = FakeRun()
        old = {k: os.environ.get(k) for k in ("CI_JOB_TOKEN", "NEXUS_PASSWORD")}
        os.environ.update(CI_JOB_TOKEN="glcbt-secret", NEXUS_PASSWORD="hunter2")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])
        self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=run)
        env = run.calls[0][1]["env"]
        self.assertNotIn("CI_JOB_TOKEN", env)
        self.assertNotIn("NEXUS_PASSWORD", env)
        self.assertLessEqual(set(env), {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "HOME", "WD2L_OS_ROWS",
                                        "PYTHONDONTWRITEBYTECODE"})
        self.assertIn("WD2L_OS_ROWS", env)


class FailureTests(Base):
    def assert_warned_without_page(self, out):
        self.assertEqual(len(self.said), 1)
        self.assertTrue(self.said[0].startswith("WARN PAGE_FAILED %s no page: " % DROP), self.said[0])
        self.assertNotIn("page", [e["kind"] for e in out[SHA_A]])
        self.assertFalse(os.path.exists(os.path.join(self.branch, "reports", DROP, "index.html")))
        # the files are still stored
        self.assertEqual([e["kind"] for e in out[SHA_A]], ["sbom-spdx", "sbom-cyclonedx", "vuln-scan", "secret-scan"])

    def test_a_page_crash_is_a_warning_not_a_fault(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(code=1, stderr=b"Traceback\nKeyError: 'x'\x07"))
        self.assert_warned_without_page(out)
        self.assertIn("exited 1", self.said[0])
        self.assertNotIn("\n", self.said[0])  # one log line
        self.assertNotIn("\x07", self.said[0])

    def test_a_page_failure_names_no_path_of_the_job(self):
        err = ('File "%s/analyse/x/sbom_report.py", line 3: no such file %s/branch/reports/y.json'
               % (self.tmp, self.tmp)).encode()
        self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(code=1, stderr=err))
        self.assertEqual(len(self.said), 1)
        self.assertNotIn(self.tmp, self.said[0])
        self.assertIn("<path>", self.said[0])

    def test_scrub_paths_keeps_plain_text(self):
        for text in ("plain words", "linux/amd64 and a/b and 3/4", "exit 2: no such thing", "sha256:abc 1.2.3, ok",
                     "https is not a path", "<path> stays"):
            self.assertEqual(reports.scrub_paths(text), text)

    def test_scrub_paths_cuts_absolute_paths_of_any_length(self):
        self.assertEqual(reports.scrub_paths("open /a/b/c.json: denied"), "open <path>: denied")
        self.assertEqual(reports.scrub_paths("(/x/y) '/x/y/z'"), "(<path>) '<path>'")
        self.assertEqual(reports.scrub_paths("see /tmp and /work and /"), "see <path> and <path> and /")  # one part too

    def test_scrub_paths_finds_a_path_after_a_space_a_colon_a_comma_or_an_equals_sign(self):
        for text in ("cannot read /work", "dir:/work/x", "a,/work/x,b", "root=/work/x", "x;/work/x", "sbom:/a/b.json"):
            out = reports.scrub_paths(text)
            self.assertIn("<path>", out, text)
            self.assertNotIn("work", out, text)
            self.assertNotIn("/a/b", out, text)

    def test_scrub_paths_cuts_relative_paths(self):
        self.assertEqual(reports.scrub_paths("cannot open analyse/x/y"), "cannot open <path>")
        self.assertEqual(reports.scrub_paths("stage/oci: gone"), "<path>: gone")
        self.assertEqual(reports.scrub_paths("in tmp/work-3 and tmp/scan"), "in <path> and <path>")
        self.assertEqual(reports.scrub_paths("under work-12/x"), "under <path>")
        self.assertEqual(reports.scrub_paths("got ./a/b/c and ../a/b/c"), "got <path> and <path>")
        self.assertEqual(reports.scrub_paths("it is a/b/c.json"), "it is <path>")

    def test_scrub_paths_cuts_the_roots_of_the_job_with_what_follows(self):
        roots = ["job-root-x", "/var/tmp/vet-abc", None, "", "/"]
        self.assertEqual(reports.scrub_paths("in job-root-x here", roots), "in <path> here")
        self.assertEqual(reports.scrub_paths("in job-root-x/a here", roots), "in <path> here")
        self.assertEqual(reports.scrub_paths("in /var/tmp/vet-abc/w-1/x: no", roots), "in <path>: no")
        self.assertEqual(reports.scrub_paths("plain / text", roots), "plain / text")  # a bare "/" is no root

    def test_a_partial_page_is_removed(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(code=2, write=True))
        self.assert_warned_without_page(out)

    def test_a_timeout_is_a_warning(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A)},
                         run=FakeRun(exc=subprocess.TimeoutExpired(["python3"], 1800)))
        self.assert_warned_without_page(out)
        self.assertIn("no answer after", self.said[0])

    def test_a_missing_page_file_is_a_warning(self):
        out = self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(code=0, write=False))
        self.assert_warned_without_page(out)

    def test_python_that_cannot_run_is_a_fault(self):
        with self.assertRaises(ToolError):
            self.write({SHA_A: make_analysis(self.tmp, SHA_A)}, run=FakeRun(exc=FileNotFoundError("python3")))

    def test_no_database_block_is_a_warning(self):
        a = make_analysis(self.tmp, SHA_A)
        a.vuln_db = None
        out = self.write({SHA_A: a})
        self.assert_warned_without_page(out)


class RealPageTests(Base):
    """Runs the vendored sbom_report.py itself, on the files in tests/fixtures/page."""

    def real(self, argv, **kw):
        return subprocess.run([sys.executable] + argv[1:], **kw)

    def page(self, os_rows=(("ubuntu", "24"),), db=None, trimmed=False):
        a = make_analysis(self.tmp, SHA_A, label="image content/img (linux/amd64)")
        if trimmed:  # as analyse.py leaves it: the page's copy beside the full JSON
            a.files["grype_page"] = os.path.join(os.path.dirname(a.files["grype"]), "grype-page.json")
            with open(a.files["grype"]) as f, open(a.files["grype_page"], "w") as g:
                json.dump(analyse.page_copy_of(json.load(f)), g)
        with open(a.files["os_rows"], "w") as f:
            json.dump(sorted(os_rows), f)
        if db:
            a.vuln_db = db
        out = self.write({SHA_A: a}, run=self.real)
        self.assertEqual(self.said, [])
        with open(os.path.join(self.branch, "reports", DROP, "index.html"), encoding="utf-8") as f:
            return f.read(), out

    def test_page_escapes_hostile_names(self):
        text, out = self.page()
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertNotIn('"><img src=x', text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
        self.assertIn("&lt;b&gt;Evil&lt;/b&gt;", text)
        self.assertIn("page", [e["kind"] for e in out[SHA_A]])

    def test_page_shows_vuln_db_age(self):
        text, _ = self.page()
        self.assertIn("drop-20261121-1-feed", text)
        self.assertIn("7 days old when scanned", text)
        self.assertIn("2026-11-21T06:20:06Z", text)

    def test_page_shows_what_the_scans_found(self):
        text, _ = self.page()
        self.assertIn("CVE-2026-0001", text)
        self.assertIn("CVE-2026-0002", text)

    def test_covered_versus_not_covered_follows_the_os_rows(self):
        covered, _ = self.page(os_rows=(("ubuntu", "24"),))
        self.assertNotIn("No scan covered the operating system", covered)
        shutil.rmtree(self.branch)
        shutil.rmtree(self.art)
        not_covered, _ = self.page(os_rows=(("debian", "12"),))
        self.assertIn("No scan covered the operating system", not_covered)

    def rpm_page(self):
        """An RPM view as syft writes it for a file: a FILE root, the RPM and a Go module inside it."""
        a = make_analysis(self.tmp, SHA_A, kind="rpm", label="rpm runner-1.0-1.x86_64.rpm")
        spdx = {"spdxVersion": "SPDX-2.3", "SPDXID": "SPDXRef-DOCUMENT", "name": "vet-aaaa",
                "creationInfo": {"created": "2026-11-28T06:00:00Z", "creators": ["Tool: syft-1.0.0"]},
                "packages": [
                    {"SPDXID": "SPDXRef-root", "name": "vet-aaaa", "versionInfo": "vet-aaaa",
                     "primaryPackagePurpose": "FILE"},
                    {"SPDXID": "SPDXRef-rpm", "name": "runner", "versionInfo": "0:1.0-1",
                     "packageFileName": "runner-1.0-1.x86_64.rpm", "externalRefs": [
                         {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
                          "referenceLocator": "pkg:rpm/runner@1.0-1?arch=x86_64"}]},
                    {"SPDXID": "SPDXRef-go", "name": "golang.org/x/net", "versionInfo": "v0.1.0", "externalRefs": [
                        {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
                         "referenceLocator": "pkg:golang/golang.org/x/net@v0.1.0"}]}],
                "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                                   "relatedSpdxElement": "SPDXRef-root"}]}
        grype = {"matches": [{"vulnerability": {"id": "GO-2026-0001", "severity": "High",
                                                "fix": {"state": "fixed", "versions": ["v0.2.0"]}},
                              "artifact": {"name": "golang.org/x/net", "version": "v0.1.0", "type": "go-module"}}],
                 "distro": {"name": "", "version": ""}}
        cdx = {"bomFormat": "CycloneDX", "specVersion": "1.6", "metadata": {"component": {"type": "file", "name": "vet-aaaa"}},
               "components": [{"type": "library", "name": "golang.org/x/net", "version": "v0.1.0"}]}
        for key, doc in (("spdx", spdx), ("grype", grype), ("cdx", cdx)):
            with open(a.files[key], "w") as f:
                json.dump(doc, f)
        self.write({SHA_A: a}, run=self.real)
        self.assertEqual(self.said, [])
        with open(os.path.join(self.branch, "reports", DROP, "index.html"), encoding="utf-8") as f:
            return f.read()

    def test_an_rpm_view_lists_what_syft_found_inside_the_rpm(self):
        text = self.rpm_page()
        self.assertIn("golang.org/x/net", text)
        self.assertIn("GO-2026-0001", text)
        self.assertIn('<div class="tile"><b>2</b><span>components</span></div>', text)
        self.assertIn("<dt>Packages</dt><dd>runner-1.0-1.x86_64.rpm</dd>", text)

    def test_the_trimmed_grype_copy_gives_the_same_page(self):
        full, _ = self.page()
        shutil.rmtree(self.branch)
        shutil.rmtree(self.art)
        trimmed, _ = self.page(trimmed=True)
        self.assertIn("CVE-2026-0001", trimmed)
        self.assertEqual(trimmed, full)

    def test_page_is_the_same_each_time(self):
        one, a = self.page()
        shutil.rmtree(self.branch)
        shutil.rmtree(self.art)
        two, b = self.page()
        self.assertEqual(one, two)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
