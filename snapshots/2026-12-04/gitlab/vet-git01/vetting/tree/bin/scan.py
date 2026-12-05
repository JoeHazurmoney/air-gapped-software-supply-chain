"""One drop's malware scan pass, as one `malware-scan` check per item (story P1-F4-S2).

`Scanning` lives for one run. It picks the ClamAV database once per feed drop and keeps the staged
copy. `scan_drop` stages every item of a drop, groups the staged files into batches of about
`BATCH_BYTES`, runs `ClamScan.scan` on each batch and deletes the batch's files before the next.
`item_check` turns what came back for one item into its check. The order of precedence is:
a detection, a crash, a limit, an unreadable file, then nothing scanned. Only an item whose every
staged file was `ok`, with no flag raised, is `passed`; anything unknown is `NOT_SCANNED`.
Story P1-F1-S9 adds scan exceptions. A hit the item's catalog entry lists is waived only if a second
`--allmatch` scan of that file finds nothing else. The entry comes from the item's passed
`catalog-match` check, never from the DMZ's label. The re-scan runs before the staged file is deleted.
A fault (`NoScanDb`, `NoMemory`, `ToolError`) is never turned into a verdict here. It propagates.
Python 3.12, standard library only.
"""
import os
import re
import unicodedata
from contextlib import closing

from clamscan import ClamScan
from scan_db import stage
from stage import Stager
from tools import ToolError
from verdict import FAILED, NOT_CHECKABLE, PASSED, Check

BATCH_BYTES = 2 * 1024 ** 3  # staged bytes per clamscan run; bounds the disk a drop needs
LABEL_MAX = 200  # a label can hold names the DMZ chose, so it is cut before it is shown
CHECK = "malware-scan"
REASON_MIN = 20  # the catalog schema's minimum; a shorter reason would make the vetting record invalid
SIGNATURE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,127}")  # the catalog schema's rule for a signature name
TEMP_DIR = "clamtmp"  # under the staging root, so the job's cleanup removes it


def clean_label(text):
    """Control characters become spaces, and the text is cut to LABEL_MAX characters with `…`."""
    text = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in str(text))
    if len(text) > LABEL_MAX:
        text = text[:LABEL_MAX - 1] + "…"
    return text


def _more(n):
    return " (+%d more)" % n if n > 0 else ""


def _file_size(path, sizes):
    if sizes is not None and path in sizes:
        return sizes[path]
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def exceptions_for(item_path, results, entries):
    """-> {signature: reason}: the scan exceptions that apply to one item. It never raises.

    Only the item's passed `catalog-match` check counts. Its `match["entry"]` names the catalog
    entry, and that entry's `scan_exceptions` are read. A missing or failed match, an unknown entry
    or a malformed list adds nothing, and so does a list item without a valid signature and reason.
    A match made by file name alone adds nothing either: no bytes were pinned, so nothing was proved.
    `results` is {item path: [Check]}, as S1's group checks leave it.
    """
    if not isinstance(results, dict) or not isinstance(entries, dict):
        return {}
    checks = results.get(item_path)
    if not isinstance(checks, (list, tuple)):
        return {}
    match = next((c.match for c in checks
                  if getattr(c, "name", None) == "catalog-match" and getattr(c, "result", None) == PASSED
                  and isinstance(getattr(c, "match", None), dict)), None)
    if match and match.get("by") == "file-name":
        return {}
    entry_id = match.get("entry") if match else None
    entry = entries.get(entry_id) if isinstance(entry_id, str) else None
    listed = entry.get("scan_exceptions") if isinstance(entry, dict) else None
    if not isinstance(listed, list):
        return {}
    out = {}
    for item in listed:
        if not isinstance(item, dict):
            continue
        signature, reason = item.get("signature"), item.get("reason")
        if (isinstance(signature, str) and SIGNATURE.fullmatch(signature)
                and isinstance(reason, str) and len(reason) >= REASON_MIN and reason.strip()):
            out[signature] = reason
    return out


def _uniq(items):
    """The items in order, each once."""
    return list(dict.fromkeys(items))


