"""Gate 1 walk (P1-F8-S4, #183): follow one installed file back to its vendor, from saved facts.

A read-only playbook saves what each host and service printed into a "facts folder". This helper
checks that folder, one link at a time. Each link compares a hash, a digest or a commit with the
next link's value. A name match alone never counts.

This file holds the facts access, the parsers, links L1 to L8 for an installed RPM (host, store,
import, lock, the lock's MRs, the vetting record, the acquisition record and the vendor key), links
B1 to B8 for the booted bootc image, the read planner (`reads`), `check`, `compare` and the CLI.
Standard library and PyYAML only. No network and no subprocess.

Naming rule: the field `manifest_sha256` means two different hashes. Output always says which one:
- bundle_manifest_sha256: the hash of the bundle's BUNDLE-MANIFEST file;
- system_manifest_sha256: the hash of manifests/target-a.yaml, the system manifest.
"""
import argparse
import calendar
import collections
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse

import yaml

Link = collections.namedtuple("Link", "id name ok shown_by detail")

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SUMS_LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
_ISO = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z$")
# The C loader is much faster on the 68 KB lock file. The pure Python one gives the same result.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class Fault(Exception):
    """A fact is missing, unreadable, or has a non-200 status. The message names the file."""


# ---- Facts access -------------------------------------------------------------------------------

class Facts(object):
    """Read-only view of one facts folder. A read of a path outside the folder is a Fault."""

    def __init__(self, root):
        self.root = os.path.realpath(root)

    def path(self, rel):
        if not isinstance(rel, str) or not rel or "\x00" in rel or os.path.isabs(rel):
            raise Fault("%r: not a path inside the facts folder" % (rel,))
        full = os.path.realpath(os.path.join(self.root, rel))
        if full != self.root and not full.startswith(self.root + os.sep):
            raise Fault("%s: leaves the facts folder" % rel)
        return full

    def status(self, rel):
        """The HTTP status a read saved beside the file, or None when the file has no status."""
        p = self.path(rel + ".status")
        if not os.path.isfile(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                return int(f.read().split()[0])
        except (OSError, ValueError, IndexError):
            raise Fault("%s.status: not a number" % rel)

    def exists(self, rel):
        return os.path.isfile(self.path(rel)) or self.status(rel) is not None

    def listdir(self, rel):
        """Sorted names in a folder. A folder that is not there lists as empty."""
        p = self.path(rel)
        if not os.path.isdir(p):
            return []
        return sorted(os.listdir(p))

    def _bytes(self, rel, missing_ok=False):
        st = self.status(rel)
        if st is not None and st != 200:
            if missing_ok and st == 404:
                return None
            raise Fault("%s: HTTP status %d" % (rel, st))
        p = self.path(rel)
        if not os.path.isfile(p):
            raise Fault("%s: fact is missing" % rel)
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError as e:
            raise Fault("%s: cannot read it (%s)" % (rel, e))

    def text(self, rel, missing_ok=False):
        """File text. With missing_ok, a saved 404 gives None; any other bad status is a Fault."""
        raw = self._bytes(rel, missing_ok)
        if raw is None:
            return None
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Fault("%s: not UTF-8 text" % rel)

    def json(self, rel, missing_ok=False):
        t = self.text(rel, missing_ok)
        if t is None:
            return None
        try:
            return json.loads(t)
        except ValueError as e:
            raise Fault("%s: not valid JSON (%s)" % (rel, e))

    def jsonl(self, rel, skip_bad=False):
        """JSON lines. skip_bad drops lines that are not JSON, for the journal, which may hold other text."""
        out = []
        for n, line in enumerate(self.text(rel).splitlines(), 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError as e:
                if skip_bad:
                    continue
                raise Fault("%s: line %d is not valid JSON (%s)" % (rel, n, e))
        return out

    def yaml(self, rel, missing_ok=False):
        t = self.text(rel, missing_ok)
        if t is None:
            return None
        try:
            return yaml.load(t, Loader=_YAML_LOADER)
        except yaml.YAMLError as e:
            raise Fault("%s: not valid YAML (%s)" % (rel, str(e).splitlines()[0]))

    def sha256(self, rel):
        return hashlib.sha256(self._bytes(rel)).hexdigest()


# ---- Parsers ------------------------------------------------------------------------------------

def parse_sums(text):
    """`<sha256>  <path>` lines (BUNDLE-MANIFEST, SHA256SUMS) as {path: sha256}."""
    out = {}
    for line in text.splitlines():
        m = _SUMS_LINE.match(line.rstrip("\r"))
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def store_path(bundle, bundle_path):
    """Where the import put a bundle file in the store: the bundle name goes after `repos/`."""
    if not bundle_path.startswith("repos/"):
        raise Fault("%s: not a repos/ path, so it has no store path" % bundle_path)
    return "repos/%s/%s" % (bundle, bundle_path[len("repos/"):])


def runs_stamp(started):
    """`2026-11-30T06:02:33Z` becomes `20261130T060233`, the start of a runs log's stamp."""
    m = _ISO.match(started or "")
    if not m:
        raise Fault("%r: not a UTC time like 2026-11-30T06:02:33Z" % (started,))
    return "%s%s%sT%s%s%s" % m.groups()


def _epoch(iso):
    m = _ISO.match(iso) if isinstance(iso, str) else None
    if not m:
        return None
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0))


def _iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def pick_current_bundle(journal, installtime):
    """The bundle `current` pointed at when the package was installed, and the imports after it.

    dnf keeps no record of which bundle served an install. The best proof left is time: the last
    import that moved the alias and finished before INSTALLTIME. Returns (journal line or None,
    later imported lines).
    """
    best, best_fin, later = None, None, []
    for line in journal:
        if not isinstance(line, dict) or line.get("result") != "imported":
            continue
        fin = _epoch(line.get("finished"))
        if fin is None:
            continue
        if fin >= installtime:
            later.append(line)
        elif line.get("alias_changed") is True and (best is None or fin >= best_fin):
            best, best_fin = line, fin
    later.sort(key=lambda x: _epoch(x["finished"]))
    return best, later


def _short(h, n=12):
    return str(h)[:n] if h else "none"


def _digest_for(filedigests, path):
    """The digest on the `<path> <digest>` line for one path. Folders print an empty digest."""
    for line in filedigests.splitlines():
        p, sep, d = line.strip("\r\n").rpartition(" ")
        if sep and p == path:
            return d.lower()
    return None


def _rc(facts, rel):
    try:
        return int(facts.text(rel).strip())
    except ValueError:
        raise Fault("%s: exit code is not a number" % rel)


def _parse_kv(text, rc):
    """`rpm -Kv` output. Returns (ok, key id, problem)."""
    keyid, bad = None, []
    for line in text.splitlines():
        if not line[:1].isspace() or ":" not in line:
            continue
        label, _, result = line.strip().rpartition(":")
        if result.strip() != "OK":
            bad.append(line.strip())
            continue
        m = re.search(r"key ID ([0-9a-f]{8,16})", label, re.I)
        if m and "Signature" in label and keyid is None:
            keyid = m.group(1).lower()
    if rc != 0:
        bad.append("exit code %d" % rc)
    if bad:
        return False, keyid, "rpm -Kv is not OK (%s)" % "; ".join(bad)
    if keyid is None:
        return False, None, "rpm -Kv shows no signature key id"
    return True, keyid, None


# ---- Links --------------------------------------------------------------------------------------

_OWNER = {"nevra": "L1", "rpm_file": "L1", "file_sha256": "L1", "filedigest": "L1", "header": "L1", "payload": "L1",
          "installtime": "L1", "trace_file": "L1", "F": "L2", "rpm_bundle_path": "L2",
          "B": "L3", "bundle_manifest_sha256": "L3", "C": "L4", "lock_entry": "L4",
          "vet_record": "L6", "acq_record": "L7",
          "D": "B1", "tag": "B1", "image_repo": "B1", "platform": "B1", "BI": "B3", "CI": "B4",
          "image_entry": "B4", "vet_image": "B6", "index_digest": "B6", "acq_image": "B7"}


def _needs(ctx, *keys):
    """The earlier links whose values are missing from ctx, as 'L1, L2', or '' when all are there."""
    owners = sorted(set(_OWNER[k] for k in keys if ctx.get(k) in (None, "")))
    return ", ".join(owners)


def _blocked(id_, name, shown_by, owners):
    return Link(id_, name, False, shown_by, "needs %s" % owners)


def l1_host(facts, ctx):
    """The file's hash equals rpm's digest for it, from one owner package that verifies clean."""
    shown = ("pilot01/sha256sum.txt, rpm-qf.txt, filedigests.txt, rpm-V.txt, pkg.txt "
             "[sha256sum; rpm -qf; rpm -q FILEDIGESTS; rpm -V; rpm -q SHA256HEADER]")
    meta = facts.json("meta.json")
    path = meta.get("trace_file") if isinstance(meta, dict) else None
    if not isinstance(path, str) or not path:
        raise Fault("meta.json: trace_file is missing")
    ctx["trace_file"] = path

    sha_text = facts.text("pilot01/sha256sum.txt")
    tokens = sha_text.split()
    if not tokens or not _HEX64.match(tokens[0].lower()):
        # The walk saves sha256sum's exit code. A missing file is a finding about the trace, so L1 reports it.
        sha_rc = _rc(facts, "pilot01/sha256sum.rc") if facts.exists("pilot01/sha256sum.rc") else 0
        if sha_rc != 0:
            return Link("L1", "host", False, shown,
                        "sha256sum could not read %s (exit code %d): %s. The file is not on the pilot, "
                        "so there is nothing to trace." % (path, sha_rc, sha_text.strip() or "no message"))
        raise Fault("pilot01/sha256sum.txt: no sha256 found")
    file_sha = tokens[0].lower()
    ctx["file_sha256"] = file_sha

    qf_rc = _rc(facts, "pilot01/rpm-qf.rc")
    qf_text = facts.text("pilot01/rpm-qf.txt").strip()
    if qf_rc != 0:
        # rpm explains itself, for example "file /etc/hostname is not owned by any package".
        return Link("L1", "host", False, shown,
                    "rpm -qf says: %s. No package owns %s, so there is nothing to trace."
                    % (qf_text or "nothing (exit code %d)" % qf_rc, path))
    owners = sorted(set(l.strip() for l in qf_text.splitlines() if l.strip()))
    if len(owners) != 1:
        return Link("L1", "host", False, shown,
                    "%s is owned by %d packages, not one: %s" % (path, len(owners), "; ".join(owners)))
    fields = owners[0].split("|")
    if len(fields) != 5:
        raise Fault("pilot01/rpm-qf.txt: expected name|epoch|version|release|arch")
    nevra = "%s-%s:%s-%s.%s" % tuple(fields)
    ctx["nevra"] = nevra
    ctx["rpm_file"] = "%s-%s-%s.%s.rpm" % (fields[0], fields[2], fields[3], fields[4])  # file names carry no epoch

    digest = _digest_for(facts.text("pilot01/filedigests.txt"), path)
    v_rc = _rc(facts, "pilot01/rpm-V.rc")
    v_text = facts.text("pilot01/rpm-V.txt").strip()
    pkg = facts.text("pilot01/pkg.txt").strip().split("\n")[0].split("|", 3)
    if len(pkg) != 4:
        raise Fault("pilot01/pkg.txt: expected header|payload|installtime|signature")
    for label, val in (("SHA256HEADER", pkg[0]), ("PAYLOADDIGEST", pkg[1])):
        if not _HEX64.match(val.lower()):
            raise Fault("pilot01/pkg.txt: %s is not a sha256: %r" % (label, val))
    ctx["header"], ctx["payload"] = pkg[0].lower(), pkg[1].lower()
    try:
        ctx["installtime"] = int(pkg[2])
    except ValueError:
        raise Fault("pilot01/pkg.txt: INSTALLTIME is not an integer: %r" % pkg[2])
    m = re.search(r"key ID ([0-9a-f]{8,16})", pkg[3], re.I)
    ctx["sigpgp_keyid"] = m.group(1).lower() if m else None
    if digest:
        ctx["filedigest"] = digest

    problems = []
    if not digest:
        problems.append("rpm lists no file digest for %s in %s" % (path, nevra))
    elif digest != file_sha:
        problems.append("sha256sum of %s is %s, but rpm's file digest is %s"
                        % (path, _short(file_sha), _short(digest)))
    if v_rc != 0 or v_text:
        problems.append("rpm -V is not clean (exit code %d): %s" % (v_rc, v_text or "no detail"))
    if problems:
        return Link("L1", "host", False, shown, "; ".join(problems))
    return Link("L1", "host", True, shown,
                "%s is owned by %s. Its sha256 %s equals rpm's file digest. rpm -V is clean. "
                "Installed at %s." % (path, nevra, _short(file_sha), _iso(ctx["installtime"])))


