#!/usr/bin/env python3
"""Mirror the catalog's OpenShift operator content to disk with oc-mirror (story P1-F2-S6).

For every `ocp` catalog entry:

1. Check that the oc-mirror in the image is the release the entry pins
   (`source.oc_mirror_version`), and that its tarball hash is the catalog's
   oc-mirror-client pin. The image records both in
   /usr/local/share/oc-mirror/release. A mismatch stops the entry before any
   download. An entry with only a `release` block is refused: that mirrors
   OpenShift itself, which this job does not do yet.
2. Build the v2 ImageSetConfiguration from the entry: the operator catalog and
   its packages, pinned to one version each, plus the additional images, all
   by digest. It is printed to the log (it holds no secret).
3. Run `oc-mirror --v2 --dry-run`, then `oc-mirror --v2`, to the same file:// folder
   (the dry run writes the mapping.txt that the archive then carries). The registry credential is passed
   only by `--authfile`. oc-mirror's built-in registry reads every REGISTRY_*
   variable as a setting, and REGISTRY_AUTH_FILE makes it crash, so oc-mirror
   runs without any REGISTRY_* variable. Each call is tried up to MIRROR_ATTEMPTS times
   when its output shows a dropped network read (NETWORK_ERRORS); any other failure stops at once.
   Before a retry the failed attempt's archives and history are cleared; the cache is kept.
4. List the images in the archive(s) from the tar member names (nothing is
   extracted), and their source registry from the mapping.txt inside. Then check
   that each pinned package version is a bundle in the filtered catalog.json
   inside the tar, and that the bundle's image is in the archive (PACKAGE_MISSING).
5. Write one acquisition record (catalog/schema/acquisition-record.schema.json),
   validated against the schema when --schema is given.
6. Move the mirror_*.tar files into the drop as content/ocp/<id>/. Only the
   tars move, but a tar holds oc-mirror's own working-dir: its logs, the dry-run
   mapping.txt and missing.txt, the pinned and filtered configs. So the playbook
   scans the tar for the credential. oc-mirror's cache stays behind and is deleted.

Any failure fails the entry with a coded ERROR line, and the run exits 1.

    acquire_ocp.py --catalog <catalog>/entries --catalog-commit <sha> \
        --records records/ocp --work /tmp/ocp --drop <dir> --authfile <path> \
        [--schema <schema>] [--only <id>]

Runs on the distro's Python 3.12 in the acquire-tools image (AlmaLinux 10).
"""
import argparse
import contextlib
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

import yaml

import ledger

REF_RE = re.compile(
    r"^(?P<repo>[a-z0-9.-]+(?::[0-9]+)?/[a-z0-9._/-]+?)(?::(?P<tag>[A-Za-z0-9._-]+))?"
    r"@(?P<digest>sha256:[0-9a-f]{64})$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$")
REVISION_RE = re.compile(r"^docker/registry/v2/repositories/(?P<repo>.+)/_manifests/revisions/sha256/(?P<hex>[0-9a-f]{64})/link$")
MAPPING_NAME = "working-dir/dry-run/mapping.txt"
MAPPING_RE = re.compile(r"^docker://(?P<registry>[^/\s]+)/(?P<repo>[^@\s]+)@sha256:(?P<hex>[0-9a-f]{64})=docker://")
CATALOG_RE = re.compile(r"^working-dir/operator-catalogs/[^/]+/[0-9a-f]{64}/filtered-catalogs/[^/]+/"
                        r"catalog-config/(?P<pkg>[^/]+)/catalog\.json$")
