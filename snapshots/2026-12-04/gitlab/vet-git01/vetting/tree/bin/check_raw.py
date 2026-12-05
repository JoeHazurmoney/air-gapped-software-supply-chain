"""Checks for `raw` catalog entries: a pinned sha256, and a ClamAV .cvd signature (P1-F4-S1).

Both take the local file. A bad file is a `failed` Check (a verdict). A tool that will not
run is a ToolError (a fault). Python 3.12, standard library only.
"""
import hashlib

from tools import parse_sigtool_info
from verdict import Check, FAILED, PASSED

BLOCK = 1024 * 1024


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def pin_of(entry):
    """The entry's sha256 pin, lower case. Both the hash check and the catalog match read it here."""
    return str((entry.get("verification") or {}).get("sha256", "")).lower()


def check_sha256(local, entry):
    """The file must hash to THIS entry's pin: a mislabelled file fails here."""
    pin = pin_of(entry)
    actual = sha256_of(local)
    if actual == pin:
        return Check("sha256", PASSED, None, "sha256 equals the catalog pin %s" % pin)
    return Check("sha256", FAILED, "HASH_MISMATCH", "pin %s, actual %s" % (pin, actual))


def check_cvd(local, name, entry, tools):
    """A ClamAV database: it must be one the entry lists, and sigtool must verify it."""
    listed = (entry.get("source") or {}).get("files") or []
    if name not in listed:
        return Check("cvd-signature", FAILED, "NOT_LISTED",
                     "%s is not in the entry's files (%s)" % (name, ", ".join(listed)))
    rc, stdout, stderr = tools.run(["sigtool", "--info", local])
    verified, version, code = parse_sigtool_info(rc, stdout, stderr)
    if code:
        return Check("cvd-signature", FAILED, code, "sigtool --info cannot read the file's CVD header")
    suffix = " (Version %s)" % version if version else ""
    if verified:
        return Check("cvd-signature", PASSED, None, "sigtool --info: Verification OK.%s" % suffix)
    return Check("cvd-signature", FAILED, "SIGNATURE_INVALID",
                 "sigtool --info does not say 'Verification OK.'%s" % suffix)
