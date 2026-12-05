"""Git for the manifest bot (story P1-F1-S8).

The bot clones four projects, builds a branch for each target on top of `main`, and pushes it.
This module is the only place it runs git. `gitrepo.GitBranch` in the vetting folder is made for
one branch of one project, so this is a new class.

The token reaches git in one way only: `GIT_ASKPASS` names a small script, and the script
prints the token from an environment variable. So the token is never in a URL, a command line,
a remote's config or a commit. Any git output put into an error has the token blanked out. The CA
file goes to git as `GIT_SSL_CAINFO`. Hooks are switched off for every call, because the bot
reads branches that other people wrote. Git gets an environment built from an allowlist, so a
pipeline variable such as `GIT_SSL_NO_VERIFY` cannot reach it.

Names a caller passes (branches, revisions, trailer keys) are checked before they reach git. A
git fault raises `GitError`. A push that the lease refuses raises `PushRefused`, which means
somebody pushed to the branch after the bot read it. Python 3.12, standard library only.
"""
import os
import re
import stat
import subprocess
import tempfile

TIMEOUT = 600  # seconds for one git call
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_REV = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/@^~-]*")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9-]*")
_AUTHOR = re.compile(r"(?P<name>[^<>\r\n]+?) <(?P<email>[^<>\r\n\s]+)>")
_REFUSED = re.compile(r"^\s*!\s*\[rejected\]", re.MULTILINE)
_MISSING = ("does not exist in", "exists on disk, but not in", "Not a valid object name")
_USER = "manifest-bot"
_INHERITED = ("PATH", "SYSTEMROOT", "TEMP", "TMP")  # the only names git takes from the bot's own environment
_ENV_TOKEN = "MANIFEST_BOT_GIT_TOKEN"
_ENV_USER = "MANIFEST_BOT_GIT_USER"
_USER_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_ASKPASS = """#!/bin/sh
# Git asks for a user name, then for a password. Both come from the environment.
case "$1" in
  Username*) printf '%s\\n' "$MANIFEST_BOT_GIT_USER" ;;
  *) printf '%s\\n' "$MANIFEST_BOT_GIT_TOKEN" ;;
esac
"""


class GitError(Exception):
    """A git call failed. The text never holds the token."""


class PushRefused(GitError):
    """The lease failed: the branch is not where the bot last saw it."""


class NoSuchPath(GitError):
    """`show` asked for a file or a revision that is not there."""


def _name(value, what, pattern=_NAME):
    if not isinstance(value, str) or ".." in value or "//" in value or value.endswith(("/", ".lock")) \
            or not pattern.fullmatch(value):
        raise GitError("not a usable %s: %r" % (what, value if isinstance(value, str) else type(value).__name__))
    return value