def _manifest_file(facts, bundle, filename):
    """The bundle-manifest.json entry for one RPM file name. Returns (entry or None, problem)."""
    doc = facts.json("target-raw/bundles/%s/bundle-manifest.json" % bundle)
    hits = []
    for entry in (doc.get("entries") or []) if isinstance(doc, dict) else []:
        for f in entry.get("files") or []:
            if os.path.basename(f.get("bundle_path", "")) == filename:
                hits.append(f)
    if not hits:
        return None, "bundle-manifest.json of %s does not list %s" % (bundle, filename)
    if len(set(h["bundle_path"] for h in hits)) > 1:
        return None, "bundle-manifest.json of %s lists %s in more than one place" % (bundle, filename)
    return hits[0], None


def l2_store(facts, ctx):
    """A downloaded copy is the installed package: same header, payload and file digests."""
    shown = ("pilot01/candidates/<bundle>/{sha256,qp,filedigests,kv}.txt, "
             "target-raw bundle-manifest.json [sha256sum; rpm -qp; rpm -Kv]")
    owners = _needs(ctx, "nevra", "header", "payload", "filedigest", "trace_file")
    if owners:
        return _blocked("L2", "store", shown, owners)

    root = "pilot01/candidates"
    matched, skipped = [], []
    for b in facts.listdir(root):
        qp = facts.text("%s/%s/qp.txt" % (root, b)).strip().split("\n")[0].split("|")
        if len(qp) < 2:
            raise Fault("%s/%s/qp.txt: expected header|payload|..." % (root, b))
        cand = _digest_for(facts.text("%s/%s/filedigests.txt" % (root, b)), ctx["trace_file"])
        if (qp[0].lower(), qp[1].lower(), cand) == (ctx["header"], ctx["payload"], ctx["filedigest"]):
            matched.append(b)
        else:
            skipped.append(b)
    if not matched:
        tried = ", ".join(skipped) or "none downloaded"
        return Link("L2", "store", False, shown,
                    "no downloaded copy has the installed header digest, payload digest and file "
                    "digest. A matching name is not enough. Tried: %s." % tried)

    problems, found = [], None
    for b in matched:
        base = "%s/%s" % (root, b)
        parts = facts.text(base + "/sha256.txt").split()
        if len(parts) < 2 or not _HEX64.match(parts[0].lower()):
            raise Fault("%s/sha256.txt: expected '<sha256>  <path>'" % base)
        sha, filename = parts[0].lower(), os.path.basename(parts[1])
        # The playbook saves each download as <bundle>-<rpm name>, so two bundles can share one temp
        # folder. The manifest lists the plain rpm name.
        if filename.startswith(b + "-"):
            filename = filename[len(b) + 1:]
        entry, why = _manifest_file(facts, b, filename)
        ok_kv, keyid, kv_why = _parse_kv(facts.text(base + "/kv.txt"), _rc(facts, base + "/kv.rc"))
        if found is None:
            found = (sha, entry["bundle_path"] if entry else None, keyid)
            ctx["F"] = sha
            if entry:
                ctx["rpm_bundle_path"] = entry["bundle_path"]
            ctx["kv_keyid"] = keyid
        elif (sha, entry["bundle_path"] if entry else None) != found[:2]:
            problems.append("%s gives a different sha256 or path than %s" % (b, matched[0]))
        if why:
            problems.append(why)
        elif (entry.get("sha256") or "").lower() != sha:
            problems.append("sha256 of the copy from %s is %s, but bundle-manifest.json says %s"
                            % (b, _short(sha), _short(entry.get("sha256"))))
        if kv_why:
            problems.append("%s: %s" % (b, kv_why))
    ctx["l2_bundles"] = list(matched)
    if problems:
        return Link("L2", "store", False, shown, "; ".join(problems))
    extra = "" if len(matched) == 1 else " Also matched: %s." % ", ".join(matched[1:])
    miss = (" Did not match: %s." % ", ".join(skipped)) if skipped else ""
    return Link("L2", "store", True, shown,
                "The copy from %s has the installed header digest %s, payload digest %s and file "
                "digest %s. Its sha256 %s equals bundle-manifest.json. rpm -Kv is OK, key id %s.%s%s"
                % (matched[0], _short(ctx["header"]), _short(ctx["payload"]),
                   _short(ctx["filedigest"]), _short(ctx["F"]), ctx["kv_keyid"], extra, miss))


def l3_import(facts, ctx):
    """The bundle that was current at install time loaded F, by its journal, marker and runs log."""
    shown = ("import01/journal.jsonl, imported/<bundle>.json, runs/<bundle>-<stamp>.json; "
             "target-raw BUNDLE-MANIFEST [journalctl -t sc-import]")
    owners = _needs(ctx, "F", "rpm_bundle_path", "installtime")
    if owners:
        return _blocked("L3", "import", shown, owners)

    installed = ctx["installtime"]
    line, later = pick_current_bundle(facts.jsonl("import01/journal.jsonl", skip_bad=True), installed)
    if line is None:
        return Link("L3", "import", False, shown,
                    "no import that moved the alias finished before the install at %s, so no bundle "
                    "can have served it" % _iso(installed))
    bundle = line.get("bundle")
    if not isinstance(bundle, str) or not _NAME.match(bundle):
        raise Fault("import01/journal.jsonl: the chosen line has no usable bundle name")
    ctx["B"] = bundle
    ctx["B_finished"] = line.get("finished")
    F, bpath = ctx["F"], ctx["rpm_bundle_path"]
    problems = []

    # The journal, the marker and the file itself must all give one bundle_manifest_sha256.
    marker = facts.json("import01/imported/%s.json" % bundle)
    actual = facts.sha256("target-raw/bundles/%s/BUNDLE-MANIFEST" % bundle)
    ctx["bundle_manifest_sha256"] = actual
    for who, val in (("journal", line.get("manifest_sha256")),
                     ("import marker", marker.get("manifest_sha256") if isinstance(marker, dict) else None)):
        if val != actual:
            problems.append("bundle_manifest_sha256 in the %s is %s, but BUNDLE-MANIFEST hashes to %s"
                            % (who, _short(val), _short(actual)))
    sums = parse_sums(facts.text("target-raw/bundles/%s/BUNDLE-MANIFEST" % bundle))
    if sums.get(bpath) != F:
        problems.append("BUNDLE-MANIFEST of %s does not list %s with sha256 %s" % (bundle, bpath, _short(F)))

    # The runs log: the one started when the journal says, with an intent and a done line for F.
    stamp = "%s-%s" % (bundle, runs_stamp(line.get("started")))
    logs = [n for n in facts.listdir("import01/runs") if n.startswith(stamp)]
    store = store_path(bundle, bpath)
    loaded = False
    for name in logs:
        rows = facts.jsonl("import01/runs/%s" % name)
        intent = any(r.get("op") == "raw" and r.get("state") == "intent" and r.get("path") == store
                     and r.get("sha256") == F for r in rows if isinstance(r, dict))
        done = any(r.get("op") == "raw" and r.get("state") == "done" and r.get("path") == store
                   for r in rows if isinstance(r, dict))
        if intent and done:
            loaded = True
            ctx["runs_log"] = name
            break
    if not logs:
        problems.append("no runs log starts with %s" % stamp)
    elif not loaded:
        problems.append("the runs log for %s has no intent and done lines for %s with sha256 %s"
                        % (bundle, store, _short(F)))

    # Name later bundles that also hold F, so nobody wonders why the walk did not use them.
    also = []
    for other in later:
        name = other.get("bundle")
        rel = "target-raw/bundles/%s/BUNDLE-MANIFEST" % name
        if isinstance(name, str) and _NAME.match(name) and facts.exists(rel) \
                and parse_sums(facts.text(rel)).get(bpath) == F:
            also.append("%s (imported %s, after the install)" % (name, other.get("finished")))
    ctx["later_with_F"] = [a.split(" ")[0] for a in also]

    head = "%s, by time: current at the install (%s), imported %s" % (bundle, _iso(installed), line.get("finished"))
    tail = (" Later bundles that also hold F and are not used: %s." % "; ".join(also)) if also else ""
    if problems:
        return Link("L3", "import", False, shown, "%s. %s.%s" % (head, "; ".join(problems), tail))
    return Link("L3", "import", True, shown,
                "%s. The journal, the marker and BUNDLE-MANIFEST give bundle_manifest_sha256 %s. "
                "BUNDLE-MANIFEST lists F %s, and the runs log shows it loaded.%s"
                % (head, _short(actual), _short(F), tail))


def _lock_commit_of(facts, B):
    """(builds record, lock commit) for one bundle. Both L4 and B4 start here."""
    builds = facts.json("gitlab/release/builds/%s.json" % B)
    C = builds.get("lock_commit") if isinstance(builds, dict) else None
    if not isinstance(C, str) or not _COMMIT.match(C):
        raise Fault("gitlab/release/builds/%s.json: lock_commit is not a commit id" % B)
    return builds, C


