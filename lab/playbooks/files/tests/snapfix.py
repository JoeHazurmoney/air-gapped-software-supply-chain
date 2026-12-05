"""Builds a full snapshot work folder for the tests (PC-F1-S1, #186). Not a test file.

make_work(tmp) lays out what a finished run of the playbook leaves in `snap_work`, for both lab
hosts: meta.json, the plain answers in tmp/raw/ (from the fixtures), the sensitive answers in
tmp/picked/, and for each project a tiny git bundle, tar, refs, head and people file. It uses only
Python, so the tests need no git.

The probe kept no sensitive answer, so tmp/picked/ is built by hand, from each kind's fields. It
also holds fields GitLab sends that the allow-list drops (volatile ones, and fake secret values made
at run time), to prove render picks again. The fakes are listed in PLANTED after each make_work.
"""
import hashlib
import io
import json
import os
import secrets
import struct
import tarfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "gitlab_snap")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))

DATE = "2026-11-30"
STARTED = "2026-11-30T22:00:00Z"
GROUP = "supply-chain"
HOSTS = {
    "vet-git01": {"url": "https://10.77.0.130",
                  "projects": ["catalog", "manifests", "bundles", "intake", "vetting", "promotions", "release"]},
    "dmz-git01": {"url": "https://10.77.0.121", "projects": ["catalog", "acquire"]},
}
PROJECT_IDS = {
    "vet-git01": {"catalog": 1, "manifests": 2, "bundles": 3, "intake": 4, "vetting": 5, "promotions": 6,
                  "release": 7},
    "dmz-git01": {"catalog": 1, "acquire": 2},
}
BOT = {"vet-git01": "intake-bot@vet-git01", "dmz-git01": "acquire-bot@dmz-git01"}
NIGHTLY_ID = 301
PLANTED = []                    # fake secrets of the last make_work, for tests to look for

# What each project's tiny repo holds. `%s` is the project name, so each bundle differs.
REPO_FILES = {
    "README.md": b"# %s\nA tiny project.\n",
    ".gitlab-ci.yml": b"stages: [test]\n",
    "bin/run.sh": b"#!/bin/sh\necho %s\n",
    "data/list.json": b'{"project": "%s"}\n',
}


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


# --- A tiny git repo, made by hand ---------------------------------------------------------------

def _git_obj(kind, body):
    raw = hashlib.sha1(b"%s %d\x00" % (kind.encode(), len(body)) + body).digest()
    return raw, kind, body


def _tree(entries, objs):
    """entries: name -> bytes (a file) or dict (a folder). Returns the tree's raw sha1."""
    items = []
    for name, val in entries.items():
        if isinstance(val, dict):
            sha, mode, key = _tree(val, objs), b"40000", name + "/"
        else:
            blob = _git_obj("blob", val)
            objs.append(blob)
            sha, mode, key = blob[0], b"100644", name
        items.append((key.encode(), mode + b" " + name.encode() + b"\x00" + sha))
    body = b"".join(entry for _, entry in sorted(items))
    obj = _git_obj("tree", body)
    objs.append(obj)
    return obj[0]


def _nest(files):
    root = {}
    for path, data in files.items():
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = data
    return root


def _pack_obj(kind, body):
    code = {"commit": 1, "tree": 2, "blob": 3}[kind]
    size = len(body)
    byte = (code << 4) | (size & 15)
    size >>= 4
    header = bytearray()
    while size:
        header.append(byte | 0x80)
        byte = size & 0x7F
        size >>= 7
    header.append(byte)
    return bytes(header) + zlib.compress(body)


def tar_bytes(files, commit=None, links=None, empty_dirs=()):
    """A tar like `git archive` makes: a pax header with the commit, folders, then files.
    files: name -> bytes. links: name -> target (symlinks). Names are used as given."""
    buf = io.BytesIO()
    headers = {"comment": commit} if commit else {}
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT, pax_headers=headers) as tf:
        seen = set()
        for name in sorted(list(files) + list(links or {})):
            parts = name.split("/")
            for i in range(1, len(parts)):
                d = "/".join(parts[:i])
                if d not in seen:
                    seen.add(d)
                    info = tarfile.TarInfo(d + "/")
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tf.addfile(info)
        for d in empty_dirs:
            info = tarfile.TarInfo(d + "/")
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tf.addfile(info)
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755 if name.endswith(".sh") else 0o644
            tf.addfile(info, io.BytesIO(data))
        for name, target in sorted((links or {}).items()):
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode = tarfile.SYMTYPE, target, 0o777
            tf.addfile(info)
    return buf.getvalue()


