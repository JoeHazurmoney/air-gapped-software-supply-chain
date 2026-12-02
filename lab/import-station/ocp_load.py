"""The building blocks of `ocp-load` (story P1-F8-S5, #176).

`ocp-load` loads a bundle's OpenShift archive into target A's registry with oc-mirror, disk to mirror, and
then publishes the cluster files. The parts that `main` calls are each testable alone.

  child_env, mirror_argv, run_mirror   the oc-mirror run: its environment, its command, and its log judged
  redact                               what a failed run's tail may show
  ocp_tags, put_back                   a snapshot of the `ocp/` tags, and the undo after a failed load
  publish                              the cluster files and `load-record.json`, written last
  main                                 the whole step, in the order of the spec's diagram

`main` ends with one JSON record on the last line. Every fault is an `ocp_check.OcpError` with a code from
the spec's table. This file never takes `.import.lock`: the wrapper holds it for the whole container run,
and a second lock here would wait on its own parent. Python 3.12 and the standard library.
"""
import argparse
import base64
import datetime
import glob
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import socket
import subprocess
import sys
import time

import import_bundle
from import_bundle import BundleError, clean
from ocp_check import (OcpError, bundle_facts, catalog_path, catalog_tag, check_cluster_files, check_mapping,
                       check_tool, expected_images, foreign_hosts, mirror_path, parse_sums, plan_images,
                       read_images, store_path)
from store import StoreError

# Phase 1 has one catalog, so it is fixed here. The code takes no catalog option, and the marker is keyed
# by bundle alone.
CATALOG = "ocp-operators"
# Where oc-mirror writes its dry-run mapping and the rebuilt catalog, under `<work>/src/working-dir`. The
# spike measured both (tests/fixtures/ocp/FACTS.yaml), and a test ties them to those facts.
MAPPING_PATH = "dry-run/mapping.txt"
CATALOG_JSON_GLOB = "operator-catalogs/*/*/filtered-catalogs/*/catalog-config/*/catalog.json"
CA_FILE = "lab-ca.crt"   # the lab CA's name in the CA folder, as the closure container finds it
# Free space needed, in tenths of the tars' size: the tar, the extracted working-dir and the cache. Integer
# math, because a float 2.2 can round the need up by one byte.
SPACE_TENTHS = 22
MIRROR_TIMEOUT = 1800
# The only names oc-mirror takes from the job. LC_ALL stays in, as in `ocp_archive.CHILD_ENV`, so the
# child's locale is the job's.
CHILD_ENV = ("PATH", "LANG", "LC_ALL")
TAIL_LINES = 20
TAIL_CHARS = 1000
FOREIGN_SHOWN = 5

_BEARER = re.compile(r"(Bearer\s+)[^\s\"',;]+", re.IGNORECASE)
_AUTH_VALUE = re.compile(r'("auth"\s*:\s*")[^"]*(")')


def child_env(base, home, cafile):
    """What oc-mirror gets: the names in `CHILD_ENV` that `base` has, its own HOME and the registry's CA.

    The job's environment is trimmed on purpose. oc-mirror's built-in cache registry reads every `REGISTRY_*`
    variable as its own setting, and the job holds some. The proxy variables and any token stay out too.
    Go reads the CA from SSL_CERT_FILE. `ocp_promote.child_env` makes the same dict, except that it also
    passes TMPDIR.
    """
    env = {k: base[k] for k in CHILD_ENV if k in base}
    env["HOME"] = home
    env["SSL_CERT_FILE"] = cafile
    return env


def mirror_argv(oc_mirror, work, authfile, registry, dry_run):
    """The oc-mirror command: disk to mirror, from `<work>/src`, into `<registry>/ocp`.

    There is no `--dest-tls-verify`, so TLS is always verified. The dry run adds `--dry-run` and nothing else.
    """
    argv = [oc_mirror, "--v2",
            "-c", os.path.join(work, "isc.yaml"),
            "--from", "file://" + os.path.join(work, "src"),
            "--cache-dir", os.path.join(work, "cache"),
            "--authfile", authfile]
    if dry_run:
        argv.append("--dry-run")
    argv.append("docker://%s/ocp" % registry)
    return argv


