"""The promotion job (story P1-F5-S1, #142): move vetted items from quarantine to the approved store.

    python3 bin/promote.py auto      move every item whose decision is `auto`; list the ones that wait for a person
    python3 bin/promote.py approve   a protected job: move the waiting items an approver names (all, minus PROMOTION_SKIP)
    python3 bin/promote.py refuse    a protected job: write a refusal for each waiting item; move nothing

What may move (the spec's rule, `promotable`): the decision is `auto` or `approval` (never `blocked`, never none) and
the verdict is `passed`. A `not-checkable` item with an `approval` decision may move, but only when a person approves.
An `auto` run moves only `auto` decisions of `passed` items. An image moves all or none: its platforms share one item,
so the worst decision of its records decides. `rejected` never moves. An OpenShift set moves whole, by one record
group, and only when an approver approves it (P1-F5-S2): an `auto` run lists it as waiting and never moves it.

The moves are in promote_move.py. This file reads the records, decides, checks who may approve, and writes
`waiting.json`, `follow-up.yml`, `promote.env` and `promote-report.json` (in PROMOTE_OUT, default ".").
The `auto` run always writes `waiting.json`, `follow-up.yml` and `promote-report.json` before it exits, even after a
fault, because the pipeline's follow-up job runs whatever happened. The child pipeline says what the run did: a
manifests trigger only for what was promoted, and approve buttons only for what waits. `promote.env` is left out when
nothing was pushed, so no job is ever handed a commit that was not promoted.

An `auto` run ends with the purge (P1-F5-S3, #239): it deletes a quarantine copy whose records are all dead (rejected,
blocked or refused) for longer than PROMOTE_REJECTED_DAYS (default 30). The rule is in purge.py. The removal record
is pushed to the index first, then the copy goes. A purge never counts as a promotion: it adds nothing to promote.env.

Every line printed is `CODE <first 12 hex of the hash, or -> <detail>`, and the report keeps the same lines.
  Outcomes: PROMOTED ALREADY_APPROVED KEEP WAITING STALE REFUSED PLAN PURGED
  OpenShift sets also log: MATCH (an image answers) EXEMPT (a manifest of the pinned catalog index) MATCHED (the summary)
  ORPHAN (a part-pushed folder left alone)
  Item faults (the item stops, the rest go on, exit 1): RECORD_INVALID HASH_MISMATCH READBACK_MISMATCH NOT_PROMOTABLE FAULT
  Run faults (stop at once, exit 1): APPROVED_DIFFERS NOT_AN_APPROVER APPROVER_MISMATCH BAD_CONFIG
Who clicked (approve and refuse): GitLab's job API says, `GET <api>/job` with the job token. The address and the
approvers are in promotion.json, a file on the vetting project's protected main. Job variables are never trusted for
this, because a variable set on a manual job outranks the project's and GitLab's own.
No password or token is printed or kept: each is blanked from every line. The vetting job must never import this module.
Python 3.12, python3-jsonschema, PyYAML (the OpenShift image set config).
"""
import json
import os
import posixpath
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import jsonschema

import followup
import promo_index
import ocp_promote
import promote_move as pm
import purge
import qrefs
import records
from gitrepo import GitError
from nexus import NexusError, TooLarge
from promote_move import ItemFault, Rec, RunFault
from promote_services import CLONE_TIMEOUT, Reporter, Services  # noqa: F401  (tests subclass Services)

ENTRY_SCHEMA = "catalog/schema/promotion-entry.schema.json"  # in the catalog clone, as records.SCHEMA_FILE is
SET_SCHEMA = "catalog/schema/ocp-set.schema.json"  # set.json. Optional: a catalog without it cannot promote an OpenShift set
ENTRIES_DIR = "catalog/entries"  # the entries the set's image set config is built from
ITEM_FAULTS = ("RECORD_INVALID", "HASH_MISMATCH", "READBACK_MISMATCH", "NOT_PROMOTABLE", "FAULT")
_HEX12 = re.compile(r"[0-9a-f]{12}")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_DIGITS = re.compile(r"[0-9]{1,18}")
_DROP = r"drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp))?"
_RECORD_PATH = re.compile(r"records/sha256/[0-9a-f]{2}/[0-9a-f]{64}/%s/[0-9a-f]{16}\.json" % _DROP)
MODES = ("auto", "approve", "refuse")


class ConfigError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


class RecordBad(Exception):
    pass


# ---- decisions ---------------------------------------------------------------------------------------------------

