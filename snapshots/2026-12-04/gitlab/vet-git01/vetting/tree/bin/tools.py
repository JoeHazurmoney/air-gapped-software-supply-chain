"""Run the vet-tools programs, and read what sigtool prints (story P1-F4-S1).

A tool that cannot start, or that prints output no parser knows, raises ToolError. That is a
fault, not a verdict: the job writes nothing for the drop and the next run tries again.
Tests pass a fake with the same `run` and `versions` methods.
Python 3.12, standard library only.
"""
import re
import subprocess


TIMEOUT = 600  # seconds; the default for Tools.run


class ToolError(Exception):
    """A tool could not run, or printed something no parser knows."""


class ToolTimeout(ToolError):
    """A tool started but gave no answer in time. Callers that catch ToolError still catch it."""


# Copied from lab/seed/dmz-acquire/bin/acquire_raw.py (commit 916d824, story P1-F2-S5),
# which this job cannot import. Differences:
# - it takes stdout and stderr as bytes (sigtool prints its ERROR lines on stderr);
# - it returns (verified, version, code) and never raises for a bad signature, because a failed
#   check is a verdict here. A non-zero exit, or no `Verification OK.` line, is verified False.
#   When sigtool cannot read the file's header at all (truncated, or not a .cvd), the code is
#   CORRUPT_CVD; the job turns that into a rejected verdict. The code is None otherwise;
#   but a negative exit (crash, kill) or output with no sigtool line raises ToolError (a fault);
# - it does not need `Build time`;
# - an OK with no `Version:` line raises ToolError (a fault: output no parser knows).
_CORRUPT = ("Can't read/parse CVD header", "Broken or not a CVD file")


def parse_sigtool_info(rc, stdout, stderr=b""):
    """sigtool --info on a .cvd -> (verified, the `Version:` value, code)."""
    lines = [l.strip() for l in stdout.decode("utf-8", "replace").splitlines()]
    err_lines = [l.strip() for l in stderr.decode("utf-8", "replace").splitlines()]
    version = ""
    for l in lines:
        k, sep, v = l.partition(":")
        if sep and k == "Version":
            version = v.strip()
            break
    # A crash or kill (negative rc) is a fault: the next run tries again.
    if rc < 0:
        raise ToolError("sigtool --info did not run properly (exit %d)" % rc)
    # The file's header cannot be read: a real, repeatable answer about this file.
    if rc != 0 and any(l.startswith("ERROR: cvdinfo:") and any(c in l for c in _CORRUPT)
                       for l in lines + err_lines):
        return False, version, "CORRUPT_CVD"
    # Output with no sigtool line (exit 126/127, empty output) is a fault.
    known = any(l.startswith(("File:", "Version:", "Verification")) for l in lines)
    if not known:
        raise ToolError("sigtool --info did not run properly (exit %d, no sigtool output)" % rc)
    if rc != 0 or "Verification OK." not in lines:
        return False, version, None
    if not version:
        raise ToolError("sigtool --info says 'Verification OK.' but prints no Version")
    return True, version, None


def primary_fingerprints(colons):
    """gpg --with-colons output -> the fingerprint of each primary key.

    The first `fpr` line after each `pub` line is the primary's. The `fpr` lines after
    a `sub` line are subkeys, and are skipped. An `fpr` line too short to hold one is a ToolError.
    """
    out = []
    want = False
    for line in colons.decode("utf-8", "replace").splitlines():
        f = line.split(":")
        if f[0] == "pub":
            want = True
        elif f[0] == "sub":
            want = False
        elif f[0] == "fpr" and want:
            if len(f) < 10 or not f[9]:
                raise ToolError("gpg --with-colons printed an fpr line with no fingerprint")
            out.append(f[9].upper())
            want = False
    return out


_RPM_SIG_OK = re.compile(r"Signature, key ID [0-9a-fA-F]+: OK\s*$")
_RPM_STATE = re.compile(r": (OK|BAD|NOKEY|NOTFOUND|NOTTRUSTED|UNKNOWN)(?!\w)")


def parse_rpmkeys(rc, stdout):
    """rpmkeys -Kv output -> "ok", "nokey", "bad" or "corrupt".

    Needs -Kv: plain -K says only that the signatures are not OK. Any BAD line is "bad", and so is
    a NOTTRUSTED, UNKNOWN or NOTFOUND line with a failing exit.
    A NOKEY line, or no signature line at all (an unsigned RPM), is "nokey": the RPM has
    no signature that the imported key vouches for. "ok" needs a signature line that says OK
    and exit 0. Output with no recognisable line, or a crash (negative exit), is a ToolError.
    """
    lines = [l.strip() for l in stdout.decode("utf-8", "replace").splitlines()]
    states = [l for l in lines if _RPM_STATE.search(l)]
    # A file rpm cannot read as a package (truncated header, not an rpm, empty) prints only
    # its own name line ("x.rpm:") and exits 1. That is a real answer about this file.
    # No output at all is a fault, as is a crash.
    if rc > 0 and not states and any(l.endswith(":") and not l.startswith("error") for l in lines):
        return "corrupt"
    if rc < 0 or not states:
        raise ToolError("rpmkeys -Kv did not run properly (exit %d, no result lines)" % rc)
    if any(re.search(r": BAD(?!\w)", l) for l in states):
        return "bad"
    if any(re.search(r": NOKEY(?!\w)", l) for l in states):
        return "nokey"
    # A signature rpm calls NOTTRUSTED, UNKNOWN or NOTFOUND, with a failing exit, is not one it accepts:
    # "bad", like a BAD line and like a bad or expired key in parse_gpg_status.
    if rc > 0 and any(re.search(r": (NOTTRUSTED|UNKNOWN|NOTFOUND)(?!\w)", l) for l in states):
        return "bad"
    if rc == 0:
        return "ok" if any(_RPM_SIG_OK.search(l) for l in states) else "nokey"
    raise ToolError("rpmkeys -Kv exited %d with no BAD or NOKEY line" % rc)


