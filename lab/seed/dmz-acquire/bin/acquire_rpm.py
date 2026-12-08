#!/usr/bin/env python3
"""Acquire the catalog's RPM subsets and check them against the pinned key (story P1-F2-S3).

For every `rpm` catalog entry (a repository, an exact list of NEVRAs, a pinned
GPG fingerprint and the URL of the key):

1. Pin the key. Fetch `verification.gpg_key_url` (https only) and check that
   the file holds exactly one primary key whose fingerprint is the pinned one
   (KEY_FINGERPRINT_MISMATCH). The key goes into a throwaway GnuPG home (to
   check repomd.xml.asc) and a throwaway rpmdb (to check packages); neither
   holds any other key, so nothing else can vouch for a file.
   An entry may also pin a separate repository-metadata key (`verification.metadata_gpg_fingerprint`
   and `metadata_gpg_key_url`, issue #58), for a vendor that signs repomd.xml with a key other than
   the package key. It gets the same check (METADATA_KEY_MISMATCH) and its own GnuPG home,
   `gnupg-meta`. It never goes into the rpmdb or the `gnupg` home, so it cannot vouch for a package.
2. Repository metadata. Fetch repodata/repomd.xml and its detached signature.
   Signed by the pinned key: `metadata_signature` is `pinned-key`. Signed by
   some other key (GitLab's repositories use an unpinned metadata key): `other-key`.
   No signature (404): `unsigned`. A bad signature, or a valid one from another
   primary key, fails the entry (METADATA_SIGNATURE_INVALID). repomd.xml says
   how big and what sha256 every other metadata file is.
   With a pinned metadata key, only that key is asked, and its signature must verify:
   `metadata_signature` is `pinned-metadata-key`. A signature by any other key, or none,
   fails the entry (METADATA_SIGNATURE_REQUIRED); it is never `other-key` or `unsigned`.
3. primary.xml. Fetch it (checked against repomd.xml: METADATA_DIGEST_MISMATCH),
   and index every package by NEVRA. Every pinned NEVRA must be there
   (PACKAGE_NOT_IN_REPO), with its sha256 and size.
4. Download the pinned NEVRAs, and only those, with one `dnf download`.
   dnf does not check signatures when it downloads, so what it fetched is
   untrusted until step 6. Anything extra in the download directory is
   UNEXPECTED_FILE; anything missing is FILE_MISSING.
5. Verify every package on its own (a failure fails only that package):
   - its sha256 and size equal primary.xml's. Measured on 2026-11-22, `rpm -K`
     does not cover the RPM signature header: flipping a byte inside its IMA
     file-signature tag (274) still prints `digests signatures OK`. The
     whole-file sha256 against the vendor's metadata is what makes the
     record's digest true;
   - its header NEVRA is the pinned one (NEVRA_MISMATCH);
   - `rpmkeys -K` says `digests signatures OK` against the throwaway rpmdb,
     and `rpmkeys -Kv` shows every check OK with a signature made by the
     pinned key or one of its subkeys (SIGNATURE_INVALID).
6. Carry the repository metadata as it is: repomd.xml; repomd.xml.asc when the
   pinned key (or the pinned metadata key) verified it; and every `updateinfo` and `modules` data file
   repomd.xml lists (checked against repomd.xml). The enclave's advisory
   checks read these.
7. Advisories. For each id in `source.advisories`: the repo's updateinfo must
   list it (UPDATEINFO_MISSING, ADVISORY_NOT_FOUND), the build it fixes must be
   among the pinned packages (ADVISORY_FIX_NOT_CARRIED), and so must an older
   build of the same name and arch (ADVISORY_PAIR_INCOMPLETE), so a system can
   be shown the update path. An advisory failure fails the run, but the
   packages still get their records.
8. Write one acquisition record per file (catalog/schema/acquisition-record.schema.json),
   validated against the schema when --schema is given, as
   `<product>--<file name>.json`. A package record has `nevra`; a metadata
   record has `metadata_type`. Packages are verified by gpg with the pinned key
   and fetched by dnf. Metadata files were fetched by this script, so their
   `tool` is {"name": "acquire_rpm.py", "version": "1"}; their verification is
   `gpg` (repomd.xml and its signature, when the pinned key or the pinned metadata key verified it),
   `repo-metadata` (updateinfo and modules, checked against repomd.xml) or
   `https` (when nothing the pinned key signed covers it). primary.xml gets a
   record too (`metadata_type` primary), checked the same way as updateinfo.

Whole-repo entries (`source.whole_repo: true`, no `packages` or `advisories`) take every package
primary.xml lists. The steps change like this:
- Step 2: repomd.xml must be signed by a pinned key, the package key or the metadata key. No
  `.asc`, or a key the catalog does not pin, fails the entry (METADATA_SIGNATURE_REQUIRED).
- Step 3: an empty primary.xml is METADATA_INVALID. Before any download, every package is checked:
  sha256 only (CHECKSUM_TYPE_UNSUPPORTED); a safe href, a file name of at most 120 characters,
  and no file name used twice (METADATA_INVALID); and a NEVRA the record schema accepts
  (NEVRA_UNSUPPORTED). One bad package fails the whole entry.
- Step 4: the ledger's `sent` map says which packages an earlier drop carried. Those are listed in
  `Outcome.skipped` and not fetched. The rest are fetched by this script, not dnf: the package's
  `location href`, four at a time, each streamed to disk, never more than primary.xml's size plus one byte.
  A failed fetch is tried up to three times, after 5 and then 20 seconds, then DOWNLOAD_FAILED.
  HTTP 404 counts, since a mirror in the middle of a sync can miss a file for a while.
  So does a file shorter than primary.xml says.
  A file of the right size, or longer, is never tried again: step 5 judges it by its hash.
- Step 5 is the same code as for a subset entry. A failed package does not stop the rest; the run
  exits 1 at the end. A package record's `tool` is acquire_rpm.py, as for the metadata files.
- Steps 6 and 8a run every time, even when every package was sent before: the metadata and the key
  evidence travel with each snapshot.

Any failure is a coded ERROR line and the run exits 1. With --drop <dir>, each
verified file moves to <dir>/content/rpm/<product>/packages/ (packages) or
.../repodata/ (every metadata file, under the vendor's name), its record gets
that `drop_path`, and the record is also written to <dir>/records/rpm/. A file
whose record fails validation stays where it is and is discarded with the rest.
Without --drop the downloaded files are discarded after verification (--keep
keeps them) and the records are what the job keeps. --drop and --keep conflict.

With --drop, an entry that brings at least one new package also brings the vendor's public key as
evidence (issue #57): the exact bytes fetched and checked against the pinned fingerprint, at
evidence/rpm/<product>/gpg-key.asc, with its own record `<product>--gpg-key.json` in <dir>/records/rpm/
and in --records. Vetting inside the enclave imports it only when its primary fingerprint is the pin.
An entry with nothing new to send adds no key. A pinned metadata key is carried the same way, at
evidence/rpm/<product>/gpg-metadata-key.asc, with its own record `<product>--gpg-metadata-key.json`.

    acquire_rpm.py --catalog <catalog>/entries --catalog-commit <sha> \
        --records records/rpm --work /tmp/rpm [--schema <schema>] [--only <id>] [--keep | --drop <dir>]

Runs on the distro's Python 3.12 in the acquire-tools image (AlmaLinux 10).
Zstandard metadata (EPEL's updateinfo) needs python3.14's compression.zstd or
the python3-zstandard package. EVR comparison uses python3-rpm when it is
there, and a built-in rpmvercmp when it is not.
"""
import argparse
import concurrent.futures
import contextlib
import datetime
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

