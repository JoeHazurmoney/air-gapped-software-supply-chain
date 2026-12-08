"""Tests for the run step in bin/intake_drop.py (story P1-F3-S2). No network, no real skopeo or git."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import intake_drop as idr  # noqa: E402
from ledger import LedgerError  # noqa: E402
from nexus import NexusError  # noqa: E402
from verify import Asset, Reject  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 11, 23, 12, 0, 0, tzinfo=UTC)
T0 = NOW - timedelta(hours=30)
DROP = "drop-20261120-1"
IP = "10.0.0.1"
CFG = idr.Config(sources=frozenset({IP}))


def sha(b):
    return hashlib.sha256(b).hexdigest()


class FakeNexus:
    def __init__(self, log):
        self.log = log
        self.raw = {}      # path -> bytes, in intake-raw
        self.meta = {}     # path -> Asset
        self.q = {}        # (repo, path) -> bytes
        self.puts = 0
        self.fail_put = None
        self.fail_download = {}  # path prefix -> NexusError text

    def add(self, path, data, created=T0, id=None):
        self.raw[path] = data
        self.meta[path] = Asset(path, sha(data), len(data), created, id or "id-" + path)

    def assets(self, repo):
        assert repo == "intake-raw"
        return list(self.meta.values())

    def get(self, repo, path):
        if repo == "intake-raw":
            return self.raw[path]
        return self.q[(repo, path)]

    def download(self, repo, path, dest):
        for prefix, text in self.fail_download.items():
            if path.startswith(prefix):
                raise NexusError(text)
        with open(dest, "wb") as f:
            f.write(self.raw[path])

    def head(self, repo, path):
        return (repo, path) in self.q

    def put(self, repo, path, src):
        self.puts += 1
        if self.fail_put == self.puts:
            raise NexusError("PUT /repository/%s/%s: Nexus answered 503" % (repo, path))
        if isinstance(src, str):
            with open(src, "rb") as f:
                src = f.read()
        self.q[(repo, path)] = src
        self.log.append(("put", repo, path))

    def delete(self, asset):
        self.log.append(("delete", asset.path))
        self.meta.pop(asset.path, None)
        self.raw.pop(asset.path, None)


class FakeSkopeo:
    def __init__(self, log):
        self.log = log
        self.pushed = []

    def close(self):
        pass

    def push_image(self, layout_dir, repo, record):
        self.log.append(("push_image", repo))
        self.pushed.append((layout_dir, repo))
        return [{"platform": c.get("platform"), "digest": c["digest"], "tag": c["digest"][7:23]}
                for c in record["content"]]


class FakeLedger:
    def __init__(self, log):
        self.log = log
        self.recs = {}
        self.strays = []
        self.pending = None
        self.commits = 0
        self.writes = 0

    def records(self):
        return {k: json.loads(json.dumps(v)) for k, v in self.recs.items()}

    def write(self, record, stray=False):
        self.writes += 1
        self.pending = (record, stray)

    def commit_push(self, message):
        rec, stray = self.pending
        if stray:
            self.strays.append(rec)
        else:
            self.recs[rec["name"]] = rec
        self.commits += 1
        self.log.append(("commit", rec["name"], rec["status"]))


def summary(nx=None, drop=DROP):
    """A gateway summary with an accepted PUT for every asset the fake Nexus holds for the drop."""
    paths = ["SHA256SUMS"] if nx is None else [p[len(drop) + 1:] for p in nx.meta if p.startswith(drop + "/")]
    return {"name": drop, "requests": [
        {"ts": "t", "ip": IP, "method": "PUT", "path": p, "status": 201} for p in paths]}


def oci_layout(prefix):
    """A whole OCI layout under `prefix`. -> ({path: bytes}, manifest digest)."""
    layer, cfg = b"layer-bytes", b"{}"
    manifest = json.dumps({"schemaVersion": 2, "config": {"digest": "sha256:" + sha(cfg)},
                           "layers": [{"digest": "sha256:" + sha(layer)}]}).encode()
    index = {"manifests": [{"digest": "sha256:" + sha(manifest), "annotations": {
        "org.opencontainers.image.ref.name": "abc-linux-amd64"}}]}
    files = {prefix + "/oci-layout": b'{"imageLayoutVersion":"1.0.0"}',
             prefix + "/index.json": json.dumps(index).encode()}
    for data in (manifest, cfg, layer):
        files["%s/blobs/sha256/%s" % (prefix, sha(data))] = data
    return files, "sha256:" + sha(manifest)


def make_drop(nx, files, records, drop=DROP, seal_extra=b""):
    """files: {content path: bytes}. records: {records path: dict or raw bytes}."""
    allf = dict(files)
    for p, r in records.items():
        allf[p] = r if isinstance(r, bytes) else json.dumps(r).encode()
    for p, d in allf.items():
        nx.add(drop + "/" + p, d)
    text = "".join("%s  %s\n" % (sha(d), p) for p, d in sorted(allf.items()))
    nx.add(drop + "/SHA256SUMS", text.encode() + seal_extra, created=T0 + timedelta(minutes=1))


class Base(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.nx = FakeNexus(self.log)
        self.sk = FakeSkopeo(self.log)
        self.ld = FakeLedger(self.log)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def do(self, cfg=CFG, summaries=None, records=None):
        summaries = {DROP: summary(self.nx)} if summaries is None else summaries
        acts = idr.plan(self.nx.assets("intake-raw"), records if records is not None else self.ld.records(),
                        summaries, NOW, cfg)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = idr.run(acts, self.nx, self.ld, self.sk, summaries, cfg, NOW,
                         {"CI_PIPELINE_URL": "https://ci/1", "INTAKE_TOOLS_IMAGE": "tools@sha256:x"}, self.tmp)
        return rc, out.getvalue(), acts

    def good_drop(self):
        layout, digest = oci_layout("content/img")
        make_drop(self.nx, {"content/a.txt": b"alpha", **layout},
                  {"records/a.json": {"drop_path": "content/a.txt", "ecosystem": "generic"},
                   "records/img.json": {"drop_path": "content/img", "ecosystem": "oci", "product_id": "prod",
                                        "content": [{"digest": digest, "platform": "linux/amd64"}]}})

    def writes(self, repo_prefix="quarantine"):
        return [e for e in self.log if e[0] == "put" and e[1].startswith(repo_prefix)]


class RunTests(Base):
    def test_good_drop_loads(self):
        self.good_drop()
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertIn("OK %s loaded" % DROP, out)
        files = {p for (_, r, p) in self.writes() if r == "quarantine-raw"}
        self.assertIn("sha256/%s/a.txt" % sha(b"alpha"), files)
        self.assertFalse([p for p in files if "blobs" in p and p.startswith("sha256/")])
        self.assertEqual(self.sk.pushed[0][1], "prod")
        puts = [e for e in self.log if e[0] == "put"]
        self.assertEqual(puts[-1][2], "drops/%s/index.json" % DROP)
        self.assertIn("drops/%s/SHA256SUMS" % DROP, files)
        self.assertIn("drops/%s/records/a.json" % DROP, files)
        commits = [e for e in self.log if e[0] == "commit"]
        self.assertEqual(commits, [("commit", DROP, "loaded")])
        first_del = next(i for i, e in enumerate(self.log) if e[0] == "delete")
        self.assertLess(self.log.index(commits[0]), first_del)
        self.assertEqual(self.nx.meta, {})
        rec = self.ld.recs[DROP]
        self.assertEqual(rec["index"], "quarantine-raw/drops/%s/index.json" % DROP)
        self.assertEqual(rec["file_count"], 9)
        self.assertEqual(rec["sources"], {IP: 9})
        self.assertEqual(rec["pipeline_url"], "https://ci/1")
        self.assertEqual(os.listdir(self.tmp), [])

    def evidence_drop(self, digest=None):
        ev = "evidence/oci/prod--0123456789abcdef/cosign.pub"
        data = b"public key"
        layout, manifest = oci_layout("content/oci/prod--0123456789abcdef")   # the image the evidence belongs to
        make_drop(self.nx, {"content/a.txt": b"alpha", ev: data, **layout},
                  {"records/a.json": {"drop_path": "content/a.txt", "ecosystem": "generic"},
                   "records/i.json": {"drop_path": "content/oci/prod--0123456789abcdef", "ecosystem": "oci",
                                      "product_id": "prod", "content": [{"digest": manifest, "platform": "linux/amd64"}]},
                   "records/e.json": {"ecosystem": "evidence", "evidence_for": "oci",
                                      "evidence_role": "cosign-key", "product_id": "prod",
                                      "drop_path": ev, "digest": digest or "sha256:" + sha(data),
                                      "size_bytes": len(data)}})
        return ev

    def test_load_drop_puts_evidence_beside_records(self):
        ev = self.evidence_drop()
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertIn("OK %s loaded" % DROP, out)
        files = {p for (_, r, p) in self.writes() if r == "quarantine-raw"}
        self.assertIn("drops/%s/%s" % (DROP, ev), files)
        self.assertFalse([p for p in files if p.startswith("sha256/") and p.endswith("cosign.pub")])
        index = json.loads(self.nx.q[("quarantine-raw", "drops/%s/index.json" % DROP)])
        # Cross-plan contract: plan 2026-11-24-57-drop-evidence.md, "Evidence contract" (lines 13-32).
        # #55's reader (drop_map.py) takes index["evidence"][path] to be exactly "drops/<drop>/<path>".
        self.assertEqual(index["evidence"], {ev: "drops/%s/%s" % (DROP, ev)})
        self.assertEqual(self.nx.q[("quarantine-raw", "drops/%s/%s" % (DROP, ev))], b"public key")
        puts = [e for e in self.log if e[0] == "put"]
        self.assertEqual(puts[-1][2], "drops/%s/index.json" % DROP)

    def test_drop_without_evidence_loads_as_before(self):
        self.good_drop()
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        index = json.loads(self.nx.q[("quarantine-raw", "drops/%s/index.json" % DROP)])
        self.assertEqual(set(index), {"drop", "files", "images"})

    def test_bad_evidence_rejects_the_drop(self):
        self.evidence_drop(digest="sha256:" + "0" * 64)
        rc, out, _ = self.do()
        self.assertIn("rejected EVIDENCE_MISMATCH", out)
        self.assertEqual(self.writes(), [])

    def digest_drop(self, digests=None, data=b"alpha"):
        make_drop(self.nx, {"content/a.txt": data},
                  {"records/a.json": {"drop_path": "content/a.txt", "ecosystem": "raw",
                                      **({"digests": digests} if digests is not None else {})}})

    def test_drop_with_right_extra_digest_loads(self):
        self.digest_drop({"sha384": hashlib.sha384(b"alpha").hexdigest()})
        rc, out, _ = self.do()
        self.assertIn("OK %s loaded" % DROP, out)

    def test_wrong_extra_digest_is_refused_and_nothing_is_quarantined(self):
        good = hashlib.sha384(b"alpha").hexdigest()
        self.digest_drop({"sha384": ("0" if good[0] != "0" else "1") + good[1:]})
        rc, out, _ = self.do()
        self.assertIn("rejected DIGEST_MISMATCH", out)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.ld.recs[DROP]["reasons"][0]["code"], "DIGEST_MISMATCH")

    def test_unsupported_algorithm_is_refused_and_nothing_is_quarantined(self):
        self.digest_drop({"sha3_384": hashlib.sha3_384(b"alpha").hexdigest()})
        rc, out, _ = self.do()
        self.assertIn("rejected DIGEST_UNSUPPORTED", out)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.ld.recs[DROP]["reasons"][0]["code"], "DIGEST_UNSUPPORTED")

    def test_drop_without_digests_loads_as_before(self):
        self.digest_drop()
        rc, out, _ = self.do()
        self.assertIn("OK %s loaded" % DROP, out)

    def test_reject_writes_nothing_to_quarantine(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"},
                  {"records/a.json": {"drop_path": "content/a.txt"}})
        self.nx.raw[DROP + "/content/a.txt"] = b"tampered"  # downloads differ; Nexus's stored hash is unchanged
        rc, out, _ = self.do()
        self.assertEqual(rc, 0)
        self.assertIn("OK %s rejected HASH_MISMATCH" % DROP, out)
        self.assertEqual(self.writes(), [])
        self.assertEqual([e for e in self.log if e[0] == "delete"], [])
        self.assertEqual(self.ld.recs[DROP]["status"], "rejected")
        self.assertEqual(self.ld.recs[DROP]["reasons"][0]["code"], "HASH_MISMATCH")

    def test_bad_records_json_is_rejected(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"}, {"records/a.json": b"not json"})
        rc, out, _ = self.do()
        self.assertIn("rejected NO_DROP_PATH", out)

    def ocp_drop(self, tars, names=None, record=None):
        rec = {"ecosystem": "ocp", "drop_path": "content/ocp/x",
               "archives": [{"name": n, "sha256": sha(tars[n]), "size_bytes": len(tars[n])}
                            for n in sorted(names or tars)]}
        make_drop(self.nx, {"content/ocp/x/" + n: d for n, d in tars.items()},
                  {"records/ocp/x.json": record or rec})

    def test_ocp_record_naming_its_tars_loads(self):
        self.ocp_drop({"mirror_000001.tar": b"one", "mirror_000002.tar": b"two"})
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertIn("OK %s loaded" % DROP, out)

    def test_ocp_extra_tar_is_rejected(self):
        self.ocp_drop({"mirror_000001.tar": b"one", "mirror_000002.tar": b"two"}, names=["mirror_000001.tar"])
        rc, out, _ = self.do()
        self.assertIn("rejected ARCHIVE_UNLISTED", out)

    def test_ocp_record_without_archives_is_rejected(self):
        self.ocp_drop({"mirror_000001.tar": b"one"}, record={"ecosystem": "ocp", "drop_path": "content/ocp/x"})
        rc, out, _ = self.do()
        self.assertIn("rejected ARCHIVES_MISSING", out)

    def test_changed_during_check(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"},
                  {"records/a.json": {"drop_path": "content/a.txt"}})
        real = self.nx.download

        def sneaky(repo, path, dest):
            real(repo, path, dest)
            self.nx.add(DROP + "/content/extra", b"x", created=T0)
        self.nx.download = sneaky
        rc, out, _ = self.do()
        self.assertIn("rejected CHANGED_DURING_CHECK", out)

    def test_transient_fault_leaves_no_record(self):
        self.good_drop()
        self.nx.fail_put = 3
        rc, out, _ = self.do()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NEXUS %s" % DROP, out)
        self.assertEqual(self.ld.commits, 0)
        self.assertEqual([e for e in self.log if e[0] == "delete"], [])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_loaded_skip_existing(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"},
                  {"records/a.json": {"drop_path": "content/a.txt"}})
        self.nx.q[("quarantine-raw", "sha256/%s/a.txt" % sha(b"alpha"))] = b"alpha"
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertNotIn(("put", "quarantine-raw", "sha256/%s/a.txt" % sha(b"alpha")), self.log)
        self.assertIn("OK %s loaded" % DROP, out)

    def test_dry_run_writes_nothing(self):
        self.good_drop()
        make_drop(self.nx, {"content/a.txt": b"a"}, {}, drop="drop-20261120-2")
        rc, out, acts = self.do(cfg=idr.Config(sources=frozenset({IP}), dry_run=True))
        self.assertEqual(rc, 0)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("PLAN ")]), len(acts))
        self.assertEqual(self.log, [])
        self.assertEqual((self.ld.writes, self.ld.commits, self.nx.puts), (0, 0, 0))

    def test_expire_and_stray_record_then_delete(self):
        self.nx.add("drop-20261119-5/content/x", b"x", created=T0)
        self.nx.add("junk/file", b"j", created=T0)
        rc, out, _ = self.do(summaries={})
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ld.recs["drop-20261119-5"]["status"], "expired-unsealed")
        self.assertEqual(self.ld.strays[0]["name"], "junk")
        self.assertEqual(self.ld.strays[0]["status"], "stray")
        kinds = [e[0] for e in self.log]
        self.assertEqual(kinds, ["commit", "delete", "commit", "delete"])
        self.assertEqual(self.nx.meta, {})

    def test_late_bytes_never_loaded(self):
        self.ld.recs[DROP] = {"name": DROP, "status": "loaded", "late_arrivals": [],
                              "handled_at": "2026-11-20T00:00:00Z"}
        self.nx.add(DROP + "/content/new", b"n", created=T0)
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.writes(), [])
        self.assertEqual([e for e in self.log if e[0] == "delete"], [("delete", DROP + "/content/new")])
        self.assertEqual(self.ld.recs[DROP]["late_arrivals"][0]["path"], DROP + "/content/new")
        # a second run with the same late file already noted skips the commit
        self.nx.add(DROP + "/content/new", b"n", created=T0)
        before = self.ld.commits
        self.do()
        self.assertEqual(self.ld.commits, before)

    def test_remove_rejected_sets_removed_at(self):
        self.ld.recs[DROP] = {"name": DROP, "status": "rejected", "intake_removed_at": None,
                              "handled_at": "2026-11-01T00:00:00Z"}
        self.nx.add(DROP + "/content/a", b"a", created=datetime(2026, 10, 30, tzinfo=UTC))
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ld.recs[DROP]["intake_removed_at"], "2026-11-23T12:00:00Z")
        self.assertEqual(self.ld.recs[DROP]["status"], "rejected")
        self.assertEqual([e[0] for e in self.log], ["commit", "delete"])

    def test_remove_rejected_commits_before_delete(self):
        self.ld.recs[DROP] = {"name": DROP, "status": "rejected", "intake_removed_at": None,
                              "handled_at": "2026-11-01T00:00:00Z"}
        for n in ("a", "b"):
            self.nx.add(DROP + "/content/" + n, b"a", created=datetime(2026, 10, 30, tzinfo=UTC))
        self.do()
        kinds = [e[0] for e in self.log]
        self.assertEqual(kinds, ["commit", "delete", "delete"])

    def test_remove_rejected_retry_after_failed_delete(self):
        self.ld.recs[DROP] = {"name": DROP, "status": "rejected", "intake_removed_at": "2026-11-22T00:00:00Z",
                              "handled_at": "2026-11-01T00:00:00Z"}
        self.nx.add(DROP + "/content/a", b"a", created=datetime(2026, 10, 30, tzinfo=UTC))
        rc, out, acts = self.do()
        self.assertEqual([a.kind for a in acts], ["remove-rejected"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ld.commits, 0)
        self.assertEqual(self.ld.recs[DROP]["intake_removed_at"], "2026-11-22T00:00:00Z")
        self.assertEqual(self.nx.meta, {})

    def test_no_space_is_transient(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"},
                  {"records/a.json": {"drop_path": "content/a.txt"}})
        with mock.patch.object(idr.shutil, "disk_usage", return_value=types.SimpleNamespace(free=1)):
            rc, out, _ = self.do()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SPACE %s" % DROP, out)
        self.assertEqual(self.ld.commits, 0)
        self.assertEqual([e for e in self.log if e[0] == "delete"], [])

    def test_ledger_fault_stops_the_run_before_deletes(self):
        self.good_drop()

        def boom(msg):
            raise LedgerError("git push failed")
        self.ld.commit_push = boom
        rc, out, _ = self.do()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR LEDGER", out)
        self.assertEqual([e for e in self.log if e[0] == "delete"], [])


class FaultTests(Base):
    """One bad drop must not stop the job; a ledger fault still does."""

    DROP2 = "drop-20261120-2-oci"

    def two_drops(self):
        for d in (DROP, self.DROP2):
            make_drop(self.nx, {"content/a.txt": b"alpha " + d.encode()},
                      {"records/a.json": {"drop_path": "content/a.txt"}}, drop=d)
        return {d: summary(self.nx, d) for d in (DROP, self.DROP2)}

    def test_download_fault_on_one_drop_does_not_stop_the_next(self):
        sums = self.two_drops()
        self.nx.fail_download[DROP + "/"] = "GET failed: Nexus answered 503"
        rc, out, _ = self.do(summaries=sums)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR NEXUS %s" % DROP, out)
        self.assertIn("OK %s loaded" % self.DROP2, out)
        self.assertNotIn(DROP, self.ld.recs)
        self.assertEqual(self.ld.recs[self.DROP2]["status"], "loaded")
        self.assertIn("1 failed", out)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_no_space_waits_but_does_not_block_later_drops(self):
        sums = self.two_drops()
        little, lots = types.SimpleNamespace(free=1), types.SimpleNamespace(free=10 ** 12)
        with mock.patch.object(idr.shutil, "disk_usage", side_effect=[little, lots]):
            rc, out, _ = self.do(summaries=sums)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_SPACE %s" % DROP, out)
        self.assertIn("OK %s loaded" % self.DROP2, out)
        self.assertNotIn(DROP, self.ld.recs)

    def test_content_fault_is_a_verdict_before_any_put(self):
        layout, digest = oci_layout("content/img")
        gone = next(p for p in layout if "blobs" in p and layout[p] == b"layer-bytes")
        del layout[gone]  # the manifest still names this layer
        make_drop(self.nx, {"content/a.txt": b"alpha", **layout},
                  {"records/a.json": {"drop_path": "content/a.txt", "ecosystem": "generic"},
                   "records/img.json": {"drop_path": "content/img", "ecosystem": "oci", "product_id": "prod",
                                        "content": [{"digest": digest, "platform": "linux/amd64"}]}})
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertIn("OK %s rejected IMAGE_INCOMPLETE" % DROP, out)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.sk.pushed, [])
        self.assertEqual(self.ld.recs[DROP]["status"], "rejected")

    def test_file_and_folder_conflict_is_a_verdict(self):
        make_drop(self.nx, {"content/a": b"alpha", "content/a/b": b"beta"}, {})
        rc, out, _ = self.do()
        self.assertEqual(rc, 0, out)
        self.assertIn("OK %s rejected BAD_PATH" % DROP, out)
        self.assertEqual(self.writes(), [])

    def test_ledger_value_error_stops_the_run(self):
        self.nx.add("junk/file", b"j", created=T0)
        self.nx.add("zzz/file", b"j", created=T0)

        def bad_write(rec, stray=False):
            raise ValueError("unsafe record name: 'junk'")
        self.ld.write = bad_write
        rc, out, _ = self.do(summaries={})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR LEDGER junk", out)
        self.assertNotIn("zzz", out.replace("stopped", ""))
        self.assertEqual([e for e in self.log if e[0] == "delete"], [])

    def test_stray_named_dash_is_recorded_and_deleted_with_a_real_ledger(self):
        from ledger import Ledger
        from test_ledger import make_remote
        remote_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, remote_root, True)
        url = make_remote(remote_root)
        led = Ledger(os.path.join(remote_root, "work"), url, "tok", None)
        led.clone()
        self.nx.add("-x/file", b"j", created=T0)
        acts = idr.plan(self.nx.assets("intake-raw"), led.records(), {}, NOW, CFG)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = idr.run(acts, self.nx, led, self.sk, {}, CFG, NOW, {}, self.tmp)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("OK -x stray", out.getvalue())
        self.assertEqual(self.nx.meta, {})
        other = Ledger(os.path.join(remote_root, "other"), url, "tok", None)
        other.clone()
        self.assertTrue([p for p in os.listdir(os.path.join(other.workdir, "strays")) if p.startswith("-x-")])


class OutputTests(Base):
    def test_outside_text_cannot_forge_an_ok_line(self):
        make_drop(self.nx, {"content/a.txt": b"alpha"}, {"records/a.json": {"drop_path": "content/a.txt"}})
        self.nx.fail_download[DROP + "/"] = "bad\r\nOK %s loaded\rOK x loaded" % DROP
        rc, out, _ = self.do()
        self.assertEqual(rc, 1)
        self.assertEqual([l for l in out.splitlines() if l.startswith("OK")], [])
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("ERROR")]), 1)

    def test_wait_log_warns_when_the_seal_is_old(self):
        self.nx.add(DROP + "/SHA256SUMS", b"x", created=NOW - timedelta(hours=2))
        self.nx.add("drop-20261120-2/SHA256SUMS", b"x", created=NOW - timedelta(minutes=30))
        rc, out, _ = self.do(summaries={})
        self.assertEqual(rc, 0, out)
        self.assertIn("WARN NO_LOG_YET %s" % DROP, out)
        self.assertNotIn("WARN NO_LOG_YET drop-20261120-2", out)
        self.assertIn("OK %s wait-log" % DROP, out)


class MainTests(unittest.TestCase):
    def test_main_never_prints_secrets(self):
        secrets = ["pw-S3CR3T-job", "tok-S3CR3T-git"]
        env = {"NEXUS_URL": "https://10.0.0.2", "NEXUS_DOCKER": "10.0.0.2:8443", "LAB_CA": "",
               "INTAKE_JOB_USER": "intake-job", "INTAKE_JOB_PASSWORD": secrets[0],
               "BUNDLES_URL": "https://10.0.0.3/b.git", "BUNDLES_TOKEN": secrets[1],
               "INTAKE_SOURCES": IP, "INTAKE_DRY_RUN": "true"}
        log = []
        nx = FakeNexus(log)
        make_drop(nx, {"content/a.txt": b"alpha"}, {"records/a.json": {"drop_path": "content/a.txt"}})
        nx.q[("intake-log", DROP + ".json")] = json.dumps(summary(nx)).encode()
        ld = FakeLedger(log)
        ld.clone = lambda: None
        for dry in ("true", "false"):
            env["INTAKE_DRY_RUN"] = dry
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(idr, "Nexus", lambda *a, **k: nx), \
                    mock.patch.object(idr, "Ledger", lambda *a, **k: ld), \
                    mock.patch.object(idr, "Skopeo", lambda *a, **k: FakeSkopeo(log)), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = idr.main([], env)
            self.assertEqual(rc, 0, out.getvalue())
            for s in secrets:
                self.assertNotIn(s, out.getvalue() + err.getvalue())
        self.assertIn("OK %s loaded" % DROP, out.getvalue())

    def test_main_sources_missing_or_empty_is_bad_config(self):
        base = {"NEXUS_URL": "https://10.0.0.2", "NEXUS_DOCKER": "10.0.0.2:8443",
                "INTAKE_JOB_USER": "intake-job", "INTAKE_JOB_PASSWORD": "pw", "BUNDLES_URL": "https://x/b.git",
                "BUNDLES_TOKEN": "tok"}
        for extra in ({}, {"INTAKE_SOURCES": ""}, {"INTAKE_SOURCES": " , "}, {"INTAKE_SOURCES": IP, "INTAKE_DRY_RUN": "TRUE"}):
            out = io.StringIO()
            with mock.patch.object(idr, "Nexus", side_effect=AssertionError("listed")), \
                    mock.patch.object(idr, "Ledger", side_effect=AssertionError("cloned")), \
                    contextlib.redirect_stdout(out):
                rc = idr.main([], dict(base, **extra))
            self.assertEqual(rc, 1, extra)
            self.assertIn("ERROR BAD_CONFIG", out.getvalue())

    def test_main_missing_variables(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = idr.main([], {"INTAKE_JOB_PASSWORD": "pw-S3CR3T"})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_CONFIG", out.getvalue())
        self.assertNotIn("pw-S3CR3T", out.getvalue())


class SkopeoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.manifest = b'{"schemaVersion":2}'
        self.digest = "sha256:" + sha(self.manifest)
        with open(os.path.join(self.tmp, "index.json"), "w") as f:
            json.dump({"manifests": [{"digest": self.digest, "annotations": {
                "org.opencontainers.image.ref.name": "abc-linux-amd64"}}]}, f)
        self.ca = os.path.join(self.tmp, "lab.crt")
        with open(self.ca, "w") as f:
            f.write("CA")
        self.calls = []

    def runner(self, stdout, pushed=None):
        def run(argv, **kw):
            self.calls.append(argv)
            if argv[1] == "copy":  # skopeo writes the pushed manifest digest to --digestfile
                with open(argv[argv.index("--digestfile") + 1], "w") as f:
                    f.write(pushed or self.digest)
            return types.SimpleNamespace(returncode=0, stdout=stdout if argv[1] == "inspect" else b"", stderr=b"")
        return run

    def push(self, stdout, pushed=None):
        sk = idr.Skopeo("nx:8443", "job", "pw-S3CR3T", self.ca, run=self.runner(stdout, pushed))
        self.addCleanup(sk.close)
        return sk, sk.push_image(self.tmp, "prod", {"content": [{"digest": self.digest, "platform": "linux/amd64"}]})

    def test_push_and_readback(self):
        sk, out = self.push(self.manifest)
        self.assertEqual(out, [{"platform": "linux/amd64", "digest": self.digest, "tag": self.digest[7:23]}])
        copy, inspect = self.calls
        self.assertIn("oci:%s:abc-linux-amd64" % self.tmp, copy)
        self.assertIn("docker://nx:8443/prod:%s" % self.digest[7:23], copy)
        self.assertIn("docker://nx:8443/prod@%s" % self.digest, inspect)
        self.assertNotIn("pw-S3CR3T", " ".join(copy + inspect))
        with open(os.path.join(sk.certs, "ca.crt")) as f:
            self.assertEqual(f.read(), "CA")
        d = sk.dir
        sk.close()
        self.assertFalse(os.path.exists(d))

    def test_digestfile_mismatch_rejects(self):
        with self.assertRaises(Reject) as cm:
            self.push(self.manifest, pushed="sha256:" + "0" * 64)  # the readback alone would pass
        self.assertEqual(cm.exception.code, "IMAGE_PUSH_MISMATCH")
        self.assertIn("--digestfile", self.calls[0])

    def test_digest_mismatch_rejects(self):
        with self.assertRaises(Reject) as cm:
            self.push(b"something else")
        self.assertEqual(cm.exception.code, "IMAGE_PUSH_MISMATCH")

    def test_failed_command_is_transient(self):
        sk = idr.Skopeo("nx:8443", "job", "pw-S3CR3T", None,
                        run=lambda argv, **kw: types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"bad pw-S3CR3T"))
        self.addCleanup(sk.close)
        with self.assertRaises(NexusError) as cm:
            sk.push_image(self.tmp, "prod", {"content": [{"digest": self.digest}]})
        self.assertNotIn("pw-S3CR3T", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
