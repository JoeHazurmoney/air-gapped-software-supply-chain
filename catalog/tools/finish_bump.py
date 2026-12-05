#!/usr/bin/env python3
"""Finish the Renovate branches of the DMZ catalog (story P1-F1-S10, #203).

    RENOVATE_TOKEN=... python catalog/tools/finish_bump.py --repo <git dir> --api <url> --project <path>

Renovate only moves version strings in catalog/sizing/candidates.yaml. A catalog bump also needs measured
facts: digests, sizes, checksums, URLs and RPM picks. Today a person measures and copies them
(catalog/CHANGING.md, steps 3 and 4). For each open merge request whose source branch starts with
`renovate/`, this script:

1. checks the branch out and finds the catalog entry it moves (the branch is renovate/<entry id>, or
   renovate/major-<entry id> for a major update),
2. measures the new release (measure.py --only <id>), and for a release file checks the download against
   the vendor's checksums,
3. writes the facts into catalog/entries/<id>.yaml, line by line, so comments and layout stay,
4. commits as catalog-finisher (an author Renovate ignores, so it keeps rebasing the branch), pushes,
5. comments on the merge request with what a person still has to do.

The sizing scripts it runs are main's, copied before any branch is checked out. The branch's own copies never
run, because a renovate/* branch is not reviewed code and this job holds the token on the uplinked host.

It is idempotent. A branch whose entry already matches candidates.yaml gets no commit and no comment.
A Renovate rebase drops the finisher's commit, so the next run does the work again.

The token comes from the environment only. It is sent in the PRIVATE-TOKEN header to the GitLab API and in
a git http.extraHeader (set through GIT_CONFIG_* variables, so it is never in a command line). It is
removed from every message this script prints.

Exit 0 when every branch is finished or skipped. Exit 1 when any branch failed. Exit 2 on a usage error.
"""
import argparse
import base64
import glob
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_closure as cc  # noqa: E402
import pin_raw  # noqa: E402

TOKEN_ENV = "RENOVATE_TOKEN"
BRANCH_PREFIX = "renovate/"
MAJOR_PREFIX = "major-"  # renovate/major-<id>: a major update, in its own MR (separateMajorMinor, #221)
AUTHOR_NAME = "catalog-finisher"
AUTHOR_EMAIL = "catalog-finisher@lab.invalid"
TIMEOUT = 60

IMG_RE = re.compile(r"^([ \t]+- )([^\s@]+)(@sha256:[0-9a-f]{64})([ \t]*)(?=\r?$)", re.MULTILINE)
SIZE_RE = re.compile(r"^(size_bytes:[ \t]*)(\d+)(?=[ \t]*(?:#[^\r\n]*)?\r?$)", re.MULTILINE)
NOTE_DIGESTS_RE = re.compile(r"(amd64 manifests?:)((?:\s+sha256:[0-9a-f]{64}[,.;]?)+)")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
PKG_LINE_RE = re.compile(r"^(\s+- )([^\s#]+)(.*)$", re.DOTALL)
URL_LINE_RE = re.compile(r"^(  (?:url|checksums_url|checksums_bundle_url): )(\S+)(.*)$", re.DOTALL)
IDENT_LINE_RE = re.compile(r"^(  identity: )(\S+)(.*)$", re.DOTALL)
BASELINE_LINE_RE = re.compile(r'^([ \t]+- ")([^"@\s]+)(@sha256:[0-9a-f]{64})(")(.*)$', re.DOTALL)
DL_VERSION_RE = re.compile(r"/download/v([^/\s]+)/")
NEEDS_RE = re.compile(r"^(\S+) needs (\S+) \(")

_secrets = set()


class FinishError(Exception):
    """A branch can't be finished. The message goes in the comment's first line."""

    def __init__(self, message, detail=None):
        super().__init__(message)
        self.detail = detail


def scrub(text):
    text = str(text)
    for s in _secrets:
        if s:
            text = text.replace(s, "***")
    return text


def say(msg, err=False):
    print(scrub(msg), file=sys.stderr if err else sys.stdout, flush=True)