def redact(text, secrets):
    """`text` with each secret, its base64 form, the value after `Bearer ` and the value of `"auth": ` blanked.

    An empty secret is skipped: replacing "" would put `***` between every character.
    """
    for secret in secrets:
        if not secret:
            continue
        # The base64 form first. It is what an auth file and a Basic header hold.
        encoded = base64.b64encode(secret.encode("utf-8")).decode("ascii")
        text = text.replace(encoded, "***").replace(secret, "***")
    text = _BEARER.sub(r"\1***", text)
    return _AUTH_VALUE.sub(r"\1***\2", text)


def _text_of(output):
    """`output` as text. A timeout hands back bytes even when the run asked for text, and may hand back None."""
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output


def _tail(output, secrets):
    """The redacted end of `output`: the last lines, joined, cut from the front to `TAIL_CHARS`."""
    lines = redact(output, secrets).strip().splitlines()[-TAIL_LINES:]
    # The end of the tail is where the reason is, so a long tail loses its start.
    return clean(" | ".join(line.strip() for line in lines)[-TAIL_CHARS:], TAIL_CHARS)


def run_mirror(run, argv, env, secrets, allowed, timeout=MIRROR_TIMEOUT):
    """Run oc-mirror and return its combined output.

    `run` is `subprocess.run`, or a stand-in. The log is judged by `ocp_check.foreign_hosts` first, whatever
    the exit code, because target A has no route out: a call to a foreign host makes oc-mirror fail, and
    that is a finding, not a retry. So OCP_FOREIGN_HOST wins over OCP_MIRROR_FAILED, and when the run also
    failed its message ends with the redacted tail. That is the rule `ocp_archive.foreign_hosts` uses in the
    release build, so both sides call the same thing foreign. `allowed` is the registry's `host:port`. Red
    Hat's names pass only as `docker://` image names. The log names an image's registry, not where its
    bytes came from. The enclave's missing route out is what keeps them local.

    Otherwise a non-zero exit, a timeout or a missing binary is OCP_MIRROR_FAILED, and its message is the
    redacted tail of the output (a timeout keeps what oc-mirror had printed by then).
    """
    failed = None   # why the run did not finish well, or None
    try:
        done = run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
        output = done.stdout or ""
        if done.returncode != 0:
            failed = "oc-mirror exited %d" % done.returncode
    except subprocess.TimeoutExpired as err:
        output = _text_of(err.output)
        failed = "oc-mirror did not finish in %d seconds" % timeout
    except OSError as err:
        raise OcpError("OCP_MIRROR_FAILED", "oc-mirror could not run (%s)" % type(err).__name__)
    foreign = foreign_hosts(output.encode("utf-8"), allowed)
    if foreign:
        message = ("oc-mirror's log names %s, which is not allowed"
                   % ", ".join(sorted(foreign)[:FOREIGN_SHOWN]))
        if failed:
            message += " (%s: %s)" % (failed, _tail(output, secrets))
        raise OcpError("OCP_FOREIGN_HOST", message)
    if failed:
        tail = _tail(output, secrets)
        raise OcpError("OCP_MIRROR_FAILED", "%s: %s" % (failed, tail) if tail else failed)
    return output


def ocp_tags(store):
    """`{repo: {tag: (component id, digest)}}` for every repository whose name starts with `ocp/`."""
    return {repo: store.tags(repo) for repo in store.docker_repos() if repo.startswith("ocp/")}


def settled_tags(store, sleep=time.sleep, tries=import_bundle.LAG_TRIES, delay=import_bundle.LAG_DELAY):
    """`ocp_tags` once two reads `delay` seconds apart agree, or the last read after `tries` reads.

    Nexus search lags a write, and `Store.tags` skips an `ocp/` component that has no manifest asset yet,
    so one read right after a push can miss a tag that the run moved or added. The import waits the same
    way (`import_bundle.poll`, with the same tries and delay). `sleep` is for tests.
    """
    last = ocp_tags(store)
    for _ in range(tries - 1):
        sleep(delay)
        again = ocp_tags(store)
        if again == last:
            return again
        last = again
    return last


def _digest_version(tag):
    return tag.startswith(("sha256:", "sha256-"))


