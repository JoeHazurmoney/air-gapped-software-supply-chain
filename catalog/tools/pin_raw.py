#!/usr/bin/env python3
"""Pin a raw catalog entry to the file now at its URL (story P1-F1-S9).

    python catalog/tools/pin_raw.py <entry-id> [--entries DIR]

Some vendors publish one file at a fixed address and replace it in place, such as the Snort
community rules. Each time, the entry's `verification.sha256` and `size_bytes` need a reviewed bump.
This helper makes the bump, and a person reads the diff and sends it as a merge request:

1. It downloads `source.url` over https only, with a size cap, and works out the SHA-256, the MD5
   and the size while it streams.
2. If the entry names `source.md5_list_url`, the vendor's MD5 for the file must match. A mismatch
   or a missing line stops the run. The MD5 only catches a bad copy. The SHA-256 pin is the control.
3. It rewrites exactly two lines, `sha256:` and `size_bytes:`, and keeps every other byte.
4. It prints the old and new values, which is the text to paste into the merge request.

The file is written only after every check has passed. This helper never runs git and never pushes.
Exit 0 on success. Exit 1 with one `ERROR <text>` line when a step fails.
"""
import argparse
import hashlib
import http.client
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import yaml

MAX_BYTES = 2 * 1024 ** 3  # the same cap as the acquire job (acquire_raw.py)
TEXT_CAP = 1024 ** 2
USER_AGENT = "supply-chain-pin-raw/1"
ENTRY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
MD5_RE = re.compile(r"^[0-9a-fA-F]{32}$")
# The one indented `sha256:` line (verification.sha256) and the one column-0 `size_bytes:` line.
# The value runs to the end of the line, or to a trailing ` # comment`, which stays.
SHA_LINE_RE = re.compile(r"^([ \t]+sha256:[ \t]*)([^\r\n]*?)((?:[ \t]+#[^\r\n]*)?)(?=\r?$)", re.MULTILINE)
SIZE_LINE_RE = re.compile(r"^(size_bytes:[ \t]*)([^\r\n]*?)((?:[ \t]+#[^\r\n]*)?)(?=\r?$)", re.MULTILINE)


class PinError(Exception):
    pass


class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-https URL refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    return urllib.request.build_opener(_HttpsRedirects)


def _open(url):
    if not url.startswith("https://"):
        raise PinError(f"{url}: only https:// is fetched")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        return _opener().open(req, timeout=60)
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        raise PinError(f"{url}: {e}") from e


def _stream(url, cap, sinks):
    """Read url in chunks, give each chunk to every function in sinks, and return the byte count."""
    n = 0
    with _open(url) as r:
        try:
            while n <= cap:
                chunk = r.read(min(1 << 20, cap + 1 - n))
                if not chunk:
                    break
                for sink in sinks:
                    sink(chunk)
                n += len(chunk)
        except (http.client.HTTPException, OSError) as e:
            raise PinError(f"{url}: {e}") from e
        promised = r.headers.get("Content-Length")
    if n > cap:
        raise PinError(f"{url}: more than {cap} bytes")
    # http.client ends a short Content-Length body quietly, so a cut-off file would look whole.
    if promised is not None and promised.strip().isdigit() and int(promised) != n:
        raise PinError(f"{url}: the download stopped early, {n} of {promised} bytes")
    return n


def download(url, cap=MAX_BYTES):
    """-> (SHA-256 hex, MD5 hex, size). Nothing is kept in memory but one chunk."""
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)  # the MD5 is a vendor check, not a control
    size = _stream(url, cap, (sha.update, md5.update))
    return sha.hexdigest(), md5.hexdigest(), size


def fetch_text(url, cap=TEXT_CAP):
    parts = []
    _stream(url, cap, (parts.append,))
    try:
        return b"".join(parts).decode("utf-8")
    except UnicodeDecodeError as e:
        raise PinError(f"{url}: not UTF-8 text") from e


