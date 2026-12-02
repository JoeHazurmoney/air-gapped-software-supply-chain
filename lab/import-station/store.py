"""The target store's client for the import station (story P1-F7-S2, #159).

`Store` talks to target A's Nexus: raw files through its REST API and images through skopeo. The
account is `import`. The password is read from `password_file` each time it is needed. It is never
logged, never put in a URL and never put on a command line or in a child's environment.

How skopeo gets the password: `copy_image` and `tag_image` write an auth file, mode 0600, inside a
private folder (mode 0700) made under `scratch_dir`. skopeo is given the file's path with
`--dest-authfile` and `--src-authfile`. A command line shows in `ps`, so only the path is there, and
the folder is removed when the copy ends, whether it worked or not.

`authfile` hands the same kind of file to a caller that runs its own child (oc-mirror). The caller removes
the folder. `inspect_raw` reads a manifest with `--no-creds`, so it needs no auth file at all.

Errors: a failed `put_raw` is a `BundleError` with code LOAD_FAILED. A wrong `SC_BLOBSTORE_FREE` is
NO_SPACE. Every other fault is a `StoreError`, which the load step turns into LOAD_FAILED.

Python 3.12, standard library only.
"""
import base64
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import archive
from import_bundle import BundleError, clean, poll

DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
RAW_REPO = "raw-hosted"
DOCKER_REPO = "docker-hosted"
TIMEOUT = 600
CHUNK = 1 << 20  # `get_raw` reads this much at a time, so a 5 GB archive never sits in memory
# What a registry may hold. Sent as `Accept` so that the manifest comes back unchanged.
MANIFEST_TYPES = ", ".join((
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
))


class StoreError(Exception):
    """A fault talking to the store or skopeo. The text names the call and never holds the password.

    `status` is the HTTP status when the store answered, else None. `sent` is False when the fault came
    before any request left (no password file, no CA), so nothing can have been written.
    """

    def __init__(self, message, status=None, sent=True):
        super().__init__(message)
        self.status = status
        self.sent = sent


def _quote(value):
    return urllib.parse.quote(value, safe="")


class _Reader:
    """Wraps a file for a PUT: hashes the bytes as they stream, and sends exactly `size` of them."""

    def __init__(self, fileobj, size):
        self.fileobj = fileobj
        self.size = size
        self.sent = 0
        self.digest = hashlib.sha256()

    def read(self, amount=-1):
        left = self.size - self.sent
        if left <= 0:
            return b""
        if amount is None or amount < 0 or amount > left:
            amount = left
        block = self.fileobj.read(amount)
        if not block:
            raise OSError("the file is shorter than it was when the upload began")
        self.sent += len(block)
        self.digest.update(block)
        return block


def _size_of(fileobj):
    fileobj.seek(0, 2)
    size = fileobj.tell()
    fileobj.seek(0)
    return size


