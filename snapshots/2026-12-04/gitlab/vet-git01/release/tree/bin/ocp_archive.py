"""The OpenShift step of the bundle build (story P1-F6-S4): the approved set, the ISC, and the oc-mirror run.

The build turns one `ocp` lock entry into an oc-mirror archive. It starts from three things in this file:
  load_set         reads the approved set's set.json and checks it, by hand (no jsonschema in this job)
  narrow_isc       the ImageSetConfiguration, kept to what the lock names, with the approved catalog digest
  registries_conf  the text that sends Red Hat's two registries to the approved registry
Then it runs and checks the archive:
  Tools            the registry reads and the oc-mirror run (the tests use a fake)
  foreign_hosts    the hosts oc-mirror's log names that are not allowed
  check_archive    the archive is whole, and holds exactly the vetted set
  build            version check, dry run, real run, checks, then the files the bundle takes

Trust: set.json is trusted by its path in approved-raw, which refuses overwrites. The lock holds no hash for it.
So `load_set` binds it to the vetted records instead (D31): the archive hashes in set.json must equal the hashes
in the lock's `ocp.archives`, and the lock's index digest must name exactly one image in it.

Every fault is an OcpError. Bad data in the lock or in set.json is BAD_LOCK. A NexusError from the download is
not caught here: the caller turns it into a build error. Python 3.12, standard library and PyYAML.
"""
import copy
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile

import yaml

from ocp_copied import (BUNDLE_IMAGE_RE, MAPPING_NAME, MAPPING_RE, MAX_MAPPING_BYTES, RELEASE_FILE, OcpError,
                        build_isc, catalog_objects, check_packages, clean_env, installed_release, mirror_argv,
                        parse_ref, read_archive)
from registry import NotFound

log = logging.getLogger(__name__)

STORE_RAW = "approved-raw"
MAX_SET_BYTES = 8 << 20   # set.json lists images and archives. Far more than this is not what the vetting job writes.
SOURCES = ("registry.redhat.io", "registry.access.redhat.com")
NAMESPACE_RE = re.compile(r"^ocp/(?P<set12>[0-9a-f]{12})(-r[0-9]+)?$")  # as ocp_promote.namespace_name builds it
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
PREFIX_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")  # a registry host and a path. Anything else could break the TOML
MIRROR_TIMEOUT = 1800   # seconds, as P1-F5-S2 sets it. It sits well inside the bundle job's 90 minutes.
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")   # oc-mirror's own cache registry, on any port
CATALOG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")   # one folder name: no slash, and not ".."
CHILD_ENV = ("PATH", "LANG", "LC_ALL")   # the only names oc-mirror takes from the job. See _child_env.
LOG_DIR = "working-dir/logs/"
REBUILT_RE = re.compile(r"^working-dir/operator-catalogs/[^/]+/(?P<cat>[0-9a-f]{64})/filtered-catalogs/[^/]+/digest$")
HOST_RE = re.compile(rb"(?P<scheme>docker|https?)://(?:[^/@\s\"']*@)?(?P<host>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+)(?::(?P<port>[0-9]+))?")


def _bad(message):
    return OcpError("BAD_LOCK", message)


def _block(lock_entry):
    """The lock entry's `ocp` block, which resolve._ocp_block writes."""
    block = lock_entry.get("ocp") if isinstance(lock_entry, dict) else None
    if not isinstance(block, dict):
        raise _bad("the lock entry has no ocp block")
    return block


# ---- set.json ---------------------------------------------------------------------------------------------------

