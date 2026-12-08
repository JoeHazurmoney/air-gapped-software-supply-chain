"""Write a sealed bundle onto transfer media m2 and check it there (story P1-F6-S3).

The `write-media` job runs this on vet-git01. `Media` holds the checks before the copy, the copy, and
the check of the media after it. `Ledger` pushes the record and `main` ties it together. They are kept
apart, so the copy tests need no git.

The order, as the spec's section 2 and 3 give it:
1. `valid_name`: the bundle name has the one allowed shape.
2. `read_build_record`: G5's record on the `builds` branch says the bundle is sealed, and gives the
   SHA-256 of its `BUNDLE-MANIFEST`. Any doubt at all is `NOT_SEALED`.
3. `Media.check`: the staging manifest matches that SHA-256 and is safe. Staging holds exactly the
   listed files. The media is a mounted xfs drive, it says it is m2, it is empty, and it has room.
   Nothing is written here, so a refusal never changes the media.
4. `Media.write`: remove a stale `<bundle>.partial` (only that exact name), copy into a new
   `<bundle>.partial`, push each file out of the page cache, run `sha256sum --check --strict` on the
   media, compare the media's manifest hash with the record, rename, and sync the folder.

The job never erases the media. It removes only its own `<bundle>.partial` folder. A failure
before the rename removes that folder and raises `WriteError`.

5. `record` and `Ledger`: after a good write, one JSON file goes to the `transfers` branch with the
   `media-bot` token, which reaches git only through `gitops.Git`. If that push fails, or a failure came
   after the rename, the bundle is on the media and checked but not recorded: `main` says so and exits 1.

Every message that echoes the bundle name uses `repr()` cut to 60 characters, so a hostile value
can't forge a log line. `WriteError` is its own class, not `BuildError`, because `BuildError`'s code
list is closed and can't take these codes. Python 3.12, standard library, plus the seed's `gitops`.
"""
import dataclasses
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import digests
import gitops
import propose_locks

COPY_BLOCK = 8 * 1024 ** 2  # bytes read and written at a time, so nothing big is held in memory
SPACE_MARGIN = 1024 ** 3  # free space wanted beyond the bundle itself
MEDIA_MOUNT = "/media/transfer"  # the same value as `transfer_media_mount` in the lab inventory
MEDIA_USER = "media-bot"
MEDIA_ID = "m2"  # the id the media must carry, and the one the record names
JOB_USER = "gitlab-ci-token"  # the user name git sends with the job token
AUTHOR = "media-bot <media-bot@noreply.vet-git01>"
LEDGER_BRANCH = "transfers"
PUSH_TRIES = 3
NEXT = "Move-TransferMedia.ps1 -Media m2 -To tgta-import01"
R5_TEXT = ("The bundle is on the media and checked. The record was not pushed. "
           "Do not move the media. Tell Joe.")
NAME = re.compile(r"target-a-[0-9]{4}\.[0-9]{2}-[0-9]+")  # matched in full
SUMS_NAME = "BUNDLE-MANIFEST"
ID_NAME = "MEDIA-ID"
CODES = (
    "BAD_NAME",
    "NOT_SEALED",
    "BAD_MANIFEST",
    "STAGING_DIFFERS",
    "NO_MEDIA",
    "MEDIA_NOT_EMPTY",
    "NO_SPACE",
    "WRITE_FAILED",
    "MEDIA_CHECK",
    "PUSH_FAILED",
    "BAD_INPUT",
)
_LINE = re.compile(r"([0-9a-f]{64})  (.+)")
_HEX = re.compile(r"[0-9a-f]{64}")
_ESCAPE = re.compile(r"\\([0-7]{3})")


class WriteError(Exception):
    """A write step failed. `code` is one of CODES. The text never holds a token.

    `on_media` is True only when the checked bundle is already on the media (the failure came after
    the rename). Then `main` must not push a record, and it says so. It reads this field, not the text.
    """

    def __init__(self, code, msg, on_media=False):
        if code not in CODES:
            raise ValueError("unknown write error code %r" % (code,))
        super().__init__("%s: %s" % (code, msg))
        self.code = code
        self.msg = msg
        self.on_media = on_media


def _show(value, limit=60):
    """A value for a message: quoted, with new lines escaped, and cut."""
    return repr(value)[:limit]


