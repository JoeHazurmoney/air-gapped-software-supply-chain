"""The catalog entries, read from a checkout of vet-git01's `catalog` branch (story P1-F4-S1).

Every vetting check is against these entries: a DMZ record says where to look, never
whether something is good. A broken file raises CatalogError, a fault: the job writes no
verdict, because a half-read catalog could turn `rejected` into `passed`. Python 3.12,
standard library plus PyYAML.
"""
import os
import re
import stat

import yaml

DEFAULT_PLATFORMS = ["linux/amd64"]
# Bounds for a catalog tree somebody else wrote (the pending import branch). The real catalog is
# 20 files of a few KB, so these are far above any honest change and far below what could hurt the job.
MAX_FILE_BYTES = 1024 * 1024
MAX_FILES = 5000
# YAML parsing keeps about 25 times the file size in memory; 8 MiB stays far under the job's 1,700 MB cap.
MAX_TOTAL_BYTES = 8 * 1024 * 1024
_DIGEST = re.compile(r"@(sha256:[0-9a-f]{64})$")


class CatalogError(Exception):
    """An entry file is unreadable, has no id, or repeats another entry's id."""


def check_size(entries_dir, max_file=None, max_files=None, max_total=None):
    """Refuse an entries folder that is too big to parse safely, before any file is read.

    Looks at sizes with lstat only. Too many files, one file over `max_file` bytes, or all the
    entry files together over `max_total` bytes is a CatalogError, so a hostile branch cannot
    exhaust the job's memory or time. An entry file that is not a regular file is refused too.
    """
    max_file = MAX_FILE_BYTES if max_file is None else max_file
    max_files = MAX_FILES if max_files is None else max_files
    max_total = MAX_TOTAL_BYTES if max_total is None else max_total
    names = os.listdir(entries_dir)
    if len(names) > max_files:
        raise CatalogError("the entries folder has %d files; the limit is %d" % (len(names), max_files))
    total = 0
    for name in names:
        if not name.endswith((".yaml", ".yml")):
            continue
        st = os.lstat(os.path.join(entries_dir, name))
        if not stat.S_ISREG(st.st_mode):
            raise CatalogError("%s: not a regular file" % name)
        if st.st_size > max_file:
            raise CatalogError("%s: %d bytes; the limit for one entry is %d" % (name, st.st_size, max_file))
        total += st.st_size
    if total > max_total:
        raise CatalogError("the entry files hold %d bytes in all; the limit is %d" % (total, max_total))


def load(entries_dir):
    """Entry id to entry. Files with only comments (commented-out entries) are skipped."""
    out = {}
    where = {}
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        try:
            with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
                entry = yaml.safe_load(f)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            raise CatalogError("%s: cannot read (%s)" % (name, type(e).__name__))
        if entry is None:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
            raise CatalogError("%s: not an entry with an id" % name)
        if entry["id"] in out:
            raise CatalogError("%s: id %s is also in %s" % (name, entry["id"], where[entry["id"]]))
        out[entry["id"]] = entry
        where[entry["id"]] = name
    return out


def image_pins(entry):
    """The `sha256:<hex>` digest of each `source.images` reference, in order."""
    refs = ((entry.get("source") or {}).get("images")) or []
    pins = []
    for ref in refs:
        m = _DIGEST.search(str(ref))
        if m:
            pins.append(m.group(1))
    return pins


def platforms(entry):
    return list((entry.get("source") or {}).get("platforms") or DEFAULT_PLATFORMS)
