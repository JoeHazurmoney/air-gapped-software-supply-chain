"""The vetting job's run (story P1-F4-S1): pick the loaded drops, check each one, write verdicts.

The intake job loads a drop into quarantine and records it as `loaded` in the ledger (the
`drops` branch of supply-chain/bundles). This job re-checks every loaded drop against vet-git01's
own `catalog` branch and writes one verdict file per drop to the `vetting` branch of the same
project: `vetting/<drop>.json`. It never writes to Nexus, and nothing moves out of quarantine.

A verdict file means "vetted". The drop is not picked again, even if its verdict is
`not-checkable`. To check a drop again after the catalog was fixed, run a pipeline with
`VET_AGAIN=<drop>`. A fault (Nexus 5xx, a tool that will not run, a full disk) writes no verdict
for that drop; the next run tries again. A failed check is a verdict, not a fault. A bug, or input
nobody expected, is logged as `ERROR BUG <drop> <exception type>`, writes no verdict, and the run goes on
to the next drop (it still exits 1 at the end).

Story P1-F4-S2 adds a malware scan. After the group checks, every item of a drop is scanned with
ClamAV (`scan.Scanning`), and the item's `malware-scan` check goes first in its list, so a
detection's code wins. The verdict records the database used in `scan_db`. Feed drops are vetted
first in a run, so a new database can serve the same run. A drop whose scan faults (`NO_SCAN_DB`,
`NO_MEMORY`) gets no verdict, and the next run tries again.

Story P1-F4-S3 adds a wait. While a catalog import is in review (a loaded `-catalog` drop with no
import record, or a record that is `mr-opened` and not merged), a newer drop that has a product the
catalog lacks, or one the import changes, is not vetted. It prints `WAIT` and writes nothing. After
`VET_CATALOG_WAIT_HOURS` it is vetted anyway. When the import's content is unknown (no record yet,
or a branch that cannot be read, is refused or is too big), every product counts as possibly
changed, so every newer drop waits until the cap. A catalog drop that cannot be told apart from a
merged one (the imports folder or `.dmz-import` is unreadable) means no wait.

Story P1-F4-S4 adds a vetting record for every file. A verdict item lists its `subjects` (the
files, images or archives it covers) and the `records` paths for them. Each record is built from the
verdict (`records.build`), checked against the schema in the reviewed catalog, and written in the
same commit as the verdict file: `records/sha256/<xx>/<sha256>/<drop>/<16 hex>.json`, where `<xx>` is the
first two digits of the hash. A record that fails its schema is
`ERROR BUG <drop> RecordInvalid at <field path> (<keyword>)` and nothing is written for that drop. The
line holds no value from the record. Every other bug prints its type only. A re-vet
removes the drop's old records first, so a drop that now fails its map check leaves none. After the
`OK` line the job prints `RECORDS <drop> <n>`.

Story P1-F4-S5 adds an SBOM and scan pass (`analyse.Analysing`). After the malware scan, every image
platform and RPM that is not rejected gets an SBOM, a vulnerability scan and (images) a secret scan.
Nothing it finds changes a verdict, and a tool that fails on one subject marks that subject `failed`
in its record and verdict item: the verdict is still what the checks said, and the promotion decision
(P1-F4-S7) reads the failure. A drop with images or RPMs and no usable vulnerability database is
`ERROR NO_VULN_DB`, a fault. The reports go to two places: the page and each image's `secrets.json` to the
`vetting` branch, in the same commit as the verdict and the records, and the gzipped SBOMs and scans
to the job's `artifacts/reports/` (kept 30 days). The job's own files (`Analysis.files`) are removed in
a `finally`, with any reports of a drop that was not committed, and no path of the job reaches a record,
a verdict or a log line. New lines: `INFO analysis ...` (the network mode), `VULNDB`, `ANALYSIS`, and
`PLAN <drop> - analyse <n>` in a dry run; `OK`, `SUMMARY` and `RECORDS` are as before.

Story P1-F4-S7 adds a promotion decision (`policy.decide`) for every subject, after the analysis and
before the records are built. A record gets its subject's `decision`. A verdict item gets one block for
the whole item: the worst result of its subjects and all their reasons (`policy.combine`). The policy
is `vuln-exceptions.json` at the root of the vetting project, read once per run, with the pipeline's
`CI_COMMIT_SHA` as the policy commit. A problem in that file is `WARN EXCEPTIONS <problem>` and makes
every analysed item need approval; it never faults the run. A new line, `DECISION <drop> auto=<n>
approval=<n> blocked=<n>` (items, not subjects), follows `RECORDS`. `CI_COMMIT_SHA` is a required variable.

After the drop loop, an issue bot (`issues.IssueBot`) opens one issue in the vetting project for each rejected
item in the verdict files of the last `VET_ISSUE_DAYS` days that has none. It needs `VET_ISSUE_TOKEN` and GitLab's
`CI_API_V4_URL` and `CI_PROJECT_ID`; a missing one is `ERROR BAD_CONFIG` and skips only the bot. A failure is
`ERROR ISSUE <drop> <why>`. Either one makes the exit code 1 and changes no verdict. Each issue opened
prints `ISSUE <drop> <hex8> opened #<iid>`, so the log shows what the bot did. That line never changes the
exit code. A dry run prints `PLAN ISSUE <drop> <hex8>` and calls nothing.

A `VET_AGAIN` run skips a file that is already promoted (#143). Promotion deletes the quarantine copy,
so the re-vet could not read it. The file counts as promoted when quarantine-raw no longer holds it and
approved-raw holds the same path (`sha256/<hex>/<name>`), which the vetting identity may read. A 404 alone
is never enough. The job prints `PROMOTED <hex12> already approved; not re-vetted`, leaves the file's record
as it is (it holds the approval), and lists the file under `skipped` in the verdict. The rest of the drop is
vetted as usual. The skipped file stays in the drop's map as context: a check that reads it (a repomd.xml, a
vendor listing) and the ClamAV database pick still find it, and read it from approved-raw. It gets no checks, scan
or analysis of its own. The hourly run never looks in approved-raw. Images and OpenShift archives are not skipped.

The catalog is read once at the start of the run, and its commit is written into every verdict,
so a verdict says which catalog it was checked against. Python 3.12, standard library plus PyYAML
and python3-jsonschema.
"""
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone

import jsonschema