def make_repo(project, branch="main", extra_branches=()):
    """One commit with a few files. Returns {commit, files, tar, bundle, refs, head}."""
    files = {k: v.replace(b"%s", project.encode()) for k, v in REPO_FILES.items()}
    objs = []
    tree = _tree(_nest(files), objs)
    who = b"Administrator <gitlab_admin_7a646f@example.com> 1700000000 +0000"
    commit = _git_obj("commit", b"tree " + tree.hex().encode() + b"\nauthor " + who + b"\ncommitter "
                      + who + b"\n\ninitial " + project.encode() + b"\n")
    objs.append(commit)
    pack = b"PACK" + struct.pack(">II", 2, len(objs)) + b"".join(_pack_obj(k, b) for _, k, b in objs)
    pack += hashlib.sha1(pack).digest()
    sha = commit[0].hex()
    refs = {"refs/heads/" + branch: sha}
    for b in extra_branches:
        refs["refs/heads/" + b] = sha
    header = b"# v2 git bundle\n" + b"".join(
        ("%s %s\n" % (v, k)).encode() for k, v in sorted(refs.items())) + b"\n"
    return {"commit": sha, "files": files, "tar": tar_bytes(files, commit=sha), "bundle": header + pack,
            "refs": "".join("%s\t%s\n" % (k, v) for k, v in sorted(refs.items())),
            "head": "refs/heads/%s\n" % branch}


# --- The answers -------------------------------------------------------------------------------

def _put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def put_answer(work, host, save, obj=None, status=200, sensitive=False, data=None):
    """Save one answer and its status, as the playbook does. `data` is raw bytes (a log or a zip)."""
    base = os.path.join(work, "tmp", "picked" if sensitive else "raw", host, *save.split("/"))
    if data is None:
        data = (json.dumps(obj if status == 200 else {"message": "%d Not Found" % status}, indent=1)
                + "\n").encode("utf-8")
    _put(base, data)
    _put(base + ".status", ("%d\n" % status).encode())


def load_answer(work, host, save, sensitive=False):
    path = os.path.join(work, "tmp", "picked" if sensitive else "raw", host, *save.split("/"))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def meta_path(work):
    return os.path.join(work, "meta.json")


def load_meta(work):
    with open(meta_path(work), encoding="utf-8") as f:
        return json.load(f)


def save_meta(work, meta):
    _put(meta_path(work), (json.dumps(meta, indent=1) + "\n").encode())


def put_git(work, host, project, repo=None, **kw):
    """Write a project's git files. Any of tar, bundle, refs, head, people can be replaced."""
    repo = repo or make_repo(project)
    base = os.path.join(work, "tmp", "git", host, project)
    people = kw.get("people") or "Administrator\tgitlab_admin_7a646f@example.com\tAdministrator\t" \
        "gitlab_admin_7a646f@example.com\n%s\t%s\t%s\t%s\n" % (
            project + "-bot", BOT[host], project + "-bot", BOT[host])
    _put(base + ".tar", kw.get("tar", repo["tar"]))
    _put(base + ".bundle", kw.get("bundle", repo["bundle"]))
    _put(base + ".refs.txt", kw.get("refs", repo["refs"]).encode())
    _put(base + ".head.txt", kw.get("head", repo["head"]).encode())
    _put(base + ".people.txt", people.encode())
    return repo


def zip_bytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            info = zipfile.ZipInfo("x")
            info.filename = name
            info.external_attr = (0o40755 << 16) if name.endswith("/") else (0o100644 << 16)
            z.writestr(info, data)
    return buf.getvalue()


def _fake(label):
    value = "fake-%s-%s" % (label, secrets.token_hex(10))
    PLANTED.append(value)
    return value


def trace_text(job_id, extra="", lines=5):
    """A job trace as GitLab stores it: a timestamp prefix on each line."""
    rows = ["2026-11-30T20:55:%02d.000000Z 00O step %d of job %d" % (i % 60, i, job_id) for i in range(lines)]
    return ("\n".join(rows) + "\n" + extra).encode()