def put_back(store, before, after):
    """Undo what a failed load did to the `ocp/` tags. Returns the problems as text, and never raises.

    `before` and `after` are `ocp_tags` snapshots. A tag that moved gets its old digest back. A tag that
    is new is deleted, unless it is a digest version (`sha256:<hex>`, or `sha256-<hex>` with a suffix such
    as `.sig`). A digest-versioned component is never deleted: its content is shared with every other
    bundle that pushed the same image, so removing it could break a load that already worked.
    """
    problems = []
    for repo, tags in after.items():
        for tag, (component_id, digest) in tags.items():
            old = before.get(repo, {}).get(tag)
            try:
                if old is not None:
                    if old[1] != digest:
                        store.tag_image(repo, old[1], tag)
                elif not _digest_version(tag):
                    store.delete_component(component_id)
            except Exception as err:   # one failure must not stop the other repairs
                problems.append("%s:%s was not put back (%s: %s)"
                                % (repo, clean(tag, 80), type(err).__name__, clean(err, 200)))
    return problems


def publish(store, bundle, catalog, folder, names, record):
    """Write the cluster files, then `load-record.json`, to `ocp-cluster/<bundle>/<catalog>/`.

    A file already there with the same SHA-256 is kept, which is how a re-run after a failure between
    publishing and the marker works. A different one is OCP_PUBLISH_FAILED, because `raw-hosted` is
    ALLOW_ONCE. An existing record is kept as it is. The record goes last, so nothing points at the files
    until they are all there. `record` is the published one, with `image_refs`. Returns the paths it
    wrote or kept.
    """
    base = "ocp-cluster/%s/%s" % (bundle, catalog)
    paths = []
    try:
        # Every name and file is checked, and every file read, before the first write: `raw-hosted` is
        # ALLOW_ONCE, so a refusal late in the set must not leave the early files behind.
        files = []
        for name in names:
            local = os.path.join(folder, name)
            if name != os.path.basename(name) or name in ("", ".", ".."):
                raise OcpError("OCP_PUBLISH_FAILED", "the file name %s is not a plain name" % clean(name, 80))
            if os.path.islink(local) or not os.path.isfile(local):
                raise OcpError("OCP_PUBLISH_FAILED", "%s is not a regular file" % clean(name, 80))
            with open(local, "rb") as fh:
                files.append((name, fh.read()))
        for name, data in files:
            paths.append(_put_once(store, "%s/%s" % (base, name), data, clean(name, 80)))
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
        paths.append(_put_once(store, base + "/load-record.json", text.encode("utf-8"), "load-record.json",
                               keep_any=True))
    except (BundleError, StoreError, OSError) as err:
        raise OcpError("OCP_PUBLISH_FAILED", "%s (%s)" % (clean(err, 300), type(err).__name__))
    return paths


def _put_once(store, path, data, label, keep_any=False):
    """Put `data` at `path` unless it is there. The same bytes are kept. Other bytes fail, unless `keep_any`."""
    sha = hashlib.sha256(data).hexdigest()
    found = store.list_raw(path).get(path)
    if found is not None:
        if keep_any or found[1] == sha:
            return path
        raise OcpError("OCP_PUBLISH_FAILED", "%s is already published with other content" % label)
    store.put_raw(path, io.BytesIO(data), sha)
    return path


# ---- the whole step ---------------------------------------------------------------------------------------------

class _Progress:
    """What `main` must clean up or undo, whichever way a run ends."""

    def __init__(self):
        self.pushed = False       # the real oc-mirror run has started, so `ocp/` may have changed
        self.before = None        # the `ocp_tags` snapshot taken before that run
        self.work = None          # the work folder, removed at the end
        self.auth_folder = None   # the folder `store.authfile()` made, removed at the end
        self.secrets = []         # what `redact` blanks in a message
        self.store = None
        self.sleep = time.sleep   # for the settle wait in `_undo`, and replaced by tests


def _undo(progress):
    """Put the `ocp/` tags back as `progress.before` had them. Returns the problems, and never raises.

    The "after" read waits for the search index to settle, so a lagging read cannot hide a moved tag."""
    try:
        return put_back(progress.store, progress.before, settled_tags(progress.store, progress.sleep))
    except Exception as err:
        return ["the tags could not be read to put them back (%s)" % type(err).__name__]


