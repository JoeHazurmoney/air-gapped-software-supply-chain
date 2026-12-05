"""Tests for measure.py's RPM closure against a baseline image's rpm database (issue #46).
All pure: no dnf and no rpm are run.
Run: python -m unittest discover -s catalog/tools/tests  (needs yaml: the acquire-tools image)"""
import contextlib
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "sizing"))
import measure  # noqa: E402

DIGEST = "sha256:" + "a" * 64
BASE = "http://repo.example/almalinux/10.3/BaseOS/x86_64/os/Packages/"
ROWS = {"libfoo-2.0-1.el10.x86_64": ("libfoo", "2.0-1.el10", "x86_64"),
        "jq-1.7-1.el10.x86_64": ("jq", "1.7-1.el10", "x86_64"),
        "bar-1.0-1.el10.noarch": ("bar", "1.0-1.el10", "noarch")}


def fake_rows(entry, repos, specs, extra=(), releasever=None):
    return [{"name": ROWS[s][0], "evr": ROWS[s][1], "arch": ROWS[s][2], "size": 100, "repo": "baseos"} for s in specs]


def baseline(n=1):
    return {"root": f"/scratch/root{n}", "releasever": "10.3",
            "info": {"image": f"quay.io/x/y:10.3-{n}", "digest": "sha256:" + str(n) * 64, "package_count": 3}}


def fake_run(resolve_urls, picked_urls=()):
    """A measure.run that answers rpm -qa (root holds libfoo 1.0 and jq) and the two dnf download calls."""
    calls = []

    def run(cmd, check=True, env=None):
        calls.append(cmd)
        if cmd[0] == "rpm":
            return "libfoo-1.0-1.el10.x86_64\njq-1.7-1.el10.x86_64\nbar-1.0-1.el10.noarch\n"
        if "--resolve" in cmd:
            return "\n".join(BASE + u + ".rpm" for u in resolve_urls) + "\n"
        return "\n".join(BASE + u + ".rpm" for u in picked_urls) + "\n"
    run.calls = calls
    return run


class TestBaselineCount(unittest.TestCase):
    def test_baseline_package_count(self):
        with mock.patch.object(measure, "run", return_value="bash-5.2\nglibc-2.39\nzlib-1.3\n") as r:
            self.assertEqual(measure.baseline_package_count("/r"), 3)
        argv = r.call_args[0][0]
        self.assertEqual(argv[0], "rpm")
        self.assertEqual(argv[argv.index("--root") + 1], "/r")

    def test_empty_baseline_root_refused(self):
        with mock.patch.object(measure, "run", return_value=""):
            with self.assertRaises(RuntimeError):
                measure.baseline_package_count("/r")
        with mock.patch.object(measure, "run", side_effect=subprocess.CalledProcessError(1, ["rpm"])):
            with self.assertRaises(RuntimeError):
                measure.baseline_package_count("/r")

    def test_baseline_info(self):
        with mock.patch.object(measure, "baseline_package_count", return_value=3):
            info = measure.baseline_info("/r", "quay.io/x/y:10.3-1@" + DIGEST)
        self.assertEqual(info, {"image": "quay.io/x/y:10.3-1", "digest": DIGEST, "package_count": 3})

    def test_baseline_releasever(self):
        with mock.patch.object(measure, "run", return_value="10.3") as r:
            self.assertEqual(measure.baseline_releasever("/r"), "10.3")
        argv = r.call_args[0][0]
        self.assertIn("almalinux-release", argv)
        self.assertEqual(argv[argv.index("--root") + 1], "/r")


class TestDnfArgs(unittest.TestCase):
    def test_dnf_baseline_args(self):
        args = measure.dnf_baseline_args("/r", "10.3")
        self.assertEqual(args[args.index("--installroot") + 1], "/r")
        self.assertEqual(args[args.index("--releasever") + 1], "10.3")
        # Ruling 3: the root holds only an rpm database, so dnf falls back to the container's repos.
        self.assertFalse([a for a in args if a.startswith("--setopt=reposdir")])
        self.assertNotIn("--alldeps", args)


