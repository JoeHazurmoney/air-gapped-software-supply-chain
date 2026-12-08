"""One drop's SBOM and scan pass, one `Analysis` per image platform or RPM (story P1-F4-S5).

`Analysing` lives for one run. For each subject that is not rejected it stages the bytes (a
`skopeo copy` to an OCI layout, or the RPM and its payload tree), runs syft, grype and (for an
image) Trivy's secret scan, and keeps a small summary: coverage, counts, the High and Critical
findings, the secrets. No finding changes a verdict. This module never touches `combine()`.

Three endings, as in S2 and sbom.py:
- a tool that fails on one subject, or a staging that cannot finish (a cut or unreadable RPM
  payload, a bad header), marks that subject `failed` with a code. The drop still gets a verdict;
- a fault (low memory, a missing tool, a full disk, Nexus or the registry) passes through
  untouched. The drop gets no verdict and the next run tries again;
- no vulnerability database is `NoVulnDb`, a fault, but only for a drop that has something to scan.

Memory. A big image's grype JSON takes about a gigabyte to parse, and CPython keeps much of that
after the parse. So each subject's JSON is read once, in a short-lived child process, and boiled down
to the summary there. Only the summary comes back, and the child's memory returns to the kernel when
it exits, so Trivy's gate finds its room. Nothing in this process holds a raw document.
The SBOMs and the grype JSON stay on disk, under `root/analyse/<drop>/<sha256>/`,
for `reports.write_reports`, which stores them and renders the page. The page reads `grype-page.json`,
a trimmed copy the child writes beside the full JSON (see `page_copy_of`). Call `discard(drop)` after
that, or after a fault, to remove them.
Python 3.12, standard library only.
"""
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone

import checks
import reports
import sbom
import stage
import vuln_db
from clamscan import memory_room_mb, oom_kills
from drop_map import DROP, QRAW
from sbom import AnalysisFailed
from scan import clean_label

# vuln_gate sits beside sbom_report.py; the page imports it from there too. Appended, so no
# other module name is ever shadowed.
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wd2l"))
import vuln_gate  # noqa: E402

GATED_MAX = 500  # High and Critical findings kept in a record
SECRETS_MAX = 100  # secrets kept in a record (secrets.json keeps up to sbom.SECRETS_KEEP)
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "NEGLIGIBLE", "UNKNOWN")
GATED = ("CRITICAL", "HIGH")
OK, SKIPPED, FAILED = "ok", "skipped", "failed"
NOT_ANALYSED, REJECTED, STAGE_FAILED = "NOT_ANALYSED", "REJECTED", "STAGE_FAILED"
_TIME = "%Y-%m-%dT%H:%M:%SZ"
_DIST_TAG = re.compile(r"\.el([0-9]{1,3})(?![0-9])")  # `4.el10_0` and `1.el9` both say a major
_RPM_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]{0,190}\.rpm")


@dataclass
class Analysis:
    """What the pass found for one subject. The summary is small; the raw documents stay on disk.

    `status` is ok, skipped or failed, and `code` says why for the last two. `detail` is a short
    ASCII reason for the log. `kind` is image or rpm, and `label` names the subject for the page.
    `vuln_db` is the record block (`VulnDb.record`), or None for a skipped subject.
    `coverage` is [{distro, version, covered}] (strings and a bool; no distro is "" and "").
    `counts` has all six severities, or is {} when grype did not run. `gated` is at most GATED_MAX
    High and Critical findings as {id, package, version, severity, fix}, worst first, and
    `truncated` says if more were cut. `secrets` is at most SECRETS_MAX of {rule_id, category,
    target, line} (a missing text is "", a missing line is 0). `secrets_total` is how many are in
    `secrets.json`, which holds at most sbom.SECRETS_KEEP; `secrets_truncated` is True when Trivy
    found more than that (its own `Truncated` flag), so the total is then a lower bound.
    `files` maps spdx, cdx, grype, secrets and os_rows to paths on disk (the uncompressed files).
    `findings` is the full list in wd2l's `grype_findings` and `trivy_findings` shape, for S7. It
    lives in memory only and is never written.
    """
    status: str
    code: str | None = None
    detail: str = ""
    kind: str = ""
    label: str = ""
    vuln_db: dict | None = None
    coverage: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    gated: list = field(default_factory=list)
    truncated: bool = False
    secrets: list = field(default_factory=list)
    secrets_total: int = 0
    secrets_truncated: bool = False
    files: dict = field(default_factory=dict)
    findings: list = field(default_factory=list)


def _text(value):
    return clean_label(value) if isinstance(value, str) else ""


