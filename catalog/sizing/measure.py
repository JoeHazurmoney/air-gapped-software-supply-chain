#!/usr/bin/env python3
"""Measure the size of every candidate in candidates.yaml without downloading content.

Story P1-F1-S0. Runs inside the acquire-tools image (lab/images/acquire-tools) on the
DMZ host, which has internet access:

    RPM  whole-repo candidates (whole_repo_url): repodata/repomd.xml, then primary.xml; sums every
         package's size. No dnf, no baseline.
         Other RPM entries: dnf download --resolve --url --installroot <baseline rpmdb> (dependency closure
         against each pinned bootc build's own installed packages, unioned; nothing downloaded or subtracted)
         + dnf repoquery %{downloadsize}; updateinfo.xml for advisory pairs.
         Runs on the PXE VM (needs the uplink), with SIZING_BASELINE_ROOTS and
         SIZING_BASELINE_IMAGES set (issue #46)
    OCI  skopeo inspect (linux/amd64 layer sizes); shared layers counted once
    raw  HTTP HEAD Content-Length
    OCP  oc-mirror --v2 --dry-run + skopeo inspect for enabled entries when
         REGISTRY_AUTH_FILE is set; otherwise (or when disabled) the entry's estimate

Writes measured.json next to this file and catalog/SIZING.md.
Python 3.12 (the distro Python of the AlmaLinux 10.3 image). Standard library plus
PyYAML and rpm, both from the distro.
"""
import datetime
import glob
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.dirname(HERE)
GIB = 1024 ** 3
MIB = 1024 ** 2
BASE_REPOS = ["baseos", "appstream", "crb"]


def run(cmd, check=True, env=None):
    p = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed ({p.returncode}): {p.stderr.strip()[:500]}")
    return p.stdout


# ---------------------------------------------------------------- RPM
PREFIX = "sizing-"


def dnf_repo_ids(entry, ids):
    """Repos from repo_urls get a prefixed id, so they can't clash with a repo the image defines
    (epel-release already defines `epel`). Other ids pass through."""
    own = entry.get("repo_urls") or {}
    return [PREFIX + i if i in own else i for i in ids]


def report_repo_id(rid):
    """The candidate's own id, for the report."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) else rid


def dnf_args(entry):
    args = ["-q", "--setopt=install_weak_deps=False"]
    for rid, url in (entry.get("repo_urls") or {}).items():
        # Metadata only here; signatures are checked at acquire (P1-F2-S3).
        args += [f"--repofrompath={PREFIX}{rid},{url}", f"--setopt={PREFIX}{rid}.gpgcheck=0"]
    return args


def parse_rpm_filename(fn):
    base = fn.rsplit("/", 1)[-1][: -len(".rpm")]
    nvr, arch = base.rsplit(".", 1)
    nv, release = nvr.rsplit("-", 1)
    name, version = nv.rsplit("-", 1)
    return name, version, release, arch


def repoquery(entry, repos, specs, extra=(), releasever=None):
    if not specs:
        return []
    rel = ["--releasever", releasever] if releasever else []
    out = run(["dnf", "repoquery", *dnf_args(entry), *rel, "--repo", ",".join(dnf_repo_ids(entry, repos)), *extra,
               "--qf", "%{name}|%{evr}|%{arch}|%{downloadsize}|%{reponame}\n", *specs])
    rows = []
    for line in out.splitlines():
        if line.strip():
            n, evr, arch, size, repo = line.split("|")
            rows.append({"name": n, "evr": evr, "arch": arch, "size": int(size), "repo": report_repo_id(repo)})
    return rows


def evr_tuple(evr):
    epoch, rest = evr.split(":", 1) if ":" in evr else ("0", evr)
    version, release = rest.rsplit("-", 1)
    return (epoch, version, release)


def advisory_packages(advisory):
    """Package names and fixed EVRs in an advisory, from the cached updateinfo.xml files."""
    found = {}
    for path in glob.glob("/var/cache/**/*updateinfo.xml.gz", recursive=True):
        with gzip.open(path) as f:
            for u in ET.parse(f).getroot().iter("update"):
                if u.findtext("id") != advisory:
                    continue
                for p in u.iter("package"):
                    epoch = p.get("epoch")
                    evr = (f"{epoch}:" if epoch not in (None, "0") else "") + f"{p.get('version')}-{p.get('release')}"
                    found[(p.get("name"), p.get("arch"))] = evr
    return found


def baseline_package_count(root):
    """How many packages the baseline root's rpm database holds. An empty or unreadable one is
    refused: dnf would then treat every dependency as missing and the closure would be too big."""
    try:
        out = run(["rpm", "--root", root, "-qa"])
    except (RuntimeError, subprocess.CalledProcessError) as e:
        raise RuntimeError(f"baseline rpm database at {root} is unreadable: {e}")
    count = len([ln for ln in out.splitlines() if ln.strip()])
    if count == 0:
        raise RuntimeError(f"baseline rpm database at {root} is empty")
    return count


def baseline_info(root, image):
    """What each RPM record says about its baseline. image is repo:tag@sha256:..."""
    ref, digest = image.split("@", 1)
    return {"image": ref, "digest": digest, "package_count": baseline_package_count(root)}


def baseline_releasever(root):
    """The baseline's own release, so dnf expands $releasever the way the image would."""
    return run(["rpm", "--root", root, "-q", "--qf", "%{VERSION}", "almalinux-release"]).strip()


