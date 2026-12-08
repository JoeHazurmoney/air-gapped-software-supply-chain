#!/usr/bin/env python3
"""Acquire the catalog's raw files and vendor feeds and check them (story P1-F2-S4).

For every `raw` catalog entry, by what the entry's `source` is:

A. A file at a versioned URL (`source.url`, `verification.sha256` the pin).
   1. The vendor's checksums file, when the entry names one (`checksums_url`),
      is fetched and, when the vendor signs it, the signature is checked first:
      - `checksums_bundle_url`: a Sigstore bundle. `cosign verify-blob --bundle`
        with the entry's identity and issuer must succeed (SIGNATURE_INVALID).
      - `checksums_signed_url`: an inline GPG-signed copy of the checksums file.
        The pinned key (`gpg_key_url`) must hold exactly one primary key with the
        pinned fingerprint (KEY_FINGERPRINT_MISMATCH). It is the only key in a
        throwaway GnuPG home. `gpg --decrypt` must report a VALIDSIG whose
        primary key is the pin and no bad signature (SIGNATURE_INVALID), and
        the plain `checksums_url` file must equal, byte for byte, what the
        signature covers (CHECKSUMS_MISMATCH).
      - neither: the checksums file is unsigned. It is still compared with the
        pin, but only the HTTPS connection vouches for it.
   2. The checksums file's line for the file (`<64 hex>  <name>` or
      `<64 hex> *<name>`; exactly one) must equal the pin (CHECKSUMS_MISMATCH).
   3. The file is downloaded (https only, at most 2 GiB) and its sha256 must
      equal the pin (DIGEST_MISMATCH).
   A failure in any step fails the entry: no record is written for it.

B. The ClamAV feed (`source.feed: clamav-cvd`). The database changes daily and
   database.clamav.net refuses generic HTTP clients, so ClamAV's own tool,
   cvdupdate, fetches it (FETCH_FAILED) into a configuration kept under --work
   (`cvd --config`), so nothing is written under the home directory. Each file in
   `source.files` must be there (FILE_MISSING) and `sigtool --info` must exit 0
   and say `Verification OK.` (SIGNATURE_INVALID): the Cisco Talos signature.
   The record carries the file's Version and sha256. A bad file fails only itself.

C. The grype database (`source.feed: grype-db-v6`). Anchore signs neither the
   listing nor the archive. The listing (`listing_url`, JSON over https) must say
   status `active`, a `sha256:<64 hex>` checksum, a `built` time and a `path` that
   is one safe file name ending in .tar.zst (LISTING_INVALID). The archive is
   fetched from the listing's directory and its sha256 must equal the listing's
   (DIGEST_MISMATCH). Both records say `https-only`: the listing is the vendor's
   word, not a signature.

One acquisition record per file (catalog/schema/acquisition-record.schema.json),
validated against the schema when --schema is given (RECORD_INVALID), as
`<product>--<file name>.json` (characters outside A-Z a-z 0-9 . _ + - become -, so
the grype archive's colons don't break a Windows download of the artifacts).
The product file's record has no `metadata_type`; its supporting files have one
(`checksums`, `checksums-signature`, `listing`). Files this script fetched have
`tool` {"name": "acquire_raw.py", "version": "1"}; a feed's records name
cvdupdate (its version read from `cvd --help`, which prints it).

Any failure is a coded ERROR line and the run exits 1. The downloaded files are
discarded after verification (--keep keeps them); the records are what the job
keeps. With --drop <dir>, each verified file moves into the drop instead, under
content/raw/<id>/, and its record gets that `drop_path` and is also written to
<dir>/records/raw/. A file that fails is not moved. --drop and --keep conflict.

S8: --kind raw takes only the entries with a URL, --kind feed only the vendor feeds (their files and
records go under content/feed/ and records/feed/; the records still say ecosystem raw), --kind all
(the default) both, under content/raw/. --sent skips URL entries the ledger lists; a feed is never
skipped. --pins-out writes what moved: {eco, pins, feeds}.

    acquire_raw.py --catalog <catalog>/entries --catalog-commit <sha> \
        --records records/raw --work /tmp/raw [--schema <schema>] [--only <id>] [--keep | --drop <dir>]

Runs on the distro's Python 3.12 in the acquire-tools image (AlmaLinux 10), with
cosign, gpg, sigtool and cvdupdate from that image.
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
import urllib.error
import urllib.parse
import urllib.request

import yaml

import digests
import ledger

ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$")   # as catalog-entry.schema.json; ids name paths
FPR_RE = re.compile(r"^([0-9A-F]{40}|[0-9A-F]{64})$")
SHA_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
FILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~^-]*$")          # a basename taken from a catalog URL
CVD_NAME_RE = re.compile(r"^[a-z0-9]+\.cvd$")
ARCHIVE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+-]*\.tar\.zst$")   # a name taken from a vendor listing
CHECKSUM_LINE_RE = re.compile(r"^([0-9A-Fa-f]{64}) [ *](.+)$")
LISTING_CHECKSUM_RE = re.compile(r"^sha256:([0-9a-f]{64})$")
BUILT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
MAX_SMALL_BYTES = 1 << 20        # a checksums file, a bundle, a key, a listing
MAX_DOWNLOAD_BYTES = 2 << 30     # a file bigger than this is refused
SCHEMA_VERSION = 1
SELF_TOOL = {"name": "acquire_raw.py", "version": "1"}   # records of files this script fetched itself
USER_AGENT = "supply-chain-acquire/1"   # every fetch says who it is (see Tools._open)
BAD_STATUS = ("BADSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "ERRSIG")


class AcquireError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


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


def write_bytes(path, data):
    with open(path, "wb") as f:
        f.write(data)


def url_basename(url, what):
    """The file name a catalog URL ends in; it names a path below, so it must be plain."""
    name = os.path.basename(urllib.parse.urlparse(url).path)
    if not FILE_NAME_RE.match(name):
        raise AcquireError("BAD_ENTRY", f"{what} {url!r} does not end in a plain file name")
    return name


def record_name(name):
    return re.sub(r"[^A-Za-z0-9._+~^-]", "-", name)


# ---------------------------------------------------------------- pure verification

def checksum_for(text, name):
    """The sha256 (lower hex) a checksums file gives for `name`: exactly one line `<hex>  <name>` or
    `<hex> *<name>`. A missing line, or two for the same name, is CHECKSUMS_MISMATCH."""
    found = []
    for line in text.splitlines():
        m = CHECKSUM_LINE_RE.match(line.rstrip("\r"))
        if m and m.group(2) == name:
            found.append(m.group(1).lower())
    if not found:
        raise AcquireError("CHECKSUMS_MISMATCH", f"the checksums file has no line for {name}")
    if len(found) > 1:
        raise AcquireError("CHECKSUMS_MISMATCH", f"the checksums file has {len(found)} lines for {name}")
    return found[0]


def parse_key_listing(listing, pinned):
    """`gpg --show-keys --with-colons` output: the file must hold exactly one primary key, with the
    pinned fingerprint."""
    rows = [line.split(":") for line in listing.splitlines()]
    pubs = [r for r in rows if r and r[0] == "pub"]
    if len(pubs) != 1:
        raise AcquireError("KEY_FINGERPRINT_MISMATCH", f"the key file holds {len(pubs)} primary keys, want exactly 1")
    primary, current = None, None
    for r in rows:
        if r and r[0] in ("pub", "sub"):
            current = r[0]
        elif r and r[0] == "fpr" and len(r) > 9 and current == "pub" and primary is None:
            primary = r[9].upper()
    if primary != pinned:
        raise AcquireError("KEY_FINGERPRINT_MISMATCH", f"the key file's primary key is {primary}, the pin is {pinned}")


def check_signed_status(status, pinned):
    """gpg --status-fd output for an inline-signed file, checked with only the pinned key present
    -> key ID (16 lower hex) of the key that signed. A bad signature, a signature whose primary key
    isn't the pin, or no signature at all is SIGNATURE_INVALID."""
    valid, bad = [], []
    for line in status.splitlines():
        f = line.split()
        if len(f) < 2 or f[0] != "[GNUPG:]":
            continue
        if f[1] == "VALIDSIG" and len(f) >= 3:
            valid.append(f)
        elif f[1] in BAD_STATUS:
            bad.append(f[1])
    if bad:
        raise AcquireError("SIGNATURE_INVALID", f"gpg reports {', '.join(bad)}")
    for f in valid:
        if f[-1].upper() != pinned:
            raise AcquireError("SIGNATURE_INVALID", f"the signature is valid but its primary key is {f[-1].upper()}, not the pin {pinned}")
    if not valid:
        raise AcquireError("SIGNATURE_INVALID", "gpg reports no valid signature")
    fpr = valid[0][2].lower()
    return fpr[:16] if len(fpr) == 64 else fpr[-16:]   # v6 key IDs come from the head, v4 from the tail


