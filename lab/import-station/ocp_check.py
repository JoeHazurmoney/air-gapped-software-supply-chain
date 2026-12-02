"""The pure OpenShift checks for `ocp-load` (story P1-F8-S5, #176).

`ocp-load` loads a bundle's OpenShift archive into target A's registry with oc-mirror. These functions
prove, with no network and no subprocess, that what oc-mirror plans and writes points only at that
registry. The code that runs oc-mirror and talks to the store comes later and calls these.

  bundle facts     parse_sums, bundle_facts, store_path, check_tool
  the plan         read_images, catalog_path, catalog_tag, expected_images, isc_packages, isc_additional, plan_images
  the mapping      check_mapping (oc-mirror's dry run: every image, and where it goes)
  cluster files    check_cluster_files (IDMS, ITMS, CatalogSource, ClusterCatalog), mirror_path
  the log          foreign_hosts, which is a copy of the release build's rule

`SOURCES`, `LOCAL_HOSTS`, `HOST_RE` and `foreign_hosts` are copied from lab/seed/release/bin/ocp_archive.py.
This image can't import that file, because it needs `ocp_copied` and `registry`. A test compares the copy to
the original, so a later fix lands in both.

Every fault is an OcpError with a code from the spec's table. Python 3.12, the standard library and PyYAML.
"""
import dataclasses
import datetime
import json
import os
import posixpath
import re
import stat
import sys

import yaml

REGISTRY_PREFIX = "ocp"   # a vendor path `p` is stored as `<registry>/ocp/p`

# ---- copied from lab/seed/release/bin/ocp_archive.py ------------------------------------------------------------

SOURCES = ("registry.redhat.io", "registry.access.redhat.com")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")   # oc-mirror's own cache registry, on any port
HOST_RE = re.compile(rb"(?P<scheme>docker|https?)://(?:[^/@\s\"']*@)?(?P<host>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+)(?::(?P<port>[0-9]+))?")


def foreign_hosts(log, allowed):
    """The `host[:port]` names in oc-mirror's log that are not allowed. Empty means the log is clean.

    The log names the image's registry, not the host the bytes came from, so a Red Hat name is fine as an
    image name (`docker://`) with no port. An `https://` URL to a Red Hat host is a direct contact, so it is
    foreign. Also allowed: oc-mirror's own cache on `127.0.0.1` or `localhost` (any port), and `allowed`,
    the registry's own `host:port`.
    """
    found = set()
    for m in HOST_RE.finditer(log):
        host = m.group("host").decode("ascii").lower()
        port = m.group("port")
        name = host + (":" + port.decode("ascii") if port else "")
        image_name = m.group("scheme") == b"docker"
        if name == allowed.lower() or host in LOCAL_HOSTS or (image_name and port is None and host in SOURCES):
            continue
        found.add(name)
    return found


# ---- errors and shapes ------------------------------------------------------------------------------------------

class OcpError(Exception):
    """A check failed. `code` is the spec's code (OCP_PLAN_MISMATCH and so on), `message` is a short reason."""

    def __init__(self, code, message):
        super().__init__("%s %s" % (code, message))
        self.code, self.message = code, message


_SEG = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_PATH = r"%s(?:/%s)*" % (_SEG, _SEG)
_HEX64 = re.compile(r"[0-9a-f]{64}")
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
_SUMS_LINE = re.compile(r"([0-9a-f]{64})  (\S.*)")
_TAR = re.compile(r"mirror_[0-9]+\.tar")
_IMAGE_LINE = re.compile(r"(?P<host>[A-Za-z0-9.-]+(?::[0-9]+)?)/(?P<path>%s)@(?P<digest>sha256:[0-9a-f]{64})" % _PATH)
_PATH_ONLY = re.compile(_PATH)
_API_VERSION = re.compile(r"[A-Za-z0-9.-]+/v[0-9]+[a-z0-9]*")

# A host, a slash, a path, and an optional tag or digest. The host is a dotted name with an optional port, or a
# single label with a port (`localhost:5000`), or a bracketed IPv6 address with an optional port. The last two
# are pullable too. The implicit docker.io form (`evil/x:tag`) is left out, because it matches ordinary `a/b`
# text. The pattern matches `config.openshift.io/v1`, so the wide net skips apiVersion and kind by field
# name, not by pattern.
IMAGE_RE = re.compile(
    r"(?<![A-Za-z0-9._-])"
    r"(?:(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+(?::[0-9]+)?|[A-Za-z0-9-]+:[0-9]+|\[[0-9A-Fa-f:]+\](?::[0-9]+)?)"
    r"/[A-Za-z0-9._/-]+(?:[:@][A-Za-z0-9._:-]+)?")


