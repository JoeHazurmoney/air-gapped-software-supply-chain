"""Write a drop's reports and render its page (story P1-F4-S5).

Two places, chosen by size. The `vetting` branch keeps what a reviewer reads: the page
(`reports/<drop>/index.html`) and each image's `secrets.json`. The job's artifacts keep the full
files, gzipped: `reports/<drop>/<sha256>/spdx.json.gz`, `cyclonedx.json.gz` and `grype.json.gz`.
`write_reports` returns each subject's list of `{kind, path, sha256, location}` for its record.
`path` is relative to the branch root or the artifacts root, as `location` says; `sha256` is of the
stored file, so a reader can check what they downloaded.

gzip runs with a zero time and a fixed file name, so the same input gives the same bytes.

The page is one subprocess, `python3 bin/wd2l/sbom_report.py`, run after every subject is done
and read from the files on disk. It is not run with `-I`, so its folder is on `sys.path` and its
`import vuln_gate` works. `WD2L_OS_ROWS` names the JSON file of (name, major) pairs that decides
coverage. The page process loads every file at once, so memory is checked first. Room under
VET_ANALYSE_MIN_MB, or an OOM kill during the run, is `NoMemory`, a fault (S2's rule): the host is
short now and the next run tries again. A drop whose files are estimated too big for the room
(`page_estimate_mb`) gets a warning and no page, because retrying it every hour cannot help. A page
that fails any other way is a warning too, so one odd package cannot stop the drop. The SBOMs and
scans are still stored, and the records just have no `page` entry. The process gets only PATH, the
locale and HOME from the job, never its tokens.
Python 3.12, standard library only.
"""
import gzip
import os
import re
import shutil
import subprocess

import check_raw
import sbom
from clamscan import NoMemory, memory_room_mb, oom_kills
from sbom import ANALYSE_TIMEOUT
from tools import ToolError
from vuln_db import clean_env

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wd2l", "sbom_report.py")
_HEX = re.compile(r"[0-9a-f]{64}")
_DROP = re.compile(r"drop-[0-9]{8}-[0-9]+(-[a-z]+)?")
# (record kind, key in Analysis.files, stored name, where it goes). The order is the order in a record.
GZIPPED = (("sbom-spdx", "spdx", "spdx.json.gz"), ("sbom-cyclonedx", "cdx", "cyclonedx.json.gz"),
           ("vuln-scan", "grype", "grype.json.gz"))
# sbom_report.py loads every file of every view at once. Task 1 measured bootc's 209 MB grype JSON
# at about 1 GB to parse, so a grype file counts five times its size. SPDX, CycloneDX and the
# secret scan count once. The margin is room kept for the page process itself and the rest of the job.
# The page reads analyse.py's trimmed copy (`grype_page`) when there is one; it is a few MB, where
# the full JSON of two bootc platforms would need more than the job's cap.
GRYPE_WEIGHT = 5
PAGE_MARGIN_MB = 200
ORDER = ("sbom-spdx", "sbom-cyclonedx", "vuln-scan", "secret-scan", "page")


def scrub_paths(text, roots=()):
    """`sbom.scrub_paths`: `text` with each path of this job replaced by `<path>` (see there)."""
    return sbom.scrub_paths(text, roots)


class PageFailed(Exception):
    """sbom_report.py did not write a page (a crash, a bad exit or no answer in time)."""


def gz(src, dst, name):
    """Gzip `src` to `dst` with mtime 0 and `name` as the stored file name. -> sha256 of `dst`.

    The file is streamed, so a 200 MB scan never sits in memory. `dst` appears only when complete.
    """
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + ".part"
    try:
        with open(src, "rb") as fin, open(part, "wb") as raw:
            with gzip.GzipFile(filename=name, mode="wb", fileobj=raw, compresslevel=9, mtime=0) as z:
                shutil.copyfileobj(fin, z, 1 << 20)
        os.replace(part, dst)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return check_raw.sha256_of(dst)


def page_estimate_mb(analyses):
    """MB of memory the page process is expected to need for the subjects that get a view.

    The sum of the sizes on disk of the files each view gives the page (see `_page_grype`), with the
    grype file weighted GRYPE_WEIGHT times.
    """
    total = 0
    for a in analyses.values():
        if "spdx" in a.files and "cdx" in a.files:
            for path, weight in ((a.files["spdx"], 1), (a.files["cdx"], 1), (a.files.get("secrets"), 1),
                                 (_page_grype(a), GRYPE_WEIGHT)):
                if path:
                    total += weight * os.path.getsize(path)
    return total / (1 << 20)


def _page_grype(a):
    """The grype file the page reads: the trimmed copy if analyse.py wrote one, else the full JSON."""
    page = a.files.get("grype_page")
    return page if page and os.path.isfile(page) else a.files.get("grype")


def _intro(vuln_db):
    return ("Scanned against the vulnerability database of feed drop %s, built %s, %s days old when scanned. "
            "The scans ran offline." % (vuln_db["feed_drop"], vuln_db["built"], vuln_db["age_days"]))


