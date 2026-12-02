#!/usr/bin/env python3
"""Intake logger: caddy-intake's access log -> one JSON summary per drop.

Runs on vet-store01 (Python 3.12, standard library only). Each run reads the
log lines written since the last run, groups them by the top-level name under
/repository/intake-raw/, and PUTs one summary per changed name to the Nexus
raw repository `intake-log` as <name>.json. The intake job reads those to
learn each drop's source IP.

Its Nexus role can add and edit but not read, so it keeps its own copy of every
summary inside the state file (next to the read position) and merges into that.
The state file is replaced atomically, and only after every PUT worked, so a
failed or interrupted run is retried whole and never double counts.
"""
import argparse
import contextlib
import base64
import glob
import http.client
import json
import os
import re
import ssl
import sys
import tempfile
import urllib.parse
from datetime import datetime, timezone

PREFIX = "/repository/intake-raw/"
REPO = "intake-log"
LOG = "access.log"


def parse_line(line):
    """One Caddy JSON access line -> {ts, ip, method, uri, status}, or None."""
    try:
        d = json.loads(line)
        req = d["request"]
        ts = datetime.fromtimestamp(float(d["ts"]), timezone.utc)
        out = {
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (ts.microsecond // 1000),
            "ip": req["remote_ip"],
            "method": req["method"],
            "uri": req["uri"],
            "status": int(d["status"]),
        }
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError):
        return None
    if not all(isinstance(out[k], str) and out[k] for k in ("ip", "method", "uri")):
        return None
    return out


# One path segment the gateway lets through. This is the other copy of the
# segment rule in `intake_path_regex` (lab/inventory/group_vars/nexus_servers.yml):
# change both together. Refused requests (traversal probes and the like) are
# logged too, and must never become a name in intake-log.
SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}")


def drop_of(uri):
    """/repository/intake-raw/<top>/<rest> -> (top, rest), else None.

    None unless the raw URI has no %, ? or backslash and the top-level name
    fits the gateway's segment rule, so only names that could exist in
    intake-raw get a summary."""
    if not uri.startswith(PREFIX) or any(c in uri for c in "%?\\"):
        return None
    top, _, rest = uri[len(PREFIX):].partition("/")
    if not SEGMENT.fullmatch(top):
        return None
    return top, rest


def _read_handle(f, offset, complete_only):
    """Lines of an open file from `offset`. Returns (lines, new offset).

    A last line without a newline is still being written by Caddy, so the
    live file stops before it; a rolled file is finished, so it is kept."""
    f.seek(offset)
    data = f.read()
    if complete_only and data and not data.endswith(b"\n"):
        data = data[:data.rfind(b"\n") + 1]
    # Split on b"\n" only. str.splitlines() also splits on U+0085, U+2028 and others, and a
    # client controls header text such as User-Agent, so it could break a log line in two.
    pieces = data.split(b"\n")
    if pieces and pieces[-1] == b"":
        pieces.pop()
    return [x.decode("utf-8", errors="replace") for x in pieces], offset + len(data)


def _read_path(path, offset):
    with open(path, "rb") as f:
        return _read_handle(f, offset, False)[0]