def _read_set(nexus, block):
    """The parsed set.json, fetched from approved-raw only."""
    where = block.get("set_json")
    if not isinstance(where, dict) or where.get("repo") != STORE_RAW:
        raise _bad("the lock's set.json is not in %s" % STORE_RAW)
    path = where.get("path")
    if not isinstance(path, str) or not path:
        raise _bad("the lock's set.json has no path")
    with tempfile.TemporaryDirectory() as tmp:
        dest = os.path.join(tmp, "set.json")
        nexus.download(STORE_RAW, path, dest)
        with open(dest, "rb") as f:
            data = f.read(MAX_SET_BYTES + 1)
    if len(data) > MAX_SET_BYTES:
        raise _bad("set.json is over %d bytes" % MAX_SET_BYTES)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise _bad("set.json is not valid JSON")
    if not isinstance(doc, dict):
        raise _bad("set.json is not an object")
    return doc, path


def _rows(doc, key, need):
    """doc[key] as a list of objects, each with the digest-shaped fields in `need`."""
    rows = doc.get(key)
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise _bad("set.json: %s is not a list of objects" % key)
    for row in rows:
        for field in need:
            if not isinstance(row.get(field), str) or not DIGEST_RE.match(row[field]):
                raise _bad("set.json: a %s item has no valid %s" % (key, field))
    return rows


def load_set(nexus, lock_entry, registry_host, oc_mirror_pin):
    """The approved set for one ocp lock entry, as the dict the rest of the build reads.

    Keys: prefix (`host/namespace`), namespace, catalog_digest (the digest of the filtered catalog image in the
    approved registry), oc_mirror_pin (stored as given), set_digests (every digest set.json names, pushed
    ones included), set_top (the digests of its `images` and `extra` items) and set_catalog (the digests that
    belong to the catalog repository: the `images` items with the catalog's `source`, and the pushed digests).
    set.json's `images` lists every revision of the DMZ archive, per-arch children included, not only the
    top-level images. Anything wrong in the lock or in set.json is BAD_LOCK.
    """
    block = _block(lock_entry)
    doc, path = _read_set(nexus, block)
    if doc.get("schema_version") != 1:
        raise _bad("set.json: schema_version is not 1")
    namespace, set12 = doc.get("namespace"), doc.get("set12")
    m = NAMESPACE_RE.match(namespace) if isinstance(namespace, str) else None
    if not m or m.group("set12") != set12:
        raise _bad("set.json: the namespace is not ocp/<set12> or ocp/<set12>-r<n> for its set12")
    if path != namespace + "/set.json":
        raise _bad("the lock's set.json path is not inside the set's namespace")
    if not isinstance(registry_host, str) or not PREFIX_RE.match(registry_host) or "/" in registry_host:
        raise _bad("the approved registry host is not a host[:port]")

    archives = doc.get("archives")
    if not isinstance(archives, list) or not all(isinstance(a, dict) and isinstance(a.get("sha256"), str)
                                                 and HEX_RE.match(a["sha256"]) for a in archives):
        raise _bad("set.json: archives is not a list of items with a sha256")
    locked = block.get("archives")
    if not isinstance(locked, list) or not all(isinstance(a, dict) for a in locked):
        raise _bad("the lock has no list of archives")
    if sorted(a["sha256"] for a in archives) != sorted(str(a.get("sha256")) for a in locked):
        raise _bad("the archives in set.json are not the archives the lock names")

    images = _rows(doc, "images", ("digest",))
    extra = _rows(doc, "extra", ("digest",))
    for item in images:
        if "pushed_digest" in item and (not isinstance(item["pushed_digest"], str)
                                        or not DIGEST_RE.match(item["pushed_digest"])):
            raise _bad("set.json: an images item has a bad pushed_digest")

    index = block.get("index_digest")
    found = [i for i in images if i["digest"] == index]
    if len(found) != 1:
        raise _bad("set.json has %d images with the lock's index digest; it must have exactly one" % len(found))
    if "pushed_digest" not in found[0]:
        raise _bad("the catalog image in set.json has no pushed_digest")

    top = {i["digest"] for i in images} | {e["digest"] for e in extra}
    pushed = {i["pushed_digest"] for i in images if "pushed_digest" in i}
    source = found[0].get("source")
    in_catalog = ({i["digest"] for i in images if source is not None and i.get("source") == source}
                  | {index} | pushed)
    return {"prefix": "%s/%s" % (registry_host, namespace), "namespace": namespace,
            "catalog_digest": found[0]["pushed_digest"], "oc_mirror_pin": oc_mirror_pin,
            "set_digests": top | pushed, "set_top": top, "set_catalog": in_catalog}


