"""Tests of closure_check (P1-F7-S2, #159).

closure_check runs in the plain AlmaLinux base, which has no PyYAML. So this file imports only the
standard library and closure_check, and it runs in both images:
- the `import` target runs the fake-`run` tests (and skips the ones that need real dnf);
- the `closure` target sets SC_REAL_DNF=1 and runs real dnf too, in the base, with no network.

The solve runs against each bootc baseline in the bundle, as the release build does. The tests build
small OCI archives with tarfile, the way lab/seed/release/tests/test_layers.py does. A fake baseline's
rpm database is one file whose content says which baseline it is. The real-dnf tests use a real rpm
database: a copy of the base's own, with pkg-d (which provides `missing-dep`) added to one of them.
"""
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import closure_check  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
BUNDLE = "target-a-2000.01-1"
STORE = "https://10.77.0.140"
CA = "/ca/lab-ca.crt"
PREFIX = STORE + "/repository/raw-hosted/repos/" + BUNDLE + "/"
CATALOG = "almalinux-bootc-10.3"
RPMDB = "usr/lib/sysimage/rpm"
BOOTC = {"containers.bootc": "1"}


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def add_blob(tar, data):
    info = tarfile.TarInfo("blobs/sha256/" + sha(data)[7:])
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
    return sha(data)


def layer_tar(members):
    """An uncompressed layer. A member is (name, bytes) for a file or (name, None) for a folder."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tar.addfile(info)
            else:
                info.size = len(data)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def make_oci(path, layer_blobs, labels=BOOTC, config=None):
    """An OCI archive: one manifest, a config with `labels`, and the given layer blobs (already packed)."""
    config = config if config is not None else json.dumps({"config": {"Labels": labels}}).encode()
    with tarfile.open(path, "w") as tar:
        cfg = add_blob(tar, config)
        descs = [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": add_blob(tar, blob),
                  "size": len(blob)} for blob in layer_blobs]
        manifest = json.dumps({"schemaVersion": 2, "config": {"digest": cfg, "size": len(config)},
                               "layers": descs}).encode()
        mdigest = add_blob(tar, manifest)
        index = json.dumps({"schemaVersion": 2, "manifests": [{"digest": mdigest, "size": len(manifest)}]}).encode()
        info = tarfile.TarInfo("index.json")
        info.size = len(index)
        tar.addfile(info, io.BytesIO(index))


def db_layer(files):
    """A gzip layer holding the given files under the rpm database folder. `files` maps name -> bytes."""
    members = [("usr", None), ("usr/lib", None), ("usr/lib/sysimage", None), (RPMDB, None)]
    members += [(RPMDB + "/" + name, data) for name, data in sorted(files.items())]
    return gzip.compress(layer_tar(members))


def hex16(n):
    return hashlib.sha256(b"baseline-%d" % n).hexdigest()[:16]


def label_of(n, catalog=CATALOG):
    """The short name a problem carries for baseline n: <catalog>-<the file name's 16 hex>."""
    return "%s-%s" % (catalog, hex16(n))


def baseline_path(bundle, n, catalog=CATALOG):
    return os.path.join(bundle, "images", catalog, hex16(n) + ".oci-archive.tar")


def add_baseline(bundle, n, files=None, catalog=CATALOG, labels=BOOTC, layer_blobs=None, config=None):
    """Put baseline n in the bundle. By default its rpm database is one file that says `baseline-n`."""
    path = baseline_path(bundle, n, catalog)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if layer_blobs is None:
        layer_blobs = [db_layer(files if files is not None else {"rpmdb.sqlite": b"baseline-%d" % n})]
    make_oci(path, layer_blobs, labels=labels, config=config)
    return path


def make_media(testcase, repos=("test-rpm",), keys=True, source="repo-closed", baselines=1):
    """A bundle folder the way the closure container sees it at /media/<bundle>. Each bootc baseline
    is `images/almalinux-bootc-10.3/<hex16>.oci-archive.tar`, as the release build writes them."""
    root = tempfile.mkdtemp(prefix="closure-test-")
    testcase.addCleanup(shutil.rmtree, root, ignore_errors=True)
    bundle = os.path.join(root, BUNDLE)
    for repo in repos:
        shutil.copytree(os.path.join(FIXTURES, source), os.path.join(bundle, "repos", repo))
        if keys:
            os.makedirs(os.path.join(bundle, "raw", "gpg-keys"), exist_ok=True)
            shutil.copyfile(os.path.join(FIXTURES, "test-key.asc"),
                            os.path.join(bundle, "raw", "gpg-keys", repo + ".asc"))
    for n in range(1, baselines + 1):
        add_baseline(bundle, n)
    return bundle


def make_scratch(testcase):
    """The shared /scratch of the closure container: the cachedir's parent, where the roots go."""
    scratch = tempfile.mkdtemp(prefix="closure-scratch-")
    testcase.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
    return scratch, os.path.join(scratch, "dnf-cache")


def roots_left(scratch):
    return sorted(n for n in os.listdir(scratch) if n.startswith("closure-"))


