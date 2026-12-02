"""The closure check of the import station (story P1-F7-S2, #159).

    closure_check.py <bundle_dir> <bundle> <store_url> <ca_path> <cachedir>

It runs in a second container, started by the host wrapper when the import asks for it. That is the plain
AlmaLinux base image, so this file uses the standard library only: the base has no PyYAML. It also imports
`layers` and `oci`, the station's byte-for-byte copies of the release build's readers. They sit beside this
file, and Python puts the script's own folder on sys.path, so the import works wherever the folder is mounted.

It proves that the bundle's RPM repos install. With every other repo off, dnf must find every package of
the bundle in the bundle's own repos as the store serves them. It must find every dependency there or in the
baseline.
The repos are read in the store, over TLS, at `<store_url>/repository/raw-hosted/repos/<bundle>/<catalog>/`,
with GPG on and the bundle's own key (`raw/gpg-keys/<catalog>.asc`). Reading them there also shows that the
store serves what it holds.

The baseline is each bootc image in the bundle, and not this container's own rpm database. A bootc image
holds packages that the repos do not (jq needs oniguruma, which only the image ships). The pilots are bootc
hosts built from those images, so that is the set a package finds installed. This is how the release build
proves closure, in `build_bundle.py` `close_over`. An image is a baseline when it is an OCI archive under
`images/<catalog>/` whose config has the label `containers.bootc` set to "1". For each one, the rpm database
(`usr/lib/sysimage/rpm`) is unpacked from its layers into a fresh folder beside the dnf cache. Then dnf runs
with `--installroot` on that folder and `--releasever` read from it. The folder is removed afterwards. The
container's own database does not matter for the solve.

The bundle's `images/` folder is found by listing it, and not from `bundle-manifest.json`. VERIFY has
already checked every file against BUNDLE-MANIFEST, and refused an image archive that the lock does not
name. So a listing holds exactly the lock's images. The folder name is the catalog, and the file name
`<16 hex>.oci-archive.tar` is the first 16 hex of the image digest, and the form comes from the suffix.
That is all the manifest would add.

`dnf download --resolve --url` downloads nothing. So closure proves the dependencies and the serving, and
not the package signatures. The real signature check happens at install, on the pilot (P1-F8-S1).

The solver options follow `proofs.closure` in lab/seed/release/bin/proofs.py: `--installroot`, `--releasever`,
`reposdir=/dev/null`, `module_hotfixes=1` and `download --resolve --url`. The repos are the store's, not
`file://` paths, and they are checked over TLS and GPG.

A baseline that fails to read, or whose solve fails, is a problem. The problem starts with the baseline's
short name in brackets, `[<catalog>-<16 hex>]`, so the record says which image lacks the dependency. Every
baseline is tried. An image that is not bootc is not a baseline. No baseline at all is a problem too.

`main` prints one JSON line, `{"ok": bool, "problems": [...]}`, and exits 0 whatever the verdict, so the
wrapper never stops on a verdict. An empty `problems` list means closed.
"""
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import urllib.parse

import layers
import oci

# The import station cuts a problem to 200 characters when it writes the record. A dnf failure is built to
# fit that, so the cut never drops the end of dnf's text, where the missing capability is named.
PROBLEM_MAX = 200
# dnf has a long metadata fetch to do over a slow disk; a stuck run is a problem, not a hang.
DNF_TIMEOUT = 1500
RPM_TIMEOUT = 300
CATALOG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
ARCHIVE_RE = re.compile(r"([0-9a-f]{16})\.oci-archive\.tar")
URL_LINE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
# The same two values as build_bundle.py: the label that marks a bootc image, and the folder the layers
# are read for. The prefix has no leading slash and is cleaned by layers.
BASELINE_LABEL = "containers.bootc"
BASELINE_PREFIX = "usr/lib/sysimage/rpm/"


def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _tail(done, room):
    """The last `room` characters dnf or rpm printed (stdout, then stderr), or fewer."""
    return (_text(done.stdout) + _text(done.stderr)).strip()[-room:] if room > 0 else ""