def parse_sigtool_info(rc, stdout, stderr):
    """sigtool --info on a .cvd: exit 0 and `Verification OK.` -> (version, build time text)."""
    if rc != 0:
        tail = (stderr.strip().splitlines() or stdout.strip().splitlines() or ["no output"])[-1]
        raise AcquireError("SIGNATURE_INVALID", f"sigtool --info exited {rc}: {tail}")
    lines = [l.strip() for l in stdout.splitlines()]
    if "Verification OK." not in lines:
        raise AcquireError("SIGNATURE_INVALID", "sigtool --info does not say 'Verification OK.'"
                           + (" (it says Verification FAILED.)" if "Verification FAILED." in lines else ""))
    fields = {}
    for l in lines:
        k, sep, v = l.partition(":")
        if sep and k in ("Version", "Build time"):
            fields.setdefault(k, v.strip())
    if not fields.get("Version") or not fields.get("Build time"):
        raise AcquireError("SIGNATURE_INVALID", "sigtool --info gives no Version or Build time")
    return fields["Version"], fields["Build time"]


def parse_listing(raw):
    """The grype database listing -> {"built", "sha256" (lower hex), "path", "schema"}."""
    def bad(msg):
        return AcquireError("LISTING_INVALID", msg)
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise bad(f"the listing is not JSON: {e}") from e
    if not isinstance(doc, dict):
        raise bad("the listing is not a JSON object")
    if doc.get("status") != "active":
        raise bad(f"the listing's status is {doc.get('status')!r}, not 'active'")
    m = LISTING_CHECKSUM_RE.match(str(doc.get("checksum")))
    if not m:
        raise bad(f"the listing's checksum {doc.get('checksum')!r} is not sha256:<64 hex>")
    path = doc.get("path")
    if not isinstance(path, str) or not ARCHIVE_NAME_RE.match(path) or ".." in path.split("/"):
        raise bad(f"the listing's path {path!r} is not a single safe .tar.zst file name")
    built = doc.get("built")
    if not isinstance(built, str) or not BUILT_RE.match(built):
        raise bad(f"the listing's built time {built!r} is not YYYY-MM-DDTHH:MM:SSZ")
    return {"built": built, "sha256": m.group(1), "path": path, "schema": str(doc.get("schemaVersion") or "")}