def dnf_baseline_args(root, releasever):
    """dnf options that make the installed set the root's own rpm database.
    No reposdir override: the root holds only the database, so dnf4 falls back to the sizing
    container's repo config (verified on the PXE VM in acquire-tools; see the #46 task 1 report)."""
    return ["--installroot", root, "--releasever", releasever]


def row_spec(row):
    """A repoquery row as the epoch-less name-version-release.arch spec that dnf download prints."""
    return f"{row['name']}-{row['evr'].split(':', 1)[-1]}.{row['arch']}"


def check_rows(entry_id, label, specs, picks, rows):
    """Refuse a closure that lost a package: every URL dnf gave must come back as a repoquery row,
    and every pick must be among the rows. A bare name matches by name, an exact build by NEVRA."""
    have = {row_spec(r) for r in rows}
    lost = [s for s in specs if s not in have]
    if lost:
        raise RuntimeError(f"{entry_id}: repoquery returned no row for {', '.join(lost)} ({label})")
    names = {r["name"] for r in rows}
    absent = [p for p in picks if p not in have and p not in names]
    if absent:
        raise RuntimeError(f"{entry_id}: picked package not in the closure: {', '.join(absent)} ({label})")


def resolve_one(entry, repos, base_info):
    """One baseline: dnf's closure for the entry's picks against that baseline's root, as repoquery rows."""
    repo_opt = ["--repo", ",".join(dnf_repo_ids(entry, repos))]
    base = dnf_baseline_args(base_info["root"], base_info["releasever"]) if base_info else []
    urls = run(["dnf", "download", *dnf_args(entry), *base, "--resolve", "--url", *repo_opt, *entry["packages"]]).split()
    if base_info:
        # dnf may leave out a picked package the root already has at that version. The picked
        # packages are always in the closure, so fetch them by name too and keep every URL.
        picked = run(["dnf", "download", *dnf_args(entry), *base, "--url", *repo_opt, *entry["packages"]]).split()
        urls = list(dict.fromkeys(urls + picked))
    specs = []
    for u in urls:
        n, v, r, a = parse_rpm_filename(u)
        specs.append(f"{n}-{v}-{r}.{a}")
    rows = repoquery(entry, repos, specs, releasever=base_info["releasever"] if base_info else None)
    if base_info:
        check_rows(entry["id"], base_info["info"]["image"].rsplit("/", 1)[-1], specs, entry["packages"], rows)
    return rows


# ---------------------------------------------------------------- whole repo
REPO_NS = "{http://linux.duke.edu/metadata/repo}"
COMMON_NS = "{http://linux.duke.edu/metadata/common}"


def fetch_https(url):
    """The bytes at an https URL. Anything else is refused."""
    if not url.startswith("https://"):
        raise ValueError(f"only https URLs are fetched, got {url}")
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 (scheme checked above)
        return resp.read()


