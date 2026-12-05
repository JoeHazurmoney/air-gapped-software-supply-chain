"""A small Nexus REST client for the intake job (story P1-F3-S2).

It lists a repository, downloads and uploads files, and deletes assets. Every fault
(5xx, an unexpected status, a socket error, bad JSON) raises NexusError: the job treats
it as transient and fails with no record. The message names the method, path and
status, never the password. Python 3.12, standard library only.
"""
import base64
import http.client
import json
import os
import ssl
import urllib.parse

from verify import Asset, parse_time

BLOCK = 1024 * 1024
TIMEOUT = 120


class NexusError(Exception):
    """A transient fault talking to Nexus."""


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

    def _open(self, method, target, length=None):
        """Send the request line and headers; return the connection."""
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

    def _call(self, method, target, ok, body=None, sink=None):
        """One request. Returns (status, bytes); status must be in `ok`, else NexusError.

        `body` is bytes or a file path to stream. `sink` is a file object that gets the
        response in blocks (the returned bytes are then empty).
        """
        conn = None
        status = None
        try:
            if isinstance(body, str):
                conn = self._open(method, target, os.path.getsize(body))
                with open(body, "rb") as f:
                    for block in iter(lambda: f.read(BLOCK), b""):
                        conn.send(block)
            else:
                conn = self._open(method, target, len(body) if body is not None else None)
                if body:
                    conn.send(body)
            resp = conn.getresponse()
            status = resp.status
            data = b""
            if status in ok:
                if sink is None:
                    data = resp.read()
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
            raise NexusError("%s %s: Nexus answered %d" % (method, target, status))
        return status, data

    def assets(self, repo):
        out = []
        token = None
        while True:
            target = "/service/rest/v1/assets?repository=" + repo
            if token:
                target += "&continuationToken=" + urllib.parse.quote(token, safe="")
            _, data = self._call("GET", target, (200,))
            try:
                page = json.loads(data.decode("utf-8"))
                for it in page["items"]:
                    out.append(Asset(path=it["path"].lstrip("/"), sha256=it["checksum"]["sha256"],
                                     size=int(it["fileSize"]), created=parse_time(it["blobCreated"]),
                                     id=it["id"]))
                token = page.get("continuationToken")
            except (ValueError, KeyError, TypeError, AttributeError) as err:
                raise NexusError("GET %s: unreadable answer (%s)" % (target, type(err).__name__))
            if not token:
                return out

    def get(self, repo, path):
        return self._call("GET", "/repository/%s/%s" % (repo, path), (200,))[1]

    def download(self, repo, path, dest):
        ok = False
        try:
            with open(dest, "wb") as f:
                self._call("GET", "/repository/%s/%s" % (repo, path), (200,), sink=f)
            ok = True
        except OSError as err:
            raise NexusError("GET /repository/%s/%s: cannot write %s (%s)" % (repo, path, dest, type(err).__name__))
        finally:
            if not ok:
                try:
                    os.remove(dest)
                except OSError:
                    pass

    def head(self, repo, path):
        return self._call("HEAD", "/repository/%s/%s" % (repo, path), (200, 404))[0] == 200

    def put(self, repo, path, src):
        # src is a file path (str) or the bytes to send.
        self._call("PUT", "/repository/%s/%s" % (repo, path), (201, 204), body=src)

    def delete(self, asset):
        self._call("DELETE", "/service/rest/v1/assets/" + asset.id, (204, 404))
