#!/usr/bin/env python3
"""Build a test drop with one piece of tampered evidence (vetting_checks.yml, check `negative-evidence`).

Usage:
  make_vet_evidence_test_drop.py <source dir> <out dir> <drop name> swapped-key <public key file>
  make_vet_evidence_test_drop.py <source dir> <out dir> <drop name> bad-index

<source dir> holds a copy of a real, loaded drop's own files, as the intake left them in
quarantine-raw under drops/<source>/: SHA256SUMS, index.json, and every file SHA256SUMS lists
under records/ and evidence/ (same relative paths). The product files are not copied: the test
drop reuses the source drop's `files` and `images` maps, so it points at the same bytes.

The new drop is the source drop with one change:
  swapped-key  (an -rpm drop) every evidence/rpm/<product>/gpg-key.asc becomes the given key.
               The key must be an armored PUBLIC key with a fingerprint the source's key lacks.
  bad-index    (an -oci drop) the first image's index-manifest.json gets one more byte, a final
               newline. It is still JSON, but it no longer hashes to the catalog's pinned digest.
Everything else is consistent, so the drop-level check passes: SHA256SUMS lists real hashes,
each changed evidence file's record carries its new digest and size, index.json is what the
intake writes, and the ledger record says `loaded`. Only the item verdicts change.

Writes under <out dir> (which must not exist or must be empty):
  q/drops/<drop>/...        what goes into quarantine-raw (SHA256SUMS, records/, evidence/, index.json)
  ledger/drops/<drop>.json  the intake's ledger record, status loaded
Prints one JSON line: {"put": [paths under q/, in the intake's order: SHA256SUMS, the listed
records and evidence, index.json last], "tampered": [{"path", "sha256", "source_sha256"}],
"tampered_items": [item paths], "key_fingerprint": <new key, or null>}.

The second form says what vetting must answer for such a drop, from the SOURCE drop's verdict:
  make_vet_evidence_test_drop.py expect <source verdict.json> rpm|oci [<tampered item path> ...]
It prints {"counts": {passed, rejected, not-checkable}, "lines": [...], "affected": [...]}. A line is
"<item path> <verdict> <code> <failed check names> <failed check codes>", in path order, the
same text the playbook builds from the test drop's real verdict. Items the tampering reaches:
  swapped-key  every item the source verdict gave a `key` check (the whole rpm group): rejected
               KEY_MISMATCH, with that one failed check (check_rpm.py returns it for each item).
  bad-index    the tampered image: rejected NOT_PINNED, failed checks `index` (check_oci._index) and
               then `catalog-match` NOT_IN_CATALOG (P1-F4-S3: an image that is not pinned is not the
               catalog's image). The first failed check decides the verdict's code.
Every other item is as in the source. It refuses a source in which no affected item passed,
since the test would then prove nothing.
Python 3.12, standard library only. It does not import its neighbours, so `python3 -I` works.
"""
import base64
import binascii
import datetime
import hashlib
import json
import os
import posixpath
import re
import sys