def _bundle_lock(facts, B, bm_sha):
    """What the sealed bundle B, its builds record and the lock at its lock commit say to each other.

    bm_sha is the hash of B's BUNDLE-MANIFEST. Returns (C, lock, system, resolved, problems), where
    system is the hash of target-a.yaml at C. L4 and B4 both run it, one for F's bundle and one for D's.
    """
    raw = "target-raw/bundles/%s" % B
    builds, C = _lock_commit_of(facts, B)
    doc = facts.json("%s/bundle-manifest.json" % raw)
    src = doc.get("source") if isinstance(doc, dict) else None
    if not isinstance(src, dict):
        raise Fault("%s/bundle-manifest.json has no usable source for %s" % (raw, B))
    problems = []

    if builds.get("state") != "sealed":
        problems.append("the builds record state is %r, not sealed" % builds.get("state"))
    if builds.get("bundle") != B:
        problems.append("the builds record is for %r, not %s" % (builds.get("bundle"), B))
    if builds.get("manifest_sha256") != bm_sha:
        problems.append("bundle_manifest_sha256 in the builds record is %s, but BUNDLE-MANIFEST hashes to %s"
                        % (_short(builds.get("manifest_sha256")), _short(bm_sha)))
    if src.get("lock_commit") != C:
        problems.append("the lock commit in the builds record (%s) differs from bundle-manifest.json (%s)"
                        % (_short(C, 8), _short(src.get("lock_commit"), 8)))

    # resolved.yaml must be on BUNDLE-MANIFEST, named by the bundle, and equal to the lock at C.
    sums = parse_sums(facts.text("%s/BUNDLE-MANIFEST" % raw))
    resolved = facts.sha256("%s/resolved.yaml" % raw)
    if sums.get("resolved.yaml") != resolved:
        problems.append("resolved.yaml hashes to %s, but BUNDLE-MANIFEST says %s"
                        % (_short(resolved), _short(sums.get("resolved.yaml"))))
    if sums.get("bundle-manifest.json") != facts.sha256("%s/bundle-manifest.json" % raw):
        problems.append("bundle-manifest.json does not match its BUNDLE-MANIFEST line")
    if src.get("lock_sha256") != resolved:
        problems.append("bundle-manifest.json gives lock sha256 %s, but resolved.yaml hashes to %s"
                        % (_short(src.get("lock_sha256")), _short(resolved)))

    at = "gitlab/manifests/at/%s" % C
    lock = None
    if facts.status("%s/lock.yaml" % at) == 404:
        problems.append("there is no lock at commit %s (404)" % _short(C, 8))
    else:
        at_lock = facts.sha256("%s/lock.yaml" % at)
        if at_lock != resolved:
            problems.append("the lock at commit %s hashes to %s, but resolved.yaml hashes to %s"
                            % (_short(C, 8), _short(at_lock), _short(resolved)))
        lock = facts.yaml("%s/lock.yaml" % at)

    system = None
    if facts.status("%s/target-a.yaml" % at) == 404:
        problems.append("there is no target-a.yaml at commit %s (404)" % _short(C, 8))
    else:
        system = facts.sha256("%s/target-a.yaml" % at)
    if lock is not None and system is not None:
        for who, val in (("the lock", lock.get("manifest_sha256")),
                         ("bundle-manifest.json", src.get("manifest_sha256"))):
            if val != system:
                problems.append("system_manifest_sha256 in %s is %s, but target-a.yaml at commit %s "
                                "hashes to %s" % (who, _short(val), _short(C, 8), _short(system)))
    return C, lock, system, resolved, problems


def _seal_text(bm_sha, resolved, C, system):
    """What a clean `_bundle_lock` shows, in words. L4 and B4 both print it."""
    return ("The bundle is sealed. bundle_manifest_sha256 %s matches the builds record. "
            "resolved.yaml %s equals the lock at commit %s. system_manifest_sha256 %s matches "
            "the lock, bundle-manifest.json and target-a.yaml."
            % (_short(bm_sha), _short(resolved), _short(C, 8), _short(system)))


def _lock_entry(lock, F=None, D=None):
    """The lock entry for file F or for image digest D, with its product's catalog id and key. Or None."""
    found = None
    for e in (lock.get("entries") or []) if isinstance(lock, dict) else []:
        if not isinstance(e, dict):
            continue
        for item in (e.get("files") or []) if F else (e.get("images") or []):
            if isinstance(item, dict) and (item.get("sha256") == F if F else item.get("digest") == "sha256:" + D):
                found = dict(item, catalog=e.get("catalog"), gpg_key=e.get("gpg_key"))
    return found


def l4_lock(facts, ctx):
    """The sealed bundle's lock, at its lock commit, holds F and agrees with the bundle."""
    shown = ("gitlab/release/builds/<bundle>.json; target-raw bundle-manifest.json, resolved.yaml, "
             "BUNDLE-MANIFEST; gitlab/manifests/at/<C>/lock.yaml, target-a.yaml")
    owners = _needs(ctx, "B", "bundle_manifest_sha256", "F")
    if owners:
        return _blocked("L4", "lock", shown, owners)

    B, F = ctx["B"], ctx["F"]
    C, lock, system, resolved, problems = _bundle_lock(facts, B, ctx["bundle_manifest_sha256"])
    ctx["C"] = C
    if system is not None:
        ctx["system_manifest_sha256"] = system

    entry = _lock_entry(lock, F=F)
    if lock is not None:
        if entry is None:
            problems.append("the lock at commit %s does not list F %s" % (_short(C, 8), _short(F)))
        else:
            # Later links read what L4 found, even when L4 fails, so each fails on its own reason.
            ctx["lock_entry"] = entry
            if not entry.get("drop") or not entry.get("record"):
                problems.append("the lock entry for F has no drop or record path")

    note = ("Lock commit %s may be a merge of an unrelated MR, so L5 starts from the first commit "
            "that holds F." % _short(C, 8))
    if problems:
        return Link("L4", "lock", False, shown, "%s. %s" % ("; ".join(problems), note))
    return Link("L4", "lock", True, shown,
                "%s The lock lists F %s with drop %s. %s"
                % (_seal_text(ctx["bundle_manifest_sha256"], resolved, C, system),
                   _short(F), entry["drop"], note))


# ---- L5: the merge requests ---------------------------------------------------------------------

_COMMIT_TIME = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$")
_PAGE = 100  # GitLab's largest page. A list this long may be cut short.


def _commit_epoch(value):
    m = _COMMIT_TIME.match(value) if isinstance(value, str) else None
    if not m:
        raise Fault("%r: not a commit time like 2026-11-30T07:37:35.000+00:00" % (value,))
    y, mo, d, h, mi, s, zone = m.groups()
    t = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(s), 0, 0, 0))
    if zone != "Z":
        offset = (int(zone[1:3]) * 60 + int(zone[4:6])) * 60
        t -= offset if zone[0] == "+" else -offset
    return t


def first_commit_holding(facts, commits, test):
    """The oldest commit for which test(facts, sha) is true, or None.

    Oldest is by committed_date, then by list order (GitLab lists newest first, so a later entry is
    older). test must treat a saved 404 as "not there yet", because files appear partway through
    the history.
    """
    order = sorted(range(len(commits)),
                   key=lambda i: (_commit_epoch(commits[i].get("committed_date")), -i))
    for i in order:
        if test(facts, commits[i]["id"]):
            return commits[i]["id"]
    return None


def _commit_list(facts, C):
    rel = "gitlab/manifests/commits-%s.json" % C
    commits = facts.json(rel)
    if not isinstance(commits, list) or not all(isinstance(c, dict) and _COMMIT.match(str(c.get("id")))
                                                for c in commits):
        raise Fault("%s: expected a list of commits with 40-digit ids" % rel)
    if len(commits) >= _PAGE:
        # A full page may hide the commit we want, and a guess here would be a false trace.
        raise Fault("%s: a full page of %d commits, so older ones may be missing" % (rel, len(commits)))
    return commits


def _lock_holds(facts, sha, want):
    """Does the lock at one commit hold what `want` names: (list key, field, value)?

    A file is ("files", "sha256", F); an image is ("images", "digest", "sha256:<D>").
    """
    rel = "gitlab/manifests/at/%s/lock.yaml" % sha
    text = facts.text(rel, missing_ok=True)
    if text is None or want[2] not in text:  # the quick check saves parsing 68 KB for every commit
        return False
    lock = facts.yaml(rel)
    for e in (lock.get("entries") or []) if isinstance(lock, dict) else []:
        for f in (e.get(want[0]) or []) if isinstance(e, dict) else []:
            if isinstance(f, dict) and f.get(want[1]) == want[2]:
                return True
    return False


def _manifest_lists(facts, sha, product):
    doc = facts.yaml("gitlab/manifests/at/%s/target-a.yaml" % sha, missing_ok=True)
    for e in (doc.get("entries") or []) if isinstance(doc, dict) else []:
        if isinstance(e, dict) and e.get("catalog") == product:
            return True
    return False


def _login(user):
    return user.get("username") if isinstance(user, dict) and user.get("username") else "unknown"


def _pick_mr(mrs):
    """Of the MRs that hold one commit, the one merged into main, or else the first."""
    return next((m for m in mrs if m.get("state") == "merged" and m.get("target_branch") == "main"), mrs[0])


def _find_mr(facts, sha, ancestors, what, C):
    """The MR that brought one commit into main, with the facts L5 prints. Returns (info, problems)."""
    short = _short(sha, 8)
    listed = facts.json("gitlab/manifests/commit-mrs/%s.json" % sha, missing_ok=True)
    mrs = [m for m in listed if isinstance(m, dict)] if isinstance(listed, list) else []
    if not mrs:
        return None, ["%s: commit %s belongs to no merge request" % (what, short)]
    iid = _pick_mr(mrs).get("iid")
    if not isinstance(iid, int) or isinstance(iid, bool):
        raise Fault("gitlab/manifests/commit-mrs/%s.json: the merge request has no number" % sha)
    mr = facts.json("gitlab/manifests/mr/%d.json" % iid)
    approvals = facts.json("gitlab/manifests/mr/%d-approvals.json" % iid)
    if not isinstance(mr, dict) or not isinstance(approvals, dict):
        raise Fault("gitlab/manifests/mr/%d.json or its approvals file is not a JSON object" % iid)

    problems = []
    who = "MR !%d (%s, commit %s)" % (iid, what, short)
    if mr.get("state") != "merged":
        problems.append("%s is not merged (state %r)" % (who, mr.get("state")))
    if mr.get("target_branch") != "main":
        problems.append("%s targets %r, not main" % (who, mr.get("target_branch")))
    merges = [s for s in (mr.get("squash_commit_sha"), mr.get("merge_commit_sha")) if s]
    if not any(s in ancestors for s in merges):
        problems.append("%s: its merge or squash commit %s is not among the ancestors of lock commit %s"
                        % (who, _short(merges[0], 8) if merges else "(none)", _short(C, 8)))

    approvers = []
    for a in approvals.get("approved_by") or []:
        user = a.get("user") if isinstance(a, dict) and isinstance(a.get("user"), dict) else a
        if _login(user) != "unknown":
            approvers.append(_login(user))
    pipe = mr.get("head_pipeline") or mr.get("pipeline")
    info = {"commit": sha, "iid": iid, "url": mr.get("web_url"), "author": _login(mr.get("author")),
            "merged_by": _login(mr.get("merged_by")), "merged_at": mr.get("merged_at"),
            "pipeline": pipe if isinstance(pipe, dict) else None, "approvers": approvers}
    return info, problems


def _mr_text(info):
    pipe = info["pipeline"]
    pipe_text = ("pipeline %s %s %s" % (pipe.get("id"), pipe.get("status"), pipe.get("web_url"))
                 if pipe else "pipeline: none recorded")
    return "MR !%d %s, author %s, merged by %s at %s, %s, approvals: %s" % (
        info["iid"], info["url"], info["author"], info["merged_by"], info["merged_at"], pipe_text,
        ", ".join(info["approvers"]) or "none recorded")


