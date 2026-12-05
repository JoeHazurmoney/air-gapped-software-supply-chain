"""Tests for bin/acquire_ocp.py (story P1-F2-S6).

    python3 -m unittest discover -s tests -v       # in the acquire project

A fake oc-mirror writes small real tars (empty members, named as in a real
archive; see the spike's tar listing), so archive_images reads real files.
The record is also checked against catalog/schema/acquisition-record.schema.json
when that file and jsonschema are present.
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import acquire_ocp as ao  # noqa: E402
import ledger  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None

COMMIT = "0123456789abcdef0123456789abcdef01234567"
INDEX_PIN = "sha256:8d13b90897ba159bd11758e551b5ba584a709d25c801b2f3d031dc2915945245"  # a fixture, not the catalog pin (candidates.yaml)
UBI_PIN = "sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753"
CATALOG_REF = "registry.redhat.io/redhat/redhat-operator-index:v4.22@" + INDEX_PIN
UBI_REF = "registry.access.redhat.com/ubi10/ubi-minimal:10.3-1795196920@" + UBI_PIN
GIT_VERSION = "4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9-7860a5e"
FAKE_CRED = b'{"auths":{"registry.redhat.io":{"auth":"ZmFrZS1jcmVkLXNlY3JldA=="}}}'
CRED_MARK = b"ZmFrZS1jcmVkLXNlY3JldA"
SOURCE_OF = {   # repo -> source registry, as the spike's mapping.txt has it
    "compliance/openshift-file-integrity-rhel8-operator": "registry.redhat.io",
    "compliance/openshift-file-integrity-operator-bundle": "registry.redhat.io",
    "redhat/redhat-operator-index": "registry.redhat.io",
    "ubi10/ubi-minimal": "registry.access.redhat.com",
}
REVISIONS = {   # repo -> image digests in the spike's archive (30)
    "compliance/openshift-file-integrity-rhel8-operator": [
        "0c7dc211b2a8c47feba627e330a7dfb446110d31fc660cb95a68845469c12918",
        "2fe717888d8e7cedfdecb8b0c6c9a52a114d5c886295259f8b1cb7da96cfe28a",
        "772bf8622df5827eedc857f0b8dd75f0ce886f0580a128eafa1e13fae862b0c3",
        "78c550a290beb65d30bc966c167b1d1a55d8768b71d02c097b2737a444ef5b7f",
        "b7f4b1b45d273f8f2c2459eb6d88914329e41219d05d90be2223fc7758e88fd0",
        "bea52256693876815469205302279829c14661d5b910912a0320a774492e3480",
        "f3ecec7c27fd302702105b0b1a8865a8dfe72e5ed3101ae3bb8767f8025edc94",
        "ffbe68cc2b7266123019f1f68341908d40ad78a9a941e168b78d3933083ade1e",
    ],
    "redhat/redhat-operator-index": [
        "0dd3350402c941957ef54bf71019d2d680c653aea14a11752592ac95bc6f96a6",
        "27e77dba1bec9a750dfe859fe7a7719a0959abce367d0bb9a38cc8f46d9e28de",
        "34cffba60314b39e91fcb3e322b2c513baf8751fab3d385f4830e517af819d42",
        "6825251dd559038f1a99fc9bd6d721858953260775b9cda6536288776e7130a9",
        "83a413fe9d51cdcd1a25eba670d6343530bc75b52028be64278b1b37c380ad9a",
        "8d13b90897ba159bd11758e551b5ba584a709d25c801b2f3d031dc2915945245",
        "ac76576bcb4377d0459504bb0d1cda3c03b1b6e287f383ca5ba3eb086ca4ef6c",
        "aee41003ebb55bbda6d5d6fad604694d60055f38ada3aa66eaadbfe9fd00028f",
        "f046a1400c3c9ae00567f4acc3c5f8d6fa963d0ac94242b866313dc7f03462ce",
        "fc6d70f311211448543501de841cecbe04f90af05abc7504dee41c3797adb573",
    ],
    "compliance/openshift-file-integrity-operator-bundle": [
        "80794728ecac034b44b355230f65150adfcb8ef48c7c8aacb1392b397f2324fc",
        "bafc11174a80529da7f954f1636d3b3f83e4de63c445210293b20eee04527a3b",
    ],
    "ubi10/ubi-minimal": [
        "008056236e06447e509d72825ab9b707a971219009edebce9e60e6827d44dcef",
        "13cf8c59cc6092804523c5ceaa94f90ffc9bbccbeff32e5dea808f41f73c5e72",
        "280f36bbb4e9f7ccc8983f29907564222fc539402807c3cc7884bd7a2023358e",
        "56fb57853fbe19cfe015b71f371dfacc11849db19c7340139b25f02c4649b113",
        "59e19ef3b184a90f4172cec012512072ac89d2f5fa572787075af7f00cfaaa2f",
        "6eea5ad39145c4a6d8696e50dd345b4480f50e0d939bcf866267f6f7d13f8404",
        "b67b1dd991b55502e2f98a7a24d9e251c7587c9993f2af6433fb701ccdb9bcf6",
        "bdcc402ca45c83a59703135b5684371eac99630657411de2a240c0d1d5982f9c",
        "d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753",
        "e9a583cd72c1a0693b3dab16526380126e7d8cb7c0a30630e7983263acafdcea",
    ],
}


def entry(**src):
    e = {"id": "ocp-operators", "description": "x", "ecosystem": "ocp", "license": "Commercial",
         "source": {"oc_mirror_version": "4.22.22",
                    "operators": {"catalog": CATALOG_REF,
                                  "packages": [{"name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"}]},
                    "additional_images": [UBI_REF]},
         "verification": {"method": "digest"}}
    e["source"].update(src)
    return e


def mapping_text(repos):
    return "".join(f"docker://{SOURCE_OF[r]}/{r}@sha256:{h}=docker://127.0.0.1:55000/{r}:sha256-{h}\n"
                   for r, hs in REVISIONS.items() if r in repos for h in hs)


BUNDLE = "registry.redhat.io/compliance/openshift-file-integrity-operator-bundle@sha256:" +     "bafc11174a80529da7f954f1636d3b3f83e4de63c445210293b20eee04527a3b"
CATALOG_MEMBER = ("working-dir/operator-catalogs/redhat-operator-index/" + INDEX_PIN[7:] +
                  "/filtered-catalogs/b10cb873d1219f5646eff828a1430bb9/catalog-config/"
                  "file-integrity-operator/catalog.json")


def catalog_json(version="1.5.0", image=BUNDLE, package="file-integrity-operator"):
    """A file-based catalog: a stream of JSON objects (not one document), as opm writes it."""
    objs = [{"defaultChannel": "stable", "name": package, "schema": "olm.package"},
            {"entries": [{"name": f"{package}.v{version}"}], "name": "stable", "package": package, "schema": "olm.channel"},
            {"image": image, "name": f"{package}.v{version}", "package": package,
             "properties": [{"type": "olm.gvk", "value": {"group": "x", "kind": "Y", "version": "v1"}},
                            {"type": "olm.package", "value": {"packageName": package, "version": version}}],
             "schema": "olm.bundle"}]
    return "".join(json.dumps(o, indent=2) + "\n" for o in objs).encode()


def make_tar(path, revisions, mapping=None, extra=(), files=None):
    """A tar of empty revision links (and mapping.txt when given), named as in oc-mirror's archive."""
    with tarfile.open(path, "w") as tf:
        for repo, hexes in revisions.items():
            for h in hexes:
                tf.addfile(tarfile.TarInfo(f"docker/registry/v2/repositories/{repo}/_manifests/revisions/sha256/{h}/link"))
        for name in extra:
            tf.addfile(tarfile.TarInfo(name))
        for name, data in (files or {}).items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        if mapping is not None:
            data = mapping.encode()
            ti = tarfile.TarInfo(ao.MAPPING_NAME)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))


