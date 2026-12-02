#!/usr/bin/env python3
"""Acquire the catalog's container images by digest (story P1-F2-S2).

For every image of every `oci` catalog entry:

1. Check the vendor's signature first, where the entry says the vendor signs
   (`cosign-key`, `cosign-keyless`), so nothing unsigned is downloaded. The
   key comes from the catalog's pinned URL and must match its pinned sha256,
   and the signature must cover the pinned digest in the pinned repository.
   An entry with method `digest` is recorded as `unsigned-digest-pinned`.
2. Fetch what the pinned digest names (usually a multi-arch index) and check
   that its bytes hash to the pin.
3. Take each platform the entry lists (`source.platforms`, default
   linux/amd64) from that index and copy it by its own digest with
   `skopeo copy --preserve-digests` into an OCI layout.
4. Re-hash the layout: every stored manifest must be the one the index names,
   and every blob must match its digest and size.
5. Write one acquisition record (catalog/schema/acquisition-record.schema.json),
   validated against the schema when --schema is given.

Any failure fails the image with a coded ERROR line, and the run exits 1.
The images' content is discarded after verification (--keep keeps it); the
records are what the job keeps. With --drop <dir>, each verified layout moves
into the drop instead, as content/oci/<id>--<digest16>/, and its record gets
that `drop_path` and is also written to <dir>/records/oci/. An image that
fails is not moved. --drop and --keep conflict.

With --drop, each image also brings its vendor evidence (issue #57), under
evidence/oci/<id>--<digest16>/: the pinned index manifest's exact bytes, and for
`cosign-key` images the public key and `cosign download signature`'s output. Each file has its
own record in <dir>/records/oci/ and in --records. A failed image leaves none of it.

    acquire_oci.py --catalog <catalog>/entries --catalog-commit <sha> \
        --records records/oci --work /tmp/oci [--schema <schema>] [--only <id>] [--keep | --drop <dir>]

Runs on the distro's Python 3.12 in the acquire-tools image (AlmaLinux 10).
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

import yaml

import evidence
import ledger

# registry/repo[:tag]@sha256:<hex>, as catalog-entry.schema.json's digest_ref
REF_RE = re.compile(
    r"^(?P<repo>[a-z0-9.-]+(?::[0-9]+)?/[a-z0-9._/-]+?)(?::(?P<tag>[A-Za-z0-9._-]+))?"
    r"@(?P<digest>sha256:[0-9a-f]{64})$")
INDEX_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
DEFAULT_PLATFORMS = ["linux/amd64"]
# Variants that count as the plain platform. amd64's v2/v3 builds are other
# images (AlmaLinux ships one beside the plain amd64); arm64 is v8 either way.
PLAIN_VARIANTS = {"amd64": {None}, "arm64": {None, "v8"}}
REF_NAME = "org.opencontainers.image.ref.name"
# A catalog id, as catalog-entry.schema.json has it; checked again here because ids name paths
ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$")
MAX_KEY_BYTES = 1 << 20
SCHEMA_VERSION = 1


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def sha256_bytes(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ref(ref):
    """(repo, tag or None, digest). The tag is the catalog's label only: skopeo
    refuses a tag and a digest together, and the digest is what's fetched."""
    m = REF_RE.match(ref or "")
    if not m:
        raise AcquireError("NOT_DIGEST_PINNED", f"{ref!r} is not registry/repo[:tag]@sha256:<64 hex>")
    return m.group("repo"), m.group("tag"), m.group("digest")


def platform_name(p):
    p = p or {}
    name = f"{p.get('os', 'unknown')}/{p.get('architecture', 'unknown')}"
    return name + (f"/{p['variant']}" if p.get("variant") else "")


def is_platform(p, wanted):
    """Is platform dict p the plain build of wanted ("os/arch")?"""
    os_, arch = wanted.split("/")[:2]
    p = p or {}
    return (p.get("os") == os_ and p.get("architecture") == arch
            and (p.get("variant") or None) in PLAIN_VARIANTS.get(arch, {None}))