def l5_mrs(facts, ctx):
    """The first commit whose lock holds F, and the first whose target-a.yaml lists the product, were
    merged to main by MRs that are among the lock commit's ancestors."""
    shown = ("gitlab/manifests/commits-<C>.json, at/<sha>/lock.yaml and target-a.yaml, commit-mrs/<sha>.json, "
             "mr/<n>.json, mr/<n>-approvals.json [GET repository/commits?ref_name=C&per_page=100; "
             "commits/:sha/merge_requests; merge_requests/:iid; /approvals]")
    owners = _needs(ctx, "F", "C", "lock_entry")
    if owners:
        return _blocked("L5", "manifests", shown, owners)

    F, C = ctx["F"], ctx["C"]
    product = ctx["lock_entry"].get("catalog")
    ctx["mr_F"] = ctx["mr_product"] = None
    commits = _commit_list(facts, C)
    ancestors = set(c["id"] for c in commits)
    problems, found = [], []
    if C not in ancestors:
        problems.append("lock commit %s is not in its own commit list" % _short(C, 8))

    for key, what, test in (("mr_F", "F", lambda f, s: _lock_holds(f, s, ("files", "sha256", F))),
                            ("mr_product", "the product line %s" % product,
                             lambda f, s: _manifest_lists(f, s, product))):
        sha = first_commit_holding(facts, commits, test) if product else None
        if sha is None:
            problems.append("no listed commit has %s %s" % (
                "a lock that holds" if key == "mr_F" else "a target-a.yaml that lists",
                _short(F) if key == "mr_F" else product))
            continue
        info, why = _find_mr(facts, sha, ancestors, "F" if key == "mr_F" else "product line", C)
        ctx[key] = info
        problems.extend(why)
        if info:
            found.append("%s first appears %s at commit %s: %s." % (
                what[0].upper() + what[1:], "in the lock" if key == "mr_F" else "in target-a.yaml",
                _short(sha, 8), _mr_text(info)))

    if problems:
        return Link("L5", "manifests", False, shown, "%s. %s" % ("; ".join(problems), " ".join(found)))
    return Link("L5", "manifests", True, shown,
                "%s Each MR is merged into main, and its merge commit is among the ancestors of lock "
                "commit %s (%d commits listed)." % (" ".join(found), _short(C, 8), len(commits)))


# ---- L6: the vetting record ---------------------------------------------------------------------

_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "NEGLIGIBLE", "UNKNOWN")


def strip_approval(record):
    """The record as the vetting branch holds it: the approved copy without its `approval`."""
    return dict((k, v) for k, v in record.items() if k != "approval")


def _opt(facts, rel, kind):
    """A fact that may be gone: None for a file that is absent or has a saved 404."""
    if not facts.exists(rel):
        return None
    return getattr(facts, kind)(rel, True)


def _gated_counts(record):
    """`5 CRITICAL fixed, 12 HIGH fixed, 2 HIGH not-fixed`, counted from analysis.gated[]."""
    analysis = record.get("analysis")
    gated = analysis.get("gated") if isinstance(analysis, dict) else None
    counts = collections.Counter()
    for f in gated if isinstance(gated, list) else []:
        if isinstance(f, dict):
            counts[(str(f.get("severity")), str(f.get("fix") or "no fix field"))] += 1
    if not counts:
        return "none listed"
    def order(key):
        sev = key[0]
        return (_SEVERITIES.index(sev) if sev in _SEVERITIES else len(_SEVERITIES), sev, key[1])
    return ", ".join("%d %s %s" % (counts[k], k[0], k[1]) for k in sorted(counts, key=order))


def _decision_text(record):
    decision = record.get("decision")
    approval = record.get("approval")
    by = approval.get("approved_by") if isinstance(approval, dict) else None
    pipe = approval.get("pipeline") if isinstance(approval, dict) else None
    return ("Decision: %s. Gated findings: %s. Approved by %s at %s (pipeline %s)."
            % (decision.get("result") if isinstance(decision, dict) else "none", _gated_counts(record),
               _login_of(by), approval.get("approved_at") if isinstance(approval, dict) else "none",
               pipe.get("url") if isinstance(pipe, dict) else "none"))


def _login_of(user):
    return user.get("login") if isinstance(user, dict) and user.get("login") else "nobody"


def _record_parts(record, key, drop):
    """The path-hash in `records/sha256/<key>/<drop>.<hash>.json`, or None. Read it, never recompute it."""
    m = re.match(r"^records/sha256/%s/%s\.([0-9a-f]+)\.json$" % (key, re.escape(drop)), record)
    return m.group(1) if m and _NAME.match(drop) else None


def _branch_rel(key, drop, path_hash):
    return "records/sha256/%s/%s/%s/%s.json" % (key[:2], key, drop, path_hash)


def _vetting_copies(facts, B, key, name, entry, extra=None):
    """The three copies of one vetting record: in bundle B, in approved-raw, and on the vetting branch.

    key is F or D without its prefix, and name says which. extra(label, subject) may add problems per copy.
    Returns (copies, problems, bundle_sha, early). copies holds bundle, approved and branch (None for a
    copy that is gone). early is a reason the lock's record path cannot be used, and nothing was compared.
    """
    drop, record = entry.get("drop"), entry.get("record")
    bundle_rel = "target-raw/bundles/%s/vetting/%s.json" % (B, key)
    copies = {"bundle": _opt(facts, bundle_rel, "json")}
    if not isinstance(drop, str) or not drop or not isinstance(record, str) or not record:
        return copies, [], None, ("the lock entry for %s has no drop or record path, so the approved "
                                  "copy cannot be found" % name)
    path_hash = _record_parts(record, key, drop)
    if not path_hash:
        return copies, [], None, ("the lock's record path %s is not records/sha256/<%s>/<drop>.<hash>.json"
                                  % (record, name))
    approved_rel = "vet-raw/approved-raw/%s" % record
    branch_rel = "gitlab/bundles/vetting/%s" % _branch_rel(key, drop, path_hash)
    copies["approved"] = approved = _opt(facts, approved_rel, "json")
    copies["branch"] = branch = _opt(facts, branch_rel, "json")
    bundle = copies["bundle"]

    problems = []
    for label, rel, doc in (("bundle copy", bundle_rel, bundle), ("approved-raw copy", approved_rel, approved),
                            ("vetting branch copy", branch_rel, branch)):
        if doc is None:
            problems.append("there is no %s at %s" % (label, rel))
        elif not isinstance(doc, dict):
            problems.append("the %s at %s is not a JSON object" % (label, rel))
        else:
            subject = doc.get("subject")
            got = subject.get("sha256") if isinstance(subject, dict) else None
            if got != key:
                problems.append("subject.sha256 in the %s is %s, not %s %s" % (label, _short(got), name, _short(key)))
            if doc.get("verdict") != "passed":
                problems.append("verdict in the %s is %r, not passed" % (label, doc.get("verdict")))
            if doc.get("drop") != drop:
                problems.append("drop in the %s is %r, but the lock says %s" % (label, doc.get("drop"), drop))
            if doc.get("product_id") != entry.get("catalog"):
                problems.append("product_id in the %s is %r, but the lock entry's catalog is %r"
                                % (label, doc.get("product_id"), entry.get("catalog")))
            if extra:
                problems.extend(extra(label, subject if isinstance(subject, dict) else {}))

    bundle_sha = None
    if isinstance(bundle, dict):
        bundle_sha = facts.sha256(bundle_rel)
        listed = parse_sums(facts.text("target-raw/bundles/%s/BUNDLE-MANIFEST" % B)).get("vetting/%s.json" % key)
        if listed != bundle_sha:
            problems.append("the bundle copy hashes to %s, but BUNDLE-MANIFEST says %s"
                            % (_short(bundle_sha), _short(listed)))
        if isinstance(approved, dict) and facts.sha256(approved_rel) != bundle_sha:
            problems.append("the approved-raw copy is not the same file as the bundle copy")
    if isinstance(approved, dict):
        approval = approved.get("approval")
        if not isinstance(approval, dict) or _login_of(approval.get("approved_by")) == "nobody":
            problems.append("the approved-raw copy has no approval with an approver")
        if isinstance(branch, dict) and strip_approval(approved) != branch:
            problems.append("the approved-raw copy without its approval differs from the vetting branch copy")
    return copies, problems, bundle_sha, None


def l6_vetting(facts, ctx):
    """Three copies of the vetting record agree: the bundle's, the approved-raw one, and the vetting
    branch's (which lacks the approval). Each says F passed, from the lock's drop."""
    shown = ("target-raw bundles/<B>/vetting/<F>.json, BUNDLE-MANIFEST; vet-raw approved-raw/<record>; "
             "gitlab/bundles/vetting records/sha256/<F[:2]>/<F>/<drop>/<hash>.json")
    owners = _needs(ctx, "F", "B", "lock_entry")
    if owners:
        return _blocked("L6", "vetting", shown, owners)

    F, B, entry = ctx["F"], ctx["B"], ctx["lock_entry"]
    copies, problems, bundle_sha, early = _vetting_copies(facts, B, F, "F", entry)
    bundle = copies["bundle"]
    if isinstance(bundle, dict):
        ctx["vet_record"] = bundle  # kept for L7 and L8 even when a check below fails
    if early:
        return Link("L6", "vetting", False, shown, early)

    summary = _decision_text(bundle) if isinstance(bundle, dict) else ""
    if problems:
        return Link("L6", "vetting", False, shown, "%s. %s" % ("; ".join(problems), summary))
    return Link("L6", "vetting", True, shown,
                "The bundle copy (sha256 %s, on its BUNDLE-MANIFEST line) equals the approved-raw copy. "
                "The approved-raw copy without its approval equals the vetting branch copy. All three have "
                "subject.sha256 F %s, verdict passed and drop %s. %s"
                % (_short(bundle_sha), _short(F), entry["drop"], summary))


# ---- L7: the acquisition record -----------------------------------------------------------------

def _acq_drop(vet):
    """The drop name from a vetting record, or None when it is not a plain name."""
    drop = vet.get("drop")
    return drop if isinstance(drop, str) and _NAME.match(drop) else None


def _acq_paths(vet):
    """(drop, record_path) from a vetting record, or None when either is not usable. The record path goes
    into a URL and a save path, so it must pass the same plain-path rule as every other record path."""
    drop, rpath = _acq_drop(vet), vet.get("record_path")
    return (drop, rpath) if drop and _safe_rel(rpath) else None


def _acq_files(facts, vet):
    """The acquisition record and its drop's SHA256SUMS, as the vetting record names them.

    Returns (rec, sums_text, rec_rel, rpath, gone). rec is the record when it is a JSON object. gone
    lists what is missing or unusable, each as a sentence.
    """
    drop, rpath = _acq_drop(vet), vet.get("record_path")
    if not drop:
        return None, None, None, None, ["the vetting record names no usable drop (%r)" % (vet.get("drop"),)]
    if not _safe_rel(rpath):
        return None, None, None, None, [
            "record_path %r in the vetting record (drop %s) is not a plain relative path, so the "
            "acquisition record is not read" % (rpath, drop)]
    base = "vet-raw/quarantine-raw/drops/%s" % drop
    rec_rel, sums_rel = "%s/%s" % (base, rpath), base + "/SHA256SUMS"
    rec = _opt(facts, rec_rel, "json")
    sums_text = _opt(facts, sums_rel, "text")
    gone = ["no acquisition record at %s" % rec_rel] if rec is None else []
    if sums_text is None:
        gone.append("no SHA256SUMS at %s" % sums_rel)
    if rec is not None and not isinstance(rec, dict):
        gone.append("the acquisition record at %s is not a JSON object" % rec_rel)
    return (rec if isinstance(rec, dict) else None), sums_text, rec_rel, rpath, gone


def _job_text(rec):
    job = rec.get("job") if isinstance(rec.get("job"), dict) else {}
    return ("job %s (job %s, pipeline %s, runner %s)"
            % (job.get("job_url"), job.get("job_id"), job.get("pipeline_id"), job.get("runner")))


