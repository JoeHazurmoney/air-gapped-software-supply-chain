"""One git branch, read and written as JSON files, for the vetting job (story P1-F4-S1).

Adapted from lab/seed/intake/bin/ledger.py (story P1-F3-S2), which this job cannot import.
A later fix to the shared parts (the token handling, the redaction) should be made in both
files. Differences: the branch and the user name are parameters, because the job uses it
twice (the `bundles` branch with `vetting-bot`, and the catalog with `gitlab-ci-token`);
files are read from any directory and written only as `vetting/drop-*.json`, as a vetting
record, `records/sha256/<xx>/<hex>/<drop>/<path-hash>.json` (story P1-F4-S4), or as a report file
for the reviewer, `reports/<drop>/index.html` and `reports/<drop>/<hex>/secrets.json` (story P1-F4-S5).

`vetting/<name>.json` is the verdict record of a vetted drop. `records/...` holds one record per
file in it. Every change is a git commit
pushed to the remote. A git failure raises GitError, a transient fault: the job writes no
verdict for that drop. The token goes to git only through GIT_CONFIG_* environment
variables, never argv or the URL (the header is scoped to the remote URL), and is removed
from any git output put in an error. Python 3.12, standard library.
"""
import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

# A verdict file: a drop name (the same shape as the DMZ's) with an optional kind suffix.
_DROP = r"drop-[0-9]{8}-[0-9]+(-[a-z]+)?"
_NAME = re.compile(r"vetting/%s\.json" % _DROP)
# A record of one file: the first two hex digits of its sha256, the whole sha256, the drop it came
# in, and a 16-hex hash of its path. The first folder must be the first two digits of the second.
_RECORD = re.compile(r"records/sha256/(?P<xx>[0-9a-f]{2})/(?P<hex>[0-9a-f]{64})/(?P<drop>%s)/[0-9a-f]{16}\.json"
                     % _DROP)
_DROP_ONLY = re.compile(_DROP)
# A report file kept on the branch: the drop's page, or one image's secret scan (story P1-F4-S5).
_REPORT = re.compile(r"reports/(?P<drop>%s)/(index\.html|[0-9a-f]{64}/secrets\.json)" % _DROP)


class GitError(Exception):
    """A transient fault (clone, commit or push failed, or a file was unreadable)."""