BUNDLE_IMAGE_RE = re.compile(r"@sha256:(?P<hex>[0-9a-f]{64})$")
RELEASE_FILE = "/usr/local/share/oc-mirror/release"
SCHEMA_VERSION = 1
MAX_MAPPING_BYTES = 16 << 20
MAX_CATALOG_BYTES = 16 << 20
CLIENT_ENTRY_ID = "oc-mirror-client"
# A mirror is large and slow, so a dropped read from the vendor's CDN is likely (#127). The job retries
# in place, not through GitLab's job retry: a retried job can add files to a sealed drop. Three tries
# in all, 60 s then 180 s apart, ride out a short blip without holding a runner for long.
MIRROR_ATTEMPTS = 3
MIRROR_WAITS = (60, 180)   # seconds before attempt 2 and before attempt 3
# What oc-mirror prints when the network drops, matched case-insensitively. Kept short on purpose:
# a bad credential, a missing image or a full disk would fail the same way again.
NETWORK_ERRORS = (
    "unexpected EOF",
    "connection reset by peer",
    "i/o timeout",
    "TLS handshake timeout",
    "502 Bad Gateway",
    "503 Service Unavailable",
    "504 Gateway Timeout",
)


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ref(ref):
    """(repo, tag or None, digest) of registry/repo[:tag]@sha256:<64 hex>."""
    m = REF_RE.match(ref or "")
    if not m:
        raise AcquireError("BAD_ENTRY", f"{ref!r} is not registry/repo[:tag]@sha256:<64 hex>")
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


def installed_release(path=RELEASE_FILE):
    """{"release", "tarball_sha256"} from the file the image build wrote."""
    try:
        with open(path, encoding="utf-8") as f:
            kv = dict(line.strip().split("=", 1) for line in f if "=" in line)
    except (OSError, ValueError) as e:
        raise AcquireError("VERSION_MISMATCH", f"cannot read the oc-mirror release file {path}: {e}") from e
    rel, sha = kv.get("release", ""), kv.get("tarball_sha256", "")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", rel) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise AcquireError("VERSION_MISMATCH", f"{path} does not hold release=X.Y.Z and tarball_sha256=<64 hex>")
    return {"release": rel, "tarball_sha256": sha}


def archive_images(tar_paths):
    """[{"image", "digest"}] for every image revision in the archive(s), sorted by image.
    Reads member names, mapping.txt and the filtered catalogs only; nothing is extracted."""
    return read_archive(tar_paths)[0]


def sha256_and_size(path):
    """{"sha256", "size_bytes"} of a file, read once in 1 MiB chunks (the archives are GiBs)."""
    h, size = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return {"sha256": h.hexdigest(), "size_bytes": size}


def read_archive(tar_paths):
    """(archive_images' list, the mapped source images that have no revision in the archive,
    {package: [catalog.json bytes]} of oc-mirror's filtered catalogs)."""
    registry_of, revisions, mapped, catalogs = {}, set(), set(), {}
    for path in tar_paths:
        try:
            with tarfile.open(path, "r:") as tf:
                for m in tf:
                    name = m.name[2:] if m.name.startswith("./") else m.name
                    rm = REVISION_RE.match(name)
                    cm = CATALOG_RE.match(name)
                    if rm:
                        revisions.add((rm.group("repo"), rm.group("hex")))
                    elif cm and m.isfile():
                        if m.size > MAX_CATALOG_BYTES:
                            raise AcquireError("NO_IMAGES_IN_ARCHIVE", f"{path}: {name} is {m.size} bytes")
                        catalogs.setdefault(cm.group("pkg"), []).append(tf.extractfile(m).read())
                    elif name == MAPPING_NAME and m.isfile():
                        if m.size > MAX_MAPPING_BYTES:
                            raise AcquireError("NO_IMAGES_IN_ARCHIVE", f"{path}: mapping.txt is {m.size} bytes")
                        for line in tf.extractfile(m).read().decode("utf-8", "replace").splitlines():
                            mm = MAPPING_RE.match(line.strip())
                            if mm:
                                repo, reg = mm.group("repo"), mm.group("registry")
                                if registry_of.setdefault(repo, reg) != reg:
                                    raise AcquireError("AMBIGUOUS_REPO", f"{repo} is mapped to both {registry_of[repo]} and {reg}")
                                mapped.add((repo, mm.group("hex")))
        except (tarfile.TarError, OSError) as e:
            raise AcquireError("NO_IMAGES_IN_ARCHIVE", f"cannot read {path}: {e}") from e
    if not revisions:
        raise AcquireError("NO_IMAGES_IN_ARCHIVE", f"no image revisions in {', '.join(os.path.basename(p) for p in tar_paths)}")
    out = []
    for repo, hexd in sorted(revisions):
        if repo not in registry_of:
            raise AcquireError("UNMAPPED_REPO", f"{repo} is in the archive but not in {MAPPING_NAME}")
        out.append({"image": f"{registry_of[repo]}/{repo}@sha256:{hexd}", "digest": f"sha256:{hexd}"})
    missing = sorted(f"{registry_of[r]}/{r}@sha256:{h}" for r, h in mapped - revisions)
    return sorted(out, key=lambda i: i["image"]), missing, catalogs