def decision_of(record):
    """"auto", "approval" or "blocked". None for a record with no usable decision: it never promotes."""
    d = record.get("decision") if isinstance(record, dict) else None
    result = d.get("result") if isinstance(d, dict) else None
    return result if result in ("auto", "approval", "blocked") else None


def promotable(record, mode):
    """May this record's content move in this mode ("auto" or "approve")? One record only; see `group_ok`."""
    decision, verdict = decision_of(record), record.get("verdict")
    if decision not in ("auto", "approval"):
        return False
    if mode == "auto":
        return decision == "auto" and verdict == "passed"
    if mode == "approve":
        return verdict == "passed" or (verdict == "not-checkable" and decision == "approval")
    return False


def _group_key(record):
    return (record["drop"], record["subject"]["item_path"])


def group_records(recs):
    """{(drop, item path): [records, in path order]}. An item moves only if every record in it may."""
    out = {}
    for r in sorted(recs, key=lambda r: getattr(r, "rel", None) or ""):
        out.setdefault(_group_key(r), []).append(r)
    return out


def covered(entry, record):
    """Does the index entry already name this record's drop and path (as the first drop or in `seen`)?"""
    if not isinstance(entry, dict):
        return False
    path = records.path_for(record["drop"], record["subject"])
    seen = [(entry["vetting"]["drop"], entry["vetting"]["record_path"])]
    seen += [(s["drop"], s["record_path"]) for s in entry.get("seen", [])]
    return (record["drop"], path) in seen


def select_auto(recs, index, quarantine_has=None):
    """Every record of a fully `auto` item that is not finished.

    Finished: the index entry covers the record and the quarantine copy is gone. `quarantine_has(record)`
    says if a copy is left. Without it a copy is assumed, so an item with an entry is tried again (it is
    safe to: the moves check before they act).
    """
    out = []
    for grp in group_records(recs).values():
        if not all(promotable(r, "auto") for r in grp):
            continue
        for r in grp:
            entry = index.read_json(promo_index.entry_path(r["subject"]["sha256"]))
            if covered(entry, r) and quarantine_has is not None and not quarantine_has(r):
                continue
            out.append(r)
    return out


def approval_block(env, mode, policy_commit, now=None, who=None):
    """The record's `approval`. An auto run names the policy commit; an approve run names `who`, the API's user."""
    run = run_block(env)
    when = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if mode == "auto":
        if not isinstance(policy_commit, str) or not _HEX40.fullmatch(policy_commit):
            raise ConfigError("BAD_CONFIG", "an auto approval needs the decision's 40-hex policy commit")
        who, default_env = {"policy": policy_commit}, "promote/auto"
    elif mode == "approve":
        if not isinstance(who, dict):
            raise ConfigError("BAD_CONFIG", "an approval needs the person the job API named")
        who, default_env = dict(who), "promote/approved"
    else:
        raise ConfigError("BAD_CONFIG", "no approval for mode %r" % (mode,))
    return {"approved_by": who, "approved_at": when, "pipeline": run,
            "environment": env.get("CI_ENVIRONMENT_NAME") or default_env}


# ---- configuration -----------------------------------------------------------------------------------------------

def _need(env, name):
    value = env.get(name)
    if not isinstance(value, str) or not value:
        raise ConfigError("BAD_CONFIG", "%s is not set" % name)
    return value


def _whole(env, name):
    text = _need(env, name)
    if not _DIGITS.fullmatch(text) or int(text) < 1:
        raise ConfigError("BAD_CONFIG", "%s is not a whole number of 1 or more" % name)
    return int(text)


def run_block(env):
    """This run's `{project, id, url, job_id}`, from GitLab's variables."""
    url = _need(env, "CI_PIPELINE_URL")
    if not url.startswith("https://"):
        raise ConfigError("BAD_CONFIG", "CI_PIPELINE_URL is not an https:// address")
    return {"project": _need(env, "CI_PROJECT_PATH"), "id": _whole(env, "CI_PIPELINE_ID"), "url": url,
            "job_id": _whole(env, "CI_JOB_ID")}


_LOGIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}")


