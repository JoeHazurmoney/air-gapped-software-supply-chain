"""Propose each target's lock as a merge request (story P1-F1-S8).

For every target manifest on `manifests` `main`, the bot builds the manifest and the lock it
would have after the newest approved content is taken in, checks them, and compares them with
main. If something changed, it pushes the branch `manifest-bot/<target>` and opens or updates one
MR. If nothing changed, it pushes nothing, and it closes the bot's MR if one is open. The bot
never merges and never writes `main`.

Runs are frequent and most do nothing (D3). So a run that finds the branch already right pushes
nothing, and an MR whose text is already right is not touched. A new `catalog_commit` or
`approved_index_commit` alone is not a change.

One target's run:
1. Read main's manifest and lock. Look for an open MR from the bot's branch. If there is one, read
   the branch and find the owner's edits: the entries that differ between the bot's own last
   commit and the branch tip. With no open MR, a branch that is still there counts for nothing.
2. Resolve main's manifest, move the pins it proposes, then put the owner's edits on top.
3. Resolve the result. The lock is for exactly that manifest.
4. Check the lock. `store_check` asks Nexus for every file and image. `check_lock` runs the same
   check the manifests pipeline will. Any fault fails the target and pushes nothing.
5. Compare with main. Push with a lease and open or update the MR, or close it.

If the owner has edits, the branch holds two commits: the bot's own manifest, with trailer
`Manifest-Bot: <target>`, then the manifest with the owner's edits and the lock, with trailer
`Manifest-Bot-Edits: <target>`. The next run compares the branch with the first commit, so the
owner's edits are kept for as long as they stay on the branch and its MR is open, not for one
run only. When the bot closes its MR, it deletes the branch too, so an old edit cannot come back.

One target's failure fails the run (exit 1), and every other target still runs.

`run` takes the clients as factories, so a test can give fakes: `git(token, cafile, workdir)`,
`gitlab(api_url, project, token, cafile)`, `nexus(url, user, password, cafile)` and
`registry(host, user, password, cafile)`. Every secret is blanked out of every line written.

Where it goes is not taken from the job's environment. Pipeline variables outrank project
variables in GitLab, so anyone who can start a release pipeline could set `CI_SERVER_URL` or
`NEXUS_URL` and make the bot send its secrets to a host of their own. The endpoints, the CA file
and the four project paths are in `bot.json` on this project's main. The seed renders it from the
inventory. From the environment the bot takes the two secrets (`MANIFEST_BOT_TOKEN` and
`NEXUS_PASSWORD`), and the two values a trigger sets (`MANIFEST_BOT_TARGET` and
`PROMOTION_PIPELINE_URL`). GitLab's own `CI_SERVER_URL` and `CI_API_V4_URL` are only compared with
the file. If one is set and differs, the run stops before any network call: `BAD_CONFIG`.

Python 3.12, standard library plus PyYAML.
"""
import dataclasses
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone

import yaml

import approved_index
import check_lock
import gitops
import lockfile
import manifest_edit
import mr_text
import resolve
import store_check
from approved_index import Records
from gitlab_api import GitLab
from nexus import Nexus
from registry import Registry

AUTHOR = "manifest-bot <manifest-bot@noreply.vet-git01>"
BRANCH_PREFIX = "manifest-bot/"
TRAILER = "Manifest-Bot"
EDITS_TRAILER = "Manifest-Bot-Edits"
TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot.json")
SECRETS = ("MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD")  # the only secrets the bot takes from the environment
CONFIG_KEYS = ("schema_version", "gitlab_url", "api_url", "nexus_url", "nexus_user", "registry_host", "ca_file",
               "projects", "bundle")
PROJECT_KEYS = ("manifests", "catalog", "promotions", "bundles")
BUNDLE_KEYS = ("root", "min_free_mb")  # the build job's folder and its memory floor (P1-F6-S2)
_HTTPS = re.compile(r"https://[A-Za-z0-9.\[\]:-]+(/[A-Za-z0-9._/-]*)?")
_HOST_PORT = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]{1,5})?")
_PROJECT_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
MAX_LINES = 20  # lines logged for one target's findings


class _BadConfig(Exception):
    """bot.json is missing, unreadable or wrong. The text says what to fix. It never holds a secret."""


def _str(doc, key, pattern, what):
    value = doc.get(key)
    if not (isinstance(value, str) and pattern.fullmatch(value)):
        raise _BadConfig("bot.json: `%s` must be %s" % (key, what))
    return value


