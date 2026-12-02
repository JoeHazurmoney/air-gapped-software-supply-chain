"""Name each bundle and keep builds out of the busy windows (story P1-F6-S2).

A bundle is named `<target>-<yyyy.mm>-<n>`. `n` counts up inside the month and is never reused, even
if an earlier bundle was deleted. So we read the highest `n` from both places a name can live: the
build records on the `builds` branch, and the folders on disk (a failed build leaves `<name>.partial`).

The shared lab is busy at some hours: the hourly vetting job and the nightly jobs (backups, Nexus cleanup and
compaction). `in_busy_window` says when a build must not start, so it stays clear of them.
Both functions are pure. They take the time as an argument and touch no tools or network.
"""
import re
from datetime import datetime, timedelta, timezone

# A build is expected to take 15 to 30 minutes, so it must end before the next window opens.
LOOKAHEAD = timedelta(minutes=30)

# Windows in minutes since midnight UTC, both ends included: :45-:59 every hour, and 01:40-02:20.
_WINDOWS = [(h * 60 + 45, h * 60 + 59) for h in range(24)] + [(1 * 60 + 40, 2 * 60 + 20)]


def _utc(now):
    """Return `now` in UTC. A time with no zone is refused, because it could be any zone."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(timezone.utc)


def bundle_name(target, now, records, folders):
    """Return the next free `<target>-<yyyy.mm>-<n>`.

    `now` must be timezone-aware. Another zone is converted to UTC for the year and month; a naive
    time raises ValueError. `records` are `<name>.json` file names, `folders` are `<name>` and
    `<name>.partial`. A name counts only if it matches in full, so `target-ab-...` never counts
    for `target-a`.
    """
    month = _utc(now).strftime("%Y.%m")
    pattern = re.compile(re.escape(target) + "-" + re.escape(month) + r"-([0-9]+)(?:\.json|\.partial)?")
    highest = 0
    for name in list(records) + list(folders):
        m = pattern.fullmatch(name)
        if m:
            highest = max(highest, int(m.group(1)))
    return "%s-%s-%d" % (target, month, highest + 1)


def in_busy_window(now):
    """True when `now` is inside a busy window, or a window opens within 30 minutes.

    `now` must be timezone-aware. Another zone is converted to UTC; a naive time raises ValueError.
    The check runs on whole minutes, so 03:14:59 counts as 03:14.
    """
    t = _utc(now)
    minute = t.hour * 60 + t.minute
    reach = LOOKAHEAD.seconds // 60
    return any(start - reach <= minute <= end for start, end in _WINDOWS)
