"""Turn a folder of RPMs into a yum repository, with the vendor's metadata (story P1-F6-S2).

A bundle holds some of a vendor repository's RPMs in `repos/<catalog>/Packages/`. `build_repo` makes
the repository's own metadata with `createrepo_c`, then adds the two files the vendor publishes
beside it, with `modifyrepo_c`:

- `updateinfo`: the advisory list, cut down by `updateinfo.filter_updateinfo` to the packages that are
  in the folder. A person reading it never meets an advisory for a package the bundle lacks.
- `modules`: the module list, copied as it came. dnf on the target reads it to apply module rules, and
  the build never reads inside it. So there is no "modules not supported" error.

`metadata` is a list of rows `{"type": "updateinfo" | "modules", "path": <fetched file>}`. The file can
be plain, gzip, xz or zstd; `updateinfo.read` opens any of them. `types` limits the advisory types
kept (`None` keeps all). `run` is `subprocess.run`-shaped, so tests can fake it. A tool that fails, or
an updateinfo file that is not valid, raises `BuildError("REPO_UNREADABLE", ...)`.

Python 3.12, standard library only.
"""
import lzma
import os
import tempfile
import zlib

import build_errors
import updateinfo

# The only metadata types a lock row can have (resolve.METADATA_TYPES), and the name each file is
# given. modifyrepo_c names the entry in repodata after the file, so the name matters.
_FILE_NAMES = {"updateinfo": "updateinfo.xml", "modules": "modules.yaml"}


def _fail(msg):
    return build_errors.BuildError("REPO_UNREADABLE", msg)


def _run_tool(run, argv):
    done = run(argv, capture_output=True, check=False)
    if done.returncode != 0:
        detail = done.stderr
        detail = detail.decode("utf-8", "replace") if isinstance(detail, bytes) else (detail or "")
        raise _fail("%s failed (exit %d): %s" % (argv[0], done.returncode, detail.strip()[-300:]))


def _rpm_names(packages):
    if not os.path.isdir(packages):
        raise _fail("there is no Packages folder at %s" % packages)
    return sorted(n for n in os.listdir(packages) if n.endswith(".rpm"))


def build_repo(dir, metadata, types, run):
    """Make `dir` a repository (`dir/Packages/*.rpm` in, `dir/repodata/` out).

    Returns `{"advisories": [kept advisory IDs, in file order], "packages": <rpm count>}`.
    """
    names = _rpm_names(os.path.join(dir, "Packages"))
    wanted = {}
    for row in metadata:
        if row.get("type") not in _FILE_NAMES:
            raise ValueError("unknown metadata type %r" % (row.get("type"),))
        wanted[row["type"]] = row["path"]
    _run_tool(run, ["createrepo_c", "--quiet", dir])
    advisories = []
    # The staging folder is outside `dir`, so nothing but repodata is added to the repository.
    with tempfile.TemporaryDirectory() as staging:
        for kind in ("updateinfo", "modules"):  # a fixed order, so a rebuild gives the same repomd
            if kind not in wanted:
                continue
            try:
                data = updateinfo.read(wanted[kind], run)
                if kind == "updateinfo":
                    data, advisories = updateinfo.filter_updateinfo(data, set(names), types)
            except (ValueError, OSError, EOFError, lzma.LZMAError, zlib.error) as err:
                # OSError covers gzip.BadGzipFile; EOFError a truncated gzip or xz; zlib.error bad gzip data.
                raise _fail("cannot read the %s file %s: %s" % (kind, os.path.basename(wanted[kind]), err))
            path = os.path.join(staging, _FILE_NAMES[kind])
            with open(path, "wb") as f:
                f.write(data)
            _run_tool(run, ["modifyrepo_c", "--mdtype", kind, path, os.path.join(dir, "repodata")])
    return {"advisories": advisories, "packages": len(names)}
