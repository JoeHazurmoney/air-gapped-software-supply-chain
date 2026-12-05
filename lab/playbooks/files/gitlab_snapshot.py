#!/usr/bin/env python3
"""Helper for the GitLab snapshot playbook (lab/playbooks/gitlab_snapshot.yml; story PC-F1-S1, #186).

The playbook only reads from the two lab GitLabs. This helper turns what it read into the files kept
in the repo. Every kept field is on an allow-list (KINDS, which follows the spec's appendix), so a
field GitLab adds later is dropped, not copied.

This part holds:
  pick, pick_batch   keep only the listed fields of one API answer
  clean_trace, redact, cut   make a job log readable, take secrets out, and shorten it
  extract_records, verify_sums   take the acquire records out of a job's artifacts zip
  reads, plan_git   plan each batch of reads, and the git clones, from the answers saved so far
  render, check, people, compare   write the files kept in the repo, check them, list the people
                    in them, and list what changed between two runs

Answers that can carry a secret value (variables, tokens, runners and so on) never touch a file as
they came. The playbook pipes them to `pick-batch` on stdin, and only the picked JSON is saved.

Usage:
  gitlab_snapshot.py pick-batch <work> <host>
      Reads a JSON list of {save, status, json} from stdin. Writes tmp/picked/<host>/<save> (the
      picked JSON) and <save>.status under <work>. Prints only the save names it wrote.
  gitlab_snapshot.py reads <work> <host> <stage>      prints a JSON list of reads to make
  gitlab_snapshot.py plan-git <work> <host>           prints a JSON list of clones to make
  gitlab_snapshot.py render <work> --date <date>      writes out/snapshots/<date>/gitlab
  gitlab_snapshot.py check <work> --repo <root>       exit 0 when the output is sound, 1 if not
  gitlab_snapshot.py people <work>                    prints names and emails, exit 1 on a new address
  gitlab_snapshot.py compare <outA> <outB>            prints each difference, exit 1 if any
Any failure prints `FAULT <message>` and exits 2. A message never holds a value from an answer.
Python 3.12 or newer. The standard library only, except PyYAML for render, check, people and compare.
Each run must start with an empty tmp/ (the play makes a new work folder), because a Fault in
pick-batch or render can leave part of a file behind.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import urllib.parse
import zipfile


class Fault(Exception):
    """A stop on purpose. The message names the problem, never a value from an answer."""


# --- What each kind keeps (the spec's appendix) ------------------------------------------------
# "fields" are paths. `a.b` is a nested field. `a[].b` is a field of each item of a list. A field
# that is not listed is dropped. A missing field is left out of the result, not an error.
# "sort" is the key of a list answer, "desc" reverses it. "whole" keeps the answer as it is.
# "scalar" turns each item into its first present field (for the job token allow-lists).

_ACCESS = ["access_level", "access_level_description", "user_id", "group_id", "deploy_key_id"]


def _levels(name):
    return [name + "[]." + f for f in _ACCESS]


KINDS = {
    "version": {"fields": ["version", "revision"], "sort": []},
    # Planning only: never rendered (Ruling 26).
    "project list": {"fields": ["id", "name", "path", "path_with_namespace"], "sort": ["id"]},
    "runner list": {"fields": ["id", "description"], "sort": ["id"]},
    "schedule list": {"fields": ["id", "description"], "sort": ["id"]},
    "project": {"fields": [
        "id", "path_with_namespace", "name", "description", "default_branch", "visibility",
        "merge_method", "squash_option", "only_allow_merge_if_pipeline_succeeds",
        "only_allow_merge_if_all_discussions_are_resolved", "allow_merge_on_skipped_pipeline",
        "remove_source_branch_after_merge", "merge_requests_access_level", "builds_access_level",
        "issues_access_level", "wiki_access_level", "ci_config_path", "ci_default_git_depth",
        "ci_forward_deployment_enabled", "ci_job_token_scope_enabled", "ci_separated_caches",
        "build_timeout", "auto_cancel_pending_pipelines", "shared_runners_enabled",
        "group_runners_enabled", "public_jobs", "restrict_user_defined_variables",
        "ci_pipeline_variables_minimum_override_role", "keep_latest_artifact",
        "printing_merge_request_link_enabled", "resolve_outdated_diff_discussions", "topics"],
        "sort": []},
    "group": {"fields": [
        "id", "full_path", "name", "description", "visibility", "default_branch_protection_defaults",
        "project_creation_level", "subgroup_creation_level", "require_two_factor_authentication",
        "shared_runners_setting", "request_access_enabled", "share_with_group_lock"], "sort": []},
    "protected branch": {"fields": ["name", "allow_force_push", "code_owner_approval_required"]
                         + _levels("push_access_levels") + _levels("merge_access_levels")
                         + _levels("unprotect_access_levels"), "sort": ["name"]},
    "protected tag": {"fields": ["name"] + _levels("create_access_levels"), "sort": ["name"]},
    # The whole answer when it is 200, and a note when it is not (GitLab CE has no approvals).
    "approvals": {"fields": [], "sort": [], "whole": True},
    "variable": {"fields": ["key", "variable_type", "environment_scope", "protected", "masked",
                            "hidden", "raw", "description"], "sort": ["key", "environment_scope"]},
    # last_pipeline.id is for planning only (the nightly's pipeline). Render never writes it.
    "schedule": {"fields": ["id", "description", "ref", "cron", "cron_timezone", "active",
                            "owner.username", "variables[].key", "variables[].variable_type",
                            "last_pipeline.id"], "sort": ["description"]},
    "member": {"fields": ["username", "name", "access_level", "state", "expires_at"],
               "sort": ["username"]},
    "user": {"fields": ["username", "name", "state", "bot", "is_admin"], "sort": ["username"]},
    "token": {"fields": ["id", "name", "user_id", "scopes", "access_level", "active", "revoked",
                         "expires_at", "created_at"], "sort": ["name", "id"]},
    "job token scope": {"fields": ["inbound_enabled", "outbound_enabled"], "sort": []},
    "allowlist": {"fields": ["path_with_namespace", "full_path"], "sort": [], "scalar": True},
    "environment": {"fields": ["name", "state", "tier"], "sort": ["name"]},
    "runner": {"fields": ["id", "description", "runner_type", "paused", "is_shared", "tag_list",
                          "run_untagged", "locked", "access_level", "maximum_timeout",
                          "maintenance_note", "version", "projects[].path_with_namespace",
                          "groups[].full_path"], "sort": ["description", "id"]},
    "branch head": {"fields": ["name", "commit.id"], "sort": []},
    "mr": {"fields": ["iid", "title", "description", "state", "source_branch", "target_branch",
                      "author.username", "merged_by.username", "created_at", "merged_at", "sha",
                      "merge_commit_sha", "squash_commit_sha", "labels", "web_url"],
           "sort": ["iid"], "desc": True},
    "note": {"fields": ["id", "author.username", "created_at", "system", "type", "body",
                        "resolvable", "resolved"], "sort": ["created_at", "id"]},
    "mr approvals": {"fields": ["approved", "approvals_required", "approved_by[].user.username"],
                     "sort": []},
    "pipeline": {"fields": ["id", "iid", "status", "source", "ref", "sha", "created_at",
                            "started_at", "finished_at", "duration", "user.username", "web_url"],
                 "sort": ["id"], "desc": True},
    "job": {"fields": ["id", "name", "stage", "status", "allow_failure", "created_at", "started_at",
                       "finished_at", "duration", "tag_list", "runner.description",
                       "downstream_pipeline.id"], "sort": ["name", "id"]},
}

# The save names in the plan's reads table, in the order they are tried. `sensitive` marks answers
# that can carry a secret value: they must never be written as they came.
_P = r"p/[^/]+/"
SAVE_KINDS = [(re.compile(rx), kind, sensitive) for rx, kind, sensitive in [
    (r"version\.json", "version", False),
    (r"projects\.json", "project list", False),
    (r"runners\.json", "runner list", False),
    (r"users\.json", "user", False),
    (r"tokens\.json", "token", True),
    (r"instance-variables\.json", "variable", True),
    (r"group\.json", "group", True),
    (r"group-members\.json", "member", False),
    (r"group-variables\.json", "variable", True),
    (r"group-access-tokens\.json", "token", True),
    (r"runner-\d+\.json", "runner", True),
    (_P + r"project\.json", "project", True),
    (_P + r"protected-branches\.json", "protected branch", False),
    (_P + r"protected-tags\.json", "protected tag", False),
    (_P + r"approvals\.json", "approvals", False),
    (_P + r"approval-rules\.json", "approvals", False),
    (_P + r"variables\.json", "variable", True),
    (_P + r"schedules\.json", "schedule list", False),
    (_P + r"schedule-\d+\.json", "schedule", True),
    (_P + r"members\.json", "member", False),
    (_P + r"access-tokens\.json", "token", True),
    (_P + r"job-token-scope\.json", "job token scope", False),
    (_P + r"job-token-allowlist\.json", "allowlist", False),
    (_P + r"job-token-groups-allowlist\.json", "allowlist", False),
    (_P + r"environments\.json", "environment", False),
    (_P + r"branch-head\.json", "branch head", False),
    (_P + r"mrs\.json", "mr", False),
    (_P + r"pipelines\.json", "pipeline", False),
    (_P + r"jobs\.json", "job", False),
    (_P + r"mr-\d+-notes\.json", "note", False),
    (_P + r"mr-\d+-approvals\.json", "mr approvals", False),
    (_P + r"pipeline-\d+-jobs\.json", "job", False),
    (_P + r"pipeline-\d+-bridges\.json", "job", False),
    (_P + r"nightly-pipeline\.json", "pipeline", False),
    (_P + r"nightly-jobs\.json", "job", False),
]]


def _entry(save):
    if not isinstance(save, str):
        raise Fault("unknown save: not a name")
    for rx, kind, sensitive in SAVE_KINDS:
        if rx.fullmatch(save):
            return kind, sensitive
    raise Fault("unknown save: " + save)


def kind_for(save):
    """The kind of answer a save name holds. An unknown name is a Fault, so a new read is never
    saved without a decision on what it keeps."""
    return _entry(save)[0]


def is_sensitive(save):
    return _entry(save)[1]


def _tree(fields):
    """Turn path strings into a tree: {(name, is_list): subtree or None}. None keeps the whole value."""
    root = {}
    for field in fields:
        node = root
        parts = field.split(".")
        for i, part in enumerate(parts):
            is_list = part.endswith("[]")
            key = (part[:-2] if is_list else part, is_list)
            if i == len(parts) - 1:
                node.setdefault(key, None)
            else:
                node = node.setdefault(key, {})
    return root


def _take(obj, tree):
    out = {}
    if not isinstance(obj, dict):
        return out
    for (name, is_list), sub in tree.items():
        if name not in obj:
            continue
        val = obj[name]
        if sub is None:
            out[name] = val
        elif is_list:
            if isinstance(val, list):
                out[name] = [_take(item, sub) for item in val if isinstance(item, dict)]
        elif isinstance(val, dict):
            out[name] = _take(val, sub)
    return out


def _dig(obj, path):
    for part in path.split("."):
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def _sort_key(keys):
    # A missing key sorts last, and mixed types never get compared.
    def key(item):
        return tuple((v is None, "" if v is None else v) for v in (_dig(item, k) for k in keys))
    return key


_TREES = {}


def pick(kind, obj, status=200):
    """Keep only the listed fields of one answer. A list answer comes back sorted by the kind's key."""
    spec = KINDS.get(kind)
    if spec is None:
        raise Fault("unknown kind: " + str(kind))
    if spec.get("whole"):
        if status != 200:
            return {"status": status, "note": "not available in GitLab CE"}
        return obj
    if kind not in _TREES:
        _TREES[kind] = _tree(spec["fields"])
    tree = _TREES[kind]

    def one(item):
        if spec.get("scalar"):
            for f in spec["fields"]:
                if isinstance(item, dict) and isinstance(item.get(f), str):
                    return item[f]
            return None
        return _take(item, tree)

    if isinstance(obj, list):
        items = [one(x) for x in obj]
        if spec.get("scalar"):
            return sorted(x for x in items if x is not None)
        if spec["sort"]:
            items = sorted(items, key=_sort_key(spec["sort"]), reverse=bool(spec.get("desc")))
        return items
    return one(obj)