def l7_acquisition(facts, ctx):
    """The acquisition record is the one that crossed into the vetting enclave: its hash is on the
    drop's SHA256SUMS, and it names F."""
    shown = "vet-raw quarantine-raw drops/<drop>/<record_path>, drops/<drop>/SHA256SUMS"
    owners = _needs(ctx, "F", "vet_record")
    if owners:
        return _blocked("L7", "acquisition", shown, owners)

    F, vet = ctx["F"], ctx["vet_record"]
    subject = vet.get("subject")
    drop_path = subject.get("drop_path") if isinstance(subject, dict) else None
    rec, sums_text, rec_rel, rpath, gone = _acq_files(facts, vet)
    if rec is not None:
        ctx["acq_record"] = rec
    if gone or rec is None:
        return Link("L7", "acquisition", False, shown, "; ".join(gone))

    problems = []
    sums = parse_sums(sums_text)
    rec_sha = facts.sha256(rec_rel)
    if sums.get(rpath) != rec_sha:
        problems.append("the record hashes to %s, but its SHA256SUMS line for %s says %s"
                        % (_short(rec_sha), rpath, _short(sums.get(rpath))))
    if rec.get("digest") != "sha256:" + F:
        problems.append("digest in the record is %s, not sha256:%s" % (_short(str(rec.get("digest")), 20), _short(F)))
    if not drop_path:
        problems.append("the vetting record has no subject.drop_path")
    elif sums.get(drop_path) != F:
        problems.append("SHA256SUMS does not list F %s for %s (it says %s)"
                        % (_short(F), drop_path, _short(sums.get(drop_path))))
    if rec.get("product_id") != vet.get("product_id"):
        problems.append("product_id in the record is %r, but the vetting record says %r"
                        % (rec.get("product_id"), vet.get("product_id")))

    facts_text = ("source_url %s; acquired_at %s; nevra %s; %s."
                  % (rec.get("source_url"), rec.get("acquired_at"), rec.get("nevra"), _job_text(rec)))
    if problems:
        return Link("L7", "acquisition", False, shown, "%s. %s" % ("; ".join(problems), facts_text))
    return Link("L7", "acquisition", True, shown,
                "The record's sha256 %s is on its SHA256SUMS line for %s. Its digest is sha256:%s. "
                "SHA256SUMS lists F for %s. product_id %s matches the vetting record. %s"
                % (_short(rec_sha), rpath, _short(F), drop_path, rec.get("product_id"), facts_text))


# ---- L8: the vendor key -------------------------------------------------------------------------

def key_ids(fingerprint):
    """(short8, long16): the key ids rpm shows. A v4 fingerprint has 40 digits and the ids are its tail.
    A v6 fingerprint has 64 digits and the ids come from its head: long is the first 16, short is digits 9 to 16."""
    fp = fingerprint.lower()
    if len(fp) == 64:
        return fp[8:16], fp[:16]
    return fp[-8:], fp[-16:]


_PIN = re.compile(r"^([0-9A-F]{40}|[0-9A-F]{64})$")   # a v4 or v6 fingerprint, as the catalog writes it


def _id_matches(found, expected):
    """A key id counts only when it is exactly the expected id of the pinned fingerprint.

    The fingerprint is 40 or 64 hex characters. For a v4 key the ids are its tail. For a v6 key the long id is
    the first 16 hex and the short id is hex 9 to 16. Each source has its own length, so a short id never
    stands in for a long one.
    """
    return bool(found) and found == expected


def _pilot_key_file(facts):
    """(repo id, key file path, its sha256, cache problem) for the repo that served the package.

    The cache problem is a sentence when repoquery failed or printed nothing, else None. The playbook runs
    repoquery with --cacheonly, so an empty dnf cache gives no repo id, and from_repo.rc shows why.
    """
    lines = facts.text("pilot01/from_repo.txt").strip().splitlines()
    repo_id = lines[0].strip() if lines else ""
    rc = facts.text("pilot01/from_repo.rc").strip()
    if rc != "0" or not repo_id:
        return repo_id, None, None, "dnf cache is empty or repoquery failed (rc %s)" % (rc or "unknown")
    path, section = None, None
    for line in facts.text("pilot01/target-a.repo").splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
        elif section == repo_id and s.lower().startswith("gpgkey"):
            value = s.partition("=")[2].strip()
            path = value[len("file://"):] if value.startswith("file://") else None
            break
    sha = parse_sums(facts.text("pilot01/keyfiles.txt")).get(path) if path else None
    return repo_id, path, sha, None


def l8_key(facts, ctx):
    """The key that signed the RPM is the catalog's pinned key, seen four ways: the acquisition record,
    rpm -Kv, the installed SIGPGP, and the key file the pilot trusts."""
    shown = ("acquisition record verification; gitlab/catalog/at/<vetting catalog_commit>/<product>.yaml; "
             "pilot01 kv.txt, pkg.txt, from_repo.txt, target-a.repo, keyfiles.txt "
             "[rpm -Kv; rpm -q SIGPGP; sha256sum of the key file]")
    owners = _needs(ctx, "acq_record", "vet_record", "lock_entry")
    if owners:
        return _blocked("L8", "key", shown, owners)

    acq, vet, entry = ctx["acq_record"], ctx["vet_record"], ctx["lock_entry"]
    ver = acq.get("verification") if isinstance(acq.get("verification"), dict) else {}
    meta = acq.get("repo_metadata") if isinstance(acq.get("repo_metadata"), dict) else {}
    method = ver.get("method")
    problems, said = [], []
    if method not in ("gpg", "repo-metadata"):
        problems.append("verification.method is %r; an RPM shows gpg or repo-metadata" % (method,))
    if ver.get("result") != "verified":
        problems.append("verification.result is %r, not verified" % (ver.get("result"),))
    if method == "repo-metadata" and meta.get("signature") != "pinned-key":
        problems.append("repo_metadata.signature is %r, not pinned-key" % (meta.get("signature"),))

    # The catalog commit comes from the vetting record. The acquisition record's own commit is a DMZ
    # commit that the vetting enclave does not hold.
    commit, product = vet.get("catalog_commit"), vet.get("product_id")
    pin = None
    if not _COMMIT.match(str(commit)) or not _NAME.match(str(product)):
        problems.append("the vetting record has no usable catalog_commit and product_id")
    else:
        cat_rel = "gitlab/catalog/at/%s/%s.yaml" % (commit, product)
        cat = _opt(facts, cat_rel, "yaml")
        cat_ver = cat.get("verification") if isinstance(cat, dict) else None
        raw = cat_ver.get("gpg_fingerprint") if isinstance(cat_ver, dict) else None
        pin = re.sub(r"\s", "", raw).upper() if isinstance(raw, str) else None
        if cat is None:
            problems.append("there is no catalog entry at %s" % cat_rel)
        elif not pin or not _PIN.match(pin):
            pin = None
            problems.append("the catalog entry at %s has no usable verification.gpg_fingerprint" % cat_rel)
    if pin:
        short8, long16 = key_ids(pin)
        said.append("The catalog entry %s at commit %s pins %s." % (product, _short(commit, 8), pin))
        fp = ver.get("key_fingerprint")
        if fp is not None or method == "gpg":
            if str(fp).upper() != pin:
                problems.append("key_fingerprint in the acquisition record (%s) differs from the catalog's "
                                "gpg_fingerprint" % fp)
            else:
                said.append("The acquisition record's key_fingerprint is the same.")
        rec_id = ver.get("key_id")
        if rec_id is None and method == "gpg":
            problems.append("the acquisition record has no key_id")
        elif rec_id is not None and str(rec_id).lower() != short8:
            problems.append("key_id %s in the acquisition record is not the short id (%s) of the "
                            "catalog fingerprint" % (rec_id, short8))
        elif rec_id is not None:
            said.append("Its key_id %s is the short id." % rec_id)
        kv, sig = ctx.get("kv_keyid"), ctx.get("sigpgp_keyid")
        for who, val, want in (("rpm -Kv", kv, short8), ("The installed package's SIGPGP", sig, long16)):
            if not val:
                problems.append("%s shows no key id" % (who[0].lower() + who[1:]))
            elif not _id_matches(val, want):
                problems.append("%s names key id %s, which is not the %d-digit id (%s) of the catalog "
                                "fingerprint" % (who, val, len(want), want))
            else:
                said.append("%s names key id %s, the %d-digit id." % (who, val, len(val)))

    repo_id, path, key_sha, cache_problem = _pilot_key_file(facts)
    lock_sha = (entry.get("gpg_key") or {}).get("sha256") if isinstance(entry.get("gpg_key"), dict) else None
    if cache_problem:
        problems.append(cache_problem)
    elif not path:
        problems.append("target-a.repo gives no gpgkey file for the repo %r" % repo_id)
    elif not key_sha or key_sha != lock_sha:
        problems.append("the pilot's key file %s has sha256 %s, but the lock's gpg_key says %s"
                        % (path, _short(key_sha), _short(lock_sha)))
    else:
        said.append("The pilot's key file %s (repo %s) has sha256 %s, equal to the lock's gpg_key."
                    % (path, repo_id, _short(key_sha)))

    head = "method %s, result %s." % (method, ver.get("result"))
    if method == "repo-metadata":
        head += " The signed repomd.xml was checked against the pinned key (%s)." % meta.get("signature")
    if problems:
        return Link("L8", "key", False, shown, "%s %s %s" % (head, "; ".join(problems) + ".", " ".join(said)))
    return Link("L8", "key", True, shown, "%s %s" % (head, " ".join(said)))


# ---- B1 to B8: the booted bootc image -----------------------------------------------------------
#
# Two digests are in play. D is the platform manifest the pilot booted. The vendor signed the index
# that holds it, whose digest is the vetting record's catalog_match value (ctx["index_digest"]).

_STATUS = "pilot02/bootc-status.json"
_SHA_REF = re.compile(r"^sha256:[0-9a-f]{64}$")


def b1_host(facts, ctx):
    """The pilot booted an image by tag from the target registry. D is its platform manifest digest."""
    shown = "pilot02/bootc-status.json [bootc status --json]"
    doc = facts.json(_STATUS)
    status = doc.get("status") if isinstance(doc, dict) else None
    booted = status.get("booted") if isinstance(status, dict) else None
    image = booted.get("image") if isinstance(booted, dict) else None
    if not isinstance(image, dict):
        raise Fault("%s: status.booted.image is missing, so there is no booted image to trace" % _STATUS)
    ref = image.get("image")
    ref = ref.get("image") if isinstance(ref, dict) else None
    if not isinstance(ref, str) or not ref:
        raise Fault("%s: status.booted.image.image.image is missing" % _STATUS)

    digest, arch = image.get("imageDigest"), image.get("architecture")
    if not isinstance(digest, str) or not _SHA_REF.match(digest):
        return Link("B1", "host", False, shown,
                    "imageDigest %r in bootc status is not sha256: and 64 hex digits, so there is no D to trace"
                    % (digest,))
    ctx["D"] = digest[len("sha256:"):]

    host, _, rest = ref.partition("/")
    name = rest.split("@", 1)[0]
    repo, sep, tag = name.rpartition(":")
    if not sep or not tag:
        repo, tag = name, None
    ctx["image_repo"] = repo
    if tag:
        ctx["tag"] = tag
    if isinstance(arch, str) and arch:
        ctx["platform"] = "linux/" + arch

    # The playbook writes the registry from the inventory, so the helper holds no lab address.
    registry = _meta(facts, "target_registry")
    problems = []
    if host != registry:
        problems.append("the booted ref %s comes from %r, not the target registry %s" % (ref, host, registry))
    if not tag:
        problems.append("the booted ref %s has no tag, so the pilot cannot follow a moving tag" % ref)
    if "platform" not in ctx:
        problems.append("bootc status gives no architecture")
    if problems:
        return Link("B1", "host", False, shown, "; ".join(problems))
    return Link("B1", "host", True, shown,
                "The pilot booted %s/%s by the tag :%s, from the target registry %s. D is the platform "
                "manifest digest %s, which bootc status gives as imageDigest. Version %s, %s."
                % (host, repo, tag, registry, _short(ctx["D"]), image.get("version"), ctx["platform"]))


