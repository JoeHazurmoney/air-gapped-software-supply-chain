"""Run ClamAV over a list of files and read what it says (story P1-F4-S2).

`ClamScan.scan` checks free memory before every run, so a low-memory machine stops with a fault
and not a wrong verdict. With a wait budget (`wait_s`), it first waits for memory to come back.
A run that crashes or hangs is split in half, to find the file at fault.
A file that crashes the scanner on its own is "crashed".
A run the kernel killed for lack of memory is the fault `NoMemory`, never a split and never
"crashed": the OOM kill counters are read before and after every run, and a rise means memory
ran out, not that a file is hostile.
`ClamScan.scan_all` runs one file again with `--allmatch`, so every signature that matches is
named, not only the first. A reviewed scan exception needs that to be sure nothing else matched.
Everything clamscan cannot say clearly is a ToolError (a fault): the job writes nothing for the
drop and the next run tries again.
Python 3.12, standard library only.
"""
import os
import tempfile
import time
from dataclasses import dataclass

from tools import ToolError, ToolTimeout

# Seconds per clamscan run. A file that takes over 10 minutes is a loud limit (--max-scantime), so
# a run that goes on for 30 minutes is hung. A hang is split in half and each half runs again, so
# the timeouts add up. At 30 minutes a few levels of splitting fit the job's 3 hours; 2 hours would not.
SCAN_TIMEOUT = 1800

# ClamAV 1.4.6 cannot scan a file over 2 GiB - 1, and it warns on every run at a larger limit.
# A file over this limit gets a loud Heuristics.Limits.Exceeded.MaxFileSize FOUND line.
SIZE_LIMIT = "2047M"

# How often a scan that is short of memory looks again, in seconds.
MEM_POLL = 30

# --max-scantime is in milliseconds: 10 minutes per file. Over it is a loud
# Heuristics.Limits.Exceeded.MaxScanTime line, which becomes SCAN_LIMIT.
# The three html/script limits are raised to the top, so ClamAV does not stop looking silently.
# --pcre-max-filesize stays at ClamAV's default of 100 MB: raising it needs about the whole
# file in memory (1.5 GB file: 2.4 GB measured). PCRE subsignatures skip a bigger file. A known gap.
FLAGS = (
    "--stdout", "--no-summary",
    "--max-files=1000000", "--max-recursion=17", "--max-scantime=600000",
    "--max-htmlnormalize=2047M", "--max-htmlnotags=2047M", "--max-scriptnormalize=2047M",
    "--alert-exceeds-max=yes", "--alert-encrypted=yes",
)

# Text clamscan prints when its database cannot load. No file is to blame, so a run that prints
# one of these is a fault and is never split.
_LOAD_FAILURES = ("cl_load", "cli_loaddb", "No supported database files", "Malformed database")


class NoMemory(ToolError):
    """There is too little free memory to run clamscan safely. A fault: the next run tries again."""


@dataclass
class Result:
    kind: str  # "ok", "found", "limit", "encrypted", "error", "crashed"
    name: str | None  # the signature name, or the error text; None for ok and crashed
    allmatch: bool = False  # True when it came from a --allmatch re-scan


def _split_line(line, known):
    """One result line -> (path, rest). `rest` is what follows `<path>: `. Paths may hold ': '."""
    best = None
    start = 0
    while True:
        i = line.find(": ", start)
        if i < 0:
            break
        if line[:i] in known:
            best = (line[:i], line[i + 2:])
        start = i + 1
    return best


def _kind_of(rest):
    """`OK`, `Empty file`, `<sig> FOUND` or `<text> ERROR` -> a Result, or None when it is none of these."""
    if rest == "OK" or rest == "Empty file":  # clamscan says "Empty file" for a zero-byte file
        return Result("ok", None)
    if rest.endswith(" FOUND"):
        sig = rest[:-len(" FOUND")]
        if sig.startswith("Heuristics.Limits.Exceeded"):
            return Result("limit", sig)
        if sig.startswith("Heuristics.Encrypted"):
            return Result("encrypted", sig)
        return Result("found", sig)
    if rest.endswith(" ERROR"):
        return Result("error", rest[:-len(" ERROR")])
    return None


def parse_clamscan(rc, stdout, paths):
    """clamscan --stdout output -> {path: Result}, one entry for every path given.

    Exit codes 0 (clean), 1 (found) and 2 (some error) are normal. A path with no line, a line
    for a path not given, a line in none of the three forms, or any other exit code is a ToolError.
    """
    if rc not in (0, 1, 2):
        raise ToolError("clamscan exited %d" % rc)
    known = set(paths)
    out = {}
    for line in stdout.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        split = _split_line(line, known)
        result = _kind_of(split[1]) if split else None
        if result is None:
            raise ToolError("clamscan printed a line no parser knows: %s" % line[:200])
        out[split[0]] = result
    for p in paths:
        if p not in out:
            raise ToolError("clamscan printed no result line for %s" % p)
    return out


