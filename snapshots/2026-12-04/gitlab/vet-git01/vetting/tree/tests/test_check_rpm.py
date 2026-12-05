"""Tests for bin/check_rpm.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The fake tools print the Task 2 spike's real output (tests/fixtures). A few tests at the end
run the real gpg on the committed repomd.xml fixtures; they skip when gpg is not installed.
"""
import gzip
import hashlib
import io
import lzma
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import checks  # noqa: E402
import match  # noqa: E402
import primary  # noqa: E402
import drop_map as dmap  # noqa: E402
import nexus as tl_nexus  # noqa: E402
import tools as tl  # noqa: E402
from test_drop_map import FakeNexus as MapNexus, build_drop  # noqa: E402
from verdict import combine  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
ALMA_PIN = "EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572"
DROP = "drop-20261125-94-rpm"
P = "content/rpm/p/"
PKG, REPOMD, ASC = P + "jq.rpm", P + "repodata/repomd.xml", P + "repodata/repomd.xml.asc"
PRIMARY_DATA = b"the primary metadata"
PRIMARY = P + "repodata/%s-primary.xml.gz" % hashlib.sha256(PRIMARY_DATA).hexdigest()
JQ = "jq-1.7.1-13.el10_3.x86_64"
PACKAGES = [JQ, "gdbm-1:1.23-12.el10_0.x86_64", "hwdata-0.379-10.10.el10.noarch"]
ENTRY = {"id": "p", "ecosystem": "rpm", "verification": {"method": "gpg", "gpg_fingerprint": ALMA_PIN},
         "source": {"packages": PACKAGES}}


REPO_FPR = "F6403F6544A38863DAA0B6E03F01618A51312F3F"  # the key the verify-valid fixture names
REPO_ENTRY = {"id": "p", "ecosystem": "rpm", "verification": {"method": "gpg", "gpg_fingerprint": REPO_FPR},
              "source": {"packages": PACKAGES}}
REPO_COLONS = b"pub:-:4096:1:3F01618A51312F3F:1::::::::\nfpr:::::::::" + REPO_FPR.encode() + b":\n"


def fixture(*parts):
    with open(os.path.join(FIX, *parts), "rb") as f:
        return f.read()


def header_for(nevra, sourcerpm=True):
    """What `rpm -qp --qf RPM_QF` prints for this NEVRA (name-[epoch:]version-release.arch)."""
    m = re.fullmatch(r"(.+)-(?:(\d+):)?([^-]+)-([^-]+)\.([^.-]+)", nevra)
    name, epoch, version, release, arch = m.groups()
    src = "%s-%s-%s.src.rpm" % (name, version, release) if sourcerpm else "(none)"
    return ("\n".join([name, epoch or "0", version, release, arch, src]) + "\n").encode()


def repomd_listing(primary_name, checksum):
    return ('<?xml version="1.0"?>\n<repomd xmlns="http://linux.duke.edu/metadata/repo">\n'
            '  <data type="primary">\n    <checksum type="sha256">%s</checksum>\n'
            '    <location href="repodata/%s"/>\n  </data>\n</repomd>\n' % (checksum, primary_name)).encode()


class Nexus(MapNexus):
    def download(self, repo, path, dest):
        with open(dest, "wb") as f:
            f.write(self.get(repo, path))


class FakeTools:
    """Prints canned tool output; remembers every argv."""

    def __init__(self, colons=None, rpmkeys=None, verify=None, query_rc=0, query_by_file=None,
                 colons_by_file=None):
        self.colons_by_file = dict(colons_by_file or {})  # key file base name -> --show-keys output
        self.colons = fixture("gpg", "show-keys-alma.txt") if colons is None else colons
        self.rpmkeys = (0, fixture("rpmkeys", "Kv-ok.txt")) if rpmkeys is None else rpmkeys
        self.verify = fixture("gpg", "verify-valid.txt") if verify is None else verify
        self.query_rc = query_rc
        self.query_by_file = dict(query_by_file or {})  # local file base name (its sha256) -> --qf output
        self.calls = []

    def run(self, argv, stdin=None, timeout=None):
        self.calls.append(argv)
        if argv[0] == "gpg" and "--show-keys" in argv:
            return 0, self.colons_by_file.get(os.path.basename(argv[-1]), self.colons), b""
        if argv[0] == "gpg" and "--verify" in argv:
            return 0, self.verify, b""
        if argv[0] == "rpmkeys" and "-Kv" in argv:
            return self.rpmkeys[0], self.rpmkeys[1], b""
        if argv[0] == "rpm" and "-qp" in argv:
            return self.query_rc, self.query_by_file.get(os.path.basename(argv[-1]), b""), b""
        return 0, b"", b""


def make_ctx(work, content, key=b"KEY", tools=None, with_key=True, extra=None, meta_key=None):
    tools = tools or FakeTools()
    records = {
        "rpm/jq": {"ecosystem": "rpm", "product_id": "p", "nevra": "jq-1.7.1-13.el10_3.x86_64", "drop_path": PKG},
        "rpm/repomd": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd", "drop_path": REPOMD},
        "rpm/asc": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd-signature", "drop_path": ASC},
        "rpm/primary": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "primary", "drop_path": PRIMARY},
    }
    records = {n: r for n, r in records.items() if r["drop_path"] in content}
    records.update(extra or {})
    if hasattr(tools, "query_by_file"):  # a default `rpm -qp` answer: the header says what the record says
        for rec in records.values():
            if isinstance(rec.get("nevra"), str) and rec["drop_path"] in content:
                sha = hashlib.sha256(content[rec["drop_path"]]).hexdigest()
                if sha not in tools.query_by_file:
                    tools.query_by_file[sha] = header_for(rec["nevra"])
    evidence = {}
    if with_key:
        records["rpm/p--gpg-key"] = {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key",
                                     "product_id": "p", "drop_path": "evidence/rpm/p/gpg-key.asc"}
        evidence = {"evidence/rpm/p/gpg-key.asc": key}
    if meta_key is not None:
        records["rpm/p--gpg-metadata-key"] = {"ecosystem": "evidence", "evidence_for": "rpm",
                                              "evidence_role": "gpg-metadata-key", "product_id": "p",
                                              "drop_path": "evidence/rpm/p/gpg-metadata-key.asc"}
        evidence["evidence/rpm/p/gpg-metadata-key.asc"] = meta_key
    nexus, sums = build_drop(DROP, content, records, evidence=evidence)
    nexus.__class__ = Nexus
    dm = dmap.read_drop(nexus, DROP, sums)
    return checks.Ctx(nexus, tools, None, work, dm), dm.items


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.work = d.name

    def group(self, content=None, entry=ENTRY, **kw):
        content = {PKG: b"rpm bytes", REPOMD: b"<repomd/>", ASC: b"sig"} if content is None else content
        self.ctx, items = make_ctx(self.work, content, **kw)
        self.out = checks.check_group("p", items, {"p": entry}, self.ctx)
        self.verdicts = {p: combine(c) for p, c in self.out.items()}
        return self.out

    def assert_clean(self):
        self.assertEqual(os.listdir(self.work), [])


