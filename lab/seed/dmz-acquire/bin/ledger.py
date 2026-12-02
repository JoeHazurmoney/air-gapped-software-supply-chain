#!/usr/bin/env python3
"""The ledger of sent pins: what the DMZ acquire pipeline has already sent (story P1-F2-S8).

Every sealed drop leaves a file `sent/<drop>.json` on the `sent` branch of this project.
A later run reads them all and skips the pins they list, before downloading anything.
Two commands:

    read  --catalog D --resend R --out sent.json [--ignore]   write {"sent": {key: drop}}
    write --part part-E.json --pins pins-E.json --resend R --catalog-commit C
                                                              record the drop and push it

A pin key is one line of text: `oci:<repo>@<index digest>:<platforms>`, `rpm:<repo url>:<nevra>`,
`raw:<url>:<sha256>`, `ocp:<hash of source and verification>`, `rpm-repo:<entry id>:<nevra>`. The last
one is for a whole-repo rpm entry (`source.whole_repo: true`). It carries the entry's ID, so two entries
on one repo URL, or a whole-repo entry and a subset entry, never share a key. Its keys are known only
after the repo's `primary.xml` is read, so `read` can't list them. A feed entry has no key: a
feed changes daily, so it is never skipped. The catalog drop has one pin, id `dmz-catalog`,
with the key `catalog:<tree hash of the catalog folder>`: the newest catalog drop's tree is not sent twice. A revert to an older tree is sent again.

`RESEND` (`all` or a comma list of catalog IDs) leaves those entries' keys out of sent.json,
so their pins are acquired again. For a whole-repo entry that means every key that starts with
`rpm-repo:<entry id>:`. An ID that isn't in the catalog fails `read` with
RESEND_UNKNOWN, before anything is downloaded. The reserved ID `dmz-catalog` is always known: it
leaves out only the `catalog:` keys.

The job token goes to git only through GIT_CONFIG_* environment variables scoped to the
remote URL, never argv or the URL, and is removed from any git output put in an error.
The settings come from CI_SERVER_HOST, CI_PROJECT_PATH, CI_JOB_TOKEN, CI_SERVER_TLS_CA_FILE
(and CI_PIPELINE_IID for `write`). Python 3.12, standard library plus PyYAML.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import yaml

AUTHOR_NAME = "acquire-bot"
AUTHOR_EMAIL = "acquire-bot@dmz-git01"
USER = "gitlab-ci-token"
BRANCH = "sent"
ECOS = ("oci", "rpm", "raw", "feed", "ocp", "catalog")
DROP_RE = re.compile(r"^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp|catalog))?$")
# The DMZ catalog travels as one git bundle. It is not a catalog entry, so it has a reserved ID and a key
# of its own: `catalog:<tree hash of the catalog folder>`.
CATALOG_ID = "dmz-catalog"
CATALOG_PREFIX = "catalog:"
# A whole-repo rpm entry keys each package by the entry's ID, not the repo URL: `rpm-repo:<id>:<nevra>`.
REPO_PREFIX = "rpm-repo:"
CATALOG_KEY = re.compile(r"^catalog:[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
SEALED_AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_NON_FF = re.compile(r"non-fast-forward|fetch first|\(fetch first\)|rejected", re.I)


class LedgerError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


# ---- pin keys ---------------------------------------------------------------------------

def ocp_pin_hash(entry):
    """Hash of the whole source and verification blocks, so any change makes a new pin."""
    body = {"source": entry.get("source"), "verification": entry.get("verification")}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_whole_repo(entry):
    """True for an rpm entry with source.whole_repo set to a real true. The catalog tools use the same rule."""
    source = entry.get("source")
    return entry.get("ecosystem") == "rpm" and isinstance(source, dict) and source.get("whole_repo") is True


def repo_key_prefix(pid):
    """The start of every pin key of one whole-repo entry."""
    return "%s%s:" % (REPO_PREFIX, pid)


def repo_pin_key(pid, nevra):
    """The pin key of one package of a whole-repo entry. An epoch stays in the NEVRA (`1:bind-...`)."""
    return repo_key_prefix(pid) + nevra


def pin_keys(entry):
    """[{"id", "key", "item"}] for one catalog entry. item is the image ref, the NEVRA, the URL, or None.

    A whole-repo entry has no keys here: its packages are known only after `primary.xml` is read.
    """
    if is_whole_repo(entry):
        return []
    eco, pid = entry.get("ecosystem"), entry.get("id")
    src = entry.get("source") or {}
    ver = entry.get("verification") or {}
    out = []
    if eco == "oci":
        platforms = ",".join(sorted(src.get("platforms") or ["linux/amd64"]))
        for ref in src.get("images") or []:
            repo_tag, _, digest = ref.partition("@")
            repo = repo_tag.rsplit(":", 1)[0] if ":" in repo_tag.rsplit("/", 1)[-1] else repo_tag
            out.append({"id": pid, "key": "oci:%s@%s:%s" % (repo, digest, platforms), "item": ref})
    elif eco == "rpm":
        for nevra in src.get("packages") or []:
            out.append({"id": pid, "key": "rpm:%s:%s" % (src.get("repo_url"), nevra), "item": nevra})
    elif eco == "raw":
        if src.get("url") and not src.get("feed"):
            out.append({"id": pid, "key": "raw:%s:%s" % (src["url"], ver.get("sha256")), "item": src["url"]})
    elif eco == "ocp":
        out.append({"id": pid, "key": "ocp:" + ocp_pin_hash(entry), "item": None})
    return out


def load_entries(entries_dir):
    out = []
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if data:   # None: the file is only comments
            out.append(data)
    return out


# ---- records ----------------------------------------------------------------------------

def check_record(rec):
    def bad(why):
        raise LedgerError("LEDGER_INVALID", why)
    if not isinstance(rec, dict):
        bad("the record is not a JSON object")
    drop = rec.get("drop")
    if not isinstance(drop, str) or not DROP_RE.fullmatch(drop):
        bad("drop %r is not a drop ID" % (drop,))
    if rec.get("eco") not in ECOS:
        bad("eco %r is not one of %s" % (rec.get("eco"), ", ".join(ECOS)))
    iid = rec.get("pipeline_iid")
    if not isinstance(iid, int) or isinstance(iid, bool):
        bad("pipeline_iid is not an integer")
    if not isinstance(rec.get("catalog_commit"), str) or not HEX40.fullmatch(rec["catalog_commit"]):
        bad("catalog_commit is not 40 lowercase hex")
    if not isinstance(rec.get("sealed_at"), str) or not SEALED_AT_RE.fullmatch(rec["sealed_at"]):
        bad("sealed_at is not a UTC time ending in Z")
    if not isinstance(rec.get("resend"), bool):
        bad("resend is not true or false")
    pins = rec.get("pins")
    if not isinstance(pins, list):
        bad("pins is missing or not a list")
    for p in pins:
        if not (isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("key"), str)):
            bad("a pin needs a text id and key")
        if p["key"].startswith(("rpm:", REPO_PREFIX)) and not (isinstance(p.get("sha256"), str) and HEX64.fullmatch(p["sha256"])):
            bad("rpm pin %s has no sha256" % p["key"])
        if rec.get("eco") == "catalog" and not CATALOG_KEY.fullmatch(p["key"]):
            bad("catalog pin %r is not catalog:<40 lowercase hex>" % p["key"])
    feeds = rec.get("feeds")
    if rec["eco"] == "feed":
        if not isinstance(feeds, list):
            bad("a feed record needs a feeds list")
        for fd in feeds:
            if not (isinstance(fd, dict) and isinstance(fd.get("id"), str) and isinstance(fd.get("file"), str)
                    and isinstance(fd.get("sha256"), str) and HEX64.fullmatch(fd["sha256"])):
                bad("a feed needs id, file and sha256")
    elif feeds is not None:
        bad("feeds is only for a feed record")


def make_record(drop, eco, pipeline_iid, catalog_commit, sealed_at, resend, pins, feeds):
    rec = {"drop": drop, "eco": eco, "pipeline_iid": int(pipeline_iid), "catalog_commit": catalog_commit,
           "sealed_at": sealed_at, "resend": bool(resend), "pins": list(pins)}
    if eco == "feed":
        rec["feeds"] = list(feeds or [])
    check_record(rec)
    return rec


def read_sent(folder):
    """{key: drop} from every sent/*.json under folder. No folder means nothing sent.

    A key counts as sent for good, except a `catalog:` key. That one counts only while it belongs to the
    newest catalog drop (by date, then pipeline number, read from the drop name). A revert to an
    earlier catalog tree must cross again, or the enclave would keep the newer catalog unseen.
    """
    sent_dir = os.path.join(folder, "sent")
    if not os.path.isdir(sent_dir):
        return {}
    out = {}
    newest = None   # ((date, iid), drop record) of the newest catalog drop
    for name in sorted(os.listdir(sent_dir)):
        full = os.path.join(sent_dir, name)
        if not (name.endswith(".json") and os.path.isfile(full)):
            raise LedgerError("LEDGER_INVALID", "sent/%s is not a drop record file" % name)
        try:
            with open(os.path.join(sent_dir, name), encoding="utf-8") as f:
                rec = json.load(f)
        except ValueError as e:
            raise LedgerError("LEDGER_INVALID", "sent/%s is not valid JSON: %s" % (name, e))
        try:
            check_record(rec)
        except LedgerError as e:
            raise LedgerError("LEDGER_INVALID", "sent/%s: %s" % (name, e))
        if name != rec["drop"] + ".json":
            raise LedgerError("LEDGER_INVALID", "sent/%s holds drop %s" % (name, rec["drop"]))
        if rec["eco"] == "catalog":
            _, date, iid = rec["drop"].split("-")[:3]
            order = (int(date), int(iid))
            if newest is None or order > newest[0]:
                newest = (order, rec)
            continue
        for p in rec["pins"]:
            out.setdefault(p["key"], rec["drop"])
    if newest is not None:
        for p in newest[1]["pins"]:
            out.setdefault(p["key"], newest[1]["drop"])
    return out


def load_sent(path):
    """{key: drop} from the skip file `read` wrote ({"sent": {key: drop}}). Anything else is BAD_SENT."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise LedgerError("BAD_SENT", "%s: %s" % (path, e))
    sent = doc.get("sent") if isinstance(doc, dict) else None
    if not (isinstance(sent, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in sent.items())):
        raise LedgerError("BAD_SENT", "%s must be an object with a sent map of text keys to text drop names" % path)
    return sent


def write_pins_out(path, eco, pins, feeds):
    """The pins and feed files a run moved into its drop, for `write --pins`."""
    _write_json(path, {"eco": eco, "pins": list(pins), "feeds": list(feeds)})


# ---- git --------------------------------------------------------------------------------

class GitLedger:
    def __init__(self, workdir, remote_url, token, cafile, branch=BRANCH, git="git"):
        self.workdir = workdir
        self.remote_url = remote_url
        self.token = token
        self.cafile = cafile
        self.branch = branch
        self.git = git
        self._header = "Basic " + base64.b64encode((USER + ":" + token).encode()).decode()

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
            env["GIT_%s_NAME" % who] = AUTHOR_NAME
            env["GIT_%s_EMAIL" % who] = AUTHOR_EMAIL
        return env

    def _redact(self, text):
        secrets = {self.token, self._header, self._header.split(" ", 1)[1]}
        for s in sorted(secrets, key=len, reverse=True):
            if s:
                text = text.replace(s, "***")
        return text

    def _run(self, *args, cwd=None):
        try:
            p = subprocess.run([self.git, *args], cwd=cwd, env=self._env(),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace")
        except OSError as e:
            raise LedgerError("GIT_FAILED", "git %s failed: %s" % (args[0], self._redact(str(e))))
        if p.returncode != 0:
            raise LedgerError("GIT_FAILED", "git %s failed (exit %d): %s"
                              % (args[0], p.returncode, self._redact(p.stdout.strip())))
        return p.stdout

    def clone(self):
        self._run("clone", "--quiet", "--depth", "1", "--single-branch",
                  "--branch", self.branch, self.remote_url, self.workdir)

    def write(self, record):
        check_record(record)
        path = os.path.join(self.workdir, "sent", record["drop"] + ".json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
        return path

    def commit_push(self, message, tries=5):
        self._run("add", "-A", cwd=self.workdir)
        self._run("commit", "--quiet", "-m", message, cwd=self.workdir)
        for attempt in range(1, tries + 1):
            try:
                self._run("push", "--quiet", "origin", "HEAD:refs/heads/" + self.branch, cwd=self.workdir)
                return
            except LedgerError as e:
                # Another job pushed first: take its commit under ours and try again.
                if attempt == tries or not _NON_FF.search(str(e)):
                    raise
                self._run("fetch", "--quiet", "origin", self.branch, cwd=self.workdir)
                self._run("rebase", "--quiet", "FETCH_HEAD", cwd=self.workdir)


# ---- commands ---------------------------------------------------------------------------

def _ledger(env, workdir):
    for key in ("CI_SERVER_HOST", "CI_PROJECT_PATH", "CI_JOB_TOKEN"):
        if not env.get(key):
            raise LedgerError("NO_SETTING", "%s is not set" % key)
    url = "https://%s/%s.git" % (env["CI_SERVER_HOST"], env["CI_PROJECT_PATH"])
    return GitLedger(workdir, url, env["CI_JOB_TOKEN"], env.get("CI_SERVER_TLS_CA_FILE") or None)


def _resend_keys(resend, entries):
    """None for `all`, else the set of keys of the named entries. An unknown ID is an error."""
    text = (resend or "").strip()
    if text == "all":
        return None
    ids = [i.strip() for i in text.split(",") if i.strip()]
    known = {e.get("id") for e in entries} | {CATALOG_ID}
    for i in ids:
        if i not in known:
            raise LedgerError("RESEND_UNKNOWN", i)
    keys = set()
    for e in entries:
        if e.get("id") in ids:
            keys.update(p["key"] for p in pin_keys(e))
    return keys


def _resend_prefixes(resend, entries):
    """Key prefixes of the whole-repo entries named in RESEND (every one of them for `all`).

    Their pin keys aren't known before the repo is read, so `read` drops them by prefix instead.
    """
    text = (resend or "").strip()
    ids = None if text == "all" else {i.strip() for i in text.split(",") if i.strip()}
    return tuple(repo_key_prefix(e["id"]) for e in entries
                 if is_whole_repo(e) and (ids is None or e.get("id") in ids))


def _write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def _cmd_read(args, env):
    if args.ignore:
        _write_json(args.out, {"sent": {}})
        print("OK ledger ignored (no skipping)")
        return
    entries = load_entries(args.catalog)
    drop_keys = _resend_keys(args.resend, entries)   # before cloning: a typo fails fast
    work = tempfile.mkdtemp(prefix="ledger-")
    try:
        led = _ledger(env, os.path.join(work, "clone"))
        led.clone()
        sent = read_sent(led.workdir)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if drop_keys is None:
        sent = {}
    else:
        named = [i.strip() for i in (args.resend or "").split(",")]
        drop_catalog = CATALOG_ID in named
        prefixes = _resend_prefixes(args.resend, entries)
        sent = {k: d for k, d in sent.items()
                if k not in drop_keys and not k.startswith(prefixes)
                and not (drop_catalog and k.startswith(CATALOG_PREFIX))}
    _write_json(args.out, {"sent": sent})
    print("OK ledger: %d pins sent%s" % (len(sent), " (resend %s)" % args.resend if args.resend else ""))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _cmd_write(args, env):
    if not HEX40.fullmatch(args.catalog_commit or ""):
        raise LedgerError("BAD_COMMIT", "--catalog-commit must be 40 lowercase hex")
    part = _load_json(args.part)
    if not (isinstance(part, dict) and isinstance(part.get("drop"), str) and isinstance(part.get("eco"), str)):
        raise LedgerError("BAD_PART", "%s needs a text drop and eco" % args.part)
    doc = _load_json(args.pins)
    if not (isinstance(doc, dict) and isinstance(doc.get("eco"), str) and isinstance(doc.get("pins"), list)):
        raise LedgerError("BAD_PINS", "%s must be an object with eco and a pins list" % args.pins)
    if doc["eco"] != part["eco"]:
        raise LedgerError("BAD_PINS", "pins are for %s but the part is %s" % (doc["eco"], part["eco"]))
    pins, feeds = doc["pins"], doc.get("feeds") or []
    if not isinstance(feeds, list) or (feeds and part["eco"] != "feed"):
        raise LedgerError("BAD_PINS", "feeds must be a list, and only a feed drop may have any")
    iid = env.get("CI_PIPELINE_IID") or ""
    if not (iid.isascii() and iid.isdigit()):
        raise LedgerError("NO_SETTING", "CI_PIPELINE_IID is missing or not a number")
    sealed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = make_record(part["drop"], part["eco"], int(iid), args.catalog_commit, sealed_at,
                      bool((args.resend or "").strip()), pins, feeds)
    work = tempfile.mkdtemp(prefix="ledger-")
    try:
        led = _ledger(env, os.path.join(work, "clone"))
        led.clone()
        led.write(rec)
        led.commit_push("sent: %s (%d pins)" % (rec["drop"], len(rec["pins"])))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("OK ledger: %s recorded (%d pins)" % (rec["drop"], len(rec["pins"])))


def main(argv=None, env=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description="Read and write the ledger of sent pins.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("read", help="write the keys already sent to a JSON file")
    p.add_argument("--catalog", required=True)
    p.add_argument("--resend", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--ignore", action="store_true", help="skip nothing and don't clone")
    p = sub.add_parser("write", help="record a sealed drop's pins and push them")
    p.add_argument("--part", required=True)
    p.add_argument("--pins", required=True)
    p.add_argument("--resend", default="")
    p.add_argument("--catalog-commit", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "read":
            _cmd_read(args, env)
        else:
            _cmd_write(args, env)
    except LedgerError as err:
        print("ERROR %s %s" % (err.code, err))
        return 1
    except (OSError, ValueError, KeyError) as err:
        print("ERROR IO_ERROR %s" % (getattr(err, "strerror", None) or err))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