def decompress_metadata(name, data):
    """The decompressed bytes of a repodata file, chosen by its extension.
    Copied from acquire_rpm.open_metadata: the tools do not import each other."""
    if name.endswith(".zst"):
        try:
            from compression import zstd   # Python 3.14+
            return zstd.decompress(data)
        except ImportError:
            pass
        try:
            import zstandard
        except ImportError as e:
            raise RuntimeError(f"{name} is zstd; neither compression.zstd nor python3-zstandard is available") from e
        return zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)).read()
    if name.endswith(".gz"):
        return gzip.decompress(data)
    if name.endswith(".xz"):
        return lzma.decompress(data)
    return data


def measure_whole_repo(entry, fetch=None):
    """Size a whole rpm repository from its metadata: the sum of every package's size in primary.xml.
    Nothing is downloaded but the two metadata files. fetch(url) -> bytes defaults to an https GET."""
    fetch = fetch or fetch_https
    base = entry["whole_repo_url"]
    if not base.endswith("/"):
        base += "/"
    repomd = fetch(base + "repodata/repomd.xml")
    root = ET.fromstring(repomd)
    href = None
    for data in root.findall(REPO_NS + "data"):
        if data.get("type") == "primary":
            href = data.find(REPO_NS + "location").get("href")
    if not href:
        raise RuntimeError(f"{entry['id']}: repomd.xml in {base} lists no primary metadata")
    primary = decompress_metadata(href, fetch(base + href))
    total, count, arches = 0, 0, set()
    for _, el in ET.iterparse(io.BytesIO(primary), events=("end",)):
        if el.tag != COMMON_NS + "package":
            continue
        if el.get("type") == "rpm":
            total += int(el.find(COMMON_NS + "size").get("package"))
            count += 1
            arches.add(el.findtext(COMMON_NS + "arch"))
        el.clear()
    revision = root.findtext(REPO_NS + "revision") or "unknown"
    return {"id": entry["id"], "ecosystem": "rpm", "enabled": entry.get("enabled", True), "bytes": total,
            "method": "primary.xml package sizes (every package listed)",
            "detail": f"{count} packages in {base} (repomd revision {revision})",
            "whole_repo": True, "package_count": count, "arches": sorted(arches),
            "repomd_sha256": "sha256:" + hashlib.sha256(repomd).hexdigest()}


def measure_rpm(entry, baselines=None, fetch=None):
    """baselines: a list of {root, releasever, info}, one per pinned baseline build. The closure is the
    union of the closure against each root (Joe, 2026-11-25): the pilot installs the older build
    first and upgrades later, so a package only one build lacks must still be carried.
    A whole-repo candidate (whole_repo_url) is sized from primary.xml and needs neither dnf nor baselines."""
    if "whole_repo_url" in entry:
        return measure_whole_repo(entry, fetch)
    res = {"id": entry["id"], "ecosystem": "rpm", "enabled": entry.get("enabled", True)}
    if "full_repos" in entry:
        out = run(["dnf", "repoquery", *dnf_args(entry), "--repo", ",".join(dnf_repo_ids(entry, entry["full_repos"])),
                   "--showduplicates", "--qf", "%{downloadsize}\n"])
        sizes = [int(x) for x in out.split() if x.strip()]
        # full_repos entries are not resolved, so they get no baseline fields.
        res.update(bytes=sum(sizes), method="repoquery --showduplicates (all versions)",
                   detail=f"{len(sizes)} packages in {', '.join(entry['full_repos'])}")
        return res
    repos = list(dict.fromkeys(entry["repos"] + BASE_REPOS))
    merged = {}
    for b in (baselines or [None]):
        for row in resolve_one(entry, repos, b):
            merged.setdefault((row["name"], row["evr"], row["arch"]), row)
    pkgs = list(merged.values())
    pair = []
    if entry.get("advisory_pair"):
        import rpm  # only the acquire-tools image has it; the catalog CI imports this module without it
        fixed = advisory_packages(entry["advisory_pair"])
        closure = {(p["name"], p["arch"]) for p in pkgs}
        for (name, arch), fixed_evr in fixed.items():
            if (name, arch) not in closure:
                continue
            allv = repoquery(entry, repos, [f"{name}.{arch}"], extra=["--showduplicates"],
                             releasever=baselines[0]["releasever"] if baselines else None)
            older = [p for p in allv if rpm.labelCompare(evr_tuple(p["evr"]), evr_tuple(fixed_evr)) < 0]
            if older:
                prev = sorted(older, key=lambda p: _EvrKey(p["evr"]))[-1]
                pair.append(dict(prev, role=f"before {entry['advisory_pair']}", fixed=fixed_evr))
    allpkgs = pkgs + pair
    method = "dnf download --resolve --url + repoquery downloadsize"
    res.update(bytes=sum(p["size"] for p in allpkgs), method=method,
               detail=f"{len(allpkgs)} packages ({len(pair)} older builds for the advisory pair)",
               packages=allpkgs, advisory_pair=entry.get("advisory_pair"))
    if baselines:
        res.update(method="dnf download --resolve --url --installroot <each baseline rpmdb>, union, + repoquery downloadsize",
                   baseline=[b["info"] for b in baselines], resolve="installroot-baseline")
    return res