def select_platforms(index, wanted):
    """[(platform name, descriptor)] for each wanted os/arch: exactly one plain match."""
    out = []
    for w in wanted:
        hits = [m for m in index.get("manifests", []) if is_platform(m.get("platform"), w)]
        if not hits:
            have = sorted(platform_name(m.get("platform")) for m in index.get("manifests", []))
            raise AcquireError("PLATFORM_NOT_IN_INDEX", f"{w} is not in the pinned index (it has {have})")
        if len(hits) > 1:
            raise AcquireError("PLATFORM_AMBIGUOUS",
                               f"{w} matches {len(hits)} manifests: {[h['digest'] for h in hits]}")
        out.append((platform_name(hits[0]["platform"]), hits[0]))
    return out


def check_fetched(raw, pinned, what):
    got = sha256_bytes(raw)
    if got != pinned:
        raise AcquireError("DIGEST_MISMATCH", f"{what}: fetched bytes hash to {got}, the pin is {pinned}")


def load_json(data, what):
    try:
        doc = json.loads(data)
    except ValueError as e:
        raise AcquireError("MANIFEST_INVALID", f"{what} is not JSON: {e}") from e
    if not isinstance(doc, dict):
        raise AcquireError("MANIFEST_INVALID", f"{what} is not a JSON object")
    return doc


def check_signature(claims, repo, pinned):
    """cosign's verified claims must cover the pinned digest in the pinned repo.
    cosign checks the digest itself; the repo it doesn't, so a signature
    copied from another repo would otherwise pass."""
    if not isinstance(claims, list) or not claims:
        raise AcquireError("SIGNATURE_INVALID", "cosign returned no verified signatures")
    for c in claims:
        crit = (c or {}).get("critical") or {}
        signed = (crit.get("image") or {}).get("docker-manifest-digest")
        ref = (crit.get("identity") or {}).get("docker-reference")
        if signed != pinned:
            raise AcquireError("SIGNATURE_INVALID", f"a signature covers {signed}, not the pin {pinned}")
        if ref != repo:
            raise AcquireError("SIGNATURE_INVALID", f"a signature names repository {ref}, not {repo}")
    return pinned


def verify_layout(layout, expected):
    """Re-hash an OCI layout. expected: {ref name: manifest digest}. Returns
    {ref name: {"media_type", "size_bytes"}} and the total of all blobs these
    manifests use, each counted once."""
    blobs = os.path.join(layout, "blobs", "sha256")

    def check_blob(desc, what):
        digest = desc.get("digest", "")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise AcquireError("DIGEST_MISMATCH", f"{what}: unexpected digest {digest!r}")
        path = os.path.join(blobs, digest.split(":", 1)[1])
        if not os.path.isfile(path):
            raise AcquireError("BLOB_MISSING", f"{what} {digest} is not in the layout")
        got = sha256_file(path)
        if got != digest:
            raise AcquireError("DIGEST_MISMATCH", f"{what}: stored bytes hash to {got}, not {digest}")
        size = os.path.getsize(path)
        if "size" in desc and desc["size"] != size:
            raise AcquireError("SIZE_MISMATCH", f"{what} {digest}: {size} bytes, the descriptor says {desc['size']}")
        return digest, size

    try:
        with open(os.path.join(layout, "index.json"), encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError) as e:
        raise AcquireError("BLOB_MISSING", f"no readable index.json in {layout}: {e}") from e
    by_name = {}
    for m in index.get("manifests", []):
        name = (m.get("annotations") or {}).get(REF_NAME)
        if name:
            by_name.setdefault(name, []).append(m)

    out, seen = {}, {}
    for name, want in expected.items():
        found = by_name.get(name, [])
        if len(found) != 1:
            raise AcquireError("BLOB_MISSING", f"{name}: {len(found)} manifests in index.json, want 1")
        desc = found[0]
        if desc.get("digest") != want:
            raise AcquireError("DIGEST_MISMATCH", f"{name}: stored manifest is {desc.get('digest')}, the index names {want}")
        digest, size = check_blob(desc, f"{name} manifest")
        seen[digest] = size
        with open(os.path.join(blobs, digest.split(":", 1)[1]), "rb") as f:
            manifest = load_json(f.read(), f"{name} manifest")
        if manifest.get("mediaType") in INDEX_TYPES or "manifests" in manifest:
            raise AcquireError("DIGEST_MISMATCH", f"{name}: stored an index where a platform manifest was expected")
        total = size
        for i, d in enumerate([manifest.get("config") or {}] + list(manifest.get("layers") or [])):
            bd, bs = check_blob(d, f"{name} {'config' if i == 0 else f'layer {i}'}")
            seen[bd] = bs
            total += bs
        out[name] = {"media_type": desc.get("mediaType") or manifest.get("mediaType", ""), "size_bytes": total,
                     "manifest": manifest}
    return out, sum(seen.values())


