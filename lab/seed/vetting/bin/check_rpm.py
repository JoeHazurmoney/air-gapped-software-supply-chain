"""Checks for `rpm` catalog entries: the pinned key, each package, and the repo metadata (P1-F4-S1).

One group is every rpm item of one product in a drop. The checks use only the key the
catalog pins, and the key file is the DMZ's evidence copy, so it is proven first: it must hold
exactly one primary key, and that key's fingerprint must equal the catalog's pin.
Each group gets its own empty rpm database and its own GNUPGHOME inside `ctx.workdir`.
An entry may also pin a separate key for the repository metadata (`metadata_gpg_fingerprint`).
That key is proven the same way and goes in a second GNUPGHOME, and it alone verifies repomd.xml.
A package is deleted as soon as its checks are done, so a whole repo never fills the disk.
A bad file is a `failed` Check (a verdict). A tool that will not run is a ToolError (a fault).
Python 3.12, standard library only.
"""
import os
import posixpath
import shutil
import xml.etree.ElementTree as ET

import check_raw
import evidence
import match
import primary
from tools import (RPM_QF, RpmQueryOutput, ToolError, parse_gpg_status, parse_rpm_query,
                   parse_rpmkeys, primary_fingerprints)
from verdict import Check, FAILED, NOT_CHECKABLE, PASSED

REPOMD_TYPES = ("repomd", "repomd-signature")
DATA_TYPES = ("primary", "updateinfo", "modules")
_NS = "{http://linux.duke.edu/metadata/repo}"


def _nc(code, name, detail):
    return Check(name, NOT_CHECKABLE, code, detail)


def _must_run(tools, argv, what):
    rc, _, _ = tools.run(argv)
    if rc != 0:
        raise ToolError("%s failed (exit %d)" % (what, rc))


def _repomd_sums(path):
    """repomd.xml -> {file name: sha256 it lists}."""
    sums = {}
    for data in ET.parse(path).getroot().iter(_NS + "data"):
        loc, ck = data.find(_NS + "location"), data.find(_NS + "checksum")
        if loc is not None and ck is not None and ck.get("type") == "sha256":
            sums[posixpath.basename(loc.get("href", ""))] = (ck.text or "").strip().lower()
    return sums


def _kind(item):
    rec = item.record or {}
    if "nevra" in rec:
        return "package"
    return rec.get("metadata_type")


def is_whole_repo(entry):
    """True when the entry takes every package its repository's signed primary.xml lists."""
    source = entry.get("source")
    return isinstance(source, dict) and source.get("whole_repo") is True


def _listed_packages(entry):
    """The entry's package list, or None when it has none (a whole-repo entry has none)."""
    source = entry.get("source")
    packages = source.get("packages") if isinstance(source, dict) else None
    return packages if isinstance(packages, list) else None


class PrimaryProblem(str):
    """Why a whole-repo group has no primary index: the code, with a detail for the audit record."""

    def __new__(cls, code, detail):
        self = super().__new__(cls, code)
        self.detail = detail
        return self


_PRIMARY_DETAIL = {
    "NO_PRIMARY": "the group has no verified primary.xml, so no package can be matched",
    "DECOMPRESS_UNSUPPORTED": "the verified primary.xml is in a format this image cannot read",
}


def _by_nevra(index):
    """parse_primary's index -> the same entries keyed by the catalog's NEVRA spelling."""
    out = {}
    for (name, epoch, version, release, arch), found in index.items():
        if None not in (name, version, release, arch):
            out[match.nevra_string(name, epoch, version, release, arch)] = found
    return out


def _cut(text, size=130):
    """Text that primary.xml chose, cut short before it goes into a detail."""
    return str(text)[:size]


def _whole_repo_match(item, nevra, primary_index):
    if isinstance(primary_index, str):
        return match.not_checkable(str(primary_index), getattr(primary_index, "detail", None)
                                   or _PRIMARY_DETAIL.get(primary_index, "no usable primary.xml"))
    listed = primary_index.get(nevra)
    if listed is None:
        return match.failed("NOT_IN_CATALOG", "%s is not in the verified primary.xml" % nevra)
    if listed.get("checksum_type", "sha256") != "sha256":
        return match.failed("NOT_IN_CATALOG", "primary.xml lists %s for %s as a %s checksum; only sha256 "
                            "is compared" % (_cut(listed.get("sha256")), nevra, _cut(listed.get("checksum_type"), 20)))
    if listed.get("sha256") != item.sha256:
        return match.failed("NOT_IN_CATALOG", "%s: primary.xml lists sha256 %s, the file is %s"
                            % (nevra, _cut(listed.get("sha256")), item.sha256))
    return match.passed(item.product_id, "nevra", nevra, "%s is in the verified primary.xml with the "
                        "file's sha256" % nevra)


