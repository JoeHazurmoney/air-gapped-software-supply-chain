"""Write the bot's merge request title and description (story P1-F1-S8).

The description has one table row per changed entry: old and new version, the vetting result,
the decision, who approved it, and links. Held entries come next, then versions the catalog
carries that are not approved yet. Per-file detail goes last, in `<details>` blocks, so a cut
at the size limit takes the detail first.

Two kinds of text reach this module that the bot did not write: names from the catalog and the
index, and URLs from the job's variables. Both go into markdown that other people read, so:
- `escape()` runs on every value that goes into a table cell, a list or link text.
- A link is built here from `links` plus a path, or it is a URL that passes a strict check.
  The bot adds no other link. A URL that fails the check is left out, not shown as text.
  GitLab itself turns some plain text into links, such as `www.` addresses and `#123`. This
  module does not stop that.

No I/O. The caller gives it the result, main's lock, the link settings and the index.
"""
import re
from collections import Counter
from urllib.parse import quote

import approved_index
import lockfile

# GitLab refuses a description over 1 MB. This leaves room for the note and closing tags.
MAX_DESCRIPTION_BYTES = 900 * 1000
CUT_NOTE = "\n> This description was cut to fit GitLab's size limit. The lock file has the full list.\n"
MAX_TITLE = 250
MAX_LINKS = 3
MAX_LISTED = 50

_PROJECT = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
_BASE = re.compile(r"https?://[^\s/?#@\\]+")
_DROP = re.compile(r"drop-[0-9]{8}-[0-9]+(?:-(?:oci|rpm|raw|feed|ocp))?")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_HEX = re.compile(r"[0-9a-f]{7,64}")
_ESCAPED = "\\|`[]*_~!"
_RECORD_ERRORS = (approved_index.IndexProblem, KeyError, TypeError, AttributeError)


# ---- Text safety ----

def escape(value, markdown=True):
    """Make `value` safe in a table cell or link text: one line, no markup, no HTML.

    A name can come from a vendor's package, so it may hold anything. With `markdown=False`
    only the HTML is escaped, for text inside an HTML tag such as `<summary>`, where a
    backslash would show as a backslash.
    """
    out = []
    for ch in str(value):
        if ch in "\r\n\t":
            out.append(" ")
        elif ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == "@":
            out.append("&#64;")  # so a name can't mention a user
        elif markdown and ch in _ESCAPED:
            out.append("\\" + ch)
        elif ch.isprintable():
            out.append(ch)
    return "".join(out)


def _line(value):
    """Plain text on one line, for the title."""
    return " ".join("".join(ch for ch in str(value) if ch.isprintable() or ch.isspace()).split())


# ---- Links ----

def _base(links):
    base = links.get("gitlab_url")
    if not isinstance(base, str):
        return None
    base = base.rstrip("/")
    return base if _BASE.fullmatch(base) else None


def _project(links, key):
    project = links.get(key)
    return project if isinstance(project, str) and _PROJECT.fullmatch(project) else None


def _exact(url, base, project, tail):
    """True when `url` is exactly `base/project/-/tail/<digits>`."""
    if not isinstance(url, str) or not base or not url.startswith(base):
        return False
    return re.fullmatch("/%s/-/%s/[0-9]+" % (re.escape(project), tail), url[len(base):]) is not None


def trusted_promotion_url(url, gitlab_url):
    """True only for `<gitlab_url>/supply-chain/vetting/-/pipelines/<digits>`.

    G4's trigger passes `PROMOTED_FROM`, and anyone who can trigger can set it. So the bot uses
    it only when it is on the lab host and names a vetting pipeline: no query, no fragment, no
    extra path. The check keeps `gitlab_url` as a whole prefix, so a longer host name fails.
    """
    if not isinstance(gitlab_url, str) or not isinstance(url, str):
        return False
    base = gitlab_url.rstrip("/")
    return bool(_BASE.fullmatch(base)) and _exact(url, base, "supply-chain/vetting", "pipelines")


def _tree_link(links, project_key, ref, path):
    base, project = _base(links), _project(links, project_key)
    if not base or not project:
        return None
    return "%s/%s/-/tree/%s/%s" % (base, project, ref, quote(path, safe="/"))


def _drop_link(links, drop):
    if not isinstance(drop, str) or not _DROP.fullmatch(drop):
        return None
    return _tree_link(links, "bundles_project", "drops", "drops/%s/" % drop)


def _record_link(links, item):
    """The vetting record at the commit that wrote it, on `bundles` `vetting` (D6)."""
    base, project = _base(links), _project(links, "bundles_project")
    path, commit = item.vetting.get("record_path"), item.vetting.get("commit")
    if not base or not project or not isinstance(path, str) or not path:
        return None
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return None
    return "%s/%s/-/blob/%s/%s" % (base, project, commit, quote(path, safe="/"))


