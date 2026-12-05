"""A small read-only Nexus client for the manifest bot (story P1-F1-S8).

Copied from lab/seed/vetting/bin/nexus.py at commit 565645a (story P1-F4-S1). The release job
cannot import the vetting folder. A later fix to the shared parts should be made in both files.
Added here: `find_sha256`, with its `_pages` and `_q` helpers, copied from `Writer.find_by_sha256`
and `Writer._pages` in lab/seed/vetting/bin/approved.py at commit 445ac10. That file is not
imported or copied whole, because `Writer` can write and this job must never write to Nexus.

Changed for P1-F6-S2: `download` takes an optional `hasher`. The sink calls `hasher.update(block)` for each
block it writes, so the bundle build can hash a file as it streams to disk and never reads it twice.

Only `get`, `download`, `head`, `size` and `find_sha256` exist. There is no `put` and no
`delete`. Every fault (5xx, an unexpected status, a socket error) raises NexusError. The message
names the method, path and status, never the password. Python 3.12, standard library only.
"""
import base64
import errno
import http.client
import json
import os
import ssl
import urllib.parse

BLOCK = 1024 * 1024
SEARCH = "/service/rest/v1/search/assets?"
TIMEOUT = 120
# `get` holds a whole file in memory. The map and the evidence files are small; a larger one is
# not what the DMZ writes, so `get` refuses it rather than let one file exhaust the job.
MAX_GET_BYTES = 16 * 1024 * 1024


def _q(value):
    return urllib.parse.quote(value, safe="")