def _plan(message):
    return OcpError("OCP_PLAN_MISMATCH", message)


def _foreign(message):
    return OcpError("OCP_FOREIGN_MIRROR", message)


def _clean_rel(path):
    """True for a relative path of plain segments: no empty, `.` or `..` segment, no backslash."""
    return (isinstance(path, str) and "\\" not in path and bool(path)
            and all(seg not in ("", ".", "..") for seg in path.split("/")))


# ---- bundle facts -----------------------------------------------------------------------------------------------

def parse_sums(text):
    """BUNDLE-MANIFEST (`<64 hex>  <path>` lines) as {path: sha256}. A bad line or a repeated path is OCP_HASH_MISMATCH."""
    sums = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = _SUMS_LINE.fullmatch(line)
        if not m or not _clean_rel(m.group(2)) or m.group(2) in sums:
            raise OcpError("OCP_HASH_MISMATCH", "BUNDLE-MANIFEST line %d is not a sum line" % number)
        sums[m.group(2)] = m.group(1)
    return sums


def _get(obj, key, kind, where):
    value = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(value, kind) or isinstance(value, bool) and kind is int:
        raise _plan("bundle-manifest.json: %s has no valid %s" % (where, key))
    return value


def bundle_facts(manifest_json, catalog, sums):
    """What `ocp-load` needs from bundle-manifest.json for the entry of `catalog`.

    Keys: oc_mirror, pinned, rebuilt, image_count, tars (a list of (bundle_path, size)), tar_size, side
    ({"isc.yaml": path, "images.txt": path}) and hashes ({bundle_path: sha256} for every tar and both side
    files). The entry lists only the tars. The two side files sit in the tars' folder and are named only in
    BUNDLE-MANIFEST, so their paths are built here and every hash comes from `sums`.
    """
    try:
        doc = json.loads(manifest_json)
    except (ValueError, RecursionError):
        raise _plan("bundle-manifest.json is not valid JSON")
    tools = _get(doc, "tools", dict, "the manifest")
    entries = [e for e in _get(doc, "entries", list, "the manifest") if isinstance(e, dict) and e.get("catalog") == catalog]
    if len(entries) != 1:
        raise _plan("bundle-manifest.json has %d entries for %s; it must have exactly one" % (len(entries), catalog))
    entry = entries[0]
    block = _get(entry, "ocp", dict, "the entry")
    facts = {
        "oc_mirror": _get(tools, "oc_mirror", str, "tools"),
        "pinned": _get(block, "catalog_digest", str, "ocp"),
        "rebuilt": _get(block, "rebuilt_catalog_digest", str, "ocp"),
        "image_count": _get(block, "image_count", int, "ocp"),
    }
    for key in ("pinned", "rebuilt"):
        if not _DIGEST.fullmatch(facts[key]):
            raise _plan("bundle-manifest.json: the %s catalog digest is not sha256:<64 hex>" % key)

    tars = []
    for item in _get(entry, "files", list, "the entry"):
        path = _get(item, "bundle_path", str, "a file")
        if _TAR.fullmatch(posixpath.basename(path)):
            if not _clean_rel(path) or any(path == seen for seen, _ in tars):
                raise _plan("bundle-manifest.json: a tar path is not a plain relative path, or is listed twice")
            size = _get(item, "size", int, path)
            if size < 0:
                raise _plan("bundle-manifest.json: %s has a negative size" % path)
            tars.append((path, size))
    tars.sort()
    folders = {posixpath.dirname(path) for path, _ in tars}
    if len(folders) != 1:
        raise _plan("the entry's tars must be in one folder; found %d" % len(folders))
    folder = folders.pop()
    side = {name: posixpath.join(folder, name) for name in ("isc.yaml", "images.txt")}
    hashes = {}
    for path in [p for p, _ in tars] + list(side.values()):
        if path not in sums:
            raise OcpError("OCP_HASH_MISMATCH", "BUNDLE-MANIFEST has no line for %s" % path)
        hashes[path] = sums[path]
    facts.update(tars=tars, tar_size=sum(size for _, size in tars), side=side, hashes=hashes)
    return facts


