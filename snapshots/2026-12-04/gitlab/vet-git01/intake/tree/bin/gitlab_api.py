"""A small GitLab REST client for the catalog import (story P1-F1-S5).

It opens, finds, comments on and closes merge requests on one project. Every fault
(5xx, an unexpected status, a socket error, bad JSON) raises GitLabError, naming the
method and path, never the token. The token goes only in the PRIVATE-TOKEN header.
`api_url` is CI_API_V4_URL, which already ends in /api/v4. Python 3.12, standard library only.
"""
import http.client
import json
import ssl
import urllib.parse

TIMEOUT = 60
PER_PAGE = 100
MAX_PAGES = 20


class GitLabError(Exception):
    """A fault talking to GitLab."""


class GitLab:
    def __init__(self, api_url, project, token, cafile, connect=None):
        parts = urllib.parse.urlsplit(api_url)
        self.host = parts.hostname
        self.port = parts.port or (443 if parts.scheme == "https" else 80)
        self.prefix = parts.path.rstrip("/")
        self._project = "/projects/" + urllib.parse.quote(project, safe="")
        self._token = token
        if connect is None:
            ctx = ssl.create_default_context(cafile=cafile)

            def connect(h, p):
                return http.client.HTTPSConnection(h, p, context=ctx, timeout=TIMEOUT)
        self._connect = connect

    def _call(self, method, path, ok, body=None):
        """One request. Returns the decoded JSON answer; the status must be in `ok`."""
        target = self.prefix + path
        headers = {"PRIVATE-TOKEN": self._token, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn = None
        status = None
        try:
            conn = self._connect(self.host, self.port)
            conn.request(method, target, body=data, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            raw = resp.read()
        except (OSError, http.client.HTTPException) as err:
            raise GitLabError("%s %s: the request failed (%s)"
                              % (method, target, type(err).__name__)) from None
        finally:
            if conn is not None:
                conn.close()
        if status not in ok:
            raise GitLabError("%s %s: GitLab answered %d" % (method, target, status))
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise GitLabError("%s %s: unreadable answer (not JSON)" % (method, target))

    def me(self):
        out = self._call("GET", "/user", (200,))
        try:
            return int(out["id"])
        except (KeyError, TypeError, ValueError):
            raise GitLabError("GET %s/user: unreadable answer" % self.prefix)

    def _list(self, path):
        out = self._call("GET", path, (200,))
        if not isinstance(out, list):
            raise GitLabError("GET %s%s: unreadable answer (not a list)" % (self.prefix, path))
        return out

    def find_open_mr(self, source_branch):
        q = urllib.parse.urlencode({"state": "opened", "source_branch": source_branch})
        found = self._list("%s/merge_requests?%s" % (self._project, q))
        return found[0] if found else None

    def open_mrs(self, author_id):
        """Every open MR by the author. It follows pages until a short one, so none is missed."""
        q = "state=opened&author_id=%d&per_page=%d" % (int(author_id), PER_PAGE)
        out = []
        for page in range(1, MAX_PAGES + 1):
            more = "" if page == 1 else "&page=%d" % page
            got = self._list("%s/merge_requests?%s%s" % (self._project, q, more))
            out.extend(got)
            if len(got) < PER_PAGE:
                return out
        raise GitLabError("GET %s%s/merge_requests: more than %d open MRs"
                          % (self.prefix, self._project, PER_PAGE * MAX_PAGES))

    def create_mr(self, source_branch, title, description):
        path = self._project + "/merge_requests"
        out = self._call("POST", path, (201,), body={
            "source_branch": source_branch, "target_branch": "main", "title": title,
            "description": description, "remove_source_branch": True, "squash": False})
        try:
            return {"iid": int(out["iid"]), "web_url": str(out["web_url"])}
        except (KeyError, TypeError, ValueError):
            raise GitLabError("POST %s%s: unreadable answer" % (self.prefix, path))

    def note(self, iid, body):
        self._call("POST", "%s/merge_requests/%d/notes" % (self._project, int(iid)),
                   (201,), body={"body": body})

    def close(self, iid):
        self._call("PUT", "%s/merge_requests/%d" % (self._project, int(iid)),
                   (200,), body={"state_event": "close"})
