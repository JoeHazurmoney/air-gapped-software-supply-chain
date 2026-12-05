"""Tests for run_proof.py. Run in the acquire-tools image on the PXE VM: run-tests.sh tools.

The clock, sleep and run are fakes, so nothing here starts a process or touches the lab.
"""
import contextlib
import datetime
import glob
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import run_proof as rp  # noqa: E402

PLAYBOOKS = os.path.join(HERE, "..", "..", "..", "playbooks")
D = datetime.datetime

IDLE = rp.IDLE_ARGV
# A Tuesday at a time where the first vet slot is open.
START = D(2026, 12, 1, 10, 31)


def at(h, m, s=0):
    return D(2026, 12, 1, h, m, s)


def step(vet=False, budget=8, num=1, name="x"):
    return rp.Step(num, name, "x.yml", (), "read", vet, False, budget)


class FakeEnv:
    """A clock that only moves when sleep or run moves it."""

    def __init__(self, now=START, run_seconds=60):
        self.now = now
        self.run_seconds = run_seconds
        self.calls = []      # (argv, time the call started)
        self.sleeps = []
        self.idle_results = []   # rc for each idle check, then 0
        self.step_rc = {}    # playbook name -> rc
        self.step_seconds = {}   # playbook name -> seconds
        self.body = "ok\n"
        self.idle_moves = {}     # idle call number (1-based) -> seconds to add to the clock

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += datetime.timedelta(seconds=seconds)

    def run(self, argv, out_path):
        self.calls.append((list(argv), self.now))
        if argv == IDLE:
            n = sum(1 for a, _ in self.calls if a == IDLE)
            rc = self.idle_results.pop(0) if self.idle_results else 0
            self.now += datetime.timedelta(seconds=self.idle_moves.get(n, 1))
            return rc
        name = os.path.basename(argv[2])
        if out_path:
            with open(out_path, "w") as f:
                f.write(self.body)
        self.now += datetime.timedelta(seconds=self.step_seconds.get(name, self.run_seconds))
        return self.step_rc.get(name, 0)

    def step_calls(self):
        return [a for a, _ in self.calls if a != IDLE]


SUBS = {"vet_drops_json": json.dumps({"vet_drops": ["drop-1", "drop-2"]}),
        "records_drop": "drop-r", "snapshot_pipeline": "243"}


class TestWindows(unittest.TestCase):
    def test_vet_step_waits_for_slot(self):
        self.assertEqual(rp.next_start(at(10, 20), step(vet=True, budget=8)), at(10, 31))

    def test_vet_step_budget_must_fit(self):
        self.assertEqual(rp.next_start(at(10, 40), step(vet=True, budget=8)), at(10, 59))

    def test_nonvet_step_ignores_quiet_windows(self):
        self.assertEqual(rp.next_start(at(10, 20), step(vet=False, budget=8)), at(10, 20))

    def test_blackout(self):
        s = step(budget=8)
        self.assertEqual(rp.next_start(at(1, 35), s), at(2, 35))
        self.assertEqual(rp.next_start(at(1, 31), step(budget=10)), at(2, 35))
        # The budget ends on 01:40, which is not part of it.
        self.assertEqual(rp.next_start(at(1, 30), step(budget=10)), at(1, 30))

    def test_blackout_edges(self):
        self.assertFalse(rp.allowed(at(1, 40), False))
        self.assertFalse(rp.allowed(at(2, 34), False))
        self.assertTrue(rp.allowed(at(2, 35), False))
        self.assertTrue(rp.allowed(at(1, 39), False))

    def test_vet_minutes(self):
        for m in list(range(17, 31)) + list(range(47, 59)):
            self.assertFalse(rp.allowed(at(10, m), True), m)
            self.assertTrue(rp.allowed(at(10, m), False), m)
        for m in list(range(0, 17)) + list(range(31, 47)) + [59]:
            self.assertTrue(rp.allowed(at(10, m), True), m)

    def test_budget_longer_than_slot_refused(self):
        # The :59 to :16 slot is 18 minutes long; the :31 to :46 slot is 16.
        self.assertEqual(rp.next_start(at(10, 31), step(vet=True, budget=17)), at(10, 59))
        self.assertEqual(rp.next_start(at(10, 31), step(vet=True, budget=18)), at(10, 59))
        with self.assertRaises(ValueError):
            rp.next_start(at(10, 31), step(vet=True, budget=19))

    def test_start_rounds_up_to_whole_minute(self):
        self.assertEqual(rp.next_start(at(10, 5, 1), step(vet=True, budget=8)), at(10, 6))

    def test_start_across_midnight(self):
        self.assertEqual(rp.next_start(D(2026, 12, 1, 23, 50), step(vet=True, budget=8)),
                         D(2026, 12, 1, 23, 59))