import yaml

import digests
import evidence
import ledger

ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$")   # as catalog-entry.schema.json; ids name paths
NEVRA_RE = re.compile(r"^(?P<name>[A-Za-z0-9_.+-]+)-(?:(?P<epoch>[0-9]+):)?(?P<ver>[A-Za-z0-9_.+~^]+)"
                      r"-(?P<rel>[A-Za-z0-9_.+~^]+)\.(?P<arch>[A-Za-z0-9_]+)$")
FPR_RE = re.compile(r"^([0-9A-F]{40}|[0-9A-F]{64})$")
FILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~^-]*$")   # a basename taken from repository metadata
NS_REPO = "{http://linux.duke.edu/metadata/repo}"
NS_COMMON = "{http://linux.duke.edu/metadata/common}"
FIX_ARCHES = {"x86_64", "noarch"}
MAX_KEY_BYTES = 1 << 20
MAX_REPOMD_BYTES = 4 << 20
MAX_META_FILE_BYTES = 1 << 30   # a metadata file bigger than this (compressed) is refused
FETCH_WORKERS = 4               # package downloads at a time, for a whole-repo entry
FETCH_TRIES = 3                 # tries for one package: the first, and two retries
FETCH_WAITS = (5, 20)           # seconds to wait before the second and the third try
MAX_FILE_NAME = 120             # the longest package file name a whole-repo entry accepts
# A copy of the `nevra` pattern in catalog/schema/acquisition-record.schema.json. A package whose
# NEVRA does not match would get a record that fails validation, so it is refused before any download.
# A test checks that this stays equal to the schema's.
RECORD_NEVRA_RE = re.compile(r"^[A-Za-z0-9_.+-]+-([0-9]+:)?[A-Za-z0-9_.+~^]+-[A-Za-z0-9_.+~^]+\.(x86_64|noarch|aarch64|src)$")
SCHEMA_VERSION = 1
SELF_TOOL = {"name": "acquire_rpm.py", "version": "1"}   # records of files this script fetched itself
USE_RPM = True   # use python3-rpm's labelCompare when it is installed; the tests switch it off


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class NotFound(AcquireError):
    """HTTP 404."""

    def __init__(self, message):
        super().__init__("FETCH_FAILED", message)


def key_ids(fpr):
    """(long16, short8) key IDs of a fingerprint, lower case. A v4 key (40 hex) takes them from
    the tail. A v6 key (64 hex) takes them from the head: the long ID is the first 16 hex."""
    f = fpr.lower()
    if len(f) == 64:
        return f[:16], f[8:16]
    return f[-16:], f[-8:]