class TestMeasureRpm(unittest.TestCase):
    ENTRY = {"id": "e", "repos": ["baseos"], "packages": ["libfoo"]}

    def measure(self, entry, run):
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", fake_rows):
            return measure.measure_rpm(entry, baselines=[baseline()])

    def test_older_version_in_root_kept(self):
        run = fake_run(["libfoo-2.0-1.el10.x86_64"], ["libfoo-2.0-1.el10.x86_64"])
        res = self.measure(self.ENTRY, run)
        self.assertEqual([p["name"] + "-" + p["evr"] for p in res["packages"]], ["libfoo-2.0-1.el10"])
        # No subtraction: the root's rpm list is never read here, and every URL dnf returned is kept.
        self.assertFalse([c for c in run.calls if c[0] == "rpm"])

    def test_no_subtraction_of_returned_urls(self):
        run = fake_run(["libfoo-2.0-1.el10.x86_64", "bar-1.0-1.el10.noarch"], ["libfoo-2.0-1.el10.x86_64"])
        res = self.measure(self.ENTRY, run)
        self.assertEqual({p["name"] for p in res["packages"]}, {"libfoo", "bar"})

    def test_picked_package_in_closure_when_root_has_it(self):
        entry = {"id": "e", "repos": ["baseos"], "packages": ["jq"]}
        run = fake_run([], ["jq-1.7-1.el10.x86_64"])  # the resolve call omits jq: the root has it
        res = self.measure(entry, run)
        self.assertEqual([p["name"] for p in res["packages"]], ["jq"])

    def test_measure_rpm_records_baseline(self):
        run = fake_run(["libfoo-2.0-1.el10.x86_64"], ["libfoo-2.0-1.el10.x86_64"])
        res = self.measure(self.ENTRY, run)
        self.assertEqual(res["resolve"], "installroot-baseline")
        self.assertEqual(res["baseline"], [baseline()["info"]])
        resolve = [c for c in run.calls if "--resolve" in c][0]
        self.assertEqual(resolve[resolve.index("--installroot") + 1], "/scratch/root1")
        picked = [c for c in run.calls if c[0] == "dnf" and "--resolve" not in c][0]
        self.assertEqual(picked[picked.index("--installroot") + 1], "/scratch/root1")
        self.assertIn("libfoo", picked)

    def test_dropped_row_fails_loudly(self):
        """dnf gave a URL for bar, but repoquery returned no row for it: the closure would be short."""
        run = fake_run(["libfoo-2.0-1.el10.x86_64", "bar-1.0-1.el10.noarch"], ["libfoo-2.0-1.el10.x86_64"])

        def dropping(entry, repos, specs, extra=(), releasever=None):
            return fake_rows(entry, repos, [s for s in specs if not s.startswith("bar-")])
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", dropping):
            with self.assertRaisesRegex(RuntimeError, "no row for bar-1.0-1.el10.noarch"):
                measure.measure_rpm(self.ENTRY, baselines=[baseline()])

    def test_pick_absent_from_rows_fails_loudly(self):
        entry = {"id": "e", "repos": ["baseos"], "packages": ["jq"]}
        run = fake_run(["libfoo-2.0-1.el10.x86_64"], [])   # neither call names jq
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", fake_rows):
            with self.assertRaisesRegex(RuntimeError, "picked package not in the closure: jq"):
                measure.measure_rpm(entry, baselines=[baseline()])

    def test_exact_pick_matches_by_nevra(self):
        entry = {"id": "e", "repos": ["baseos"], "packages": ["jq-1.7-1.el10.x86_64"]}
        res = self.measure(entry, fake_run([], ["jq-1.7-1.el10.x86_64"]))
        self.assertEqual([p["name"] for p in res["packages"]], ["jq"])

    def test_repoquery_gets_the_baseline_releasever(self):
        calls = []

        def run(cmd, check=True, env=None):
            calls.append(cmd)
            if cmd[1] == "download":
                return BASE + "libfoo-2.0-1.el10.x86_64.rpm\n"
            return "libfoo|2.0-1.el10|x86_64|100|baseos\n"
        with mock.patch.object(measure, "run", run):
            measure.measure_rpm(self.ENTRY, baselines=[baseline()])
        rq = [c for c in calls if c[1] == "repoquery"][0]
        self.assertEqual(rq[rq.index("--releasever") + 1], "10.3")

    def test_union_of_two_baselines(self):
        """Build 1 needs bar as well, build 2 does not: the union keeps both, each package once."""
        def run(cmd, check=True, env=None):
            urls = {"/scratch/root1": ["libfoo-2.0-1.el10.x86_64", "bar-1.0-1.el10.noarch"],
                    "/scratch/root2": ["libfoo-2.0-1.el10.x86_64"]}[cmd[cmd.index("--installroot") + 1]]
            return "\n".join(BASE + u + ".rpm" for u in urls) + "\n"
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", fake_rows):
            res = measure.measure_rpm(self.ENTRY, baselines=[baseline(1), baseline(2)])
        self.assertEqual(sorted(p["name"] for p in res["packages"]), ["bar", "libfoo"])
        self.assertEqual(res["baseline"], [baseline(1)["info"], baseline(2)["info"]])
        self.assertEqual(res["resolve"], "installroot-baseline")

    def test_each_baseline_is_checked(self):
        def run(cmd, check=True, env=None):
            return BASE + "libfoo-2.0-1.el10.x86_64.rpm\n"
        calls = {"n": 0}

        def rq(entry, repos, specs, extra=(), releasever=None):
            calls["n"] += 1
            return [] if calls["n"] == 2 else fake_rows(entry, repos, specs)
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", rq):
            with self.assertRaisesRegex(RuntimeError, "y:10.3-2"):
                measure.measure_rpm(self.ENTRY, baselines=[baseline(1), baseline(2)])

    def test_without_baseline_unchanged_path(self):
        run = fake_run(["libfoo-2.0-1.el10.x86_64"])
        with mock.patch.object(measure, "run", run), mock.patch.object(measure, "repoquery", fake_rows):
            res = measure.measure_rpm(self.ENTRY)
        self.assertNotIn("baseline", res)
        self.assertFalse([c for c in run.calls if "--installroot" in c])