CAPABILITY_LINE = "Problem: nothing provides libfoo.so.1"


def dnf_noise():
    """A long dnf failure: several hundred characters on stdout, then stderr ending with the capability."""
    out = "Last metadata expiration check: 0:00:01 ago.\n" * 12
    err = ("Error:\n Problem: package pkg-a requires libfoo.so.1, but none of the providers can be installed\n"
           + CAPABILITY_LINE)
    return out, err


class FakeRun:
    """Stands in for subprocess.run.

    `rpm -qp` answers with `names`. `rpm --root` reads a baseline's database: `-qa` gives `count_names`
    and the release query gives `release`. `dnf` answers with `urls`, or fails: `dnf_code` fails every
    run, and `dnf_fail` maps a baseline number to the text dnf prints when that baseline lacks something.
    `zstd` is not installed, as in the plain base. `roots` records each dnf run's installroot, the
    marker file of the baseline in it, and whether the folder existed at that moment.
    """

    def __init__(self, names=("pkg-a", "pkg-b"), urls=None, dnf_code=0, dnf_text="", rpm_code=0,
                 release="10.3", count_names=("bash", "glibc", "jq"), count_code=0, release_code=0,
                 dnf_fail=None):
        self.names = names
        self.urls = urls
        self.dnf_code = dnf_code
        self.dnf_text = dnf_text
        self.rpm_code = rpm_code
        self.release = release
        self.count_names = count_names
        self.count_code = count_code
        self.release_code = release_code
        self.dnf_fail = dnf_fail or {}
        self.calls = []
        self.roots = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if argv[0] == "zstd":
            raise FileNotFoundError("zstd")
        if argv[0] == "rpm" and "--root" in argv:
            if "-qa" in argv:
                return subprocess.CompletedProcess(argv, self.count_code, "".join(n + "\n" for n in self.count_names),
                                                   "rpm: boom\n" if self.count_code else "")
            return subprocess.CompletedProcess(argv, self.release_code, self.release if not self.release_code else "",
                                               "package almalinux-release is not installed" if self.release_code else "")
        if argv[0] == "rpm":
            return subprocess.CompletedProcess(argv, self.rpm_code, "".join(n + "\n" for n in self.names),
                                               "rpm: boom\n" if self.rpm_code else "")
        root = argv[argv.index("--installroot") + 1] if "--installroot" in argv else None
        marker = None
        if root:
            try:
                with open(os.path.join(root, RPMDB, "rpmdb.sqlite"), "rb") as fh:
                    marker = fh.read().decode()
            except OSError:
                pass
        self.roots.append((root, marker, bool(root) and os.path.isdir(root)))
        for n, text in self.dnf_fail.items():
            if marker == "baseline-%d" % n:
                return subprocess.CompletedProcess(argv, 1, "", text)
        urls = self.urls if self.urls is not None else [
            PREFIX + "test-rpm/Packages/%s-1.0-1.noarch.rpm" % n for n in self.names]
        out = "".join(u + "\n" for u in urls) if self.dnf_code == 0 else ""
        return subprocess.CompletedProcess(argv, self.dnf_code, out, self.dnf_text)

    def dnf(self):
        return [argv for argv, _ in self.calls if argv[0] == "dnf"]

    def rpm(self):
        """The `rpm -qp` calls that read the package names (not the baseline's `rpm --root`)."""
        return [argv for argv, _ in self.calls if argv[0] == "rpm" and "--root" not in argv]


