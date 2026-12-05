#!/usr/bin/env python3
"""Run the lab's safe check playbooks in order, inside the allowed time windows, and record each result.

Run it from the lab copy's root on the PXE VM:
    python3 -I lab/tools/as_built/run_proof.py --vars proof-vars.json --out <dir> [--from NN] [--only NN] [--dry-run]

It uses the standard library only, and no syntax newer than Python 3.6, because it runs on the
VM's own python3. The steps and the left-out table come from the PC-F1-S2 design spec.

Exit codes: 0 every step PASS or OVERRAN; 1 some step FAIL; 2 bad vars or arguments;
3 stopped (the import station never went idle, or a write-and-clean step failed).
"""
import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
from collections import namedtuple

Step = namedtuple("Step", "num name playbook args kind vet idle budget")

# The spec's proof table, in order. Read-only steps come first, so a write-and-clean failure
# can't spoil them. `args` hold three placeholders that the vars file fills in.
STEPS = [
    Step(1, "lab_health", "lab_health.yml", (), "read", True, True, 10),
    Step(2, "enclave", "enclave_checks.yml", ("--skip-tags", "route"), "read", True, True, 10),
    Step(3, "telemetry_proxy", "telemetry_proxy_checks.yml", (), "read", True, False, 8),
    Step(4, "media_job", "media_job_checks.yml", (), "read", True, False, 8),
    Step(5, "promotion", "promotion_checks.yml", ("--tags", "setup,ocp"), "read", True, False, 12),
    Step(6, "vetting_match", "vetting_checks.yml",
         ("--tags", "setup,match", "-e", "{vet_drops_json}"), "read", True, False, 12),
    Step(7, "vetting_records", "vetting_checks.yml",
         ("--tags", "setup,records", "-e", "records_drop={records_drop}",
          "-e", "records_source=schedule"), "read", True, False, 10),
    Step(8, "catalog_import", "catalog_import_checks.yml", ("-e", "s5_pass=setup"),
         "read", True, False, 8),
    Step(9, "acquire_snapshot", "acquire_snapshot_checks.yml",
         ("-e", "snapshot_entry=almalinux-10-baseos-snapshot",
          "-e", "snapshot_pipeline={snapshot_pipeline}"), "read", False, False, 8),
    Step(10, "import_station", "import_station_checks.yml", ("--tags", "setup,record"),
         "read", False, True, 8),
    Step(11, "target_store_read", "target_store_checks.yml", ("--tags", "setup,telemetry,memory"),
         "read", False, True, 8),
    Step(12, "pilot_dnf", "pilot_dnf_checks.yml",
         ("--limit", "tgta-pilot01", "--tags", "repos,modules,after,runner"),
         "read", False, True, 10),
    Step(13, "pilot_bootc", "pilot_bootc_checks.yml",
         ("--limit", "tgta-pilot02", "--tags", "prep,vendor,upgraded"), "read", False, True, 8),
    Step(14, "ocp_load", "ocp_load_checks.yml", ("--tags", "setup,loaded"), "read", False, True, 8),
    Step(15, "ocp_load_pilot", "ocp_load_checks.yml",
         ("--tags", "pilot", "--limit", "tgta-pilot02"), "read", False, True, 8),
    Step(16, "nexus", "nexus_checks.yml", (), "write-clean", True, False, 14),
    Step(17, "intake_reach", "intake_reach_checks.yml", (), "write-clean", True, False, 10),
    Step(18, "target_store_write", "target_store_checks.yml", ("--tags", "access,reach"),
         "write-clean", True, True, 10),
    Step(19, "pilot_podman", "pilot_podman_checks.yml", ("--limit", "tgta-pilot02"),
         "write-clean", False, True, 10),
    Step(20, "lab_health_end", "lab_health.yml", (), "read", True, True, 10),
]

FINAL_STEP = "lab_health_end"