def _safe_save(save):
    parts = save.split("/")
    if save.startswith("/") or "\\" in save or ".." in parts or "" in parts:
        raise Fault("unsafe save name: " + save)


def pick_batch(work, host, items):
    """Write tmp/picked/<host>/<save> and <save>.status for each {save, status, json}.

    The picked JSON is written only for a 200 answer, and for an approvals read whatever its status
    (it writes the "not in CE" note). Returns the save names it wrote."""
    if not isinstance(items, list):
        raise Fault("pick-batch wants a list")
    base = os.path.join(work, "tmp", "picked", host)
    written = []
    for it in items:
        if not isinstance(it, dict) or "save" not in it or "status" not in it:
            raise Fault("pick-batch item needs save and status")
        save, status = it["save"], it["status"]
        kind = kind_for(save)
        _safe_save(save)
        if not isinstance(status, int) or isinstance(status, bool):
            raise Fault("status is not a number: " + save)
        path = os.path.join(base, *save.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if status == 200 or kind == "approvals":
            picked = pick(kind, it.get("json"), status)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(picked, f, indent=1, sort_keys=True)
                f.write("\n")
        with open(path + ".status", "w", encoding="utf-8", newline="\n") as f:
            f.write("%d\n" % status)
        written.append(save)
    return written


# --- Job logs ----------------------------------------------------------------------------------

# A trace line starts with `<ISO timestamp> <2 hex><O or E>[+] `. The `+` marks a continued line.
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z [0-9a-f]{2}[OE]\+? ?")
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_SECTION = re.compile(r"section_(?:start|end):\d+:[^\r\n\x1b]*")


def clean_trace(data):
    """Make a raw job trace readable: no timestamp prefix, colour codes, section markers or
    progress redraws. A line that held only a section marker is dropped."""
    text = data.decode("utf-8", errors="replace")
    out = []
    for line in text.split("\n"):
        line = _TS.sub("", line, count=1)
        had_marker = bool(_SECTION.search(line))
        line = _SECTION.sub("", line)
        line = _ANSI.sub("", line)
        # A carriage return redraws the line, so only the last non-empty piece is what a reader saw.
        pieces = [p for p in line.split("\r") if p != ""]
        line = pieces[-1] if pieces else ""
        if line == "" and had_marker:
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + ("\n" if out else "")


def _join(*parts):
    # The patterns are built from parts so no source file holds one whole secret-like string.
    return "".join(parts)


_TOKEN_PREFIXES = ("glpat", "glrt", "glcbt", "gldt", "glptt", "glft", "glimt", "glagent", "gloas",
                   "glsoat")
_GL_TOKEN = re.compile(r"(?<![A-Za-z0-9])(?:(?:%s)-?|%s)[A-Za-z0-9_.-]{20,}"
                       % ("|".join(_TOKEN_PREFIXES), _join("GR13", "48941")))
_PEM_BEGIN = _join("-----BEGIN ", "[A-Z ]*PRIVATE KEY-----")
_PEM_END = _join("-----END ", "[A-Z ]*PRIVATE KEY-----")
_PEM = re.compile(_PEM_BEGIN + r"[\s\S]*?" + _PEM_END)
_PEM_OPEN = re.compile(_PEM_BEGIN + r"[\s\S]*")      # a key block that has no end line
_HEADER = re.compile(
    r"(?i)(?<![A-Za-z0-9-])((?:proxy-)?authorization|private-token|job-token)(\s*[:=]\s*[\"']?)"
    r"(?:(?:bearer|basic|token)\s+)?[^\s\"']+")
_USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^\s/@\"'?#]+)@")
_KEYVAL = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]+[_.-])*(?:password|passwd|secret|token)(?:[_.-][A-Za-z0-9]+)*)"
    r"(\s*=\s*)(\"[^\"]*\"|'[^']*'|[^\s\"']+)")
# Values that name no secret: GitLab's own mask, and the set/unset flags the lab's jobs print.
_HARMLESS = {"[masked]", "[redacted]", "set", "unset"}
MASK = "[REDACTED]"


def redact(text):
    """Take secret-shaped text out of a log. Returns (text, how many things were replaced).

    The shapes: PEM private keys, auth header values, URL user info, GitLab token prefixes, and
    key=value pairs whose key holds password, passwd, secret or token. The scan after the run is the
    backup; this makes it quiet."""
    count = 0

    def sub(rx, repl):
        nonlocal text, count
        text, n = rx.subn(repl, text)
        count += n

    sub(_PEM, "[REDACTED PRIVATE KEY]")
    sub(_PEM_OPEN, "[REDACTED PRIVATE KEY]")
    sub(_HEADER, lambda m: m.group(1) + m.group(2) + MASK)

    def userinfo(m):
        nonlocal count
        if m.group(2).lower() in _HARMLESS:
            return m.group(0)
        count += 1
        return m.group(1) + MASK + "@"
    text = _USERINFO.sub(userinfo, text)

    sub(_GL_TOKEN, MASK)

    def keyval(m):
        nonlocal count
        if m.group(3).strip("\"'").lower() in _HARMLESS:
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2) + MASK
    text = _KEYVAL.sub(keyval, text)
    return text, count


def cut(text, head, tail):
    """Keep the first `head` and last `tail` lines, with a marker between. Returns
    (text, total lines, lines kept). A short log comes back unchanged."""
    lines = text.splitlines()
    total = len(lines)
    if total <= head + tail:
        return text, total, total
    marker = "[snapshot: %d lines cut here; the first %d and last %d are kept]" % (
        total - head - tail, head, tail)
    kept = lines[:head] + [marker] + lines[len(lines) - tail:]
    return "\n".join(kept) + "\n", total, head + tail


# --- Acquire records ---------------------------------------------------------------------------

_RECORD_TOP = re.compile(r"(?:part-.*|pins-.*)\.json|SHA256SUMS")
_SUMS_LINE = re.compile(r"([0-9a-f]{64})  (.+)")


