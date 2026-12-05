"""Tests for bin/clamscan.py (story P1-F4-S2).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The "real" tests run the job image's clamscan against fixtures/clamav/test.ndb, a database with
one harmless signature. They skip where clamscan is not installed.
"""
import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import clamscan  # noqa: E402
from clamscan import ClamScan, NoMemory, Result, memory_room_mb, parse_clamscan, parse_clamscan_all  # noqa: E402
from tools import ToolError, Tools, ToolTimeout  # noqa: E402

DB_DIR = os.path.join(HERE, "fixtures", "clamav")
DB_DIR_S9 = os.path.join(HERE, "fixtures", "clamav-s9")
MARKER = b"S2-VETTING-TEST-MARKER-7f3a"
WAIVED_MARKER = b"S9-WAIVED-MARKER-1b7d"
OTHER_MARKER = b"S9-OTHER-MARKER-5e02"


def file_list_of(argv):
    return [a for a in argv if a.startswith("--file-list=")][0].split("=", 1)[1]


class FakeTools:
    """Records each argv. `handler(paths)` returns (rc, stdout) for the paths in the file list."""

    def __init__(self, handler):
        self.handler, self.calls, self.timeouts = handler, [], []

    def run(self, argv, stdin=None, timeout=None):
        self.calls.append(argv)
        self.timeouts.append(timeout)
        with open(file_list_of(argv), encoding="utf-8") as f:
            paths = f.read().splitlines()
        rc, out = self.handler(paths)
        return rc, out, b""


def all_ok(paths):
    return 0, "".join("%s: OK\n" % p for p in paths).encode()


class ParseTest(unittest.TestCase):
    def test_ok_found_limit_encrypted_error_lines(self):
        paths = ["/q/a", "/q/b", "/q/c", "/q/d", "/q/e"]
        out = (b"/q/a: OK\n"
               b"/q/b: Win.Test.EICAR_HDB-1 FOUND\n"
               b"/q/c: Heuristics.Limits.Exceeded.MaxFileSize FOUND\n"
               b"/q/d: Heuristics.Encrypted.Zip FOUND\n"
               b"/q/e: Can't open file or directory ERROR\n")
        got = parse_clamscan(1, out, paths)
        self.assertEqual(got, {
            "/q/a": Result("ok", None),
            "/q/b": Result("found", "Win.Test.EICAR_HDB-1"),
            "/q/c": Result("limit", "Heuristics.Limits.Exceeded.MaxFileSize"),
            "/q/d": Result("encrypted", "Heuristics.Encrypted.Zip"),
            "/q/e": Result("error", "Can't open file or directory"),
        })

    def test_empty_file_line_is_ok(self):
        got = parse_clamscan(0, b"/q/a: Empty file\n/q/b: OK\n", ["/q/a", "/q/b"])
        self.assertEqual(got, {"/q/a": Result("ok", None), "/q/b": Result("ok", None)})

    def test_a_path_named_empty_file_still_parses(self):
        got = parse_clamscan(0, b"/q/x: Empty file: OK\n", ["/q/x: Empty file"])
        self.assertEqual(got, {"/q/x: Empty file": Result("ok", None)})

    def test_missing_result_line_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan(0, b"/q/a: OK\n", ["/q/a", "/q/b"])

    def test_unknown_path_line_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan(0, b"/q/a: OK\n/q/zzz: OK\n", ["/q/a"])

    def test_odd_line_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan(0, b"/q/a: OK\nwhat is this\n", ["/q/a"])

    def test_exit_code_outside_0_1_2_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan(3, b"/q/a: OK\n", ["/q/a"])

    def test_path_that_holds_a_colon_and_space(self):
        got = parse_clamscan(0, b"/q/a: b: OK\n", ["/q/a: b"])
        self.assertEqual(got, {"/q/a: b": Result("ok", None)})