def render_page(drop, analyses, vuln_db, out_path, os_rows, run=subprocess.run, timeout=ANALYSE_TIMEOUT, roots=()):
    """Run sbom_report.py over every subject that has an SBOM -> sha256 of the page at `out_path`.

    `analyses` is {sha256: Analysis}; each view is a subject's SPDX and CycloneDX, with its grype scan
    and its secret scan when it has them. `vuln_db` is the record block (feed drop, built, age_days)
    for the page's sentence. `os_rows` is the path of the JSON file of OS rows. `run` takes the argv
    and keyword arguments of subprocess.run (write_reports passes a memory-guarded one). `roots` are the job's
    folders, cut from the page process's error text. Raises PageFailed.
    """
    views = sorted((a.label, sha, a) for sha, a in analyses.items() if "spdx" in a.files and "cdx" in a.files)
    if not views:
        raise PageFailed("no subject has an SBOM")
    argv = ["python3", SCRIPT, "--out", out_path, "--title", "SBOMs and vulnerability scans: " + drop,
            "--intro", _intro(vuln_db)]
    for label, sha, a in views:
        argv += ["--view", sha, label, a.files["spdx"], a.files["cdx"]]
        for name, path in (("grype", _page_grype(a)), ("trivy", a.files.get("secrets"))):
            if path:
                argv += ["--scan", sha, "%s=%s" % (name, path)]
    env = clean_env(WD2L_OS_ROWS=os_rows, PYTHONDONTWRITEBYTECODE="1")  # no job tokens for code that parses hostile JSON
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    try:
        r = run(argv, env=env, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise PageFailed("no answer after %d seconds" % timeout)
    except OSError as err:
        raise ToolError("python3 cannot run the page (%s)" % type(err).__name__)
    if r.returncode != 0 or not os.path.isfile(out_path):
        if os.path.exists(out_path):
            os.remove(out_path)
        err = r.stderr.decode("utf-8", "replace") if isinstance(r.stderr, bytes) else str(r.stderr or "")
        raise PageFailed("sbom_report.py exited %d: %s" % (r.returncode, sbom._short(scrub_paths(err, roots))))
    return check_raw.sha256_of(out_path)


def write_reports(drop, analyses, branch_root, artifacts_root, min_mb, run=subprocess.run, room=memory_room_mb,
                  oom=oom_kills, timeout=ANALYSE_TIMEOUT, say=print):
    """Write the gzipped files, `secrets.json` and the page -> {sha256: [{kind, path, sha256, location}]}.

    Only subjects with files get a key. Each list is in the order of ORDER, and a subject that is in
    the page also lists the page. The page runs last, after the memory check (`min_mb` is
    VET_ANALYSE_MIN_MB). Low memory is NoMemory. Any other page failure is one `WARN PAGE_FAILED`
    line through `say`, and the records go without a page. A re-vet's old files are cleared by the caller.
    """
    if not _DROP.fullmatch(drop):
        raise ValueError("not a drop name")
    found = {}  # sha256 -> {kind: entry}
    rel_art = "reports/%s" % drop
    for sha in sorted(analyses):
        if not _HEX.fullmatch(sha):
            raise ValueError("not a sha256")
        files = analyses[sha].files
        entries = found.setdefault(sha, {})
        for kind, key, name in GZIPPED:
            if key in files:
                rel = "%s/%s/%s" % (rel_art, sha, name)
                digest = gz(files[key], os.path.join(artifacts_root, *rel.split("/")), name[:-len(".gz")])
                entries[kind] = {"kind": kind, "path": rel, "sha256": digest, "location": "artifacts"}
        if "secrets" in files:
            rel = "reports/%s/%s/secrets.json" % (drop, sha)
            dst = os.path.join(branch_root, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(files["secrets"], dst)
            entries["secret-scan"] = {"kind": "secret-scan", "path": rel, "sha256": check_raw.sha256_of(dst),
                                      "location": "branch"}
    viewed = [sha for sha, a in analyses.items() if "spdx" in a.files and "cdx" in a.files]
    if viewed:
        rows = next((a.files["os_rows"] for a in analyses.values() if "os_rows" in a.files), None)
        db = next((a.vuln_db for a in analyses.values() if a.vuln_db), None)
        have = room()
        if have < min_mb:  # the host is short of memory now: a fault, the next run tries again
            raise NoMemory("need %d MB, %d MB available" % (min_mb, have))
        guarded = sbom.guarded_run(run, min_mb, room, oom)  # and an OOM kill during the run is NoMemory too
        rel = "reports/%s/index.html" % drop
        out_path = os.path.join(branch_root, *rel.split("/"))
        need, usable = page_estimate_mb(analyses), have - PAGE_MARGIN_MB
        try:
            if rows is None or db is None:
                raise PageFailed("the analyses name no database or no OS rows")
            if need > usable:  # no host would do better: the same drop is too big every hour, so it is not a fault
                say("WARN PAGE_FAILED %s: too big for one page (%d MB, room %d MB)" % (drop, need, usable))
                return {sha: [e[k] for k in ORDER if k in e] for sha, e in found.items() if e}
            digest = render_page(drop, analyses, db, out_path, rows, guarded, timeout, (branch_root, artifacts_root))
        except PageFailed as err:
            say("WARN PAGE_FAILED %s no page: %s" % (drop, err))
        else:
            for sha in viewed:
                found[sha]["page"] = {"kind": "page", "path": rel, "sha256": digest, "location": "branch"}
    return {sha: [e[k] for k in ORDER if k in e] for sha, e in found.items() if e}
