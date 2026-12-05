#!/usr/bin/env python3
"""Sorts the as-built captures into stable files and moves volatile values to measured/ (PC-F1-S2, #187).

Usage (always as `python3 -I`):
  as_built_norm.py <sub> <in> --out-root <dir> [--host <h>] [--store <s>] [--user <u>]
Each sub reads <in> (a file, or `-` for stdin, or a folder for `nexus` and `aggregate`), writes its
files under --out-root, and prints the paths it wrote, relative to --out-root, sorted. Nothing is
written until the whole input has been read, so a bad input leaves no half-made output.

  nexus         <folder of GET answers> --store <s>      nexus/<s>/..., measured/nexus/<s>/...
  ports         <ss -Htlnu output> --host <h>            measured/<h>/ports.txt
  disk          <df -B1 --output=target,fstype,size,used,avail> --host <h>
  meminfo       </proc/meminfo> --host <h>
  podman-stats  <podman stats --no-stream --format json> --host <h>
  containers    <podman container inspect JSON> --host <h> --user <u>
  bootc         <bootc status --json> --host <h>
  aggregate     <.raw/versions folder>                   versions/running.json, versions/bootc.json
  hyperv        <raw JSON from Export-LabAsBuilt.ps1>    hyperv/vms.json, hyperv/switches.json, measured/hyperv.json

Hosts run in parallel. So `containers` and `bootc` only write a file of their own, and only
`aggregate`, run once after every host, writes the two files that merge them.
Exit codes: 0 written, 2 bad arguments or bad input (a message goes to stderr, nothing is written).
Python 3.12, standard library only.
"""
import argparse
import glob
import json
import os
import re
import sys

# Names become path parts, so they may not hold a separator or start with a dot.
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Matched in lower case. alertEmail is on every Nexus task.
PERSONAL_KEYS = frozenset(("emailaddress", "firstname", "lastname", "alertemail"))
# A whole string that is an address. Anchored, so `name@sha256:...` and URLs do not match.
EMAIL = re.compile(r"^[^@\s/:]+@[^@\s/:]+\.[^@\s/:]+$")
# Lists that are really sets, so a different order from the API is not drift. Other lists keep
# their order, because it can matter (the active realms, a boot order).
SET_KEYS = frozenset(("privileges", "roles", "externalRoles"))
BLOB_VOLATILE = ("availableSpaceInBytes", "blobCount", "totalSizeInBytes", "unavailable")
TASK_VOLATILE = ("currentState", "lastRun", "lastRunResult", "message", "nextRun")
PSEUDO_FS = frozenset(("tmpfs", "devtmpfs", "overlay", "squashfs", "composefs"))
MEM_KEYS = ("MemTotal", "MemAvailable", "SwapTotal")
VM_VOLATILE = ("State", "MemoryAssigned", "Uptime", "Status", "CPUUsage")


class BadInput(Exception):
    """The input or an argument is wrong. main() prints it and exits 2."""


def dumps(obj):
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def need_name(value, what):
    if not value or not NAME_OK.match(value):
        raise BadInput("%s %r is missing or not a plain name" % (what, value))
    return value


def read_text(path):
    try:
        if path == "-":
            data = sys.stdin.buffer.read()
        else:
            with open(path, "rb") as fh:
                data = fh.read()
        return data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise BadInput("cannot read %s: %s" % (path, exc))


def parse_json(text, what):
    try:
        return json.loads(text)
    except ValueError as exc:
        raise BadInput("%s is not JSON: %s" % (what, exc))


def read_json(path):
    return parse_json(read_text(path), path)


