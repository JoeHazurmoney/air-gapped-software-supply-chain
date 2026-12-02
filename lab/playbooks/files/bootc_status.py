#!/usr/bin/env python3
"""Read `bootc status --json` for the pilot upgrade checks (story P1-F8-S3).

The playbooks call this after each step (switch, upgrade, reboot) instead of parsing the JSON in
Ansible, so one place knows where bootc keeps each value.

    bootc_status.py summary                                  (bootc status --json on stdin)
        prints the image, digest and staged commit of each slot as JSON on one line; a slot that is
        null or absent gives null
    bootc_status.py staged-checksum                          (bootc status --json on stdin)
        prints the staged commit's checksum; exit 1 when nothing is staged
    bootc_status.py check [--spec IMAGE] [--booted DIGEST] [--rollback DIGEST|none]
                          [--staged DIGEST|none]             (bootc status --json on stdin)
        prints one line per mismatch; exit 1 when there is one

The flags are exact matches, and a flag left out is not checked. "none" means the slot must be empty.
A prefix test, such as "the booted image comes from the vendor registry", is done in Ansible over
the summary. There is no staged-dir: the staged deployment's folder may not exist before the reboot,
so the file checks read the commit with `ostree ls` and the staged checksum instead.

Exit 1 when a check fails or the input is not bootc status JSON; errors go to stderr, one line each.
Exit 2 on a usage error. Python 3.12, standard library only.
"""
import argparse
import json
import sys

SLOTS = ("booted", "rollback", "staged")


def _get(node, *path):
    """The value at the path, or None when a step is null or absent. ValueError on a non-mapping step."""
    for key in path:
        if node is None:
            return None
        if not isinstance(node, dict):
            raise ValueError("bootc status JSON has %s where a mapping is expected" % type(node).__name__)
        node = node.get(key)
    return node


def summary(status):
    """The facts the pilot checks need, each None when its slot is null or absent."""
    if not isinstance(status, dict):
        raise ValueError("bootc status JSON is not a mapping")
    out = {"spec_image": _get(status, "spec", "image", "image")}
    for slot in SLOTS:
        out[slot + "_image"] = _get(status, "status", slot, "image", "image", "image")
        out[slot + "_digest"] = _get(status, "status", slot, "image", "imageDigest")
    out["staged_checksum"] = _get(status, "status", "staged", "ostree", "checksum")
    return out


def expect(status, *, spec=None, booted=None, rollback=None, staged=None):
    """One line per mismatch. None is not checked; "none" for rollback or staged means an empty slot."""
    got = summary(status)
    wants = (("spec", spec, got["spec_image"]), ("booted", booted, got["booted_digest"]),
             ("rollback", rollback, got["rollback_digest"]), ("staged", staged, got["staged_digest"]))
    lines = []
    for name, want, have in wants:
        if want is None:
            continue
        if name in ("rollback", "staged") and want == "none":
            want = None
        if have != want:
            lines.append("%s: expected %s, found %s" % (name, want or "none", have or "none"))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("summary")
    sub.add_parser("staged-checksum")
    p = sub.add_parser("check")
    p.add_argument("--spec")
    p.add_argument("--booted")
    p.add_argument("--rollback")
    p.add_argument("--staged")
    args = ap.parse_args(argv)
    try:
        try:
            status = json.loads(sys.stdin.read())
        except ValueError:
            raise ValueError("input is not valid JSON")
        if args.cmd == "summary":
            print(json.dumps(summary(status)))
        elif args.cmd == "staged-checksum":
            checksum = summary(status)["staged_checksum"]
            if checksum is None:
                raise ValueError("nothing is staged")
            print(checksum)
        else:
            lines = expect(status, spec=args.spec, booted=args.booted, rollback=args.rollback,
                           staged=args.staged)
            for line in lines:
                print(line)
            if lines:
                return 1
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