def _bad_name(name):
    parts = name.split("/")
    return (name.startswith("/") or "\\" in name or ".." in parts or ":" in parts[0]
            or "\x00" in name)


def _wanted(name):
    if name.endswith("/"):
        return False
    if name.startswith("records/"):
        return True
    return "/" not in name and bool(_RECORD_TOP.fullmatch(name))


def extract_records(zip_path, dest_dir, max_bytes=20_000_000):
    """Copy the record files out of a job's artifacts zip, byte for byte: everything under
    records/, `part-*.json`, `pins-*.json` and SHA256SUMS. Returns the sorted names written.

    Anything that could leave dest_dir (a `..`, a leading `/`, a backslash) or is a symlink is a
    Fault, even in a member that would be skipped: a zip like that is not one the lab made."""
    os.makedirs(dest_dir, exist_ok=True)
    root = os.path.realpath(dest_dir)
    written = []
    total = 0
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise Fault("artifacts file is not a readable zip")
    with zf:
        infos = zf.infolist()
        for n, info in enumerate(infos):
            if _bad_name(info.filename):
                raise Fault("zip member %d has an unsafe name" % n)
            if stat.S_ISLNK(info.external_attr >> 16):
                raise Fault("zip member %d is a symlink" % n)
        for info in infos:
            if not _wanted(info.filename):
                continue
            target = os.path.realpath(os.path.join(dest_dir, *info.filename.split("/")))
            if os.path.commonpath([root, target]) != root:
                raise Fault("zip member would leave the folder: " + info.filename)
            # Read only what the cap still allows: a header can lie about the size.
            with zf.open(info) as src:
                data = src.read(max_bytes - total + 1)
            total += len(data)
            if total > max_bytes:
                raise Fault("record files are over the size cap of %d bytes" % max_bytes)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(data)
            written.append(info.filename)
    return sorted(written)


def verify_sums(dest_dir):
    """Check each SHA256SUMS line whose file is in dest_dir. Returns how many it checked.

    A mismatch is a Fault. No SHA256SUMS, or a line for a file that is not in the extract, is
    skipped (Ruling 25): the artifact's sums also list drop files that are not in it. Lines are
    `<sha256>  <path>`, as sha256sums() in lab/seed/dmz-acquire/bin/drop.py writes them."""
    sums = os.path.join(dest_dir, "SHA256SUMS")
    if not os.path.isfile(sums):
        return 0
    checked = 0
    with open(sums, encoding="utf-8") as f:
        for n, line in enumerate(f.read().splitlines(), 1):
            if not line:
                continue
            m = _SUMS_LINE.fullmatch(line)
            if not m or _bad_name(m.group(2)):
                raise Fault("SHA256SUMS line %d is malformed" % n)
            path = os.path.join(dest_dir, *m.group(2).split("/"))
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as g:
                digest = hashlib.sha256(g.read()).hexdigest()
            if digest != m.group(1):
                raise Fault("checksum mismatch: " + m.group(2))
            checked += 1
    return checked


# --- Planning the reads ------------------------------------------------------------------------

STAGES = ("base", "projects", "detail", "activity", "records", "artifacts")

# The play writes these to meta.json as `limits`. One that is missing falls back to the spec's value.
LIMIT_DEFAULTS = {
    "snap_mr_limit": 30, "snap_pipeline_limit": 10, "snap_jobs_limit": 100,
    "snap_log_head": 1500, "snap_log_tail": 1500, "snap_records_max_age_h": 26,
}
PAGE = 100                      # every list read asks for this many, and a full page is a Fault
NIGHTLY = "acquire (nightly)"   # the schedule whose last pipeline gave the records
# The lists that ask for fewer than a page, or (jobs) take the newest N on purpose (Ruling 23).
_LIMITED = {"mrs.json": "snap_mr_limit", "pipelines.json": "snap_pipeline_limit",
            "jobs.json": "snap_jobs_limit"}
# Reads where GitLab may answer 403 or 404 (GitLab CE has no approvals, for one).
_MISSING_OK = re.compile(
    r"(?:p/[^/]+/(?:approvals|approval-rules|job-token-groups-allowlist)\.json"
    r"|p/[^/]+/mr-\d+-approvals\.json|p/[^/]+/artifacts-\d+\.zip)")
_LOG_SAVE = re.compile(r"p/[^/]+/log-\d+\.txt")
_ZIP_SAVE = re.compile(r"p/[^/]+/artifacts-\d+\.zip")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_FILE_BYTES = 50_000_000
MAX_TOTAL_BYTES = 40_000_000
MAX_PATH = 200


def _read_json(path, label):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        raise Fault("cannot read " + label)
    except ValueError:
        raise Fault(label + " is not JSON")


def _parse_time(text, what):
    if not isinstance(text, str):
        raise Fault(what + " is not a time")
    try:
        t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Fault(what + " is not a time")
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def load_meta(work):
    """meta.json, checked. `limits` is filled in with the defaults for any limit the play left out."""
    meta = _read_json(os.path.join(work, "meta.json"), "meta.json")
    hosts = meta.get("hosts") if isinstance(meta, dict) else None
    if not isinstance(hosts, dict) or not hosts:
        raise Fault("meta.json has no hosts")
    for name, h in hosts.items():
        if not isinstance(h, dict):
            raise Fault("meta.json: host %s is not a map" % name)
        for key in ("url", "group", "expected"):
            if key not in h:
                raise Fault("meta.json: host %s has no %s" % (name, key))
        parts = urllib.parse.urlsplit(str(h["url"]))
        # A token must never ride in a clone URL, so a URL with user info is refused outright.
        if "@" in parts.netloc or not parts.scheme or not parts.hostname:
            raise Fault("meta.json: the url of host %s is not a plain URL" % name)
        if not isinstance(h["expected"], list) or not all(isinstance(x, str) for x in h["expected"]):
            raise Fault("meta.json: expected of host %s is not a list of names" % name)
    limits = dict(LIMIT_DEFAULTS)
    limits.update(meta.get("limits") or {})
    for key, val in limits.items():
        if not _is_int(val) or val < 0:
            raise Fault("meta.json: limit %s is not a number" % key)
    meta["limits"] = limits
    left = meta.get("left_out")
    if not isinstance(left, dict) or not all(_is_int(left.get(k)) for k in ("deploy_keys", "webhooks")):
        raise Fault("meta.json: left_out needs deploy_keys and webhooks counts")
    _parse_time(meta.get("started_at"), "meta.json started_at")
    return meta


def _host(meta, host):
    if host not in meta["hosts"]:
        raise Fault("unknown host: " + str(host))
    return meta["hosts"][host]


def _meta_for(save):
    """(kind, sensitive) for any save, including the two that have no pick kind."""
    if _LOG_SAVE.fullmatch(save):
        return "log (text)", False
    if _ZIP_SAVE.fullmatch(save):
        return "zip (binary)", False
    return _entry(save)


