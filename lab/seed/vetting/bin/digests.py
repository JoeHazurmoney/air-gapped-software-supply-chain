"""Digest helper shared by the acquire, intake, vetting, release and catalog code (P2-F9-S1).

SHA-256 stays the main digest. A record may also carry stronger ones (SHA-384, SHA-512).
This module uses only the standard library, so any job image can load it. Four copies sit
under lab/seed/*/bin/ and must match this file byte for byte (test_digest_copies.py checks).
"""
import hashlib
import os
import re

KNOWN = {"sha384": 96, "sha512": 128}
_HEX = re.compile(r"[0-9a-f]+")
_BLOCK = 1024 * 1024


class DigestError(Exception):
    def __init__(self, code, detail):
        super().__init__("%s: %s" % (code, detail))
        self.code = code
        self.detail = detail


def validate(digests):
    """Check that `digests` is a non-empty dict of known names with lower-case hex of the right length."""
    if not isinstance(digests, dict) or not digests:
        raise DigestError("DIGEST_UNSUPPORTED", "digests must be a non-empty mapping")
    for name, value in digests.items():
        if name not in KNOWN:
            raise DigestError("DIGEST_UNSUPPORTED", "unknown digest algorithm %r" % (name,))
        if not isinstance(value, str) or len(value) != KNOWN[name] or not _HEX.fullmatch(value):
            raise DigestError("DIGEST_UNSUPPORTED",
                              "%s must be %d lower-case hex digits" % (name, KNOWN[name]))


def hash_file(path, algs):
    """Hash a file once, in 1 MiB blocks. Returns {"sha256": hex, <alg>: hex, ...}."""
    hashers = {"sha256": hashlib.sha256()}
    for alg in algs:
        hashers[alg] = hashlib.new(alg)
    with open(path, "rb") as f:
        while True:
            block = f.read(_BLOCK)
            if not block:
                break
            for h in hashers.values():
                h.update(block)
    return {name: h.hexdigest() for name, h in hashers.items()}


def check(path, sha256, digests):
    """Check a file against its SHA-256 and the extra digests. Raises DigestError on a difference."""
    validate(digests)
    got = hash_file(path, list(digests))
    if got["sha256"] != sha256:
        raise DigestError("DIGEST_MISMATCH", "sha256 differs for %s" % os.path.basename(path))
    for name, want in digests.items():
        if got[name] != want:
            raise DigestError("DIGEST_MISMATCH", "%s differs for %s" % (name, os.path.basename(path)))


def parse_policy(path):
    """Read extra_digests from the catalog's digests.yaml. A missing file means no extras."""
    if not os.path.exists(path):
        return []
    import yaml  # imported here so callers without PyYAML can still load the module
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    extra = data.get("extra_digests", []) if isinstance(data, dict) else None
    if not isinstance(extra, list):
        raise DigestError("DIGEST_UNSUPPORTED", "extra_digests must be a list")
    seen = set()
    for name in extra:
        if not isinstance(name, str) or name not in KNOWN:
            raise DigestError("DIGEST_UNSUPPORTED", "unknown extra digest %r" % (name,))
        if name in seen:
            raise DigestError("DIGEST_UNSUPPORTED", "extra digest %s is listed twice" % name)
        seen.add(name)
    return list(extra)
