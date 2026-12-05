"""The issue bot (story P1-F4-S7): one GitLab issue in the vetting project for each rejected item.

After a run's commits are pushed, `rejected_items` reads the verdict files of the last `VET_ISSUE_DAYS`
days from the `vetting` branch checkout, and `IssueBot.ensure` opens an issue for each rejected item
that has none. A drop dated after tomorrow (UTC) is skipped with a WARN line. An item's key, `vet-key:<drop>:<16 hex>`, is on its own line in the issue's description. One
listing of the project's `vetting-rejected` issues gives the keys that exist, closed issues included.
Because every run checks every drop in the window, an issue that failed to open is tried again on the
next run, and no state is kept.

A drop name and a code are checked patterns, so the title holds no text from the DMZ. The body holds
the rest inside fenced code blocks, which are longer than any backtick run in the text: GitLab runs
quick actions such as `/close` and pings `@names` in descriptions, and a code block stops both. Each
line in a block starts with a fixed label, so the text cannot make a `vet-key:` line of its own.

A fault is a log line, `ERROR ISSUE <drop> <why>`, and never an exception. The line names the status
code or the kind of failure and nothing else. The token goes only in the PRIVATE-TOKEN header and is never
in a log line or an exception text. The request follows no redirect, so the header cannot go to another host.
Python 3.12, standard library only. The GitLab client in lab/seed/intake/bin/gitlab_api.py has the same
shape, but this job cannot import it.
"""
import hashlib
import http.client
import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from drop_map import DROP
from scan import clean_label

ISSUE_LABEL = "vetting-rejected"
TIMEOUT = 60
PER_PAGE = 100
MAX_PAGES = 50
_KEY_LINE = re.compile(r"^(vet-key:drop-[0-9]{8}-[0-9]+(?:-[a-z]+)?:[0-9a-f]{16})[ \t]*$", re.MULTILINE)
_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")


class IssueError(Exception):
    """A fault talking to GitLab. The text never holds the token."""


def _digest(item_path):
    return hashlib.sha256(str(item_path).encode("utf-8", "surrogatepass")).hexdigest()


def issue_key(drop, item_path):
    """`vet-key:<drop>:<16 hex of sha256(item path)>`."""
    return "vet-key:%s:%s" % (drop, _digest(item_path)[:16])


def _hex8(item_path):
    return _digest(item_path)[:8]


def _code(code):
    """The item's code if it has the shape the checks use, else `UNKNOWN`: a title never holds other text."""
    return code if isinstance(code, str) and _CODE.fullmatch(code) else "UNKNOWN"


def issue_title(drop, code, item_path):
    return "Rejected: %s in %s (item %s)" % (_code(code), drop, _hex8(item_path))


def _fence(lines):
    """The lines in a code block whose fence is longer than any backtick run inside it."""
    longest = max([len(m) for line in lines for m in re.findall(r"`+", line)] or [0])
    bar = "`" * max(3, longest + 1)
    return "\n".join([bar] + lines + [bar])


def issue_body(drop, item, key):
    """The description: the drop, the code, each check's result, the item path, and the key on its own line.

    Everything that came from the DMZ or a tool is cleaned (`clean_label`) and kept inside a fence.
    """
    checks = item.get("checks") if isinstance(item.get("checks"), list) else []
    rows = []
    for c in checks:
        if isinstance(c, dict):
            rows.append(clean_label("check: %s %s %s: %s" % (c.get("name"), c.get("result"), c.get("code") or "-",
                                                             c.get("detail") or "")))
    detail = next((c.get("detail") for c in checks if isinstance(c, dict) and c.get("result") == "failed"
                   and c.get("code") == item.get("code")), None)
    parts = [
        "The vetting job rejected an item in drop `%s`." % drop,
        "Verdict code: `%s`" % _code(item.get("code")),
        "Detail:",
        _fence([clean_label("detail: %s" % (detail or "-"))]),
        "Checks:",
        _fence(rows or ["check: -"]),
        "Item:",
        _fence([clean_label("path: %s" % item.get("path"))]),
        "Fix the cause, then run the vetting pipeline again with `VET_AGAIN=%s`." % drop,
        "",
        key,
    ]
    return "\n".join(parts) + "\n"


def _drop_date(drop):
    try:
        return datetime.strptime(drop[5:13], "%Y%m%d").date()
    except ValueError:
        return None


