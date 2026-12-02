#!/usr/bin/env python3
"""Build the vetting job's negative test drop (vetting_checks.yml, check `negative`).

Usage:
  make_vet_test_drop.py [--eicar] <out dir> <drop name> <product id> <pin sha256> [<file name>]
  make_vet_test_drop.py --extra <out dir> <drop> <raw pid> <raw pin> <raw file> <rpm label pid>
                        <rpm sha256> <rpm file> <rpm nevra> <gpg key file>

Writes a loaded raw drop, as the intake leaves it, under <out dir>:
  q/                 what goes into the quarantine-raw repository (same paths)
    sha256/<actual>/<file>                  the file, filed by its real hash
    drops/<drop>/SHA256SUMS                 lists the file and its record (real hashes)
    drops/<drop>/records/raw/<pid>--<file>.json
    drops/<drop>/index.json
  ledger/drops/<drop>.json                  the intake's ledger record, status loaded

The file's bytes do NOT hash to the pin. The record still claims the pin as its digest, as a
lying DMZ would. Vetting must catch that by checking the bytes against the catalog's pin,
and say HASH_MISMATCH. <file name> defaults to the community.general collection's name.
With --eicar the file is the standard antivirus test file, so the malware scan must reject it
(vetting_checks.yml, check `malware`). The record's digest is then the file's real hash, so the
pin check does not reject it; only the scan does. <product id> must be grype-db (a real catalog
entry with no offline check), <pin> is ignored, and <file name> defaults to vetting-s2-eicar.txt.
The test file is never stored in this source: eicar_bytes() builds it at run time from two
reversed halves. Run it only where a virus scanner may not delete it (the PXE VM, never Windows).
Prints one JSON line: {"actual", "file", "put": [paths under q/, in upload order]}.

With --extra the drop holds three items, for the catalog-match check (vetting_checks.yml, check
`extra`). Two are real files that are already in quarantine-raw, so they are not in `put`:
  content/raw/<raw pid>/<raw file>          the real pinned file, at sha256/<raw pin>/<raw file>
  content/rpm/<rpm label pid>/<rpm file>    a real package, at sha256/<rpm sha256>/<rpm file>
The third, content/raw/not-in-catalog-test/extra.txt, is new, and its product is not in the catalog.
The package's record says <rpm nevra> under <rpm label pid>. Its evidence is <gpg key file>, a
public key, at evidence/rpm/<rpm label pid>/gpg-key.asc with its record. Prints one JSON line:
{"put": [paths under q/, in upload order], "reuse": [the two paths in quarantine-raw, with no q/]}.
Python 3.12, standard library only.
"""
import hashlib
import json
import os
import re
import sys

DROP = re.compile(r"^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp|catalog))?$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
PID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_FILE = "community-general-14.0.1.tar.gz"
CONTENT = b"not the vendor's file\n"
EICAR_FILE = "vetting-s2-eicar.txt"
EICAR_PRODUCT = "grype-db"
# The two halves of the test file, each written backwards. Neither half is a virus signature.
_EICAR_HALVES = (r"-RACIE$}7)CC7)^P(45XZP\4[PA@%P!O5X", r"*H+H$!ELIF-TSET-SURIVITNA-DRADNATS")
TEST_NOTE = "vetting_checks.yml, made by hand in the enclave"
EXTRA_PRODUCT = "not-in-catalog-test"
EXTRA_NAME = "extra.txt"
EXTRA_BYTES = b"vetting_checks.yml: a file that no catalog entry names\n"
NEVRA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~^:-]{0,199}$")
PUBLIC_KEY = b"-----BEGIN PGP PUBLIC KEY BLOCK-----"
MAX_KEY_BYTES = 1024 * 1024