# The spec's "Left out" table. A playbook can be here and in STEPS when only some tags are left out;
# the reason then says which ones.
EXCLUDED = {
    "gitlab_checks.yml":
        "Leaves a closed MR, pipelines and test branches on both GitLabs. That would change S1's snapshot.",
    "manifest_checks.yml": "Opens test MRs and runs pipelines.",
    "acquire_runner_checks.yml":
        "Pushes test branches, runs pipelines, and changes branch protection for a while.",
    "acquire_oci_checks.yml": "Starts pipelines with large downloads, and must not cross 02:00.",
    "acquire_rpm_checks.yml": "Starts pipelines with large downloads, and must not cross 02:00.",
    "acquire_raw_checks.yml": "Starts pipelines with large downloads, and must not cross 02:00.",
    "acquire_ocp_checks.yml": "Starts pipelines with large downloads, and must not cross 02:00.",
    "acquire_drop_checks.yml": "Uploads drops, and must not cross 02:00.",
    "acquire_changed_checks.yml": "Opens MRs and adds drops and ledger entries.",
    "intake_drop_checks.yml": "Loads and deletes drops, and must not cross 02:00.",
    "catalog_import_checks.yml":
        "Partial: only the setup pass runs. The first, resend and older passes run pipelines and "
        "upload drops. The nightly pass only says whether the last nightly found anything new, "
        "which is not a fact about the build.",
    "vetting_checks.yml":
        "Partial: only the setup, match and records tags run. The tonight tag asserts the newest "
        "catalog commit, so it's stale now. The negative, malware, extra, negative-evidence, rerun "
        "and waiver tags run the job and leave records.",
    "promotion_checks.yml":
        "Partial: the separation tag is left out. It makes and revokes a token, leaving a revoked "
        "token, and tries PUTs on approved-raw.",
    "import_station_checks.yml":
        "Partial: the negative and rollback tags are left out. They leave 'refused' lines in the "
        "import journal.",
    "ocp_load_checks.yml": "Partial: the negative tag is left out. It leaves a journal line.",
    "enclave_checks.yml": "Partial: the route tag is left out. It adds a temporary route on acquire01.",
    "pilot_dnf_checks.yml":
        "Partial: the before tag is left out. It asserts the state before the patch, so it fails "
        "by design now.",
    "pilot_bootc_checks.yml":
        "Partial: only the prep, vendor and upgraded tags run. The other tags assert the state "
        "before the upgrade, so they fail by design now.",
    "gate1_trace.yml": "Not a check. P1-F8-S4 ran and recorded it on 2026-11-30.",
}

BANNED_TAGS = {"separation", "negative", "rollback", "tonight", "malware", "extra",
               "negative-evidence", "rerun", "waiver", "before", "route", "first", "resend",
               "older", "nightly"}

IDLE_ARGV = ["lab/run-tools.sh", "ansible-playbook", "lab/playbooks/import_idle.yml"]
IDLE_TRIES = 6
IDLE_WAIT_SECONDS = 300
PLACEHOLDERS = ("vet_drops_json", "records_drop", "snapshot_pipeline")

PASS, FAIL, OVERRAN, SKIPPED, STOPPED = "PASS", "FAIL", "OVERRAN", "SKIPPED", "STOPPED"

_MINUTE = datetime.timedelta(minutes=1)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def strip_ansi(text):
    """Remove colour and cursor codes, so the saved files read as plain text."""
    return _ANSI.sub("", text)


def allowed(minute_dt, vet):
    """True if a step may be running in this minute (UTC).

    No step runs from 01:40 to 02:34. The window is half open, so 02:35 is allowed.
    The vet hosts are also off limits at minutes 17 to 30 and 47 to 58 of every hour.
    """
    hm = minute_dt.hour * 60 + minute_dt.minute
    if 1 * 60 + 40 <= hm < 2 * 60 + 35:
        return False
    if vet and (17 <= minute_dt.minute <= 30 or 47 <= minute_dt.minute <= 58):
        return False
    return True


def _ceil_minute(dt):
    floor = dt.replace(second=0, microsecond=0)
    return floor if floor == dt else floor + _MINUTE


def next_start(now, step):
    """The first whole minute at or after `now` where every minute of the budget is allowed.

    The end of the range isn't part of it, so a budget may end on the first banned minute.
    Raises ValueError when no start fits within 24 hours.
    """
    start = _ceil_minute(now)
    for _ in range(24 * 60 + 1):
        if all(allowed(start + i * _MINUTE, step.vet) for i in range(step.budget)):
            return start
        start += _MINUTE
    raise ValueError("no start for step %02d within 24 hours" % step.num)


def build_argv(step, subs):
    argv = ["lab/run-tools.sh", "ansible-playbook", "lab/playbooks/" + step.playbook]
    for arg in step.args:
        for key in PLACEHOLDERS:
            arg = arg.replace("{" + key + "}", subs[key])
        argv.append(arg)
    return argv


