"""Tests for bin/ocp_archive.py: the approved set, the ISC and registries.conf (story P1-F6-S4).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

A fake Nexus, a fake registry and a fake oc-mirror stand in for the real ones. No test reaches a network or runs
oc-mirror. The archives are tiny tar files that the tests write.
"""
import base64
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import bundle_manifest  # noqa: E402
import ocp_archive  # noqa: E402
import ocp_copied  # noqa: E402
from nexus import NexusError  # noqa: E402
from registry import NotFound  # noqa: E402

HOST = "10.77.0.131:5003"
PIN = "2f09eaea43efd7eec55d91e265efe19a8a17bcde3fe89eb30e35a15a899135a7"
SET12 = "5a6192d2c311"
NS = "ocp/%s-r1" % SET12
INDEX = "sha256:" + "a" * 64          # the entry's catalog digest
PUSHED = "sha256:" + "b" * 64         # the filtered catalog oc-mirror pushed
UBI = "sha256:" + "c" * 64
EXTRA = "sha256:" + "d" * 64
ARCH1, ARCH2 = "1" * 64, "2" * 64
SET_PATH = NS + "/set.json"
CATALOG = "registry.redhat.io/redhat/redhat-operator-index"


def entry():
    """A catalog entry with two operator packages and two additional images."""
    return {"id": "ocp-operators", "ecosystem": "ocp", "source": {
        "oc_mirror_version": "4.22.22",
        "operators": {"catalog": "%s:v4.22@%s" % (CATALOG, INDEX), "packages": [
            {"name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"},
            {"name": "compliance-operator", "channel": "stable", "version": "1.7.0"}]},
        "additional_images": [
            "registry.access.redhat.com/ubi10/ubi-minimal:10.3@" + UBI,
            "registry.access.redhat.com/ubi10/ubi:10.3@sha256:" + "e" * 64]}}


def lock(**over):
    """The lock entry, in the form resolve._ocp_block writes."""
    block = {"packages": ["compliance-operator@1.7.0", "file-integrity-operator@1.5.0"],
             "additional_images": [UBI, "sha256:" + "e" * 64],
             "set_json": {"repo": "approved-raw", "path": SET_PATH},
             "archives": [{"sha256": ARCH1}, {"sha256": ARCH2}],
             "index_digest": INDEX}
    block.update(over)
    return {"catalog": "ocp-operators", "ecosystem": "ocp", "ocp": block}


def set_doc(**over):
    doc = {"schema_version": 1, "set12": SET12, "product_id": "ocp-operators", "drop": "drop-20261128-1-ocp",
           "archives": [{"name": "mirror_000001.tar", "sha256": ARCH1, "size_bytes": 5},
                        {"name": "mirror_000002.tar", "sha256": ARCH2, "size_bytes": 6}],
           "isc": {"path": NS + "/isc.yaml", "sha256": "f" * 64},
           "oc_mirror_version": "4.22.22", "namespace": NS,
           "images": [{"source": CATALOG, "digest": INDEX, "pushed_digest": PUSHED,
                       "approved_ref": "%s/%s/redhat/redhat-operator-index@%s" % (HOST, NS, PUSHED)},
                      {"source": "registry.access.redhat.com/ubi10/ubi-minimal", "digest": UBI,
                       "approved_ref": "%s/%s/ubi10/ubi-minimal@%s" % (HOST, NS, UBI)}],
           "extra": [{"approved_ref": "%s/%s/ubi10/ubi-minimal:sha256-x.sig" % (HOST, NS), "digest": EXTRA}],
           "cluster_resources": [], "promoted_at": "2026-11-28T10:00:00Z",
           "pipeline": {"project": "p", "id": 1, "url": "https://x", "job_id": 2}}
    doc.update(over)
    return doc


class FakeNexus:
    def __init__(self, files=None, error=None):
        self.files, self.error, self.calls = files or {}, error, []

    def download(self, repo, path, dest, hasher=None):
        self.calls.append((repo, path))
        if self.error:
            raise self.error
        with open(dest, "wb") as f:
            f.write(self.files[(repo, path)])


def nexus_with(doc=None, raw=None):
    data = raw if raw is not None else json.dumps(doc if doc is not None else set_doc()).encode()
    return FakeNexus({("approved-raw", SET_PATH): data})


class NarrowIsc(unittest.TestCase):
    def setUp(self):
        self.isc = ocp_copied.build_isc(entry())

    def names(self, isc):
        return [p["name"] for p in isc["mirror"]["operators"][0]["packages"]]

    def test_unlisted_operator_left_out(self):
        lk = lock(packages=["file-integrity-operator@1.5.0"])
        out = ocp_archive.narrow_isc(self.isc, lk, PUSHED)
        self.assertEqual(self.names(out), ["file-integrity-operator"])

    def test_all_listed_stays_whole(self):
        out = ocp_archive.narrow_isc(self.isc, lock(), PUSHED)
        self.assertEqual(self.names(out), ["file-integrity-operator", "compliance-operator"])
        self.assertEqual(len(out["mirror"]["additionalImages"]), 2)

    def test_unlisted_additional_image_left_out(self):
        out = ocp_archive.narrow_isc(self.isc, lock(additional_images=[UBI]), PUSHED)
        self.assertEqual(out["mirror"]["additionalImages"],
                         [{"name": "registry.access.redhat.com/ubi10/ubi-minimal@" + UBI}])

    def test_no_additional_images_drops_the_key(self):
        out = ocp_archive.narrow_isc(self.isc, lock(additional_images=[]), PUSHED)
        self.assertNotIn("additionalImages", out["mirror"])

    def test_no_packages_drops_the_catalog(self):
        # An empty package list would mean every package in oc-mirror.
        out = ocp_archive.narrow_isc(self.isc, lock(packages=[]), PUSHED)
        self.assertNotIn("operators", out["mirror"])

    def test_catalog_uses_approved_digest(self):
        out = ocp_archive.narrow_isc(self.isc, lock(), PUSHED)
        self.assertEqual(out["mirror"]["operators"][0]["catalog"], "%s@%s" % (CATALOG, PUSHED))

    def test_input_is_not_changed(self):
        before = copy.deepcopy(self.isc)
        ocp_archive.narrow_isc(self.isc, lock(packages=["file-integrity-operator@1.5.0"]), PUSHED)
        self.assertEqual(self.isc, before)

    def bad(self, lk):
        with self.assertRaises(ocp_copied.OcpError) as cm:
            ocp_archive.narrow_isc(self.isc, lk, PUSHED)
        self.assertEqual(cm.exception.code, "BAD_LOCK")

    def test_lock_names_unknown_package(self):
        self.bad(lock(packages=["file-integrity-operator@1.5.0", "other-operator@1.0.0"]))

    def test_lock_names_other_version_of_package(self):
        self.bad(lock(packages=["file-integrity-operator@1.6.0", "compliance-operator@1.7.0"]))

    def test_lock_names_unknown_additional_image(self):
        self.bad(lock(additional_images=[UBI, "sha256:" + "9" * 64]))

    def test_index_digest_differs_is_bad_lock(self):
        self.bad(lock(index_digest="sha256:" + "9" * 64))

    def test_no_index_digest_is_bad_lock(self):
        lk = lock()
        del lk["ocp"]["index_digest"]
        self.bad(lk)

    def test_no_ocp_block_is_bad_lock(self):
        self.bad({"catalog": "ocp-operators"})