def load_config(path):
    """bot.json from release main, checked. Returns the settings, with the CA path made absolute.

    A missing or wrong key is an error that names it. An unknown key is an error too, so a typo
    cannot leave a setting unread.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except OSError:
        raise _BadConfig("bot.json is missing: the seed renders it onto release main")
    except ValueError:
        raise _BadConfig("bot.json is not valid JSON")
    if not isinstance(doc, dict):
        raise _BadConfig("bot.json must be a JSON object")
    unknown = sorted(str(k)[:40] for k in doc if k not in CONFIG_KEYS)
    if unknown:
        raise _BadConfig("bot.json: unknown key(s): %s" % ", ".join(unknown))
    if doc.get("schema_version") != 1 or isinstance(doc.get("schema_version"), bool):
        raise _BadConfig("bot.json: `schema_version` must be 1")
    cfg = {"gitlab_url": _str(doc, "gitlab_url", _HTTPS, "an https address").rstrip("/"),
           "api_url": _str(doc, "api_url", _HTTPS, "an https address").rstrip("/"),
           "nexus_url": _str(doc, "nexus_url", _HTTPS, "an https address").rstrip("/"),
           "nexus_user": _str(doc, "nexus_user", _USER, "a user name"),
           "registry_host": _str(doc, "registry_host", _HOST_PORT, "host or host:port, with no scheme")}
    ca = doc.get("ca_file")
    if not (isinstance(ca, str) and ca.strip()):
        raise _BadConfig("bot.json: `ca_file` must be the path of the CA file, beside bot.json")
    cfg["ca_file"] = os.path.join(os.path.dirname(os.path.abspath(path)), ca)
    if not os.path.isfile(cfg["ca_file"]):
        raise _BadConfig("bot.json: `ca_file` names a file that is not there")
    projects = doc.get("projects")
    if not isinstance(projects, dict):
        raise _BadConfig("bot.json: `projects` must be an object with %s" % ", ".join(PROJECT_KEYS))
    odd = sorted(str(k)[:40] for k in projects if k not in PROJECT_KEYS)
    if odd:
        raise _BadConfig("bot.json: `projects` has unknown key(s): %s" % ", ".join(odd))
    for key in PROJECT_KEYS:
        if not (isinstance(projects.get(key), str) and _PROJECT_PATH.fullmatch(projects[key])
                and ".." not in projects[key]):
            raise _BadConfig("bot.json: `projects.%s` must be a project path such as group/name" % key)
    cfg["projects"] = {key: projects[key] for key in PROJECT_KEYS}
    cfg["bundle"] = _bundle_block(doc.get("bundle"))
    return cfg


def _bundle_block(block):
    """The `bundle` block: where the build job writes (`root`) and the free memory it needs (`min_free_mb`)."""
    if not isinstance(block, dict):
        raise _BadConfig("bot.json: `bundle` must be an object with %s" % ", ".join(BUNDLE_KEYS))
    odd = sorted(str(k)[:40] for k in block if k not in BUNDLE_KEYS)
    if odd:
        raise _BadConfig("bot.json: `bundle` has unknown key(s): %s" % ", ".join(odd))
    root, free = block.get("root"), block.get("min_free_mb")
    if not (isinstance(root, str) and root.startswith("/") and root.strip() == root and len(root) > 1
            and ".." not in root.split("/") and "\0" not in root):
        raise _BadConfig("bot.json: `bundle.root` must be an absolute path such as /bundles")
    if not (isinstance(free, int) and not isinstance(free, bool) and free >= 1):
        raise _BadConfig("bot.json: `bundle.min_free_mb` must be a whole number of at least 1")
    return {"root": root, "min_free_mb": free}


class _Failed(Exception):
    """This target failed. `lines` say why, one fault each."""

    def __init__(self, *lines):
        super().__init__("; ".join(lines))
        self.lines = list(lines)


class _Say:
    """Print one line, with every secret blanked out."""

    def __init__(self, secrets):
        self.secrets = [s for s in secrets if s]

    def __call__(self, line):
        for secret in self.secrets:
            line = line.replace(secret, "***")
        print(line, flush=True)


def _write(repo, rel, text):
    path = os.path.join(repo, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _pins(text):
    return {e["catalog"]: e["pinned"] for e in yaml.safe_load(text)["entries"]
            if isinstance(e, dict) and "pinned" in e and "catalog" in e}


def _same_entries(a, b):
    ea, eb = a.get("entries") or [], b.get("entries") or []
    return ([e["catalog"] for e in ea] == [e["catalog"] for e in eb]
            and all(lockfile.entries_equal(x, y, ignore=()) for x, y in zip(ea, eb)))


class _Bot:
    """Everything one run shares, and the work for one target."""

    def __init__(self, say, git, gitlab, nexus, registry, repo, catalog, catalog_commit, index, links):
        self.say, self.git, self.gitlab, self.nexus, self.registry = say, git, gitlab, nexus, registry
        self.repo, self.catalog, self.catalog_commit = repo, catalog, catalog_commit
        self.index, self.links = index, links

    def _resolve(self, text, main_lock, strict):
        try:
            manifest = yaml.safe_load(text)
        except yaml.YAMLError:
            raise _Failed("NOT_RESOLVED the manifest is not valid YAML")
        if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
            raise _Failed("NOT_RESOLVED the manifest must be a mapping with an `entries` list")
        meta = {"manifest_sha256": lockfile.manifest_sha256(text.encode("utf-8")), "catalog_commit": self.catalog_commit}
        res = resolve.resolve(manifest, self.catalog, self.index, main_lock, meta)
        if strict and res.errors:
            raise _Failed(*["%s %s: %s" % (code, cid, res.messages.get(cid, "")) for cid, code in res.errors.items()])
        return res

    def _read(self, rev, path):
        """The file's text, or None when it is not there."""
        try:
            return self.git.show(self.repo, rev, path)
        except gitops.NoSuchPath:
            return None

    def _owner_edits(self, name, tip, mr):
        """The owner's edits on the branch, or {} when no MR is open for it (Ruling AL).

        The branch must hold a commit of the bot's either way: the bot does not overwrite a
        branch that somebody else made. But an edit counts only while its MR is open. Once the
        MR is closed, the branch is not the owner's work in progress, and an old edit could undo
        what main holds now.
        """
        mine = self.git.last_commit_with_trailer(self.repo, tip, TRAILER, name)
        if mine is None:
            raise _Failed("BRANCH_NOT_THE_BOTS %s%s has no commit by the bot, so the bot will not overwrite it"
                          % (BRANCH_PREFIX, name))
        if mr is None:
            return {}
        path = name + ".yaml"
        return manifest_edit.owner_edits(self.git.show(self.repo, mine, path), self.git.show(self.repo, tip, path))

    def _branch_is_right(self, tip, name, text, lock):
        """True when the branch tip already holds this manifest and these lock entries, on top of main."""
        tip_text = self._read(tip, name + ".yaml")
        tip_lock_text = self._read(tip, "lockfiles/%s.resolved.yaml" % name)
        if tip_text != text or tip_lock_text is None:
            return False
        if not self.git.is_ancestor(self.repo, "origin/main", tip):
            return False
        try:
            tip_lock = lockfile.load(tip_lock_text)
        except lockfile.LockError:
            return False
        return (tip_lock["manifest_sha256"] == lock["manifest_sha256"] and tip_lock["system"] == lock["system"]
                and _same_entries(tip_lock, lock))

    def _build(self, name, bot, title, pure, text, lock_text):
        """Rebuild the branch on main: the bot's own commit, then (if any) the owner's edits."""
        lock_path = "lockfiles/%s.resolved.yaml" % name
        edited = text != pure
        self.git.checkout_from(self.repo, "main", bot)
        _write(self.repo, name + ".yaml", pure)
        if not edited:
            _write(self.repo, lock_path, lock_text)
        self.git.commit(self.repo, title, AUTHOR, {TRAILER: name})
        if edited:
            _write(self.repo, name + ".yaml", text)
            _write(self.repo, lock_path, lock_text)
            self.git.commit(self.repo, "%s: keep the owner's edits and lock them" % name, AUTHOR, {EDITS_TRAILER: name})

    def _delete_after_close(self, name, bot, tip, iid):
        """An MR that is closed leaves its branch. Delete it, so no old edit can come back (Ruling AL).

        The delete has a lease, like the push: the tip is read again, and a branch that is not
        where the bot first read it is kept, because the owner pushed in between (N3). If the
        delete fails, the log says the MR is closed but the branch stayed, then the fault goes up (N5).
        """
        now = self.git.fetch_branches(self.repo, BRANCH_PREFIX)
        tip_now = self.git.head(self.repo, "origin/" + bot) if bot in now else None
        if tip_now is not None and tip_now != tip:
            self.say("OK %s closed MR !%d but kept %s: it moved from %s to %s after the bot read it, "
                     "so the new commit is not deleted" % (name, iid, bot, (tip or "none")[:12], tip_now[:12]))
            return
        try:
            self.gitlab.delete_branch(bot)
        except Exception:
            self.say("ERROR %s MR !%d is closed but the branch %s stayed: the delete failed" % (name, iid, bot))
            raise
        self.say("OK %s closed MR !%d and deleted %s: nothing is left to change" % (name, iid, bot))

    def target(self, name, branches):
        bot = BRANCH_PREFIX + name
        main_text = self.git.show(self.repo, "origin/main", name + ".yaml")
        main_lock_text = self._read("origin/main", "lockfiles/%s.resolved.yaml" % name)
        try:
            main_lock = lockfile.load(main_lock_text) if main_lock_text is not None else None
        except lockfile.LockError as err:
            raise _Failed("LOCK_STALE main's lock cannot be read: %s" % err.message)
        tip = self.git.head(self.repo, "origin/" + bot) if bot in branches else None
        mr = self.gitlab.find_open_mr(bot)
        edits = self._owner_edits(name, tip, mr) if tip else {}

        # The bot's own pin moves, then the owner's edits on top.
        pure = main_text
        for cid, (old, new) in self._resolve(main_text, main_lock, strict=False).pin_moves.items():
            pure = manifest_edit.move_pin(pure, cid, old, new)
        text = manifest_edit.apply_owner_edits(pure, edits) if edits else pure
        res = self._resolve(text, main_lock, strict=True)
        lock_text = lockfile.dump(res.lock)

        # Checks. The store check asks Nexus; check_lock is the check the manifests pipeline will run.
        findings = store_check.verify(res.lock, self.nexus, self.registry)
        findings += check_lock.check(text.encode("utf-8"), lock_text, self.catalog, self.index, main_lock, "mr")
        if findings:
            shown = [str(f) for f in findings[:MAX_LINES]]
            if len(findings) > MAX_LINES:
                shown.append("... and %d more" % (len(findings) - MAX_LINES))
            raise _Failed(*shown)

        changed = main_lock is None or bool(lockfile.changed_entries(main_lock, res.lock)) or text != main_text
        if not changed:
            if mr:
                self.gitlab.note(mr["iid"], "Main now holds everything this MR proposed, or the change is gone. "
                                 "The bot is closing it.")
                self.gitlab.close(mr["iid"])
                self._delete_after_close(name, bot, tip, mr["iid"])
            else:
                self.say("OK %s nothing to change" % name)
            return

        old_pins = _pins(main_text)
        applied = {cid: (old_pins[cid], new) for cid, new in _pins(text).items()
                   if cid in old_pins and old_pins[cid] != new}
        title = mr_text.title(name, applied)
        description = mr_text.describe(name, dataclasses.replace(res, pin_moves=applied), main_lock,
                                       self.links, self.index)

        pushed = False
        if tip is None or not self._branch_is_right(tip, name, text, res.lock):
            self._build(name, bot, title, pure, text, lock_text)
            self.git.push_force_with_lease(self.repo, bot, tip)
            pushed = True
        if mr is None:
            made = self.gitlab.create_mr(bot, title, description)
            self.say("OK %s opened MR !%d %s" % (name, made["iid"], made["web_url"]))
        elif mr.get("title") != title or mr.get("description") != description:
            self.gitlab.update_mr(mr["iid"], title, description)
            self.say("OK %s updated MR !%d" % (name, mr["iid"]))
        else:
            self.say("OK %s MR !%d is up to date%s" % (name, mr["iid"], "" if pushed else ", nothing pushed"))