class KeyTests(Base):
    def test_no_key_evidence_all_not_checkable_no_evidence(self):
        tools = FakeTools()
        self.group(with_key=False, tools=tools)
        self.assertEqual(set(self.verdicts.values()), {("not-checkable", "NO_EVIDENCE")})
        self.assertEqual(tools.calls, [])
        self.assert_clean()

    def test_key_fingerprint_mismatch_rejects_all(self):
        entry = {"ecosystem": "rpm", "verification": {"method": "gpg", "gpg_fingerprint": "A" * 40}}
        tools = FakeTools()
        self.group(entry=entry, tools=tools)
        self.assertEqual(set(self.verdicts.values()), {("rejected", "KEY_MISMATCH")})
        self.assertFalse([c for c in tools.calls if "--import" in c or c[0] == "rpmkeys"])
        self.assert_clean()

    def test_missing_or_empty_pin_is_not_checkable_no_pin(self):
        for entry in ({"ecosystem": "rpm", "verification": {"method": "gpg"}},
                      {"ecosystem": "rpm", "verification": {"method": "gpg", "gpg_fingerprint": ""}}):
            tools = FakeTools()
            self.group(entry=entry, tools=tools)
            self.assertEqual(set(self.verdicts.values()), {("not-checkable", "NO_PIN")})
            self.assertEqual(tools.calls, [])
            self.assert_clean()

    def test_two_primary_keys_rejects(self):
        colons = fixture("gpg", "show-keys-alma.txt") + b"pub:-:4096:1:AAAAAAAAAAAAAAAA:1::::::::\nfpr:::::::::" + b"B" * 40 + b":\n"
        self.group(tools=FakeTools(colons=colons))
        self.assertEqual(set(self.verdicts.values()), {("rejected", "KEY_MISMATCH")})

    def test_key_check_is_first_for_every_item(self):
        self.group()
        for checks_ in self.out.values():
            self.assertEqual((checks_[0].name, checks_[0].result), ("key", "passed"))

    def test_rpmkeys_gets_an_empty_root_and_the_key(self):
        tools = FakeTools()
        self.group(tools=tools)
        imp = [c for c in tools.calls if c[0] == "rpmkeys" and "--import" in c]
        kv = [c for c in tools.calls if c[0] == "rpmkeys" and "-Kv" in c]
        self.assertEqual(len(imp), 1)
        self.assertEqual(len(kv), 1)
        self.assertEqual(imp[0][imp[0].index("--root") + 1], kv[0][kv[0].index("--root") + 1])
        self.assertTrue(kv[0][kv[0].index("--root") + 1].startswith(self.work))


class PackageTests(Base):
    def test_package_ok_passes(self):
        self.group()
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assert_clean()

    def test_package_nokey_rejected(self):
        self.group(tools=FakeTools(rpmkeys=(1, fixture("rpmkeys", "Kv-nokey.txt"))))
        self.assertEqual(self.verdicts[PKG], ("rejected", "SIGNATURE_INVALID"))

    def test_package_bad_rejected(self):
        self.group(tools=FakeTools(rpmkeys=(1, fixture("rpmkeys", "Kv-bad.txt"))))
        self.assertEqual(self.verdicts[PKG], ("rejected", "SIGNATURE_INVALID"))

    def test_rpmkeys_crash_is_toolerror(self):
        with self.assertRaises(tl.ToolError):
            self.group(tools=FakeTools(rpmkeys=(-11, b"")))
        self.assert_clean()


class CorruptPackageTests(Base):
    def test_package_that_is_not_an_rpm_is_rejected_corrupt_rpm(self):
        self.group(tools=FakeTools(rpmkeys=(1, fixture("rpmkeys", "Kv-corrupt-not-an-rpm.txt"))))
        self.assertEqual(self.verdicts[PKG], ("rejected", "CORRUPT_RPM"))


class RepomdTests(Base):
    def test_repomd_unsigned_not_checkable(self):
        self.group(content={PKG: b"r", REPOMD: b"<repomd/>"})
        self.assertEqual(self.verdicts[REPOMD], ("not-checkable", "NO_VENDOR_SIGNATURE"))
        self.assertEqual(self.verdicts[PKG], ("passed", None))

    def test_repomd_other_key_not_checkable(self):
        self.group(tools=FakeTools(verify=fixture("gpg", "verify-no-key.txt")))
        self.assertEqual(self.verdicts[REPOMD], ("not-checkable", "UNPINNED_REPO_KEY"))
        self.assertEqual(self.verdicts[ASC], ("not-checkable", "UNPINNED_REPO_KEY"))
        self.assertEqual(self.verdicts[PKG], ("passed", None))

    def test_repomd_valid_passes(self):
        self.group(entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[REPOMD], ("passed", None))
        self.assertEqual(self.verdicts[ASC], ("passed", None))

    def test_repomd_badsig_rejected(self):
        self.group(entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS, verify=fixture("gpg", "verify-badsig.txt")))
        self.assertEqual(self.verdicts[REPOMD], ("rejected", "SIGNATURE_INVALID"))

    def test_repomd_expired_or_revoked_key_rejected(self):
        valid = fixture("gpg", "verify-valid.txt").decode()
        for tag, word in (("EXPKEYSIG", "expired"), ("REVKEYSIG", "revoked")):
            self.group(entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS,
                                                         verify=valid.replace("GOODSIG", tag).encode()))
            self.assertEqual(self.verdicts[REPOMD], ("rejected", "SIGNATURE_INVALID"))
            self.assertIn(word, self.out[REPOMD][:-1][-1].detail)  # [:-1]: the last check is catalog-match

    def test_two_repomd_files_are_not_checkable_multiple_repomd(self):
        other = P + "other/repodata/repomd.xml"
        content = {PKG: b"r", REPOMD: b"<repomd/>", other: b"<repomd/>", ASC: b"sig"}
        self.ctx, items = make_ctx(self.work, content, extra={"rpm/repomd2": {
            "ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd", "drop_path": other}},
            tools=FakeTools(colons=REPO_COLONS))
        out = checks.check_group("p", items, {"p": REPO_ENTRY}, self.ctx)
        v = {p: combine(c) for p, c in out.items()}
        for path in (REPOMD, other, ASC):
            self.assertEqual(v[path], ("not-checkable", "MULTIPLE_REPOMD"))
        self.assertEqual(v[PKG], ("passed", None))


