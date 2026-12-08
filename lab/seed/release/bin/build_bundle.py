"""Build one full bundle from a merged lock (story P1-F6-S2).

The `build-bundle` job runs this. Given a target and a commit of `manifests` `main`, it checks the lock at
that commit, fetches everything the lock names from the approved store, builds the repositories and
proves them, and seals the result as `<root>/<target>-<yyyy.mm>-<n>/`. The work goes in `<name>.partial/`.
It is renamed only at the end, so a half-built bundle is never mistaken for a whole one. A failure leaves
the `.partial` folder for a person to read, then delete. The job never deletes a bundle.

The steps, in order:
1. Guards. A busy window, then too little free memory. Nothing is cloned before these pass.
2. Four clones, with GitLab's job token: `manifests` main (the whole history, so `is_ancestor` works),
   `catalog` main, `promotions` main and `bundles` branch `vetting`. `LOCK_COMMIT` must be on `manifests` main.
3. The lock and the manifest are read at `LOCK_COMMIT` as bytes. `check_lock.check(..., "build")` runs on
   them. Any finding fails the build before a byte is fetched. Then the disk guard runs: the lock's total
   size plus `DISK_MARGIN`. It needs the lock, so it cannot come before the clone of `manifests`.
4. The name is the next free `<target>-<yyyy.mm>-<n>`, counting the records on the `builds` branch of the
   release project and the folders on disk. Skopeo stages blobs in `<partial>/.tmp`.
5. Files, images, vendor metadata and keys are fetched and checked (`fetch.py`).
6. Every lock row that has a `record` gets its vetting record in `vetting/<sha256>.json`.
7. `repos.build_repo` makes each RPM entry a repository.
8. Each `ocp` entry goes to S4's builder, when it is installed (`ocp_archive`, story P1-F6-S4).
9. Proofs (`proofs.py`): dnf reads each repository, and every repository closes against each bootc baseline
   image. A baseline is a bundle image whose config has the label `containers.bootc` = `1`.
10. The manifests, `BUNDLE-MANIFEST`, `sha256sum -c`, the rename, and the build record pushed to the
    `builds` branch with `RELEASE_BOT_TOKEN`.

Extra digests (story P2-F9-S1). The catalog's `catalog/digests.yaml` names the extra algorithms (`sha384`,
`sha512`). After the records are copied, each fetched file is checked against its record's `subject.digests`
(`check_digests`). A file whose record has none is built as before. At the seal, each extra algorithm gets a
`BUNDLE-MANIFEST.<alg>` list, written before `BUNDLE-MANIFEST` so the SHA-256 list covers it. Both are
checked in the folder. With no extra algorithm, no list is written.

Folder names use the lock entry's `catalog` id. Vendor metadata files are kept as `repos/<catalog>/vendor/<name>`,
so every file the lock names is in the bundle. The `.tmp` folder is removed before `BUNDLE-MANIFEST` is written.

Where it goes is not taken from the job's environment (pipeline variables outrank project variables, so a
person who can start a pipeline can set any name). Endpoints, user, CA and project paths come from
`bot.json` (`propose_locks.load_config`), and `bundle.root` and `bundle.min_free_mb` from its `bundle`
block. From the environment the job takes `BUNDLE_TARGET` and `LOCK_COMMIT` (checked first, before anything
is touched), the secrets `NEXUS_PASSWORD`, `RELEASE_BOT_TOKEN` and `CI_JOB_TOKEN`, and GitLab's
`CI_SERVER_URL`, `CI_PROJECT_PATH` and `CI_PIPELINE_URL`. `CI_SERVER_URL` must equal `bot.json`'s address.

`run` returns 0 on success, 1 when the build fails, and 2 for bad input (nothing was touched). Every secret
is blanked out of every line written. `deps` holds the tools, so tests can fake each one. Python 3.12,
standard library plus PyYAML.
"""
import base64
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import approved_index
import bundle_manifest
import check_lock
import digests
import fetch
import gitops
import layers
import lockfile
import naming
import nexus as nx
import oci
import propose_locks
import proofs
import registry as registry_mod
import repos
import resolve
from approved_index import IndexProblem, Records
from build_errors import BuildError