import catalog
import checks
import check_ocp
import drop_map
import issues
import policy
import records
import reports as report_files
from analyse import Analysing, Analysis, NOT_ANALYSED, SKIPPED
from clamscan import NoMemory, memory_room_mb
from drop_map import ARAW, DROP, MapError, QRAW, SUMS
from gitrepo import GitBranch, GitError
from nexus import Nexus, NexusError
from registry import Registry
from scan import Scanning
from scan_db import DbPicker, NoScanDb
from tools import Tools, ToolError
from verdict import combine
from vuln_db import NoVulnDb, VulnDbPicker

SCHEMA = 1
_DATE = re.compile(r"^[0-9]{8}$")
# The branch of an import record. It is DMZ-written text that goes to `git clone --branch`, so it
# must be exactly what the catalog import makes. Used with fullmatch: `$` would allow a newline.
_IMPORT_BRANCH = re.compile(r"dmz/[0-9a-f]{12}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_IMAGE_PIN = re.compile(r".+@sha256:[0-9a-f]{64}")  # the schema's tools_image pattern, for a whole value
_DROP_PARTS = re.compile(r"^drop-([0-9]{8})-([0-9]+)")
_EL_DISTRO = re.compile(r"[a-z]+")
RAW_ONLY = ("-raw", "-feed", "-ocp")  # drop kinds with no image or RPM, so no analysis config is needed
ANALYSE_MODE = "unshare"  # sbom.MODES: syft and grype run in a fresh network namespace
MAX_MEM_WAIT_S = 3600  # the most VET_MEM_WAIT_S may be: one hour of the job's 3
PENDING_CLONE_SECONDS = 120
VET_ISSUE_DAYS = 14  # the issue bot checks the verdict files of this many days back (story P1-F4-S7)


class ConfigError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class NoSums(NexusError):
    """A loaded drop whose directory in quarantine-raw has no SHA256SUMS. A fault, every run."""


class DuplicateRecordPath(Exception):
    """Two records of one drop would go to the same file. A bug: the second would overwrite the first."""


@dataclass
class Config:
    dry_run: bool = False
    again: str | None = None
    since: str | None = None
    wait_hours: int = 168

    @classmethod
    def from_env(cls, env):
        dry = env.get("VET_DRY_RUN") or ""
        if dry not in ("true", "false", ""):
            raise ConfigError("BAD_CONFIG", "VET_DRY_RUN must be true, false or empty")
        again = env.get("VET_AGAIN") or None
        if again is not None and not DROP.match(again):
            raise ConfigError("BAD_CONFIG", "VET_AGAIN is not a drop name: %r" % again)
        since = env.get("VET_FROM") or None
        if since is not None and not _DATE.match(since):
            raise ConfigError("BAD_CONFIG", "VET_FROM must be eight digits, like 20261125: %r" % since)
        hours = env.get("VET_CATALOG_WAIT_HOURS") or "168"
        if not (hours.isascii() and hours.isdigit()):
            raise ConfigError("BAD_CONFIG", "VET_CATALOG_WAIT_HOURS must be digits, like 168: %r" % hours)
        return cls(dry == "true", again, since, int(hours))


def _clean(text):
    # Copied from lab/seed/intake/bin/intake_drop.py (story P1-F3-S2), which this job cannot
    # import. The text can come from a record or a tool: it must not forge an `OK ...` line.
    return str(text).replace("\r", " ").replace("\n", " ")


def _say(text):
    print(_clean(text))


def select(ledger, vetted, cfg):
    """The drops to vet: `-feed` drops first, then the rest, each in name order.

    A feed drop that is vetted first can serve as the database for the rest of the same run.
    `ledger` maps a drop name to its record.
    """
    if cfg.again:
        rec = ledger.get(cfg.again)
        if cfg.again.endswith("-catalog"):
            raise ConfigError("BAD_CONFIG", "VET_AGAIN %s is a catalog drop; the catalog is reviewed by merge request" % cfg.again)
        if not isinstance(rec, dict) or rec.get("status") != "loaded":
            raise ConfigError("BAD_CONFIG", "VET_AGAIN %s is not a loaded drop in the ledger" % cfg.again)
        return [cfg.again]
    out = []
    for name in sorted(ledger):
        rec = ledger[name]
        if not isinstance(rec, dict) or rec.get("status") != "loaded":
            continue
        if not DROP.match(name) or name.endswith("-catalog") or name in vetted:
            continue  # catalog drops are reviewed by merge request, not here
        if cfg.since and name[5:13] < cfg.since:
            continue  # the old test drops
        out.append(name)
    return [n for n in out if n.endswith("-feed")] + [n for n in out if not n.endswith("-feed")]


def drop_key(name):
    """`(<yyyymmdd>, <id as a number>)` of a drop name, so drop 10 sorts after drop 9."""
    m = _DROP_PARTS.match(name)
    return (m.group(1), int(m.group(2)))


def _newest_catalog_drop(ledger):
    """The name of the newest loaded `-catalog` drop in the ledger, or None."""
    names = [n for n, rec in ledger.items() if DROP.match(n) and n.endswith("-catalog")
             and isinstance(rec, dict) and rec.get("status") == "loaded"]
    return max(names, key=drop_key) if names else None


def pending_import(ledger, imports, baseline):
    """The catalog import still in review, as `{"drop", "branch"}`, or None.

    Only the newest loaded catalog drop counts. It is pending when it has no import record yet, or
    its record is `mr-opened` and the DMZ commit it brought is not the one `.dmz-import` on main
    names (the merge request is not merged). `branch` is None when there is no record.
    """
    drop = _newest_catalog_drop(ledger)
    if drop is None:
        return None
    rec = imports.get(drop)
    if rec is None:
        return {"drop": drop, "branch": None}
    if isinstance(rec, dict) and rec.get("status") == "mr-opened" and rec.get("dmz_commit") != baseline:
        return {"drop": drop, "branch": rec.get("branch")}
    return None


def changed_entries(main_entries, branch_entries):
    """The ids of entries the import branch adds, removes or changes."""
    return {i for i in set(main_entries) | set(branch_entries) if main_entries.get(i) != branch_entries.get(i)}


def _wait_applies(drop, pending, cfg):
    return pending is not None and not cfg.again and drop_key(drop) >= drop_key(pending["drop"])


def _past_cap(ledger_rec, now, cfg):
    """True once the drop has waited the cap. A missing, unreadable or future `handled_at` counts as past it."""
    try:
        at = datetime.strptime(ledger_rec["handled_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return True
    elapsed = (now - at).total_seconds()
    return elapsed < 0 or elapsed >= cfg.wait_hours * 3600


def should_wait(drop, ledger_rec, product_ids, entries, pending, changed, now, cfg):
    """True when the drop must wait for the catalog import in review.

    `product_ids` are the drop's product ids, with no None in them. The drop waits when it has a
    product the catalog does not know yet, or one the import changes. `changed` None means the
    import is unknown (no record, or a branch that could not be read): then every product counts
    as possibly changed (Taylor, 2026-11-27), so a drop with any product waits. After
    `cfg.wait_hours` it stops waiting, prints `WARN CATALOG_WAIT_OVER <drop>`, and is vetted.
    """
    if not _wait_applies(drop, pending, cfg):
        return False
    if not any(changed is None or p not in entries or p in changed for p in product_ids):
        return False
    if _past_cap(ledger_rec, now, cfg):
        _say("WARN CATALOG_WAIT_OVER %s" % drop)
        return False
    return True


def make_wait(nexus, ledger, entries, pending, changed, now, cfg):
    """`wait(drop)`: the name of the catalog drop in review when `drop` must wait for it, else None.

    It reads the drop's records and index (not its files) for the product ids. A drop whose map
    is bad does not wait, so its vetting gives the proper failed `drop_check`. A Nexus fault passes.
    """
    def wait(drop):
        if not _wait_applies(drop, pending, cfg):
            return None
        rec = ledger[drop]
        try:
            # No SHA256SUMS is vet_drop's own fault (ERROR NO_SUMS), so it is not read here.
            if not nexus.head(QRAW, "drops/%s/%s" % (drop, SUMS)):
                return None
            dm = drop_map.read_drop(nexus, drop, rec.get("sums_sha256"))
        except MapError:
            return None
        ids = {i.product_id for i in dm.items if i.product_id is not None}
        return pending["drop"] if should_wait(drop, rec, ids, entries, pending, changed, now, cfg) else None
    return wait


def _warn_input(err):
    # The type only: the text could carry DMZ-written content, and it could forge a log line.
    _say("WARN CATALOG_WAIT_INPUT no wait: %s" % type(err).__name__)


def _warn_unknown(why):
    """The import branch cannot be used: every newer drop waits until the cap (see should_wait)."""
    _say("WARN CATALOG_WAIT_INPUT cannot read the import, so newer drops wait for it up to the cap: %s" % why)


def _load_pending_entries(root):
    """The entries of the cloned import branch. A symlink anywhere on the way, or a tree too big, is refused.

    The branch is DMZ-written, so its size is checked before any file is parsed.
    """
    entries_dir = os.path.join(root, "catalog", "entries")
    paths = [os.path.join(root, "catalog"), entries_dir]
    paths += [os.path.join(entries_dir, n) for n in os.listdir(entries_dir)]
    if any(os.path.islink(p) for p in paths):
        raise catalog.CatalogError("the import branch has a symlink under catalog/entries")
    catalog.check_size(entries_dir)
    return catalog.load(entries_dir)


def _pending_inputs(cat, drops, ledger, tmp, env, cafile, entries):
    """`(pending, changed)` for the run.

    `changed` None means the import's content is unknown, and every newer drop then waits (up to
    the cap): there is no record yet, or the branch name is bad, or the branch cannot be cloned,
    is too big or cannot be parsed. If the imports folder or `.dmz-import` cannot be read, there
    is no way to tell whether the catalog drop is still in review, so it is `(None, None)` and
    nothing waits.

    Everything here reads DMZ-written content, and a parser can raise more than its own error
    type (a deeply nested file gives RecursionError). So the reads catch Exception: a crash here
    would stop every run until the merge request closes.
    """
    if _newest_catalog_drop(ledger) is None:
        return None, None
    try:
        imports = drops.read_json_dir("imports")
        text = cat.read_text(".dmz-import")
    except Exception as err:
        # Without the imports or the baseline we cannot tell a pending import from a merged one,
        # and a merged one has nothing to wait for. So no wait, and one WARN.
        _warn_input(err)
        return None, None
    baseline = None if text is None else text.strip()
    if baseline is not None and not _COMMIT.fullmatch(baseline):
        _say("WARN CATALOG_WAIT_INPUT no wait: .dmz-import is not a commit id")
        return None, None
    try:
        pending = pending_import(ledger, imports, baseline)
    except Exception as err:
        _warn_input(err)
        return None, None
    if pending is None:
        return None, None
    branch = pending["branch"]
    if branch is None:
        return pending, None  # no import record yet: its content is unknown, so newer drops wait
    if not isinstance(branch, str) or not _IMPORT_BRANCH.fullmatch(branch):
        _warn_unknown("the record's branch name is not one the import makes")
        return pending, None
    try:
        other = GitBranch(os.path.join(tmp, "catalog-pending"), env["CATALOG_URL"], "gitlab-ci-token",
                          env["CI_JOB_TOKEN"], cafile, branch)
        other.clone(timeout=PENDING_CLONE_SECONDS)
        branch_entries = _load_pending_entries(os.path.join(tmp, "catalog-pending"))
        return pending, changed_entries(entries, branch_entries)
    except Exception as err:
        _warn_unknown(type(err).__name__)
        return pending, None


def _now(now):
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _promoted(nexus, item):
    """True when a file item was promoted: quarantine-raw no longer holds it and approved-raw holds the same path.

    Promotion moves a file and deletes its quarantine copy, and the approved copy has the same path
    (`sha256/<hex>/<name>`, so the hash is in it). A file in both places is not promoted yet (the
    move is half done), so it is vetted as usual. Only a clean 404 counts as "not there"; any other
    answer from Nexus raises NexusError, which is a fault. Images and OpenShift archives are not
    asked about: the vetting identity has no read on approved-docker, and an archive has no copy in
    approved-raw.
    """
    if item.kind != "file" or not item.qpath:
        return False
    return not nexus.head(QRAW, item.qpath) and nexus.head(ARAW, item.qpath)


def _prior_items(prior):
    """{path: item} from an earlier verdict of the drop: its `items` and its `skipped` entries."""
    if not isinstance(prior, dict) or (prior.get("drop_check") or {}).get("result") != "passed":
        return {}
    found = {}
    for key in ("skipped", "items"):
        listed = prior.get(key)
        for i in (listed if isinstance(listed, list) else []):
            if isinstance(i, dict) and isinstance(i.get("path"), str):
                found[i["path"]] = i
    return found


def _skipped_entry(item, drop, old):
    """The verdict's `skipped` entry for a promoted file.

    It names the file's product and, from the drop's earlier verdict (`old`) when the same bytes were
    there, its verdict, checks and catalog match. A later drop reads them to pick this drop's database
    (scan_db.files_from_verdict, vuln_db.subject_from_verdict), as it would from `items`.
    """
    out = {"path": item.path, "kind": item.kind, "sha256": item.sha256, "product_id": item.product_id,
           "records": [records.path_for(drop, s) for s in records.subjects(item)]}
    before = old.get(item.path)
    if before and before.get("sha256") == item.sha256:
        out.update({k: before[k] for k in ("verdict", "checks", "catalog_match") if k in before})
    return out


def vet_drop(drop, ledger_rec, entries, ctx_factory, env, now, catalog_commit="", analyses=None, *,
             skip_promoted=False, prior=None):
    """The verdict file (a dict) for one drop. Faults (NexusError, ToolError, OSError) pass through.

    `ctx_factory()` gives a checks.Ctx with its own empty workdir; this removes it at the end.
    When the ctx has `analyse`, the SBOM and scan pass runs after the malware scan. Each item then
    carries `analysis`: {subject sha256: summary} (no `gated`, no `secrets`), and `analyses`, if
    given, is filled with {sha256: analyse.Analysis} for the caller. The pass never changes a verdict.

    With `skip_promoted` (a `VET_AGAIN` run), a file that is already promoted (`_promoted`) is not
    vetted. It prints `PROMOTED <hex12> already approved; not re-vetted` and is listed in `skipped`
    (only when there is one) with the paths its records would have, which the caller leaves alone.
    It stays in the drop's map, marked `skipped`, as context: the other items' checks read it (a
    repomd.xml, a vendor listing) and the database pick counts it, from approved-raw. It has no checks
    of its own, no scan, no SBOM pass and no place in `items` or `summary`. `prior` is the drop's
    earlier verdict, if any; a skipped file's entry carries its old checks from there.
    """
    ctx = ctx_factory()
    out = {"schema": SCHEMA, "drop": drop, "vetted_at": _now(now),
           "pipeline_url": env.get("CI_PIPELINE_URL", ""), "catalog_commit": catalog_commit,
           "tools": [], "tools_image": env.get("VET_TOOLS_IMAGE", ""),
           "drop_check": {"result": "passed"}, "items": [],
           "summary": {"passed": 0, "rejected": 0, "not-checkable": 0}}
    try:
        out["tools"] = ctx.tools.versions()
        if not ctx.nexus.head(QRAW, "drops/%s/%s" % (drop, SUMS)):
            raise NoSums("drops/%s/%s is not in quarantine-raw" % (drop, SUMS))
        ctx.dm = drop_map.read_drop(ctx.nexus, drop, ledger_rec.get("sums_sha256"))
        if skip_promoted:
            skipped = [i for i in ctx.dm.items if _promoted(ctx.nexus, i)]
            if skipped:
                old = _prior_items(prior)
                out["skipped"] = []
                for item in skipped:
                    item.skipped = True  # context only from here on (checks.fetch reads it from approved-raw)
                    _say("PROMOTED %s already approved; not re-vetted" % item.sha256[:12])
                    entry = _skipped_entry(item, drop, old)
                    item.prior_verdict = entry.get("verdict")  # the database pick reads it (scan_db)
                    out["skipped"].append(entry)
        groups = {}
        for item in ctx.dm.items:
            groups.setdefault(item.product_id, []).append(item)
        results = {}
        for product_id in sorted(groups, key=lambda p: (p is None, str(p))):
            results.update(checks.check_group(product_id, groups[product_id], entries, ctx))
        if ctx.scan is None:
            raise ToolError("no scanner is configured")
        scans, db = ctx.scan.scan_drop(drop, ctx.dm, ctx, results)
        out["scan_db"] = db.record(out["vetted_at"])
        items = []
        for item in ctx.dm.items:
            if item.skipped:
                continue
            cs = [scans[item.path]] + list(results[item.path])  # the scan's code wins a tie
            verdict, code = combine(cs)
            out["summary"][verdict] += 1
            # The match goes on the item only for a file that is not rejected, whatever else passed.
            found = cs[-1].match if verdict != "rejected" else None
            subs = records.subjects(item)
            items.append({"path": item.path, "kind": item.kind, "sha256": item.sha256,
                          "product_id": item.product_id, "record_path": item.record_path,
                          "checks": [c.to_json() for c in cs], "verdict": verdict, "code": code,
                          "catalog_match": found, "subjects": subs,
                          "records": [records.path_for(drop, s) for s in subs],
                          "notes": list(check_ocp.NOTES) if item.kind == "ocp" else []})
        out["items"] = sorted(items, key=lambda i: i["path"])
        if ctx.analyse is not None:
            found = ctx.analyse.analyse_drop(drop, ctx.dm, ctx, out["items"], vetted_at=out["vetted_at"])
            for i in out["items"]:
                i["analysis"] = {s["sha256"]: records.analysis_summary(found[s["sha256"]]) for s in i["subjects"]}
            if analyses is not None:
                analyses.update(found)
            ctx.analyse.note_verdict(drop, out)
        ctx.scan.note_verdict(drop, out)
    except MapError as err:
        # The drop's map is not what the intake recorded. That is a verdict, not a fault.
        out["drop_check"] = {"result": "failed", "code": err.code, "message": err.message,
                             "paths": err.paths}
        out.pop("scan_db", None)  # a failed drop check has no items and was not scanned
        out["items"] = []
        out["summary"] = {"passed": 0, "rejected": 0, "not-checkable": 0}
        if analyses is not None:
            analyses.clear()  # a drop whose map changed mid-run has no analysis
    finally:
        shutil.rmtree(ctx.workdir, ignore_errors=True)
    return out


def _fault_line(drop, err):
    text = str(err)
    if isinstance(err, NoSums):
        return "ERROR NO_SUMS %s %s; this drop faults every run until someone looks at it" % (drop, text)
    if isinstance(err, NoScanDb):
        code = "NO_SCAN_DB"
    elif isinstance(err, NoVulnDb):
        code = "NO_VULN_DB"
    elif isinstance(err, NoMemory):
        code = "NO_MEMORY"
    elif isinstance(err, ToolError):
        code = "TOOL"
    elif isinstance(err, NexusError):
        code = "NEXUS"
    elif text.startswith("NO_SPACE"):
        code, text = "NO_SPACE", text[len("NO_SPACE"):].strip()
    else:
        code = "NO_SPACE" if getattr(err, "errno", None) == 28 else "IO"
    return "ERROR %s %s %s" % (code, drop, text)


def _scandb_line(drop, db):
    """`SCANDB <drop> <feed drop> daily <version>, <age> days`: the database this drop was scanned with."""
    daily = next((f for f in db.get("files", []) if f.get("name") == "daily.cvd"), None)
    if daily is None:
        return "SCANDB %s %s no daily.cvd" % (drop, db.get("feed_drop"))
    return "SCANDB %s %s daily %s, %s days" % (drop, db.get("feed_drop"), daily.get("version"), db.get("age_days"))


def _vulndb_line(db):
    """`VULNDB <feed drop> built <date> age <n>d`: the vulnerability database the analysis used."""
    return "VULNDB %s built %s age %sd" % (db["feed_drop"], str(db["built"])[:10], db["age_days"])


def _analysis_lines(drop, analyses, roots=()):
    """The `ANALYSIS` line, and a WARN for each failed subject. Counts are per subject (one per sha256).

    A failed subject is counted as failed and never as ok. The WARN gives the code and the tool's
    short reason with every path of the job taken out.
    """
    n = {"ok": 0, "failed": 0, "skipped": 0}
    lines = []
    for sha in sorted(analyses):
        a = analyses[sha]
        n[a.status] += 1
        if a.status == "failed":
            why = report_files.scrub_paths(a.detail, roots)
            lines.append("WARN ANALYSIS_FAILED %s %s %s%s" % (drop, sha[:12], a.code, ": " + why if why else ""))
    return ["ANALYSIS %s ok=%d failed=%d skipped=%d" % (drop, n["ok"], n["failed"], n["skipped"])] + lines


def _mode_line(mode):
    if mode == "unshare":
        return "INFO analysis network: syft and grype run in a fresh network namespace (unshare), and with their own offline switches"
    return "INFO analysis network: no network namespace (fallback); syft and grype run on their own offline switches only"


def _hide(text, roots):
    """`text` with each folder of the job named in `roots` replaced by `<job>`, so a fault line names no job path."""
    for root in sorted(filter(None, roots), key=len, reverse=True):
        text = text.replace(root, "<job>")
    return text


def memory_line(meminfo="/proc/meminfo", cgroup="/sys/fs/cgroup"):
    """`INFO memory cap <n> MB, available <m> MB`: live proof that the job's memory cap took effect.

    <n> is the cgroup's memory.max in MB, or `none` with no cap. <m> is the room the scan has.
    """
    cap = ""
    try:
        with open(os.path.join(cgroup, "memory.max"), encoding="ascii") as f:
            cap = f.read().strip()
    except (OSError, ValueError):
        pass
    shown = str(int(cap) // 1048576) if cap.isdigit() else "none"
    return "INFO memory cap %s MB, available %d MB" % (shown, memory_room_mb(meminfo, cgroup))


def _counts(v):
    s = v["summary"]
    return "%d passed, %d rejected, %d not-checkable" % (s["passed"], s["rejected"], s["not-checkable"])


def _restore(vbranch):
    """Put the clone back to what it was cloned at. None when done, or the GitError when git failed."""
    try:
        vbranch.restore()
    except GitError as err:
        return err
    return None


def _holds_analysable(v):
    """True if a verdict has an item that the SBOM and scan pass would take: an image, or an `.rpm` file.

    A rejected item is not analysed, so it does not count. This reads the content, never the drop's
    name: the DMZ picks the name, and a `-raw` drop can hold an image.
    """
    return any(i["verdict"] != "rejected" and (i["kind"] == "image" or i["path"].endswith(".rpm"))
               for i in v["items"])


def _unanalysed(item):
    """What a subject with no analysis result counts as: a skip when its item could never be analysed, else None.

    The test is the one `_holds_analysable` uses. `policy.decide` treats None as ANALYSIS_FAILED, so an image
    or an RPM that lost its analysis needs a person, and a raw or feed file does not.
    """
    if item["kind"] == "image" or item["path"].endswith(".rpm"):
        return None
    return Analysis(SKIPPED, NOT_ANALYSED, "only images and RPMs are analysed")


def decide_items(v, analyses, pol, dcfg, now):
    """Decide every subject of the verdict `v`. -> {(item path, subject sha256): the record's `decision` block}.

    Each subject is decided with its own analysis (`analyses` is {sha256: Analysis}). Each item of `v` gets
    a `decision` too: the combined block of its subjects, with the same policy commit, file hash and time.
    An item with no subjects is decided once, with no analysis, so every item has a decision.
    """
    out = {}
    for item in v["items"]:
        found = []
        for sub in item["subjects"]:
            sha = sub["sha256"]
            d = policy.decide(item, analyses[sha] if sha in analyses else _unanalysed(item), pol, dcfg)
            out[(item["path"], sha)] = d.record(pol, now)
            found.append(d)
        if not found:
            found.append(policy.decide(item, _unanalysed(item), pol, dcfg))
        item["decision"] = policy.combine(found).record(pol, now)
    return out


def _decision_line(drop, v):
    """`DECISION <drop> auto=<n> approval=<n> blocked=<n>`: the verdict's items by result."""
    n = {policy.AUTO: 0, policy.APPROVAL: 0, policy.BLOCKED: 0}
    for item in v["items"]:
        n[item["decision"]["result"]] += 1
    return "DECISION %s auto=%d approval=%d blocked=%d" % (drop, n[policy.AUTO], n[policy.APPROVAL], n[policy.BLOCKED])


def _db_os(analyse, analyses):
    """The OS rows of the vulnerability database this drop's analysis used, or an empty set.

    The pass holds the database of its latest drop (`Analysing.vulndb`). It is this drop's only when one of
    the drop's analyses names the same feed drop, so a drop that analysed nothing never borrows another's.
    """
    db = next((a.vuln_db for a in analyses.values() if a.vuln_db), None)
    held = getattr(analyse, "vulndb", None)
    if db is None or held is None or held.feed_drop != db["feed_drop"]:
        return frozenset()
    return held.os


def _run_policy(env, now):
    """The run's `policy.Policy`, read once from `$CI_PROJECT_DIR/vuln-exceptions.json` with today's UTC date.

    Each problem in the file is one `WARN EXCEPTIONS` line, in full. A problem never faults the run: the
    policy then has no exceptions, and every analysed item needs approval (EXCEPTIONS_PROBLEM).
    """
    path = os.path.join(env.get("CI_PROJECT_DIR") or os.getcwd(), policy.EXCEPTIONS_FILE)
    commit = env.get("CI_COMMIT_SHA", "")
    try:
        pol = policy.load_policy(path, now.astimezone(timezone.utc).date().isoformat(), commit)
    except Exception as err:  # load_policy should never raise on the file; a bug in it must not stop vetting
        pol = policy.Policy([], ["%s could not be checked (%s)" % (policy.EXCEPTIONS_FILE, type(err).__name__)],
                            None, commit)
    for problem in dict.fromkeys(pol.problems):  # each problem once, in order
        _say("WARN EXCEPTIONS %s" % problem)
    return pol


def _needs_analysis(drop):
    """True for a drop that may hold images or RPMs: anything but a raw, feed or OpenShift drop."""
    return not drop.endswith(RAW_ONLY)


def run(names, ledger, entries, catalog_commit, vbranch, ctx_factory, env, now, cfg, memory_line=None,
        wait=None, *, validate, pipeline, analyse=None, artifacts_root=None, tmp=None, issue_step=None,
        prior=None):
    """Vet each drop, write its verdict file and its records, push them. Returns the exit code.

    `validate(record)` raises records.RecordInvalid for a record that does not fit the schema, and
    `pipeline` is the `records.run_info` block. Both are needed: they are keyword-only.

    `memory_line()`, when given, makes the one `INFO memory cap` line, printed before the first drop.
    A tool fault in it is skipped: the scan reports the same fault for each drop.
    `wait(drop)`, when given, returns the catalog drop in review if `drop` must wait for it, else
    None. A waiting drop prints a `WAIT` line, in a dry run too, and nothing is written for it.

    `analyse` is the run's analyse.Analysing (the same one the ctx carries) and `artifacts_root` is
    the folder the job keeps as artifacts. With them, a drop's reports are written before its records
    are built: the gzipped files straight to `artifacts_root/reports/<drop>/`, the page and
    secrets.json to a staging folder that is copied into the clone only after every record is
    valid. In a `finally`, the drop's job files are discarded, and its artifact reports too unless
    the commit was pushed, so a fault leaves nothing behind. A dry run analyses but writes no reports.

    The verdict file, the drop's records and its branch reports go in one commit. A failed commit
    or push stops the run: the clone keeps its local commit, and the next push would carry it. A
    failed local write only restores the clone and counts that drop as failed.

    `prior`, when given, is {drop: its verdict as it was before this run}. A re-vet that skips a promoted
    file carries the file's old checks from it into `skipped` (see `vet_drop`).

    `issue_step()`, when given, is the issue bot (story P1-F4-S7). It runs once, after the last drop and before
    `SUMMARY`, whether or not some drops failed, and returns log lines. An `ERROR` line in them makes the exit
    code 1 and changes nothing else: the verdicts are already pushed. A run that stopped on a ledger fault
    returns before it, and the next run does it.
    """
    done = failed = waiting = 0
    seen_db = set()
    roots = [analyse.root if analyse is not None else None, artifacts_root, getattr(vbranch, "workdir", None), tmp]
    if memory_line is not None and names:
        try:
            _say(memory_line())
        except ToolError:
            pass
    if analyse is not None and names:
        _say(_mode_line(analyse.mode))
    pol = _run_policy(env, now) if names else None  # once for the run, not once per drop
    for drop in names:
        kept = False  # set once the commit is pushed; until then the artifact reports are not wanted
        try:
            try:
                in_review = wait(drop) if wait is not None else None
                if in_review:
                    _say("WAIT %s catalog %s in review" % (drop, in_review))
                    waiting += 1
                    continue
                analyses = {}
                v = vet_drop(drop, ledger[drop], entries, ctx_factory, env, now, catalog_commit, analyses,
                             skip_promoted=bool(cfg.again), prior=(prior or {}).get(drop))
                if analyse is None and _holds_analysable(v):
                    # The drop's name said raw, feed or OpenShift, but it holds an image or an RPM. It must
                    # not be vetted with no analysis and no line saying so: nothing is written, and the
                    # next run tries again once the variables are set.
                    _say("ERROR BAD_CONFIG %s holds an image or an RPM, but VET_ANALYSE_MIN_MB and VET_EL_DISTRO "
                         "are not set; no verdict is written" % drop)
                    failed += 1
                    continue
                files = None
                if analyse is not None and not cfg.dry_run and any(a.status != "skipped" for a in analyses.values()):
                    files = _write_reports(drop, analyses, analyse, artifacts_root)
                dcfg = {"db_os": _db_os(analyse, analyses), "el_distro": env.get("VET_EL_DISTRO") or ""}
                decisions = decide_items(v, analyses, pol, dcfg, now)
                recs = records.build(v, pipeline, analyses, files, decisions)
                paths = [path for path, _ in recs]
                if len(set(paths)) != len(paths):
                    raise DuplicateRecordPath(drop)
                for _, rec in recs:
                    validate(rec)
            except (NexusError, ToolError, OSError) as err:
                _say(_hide(_fault_line(drop, err), roots))
                failed += 1
                continue
            except Exception as err:
                # A bug, or input the checks did not expect. One drop must not stop the others, so no
                # verdict is written and the next run tries again. The type only: the message could
                # carry text from the DMZ.
                if isinstance(err, records.RecordInvalid):
                    # Safe to print: the field path and the schema keyword hold no value from the record.
                    _say("ERROR BUG %s RecordInvalid at %s (%s)" % (drop, err.where, err.keyword))
                else:
                    _say("ERROR BUG %s %s" % (drop, type(err).__name__))
                failed += 1
                continue
            if "scan_db" in v:
                _say(_scandb_line(drop, v["scan_db"]))
            if analyses:
                db = next((a.vuln_db for a in analyses.values() if a.vuln_db), None)
                if db is not None and db["feed_drop"] not in seen_db:
                    seen_db.add(db["feed_drop"])
                    _say(_vulndb_line(db))
                for line in _analysis_lines(drop, analyses, roots):
                    _say(line)
            if cfg.dry_run:
                if v["drop_check"]["result"] != "passed":
                    _say("PLAN %s - rejected %s" % (drop, v["drop_check"]["code"]))
                for i in v["items"]:
                    _say("PLAN %s %s %s %s" % (drop, i["path"], i["verdict"], i["code"] or "-"))
                if analyse is not None:
                    _say("PLAN %s - analyse %d" % (drop, sum(1 for a in analyses.values() if a.status != "skipped")))
                _say("PLAN %s - records %d" % (drop, len(recs)))
                done += 1
                continue
            try:
                # A re-vet replaces the old records in the same commit. A promoted file it skipped keeps its
                # record: that record holds the approval, and the file was not vetted again (#143).
                # Only a record the branch has is listed: the approved path holds a hash and a file name, so a file
                # promoted from another drop looks promoted here too, and this drop may never have had a record.
                for s in v.get("skipped", ()):
                    s["records"] = [p for p in s["records"] if vbranch.read_text(p) is not None]
                keep_records = [p for s in v.get("skipped", ()) for p in s["records"]]
                if keep_records:
                    vbranch.clear_records(drop, keep=keep_records)
                else:
                    vbranch.clear_records(drop)
                if analyse is not None:
                    vbranch.clear_reports(drop)  # and the old page and secret scans
                vbranch.write_json("vetting/%s.json" % drop, v)
                for path, rec in recs:
                    vbranch.write_json(path, rec)
                for rel in sorted({e["path"] for listed in (files or {}).values() for e in listed
                                   if e["location"] == "branch"}):
                    vbranch.put_report(rel, os.path.join(analyse.branch_root(drop), *rel.split("/")))
            except GitError as err:
                # git, or removing an old record, failed: a ledger fault, as for a failed push. Nothing was
                # committed. The run stops and main deletes the clone, so the next run starts clean.
                _say("ERROR LEDGER %s %s" % (drop, err))
                _say("SUMMARY stopped after %d of %d drops" % (done, len(names)))
                return 1
            except (OSError, ValueError) as err:
                # A local write failed (a full disk): a fault for this drop only. Nothing was pushed.
                # A ValueError is the branch refusing a name or path: a bug, with the same clean-up.
                if isinstance(err, OSError):
                    _say(_hide(_fault_line(drop, err), roots))
                else:
                    _say("ERROR BUG %s %s" % (drop, type(err).__name__))
                stuck = _restore(vbranch)  # no partial file, and no deleted record, for the next commit
                if stuck is not None:
                    _say("ERROR LEDGER %s %s" % (drop, stuck))
                    _say("SUMMARY stopped after %d of %d drops" % (done, len(names)))
                    return 1
                failed += 1
                continue
            try:
                vbranch.commit_push("vetting: %s %s, %d records" % (drop, _counts(v), len(recs)))
            except GitError as err:
                _say("ERROR LEDGER %s %s" % (drop, err))
                _say("SUMMARY stopped after %d of %d drops" % (done, len(names)))
                return 1
            kept = True
            done += 1
            _say("OK %s vetted %s" % (drop, _counts(v)))
            _say("RECORDS %s %d" % (drop, len(recs)))
            _say(_decision_line(drop, v))
        finally:
            if analyse is not None:
                analyse.discard(drop)  # the SBOMs, scans and staged reports, on every way out of this drop
                if not kept and artifacts_root:
                    shutil.rmtree(os.path.join(artifacts_root, "reports", drop), ignore_errors=True)
    issue_error = False
    for line in issue_step() if issue_step is not None else ():
        _say(line)
        issue_error = issue_error or line.startswith("ERROR")
    more = ", %d waiting" % waiting if waiting else ""
    if cfg.dry_run:
        _say("SUMMARY dry run, %d drops planned, %d failed%s, nothing written" % (done, failed, more))
    else:
        _say("SUMMARY %d drops vetted, %d failed%s" % (done, failed, more))
    return 1 if failed or issue_error else 0


def issue_lines(env, vetting_dir, now, cfg, urlopen=None):
    """The issue bot's step: log lines for every rejected item in the last VET_ISSUE_DAYS days (story P1-F4-S7).

    A rejected item in a drop dated after tomorrow (UTC) gets no issue, and its drop gets one
    `WARN ISSUE <drop> future drop date, no issue` line first (the verdict still blocks the item).
    A dry run gives `PLAN ISSUE` lines and calls nothing, and needs no token. Otherwise `VET_ISSUE_TOKEN`,
    `CI_API_V4_URL` and `CI_PROJECT_ID` are needed, and a missing one is one `ERROR BAD_CONFIG` line naming it.
    That skips only the bot: they are not in main's list of required variables. It never raises.
    """
    try:
        future = []
        found = issues.rejected_items(vetting_dir, now.astimezone(timezone.utc).date(), VET_ISSUE_DAYS, future)
        warned = issues.future_lines(future)
        if cfg.dry_run:
            return warned + issues.plan_lines(found)
        gone = [k for k in ("VET_ISSUE_TOKEN", "CI_API_V4_URL", "CI_PROJECT_ID") if not env.get(k)]
        if gone:
            return warned + ["ERROR BAD_CONFIG %s not set; no issues are opened for rejected items"
                             % ", ".join(gone)]
        bot = issues.IssueBot(env["CI_API_V4_URL"], env["CI_PROJECT_ID"], env["VET_ISSUE_TOKEN"],
                              urlopen=urlopen, cafile=env.get("LAB_CA") or None)
        return warned + bot.ensure(found)
    except Exception as err:  # the bot must never stop the run or change its verdicts; the type only
        return ["ERROR ISSUE - BUG %s" % type(err).__name__]


def _write_reports(drop, analyses, analyse, artifacts_root):
    """The drop's report files -> {sha256: [entries]}, and a log line if the drop got no page.

    `reports.write_reports` says why a page was skipped (`WARN PAGE_FAILED`). When it said nothing
    and there is still no page (no subject got an SBOM), this says so too: a drop never loses its
    page without a line in the log.
    """
    said = []

    def say(text):
        said.append(text)
        _say(text)

    files = analyse.write_reports(drop, analyses, artifacts_root, say)
    if not any(e["kind"] == "page" for listed in files.values() for e in listed) and not said:
        _say("WARN PAGE_FAILED %s no page: no subject has an SBOM" % drop)
    return files


def main(argv=None, env=None):
    env = os.environ if env is None else env
    need = ["NEXUS_URL", "NEXUS_DOCKER", "VETTING_JOB_USER", "VETTING_JOB_PASSWORD", "BUNDLES_URL",
            "BUNDLES_TOKEN", "CATALOG_URL", "CI_JOB_TOKEN", "CI_PIPELINE_ID", "CI_PIPELINE_URL",
            "CI_PIPELINE_SOURCE", "CI_JOB_ID", "CI_PROJECT_PATH", "GITLAB_USER_LOGIN", "GITLAB_USER_ID",
            "CI_COMMIT_SHA", "VET_TOOLS_IMAGE"]
    missing = [k for k in need if not env.get(k)]
    if missing:
        _say("ERROR BAD_CONFIG missing variables: %s" % ", ".join(missing))
        return 1
    try:
        cfg = Config.from_env(env)
    except ConfigError as err:
        _say("ERROR %s %s" % (err.code, err))
        return 1
    min_mb = env.get("VET_SCAN_MIN_MB") or ""
    if not (min_mb.isascii() and min_mb.isdigit()):
        _say("ERROR BAD_CONFIG VET_SCAN_MIN_MB must be digits, like 1200: %r" % min_mb)
        return 1
    # The SBOM and scan pass (story P1-F4-S5). Both are checked when set; they are required below, once the
    # run's drops are known, because a run of raw, feed and OpenShift drops needs neither.
    analyse_mb = env.get("VET_ANALYSE_MIN_MB") or ""
    if analyse_mb and not (analyse_mb.isascii() and analyse_mb.isdigit()):
        _say("ERROR BAD_CONFIG VET_ANALYSE_MIN_MB must be digits, like 1500: %r" % analyse_mb)
        return 1
    el_distro = env.get("VET_EL_DISTRO") or ""
    if el_distro and not _EL_DISTRO.fullmatch(el_distro):
        _say("ERROR BAD_CONFIG VET_EL_DISTRO must be lower-case letters, like almalinux: %r" % el_distro)
        return 1
    # How long the scan waits for memory before NO_MEMORY, in all. Optional: a catalog merge can start
    # vetting during a bundle build, and memory often comes back within minutes.
    mem_wait = env.get("VET_MEM_WAIT_S") or "600"
    # At most an hour: a run-pipeline variable must not push the job past its 3 hour timeout.
    if not (mem_wait.isascii() and mem_wait.isdigit() and int(mem_wait) <= MAX_MEM_WAIT_S):
        _say("ERROR BAD_CONFIG VET_MEM_WAIT_S must be digits, from 0 to %d, like 600: %r"
             % (MAX_MEM_WAIT_S, mem_wait))
        return 1
    try:
        pipeline = records.run_info(env)
    except records.RunInfoError as err:
        _say("ERROR BAD_CONFIG %s" % err)
        return 1
    if not _COMMIT.fullmatch(env["CI_COMMIT_SHA"]):  # every decision names this commit as the policy's
        _say("ERROR BAD_CONFIG CI_COMMIT_SHA must be 40 lowercase hex digits")
        return 1
    if not _IMAGE_PIN.fullmatch(env["VET_TOOLS_IMAGE"]):  # every verdict and record names this image
        _say("ERROR BAD_CONFIG VET_TOOLS_IMAGE must end in @sha256: and 64 hex digits")
        return 1
    tools = Tools()
    try:
        tools.versions()
    except ToolError as err:
        _say("ERROR TOOL %s" % err)
        return 1
    cafile = env.get("LAB_CA") or None
    tmp = tempfile.mkdtemp(prefix="vet-")
    registry = None
    try:
        cat = GitBranch(os.path.join(tmp, "catalog"), env["CATALOG_URL"], "gitlab-ci-token",
                        env["CI_JOB_TOKEN"], cafile, "main")
        try:
            cat.clone()
            entries = catalog.load(os.path.join(tmp, "catalog", "catalog", "entries"))
            catalog_commit = cat.head()
            validate = records.load_validator(os.path.join(tmp, "catalog", records.SCHEMA_FILE))
        except (GitError, catalog.CatalogError, OSError, ValueError) as err:
            _say("ERROR CATALOG %s" % err)
            return 1
        except jsonschema.SchemaError as err:
            _say("ERROR CATALOG the record schema is not valid: %s" % err.message)
            return 1
        drops = GitBranch(os.path.join(tmp, "drops"), env["BUNDLES_URL"], "vetting-bot",
                          env["BUNDLES_TOKEN"], cafile, "drops")
        vbranch = GitBranch(os.path.join(tmp, "vetting"), env["BUNDLES_URL"], "vetting-bot",
                            env["BUNDLES_TOKEN"], cafile, "vetting")
        try:
            drops.clone()
            vbranch.clone()
            ledger = drops.read_json_dir("drops")
            verdicts = vbranch.read_json_dir("vetting")
            names = select(ledger, set(verdicts), cfg)
        except ConfigError as err:
            _say("ERROR %s %s" % (err.code, err))
            return 1
        except GitError as err:
            _say("ERROR LEDGER %s" % err)
            return 1
        if any(_needs_analysis(n) for n in names) and not (analyse_mb and el_distro):
            _say("ERROR BAD_CONFIG VET_ANALYSE_MIN_MB and VET_EL_DISTRO must be set when a drop may hold images or RPMs")
            return 1
        nexus = Nexus(env["NEXUS_URL"], env["VETTING_JOB_USER"], env["VETTING_JOB_PASSWORD"], cafile)
        registry = Registry(env["NEXUS_DOCKER"], env["VETTING_JOB_USER"], env["VETTING_JOB_PASSWORD"], cafile)
        # One for the run: it keeps each feed drop's staged database, and the picker learns each verdict.
        scanning = Scanning(nexus, tools, ledger, DbPicker(verdicts, entries), os.path.join(tmp, "scan"),
                            int(min_mb), entries=entries, mem_wait_s=int(mem_wait))
        analysing = artifacts_root = None
        if analyse_mb and el_distro:
            analyse_root = os.path.join(tmp, "analysis")
            os.mkdir(analyse_root)
            analysing = Analysing(nexus, registry, tools, VulnDbPicker(verdicts, entries), analyse_root,
                                  int(analyse_mb), el_distro, ANALYSE_MODE, ledger)
            # The folder the job's `artifacts:` keeps (CI_PROJECT_DIR/artifacts/reports/).
            artifacts_root = os.path.join(env.get("CI_PROJECT_DIR") or os.getcwd(), "artifacts")
        counter = [0]

        def ctx_factory():
            counter[0] += 1
            work = os.path.join(tmp, "work-%d" % counter[0])
            os.mkdir(work)
            return checks.Ctx(nexus, tools, registry, work, None, scanning, analysing)

        now = datetime.now(timezone.utc)
        pending, changed = (None, None) if not names or cfg.again else _pending_inputs(
            cat, drops, ledger, tmp, env, cafile, entries)
        wait = make_wait(nexus, ledger, entries, pending, changed, now, cfg)
        return run(names, ledger, entries, catalog_commit, vbranch, ctx_factory, env, now, cfg,
                   memory_line=memory_line, wait=wait, validate=validate, pipeline=pipeline,
                   analyse=analysing, artifacts_root=artifacts_root, tmp=tmp, prior=verdicts,
                   issue_step=lambda: issue_lines(env, os.path.join(vbranch.workdir, "vetting"), now, cfg))
    finally:
        if registry is not None:
            registry.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