def _saved_status(work, host, save):
    """The HTTP status saved beside an answer."""
    kind, sensitive = _meta_for(save)
    path = os.path.join(work, "tmp", "picked" if sensitive else "raw", host, *save.split("/"))
    try:
        with open(path + ".status", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        raise Fault("no answer saved for " + save)


def _answer(work, host, save):
    """(status, picked data) of one saved answer. Everything goes through pick again, so a field that
    is not on the allow-list is dropped even if an earlier step let it through. A status other than
    200 is a Fault, unless the read may be missing: then the data is None (or, for approvals, the
    "not available" note)."""
    kind, sensitive = _entry(save)
    status = _saved_status(work, host, save)
    if status != 200:
        if _MISSING_OK.fullmatch(save):
            return status, (pick(kind, None, status) if kind == "approvals" else None)
        raise Fault("%s was answered with status %d" % (save, status))
    path = os.path.join(work, "tmp", "picked" if sensitive else "raw", host, *save.split("/"))
    return 200, pick(kind, _read_json(path, save), 200)


def _check_pages(work, host, meta):
    """A list that came back full may have more behind it. Every list read asks for a page of 100,
    and a full page is a Fault. The three limited lists stop at their limit on purpose, so only
    more than the limit is wrong. A sensitive answer found in tmp/raw is a Fault too."""
    for store in ("raw", "picked"):
        base = os.path.join(work, "tmp", store, host)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames.sort()
            for fn in sorted(filenames):
                if not fn.endswith(".json"):
                    continue
                path = os.path.join(dirpath, fn)
                save = os.path.relpath(path, base).replace(os.sep, "/")
                kind, sensitive = _entry(save)
                if store == "raw" and sensitive:
                    raise Fault("a sensitive answer was saved in tmp/raw: " + save)
                data = _read_json(path, save)
                if not isinstance(data, list):
                    continue
                limit = meta["limits"].get(_LIMITED.get(save.rsplit("/", 1)[-1]))
                if limit is not None:
                    if len(data) > limit:
                        raise Fault("%s holds %d items, more than its limit of %d" % (save, len(data), limit))
                elif len(data) >= PAGE:
                    raise Fault("%s came back full (%d items), so more may be missing" % (save, len(data)))


def _projects(work, host, h):
    """[(id, name)] by id, from projects.json. It must be exactly the expected projects."""
    items = _answer(work, host, "projects.json")[1]
    got = {}
    for it in items:
        name, pid = it.get("path"), it.get("id")
        if not isinstance(name, str) or not _NAME.fullmatch(name) or not _is_int(pid):
            raise Fault("projects.json holds a project with no usable name or id")
        got[name] = pid
    extra = sorted(set(got) - set(h["expected"]))
    missing = sorted(set(h["expected"]) - set(got))
    if extra or missing:
        raise Fault("projects on %s differ from the expected list. Extra: %s. Missing: %s" % (
            host, ", ".join(extra) or "none", ", ".join(missing) or "none"))
    return sorted((pid, name) for name, pid in got.items())


def _ids(items, key, what):
    out = []
    for it in items:
        if not _is_int(it.get(key)):
            raise Fault("%s has an item with no %s" % (what, key))
        out.append(it[key])
    return out


def _item(save, path):
    kind, sensitive = _meta_for(save)
    return {"save": save, "path": path, "sensitive": sensitive,
            "missing_ok": bool(_MISSING_OK.fullmatch(save)), "kind": kind}


def _log_jobs(jobs):
    """One job per name: the newest success, else the newest failure. Newest means the highest id."""
    best = {}
    for j in jobs:
        name, st, jid = j.get("name"), j.get("status"), j.get("id")
        if not isinstance(name, str) or not _is_int(jid) or st not in ("success", "failed"):
            continue
        slot = best.setdefault(name, {})
        if st not in slot or jid > slot[st]["id"]:
            slot[st] = j
    return [best[n].get("success") or best[n]["failed"] for n in sorted(best)]


def _default_branch(work, host, name):
    branch = _answer(work, host, "p/%s/project.json" % name)[1].get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise Fault("project %s has no default branch" % name)
    return branch


def _age_hours(meta, finished_at):
    started = _parse_time(meta["started_at"], "meta.json started_at")
    return (started - _parse_time(finished_at, "the nightly's finished_at")).total_seconds() / 3600


def _nightly_pipeline(work, host, meta):
    """The nightly pipeline's answer, once it is known to have succeeded and to be fresh enough.
    The age counts from meta.json's started_at, not the clock, so a re-render gives the same answer."""
    pipe = _answer(work, host, "p/acquire/nightly-pipeline.json")[1]
    if pipe.get("status") != "success":
        raise Fault("the newest nightly pipeline (%s) did not succeed: %s. Look at it; do not run another"
                    % (pipe.get("id"), pipe.get("status")))
    age = _age_hours(meta, pipe.get("finished_at"))
    if age > meta["limits"]["snap_records_max_age_h"]:
        raise Fault("the newest nightly pipeline (%s) finished %.1f hours before the run; the limit is %d"
                    % (pipe.get("id"), age, meta["limits"]["snap_records_max_age_h"]))
    return pipe, round(age, 2)


def reads(work, host, stage):
    """The reads to make for one stage, as [{save, path, sensitive, missing_ok, kind}]. It plans from
    the answers saved by the stages before it, in tmp/raw and tmp/picked."""
    if stage not in STAGES:
        raise Fault("unknown stage: " + str(stage))
    meta = load_meta(work)
    h = _host(meta, host)
    lim = meta["limits"]
    _check_pages(work, host, meta)
    out = []

    def add(save, path):
        out.append(_item(save, path))

    if stage == "base":
        g_ = urllib.parse.quote(h["group"], safe="")
        add("version.json", "version")
        add("projects.json", "projects?per_page=100&simple=true&order_by=id&sort=asc")
        add("runners.json", "runners/all?per_page=100")
        add("users.json", "users?per_page=100&order_by=id&sort=asc")
        add("tokens.json", "personal_access_tokens?per_page=100")
        add("instance-variables.json", "admin/ci/variables?per_page=100")
        add("group.json", "groups/%s?with_projects=false" % g_)
        add("group-members.json", "groups/%s/members?per_page=100" % g_)
        add("group-variables.json", "groups/%s/variables?per_page=100" % g_)
        add("group-access-tokens.json", "groups/%s/access_tokens?per_page=100" % g_)
        return out

    projects = _projects(work, host, h)
    if stage == "projects":
        for pid, name in projects:
            p, api = "p/%s/" % name, "projects/%d" % pid
            add(p + "project.json", api)
            add(p + "protected-branches.json", api + "/protected_branches?per_page=100")
            add(p + "protected-tags.json", api + "/protected_tags?per_page=100")
            add(p + "approvals.json", api + "/approvals")
            add(p + "approval-rules.json", api + "/approval_rules?per_page=100")
            add(p + "variables.json", api + "/variables?per_page=100")
            add(p + "schedules.json", api + "/pipeline_schedules?per_page=100")
            add(p + "members.json", api + "/members?per_page=100")
            add(p + "access-tokens.json", api + "/access_tokens?per_page=100")
            add(p + "job-token-scope.json", api + "/job_token_scope")
            add(p + "job-token-allowlist.json", api + "/job_token_scope/allowlist?per_page=100")
            add(p + "job-token-groups-allowlist.json", api + "/job_token_scope/groups_allowlist?per_page=100")
            add(p + "environments.json", api + "/environments?per_page=100")
    elif stage == "detail":
        for rid in _ids(_answer(work, host, "runners.json")[1], "id", "runners.json"):
            add("runner-%d.json" % rid, "runners/%d" % rid)
        for pid, name in projects:
            p, api = "p/%s/" % name, "projects/%d" % pid
            branch = urllib.parse.quote(_default_branch(work, host, name), safe="")
            add(p + "branch-head.json", api + "/repository/branches/" + branch)
            for sid in _ids(_answer(work, host, p + "schedules.json")[1], "id", p + "schedules.json"):
                add(p + "schedule-%d.json" % sid, api + "/pipeline_schedules/%d" % sid)
            add(p + "mrs.json", api + "/merge_requests?state=merged&order_by=merged_at&sort=desc"
                "&per_page=%d" % lim["snap_mr_limit"])
            add(p + "pipelines.json", api + "/pipelines?order_by=id&sort=desc&per_page=%d"
                % lim["snap_pipeline_limit"])
            add(p + "jobs.json", api + "/jobs?scope%%5B%%5D=success&scope%%5B%%5D=failed&per_page=%d"
                % lim["snap_jobs_limit"])
    elif stage == "activity":
        for pid, name in projects:
            p, api = "p/%s/" % name, "projects/%d" % pid
            for iid in _ids(_answer(work, host, p + "mrs.json")[1], "iid", p + "mrs.json"):
                add(p + "mr-%d-notes.json" % iid,
                    api + "/merge_requests/%d/notes?order_by=created_at&sort=asc&per_page=100" % iid)
                add(p + "mr-%d-approvals.json" % iid, api + "/merge_requests/%d/approvals" % iid)
            for plid in _ids(_answer(work, host, p + "pipelines.json")[1], "id", p + "pipelines.json"):
                add(p + "pipeline-%d-jobs.json" % plid, api + "/pipelines/%d/jobs?per_page=100" % plid)
                add(p + "pipeline-%d-bridges.json" % plid, api + "/pipelines/%d/bridges?per_page=100" % plid)
            for job in _log_jobs(_answer(work, host, p + "jobs.json")[1]):
                add(p + "log-%d.txt" % job["id"], api + "/jobs/%d/trace" % job["id"])
    else:
        # records and artifacts exist only for the acquire project.
        acq = [(pid, name) for pid, name in projects if name == "acquire"]
        if not acq:
            return out
        pid, name = acq[0]
        p, api = "p/acquire/", "projects/%d" % pid
        if stage == "records":
            plid = _nightly_pipeline_id(work, host, name)
            add(p + "nightly-pipeline.json", api + "/pipelines/%d" % plid)
            add(p + "nightly-jobs.json", api + "/pipelines/%d/jobs?per_page=100" % plid)
        else:
            _nightly_pipeline(work, host, meta)
            jobs = _answer(work, host, p + "nightly-jobs.json")[1]
            for job in jobs:
                if isinstance(job.get("name"), str) and job["name"].startswith("acquire-"):
                    if not _is_int(job.get("id")):
                        raise Fault("nightly-jobs.json has a job with no id")
                    add(p + "artifacts-%d.zip" % job["id"], api + "/jobs/%d/artifacts" % job["id"])
    return out


def _nightly_pipeline_id(work, host, name):
    """The pipeline the "acquire (nightly)" schedule ran last, from the schedules read in `detail`."""
    p = "p/%s/" % name
    found = [s for s in _answer(work, host, p + "schedules.json")[1] if s.get("description") == NIGHTLY]
    if not found:
        raise Fault("the schedule '%s' is missing on %s" % (NIGHTLY, host))
    sid = min(_ids(found, "id", p + "schedules.json"))
    detail = _answer(work, host, p + "schedule-%d.json" % sid)[1]
    plid = (detail.get("last_pipeline") or {}).get("id")
    if not _is_int(plid):
        raise Fault("the schedule '%s' has not run a pipeline" % NIGHTLY)
    return plid


def plan_git(work, host):
    """The clones to make, as [{project, url, default_branch}]. The URL never holds user info."""
    meta = load_meta(work)
    h = _host(meta, host)
    out = []
    for _, name in _projects(work, host, h):
        url = "%s/%s/%s.git" % (h["url"].rstrip("/"), h["group"], name)
        if "@" in url:
            raise Fault("a clone URL must not hold user info")
        out.append({"project": name, "url": url, "default_branch": _default_branch(work, host, name)})
    return out


# --- Rendering ---------------------------------------------------------------------------------

_FILE_HEADER = "# %s. Made by lab/playbooks/gitlab_snapshot.yml (PC-F1-S1, #186). Do not edit.\n"
_dumper = None
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} \
    | {"LPT%d" % i for i in range(1, 10)}