# ---------------------------------------------------------------- the real tools

class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-https URL refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Tools:
    """The real tools. The unit tests replace this with fakes."""

    def _run(self, argv, code, check=True, env=None):
        try:
            r = subprocess.run(argv, capture_output=True, env=env)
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
        # A plain name of our own: grype.anchore.io's CDN answers 403 to
        # urllib's default User-Agent (measured 2026-11-22), and we don't
        # pose as another client.
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            return urllib.request.build_opener(_HttpsRedirects).open(req, timeout=60)
        except urllib.error.HTTPError as e:
            raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        except OSError as e:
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
        """Stream url into dest. -> (sha256 digest, bytes written); more than max_bytes is FETCH_FAILED."""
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
            except OSError as e:
                raise AcquireError("FETCH_FAILED", f"{url}: {e}") from e
        if n > max_bytes:
            raise AcquireError("FETCH_FAILED", f"{url}: more than {max_bytes} bytes")
        return "sha256:" + h.hexdigest(), n

    def cosign_version(self):
        r = self._run(["cosign", "version"], "TOOL_MISSING")
        m = re.search(r"GitVersion:\s*v?(\S+)", (r.stdout + r.stderr).decode("utf-8", "replace"))
        if not m:
            raise AcquireError("TOOL_MISSING", "cosign version prints no GitVersion")
        return m.group(1)

    def cosign_verify_blob(self, bundle, identity, issuer, blob):
        """-> (exit code, stderr); whether it verified is for the caller to judge."""
        r = self._run(["cosign", "verify-blob", "--bundle", bundle, f"--certificate-identity={identity}",
                       f"--certificate-oidc-issuer={issuer}", blob], "SIGNATURE_INVALID", check=False)
        return r.returncode, r.stderr.decode("utf-8", "replace")

    def gpg_version(self):
        out = self._run(["gpg", "--version"], "TOOL_MISSING").stdout.decode().strip()
        return out.splitlines()[0].split()[-1]

    def show_keys(self, home, keyfile):
        return self._run(["gpg", "--homedir", home, "--batch", "--show-keys", "--with-colons", keyfile],
                         "KEY_FINGERPRINT_MISMATCH").stdout.decode("utf-8", "replace")

    def gpg_import(self, home, keyfile):
        self._run(["gpg", "--homedir", home, "--batch", "--import", keyfile], "KEY_FINGERPRINT_MISMATCH")

    def gpg_decrypt(self, home, signed, out):
        """Check an inline-signed file and write what it signs to `out`. -> gpg's status output; a bad
        signature is for the caller to judge, not an exception."""
        r = self._run(["gpg", "--homedir", home, "--batch", "--yes", "--status-fd", "1", "--output", out, "--decrypt", signed],
                      "SIGNATURE_INVALID", check=False)
        return r.stdout.decode("utf-8", "replace")

    def cvd_version(self):
        r = self._run(["cvd", "--help"], "TOOL_MISSING")
        m = re.search(r"Version\s+([0-9][0-9.]*)", r.stdout.decode("utf-8", "replace"))
        if not m:
            raise AcquireError("TOOL_MISSING", "cvd --help prints no version")
        return m.group(1)

    def cvd_update(self, config, dbdir, logdir):
        """cvdupdate with its configuration, state, logs and databases all under --work."""
        self._run(["cvd", "config", "set", "--config", config, "--dbdir", dbdir, "--logdir", logdir], "FETCH_FAILED")
        self._run(["cvd", "update", "--config", config], "FETCH_FAILED")

    def sigtool_version(self):
        out = self._run(["sigtool", "--version"], "TOOL_MISSING").stdout.decode().strip()
        m = re.match(r"ClamAV\s+([0-9][0-9.]*)", out)
        if not m:
            raise AcquireError("TOOL_MISSING", f"sigtool --version says {out!r}")
        return m.group(1)

    def sigtool_info(self, path):
        """-> (exit code, stdout, stderr) of sigtool --info."""
        r = self._run(["sigtool", "--info", path], "SIGNATURE_INVALID", check=False)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