DISK_MARGIN = 10 * 1024 ** 3
TARGET = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
COMMIT = re.compile(r"[0-9a-f]{40}")
_PROJECT_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+")
_PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~^-]*")  # a file name or catalog id that is safe in a path
_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)+")
SECRETS = ("NEXUS_PASSWORD", "RELEASE_BOT_TOKEN", "CI_JOB_TOKEN")
JOB_USER = "gitlab-ci-token"
RECORD_USER = "release-bot"
AUTHOR = "release-bot <release-bot@noreply.vet-git01>"
BASELINE_PREFIX = "usr/lib/sysimage/rpm/"
BASELINE_LABEL = "containers.bootc"
MAX_LINES = 20  # lines logged for one set of findings
TOOLS = (("createrepo_c", ["createrepo_c", "--version"]), ("dnf", ["dnf", "--version"]),
         ("skopeo", ["skopeo", "--version"]))
_POLICY = '{"default": [{"type": "insecureAcceptAnything"}]}\n'


@dataclasses.dataclass
class Deps:
    """What the build calls. The three clients are factories, as in propose_locks.run.

    `git(token, cafile, workdir, user)`, `nexus(url, user, password, cafile)`,
    `registry(host, user, password, cafile)`. `free_mb()` is the memory free on the host, and
    `free_disk(path)` the bytes free on the disk that holds `path`. `ocp_builder` and `ocp_load_set` are
    S4's `ocp_archive.build` and `ocp_archive.load_set`, or None when S4 is not installed. `ocp_tools(registry,
    run)` makes the object `ocp_builder` takes as its `tools` (S4's `ocp_archive.Tools`: the registry's reads and
    the oc-mirror run). When it is None the builder gets the dict of tool versions instead, as a fake one wants.
    """
    git: object
    nexus: object
    registry: object
    run: object
    free_mb: object
    free_disk: object
    ocp_builder: object = None
    ocp_load_set: object = None
    ocp_tools: object = None


class _Failed(Exception):
    """The build failed for these reasons, one line each. Every line starts with its code."""

    def __init__(self, *lines):
        super().__init__("; ".join(lines))
        self.lines = list(lines)


class _Say:
    """Print one line, with every secret blanked out."""

    def __init__(self, secrets):
        self.secrets = [s for s in secrets if s]

    def clean(self, text):
        text = str(text)
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def __call__(self, line):
        print(self.clean(line), flush=True)


def _bad_input(env, cfg):
    """None when the input is fine, else a plain message. Nothing has been touched yet."""
    if not TARGET.fullmatch(env.get("BUNDLE_TARGET") or ""):
        return "BUNDLE_TARGET must be a target name such as target-a: lower-case letters, digits and single hyphens"
    if not COMMIT.fullmatch(env.get("LOCK_COMMIT") or ""):
        return "LOCK_COMMIT must be a full commit: 40 lower-case hex digits"
    if (env.get("CI_SERVER_URL") or "").rstrip("/") != cfg["gitlab_url"]:
        return "CI_SERVER_URL differs from bot.json on release main, so the run was started with a changed value"
    missing = [k for k in SECRETS if not env.get(k)]
    if missing:
        return "missing variables: %s" % ", ".join(missing)
    path = env.get("CI_PROJECT_PATH") or ""
    if not _PROJECT_PATH.fullmatch(path) or ".." in path:
        return "CI_PROJECT_PATH must be a project path such as group/name"
    bundle = cfg.get("bundle")
    if not (isinstance(bundle, dict) and isinstance(bundle.get("root"), str) and bundle["root"]
            and type(bundle.get("min_free_mb")) is int):
        return "bot.json has no usable `bundle` block with `root` and `min_free_mb`"
    return None


def _plain(name, what):
    if not isinstance(name, str) or not _PLAIN_NAME.fullmatch(name):
        raise BuildError("LOCK_STORE_MISMATCH", "the lock has %s %r, which is not a plain name" % (what, name))
    return name