def rejected_items(vetting_dir, today, days, future=None):
    """-> [(drop, item)]: every rejected item in the verdict files of the last `days` days, in name order.

    `vetting_dir` is the folder of `drop-*.json` verdict files in the vetting branch checkout. A drop is in
    the window when the date in its name is no earlier than `today` minus `days`, and no later than `today`
    plus one day. A later date is skipped: the list call in `ensure` only reaches issues made from one day
    before a drop's date, so it would never see the issue the bot just opened for that drop, and the bot would
    open another on every run until that date. The drop name comes from the DMZ, whose clock may be wrong.
    The item stays blocked; it just gets no issue. If `future` is a list, the name of each skipped drop that
    has a rejected item is added to it, once. An item is rejected when its `verdict` is `rejected`. A file
    that is not a verdict, or is not readable, is skipped: the job reads these files from a branch other
    jobs write.
    """
    today = today.date() if isinstance(today, datetime) else today
    cutoff = today - timedelta(days=days)
    latest = today + timedelta(days=1)
    out = []
    try:
        names = sorted(os.listdir(vetting_dir))
    except OSError:
        return out
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext != ".json" or not DROP.fullmatch(stem):
            continue
        when = _drop_date(stem)
        if when is None or when < cutoff:
            continue
        too_late = when > latest
        try:
            with open(os.path.join(vetting_dir, name), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        items = doc.get("items") if isinstance(doc, dict) else None
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("verdict") == "rejected" and isinstance(item.get("path"), str):
                if too_late:
                    if future is not None and stem not in future:
                        future.append(stem)
                    continue
                out.append((stem, item))
    return out


def future_lines(drops):
    """`WARN ISSUE <drop> future drop date, no issue` for each drop `rejected_items` skipped for its date."""
    return ["WARN ISSUE %s future drop date, no issue" % drop for drop in drops]


def plan_lines(items):
    """`PLAN ISSUE <drop> <hex8>` for each item: what a dry run would do. It calls nothing."""
    return ["PLAN ISSUE %s %s" % (drop, _hex8(item["path"])) for drop, item in items]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class IssueBot:
    def __init__(self, api, project, token, urlopen=None, cafile=None):
        """`api` is CI_API_V4_URL (it ends in /api/v4) and `project` is CI_PROJECT_ID.

        `urlopen(request, timeout=...)` is injected by the tests. By default, the bot uses an opener that
        follows no redirect and trusts `cafile` (the lab CA), as the job's other HTTPS calls do.
        """
        self._api = api.rstrip("/")
        self._project = "/projects/" + urllib.parse.quote(str(project), safe="")
        self._token = token
        if urlopen is None:
            ctx = ssl.create_default_context(cafile=cafile)
            urlopen = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx)).open
        self._urlopen = urlopen

    def _call(self, method, path, ok, body=None):
        """One request. Returns (decoded JSON, headers); the status must be in `ok`."""
        headers = {"PRIVATE-TOKEN": self._token, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self._api + path, data=data, headers=headers, method=method)
        try:
            resp = self._urlopen(req, timeout=TIMEOUT)
            try:
                status = getattr(resp, "status", None) or resp.getcode()
                raw = resp.read()
                hdrs = resp.headers
            finally:
                close = getattr(resp, "close", None)
                if close:
                    close()
        except urllib.error.HTTPError as err:
            code = err.code
            try:
                err.close()
            except Exception:  # nothing to close, or already closed
                pass
            raise IssueError("GitLab answered %d" % code) from None
        except (OSError, http.client.HTTPException) as err:
            raise IssueError("the request failed (%s)" % type(err).__name__) from None
        if status not in ok:
            raise IssueError("GitLab answered %d" % status)
        try:
            return json.loads(raw.decode("utf-8")), hdrs
        except ValueError:
            raise IssueError("unreadable answer (not JSON)") from None

    def existing_keys(self, since):
        """-> the set of `vet-key:` lines in the descriptions of the project's `vetting-rejected` issues.

        `since` is an ISO time: only issues created after it are listed, open or closed. It follows pages: with
        the `X-Next-Page` header, or, when the header is absent, until a page is short.
        """
        query = urllib.parse.urlencode({"labels": ISSUE_LABEL, "created_after": since, "state": "all",
                                        "per_page": PER_PAGE})
        keys = set()
        page = 1
        for _ in range(MAX_PAGES):
            got, hdrs = self._call("GET", "%s/issues?%s&page=%d" % (self._project, query, page), (200,))
            if not isinstance(got, list):
                raise IssueError("unreadable answer (not a list)")
            for issue in got:
                text = issue.get("description") if isinstance(issue, dict) else None
                if isinstance(text, str):
                    keys.update(_KEY_LINE.findall(text))
            nxt = hdrs.get("X-Next-Page") if hdrs is not None else None
            if nxt is None:
                more = len(got) >= PER_PAGE
                page += 1
            else:
                more = nxt.strip().isdigit()
                page = int(nxt) if more else page
            if not more:
                return keys
        raise IssueError("more than %d pages of issues" % MAX_PAGES)

    def ensure(self, items):
        """Open an issue for each (drop, item) that has none. -> log lines.

        Each issue opened is `ISSUE <drop> <hex8> opened #<iid>`, with `#?` when GitLab's answer has no number.
        A failed issue is `ERROR ISSUE <drop> <why>`, or `ERROR ISSUE - <why>` when the list call fails. Empty
        when there was nothing to open.

        With no items, nothing is called. One list call comes first. If it fails, nothing is opened, so a
        duplicate is not possible. A failed issue is an ERROR line, and the others are still tried.
        """
        if not items:
            return []
        # One day before the oldest drop's date, at UTC midnight: an issue made before midnight UTC of that
        # date (the job's clock, or a re-vet, may differ) must still be listed, or it would be opened twice.
        first = min(_drop_date(drop) or date(2000, 1, 2) for drop, _ in items)
        since = "%sT00:00:00Z" % (first - timedelta(days=1)).isoformat()
        try:
            have = self.existing_keys(since)
        except IssueError as err:
            return ["ERROR ISSUE - %s" % err]
        lines = []
        for drop, item in items:
            key = issue_key(drop, item["path"])
            if key in have:
                continue
            try:
                answer, _ = self._call("POST", self._project + "/issues", (201,), body={
                    "title": issue_title(drop, item.get("code"), item["path"]),
                    "description": issue_body(drop, item, key), "labels": ISSUE_LABEL})
            except IssueError as err:
                lines.append("ERROR ISSUE %s %s" % (drop, err))
                continue
            iid = answer.get("iid") if isinstance(answer, dict) else None
            if not isinstance(iid, int) or isinstance(iid, bool):
                iid = "?"
            lines.append("ISSUE %s %s opened #%s" % (drop, _hex8(item["path"]), iid))
            have.add(key)
        return lines
