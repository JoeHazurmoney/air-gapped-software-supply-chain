"""Move one vetted OpenShift archive set into the approved store (story P1-F5-S2, #147).

An approver's click starts this. The set is every `mirror_*.tar` archive of one drop and product. It moves whole:
if any archive may not move, none does. The steps, each checked before the next:
  1. records     every archive has a record, approved by a person (there is no auto path), and they agree on the set
  2. drop        the acquisition record, the drop's map and the records name the same archives
  3. catalog     the catalog entry for the product, from the vet catalog `main`, gives the image set config (ISC)
  4. namespace   `ocp/<set12>` in approved-docker, or `ocp/<set12>-r<n>` when an earlier try left a part-pushed one
  5. tool        the oc-mirror in the image is the release the entry pins (VERSION_MISMATCH)
  6. download    each archive, its hash checked (HASH_MISMATCH)
  7. ISC         the config built from the catalog must match the pinned config inside the archive (ISC_MISMATCH)
  8. mirror      `oc-mirror --v2` disk-to-mirror into approved-docker (MIRROR_FAILED)
  9. digests     every image the DMZ recorded answers, by the hash of its raw manifest (DIGEST_MISSING)
 10. write       isc.yaml, cluster resources and set.json in approved-raw, then every record, then every index
                 entry, then every quarantine copy is deleted (KEEP rules apply)
Nothing is written to approved-raw, the index or quarantine before step 9 passes. Each write step reads first and
writes only what is missing, because approved-docker and approved-raw refuse an overwrite. A set that is already
approved (a valid set.json whose digests all answer) skips steps 5 to 9 and still runs the last step.

Every set fault maps onto one of the five item faults the job already counts (`ITEM_CODE`). The log line carries the
item code, and the set code is the first word of its detail. Python 3.12, PyYAML.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile

import yaml

import catalog
import image_move
import ocp_isc
import promote_move as pm
import records as vrecords
from nexus import NexusError, TooLarge

# set code -> the item fault the job logs and counts. NOT_PROMOTABLE maps to itself (an auto run, or the wrong mode).
ITEM_CODE = {
    "SET_INCOMPLETE": "NOT_PROMOTABLE",
    "RECORD_INVALID": "RECORD_INVALID",
    "HASH_MISMATCH": "HASH_MISMATCH",
    "VERSION_MISMATCH": "FAULT",
    "MIRROR_FAILED": "FAULT",
    "DIGEST_MISSING": "READBACK_MISMATCH",
    "ISC_MISMATCH": "NOT_PROMOTABLE",
    "NOT_PROMOTABLE": "NOT_PROMOTABLE",
}
RELEASE_FILE = "/usr/local/share/oc-mirror/release"
CLIENT_ENTRY_ID = "oc-mirror-client"
MIRROR_TIMEOUT = 5400  # seconds. The job's own limit is longer, so a stuck oc-mirror still ends with a report.
MAX_NAMESPACES = 20    # `ocp/<set12>` and `-r1` to `-r19`. More means an admin must clean up approved-docker.
MAX_SMALL = 1 << 20    # bytes, for the files read out of an archive or out of oc-mirror's output
CHILD_ENV = ("PATH", "LANG", "LC_ALL", "TMPDIR")  # all a child needs; REGISTRY_* and the proxies are not in it
ISC_PINNED = re.compile(r"working-dir/isc_pinned_[^/]+\.yaml")
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}")  # an archive's file name (acquisition-record schema)
_HEX64 = re.compile(r"[0-9a-f]{64}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_REPO_PATH = re.compile(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)+")
_QPATH = re.compile(r"sha256/([0-9a-f]{64})/[^/]+")
_RES_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class SetFault(Exception):
    """This set cannot move. `code` is the set code, `item_code` the item fault the job logs for it."""

    def __init__(self, code, detail):
        super().__init__("%s %s" % (code, detail))
        self.code, self.detail = code, detail
        self.item_code = ITEM_CODE[code]


# ---- names -------------------------------------------------------------------------------------------------------

def namespace_name(set12, n):
    """`ocp/<set12>` for the first try, `ocp/<set12>-r<n>` for a retry after a part-pushed one."""
    return "ocp/%s" % set12 if n == 0 else "ocp/%s-r%d" % (set12, n)


def approved_ref(image, digest, namespace):
    """The image's name in approved-docker, without the registry host: `<namespace>/<repository path>@<digest>`.

    oc-mirror drops the registry host of the source and keeps the repository path (measured in Task 1, Step 12).
    A name or digest in an odd shape is a ValueError, because the name goes into a skopeo argument.
    """
    if not isinstance(image, str) or "/" not in image or not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise ValueError("not an image reference with a digest")
    path = image.split("/", 1)[1].split("@", 1)[0]
    head, _, last = path.rpartition("/")
    path = (head + "/" if head else "") + last.split(":", 1)[0]  # a tag, if one is written, is not part of the name
    if not _REPO_PATH.fullmatch(path):
        raise ValueError("the repository path is not in the expected form")
    return "%s/%s@%s" % (namespace, path, digest)


def child_env(base, home, cafile=None):
    """The environment oc-mirror and skopeo get: a few named variables and nothing else.

    The job's own environment holds REGISTRY_* settings, which oc-mirror's built-in registry would read as its own,
    and the proxy variables. `cafile` is the lab CA; Go reads it from SSL_CERT_FILE.
    """
    env = {k: base[k] for k in CHILD_ENV if k in base}
    env["HOME"] = home
    if cafile:
        env["SSL_CERT_FILE"] = cafile
    return env


# ---- the tool and the config ------------------------------------------------------------------------------------

def installed_release(path):
    """{"release", "tarball_sha256"} from the file the image build wrote. Anything else is VERSION_MISMATCH."""
    try:
        with open(path, encoding="utf-8") as f:
            kv = dict(line.strip().split("=", 1) for line in f if "=" in line)
    except (OSError, ValueError):
        raise SetFault("VERSION_MISMATCH", "the oc-mirror release file cannot be read")
    rel, sha = kv.get("release", ""), kv.get("tarball_sha256", "")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", rel) or not _HEX64.fullmatch(sha):
        raise SetFault("VERSION_MISMATCH", "the oc-mirror release file does not hold release=X.Y.Z and tarball_sha256=<64 hex>")
    return {"release": rel, "tarball_sha256": sha}


def _check_version(ctx, entry, entries):
    """The oc-mirror in this image must be the release the entry pins, from the tarball the catalog pins."""
    have = installed_release(ctx.oc_release_file or RELEASE_FILE)
    wanted = (entry.get("source") or {}).get("oc_mirror_version")
    if wanted != have["release"]:
        raise SetFault("VERSION_MISMATCH", "the entry pins oc-mirror %s; the image has %s" % (wanted, have["release"]))
    pin = ((entries.get(CLIENT_ENTRY_ID) or {}).get("verification") or {}).get("sha256")
    if pin != have["tarball_sha256"]:
        raise SetFault("VERSION_MISMATCH", "the image's oc-mirror tarball is not the one the catalog's %s entry pins" % CLIENT_ENTRY_ID)
    return have["release"]


def _same(have, want):
    """Equal values, with the digest-pinned form of an image reference counting as equal with or without its tag."""
    if have == want or (not isinstance(have, (dict, list)) and not isinstance(want, (dict, list)) and str(have) == str(want)):
        return True
    if isinstance(have, str) and isinstance(want, str) and "@sha256:" in have and "@sha256:" in want:
        def parts(ref):
            repo, digest = ref.split("@", 1)
            head, _, last = repo.rpartition("/")
            return (head + "/" if head else "") + last.split(":", 1)[0], digest
        return parts(have) == parts(want)
    return False


def _covers(have, want):
    """True when everything in `want` is in `have`. `have` may hold more (oc-mirror adds its own fields)."""
    if isinstance(want, dict):
        return isinstance(have, dict) and all(k in have and _covers(have[k], v) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(have, list) and all(any(_covers(h, w) for h in have) for w in want)
    return _same(have, want)


def compare_isc(built, archive_isc):
    """Raise ISC_MISMATCH unless every pinned config found in the archive covers the config built from the catalog.

    `archive_isc` is the parsed `working-dir/isc_pinned_*.yaml` files from the archives. The config here
    already pins every image by digest, so the archive's copy must say the same.
    """
    if not archive_isc:
        raise SetFault("ISC_MISMATCH", "the archive holds no pinned image set config to compare")
    for doc in archive_isc:
        if not _covers(doc, built):
            raise SetFault("ISC_MISMATCH", "the pinned image set config in the archive differs from the one the catalog gives")


def archive_iscs(paths):
    """The parsed `working-dir/isc_pinned_*.yaml` of each archive. Nothing is extracted to disk."""
    out = []
    for path in sorted(paths):
        try:
            with tarfile.open(path, "r:") as tar:
                for member in tar:
                    if member.isreg() and member.size <= MAX_SMALL and ISC_PINNED.fullmatch(member.name.lstrip("./")):
                        out.append(yaml.safe_load(tar.extractfile(member).read()))
        except (tarfile.TarError, OSError, yaml.YAMLError) as err:
            raise SetFault("ISC_MISMATCH", "an archive cannot be read for its pinned config (%s)" % type(err).__name__)
    return out


# ---- oc-mirror ---------------------------------------------------------------------------------------------------

def mirror(isc_path, src_dir, cache_dir, dest, authfile, run=subprocess.run, env=None, timeout=MIRROR_TIMEOUT):
    """oc-mirror disk-to-mirror. `dest` is `host/namespace`, without the scheme.

    The archives sit directly in `src_dir`. A nonzero exit or a timeout is MIRROR_FAILED. The output is kept
    only for its last lines, with the password blanked. With no `env`, the child gets the clean allowlist, so
    it never inherits the job's registry variables or proxies.
    """
    if env is None:
        env = child_env(os.environ, cache_dir)
    argv = ["oc-mirror", "--v2", "-c", isc_path, "--from", "file://" + src_dir, "--cache-dir", cache_dir,
            "--authfile", authfile, "docker://" + dest]
    try:
        p = run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SetFault("MIRROR_FAILED", "oc-mirror did not finish in %d seconds" % timeout)
    except OSError as err:
        raise SetFault("MIRROR_FAILED", "oc-mirror could not run (%s)" % type(err).__name__)
    if p.returncode != 0:
        text = image_move._redact((p.stdout or b"").decode("utf-8", "replace"), authfile)
        tail = " | ".join(line.strip()[:200] for line in text.strip().splitlines()[-8:])
        raise SetFault("MIRROR_FAILED", "oc-mirror exited %d: %s" % (p.returncode, tail))


def _cluster_resources(src_dir):
    """[(file name, bytes)] of oc-mirror's IDMS, ITMS and CatalogSource files. A name or size out of shape is skipped."""
    folder = os.path.join(src_dir, "working-dir", "cluster-resources")
    out = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        path = os.path.join(folder, name)
        if _RES_NAME.fullmatch(name) and os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) <= MAX_SMALL:
            with open(path, "rb") as f:
                out.append((name, f.read()))
    return out