def _write(path, data):
    """Write text as UTF-8 with LF line ends, or bytes exactly as given."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(data)


def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _version(run, argv):
    done = run(argv, capture_output=True, check=False)
    out = done.stdout.decode("utf-8", "replace") if isinstance(done.stdout, bytes) else (done.stdout or "")
    found = _VERSION.search(out)
    if done.returncode != 0 or not found:
        raise ValueError("cannot read the version of %s" % argv[0])
    return found.group(0)


def _rows(lock):
    """Every lock row that names a store item: (entry, kind, row). Kinds: file, metadata, image, ocp-archive."""
    for entry in lock["entries"]:
        for kind, key in (("file", "files"), ("metadata", "metadata"), ("image", "images")):
            for row in entry.get(key) or []:
                yield entry, kind, row
        for row in (entry.get("ocp") or {}).get("archives") or []:
            yield entry, "ocp-archive", row


def _total_size(lock):
    return sum(int(row.get("size") or 0) for _entry, _kind, row in _rows(lock))


def _sha_of(kind, row):
    """The row's item hash: an image row has a digest and no sha256."""
    if kind == "image":
        return row["digest"][len("sha256:"):]
    return row["sha256"]


class _Build:
    """One run's state, and its steps in order."""

    def __init__(self, cfg, env, deps, clock, say):
        self.cfg, self.env, self.deps, self.clock, self.say = cfg, env, deps, clock, say
        self.target = env["BUNDLE_TARGET"]
        self.commit = env["LOCK_COMMIT"]
        self.root = cfg["bundle"]["root"]
        self.run = deps.run
        self.work = None
        self.records = None
        self.index = None
        self.sealed = None    # the build record, once the bundle is sealed
        self.sealed_name = None
        self.partial = None
        self.tmp = None
        self.n_cache = 0
        self.files = []       # manifest file rows
        self.images = []      # the bundle's images: catalog, digest, path, form
        self.metadata = {}    # catalog id -> [{"type", "path"}]
        self.built = {}       # catalog id -> build_repo's answer, for the RPM entries
        self.proofs = []
        self.ocp = {}
        self.tools = {}
        self.extra = []       # the policy's extra digest algorithms

    # ---- Small helpers ----

    @contextlib.contextmanager
    def store_errors(self):
        """A fault from the store is LOCK_STORE_MISMATCH. The text has every secret blanked out."""
        try:
            yield
        except nx.NexusError as err:
            raise BuildError("LOCK_STORE_MISMATCH", self.say.clean(err))

    def _cache(self):
        self.n_cache += 1
        path = os.path.join(self.tmp, "cache%d" % self.n_cache)
        os.makedirs(path)
        return path

    def _path(self, rel):
        return os.path.join(self.partial, *rel.split("/"))

    def _new_path(self, rel):
        """Where `rel` goes in the bundle, with its folder made: Nexus's download does not make one."""
        path = self._path(rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    def _repo_url(self, project):
        return "%s/%s.git" % (self.cfg["gitlab_url"], project)

    # ---- The steps ----

    def go(self):
        started = self.clock()
        self.say("RUN build-bundle %s at %s, started %s" % (self.target, self.commit[:12], started.isoformat()))
        self.guards(started)
        self.work = tempfile.mkdtemp(prefix="bundle-build-")
        try:
            self.with_work(started)
        finally:
            if self.records is not None:
                self.records.close()
            shutil.rmtree(self.work, ignore_errors=True)

    def guards(self, started):
        if naming.in_busy_window(started):
            raise BuildError("BUSY_WINDOW", "it is %s UTC: vetting uses this host's memory in a busy window, or "
                             "within 30 minutes before one. Start at :00 to :14 past the hour" % started.strftime("%H:%M"))
        have, want = self.deps.free_mb(), self.cfg["bundle"]["min_free_mb"]
        if have < want:
            raise BuildError("NO_MEMORY", "%d MB of memory is free and the build needs %d MB" % (have, want))

    def with_work(self, started):
        env, cfg, projects = self.env, self.cfg, self.cfg["projects"]
        job_git = self.deps.git(env["CI_JOB_TOKEN"], cfg["ca_file"], self.work, user=JOB_USER)
        clones = {}
        for key, branch in (("manifests", "main"), ("catalog", "main"), ("promotions", "main"),
                            ("bundles", "vetting")):
            clones[key] = os.path.join(self.work, key)
            job_git.clone(self._repo_url(projects[key]), clones[key], branch)
        manifest_bytes, lock_bytes = self.read_lock(job_git, clones["manifests"])
        catalog = resolve.load_catalog(os.path.join(clones["catalog"], "catalog", "entries"))
        self.extra = self.read_policy(clones["catalog"])
        lock = self.check_lock(job_git, clones, catalog, manifest_bytes, lock_bytes)
        self.disk_guard(lock)
        record_git = self.deps.git(env["RELEASE_BOT_TOKEN"], cfg["ca_file"], self.work, user=RECORD_USER)
        name = self.make_folder(record_git, started)
        client = self.deps.nexus(cfg["nexus_url"], cfg["nexus_user"], env["NEXUS_PASSWORD"], cfg["ca_file"])
        registry = self.deps.registry(cfg["registry_host"], cfg["nexus_user"], env["NEXUS_PASSWORD"], cfg["ca_file"])
        try:
            self.tools = {key: _version(self.run, argv) for key, argv in TOOLS}
            with self.store_errors():
                self.fetch_all(lock, client, registry)
                self.copy_records(lock, client, self.index)
            self.check_digests()
            self.build_repos(lock)
            self.build_ocp(lock, catalog, client, registry)
            self.prove()
        finally:
            close = getattr(registry, "close", None)
            if close is not None:
                close()
        self.seal(lock, lock_bytes, name, started)
        self.sealed_name = name
        self.publish(record_git, name)

    def read_lock(self, git, manifests):
        """Both files at LOCK_COMMIT, as bytes. The commit must be on `manifests` main."""
        try:
            merged = git.is_ancestor(manifests, self.commit, "origin/main")
        except gitops.GitError:
            merged = False  # git does not know the commit at all
        if not merged:
            raise BuildError("NOT_MERGED", "commit %s is not on the main branch of the manifests project" % self.commit)
        try:
            manifest = git.show_bytes(manifests, self.commit, self.target + ".yaml")
        except gitops.NoSuchPath:
            raise BuildError("NOT_MERGED", "there is no manifest %s.yaml at commit %s" % (self.target, self.commit))
        try:
            lock = git.show_bytes(manifests, self.commit, "lockfiles/%s.resolved.yaml" % self.target)
        except gitops.NoSuchPath:
            lock = None
        return manifest, lock

    def check_lock(self, git, clones, catalog, manifest_bytes, lock_bytes):
        """Run S8's check in build mode. Returns the parsed lock. Any finding fails the build."""
        text = None
        findings = []
        if lock_bytes is not None:
            try:
                text = lock_bytes.decode("utf-8")
            except UnicodeDecodeError:
                findings.append(check_lock.Finding("LOCK_STALE", None, "the lock file is not UTF-8 text"))
        records = Records(clones["bundles"])
        try:
            try:
                index = approved_index.load(clones["promotions"], git.head(clones["promotions"]), records)
            except IndexProblem as err:
                raise _Failed(str(check_lock.Finding(err.code, None, err.message)))
            if not findings:
                findings = check_lock.check(manifest_bytes, text, catalog, index, None, "build")
        except BaseException:
            records.close()
            raise
        self.records = records
        self.index = index
        if findings:
            shown = [str(f) for f in findings[:MAX_LINES]]
            if len(findings) > MAX_LINES:
                shown.append("... and %d more" % (len(findings) - MAX_LINES))
            raise _Failed(*shown)
        return lockfile.load(text)

    def disk_guard(self, lock):
        want = _total_size(lock) + DISK_MARGIN
        have = self.deps.free_disk(self.root)
        if have < want:
            raise BuildError("NO_DISK", "%d bytes are free under %s and the build needs %d (the lock's %d plus a margin of %d)"
                             % (have, self.root, want, _total_size(lock), DISK_MARGIN))

    def builds_checkout(self, git, dest):
        """Clone the `builds` branch of the release project into `dest`. Returns (dest, its tip, or None when absent).

        An absent branch holds no records. The branch is then started from main, so a push can create it.
        """
        url = self._repo_url(self.env["CI_PROJECT_PATH"])
        try:
            git.clone(url, dest, "builds")
            return dest, git.head(dest)
        except gitops.GitError as err:
            if "not found in upstream" not in str(err):
                raise
        shutil.rmtree(dest, ignore_errors=True)
        git.clone(url, dest, "main")
        git.checkout_from(dest, "main", "builds")
        return dest, None

    def make_folder(self, record_git, started):
        repo, _tip = self.builds_checkout(record_git, os.path.join(self.work, "builds-read"))
        folder = os.path.join(repo, "builds")
        records = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        name = naming.bundle_name(self.target, started, records, sorted(os.listdir(self.root)))
        partial = os.path.join(self.root, name + ".partial")
        self.tmp = os.path.join(partial, ".tmp")
        os.makedirs(self.tmp)
        self.partial = partial   # set only after the folder is ours: a clash must not blame another build's folder
        self.say("INFO building %s in %s" % (name, self.partial))
        return name

    def fetch_all(self, lock, client, registry):
        policy = os.path.join(self.tmp, "policy.json")
        _write(policy, _POLICY)
        for entry in lock["entries"]:
            cid = _plain(entry["catalog"], "catalog id")
            folder = "repos/%s/Packages" % cid if entry.get("ecosystem") == "rpm" else "raw/%s" % cid
            for row in entry.get("files") or []:
                rel = "%s/%s" % (folder, _plain(row["name"], "file name"))
                fetch.fetch_file(client, row, self._new_path(rel))
                self.add_file(cid, rel, row, row["sha256"], row["size"])
            for row in entry.get("metadata") or []:
                rel = "repos/%s/vendor/%s" % (cid, _plain(row["name"], "metadata file name"))
                fetch.fetch_file(client, row, self._new_path(rel))
                self.add_file(cid, rel, row, row["sha256"], row["size"])
                self.metadata.setdefault(cid, []).append({"type": row["type"], "path": self._path(rel)})
            for row in entry.get("images") or []:
                form = fetch.image_form(registry.inspect_raw(row["store"]["name"], row["digest"]))
                rel = fetch.fetch_image(registry, row, self.partial, cid, form, policy, self.tmp)
                path = self._path(rel)
                self.add_file(cid, rel, row, _hash_file(path), os.path.getsize(path), store_name=row["store"]["name"])
                self.images.append({"catalog": cid, "digest": row["digest"], "path": path, "form": form})
            if entry.get("gpg_key"):
                rel = fetch.fetch_key(client, entry, self.partial)
                # No record: the lock pins the key's sha256, and fetch_key checked it.
                self.add_file(cid, rel, {}, entry["gpg_key"]["sha256"], os.path.getsize(self._path(rel)))

    def add_file(self, cid, rel, row, sha256, size, store_name=None):
        out = {"catalog": cid, "bundle_path": rel, "sha256": sha256, "size": size}
        if row.get("record"):
            out["record"] = "vetting/%s.json" % _sha_of("image" if "digest" in row else "file", row)
        if store_name:
            out["store_name"] = store_name
        self.files.append(out)

    def copy_records(self, lock, client, index):
        """One record per sha256, for every lock row that has a `record`."""
        done = set()
        for _entry, kind, row in _rows(lock):
            if not row.get("record"):
                continue
            sha = _sha_of(kind, row)
            if sha in done:
                continue
            done.add(sha)
            item = index.by_sha256(sha)
            if item is None:
                raise BuildError("RECORD_MISMATCH", "%s is not in the approved index, so its record cannot be checked" % sha)
            fetch.fetch_record(client, row, self._new_path("vetting/%s.json" % sha), item.record.get("sha256"))

    def read_policy(self, catalog_clone):
        """The extra digest algorithms from `catalog/digests.yaml`. A bad file is a failed build."""
        try:
            return digests.parse_policy(os.path.join(catalog_clone, "catalog", "digests.yaml"))
        except digests.DigestError as err:
            raise BuildError("RECORD_MISMATCH", "catalog/digests.yaml: %s: %s" % (err.code, err.detail))

    def check_digests(self):
        """Check each fetched file against the extra digests in its record. Names the file on a mismatch."""
        seen = bare = 0
        for out in self.files:
            if not out.get("record") or out.get("store_name"):
                continue  # no record, or an image: records carry extra digests for files only
            seen += 1
            with open(self._path(out["record"]), encoding="utf-8") as fh:
                subject = json.load(fh).get("subject")
            extra = subject.get("digests") if isinstance(subject, dict) else None
            if not extra:
                bare += 1
                continue
            try:
                digests.check(self._path(out["bundle_path"]), out["sha256"], extra)
            except digests.DigestError as err:
                raise BuildError("RECORD_MISMATCH", "%s does not match its vetting record: %s"
                                 % (out["bundle_path"], "%s: %s" % (err.code, err.detail)))
        if self.extra:
            self.say("INFO %d of %d fetched files have no extra digests in their vetting record" % (bare, seen))

    def build_repos(self, lock):
        for entry in lock["entries"]:
            if entry.get("ecosystem") != "rpm" or not entry.get("files"):
                continue
            cid = entry["catalog"]
            types = (entry.get("channel") or {}).get("errata")
            self.built[cid] = repos.build_repo(self._path("repos/%s" % cid), self.metadata.get(cid, []), types, self.run)
            self.say("INFO repository %s: %d packages, %d advisories" % (
                cid, self.built[cid]["packages"], len(self.built[cid]["advisories"])))

    def build_ocp(self, lock, catalog, client, registry):
        for entry in lock["entries"]:
            if entry.get("ocp") is None:
                continue
            cid = entry["catalog"]
            if self.deps.ocp_builder is None or self.deps.ocp_load_set is None:
                raise BuildError("OCP_BUILDER_FAILED", "P1-F6-S4 not installed: %s needs the OpenShift archive builder" % cid)
            if cid not in catalog or "oc-mirror-client" not in catalog:
                raise BuildError("OCP_BUILDER_FAILED", "the catalog has no entry for %s or for oc-mirror-client" % cid)
            try:
                pin = catalog["oc-mirror-client"]["verification"]["sha256"]
                approved = self.deps.ocp_load_set(client, entry, self.cfg["registry_host"], pin)
                tools = (self.deps.ocp_tools(registry, self.run) if self.deps.ocp_tools is not None
                         else dict(self.tools))
                answer = self.deps.ocp_builder(entry, catalog[cid], approved, self.partial, tools)
            except BuildError:
                raise
            except Exception as err:
                # Any fault in the archive builder is OCP_BUILDER_FAILED, so the job's log names the right stage: a
                # coded error, a Nexus error, a catalog entry without its pin (KeyError), or a CA or conf write (OSError).
                code = getattr(err, "code", None) or ("NEXUS_ERROR" if isinstance(err, nx.NexusError) else type(err).__name__)
                raise BuildError("OCP_BUILDER_FAILED", self.say.clean("%s: %s" % (code, err)))
            try:
                self.ocp[cid] = {key: answer[key] for key in ("namespace", "catalog_digest", "rebuilt_catalog_digest",
                                                              "image_count", "records")}
                self.tools["oc_mirror"] = answer["tools"]["oc_mirror"]
                for row in answer["archives"]:
                    self.files.append({"catalog": cid, "bundle_path": row["bundle_path"], "sha256": row["sha256"],
                                       "size": row["size"]})
            except (KeyError, TypeError) as err:
                raise BuildError("OCP_BUILDER_FAILED", "the builder's answer for %s lacks %s" % (cid, err))

    def proof(self, name, text):
        rel = "proofs/%s.txt" % name
        _write(self._path(rel), text)
        self.proofs.append({"name": name, "result": "pass", "file": rel})

    def prove(self):
        for cid, built in self.built.items():
            res = proofs.dnf_read(self._path("repos/%s" % cid), built["packages"], built["advisories"], self.run,
                                  self._cache())
            self.proof("dnf-read-%s" % cid, res["text"])
        if self.built:
            self.close_over()

    def baselines(self):
        found = []
        for image in self.images:
            if image["form"] != "oci":
                continue  # a Docker v2 image has no OCI config to read, and no bootc image is one
            try:
                config = oci.read_config(image["path"])
            except ValueError as err:
                raise BuildError("CLOSURE_FAILED", "cannot read the config of %s: %s" % (image["digest"], err))
            labels = (config.get("config") or {}).get("Labels")
            if isinstance(labels, dict) and labels.get(BASELINE_LABEL) == "1":
                found.append(image)
        return found

    def close_over(self):
        found = self.baselines()
        if not found:
            raise BuildError("CLOSURE_FAILED", "no bootc baseline image in the bundle")
        repo_dirs = [self._path("repos/%s" % cid) for cid in self.built]
        for image in found:
            label = "%s-%s" % (image["catalog"], image["digest"][len("sha256:"):][:16])
            root = os.path.join(self.tmp, "closure-" + label)
            os.makedirs(root)
            try:
                layers.extract_prefix(image["path"], BASELINE_PREFIX, root, self.run)
                count = layers.baseline_package_count(root, self.run)
                releasever = layers.baseline_releasever(root, self.run)
            except ValueError as err:
                raise BuildError("CLOSURE_FAILED", "the baseline %s: %s" % (image["digest"], err))
            res = proofs.closure(root, releasever, repo_dirs, self.partial, self.run, self._cache())
            self.proof("closure-" + label, "baseline %s: %d packages, release %s\n%s"
                       % (image["digest"], count, releasever, res["text"]))
            shutil.rmtree(root, ignore_errors=True)

    def seal(self, lock, lock_bytes, name, started):
        """Write the manifests and the sums, check them, and rename the folder."""
        bundle = {"name": name, "target": self.target, "created": started.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "lock_commit": self.commit}
        url = self.env.get("CI_PIPELINE_URL") or ""
        if url.startswith(self.cfg["gitlab_url"] + "/") and not re.search(r"\s", url):
            bundle["pipeline_url"] = url
        doc = bundle_manifest.build(bundle, lock, self.files, self.proofs, self.tools, ocp=self.ocp or None,
                                    lock_bytes=lock_bytes)
        bundle_manifest.validate(doc)
        _write(self._path("resolved.yaml"), lock_bytes)
        _write(self._path("bundle-manifest.json"), json.dumps(doc, indent=2, sort_keys=True) + "\n")
        _write(self._path("BUNDLE.md"), bundle_manifest.render_md(doc))
        _write(self._path("BUNDLE.html"), bundle_manifest.render_html(doc))
        shutil.rmtree(self.tmp)
        for alg in sorted(self.extra):  # first: BUNDLE-MANIFEST lists these lists
            bundle_manifest.write_sums(self.partial, alg)
        sums = bundle_manifest.write_sums(self.partial)
        done = self.run(["sha256sum", "-c", "--quiet", bundle_manifest.SUMS_NAME], cwd=self.partial,
                        capture_output=True, check=False)
        if done.returncode != 0:
            raise RuntimeError("sha256sum -c BUNDLE-MANIFEST failed in %s" % self.partial)
        for alg in sorted(self.extra):
            listing = bundle_manifest.sums_name(alg)
            done = self.run([alg + "sum", "-c", "--strict", "--quiet", listing], cwd=self.partial,
                            capture_output=True, check=False)
            if done.returncode != 0:
                raise RuntimeError("%ssum -c %s failed in %s" % (alg, listing, self.partial))
        self.sealed = {"bundle": name, "target": self.target, "state": "sealed",
                       "manifest_sha256": hashlib.sha256(sums.encode("utf-8")).hexdigest(),
                       "lock_commit": self.commit, "total_bytes": doc["totals"]["bytes"],
                       "created": bundle["created"]}
        if "pipeline_url" in bundle:
            self.sealed["pipeline_url"] = bundle["pipeline_url"]
        os.rename(self.partial, os.path.join(self.root, name))
        self.say("OK sealed %s: %d files, %d bytes" % (name, doc["totals"]["files"], doc["totals"]["bytes"]))

    def publish(self, git, name):
        """Add `builds/<name>.json` to the builds branch. The lease refuses a push if the branch moved."""
        repo, tip = self.builds_checkout(git, os.path.join(self.work, "builds-write"))
        _write(os.path.join(repo, "builds", name + ".json"), json.dumps(self.sealed, indent=2, sort_keys=True) + "\n")
        git.commit(repo, "build record: %s" % name, AUTHOR, {})
        git.push_force_with_lease(repo, "builds", tip)
        self.say("OK build record builds/%s.json pushed" % name)


def _store_token(cfg, env):
    """The base64 `user:password` the registry client sends, so a message that carries it is blanked too."""
    user, password = (cfg.get("nexus_user") if isinstance(cfg, dict) else None), env.get("NEXUS_PASSWORD")
    if not user or not password:
        return []
    return [base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")]


def run(cfg, env, deps, clock):
    """Build one bundle. Returns 0, 1 (the build failed) or 2 (bad input: nothing was touched)."""
    say = _Say([env.get(key) for key in SECRETS] + _store_token(cfg, env))
    problem = _bad_input(env, cfg)
    if problem:
        say("ERROR BAD_INPUT %s" % problem)
        return 2
    build = _Build(cfg, env, deps, clock, say)
    try:
        build.go()
    except BuildError as err:
        say("ERROR %s" % err)
    except _Failed as err:
        for line in err.lines:
            say("ERROR %s" % line)
    except gitops.GitError as err:
        say("ERROR GIT %s" % err)
    except Exception as err:  # a fault of the host or a bug: the folder stays for a person to read
        say("ERROR FAILED %s: %s" % (type(err).__name__, err))
    else:
        return 0
    if build.sealed_name:
        say("INFO %s is sealed under %s, but its build record was not pushed" % (build.sealed_name, build.root))
    elif build.partial and os.path.isdir(build.partial):
        say("INFO the build stopped. %s is left for a person to read, then delete" % build.partial)
    return 1


def _free_mb():
    """MemAvailable from /proc/meminfo, in MB."""
    with open("/proc/meminfo", encoding="ascii") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    raise RuntimeError("/proc/meminfo has no MemAvailable")


def _ocp_hooks():
    """S4's builder and loader, or (None, None) while P1-F6-S4 is not installed."""
    try:
        import ocp_archive
    except ImportError:
        return None, None
    return ocp_archive.build, ocp_archive.load_set


def _ocp_tools():
    """S4's `Tools` class, which wraps the build's registry client and runs oc-mirror, or None without S4."""
    try:
        import ocp_archive
    except ImportError:
        return None
    return ocp_archive.Tools


def main(env=None):
    """Glue: read bot.json and the environment, wire the real tools, and run."""
    env = os.environ if env is None else env
    try:
        cfg = propose_locks.load_config(propose_locks.CONFIG_FILE)
    except propose_locks._BadConfig as err:
        print("ERROR BAD_INPUT %s" % err, flush=True)
        return 2
    builder, loader = _ocp_hooks()
    deps = Deps(git=gitops.Git, nexus=nx.Nexus, registry=registry_mod.Registry, run=subprocess.run,
                free_mb=_free_mb, free_disk=lambda path: shutil.disk_usage(path).free,
                ocp_builder=builder, ocp_load_set=loader, ocp_tools=_ocp_tools())
    return run(cfg, env, deps, lambda: datetime.now(timezone.utc))


if __name__ == "__main__":
    sys.exit(main())