class ParseAllTest(unittest.TestCase):
    def test_parse_all_keeps_every_found_line(self):
        out = (b"/q/a: Sig.One FOUND\n"
               b"/q/a: Sig.Two FOUND\n"
               b"/q/a: Sig.Three FOUND\n")
        got = parse_clamscan_all(1, out, "/q/a")
        self.assertEqual([r.name for r in got], ["Sig.One", "Sig.Two", "Sig.Three"])
        self.assertEqual([r.kind for r in got], ["found"] * 3)
        self.assertTrue(all(r.allmatch for r in got))

    def test_parse_all_reads_the_other_line_forms(self):
        out = b"/q/a: OK\n/q/a: Heuristics.Encrypted.Zip FOUND\n/q/a: Can't open file ERROR\n"
        got = parse_clamscan_all(1, out, "/q/a")
        self.assertEqual([r.kind for r in got], ["ok", "encrypted", "error"])

    def test_a_plain_result_is_not_allmatch(self):
        self.assertFalse(Result("ok", None).allmatch)

    def test_parse_all_no_line_for_the_path_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan_all(0, b"", "/q/a")

    def test_parse_all_a_line_for_another_path_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            parse_clamscan_all(1, b"/q/a: X FOUND\n/q/b: Y FOUND\n", "/q/a")

    def test_parse_all_odd_line_and_bad_exit_code_are_tool_errors(self):
        with self.assertRaises(ToolError):
            parse_clamscan_all(1, b"/q/a: X FOUND\nwhat is this\n", "/q/a")
        with self.assertRaises(ToolError):
            parse_clamscan_all(3, b"/q/a: X FOUND\n", "/q/a")

    def test_parse_all_path_that_holds_a_colon_and_space(self):
        got = parse_clamscan_all(1, b"/q/a: b: X FOUND\n", "/q/a: b")
        self.assertEqual(got, [Result("found", "X", allmatch=True)])


class LoadFailureNameTest(unittest.TestCase):
    def test_paths_named_like_load_errors_parse_normally(self):
        paths = ["/w/tcl_load.so", "/w/cli_loaddb.c"]
        out = b"/w/tcl_load.so: OK\n/w/cli_loaddb.c: Win.Test.X FOUND\n"
        self.assertIsNone(clamscan._load_failure(out, b""))
        self.assertEqual(parse_clamscan(1, out, paths), {
            "/w/tcl_load.so": Result("ok", None), "/w/cli_loaddb.c": Result("found", "Win.Test.X")})

    def test_scan_does_not_fault_on_such_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeTools(lambda paths: (0, "".join("%s: OK\n" % p for p in paths).encode()))
            s = ClamScan(fake, "/db", tmp, 1, room=lambda: 5000)
            got = s.scan(["/w/tcl_load.so", "/w/cli_loaddb.c"])
        self.assertEqual({k: v.kind for k, v in got.items()},
                         {"/w/tcl_load.so": "ok", "/w/cli_loaddb.c": "ok"})
        self.assertEqual(len(fake.calls), 1)


class ScanTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name

    def scanner(self, handler, room=lambda: 5000, min_mb=1500, **kw):
        self.fake = FakeTools(handler)
        return ClamScan(self.fake, "/db", self.tmp, min_mb, room=room, **kw)

    def test_argv_has_the_pinned_flags(self):
        self.scanner(all_ok).scan(["/q/a"])
        argv = self.fake.calls[0]
        self.assertEqual(argv[0], "clamscan")
        for flag in ("--stdout", "--no-summary", "--max-filesize=2047M", "--max-scansize=2047M",
                     "--max-files=1000000", "--max-recursion=17", "--max-scantime=600000",
                     "--max-htmlnormalize=2047M", "--max-htmlnotags=2047M", "--max-scriptnormalize=2047M",
                     "--alert-exceeds-max=yes", "--alert-encrypted=yes", "--database=/db",
                     "--tempdir=" + self.tmp):
            self.assertIn(flag, argv)
        flist = [a for a in argv if a.startswith("--file-list=")]
        self.assertEqual(len(flist), 1)
        self.assertEqual(os.path.dirname(file_list_of(argv)), self.tmp)
        self.assertEqual(self.fake.timeouts[0], clamscan.SCAN_TIMEOUT)
        self.assertEqual(clamscan.SCAN_TIMEOUT, 1800)
        self.assertFalse([a for a in argv if a.startswith("--pcre-max")])  # left at ClamAV's default

    def test_limits_override_changes_the_flag(self):
        self.scanner(all_ok, limits={"max-filesize": "1K", "max-scansize": "2K"}).scan(["/q/a"])
        self.assertIn("--max-filesize=1K", self.fake.calls[0])
        self.assertIn("--max-scansize=2K", self.fake.calls[0])

    def test_file_list_is_removed_after_the_run(self):
        self.scanner(all_ok).scan(["/q/a"])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_empty_list_runs_nothing(self):
        s = self.scanner(all_ok)
        self.assertEqual(s.scan([]), {})
        self.assertEqual(self.fake.calls, [])

    def test_path_with_a_newline_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            self.scanner(all_ok).scan(["/q/a\nb"])

    def test_low_memory_raises_no_memory_before_running(self):
        s = self.scanner(all_ok, room=lambda: 900, min_mb=1500)
        with self.assertRaises(NoMemory) as cm:
            s.scan(["/q/a"])
        self.assertEqual(str(cm.exception), "need 1500 MB, 900 MB available")
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(issubclass(NoMemory, ToolError))

    # The wait for memory (P1-F4-S6): a catalog merge can start vetting during a bundle build.

    def waiting_scanner(self, rooms, wait_s=600, min_mb=1500):
        """A scanner with a fake room (each value once, then the last), sleep and clock.
        The fake sleep moves the fake clock, so the wait budget runs out as it would for real."""
        seq = list(rooms)
        self.now, self.sleeps, self.said = [0.0], [], []

        def room():
            return seq.pop(0) if len(seq) > 1 else seq[0]

        def sleep(n):
            self.sleeps.append(n)
            self.now[0] += n
        return self.scanner(all_ok, room=room, min_mb=min_mb, wait_s=wait_s, sleep=sleep,
                            clock=lambda: self.now[0], say=self.said.append)

    def test_short_memory_waits_then_scans(self):
        s = self.waiting_scanner([1000, 1600])
        self.assertEqual(s.scan(["/q/a"])["/q/a"].kind, "ok")
        self.assertEqual(self.sleeps, [30])
        self.assertEqual(self.said, ["WAIT memory need 1500 MB, 1000 MB available"])
        self.assertEqual(len(self.fake.calls), 1)

    def test_short_memory_gives_up_after_the_budget(self):
        s = self.waiting_scanner([1000])
        with self.assertRaises(NoMemory) as cm:
            s.scan(["/q/a"])
        self.assertEqual(str(cm.exception), "need 1500 MB, 1000 MB available")
        self.assertEqual(sum(self.sleeps), 600)  # the whole budget, in 30 s steps
        self.assertEqual(self.fake.calls, [])

    def test_a_sleep_that_runs_long_uses_up_the_budget_sooner(self):
        # The real clock is what counts: a sleep that takes 400 s for the 30 s asked costs 400 s.
        s = self.waiting_scanner([1000])
        s._sleep = lambda n: (self.sleeps.append(n), self.now.__setitem__(0, self.now[0] + 400))
        with self.assertRaises(NoMemory):
            s.scan(["/q/a"])
        self.assertEqual(self.sleeps, [30, 30])  # 400 s, then 800 s: over 600, so no third sleep
        self.assertEqual(self.fake.calls, [])

    def test_wait_budget_is_shared_across_runs(self):
        # The first run waits once and goes on. The second is short again, and gets only what is left.
        s = self.waiting_scanner([1000, 1600, 1000])
        s.scan(["/q/a"])
        with self.assertRaises(NoMemory):
            s.scan(["/q/b"])
        self.assertLessEqual(sum(self.sleeps), 600)
        self.assertEqual(sum(self.sleeps), 600)  # all of it was used, none given twice
        self.assertEqual(len(self.said), 1)

    def test_no_wait_by_default(self):
        sleeps = []
        s = self.scanner(all_ok, room=lambda: 900, sleep=sleeps.append)
        with self.assertRaises(NoMemory):
            s.scan(["/q/a"])
        self.assertEqual(sleeps, [])

    def test_a_scan_that_does_not_wait_prints_nothing(self):
        s = self.waiting_scanner([5000])
        s.scan(["/q/a"])
        self.assertEqual((self.sleeps, self.said), ([], []))

    def test_memory_is_checked_before_every_split_run(self):
        rooms = iter([5000])  # the first check passes; every later one is low

        def room():
            return next(rooms, 100)

        s = self.scanner(lambda paths: (-11, b""), room=room)
        with self.assertRaises(NoMemory):
            s.scan(["/q/a", "/q/b"])
        self.assertEqual(len(self.fake.calls), 1)

    def counters(self, *values):
        """An `oom` reader that returns each (cgroup, host) pair in turn, then the last one."""
        seq = list(values)

        def read():
            return seq.pop(0) if len(seq) > 1 else seq[0]
        return read

    def test_a_kill_with_the_cgroup_counter_risen_is_no_memory(self):
        s = self.scanner(lambda paths: (-9, b""), oom=self.counters((3, 10), (4, 10)))
        with self.assertRaises(NoMemory) as cm:
            s.scan(["a", "b"])
        self.assertIn("lack of memory", str(cm.exception))
        self.assertEqual(len(self.fake.calls), 1)  # not split

    def test_a_kill_with_the_host_counter_risen_is_no_memory(self):
        s = self.scanner(lambda paths: (-9, b""), oom=self.counters((None, 10), (None, 11)))
        with self.assertRaises(NoMemory):
            s.scan(["only"])

    def test_a_kill_with_no_counter_rise_is_split_as_before(self):
        def handler(paths):
            return (-9, b"") if "p5" in paths else all_ok(paths)

        paths = ["p%d" % i for i in range(4)] + ["p5"]
        got = self.scanner(handler, oom=lambda: (3, 10)).scan(paths)
        self.assertEqual(got["p5"], Result("crashed", None))
        self.assertGreater(len(self.fake.calls), 1)

    def test_unreadable_counters_mean_cannot_tell(self):
        got = self.scanner(lambda paths: (-9, b""), oom=lambda: (None, None)).scan(["only"])
        self.assertEqual(got, {"only": Result("crashed", None)})

    def test_a_timeout_with_a_counter_risen_is_no_memory(self):
        class Hang(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                raise ToolTimeout("clamscan: no answer after 1800 seconds")

        s = ClamScan(Hang(all_ok), "/db", self.tmp, 1, room=lambda: 5000, oom=self.counters((0, 0), (1, 0)))
        with self.assertRaises(NoMemory):
            s.scan(["a", "b"])

    def test_a_clean_run_with_a_counter_risen_is_still_no_memory(self):
        # Something was killed while clamscan ran. The results can't be trusted to be whole.
        s = self.scanner(all_ok, oom=self.counters((0, 5), (0, 6)))
        with self.assertRaises(NoMemory):
            s.scan(["a"])

    def test_split_finds_the_crashing_file(self):
        def handler(paths):
            if "p5" in paths:
                return -11, b""
            return all_ok(paths)

        paths = ["p%d" % i for i in range(8)]
        got = self.scanner(handler).scan(paths)
        self.assertEqual(got["p5"], Result("crashed", None))
        for p in paths:
            if p != "p5":
                self.assertEqual(got[p], Result("ok", None))
        self.assertLessEqual(len(self.fake.calls), 8)

    def test_timeout_is_split_like_a_crash(self):
        class Timing(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                with open(file_list_of(argv), encoding="utf-8") as f:
                    if "slow" in f.read().splitlines():
                        raise ToolTimeout("clamscan: no answer after 1800 seconds")
                return super().run(argv, stdin, timeout)

        s = ClamScan(Timing(all_ok), "/db", self.tmp, 1500, room=lambda: 5000)
        got = s.scan(["a", "slow", "b"])
        self.assertEqual(got["slow"], Result("crashed", None))
        self.assertEqual(got["a"], Result("ok", None))
        self.assertEqual(got["b"], Result("ok", None))

    def test_exit_2_with_no_result_lines_is_split(self):
        def handler(paths):
            if "bad" in paths:
                return 2, b"ERROR: something broke\n"
            return all_ok(paths)

        got = self.scanner(handler).scan(["a", "bad"])
        self.assertEqual(got, {"a": Result("ok", None), "bad": Result("crashed", None)})

    def test_single_path_that_crashes_is_crashed(self):
        got = self.scanner(lambda paths: (-9, b"")).scan(["only"])
        self.assertEqual(got, {"only": Result("crashed", None)})

    def test_database_load_failure_is_a_tool_error(self):
        out = b"LibClamAV Error: cl_load(): Can't get status of /db\n"
        s = self.scanner(lambda paths: (2, out))
        with self.assertRaises(ToolError) as cm:
            s.scan(["a", "b"])
        self.assertNotIsInstance(cm.exception, NoMemory)
        self.assertEqual(len(self.fake.calls), 1)  # not split

    def test_database_load_failure_text_on_stderr_is_a_tool_error(self):
        class Err(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                self.calls.append(argv)
                return 2, b"", b"LibClamAV Error: cl_load(): Can't open /db\n"

        s = ClamScan(Err(all_ok), "/db", self.tmp, 1500, room=lambda: 5000)
        with self.assertRaises(ToolError):
            s.scan(["a", "b"])
        self.assertEqual(len(s.tools.calls), 1)

    def test_empty_database_folder_is_a_tool_error(self):
        out = b"LibClamAV Error: cli_loaddbdir: No supported database files found in /w/emptydb\n"
        s = self.scanner(lambda paths: (2, out))
        with self.assertRaises(ToolError):
            s.scan(["a", "b"])
        self.assertEqual(len(self.fake.calls), 1)  # not split

    def test_a_clamscan_that_cannot_start_is_a_fault_not_crashed(self):
        class NoStart(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                self.calls.append(argv)
                raise ToolError("clamscan: cannot run (FileNotFoundError)")

        t = NoStart(all_ok)
        s = ClamScan(t, "/db", self.tmp, 1500, room=lambda: 5000)
        with self.assertRaises(ToolError) as cm:
            s.scan(["a", "b", "c", "d"])
        self.assertNotIsInstance(cm.exception, NoMemory)
        self.assertNotIsInstance(cm.exception, ToolTimeout)
        self.assertEqual(len(t.calls), 1)

    def test_scan_all_argv_has_allmatch_and_the_pinned_flags(self):
        def found_twice(paths):
            return 1, "".join("%s: Sig.%d FOUND\n" % (p, i) for p in paths for i in (1, 2)).encode()

        got = self.scanner(found_twice).scan_all("/q/a")
        self.assertEqual([r.name for r in got], ["Sig.1", "Sig.2"])
        self.assertTrue(all(r.allmatch for r in got))
        argv = self.fake.calls[0]
        self.assertEqual(argv.count("--allmatch"), 1)
        self.scanner(all_ok).scan(["/q/a"])
        plain = self.fake.calls[0]
        self.assertNotIn("--allmatch", plain)
        self.assertEqual([a for a in argv if a != "--allmatch" and not a.startswith("--file-list=")],
                         [a for a in plain if not a.startswith("--file-list=")])
        self.assertEqual(self.fake.timeouts[0], clamscan.SCAN_TIMEOUT)
        self.assertEqual(os.listdir(self.tmp), [])  # the file list is removed

    def test_scan_all_runs_one_file_in_one_run(self):
        seen = []

        def handler(paths):
            seen.append(paths)
            return 1, ("%s: X FOUND\n" % paths[0]).encode()

        self.scanner(handler).scan_all("/q/a")
        self.assertEqual(seen, [["/q/a"]])

    def test_scan_all_path_with_a_newline_is_a_tool_error(self):
        with self.assertRaises(ToolError):
            self.scanner(all_ok).scan_all("/q/a\nb")

    def test_scan_all_crash_is_crashed(self):
        for handler in (lambda paths: (-11, b""), lambda paths: (2, b"ERROR: something broke\n")):
            got = self.scanner(handler).scan_all("/q/a")
            self.assertEqual(got, [Result("crashed", None, allmatch=True)])
            self.assertEqual(len(self.fake.calls), 1)  # one file: nothing to split

    def test_scan_all_hang_is_crashed(self):
        class Hang(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                raise ToolTimeout("clamscan: no answer after 1800 seconds")

        s = ClamScan(Hang(all_ok), "/db", self.tmp, 1, room=lambda: 5000, oom=lambda: (0, 0))
        self.assertEqual(s.scan_all("/q/a"), [Result("crashed", None, allmatch=True)])

    def test_scan_all_checks_memory_first(self):
        s = self.scanner(all_ok, room=lambda: 900, min_mb=1500)
        with self.assertRaises(NoMemory):
            s.scan_all("/q/a")
        self.assertEqual(self.fake.calls, [])

    def test_scan_all_a_kill_for_lack_of_memory_is_no_memory(self):
        s = self.scanner(lambda paths: (-9, b""), oom=self.counters((3, 10), (4, 10)))
        with self.assertRaises(NoMemory):
            s.scan_all("/q/a")

    def test_scan_all_database_load_failure_is_a_tool_error(self):
        out = b"LibClamAV Error: cl_load(): Can't get status of /db\n"
        with self.assertRaises(ToolError) as cm:
            self.scanner(lambda paths: (2, out)).scan_all("/q/a")
        self.assertNotIsInstance(cm.exception, NoMemory)

    def test_scan_all_cannot_start_is_a_fault_not_crashed(self):
        class NoStart(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                raise ToolError("clamscan: cannot run (FileNotFoundError)")

        s = ClamScan(NoStart(all_ok), "/db", self.tmp, 1, room=lambda: 5000)
        with self.assertRaises(ToolError):
            s.scan_all("/q/a")


class MemoryRoomTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.meminfo = os.path.join(d.name, "meminfo")
        self.cg = os.path.join(d.name, "cg")
        os.mkdir(self.cg)
        self.put(self.meminfo, "MemTotal: 4000000 kB\nMemAvailable: 3000000 kB\n")

    def put(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def room(self):
        return memory_room_mb(self.meminfo, self.cg)

    def test_memory_room_uses_the_smaller_cap(self):
        self.put(os.path.join(self.cg, "memory.max"), "2000000000\n")
        self.put(os.path.join(self.cg, "memory.current"), "500000000\n")
        self.assertEqual(self.room(), 1430)
        self.put(os.path.join(self.cg, "memory.max"), "max\n")
        self.assertEqual(self.room(), 2929)

    def test_memory_room_counts_page_cache_as_room(self):
        self.put(os.path.join(self.cg, "memory.max"), "2000000000\n")
        self.put(os.path.join(self.cg, "memory.current"), "500000000\n")
        self.put(os.path.join(self.cg, "memory.stat"), "anon 100\nfile 200000000\nslab 5\n")
        self.assertEqual(self.room(), 1621)

    def test_memory_stat_without_a_file_line_uses_current(self):
        self.put(os.path.join(self.cg, "memory.max"), "2000000000\n")
        self.put(os.path.join(self.cg, "memory.current"), "500000000\n")
        self.put(os.path.join(self.cg, "memory.stat"), "anon 100\n")
        self.assertEqual(self.room(), 1430)

    def test_no_cgroup_files_means_no_cap(self):
        self.assertEqual(self.room(), 2929)

    def test_meminfo_without_memavailable_is_a_tool_error(self):
        self.put(self.meminfo, "MemTotal: 4000000 kB\n")
        with self.assertRaises(ToolError):
            self.room()


class OomKillsTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.vmstat = os.path.join(d.name, "vmstat")
        self.cg = os.path.join(d.name, "cg")
        os.mkdir(self.cg)

    def put(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def test_reads_both_counters(self):
        self.put(self.vmstat, "nr_free_pages 5\noom_kill 7\n")
        self.put(os.path.join(self.cg, "memory.events"), "low 0\nhigh 0\nmax 2\noom 1\noom_kill 4\n")
        self.assertEqual(clamscan.oom_kills(self.vmstat, self.cg), (4, 7))

    def test_missing_files_are_none(self):
        self.assertEqual(clamscan.oom_kills(self.vmstat, self.cg), (None, None))

    def test_a_line_without_a_number_is_none(self):
        self.put(self.vmstat, "oom_kill lots\n")
        self.assertEqual(clamscan.oom_kills(self.vmstat, self.cg), (None, None))


@unittest.skipUnless(shutil.which("clamscan"), "clamscan is not installed")
class RealClamscanTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.tmp = os.path.join(d.name, "tmp")
        os.mkdir(self.tmp)

    def write(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def scanner(self, **kw):
        return ClamScan(Tools(), DB_DIR, self.tmp, 1, room=lambda: 10**6, **kw)

    def test_real_marker_is_found(self):
        bad = self.write("bad.bin", b"xx " + MARKER + b" yy")
        good = self.write("good.bin", b"nothing to see here")
        got = self.scanner().scan([bad, good])
        self.assertEqual(got[bad], Result("found", "S2.Test.Marker.UNOFFICIAL"))
        self.assertEqual(got[good], Result("ok", None))

    def test_real_marker_inside_tar_gz_is_found(self):
        p = os.path.join(self.dir, "x.tar.gz")
        with tarfile.open(p, "w:gz") as t:
            info = tarfile.TarInfo("inner/data.txt")
            body = b"hello " + MARKER + b" bye"
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
        got = self.scanner().scan([p])
        self.assertEqual(got[p].kind, "found")

    def test_real_empty_file_is_ok(self):
        empty = self.write("empty.bin", b"")
        good = self.write("good.bin", b"nothing to see here")
        bad = self.write("bad.bin", MARKER)
        got = self.scanner().scan([empty, good, bad])
        self.assertEqual(got[empty], Result("ok", None))
        self.assertEqual(got[good], Result("ok", None))
        self.assertEqual(got[bad].kind, "found")

    def test_real_limit_is_loud(self):
        big = self.write("big.bin", b"a" * 4096)
        got = self.scanner(limits={"max-filesize": "1K", "max-scansize": "1K"}).scan([big])
        self.assertEqual(got[big].kind, "limit")

    def test_real_scan_all_names_every_match(self):
        # The Waived marker is at offset 0 and the Other marker at 64 KiB. Plain clamscan stops at
        # the first hit; --allmatch goes on to the second.
        data = WAIVED_MARKER + b"\x00" * (64 * 1024 - len(WAIVED_MARKER)) + OTHER_MARKER + b"\x00" * 100
        p = self.write("both.bin", data)
        s = ClamScan(Tools(), DB_DIR_S9, self.tmp, 1, room=lambda: 10**6)
        one = s.scan([p])[p]
        self.assertEqual(one.kind, "found")
        self.assertIn(one.name, ("S9.Test.Waived.UNOFFICIAL", "S9.Test.Other.UNOFFICIAL"))
        both = s.scan_all(p)
        self.assertTrue(all(r.allmatch and r.kind == "found" for r in both))
        # clamscan 1.4 prints each match twice for a raw file (measured), so compare the set of names.
        self.assertEqual({r.name for r in both},
                         {"S9.Test.Other.UNOFFICIAL", "S9.Test.Waived.UNOFFICIAL"})


if __name__ == "__main__":
    unittest.main()