class TwoRepoNexus(Nexus):
    """Quarantine-raw as before, and `approved` (path -> bytes) for approved-raw, which has the files promotion moved."""

    def download(self, repo, path, dest):
        if repo == "approved-raw":
            if path not in self.approved:
                raise tl_nexus.NexusError("GET %s: Nexus answered 404" % path, 404)
            with open(dest, "wb") as f:
                f.write(self.approved[path])
            return
        if path not in self.files:
            raise tl_nexus.NexusError("GET %s: Nexus answered 404" % path, 404)
        super().download(repo, path, dest)


class SkippedContextTests(Base):
    """A file a re-vet skips because it is promoted (#143) stays in the group as context (ruling AJ)."""

    def promoted(self, content, paths, tools=None, entry=REPO_ENTRY, wrong=()):
        self.ctx, items = make_ctx(self.work, content, tools=tools or FakeTools(colons=REPO_COLONS))
        nexus = self.ctx.nexus
        nexus.__class__ = TwoRepoNexus
        nexus.approved = {}
        for item in items:
            if item.path in paths:
                q = item.qpath
                nexus.approved[q] = b"not what SHA256SUMS lists" if item.path in wrong else nexus.files.pop(q)
                if item.path in wrong:
                    del nexus.files[q]
                item.skipped = True
        return items

    def content(self):
        name = PRIMARY.rsplit("/", 1)[1]
        return {PKG: b"r", REPOMD: repomd_listing(name, hashlib.sha256(PRIMARY_DATA).hexdigest()), ASC: b"sig",
                PRIMARY: PRIMARY_DATA}

    def test_promoted_repomd_files_still_check_the_rest_of_the_repository_metadata(self):
        items = self.promoted(self.content(), {REPOMD, ASC})
        out = checks.check_group("p", items, {"p": REPO_ENTRY}, self.ctx)
        self.assertEqual(sorted(out), sorted([PKG, PRIMARY]))  # the skipped files get no checks of their own
        self.assertEqual(combine(out[PRIMARY]), ("passed", None))  # checked against the promoted repomd.xml
        self.assert_clean()

    def test_a_skipped_package_is_not_checked(self):
        tools = FakeTools(colons=REPO_COLONS)
        items = self.promoted(self.content(), {PKG}, tools=tools)
        out = checks.check_group("p", items, {"p": REPO_ENTRY}, self.ctx)
        self.assertEqual(sorted(out), sorted([REPOMD, ASC, PRIMARY]))
        self.assertFalse([c for c in tools.calls if c[0] == "rpmkeys" and "-Kv" in c])  # no signature check
        self.assert_clean()

    def test_a_file_that_is_not_skipped_never_falls_back_to_approved_raw(self):
        # Its quarantine copy is gone and approved-raw has one, but no re-vet skipped it: still a 404 fault.
        items = self.promoted(self.content(), {REPOMD})
        for item in items:
            item.skipped = False
        with self.assertRaisesRegex(tl_nexus.NexusError, "404"):
            checks.check_group("p", items, {"p": REPO_ENTRY}, self.ctx)

    def test_a_promoted_repomd_with_the_wrong_hash_is_a_fault(self):
        items = self.promoted(self.content(), {REPOMD}, wrong={REPOMD})
        with self.assertRaisesRegex(tl_nexus.NexusError, "approved-raw copy"):
            checks.check_group("p", items, {"p": REPO_ENTRY}, self.ctx)
        self.assert_clean()


class RepodataTests(Base):
    def content(self, listed_checksum=None, data=PRIMARY_DATA):
        name = PRIMARY.rsplit("/", 1)[1]
        listing = repomd_listing(name, listed_checksum or hashlib.sha256(PRIMARY_DATA).hexdigest())
        return {PKG: b"r", REPOMD: listing, ASC: b"sig", PRIMARY: data}

    def test_primary_matches_repomd_passes(self):
        self.group(content=self.content(), entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[PRIMARY], ("passed", None))
        self.assert_clean()

    def test_primary_hash_differs_rejected(self):
        self.group(content=self.content(listed_checksum="0" * 64), entry=REPO_ENTRY,
                   tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[PRIMARY], ("rejected", "REPODATA_MISMATCH"))

    def test_primary_not_listed_in_repomd_rejected(self):
        listing = repomd_listing("other-primary.xml.gz", "1" * 64)
        content = {PKG: b"r", REPOMD: listing, ASC: b"sig", PRIMARY: PRIMARY_DATA}
        self.group(content=content, entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[PRIMARY], ("rejected", "REPODATA_MISMATCH"))

    def test_tampered_repomd_rejects_dependent_metadata_even_when_hashes_match(self):
        # PRIMARY's bytes DO match the checksum repomd.xml lists; a bad repomd signature still
        # rejects it, so the hash match can't rescue it.
        self.group(content=self.content(), entry=REPO_ENTRY,
                   tools=FakeTools(colons=REPO_COLONS, verify=fixture("gpg", "verify-badsig.txt")))
        for path in (REPOMD, ASC, PRIMARY):
            self.assertEqual(self.verdicts[path], ("rejected", "SIGNATURE_INVALID"), path)
        self.assertEqual(hashlib.sha256(PRIMARY_DATA).hexdigest() in
                         self.ctx.nexus.get("quarantine-raw", self.ctx.dm.index["files"][REPOMD]).decode(), True)

    def test_primary_when_repomd_not_checkable_inherits_code(self):
        self.group(content=self.content(), tools=FakeTools(verify=fixture("gpg", "verify-no-key.txt")))
        self.assertEqual(self.verdicts[PRIMARY], ("not-checkable", "UNPINNED_REPO_KEY"))

    def test_primary_when_repomd_unsigned_inherits_code(self):
        content = self.content()
        del content[ASC]
        self.group(content=content)
        self.assertEqual(self.verdicts[PRIMARY], ("not-checkable", "NO_VENDOR_SIGNATURE"))