def store_path(bundle, bundle_path):
    """Where the import put a file in raw-hosted: `ocp/<bundle>/<rest>` for `ocp/<rest>`.

    This is import_bundle._store_place for the `ocp` case. A path outside `ocp/` is not an OpenShift file.
    """
    top, _, rest = bundle_path.partition("/")
    if top != "ocp" or not _clean_rel(bundle_path) or not rest or not _clean_rel(bundle):
        raise _plan("%s is not a file under ocp/" % bundle_path)
    return "ocp/%s/%s" % (bundle, rest)


def check_tool(release_text, wanted):
    """{"release", "tarball_sha256"} from the release file the image build wrote, if release is `wanted`.

    It reads the file as ocp_promote.installed_release does. An unreadable file, a bad form or another
    release is OCP_VERSION_MISMATCH.
    """
    pairs = dict(line.strip().split("=", 1) for line in release_text.splitlines() if "=" in line)
    release, sha = pairs.get("release", ""), pairs.get("tarball_sha256", "")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", release) or not _HEX64.fullmatch(sha):
        raise OcpError("OCP_VERSION_MISMATCH", "the oc-mirror release file does not hold release=X.Y.Z and tarball_sha256=<64 hex>")
    if release != wanted:
        raise OcpError("OCP_VERSION_MISMATCH", "oc-mirror in this image is %s, the bundle was built with %s" % (release, wanted))
    return {"release": release, "tarball_sha256": sha}


# ---- the plan ---------------------------------------------------------------------------------------------------

def read_images(text):
    """(host, path, digest) for each non-blank line `<host>/<path>@sha256:<64 hex>`.

    The host stays, because the IDMS sources name it. A line of any other form is OCP_PLAN_MISMATCH.
    """
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = _IMAGE_LINE.fullmatch(line.strip())
        if not m:
            raise _plan("images.txt line %d is not <host>/<path>@sha256:<64 hex>" % number)
        out.append((m.group("host"), m.group("path"), m.group("digest")))
    return out


def catalog_path(images, pinned):
    """The path of the one `images` entry whose digest is the pinned catalog's."""
    found = [path for _, path, digest in images if digest == pinned]
    if len(found) != 1:
        raise _plan("images.txt has %d entries with the pinned catalog digest; it must have exactly one" % len(found))
    return found[0]


def catalog_tag(rebuilt):
    """`sha256-<hex>` of the rebuilt catalog's digest. oc-mirror derives this tag from content, so it never moves."""
    m = _DIGEST.fullmatch(rebuilt)
    if not m:
        raise _plan("the rebuilt catalog digest is not sha256:<64 hex>")
    return "sha256-" + m.group(1)


def expected_images(images, pinned, rebuilt):
    """The (path, digest) set `images` holds, with the pinned catalog swapped for the same path at `rebuilt`."""
    catalog_path(images, pinned)   # the pinned digest must name exactly one entry
    return {(p, rebuilt if d == pinned else d) for _, p, d in images}


def _differences(want, got, what):
    """A short message naming up to three differences between two sets of (path, digest)."""
    lines = []
    for label, items in (("missing from the %s" % what, sorted(want - got)), ("not in images.txt", sorted(got - want))):
        for path, digest in items[:3]:
            lines.append("%s: %s@%s" % (label, path, digest[:19]))
    return "; ".join(lines[:3]) + (" (and more)" if len(want ^ got) > 3 else "")


def _split_digest_ref(ref, where):
    """(path, digest) for `<host>/<path>@sha256:<hex>`. A ref with no digest can't be proven by digest."""
    m = _IMAGE_LINE.fullmatch(ref) if isinstance(ref, str) else None
    if not m:
        raise _plan("%s is not an image by digest: %s" % (where, str(ref)[:80]))
    return m.group("path"), m.group("digest")


def _isc(isc_text):
    try:
        doc = yaml.safe_load(isc_text)
    except (yaml.YAMLError, RecursionError):
        raise _plan("isc.yaml is not valid YAML")
    mirror = doc.get("mirror") if isinstance(doc, dict) else None
    if not isinstance(mirror, dict):
        raise _plan("isc.yaml has no mirror section")
    return mirror