def load_config(services):
    """promotion.json from the vetting project's main: `{"api": <https address>, "approvers": [logins]}`.

    The seed renders it from the inventory. Nothing in the job's environment can change it.
    """
    try:
        doc = services.config()
    except (OSError, ValueError):
        raise ConfigError("BAD_CONFIG", "promotion.json is missing or is not JSON")
    api, approvers = (doc.get("api"), doc.get("approvers")) if isinstance(doc, dict) else (None, None)
    if not (isinstance(api, str) and re.fullmatch(r"https://[^\s/?#]+(/[^\s?#]*)?", api)):
        raise ConfigError("BAD_CONFIG", "promotion.json has no https `api` address")
    if not (isinstance(approvers, list) and approvers
            and all(isinstance(a, str) and _LOGIN.fullmatch(a) for a in approvers)):
        raise ConfigError("BAD_CONFIG", "promotion.json has no list of approver logins")
    return {"api": api.rstrip("/"), "approvers": list(approvers)}


def api_person(env, services, cafile, config):
    """Who started this job, as GitLab's job API says. `{login, id}`.

    Fails closed: no answer, or no user in the answer, is BAD_CONFIG. GITLAB_USER_LOGIN and GITLAB_USER_ID are
    only compared. If either is set and differs, the job was started with forged variables: APPROVER_MISMATCH.
    """
    token = _need(env, "CI_JOB_TOKEN")
    try:
        doc = services.job_user(config["api"], token, cafile)
    except (OSError, ValueError) as err:
        raise ConfigError("BAD_CONFIG", "the job API did not say who started this job (%s)" % type(err).__name__)
    user = doc.get("user") if isinstance(doc, dict) else None
    login = user.get("username") if isinstance(user, dict) else None
    uid = user.get("id") if isinstance(user, dict) else None
    if not (isinstance(login, str) and _LOGIN.fullmatch(login) and isinstance(uid, int)
            and not isinstance(uid, bool) and uid >= 1):
        raise ConfigError("BAD_CONFIG", "the job API named no user for this job")
    for name, value in (("GITLAB_USER_LOGIN", login), ("GITLAB_USER_ID", str(uid))):
        if env.get(name) and env[name] != value:
            raise ConfigError("APPROVER_MISMATCH", "%s is set to a person other than the one GitLab says started this job; nothing moved" % name)
    return {"login": login, "id": uid}


def check_approver(who, approvers):
    """Raise NOT_AN_APPROVER unless the person who started this job is listed in promotion.json."""
    if who["login"] not in approvers:
        raise ConfigError("NOT_AN_APPROVER", "%s may not approve or refuse a promotion" % who["login"])


def parse_skip(env):
    out = set()
    for tok in [x for x in re.split(r"[,\s]+", env.get("PROMOTION_SKIP") or "") if x]:
        if not _HEX12.fullmatch(tok):
            raise ConfigError("BAD_CONFIG", "PROMOTION_SKIP holds the first 12 hex digits of each hash to leave out")
        out.add(tok)
    return out


def check_config(mode, env):
    """Every variable the mode needs, checked before anything is read. Raises ConfigError."""
    names = ["CI_PIPELINE_ID", "CI_PIPELINE_URL", "CI_JOB_ID", "CI_PROJECT_PATH", "PROMOTIONS_URL", "PROMOTIONS_TOKEN",
             "BUNDLES_URL", "BUNDLES_TOKEN", "CATALOG_URL", "CI_JOB_TOKEN"]
    if mode != "refuse":
        names += ["NEXUS_URL", "NEXUS_DOCKER", "NEXUS_DOCKER_APPROVED", "PROMOTION_USER", "PROMOTION_PASSWORD"]
    for name in names:
        _need(env, name)
    run_block(env)
    if mode == "auto":
        try:
            purge.window_days(env)
        except ValueError as err:
            raise ConfigError("BAD_CONFIG", str(err))
    return parse_skip(env) if mode != "auto" else set()


# ---- records -----------------------------------------------------------------------------------------------------

def load_record(workdir, rel, validate):
    """The record at `rel` in the vetting clone, or None when there is none. A bad one raises RecordBad."""
    try:
        data = (Path(workdir) / rel).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as err:
        raise RecordBad("the record is unreadable (%s)" % type(err).__name__)
    try:
        doc = json.loads(data)
        validate(doc)
    except ValueError:
        raise RecordBad("the record is not JSON")
    except records.RecordInvalid as err:
        raise RecordBad(str(err))
    if records.path_for(doc["drop"], doc["subject"]) != rel:
        raise RecordBad("the record is not at the path its subject gives")
    rec = Rec(doc)
    rec.rel, rec.file_sha256 = rel, pm.sha(data)
    return rec


def hex12_of(record):
    return record["subject"]["sha256"][:12]


def move_item(ctx, record):
    """Move one record. Returns the outcome code. A RunFault, or a GitError from the index, is raised."""
    return pm.move_record(ctx, record)


