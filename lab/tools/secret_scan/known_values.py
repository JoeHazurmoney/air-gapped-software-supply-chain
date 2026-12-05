#!/usr/bin/env python3
"""Look for the lab's own secret values in a folder tree and in its git bundles.

    known_values.py --from <secrets folder> <scan dir>

gitleaks knows common secret shapes. It cannot know a lab password, so this part
reads every private file in the secrets folder and searches for those exact values.

Exit 0: nothing found. Exit 1: findings, one line each, on stdout:
    <path>:<line>: known-value <secret file name>
    <bundle path>:object <sha>: known-value <secret file name>
Paths are relative to the scan dir. scan.sh adds the path from the lab copy root.
Exit 2: the scan could not run. A line "SCAN ERROR <why>" goes to stderr.

It never prints, logs or writes a secret value, and it is standard library only.
It only reads. The one thing it writes is a temporary clone of each bundle.
"""
import argparse
import base64
import fnmatch
import json
import os
import subprocess
import sys
import tempfile
from urllib.parse import quote, quote_plus

# Shorter values would match ordinary text, so the scan refuses them.
MIN_LEN = 12
# Public by design. Their content is no secret and would only add noise.
PUBLIC_PATTERNS = ("*.pub", "*.crt", "known_hosts*")
# A JSON string is a secret only under a key whose name says so. Registry names
# and user names are not secrets, and must not turn into findings.
SECRET_KEY_WORDS = ("auth", "pass", "token", "secret", "key", "cred")
TOKEN_PREFIX = b"glpat-"


class ScanError(Exception):
    """The scan could not run. The message may name a file but never a value."""


def check_length(name, value):
    if len(value) < MIN_LEN:
        raise ScanError("secret file %s holds a value shorter than %d characters" % (name, MIN_LEN))


def encoded_forms(value):
    """The value, its base64, and its URL-encoded forms."""
    forms = {value, base64.b64encode(value)}
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError:
        return forms
    for encoded in (quote(text, safe=""), quote(text), quote_plus(text, safe="")):
        forms.add(encoded.encode("ascii"))
    return forms


def pem_values(lines):
    """Each base64 body line of each armored block, or None if there is no block."""
    values, inside, closed = [], False, False
    for line in lines:
        if line.startswith(b"-----BEGIN "):
            inside = True
        elif line.startswith(b"-----END "):
            if inside:
                closed = True
            inside = False
        elif inside and line and b":" not in line:  # a ":" marks a header such as DEK-Info
            values.append(line)
    return values if closed else None


def json_values(node, key=""):
    if isinstance(node, dict):
        for child_key, child in node.items():
            yield from json_values(child, str(child_key).lower())
    elif isinstance(node, list):
        for child in node:
            yield from json_values(child, key)
    elif isinstance(node, str) and node and any(word in key for word in SECRET_KEY_WORDS):
        yield key, node.encode("utf-8")


def auth_password(value):
    """The password half of a decoded registry "auth" value, or None."""
    try:
        decoded = base64.b64decode(value, validate=True)
    except ValueError:
        return None
    _, colon, password = decoded.partition(b":")
    return password if colon and password else None


def token_forms(value):
    """The glpat- form, and the base64 of oauth2: plus it, as a git auth header carries it."""
    bare = value[len(TOKEN_PREFIX):] if value.startswith(TOKEN_PREFIX) else value
    prefixed = TOKEN_PREFIX + bare
    out = {base64.b64encode(b"oauth2:" + prefixed)}
    for variant in (bare, prefixed):
        if len(variant) >= MIN_LEN:
            out |= encoded_forms(variant)
    return out


def json_secret_values(data):
    """The secret strings in a JSON file, or None if it is not JSON."""
    try:
        parsed = json.loads(data)
    except ValueError:
        return None
    values = []
    for key, text in json_values(parsed):
        values.append(text)
        if key == "auth":
            password = auth_password(text)
            if password is not None:
                values.append(password)
    return values