def _matches(doc):
    found = doc.get("matches") if isinstance(doc, dict) else None
    return [m for m in found if isinstance(m, dict)] if isinstance(found, list) else []


def _part(match, key):
    value = match.get(key)
    return value if isinstance(value, dict) else {}


def _severity(vuln):
    sev = str(vuln.get("severity", "")).upper()
    return sev if sev in SEVERITIES else "UNKNOWN"


def _grype_summary(doc, os_rows, distro, page_path=None):
    """Boil the parsed grype JSON down to the small summary. It runs in the grype child process (see
    `sbom.Grype.scan`), so the job never holds `doc`. Plain data only: it travels back as a pickle.
    With `page_path`, the child also writes the page's trimmed copy there (see `page_copy_of`)."""
    coverage, counts = coverage_of(doc, os_rows, distro), counts_of(doc)
    gated, truncated = gated_of(doc)
    try:
        findings = vuln_gate.grype_findings(doc)
    except (AttributeError, TypeError):
        raise AnalysisFailed("VULN_SCAN_FAILED",
                             "grype's JSON is not in a shape the findings reader accepts") from None
    if page_path:
        with open(page_path, "w", encoding="utf-8") as f:
            json.dump(page_copy_of(doc), f, separators=(",", ":"))
    return {"coverage": coverage, "counts": counts, "gated": gated, "truncated": truncated, "findings": findings}


def page_copy_of(grype_doc):
    """Only the grype fields the page reads: `vuln_gate.grype_findings` and `vuln_gate.coverage`.

    A bootc image's grype JSON is about 216 MB, and the page loads every view's files at once. Two
    bootc platforms in one drop would need about 2.2 GB, more than the job's cap. This copy is a few
    MB and gives the same page. The full JSON is still the one stored. Values are kept as grype wrote
    them, so the page sees what it would have seen in the full file.
    """
    matches = []
    for m in _matches(grype_doc):
        v, art = _part(m, "vulnerability"), _part(m, "artifact")
        vuln = {k: v[k] for k in ("id", "severity") if k in v}
        if isinstance(v.get("fix"), dict):
            vuln["fix"] = {k: v["fix"][k] for k in ("versions", "state") if k in v["fix"]}
        matches.append({"vulnerability": vuln, "artifact": {k: art[k] for k in ("name", "version", "type") if k in art}})
    d = grype_doc.get("distro")
    distro = {k: d[k] for k in ("name", "version") if k in d} if isinstance(d, dict) else d
    return {"distro": distro, "matches": matches}


def _apply_grype(a, summary):
    a.coverage, a.counts, a.gated, a.truncated, a.findings = (
        summary["coverage"], summary["counts"], summary["gated"], summary["truncated"], summary["findings"])


def counts_of(grype_doc):
    """Findings per severity, all six keys always. A severity grype does not say is UNKNOWN.

    A finding is counted once per vulnerability ID, package name and version, the same key the
    reviewer page's `vuln_gate.merge()` uses (an RPM epoch is ignored). A bootc image holds each
    file twice, at its path and as an ostree object, so grype matches one finding at two or more
    locations (#138). When the copies disagree on severity, the worse one counts, as in `merge()`.
    """
    worst = {}
    for m in _matches(grype_doc):
        vuln, art = _part(m, "vulnerability"), _part(m, "artifact")
        key = tuple(v if isinstance(v, str) else "" for v in (vuln.get("id"), art.get("name")))
        version = art.get("version")
        key += (vuln_gate.bare_version(version if isinstance(version, str) else ""),)
        sev = _severity(vuln)
        if key not in worst or SEVERITIES.index(sev) < SEVERITIES.index(worst[key]):
            worst[key] = sev
    counts = dict.fromkeys(SEVERITIES, 0)
    for sev in worst.values():
        counts[sev] += 1
    return counts


def gated_of(grype_doc):
    """-> (the High and Critical findings, truncated). Worst first, each once, at most GATED_MAX.

    `fix` is grype's fix state (`fixed`, `not-fixed`, `wont-fix`, `unknown`). Names come from the
    scanned image, so they are cleaned and cut before they can reach a record.
    """
    rows, seen = [], set()
    for m in _matches(grype_doc):
        vuln, art = _part(m, "vulnerability"), _part(m, "artifact")
        sev = _severity(vuln)
        if sev not in GATED:
            continue
        row = {"id": _text(vuln.get("id")), "package": _text(art.get("name")),
               "version": _text(art.get("version")), "severity": sev,
               "fix": _text(_part(vuln, "fix").get("state")) or "unknown"}
        key = tuple(row.values())
        if key not in seen:
            seen.add(key)
            rows.append(row)
    rows.sort(key=lambda r: (SEVERITIES.index(r["severity"]), r["id"], r["package"], r["version"]))
    return rows[:GATED_MAX], len(rows) > GATED_MAX