class FakeTools:
    """oc-mirror: records every call and its environment, writes small real tars."""

    def __init__(self, tars=("mirror_000001.tar", "mirror_000002.tar"), fail=None):
        self.tars, self.fail = tars, fail
        self.versions, self.mirrors, self.dryruns = [], [], []   # [env], [(argv, env, isc text)] x2
        self.order = []
        self.extra_mapping = ""
        self.script = []   # one item per call, dry runs too: None to succeed, or oc-mirror's output tail to fail with
        self.starts = []   # what the folders held when each call began
        self.catalog_bytes = catalog_json()   # None: the filtered catalog file is left out of the archive

    def oc_mirror_version(self, env):
        self.versions.append(dict(env))
        return GIT_VERSION

    def mirror(self, isc, authfile, cache, target, env, dry_run=False):
        with open(isc, encoding="utf-8") as f:
            rec = (ao.mirror_argv(isc, authfile, cache, target, dry_run), dict(env), f.read())
        (self.dryruns if dry_run else self.mirrors).append(rec)
        self.order.append("dry-run" if dry_run else "mirror")
        mapping = os.path.join(target, "working-dir", "dry-run", "mapping.txt")
        self.starts.append({"tars": sorted(n for n in os.listdir(target) if n.startswith("mirror_")),
                            "history": os.path.exists(os.path.join(target, "working-dir", ".history")),
                            "mapping": os.path.exists(mapping),
                            "cache": os.path.exists(os.path.join(cache, "blob"))})
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, "blob"), "wb") as f:
            f.write(b"cache")
        tail = self.script.pop(0) if self.script else None
        if tail and dry_run:
            raise ao.AcquireError("MIRROR_FAILED", f"oc-mirror exited 4: {tail}")
        if tail:   # a real run that dies part-way leaves a partial archive and a history file
            os.makedirs(os.path.join(target, "working-dir", ".history"), exist_ok=True)
            with open(os.path.join(target, "working-dir", ".history", "h"), "w") as f:
                f.write("partial")
            with open(os.path.join(target, "mirror_000007.tar"), "wb") as f:
                f.write(b"partial")
            raise ao.AcquireError("MIRROR_FAILED", f"oc-mirror exited 4: {tail}")
        if dry_run:   # like oc-mirror: only a dry run writes the mapping
            os.makedirs(os.path.dirname(mapping))
            with open(mapping, "w") as f:
                f.write(mapping_text(set(REVISIONS)) + self.extra_mapping)
            return
        with open(os.path.join(target, "working-dir", "auth.json"), "wb") as f:
            f.write(FAKE_CRED)
        if self.fail:
            raise ao.AcquireError("MIRROR_FAILED", self.fail)
        have_mapping = os.path.exists(mapping)   # the archive carries it only if the dry run ran first
        text = None
        if have_mapping:
            with open(mapping) as f:
                text = f.read()
        repos = list(REVISIONS)
        for i, name in enumerate(self.tars):
            mine = {r: REVISIONS[r] for k, r in enumerate(repos) if k % len(self.tars) == i}
            files = {CATALOG_MEMBER: self.catalog_bytes} if i == 0 and self.catalog_bytes is not None else None
            make_tar(os.path.join(target, name), mine, text if i == 0 else None, files=files)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.work = os.path.join(self.root, "work")
        self.drop = os.path.join(self.root, "drop")
        self.records = os.path.join(self.root, "records")
        self.authfile = os.path.join(self.root, "auth.json")
        with open(self.authfile, "wb") as f:
            f.write(FAKE_CRED)
        self.release_file = os.path.join(self.root, "release")
        self.set_release("4.22.22")
        self.tools = FakeTools()
        self.sleeps = []   # the waits the job asked for; nothing really sleeps

    def set_release(self, rel):
        with open(self.release_file, "w") as f:
            f.write(f"release={rel}\ntarball_sha256={'ab' * 32}\n")

    def catalog(self, *entries):
        d = os.path.join(self.root, "entries")
        os.makedirs(d, exist_ok=True)
        client = {"id": "oc-mirror-client", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": "ab" * 32}}
        with open(os.path.join(d, "oc-mirror-client.yaml"), "w") as f:
            yaml.safe_dump(client, f)
        for e in entries:
            with open(os.path.join(d, e["id"] + ".yaml"), "w") as f:
                yaml.safe_dump(e, f)
        return d

    def run_main(self, cat, *extra, env=None, tools=None):
        out = io.StringIO()
        argv = ["--catalog", cat, "--catalog-commit", COMMIT, "--records", self.records, "--work", self.work,
                "--drop", self.drop, "--authfile", self.authfile, "--release-file", self.release_file, *extra]
        with contextlib.redirect_stdout(out):
            rc = ao.main(argv, tools=tools or self.tools, env={} if env is None else env, sleep=self.sleeps.append)
        return rc, out.getvalue()

    def drop_files(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.drop).replace(os.sep, "/")
                      for d, _, fs in os.walk(self.drop) for f in fs)