def rpm_match(item, entry, nevra, primary_index):
    """The `catalog-match` check for a package, a repomd file or a file that does not belong.

    `nevra` is the one in the package's signed header, or None when the signature did not pass.
    The record's own `nevra` and `product_id` are labels from the DMZ: they must agree with the
    header, and they never decide the match. `primary_index` is for whole-repo entries: the
    group's verified primary.xml as {nevra: {"sha256", ...}}, or a code string (NO_PRIMARY,
    DECOMPRESS_UNSUPPORTED) when there is none. A subset entry ignores it.
    """
    kind = _kind(item)
    entry_id = item.product_id
    if kind == "package":
        packages, whole = _listed_packages(entry), is_whole_repo(entry)
        if (packages is not None) == whole:  # neither shape, or both
            return match.not_checkable("BAD_ENTRY", "an rpm entry needs source.packages or "
                                       "source.whole_repo: true, and not both")
        if nevra is None:
            return match.not_checkable("UNTRUSTED_HEADER", "the package signature did not pass, "
                                       "so its header says nothing")
        said = (item.record or {}).get("nevra")
        if said != nevra:
            return match.failed("RECORD_MISMATCH", "the record says %s; the signed header says %s"
                                % (said, nevra))
        if whole:
            return _whole_repo_match(item, nevra, primary_index)
        if nevra in packages:
            return match.passed(entry_id, "nevra", nevra, "%s is one of the entry's packages" % nevra)
        return match.failed("NOT_IN_CATALOG", "%s is signed by the pinned key but not in %s's packages"
                            % (nevra, entry_id))
    name = posixpath.basename(item.path)
    if kind in REPOMD_TYPES and name == {"repomd": "repomd.xml", "repomd-signature": "repomd.xml.asc"}[kind]:
        return match.passed(entry_id, "metadata", kind, "%s is the repository's %s file" % (name, kind))
    return match.failed("NOT_IN_CATALOG", "an rpm entry names packages and repository metadata only")


def check_rpm_group(items, entry, ctx):
    """The group's items -> {item path: [Check, ...]}. The `key` check is first for each."""
    out = {i.path: [] for i in items}
    pin = str((entry.get("verification") or {}).get("gpg_fingerprint", "")).replace(" ", "").upper()

    def everyone(check):
        for i in items:
            out[i.path].append(check)
        return out

    if not pin:
        return everyone(_nc("NO_PIN", "key", "the catalog entry pins no gpg_fingerprint"))
    found = evidence.find(ctx.dm, items[0])
    if "gpg-key" not in found:
        return everyone(_nc("NO_EVIDENCE", "key", "the drop has no copy of the vendor's public key"))
    loaded = evidence.load(ctx.nexus, ctx.dm, found)
    key = loaded["gpg-key"]
    meta_pin = _clean_pin((entry.get("verification") or {}).get("metadata_gpg_fingerprint"))
    home = os.path.join(ctx.workdir, "rpm-gnupg")
    meta_home = os.path.join(ctx.workdir, "rpm-gnupg-meta")
    meta_keyfile = os.path.join(ctx.workdir, "rpm-meta-key.asc")
    root = os.path.join(ctx.workdir, "rpm-root")
    try:
        os.makedirs(home, mode=0o700)
        os.makedirs(root)
        keyfile = os.path.join(ctx.workdir, "rpm-key.asc")
        with open(keyfile, "wb") as f:
            f.write(key)
        rc, colons, _ = ctx.tools.run(["gpg", "--batch", "--homedir", home, "--show-keys",
                                       "--with-colons", keyfile])
        if rc != 0:
            raise ToolError("gpg --show-keys failed (exit %d)" % rc)
        fprs = primary_fingerprints(colons)
        if fprs != [pin]:
            return everyone(Check("key", FAILED, "KEY_MISMATCH",
                                  "the key file has primary key(s) %s; the catalog pins %s"
                                  % (", ".join(fprs) or "none", pin or "none")))
        keyed = Check("key", PASSED, None, "the key file's one primary key is the catalog pin %s" % pin)
        for i in items:
            out[i.path].append(keyed)
        _must_run(ctx.tools, ["rpmkeys", "--root", root, "--import", keyfile], "rpmkeys --import")
        _must_run(ctx.tools, ["gpg", "--batch", "--homedir", home, "--import", keyfile], "gpg --import")
        meta = _metadata_key(meta_pin, loaded.get("gpg-metadata-key"), meta_home, meta_keyfile, ctx)
        _packages_and_repodata(items, entry, out, pin, home, root, ctx, meta)
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(meta_home, ignore_errors=True)
        shutil.rmtree(root, ignore_errors=True)
        for name in ("rpm-key.asc", "rpm-meta-key.asc"):
            try:
                os.remove(os.path.join(ctx.workdir, name))
            except OSError:
                pass
    return out