def forms_for_file(name, data):
    """Every byte string to look for, given one private secret file."""
    lines = [line.strip() for line in data.splitlines()]
    one_line = False
    values = pem_values(lines)
    if values is not None:
        # The last line of a key is often short. The other lines still cover it.
        values = [value for value in values if len(value) >= MIN_LEN]
    elif data.lstrip()[:1] in (b"{", b"["):
        values = json_secret_values(data)
    if values is None:
        non_empty = [line for line in lines if line]
        if len(non_empty) == 1:
            values, one_line = non_empty, True
    if not values:
        raise ScanError("secret file %s has a shape this scan does not know" % name)

    forms = set()
    for value in values:
        check_length(name, value)
        forms |= encoded_forms(value)
        if one_line and "token" in name.lower():
            forms |= token_forms(value)
    return forms


def load_forms(secrets_dir):
    """A map from each searchable byte string to the names of the files it came from."""
    if not os.path.isdir(secrets_dir):
        raise ScanError("secrets folder %s not found" % secrets_dir)
    table, private = {}, 0
    for dirpath, dirnames, filenames in os.walk(secrets_dir):
        dirnames.sort()
        for name in sorted(filenames):
            if any(fnmatch.fnmatch(name.lower(), pattern) for pattern in PUBLIC_PATTERNS):
                continue
            path = os.path.join(dirpath, name)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                raise ScanError("secret file %s could not be read" % name)
            private += 1
            for form in forms_for_file(name, data):
                table.setdefault(form, set()).add(name)
    if not private:
        # An empty folder would pass every scan without checking anything.
        raise ScanError("no private secret files in %s" % secrets_dir)
    return table


def matches(data, table):
    """Yield (offset, names) for every place a known form occurs in data."""
    for form, names in table.items():
        start = data.find(form)
        while start != -1:
            yield start, names
            start = data.find(form, start + 1)


def scan_file(path, rel, table, findings):
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        raise ScanError("%s could not be read" % rel)
    for offset, names in matches(data, table):
        line = data.count(b"\n", 0, offset) + 1
        for name in names:
            findings.add("%s:%d: known-value %s" % (rel, line, name))


def scan_bundle(path, rel, table, findings):
    """Search every object in the bundle, so a value removed by a later commit still shows."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "b")
        try:
            # --mirror, not --bare, so refs outside heads and tags (merge requests) come too.
            clone = subprocess.run(
                ["git", "clone", "--mirror", "--quiet", path, repo],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        except OSError:
            raise ScanError("git is not available to read bundle %s" % rel)
        if clone.returncode != 0:
            raise ScanError("git could not clone bundle %s" % rel)
        proc = subprocess.Popen(
            ["git", "-C", repo, "cat-file", "--batch-all-objects", "--batch", "--unordered"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        try:
            while True:
                header = proc.stdout.readline()
                if not header:
                    break
                fields = header.split()
                if len(fields) != 3:
                    raise ScanError("git cat-file gave an unexpected answer for bundle %s" % rel)
                sha, size = fields[0].decode("ascii"), int(fields[2])
                body = proc.stdout.read(size)
                proc.stdout.read(1)  # the newline after each object
                for _, names in matches(body, table):
                    for name in names:
                        findings.add("%s:object %s: known-value %s" % (rel, sha, name))
        finally:
            proc.stdout.close()
            proc.wait()
        if proc.returncode != 0:
            raise ScanError("git could not list the objects of bundle %s" % rel)


def scan_tree(scan_dir, table):
    findings = set()
    for dirpath, dirnames, filenames in os.walk(scan_dir):
        dirnames.sort()
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, scan_dir).replace(os.sep, "/")
            scan_file(path, rel, table, findings)
            if name.endswith(".bundle"):
                scan_bundle(path, rel, table, findings)
    return findings


def main(argv):
    parser = argparse.ArgumentParser(description="Search a folder for the lab's own secret values.")
    parser.add_argument("--from", dest="secrets", required=True, help="the secrets folder")
    parser.add_argument("scan_dir", help="the folder to search")
    args = parser.parse_args(argv)
    try:
        if not os.path.isdir(args.scan_dir):
            raise ScanError("scan folder %s not found" % args.scan_dir)
        findings = scan_tree(args.scan_dir, load_forms(args.secrets))
    except ScanError as error:
        print("SCAN ERROR %s" % error, file=sys.stderr)
        return 2
    except Exception as error:  # a traceback could echo a value, so say only the type
        print("SCAN ERROR unexpected %s" % type(error).__name__, file=sys.stderr)
        return 2
    for finding in sorted(findings):
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