# ---- the digests -------------------------------------------------------------------------------------------------

def _children(data):
    """The digests an OCI image index or Docker manifest list names in `manifests[]`. Anything else has none."""
    try:
        doc = json.loads(data)
    except (ValueError, TypeError, RecursionError):
        return set()
    listed = doc.get("manifests") if isinstance(doc, dict) else None
    if not isinstance(listed, list):
        return set()
    return {m["digest"] for m in listed if isinstance(m, dict) and isinstance(m.get("digest"), str)}


def check_digests(content, namespace, raw, host="", catalog=None, list_tags=None):
    """Check every image the acquisition record lists. Returns (matches, extra); a miss is DIGEST_MISSING.

    `raw(ref)` gives the manifest bytes at `ref` or None (Images.raw). The bytes are hashed here, because
    Images.verify and present refuse a manifest list or an OCI index, and `content` holds both.
    `matches` is the set record's `images[]`. `extra` is what oc-mirror pushed that the record does not list,
    such as signature tags; it needs `list_tags(repo ref)`.

    `catalog` is (source repository, pinned digest) of the operator catalog image. oc-mirror pushes a rebuilt,
    filtered copy of it, so the pinned index and its child manifests never answer (Ruling M). The rule is wider:
    a recorded digest of the catalog repository that does not answer is exempt (five for this set: the pinned
    index and its children). Any other missing digest stops the set. The pinned entry then carries `pushed_digest`:
    the one answering digest of that repository that is not a child of another answering one. The filtered index
    has children of its own, and they answer as normal matches.
    """
    prefix = host + "/" if host else ""
    seen = []
    for item in content:
        image, digest = item.get("image"), item.get("digest")
        try:
            ref = prefix + approved_ref(image, digest, namespace)
        except ValueError:
            raise SetFault("RECORD_INVALID", "an image in the acquisition record has no usable name or digest")
        data = raw(ref)
        seen.append({"source": image.split("@", 1)[0], "digest": digest, "ref": ref,
                     "ok": data is not None and hashlib.sha256(data).hexdigest() == digest[len("sha256:"):],
                     "answered": data is not None, "data": data})
    cat_repo, cat_pin = catalog if catalog else (None, None)
    bad = [s for s in seen if not s["ok"] and (s["source"] != cat_repo or s["answered"])]  # a recorded digest of the catalog repository that does not answer is exempt; wrong bytes never
    if bad:
        raise SetFault("DIGEST_MISSING", "%s@%s %s in approved-docker" % (
            bad[0]["source"], bad[0]["digest"], "has other bytes" if bad[0]["answered"] else "is missing"))
    pushed = None
    if any(s["source"] == cat_repo and s["digest"] == cat_pin and not s["ok"] for s in seen):
        answering = [s for s in seen if s["source"] == cat_repo and s["ok"] and s["digest"] != cat_pin]
        # The filtered index has child manifests of its own, and they answer too. The copy is the one that is no one's child.
        children = set().union(*(_children(s["data"]) for s in answering))
        found = [s["digest"] for s in answering if s["digest"] not in children]
        if len(found) != 1:
            raise SetFault("DIGEST_MISSING", "%s: the pinned index is not in approved-docker and no one filtered copy is" % cat_repo)
        pushed = found[0]
    matches = []
    for s in seen:
        if s["ok"]:
            matches.append({"source": s["source"], "digest": s["digest"], "approved_ref": s["ref"]})
        elif s["digest"] == cat_pin:  # the pinned index, stood in for by the filtered copy. Its child manifests are left out.
            image = "%s@%s" % (s["source"], pushed)
            matches.append({"source": s["source"], "digest": s["digest"], "pushed_digest": pushed,
                            "approved_ref": prefix + approved_ref(image, pushed, namespace)})
    return matches, _extra(seen, matches, raw, prefix, namespace, list_tags)