def _clean_pin(value):
    return str(value or "").replace(" ", "").upper()


class MetaKey:
    """What the metadata key gives `_repomd_check`: the pin and home to verify with, or a Check that says why not."""

    def __init__(self, pin, home, problem=None):
        self.pin, self.home, self.problem = pin, home, problem


def _metadata_key(meta_pin, key, home, keyfile, ctx):
    """Prove the pinned metadata key and import it into its own home. -> MetaKey, or None when none is pinned."""
    if not meta_pin:
        return None
    if key is None:
        return MetaKey(meta_pin, home, _nc("NO_EVIDENCE", "repomd",
                                           "the drop has no copy of the repository metadata key"))
    os.makedirs(home, mode=0o700)
    with open(keyfile, "wb") as f:
        f.write(key)
    rc, colons, _ = ctx.tools.run(["gpg", "--batch", "--homedir", home, "--show-keys",
                                   "--with-colons", keyfile])
    if rc != 0:
        raise ToolError("gpg --show-keys failed (exit %d)" % rc)
    fprs = primary_fingerprints(colons)
    if fprs != [meta_pin]:
        return MetaKey(meta_pin, home, Check("repomd", FAILED, "KEY_MISMATCH",
                                             "the metadata key file has primary key(s) %s; the catalog pins %s"
                                             % (", ".join(fprs) or "none", meta_pin)))
    _must_run(ctx.tools, ["gpg", "--batch", "--homedir", home, "--import", keyfile], "gpg --import")
    return MetaKey(meta_pin, home)


def _packages_and_repodata(items, entry, out, pin, home, root, ctx, meta=None):
    from checks import fetch  # checks imports this module, so import it late

    fetched = []
    local_of = {}  # item path -> its local file, fetched once
    nevra = {}  # item path -> the NEVRA in its signed header, or None

    def get(i):
        if i.path not in local_of:
            local_of[i.path] = fetch(ctx, i.path, i.qpath, i.sha256, i.digests)
            fetched.append(local_of[i.path])
        return local_of[i.path]

    def drop(local):
        """Delete a fetched file now. Another item with the same bytes shares it, so it is fetched again if needed."""
        try:
            os.remove(local)
        except OSError:
            pass
        fetched[:] = [f for f in fetched if f != local]
        for path in [p for p, f in local_of.items() if f == local]:
            del local_of[path]

    try:
        # A skipped file (promoted, #143) is not checked as a package. Its repomd and data files are still read.
        by = {t: [i for i in items if _kind(i) == t and not (i.skipped and t == "package")]
              for t in ("package",) + REPOMD_TYPES + DATA_TYPES}
        # The repository metadata goes first: a whole-repo package is matched against its primary.xml.
        repomd = _repomd_check(by, pin, home, get, ctx, meta)
        for t in REPOMD_TYPES:
            for i in by[t]:
                out[i.path].append(repomd[0])
        data = {}
        for t in DATA_TYPES:
            for i in by[t]:
                data[i.path] = _data_check(i, repomd, get)
                out[i.path].append(data[i.path])
        primary_index = None
        if by["package"] and is_whole_repo(entry):
            primary_index = _primary_index(by["primary"], data, get)
        for i in by["package"]:
            local = get(i)
            rc, stdout, _ = ctx.tools.run(["rpmkeys", "--root", root, "-Kv", local])
            state = parse_rpmkeys(rc, stdout)
            nevra[i.path] = None
            if state == "ok":
                out[i.path].append(Check("package-signature", PASSED, None,
                                         "rpmkeys -Kv: signed by the pinned key"))
                # Read the header only now: it is the signed one, and no unsigned file gets this far.
                rc, stdout, _ = ctx.tools.run(["rpm", "--root", root, "-qp", "--qf", RPM_QF, local])
                try:
                    nevra[i.path] = match.nevra_string(*parse_rpm_query(rc, stdout))
                except RpmQueryOutput as err:
                    out[i.path].append(Check("package-header", FAILED, "CORRUPT_RPM",
                                             "the signed header is not a package header (%s)" % err))
            elif state == "corrupt":
                out[i.path].append(Check("package-signature", FAILED, "CORRUPT_RPM",
                                         "rpmkeys -Kv cannot read this file as an rpm package"))
            else:
                out[i.path].append(Check("package-signature", FAILED, "SIGNATURE_INVALID",
                                         "rpmkeys -Kv says %s: not signed by the pinned key, or damaged"
                                         % state.upper()))
            drop(local)  # a whole repo is many gigabytes: keep one package on disk at a time
        for i in items:
            if i.skipped:
                continue
            if _kind(i) not in ("package",) + REPOMD_TYPES + DATA_TYPES:
                out[i.path].append(_nc("METHOD_NOT_SUPPORTED", "rpm-file",
                                       "no check for a %s file in an rpm drop" % _kind(i)))
            if i.path in data:
                out[i.path].append(match.from_check(data[i.path], i.product_id, "metadata",
                                                    posixpath.basename(i.path)))
            else:
                out[i.path].append(rpm_match(i, entry, nevra.get(i.path), primary_index))
    finally:
        for local in fetched:
            try:
                os.remove(local)
            except OSError:
                pass