class NexusError(Exception):
    """A transient fault talking to Nexus. `status` is the HTTP answer when there was one, else None."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class TooLarge(Exception):
    """`get` met a file over MAX_GET_BYTES. The file is at fault, not Nexus: not a NexusError."""


class _Sink:
    """Wraps a file so that a failed write is told apart from a failed request."""

    def __init__(self, f, hasher=None):
        self.f = f
        self.hasher = hasher
        self.error = None

    def write(self, block):
        try:
            written = self.f.write(block)
        except OSError as err:
            self.error = err
            raise
        if self.hasher is not None:
            self.hasher.update(block)
        return written


class Nexus:
    def __init__(self, url, user, password, cafile, connect=None):
        parts = urllib.parse.urlsplit(url)
        self.host = parts.hostname
        self.port = parts.port or 443
        if connect is None:
            # Hostname checking stays on: the Nexus certificate has an IP SAN.
            ctx = ssl.create_default_context(cafile=cafile)

            def connect(h, p):
                return http.client.HTTPSConnection(h, p, context=ctx, timeout=TIMEOUT)
        self._connect = connect
        # Built once, by hand, so the password is never in a URL.
        self._auth = "Basic " + base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")

    def _open(self, method, target):
        """Send the request line and headers; return the connection."""
        conn = self._connect(self.host, self.port)
        try:
            # The target goes out as given: the gateway needs + ~ ^ unencoded.
            conn.putrequest(method, target, skip_accept_encoding=True)
            conn.putheader("Authorization", self._auth)
            conn.endheaders()
        except BaseException:
            conn.close()
            raise
        return conn

    def _call(self, method, target, ok, sink=None, limit=None):
        """One request. Returns (status, bytes); status must be in `ok`, else NexusError.

        `sink` is a file object that gets the response in blocks (the returned bytes are
        then empty). `limit` caps the bytes read into memory; a longer body is TooLarge.
        """
        conn = None
        status = None
        try:
            conn = self._open(method, target)
            resp = conn.getresponse()
            status = resp.status
            data = b""
            if status in ok:
                if sink is None:
                    data = resp.read() if limit is None else resp.read(limit + 1)
                    if limit is not None and len(data) > limit:
                        raise TooLarge("GET %s: the file is over %d bytes" % (target, limit))
                else:
                    for block in iter(lambda: resp.read(BLOCK), b""):
                        sink.write(block)
                    # Looping read(n) does not raise on a short body: resp.length is
                    # what is still owed (None when chunked, which raises by itself).
                    if resp.length:
                        raise http.client.IncompleteRead(b"", resp.length)
            else:
                resp.read()
        except (OSError, http.client.HTTPException) as err:
            raise NexusError("%s %s: the request failed (%s)" % (method, target, type(err).__name__))
        finally:
            if conn is not None:
                conn.close()
        if status not in ok:
            raise NexusError("%s %s: Nexus answered %d" % (method, target, status), status)
        return status, data

    def get(self, repo, path):
        """The file's bytes. A file over MAX_GET_BYTES raises TooLarge."""
        return self._call("GET", "/repository/%s/%s" % (repo, path), (200,), limit=MAX_GET_BYTES)[1]

    def download(self, repo, path, dest, hasher=None):
        ok = False
        sink = None
        try:
            with open(dest, "wb") as f:
                sink = _Sink(f, hasher)
                self._call("GET", "/repository/%s/%s" % (repo, path), (200,), sink=sink)
            ok = True
        except NexusError:
            # A full disk is a fault of this host, not of Nexus: the run logs it as NO_SPACE.
            if sink is not None and sink.error is not None and sink.error.errno == errno.ENOSPC:
                raise OSError("NO_SPACE cannot write %s (the disk is full)" % dest)
            raise
        except OSError as err:
            if err.errno == errno.ENOSPC:
                raise OSError("NO_SPACE cannot write %s (the disk is full)" % dest)
            raise NexusError("GET /repository/%s/%s: cannot write %s (%s)" % (repo, path, dest, type(err).__name__))
        finally:
            if not ok:
                try:
                    os.remove(dest)
                except OSError:
                    pass

    def head(self, repo, path):
        return self._call("HEAD", "/repository/%s/%s" % (repo, path), (200, 404))[0] == 200

    def size(self, repo, path):
        """The stored file's size in bytes, from a HEAD request. 404 or no length is a NexusError."""
        target = "/repository/%s/%s" % (repo, path)
        conn = None
        try:
            conn = self._open("HEAD", target)
            resp = conn.getresponse()
            status, length = resp.status, resp.getheader("Content-Length")
            resp.read()
        except (OSError, http.client.HTTPException) as err:
            raise NexusError("HEAD %s: the request failed (%s)" % (target, type(err).__name__))
        finally:
            if conn is not None:
                conn.close()
        if status != 200:
            raise NexusError("HEAD %s: Nexus answered %d" % (target, status))
        if length is None or not (length.isascii() and length.isdigit()):
            raise NexusError("HEAD %s: Nexus sent no file size" % target)
        return int(length)

    def _pages(self, query):
        """Yield each page of items from a search, following the continuation token."""
        token = None
        while True:
            target = SEARCH + query
            if token:
                target += "&continuationToken=" + _q(token)
            _, data = self._call("GET", target, (200,))
            try:
                page = json.loads(data.decode("utf-8"))
                items = page["items"]
                token = page.get("continuationToken")
                if not isinstance(items, list) or not (token is None or isinstance(token, str)):
                    raise TypeError("bad page")
                for it in items:
                    for value in (it["id"], it["path"], it["checksum"]["sha256"]):
                        if not isinstance(value, str):
                            raise TypeError("bad item")
            except (ValueError, KeyError, TypeError, AttributeError) as err:
                raise NexusError("GET %s: unreadable answer (%s)" % (target, type(err).__name__))
            # Live Nexus puts a leading slash on raw paths. Callers see none.
            yield [dict(it, path=it["path"].lstrip("/")) for it in items]
            if not token:
                return

    def find_sha256(self, repo, hex):
        """Every asset in the repository with this SHA-256. Each path has no leading slash."""
        out = []
        for items in self._pages("repository=%s&sha256=%s" % (_q(repo), _q(hex))):
            out.extend(items)
        return out