META_ENTRY = {"id": "p", "ecosystem": "rpm", "source": {"packages": PACKAGES},
              "verification": {"method": "gpg", "gpg_fingerprint": ALMA_PIN, "metadata_gpg_fingerprint": REPO_FPR}}


class MetadataKeyTests(Base):
    """S9: the catalog may pin a separate key for the repository metadata (#58)."""

    def content(self):
        name = PRIMARY.rsplit("/", 1)[1]
        listing = repomd_listing(name, hashlib.sha256(PRIMARY_DATA).hexdigest())
        return {PKG: b"r", REPOMD: listing, ASC: b"sig", PRIMARY: PRIMARY_DATA}

    def tools(self, **kw):
        return FakeTools(colons_by_file={"rpm-meta-key.asc": REPO_COLONS}, **kw)

    def test_pinned_metadata_key_verifies_repomd(self):
        self.group(content=self.content(), entry=META_ENTRY, tools=self.tools(), meta_key=b"META")
        for path in (REPOMD, ASC, PRIMARY, PKG):
            self.assertEqual(self.verdicts[path], ("passed", None), path)
        self.assert_clean()

    def test_metadata_key_verify_runs_in_its_own_home(self):
        tools = self.tools()
        self.group(content=self.content(), entry=META_ENTRY, tools=tools, meta_key=b"META")
        verify = [c for c in tools.calls if c[0] == "gpg" and "--verify" in c]
        self.assertEqual(len(verify), 1)
        self.assertTrue(verify[0][verify[0].index("--homedir") + 1].endswith("rpm-gnupg-meta"))
        meta_imports = [c for c in tools.calls if c[0] == "gpg" and "--import" in c
                        and c[c.index("--homedir") + 1].endswith("rpm-gnupg-meta")]
        self.assertEqual(len(meta_imports), 1)
        self.assertEqual(os.path.basename(meta_imports[0][-1]), "rpm-meta-key.asc")
        pkg_home = [c for c in tools.calls if c[0] == "gpg" and "--import" in c
                    and c[c.index("--homedir") + 1].endswith("rpm-gnupg")]
        self.assertEqual([os.path.basename(c[-1]) for c in pkg_home], ["rpm-key.asc"])
        self.assert_clean()

    def test_missing_metadata_key_evidence_is_not_checkable(self):
        self.group(content=self.content(), entry=META_ENTRY, tools=self.tools())
        for path in (REPOMD, ASC, PRIMARY):
            self.assertEqual(self.verdicts[path], ("not-checkable", "NO_EVIDENCE"), path)
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assert_clean()

    def test_metadata_key_mismatch_rejects_repomd(self):
        tools = FakeTools(colons_by_file={"rpm-meta-key.asc": fixture("gpg", "show-keys-alma.txt")})
        self.group(content=self.content(), entry=META_ENTRY, tools=tools, meta_key=b"META")
        for path in (REPOMD, ASC, PRIMARY):
            self.assertEqual(self.verdicts[path], ("rejected", "KEY_MISMATCH"), path)
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assertFalse([c for c in tools.calls if c[0] == "gpg" and "--verify" in c])
        self.assert_clean()

    def test_metadata_key_evidence_is_ignored_when_no_metadata_key_is_pinned(self):
        self.group(content=self.content(), entry=ENTRY, tools=self.tools(), meta_key=b"META")
        self.assertEqual(self.verdicts[REPOMD], ("not-checkable", "UNPINNED_REPO_KEY"))
        self.assertEqual(self.verdicts[PKG], ("passed", None))

    def test_each_package_is_deleted_after_its_check(self):
        names = ["pkg-a.rpm", "pkg-b.rpm", "pkg-c.rpm"]
        bodies = {P + n: ("body of " + n).encode() for n in names}
        shas = {hashlib.sha256(b).hexdigest() for b in bodies.values()}
        seen = []
        work = self.work

        class Watching(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                if argv[0] == "rpmkeys" and "-Kv" in argv:
                    seen.append(len(shas & set(os.listdir(work))))
                return super().run(argv, stdin, timeout)

        extra = {"rpm/" + n: {"ecosystem": "rpm", "product_id": "p", "nevra": PACKAGES[k], "drop_path": P + n}
                 for k, n in enumerate(names)}
        content = dict(bodies, **{REPOMD: b"<repomd/>", ASC: b"sig"})
        self.group(content=content, tools=Watching(), extra=extra)
        self.assertEqual(len(seen), 3)
        self.assertLessEqual(max(seen), 1)
        for n in names:
            self.assertEqual(self.verdicts[P + n], ("passed", None))
        self.assert_clean()

    def test_a_package_with_the_same_bytes_as_repodata_is_still_checked(self):
        # Both files live at workdir/<sha256>; deleting the package must not break the repodata check.
        name = PRIMARY.rsplit("/", 1)[1]
        listing = repomd_listing(name, hashlib.sha256(PRIMARY_DATA).hexdigest())
        content = {PKG: PRIMARY_DATA, REPOMD: listing, ASC: b"sig", PRIMARY: PRIMARY_DATA}
        self.group(content=content, entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[PRIMARY], ("passed", None))
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assert_clean()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package_record(nevra, path):
    return {"ecosystem": "rpm", "product_id": "p", "nevra": nevra, "drop_path": path}


class PackageMatchTests(Base):
    """The catalog-match check for a package reads the signed header, not the record."""
    PKG_BYTES = b"rpm bytes"

    def test_listed_package_matches_by_nevra(self):
        self.group()
        m = self.out[PKG][-1]
        self.assertEqual((m.name, m.result, m.code), ("catalog-match", "passed", None))
        self.assertEqual(m.match, {"entry": "p", "by": "nevra", "value": JQ})
        self.assertEqual(self.verdicts[PKG], ("passed", None))

    def test_signed_package_not_in_packages_is_rejected(self):
        self.group(entry=dict(ENTRY, source={"packages": PACKAGES[1:]}))
        m = self.out[PKG][-1]
        self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))
        self.assertIn(JQ, m.detail)
        self.assertIsNone(m.match)

    def test_entry_with_neither_shape_is_bad_entry(self):
        both = {"packages": PACKAGES, "whole_repo": True}  # whole_repo is "in place of" packages
        for source in (None, {}, {"packages": None}, {"packages": JQ}, "packages", {"whole_repo": False},
                       {"whole_repo": "true"}, both):  # a string is not a list, and only True is whole-repo
            self.group(entry=dict(ENTRY, source=source))
            self.assertEqual(self.verdicts[PKG], ("not-checkable", "BAD_ENTRY"), source)
            self.assertIsNone(self.out[PKG][-1].match)

    def test_entry_with_an_empty_package_list_rejects_every_package(self):
        self.group(entry=dict(ENTRY, source={"packages": []}))
        self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))

    def test_record_nevra_differs_is_record_mismatch(self):
        tools = FakeTools(query_by_file={sha(self.PKG_BYTES): header_for(JQ)})
        record = package_record("jq-1.7.1-14.el10_3.x86_64", PKG)
        self.group(tools=tools, extra={"rpm/jq": record})
        self.assertEqual(self.verdicts[PKG], ("rejected", "RECORD_MISMATCH"))
        detail = self.out[PKG][-1].detail
        self.assertIn("the record says jq-1.7.1-14.el10_3.x86_64", detail)
        self.assertIn("the signed header says " + JQ, detail)

    def test_record_that_names_a_listed_package_cannot_vouch_for_another_header(self):
        # The record says a listed package; the signed header is a package the entry does not list.
        tools = FakeTools(query_by_file={sha(self.PKG_BYTES): header_for("evil-1-1.x86_64")})
        self.group(tools=tools)
        self.assertEqual(self.verdicts[PKG], ("rejected", "RECORD_MISMATCH"))

    def test_bad_signature_is_untrusted_header(self):
        tools = FakeTools(rpmkeys=(1, fixture("rpmkeys", "Kv-nokey.txt")))
        self.group(tools=tools)
        self.assertEqual(self.verdicts[PKG], ("rejected", "SIGNATURE_INVALID"))
        m = self.out[PKG][-1]
        self.assertEqual((m.name, m.result, m.code), ("catalog-match", "not-checkable", "UNTRUSTED_HEADER"))
        self.assertEqual([c for c in tools.calls if c[0] == "rpm"], [])

    def test_query_runs_in_the_group_root(self):
        tools = FakeTools()
        self.group(tools=tools)
        queries = [c for c in tools.calls if c[0] == "rpm"]
        self.assertEqual(len(queries), 1)
        argv = queries[0]
        self.assertEqual((argv[1], argv[3], argv[4], argv[5]), ("--root", "-qp", "--qf", tl.RPM_QF))
        self.assertTrue(argv[2].endswith("rpm-root"))
        kv = next(c for c in tools.calls if c[0] == "rpmkeys" and "-Kv" in c)
        self.assertEqual(argv[2], kv[kv.index("--root") + 1])
        self.assertLess(tools.calls.index(kv), tools.calls.index(argv))  # signature first, then header
        self.assertEqual(os.path.basename(argv[6]), sha(self.PKG_BYTES))

    def test_query_failure_is_a_fault(self):
        with self.assertRaises(tl.ToolError):
            self.group(tools=FakeTools(query_rc=1))
        self.assert_clean()

    def test_hostile_header_is_a_verdict_not_an_exception(self):
        for answer in (b"", b"jq\nx\n", b"jq\n0\n1\n2\nx86_64\nsrc\nextra\n", b"j q\n0\n1\n2\nx86_64\n(none)\n"):
            self.group(tools=FakeTools(query_by_file={sha(self.PKG_BYTES): answer}))
            self.assertEqual(self.verdicts[PKG], ("rejected", "CORRUPT_RPM"), answer)
            m = self.out[PKG][-1]
            self.assertEqual((m.name, m.result, m.code), ("catalog-match", "not-checkable", "UNTRUSTED_HEADER"))
            self.assert_clean()

    def test_hostile_record_is_a_verdict_not_an_exception(self):
        for nevra in (None, 7, ["jq"], {"a": 1}, ""):
            self.group(extra={"rpm/jq": package_record(nevra, PKG)},
                       tools=FakeTools(query_by_file={sha(self.PKG_BYTES): header_for(JQ)}))
            self.assertEqual(self.verdicts[PKG], ("rejected", "RECORD_MISMATCH"), nevra)

    def test_stray_package_leaves_the_group(self):
        def build(with_stray):
            content, extra = {REPOMD: b"<repomd/>", ASC: b"sig"}, {}
            names = list(PACKAGES) + (["evil-9-9.x86_64"] if with_stray else [])
            for n, nevra in enumerate(names):
                path = P + "pkg%d.rpm" % n
                content[path] = b"package %d" % n
                extra["rpm/pkg%d" % n] = package_record(nevra, path)
            self.group(content=content, extra=extra)
            return dict(self.out), dict(self.verdicts)

        alone, alone_verdicts = build(False)
        with_stray, verdicts = build(True)
        stray = P + "pkg3.rpm"
        self.assertEqual(verdicts[stray], ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(set(with_stray) - set(alone), {stray})
        for path, cs in alone.items():
            self.assertEqual(with_stray[path], cs, path)
            self.assertEqual(verdicts[path], alone_verdicts[path], path)
        for n in range(3):
            self.assertEqual(alone_verdicts[P + "pkg%d.rpm" % n], ("passed", None))

    def test_repomd_and_signature_match_by_name(self):
        self.group()
        self.assertEqual(self.out[REPOMD][-1].match, {"entry": "p", "by": "metadata", "value": "repomd"})
        self.assertEqual(self.out[ASC][-1].match, {"entry": "p", "by": "metadata", "value": "repomd-signature"})

    def test_repomd_with_another_name_is_rejected(self):
        evil = P + "repodata/evil.xml"
        self.group(content={PKG: b"rpm bytes", evil: b"<repomd/>", ASC: b"sig"}, extra={"rpm/evil": {
            "ecosystem": "rpm", "product_id": "p", "metadata_type": "repomd", "drop_path": evil}})
        self.assertEqual(self.verdicts[evil], ("rejected", "NOT_IN_CATALOG"))
        self.assertEqual(self.verdicts[PKG], ("passed", None))

    def test_repomd_signature_named_like_repomd_is_rejected(self):
        self.group(content={PKG: b"rpm bytes", REPOMD: b"<repomd/>", P + "repodata/repomd.xml.asc.bak": b"sig"},
                   extra={"rpm/asc2": {"ecosystem": "rpm", "product_id": "p",
                                       "metadata_type": "repomd-signature",
                                       "drop_path": P + "repodata/repomd.xml.asc.bak"}})
        bak = P + "repodata/repomd.xml.asc.bak"
        self.assertEqual(self.verdicts[bak], ("rejected", "NOT_IN_CATALOG"))
        failing = [c for c in self.out[bak] if c.result == "failed"]
        self.assertEqual([c.name for c in failing], ["catalog-match"])

    def test_other_file_in_rpm_group_is_rejected(self):
        comps = P + "repodata/comps.xml"
        self.group(content={PKG: b"rpm bytes", REPOMD: b"<repomd/>", ASC: b"sig", comps: b"<comps/>"},
                   entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS),
                   extra={"rpm/comps": {"ecosystem": "rpm", "product_id": "p",
                                        "metadata_type": "comps", "drop_path": comps}})
        self.assertEqual(self.verdicts[comps], ("rejected", "NOT_IN_CATALOG"))
        self.assertIn("packages and repository metadata only", self.out[comps][-1].detail)
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assertEqual(self.verdicts[REPOMD], ("passed", None))