class _EvrKey:
    """Sort key that orders EVR strings the way rpm does."""

    def __init__(self, evr):
        self.t = evr_tuple(evr)

    def __lt__(self, other):
        import rpm
        return rpm.labelCompare(self.t, other.t) < 0


# ---------------------------------------------------------------- OCI
def measure_oci(entry, seen_layers):
    res = {"id": entry["id"], "ecosystem": "oci", "enabled": entry.get("enabled", True), "images": []}
    total = 0
    for ref in entry.get("refs") or [entry["ref"]]:
        raw = subprocess.run(["skopeo", "inspect", "--raw", f"docker://{ref}"], capture_output=True, check=True).stdout
        top_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        info = json.loads(run(["skopeo", "inspect", "--override-os", "linux", "--override-arch", "amd64",
                               f"docker://{ref}"]))
        layers = info.get("LayersData") or []
        size = sum(l["Size"] for l in layers)
        new = sum(l["Size"] for l in layers if l["Digest"] not in seen_layers)
        seen_layers.update(l["Digest"] for l in layers)
        total += new
        # skopeo's "Digest" is the digest the tag points at (the index for multi-arch images),
        # so the linux/amd64 manifest digest is read from the index itself.
        top = json.loads(raw)
        amd64 = next((m["digest"] for m in top.get("manifests", [])
                      if m.get("platform", {}).get("os") == "linux"
                      and m.get("platform", {}).get("architecture") == "amd64"), top_digest)
        res["images"].append({"ref": ref, "digest": top_digest, "amd64_digest": amd64,
                              "layers": len(layers), "bytes": size, "new_bytes": new})
    res.update(bytes=total, method="skopeo inspect (linux/amd64), shared layers counted once",
               detail="; ".join(f"{i['ref'].rsplit('/', 1)[-1]} {i['bytes'] / MIB:,.0f} MiB" for i in res["images"]))
    return res


# ---------------------------------------------------------------- raw
def measure_raw(entry):
    res = {"id": entry["id"], "ecosystem": "raw", "enabled": entry.get("enabled", True)}
    if "galaxy" in entry:
        ns, name, ver = entry["galaxy"].split("/")
        meta = json.loads(run(["curl", "-sSfL", "--max-time", "60",
                               "https://galaxy.ansible.com/api/v3/plugin/ansible/content/published/collections/index/"
                               f"{ns}/{name}/versions/{ver}/"]))
        res.update(bytes=int(meta["artifact"]["size"]), method="Galaxy API (published size)",
                   detail=f"{meta['artifact']['filename']} sha256 {meta['artifact']['sha256'][:12]}…",
                   url=meta["download_url"], sha256=meta["artifact"]["sha256"])
        return res
    if "url" not in entry:
        res.update(bytes=int(entry["estimate_mib"] * MIB), method="estimate", detail=entry.get("note", ""))
        return res
    out = run(["curl", "-sSIL", "--max-time", "60", "-o", "/dev/null",
               "-w", "%{http_code}|%header{content-length}", entry["url"]])
    code, length = out.strip().split("|")
    if code != "200" or not length:
        raise RuntimeError(f"{entry['id']}: HEAD {entry['url']} -> {code}")
    res.update(bytes=int(length), method="HTTP HEAD Content-Length", detail=entry["url"].rsplit("/", 1)[-1], url=entry["url"])
    return res