def _meta(facts, key):
    """One string from meta.json, which the playbook writes from the inventory. Missing is a Fault."""
    doc = facts.json("meta.json")
    val = doc.get(key) if isinstance(doc, dict) else None
    if not isinstance(val, str) or not val:
        raise Fault("meta.json: %s is missing" % key)
    return val


def _first_hash(facts, rel):
    tokens = facts.text(rel).split()
    if not tokens or not _HEX64.match(tokens[0].lower()):
        raise Fault("%s: no sha256 found" % rel)
    return tokens[0].lower()


def b2_store(facts, ctx):
    """The registry holds the manifest D: fetched at D, it hashes to D."""
    shown = "pilot02/skopeo-digest.txt, skopeo-tag.txt [sha256sum of skopeo inspect --raw at D and at the tag]"
    owners = _needs(ctx, "D", "tag")
    if owners:
        return _blocked("B2", "store", shown, owners)

    D, tag = ctx["D"], ctx["tag"]
    at_digest, at_tag = _first_hash(facts, "pilot02/skopeo-digest.txt"), _first_hash(facts, "pilot02/skopeo-tag.txt")
    note = ("The tag :%s hashes to %s, %s D. This is a note only, because a tag can move after the pilot booted."
            % (tag, _short(at_tag), "the same as" if at_tag == D else "not the same as"))
    if at_digest != D:
        return Link("B2", "store", False, shown,
                    "skopeo inspect --raw at D %s hashes to %s, so the registry does not hold the manifest "
                    "the pilot booted. %s" % (_short(D), _short(at_digest), note))
    return Link("B2", "store", True, shown,
                "skopeo inspect --raw at D hashes to %s, equal to D. The registry holds the platform "
                "manifest the pilot booted. %s" % (_short(at_digest), note))


def _imported_lines(facts):
    """Journal lines of bundles that imported, oldest finish first. Names are checked, never trusted."""
    out = []
    for line in facts.jsonl("import01/journal.jsonl", skip_bad=True):
        if isinstance(line, dict) and line.get("result") == "imported":
            name = line.get("bundle")
            if not isinstance(name, str) or not _NAME.match(name):
                raise Fault("import01/journal.jsonl: an imported line has no usable bundle name")
            out.append(line)
    out.sort(key=lambda l: (_epoch(l.get("finished")) is None, _epoch(l.get("finished")) or 0))
    return out


def _runs_rows(facts, line):
    """(name, rows) of the runs log the journal line started. The name is None when there is no such log."""
    stamp = "%s-%s" % (line["bundle"], runs_stamp(line.get("started")))
    for name in facts.listdir("import01/runs"):
        if name.startswith(stamp):
            return name, [r for r in facts.jsonl("import01/runs/%s" % name) if isinstance(r, dict)]
    return None, []


def b3_import(facts, ctx):
    """The first bundle imported that loaded D moved the tag to it. Found by time, as L3 is."""
    shown = ("import01/journal.jsonl, runs/<bundle>-<stamp>.json [journalctl -t sc-import; the import's runs log]")
    owners = _needs(ctx, "D", "tag", "image_repo")
    if owners:
        return _blocked("B3", "import", shown, owners)

    D, repo, tag = ctx["D"], ctx["image_repo"], ctx["tag"]
    want = "sha256:" + D
    loaders = []
    for line in _imported_lines(facts):
        name, rows = _runs_rows(facts, line)
        if any(r.get("op") == "image" and r.get("digest") == want and r.get("repo") == repo for r in rows):
            loaders.append((line, name, rows))
    if not loaders:
        return Link("B3", "import", False, shown,
                    "no imported bundle's runs log shows %s loading D %s, so no bundle can have brought it in"
                    % (repo, _short(D)))

    line, name, rows = loaders[0]
    bundle = line["bundle"]
    ctx["BI"] = bundle
    ctx["BI_runs"] = name
    later = ["%s (imported %s)" % (l["bundle"], l.get("finished")) for l, _, _ in loaders[1:]]

    def tag_row(r, state):
        return r.get("op") == "tag" and r.get("state") == state and r.get("repo") == repo and r.get("tag") == tag
    intents = [r for r in rows if tag_row(r, "intent") and r.get("digest") == want]
    problems = []
    if not intents:
        problems.append("the runs log for %s has no tag line moving %s:%s to D %s" % (bundle, repo, tag, _short(D)))
    if not any(tag_row(r, "done") for r in rows):
        problems.append("the runs log for %s has no done line for the tag %s:%s" % (bundle, repo, tag))

    head = "%s, by time: first bundle to load D, imported %s" % (bundle, line.get("finished"))
    tail = (" Later bundles that also loaded D and are not used: %s." % "; ".join(later)) if later else ""
    if problems:
        return Link("B3", "import", False, shown, "%s. %s.%s" % (head, "; ".join(problems), tail))
    return Link("B3", "import", True, shown,
                "%s. Its runs log loaded D %s into %s, then moved the tag :%s to it (old: %s) and finished "
                "that tag.%s" % (head, _short(D), repo, tag, json.dumps(intents[0].get("old")), tail))


def b4_lock(facts, ctx):
    """The lock of that bundle lists D as an image of the pilot's platform, with a drop and a record."""
    shown = ("gitlab/release/builds/<BI>.json; target-raw bundle-manifest.json, resolved.yaml, "
             "BUNDLE-MANIFEST; gitlab/manifests/at/<CI>/lock.yaml, target-a.yaml")
    owners = _needs(ctx, "D", "BI", "platform")
    if owners:
        return _blocked("B4", "lock", shown, owners)

    D, BI, platform = ctx["D"], ctx["BI"], ctx["platform"]
    _, CI = _lock_commit_of(facts, BI)
    ctx["CI"] = CI
    if BI == ctx.get("B") and ctx.get("C") == CI:
        # The same bundle as L4's, and L4 got as far as its seal check (it sets C there). L4 checked the
        # seal, builds record and lock hashes, so B4 only reads the lock. If L4 was blocked, B4 does it all.
        lock = _opt(facts, "gitlab/manifests/at/%s/lock.yaml" % CI, "yaml")
        problems = [] if lock is not None else ["there is no lock at commit %s" % _short(CI, 8)]
        seal = "This is the bundle L4 walked, so L4 checked its seal and the lock hashes."
    else:
        bm_sha = facts.sha256("target-raw/bundles/%s/BUNDLE-MANIFEST" % BI)
        _, lock, system, resolved, problems = _bundle_lock(facts, BI, bm_sha)
        seal = _seal_text(bm_sha, resolved, CI, system)

    entry = _lock_entry(lock, D=D) if lock is not None else None
    if lock is not None:
        if entry is None:
            problems.append("the lock at commit %s does not list D %s" % (_short(CI, 8), _short(D)))
        else:
            ctx["image_entry"] = entry  # later links read it even when B4 fails, so each fails on its own reason
            if entry.get("platform") != platform:
                problems.append("the lock entry for D has platform %s, but the pilot runs %s"
                                % (entry.get("platform"), platform))
            if "index_digest" in entry:
                problems.append("the lock entry for D carries an index_digest, but it must hold only the "
                                "platform manifest digest")
            if not entry.get("drop") or not entry.get("record"):
                problems.append("the lock entry for D has no drop or record path")

    if problems:
        return Link("B4", "lock", False, shown, "%s. %s" % ("; ".join(problems), seal))
    return Link("B4", "lock", True, shown,
                "%s The lock at commit %s lists D %s as an image for %s, with drop %s."
                % (seal, _short(CI, 8), _short(D), platform, entry["drop"]))


def b5_mrs(facts, ctx):
    """The first commit whose lock holds D was merged to main by an MR that is among the lock commit's
    ancestors. The product line is L5's business, not B5's."""
    shown = ("gitlab/manifests/commits-<CI>.json, at/<sha>/lock.yaml, commit-mrs/<sha>.json, "
             "mr/<n>.json, mr/<n>-approvals.json [GET repository/commits?ref_name=CI&per_page=100; "
             "commits/:sha/merge_requests; merge_requests/:iid; /approvals]")
    owners = _needs(ctx, "D", "CI")
    if owners:
        return _blocked("B5", "manifests", shown, owners)

    D, CI = ctx["D"], ctx["CI"]
    ctx["mr_D"] = None
    commits = _commit_list(facts, CI)
    ancestors = set(c["id"] for c in commits)
    problems, found = [], ""
    if CI not in ancestors:
        problems.append("lock commit %s is not in its own commit list" % _short(CI, 8))
    sha = first_commit_holding(facts, commits, lambda f, s: _lock_holds(f, s, ("images", "digest", "sha256:" + D)))
    if sha is None:
        problems.append("no listed commit has a lock that holds D %s" % _short(D))
    else:
        info, why = _find_mr(facts, sha, ancestors, "D", CI)
        ctx["mr_D"] = info
        problems.extend(why)
        if info:
            found = "D first appears in the lock at commit %s: %s." % (_short(sha, 8), _mr_text(info))
    if problems:
        return Link("B5", "manifests", False, shown, "%s. %s" % ("; ".join(problems), found))
    return Link("B5", "manifests", True, shown,
                "%s The MR is merged into main, and its merge commit is among the ancestors of lock "
                "commit %s (%d commits listed)." % (found, _short(CI, 8), len(commits)))


def b6_vetting(facts, ctx):
    """Three copies of D's vetting record agree. The record also names the vendor's index digest."""
    shown = ("target-raw bundles/<BI>/vetting/<D>.json, BUNDLE-MANIFEST; vet-raw approved-raw/<record>; "
             "gitlab/bundles/vetting records/sha256/<D[:2]>/<D>/<drop>/<hash>.json")
    owners = _needs(ctx, "D", "BI", "image_entry", "platform")
    if owners:
        return _blocked("B6", "vetting", shown, owners)

    D, BI, entry, platform = ctx["D"], ctx["BI"], ctx["image_entry"], ctx["platform"]

    def extra(label, subject):
        out = []
        if subject.get("kind") != "image":
            out.append("subject.kind in the %s is %r, not image" % (label, subject.get("kind")))
        if subject.get("platform") != platform:
            out.append("subject.platform in the %s is %r, not %s" % (label, subject.get("platform"), platform))
        return out

    copies, problems, bundle_sha, early = _vetting_copies(facts, BI, D, "D", entry, extra)
    bundle = copies["bundle"]
    if isinstance(bundle, dict):
        ctx["vet_image"] = bundle  # kept for B7 and B8 even when a check below fails
        match = bundle.get("catalog_match")
        value = match.get("value") if isinstance(match, dict) else None
        if isinstance(match, dict) and match.get("by") == "digest" and isinstance(value, str) and _SHA_REF.match(value):
            ctx["index_digest"] = value[len("sha256:"):]
        else:
            problems.append("catalog_match in the bundle copy is not a sha256 digest match, so the vendor's "
                            "index digest is unknown")
    if early:
        return Link("B6", "vetting", False, shown, early)

    summary = _decision_text(bundle) if isinstance(bundle, dict) else ""
    if problems:
        return Link("B6", "vetting", False, shown, "%s. %s" % ("; ".join(problems), summary))
    return Link("B6", "vetting", True, shown,
                "The bundle copy (sha256 %s, on its BUNDLE-MANIFEST line) equals the approved-raw copy. "
                "The approved-raw copy without its approval equals the vetting branch copy. All three have "
                "subject.sha256 D %s, kind image, platform %s, verdict passed and drop %s. %s "
                "The vendor index digest %s comes from catalog_match."
                % (_short(bundle_sha), _short(D), platform, entry["drop"], summary, _short(ctx["index_digest"])))