class MetadataMatchTests(Base):
    def content(self, listed_checksum=None):
        name = PRIMARY.rsplit("/", 1)[1]
        listing = repomd_listing(name, listed_checksum or sha(PRIMARY_DATA))
        return {PKG: b"r", REPOMD: listing, ASC: b"sig", PRIMARY: PRIMARY_DATA}

    def test_primary_match_follows_repodata(self):
        self.group(content=self.content(), entry=REPO_ENTRY, tools=FakeTools(colons=REPO_COLONS))
        m = self.out[PRIMARY][-1]
        self.assertEqual(m.match, {"entry": "p", "by": "metadata", "value": PRIMARY.rsplit("/", 1)[1]})
        self.assertEqual(self.verdicts[PRIMARY], ("passed", None))

    def test_primary_match_fails_when_repodata_fails(self):
        self.group(content=self.content(listed_checksum="0" * 64), entry=REPO_ENTRY,
                   tools=FakeTools(colons=REPO_COLONS))
        m = self.out[PRIMARY][-1]
        self.assertEqual((m.result, m.code, m.match), ("failed", "NOT_IN_CATALOG", None))
        self.assertEqual(self.verdicts[PRIMARY], ("rejected", "REPODATA_MISMATCH"))

    def test_primary_match_copies_a_not_checkable_repomd_code(self):
        self.group(content=self.content(), tools=FakeTools(verify=fixture("gpg", "verify-no-key.txt")))
        m = self.out[PRIMARY][-1]
        self.assertEqual((m.result, m.code), ("not-checkable", "UNPINNED_REPO_KEY"))


