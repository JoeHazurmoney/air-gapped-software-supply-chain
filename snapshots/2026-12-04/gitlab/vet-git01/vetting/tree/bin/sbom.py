"""Run syft, grype and Trivy offline, with limits (story P1-F4-S5).

Each tool runs once per subject (an image platform or an RPM), inside a fresh network namespace
(`unshare --user --map-root-user --net`, mode "unshare"). The job container must reach Nexus,
so it cannot run with no network; the namespace has only a down loopback, so a tool cannot reach
out even if it tried. Mode "switches" leaves the command alone and is the agreed fallback if
`unshare` cannot run. In both modes the tools' own offline switches are set too, and `GOMEMLIMIT`
makes Go collect garbage before the cgroup cap kills the run.

Three kinds of ending, as in S2:
- a tool that exits non-zero, times out or writes bad output marks that subject: `AnalysisFailed`
  with the code SBOM_FAILED, VULN_SCAN_FAILED or SECRET_SCAN_FAILED. It never changes a verdict;
- low memory (checked before every run, and a kernel OOM kill during one), a missing tool,
  an `unshare` that cannot run, or a full disk (under 64 MiB free) is a fault: `NoMemory`, `ToolError` or
  `OSError("NO_SPACE ...")`. The run writes no verdict and the next run tries again;
- a grype that exits 0 but prints no `matches` list is VULN_SCAN_FAILED, never "no findings".

Trivy's JSON is read from its stdout and never written to disk. `reduce_trivy` then keeps only
the rule, category, severity, title, file and line numbers of each secret. Trivy masks the match
and code lines, but no part of a real secret should enter git, so they are dropped.
Python 3.12, standard library only.
"""
import json
import os
import pickle
import re
import shutil
import subprocess

from clamscan import NoMemory, _oom_rose, memory_room_mb, oom_kills
from scan import clean_label
from tools import ToolError
from vuln_db import GRYPE_ENV, clean_env

ANALYSE_TIMEOUT = 1800  # seconds per tool run
LOW_DISK_BYTES = 64 << 20  # "no space left" counts as a full disk only when this little is free
GOMEMLIMIT = "1000MiB"  # Task 1: held syft on the biggest image at 1,001 MB of working memory
SECRETS_KEEP = 1000  # secrets kept in the reduced Trivy JSON; the record keeps fewer (SECRETS_MAX)
MODES = ("unshare", "switches")
UNSHARE = ["unshare", "--user", "--map-root-user", "--net", "--"]
SYFT_SOURCE = re.compile(r"(?:oci-dir|dir):/\S+")  # a layout or a folder; never a flag or a registry
DISTRO = re.compile(r"[a-z]+:[0-9]+")  # name:major, as `--distro` wants it
SYFT_OUT = (("syft", "syft-json", "syft.json"), ("spdx", "spdx-json", "spdx.json"),
            ("cyclonedx", "cyclonedx-json", "cdx.json"))
SOURCE_NAME = re.compile(r"vet-[0-9a-f]{12}")  # what syft calls every subject: no path of this job
SECRET_FIELDS = (("RuleID", str), ("Category", str), ("Severity", str), ("Title", str),
                 ("StartLine", int), ("EndLine", int))


class AnalysisFailed(Exception):
    """A tool failed on one subject. The subject is marked `failed` with `code`; the drop still gets a verdict."""

    def __init__(self, code, detail):
        super().__init__("%s: %s" % (code, detail))
        self.code, self.detail = code, detail


def offline(argv, mode="unshare"):
    """The command to run for `argv`: wrapped in a fresh network namespace, or a copy of it for "switches"."""
    if mode not in MODES:
        raise ValueError("unknown offline mode %r" % (mode,))
    return (UNSHARE if mode == "unshare" else []) + list(argv)


def offline_for(mode):
    """`offline` for one mode, as the one-argument callable `vuln_db.stage` takes."""
    if mode not in MODES:
        raise ValueError("unknown offline mode %r" % (mode,))
    return lambda argv: offline(argv, mode)


# A path of this job must never reach a record, the vetting branch, an artifact or the log. A tool's text can
# name one, so every message goes through scrub_paths. Three forms: an absolute path (even one part,
# like /work, and after a space, `:`, `,` or `=`), a relative path of three or more parts, and a
# relative path that starts with one of the job's own folder names.
_ABS_PATH = re.compile(r"(?<![\w.<>])/[^\s'\"():;,<>]+")
_REL_PATH = re.compile(r"(?<![\w/.<>-])(?:\.{1,2}/)?[\w.@+=-]+(?:/[\w.@+=-]+){2,}")
_JOB_REL = re.compile(r"(?<![\w/.<>-])(?:analyse|analysis|tmp|stage|branch|tools|scan|artifacts|work-[0-9]+)"
                      r"/[^\s'\"():;,<>]*")