def valid_name(bundle):
    """The bundle name, or WriteError("BAD_NAME")."""
    if not (isinstance(bundle, str) and NAME.fullmatch(bundle)):
        raise WriteError("BAD_NAME", "%s is not a bundle name like target-a-2026.12-1" % _show(bundle))
    return bundle


def _bad_path(path):
    """Why `path` can't be a safe relative path, or None."""
    if not path:
        return "an empty path"
    if "\\" in path:
        return "a backslash"
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        return "a control character"
    if path.startswith("/"):
        return "a leading /"
    for part in path.split("/"):
        if part in ("", ".", ".."):
            return "an empty, . or .. part"
    if path == SUMS_NAME:
        return "the manifest listing itself"
    return None


def _parse(data):
    """The `(hex, relpath)` rows of manifest bytes, in file order. WriteError("BAD_MANIFEST") for a bad one."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise WriteError("BAD_MANIFEST", "BUNDLE-MANIFEST is not UTF-8 text")
    if not text.endswith("\n"):
        raise WriteError("BAD_MANIFEST", "BUNDLE-MANIFEST is empty or its last line has no end of line")
    rows, seen = [], set()
    for number, line in enumerate(text[:-1].split("\n"), 1):
        found = _LINE.fullmatch(line)
        if not found:
            raise WriteError("BAD_MANIFEST", "line %d is not '<64 lower-case hex>  <path>'" % number)
        digest, path = found.groups()
        why = _bad_path(path)
        if why:
            raise WriteError("BAD_MANIFEST", "line %d has %s: %s" % (number, why, _show(path)))
        if path in seen:
            raise WriteError("BAD_MANIFEST", "line %d lists %s twice" % (number, _show(path)))
        seen.add(path)
        rows.append((digest, path))
    return rows


def read_manifest(path):
    """The `(hex, relpath)` rows of the manifest at `path`, in file order, or WriteError("BAD_MANIFEST")."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as err:
        raise WriteError("BAD_MANIFEST", "BUNDLE-MANIFEST can't be read (%s)" % err.__class__.__name__)
    return _parse(data)