_WIN_BAD = re.compile(r'[<>:"|?*\\\x00-\x1f]')
_MR_INDEX = ("iid", "title", "state", "merged_at", "merged_by", "author", "source_branch",
             "target_branch", "web_url")

# Which repo files built each project (the README's map, Task 5 of the plan). `check` proves each
# path exists. A project that is not in this map is a Fault, the same as an unexpected project.
HOST_FILES = ["lab/playbooks/gitlab.yml", "lab/inventory/group_vars/gitlab_servers.yml"]
BUILT_BY = {
    "vet-git01/catalog": ["catalog/", "lab/seed/catalog/", "lab/playbooks/gitlab_seed.yml"],
    "vet-git01/manifests": ["lab/seed/manifests/", "lab/playbooks/gitlab_seed.yml"],
    "vet-git01/bundles": ["lab/playbooks/intake_job.yml", "lab/playbooks/vetting_job.yml",
                          "lab/playbooks/release_job.yml"],
    "vet-git01/intake": ["lab/seed/intake/", "lab/playbooks/gitlab_seed.yml",
                         "lab/playbooks/intake_job.yml"],
    "vet-git01/vetting": ["lab/seed/vetting/", "lab/playbooks/gitlab_seed.yml",
                          "lab/playbooks/vetting_job.yml"],
    "vet-git01/promotions": ["lab/playbooks/promotion_job.yml"],
    "vet-git01/release": ["lab/seed/release/", "lab/playbooks/gitlab_seed.yml",
                          "lab/playbooks/release_job.yml", "lab/playbooks/bundle_job.yml",
                          "lab/playbooks/media_job.yml"],
    "dmz-git01/catalog": ["catalog/", "lab/seed/dmz-catalog/", "lab/playbooks/gitlab_seed.yml"],
    "dmz-git01/acquire": ["lab/seed/dmz-acquire/", "lab/playbooks/gitlab_seed.yml",
                          "lab/playbooks/acquire_runner.yml", "lab/playbooks/acquire_pull_secret.yml",
                          "lab/playbooks/intake_credential.yml"],
}


def _yaml():
    try:
        import yaml
    except ImportError:
        raise Fault("PyYAML is needed for this command")
    return yaml


def _yaml_text(what, data):
    """Sorted YAML under a static header. Text with a newline in it uses block style, and no value
    is written as an anchor or alias, so a shared list never makes a diff."""
    global _dumper
    yaml = _yaml()
    if _dumper is None:
        class Dumper(yaml.SafeDumper):
            def ignore_aliases(self, data):
                return True

        def text(dumper, value):
            return dumper.represent_scalar("tag:yaml.org,2002:str", value,
                                           style="|" if "\n" in value else None)
        Dumper.add_representer(str, text)
        _dumper = Dumper
    body = yaml.dump(data, Dumper=_dumper, sort_keys=True, default_flow_style=False,
                     allow_unicode=True, width=100)
    return _FILE_HEADER % what + body


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, str):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
    else:
        with open(path, "wb") as f:
            f.write(data)


def _put_yaml(root, rel, what, data):
    _write(os.path.join(root, *rel.split("/")), _yaml_text(what, data))


def _windows_problem(path):
    """Why a repo path can't be checked out on Windows, or None."""
    if path.startswith("/"):
        return "starts with a slash"
    for part in path.split("/"):
        if part in ("", ".", ".."):
            return "has an empty or dot part"
        if _WIN_BAD.search(part):
            return "has a character Windows cannot hold"
        if part[-1] in ". ":
            return "has a part that ends with a dot or a space"
        if part.split(".")[0].upper() in _RESERVED:
            return "uses a name Windows reserves"
    return None


def _file_stems(jobs):
    """Map each job id to a file name stem: the job name with anything outside A-Za-z0-9._- turned
    into `-`. A clash, or a stem Windows can't hold, gets `-<job id>` added."""
    stems, taken = {}, set()
    for j in sorted(jobs, key=lambda j: (j["name"], j["id"])):
        stem = re.sub(r"[^A-Za-z0-9._-]", "-", j["name"])
        if (stem.lower() in taken or stem in ("", ".", "..")
                or _windows_problem(stem + ".log") or _windows_problem(stem)):
            stem = "%s-%d" % (stem, j["id"])
        taken.add(stem.lower())
        stems[j["id"]] = stem
    return stems