def item_check(results, flags, engine, db, sizes=None, exceptions=None, rescans=None):
    """-> the item's `malware-scan` Check.

    `results` is [(Staged, Result)] for the item. `flags` holds "not_scanned" and "unreadable"
    from the stager. `sizes` maps a staged path to its bytes; a path not in it is measured on disk.
    `exceptions` is {signature: reason} for the item (see `exceptions_for`). `rescans` is {staged
    path: [Result]}, the `--allmatch` re-scan of each file whose hit was listed. `--allmatch` can
    print one match twice, so what a re-scan found is read as a set of (signature, file).
    """
    exceptions = exceptions or {}
    rescans = rescans or {}
    # The re-scan lines of this item's files, each line once.
    again, seen_lines = [], set()
    for s, _ in results:
        for r in rescans.get(s.path, ()):
            if (id(s), r.kind, r.name) not in seen_lines:
                seen_lines.add((id(s), r.kind, r.name))
                again.append((s, r))
    every = list(results) + again

    hits, seen = [], set()  # (signature, Staged) of every `found`, each once
    for s, r in every:
        if r.kind == "found" and (r.name, s.path, s.label) not in seen:
            seen.add((r.name, s.path, s.label))
            hits.append((r.name, s))
    unlisted = [(n, s) for n, s in hits if n not in exceptions]
    if unlisted:
        n, s = unlisted[0]
        return Check(CHECK, FAILED, "MALWARE_FOUND", "ClamAV found %s in %s%s"
                     % (clean_label(n), clean_label(s.label), _more(len(unlisted) - 1)))

    # A listed hit is waived only after a re-scan. Without one, the file is not checked.
    skipped = ["ClamAV found %s in %s, a known false positive, but the second scan did not run"
               % (clean_label(r.name), clean_label(s.label))
               for s, r in results if r.kind == "found" and not rescans.get(s.path)]
    if skipped:
        return _bad("NOT_SCANNED", _uniq(skipped))

    crashed = _uniq("ClamAV crashed or timed out on %s" % clean_label(s.label)
                    for s, r in every if r.kind == "crashed")
    if crashed:
        return _bad("SCAN_CRASHED", crashed)

    limits = _uniq("a size or scan limit was hit in %s" % clean_label(s.label)
                   for s, r in every if r.kind == "limit" or s.over_cap)
    if limits:
        return _bad("SCAN_LIMIT", limits)

    unreadable = []
    for s, r in every:
        label = clean_label(s.label)
        if r.kind == "encrypted":
            unreadable.append("%s is encrypted, so ClamAV could not open it" % label)
        elif r.kind == "error":
            unreadable.append("ClamAV could not read %s: %s" % (label, clean_label(r.name)))
        elif s.unpack_failed:
            unreadable.append("%s could not be unpacked, so the raw file was scanned" % label)
    unreadable = _uniq(unreadable)
    if "unreadable" in flags:
        unreadable.append("an archive in this item could not be read")
    if unreadable:
        return _bad("SCAN_UNREADABLE", unreadable)

    # Pass only when every file came back `ok` (or a waived hit) and no flag is set. A result kind
    # this code does not know is never a pass, so a new kind from clamscan.py cannot slip through.
    if "not_scanned" in flags or not results:
        return Check(CHECK, NOT_CHECKABLE, "NOT_SCANNED", "no content of this item could be scanned")
    odd = _uniq("ClamAV gave an answer this check does not know for %s" % clean_label(s.label)
                for s, r in every if r.kind not in ("ok", "found"))
    if odd:
        return _bad("NOT_SCANNED", odd)

    # The re-scan is the proof of what is in the file. If it does not repeat the hit the first scan
    # named, the two scans disagree, so neither can be trusted. That is never a pass.
    gone = _uniq("the second scan of %s did not repeat %s from the first" % (clean_label(s.label), clean_label(r.name))
                 for s, r in results if r.kind == "found"
                 and not any(r2.kind == "found" and r2.name == r.name for r2 in rescans.get(s.path, ())))
    if gone:
        return _bad("NOT_SCANNED", gone)

    daily = next((f for f in db.files if f.get("name") == "daily.cvd"), None)
    version = "daily %s" % daily["version"] if daily else "no daily.cvd"
    files = {(s.path, s.label): s for s, _ in results}  # a re-scan adds no file
    total = sum(_file_size(s.path, sizes) for s in files.values())
    detail = "ClamAV %s, %s: %d files, %d bytes, nothing found" % (engine, version, len(files), total)
    if not hits:
        return Check(CHECK, PASSED, None, detail)
    waived = [{"signature": n, "file": f, "reason": exceptions[n]}
              for n, f in sorted({(n, clean_label(s.label)) for n, s in hits})]
    names = sorted({w["signature"] for w in waived})
    return Check(CHECK, PASSED, None, "%s except waived: %s" % (detail, ", ".join(clean_label(n) for n in names)),
                 waived=waived)