def scrub_paths(text, roots=()):
    """`text` with every path of the job replaced by `<path>`.

    A folder named in `roots` goes first, with whatever path follows it. Then every absolute path,
    every relative path of three or more parts, and every relative path under a folder name of the
    job (analyse/, tmp/, stage/, ...). Plain words and two-part names like `linux/amd64` stay.
    """
    text = str(text)
    for root in sorted((r for r in roots if r and r.strip("/")), key=len, reverse=True):
        text = re.sub(re.escape(root.rstrip("/")) + r"(?:/[^\s'\"():;,<>]*)?", "<path>", text)
    text = _ABS_PATH.sub("<path>", text)
    text = _JOB_REL.sub("<path>", text)
    return _REL_PATH.sub("<path>", text)


def source_name(sha256):
    """The name syft gives a subject: `vet-` and the first 12 hex digits of its sha256. Never a path."""
    return "vet-" + sha256[:12]


_PATH_VALUE = re.compile(r"((?:[a-z][a-z0-9-]*:)?)/\S*")


def _neutral(value):
    """`value` with any string that is wholly a path (maybe after `sbom:` or similar) made `<path>`."""
    if isinstance(value, str):
        m = _PATH_VALUE.fullmatch(value)
        return m.group(1) + "<path>" if m else value
    if isinstance(value, list):
        return [_neutral(v) for v in value]
    if isinstance(value, dict):
        return {k: _neutral(v) for k, v in value.items()}
    return value


def neutralise_grype(doc):
    """Remove job paths from the parts of grype's JSON that describe the run: `source` and `descriptor`.

    For `grype sbom:<file>`, `source.target.userInput` is `sbom:` and the SBOM's path, and a
    newer grype also lists its cache folder in `descriptor`. The findings (`matches`) hold
    paths inside the image, never the job's, so they stay as they are. -> True if anything changed.
    Only a string that is wholly a path is replaced, so a base64 field is never cut by accident.
    """
    changed = False
    for key in ("source", "descriptor"):
        if key in doc:
            new = _neutral(doc[key])
            if new != doc[key]:
                doc[key], changed = new, True
    return changed