class RegistriesConf(unittest.TestCase):
    def test_registries_conf(self):
        text = ocp_archive.registries_conf("%s/%s" % (HOST, NS))
        conf = tomllib.loads(text)
        self.assertEqual(conf.get("unqualified-search-registries", []), [])
        rows = {r["prefix"]: r for r in conf["registry"]}
        self.assertEqual(sorted(rows), ["registry.access.redhat.com", "registry.redhat.io"])
        for host, row in rows.items():
            self.assertEqual(row["location"], host)
            self.assertEqual(row["mirror"], [{"location": "%s/%s" % (HOST, NS), "pull-from-mirror": "digest-only"}])

    def test_custom_sources(self):
        conf = tomllib.loads(ocp_archive.registries_conf("h:1/ocp/x", sources=("quay.io",)))
        self.assertEqual([r["prefix"] for r in conf["registry"]], ["quay.io"])

    def test_prefix_that_breaks_the_file_is_refused(self):
        for prefix in ('h/ns"\nlocation = "evil', "", "h ns"):
            with self.subTest(prefix=prefix), self.assertRaises(ocp_copied.OcpError) as cm:
                ocp_archive.registries_conf(prefix)
            self.assertEqual(cm.exception.code, "BAD_LOCK")


class LoadSet(unittest.TestCase):
    def load(self, nexus=None, lk=None):
        return ocp_archive.load_set(nexus or nexus_with(), lk or lock(), HOST, PIN)

    def bad(self, **kw):
        with self.assertRaises(ocp_copied.OcpError) as cm:
            self.load(**kw)
        self.assertEqual(cm.exception.code, "BAD_LOCK")
        return cm.exception

    def test_load_set_good(self):
        nx = nexus_with()
        got = self.load(nx)
        self.assertEqual(nx.calls, [("approved-raw", SET_PATH)])
        self.assertEqual(got["prefix"], "%s/%s" % (HOST, NS))
        self.assertEqual(got["namespace"], NS)
        self.assertEqual(got["catalog_digest"], PUSHED)
        self.assertEqual(got["oc_mirror_pin"], PIN)
        self.assertEqual(got["set_digests"], {INDEX, PUSHED, UBI, EXTRA})
        self.assertEqual(got["set_top"], {INDEX, UBI, EXTRA})
        self.assertEqual(got["set_catalog"], {INDEX, PUSHED})

    def test_load_set_catalog_side_holds_the_catalog_source_only(self):
        child = "sha256:" + "7" * 64
        doc = set_doc()
        doc["images"].append({"source": CATALOG, "digest": child})
        doc["images"].append({"digest": "sha256:" + "8" * 64})        # no source: not the catalog's
        got = self.load(nexus_with(doc))
        self.assertEqual(got["set_catalog"], {INDEX, PUSHED, child})
        self.assertIn("sha256:" + "8" * 64, got["set_top"])

    def test_load_set_live_shape(self):
        # The live set: one archive, no extra, and the pushed catalog digest is also an images item of its own.
        doc = set_doc(archives=[{"name": "mirror_000001.tar", "sha256": ARCH1, "size_bytes": 5}], extra=[])
        doc["images"].append({"source": CATALOG, "digest": PUSHED,
                              "approved_ref": "%s/%s/redhat/redhat-operator-index@%s" % (HOST, NS, PUSHED)})
        got = self.load(nexus_with(doc), lock(archives=[{"sha256": ARCH1}]))
        self.assertEqual(got["catalog_digest"], PUSHED)
        self.assertEqual(got["set_digests"], {INDEX, PUSHED, UBI})
        self.assertEqual(got["set_top"], {INDEX, PUSHED, UBI})
        self.assertEqual(got["set_catalog"], {INDEX, PUSHED})

    def test_load_set_uses_r1_namespace(self):
        self.assertEqual(self.load()["namespace"], "ocp/5a6192d2c311-r1")

    def test_load_set_first_try_namespace(self):
        ns = "ocp/" + SET12
        path = ns + "/set.json"
        nx = FakeNexus({("approved-raw", path): json.dumps(set_doc(namespace=ns)).encode()})
        lk = lock(set_json={"repo": "approved-raw", "path": path})
        self.assertEqual(self.load(nx, lk)["prefix"], "%s/%s" % (HOST, ns))

    def test_load_set_bad_namespace_fails(self):
        for ns in ("ocp/ABCDEF012345", "ocp/5a6192d2c311-rx", "ocp/5a6192d2c31", "other/5a6192d2c311", NS + "/x"):
            with self.subTest(ns=ns):
                self.bad(nexus=nexus_with(set_doc(namespace=ns)))

    def test_load_set_namespace_set12_mismatch_fails(self):
        self.bad(nexus=nexus_with(set_doc(set12="0" * 12)))

    def test_load_set_path_not_in_namespace_fails(self):
        nx = FakeNexus({("approved-raw", "ocp/other/set.json"): json.dumps(set_doc()).encode()})
        self.bad(nexus=nx, lk=lock(set_json={"repo": "approved-raw", "path": "ocp/other/set.json"}))

    def test_load_set_other_repo_refused(self):
        nx = nexus_with()
        self.bad(nexus=nx, lk=lock(set_json={"repo": "approved-docker", "path": SET_PATH}))
        self.assertEqual(nx.calls, [])

    def test_load_set_archives_differ_fails(self):
        self.bad(lk=lock(archives=[{"sha256": ARCH1}, {"sha256": "3" * 64}]))
        self.bad(lk=lock(archives=[{"sha256": ARCH1}]))

    def test_load_set_no_matching_image_fails(self):
        self.bad(lk=lock(index_digest="sha256:" + "9" * 64))

    def test_load_set_two_matching_images_fails(self):
        doc = set_doc()
        doc["images"].append(dict(doc["images"][0]))
        self.bad(nexus=nexus_with(doc))

    def test_load_set_catalog_without_pushed_digest_fails(self):
        doc = set_doc()
        del doc["images"][0]["pushed_digest"]
        self.bad(nexus=nexus_with(doc))

    def test_load_set_not_json_fails(self):
        self.bad(nexus=nexus_with(raw=b"not json"))
        self.bad(nexus=nexus_with(raw=b"[]"))

    def test_load_set_wrong_shape_fails(self):
        for key, value in (("schema_version", 2), ("archives", "x"), ("images", {}), ("extra", None),
                           ("set12", 5)):
            with self.subTest(key=key):
                self.bad(nexus=nexus_with(set_doc(**{key: value})))
        doc = set_doc()
        doc["images"][1]["digest"] = "sha256:short"
        self.bad(nexus=nexus_with(doc))
        doc = set_doc()
        doc["extra"][0]["digest"] = 7
        self.bad(nexus=nexus_with(doc))

    def test_load_set_no_ocp_block_fails(self):
        self.bad(lk={"catalog": "ocp-operators"})

    def test_nexus_error_passes_through(self):
        with self.assertRaises(NexusError):
            self.load(FakeNexus(error=NexusError("GET x: Nexus answered 503", 503)))

    def test_set_json_too_large_fails(self):
        self.bad(nexus=nexus_with(raw=b" " * (ocp_archive.MAX_SET_BYTES + 1)))