class TestTables(unittest.TestCase):
    def test_every_check_classified(self):
        checks = {os.path.basename(p) for p in glob.glob(os.path.join(PLAYBOOKS, "*_checks.yml"))}
        self.assertGreater(len(checks), 20)
        known = {s.playbook for s in rp.STEPS} | set(rp.EXCLUDED)
        self.assertEqual(sorted(checks - known), [])

    def test_playbooks_exist(self):
        names = {s.playbook for s in rp.STEPS} | set(rp.EXCLUDED)
        for name in sorted(names):
            self.assertTrue(os.path.exists(os.path.join(PLAYBOOKS, name)), name)

    def test_excluded_reasons_are_text(self):
        for name, reason in rp.EXCLUDED.items():
            self.assertTrue(isinstance(reason, str) and len(reason) > 10, name)

    def test_numbers_are_one_to_twenty(self):
        self.assertEqual([s.num for s in rp.STEPS], list(range(1, 21)))
        self.assertEqual(len({s.name for s in rp.STEPS}), 20)

    def test_budgets_fit_the_longest_slot(self):
        for s in rp.STEPS:
            self.assertLessEqual(s.budget, 16, s.name)

    def test_step_tags_exist(self):
        for s in rp.STEPS:
            tags = _step_tags(s.args)
            if not tags:
                continue
            with open(os.path.join(PLAYBOOKS, s.playbook), encoding="utf-8") as f:
                have = _yaml_tags(yaml.safe_load(f))
            for t in tags:
                self.assertIn(t, have, "%s: tag %s not in %s" % (s.name, t, s.playbook))

    def test_no_banned_tags(self):
        for s in rp.STEPS:
            only = _step_tags(s.args, "--tags")
            self.assertEqual(only & rp.BANNED_TAGS, set(), s.name)
            args = list(s.args)
            for i, a in enumerate(args):
                if "route" in a.split(","):
                    self.assertEqual(args[i - 1], "--skip-tags", s.name)

    def test_banned_tags_value(self):
        self.assertEqual(rp.BANNED_TAGS, {"separation", "negative", "rollback", "tonight", "malware",
                                          "extra", "negative-evidence", "rerun", "waiver", "before",
                                          "route", "first", "resend", "older", "nightly"})

    def test_catalog_import_pass_is_setup(self):
        passes = []
        for s in rp.STEPS:
            for a in s.args:
                if a.startswith("s5_pass="):
                    passes.append(a.split("=", 1)[1])
        self.assertEqual(passes, ["setup"])

    def test_order(self):
        self.assertEqual(rp.STEPS[0].playbook, "lab_health.yml")
        self.assertEqual(rp.STEPS[19].playbook, "lab_health.yml")
        last_read = max(s.num for s in rp.STEPS if s.kind == "read" and s.num != 20)
        first_write = min(s.num for s in rp.STEPS if s.kind == "write-clean")
        self.assertLess(last_read, first_write)
        self.assertEqual({s.kind for s in rp.STEPS}, {"read", "write-clean"})
        self.assertEqual(rp.STEPS[19].kind, "read")

    def test_guards_match_the_spec(self):
        vet = [s.num for s in rp.STEPS if s.vet]
        idle = [s.num for s in rp.STEPS if s.idle]
        self.assertEqual(vet, [1, 2, 3, 4, 5, 6, 7, 8, 16, 17, 18, 20])
        self.assertEqual(idle, [1, 2, 10, 11, 12, 13, 14, 15, 18, 19, 20])
        self.assertEqual([s.budget for s in rp.STEPS],
                         [10, 10, 8, 8, 12, 12, 10, 8, 8, 8, 8, 10, 8, 8, 8, 14, 10, 10, 10, 10])

    def test_idle_argv(self):
        self.assertEqual(rp.IDLE_ARGV,
                         ["lab/run-tools.sh", "ansible-playbook", "lab/playbooks/import_idle.yml"])

    def test_proof_vars_file_loads(self):
        subs = rp.load_vars(_vars_file({"vet_drops": ["a", "b"], "records_drop": "r",
                                        "snapshot_pipeline": 243}))
        self.assertEqual(subs["snapshot_pipeline"], "243")
        self.assertEqual(json.loads(subs["vet_drops_json"]), {"vet_drops": ["a", "b"]})