def isc_packages(isc_text):
    """The package names the ISC asks for, across its operators."""
    names = []
    for op in _isc(isc_text).get("operators") or []:
        for package in (op.get("packages") or []) if isinstance(op, dict) else []:
            if not isinstance(package, dict) or not isinstance(package.get("name"), str):
                raise _plan("isc.yaml has a package with no name")
            names.append(package["name"])
    return names


def isc_additional(isc_text):
    """(path, digest) of each additional image in the ISC. Each must be named by digest."""
    out = []
    for item in _isc(isc_text).get("additionalImages") or []:
        out.append(_split_digest_ref(item.get("name") if isinstance(item, dict) else None, "an additional image"))
    return out


def _json_objects(text):
    """The JSON objects in a stream of them (the form catalog.json takes), read with raw_decode."""
    decoder, pos, out = json.JSONDecoder(), 0, []
    try:
        while True:
            while pos < len(text) and text[pos].isspace():
                pos += 1
            if pos >= len(text):
                return out
            obj, pos = decoder.raw_decode(text, pos)
            out.append(obj)
    except (ValueError, RecursionError):
        raise _plan("a catalog file is not a stream of JSON objects")


def plan_images(isc_text, catalog_json_texts, images, pinned, rebuilt):
    """The checked set of (path, digest), sorted, and proof that it is the set `images.txt` names.

    It is every olm.bundle `image` and `relatedImages[].image` of the ISC's packages, the ISC's additional
    images, and the catalog's own path at `rebuilt`. Entries from every catalog file are joined first. Bundles
    of other packages in the catalog are ignored. Anything other than `expected_images` is OCP_PLAN_MISMATCH.
    """
    packages = set(isc_packages(isc_text))
    got = set(isc_additional(isc_text))
    got.add((catalog_path(images, pinned), rebuilt))
    for text in catalog_json_texts:
        for obj in _json_objects(text):
            if not isinstance(obj, dict) or obj.get("schema") != "olm.bundle" \
                    or not isinstance(obj.get("package"), str) or obj["package"] not in packages:
                continue
            got.add(_split_digest_ref(obj.get("image"), "a bundle image"))
            for related in obj.get("relatedImages") or []:
                got.add(_split_digest_ref(related.get("image") if isinstance(related, dict) else None, "a related image"))
    want = expected_images(images, pinned, rebuilt)
    if got != want:
        raise _plan("the catalog's images are not the images.txt set (%s)" % _differences(want, got, "plan"))
    return sorted(got)


# ---- the mapping ------------------------------------------------------------------------------------------------

_MAP_LINE = re.compile(r"docker://(?P<src>[^=\s]+)=docker://(?P<dst>[^=\s]+)")
_CACHE_HOST = re.compile(r"(?P<host>\[[0-9A-Fa-f:]+\]|[^:/\[\]]+)(?::[0-9]+)?")


def _split_tag(rest):
    """(path, tag) of `<path>[:<tag>]`. The tag is None when there is none."""
    path, colon, tag = rest.rpartition(":")
    return (path, tag) if colon else (rest, None)


def check_mapping(mapping_text, expected, registry, rebuilt):
    """Prove oc-mirror's dry-run mapping sends exactly the expected images to `<registry>/ocp/`.

    Each line is `docker://<source>=docker://<dest>`. The source is oc-mirror's own cache. The dest has the
    source's path. An image's source tag is `sha256-<hex>`, so its digest is known, and its dest tag must be
    the same. The catalog's source tag is a hash of nothing useful, so only its path is read, and its dest tag
    must be the rebuilt catalog's. The (path, digest) pairs must equal `expected`. Any fault is OCP_PLAN_MISMATCH.
    """
    prefix = "%s/%s/" % (registry, REGISTRY_PREFIX)
    catalog_paths = {path for path, digest in expected if digest == rebuilt}
    seen = set()
    for number, line in enumerate(mapping_text.splitlines(), 1):
        if not line.strip():
            continue
        m = _MAP_LINE.fullmatch(line.strip())
        if not m:
            raise _plan("mapping line %d is not docker://<source>=docker://<dest>" % number)
        src_host, _, src_rest = m.group("src").partition("/")
        src_path, src_tag = _split_tag(src_rest)
        cache = _CACHE_HOST.fullmatch(src_host)
        if not cache or cache.group("host") not in LOCAL_HOSTS:
            raise _plan("mapping line %d reads from %s, which is not oc-mirror's cache" % (number, src_host))
        if not m.group("dst").startswith(prefix):
            raise _plan("mapping line %d writes outside %s" % (number, prefix))
        dst_path, dst_tag = _split_tag(m.group("dst")[len(prefix):])
        if not _PATH_ONLY.fullmatch(src_path) or dst_path != src_path:
            raise _plan("mapping line %d: the dest path is not the source path (%s)" % (number, src_path[:80]))
        if src_path in catalog_paths:
            digest = rebuilt
            if dst_tag != catalog_tag(rebuilt):
                raise _plan("mapping line %d: the catalog's dest tag is not %s" % (number, catalog_tag(rebuilt)))
        else:
            tag = _DIGEST.fullmatch(src_tag.replace("sha256-", "sha256:", 1)) if src_tag else None
            if not tag:
                raise _plan("mapping line %d: the source tag of %s is not sha256-<64 hex>" % (number, src_path))
            digest = tag.group(0)
            if dst_tag != src_tag:
                raise _plan("mapping line %d: the dest tag of %s is not its source tag" % (number, src_path))
        seen.add((src_path, digest))
    expected = set(expected)
    if seen != expected:
        raise _plan("the mapping is not the planned images (%s)" % _differences(expected, seen, "mapping"))