def _gitlab_values_match(env, cfg):
    """The names GitLab sets in every job. If one is set and is not what bot.json says, a person changed it."""
    bad = []
    for key, want in (("CI_SERVER_URL", cfg["gitlab_url"]), ("CI_API_V4_URL", cfg["api_url"])):
        if env.get(key) and env[key].rstrip("/") != want:
            bad.append(key)
    return bad


def run(env, git, gitlab, nexus, registry, clock, config_path=CONFIG_FILE):
    """Run the bot once. Returns 0, or 1 if the setup or any target failed.

    `env` holds the two secrets, the optional trigger values, and GitLab's own CI_SERVER_URL and
    CI_API_V4_URL (compared, never used). Everything else comes from the file at `config_path`.
    """
    say = _Say([env.get("MANIFEST_BOT_TOKEN"), env.get("NEXUS_PASSWORD")])
    try:
        cfg = load_config(config_path)
    except _BadConfig as err:
        say("ERROR BAD_CONFIG %s" % err)
        return 1
    missing = [k for k in SECRETS if not env.get(k)]
    if missing:
        say("ERROR BAD_CONFIG missing variables: %s" % ", ".join(missing))
        return 1
    changed = _gitlab_values_match(env, cfg)
    if changed:
        say("ERROR BAD_CONFIG %s differs from bot.json on release main, so the run was started with a changed value. "
            "Nothing was called." % " and ".join(changed))
        return 1
    started = clock()
    say("RUN manifest-bot started %s" % started.isoformat())
    token, cafile = env["MANIFEST_BOT_TOKEN"], cfg["ca_file"]
    server, projects = cfg["gitlab_url"], cfg["projects"]
    promotion_url = env.get("PROMOTION_PIPELINE_URL") or None
    if promotion_url and not mr_text.trusted_promotion_url(promotion_url, server):
        say("INFO PROMOTION_PIPELINE_URL ignored: it is not a vetting pipeline on this GitLab")
        promotion_url = None
    links = {"gitlab_url": server, "bundles_project": projects["bundles"], "promotions_project": projects["promotions"],
             "catalog_project": projects["catalog"], "promotion_pipeline": promotion_url, "import_mrs": {}}
    workdir = tempfile.mkdtemp(prefix="manifest-bot-")
    reg = None
    failed = 0
    try:
        try:
            g = git(token, cafile, workdir)
            nx = nexus(cfg["nexus_url"], cfg["nexus_user"], env["NEXUS_PASSWORD"], cafile)
            reg = registry(cfg["registry_host"], cfg["nexus_user"], env["NEXUS_PASSWORD"], cafile)
            gl = gitlab(cfg["api_url"], projects["manifests"], token, cafile)
            repos = {}
            for key, branch in (("manifests", "main"), ("catalog", "main"), ("promotions", "main"),
                                ("bundles", "vetting")):
                repos[key] = os.path.join(workdir, key)
                g.clone("%s/%s.git" % (server, projects[key]), repos[key], branch)
            # The catalog project keeps its entries in catalog/entries (its seed puts the repo's catalog/ folder there).
            catalog = resolve.load_catalog(os.path.join(repos["catalog"], "catalog", "entries"))
            names = sorted(n[:-len(".yaml")] for n in g.files(repos["manifests"], "origin/main") if n.endswith(".yaml"))
            names = [n for n in names if TARGET.fullmatch(n)]
            wanted = (env.get("MANIFEST_BOT_TARGET") or "").strip()
            if wanted:
                if wanted not in names:
                    say("ERROR NO_TARGET MANIFEST_BOT_TARGET names %r, and manifests main has no such manifest" % wanted[:80])
                    return 1
                names = [wanted]
            branches = set(g.fetch_branches(repos["manifests"], BRANCH_PREFIX))
            catalog_commit = g.head(repos["catalog"])
            promotions_commit = g.head(repos["promotions"])
            records = Records(repos["bundles"])
        except Exception as err:
            say("ERROR SETUP %s: %s" % (type(err).__name__, err))
            return 1
        try:
            index = approved_index.load(repos["promotions"], promotions_commit, records)
            bot = _Bot(say, g, gl, nx, reg, repos["manifests"], catalog, catalog_commit, index, links)
            for name in names:
                try:
                    bot.target(name, branches)
                except _Failed as err:
                    failed += 1
                    for line in err.lines:
                        say("ERROR %s %s" % (name, line))
                except gitops.PushRefused as err:
                    failed += 1
                    say("ERROR %s PUSH_REFUSED %s. The next run will read it and go on." % (name, err))
                except Exception as err:  # one target's fault must not stop the others
                    failed += 1
                    say("ERROR %s FAILED %s: %s" % (name, type(err).__name__, err))
        except Exception as err:
            failed += 1
            say("ERROR INDEX %s: %s" % (type(err).__name__, err))
        finally:
            records.close()
        done = clock()
        say("SUMMARY %d targets, %d failed, %d seconds" % (len(names), failed, (done - started).total_seconds()))
        return 1 if failed else 0
    finally:
        if reg is not None:
            reg.close()
        shutil.rmtree(workdir, ignore_errors=True)


def main(env=None):
    env = os.environ if env is None else env
    return run(env, gitops.Git, GitLab, Nexus, Registry, lambda: datetime.now(timezone.utc))


if __name__ == "__main__":
    sys.exit(main())