def _primary_index(primaries, data, get):
    """The group's verified primary.xml as {nevra: {...}}, or a PrimaryProblem (a code string)."""
    good = [i for i in primaries if data[i.path].result == PASSED]
    if len(good) != 1:
        return PrimaryProblem("NO_PRIMARY", "%d primary.xml file(s) passed the repodata check; exactly one "
                              "is needed" % len(good))
    try:
        return _by_nevra(primary.parse_primary(get(good[0]), posixpath.basename(good[0].path)))
    except primary.Unsupported as err:
        return PrimaryProblem("DECOMPRESS_UNSUPPORTED", str(err))
    except primary.Invalid as err:
        return PrimaryProblem("NO_PRIMARY", ("the verified primary.xml cannot be read: %s" % err)[:300])


def _repomd_check(by, pin, home, get, ctx, meta=None):
    """-> (the repomd Check, the local repomd.xml path or None).

    With a pinned metadata key (`meta`), only that key and its home are used. Without one, the package
    key and home are used, as before.
    """
    if not by["repomd"]:
        return _nc("NO_REPOMD", "repomd", "the drop has no repomd.xml"), None
    if len(by["repomd"]) > 1 or len(by["repomd-signature"]) > 1:
        return _nc("MULTIPLE_REPOMD", "repomd",
                   "the group has more than one repomd.xml or repomd.xml.asc, so none is trusted"), None
    if not by["repomd-signature"]:
        return _nc("NO_VENDOR_SIGNATURE", "repomd", "the drop has no repomd.xml.asc"), None
    if meta is not None:
        if meta.problem is not None:
            return meta.problem, None
        pin, home = meta.pin, meta.home
    repomd, asc = get(by["repomd"][0]), get(by["repomd-signature"][0])
    rc, stdout, _ = ctx.tools.run(["gpg", "--batch", "--homedir", home, "--status-fd", "1",
                                   "--verify", asc, repomd])
    state = parse_gpg_status(stdout, pin)
    if state == "valid":
        return Check("repomd", PASSED, None, "repomd.xml.asc verifies with the pinned key"), repomd
    if state == "bad":
        return Check("repomd", FAILED, "SIGNATURE_INVALID",
                     "repomd.xml.asc does not match repomd.xml (gpg says BADSIG)"), None
    if state in ("expired", "revoked"):
        return Check("repomd", FAILED, "SIGNATURE_INVALID",
                     "repomd.xml.asc is signed by the pinned key, but that key is %s" % state), None
    return _nc("UNPINNED_REPO_KEY", "repomd",
               "repomd.xml.asc is signed by a key the catalog does not pin"), None


def _data_check(item, repomd, get):
    check, repomd_path = repomd
    if check.result != PASSED:
        return Check("repodata", check.result, check.code, "repomd.xml: " + check.detail)
    name = posixpath.basename(item.path)
    try:
        want = _repomd_sums(repomd_path).get(name)
    except ET.ParseError:
        return Check("repodata", FAILED, "REPODATA_MISMATCH", "repomd.xml is not valid XML")
    got = check_raw.sha256_of(get(item))
    if want == got:
        return Check("repodata", PASSED, None, "sha256 equals the checksum repomd.xml lists")
    return Check("repodata", FAILED, "REPODATA_MISMATCH",
                 "repomd.xml lists %s for %s; actual %s" % (want or "nothing", name, got))