def _promotion_link(links, item):
    """The item's own pipeline, else the bridge's URL. Each must pass `trusted_promotion_url`.

    S1 writes the promote job's pipeline in the vetting project, so that is the project the check
    names. The item's `pipeline.url` is data from the index, so it gets the same check.
    """
    gitlab_url = links.get("gitlab_url")
    for url in ((item.pipeline or {}).get("url"), links.get("promotion_pipeline")):
        if trusted_promotion_url(url, gitlab_url):
            return url
    return None


def _import_link(links, drop):
    """The catalog import MR if the bot knows it, else the import record on the ledger."""
    base, project = _base(links), _project(links, "catalog_project")
    mr = (links.get("import_mrs") or {}).get(drop)
    if project and _exact(mr, base, project, "merge_requests"):
        return mr
    ledger = _project(links, "bundles_project")
    if not base or not ledger or not isinstance(drop, str) or not _DROP.fullmatch(drop):
        return None
    return "%s/%s/-/blob/drops/imports/%s.json" % (base, ledger, drop)


def _links_cell(label, urls):
    """Markdown links for one kind, at most MAX_LINKS of them."""
    urls = list(dict.fromkeys(u for u in urls if u))
    if not urls:
        return ""
    shown = ["[%s](%s)" % (label if len(urls) == 1 else "%s %d" % (label, n), url)
             for n, url in enumerate(urls[:MAX_LINKS], 1)]
    if len(urls) > MAX_LINKS:
        shown.append("%s +%d more" % (label, len(urls) - MAX_LINKS))
    return " ".join(shown)


# ---- Reading items ----

def _lock_items(entry):
    """[(name, version, sha256)] for everything an entry locks."""
    out = []
    for f in (entry or {}).get("files") or []:
        out.append((f.get("name"), f.get("version"), f.get("sha256")))
    for m in (entry or {}).get("metadata") or []:
        out.append((m.get("name"), m.get("type"), m.get("sha256")))
    for i in (entry or {}).get("images") or []:
        digest = str(i.get("digest") or "")
        out.append((i.get("ref"), i.get("version"), digest.split(":", 1)[-1]))
    for a in ((entry or {}).get("ocp") or {}).get("archives") or []:
        out.append(("archive %s" % str(a.get("sha256"))[:12], None, a.get("sha256")))
    return out


def _version(entry):
    if entry is None:
        return "new"
    if entry.get("mode") == "pinned":
        return str(entry.get("pinned"))
    return "channel"


def _verdict(index, item):
    if item is None:
        return "not in the index"
    try:
        record = index.record(item)
    except _RECORD_ERRORS:
        return "record unreadable"
    verdict, code = record.get("verdict") or "unknown", record.get("code")
    return "%s (%s)" % (verdict, code) if code else str(verdict)


def _decision(item):
    return str((item.decision or {}).get("result") or "unknown")


def _approver(item):
    """Who approved. An `auto` decision was the policy, and no person is named."""
    who = (item.approval or {}).get("approved_by")
    if _decision(item) == "auto" or (isinstance(who, dict) and "policy" in who):
        commit = who.get("policy") if isinstance(who, dict) else None
        return "policy (%s)" % commit[:7] if isinstance(commit, str) and _HEX.fullmatch(commit) else "policy"
    if isinstance(who, dict) and isinstance(who.get("login"), str) and who["login"]:
        return who["login"]
    return "unknown"


def _summary(values):
    """One value as it is; several as `a (2), b (1)`."""
    counts = Counter(values)
    if len(counts) == 1:
        return next(iter(counts))
    return ", ".join("%s (%d)" % (v, n) for v, n in sorted(counts.items()))


# ---- The description ----

class _Change:
    """One changed entry and the items that are new in it."""

    def __init__(self, cid, old, new, items):
        self.cid, self.old, self.new, self.items = cid, old, new, items  # items: [(name, version, Item|None)]


def _changes(result, main_lock, index):
    main = {e["catalog"]: e for e in (main_lock or {}).get("entries") or []}
    now = {e["catalog"]: e for e in result.lock.get("entries") or []}
    held = set(result.held)
    out = []
    for cid in lockfile.changed_entries(main_lock, result.lock):
        if cid in held or cid in result.errors:
            continue
        old_entry, new_entry = main.get(cid), now.get(cid)
        before = {sha for _, _, sha in _lock_items(old_entry)}
        locked = _lock_items(new_entry)
        fresh = [t for t in locked if t[2] not in before] or locked
        items = [(name, version, index.by_sha256(sha)) for name, version, sha in fresh]
        out.append(_Change(cid, _version(old_entry), "removed" if new_entry is None else _version(new_entry), items))
    return out


