#!/usr/bin/env python3
"""Check that one end-to-end run joins up (story P1-F2-S7).

The playbook fills a run folder from three places: the DMZ's catalog and acquire ledger, the
intake's ledger, and quarantine-raw. This script reads only that folder. It never calls out.

    e2e_join.py check <dir>

prints one line per break (`BREAK <rule> <subject> <detail>`), then `JOIN OK` or `JOIN <n> breaks`,
and writes `<dir>/join.json` as {"ok": bool, "breaks": [{rule, subject, detail}]}. Exit 0 when every
rule holds, 1 when any breaks, 2 when the folder can't be read (no join.json then).

The folder:

    merge.json                   merge_commit, pipeline_iid, dmz_mr, merged_at
    entries/*.yaml               the DMZ catalog's entries at the merge commit
    sent/<drop>.json             every file of the acquire ledger, this run's and older
    drops/<drop>/intake.json     the intake's record of the drop (drops/<drop>.json on its ledger)
    drops/<drop>/SHA256SUMS      from quarantine-raw
    drops/<drop>/records/...     every record file in quarantine-raw, same paths as in the drop
    imports/<drop>.json          the catalog import's record

"This run's" drops are the `sent/` files whose pipeline_iid is merge.json's. The rules:

  UNCOVERED          a catalog entry's pin is in no ledger file (any run). A whole-repo entry needs one
                     pin of its id. A vendor feed must be in this run's feed record.
  NO_RECORD          a pin or feed file this run sent has no content record in its drop.
  EXTRA_RECORD       a pin or feed file has two or more.
  STRAY_RECORD       a record in the drop belongs to nothing this run sent.
  WRONG_COMMIT       a record, or this run's ledger file, has a catalog_commit other than the merge commit.
  NOT_LOADED         the intake did not load the drop.
  SUMS_MISMATCH      the intake's sums_sha256 is not the hash of the drop's SHA256SUMS.
  RECORD_NOT_IN_SUMS a record file's hash is not its line in SHA256SUMS.
  NO_IMPORT          the catalog drop has no import record, or one for another commit.

The pin keys come from the acquire side's own ledger.py, so the two can't drift apart.
Python 3.12, standard library plus PyYAML (through ledger.py).
"""
import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "seed", "dmz-acquire", "bin"))
import ledger  # noqa: E402

SUMS = "SHA256SUMS"
SUMS_LINE = re.compile(r"^([0-9a-f]{64})  (.*)$")
OCI_KEY = re.compile(r"^oci:(?P<repo>.+)@(?P<digest>sha256:[0-9a-f]{64}):(?P<platforms>[^:@]*)$")
GOOD_IMPORTS = ("mr-opened", "no-change")


class RunError(Exception):
    """The run folder can't be read. The CLI exits 2."""


@dataclass
class Break:
    rule: str
    subject: str
    detail: str


@dataclass
class Rec:
    data: dict
    sha256: str   # of the file's bytes, as quarantine-raw holds it


@dataclass
class Drop:
    name: str
    sent: dict                      # its sent/<drop>.json
    intake: dict = None             # drops/<drop>/intake.json
    sums: bytes = None              # drops/<drop>/SHA256SUMS
    records: dict = field(default_factory=dict)   # "records/oci/x.json" -> Rec


@dataclass
class Run:
    dir: str
    merge: dict
    entries: list
    sent: dict                      # drop -> record, every ledger file
    drops: dict                     # drop -> Drop, this run's only
    imports: dict                   # drop -> import record


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise RunError("%s: %s" % (path, e.strerror or e))


def _json(path):
    raw = _read(path)
    try:
        return json.loads(raw.decode("utf-8")), raw
    except ValueError as e:
        raise RunError("%s is not valid JSON: %s" % (path, e))