def eicar_bytes():
    """The 68-byte standard antivirus test file, joined from its reversed halves."""
    return "".join(half[::-1] for half in _EICAR_HALVES).encode("ascii")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(obj):
    return (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _put(root, rel, data):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def build(out_dir, drop, product_id, pin, file_name=None, eicar=False):
    """Write the tree. Returns {"actual", "file", "put"}. ValueError on a bad argument.

    With eicar=True the content is the antivirus test file, the record claims its real hash, the
    product must be grype-db and `pin` is ignored.
    """
    if file_name is None:
        file_name = EICAR_FILE if eicar else DEFAULT_FILE
    if not DROP.match(drop) or drop.endswith("-catalog"):
        raise ValueError("not a drop name: %r" % drop)
    if not PID.match(product_id):
        raise ValueError("not a product id: %r" % product_id)
    if not NAME.match(file_name):
        raise ValueError("not a plain file name: %r" % file_name)
    if eicar:
        if product_id != EICAR_PRODUCT:
            raise ValueError("--eicar needs the product id %s, not %r" % (EICAR_PRODUCT, product_id))
        content = eicar_bytes()
        actual = pin = _sha(content)  # the record tells the truth; the scan is the test
    else:
        if not HEX64.match(pin):
            raise ValueError("the pin must be 64 lowercase hex characters")
        content = CONTENT
        actual = _sha(content)
        if actual == pin:
            raise ValueError("the pin equals the file's hash: this would not be a negative test")

    item = "content/raw/%s/%s" % (product_id, file_name)
    rec_path = "records/raw/%s--%s.json" % (product_id, file_name)
    qpath = "sha256/%s/%s" % (actual, file_name)
    base = "drops/%s/" % drop
    record = {
        "schema_version": 1, "ecosystem": "raw", "product_id": product_id,
        "source_url": "https://example.invalid/vetting-checks/%s" % file_name,
        "acquired_at": "2026-11-25T00:00:00Z",
        "verification": {"method": "sha256", "result": "ok"},
        "tool": "make_vet_test_drop.py", "catalog_commit": "0" * 40,
        "drop_path": item,
        "digest": "sha256:" + pin,  # the lie: the file does not hash to this (the truth with --eicar)
    }
    rec_bytes = _json(record)
    listed = sorted([(item, actual), (rec_path, _sha(rec_bytes))])
    sums = "".join("%s  %s\n" % (h, p) for p, h in listed).encode("utf-8")
    index = {"drop": drop, "files": {item: qpath}, "images": {}}
    ledger = {
        "schema": 1, "name": drop, "status": "loaded", "handled_at": "2026-11-25T00:00:00Z",
        "pipeline_url": None, "tools_image": None, "file_count": 4, "total_size": len(content),
        "sums_sha256": _sha(sums), "sources": {}, "refused": 0, "reasons": [],
        "index": "quarantine-raw/%sindex.json" % base, "late_arrivals": [], "intake_removed_at": None,
        "test": TEST_NOTE,
    }
    # The same order the intake uses: files, then SHA256SUMS and records, index.json last.
    q_files = [(qpath, content), (base + "SHA256SUMS", sums), (base + rec_path, rec_bytes),
               (base + "index.json", _json(index))]
    for rel, data in q_files:
        _put(out_dir, "q/" + rel, data)
    _put(out_dir, "ledger/drops/%s.json" % drop, _json(ledger))
    return {"actual": actual, "file": file_name, "put": ["q/" + rel for rel, _ in q_files]}


def _extra_record(ecosystem, pid, digest, **more):
    rec = {
        "schema_version": 1, "ecosystem": ecosystem, "product_id": pid,
        "source_url": "https://example.invalid/vetting-checks/extra",
        "acquired_at": "2026-11-25T00:00:00Z",
        "verification": {"method": "sha256", "result": "verified"},
        "tool": "make_vet_test_drop.py", "catalog_commit": "0" * 40,
        "digest": "sha256:" + digest,
    }
    rec.update(more)
    return rec


def build_extra(out_dir, drop, raw_pid, raw_pin, raw_file, rpm_pid, rpm_sha, rpm_file, rpm_nevra, key_file):
    """Write the three-item tree. Returns {"put", "reuse"}. ValueError on a bad argument or key file."""
    if not DROP.match(drop) or drop.endswith("-catalog"):
        raise ValueError("not a drop name: %r" % drop)
    for pid in (raw_pid, rpm_pid):
        if not PID.match(pid):
            raise ValueError("not a product id: %r" % pid)
    for name in (raw_file, rpm_file):
        if not NAME.match(name):
            raise ValueError("not a plain file name: %r" % name)
    for sha in (raw_pin, rpm_sha):
        if not HEX64.match(sha):
            raise ValueError("a hash must be 64 lowercase hex characters")
    if not isinstance(rpm_nevra, str) or not NEVRA.match(rpm_nevra):
        raise ValueError("not a package name-version-release.arch: %r" % rpm_nevra)
    try:
        with open(key_file, "rb") as f:
            key = f.read(MAX_KEY_BYTES + 1)
    except OSError as err:
        raise ValueError("cannot read the key file: %s" % err)
    if len(key) > MAX_KEY_BYTES or not key.startswith(PUBLIC_KEY):
        raise ValueError("the key file is not an armored PGP public key, or is over %d bytes" % MAX_KEY_BYTES)

    extra_sha = _sha(EXTRA_BYTES)
    items = [  # (item path, stored path, hash, ecosystem, product id, record fields)
        ("content/raw/%s/%s" % (raw_pid, raw_file), "sha256/%s/%s" % (raw_pin, raw_file), raw_pin,
         "raw", raw_pid, {}),
        ("content/raw/%s/%s" % (EXTRA_PRODUCT, EXTRA_NAME), "sha256/%s/%s" % (extra_sha, EXTRA_NAME), extra_sha,
         "raw", EXTRA_PRODUCT, {}),
        ("content/rpm/%s/%s" % (rpm_pid, rpm_file), "sha256/%s/%s" % (rpm_sha, rpm_file), rpm_sha,
         "rpm", rpm_pid, {"nevra": rpm_nevra}),
    ]
    base = "drops/%s/" % drop
    key_path = "evidence/rpm/%s/gpg-key.asc" % rpm_pid
    key_rec_path = "records/rpm/%s--gpg-key.json" % rpm_pid
    key_rec = _extra_record("evidence", rpm_pid, _sha(key), evidence_for="rpm", evidence_role="gpg-key",
                            drop_path=key_path, size_bytes=len(key))
    drop_files = {key_path: key, key_rec_path: _json(key_rec)}  # under drops/<drop>/
    listed = {key_path: _sha(key), key_rec_path: _sha(drop_files[key_rec_path])}
    index = {"drop": drop, "files": {}, "images": {}, "evidence": {key_path: base + key_path}}
    for path, qpath, sha, eco, pid, more in items:
        rec_path = "records/%s/%s--%s.json" % (eco, pid, path.rsplit("/", 1)[1])
        drop_files[rec_path] = _json(_extra_record(eco, pid, sha, drop_path=path, **more))
        listed[path], listed[rec_path] = sha, _sha(drop_files[rec_path])
        index["files"][path] = qpath
    sums = "".join("%s  %s\n" % (h, p) for p, h in sorted(listed.items())).encode("utf-8")
    ledger = {
        "schema": 1, "name": drop, "status": "loaded", "handled_at": "2026-11-25T00:00:00Z",
        "pipeline_url": None, "tools_image": None, "file_count": len(listed) + 2,
        "total_size": len(EXTRA_BYTES) + len(sums) + sum(len(d) for d in drop_files.values()),
        "sums_sha256": _sha(sums), "sources": {}, "refused": 0, "reasons": [],
        "index": "quarantine-raw/%sindex.json" % base, "late_arrivals": [], "intake_removed_at": None,
        "test": TEST_NOTE,
    }
    # The intake's order: the new product file, then SHA256SUMS, records and evidence, index.json last.
    q_files = [("sha256/%s/%s" % (extra_sha, EXTRA_NAME), EXTRA_BYTES), (base + "SHA256SUMS", sums)]
    q_files += [(base + p, drop_files[p]) for p in sorted(drop_files)]
    q_files.append((base + "index.json", _json(index)))
    for rel, data in q_files:
        _put(out_dir, "q/" + rel, data)
    _put(out_dir, "ledger/drops/%s.json" % drop, _json(ledger))
    return {"put": ["q/" + rel for rel, _ in q_files], "reuse": [items[0][1], items[2][1]]}


def main(argv):
    if "--extra" in argv:
        args = [a for a in argv[1:] if a != "--extra"]
        if len(args) != 10:
            print(__doc__.split("\n\n")[0], file=sys.stderr)
            return 2
        try:
            info = build_extra(*args)
        except ValueError as err:
            print("ERROR %s" % err, file=sys.stderr)
            return 2
        print(json.dumps(info, sort_keys=True))
        return 0
    args = [a for a in argv[1:] if a != "--eicar"]
    eicar = len(args) != len(argv) - 1
    if len(args) not in (4, 5):
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    try:
        info = build(*args, eicar=eicar)
    except ValueError as err:
        print("ERROR %s" % err, file=sys.stderr)
        return 2
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
