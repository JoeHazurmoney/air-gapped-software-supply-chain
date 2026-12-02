"""Tests for bin/repos.py and bin/proofs.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

These run the real `createrepo_c`, `modifyrepo_c`, `dnf`, `rpm` and `zstd` of the release-tools image, on
the tiny RPMs in `fixtures/bundle/`, with no network (dnf reads `file://` repos). Each test gives dnf its
own cache folder. The advisory file is written here: the vendor-shaped fixture names nginx and friends,
not the fixture packages. Only the URL checks use a fake `run`.
"""
import gzip
import lzma
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import build_errors  # noqa: E402
import layers  # noqa: E402
import proofs  # noqa: E402
import repos  # noqa: E402
import updateinfo  # noqa: E402

FX = os.path.join(HERE, "fixtures", "bundle")
ADV_A = "ALSA-2026:0001"
ADV_GONE = "ALSA-2026:0002"
ADV_BUG = "ALSA-2026:0003"
NS = {"r": "http://linux.duke.edu/metadata/repo"}
PKG_AB = ["pkg-a-1.0-1.noarch.rpm", "pkg-b-1.0-1.noarch.rpm"]
PKG_C = ["pkg-c-1.0-1.noarch.rpm"]


def _update(adv_id, kind, filename):
    return """  <update from="x@example.invalid" status="final" type="%s" version="3">
    <id>%s</id>
    <title>%s</title>
    <issued date="2026-11-19 00:00:00"/>
    <updated date="2026-11-19 00:00:00"/>
    <release>0</release>
    <severity>Important</severity>
    <summary>fixture advisory</summary>
    <description>A fixture advisory.</description>
    <references/>
    <pkglist>
      <collection short="fixture"><name>fixture</name>
        <package name="%s" version="1.0" release="1" epoch="0" arch="noarch" src="x-1.0-1.src.rpm">
          <filename>%s</filename>
        </package>
      </collection>
    </pkglist>
  </update>
""" % (kind, adv_id, adv_id, filename.split("-1.0-")[0], filename)  # dnf matches advisories by package name


def advisories_xml():
    """ADV_A names pkg-a (security), ADV_BUG names pkg-b (bugfix), ADV_GONE names a package not in the repo."""
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<updates>\n'
            + _update(ADV_A, "security", "pkg-a-1.0-1.noarch.rpm")
            + _update(ADV_GONE, "security", "not-here-1.0-1.noarch.rpm")
            + _update(ADV_BUG, "bugfix", "pkg-b-1.0-1.noarch.rpm")
            + "</updates>\n").encode()


def put(folder, name, data):
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


def repomd_types(repo):
    root = ET.parse(os.path.join(repo, "repodata", "repomd.xml")).getroot()
    return {d.get("type"): d.find("r:location", NS).get("href") for d in root.findall("r:data", NS)}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0

    def folder(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path, exist_ok=True)
        return path

    def cache(self):
        self.n += 1
        return self.folder("cache%d" % self.n)

    def repo_with(self, name, rpms):
        """A folder `<tmp>/bundle/repos/<name>` with the fixture RPMs in `Packages/`."""
        repo = self.folder("bundle/repos/%s/Packages" % name)
        for rpm in rpms:
            shutil.copy(os.path.join(FX, rpm), repo)
        return os.path.dirname(repo)

    def built(self, name, rpms, metadata=(), types=None):
        repo = self.repo_with(name, rpms)
        result = repos.build_repo(repo, list(metadata), types, subprocess.run)
        return repo, result

    def metadata(self):
        ui = put(self.folder("meta"), "updateinfo.xml", advisories_xml())
        return [{"type": "updateinfo", "path": ui},
                {"type": "modules", "path": os.path.join(FX, "modules.yaml")}]


