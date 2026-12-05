"""Checks for `oci` catalog entries: the stored image, the pinned index, the vendor signature (P1-F4-S1).

The stored image must link back to ITS OWN entry's pin, so a mislabelled image is `rejected`.
Checks, in order: `stored` (what the registry holds hashes to the digests the drop lists),
`index` (the vendor's index manifest is a catalog pin and names the stored manifests),
`signature` (`cosign-key`: the pinned key signed the pinned digest, checked offline; `cosign-keyless`:
not checkable, as it needs the vendor's transparency log) and `catalog-match` (story P1-F4-S3: the
index check, read as a match by digest).
Missing evidence is `not-checkable NO_EVIDENCE`. A bad file is a `failed` Check (a verdict);
a tool that crashes or prints what no parser knows is a ToolError (a fault).
Python 3.12, standard library only.
"""
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import tempfile

import catalog
import evidence
import match
from tools import ToolError
from verdict import Check, FAILED, NOT_CHECKABLE, PASSED

# Copied from lab/seed/dmz-acquire/bin/acquire_oci.py (PLAIN_VARIANTS), which this job cannot import:
# variants that count as the plain platform.
PLAIN_VARIANTS = {"amd64": {None}, "arm64": {None, "v8"}}
MAX_SIGNATURE_LINES = 100


def _nc(name, code, detail):
    return Check(name, NOT_CHECKABLE, code, detail)


def _fail(name, code, detail):
    return Check(name, FAILED, code, detail)


def _stored(item, ctx):
    if ctx.registry is None:
        return _nc("stored", "NO_REGISTRY", "no quarantine registry reader is configured")
    digests = [i.get("digest") for i in item.images]
    if not digests:
        return _fail("stored", "STORED_DIGEST_MISMATCH", "the drop lists no stored manifest for this image")
    if not all(isinstance(d, str) for d in digests):  # index.json is the DMZ's: a digest is text or it is nothing
        return _fail("stored", "STORED_DIGEST_MISMATCH", "a stored manifest's digest in the drop is not text")
    for digest in digests:
        raw = ctx.registry.inspect_raw(item.product_id, digest)
        if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            return _fail("stored", "STORED_DIGEST_MISMATCH",
                         "the registry's manifest for %s does not hash to that digest" % digest)
    return Check("stored", PASSED, None, "%d stored manifest(s) hash to their digests" % len(digests))


def _plain(desc, os_, arch):
    p = desc.get("platform") if isinstance(desc, dict) else None
    p = p if isinstance(p, dict) else {}
    return (p.get("os") == os_ and p.get("architecture") == arch
            and (p.get("variant") or None) in PLAIN_VARIANTS.get(arch, {None}))


def _index(entry, stored, data):
    """-> (the index Check, the pin it matched or None). `data` is the evidence index-manifest."""
    pin = "sha256:" + hashlib.sha256(data).hexdigest()
    if pin not in catalog.image_pins(entry):
        return _fail("index", "NOT_PINNED", "the vendor's index manifest is %s, not a pin in the catalog" % pin), None
    try:
        idx = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        idx = None
    if not isinstance(idx, dict):
        return _fail("index", "PLATFORM_MISMATCH", "the pinned index manifest is not a JSON object"), pin
    if "manifests" not in idx:  # a single manifest: it is the one stored image
        if stored == [pin]:
            return Check("index", PASSED, None, "the pin is the one stored manifest"), pin
        return _fail("index", "PLATFORM_MISMATCH", "the pin is a single manifest, but the drop stores %s"
                     % (", ".join(map(str, stored)) or "nothing")), pin
    if not all(isinstance(d, str) for d in stored):  # a set() of DMZ values must not meet a list
        return _fail("index", "PLATFORM_MISMATCH", "a stored manifest's digest in the drop is not text"), pin
    descs = idx["manifests"] if isinstance(idx["manifests"], list) else []
    matched = set()
    for plat in catalog.platforms(entry):
        parts = str(plat).split("/")
        os_, arch = parts[0], parts[1] if len(parts) > 1 else ""
        found = [d for d in descs if _plain(d, os_, arch)]
        if len(found) != 1:
            return _fail("index", "PLATFORM_MISMATCH", "the pinned index lists %d plain %s manifest(s), not one"
                         % (len(found), plat)), pin
        if found[0].get("digest") not in stored:
            return _fail("index", "PLATFORM_MISMATCH", "the pinned index's %s manifest is %s, which is not stored"
                         % (plat, found[0].get("digest"))), pin
        matched.add(found[0]["digest"])
    if set(stored) != matched:  # a stored image the index does not name goes unvetted
        return _fail("index", "PLATFORM_MISMATCH", "the drop stores %s, which the pinned index does not name for "
                     "the catalog's platforms" % ", ".join(sorted(set(stored) - matched))), pin
    return Check("index", PASSED, None, "the pinned index names the stored manifest for each platform"), pin