# ---- the cluster files ------------------------------------------------------------------------------------------

@dataclasses.dataclass
class ClusterReport:
    """What the cluster files hold. `mirrors` and `tag_mirrors` map an IDMS or ITMS source to its mirrors.
    `catalog_tags` lists (repository path under the registry, tag) for each catalog ref that names a tag."""
    files: list
    mirrors: dict
    tag_mirrors: dict
    catalog_tags: list


_FILE_KINDS = (   # (file name pattern, the one kind it may hold)
    (re.compile(r"idms-oc-mirror\.yaml"), "ImageDigestMirrorSet"),
    (re.compile(r"itms-oc-mirror\.yaml"), "ImageTagMirrorSet"),
    (re.compile(r"cs-[A-Za-z0-9._-]+\.yaml"), "CatalogSource"),
    (re.compile(r"cc-[A-Za-z0-9._-]+\.yaml"), "ClusterCatalog"),
)
_MIRROR_FIELDS = {"ImageDigestMirrorSet": "imageDigestMirrors", "ImageTagMirrorSet": "imageTagMirrors"}
_CATALOG_FIELDS = {"CatalogSource": ("spec", "image"), "ClusterCatalog": ("spec", "source", "image", "ref")}


def _valid_source(source, images):
    """True when `source` is `<host>/<prefix>`, with <host> in `images` and <prefix> ending at a segment boundary
    of that entry's path. A full repository path is a prefix too."""
    host, slash, prefix = source.partition("/")
    if not slash or not _PATH_ONLY.fullmatch(prefix):
        return False
    return any(h == host and (p == prefix or p.startswith(prefix + "/")) for h, p, _ in images)


def _mirror_ok(mirror, registry):
    return isinstance(mirror, str) and re.fullmatch(re.escape("%s/%s/" % (registry, REGISTRY_PREFIX)) + _PATH, mirror) is not None


def _split_catalog_ref(ref):
    """(repository, tag, digest) of an image ref. The tag and the digest are None when absent."""
    digest = None
    if "@" in ref:
        ref, digest = ref.split("@", 1)
    last = ref.rsplit("/", 1)[-1]
    tag = None
    if ":" in last:
        ref, tag = ref.rsplit(":", 1)
    return ref, tag, digest


def _check_catalog_ref(name, ref, registry, images, pinned, rebuilt):
    """Prove a catalog ref leads to the rebuilt catalog. Returns (repo path, tag) when it names a tag, else None."""
    want_repo = "%s/%s/%s" % (registry, REGISTRY_PREFIX, catalog_path(images, pinned))
    if not isinstance(ref, str):
        raise OcpError("OCP_CATALOG_MISMATCH", "%s: the catalog ref is not a string" % name)
    repo, tag, digest = _split_catalog_ref(ref)
    if repo != want_repo:
        raise OcpError("OCP_CATALOG_MISMATCH", "%s: the catalog ref is not under %s" % (name, want_repo))
    if digest is None and tag is None:
        raise OcpError("OCP_CATALOG_MISMATCH", "%s: the catalog ref names no tag or digest" % name)
    if digest is not None and digest != rebuilt:
        raise OcpError("OCP_CATALOG_MISMATCH", "%s: the catalog ref's digest is not the rebuilt catalog's" % name)
    if tag is not None and tag != catalog_tag(rebuilt):
        raise OcpError("OCP_CATALOG_MISMATCH", "%s: the catalog ref's tag is not %s" % (name, catalog_tag(rebuilt)))
    return (repo[len(registry) + 1:], tag) if tag is not None else None