class TestMainRefusesNoBaseline(unittest.TestCase):
    def test_exit_2_without_root(self):
        cand = {"rpm": [{"id": "e", "repos": [], "packages": ["x"]}]}
        env = {k: v for k, v in os.environ.items() if not k.startswith("SIZING_BASELINE")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(measure.yaml, "safe_load", return_value=cand), \
                mock.patch("builtins.open", mock.mock_open(read_data="")), \
                mock.patch.object(measure, "run", return_value=""):
            self.assertEqual(measure.main(), 2)

    def _main_env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("SIZING_BASELINE")}
        env.update(extra)
        return env

    def _run_main(self, env, argv=("measure.py",), run=None):
        cand = {"rpm": [{"id": "e", "repos": [], "packages": ["x"]}]}
        run = run or mock.Mock(return_value="")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", list(argv)),                 mock.patch.object(measure.yaml, "safe_load", return_value=cand),                 mock.patch("builtins.open", mock.mock_open(read_data="")),                 mock.patch.object(measure, "run", run):
            return measure.main(), run

    def test_exit_2_when_image_unset(self):
        code, _ = self._run_main(self._main_env(SIZING_BASELINE_ROOTS="/r"))
        self.assertEqual(code, 2)

    def test_exit_2_when_image_has_no_digest(self):
        code, _ = self._run_main(self._main_env(SIZING_BASELINE_ROOTS="/r", SIZING_BASELINE_IMAGES="quay.io/x/y:1"))
        self.assertEqual(code, 2)

    def test_exit_2_when_image_count_differs_from_root_count(self):
        code, _ = self._run_main(self._main_env(SIZING_BASELINE_ROOTS="/r1 /r2",
                                                SIZING_BASELINE_IMAGES="quay.io/x/y:1@" + DIGEST))
        self.assertEqual(code, 2)

    def test_exit_2_when_releasever_empty(self):
        env = self._main_env(SIZING_BASELINE_ROOTS="/r", SIZING_BASELINE_IMAGES="quay.io/x/y:1@" + DIGEST)
        with mock.patch.object(measure, "baseline_info", return_value={}),                 mock.patch.object(measure, "baseline_releasever", return_value=""):
            code, run = self._run_main(env)
        self.assertEqual(code, 2)
        run.assert_not_called()


REPO_URL = "https://repo.example/almalinux/10.3/BaseOS/x86_64/os/"
REPOMD = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
          b'<repomd xmlns="http://linux.duke.edu/metadata/repo"><revision>1790000000</revision>'
          b'<data type="filelists"><location href="repodata/aaa-filelists.xml.gz"/></data>'
          b'<data type="primary"><location href="repodata/bbb-primary.xml.gz"/></data></repomd>')


def primary_xml(rows):
    pkgs = "".join(
        f'<package type="rpm"><name>{n}</name><arch>{a}</arch><version epoch="0" ver="1" rel="1"/>'
        f'<size package="{s}" installed="999" archive="999"/></package>' for n, a, s in rows)
    pkgs += '<package type="other"><name>skipme</name><arch>x86_64</arch><size package="7777"/></package>'
    return ('<?xml version="1.0"?><metadata xmlns="http://linux.duke.edu/metadata/common" packages="%d">%s</metadata>'
            % (len(rows), pkgs)).encode()