def _clean_up(progress):
    """Remove the work folder and the auth file's folder, whichever way the run ended."""
    for folder in (progress.work, progress.auth_folder):
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _bundle_name(text):
    if not import_bundle.NAME_RE.fullmatch(text):
        raise argparse.ArgumentTypeError("%s is not a bundle name such as target-a-2026.11-4" % clean(text, 80))
    return text


def _text(data, name):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise OcpError("OCP_PLAN_MISMATCH", "%s is not UTF-8 text" % name)


def _same(name, got, want):
    if got != want:
        raise OcpError("OCP_HASH_MISMATCH", "%s does not match its line in BUNDLE-MANIFEST" % name)


def _from_store(call, path, name):
    """What `call(path)` returns. A 404 on a file the manifest names is a bundle that is not what it says."""
    try:
        return call(path)
    except StoreError as err:
        if err.status == 404:
            raise OcpError("OCP_HASH_MISMATCH", "%s is not in the store" % name)
        raise


def _file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _source_file(source, name):
    """The file `--source` holds under `name`, else None."""
    if not source:
        return None
    path = os.path.join(source, name)
    return path if os.path.isfile(path) and not os.path.islink(path) else None


def _journal(state, bundle, moment, tags):
    """Write the tag snapshot to `<state>/ocp-runs/<bundle>-<time>.json`. The folder is 0700 and the file 0600."""
    folder = os.path.join(state, "ocp-runs")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)   # the folder needs its execute bit to be entered, and umask may have cut it
    stem = os.path.join(folder, "%s-%s" % (bundle, moment.strftime("%Y%m%dT%H%M%S%fZ")))
    text = json.dumps({"event": "ocp-load-journal", "bundle": bundle, "started": import_bundle._iso(moment),
                       "tags": tags}, indent=2, sort_keys=True) + "\n"
    number = 1
    while True:
        path = stem + (".json" if number == 1 else "-%d.json" % number)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


def _secrets(password_file, authfile):
    """The password and each `auth` value in the auth file. A file that cannot be read adds nothing."""
    found = []
    try:
        with open(password_file, encoding="utf-8") as fh:
            found.append(fh.read().strip())
    except OSError:
        pass
    try:
        with open(authfile, encoding="utf-8") as fh:
            auths = json.load(fh).get("auths", {})
        found.extend(v["auth"] for v in auths.values() if isinstance(v, dict) and isinstance(v.get("auth"), str))
    except (OSError, ValueError, AttributeError):
        pass
    return [s for s in found if s]


def _check_catalog(store, report, catalog_repo, rebuilt):
    """The rebuilt catalog is served by digest, and by the tags that name it. It is read directly: the IDMS has
    no entry for it, because oc-mirror rebuilt it."""
    wanted = [(catalog_repo, {"digest": rebuilt}), (catalog_repo, {"ref": catalog_tag(rebuilt)})]
    wanted += [(repo, {"ref": tag}) for repo, tag in report.catalog_tags]
    for repo, how in wanted:
        label = "%s@%s" % (repo, how["digest"]) if "digest" in how else "%s:%s" % (repo, how["ref"])
        try:
            got = store.inspect_raw(repo, **how)
        except StoreError:
            raise OcpError("OCP_CATALOG_MISMATCH", "%s is not in the registry" % clean(label, 200))
        if got != rebuilt:
            raise OcpError("OCP_CATALOG_MISMATCH", "%s is not the rebuilt catalog" % clean(label, 200))


def _check_images(store, report, plan, images, catalog_repo, rebuilt, registry):
    """Each planned image is served by the registry under its digest. Returns the `<registry>/<repo>@<digest>` refs."""
    refs = []
    for path, dig in plan:
        if dig == rebuilt and "ocp/" + path == catalog_repo:
            refs.append("%s/%s@%s" % (registry, catalog_repo, dig))
            continue
        hosts = sorted({host for host, p, d in images if p == path and d == dig})
        if not hosts:
            raise OcpError("OCP_PLAN_MISMATCH", "%s is in the plan but not in images.txt" % clean(path, 120))
        repo = mirror_path(report.mirrors, hosts[0], path, registry)
        try:
            got = store.inspect_raw(repo, digest=dig)
        except StoreError:
            raise OcpError("OCP_IMAGE_MISSING", "%s is not in the registry" % clean(repo, 200))
        if got != dig:
            raise OcpError("OCP_IMAGE_MISSING", "%s is served with another hash" % clean(repo, 200))
        refs.append("%s/%s@%s" % (registry, repo, dig))
    return refs


