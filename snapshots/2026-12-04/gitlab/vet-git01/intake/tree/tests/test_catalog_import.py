"""Tests for bin/catalog_import.py (story P1-F1-S5): the DMZ catalog bundle into an MR.

Real local git repos stand in for the DMZ catalog and for vet-git01's catalog. Nexus, the
ledger and GitLab are fakes. Nothing here touches a network.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import catalog_import as ci  # noqa: E402
from gitlab_api import GitLabError  # noqa: E402
from ledger import LedgerError  # noqa: E402
from nexus import NexusError  # noqa: E402

NOW = datetime(2026, 11, 25, 3, 0, 0, tzinfo=timezone.utc)
ENV_CI = {"CI_PIPELINE_URL": "https://vet-git01.lab/supply-chain/intake/-/pipelines/9"}
GENV = dict(os.environ, GIT_AUTHOR_NAME="Dmz Dev", GIT_AUTHOR_EMAIL="dev@dmz",
            GIT_COMMITTER_NAME="Dmz Dev", GIT_COMMITTER_EMAIL="dev@dmz",
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
TOKEN = "glpat-SECRET-CATALOG-TOKEN"
SRC = "https://dmz-git01.lab/supply-chain/catalog.git"


def git(cwd, *args, env=None):
    p = subprocess.run(["git", *args], cwd=str(cwd), env=env or GENV, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.stdout.strip()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def make_dmz(root, subjects=("c1", "c2", "c3"), name="dmz"):
    """A repo whose main has one commit per subject, each changing catalog/entries/a.yaml."""
    repo = Path(root) / name
    git(root, "init", "-q", "-b", "main", str(repo))
    out = []
    for i, subject in enumerate(subjects):
        (repo / "catalog" / "entries").mkdir(parents=True, exist_ok=True)
        (repo / "catalog" / "entries" / "a.yaml").write_text("rev: %d\n" % i)
        (repo / "README.md").write_text("dmz readme %d\n" % i)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", subject)
        out.append(git(repo, "rev-parse", "HEAD"))
    return repo, out


def bundle_of(root, dmz, commit, name, depth=None, extra_heads=()):
    """A bundle whose main is `commit`. `depth` makes it from a shallow clone."""
    work = Path(root) / ("w-" + name)
    args = ["clone", "-q"] + (["--depth", str(depth)] if depth else []) + ["file://" + str(dmz), str(work)]
    git(root, *args)
    git(work, "checkout", "-q", "-B", "main", commit)
    heads = ["refs/heads/main"]
    for h in extra_heads:
        git(work, "branch", "-f", h, commit)
        heads.append("refs/heads/" + h)
    out = Path(root) / (name + ".bundle")
    git(work, "bundle", "create", str(out), *heads)
    return out.read_bytes()


def make_vet(root, trailer=None, local=False, same_as=None, dmz=None, baseline=None, squashed=False, no_catalog=False):
    """A bare vet catalog. `trailer`: a DMZ-Commit on a later commit. `same_as`: catalog/ copied from it."""
    bare = Path(root) / "vet.git"
    git(root, "init", "-q", "--bare", "-b", "main", str(bare))
    seed = Path(root) / "vet-seed"
    git(root, "init", "-q", "-b", "main", str(seed))
    (seed / ".gitlab-ci.yml").write_text("# vet's own CI\n")
    if no_catalog:  # vet's main has no catalog/ folder at all
        (seed / "README.md").write_text("vet repo, no catalog yet\n")
    else:
        (seed / "catalog" / "entries").mkdir(parents=True)
        (seed / "catalog" / "entries" / "a.yaml").write_text("rev: old\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "seed")
    if same_as:  # the DMZ repo's working tree is at its newest commit
        assert git(dmz, "rev-parse", "HEAD") == same_as
        shutil.rmtree(seed / "catalog")
        shutil.copytree(dmz / "catalog", seed / "catalog")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "copy of the DMZ catalog")
    if local:
        (seed / "catalog" / "local.yaml").write_text("enclave: only\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "local entry")
    if trailer or baseline is not None:
        # The baseline is the .dmz-import file. A squash merge drops the trailers but keeps the file.
        content = baseline if baseline is not None else trailer + "\n"
        (seed / ".dmz-import").write_text(content, newline="")
        git(seed, "add", "-A")
        msg = "catalog: import DMZ catalog (squashed)" if squashed else \
            "catalog: import DMZ catalog\n\nDMZ-Commit: %s\nDrop: drop-20261101-1-catalog\nBundle-SHA256: %s" \
            % (trailer, "0" * 64)
        git(seed, "commit", "-q", "--allow-empty", "-m", msg)
    git(seed, "push", "-q", bare.as_uri(), "main")
    return bare


class FakeNexus:
    def __init__(self):
        self.q = {}
        self.fail_get = None

    def get(self, repo, path):
        assert repo == "quarantine-raw"
        if self.fail_get and self.fail_get in path:
            raise NexusError("GET /repository/%s/%s: Nexus answered 503" % (repo, path))
        return self.q[path]

    def download(self, repo, path, dest):
        with open(dest, "wb") as f:
            f.write(self.q[path])


def make_drop(nx, drop, bundle, commit, record=None, served=None, extra_content=False, index_hex=None):
    """Put a loaded drop in the fake quarantine, laid out as intake's load_drop leaves it.

    `record`: fields to change in the record (None removes one). `served`: the bytes actually
    stored at the bundle's quarantine path, when they should differ from `bundle`.
    """
    name = "dmz-catalog-%s.bundle" % commit[:12]
    cpath, rpath = "content/catalog/" + name, "records/catalog/dmz-catalog.json"
    digest = sha(bundle)
    rec = {"schema_version": 1, "product_id": "dmz-catalog", "ecosystem": "catalog", "source_url": SRC,
           "acquired_at": "2026-11-25T02:00:00Z", "digest": "sha256:" + digest, "size_bytes": len(bundle),
           "verification": {"method": "git-bundle", "result": "verified", "tool": {"name": "git", "version": "2.52.0"}},
           "tool": {"name": "git", "version": "2.52.0"}, "catalog_commit": commit, "drop_path": cpath}
    for k, v in (record or {}).items():
        if v is None:
            rec.pop(k, None)
        else:
            rec[k] = v
    rec_raw = json.dumps(rec).encode()
    q = "sha256/%s/%s" % (index_hex or digest, name)
    sums = ["%s  %s" % (digest, cpath), "%s  %s" % (sha(rec_raw), rpath)]
    files = {cpath: q}
    if extra_content:
        sums.append("%s  content/catalog/second.bundle" % digest)
        files["content/catalog/second.bundle"] = q
    base = "drops/%s/" % drop
    nx.q[base + "SHA256SUMS"] = ("\n".join(sums) + "\n").encode()
    nx.q[base + rpath] = rec_raw
    nx.q[base + "index.json"] = json.dumps({"drop": drop, "files": files, "images": {}}).encode()
    nx.q[q] = bundle if served is None else served


class FakeLedger:
    def __init__(self, records, imports=None):
        self.recs, self.imps = records, dict(imports or {})
        self.staged, self.pushed = {}, 0
        self.fail_push = 0
        self.log = []

    def clone(self):
        self.log.append("clone")

    def records(self):
        return self.recs

    def imports(self):
        return self.imps

    def write_import(self, rec):
        self.staged[rec["name"]] = rec

    def commit_push(self, message):
        if self.fail_push:
            self.fail_push -= 1
            raise LedgerError("git push failed (exit 1): rejected")
        self.imps.update(self.staged)
        self.staged = {}
        self.pushed += 1


class FakeGitLab:
    def __init__(self):
        self.open = []     # [{iid, source_branch, author: {id}, web_url}]
        self.calls = []
        self.next = 20
        self.fail = None

    def _check(self, what):
        self.calls.append(what)
        if self.fail == what:
            raise GitLabError("%s: GitLab answered 502" % what)

    def me(self):
        return 7

    def find_open_mr(self, branch):
        self._check("find")
        for m in self.open:
            if m["source_branch"] == branch:
                return m
        return None

    def open_mrs(self, author_id):
        self._check("open_mrs")
        return list(self.open)

    def create_mr(self, branch, title, description):
        self._check("create")
        self.next += 1
        mr = {"iid": self.next, "web_url": "https://vet-git01.lab/mr/%d" % self.next,
              "source_branch": branch, "author": {"id": 7}, "title": title, "description": description}
        self.open.append(mr)
        return mr

    def note(self, iid, body):
        self._check("note")
        self.calls.append(("note", iid, body))

    def close(self, iid):
        self._check("close")
        self.calls.append(("close", iid))
        self.open = [m for m in self.open if m["iid"] != iid]


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = self._t.name
        self.n = 0
        self.dmz, (self.c1, self.c2, self.c3) = make_dmz(self.root)
        self.full = bundle_of(self.root, self.dmz, self.c3, "full")
        self.nx = FakeNexus()
        self.gl = FakeGitLab()

    def vet(self, bare):
        self.n += 1
        return ci.VetCatalog(os.path.join(self.root, "vet-work-%d" % self.n), bare.as_uri(), TOKEN, None)

    def go(self, ledger, bare, dry=False, vet=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ci.run(self.nx, ledger, vet or self.vet(bare), self.gl, dry, NOW, ENV_CI,
                        os.path.join(self.root, "drops-%d" % self.n))
        return rc, out.getvalue()

    def ledger_for(self, *drops, imports=None):
        return FakeLedger({d: {"status": "loaded", "name": d} for d in drops}, imports)

    def branch_info(self, bare, branch):
        msg = git(bare, "log", "-1", "--format=%B", branch)
        trailers = dict(line.split(": ", 1) for line in msg.splitlines() if ": " in line and line[0].isupper())
        return msg.splitlines()[0], trailers

    def refs(self, bare):
        return git(bare, "for-each-ref", "--format=%(refname)").splitlines()


class FirstImport(Base):
    def test_first_import_opens_mr(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + self.c3[:12]
        self.assertIn("refs/heads/" + branch, self.refs(bare))
        self.assertEqual(git(bare, "rev-parse", branch + ":catalog"), git(self.dmz, "rev-parse", self.c3 + ":catalog"))
        self.assertEqual(git(bare, "show", branch + ":.gitlab-ci.yml"), "# vet's own CI")
        subject, trailers = self.branch_info(bare, branch)
        self.assertEqual(subject, "catalog: import DMZ catalog %s (drop-20261125-1-catalog)" % self.c3[:12])
        self.assertEqual(trailers, {"DMZ-Commit": self.c3, "Drop": "drop-20261125-1-catalog",
                                    "Bundle-SHA256": sha(self.full)})
        self.assertEqual(git(bare, "show", branch + ":.dmz-import"), self.c3)
        self.assertEqual(len(self.gl.open), 1)
        mr = self.gl.open[0]
        self.assertIn("first import, no ancestry check", mr["description"])
        rec = ld.imps["drop-20261125-1-catalog"]
        self.assertEqual((rec["status"], rec["first_import"], rec["branch"]), ("mr-opened", True, branch))
        self.assertEqual(rec["mr"], {"iid": mr["iid"], "url": mr["web_url"]})
        self.assertEqual((rec["dmz_commit"], rec["bundle_sha256"], rec["last_imported"]), (self.c3, sha(self.full), None))
        self.assertEqual(rec["pipeline_url"], ENV_CI["CI_PIPELINE_URL"])
        self.assertIn("OK drop-20261125-1-catalog mr-opened !%d %s\n" % (mr["iid"], mr["web_url"]), out)
        self.assertTrue(out.rstrip().splitlines()[-1].startswith("SUMMARY"))
        self.assertEqual(ld.pushed, 1)

    def test_first_import_when_vet_main_has_no_catalog_folder(self):
        bare = make_vet(self.root, no_catalog=True)
        self.assertNotIn("catalog", git(bare, "ls-tree", "--name-only", "main").splitlines())
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + self.c3[:12]
        self.assertEqual(git(bare, "rev-parse", branch + ":catalog"), git(self.dmz, "rev-parse", self.c3 + ":catalog"))
        self.assertEqual(git(bare, "show", branch + ":.dmz-import"), self.c3)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["status"], "mr-opened")
        self.assertTrue(ld.imps["drop-20261125-1-catalog"]["first_import"])

    def test_enclave_only_edit_shows_in_mr(self):
        bare = make_vet(self.root, local=True)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        rc, out = self.go(self.ledger_for("drop-20261125-1-catalog"), bare)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + self.c3[:12]
        self.assertNotIn("catalog/local.yaml", git(bare, "ls-tree", "-r", "--name-only", branch).splitlines())

    def changed_files(self, bare, branch):
        return git(bare, "diff", "--name-only", "main", branch).splitlines()

    def test_unchanged_is_no_change(self):
        # (c) the catalog and the baseline file are both identical: no MR.
        bare = make_vet(self.root, same_as=self.c3, dmz=self.dmz, trailer=self.c3)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.refs(bare), ["refs/heads/main"])
        self.assertEqual(self.gl.calls, [])
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["status"], "no-change")
        self.assertIn("OK drop-20261125-1-catalog no-change", out)

    def test_identical_catalog_but_no_baseline_opens_a_baseline_only_mr(self):
        # (a) the first drop, with catalog/ already in sync: the MR changes only .dmz-import.
        bare = make_vet(self.root, same_as=self.c3, dmz=self.dmz)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + self.c3[:12]
        self.assertEqual(self.changed_files(bare, branch), [".dmz-import"])
        self.assertEqual(git(bare, "show", branch + ":.dmz-import"), self.c3)
        desc = self.gl.open[0]["description"]
        self.assertIn("only records where the import baseline stands", desc)
        self.assertNotIn("drift", desc)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["status"], "mr-opened")

    def test_identical_catalog_with_an_older_baseline_advances_it(self):
        # (b) the file names C1, the catalog already matches C3: the MR moves the file to C3.
        bare = make_vet(self.root, same_as=self.c3, dmz=self.dmz, trailer=self.c1)
        make_drop(self.nx, "drop-20261125-2-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-2-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + self.c3[:12]
        self.assertEqual(self.changed_files(bare, branch), [".dmz-import"])
        self.assertEqual(git(bare, "show", branch + ":.dmz-import"), self.c3)
        rec = ld.imps["drop-20261125-2-catalog"]
        self.assertEqual((rec["status"], rec["last_imported"]), ("mr-opened", self.c1))


class Ancestry(Base):
    def test_descendant_lists_commits_since(self):
        bare = make_vet(self.root, trailer=self.c1)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        desc = self.gl.open[0]["description"]
        self.assertIn(self.c3[:12] + " Dmz Dev: c3", desc)
        self.assertIn(self.c2[:12] + " Dmz Dev: c2", desc)
        self.assertNotIn(self.c1[:12], desc.replace(self.c1, ""))
        self.assertNotIn("first import", desc)
        rec = ld.imps["drop-20261125-1-catalog"]
        self.assertEqual((rec["last_imported"], rec["first_import"]), (self.c1, False))

    def test_squash_merged_history_still_checks_ancestry(self):
        # main has no trailer (a squash merge dropped it) but .dmz-import holds C1.
        bare = make_vet(self.root, trailer=self.c1, squashed=True)
        self.assertNotIn("DMZ-Commit", git(bare, "log", "main", "--format=%B"))
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["last_imported"], self.c1)
        self.assertNotIn("first import", self.gl.open[0]["description"])
        # and a bundle that is not a descendant of the file's commit is refused
        bare2 = make_vet(tempfile.mkdtemp(dir=self.root), trailer=self.c3, squashed=True)
        older = bundle_of(self.root, self.dmz, self.c2, "older")
        make_drop(self.nx, "drop-20261125-2-catalog", older, self.c2)
        ld = self.ledger_for("drop-20261125-2-catalog")
        rc, out = self.go(ld, bare2)
        self.assertEqual(ld.imps["drop-20261125-2-catalog"]["reason"]["code"], "REFUSED_NOT_DESCENDANT")

    def test_bad_baseline_file_is_refused(self):
        bad = {"empty": "", "short": self.c1[:20] + "\n", "no newline": self.c1,
               "upper case": self.c1.upper() + "\n", "two lines": self.c1 + "\n" + self.c2 + "\n",
               "text": "hello\n"}
        for label, content in bad.items():
            with self.subTest(label):
                bare = make_vet(tempfile.mkdtemp(dir=self.root), baseline=content)
                self.gl = FakeGitLab()
                make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
                ld = self.ledger_for("drop-20261125-1-catalog")
                rc, out = self.go(ld, bare)
                self.assertEqual(rc, 2, out)
                self.assertEqual(ld.imps["drop-20261125-1-catalog"]["reason"]["code"], "REFUSED_BAD_BASELINE")
                self.assertEqual(self.refs(bare), ["refs/heads/main"])
                self.assertEqual(self.gl.calls, [])

    def test_trailers_are_not_trusted(self):
        # A trailer for C3 on main, but no file: the baseline is "none", so this is a first import.
        bare = make_vet(self.root)
        seed = Path(self.root) / "vet-seed"
        git(seed, "commit", "-q", "--allow-empty", "-m", "x\n\nDMZ-Commit: " + self.c3)
        git(seed, "push", "-q", bare.as_uri(), "main")
        older = bundle_of(self.root, self.dmz, self.c2, "older")
        make_drop(self.nx, "drop-20261125-1-catalog", older, self.c2)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["status"], "mr-opened")
        self.assertTrue(ld.imps["drop-20261125-1-catalog"]["first_import"])

    def test_not_descendant_refused(self):
        other, (o1, o2) = make_dmz(self.root, ("u1", "u2"), name="other")
        cases = {"older commit": (bundle_of(self.root, self.dmz, self.c2, "older"), self.c2),
                 "unrelated history": (bundle_of(self.root, other, o2, "unrelated"), o2)}
        for label, (bundle, commit) in cases.items():
            with self.subTest(label):
                bare = make_vet(tempfile.mkdtemp(dir=self.root), trailer=self.c3)
                self.gl = FakeGitLab()
                make_drop(self.nx, "drop-20261125-1-catalog", bundle, commit)
                ld = self.ledger_for("drop-20261125-1-catalog")
                rc, out = self.go(ld, bare)
                self.assertEqual(rc, 2, out)
                self.assertEqual(self.refs(bare), ["refs/heads/main"])
                self.assertEqual(self.gl.calls, [])
                rec = ld.imps["drop-20261125-1-catalog"]
                self.assertEqual((rec["status"], rec["reason"]["code"]), ("refused", "REFUSED_NOT_DESCENDANT"))
                self.assertIn("OK drop-20261125-1-catalog refused REFUSED_NOT_DESCENDANT", out)


class BadBundles(Base):
    def refuse(self, code, bundle=None, commit=None, bare=None, **kw):
        bare = bare or make_vet(tempfile.mkdtemp(dir=self.root))
        make_drop(self.nx, "drop-20261125-1-catalog", bundle or self.full, commit or self.c3, **kw)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 2, out)
        rec = ld.imps["drop-20261125-1-catalog"]
        self.assertEqual((rec["status"], rec["reason"]["code"]), ("refused", code), out)
        self.assertEqual(self.refs(bare), ["refs/heads/main"])
        self.assertEqual(self.gl.calls, [])
        self.assertIn("OK drop-20261125-1-catalog refused " + code, out)
        return rec

    def test_corrupt_byte_is_refused_hash(self):
        bad = bytearray(self.full)
        bad[-5] ^= 0xFF
        self.refuse("REFUSED_HASH", served=bytes(bad))

    def test_valid_bundle_under_the_wrong_hash(self):
        other = bundle_of(self.root, self.dmz, self.c2, "other")
        self.refuse("REFUSED_HASH", served=other)

    def test_index_path_not_the_records_digest(self):
        self.refuse("REFUSED_HASH", index_hex="a" * 64)

    def test_shallow_bundle_is_refused(self):
        shallow = bundle_of(self.root, self.dmz, self.c3, "shallow", depth=1)
        self.refuse("REFUSED_BAD_BUNDLE", bundle=shallow)

    def test_a_fetch_failure_is_refused_bad_bundle(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        vet = self.vet(bare)
        real = vet._run

        def run(*args, cwd=None):
            if args[0] == "fetch":
                raise LedgerError("git fetch failed (exit 128): bundle did not send all necessary objects")
            return real(*args, cwd=cwd)
        with mock.patch.object(vet, "_run", run):
            ld = self.ledger_for("drop-20261125-1-catalog")
            rc, out = self.go(ld, bare, vet=vet)
        self.assertEqual(rc, 2, out)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["reason"]["code"], "REFUSED_BAD_BUNDLE")

    def test_verify_must_report_complete_history(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        vet = self.vet(bare)
        real = vet._run

        def run(*args, cwd=None):
            if args[:2] == ("bundle", "verify"):
                return "The bundle requires this ref:\n%s\nis okay\n" % self.c1
            return real(*args, cwd=cwd)
        ld = self.ledger_for("drop-20261125-1-catalog")
        with mock.patch.object(vet, "_run", run):
            rc, out = self.go(ld, bare, vet=vet)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["reason"]["code"], "REFUSED_BAD_BUNDLE")

    def test_refusals_after_the_record_parsed_keep_the_audit_trail(self):
        bad = bytearray(self.full)
        bad[-5] ^= 0xFF
        rec = self.refuse("REFUSED_HASH", served=bytes(bad))
        self.assertEqual((rec["dmz_commit"], rec["bundle_sha256"]), (self.c3, sha(bytes(bad))))
        self.nx = FakeNexus()
        rec = self.refuse("REFUSED_BAD_RECORD", record={"product_id": "other"})
        self.assertEqual((rec["dmz_commit"], rec["bundle_sha256"]), (self.c3, sha(self.full)))

    def test_second_head_is_refused(self):
        two = bundle_of(self.root, self.dmz, self.c3, "two", extra_heads=("other",))
        self.refuse("REFUSED_BUNDLE_HEAD", bundle=two)

    def test_head_not_the_records_commit_is_refused(self):
        older = bundle_of(self.root, self.dmz, self.c2, "older")
        self.refuse("REFUSED_BUNDLE_HEAD", bundle=older, commit=self.c3)

    def test_commit_with_no_catalog_is_refused(self):
        plain, (p1,) = make_dmz(self.root, ("p1",), name="plain")
        shutil.rmtree(plain / "catalog")
        git(plain, "add", "-A")
        git(plain, "commit", "-q", "-m", "no catalog")
        p2 = git(plain, "rev-parse", "HEAD")
        self.refuse("REFUSED_NO_CATALOG", bundle=bundle_of(self.root, plain, p2, "nocat"), commit=p2)

    def test_two_content_files_is_refused_bad_drop(self):
        self.refuse("REFUSED_BAD_DROP", extra_content=True)

    def test_bad_records_are_refused(self):
        bad = {"wrong product": {"product_id": "other"}, "wrong ecosystem": {"ecosystem": "oci"},
               "no commit": {"catalog_commit": None}, "short commit": {"catalog_commit": "abc"},
               "bad digest": {"digest": "sha256:xyz"}, "no tool": {"tool": None},
               "not verified": {"verification": {"method": "git-bundle", "result": "failed", "tool": {"name": "git", "version": "1"}}},
               "bad drop_path": {"drop_path": "content/catalog/other.bundle"},
               "credential in url": {"source_url": "https://u:p@dmz-git01.lab/x.git"}}
        for label, patch in bad.items():
            with self.subTest(label):
                self.refuse("REFUSED_BAD_RECORD", record=patch)

    def test_record_bytes_not_matching_sums_is_refused_bad_record(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        self.nx.q["drops/drop-20261125-1-catalog/records/catalog/dmz-catalog.json"] += b" "
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(ld.imps["drop-20261125-1-catalog"]["reason"]["code"], "REFUSED_BAD_RECORD")


class IndexOnly(Base):
    def test_no_dmz_file_is_checked_out_to_disk(self):
        # A DMZ-only file reaches the branch's tree but never the vet job's working tree, so a file
        # name this OS can't write, a filter or a hook in the DMZ's tree can't run or fail there.
        (self.dmz / "catalog" / "entries" / "dmz-only.yaml").write_text("x: 1\n")
        git(self.dmz, "add", "-A")
        git(self.dmz, "commit", "-q", "-m", "c4")
        c4 = git(self.dmz, "rev-parse", "HEAD")
        bundle = bundle_of(self.root, self.dmz, c4, "withextra")
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", bundle, c4)
        vet = self.vet(bare)
        rc, out = self.go(self.ledger_for("drop-20261125-1-catalog"), bare, vet=vet)
        self.assertEqual(rc, 0, out)
        branch = "dmz/" + c4[:12]
        self.assertIn("catalog/entries/dmz-only.yaml", git(bare, "ls-tree", "-r", "--name-only", branch).splitlines())
        self.assertFalse(os.path.exists(os.path.join(vet.workdir, "catalog", "entries", "dmz-only.yaml")))
        self.assertFalse(os.path.exists(os.path.join(vet.workdir, ".git", "dmz-import.tmp")))
        self.assertEqual(git(bare, "show", branch + ":.dmz-import"), c4)
        self.assertEqual(git(bare, "show", branch + ":catalog/entries/a.yaml"), "rev: 2")


class Supersede(Base):
    def test_older_pending_superseded(self):
        bare = make_vet(self.root)
        old, new = "drop-20261124-3-catalog", "drop-20261125-1-catalog"
        make_drop(self.nx, new, self.full, self.c3)
        ld = self.ledger_for(new, old)
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        self.assertEqual(ld.imps[new]["status"], "mr-opened")
        self.assertEqual((ld.imps[old]["status"], ld.imps[old]["superseded_by"]), ("superseded", new))
        self.assertIn("OK %s superseded by %s" % (old, new), out)
        self.assertEqual(ld.pushed, 1)

    def test_pending_order_is_by_date_then_number(self):
        recs = {n: {"status": "loaded"} for n in (
            "drop-20261125-2-catalog", "drop-20261125-10-catalog", "drop-20261124-99-catalog",
            "drop-20261125-3-oci", "drop-20261125-4-catalog")}
        recs["drop-20261125-4-catalog"]["status"] = "rejected"
        self.assertEqual(ci.pending(recs, {"drop-20261124-99-catalog": {}}),
                         ["drop-20261125-2-catalog", "drop-20261125-10-catalog"])

    def test_after_a_refusal_the_older_stays_pending(self):
        bare = make_vet(self.root)
        old, new = "drop-20261124-3-catalog", "drop-20261125-1-catalog"
        make_drop(self.nx, new, self.full, self.c3, record={"product_id": "other"})
        ld = self.ledger_for(new, old)
        rc, out = self.go(ld, bare)
        self.assertEqual(ld.imps[new]["status"], "refused")
        self.assertNotIn(old, ld.imps)
        self.assertEqual(ci.pending(ld.recs, ld.imps), [old])

    def test_older_open_mr_closed(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        # !5 is for C1, which is in the new bundle's history.
        self.gl.open = [
            {"iid": 5, "source_branch": "dmz/" + self.c1[:12], "author": {"id": 7}, "web_url": "u5"},
            {"iid": 6, "source_branch": "dmz/bbbbbbbbbbbb", "author": {"id": 99}, "web_url": "u6"},
            {"iid": 8, "source_branch": "feature/x", "author": {"id": 7}, "web_url": "u8"}]
        rc, out = self.go(self.ledger_for("drop-20261125-1-catalog"), bare)
        self.assertEqual(rc, 0, out)
        new = [m for m in self.gl.open if m["source_branch"] == "dmz/" + self.c3[:12]][0]
        notes = [c for c in self.gl.calls if isinstance(c, tuple) and c[0] == "note"]
        closes = [c for c in self.gl.calls if isinstance(c, tuple) and c[0] == "close"]
        self.assertEqual([n[1] for n in notes], [5])
        self.assertIn("!%d" % new["iid"], notes[0][2])
        self.assertEqual(closes, [("close", 5)])
        self.assertEqual(sorted(m["iid"] for m in self.gl.open), [6, 8, new["iid"]])

    def test_a_newer_drop_with_an_older_catalog_leaves_the_newer_mr_open(self):
        bare = make_vet(self.root, trailer=self.c1)
        c2bundle = bundle_of(self.root, self.dmz, self.c2, "c2only")
        make_drop(self.nx, "drop-20261125-2-catalog", c2bundle, self.c2)
        # !1 is open for C3. The later drop carries C2, which does not contain C3.
        self.gl.open = [{"iid": 1, "source_branch": "dmz/" + self.c3[:12], "author": {"id": 7}, "web_url": "u1"}]
        rc, out = self.go(self.ledger_for("drop-20261125-2-catalog"), bare)
        self.assertEqual(rc, 0, out)
        self.assertFalse([c for c in self.gl.calls if isinstance(c, tuple)], self.gl.calls)
        self.assertIn(1, [m["iid"] for m in self.gl.open])
        new = [m for m in self.gl.open if m["iid"] != 1][0]
        self.assertIn("left open", new["description"])
        self.assertIn("!1", new["description"])

    def test_rerun_after_fault_reuses_open_mr(self):
        bare = make_vet(self.root)
        drop = "drop-20261125-1-catalog"
        make_drop(self.nx, drop, self.full, self.c3)
        ld = self.ledger_for(drop)
        ld.fail_push = 1
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR GIT ", out)
        self.assertNotIn(drop, ld.imps)
        first = self.gl.open[0]["iid"]
        rc, out = self.go(ld, bare)  # a new vet clone; the branch is pushed again, by force
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.gl.open), 1)
        self.assertEqual(ld.imps[drop]["mr"]["iid"], first)
        self.assertEqual(self.gl.calls.count("create"), 1)


class Faults(Base):
    def test_faults_write_no_record(self):
        drop = "drop-20261125-1-catalog"
        make_drop(self.nx, drop, self.full, self.c3)

        def nexus_fault(ld, bare):
            self.nx.fail_get = "SHA256SUMS"
            return bare

        def push_fault(ld, bare):
            hook = bare / "hooks" / "pre-receive"
            hook.write_text("#!/bin/sh\nexit 1\n", newline="\n")
            hook.chmod(0o755)
            return bare

        def gitlab_fault(ld, bare):
            self.gl.fail = "create"
            return bare

        cases = [("NEXUS", nexus_fault, make_vet), ("GIT", push_fault, make_vet),
                 ("GITLAB", gitlab_fault, make_vet)]
        for code, setup, mk in cases:
            with self.subTest(code):
                self.nx.fail_get, self.gl, self.root2 = None, FakeGitLab(), tempfile.mkdtemp(dir=self.root)
                bare = mk(self.root2)
                ld = self.ledger_for(drop)
                setup(ld, bare)
                rc, out = self.go(ld, bare)
                self.assertEqual(rc, 1, out)
                self.assertIn("ERROR %s " % code, out)
                self.assertEqual(ld.imps, {})
                self.assertEqual(ld.pushed, 0)

    def test_malformed_gitlab_answer_is_a_fault(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        self.gl.create_mr = lambda *a: {"no": "iid"}
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR GITLAB ", out)
        self.assertEqual((ld.imps, ld.pushed), ({}, 0))

    def test_a_full_disk_is_a_fault_not_a_refusal(self):
        bare = make_vet(self.root)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        vet = self.vet(bare)
        real = vet._run

        def run(*args, cwd=None):
            if args[0] == "fetch":
                raise LedgerError("git fetch failed (exit 128): write error: No space left on device")
            return real(*args, cwd=cwd)
        ld = self.ledger_for("drop-20261125-1-catalog")
        with mock.patch.object(vet, "_run", run):
            rc, out = self.go(ld, bare, vet=vet)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR GIT ", out)
        self.assertEqual(ld.imps, {})

    def test_dry_run_writes_nothing(self):
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        vet = mock.Mock()
        rc, out = self.go(ld, None, dry=True, vet=vet)
        self.assertEqual(rc, 0)
        self.assertIn("PLAN import drop-20261125-1-catalog\n", out)
        self.assertEqual(vet.mock_calls, [])
        self.assertEqual((self.gl.calls, ld.staged, ld.imps, ld.pushed), ([], {}, {}, 0))

    def test_nothing_to_import(self):
        ld = self.ledger_for("drop-20261125-1-oci", imports={})
        rc, out = self.go(ld, None, vet=mock.Mock())
        self.assertEqual(rc, 0)
        self.assertIn("NOTHING TO IMPORT\n", out)
        ld = self.ledger_for("drop-20261125-1-catalog", imports={"drop-20261125-1-catalog": {}})
        self.assertIn("NOTHING TO IMPORT", self.go(ld, None, vet=mock.Mock())[1])


class BaselineFault(Base):
    def test_a_git_fault_reading_the_baseline_is_a_fault_not_no_baseline(self):
        bare = make_vet(self.root, trailer=self.c1)
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        vet = self.vet(bare)
        real = vet._run

        def run(*args, cwd=None):
            if args[0] == "ls-tree":
                raise LedgerError("git ls-tree failed (exit 128): fatal: bad object")
            return real(*args, cwd=cwd)
        ld = self.ledger_for("drop-20261125-1-catalog")
        with mock.patch.object(vet, "_run", run):
            rc, out = self.go(ld, bare, vet=vet)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR GIT", out)
        self.assertEqual((ld.imps, ld.pushed, self.gl.calls), ({}, 0, []))
        self.assertEqual(self.refs(bare), ["refs/heads/main"])

    def test_an_empty_answer_is_no_baseline(self):
        bare = make_vet(self.root)   # main has no .dmz-import
        make_drop(self.nx, "drop-20261125-1-catalog", self.full, self.c3)
        ld = self.ledger_for("drop-20261125-1-catalog")
        rc, out = self.go(ld, bare)
        self.assertEqual(rc, 0, out)
        self.assertTrue(ld.imps["drop-20261125-1-catalog"]["first_import"])


class Description(unittest.TestCase):
    def test_description_neutralises_dmz_text(self):
        subjects = ["/close", "/label ~x", "@all", "```", "x /merge", "tab\there  /close",
                    "y" * 500]
        commits = [("%040x" % i, "Eve \x1b[31mred\x1b[0m", s) for i, s in enumerate(subjects)]
        text = ci.describe("drop-20261125-1-catalog", "a" * 40, "b" * 40, commits, 0)
        lines = text.splitlines()
        shown = [ln for ln in lines if ln.startswith("    ")]
        self.assertEqual(len(shown), len(subjects))
        for ln in lines:
            self.assertFalse(ln.startswith("/"), ln)
            self.assertFalse(any(ord(c) < 32 or ord(c) == 127 for c in ln), repr(ln))
            self.assertLessEqual(len(ln), 200)
        for s in ("/close", "/label ~x", "@all", "x /merge"):
            self.assertTrue(any(s in ln and ln.startswith("    ") for ln in lines), s)
        # Nothing from DMZ text sits outside the indented block.
        for ln in lines:
            if not ln.startswith("    "):
                self.assertNotIn("@all", ln)
                self.assertNotIn("Eve", ln)

    def test_more_than_the_limit_says_and_n_more(self):
        subjects = ["s%d" % i for i in range(250)]
        _, c = make_dmz_log(subjects)
        rows, more = c
        self.assertEqual((len(rows), more), (200, 50))
        text = ci.describe("drop-20261125-1-catalog", "a" * 40, None, rows, more)
        self.assertEqual(len([ln for ln in text.splitlines() if ln.startswith("    ")]), 200)
        self.assertIn("and 50 more", text)


def make_dmz_log(subjects):
    """250 real commits, read back through VetCatalog.commits."""
    with tempfile.TemporaryDirectory() as root:
        repo = Path(root) / "r"
        git(root, "init", "-q", "-b", "main", str(repo))
        for s in subjects:
            git(repo, "commit", "-q", "--allow-empty", "-m", s)
        vet = ci.VetCatalog(str(repo), "file:///none", TOKEN, None)
        return None, vet.commits(None, "HEAD")


class MainTests(unittest.TestCase):
    def test_main_never_prints_secrets(self):
        secrets = {"CATALOG_TOKEN": "tok-S3CR3T-catalog", "BUNDLES_TOKEN": "tok-S3CR3T-bundles",
                   "INTAKE_JOB_PASSWORD": "pw-S3CR3T-job"}
        env = dict(secrets, NEXUS_URL="https://10.0.0.2", INTAKE_JOB_USER="intake-job",
                   BUNDLES_URL="file:///nowhere/b.git", CATALOG_URL="file:///nowhere/c.git",
                   CATALOG_PROJECT="supply-chain/catalog", CI_API_V4_URL="https://10.0.0.3/api/v4", LAB_CA="")
        # Real git classes: the first run fails to clone the ledger; the dry run has a fake one.
        for dry in ("false", "true"):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                if dry == "true":
                    ld = FakeLedger({"drop-20261125-1-catalog": {"status": "loaded"}})
                    with mock.patch.object(ci, "Ledger", lambda *a, **k: ld):
                        rc = ci.main([], dict(env, INTAKE_DRY_RUN=dry))
                else:
                    rc = ci.main([], dict(env, INTAKE_DRY_RUN=dry))
            text = out.getvalue() + err.getvalue()
            self.assertEqual(rc, 0 if dry == "true" else 1, text)
            self.assertIn("SUMMARY", text.splitlines()[-1])
            for v in secrets.values():
                self.assertNotIn(v, text)

    def test_real_git_errors_redact_the_token(self):
        vet = ci.VetCatalog(tempfile.mkdtemp(), "file:///nowhere/" + TOKEN, TOKEN, None)
        self.addCleanup(shutil.rmtree, vet.workdir, True)
        os.rmdir(vet.workdir)
        with self.assertRaises(LedgerError) as cm:
            vet.clone()
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_main_missing_variables(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ci.main([], {"CATALOG_TOKEN": "tok-S3CR3T"})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_CONFIG", out.getvalue())
        self.assertNotIn("tok-S3CR3T", out.getvalue())


if __name__ == "__main__":
    unittest.main()