def _extra(seen, matches, raw, prefix, namespace, list_tags):
    """What the repositories hold beyond the recorded digests: [{approved_ref, digest}]."""
    if list_tags is None:
        return []
    known = {(m["source"], d) for m in matches for d in (m["digest"], m.get("pushed_digest")) if d}
    out, done = [], set()
    for source in dict.fromkeys(s["source"] for s in seen):
        repo = prefix + approved_ref(source + "@sha256:" + "0" * 64, "sha256:" + "0" * 64, namespace).split("@", 1)[0]
        for tag in sorted(list_tags(repo)):
            data = raw("%s:%s" % (repo, tag))
            if data is None:
                continue
            digest = "sha256:" + hashlib.sha256(data).hexdigest()
            if (source, digest) not in known and (source, digest) not in done:
                done.add((source, digest))
                out.append({"approved_ref": "%s@%s" % (repo, digest), "digest": digest})
    return out


# ---- the set -----------------------------------------------------------------------------------------------------

def _check_records(recs):
    """Every archive's record may move, by a person's approval, and they agree on the set. Returns the set's hashes."""
    for r in recs:
        if r["subject"].get("kind") != "ocp-archive":
            raise SetFault("RECORD_INVALID", "a record in the set is not an OpenShift archive")
    for r in recs:
        if (r.get("decision") or {}).get("result") == "auto":
            raise SetFault("NOT_PROMOTABLE", "an auto decision cannot move an OpenShift set; only an approver can")
    for r in recs:
        if (r.get("decision") or {}).get("result") != "approval" or r.get("verdict") not in ("passed", "not-checkable"):
            raise SetFault("SET_INCOMPLETE", "an archive of the set may not move, so none of it does")
    pids = {r.get("product_id") for r in recs}
    if len(pids) != 1 or not isinstance(next(iter(pids)), str):
        raise SetFault("RECORD_INVALID", "the records of the set do not name one product")
    sets = []
    for r in recs:
        listed = r["subject"].get("set")
        if not isinstance(listed, list) or not listed or not all(
                isinstance(s, dict) and isinstance(s.get("sha256"), str) and _HEX64.fullmatch(s["sha256"]) for s in listed):
            raise SetFault("RECORD_INVALID", "a record has no usable list of the set's archives")
        sets.append({s["sha256"] for s in listed})
    if any(s != sets[0] for s in sets):
        raise SetFault("SET_INCOMPLETE", "the records of the set disagree about which archives it holds")
    if {r["subject"]["sha256"] for r in recs} != sets[0] or len(recs) != len(sets[0]):
        raise SetFault("SET_INCOMPLETE", "not every archive of the set has a record here")
    return sets[0]