def coverage_of(grype_doc, os_rows, distro=None):
    """[{distro, version, covered}] from grype's own distro, or the `name:major` given for an RPM.

    Covered means the database's OS table lists that name and major version (aliases applied, see
    `vuln_db.os_rows`). No distro, or one the database lacks, is not covered. Trivy never counts:
    it runs only its secret scan. The decision is wd2l's `coverage()`, with the OS rows ours.
    """
    d = grype_doc.get("distro") if isinstance(grype_doc, dict) else None
    d = d if isinstance(d, dict) else {}
    name, version = d.get("name"), d.get("version")
    if not (isinstance(name, str) and name) and distro:
        name, _, version = distro.partition(":")
    name = name if isinstance(name, str) else ""
    version = version if isinstance(version, (str, int)) and not isinstance(version, bool) else ""
    covered = vuln_gate.coverage("grype", {"distro": {"name": name, "version": str(version)}}, os_rows)
    return [{"distro": _text(name), "version": _text(str(version)), "covered": bool(covered["os_packages"])}]


def _secrets_of(reduced):
    """-> (the first SECRETS_MAX secrets as record rows, how many reduce_trivy kept, whether it cut more)."""
    rows, total = [], 0
    for result in reduced.get("Results") or []:
        for s in result.get("Secrets") or []:
            total += 1
            if len(rows) < SECRETS_MAX:
                line = s.get("StartLine")
                rows.append({"rule_id": s.get("RuleID") or "", "category": s.get("Category") or "",
                             "target": result.get("Target") or "",
                             "line": line if isinstance(line, int) and not isinstance(line, bool) else 0})
    return rows, total, bool(reduced.get("Truncated"))


def _write_json(path, doc):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, sort_keys=True, indent=1)
        f.write("\n")


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


