"""The intake job's decision step (story P1-F3-S2).

plan() is pure. It looks at the assets in Nexus's intake-raw, the ledger's records, the
gateway log summaries and the clock, and decides one action per top-level name. A second
step (run, below) carries the actions out. Python 3.12, standard library only.
"""
import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import digests
import verify
from ledger import Ledger, LedgerError
from nexus import Nexus, NexusError
from verify import SUMS, Asset, Reject, parse_time, sums_logged

# The DMZ sends one drop per kind of content, so the name may end in the kind (P1-F2-S8).
DROP = re.compile(r"^drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp|catalog))?$")


class ConfigError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _number(env, key, default):
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        v = float(raw)
    except ValueError:
        raise ConfigError("BAD_CONFIG", "%s is not a number: %r" % (key, raw))
    if not math.isfinite(v) or v < 0:
        raise ConfigError("BAD_CONFIG", "%s must be zero or more: %r" % (key, raw))
    return v


@dataclass
class Config:
    unsealed_hours: float = 24
    rejected_days: float = 7
    sources: frozenset = frozenset()
    dry_run: bool = False

    @classmethod
    def from_env(cls, env):
        dry = env.get("INTAKE_DRY_RUN") or ""
        if dry not in ("true", "false", ""):
            raise ConfigError("BAD_CONFIG", "INTAKE_DRY_RUN must be true, false or empty")
        sources = frozenset(re.split(r"[,\s]+", (env.get("INTAKE_SOURCES") or "").strip())) - {""}
        if not sources:  # no source list would make every drop fail WRONG_SOURCE: a config fault
            raise ConfigError("BAD_CONFIG", "INTAKE_SOURCES lists no source address")
        return cls(
            unsealed_hours=_number(env, "INTAKE_UNSEALED_HOURS", 24),
            rejected_days=_number(env, "INTAKE_REJECTED_DAYS", 7),
            sources=sources,
            dry_run=dry == "true",
        )


@dataclass
class Action:
    kind: str
    name: str
    assets: list = field(default_factory=list)
    reason: str = ""


def _top(path):
    return path.split("/", 1)[0]


def _late_actions(name, late, now, cfg, out):
    """`late` assets: delete the ones old enough, wait for the rest."""
    limit = timedelta(hours=cfg.unsealed_hours)
    old = [a for a in late if now - a.created > limit]
    if old:
        out.append(Action("late", name, old, "files arrived after the record"))
    elif late:
        out.append(Action("keep", name, late, "late files, not yet old enough"))