# ---------------------------------------------------------------- one entry

class Outcome:
    def __init__(self):
        self.records = []        # [(record name, record, local file path)]
        self.errors = []         # [(code, item, message)]

    def fail_file(self, code, item, message):
        self.errors.append((code, item, message))


def job_info(env):
    job = {}
    for key, field, conv in (("CI_PIPELINE_ID", "pipeline_id", int), ("CI_JOB_ID", "job_id", int),
                             ("CI_JOB_URL", "job_url", str), ("CI_RUNNER_DESCRIPTION", "runner", str)):
        if env.get(key):
            job[field] = conv(env[key])
    return job


def make_record(pid, commit, job, url, digest, size, verification, tool=SELF_TOOL, metadata_type=None, version=None):
    rec = {"schema_version": SCHEMA_VERSION, "product_id": pid, "ecosystem": "raw", "source_url": url}
    if metadata_type:
        rec["metadata_type"] = metadata_type
    if version:
        rec["version"] = version
    rec.update({"acquired_at": utc_now(), "digest": digest, "size_bytes": size, "verification": verification,
                "tool": tool, "catalog_commit": commit})
    if job:
        rec["job"] = job
    return rec


def expected_files(entry):
    """How many records the entry should give: what a failure of the whole entry costs."""
    src = entry.get("source") or {}
    if src.get("feed") == "clamav-cvd":
        return max(1, len(src.get("files") or []))
    if src.get("feed") == "grype-db-v6":
        return 2
    return 1 + bool(src.get("checksums_url")) + bool(src.get("checksums_bundle_url") or src.get("checksums_signed_url"))