_SCALARS = (str, int, float, bool, type(None), datetime.date)   # datetime.datetime is a date


def _show(path):
    return ".".join(str(part) for part in path) or "(document)"


def _walk(name, node, path, is_key=False):
    """(path, string, is_key) for every string under `node`, mapping keys included.

    `path` is a tuple of the real keys and list indexes, so a key that holds a dot can't pass for a nested
    field. Any value that is not a string, a number, a bool, None, a date, a dict or a list (`!!binary`,
    `!!set`, `!!omap`) could hide a string from the scan, so it is OCP_FOREIGN_MIRROR.
    """
    if isinstance(node, str):
        yield path, node, is_key
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(name, key, path + (key,), True)
            yield from _walk(name, value, path + (key,))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(name, value, path + (index,))
    elif not isinstance(node, _SCALARS):
        raise _foreign("%s: %s holds a %s value, which the scan can't read" % (name, _show(path), type(node).__name__))


def _field(doc, names):
    for name in names:
        doc = doc.get(name) if isinstance(doc, dict) else None
    return doc


def _plain_path(reference):
    """True when the path of an image reference has no empty, `.` or `..` segment."""
    path = re.split(r"[:@]", reference.partition("/")[2], 1)[0]
    return all(seg not in ("", ".", "..") for seg in path.split("/"))


def _wide_net(name, doc, kind, registry, images):
    """Every image-looking string (a key too), except the top-level apiVersion and kind values, must be under
    the registry, a valid source, or the catalog's own ref (which has its own check).

    The skip is by the tuple of real keys, so only the real fields are skipped.
    """
    skip = {("apiVersion",), ("kind",), _CATALOG_FIELDS.get(kind, ())}
    try:
        for path, text, is_key in _walk(name, doc, ()):
            if not is_key and path in skip:
                continue
            for m in IMAGE_RE.finditer(text):
                found = m.group(0)
                ours = found.startswith("%s/%s/" % (registry, REGISTRY_PREFIX)) or _valid_source(found, images)
                if not ours or not _plain_path(found):
                    raise _foreign("%s: %s %s holds %s, which is not under %s/%s/ or an allowed source"
                                   % (name, _show(path), "key" if is_key else "value", found[:80], registry,
                                      REGISTRY_PREFIX))
    except RecursionError:
        raise _foreign("%s is nested too deeply to scan" % name)


def _add(into, source, mirrors):
    have = into.setdefault(source, [])
    have.extend(m for m in mirrors if m not in have)


def _check_mirror_set(name, doc, kind, registry, images, report):
    entries = _field(doc, ("spec", _MIRROR_FIELDS[kind]))
    if not isinstance(entries, list):
        raise _foreign("%s: spec.%s is not a list" % (name, _MIRROR_FIELDS[kind]))
    for index, entry in enumerate(entries):
        where = "spec.%s[%d]" % (_MIRROR_FIELDS[kind], index)
        source = entry.get("source") if isinstance(entry, dict) else None
        mirrors = entry.get("mirrors") if isinstance(entry, dict) else None
        if not isinstance(source, str) or not _valid_source(source, images):
            raise _foreign("%s: %s.source is not a prefix of an image in images.txt" % (name, where))
        if not isinstance(mirrors, list) or not mirrors:
            raise _foreign("%s: %s.mirrors is not a list of mirrors" % (name, where))
        for i, mirror in enumerate(mirrors):
            if not _mirror_ok(mirror, registry):
                raise _foreign("%s: %s.mirrors[%d] is not under %s/%s/" % (name, where, i, registry, REGISTRY_PREFIX))
        _add(report.mirrors if kind == "ImageDigestMirrorSet" else report.tag_mirrors, source, mirrors)


def _load_docs(folder, name):
    path = os.path.join(folder, name)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise _foreign("%s is not a plain file" % name)
        with open(path, encoding="utf-8") as fh:
            return [d for d in yaml.safe_load_all(fh) if d is not None]
    except (OSError, UnicodeDecodeError, yaml.YAMLError, RecursionError):
        raise _foreign("%s cannot be read as YAML" % name)