def _acquisition(ctx, recs, hashes):
    """(acquisition record, [archive dicts with name, sha256, size_bytes, qpath], content) of the set, from the drop's map."""
    first = recs[0]
    dm = pm._read_map(ctx, first["drop"])
    item = next((i for i in dm.items if i.kind == "ocp" and i.path == first["subject"]["item_path"]), None)
    if item is None or not isinstance(item.record, dict):
        raise SetFault("SET_INCOMPLETE", "the drop's map has no such OpenShift item")
    rpath = first.get("record_path")
    if isinstance(rpath, str) and rpath != item.record_path:
        raise SetFault("RECORD_INVALID", "the vetting record names another acquisition record than the drop's map does")
    acq = item.record
    if acq.get("ecosystem") != "ocp" or acq.get("product_id") != first["product_id"]:
        raise SetFault("RECORD_INVALID", "the acquisition record is not for this OpenShift product")
    listed = acq.get("archives")
    if not isinstance(listed, list) or not listed:
        raise SetFault("RECORD_INVALID", "the acquisition record lists no archives")
    by_hash = {}
    for a in listed:
        if not (isinstance(a, dict) and isinstance(a.get("name"), str) and _NAME.fullmatch(a["name"])
                and isinstance(a.get("sha256"), str) and _HEX64.fullmatch(a["sha256"])
                and isinstance(a.get("size_bytes"), int) and not isinstance(a["size_bytes"], bool) and a["size_bytes"] >= 0):
            raise SetFault("RECORD_INVALID", "an archive in the acquisition record is not {name, sha256, size_bytes}")
        if a["sha256"] in by_hash:
            raise SetFault("RECORD_INVALID", "the acquisition record lists an archive twice")
        by_hash[a["sha256"]] = a
    listed_in_map = {sha: (path, q) for path, sha, q in item.files}
    if not (set(by_hash) == hashes == set(listed_in_map)):
        raise SetFault("SET_INCOMPLETE", "the archives of the records, the acquisition record and the drop do not match")
    archives = []
    for sha in sorted(hashes):
        path, q = listed_in_map[sha]
        m = _QPATH.fullmatch(q or "")
        if not m or m.group(1) != sha or os.path.basename(path) != by_hash[sha]["name"]:
            raise SetFault("SET_INCOMPLETE", "an archive's name or quarantine path is not the one the record gives")
        archives.append({"name": by_hash[sha]["name"], "sha256": sha, "size_bytes": by_hash[sha]["size_bytes"], "qpath": q})
    content = acq.get("content")
    if not isinstance(content, list) or not content or not all(
            isinstance(c, dict) and isinstance(c.get("image"), str) and isinstance(c.get("digest"), str)
            and _DIGEST.fullmatch(c["digest"]) and c["image"].endswith("@" + c["digest"]) for c in content):
        raise SetFault("RECORD_INVALID", "the acquisition record's images are not {image@digest, digest}")
    return acq, archives, content