def acquire_file(tools, entry, work, commit, env):
    """Steps A1-A3 for a file at a versioned URL. Raises AcquireError: any failure fails the entry."""
    pid, src, ver = entry["id"], entry.get("source") or {}, entry.get("verification") or {}
    url, checksums_url = src["url"], src.get("checksums_url")
    bundle_url, signed_url = src.get("checksums_bundle_url"), src.get("checksums_signed_url")
    pin = str(ver.get("sha256") or "")
    if ver.get("method") != "sha256" or not SHA_HEX_RE.match(pin):
        raise AcquireError("METHOD_NOT_SUPPORTED", "a raw file entry needs verification method sha256 with a sha256 pin")
    if (bundle_url or signed_url) and not checksums_url:
        raise AcquireError("BAD_ENTRY", "a signature on the checksums file needs checksums_url")
    if bundle_url and signed_url:
        raise AcquireError("BAD_ENTRY", "checksums_bundle_url and checksums_signed_url are both set; the entry must pick one")
    name = url_basename(url, "url")
    names = [name]
    sums_name = url_basename(checksums_url, "checksums_url") if checksums_url else None
    sig_url = bundle_url or signed_url
    sig_name = url_basename(sig_url, "the checksums signature URL") if sig_url else None
    names += [n for n in (sums_name, sig_name) if n]
    if len(set(names)) != len(names):
        raise AcquireError("BAD_ENTRY", f"the entry's URLs end in the same file name: {names}")

    root = os.path.join(work, pid)
    os.makedirs(root, mode=0o700, exist_ok=True)
    job, out = job_info(env), Outcome()
    sums_verification, how = None, "unsigned"

    # 1. the checksums file, and the signature on it
    sums_digest = sums = sig = None
    if checksums_url:
        sums = tools.fetch(checksums_url, MAX_SMALL_BYTES)
        sums_digest = sha256_bytes(sums)
        sums_path = os.path.join(root, sums_name)
        write_bytes(sums_path, sums)
    if bundle_url:
        identity, issuer = ver.get("identity"), ver.get("issuer")
        if not identity or not issuer:
            raise AcquireError("METHOD_NOT_SUPPORTED", "checksums_bundle_url needs verification identity and issuer")
        sig = tools.fetch(bundle_url, MAX_SMALL_BYTES)
        sig_path = os.path.join(root, sig_name)
        write_bytes(sig_path, sig)
        rc, err = tools.cosign_verify_blob(sig_path, identity, issuer, sums_path)
        if rc != 0:
            tail = (err.strip().splitlines() or ["no output"])[-1]
            raise AcquireError("SIGNATURE_INVALID", f"cosign verify-blob exited {rc}: {tail}")
        how = f"signed (cosign keyless, {identity})"
        cosign = {"name": "cosign", "version": tools.cosign_version()}
        sums_verification = {"method": "cosign-keyless", "result": "verified", "tool": cosign, "identity": identity,
                             "issuer": issuer, "signed_digest": sums_digest, "checked_against": f"{sig_name} (Sigstore bundle)"}
        sig_verification = sums_verification
        vouch = {"identity": identity, "issuer": issuer}
    elif signed_url:
        fpr, key_url = str(ver.get("gpg_fingerprint") or "").upper(), ver.get("gpg_key_url")
        if not FPR_RE.match(fpr) or not key_url:
            raise AcquireError("METHOD_NOT_SUPPORTED", "checksums_signed_url needs verification gpg_fingerprint and gpg_key_url")
        home = os.path.join(root, "gnupg")
        os.makedirs(home, mode=0o700, exist_ok=True)
        keyfile = os.path.join(root, "pinned-key.asc")
        write_bytes(keyfile, tools.fetch(key_url, MAX_SMALL_BYTES))
        parse_key_listing(tools.show_keys(home, keyfile), fpr)
        tools.gpg_import(home, keyfile)
        sig = tools.fetch(signed_url, MAX_SMALL_BYTES)
        sig_path = os.path.join(root, sig_name)
        write_bytes(sig_path, sig)
        covered_path = os.path.join(root, "signed-content")
        key_id = check_signed_status(tools.gpg_decrypt(home, sig_path, covered_path), fpr)
        try:
            with open(covered_path, "rb") as f:
                covered = f.read()
        except OSError as e:
            raise AcquireError("SIGNATURE_INVALID", f"gpg wrote no signed content: {e}") from e
        if covered != sums:
            raise AcquireError("CHECKSUMS_MISMATCH", f"{sums_name} is not what {sig_name} signs")
        how = f"signed (gpg, {fpr})"
        gpg = {"name": "gpg", "version": tools.gpg_version()}
        vouch = {"key_url": key_url, "key_fingerprint": fpr, "key_id": key_id}
        sums_verification = dict({"method": "gpg", "result": "verified", "tool": gpg}, **vouch,
                                 signed_digest=sums_digest, checked_against=f"{sig_name} (inline signature, content equal to {sums_name})")
        sig_verification = sums_verification
    elif checksums_url:
        sums_verification = {"method": "https", "result": "https-only",
                             "checked_against": "the checksums file is unsigned; only the https connection vouches for it"}
        vouch = {}

    # 2. the file's line in it
    if sums is not None:
        line_sha = checksum_for(sums.decode("utf-8", "replace"), name)
        if line_sha != pin:
            raise AcquireError("CHECKSUMS_MISMATCH", f"{sums_name} gives sha256:{line_sha} for {name}, the catalog pins sha256:{pin}")
        checked = f"the catalog pin and {sums_name}, {how}"
    else:
        checked = "the catalog pin; the vendor publishes no checksums file for it"

    # 3. the file
    path = os.path.join(root, name)
    digest, size = tools.fetch_file(url, path, MAX_DOWNLOAD_BYTES)
    if digest != "sha256:" + pin:
        raise AcquireError("DIGEST_MISMATCH", f"{name} hashes to {digest}, the catalog pins sha256:{pin}")

    product = {"method": "sha256", "result": "verified", "tool": SELF_TOOL, "checked_against": checked}
    if sums is not None:
        product.update(vouch)
    out.records.append((record_name(name), make_record(pid, commit, job, url, digest, size, product), path))
    if sums is not None:
        out.records.append((record_name(sums_name), make_record(
            pid, commit, job, checksums_url, sums_digest, len(sums), sums_verification, metadata_type="checksums"),
            os.path.join(root, sums_name)))
    if sig is not None:
        out.records.append((record_name(sig_name), make_record(
            pid, commit, job, sig_url, sha256_bytes(sig), len(sig), sig_verification, metadata_type="checksums-signature"),
            os.path.join(root, sig_name)))
    return out