def load_run(path):
    merge_path = os.path.join(path, "merge.json")
    merge, _ = _json(merge_path)
    if not (isinstance(merge, dict) and isinstance(merge.get("merge_commit"), str) and ledger.HEX40.fullmatch(merge["merge_commit"])):
        raise RunError("%s needs a 40-hex merge_commit" % merge_path)
    try:
        iid = int(merge.get("pipeline_iid"))
    except (TypeError, ValueError):
        raise RunError("%s needs a pipeline_iid" % merge_path)
    merge["pipeline_iid"] = iid
    entries_dir = os.path.join(path, "entries")
    if not os.path.isdir(entries_dir):
        raise RunError("%s is missing" % entries_dir)
    try:
        entries = [e for e in ledger.load_entries(entries_dir) if isinstance(e, dict)]
    except Exception as e:   # bad YAML; the caller exits 2
        raise RunError("entries/ can't be read: %s" % e)
    sent = {}
    sent_dir = os.path.join(path, "sent")
    if not os.path.isdir(sent_dir):
        raise RunError("%s is missing" % sent_dir)
    for name in sorted(os.listdir(sent_dir)):
        if not name.endswith(".json"):
            continue
        rec, _ = _json(os.path.join(sent_dir, name))
        try:
            ledger.check_record(rec)
        except ledger.LedgerError as e:
            raise RunError("sent/%s: %s" % (name, e))
        sent[rec["drop"]] = rec
    drops = {}
    for name, rec in sent.items():
        if rec["pipeline_iid"] != iid:
            continue
        d = Drop(name, rec)
        base = os.path.join(path, "drops", name)
        if os.path.isfile(os.path.join(base, "intake.json")):
            d.intake, _ = _json(os.path.join(base, "intake.json"))
        if os.path.isfile(os.path.join(base, SUMS)):
            d.sums = _read(os.path.join(base, SUMS))
        rdir = os.path.join(base, "records")
        for folder, _dirs, files in os.walk(rdir):
            for fname in sorted(files):
                full = os.path.join(folder, fname)
                data, raw = _json(full)
                if not isinstance(data, dict):
                    raise RunError("%s is not a JSON object" % full)
                rel = "records/" + os.path.relpath(full, rdir).replace(os.sep, "/")
                d.records[rel] = Rec(data, hashlib.sha256(raw).hexdigest())
        drops[name] = d
    imports = {}
    imp_dir = os.path.join(path, "imports")
    if os.path.isdir(imp_dir):
        for name in sorted(os.listdir(imp_dir)):
            if name.endswith(".json"):
                imports[name[:-5]], _ = _json(os.path.join(imp_dir, name))
    return Run(path, merge, entries, sent, drops, imports)


# ---- matching ---------------------------------------------------------------------------

def _is_feed(entry):
    return entry.get("ecosystem") == "raw" and bool((entry.get("source") or {}).get("feed"))


def _sha(digest):
    return digest.split(":", 1)[1] if isinstance(digest, str) and digest.startswith("sha256:") else None


def match(pin, eco, records):
    """The records in `records` that are the content record of one sent pin.

    By kind, read from the key:
      oci   ecosystem oci, the same index digest, and a source_url on the same repo
      rpm   the same NEVRA (an epoch stays in it) under the pin's repo URL, and the same sha256
      rpm-repo (a whole-repo entry)   the same product_id and NEVRA, and the same sha256
      raw   source_url is the pin's URL and the digest is its sha256
      ocp   ecosystem ocp, product_id is the pin's id, and a non-empty archives list
      catalog   ecosystem catalog
    `eco` is the drop's kind; a key that doesn't belong to it matches nothing.
    """
    key = pin.get("key") or ""
    pid = pin.get("id")
    want_sha = pin.get("sha256")
    out = []
    if eco == "catalog" and key.startswith(ledger.CATALOG_PREFIX):
        return [r for r in records if r.get("ecosystem") == "catalog"]
    if eco == "oci" and key.startswith("oci:"):
        m = OCI_KEY.match(key)
        if not m:
            return []
        for r in records:
            url = r.get("source_url") or ""
            repo = url[len("docker://"):].rsplit("@", 1)[0] if url.startswith("docker://") else None
            if r.get("ecosystem") == "oci" and r.get("digest") == m.group("digest") and repo == m.group("repo"):
                out.append(r)
        return out
    if eco == "rpm" and key.startswith(ledger.REPO_PREFIX):
        for r in records:
            nevra = r.get("nevra")
            if (r.get("ecosystem") == "rpm" and isinstance(nevra, str) and r.get("product_id") == pid
                    and key == ledger.repo_pin_key(pid, nevra) and (not want_sha or _sha(r.get("digest")) == want_sha)):
                out.append(r)
        return out
    if eco == "rpm" and key.startswith("rpm:"):
        for r in records:
            nevra = r.get("nevra")
            if r.get("ecosystem") != "rpm" or not isinstance(nevra, str) or not key.endswith(":" + nevra):
                continue
            repo = key[len("rpm:"):-(len(nevra) + 1)]   # a NEVRA's epoch has a colon, so cut by the NEVRA, not the last colon
            if (r.get("source_url") or "").startswith(repo) and (not want_sha or _sha(r.get("digest")) == want_sha):
                out.append(r)
        return out
    if eco == "raw" and key.startswith("raw:"):
        url, _, sha = key[len("raw:"):].rpartition(":")
        return [r for r in records if r.get("ecosystem") == "raw" and r.get("source_url") == url
                and _sha(r.get("digest")) == sha]
    if eco == "ocp" and key.startswith("ocp:"):
        return [r for r in records if r.get("ecosystem") == "ocp" and r.get("product_id") == pid
                and isinstance(r.get("archives"), list) and r["archives"]]
    return out