def write_all(out_root, files):
    """Write {relative path: text} with LF only, then print the paths. Replaces, never appends."""
    for rel, text in files.items():
        path = os.path.join(out_root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    for rel in sorted(files):
        print(rel)


def lines_file(lines):
    return "".join(line + "\n" for line in lines)


# ---- Nexus -------------------------------------------------------------------------------------

def is_email(value):
    return isinstance(value, str) and EMAIL.match(value) is not None


def scrub(value):
    """Drop password keys, the personal keys, and any value that is an email address, at any depth."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()
                if "password" not in k.lower() and k.lower() not in PERSONAL_KEYS and not is_email(v)}
    if isinstance(value, list):
        return [scrub(v) for v in value if not is_email(v)]
    return value


def obj_key(obj):
    # userId is the name of a Nexus user. Without it, users would sort by their JSON text.
    return (str(obj.get("name") or ""), str(obj.get("id") or ""), str(obj.get("userId") or ""),
            json.dumps(obj, sort_keys=True, ensure_ascii=False))


def order(value):
    """Sort every list of objects by name, then id, then its JSON text. Sort the set-like string lists."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in SET_KEYS and isinstance(v, list) and all(isinstance(x, str) for x in v):
                out[k] = sorted(v)
            else:
                out[k] = order(v)
        return out
    if isinstance(value, list):
        items = [order(v) for v in value]
        if items and all(isinstance(v, dict) for v in items):
            items.sort(key=obj_key)
        return items
    return value


def split_volatile(items, keys):
    """Return (stable items, [{name, volatile keys}]) in the same order."""
    stable, measured = [], []
    for item in items:
        if not isinstance(item, dict):
            raise BadInput("expected a list of objects")
        stable.append({k: v for k, v in item.items() if k not in keys})
        row = {"name": item.get("name")}
        row.update({k: item[k] for k in keys if k in item})
        measured.append(row)
    return stable, measured


def norm_nexus(indir, store):
    need_name(store, "--store")
    if not os.path.isdir(indir):
        raise BadInput("%s is not a folder" % indir)
    status = {}
    for fn in sorted(os.listdir(indir)):
        if not fn.endswith(".status"):
            continue
        name = need_name(fn[:-len(".status")], "answer name")
        text = read_text(os.path.join(indir, fn)).strip()
        if not text.isdigit():
            raise BadInput("%s does not hold an HTTP status" % fn)
        status[name] = int(text)
    if not status:
        raise BadInput("no .status files in %s" % indir)

    def load(name):
        return read_json(os.path.join(indir, name + ".json"))

    custom = None
    if status.get("privileges") == 200:
        if status.get("roles") != 200:
            raise BadInput("privileges needs a roles answer with status 200")
        custom = set()
        for role in load("roles"):
            if role.get("readOnly") is False:
                custom.update(role.get("privileges") or [])

    base = "nexus/%s/" % store
    files = {}
    for name in sorted(status):
        files[base + name + ".status"] = "%d\n" % status[name]
        if status[name] != 200:
            continue
        data = order(scrub(load(name)))
        if name in ("tasks", "blobstores"):
            if isinstance(data, dict):
                data = data.get("items")
            if not isinstance(data, list):
                raise BadInput("%s has no list of items" % name)
            keys = TASK_VOLATILE if name == "tasks" else BLOB_VOLATILE
            data, measured = split_volatile(data, keys)
            files["measured/%s%s.json" % (base, name)] = dumps(measured)
        elif name == "privileges":
            kept = [p for p in data if p.get("name") in custom]
            files[base + "privileges-builtin-count.txt"] = "%d\n" % (len(data) - len(kept))
            data = kept
        files[base + name + ".json"] = dumps(data)
    return files


# ---- Measured host facts -----------------------------------------------------------------------

def norm_ports(text, host):
    # `ss -Htlnu` prints the protocol first. If that changes, fail here and don't guess.
    seen = {}
    for line in text.splitlines():
        cols = line.split()
        if not cols:
            continue
        if cols[0] not in ("tcp", "udp") or len(cols) < 6:
            raise BadInput("not a `ss -Htlnu` line: %r" % line)
        names = re.findall(r'\("([^"]*)"', " ".join(cols[6:]))
        seen.setdefault((cols[0], cols[4]), set()).update(names)

    def sort_key(item):
        proto, local = item[0]
        addr, _, port = local.rpartition(":")
        return (proto, addr, int(port) if port.isdigit() else -1)

    rows = ["%s %s %s" % (proto, local, ",".join(sorted(names)) or "-")
            for (proto, local), names in sorted(seen.items(), key=sort_key)]
    return {"measured/%s/ports.txt" % host: lines_file(rows)}


def norm_disk(text, host):
    rows = []
    for line in text.splitlines():
        cols = line.split()
        if not cols or line.startswith("Mounted on"):
            continue
        if len(cols) < 5 or not all(c.isdigit() for c in cols[-3:]):
            raise BadInput("not a df line (target fstype size used avail): %r" % line)
        if cols[-4] in PSEUDO_FS:
            continue
        rows.append((" ".join(cols[:-4]), " ".join(cols)))
    rows.sort()
    return {"measured/%s/disk.txt" % host: lines_file([r[1] for r in rows])}


def norm_meminfo(text, host):
    found = {}
    for line in text.splitlines():
        key, sep, rest = line.partition(":")
        if sep and key in MEM_KEYS:
            found[key] = rest.split()[0]
    missing = [k for k in MEM_KEYS if not found.get(k, "").isdigit()]
    if missing:
        raise BadInput("meminfo has no number for %s" % ", ".join(missing))
    return {"measured/%s/memory.txt" % host: lines_file(["%s %s kB" % (k, found[k]) for k in MEM_KEYS])}


def norm_podman_stats(text, host):
    data = parse_json(text, "podman stats") if text.strip() else []
    if not isinstance(data, list):
        raise BadInput("podman stats is not a list")
    rows = []
    for item in data:
        name = item.get("name", item.get("Name"))
        mem = item.get("mem_usage", item.get("MemUsage"))
        if not name or mem is None:
            raise BadInput("a podman stats entry has no name or mem_usage")
        rows.append("%s %s" % (name, " ".join(str(mem).split())))
    return {"measured/%s/containers-mem.txt" % host: lines_file(sorted(rows))}


# ---- Versions ----------------------------------------------------------------------------------

def norm_containers(text, host, user):
    need_name(host, "--host")
    need_name(user, "--user")
    data = parse_json(text, "podman inspect") if text.strip() else []
    if not isinstance(data, list):
        raise BadInput("podman inspect is not a list")
    rows = []
    for item in data:
        image = item.get("ImageName") or ""
        digest = item.get("ImageDigest") or ""
        if not digest and "@" in image:
            digest = image.rpartition("@")[2]
        if not item.get("Name"):
            raise BadInput("an inspect entry has no Name")
        rows.append({"host": host, "user": user, "name": item["Name"], "image": image,
                     "image_digest": digest})
    rows.sort(key=lambda r: r["name"])
    return {".raw/versions/containers-%s-%s.json" % (host, user): dumps(rows)}


def norm_bootc(text, host):
    need_name(host, "--host")
    data = parse_json(text, "bootc status")
    status = data.get("status", data) if isinstance(data, dict) else None
    if status is None:
        raise BadInput("bootc status is not an object")

    def entry(slot):
        dep = status.get(slot)
        if not dep:
            return None
        image = dep.get("image") or {}
        return {"ref": (image.get("image") or {}).get("image"), "digest": image.get("imageDigest"),
                "version": image.get("version")}

    out = {slot: entry(slot) for slot in ("booted", "staged", "rollback")}
    return {".raw/versions/bootc-%s.json" % host: dumps(out)}


def norm_aggregate(indir):
    if not os.path.isdir(indir):
        raise BadInput("%s is not a folder" % indir)
    rows, bootc = [], {}
    for path in sorted(glob.glob(os.path.join(indir, "containers-*.json"))):
        part = read_json(path)
        if not isinstance(part, list):
            raise BadInput("%s is not a list" % path)
        rows.extend(part)
    for path in sorted(glob.glob(os.path.join(indir, "bootc-*.json"))):
        host = os.path.basename(path)[len("bootc-"):-len(".json")]
        bootc[host] = read_json(path)
    rows.sort(key=lambda r: (r["host"], r["user"], r["name"]))
    return {"versions/running.json": dumps(rows), "versions/bootc.json": dumps(bootc)}


# ---- Hyper-V -----------------------------------------------------------------------------------

def slot_key(item):
    return (str(item.get("ControllerType") or ""), item.get("ControllerNumber") or 0,
            item.get("ControllerLocation") or 0)


def norm_hyperv(text):
    raw = parse_json(text, "hyperv")
    if not isinstance(raw, dict) or not isinstance(raw.get("vms"), list) \
            or not isinstance(raw.get("switches"), list):
        raise BadInput('hyperv input must be {"vms": [...], "switches": [...]}')
    vms, measured = [], {}
    for vm in raw["vms"]:
        name = vm.get("Name")
        if not name or name in measured:
            raise BadInput("a VM has no Name, or the name is twice: %r" % name)
        stable = {k: v for k, v in vm.items() if k not in VM_VOLATILE}
        mrow = {k: vm[k] for k in VM_VOLATILE if k in vm}
        disks, sizes = [], []
        for disk in sorted(vm.get("Disks") or [], key=slot_key):
            disks.append({k: v for k, v in disk.items() if k != "FileSize"})
            if "FileSize" in disk:
                sizes.append({"ControllerType": disk.get("ControllerType"),
                              "ControllerNumber": disk.get("ControllerNumber"),
                              "ControllerLocation": disk.get("ControllerLocation"),
                              "FileSize": disk["FileSize"]})
        if "Disks" in vm:
            stable["Disks"] = disks
        if sizes:
            mrow["Disks"] = sizes
        if "DvdDrives" in vm:
            stable["DvdDrives"] = sorted(vm["DvdDrives"] or [], key=slot_key)
        if "NetworkAdapters" in vm:
            stable["NetworkAdapters"] = sorted(
                vm["NetworkAdapters"] or [], key=lambda a: (str(a.get("Name") or ""), str(a.get("MacAddress") or "")))
        vms.append(stable)
        measured[name] = mrow
    vms.sort(key=lambda v: v["Name"])
    switches = sorted(raw["switches"], key=lambda s: str(s.get("Name") or ""))
    return {"hyperv/vms.json": dumps(vms), "hyperv/switches.json": dumps(switches),
            "measured/hyperv.json": dumps(measured)}


# ---- CLI ---------------------------------------------------------------------------------------

def run(args):
    sub = args.sub
    if sub == "nexus":
        return norm_nexus(args.input, args.store)
    if sub == "aggregate":
        return norm_aggregate(args.input)
    if sub == "hyperv":
        return norm_hyperv(read_text(args.input))
    host = need_name(args.host, "--host")
    text = read_text(args.input)
    if sub == "ports":
        return norm_ports(text, host)
    if sub == "disk":
        return norm_disk(text, host)
    if sub == "meminfo":
        return norm_meminfo(text, host)
    if sub == "podman-stats":
        return norm_podman_stats(text, host)
    if sub == "containers":
        return norm_containers(text, host, args.user)
    return norm_bootc(text, host)


def main(argv):
    parser = argparse.ArgumentParser(prog="as_built_norm.py")
    parser.add_argument("sub", choices=("nexus", "ports", "disk", "meminfo", "podman-stats",
                                        "containers", "bootc", "aggregate", "hyperv"))
    parser.add_argument("input", help="input file, `-` for stdin, or a folder for nexus and aggregate")
    parser.add_argument("--out-root", required=True)
    parser.add_argument("--host")
    parser.add_argument("--store")
    parser.add_argument("--user")
    args = parser.parse_args(argv)
    try:
        files = run(args)
    except BadInput as exc:
        sys.stderr.write("as_built_norm: %s\n" % exc)
        return 2
    except (AttributeError, KeyError, TypeError) as exc:
        # JSON of an unexpected shape, such as a list where an object should be.
        sys.stderr.write("as_built_norm: input has an unexpected shape (%s)\n" % exc)
        return 2
    write_all(args.out_root, files)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