def _steps(args, env, store, run, now, started, say, record, progress):
    """Every step in the order of the spec's diagram. Returns `loaded` or `already-loaded`, or raises."""
    bundle = args.bundle
    imported = os.path.join(args.state, "imported", bundle + ".json")
    loaded_marker = os.path.join(args.state, "ocp-loaded", bundle + ".json")

    # 1. Marker check. Neither answer writes anything.
    if not os.path.isfile(imported):
        raise OcpError("OCP_NOT_IMPORTED", "%s was not imported on this station" % bundle)
    if not args.source and os.path.isfile(loaded_marker):
        try:
            with open(loaded_marker, encoding="utf-8") as fh:
                marker = json.load(fh)
            for key in ("images", "catalog_pinned", "catalog_rebuilt", "cluster_files"):
                record[key] = marker[key]
            say("ALREADY-LOADED " + bundle)
            return "already-loaded"
        except (OSError, ValueError, KeyError, TypeError):
            say("the loaded marker cannot be read, so the load runs again")

    # 2. A work folder a crash left behind would stop `get_raw`, which never writes over a file.
    work = os.path.join(args.scratch, "ocp-load", bundle)
    shutil.rmtree(work, ignore_errors=True)
    progress.work = work
    for name in ("src", "home", "cache"):
        os.makedirs(os.path.join(work, name), mode=0o700)
    os.chmod(work, 0o700)
    if store is None:
        store = import_bundle._make_store(args, env)
    progress.store = store

    # 3. The manifests. bundle-manifest.json is hashed against its own line, so nothing else is trusted first.
    say("CHECK " + bundle)
    base = "bundles/%s/" % bundle
    sums = parse_sums(_text(_from_store(store.read_raw, base + "BUNDLE-MANIFEST", "BUNDLE-MANIFEST"), "BUNDLE-MANIFEST"))
    manifest = _from_store(store.read_raw, base + "bundle-manifest.json", "bundle-manifest.json")
    if "bundle-manifest.json" not in sums:
        raise OcpError("OCP_HASH_MISMATCH", "BUNDLE-MANIFEST has no line for bundle-manifest.json")
    _same("bundle-manifest.json", hashlib.sha256(manifest).hexdigest(), sums["bundle-manifest.json"])

    # 4. What the bundle says, the tool that will read it, and the room it needs.
    facts = bundle_facts(_text(manifest, "bundle-manifest.json"), CATALOG, sums)
    record.update(images=facts["image_count"], catalog_pinned=facts["pinned"], catalog_rebuilt=facts["rebuilt"])
    pinned, rebuilt = facts["pinned"], facts["rebuilt"]
    try:
        with open(args.release_file, encoding="utf-8") as fh:
            release_text = fh.read()
    except OSError:
        release_text = ""
    check_tool(release_text, facts["oc_mirror"])
    try:
        free = int(env["SC_SCRATCH_FREE"]) if env.get("SC_SCRATCH_FREE") else shutil.disk_usage(args.scratch).free
    except (ValueError, OSError):
        raise OcpError("OCP_NO_SPACE", "the free space on the scratch disk cannot be read")
    need = -(-facts["tar_size"] * SPACE_TENTHS // 10)
    if free < need:
        raise OcpError("OCP_NO_SPACE", "the load needs %d bytes of scratch space and %d are free" % (need, free))

    # 5. Small files first, so a bad one stops the run before the big tar is fetched.
    say("DOWNLOAD " + bundle)
    texts = {}
    for name in ("isc.yaml", "images.txt"):
        bundle_path = facts["side"][name]
        found = _source_file(args.source, name)
        if found:
            with open(found, "rb") as fh:
                data = fh.read()
        else:
            data = _from_store(store.read_raw, store_path(bundle, bundle_path), name)
        _same(name, hashlib.sha256(data).hexdigest(), facts["hashes"][bundle_path])
        texts[name] = _text(data, name)
        with open(os.path.join(work, name), "w", encoding="utf-8", newline="") as fh:
            fh.write(texts[name])
    images = read_images(texts["images.txt"])
    if len(expected_images(images, pinned, rebuilt)) != facts["image_count"]:
        raise OcpError("OCP_PLAN_MISMATCH", "images.txt names %d images and the manifest says %d"
                       % (len(expected_images(images, pinned, rebuilt)), facts["image_count"]))
    for bundle_path, _ in facts["tars"]:
        name = posixpath.basename(bundle_path)
        dest = os.path.join(work, "src", name)
        found = _source_file(args.source, name)
        if found:
            shutil.copyfile(found, dest)
            got = _file_sha(dest)
        else:
            got = _from_store(lambda path: store.get_raw(path, dest), store_path(bundle, bundle_path), name)
        _same(name, got, facts["hashes"][bundle_path])

    # 6. The tags as they are now, written down before anything is pushed.
    progress.before = ocp_tags(store)
    try:
        _journal(args.state, bundle, started, progress.before)
    except OSError as err:
        raise BundleError("STORE_DOWN", "", "the journal cannot be written (%s)" % type(err).__name__)

    # 7. The dry run. Nothing is pushed yet, so a fault in it is a refusal.
    authfile = store.authfile()
    progress.auth_folder = os.path.dirname(authfile)
    progress.secrets = _secrets(args.password_file, authfile)
    registry = store.registry
    child = child_env(env, os.path.join(work, "home"), os.path.join(args.ca_dir, CA_FILE))
    say("DRY-RUN " + bundle)
    run_mirror(run, mirror_argv(args.oc_mirror, work, authfile, registry, True), child, progress.secrets, registry)
    working = os.path.join(work, "src", "working-dir")
    try:
        with open(os.path.join(working, *MAPPING_PATH.split("/")), encoding="utf-8") as fh:
            mapping = fh.read()
    except OSError:
        raise OcpError("OCP_PLAN_MISMATCH", "the dry run wrote no mapping")
    check_mapping(mapping, expected_images(images, pinned, rebuilt), registry, rebuilt)

    # 8. The real run. From here the registry may change, so a fault is a failure and the tags are put back.
    progress.pushed = True
    say("MIRROR " + bundle)
    run_mirror(run, mirror_argv(args.oc_mirror, work, authfile, registry, False), child, progress.secrets, registry)

    # 9 to 12. What oc-mirror wrote, and what the registry now serves.
    say("VERIFY " + bundle)
    folder = os.path.join(working, "cluster-resources")
    report = check_cluster_files(folder, registry, images, pinned, rebuilt)
    catalog_repo = "ocp/" + catalog_path(images, pinned)
    _check_catalog(store, report, catalog_repo, rebuilt)
    pattern = os.path.join(glob.escape(working), *CATALOG_JSON_GLOB.split("/"))
    catalogs = []
    for found in sorted(glob.glob(pattern)):
        if not os.path.islink(found):
            with open(found, "rb") as fh:
                catalogs.append(_text(fh.read(), "a catalog.json"))
    plan = plan_images(texts["isc.yaml"], catalogs, images, pinned, rebuilt)
    # `plan_images` proved the plan is the set `images.txt` names, and that set's size was checked against the
    # manifest's `image_count` before the download, so no second count check is needed here.
    refs = _check_images(store, report, plan, images, catalog_repo, rebuilt, registry)
    record["cluster_files"] = list(report.files)

    # 13 and 14. Publish, and then the marker. Both hold the record as printed.
    record["finished"] = import_bundle._iso(now())
    loaded = dict(record, result="loaded", code=None, message=None)
    say("PUBLISH " + bundle)
    publish(store, bundle, CATALOG, folder, report.files, dict(loaded, image_refs=refs))
    try:
        import_bundle._atomic_write(loaded_marker, json.dumps(loaded, indent=2, sort_keys=True) + "\n")
    except OSError as err:
        raise OcpError("OCP_PUBLISH_FAILED", "the loaded marker cannot be written (%s)" % type(err).__name__)
    return "loaded"


def main(argv=None, env=None, store=None, run=subprocess.run, now=None, out=None, sleep=time.sleep):
    """Load a bundle's OpenShift archive into the registry and check it. The exit code is 0 for `loaded`
    and `already-loaded`.

    Options: `--source` (a folder whose files replace the same-named archive files, for tests; it also skips
    the already-loaded check, and everything is still hashed against BUNDLE-MANIFEST), `--state` (/state),
    `--scratch` (/scratch), `--ca-dir` (/ca), `--store-url` (env SC_STORE_URL), `--registry` (SC_REGISTRY),
    `--user` (import), `--password-file` (SC_PASSWORD_FILE, else /run/secrets/tgta-import-password),
    `--oc-mirror` and `--release-file`. The environment also gives SC_HOST (for the record) and
    SC_SCRATCH_FREE (bytes, for tests). `store`, `run`, `now`, `out` and `sleep` are for tests.

    Output: progress lines, then one JSON record as the last line. The wrapper owns `.import.lock`.
    """
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    parser = argparse.ArgumentParser(description="Load a bundle's OpenShift archive into target A's registry.")
    parser.add_argument("bundle", type=_bundle_name)
    parser.add_argument("--source", default=None)
    parser.add_argument("--state", default="/state")
    parser.add_argument("--scratch", default="/scratch")
    parser.add_argument("--ca-dir", default="/ca")
    parser.add_argument("--store-url", default=env.get("SC_STORE_URL"))
    parser.add_argument("--registry", default=env.get("SC_REGISTRY"))
    parser.add_argument("--user", default="import")
    parser.add_argument("--password-file", default=env.get("SC_PASSWORD_FILE", "/run/secrets/tgta-import-password"))
    parser.add_argument("--oc-mirror", default="/usr/local/bin/oc-mirror")
    parser.add_argument("--release-file", default="/usr/local/share/oc-mirror/release")
    args = parser.parse_args(argv)

    started = now()
    record = {"event": "ocp-load", "bundle": args.bundle, "catalog": CATALOG, "result": None, "code": None,
              "message": None, "images": None, "catalog_pinned": None, "catalog_rebuilt": None,
              "cluster_files": [], "started": import_bundle._iso(started), "finished": None,
              "host": env.get("SC_HOST") or socket.gethostname()}
    progress = _Progress()
    progress.sleep = sleep

    def say(text):
        print(text, file=out, flush=True)

    def finish(result, code=None, message=None):
        record["result"], record["code"] = result, code
        record["message"] = None if message is None else clean(redact(message, progress.secrets), 1000)
        if result != "loaded":
            record["finished"] = import_bundle._iso(now())
        say(json.dumps(record))
        return 0 if result in ("loaded", "already-loaded") else 1

    result = code = message = None
    try:
        result = _steps(args, env, store, run, now, started, say, record, progress)
    except KeyboardInterrupt:
        # The run starts under `systemd-run --pty`, so an operator's Ctrl-C is normal. It gets a record, the
        # rollback and the clean-up like any other fault, and is not raised again.
        if progress.pushed:
            code, message = "OCP_MIRROR_FAILED", "interrupted"
        else:
            code, message = "STORE_DOWN", "interrupted"
    except OcpError as err:
        code, message = err.code, err.message
    except BundleError as err:
        # A fault in the import's own helpers, such as a missing store address. After the push it is unexpected.
        if progress.pushed:
            code, message = "OCP_MIRROR_FAILED", "unexpected BundleError after the push"
        else:
            code, message = err.code, err.message
    except Exception as err:
        # The message names the type only: the text of an unexpected fault may hold a path or a header.
        if progress.pushed:
            code, message = "OCP_MIRROR_FAILED", "unexpected %s after the push" % type(err).__name__
        else:
            code, message = "STORE_DOWN", "unexpected %s before the push" % type(err).__name__
    except BaseException:
        _clean_up(progress)   # an exit request or the like: no record, but the credential and the work folder go
        raise
    try:
        if result is None:
            result = "refused"
            if progress.pushed:
                result = "failed"
                problems = _undo(progress)
                if problems:
                    record["cause"] = code
                    code = "OCP_ROLLBACK_INCOMPLETE"
                    message = ("the load failed (%s) and the tags were not all put back: %s"
                               % (record["cause"], "; ".join(problems)))
    finally:
        _clean_up(progress)
    return finish(result, code, message)


if __name__ == "__main__":
    sys.exit(main())
