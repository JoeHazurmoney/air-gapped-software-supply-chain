#!/usr/bin/env python3
"""Check that every acquisition record in quarantine still passes the acquisition-record schema (P2-F9-S1 L7).

Usage:
  check_old_records.py --schema <acquisition-record.schema.json>
      Lists quarantine-raw, takes every `drops/<drop>/records/...json` file, downloads it and
      validates it against the schema. Prints one line per failure, then `records checked: <n>`
      and `failures: <n>`. Exit 0 when every record passes, 1 when one fails or Nexus, the schema
      or a record file cannot be read, 2 for a bad command line or missing variables.

Why: the schema gained an optional `digests` map. Records written before it have no such map, and
they must still pass. Run it after the schema is in the lab, outside the quiet windows. It only reads.

Needs NEXUS_URL, VETTING_JOB_USER and VETTING_JOB_PASSWORD in the environment, and LAB_CA (a file)
when Nexus uses the lab CA. These are the names waiver_check.py fetch-db uses. The user is the vetting
job's read-only Nexus user (`vetting`). The Nexus client is the vetting job's own (lab/seed/vetting/bin/nexus.py).
Python 3.12, standard library plus python3-jsonschema. Run it in the vet-tools image with the vetting code
beside it (a `bin` folder next to this file, or lab/seed/vetting/bin in the repo).
"""
import argparse
import json
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))

QRAW = "quarantine-raw"
SEARCH = "/service/rest/v1/search/assets?"
RECORD_PATH = re.compile(r"^drops/[^/]+/records/.+\.json$")


def _paths():
    """Make the vetting client importable: from the repo, or from the play's temp folder (HERE/bin)."""
    for p in (os.path.join(HERE, "bin"), os.path.join(HERE, "..", "..", "seed", "vetting", "bin"), HERE):
        p = os.path.normpath(p)
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def make_client(env):
    """The read-only Nexus client, with a `record_paths` call that lists quarantine-raw."""
    _paths()
    import nexus

    class Lister(nexus.Nexus):
        def record_paths(self, repo):
            """Every asset path in `repo` that is a drop's record file, sorted, with no leading slash."""
            found = []
            token = None
            while True:
                target = SEARCH + "repository=" + urllib.parse.quote(repo, safe="")
                if token:
                    target += "&continuationToken=" + urllib.parse.quote(token, safe="")
                _, data = self._call("GET", target, (200,))
                try:
                    page = json.loads(data.decode("utf-8"))
                    token = page.get("continuationToken")
                    for item in page["items"]:
                        found.append(item["path"].lstrip("/"))
                except (ValueError, KeyError, TypeError, AttributeError) as err:
                    raise nexus.NexusError("GET %s: unreadable answer (%s)" % (target, type(err).__name__))
                if not token:
                    return sorted(p for p in found if RECORD_PATH.match(p))

    return Lister(env["NEXUS_URL"], env["VETTING_JOB_USER"], env["VETTING_JOB_PASSWORD"], env.get("LAB_CA") or None)


def load_validator(schema_path):
    """A Draft 2020-12 validator for the schema file. A schema that is itself wrong raises SchemaError."""
    import jsonschema

    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def check_records(client, validator, repo=QRAW):
    """Validate every record of `repo`. Returns (number checked, [failure text, ...]).

    `client` has `record_paths(repo)` and `get(repo, path)`. A record that is not JSON, or not an
    object, is a failure, not a crash.
    """
    paths = client.record_paths(repo)
    failures = []
    for path in paths:
        try:
            doc = json.loads(client.get(repo, path).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as err:
            failures.append("%s: not JSON (%s)" % (path, type(err).__name__))
            continue
        errors = sorted(validator.iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path])
        for e in errors[:3]:
            where = "/".join(str(p) for p in e.absolute_path) or "(record)"
            failures.append("%s: %s: %s" % (path, where, " ".join(e.message.split())[:200]))
    return len(paths), failures


def main(argv=None, env=None, client=None):
    ap = argparse.ArgumentParser(prog="check_old_records.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--schema", required=True, help="path to acquisition-record.schema.json")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    if client is None:
        missing = [k for k in ("NEXUS_URL", "VETTING_JOB_USER", "VETTING_JOB_PASSWORD") if not env.get(k)]
        if missing:
            print("ERROR missing variables: %s" % ", ".join(missing), file=sys.stderr)
            return 2
    try:
        validator = load_validator(args.schema)
    except (OSError, ValueError) as err:
        print("ERROR cannot read the schema %s (%s)" % (args.schema, type(err).__name__), file=sys.stderr)
        return 1
    except Exception as err:  # jsonschema.SchemaError, which is imported inside load_validator
        print("ERROR the schema is not valid (%s)" % type(err).__name__, file=sys.stderr)
        return 1
    try:
        count, failures = check_records(client or make_client(env), validator)
    except Exception as err:  # NexusError and TooLarge from the vetting client, which is imported lazily
        text = " ".join(str(err).split()) or type(err).__name__
        print("ERROR %s: %s" % (type(err).__name__, text[:300]), file=sys.stderr)
        return 1
    for line in failures:
        print("FAIL %s" % line)
    print("records checked: %d" % count)
    print("failures: %d" % len(failures))
    if count == 0:
        print("ERROR no record files found in %s, so nothing was checked" % QRAW, file=sys.stderr)
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
