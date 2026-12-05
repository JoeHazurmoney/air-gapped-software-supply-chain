"""The ledger: drop records kept as JSON files on the `drops` branch (story P1-F3-S2).

`drops/<name>.json` is the record of a handled drop. `strays/<name>-<time>.json` is the
record of a swept stray item. Every change is a git commit pushed to the remote.
A git failure raises LedgerError, a transient fault: the job fails and keeps no record.
The token goes to git only through GIT_CONFIG_* environment variables, never argv or the
URL (the header is scoped to the remote URL), and is removed from any git output put in an error. Python 3.12, standard library.
"""
import base64
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

AUTHOR_NAME = "intake-bot"
AUTHOR_EMAIL = "intake-bot@vet-git01"
# The gateway's segment rule for a top-level name in intake-raw. The other copy is
# `intake_path_regex` in lab/inventory/group_vars/nexus_servers.yml: keep the two the same,
# so any name the gateway lets in can be recorded (a stray named "-x" included).
_SAFE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}$")


class LedgerError(Exception):
    """A transient fault (clone, commit or push failed)."""


class GitRemote:
    """A git remote reached over HTTPS with a token: the shared plumbing.

    The token is sent only through GIT_CONFIG_* variables, so it is never in argv or a URL.
    """

    def __init__(self, workdir, remote_url, token, cafile, user, author_name, author_email,
                 git="git"):
        self.workdir = workdir
        self.remote_url = remote_url
        self.token = token
        self.cafile = cafile
        self.author_name = author_name
        self.author_email = author_email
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
            env["GIT_%s_NAME" % who] = self.author_name
            env["GIT_%s_EMAIL" % who] = self.author_email
        return env

    def _redact(self, text):
        secrets = {self.token, self._header, self._header.split(" ", 1)[1]}
        for s in sorted(secrets, key=len, reverse=True):
            if s:
                text = text.replace(s, "***")
        return text

    def _exec(self, args, cwd):
        try:
            return subprocess.run([self.git, *args], cwd=cwd, env=self._env(),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace")
        except OSError as e:
            raise LedgerError("git %s failed: %s" % (args[0], self._redact(str(e))))

    def _run(self, *args, cwd=None):
        p = self._exec(args, cwd)
        if p.returncode != 0:
            raise LedgerError("git %s failed (exit %d): %s"
                              % (args[0], p.returncode, self._redact(p.stdout.strip())))
        return p.stdout

    def _status(self, *args, cwd=None):
        """Run git and return its exit code: for a command whose non-zero exit is an answer."""
        return self._exec(args, cwd).returncode


class Ledger(GitRemote):
    def __init__(self, workdir, remote_url, token, cafile, branch="drops", git="git"):
        super().__init__(workdir, remote_url, token, cafile, "intake-bot",
                         AUTHOR_NAME, AUTHOR_EMAIL, git=git)
        self.branch = branch

    def clone(self):
        self._run("clone", "--quiet", "--depth", "1", "--single-branch",
                  "--branch", self.branch, self.remote_url, self.workdir)

    def records(self):
        return self._read_dir("drops")

    def imports(self):
        return self._read_dir("imports")

    def _read_dir(self, sub):
        out = {}
        d = Path(self.workdir) / sub
        if d.is_dir():
            for f in sorted(d.glob("*.json")):
                try:
                    out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
                except ValueError as e:
                    raise LedgerError("record %s is not valid JSON: %s" % (f.name, e))
        return out

    def write(self, record, stray=False):
        name = record["name"]
        if not isinstance(name, str) or not _SAFE.fullmatch(name):
            raise ValueError("unsafe record name: %r" % name)
        if stray:
            when = record.get("handled_at")
            t = (datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(timezone.utc)
                 if when else datetime.now(timezone.utc))
            rel = Path("strays") / ("%s-%s.json" % (name, t.strftime("%Y%m%dT%H%M%SZ")))
        else:
            rel = Path("drops") / (name + ".json")
        path = Path(self.workdir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
        return str(path)

    def write_import(self, record):
        """Write imports/<name>.json: the record of a catalog import (story P1-F1-S5)."""
        name = record["name"]
        if not isinstance(name, str) or not _SAFE.fullmatch(name):
            raise ValueError("unsafe record name: %r" % name)
        path = Path(self.workdir) / "imports" / (name + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
        return str(path)

    def commit_push(self, message):
        self._run("add", "-A", cwd=self.workdir)
        self._run("commit", "--quiet", "-m", message, cwd=self.workdir)
        # ci.skip: no pipeline for a record commit. P1-F6 will give `bundles` a CI config,
        # and the intake bot's own records must not start it.
        self._run("push", "--quiet", "-o", "ci.skip", "origin", "HEAD:refs/heads/" + self.branch,
                  cwd=self.workdir)
