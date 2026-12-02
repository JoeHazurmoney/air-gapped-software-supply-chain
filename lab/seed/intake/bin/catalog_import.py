"""The enclave side of the catalog going inward (story P1-F1-S5).

A `-catalog` drop holds one git bundle of the DMZ catalog. This job turns the newest loaded
one into a merge request on vet-git01's catalog, and a person reviews and merges it.

One run:
  1. Read the ledger. Pick the `loaded` `-catalog` drops with no `imports/<drop>.json`.
  2. For the newest: check the drop (read_drop), fetch the bundle into the vet clone,
     and check that its commit descends from the last imported one (the ancestry check).
  3. Put the bundle's `catalog/` on a branch `dmz/<commit12>` from vet's `main`.
  4. If that changes anything: push the branch, open (or find) the MR, close older bot MRs.
  5. Write `imports/<drop>.json` for it, and `superseded` ones for the older drops.

A verdict (Refused) writes a `refused` record and stops. A fault (Nexus, git, GitLab) writes
no record, so the next run tries again. Python 3.12, standard library only.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone

import verify
from gitlab_api import GitLab, GitLabError
from intake_drop import QRAW, _clean, _iso
from ledger import GitRemote, Ledger, LedgerError
from nexus import Nexus, NexusError

CATALOG_DROP = re.compile(r"^drop-([0-9]{8})-([0-9]+)-catalog$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
_INDEX_PATH = re.compile(r"^sha256/([0-9a-f]{64})/([^/]+)$")
_SOURCE_URL = re.compile(r"^https://[^/@\s]+/[^@\s]+\.git$")
BASELINE = ".dmz-import"
BOT_NAME = "catalog-import-bot"
BOT_EMAIL = "catalog-import-bot@vet-git01"
LINE_MAX = 200
COMMIT_LIMIT = 200


class Refused(Exception):
    """A verdict on a drop, not a fault: it gets a `refused` record."""

    def __init__(self, code, message, **extra):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message
        self.extra = extra  # dmz_commit and bundle_sha256, when known: the audit trail


def pending(records, imports):
    """The `loaded`, unimported `-catalog` drops, oldest first by (date, iid)."""
    out = []
    for name, rec in records.items():
        m = CATALOG_DROP.match(name)
        if m and isinstance(rec, dict) and rec.get("status") == "loaded" and name not in imports:
            out.append(((m.group(1), int(m.group(2))), name))
    return [name for _, name in sorted(out)]


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _has(v, **want):
    return isinstance(v, dict) and all(v.get(k) == w for k, w in want.items())


def check_record(rec, content_path):
    """The acquisition record's fields for a catalog drop (Global Constraints). Raises Refused."""
    def bad(why):
        raise Refused("REFUSED_BAD_RECORD", why)

    if not isinstance(rec, dict):
        bad("the record is not a JSON object")
    if rec.get("product_id") != "dmz-catalog" or rec.get("ecosystem") != "catalog":
        bad("the record is not the DMZ catalog (product_id, ecosystem)")
    if not isinstance(rec.get("digest"), str) or not _DIGEST.match(rec["digest"]):
        bad("the record's digest is not sha256:<64 hex>")
    commit = rec.get("catalog_commit")
    if not isinstance(commit, str) or not _HEX40.match(commit):
        bad("the record's catalog_commit is not 40 hex digits")
    if rec.get("drop_path") != content_path or \
            content_path != "content/catalog/dmz-catalog-%s.bundle" % commit[:12]:
        bad("the record's drop_path is not the drop's bundle")
    size = rec.get("size_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        bad("the record's size_bytes is not a whole number")
    if not isinstance(rec.get("source_url"), str) or not _SOURCE_URL.match(rec["source_url"]):
        bad("the record's source_url is not an https git URL without a credential")
    ver = rec.get("verification")
    if not _has(ver, method="git-bundle", result="verified"):
        bad("the record's verification is not git-bundle, verified")
    for tool in (ver.get("tool"), rec.get("tool")):
        if not _has(tool, name="git") or not isinstance(tool.get("version"), str):
            bad("the record has no git tool and version")


def read_drop(nexus, drop, workdir):
    """Read the loaded drop from quarantine and fetch its bundle into `workdir`.

    Returns {"record", "bundle_path", "bundle_sha256"}. Raises Refused for a verdict and lets
    NexusError through as a fault.
    """
    base = "drops/%s/" % drop
    raw = nexus.get(QRAW, base + verify.SUMS)
    try:
        listed = verify.parse_sums(raw.decode("utf-8"))
    except (UnicodeDecodeError, verify.Reject) as err:
        raise Refused("REFUSED_BAD_DROP", "SHA256SUMS cannot be read (%s)"
                      % getattr(err, "code", "not UTF-8"))
    recs = [(p, s) for p, s in listed if p.startswith("records/catalog/") and p.endswith(".json")
            and "/" not in p[len("records/catalog/"):]]
    conts = [(p, s) for p, s in listed if p.startswith("content/catalog/")
             and "/" not in p[len("content/catalog/"):]]
    if len(recs) != 1 or len(conts) != 1:
        raise Refused("REFUSED_BAD_DROP", "the drop needs exactly one catalog record and one catalog bundle")
    (rec_path, rec_sha), (content_path, content_sha) = recs[0], conts[0]
    rec_raw = nexus.get(QRAW, base + rec_path)
    if hashlib.sha256(rec_raw).hexdigest() != rec_sha:
        raise Refused("REFUSED_BAD_RECORD", "the record does not match SHA256SUMS")
    try:
        record = json.loads(rec_raw.decode("utf-8"))
    except ValueError:
        raise Refused("REFUSED_BAD_RECORD", "the record is not JSON")
    known = {}
    if isinstance(record, dict):
        if isinstance(record.get("catalog_commit"), str) and _HEX40.match(record["catalog_commit"]):
            known["dmz_commit"] = record["catalog_commit"]
        m = _DIGEST.match(record["digest"]) if isinstance(record.get("digest"), str) else None
        if m:
            known["bundle_sha256"] = m.group(1)
    try:
        return _read_bundle(nexus, base, record, content_path, content_sha, workdir)
    except Refused as r:
        for k, v in known.items():
            r.extra.setdefault(k, v)
        raise


def _read_bundle(nexus, base, record, content_path, content_sha, workdir):
    check_record(record, content_path)
    hexdigest = record["digest"][len("sha256:"):]
    try:
        index = json.loads(nexus.get(QRAW, base + "index.json").decode("utf-8"))
        qpath = index["files"][content_path]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused("REFUSED_BAD_DROP", "index.json does not list the bundle")
    name = content_path.rsplit("/", 1)[-1]
    m = _INDEX_PATH.match(qpath) if isinstance(qpath, str) else None
    if not m or m.group(1) != hexdigest or m.group(2) != name or content_sha != hexdigest:
        raise Refused("REFUSED_HASH", "the bundle's stored path does not match the record's digest")
    os.makedirs(workdir, exist_ok=True)
    bundle_path = os.path.join(workdir, name)
    nexus.download(QRAW, qpath, bundle_path)
    actual = _sha256_file(bundle_path)
    if actual != hexdigest:
        raise Refused("REFUSED_HASH", "the stored bundle's sha256 is not the record's digest",
                      bundle_sha256=actual)
    return {"record": record, "bundle_path": bundle_path, "bundle_sha256": actual}


_DISK = ("No space left on device", "Input/output error", "Disk quota exceeded", "Read-only file system")


def _bad_bundle_or_fault(err, why):
    """git failed on the bundle: a verdict, unless the disk is the cause (then a fault)."""
    if any(t in str(err) for t in _DISK):
        raise err
    raise Refused("REFUSED_BAD_BUNDLE", why) from None


class VetCatalog(GitRemote):
    """The clone of vet-git01's catalog. A git failure raises LedgerError, a fault."""

    def __init__(self, workdir, remote_url, token, cafile, git="git"):
        super().__init__(workdir, remote_url, token, cafile, "oauth2", BOT_NAME, BOT_EMAIL, git=git)

    def _g(self, *args):
        return self._run(*args, cwd=self.workdir)

    def clone(self):
        self._run("clone", "--quiet", "--single-branch", "--branch", "main",
                  self.remote_url, self.workdir)

    def last_imported(self):
        """The DMZ commit in `.dmz-import` on origin/main, or None (the first import).

        The file is the baseline, not the trailers: a squash merge drops a trailer. A file that
        is not exactly 40 lowercase hex digits and a newline is REFUSED_BAD_BASELINE (fail closed).
        """
        # ls-tree, not cat-file -e: a git fault must not read as "no baseline" (that would fail open).
        # Only an empty answer means main has no such file.
        if not self._g("ls-tree", "origin/main", "--", BASELINE).strip():
            return None
        text = self._g("show", "origin/main:" + BASELINE)
        if not re.fullmatch(r"[0-9a-f]{40}\n", text):
            raise Refused("REFUSED_BAD_BASELINE", "%s on main is not one 40-digit commit id" % BASELINE)
        return text[:40]

    def load_bundle(self, path, commit):
        """Check the bundle and fetch it into refs/dmz/import, with fsck on."""
        try:
            said = self._g("bundle", "verify", path)
            heads = self._g("bundle", "list-heads", path).split("\n")
        except LedgerError as err:
            _bad_bundle_or_fault(err, "git bundle verify failed")
        if "complete history" not in said:
            raise Refused("REFUSED_BAD_BUNDLE", "the bundle does not hold its whole history")
        heads = [h.strip() for h in heads if h.strip()]
        if heads != ["%s refs/heads/main" % commit]:
            raise Refused("REFUSED_BUNDLE_HEAD", "the bundle's only head must be refs/heads/main at the record's commit")
        self._g("config", "transfer.fsckObjects", "true")
        try:
            self._g("fetch", "--quiet", "--no-tags", path, "+refs/heads/main:refs/dmz/import")
        except LedgerError as err:
            # A shallow bundle passes `bundle verify` and fails here, on its missing history.
            _bad_bundle_or_fault(err, "git could not fetch the whole history from the bundle")
        if self._g("rev-parse", "--verify", "refs/dmz/import^{commit}").strip() != commit:
            raise Refused("REFUSED_BUNDLE_HEAD", "the fetched head is not the record's commit")

    def is_ancestor_of(self, short, commit):
        """True if the commit that `short` (a 12-digit prefix) names is in the fetched history
        and is an ancestor of `commit`."""
        p = self._exec(["rev-parse", "--verify", "--quiet", short + "^{commit}"], self.workdir)
        full = p.stdout.strip()
        if p.returncode != 0 or not _HEX40.match(full):
            return False
        return self._status("merge-base", "--is-ancestor", full, commit, cwd=self.workdir) == 0

    def descends(self, last, commit):
        if self._status("cat-file", "-e", last + "^{commit}", cwd=self.workdir) != 0:
            return False
        return self._status("merge-base", "--is-ancestor", last, commit, cwd=self.workdir) == 0

    def stage(self, commit, branch):
        """Make `branch` from origin/main with catalog/ replaced by the commit's and `.dmz-import`
        set to the commit. True if the staged tree differs from main (catalog/ or the baseline file);
        False only when both are identical."""
        if self._status("cat-file", "-e", commit + ":catalog", cwd=self.workdir) != 0 or \
                self._g("cat-file", "-t", commit + ":catalog").strip() != "tree":
            raise Refused("REFUSED_NO_CATALOG", "the DMZ commit has no catalog/ folder")
        self._g("checkout", "--quiet", "-B", branch, "origin/main")
        # Index-only steps: nothing from the DMZ is ever checked out to disk. The DMZ's file names
        # are untrusted, and a name this OS can't write (or a hook, or a filter) must not matter.
        self._g("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", "catalog")
        self._g("read-tree", "--prefix=catalog/", commit + ":catalog")
        # The baseline file sits outside catalog/, so the catalog tree and its pin stay as sent.
        # It is always written, so an import with an identical catalog still sets or advances it.
        # The blob is made from a file inside .git, never from the working tree.
        # --no-filters keeps the bytes exact, whatever the repo's attributes say.
        tmp = os.path.join(self.workdir, ".git", "dmz-import.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(commit + "\n")
        blob = self._g("hash-object", "-w", "--no-filters", tmp).strip()
        os.remove(tmp)
        self._g("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, BASELINE))
        return self._status("diff", "--cached", "--quiet", cwd=self.workdir) != 0

    def catalog_changed(self):
        """After stage(): does the staged catalog/ differ from main's?"""
        return self._status("diff", "--cached", "--quiet", "--", "catalog", cwd=self.workdir) != 0

    def commits(self, last, commit, limit=COMMIT_LIMIT):
        """([(sha, author, subject)] newest first, how many more there are). Limit `limit`."""
        rng = "%s..%s" % (last, commit) if last else commit
        out = self._g("log", "-z", "--format=%H%x00%an%x00%s", "-n", str(limit), rng)
        parts = out.split("\x00")
        rows = [tuple(parts[i:i + 3]) for i in range(0, len(parts) - 2, 3)]
        total = int(self._g("rev-list", "--count", rng).strip())
        return rows, max(0, total - len(rows))

    def commit(self, message):
        self._g("commit", "--quiet", "-m", message)

    def push(self, branch):
        # Forced, so a rerun after a fault replaces the branch. No push options: the push
        # must start the catalog's validate pipeline on the MR.
        self._g("push", "--quiet", "--force", "origin", "%s:refs/heads/%s" % (branch, branch))


def _text(s):
    """Text from outside, on one line with no control, format or line-separator characters."""
    return "".join(" " if c == "\t" else c for c in str(s)
                   if c == "\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp"))


def _block_line(text):
    line = "    " + _text(text)
    return line if len(line) <= LINE_MAX else line[:LINE_MAX - 3] + "..."


def describe(drop, commit, last, commits, more, kept=(), baseline_only=False):
    """The MR description. DMZ text goes in an indented code block, so GitLab runs no quick action."""
    lines = ["Imports the DMZ catalog at `%s` from drop `%s`." % (commit, drop), ""]
    if baseline_only:
        lines += ["The catalog already matches the DMZ's. This MR only records where the import baseline stands:"
                  " it sets `.dmz-import` to this commit, so later imports are checked against it.", ""]
    if last is None:
        lines += ["This is the first import, no ancestry check was possible: main has no `.dmz-import` file yet."]
        if not baseline_only:
            lines += ["Read the diff for any drift between the two copies of the catalog."]
        lines += ["", "DMZ commits, newest first:", ""]
    else:
        lines += ["The new commit descends from the last imported DMZ commit `%s`." % last, "",
                  "DMZ commits since then, newest first:", ""]
    if commits:
        lines += [_block_line("%s %s: %s" % (sha[:12], author, subject)) for sha, author, subject in commits]
    else:
        lines.append("    (none)")
    if more:
        lines += ["", "and %d more are not listed." % more]
    if kept:
        lines += ["", "Older import MRs left open, because their commits are not all in this one: %s."
                  % ", ".join("!%d" % int(i) for i in kept)]
    lines += ["", "The `.dmz-import` file records this commit as the baseline, so a squash merge is safe."]
    return "\n".join(lines) + "\n"


_RECORD_FIELDS = ("dmz_commit", "bundle_sha256", "last_imported", "first_import", "branch",
                  "mr", "superseded_by", "reason")


def make_import_record(drop, status, now, env, **fields):
    unknown = set(fields) - set(_RECORD_FIELDS)
    if unknown:
        raise TypeError("unknown record fields: %s" % ", ".join(sorted(unknown)))
    rec = {"schema": 1, "name": drop, "status": status, "handled_at": _iso(now),
           "pipeline_url": env.get("CI_PIPELINE_URL")}
    for k in _RECORD_FIELDS:
        rec[k] = fields.get(k)
    return rec


def _say(text):
    print(_clean(text))


def _import_newest(drop, nexus, vet, gitlab, now, env, workdir):
    """Steps 3 to 4. Returns (record fields, OK-line text). A verdict becomes a `refused` record."""
    info = None
    try:
        info = read_drop(nexus, drop, os.path.join(workdir, drop))
        commit = info["record"]["catalog_commit"]
        vet.clone()
        vet.load_bundle(info["bundle_path"], commit)
        last = vet.last_imported()
        if last is not None and not vet.descends(last, commit):
            raise Refused("REFUSED_NOT_DESCENDANT",
                          "the DMZ commit is not a descendant of the last imported commit %s" % last)
        branch = "dmz/" + commit[:12]
        changed = vet.stage(commit, branch)
    except Refused as r:
        got = {"dmz_commit": (info or {}).get("record", {}).get("catalog_commit"),
               "bundle_sha256": (info or {}).get("bundle_sha256")}
        got.update({k: v for k, v in r.extra.items() if v})
        return make_import_record(drop, "refused", now, env, reason={"code": r.code, "message": r.message},
                                  **got), "refused " + r.code
    fields = {"dmz_commit": commit, "bundle_sha256": info["bundle_sha256"], "last_imported": last,
              "first_import": last is None}
    if not changed:
        return make_import_record(drop, "no-change", now, env, **fields), "no-change"
    title = "catalog: import DMZ catalog %s (%s)" % (commit[:12], drop)
    commits, more = vet.commits(last, commit)
    baseline_only = not vet.catalog_changed()
    vet.commit("%s\n\nDMZ-Commit: %s\nDrop: %s\nBundle-SHA256: %s"
               % (title, commit, drop, info["bundle_sha256"]))
    vet.push(branch)
    try:
        me = gitlab.me()
        # Older import MRs close only if their commit is in the new one's history. A newer drop
        # may carry an older catalog, and then the older MR still holds something this one lacks.
        close, kept = [], []
        for old in gitlab.open_mrs(me):
            author = old.get("author") if isinstance(old.get("author"), dict) else {}
            src = str(old.get("source_branch", ""))
            if author.get("id") != me or not src.startswith("dmz/") or src == branch:
                continue
            m = re.fullmatch(r"dmz/([0-9a-f]{12})", src)
            (close if m and vet.is_ancestor_of(m.group(1), commit) else kept).append(int(old["iid"]))
        mr = gitlab.find_open_mr(branch)  # a rerun after a fault finds the MR it opened before
        if mr is None:
            mr = gitlab.create_mr(branch, title, describe(drop, commit, last, commits, more, kept, baseline_only))
        iid, url = int(mr["iid"]), str(mr["web_url"])
        for old in close:
            gitlab.note(old, "Closed: the import in !%d replaces this one and carries its commits." % iid)
            gitlab.close(old)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise GitLabError("GitLab sent an answer this job cannot read") from None
    return make_import_record(drop, "mr-opened", now, env, branch=branch, mr={"iid": iid, "url": url},
                              **fields), "mr-opened !%d %s" % (iid, url)


def _fault_code(err):
    if isinstance(err, NexusError):
        return "NEXUS"
    if isinstance(err, GitLabError):
        return "GITLAB"
    if isinstance(err, LedgerError):
        return "GIT"
    return "IO"


def run(nexus, ledger, vet, gitlab, dry_run, now, env, workdir):
    """One import run. Returns the exit code: 1 after any fault, 2 after a refusal, else 0.

    A refusal is a verdict, recorded and pushed like any import. It exits 2 so the pipeline shows a
    warning (the job allows exit 2) instead of a silent green. A fault is a red failure.
    """
    try:
        ledger.clone()
        todo = pending(ledger.records(), ledger.imports())
        if not todo:
            _say("NOTHING TO IMPORT")
            _say("SUMMARY 0 drops handled")
            return 0
        drop, older = todo[-1], todo[:-1]
        if dry_run:
            _say("PLAN import %s" % drop)
            _say("SUMMARY dry run, 1 import planned, nothing written")
            return 0
        rec, said = _import_newest(drop, nexus, vet, gitlab, now, env, workdir)
        ledger.write_import(rec)
        lines = ["OK %s %s" % (drop, said)]
        if rec["status"] != "refused":
            for name in older:
                ledger.write_import(make_import_record(name, "superseded", now, env, superseded_by=drop))
                lines.append("OK %s superseded by %s" % (name, drop))
        ledger.commit_push("intake: import %s %s" % (drop, rec["status"]))
    except (NexusError, LedgerError, GitLabError, OSError, ValueError) as err:
        _say("ERROR %s %s" % (_fault_code(err), err))
        _say("SUMMARY stopped, no record written")
        return 1
    for line in lines:
        _say(line)
    _say("SUMMARY %d drops handled" % len(lines))
    return 2 if rec["status"] == "refused" else 0


def main(argv=None, env=None):
    env = os.environ if env is None else env
    need = ["NEXUS_URL", "INTAKE_JOB_USER", "INTAKE_JOB_PASSWORD", "BUNDLES_URL", "BUNDLES_TOKEN",
            "CATALOG_URL", "CATALOG_PROJECT", "CATALOG_TOKEN", "CI_API_V4_URL"]
    missing = [k for k in need if not env.get(k)]
    if missing:
        _say("ERROR BAD_CONFIG missing variables: %s" % ", ".join(missing))
        return 1
    dry = env.get("INTAKE_DRY_RUN") or ""
    if dry not in ("true", "false", ""):
        _say("ERROR BAD_CONFIG INTAKE_DRY_RUN must be true, false or empty")
        return 1
    cafile = env.get("LAB_CA") or None
    tmp = tempfile.mkdtemp(prefix="catalog-import-")
    try:
        nexus = Nexus(env["NEXUS_URL"], env["INTAKE_JOB_USER"], env["INTAKE_JOB_PASSWORD"], cafile)
        ledger = Ledger(os.path.join(tmp, "ledger"), env["BUNDLES_URL"], env["BUNDLES_TOKEN"], cafile)
        vet = VetCatalog(os.path.join(tmp, "vet"), env["CATALOG_URL"], env["CATALOG_TOKEN"], cafile)
        gitlab = GitLab(env["CI_API_V4_URL"], env["CATALOG_PROJECT"], env["CATALOG_TOKEN"], cafile)
        return run(nexus, ledger, vet, gitlab, dry == "true", datetime.now(timezone.utc), env,
                   os.path.join(tmp, "drops"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