class IscTests(unittest.TestCase):
    def test_build_isc_operators(self):
        self.assertEqual(ao.build_isc(entry()), {
            "apiVersion": "mirror.openshift.io/v2alpha1", "kind": "ImageSetConfiguration",
            "mirror": {
                "operators": [{"catalog": "registry.redhat.io/redhat/redhat-operator-index@" + INDEX_PIN,
                               "packages": [{"name": "file-integrity-operator",
                                             "channels": [{"name": "stable", "minVersion": "1.5.0", "maxVersion": "1.5.0"}]}]}],
                "additionalImages": [{"name": "registry.access.redhat.com/ubi10/ubi-minimal@" + UBI_PIN}]}})

    def test_build_isc_strips_leading_v(self):
        e = entry()
        e["source"]["operators"]["packages"][0]["version"] = "v1.5.0"
        ch = ao.build_isc(e)["mirror"]["operators"][0]["packages"][0]["channels"][0]
        self.assertEqual((ch["minVersion"], ch["maxVersion"]), ("1.5.0", "1.5.0"))

    def test_build_isc_release(self):
        isc = ao.build_isc(entry(release={"channel": "stable-4.22", "version": "4.22.22"}))
        self.assertEqual(isc["mirror"]["platform"]["channels"],
                         [{"name": "stable-4.22", "minVersion": "4.22.22", "maxVersion": "4.22.22"}])


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def tar(self, name="mirror_000001.tar"):
        return os.path.join(self.tmp.name, name)

    def test_archive_images_from_listing(self):
        p = self.tar()
        make_tar(p, REVISIONS, mapping_text(set(REVISIONS)), extra=["docker/registry/v2/blobs/sha256/aa/aabb/data"])
        got = ao.archive_images([p])
        self.assertEqual(len(got), 30)
        self.assertEqual(got, sorted(got, key=lambda i: i["image"]))
        self.assertIn({"image": "registry.access.redhat.com/ubi10/ubi-minimal@" + UBI_PIN, "digest": UBI_PIN}, got)
        ffbe = "sha256:ffbe68cc2b7266123019f1f68341908d40ad78a9a941e168b78d3933083ade1e"
        self.assertIn({"image": "registry.redhat.io/compliance/openshift-file-integrity-rhel8-operator@" + ffbe,
                       "digest": ffbe}, got)

    def test_archive_images_over_several_tars(self):
        a, b = self.tar("mirror_000001.tar"), self.tar("mirror_000002.tar")
        make_tar(a, {"ubi10/ubi-minimal": REVISIONS["ubi10/ubi-minimal"]}, mapping_text(set(REVISIONS)))
        make_tar(b, {"redhat/redhat-operator-index": REVISIONS["redhat/redhat-operator-index"]})
        self.assertEqual(len(ao.archive_images([a, b])), 20)

    def test_ambiguous_repo(self):
        p = self.tar()
        other = "docker://quay.io/ubi10/ubi-minimal@sha256:" + "ee" * 32 + "=docker://127.0.0.1:55000/ubi10/ubi-minimal:x\n"
        make_tar(p, REVISIONS, mapping_text(set(REVISIONS)) + other)
        with self.assertRaises(ao.AcquireError) as cm:
            ao.archive_images([p])
        self.assertEqual(cm.exception.code, "AMBIGUOUS_REPO")

    def test_unmapped_repo(self):
        p = self.tar()
        make_tar(p, REVISIONS, mapping_text({"ubi10/ubi-minimal"}))
        with self.assertRaises(ao.AcquireError) as cm:
            ao.archive_images([p])
        self.assertEqual(cm.exception.code, "UNMAPPED_REPO")

    def test_no_images(self):
        p = self.tar()
        make_tar(p, {}, mapping_text(set(REVISIONS)))
        with self.assertRaises(ao.AcquireError) as cm:
            ao.archive_images([p])
        self.assertEqual(cm.exception.code, "NO_IMAGES_IN_ARCHIVE")

    def test_installed_release(self):
        p = self.tar("release")
        with open(p, "w") as f:
            f.write("release=4.22.22\ntarball_sha256=" + "ab" * 32 + "\n")
        self.assertEqual(ao.installed_release(p), {"release": "4.22.22", "tarball_sha256": "ab" * 32})

    def test_installed_release_bad(self):
        for content in (None, "release=4.22\n", "junk"):
            p = self.tar("bad")
            if content is not None:
                with open(p, "w") as f:
                    f.write(content)
            with self.assertRaises(ao.AcquireError) as cm:
                ao.installed_release(p)
            self.assertEqual(cm.exception.code, "VERSION_MISMATCH")


