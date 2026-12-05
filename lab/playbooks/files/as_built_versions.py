#!/usr/bin/env python3
"""Reads the repo's image pins and compares them with what runs in the lab (PC-F1-S2, #187).

Usage (always as `python3 -I`):
  as_built_versions.py pins --all-yml <all.yml> --fetch-roles <fetch-roles.sh> --out <file>
  as_built_versions.py compare --root <as_built_out>

  pins     Writes {"images": {<key>: {repo, tag?, digest, built}}, "roles_commit": "<40 hex>"}.
           bootstrap_images and bootstrap_built_images both feed "images". Built pins have no tag.
           The roles commit is BOOTC_AIRGAP_REF in fetch-roles.sh.
  compare  Reads versions/pins.json, running.json, bootc.json and registry.json under --root.
           Writes versions/compare.txt (one sorted line per finding) and versions/compare.rc.
           compare.rc is 1 if any line is DRIFT or MISSING, else 0. The exit code is 0 either way.

registry.json comes from the playbook: {"pins": {<key>: {"status": int}},
"tags": {<host>: {"ref", "status", "digest", "media_type"}}}. The lab registry holds every pin,
built or not, at /v2/bootstrap/<repo>/manifests/<digest> (the Task 2b probe). The playbook asks
that way, so a pin's status here is the whole answer and the compare never looks at a tag.

Exit codes: 0 written, 2 bad arguments or bad input (a message goes to stderr, nothing is written).
Python 3.12, standard library only, plus PyYAML for `pins`.
"""
import argparse
import json
import os
import re
import sys

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
ROLES_REF = re.compile(r"^BOOTC_AIRGAP_REF=([0-9a-f]{40})[ \t]*$", re.MULTILINE)
INDEX_TYPES = frozenset(("application/vnd.oci.image.index.v1+json",
                         "application/vnd.docker.distribution.manifest.list.v2+json"))
PIN_GROUPS = (("bootstrap_images", False), ("bootstrap_built_images", True))
# Findings that make compare.rc 1.
FAIL_STATUS = frozenset(("DRIFT", "MISSING"))


class BadInput(Exception):
    """The input or an argument is wrong. main() prints it and exits 2."""


def dumps(obj):
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def read_text(path):
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise BadInput("cannot read %s: %s" % (path, exc))


def read_json(path):
    try:
        return json.loads(read_text(path))
    except ValueError as exc:
        raise BadInput("%s is not JSON: %s" % (path, exc))


def write_all(root, files):
    """Write {relative path: text} with LF only, then print the paths. Replaces, never appends."""
    for rel, text in files.items():
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    for rel in sorted(files):
        print(rel)


# ---- pins --------------------------------------------------------------------------------------

def read_pins(all_yml, fetch_roles):
    try:
        import yaml
    except ImportError:
        raise BadInput("PyYAML is needed to read %s" % all_yml)
    try:
        data = yaml.safe_load(read_text(all_yml))
    except yaml.YAMLError as exc:
        raise BadInput("%s is not YAML: %s" % (all_yml, exc))
    if not isinstance(data, dict):
        raise BadInput("%s is not a mapping" % all_yml)

    images = {}
    for group, built in PIN_GROUPS:
        entries = data.get(group)
        if not isinstance(entries, dict) or not entries:
            raise BadInput("%s has no %s" % (all_yml, group))
        for key, entry in entries.items():
            if key in images:
                raise BadInput("pin key %s is in both bootstrap groups" % key)
            if not isinstance(entry, dict) or not entry.get("repo"):
                raise BadInput("%s.%s has no repo" % (group, key))
            digest = entry.get("digest")
            if not isinstance(digest, str) or not DIGEST.match(digest):
                raise BadInput("%s.%s has no sha256 digest" % (group, key))
            pin = {"repo": entry["repo"], "digest": digest, "built": built}
            if entry.get("tag") is not None:
                pin["tag"] = str(entry["tag"])
            images[key] = pin

    found = ROLES_REF.search(read_text(fetch_roles))
    if not found:
        raise BadInput("%s has no BOOTC_AIRGAP_REF of 40 hex digits" % fetch_roles)
    return {"images": images, "roles_commit": found.group(1)}


# ---- compare -----------------------------------------------------------------------------------

def line(status, subject, name, detail):
    return f"{status:<11} {subject:<14} {name}  {detail}"


def image_repo(ref):
    """The last path part of an image ref, before `@` or `:`. A registry port is not a tag."""
    last = ref.partition("@")[0].rpartition("/")[2]
    return last.partition(":")[0]


def image_digest(row):
    ref = row.get("image") or ""
    if "@" in ref:
        return ref.partition("@")[2]
    return row.get("image_digest") or ""


def subject_of(key, pin):
    return "%s.%s" % ("bootstrap_built_images" if pin.get("built") else "bootstrap_images", key)


