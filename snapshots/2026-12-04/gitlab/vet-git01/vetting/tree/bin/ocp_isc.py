"""The image set config and the set name for OpenShift promotion (story P1-F5-S2).

Promotion loads a vetted oc-mirror archive into the approved registry with `oc-mirror --v2`
disk-to-mirror. That run needs the same image set config (ISC) the DMZ used to build the archive,
so it is rebuilt here from the catalog entry. `set12` names each set of archives.
Python 3.12, standard library only.
"""
import hashlib
import re

# Copied from lab/seed/dmz-acquire/bin/acquire_ocp.py at commit 9a56b2e: REF_RE, parse_ref, pinned and
# build_isc. The vetting job does not ship DMZ code, so it cannot import them. Only the error class
# differs. test_isc_matches_acquire fails when the two builders drift apart.
REF_RE = re.compile(
    r"^(?P<repo>[a-z0-9.-]+(?::[0-9]+)?/[a-z0-9._/-]+?)(?::(?P<tag>[A-Za-z0-9._-]+))?"
    r"@(?P<digest>sha256:[0-9a-f]{64})$")


class EntryError(Exception):
    """An image reference in the catalog entry is not registry/repo[:tag]@sha256:<64 hex>."""


def parse_ref(ref):
    """(repo, tag or None, digest) of registry/repo[:tag]@sha256:<64 hex>."""
    m = REF_RE.match(ref or "")
    if not m:
        raise EntryError(f"{ref!r} is not registry/repo[:tag]@sha256:<64 hex>")
    return m.group("repo"), m.group("tag"), m.group("digest")


def pinned(ref):
    """The reference with its tag dropped: oc-mirror refuses a tag and a digest together."""
    repo, _, digest = parse_ref(ref)
    return f"{repo}@{digest}"


def build_isc(entry):
    """The v2 ImageSetConfiguration for an ocp entry."""
    src = entry.get("source") or {}
    mirror = {}
    if src.get("release"):
        rel = src["release"]
        mirror["platform"] = {"channels": [{"name": rel["channel"], "minVersion": rel["version"],
                                            "maxVersion": rel["version"]}]}
    ops = src.get("operators")
    if ops:
        packages = []
        for p in ops["packages"]:
            v = str(p["version"]).lstrip("v")
            packages.append({"name": p["name"], "channels": [{"name": p["channel"], "minVersion": v, "maxVersion": v}]})
        mirror["operators"] = [{"catalog": pinned(ops["catalog"]), "packages": packages}]
    if src.get("additional_images"):
        mirror["additionalImages"] = [{"name": pinned(r)} for r in src["additional_images"]]
    return {"apiVersion": "mirror.openshift.io/v2alpha1", "kind": "ImageSetConfiguration", "mirror": mirror}


def set12(archive_hashes):
    """A 12-hex name for one set of archives, from their sha256 values.

    The bytes are fixed here and nowhere else: the sorted hashes, one newline between them, no
    newline at the end. The name then stays the same however the list was ordered, and a changed
    archive gives a new name, so a retry never mixes two sets in one folder.
    """
    return hashlib.sha256("\n".join(sorted(archive_hashes)).encode("utf-8")).hexdigest()[:12]