def _with_tail(prefix, done):
    """`prefix` and as much of the end of the output as fits, so the whole problem is PROBLEM_MAX or fewer."""
    return prefix + _tail(done, PROBLEM_MAX - len(prefix))


def _repos(bundle_dir):
    """The folders under `<bundle_dir>/repos/` that hold `repodata/repomd.xml`, sorted by name."""
    base = os.path.join(bundle_dir, "repos")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [n for n in names if os.path.isfile(os.path.join(base, n, "repodata", "repomd.xml"))]


def _package_names(bundle_dir, repos, run, problems):
    """The package names of every rpm file in the repos, from the files on the media."""
    names = set()
    for repo in repos:
        packages = os.path.join(bundle_dir, "repos", repo, "Packages")
        try:
            files = sorted(os.path.join(packages, n) for n in os.listdir(packages) if n.endswith(".rpm"))
        except OSError:
            files = []
        if not files:
            continue
        try:
            done = run(["rpm", "-qp", "--qf", "%{NAME}\\n"] + files, capture_output=True, check=False,
                       timeout=RPM_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as err:
            problems.append("rpm could not run on the packages of repo %s (%s)" % (repo, type(err).__name__))
            return []
        if done.returncode != 0:
            problems.append(_with_tail("rpm could not read the packages of repo %s: " % repo[:60], done))
            return []
        names.update(ln.strip() for ln in _text(done.stdout).splitlines() if ln.strip())
    return sorted(names)


def _inside_store(url, store_url, bundle):
    """True when `url`, once unquoted and normalised, is a path under the bundle's folder in the store."""
    want = urllib.parse.urlsplit(store_url)
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme, parts.netloc) != (want.scheme, want.netloc) or parts.query or parts.fragment:
        return False
    root = posixpath.normpath(want.path.rstrip("/") + "/repository/raw-hosted/repos/" + bundle)
    path = posixpath.normpath(urllib.parse.unquote(parts.path))
    return path.startswith(root + "/")


def _tag(label, text):
    """A problem for one baseline: its short name in brackets, then `text`, cut to PROBLEM_MAX."""
    return ("[%s] %s" % (label, text))[:PROBLEM_MAX]


def _baselines(bundle_dir, problems):
    """The bootc baselines in the bundle: `[(label, archive path)]`, sorted by catalog and file name.

    The label is `<catalog>-<first 16 hex of the digest>`, as the release build names its closure folders.
    A config that cannot be read is a problem and the image is skipped, so the others are still tried.
    """
    base = os.path.join(bundle_dir, "images")
    try:
        catalogs = sorted(os.listdir(base))
    except OSError:
        return []
    found = []
    for catalog in catalogs:
        if not CATALOG_RE.fullmatch(catalog):
            continue
        try:
            names = sorted(os.listdir(os.path.join(base, catalog)))
        except OSError:
            continue
        for name in names:
            m = ARCHIVE_RE.fullmatch(name)
            if not m:
                continue  # a Docker v2 image (.dir.tar) has no OCI config, and no bootc image is one
            label = "%s-%s" % (catalog, m.group(1))
            path = os.path.join(base, catalog, name)
            try:
                config = oci.read_config(path)
            except (ValueError, OSError) as err:
                problems.append(_tag(label, "cannot read the image config: %s" % str(err)[:100]))
                continue
            inner = config.get("config")
            labels = inner.get("Labels") if isinstance(inner, dict) else None
            if isinstance(labels, dict) and labels.get(BASELINE_LABEL) == "1":
                found.append((label, path))
    return found


def _unpack(label, path, root, run):
    """Unpack the baseline's rpm database into `root`. Returns `(releasever, problem)`; one of them is None."""
    try:
        os.makedirs(root)
        layers.extract_prefix(path, BASELINE_PREFIX, root, run)
        layers.baseline_package_count(root, run)
        return layers.baseline_releasever(root, run), None
    except (ValueError, OSError, subprocess.SubprocessError) as err:
        return None, _tag(label, "cannot read the baseline's rpm database: %s" % str(err)[:100])