def put_jobs(work, host, project, jobs, with_logs=True):
    """Replace a project's jobs.json (raw dicts with id, name, status) and write a log for each."""
    base = "p/%s/" % project
    put_answer(work, host, base + "jobs.json", jobs)
    if with_logs:
        for job in jobs:
            put_answer(work, host, base + "log-%d.txt" % job["id"], data=trace_text(job["id"]))


# --- Sensitive answers, built by hand ---------------------------------------------------------

def _volatile():
    return {"contacted_at": "2026-11-30T21:00:00Z", "ip_address": "10.0.0.9", "online": True,
            "last_activity_at": "2026-11-30T21:00:00Z", "next_run_at": "2026-12-01T02:03:00Z",
            "status": "online", "token": _fake("token"), "runners_token": _fake("runnertoken"),
            "value": _fake("value")}


def _sensitive(work, host):
    put = lambda save, obj: put_answer(work, host, save, obj, sensitive=True)  # noqa: E731
    tokens = [dict(id=i, name="tok-%d" % i, user_id=1, scopes=["read_api"], access_level=40, active=True,
                   revoked=False, expires_at="2027-01-01", created_at="2026-11-21T00:00:00Z",
                   token=_fake("pat")) for i in (2, 1)]
    variables = [dict(key=k, variable_type="env_var", environment_scope="*", protected=True, masked=True,
                      hidden=False, raw=False, description=None, value=_fake("var"))
                 for k in ("B_KEY", "A_KEY")]
    put("tokens.json", tokens)
    put("instance-variables.json", [])
    put("group.json", dict(id=2, full_path=GROUP, name=GROUP, description="The group", visibility="private",
                           project_creation_level="maintainer", runners_token=_fake("grouptoken")))
    put("group-variables.json", variables[:1])
    put("group-access-tokens.json", [])
    for rid, desc in ((1, "runner-podman"), (2, "runner-intake"), (3, "runner-vetting")):
        put("runner-%d.json" % rid, dict(id=rid, description=desc, runner_type="group_type", paused=False,
                                         is_shared=False, tag_list=["lab"], run_untagged=False, locked=False,
                                         access_level="not_protected", maximum_timeout=None,
                                         maintenance_note=None, version="19.6.1",
                                         projects=[], groups=[{"full_path": GROUP, "id": 2}],
                                         **_volatile()))
    for name, pid in PROJECT_IDS[host].items():
        p = "p/%s/" % name
        put(p + "project.json", dict(
            id=pid, path_with_namespace="%s/%s" % (GROUP, name), name=name, description="About " + name,
            default_branch="main", visibility="private", merge_method="ff", topics=[],
            runners_token=_fake("projtoken"), last_activity_at="2026-11-30T21:00:00Z"))
        put(p + "variables.json", variables)
        put(p + "access-tokens.json", tokens[:1])
        scheds = ([(1, NIGHTLY_NAME), (2, "acquire checks (no upload)"), (3, "acquire drop checks")]
                  if name == "acquire" else [(2, "vet-drops")])
        for sid, desc in scheds:
            put(p + "schedule-%d.json" % sid, dict(
                id=sid, description=desc, ref="refs/heads/main", cron="0 2 * * *", cron_timezone="UTC",
                active=True, owner={"username": "root", "id": 1}, variables=[{"key": "K", "variable_type": "env_var",
                                                                               "value": _fake("schedvar")}],
                last_pipeline={"id": NIGHTLY_ID if sid == 1 else 287, "status": "success"},
                next_run_at="2026-12-01T02:03:00Z"))


NIGHTLY_NAME = "acquire (nightly)"


def _acquire_zips():
    sums_rec = b'{"record": "a"}\n'
    sums = "%s  records/feed/a.json\n%s  content/feed/x.cvd\n" % (
        hashlib.sha256(sums_rec).hexdigest(), "ab" * 32)
    return {
        1233: zip_bytes({"records/": b"", "records/feed/": b"", "records/feed/a.json": sums_rec,
                         "part-feed.json": b'{"part": 1}', "pins-feed.json": b'{"pins": 1}',
                         "SHA256SUMS": sums.encode()}),
        1234: zip_bytes({"records/": b"", "pins-ocp.json": b"{}", "part-ocp.json": b"{}"}),
        1235: zip_bytes({"pins-catalog.json": b"{}", "part-catalog.json": b"{}"}),
    }