# ---------------------------------------------------------------- GitLab API
class GitLabApi:
    def __init__(self, base, project, token, cafile=None):
        self.base = base.rstrip("/")
        self.project = urllib.parse.quote(project, safe="")
        self.token = token
        self.ctx = ssl.create_default_context(cafile=cafile) if base.startswith("https://") else None

    def _call(self, method, path, query=None, data=None):
        url = f"{self.base}/projects/{self.project}/{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        body = None if data is None else json.dumps(data).encode("utf-8")
        req = urllib.request.Request(url, data=body, method=method)
        # Unredirected, so a redirect to another host can't carry the token along.
        req.add_unredirected_header("PRIVATE-TOKEN", self.token)
        req.add_header("Accept", "application/json")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=self.ctx) as r:
                return json.loads(r.read().decode("utf-8") or "null"), r.headers
        except urllib.error.HTTPError as e:
            raise FinishError(f"GitLab API {method} {path} answered {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise FinishError(f"GitLab API {method} {path} failed: {scrub(getattr(e, 'reason', e))}") from None

    def open_mrs(self):
        out, page = [], "1"
        while page:
            rows, headers = self._call("GET", "merge_requests", {"state": "opened", "per_page": 100, "page": page})
            out.extend(rows or [])
            page = (headers.get("X-Next-Page") or "").strip()
        return out

    def note_bodies(self, iid):
        rows, _ = self._call("GET", f"merge_requests/{iid}/notes",
                             {"sort": "desc", "order_by": "created_at", "per_page": 30})
        return [r.get("body", "") for r in rows or []]

    def comment(self, iid, body):
        """Post body unless this merge request already has a note with exactly that text."""
        if body in self.note_bodies(iid):
            return False
        self._call("POST", f"merge_requests/{iid}/notes", data={"body": body})
        return True


# ---------------------------------------------------------------- git
class Git:
    def __init__(self, repo, token, remote="origin"):
        self.repo = repo
        self.remote = remote
        env = {k: v for k, v in os.environ.items() if k != TOKEN_ENV}
        env["GIT_TERMINAL_PROMPT"] = "0"
        if not env.get("GIT_SSL_CAINFO") and env.get("CI_SERVER_TLS_CA_FILE"):
            env["GIT_SSL_CAINFO"] = env["CI_SERVER_TLS_CA_FILE"]
        self.env = env
        basic = base64.b64encode(f"oauth2:{token}".encode("utf-8")).decode("ascii")
        _secrets.add(basic)
        self.header = f"Authorization: Basic {basic}"

    def run(self, *args, auth=False, stdin=None, check=True):
        env = dict(self.env)
        if auth:
            n = int(env.get("GIT_CONFIG_COUNT") or 0)
            env["GIT_CONFIG_COUNT"] = str(n + 1)
            env[f"GIT_CONFIG_KEY_{n}"] = "http.extraHeader"
            env[f"GIT_CONFIG_VALUE_{n}"] = self.header
        p = subprocess.run(["git", "-C", self.repo, *args], input=stdin, capture_output=True, text=True, env=env)
        if check and p.returncode != 0:
            raise FinishError(f"git {args[0]} failed: {scrub(p.stderr.strip())[:300]}")
        return p

    def head(self):
        name = self.run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        return name if name != "HEAD" else self.run("rev-parse", "HEAD").stdout.strip()

    def checkout_remote_branch(self, branch):
        ref = f"refs/remotes/{self.remote}/{branch}"
        self.run("fetch", "--quiet", self.remote, f"+refs/heads/{branch}:{ref}", auth=True)
        self.run("checkout", "--quiet", "--force", "-B", branch, ref)
        self.clean()

    def clean(self):
        """Remove untracked files a branch may carry or a run may leave, so one branch can't affect the next."""
        self.run("clean", "-fdq", check=False)

    def discard(self):
        self.run("reset", "--quiet", "--hard", "HEAD", check=False)
        self.clean()

    def commit_all(self, paths, message):
        """Stage paths and commit them as the finisher. False when nothing changed."""
        keep = [p for p in paths if os.path.exists(os.path.join(self.repo, p))]
        self.run("add", "-A", "--", *keep)
        if self.run("diff", "--cached", "--quiet", check=False).returncode == 0:
            return False
        self.run("-c", f"user.name={AUTHOR_NAME}", "-c", f"user.email={AUTHOR_EMAIL}", "-c", "commit.gpgsign=false",
                 "commit", "--quiet", "-F", "-", stdin=message)
        return True

    def push(self, branch):
        self.run("push", "--quiet", self.remote, f"HEAD:refs/heads/{branch}", auth=True)


# ---------------------------------------------------------------- the measuring seam
# The sizing scripts find their data next to themselves (candidates.yaml and measured.json), and catalog/SIZING.md
# one level up. prepare() links these files from the branch's checkout into the scratch folder.
DATA_FILES = (("catalog", "sizing", "candidates.yaml"), ("catalog", "sizing", "measured.json"), ("catalog", "SIZING.md"))


class Backend:
    """The only place that measures or downloads. Tests replace it with a fake.

    Security: a renovate/* branch is not reviewed code, and this runs next to the token on the uplinked host.
    So the sizing scripts that run are never the branch's. prepare() copies main's scripts (read before any
    branch is checked out) into a scratch folder. They run from there, against the branch's data files."""

    def __init__(self, repo, token=None):
        self.repo = repo
        self.env = {k: v for k, v in os.environ.items() if k != TOKEN_ENV}
        self.scratch = []
        self.tools = None

    def prepare(self):
        """Copy main's sizing scripts out of the repo. Call it once, before any branch is checked out."""
        src = os.path.join(self.repo, "catalog", "sizing")
        scripts = sorted(glob.glob(os.path.join(src, "*.py")))
        if not any(os.path.basename(f) == "measure.py" for f in scripts):
            raise FinishError("catalog/sizing/measure.py is missing on the starting branch")
        self.tools = tempfile.mkdtemp(prefix="finish-tools-")
        sizing = os.path.join(self.tools, "catalog", "sizing")
        os.makedirs(sizing)
        for f in scripts:  # every local module the scripts could import sits in the same folder
            shutil.copy(f, sizing)
        for parts in DATA_FILES:
            os.symlink(os.path.join(self.repo, *parts), os.path.join(self.tools, *parts))

    def _script(self, name):
        if not self.tools:
            raise FinishError("the sizing scripts were not copied before the branches were checked out")
        root = os.path.realpath(self.repo)
        for parts in DATA_FILES:  # a branch could commit a link where a data file or its folder belongs
            if os.path.realpath(os.path.join(self.repo, *parts)) != os.path.join(root, *parts):
                raise FinishError(f"{'/'.join(parts)} is a symbolic link, or sits under one, on this branch")
        return os.path.join(self.tools, "catalog", "sizing", name)

    def measure(self, args, baseline=False):
        """Run measure.py with args in the repo. Returns its exit code: 0, or 1 when the active set is over budget."""
        env = dict(self.env)
        if baseline:
            env.update(self._baseline_env())
        script = self._script("measure.py")
        p = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, env=env)
        if p.returncode not in (0, 1):
            tail = scrub((p.stderr.strip() or p.stdout.strip()))[-300:]
            raise FinishError(f"measure.py {' '.join(args)} failed ({p.returncode}): {tail}")
        return p.returncode

    def _baseline_env(self):
        dest = tempfile.mkdtemp(prefix="finish-baseline-")
        self.scratch.append(dest)
        script = self._script("baseline_rpmdb.py")
        p = subprocess.run([sys.executable, script, dest], capture_output=True, text=True, env=self.env)
        if p.returncode != 0:
            raise FinishError(f"baseline_rpmdb.py failed ({p.returncode}): {scrub(p.stderr.strip())[-300:]}")
        found = dict(line.split("=", 1) for line in p.stdout.splitlines() if line.startswith("SIZING_BASELINE_"))
        if set(found) != {"SIZING_BASELINE_ROOTS", "SIZING_BASELINE_IMAGES"}:
            raise FinishError("baseline_rpmdb.py printed no SIZING_BASELINE_ROOTS and SIZING_BASELINE_IMAGES")
        return found

    def download_sha256(self, url):
        try:
            return pin_raw.download(url)[0]
        except pin_raw.PinError as e:
            raise FinishError(f"download failed: {e}") from None

    def fetch_text(self, url):
        try:
            return pin_raw.fetch_text(url)
        except pin_raw.PinError as e:
            raise FinishError(f"download failed: {e}") from None

    def close(self):
        for d in self.scratch + ([self.tools] if self.tools else []):
            shutil.rmtree(d, ignore_errors=True)
        self.scratch, self.tools = [], None