# ---- the archive and the build ------------------------------------------------------------------------------------
# A tiny archive with the shape of the spike's real one (task-2-spike-report.md): the same four top-level images,
# per-arch children, a .sig manifest, and five revisions of oc-mirror's rebuilt catalog. The digests of the four
# top-level images are the hashes of the manifest bytes the fake registry serves, so the hash check can pass.

def _sha(data):
    return hashlib.sha256(data).hexdigest()


MANIFESTS = {}


def _top(name):
    data = b"manifest of " + name
    MANIFESTS["sha256:" + _sha(data)] = data
    return _sha(data)


A_CAT, A_UBI, A_BUNDLE, A_OPER = _top(b"catalog"), _top(b"ubi"), _top(b"bundle"), _top(b"operator")
UBI_KIDS, OPER_KID, BUNDLE_SIG = ["3" * 64, "4" * 64], "8" * 64, "6" * 64
REBUILT_REVS = ["9" * 64, "0" * 64, "e" * 64, "d" * 64, "f" * 64]
REBUILT = "sha256:" + "0" * 64
RH, ACCESS = "registry.redhat.io", "registry.access.redhat.com"
CAT_REPO, UBI_REPO = "redhat/redhat-operator-index", "ubi10/ubi-minimal"
BUNDLE_REPO = "compliance/openshift-file-integrity-operator-bundle"
OPER_REPO = "compliance/openshift-file-integrity-rhel8-operator"
FILTERED = "4d3f47bb" + "0" * 56
# The mapping's order in the spike: operator, ubi, bundle, catalog.
TOP_IMAGES = [(RH, OPER_REPO, A_OPER), (ACCESS, UBI_REPO, A_UBI), (RH, BUNDLE_REPO, A_BUNDLE), (RH, CAT_REPO, A_CAT)]
SOURCE_REFS = sorted("%s/%s@sha256:%s" % t for t in TOP_IMAGES)
SECRET = "s3cr3t-pw"
TOKEN = base64.b64encode(("bundle:" + SECRET).encode()).decode()
RELEASE = "4.22.22"

REAL_LOG = "\n".join([
    "2026/11/29 16:32:49  [INFO]   : :wave: Hello, welcome to oc-mirror",
    "2026/11/29 16:32:50  [INFO]   : :mag: collecting operator images...",
    "[INFO]   : Rebuilding catalog docker://registry.redhat.io/redhat/redhat-operator-index@sha256:"
    "e977f3357274000aadf0a0ef2d5139095d4a182949934827140ba156c40f65de",
    "docker://registry.redhat.io/compliance/openshift-file-integrity-rhel8-operator@sha256:"
    "ffbe68cc2b7266123019f1f68341908d40ad78a9a941e168b78d3933083ade1e",
    "docker://registry.access.redhat.com/ubi10/ubi-minimal@sha256:"
    "d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753",
    "docker://127.0.0.1:55000/ubi10/ubi-minimal:sha256-d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753",
    "3 / 3 operator images mirrored successfully",
    "1 / 1 additional images mirrored successfully",
    "images to copy 4", ""]).encode()
FOREIGN_LINE = b"docker://quay.io/x/y@sha256:" + b"1" * 64 + b"\n"


def small_entry():
    """The catalog entry: one operator package and one additional image."""
    return {"id": "ocp-operators", "ecosystem": "ocp", "source": {
        "oc_mirror_version": RELEASE,
        "operators": {"catalog": "%s:v4.22@%s" % (CATALOG, INDEX),
                      "packages": [{"name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"}]},
        "additional_images": ["registry.access.redhat.com/ubi10/ubi-minimal:10.3@sha256:" + A_UBI]}}


def small_lock():
    return lock(packages=["file-integrity-operator@1.5.0"], additional_images=["sha256:" + A_UBI],
                archives=[{"sha256": ARCH1, "record": "x"}, {"sha256": ARCH2, "record": "y"}])


def approved(**over):
    tops = {"sha256:" + h for h in (A_CAT, A_UBI, A_BUNDLE, A_OPER)}
    kids = {"sha256:" + h for h in UBI_KIDS + [OPER_KID, BUNDLE_SIG]}
    # As load_set builds them from the live set.json: its `images` lists every revision of the DMZ archive,
    # children included, so set_top holds all the vetted digests. set_catalog is the catalog repository's part.
    out = {"prefix": "%s/%s" % (HOST, NS), "namespace": NS, "catalog_digest": "sha256:" + A_CAT,
           "oc_mirror_pin": PIN, "set_digests": tops | kids, "set_top": tops | kids,
           "set_catalog": {"sha256:" + A_CAT}}
    out.update(over)
    return out