def _short(raw):
    """A tool's message, safe for a log line: ASCII only, one line, 200 characters."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
    return re.sub(r"[^\x20-\x7e]+", " ", text).strip()[:200]


def _tool_name(argv):
    """The program an argv runs, looking past the unshare wrapper."""
    if argv[:1] == ["unshare"] and "--" in argv:
        argv = argv[argv.index("--") + 1:]
    return os.path.basename(argv[0]) if argv else "a tool"


def guarded_run(run=subprocess.run, min_mb=0, room=memory_room_mb, oom=oom_kills):
    """`run` with a memory check before it and a kill check after it, for any tool that may use a lot.

    There must be `min_mb` of room first, else NoMemory. A kernel OOM kill during the run (either
    OOM counter rose) is NoMemory too, even when the tool printed something. A kill for lack of
    memory is a fault of this host, so it is never a failed subject. Pass this as `run` to
    `vuln_db.stage`, so `grype db import` (peak about 1.4 GB) gets the same check as the scans.
    """
    def guarded(argv, **kw):
        have = room()
        if have < min_mb:
            raise NoMemory("need %d MB, %d MB available" % (min_mb, have))
        before = oom()

        def check():
            if _oom_rose(before, oom()):
                raise NoMemory("%s was killed for lack of memory (the kernel's OOM kill counter rose "
                               "during the run); the next run tries again" % _tool_name(argv))
        try:
            result = run(argv, **kw)
        except subprocess.TimeoutExpired:
            check()
            raise
        check()
        return result
    return guarded


def _sendable(err):
    """`err`, or a RuntimeError that says what it was, when pickle cannot carry `err` across a pipe."""
    try:
        pickle.loads(pickle.dumps(err))
        return err
    except Exception:
        return RuntimeError("%s: %s" % (type(err).__name__, _short(str(err))))


def _child_main(fn, wfd):
    """What the child does: run `fn`, write its answer to the pipe, then end with `os._exit`. Never returns.

    An AnalysisFailed travels as its code and detail. Any other Exception travels as itself, so a fault
    (a full disk, a missing tool) reaches the job as the same fault. Anything else, such as SystemExit or
    a failed write, ends the child with status 1 and no answer. The `finally` makes sure that no error
    can unwind into the job's code, which would run the rest of the job twice.
    """
    status = 1
    try:
        try:
            payload = ("ok", fn())
        except AnalysisFailed as err:
            payload = ("failed", err.code, err.detail)
        except Exception as err:
            payload = ("raised", _sendable(err))
        data = pickle.dumps(payload)
        with os.fdopen(wfd, "wb") as out:
            out.write(data)
        status = 0
    except BaseException:
        pass
    finally:
        os._exit(status)


def run_in_child(fn, code, min_mb=0, room=memory_room_mb, oom=oom_kills, what="the report reader"):
    """Call `fn()` in a short-lived child process -> what it returns. Only its small answer reaches the job.

    Why a child: CPython and glibc keep memory that was freed, so a big parse leaves the job's own
    process large after `del`. The next tool's gate (`min_mb` of room) then fails. The child's memory
    goes back to the kernel when it exits. The child is a fork, so it shares the job's state, tests'
    fakes included, and the job is single-threaded. `fn`'s answer must be picklable.

    There must be `min_mb` of room before the fork, else NoMemory. After it:
    - either OOM counter rose: NoMemory, a fault, even if the child answered (as in `guarded_run`);
    - an AnalysisFailed in the child comes out here with the same code and detail;
    - any other Exception in the child is raised here as itself (or as RuntimeError if it cannot travel);
    - a child that was killed, exited non-zero or sent no readable answer is `AnalysisFailed(code, ...)`.
    """
    have = room()
    if have < min_mb:
        raise NoMemory("need %d MB, %d MB available" % (min_mb, have))
    before = oom()
    rfd, wfd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(rfd)
        _child_main(fn, wfd)  # never returns
    os.close(wfd)
    try:
        with os.fdopen(rfd, "rb") as pipe:
            data = pipe.read()  # read first: an answer over the pipe's size would block the child at exit
    finally:
        status = os.waitpid(pid, 0)[1]
    if _oom_rose(before, oom()):
        raise NoMemory("%s was killed for lack of memory (the kernel's OOM kill counter rose "
                       "during the run); the next run tries again" % what)
    if os.WIFSIGNALED(status):
        raise AnalysisFailed(code, "%s stopped on signal %d" % (what, os.WTERMSIG(status)))
    if os.WEXITSTATUS(status) != 0:
        raise AnalysisFailed(code, "%s exited with status %d" % (what, os.WEXITSTATUS(status)))
    try:
        payload = pickle.loads(data)
        kind = payload[0]
        readable = ((kind == "ok" and len(payload) == 2)
                    or (kind == "failed" and len(payload) == 3 and all(isinstance(x, str) for x in payload[1:]))
                    or (kind == "raised" and len(payload) == 2 and isinstance(payload[1], Exception)))
    except Exception:  # a bad pickle can fail in many ways
        readable = False
    if not readable:
        raise AnalysisFailed(code, "%s sent no answer the job could read" % what)
    if kind == "ok":
        return payload[1]
    if kind == "failed":
        raise AnalysisFailed(payload[1], payload[2])
    raise payload[1]


class _Tool:
    code = None  # what a failed run of this tool is called

    def __init__(self, work, min_mb, mode="unshare", run=subprocess.run, room=memory_room_mb, oom=oom_kills,
                 timeout=ANALYSE_TIMEOUT, free=None):
        """`work` is the job's scratch folder: TMPDIR and Trivy's cache live under it. `min_mb` is
        VET_ANALYSE_MIN_MB. `run`, `room`, `oom` and `free` (bytes free on the scratch disk) are replaced in tests."""
        if mode not in MODES:
            raise ValueError("unknown offline mode %r" % (mode,))
        self.work, self.min_mb, self.mode, self.timeout = work, min_mb, mode, timeout
        self._run = guarded_run(run, min_mb, room, oom)
        self._room, self._oom = room, oom
        self._free = free or (lambda: shutil.disk_usage(self.work).free)

    def _env(self, extra=None):
        tmp = os.path.join(self.work, "tmp")
        os.makedirs(tmp, exist_ok=True)
        # Only PATH, the locale and HOME from the job, so its tokens never reach a tool that reads hostile input.
        env = clean_env(SYFT_CHECK_FOR_APP_UPDATE="false", GOMEMLIMIT=GOMEMLIMIT, TMPDIR=tmp, **GRYPE_ENV)
        env.update(extra or {})
        return env

    def _disk_is_low(self):
        """True if the scratch disk has under LOW_DISK_BYTES free. A tool can print "no space" for other
        reasons (a full tmpfs, a quota, a bad file), and that is its failure, not the host's."""
        try:
            return self._free() < LOW_DISK_BYTES
        except OSError:
            return False

    def _exec(self, argv, extra_env=None):
        """Run one tool -> its CompletedProcess, for exit 0. Failures are described in the module docstring."""
        try:
            r = self._run(offline(argv, self.mode), env=self._env(extra_env), capture_output=True,
                          timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired:
            raise AnalysisFailed(self.code, "%s: no answer after %d seconds" % (argv[0], self.timeout))
        except OSError as err:
            raise ToolError("%s cannot run (%s)" % (argv[0], type(err).__name__))
        err = r.stderr or b""
        if r.returncode != 0:
            if self.mode == "unshare" and err.startswith(b"unshare:"):
                raise ToolError("unshare cannot make a network namespace here: %s" % _short(err))
            if b"no space left on device" in err.lower() and self._disk_is_low():
                raise OSError("NO_SPACE the disk is full while %s ran" % argv[0])
            raise AnalysisFailed(self.code, "%s exited %d: %s" % (argv[0], r.returncode, _short(err)))
        return r


def _remove_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _json_object_file(path):
    """True if the file exists and starts with `{` and ends with `}`. It is not parsed: an SBOM can be 100 MB."""
    try:
        with open(path, "rb") as f:
            head = f.read(64).lstrip()
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 64))
            tail = f.read().rstrip()
    except OSError:
        return False
    return head[:1] == b"{" and tail[-1:] == b"}"