def _feed_matches(feed, records):
    """The records of one feed file: the feed's id, the file name, and its sha256."""
    return [r for r in records if r.get("ecosystem") == "raw" and r.get("product_id") == feed.get("id")
            and str(r.get("drop_path") or "").rsplit("/", 1)[-1] == feed.get("file")
            and _sha(r.get("digest")) == feed.get("sha256")]


def _claims(run, drop):
    """(breaks, claimed record paths) for one drop: a record for each pin and feed file it sent."""
    breaks, claimed = [], set()
    items = [r for r in drop.records.items()]
    recs = [r.data for _, r in items]

    def claim(subject, found):
        hit = [(p, r) for p, r in items if any(r.data is d for d in found)]
        claimed.update(p for p, _ in hit)
        if not hit:
            breaks.append(Break("NO_RECORD", subject, "no record in %s" % drop.name))
        elif len(hit) > 1:
            breaks.append(Break("EXTRA_RECORD", subject, "%d records in %s: %s" % (len(hit), drop.name, ", ".join(p for p, _ in hit))))

    for pin in drop.sent["pins"]:
        claim("%s %s" % (pin["id"], pin["key"]), match(pin, drop.sent["eco"], recs))
    for feed in drop.sent.get("feeds") or []:
        claim("%s %s" % (feed["id"], feed["file"]), _feed_matches(feed, recs))
    return breaks, claimed


def _owners(run, drop):
    """The product ids a drop's metadata and evidence may belong to."""
    ids = {p["id"] for p in drop.sent["pins"]} | {f["id"] for f in drop.sent.get("feeds") or []}
    if drop.sent["eco"] == "rpm":   # a whole-repo entry sends its metadata and key every run
        ids |= {e.get("id") for e in run.entries if ledger.is_whole_repo(e)}
    return ids


# ---- the rules --------------------------------------------------------------------------

def covered(run):
    sent_keys, sent_ids = set(), set()
    for rec in run.sent.values():
        for p in rec["pins"]:
            sent_keys.add(p["key"])
            sent_ids.add((p["id"], p["key"]))
    feeds_now = {f["id"] for d in run.drops.values() if d.sent["eco"] == "feed" for f in d.sent.get("feeds") or []}
    out = []
    for e in run.entries:
        pid = e.get("id")
        if ledger.is_whole_repo(e):
            if not any(i == pid and k.startswith(ledger.repo_key_prefix(pid)) for i, k in sent_ids):
                out.append(Break("UNCOVERED", str(pid), "a whole-repo entry with no pin in any ledger file"))
        elif _is_feed(e):
            if pid not in feeds_now:
                out.append(Break("UNCOVERED", str(pid), "a feed that this run's feed record does not list"))
        else:
            for p in ledger.pin_keys(e):
                if p["key"] not in sent_keys:
                    out.append(Break("UNCOVERED", str(pid), "pin %s is in no ledger file" % p["key"]))
    return out


def one_record(run):
    out = []
    for name in sorted(run.drops):
        out.extend(_claims(run, run.drops[name])[0])
    return out


def no_stray(run):
    out = []
    for name in sorted(run.drops):
        drop = run.drops[name]
        claimed = _claims(run, drop)[1]
        owners = _owners(run, drop)
        for path in sorted(drop.records):
            if path in claimed:
                continue
            rec = drop.records[path].data
            eco, pid = rec.get("ecosystem"), rec.get("product_id")
            if eco == "evidence":
                # evidence_for is the kind (oci or rpm); the owner is the product_id
                if rec.get("evidence_for") == drop.sent["eco"] and pid in owners:
                    continue
                why = "evidence for %s %s names nothing %s sent" % (rec.get("evidence_for"), pid, name)
            elif rec.get("metadata_type") and eco in ("rpm", "raw") and drop.sent["eco"] in ("rpm", "raw") and pid in owners:
                continue   # repository metadata of an entry that sent a package
            else:
                why = "%s record of %s matches no pin or feed file that %s sent" % (eco, pid, name)
            out.append(Break("STRAY_RECORD", "%s/%s" % (name, path), why))
    return out


