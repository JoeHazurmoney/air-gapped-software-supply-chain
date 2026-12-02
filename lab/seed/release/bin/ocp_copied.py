"""The DMZ's archive helpers, copied for the OpenShift step of the bundle build (story P1-F6-S4).

The build reads the oc-mirror archive it made the same way the DMZ's acquire job reads one: it lists
the images from the tar member names, takes each one's source registry from mapping.txt, and checks that
every pinned package version is a bundle in the filtered catalog. The bundle job ships no DMZ code, so
the helpers are copied here. Only the error class differs: the DMZ's AcquireError is OcpError here, by
the alias line below, so every body stays the same. test_ocp_copied.py fails when a copy drifts.
Python 3.12, standard library only.
"""
import json
import os
import re
import tarfile

# Copied from lab/seed/dmz-acquire/bin/acquire_ocp.py at commit 9a56b2e: the constants, the error class
# and the helpers named in test_ocp_copied.py, unchanged. Move them together, in one commit.
REF_RE = re.compile(
    r"^(?P<repo>[a-z0-9.-]+(?::[0-9]+)?/[a-z0-9._/-]+?)(?::(?P<tag>[A-Za-z0-9._-]+))?"
    r"@(?P<digest>sha256:[0-9a-f]{64})$")
REVISION_RE = re.compile(r"^docker/registry/v2/repositories/(?P<repo>.+)/_manifests/revisions/sha256/(?P<hex>[0-9a-f]{64})/link$")
MAPPING_NAME = "working-dir/dry-run/mapping.txt"
MAPPING_RE = re.compile(r"^docker://(?P<registry>[^/\s]+)/(?P<repo>[^@\s]+)@sha256:(?P<hex>[0-9a-f]{64})=docker://")
CATALOG_RE = re.compile(r"^working-dir/operator-catalogs/[^/]+/[0-9a-f]{64}/filtered-catalogs/[^/]+/"
                        r"catalog-config/(?P<pkg>[^/]+)/catalog\.json$")
BUNDLE_IMAGE_RE = re.compile(r"@sha256:(?P<hex>[0-9a-f]{64})$")
RELEASE_FILE = "/usr/local/share/oc-mirror/release"
MAX_MAPPING_BYTES = 16 << 20
MAX_CATALOG_BYTES = 16 << 20


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


OcpError = AcquireError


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


def clean_env(env):
    """A copy of env without REGISTRY_*: oc-mirror's built-in registry reads each as a setting."""
    return {k: v for k, v in (env if env is not None else os.environ).items() if not k.startswith("REGISTRY_")}
