"""Build and check the vetting record per file (story P1-F4-S4, #87).

A drop's verdict file says what the job decided about each item. The job also writes one record
for every file, image or OpenShift archive in the drop, under
`records/sha256/<xx>/<sha256>/<drop>/<16 hex>.json`. `<xx>` is the first two hex digits of the
hash and the next folder is the whole hash, so no folder holds many thousands of entries, and the
promotion step can still find every record about a file by listing one folder. The last part is
the first 16 hex digits of the SHA-256 of the file's path in the drop, so two paths with the same
bytes get two records. No path is built from a name the DMZ chose.

A record copies the item's checks, verdict, code and notes as they are. It never carries an
approval: only the promotion job writes that. Story P1-F4-S5 adds `analysis` (what the SBOM and
scan pass found) and `reports` (the files made, and where they are). Neither holds a path of this
job, and neither changes the verdict. Story P1-F4-S7 adds `decision` (auto, approval or blocked,
with the reasons), made by policy.py and handed in. The job checks every record against the schema in
the reviewed catalog before it writes anything, and a failure names the field, never its value.
Python 3.12 and python3-jsonschema (an AlmaLinux package in the vet-tools image).
"""
import copy
import hashlib
import json
import re

import jsonschema

SCHEMA_FILE = "catalog/schema/vetting-record.schema.json"  # in the catalog clone
# Copied from catalog/schema/catalog-entry.schema.json (the id pattern), so a value that
# can't be a catalog id is recorded as null instead of failing the schema.
_ID = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$")
_DIGIT = re.compile(r"[0-9]{1,18}")  # at most 18 digits, so int() can never fail
# "pipeline": a merge to the vet catalog's main starts vetting (P1-F4-S6). The record names who
# started the run, so that run is not made to look like "web".
_SOURCES = ("schedule", "web", "pipeline")
_SCAN_FILE_KEYS = ("name", "sha256", "version", "build_time", "signatures", "flevel")
_MATCH_KEYS = ("entry", "by", "value")


class RecordInvalid(Exception):
    """A record does not fit the schema. It names the field and the schema keyword, never a value."""

    def __init__(self, where, keyword):
        super().__init__("a record is invalid at %s (%s)" % (where, keyword))
        self.where, self.keyword = where, keyword


class RunInfoError(ValueError):
    """A GitLab variable the pipeline block needs is missing or wrong."""