def primary_xml(*listed):
    """A primary.xml listing (nevra tuple, digest[, checksum type]) packages, in the common namespace."""
    body = "".join(
        '<package type="rpm"><name>%s</name><arch>%s</arch><version epoch="%d" ver="%s" rel="%s"/>'
        '<checksum type="%s" pkgid="YES">%s</checksum><size package="9" installed="9" archive="9"/>'
        '<location href="Packages/%s.rpm"/></package>' % (n[0], n[4], n[1], n[2], n[3], ck, digest, n[0])
        for n, digest, ck in ((l[0], l[1], l[2] if len(l) > 2 else "sha256") for l in listed))
    return ('<?xml version="1.0"?>\n<metadata xmlns="http://linux.duke.edu/metadata/common" packages="%d">%s'
            '</metadata>' % (len(listed), body)).encode()


JQ_TUPLE = ("jq", 0, "1.7.1", "13.el10_3", "x86_64")
GDBM_TUPLE = ("gdbm", 1, "1.23", "12.el10_0", "x86_64")
WHOLE_ENTRY = dict(REPO_ENTRY, source={"whole_repo": True})
NO_ZSTD = {"compression": None, "compression.zstd": None, "zstandard": None}


class WholeRepoTests(Base):
    """S9's whole-repo entry: the package must be in the group's signed primary.xml, with its sha256."""
    PKG_BYTES = b"rpm bytes"

    def whole(self, listed=None, pack=gzip.compress, ext="gz", entry=WHOLE_ENTRY, unsigned=False, tools=None,
              raw=None, extra=None):
        """Run a group whose primary.xml (made from `listed`, or the bytes `raw`) is in the drop."""
        listed = [(JQ_TUPLE, sha(self.PKG_BYTES))] if listed is None else listed
        data = pack(primary_xml(*listed)) if raw is None else raw
        path = P + "repodata/%s-primary.xml.%s" % (sha(data), ext)
        content = {PKG: self.PKG_BYTES, REPOMD: repomd_listing(path.rsplit("/", 1)[1], sha(data)), ASC: b"sig",
                   path: data}
        if unsigned:
            del content[ASC]
        records = {"rpm/primary-x": {"ecosystem": "rpm", "product_id": "p", "metadata_type": "primary",
                                     "drop_path": path}}
        records.update(extra or {})
        self.primary_path = path
        return self.group(content=content, entry=entry, tools=tools or FakeTools(colons=REPO_COLONS),
                          extra=records)

    def test_whole_repo_package_in_primary_passes(self):
        self.whole()
        m = self.out[PKG][-1]
        self.assertEqual((m.name, m.result, m.code), ("catalog-match", "passed", None))
        self.assertEqual(m.match, {"entry": "p", "by": "nevra", "value": JQ})
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assertEqual(self.verdicts[self.primary_path], ("passed", None))
        self.assert_clean()

    def test_gzip_xz_and_plain_primary_all_work_through_the_group(self):
        for pack, ext in ((gzip.compress, "gz"), (lzma.compress, "xz"), (lambda b: b, "xml")):
            self.whole(pack=pack, ext=ext)
            self.assertEqual(self.verdicts[PKG], ("passed", None), ext)

    def test_whole_repo_package_not_in_primary_is_rejected(self):
        self.whole(listed=[(GDBM_TUPLE, sha(self.PKG_BYTES))])
        m = self.out[PKG][-1]
        self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))
        self.assertIn("%s is not in the verified primary.xml" % JQ, m.detail)
        self.assertIsNone(m.match)

    def test_whole_repo_package_hash_differs_is_rejected(self):
        self.whole(listed=[(JQ_TUPLE, "0" * 64)])
        m = self.out[PKG][-1]
        self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))
        self.assertIn("primary.xml lists sha256 %s, the file is %s" % ("0" * 64, sha(self.PKG_BYTES)), m.detail)
        self.assertIsNone(m.match)

    def test_a_listing_that_is_not_sha256_is_no_match(self):
        self.whole(listed=[(JQ_TUPLE, "d" * 128, "sha512")])
        self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))
        self.assertIn("sha512", self.out[PKG][-1].detail)

    def test_text_taken_from_primary_is_cut_in_the_detail(self):
        self.whole(listed=[(JQ_TUPLE, "d" * 5000, "s" * 5000)])
        self.assertLess(len(self.out[PKG][-1].detail), 400)
        self.whole(listed=[(JQ_TUPLE, "d" * 5000)])
        self.assertLess(len(self.out[PKG][-1].detail), 400)

    def test_record_nevra_differs_is_record_mismatch(self):
        tools = FakeTools(colons=REPO_COLONS, query_by_file={sha(self.PKG_BYTES): header_for(JQ)})
        self.whole(tools=tools, extra={"rpm/jq": package_record("jq-1.7.1-14.el10_3.x86_64", PKG)})
        self.assertEqual(self.verdicts[PKG], ("rejected", "RECORD_MISMATCH"))

    def test_bad_signature_is_untrusted_header(self):
        self.whole(tools=FakeTools(colons=REPO_COLONS, rpmkeys=(1, fixture("rpmkeys", "Kv-bad.txt"))))
        self.assertEqual(self.out[PKG][-1].code, "UNTRUSTED_HEADER")
        self.assertEqual(self.verdicts[PKG][0], "rejected")

    def test_whole_repo_without_verified_primary_is_no_primary(self):
        self.whole(unsigned=True)  # repomd has no signature, so primary.xml is not verified
        m = self.out[PKG][-1]
        self.assertEqual((m.result, m.code), ("not-checkable", "NO_PRIMARY"))
        self.assertEqual(self.verdicts[PKG], ("not-checkable", "NO_PRIMARY"))
        self.assertIn("0 primary.xml file(s) passed the repodata check", m.detail)

    def test_whole_repo_with_no_primary_file_is_no_primary(self):
        self.group(content={PKG: self.PKG_BYTES, REPOMD: b"<repomd/>", ASC: b"sig"}, entry=WHOLE_ENTRY,
                   tools=FakeTools(colons=REPO_COLONS))
        self.assertEqual(self.verdicts[PKG], ("not-checkable", "NO_PRIMARY"))

    def test_whole_repo_primary_that_fails_repodata_is_no_primary(self):
        self.whole(tools=FakeTools(colons=REPO_COLONS, verify=fixture("gpg", "verify-badsig.txt")))
        self.assertEqual(self.verdicts[self.primary_path], ("rejected", "SIGNATURE_INVALID"))
        self.assertEqual(self.out[PKG][-1].code, "NO_PRIMARY")

    def test_whole_repo_primary_that_cannot_be_read_is_no_primary(self):
        hostile = (b"this is not xml", gzip.compress(b"<a>")[:12],
                   b"<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>")
        for raw in hostile:
            self.whole(raw=raw)
            self.assertEqual(self.verdicts[self.primary_path], ("passed", None))  # it is the file repomd lists
            self.assertEqual(self.verdicts[PKG], ("not-checkable", "NO_PRIMARY"), raw)
            self.assertIn("cannot be read", self.out[PKG][-1].detail)

    def test_whole_repo_zstd_unsupported(self):
        def no_program(argv, **kw):
            raise FileNotFoundError("zstd")
        with mock.patch.dict(sys.modules, NO_ZSTD), mock.patch.object(primary.subprocess, "Popen", no_program):
            self.whole(raw=b"\x28\xb5\x2f\xfd not decoded", ext="zst")
        self.assertEqual(self.verdicts[self.primary_path], ("passed", None))
        self.assertEqual(self.verdicts[PKG], ("not-checkable", "DECOMPRESS_UNSUPPORTED"))

    def test_whole_repo_zstd_is_read_through_the_zstd_program(self):
        unpacked = primary_xml((JQ_TUPLE, sha(self.PKG_BYTES)))
        argv_seen = []

        class Proc:
            def __init__(self, argv, **kw):
                argv_seen.append(argv)
                self.stdout = io.BytesIO(unpacked)

            def poll(self):
                return 0

            def kill(self):
                pass

            def wait(self):
                return 0
        with mock.patch.dict(sys.modules, NO_ZSTD), mock.patch.object(primary.subprocess, "Popen", Proc):
            self.whole(raw=b"\x28\xb5\x2f\xfd stands in for zstd bytes", ext="zst")
        self.assertEqual(self.verdicts[PKG], ("passed", None))
        self.assertEqual(argv_seen[0][:2], ["zstd", "-dc"])

    def test_subset_entry_ignores_primary(self):
        # A subset group that carries a primary.xml still matches by `packages`, and never reads it.
        with mock.patch.object(primary, "parse_primary", side_effect=AssertionError("must not be read")):
            self.whole(entry=dict(REPO_ENTRY, source={"packages": [JQ]}))
            self.assertEqual(self.verdicts[PKG], ("passed", None))
            self.assertEqual(self.out[PKG][-1].match["by"], "nevra")
            self.whole(entry=dict(REPO_ENTRY, source={"packages": [PACKAGES[1]]}))  # the primary lists jq
            self.assertEqual(self.verdicts[PKG], ("rejected", "NOT_IN_CATALOG"))

    def test_the_primary_is_verified_before_the_packages_are_checked(self):
        self.whole()
        calls = self.ctx.tools.calls
        verify = next(n for n, c in enumerate(calls) if c[0] == "gpg" and "--verify" in c)
        first_package = next(n for n, c in enumerate(calls) if c[0] == "rpmkeys" and "-Kv" in c)
        self.assertLess(verify, first_package)