def acquire_clamav(tools, entry, work, commit, env):
    """Step B. A bad or missing file fails only itself."""
    pid, src = entry["id"], entry.get("source") or {}
    files = list(dict.fromkeys(src.get("files") or []))
    if not files or not all(CVD_NAME_RE.match(str(f)) for f in files):
        raise AcquireError("BAD_ENTRY", "a clamav-cvd entry needs `files`, each a name like main.cvd")
    root = os.path.join(work, pid)
    dbdir, logdir = os.path.join(root, "db"), os.path.join(root, "log")
    for d in (root, dbdir, logdir):
        os.makedirs(d, mode=0o700, exist_ok=True)
    out, job = Outcome(), job_info(env)
    try:
        tools.cvd_update(os.path.join(root, "cvdupdate.json"), dbdir, logdir)
    except AcquireError as e:
        if e.code != "FETCH_FAILED":
            raise
        for f in files:
            out.fail_file("FETCH_FAILED", f, str(e))
        return out
    cvd_tool = {"name": "cvdupdate", "version": tools.cvd_version()}
    sig_tool = {"name": "sigtool", "version": tools.sigtool_version()}
    present = set(os.listdir(dbdir))
    for f in files:
        try:
            if f not in present:
                raise AcquireError("FILE_MISSING", f"cvdupdate did not leave {f}")
            path = os.path.join(dbdir, f)
            version, built = parse_sigtool_info(*tools.sigtool_info(path))
            digest, size = sha256_file(path), os.path.getsize(path)
            verification = {"method": "vendor-signature", "result": "verified", "tool": sig_tool,
                            "checked_against": f"sigtool --info: Verification OK (Cisco Talos signature, built {built})"}
            out.records.append((record_name(f), make_record(pid, commit, job, "https://database.clamav.net/" + f, digest, size,
                                                            verification, tool=cvd_tool, version=version), path))
        except AcquireError as e:
            out.fail_file(e.code, f, str(e))
        except Exception as e:
            out.fail_file("INTERNAL", f, f"{type(e).__name__}: {e}")
    return out