def parse_clamscan_all(rc, stdout, path):
    """clamscan --allmatch --stdout output for one file -> [Result], every line for `path`, in order.

    The line forms and the errors are those of `parse_clamscan`. No line for `path` is a ToolError.
    Each Result has allmatch=True.
    """
    if rc not in (0, 1, 2):
        raise ToolError("clamscan exited %d" % rc)
    known = {path}
    out = []
    for line in stdout.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        split = _split_line(line, known)
        result = _kind_of(split[1]) if split else None
        if result is None:
            raise ToolError("clamscan printed a line no parser knows: %s" % line[:200])
        result.allmatch = True
        out.append(result)
    if not out:
        raise ToolError("clamscan printed no result line for %s" % path)
    return out


def _is_result_line(line):
    return ": " in line and line.endswith((": OK", ": Empty file", " FOUND", " ERROR"))


def _has_result_line(stdout):
    return any(_is_result_line(l) for l in stdout.decode("utf-8", "replace").splitlines())


def _load_failure(stdout, stderr):
    """The first of clamscan's own error lines that says the database would not load, or None.

    Only stderr lines and stdout lines that are not result lines count, and only when they start
    with `LibClamAV Error:` or `ERROR:`. A file named like an error text must not fault the run.
    """
    lines = stderr.decode("utf-8", "replace").splitlines()
    lines += [l for l in stdout.decode("utf-8", "replace").splitlines() if not _is_result_line(l)]
    for line in lines:
        if line.startswith(("LibClamAV Error:", "ERROR:")) and any(t in line for t in _LOAD_FAILURES):
            return line
    return None


def _kb(text, key):
    """The number on a `key: N kB` line of /proc/meminfo, or None."""
    for line in text.splitlines():
        name, sep, rest = line.partition(":")
        if sep and name == key:
            parts = rest.split()
            if parts and parts[0].isdigit():
                return int(parts[0])
    return None