def _step_tags(args, flag=None):
    flags = (flag,) if flag else ("--tags", "--skip-tags")
    found = set()
    args = list(args)
    for i, a in enumerate(args):
        if a in flags:
            found.update(args[i + 1].split(","))
    return found


def _yaml_tags(node):
    tags = set()
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "tags":
                tags.update(v if isinstance(v, list) else [t.strip() for t in str(v).split(",")])
            else:
                tags |= _yaml_tags(v)
    elif isinstance(node, list):
        for v in node:
            tags |= _yaml_tags(v)
    return tags


_TMP = []


def _vars_file(data):
    d = tempfile.mkdtemp()
    _TMP.append(d)
    path = os.path.join(d, "vars.json")
    with open(path, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))
    return path


def tearDownModule():
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)

    def runner(self, env):
        return rp.Runner(env.clock, env.sleep, env.run, log=lambda t: None)

    def summary(self):
        with open(os.path.join(self.out, "SUMMARY.md")) as f:
            return f.read()

    def rows(self):
        out = {}
        for line in self.summary().splitlines():
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells and cells[0].isdigit():
                out[int(cells[0])] = cells
        return out


class TestIdle(RunnerCase):
    def test_idle_check_before_idle_steps(self):
        env = FakeEnv()
        self.runner(env).execute(rp.STEPS, self.out, SUBS)
        calls = [a for a, _ in env.calls]
        by_playbook = {}
        for i, a in enumerate(calls):
            if a == IDLE:
                continue
            idle_before = i > 0 and calls[i - 1] == IDLE
            by_playbook.setdefault(os.path.basename(a[2]), []).append(idle_before)
        # Walk the steps in order, so lab_health (steps 1 and 20) is checked both times.
        seen = {}
        for s in rp.STEPS:
            n = seen.get(s.playbook, 0)
            seen[s.playbook] = n + 1
            self.assertEqual(by_playbook[s.playbook][n], s.idle, s.name)

    def test_idle_retry_then_stop(self):
        env = FakeEnv()
        env.idle_results = [1] * 6
        steps = [s for s in rp.STEPS if s.num in (10, 11, 12)]
        code = self.runner(env).execute(steps, self.out, SUBS)
        self.assertEqual(code, 3)
        self.assertEqual(env.sleeps, [300] * 5)
        self.assertEqual(env.step_calls(), [])
        rows = self.rows()
        self.assertEqual(rows[10][6], "STOPPED")
        self.assertEqual(rows[11][6], "SKIPPED")
        self.assertEqual(rows[12][6], "SKIPPED")

    def test_idle_fails_then_passes(self):
        env = FakeEnv()
        env.idle_results = [1, 1]
        steps = [s for s in rp.STEPS if s.num == 10]
        self.assertEqual(self.runner(env).execute(steps, self.out, SUBS), 0)
        self.assertEqual(env.sleeps[:2], [300, 300])
        self.assertEqual(len(env.step_calls()), 1)

    def test_idle_wait_recomputes_slot(self):
        # Step 1 is vet and idle, and starts at 10:31 in the :31 slot. Two failed checks and
        # their waits carry the clock to 10:41, where a 10-minute budget would cross 10:47.
        env = FakeEnv(now=at(10, 31))
        env.idle_results = [1, 1]
        steps = [s for s in rp.STEPS if s.num == 1]
        self.assertEqual(self.runner(env).execute(steps, self.out, SUBS), 0)
        idle_times = [t for a, t in env.calls if a == IDLE]
        self.assertEqual(idle_times, [at(10, 31, 0), at(10, 36, 1), at(10, 41, 2), at(10, 59, 0)])
        # The step waited for the next slot, and the idle check ran again right before it.
        step_time = [t for a, t in env.calls if a != IDLE][0]
        self.assertEqual(step_time, at(10, 59, 1))
        self.assertEqual(env.calls[-2][0], IDLE)
        self.assertEqual(env.sleeps[-1], (at(10, 59) - at(10, 41, 3)).total_seconds())