def check_cluster_files(folder, registry, images, pinned, rebuilt):
    """Prove the cluster files name only `registry` (spec section 3). Returns a ClusterReport.

    Each file is read with yaml.safe_load_all and every document is checked. The file name fixes the one kind
    it may hold. Foreign mirrors, bad sources, unknown files or kinds, and image-looking strings in any field
    are OCP_FOREIGN_MIRROR. A catalog ref that doesn't lead to the rebuilt catalog is OCP_CATALOG_MISMATCH.
    """
    report = ClusterReport(files=[], mirrors={}, tag_mirrors={}, catalog_tags=[])
    counts = {"ImageDigestMirrorSet": 0, "CatalogSource": 0, "ClusterCatalog": 0}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        raise _plan("the cluster-resources folder cannot be read")
    for name in names:
        kinds = [kind for pattern, kind in _FILE_KINDS if pattern.fullmatch(name)]
        if not kinds:
            raise _foreign("%s is not a cluster file oc-mirror is known to write" % name)
        docs = _load_docs(folder, name)
        for doc in docs:
            kind = doc.get("kind") if isinstance(doc, dict) else None
            api = doc.get("apiVersion") if isinstance(doc, dict) else None
            if kind != kinds[0]:
                raise _foreign("%s: kind %s is not %s" % (name, str(kind)[:40], kinds[0]))
            if not isinstance(api, str) or not _API_VERSION.fullmatch(api):
                raise _foreign("%s: apiVersion is not <group>/<version>" % name)
            if kind in _MIRROR_FIELDS:
                _check_mirror_set(name, doc, kind, registry, images, report)
            else:
                fields = _CATALOG_FIELDS[kind]
                named = _check_catalog_ref(name, _field(doc, fields), registry, images, pinned, rebuilt)
                if named:
                    report.catalog_tags.append(named)
            _wide_net(name, doc, kind, registry, images)
            counts[kind] = counts.get(kind, 0) + 1
        if docs:   # a file of empty documents proves nothing, so it isn't counted
            report.files.append(name)
    if not counts["ImageDigestMirrorSet"]:
        raise _plan("the cluster files hold no ImageDigestMirrorSet")
    if not (counts["CatalogSource"] or counts["ClusterCatalog"]):
        raise OcpError("OCP_CATALOG_MISMATCH", "the cluster files hold no CatalogSource or ClusterCatalog")
    return report


def mirror_path(mirrors, host, vendor_path, registry):
    """The repository path under `registry` an image is stored at, such as `ocp/compliance/x`.

    It picks the longest IDMS source `S` where `<host>/<vendor_path>` equals `S` or starts with `S/`, then
    joins that source's first mirror (without the registry) to the rest of the path. It is for images that are
    not the catalog. The catalog has no IDMS entry: the caller builds its path as `ocp/<catalog path>`.
    """
    ref = "%s/%s" % (host, vendor_path)
    sources = [s for s in mirrors if ref == s or ref.startswith(s + "/")]
    if not sources:
        raise _foreign("no mirror source covers %s" % ref)
    source = max(sources, key=len)
    mirror = mirrors[source][0] if mirrors[source] else ""
    if not mirror.startswith(registry + "/"):
        raise _foreign("the mirror of %s is not under %s" % (source, registry))
    return mirror[len(registry) + 1:] + ref[len(source):]


# ---- the command line -------------------------------------------------------------------------------------------

def main(argv=None):
    """`ocp_check.py cluster-files <folder> <registry> <images.txt> <pinned digest> <rebuilt digest>`.

    Prints `OK <n> files` and returns 0, or `<CODE> <message>` and returns 1. The checks playbook runs it.
    """
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 6 or args[0] != "cluster-files":
        print("usage: ocp_check.py cluster-files <folder> <registry> <images.txt> <pinned digest> <rebuilt digest>",
              file=sys.stderr)
        return 2
    _, folder, registry, images_file, pinned, rebuilt = args
    try:
        try:
            with open(images_file, encoding="utf-8") as fh:
                images = read_images(fh.read())
        except (OSError, UnicodeDecodeError):
            raise _plan("images.txt cannot be read")
        report = check_cluster_files(folder, registry, images, pinned, rebuilt)
    except OcpError as err:
        print("%s %s" % (err.code, err.message))
        return 1
    print("OK %d files" % len(report.files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