class FakeRunTests(unittest.TestCase):
    def setUp(self):
        self.scratch, self.cache = make_scratch(self)

    def check(self, run, bundle=None, **kwargs):
        bundle = bundle or make_media(self)
        return closure_check.check(bundle, BUNDLE, STORE, CA, self.cache, run=run, **kwargs)

    def test_a_closed_repo_gives_no_problems(self):
        run = FakeRun()
        self.assertEqual(self.check(run), [])

    def test_package_names_come_from_the_rpm_files_on_the_media(self):
        run = FakeRun()
        bundle = make_media(self)
        self.check(run, bundle)
        packages = os.path.join(bundle, "repos", "test-rpm", "Packages")
        self.assertEqual(run.rpm(), [["rpm", "-qp", "--qf", "%{NAME}\\n",
                                      os.path.join(packages, "pkg-a-1.0-1.noarch.rpm"),
                                      os.path.join(packages, "pkg-b-1.0-1.noarch.rpm")]])

    def test_dnf_options(self):
        run = FakeRun()
        bundle = make_media(self, repos=("alpha", "beta"))
        self.check(run, bundle)
        (cmd,) = run.dnf()
        self.assertEqual(cmd[0], "dnf")
        self.assertIn("--setopt=reposdir=/dev/null", cmd)
        self.assertIn("--setopt=cachedir=" + self.cache, cmd)
        self.assertEqual(cmd.count("--installroot"), 1)
        self.assertEqual(cmd.count("--releasever"), 1)
        for i, repo in enumerate(("alpha", "beta")):
            self.assertIn("--repofrompath=r%d,%s%s/" % (i, PREFIX, repo), cmd)
            self.assertIn("--setopt=r%d.module_hotfixes=1" % i, cmd)
            self.assertIn("--setopt=r%d.sslcacert=%s" % (i, CA), cmd)
            self.assertIn("--setopt=r%d.gpgcheck=1" % i, cmd)
            key = os.path.join(bundle, "raw", "gpg-keys", repo + ".asc")
            self.assertIn("--setopt=r%d.gpgkey=file://%s" % (i, key), cmd)
        self.assertFalse([a for a in cmd if "file://" in a and "gpgkey" not in a], "repos are read in the store")
        at = cmd.index("download")
        self.assertEqual(cmd[at:at + 3], ["download", "--resolve", "--url"])
        self.assertEqual(cmd[at + 3:], ["pkg-a", "pkg-b"])
        self.assertEqual(len([a for a in cmd if a.startswith("--repofrompath")]), 2)

    def test_the_trailing_slash_of_the_store_url_does_not_double(self):
        run = FakeRun()
        closure_check.check(make_media(self), BUNDLE, STORE + "/", CA, self.cache, run=run)
        self.assertIn("--repofrompath=r0," + PREFIX + "test-rpm/", run.dnf()[0])

    def test_only_folders_with_repodata_are_repos(self):
        bundle = make_media(self, repos=("alpha", "beta"))
        shutil.rmtree(os.path.join(bundle, "repos", "beta", "repodata"))
        run = FakeRun()
        self.assertEqual(self.check(run, bundle, ), [])
        cmd = run.dnf()[0]
        self.assertEqual([a for a in cmd if a.startswith("--repofrompath")], ["--repofrompath=r0," + PREFIX + "alpha/"])
        self.assertEqual(len(run.rpm()), 1)

    def test_url_outside_store_refused(self):
        bad = {
            "a file url": "file:///media/%s/repos/test-rpm/Packages/pkg-a.rpm" % BUNDLE,
            "another host": "https://example.org/repository/raw-hosted/repos/%s/test-rpm/Packages/a.rpm" % BUNDLE,
            "another scheme": "http://10.77.0.140/repository/raw-hosted/repos/%s/test-rpm/Packages/a.rpm" % BUNDLE,
            "another bundle": STORE + "/repository/raw-hosted/repos/target-a-2000.01-2/test-rpm/Packages/a.rpm",
            "another repo of the store": STORE + "/repository/other/repos/%s/x/a.rpm" % BUNDLE,
            "dot dot": PREFIX + "test-rpm/../../other/a.rpm",
            "encoded dot dot": PREFIX + "test-rpm/%2e%2e/%2e%2e/other/a.rpm",
            "a mirror list": "https://mirrors.almalinux.org/mirrorlist/10/baseos",
            "the bare prefix": PREFIX[:-1],
        }
        for what, url in bad.items():
            with self.subTest(what):
                problems = self.check(FakeRun(urls=[PREFIX + "test-rpm/ok.rpm", url]))
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(url[:60], problems[0])

    def test_a_quoted_url_inside_the_store_is_fine(self):
        run = FakeRun(urls=[PREFIX + "test-rpm/Packages/a%2Bb-1.0-1.noarch.rpm"])
        self.assertEqual(self.check(run), [])

    def test_no_urls_is_a_problem(self):
        problems = self.check(FakeRun(urls=[]))
        self.assertEqual(len(problems), 1)
        self.assertIn("no package", problems[0])

    def test_text_that_is_not_a_url_is_ignored(self):
        run = FakeRun(urls=["Last metadata expiration check: 0:00:01 ago", PREFIX + "test-rpm/a.rpm"])
        self.assertEqual(self.check(run), [])

    def test_missing_key_is_a_problem(self):
        bundle = make_media(self, keys=False)
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1)
        self.assertIn("test-rpm", problems[0])
        self.assertIn("key", problems[0])
        self.assertEqual(run.dnf(), [], "no solver run for a repo that has no key (R2)")

    def test_a_key_that_is_a_folder_is_a_problem(self):
        bundle = make_media(self)
        key = os.path.join(bundle, "raw", "gpg-keys", "test-rpm.asc")
        os.remove(key)
        os.mkdir(key)
        self.assertEqual(len(self.check(FakeRun(), bundle)), 1)

    def test_option_like_name_refused(self):
        run = FakeRun(names=("pkg-a", "--installroot=/x"))
        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertIn("--installroot=/x", problems[0])
        self.assertEqual(run.dnf(), [])

    def test_no_packages_refused(self):
        for names in ((), ("",)):
            with self.subTest(names=names):
                run = FakeRun(names=names)
                problems = self.check(run)
                self.assertEqual(len(problems), 1)
                self.assertIn("no package", problems[0])
                self.assertEqual(run.dnf(), [])

    def test_a_repo_with_no_rpm_files_gives_no_names(self):
        bundle = make_media(self)
        shutil.rmtree(os.path.join(bundle, "repos", "test-rpm", "Packages"))
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1)
        self.assertEqual(run.rpm(), [])
        self.assertEqual(run.dnf(), [])

    def test_no_repo_with_repodata_is_a_problem(self):
        root = tempfile.mkdtemp(prefix="closure-test-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        run = FakeRun()
        problems = closure_check.check(os.path.join(root, BUNDLE), BUNDLE, STORE, CA, self.cache, run=run)
        self.assertEqual(len(problems), 1)
        self.assertEqual(run.calls, [])

    def test_rpm_failing_is_a_problem(self):
        run = FakeRun(rpm_code=1)
        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertIn("rpm", problems[0])
        self.assertEqual(run.dnf(), [])

    def test_a_folder_name_that_is_not_a_catalog_id_is_a_problem(self):
        bundle = make_media(self, repos=("test-rpm", "bad name"))
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1)
        self.assertIn("bad name", problems[0])
        self.assertEqual(run.dnf(), [])

    def test_dnf_failure_is_a_problem_that_ends_with_the_last_text_dnf_printed(self):
        text = "x" * 2000 + "\nNo match for argument: missing-dep\nError: Unable to find a match: pkg-c\n"
        run = FakeRun(dnf_code=1, dnf_text=text)
        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertIn("exit 1", problems[0])
        self.assertIn("missing-dep", problems[0])
        self.assertTrue(problems[0].endswith("Unable to find a match: pkg-c"))
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertNotIn("x" * 150, problems[0])

    def test_a_long_dnf_failure_keeps_the_missing_capability(self):
        out, err = dnf_noise()

        def run(argv, **kwargs):
            if argv[0] == "rpm":
                return subprocess.CompletedProcess(argv, 0, "pkg-a\n", "")
            return subprocess.CompletedProcess(argv, 1, out, err)

        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertTrue(problems[0].endswith(CAPABILITY_LINE))

    def test_an_rpm_failure_is_cut_to_fit_too(self):
        def run(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "y" * 900, "error: bad header")

        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertTrue(problems[0].endswith("error: bad header"))

    def test_dnf_that_will_not_start_is_a_problem(self):
        def run(argv, **kwargs):
            if argv[0] == "rpm":
                return subprocess.CompletedProcess(argv, 0, "pkg-a\n", "")
            raise FileNotFoundError("dnf")

        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertIn("dnf", problems[0])

    def test_dnf_that_runs_too_long_is_a_problem(self):
        def run(argv, **kwargs):
            if argv[0] == "rpm":
                return subprocess.CompletedProcess(argv, 0, "pkg-a\n", "")
            raise subprocess.TimeoutExpired(argv, 1)

        problems = self.check(run)
        self.assertEqual(len(problems), 1)
        self.assertIn("long", problems[0])

    def test_bytes_output_is_read_too(self):
        def run(argv, **kwargs):
            out = b"pkg-a\n" if argv[0] == "rpm" else (PREFIX + "test-rpm/a.rpm\n").encode()
            return subprocess.CompletedProcess(argv, 0, out, b"")

        self.assertEqual(self.check(run), [])