class Syft(_Tool):
    code = "SBOM_FAILED"

    def sbom(self, source, out_dir, name=None):
        """`syft scan <source>` -> {"syft": syft.json, "spdx": spdx.json, "cyclonedx": cdx.json} paths in `out_dir`.

        `source` is `oci-dir:<layout>` or `dir:<folder>`. The syft-json file is only for grype.
        Without a name, syft calls the root package after its source, and that is a folder of this
        job: the SPDX name and namespace, the CycloneDX component and the page's "Image" line would
        all carry it. `name` (`source_name(sha256)`) is given as `--source-name` and `--source-version`
        so the SBOMs hold no job path. The syft-json file still has one, and is removed after grype.
        """
        if not isinstance(source, str) or not SYFT_SOURCE.fullmatch(source):
            raise ValueError("a syft source is oci-dir:<folder> or dir:<folder>")
        if name is not None and not SOURCE_NAME.fullmatch(name):
            raise ValueError("a syft source name is vet- and 12 hex digits")
        flags = ["--source-name", name, "--source-version", name] if name else []
        paths = {kind: os.path.join(out_dir, name) for kind, _, name in SYFT_OUT}
        outs = [x for kind, fmt, _ in SYFT_OUT for x in ("-o", "%s=%s" % (fmt, paths[kind]))]
        for path in paths.values():
            _remove_file(path)  # a file left by an earlier run must not pass for this run's output
        self._exec(["syft", "scan", "-q", source, *flags, *outs])
        for kind, path in paths.items():
            if not _json_object_file(path):
                raise AnalysisFailed(self.code, "syft exited 0 but its %s file is missing, empty or cut off" % kind)
        return paths