# ---------------------------------------------------------------- OCP
def _by_digest(ref):
    """'repo:tag@sha256:x' -> 'repo@sha256:x' (oc-mirror wants the digest alone)."""
    repo, digest = ref.split("@", 1)
    last = repo.rsplit("/", 1)[-1]
    if ":" in last:
        repo = repo[: len(repo) - len(last)] + last.split(":", 1)[0]
    return f"{repo}@{digest}"


def ocp_isc(entry):
    """The ImageSetConfiguration for an ocp entry. Packages are grouped under their catalog."""
    catalogs = {}
    for o in entry.get("operators", []):
        channel = {"name": o["channel"]}
        if o.get("version"):
            v = str(o["version"]).lstrip("v")
            channel.update(minVersion=v, maxVersion=v)
        catalogs.setdefault(_by_digest(o["catalog"]), []).append({"name": o["name"], "channels": [channel]})
    mirror = {"operators": [{"catalog": c, "packages": p} for c, p in catalogs.items()]}
    if entry.get("additional_images"):
        mirror["additionalImages"] = [{"name": _by_digest(i)} for i in entry["additional_images"]]
    return {"apiVersion": "mirror.openshift.io/v2alpha1", "kind": "ImageSetConfiguration", "mirror": mirror}


def parse_mapping(text):
    """Source refs (repo@digest) from oc-mirror's dry-run mapping.txt."""
    refs = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            src = line.split("=", 1)[0]
            refs.append(src[len("docker://"):] if src.startswith("docker://") else src)
    return refs


def check_mapping(entry_id, images, index_refs):
    """Refuse a result that would be silently too small: an empty mapping, or an operator
    catalog that mapping.txt does not list under the same ref (its blobs would miss the 3x)."""
    if not images:
        raise RuntimeError(f"{entry_id}: oc-mirror's mapping.txt lists no images")
    missing = sorted(set(index_refs) - set(images))
    if missing:
        raise RuntimeError(f"{entry_id}: operator catalog not in mapping.txt by that exact ref: "
                           f"{', '.join(missing)} (mapping has {len(images)} images)")


def skopeo_raw(ref, authfile):
    return json.loads(run(["skopeo", "inspect", "--raw", "--authfile", authfile, f"docker://{ref}"]))


def ocp_drop_bytes(images, inspect_raw, seen_layers, index_refs):
    """Size of an oc-mirror drop: unique blobs over every platform, plus two more copies of the
    operator index's own blobs (oc-mirror's archive stores the index three times).
    Blobs already in seen_layers are not counted; what is counted is added to it."""
    counted = set()

    def blobs(ref):
        m = inspect_raw(ref)
        if "manifests" in m:  # manifest list: oc-mirror copies every platform
            total = 0
            for child in m["manifests"]:
                total += blobs(ref.split("@", 1)[0] + "@" + child["digest"])
            return total
        total = 0
        for b in [m.get("config")] + list(m.get("layers") or []):
            if b and b["digest"] not in seen_layers and b["digest"] not in counted:
                counted.add(b["digest"])
                total += b["size"]
        return total

    index_refs = {index_refs} if isinstance(index_refs, str) else set(index_refs or ())
    index_bytes = 0
    blob_bytes = 0
    for ref in sorted(images, key=lambda r: r not in index_refs):  # indexes first, so their blobs are their own
        n = blobs(ref)
        blob_bytes += n
        if ref in index_refs:
            index_bytes += n
    seen_layers.update(counted)
    return {"blob_bytes": blob_bytes, "index_bytes": index_bytes, "images": len(images),
            "drop_bytes": blob_bytes + 2 * index_bytes}