class Tools:
    """The real tools. The unit tests replace this with a fake registry."""

    def _run(self, argv, code):
        try:
            return subprocess.run(argv, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            tail = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-5:]
            raise AcquireError(code, f"{argv[0]} {argv[1]} exited {e.returncode}: {' | '.join(tail)}") from e
        except FileNotFoundError as e:
            raise AcquireError(code, f"{argv[0]} is not installed") from e

    def skopeo_version(self):
        out = self._run(["skopeo", "--version"], "TOOL_MISSING").stdout.decode()
        return out.split()[2] if out.startswith("skopeo version ") else out.strip()

    def cosign_version(self):
        out = self._run(["cosign", "version", "--json"], "TOOL_MISSING").stdout.decode()
        return json.loads(out)["gitVersion"]

    def inspect_raw(self, src):
        out = self._run(["skopeo", "inspect", "--retry-times", "3", "--raw", src], "FETCH_FAILED").stdout
        if len(out) > MAX_KEY_BYTES:   # it becomes evidence, and the intake refuses evidence over this size
            raise AcquireError("EVIDENCE_FAILED", f"{src}: the index or manifest is more than {MAX_KEY_BYTES} bytes")
        return out

    def copy(self, src, layout, ref_name):
        self._run(["skopeo", "copy", "--quiet", "--retry-times", "3", "--preserve-digests",
                   src, f"oci:{layout}:{ref_name}"], "COPY_FAILED")

    def fetch(self, url):
        if not url.startswith("https://"):
            raise AcquireError("FETCH_FAILED", f"{url}: only https:// is fetched")
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read(MAX_KEY_BYTES + 1)
        except OSError as e:
            raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        if len(data) > MAX_KEY_BYTES:
            raise AcquireError("FETCH_FAILED", f"{url}: more than {MAX_KEY_BYTES} bytes")
        return data

    def download_signature(self, image):
        """What `cosign download signature` prints: one JSON line per signature. Vetting
        re-checks the signature inside the enclave from these bytes."""
        out = self._run(["cosign", "download", "signature", image], "EVIDENCE_FAILED").stdout
        if not out.strip():
            raise AcquireError("EVIDENCE_FAILED", f"cosign found no signature to download for {image}")
        if len(out) > MAX_KEY_BYTES:   # the intake refuses evidence files over this size
            raise AcquireError("EVIDENCE_FAILED", f"cosign printed more than {MAX_KEY_BYTES} bytes of signatures for {image}")
        return out

    def cosign_verify(self, image, args):
        out = self._run(["cosign", "verify", "--output", "json", *args, image], "SIGNATURE_INVALID").stdout
        try:
            return json.loads(out)
        except ValueError as e:
            raise AcquireError("SIGNATURE_INVALID", f"cosign output is not JSON: {e}") from e