def _recorded(name, assets, rec, now, cfg):
    status = rec.get("status")
    try:
        handled = parse_time(rec["handled_at"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return [Action("keep", name, assets, "record has no usable handled_at")]
    out = []
    if status == "expired-unsealed":
        _late_actions(name, assets, now, cfg, out)
        return out
    if status not in ("loaded", "rejected"):
        return [Action("keep", name, assets, "unknown record status %r" % (status,))]
    own = [a for a in assets if a.created <= handled]
    late = [a for a in assets if a.created > handled]
    if own:
        if status == "loaded":
            out.append(Action("redelete", name, own, "loaded; delete failed earlier"))
        elif now - handled > timedelta(days=cfg.rejected_days):
            out.append(Action("remove-rejected", name, own, "rejected; kept long enough"))
        else:
            out.append(Action("keep", name, own, "rejected; kept for review"))
    extra = []
    _late_actions(name, late, now, cfg, extra)
    if own and extra and extra[0].kind == "keep":
        extra = []  # young late files wait; the action for the drop's own files shows the name
    out.extend(extra)
    return out


def _unrecorded(name, assets, summaries, now, cfg, stray):
    limit = timedelta(hours=cfg.unsealed_hours)
    if stray:
        if now - max(a.created for a in assets) > limit:
            return Action("stray", name, assets, "not a drop name")
        return Action("keep", name, assets, "stray, not yet old enough")
    seal = next((a for a in assets if a.path == name + "/" + SUMS), None)
    if seal is not None:
        if sums_logged(summaries.get(name) or {}):
            return Action("check", name, assets, "sealed, upload logged")
        if now - seal.created > limit:
            return Action("reject-no-log", name, assets, "NO_GATEWAY_LOG")
        return Action("wait-log", name, assets, "sealed, waiting for the gateway log")
    if now - max(a.created for a in assets) > limit:
        return Action("expire", name, assets, "never sealed")
    return Action("keep", name, assets, "unsealed, not yet old enough")


def plan(assets, records, summaries, now, cfg):
    """One action per top-level name (`late` may follow `redelete` or `remove-rejected`).

    Drops come in name order, then strays. Ages compare with `>`, strictly.
    """
    groups = {}
    for a in assets:
        groups.setdefault(_top(a.path), []).append(a)
    names = sorted(n for n in groups if DROP.match(n)) + \
        sorted(n for n in groups if not DROP.match(n))
    out = []
    for name in names:
        group = groups[name]
        is_drop = bool(DROP.match(name))
        if is_drop and name in records:
            out.extend(_recorded(name, group, records[name], now, cfg))
        else:
            out.append(_unrecorded(name, group, summaries, now, cfg, not is_drop))
    return out


# ---- the run step -------------------------------------------------------------------

RAW = "intake-raw"
QRAW = "quarantine-raw"
REF_NAME = "org.opencontainers.image.ref.name"
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
_REPO = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*$")


class Skopeo:
    """Pushes an OCI layout to Nexus's Docker port. The password lives only in a 0600 auth file."""

    def __init__(self, docker_host, user, password, cafile, run=subprocess.run):
        self.host = docker_host
        self._run = run
        self._secret = password
        self.dir = tempfile.mkdtemp(prefix="skopeo-")
        self.auth = os.path.join(self.dir, "auth.json")
        token = base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
        fd = os.open(self.auth, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"auths": {docker_host: {"auth": token}}}, f)
        self.certs = None
        if cafile:
            self.certs = os.path.join(self.dir, "certs")
            os.mkdir(self.certs)
            shutil.copyfile(cafile, os.path.join(self.certs, "ca.crt"))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _exec(self, argv):
        try:
            p = self._run(argv, capture_output=True)
        except OSError as err:
            raise NexusError("skopeo %s could not run (%s)" % (argv[1], type(err).__name__))
        if p.returncode != 0:
            text = (p.stderr or b"").decode("utf-8", "replace").replace(self._secret, "***")
            raise NexusError("skopeo %s failed (exit %d): %s" % (argv[1], p.returncode, text.strip()[:500]))
        return p.stdout

    def push_image(self, layout_dir, repo, record):
        """Push each manifest in record["content"]; read it back by digest. -> [{platform, digest, tag}]"""
        if not isinstance(repo, str) or not _REPO.match(repo):
            raise Reject("BAD_IMAGE_RECORD", "the record has no usable product_id")
        try:
            with open(os.path.join(layout_dir, "index.json"), encoding="utf-8") as f:
                refs = {m["digest"]: m["annotations"][REF_NAME] for m in json.load(f)["manifests"]
                        if isinstance(m.get("annotations"), dict) and REF_NAME in m["annotations"]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise Reject("IMAGE_PUSH_MISMATCH", "the image layout's index.json is unusable")
        out = []
        for item in record.get("content") or []:
            digest = item.get("digest") if isinstance(item, dict) else None
            m = _DIGEST.match(digest) if isinstance(digest, str) else None
            if not m or digest not in refs:
                raise Reject("IMAGE_PUSH_MISMATCH", "a manifest has no ref name in the layout")
            tag = m.group(1)[:16]
            certs = ["--dest-cert-dir", self.certs] if self.certs else []
            digestfile = os.path.join(self.dir, "digestfile")
            if os.path.exists(digestfile):
                os.unlink(digestfile)
            self._exec(["skopeo", "copy", "--quiet", "--preserve-digests", "--dest-authfile", self.auth,
                        "--digestfile", digestfile, *certs, "oci:%s:%s" % (layout_dir, refs[digest]),
                        "docker://%s/%s:%s" % (self.host, repo, tag)])
            try:
                with open(digestfile, encoding="utf-8") as f:
                    pushed = f.read().strip()
            except OSError:
                pushed = ""
            if pushed != digest:  # what Nexus took is not what the drop carried
                raise Reject("IMAGE_PUSH_MISMATCH", "the pushed manifest's digest differs", [digest])
            certs = ["--cert-dir", self.certs] if self.certs else []
            raw = self._exec(["skopeo", "inspect", "--raw", "--authfile", self.auth, *certs,
                              "docker://%s/%s@%s" % (self.host, repo, digest)])
            if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
                raise Reject("IMAGE_PUSH_MISMATCH", "the pushed manifest's digest differs", [digest])
            out.append({"platform": item.get("platform"), "digest": digest, "tag": tag})
        return out


def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _drop_assets(drop, assets):
    return [a for a in assets if a.path.startswith(drop + "/")]


def _fingerprint(assets):
    return {(a.path, a.sha256, a.id) for a in assets}


def check_drop(nexus, drop, assets, summary, cfg, workdir):
    """Spec steps 3.2 to 3.5. Returns (listed, records) or raises Reject. Needs an empty workdir."""
    mine = _drop_assets(drop, assets)
    sums = next((a for a in mine if a.path == drop + "/" + SUMS), None)
    if sums is None:
        raise Reject("MISSING_FILE", "SHA256SUMS is not in the drop", [SUMS])
    raw = nexus.get(RAW, sums.path)
    if hashlib.sha256(raw).hexdigest() != sums.sha256:
        raise Reject("CHANGED_DURING_CHECK", "SHA256SUMS changed while it was read", [SUMS])
    try:
        listed = verify.parse_sums(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise Reject("BAD_SUMS_LINE", "SHA256SUMS is not UTF-8 text")
    verify.quick_check(drop, mine, listed, summary, cfg.sources)
    need, free = int(sum(a.size for a in mine) * 1.1), shutil.disk_usage(workdir).free
    if free < need:
        raise NexusError("NO_SPACE need %d bytes, %d free" % (need, free))
    with open(os.path.join(workdir, SUMS), "wb") as f:
        f.write(raw)
    for path, _sha in listed:
        dest = os.path.join(workdir, *path.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        nexus.download(RAW, drop + "/" + path, dest)
    # Records are read before full_check so it can hash each file once, with the extra digests they carry.
    # full_check then proves the record files themselves. A bad digests value is refused after it, so
    # a drop that fails an older check keeps that code.
    records, want, unsupported = {}, {}, None
    for path, _sha in listed:
        if path.startswith("records/"):
            try:
                with open(os.path.join(workdir, *path.split("/")), encoding="utf-8") as f:
                    records[path] = json.load(f)
            except (ValueError, OSError):  # includes bad UTF-8; check_coverage rejects the missing entry
                pass
    for path, rec in sorted(records.items()):
        if not (isinstance(rec, dict) and "digests" in rec):
            continue
        try:
            digests.validate(rec["digests"])
        except digests.DigestError as err:
            unsupported = unsupported or Reject(err.code, err.detail, [path])
            continue
        if isinstance(rec.get("drop_path"), str):  # a record with no drop_path is refused by check_coverage
            want[rec["drop_path"]] = rec["digests"]
    verify.full_check(workdir, listed, want)
    if unsupported:
        raise unsupported
    paths = {p for p, _ in listed}
    verify.check_coverage(paths, records)
    verify.check_evidence(listed, records, workdir)  # DMZ is untrusted: each evidence record must match its file
    verify.check_archives(listed, records, workdir)  # ocp records name their tars; full_check proved the hashes
    verify.check_images(paths, records, workdir)  # content faults are verdicts, before the first put
    if _fingerprint(_drop_assets(drop, nexus.assets(RAW))) != _fingerprint(mine):
        raise Reject("CHANGED_DURING_CHECK", "the drop changed while it was checked")
    return listed, records


def load_drop(nexus, skopeo, drop, workdir, listed, records):
    """Spec step 3.7, from the checked copy. Returns the index; index.json is put last."""
    folders = verify.image_folders(records)
    for _path, rec in folders:
        if not isinstance(rec.get("product_id"), str) or not _REPO.match(rec["product_id"]):
            raise Reject("BAD_IMAGE_RECORD", "an image record has no usable product_id")
    index = {"drop": drop, "files": {}, "images": {}}
    base = "drops/%s/" % drop
    for path, sha in listed:
        if not path.startswith("content/") or any(path == f or path.startswith(f + "/") for f, _ in folders):
            continue
        q = "sha256/%s/%s" % (sha, path.rsplit("/", 1)[-1])
        if not nexus.head(QRAW, q):  # keyed by hash, so an existing path holds the same bytes
            nexus.put(QRAW, q, os.path.join(workdir, *path.split("/")))
        index["files"][path] = q
    for dpath, rec in folders:
        index["images"][dpath] = skopeo.push_image(os.path.join(workdir, *dpath.split("/")),
                                                   rec["product_id"], rec)
    # The drop's own files are always put: a failed earlier run may have left other bytes there.
    nexus.put(QRAW, base + SUMS, os.path.join(workdir, SUMS))
    for path, _sha in listed:
        if path.startswith("records/"):
            nexus.put(QRAW, base + path, os.path.join(workdir, *path.split("/")))
        elif path.startswith("evidence/"):  # beside the records, not hash-keyed: vetting finds it by path
            nexus.put(QRAW, base + path, os.path.join(workdir, *path.split("/")))
            index.setdefault("evidence", {})[path] = base + path
    nexus.put(QRAW, base + "index.json", (json.dumps(index, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    return index


def make_record(drop, status, assets, summary, now, env, reasons=(), index_path=None):
    """The ledger record. `reasons` are Reject objects."""
    sums = next((a for a in assets if a.path == drop + "/" + SUMS), None)
    summary = summary or {}
    return {
        "schema": 1, "name": drop, "status": status, "handled_at": _iso(now),
        "pipeline_url": env.get("CI_PIPELINE_URL"), "tools_image": env.get("INTAKE_TOOLS_IMAGE"),
        "file_count": len(assets), "total_size": sum(a.size for a in assets),
        "sums_sha256": sums.sha256 if sums else None,
        "sources": {str(ip): n for ip, n in verify.accepted_sources(summary).items()},
        "refused": verify.refused_count(summary),
        "reasons": [{"code": r.code, "message": r.message, "paths": r.paths, "detail": r.detail}
                    for r in reasons],
        "index": index_path, "late_arrivals": [], "intake_removed_at": None,
    }


def _commit(ledger, rec, stray=False):
    try:
        ledger.write(rec, stray=stray)
    except OSError as err:  # a half-written working copy must stop the run, not just one drop
        raise LedgerError("could not write the record (%s)" % type(err).__name__)
    ledger.commit_push("intake: %s %s" % (rec["name"], rec["status"]))


def _delete(nexus, assets):
    for a in assets:
        nexus.delete(a)


def _existing(ledger, name):
    rec = ledger.records().get(name)
    if rec is None:
        raise LedgerError("no record for %s" % name)
    return dict(rec)


def _check(a, nexus, ledger, skopeo, summary, cfg, now, env, workdir):
    dl = os.path.join(workdir, a.name)
    os.makedirs(dl, exist_ok=True)
    try:
        try:
            listed, records = check_drop(nexus, a.name, a.assets, summary, cfg, dl)
            load_drop(nexus, skopeo, a.name, dl, listed, records)
            rec = make_record(a.name, "loaded", a.assets, summary, now, env,
                              index_path="%s/drops/%s/index.json" % (QRAW, a.name))
        except Reject as r:
            rec = make_record(a.name, "rejected", a.assets, summary, now, env, [r])
        _commit(ledger, rec)
    finally:
        shutil.rmtree(dl, ignore_errors=True)
    if rec["status"] == "loaded":
        _delete(nexus, a.assets)
        return "loaded"
    return "rejected " + rec["reasons"][0]["code"]


def _do(a, nexus, ledger, skopeo, summaries, cfg, now, env, workdir):
    """Carry out one action. Returns the status text for the OK line."""
    summary = summaries.get(a.name) or {}
    if a.kind in ("keep", "wait-log"):
        return a.kind
    if a.kind == "redelete":
        _delete(nexus, a.assets)
        return "redelete"
    if a.kind == "check":
        return _check(a, nexus, ledger, skopeo, summary, cfg, now, env, workdir)
    if a.kind == "reject-no-log":
        r = Reject("NO_GATEWAY_LOG", "the gateway log never showed the SHA256SUMS upload")
        _commit(ledger, make_record(a.name, "rejected", a.assets, summary, now, env, [r]))
        return "rejected NO_GATEWAY_LOG"
    if a.kind in ("expire", "stray"):
        status = "expired-unsealed" if a.kind == "expire" else "stray"
        r = Reject(status.upper().replace("-", "_"), a.reason)
        _commit(ledger, make_record(a.name, status, a.assets, summary, now, env, [r]), stray=a.kind == "stray")
        _delete(nexus, a.assets)
        return status
    if a.kind == "late":
        rec = _existing(ledger, a.name)
        old = rec.get("late_arrivals") or []
        have = {(x.get("path"), x.get("created")) for x in old}
        new = [{"path": x.path, "created": _iso(x.created)} for x in a.assets
               if (x.path, _iso(x.created)) not in have]
        if new:  # an unchanged record would make `git commit` fail
            rec["late_arrivals"] = old + new
            _commit(ledger, rec)
        _delete(nexus, a.assets)
        return "late"
    if a.kind == "remove-rejected":
        rec = _existing(ledger, a.name)
        if not rec.get("intake_removed_at"):  # record first: a failed push must not follow the delete
            rec["intake_removed_at"] = _iso(now)
            _commit(ledger, rec)
        _delete(nexus, a.assets)
        return "removed"
    raise ValueError("unknown action kind %r" % a.kind)


def _clean(text):
    """One line only: text from outside must not be able to forge an `OK ...` line."""
    return str(text).replace("\r", " ").replace("\n", " ")


def _say(text):
    print(_clean(text))


def _fault_line(a, err):
    text = str(err)
    code = "NO_SPACE" if text.startswith("NO_SPACE") else (
        "LEDGER" if isinstance(err, (LedgerError, ValueError)) else "NEXUS")
    return "ERROR %s %s %s" % (code, a.name, text.replace("NO_SPACE ", "", 1))


def run(actions, nexus, ledger, skopeo, summaries, cfg, now, env, workdir):
    """Carry out the actions in order.

    A fault during a `check` (Nexus, disk) fails that drop only: no record, and the run goes on.
    A fault in the ledger or in any other action stops the run at once, so a commit that was not
    pushed is never followed by a delete. Either way the run returns 1.
    """
    if cfg.dry_run:
        for a in actions:
            _say("PLAN %s %s %s" % (a.kind, a.name, a.reason))
        print("SUMMARY dry run, %d actions planned, nothing written" % len(actions))
        return 0
    done = failed = 0
    for a in actions:
        try:
            status = _do(a, nexus, ledger, skopeo, summaries, cfg, now, env, workdir)
        except (NexusError, LedgerError, OSError, ValueError) as err:
            _say(_fault_line(a, err))
            if a.kind == "check" and isinstance(err, (NexusError, OSError)):
                failed += 1
                continue
            _say("SUMMARY stopped after %d of %d actions" % (done, len(actions)))
            return 1
        if a.kind == "wait-log":
            seal = next((x for x in a.assets if x.path == a.name + "/" + SUMS), None)
            if seal is not None and now - seal.created > timedelta(hours=1):
                _say("WARN NO_LOG_YET %s sealed over an hour ago and still no gateway log; is the logger down?"
                     % a.name)
        done += 1
        _say("OK %s %s" % (a.name, status))
    if failed:
        _say("SUMMARY %d actions done, %d failed" % (done, failed))
        return 1
    print("SUMMARY %d actions done" % done)
    return 0


def main(argv=None, env=None):
    env = os.environ if env is None else env
    need = ["NEXUS_URL", "NEXUS_DOCKER", "INTAKE_JOB_USER", "INTAKE_JOB_PASSWORD", "BUNDLES_URL", "BUNDLES_TOKEN",
            "INTAKE_SOURCES"]
    missing = [k for k in need if not env.get(k)]
    if missing:
        _say("ERROR BAD_CONFIG missing variables: %s" % ", ".join(missing))
        return 1
    try:
        cfg = Config.from_env(env)
    except ConfigError as err:
        _say("ERROR %s %s" % (err.code, err))
        return 1
    cafile = env.get("LAB_CA") or None
    tmp = tempfile.mkdtemp(prefix="intake-")
    skopeo = None
    try:
        nexus = Nexus(env["NEXUS_URL"], env["INTAKE_JOB_USER"], env["INTAKE_JOB_PASSWORD"], cafile)
        ledger = Ledger(os.path.join(tmp, "ledger"), env["BUNDLES_URL"], env["BUNDLES_TOKEN"], cafile)
        assets = nexus.assets(RAW)
        ledger.clone()
        summaries = {}
        for name in sorted({_top(a.path) for a in assets}):
            if DROP.match(name) and nexus.head("intake-log", name + ".json"):
                try:
                    summaries[name] = json.loads(nexus.get("intake-log", name + ".json").decode("utf-8"))
                except ValueError:
                    pass  # an unreadable summary counts as none yet
        now = datetime.now(timezone.utc)
        actions = plan(assets, ledger.records(), summaries, now, cfg)
        if not cfg.dry_run:
            skopeo = Skopeo(env["NEXUS_DOCKER"], env["INTAKE_JOB_USER"], env["INTAKE_JOB_PASSWORD"], cafile)
        return run(actions, nexus, ledger, skopeo, summaries, cfg, now, env, os.path.join(tmp, "drops"))
    except (NexusError, LedgerError, OSError) as err:
        _say("ERROR %s %s" % ("LEDGER" if isinstance(err, LedgerError) else "NEXUS", err))
        return 1
    finally:
        if skopeo:
            skopeo.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