class EarlyReturnTests(Base):
    """A group that stops before any package is read still ends each item with one match."""

    def test_key_mismatch_reads_as_untrusted_header(self):
        entry = dict(ENTRY, verification={"method": "gpg", "gpg_fingerprint": "A" * 40})
        self.group(entry=entry)
        for path, cs in self.out.items():
            self.assertEqual(self.verdicts[path], ("rejected", "KEY_MISMATCH"))
            self.assertEqual([c.name for c in cs], ["key", "catalog-match"], path)
            self.assertEqual((cs[-1].result, cs[-1].code), ("not-checkable", "UNTRUSTED_HEADER"))

    def test_no_pin_and_no_evidence_copy_their_own_code(self):
        self.group(entry=dict(ENTRY, verification={"method": "gpg"}))
        self.assertEqual({cs[-1].code for cs in self.out.values()}, {"NO_PIN"})
        self.group(with_key=False)
        self.assertEqual({cs[-1].code for cs in self.out.values()}, {"NO_EVIDENCE"})
        self.assertEqual(set(self.verdicts.values()), {("not-checkable", "NO_EVIDENCE")})

    def test_every_check_name_the_rpm_checker_makes_is_known_to_ensure(self):
        made = {c.name for cs in self.group().values() for c in cs}
        made |= {c.name for cs in self.group(content={PKG: b"r"},
                                             tools=FakeTools(rpmkeys=(1, fixture("rpmkeys", "Kv-bad.txt")))).values()
                 for c in cs}
        self.assertLessEqual(made - {"catalog-match", "package-header"}, set(match._RPM_CHECKS))