class TestRunner(RunnerCase):
    def test_read_failure_continues(self):
        env = FakeEnv()
        env.step_rc["telemetry_proxy_checks.yml"] = 2
        steps = [s for s in rp.STEPS if s.num in (3, 4)]
        code = self.runner(env).execute(steps, self.out, SUBS)
        self.assertEqual(code, 1)
        self.assertEqual(len(env.step_calls()), 2)
        self.assertEqual(self.rows()[3][6], "FAIL")
        self.assertEqual(self.rows()[4][6], "PASS")

    def test_write_failure_stops_run(self):
        env = FakeEnv()
        env.step_rc["nexus_checks.yml"] = 1
        steps = [s for s in rp.STEPS if s.num >= 15]
        code = self.runner(env).execute(steps, self.out, SUBS)
        self.assertEqual(code, 3)
        rows = self.rows()
        self.assertEqual(rows[16][6], "FAIL")
        for n in (17, 18, 19):
            self.assertEqual(rows[n][6], "SKIPPED", n)
        self.assertEqual(rows[20][6], "PASS")

    def test_step_20_runs_after_write_failure(self):
        env = FakeEnv()
        env.step_rc["intake_reach_checks.yml"] = 1
        code = self.runner(env).execute(rp.STEPS, self.out, SUBS)
        self.assertEqual(code, 3)
        played = [os.path.basename(a[2]) for a in env.step_calls()]
        self.assertEqual(played[-1], "lab_health.yml")
        self.assertNotIn("target_store_checks.yml", played[15:])
        self.assertEqual(self.rows()[20][6], "PASS")
        self.assertTrue(os.path.exists(os.path.join(self.out, "20-lab_health_end.txt")))

    def test_step_20_failure_after_write_failure_is_still_3(self):
        env = FakeEnv()
        env.step_rc["nexus_checks.yml"] = 1
        env.step_rc["lab_health.yml"] = 2
        code = self.runner(env).execute([s for s in rp.STEPS if s.num in (16, 20)], self.out, SUBS)
        self.assertEqual(code, 3)
        self.assertEqual(self.rows()[20][6], "FAIL")

    def test_all_pass_exit_0(self):
        env = FakeEnv()
        self.assertEqual(self.runner(env).execute(rp.STEPS, self.out, SUBS), 0)
        self.assertEqual({c[6] for c in self.rows().values()}, {"PASS"})

    def test_every_step_starts_in_an_allowed_window(self):
        env = FakeEnv(now=at(1, 20))
        self.runner(env).execute(rp.STEPS, self.out, SUBS)
        starts = {}
        for argv, t in env.calls:
            if argv != IDLE:
                starts[argv[2]] = t
        by_num = {s.num: s for s in rp.STEPS}
        for row in self.rows().values():
            s = by_num[int(row[0])]
            start = D.strptime(row[3], "%Y-%m-%d %H:%M")
            for i in range(s.budget):
                self.assertTrue(rp.allowed(start + datetime.timedelta(minutes=i), s.vet),
                                "%s at %s +%d" % (s.name, row[3], i))

    def test_overran_marked(self):
        env = FakeEnv()
        env.step_seconds["telemetry_proxy_checks.yml"] = 9 * 60
        steps = [s for s in rp.STEPS if s.num == 3]
        code = self.runner(env).execute(steps, self.out, SUBS)
        self.assertEqual(code, 0)
        self.assertEqual(self.rows()[3][6], "OVERRAN")

    def test_a_failed_step_that_overran_is_fail(self):
        env = FakeEnv()
        env.step_seconds["telemetry_proxy_checks.yml"] = 9 * 60
        env.step_rc["telemetry_proxy_checks.yml"] = 2
        self.runner(env).execute([s for s in rp.STEPS if s.num == 3], self.out, SUBS)
        self.assertEqual(self.rows()[3][6], "FAIL")

    def test_step_file_header_and_body(self):
        env = FakeEnv()
        env.body = "PLAY [x]\nok\n"
        self.runner(env).execute([s for s in rp.STEPS if s.num == 9], self.out, SUBS)
        with open(os.path.join(self.out, "09-acquire_snapshot.txt")) as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "# step: 09 acquire_snapshot")
        self.assertTrue(lines[1].startswith("# command: lab/run-tools.sh ansible-playbook "
                                            "lab/playbooks/acquire_snapshot_checks.yml"))
        self.assertTrue(lines[2].startswith("# start: 2026-12-01T10:31:00Z"))
        self.assertTrue(lines[3].startswith("# end: 2026-12-01T10:32:00Z"))
        self.assertEqual(lines[4], "# rc: 0")
        self.assertIn("PLAY [x]", lines)
        self.assertFalse(os.path.exists(os.path.join(self.out, "09-acquire_snapshot.txt.part")))

    def test_ansi_stripped(self):
        self.assertEqual(rp.strip_ansi("\x1b[0;32mok\x1b[0m: [h]\x1b[1;31m!\x1b[0m"), "ok: [h]!")
        self.assertEqual(rp.strip_ansi("a\x1b]0;title\x07b"), "ab")
        self.assertEqual(rp.strip_ansi("plain"), "plain")
        env = FakeEnv()
        env.body = "\x1b[0;31mFAILED\x1b[0m\n"
        self.runner(env).execute([s for s in rp.STEPS if s.num == 9], self.out, SUBS)
        with open(os.path.join(self.out, "09-acquire_snapshot.txt")) as f:
            text = f.read()
        self.assertIn("FAILED", text)
        self.assertNotIn("\x1b", text)

    def test_summary_table(self):
        env = FakeEnv()
        env.step_rc["telemetry_proxy_checks.yml"] = 4
        env.step_seconds["media_job_checks.yml"] = 90
        self.runner(env).execute([s for s in rp.STEPS if s.num in (3, 4)], self.out, SUBS)
        lines = self.summary().splitlines()
        self.assertIn("| # | Step | Kind | Start (UTC) | Minutes | rc | Result |", lines)
        self.assertIn("| 03 | telemetry_proxy | read | 2026-12-01 10:31 | 1.0 | 4 | FAIL |", lines)
        self.assertIn("| 04 | media_job | read | 2026-12-01 10:32 | 1.5 | 0 | PASS |", lines)

    def test_stopped_step_gets_a_file(self):
        env = FakeEnv()
        env.idle_results = [1] * 6
        self.runner(env).execute([s for s in rp.STEPS if s.num == 10], self.out, SUBS)
        with open(os.path.join(self.out, "10-import_station.txt")) as f:
            self.assertIn("# note: stopped:", f.read())


    def test_start_inside_a_minute_keeps_a_spare_minute(self):
        # 10:39:30 with an 8-minute budget would end at 10:47:30, in the :47 quiet window.
        env = FakeEnv(now=at(10, 39, 30))
        steps = [s for s in rp.STEPS if s.num == 3]
        self.assertEqual(self.runner(env).execute(steps, self.out, SUBS), 0)
        step_time = [t for a, t in env.calls if a != IDLE][0]
        self.assertEqual(step_time, at(10, 59, 0))

    def test_start_on_a_whole_minute_still_uses_the_slot(self):
        env = FakeEnv(now=at(10, 31))
        steps = [s for s in rp.STEPS if s.num == 3]
        self.runner(env).execute(steps, self.out, SUBS)
        self.assertEqual([t for a, t in env.calls if a != IDLE][0], at(10, 31))

    def test_start_just_after_a_slept_to_minute_does_not_loop(self):
        # A real sleep lands a little past the minute. That must not push the start on.
        env = FakeEnv(now=at(10, 20))
        orig = env.sleep

        def late_sleep(seconds):
            orig(seconds + 0.2)
        steps = [s for s in rp.STEPS if s.num == 3]
        rp.Runner(env.clock, late_sleep, env.run, log=lambda t: None).execute(steps, self.out, SUBS)
        self.assertEqual(len(env.step_calls()), 1)

    def test_budget_that_only_just_fits_the_slot_still_runs(self):
        env = FakeEnv(now=at(10, 20))
        tight = rp.Step(3, "tight", "x.yml", (), "read", True, False, 18)
        rp.Runner(env.clock, env.sleep, env.run, log=lambda t: None).execute([tight], self.out, SUBS)
        self.assertEqual([t for a, t in env.calls if a != IDLE][0], at(10, 59))