def b7_acquisition(facts, ctx):
    """The acquisition record is the one that crossed into the vetting enclave. Its content holds D, and
    its digest, source URL and signed digest all name the vendor's index."""
    shown = "vet-raw quarantine-raw drops/<drop>/<record_path>, drops/<drop>/SHA256SUMS"
    owners = _needs(ctx, "D", "vet_image", "index_digest", "platform")
    if owners:
        return _blocked("B7", "acquisition", shown, owners)

    D, vet, index, platform = ctx["D"], ctx["vet_image"], ctx["index_digest"], ctx["platform"]
    rec, sums_text, rec_rel, rpath, gone = _acq_files(facts, vet)
    if rec is not None:
        ctx["acq_image"] = rec
    if gone or rec is None:
        return Link("B7", "acquisition", False, shown, "; ".join(gone))

    problems = []
    rec_sha = facts.sha256(rec_rel)
    listed = parse_sums(sums_text).get(rpath)
    if listed != rec_sha:
        problems.append("the record hashes to %s, but its SHA256SUMS line for %s says %s"
                        % (_short(rec_sha), rpath, _short(listed)))
    content = [c for c in rec.get("content") or [] if isinstance(c, dict)]
    if not any(c.get("platform") == platform and c.get("digest") == "sha256:" + D for c in content):
        problems.append("content[] in the record has no %s entry with digest sha256:%s"
                        % (platform, _short(D)))
    if rec.get("digest") != "sha256:" + index:
        problems.append("digest in the record is %s, but the catalog_match digest is sha256:%s"
                        % (_short(str(rec.get("digest")), 20), _short(index)))
    source = rec.get("source_url")
    at = str(source).rpartition("@")[2] if "@" in str(source) else None
    if at != "sha256:" + index:
        problems.append("the digest in source_url is %s, not sha256:%s" % (_short(at, 20), _short(index)))
    if rec.get("product_id") != vet.get("product_id"):
        problems.append("product_id in the record is %r, but the vetting record says %r"
                        % (rec.get("product_id"), vet.get("product_id")))

    seen = "source_url %s; acquired_at %s; %s." % (source, rec.get("acquired_at"), _job_text(rec))
    if problems:
        return Link("B7", "acquisition", False, shown, "%s. %s" % ("; ".join(problems), seen))
    return Link("B7", "acquisition", True, shown,
                "The record's sha256 %s is on its SHA256SUMS line for %s. Its content[] lists %s with D %s. "
                "Its digest and the digest in source_url are both the vendor index digest %s, the "
                "catalog_match digest. product_id %s matches the vetting record. %s"
                % (_short(rec_sha), rpath, platform, _short(D), _short(index), rec.get("product_id"), seen))


def b8_key(facts, ctx):
    """The vendor's cosign key is the catalog's pinned key, seen three ways: the catalog entry, the
    acquisition record, and the key file that crossed in the drop. It signed the vendor's index."""
    shown = ("acquisition record verification; vet-raw SHA256SUMS evidence/oci/<name>/cosign.pub; "
             "gitlab/catalog/at/<vetting catalog_commit>/<product>.yaml")
    owners = _needs(ctx, "vet_image", "acq_image", "index_digest")
    if owners:
        return _blocked("B8", "key", shown, owners)

    vet, acq, index = ctx["vet_image"], ctx["acq_image"], ctx["index_digest"]
    ver = acq.get("verification") if isinstance(acq.get("verification"), dict) else {}
    method, key = ver.get("method"), ver.get("key_sha256")
    problems, said = [], []
    if method != "cosign-key":
        problems.append("verification.method is %r; an image shows cosign-key" % (method,))
    if ver.get("result") != "verified":
        problems.append("verification.result is %r, not verified" % (ver.get("result"),))
    if ver.get("signed_digest") != "sha256:" + index:
        problems.append("signed_digest in the acquisition record is %s, but the vendor index digest is sha256:%s"
                        % (_short(str(ver.get("signed_digest")), 20), _short(index)))
    else:
        said.append("cosign signed the vendor index digest %s." % _short(index))

    # The catalog commit comes from the vetting record. The acquisition record's own commit is a DMZ
    # commit that the vetting enclave does not hold.
    commit, product = vet.get("catalog_commit"), vet.get("product_id")
    if not _COMMIT.match(str(commit)) or not _NAME.match(str(product)):
        problems.append("the vetting record has no usable catalog_commit and product_id")
    else:
        cat_rel = "gitlab/catalog/at/%s/%s.yaml" % (commit, product)
        cat = _opt(facts, cat_rel, "yaml")
        cat_ver = cat.get("verification") if isinstance(cat, dict) else None
        pin = cat_ver.get("cosign_key_sha256") if isinstance(cat_ver, dict) else None
        if cat is None:
            problems.append("there is no catalog entry at %s" % cat_rel)
        elif not isinstance(pin, str) or not _HEX64.match(pin):
            problems.append("the catalog entry at %s has no usable verification.cosign_key_sha256" % cat_rel)
        elif key is None:
            problems.append("the acquisition record has no key_sha256 to match the catalog's cosign_key_sha256 (%s)"
                            % _short(pin))
        elif key != pin:
            problems.append("key_sha256 in the acquisition record (%s) differs from the catalog's "
                            "cosign_key_sha256 (%s)" % (_short(str(key)), _short(pin)))
        else:
            said.append("The catalog entry %s at commit %s pins key sha256 %s, the same as key_sha256 in "
                        "the acquisition record." % (product, _short(commit, 8), _short(pin)))

    subject = vet.get("subject")
    drop_path = subject.get("drop_path") if isinstance(subject, dict) else None
    drop = _acq_drop(vet)
    if not isinstance(drop_path, str) or not drop_path or not drop:
        problems.append("the vetting record has no usable subject.drop_path and drop")
    else:
        pub = "evidence/oci/%s/cosign.pub" % os.path.basename(drop_path)
        sums_text = _opt(facts, "vet-raw/quarantine-raw/drops/%s/SHA256SUMS" % drop, "text")
        line = parse_sums(sums_text).get(pub) if sums_text is not None else None
        if key is None:
            problems.append("the acquisition record has no key_sha256, so cosign.pub (%s) has nothing to match"
                            % pub)
        elif line != key:
            problems.append("SHA256SUMS lists cosign.pub (%s) as %s, but key_sha256 in the record is %s"
                            % (pub, _short(line), _short(str(key))))
        else:
            said.append("SHA256SUMS lists %s with the same sha256." % pub)

    head = "method %s, result %s." % (method, ver.get("result"))
    if problems:
        return Link("B8", "key", False, shown, "%s %s %s" % (head, "; ".join(problems) + ".", " ".join(said)))
    return Link("B8", "key", True, shown, "%s %s" % (head, " ".join(said)))


# ---- The read planner ---------------------------------------------------------------------------
#
# The playbook asks `reads` what to fetch next, fetches it, saves it into the facts folder, and asks
# again for the next stage. Each stage plans from facts the stages before it saved. A read is
# {"save": path in the facts folder, "source": where to read it, "path": what to ask for, "missing_ok"}.
# missing_ok is true where a 404 is a real answer that a link reports, such as a file that a commit
# does not have yet.

STAGES = ("bundles", "store", "chain", "commits", "history", "records", "mrs")
_HEADS = (("manifests", "main"), ("release", "builds"), ("bundles", "vetting"), ("bundles", "main"),
          ("bundles", "drops"), ("catalog", "main"))


def _read(save, source, path, missing_ok=False):
    return {"save": save, "source": source, "path": path, "missing_ok": missing_ok}


_LAYOUT_KEYS = ("gitlab_group", "lock_path", "system_manifest_path", "catalog_dir")


def _layout(facts):
    """Where the lab keeps things in GitLab, from meta.json: the group, the lock and system manifest paths
    in the manifests project, and the catalog's entries folder. Each is checked like any record path,
    because it goes into a URL. A group may be nested (top/sub), which GitLab wants as top%2Fsub."""
    lay = {}
    for key in _LAYOUT_KEYS:
        val = _meta(facts, key)
        if not _safe_rel(val):
            raise Fault("meta.json: %s %r is not a plain relative path" % (key, val))
        lay[key] = val
    lay["group"] = lay["gitlab_group"].replace("/", "%2F")
    return lay


def _gl(lay, project, tail):
    return "projects/%s%%2F%s/%s" % (lay["group"], project, tail)


def _gl_file(lay, project, repo_path, ref):
    return _gl(lay, project, "repository/files/%s/raw?ref=%s" % (urllib.parse.quote(repo_path, safe=""), ref))


def _at_reads(lay, sha):
    """The lock and the system manifest at one manifests commit. Neither is in every commit."""
    return [_read("gitlab/manifests/at/%s/lock.yaml" % sha, "gitlab",
                  _gl_file(lay, "manifests", lay["lock_path"], sha), True),
            _read("gitlab/manifests/at/%s/target-a.yaml" % sha, "gitlab",
                  _gl_file(lay, "manifests", lay["system_manifest_path"], sha), True)]


def _unique(items):
    out = []
    for i in items:
        if i and i not in out:
            out.append(i)
    return out


def _dedupe(rs):
    seen, out = set(), []
    for r in rs:
        if r["save"] not in seen:
            seen.add(r["save"])
            out.append(r)
    return out


_SAFE_REL = re.compile(r"^[A-Za-z0-9._+~-]+(/[A-Za-z0-9._+~-]+)*$")


def _safe_rel(path):
    """A path from a record that may go into a read path, a URL and a save path unquoted.

    Only letters, digits and . _ + ~ - in segments split by /, with no . or .. segment. So no ?, #, &,
    % (which hides %2e%2e), backslash, drive or leading slash. RPM names use + and ~.
    """
    return (isinstance(path, str) and bool(_SAFE_REL.match(path))
            and all(seg not in (".", "..") for seg in path.split("/")))


def _plan_ctx(facts, ctx, bootc, with_locks):
    """Run the links that find the planner's keys, after L1, on one ctx. A link that fails still fills
    what it found."""
    l2_store(facts, ctx)
    l3_import(facts, ctx)
    if with_locks:
        l4_lock(facts, ctx)
    if bootc:
        b1_host(facts, ctx)
        b3_import(facts, ctx)
        if with_locks:
            b4_lock(facts, ctx)


def _sides(ctx, bootc):
    """(key, bundle, lock entry or None) for F and, with bootc, for D. Sides with no key or bundle are left out."""
    out = [(ctx.get("F"), ctx.get("B"), ctx.get("lock_entry"))]
    if bootc:
        out.append((ctx.get("D"), ctx.get("BI"), ctx.get("image_entry")))
    return [s for s in out if s[0] and s[1]]


def _mr_commits(facts, ctx, bootc):
    """The first commit that holds F, the first that holds D, and the first that lists the product."""
    out = []
    entry = ctx.get("lock_entry")
    if ctx.get("F") and ctx.get("C") and entry:
        commits = _commit_list(facts, ctx["C"])
        F, product = ctx["F"], entry.get("catalog")
        out.append(first_commit_holding(facts, commits, lambda f, s: _lock_holds(f, s, ("files", "sha256", F))))
        if product:
            out.append(first_commit_holding(facts, commits, lambda f, s: _manifest_lists(f, s, product)))
    if bootc and ctx.get("D") and ctx.get("CI"):
        D = ctx["D"]
        out.append(first_commit_holding(facts, _commit_list(facts, ctx["CI"]),
                                        lambda f, s: _lock_holds(f, s, ("images", "digest", "sha256:" + D))))
    return _unique(out)