def _hex(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def subjects(item):
    """The things to write a record about for one drop_map.Item, in a fixed order."""
    if item.kind == "image":
        out = [{"kind": "image", "sha256": i["digest"].removeprefix("sha256:"), "drop_path": item.path,
                "platform": i["platform"]} for i in item.images]
        return sorted(out, key=lambda s: s["sha256"])
    if item.kind == "ocp":
        out = [{"kind": "ocp-archive", "sha256": sha, "drop_path": path} for path, sha, _ in item.files]
        return sorted(out, key=lambda s: s["drop_path"])
    subject = {"kind": "file", "sha256": item.sha256, "drop_path": item.path}
    if getattr(item, "digests", None):  # only when there are some: records without them stay as they were
        subject["digests"] = copy.deepcopy(item.digests)  # any shape: the schema refuses a bad one
    return [subject]


def path_for(drop, subject):
    """Where the record goes in the vetting branch. Only hashes and the drop's name are in it."""
    sha = subject["sha256"]
    return "records/sha256/%s/%s/%s/%s.json" % (sha[:2], sha, drop, _hex(subject["drop_path"])[:16])


def _whole(env, name):
    text = _need(env, name)
    if not _DIGIT.fullmatch(text) or int(text) < 1:
        raise RunInfoError("%s is not a whole number of 1 or more" % name)
    return int(text)


def _need(env, name):
    value = env.get(name)
    if not isinstance(value, str) or not value:
        raise RunInfoError("%s is not set" % name)
    return value


def run_info(env):
    """The record's `pipeline` block, from GitLab's CI variables."""
    source = _need(env, "CI_PIPELINE_SOURCE")
    if source not in _SOURCES:
        raise RunInfoError("CI_PIPELINE_SOURCE is not one of %s" % ", ".join(_SOURCES))
    url = _need(env, "CI_PIPELINE_URL")
    if not url.startswith("https://"):  # the schema asks for https; one error here beats one per drop
        raise RunInfoError("CI_PIPELINE_URL is not an https:// address")
    return {"project": _need(env, "CI_PROJECT_PATH"), "id": _whole(env, "CI_PIPELINE_ID"),
            "url": url, "job_id": _whole(env, "CI_JOB_ID"), "source": source,
            "started_by": {"login": _need(env, "GITLAB_USER_LOGIN"), "id": _whole(env, "GITLAB_USER_ID")}}


def _product_id(item):
    """The catalog's match once the item has one (S3); before that, the DMZ's label. Pattern-checked."""
    if "catalog_match" in item:
        value = (item["catalog_match"] or {}).get("entry")
    else:
        value = item.get("product_id")
    return value if isinstance(value, str) and _ID.fullmatch(value) else None


def _scan_db(db):
    return {"feed_drop": db["feed_drop"],
            "files": [{k: f[k] for k in _SCAN_FILE_KEYS} for f in db["files"]],
            "age_days": db["age_days"], "notes": list(db["notes"])}


def analysis_block(a):
    """The record's `analysis` for one analyse.Analysis. Plain data, no path of the job and no `detail`.

    `detail` is left out on purpose: it is free text for the log. `coverage`, `counts`, `gated` and
    `truncated` are there only when grype ran, and `secrets` only when Trivy's scan ran. A failed
    analysis keeps whatever finished, so it shows which parts are missing.
    """
    block = {"status": a.status, "code": a.code}
    if a.vuln_db:
        block["vuln_db"] = dict(a.vuln_db)
    if a.counts:
        block["coverage"] = [dict(c) for c in a.coverage]
        block["counts"] = dict(a.counts)
        block["gated"] = [dict(g) for g in a.gated]
        block["truncated"] = bool(a.truncated)
    if "secrets" in a.files:
        block["secrets"] = [dict(x) for x in a.secrets]
        block["secrets_total"] = a.secrets_total
        block["secrets_truncated"] = bool(a.secrets_truncated)
    return block


def analysis_summary(a):
    """`analysis_block` without `gated` and `secrets`: the small form that goes on the verdict's item."""
    block = analysis_block(a)
    block.pop("gated", None)
    block.pop("secrets", None)
    return block


def build(verdict, pipeline, analyses=None, reports=None, decisions=None):
    """One (path, record) per subject of every item in the verdict. Never an approval.

    `analyses` is {sha256: analyse.Analysis} and `reports` is {sha256: [{kind, path, sha256, location}]}
    (reports.write_reports). A subject with no entry gets no `analysis` or no `reports`, and a run
    without the pass builds the records of story P1-F4-S4 as before.

    `decisions` is {(item path, subject sha256): the block of `Decision.record`}. It is keyed by item as
    well as by hash because the same bytes can sit in two items, one rejected and one not. A subject with
    no entry gets no `decision`.
    """
    analyses, reports, decisions = analyses or {}, reports or {}, decisions or {}
    if verdict["drop_check"]["result"] == "failed":
        return []
    drop = verdict["drop"]
    out = []
    for item in verdict["items"]:
        archives = [{"path": s["drop_path"], "sha256": s["sha256"]}
                    for s in item["subjects"] if s["kind"] == "ocp-archive"]
        for s in item["subjects"]:
            subject = dict(s, item_path=item["path"])
            if s["kind"] == "ocp-archive":
                subject["set"] = list(archives)
            rec = {"schema_version": 1, "subject": subject, "drop": drop, "record_path": item["record_path"],
                   "product_id": _product_id(item), "catalog_commit": verdict["catalog_commit"],
                   "checks": [dict(c) for c in item["checks"]], "verdict": item["verdict"],
                   "code": item["code"], "notes": list(item["notes"]), "tools": [dict(t) for t in verdict["tools"]],
                   "tools_image": verdict["tools_image"], "vetted_at": verdict["vetted_at"],
                   "pipeline": copy.deepcopy(pipeline)}
            if "catalog_match" in item:
                m = item["catalog_match"]
                rec["catalog_match"] = None if m is None else {k: m[k] for k in _MATCH_KEYS}
            if verdict.get("scan_db") is not None:
                rec["scan_db"] = _scan_db(verdict["scan_db"])
            if s["sha256"] in analyses:
                rec["analysis"] = analysis_block(analyses[s["sha256"]])
            if reports.get(s["sha256"]):
                rec["reports"] = copy.deepcopy(reports[s["sha256"]])
            if (item["path"], s["sha256"]) in decisions:
                rec["decision"] = copy.deepcopy(decisions[(item["path"], s["sha256"])])
            out.append((path_for(drop, s), rec))
    return out


def _where(error):
    return "$" + "".join("[%d]" % p if isinstance(p, int) else ".%s" % p for p in error.absolute_path)


def load_validator(schema_path):
    """Read the schema once. -> a function that raises RecordInvalid for a record that doesn't fit.

    A schema that is itself wrong raises jsonschema.SchemaError here, before any record is built.
    """
    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)

    def validate(record):
        errors = sorted(validator.iter_errors(record), key=lambda e: [str(p) for p in e.absolute_path])
        if errors:
            raise RecordInvalid(_where(errors[0]), errors[0].validator)

    return validate