def measure_ocp(entry, seen_layers):
    res = {"id": entry["id"], "ecosystem": "ocp", "enabled": entry.get("enabled", True)}
    auth = os.environ.get("REGISTRY_AUTH_FILE")
    if res["enabled"] and auth and shutil.which("oc-mirror"):
        isc = ocp_isc(entry)
        with tempfile.TemporaryDirectory(prefix="oc-mirror-") as tmp:
            cfg = os.path.join(tmp, "isc.yaml")
            with open(cfg, "w", encoding="utf-8") as f:
                yaml.safe_dump(isc, f)
            # oc-mirror's built-in registry (Distribution) reads every REGISTRY_* variable as a config
            # override, so REGISTRY_AUTH_FILE makes it panic ("StorageDriver not registered").
            # The credential goes by --authfile instead; skopeo keeps the full environment.
            env = {k: v for k, v in os.environ.items() if not k.startswith("REGISTRY_")}
            run(["oc-mirror", "--v2", "-c", cfg, "--authfile", auth, "--cache-dir", os.path.join(tmp, "cache"),
                 "--dry-run", f"file://{tmp}/m2d"], env=env)
            mapping = os.path.join(tmp, "m2d", "working-dir", "dry-run", "mapping.txt")
            if not os.path.exists(mapping):
                raise RuntimeError(f"{entry['id']}: oc-mirror dry run wrote no mapping.txt (expected {mapping})")
            with open(mapping, encoding="utf-8") as f:
                images = parse_mapping(f.read())
        index_refs = {o["catalog"] for o in isc["mirror"]["operators"]}
        check_mapping(entry["id"], images, index_refs)
        r = ocp_drop_bytes(images, lambda ref: skopeo_raw(ref, auth), seen_layers, index_refs)
        res.update(bytes=r["drop_bytes"], method="oc-mirror --v2 --dry-run + skopeo inspect",
                   detail=(f"{r['images']} images; unique blobs {r['blob_bytes'] / GIB:.3f} GiB; operator index blobs "
                           f"{r['index_bytes'] / MIB:,.1f} MiB, stored 3 times in the archive"),
                   images=[{"ref": i.split("@", 1)[0], "digest": i.split("@", 1)[1]} for i in images])
        return res
    why = "disabled" if not res["enabled"] else "no pull secret or no oc-mirror here"
    res.update(bytes=int(entry["estimate_gib"] * GIB), method=f"estimate ({why})",
               detail=", ".join(o["name"] for o in entry.get("operators", [])) or f"release {entry.get('release')}")
    return res


# ---------------------------------------------------------------- report
def fmt(b):
    return f"{b / GIB:.2f} GiB" if b >= GIB else f"{b / MIB:,.1f} MiB"


def baseline_lines(results):
    """The report paragraph on what RPM closures are measured against."""
    recs = next((r["baseline"] for r in results if r.get("baseline")), None)
    if recs:
        names = " and ".join(f"`{b['image']}@{b['digest']}` ({b['package_count']} packages)" for b in recs)
        which = f"the baseline images {names}" if len(recs) > 1 else f"the baseline image {names}"
    else:
        which = "the baseline images (named in each RPM record once measured)"
    return [
        f"RPM closures are resolved against the rpm database of {which}, and the closure carried is the union of them.",
        "dnf lists what an image lacks or has too old. A package the image has at a new enough version",
        "is not counted, except the entry's own picks, which are always counted. A package it has at an",
        "older version is counted. Targets start from the older build and upgrade to the newer, so a bundle must carry both closures.",
        "A pin's dependencies float to the repo's newest build on the day the measure runs.",
    ]


LAST_RE = re.compile(r"^Last measured \(UTC\): (.*)$", re.M)


def read_last_measured(path):
    """{ecosystem: date} from the "Last measured" line of an earlier report, or {}."""
    try:
        with open(path, encoding="utf-8") as f:
            m = LAST_RE.search(f.read())
    except OSError:
        return {}
    if not m:
        return {}
    return {k: v for k, v in (x.strip().rsplit(" ", 1) for x in m.group(1).rstrip(".").split(",") if " " in x)}


def last_measured_line(last):
    return "Last measured (UTC): " + ", ".join(f"{k} {v}" for k, v in sorted(last.items())) + "."


def merge_rpm_records(old, new):
    """Old records with the new ones swapped in by id (in place), unknown ids appended.
    Records that are not in new stay as they are, so --rpm-only keeps the other ecosystems' values."""
    by_id = {r["id"]: r for r in new}
    merged = [by_id.pop(r["id"], r) for r in old]
    return merged + list(by_id.values())