class Git:
    def __init__(self, token, cafile, workdir, git="git", user=_USER):
        """`user` is the name git sends with the token. GitLab's job token needs `gitlab-ci-token`."""
        if not isinstance(user, str) or not _USER_NAME.fullmatch(user):
            raise GitError("not a usable user name")
        self.user = user
        self.token = token
        self.cafile = cafile
        self.workdir = workdir
        self.git = git
        os.makedirs(workdir, exist_ok=True)
        # The script holds no secret, so a copy of this folder leaks nothing.
        self._dir = tempfile.mkdtemp(prefix="askpass-", dir=workdir)
        self._askpass = os.path.join(self._dir, "askpass.sh")
        with open(self._askpass, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_ASKPASS)
        os.chmod(self._askpass, stat.S_IRWXU)

    # ---- Running git ----

    def _env(self, author=None):
        """The environment for one git call: a short allowlist, never a copy of ours.

        Pipeline variables outrank project variables in GitLab, so a person who can start a
        release pipeline can set any name. `GIT_SSL_NO_VERIFY`, `GIT_CONFIG_COUNT` and the like
        would then reach git. So nothing is inherited but PATH, and (on Windows) the few names
        git needs to start. HOME is the bot's own empty folder, so no `.gitconfig` is read.
        """
        env = {key: os.environ[key] for key in _INHERITED if key in os.environ}
        env.update({"HOME": self._dir, "LC_ALL": "C", "GIT_ASKPASS": self._askpass, _ENV_TOKEN: self.token,
                    _ENV_USER: self.user, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        if self.cafile:
            env["GIT_SSL_CAINFO"] = self.cafile
        if author:
            for who in ("AUTHOR", "COMMITTER"):
                env["GIT_%s_NAME" % who] = author[0]
                env["GIT_%s_EMAIL" % who] = author[1]
        return env

    def _redact(self, text):
        return text.replace(self.token, "***") if self.token else text

    def _exec(self, args, cwd=None, author=None, timeout=TIMEOUT):
        """Run git. Returns (exit code, stdout bytes, stderr text). Never raises for a git exit code."""
        argv = [self.git, "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
                "-c", "credential.helper=", *args]
        try:
            done = subprocess.run(argv, cwd=cwd, env=self._env(author), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise GitError("git %s timed out after %s seconds" % (args[0], timeout))
        except OSError as err:
            raise GitError("git %s could not run (%s)" % (args[0], self._redact(str(err))))
        return done.returncode, done.stdout, self._redact(done.stderr.decode("utf-8", "replace"))

    def _run(self, args, cwd=None, author=None):
        """Run git and return its stdout as text. A non-zero exit raises GitError."""
        code, out, err = self._exec(args, cwd, author)
        if code != 0:
            raise GitError("git %s failed (exit %d): %s" % (args[0], code, err.strip()[:500]))
        return self._text(out, args[0])

    def _text(self, data, verb):
        try:
            return self._redact(data.decode("utf-8"))
        except UnicodeDecodeError:
            raise GitError("git %s gave output that is not UTF-8" % verb)

    # ---- The calls ----

    def clone(self, url, dest, branch):
        """Clone `branch` of `url` into `dest`, with that branch only. The history is whole, so trailers can be read."""
        _name(branch, "branch")
        self._run(["clone", "--quiet", "--single-branch", "--branch", branch, "--", url, dest])

    def fetch_branches(self, repo, prefix):
        """Fetch the remote branches that start with `prefix`. Returns their names, sorted.

        A branch deleted on the remote is forgotten here too, so the list is what the remote has now.
        """
        _name(prefix.rstrip("/") if isinstance(prefix, str) else prefix, "branch prefix")
        self._run(["fetch", "--quiet", "--prune", "origin",
                   "+refs/heads/%s*:refs/remotes/origin/%s*" % (prefix, prefix)], cwd=repo)
        head = "refs/remotes/origin/"
        out = self._run(["for-each-ref", "--format=%(refname)", head], cwd=repo)
        return sorted(r[len(head):] for r in out.split() if r.startswith(head + prefix))

    def checkout_from(self, repo, base, branch):
        """Rebuild local `branch` on `origin/<base>`, with a clean tree. Whatever it held before is gone."""
        _name(base, "base branch")
        _name(branch, "branch")
        self._run(["checkout", "--quiet", "--force", "-B", branch, "origin/" + base], cwd=repo)
        self._run(["clean", "--quiet", "-fd"], cwd=repo)

    def commit(self, repo, message, author, trailers):
        """Add every change and commit it. Returns the new commit. An empty commit is allowed.

        `author` is `Name <email>`. `trailers` are added after the message as `Key: value` lines.
        """
        who = _AUTHOR.fullmatch(author) if isinstance(author, str) else None
        if not who:
            raise GitError("the author must look like 'Name <email>'")
        lines = [message.rstrip("\n")]
        for key, value in trailers.items():
            _name(key, "trailer key", _KEY)
            if not isinstance(value, str) or not value or any(c in value for c in "\r\n"):
                raise GitError("a trailer value must be one line of text")
            lines.append("%s: %s" % (key, value))
        text = lines[0] + ("\n\n" + "\n".join(lines[1:]) if len(lines) > 1 else "") + "\n"
        self._run(["add", "-A"], cwd=repo)
        fd, path = tempfile.mkstemp(prefix="msg-", dir=self._dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            self._run(["commit", "--quiet", "--allow-empty", "--no-verify", "-F", path], cwd=repo,
                      author=(who.group("name"), who.group("email")))
        finally:
            os.unlink(path)
        return self.head(repo)

    def push_force_with_lease(self, repo, branch, expect):
        """Push local `branch` over the remote one, if the remote is still at `expect`.

        `expect` is the commit the bot last read, or None when the branch should not exist yet.
        If somebody pushed since, the push is refused and nothing is lost: PushRefused.
        """
        _name(branch, "branch")
        if expect is not None:
            _name(expect, "commit", _REV)
        code, _, err = self._exec(["push", "--quiet", "--force-with-lease=refs/heads/%s:%s" % (branch, expect or ""),
                                   "origin", "refs/heads/%s:refs/heads/%s" % (branch, branch)], cwd=repo)
        if code == 0:
            return
        if _REFUSED.search(err):
            raise PushRefused("the push of %s was refused: the branch changed since the bot read it" % branch)
        raise GitError("git push failed (exit %d): %s" % (code, err.strip()[:500]))

    def last_commit_with_trailer(self, repo, branch, key, value):
        """The newest commit reachable from `branch` that has the trailer `key: value`, or None."""
        _name(branch, "revision", _REV)
        _name(key, "trailer key", _KEY)
        out = self._run(["log", "--format=%H%x1f%(trailers:key=" + key + ",valueonly=true,unfold=true,separator=%x1d)%x1e",
                         branch, "--"], cwd=repo)
        for record in out.split("\x1e"):
            sha, _, values = record.strip().partition("\x1f")
            if sha and value in [v.strip() for v in values.split("\x1d")]:
                return sha
        return None

    def show(self, repo, rev, path):
        """The text of `path` at `rev`. A file or revision that is not there raises NoSuchPath."""
        _name(rev, "revision", _REV)
        if not isinstance(path, str) or not path or path.startswith(("/", "-")) or "\n" in path:
            raise GitError("not a usable path")
        code, out, err = self._exec(["show", "%s:%s" % (rev, path)], cwd=repo)
        if code != 0:
            if any(m in err for m in _MISSING):
                raise NoSuchPath(self._redact("%s is not at %s: %s" % (path, rev, err.strip()[:300])))
            raise GitError("git show failed (exit %d): %s" % (code, err.strip()[:500]))
        return self._text(out, "show")

    def show_bytes(self, repo, rev, path):
        """The exact bytes of `path` at `rev`: no decoding and no redaction.

        `show` decodes and blanks out the token, so it can change a file. The bundle copies the lock
        and the manifest as they are, so it needs this. A file or revision that is not there raises NoSuchPath.
        """
        _name(rev, "revision", _REV)
        if not isinstance(path, str) or not path or path.startswith(("/", "-")) or "\n" in path:
            raise GitError("not a usable path")
        code, out, err = self._exec(["cat-file", "blob", "%s:%s" % (rev, path)], cwd=repo)
        if code != 0:
            if any(m in err for m in _MISSING):
                raise NoSuchPath(self._redact("%s is not at %s: %s" % (path, rev, err.strip()[:300])))
            raise GitError("git cat-file failed (exit %d): %s" % (code, err.strip()[:500]))
        return out

    def head(self, repo, rev="HEAD"):
        """The commit `rev` names."""
        _name(rev, "revision", _REV)
        return self._run(["rev-parse", "--verify", rev + "^{commit}"], cwd=repo).strip()

    def is_ancestor(self, repo, older, newer):
        """True when `older` is `newer` or lies behind it."""
        _name(older, "revision", _REV)
        _name(newer, "revision", _REV)
        code, _, err = self._exec(["merge-base", "--is-ancestor", older, newer], cwd=repo)
        if code == 0:
            return True
        if code == 1:
            return False
        raise GitError("git merge-base failed (exit %d): %s" % (code, err.strip()[:500]))

    def files(self, repo, rev):
        """The files at the top of `rev`, by name."""
        _name(rev, "revision", _REV)
        out = self._run(["ls-tree", "--name-only", "-z", rev], cwd=repo)
        return sorted(n for n in out.split("\0") if n)
