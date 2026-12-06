"""One vetted item's move into the approved store (story P1-F5-S1, #142).

`move_record` does the steps of the spec's "One item's move", in this order, and checks before it
acts, so a re-run after a crash picks up where the crash stopped:
  1. read   the drop's map in quarantine, for the file's path (a file) or its tag (an image)
  2. copy   to approved-raw (a file) or approved-docker (an image), unless the approved copy is there
  3. read back, by hash
  4. already there: the same bytes count as "already approved"; other bytes stop the run
  5. record the vetting record plus its `approval`, in approved-raw
  6. index  one entry per hash in the promotions project (a later drop with the same hash adds itself to `seen`)
  7. delete the quarantine copy, last, unless an unvetted drop still lists it (KEEP)
An OpenShift archive set uses steps 5 to 7 from ocp_promote.py, with the public helpers below, for every archive of the set.
Nothing is deleted until the copy, its record and its index entry are in place and checked.

Faults come in two kinds. An `ItemFault` stops this item only (the caller goes on to the next). A
`RunFault` stops the whole run. A Nexus or skopeo failure is a transient fault: it is logged as
`FAULT` and the next run tries again. The vetting job must never import this module.
Python 3.12, standard library only.
"""
import hashlib
import json
import os
import re
import subprocess
from datetime import timezone

import drop_map
import evidence
import image_move
import promo_index
import qrefs
import records
from nexus import NexusError, TooLarge

QRAW, ARAW = "quarantine-raw", "approved-raw"
QDOCKER, ADOCKER = "quarantine-docker", "approved-docker"
# The catalog's product id pattern (catalog-entry.schema.json). An image's name in approved-docker.
PRODUCT_ID = re.compile(r"[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]")
POLICY = {"default": [{"type": "insecureAcceptAnything"}]}  # skopeo needs a trust policy file to run
STEPS = ("copied", "read_back", "key_copied", "recorded", "indexed", "deleted")  # the hook's names


class ItemFault(Exception):
    """This item cannot move. `code` is one of the plan's item faults. The run goes on."""

    def __init__(self, code, detail):
        super().__init__("%s %s" % (code, detail))
        self.code, self.detail = code, detail


class RunFault(Exception):
    """Stop the run now. `code` is APPROVED_DIFFERS (and, in promote.py, the others)."""

    def __init__(self, code, detail, hex12="-"):
        super().__init__("%s %s" % (code, detail))
        self.code, self.detail, self.hex12 = code, detail, hex12


class Rec(dict):
    """A vetting record, with where it was read (`rel`, on the vetting branch) and its file's SHA-256."""
    rel = None
    file_sha256 = None


