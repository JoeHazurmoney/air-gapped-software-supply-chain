"""Compare versions the way rpm does, and read plain tag versions.

The release bot has to pick the newest RPM and the newest upstream tag. Sorting them as text gets
1.10 before 1.9, and a hand-made rule drifts from what dnf would do. So rpmvercmp follows rpm's own
C code (rpmio/rpmvercmp.c) step by step.
"""
import re
from functools import cmp_to_key

# rpm tests letters and digits in the C locale. Python's str.isdigit() also accepts other scripts,
# which would make us disagree with rpm.
_DIGITS = "0123456789"
_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ALNUM = _DIGITS + _LETTERS
_TAG = re.compile(r"[0-9]+(?:\.[0-9]+)*\Z")


def _sign(x, y):
    return (x > y) - (x < y)


def rpmvercmp(a, b):
    """Return -1, 0 or 1 as a is older than, equal to, or newer than b."""
    if a == b:
        return 0
    i = j = 0
    na, nb = len(a), len(b)
    while i < na or j < nb:
        # Skip separators. "~" and "^" are not separators; they carry meaning.
        while i < na and a[i] not in _ALNUM and a[i] not in "~^":
            i += 1
        while j < nb and b[j] not in _ALNUM and b[j] not in "~^":
            j += 1

        # "~" sorts before everything, even the end of the string (1.0~rc1 < 1.0).
        ta = i < na and a[i] == "~"
        tb = j < nb and b[j] == "~"
        if ta or tb:
            if not ta:
                return 1
            if not tb:
                return -1
            i += 1
            j += 1
            continue

        # "^" sorts after the end of the string, but before any other segment.
        ca = i < na and a[i] == "^"
        cb = j < nb and b[j] == "^"
        if ca or cb:
            if i >= na:
                return -1
            if j >= nb:
                return 1
            if not ca:
                return 1
            if not cb:
                return -1
            i += 1
            j += 1
            continue

        if i >= na or j >= nb:
            break

        # Take one run of digits or one run of letters from each side. The run type comes from a.
        si, sj = i, j
        if a[i] in _DIGITS:
            isnum = True
            while i < na and a[i] in _DIGITS:
                i += 1
            while j < nb and b[j] in _DIGITS:
                j += 1
        else:
            isnum = False
            while i < na and a[i] in _LETTERS:
                i += 1
            while j < nb and b[j] in _LETTERS:
                j += 1
        seg_a, seg_b = a[si:i], b[sj:j]

        # The runs differ in kind, so b's run is empty. A number beats letters.
        if not seg_b:
            return 1 if isnum else -1

        if isnum:
            seg_a, seg_b = seg_a.lstrip("0"), seg_b.lstrip("0")
            if len(seg_a) != len(seg_b):
                return _sign(len(seg_a), len(seg_b))
        if seg_a != seg_b:
            return _sign(seg_a, seg_b)

    if i >= na and j >= nb:
        return 0
    # Whoever still has text left is newer.
    return 1 if i < na else -1


def evr_cmp(a, b):
    """Compare (epoch, version, release) triples. An empty or missing epoch counts as "0"."""
    ea, eb = a[0] or "0", b[0] or "0"
    for x, y in ((ea, eb), (a[1], b[1]), (a[2], b[2])):
        c = rpmvercmp(x, y)
        if c:
            return c
    return 0


def version_key(text):
    """Turn a tag such as "v19.6.1" into (19, 6, 1), or None if it isn't plain dotted numbers.

    Tags like "19.6.1-1" or "1.0-rc1" return None so the bot skips them and never picks a
    pre-release as the newest.
    """
    if text.startswith("v"):
        text = text[1:]
    if not _TAG.match(text):
        return None
    return tuple(int(part) for part in text.split("."))


def newest(versions, cmp):
    """Return the newest item by cmp(a, b). On a tie the first one wins."""
    if not versions:
        raise ValueError("no versions to compare")
    return max(versions, key=cmp_to_key(cmp))