def _entry(ctx, pid):
    """(the catalog entry, all entries) from the vet catalog `main`. The record's own catalog commit is not used."""
    if not ctx.catalog_dir:
        raise SetFault("ISC_MISMATCH", "the job has no catalog entries to build the image set config from")
    try:
        entries = catalog.load(ctx.catalog_dir)
    except (catalog.CatalogError, OSError):
        raise SetFault("ISC_MISMATCH", "the catalog entries cannot be read")
    entry = entries.get(pid)
    if not isinstance(entry, dict) or entry.get("ecosystem") != "ocp" or not (entry.get("source") or {}).get("operators"):
        raise SetFault("ISC_MISMATCH", "the catalog has no OpenShift operator entry for %s" % pid)
    return entry, entries


def _find_namespace(ctx, set12, hashes, content, env, say):
    """("approved", namespace, set.json bytes) or ("clean", namespace, None).

    First looks for a finished set in every namespace: `ocp/<set12>`, then `-r1`, `-r2` and so on. One with a
    set.json is a finished set, and the lowest number wins. This must come first. An admin may have deleted an
    earlier, part-pushed folder, and a clean-looking folder 0 would then hide the finished set in `-r1`.
    Only when none has a set.json does it walk again. A namespace with images and no set.json is left from a try
    that stopped part way: it is logged ORPHAN and left alone, because approved-docker refuses an overwrite.
    The first namespace with no images is clean.
    """
    host = ctx.images.ahost
    for n in range(MAX_NAMESPACES):
        ns = namespace_name(set12, n)
        path = ns + "/set.json"
        if ctx.writer.head(pm.ARAW, path):
            return "approved", ns, ctx.writer.get(pm.ARAW, path)
    for n in range(MAX_NAMESPACES):
        ns = namespace_name(set12, n)
        repos = list(dict.fromkeys("%s/%s" % (host, approved_ref(c["image"], c["digest"], ns).split("@", 1)[0]) for c in content))
        if any(ctx.images.list_tags(repo, env=env) for repo in repos):
            say("ORPHAN", "%s holds images but no set.json (a try that stopped part way). It stays in approved-docker; an admin may delete it" % ns)
            continue
        return "clean", ns, None
    raise SetFault("MIRROR_FAILED", "%d namespaces for this set are already used; an admin must clean up approved-docker" % MAX_NAMESPACES)