def verify_signature(tools, verification, repo, pinned, work):
    """Step 1: the vendor's signature, before anything is downloaded."""
    method = verification.get("method")
    image = f"{repo}@{pinned}"
    if method == "digest":
        return {"method": "digest", "result": "unsigned-digest-pinned"}
    missing = [k for k in {"cosign-key": ["cosign_key_url", "cosign_key_sha256"],
                           "cosign-keyless": ["identity", "issuer"]}.get(method, []) if not verification.get(k)]
    if missing:
        raise AcquireError("METHOD_NOT_SUPPORTED", f"verification method {method} needs {missing}")
    if method == "cosign-key":
        key = tools.fetch(verification["cosign_key_url"])
        got = hashlib.sha256(key).hexdigest()
        if got != verification["cosign_key_sha256"]:
            raise AcquireError("KEY_HASH_MISMATCH",
                               f"{verification['cosign_key_url']} hashes to {got}, the pin is {verification['cosign_key_sha256']}")
        os.makedirs(work, exist_ok=True)
        key_path = os.path.join(work, "cosign.pub")
        with open(key_path, "wb") as f:
            f.write(key)
        claims = tools.cosign_verify(image, ["--key", key_path])
        return {"method": method, "result": "verified", "_key_bytes": key,
                "tool": {"name": "cosign", "version": tools.cosign_version()},
                "key_url": verification["cosign_key_url"], "key_sha256": got,
                "signed_digest": check_signature(claims, repo, pinned)}
    if method == "cosign-keyless":
        claims = tools.cosign_verify(image, ["--certificate-identity", verification["identity"],
                                             "--certificate-oidc-issuer", verification["issuer"]])
        return {"method": method, "result": "verified",
                "tool": {"name": "cosign", "version": tools.cosign_version()},
                "identity": verification["identity"], "issuer": verification["issuer"],
                "signed_digest": check_signature(claims, repo, pinned)}
    raise AcquireError("METHOD_NOT_SUPPORTED", f"verification method {method!r} is not one for images")


def job_info(env):
    job = {}
    for key, field, conv in (("CI_PIPELINE_ID", "pipeline_id", int), ("CI_JOB_ID", "job_id", int),
                             ("CI_JOB_URL", "job_url", str), ("CI_RUNNER_DESCRIPTION", "runner", str)):
        if env.get(key):
            job[field] = conv(env[key])
    return job


def acquire_image(tools, entry, ref, layout, catalog_commit, env=None):
    """Steps 1-4 for one image; returns (acquisition record, evidence). The evidence is a list of
    (role, bytes, verification, tool): the pinned index or manifest as fetched and, for cosign-key
    images, the key and the signature. It is fetched here so a failure fails the image."""
    repo, tag, pinned = parse_ref(ref)
    src = f"docker://{repo}@{pinned}"
    verification = verify_signature(tools, entry.get("verification") or {}, repo, pinned, layout + ".key")
    key_bytes = verification.pop("_key_bytes", None)
    cosign_tool = verification.get("tool")
    # Before any download, so a missing signature fails the image early
    signature = tools.download_signature(f"{repo}@{pinned}") if key_bytes is not None else None

    raw = tools.inspect_raw(src)
    check_fetched(raw, pinned, src)
    top = load_json(raw, src)
    media_type = top.get("mediaType") or ("application/vnd.oci.image.index.v1+json" if "manifests" in top else "")
    wanted = list(dict.fromkeys((entry.get("source") or {}).get("platforms") or DEFAULT_PLATFORMS))
    hexpin = pinned.split(":", 1)[1]

    if media_type in INDEX_TYPES or "manifests" in top:
        picks = select_platforms(top, wanted)
    else:
        picks = [(None, {"digest": pinned, "mediaType": media_type})]   # the pin names one manifest

    names = {}
    for platform, desc in picks:
        name = f"{hexpin[:12]}-" + (platform.replace("/", "-") if platform else "single")
        tools.copy(f"docker://{repo}@{desc['digest']}", layout, name)
        names[name] = (platform, desc["digest"])
    stored, total = verify_layout(layout, {n: d for n, (_, d) in names.items()})

    content = []
    for name, (platform, digest) in names.items():
        if platform is None:   # read it from the image's config
            m = stored[name]["manifest"]
            with open(os.path.join(layout, "blobs", "sha256", m["config"]["digest"].split(":", 1)[1]), "rb") as f:
                cfg = load_json(f.read(), f"{name} config")
            p = {"os": cfg.get("os"), "architecture": cfg.get("architecture"), "variant": cfg.get("variant")}
            platform = platform_name(p)
            if not any(is_platform(p, w) for w in wanted):
                raise AcquireError("PLATFORM_NOT_IN_INDEX", f"the pin names a {platform} image; the entry wants {wanted}")
        content.append({"platform": platform, "digest": digest,
                        "media_type": stored[name]["media_type"], "size_bytes": stored[name]["size_bytes"]})

    record = {
        "schema_version": SCHEMA_VERSION,
        "product_id": entry["id"],
        "ecosystem": "oci",
        "source_url": src,
        "acquired_at": utc_now(),
        "digest": pinned,
        "media_type": media_type or content[0]["media_type"],
        "size_bytes": total,
        "content": content,
        "verification": verification,
        "tool": {"name": "skopeo", "version": tools.skopeo_version()},
        "catalog_commit": catalog_commit,
    }
    if tag:
        record["catalog_ref"] = ref
    job = job_info(env if env is not None else os.environ)
    if job:
        record["job"] = job
    found = [("index-manifest", raw, {"method": "digest", "result": "unsigned-digest-pinned"}, record["tool"])]
    if key_bytes is not None:
        found.append(("cosign-key", key_bytes, verification, cosign_tool))
        found.append(("cosign-signature", signature, verification, cosign_tool))
    return record, found