def _read(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _counter(text, key):
    """The number on a `<key> N` line, or None."""
    for line in (text or "").splitlines():
        name, _, val = line.partition(" ")
        if name == key and val.strip().isdigit():
            return int(val)
    return None


def oom_kills(vmstat="/proc/vmstat", cgroup="/sys/fs/cgroup"):
    """The kernel's OOM kill counters -> (cgroup's, host's). None for one that cannot be read.

    The cgroup's is `oom_kill` in memory.events; the host's is `oom_kill` in /proc/vmstat.
    """
    return (_counter(_read(os.path.join(cgroup, "memory.events")), "oom_kill"),
            _counter(_read(vmstat), "oom_kill"))


def _oom_rose(before, after):
    """True when either counter went up. A counter that was unreadable at either end means "can't tell"."""
    return any(b is not None and a is not None and a > b for b, a in zip(before, after))


def memory_room_mb(meminfo="/proc/meminfo", cgroup="/sys/fs/cgroup"):
    """Memory the scan can use, in whole MB: the smaller of MemAvailable and the cgroup's room.

    The cgroup's room is memory.max minus what is in use. Page cache can be reclaimed, so it
    does not count as in use: room = memory.max - (memory.current - file), with `file` from
    memory.stat. With no memory.stat, or no `file` line, memory.current counts as it is.
    A memory.max of `max`, or a missing cgroup file, means no cap.
    """
    text = _read(meminfo)
    avail_kb = _kb(text, "MemAvailable") if text is not None else None
    if avail_kb is None:
        raise ToolError("cannot read MemAvailable from %s" % meminfo)
    room = avail_kb // 1024
    cap = (_read(os.path.join(cgroup, "memory.max")) or "").strip()
    cur = (_read(os.path.join(cgroup, "memory.current")) or "").strip()
    if cap.isdigit() and cur.isdigit():
        used = int(cur)
        for line in (_read(os.path.join(cgroup, "memory.stat")) or "").splitlines():
            key, _, val = line.partition(" ")
            if key == "file" and val.strip().isdigit():
                used -= min(used, int(val))
                break
        room = min(room, max(0, int(cap) - used) // 1048576)
    return room


class ClamScan:
    def __init__(self, tools, db_dir, tempdir, min_mb, room=memory_room_mb, limits=None, oom=oom_kills,
                 wait_s=0, sleep=time.sleep, clock=time.monotonic, say=print):
        """`limits` replaces the size-limit flags ({"max-filesize": "1K", ...}); tests only.

        `oom` returns the OOM kill counters (see oom_kills); it is read before and after each run.
        `wait_s` is how long in all this scanner waits for memory before it gives up with NoMemory.
        The default 0 gives up at once. `sleep`, `clock` and `say` are replaced in tests.
        """
        self.tools, self.db_dir, self.tempdir = tools, db_dir, tempdir
        self.min_mb, self.room, self.oom = min_mb, room, oom
        self.limits = {"max-filesize": SIZE_LIMIT, "max-scansize": SIZE_LIMIT}
        self.limits.update(limits or {})
        self.wait_s, self._sleep, self._clock, self._say = wait_s, sleep, clock, say
        self.waited = 0.0  # seconds spent waiting for memory, over every run of this scanner
        self._told = False

    def scan(self, paths):
        """-> {path: Result} for every path. Raises NoMemory, or ToolError when clamscan is unusable."""
        paths = list(paths)
        for p in paths:
            if "\n" in p:
                raise ToolError("a path with a newline cannot go in a file list")
        out = {}
        self._scan(paths, out)
        return out

    def scan_all(self, path):
        """One run on one file with `--allmatch` -> [Result], one per match, in the order clamscan says.

        Same flags as `scan`. Checks memory first. A crash, a hang or an exit 2 with no result
        lines gives [Result("crashed", None, allmatch=True)]. Raises NoMemory, or ToolError when
        clamscan is unusable or the database will not load.
        """
        if "\n" in path:
            raise ToolError("a path with a newline cannot go in a file list")
        res = self._run([path], extra=("--allmatch",),
                        parse=lambda rc, stdout, paths: parse_clamscan_all(rc, stdout, paths[0]))
        return [Result("crashed", None, allmatch=True)] if res is None else res

    def _scan(self, paths, out):
        if not paths:
            return
        res = self._run(paths)
        if res is not None:
            out.update(res)
        elif len(paths) == 1:
            out[paths[0]] = Result("crashed", None)
        else:
            mid = len(paths) // 2
            self._scan(paths[:mid], out)
            self._scan(paths[mid:], out)

    def _check_oom(self, before):
        """A kill for lack of memory is a fault of this host, so it is never split and never "crashed"."""
        if _oom_rose(before, self.oom()):
            raise NoMemory("clamscan was killed for lack of memory (the kernel's OOM kill counter rose "
                           "during the run); the next run tries again")

    def _wait_for_room(self):
        """Return when there is room for a run. While short, look again every MEM_POLL seconds.

        A catalog merge can start vetting while a bundle build or the release bot runs on the same
        host, and together they can need more than it has. Memory usually comes back within minutes,
        so a short wait saves the drop a trip to the next hourly run. The budget is shared by every
        run of this scanner. When it is spent, raise NoMemory: the next run tries again.
        """
        room = self.room()
        while room < self.min_mb:
            left = self.wait_s - self.waited
            if left <= 0:
                raise NoMemory("need %d MB, %d MB available" % (self.min_mb, room))
            if not self._told:
                self._told = True
                self._say("WAIT memory need %d MB, %d MB available" % (self.min_mb, room))
            start = self._clock()
            self._sleep(min(MEM_POLL, left))
            # A sleep can run long, so count the time that really passed.
            self.waited += max(self._clock() - start, 0)
            room = self.room()

    def _run(self, paths, extra=(), parse=parse_clamscan):
        """One clamscan run -> what `parse(rc, stdout, paths)` returns, or None when it crashed, hung
        or died with no result. `extra` is added to the flags."""
        self._wait_for_room()
        fd, flist = tempfile.mkstemp(prefix="files-", suffix=".list", dir=self.tempdir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("".join(p + "\n" for p in paths))
            argv = ["clamscan", *FLAGS, *extra,
                    "--max-filesize=" + self.limits["max-filesize"],
                    "--max-scansize=" + self.limits["max-scansize"],
                    "--tempdir=" + self.tempdir, "--database=" + self.db_dir,
                    "--file-list=" + flist]
            before = self.oom()
            try:
                rc, stdout, stderr = self.tools.run(argv, timeout=SCAN_TIMEOUT)
            except ToolTimeout:
                self._check_oom(before)
                return None  # a hang: split it. Any other ToolError (cannot start) is a fault.
        finally:
            os.unlink(flist)
        self._check_oom(before)
        # No file is to blame when the database will not load, so do not split.
        failure = _load_failure(stdout, stderr)
        if failure:
            raise ToolError("clamscan could not load its database: %s" % failure.strip()[:300])
        if rc < 0 or (rc == 2 and not _has_result_line(stdout)):
            return None
        return parse(rc, stdout, paths)
