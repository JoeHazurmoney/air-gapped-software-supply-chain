#!/usr/bin/env python3
"""Redacts secrets from a host config file before the as-built capture saves it (PC-F1-S2, #187).

The play runs this on the control node, in memory. Nothing unredacted is ever written to disk.

Usage (always as `python3 -I`):
  as_built_redact.py --path <host path> [--b64]
      Reads the file on stdin and writes the redacted text to stdout. It adds no final newline and
      drops none. stderr is one line, `redactions=<n>`. With --b64, stdin is Ansible slurp's base64
      `content`, which this script decodes itself, so no Jinja decode can fail on a binary file.
  as_built_redact.py --filter-paths
      Reads host paths on stdin, one per line, and writes the ones denied() allows, in order.
      The play uses this before any slurp, so a denied file is never fetched.
Exit codes: 0 written, 2 bad arguments (or bad base64), 3 path denied, 4 private key block or not UTF-8.
On 2, 3 and 4 nothing goes to stdout.

This is one of two layers. The redactor knows the file formats. S1's scan knows every real secret
value. A secret that gets past this file is caught there, and then it gets a rule and a test here.
Python 3.12, standard library only.
"""
import argparse
import base64
import binascii
import fnmatch
import re
import sys

# fnmatch patterns on the full host path. Keep them free of the .pub exception: a Jinja or `find`
# mirror of this list must not copy it. denied() holds it.
DENY = (
    "*.key", "*.p12", "*.pfx", "*/id_*", "*.hash", "*.sha256", "*htpasswd*",
    "*/gitlab-secrets.json", "*/nexus-secrets.json", "*secrets*.json", "*/auth.json",
    "*/.lab-secrets/*", "*/.ssh/*", "*/nexus.properties",
)

REDACTED = "<redacted>"
SECRET_KEY = r"(?i)(?:password|passwd|token|secret|private_key|api_key|access_key|key_base|otp_key)"
# A value that starts like this is a path or a variable, not a secret.
KEEP_PREFIXES = ("/", "{file.", "{{", "$", REDACTED)

# Finding a secret key is three small steps, so no single pattern can backtrack badly on a long
# line (a minified file or a one-line blob). Step 1 finds a candidate: a whole run of key characters
# (the lookbehind starts it only at the run's start), an optional closing quote and bracket (Ruby
# `x['k']`, JSON `"k"`), and a separator. Step 2 asks if the key has a secret word in it. Step 3
# reads the value, which is quoted (escapes allowed) or bare. A bare value runs to the end of the
# line, so a secret with spaces in it does not leak its tail.
_SECRET = re.compile(SECRET_KEY)
_KEY_SEP = re.compile(r"(?<![\w.\-])(?P<key>[\w.\-]+)['\"]?\]?[ \t]*(?:=>|=|:)[ \t]*")
_QUOTED = re.compile(r"(?P<q>['\"])(?P<inner>(?:\\.|(?!(?P=q))[^\r\n\\])*)(?P=q)")
# scheme://user:password@host. The password may not hold / ? # or a space, which end the authority.
_URL_PASSWORD = re.compile(
    r"(?<![A-Za-z0-9+.\-])(?P<head>[A-Za-z][A-Za-z0-9+.\-]*://[^\s:/@?#'\"]*:)"
    r"(?P<pw>[^\s/?#'\"]+)(?=@)")
_QUADLET_SECRET = re.compile(r"^[ \t]*Secret[ \t]*=")
_SHAPES = tuple(re.compile(p) for p in (
    r"glpat-[A-Za-z0-9_-]{10,}",
    r"glrt-[A-Za-z0-9_-]{10,}",
    r"glrunner-[A-Za-z0-9_-]{10,}",
    r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}",
))
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


class PathDenied(Exception):
    """The path is on the deny list."""


class PrivateKeyBlock(Exception):
    """The text holds a private key block. It is never saved."""