def load_oci_entries(entries_dir, only=()):
    out = []
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data or data.get("ecosystem") != "oci":   # None: the file is only comments
            continue
        if only and data.get("id") not in only:
            continue
        out.append(data)
    return out


def record_validator(schema_path):
    if not schema_path:
        return None
    import jsonschema   # python3-jsonschema in the image; only needed with --schema
    with open(schema_path, encoding="utf-8") as f:
        return jsonschema.Draft202012Validator(json.load(f))


def main(argv=None, tools=None, env=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--catalog", required=True, help="the catalog's entries directory")
    ap.add_argument("--catalog-commit", required=True, help="the catalog commit being read (40 hex)")
    ap.add_argument("--records", required=True, help="where the acquisition records go")
    ap.add_argument("--work", required=True, help="scratch space for the OCI layouts")
    ap.add_argument("--schema", help="acquisition-record.schema.json: validate every record against it")
    ap.add_argument("--only", action="append", default=[], help="acquire only this product ID (repeatable)")
    ap.add_argument("--keep", action="store_true", help="keep the OCI layouts instead of discarding them")
    ap.add_argument("--drop", help="move every verified layout into this drop folder (content/oci/..., evidence/oci/..., records/oci/...)")
    ap.add_argument("--sent", help="the ledger's skip file {\"sent\": {pin key: drop}}: skip those pins")
    ap.add_argument("--pins-out", help="write the pins moved into the drop here, for the ledger")
    args = ap.parse_args(argv)
    if args.drop and args.keep:
        ap.error("--drop and --keep cannot be used together: the drop takes the layouts")
    tools = tools or Tools()
    validator = record_validator(args.schema)

    entries = load_oci_entries(args.catalog, set(args.only))
    try:
        sent = ledger.load_sent(args.sent) if args.sent else {}
    except ledger.LedgerError as e:
        print(f"ERROR {e.code} {e}")
        return 1
    moved_pins = []

    def write_pins_out():
        if args.pins_out:
            ledger.write_pins_out(args.pins_out, "oci", moved_pins, [])

    images = [(e, ref) for e in entries for ref in (e.get("source") or {}).get("images", [])]
    if not images:
        print(f"ERROR NO_IMAGES no oci entries with images in {args.catalog}" + (f" (only {args.only})" if args.only else ""))
        write_pins_out()
        return 1
    keys = {(k["id"], k["item"]): k["key"] for e in entries for k in ledger.pin_keys(e)}

    os.makedirs(args.records, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)   # skopeo's oci: destination needs this folder
    failed = skipped = 0
    for entry, ref in images:
        pid, layout, moved = str(entry.get("id")), None, False
        key = keys.get((entry.get("id"), ref))
        if key in sent:   # before any network call for it
            skipped += 1
            print(f"SKIP {pid} {key} sent in {sent[key]}")
            continue
        try:
            # Both name paths below, so both are checked before anything is built from them
            if not ID_RE.match(pid):
                raise AcquireError("BAD_ENTRY", f"product id {pid!r} is not a catalog id")
            pin = parse_ref(ref)[2]
            layout = os.path.join(args.work, f"{pid}-{pin.split(':')[-1][:16]}")
            name = f"{pid}--{pin.split(':')[-1][:16]}"
            record, found = acquire_image(tools, entry, ref, layout, args.catalog_commit, env)
            ev_recs = []
            if args.drop:   # before validation, so the schema sees what is written
                record["drop_path"] = f"content/oci/{name}"
                for role, data, ev_verification, ev_tool in found:
                    source = entry["verification"]["cosign_key_url"] if role == "cosign-key" else record["source_url"]
                    ev_recs.append((evidence.evidence_record(record, role, name, data, source, ev_verification, ev_tool),
                                    data, f"{name}--{role}.json"))
            if validator:
                for rec in [record] + [r for r, _, _ in ev_recs]:   # nothing is written unless all are valid
                    errors = sorted(validator.iter_errors(rec), key=lambda e: list(e.path))
                    if errors:
                        raise AcquireError("RECORD_INVALID", "; ".join(
                            f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors))
            path = os.path.join(args.records, name + ".json")
            text = json.dumps(record, indent=2, sort_keys=False) + "\n"
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            made = [path]   # this image's files outside the drop's content; removed if the drop step fails
            for rec, _, rname in ev_recs:   # the job artifact keeps them, as it keeps the image's record
                made.append(os.path.join(args.records, rname))
                with open(made[-1], "w", encoding="utf-8", newline="\n") as f:
                    json.dump(rec, f, indent=1, sort_keys=True)
                    f.write("\n")
            if args.drop:   # only a record that validated moves its layout
                try:   # only this block is DROP_FAILED; other OSErrors keep their own codes
                    dest = os.path.join(args.drop, *record["drop_path"].split("/"))
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(layout, dest)
                    moved = True
                    rpath = os.path.join(args.drop, "records", "oci", name + ".json")
                    os.makedirs(os.path.dirname(rpath), exist_ok=True)
                    with open(rpath, "w", encoding="utf-8") as f:
                        f.write(text)
                    for rec, data, rname in ev_recs:
                        made.append(os.path.join(args.drop, "records", "oci", rname))
                        evidence.place(args.drop, rec, data, rname)
                    moved_pins.append({"id": pid, "key": key})
                except OSError as e:   # this image fails, the run goes on
                    failed += 1
                    # no record may claim a file that is not in the drop, and no evidence stays without its image
                    for p in made + [os.path.join(args.drop, "records", "oci", name + ".json")]:
                        with contextlib.suppress(OSError):
                            os.remove(p)
                    if ev_recs:
                        shutil.rmtree(os.path.join(args.drop, "evidence", "oci", name), ignore_errors=True)
                    if moved and ev_recs:   # a layout without its evidence is half an image
                        shutil.rmtree(dest, ignore_errors=True)
                    print(f"ERROR DROP_FAILED {pid} {ref}: {type(e).__name__}: {e}")
                    continue   # the finally block still runs
            v = record["verification"]
            print(f"OK {pid} {ref.rsplit('@', 1)[0]}@{pin}: "
                  + ", ".join(f"{c['platform']} {c['digest']} ({c['size_bytes']} bytes)" for c in record["content"])
                  + f"; {v['method']} {v['result']}" + (f" ({v['tool']['name']} {v['tool']['version']})" if "tool" in v else "")
                  + f" -> {path}")
        except AcquireError as e:
            failed += 1
            print(f"ERROR {e.code} {pid} {ref}: {e}")
        except Exception as e:   # anything else still fails the image, coded, and the run goes on
            failed += 1
            print(f"ERROR INTERNAL {pid} {ref}: {type(e).__name__}: {e}")
        finally:
            if layout:
                if not args.keep and not moved:   # a moved layout is the drop's now
                    shutil.rmtree(layout, ignore_errors=True)
                shutil.rmtree(layout + ".key", ignore_errors=True)
        sys.stdout.flush()

    write_pins_out()
    print(f"{len(images) - failed - skipped} of {len(images) - skipped} images acquired and verified"
          + (f"; {skipped} skipped, already sent" if skipped else "")
          + ("; images moved to the drop" if args.drop else "" if args.keep else "; content discarded (records only)"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
