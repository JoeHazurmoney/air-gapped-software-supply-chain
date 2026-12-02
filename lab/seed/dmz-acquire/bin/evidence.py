#!/usr/bin/env python3
"""Evidence records: the vendor files that let vetting re-check a drop inside the enclave (issue #57).

An acquire job that checked a signature or a pin keeps the files it checked against. Each goes
in the drop under `evidence/<eco>/<name>/<file>` and gets its own acquisition record
(`ecosystem: "evidence"`) in `records/<eco>/`. So the one-record-per-file rule of the drop
checks covers evidence like any content.

The roles and file names are the contract that the vetting job reads:

    index-manifest      index-manifest.json      an image's pinned index or manifest, as fetched
    cosign-key          cosign.pub               the public key the catalog pins
    cosign-signature    cosign-signature.json    `cosign download signature` output
    gpg-key             gpg-key.asc              the vendor's repository key
    gpg-metadata-key    gpg-metadata-key.asc     the vendor's repository-metadata key, when the
                                                 catalog pins one (#58)

`name` is the product id for rpm, and `<product id>--<digest16>` for oci (the image's folder name
under content/oci/). This file does not import the other scripts; the two small helpers are copies.
"""
import datetime
import hashlib
import json
import os

ROLES = ("index-manifest", "cosign-key", "cosign-signature", "gpg-key", "gpg-metadata-key")
FILES = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
         "cosign-signature": "cosign-signature.json", "gpg-key": "gpg-key.asc",
         "gpg-metadata-key": "gpg-metadata-key.asc"}


def _sha256_bytes(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def evidence_record(parent, role, name, data, source_url, verification, tool):
    """The record for one evidence file. `parent` is the image's or entry's own record (or a dict
    with its ecosystem, product_id, catalog_commit and optional job)."""
    if role not in FILES:
        raise ValueError("unknown evidence role %r" % (role,))
    eco = parent["ecosystem"]
    if eco not in ("oci", "rpm"):
        raise ValueError("evidence is carried for oci and rpm, not %r" % (eco,))
    rec = {
        "schema_version": 1,
        "product_id": parent["product_id"],
        "ecosystem": "evidence",
        "evidence_for": eco,
        "evidence_role": role,
        "source_url": source_url,
        "acquired_at": _utc_now(),
        "digest": _sha256_bytes(data),
        "size_bytes": len(data),
        "drop_path": "evidence/%s/%s/%s" % (eco, name, FILES[role]),
        "verification": verification,
        "tool": tool,
        "catalog_commit": parent["catalog_commit"],
    }
    if parent.get("job"):
        rec["job"] = parent["job"]
    return rec


def place(drop_dir, record, data, record_name):
    """Write the evidence file at its drop_path and the record in records/<eco>/, making folders."""
    target = os.path.join(drop_dir, *record["drop_path"].split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "wb") as f:
        f.write(data)
    rec_path = os.path.join(drop_dir, "records", record["evidence_for"], record_name)
    os.makedirs(os.path.dirname(rec_path), exist_ok=True)
    with open(rec_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(record, f, indent=1, sort_keys=True)
        f.write("\n")