class TestRealRun(unittest.TestCase):
    def test_stdin_is_closed_for_the_child(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        out = os.path.join(d, "o.txt")
        code = "import sys; print(repr(sys.stdin.read()))"
        rc = rp.real_run([sys.executable, "-c", code], out)
        self.assertEqual(rc, 0)
        with open(out) as f:
            self.assertEqual(f.read().strip(), "''")

    def test_stdin_argument_is_devnull(self):
        seen = {}
        orig = rp.subprocess.run

        def fake(argv, **kw):
            seen.update(kw)
            return type("R", (), {"returncode": 0})()
        rp.subprocess.run = fake
        try:
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d, True)
            rp.real_run(["x"], os.path.join(d, "o"))
        finally:
            rp.subprocess.run = orig
        self.assertEqual(seen["stdin"], rp.subprocess.DEVNULL)


class TestMain(RunnerCase):
    def go(self, env, vars_data, *extra):
        buf = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            code = rp.main(["--vars", _vars_file(vars_data), "--out", self.out] + list(extra),
                           clock=env.clock, sleep=env.sleep, run=env.run, out=buf)
        return code, buf.getvalue()

    GOOD = {"vet_drops": ["drop-a", "drop-b"], "records_drop": "drop-r", "snapshot_pipeline": 243}

    def test_vars_substituted(self):
        env = FakeEnv()
        code, _ = self.go(env, self.GOOD, "--only", "6")
        self.assertEqual(code, 0)
        argv = env.step_calls()[0]
        self.assertEqual(argv[-1], '{"vet_drops": ["drop-a", "drop-b"]}')
        env2 = FakeEnv()
        self.go(env2, self.GOOD, "--only", "7")
        self.assertIn("records_drop=drop-r", env2.step_calls()[0])
        env3 = FakeEnv()
        self.go(env3, self.GOOD, "--only", "9")
        self.assertIn("snapshot_pipeline=243", env3.step_calls()[0])
        for argv in env.step_calls() + env2.step_calls() + env3.step_calls():
            self.assertFalse(any("{" in a and "vet_drops" not in a for a in argv), argv)

    def test_no_placeholder_left_in_any_command(self):
        for s in rp.STEPS:
            argv = rp.build_argv(s, SUBS)
            for a in argv:
                for key in rp.PLACEHOLDERS:
                    self.assertNotIn("{" + key + "}", a)

    def test_command_shape(self):
        argv = rp.build_argv(rp.STEPS[1], SUBS)
        self.assertEqual(argv, ["lab/run-tools.sh", "ansible-playbook",
                                "lab/playbooks/enclave_checks.yml", "--skip-tags", "route"])

    def test_missing_var_exit_2(self):
        for bad in ({"vet_drops": ["a"], "records_drop": "r"},
                    {"vet_drops": ["a"], "snapshot_pipeline": 1},
                    {"records_drop": "r", "snapshot_pipeline": 1},
                    {"vet_drops": [], "records_drop": "r", "snapshot_pipeline": 1},
                    {"vet_drops": ["a"], "records_drop": "", "snapshot_pipeline": 1},
                    "not json", "[1]"):
            env = FakeEnv()
            code, _ = self.go(env, bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(env.calls, [])

    def test_unreadable_vars_exit_2(self):
        env = FakeEnv()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = rp.main(["--vars", os.path.join(self.out, "nope.json"), "--out", self.out],
                           clock=env.clock, sleep=env.sleep, run=env.run, out=io.StringIO())
        self.assertEqual(code, 2)
        self.assertIn("cannot read vars file", err.getvalue())

    def test_unknown_step_exit_2(self):
        code, _ = self.go(FakeEnv(), self.GOOD, "--only", "99")
        self.assertEqual(code, 2)

    def test_from_runs_the_tail(self):
        env = FakeEnv()
        code, _ = self.go(env, self.GOOD, "--from", "19")
        self.assertEqual(code, 0)
        self.assertEqual([os.path.basename(a[2]) for a in env.step_calls()],
                         ["pilot_podman_checks.yml", "lab_health.yml"])

    def test_dry_run_runs_nothing(self):
        env = FakeEnv()
        code, text = self.go(env, self.GOOD, "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(env.calls, [])
        self.assertEqual(env.sleeps, [])
        self.assertFalse(os.path.exists(os.path.join(self.out, "SUMMARY.md")))
        self.assertIn("01 lab_health  start 2026-12-01T10:31:00Z", text)
        self.assertIn("lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml", text)
        self.assertIn("20 lab_health_end", text)
        self.assertIn("drop-a", text)

    def test_dry_run_starts_are_in_allowed_windows(self):
        env = FakeEnv(now=at(1, 0))
        planned = rp.Runner(env.clock, env.sleep, env.run, log=lambda t: None).plan(
            rp.STEPS, SUBS)
        for s, start, _ in planned:
            for i in range(s.budget):
                self.assertTrue(rp.allowed(start + datetime.timedelta(minutes=i), s.vet), s.name)


if __name__ == "__main__":
    unittest.main()