class RealRpmTests(Base):
    """The real rpm on a real signed package (AlmaLinux 10 pkgconf-m4, signed by the key in alma-key.asc)."""
    NEVRA = "pkgconf-m4-2.1.0-3.el10.noarch"
    NAME = "pkgconf-m4-2.1.0-3.el10.noarch.rpm"

    def rpm_bytes(self):
        return fixture("rpmkeys", self.NAME)

    @unittest.skipUnless(shutil.which("rpm"), "rpm is not installed")
    def test_real_rpm_query_of_the_fixture_package(self):
        root = os.path.join(self.work, "root")
        os.makedirs(root)
        rc, out, _ = tl.Tools().run(["rpm", "--root", root, "-qp", "--qf", tl.RPM_QF,
                                     os.path.join(FIX, "rpmkeys", self.NAME)])
        self.assertEqual(tl.parse_rpm_query(rc, out), ("pkgconf-m4", 0, "2.1.0", "3.el10", "noarch"))

    @unittest.skipUnless(shutil.which("rpm") and shutil.which("rpmkeys") and shutil.which("gpg"),
                         "rpm, rpmkeys and gpg are needed")
    def test_real_signature_and_header_match_the_entry(self):
        path = P + self.NAME
        entry = dict(ENTRY, source={"packages": [self.NEVRA]})
        self.ctx, items = make_ctx(self.work, {path: self.rpm_bytes()}, key=fixture("rpmkeys", "alma-key.asc"),
                                   tools=tl.Tools(), extra={"rpm/pkg": package_record(self.NEVRA, path)})
        out = checks.check_group("p", items, {"p": entry}, self.ctx)
        self.assertEqual(combine(out[path]), ("passed", None))
        self.assertEqual(out[path][-1].match, {"entry": "p", "by": "nevra", "value": self.NEVRA})
        self.assert_clean()

    @unittest.skipUnless(shutil.which("rpm") and shutil.which("rpmkeys") and shutil.which("gpg"),
                         "rpm, rpmkeys and gpg are needed")
    def test_real_damaged_package_is_untrusted_header(self):
        path = P + self.NAME
        raw = bytearray(self.rpm_bytes())
        raw[-1] ^= 1
        entry = dict(ENTRY, source={"packages": [self.NEVRA]})
        self.ctx, items = make_ctx(self.work, {path: bytes(raw)}, key=fixture("rpmkeys", "alma-key.asc"),
                                   tools=tl.Tools(), extra={"rpm/pkg": package_record(self.NEVRA, path)})
        out = checks.check_group("p", items, {"p": entry}, self.ctx)
        self.assertEqual(combine(out[path]), ("rejected", "SIGNATURE_INVALID"))
        self.assertEqual((out[path][-1].result, out[path][-1].code), ("not-checkable", "UNTRUSTED_HEADER"))


@unittest.skipUnless(shutil.which("gpg"), "gpg is not installed")
class RealGpgTests(Base):
    """The real gpg on the committed GitLab repomd.xml fixtures (a signed file; bytes must not change)."""

    def run_real(self, pinned_key, fingerprint, repomd=None):
        entry = {"ecosystem": "rpm", "verification": {"method": "gpg", "gpg_fingerprint": fingerprint}}
        content = {REPOMD: repomd or fixture("gpg", "repomd.xml"), ASC: fixture("gpg", "repomd.xml.asc")}
        # rpmkeys is not needed here: there are no packages, so only gpg runs.
        self.ctx, items = make_ctx(self.work, content, key=fixture("gpg", pinned_key), tools=tl.Tools())
        out = checks.check_group("p", items, {"p": entry}, self.ctx)
        return {p: combine(c) for p, c in out.items()}

    def test_real_gpg_with_the_repo_key_passes(self):
        v = self.run_real("repo-key.asc", "F6403F6544A38863DAA0B6E03F01618A51312F3F")
        self.assertEqual(v[REPOMD], ("passed", None))

    def test_real_gpg_with_only_the_package_key_is_not_pinned(self):
        pkg_fpr = [f for f in tl.primary_fingerprints(
            _show_keys(fixture("gpg", "package-key.asc")))][0]
        v = self.run_real("package-key.asc", pkg_fpr)
        self.assertEqual(v[REPOMD], ("not-checkable", "UNPINNED_REPO_KEY"))

    def test_real_gpg_with_the_pinned_metadata_key_passes(self):
        pkg_fpr = tl.primary_fingerprints(_show_keys(fixture("gpg", "package-key.asc")))[0]
        entry = {"ecosystem": "rpm", "verification": {
            "method": "gpg", "gpg_fingerprint": pkg_fpr,
            "metadata_gpg_fingerprint": "F6403F6544A38863DAA0B6E03F01618A51312F3F"}}
        content = {REPOMD: fixture("gpg", "repomd.xml"), ASC: fixture("gpg", "repomd.xml.asc")}
        self.ctx, items = make_ctx(self.work, content, key=fixture("gpg", "package-key.asc"),
                                   meta_key=fixture("gpg", "repo-key.asc"), tools=tl.Tools())
        out = checks.check_group("p", items, {"p": entry}, self.ctx)
        self.assertEqual({p: combine(c) for p, c in out.items()},
                         {REPOMD: ("passed", None), ASC: ("passed", None)})
        self.assert_clean()

    def test_real_gpg_flipped_byte_is_rejected(self):
        raw = bytearray(fixture("gpg", "repomd.xml"))
        raw[100] ^= 1
        v = self.run_real("repo-key.asc", "F6403F6544A38863DAA0B6E03F01618A51312F3F", repomd=bytes(raw))
        self.assertEqual(v[REPOMD], ("rejected", "SIGNATURE_INVALID"))


def _show_keys(key):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "k.asc")
        with open(path, "wb") as f:
            f.write(key)
        os.makedirs(os.path.join(d, "h"), mode=0o700)
        return tl.Tools().run(["gpg", "--batch", "--homedir", os.path.join(d, "h"),
                               "--show-keys", "--with-colons", path])[1]


if __name__ == "__main__":
    unittest.main()