def reads(facts_dir, stage, bootc=True, as_=None):
    """What to fetch for one stage, from the facts saved so far. An empty list means nothing to fetch."""
    if stage == "heads":
        if as_ not in ("before", "after"):
            raise Fault("heads needs --as before or --as after, not %r" % (as_,))
        lay = _layout(Facts(facts_dir))
        return [_read("heads/%s/%s-%s.json" % (as_, project, branch), "gitlab",
                      _gl(lay, project, "repository/branches/" + branch)) for project, branch in _HEADS]
    if stage not in STAGES:
        raise Fault("%r is not a stage. The stages are: heads, %s" % (stage, ", ".join(STAGES)))

    facts = Facts(facts_dir)
    ctx = {}
    if not l1_host(facts, ctx).ok:
        return []  # no owner package means nothing to trace, so nothing more to fetch

    if stage == "bundles":
        out = []
        for name in _unique(l["bundle"] for l in _imported_lines(facts)):
            for f in ("BUNDLE-MANIFEST", "bundle-manifest.json", "resolved.yaml"):
                out.append(_read("target-raw/bundles/%s/%s" % (name, f), "target-raw", "bundles/%s/%s" % (name, f)))
        return _dedupe(out)

    if stage == "store":
        out = []
        for name in _unique(l["bundle"] for l in _imported_lines(facts)):
            entry, _ = _manifest_file(facts, name, ctx["rpm_file"])
            if entry:
                if not _safe_rel(entry["bundle_path"]):
                    raise Fault("target-raw/bundles/%s/bundle-manifest.json: bundle_path %r is not a plain "
                                "relative path" % (name, entry["bundle_path"]))
                out.append(_read("pilot01/candidates/%s" % name, "pilot-download",
                                 store_path(name, entry["bundle_path"])))
        return _dedupe(out)

    lay = _layout(facts)
    _plan_ctx(facts, ctx, bootc, stage in ("records", "mrs"))
    bundles = _unique([ctx.get("B"), ctx.get("BI") if bootc else None])
    locks = _unique([_lock_commit_of(facts, b)[1] for b in bundles]) if stage in ("commits", "history") else []

    if stage == "chain":
        out = []
        for key, bundle, _ in _sides(ctx, bootc):
            rel = "bundles/%s/vetting/%s.json" % (bundle, key)
            out.append(_read("target-raw/" + rel, "target-raw", rel, True))
        for b in bundles:
            out.append(_read("gitlab/release/builds/%s.json" % b, "gitlab",
                             _gl_file(lay, "release", "builds/%s.json" % b, "builds")))
        return _dedupe(out)

    if stage == "commits":
        out = []
        for c in locks:
            out.append(_read("gitlab/manifests/commits-%s.json" % c, "gitlab",
                             _gl(lay, "manifests", "repository/commits?ref_name=%s&per_page=100" % c)))
            out.extend(_at_reads(lay, c))
        return _dedupe(out)

    if stage == "history":
        out = []
        for c in locks:
            for commit in _commit_list(facts, c):
                out.extend(_at_reads(lay, commit["id"]))
        return _dedupe(out)

    if stage == "records":
        out = []
        for key, bundle, entry in _sides(ctx, bootc):
            out.extend(_record_reads(facts, lay, key, bundle, entry))
        for sha in _mr_commits(facts, ctx, bootc):
            out.append(_read("gitlab/manifests/commit-mrs/%s.json" % sha, "gitlab",
                             _gl(lay, "manifests", "repository/commits/%s/merge_requests" % sha), True))
        return _dedupe(out)

    out = []  # mrs
    for sha in _mr_commits(facts, ctx, bootc):
        listed = facts.json("gitlab/manifests/commit-mrs/%s.json" % sha, missing_ok=True)
        mrs = [m for m in listed if isinstance(m, dict)] if isinstance(listed, list) else []
        iid = _pick_mr(mrs).get("iid") if mrs else None
        if isinstance(iid, int) and not isinstance(iid, bool):
            out.append(_read("gitlab/manifests/mr/%d.json" % iid, "gitlab", _gl(lay, "manifests", "merge_requests/%d" % iid)))
            out.append(_read("gitlab/manifests/mr/%d-approvals.json" % iid, "gitlab",
                             _gl(lay, "manifests", "merge_requests/%d/approvals" % iid)))
    return _dedupe(out)


def _record_reads(facts, lay, key, bundle, entry):
    """The approved record, the vetting branch copy, the acquisition record, SHA256SUMS and the catalog
    entry for one item. The lock names the record, and the bundle's copy of it names the rest."""
    out = []
    drop, record = (entry or {}).get("drop"), (entry or {}).get("record")
    if isinstance(drop, str) and _NAME.match(drop) and isinstance(record, str) and _safe_rel(record):
        path_hash = _record_parts(record, key, drop)
        if path_hash:
            out.append(_read("vet-raw/approved-raw/" + record, "vet-raw", "approved-raw/" + record, True))
            branch = _branch_rel(key, drop, path_hash)
            out.append(_read("gitlab/bundles/vetting/" + branch, "gitlab", _gl_file(lay, "bundles", branch, "vetting"), True))
    vet = _opt(facts, "target-raw/bundles/%s/vetting/%s.json" % (bundle, key), "json")
    if not isinstance(vet, dict):
        return out
    paths = _acq_paths(vet)
    if paths:
        base = "quarantine-raw/drops/%s/" % paths[0]
        for tail in (paths[1], "SHA256SUMS"):
            out.append(_read("vet-raw/" + base + tail, "vet-raw", base + tail, True))
    commit, product = vet.get("catalog_commit"), vet.get("product_id")
    if _COMMIT.match(str(commit)) and _NAME.match(str(product)):
        out.append(_read("gitlab/catalog/at/%s/%s.yaml" % (commit, product), "gitlab",
                         _gl_file(lay, "catalog", "%s/%s.yaml" % (lay["catalog_dir"], product), commit), True))
    return out


# ---- check, compare and the command line --------------------------------------------------------

SUMMARY = "unsigned chain (Phase 1)"
_LINKS = (l1_host, l2_store, l3_import, l4_lock, l5_mrs, l6_vetting, l7_acquisition, l8_key)
_IMAGE_LINKS = (b1_host, b2_store, b3_import, b4_lock, b5_mrs, b6_vetting, b7_acquisition, b8_key)


def _skipped(ids, why):
    return Link(ids, "skipped", None, "", "not run because %s. A later link has nothing to compare." % why)


def check(facts_dir, bootc=True):
    """Run L1 to L8 and, with bootc, B1 to B8 on one ctx. Returns the links, with a SKIP link where a
    failed first link of a chain leaves the rest with nothing to compare."""
    facts, ctx = Facts(facts_dir), {}
    first = l1_host(facts, ctx)
    out = [first]
    if not first.ok:
        out.append(_skipped("L2 to L8, B1 to B8" if bootc else "L2 to L8", "L1 failed"))
        return out
    out.extend(fn(facts, ctx) for fn in _LINKS[1:])
    if bootc:
        b1 = b1_host(facts, ctx)
        out.append(b1)
        if b1.ok:
            out.extend(fn(facts, ctx) for fn in _IMAGE_LINKS[1:])
        else:
            out.append(_skipped("B2 to B8", "B1 failed"))
    return out


def _head_id(facts, rel):
    doc = facts.json(rel)
    commit = doc.get("commit") if isinstance(doc, dict) else None
    sha = commit.get("id") if isinstance(commit, dict) else None
    if not isinstance(sha, str) or not sha:
        raise Fault("%s: commit.id is missing" % rel)
    return sha


def compare(facts_dir):
    """What changed between the before and after saves: registry snapshot lines and branch heads.
    An empty list means nothing changed."""
    facts, diffs = Facts(facts_dir), []
    before = set(facts.text("snap-before.txt").splitlines())
    after = set(facts.text("snap-after.txt").splitlines())
    diffs.extend("only in snap-before.txt: %s" % l for l in sorted(before - after))
    diffs.extend("only in snap-after.txt: %s" % l for l in sorted(after - before))

    heads = dict((w, [n for n in facts.listdir("heads/" + w) if n.endswith(".json")]) for w in ("before", "after"))
    if not heads["before"] and not heads["after"]:
        diffs.append("no branch heads were saved, so a moved branch would go unseen")
    else:
        # A head that neither run saved would read as "same", so each expected head must be in one of them.
        for project, branch in _HEADS:
            name = "%s-%s.json" % (project, branch)
            if name not in heads["before"] and name not in heads["after"]:
                diffs.append("branch head %s-%s is missing from both heads/before and heads/after"
                             % (project, branch))
    for name in sorted(set(heads["before"]) | set(heads["after"])):
        label = name[:-len(".json")]
        if name not in heads["after"]:
            diffs.append("branch head %s is only in heads/before" % label)
        elif name not in heads["before"]:
            diffs.append("branch head %s is only in heads/after" % label)
        else:
            was, now = _head_id(facts, "heads/before/" + name), _head_id(facts, "heads/after/" + name)
            if was != now:
                diffs.append("branch head %s moved from %s to %s" % (label, was[:12], now[:12]))
    return diffs


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Fault("bad command line: %s" % message)


def _parser():
    p = _Parser(prog="trace_chain.py", description="Check one installed file back to its vendor, from saved facts.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("reads", help="print the reads for one stage, as JSON")
    r.add_argument("facts_dir")
    r.add_argument("stage")
    r.add_argument("--no-bootc", action="store_true")
    r.add_argument("--as", dest="as_", default=None, help="before or after, for the heads stage")
    c = sub.add_parser("check", help="check the chain and print one line per link")
    c.add_argument("facts_dir")
    c.add_argument("--no-bootc", action="store_true")
    d = sub.add_parser("compare", help="compare the before and after saves")
    d.add_argument("facts_dir")
    return p


def _line(link):
    detail = " ".join(link.detail.split())
    if link.ok is None:
        return "SKIP %s  %s" % (link.id, detail)
    return "%s %s %s  %s  [%s]" % ("PASS" if link.ok else "FAIL", link.id, link.name, detail, link.shown_by)


def main(argv=None):
    """Exit code: 0 all good, 2 a link failed or a difference was found, 1 a fault (a fact is unreadable)."""
    try:
        args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
        if args.cmd == "reads":
            print(json.dumps(reads(args.facts_dir, args.stage, bootc=not args.no_bootc, as_=args.as_), indent=2))
            return 0
        if args.cmd == "check":
            links = check(args.facts_dir, bootc=not args.no_bootc)
            total = 8 if args.no_bootc else 16
            failed = [l for l in links if l.ok is False]
            for link in links:
                print(_line(link))
            if failed:
                print("TRACE FAILED %d of %d links  %s" % (len(failed), total, SUMMARY))
                return 2
            print("TRACE OK %d/%d links  %s" % (total, total, SUMMARY))
            return 0
        if args.cmd == "compare":
            diffs = compare(args.facts_dir)
            print("\n".join(diffs) if diffs else "SAME")
            return 2 if diffs else 0
        raise Fault("bad command line: give one of reads, check or compare")
    except Fault as e:
        print("fault: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