def _read_set_json(ctx, data, ns, set12, pid, hashes):
    """The approved set.json, checked. One that is not valid, or is for another set, stops the run."""
    try:
        doc = json.loads(data)
        if ctx.validate_set is None:
            raise ValueError("no set schema")
        ctx.validate_set(doc)
    except (ValueError, vrecords.RecordInvalid):
        raise pm.RunFault("APPROVED_DIFFERS", "the approved set.json at %s/set.json is not a valid set record" % ns)
    if (doc["namespace"], doc["set12"], doc["product_id"]) != (ns, set12, pid) or {a["sha256"] for a in doc["archives"]} != hashes:
        raise pm.RunFault("APPROVED_DIFFERS", "the approved set.json at %s/set.json is for another set" % ns)
    return doc


def _store_file(ctx, path, data):
    """Write `data` to approved-raw unless it is there. The same bytes are kept; other bytes stop the run."""
    have = ctx.writer.sha256_of(pm.ARAW, path)
    if have is None:
        pm.put_bytes(ctx, pm.ARAW, path, data)
    elif have != pm.sha(data):
        raise pm.RunFault("APPROVED_DIFFERS", "approved-raw already holds other bytes at %s" % path)


def _download(ctx, archives, folder):
    """Each archive into `folder`, its hash checked. Returns the local paths."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for a in archives:
        if not ctx.writer.head(pm.QRAW, a["qpath"]):
            raise SetFault("SET_INCOMPLETE", "the quarantine copy of %s is gone and the set is not in approved-docker" % a["name"])
        local = os.path.join(folder, a["name"])
        ctx.writer.download(pm.QRAW, a["qpath"], local)
        if pm.file_sha(local) != a["sha256"]:
            raise SetFault("HASH_MISMATCH", "%s is not the bytes its record hashes; nothing was mirrored" % a["name"])
        paths.append(local)
    return paths


def _say_matches(ctx, first, content, matches, n_extra, ns):
    """One line per recorded image: MATCH when it answers, EXEMPT when the filtered catalog copy stands in for it."""
    pushed = {(m["source"], m["digest"]): m.get("pushed_digest") for m in matches}
    answered = 0
    for c in content:
        source, short = c["image"].split("@", 1)[0], c["digest"][len("sha256:"):][:12]
        key = (source, c["digest"])
        if key in pushed and not pushed[key]:
            answered += 1
            ctx.say("MATCH", short, "%s %s" % (source, c["digest"]))
        elif key in pushed:
            ctx.say("EXEMPT", short, "%s %s is the pinned catalog index; its filtered copy %s answers instead" % (source, c["digest"], pushed[key]))
        else:
            ctx.say("EXEMPT", short, "%s %s does not answer; it is in the catalog repository, so it is taken as part of the pinned index" % (source, c["digest"]))
    ctx.say("MATCHED", pm.hex12(first), "%d of %d recorded images answer in %s; %d more were pushed with them" % (
        answered, len(content), ns, n_extra))


def promote_set(ctx, records, mode):
    """Move one OpenShift set. Returns PROMOTED, or ALREADY_APPROVED when the images were there. Raises SetFault.

    `records` is every archive's vetting record of the set (the caller grouped them by drop and item path).
    """
    if mode != "approve":
        raise SetFault("NOT_PROMOTABLE", "an OpenShift set moves only when an approver approves it")
    if not records:
        raise SetFault("SET_INCOMPLETE", "the set has no archive records")
    # Checked before any download or push. The push is about 4 GB and approved-docker is never cleaned, so a
    # set found invalid afterwards would leave that space used and burn a namespace on every click.
    if ctx.validate_set is None:
        raise SetFault("RECORD_INVALID", "the catalog has no set schema; nothing was pushed")
    recs = sorted(records, key=lambda r: r["subject"]["sha256"])
    first = recs[0]
    hashes = _check_records(recs)
    acq, archives, content = _acquisition(ctx, recs, hashes)
    pid = first["product_id"]
    entry, entries = _entry(ctx, pid)
    set12 = ocp_isc.set12(sorted(hashes))
    try:
        pinned_repo, _, pinned_digest = ocp_isc.parse_ref(entry["source"]["operators"]["catalog"])
        isc = ocp_isc.build_isc(entry)
    except (ocp_isc.EntryError, KeyError, TypeError):
        raise SetFault("ISC_MISMATCH", "the catalog entry for %s does not give an image set config" % pid)
    setdir = os.path.join(ctx.workdir, "ocp-" + set12)
    home = os.path.join(setdir, "home")
    os.makedirs(home, exist_ok=True)
    certdir = ctx.images.certdir
    env = child_env(os.environ, home, os.path.join(certdir, image_move.CA_NAME) if certdir else None)
    host = ctx.images.ahost

    def raw(ref):
        return ctx.images.raw(ref, env=env)

    def tags(repo):
        return ctx.images.list_tags(repo, env=env)

    try:
        state, ns, existing = _find_namespace(ctx, set12, hashes, content, env, lambda code, text: ctx.say(code, set12, text))
        if state == "approved":
            doc = _read_set_json(ctx, existing, ns, set12, pid, hashes)
            matches, _ = check_digests(content, ns, raw, host, (pinned_repo, pinned_digest))
            _say_matches(ctx, first, content, matches, len(doc["extra"]), ns)
            outcome = "ALREADY_APPROVED"
        else:
            outcome = "PROMOTED"
            doc = _push(ctx, first, archives, content, entries, entry, isc, ns, set12, hashes, acq, setdir, env,
                        (pinned_repo, pinned_digest), raw, tags)
        approved = {"repository": pm.ADOCKER, "namespace": ns, "set_json": ns + "/set.json"}
        _finish(ctx, recs, archives, approved)
    finally:
        shutil.rmtree(setdir, ignore_errors=True)
    for r in recs:
        ctx.say(outcome, pm.hex12(r), "ocp-archive %s from %s in %s" % (pid, r["drop"], doc["namespace"] if state == "approved" else ns))
    return outcome


def _push(ctx, first, archives, content, entries, entry, isc, ns, set12, hashes, acq, setdir, env, catalog_pin, raw, tags):
    """Steps 5 to 9 for a set that is not in approved-docker yet. Returns the set record, written to approved-raw."""
    host = ctx.images.ahost
    version = _check_version(ctx, entry, entries)
    paths = _download(ctx, archives, os.path.join(setdir, "mirror"))
    isc_text = yaml.safe_dump(isc, sort_keys=True)
    compare_isc(isc, archive_iscs(paths))
    isc_path = os.path.join(setdir, "isc.yaml")
    with open(isc_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(isc_text)
    mirror(isc_path, os.path.join(setdir, "mirror"), os.path.join(setdir, "cache"), "%s/%s" % (host, ns),
           ctx.images.authfile, ctx.run or subprocess.run, env)
    ctx.hook("copied")
    matches, extra = check_digests(content, ns, raw, host, catalog_pin, tags)
    _say_matches(ctx, first, content, matches, len(extra), ns)
    ctx.hook("read_back")
    isc_bytes = isc_text.encode("utf-8")
    resources = _cluster_resources(os.path.join(setdir, "mirror"))
    doc = {"schema_version": 1, "set12": set12, "product_id": first["product_id"], "drop": first["drop"],
           "archives": [{"name": a["name"], "sha256": a["sha256"], "size_bytes": a["size_bytes"]} for a in archives],
           "isc": {"path": ns + "/isc.yaml", "sha256": pm.sha(isc_bytes)}, "oc_mirror_version": version,
           "namespace": ns, "images": matches, "extra": extra,
           "cluster_resources": [{"path": "%s/cluster-resources/%s" % (ns, name), "sha256": pm.sha(data)} for name, data in resources],
           "promoted_at": pm.utc(ctx.now()), "pipeline": ctx.run_block}
    try:
        if ctx.validate_set is None:
            raise vrecords.RecordInvalid("set.json", "no set schema in the catalog")
        ctx.validate_set(doc)
    except vrecords.RecordInvalid as err:
        raise SetFault("RECORD_INVALID", "the set record would be invalid: %s" % err)
    _store_file(ctx, doc["isc"]["path"], isc_bytes)
    for name, data in resources:
        _store_file(ctx, "%s/cluster-resources/%s" % (ns, name), data)
    _store_file(ctx, ns + "/set.json", pm.canonical(doc))
    return doc


def _finish(ctx, recs, archives, approved):
    """Every record, then every index entry, then every quarantine copy. One step is done for the whole set first.

    A crash between steps leaves a set that a repeat run finishes: each step reads first and writes what is missing.
    """
    by_hash = {a["sha256"]: a for a in archives}
    stored = []
    for r in recs:
        stored.append((r, *pm.store_record(ctx, r)))
    ctx.hook("recorded")
    for r, rec, loc in stored:
        pm.add_to_index(ctx, r, rec, loc, approved, by_hash[r["subject"]["sha256"]]["size_bytes"], None)
    ctx.hook("indexed")
    for r in recs:
        pm.delete_quarantine(ctx, r, by_hash[r["subject"]["sha256"]]["qpath"])
    ctx.hook("deleted")


def run_set(ctx, records, mode):
    """promote_set, with its faults logged the way `promote_move.move_record` logs them. Returns the outcome code.

    A set fault is logged as its item fault, the set code first in the detail. A RunFault passes through.
    """
    tag = pm.hex12(records[0]) if records else "-"
    try:
        return promote_set(ctx, records, mode)
    except pm.RunFault as err:
        if err.hex12 == "-":
            err.hex12 = tag
        raise
    except SetFault as err:
        detail = err.detail if err.code == err.item_code else "%s: %s" % (err.code, err.detail)
        ctx.say(err.item_code, tag, detail)
        return err.item_code
    except pm.ItemFault as err:
        ctx.say(err.code, tag, err.detail)
        return err.code
    except image_move.VerifyError as err:
        ctx.say(err.code, tag, str(err).split(" ", 1)[1])
        return err.code
    except (NexusError, TooLarge, OSError, ValueError) as err:
        ctx.say("FAULT", tag, "%s: %s" % (type(err).__name__, err))
        return "FAULT"