def fake_fetch(served):
    seen = []

    def fetch(url):
        seen.append(url)
        return served[url]
    fetch.seen = seen
    return fetch


class TestWholeRepo(unittest.TestCase):
    ENTRY = {"id": "snap", "enabled": False, "whole_repo_url": REPO_URL}

    def served(self):
        rows = [("a", "x86_64", 100), ("b", "noarch", 200), ("c", "x86_64", 300)]
        return {REPO_URL + "repodata/repomd.xml": REPOMD,
                REPO_URL + "repodata/bbb-primary.xml.gz": gzip.compress(primary_xml(rows))}

    def test_whole_repo_sums_primary_sizes(self):
        fetch = fake_fetch(self.served())
        res = measure.measure_whole_repo(self.ENTRY, fetch=fetch)
        self.assertEqual(res["bytes"], 600)
        self.assertEqual(res["package_count"], 3)
        self.assertEqual(res["arches"], ["noarch", "x86_64"])
        self.assertIs(res["whole_repo"], True)
        self.assertEqual(res["repomd_sha256"], "sha256:" + hashlib.sha256(REPOMD).hexdigest())
        self.assertEqual((res["id"], res["ecosystem"], res["enabled"]), ("snap", "rpm", False))
        self.assertEqual(res["method"], "primary.xml package sizes (every package listed)")
        self.assertEqual(res["detail"], f"3 packages in {REPO_URL} (repomd revision 1790000000)")
        self.assertEqual(fetch.seen, [REPO_URL + "repodata/repomd.xml", REPO_URL + "repodata/bbb-primary.xml.gz"])

    def test_whole_repo_runs_no_dnf(self):
        def boom(*a, **k):
            raise AssertionError("measure.run must not be called")
        with mock.patch.object(measure, "run", boom):
            res = measure.measure_rpm(self.ENTRY, baselines=None, fetch=fake_fetch(self.served()))
        self.assertEqual(res["bytes"], 600)

    def test_whole_repo_reads_xz_metadata(self):
        import lzma
        served = self.served()
        del served[REPO_URL + "repodata/bbb-primary.xml.gz"]
        served[REPO_URL + "repodata/repomd.xml"] = REPOMD.replace(b"bbb-primary.xml.gz", b"bbb-primary.xml.xz")
        served[REPO_URL + "repodata/bbb-primary.xml.xz"] = lzma.compress(primary_xml([("a", "x86_64", 5)]))
        self.assertEqual(measure.measure_whole_repo(self.ENTRY, fetch=fake_fetch(served))["bytes"], 5)

    def test_default_fetch_refuses_http(self):
        with self.assertRaises(ValueError):
            measure.fetch_https("http://repo.example/x")


class TestOnly(unittest.TestCase):
    OLD = [{"id": "snap", "ecosystem": "rpm", "enabled": False, "bytes": 1, "method": "m", "detail": "d"},
           {"id": "oci-b", "ecosystem": "oci", "enabled": True, "bytes": 5, "method": "m", "detail": "d"}]
    CAND = {"budget_gib": 25, "copies_on_disk": 4,
            "rpm": [{"id": "snap", "enabled": False, "whole_repo_url": REPO_URL},
                    {"id": "other", "repos": ["baseos"], "packages": ["x"]}],
            "oci": [{"id": "oci-b", "ref": "x"}]}

    def run_main(self, only, measure_rpm):
        written = {}

        def fake_open(path, mode="r", **kw):
            if "w" in mode:
                return mock.mock_open()(path, mode)
            return io.StringIO(json.dumps(self.OLD))
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(sys, "argv", ["measure.py", "--only", only]), \
                mock.patch.object(measure.yaml, "safe_load", return_value=self.CAND), \
                mock.patch("builtins.open", fake_open), \
                mock.patch.object(measure, "run", mock.Mock(return_value="")), \
                mock.patch.object(measure, "measure_rpm", measure_rpm), \
                mock.patch.object(measure, "write_report", return_value=(1, 2)), \
                mock.patch.object(measure.json, "dump", lambda obj, f, **kw: written.update(data=obj)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return measure.main(), written

    def test_only_measures_one_candidate(self):
        rec = {"id": "snap", "ecosystem": "rpm", "enabled": False, "bytes": 600, "method": "m", "detail": "d"}
        m = mock.Mock(return_value=rec)
        code, written = self.run_main("snap", m)
        self.assertEqual(code, 0)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(m.call_args[0][0]["id"], "snap")
        self.assertEqual([r["id"] for r in written["data"]], ["snap", "oci-b"])
        self.assertEqual(written["data"][0]["bytes"], 600)
        self.assertEqual(written["data"][1]["bytes"], 5)

    def test_only_unknown_id_exits_2(self):
        # Images and files are measurable by id now (test_measure_only.py); an id that isn't a candidate still exits 2.
        m = mock.Mock()
        code, _ = self.run_main("nope", m)
        self.assertEqual(code, 2)
        m.assert_not_called()


class TestPrintBaseline(unittest.TestCase):
    def test_prints_ref_and_exits_0_without_dnf(self):
        cand = {"baseline": {"images": ["quay.io/x/y:1@" + DIGEST, "quay.io/x/y:2@" + DIGEST]}, "rpm": [{"id": "e"}]}
        run = mock.Mock()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(sys, "argv", ["measure.py", "--print-baseline"]),                 mock.patch.object(measure.yaml, "safe_load", return_value=cand),                 mock.patch("builtins.open", mock.mock_open(read_data="")),                 mock.patch.object(measure, "run", run), contextlib.redirect_stdout(out):
            code = measure.main()
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().split(), ["quay.io/x/y:1@" + DIGEST, "quay.io/x/y:2@" + DIGEST])
        run.assert_not_called()