def catalog_objects(raw):
    """The JSON objects of a file-based catalog: a stream of objects, not one document."""
    text = raw.decode("utf-8", "replace")
    dec, i, n = json.JSONDecoder(), 0, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            return
        obj, i = dec.raw_decode(text, i)
        if isinstance(obj, dict):
            yield obj


def check_packages(entry, catalogs, content):
    """Every pinned package version must be a bundle in the filtered catalog, and that bundle's
    image must be in the archive. Without this a version that left the index filters to nothing,
    and the mapping and the archive (both from the filtered result) would still agree."""
    pid = str(entry["id"])
    have = {i["digest"] for i in content}
    for p in entry["source"]["operators"]["packages"]:
        name, version = p["name"], str(p["version"]).lstrip("v")
        files = catalogs.get(name)
        if not files:
            raise AcquireError("PACKAGE_MISSING", f"{pid}: the archive has no filtered catalog for {name}")
        images = []
        for raw in files:
            try:
                for obj in catalog_objects(raw):
                    if obj.get("schema") != "olm.bundle":
                        continue
                    for prop in obj.get("properties") or []:
                        if not isinstance(prop, dict):
                            continue
                        v = prop.get("value")
                        if (prop.get("type") == "olm.package" and isinstance(v, dict)
                                and v.get("packageName") == name and str(v.get("version")) == version):
                            images.append(str(obj.get("image", "")))
            except ValueError as e:
                raise AcquireError("PACKAGE_MISSING", f"{pid}: the filtered catalog for {name} is not readable: {e}") from e
        if not images:
            raise AcquireError("PACKAGE_MISSING", f"{pid}: {name} {version} is not in the filtered catalog")
        for image in images:
            m = BUNDLE_IMAGE_RE.search(image)
            if not m or f"sha256:{m.group('hex')}" not in have:
                raise AcquireError("PACKAGE_MISSING", f"{pid}: the bundle image of {name} {version} ({image}) is not in the archive")


def mirror_argv(isc, authfile, cache, target, dry_run=False):
    """A plain mirror-to-disk writes no mapping.txt; the same command with --dry-run does,
    and oc-mirror then puts it in the archive when it runs again into the same folder."""
    return (["oc-mirror", "--v2"] + (["--dry-run"] if dry_run else [])
            + ["-c", isc, "--authfile", authfile, "--cache-dir", cache, f"file://{target}"])


def network_error(text):
    """The first NETWORK_ERRORS pattern found in the text, or None."""
    low = text.lower()
    return next((p for p in NETWORK_ERRORS if p.lower() in low), None)


def clear_attempt(target):
    """Put the file:// folder back as a fresh run finds it, except for what a re-run needs.
    A failed attempt may leave a part-written mirror_*.tar (the job would move it into the drop) and
    oc-mirror's history file (it makes the next archive hold only what the last one left out).
    The dry run's mapping.txt stays, because the archive carries it. The cache is outside this folder."""
    for t in glob.glob(os.path.join(glob.escape(target), "mirror_*.tar")):
        with contextlib.suppress(OSError):
            os.remove(t)
    shutil.rmtree(os.path.join(target, "working-dir", ".history"), ignore_errors=True)