class JobTests(Base):
    def test_version_mismatch_stops_before_mirror(self):
        self.set_release("4.22.21")
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR VERSION_MISMATCH", out)
        self.assertEqual(self.tools.mirrors + self.tools.dryruns, [])
        self.assertEqual(self.drop_files(), [])

    def test_tarball_pin_mismatch_stops_before_mirror(self):
        d = self.catalog(entry())
        with open(os.path.join(d, "oc-mirror-client.yaml"), "w") as f:
            yaml.safe_dump({"id": "oc-mirror-client", "verification": {"method": "sha256", "sha256": "cd" * 32}}, f)
        rc, out = self.run_main(d)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR VERSION_MISMATCH", out)
        self.assertIn("tarball", out)
        self.assertEqual(self.tools.mirrors + self.tools.dryruns, [])

    def test_tarball_pin_missing_stops_before_mirror(self):
        d = self.catalog(entry())
        os.remove(os.path.join(d, "oc-mirror-client.yaml"))
        rc, out = self.run_main(d)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR VERSION_MISMATCH", out)
        self.assertEqual(self.tools.mirrors + self.tools.dryruns, [])

    def test_package_present_passes(self):
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 0, out)

    def test_package_version_with_v_prefix_matches(self):
        e = entry()
        e["source"]["operators"]["packages"][0]["version"] = "v1.5.0"
        rc, out = self.run_main(self.catalog(e))
        self.assertEqual(rc, 0, out)

    def assert_package_missing(self, rc, out):
        self.assertEqual(rc, 1)
        self.assertIn("ERROR PACKAGE_MISSING ocp-operators", out)
        self.assertEqual(self.drop_files(), [])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_package_bundle_absent(self):
        self.tools.catalog_bytes = catalog_json(version="1.4.0")   # a bundle, but not the pinned version
        self.assert_package_missing(*self.run_main(self.catalog(entry())))

    def test_package_catalog_file_absent(self):
        self.tools.catalog_bytes = None
        self.assert_package_missing(*self.run_main(self.catalog(entry())))

    def test_package_bundle_image_not_in_archive(self):
        self.tools.catalog_bytes = catalog_json(image="registry.redhat.io/compliance/x-bundle@sha256:" + "ee" * 32)
        self.assert_package_missing(*self.run_main(self.catalog(entry())))

    def test_package_catalog_not_json(self):
        self.tools.catalog_bytes = b"{ not json"
        self.assert_package_missing(*self.run_main(self.catalog(entry())))

    def test_release_only_refused(self):
        e = entry(release={"channel": "stable-4.22", "version": "4.22.22"})
        del e["source"]["operators"], e["source"]["additional_images"]
        rc, out = self.run_main(self.catalog(e))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR RELEASE_NOT_SUPPORTED", out)
        self.assertEqual(self.tools.mirrors, [])

    def test_no_entries(self):
        rc, out = self.run_main(self.catalog(entry()), "--only", "nothing-like-this")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)

    def test_bad_entry(self):
        e = entry()
        e["source"]["operators"]["catalog"] = "registry.redhat.io/redhat/redhat-operator-index:v4.22"
        rc, out = self.run_main(self.catalog(e))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_ENTRY", out)
        self.assertEqual(self.tools.mirrors, [])

    def test_no_archive(self):
        self.tools = FakeTools(tars=())
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ARCHIVE", out)
        self.assertEqual(self.drop_files(), [])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_mirror_failed(self):
        self.tools = FakeTools(fail="boom")
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR MIRROR_FAILED", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "cache")))

    def test_only_tars_move(self):
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.drop_files(), ["content/ocp/ocp-operators/mirror_000001.tar",
                                             "content/ocp/ocp-operators/mirror_000002.tar",
                                             "records/ocp/ocp-operators.json"])
        for d, _, fs in os.walk(self.drop):
            for f in fs:
                with open(os.path.join(d, f), "rb") as fh:
                    self.assertNotIn(CRED_MARK, fh.read())
        self.assertTrue(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_record(self):
        rc, out = self.run_main(self.catalog(entry()), env={"CI_JOB_ID": "7"})
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.records, "ocp-operators.json")) as f:
            rec = json.load(f)
        tars = [os.path.join(self.drop, "content", "ocp", "ocp-operators", n)
                for n in ("mirror_000001.tar", "mirror_000002.tar")]
        self.assertEqual(rec["schema_version"], 1)
        self.assertEqual(rec["ecosystem"], "ocp")
        self.assertEqual(rec["drop_path"], "content/ocp/ocp-operators")
        self.assertEqual(rec["digest"], INDEX_PIN)
        self.assertEqual(rec["source_url"], "docker://registry.redhat.io/redhat/redhat-operator-index@" + INDEX_PIN)
        self.assertEqual(rec["catalog_ref"], CATALOG_REF)
        self.assertEqual(rec["catalog_commit"], COMMIT)
        self.assertEqual(rec["job"], {"job_id": 7})
        self.assertEqual(rec["verification"], {"method": "digest", "result": "unsigned-digest-pinned"})
        self.assertEqual(rec["tool"], {"name": "oc-mirror", "version": f"4.22.22 ({GIT_VERSION})"})
        self.assertEqual(rec["size_bytes"], sum(os.path.getsize(t) for t in tars))
        self.assertEqual(rec["content"], ao.archive_images(tars))
        self.assertEqual(rec["archives"], [
            {"name": os.path.basename(t), "sha256": hashlib.sha256(open(t, "rb").read()).hexdigest(),
             "size_bytes": os.path.getsize(t)} for t in tars])
        if jsonschema is not None and os.path.exists(SCHEMA):
            with open(SCHEMA) as f:
                self.assertEqual(list(jsonschema.Draft202012Validator(json.load(f)).iter_errors(rec)), [])

    @unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
    def test_schema_option_validates(self):
        rc, out = self.run_main(self.catalog(entry()), "--schema", SCHEMA)
        self.assertEqual(rc, 0, out)

    def test_authfile_and_cache_args(self):
        self.run_main(self.catalog(entry()))
        argv = self.tools.mirrors[0][0]
        self.assertEqual(argv[:2], ["oc-mirror", "--v2"])
        self.assertEqual(argv[argv.index("--authfile") + 1], self.authfile)
        cache = argv[argv.index("--cache-dir") + 1]
        self.assertTrue(cache.startswith(self.work + os.sep))
        self.assertNotIn(CRED_MARK.decode(), " ".join(argv))
        target = argv[-1][len("file://"):]
        self.assertFalse(argv[argv.index("-c") + 1].startswith(target + os.sep))   # the ISC is outside what moves

    def test_isc_logged(self):
        rc, out = self.run_main(self.catalog(entry()))
        self.assertIn("ImageSetConfiguration", out)
        self.assertIn("file-integrity-operator", out)
        self.assertEqual(yaml.safe_load(self.tools.mirrors[0][2]), ao.build_isc(entry()))

    def test_dry_run_first_then_mirror_same_target(self):
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.tools.order, ["dry-run", "mirror"])
        dry, real = self.tools.dryruns[0][0], self.tools.mirrors[0][0]
        self.assertIn("--dry-run", dry)
        self.assertNotIn("--dry-run", real)
        self.assertEqual([a for a in dry if a != "--dry-run"], real)
        with open(os.path.join(self.drop, "records", "ocp", "ocp-operators.json")) as f:
            self.assertEqual(len(json.load(f)["content"]), 30)

    def test_image_missing(self):
        self.tools.extra_mapping = ("docker://registry.redhat.io/redhat/redhat-operator-index@sha256:" + "ee" * 32
                                    + "=docker://127.0.0.1:55000/redhat/redhat-operator-index:sha256-" + "ee" * 32 + "\n")
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR IMAGE_MISSING ocp-operators", out)
        self.assertEqual(self.drop_files(), [])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_drop_failed_midway_leaves_nothing(self):
        real, calls = ao.shutil.move, []

        def flaky(src, dst):
            calls.append(src)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(src, dst)
        ao.shutil.move = flaky
        self.addCleanup(setattr, ao.shutil, "move", real)
        other = entry()
        other["id"] = "ocp-other"
        rc, out = self.run_main(self.catalog(entry(), other))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR DROP_FAILED ocp-operators", out)
        self.assertIn("OK ocp-other", out)   # the run goes on
        self.assertEqual([f for f in self.drop_files() if "ocp-operators" in f], [])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))
        self.assertFalse(os.path.exists(os.path.join(self.drop, "content", "ocp", "ocp-operators")))

    def test_existing_destination_refused(self):
        stale = os.path.join(self.drop, "content", "ocp", "ocp-operators", "mirror_000009.tar")
        os.makedirs(os.path.dirname(stale))
        open(stale, "w").close()
        rc, out = self.run_main(self.catalog(entry()))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR DROP_FAILED ocp-operators", out)
        self.assertEqual(self.drop_files(), ["content/ocp/ocp-operators/mirror_000009.tar"])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_cache_removed(self):
        self.run_main(self.catalog(entry()))
        self.assertFalse(os.path.exists(os.path.join(self.work, "cache")))
        self.tools = FakeTools(fail="boom")
        self.run_main(self.catalog(entry()))
        self.assertFalse(os.path.exists(os.path.join(self.work, "cache")))

    def test_no_registry_variables_reach_oc_mirror(self):
        env = {"REGISTRY_AUTH_FILE": "/x", "REGISTRY_STORAGE": "y", "PATH": "/usr/bin", "CI_JOB_ID": "7"}
        rc, out = self.run_main(self.catalog(entry()), env=env)
        self.assertEqual(rc, 0, out)
        seen = self.tools.versions + [m[1] for m in self.tools.dryruns + self.tools.mirrors]
        self.assertEqual(len(seen), 3)
        for e in seen:
            self.assertEqual([k for k in e if k.startswith("REGISTRY_")], [])
            self.assertEqual(e["PATH"], "/usr/bin")