def report_lines(cand, results, last_measured=None):
    active = [r for r in results if r["enabled"]]
    total = sum(r["bytes"] for r in active)
    measured = sum(r["bytes"] for r in active if not r["method"].startswith("estimate"))
    budget = cand["budget_gib"] * GIB
    copies = cand["copies_on_disk"]
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    L = [
        "# Content sizing",
        "",
        f"Generated {now} by `catalog/sizing/measure.py` from [candidates.yaml](sizing/candidates.yaml) (story P1-F1-S0).",
        "Sizes come from repository metadata, registry manifests and HTTP `HEAD`. The `ocp` rows come from",
        "an oc-mirror dry run and skopeo, which need a Red Hat pull secret.",
        "Non-RPM rows keep their last measured values when `--rpm-only` is used; this line says when each was measured.",
        *([last_measured_line(last_measured)] if last_measured else []),
        *baseline_lines(results),
        "Sizes are compressed (what crosses and what is stored).",
        "A raw file at a fixed address skips the sizing run, because `pin_raw.py` measures the real file (see [ADDING.md](ADDING.md)).",
        "",
        "## Summary",
        "",
        "| | Size |",
        "|---|---|",
        f"| Active set, one full drop | **{fmt(total)}** ({fmt(measured)} measured, {fmt(total - measured)} estimated) |",
        f"| Drop budget | {cand['budget_gib']} GiB: **{'within budget' if total <= budget else 'OVER BUDGET'}** |",
        f"| On disk across the lab (x{copies} copies) | about {fmt(total * copies)}, plus VM disks |",
        "",
        "## Entries",
        "",
        "| Entry | Ecosystem | Active | Size | Method | Detail |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        L.append(f"| `{r['id']}` | {r['ecosystem']} | {'yes' if r['enabled'] else '**off**'} | {fmt(r['bytes'])} | {r['method']} | {r['detail']} |")
    L += ["", "## Resolved RPM sets", "",
          "The exact builds each active RPM entry resolves to today (input for the catalog, P1-F1-S2).", ""]
    for r in results:
        if r["ecosystem"] == "rpm" and r.get("packages"):
            L += [f"### `{r['id']}`", "", "| Package | EVR | Arch | Repo | Size | Note |", "|---|---|---|---|---|---|"]
            for p in sorted(r["packages"], key=lambda p: (p["repo"], p["name"])):
                L.append(f"| {p['name']} | {p['evr']} | {p['arch']} | {p['repo']} | {fmt(p['size'])} | {p.get('role', '')} |")
            L.append("")
    L += ["## Images", "", "| Image | Digest (as published) | linux/amd64 digest | Layers | Size | New layers |", "|---|---|---|---|---|---|"]
    for r in results:
        for i in r.get("images", []) if r["ecosystem"] == "oci" else []:
            L.append(f"| `{i['ref']}` | `{i['digest'][:19]}…` | `{(i['amd64_digest'] or '')[:19]}…` | {i['layers']} | {fmt(i['bytes'])} | {fmt(i['new_bytes'])} |")
    L += ["", "## OpenShift images", "", "| Entry | Image | Digest |", "|---|---|---|"]
    for r in results:
        for i in r.get("images", []) if r["ecosystem"] == "ocp" else []:
            L.append(f"| `{r['id']}` | `{i['ref']}` | `{i['digest']}` |")
    L += ["", "## Re-running", "", "On the PXE VM, not acquire01: `catalog/sizing/run.sh` builds the acquire-tools image,",
          "copies the baseline image's rpm database, then runs this script. `run.sh --rpm-only` re-measures only the RPM entries.", ""]
    return L, total, budget


def write_report(cand, results, measured_ecosystems=None):
    """measured_ecosystems: the ecosystems this run measured (None means all of them)."""
    path = os.path.join(CATALOG, "SIZING.md")
    last = read_last_measured(path)
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for eco in (measured_ecosystems or {r["ecosystem"] for r in results}):
        last[eco] = today
    L, total, budget = report_lines(cand, results, last)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))
    return total, budget