DROP = re.compile(r"^drop-[0-9]{8}-[0-9]+-(oci|rpm)$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
MODES = {"swapped-key": "rpm", "bad-index": "oci"}
MAX_EVIDENCE_BYTES = 1024 * 1024  # the intake refuses larger evidence files
TEST_NOTE = "vetting_checks.yml, made by hand in the enclave (evidence tampered)"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(obj, indent=2):
    return (json.dumps(obj, sort_keys=True, indent=indent) + "\n").encode("utf-8")


def _safe(path):
    """A relative, plain path: no empty, dot or dot-dot part, no backslash, no NUL."""
    parts = path.split("/")
    return (not path.startswith("/") and "\\" not in path and "\0" not in path
            and all(p not in ("", ".", "..") for p in parts))


def _read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def _write(root, rel, data):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def key_fingerprints(armored):
    """Armored OpenPGP PUBLIC key block (bytes) -> uppercase fingerprints of its primary keys.

    Only v4 keys. A secret key, a non-key packet it cannot size, or any other format is a
    ValueError, so a private key can never be taken for the test key.
    """
    text = armored.decode("ascii", "strict")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "-----BEGIN PGP PUBLIC KEY BLOCK-----":
        raise ValueError("not an armored PGP public key block")
    try:
        end = next(i for i, ln in enumerate(lines) if ln.strip() == "-----END PGP PUBLIC KEY BLOCK-----")
        blank = next(i for i, ln in enumerate(lines) if ln.strip() == "")
    except StopIteration:
        raise ValueError("the armor has no header end or no footer")
    body = "".join(ln.strip() for ln in lines[blank + 1:end] if not ln.startswith("="))
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("the armor is not valid base64")
    out, pos = [], 0
    while pos < len(data):
        head = data[pos]
        if not head & 0x80:
            raise ValueError("not an OpenPGP packet")
        if head & 0x40:
            tag, first = head & 0x3F, data[pos + 1]
            if first < 192:
                size, used = first, 2
            elif first < 224:
                size, used = ((first - 192) << 8) + data[pos + 2] + 192, 3
            elif first == 255:
                size, used = int.from_bytes(data[pos + 2:pos + 6], "big"), 6
            else:
                raise ValueError("a packet of partial length")
        else:
            tag, kind = (head >> 2) & 0x0F, head & 3
            width = (1, 2, 4)[kind] if kind < 3 else None
            if width is None:
                raise ValueError("a packet of indefinite length")
            size, used = int.from_bytes(data[pos + 1:pos + 1 + width], "big"), 1 + width
        packet = data[pos + used:pos + used + size]
        if len(packet) != size:
            raise ValueError("a packet is cut short")
        if tag in (5, 7):
            raise ValueError("the block holds a secret key; only public keys are allowed")
        if tag == 6:
            if packet[:1] != b"\x04":
                raise ValueError("only v4 keys are supported")
            out.append(hashlib.sha1(b"\x99" + len(packet).to_bytes(2, "big") + packet).hexdigest().upper())
        pos += used + size
    if not out:
        raise ValueError("the block holds no primary key")
    return out


def _parse_sums(raw):
    listed = []  # (path, sha256), in the file's order
    for line in raw.decode("utf-8").splitlines():
        if not line:
            continue
        m = LINE.match(line)
        if not m or not _safe(m.group(2)):
            raise ValueError("a SHA256SUMS line is not 'hash  path': %r" % line[:80])
        listed.append((m.group(2), m.group(1)))
    return listed


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build(src, out, drop, mode, key_file=None):
    """Write the tree under `out`. Returns the dict the playbook reads. ValueError on bad input."""
    if mode not in MODES:
        raise ValueError("the mode is swapped-key or bad-index, not %r" % mode)
    m = DROP.match(drop)
    if not m or m.group(1) != MODES[mode]:
        raise ValueError("%s needs a drop name ending -%s: %r" % (mode, MODES[mode], drop))
    if (mode == "swapped-key") != (key_file is not None):
        raise ValueError("swapped-key takes a key file; bad-index takes none")
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise ValueError("the out dir must not exist or must be empty")

    raw_sums = _read(src, "SHA256SUMS")
    listed = _parse_sums(raw_sums)
    sums = dict(listed)
    index = json.loads(_read(src, "index.json").decode("utf-8"))
    if not isinstance(index, dict) or index.get("drop") == drop:
        raise ValueError("the source index.json is not an object, or the new drop has the source's name")
    stored_evidence = index.get("evidence")
    ev_paths = [p for p, _ in listed if p.startswith("evidence/")]
    if not ev_paths or not isinstance(stored_evidence, dict) or sorted(stored_evidence) != sorted(ev_paths):
        raise ValueError("the source drop has no evidence, or index.json and SHA256SUMS disagree about it")
    ev_paths = sorted(ev_paths)

    files = {}  # relative path under the drop -> bytes, for every records/ and evidence/ file
    for path, sha in listed:
        if path.startswith(("records/", "evidence/")):
            files[path] = _read(src, path)
            if _sha(files[path]) != sha:
                raise ValueError("the source copy of %s does not hash to SHA256SUMS" % path)

    new, key_fpr, tampered_items = {}, None, []
    if mode == "swapped-key":
        with open(key_file, "rb") as f:
            key = f.read()
        if len(key) > MAX_EVIDENCE_BYTES:
            raise ValueError("the key file is over %d bytes" % MAX_EVIDENCE_BYTES)
        new_fprs = key_fingerprints(key)
        if len(new_fprs) != 1:
            raise ValueError("the test key must hold exactly one primary key")
        key_fpr = new_fprs[0]
        targets = [p for p in ev_paths if re.fullmatch(r"evidence/rpm/[^/]+/gpg-key\.asc", p)]
        if not targets:
            raise ValueError("the source drop has no evidence/rpm/<product>/gpg-key.asc")
        for path in targets:
            try:
                old_fprs = key_fingerprints(files[path])
            except ValueError:
                old_fprs = []
            if files[path] == key or key_fpr in old_fprs:
                raise ValueError("the test key is the source's own key at %s" % path)
            new[path] = key
    else:
        images = index.get("images")
        if not isinstance(images, dict) or not images:
            raise ValueError("the source drop has no images")
        item = sorted(images)[0]
        path = "evidence/oci/%s/index-manifest.json" % posixpath.basename(item)
        if path not in files:
            raise ValueError("the source drop has no %s" % path)
        new[path] = files[path] + b"\n"
        tampered_items = [item]

    for path, data in new.items():
        if data == files[path]:
            raise ValueError("the tampered bytes equal the original at %s" % path)
        recs = [rp for rp, rec in ((p, json.loads(files[p].decode("utf-8")))
                                   for p in sorted(files) if p.startswith("records/"))
                if isinstance(rec, dict) and rec.get("ecosystem") == "evidence" and rec.get("drop_path") == path]
        if len(recs) != 1:
            raise ValueError("expected one evidence record for %s, found %d" % (path, len(recs)))
        rec = json.loads(files[recs[0]].decode("utf-8"))
        rec["digest"] = "sha256:" + _sha(data)
        rec["size_bytes"] = len(data)
        # The acquire job writes records this way (evidence.place): indent 1, keys sorted.
        files[recs[0]] = _json(rec, indent=1)
    source_hashes = {p: sums[p] for p in new}
    files.update(new)

    new_listed = [(p, _sha(files[p]) if p in files else sha) for p, sha in listed]
    new_sums = "".join("%s  %s\n" % (sha, p) for p, sha in new_listed).encode("utf-8")
    base = "drops/%s/" % drop
    new_index = {
        "drop": drop,
        "files": index.get("files", {}),
        "images": index.get("images", {}),
        "evidence": {p: base + p for p in ev_paths},
    }
    index_bytes = _json(new_index)
    known = sum(len(files[p]) for p in files) + len(new_sums)
    ledger = {
        "schema": 1, "name": drop, "status": "loaded", "handled_at": _now(),
        "pipeline_url": None, "tools_image": None, "file_count": len(new_listed) + 1,
        "total_size": known,  # what this helper holds; the product bytes are not counted
        "sums_sha256": _sha(new_sums), "sources": {}, "refused": 0, "reasons": [],
        "index": "quarantine-raw/%sindex.json" % base, "late_arrivals": [], "intake_removed_at": None,
        "test": TEST_NOTE,
    }
    # The intake's order (load_drop): SHA256SUMS, then records and evidence in listed order, index.json last.
    q_files = [(base + "SHA256SUMS", new_sums)]
    q_files += [(base + p, files[p]) for p, _ in listed if p in files]
    q_files.append((base + "index.json", index_bytes))
    for rel, data in q_files:
        _write(out, "q/" + rel, data)
    _write(out, "ledger/drops/%s.json" % drop, _json(ledger))
    return {
        "put": ["q/" + rel for rel, _ in q_files],
        "tampered": [{"path": p, "sha256": _sha(new[p]), "source_sha256": source_hashes[p]}
                     for p in sorted(new)],
        "tampered_items": tampered_items,
        "key_fingerprint": key_fpr,
    }


def _failed(item):
    return [(c.get("name"), c.get("code")) for c in item.get("checks", []) if c.get("result") == "failed"]


def _line(path, verdict, code, failed):
    return "%s %s %s %s %s" % (path, verdict, code or "-", ",".join(n for n, _ in failed) or "-",
                               ",".join(str(c) for _, c in failed) or "-")


def expect(verdict, kind, tampered_items=()):
    """What vetting must say about the test drop, from the source drop's verdict (a dict)."""
    if kind not in ("rpm", "oci"):
        raise ValueError("the kind is rpm or oci, not %r" % kind)
    items = verdict.get("items")
    if (not isinstance(items, list) or not items
            or (verdict.get("drop_check") or {}).get("result") != "passed"):
        raise ValueError("the source verdict has no items, or its drop check did not pass")
    by = {i["path"]: i for i in items}
    if kind == "rpm":
        affected = sorted(p for p, i in by.items() if "key" in [c.get("name") for c in i.get("checks", [])])
        want = [("key", "KEY_MISMATCH")]
    else:
        affected = sorted(tampered_items)
        want = [("index", "NOT_PINNED"), ("catalog-match", "NOT_IN_CATALOG")]
    if not affected or any(p not in by for p in affected):
        raise ValueError("no source item for the tampering to reach: %r" % (affected,))
    if kind == "oci" and any(by[p]["verdict"] != "passed" for p in affected):
        raise ValueError("the tampered image did not pass in the source drop")
    if not any(by[p]["verdict"] == "passed" for p in affected):
        raise ValueError("no affected item passed in the source drop, so the test would prove nothing")
    lines, counts = [], {"passed": 0, "rejected": 0, "not-checkable": 0}
    for path in sorted(by):
        item = by[path]
        if path in affected:
            row = ("rejected", want[0][1], want)
        else:
            row = (item["verdict"], item.get("code"), _failed(item))
        counts[row[0]] += 1
        lines.append(_line(path, *row))
    return {"counts": counts, "lines": lines, "affected": affected}


def main(argv):
    if len(argv) >= 4 and argv[1] == "expect":
        try:
            with open(argv[2], encoding="utf-8") as f:
                print(json.dumps(expect(json.load(f), argv[3], argv[4:]), sort_keys=True))
        except (ValueError, OSError, KeyError) as err:
            print("ERROR %s" % err, file=sys.stderr)
            return 2
        return 0
    if len(argv) not in (5, 6):
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    try:
        info = build(argv[1], argv[2], argv[3], argv[4], argv[5] if len(argv) == 6 else None)
    except (ValueError, OSError, UnicodeDecodeError) as err:
        print("ERROR %s" % err, file=sys.stderr)
        return 2
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