def load_vars(path):
    """Read the vars file. Returns the placeholder values, or raises ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("cannot read vars file %s: %s" % (path, e))
    if not isinstance(data, dict):
        raise ValueError("vars file must hold a JSON object")
    drops = data.get("vet_drops")
    if (not isinstance(drops, list) or not drops
            or not all(isinstance(d, str) and d for d in drops)):
        raise ValueError("vet_drops must be a non-empty list of drop names")
    records = data.get("records_drop")
    if not isinstance(records, str) or not records:
        raise ValueError("records_drop must be a drop name")
    pipeline = data.get("snapshot_pipeline")
    if isinstance(pipeline, bool) or not isinstance(pipeline, (int, str)) or pipeline == "":
        raise ValueError("snapshot_pipeline must be a pipeline number")
    return {
        "vet_drops_json": json.dumps({"vet_drops": drops}),
        "records_drop": records,
        "snapshot_pipeline": str(pipeline),
    }


def real_run(argv, out_path):
    """Run argv with its output saved to out_path (or thrown away when out_path is None)."""
    target = out_path if out_path is not None else os.devnull
    with open(target, "wb") as f:
        try:
            # stdin is closed: run-tools.sh starts podman with -i, and the container must not read
            # whatever the caller (for example ssh) has on stdin.
            return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=f,
                                  stderr=subprocess.STDOUT).returncode
        except OSError as e:
            f.write(("cannot start %s: %s\n" % (argv[0], e)).encode("utf-8"))
            return 127


def _fmt_time(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _quote(argv):
    return " ".join(shlex.quote(a) for a in argv)


Row = namedtuple("Row", "step start minutes rc result")


class Runner:
    """Runs steps in order. The clock, sleep and run are passed in, so tests need no subprocess."""

    def __init__(self, clock, sleep, run, log=print):
        self.clock = clock
        self.sleep = sleep
        self.run = run
        self.log = log

    # -- planning ---------------------------------------------------------

    def plan(self, steps, subs):
        """Each step's planned start and command, if every step took its whole budget."""
        planned = []
        t = self.clock()
        for step in steps:
            argv = build_argv(step, subs)
            try:
                start = next_start(t, step)
            except ValueError:
                planned.append((step, None, argv))
                continue
            planned.append((step, start, argv))
            t = start + step.budget * _MINUTE
        return planned

    def dry_run(self, steps, subs):
        for step, start, argv in self.plan(steps, subs):
            guards = [g for g, on in (("vet", step.vet), ("idle", step.idle)) if on]
            self.log("%02d %s  start %s  [%s, budget %d min%s]" % (
                step.num, step.name, _fmt_time(start) if start else "never",
                step.kind, step.budget, ", " + ", ".join(guards) if guards else ""))
            self.log("   " + _quote(argv))
        return 0

    # -- waiting ----------------------------------------------------------

    def _idle_gate(self):
        """True once the import station is idle. Tries up to IDLE_TRIES times."""
        for attempt in range(IDLE_TRIES):
            if self.run(IDLE_ARGV, None) == 0:
                return True
            if attempt < IDLE_TRIES - 1:
                self.sleep(IDLE_WAIT_SECONDS)
        return False

    @staticmethod
    def _padded_start(here, step):
        """next_start with one spare minute, so a start inside the minute still ends in the window.

        Without it, a step begun at 10:39:30 with an 8-minute budget could end at 10:47:30, inside
        a quiet window. A start that is valid with the spare minute stays valid after the sleep
        lands a few milliseconds past the whole minute, so this cannot loop. A budget that only
        just fits a slot has no spare minute, so it falls back to the exact budget.
        """
        try:
            return next_start(here, step._replace(budget=step.budget + 1))
        except ValueError:
            return next_start(here, step)

    def _wait_for_start(self, step):
        """Sleep until the step may start. Returns False if the station never went idle.

        The idle check comes after the wait for the slot, and the slot is checked again after
        it, because a long idle wait can push the step into a quiet window.
        """
        idle_passed = False
        while True:
            now = self.clock()
            here = now.replace(second=0, microsecond=0)
            start = self._padded_start(here, step)
            if start > here:
                self.sleep((start - now).total_seconds())
                idle_passed = False
                continue
            if not step.idle or idle_passed:
                return True
            if not self._idle_gate():
                return False
            idle_passed = True

    # -- running ----------------------------------------------------------

    def _run_step(self, step, argv, out_dir):
        path = os.path.join(out_dir, "%02d-%s.txt" % (step.num, step.name))
        part = path + ".part"
        start = self.clock()
        rc = self.run(argv, part)
        end = self.clock()
        body = ""
        if os.path.exists(part):
            with open(part, encoding="utf-8", errors="replace") as f:
                body = strip_ansi(f.read())
            os.remove(part)
        self._write_step_file(path, step, argv, start, end, rc, body)
        minutes = (end - start).total_seconds() / 60.0
        if rc != 0:
            result = FAIL
        elif minutes > step.budget:
            result = OVERRAN
        else:
            result = PASS
        return Row(step, start, minutes, rc, result)

    def _write_step_file(self, path, step, argv, start, end, rc, body, note=None):
        lines = ["# step: %02d %s" % (step.num, step.name),
                 "# command: " + _quote(argv),
                 "# start: " + (_fmt_time(start) if start else "-"),
                 "# end: " + (_fmt_time(end) if end else "-"),
                 "# rc: %s" % rc]
        if note:
            lines.append("# note: " + note)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n\n" + body)

    def execute(self, steps, out_dir, subs):
        """Run the steps. Returns the exit code, and writes the step files and SUMMARY.md."""
        os.makedirs(out_dir, exist_ok=True)
        rows = []
        stop = None  # None, "idle" or "write"
        for step in steps:
            if stop == "idle" or (stop == "write" and step.name != FINAL_STEP):
                rows.append(Row(step, None, None, None, SKIPPED))
                continue
            argv = build_argv(step, subs)
            try:
                ready = self._wait_for_start(step)
                why = "the import station never went idle (%d tries)" % IDLE_TRIES
            except ValueError as e:
                ready, why = False, str(e)
            if not ready:
                path = os.path.join(out_dir, "%02d-%s.txt" % (step.num, step.name))
                self._write_step_file(path, step, argv, None, None, "-", "", note="stopped: " + why)
                rows.append(Row(step, None, None, None, STOPPED))
                stop = "idle"
                continue
            row = self._run_step(step, argv, out_dir)
            rows.append(row)
            if row.result == FAIL and step.kind == "write-clean":
                stop = "write"
            self._write_summary(out_dir, rows)
        self._write_summary(out_dir, rows)
        if stop:
            return 3
        return 1 if any(r.result == FAIL for r in rows) else 0

    def _write_summary(self, out_dir, rows):
        lines = ["# Proof run summary", "",
                 "| # | Step | Kind | Start (UTC) | Minutes | rc | Result |",
                 "|---|---|---|---|---|---|---|"]
        for r in rows:
            lines.append("| %02d | %s | %s | %s | %s | %s | %s |" % (
                r.step.num, r.step.name, r.step.kind,
                r.start.strftime("%Y-%m-%d %H:%M") if r.start else "-",
                "%.1f" % r.minutes if r.minutes is not None else "-",
                r.rc if r.rc is not None else "-", r.result))
        with open(os.path.join(out_dir, "SUMMARY.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")


def select_steps(only, from_num):
    if only is not None:
        return [s for s in STEPS if s.num == only]
    if from_num is not None:
        return [s for s in STEPS if s.num >= from_num]
    return list(STEPS)


def main(argv=None, clock=None, sleep=None, run=None, out=None):
    out = out or sys.stdout
    parser = argparse.ArgumentParser(description="Run the lab's safe check playbooks as proof.")
    parser.add_argument("--vars", required=True, help="JSON file: vet_drops, records_drop, snapshot_pipeline")
    parser.add_argument("--out", required=True, help="folder for the step files and SUMMARY.md")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--from", dest="from_num", type=int, help="start at this step number")
    group.add_argument("--only", type=int, help="run only this step number")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and run nothing")
    args = parser.parse_args(argv)

    numbers = {s.num for s in STEPS}
    for label, value in (("--from", args.from_num), ("--only", args.only)):
        if value is not None and value not in numbers:
            print("%s %s: no such step" % (label, value), file=sys.stderr)
            return 2
    try:
        subs = load_vars(args.vars)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    if clock is None:
        def clock():
            return datetime.datetime.now(datetime.timezone.utc)
    if sleep is None:
        import time
        sleep = time.sleep
    runner = Runner(clock, sleep, run or real_run, log=lambda text: print(text, file=out))
    steps = select_steps(args.only, args.from_num)
    if args.dry_run:
        return runner.dry_run(steps, subs)
    return runner.execute(steps, args.out, subs)


if __name__ == "__main__":
    sys.exit(main())