def catalog_json(name="file-integrity-operator", version="1.5.0", operator=True):
    bundle_image = "%s/%s@sha256:%s" % (RH, BUNDLE_REPO, A_BUNDLE)
    related = [{"name": "operator", "image": "%s/%s@sha256:%s" % (RH, OPER_REPO, A_OPER)}] if operator else []
    docs = [{"schema": "olm.package", "name": name},
            {"schema": "olm.bundle", "name": "%s.v%s" % (name, version), "image": bundle_image,
             "properties": [{"type": "olm.package", "value": {"packageName": name, "version": version}}],
             "relatedImages": related + [{"name": "bundle", "image": bundle_image}]}]
    return "\n".join(json.dumps(d) for d in docs).encode()


def mapping_line(registry, repo, hexd):
    return "docker://%s/%s@sha256:%s=docker://127.0.0.1:55000/%s:sha256-%s" % (registry, repo, hexd, repo, hexd)


def default_revisions():
    revs = [(repo, hexd) for _, repo, hexd in TOP_IMAGES]
    revs += [(UBI_REPO, k) for k in UBI_KIDS] + [(OPER_REPO, OPER_KID), (BUNDLE_REPO, BUNDLE_SIG)]
    return revs + [(CAT_REPO, h) for h in REBUILT_REVS]