def commit(run):
    want = run.merge["merge_commit"]
    out = []
    for name in sorted(run.drops):
        drop = run.drops[name]
        if drop.sent.get("catalog_commit") != want:
            out.append(Break("WRONG_COMMIT", "sent/%s.json" % name, "catalog_commit %s, merge commit %s" % (drop.sent.get("catalog_commit"), want)))
        for path in sorted(drop.records):
            got = drop.records[path].data.get("catalog_commit")
            if got != want:
                out.append(Break("WRONG_COMMIT", "%s/%s" % (name, path), "catalog_commit %s, merge commit %s" % (got, want)))
    return out


def _sums_map(raw):
    out = {}
    for line in raw.decode("utf-8", "replace").splitlines():
        m = SUMS_LINE.match(line)
        if m:
            out[m.group(2)] = m.group(1)
    return out


def intake(run):
    out = []
    for name in sorted(run.drops):
        drop = run.drops[name]
        if drop.intake is None:
            out.append(Break("NOT_LOADED", name, "no intake record"))
            continue
        status = drop.intake.get("status")
        if status != "loaded":
            codes = ",".join(str(r.get("code")) for r in drop.intake.get("reasons") or [] if isinstance(r, dict))
            out.append(Break("NOT_LOADED", name, "status %s%s" % (status, " (%s)" % codes if codes else "")))
            continue
        if drop.sums is None:
            out.append(Break("SUMS_MISMATCH", name, "no %s in quarantine-raw" % SUMS))
            continue
        have = hashlib.sha256(drop.sums).hexdigest()
        if drop.intake.get("sums_sha256") != have:
            out.append(Break("SUMS_MISMATCH", name, "intake sums_sha256 %s, %s hashes to %s" % (drop.intake.get("sums_sha256"), SUMS, have)))
        listed = _sums_map(drop.sums)
        for path in sorted(drop.records):
            if path not in listed:
                out.append(Break("RECORD_NOT_IN_SUMS", "%s/%s" % (name, path), "not listed in %s" % SUMS))
            elif listed[path] != drop.records[path].sha256:
                out.append(Break("RECORD_NOT_IN_SUMS", "%s/%s" % (name, path), "file hash %s, %s lists %s" % (drop.records[path].sha256, SUMS, listed[path])))
    return out


def imported(run):
    """The catalog drop of this run has an import record for the merge commit."""
    out = []
    want = run.merge["merge_commit"]
    drops = sorted(n for n, d in run.drops.items() if d.sent["eco"] == "catalog")
    if not drops:
        return [Break("NO_IMPORT", "catalog", "this run sent no catalog drop")]
    for name in drops:
        rec = run.imports.get(name)
        if rec is None:
            out.append(Break("NO_IMPORT", name, "no imports/%s.json" % name))
        elif rec.get("dmz_commit") != want:
            out.append(Break("NO_IMPORT", name, "import dmz_commit %s, merge commit %s" % (rec.get("dmz_commit"), want)))
        elif rec.get("status") not in GOOD_IMPORTS:
            out.append(Break("NO_IMPORT", name, "import status %s" % rec.get("status")))
    return out


def check(path):
    run = load_run(path)
    return covered(run) + one_record(run) + no_stray(run) + commit(run) + intake(run) + imported(run)


# ---- command line -----------------------------------------------------------------------

def _line(text):
    return " ".join(str(text).split())


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check that an end-to-end run joins up.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("dir")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        breaks = check(args.dir)
    except RunError as e:
        print("ERROR %s" % _line(e), file=sys.stderr)
        return 2
    for b in breaks:
        print("BREAK %s %s %s" % (b.rule, _line(b.subject), _line(b.detail)))
    print("JOIN OK" if not breaks else "JOIN %d breaks" % len(breaks))
    try:
        with open(os.path.join(args.dir, "join.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"ok": not breaks, "breaks": [asdict(b) for b in breaks]}, f, indent=2, sort_keys=True)
            f.write("\n")
    except OSError as e:
        print("ERROR join.json: %s" % (e.strerror or e), file=sys.stderr)
        return 2
    return 0 if not breaks else 1


if __name__ == "__main__":
    sys.exit(main())
