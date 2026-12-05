"""A Nexus client that can write, for the promotion job only (story P1-F5-S1).

`Writer` extends the read-only client in nexus.py with the calls promotion needs: put a
file, hash a stored file, find assets by path or checksum, and delete an asset. The vetting
job must never import this module. It keeps nexus.py read-only, so a bug in vetting cannot
write to Nexus.

The approved repositories refuse to overwrite a file. Nexus 3.98.3 answers a second PUT to
the same path with HTTP 409, and `put` raises Conflict for it. Every other fault raises
NexusError. The message names the method, target and status, never the password.
Python 3.12, standard library only.
"""
import hashlib
import http.client
import json
import os
import urllib.parse

import nexus
from nexus import NexusError

BLOCK = nexus.BLOCK
SEARCH = "/service/rest/v1/search/assets?"


class Conflict(NexusError):
    """Nexus refused a PUT because the path already holds a file (HTTP 409)."""


class _Hash:
    """A sink for `_call` that hashes the response without keeping it."""

    def __init__(self):
        self.digest = hashlib.sha256()

    def write(self, block):
        self.digest.update(block)
        return len(block)


def _q(value):
    return urllib.parse.quote(value, safe="")


class Writer(nexus.Nexus):
    def _open(self, method, target, length=None):
        """Send the request line and headers; return the connection.

        With `length`, the headers promise a body of that many bytes. The caller sends it.
        """
        conn = self._connect(self.host, self.port)
        try:
            # The target goes out as given: the gateway needs + ~ ^ unencoded.
            conn.putrequest(method, target, skip_accept_encoding=True)
            conn.putheader("Authorization", self._auth)
            if length is not None:
                conn.putheader("Content-Length", str(length))
                conn.putheader("Content-Type", "application/octet-stream")
            conn.endheaders()
        except BaseException:
            conn.close()
            raise
        return conn

    def put(self, repo, path, src):
        """Upload the file at `src` to repo/path. A path that is taken raises Conflict.

        Only 201 and 204 count as stored, as in the intake client. A 200 would be a gateway
        or login page, not Nexus.
        """
        target = "/repository/%s/%s" % (repo, path)
        try:
            f = open(src, "rb")
        except OSError as err:
            raise NexusError("PUT %s: cannot read %s (%s)" % (target, src, type(err).__name__))
        conn = None
        status = None
        try:
            with f:
                conn = self._open("PUT", target, os.fstat(f.fileno()).st_size)
                while True:
                    try:
                        block = f.read(BLOCK)
                    except OSError as err:
                        raise NexusError("PUT %s: cannot read %s (%s)" % (target, src, type(err).__name__))
                    if not block:
                        break
                    conn.send(block)
            resp = conn.getresponse()
            status = resp.status
            resp.read()
        except (OSError, http.client.HTTPException) as err:
            raise NexusError("PUT %s: the request failed (%s)" % (target, type(err).__name__))
        finally:
            if conn is not None:
                conn.close()
        if status == 409:
            raise Conflict("PUT %s: Nexus answered 409, the path already holds a file" % target)
        if status not in (201, 204):
            raise NexusError("PUT %s: Nexus answered %d" % (target, status))

    def sha256_of(self, repo, path):
        """The SHA-256 (hex) of the stored file, hashed as it streams in. None if there is none."""
        sink = _Hash()
        status, _ = self._call("GET", "/repository/%s/%s" % (repo, path), (200, 404), sink=sink)
        return sink.digest.hexdigest() if status == 200 else None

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

    def find_asset(self, repo, path):
        """The one asset whose path is exactly `path`, or None. A name search can match more.

        Nexus may store a raw path with or without a leading slash, so the search tries the
        name without it, then once with it. A leading slash on `path` itself is ignored.
        """
        want = path.lstrip("/")
        for name in (want, "/" + want):
            for items in self._pages("repository=%s&name=%s" % (_q(repo), _q(name))):
                for it in items:
                    if it["path"] == want:
                        return it
        return None

    def find_by_sha256(self, repo, hex64):
        """Every asset in the repository with this SHA-256."""
        out = []
        for items in self._pages("repository=%s&sha256=%s" % (_q(repo), _q(hex64))):
            out.extend(items)
        return out

    def delete_asset(self, asset, expect_repo, expect_sha256):
        """Delete an asset, but only from `expect_repo` and only with checksum `expect_sha256`.

        Anything else raises NexusError and sends nothing. The repository check matters: a
        promoted file has the same checksum in the quarantine and approved repositories.
        A 404 counts as success: the asset is already gone, so a retry after a lost answer works.
        """
        try:
            asset_id, repo, have = asset["id"], asset["repository"], asset["checksum"]["sha256"]
        except (KeyError, TypeError):
            raise NexusError("refusing to delete an asset with no id, repository or checksum")
        if not all(isinstance(v, str) for v in (asset_id, repo, have, expect_repo, expect_sha256)):
            raise NexusError("refusing to delete an asset: id, repository and checksum must be text")
        if repo != expect_repo:
            raise NexusError("refusing to delete asset %s: it is in %s, not %s" % (asset_id, repo, expect_repo))
        if have.lower() != expect_sha256.lower():
            raise NexusError("refusing to delete asset %s: its checksum is not the expected one" % asset_id)
        self._call("DELETE", "/service/rest/v1/assets/" + _q(asset_id), (204, 404))