class Store:
    def __init__(self, url, registry, user, password_file, ca_dir, scratch_dir, blobstore_free,
                 urlopen=None, run=None, skopeo="skopeo", ssl_context=None, sleep=time.sleep):
        host = registry.rsplit(":", 1)[0].strip("[]")
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if loopback:
            raise ValueError("the registry must be named by the store's address, not loopback")
        self.url = url.rstrip("/")
        self.registry = registry
        self.user = user
        self.password_file = password_file
        self.ca_dir = ca_dir
        self.scratch_dir = scratch_dir
        self.blobstore_free = blobstore_free
        self._urlopen = urlopen or urllib.request.urlopen
        self._run = run or subprocess.run
        self.skopeo = skopeo
        self._sleep = sleep
        self._ctx = ssl_context  # tests pass one in; otherwise it is built from `ca_dir` on first use

    # --- plumbing --------------------------------------------------------------------------------------

    def _password(self):
        try:
            with open(self.password_file, encoding="utf-8") as fh:
                return fh.read().rstrip("\r\n")
        except OSError as err:
            raise StoreError("cannot read the password file (%s)" % type(err).__name__, sent=False)

    def _basic(self):
        return base64.b64encode(("%s:%s" % (self.user, self._password())).encode("utf-8")).decode("ascii")

    def _context(self):
        """TLS trust: only the CA files in `ca_dir`. skopeo reads the same folder."""
        if self._ctx is None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = True
            ctx.verify_mode = ssl.CERT_REQUIRED
            loaded = 0
            try:
                names = sorted(os.listdir(self.ca_dir))
            except OSError as err:
                raise StoreError("cannot read the CA folder (%s)" % type(err).__name__, sent=False)
            for name in names:
                if name.endswith((".crt", ".pem")):
                    try:
                        ctx.load_verify_locations(cafile=os.path.join(self.ca_dir, name))
                    except (ssl.SSLError, OSError) as err:
                        raise StoreError("cannot read the CA file %s (%s)" % (clean(name, 80), type(err).__name__), sent=False)
                    loaded += 1
            if not loaded:
                raise StoreError("the CA folder holds no .crt or .pem file", sent=False)
            self._ctx = ctx
        return self._ctx

    def _call(self, method, url, ok, data=None, headers=None):
        """One HTTP call. Returns `(status, body)`. A status not in `ok` raises StoreError."""
        head = {"Authorization": "Basic " + self._basic()}
        head.update(headers or {})
        req = urllib.request.Request(url, data=data, method=method, headers=head)
        label = "%s %s" % (method, urllib.parse.urlsplit(url).path)
        try:
            with self._urlopen(req, context=self._context(), timeout=TIMEOUT) as resp:
                status, body = resp.status, resp.read()
        except urllib.error.HTTPError as err:
            status, body = err.code, b""
            try:
                body = err.read()
            except OSError:
                pass
        except (OSError, ValueError) as err:
            raise StoreError("%s: the request failed (%s)" % (label, type(err).__name__))
        if status not in ok:
            raise StoreError("%s: the store answered %d" % (label, status), status=status)
        return status, body

    def _json(self, url):
        _, body = self._call("GET", url, (200,))
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise StoreError("GET %s: the answer is not JSON" % urllib.parse.urlsplit(url).path)

    def _pages(self, query):
        """Every item of a REST search, following the continuation token."""
        token = None
        while True:
            url = self.url + query
            if token:
                url += "&continuationToken=" + _quote(token)
            page = self._json(url)
            try:
                items, token = page["items"], page.get("continuationToken")
                if not isinstance(items, list) or not (token is None or isinstance(token, str)):
                    raise TypeError("bad page")
            except (KeyError, TypeError, AttributeError):
                raise StoreError("GET %s: unreadable answer" % urllib.parse.urlsplit(url).path)
            yield from items
            if not token:
                return

    def _assets(self, name=None):
        """Raw assets as `(path, id, sha256)`, the path without Nexus's leading slash."""
        base = "/service/rest/v1/search/assets?repository=" + RAW_REPO
        out = {}
        for variant in ([None] if name is None else [name, "/" + name]):
            query = base if variant is None else base + "&name=" + _quote(variant)
            for item in self._pages(query):
                try:
                    path, asset_id, sha = item["path"], item["id"], item["checksum"]["sha256"]
                    if not all(isinstance(v, str) for v in (path, asset_id, sha)):
                        raise TypeError("bad item")
                except (KeyError, TypeError):
                    raise StoreError("a search answer has an item with no path, id or checksum")
                out[asset_id] = (path.lstrip("/"), asset_id, sha)
        return list(out.values())

    # --- the store's health ----------------------------------------------------------------------------

    def ping(self):
        """Raise when Nexus is down, not writable, or refuses the login."""
        self._call("GET", self.url + "/service/rest/v1/status/writable", (200,))
        # A wrong password gets 401 even where anonymous read is on, so this proves the login.
        self._call("GET", self.url + "/service/rest/v1/search/assets?repository=%s&name=%s"
                   % (RAW_REPO, _quote("sc-import-ping")), (200,))

    def free_bytes(self):
        """Free bytes in the blob store, from `SC_BLOBSTORE_FREE` (a figure for the host's `df`)."""
        value = self.blobstore_free
        if isinstance(value, str) and value.isascii() and value.isdigit():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise BundleError("NO_SPACE", "", "SC_BLOBSTORE_FREE is missing or not a number")
        return value

    # --- raw files -------------------------------------------------------------------------------------

    def put_raw(self, path, fileobj, expect_sha256):
        """Upload `fileobj` to raw-hosted at `path`. Returns the new asset's id.

        The bytes are hashed as they go. A hash other than `expect_sha256`, or a 409 (the path is
        taken), is LOAD_FAILED. On a hash mismatch the file is already stored, so the error carries
        `asset_id` (None if it could not be found) for the journal and the rollback.
        """
        target = "%s/repository/%s/%s" % (self.url, RAW_REPO, urllib.parse.quote(path, safe="/"))
        try:
            reader = _Reader(fileobj, _size_of(fileobj))
            self._call("PUT", target, (201, 204), data=reader,
                       headers={"Content-Length": str(reader.size), "Content-Type": "application/octet-stream"})
            grew = bool(fileobj.read(1))
        except OSError as err:
            raise BundleError("LOAD_FAILED", path, "cannot send the file (%s)" % type(err).__name__)
        except StoreError as err:
            reason = "the path already holds a file" if err.status == 409 else str(err)
            failed = BundleError("LOAD_FAILED", path, reason)
            # A 4xx, or a fault before the request left, means nothing was stored. A 5xx or a dropped
            # connection might have stored the file, so those are not marked.
            failed.refused = (not err.sent) or (err.status is not None and 400 <= err.status < 500)
            raise failed
        try:
            found = self.find_raw(path, wait=True)
        except StoreError:
            found = None
        if grew or reader.digest.hexdigest() != expect_sha256:
            err = BundleError("LOAD_FAILED", path, "the file is not the one that was verified")
            err.asset_id = found
            raise err
        if found is None:
            raise BundleError("LOAD_FAILED", path, "the store does not list the file after the upload")
        return found

    def find_raw(self, path, wait=False):
        """The id of the asset whose path is exactly `path`, or None.

        Nexus search is indexed after a write, so right after an upload pass `wait=True`: it tries again
        for about 10 seconds before it gives up.
        """
        def lookup():
            for found, asset_id, _ in self._assets(path):
                if found == path:
                    return asset_id
            return None

        return poll(lookup, self._sleep) if wait else lookup()

    def get_raw(self, path, dest):
        """Download raw-hosted `path` into the new file `dest`. Returns the SHA-256 hex of the bytes.

        The body streams in 1 MiB chunks and is hashed as it lands, so a large file never sits in
        memory. `dest` is made with O_EXCL and mode 0600. A file that is already there is a stale
        work folder, so it is refused and left alone. On any other fault `dest` is removed.
        """
        url = "%s/repository/%s/%s" % (self.url, RAW_REPO, urllib.parse.quote(path, safe="/"))
        label = "GET " + urllib.parse.urlsplit(url).path
        try:
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as err:
            raise StoreError("%s: cannot create the file (%s)" % (label, type(err).__name__), sent=False)
        digest = hashlib.sha256()
        try:
            with os.fdopen(fd, "wb") as out:
                req = urllib.request.Request(url, method="GET", headers={"Authorization": "Basic " + self._basic()})
                with self._urlopen(req, context=self._context(), timeout=TIMEOUT) as resp:
                    if resp.status != 200:
                        raise StoreError("%s: the store answered %d" % (label, resp.status), status=resp.status)
                    expect = self._length(resp, label)
                    written = 0
                    while True:
                        block = resp.read(CHUNK)
                        if not block:
                            break
                        digest.update(block)
                        out.write(block)
                        written += len(block)
                    # http.client returns b"" (it does not raise) when the server closes a Content-Length
                    # body early, so a cut-off file would look whole. The count catches it. With no
                    # Content-Length (chunked) a cut raises IncompleteRead, caught below. Whatever slips
                    # through, the caller's hash check against BUNDLE-MANIFEST is the backstop.
                    if expect is not None and written != expect:
                        raise StoreError("%s: the download stopped early (%d of %d bytes)" % (label, written, expect))
        except urllib.error.HTTPError as err:
            self._drop(dest)
            raise StoreError("%s: the store answered %d" % (label, err.code), status=err.code)
        except (OSError, ValueError, http.client.HTTPException) as err:
            self._drop(dest)
            raise StoreError("%s: the download failed (%s)" % (label, type(err).__name__))
        except BaseException:
            # Includes StoreError raised above. A Ctrl-C or a kill must not leave a half file that the next run would refuse as stale.
            self._drop(dest)
            raise
        return digest.hexdigest()

    @staticmethod
    def _length(resp, label):
        """The response's Content-Length as an int, or None when it sent none."""
        headers = getattr(resp, "headers", None)
        value = headers.get("Content-Length") if headers is not None else None
        if value is None:
            return None
        try:
            return int(value)
        except ValueError:
            raise StoreError("%s: the store sent an unreadable Content-Length" % label)

    @staticmethod
    def _drop(path):
        try:
            os.unlink(path)
        except OSError:
            pass

    def read_raw(self, path):
        """The bytes of a small raw-hosted file, read in memory. Use `get_raw` for anything large."""
        url = "%s/repository/%s/%s" % (self.url, RAW_REPO, urllib.parse.quote(path, safe="/"))
        _, body = self._call("GET", url, (200,))
        return body

    def list_raw(self, prefix):
        """`{path: (asset_id, sha256)}` for every raw asset whose path starts with `prefix`."""
        pattern = None if not prefix else prefix + "*"
        return {p: (i, s) for p, i, s in self._assets(pattern) if p.startswith(prefix)}

    def delete_asset(self, asset_id):
        """Delete a raw asset by id. An asset that is already gone counts as deleted."""
        self._call("DELETE", self.url + "/service/rest/v1/assets/" + _quote(asset_id), (204, 404))

    # --- images ----------------------------------------------------------------------------------------

    def _components(self, repo=None):
        query = "/service/rest/v1/search?repository=" + DOCKER_REPO
        if repo is not None:
            query += "&name=" + _quote(repo)
        for item in self._pages(query):
            if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("id", "name")):
                raise StoreError("a search answer has a component with no id or name")
            yield item

    def docker_repos(self):
        """The names of every image repository in docker-hosted."""
        return sorted({c["name"] for c in self._components()})

    def tags(self, repo):
        """`{tag: (component_id, digest)}` for one image repository."""
        out = {}
        for item in self._components(repo):
            if item["name"] != repo or not isinstance(item.get("version"), str):
                continue
            digest = None
            for asset in item.get("assets") or []:
                try:
                    if "/manifests/" in asset["path"]:
                        digest = "sha256:" + asset["checksum"]["sha256"]
                        break
                except (KeyError, TypeError):
                    continue
            if digest is None:
                if repo.startswith("ocp/"):
                    # The import never writes under ocp/ (oc-mirror does), so this component isn't its
                    # own. One odd component there must not stop every import.
                    continue
                raise StoreError("the component %s:%s has no manifest asset" % (repo, item["version"]))
            out[item["version"]] = (item["id"], digest)
        return out

    def image_digest(self, repo, ref):
        """The digest of the manifest the registry serves for `repo:ref`, hashed here from its bytes."""
        url = "https://%s/v2/%s/manifests/%s" % (self.registry, urllib.parse.quote(repo, safe="/"),
                                                  urllib.parse.quote(ref, safe=":"))
        _, body = self._call("GET", url, (200,), headers={"Accept": MANIFEST_TYPES})
        return "sha256:" + hashlib.sha256(body).hexdigest()

    def delete_component(self, component_id):
        """Delete a docker component (a tag) by id. A component that is already gone counts as deleted."""
        self._call("DELETE", self.url + "/service/rest/v1/components/" + _quote(component_id), (204, 404))

    def _private_dir(self):
        """A new folder under `scratch_dir`, mode 0700 (what `mkdtemp` makes)."""
        return tempfile.mkdtemp(prefix="skopeo-", dir=self.scratch_dir)

    def _authfile(self, folder):
        path = os.path.join(folder, "auth.json")
        doc = {"auths": {self.registry: {"auth": self._basic()}}}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def _skopeo_copy(self, source, dest, folder, auth, src_tls=False):
        digestfile = os.path.join(folder, "digest")
        argv = [self.skopeo, "copy", "--preserve-digests", "--digestfile", digestfile,
                "--dest-cert-dir", self.ca_dir, "--dest-authfile", auth]
        if src_tls:
            argv += ["--src-cert-dir", self.ca_dir, "--src-authfile", auth]
        argv += [source, dest]
        try:
            done = self._run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError) as err:
            raise StoreError("skopeo did not run (%s)" % type(err).__name__)
        if done.returncode != 0:
            raise StoreError("skopeo copy failed with %d: %s" % (done.returncode, clean(done.stderr or "", 200)))
        try:
            with open(digestfile, encoding="utf-8") as fh:
                digest = fh.read().strip()
        except OSError:
            raise StoreError("skopeo wrote no digest")
        if not DIGEST_RE.fullmatch(digest):
            raise StoreError("skopeo wrote an unreadable digest")
        return digest

    def copy_image(self, archive_path, form, repo, tag):
        """Copy an image archive into docker-hosted as `repo:tag`. Returns the digest skopeo reports.

        An OCI archive is copied as it is. A Docker v2 `.dir.tar` is unpacked into a folder first,
        and skopeo copies from that folder. The folder and the auth file are removed afterwards.
        """
        folder = self._private_dir()
        try:
            auth = self._authfile(folder)
            if form == "oci":
                source = "oci-archive:" + archive_path
            elif form == "docker-v2":
                unpacked = os.path.join(folder, "image")
                try:
                    archive.unpack_dir(archive_path, unpacked)
                except (ValueError, OSError) as err:
                    raise StoreError("cannot unpack the image archive (%s)" % type(err).__name__)
                source = "dir:" + unpacked
            else:
                raise StoreError("unknown image form %r" % (form,))
            return self._skopeo_copy(source, "docker://%s/%s:%s" % (self.registry, repo, tag), folder, auth)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def tag_image(self, repo, digest, tag):
        """Point `repo:tag` at the image `repo@digest` already in the registry."""
        folder = self._private_dir()
        try:
            auth = self._authfile(folder)
            self._skopeo_copy("docker://%s/%s@%s" % (self.registry, repo, digest),
                              "docker://%s/%s:%s" % (self.registry, repo, tag), folder, auth, src_tls=True)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def authfile(self):
        """Write `auth.json` for the registry and return its path. The caller removes its folder.

        The file (mode 0600) sits alone in a new folder under `scratch_dir` (mode 0700). A child
        process such as oc-mirror gets only the path, so the password stays off every command line.
        """
        folder = self._private_dir()
        try:
            return self._authfile(folder)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def _redact(self, text):
        """`text` without the password or its Basic form. A password that can't be read hides nothing."""
        try:
            secrets = [self._password(), self._basic()]
        except StoreError:
            return text
        for secret in secrets:
            if secret:
                text = text.replace(secret, "***")
        return text

    def inspect_raw(self, repo, digest=None, ref=None):
        """The `sha256:<hex>` of the manifest bytes the registry serves, as `skopeo inspect --raw` prints them.

        Give exactly one of `digest` and `ref` (a tag). The caller compares the answer with what it
        expects, so a tag can be checked too. `--no-creds` is used on purpose: the read needs no login.
        """
        if (digest is None) == (ref is None):
            raise ValueError("give exactly one of digest and ref")
        target = "docker://%s/%s%s" % (self.registry, repo, "@" + digest if digest is not None else ":" + ref)
        argv = [self.skopeo, "inspect", "--raw", "--no-creds", "--cert-dir", self.ca_dir, target]
        try:
            done = self._run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError) as err:
            raise StoreError("skopeo did not run (%s)" % type(err).__name__)
        if done.returncode != 0:
            text = (done.stderr or b"").decode("utf-8", errors="replace")
            raise StoreError("skopeo inspect failed with %d: %s" % (done.returncode, clean(self._redact(text), 200)))
        return "sha256:" + hashlib.sha256(done.stdout).hexdigest()