# ---- the ISC ----------------------------------------------------------------------------------------------------

def narrow_isc(isc, lock_entry, approved_catalog_digest):
    """A copy of the ISC kept to what the lock names, with each catalog swapped to the approved digest.

    A package stays only if the lock's `packages` (`name@version`) names it. An additional image stays only if
    the lock's `additional_images` (digests) names it. The lock naming a package or image the ISC lacks, or an
    index digest other than the catalog's, is BAD_LOCK. A list left empty is dropped: an empty package list
    would mean every package to oc-mirror.
    """
    block = _block(lock_entry)
    want_pkgs, want_images = block.get("packages"), block.get("additional_images")
    if not isinstance(want_pkgs, list) or not isinstance(want_images, list):
        raise _bad("the lock has no packages or additional_images list")
    out = copy.deepcopy(isc)
    mirror = out.get("mirror") or {}

    have_pkgs, kept_ops = set(), []
    for op in mirror.get("operators") or []:
        repo, _, digest = parse_ref(op["catalog"])
        if block.get("index_digest") != digest:
            raise _bad("the lock's index digest is not the catalog entry's")
        kept = []
        for pkg in op["packages"]:
            label = "%s@%s" % (pkg["name"], pkg["channels"][0]["minVersion"])
            have_pkgs.add(label)
            if label in want_pkgs:
                kept.append(pkg)
        if kept:
            kept_ops.append(dict(op, catalog="%s@%s" % (repo, approved_catalog_digest), packages=kept))
    if set(want_pkgs) - have_pkgs:
        raise _bad("the lock names a package the catalog entry lacks")

    have_images, kept_images = set(), []
    for img in mirror.get("additionalImages") or []:
        digest = parse_ref(img["name"])[2]
        have_images.add(digest)
        if digest in want_images:
            kept_images.append(img)
    if set(want_images) - have_images:
        raise _bad("the lock names an additional image the catalog entry lacks")

    for key, value in (("operators", kept_ops), ("additionalImages", kept_images)):
        if value:
            mirror[key] = value
        else:
            mirror.pop(key, None)
    return out


# ---- registries.conf --------------------------------------------------------------------------------------------

def registries_conf(prefix, sources=SOURCES):
    """The containers-registries.conf text: each source registry is read from the approved prefix, by digest only."""
    if not isinstance(prefix, str) or not PREFIX_RE.match(prefix):
        raise _bad("the mirror prefix %r is not a host and path" % (prefix,))
    lines = ["unqualified-search-registries = []", ""]
    for source in sources:
        lines += ["[[registry]]", 'prefix = "%s"' % source, 'location = "%s"' % source, "blocked = false",
                  "[[registry.mirror]]", 'location = "%s"' % prefix, 'pull-from-mirror = "digest-only"', ""]
    return "\n".join(lines)


# ---- the tools --------------------------------------------------------------------------------------------------