def compare_containers(pins, running):
    """MATCH, DRIFT or UNPINNED for each container. Returns (lines, keys of pins in use)."""
    by_repo = {}
    for key in sorted(pins):
        by_repo.setdefault(pins[key]["repo"], []).append(key)
    lines, used = [], set()
    for row in running:
        host, name, ref = row["host"], row["name"], row.get("image") or ""
        user = "" if row.get("user") in (None, "root") else " user=%s" % row["user"]
        matches = by_repo.get(image_repo(ref), [])
        digest = image_digest(row)
        if not matches:
            lines.append(line("UNPINNED", host, name, "image %s%s" % (ref or "-", user)))
            continue
        used.update(matches)
        if any(pins[k]["digest"] == digest for k in matches):
            lines.append(line("MATCH", host, name, "digest %s%s" % (digest, user)))
        else:
            lines.append(line("DRIFT", host, name, "running %s pinned %s%s" % (
                digest or "-", pins[matches[0]]["digest"], user)))
    return lines, used


def compare_pins(pins, used, registry_pins):
    lines = []
    for key in sorted(pins):
        pin = pins[key]
        subject = subject_of(key, pin)
        if key not in used:
            lines.append(line("IDLE", subject, pin["repo"], "no container uses it"))
        entry = registry_pins.get(key)
        status = entry.get("status") if isinstance(entry, dict) else None
        if status == 200:
            lines.append(line("IN-REGISTRY", subject, pin["repo"], pin["digest"]))
        else:
            lines.append(line("MISSING", subject, pin["repo"], "registry status %s for %s" % (
                "none" if status is None else status, pin["digest"])))
    return lines


def compare_bootc(bootc, tags):
    lines = []
    for host in sorted(bootc):
        slots = bootc[host] or {}
        booted = (slots.get("booted") or {}).get("digest")
        staged = slots.get("staged")
        tag = tags.get(host)
        name = (tag or {}).get("ref") or "bootc"
        if not isinstance(tag, dict):
            lines.append(line("UNCHECKED", host, name, "no registry answer for this host"))
        elif tag.get("status") != 200:
            lines.append(line("UNCHECKED", host, name, "registry status %s" % tag.get("status")))
        elif tag.get("media_type") in INDEX_TYPES:
            lines.append(line("UNCHECKED", host, name, "tag is an index (%s)" % tag["media_type"]))
        elif not tag.get("digest"):
            lines.append(line("UNCHECKED", host, name, "registry sent no digest"))
        elif not booted:
            lines.append(line("UNCHECKED", host, name, "no booted digest"))
        elif booted == tag["digest"]:
            lines.append(line("CURRENT", host, name, "booted %s" % booted))
        else:
            lines.append(line("BEHIND", host, name, "booted %s tag %s" % (booted, tag["digest"])))
        if staged:
            lines.append(line("STAGED", host, name, "staged %s" % (staged.get("digest") or "-")))
    return lines


def compare(root):
    versions = os.path.join(root, "versions")
    if not os.path.isdir(versions):
        raise BadInput("%s is not a folder" % versions)
    pins_doc = read_json(os.path.join(versions, "pins.json"))
    running = read_json(os.path.join(versions, "running.json"))
    bootc = read_json(os.path.join(versions, "bootc.json"))
    registry = read_json(os.path.join(versions, "registry.json"))
    if not isinstance(running, list) or not isinstance(bootc, dict) or not isinstance(registry, dict):
        raise BadInput("running.json must be a list; bootc.json and registry.json must be objects")
    pins = pins_doc["images"]

    lines, used = compare_containers(pins, running)
    lines += compare_pins(pins, used, registry.get("pins") or {})
    lines += compare_bootc(bootc, registry.get("tags") or {})
    lines.append(line("ROLES", "fetch-roles.sh", "bootc-airgap", pins_doc["roles_commit"]))
    lines.sort()
    rc = 1 if any(ln.split(" ", 1)[0] in FAIL_STATUS for ln in lines) else 0
    return {"versions/compare.txt": "".join(ln + "\n" for ln in lines),
            "versions/compare.rc": "%d\n" % rc}


# ---- CLI ---------------------------------------------------------------------------------------

def main(argv):
    parser = argparse.ArgumentParser(prog="as_built_versions.py")
    sub = parser.add_subparsers(dest="sub", required=True)
    p_pins = sub.add_parser("pins")
    p_pins.add_argument("--all-yml", required=True)
    p_pins.add_argument("--fetch-roles", required=True)
    p_pins.add_argument("--out", required=True)
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--root", required=True)
    args = parser.parse_args(argv)
    try:
        if args.sub == "pins":
            doc = read_pins(args.all_yml, args.fetch_roles)
            write_all(os.path.dirname(args.out) or ".", {os.path.basename(args.out): dumps(doc)})
        else:
            write_all(args.root, compare(args.root))
    except BadInput as exc:
        sys.stderr.write("as_built_versions: %s\n" % exc)
        return 2
    except (AttributeError, KeyError, TypeError) as exc:
        # JSON of an unexpected shape, such as a list where an object should be.
        sys.stderr.write("as_built_versions: input has an unexpected shape (%s)\n" % exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