def acquire_grype_db(tools, entry, work, commit, env):
    """Step C."""
    pid, src = entry["id"], entry.get("source") or {}
    listing_url = src.get("listing_url") or ""
    if not listing_url.startswith("https://"):
        raise AcquireError("BAD_ENTRY", f"listing_url {listing_url!r} is not an https:// URL")
    root = os.path.join(work, pid)
    os.makedirs(root, mode=0o700, exist_ok=True)
    job = job_info(env)
    raw = tools.fetch(listing_url, MAX_SMALL_BYTES)
    info = parse_listing(raw)
    listing_path = os.path.join(root, "latest.json")
    write_bytes(listing_path, raw)
    archive_url = listing_url.rsplit("/", 1)[0] + "/" + info["path"]
    archive_path = os.path.join(root, info["path"].replace(":", "-"))
    digest, size = tools.fetch_file(archive_url, archive_path, MAX_DOWNLOAD_BYTES)
    if digest != "sha256:" + info["sha256"]:
        raise AcquireError("DIGEST_MISMATCH", f"{info['path']} hashes to {digest}, the listing says sha256:{info['sha256']}")
    verification = {"method": "https", "result": "https-only",
                    "checked_against": f"sha256 from {listing_url}, an unsigned listing fetched over https"}
    out = Outcome()
    out.records.append((record_name(info["path"]), make_record(
        pid, commit, job, archive_url, digest, size, verification, version=info["built"]), archive_path))
    out.records.append((record_name(url_basename(listing_url, "listing_url")), make_record(
        pid, commit, job, listing_url, sha256_bytes(raw), len(raw), verification, metadata_type="listing"),
        listing_path))   # the local file is latest.json whatever the URL ends in
    return out


def acquire_entry(tools, entry, work, commit, env=None):
    env = os.environ if env is None else env
    src = entry.get("source") or {}
    feed = src.get("feed")
    if feed == "clamav-cvd":
        return acquire_clamav(tools, entry, work, commit, env)
    if feed == "grype-db-v6":
        return acquire_grype_db(tools, entry, work, commit, env)
    if feed:
        raise AcquireError("FEED_NOT_SUPPORTED", f"feed {feed!r} is not one this script knows")
    if src.get("url"):
        return acquire_file(tools, entry, work, commit, env)
    raise AcquireError("BAD_ENTRY", "a raw entry needs source.url or source.feed")


# ---------------------------------------------------------------- the run

