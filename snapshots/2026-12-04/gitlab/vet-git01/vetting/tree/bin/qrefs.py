"""Does another drop still need a quarantine copy? (story P1-F5-S1, #142.)

The intake stores a file once for each hash, even when several drops carry it. After the promotion
job moves a file, it deletes the quarantine copy. It must not do that while a drop that is loaded
but not yet vetted lists the same copy: that drop would fail vetting with a missing file. This
module answers the question. It reads nothing itself. The job hands it the ledger, the set of
drops that have a verdict, and a function that reads one drop's `index.json`.
Python 3.12, standard library only.
"""
import re

# The drop names the vetting job vets. `-catalog` drops are not here on purpose (see needed_by).
_DROP = re.compile(r"drop-([0-9]{8})-([0-9]+)(?:-(?:oci|rpm|raw|feed|ocp))?")
# A file target is a quarantine-raw path. An image target is <product id>@sha256:<hex>. The product id
# pattern is the catalog's (catalog-entry.schema.json) and has no "/", so no path can look like an image.
_FILE = re.compile(r"sha256/[0-9a-f]{64}/[^/]+")
_IMAGE = re.compile(r"[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]@(sha256:[0-9a-f]{64})")


def _order(name):
    """Sort key: date, then the drop's number as a number, so drop 10 comes after drop 9."""
    m = _DROP.fullmatch(name)
    return (m.group(1), int(m.group(2)), name)


def _lists(index, target):
    """True when this drop's index.json names the target. `target` is already one of the two shapes.

    A file target is a quarantine-raw path, as `index["files"]` holds it. An image target is
    `<product id>@sha256:<hex>`. The index names an image platform by digest only (the product id
    is in the drop's records), so the digest decides. If another product held the same digest,
    the copy is kept too. That keeps a copy too long, and never deletes one that is needed.
    """
    if not isinstance(index, dict):
        return False
    image = _IMAGE.fullmatch(target)
    if image:
        images = index.get("images")
        if not isinstance(images, dict):
            return False
        return any(isinstance(i, dict) and i.get("digest") == image.group(1)
                   for platforms in images.values() if isinstance(platforms, list) for i in platforms)
    files = index.get("files")
    return isinstance(files, dict) and target in files.values()


def needed_by(target, this_drop, ledger, verdicts, read_index):
    """The first unvetted drop that lists `target`, or None.

    - Unvetted means `ledger[drop]["status"] == "loaded"` and the drop has no verdict in `verdicts`.
    - `-catalog` drops are skipped. They hold a git bundle, never get a verdict, and would
      keep a copy forever.
    - `this_drop` never counts: its own promotion is the one asking.
    - Drops are tried in date and number order, so the answer is the same on every run.
    - The target must be a quarantine-raw path (`sha256/<hex>/<name>`) or `<product id>@sha256:<hex>`. The two
      shapes can't overlap, because a product id has no "/". Anything else is a ValueError, never None,
      so a bad target can't look like "nobody needs it". It is checked before anything is read.
    - `read_index(drop)` gives that drop's parsed `index.json`. A fault in it passes through,
      so a copy is never deleted on a guess.
    """
    if not isinstance(target, str) or not (_FILE.fullmatch(target) or _IMAGE.fullmatch(target)):
        raise ValueError("the target is neither a quarantine-raw path nor <product id>@sha256:<hex>")
    names = [n for n, rec in ledger.items()
             if n != this_drop and n not in verdicts and isinstance(rec, dict) and rec.get("status") == "loaded"
             and _DROP.fullmatch(n)]
    for name in sorted(names, key=_order):
        if _lists(read_index(name), target):
            return name
    return None