def find_candidate(cand, cid):
    """(ecosystem, entry) for an id from candidates.yaml, looked up in rpm, oci, raw, then ocp. (None, None) if absent."""
    for eco in ("rpm", "oci", "raw", "ocp"):
        for e in cand.get(eco) or []:
            if e["id"] == cid:
                return eco, e
    return None, None


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    only = None
    if "--only" in args:
        i = args.index("--only")
        if i + 1 >= len(args) or args[i + 1].startswith("--"):
            print("--only needs a candidate id (an rpm, oci or raw entry)", file=sys.stderr)
            return 2
        only = args[i + 1]
        del args[i:i + 2]
    unknown = [a for a in args if a not in ("--print-baseline", "--rpm-only")]
    if unknown:
        print(f"unknown argument: {unknown[0]} (use --print-baseline, --rpm-only or --only <id>)", file=sys.stderr)
        return 2
    cand = yaml.safe_load(open(os.path.join(HERE, "candidates.yaml"), encoding="utf-8"))
    if "--print-baseline" in args:
        # First, so run.sh can read the refs with no root, no dnf and no network. One per line.
        print(chr(10).join(cand["baseline"]["images"]))
        return 0
    only_eco = None
    if only is not None:
        only_eco, only_entry = find_candidate(cand, only)
        if only_eco is None:
            print(f"--only {only}: not a candidate in candidates.yaml", file=sys.stderr)
            return 2
        if only_eco == "ocp":
            print(f"--only {only}: OCP entries are not measured one at a time yet (see #202)", file=sys.stderr)
            return 2
    # --only and --rpm-only both merge into the existing measured.json instead of rewriting it.
    merge = "--rpm-only" in args or only is not None
    rpm_candidates = cand.get("rpm") or []
    if only is not None:
        rpm_candidates = [only_entry] if only_eco == "rpm" else []
    needs_dnf = any("whole_repo_url" not in e for e in rpm_candidates)
    roots = os.environ.get("SIZING_BASELINE_ROOTS", "").split()
    if needs_dnf and not roots:
        print("SIZING_BASELINE_ROOTS is not set: an RPM measure needs the baseline images' rpm databases "
              "(run catalog/sizing/run.sh)", file=sys.stderr)
        return 2
    baselines = None
    if needs_dnf:
        images = os.environ.get("SIZING_BASELINE_IMAGES", "").split()
        if not images or len(images) != len(roots) or any("@" not in i for i in images):
            print("SIZING_BASELINE_IMAGES must hold one repo:tag@sha256:... per root in SIZING_BASELINE_ROOTS",
                  file=sys.stderr)
            return 2
        baselines = []
        for root, image in zip(roots, images):
            releasever = baseline_releasever(root)
            if not releasever:
                print(f"no almalinux-release version in the baseline rpm database at {root}", file=sys.stderr)
                return 2
            baselines.append({"root": root, "info": baseline_info(root, image), "releasever": releasever})
    if needs_dnf:
        run(["dnf", "-q", "makecache"])
    results, seen = [], set()
    for e in rpm_candidates:
        print("rpm", e["id"], flush=True)
        results.append(measure_rpm(e, baselines))
    if only_eco == "oci":
        print("oci", only, flush=True)
        # Layers shared with other images are counted in full here: a one-record measure can't see them.
        results.append(measure_oci(only_entry, seen))
    elif only_eco == "raw":
        print("raw", only, flush=True)
        results.append(measure_raw(only_entry))
    if merge:
        with open(os.path.join(HERE, "measured.json"), encoding="utf-8") as f:
            results = merge_rpm_records(json.load(f), results)
    else:
        for e in cand.get("oci", []):
            print("oci", e["id"], flush=True)
            results.append(measure_oci(e, seen))
        for e in cand.get("raw", []):
            print("raw", e["id"], flush=True)
            results.append(measure_raw(e))
        for e in cand.get("ocp", []):
            print("ocp", e["id"], flush=True)
            results.append(measure_ocp(e, seen))
    with open(os.path.join(HERE, "measured.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(results, f, indent=1)
    total, budget = write_report(cand, results, ({only_eco} if only is not None else {"rpm"}) if merge else None)
    print(f"active total {fmt(total)} / budget {fmt(budget)}")
    return 0 if total <= budget else 1


if __name__ == "__main__":
    sys.exit(main())
