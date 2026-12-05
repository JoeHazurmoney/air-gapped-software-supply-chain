"""Tests for bin/ocp_promote.py, the OpenShift set mover of the promotion job (story P1-F5-S2, #147).

Nexus, skopeo, git and oc-mirror are fakes held by one `OcpWorld`. The archives are tiny tars. No network and no
real oc-mirror: the fake pushes the images the acquisition record lists into the fake approved-docker.

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import ocp_isc  # noqa: E402
import ocp_promote  # noqa: E402
import test_promote as tp  # noqa: E402  (the module, so its tests are not collected twice)

PID = "ocp-operators"
DROP = "drop-20261127-40-ocp"
DROP2 = "drop-20261127-41-ocp"
FOLDER = "content/ocp/%s" % PID
CATALOG = "registry.redhat.io/redhat/redhat-operator-index"
BUNDLE = "registry.redhat.io/compliance/file-integrity-bundle"
UBI = "registry.access.redhat.com/ubi10/ubi-minimal"
SET_VALID = tp.jsonschema.Draft202012Validator(json.loads(tp.SET_SCHEMA))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tar_of(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def index_manifest(n):
    """A manifest list, which Images.verify and present refuse. Only the raw bytes can check it."""
    doc = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
           "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "size": 100 + n,
                          "digest": "sha256:" + sha(b"child %d" % n), "platform": {"architecture": "amd64", "os": "linux"}}]}
    return json.dumps(doc, sort_keys=True).encode()


class OcpWorld(tp.World):
    """The S1 world plus a catalog with an OpenShift entry, a release file and a fake oc-mirror."""

    def __init__(self, test):
        super().__init__(test)
        self.cat_entry = {
            "id": PID, "ecosystem": "ocp",
            "source": {"oc_mirror_version": "4.22.22",
                       "operators": {"catalog": CATALOG + ":v4.22@sha256:" + sha(b"pinned index"),
                                     "packages": [{"name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"}]},
                       "additional_images": [UBI + ":10.3-1@sha256:" + sha(index_manifest(1))]}}
        self.tarball = sha(b"oc-mirror tarball")
        self.release_file = os.path.join(self.tmp, "oc-mirror-release")
        self.write_release("4.22.22", self.tarball)
        self.put_catalog()
        self.oc_mirror = self.fake_oc_mirror
        self.mirror_calls, self.isc_seen, self.auth_seen, self.mirror_dirs = [], [], [], []
        self.mirror_exit, self.mirror_timeout, self.skip_push, self.write_resources = None, False, set(), True
        self.names = []
        # What the DMZ recorded (content[]) and what oc-mirror really pushes for it.
        self.pinned = sha(b"pinned index")
        # The filtered copy oc-mirror pushes is an OCI index with child manifests of its own (live: 4), and they are
        # pushed too. Without `_children` the copy and its children would look like five top-level copies.
        kids = [tp.manifest(10 + i) for i in range(4)]
        filtered = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                    "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "size": 10 + i,
                                   "digest": "sha256:" + sha(k), "platform": {"architecture": "amd64", "os": "linux"}}
                                  for i, k in enumerate(kids)]}
        self.images = [
            {"source": BUNDLE, "data": tp.manifest(1), "sig": True},
            {"source": UBI, "data": index_manifest(1), "sig": False},
            {"source": CATALOG, "digest": "sha256:" + self.pinned, "data": None, "sig": False},   # the pinned index: never pushed
            {"source": CATALOG, "digest": "sha256:" + sha(b"child"), "data": None, "sig": False}, # its child: never pushed
            {"source": CATALOG, "data": json.dumps(filtered, sort_keys=True).encode(), "sig": False}]  # the filtered copy
        self.images += [{"source": CATALOG, "data": k, "sig": False} for k in kids]               # its children
        for img in self.images:
            if "digest" not in img:
                img["digest"] = "sha256:" + sha(img["data"])
        self.cat_entry["source"]["additional_images"] = [UBI + ":10.3-1@" + self.images[1]["digest"]]

    # ---- the catalog and the tool
    def put_catalog(self):
        self.remote["catalog"]["catalog/entries/%s.yaml" % PID] = yaml.safe_dump(self.cat_entry)
        self.remote["catalog"]["catalog/entries/oc-mirror-client.yaml"] = yaml.safe_dump(
            {"id": "oc-mirror-client", "ecosystem": "raw", "verification": {"method": "sha256", "sha256": self.tarball}})

    def write_release(self, release, tarball):
        with open(self.release_file, "w", encoding="utf-8") as f:
            f.write("release=%s\ntarball_sha256=%s\n" % (release, tarball))

    def fake_oc_mirror(self, argv, stdout=None, stderr=None, env=None, timeout=None, **kw):
        self.mirror_calls.append({"argv": list(argv), "env": env, "timeout": timeout})
        isc_path = argv[argv.index("-c") + 1]
        src = argv[argv.index("--from") + 1].removeprefix("file://")
        auth = argv[argv.index("--authfile") + 1]
        ns = argv[-1].removeprefix("docker://").partition("/")[2]
        with open(isc_path, encoding="utf-8") as f:
            self.isc_seen.append(f.read())
        job_tmp = os.path.dirname(os.path.dirname(auth))
        self.auth_seen.append(sorted(os.path.join(r, n) for r, _, names in os.walk(job_tmp) for n in names if "auth" in n))
        self.mirror_dirs.append(os.path.dirname(src))
        if self.mirror_timeout:
            raise subprocess.TimeoutExpired(argv, timeout)
        if self.mirror_exit:
            return subprocess.CompletedProcess(argv, self.mirror_exit, b"error: login failed for password %s\n" % tp.PW.encode(), b"")
        if not set(self.names) <= set(os.listdir(src)):
            return subprocess.CompletedProcess(argv, 1, b"error: an archive is missing\n", b"")
        store = self.repos["approved-docker"]
        for img in self.images:
            if img["data"] is None or img["digest"] in self.skip_push:
                continue
            base = "v2/%s/%s/manifests/" % (ns, img["source"].split("/", 1)[1])
            tags = ["sha256-" + img["digest"].removeprefix("sha256:")] + (
                ["sha256-" + img["digest"].removeprefix("sha256:") + ".sig"] if img["sig"] else [])
            for tag in tags:
                if base + tag in store:
                    return subprocess.CompletedProcess(argv, 1, b"denied: tag exists, overwrite refused\n", b"")
            store[base + tags[0]] = img["data"]
            if img["sig"]:
                store[base + tags[1]] = b'{"signature": "for %s"}' % img["digest"].encode()
        if self.write_resources:
            folder = os.path.join(src, "working-dir", "cluster-resources")
            os.makedirs(folder, exist_ok=True)
            for name, text in (("idms-oc-mirror.yaml", "kind: ImageDigestMirrorSet\n"), ("cs-index.yaml", "kind: CatalogSource\n")):
                with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                    f.write(text)
        self.events.append(("MIRROR", ns))
        return subprocess.CompletedProcess(argv, 0, b"done\n", b"")

    # ---- a set in quarantine
    def isc(self):
        return ocp_isc.build_isc(self.cat_entry)

    def archive_bytes(self, n, isc=None, with_isc=True):
        files = {"docker/registry/v2/blobs/blob-%d" % i: b"blob %d" % i for i in range(1)}
        files["docker/registry/v2/blobs/own-%d" % n] = b"archive %d" % n
        if n == 0 and with_isc:
            doc = dict(isc if isc is not None else self.isc(), generatedBy="oc-mirror")  # oc-mirror adds its own fields
            files["working-dir/isc_pinned_20261127.yaml"] = yaml.safe_dump(doc).encode()
        return tar_of(files)

    def add_set(self, drop=DROP, n=2, acq_archives=None, isc=None, with_isc=True, decision="approval", verdict="passed",
                set_hashes=None, acq_content=None):
        """An OpenShift drop with `n` archives, its acquisition record and one vetting record per archive."""
        data = {"mirror_%06d.tar" % (i + 1): self.archive_bytes(i, isc, with_isc) for i in range(n)}
        self.names = sorted(data)
        content = {"%s/%s" % (FOLDER, name): blob for name, blob in data.items()}
        archives = [{"name": name, "sha256": sha(blob), "size_bytes": len(blob)} for name, blob in sorted(data.items())]
        acq = {"ecosystem": "ocp", "product_id": PID, "drop_path": FOLDER,
               "archives": archives if acq_archives is None else acq_archives,
               "content": [{"image": img["source"] + "@" + img["digest"], "digest": img["digest"]} for img in self.images]
               if acq_content is None else acq_content}
        self.add_drop(drop, content, {"ocp/%s" % PID: acq})
        hashes = [a["sha256"] for a in archives]
        listed = [{"path": "%s/%s" % (FOLDER, a["name"]), "sha256": a["sha256"]} for a in archives]
        recs = []
        for a in archives:
            rec = tp.make_record(drop, a["sha256"], "%s/%s" % (FOLDER, a["name"]), product_id=PID, kind="ocp-archive",
                                 item_path=FOLDER, decision=decision, verdict=verdict, record_path="records/ocp/%s.json" % PID)
            rec["subject"]["set"] = listed
            self.add_record(rec)
            recs.append(rec)
        self.vetted(drop)
        self.set_hashes = hashes
        self.set12 = ocp_isc.set12(hashes)
        self.ns = "ocp/" + self.set12
        self.qpaths = ["sha256/%s/%s" % (a["sha256"], a["name"]) for a in archives]
        return recs

    def qdeletes(self):
        return [e for e in self.events if e[0] == "DELETE"]

    def mutating(self):
        return [e for e in self.events if e[0] in ("PUT", "PUSH", "DELETE") or e[0] == "MIRROR"]

    def set_json(self, ns=None):
        return json.loads(self.repos["approved-raw"][(ns or self.ns) + "/set.json"])


class OcpBase(tp.Base):
    def setUp(self):
        self.w = OcpWorld(self)

    def flow(self):
        """auto lists the waiting set, approve moves it, as two pipeline jobs do."""
        rc, out = self.w.run("auto")
        self.assertEqual(rc, 0, out)
        return self.w.run("approve")

    def direct(self, recs, mode="approve"):
        job, ctx = self.w.job("approve")
        job.who = {"login": "approver", "id": 5}
        self.job, self.ctx = job, ctx
        return ocp_promote.run_set(ctx, recs, mode)

    def lines(self):
        return [(l["code"], l["detail"]) for l in self.job.rep.lines]


class WholeSetTests(OcpBase):
    def test_whole_set_moves(self):
        w = self.w
        recs = w.add_set()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("PROMOTED"), 2, out)
        # The order: oc-mirror, the set's files, every record, every index entry, every delete.
        events = [e for e in w.events if e[0] != "HOOK"]
        self.assertEqual(events[0], ("MIRROR", w.ns))
        self.assertEqual("".join({"MIRROR": "M", "PUT": "P", "PUSH": "I", "DELETE": "D"}[e[0]] for e in events), "MPPPPPPIIDD")
        puts = [e[2] for e in events if e[0] == "PUT"]
        self.assertEqual(puts[0], w.ns + "/isc.yaml")
        self.assertEqual(puts[3], w.ns + "/set.json")
        self.assertTrue(all(p.startswith("records/") for p in puts[4:]), puts)
        self.assertEqual([e[1:] for e in w.events if e[0] == "HOOK"], [("copied",), ("read_back",), ("recorded",), ("indexed",), ("deleted",)])
        # The images are in approved-docker; MATCH for each answering image (the filtered index and its 4 children
        # too), EXEMPT for the two that never could.
        self.assertEqual(out.count("MATCH "), 7, out)
        self.assertEqual(out.count("EXEMPT"), 2, out)
        self.assertIn("MATCHED", out)
        # set.json
        doc = w.set_json()
        self.assertEqual(list(SET_VALID.iter_errors(doc)), [])
        self.assertEqual((doc["set12"], doc["namespace"], doc["product_id"], doc["drop"], doc["oc_mirror_version"]),
                         (w.set12, w.ns, PID, DROP, "4.22.22"))
        self.assertEqual(doc["pipeline"], {"project": "supply-chain/vetting", "id": 77, "url": "https://git.lab/p/77", "job_id": 901})
        self.assertEqual([a["sha256"] for a in doc["archives"]], sorted(w.set_hashes))
        self.assertEqual(doc["isc"]["sha256"], sha(w.repos["approved-raw"][w.ns + "/isc.yaml"]))
        self.assertEqual([r["path"] for r in doc["cluster_resources"]],
                         [w.ns + "/cluster-resources/cs-index.yaml", w.ns + "/cluster-resources/idms-oc-mirror.yaml"])
        # Records, index entries and quarantine.
        for rec in recs:
            hx = rec["subject"]["sha256"]
            entry = w.entry(hx)
            self.assertEqual(list(tp.ENTRY_VALID.iter_errors(entry)), [], entry)
            self.assertEqual(entry["approved"], {"repository": "approved-docker", "namespace": w.ns, "set_json": w.ns + "/set.json"})
            self.assertEqual(entry["kind"], "ocp-archive")
            self.assertEqual(entry["approval"]["approved_by"], {"login": "approver", "id": 5})
        self.assertEqual(sorted(e["size_bytes"] for e in map(w.entry, w.set_hashes)),
                         sorted(a["size_bytes"] for a in doc["archives"]))
        self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 2)
        for q in w.qpaths:
            self.assertNotIn(q, w.repos["quarantine-raw"])
        self.assertEqual(len(w.mirror_calls), 1)
        self.assertEqual(w.report()["faults"], 0)
        self.assertTrue(w.report()["promoted"])

    def test_one_failed_archive_stops_the_set(self):
        w = self.w
        recs = w.add_set()
        recs[1] = dict(recs[1], verdict="rejected")
        code = self.direct(recs)
        self.assertEqual(code, "NOT_PROMOTABLE")
        self.assertIn("SET_INCOMPLETE", self.lines()[-1][1])
        self.assertEqual(w.mutating(), [])
        self.assertEqual(w.mirror_calls, [])
        # A blocked decision on one archive does the same.
        recs = w.add_set(DROP2)
        recs[0] = dict(recs[0], decision={"result": "blocked", "reasons": [], "policy_commit": tp.POLICY})
        self.assertEqual(self.direct(recs), "NOT_PROMOTABLE")
        self.assertEqual(w.mutating(), [])

    def test_missing_record_is_set_incomplete(self):
        w = self.w
        recs = w.add_set()
        self.assertEqual(self.direct(recs[:1]), "NOT_PROMOTABLE")
        self.assertIn("SET_INCOMPLETE", self.lines()[-1][1])
        self.assertEqual(w.mutating(), [])

    def test_archives_must_equal_acquisition_record(self):
        w = self.w
        for label in ("one missing", "one extra"):
            with self.subTest(label):
                w2 = self.w = OcpWorld(self)
                real = w2.add_set()  # only to learn the archives' hashes
                listed = [{"name": "mirror_%06d.tar" % (i + 1), "sha256": r["subject"]["sha256"], "size_bytes": 1}
                          for i, r in enumerate(real)]
                bad = listed[:1] if label == "one missing" else listed + [{"name": "mirror_000003.tar", "sha256": "e" * 64, "size_bytes": 1}]
                recs = w2.add_set(acq_archives=bad)
                code = self.direct(recs)
                self.assertEqual(code, "NOT_PROMOTABLE")
                self.assertIn("SET_INCOMPLETE", self.lines()[-1][1])
                self.assertEqual(w2.mutating(), [])
                self.assertEqual(w2.mirror_calls, [])

    def test_wrong_archive_hash(self):
        w = self.w
        recs = w.add_set()
        w.repos["quarantine-raw"][w.qpaths[1]] = b"other bytes than the record hashes"
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("HASH_MISMATCH", out)
        self.assertEqual(w.mirror_calls, [])  # raised before oc-mirror ran
        self.assertEqual([e for e in w.mutating()], [])

    def test_version_mismatch(self):
        for label, release, tarball in (("another version", "4.22.21", None), ("another tarball", None, "d" * 64)):
            with self.subTest(label):
                w = self.w = OcpWorld(self)
                w.write_release(release or "4.22.22", tarball or w.tarball)
                recs = w.add_set()
                self.assertEqual(self.direct(recs), "FAULT")
                self.assertIn("VERSION_MISMATCH", self.lines()[-1][1])
                self.assertEqual(w.mirror_calls, [])
                self.assertEqual(w.mutating(), [])

    def test_mirror_failure_is_mirror_failed(self):
        for label in ("exit", "timeout"):
            with self.subTest(label):
                w = self.w = OcpWorld(self)
                recs = w.add_set()
                if label == "exit":
                    w.mirror_exit = 3
                else:
                    w.mirror_timeout = True
                self.assertEqual(self.direct(recs), "FAULT")
                detail = self.lines()[-1][1]
                self.assertTrue(detail.startswith("MIRROR_FAILED"), detail)
                self.assertNotIn(tp.PW, detail)
                self.assertEqual(w.mutating(), [])
                self.assertEqual([p for p in w.repos["approved-raw"]], [])

    def test_missing_digest_stops_before_any_write(self):
        w = self.w
        w.add_set()
        w.skip_push = {w.images[0]["digest"]}
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("READBACK_MISMATCH", out)
        self.assertIn("DIGEST_MISSING", out)
        self.assertEqual([e for e in w.events if e[0] in ("PUT", "PUSH", "DELETE")], [])
        self.assertEqual(w.approved_files(), [])
        self.assertEqual(w.remote["index"], {})

    def test_extra_images_are_listed(self):
        w = self.w
        w.add_set()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        doc = w.set_json()
        self.assertEqual(len(doc["extra"]), 1)  # the bundle's .sig tag
        extra = doc["extra"][0]
        self.assertTrue(extra["approved_ref"].startswith("%s/%s/compliance/file-integrity-bundle@sha256:" % (tp.AHOST, w.ns)), extra)
        self.assertEqual(extra["approved_ref"].split("@")[1], extra["digest"])
        self.assertNotIn(extra["digest"], [i["digest"] for i in doc["images"]])
        # The catalog image: the pinned digest is recorded, the filtered copy is the one that answers.
        cat = next(i for i in doc["images"] if i["source"] == CATALOG and "pushed_digest" in i)
        self.assertEqual(cat["digest"], "sha256:" + w.pinned)
        self.assertEqual(cat["pushed_digest"], w.images[4]["digest"])
        self.assertTrue(cat["approved_ref"].endswith("@" + w.images[4]["digest"]))
        # The bundle, the ubi index, the pinned catalog index, its filtered copy and the copy's 4 children; the pinned child is left out.
        self.assertEqual(len(doc["images"]), 8)

    def test_index_manifest_checked_by_raw_bytes(self):
        w = self.w
        w.add_set()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)  # the ubi image is a manifest list, and it passes
        self.assertTrue(any(i["source"] == UBI for i in w.set_json()["images"]))
        self.assertTrue(any(c[1] == "inspect" for c in w.skopeo_calls))
        # One changed byte in a manifest list is a miss.
        ref = "%s/%s/ubi10/ubi-minimal@%s" % (tp.AHOST, w.ns, w.images[1]["digest"])
        data = w.images[1]["data"]
        content = [{"image": UBI + "@" + w.images[1]["digest"], "digest": w.images[1]["digest"]}]
        ok = {ref: data}
        ocp_promote.check_digests(content, w.ns, ok.get, tp.AHOST)
        with self.assertRaises(ocp_promote.SetFault) as cm:
            ocp_promote.check_digests(content, w.ns, {ref: data[:-2] + b"X}"}.get, tp.AHOST)
        self.assertEqual((cm.exception.code, cm.exception.item_code), ("DIGEST_MISSING", "READBACK_MISMATCH"))

    def test_isc_mismatch_with_archive_stops_the_set(self):
        w = self.w
        other = json.loads(json.dumps(w.isc()))
        other["mirror"]["operators"][0]["packages"][0]["channels"][0]["maxVersion"] = "9.9.9"
        w.add_set(isc=other)
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("NOT_PROMOTABLE", out)
        self.assertIn("ISC_MISMATCH", out)
        self.assertEqual(w.mirror_calls, [])
        self.assertEqual(w.mutating(), [])

    def test_archive_without_pinned_isc_is_a_mismatch(self):
        w = self.w
        recs = w.add_set(with_isc=False)
        self.assertEqual(self.direct(recs), "NOT_PROMOTABLE")
        self.assertIn("ISC_MISMATCH", self.lines()[-1][1])
        self.assertEqual(w.mirror_calls, [])

    def test_isc_built_from_catalog_main_not_commit(self):
        w = self.w
        recs = w.add_set()
        self.assertEqual(recs[0]["catalog_commit"], "a" * 40)  # a commit the catalog clone does not have
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        (text,) = w.isc_seen
        self.assertEqual(text, yaml.safe_dump(w.isc(), sort_keys=True))
        # The clone's main changes the pinned version; the archive was built from the old one.
        w2 = self.w = OcpWorld(self)
        w2.add_set()
        w2.cat_entry["source"]["operators"]["packages"][0]["version"] = "1.6.0"
        w2.put_catalog()
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("ISC_MISMATCH", out)
        self.assertEqual(w2.mirror_calls, [])


class RepeatTests(OcpBase):
    def second_drop(self):
        """The same archives in a later drop, with their own records and the quarantine copies back."""
        w = self.w
        w.add_set(DROP2)
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)

    def test_already_approved_set(self):
        w = self.w
        w.add_set()
        self.assertEqual(self.flow()[0], 0)
        before_mirror, set_json = len(w.mirror_calls), w.repos["approved-raw"][w.ns + "/set.json"]
        self.second_drop()
        del w.events[:]
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(w.mirror_calls), before_mirror)  # no push
        self.assertEqual(out.count("ALREADY_APPROVED"), 2, out)
        self.assertEqual(w.repos["approved-raw"][w.ns + "/set.json"], set_json)  # kept byte for byte
        self.assertEqual([e for e in w.events if e[0] == "PUT" and "set.json" in e[2]], [])
        for hx in w.set_hashes:
            entry = w.entry(hx)
            self.assertEqual([s["drop"] for s in entry["seen"]], [DROP2])
            self.assertEqual(entry["vetting"]["drop"], DROP)
        self.assertEqual(len(w.qdeletes()), 2)

    def test_already_approved_set_still_deletes_quarantine_copies(self):
        w = self.w
        recs = w.add_set()
        self.assertEqual(self.flow()[0], 0)
        for q, blob in zip(w.qpaths, [w.archive_bytes(0), w.archive_bytes(1)]):  # put the copies back
            w.repos["quarantine-raw"][q] = blob
        del w.events[:]
        self.assertEqual(self.direct(recs), "ALREADY_APPROVED")
        self.assertEqual(sorted(e[2] for e in w.qdeletes()), sorted(w.qpaths))
        self.assertEqual(len(w.mirror_calls), 1)
        for q in w.qpaths:
            self.assertNotIn(q, w.repos["quarantine-raw"])

    def test_crash_before_delete_leaves_a_rebuildable_set(self):
        w = self.w
        w.add_set()
        w.crash_at = "indexed"
        rc, out = w.run("auto")
        self.assertEqual(rc, 0, out)
        with self.assertRaises(tp.Crash):
            w.run("approve")
        # Everything but the deletes is in place; the quarantine copies are still there.
        self.assertEqual(w.qdeletes(), [])
        self.assertEqual(len([p for p in w.approved_files() if p.startswith("records/")]), 2)
        self.assertTrue(all(w.entry(h) for h in w.set_hashes))
        self.assertTrue(all(q in w.repos["quarantine-raw"] for q in w.qpaths))
        w.crash_at = None
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("ALREADY_APPROVED"), 2, out)
        self.assertEqual(len(w.mirror_calls), 1)
        self.assertFalse(any(q in w.repos["quarantine-raw"] for q in w.qpaths))

    def test_retry_after_partial_push(self):
        w = self.w
        w.add_set()
        # An earlier try pushed one image and died before set.json: a namespace with images and no set.json.
        w.repos["approved-docker"]["v2/%s/compliance/file-integrity-bundle/manifests/sha256-%s" % (w.ns, "0" * 64)] = b"part"
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertIn("ORPHAN", out)
        self.assertEqual(w.mirror_calls[0]["argv"][-1], "docker://%s/%s-r1" % (tp.AHOST, w.ns))
        self.assertTrue(w.set_json(w.ns + "-r1")["namespace"].endswith("-r1"))
        self.assertNotIn(w.ns + "/set.json", w.repos["approved-raw"])
        self.assertEqual(w.entry(w.set_hashes[0])["approved"]["namespace"], w.ns + "-r1")
        # And the old namespace was left alone.
        self.assertEqual(w.repos["approved-docker"]["v2/%s/compliance/file-integrity-bundle/manifests/sha256-%s" % (w.ns, "0" * 64)], b"part")

    def test_finished_set_is_found_when_the_first_folder_was_emptied(self):
        w = self.w
        w.add_set()
        orphan = "v2/%s/compliance/file-integrity-bundle/manifests/sha256-%s" % (w.ns, "0" * 64)
        w.repos["approved-docker"][orphan] = b"part"
        self.assertEqual(self.flow()[0], 0)  # the set is approved in -r1
        self.assertIn(w.ns + "-r1/set.json", w.repos["approved-raw"])
        del w.repos["approved-docker"][orphan]  # an admin deletes the orphan: folder 0 has no tags and no set.json
        before_mirror = len(w.mirror_calls)
        self.second_drop()
        del w.events[:]
        rc, out = w.run("approve")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("ALREADY_APPROVED"), 2, out)
        self.assertEqual(len(w.mirror_calls), before_mirror)  # no oc-mirror, so no push
        self.assertEqual([e for e in w.events if e[0] in ("MIRROR", "PUSH") and "ocp/" in str(e)], [])
        self.assertEqual([e for e in w.events if e[0] == "PUT" and e[2].startswith("ocp/")], [])  # nothing new in approved-raw for the set
        self.assertNotIn(w.ns + "/set.json", w.repos["approved-raw"])
        self.assertEqual(w.entry(w.set_hashes[0])["approved"]["namespace"], w.ns + "-r1")

    def test_lowest_finished_folder_wins(self):
        w = self.w
        w.add_set()
        self.assertEqual(self.flow()[0], 0)
        good = w.repos["approved-raw"][w.ns + "/set.json"]
        # A set.json also sits at -r2; the lowest number is the one used.
        w.repos["approved-raw"][w.ns + "-r2/set.json"] = b"not used"
        job, ctx = w.job("approve")
        state, ns, data = ocp_promote._find_namespace(ctx, w.set12, set(w.set_hashes), [], None, lambda *a: None)
        self.assertEqual((state, ns, data), ("approved", w.ns, good))

    def test_existing_set_json_is_kept_byte_for_byte(self):
        w = self.w
        w.add_set()
        self.assertEqual(self.flow()[0], 0)
        before = dict(w.repos["approved-raw"])
        self.second_drop()
        self.assertEqual(w.run("approve")[0], 0)
        for path in (w.ns + "/set.json", w.ns + "/isc.yaml", w.ns + "/cluster-resources/idms-oc-mirror.yaml"):
            self.assertEqual(w.repos["approved-raw"][path], before[path], path)

    def test_isc_with_other_bytes_is_approved_differs(self):
        w = self.w
        w.add_set()
        w.repos["approved-raw"][w.ns + "/isc.yaml"] = b"someone else's config"
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS", out)
        self.assertEqual(w.remote["index"], {})
        self.assertTrue(all(q in w.repos["quarantine-raw"] for q in w.qpaths))
        self.assertNotIn(w.ns + "/set.json", w.repos["approved-raw"])

    def test_set_json_for_another_set_is_approved_differs(self):
        w = self.w
        w.add_set()
        w.repos["approved-raw"][w.ns + "/set.json"] = b'{"not": "a set record"}'
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("APPROVED_DIFFERS", out)
        self.assertEqual(w.mirror_calls, [])
        self.assertEqual(w.remote["index"], {})

    def test_keep_applies_to_archives(self):
        w = self.w
        w.add_set()
        # A later drop is loaded and not vetted yet, and lists the first archive.
        w.load_only("drop-20261127-45-ocp", {"%s/mirror_000001.tar" % FOLDER: w.qpaths[0]})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertIn("KEEP", out)
        self.assertIn(w.qpaths[0], w.repos["quarantine-raw"])
        self.assertNotIn(w.qpaths[1], w.repos["quarantine-raw"])


class SafetyTests(OcpBase):
    def test_no_secret_in_output(self):
        w = self.w
        w.add_set()
        w.mirror_exit = 2
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("MIRROR_FAILED", out)
        text = out + json.dumps(w.report())
        for secret in (tp.PW, tp.TOKEN_P, tp.TOKEN_B, tp.TOKEN_J):
            self.assertNotIn(secret, text)

    def test_child_env_has_no_registry_vars(self):
        w = self.w
        w.add_set()
        dirty = {"REGISTRY_AUTH_FILE": "/x", "REGISTRY_STORAGE_FILESYSTEM_ROOTDIRECTORY": "/y", "HTTP_PROXY": "http://p",
                 "https_proxy": "http://p", "NO_PROXY": "x", "PROMOTION_PASSWORD": tp.PW, "CI_JOB_TOKEN": tp.TOKEN_J,
                 "PATH": "/usr/bin"}
        with mock.patch.dict(os.environ, dirty):
            rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        allowed = {"PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "SSL_CERT_FILE"}
        # Every call gets an env of its own; one that inherited the job's would show up as None.
        calls = [e for argv, e in zip(w.skopeo_calls, w.skopeo_envs) if argv[1] in ("inspect", "list-tags")]
        self.assertGreater(len(calls), 2)
        self.assertNotIn(None, calls)
        self.assertIsNotNone(w.mirror_calls[0]["env"])
        envs = [w.mirror_calls[0]["env"]] + calls
        for env in envs:
            self.assertLessEqual(set(env), allowed, env)
            self.assertNotIn(tp.PW, " ".join(env.values()))
        self.assertEqual(w.mirror_calls[0]["env"]["PATH"], "/usr/bin")

    def test_child_env_unit(self):
        env = ocp_promote.child_env({"PATH": "/p", "REGISTRY_X": "1", "HTTPS_PROXY": "h", "LANG": "C"}, "/home/x", "/certs/ca.crt")
        self.assertEqual(env, {"PATH": "/p", "LANG": "C", "HOME": "/home/x", "SSL_CERT_FILE": "/certs/ca.crt"})
        self.assertNotIn("SSL_CERT_FILE", ocp_promote.child_env({}, "/h"))

    def test_second_auth_file_not_written(self):
        w = self.w
        w.add_set()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        (seen,) = w.auth_seen
        authfile = w.mirror_calls[0]["argv"][w.mirror_calls[0]["argv"].index("--authfile") + 1]
        self.assertEqual(seen, [authfile])  # the Images object's own file, and no other
        self.assertTrue(authfile.endswith(os.path.join("images", "auth.json")))

    def test_work_dir_is_removed(self):
        for label in ("success", "fault"):
            with self.subTest(label):
                w = self.w = OcpWorld(self)
                recs = w.add_set()
                if label == "fault":
                    w.mirror_exit = 1
                self.direct(recs)
                self.assertEqual([n for n in os.listdir(self.ctx.workdir) if n.startswith("ocp-")], [])
                self.assertTrue(w.mirror_dirs)

    def test_auto_mode_and_auto_decision_are_refused(self):
        w = self.w
        recs = w.add_set()
        self.assertEqual(self.direct(recs, mode="auto"), "NOT_PROMOTABLE")
        auto = [dict(r, decision=dict(r["decision"], result="auto")) for r in recs]
        self.assertEqual(self.direct(auto), "NOT_PROMOTABLE")
        self.assertEqual(w.mutating(), [])
        self.assertEqual(w.mirror_calls, [])

    def test_fault_codes_exit_1(self):
        def version(w):
            w.write_release("4.22.1", w.tarball)

        def mirror(w):
            w.mirror_exit = 1

        def isc(w):
            w.cat_entry["source"]["operators"]["packages"][0]["version"] = "7.7.7"
            w.put_catalog()

        def digest(w):
            w.skip_push = {w.images[0]["digest"]}

        def hashes(w):
            w.repos["quarantine-raw"][w.qpaths[0]] = b"changed"

        def incomplete(w):
            # The acquisition record lists one archive fewer than the records and the drop do.
            names = {sha: n for n, sha in zip(w.names, sorted(w.set_hashes))}
            w.add_set(acq_archives=[{"name": names[h], "sha256": h, "size_bytes": 1} for h in sorted(w.set_hashes)[:1]])

        def invalid(w):
            w.add_set(acq_content=[{"image": "not an image", "digest": "not a digest"}])

        table = [("SET_INCOMPLETE", "NOT_PROMOTABLE", incomplete), ("RECORD_INVALID", "RECORD_INVALID", invalid),
                 ("HASH_MISMATCH", "HASH_MISMATCH", hashes), ("VERSION_MISMATCH", "FAULT", version),
                 ("MIRROR_FAILED", "FAULT", mirror), ("DIGEST_MISSING", "READBACK_MISMATCH", digest),
                 ("ISC_MISMATCH", "NOT_PROMOTABLE", isc)]
        self.assertEqual({row[0] for row in table}, set(ocp_promote.ITEM_CODE) - {"NOT_PROMOTABLE"})
        for set_code, s1_code, setup in table:
            with self.subTest(set_code=set_code, s1_code=s1_code, setup=setup.__name__):
                w = self.w = OcpWorld(self)
                w.add_set()
                setup(w)
                rc, out = self.flow()
                self.assertEqual(rc, 1, out)
                line = next(l for l in out.splitlines() if l.startswith(s1_code + " "))
                if set_code != s1_code:
                    self.assertIn(set_code, line)
                self.assertEqual(w.report()["faults"], 1)
                self.assertEqual(w.remote["index"], {})

    def test_missing_set_schema_stops_before_any_work(self):
        w = self.w
        recs = w.add_set()
        del w.remote["catalog"]["catalog/schema/ocp-set.schema.json"]
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertEqual(w.mirror_calls, [])
        self.assertEqual(w.mutating(), [])
        self.assertEqual(w.remote["index"], {})
        self.assertEqual(w.approved_files(), [])
        self.assertIn("RECORD_INVALID", out)
        self.assertIn("nothing was pushed", out)
        self.assertEqual(w.report()["faults"], 1)
        # Called directly, no download or skopeo call happens either.
        w.skopeo_calls.clear()
        self.assertEqual(self.direct(recs), "RECORD_INVALID")
        self.assertEqual(w.skopeo_calls, [])

    def test_empty_record_list_is_set_incomplete(self):
        w = self.w
        w.add_set()
        self.assertEqual(self.direct([]), "NOT_PROMOTABLE")
        with self.assertRaises(ocp_promote.SetFault) as cm:
            ocp_promote.promote_set(self.ctx, [], "approve")
        self.assertEqual(cm.exception.code, "SET_INCOMPLETE")
        self.assertEqual(self.lines()[-1][0], "NOT_PROMOTABLE")
        self.assertIn("SET_INCOMPLETE", self.lines()[-1][1])
        self.assertEqual(w.mutating(), [])


class HelperTests(unittest.TestCase):
    D = "sha256:" + "a" * 64

    def test_approved_ref(self):
        self.assertEqual(ocp_promote.approved_ref("registry.redhat.io/compliance/bundle@" + self.D, self.D, "ocp/abc123abc123"),
                         "ocp/abc123abc123/compliance/bundle@" + self.D)
        self.assertEqual(ocp_promote.approved_ref("host:5000/a/b/c:tag@" + self.D, self.D, "ocp/x"), "ocp/x/a/b/c@" + self.D)
        for image, digest in (("nohost@" + self.D, self.D), ("r.io/Upper/Case@" + self.D, self.D), ("r.io/a/b@" + self.D, "sha256:xyz"),
                              ("r.io/a/../b@" + self.D, self.D), (None, self.D)):
            with self.subTest(image=image):
                with self.assertRaises(ValueError):
                    ocp_promote.approved_ref(image, digest, "ocp/x")

    def test_compare_isc(self):
        built = {"apiVersion": "v", "mirror": {"operators": [{"catalog": "r.io/a/i@" + HelperTests.D, "packages": [{"name": "p"}]}],
                                               "additionalImages": [{"name": "r.io/u/m@" + HelperTests.D}]}}
        ocp_promote.compare_isc(built, [built])
        ocp_promote.compare_isc(built, [dict(built, extra="field"), built])  # extra keys are allowed
        tagged = json.loads(json.dumps(built).replace("r.io/u/m@", "r.io/u/m:10@"))
        ocp_promote.compare_isc(built, [tagged])  # repo:tag@digest is repo@digest
        for label, docs in (("none", []), ("other digest", [json.loads(json.dumps(built).replace("a" * 64, "b" * 64))]),
                            ("one differs", [built, {"apiVersion": "v", "mirror": {}}])):
            with self.subTest(label):
                with self.assertRaises(ocp_promote.SetFault) as cm:
                    ocp_promote.compare_isc(built, docs)
                self.assertEqual((cm.exception.code, cm.exception.item_code), ("ISC_MISMATCH", "NOT_PROMOTABLE"))

    def test_mirror_command_and_faults(self):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        ocp_promote.mirror("/w/isc.yaml", "/w/mirror", "/w/cache", "host:5003/ocp/abc", "/w/auth.json", run, {"HOME": "/w/h"}, 99)
        argv, kw = calls[0]
        self.assertEqual(argv, ["oc-mirror", "--v2", "-c", "/w/isc.yaml", "--from", "file:///w/mirror", "--cache-dir", "/w/cache",
                                "--authfile", "/w/auth.json", "docker://host:5003/ocp/abc"])
        self.assertEqual((kw["env"], kw["timeout"]), ({"HOME": "/w/h"}, 99))

        def fail(argv, **kw):
            return subprocess.CompletedProcess(argv, 4, b"line\n" * 20 + b"the last words\n", b"")

        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)
        # With no env given, the child still gets the clean one.
        calls.clear()
        with mock.patch.dict(os.environ, {"REGISTRY_AUTH_FILE": "/x", "HTTPS_PROXY": "http://p", "PATH": "/usr/bin"}):
            ocp_promote.mirror("/w/i", "/w/m", "/w/cache", "h/n", "/w/a", run)
        env = calls[0][1]["env"]
        self.assertIsNotNone(env)
        self.assertLessEqual(set(env), {"PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "SSL_CERT_FILE"})
        self.assertEqual(env["PATH"], "/usr/bin")
        for runner in (fail, slow):
            with self.assertRaises(ocp_promote.SetFault) as cm:
                ocp_promote.mirror("/w/i", "/w/m", "/w/c", "h/n", "/w/a", runner, None, 1)
            self.assertEqual((cm.exception.code, cm.exception.item_code), ("MIRROR_FAILED", "FAULT"))
        self.assertIn("the last words", cm.exception.detail if runner is fail else "the last words")

    def test_check_digests(self):
        host, ns = "h:1", "ocp/abc"
        data = {"b": b"bundle manifest", "i": b"index manifest", "f": b"filtered manifest"}
        dig = {k: "sha256:" + sha(v) for k, v in data.items()}
        pin, child = "sha256:" + "1" * 64, "sha256:" + "2" * 64
        content = [{"image": "r.io/x/bundle@" + dig["b"], "digest": dig["b"]},
                   {"image": "r.io/x/index@" + pin, "digest": pin}, {"image": "r.io/x/index@" + child, "digest": child},
                   {"image": "r.io/x/index@" + dig["f"], "digest": dig["f"]}]
        store = {"%s/ns" % host: None}
        store = {"h:1/ocp/abc/x/bundle@" + dig["b"]: data["b"], "h:1/ocp/abc/x/index@" + dig["f"]: data["f"]}
        matches, extra = ocp_promote.check_digests(content, ns, store.get, host, ("r.io/x/index", pin))
        self.assertEqual([m["digest"] for m in matches], [dig["b"], pin, dig["f"]])
        self.assertEqual(matches[1]["pushed_digest"], dig["f"])
        self.assertEqual(extra, [])
        # Without the catalog exemption the pinned index is a miss.
        with self.assertRaises(ocp_promote.SetFault):
            ocp_promote.check_digests(content, ns, store.get, host)
        # Two filtered copies, or none, cannot say which one stands in for the pinned index.
        two = dict(store, **{"h:1/ocp/abc/x/index@" + dig["i"]: data["i"]})
        two_content = content + [{"image": "r.io/x/index@" + dig["i"], "digest": dig["i"]}]
        for c, s in ((two_content, two), (content[:3], store)):
            with self.assertRaises(ocp_promote.SetFault):
                ocp_promote.check_digests(c, ns, s.get, host, ("r.io/x/index", pin))
        # Other bytes under a recorded digest are a miss even in the catalog's repository.
        with self.assertRaises(ocp_promote.SetFault):
            ocp_promote.check_digests(content, ns, dict(store, **{"h:1/ocp/abc/x/index@" + dig["f"]: b"changed"}).get, host,
                                      ("r.io/x/index", pin))
        # Extra tags: the digest of each tag that is not a match.
        store["h:1/ocp/abc/x/bundle:sha256-1.sig"] = b"sig"
        store["h:1/ocp/abc/x/bundle:sha256-1"] = data["b"]
        tags = {"h:1/ocp/abc/x/bundle": ["sha256-1", "sha256-1.sig"], "h:1/ocp/abc/x/index": []}
        _, extra = ocp_promote.check_digests(content, ns, store.get, host, ("r.io/x/index", pin), lambda repo: tags.get(repo, []))
        self.assertEqual(extra, [{"approved_ref": "h:1/ocp/abc/x/bundle@sha256:" + sha(b"sig"), "digest": "sha256:" + sha(b"sig")}])

    # ---- the filtered catalog copy has child manifests of its own (live job 732) ----

    def _catalog_set(self, filtered_children=4, pinned_children=4):
        """A live-shaped catalog repository. Returns (content, store, pin, filtered digest, filtered child digests).

        The pinned index and its children are recorded but never pushed. The filtered index (an OCI index, as
        oc-mirror builds it) and its children are pushed and answer.
        """
        host, ns = "h:1", "ocp/abc"
        pin = "sha256:" + "1" * 64
        pinned_kids = ["sha256:" + str(n) * 64 for n in range(2, 2 + pinned_children)]
        kid_data = [b"filtered child %d" % n for n in range(filtered_children)]
        kids = ["sha256:" + sha(d) for d in kid_data]
        doc = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
               "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "size": 10, "digest": k,
                              "platform": {"architecture": "amd64", "os": "linux"}} for k in kids]}
        filtered_data = json.dumps(doc, sort_keys=True).encode()
        filtered = "sha256:" + sha(filtered_data)
        content = [{"image": "r.io/x/index@" + d, "digest": d} for d in [pin] + pinned_kids + [filtered] + kids]
        store = {"%s/%s/x/index@%s" % (host, ns, filtered): filtered_data}
        store.update({"%s/%s/x/index@%s" % (host, ns, k): d for k, d in zip(kids, kid_data)})
        return content, store, pin, filtered, kids

    def test_check_digests_filtered_index_with_children(self):
        host, ns = "h:1", "ocp/abc"
        content, store, pin, filtered, kids = self._catalog_set()
        matches, _ = ocp_promote.check_digests(content, ns, store.get, host, ("r.io/x/index", pin))
        by = {m["digest"]: m for m in matches}
        self.assertEqual(by[pin]["pushed_digest"], filtered)
        self.assertEqual(set(by) - {pin}, {filtered, *kids})
        self.assertTrue(all("pushed_digest" not in by[d] for d in [filtered, *kids]))
        # The log: ten recorded images, five MATCH (the filtered index and its children), five EXEMPT, one summary.
        said = []

        class Ctx:
            def say(self, code, short, text):
                said.append((code, short, text))
        record = {"subject": {"sha256": "ab" * 32}}
        ocp_promote._say_matches(Ctx(), record, content, matches, 0, ns)
        codes = [s[0] for s in said]
        self.assertEqual(len(codes), 11)
        self.assertEqual(codes[:-1].count("MATCH"), 5)
        self.assertEqual(codes[:-1].count("EXEMPT"), 5)
        self.assertEqual(codes[-1], "MATCHED")
        self.assertEqual(said[0][0], "EXEMPT")  # the pinned index itself
        self.assertIn("the pinned catalog index", said[0][2])

    def test_check_digests_two_top_level_indexes_in_the_catalog_repository(self):
        host, ns = "h:1", "ocp/abc"
        content, store, pin, filtered, kids = self._catalog_set()
        other = b"another top level manifest"
        other_dig = "sha256:" + sha(other)
        content.append({"image": "r.io/x/index@" + other_dig, "digest": other_dig})
        store["%s/%s/x/index@%s" % (host, ns, other_dig)] = other
        with self.assertRaises(ocp_promote.SetFault) as cm:
            ocp_promote.check_digests(content, ns, store.get, host, ("r.io/x/index", pin))
        self.assertEqual(cm.exception.code, "DIGEST_MISSING")
        self.assertIn("no one filtered copy", cm.exception.detail)

    def test_check_digests_filtered_child_with_other_bytes(self):
        host, ns = "h:1", "ocp/abc"
        content, store, pin, filtered, kids = self._catalog_set()
        store["%s/%s/x/index@%s" % (host, ns, kids[2])] = b"changed"
        with self.assertRaises(ocp_promote.SetFault) as cm:
            ocp_promote.check_digests(content, ns, store.get, host, ("r.io/x/index", pin))
        self.assertEqual(cm.exception.code, "DIGEST_MISSING")
        self.assertIn("has other bytes", cm.exception.detail)

    def test_check_digests_bytes_that_are_not_an_index_have_no_children(self):
        host, ns = "h:1", "ocp/abc"
        pin = "sha256:" + "1" * 64
        for data in (b"not json at all \xff", b"[1, 2]", b'{"manifests": "x"}', b'{"manifests": [1, {"digest": 5}, {}]}', b"null"):
            d = "sha256:" + sha(data)
            content = [{"image": "r.io/x/index@" + x, "digest": x} for x in (pin, d)]
            matches, _ = ocp_promote.check_digests(content, ns, {"%s/%s/x/index@%s" % (host, ns, d): data}.get, host,
                                                   ("r.io/x/index", pin))
            self.assertEqual(matches[0]["pushed_digest"], d, data)

    def test_set_fault_maps_every_code_to_an_item_fault(self):
        from promote import ITEM_FAULTS
        for code in ocp_promote.ITEM_CODE:
            self.assertIn(ocp_promote.SetFault(code, "d").item_code, ITEM_FAULTS)


if __name__ == "__main__":
    unittest.main()