def sha256_bytes(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- NEVRA and versions

def parse_nevra(text):
    """(name, epoch int, version, release, arch) from name-[epoch:]version-release.arch,
    split from the right: arch after the last dot, release after the last dash, version
    after the dash before that. A missing epoch is 0."""
    m = NEVRA_RE.match(text or "")
    if not m:
        raise AcquireError("BAD_ENTRY", f"{text!r} is not name-[epoch:]version-release.arch")
    return m.group("name"), int(m.group("epoch") or 0), m.group("ver"), m.group("rel"), m.group("arch")


def nevra_text(key):
    name, epoch, ver, rel, arch = key
    return f"{name}-{epoch}:{ver}-{rel}.{arch}" if epoch else f"{name}-{ver}-{rel}.{arch}"


_ALNUM = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_DIGITS = set("0123456789")


def rpmvercmp(a, b):
    """rpm's version comparison (rpmvercmp in rpmio/rpmvercmp.c, rpm 4.19) for ASCII strings."""
    if a == b:
        return 0
    i = j = 0
    la, lb = len(a), len(b)
    while i < la or j < lb:
        while i < la and a[i] not in _ALNUM and a[i] not in "~^":
            i += 1
        while j < lb and b[j] not in _ALNUM and b[j] not in "~^":
            j += 1
        ta, tb = i < la and a[i] == "~", j < lb and b[j] == "~"
        if ta or tb:
            if not ta:
                return 1
            if not tb:
                return -1
            i += 1
            j += 1
            continue
        ca, cb = i < la and a[i] == "^", j < lb and b[j] == "^"
        if ca or cb:
            if i >= la:
                return -1
            if j >= lb:
                return 1
            if not ca:
                return 1
            if not cb:
                return -1
            i += 1
            j += 1
            continue
        if not (i < la and j < lb):
            break
        si, sj = i, j
        if a[i] in _DIGITS:
            isnum = True
            while si < la and a[si] in _DIGITS:
                si += 1
            while sj < lb and b[sj] in _DIGITS:
                sj += 1
        else:
            isnum = False
            while si < la and a[si] in _ALNUM and a[si] not in _DIGITS:
                si += 1
            while sj < lb and b[sj] in _ALNUM and b[sj] not in _DIGITS:
                sj += 1
        if sj == j:
            return 1 if isnum else -1
        sa, sb = a[i:si], b[j:sj]
        if isnum:
            sa, sb = sa.lstrip("0"), sb.lstrip("0")
            if len(sa) != len(sb):
                return 1 if len(sa) > len(sb) else -1
        if sa != sb:
            return 1 if sa > sb else -1
        i, j = si, sj
    if i >= la and j >= lb:
        return 0
    return 1 if i < la else -1


def compare_evr(a, b):
    """-1, 0, 1 for two (epoch int, version, release) tuples: python3-rpm's labelCompare when
    installed, else rpmvercmp."""
    if USE_RPM:
        try:
            import rpm
        except ImportError:
            rpm = None
        if rpm is not None:
            return rpm.labelCompare((str(a[0]), a[1], a[2]), (str(b[0]), b[1], b[2]))
    if a[0] != b[0]:
        return 1 if a[0] > b[0] else -1
    return rpmvercmp(a[1], b[1]) or rpmvercmp(a[2], b[2])


# ---------------------------------------------------------------- pure verification

def parse_key_listing(listing, pinned):
    """`gpg --show-keys --with-colons` output -> key IDs (16 lower hex) of the primary key
    and its subkeys. The file must hold exactly one primary key, with the pinned fingerprint."""
    rows = [line.split(":") for line in listing.splitlines()]
    pubs = [r for r in rows if r and r[0] == "pub"]
    if len(pubs) != 1:
        raise AcquireError("KEY_FINGERPRINT_MISMATCH", f"the key file holds {len(pubs)} primary keys, want exactly 1")
    primary, subs, current = None, [], None
    for r in rows:
        if r and r[0] in ("pub", "sub"):
            current = r[0]
        elif r and r[0] == "fpr" and len(r) > 9:
            if current == "pub" and primary is None:
                primary = r[9].upper()
            elif current == "sub":
                subs.append(r[9].upper())
    if primary != pinned:
        raise AcquireError("KEY_FINGERPRINT_MISMATCH", f"the key file's primary key is {primary}, the pin is {pinned}")
    return [key_ids(f)[0] for f in [primary] + subs]


def check_metadata_signature(status, pinned):
    """gpg --status-fd output for repomd.xml.asc, checked with only the pinned key present
    -> ("pinned-key" | "other-key", key ID of the signing key or None)."""
    valid, other, bad = [], False, []
    for line in status.splitlines():
        f = line.split()
        if len(f) < 2 or f[0] != "[GNUPG:]":
            continue
        if f[1] == "VALIDSIG":
            valid.append(f)
        elif f[1] in ("ERRSIG", "NO_PUBKEY"):
            other = True
        elif f[1] in ("BADSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG"):
            bad.append(f[1])
    if bad:
        raise AcquireError("METADATA_SIGNATURE_INVALID", f"repomd.xml.asc: gpg reports {', '.join(bad)}")
    for f in valid:
        if f[-1].upper() != pinned:
            raise AcquireError("METADATA_SIGNATURE_INVALID",
                               f"repomd.xml.asc is valid but its primary key is {f[-1].upper()}, not the pin {pinned}")
    if valid:
        return "pinned-key", key_ids(valid[0][2])[0]
    if other:
        return "other-key", None
    raise AcquireError("METADATA_SIGNATURE_INVALID", "repomd.xml.asc: gpg reports no signature at all")


def check_k_output(rc, stdout, stderr):
    """rpmkeys -K: exactly `digests signatures OK` ("digests OK" is an unsigned package,
    NOKEY a key we don't hold, NOT OK a bad one)."""
    lines = [l for l in stdout.strip().splitlines() if l.strip()]
    if rc != 0 or not lines or not lines[-1].endswith(": digests signatures OK"):
        tail = (lines[-1] if lines else "") + (" | " + stderr.strip().splitlines()[-1] if stderr.strip() else "")
        raise AcquireError("SIGNATURE_INVALID", f"rpmkeys -K exited {rc}: {tail.strip() or 'no output'}")


def check_kv_output(rc, stdout, long_ids):
    """rpmkeys -Kv: every check line OK, and a signature made by the pinned key (8 hex key IDs)
    -> that key ID."""
    if rc != 0:
        raise AcquireError("SIGNATURE_INVALID", f"rpmkeys -Kv exited {rc}")
    short = {k[8:16] for k in long_ids}   # the short ID is digits 9 to 16 of the long ID: the last 8 for v4, and fpr[8:16] for v6
    seen = []
    for line in stdout.splitlines():
        if not line[:1].isspace() or not line.strip():
            continue
        if not line.rstrip().endswith(": OK"):
            raise AcquireError("SIGNATURE_INVALID", f"rpmkeys -Kv: {line.strip()}")
        m = re.search(r"Signature, key ID ([0-9a-f]{8}): OK$", line.rstrip())
        if m:
            seen.append(m.group(1))
    for k in seen:
        if k in short:
            return k
    raise AcquireError("SIGNATURE_INVALID", f"no signature by the pinned key (key IDs seen: {seen or 'none'})")


def safe_href(href):
    if (not href or href.startswith("/") or "://" in href or "\\" in href
            or any(p in ("", ".", "..") for p in href.split("/"))
            or not FILE_NAME_RE.match(href.rsplit("/", 1)[-1])):
        raise AcquireError("METADATA_INVALID", f"unusable location href {href!r} in repository metadata")
    return href


def parse_repomd(raw):
    """-> {"revision": str, "data": {type: {href, checksum_type, checksum, size}}}"""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise AcquireError("METADATA_INVALID", f"repomd.xml is not XML: {e}") from e
    rev = root.findtext(NS_REPO + "revision")
    data = {}
    for d in root.findall(NS_REPO + "data"):
        loc, ck, size = d.find(NS_REPO + "location"), d.find(NS_REPO + "checksum"), d.findtext(NS_REPO + "size")
        if loc is None or ck is None or not (size or "").isdigit():
            raise AcquireError("METADATA_INVALID", f"repomd.xml: data type {d.get('type')!r} lacks location, checksum or size")
        data[d.get("type")] = {"href": loc.get("href"), "checksum_type": ck.get("type"),
                               "checksum": (ck.text or "").strip().lower(), "size": int(size)}
    return {"revision": (rev or "unknown").strip(), "data": data}


def check_metadata_file(info, what, got_sha, got_size):
    if info["checksum_type"] != "sha256":
        raise AcquireError("CHECKSUM_TYPE_UNSUPPORTED", f"{what}: repomd.xml uses {info['checksum_type']}, only sha256 is checked")
    if got_sha != "sha256:" + info["checksum"] or got_size != info["size"]:
        raise AcquireError("METADATA_DIGEST_MISMATCH",
                           f"{what}: fetched {got_sha} ({got_size} bytes), repomd.xml says sha256:{info['checksum']} ({info['size']} bytes)")


@contextlib.contextmanager
def open_metadata(path):
    """The decompressed bytes of a repodata file, by its extension."""
    if path.endswith(".zst"):
        try:
            from compression import zstd   # Python 3.14+
        except ImportError:
            zstd = None
        if zstd is not None:
            with zstd.open(path, "rb") as f:
                yield f
            return
        try:
            import zstandard
        except ImportError as e:
            raise AcquireError("DECOMPRESS_UNSUPPORTED", f"{os.path.basename(path)} is zstd; neither compression.zstd nor python3-zstandard is available") from e
        with open(path, "rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as f:
            yield f
        return
    if path.endswith(".gz"):
        import gzip as mod
    elif path.endswith(".xz"):
        import lzma as mod
    elif path.endswith(".bz2"):
        import bz2 as mod
    else:
        mod = None
    with (mod.open(path, "rb") if mod else open(path, "rb")) as f:
        yield f


def parse_primary(path):
    """primary.xml(.gz/.zst/...) -> {(name, epoch, ver, rel, arch): {"href", "sha256", "size"}}"""
    out = {}
    try:
        with open_metadata(path) as f:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag != NS_COMMON + "package":
                    continue
                if el.get("type") == "rpm":
                    v, ck, loc, sz = (el.find(NS_COMMON + "version"), el.find(NS_COMMON + "checksum"),
                                      el.find(NS_COMMON + "location"), el.find(NS_COMMON + "size"))
                    if None in (v, ck, loc, sz):
                        raise AcquireError("METADATA_INVALID", f"primary.xml: package {el.findtext(NS_COMMON + 'name')} is incomplete")
                    key = (el.findtext(NS_COMMON + "name"), int(v.get("epoch") or 0), v.get("ver"), v.get("rel"),
                           el.findtext(NS_COMMON + "arch"))
                    out[key] = {"href": loc.get("href"), "checksum_type": ck.get("type"),
                                "sha256": (ck.text or "").strip().lower(), "size": int(sz.get("package"))}
                el.clear()
    except (ET.ParseError, OSError, EOFError, ValueError) as e:
        raise AcquireError("METADATA_INVALID", f"primary.xml cannot be read: {type(e).__name__}: {e}") from e
    return out


def parse_updateinfo(path, wanted):
    """updateinfo.xml(.gz/.zst/...) -> {advisory id: [(name, epoch, ver, rel, arch)]} for the wanted ids."""
    out = {}
    try:
        with open_metadata(path) as f:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag != "update":
                    continue
                uid = (el.findtext("id") or "").strip()
                if uid in wanted:
                    out.setdefault(uid, []).extend(
                        (p.get("name"), int(p.get("epoch") or 0), p.get("version"), p.get("release"), p.get("arch"))
                        for p in el.iter("package"))
                el.clear()
    except (ET.ParseError, OSError, EOFError, ValueError) as e:
        raise AcquireError("METADATA_INVALID", f"updateinfo cannot be read: {type(e).__name__}: {e}") from e
    return out


def check_advisory(adv, updates, pins):
    """pins: {nevra key: pin text}. Returns ["<fixed nevra>, before <nevra>", ...]; raises when
    the advisory isn't listed, its fix isn't carried, or a fix has no older build beside it."""
    if adv not in updates:
        raise AcquireError("ADVISORY_NOT_FOUND", f"{adv} is not in the repository's updateinfo")
    fixed = sorted({k for k in updates[adv] if k[4] in FIX_ARCHES and k in pins})
    if not fixed:
        raise AcquireError("ADVISORY_FIX_NOT_CARRIED", f"none of {adv}'s packages (x86_64, noarch) is among the pinned packages")
    pairs, missing = [], []
    for k in fixed:
        older = [p for p in pins if p[0] == k[0] and p[4] == k[4] and compare_evr(p[1:4], k[1:4]) < 0]
        if not older:
            missing.append(pins[k])
            continue
        best = older[0]
        for p in older[1:]:
            if compare_evr(p[1:4], best[1:4]) > 0:
                best = p
        pairs.append(f"fixed {pins[k]}, before {pins[best]}")
    if missing:
        raise AcquireError("ADVISORY_PAIR_INCOMPLETE", f"{adv}: no older build of the same name and arch is pinned beside {', '.join(missing)}")
    return pairs


# ---------------------------------------------------------------- the real tools

class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-https URL refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Tools:
    """The real tools. The unit tests replace this with a fake repository."""

    def _run(self, argv, code, check=True):
        try:
            r = subprocess.run(argv, capture_output=True)
        except FileNotFoundError as e:
            raise AcquireError(code, f"{argv[0]} is not installed") from e
        if check and r.returncode != 0:
            tail = r.stderr.decode("utf-8", "replace").strip().splitlines()[-5:]
            raise AcquireError(code, f"{argv[0]} exited {r.returncode}: {' | '.join(tail)}")
        return r

    @staticmethod
    def _open(url):
        if not url.startswith("https://"):
            raise AcquireError("FETCH_FAILED", f"{url}: only https:// is fetched")
        try:
            return urllib.request.build_opener(_HttpsRedirects).open(url, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(f"{url}: HTTP 404") from e
            raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        except (OSError, http.client.HTTPException) as e:
            raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e

    def fetch(self, url, max_bytes):
        with self._open(url) as r:
            try:
                data = r.read(max_bytes + 1)
            except OSError as e:
                raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        if len(data) > max_bytes:
            raise AcquireError("FETCH_FAILED", f"{url}: more than {max_bytes} bytes")
        return data

    def fetch_file(self, url, dest, max_bytes):
        """Stream url into dest, stopping one byte past max_bytes. -> (sha256 hex digest, bytes written)."""
        h, n = hashlib.sha256(), 0
        with self._open(url) as r, open(dest, "wb") as f:
            try:
                while n <= max_bytes:
                    chunk = r.read(min(1 << 20, max_bytes + 1 - n))
                    if not chunk:
                        break
                    h.update(chunk)
                    f.write(chunk)
                    n += len(chunk)
            except (OSError, http.client.HTTPException) as e:   # IncompleteRead is an HTTPException, not an OSError
                raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        return "sha256:" + h.hexdigest(), n

    def sleep(self, seconds):
        time.sleep(seconds)

    def rpm_version(self):
        out = self._run(["rpm", "--version"], "TOOL_MISSING").stdout.decode().strip()
        return out.split()[-1]

    def dnf_version(self):
        out = self._run(["dnf", "--version"], "TOOL_MISSING").stdout.decode().strip()
        return out.splitlines()[0].split()[0]

    def gpg_version(self):
        out = self._run(["gpg", "--version"], "TOOL_MISSING").stdout.decode().strip()
        return out.splitlines()[0].split()[-1]

    def show_keys(self, home, keyfile):
        return self._run(["gpg", "--homedir", home, "--batch", "--show-keys", "--with-colons", keyfile],
                         "KEY_FINGERPRINT_MISMATCH").stdout.decode("utf-8", "replace")

    def gpg_import(self, home, keyfile):
        self._run(["gpg", "--homedir", home, "--batch", "--import", keyfile], "KEY_FINGERPRINT_MISMATCH")

    def rpmkeys_import(self, dbpath, keyfile):
        self._run(["rpmkeys", "--dbpath", dbpath, "--import", keyfile], "KEY_FINGERPRINT_MISMATCH")

    def gpg_verify(self, home, sigfile, datafile):
        """gpg's status output; a bad signature is for the caller to judge, not an exception."""
        r = self._run(["gpg", "--homedir", home, "--batch", "--status-fd", "1", "--verify", sigfile, datafile],
                      "METADATA_SIGNATURE_INVALID", check=False)
        return r.stdout.decode("utf-8", "replace")

    def dnf_download(self, rid, repo_url, cachedir, destdir, nevras):
        # gpgcheck=0: `dnf download` never checks signatures anyway. Step 5 does, against only
        # the pinned key, so a package dnf's own configuration would trust is not trusted here.
        self._run(["dnf", "-q", f"--repofrompath={rid},{repo_url}", f"--repo={rid}",
                   f"--setopt={rid}.gpgcheck=0", f"--setopt=cachedir={cachedir}",
                   "--destdir", destdir, "download", *nevras], "DOWNLOAD_FAILED")

    def rpm_header_nevra(self, dbpath, path):
        """name|epoch|version|release|arch from the package header (%{EPOCHNUM} is 0 without an epoch)."""
        r = self._run(["rpm", "-qp", "--dbpath", dbpath, "--qf", r"%{NAME}|%{EPOCHNUM}|%{VERSION}|%{RELEASE}|%{ARCH}\n", path],
                      "NEVRA_MISMATCH")
        return r.stdout.decode("utf-8", "replace").strip()

    def rpmkeys_check(self, dbpath, path, verbose):
        """-> (exit code, stdout, stderr) of rpmkeys -K (or -Kv)."""
        r = self._run(["rpmkeys", "--dbpath", dbpath, "-Kv" if verbose else "-K", path], "SIGNATURE_INVALID", check=False)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


# ---------------------------------------------------------------- one repository

class Outcome:
    def __init__(self):
        self.records = []        # [(record file name, record, local path of the file it describes)]
        self.errors = []         # [(code, item, message)]
        self.advisories = []     # ["ADVISORY ..." lines]
        self.skipped = []        # whole-repo entry: [(nevra text, pin key, drop it was sent in)]
        self.file_failures = 0   # errors that cost a file its record
        self.advisory_failures = 0

    def fail_file(self, code, item, message):
        self.errors.append((code, item, message))
        self.file_failures += 1

    def fail_advisory(self, code, item, message):
        self.errors.append((code, item, message))
        self.advisory_failures += 1


def job_info(env):
    job = {}
    for key, field, conv in (("CI_PIPELINE_ID", "pipeline_id", int), ("CI_JOB_ID", "job_id", int),
                             ("CI_JOB_URL", "job_url", str), ("CI_RUNNER_DESCRIPTION", "runner", str)):
        if env.get(key):
            job[field] = conv(env[key])
    return job


def write_bytes(path, data):
    with open(path, "wb") as f:
        f.write(data)


def fetch_checked(tools, url, dest, info, what):
    """Fetch a repodata file and check it against repomd.xml."""
    if info["size"] > MAX_META_FILE_BYTES:
        raise AcquireError("METADATA_DIGEST_MISMATCH", f"{what}: repomd.xml says {info['size']} bytes, more than the {MAX_META_FILE_BYTES} allowed")
    got, size = tools.fetch_file(url, dest, info["size"])
    check_metadata_file(info, what, got, size)
    return got, size


def check_whole_repo_index(index):
    """Checks on every package primary.xml lists, before any is downloaded (a whole-repo entry).
    A failure here fails the whole entry. The checksum must be sha256 (CHECKSUM_TYPE_UNSUPPORTED).
    The href must be safe, the file name at most MAX_FILE_NAME characters, and no two packages may
    share a file name, since they share one folder (METADATA_INVALID). The NEVRA must be one the
    record schema accepts (NEVRA_UNSUPPORTED)."""
    names = {}
    for k, want in index.items():
        text = nevra_text(k)
        if None in k:
            raise AcquireError("METADATA_INVALID", f"primary.xml: a package is missing its name, version, release or arch ({text})")
        if want["checksum_type"] != "sha256":
            raise AcquireError("CHECKSUM_TYPE_UNSUPPORTED", f"{text}: primary.xml gives a {want['checksum_type']} checksum, only sha256 is checked")
        name = os.path.basename(safe_href(want["href"]))
        if len(name) > MAX_FILE_NAME:
            raise AcquireError("METADATA_INVALID", f"{text}: the file name {name[:40]}... is {len(name)} characters, the limit is {MAX_FILE_NAME}")
        if name in names:
            raise AcquireError("METADATA_INVALID", f"{names[name]} and {text} share the file name {name}")
        if not RECORD_NEVRA_RE.match(text):
            raise AcquireError("NEVRA_UNSUPPORTED", f"{text}: a package record cannot name this NEVRA (the schema takes x86_64, noarch, aarch64 and src)")
        names[name] = text


def fetch_one(tools, url, dest, size):
    """One package into dest, with up to FETCH_TRIES tries. -> None, or the AcquireError that ended it.
    Any FETCH_FAILED is tried again after FETCH_WAITS. A 404 counts: a mirror in the middle of a sync
    can miss a file for a while. So does a file shorter than primary.xml says. A file of the right
    size, or longer, goes on to the checks and is never tried again: its hash decides."""
    err = None
    for attempt in range(FETCH_TRIES):
        if attempt:
            tools.sleep(FETCH_WAITS[attempt - 1])
        try:
            _, got = tools.fetch_file(url, dest, size)
        except AcquireError as e:
            if e.code != "FETCH_FAILED":
                err = AcquireError("DOWNLOAD_FAILED", str(e))
                break
            err = AcquireError("DOWNLOAD_FAILED", f"{e} (try {attempt + 1} of {FETCH_TRIES})")
            continue
        except Exception as e:   # a full disk, say: trying again will not help
            err = AcquireError("DOWNLOAD_FAILED", f"{url}: {type(e).__name__}: {e}")
            break
        if got >= size:
            return None
        err = AcquireError("DOWNLOAD_FAILED", f"{url}: {got} bytes arrived, primary.xml says {size} (try {attempt + 1} of {FETCH_TRIES})")
    with contextlib.suppress(OSError):   # no half-written file stays behind
        os.remove(dest)
    return err


def fetch_packages(tools, repo_url, todo, index, dest_dir):
    """Download the packages of `todo` ({nevra key: text}) from repo_url + each package's location href,
    FETCH_WORKERS at a time, each streamed to dest_dir under its file name. -> {nevra key: AcquireError}
    for the packages that could not be fetched. The worker threads share nothing but `tools`; the
    result is gathered here, in the calling thread."""
    def one(k):
        want = index[k]
        return k, fetch_one(tools, repo_url + want["href"], os.path.join(dest_dir, os.path.basename(want["href"])), want["size"])

    with concurrent.futures.ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        return {k: err for k, err in pool.map(one, list(todo)) if err is not None}


def check_package(tools, rpmdb, long_ids, path, k, t, want):
    """Step 5 for one downloaded package: the file's sha256 and size against primary.xml, its header
    NEVRA against the pin, and rpm's signature checks against the pinned key only. Shared by the subset
    and the whole-repo paths. -> (sha256 digest, size, key ID)."""
    name = os.path.basename(path)
    digest, size = sha256_file(path), os.path.getsize(path)
    if digest != "sha256:" + want["sha256"]:
        raise AcquireError("DIGEST_MISMATCH", f"{name} hashes to {digest}, primary.xml says sha256:{want['sha256']}")
    if size != want["size"]:
        raise AcquireError("SIZE_MISMATCH", f"{name} is {size} bytes, primary.xml says {want['size']}")
    header = tools.rpm_header_nevra(rpmdb, path)
    if header != f"{k[0]}|{k[1]}|{k[2]}|{k[3]}|{k[4]}":
        raise AcquireError("NEVRA_MISMATCH", f"{name}: the header says {header}, the pin is {t}")
    check_k_output(*tools.rpmkeys_check(rpmdb, path, False))
    rc, kv_out, _ = tools.rpmkeys_check(rpmdb, path, True)
    return digest, size, check_kv_output(rc, kv_out, long_ids)


def acquire_repo(tools, entry, work, catalog_commit, env=None, skip=frozenset(), sent=None):
    """Steps 1-7 for one repository entry. Returns an Outcome with its records. Raises
    AcquireError for a failure that stops the whole entry. A pin whose text is in `skip` was
    sent already: it is checked against the metadata and the advisories, but not downloaded.

    A whole-repo entry (`source.whole_repo`) pins no package by name: every package primary.xml lists
    is acquired. `sent` is the ledger's {pin key: drop}; a package whose key is in it goes to
    `Outcome.skipped` and is not fetched. `skip` is not used for it. The repository metadata must be
    signed by a pinned key (METADATA_SIGNATURE_REQUIRED otherwise). The packages are fetched by this
    script, not dnf, so their records name acquire_rpm.py as the tool. The key evidence comes
    with every run."""
    env = os.environ if env is None else env
    sent = sent or {}
    pid, src, ver = entry["id"], entry.get("source") or {}, entry.get("verification") or {}
    whole = ledger.is_whole_repo(entry)
    repo_url = src.get("repo_url") or ""
    if not (repo_url.startswith("https://") and repo_url.endswith("/")):
        raise AcquireError("BAD_ENTRY", f"repo_url {repo_url!r} is not an https:// URL ending in /")
    if whole:   # the catalog schema forbids this too; the second guard is here
        if src.get("packages") or src.get("advisories"):
            raise AcquireError("BAD_ENTRY", "a whole_repo entry lists no packages or advisories")
        pins = {}   # the packages are known once primary.xml is read
    else:
        pin_texts = list(dict.fromkeys(src.get("packages") or []))
        pins = {parse_nevra(t): t for t in pin_texts}
        if not pins:
            raise AcquireError("BAD_ENTRY", "the entry lists no packages")
    fpr = str(ver.get("gpg_fingerprint") or "").upper()
    key_url = ver.get("gpg_key_url")
    if ver.get("method") != "gpg" or not FPR_RE.match(fpr) or not key_url:
        raise AcquireError("METHOD_NOT_SUPPORTED", "an rpm entry needs verification method gpg with gpg_fingerprint and gpg_key_url")
    meta_fpr = str(ver.get("metadata_gpg_fingerprint") or "").upper()   # #58: a separate key for repomd.xml.asc
    meta_url = ver.get("metadata_gpg_key_url")
    if (meta_fpr or meta_url) and not (FPR_RE.match(meta_fpr) and meta_url):
        raise AcquireError("BAD_ENTRY", "metadata_gpg_fingerprint (40 or 64 upper hex) and metadata_gpg_key_url go together")
    advisories = list(dict.fromkeys(src.get("advisories") or []))

    root = os.path.join(work, pid)
    home, rpmdb, meta, dl = (os.path.join(root, d) for d in ("gnupg", "rpmdb", "meta", "packages"))
    meta_home = os.path.join(root, "gnupg-meta")
    for d in (home, rpmdb, meta, dl) + ((meta_home,) if meta_fpr else ()):
        os.makedirs(d, mode=0o700, exist_ok=True)
    out = Outcome()

    # 1. the pinned key
    keyfile = os.path.join(root, "pinned-key.asc")
    write_bytes(keyfile, tools.fetch(key_url, MAX_KEY_BYTES))
    long_ids = parse_key_listing(tools.show_keys(home, keyfile), fpr)
    tools.gpg_import(home, keyfile)
    tools.rpmkeys_import(rpmdb, keyfile)
    # the metadata key, when pinned, goes into its own GnuPG home and nowhere else: it signs
    # repomd.xml, not packages, so it must never be able to vouch for a package
    meta_keyfile = os.path.join(root, "pinned-metadata-key.asc")
    if meta_fpr:
        write_bytes(meta_keyfile, tools.fetch(meta_url, MAX_KEY_BYTES))
        try:
            parse_key_listing(tools.show_keys(meta_home, meta_keyfile), meta_fpr)
            tools.gpg_import(meta_home, meta_keyfile)
        except AcquireError as e:
            if e.code != "KEY_FINGERPRINT_MISMATCH":
                raise
            raise AcquireError("METADATA_KEY_MISMATCH", f"metadata key: {e}") from e

    # 2. repository metadata and its signature
    repomd_path = os.path.join(meta, "repomd.xml")
    asc_path = repomd_path + ".asc"
    repomd = tools.fetch(repo_url + "repodata/repomd.xml", MAX_REPOMD_BYTES)
    write_bytes(repomd_path, repomd)
    try:
        asc = tools.fetch(repo_url + "repodata/repomd.xml.asc", MAX_KEY_BYTES)
    except NotFound:
        asc = None
    signature, sig_key_id = "unsigned", None
    if meta_fpr:
        # A pinned metadata key must verify. Only gnupg-meta is asked, and only for the metadata
        # pin: a signature by another key, or none, is a failure, never other-key or unsigned.
        if asc is None:
            raise AcquireError("METADATA_SIGNATURE_REQUIRED", "the catalog pins a metadata key, but the repository publishes no repomd.xml.asc")
        write_bytes(asc_path, asc)
        signature, sig_key_id = check_metadata_signature(tools.gpg_verify(meta_home, asc_path, repomd_path), meta_fpr)
        if signature != "pinned-key":
            raise AcquireError("METADATA_SIGNATURE_REQUIRED",
                               f"the catalog pins metadata key {meta_fpr}, but repomd.xml.asc is signed by another key")
        signature = "pinned-metadata-key"
    elif asc is not None:
        write_bytes(asc_path, asc)
        signature, sig_key_id = check_metadata_signature(tools.gpg_verify(home, asc_path, repomd_path), fpr)
    verified = signature in ("pinned-key", "pinned-metadata-key")
    if whole and not verified:   # a snapshot of a whole repo is only as good as the signature on its metadata
        raise AcquireError("METADATA_SIGNATURE_REQUIRED",
                           "a whole_repo entry needs repomd.xml signed by a pinned key "
                           + ("(it is signed by a key the catalog does not pin)" if signature == "other-key"
                              else "(the repository publishes no repomd.xml.asc)"))
    sign_url, sign_fpr = (meta_url, meta_fpr) if meta_fpr else (key_url, fpr)   # the key that signed repomd.xml
    parsed = parse_repomd(repomd)
    repomd_digest = sha256_bytes(repomd)
    repo_meta = {"revision": parsed["revision"], "repomd_sha256": repomd_digest, "signature": signature}
    if verified:
        checked_against = (f"repodata/repomd.xml revision {parsed['revision']}, signed with the pinned "
                           + ("metadata key" if meta_fpr else "key"))
    else:
        checked_against = (f"repodata/repomd.xml revision {parsed['revision']}, which the pinned key did not sign "
                           f"(signature: {signature}); fetched over https only")

    # 3. primary.xml
    info = parsed["data"].get("primary")
    if not info:
        raise AcquireError("METADATA_INVALID", "repomd.xml lists no primary data")
    primary_path = os.path.join(meta, os.path.basename(safe_href(info["href"])))
    primary_digest, primary_size = fetch_checked(tools, repo_url + info["href"], primary_path, info, "primary")
    index = parse_primary(primary_path)
    if whole:
        if not index:
            raise AcquireError("METADATA_INVALID", "primary.xml lists no packages")
        check_whole_repo_index(index)
        pins = {k: nevra_text(k) for k in index}
    else:
        absent = [t for k, t in pins.items() if k not in index]
        if absent:
            raise AcquireError("PACKAGE_NOT_IN_REPO", f"not in primary.xml: {', '.join(absent)}")
        for k, t in pins.items():
            if index[k]["checksum_type"] != "sha256":
                raise AcquireError("CHECKSUM_TYPE_UNSUPPORTED", f"{t}: primary.xml gives a {index[k]['checksum_type']} checksum, only sha256 is checked")
            safe_href(index[k]["href"])

    # 4. download, only what was not sent before
    present = None   # the subset path: what dnf left in the folder
    if whole:
        todo = {}
        for k, t in pins.items():
            key = ledger.repo_pin_key(pid, t)
            if key in sent:
                out.skipped.append((t, key, sent[key]))
            else:
                todo[k] = t
        failed = fetch_packages(tools, repo_url, todo, index, dl)
        for k, e in failed.items():
            out.fail_file("DOWNLOAD_FAILED", todo[k], str(e))
        fetched = {k: t for k, t in todo.items() if k not in failed}
    else:
        todo = {k: t for k, t in pins.items() if t not in skip}
        expected = {os.path.basename(index[k]["href"]): k for k in todo}
        try:
            if todo:
                tools.dnf_download("acq-" + pid.replace(".", "-"), repo_url, os.path.join(root, "dnfcache"), dl, list(todo.values()))
        except AcquireError as e:
            if e.code != "DOWNLOAD_FAILED":
                raise
            for t in todo.values():
                out.fail_file("DOWNLOAD_FAILED", t, str(e))
            return out
        present = set(os.listdir(dl))
        for name in sorted(present - set(expected)):
            out.fail_file("UNEXPECTED_FILE", name, "dnf download left a file that no pinned package names")
        fetched = todo

    # 5. each package on its own
    job = job_info(env)
    rpm_version = tools.rpm_version()
    package_tool = SELF_TOOL if whole else {"name": "dnf", "version": tools.dnf_version()}
    for k, t in fetched.items():
        name = os.path.basename(index[k]["href"])
        try:
            if present is not None and name not in present:
                raise AcquireError("FILE_MISSING", f"dnf download did not leave {name}")
            path, want = os.path.join(dl, name), index[k]
            digest, size, key_id = check_package(tools, rpmdb, long_ids, path, k, t, want)
            record = {
                "schema_version": SCHEMA_VERSION, "product_id": pid, "ecosystem": "rpm",
                "source_url": repo_url + want["href"], "nevra": t, "acquired_at": utc_now(),
                "digest": digest, "size_bytes": size,
                "verification": {"method": "gpg", "result": "verified", "tool": {"name": "rpm", "version": rpm_version},
                                 "key_url": key_url, "key_fingerprint": fpr, "key_id": key_id, "checked_against": checked_against},
                "repo_metadata": repo_meta,
                "tool": package_tool,
                "catalog_commit": catalog_commit,
            }
            if job:
                record["job"] = job
            out.records.append((name + ".json", record, path))
        except AcquireError as e:
            out.fail_file(e.code, t, str(e))
        except Exception as e:
            out.fail_file("INTERNAL", t, f"{type(e).__name__}: {e}")

    # 6. repository metadata, carried as it is
    def meta_record(metadata_type, url, digest, size, verification):
        rec = {"schema_version": SCHEMA_VERSION, "product_id": pid, "ecosystem": "rpm", "source_url": url,
               "metadata_type": metadata_type, "acquired_at": utc_now(), "digest": digest, "size_bytes": size,
               "verification": verification, "repo_metadata": repo_meta, "tool": SELF_TOOL, "catalog_commit": catalog_commit}
        if job:
            rec["job"] = job
        return rec

    if verified:
        signed = {"method": "gpg", "result": "verified", "tool": {"name": "gpg", "version": tools.gpg_version()},
                  "key_url": sign_url, "key_fingerprint": sign_fpr, "key_id": sig_key_id,
                  "checked_against": "repodata/repomd.xml.asc", "signed_digest": repomd_digest}
        out.records.append(("repomd.xml.json", meta_record("repomd", repo_url + "repodata/repomd.xml", repomd_digest, len(repomd), signed),
                            repomd_path))
        out.records.append(("repomd.xml.asc.json", meta_record("repomd-signature", repo_url + "repodata/repomd.xml.asc",
                                                               sha256_bytes(asc), len(asc), signed), asc_path))
    else:
        why = ("repomd.xml.asc is signed by a key the catalog does not pin" if signature == "other-key"
               else "the repository publishes no repomd.xml.asc")
        out.records.append(("repomd.xml.json", meta_record(
            "repomd", repo_url + "repodata/repomd.xml", repomd_digest, len(repomd),
            {"method": "https", "result": "https-only", "checked_against": why}), repomd_path))
    from_repomd = {"method": "repo-metadata", "result": "verified" if verified else "https-only",
                   "checked_against": f"repodata/repomd.xml (sha256 {repomd_digest.split(':')[1]})"
                                      + ("" if verified else ", which the pinned key did not sign")}
    updateinfo_path = None
    # primary was fetched and checked against repomd.xml in step 3; it gets a record like the others
    out.records.append((os.path.basename(primary_path) + ".json",
                        meta_record("primary", repo_url + parsed["data"]["primary"]["href"], primary_digest, primary_size, from_repomd),
                        primary_path))
    for mtype in ("updateinfo", "modules"):
        info = parsed["data"].get(mtype)
        if not info:
            continue
        try:
            name = os.path.basename(safe_href(info["href"]))
            path = os.path.join(meta, name)
            digest, size = fetch_checked(tools, repo_url + info["href"], path, info, mtype)
            out.records.append((name + ".json", meta_record(mtype, repo_url + info["href"], digest, size, from_repomd), path))
            if mtype == "updateinfo":
                updateinfo_path = path
        except AcquireError as e:
            out.fail_file(e.code, mtype, str(e))
        except Exception as e:
            out.fail_file("INTERNAL", mtype, f"{type(e).__name__}: {e}")

    # 7. advisories
    if advisories:
        updates, trouble = {}, None
        if updateinfo_path:
            try:
                updates = parse_updateinfo(updateinfo_path, set(advisories))
            except AcquireError as e:
                trouble = str(e)
        else:
            trouble = ("the repository has no updateinfo" if "updateinfo" not in parsed["data"]
                       else "its updateinfo could not be verified")
        for adv in advisories:
            try:
                if trouble:
                    raise AcquireError("UPDATEINFO_MISSING", f"{adv}: {trouble}")
                out.advisories.extend(f"ADVISORY {adv} {pid}: {p}" for p in check_advisory(adv, updates, pins))
            except AcquireError as e:
                out.fail_advisory(e.code, adv, str(e))

    # 8a. the vendor's key, as evidence. Only a drop with a new package needs it: vetting checks the
    # packages' signatures against it, and an entry sent before gets no evidence-only drop.
    # A whole-repo entry carries it every run, so a snapshot's drop is checkable on its own.
    if whole or any("nevra" in rec for _, rec, _ in out.records):
        parent = {"ecosystem": "rpm", "product_id": pid, "catalog_commit": catalog_commit, "job": job}
        with open(keyfile, "rb") as f:
            key_bytes = f.read()   # the bytes the fingerprint was checked on, not a new armouring
        verification = {"method": "gpg", "result": "verified", "tool": {"name": "gpg", "version": tools.gpg_version()},
                        "key_url": key_url, "key_fingerprint": fpr}
        out.records.append(("gpg-key.json", evidence.evidence_record(
            parent, "gpg-key", pid, key_bytes, key_url, verification, SELF_TOOL), keyfile))
        if meta_fpr:   # vetting re-checks repomd.xml.asc against this key
            with open(meta_keyfile, "rb") as f:
                meta_bytes = f.read()
            out.records.append(("gpg-metadata-key.json", evidence.evidence_record(
                parent, "gpg-metadata-key", pid, meta_bytes, meta_url,
                dict(verification, key_url=meta_url, key_fingerprint=meta_fpr), SELF_TOOL), meta_keyfile))
    return out


# ---------------------------------------------------------------- the run

def load_rpm_entries(entries_dir, only=()):
    out = []
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data or data.get("ecosystem") != "rpm":   # None: the file is only comments
            continue
        if only and data.get("id") not in only:
            continue
        out.append(data)
    return out


def add_extra_digests(rec, local, policy):
    """Check the file against the record's sha256, then add the policy's extra digests (P2-F9-S1).
    Only rpm, raw and evidence records with a local file and a sha256 digest are touched."""
    if rec.get("ecosystem") not in ("rpm", "raw", "evidence") or not local or not os.path.isfile(local):
        return
    if not str(rec.get("digest", "")).startswith("sha256:"):
        return
    got = digests.hash_file(local, policy)
    if "sha256:" + got["sha256"] != rec["digest"]:
        raise AcquireError("DIGEST_MISMATCH", f"{os.path.basename(local)} no longer matches {rec['digest']}")
    if policy:
        rec["digests"] = {alg: got[alg] for alg in policy}


def record_validator(schema_path):
    if not schema_path:
        return None
    import jsonschema   # python3-jsonschema in the image; only needed with --schema
    with open(schema_path, encoding="utf-8") as f:
        return jsonschema.Draft202012Validator(json.load(f))


def describe(rec):
    v = rec["verification"]
    what = rec.get("nevra") or rec.get("metadata_type") or f"{rec['evidence_role']} (evidence)"
    return (f"{what} {rec['digest']} ({rec['size_bytes']} bytes); {v['method']} {v['result']}"
            + (f" ({v['tool']['name']} {v['tool']['version']})" if "tool" in v else ""))


def main(argv=None, tools=None, env=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--catalog", required=True, help="the catalog's entries directory")
    ap.add_argument("--catalog-commit", required=True, help="the catalog commit being read (40 hex)")
    ap.add_argument("--records", required=True, help="where the acquisition records go")
    ap.add_argument("--work", required=True, help="scratch space for downloads")
    ap.add_argument("--schema", help="acquisition-record.schema.json: validate every record against it")
    ap.add_argument("--only", action="append", default=[], help="acquire only this product ID (repeatable)")
    ap.add_argument("--keep", action="store_true", help="keep the downloaded files instead of discarding them")
    ap.add_argument("--drop", help="move every verified file into this drop folder (content/rpm/..., evidence/rpm/..., records/rpm/...)")
    ap.add_argument("--sent", help="the ledger's skip file (JSON with a sent map of pin key to drop): skip those pins")
    ap.add_argument("--digest-policy", help="the catalog's digests.yaml: extra digests (sha384, sha512) to write beside sha256")
    ap.add_argument("--pins-out", help="write the pins moved into the drop here, for the ledger")
    args = ap.parse_args(argv)
    if args.drop and args.keep:
        ap.error("--drop and --keep cannot be used together: the drop takes the files")
    try:   # before any download: a policy this script cannot honour stops the job
        policy = digests.parse_policy(args.digest_policy) if args.digest_policy else []
    except digests.DigestError as e:
        print(f"ERROR {e.code} {e.detail}")
        return 1
    print("DIGESTS " + (" ".join(policy) if policy else "none"))
    tools = tools or Tools()
    validator = record_validator(args.schema)

    entries = load_rpm_entries(args.catalog, set(args.only))
    try:
        sent = ledger.load_sent(args.sent) if args.sent else {}
    except ledger.LedgerError as e:
        print(f"ERROR {e.code} {e}")
        return 1
    moved_pins = []

    def write_pins_out():
        if args.pins_out:
            ledger.write_pins_out(args.pins_out, "rpm", moved_pins, [])

    if not entries:
        print(f"ERROR NO_ENTRIES no rpm entries in {args.catalog}" + (f" (only {args.only})" if args.only else ""))
        write_pins_out()
        return 1

    os.makedirs(args.records, exist_ok=True)
    ok = bad = adv_bad = 0
    for entry in entries:
        pid, root = str(entry.get("id")), None
        item = (entry.get("source") or {}).get("repo_url") or "-"
        whole = ledger.is_whole_repo(entry)
        # An entry that fails before its packages are known counts as one file. A whole-repo entry lists no
        # packages, so max() gives 1 for it too; its per-package failures are counted by acquire_repo.
        n = max(1, len((entry.get("source") or {}).get("packages") or []))
        keys = ledger.pin_keys(entry)   # [] for a whole-repo entry: its packages are known only after primary.xml
        key_of = {k["item"]: k["key"] for k in keys}
        skip = frozenset(k["item"] for k in keys if k["key"] in sent)
        for k in keys:   # before any network call for the entry
            if k["item"] in skip:
                print(f"SKIP {pid} {k['key']} sent in {sent[k['key']]}")
        if keys and len(skip) == len(key_of):   # every pin sent: fetch nothing
            continue
        try:
            if not ID_RE.match(pid):   # the id names paths below
                raise AcquireError("BAD_ENTRY", f"product id {pid!r} is not a catalog id")
            root = os.path.join(args.work, pid)
            out = acquire_repo(tools, entry, args.work, args.catalog_commit, env, skip=skip,
                               sent=sent if whole else None)
        except AcquireError as e:
            bad += n
            print(f"ERROR {e.code} {pid} {item}: {e}")
        except Exception as e:   # anything else still fails the entry, coded, and the run goes on
            bad += n
            print(f"ERROR INTERNAL {pid} {item}: {type(e).__name__}: {e}")
        else:
            bad += out.file_failures
            adv_bad += out.advisory_failures
            for _, key, drop_name in out.skipped:   # a whole-repo entry's sent packages, in S8's format
                print(f"SKIP {pid} {key} sent in {drop_name}")
            for code, what, msg in out.errors:
                print(f"ERROR {code} {pid} {what}: {msg}")
            for line in out.advisories:
                print(line)
            for name, rec, local in out.records:
                is_evidence = "evidence_role" in rec   # the vendor's key: kept only in a drop, beside its packages
                if is_evidence and not args.drop:
                    continue
                try:
                    add_extra_digests(rec, local, policy)
                    if is_evidence:   # evidence_record set its drop_path: evidence/rpm/<pid>/gpg-key.asc
                        pass
                    elif args.drop:   # before validation, so the schema sees what is written
                        rec["drop_path"] = "/".join(("content", "rpm", pid, "packages" if "nevra" in rec else "repodata",
                                                     os.path.basename(local)))
                    if validator:
                        errors = sorted(validator.iter_errors(rec), key=lambda e: list(e.path))
                        if errors:
                            raise AcquireError("RECORD_INVALID", "; ".join(
                                f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors))
                    path = os.path.join(args.records, f"{pid}--{name}")
                    text = json.dumps(rec, indent=2, sort_keys=False) + "\n"
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(text)
                    if args.drop:   # only a record that validated moves its file
                        try:   # only this block is DROP_FAILED; other OSErrors keep their own codes
                            dest = os.path.join(args.drop, *rec["drop_path"].split("/"))
                            os.makedirs(os.path.dirname(dest), exist_ok=True)
                            os.replace(local, dest)
                            rpath = os.path.join(args.drop, "records", "rpm", f"{pid}--{name}")
                            os.makedirs(os.path.dirname(rpath), exist_ok=True)
                            with open(rpath, "w", encoding="utf-8") as f:
                                f.write(text)
                        except OSError as e:   # this file fails, the run goes on
                            bad += 1
                            with contextlib.suppress(OSError):   # no record may claim a file that is not in the drop
                                os.remove(path)
                            print(f"ERROR DROP_FAILED {pid} {name}: {type(e).__name__}: {e}")
                            continue
                    ok += 1
                    if args.drop and "nevra" in rec:
                        pin_key = ledger.repo_pin_key(pid, rec["nevra"]) if whole else key_of[rec["nevra"]]
                        moved_pins.append({"id": pid, "key": pin_key, "sha256": rec["digest"].split(":", 1)[-1]})
                    print(f"OK {pid} {describe(rec)} -> {path}")
                except AcquireError as e:
                    bad += 1
                    print(f"ERROR {e.code} {pid} {name}: {e}")
                except Exception as e:   # anything else fails this file, coded, and the run goes on
                    bad += 1
                    print(f"ERROR INTERNAL {pid} {name}: {type(e).__name__}: {e}")
        finally:
            if root and not args.keep:
                shutil.rmtree(root, ignore_errors=True)
        sys.stdout.flush()

    write_pins_out()
    print(f"{ok} of {ok + bad} files acquired and verified"
          + (f"; {adv_bad} advisory checks failed" if adv_bad else "")
          + ("; files moved to the drop" if args.drop else "" if args.keep else "; content discarded (records only)"))
    return 1 if bad or adv_bad else 0


if __name__ == "__main__":
    sys.exit(main())