def _bad(code, reasons):
    return Check(CHECK, NOT_CHECKABLE, code, "%s%s" % (reasons[0], _more(len(reasons) - 1)))


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Scanning:
    def __init__(self, nexus, tools, ledger, picker, root, min_mb, clamscan_factory=ClamScan,
                 stager_factory=Stager, entries=None, mem_wait_s=0):
        self.nexus, self.tools, self.ledger = nexus, tools, ledger
        self.entries = entries  # the catalog's entries; None means no scan exceptions at all
        self.picker, self.root, self.min_mb = picker, root, min_mb
        self._clamscan, self._stager = clamscan_factory, stager_factory
        self._dbs = {}  # feed drop -> ScanDb, staged once for the run
        # Seconds left, for the whole run, to wait for memory (P1-F4-S6). Each drop gets its own
        # ClamScan, so the budget is kept here: one job waits at most mem_wait_s in all.
        self._mem_wait_left = mem_wait_s
        self._engine = None

    @property
    def engine(self):
        """ClamAV's version, read from the tools once."""
        if self._engine is None:
            self._engine = next(t["version"] for t in self.tools.versions() if t["name"] == "clamscan")
        return self._engine

    def note_verdict(self, drop, verdict):
        self.picker.note_verdict(drop, verdict)

    def db_for(self, drop, dm, results):
        """The database for this drop. The feed drop's files are fetched once, then reused."""
        feed_drop, files = self.picker.pick(drop, dm, results)
        if feed_drop not in self._dbs:
            self._dbs[feed_drop] = stage(self.nexus, self.ledger, feed_drop, files, self.root)
        return self._dbs[feed_drop]

    def scan_drop(self, drop, dm, ctx, results):
        """-> ({item path: Check}, ScanDb). `results` is this run's S1 results, for the database pick."""
        db = self.db_for(drop, dm, results)
        os.makedirs(self.root, exist_ok=True)
        tempdir = os.path.join(self.root, TEMP_DIR)
        os.makedirs(tempdir, exist_ok=True)
        clam = self._clamscan(self.tools, db.dir, tempdir, self.min_mb, wait_s=self._mem_wait_left)
        stager = self._stager(ctx, self.root)
        # A file a re-vet skipped because it is promoted (#143) is context for the pick, not scanned again.
        items = sorted((i for i in dm.items if not getattr(i, "skipped", False)), key=lambda i: i.path)
        per_item = {i.path: [] for i in items}  # item path -> [(Staged, Result)]
        sizes = {}
        exceptions = {i.path: exceptions_for(i.path, results, self.entries) for i in items}
        rescans = {}  # staged path -> the --allmatch re-scan of a file whose hit is listed
        batch, batch_bytes = [], 0

        def flush():
            nonlocal batch, batch_bytes
            current = batch
            batch, batch_bytes = [], 0
            if not current:
                return
            try:
                found = clam.scan([s.path for s in current])
                for s in current:
                    if s.path not in found:
                        raise _missing(s)
                    per_item[s.item_path].append((s, found[s.path]))
                    r = found[s.path]
                    if r.kind == "found" and r.name in exceptions.get(s.item_path, {}):
                        rescans[s.path] = clam.scan_all(s.path)  # before the finally deletes the file
            finally:
                for s in current:
                    _remove(s.path)

        try:
            for item in items:
                with closing(stager.stage(item)) as staged:
                    for s in staged:
                        size = _file_size(s.path, None)
                        sizes[s.path] = size
                        if batch and batch_bytes + size > BATCH_BYTES:
                            flush()
                        batch.append(s)
                        batch_bytes += size
            flush()
        finally:
            for s in batch:  # a fault part way leaves the open batch behind
                _remove(s.path)
            # Even a drop that gave up on memory has used its share of the wait.
            self._mem_wait_left = max(0, self._mem_wait_left - getattr(clam, "waited", 0))

        checks = {}
        for item in items:
            flags = set()
            if any(i is item for i in stager.not_scanned):
                flags.add("not_scanned")
            if any(i is item for i in stager.unreadable):
                flags.add("unreadable")
            checks[item.path] = item_check(per_item[item.path], flags, self.engine, db, sizes,
                                           exceptions[item.path], rescans)
        return checks, db


def _missing(staged):
    return ToolError("clamscan gave no result for a staged file of %s" % clean_label(staged.item_path))