class TestMergeRecords(unittest.TestCase):
    def test_merge_keeps_other_records_in_order(self):
        old = [{"id": "rpm-a", "v": 1}, {"id": "oci-b"}, {"id": "ocp-c"}]
        self.assertEqual(measure.merge_rpm_records(old, [{"id": "rpm-a", "v": 2}]),
                         [{"id": "rpm-a", "v": 2}, {"id": "oci-b"}, {"id": "ocp-c"}])

    def test_merge_appends_new_id(self):
        old = [{"id": "rpm-a"}, {"id": "oci-b"}]
        self.assertEqual(measure.merge_rpm_records(old, [{"id": "rpm-z"}]),
                         [{"id": "rpm-a"}, {"id": "oci-b"}, {"id": "rpm-z"}])

    def test_merge_does_not_change_inputs(self):
        old = [{"id": "rpm-a"}]
        measure.merge_rpm_records(old, [{"id": "rpm-a", "x": 1}])
        self.assertEqual(old, [{"id": "rpm-a"}])


class TestBaselinePin(unittest.TestCase):
    def test_baseline_pin_matches_catalog_entry(self):
        catalog = os.path.dirname(measure.HERE)
        cand = measure.yaml.safe_load(open(os.path.join(measure.HERE, "candidates.yaml"), encoding="utf-8"))
        entry_path = os.path.join(catalog, "entries", "almalinux-bootc-10.3.yaml")
        if not os.path.exists(entry_path):
            self.skipTest("catalog entry not present")
        entry = measure.yaml.safe_load(open(entry_path, encoding="utf-8"))
        images = cand["baseline"]["images"]
        self.assertEqual(len(images), 2)
        for image in images:
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")
            self.assertIn(image, entry["source"]["images"])
        # Both of the catalog entry's builds, not one of them.
        self.assertEqual(sorted(images), sorted(entry["source"]["images"]))


class TestReport(unittest.TestCase):
    def test_report_explains_baseline(self):
        cand = {"budget_gib": 25, "copies_on_disk": 4}
        lines, _, _ = measure.report_lines(cand, [])
        text = "\n".join(lines)
        self.assertIn("baseline", text.lower())
        self.assertNotIn("issue #46", text)
        self.assertIn("except the entry's own picks", text)

    def test_last_measured_line_round_trips_and_updates(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "SIZING.md")
            line = measure.last_measured_line({"rpm": "2026-11-25", "oci": "2026-11-21", "ocp": "2026-11-24"})
            self.assertEqual(line, "Last measured (UTC): oci 2026-11-21, ocp 2026-11-24, rpm 2026-11-25.")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x\n" + line + "\ny\n")
            self.assertEqual(measure.read_last_measured(path),
                             {"rpm": "2026-11-25", "oci": "2026-11-21", "ocp": "2026-11-24"})
            self.assertEqual(measure.read_last_measured(os.path.join(d, "none.md")), {})
        lines, _, _ = measure.report_lines({"budget_gib": 25, "copies_on_disk": 4}, [], {"rpm": "2026-11-25"})
        self.assertIn("Last measured (UTC): rpm 2026-11-25.", lines)


if __name__ == "__main__":
    unittest.main()