class GitBranch:
    def __init__(self, workdir, remote_url, user, token, cafile, branch,
                 author=("vetting-bot", "vetting-bot@vet-git01"), git="git"):
        self.workdir = workdir
        self.remote_url = remote_url
        self.token = token
        self.cafile = cafile
        self.branch = branch
        self.author = author
        self.git = git
        self._header = "Basic " + base64.b64encode(
            ("%s:%s" % (user, token)).encode()).decode()

    def _env(self):
        # Scoped to the remote's URL, so the token goes nowhere else even if git follows a redirect.
        cfg = [("http.%s.extraHeader" % self.remote_url, "Authorization: " + self._header)]
        if self.cafile:
            cfg.append(("http.%s.sslCAInfo" % self.remote_url, self.cafile))
        env = dict(os.environ)
        env["GIT_CONFIG_COUNT"] = str(len(cfg))
        for i, (k, v) in enumerate(cfg):
            env["GIT_CONFIG_KEY_%d" % i] = k
            env["GIT_CONFIG_VALUE_%d" % i] = v
        env["GIT_TERMINAL_PROMPT"] = "0"
        for who in ("AUTHOR", "COMMITTER"):
            env["GIT_%s_NAME" % who] = self.author[0]
            env["GIT_%s_EMAIL" % who] = self.author[1]
        return env

    def _redact(self, text):
        secrets = {self.token, self._header, self._header.split(" ", 1)[1]}
        for s in sorted(secrets, key=len, reverse=True):
            if s:
                text = text.replace(s, "***")
        return text

    def _run(self, *args, cwd=None, timeout=None):
        verb = args[2] if args[0] == "-c" else args[0]  # the subcommand, for the error text
        try:
            p = subprocess.run([self.git, *args], cwd=cwd, env=self._env(),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            raise GitError("git %s timed out after %s seconds" % (verb, timeout))
        except OSError as e:
            raise GitError("git %s failed: %s" % (verb, self._redact(str(e))))
        if p.returncode != 0:
            raise GitError("git %s failed (exit %d): %s"
                           % (verb, p.returncode, self._redact(p.stdout.strip())))
        return p.stdout

    def clone(self, timeout=None):
        # core.hooksPath points at nothing, so no hook can run during the clone or its checkout.
        # `timeout` (seconds) is for a branch somebody else wrote: a stuck clone must not stop the run.
        self._run("-c", "core.hooksPath=" + os.devnull, "clone", "--quiet", "--depth", "1",
                  "--single-branch", "--branch", self.branch, self.remote_url, self.workdir,
                  timeout=timeout)

    def refresh(self, timeout=None):
        """Fetch the branch tip into this clone and move to it, so a long run can read what others pushed since.

        Local edits are dropped. A git failure raises GitError.
        """
        self._run("-c", "core.hooksPath=" + os.devnull, "fetch", "--quiet", "--depth", "1", "origin", self.branch,
                  cwd=self.workdir, timeout=timeout)
        self._run("reset", "--hard", "--quiet", "FETCH_HEAD", cwd=self.workdir)

    def head(self):
        """The commit this clone is at: the 40-hex id a verdict records as what it read."""
        return self._run("rev-parse", "HEAD", cwd=self.workdir).strip()

    def read_json_dir(self, sub):
        """File stem to object, for every *.json in `sub`. A missing directory gives {}."""
        out = {}
        d = Path(self.workdir) / sub
        if d.is_dir():
            for f in sorted(d.glob("*.json")):
                try:
                    out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
                except ValueError as e:
                    raise GitError("record %s is not valid JSON: %s" % (f.name, e))
        return out

    def read_text(self, rel):
        """The text of one file in the clone, or None when it is absent."""
        path = Path(self.workdir) / rel
        if not path.is_file():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, ValueError) as e:
            raise GitError("file %s is not readable: %s" % (rel, type(e).__name__))

    def write_json(self, rel, obj):
        rec = _RECORD.fullmatch(rel) if isinstance(rel, str) else None
        if not isinstance(rel, str) or not (_NAME.fullmatch(rel) or (rec and rec["hex"][:2] == rec["xx"])):
            raise ValueError("unsafe record path: %r" % (rel,))
        path = Path(self.workdir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written to a temp file and renamed, so a failed write never leaves a partial verdict
        # that the next `git add -A` would commit. The temp name does not end in .json.
        tmp = path.with_name(path.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(obj, sort_keys=True, indent=2) + "\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return str(path)

    def clear_records(self, drop, keep=()):
        """Stage the deletion of every record of `drop`, and remove the files if they are checked out.

        The paths come from git's index (`git ls-files`), not from the working copy, so a sparse or
        partial checkout still clears all of them. Only a path that matches the record layout for
        exactly this drop is touched. A symlink in the working copy is removed as a link and never
        followed. Returns how many records went. The deletions are committed with the next
        commit_push, so a re-vet replaces the old records in one commit.
        A path in `keep` is left alone: a re-vet that skips a promoted item (#143) keeps its record,
        which holds the approval.
        A git failure, or a file that cannot be removed, raises GitError."""
        if not isinstance(drop, str) or not _DROP_ONLY.fullmatch(drop):
            raise ValueError("not a drop name: %r" % (drop,))
        keep = set(keep)
        listing = self._run("ls-files", "-z", "--", "records/sha256/*/*/%s/*" % drop, cwd=self.workdir)
        paths = []
        for rel in listing.split("\0"):
            m = _RECORD.fullmatch(rel)
            if m and m["drop"] == drop and m["hex"][:2] == m["xx"] and rel not in keep:
                paths.append(rel)
        return self._remove_tracked(paths, "record", 3)

    def clear_reports(self, drop):
        """Stage the deletion of every report file of `drop`, as clear_records does for its records.

        Only `reports/<drop>/index.html` and `reports/<drop>/<hex>/secrets.json` for exactly this drop
        are touched. Returns how many files went. The deletions are committed with the next
        commit_push, so a re-vet replaces the old reports in one commit.
        A git failure, or a file that cannot be removed, raises GitError."""
        if not isinstance(drop, str) or not _DROP_ONLY.fullmatch(drop):
            raise ValueError("not a drop name: %r" % (drop,))
        listing = self._run("ls-files", "-z", "--", "reports/%s/*" % drop, cwd=self.workdir)
        paths = []
        for rel in listing.split("\0"):
            m = _REPORT.fullmatch(rel)
            if m and m["drop"] == drop:
                paths.append(rel)
        return self._remove_tracked(paths, "report", 3)

    def _remove_tracked(self, paths, what, levels):
        """Remove `paths` from the index and the working copy, and up to `levels` empty folders above each."""
        for i in range(0, len(paths), 200):  # in batches, so the command line stays short
            # --sparse: a file outside a sparse checkout is still removed from the index.
            self._run("rm", "-q", "--cached", "--sparse", "--", *paths[i:i + 200], cwd=self.workdir)
        root = os.path.realpath(self.workdir)
        for rel in paths:
            path = Path(root, rel)
            # Never follow a link: a parent folder that is a link could lead outside the clone.
            if os.path.realpath(path.parent) != os.path.join(root, *rel.split("/")[:-1]):
                continue
            try:
                os.unlink(path)  # removes a symlink itself, not its target
            except FileNotFoundError:
                pass  # not checked out (a sparse clone): the index removal is all that was needed
            except OSError as e:
                # A stale file would be added back by the next `git add -A`. Fail the run instead.
                raise GitError("%s %s could not be removed: %s" % (what, rel, type(e).__name__))
            folder = path.parent
            for _ in range(levels):
                try:
                    folder.rmdir()  # only if empty
                except OSError:
                    break
                folder = folder.parent
        return len(paths)

    def put_report(self, rel, src):
        """Copy the file `src` to `rel` in the clone. `rel` must be a report path (see clear_reports).

        Written to a temp file and renamed, as write_json does, so a failed copy leaves no partial
        file for the next `git add -A`. Raises ValueError for any other path."""
        if not isinstance(rel, str) or not _REPORT.fullmatch(rel):
            raise ValueError("unsafe report path: %r" % (rel,))
        path = Path(self.workdir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return str(path)

    def restore(self):
        """Put the working copy and the index back to the last commit, after a failed write. This
        undoes clear_records (its staged deletions too) and drops any file written since. It does not undo a commit: after a failed
        commit_push the run must stop, because the next push would carry that commit.
        A git failure raises GitError."""
        self._run("reset", "--hard", "--quiet", "HEAD", cwd=self.workdir)  # the index too: it holds the deletions
        self._run("clean", "-fdq", cwd=self.workdir)

    def commit_push(self, message):
        self._run("add", "-A", cwd=self.workdir)
        self._run("commit", "--quiet", "-m", message, cwd=self.workdir)
        # ci.skip: no pipeline for a record commit, as with the intake's records.
        self._run("push", "--quiet", "-o", "ci.skip", "origin", "HEAD:refs/heads/" + self.branch,
                  cwd=self.workdir)