def mirror_with_retry(tools, pid, isc, authfile, cache, target, env, dry_run=False, sleep=time.sleep):
    """tools.mirror, tried up to MIRROR_ATTEMPTS times while it fails on a network error.
    The log line holds the attempt, the wait and the matched pattern, and nothing from the credential."""
    what = "dry run" if dry_run else "mirror"
    for attempt in range(1, MIRROR_ATTEMPTS + 1):
        try:
            return tools.mirror(isc, authfile, cache, target, env, dry_run=dry_run)
        except AcquireError as e:
            pattern = network_error(str(e)) if e.code == "MIRROR_FAILED" else None
            if pattern is None:
                raise
            if attempt == MIRROR_ATTEMPTS:
                raise AcquireError(e.code, f"{e} (gave up after {attempt} attempts)") from e
            wait = MIRROR_WAITS[attempt - 1]
            print(f"RETRY {pid}: oc-mirror {what} failed on '{pattern}' (attempt {attempt} of {MIRROR_ATTEMPTS}); "
                  f"waiting {wait} s", flush=True)
            clear_attempt(target)
            sleep(wait)


def clean_env(env):
    """A copy of env without REGISTRY_*: oc-mirror's built-in registry reads each as a setting."""
    return {k: v for k, v in (env if env is not None else os.environ).items() if not k.startswith("REGISTRY_")}