class BaselineTests(unittest.TestCase):
    """The solve runs against each bootc baseline in the bundle, as the release build does."""

    def setUp(self):
        self.scratch, self.cache = make_scratch(self)

    def check(self, run, bundle=None, **kwargs):
        bundle = bundle or make_media(self)
        return closure_check.check(bundle, BUNDLE, STORE, CA, self.cache, run=run, **kwargs)

    def root_for(self, n, catalog=CATALOG):
        return os.path.join(self.scratch, "closure-" + label_of(n, catalog))

    def test_dnf_carries_installroot_and_releasever_for_the_baseline(self):
        run = FakeRun(release="10.3")
        self.assertEqual(self.check(run), [])
        (cmd,) = run.dnf()
        self.assertEqual(cmd[:5], ["dnf", "--installroot", self.root_for(1), "--releasever", "10.3"])
        self.assertEqual(run.roots, [(self.root_for(1), "baseline-1", True)], "dnf saw the extracted rpm database")

    def test_the_release_comes_from_the_baseline_not_a_constant(self):
        run = FakeRun(release="10.4")
        self.check(run)
        self.assertEqual(run.dnf()[0][3:5], ["--releasever", "10.4"])

    def test_the_other_options_are_kept(self):
        run = FakeRun()
        self.check(run)
        cmd = run.dnf()[0]
        self.assertIn("--setopt=reposdir=/dev/null", cmd)
        self.assertIn("--setopt=cachedir=" + self.cache, cmd)
        self.assertIn("--setopt=r0.module_hotfixes=1", cmd)
        self.assertIn("--setopt=r0.sslcacert=" + CA, cmd)
        self.assertIn("--setopt=r0.gpgcheck=1", cmd)
        at = cmd.index("download")
        self.assertEqual(cmd[at:at + 3], ["download", "--resolve", "--url"])

    def test_two_baselines_run_dnf_twice_each_in_its_own_root(self):
        run = FakeRun()
        self.assertEqual(self.check(run, make_media(self, baselines=2)), [])
        self.assertEqual(len(run.dnf()), 2)
        roots = [r for r, _, _ in run.roots]
        self.assertEqual(sorted(roots), sorted(self.root_for(n) for n in (1, 2)))
        self.assertEqual(sorted(m for _, m, _ in run.roots), ["baseline-1", "baseline-2"])

    def test_the_root_is_named_for_the_catalog_and_the_first_16_hex_of_the_file_name(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 7, catalog="rhel-bootc-9")
        run = FakeRun()
        self.assertEqual(self.check(run, bundle), [])
        self.assertEqual(run.roots[0][0], self.root_for(7, "rhel-bootc-9"))

    def test_no_baseline_is_a_problem_and_dnf_does_not_run(self):
        builds = (
            ("no images folder", lambda b: None),
            ("an image with no labels", lambda b: add_baseline(b, 1, labels={})),
            ("an image whose bootc label is 0", lambda b: add_baseline(b, 1, labels={"containers.bootc": "0"})),
            ("an image with other labels", lambda b: add_baseline(b, 1, labels={"ostree.bootable": "1"})),
            ("a config with null labels", lambda b: add_baseline(b, 1, config=b'{"config": {"Labels": null}}')),
            ("a config with no config key", lambda b: add_baseline(b, 1, config=b"{}")),
        )
        for what, build in builds:
            with self.subTest(what):
                bundle = make_media(self, baselines=0)
                build(bundle)
                run = FakeRun()
                problems = self.check(run, bundle)
                self.assertEqual(problems, ["the bundle has no bootc baseline image"])
                self.assertEqual(run.dnf(), [])

    def test_an_image_that_is_not_bootc_is_not_a_baseline(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, catalog="plain-app", labels={"org.opencontainers.image.version": "1"})
        add_baseline(bundle, 2)
        os.makedirs(os.path.join(bundle, "images", "docker-thing"))
        with open(os.path.join(bundle, "images", "docker-thing", hex16(3) + ".dir.tar"), "wb") as fh:
            fh.write(b"not an oci archive")
        run = FakeRun()
        self.assertEqual(self.check(run, bundle), [])
        self.assertEqual(len(run.dnf()), 1)
        self.assertEqual(run.roots[0][1], "baseline-2")

    def test_a_config_that_cannot_be_read_is_a_problem_that_names_the_image(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, config=b"not json")
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertIn("config", problems[0])
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertEqual(run.dnf(), [], "no baseline was readable, so there is nothing to solve against")

    def test_a_bad_image_does_not_hide_a_good_one(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, config=b"not json")
        add_baseline(bundle, 2)
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertEqual(len(run.dnf()), 1)

    def test_an_extract_that_fails_is_a_problem_and_its_root_is_removed(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, layer_blobs=[gzip.compress(b"this is not a tar file at all" * 40)])
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertEqual(run.dnf(), [])
        self.assertEqual(roots_left(self.scratch), [])

    def test_a_member_that_reaches_outside_the_root_is_a_problem(self):
        bundle = make_media(self, baselines=0)
        evil = gzip.compress(layer_tar([("usr/lib/sysimage/rpm/../../../../evil", b"x")]))
        add_baseline(bundle, 1, layer_blobs=[evil])
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertEqual(run.dnf(), [])

    def test_a_zstd_layer_fails_cleanly_when_zstd_is_not_installed(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, layer_blobs=[b"\x28\xb5\x2f\xfd" + b"\x00" * 64])
        run = FakeRun()
        problems = self.check(run, bundle)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertEqual(run.dnf(), [])
        self.assertEqual(roots_left(self.scratch), [])

    def test_a_baseline_with_an_empty_or_unreadable_database_is_a_problem(self):
        for what, run in (("rpm -qa fails", FakeRun(count_code=1)), ("rpm -qa is empty", FakeRun(count_names=()))):
            with self.subTest(what):
                problems = self.check(run)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(label_of(1), problems[0])
                self.assertEqual(run.dnf(), [])
                self.assertEqual(roots_left(self.scratch), [])

    def test_a_baseline_with_no_release_is_a_problem(self):
        run = FakeRun(release_code=1)
        problems = self.check(run)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertIn("almalinux-release", problems[0])
        self.assertEqual(run.dnf(), [])

    def test_rpm_that_will_not_start_on_a_baseline_is_a_problem(self):
        fake = FakeRun()

        def run(argv, **kwargs):
            if argv[0] == "rpm" and "--root" in argv:
                raise FileNotFoundError("rpm")
            return fake(argv, **kwargs)

        problems = self.check(run)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(1), problems[0])
        self.assertEqual(fake.dnf(), [])

    def test_the_root_is_removed_after_success(self):
        self.assertEqual(self.check(FakeRun()), [])
        self.assertEqual(roots_left(self.scratch), [])

    def test_the_root_is_removed_after_a_failed_solve(self):
        run = FakeRun(dnf_code=1, dnf_text="No match for argument: missing-dep")
        problems = self.check(run, make_media(self, baselines=2))
        self.assertEqual(len(problems), 2)
        self.assertEqual(roots_left(self.scratch), [])

    def test_the_root_is_removed_when_dnf_does_not_start_or_runs_too_long(self):
        for err in (FileNotFoundError("dnf"), subprocess.TimeoutExpired(["dnf"], 1)):
            with self.subTest(err=type(err).__name__):
                fake = FakeRun()

                def run(argv, **kwargs):
                    if argv[0] == "dnf":
                        raise err
                    return fake(argv, **kwargs)

                problems = self.check(run)
                self.assertEqual(len(problems), 1)
                self.assertIn(label_of(1), problems[0])
                self.assertEqual(roots_left(self.scratch), [])

    def test_the_root_is_removed_when_the_url_check_fails(self):
        run = FakeRun(urls=["https://example.org/a.rpm"])
        self.assertEqual(len(self.check(run)), 1)
        self.assertEqual(roots_left(self.scratch), [])

    def test_a_root_left_by_an_earlier_run_is_not_reused(self):
        stale = os.path.join(self.root_for(1), RPMDB)
        os.makedirs(stale)
        with open(os.path.join(stale, "old.db"), "w") as fh:
            fh.write("old")
        run = FakeRun()
        self.assertEqual(self.check(run), [])
        self.assertEqual(run.roots[0][1], "baseline-1")
        self.assertEqual(roots_left(self.scratch), [])

    def test_a_dependency_the_baseline_has_passes_and_one_it_lacks_is_not_closed(self):
        text = "Error:\n Problem: nothing provides libonig.so.5()(64bit) needed by jq-1.7.1-13.el10_3.x86_64 from r1"
        run = FakeRun(dnf_fail={2: text})
        problems = self.check(run, make_media(self, baselines=2))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(2), problems[0], "the problem says which image lacks the dependency")
        self.assertNotIn(label_of(1), problems[0])
        self.assertIn("exit 1", problems[0])
        self.assertTrue(problems[0].endswith("needed by jq-1.7.1-13.el10_3.x86_64 from r1"))
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)
        self.assertEqual(len(run.dnf()), 2, "the second baseline is solved even when the first one passes")

    def test_every_baseline_that_fails_is_a_problem_with_its_own_tag(self):
        text = "x" * 600 + "\nnothing provides libonig.so.5()(64bit) needed by jq"
        run = FakeRun(dnf_fail={1: text, 2: text})
        problems = self.check(run, make_media(self, baselines=2))
        self.assertEqual(len(problems), 2, problems)
        for n in (1, 2):
            self.assertEqual(len([p for p in problems if label_of(n) in p]), 1)
        for problem in problems:
            self.assertLessEqual(len(problem), closure_check.PROBLEM_MAX)
            self.assertTrue(problem.endswith("needed by jq"))

    def test_a_url_outside_the_store_is_a_problem_for_each_baseline_that_has_one(self):
        run = FakeRun(urls=[PREFIX + "test-rpm/ok.rpm", "https://example.org/a.rpm"])
        problems = self.check(run, make_media(self, baselines=2))
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(all("example.org" in p for p in problems))
        for problem in problems:
            self.assertLessEqual(len(problem), closure_check.PROBLEM_MAX)

    def test_baselines_are_taken_in_sorted_order(self):
        bundle = make_media(self, baselines=0)
        add_baseline(bundle, 1, catalog="zeta-bootc")
        add_baseline(bundle, 2, catalog="alpha-bootc")
        run = FakeRun()
        self.check(run, bundle)
        self.assertEqual([os.path.basename(r) for r, _, _ in run.roots],
                         ["closure-alpha-bootc-" + hex16(2), "closure-zeta-bootc-" + hex16(1)])

    def test_the_repo_checks_still_come_first(self):
        bundle = make_media(self, keys=False, baselines=0)
        problems = self.check(FakeRun(), bundle)
        self.assertEqual(len(problems), 1)
        self.assertIn("key", problems[0], "the key problem, not the missing baseline")


