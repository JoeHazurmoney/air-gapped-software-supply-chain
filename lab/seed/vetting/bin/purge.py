"""The rule for deleting rejected and refused items from quarantine (story P1-F5-S3, #239).

The promotion job's `auto` run ends with a purge step. This module holds the rule and builds the removal
record. It reads nothing, writes nothing and calls no service, so every case can be tested with plain
dicts. The job (`promote.py`) reads the records, the refusals and the index, and acts on the answer.

A hash may be purged when all of these hold:
  1. Every record of it, in every drop, is dead: its verdict is `rejected`, its decision is `blocked`,
     or a refusal covers it. A record with no decision is not dead, so it saves the hash.
  2. The newest of those decisions is older than the window. A missing or bad time never counts as old.
  3. The hash has no approved index entry. Promotion owns that case.
The fourth rule, that no unvetted drop lists the copy, needs the ledger and the drops' own indexes,
so the job checks it (`qrefs.needed_by`).

The vetting job must never import this module. Python 3.12, standard library only
(`records` is pure here: only its path helper is used).
"""
import re
from datetime import datetime, timedelta, timezone

import records

DEFAULT_DAYS = 30
MAX_DAYS = 3650
_DAYS = re.compile(r"[0-9]{1,4}")
_TIME = "%Y-%m-%dT%H:%M:%SZ"


def window_days(env):
    """PROMOTE_REJECTED_DAYS as a whole number of days from 0 to 3650. Unset or empty is 30. Else a ValueError."""
    text = env.get("PROMOTE_REJECTED_DAYS")
    if text is None or text == "":
        return DEFAULT_DAYS
    if not isinstance(text, str) or not _DAYS.fullmatch(text) or int(text) > MAX_DAYS:
        raise ValueError("PROMOTE_REJECTED_DAYS is not a whole number of days from 0 to %d" % MAX_DAYS)
    return int(text)


def parse_time(text):
    """A UTC time as the job writes it (2026-11-27T10:00:00Z), or None for anything else."""
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, _TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def format_time(when):
    return when.astimezone(timezone.utc).strftime(_TIME)


def key(record):
    """What names a record: its path on the vetting branch. A refusal is looked up by this."""
    return getattr(record, "rel", None) or records.path_for(record["drop"], record["subject"])


def _decision(record):
    d = record.get("decision")
    result = d.get("result") if isinstance(d, dict) else None
    return result if result in ("auto", "approval", "blocked") else None


def may_move(record):
    """Could this record's content move in some mode? The same rule as `promote.promotable(record, "approve")`.

    It is repeated here so this module imports nothing from the job. A test holds the two together.
    """
    decision, verdict = _decision(record), record.get("verdict")
    if decision not in ("auto", "approval"):
        return False
    return verdict == "passed" or (verdict == "not-checkable" and decision == "approval")


def dead_reason(record, refused):
    """Why this record can never move: "refused", "rejected" or "blocked". None for a live record.

    `refused` is true when a refusal entry covers the record. A refusal wins, because the person's
    decision is the newer fact. A record is blocked only when its decision says `blocked`.

    A record with no decision is not dead, unless its verdict is `rejected`. Nobody ruled on it, so
    its bytes stay. The lab holds such records from before the policy step existed (some passed).
    A re-vet gives them a decision.
    """
    if refused:
        return "refused"
    if may_move(record):
        return None
    if record.get("verdict") == "rejected":
        return "rejected"
    return "blocked" if _decision(record) == "blocked" else None


def decided_at(record, refusal):
    """When the decision was made, as a datetime, or None when the time is missing or bad.

    A refused record is dated by its refusal's `refused_at`, a rejected or blocked one by `vetted_at`.
    """
    if refusal is not None:
        return parse_time(refusal.get("refused_at") if isinstance(refusal, dict) else None)
    return parse_time(record.get("vetted_at"))


def _code(record):
    """A short code for the removal record: the record's own code, else its first decision reason."""
    if isinstance(record.get("code"), str):
        return record["code"]
    d = record.get("decision")
    reasons = d.get("reasons") if isinstance(d, dict) else None
    if isinstance(reasons, list) and reasons and isinstance(reasons[0], dict) and isinstance(reasons[0].get("code"), str):
        return reasons[0]["code"]
    return None


def candidates(recs, refusals, is_approved, now, window):
    """The hashes whose quarantine copies may go, as a list of dicts, sorted by hash.

    - `recs`: every vetting record the job could read.
    - `refusals`: {key(record): refusal entry} for the records a refusal covers.
    - `is_approved(hex64)`: true when the hash has an approved index entry. It is asked last, only for
      hashes that passed the other rules, so the job reads the index no more than it must.
    - `now` and `window`: older than the window means `now - newest >= window` whole days.

    Each candidate is `{sha256, kind, why, newest, items}`. `kind` and `why` are the newest decision's.
    `items` lists `{record, why, at}` for every record of the hash, in path order.
    """
    by_hash = {}
    for r in recs:
        by_hash.setdefault(r["subject"]["sha256"], []).append(r)
    out = []
    for hx in sorted(by_hash):
        items = []
        for r in sorted(by_hash[hx], key=key):
            refusal = refusals.get(key(r))
            why = dead_reason(r, refusal is not None)
            if why is None:
                items = None  # a live record saves the hash
                break
            items.append({"record": r, "why": why, "at": decided_at(r, refusal)})
        if not items or any(i["at"] is None for i in items):
            continue
        newest = max(items, key=lambda i: i["at"])
        if now - newest["at"] < timedelta(days=window):
            continue
        if is_approved(hx):
            continue
        out.append({"sha256": hx, "kind": newest["record"]["subject"]["kind"], "why": newest["why"],
                    "newest": newest["at"], "items": items})
    return out


def removal_entry(candidate, now, window, run):
    """The record that says these bytes were removed, and why. `run` is the job's `{project, id, url, job_id}`.

    It is pushed before the delete. `window_days` is the window this run used, so an early purge shows.
    """
    recs = []
    for i in candidate["items"]:
        r = i["record"]
        recs.append({"drop": r["drop"], "record_path": key(r), "record_sha256": getattr(r, "file_sha256", None),
                     "why": i["why"], "code": _code(r)})
    return {"schema_version": 1, "sha256": candidate["sha256"], "kind": candidate["kind"],
            "removed_at": format_time(now), "window_days": window,
            "newest_decision_at": format_time(candidate["newest"]), "records": recs, "pipeline": dict(run)}