def _row(change, links, index):
    items = [it for _, _, it in change.items if it is not None]
    drops = [(it.vetting or {}).get("drop") for it in items]
    cells = [
        escape(change.cid), escape(change.old), escape(change.new),
        escape(_summary([_verdict(index, it) for _, _, it in change.items]) if change.items else "-"),
        escape(_summary([_decision(it) for it in items]) if items else "-"),
        escape(_summary([_approver(it) for it in items]) if items else "-"),
    ]
    link_cell = " ".join(part for part in (
        _links_cell("drop", [_drop_link(links, d) for d in drops]),
        _links_cell("record", [u for u in (_record_link(links, it) for it in items) if u][:1]),
        _links_cell("promotion", [_promotion_link(links, it) for it in items]),
        _links_cell("import", [_import_link(links, d) for d in drops])) if part)
    if len(items) > 1:
        link_cell += " (first record; all are in the detail below)"
    return "| " + " | ".join(cells + [link_cell or "-"]) + " |"


def _detail(change, links, index):
    lines = ["<details>", "<summary>%s: %d file(s) in detail</summary>" % (escape(change.cid, markdown=False), len(change.items)),
             "", "| File | Version | Vetting | Decision | Record |", "| --- | --- | --- | --- | --- |"]
    for name, version, item in change.items:
        link = _record_link(links, item) if item is not None else None
        lines.append("| %s | %s | %s | %s | %s |" % (
            escape(name), escape(version if version is not None else "-"), escape(_verdict(index, item)),
            escape(_decision(item) if item is not None else "-"), "[record](%s)" % link if link else "-"))
    lines += ["", "</details>"]
    return lines


def _listing(values):
    shown = [escape(v) for v in values[:MAX_LISTED]]
    if len(values) > MAX_LISTED:
        shown.append("and %d more" % (len(values) - MAX_LISTED))
    return shown


def describe(target, result, main_lock, links, index):
    """The MR description for one target, as markdown, cut to MAX_DESCRIPTION_BYTES."""
    changes = _changes(result, main_lock, index)
    lines = ["Lock update for **%s**, written by the manifest bot." % escape(target),
             "Check the vetting result and the decision of each row before you merge.", ""]
    if changes:
        lines += ["### Changed entries", "",
                  "| Entry | Old | New | Vetting | Decision | Approver | Links |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        lines += [_row(c, links, index) for c in changes]
        lines.append("")
    held = {e["catalog"]: e for e in result.lock.get("entries") or []}
    if result.held:
        lines += ["### Held entries", "", "These keep main's lock entry. Each waits for content that is not approved yet.", ""]
        for cid in result.held:
            waiting = list((held.get(cid) or {}).get("waiting") or [])
            lines.append("- **%s** waits for: %s" % (escape(cid), ", ".join(_listing(waiting)) or "nothing named"))
        lines.append("")
    if result.newer:
        lines += ["### Newer in the catalog, not approved yet", ""]
        for cid, versions in result.newer.items():
            lines.append("- **%s**: %s" % (escape(cid), ", ".join(_listing(list(versions)))))
        lines.append("")
    if not (changes or result.held or result.newer):
        lines += ["The lock has no change.", ""]
    for change in changes:
        if change.items:
            lines += _detail(change, links, index) + [""]
    return _cut("\n".join(lines).rstrip("\n") + "\n", MAX_DESCRIPTION_BYTES)


def _cut(text, limit):
    """Keep whole lines up to `limit` bytes of UTF-8, then add the note.

    The limit counts bytes, because GitLab does. A cut can fall inside a `<details>` block, so
    the closing tags are added to keep the rest of the page from turning into detail text.
    """
    if len(text.encode("utf-8")) <= limit:
        return text
    closer = "</details>\n"
    kept, size, open_blocks = [], 0, 0
    for line in text.splitlines(keepends=True):
        opened = open_blocks + line.count("<details>") - line.count("</details>")
        need = size + len(line.encode("utf-8")) + opened * len(closer) + len(CUT_NOTE.encode("utf-8"))
        if need > limit:
            break
        kept.append(line)
        size += len(line.encode("utf-8"))
        open_blocks = opened
    return "".join(kept) + closer * open_blocks + CUT_NOTE


# ---- The title ----

def title(target, pin_moves):
    """`target-a: lock update (gitlab-runner-rpm 19.6.1 → 19.7.0)`. The title becomes the squash commit."""
    head = "%s: lock update" % _line(target)
    moves = ["%s %s → %s" % (_line(cid), _line(old), _line(new)) for cid, (old, new) in pin_moves.items()]
    if not moves:
        return head
    shown = []
    for n, move in enumerate(moves):
        rest = len(moves) - n - 1
        candidate = ", ".join(shown + [move])
        suffix = ", +%d more" % rest if rest else ""
        if shown and len("%s (%s%s)" % (head, candidate, suffix)) > MAX_TITLE:
            break
        shown.append(move)
    left = len(moves) - len(shown)
    return "%s (%s%s)" % (head, ", ".join(shown), ", +%d more" % left if left else "")
