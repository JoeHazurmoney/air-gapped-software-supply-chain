"""Find and read a drop item's vendor evidence (story P1-F4-S1).

The only module that knows #57's layout (evidence/<eco>/<name>/<file>, one record per file).
Records are a map, never proof: `load` checks each file's bytes against SHA256SUMS.
Drops from before #57 have no evidence, so `find` returns {} for them.
"""
import hashlib
import posixpath

from drop_map import MapError, get_capped

FILES = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
         "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc",
         "gpg-metadata-key": "gpg-metadata-key.asc"}


def _eco(item):
    return "oci" if item.kind == "image" else (item.record or {}).get("ecosystem")


def folder_for(item):
    if item.kind == "image":
        return "evidence/oci/" + posixpath.basename(item.path)
    if (item.kind == "file" and (item.record or {}).get("ecosystem") == "rpm"
            and isinstance(item.product_id, str) and item.product_id):
        return "evidence/rpm/" + item.product_id
    return None


def find(dm, item):
    """Role to quarantine-raw path, for the evidence records that match this item."""
    folder = folder_for(item)
    found = {}
    if folder is None:
        return found
    stored = dm.index.get("evidence", {})
    for rpath, rec in sorted(dm.records.items()):
        if (rec.get("ecosystem") != "evidence" or rec.get("evidence_for") != _eco(item)
                or rec.get("product_id") != item.product_id):
            continue
        dp = rec.get("drop_path")
        if not isinstance(dp, str) or posixpath.dirname(dp) != folder:
            continue  # another image of the same product, or not this item's folder
        role = rec.get("evidence_role")
        if not isinstance(role, str) or role not in FILES or posixpath.basename(dp) != FILES[role]:
            raise MapError("BAD_MAP", "an evidence record's role does not match its file name", [rpath])
        if role in found:
            raise MapError("BAD_MAP", "two evidence records claim one role", [rpath])
        if dp not in stored:
            raise MapError("BAD_MAP", "an evidence record's file is not in index.json", [dp])
        found[role] = stored[dp]
    return found


def load(nexus, dm, found):
    """Fetch each file. Bytes that differ from SHA256SUMS are MAP_CHANGED."""
    by_q = {q: p for p, q in dm.index.get("evidence", {}).items()}
    out = {}
    for role, qpath in found.items():
        dp = by_q.get(qpath)
        if dp is None:
            raise MapError("BAD_MAP", "an evidence path is not in index.json", [qpath])
        data = get_capped(nexus, qpath)
        if hashlib.sha256(data).hexdigest() != dm.listed.get(dp):
            raise MapError("MAP_CHANGED", "an evidence file differs from SHA256SUMS", [dp])
        out[role] = data
    return out