class Analysing:
    def __init__(self, nexus, registry, tools, picker, root, min_mb, el_distro, mode, ledger=None, *,
                 syft_cls=sbom.Syft, grype_cls=sbom.Grype, trivy_cls=sbom.TrivySecrets,
                 stage_db=vuln_db.stage, unpack=stage.unpack_rpm_tree, run=subprocess.run,
                 room=memory_room_mb, oom=oom_kills, free=None, clock=None):
        """`picker` is a vuln_db.VulnDbPicker, `ledger` the intake ledger (the database is staged from it).
        `min_mb` is VET_ANALYSE_MIN_MB, `el_distro` is VET_EL_DISTRO and `mode` is sbom.MODES. The
        keyword arguments are what tests replace: the tool classes, the database stage, the RPM unpack,
        subprocess.run, the memory readers, bytes free on the disk and the clock."""
        self.nexus, self.registry, self.tools, self.picker, self.ledger = nexus, registry, tools, picker, ledger
        self.root, self.min_mb, self.el_distro, self.mode = os.path.abspath(root), min_mb, el_distro, mode
        self._cls = {"syft": syft_cls, "grype": grype_cls, "trivy": trivy_cls}
        self._stage_db, self._unpack = stage_db, unpack
        self._run, self._room, self._oom = run, room, oom
        self._free = free or (lambda: shutil.disk_usage(self.root).free)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._dbs = {}  # feed drop -> VulnDb, staged once for the run
        self.vulndb = None  # the database the latest drop used, so the job can print its VULNDB line
        self._policy = None

    def note_verdict(self, drop, verdict):
        """Remember a verdict written in this run, so a later drop can use its grype database."""
        self.picker.note_verdict(drop, verdict)

    def discard(self, drop):
        """Remove the drop's files from disk, staged reports included. Call it once the reports are
        stored, or after a fault. The job calls it in a `finally`."""
        shutil.rmtree(self._drop_dir(drop), ignore_errors=True)

    def branch_root(self, drop):
        """Where `write_reports` stages the files that go on the vetting branch (the page and secrets.json)."""
        return os.path.join(self._drop_dir(drop), "branch")

    def write_reports(self, drop, analyses, artifacts_root, say=print):
        """`reports.write_reports` with this run's memory floor and tool runner -> {sha256: [report entries]}.

        The gzipped files go to `artifacts_root/reports/<drop>/`, and the page and secrets.json to
        `branch_root(drop)`, from where the job copies them into its clone only once the records are
        checked. A low-memory fault passes through. Everything stays under `discard`'s folder.
        """
        return reports.write_reports(drop, analyses, self.branch_root(drop), artifacts_root, self.min_mb,
                                     run=self._run, room=self._room, oom=self._oom, say=say)

    # ---- the pass ----

    def analyse_drop(self, drop, dm, ctx, items, vetted_at=None):
        """-> {subject sha256: Analysis}. `items` are the verdict's item dicts (path, kind, verdict, subjects, ...).

        A rejected item is skipped (REJECTED), and so is any kind that is not an image or an RPM
        (NOT_ANALYSED). Two subjects with the same sha256 are analysed once; an analysis beats
        a skip for the same bytes. The database is picked and staged only when there is something
        to analyse. `vetted_at` is the verdict's time, for the database's age; it defaults to now.
        """
        if not DROP.fullmatch(drop):
            raise ValueError("not a drop name")
        by_path = {i.path: i for i in dm.items}
        skipped, todo = {}, {}  # sha256 -> Analysis; sha256 -> (subject, item dict, dm item, kind)
        for it in sorted(items, key=lambda i: i["path"]):
            kind = self._kind(it, by_path.get(it["path"]))
            for s in it["subjects"]:
                sha = s["sha256"]
                if it["verdict"] == "rejected":
                    skipped.setdefault(sha, Analysis(SKIPPED, REJECTED, "the item was rejected"))
                elif kind is None:
                    skipped.setdefault(sha, Analysis(SKIPPED, NOT_ANALYSED, "only images and RPMs are analysed"))
                else:
                    todo.setdefault(sha, (s, it, by_path.get(it["path"]), kind))
        out = dict(skipped)
        if not todo:
            return out
        vetted_at = vetted_at or self._clock().strftime(_TIME)
        db = self._vulndb(drop, dm)
        os.makedirs(self._drop_dir(drop), exist_ok=True)
        os_rows = os.path.join(self._drop_dir(drop), "os-rows.json")
        _write_json(os_rows, sorted([n, m] for n, m in db.os))
        work = os.path.join(self.root, "tools")
        kw = {"mode": self.mode, "run": self._run, "room": self._room, "oom": self._oom}
        tool = {"syft": self._cls["syft"](work, self.min_mb, **kw),
                "grype": self._cls["grype"](work, self.min_mb, db.cache_dir, **kw),
                "trivy": self._cls["trivy"](work, self.min_mb, **kw)}
        for sha in sorted(todo):
            s, it, dm_item, kind = todo[sha]
            a = Analysis(OK, kind=kind, label=self._label(it, s, kind), vuln_db=db.record(vetted_at))
            a.files["os_rows"] = os_rows
            try:
                self._one(drop, ctx, a, s, it, dm_item, kind, tool, db)
            except AnalysisFailed as err:
                a.status, a.code, a.detail = FAILED, err.code, err.detail
            out[sha] = a
        return out

    @staticmethod
    def _kind(item, dm_item):
        """image, rpm, or None. An RPM is a file whose record says ecosystem rpm, with no supporting-file role.

        The record's ecosystem is a label from the DMZ, but a non-rejected item has passed
        S3's match, which refuses a record whose ecosystem differs from its catalog entry's.
        """
        if item["kind"] == "image":
            return "image"
        rec = dm_item.record if dm_item is not None else None
        if (item["kind"] == "file" and isinstance(rec, dict) and rec.get("ecosystem") == "rpm"
                and not rec.get("metadata_type") and item["path"].endswith(".rpm")):
            return "rpm"
        return None

    @staticmethod
    def _label(item, subject, kind):
        """The subject's name on the page. It starts with a word, so no tool takes it for a flag."""
        if kind == "image":
            return clean_label("image %s (%s)" % (item["path"], subject.get("platform") or "unknown"))
        return clean_label("rpm %s" % posixpath.basename(item["path"]))

    def _drop_dir(self, drop):
        return os.path.join(self.root, "analyse", drop)

    def _vulndb(self, drop, dm):
        """The database for this drop, staged once per feed drop. No usable one is NoVulnDb (a fault)."""
        feed_drop, subject = self.picker.pick(drop, dm, {})
        if feed_drop not in self._dbs:
            guarded = sbom.guarded_run(self._run, self.min_mb, self._room, self._oom)
            self._dbs[feed_drop] = self._stage_db(self.nexus, self.ledger, feed_drop, subject, None, self.root,
                                                  run=guarded, offline=sbom.offline_for(self.mode))
        self.vulndb = self._dbs[feed_drop]
        return self.vulndb

    # ---- one subject ----

    def _one(self, drop, ctx, a, subject, item, dm_item, kind, tool, db):
        sha = subject["sha256"]
        base = os.path.join(self._drop_dir(drop), sha)
        shutil.rmtree(base, ignore_errors=True)
        os.makedirs(base)
        staged = os.path.join(base, "stage")
        os.makedirs(staged)
        try:
            if kind == "image":
                source, oci_dir, distro = self._stage_image(item, sha, staged)
            else:
                source, oci_dir, distro = self._stage_rpm(ctx, dm_item, staged)
            made = tool["syft"].sbom(source, base, sbom.source_name(sha))
            a.files["spdx"], a.files["cdx"] = made["spdx"], made["cyclonedx"]
            page_copy = os.path.join(base, "grype-page.json")
            res = tool["grype"].scan(made["syft"], distro,
                                     reduce=lambda doc: _grype_summary(doc, db.os, distro, page_copy))
            _remove(made["syft"])  # only grype needed it
            _apply_grype(a, res["result"])
            a.files["grype"], a.files["grype_page"] = res["path"], page_copy
            if oci_dir:
                reduced = tool["trivy"].scan(oci_dir)
                # Trivy names the layout's folder here. That is a path of this job, so it is replaced.
                reduced["ArtifactName"] = "image sha256:" + sha
                path = os.path.join(base, "secrets.json")
                _write_json(path, reduced)
                a.files["secrets"] = path
                a.secrets, a.secrets_total, a.secrets_truncated = _secrets_of(reduced)
                a.findings += vuln_gate.trivy_findings(reduced)
        finally:
            shutil.rmtree(staged, ignore_errors=True)
            _remove(os.path.join(base, "syft.json"))
            if "spdx" not in a.files:  # syft did not finish: no half set of files is kept
                for name in ("spdx.json", "cdx.json"):
                    _remove(os.path.join(base, name))

    def _need_space(self, size):
        free = self._free()
        if free < size:
            raise OSError("NO_SPACE need %d bytes, %d free" % (size, free))

    def _stage_image(self, item, sha, staged):
        """Copy the platform image to an OCI layout by digest. -> (syft source, layout folder, no distro)."""
        repo = item.get("product_id")
        if not isinstance(repo, str) or not repo:
            raise AnalysisFailed(STAGE_FAILED, "the item names no product, so there is no image to copy")
        digest = "sha256:" + sha
        # A layout, then syft's and Trivy's unpacking: about twice the image, and S2's reserve.
        self._need_space(2 * stage.Stager._image_size(self.registry.inspect_raw(repo, digest))
                         + stage.SCAN_TEMP_RESERVE)
        if self._policy is None:
            self._policy = os.path.join(self.root, "analyse-policy.json")
            _write_json(self._policy, stage.POLICY)
        dest = os.path.join(staged, "oci")
        self.registry.copy_oci(repo, digest, dest, self._policy)
        return "oci-dir:" + dest, dest, None

    def _stage_rpm(self, ctx, dm_item, staged):
        """Fetch the RPM, unpack its payload beside it. -> (syft source, None, `name:major` or None).

        A payload cut at the size cap or not clean cpio gives a partial tree and so a wrong SBOM:
        that is STAGE_FAILED, never a smaller SBOM passed off as the whole.
        """
        self._need_space(self.nexus.size(QRAW, dm_item.qpath) + stage.SCAN_TEMP_RESERVE)
        local = checks.fetch(ctx, dm_item.path, dm_item.qpath, dm_item.sha256, dm_item.digests)
        name = posixpath.basename(dm_item.path)
        rpm = os.path.join(staged, name if _RPM_NAME.fullmatch(name) else "package.rpm")
        shutil.move(local, rpm)
        counts = self._unpack(rpm, os.path.join(staged, "tree"))
        if counts["cut"]:
            raise AnalysisFailed(STAGE_FAILED, "the RPM's payload is over the unpack limit, so the tree is partial")
        if counts["unreadable"]:
            raise AnalysisFailed(STAGE_FAILED, "the RPM's payload could not be read cleanly, so the tree may be partial")
        rc, stdout, _ = self.tools.run(["rpm", "-qp", "--qf", "%{RELEASE}", rpm])
        if rc != 0:
            raise AnalysisFailed(STAGE_FAILED, "rpm could not read the package header")
        tag = _DIST_TAG.search(stdout.decode("utf-8", "replace"))
        return "dir:" + staged, None, ("%s:%s" % (self.el_distro, tag.group(1)) if tag else None)