def md5_line(text, name):
    """The MD5 (lower hex) on the line whose second field is `name`, or None. Two such lines raise."""
    found = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1].lstrip("*") == name:
            found.append(fields[0])
    if len(found) > 1:
        raise PinError(f"the MD5 list has {len(found)} lines for {name}")
    if not found:
        return None
    if not MD5_RE.match(found[0]):
        raise PinError(f"the MD5 list's value for {name} is not an MD5")
    return found[0].lower()


def _replace_one(pattern, label, text, value):
    hits = pattern.findall(text)
    if len(hits) != 1:
        raise PinError(f"expected one {label} line in the entry, found {len(hits)}")
    new = pattern.sub(lambda m: m.group(1) + str(value) + m.group(3), text)
    return new, hits[0][1].strip()


def rewrite(text, sha256, size):
    """Swap the two values and nothing else. -> (new text, {"sha256": old, "size_bytes": old})."""
    text, old_sha = _replace_one(SHA_LINE_RE, "indented sha256:", text, sha256)
    text, old_size = _replace_one(SIZE_LINE_RE, "size_bytes:", text, size)
    return text, {"sha256": old_sha, "size_bytes": old_size}


def _load(entry_id, entries_dir):
    if not ENTRY_ID_RE.match(entry_id):
        raise PinError(f"{entry_id!r} is not a catalog entry id")
    path = os.path.join(entries_dir, entry_id + ".yaml")
    try:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError as e:
        raise PinError(f"cannot read {path}: {e.strerror or e}") from e
    try:
        entry = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise PinError(f"{path} is not valid YAML") from e
    if not isinstance(entry, dict):
        raise PinError(f"{path} is not a catalog entry")
    return path, text, entry


def _url(entry, key):
    value = (entry.get("source") or {}).get(key)
    return value if isinstance(value, str) and value else None


def _write(path, text):
    """Replace the file in one step: write a temp file beside it, then rename it over the entry."""
    folder = os.path.dirname(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".pin_raw-", suffix=".tmp", dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except OSError as e:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise PinError(f"cannot write {path}: {e.strerror or e}") from e


def pin(entry_id, entries_dir, download=download, fetch_text=fetch_text, out=None):
    out = out or sys.stdout
    path, text, entry = _load(entry_id, entries_dir)
    if entry.get("ecosystem") != "raw":
        raise PinError(f"{entry_id} is not a raw entry")
    url = _url(entry, "url")
    if not url:
        raise PinError(f"{entry_id} has no source.url to download")
    if (entry.get("verification") or {}).get("method") != "sha256":
        raise PinError(f"{entry_id} does not use verification.method: sha256")
    name = os.path.basename(urllib.parse.urlparse(url).path)
    rewrite(text, "0" * 64, 0)  # a dry run, so a bad layout stops before the download
    sha, md5, size = download(url)
    md5_url = _url(entry, "md5_list_url")
    if md5_url:
        want = md5_line(fetch_text(md5_url), name)
        if want is None:
            raise PinError(f"the MD5 list at {md5_url} has no line for {name}")
        if want != md5:
            raise PinError(f"MD5 mismatch for {name}: the list says {want}, the download is {md5}")
    new_text, old = rewrite(text, sha, size)
    check = yaml.safe_load(new_text)
    if (check.get("verification") or {}).get("sha256") != sha or check.get("size_bytes") != size:
        raise PinError("the two lines I changed are not the entry's verification.sha256 and size_bytes")
    _write(path, new_text)
    print(f"sha256: {old['sha256']} -> {sha}", file=out)
    print(f"size_bytes: {old['size_bytes']} -> {size}", file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pin a raw catalog entry to the file now at its URL.")
    ap.add_argument("entry_id")
    ap.add_argument("--entries", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "entries"))
    args = ap.parse_args(argv)
    try:
        return pin(args.entry_id, args.entries, download=download, fetch_text=fetch_text)
    except PinError as e:
        print(f"ERROR {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