def load_raw_entries(entries_dir, only=()):
    out = []
    for name in sorted(os.listdir(entries_dir)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(entries_dir, name), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data or data.get("ecosystem") != "raw":   # None: the file is only comments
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
    what = rec.get("metadata_type") or "file"
    return (f"{rec['source_url'].rsplit('/', 1)[-1]} ({what}) {rec['digest']} ({rec['size_bytes']} bytes); {v['method']} {v['result']}"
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
    ap.add_argument("--drop", help="move every verified file into this drop folder (content/raw/..., records/raw/...)")
    ap.add_argument("--kind", choices=("all", "raw", "feed"), default="all",
                    help="raw: files at URLs only; feed: vendor feeds only, under content/feed/ and records/feed/; "
                         "all (the default): both, under content/raw/")
    ap.add_argument("--sent", help="the ledger's skip file (JSON with a sent map of pin key to drop): skip those pins")
    ap.add_argument("--digest-policy", help="the catalog's digests.yaml: extra digests (sha384, sha512) to write beside sha256")
    ap.add_argument("--pins-out", help="write the pins and feed files moved into the drop here, for the ledger")
    args = ap.parse_args(argv)
    if args.drop and args.keep:
        ap.error("--drop and --keep cannot be used together: the drop takes the files")
    if args.pins_out and args.kind == "all":
        ap.error("--pins-out needs --kind raw or --kind feed: the ledger records the two kinds as separate drops")
    try:   # before any download: a policy this script cannot honour stops the job
        policy = digests.parse_policy(args.digest_policy) if args.digest_policy else []
    except digests.DigestError as e:
        print(f"ERROR {e.code} {e.detail}")
        return 1
    print("DIGESTS " + (" ".join(policy) if policy else "none"))
    tools = tools or Tools()
    validator = record_validator(args.schema)

    entries = load_raw_entries(args.catalog, set(args.only))
    if args.kind != "all":   # a feed is an entry with source.feed; the other kind has a URL
        entries = [e for e in entries if bool((e.get("source") or {}).get("feed")) == (args.kind == "feed")]
    area = "feed" if args.kind == "feed" else "raw"   # the drop's folder for this run
    try:
        sent = ledger.load_sent(args.sent) if args.sent else {}
    except ledger.LedgerError as e:
        print(f"ERROR {e.code} {e}")
        return 1
    moved_pins, moved_feeds = [], []

    def write_pins_out():
        if args.pins_out:
            ledger.write_pins_out(args.pins_out, area, moved_pins, moved_feeds)

    if not entries:
        print(f"ERROR NO_ENTRIES no {args.kind if args.kind != 'all' else 'raw'} entries in {args.catalog}"
              + (f" (only {args.only})" if args.only else ""))
        write_pins_out()
        return 1

    os.makedirs(args.records, exist_ok=True)
    ok = bad = skipped = 0
    for entry in entries:
        pid, root = str(entry.get("id")), None
        src = entry.get("source") or {}
        item = src.get("url") or src.get("listing_url") or src.get("feed") or "-"
        n = expected_files(entry)
        keys = ledger.pin_keys(entry)
        if keys and all(k["key"] in sent for k in keys):   # before any network call for it
            for k in keys:
                print(f"SKIP {pid} {k['key']} sent in {sent[k['key']]}")
            skipped += 1
            continue
        bad_before, moved_now = bad, []
        try:
            if not ID_RE.match(pid):   # the id names paths below
                raise AcquireError("BAD_ENTRY", f"product id {pid!r} is not a catalog id")
            root = os.path.join(args.work, pid)
            out = acquire_entry(tools, entry, args.work, args.catalog_commit, env)
            names = [r[0] for r in out.records]
            if len(set(names)) != len(names):   # two records would share one file in the drop
                dup = sorted({x for x in names if names.count(x) > 1})
                raise AcquireError("DUPLICATE_RECORD", f"two records are named {', '.join(dup)}; nothing from this entry is kept")
        except AcquireError as e:
            bad += n
            print(f"ERROR {e.code} {pid} {item}: {e}")
        except Exception as e:   # anything else still fails the entry, coded, and the run goes on
            bad += n
            print(f"ERROR INTERNAL {pid} {item}: {type(e).__name__}: {e}")
        else:
            bad += len(out.errors)
            for code, what, msg in out.errors:
                print(f"ERROR {code} {pid} {what}: {msg}")
            for name, rec, local in out.records:
                try:
                    add_extra_digests(rec, local, policy)
                    if args.drop:   # before validation, so the schema sees what is written
                        rec["drop_path"] = "/".join(("content", area, pid, os.path.basename(local)))
                    if validator:
                        errors = sorted(validator.iter_errors(rec), key=lambda e: list(e.path))
                        if errors:
                            raise AcquireError("RECORD_INVALID", "; ".join(
                                f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errors))
                    path = os.path.join(args.records, f"{pid}--{name}.json")
                    text = json.dumps(rec, indent=2, sort_keys=False) + "\n"
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(text)
                    if args.drop:   # only a record that validated moves its file
                        try:   # only this block is DROP_FAILED; other OSErrors keep their own codes
                            dest = os.path.join(args.drop, *rec["drop_path"].split("/"))
                            os.makedirs(os.path.dirname(dest), exist_ok=True)
                            os.replace(local, dest)
                            rpath = os.path.join(args.drop, "records", area, f"{pid}--{name}.json")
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
                    if args.drop:
                        moved_now.append(rec)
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
        if keys and moved_now and bad == bad_before:   # a URL entry counts as sent when all its files moved
            moved_pins.extend({"id": k["id"], "key": k["key"]} for k in keys)
        if not keys:   # a feed: each file that moved, whatever happened to the others
            moved_feeds.extend({"id": pid, "file": r["drop_path"].rsplit("/", 1)[-1],
                                "sha256": r["digest"].split(":", 1)[-1]} for r in moved_now)
        sys.stdout.flush()

    write_pins_out()
    print(f"{ok} of {ok + bad} files acquired and verified"
          + (f"; {skipped} skipped, already sent" if skipped else "")
          + ("; files moved to the drop" if args.drop else "" if args.keep else "; content discarded (records only)"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
