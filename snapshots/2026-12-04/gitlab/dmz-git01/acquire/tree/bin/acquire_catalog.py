#!/usr/bin/env python3
"""Bundle the DMZ catalog for the vetting enclave (story P1-F1-S5).

The DMZ catalog decides what is acquired. The enclave's own catalog decides what may be
promoted. This job sends each new DMZ catalog commit inward as one git bundle, in its own
`-catalog` drop. A person in the enclave reviews the result before it counts.

1. Check that --catalog-commit is the clone's HEAD or refs/heads/main.
2. Work out the pin key, `catalog:` plus the tree id of `<commit>:catalog`. A commit that
   changes only the CI file or the README has the same tree, so it sends nothing. If that
   key is in the ledger's skip file (--sent), print SKIP and stop.
3. Refuse a shallow clone. The enclave checks ancestry, so it needs full history.
4. `git bundle create` of refs/heads/main, then `git bundle verify` and `list-heads`. The
   bundle's only head must be `<commit> refs/heads/main`.
5. Write one acquisition record (catalog/schema/acquisition-record.schema.json), validated
   when --schema is given, then move the bundle and the record into the drop. The drop's
   files are `content/catalog/dmz-catalog-<commit12>.bundle` and
   `records/catalog/dmz-catalog.json`. --records holds a copy of the record.

The record's source_url comes from --source-url. It never carries a credential: a URL
with an `@` is refused (BAD_SOURCE_URL). The git commands run offline on the clone, with
GIT_TERMINAL_PROMPT=0.

    acquire_catalog.py --catalog <clone>/catalog/entries --catalog-commit <sha> \
        --repo <clone> --source-url https://<host>/<project>.git \
        --records records/catalog --work /tmp/catalog-work --drop <dir> \
        [--schema <schema>] [--sent <file>] [--pins-out <file>]

Runs on the distro's Python 3.12 in the acquire-tools image (AlmaLinux 10).
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import ledger

SCHEMA_VERSION = 1
CATALOG_ID = ledger.CATALOG_ID
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
SOURCE_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._~/-]+$")
URL_CRED_RE = re.compile(r"(://)[^/@\s]*@")


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(repo, *args):
    """Run git in repo and return its stdout, stripped. A failure is a GIT_FAILED error."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    argv = ["git"] + (["-C", repo] if repo else []) + list(args)
    try:
        p = subprocess.run(argv, capture_output=True, env=env)
    except FileNotFoundError as e:
        raise AcquireError("GIT_FAILED", "git is not installed") from e
    out = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        raise AcquireError("GIT_FAILED", URL_CRED_RE.sub(r"\1***@", f"git {args[0]} exited {p.returncode}: {err}"))
    return out


def catalog_key(repo, commit):
    """`catalog:<tree id of <commit>:catalog>`. It ignores everything outside catalog/."""
    try:
        tree = _git(repo, "rev-parse", "--verify", f"{commit}:catalog")
    except AcquireError as e:
        raise AcquireError("NO_CATALOG", f"{commit} has no catalog/ folder: {e}") from e
    if not COMMIT_RE.fullmatch(tree):
        raise AcquireError("NO_CATALOG", f"{commit}:catalog is not a tree id: {tree!r}")
    return ledger.CATALOG_PREFIX + tree


def make_bundle(repo, commit, out_path):
    """Bundle refs/heads/main with full history, check it, and require its one head to be commit."""
    _git(repo, "bundle", "create", out_path, "refs/heads/main")
    _git(repo, "bundle", "verify", out_path)
    heads = _git(None, "bundle", "list-heads", out_path).splitlines()
    want = f"{commit} refs/heads/main"
    if [h.strip() for h in heads] != [want]:
        raise AcquireError("BAD_BUNDLE", f"the bundle's heads are {heads!r}; they must be only {want!r}")


def git_version():
    out = _git(None, "--version")
    m = re.search(r"([0-9]+(\.[0-9A-Za-z]+)+)", out)
    if not m:
        raise AcquireError("GIT_FAILED", f"cannot read a version from {out!r}")
    return m.group(1)


def job_info(env):
    job = {}
    for key, field, conv in (("CI_PIPELINE_ID", "pipeline_id", int), ("CI_JOB_ID", "job_id", int),
                             ("CI_JOB_URL", "job_url", str), ("CI_RUNNER_DESCRIPTION", "runner", str)):
        if env.get(key):
            job[field] = conv(env[key])
    return job


def sha256_and_size(path):
    h, size = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def check_source_url(url):
    if not SOURCE_URL_RE.fullmatch(url or ""):
        raise AcquireError("BAD_SOURCE_URL", "the source URL must be https://<host>/<project>.git with no credential")


def build_record(commit, bundle_path, source_url, env):
    digest, size = sha256_and_size(bundle_path)
    tool = {"name": "git", "version": git_version()}
    record = {
        "schema_version": SCHEMA_VERSION,
        "product_id": CATALOG_ID,
        "ecosystem": "catalog",
        "source_url": source_url,
        "acquired_at": utc_now(),
        "digest": f"sha256:{digest}",
        "size_bytes": size,
        "verification": {"method": "git-bundle", "result": "verified", "tool": dict(tool)},
        "tool": tool,
        "catalog_commit": commit,
        "drop_path": f"content/catalog/{os.path.basename(bundle_path)}",
    }
    job = job_info(env)
    if job:
        record["job"] = job
    return record