def _add(tf, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tf.addfile(info, io.BytesIO(data))


def make_tar(path, **over):
    """Write an archive. `over` replaces revisions, mapping, catalogs, digest, logs or more (extra raw members)."""
    spec = {"revisions": default_revisions(), "mapping": [mapping_line(*t) for t in TOP_IMAGES],
            "catalogs": {"file-integrity-operator": catalog_json()}, "digest": (REBUILT + "\n").encode(),
            "logs": {"oc-mirror.log": b"mirrored ok\n"}, "more": []}
    spec.update(over)
    base = "working-dir/operator-catalogs/redhat-operator-index/%s/filtered-catalogs/%s" % (A_CAT, FILTERED)
    with tarfile.open(path, "w") as tf:
        for repo, hexd in spec["revisions"]:
            _add(tf, "docker/registry/v2/repositories/%s/_manifests/revisions/sha256/%s/link" % (repo, hexd),
                 ("sha256:" + hexd).encode())
        _add(tf, ocp_copied.MAPPING_NAME, "\n".join(spec["mapping"]).encode())
        for pkg, raw in spec["catalogs"].items():
            _add(tf, "%s/catalog-config/%s/catalog.json" % (base, pkg), raw)
        if spec["digest"] is not None:
            _add(tf, base + "/digest", spec["digest"])
        for name, data in spec["logs"].items():
            _add(tf, "working-dir/logs/" + name, data)
        for name, data in spec["more"]:
            _add(tf, name, data)
    return path


class FakeTools:
    """Stands in for ocp_archive.Tools: a registry that serves MANIFESTS, and an oc-mirror that writes an archive."""

    def __init__(self, tmp):
        self.release_file = os.path.join(tmp, "release")
        with open(self.release_file, "w") as f:
            f.write("release=%s\ntarball_sha256=%s\n" % (RELEASE, PIN))
        self.auth = os.path.join(tmp, "auth.json")
        self.ca_file = os.path.join(tmp, "ca-source.crt")
        with open(self.ca_file, "w") as f:
            f.write("CERT")
        self.calls, self.inspected = [], []
        self.absent, self.served = set(), dict(MANIFESTS)
        self.logs = {True: REAL_LOG, False: REAL_LOG}
        self.archive_over = {}

    def secret_values(self):
        return [SECRET, TOKEN]

    def binary_version(self):
        return "4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9"

    def inspect_raw(self, repo, digest):
        self.inspected.append((repo, digest))
        if digest in self.absent:
            raise NotFound("skopeo inspect failed (exit 1): manifest unknown")
        return self.served[digest]

    def mirror(self, isc_path, authfile, cache, target, env, dry_run):
        with open(isc_path) as f:
            text = f.read()
        self.calls.append({"isc": isc_path, "isc_text": text, "authfile": authfile, "cache": cache,
                           "target": target, "env": dict(env), "dry_run": dry_run})
        if not dry_run:
            os.makedirs(os.path.join(target, "working-dir", "dry-run"), exist_ok=True)
            with open(os.path.join(target, "working-dir", "big.bin"), "wb") as f:
                f.write(b"x" * 100)
            make_tar(os.path.join(target, "mirror_000001.tar"), **self.archive_over)
        os.makedirs(cache, exist_ok=True)
        return self.logs[dry_run]


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ocp-archive-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tools = FakeTools(self.tmp)


class ForeignHosts(unittest.TestCase):
    def test_real_log_shape_passes(self):
        self.assertEqual(ocp_archive.foreign_hosts(REAL_LOG, HOST), set())

    def test_foreign_host_is_named(self):
        for line, host in ((FOREIGN_LINE, "quay.io"),
                           (b"docker://10.77.0.10:5000/x/y@sha256:" + b"1" * 64, "10.77.0.10:5000")):
            with self.subTest(host=host):
                self.assertEqual(ocp_archive.foreign_hosts(REAL_LOG + line, HOST), {host})

    def test_approved_host_and_local_cache_allowed(self):
        log = b"docker://10.77.0.131:5003/ocp/x/y@sha256:" + b"1" * 64 + b"\ndocker://localhost:5000/a/b:c\n"
        self.assertEqual(ocp_archive.foreign_hosts(log, HOST), set())

    def test_red_hat_with_a_port_is_foreign(self):
        self.assertEqual(ocp_archive.foreign_hosts(b"docker://registry.redhat.io:8443/a/b", HOST),
                         {"registry.redhat.io:8443"})

    def test_https_urls_count(self):
        log = b'Get "https://registry.redhat.io/v2/": dial tcp\nGet "https://evil.example/v2/": x'
        self.assertEqual(ocp_archive.foreign_hosts(log, HOST), {"registry.redhat.io", "evil.example"})

    def test_an_https_url_to_each_red_hat_host_is_foreign(self):
        # A direct contact with Red Hat is what the check exists to catch. Only the image-name form passes.
        for host in ocp_archive.SOURCES:
            for scheme in (b"https", b"http"):
                with self.subTest(host=host, scheme=scheme):
                    line = scheme + b"://" + host.encode() + b"/v2/"
                    self.assertEqual(ocp_archive.foreign_hosts(line, HOST), {host})

    def test_docker_and_bare_image_names_pass(self):
        digest = b"@sha256:" + b"1" * 64
        log = b"\n".join([b"docker://registry.redhat.io/ubi9/ubi" + digest,
                          b"docker://registry.access.redhat.com/ubi10/ubi-minimal" + digest,
                          b"registry.redhat.io/redhat/redhat-operator-index" + digest,
                          b"registry.access.redhat.com/ubi10/ubi-minimal:latest"])
        self.assertEqual(ocp_archive.foreign_hosts(log, HOST), set())

    def test_local_cache_on_any_port_and_the_approved_host_pass_as_urls(self):
        log = b"\n".join([b"docker://127.0.0.1:55000/a/b", b"https://127.0.0.1:1234/v2/", b"http://localhost/v2/",
                          b"docker://localhost:9/a:b", b"https://10.77.0.131:5003/v2/"])
        self.assertEqual(ocp_archive.foreign_hosts(log, HOST), set())

    def test_host_hidden_after_userinfo_is_found(self):
        self.assertEqual(ocp_archive.foreign_hosts(b"docker://user:pw@evil.example/a/b", HOST), {"evil.example"})


class CheckArchive(TmpCase):
    def setUp(self):
        super().setUp()
        self.tar = os.path.join(self.tmp, "mirror_000001.tar")

    def check(self, appr=None, entry_=None, **tar_over):
        make_tar(self.tar, **tar_over)
        return ocp_archive.check_archive([self.tar], small_lock(), entry_ or small_entry(), appr or approved(),
                                         self.tools, self.tools.secret_values())

    def fails(self, code, **kw):
        with self.assertRaises(ocp_archive.OcpError) as cm:
            self.check(**kw)
        self.assertEqual(cm.exception.code, code)
        return str(cm.exception)

    def test_good_archive_passes(self):
        out = self.check()
        self.assertEqual(out["images"], SOURCE_REFS)
        self.assertEqual(out["catalog_digest"], "sha256:" + A_CAT)
        self.assertEqual(out["rebuilt_catalog_digest"], REBUILT)

    def test_missing_blob_fails(self):
        self.fails("ARCHIVE_INCOMPLETE", mapping=[mapping_line(*t) for t in TOP_IMAGES]
                   + [mapping_line(RH, "x/gone", "2" * 64)])

    def test_extra_package_fails(self):
        self.fails("EXTRA_PACKAGE", catalogs={"file-integrity-operator": catalog_json(),
                                              "other-operator": catalog_json("other-operator")})

    def test_missing_package_fails(self):
        self.fails("PACKAGE_MISSING", catalogs={})

    def test_wrong_package_version_fails(self):
        self.fails("PACKAGE_MISSING", catalogs={"file-integrity-operator": catalog_json(version="1.4.0")})

    def test_extra_image_fails(self):
        extra = (RH, "x/extra", "5" * 64)
        self.fails("EXTRA_IMAGE", mapping=[mapping_line(*t) for t in TOP_IMAGES + [extra]],
                   revisions=default_revisions() + [("x/extra", "5" * 64)])

    def test_missing_image_fails(self):
        left = [t for t in TOP_IMAGES if t[1] != UBI_REPO]
        self.fails("IMAGE_MISSING", mapping=[mapping_line(*t) for t in left],
                   revisions=[r for r in default_revisions() if r[0] != UBI_REPO])

    def test_top_image_outside_the_vetted_set_fails(self):
        appr = approved()
        appr["set_top"] = appr["set_top"] - {"sha256:" + A_UBI}
        self.fails("EXTRA_IMAGE", appr=appr)

    def test_child_not_in_set_fails(self):
        msg = self.fails("EXTRA_IMAGE", revisions=default_revisions() + [(UBI_REPO, "7" * 64)])
        self.assertIn("7" * 64, msg)

    def test_a_rebuilt_catalog_on_another_registry_is_not_exempt(self):
        # The exemption is for the catalog's own host and path. The same path on another registry is stray.
        moved = [(ACCESS, CAT_REPO, A_CAT) if t[1] == CAT_REPO else t for t in TOP_IMAGES]
        self.fails("EXTRA_IMAGE", mapping=[mapping_line(*t) for t in moved])

    def test_rebuilt_catalog_revision_allowed(self):
        self.check()
        for h in REBUILT_REVS:
            self.assertNotIn("sha256:" + h, approved()["set_digests"])

    def test_unapproved_digest_fails(self):
        self.tools.absent.add("sha256:" + A_BUNDLE)
        self.fails("NOT_APPROVED")

    def test_registry_fault_is_not_swallowed(self):
        def boom(repo, digest):
            raise NexusError("skopeo inspect failed (exit 1): connection refused")
        self.tools.inspect_raw = boom
        with self.assertRaises(NexusError):
            self.check()

    def test_inspect_bytes_hash_must_match_digest(self):
        self.tools.served["sha256:" + A_UBI] = b"some other manifest"
        self.fails("NOT_APPROVED")

    def test_inspect_asks_the_namespace_repo(self):
        self.check()
        self.assertEqual(sorted(self.tools.inspected),
                         sorted(("%s/%s" % (NS, repo), "sha256:" + h) for _, repo, h in TOP_IMAGES))

    def test_secret_in_log_fails(self):
        for value in (SECRET, TOKEN):
            with self.subTest(value=value[:4]):
                self.fails("SECRET_IN_ARCHIVE", logs={"oc-mirror.log": b"head\nauth: " + value.encode() + b" tail"})

    def test_secret_split_across_reads_is_found(self):
        pad = b"x" * ((1 << 20) - 4)
        self.fails("SECRET_IN_ARCHIVE", logs={"registry.log": pad + SECRET.encode() + b"\n"})

    def test_secret_error_does_not_print_it(self):
        msg = self.fails("SECRET_IN_ARCHIVE", logs={"oc-mirror.log": SECRET.encode()})
        self.assertNotIn(SECRET, msg)

    def test_rebuilt_digest_in_bare_hex_form(self):
        self.assertEqual(self.check(digest=b"0" * 64)["rebuilt_catalog_digest"], REBUILT)

    def test_no_digest_member_is_incomplete(self):
        msg = self.fails("ARCHIVE_INCOMPLETE", digest=None)
        self.assertIn("rebuilt catalog", msg)
        self.assertIn("none", msg)

    def test_unreadable_digest_member_is_incomplete(self):
        for label, data in (("garbage", b"garbage"), ("empty", b""), ("short", b"sha256:abc")):
            with self.subTest(label):
                self.assertIn("rebuilt catalog", self.fails("ARCHIVE_INCOMPLETE", digest=data))

    def test_two_different_rebuilt_digests_are_ambiguous(self):
        other = ("working-dir/operator-catalogs/redhat-operator-index/%s/filtered-catalogs/other/digest" % A_CAT,
                 b"sha256:" + b"7" * 64)
        msg = self.fails("ARCHIVE_INCOMPLETE", more=[other])
        self.assertIn("more than one", msg)

    def test_the_same_rebuilt_digest_twice_is_not_ambiguous(self):
        same = ("working-dir/operator-catalogs/redhat-operator-index/%s/filtered-catalogs/other/digest" % A_CAT,
                REBUILT.encode())
        self.assertEqual(self.check(more=[same])["rebuilt_catalog_digest"], REBUILT)

    def test_archive_codes_map(self):
        two_hosts = [mapping_line(RH, OPER_REPO, A_OPER), mapping_line(ACCESS, OPER_REPO, A_OPER)]
        for label, over in (("NO_IMAGES_IN_ARCHIVE", {"revisions": []}),
                            ("UNMAPPED_REPO", {"mapping": []}),
                            ("AMBIGUOUS_REPO", {"mapping": two_hosts})):
            with self.subTest(label):
                self.fails("ARCHIVE_INCOMPLETE", **over)

    def test_unreadable_tar_is_incomplete(self):
        with open(self.tar, "wb") as f:
            f.write(b"not a tar file" * 100)
        with self.assertRaises(ocp_archive.OcpError) as cm:
            ocp_archive.check_archive([self.tar], small_lock(), small_entry(), approved(), self.tools, [])
        self.assertEqual(cm.exception.code, "ARCHIVE_INCOMPLETE")

    def test_bad_entry_maps_to_bad_lock(self):
        bad = small_entry()
        bad["source"]["operators"]["catalog"] = "not-a-reference"
        self.fails("BAD_LOCK", entry_=bad)

    def test_entry_missing_fields_is_bad_lock_not_keyerror(self):
        def without(path_fn):
            e = small_entry()
            path_fn(e["source"])
            return e
        cases = {
            "package without a version": without(lambda s: s["operators"]["packages"][0].pop("version")),
            "package without a name": without(lambda s: s["operators"]["packages"][0].pop("name")),
            "package that is not a mapping": without(lambda s: s["operators"]["packages"].__setitem__(0, "x")),
            "no catalog": without(lambda s: s["operators"].pop("catalog")),
            "packages not a list": without(lambda s: s["operators"].__setitem__("packages", "x")),
            "no operators": without(lambda s: s.pop("operators")),
            "bad additional image": without(lambda s: s.__setitem__("additional_images", ["nope"])),
            "no source": {"id": "x"},
            "not a mapping": ["x"],
        }
        for label, bad in cases.items():
            with self.subTest(label):
                self.fails("BAD_LOCK", entry_=bad)

    # Ruling S4-T5-omit. The catalog in the archive is oc-mirror's own filtered one, so what it leaves out is
    # invisible to the checks above. With an unnarrowed lock the vetted set must be in the archive.
    def dropped_operator(self):
        """An archive whose rebuilt catalog dropped the operator image: the catalog, mapping and revisions agree."""
        return dict(catalogs={"file-integrity-operator": catalog_json(operator=False)},
                    mapping=[mapping_line(*t) for t in TOP_IMAGES if t[1] != OPER_REPO],
                    revisions=[r for r in default_revisions() if r[0] != OPER_REPO])

    def test_unnarrowed_lock_with_a_vetted_image_missing_fails(self):
        msg = self.fails("IMAGE_MISSING", **self.dropped_operator())
        self.assertIn(A_OPER, msg)

    def test_unnarrowed_lock_with_a_vetted_child_missing_fails(self):
        msg = self.fails("IMAGE_MISSING", revisions=[r for r in default_revisions() if r[1] != OPER_KID])
        self.assertIn(OPER_KID, msg)

    def test_unnarrowed_lock_ignores_the_catalog_repo_revisions(self):
        appr = approved()
        appr["set_top"] = appr["set_top"] | {"sha256:" + "5" * 64}        # a vendor catalog revision
        appr["set_catalog"] = appr["set_catalog"] | {"sha256:" + "5" * 64}
        self.check(appr=appr)

    def test_narrowed_lock_keeps_the_archive_derived_set(self):
        # The entry has a package and an additional image the lock leaves out, so their vetted digests are
        # absent from the archive on purpose.
        wide = small_entry()
        wide["source"]["operators"]["packages"].append({"name": "compliance-operator", "channel": "stable",
                                                        "version": "1.7.0"})
        appr = approved()
        appr["set_top"] = appr["set_top"] | {"sha256:" + "5" * 64}
        self.check(appr=appr, entry_=wide)
        wide_images = small_entry()
        wide_images["source"]["additional_images"].append(
            "registry.access.redhat.com/ubi10/ubi:10.3@sha256:" + "e" * 64)
        self.check(appr=appr, entry_=wide_images)

    def test_the_same_gap_fails_when_the_lock_is_unnarrowed(self):
        appr = approved()
        appr["set_top"] = appr["set_top"] | {"sha256:" + "5" * 64}
        self.fails("IMAGE_MISSING", appr=appr)


class Build(TmpCase):
    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.tmp, "work.partial")
        os.mkdir(self.work)
        self.conf = os.path.join(self.tmp, "home", ".config", "containers", "registries.conf")
        self.ca = os.path.join(self.tmp, "certs.d", HOST, "ca.crt")
        self.env = {"PATH": "/usr/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": "/root",
                    "REGISTRY_HTTP_ADDR": ":5000", "NEXUS_PASSWORD": "n", "RELEASE_BOT_TOKEN": "r",
                    "CI_JOB_TOKEN": "j", "HTTPS_PROXY": "http://p", "HTTP_PROXY": "http://p",
                    "CONTAINERS_REGISTRIES_CONF": "/elsewhere"}
        self.scratch = os.path.join(self.work, ".tmp", "ocp-ocp-operators")
        self.dest = os.path.join(self.work, "ocp", "ocp-operators")

    def build(self, lk=None, appr=None, entry_=None):
        return ocp_archive.build(lk or small_lock(), entry_ or small_entry(), appr or approved(), self.work,
                                 self.tools, conf_path=self.conf, ca_path=self.ca, env=self.env)

    def fails(self, code, **kw):
        with self.assertRaises(ocp_archive.OcpError) as cm:
            self.build(**kw)
        self.assertEqual(cm.exception.code, code)

    def test_bad_entry_is_bad_lock_and_nothing_runs(self):
        def without(fn):
            e = small_entry()
            fn(e["source"])
            return e
        cases = {
            "bad catalog ref": without(lambda s: s["operators"].__setitem__("catalog", "not-a-reference")),
            "package without a channel": without(lambda s: s["operators"]["packages"][0].pop("channel")),
            "package without a version": without(lambda s: s["operators"]["packages"][0].pop("version")),
            "no catalog": without(lambda s: s["operators"].pop("catalog")),
            "bad additional image": without(lambda s: s.__setitem__("additional_images", ["nope"])),
            "no source": {"id": "x"},
            "not a mapping": None,
        }
        for label, bad in cases.items():
            with self.subTest(label):
                with self.assertRaises(ocp_archive.OcpError) as cm:
                    ocp_archive.build(small_lock(), bad, approved(), self.work, self.tools,
                                      conf_path=self.conf, ca_path=self.ca, env=self.env)
                self.assertEqual(cm.exception.code, "BAD_LOCK")
                self.assertEqual(self.tools.calls, [])
                self.assertFalse(os.path.exists(self.conf))
                self.assertFalse(os.path.exists(self.ca))
                self.assertFalse(os.path.exists(self.scratch))

    def test_version_mismatch(self):
        with open(self.tools.release_file, "w") as f:
            f.write("release=4.22.21\ntarball_sha256=%s\n" % PIN)
        self.fails("VERSION_MISMATCH")
        self.assertEqual(self.tools.calls, [])

    def test_tarball_sha256_mismatch_fails(self):
        self.fails("VERSION_MISMATCH", appr=approved(oc_mirror_pin="0" * 64))
        self.assertEqual(self.tools.calls, [])

    def test_unreadable_release_file_fails(self):
        os.remove(self.tools.release_file)
        self.fails("VERSION_MISMATCH")

    def test_dry_run_then_real(self):
        self.build()
        first, second = self.tools.calls
        self.assertEqual((first["dry_run"], second["dry_run"]), (True, False))
        self.assertEqual(first["target"], second["target"])
        self.assertEqual(first["cache"], second["cache"])
        self.assertEqual(first["target"], os.path.join(self.scratch, "out"))
        self.assertEqual(first["authfile"], self.tools.auth)
        self.assertNotIn(self.dest, first["target"])

    def test_isc_has_the_approved_catalog_digest(self):
        self.build()
        self.assertIn("redhat-operator-index@sha256:" + A_CAT, self.tools.calls[0]["isc_text"])
        self.assertNotIn(":v4.22", self.tools.calls[0]["isc_text"])

    def test_registry_env_removed(self):
        self.build()
        for call in self.tools.calls:
            self.assertFalse([k for k in call["env"] if k.startswith("REGISTRY_")])

    def test_secrets_and_proxies_not_in_child_env(self):
        self.build()
        for call in self.tools.calls:
            for name in ("NEXUS_PASSWORD", "RELEASE_BOT_TOKEN", "CI_JOB_TOKEN", "HTTPS_PROXY", "HTTP_PROXY"):
                self.assertNotIn(name, call["env"])

    def test_child_env_allowlist(self):
        self.build()
        allowed = {"PATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "CONTAINERS_REGISTRIES_CONF"}
        for call in self.tools.calls:
            env = call["env"]
            self.assertLessEqual(set(env), allowed)
            self.assertEqual(env["CONTAINERS_REGISTRIES_CONF"], self.conf)
            self.assertEqual(env["PATH"], "/usr/bin")
            for key in ("HOME", "TMPDIR"):
                self.assertTrue(env[key].startswith(self.scratch + os.sep), env[key])

    def test_registries_conf_and_ca_written(self):
        self.build()
        with open(self.conf, "rb") as f:
            conf = tomllib.load(f)
        self.assertEqual([r["prefix"] for r in conf["registry"]], list(ocp_archive.SOURCES))
        self.assertEqual(conf["registry"][0]["mirror"][0]["location"], "%s/%s" % (HOST, NS))
        with open(self.ca) as f:
            self.assertEqual(f.read(), "CERT")

    def test_foreign_source_fails_and_nothing_is_kept(self):
        self.tools.logs[True] = REAL_LOG + FOREIGN_LINE
        self.fails("FOREIGN_SOURCE")
        self.assertEqual([c["dry_run"] for c in self.tools.calls], [True])
        self.assertFalse(os.path.exists(self.dest))

    def test_foreign_source_in_the_real_run_fails(self):
        self.tools.logs[False] = REAL_LOG + FOREIGN_LINE
        self.fails("FOREIGN_SOURCE")
        self.assertFalse(os.path.exists(self.dest))
        self.assertTrue(os.path.isdir(self.scratch))   # left for a person to read

    def test_bad_archive_leaves_the_scratch_and_no_bundle_files(self):
        self.tools.archive_over = {"catalogs": {}}
        self.fails("PACKAGE_MISSING")
        self.assertFalse(os.path.exists(self.dest))
        self.assertTrue(os.path.exists(os.path.join(self.scratch, "out", "mirror_000001.tar")))

    def test_no_tar_written_is_incomplete(self):
        self.tools.mirror = lambda *a, **k: REAL_LOG
        self.fails("ARCHIVE_INCOMPLETE")

    def test_good_build_writes_three_files(self):
        self.build()
        self.assertEqual(sorted(os.listdir(self.dest)), ["images.txt", "isc.yaml", "mirror_000001.tar"])
        with open(os.path.join(self.dest, "images.txt")) as f:
            self.assertEqual(f.read(), "\n".join(SOURCE_REFS) + "\n")
        with open(os.path.join(self.dest, "isc.yaml")) as f:
            self.assertIn("redhat-operator-index@sha256:" + A_CAT, f.read())
        self.assertFalse(os.path.exists(self.scratch))

    def test_working_dir_not_in_bundle(self):
        self.build()
        for root, dirs, files in os.walk(self.work):
            self.assertNotIn("working-dir", dirs + files, root)

    def test_return_dict_fields(self):
        out = self.build()
        self.assertEqual(set(out), {"catalog", "namespace", "catalog_digest", "rebuilt_catalog_digest",
                                    "image_count", "records", "tools", "archives"})
        self.assertEqual(out["catalog"], "ocp-operators")
        self.assertEqual(out["namespace"], NS)
        self.assertTrue(out["namespace"].endswith("-r1"))
        self.assertEqual((out["catalog_digest"], out["rebuilt_catalog_digest"]), ("sha256:" + A_CAT, REBUILT))
        self.assertEqual(out["image_count"], len(SOURCE_REFS))
        self.assertEqual(out["records"], ["vetting/%s.json" % ARCH1, "vetting/%s.json" % ARCH2])
        self.assertEqual(out["tools"], {"oc_mirror": RELEASE})
        (row,) = out["archives"]
        with open(os.path.join(self.dest, "mirror_000001.tar"), "rb") as f:
            data = f.read()
        self.assertEqual(row, {"bundle_path": "ocp/ocp-operators/mirror_000001.tar", "sha256": _sha(data),
                               "size": len(data)})

    def test_return_validates_as_ocp_block(self):
        """What bundle_manifest takes from S4: the archive rows become files, the rest is the ocp block."""
        out = self.build()
        lk = {"schema_version": 1, "system": "target-a", "manifest_sha256": "b" * 64, "catalog_commit": "c" * 40,
              "approved_index_commit": "d" * 40,
              "entries": [dict(small_lock(), mode="pinned", pinned="sha256:" + "7" * 64, state="current")]}
        files = [dict(row, catalog=out["catalog"]) for row in out["archives"]]
        info = {k: v for k, v in out.items() if k not in ("archives", "catalog", "tools")}
        doc = bundle_manifest.build(
            {"name": "target-a-2026.12-1", "target": "target-a", "created": "2026-12-05T03:04:05Z",
             "lock_commit": "a" * 40}, lk, files, [],
            dict(out["tools"], createrepo_c="1.1.2", dnf="4.20.0", skopeo="1.18.1"), ocp={out["catalog"]: info})
        bundle_manifest.validate(doc)

    def test_catalog_id_must_be_a_plain_name(self):
        for bad in ("../x", "a/b", "", ".."):
            with self.subTest(bad):
                self.fails("BAD_LOCK", lk=dict(small_lock(), catalog=bad))
        self.assertEqual(self.tools.calls, [])


class FakeRegistry:
    auth = "/run/skopeo/auth.json"
    certs = "/run/skopeo/certs"
    _secret = SECRET
    _token = TOKEN

    def inspect_raw(self, repo, digest):
        return b"m:%s:%s" % (repo.encode(), digest.encode())


class ToolsClass(unittest.TestCase):
    def tools(self, run):
        return ocp_archive.Tools(FakeRegistry(), run=run, release_file="/nowhere")

    def test_mirror_runs_oc_mirror_with_the_job_settings(self):
        seen = {}

        def run(argv, **kw):
            seen.update(argv=argv, **kw)
            return subprocess.CompletedProcess(argv, 0, stdout=b"log text")
        out = self.tools(run).mirror("/i.yaml", "/a.json", "/cache", "/out", {"PATH": "/p"}, dry_run=True)
        self.assertEqual(out, b"log text")
        self.assertEqual(seen["argv"], ocp_copied.mirror_argv("/i.yaml", "/a.json", "/cache", "/out", True))
        self.assertNotIn("--secure-policy", seen["argv"])
        self.assertEqual(seen["env"], {"PATH": "/p"})
        self.assertEqual(seen["timeout"], ocp_archive.MIRROR_TIMEOUT)
        self.assertEqual(ocp_archive.MIRROR_TIMEOUT, 1800)

    def test_failed_run_is_redacted(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 3, stdout=("auth %s and %s failed" % (SECRET, TOKEN)).encode())
        with self.assertRaises(ocp_archive.OcpError) as cm:
            self.tools(run).mirror("/i", "/a", "/c", "/o", {}, dry_run=False)
        self.assertEqual(cm.exception.code, "ARCHIVE_INCOMPLETE")
        self.assertIn("exited 3", str(cm.exception))
        self.assertNotIn(SECRET, str(cm.exception))
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_timeout_and_missing_binary_fail(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1800)

        def missing(argv, **kw):
            raise FileNotFoundError("oc-mirror")
        for run in (slow, missing):
            with self.subTest(run.__name__), self.assertRaises(ocp_archive.OcpError) as cm:
                self.tools(run).mirror("/i", "/a", "/c", "/o", {}, dry_run=False)
            self.assertEqual(cm.exception.code, "ARCHIVE_INCOMPLETE")

    def test_registry_parts_come_from_the_registry(self):
        t = self.tools(None)
        self.assertEqual(t.auth, "/run/skopeo/auth.json")
        self.assertEqual(t.ca_file, "/run/skopeo/certs/ca.crt")
        self.assertEqual(t.secret_values(), [SECRET, TOKEN])
        self.assertEqual(t.inspect_raw("r", "sha256:x"), b"m:r:sha256:x")

    def test_no_cert_dir_means_no_ca_file(self):
        reg = FakeRegistry()
        reg.certs = None
        self.assertIsNone(ocp_archive.Tools(reg).ca_file)

    def test_binary_version_is_the_git_version(self):
        out = b'version.Info{Major:"", GitVersion:"4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9", GitCommit:"x"}'

        def run(argv, **kw):
            self.assertEqual(argv, ["oc-mirror", "--v2", "version"])
            return subprocess.CompletedProcess(argv, 0, stdout=out)
        self.assertEqual(self.tools(run).binary_version(), "4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9")

    def test_binary_version_unknown_is_none(self):
        self.assertIsNone(self.tools(lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout=b"")).binary_version())


if __name__ == "__main__":
    unittest.main()