def _extract_tree(tar_path, dest, prefix, label, commit):
    """Write the files of a `git archive` tar under dest, byte for byte. A link, a special file, a
    name Windows can't hold, a path over the limit (counted with `prefix`, the path from the repo
    root to dest) or an empty folder (that is how a submodule looks in an archive) is a Fault."""
    try:
        tf = tarfile.open(tar_path)
        members = tf.getmembers()
    except (tarfile.TarError, OSError):
        raise Fault("%s: the archive is not a readable tar" % label)
    with tf:
        stamp = tf.pax_headers.get("comment")
        # `git archive` stamps its tar with the commit. With no stamp, nothing ties the tree to the
        # bundle, so a missing stamp is as wrong as a different one.
        if stamp != commit:
            raise Fault("%s: the archive does not carry the default branch's commit" % label)
        os.makedirs(dest, exist_ok=True)
        dirs, parents, files = set(), set(), []
        for m in members:
            name = m.name[2:] if m.name.startswith("./") else m.name
            if name in (".", ""):
                continue
            name = name.rstrip("/")
            if not (m.isreg() or m.isdir()):
                raise Fault("%s: %s is a link or a special file" % (label, name))
            why = _windows_problem(name)
            if why:
                raise Fault("%s: the path %s %s" % (label, name, why))
            if len(prefix) + len(name) > MAX_PATH:
                raise Fault("%s: the path %s is over %d characters from the repo root"
                            % (label, name, MAX_PATH))
            if "/" in name:
                parents.add(name.rsplit("/", 1)[0])
            if m.isdir():
                dirs.add(name)
            else:
                if m.size > MAX_FILE_BYTES:
                    raise Fault("%s: the file %s is over %d bytes" % (label, name, MAX_FILE_BYTES))
                files.append((name, m))
        for d in sorted(dirs - parents):
            raise Fault("%s: the folder %s is empty (a submodule?)" % (label, d))
        for d in sorted(dirs):
            os.makedirs(os.path.join(dest, *d.split("/")), exist_ok=True)
        for name, m in files:
            target = os.path.join(dest, *name.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with tf.extractfile(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if m.mode & 0o111:
                os.chmod(target, 0o755)


def _git_files(work, host, name):
    base = os.path.join(work, "tmp", "git", host, name)
    texts = {}
    for ext in ("refs.txt", "head.txt"):
        try:
            with open(base + "." + ext, encoding="utf-8") as f:
                texts[ext] = f.read()
        except OSError:
            raise Fault("no %s saved for %s/%s" % (ext, host, name))
    for ext in ("tar", "bundle"):
        if not os.path.isfile(base + "." + ext):
            raise Fault("no %s saved for %s/%s" % (ext, host, name))
    return base, texts


def _parse_refs(texts, label):
    branches, tags = {}, {}
    for line in texts["refs.txt"].splitlines():
        if not line.strip():
            continue
        ref, tab, sha = line.partition("\t")
        if not tab or not _SHA.fullmatch(sha):
            raise Fault("%s: a refs line is malformed" % label)
        if ref.startswith("refs/heads/"):
            branches[ref[len("refs/heads/"):]] = sha
        elif ref.startswith("refs/tags/"):
            tags[ref[len("refs/tags/"):]] = sha
        else:
            raise Fault("%s: a ref is neither a branch nor a tag" % label)
    head = texts["head.txt"].strip()
    if not head.startswith("refs/heads/") or head[len("refs/heads/"):] not in branches:
        raise Fault("%s: HEAD does not name a branch in refs.txt" % label)
    return head[len("refs/heads/"):], branches, tags


def _make_log(raw, head, tail):
    """(text, lines in the log, lines kept, how many things were redacted). Redact first, then cut,
    so the cut can never split a private key block in half."""
    text, redactions = redact(clean_trace(raw))
    text, total, kept = cut(text, head, tail)
    return text, total, kept, redactions


def _maybe(work, host, save):
    status, data = _answer(work, host, save)
    return data if data is not None else {"status": status, "note": "not available in this GitLab"}


def _render_project(work, meta, host, name, gl, date):
    p = "p/%s/" % name
    root = os.path.join(gl, host, name)
    lim = meta["limits"]
    label = "%s/%s" % (host, name)

    def ans(save):
        return _answer(work, host, p + save)[1]

    # The git side. The API's answer for the default branch must match the clone, or a commit
    # landed during the run.
    base, texts = _git_files(work, host, name)
    default, branches, tags = _parse_refs(texts, label)
    head = ans("branch-head.json")
    if head.get("name") != default or (head.get("commit") or {}).get("id") != branches[default]:
        raise Fault("%s: the default branch moved during the run. Run the snapshot again" % label)
    prefix = "snapshots/%s/gitlab/%s/%s/tree/" % (date, host, name)
    _extract_tree(base + ".tar", os.path.join(root, "tree"), prefix, label, branches[default])
    os.makedirs(root, exist_ok=True)
    shutil.copyfile(base + ".bundle", os.path.join(root, name + ".bundle"))
    _put_yaml(root, "refs.yaml", "Every branch and tag of this project, with its commit",
              {"default_branch": default, "branches": branches, "tags": tags})

    # Settings.
    schedules = []
    for sid in _ids(ans("schedules.json"), "id", p + "schedules.json"):
        detail = ans("schedule-%d.json" % sid)
        detail.pop("last_pipeline", None)       # planning only, and it changes with every run
        schedules.append(detail)
    schedules.sort(key=_sort_key(["description", "id"]))
    _put_yaml(root, "settings.yaml", "Settings of this project, with no secret values", {
        "project": ans("project.json"),
        "protected_branches": ans("protected-branches.json"),
        "protected_tags": ans("protected-tags.json"),
        "approvals": ans("approvals.json"),
        "approval_rules": ans("approval-rules.json"),
        "variables": ans("variables.json"),
        "schedules": schedules,
        "members": ans("members.json"),
        "access_tokens": ans("access-tokens.json"),
        "job_token": {"scope": ans("job-token-scope.json"), "allowlist": ans("job-token-allowlist.json"),
                      "groups_allowlist": _maybe(work, host, p + "job-token-groups-allowlist.json")},
        "environments": ans("environments.json"),
    })

    # Merge requests.
    mrs = ans("mrs.json")
    index = []
    for iid, mr in zip(_ids(mrs, "iid", p + "mrs.json"), mrs):
        _put_yaml(root, "merge-requests/mr-%d.yaml" % iid, "One merged merge request, its notes and approvals",
                  {"merge_request": mr, "notes": ans("mr-%d-notes.json" % iid),
                   "approvals": _maybe(work, host, p + "mr-%d-approvals.json" % iid)})
        index.append({k: mr[k] for k in _MR_INDEX if k in mr})
    _put_yaml(root, "merge-requests/index.yaml", "The merge requests kept for this project, newest first",
              {"merge_requests": index})

    # Pipelines.
    pipelines = []
    for plid, pl in zip(_ids(ans("pipelines.json"), "id", p + "pipelines.json"), ans("pipelines.json")):
        entry = dict(pl)
        entry["jobs"] = ans("pipeline-%d-jobs.json" % plid)
        entry["bridges"] = ans("pipeline-%d-bridges.json" % plid)
        pipelines.append(entry)
    _put_yaml(root, "pipelines.yaml", "The newest pipelines of this project, with their jobs and bridges",
              {"pipelines": pipelines})

    # Job logs.
    jobs = _log_jobs(ans("jobs.json"))
    stems = _file_stems(jobs)
    logs = []
    for job in jobs:
        save = "%slog-%d.txt" % (p, job["id"])
        path = os.path.join(work, "tmp", "raw", host, *save.split("/"))
        if _saved_status(work, host, save) != 200:
            raise Fault("the log of job %d was not saved" % job["id"])
        with open(path, "rb") as f:
            text, total, kept, redactions = _make_log(f.read(), lim["snap_log_head"], lim["snap_log_tail"])
        fname = stems[job["id"]] + ".log"
        _write(os.path.join(root, "job-logs", fname), text)
        logs.append({"file": fname, "job_id": job["id"], "job_name": job["name"], "status": job["status"],
                     "lines_total": total, "lines_kept": kept, "redactions": redactions})
    _put_yaml(root, "job-logs/index.yaml", "Which job each log came from, how it was cut and redacted",
              {"cut": {"head": lim["snap_log_head"], "tail": lim["snap_log_tail"]}, "logs": logs})

    if name == "acquire":
        return _render_records(work, meta, host, root)
    return None


def _render_records(work, meta, host, root):
    pipe, age = _nightly_pipeline(work, host, meta)
    jobs = _answer(work, host, "p/acquire/nightly-jobs.json")[1]
    acquire = [j for j in jobs if isinstance(j.get("name"), str) and j["name"].startswith("acquire-")]
    _ids(jobs, "id", "nightly-jobs.json")
    stems = _file_stems(acquire)
    entries = []
    for job in jobs:
        entry = dict(job)
        if job["id"] in {a["id"] for a in acquire}:
            save = "p/acquire/artifacts-%d.zip" % job["id"]
            status = _saved_status(work, host, save)
            if status == 200:
                dest = os.path.join(root, "records", stems[job["id"]])
                zip_path = os.path.join(work, "tmp", "raw", host, *save.split("/"))
                entry["record_files"] = extract_records(zip_path, dest)
                entry["sums_checked"] = verify_sums(dest)
            else:
                entry["artifacts"] = "none (status %d)" % status
        entries.append(entry)
    _put_yaml(root, "records/source.yaml", "The nightly pipeline the acquisition records came from",
              {"schedule": NIGHTLY, "pipeline": pipe, "age_hours": age, "jobs": entries})
    return {"pipeline": pipe.get("id"), "finished_at": pipe.get("finished_at"), "age_hours": age}


def _render_host(work, meta, host, gl, date):
    h = meta["hosts"][host]
    projects = _projects(work, host, h)
    root = os.path.join(gl, host)
    ans = lambda save: _answer(work, host, save)[1]  # noqa: E731
    runners = []
    for rid in _ids(ans("runners.json"), "id", "runners.json"):
        runners.append(ans("runner-%d.json" % rid))
    runners.sort(key=_sort_key(KINDS["runner"]["sort"]))
    version = ans("version.json")
    _put_yaml(root, "instance.yaml", "The GitLab version, instance variables, users and tokens, no values", {
        "version": version, "instance_variables": ans("instance-variables.json"),
        "users": ans("users.json"), "tokens": ans("tokens.json")})
    _put_yaml(root, "group.yaml", "The group, its members, variables and access tokens, no values", {
        "group": ans("group.json"), "members": ans("group-members.json"),
        "variables": ans("group-variables.json"), "access_tokens": ans("group-access-tokens.json")})
    _put_yaml(root, "runners.yaml", "The runners, as they are set up", {"runners": runners})
    records = None
    for _, name in projects:
        got = _render_project(work, meta, host, name, gl, date)
        records = got or records
    return {"url": h["url"], "group": h["group"], "version": version.get("version"),
            "revision": version.get("revision"), "projects": [n for _, n in projects]}, records


def _readme(meta, date, plan):
    lim, left = meta["limits"], meta["left_out"]
    n = sum(len(v) for v in plan.values())
    out = [
        "# GitLab snapshot, %s" % date, "",
        "## What this is", "",
        "A readable copy of both lab GitLabs, %s. It holds all %d projects: their files, their full"
        % (" and ".join(sorted(plan)), n),
        "history, their settings and examples of their activity. Read it to see what the lab really held,",
        "not only the Ansible that built it.", "",
        "No person typed these files. A read-only playbook made them from the GitLab APIs. Each kept field",
        "is on a named list, so a field GitLab adds later is left out, not copied. No secret value is in",
        "here, and a scan checked that before the files left the PXE VM.", "",
        "## How it was made", "",
        "On the PXE VM, from the lab copy:", "",
        "    lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml", "",
        "The playbook only sends GET requests and runs `git clone`. The helper `lab/playbooks/files/"
        "gitlab_snapshot.py`",
        "turns the answers into these files. Then `lab/tools/secret_scan/scan.sh` scans them.", "",
        "## What each file is", "",
        "- `SHA256SUMS`: a checksum of every file below, so a copy can be checked with `sha256sum -c`.",
        "- `snapshot.yaml`: when it was made, the GitLab versions, the limits and the records used.",
        "- `<host>/instance.yaml`: the GitLab version, instance variable names, users and the token list.",
        "- `<host>/group.yaml`: the group, its members, variable names and access tokens.",
        "- `<host>/runners.yaml`: each runner, with its tags, flags and projects.",
        "- `<host>/<project>/tree/`: the default branch, as plain files.",
        "- `<host>/<project>/<project>.bundle`: every branch and tag, with full history.",
        "- `<host>/<project>/refs.yaml`: each branch and tag, and its commit.",
        "- `<host>/<project>/settings.yaml`: settings, protection, variable names, schedules, members and more.",
        "- `<host>/<project>/merge-requests/`: the newest merged merge requests, each with notes and approvals.",
        "- `<host>/<project>/pipelines.yaml`: the newest pipelines, with their jobs.",
        "- `<host>/<project>/job-logs/`: one cut and redacted log for each job name.",
        "- `dmz-git01/acquire/records/`: the files the newest nightly acquisition wrote, exactly as it wrote them.",
        "",
        "Variables and tokens show names and flags only, never a value.", "",
        "## What was left out, and why", "",
        "- Values of any CI/CD variable, token, password or key. They are secrets.",
        "- Application settings and webhooks. Both can hold secrets, and neither shapes the design.",
        "- Deploy keys, issues, wikis, the container and package registries, and audit events. The lab",
        "  does not use them for the design.",
        "- Job artifacts, except the acquisition records. They are large.",
        "- So the vetting job's full SBOMs and vulnerability scans are not here. Phase 1 makes these",
        "  files for each image and RPM, as job artifacts that GitLab keeps for 30 days. The reviewer",
        "  pages that show their results are on the `vetting` branch of `vet-git01/bundles`. Clone",
        "  `bundles.bundle` to read them. A fuller way to present the results is Phase 2 work. See",
        "  `docs/03-as-built/04-vetting-recheck.md`.",
        "- Anything that would start a pipeline. The snapshot only reads what exists.",
        "- Counted when the run was planned: %d deploy keys and %d webhooks."
        % (left["deploy_keys"], left["webhooks"]), "",
        "## Which repo files built each project", "",
    ]
    for host in sorted(plan):
        out.append("- %s, every project: %s" % (host, ", ".join(
            "`%s`" % f for f in HOST_FILES + ["lab/inventory/host_vars/%s.yml" % host])))
        for name in plan[host]:
            files = BUILT_BY.get("%s/%s" % (host, name))
            if files is None:
                raise Fault("no BUILT_BY entry for %s/%s" % (host, name))
            out.append("- %s/%s: %s" % (host, name, ", ".join("`%s`" % f for f in files)))
    out += [
        "", "## The limits used", "",
        "- `snap_mr_limit` = %d: the newest merged merge requests kept for each project." % lim["snap_mr_limit"],
        "- `snap_pipeline_limit` = %d: the newest pipelines kept for each project." % lim["snap_pipeline_limit"],
        "- `snap_jobs_limit` = %d: the newest finished jobs read for each project. A job name with no run"
        % lim["snap_jobs_limit"],
        "  in the newest %d jobs has no log." % lim["snap_jobs_limit"],
        "- Each log keeps its first %d and last %d lines, with a marker line between."
        % (lim["snap_log_head"], lim["snap_log_tail"]),
        "  `job-logs/index.yaml` gives the cut and the number of things redacted for each log.",
        "- The acquisition records come from a nightly that finished at most %d hours before the run."
        % lim["snap_records_max_age_h"],
        "- Every other list was read as one page of %d. A full page stops the run." % PAGE,
        "- No path is over %d characters from the repo root. On Windows, run `git config core.longpaths true`"
        % MAX_PATH,
        "  before you check this folder out.", "",
    ]
    return "\n".join(out)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _walk(root):
    """(files, symlinks) under root, as sorted paths relative to it, with `/` between parts."""
    files, links = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for d in list(dirnames):
            if os.path.islink(os.path.join(dirpath, d)):
                links.append(os.path.relpath(os.path.join(dirpath, d), root).replace(os.sep, "/"))
                dirnames.remove(d)
        for fn in filenames:
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            (links if os.path.islink(path) else files).append(rel)
    return sorted(files), sorted(links)


def _sums_text(gl):
    files, _ = _walk(gl)
    return "".join("%s  %s\n" % (_sha256_file(os.path.join(gl, *rel.split("/"))), rel)
                   for rel in files if rel != "SHA256SUMS")


def render(work, date):
    """Write out/snapshots/<date>/gitlab under the work folder. A run starts with that folder empty."""
    if not isinstance(date, str) or not _DATE.fullmatch(date):
        raise Fault("the date must look like 2026-11-30")
    meta = load_meta(work)
    gl = os.path.join(work, "out", "snapshots", date, "gitlab")
    shutil.rmtree(gl, ignore_errors=True)
    os.makedirs(gl)
    plan, hosts, records = {}, {}, {}
    for host in sorted(meta["hosts"]):
        _check_pages(work, host, meta)
        hosts[host], rec = _render_host(work, meta, host, gl, date)
        plan[host] = hosts[host]["projects"]
        if rec:
            records[host] = rec
    snap = {"date": date, "started_at": meta["started_at"], "hosts": hosts, "limits": meta["limits"],
            "left_out": meta["left_out"]}
    if records:
        snap["records"] = records
    _put_yaml(gl, "snapshot.yaml", "When this snapshot was made, the GitLab versions and the limits used", snap)
    _write(os.path.join(gl, "README.md"), _readme(meta, date, plan))
    _write(os.path.join(gl, "SHA256SUMS"), _sums_text(gl))
    return len(_walk(gl)[0])


# --- Checking, people and comparing --------------------------------------------------------------

# The addresses the probe found in the lab's history (Ruling 29). Any other address makes `people`
# exit 1. The play still passes but tells the person to ask before copying, so a person can decide
# before it reaches GitHub.
PEOPLE_APPROVED = frozenset([
    "gitlab_admin_7a646f@example.com", "gitlab_admin_b66111@example.com", "noreply@anthropic.com",
    "vet-dev@vet.lab.invalid", "live-run@lab.invalid", "acquire-bot@dmz-git01",
    "catalog-import-bot@vet-git01", "project_1_bot_b90736586ffec6770285cf9b394fcf94@noreply.10.77.0.130",
    "intake-bot@vet-git01", "manifest-bot@noreply.vet-git01", "media-bot@noreply.vet-git01",
    "promotion-bot@vet-git01", "release-bot@noreply.vet-git01", "vetting-bot@vet-git01",
])


def _gitlab_dir(out):
    """(path of the gitlab folder, its date). `out` may be a work folder's out/ or the folder itself."""
    if os.path.isfile(os.path.join(out, "SHA256SUMS")):
        return out, os.path.basename(os.path.dirname(os.path.normpath(out)))
    base = os.path.join(out, "snapshots")
    dates = sorted(os.listdir(base)) if os.path.isdir(base) else []
    if len(dates) != 1 or not os.path.isdir(os.path.join(base, dates[0], "gitlab")):
        raise Fault("expected one snapshots/<date>/gitlab folder under " + os.path.basename(out))
    return os.path.join(base, dates[0], "gitlab"), dates[0]


def _bundle_refs(path):
    """The refs a bundle's header lists, as {refname: commit}, or None if it is not a bundle."""
    refs = {}
    with open(path, "rb") as f:
        if f.readline() not in (b"# v2 git bundle\n", b"# v3 git bundle\n"):
            return None
        for line in iter(f.readline, b""):
            if line == b"\n":
                break
            if line[:1] in (b"-", b"@"):         # a prerequisite or a capability, not a ref
                continue
            sha, _, ref = line.rstrip(b"\n").partition(b" ")
            refs[ref.decode("utf-8", "replace")] = sha.decode("ascii", "replace")
    refs.pop("HEAD", None)
    return refs


def _readme_paths(text):
    section = text.split("## Which repo files built each project", 1)[-1].split("\n## ", 1)[0]
    return re.findall(r"`([^`]+)`", section)


def check(work, repo_root):
    """Check the rendered folder. Prints each problem, and returns 0 if there is none, else 1."""
    meta = load_meta(work)
    gl, date = _gitlab_dir(os.path.join(work, "out"))
    problems = []
    files, links = _walk(gl)
    fileset = set(files)
    yaml = _yaml()

    for rel in links:
        problems.append("a symlink is in the snapshot: " + rel)

    # Every project has every file the layout promises.
    for rel in ("README.md", "snapshot.yaml", "SHA256SUMS"):
        if rel not in fileset:
            problems.append("missing " + rel)
    for host in sorted(meta["hosts"]):
        for rel in ("instance.yaml", "group.yaml", "runners.yaml"):
            if "%s/%s" % (host, rel) not in fileset:
                problems.append("missing %s/%s" % (host, rel))
        for name in meta["hosts"][host]["expected"]:
            top = "%s/%s/" % (host, name)
            need = [name + ".bundle", "refs.yaml", "settings.yaml", "pipelines.yaml",
                    "merge-requests/index.yaml", "job-logs/index.yaml"]
            if name == "acquire":
                need.append("records/source.yaml")
            for rel in need:
                if top + rel not in fileset:
                    problems.append("missing " + top + rel)
            if not any(f.startswith(top + "tree/") for f in files):
                problems.append("missing " + top + "tree/")

    # Size, path and name limits.
    total = 0
    for rel in files:
        size = os.path.getsize(os.path.join(gl, *rel.split("/")))
        total += size
        if size > MAX_FILE_BYTES:
            problems.append("the file %s is %d bytes, over the %d limit" % (rel, size, MAX_FILE_BYTES))
        full = "snapshots/%s/gitlab/%s" % (date, rel)
        if len(full) > MAX_PATH:
            problems.append("the path %s is over %d characters from the repo root" % (rel, MAX_PATH))
        why = _windows_problem(rel)
        if why:
            problems.append("the path %s %s" % (rel, why))
        parts = rel.split("/")
        if rel.endswith(".json") and not (len(parts) > 3 and parts[2] in ("tree", "records")):
            problems.append("a JSON file is outside tree/ and records/: " + rel)
    if total > MAX_TOTAL_BYTES:
        problems.append("the total size is %d bytes, over the %d limit" % (total, MAX_TOTAL_BYTES))

    # Every YAML file reads back, and each bundle lists the refs its refs.yaml does.
    for rel in files:
        path = os.path.join(gl, *rel.split("/"))
        ours = rel.count("/") < 2 or rel.split("/")[2] not in ("tree", "records")
        if rel.endswith(".yaml") and ours:
            try:
                with open(path, encoding="utf-8") as f:
                    yaml.safe_load(f)
            except (yaml.YAMLError, UnicodeDecodeError):
                problems.append("the YAML file does not read back: " + rel)
        elif rel.endswith(".bundle") and rel.count("/") == 2:
            refs_rel = rel.rsplit("/", 1)[0] + "/refs.yaml"
            if refs_rel not in fileset:
                continue
            with open(os.path.join(gl, *refs_rel.split("/")), encoding="utf-8") as f:
                doc = yaml.safe_load(f) or {}
            want = {"refs/heads/" + k: v for k, v in (doc.get("branches") or {}).items()}
            want.update({"refs/tags/" + k: v for k, v in (doc.get("tags") or {}).items()})
            if _bundle_refs(path) != want:
                problems.append("the bundle %s does not list the refs in its refs.yaml" % rel)

    # SHA256SUMS covers every file, and each sum is right.
    if "SHA256SUMS" in fileset:
        listed = {}
        with open(os.path.join(gl, "SHA256SUMS"), encoding="utf-8") as f:
            for line in f.read().splitlines():
                m = _SUMS_LINE.fullmatch(line)
                if not m:
                    problems.append("SHA256SUMS has a malformed line")
                    break
                listed[m.group(2)] = m.group(1)
        for rel in files:
            if rel == "SHA256SUMS":
                continue
            if rel not in listed:
                problems.append("SHA256SUMS does not list " + rel)
            elif _sha256_file(os.path.join(gl, *rel.split("/"))) != listed[rel]:
                problems.append("the checksum of %s is wrong" % rel)
        for rel in listed:
            if rel not in fileset:
                problems.append("SHA256SUMS lists a file that is not there: " + rel)

    # The README's map names only paths that exist in the repo.
    if "README.md" in fileset:
        with open(os.path.join(gl, "README.md"), encoding="utf-8") as f:
            paths = _readme_paths(f.read())
        if not paths:
            problems.append("the README names no repo files")
        for path in paths:
            if not os.path.exists(os.path.join(repo_root, *path.rstrip("/").split("/"))):
                problems.append("the README names a path that is not in the repo: " + path)

    if problems:
        print("CHECK FAILED")
        for p in problems:
            print("- " + p)
        return 1
    print("CHECK OK: %d files, %d bytes" % (len(files), total))
    return 0


def people(work):
    """Every name and email in the bundles' history and in the members and users files, as
    [{name, email, source, approved}]. An address is approved when the probe already saw it (Ruling
    29). A name from a GitLab user list has no address, so it never stops a run."""
    meta = load_meta(work)
    found = set()
    for host in sorted(meta["hosts"]):
        base = os.path.join(work, "tmp", "git", host)
        listed = sorted(fn for fn in os.listdir(base) if fn.endswith(".people.txt")) \
            if os.path.isdir(base) else []
        if not listed:
            raise Fault("no people files for " + host)
        for fn in listed:
            with open(os.path.join(base, fn), encoding="utf-8") as f:
                for line in f.read().splitlines():
                    cols = line.split("\t")
                    if not line.strip():
                        continue
                    if len(cols) != 4 or not (cols[0] and cols[2]):
                        # Skipping it would leave its address unchecked.
                        raise Fault("a people file for %s has a line that is not four columns" % host)
                    found.add(("git", cols[0], cols[1]))
                    found.add(("git", cols[2], cols[3]))
    gl, _ = _gitlab_dir(os.path.join(work, "out"))
    yaml = _yaml()
    for host, h in sorted(meta["hosts"].items()):
        wanted = [("instance.yaml", "users"), ("group.yaml", "members")]
        wanted += [(name + "/settings.yaml", "members") for name in h["expected"]]
        for rel, key in wanted:
            path = os.path.join(gl, host, *rel.split("/"))
            if not os.path.isfile(path):
                raise Fault("missing %s/%s, so render has not run" % (host, rel))
            with open(path, encoding="utf-8") as f:
                doc = yaml.safe_load(f) or {}
            for item in doc.get(key) or []:
                if isinstance(item, dict) and item.get("name"):
                    found.add(("gitlab", str(item["name"]), ""))
    return [{"source": s, "name": n, "email": e, "approved": (not e) or e in PEOPLE_APPROVED}
            for s, n, e in sorted(found)]


def compare(out_a, out_b):
    """Print each difference between two runs. Returns 0 if there is none, else 1. Ignored, because
    they differ on every run: SHA256SUMS, the run times in snapshot.yaml, the age in
    records/source.yaml, and the bytes of a bundle whose refs.yaml is the same."""
    yaml = _yaml()
    (a, _), (b, _) = _gitlab_dir(out_a), _gitlab_dir(out_b)
    files_a, files_b = _walk(a)[0], _walk(b)[0]

    def read(root, rel):
        with open(os.path.join(root, *rel.split("/")), "rb") as f:
            return f.read()

    def norm(root, rel):
        data = read(root, rel)
        if rel == "snapshot.yaml":
            drop = ("started_at", "finished_at", "age_hours")
        elif rel.endswith("/records/source.yaml"):
            drop = ("age_hours",)
        else:
            return data
        doc = yaml.safe_load(data.decode("utf-8")) or {}
        _drop_keys(doc, drop)
        return _yaml_text("compared", doc).encode("utf-8")

    diffs = []
    for rel in sorted(set(files_a) | set(files_b)):
        if rel == "SHA256SUMS":
            continue
        if rel not in files_b:
            diffs.append("DIFF only in first: " + rel)
        elif rel not in files_a:
            diffs.append("DIFF only in second: " + rel)
        elif rel.endswith(".bundle"):
            refs = rel.rsplit("/", 1)[0] + "/refs.yaml"
            same_refs = (refs in files_a and refs in files_b and read(a, refs) == read(b, refs))
            if read(a, rel) != read(b, rel) and not same_refs:
                diffs.append("DIFF changed: " + rel)
        elif norm(a, rel) != norm(b, rel):
            diffs.append("DIFF changed: " + rel)
    for line in diffs:
        print(line)
    if not diffs:
        print("COMPARE SAME")
    return 1 if diffs else 0


def _drop_keys(node, names):
    if isinstance(node, dict):
        for k in list(node):
            if k in names:
                del node[k]
            else:
                _drop_keys(node[k], names)
    elif isinstance(node, list):
        for item in node:
            _drop_keys(item, names)


# --- Command line ------------------------------------------------------------------------------


def _cmd_pick_batch(args):
    if len(args) != 2:
        raise Fault("usage: pick-batch <work> <host>")
    try:
        items = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except ValueError:
        # The parser's own message can quote the input, so it is not passed on.
        raise Fault("pick-batch input is not JSON")
    for save in pick_batch(args[0], args[1], items):
        print(save)


def _cmd_reads(args):
    if len(args) != 3:
        raise Fault("usage: reads <work> <host> <stage>")
    print(json.dumps(reads(*args)))


def _cmd_plan_git(args):
    if len(args) != 2:
        raise Fault("usage: plan-git <work> <host>")
    print(json.dumps(plan_git(*args)))


def _cmd_render(args):
    if len(args) != 3 or args[1] != "--date":
        raise Fault("usage: render <work> --date <date>")
    print("RENDER OK: %d files under snapshots/%s/gitlab" % (render(args[0], args[2]), args[2]))


def _cmd_check(args):
    if len(args) != 3 or args[1] != "--repo":
        raise Fault("usage: check <work> --repo <root>")
    return check(args[0], args[2])


def _cmd_people(args):
    if len(args) != 1:
        raise Fault("usage: people <work>")
    entries = people(args[0])
    for e in entries:
        who = "%s <%s>" % (e["name"], e["email"]) if e["email"] else e["name"]
        print("%-4s %-6s %s" % ("ok" if e["approved"] else "NEW", e["source"], who))
    new = [e for e in entries if not e["approved"]]
    if new:
        print("PEOPLE STOP: %d address(es) the probe did not see. Ask before you copy anything." % len(new))
    return 1 if new else 0


def _cmd_compare(args):
    if len(args) != 2:
        raise Fault("usage: compare <outA> <outB>")
    return compare(args[0], args[1])


COMMANDS = {"pick-batch": _cmd_pick_batch, "reads": _cmd_reads, "plan-git": _cmd_plan_git,
            "render": _cmd_render, "check": _cmd_check, "people": _cmd_people, "compare": _cmd_compare}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if not argv or argv[0] not in COMMANDS:
            raise Fault("usage: gitlab_snapshot.py <%s> ..." % "|".join(sorted(COMMANDS)))
        return COMMANDS[argv[0]](argv[1:]) or 0
    except Fault as e:
        print("FAULT %s" % e, file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - a traceback could quote an answer, so name only the type
        print("FAULT unexpected %s" % type(e).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