def _solve(label, root, releasever, cmd_options, names, store_url, bundle, run):
    """Run dnf against one baseline. Returns its problems."""
    cmd = ["dnf", "--installroot", root, "--releasever", releasever] + cmd_options
    try:
        done = run(cmd + ["download", "--resolve", "--url"] + names, capture_output=True, check=False,
                   timeout=DNF_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [_tag(label, "dnf ran too long (more than %d seconds) and was stopped" % DNF_TIMEOUT)]
    except (OSError, subprocess.SubprocessError) as err:
        return [_tag(label, "dnf could not run (%s)" % type(err).__name__)]
    if done.returncode != 0:
        return [_with_tail("[%s] dnf could not resolve (exit %d): " % (label, done.returncode), done)]

    urls = [ln.strip() for ln in _text(done.stdout).splitlines() if URL_LINE.fullmatch(ln.strip())]
    if not urls:
        return [_tag(label, "dnf listed no package to download, so nothing was proven")]
    return [_tag(label, "dnf would fetch %s, which is not in the bundle's folder in the store" % url[:100])
            for url in urls if not _inside_store(url, store_url, bundle)]


def check(bundle_dir, bundle, store_url, ca_path, cachedir, run=subprocess.run):
    """The problems that stop the bundle's repos from installing. An empty list means closed.

    Each baseline's root goes in `cachedir`'s parent, the shared scratch folder, and is removed after its solve.
    """
    problems = []
    store_url = store_url.rstrip("/")
    repos = _repos(bundle_dir)
    if not repos:
        return ["the bundle has no repo with repodata/repomd.xml"]
    odd = [r for r in repos if not CATALOG_RE.fullmatch(r)]
    if odd:
        return ["a repo folder is not a catalog id: %s" % odd[0][:100]]
    keys = {}
    for repo in repos:
        key = os.path.join(bundle_dir, "raw", "gpg-keys", repo + ".asc")
        if not os.path.isfile(key):
            problems.append("repo %s has no GPG key at raw/gpg-keys/%s.asc" % (repo, repo))
        keys[repo] = key
    if problems:
        return problems

    names = _package_names(bundle_dir, repos, run, problems)
    if problems:
        return problems
    if not names:
        return ["the repos hold no package to check"]
    bad = [n for n in names if n.startswith("-")]
    if bad:
        return ["a package name looks like an option: %s" % bad[0][:100]]

    baselines = _baselines(bundle_dir, problems)
    if not baselines and not problems:
        return ["the bundle has no bootc baseline image"]

    options = ["--setopt=reposdir=/dev/null", "--setopt=cachedir=%s" % cachedir]
    for i, repo in enumerate(repos):
        options += ["--repofrompath=r%d,%s/repository/raw-hosted/repos/%s/%s/" % (i, store_url, bundle, repo),
                    "--setopt=r%d.module_hotfixes=1" % i,
                    "--setopt=r%d.sslcacert=%s" % (i, ca_path),
                    "--setopt=r%d.gpgcheck=1" % i,
                    "--setopt=r%d.gpgkey=file://%s" % (i, keys[repo])]

    scratch = os.path.dirname(os.path.abspath(cachedir))
    for label, path in baselines:
        root = os.path.join(scratch, "closure-" + label)
        shutil.rmtree(root, ignore_errors=True)  # one an earlier, stopped run left behind
        try:
            releasever, problem = _unpack(label, path, root, run)
            if problem:
                problems.append(problem)
                continue
            problems += _solve(label, root, releasever, options, names, store_url, bundle, run)
        finally:
            shutil.rmtree(root, ignore_errors=True)
    return problems


def main(argv=None, run=subprocess.run):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) != 5:
            problems = ["usage: closure_check.py <bundle_dir> <bundle> <store_url> <ca_path> <cachedir>"]
        else:
            problems = check(*argv, run=run)
    except Exception as err:  # a verdict is always printed
        problems = ["closure_check failed: %s: %s" % (type(err).__name__, str(err)[:200])]
    print(json.dumps({"ok": not problems, "problems": problems}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