class MainTests(unittest.TestCase):
    def run_main(self, run, argv=None):
        bundle = make_media(self)
        argv = argv or [bundle, BUNDLE, STORE, CA, make_scratch(self)[1]]
        from io import StringIO
        out = StringIO()
        real = sys.stdout
        sys.stdout = out
        try:
            code = closure_check.main(argv, run=run)
        finally:
            sys.stdout = real
        return code, out.getvalue()

    def test_main_prints_one_json_line(self):
        code, text = self.run_main(FakeRun())
        self.assertEqual(code, 0)
        self.assertEqual(text.count("\n"), 1)
        self.assertEqual(json.loads(text), {"ok": True, "problems": []})

    def test_main_reports_problems(self):
        code, text = self.run_main(FakeRun(dnf_code=1, dnf_text="No match for argument: missing-dep"))
        self.assertEqual(code, 0, "a verdict is not a crash, and the wrapper must not stop on it")
        doc = json.loads(text)
        self.assertFalse(doc["ok"])
        self.assertIn("missing-dep", doc["problems"][0])

    def test_main_with_the_wrong_arguments_says_so_in_json(self):
        code, text = self.run_main(FakeRun(), argv=["only-one"])
        doc = json.loads(text)
        self.assertEqual(code, 0)
        self.assertFalse(doc["ok"])
        self.assertIn("usage", doc["problems"][0])

    def test_main_never_raises(self):
        def run(argv, **kwargs):
            raise RuntimeError("surprise")

        code, text = self.run_main(run)
        doc = json.loads(text)
        self.assertFalse(doc["ok"])
        self.assertIn("RuntimeError", doc["problems"][0])
        self.assertEqual(code, 0)