def denied(path):
    # Public keys are meant to be shared, so they are the one exception.
    if path.endswith(".pub"):
        return False
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in DENY)


def _redact_keys(line):
    """Redacts the values of secret-named keys. Returns (line, count)."""
    out = []
    count = 0
    copied = 0  # line[:copied] is already in out
    scan = 0
    while True:
        m = _KEY_SEP.search(line, scan)
        if not m:
            break
        if not _SECRET.search(m.group("key")):
            # A secret key can sit in this value, as in `Environment=A_TOKEN=x`, so look on from here.
            scan = m.end("key")
            continue
        vs = m.end()
        ve = scan = len(line.rstrip(" \t"))
        if line[vs:vs + 1] in ("'", '"'):
            q = _QUOTED.match(line, vs)
            if q:
                vs, ve = q.span("inner")
                scan = q.end()
        elif vs < len(line):
            # systemd `Environment="A_TOKEN=x"`: the quote before the key also closes the value.
            before = line[m.start() - 1] if m.start() else ""
            if before in ("'", '"') and line[vs:ve].endswith(before):
                ve -= 1
        value = line[vs:ve]
        if not value or value.startswith(KEEP_PREFIXES):
            scan = max(scan, m.end())
            continue
        out.append(line[copied:vs])
        out.append(REDACTED)
        copied = ve
        count += 1
    out.append(line[copied:])
    return "".join(out), count


def _redact_line(line):
    count = 0
    if not _QUADLET_SECRET.match(line):
        line, count = _redact_keys(line)
    if "://" in line:
        def url_sub(m):
            nonlocal count
            if m.group("pw").startswith(KEEP_PREFIXES):
                return m.group(0)
            count += 1
            return m.group("head") + REDACTED
        line = _URL_PASSWORD.sub(url_sub, line)
    for shape in _SHAPES:
        line, n = shape.subn(REDACTED, line)
        count += n
    return line, count


def redact(text, path):
    """Returns (redacted text, number of redactions). Raises PathDenied or PrivateKeyBlock."""
    if denied(path):
        raise PathDenied(path)
    if _PRIVATE_KEY.search(text):
        raise PrivateKeyBlock(path)
    total = 0
    out = []
    # Split on "\n" only, so a CR stays with its line and the output keeps every line ending.
    for line in text.split("\n"):
        body, cr = (line[:-1], "\r") if line.endswith("\r") else (line, "")
        body, n = _redact_line(body)
        total += n
        out.append(body + cr)
    return "\n".join(out), total


def _filter_paths(data):
    paths = data.decode("utf-8", errors="replace").split("\n")
    allowed = [p for p in (p.rstrip("\r") for p in paths) if p and not denied(p)]
    sys.stdout.buffer.write("".join(p + "\n" for p in allowed).encode("utf-8"))
    return 0


def _redact_file(path, data, b64):
    if denied(path):
        return 3
    if b64:
        try:
            data = base64.b64decode(b"".join(data.split()), validate=True)
        except (binascii.Error, ValueError):
            sys.stderr.write("as_built_redact: stdin is not valid base64\n")
            return 2
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return 4
    try:
        out, count = redact(text, path)
    except PrivateKeyBlock:
        return 4
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stderr.write("redactions=%d\n" % count)
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="as_built_redact.py")
    parser.add_argument("--path", help="host path of the file on stdin")
    parser.add_argument("--filter-paths", action="store_true", help="drop denied paths from stdin")
    parser.add_argument("--b64", action="store_true", help="stdin is base64 (slurp content)")
    args = parser.parse_args(argv)
    if args.filter_paths == (args.path is not None) or (args.b64 and args.path is None):
        parser.error("use either --path <host path> [--b64] or --filter-paths")
    if args.filter_paths:
        return _filter_paths(sys.stdin.buffer.read())
    return _redact_file(args.path, sys.stdin.buffer.read(), args.b64)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