def canonical(obj):
    """The bytes the job writes for a JSON file: the same layout as gitrepo.write_json."""
    return (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def record_sha256(record):
    """The SHA-256 of the record's file on the vetting branch (what the approver saw)."""
    return getattr(record, "file_sha256", None) or sha(canonical(record))


def hex12(record):
    return record["subject"]["sha256"][:12]


def utc(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Images:
    """skopeo and the blob check, between quarantine-docker and approved-docker, with one auth file."""

    def __init__(self, workdir, qhost, ahost, user, password, certdir=None, run=subprocess.run, connect=None):
        self.qhost, self.ahost, self.certdir, self.run, self.connect = qhost, ahost, certdir, run, connect
        self.authfile = image_move.write_authfile(workdir, [qhost, ahost], user, password)
        self.policy = os.path.join(workdir, "policy.json")
        with open(self.policy, "w", encoding="utf-8") as f:
            json.dump(POLICY, f)

    def quarantine_ref(self, pid, digest):
        return "%s/%s@%s" % (self.qhost, pid, digest)

    def approved_ref(self, pid, digest):
        return "%s/%s@%s" % (self.ahost, pid, digest)

    def approved_tag(self, pid, tag):
        return "%s/%s:%s" % (self.ahost, pid, tag)

    def raw(self, ref, env=None):
        """The manifest bytes at `ref`, or None on a clean "not found". Any other failure is a NexusError.

        `env` is the skopeo child's whole environment; the set mover passes a clean one.
        """
        return image_move.inspect_raw(ref, self.authfile, self.certdir, self.run, env)

    def list_tags(self, repo_ref, env=None):
        """The tags of `host/name`, or [] when the repository is not there."""
        return image_move.list_tags(repo_ref, self.authfile, self.certdir, self.run, env)

    def copy(self, src, dest):
        image_move.copy(src, dest, self.authfile, self.certdir, self.run, self.policy)

    def verify(self, ref, digest):
        return image_move.verify(ref, digest, self.authfile, self.certdir, self.run, self.connect)

    def present(self, ref, digest):
        return image_move.present(ref, digest, self.authfile, self.certdir, self.run, self.connect)


class Ctx:
    """Everything one run's moves share. The keyword names are the ones promote.run passes."""

    def __init__(self, *, mode, writer, images, index, validate_record, validate_entry, approval, run_block,
                 vet_commit, ledger, fresh, read_index, say, now, workdir, hook=None,
                 validate_set=None, catalog_dir=None, oc_release_file=None, run=None):
        self.mode, self.writer, self.images, self.index = mode, writer, images, index
        self.validate_record, self.validate_entry = validate_record, validate_entry
        self.approval, self.run_block, self.vet_commit = approval, run_block, vet_commit
        self.ledger, self.fresh, self.read_index = ledger, fresh, read_index
        self.say, self.now, self.workdir = say, now, workdir
        self.hook = hook or (lambda step: None)
        # Only an OpenShift set needs these (ocp_promote). S1's tests build a Ctx without them, so they default to None.
        self.validate_set, self.catalog_dir, self.oc_release_file, self.run = validate_set, catalog_dir, oc_release_file, run
        self.maps = {}
        self.commits = []  # the index commit after each push this run made
        self._n = 0

    def tmp(self):
        self._n += 1
        return os.path.join(self.workdir, "t%d" % self._n)


def _read_map(ctx, drop):
    if drop not in ctx.maps:
        entry = ctx.ledger.get(drop)
        sums = entry.get("sums_sha256") if isinstance(entry, dict) else None
        if not isinstance(sums, str):
            raise ItemFault("NOT_PROMOTABLE", "the drop has no SHA256SUMS hash in the ledger")
        try:
            ctx.maps[drop] = drop_map.read_drop(ctx.writer, drop, sums)
        except drop_map.MapError as err:
            # The code only: the message can carry a path the DMZ chose.
            raise ItemFault("NOT_PROMOTABLE", "the drop's map in quarantine is not usable (%s)" % err.code)
    return ctx.maps[drop]


def put(ctx, repo, path, src, expect):
    """PUT the file `src`. After any error, look at the path before deciding (an early 409 can look like a reset).

    The bytes are already there: carry on. Other bytes are there: stop the run. Nothing is there: the error stands.
    """
    try:
        ctx.writer.put(repo, path, src)
    except NexusError:
        have = ctx.writer.sha256_of(repo, path)
        if have is None:
            raise
        if have != expect:
            raise RunFault("APPROVED_DIFFERS", "%s already holds other bytes" % repo)


def put_bytes(ctx, repo, path, data):
    """Store `data` at repo/path, then read it back by hash."""
    src = ctx.tmp()
    with open(src, "wb") as f:
        f.write(data)
    try:
        want = sha(data)
        put(ctx, repo, path, src, want)
        if ctx.writer.sha256_of(repo, path) != want:
            raise ItemFault("READBACK_MISMATCH", "%s does not hold the bytes just stored" % repo)
    finally:
        _remove(src)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _load_key(ctx, dm, item):
    """The RPM's vendor key from the drop's evidence: (hex, bytes). Nothing is written.

    The key stays in quarantine. The hex comes from the drop's SHA256SUMS and must equal the SHA-256 of the
    key bytes. This runs before the RPM is copied, so a bad key leaves approved-raw untouched.
    """
    try:
        found = evidence.find(dm, item)
        if "gpg-key" not in found:
            raise ItemFault("NOT_PROMOTABLE", "the drop has no gpg key evidence for this RPM")
        by_q = {q: p for p, q in dm.index.get("evidence", {}).items()}
        key_hex = dm.listed.get(by_q.get(found["gpg-key"]))
        key = evidence.load(ctx.writer, dm, found)["gpg-key"]
    except drop_map.MapError as err:
        if err.code == "MAP_CHANGED":  # the bytes are not the hash SHA256SUMS lists
            raise ItemFault("HASH_MISMATCH", "the gpg key's bytes are not the hash the drop lists")
        raise ItemFault("NOT_PROMOTABLE", "the gpg key evidence is not usable (%s)" % err.code)
    if not isinstance(key_hex, str) or sha(key) != key_hex:
        raise ItemFault("HASH_MISMATCH", "the gpg key's bytes are not the hash the drop lists")
    return key_hex, key


def _write_key(ctx, key_hex, key):
    """Copy the key to approved-raw at sha256/<key hex>/gpg-key.asc. The same bytes there are fine; other bytes stop the run."""
    path = "sha256/%s/gpg-key.asc" % key_hex
    have = ctx.writer.sha256_of(ARAW, path)
    if have is None:
        put_bytes(ctx, ARAW, path, key)
    elif have != key_hex:
        raise RunFault("APPROVED_DIFFERS", "approved-raw already holds another gpg key at the same path")
    ctx.hook("key_copied")


def _entry_for(ctx, record, kind, repo):
    """The index entry for these bytes when one exists for this kind of content in this approved repo, else None.

    A hash names one set of bytes. If the same bytes were approved under another name (another drop's file
    name, or another image repo name), that approved copy is the one to keep.
    """
    entry = ctx.index.read_json(promo_index.entry_path(record["subject"]["sha256"]))
    if not isinstance(entry, dict) or entry.get("kind") != kind:
        return None
    ap = entry.get("approved")
    if not isinstance(ap, dict) or ap.get("repository") != repo or not isinstance(entry.get("size_bytes"), int):
        return None
    return entry


def _move_file(ctx, record):
    """Steps 1 to 4 for a file. Returns (approved, size, gpg key hex or None, qpath, whether it copied now)."""
    sub = record["subject"]
    want = sub["sha256"]
    dm = _read_map(ctx, record["drop"])
    item = next((i for i in dm.items if i.kind == "file" and i.path == sub["drop_path"]), None)
    if item is None:
        raise ItemFault("NOT_PROMOTABLE", "the drop's map has no such file")
    if item.sha256 != want:
        raise ItemFault("HASH_MISMATCH", "the drop's map lists other bytes than the record")
    qpath = item.qpath
    if not re.fullmatch(r"sha256/%s/[^/]+" % want, qpath or ""):
        raise ItemFault("NOT_PROMOTABLE", "the file's quarantine path is not sha256/<hash>/<name>")
    entry = _entry_for(ctx, record, "file", ARAW)
    if entry is not None and entry["approved"].get("path") != qpath:
        # The same bytes were approved under another name. Check that copy by GET, and write no second one.
        other = entry["approved"].get("path")
        if not isinstance(other, str) or ctx.writer.sha256_of(ARAW, other) != want:
            raise RunFault("APPROVED_DIFFERS", "the entry's approved copy is missing or holds other bytes", want[:12])
        if qpath.endswith(".rpm"):
            # This drop's key must be the one the entry already holds. Another key for the same RPM bytes is not
            # approved by the first approval, so the item stops (nothing is written or deleted).
            key_hex, _ = _load_key(ctx, dm, item)
            have = entry.get("gpg_key")
            if not isinstance(have, dict) or have.get("sha256") != key_hex:
                raise ItemFault("NOT_PROMOTABLE", "this drop's gpg key is not the key the approved copy was promoted with")
        return dict(entry["approved"]), entry["size_bytes"], None, qpath, False
    # By GET, not by search: search can lag a PUT.
    have = ctx.writer.sha256_of(ARAW, qpath)
    if have is not None and have != want:
        raise RunFault("APPROVED_DIFFERS", "approved-raw already holds other bytes at the same path", want[:12])
    copied = have is None
    rpm = qpath.endswith(".rpm")
    key_hex, key = _load_key(ctx, dm, item) if rpm else (None, None)
    if copied:
        if not ctx.writer.head(QRAW, qpath):
            raise ItemFault("NOT_PROMOTABLE", "the quarantine copy is gone and approved-raw has none")
        local = ctx.tmp()
        try:
            ctx.writer.download(QRAW, qpath, local)
            if file_sha(local) != want:
                raise ItemFault("HASH_MISMATCH", "the quarantine copy's bytes are not the record's hash; nothing was written")
            size = os.path.getsize(local)
            put(ctx, ARAW, qpath, local, want)
            ctx.hook("copied")
            if ctx.writer.sha256_of(ARAW, qpath) != want:
                raise ItemFault("READBACK_MISMATCH", "the approved copy does not hash to the record's hash")
            ctx.hook("read_back")
        finally:
            _remove(local)
    else:
        size = ctx.writer.size(ARAW, qpath)
    if rpm:
        _write_key(ctx, key_hex, key)
    return {"repository": ARAW, "path": qpath}, size, key_hex, qpath, copied


def _move_image(ctx, record):
    """Steps 1 to 4 for one image platform. Returns (approved, size, None, target for the keep check, whether it copied)."""
    sub, pid = record["subject"], record.get("product_id")
    want = sub["sha256"]
    digest = "sha256:" + want
    tag = want[:16]
    im = ctx.images
    entry = _entry_for(ctx, record, "image", ADOCKER)
    if entry is not None and (entry["approved"].get("ref"), entry["approved"].get("tag")) != (pid, tag):
        # The same manifest was approved under another repo name. Check that copy, and write no second one.
        oref, otag = entry["approved"].get("ref"), entry["approved"].get("tag")
        if not (isinstance(oref, str) and isinstance(otag, str) and PRODUCT_ID.fullmatch(oref)):
            raise RunFault("APPROVED_DIFFERS", "the entry's approved image is not usable", want[:12])
        held = (im.raw(im.approved_tag(oref, otag)), im.raw(im.approved_ref(oref, digest)))
        if any(h is None or sha(h) != want for h in held):
            raise RunFault("APPROVED_DIFFERS", "the entry's approved image is missing or holds another digest", want[:12])
        if not im.present(im.approved_ref(oref, digest), digest):  # the blob HEAD check, as for any approved image
            raise RunFault("APPROVED_DIFFERS", "the entry's approved image is not in approved-docker", want[:12])
        return dict(entry["approved"]), entry["size_bytes"], None, "%s@%s" % (pid, digest), False
    atag, adig, qref = im.approved_tag(pid, tag), im.approved_ref(pid, digest), im.quarantine_ref(pid, digest)
    tag_raw = im.raw(atag)
    # present() looks up by digest only, so the tag is checked here: another digest under it is a stop.
    if tag_raw is not None and sha(tag_raw) != want:
        raise RunFault("APPROVED_DIFFERS", "approved-docker holds another digest under the same tag", want[:12])
    dig_raw = im.raw(adig)
    copied = tag_raw is None and dig_raw is None
    if not copied:
        if tag_raw is None:
            raise ItemFault("READBACK_MISMATCH", "approved-docker has the digest but not the tag")
        if not im.present(adig, digest):
            raise ItemFault("READBACK_MISMATCH", "approved-docker has the tag but not the digest")
        raw = dig_raw if dig_raw is not None else tag_raw
    else:
        raw = im.raw(qref)
        if raw is None:
            raise ItemFault("NOT_PROMOTABLE", "the quarantine image is gone and approved-docker has none")
        if sha(raw) != want:
            raise ItemFault("HASH_MISMATCH", "the quarantine manifest is not the record's digest; nothing was written")
        im.copy(qref, atag)
        ctx.hook("copied")
        im.verify(adig, digest)
        ctx.hook("read_back")
    try:
        size = promo_index.image_size(raw)
    except ValueError:
        raise ItemFault("NOT_PROMOTABLE", "the manifest has no usable sizes")
    return {"repository": ADOCKER, "ref": pid, "tag": tag}, size, None, "%s@%s" % (pid, digest), copied


def _content(record):
    """The fields of a record that say what was vetted and decided. A re-vet may change the rest.

    Not compared: the pipeline, the times, the tool versions, the policy commit and the reports. A change in any
    of these does not change what the approved bytes are or whether they may move.
    """
    decision = record.get("decision")
    return {"subject": record.get("subject"), "drop": record.get("drop"), "record_path": record.get("record_path"),
            "product_id": record.get("product_id"), "checks": record.get("checks"),
            "decision": decision.get("result") if isinstance(decision, dict) else None}


def store_record(ctx, record):
    """Step 5. Returns (the stored record, {path, sha256}). A stored copy from a crashed run is adopted.

    The stored copy keeps the approval its first run made, so a re-run by another person does not
    rewrite who approved it. A re-vet of the same bytes gives a new pipeline, time and tool versions, so only
    the content fields are compared (`_content`). The same content adopts the stored copy. A stored copy
    that is not a valid record stops the run. One with other content stops this item only.
    """
    loc = promo_index.record_location(record)
    bare = {k: v for k, v in record.items() if k != "approval"}
    if ctx.writer.head(ARAW, loc):
        try:
            data = ctx.writer.get(ARAW, loc)
            stored = json.loads(data)
            ctx.validate_record(stored)
            usable = isinstance(stored, dict) and "approval" in stored
        except (ValueError, TooLarge, records.RecordInvalid):
            usable = False
        if not usable:
            raise RunFault("APPROVED_DIFFERS", "the approved record at its path is not a valid record", hex12(record))
        if _content(stored) != _content(bare):
            raise ItemFault("NOT_PROMOTABLE", "the approved record at its path holds other content or another decision than this record")
        return stored, {"path": loc, "sha256": sha(data)}
    stored = dict(bare, approval=ctx.approval(record))
    try:
        ctx.validate_record(stored)
    except records.RecordInvalid as err:
        raise ItemFault("RECORD_INVALID", str(err))
    data = canonical(stored)
    put_bytes(ctx, ARAW, loc, data)
    return stored, {"path": loc, "sha256": sha(data)}


def add_to_index(ctx, record, stored, loc, approved, size, gpg):
    """Step 6. One commit and push when the index changes. A GitError passes through: the run must stop."""
    hx = record["subject"]["sha256"]
    rel = promo_index.entry_path(hx)
    cur = ctx.index.read_json(rel)
    at = utc(ctx.now())
    if cur is None:
        new = promo_index.new_entry(stored, approved, loc, ctx.vet_commit, ctx.run_block, size_bytes=size,
                                    gpg_key_sha256=gpg, promoted_at=at)
    else:
        if cur.get("approved") != approved or cur.get("kind") != record["subject"]["kind"]:
            raise RunFault("APPROVED_DIFFERS", "the index entry names another approved copy", hx[:12])
        new = promo_index.add_seen(cur, record, record_sha256(record), at)
        if new == cur:
            return
    try:
        ctx.validate_entry(new)
    except records.RecordInvalid as err:
        raise ItemFault("RECORD_INVALID", "the index entry would be invalid: %s" % err)
    ctx.index.write_json(rel, new)
    ctx.index.commit_push("promote %s %s from %s (#142)" % (hx[:12], record["subject"]["kind"], record["drop"]))
    ctx.commits.append(ctx.index.head())


def delete_raw(ctx, qpath, want):
    asset = ctx.writer.find_asset(QRAW, qpath)
    if asset is None:
        if ctx.writer.head(QRAW, qpath):
            # Search can lag a PUT. The copy is there, so say so and let the next run delete it.
            raise NexusError("the search does not list the quarantine copy yet; it is kept for the next run")
        return  # already gone
    if asset["checksum"]["sha256"] != want:
        raise ItemFault("HASH_MISMATCH", "the quarantine copy's checksum is not the approved one; kept")
    ctx.writer.delete_asset(asset, QRAW, want)


def _delete_image(ctx, pid, want):
    """Delete the quarantine copy of an image. Returns a note when the registry still answers for it, else None.

    No asset in the search means the copy is gone: step 7 runs only after the approved copy is read back. Nexus
    keeps serving a deleted manifest by digest until its docker cleanup task runs (02:25 UTC), so the registry
    may still answer. That is not a fault, and a red job would have nothing to fix (Ruling AA).
    """
    pattern = re.compile(r"v2/%s/manifests/[^/]+" % re.escape(pid))
    assets = [a for a in ctx.writer.find_by_sha256(QDOCKER, want) if pattern.fullmatch(a["path"])]
    for asset in assets:
        ctx.writer.delete_asset(asset, QDOCKER, want)
    if not assets and ctx.images.raw(ctx.images.quarantine_ref(pid, "sha256:" + want)) is not None:
        return "the quarantine registry may still serve the digest until its 02:25 UTC cleanup"
    return None


def needed_elsewhere(ctx, record, target):
    """The first unvetted drop that lists `target`, or None. The ledger and the verdicts are read again here,
    so a drop loaded since the run began is seen."""
    ledger, verdicts = ctx.fresh()
    return qrefs.needed_by(target, record["drop"], ledger, verdicts, ctx.read_index)


def delete_if_free(ctx, record, target):
    """Delete the quarantine copy unless an unvetted drop lists it (KEEP). Returns (deleted, note).

    `note` is the registry note of `_delete_image`, else None. The purge step (S3) uses `deleted` to tell a
    copy it removed from one it kept.
    """
    other = needed_elsewhere(ctx, record, target)
    if other is not None:
        ctx.say("KEEP", hex12(record), "needed by %s" % other)
        return False, None
    want = record["subject"]["sha256"]
    if record["subject"]["kind"] == "image":
        return True, _delete_image(ctx, record["product_id"], want)
    delete_raw(ctx, target, want)
    return True, None


def delete_quarantine(ctx, record, target):
    """Step 7. Returns the registry note for an image, else None."""
    return delete_if_free(ctx, record, target)[1]


def _check_shape(record):
    sub = record["subject"]
    if sub["kind"] == "image" and not (isinstance(record.get("product_id"), str)
                                       and PRODUCT_ID.fullmatch(record["product_id"])):
        # Before qrefs and skopeo see it: an image's name must be a catalog product id.
        raise ItemFault("RECORD_INVALID", "an image's product id is missing or not a catalog id")


def move_record(ctx, record):
    """Move one record's content into the approved store. Returns the outcome code.

    PROMOTED: copied now. ALREADY_APPROVED: the approved copy was there (a later drop, or a re-run).
    An OpenShift archive never moves alone: its whole set moves through `ocp_promote.run_set`, and only when an
    approver approves it. So a record of that kind reaching here is NOT_PROMOTABLE (P1-F5-S2).
    An item fault is logged and returned as its code.
    A RunFault and a GitError pass through. The caller has already checked that the record may move.
    """
    kind = record["subject"]["kind"]
    if kind == "ocp-archive":
        ctx.say("NOT_PROMOTABLE", hex12(record), "an OpenShift archive moves only as a whole set, and only when an approver approves it")
        return "NOT_PROMOTABLE"
    try:
        _check_shape(record)
        if kind == "image":
            approved, size, gpg, target, copied = _move_image(ctx, record)
        else:
            approved, size, gpg, target, copied = _move_file(ctx, record)
        stored, loc = store_record(ctx, record)
        ctx.hook("recorded")
        add_to_index(ctx, record, stored, loc, approved, size, gpg)
        ctx.hook("indexed")
        note = delete_quarantine(ctx, record, target)
        ctx.hook("deleted")
    except RunFault as err:
        if err.hex12 == "-":
            err.hex12 = hex12(record)  # so the line can be traced to its item
        raise
    except ItemFault as err:
        ctx.say(err.code, hex12(record), err.detail)
        return err.code
    except image_move.VerifyError as err:
        ctx.say(err.code, hex12(record), str(err).split(" ", 1)[1])
        return err.code
    except (NexusError, TooLarge, OSError, ValueError) as err:
        ctx.say("FAULT", hex12(record), "%s: %s" % (type(err).__name__, err))
        return "FAULT"
    code = "PROMOTED" if copied else "ALREADY_APPROVED"
    ctx.say(code, hex12(record), "%s %s from %s%s" % (kind, record.get("product_id") or "-", record["drop"],
                                                       "; " + note if note else ""))
    return code