class RetryTests(Base):
    """A dropped network read is retried inside the job (#127). Nothing else is."""
    NET = "writing blob: unexpected EOF (cdn01.quay.io)"

    def run_one(self, script, **kw):
        self.tools.script = list(script)
        return self.run_main(self.catalog(entry()), **kw)

    def retry_lines(self, out):
        return [line for line in out.splitlines() if line.startswith("RETRY")]

    def test_one_network_error_then_success(self):
        rc, out = self.run_one([None, self.NET])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.tools.order, ["dry-run", "mirror", "mirror"])
        self.assertEqual(len(self.retry_lines(out)), 1)
        self.assertEqual(self.sleeps, [60])
        self.assertIn("content/ocp/ocp-operators/mirror_000001.tar", self.drop_files())

    def test_retry_line_has_attempt_wait_and_pattern(self):
        rc, out = self.run_one([None, self.NET])
        line = self.retry_lines(out)[0]
        for part in ("ocp-operators", "attempt 1 of 3", "60 s", "unexpected EOF"):
            self.assertIn(part, line)

    def test_network_error_on_every_attempt(self):
        rc, out = self.run_one([None, self.NET, self.NET, self.NET])
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.tools.mirrors), 3)
        self.assertEqual(len(self.retry_lines(out)), 2)
        self.assertIn("ERROR MIRROR_FAILED ocp-operators", out)
        self.assertIn("3 attempts", out)
        self.assertEqual(self.drop_files(), [])
        self.assertFalse(os.path.exists(os.path.join(self.records, "ocp-operators.json")))

    def test_waits_are_60_then_180(self):
        self.assertEqual((ao.MIRROR_ATTEMPTS, ao.MIRROR_WAITS), (3, (60, 180)))
        self.run_one([None, self.NET, self.NET, self.NET])
        self.assertEqual(self.sleeps, [60, 180])

    def test_other_failure_is_not_retried(self):
        rc, out = self.run_one([None, "unauthorized: authentication required"])
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.tools.mirrors), 1)
        self.assertEqual(self.retry_lines(out), [])
        self.assertEqual(self.sleeps, [])
        self.assertIn("ERROR MIRROR_FAILED", out)
        self.assertNotIn("attempts", out)

    def test_dry_run_retries_too(self):
        rc, out = self.run_one([self.NET])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.tools.order, ["dry-run", "dry-run", "mirror"])
        self.assertEqual(self.sleeps, [60])
        self.assertIn("dry run", self.retry_lines(out)[0])

    def test_dry_run_gives_up_after_3(self):
        rc, out = self.run_one([self.NET] * 3)
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.tools.dryruns), 3)
        self.assertEqual(self.tools.mirrors, [])
        self.assertIn("3 attempts", out)

    def test_each_call_has_its_own_attempts(self):
        rc, out = self.run_one([self.NET, self.NET, None, self.NET, self.NET])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.sleeps, [60, 180, 60, 180])

    def test_listed_patterns_retry_and_others_do_not(self):
        for text in ("read tcp 10.0.0.1:5->1.2.3.4:443: read: connection reset by peer",
                     "dial tcp 1.2.3.4:443: i/o timeout", "net/http: TLS handshake timeout",
                     "received unexpected HTTP status: 502 Bad Gateway",
                     "received unexpected HTTP status: 503 Service Unavailable",
                     "received unexpected HTTP status: 504 Gateway Timeout", "Unexpected EOF"):
            self.assertTrue(ao.network_error(text), text)
        for text in ("unauthorized: authentication required", "manifest unknown", "no space left on device",
                     "received unexpected HTTP status: 500 Internal Server Error", ""):
            self.assertIsNone(ao.network_error(text), text)

    def test_retry_line_holds_no_secret(self):
        token = "tok-0123456789-secret"
        env = {"RH_PULL_SECRET_B64": token, "INTAKE_TOKEN": token}
        rc, out = self.run_one([None, self.NET, self.NET, self.NET], env=env)
        self.assertGreater(len(self.retry_lines(out)), 0)
        for secret in (token, CRED_MARK.decode(), self.authfile):
            self.assertNotIn(secret, out)

    def test_rerun_clears_the_attempt_output_but_keeps_cache_and_mapping(self):
        rc, out = self.run_one([None, self.NET])
        self.assertEqual(rc, 0, out)
        first, retry = self.tools.starts[1], self.tools.starts[2]
        self.assertEqual(first["tars"], [])
        self.assertEqual(retry["tars"], [])        # the partial archive is gone
        self.assertFalse(retry["history"])         # and so is its history file
        self.assertTrue(retry["mapping"])          # the dry run's mapping.txt stays: the archive carries it
        self.assertTrue(retry["cache"])            # the cache stays: the retry fetches only what is missing
        self.assertEqual(self.drop_files(), ["content/ocp/ocp-operators/mirror_000001.tar",
                                             "content/ocp/ocp-operators/mirror_000002.tar",
                                             "records/ocp/ocp-operators.json"])