class Grype(_Tool):
    code = "VULN_SCAN_FAILED"

    def __init__(self, work, min_mb, db_cache, **kw):
        """`db_cache` is GRYPE_DB_CACHE_DIR: the folder `vuln_db.stage` imported the database into."""
        super().__init__(work, min_mb, **kw)
        self.db_cache = db_cache

    def scan(self, syft_json, distro=None, reduce=None):
        """`grype sbom:<syft-json>` -> {"path": grype.json beside the SBOM, "result": reduce(document)}.

        `distro` is `name:major` for an RPM, which has no os-release of its own. The document must
        have a `matches` list; without one the scan failed, and the subject is not "clean".

        The report is read in a short-lived child process (see `run_in_child`): parsing a big image's
        JSON (209 MB for almalinux-bootc) takes about a gigabyte, and this process would keep much of
        it after the parse. The child loads the file, rewrites it without job paths if needed, and calls
        `reduce(document)`. Only that call's answer comes back, so it must be small and picklable; with
        no `reduce` the result is None. This process never holds the parsed document. An AnalysisFailed
        raised by `reduce` reaches the caller with the same code and detail.
        There must be `min_mb` of room before the child starts, else NoMemory.
        """
        if distro is not None and not DISTRO.fullmatch(distro):
            raise ValueError("a grype distro is name:major, such as almalinux:10")
        out = os.path.join(os.path.dirname(syft_json), "grype.json")
        _remove_file(out)  # a file left by an earlier run must not pass for this run's output
        argv = ["grype", "-q", "sbom:" + syft_json, *(["--distro", distro] if distro else []), "-o", "json=" + out]
        self._exec(argv, {"GRYPE_DB_CACHE_DIR": self.db_cache})
        result = run_in_child(lambda: self._read_report(out, reduce), self.code, self.min_mb, self._room, self._oom,
                              what="the grype report reader")
        return {"path": out, "result": result}

    def _read_report(self, out, reduce):
        """Runs in the child: load `out`, check it, make it neutral on disk, then `reduce` it."""
        try:
            with open(out, "rb") as f:
                doc = json.load(f)
        except (OSError, ValueError, RecursionError):  # ValueError covers bad JSON and bad UTF-8
            raise AnalysisFailed(self.code, "grype exited 0 but its JSON is missing or unreadable")
        if not isinstance(doc, dict) or not isinstance(doc.get("matches"), list):
            raise AnalysisFailed(self.code, "grype exited 0 but its JSON has no matches list")
        if neutralise_grype(doc):  # `source` names the SBOM's path in this job; the file is stored as artifacts
            part = out + ".part"
            with open(part, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            os.replace(part, out)
        return reduce(doc) if reduce else None


class TrivySecrets(_Tool):
    code = "SECRET_SCAN_FAILED"

    def scan(self, oci_dir):
        """`trivy image --input <layout> --scanners secret` -> the reduced Trivy document (see reduce_trivy)."""
        if not isinstance(oci_dir, str) or not oci_dir.startswith("/"):
            raise ValueError("a Trivy input is an absolute folder")
        cache = os.path.join(self.work, "trivy")
        argv = ["trivy", "image", "-q", "--input", oci_dir, "--scanners", "secret", "--offline-scan",
                "--skip-db-update", "--skip-java-db-update", "--skip-version-check",
                "--cache-dir", cache, "-f", "json"]
        try:
            r = self._exec(argv)
        finally:
            # Trivy's cache is a small database of what it saw. It held no token text when we looked,
            # but it has nothing we need: each run starts cold. Remove it so no scan's data outlives it.
            shutil.rmtree(cache, ignore_errors=True)
        try:
            doc = json.loads(r.stdout.decode("utf-8"))
        except (ValueError, RecursionError):  # ValueError covers bad JSON and bad UTF-8
            raise AnalysisFailed(self.code, "trivy exited 0 but did not print JSON")
        if not isinstance(doc, dict) or "SchemaVersion" not in doc or "ArtifactName" not in doc:
            raise AnalysisFailed(self.code, "trivy exited 0 but its JSON is not a Trivy report")
        return reduce_trivy(doc)


def _field(value, kind):
    if kind is int:
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    return clean_label(value) if isinstance(value, str) else None


def reduce_trivy(doc):
    """A Trivy report with only what a reviewer needs from each secret, in Trivy's own shape.

    Each secret keeps RuleID, Category, Severity, Title, StartLine and EndLine; its file stays as
    the Target of the result that holds it. `Match`, `Code`, the layer and every other field are
    dropped. Results with no secret are dropped. A value of the wrong type becomes None, and text
    is cut and cleaned of control characters, so a hostile image cannot fill the file or the page.
    At most SECRETS_KEEP secrets are kept, and `Truncated` says if more were found.
    """
    out = {"SchemaVersion": doc.get("SchemaVersion") if isinstance(doc.get("SchemaVersion"), int) else None,
           "ArtifactName": _field(doc.get("ArtifactName"), str), "Results": []}
    kept = 0
    for result in doc.get("Results") if isinstance(doc.get("Results"), list) else []:
        secrets = result.get("Secrets") if isinstance(result, dict) else None
        reduced = []
        for s in secrets if isinstance(secrets, list) else []:
            if not isinstance(s, dict):
                continue
            if kept >= SECRETS_KEEP:
                out["Truncated"] = True
                break
            reduced.append({name: _field(s.get(name), kind) for name, kind in SECRET_FIELDS})
            kept += 1
        if reduced:
            out["Results"].append({"Target": _field(result.get("Target"), str), "Class": "secret", "Secrets": reduced})
    return out