def make_work(tmp, started_at=STARTED, nightly_status="success", nightly_finished_at=None):
    """Build the work folder under `tmp` and return its path."""
    del PLANTED[:]
    work = os.path.join(tmp, "work")
    save_meta(work, {
        "snap_date": DATE, "started_at": started_at,
        "hosts": {h: {"api": v["url"] + "/api/v4", "url": v["url"], "group": GROUP,
                      "expected": sorted(v["projects"])} for h, v in HOSTS.items()},
        "limits": {"snap_mr_limit": 30, "snap_pipeline_limit": 10, "snap_jobs_limit": 100,
                   "snap_log_head": 1500, "snap_log_tail": 1500, "snap_records_max_age_h": 26},
        "left_out": {"deploy_keys": 0, "webhooks": 0}})
    template = fixture("projects.json")[0]
    for host, info in HOSTS.items():
        raw = lambda save, obj=None, **kw: put_answer(work, host, save, obj, **kw)  # noqa: E731
        raw("version.json", fixture("version.json"))
        projects = []
        for name, pid in PROJECT_IDS[host].items():
            item = dict(template, id=pid, name=name, path=name, path_with_namespace="%s/%s" % (GROUP, name))
            projects.append(item)
        raw("projects.json", projects)
        raw("runners.json", fixture("runners.json"))
        raw("users.json", fixture("users.json"))
        raw("group-members.json", fixture("group-members.json"))
        _sensitive(work, host)
        for name in info["projects"]:
            p = "p/%s/" % name
            repo = put_git(work, host, name)
            head = fixture("branch-head.json")
            head["commit"]["id"] = repo["commit"]
            raw(p + "branch-head.json", head)
            raw(p + "protected-branches.json", fixture("protected-branches.json"))
            raw(p + "protected-tags.json", fixture("protected-tags.json"))
            raw(p + "approvals.json", status=404)
            raw(p + "approval-rules.json", status=404)
            sched = fixture("schedules.json")
            if name == "acquire":
                sched = [dict(sched[0], id=1, description=NIGHTLY_NAME),
                         dict(sched[0], id=2, description="acquire checks (no upload)"),
                         dict(sched[0], id=3, description="acquire drop checks")]
            raw(p + "schedules.json", sched)
            raw(p + "members.json", fixture("group-members.json"))
            raw(p + "job-token-scope.json", fixture("job-token-scope.json"))
            raw(p + "job-token-allowlist.json", fixture("job-token-allowlist.json"))
            raw(p + "job-token-groups-allowlist.json", fixture("job-token-groups-allowlist.json"))
            raw(p + "environments.json", fixture("environments.json"))
            mrs = fixture("mrs.json")
            raw(p + "mrs.json", mrs)
            for mr in mrs:
                raw(p + "mr-%d-notes.json" % mr["iid"], fixture("mr-notes.json"))
                raw(p + "mr-%d-approvals.json" % mr["iid"], fixture("mr-approvals.json"))
            pipelines = fixture("pipelines.json")
            raw(p + "pipelines.json", pipelines)
            for pl in pipelines:
                raw(p + "pipeline-%d-jobs.json" % pl["id"], fixture("pipeline-jobs.json"))
                raw(p + "pipeline-%d-bridges.json" % pl["id"], fixture("bridges.json"))
            put_jobs(work, host, name, fixture("jobs.json"))
        if "acquire" in info["projects"]:
            pipe = fixture("nightly-pipeline.json")
            pipe["status"] = nightly_status
            if nightly_finished_at:
                pipe["finished_at"] = nightly_finished_at
            raw("p/acquire/nightly-pipeline.json", pipe)
            raw("p/acquire/nightly-jobs.json", fixture("nightly-jobs.json"))
            for jid, data in _acquire_zips().items():
                raw("p/acquire/artifacts-%d.zip" % jid, data=data)
    return work


def out_dir(work, date=DATE):
    return os.path.join(work, "out", "snapshots", date, "gitlab")