# ---- the job -----------------------------------------------------------------------------------------------------

class Job:
    def __init__(self, mode, env, services, rep, tmp):
        self.mode, self.env, self.services, self.rep, self.tmp = mode, env, services, rep, tmp
        self.cafile = env.get("LAB_CA") or None
        self.out = env.get("PROMOTE_OUT") or "."
        self.waiting_path = env.get("PROMOTE_WAITING") or os.path.join(self.out, "waiting.json")
        self.dry = env.get("VET_DRY_RUN") == "true"
        self.faults = 0
        self.who = None  # the person who started an approve or refuse job, from the job API
        self.waiting = None  # what waits for a person; None until the list is made
        self.ctx = None
        self.idx = None
        self.refused = []
        self.invalid = set()
        self.invalid_hashes = set()  # hashes with a record that failed validation: the purge leaves them alone
        self._n = 0

    def say(self, code, hex12="-", detail=""):
        self.rep.say(code, hex12, detail)

    def clone(self, kind):
        self._n += 1
        return self.services.git(kind, os.path.join(self.tmp, "%s-%d" % (kind, self._n)), self.env, self.cafile)

    def setup(self):
        cat = self.clone("catalog")
        self.validate_record = records.load_validator(os.path.join(cat.workdir, records.SCHEMA_FILE))
        self.validate_entry = records.load_validator(os.path.join(cat.workdir, ENTRY_SCHEMA))
        set_schema = os.path.join(cat.workdir, SET_SCHEMA)
        self.validate_set = records.load_validator(set_schema) if os.path.exists(set_schema) else None
        self.catalog_dir = os.path.join(cat.workdir, ENTRIES_DIR)
        self.vet = self.clone("vetting")
        self.idx = self.clone("index")
        self.ledger = self.clone("drops").read_json_dir("drops")
        self.run = run_block(self.env)

    def context(self):
        """The Ctx the moves share. It is built only for a run that may write."""
        env, svc = self.env, self.services
        for sub in ("work", "images"):
            os.mkdir(os.path.join(self.tmp, sub))
        writer = svc.writer(env, self.cafile)

        fresh_clones = {}

        def fresh():
            """The ledger and the verdict names as they are now. Read again before each delete.

            Two clones of their own, made on the first call. Each later call fetches into them.
            """
            for kind in ("drops", "vetting"):
                if kind in fresh_clones:
                    fresh_clones[kind].refresh(timeout=CLONE_TIMEOUT)
                else:
                    fresh_clones[kind] = self.clone(kind)
            return fresh_clones["drops"].read_json_dir("drops"), set(fresh_clones["vetting"].read_json_dir("vetting"))

        def read_index(drop):
            """A drop's index.json. Any fault, a 404 included, raises: a copy is never deleted on a guess."""
            try:
                doc = json.loads(writer.get(pm.QRAW, "drops/%s/index.json" % drop))
            except TooLarge:
                raise NexusError("drops/%s/index.json is over the size limit" % drop)
            if not isinstance(doc, dict):
                raise ValueError("a drop's index.json is not a JSON object")
            return doc

        def approval(record):
            return approval_block(env, self.mode, (record.get("decision") or {}).get("policy_commit"), svc.now(), self.who)

        self.writer = writer
        self.ctx = pm.Ctx(mode=self.mode, writer=writer, images=svc.images(env, self.cafile, os.path.join(self.tmp, "images")),
                          index=self.idx, validate_record=self.validate_record, validate_entry=self.validate_entry,
                          approval=approval, run_block=self.run, vet_commit=self.vet.head(), ledger=self.ledger,
                          fresh=fresh, read_index=read_index, say=self.rep.say, now=svc.now,
                          workdir=os.path.join(self.tmp, "work"), hook=svc.hook, validate_set=self.validate_set,
                          catalog_dir=self.catalog_dir, oc_release_file=svc.oc_release_file(), run=svc.tool_runner())
        return self.ctx

    def load_all(self, quiet=False):
        """Every record on the vetting branch. A bad one is RECORD_INVALID: it is left out, the rest go on."""
        root = Path(self.vet.workdir)
        found = sorted(p.relative_to(root).as_posix() for p in (root / "records" / "sha256").glob("*/*/*/*.json"))
        out = []
        self.invalid = set()
        self.invalid_hashes = set()
        for rel in found:
            try:
                rec = load_record(self.vet.workdir, rel, self.validate_record)
            except RecordBad as err:
                self.invalid.add(self._invalid_key(root, rel))
                self.invalid_hashes.add(rel.split("/")[3])
                if not quiet:
                    self.say("RECORD_INVALID", rel.split("/")[3][:12], "%s: %s" % (rel, err))
                    self.faults += 1
                continue
            if rec is not None:
                out.append(rec)
        return out

    @staticmethod
    def _invalid_key(root, rel):
        """(drop, item path) of a record that failed validation. The item path is None when the file cannot be read.

        An item with a platform record that fails validation must not move (Ruling C), so this names it.
        """
        drop = rel.split("/")[4]
        try:
            with open(root / rel, encoding="utf-8") as f:
                item = json.load(f)["subject"]["item_path"]
        except (OSError, ValueError, KeyError, TypeError):
            return (drop, None)
        return (drop, item) if isinstance(item, str) else (drop, None)

    def hold_back(self, recs):
        """The records that may be looked at, with those of an item that has an invalid record taken out.

        An image item moves all or nothing, so a platform record that fails validation holds back the rest.
        A record that cannot be read at all holds back every image of its drop. Each held record is said once.
        """
        keep = []
        for r in recs:
            sub = r["subject"]
            if (r["drop"], sub["item_path"]) in self.invalid or (sub["kind"] == "image" and (r["drop"], None) in self.invalid):
                self.say("NOT_PROMOTABLE", hex12_of(r), "held back: another record of this item is invalid; nothing moved")
                self.faults += 1
            else:
                keep.append(r)
        return keep

    def has_quarantine(self, record):
        """Is a quarantine copy left? Unknown counts as yes. A hint only: the move itself checks."""
        sub = record["subject"]
        try:
            if sub["kind"] == "image":
                pid = record.get("product_id")
                return not isinstance(pid, str) or any(
                    a["path"].startswith("v2/%s/manifests/" % pid)
                    for a in self.writer.find_by_sha256(pm.QDOCKER, sub["sha256"]))
            return self.writer.head(pm.QRAW, "sha256/%s/%s" % (sub["sha256"], posixpath.basename(sub["drop_path"])))
        except NexusError:
            return True

    def refusal_entry(self, record):
        """The refusal that covers this exact record, or None."""
        entry = self.idx.read_json(self._refusal_path(record))
        if isinstance(entry, dict) and entry.get("record_sha256") == getattr(record, "file_sha256", None):
            return entry
        return None

    def refusal_of(self, record):
        return self.refusal_entry(record) is not None

    @staticmethod
    def _refusal_path(record):
        rel = records.path_for(record["drop"], record["subject"])
        return promo_index.refusal_path(record["subject"]["sha256"], record["drop"], rel.rsplit("/", 1)[1][:-len(".json")])

    def move(self, record):
        code = move_item(self.ctx, record)
        if code in ITEM_FAULTS:
            self.faults += 1
        return code

    def move_set(self, recs):
        """Move one OpenShift set, every archive at once. The set mover logs its own faults; a fault counts here."""
        code = ocp_promote.run_set(self.ctx, recs, self.mode)
        if code in ITEM_FAULTS:
            self.faults += 1
        return code

    def guarded(self, fn):
        """Run `fn`. A run fault, or a git or disk fault on the index, stops the work, not the report."""
        try:
            fn()
        except RunFault as err:
            self.say(err.code, err.hex12, err.detail)
            self.faults += 1
        except (GitError, NexusError, TooLarge, OSError) as err:
            self.say("FAULT", "-", "%s: %s" % (type(err).__name__, err))
            self.faults += 1

    # ---- auto
    def waiting_items(self, recs):
        out = []
        for grp in group_records(recs).values():
            if all(promotable(r, "auto") for r in grp) or not all(promotable(r, "approve") for r in grp):
                continue  # moves by itself, or can never move
            if all(covered(self.idx.read_json(promo_index.entry_path(r["subject"]["sha256"])), r) for r in grp):
                continue
            if any(self.refusal_of(r) for r in grp):
                continue
            for r in grp:
                d = r["decision"]
                out.append({"record_path": r.rel, "record_sha256": r.file_sha256, "sha256": r["subject"]["sha256"],
                            "kind": r["subject"]["kind"], "product_id": r.get("product_id"),
                            "reasons": [{"code": x["code"], "detail": x["detail"]} for x in d["reasons"]],
                            "drop": r["drop"], "item_path": r["subject"]["item_path"],
                            "platform": r["subject"].get("platform")})
        return sorted(out, key=lambda i: i["record_path"])

    def run_auto(self):
        loaded = self.load_all()
        recs = self.hold_back(loaded)
        self.context()
        todo = select_auto(recs, self.idx, self.has_quarantine)

        def work():
            for r in todo:
                if self.dry:
                    self.say("PLAN", hex12_of(r), "would move %s %s from %s" % (r["subject"]["kind"], r.get("product_id") or "-", r["drop"]))
                else:
                    self.move(r)
        self.guarded(work)
        self.guarded(lambda: self.list_waiting(recs))
        # Last, and from every record that could be read: a record held back may still be a live one.
        self.guarded(lambda: self.run_purge(loaded))

    def list_waiting(self, recs):
        waiting = self.waiting_items(recs)
        for it in waiting:
            self.say("WAITING", it["sha256"][:12], "%s %s needs a person (%s)" % (
                it["kind"], it["product_id"] or "-", ",".join(x["code"] for x in it["reasons"]) or "no reason"))
        self.waiting = waiting

    # ---- purge (P1-F5-S3)
    def run_purge(self, recs):
        """Delete the quarantine copies of items that were rejected, blocked or refused for longer than the window.

        The rule is `purge.candidates`. A fault on one hash is logged and the next one goes on. A git fault or a
        run fault stops the step: a removal record that is written but not pushed must never be read as pushed.
        """
        days = purge.window_days(self.env)
        refusals = {}
        for r in recs:
            if purge.may_move(r):  # only a record that could move can be refused
                entry = self.refusal_entry(r)
                if entry is not None:
                    refusals[purge.key(r)] = entry
        usable = [r for r in recs if r["subject"]["sha256"] not in self.invalid_hashes]
        now = self.services.now()
        for cand in purge.candidates(usable, refusals, self.has_approved, now, days):
            try:
                self.purge_one(cand, now, days)
            except ItemFault as err:
                self.say(err.code, cand["sha256"][:12], err.detail)
                self.faults += 1
            except (NexusError, TooLarge, OSError, ValueError) as err:
                self.say("FAULT", cand["sha256"][:12], "%s: %s" % (type(err).__name__, err))
                self.faults += 1

    def has_approved(self, hex64):
        return self.idx.read_json(promo_index.entry_path(hex64)) is not None

    @staticmethod
    def purge_targets(cand):
        """[(record, target)]: each quarantine copy the candidate's records point at, once each.

        A file's copy is `sha256/<hash>/<file name>`, as `has_quarantine` finds it. An image's is
        `<product id>@sha256:<hash>`. A record that gives no usable name or product id points at nothing
        the job can find, so it adds no target.
        """
        out, seen = [], set()
        for item in cand["items"]:
            r = item["record"]
            sub = r["subject"]
            if sub["kind"] == "image":
                pid = r.get("product_id")
                target = "%s@sha256:%s" % (pid, sub["sha256"]) if isinstance(pid, str) and pm.PRODUCT_ID.fullmatch(pid) else None
            else:
                name = posixpath.basename(sub["drop_path"]) if isinstance(sub.get("drop_path"), str) else ""
                target = "sha256/%s/%s" % (sub["sha256"], name) if name else None
            if target is not None and target not in seen:
                seen.add(target)
                out.append((r, target))
        return out

    def copy_present(self, record, target):
        """Is this quarantine copy there? A Nexus fault is not an answer, so it passes through."""
        if record["subject"]["kind"] == "image":
            prefix = "v2/%s/manifests/" % record["product_id"]
            return any(a["path"].startswith(prefix) for a in self.writer.find_by_sha256(pm.QDOCKER, record["subject"]["sha256"]))
        return self.writer.head(pm.QRAW, target)

    def purge_one(self, cand, now, days):
        hx = cand["sha256"]
        h12 = hx[:12]
        free = []
        for r, target in self.purge_targets(cand):
            if not self.copy_present(r, target):
                continue
            other = pm.needed_elsewhere(self.ctx, r, target)
            if other is not None:
                self.say("KEEP", h12, "needed by %s" % other)
            else:
                free.append((r, target))
        if not free:
            return
        age = int((now - cand["newest"]).total_seconds() // 86400)
        if self.dry:
            self.say("PLAN", h12, "would remove %s %s after %d days (%s)" % (
                cand["kind"], free[0][0].get("product_id") or "-", age, cand["why"]))
            return
        rel = promo_index.removal_path(hx)
        have = self.idx.read_json(rel)
        # A record of an older removal is out of date when the bytes came back and were turned down again.
        if not isinstance(have, dict) or have.get("newest_decision_at") != purge.format_time(cand["newest"]):
            self.idx.write_json(rel, purge.removal_entry(cand, now, days, self.run))
            # Not added to ctx.commits: a purge is no promotion, so it must not start the manifests trigger.
            self.idx.commit_push("purge %s %s (#239)" % (h12, cand["kind"]))
        for r, target in free:
            deleted, note = pm.delete_if_free(self.ctx, r, target)
            if deleted:
                self.say("PURGED", h12, "%s removed from quarantine after %d days (%s)%s" % (
                    cand["kind"], age, cand["why"], "; " + note if note else ""))

    # ---- approve and refuse
    def read_waiting(self):
        try:
            with open(self.waiting_path, encoding="utf-8") as f:
                items = json.load(f)
            ok = isinstance(items, list) and all(
                isinstance(i, dict) and isinstance(i.get("record_path"), str) and _RECORD_PATH.fullmatch(i["record_path"])
                and isinstance(i.get("record_sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", i["record_sha256"])
                and isinstance(i.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", i["sha256"]) for i in items)
        except (OSError, ValueError):
            ok = False
        if not ok:
            raise ConfigError("BAD_CONFIG", "the waiting list is missing or is not the list promote-auto writes")
        return items

    def run_chosen(self):
        """approve and refuse: act on the items waiting.json lists, as far as they have not changed.

        The groups come from the records loaded here and checked against the list's hashes, not from the list's
        own `drop` and `item_path`. An item moves only when every one of its records is on the list and unchanged.
        A run fault ends the loop at once, as it does for auto.
        """
        items = self.read_waiting()
        skip = parse_skip(self.env)
        if self.mode == "approve":
            self.context()
        loaded, stale, stale_keys = {}, [], set()
        for it in items:
            try:
                rec = load_record(self.vet.workdir, it["record_path"], self.validate_record)
            except RecordBad as err:
                self.say("RECORD_INVALID", it["sha256"][:12], "%s: %s" % (it["record_path"], err))
                self.faults += 1
                rec = None
            else:
                if rec is None or rec.file_sha256 != it["record_sha256"]:
                    stale.append(it)
                    rec = None
            if rec is not None:
                loaded[it["record_path"]] = rec
            elif isinstance(it.get("drop"), str) and isinstance(it.get("item_path"), str):
                stale_keys.add((it["drop"], it["item_path"]))  # a hint, only ever used to hold an item back
        for it in stale:
            self.say("STALE", it["sha256"][:12], "a record of this item changed or is gone since the waiting list was made; nothing moved")
        whole = group_records(self.load_all(quiet=True))
        groups = group_records(self.hold_back(list(loaded.values())))
        unusable = {it["record_path"] for it in items} - set(loaded)  # listed, but changed, gone or invalid
        todo = []
        for key in sorted(groups):
            recs = groups[key]
            full = {r.rel for r in whole.get(key, recs)}
            if key in stale_keys or full & unusable:
                for r in recs:
                    self.say("STALE", hex12_of(r), "a record of this item changed or is gone since the waiting list was made; nothing moved")
                continue
            if not full <= set(loaded):
                for r in recs:
                    self.say("WAITING", hex12_of(r), "not every record of this item is on the list; it stays waiting")
                continue
            if any(r["subject"]["sha256"][:12] in skip for r in recs):
                for r in recs:
                    self.say("WAITING", hex12_of(r), "left out by PROMOTION_SKIP; it stays waiting")
                continue
            todo.append(recs)

        def work():
            for recs in todo:
                if self.mode == "refuse":
                    self.refuse(recs)
                else:
                    self.approve(recs)
        self.guarded(work)
        if self.mode == "refuse":
            self.guarded(self.push_refusals)

    def approve(self, recs):
        if not all(promotable(r, "approve") for r in recs):
            self.say("NOT_PROMOTABLE", hex12_of(recs[0]), "the record's verdict or decision does not allow a promotion")
            self.faults += 1
            return
        if any(self.refusal_of(r) for r in recs):
            self.say("REFUSED", hex12_of(recs[0]), "already refused; nothing moved")
            return
        if not self.dry and recs[0]["subject"]["kind"] == "ocp-archive":
            self.move_set(recs)  # the whole set, in one go: it never moves one archive at a time
            return
        for r in recs:
            if self.dry:
                self.say("PLAN", hex12_of(r), "would move %s %s from %s" % (r["subject"]["kind"], r.get("product_id") or "-", r["drop"]))
            else:
                self.move(r)

    def refuse(self, recs):
        for r in recs:
            rel = self._refusal_path(r)
            if self.idx.read_json(rel) is not None:
                self.say("REFUSED", hex12_of(r), "already refused")
                continue
            if self.dry:
                self.say("PLAN", hex12_of(r), "would refuse %s from %s" % (r["subject"]["kind"], r["drop"]))
                continue
            at = self.services.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.idx.write_json(rel, {
                "schema_version": 1, "sha256": r["subject"]["sha256"], "kind": r["subject"]["kind"], "drop": r["drop"],
                "record_path": r.rel, "record_sha256": r.file_sha256, "refused_by": self.who, "refused_at": at,
                "pipeline": self.run, "environment": self.env.get("CI_ENVIRONMENT_NAME") or "promote/refused"})
            self.refused.append(r)
            self.say("REFUSED", hex12_of(r), "%s %s from %s was refused; nothing moved" % (
                r["subject"]["kind"], r.get("product_id") or "-", r["drop"]))

    def push_refusals(self):
        if self.refused:
            self.idx.commit_push("refuse %d item(s) (#142)" % len(self.refused))

    # ---- output
    def write_text(self, path, text):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def write_json(self, path, obj):
        self.write_text(path, json.dumps(obj, sort_keys=True, indent=2) + "\n")

    def write_follow_up(self, commits):
        """waiting.json and follow-up.yml, from what this run did. A run that stopped early lists nothing.

        The trigger is rendered only when a push really happened, and carries that push's commit.
        """
        waiting = self.waiting or []
        self.write_json(self.waiting_path, waiting)
        try:
            text = followup.render(bool(commits), waiting, self.env.get("CI_PIPELINE_ID"), commits[-1] if commits else None)
        except ValueError as err:
            self.say("FAULT", "-", "no follow-up pipeline could be made: %s" % err)
            self.faults += 1
            return
        self.write_text(os.path.join(self.out, "follow-up.yml"), text)

    def finish(self):
        """The files every mode leaves.

        promote.env is the commit of the last push this run made, for the manifests trigger. With no push there
        is no file, so no job gets a commit that was not promoted.
        """
        commits = list(self.ctx.commits) if self.ctx is not None else []
        if commits:
            self.write_text(os.path.join(self.out, "promote.env"), "PROMOTED_COMMIT=%s\n" % commits[-1])
        head = None
        if self.idx is not None:
            try:
                head = self.idx.head()
            except GitError:
                head = None
        if self.mode == "auto":
            self.write_follow_up(commits)
        self.write_json(os.path.join(self.out, "promote-report.json"), {
            "mode": self.mode, "dry_run": self.dry, "promoted": bool(commits), "index_commit": head,
            "faults": self.faults, "lines": self.rep.lines})
        return 1 if self.faults else 0


def run(argv, env, services=None):
    """Run one mode. Returns the exit code: 0, or 1 on any fault. A stale item is not a fault."""
    rep = Reporter(env)
    services = services or Services()
    if len(argv) != 1 or argv[0] not in MODES:
        rep.say("BAD_CONFIG", "-", "usage: promote.py auto|approve|refuse")
        return 1
    mode = argv[0]
    tmp = tempfile.mkdtemp(prefix="promote-")
    job = Job(mode, env, services, rep, tmp)
    try:
        try:
            if mode != "auto":
                # First, and before any clone: who clicked, from GitLab, and whether that person may.
                config = load_config(services)
                job.who = api_person(env, services, job.cafile, config)
                check_approver(job.who, config["approvers"])
            check_config(mode, env)
            job.setup()
            {"auto": job.run_auto, "approve": job.run_chosen, "refuse": job.run_chosen}[mode]()
        except ConfigError as err:
            rep.say(err.code, "-", err)
            job.faults += 1
        except RecordBad as err:
            rep.say("RECORD_INVALID", "-", err)
            job.faults += 1
        except jsonschema.SchemaError as err:
            rep.say("FAULT", "-", "a schema in the catalog is not valid: %s" % err.message)
            job.faults += 1
        except (GitError, NexusError, OSError, ValueError) as err:
            # A clone, a schema or a disk fault before any move: the next run tries again.
            rep.say("FAULT", "-", "%s: %s" % (type(err).__name__, err))
            job.faults += 1
        try:
            return job.finish()
        except OSError as err:
            rep.say("FAULT", "-", "the output files could not be written (%s)" % type(err).__name__)
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    return run(sys.argv[1:], dict(os.environ))


if __name__ == "__main__":
    sys.exit(main())