# What `rpm -qp --qf` prints for a package: six lines, read by parse_rpm_query. The `\n` is
# rpm's own escape, so the string holds a backslash and an n, not a newline.
RPM_QF = "%{NAME}\\n%{EPOCHNUM}\\n%{VERSION}\\n%{RELEASE}\\n%{ARCH}\\n%{SOURCERPM}\\n"


class RpmQueryOutput(ToolError):
    """`rpm -qp` exited 0 but printed a header no parser accepts. That is a verdict about the file."""


def parse_rpm_query(rc, stdout):
    """`rpm -qp --qf RPM_QF` output -> (name, epoch, version, release, arch).

    A source package has no SOURCERPM (rpm prints `(none)`), and its arch is "src".
    A non-zero exit is a ToolError (a fault). Exit 0 with the wrong shape raises RpmQueryOutput,
    a ToolError too, so a caller can tell a hostile header from a tool that did not run.
    """
    if rc != 0:
        raise ToolError("rpm -qp failed (exit %d)" % rc)
    lines = stdout.decode("utf-8", "replace").split("\n")
    if len(lines) != 7 or lines[6] != "":
        raise RpmQueryOutput("rpm -qp printed %d lines, not the 6 asked for" % (len(lines) - 1))
    name, epoch, version, release, arch, sourcerpm = lines[:6]
    if not (epoch.isascii() and epoch.isdigit()):
        raise RpmQueryOutput("rpm -qp printed an epoch that is not a number")
    for field in (name, version, release, arch, sourcerpm):
        if not field or any(ord(c) < 32 or c.isspace() for c in field):
            raise RpmQueryOutput("rpm -qp printed an empty field, or one with a space or control character")
    return name, int(epoch), version, release, "src" if sourcerpm == "(none)" else arch


def parse_gpg_status(stdout, fingerprint):
    """gpg --status-fd output for a detached signature -> "valid", "bad" or "other-key".

    "valid": a VALIDSIG whose primary key (its last field) is `fingerprint`. "bad": BADSIG.
    "expired" / "revoked": a VALIDSIG for the pinned key, but gpg says EXPKEYSIG / REVKEYSIG,
    so the key is no longer good; that is not "valid".
    "other-key": ERRSIG or NO_PUBKEY with no VALIDSIG for the pinned key, so the data was
    signed by a key that is not imported. Anything else is a ToolError.
    """
    pin = fingerprint.replace(" ", "").upper()
    tags = {}
    for line in stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("[GNUPG:] "):
            parts = line[len("[GNUPG:] "):].split()
            if parts:
                tags.setdefault(parts[0], []).append(parts[1:])
    if "BADSIG" in tags:
        return "bad"
    if any(f and f[-1].upper() == pin for f in tags.get("VALIDSIG", [])):
        if "REVKEYSIG" in tags:
            return "revoked"
        if "EXPKEYSIG" in tags:
            return "expired"
        return "valid"
    if "VALIDSIG" in tags or "ERRSIG" in tags or "NO_PUBKEY" in tags:
        return "other-key"
    raise ToolError("gpg --verify printed no signature status line")


# name, argv, pattern for the version in the output
_VERSIONS = (
    ("python3", ["python3", "--version"], r"Python\s+(\S+)"),
    ("git", ["git", "--version"], r"git version\s+(\S+)"),
    ("gpg", ["gpg", "--version"], r"gpg \(GnuPG[^)]*\)\s+(\S+)"),
    ("rpm", ["rpm", "--version"], r"RPM version\s+(\S+)"),
    ("skopeo", ["skopeo", "--version"], r"skopeo version\s+(\S+)"),
    ("cosign", ["cosign", "version"], r"GitVersion:\s+v?(\S+)"),
    ("sigtool", ["sigtool", "--version"], r"ClamAV\s+([0-9][0-9.]*)"),
    ("clamscan", ["clamscan", "--version"], r"ClamAV\s+([0-9][0-9.]*)"),
    ("zstd", ["zstd", "--version"], r"v([0-9]+\.[0-9]+\.[0-9]+)"),
    # The scanners of P1-F4-S5. All three print a `Version:` line at the start of a line;
    # grype's `Syft Version:` line never matches.
    ("syft", ["syft", "version"], r"(?m)^Version:\s+v?(\S+)"),
    ("grype", ["grype", "version"], r"(?m)^Version:\s+v?(\S+)"),
    ("trivy", ["trivy", "--version"], r"(?m)^Version:\s+v?(\S+)"),
)


class Tools:
    def run(self, argv, stdin=None, timeout=TIMEOUT):
        """-> (exit code, stdout, stderr). A program that cannot start, or hangs, is a ToolError."""
        try:
            r = subprocess.run(argv, input=stdin, capture_output=True, check=False, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ToolTimeout("%s: no answer after %s seconds" % (argv[0], timeout))
        except OSError as err:
            raise ToolError("%s: cannot run (%s)" % (argv[0], type(err).__name__))
        return r.returncode, r.stdout, r.stderr

    def versions(self):
        """The version of each tool, for the verdict record. Any failure is a ToolError."""
        out = []
        for name, argv, pattern in _VERSIONS:
            rc, stdout, stderr = self.run(argv)
            text = (stdout + stderr).decode("utf-8", "replace")
            m = re.search(pattern, text)
            if rc != 0 or not m:
                raise ToolError("%s: its version output is not understood" % name)
            out.append({"name": name, "version": m.group(1)})
        return out