def _line_payload(line):
    """One cosign-signature.json line -> (signature text, payload bytes, payload digest), or None."""
    try:
        rec = json.loads(line)
        sig = rec["Base64Signature"]
        payload = base64.b64decode(rec["Payload"], validate=True)
        digest = json.loads(payload)["critical"]["image"]["docker-manifest-digest"]
        base64.b64decode(sig, validate=True)
    except (ValueError, KeyError, TypeError, binascii.Error, RecursionError):
        return None  # RecursionError: a line nested too deep for json
    return (sig, payload, digest) if isinstance(sig, str) and isinstance(digest, str) else None


def _verify_blob(key, sig, payload, ctx):
    """Run the offline cosign verify-blob (spike.md). True: verified. False: a bad signature."""
    work = tempfile.mkdtemp(prefix="cosign-", dir=ctx.workdir)
    try:
        for name, data in (("cosign.pub", key), ("sig.b64", sig.encode("ascii")), ("payload.json", payload)):
            with open(os.path.join(work, name), "wb") as f:
                f.write(data)
        rc, _, stderr = ctx.tools.run(["cosign", "verify-blob", "--key", os.path.join(work, "cosign.pub"),
                                       "--signature", os.path.join(work, "sig.b64"), "--insecure-ignore-tlog",
                                       os.path.join(work, "payload.json")])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    text = stderr.decode("utf-8", "replace")
    if rc == 0 and "Verified OK" in text:
        return True
    # A bad signature is exit 1 with an "invalid"/"verification error" text. Seen in vet-tools (cosign
    # v3.1.4): "invalid signature when validating ASN.1 encoded signature" (wrong payload or flipped byte)
    # and "ecdsa: Invalid IEEE_P1363 encoded bytes" (junk signature). The RSA ("crypto/rsa: verification
    # error") and ed25519 texts are from Go and sigstore source, NOT run here: the image has no openssl,
    # and cosign makes only ECDSA keys. Anything else at exit 1 (loading the key, TUF) is a fault.
    if rc == 1 and "loading" not in text and re.search(r"invalid|verification error", text, re.I):
        return False
    raise ToolError("cosign verify-blob did not run properly (exit %d)" % rc)


def _signature(entry, found, loaded, pin, ctx):
    if "cosign-key" not in found or "cosign-signature" not in found:
        return _nc("signature", "NO_EVIDENCE", "the drop has no copy of the vendor's cosign key and signature")
    want = (entry.get("verification") or {}).get("cosign_key_sha256")
    if not isinstance(want, str) or not want:
        return _nc("signature", "NO_PIN", "the catalog entry pins no cosign_key_sha256")
    key = loaded["cosign-key"]
    if hashlib.sha256(key).hexdigest() != want.lower():
        return _fail("signature", "KEY_MISMATCH", "the key file's sha256 is not the catalog's cosign_key_sha256")
    pins = [pin] if pin else catalog.image_pins(entry)
    # Only the first MAX_SIGNATURE_LINES lines are tried: a real file has one line per signature.
    for line in loaded["cosign-signature"].decode("utf-8", "replace").splitlines()[:MAX_SIGNATURE_LINES]:
        parsed = _line_payload(line) if line.strip() else None
        if parsed and parsed[2] in pins and _verify_blob(key, parsed[0], parsed[1], ctx):
            return Check("signature", PASSED, None, "the pinned key signed the pinned digest %s" % parsed[2])
    return _fail("signature", "SIGNATURE_INVALID",
                 "no line of the signature file is a valid signature, by the pinned key, of the pinned digest")


def check_image(item, entry, ctx):
    """The image's checks, in order: stored, index, signature (cosign entries only), catalog-match."""
    method = (entry.get("verification") or {}).get("method")
    cosign = method == "cosign-key"
    stored = _stored(item, ctx)
    found = evidence.find(ctx.dm, item)
    roles = ("index-manifest",) + (("cosign-key", "cosign-signature") if cosign else ())
    loaded = evidence.load(ctx.nexus, ctx.dm, {r: found[r] for r in roles if r in found})
    pin = None
    if "index-manifest" not in loaded:
        index = _nc("index", "NO_EVIDENCE", "the drop has no copy of the vendor's index manifest")
    else:
        index, pin = _index(entry, [i.get("digest") for i in item.images], loaded["index-manifest"])
    out = [stored, index]
    if cosign:
        out.append(_signature(entry, found, loaded, pin, ctx))
    elif method == "cosign-keyless":
        out.append(_nc("signature", "NO_OFFLINE_CHECK", "a keyless signature needs the vendor's transparency log"))
    # The index check already compares the index manifest with the entry's pins, so it is the match.
    out.append(match.from_check(index, entry["id"], "digest", pin or ""))
    return out