class RepoTests(Base):
    def test_build_repo_real(self):
        repo, result = self.built("r", PKG_AB, self.metadata())
        self.assertEqual(result, {"advisories": [ADV_A, ADV_BUG], "packages": 2})
        found = repomd_types(repo)
        self.assertIn("primary", found)
        self.assertIn("updateinfo", found)
        kept = updateinfo.read(os.path.join(repo, found["updateinfo"]), subprocess.run)
        self.assertIn(ADV_A.encode(), kept)
        self.assertNotIn(ADV_GONE.encode(), kept)

    def test_type_filter_applies(self):
        repo, result = self.built("r", PKG_AB, self.metadata(), ["bugfix"])
        self.assertEqual(result["advisories"], [ADV_BUG])

    def test_modules_added_unchanged(self):
        repo, _ = self.built("r", PKG_AB, self.metadata())
        found = repomd_types(repo)
        self.assertIn("modules", found)
        with open(os.path.join(FX, "modules.yaml"), "rb") as f:
            original = f.read()
        self.assertEqual(updateinfo.read(os.path.join(repo, found["modules"]), subprocess.run), original)

    def test_no_metadata_gives_a_plain_repo(self):
        repo, result = self.built("r", PKG_AB)
        self.assertEqual(result, {"advisories": [], "packages": 2})
        self.assertEqual(set(repomd_types(repo)) & {"updateinfo", "modules"}, set())

    def test_unknown_metadata_type_is_refused(self):
        repo = self.repo_with("r", PKG_AB)
        with self.assertRaises(ValueError):
            repos.build_repo(repo, [{"type": "comps", "path": os.path.join(FX, "modules.yaml")}], None,
                             subprocess.run)

    def test_createrepo_failure_is_repo_unreadable(self):
        class Done:
            returncode = 1
            stdout = b""
            stderr = b"createrepo_c: boom"

        repo = self.repo_with("r", PKG_AB)
        with self.assertRaises(build_errors.BuildError) as cm:
            repos.build_repo(repo, [], None, lambda argv, **kw: Done())
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")
        self.assertIn("boom", cm.exception.msg)

    def test_bad_updateinfo_is_repo_unreadable(self):
        bad = put(self.folder("meta"), "updateinfo.xml", b"<updates><update>")
        repo = self.repo_with("r", PKG_AB)
        with self.assertRaises(build_errors.BuildError) as cm:
            repos.build_repo(repo, [{"type": "updateinfo", "path": bad}], None, subprocess.run)
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")

    def corrupt_file(self, name, data):
        return put(self.folder("meta"), name, data)

    def assert_unreadable(self, kind, path):
        repo = self.repo_with("r", PKG_AB)
        with self.assertRaises(build_errors.BuildError) as cm:
            repos.build_repo(repo, [{"type": kind, "path": path}], None, subprocess.run)
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")
        self.assertIn(os.path.basename(path), cm.exception.msg)

    def test_truncated_gzip_is_repo_unreadable(self):
        packed = gzip.compress(advisories_xml())
        self.assert_unreadable("updateinfo", self.corrupt_file("updateinfo.xml.gz", packed[:len(packed) // 2]))

    def test_corrupt_gzip_data_is_repo_unreadable(self):
        packed = bytearray(gzip.compress(advisories_xml()))
        for i in range(12, len(packed) - 8):  # damage the deflate stream, keep header and trailer
            packed[i] ^= 0xFF
        self.assert_unreadable("updateinfo", self.corrupt_file("updateinfo.xml.gz", bytes(packed)))

    def test_corrupt_xz_is_repo_unreadable(self):
        self.assert_unreadable("updateinfo", self.corrupt_file("updateinfo.xml.xz", b"not an xz stream at all"))
        packed = lzma.compress(advisories_xml())
        self.assert_unreadable("modules", self.corrupt_file("modules.yaml.xz", packed[:len(packed) // 2]))

    def test_bad_zstd_is_repo_unreadable(self):
        self.assert_unreadable("updateinfo", self.corrupt_file("updateinfo.xml.zst", b"not a zstd stream at all"))


class DnfReadTests(Base):
    def test_dnf_read_real(self):
        # The repo carries modules.yaml, whose module lists both packages. Without module_hotfixes dnf
        # would hide them until a stream is enabled, and the count would be 0.
        repo, result = self.built("r", PKG_AB, self.metadata())
        out = proofs.dnf_read(repo, 2, result["advisories"], subprocess.run, self.cache())
        self.assertEqual(out["count"], 2)
        self.assertEqual(sorted(out["advisories"]), [ADV_A, ADV_BUG])
        self.assertEqual(out["advisories"][ADV_A], ["pkg-a-0:1.0-1.noarch"])
        self.assertEqual(out["advisories"][ADV_BUG], ["pkg-b-0:1.0-1.noarch"])
        self.assertIn("pkg-a-0:1.0-1.noarch", out["text"])

    def test_dnf_read_count_mismatch_fails(self):
        repo, result = self.built("r", PKG_AB, self.metadata())
        with self.assertRaises(build_errors.BuildError) as cm:
            proofs.dnf_read(repo, 3, result["advisories"], subprocess.run, self.cache())
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")
        self.assertIn("2", cm.exception.msg)

    def test_dnf_read_advisory_via_repoquery(self):
        # An advisory the repo does not carry has no rows, so it fails.
        repo, result = self.built("r", PKG_AB, self.metadata())
        with self.assertRaises(build_errors.BuildError) as cm:
            proofs.dnf_read(repo, 2, [ADV_A, ADV_GONE], subprocess.run, self.cache())
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")
        self.assertIn(ADV_GONE, cm.exception.msg)

    def test_dnf_read_of_a_missing_repo_fails(self):
        with self.assertRaises(build_errors.BuildError) as cm:
            proofs.dnf_read(os.path.join(self.tmp, "nope"), 1, [], subprocess.run, self.cache())
        self.assertEqual(cm.exception.code, "REPO_UNREADABLE")

    def test_dnf_read_passes_the_pinned_options(self):
        seen = []

        class Done:
            returncode = 0
            stdout = b"p-0:1-1.noarch\n"
            stderr = b""

        def run(argv, **kw):
            seen.append(argv)
            return Done()

        proofs.dnf_read("/b/repos/r", 1, [], run, "/c")
        self.assertTrue(seen)
        for argv in seen:
            self.assertEqual(argv[0], "dnf")
            for opt in ("--setopt=reposdir=/dev/null", "--setopt=cachedir=/c",
                        "--repofrompath=b,file:///b/repos/r", "--repo=b"):
                self.assertIn(opt, argv)


class ClosureTests(Base):
    def root(self):
        root = self.folder("root")
        subprocess.run(["rpm", "--root", root, "-i", "--justdb", "--nodeps",
                        os.path.join(FX, "almalinux-release-10.3-1.noarch.rpm")], check=True)
        return root, layers.baseline_releasever(root, subprocess.run)

    def test_closure_real_passes(self):
        repo, _ = self.built("r", PKG_AB, self.metadata())
        root, ver = self.root()
        out = proofs.closure(root, ver, [repo], os.path.join(self.tmp, "bundle"), subprocess.run, self.cache())
        self.assertEqual(ver, "10.3")
        self.assertEqual(out["urls"], [
            "file://%s/Packages/pkg-a-1.0-1.noarch.rpm" % repo,
            "file://%s/Packages/pkg-b-1.0-1.noarch.rpm" % repo])
        self.assertIn("pkg-a-1.0-1.noarch.rpm", out["text"])

    def test_closure_real_missing_dep_fails(self):
        good, _ = self.built("good", PKG_AB, self.metadata())
        bad, _ = self.built("bad", PKG_C)
        root, ver = self.root()
        with self.assertRaises(build_errors.BuildError) as cm:
            proofs.closure(root, ver, [good, bad], os.path.join(self.tmp, "bundle"), subprocess.run,
                           self.cache())
        self.assertEqual(cm.exception.code, "CLOSURE_FAILED")
        self.assertIn("missing-dep", cm.exception.msg)

    def fake_dnf(self, url):
        class Done:
            returncode = 0
            stderr = b""

            def __init__(self, out):
                self.stdout = out

        def run(argv, **kw):
            if argv[0] == "rpm":
                return subprocess.run(argv, **kw)
            return Done(("Added r0 repo\n%s\n" % url).encode())

        return run

    def test_non_file_url_fails_closure(self):
        repo, _ = self.built("r", PKG_AB)
        bundle = os.path.join(self.tmp, "bundle")
        for url in ("https://mirror.example.invalid/pkg-a.rpm",
                    "file:///etc/passwd",
                    "file://%s/../outside/pkg-a.rpm" % bundle,
                    "file://%s-other/pkg-a.rpm" % bundle,
                    "file://host.example%s/pkg-a.rpm" % bundle):
            with self.subTest(url=url):
                with self.assertRaises(build_errors.BuildError) as cm:
                    proofs.closure(self.folder("root"), "10.3", [repo], bundle, self.fake_dnf(url), self.cache())
                self.assertEqual(cm.exception.code, "CLOSURE_FAILED")

    def test_a_url_under_the_bundle_root_passes(self):
        repo, _ = self.built("r", PKG_AB)
        bundle = os.path.join(self.tmp, "bundle")
        url = "file://%s/repos/r/Packages/pkg-a-1.0-1.noarch.rpm" % bundle
        out = proofs.closure(self.folder("root"), "10.3", [repo], bundle, self.fake_dnf(url), self.cache())
        self.assertEqual(out["urls"], [url])


if __name__ == "__main__":
    unittest.main()