class StandardLibraryOnlyTests(unittest.TestCase):
    """closure_check runs in the plain AlmaLinux base, which has no PyYAML (and no other package)."""

    def test_it_imports_with_yaml_blocked(self):
        code = ("import sys\n"
                "sys.modules['yaml'] = None\n"
                "sys.path.insert(0, %r)\n"
                "import closure_check\n"
                "print('imported')\n") % os.path.join(HERE, "..")
        done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "imported")

    def test_every_import_is_in_the_standard_library(self):
        import ast
        with open(os.path.join(HERE, "..", "closure_check.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import")
                names.add((node.module or "").split(".")[0])
        self.assertTrue(names)
        # layers and oci are the station's copies of the release build's readers; they sit beside the script.
        self.assertEqual(sorted(names - set(sys.stdlib_module_names)), ["layers", "oci"])
        for local in ("import_bundle", "store", "archive", "make_test_bundle", "yaml"):
            self.assertNotIn(local, names)

    def test_the_copied_readers_are_standard_library_too(self):
        """closure_check imports layers and oci, which sit beside it in the image (and in the closure
        container, where the script's own folder is on sys.path). They must need nothing else."""
        import ast
        for name in ("layers.py", "oci.py"):
            with open(os.path.join(HERE, "..", name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    names.add((node.module or "").split(".")[0])
            self.assertEqual(sorted(n for n in names if n not in sys.stdlib_module_names and n != "oci"), [], name)

    def test_the_script_run_by_path_finds_its_readers_beside_it(self):
        """The wrapper runs /opt/import/opt/import/bin/closure_check.py with the working folder elsewhere.
        Python puts the script's own folder on sys.path, so `import layers` works. Run it from another
        folder, with a copy in a folder that holds only the three files."""
        with tempfile.TemporaryDirectory() as where, tempfile.TemporaryDirectory() as elsewhere:
            for name in ("closure_check.py", "layers.py", "oci.py"):
                shutil.copyfile(os.path.join(HERE, "..", name), os.path.join(where, name))
            done = subprocess.run([sys.executable, os.path.join(where, "closure_check.py")], cwd=elsewhere,
                                  capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        doc = json.loads(done.stdout)
        self.assertFalse(doc["ok"])
        self.assertIn("usage", doc["problems"][0])


@unittest.skipUnless(os.environ.get("SC_REAL_DNF") == "1", "needs real dnf: the closure target sets SC_REAL_DNF=1")
class RealDnfTests(unittest.TestCase):
    """Real dnf in the base image, with no network. The fixture repos are served by
    `python3 -m http.server` on 127.0.0.1, laid out as the store lays them out:
    /repository/raw-hosted/repos/<bundle>/<catalog>/. So `--repofrompath`, the store-URL prefix rule and
    the option list all run for real. The TLS part (`sslcacert`) is not run: the server speaks plain HTTP.

    The baselines are real too. Each is an OCI archive whose layer holds an rpm database, and the real
    `rpm` reads it and the real dnf solves against it with `--installroot`. The "plain" database is a copy
    of the base's own. The "with pkg-d" one is that copy plus pkg-d (`rpm --root R -i --justdb --nodeps`),
    which provides `missing-dep`. pkg-c, in repo-open, requires `missing-dep`, and no repo provides it. So
    pkg-c resolves only against the baseline that holds pkg-d."""

    RPM_DB = "/usr/lib/sysimage/rpm"

    @classmethod
    def read_db(cls, folder):
        files = {}
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not name.endswith("-shm"):
                with open(path, "rb") as fh:
                    files[name] = fh.read()
        return files

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="closure-real-")
        cls.web = os.path.join(cls.root, "web")
        cls.server = None
        cls.db = {"plain": cls.read_db(cls.RPM_DB)}
        # Copy the base's database into a root, add pkg-d to it without running anything, read it back.
        fake_root = os.path.join(cls.root, "with-d")
        os.makedirs(os.path.join(fake_root, "usr", "lib", "sysimage"))
        shutil.copytree(cls.RPM_DB, os.path.join(fake_root, RPMDB), ignore=shutil.ignore_patterns("*-shm"))
        subprocess.run(["rpm", "--root", fake_root, "-i", "--justdb", "--nodeps", "--noscripts",
                        os.path.join(FIXTURES, "pkg-d-1.0-1.noarch.rpm")], check=True, capture_output=True)
        cls.db["with pkg-d"] = cls.read_db(os.path.join(fake_root, RPMDB))

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.terminate()
            cls.server.wait()
        shutil.rmtree(cls.root, ignore_errors=True)

    def serve(self, catalog, source):
        """Put the fixture repo `source` at /repository/raw-hosted/repos/<bundle>/<catalog>/ and serve it."""
        where = os.path.join(self.web, "repository", "raw-hosted", "repos", BUNDLE, catalog)
        shutil.copytree(os.path.join(FIXTURES, source), where)
        self.addCleanup(shutil.rmtree, where, ignore_errors=True)
        if not self.server:
            import socket
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]
            self.__class__.server = subprocess.Popen(
                [sys.executable, "-m", "http.server", str(self.port), "--bind", "127.0.0.1", "--directory", self.web],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.__class__.url = "http://127.0.0.1:%d" % self.port
            import time
            for _ in range(50):
                try:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)

    def media(self, catalog, source, baselines=("plain",)):
        """A bundle with one repo and one real baseline per entry of `baselines` ("plain" or "with pkg-d")."""
        bundle = make_media(self, repos=(catalog,), source=source, baselines=0)
        for n, kind in enumerate(baselines, 1):
            add_baseline(bundle, n, files=self.db[kind])
        _, cache = make_scratch(self)
        return bundle, cache

    def test_closed_repo_passes(self):
        self.serve("test-rpm", "repo-closed")
        bundle, cache = self.media("test-rpm", "repo-closed")
        problems = closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(problems, [])

    def test_missing_dependency_is_named(self):
        """A dependency in neither the baseline nor the repos fails, and the problem names it."""
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open")
        problems = closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("missing-dep", problems[0])
        self.assertIn(label_of(1), problems[0])

    def test_a_dependency_only_the_baseline_has_resolves(self):
        """The live fault: jq needed libonig, which only the bootc image had. Here pkg-c needs missing-dep,
        which only the baseline's rpm database (not any repo) provides."""
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open", baselines=("with pkg-d",))
        problems = closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(problems, [])

    def test_the_baseline_that_lacks_the_dependency_is_the_one_named(self):
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open", baselines=("with pkg-d", "plain"))
        problems = closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(label_of(2), problems[0])
        self.assertIn("missing-dep", problems[0])
        self.assertLessEqual(len(problems[0]), closure_check.PROBLEM_MAX)

    def test_every_baseline_is_solved_for_real(self):
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open", baselines=("with pkg-d", "with pkg-d"))
        seen = []

        def spy(argv, **kwargs):
            if argv[0] == "dnf":
                seen.append(argv)
            return subprocess.run(argv, **kwargs)

        self.assertEqual(closure_check.check(bundle, BUNDLE, self.url, CA, cache, run=spy), [])
        self.assertEqual(len(seen), 2)
        for argv in seen:
            self.assertEqual(argv[argv.index("--releasever") + 1], "10.3", "read by real rpm from the baseline")

    def test_the_roots_are_removed(self):
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open", baselines=("with pkg-d", "plain"))
        closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(roots_left(os.path.dirname(cache)), [])

    def test_a_repo_the_store_does_not_serve_is_a_problem(self):
        self.serve("other-repo", "repo-closed")
        bundle, cache = self.media("test-rpm", "repo-closed")
        problems = closure_check.check(bundle, BUNDLE, self.url, CA, cache)
        self.assertEqual(len(problems), 1, problems)

    def test_the_urls_dnf_prints_are_in_the_store(self):
        self.serve("test-rpm", "repo-closed")
        bundle, cache = self.media("test-rpm", "repo-closed")
        seen = []

        def spy(argv, **kwargs):
            done = subprocess.run(argv, **kwargs)
            if argv[0] == "dnf":
                seen.extend(done.stdout.decode().splitlines())
            return done

        self.assertEqual(closure_check.check(bundle, BUNDLE, self.url, CA, cache, run=spy), [])
        urls = [ln for ln in seen if ln.startswith("http")]
        self.assertEqual(len(urls), 2, seen)
        for url in urls:
            self.assertTrue(urllib.parse.unquote(url).startswith(self.url + "/repository/raw-hosted/repos/" + BUNDLE + "/"))

    def test_main_over_real_dnf(self):
        self.serve("test-rpm", "repo-open")
        bundle, cache = self.media("test-rpm", "repo-open")
        done = subprocess.run([sys.executable, os.path.join(HERE, "..", "closure_check.py"), bundle, BUNDLE,
                               self.url, CA, cache], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        doc = json.loads(done.stdout)
        self.assertFalse(doc["ok"])
        self.assertIn("missing-dep", doc["problems"][0])


if __name__ == "__main__":
    unittest.main()