# ---------------------------------------------------------------- text edits
def read_text(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def replace_spans(text, spans):
    """spans: [(start, end, new)] that don't overlap."""
    for start, end, new in sorted(spans, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def nevra_key(nevra):
    """name-[epoch:]version-release.arch -> (name, version-release, arch), epoch dropped. None for a bare name."""
    p = cc.parse_nevra(nevra)
    return None if p is None else (p[0], f"{p[2]}-{p[3]}", p[4])


def package_lines(lines):
    """Indices of the `source.packages` list items in an entry's lines."""
    out, inside = [], False
    for i, line in enumerate(lines):
        if not inside:
            inside = re.match(r"^  packages:[ \t]*\r?$", line) is not None
            continue
        if re.match(r"^ {0,2}\S", line):
            break
        if PKG_LINE_RE.match(line):
            out.append(i)
    return out


def baseline_lines(text):
    """(lines, [(index, match)]) for the quoted image lines under `baseline:` in candidates.yaml."""
    lines = text.splitlines(keepends=True)
    found, inside = [], False
    for i, line in enumerate(lines):
        if re.match(r"^baseline:", line):
            inside = True
            continue
        if inside and re.match(r"^\S", line):
            break
        m = BASELINE_LINE_RE.match(line) if inside else None
        if m:
            found.append((i, m))
    return lines, found


def vendor_sum(text, name):
    found = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1].lstrip("*") == name:
            found.append(fields[0].lower())
    if len(found) != 1 or not re.fullmatch(r"[0-9a-f]{64}", found[0]):
        raise FinishError(f"the vendor's checksums file has {len(found)} usable lines for {name}")
    return found[0]


def branch_to_id(branch, ids):
    """renovate/<id> or renovate/major-<id> -> id.

    Renovate may turn dots into dashes in a slug, so try the exact id first. separateMajorMinor is true,
    so a major update has its own branch with a major- prefix (#221). An id that itself starts with
    major- still matches itself first.
    """
    if not branch.startswith(BRANCH_PREFIX):
        return None
    name = branch[len(BRANCH_PREFIX):]
    for candidate in (name, name[len(MAJOR_PREFIX):] if name.startswith(MAJOR_PREFIX) else None):
        if not candidate:
            continue
        if candidate in ids:
            return candidate
        for i in sorted(ids):
            if i.replace(".", "-") == candidate:
                return i
    return None


# ---------------------------------------------------------------- the finisher
class Finisher:
    def __init__(self, repo, backend):
        self.repo = repo
        self.backend = backend
        self.warnings = []

    def p(self, *parts):
        return os.path.join(self.repo, *parts)

    @property
    def entries_dir(self):
        return self.p("catalog", "entries")

    def entry_path(self, cid):
        return os.path.join(self.entries_dir, f"{cid}.yaml")

    def entry_ids(self):
        return [os.path.splitext(os.path.basename(f))[0] for f in glob.glob(os.path.join(self.entries_dir, "*.yaml"))]

    def candidates(self):
        return yaml.safe_load(read_text(self.p("catalog", "sizing", "candidates.yaml")))

    def find(self, cid):
        cand = self.candidates()
        for eco in ("rpm", "oci", "raw"):
            for e in cand.get(eco) or []:
                if e.get("id") == cid:
                    return eco, e
        return None, None

    def measured(self):
        return json.loads(read_text(self.p("catalog", "sizing", "measured.json")))

    def record(self, cid):
        for r in self.measured():
            if r.get("id") == cid:
                return r
        raise FinishError("measure.py wrote no record for it")

    def size_index(self):
        idx = {}
        for r in self.measured():
            if r.get("ecosystem") == "rpm" and r.get("enabled"):
                for pkg in r.get("packages") or []:
                    evr = str(pkg.get("evr", ""))
                    evr = evr.split(":", 1)[1] if ":" in evr else evr
                    idx[(pkg.get("name"), evr, pkg.get("arch"))] = pkg.get("size")
        return idx

    # -- is the entry already finished?
    def is_current(self, cid):
        eco, c = self.find(cid)
        if eco is None:
            return False
        text = read_text(self.entry_path(cid))
        if eco == "oci":
            refs = c.get("refs") or [c["ref"]]
            imgs = list(IMG_RE.finditer(text))
            return (len(imgs) == len(refs) and all(m.group(2) == r for m, r in zip(imgs, refs))
                    and not self._baseline_moves(refs))
        if eco == "raw":
            url = (yaml.safe_load(text).get("source") or {}).get("url", "")
            if "galaxy" in c:
                ns, name, ver = c["galaxy"].split("/")
                return url.endswith(f"/{ns}-{name}-{ver}.tar.gz")
            return url == c.get("url")
        if eco == "rpm":
            if self._pick_edits(text.splitlines(keepends=True), c) or not c.get("packages"):
                return False
            if not any(r.get("id") == cid and r.get("enabled") for r in self.measured()):
                return False
            bad = {"CLOSURE_STALE", "CLOSURE_NO_PICKS", "CLOSURE_PICK_DRIFT"}
            return not [f for f in self.closure() if f.code in bad and f.message.startswith(cid + " ")]
        return False

    def closure(self):
        cand = self.candidates()
        pins = [i.split("@", 1)[1] for i in cand["baseline"]["images"]]
        picks = {c["id"]: c.get("packages") or [] for c in cand.get("rpm") or [] if "id" in c}
        findings, _ = cc.check(cc.load_catalog(self.entries_dir), self.measured(), pins, picks)
        return findings

    # -- write the facts
    def sync(self, cid):
        """Measure the entry's new release and write the facts. Returns the changed fields (empty when finished)."""
        self.warnings = []
        eco, c = self.find(cid)
        if eco is None:
            raise FinishError("it is not a candidate in candidates.yaml")
        if self.is_current(cid):
            return []
        return {"oci": self.sync_oci, "raw": self.sync_raw, "rpm": self.sync_rpm}[eco](cid, c)

    def _measure(self, args, baseline=False):
        if self.backend.measure(args, baseline=baseline) == 1:
            self.warnings.append("measure.py says the active set is over the budget (catalog/SIZING.md).")

    def sync_oci(self, cid, c):
        path = self.entry_path(cid)
        text = read_text(path)
        refs = c.get("refs") or [c["ref"]]
        imgs = list(IMG_RE.finditer(text))
        if len(imgs) != len(refs):
            raise FinishError(f"the entry has {len(imgs)} image lines, candidates.yaml has {len(refs)} refs")
        stale = [i for i, (m, ref) in enumerate(zip(imgs, refs)) if m.group(2) != ref]
        self._measure(["--only", cid])
        rec = self.record(cid)
        by_ref = {i["ref"]: i for i in rec.get("images") or []}
        for i in stale:
            if refs[i] not in by_ref:
                raise FinishError(f"measure.py has no image record for {refs[i]}")
        new_bytes = str(int(rec["bytes"]))
        changed = []
        text1 = replace_spans(text, [(imgs[i].start(3), imgs[i].end(3), "@" + by_ref[refs[i]]["digest"]) for i in stale]
                              + [(imgs[i].start(2), imgs[i].end(2), refs[i]) for i in stale])
        if stale:
            changed.append("source.images")
        text2 = text1
        if stale:
            note = NOTE_DIGESTS_RE.search(text1)
            digests = list(DIGEST_RE.finditer(note.group(2))) if note else []
            if len(digests) != len(refs):
                raise FinishError("the notes have no 'amd64 manifest:' line with one digest per image")
            base = note.start(2)
            text2 = replace_spans(text1, [(base + digests[i].start(), base + digests[i].end(),
                                           by_ref[refs[i]]["amd64_digest"]) for i in stale])
            if text2 != text1:
                changed.append("notes")
        size = SIZE_RE.search(text2)
        if not size:
            raise FinishError("the entry has no size_bytes line")
        text3 = replace_spans(text2, [(size.start(2), size.end(2), new_bytes)])
        if text3 != text2:
            changed.append("size_bytes")
        if text3 != text:
            yaml.safe_load(text3)
            write_text(path, text3)
        if self._move_baseline(refs, by_ref):
            changed.append("candidates.yaml baseline.images")
            self._measure(["--rpm-only"], baseline=True)
            changed.append("measured.json (every RPM entry)")
        return changed

    def _baseline_moves(self, refs):
        """[(index, new_ref)] for baseline images whose tag is behind the entry's refs. Empty for any other entry."""
        lines, found = baseline_lines(read_text(self.p("catalog", "sizing", "candidates.yaml")))
        if len(found) != len(refs):
            return []
        repo = lambda ref: ref.rsplit(":", 1)[0]  # noqa: E731
        if any(repo(m.group(2)) != repo(r) for (_, m), r in zip(found, refs)):
            return []
        return [(k, refs[k]) for k, (_, m) in enumerate(found) if m.group(2) != refs[k]]

    def _move_baseline(self, refs, by_ref):
        """Point baseline.images at the entry's new builds. True when candidates.yaml changed."""
        moves = self._baseline_moves(refs)
        if not moves:
            return False
        path = self.p("catalog", "sizing", "candidates.yaml")
        lines, found = baseline_lines(read_text(path))
        for k, ref in moves:
            if ref not in by_ref:
                raise FinishError(f"measure.py has no image record for {ref}")
            i, m = found[k]
            lines[i] = m.group(1) + ref + "@" + by_ref[ref]["digest"] + m.group(4) + m.group(5)
        new = "".join(lines)
        yaml.safe_load(new)
        write_text(path, new)
        return True

    def _pick_edits(self, lines, c):
        """[(line index, old nevra, new nevra)] for the candidate's picks that the entry still pins at another build."""
        idx = package_lines(lines)
        edits = []
        for pick in c.get("packages") or []:
            key = nevra_key(pick)
            if key is None:
                continue  # a bare name, for example the advisory pair's nginx
            hits = []
            for i in idx:
                old = PKG_LINE_RE.match(lines[i]).group(2)
                k = nevra_key(old)
                if k and k[0] == key[0] and k[2] == key[2]:
                    hits.append((i, old))
            if len(hits) != 1:
                raise FinishError(f"{pick} matches {len(hits)} lines in the entry's source.packages")
            i, old = hits[0]
            if old != pick:
                edits.append((i, old, pick))
        return edits

    def sync_rpm(self, cid, c):
        path = self.entry_path(cid)
        text = read_text(path)
        lines = text.splitlines(keepends=True)
        edits = self._pick_edits(lines, c)
        old_index = self.size_index()
        old_size = int(SIZE_RE.search(text).group(2))
        for i, _, new in edits:
            m = PKG_LINE_RE.match(lines[i])
            lines[i] = m.group(1) + new + m.group(3)
        self._measure(["--only", cid], baseline=True)
        new_index = self.size_index()
        pkgs = [PKG_LINE_RE.match(lines[i]).group(2) for i in package_lines(lines)]
        sizes = [new_index.get(nevra_key(n)) if nevra_key(n) else None for n in pkgs]
        size = None
        if None not in sizes:
            size = sum(sizes)
        else:
            olds = [old_index.get(nevra_key(o)) for _, o, _ in edits]
            news = [new_index.get(nevra_key(n)) for _, _, n in edits]
            if edits and None not in olds + news:
                size = old_size + sum(news) - sum(olds)
        new_text = "".join(lines)
        changed = ["source.packages"] if edits else []
        if size is None:
            self.warnings.append("size_bytes was not updated: some carried builds have no measured size.")
        elif size != old_size:
            m = SIZE_RE.search(new_text)
            new_text = replace_spans(new_text, [(m.start(2), m.end(2), str(size))])
            changed.append("size_bytes")
        if new_text != text:
            yaml.safe_load(new_text)
            write_text(path, new_text)
        changed.append("measured.json")
        return changed

    def sync_raw(self, cid, c):
        path = self.entry_path(cid)
        text = read_text(path)
        entry = yaml.safe_load(text)
        old_url = (entry.get("source") or {}).get("url", "")
        if "galaxy" not in c and "url" not in c:
            raise FinishError("it has no url or galaxy line in candidates.yaml")
        self._measure(["--only", cid])
        rec = self.record(cid)
        lines = text.splitlines(keepends=True)
        if "galaxy" in c:
            new_url = rec.get("url")
            vendor = rec.get("sha256")
            if not (new_url and vendor):
                raise FinishError("the Galaxy record has no url or sha256")
            for i, line in enumerate(lines):
                m = re.match(r"^(  url: )(\S+)(.*)$", line, re.DOTALL)
                if m:
                    lines[i] = m.group(1) + new_url + m.group(3)
            old_v = re.search(r"versions/([^/\s]+)/", text)
            new_v = c["galaxy"].split("/")[2]
            body = "".join(lines)
            if old_v and old_v.group(1) != new_v:
                body = body.replace(f"versions/{old_v.group(1)}/", f"versions/{new_v}/")
        else:
            new_url = c["url"]
            old_v, new_v = DL_VERSION_RE.search(old_url), DL_VERSION_RE.search(new_url)
            if not (old_v and new_v):
                raise FinishError("can't read the version from the release URL")
            ov, nv = old_v.group(1), new_v.group(1)
            for i, line in enumerate(lines):
                m = URL_LINE_RE.match(line)
                if m:
                    lines[i] = m.group(1) + m.group(2).replace(ov, nv) + m.group(3)
                m = IDENT_LINE_RE.match(line)
                if m:
                    lines[i] = m.group(1) + m.group(2).replace(f"refs/tags/v{ov}", f"refs/tags/v{nv}") + m.group(3)
            body = "".join(lines)
            sums_url = (yaml.safe_load(body).get("source") or {}).get("checksums_url")
            if not sums_url:
                raise FinishError("the entry has no checksums_url, so the vendor's sum can't be checked")
            vendor = vendor_sum(self.backend.fetch_text(sums_url), new_url.rsplit("/", 1)[-1])
        got = self.backend.download_sha256(new_url)
        if got != vendor:
            raise FinishError("checksum mismatch", detail=f"The vendor says {vendor}. The download is {got}.")
        try:
            new_text, old = pin_raw.rewrite(body, got, int(rec["bytes"]))
        except pin_raw.PinError as e:
            raise FinishError(str(e)) from None
        after = yaml.safe_load(new_text)
        changed = []
        if after["source"] != entry["source"]:
            changed.append("source")
        if old["sha256"] != got:
            changed.append("verification.sha256")
        if (after["verification"] or {}).get("identity") != (entry["verification"] or {}).get("identity"):
            changed.append("verification.identity")
        if old["size_bytes"] != str(int(rec["bytes"])):
            changed.append("size_bytes")
        if after.get("notes") != entry.get("notes"):
            changed.append("notes")
        write_text(path, new_text)
        return changed


# ---------------------------------------------------------------- the comment
def comment_done(cid, changed, support_end, findings, warnings):
    wrote = f"the finisher wrote {', '.join(changed)}" if changed else "the finisher's commit is on the branch"
    lines = [f"FINISH done {cid}: {wrote}.", "",
             "What a person still does on this merge request:", ""]
    lines.append(f"- Check `support_end` (now {support_end}). Read the vendor's support policy and set the date. "
                 "Renovate can't see it.")
    missing, other = {}, []
    for f in findings:
        if f.level != "error":
            continue
        m = NEEDS_RE.match(f.message) if f.code == "CLOSURE_MISSING" else None
        if m:
            missing.setdefault(m.group(1), []).append(m.group(2))
        else:
            other.append(f"{f.code}: {f.message}")
    if missing:
        lines.append("- Add the builds below under a `# needed by <id>` comment in the entry that carries them "
                     "(catalog/CHANGING.md, part A, step 4). The pipeline blocks the merge until then.")
        for rid, names in sorted(missing.items()):
            lines.append(f"  - needed by {rid} (CLOSURE_MISSING):")
            lines.extend(f"    - {n}" for n in sorted(set(names)))
    if other:
        lines.append("- `check_closure.py` also reports these errors:")
        lines.extend(f"  - {o}" for o in other)
    if not missing and not other:
        lines.append("- `check_closure.py` passes. No new dependency is missing.")
    lines.append("- Check the licence and the signing key. Renovate can't see either.")
    for w in warnings:
        lines.append(f"- {w}")
    lines.append("- Merge it when the pipeline is green. That starts acquire.")
    return "\n".join(lines)


def comment_failed(cid, err):
    body = f"FINISH FAILED {cid}: {err}"
    if getattr(err, "detail", None):
        body += f"\n\n{err.detail}"
    return body + "\n\nThe branch is unchanged. The next daily run tries again."


# ---------------------------------------------------------------- the run
def finish_branch(fin, git, cid, branch):
    """-> (state, changed). state: current, nochange or done."""
    if fin.is_current(cid):
        return "current", []
    changed = fin.sync(cid)
    msg = (f"chore(catalog): finish the {cid} bump (#203)\n\n"
           f"finish_bump.py measured the release and wrote: {', '.join(changed)}.\n")
    paths = ["catalog/entries", "catalog/sizing/candidates.yaml", "catalog/sizing/measured.json", "catalog/SIZING.md"]
    if not git.commit_all(paths, msg):
        return "nochange", changed
    git.push(branch)
    return "done", changed


def post_done(api, fin, iid, cid, changed, only_if_missing=False):
    """Post the person-steps comment. With only_if_missing, skip it when the MR already has a FINISH done note."""
    if only_if_missing and any(b.startswith(f"FINISH done {cid}") for b in api.note_bodies(iid)):
        return False
    entry = yaml.safe_load(read_text(fin.entry_path(cid)))
    return api.comment(iid, comment_done(cid, changed, entry.get("support_end"), fin.closure(), fin.warnings))


def run(args, backend=None):
    token = os.environ.get(TOKEN_ENV, "")
    if not token:
        say(f"{TOKEN_ENV} is not set", err=True)
        return 2
    _secrets.add(token)
    repo = os.path.abspath(args.repo)
    cafile = os.environ.get("GIT_SSL_CAINFO") or os.environ.get("CI_SERVER_TLS_CA_FILE") or None
    api = GitLabApi(args.api, args.project, token, cafile)
    backend = backend or Backend(repo)
    try:
        mrs = [m for m in api.open_mrs() if str(m.get("source_branch", "")).startswith(BRANCH_PREFIX)]
    except FinishError as e:
        say(f"FINISH FAILED listing merge requests: {e}", err=True)
        return 1
    if not mrs:
        say("FINISH none open")
        return 0
    git = Git(repo, token, args.remote)
    fin = Finisher(repo, backend)
    ids = fin.entry_ids()
    start = git.head()
    failed = False
    try:
        if hasattr(backend, "prepare"):
            backend.prepare()  # main's sizing scripts, copied before any branch is checked out
        for mr in mrs:
            branch, iid = mr["source_branch"], mr["iid"]
            cid = branch_to_id(branch, ids)
            if cid is None:
                say(f"FINISH skipped {branch}: no entry")
                continue
            try:
                git.discard()
                git.checkout_remote_branch(branch)
                state, changed = finish_branch(fin, git, cid, branch)
            except Exception as e:  # noqa: BLE001 - one bad branch must not stop the others
                failed = True
                err = e if isinstance(e, FinishError) else FinishError(f"{type(e).__name__}: {scrub(e)}"[:300])
                say(f"FINISH FAILED {cid}: {scrub(err)}", err=True)
                git.discard()
                try:
                    api.comment(iid, comment_failed(cid, err))
                except FinishError as e2:
                    say(f"FINISH could not comment on !{iid}: {e2}", err=True)
                continue
            # Past this point the branch may already be pushed, so a failure here is never "branch unchanged".
            try:
                if state == "current":
                    say(f"FINISH ok {cid}: already finished")
                    # A finished branch with no "FINISH done" note lost its comment to an earlier API failure.
                    if post_done(api, fin, iid, cid, None, only_if_missing=True):
                        say(f"FINISH done {cid}: posted the person-steps comment that an earlier run missed")
                elif state == "nochange":
                    say(f"FINISH ok {cid}: nothing to change")
                else:
                    say(f"FINISH done {cid}: {', '.join(changed)}")
                    post_done(api, fin, iid, cid, changed)
            except Exception as e:  # noqa: BLE001
                failed = True
                say(f"FINISH FAILED {cid}: the comment on !{iid} was not posted ({scrub(e)[:300]}). "
                    "The finisher's commit is on the branch; the next run posts the comment.", err=True)
    finally:
        git.discard()
        git.run("checkout", "--quiet", "--force", start, check=False)
        if hasattr(backend, "close"):
            backend.close()
    return 1 if failed else 0


def main(argv=None, backend=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="the catalog's git working directory")
    ap.add_argument("--api", required=True, help="GitLab API base, for example https://dmz-git01/api/v4")
    ap.add_argument("--project", required=True, help="the project path, for example supply-chain/catalog")
    ap.add_argument("--remote", default="origin", help="git remote to fetch from and push to (default: origin)")
    return run(ap.parse_args(argv), backend)


if __name__ == "__main__":
    sys.exit(main())