def read_build_record(git, url, bundle, work):
    """G5's record for `bundle`, read from branch `builds` of `url`. Any doubt is WriteError("NOT_SEALED").

    `git` is a `gitops.Git` made with the job token. `work` is a folder the clone may go in.
    """
    valid_name(bundle)
    shown = _show(bundle)

    def refuse(why):
        raise WriteError("NOT_SEALED", "%s: %s" % (shown, why))
    try:
        os.makedirs(work, exist_ok=True)
        dest = tempfile.mkdtemp(prefix="builds-", dir=work)
        git.clone(url, dest, "builds")
        text = git.show(dest, "HEAD", "builds/%s.json" % bundle)
    except gitops.NoSuchPath:
        refuse("the build record is not on the builds branch")
    except (gitops.GitError, OSError) as err:
        refuse("the builds branch could not be read (%s)" % str(err)[:200].replace("\n", " "))
    try:
        doc = json.loads(text)
    except ValueError:
        refuse("the build record is not valid JSON")
    if not isinstance(doc, dict):
        refuse("the build record is not a JSON object")
    if doc.get("state") != "sealed":
        refuse("the build record's state is %s, not 'sealed'" % _show(doc.get("state"), 30))
    if doc.get("bundle") != bundle:
        refuse("the build record is for %s" % _show(doc.get("bundle"), 60))
    digest = doc.get("manifest_sha256")
    if not (isinstance(digest, str) and _HEX.fullmatch(digest)):
        refuse("the build record's manifest_sha256 is not 64 lower-case hex digits")
    return doc


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(COPY_BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Media:
    """The checks before a write, and the write. `media_id` is what MEDIA-ID must say.

    `after_copy(partial_path)` is a test seam: it runs after the copy and the sync, before the check.
    `run` and `mountinfo` are inputs the tests replace. `say(line)` takes one log line.
    """

    def __init__(self, staging, mount, media_id=MEDIA_ID, after_copy=None, run=subprocess.run,
                 mountinfo="/proc/self/mountinfo", say=lambda line: None):
        self.staging = staging
        self.mount = mount
        self.media_id = media_id
        self.after_copy = after_copy
        self.run = run
        self.mountinfo = mountinfo
        self.say = say

    # ---- Before the copy: nothing here writes ----

    def check(self, bundle, sealed_sha256):
        """All the checks before a write, in the spec's order. Returns the manifest rows."""
        valid_name(bundle)
        shown = _show(bundle)
        root = os.path.join(self.staging, bundle)
        sums = os.path.join(root, SUMS_NAME)
        try:
            if os.path.islink(root) or not os.path.isdir(root) or not stat.S_ISREG(os.lstat(sums).st_mode):
                raise OSError("not there")
            with open(sums, "rb") as fh:
                data = fh.read()
        except OSError:
            raise WriteError("NOT_SEALED", "%s has no BUNDLE-MANIFEST in staging" % shown)
        if hashlib.sha256(data).hexdigest() != sealed_sha256:
            raise WriteError("NOT_SEALED", "the staging BUNDLE-MANIFEST of %s differs from the build record" % shown)
        manifest = _parse(data)
        # An OSError from staging is STAGING_DIFFERS, and one from the media side is NO_MEDIA. So no
        # raw OSError escapes `check`, and the code says which side is at fault.
        try:
            size = self._check_staging(root, manifest, shown)
        except OSError as err:
            raise WriteError("STAGING_DIFFERS", "%s could not be read in staging (%s)" % (shown, err.__class__.__name__))
        try:
            self._check_mount()
            self._check_empty(bundle)
            free = shutil.disk_usage(self.mount).free
        except OSError as err:
            raise WriteError("NO_MEDIA", "the media could not be read (%s)" % err.__class__.__name__)
        if free < size + SPACE_MARGIN:
            raise WriteError("NO_SPACE", "the media has %d bytes free, and %s needs %d plus a margin of %d"
                             % (free, shown, size, SPACE_MARGIN))
        self.say("INFO %s: %d files, %d bytes, %d bytes free on the media" % (bundle, len(manifest) + 1, size, free))
        return manifest

    def _check_staging(self, root, manifest, shown):
        """Staging holds exactly the listed files and BUNDLE-MANIFEST, all plain files. Returns their total size."""
        found = set()
        for folder, dirs, names in os.walk(root, followlinks=False):
            for name in dirs:
                if os.path.islink(os.path.join(folder, name)):
                    raise WriteError("STAGING_DIFFERS", "%s has a link to a folder: %s"
                                     % (shown, _show(os.path.relpath(os.path.join(folder, name), root))))
            for name in names:
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                if not stat.S_ISREG(os.lstat(path).st_mode):
                    raise WriteError("STAGING_DIFFERS", "%s has a link or special file: %s" % (shown, _show(rel)))
                found.add(rel)
        listed = {path for _, path in manifest} | {SUMS_NAME}
        extra, missing = sorted(found - listed), sorted(listed - found)
        if extra or missing:
            raise WriteError("STAGING_DIFFERS", "%s does not match its manifest: %d unlisted (%s), %d missing (%s)"
                             % (shown, len(extra), ", ".join(_show(p, 40) for p in extra[:3]),
                                len(missing), ", ".join(_show(p, 40) for p in missing[:3])))
        return sum(os.lstat(os.path.join(root, *p.split("/"))).st_size for p in listed)

    def _mount_fstype(self):
        """The file system type of the last mount-table entry for the mount point, or None."""
        try:
            with open(self.mountinfo, encoding="utf-8", errors="replace") as fh:
                table = fh.read().splitlines()
        except OSError:
            return None
        want = self.mount.rstrip("/") or "/"
        kind = None
        for line in table:
            fields = line.split(" ")
            if len(fields) < 10 or "-" not in fields[6:]:
                continue
            point = _ESCAPE.sub(lambda m: chr(int(m.group(1), 8)), fields[4])
            if point == want:
                after = fields.index("-", 6) + 1
                kind = fields[after] if after < len(fields) else None
        return kind

    def _check_mount(self):
        kind = self._mount_fstype()
        if kind != "xfs":
            raise WriteError("NO_MEDIA", "%s is not a mounted xfs drive (the mount table shows %s)"
                             % (self.mount, _show(kind, 30) if kind else "no entry"))
        path = os.path.join(self.mount, ID_NAME)
        try:
            if os.path.islink(path):
                raise OSError("a link")
            with open(path, "rb") as fh:
                said = fh.read(64).decode("utf-8").strip()
        except (OSError, UnicodeDecodeError):
            raise WriteError("NO_MEDIA", "%s can't be read on the media" % ID_NAME)
        if said != self.media_id:
            raise WriteError("NO_MEDIA", "the media says %s, and %s is wanted" % (_show(said, 30), _show(self.media_id, 30)))

    def _check_empty(self, bundle):
        stale = bundle + ".partial"
        try:
            names = os.listdir(self.mount)
        except OSError as err:
            raise WriteError("NO_MEDIA", "%s can't be listed (%s)" % (self.mount, err.__class__.__name__))
        for name in sorted(names):
            if name == ID_NAME:
                continue
            path = os.path.join(self.mount, name)
            if name == stale and os.path.isdir(path) and not os.path.islink(path):
                continue  # left by a killed run of this same bundle: write() removes it
            raise WriteError("MEDIA_NOT_EMPTY", "the media already holds %s" % _show(name, 60))

    # ---- The copy ----

    def write(self, bundle, manifest, sealed_sha256):
        """Copy the bundle to the media and check it there. Returns `{"size_bytes", "files", "manifest_sha256"}`.

        Call `check` first. On any failure the `.partial` folder is removed and WriteError is raised.
        The mount is checked again first: a media that detached since `check` must not send the copy
        to the host's own disk.
        """
        valid_name(bundle)
        try:
            self._check_mount()
        except OSError as err:
            raise WriteError("NO_MEDIA", "the media could not be read (%s)" % err.__class__.__name__)
        root = os.path.join(self.staging, bundle)
        partial = os.path.join(self.mount, bundle + ".partial")
        final = os.path.join(self.mount, bundle)
        made = False
        try:
            if os.path.lexists(partial):
                if os.path.islink(partial) or not os.path.isdir(partial):
                    raise WriteError("WRITE_FAILED", "%s is not a folder, so it is not removed" % _show(bundle + ".partial"))
                shutil.rmtree(partial)
                self.say("INFO removed the stale folder %s left by an earlier run" % (bundle + ".partial"))
            os.mkdir(partial)
            made = True
            size = 0
            names = [path for _, path in manifest] + [SUMS_NAME]
            for rel in names:
                size += self._copy_one(os.path.join(root, *rel.split("/")), os.path.join(partial, *rel.split("/")))
            os.sync()
            if self.after_copy is not None:
                self.after_copy(partial)
            self._check_on_media(partial, sealed_sha256)
            os.rename(partial, final)
            made = False  # the folder is the finished bundle now
            try:
                self._sync_folder()
            except OSError as err:
                raise WriteError("WRITE_FAILED", "the checked bundle is on the media, but the folder could not be synced (%s). "
                                 "Do not move the media. Tell Joe." % str(err)[:100],
                                 on_media=True)
        except BaseException as err:
            if made:
                shutil.rmtree(partial, ignore_errors=True)
                if os.path.lexists(partial):
                    self.say("WARN the folder %s could not be removed: a person must delete it" % (bundle + ".partial"))
            if isinstance(err, WriteError) or not isinstance(err, Exception):
                raise
            raise WriteError("WRITE_FAILED", "%s: %s" % (err.__class__.__name__, str(err)[:200].replace("\n", " ")))
        return {"size_bytes": size, "files": len(names), "manifest_sha256": sealed_sha256}

    def _copy_one(self, src, dest):
        """Copy one file, push it to the drive and out of the cache. Returns its size."""
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        total = 0
        fd_in = os.open(src, flags)
        try:
            with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), "wb", buffering=0) as out:
                with os.fdopen(fd_in, "rb", buffering=0) as inp:
                    fd_in = None
                    while True:
                        block = inp.read(COPY_BLOCK)
                        if not block:
                            break
                        view = memoryview(block)
                        while view:
                            view = view[out.write(view):]
                        total += len(block)
                os.fsync(out.fileno())
                os.posix_fadvise(out.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            if fd_in is not None:
                os.close(fd_in)
        return total

    def _check_on_media(self, partial, sealed_sha256):
        try:
            done = self.run(["sha256sum", "--check", "--strict", "--quiet", SUMS_NAME], cwd=partial)
        except (OSError, subprocess.SubprocessError) as err:
            raise WriteError("MEDIA_CHECK", "sha256sum could not run on the media (%s)" % err.__class__.__name__)
        if done.returncode != 0:
            raise WriteError("MEDIA_CHECK", "sha256sum --check failed on the media (exit %s). "
                             "The lines above name the files." % done.returncode)
        # An extra list is a file BUNDLE-MANIFEST lists. Its own tool checks it too.
        for alg in sorted(digests.KNOWN):
            name = "%s.%s" % (SUMS_NAME, alg)
            if not os.path.lexists(os.path.join(partial, name)):
                continue
            try:
                done = self.run([alg + "sum", "--check", "--strict", "--quiet", name], cwd=partial)
            except (OSError, subprocess.SubprocessError) as err:
                raise WriteError("MEDIA_CHECK", "%ssum could not run on the media (%s)" % (alg, err.__class__.__name__))
            if done.returncode != 0:
                raise WriteError("MEDIA_CHECK", "%ssum --check failed on the media (exit %s). "
                                 "The lines above name the files." % (alg, done.returncode))
        on_media = _sha256_file(os.path.join(partial, SUMS_NAME))
        if on_media != sealed_sha256:
            raise WriteError("MEDIA_CHECK", "the BUNDLE-MANIFEST on the media has SHA-256 %s, but the build record says %s"
                             % (on_media, sealed_sha256))

    def _sync_folder(self):
        fd = os.open(self.mount, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


# ---- The record and the push ----

_LOGIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_DIGITS = re.compile(r"[0-9]+")
_SPACE = re.compile(r"\s")


def record(bundle, result, env, now, gitlab_url):
    """The path and the body of the transfer record, as the spec's section 4 gives them.

    `result` is what `Media.write` returned. `operator`, `pipeline` and `job` come from GitLab's
    predefined values, and each is checked for shape. A value that fails is written as null.
    """
    valid_name(bundle)
    when = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    login = env.get("GITLAB_USER_LOGIN")
    pipeline = env.get("CI_PIPELINE_URL")
    job = env.get("CI_JOB_ID")
    body = {
        "schema": 1,
        "bundle": bundle,
        "manifest_sha256": result["manifest_sha256"],
        "size_bytes": result["size_bytes"],
        "files": result["files"],
        "media": MEDIA_ID,
        "media_check": "sha256sum -c passed",
        "written_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operator": login if isinstance(login, str) and _LOGIN.fullmatch(login) else None,
        "pipeline": (pipeline if isinstance(pipeline, str) and pipeline.startswith(gitlab_url + "/")
                     and not _SPACE.search(pipeline) else None),
        "job": job if isinstance(job, str) and _DIGITS.fullmatch(job) else None,
        "next": NEXT,
    }
    return "transfers/%s/%s.json" % (bundle, when.strftime("%Y%m%dT%H%M%SZ")), body


class Ledger:
    """Pushes one record file to a branch of the release project, using a `gitops.Git` made with the bot's token.

    The token never leaves `git`. Each try clones the branch fresh, adds the file, commits and pushes with
    a lease on the tip it read. The file name is unique, so a fresh clone can't conflict.
    """

    def __init__(self, git, url, branch=LEDGER_BRANCH):
        self.git = git
        self.url = url
        self.branch = branch

    def push(self, path, body):
        """Add `path` with `body` to the branch. WriteError("PUSH_FAILED") when it can't be done."""
        text = json.dumps(body, indent=2, sort_keys=True) + "\n"
        for _ in range(PUSH_TRIES):
            repo = None
            try:
                repo = tempfile.mkdtemp(prefix="transfers-", dir=getattr(self.git, "workdir", None))
                self.git.clone(self.url, repo, self.branch)
                tip = self.git.head(repo)
                target = os.path.join(repo, *path.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
                self.git.commit(repo, "transfer record: %s" % path, AUTHOR, {})
                self.git.push_force_with_lease(repo, self.branch, tip)
                return
            except gitops.PushRefused:
                continue  # somebody pushed first: clone again
            except (gitops.GitError, OSError) as err:
                raise WriteError("PUSH_FAILED", " ".join(str(err).split()))
            finally:
                if repo:
                    shutil.rmtree(repo, ignore_errors=True)
        raise WriteError("PUSH_FAILED", "the push to %s was refused %d times, because the branch kept changing"
                         % (self.branch, PUSH_TRIES))


# ---- The job ----

@dataclasses.dataclass
class Deps:
    """What `main` calls, so a test can pass fakes.

    `git(token, cafile, workdir, user)` makes a git object (`gitops.Git`). `media(staging, mount, say=...)`
    makes a `Media`. `clock()` is the time now, with a time zone.
    """
    git: object
    media: object
    clock: object


def _bad_input(env, cfg):
    """None when the input is fine, else a plain message. Nothing has been touched yet."""
    if (env.get("CI_SERVER_URL") or "").rstrip("/") != cfg["gitlab_url"]:
        return "CI_SERVER_URL differs from bot.json on release main, so the run was started with a changed value"
    path = env.get("CI_PROJECT_PATH") or ""
    if not propose_locks._PROJECT_PATH.fullmatch(path) or ".." in path:
        return "CI_PROJECT_PATH must be a project path such as group/name"
    missing = [key for key in ("MEDIA_BOT_TOKEN", "CI_JOB_TOKEN") if not env.get(key)]
    if missing:
        return "missing variables: %s" % ", ".join(missing)
    return None


def main(argv=None, env=None, deps=None):
    """Check, copy, check on the media, push the record. Returns 0, or 1 after printing `ERROR <code>: <message>`.

    The GitLab address, the CA file and the staging folder come from bot.json. The media path is a constant.
    Only BUNDLE, the two tokens and the CI_* values come from the environment.
    """
    env = os.environ if env is None else env
    deps = deps or Deps(git=gitops.Git, media=Media, clock=lambda: datetime.now(timezone.utc))
    say = propose_locks._Say([env.get("MEDIA_BOT_TOKEN"), env.get("CI_JOB_TOKEN")])
    work = None
    wrote = False
    try:
        try:
            cfg = propose_locks.load_config(propose_locks.CONFIG_FILE)
        except propose_locks._BadConfig as err:
            raise WriteError("BAD_INPUT", str(err))
        problem = _bad_input(env, cfg)
        if problem:
            raise WriteError("BAD_INPUT", problem)
        bundle = valid_name(env.get("BUNDLE"))
        url = "%s/%s.git" % (cfg["gitlab_url"], env["CI_PROJECT_PATH"])
        try:
            work = tempfile.mkdtemp(prefix="write-media-")
            job_git = deps.git(env["CI_JOB_TOKEN"], cfg["ca_file"], work, user=JOB_USER)
            media_git = deps.git(env["MEDIA_BOT_TOKEN"], cfg["ca_file"], work, user=MEDIA_USER)
        except (OSError, gitops.GitError) as err:  # nothing is written yet
            raise WriteError("BAD_INPUT", "the work folder or git could not be set up (%s)" % err.__class__.__name__)
        sealed = read_build_record(job_git, url, bundle, work)["manifest_sha256"]
        say("OK the build record says %s is sealed (BUNDLE-MANIFEST %s)" % (bundle, sealed))
        media = deps.media(cfg["bundle"]["root"], MEDIA_MOUNT, say=say)
        manifest = media.check(bundle, sealed)
        say("OK every check before the write passed")
        result = media.write(bundle, manifest, sealed)
        wrote = True
        say("OK copied %d files, %d bytes, and sha256sum -c passed on the media" % (result["files"], result["size_bytes"]))
        path, body = record(bundle, result, env, deps.clock(), cfg["gitlab_url"])
        Ledger(media_git, url).push(path, body)
        say("OK record %s pushed to branch %s" % (path, LEDGER_BRANCH))
    except WriteError as err:
        say("ERROR %s: %s" % (err.code, err.msg))
        if err.on_media or (wrote and err.code == "PUSH_FAILED"):
            say("INFO %s" % R5_TEXT)
        return 1
    except Exception as err:
        # A last resort. After a good write the bundle is on the media, so a fault we did not expect
        # must still say so. Only the class name is printed, never the text, which could hold a secret.
        if not wrote:
            raise
        say("ERROR PUSH_FAILED: unexpected %s while recording the write" % err.__class__.__name__)
        say("INFO %s" % R5_TEXT)
        return 1
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    say("MEDIA OK %s %s" % (bundle, sealed))
    say("NEXT: %s" % NEXT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