def read_new(log_dir, state):
    """Log lines since `state` ({"inode", "offset"}); returns (lines, new state).

    access.log is opened once and the inode, size and bytes all come from that
    handle, so a roll by Caddy mid-run cannot make us read a different file."""
    cur = os.path.join(log_dir, LOG)
    try:
        f = open(cur, "rb")
    except FileNotFoundError:
        f = None
    with contextlib.ExitStack() as stack:
        if f:
            stack.enter_context(f)
            st = os.fstat(f.fileno())
        # Listed after the open: if Caddy rolls after this point our handle is
        # still the same file, which is then also in this list, so it is skipped
        rolled = [p for p in sorted(glob.glob(os.path.join(log_dir, "access-*.log")))
                  if not f or os.stat(p).st_ino != st.st_ino]
        lines = []

        if not state:
            for p in rolled:
                lines += _read_path(p, 0)
            start = 0
        else:
            if not f:
                return [], state
            if st.st_ino == state.get("inode"):
                start = state.get("offset", 0)
                if st.st_size < start:  # truncated in place
                    start = 0
            else:
                start = 0
                # The file we were reading was rolled: finish it, then later rolls
                for i, p in enumerate(rolled):
                    if os.stat(p).st_ino == state.get("inode"):
                        lines += _read_path(p, state.get("offset", 0))
                        for q in rolled[i + 1:]:
                            lines += _read_path(q, 0)
                        break

        if not f:
            return lines, {}
        more, offset = _read_handle(f, start, True)
        return lines + more, {"inode": st.st_ino, "offset": offset}


def summaries(entries, old):
    """Merge new entries into each name's summary; only changed names come back."""
    out = {}
    for e in entries:
        d = drop_of(e["uri"])
        if d is None:
            continue
        name, rest = d
        if name not in out:
            base = old.get(name) or {"name": name, "requests": [], "updated": ""}
            out[name] = {"name": name, "requests": list(base["requests"]),
                         "updated": base.get("updated", "")}
        out[name]["requests"].append({"ts": e["ts"], "ip": e["ip"], "method": e["method"],
                                      "path": rest, "status": e["status"]})
        out[name]["updated"] = max(out[name]["updated"], e["ts"])
    return out


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _https(host, port, ca):
    ctx = ssl.create_default_context(cafile=ca)
    return http.client.HTTPSConnection(host, port, context=ctx, timeout=30)


def main(argv=None, connect=_https):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--nexus-url", required=True)
    ap.add_argument("--ca", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--password-file", required=True)
    a = ap.parse_args(argv)

    # One file holds the read position and every summary, and is replaced
    # atomically, so they can never disagree after a crash
    state = _load_json(a.state, {})
    old = state.get("summaries", {})
    lines, pos = read_new(a.log_dir, state)
    entries = [e for e in map(parse_line, lines) if e]
    skipped = sum(1 for e in entries if e["uri"].startswith(PREFIX) and drop_of(e["uri"]) is None)
    if skipped:
        print(f"SKIP {skipped} requests with names the gateway refuses")
    changed = summaries(entries, old)

    if changed:
        with open(a.password_file, encoding="utf-8") as f:
            password = f.read().strip()
        token = base64.b64encode(f"{a.user}:{password}".encode()).decode()
        u = urllib.parse.urlsplit(a.nexus_url)
        failed = 0
        try:
            conn = connect(u.hostname, u.port or 443, a.ca)
            for name, summ in sorted(changed.items()):
                body = json.dumps(summ, indent=1).encode()
                try:
                    conn.request("PUT", f"/repository/{REPO}/{name}.json", body=body, headers={
                        "Authorization": "Basic " + token,
                        "Content-Type": "application/json"})
                    resp = conn.getresponse()
                    resp.read()
                    status = resp.status
                except (OSError, http.client.HTTPException) as e:
                    print(f"ERROR PUT_FAILED {name} {type(e).__name__}")
                    failed += 1
                    conn.close()
                    conn = connect(u.hostname, u.port or 443, a.ca)
                    continue
                if 200 <= status < 300:
                    print(f"OK {name} {len(summ['requests'])} requests")
                else:
                    print(f"ERROR PUT_FAILED {name} HTTP {status}")
                    failed += 1
            conn.close()
        except (OSError, ssl.SSLError) as e:
            print(f"ERROR CONNECT_FAILED {type(e).__name__}")
            return 1
        if failed:
            print(f"{failed} of {len(changed)} summaries failed; state not saved")
            return 1

    new_state = dict(pos, summaries={**old, **changed})
    if new_state != state:
        _write_atomic(a.state, json.dumps(new_state))
    print(f"{len(entries)} new log lines, {len(changed)} summaries uploaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