def record_validator(schema_path):
    if not schema_path:
        return None
    import jsonschema   # python3-jsonschema in the image; only needed with --schema
    with open(schema_path, encoding="utf-8") as f:
        return jsonschema.Draft202012Validator(json.load(f))


def _check_commit(repo, commit):
    if not COMMIT_RE.fullmatch(commit):
        raise AcquireError("COMMIT_MISMATCH", f"--catalog-commit {commit!r} is not 40 hex digits")
    head = _git(repo, "rev-parse", "--verify", "HEAD")
    try:
        main = _git(repo, "rev-parse", "--verify", "refs/heads/main")
    except AcquireError:
        main = None
    if commit not in (head, main):
        raise AcquireError("COMMIT_MISMATCH", f"--catalog-commit {commit} is neither HEAD ({head}) nor refs/heads/main ({main})")
    return main


def run(args, env):
    """The whole job. Returns the pins moved into the drop. Raises AcquireError."""
    validator = record_validator(args.schema)
    try:
        sent = ledger.load_sent(args.sent) if args.sent else {}
    except ledger.LedgerError as e:
        raise AcquireError(e.code, str(e)) from e
    check_source_url(args.source_url)
    commit = args.catalog_commit
    main = _check_commit(args.repo, commit)
    key = catalog_key(args.repo, commit)
    if key in sent:   # before any bundle work, and before any change to the clone
        print(f"SKIP {CATALOG_ID} {key} sent in {sent[key]}")
        return []
    if main != commit:   # the bundle's one head is refs/heads/main, so point it at the commit (a job clone)
        _git(args.repo, "update-ref", "refs/heads/main", commit)
    if _git(args.repo, "rev-parse", "--is-shallow-repository") == "true":
        raise AcquireError("SHALLOW_CLONE", "the clone is shallow; the enclave's ancestry check needs full history")

    work = os.path.abspath(args.work)   # git -C <repo> bundle create needs a path that works from the repo
    os.makedirs(work, exist_ok=True)
    bundle = os.path.join(work, f"{CATALOG_ID}-{commit[:12]}.bundle")
    make_bundle(args.repo, commit, bundle)
    record = build_record(commit, bundle, args.source_url, env)
    if validator:
        errors = sorted(validator.iter_errors(record), key=lambda e: list(e.path))
        if errors:
            raise AcquireError("RECORD_INVALID", "; ".join(
                f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors))

    text = json.dumps(record, indent=2, sort_keys=False) + "\n"
    dest = os.path.join(args.drop, *record["drop_path"].split("/"))
    rpaths = [os.path.join(args.records, CATALOG_ID + ".json"),
              os.path.join(args.drop, "records", "catalog", CATALOG_ID + ".json")]
    if os.path.exists(dest):
        raise AcquireError("DROP_FAILED", f"{dest} already exists")
    try:   # move into the drop last; the drop's record is the last file
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(bundle, dest)
        for p in rpaths:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
    except OSError as e:   # no record may claim a bundle that is not in the drop
        for p in [dest] + rpaths:
            with contextlib.suppress(OSError):
                os.remove(p)
        raise AcquireError("DROP_FAILED", f"{type(e).__name__}: {e}") from e
    print(f"OK {CATALOG_ID}: {commit[:12]} {key}, {record['size_bytes']} bytes; "
          f"{record['tool']['name']} {record['tool']['version']} -> {rpaths[0]}")
    return [{"id": CATALOG_ID, "key": key}]


def main(argv=None, env=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--catalog", required=True, help="the catalog's entries directory (not read here; the template passes it)")
    ap.add_argument("--catalog-commit", required=True, help="the catalog commit being sent (40 hex)")
    ap.add_argument("--repo", required=True, help="the full clone of the DMZ catalog")
    ap.add_argument("--source-url", required=True, help="the catalog's https git URL, with no credential")
    ap.add_argument("--records", required=True, help="where a copy of the acquisition record goes")
    ap.add_argument("--work", required=True, help="scratch space (the bundle is built here)")
    ap.add_argument("--drop", required=True, help="the drop folder")
    ap.add_argument("--schema", help="acquisition-record.schema.json: validate the record against it")
    ap.add_argument("--sent", help="the ledger's skip file (JSON with a sent map of pin key to drop)")
    ap.add_argument("--pins-out", help="write the pins moved into the drop here, for the ledger")
    args = ap.parse_args(argv)
    env = env if env is not None else os.environ
    pins = []
    rc = 0
    try:
        pins = run(args, env)
    except AcquireError as e:
        print(f"ERROR {e.code} {CATALOG_ID}: {e}")
        rc = 1
    except Exception as e:   # anything else still fails the job, coded
        print(f"ERROR INTERNAL {CATALOG_ID}: {type(e).__name__}: {e}")
        rc = 1
    finally:
        shutil.rmtree(args.work, ignore_errors=True)
    if args.pins_out:
        ledger.write_pins_out(args.pins_out, "catalog", pins, [])
    return rc


if __name__ == "__main__":
    sys.exit(main())
