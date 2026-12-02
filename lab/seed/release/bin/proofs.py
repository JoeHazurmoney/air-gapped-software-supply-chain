"""Proofs that a bundle's repositories work, made with dnf itself (story P1-F6-S2).

Two checks, each saved under `proofs/` in the bundle for a reader to see:

- `dnf_read`: dnf reads one repository the way a target will, and sees the packages and advisories the
  build says it put there. The count of packages must match, and every kept advisory must name at
  least one package. That is the evidence behind "a target's dnf reads the bundle".
- `closure`: starting from a bootc baseline's rpm database, dnf works out what installing every
  package of the bundle's repositories would need. Each file dnf would fetch must be a `file://` path
  inside the bundle. A missing dependency, or a download from anywhere else, fails the build.

Both run `dnf` with `--setopt=reposdir=/dev/null`, so no repository file on the build host can leak in
and only the `--repofrompath` repositories exist. #46's sizing runs dnf with the image's own repo
files; the bundle build differs on purpose, because it must prove the bundle stands alone. The cache
folder is passed in so a run shares nothing with another.

`module_hotfixes=1` is set on every bundle repository. The bundle ships the vendor's module list
unchanged, and dnf hides the RPMs of a module until a stream is enabled. Without the option a bare
read sees none of them, and the closure cannot resolve them. The proofs ask what is in the repository,
not which module stream a target picks.

Found by running dnf 4 in the release-tools image on a repository with an advisory and no installed
packages: `dnf updateinfo list`, `list --all` and `info <id>` print nothing, because dnf 4 shows only
advisories for installed packages. `dnf repoquery --advisories=<id>` lists the packages an advisory
covers whether or not they are installed, so it is the proof used here.

`run` is `subprocess.run`-shaped, so tests can fake it. Python 3.12, standard library only.
"""
import os
import posixpath
import re
from urllib.parse import unquote, urlsplit

import build_errors

_QF = "%{name}-%{epoch}:%{version}-%{release}.%{arch}"
_URL_LINE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S*")


def _text(data):
    return data.decode("utf-8", "replace") if isinstance(data, bytes) else (data or "")


def _tail(done):
    return _text(done.stderr).strip()[-300:]


def _file_url(path):
    return "file://" + os.path.abspath(path)


def dnf_read(repo_dir, expect_count, advisories, run, cachedir):
    """Have dnf read the repository at `repo_dir`. Returns `{"count", "advisories", "text"}`.

    `advisories` of the result maps each ID to the packages dnf lists for it. `text` is what to save
    under `proofs/`. A dnf failure, a different package count, or an advisory with no package is
    `BuildError("REPO_UNREADABLE", ...)`.
    """
    base = ["dnf", "-q", "--setopt=reposdir=/dev/null", "--setopt=cachedir=%s" % cachedir,
            "--repofrompath=b,%s" % _file_url(repo_dir), "--repo=b", "--setopt=b.module_hotfixes=1"]

    def query(*extra):
        done = run(base + ["repoquery"] + list(extra), capture_output=True, check=False)
        if done.returncode != 0:
            raise build_errors.BuildError("REPO_UNREADABLE", "dnf could not read %s (exit %d): %s"
                                          % (repo_dir, done.returncode, _tail(done)))
        return [ln.strip() for ln in _text(done.stdout).splitlines() if ln.strip()]

    rows = query("--qf", _QF)
    if len(rows) != expect_count:
        raise build_errors.BuildError("REPO_UNREADABLE", "dnf sees %d packages in %s, and the build put in %d"
                                      % (len(rows), repo_dir, expect_count))
    text = ["dnf repoquery of %s: %d packages" % (repo_dir, len(rows))] + ["  " + r for r in rows]
    found = {}
    for advisory in advisories:
        found[advisory] = query("--advisories=%s" % advisory, "--qf", _QF)
        if not found[advisory]:
            raise build_errors.BuildError("REPO_UNREADABLE", "dnf lists no package for advisory %s in %s"
                                          % (advisory, repo_dir))
        text.append("advisory %s:" % advisory)
        text += ["  " + r for r in found[advisory]]
    return {"count": len(rows), "advisories": found, "text": "\n".join(text) + "\n"}


def _package_names(repo_dirs, run):
    names = set()
    for repo in repo_dirs:
        packages = os.path.join(repo, "Packages")
        files = sorted(os.path.join(packages, n) for n in os.listdir(packages) if n.endswith(".rpm")) \
            if os.path.isdir(packages) else []
        if not files:
            continue
        done = run(["rpm", "-qp", "--qf", "%{NAME}\\n"] + files, capture_output=True, check=False)
        if done.returncode != 0:
            raise build_errors.BuildError("CLOSURE_FAILED", "rpm could not read the packages in %s: %s"
                                          % (repo, _tail(done)))
        names.update(ln.strip() for ln in _text(done.stdout).splitlines() if ln.strip())
    bad = sorted(n for n in names if n.startswith("-"))
    if bad:
        raise build_errors.BuildError("CLOSURE_FAILED", "a package name looks like an option: %s" % bad[0])
    return sorted(names)


def _inside_bundle(url, bundle_root):
    parts = urlsplit(url)
    if parts.scheme != "file" or parts.netloc:
        return False
    path = posixpath.normpath(unquote(parts.path))
    root = posixpath.normpath(bundle_root)
    return path.startswith(root.rstrip("/") + "/")


def closure(root, releasever, repo_dirs, bundle_root, run, cachedir):
    """Show that the bundle's repositories plus the baseline in `root` hold every package needed.

    `root` is a folder with the baseline's rpm database, and `releasever` its release. Returns
    `{"urls": [...], "text": ...}`. dnf failing (a missing dependency), or any URL that is not a
    `file://` path under `bundle_root`, is `BuildError("CLOSURE_FAILED", ...)`.
    """
    names = _package_names(repo_dirs, run)
    if not names:
        raise build_errors.BuildError("CLOSURE_FAILED", "the repositories hold no packages to check")
    cmd = ["dnf", "--installroot", root, "--releasever", releasever, "--setopt=reposdir=/dev/null",
           "--setopt=cachedir=%s" % cachedir]
    for i, repo in enumerate(repo_dirs):
        cmd += ["--repofrompath=r%d,%s" % (i, _file_url(repo)), "--setopt=r%d.module_hotfixes=1" % i]
    done = run(cmd + ["download", "--resolve", "--url"] + names, capture_output=True, check=False)
    out, err = _text(done.stdout), _text(done.stderr)
    if done.returncode != 0:
        raise build_errors.BuildError("CLOSURE_FAILED", "dnf could not resolve the packages (exit %d): %s"
                                      % (done.returncode, (out + err).strip()[-600:]))
    urls = [ln.strip() for ln in out.splitlines() if _URL_LINE.fullmatch(ln.strip())]
    for url in urls:
        if not _inside_bundle(url, bundle_root):
            raise build_errors.BuildError("CLOSURE_FAILED", "dnf would fetch %s, which is not inside the bundle" % url)
    return {"urls": urls, "text": out + err}