class Tools:
    """The registry reads and the oc-mirror run. The tests use a fake with the same methods.

    `registry` is the bundle build's `registry.Registry`: it keeps the 0600 auth file, the CA folder, the
    environment allowlist and the redaction, and it raises `NotFound` for a missing manifest. This class adds
    only the oc-mirror run, so there is no second skopeo wrapper.
    """

    def __init__(self, registry, run=subprocess.run, release_file=RELEASE_FILE):
        self.registry = registry
        self._run = run
        self.release_file = release_file

    @property
    def auth(self):
        """The registry's auth file, which is oc-mirror's `--authfile` too."""
        return self.registry.auth

    @property
    def ca_file(self):
        """The CA the registry reads with, or None. oc-mirror finds it by path in certs.d."""
        certs = self.registry.certs
        return os.path.join(certs, "ca.crt") if certs else None

    def inspect_raw(self, repo, digest):
        return self.registry.inspect_raw(repo, digest)

    def secret_values(self):
        """The registry password and its `user:password` token: what must never be in the archive."""
        return [v for v in (self.registry._secret, self.registry._token) if v]

    def _redact(self, text):
        for value in self.secret_values():
            text = text.replace(value, "***")
        return text

    def mirror(self, isc_path, authfile, cache, target, env, dry_run):
        """Run oc-mirror and return its log. A failed run, a timeout or a missing binary is ARCHIVE_INCOMPLETE."""
        argv = mirror_argv(isc_path, authfile, cache, target, dry_run=dry_run)
        try:
            p = self._run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=MIRROR_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise OcpError("ARCHIVE_INCOMPLETE", "oc-mirror did not finish in %d seconds" % MIRROR_TIMEOUT)
        except OSError as err:
            raise OcpError("ARCHIVE_INCOMPLETE", "oc-mirror could not run (%s)" % type(err).__name__)
        if p.returncode != 0:
            text = self._redact((p.stdout or b"").decode("utf-8", "replace"))
            tail = " | ".join(line.strip()[:200] for line in text.strip().splitlines()[-8:])
            raise OcpError("ARCHIVE_INCOMPLETE", "oc-mirror exited %d: %s" % (p.returncode, tail))
        return p.stdout

    def binary_version(self):
        """The binary's GitVersion, for the job log only. It names the build date, never the release."""
        try:
            p = self._run(["oc-mirror", "--v2", "version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={"PATH": os.environ.get("PATH", "")}, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            return None
        m = re.search(rb'GitVersion:"([^"]+)"', p.stdout or b"") if p.returncode == 0 else None
        return m.group(1).decode("ascii", "replace") if m else None


# ---- the log ----------------------------------------------------------------------------------------------------

def foreign_hosts(log_bytes, allowed):
    """The `host[:port]` names in oc-mirror's log that are not allowed (D2). Empty means the log is clean.

    The log names the image's registry, not the host the bytes came from, so a Red Hat name is fine: the job's
    registries.conf and the enclave's missing route out are what keep the bytes local. Allowed: Red Hat's two
    registries without a port and only as `docker://` image names, oc-mirror's own cache on `127.0.0.1` or
    `localhost` (any port), and `allowed`, the approved registry. An `https://` URL to a Red Hat host is a direct
    contact, so it is foreign. A good run never prints one: the spike's only such line came from the negative
    control, where the run failed. Any other host the log names is a sign that something reached somewhere else.
    """
    found = set()
    for m in HOST_RE.finditer(log_bytes):
        host = m.group("host").decode("ascii").lower()
        port = m.group("port")
        name = host + (":" + port.decode("ascii") if port else "")
        # Red Hat's names pass only as image names (docker://). An https:// URL to them is a direct contact.
        image_name = m.group("scheme") == b"docker"
        if name == allowed.lower() or host in LOCAL_HOSTS or (image_name and port is None and host in SOURCES):
            continue
        found.add(name)
    return found


# ---- checking the archive ---------------------------------------------------------------------------------------

_COPIED_CODES = {"NO_IMAGES_IN_ARCHIVE": "ARCHIVE_INCOMPLETE", "UNMAPPED_REPO": "ARCHIVE_INCOMPLETE",
                 "AMBIGUOUS_REPO": "ARCHIVE_INCOMPLETE", "BAD_ENTRY": "BAD_LOCK"}


def _mapped(fn, *args):
    """Call a copied helper. The codes only the DMZ's acquire job knows become this story's codes."""
    try:
        return fn(*args)
    except OcpError as err:
        code = _COPIED_CODES.get(err.code)
        if code is None:
            raise
        raise OcpError(code, str(err)) from err


def _norm(name):
    return name[2:] if name.startswith("./") else name


def _source(catalog_entry):
    source = catalog_entry.get("source") if isinstance(catalog_entry, dict) else None
    if not isinstance(source, dict):
        raise _bad("the catalog entry has no source block")
    return source


def _entry_call(fn, *args):
    """Call a helper that reads the catalog entry. A bad ref or a missing field is BAD_LOCK, never a KeyError."""
    try:
        return _mapped(fn, *args)
    except (KeyError, TypeError, AttributeError, IndexError) as err:
        raise _bad("the catalog entry is not in the shape the archive check needs (%s)" % type(err).__name__) from err


def _operators(catalog_entry):
    """The entry's operators block, checked for the fields the archive check reads. A fault is BAD_LOCK."""
    ops = _source(catalog_entry).get("operators")
    if not isinstance(ops, dict) or not isinstance(ops.get("packages"), list) or not isinstance(ops.get("catalog"), str):
        raise _bad("the catalog entry has no operators block with a catalog and packages")
    for pkg in ops["packages"]:
        if not isinstance(pkg, dict) or not isinstance(pkg.get("name"), str) or pkg.get("version") is None:
            raise _bad("the catalog entry has a package without a name and version")
    _entry_call(parse_ref, ops["catalog"])
    return ops


def _label(pkg):
    return "%s@%s" % (pkg["name"], str(pkg["version"]).lstrip("v"))


def _read_extras(tar_paths):
    """(the mapping's top-level images as {(registry, repo, hex)}, {catalog hex: {rebuilt digests}}).

    The copied `read_archive` keeps neither: it returns every revision, and it drops the mapping.
    """
    mapped, rebuilt = set(), {}
    for path in tar_paths:
        try:
            with tarfile.open(path, "r:") as tf:
                for m in tf:
                    name = _norm(m.name)
                    dm = REBUILT_RE.match(name)
                    if name == MAPPING_NAME and m.isfile() and m.size <= MAX_MAPPING_BYTES:
                        for line in tf.extractfile(m).read().decode("utf-8", "replace").splitlines():
                            mm = MAPPING_RE.match(line.strip())
                            if mm:
                                mapped.add((mm.group("registry"), mm.group("repo"), mm.group("hex")))
                    elif dm and m.isfile() and m.size <= 1024:
                        text = tf.extractfile(m).read().decode("utf-8", "replace").strip()
                        if HEX_RE.match(text):
                            text = "sha256:" + text
                        if DIGEST_RE.match(text):
                            rebuilt.setdefault(dm.group("cat"), set()).add(text)
        except (tarfile.TarError, OSError) as err:
            raise OcpError("ARCHIVE_INCOMPLETE", "cannot read %s: %s" % (os.path.basename(path), err)) from err
    return mapped, rebuilt


def _bundle_digests(packages, catalogs):
    """The digest of each locked bundle's image and of each of its relatedImages, from the filtered catalog."""
    out = set()
    for name, version in packages:
        for raw in catalogs.get(name, ()):
            for obj in catalog_objects(raw):
                if obj.get("schema") != "olm.bundle":
                    continue
                if not any(isinstance(p, dict) and p.get("type") == "olm.package"
                           and isinstance(p.get("value"), dict) and p["value"].get("packageName") == name
                           and str(p["value"].get("version")) == version for p in obj.get("properties") or []):
                    continue
                refs = [obj.get("image")] + [r.get("image") for r in obj.get("relatedImages") or []
                                             if isinstance(r, dict)]
                for ref in refs:
                    m = BUNDLE_IMAGE_RE.search(str(ref or ""))
                    if m:
                        out.add("sha256:" + m.group("hex"))
    return out


def _scan_logs(tar_paths, secrets):
    """SECRET_IN_ARCHIVE when a file under working-dir/logs/ holds one of the secret values."""
    needles = [s.encode("utf-8") for s in secrets if s]
    if not needles:
        return
    keep = max(len(n) for n in needles) - 1
    for path in tar_paths:
        try:
            with tarfile.open(path, "r:") as tf:
                for m in tf:
                    name = _norm(m.name)
                    if not (m.isfile() and name.startswith(LOG_DIR)):
                        continue
                    f, tail = tf.extractfile(m), b""
                    while True:
                        chunk = f.read(1 << 20)
                        if not chunk:
                            break
                        window = tail + chunk
                        if any(n in window for n in needles):
                            raise OcpError("SECRET_IN_ARCHIVE", "%s holds the registry password" % name)
                        tail = window[-keep:] if keep else b""
        except (tarfile.TarError, OSError) as err:
            raise OcpError("ARCHIVE_INCOMPLETE", "cannot read %s: %s" % (os.path.basename(path), err)) from err


def _list(items, limit=5):
    items = sorted(items)
    return ", ".join(items[:limit]) + (" and %d more" % (len(items) - limit) if len(items) > limit else "")


def check_archive(tar_paths, lock_entry, catalog_entry, approved, tools, secrets):
    """Check the archive against the lock and the vetted set. Return what the build records, or raise OcpError.

    In order: the archive is complete (every mapped image has its blobs); the locked packages are in the filtered
    catalog and no other package is; the mapping's top-level images are exactly the catalog at the approved
    digest, the locked bundles' images and relatedImages, and the locked additional images, all in the vetted set
    (D19); every other revision is a digest the vetted set lists, except oc-mirror's rebuilt catalog (D3); each
    top-level image is in the approved registry, with a manifest that hashes to its digest (D14); and no log in
    the archive holds a secret (D16).

    The expected top-level set comes from the archive's own filtered catalog, so on its own it cannot see an image
    the rebuilt catalog dropped. When the lock is not narrowed (it names every package and additional image of
    the catalog entry, as every real lock does), the vetted set is the second source: every vetted digest outside
    the catalog repository must be a revision in the archive, or it is IMAGE_MISSING (ruling S4-T5-omit).
    The digest oc-mirror gave the rebuilt catalog must be in the archive's `digest` file, or ARCHIVE_INCOMPLETE.
    """
    block = _block(lock_entry)
    ops = _operators(catalog_entry)
    content, missing, catalogs = _mapped(read_archive, tar_paths)
    if missing:
        raise OcpError("ARCHIVE_INCOMPLETE", "the archive lacks %d mapped image(s): %s" % (len(missing), _list(missing)))

    want = set(block.get("packages") or [])
    entry_images = {_entry_call(parse_ref, ref)[2] for ref in _source(catalog_entry).get("additional_images") or []}
    unnarrowed = (want == {_entry_call(_label, p) for p in ops["packages"]}
                  and set(block.get("additional_images") or []) == entry_images)
    kept = [p for p in ops["packages"] if _label(p) in want]
    packages = [(p["name"], str(p["version"]).lstrip("v")) for p in kept]
    narrowed = {"id": catalog_entry.get("id"), "source": {"operators": dict(ops, packages=kept)}}
    _mapped(check_packages, narrowed, catalogs, content)
    extra_packages = set(catalogs) - {n for n, _ in packages}
    if extra_packages:
        raise OcpError("EXTRA_PACKAGE", "the archive has a filtered catalog for %s, which the lock does not name"
                       % _list(extra_packages))

    mapped, rebuilt = _read_extras(tar_paths)
    top = {"sha256:" + hexd: (registry, repo) for registry, repo, hexd in mapped}
    expected = ({approved["catalog_digest"]} | _bundle_digests(packages, catalogs)
                | set(block.get("additional_images") or []))
    if expected - set(top):
        raise OcpError("IMAGE_MISSING", "the archive's mapping lacks %s" % _list(expected - set(top)))
    if set(top) - expected:
        raise OcpError("EXTRA_IMAGE", "the archive's mapping has images the lock does not name: %s"
                       % _list(set(top) - expected))
    if set(top) - approved["set_top"]:
        raise OcpError("EXTRA_IMAGE", "the archive's top-level images are not in the vetted set: %s"
                       % _list(set(top) - approved["set_top"]))

    if unnarrowed:
        gone = (approved["set_top"] - approved["set_catalog"]) - {i["digest"] for i in content}
        if gone:
            raise OcpError("IMAGE_MISSING", "the archive lacks vetted images the lock does not narrow away: %s"
                           % _list(gone))

    catalog_repo = _mapped(parse_ref, ops["catalog"])[0]   # host and path, so another registry's copy is not exempt
    stray = [i["image"] for i in content if i["image"].split("@")[0] != catalog_repo
             and i["digest"] not in approved["set_digests"]]
    if stray:
        raise OcpError("EXTRA_IMAGE", "the archive holds images the vetted set does not list: %s" % _list(stray))

    for digest, (registry, repo) in sorted(top.items(), key=lambda kv: kv[1]):
        try:
            manifest = tools.inspect_raw("%s/%s" % (approved["namespace"], repo), digest)
        except NotFound:
            raise OcpError("NOT_APPROVED", "%s/%s@%s is not in the approved registry" % (registry, repo, digest))
        if "sha256:" + hashlib.sha256(manifest).hexdigest() != digest:
            raise OcpError("NOT_APPROVED", "the approved registry's manifest for %s/%s does not hash to %s"
                           % (registry, repo, digest))

    _scan_logs(tar_paths, secrets)

    digests = rebuilt.get(approved["catalog_digest"][len("sha256:"):], set())
    if len(digests) != 1:
        raise OcpError("ARCHIVE_INCOMPLETE", "the archive's filtered catalog has %s for the rebuilt catalog's digest "
                       "(its `digest` file under filtered-catalogs)"
                       % ("none" if not digests else "more than one: " + _list(digests)))
    return {"images": sorted("%s/%s@%s" % (registry, repo, digest) for digest, (registry, repo) in top.items()),
            "catalog_digest": approved["catalog_digest"],
            "rebuilt_catalog_digest": next(iter(digests))}


# ---- the build --------------------------------------------------------------------------------------------------

def check_version(catalog_entry, approved, tools):
    """The oc-mirror in this image must be the release the entry pins, from the tarball the catalog pins (D1).

    The release file the image build wrote is what is compared. The binary only reports its build date, so its
    GitVersion goes to the job log and is never compared. Returns the release, such as 4.22.22.
    """
    have = installed_release(tools.release_file)
    wanted = _source(catalog_entry).get("oc_mirror_version")
    if wanted != have["release"]:
        raise OcpError("VERSION_MISMATCH", "the entry pins oc-mirror %s; the image has %s" % (wanted, have["release"]))
    if approved["oc_mirror_pin"] != have["tarball_sha256"]:
        raise OcpError("VERSION_MISMATCH", "the image's oc-mirror tarball is not the one the catalog's "
                       "oc-mirror-client entry pins")
    log.info("oc-mirror %s, binary GitVersion %s", have["release"], tools.binary_version())
    return have["release"]


def _child_env(job_env, home, tmp, conf_path):
    """What oc-mirror gets (D12): three names from the job, its own scratch HOME and TMPDIR, and the job's
    registries.conf. Passwords, tokens and proxy settings never reach it. `clean_env` drops REGISTRY_* as well."""
    env = {k: job_env[k] for k in CHILD_ENV if k in job_env}
    env.update({"HOME": home, "TMPDIR": tmp, "CONTAINERS_REGISTRIES_CONF": conf_path})
    return clean_env(env)


def _sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def build(lock_entry, catalog_entry, approved, work, tools, *, conf_path=None, ca_path=None, env=None):
    """Mirror one OpenShift entry from the approved registry to disk, check the archive, and return what the bundle records.

    oc-mirror runs in `<work>/.tmp/ocp-<catalog>`: a dry run first (it writes the mapping), then the real run into
    the same folder. Its `working-dir` and cache are about 4 GB and never go into the bundle. Only after the
    checks pass do the tars move to `<work>/ocp/<catalog>/`, beside `isc.yaml` and `images.txt`, and the scratch
    goes. A failed build leaves the scratch for a person to read: the caller removes `.tmp/`.

    Returns `catalog`, `namespace`, `catalog_digest`, `rebuilt_catalog_digest` (from the archive's `digest`
    file), `image_count`, `records` (the vetting records of the lock's archives, as bundle paths),
    `tools` (`{"oc_mirror": <release>}`) and `archives` (rows of `bundle_path`, `sha256`, `size`).
    """
    catalog = lock_entry.get("catalog")
    if not isinstance(catalog, str) or not CATALOG_ID_RE.match(catalog):
        raise _bad("the lock entry's catalog id is not a plain name")
    block = _block(lock_entry)
    release = check_version(catalog_entry, approved, tools)

    host = approved["prefix"].split("/", 1)[0]
    job_env = env if env is not None else os.environ
    conf_path = conf_path or os.path.join(os.path.expanduser("~"), ".config", "containers", "registries.conf")
    ca_path = ca_path or "/etc/containers/certs.d/%s/ca.crt" % host
    isc = _entry_call(narrow_isc, _entry_call(build_isc, catalog_entry), lock_entry, approved["catalog_digest"])
    isc_text = yaml.safe_dump(isc, default_flow_style=False, sort_keys=True)
    _write(conf_path, registries_conf(approved["prefix"]))
    if tools.ca_file:
        os.makedirs(os.path.dirname(ca_path), exist_ok=True)
        shutil.copyfile(tools.ca_file, ca_path)

    scratch = os.path.join(work, ".tmp", "ocp-" + catalog)
    out, cache = os.path.join(scratch, "out"), os.path.join(scratch, "cache")
    home, tmp = os.path.join(scratch, "home"), os.path.join(scratch, "tmp")
    for folder in (out, cache, home, tmp):
        os.makedirs(folder, exist_ok=True)
    isc_path = os.path.join(scratch, "isc.yaml")
    _write(isc_path, isc_text)
    child_env = _child_env(job_env, home, tmp, conf_path)

    for dry_run in (True, False):
        run_log = tools.mirror(isc_path, tools.auth, cache, out, child_env, dry_run)
        foreign = foreign_hosts(run_log, host)
        if foreign:
            raise OcpError("FOREIGN_SOURCE", "oc-mirror's %s run log names %s, which is not allowed"
                           % ("dry" if dry_run else "real", _list(foreign)))

    tars = sorted(os.path.join(out, n) for n in os.listdir(out) if re.match(r"^mirror_[0-9]+\.tar$", n))
    if not tars:
        raise OcpError("ARCHIVE_INCOMPLETE", "oc-mirror wrote no mirror_*.tar")
    checked = check_archive(tars, lock_entry, catalog_entry, approved, tools, tools.secret_values())

    dest = os.path.join(work, "ocp", catalog)
    os.makedirs(dest, exist_ok=True)
    archives = []
    for tar in tars:
        target = os.path.join(dest, os.path.basename(tar))
        os.replace(tar, target)
        archives.append({"bundle_path": "ocp/%s/%s" % (catalog, os.path.basename(tar)),
                         "sha256": _sha256_of(target), "size": os.path.getsize(target)})
    _write(os.path.join(dest, "isc.yaml"), isc_text)
    _write(os.path.join(dest, "images.txt"), "".join(ref + "\n" for ref in checked["images"]))
    shutil.rmtree(scratch)

    records = sorted({"vetting/%s.json" % a["sha256"] for a in block.get("archives") or []})
    return {"catalog": catalog, "namespace": approved["namespace"], "catalog_digest": checked["catalog_digest"],
            "rebuilt_catalog_digest": checked["rebuilt_catalog_digest"], "image_count": len(checked["images"]),
            "records": records, "tools": {"oc_mirror": release}, "archives": archives}