class SentTests(Base):
    """S8: skip a pin the ledger says was sent."""

    def sent(self, *entries, drop="drop-20261101-5-ocp"):
        path = os.path.join(self.root, "sent.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sent": {ledger.pin_keys(e)[0]["key"]: drop for e in entries}}, f)
        return path

    def pins_out(self):
        with open(os.path.join(self.root, "pins-out.json"), encoding="utf-8") as f:
            return json.load(f)

    def run_s8(self, cat, sent_path, *extra, **kw):
        return self.run_main(cat, "--sent", sent_path, "--pins-out", os.path.join(self.root, "pins-out.json"),
                             *extra, **kw)

    def test_sent_skips_and_prints(self):
        e = entry()
        key = ledger.pin_keys(e)[0]["key"]
        other = dict(entry(additional_images=[UBI_REF.replace(UBI_PIN, "sha256:" + "2" * 64)]), id="ocp-other")
        rc, out = self.run_s8(self.catalog(e, other), self.sent(e))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"SKIP ocp-operators {key} sent in drop-20261101-5-ocp", out)
        self.assertNotIn("OK ocp-operators:", out)
        self.assertEqual(len(self.tools.mirrors), 1, "only the other entry was mirrored")
        self.assertEqual(self.pins_out(), {"eco": "ocp", "feeds": [], "pins": [
            {"id": "ocp-other", "key": ledger.pin_keys(other)[0]["key"]}]})
        self.assertNotIn("content/ocp/ocp-operators/mirror_000001.tar", self.drop_files())

    def test_all_skipped_exits_zero(self):
        e = entry()
        rc, out = self.run_s8(self.catalog(e), self.sent(e))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NO_ENTRIES", out)
        self.assertEqual(self.tools.mirrors, [])
        self.assertEqual(self.tools.versions, [])
        self.assertFalse(os.path.exists(self.drop) and self.drop_files())
        self.assertEqual(self.pins_out(), {"eco": "ocp", "feeds": [], "pins": []})

    def test_pins_out_lists_moved_only(self):
        good, bad = entry(), dict(entry(), id="ocp-bad")
        bad["source"] = dict(bad["source"], oc_mirror_version="9.9.9")   # fails VERSION_MISMATCH
        rc, out = self.run_s8(self.catalog(good, bad), self.sent())
        self.assertEqual(rc, 1, out)
        self.assertEqual([p["id"] for p in self.pins_out()["pins"]], ["ocp-operators"])

    def test_changed_pin_set_not_skipped(self):
        old = entry()
        new = entry(additional_images=[UBI_REF.replace(UBI_PIN, "sha256:" + "1" * 64)])
        self.assertNotEqual(ledger.pin_keys(old)[0]["key"], ledger.pin_keys(new)[0]["key"])
        rc, out = self.run_s8(self.catalog(new), self.sent(old))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SKIP", out)
        self.assertEqual(len(self.tools.mirrors), 1)
        self.assertEqual(self.pins_out()["pins"], [{"id": "ocp-operators", "key": ledger.pin_keys(new)[0]["key"]}])

    def test_bad_sent_file_stops_before_any_fetch(self):
        cat = self.catalog(entry())
        bad = os.path.join(self.root, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not json")
        rc, out = self.run_main(cat, "--sent", bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_SENT", out)
        self.assertNotIn("OK ", out)
        self.assertEqual(self.tools.versions, [])
        self.assertEqual(self.tools.mirrors, [])

    def test_no_entries_still_an_error_with_sent(self):
        rc, out = self.run_s8(self.catalog(entry()), self.sent(), "--only", "nothing-like-this")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_ENTRIES", out)


if __name__ == "__main__":
    unittest.main()
