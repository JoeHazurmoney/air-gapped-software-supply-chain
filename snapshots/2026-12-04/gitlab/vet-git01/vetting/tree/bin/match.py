"""The `catalog-match` check: does the merged catalog name this item? (story P1-F4-S3)

Every item ends with one `catalog-match` check. It passes only when the item's own bytes or
header equal something the catalog entry states (a pin, a digest, a package list, a listing).
The product id on the record only picks the entry; it is a label from the DMZ, so it proves
nothing by itself. A passed check carries the fact it found, in `Check.match`.
Python 3.12, standard library only.
"""
from verdict import Check, FAILED, NOT_CHECKABLE, PASSED

CHECK = "catalog-match"
# How the item was matched: by a package name-epoch-version-release-arch, an image digest,
# a file hash, a file name the entry lists, a metadata file, a vendor listing, or an OCP mirror set.
BY = ("nevra", "digest", "sha256", "file-name", "metadata", "listing", "ocp")
# The checks check_rpm makes. A failed one means the package or its repo is not trusted.
_RPM_CHECKS = ("key", "package-signature", "package-header", "repomd", "repodata", "rpm-file")


def nevra_string(name, epoch, version, release, arch):
    """The catalog's spelling of a package: name-[epoch:]version-release.arch (no epoch when it is 0)."""
    return "%s-%s%s-%s.%s" % (name, "%d:" % epoch if epoch else "", version, release, arch)


def passed(entry_id, by, value, detail):
    if by not in BY:
        raise ValueError("catalog-match 'by' must be one of %s, not %r" % (", ".join(BY), by))
    return Check(CHECK, PASSED, None, detail, match={"entry": entry_id, "by": by, "value": value})


def failed(code, detail):
    return Check(CHECK, FAILED, code, detail)


def not_checkable(code, detail):
    return Check(CHECK, NOT_CHECKABLE, code, detail)


def from_check(check, entry_id, by, value):
    """Turn a checker's own check into the match: its pass is the match, its failure is no match."""
    if check.result == PASSED:
        return passed(entry_id, by, value, check.detail)
    detail = "%s: %s" % (check.name, check.detail)
    if check.result == FAILED:
        return failed("NOT_IN_CATALOG", detail)
    return not_checkable(check.code, detail)


def ensure(checks):
    """The item's checks with exactly one `catalog-match`, last.

    A checker that made none gets a `not-checkable` one. It copies the code of the first check
    that did not pass, so the audit record says why. Only when nothing explains it is the code
    METHOD_NOT_SUPPORTED, as S1's `method` check says. A failed rpm check reads as UNTRUSTED_HEADER.
    """
    found = [c for c in checks if c.name == CHECK]
    if len(found) > 1:
        raise AssertionError("an item has %d catalog-match checks" % len(found))
    rest = [c for c in checks if c.name != CHECK]
    if found:
        return rest + found
    why = next((c for c in rest if c.result != PASSED), None)
    if why is None:
        return rest + [not_checkable("METHOD_NOT_SUPPORTED", "no catalog match is made for this item yet")]
    code = why.code
    if why.result == FAILED and why.name in _RPM_CHECKS:
        code = "UNTRUSTED_HEADER"
    return rest + [not_checkable(code, "not decided: the %s check did not pass (%s)" % (why.name, why.code))]