class Tools:
    """The real tools. The unit tests replace this with a fake."""

    def oc_mirror_version(self, env):
        try:
            p = subprocess.run(["oc-mirror", "--v2", "version"], check=True, capture_output=True, env=env)
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            raise AcquireError("VERSION_MISMATCH", f"oc-mirror --v2 version failed: {e}") from e
        m = re.search(r'GitVersion:"([^"]+)"', p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"))
        if not m:
            raise AcquireError("VERSION_MISMATCH", "oc-mirror --v2 version printed no GitVersion")
        return m.group(1)

    def mirror(self, isc, authfile, cache, target, env, dry_run=False):
        argv = mirror_argv(isc, authfile, cache, target, dry_run)
        try:   # oc-mirror logs to both streams; the log holds no credential
            subprocess.run(argv, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        except subprocess.CalledProcessError as e:
            tail = (e.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-20:]
            raise AcquireError("MIRROR_FAILED", f"oc-mirror exited {e.returncode}: {' | '.join(tail)}") from e
        except FileNotFoundError as e:
            raise AcquireError("MIRROR_FAILED", "oc-mirror is not installed") from e


def job_info(env):
    job = {}
    for key, field, conv in (("CI_PIPELINE_ID", "pipeline_id", int), ("CI_JOB_ID", "job_id", int),
                             ("CI_JOB_URL", "job_url", str), ("CI_RUNNER_DESCRIPTION", "runner", str)):
        if env.get(key):
            job[field] = conv(env[key])
    return job


def client_pin(entries_dir):
    """verification.sha256 of the catalog entry for the oc-mirror client tarball, or None."""
    for name in sorted(os.listdir(entries_dir)):
        if name.endswith((".yaml", ".yml")):
            with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if isinstance(data, dict) and data.get("id") == CLIENT_ENTRY_ID:
                return str((data.get("verification") or {}).get("sha256") or "") or None
    return None


def acquire_entry(tools, entry, work, authfile, catalog_commit, env=None, release_file=RELEASE_FILE,
                  entries_dir=None, sleep=time.sleep):
    """Steps 1-4 for one entry: (the record, the tar paths). Nothing moves here."""
    src = entry.get("source") or {}
    if not src.get("operators"):
        raise AcquireError("RELEASE_NOT_SUPPORTED", "an entry without operators (release only) is not mirrored by this job")
    pid = str(entry["id"])
    repo, _, digest = parse_ref(src["operators"]["catalog"])
    for r in src.get("additional_images") or []:
        parse_ref(r)

    wanted = src.get("oc_mirror_version")
    installed = installed_release(release_file)
    have = installed["release"]
    if wanted != have:
        raise AcquireError("VERSION_MISMATCH", f"the entry pins oc-mirror {wanted}; the image has {have}")
    pin = client_pin(entries_dir) if entries_dir else None
    if pin != installed["tarball_sha256"]:
        raise AcquireError("VERSION_MISMATCH", f"the image's oc-mirror tarball sha256 ({installed['tarball_sha256']}) "
                           f"is not the catalog's {CLIENT_ENTRY_ID} pin ({pin or 'none'})")
    run_env = clean_env(env)
    git_version = tools.oc_mirror_version(run_env)

    isc = build_isc(entry)
    base = os.path.join(work, pid)
    target = os.path.join(base, "mirror")
    os.makedirs(target, exist_ok=True)
    isc_path = os.path.join(base, "isc.yaml")
    text = yaml.safe_dump(isc, sort_keys=True)
    with open(isc_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"ImageSetConfiguration for {pid}:\n{text}", end="")
    sys.stdout.flush()

    cache = os.path.join(work, "cache")
    mirror_with_retry(tools, pid, isc_path, authfile, cache, target, run_env, dry_run=True,
                      sleep=sleep)   # writes working-dir/dry-run/mapping.txt
    mirror_with_retry(tools, pid, isc_path, authfile, cache, target, run_env, sleep=sleep)
    tars = sorted(glob.glob(os.path.join(glob.escape(target), "mirror_*.tar")))
    if not tars:
        raise AcquireError("NO_ARCHIVE", f"oc-mirror wrote no mirror_*.tar in {target}")
    content, missing, catalogs = read_archive(tars)
    if missing:
        raise AcquireError("IMAGE_MISSING", f"{len(missing)} mapped images are not in the archive, first: {missing[0]}")
    check_packages(entry, catalogs, content)

    # Hash each tar once, here. The record names them so the drop checks and the intake can tie the folder to it.
    archives = [{"name": os.path.basename(t), **sha256_and_size(t)} for t in tars]
    record = {
        "schema_version": SCHEMA_VERSION,
        "product_id": pid,
        "ecosystem": "ocp",
        "source_url": f"docker://{repo}@{digest}",
        "catalog_ref": src["operators"]["catalog"],
        "acquired_at": utc_now(),
        "digest": digest,
        "size_bytes": sum(a["size_bytes"] for a in archives),
        "archives": archives,
        "content": content,
        "verification": {"method": "digest", "result": "unsigned-digest-pinned"},
        "tool": {"name": "oc-mirror", "version": f"{have} ({git_version})"},
        "catalog_commit": catalog_commit,
        "drop_path": f"content/ocp/{pid}",
    }
    job = job_info(env if env is not None else os.environ)
    if job:
        record["job"] = job
    return record, tars


def load_ocp_entries(entries_dir, only=()):
    out = []
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data or data.get("ecosystem") != "ocp":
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


def main(argv=None, tools=None, env=None, sleep=time.sleep):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--catalog", required=True, help="the catalog's entries directory")
    ap.add_argument("--catalog-commit", required=True, help="the catalog commit being read (40 hex)")
    ap.add_argument("--records", required=True, help="where the acquisition records go")
    ap.add_argument("--work", required=True, help="scratch space (ISC, mirror output, cache)")
    ap.add_argument("--drop", required=True, help="move every mirror_*.tar into this drop folder (content/ocp/<id>/)")
    ap.add_argument("--authfile", required=True, help="the registry credential file; only its path is used here")
    ap.add_argument("--schema", help="acquisition-record.schema.json: validate every record against it")
    ap.add_argument("--sent", help="the ledger's skip file (JSON with a sent map of pin key to drop): skip those pins")
    ap.add_argument("--pins-out", help="write the pins moved into the drop here, for the ledger")
    ap.add_argument("--only", action="append", default=[], help="acquire only this product ID (repeatable)")
    ap.add_argument("--release-file", default=RELEASE_FILE, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    tools = tools or Tools()
    validator = record_validator(args.schema)

    entries = load_ocp_entries(args.catalog, set(args.only))
    try:
        sent = ledger.load_sent(args.sent) if args.sent else {}
    except ledger.LedgerError as e:
        print(f"ERROR {e.code} {e}")
        return 1
    moved_pins = []

    def write_pins_out():
        if args.pins_out:
            ledger.write_pins_out(args.pins_out, "ocp", moved_pins, [])

    if not entries:
        print(f"ERROR NO_ENTRIES no ocp entries in {args.catalog}" + (f" (only {args.only})" if args.only else ""))
        write_pins_out()
        return 1

    os.makedirs(args.records, exist_ok=True)
    cache = os.path.join(args.work, "cache")
    failed = skipped = 0
    for entry in entries:
        pid = str(entry.get("id"))
        key = ledger.pin_keys(entry)[0]["key"]
        if key in sent:   # before any network call for it
            skipped += 1
            print(f"SKIP {pid} {key} sent in {sent[key]}")
            continue
        try:
            if not ID_RE.match(pid):   # it names paths below
                raise AcquireError("BAD_ENTRY", f"product id {pid!r} is not a catalog id")
            record, tars = acquire_entry(tools, entry, args.work, args.authfile, args.catalog_commit, env,
                                         release_file=args.release_file, entries_dir=args.catalog, sleep=sleep)
            if validator:
                errors = sorted(validator.iter_errors(record), key=lambda e: list(e.path))
                if errors:
                    raise AcquireError("RECORD_INVALID", "; ".join(
                        f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors))
            text = json.dumps(record, indent=2, sort_keys=False) + "\n"
            path = os.path.join(args.records, pid + ".json")
            dest = os.path.join(args.drop, *record["drop_path"].split("/"))
            rpaths = [path, os.path.join(args.drop, "records", "ocp", pid + ".json")]
            if os.path.exists(dest):   # stale tars would sit in the drop outside the record
                failed += 1
                print(f"ERROR DROP_FAILED {pid}: {dest} already exists")
                continue
            try:   # only this block is DROP_FAILED
                os.makedirs(dest)
                for t in tars:
                    shutil.move(t, os.path.join(dest, os.path.basename(t)))
                for p in rpaths:   # the drop's copy last
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(text)
            except OSError as e:   # no record may claim tars that are not in the drop
                failed += 1
                shutil.rmtree(dest, ignore_errors=True)
                for p in rpaths:
                    with contextlib.suppress(OSError):
                        os.remove(p)
                print(f"ERROR DROP_FAILED {pid}: {type(e).__name__}: {e}")
                continue
            moved_pins.append({"id": pid, "key": key})
            print(f"OK {pid}: {len(record['content'])} images in {len(tars)} archive(s), "
                  f"{record['size_bytes']} bytes; {record['tool']['name']} {record['tool']['version']} -> {path}")
        except AcquireError as e:
            failed += 1
            print(f"ERROR {e.code} {pid}: {e}")
        except Exception as e:   # anything else still fails the entry, coded, and the run goes on
            failed += 1
            print(f"ERROR INTERNAL {pid}: {type(e).__name__}: {e}")
        finally:
            shutil.rmtree(cache, ignore_errors=True)
            if ID_RE.match(pid):
                shutil.rmtree(os.path.join(args.work, pid), ignore_errors=True)
        sys.stdout.flush()

    write_pins_out()
    print(f"{len(entries) - failed - skipped} of {len(entries) - skipped} entries mirrored; archives moved to the drop"
          + (f"; {skipped} skipped, already sent" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
